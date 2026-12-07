"""关节自动标零 —— 《自动测量和标零生产操作手册》+ 三份《自动标零数据参考》。

本模块纯标准库、不依赖 Qt，便于静态回归测试。所有口径逐条对应手册：

* TABLE 2          机型支持矩阵（I2 全支持 / WA1 排除 lift、waistPitch /
                   WA2 排除 lwaistYaw、waistPitch、kneePitch、anklePitch /
                   U1 全支持 / I3、180 全不支持）
* TABLE 8          碰外壳关节的单向标零 zeroSide 映射
* TABLE 15/16/17   关节编号表（WA1·U2WA1 / WA2 / I2），全部是 0 基编号
* TABLE 18–23      各机型标准命令里的 -j 顺序（左手 > 右手 > 脖 / 腰 / 腿）
* 三份《自动标零数据参考》  第 108 章起本页**只做自动标零**：-m 6 + `--save`；
                    -m 5 只用于「验证」，-m 4 只用于「手动标零」。

⚠️ 第 108 章之前把 -m 6 当「限位测量」、-m 5 当「零位标定」，两条都错
   （-m 5 是验证，不是标零），且 -P 硬编码 2（文档正文是 0），
   命令尾部还漏了 `&& sudo ./zeroing.py --save`。三处已按文档改正。
* P32 / P34        1 度判据（URDF 限位 vs 自动测量限位）保留在本模块，
                   但页面已不再调用：自动测量那一整套已按要求移除。
* 手册截图 P33/P42/P51  robotfull.yaml 的关节块结构（- <jointName>: 下挂字段）

⚠️ U1 手册称「所有关节都支持」，但附录**没有给 U1 的编号表**。本模块对 U1
返回「无编号表」，调用方必须禁止自动下发，不能拿别的机型编号表顶替。
⚠️ WA2_LS（界面写作 WA2-LS）是工程里实际存在的型号：手册没有单独一行，但现场
确认它与 WA2 **同编号表**（22 关节一一对应），本模块按 WA2 表放行自动标零。
"""

from __future__ import annotations

import json
import re
import shlex

SDK_DIR = "/home/nav01/CodeFiles/sdk/zjhrobotsdkreleaseproject"
ZEROING_YAML = "./Config/YAML/RobotType/robotfull_zeroing.yaml"
ROBOTFULL_YAML = "./Config/YAML/RobotType/robotfull.yaml"
YAML_CANDIDATES = (ZEROING_YAML, ROBOTFULL_YAML)

# 真机上 SDK 目录不一定正好是 SDK_DIR：账号 home 可能是 /home/naviai、/home/robot，
# 目录名也可能带版本号。安装 sdktools 原来直接 SFTP put 到 SDK_DIR，目录不存在时
# paramiko 只会抛出 `[Errno 2] No such file`（这是远端 SFTP 的原样错误文本，不是本地
# 文件缺失），现场完全看不出是远端路径问题。下面按候选顺序探测，取第一个真的装着
# SDK 的目录；全部落空再 glob 兜底把候选打印出来，便于操作员照着改「安装目标目录」。
SDK_DIR_CANDIDATES = (
    SDK_DIR,
    "$HOME/CodeFiles/sdk/zjhrobotsdkreleaseproject",
    "/home/naviai/CodeFiles/sdk/zjhrobotsdkreleaseproject",
    "/home/robot/CodeFiles/sdk/zjhrobotsdkreleaseproject",
    "/root/CodeFiles/sdk/zjhrobotsdkreleaseproject",
)
SDK_TOOLS_PARTS = ("run.sh", "runcmd.sh", "sdktools")
SDK_DIR_MARK = "__NAVIAI_JC_SDK_DIR__:"
SDK_SCAN_MARK = "__NAVIAI_JC_SDK_SCAN__:"


def sdk_dir_probe_cmd() -> str:
    """探测远端真实 SDK 目录的 shell 片段（候选命中打 SDK_DIR_MARK，glob 兜底打 SDK_SCAN_MARK）。"""
    check = " || ".join(f'[ -e "$d/{p}" ]' for p in SDK_TOOLS_PARTS)
    # 候选里用 $HOME（不是引号里的 ~），这样远端 shell 才会展开
    cands = " ".join(SDK_DIR_CANDIDATES)
    return (
        f"for d in {cands}; do if {check}; then echo \"{SDK_DIR_MARK}$d\"; break; fi; done\n"
        "for d in /home/*/CodeFiles/sdk/*/ /root/CodeFiles/sdk/*/; do "
        f"[ -d \"$d\" ] && echo \"{SDK_SCAN_MARK}$d\"; done 2>/dev/null | head -12"
    )


def parse_sdk_dir(text: str):
    """解析探测输出，返回 (sdk_dir, 扫描到的候选目录列表)；没命中时 sdk_dir 为空串。"""
    sdk_dir = ""
    scanned = []
    for line in (text or "").splitlines():
        line = line.strip()
        for mark, bucket in ((SDK_DIR_MARK, "hit"), (SDK_SCAN_MARK, "scan")):
            if not line.startswith(mark):
                continue
            val = line[len(mark):].strip().rstrip("/")
            if not val:
                break
            if bucket == "hit":
                sdk_dir = sdk_dir or val
            elif val not in scanned:
                scanned.append(val)
            break
    return sdk_dir, scanned

# sdktools 正文示例带 -P 2（TABLE 4 / TABLE 10），附录标准命令未带。
# 现场若不接受该参数，只改这一个常量即可，不要把版本判断散落到界面代码里。
# --------------------------------------------------------------------------
# sdktools 参数口径（第 108 章按三份《自动标零数据参考》逐条核对后定稿）
#   -m 6  出厂前运行标零 = **自动标零**（测量 + 计算零位一体）
#   -m 5  验证（跑一遍看结果，不重算零位）
#   -m 4  手动标零（人工把关节掰到最大/最小）
# ⚠️ 旧版把 -m 6 当「限位测量」、把 -m 5 当「零位标定」，两条都错：
#    标零页实际下发的是 -m 5，等于每次都只做验证、零位根本没标。
#
# -P：三份文档正文的命令一律 `-P 0`；只有 WA2 备注「SDK3.4.1用此指令」那条是 `-P 2`。
#     旧版硬编码 `-P 2`，对 I2 / WA1 是错参数。
# --------------------------------------------------------------------------
SDKTOOLS_P_DEFAULT = 0
SDKTOOLS_P_WA2_SDK341 = 2
AUTO_ZERO_MODE = 6
VERIFY_MODE = 5
MANUAL_ZERO_MODE = 4
VERIFY_TOLERANCE_DEG = 1.0
EXIT_MARK = "__NAVIAI_JC_RC__"
PATCH_MARK = "__NAVIAI_JC_PATCH__"

# --------------------------------------------------------------------------
# TABLE 15 / 16 / 17：关节编号（编号即 -j 参数值，不是序号）
# --------------------------------------------------------------------------
JOINT_TABLES = {
    "WA1": [
        (0, "leftShoulderPitch"), (1, "leftShoulderRoll"), (2, "leftShoulderYaw"),
        (3, "leftElbow"), (4, "leftWristYaw"), (5, "leftWristPitch"),
        (6, "leftWristRoll"), (7, "rightShoulderPitch"), (8, "rightShoulderRoll"),
        (9, "rightShoulderYaw"), (10, "rightElbow"), (11, "rightWristYaw"),
        (12, "rightWristPitch"), (13, "rightWristRoll"), (14, "neckYaw"),
        (15, "neckPitch"),
    ],
    "WA2": [
        (0, "leftTorsoYaw"), (1, "leftShoulderPitch"), (2, "leftShoulderRoll"),
        (3, "leftShoulderYaw"), (4, "leftElbow"), (5, "leftWristYaw"),
        (6, "leftWristPitch"), (7, "leftWristRoll"), (8, "rightTorsoYaw"),
        (9, "rightShoulderPitch"), (10, "rightShoulderRoll"),
        (11, "rightShoulderYaw"), (12, "rightElbow"), (13, "rightWristYaw"),
        (14, "rightWristPitch"), (15, "rightWristRoll"), (16, "neckYaw"),
        (17, "neckPitch"), (18, "anklePitch"), (19, "kneePitch"),
        (20, "waistYaw"), (21, "waistPitch"),
    ],
    "I2": [
        (0, "leftShoulderPitch"), (1, "leftShoulderRoll"), (2, "leftShoulderYaw"),
        (3, "leftElbow"), (4, "leftWristYaw"), (5, "leftWristPitch"),
        (6, "leftWristRoll"), (7, "rightShoulderPitch"), (8, "rightShoulderRoll"),
        (9, "rightShoulderYaw"), (10, "rightElbow"), (11, "rightWristYaw"),
        (12, "rightWristPitch"), (13, "rightWristRoll"), (14, "neckYaw"),
        (15, "neckPitch"), (16, "waist"), (17, "leftHipYaw"),
        (18, "leftHipRoll"), (19, "leftHipPitch"), (20, "leftKnee"),
        (21, "leftAnklePitch"), (22, "leftAnkleRoll"), (23, "rightHipYaw"),
        (24, "rightHipRoll"), (25, "rightHipPitch"), (26, "rightKnee"),
        (27, "rightAnklePitch"), (28, "rightAnkleRoll"),
    ],
}

# 手册 TABLE 2 的排除名单（用于说明与校验，实际可选集合以 FULL_ORDER 为准）
EXCLUDED_NAMES = {
    "WA1": frozenset({"lift", "waistPitch"}),
    "WA2": frozenset({"lwaistYaw", "waistPitch", "kneePitch", "anklePitch"}),
    "I2": frozenset(),
}
UNSUPPORTED_MODELS = frozenset({"I3", "180"})
# 手册说 U1 全支持，但附录没有 U1 编号表 → 视为「编号表缺失」，禁止下发
NO_TABLE_MODELS = frozenset({"U1"})
# WA2-LS（小脑写作 WA2_LS）：现场确认与 WA2 **同编号表**（关节 22 个一一对应、
# arm_type=15），允许自动标零，按 WA2 的表下发（见 normalize_model）。

# --------------------------------------------------------------------------
# TABLE 18–23：各机型标准命令里的 -j 顺序。
# 用户勾选后按这个顺序输出，避免乱序把「左手 > 右手 > 脖」打成别的运动次序。
# 腰部/不支持的关节天然不在这些列表里（手册把腰部命令注释为「暂不支持」）。
# --------------------------------------------------------------------------
FULL_ORDER = {
    "WA1": [0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 15, 14],
    "WA2": list(range(0, 16)) + [17, 16],
    "I2": (list(range(0, 14)) + [16, 15, 14]
           + [22, 21, 20, 19, 18, 17]
           + [28, 27, 26, 25, 24, 23]),
}

JOINT_GROUPS = {
    # 键顺序 = 页面分组按钮顺序，与三份《自动标零数据参考》的「#1 #2 #3 #4」一致。
    # WA1 / WA2 文档明确「只要做脖子跟手臂，腰部不用自动标零」，所以没有腰部组。
    "WA1": {
        "左右臂": list(range(0, 14)),
        "脖子": [15, 14],
        "全部": list(FULL_ORDER["WA1"]),
    },
    "WA2": {
        "左右臂": list(range(0, 16)),
        "脖子": [17, 16],
        "全部": list(FULL_ORDER["WA2"]),
    },
    "I2": {
        "左右腿": [22, 21, 20, 19, 18, 17, 28, 27, 26, 25, 24, 23],
        "左右臂": list(range(0, 14)),
        "腰和脖子": [16, 15, 14],
        "全部": list(FULL_ORDER["I2"]),
    },
}

# TABLE 8：碰外壳关节的单向标零方向（双向 0 / 单正向 1 / 单反向 2）
ZERO_SIDE_RULES = {
    "WA1": {"leftShoulderRoll": 2, "rightShoulderRoll": 1},
    "WA2": {
        "rightTorsoYaw": 2, "leftTorsoYaw": 1,
        "rightShoulderPitch": 1, "leftShoulderPitch": 2,
    },
    "I2": {},
}

ZERO_SIDE_LABEL = {0: "双向", 1: "单正向", 2: "单反向"}


def normalize_model(model: str) -> tuple[str | None, str]:
    """把工程里的型号归一到手册编号表，并返回 (table_key, 状态说明)。

    状态为 "ok" / "unsupported" / "no_table" / "unknown"。
    ⚠️ 绝不把 WA2_LS 压成 WA2、也不把 I3 压成 I2 —— 关节表不同，
    猜错就会驱动错误关节（第 98 章同样的教训）。
    """
    # 下划线/连字符只是写法差异（小脑报 WA2_LS、界面选 WA2-LS），先统一，
    # 否则同一台机器会因为写法不同被判成 "unknown" 而丢掉「无编号表」的准确提示。
    text = str(model or "").strip().upper().replace("_", "-")
    if text in JOINT_TABLES:
        return text, "ok"
    if text in UNSUPPORTED_MODELS:
        return None, "unsupported"
    if text in NO_TABLE_MODELS:
        return None, "no_table"
    # 手册里 WA1 编号表标题为「WA1/U2WA1」——U2 与 WA1 同表，可以标零；
    # 但下拉里 U2 是**单独一项**（现场要能明确选到 U2），所以这里显式放行。
    if text in ("U2WA1", "U2", "U2-WA1", "WA1系列"):
        return "WA1", "ok"
    # WA2-LS 与 WA2 同编号表（现场确认：22 关节一一对应、arm_type=15），
    # 允许自动标零，直接按 WA2 的表下发。
    if text in ("WA2-LS", "WA2LS", "WA2系列"):
        return "WA2", "ok"
    return None, "unknown"


def joints_for_model(model: str) -> list[tuple[int, str]]:
    """返回该机型**允许自动标零**的关节，按 FULL_ORDER 顺序。"""
    key, status = normalize_model(model)
    if status != "ok" or key is None:
        return []
    by_id = dict(JOINT_TABLES[key])
    return [(i, by_id[i]) for i in FULL_ORDER[key] if i in by_id]


def joint_name(model: str, joint_id) -> str:
    key, status = normalize_model(model)
    if status != "ok" or key is None:
        return ""
    return dict(JOINT_TABLES[key]).get(int(joint_id), "")


def order_selected(model: str, selected) -> str:
    """把勾选的关节编号按手册标准顺序拼成 -j 参数值。

    不在 FULL_ORDER 里的编号（手册明确不支持的腰部/排除关节）会被拒绝，
    调用方应把 rejected 列表展示给操作员，而不是静默丢掉。
    """
    key, status = normalize_model(model)
    ids = [int(x) for x in selected]
    if status != "ok" or key is None:
        return ""
    allowed = set(FULL_ORDER[key])
    rejected = [i for i in ids if i not in allowed]
    if rejected:
        raise ValueError("手册不支持的关节编号: " + ",".join(str(i) for i in rejected))
    picked = set(ids)
    return ",".join(str(i) for i in FULL_ORDER[key] if i in picked)


def model_status_text(model: str) -> str:
    key, status = normalize_model(model)
    if status == "ok":
        return f"{model} → 手册编号表 {key}（{len(joints_for_model(model))} 个可标零关节）"
    if status == "unsupported":
        return f"{model}：手册 TABLE 2 明确「所有关节都不支持」，已禁止自动标零"
    if status == "no_table":
        return (f"{model}：手册未给出该机型的关节编号表，已禁止自动下发；"
                "请向厂商索取编号表后补进 JOINT_TABLES，不要用其它机型编号顶替")
    return f"{model}：手册未识别的机型，已禁止自动下发"


# --------------------------------------------------------------------------
# 命令构造：全部按手册口径（cd SDK 目录 + sudo + ./ 前缀）
# --------------------------------------------------------------------------
def _prefix() -> str:
    return f"cd {SDK_DIR} && "


def sdk_tools_p(model="", sdk341=False) -> int:
    """-P 取值：文档正文一律 0，仅 WA2 + SDK 3.4.1 用 2。"""
    key, status = normalize_model(model)
    if key == "WA2" and sdk341:
        return SDKTOOLS_P_WA2_SDK341
    return SDKTOOLS_P_DEFAULT


def sdktools_cmd(joint_ids: str, mode: int = AUTO_ZERO_MODE, model: str = "",
                 sdk341: bool = False, save: bool = True) -> str:
    """按《自动标零数据参考》原文拼一条 sdktools 命令。

    原文（I2 / WA1 / WA2 三份一致）：
        sudo ./sdktools -c "./Config/YAML/RobotType/robotfull_zeroing.yaml" \\
             -m 6 -P 0 -j 0,1,2,…
    **每一条后面都跟** `&& sudo ./zeroing.py --save` —— 少了它，测量值/零位只停在
    内存里，YAML 没有落盘，等于白跑。旧版把它拆成独立的「保存参数」按钮，
    操作员漏点一次就整轮无效，所以这里按文档直接串在一条命令里。
    """
    cmd = (_prefix() + f'sudo ./sdktools -c "{ZEROING_YAML}" '
           f"-m {int(mode)} -P {sdk_tools_p(model, sdk341)} -j {joint_ids}")
    if save:
        cmd += " && sudo ./zeroing.py --save"
    return cmd


def auto_zero_cmd(joint_ids, model="", sdk341=False, save=True) -> str:
    """-m 6：自动标零（出厂前运行标零）。"""
    return sdktools_cmd(joint_ids, AUTO_ZERO_MODE, model, sdk341, save)


def verify_cmd(joint_ids, model="", sdk341=False, save=True) -> str:
    """-m 5：验证（对应文档「#验证全部 / 左右臂 / 脖子 / 左右腿」）。"""
    return sdktools_cmd(joint_ids, VERIFY_MODE, model, sdk341, save)


def manual_zero_cmd(joint_ids, model="", sdk341=False, save=True) -> str:
    """-m 4：手动标零（文档「#手动标零左右臂 / 脖子 / 腰部」）。"""
    return sdktools_cmd(joint_ids, MANUAL_ZERO_MODE, model, sdk341, save)


def manual_probe_cmd(joint_id, model="", sdk341=False) -> str:
    """P35 / TABLE 6：手动掰关节看实际最大最小限位，**只读不保存**。

    和 -m 4 手动标零是同一条命令，区别只在尾部有没有 `--save`：
    单纯排查时不能保存，否则会把随手掰出来的范围写进 YAML。
    """
    return sdktools_cmd(int(joint_id), MANUAL_ZERO_MODE, model, sdk341, save=False)


def save_cmd() -> str:
    """TABLE 5 / TABLE 11。"""
    return _prefix() + "sudo ./zeroing.py --save"


def sync_cmd() -> str:
    """TABLE 7 / TABLE 12。"""
    return _prefix() + "sudo python3 robotfull2robot.py"


def run_sdk_cmd() -> str:
    """TABLE 3 / TABLE 9 / TABLE 13：sudo ./run.sh -c。

    这是常驻前台进程，界面用 nohup 后台启动；命令本身保持手册原文，
    便于操作员在终端里复制手跑。
    """
    return _prefix() + "sudo ./run.sh -c"


# --------------------------------------------------------------------------
# SDK 进程：启动 / 探测 / 启动失败归因
# ⚠️ 「启动成功」不能只看 nohup 那一行的退出码（它只证明末尾的 echo 执行了），
#    必须再确认「进程真的还在」+ 读启动日志。现场 11/12 的
#    「[OK] 启动 SDK 完成」紧跟「[INFO] SDK 进程: 未检测到」就是这个假 OK。
# --------------------------------------------------------------------------
SDK_RUN_LOG = "/tmp/naviai_jc_run_sdk.log"
SDK_ZERO_LOG = "/tmp/naviai_jc_zero_sdk.log"
SDK_SERVICE_STOP_LOG = "/tmp/naviai_jc_sdk_service_stop.log"
SDK_PROBE_MARK = "__NAVIAI_JC_SDK_PROBE__"

# --------------------------------------------------------------------------
# ⚠️ 标零必须跑「-c 零位模式的 SDK」，这一点整个流程都依赖：
#    `run.sh`      → run_mode=0，用 robotfull.yaml        （开机自启、正常运行）
#    `run.sh -c`   → run_mode=2，rm robotfull_zeroing.yaml + zeroing.py --prepare
#                    → 主程序以 robotfull_zeroing.yaml 起  （标零专用）
#    正常模式的 SDK 占着电控主站时，sdktools 会直接报「SDK 运行中」并退出，
#    现场看到的「点自动标零只得到一句 sdk 运行中」就是没做这一步。
# 判定「是否已在零位模式」只看**主程序命令行里的配置文件**，不看 run.sh 有没有 -c：
# 主程序自己总是带 `-c <yaml>`（那是「用哪个配置」，不是控制台开关），
# 拿 -c 判断会把两种模式都判成零位模式。
ZEROING_YAML = "./Config/YAML/RobotType/robotfull_zeroing.yaml"
ZEROING_YAML_NAME = "robotfull_zeroing.yaml"

# 嵌入式服务名：与「常用工具 → 服务操作 → 重启嵌入式」是**同一个 unit**。
# ⚠️ SDK 的「重启」在标零收尾处指的就是这个服务，不是手工 kill 进程再跑 run.sh：
#    标零验证要的是 systemd 把嵌入式整体重启、重新读 YAML 后回零；
#    手工 kill 再 setsid run.sh -c 会让「服务状态」和「实际进程」彻底脱节
#    （sdk_autostart 带 Restart=always 时还会两个进程抢同一个设备）。
EMBEDDED_SERVICE = "sdk_autostart.service"

# SDK 主程序名：启动日志里会写「zjhrobotsdkproject 程序已经运行，请先退出程序」。
# ⚠️ 它不是 `zjhrobotsdkreleaseproject`（那是**目录名**），两者只差 release 一段，
#    用 `in` 判断时必须分开，否则目录路径会被当成主程序。
SDK_MAIN_NAME = "zjhrobotsdkproject"

# 中间件标记：`/home/nav01/zj_humanoid/run.sh` 是**中间件**的启动脚本，
# 与 SDK 的 run.sh 同名不同物。⚠️ 绝不能因为「叫 run.sh 且没带 -c」就杀掉它。
MIDDLEWARE_MARK = "zj_humanoid"

# 探测用的进程名正则（run.sh / runcmd.sh / SDK 主程序）
SDK_PROC_PATTERN = r"[r]un(cmd)?\.sh|[z]jhrobotsdkproject"


def proc_pid(line) -> str:
    """从 `pid args...` 里取 PID；取不到返回空串。"""
    parts = str(line or "").split(None, 1)
    return parts[0] if parts and parts[0].isdigit() else ""


def proc_args(line) -> str:
    """从 `pid args...` 里取命令行（去掉 PID）。"""
    parts = str(line or "").split(None, 1)
    if len(parts) == 2 and parts[0].isdigit():
        return parts[1]
    return str(line or "")


# 解释器前缀：`/bin/bash ./run.sh -c` 里的 `/bin/bash` 不是"工作目录"，
# 它是解释器本身。不剥掉的话 `_has_abs_path()` 会把它当成绝对路径，
# 于是真正在跑的 `./run.sh` 被归到 other（停止时杀不到），现场表现为
# 「点了停止 SDK，进程还在」。
_INTERP_RE = re.compile(r"^\s*/(?:usr/)?bin/(?:env\s+\S+|ba|da|z|k|fi)?sh\s+")


def _has_abs_path(args: str) -> bool:
    """命令行里是否有绝对路径 token（`./run.sh` 与解释器前缀都不算）。"""
    text = _INTERP_RE.sub("", str(args or ""))
    return any(t.startswith("/") and len(t) > 1 for t in text.split())


def classify_sdk_procs(rows, sdk_dir=None) -> dict:
    """按**归属**把探测到的进程行分类，供状态显示与精确 kill 使用。

    ⚠️ 现场（11/12）两个坑，都出在「只看进程名不看归属」：
      1) `/home/nav01/zj_humanoid/run.sh` 是**中间件**的启动脚本，不是 SDK 的。
         只按 `run.sh` 匹配会把它报成「SDK 进程没带 -c」，`pkill -f` 还会真的
         把它杀掉 —— 那是机器人运行时，杀它等于让现场动作中断（手册 P65 只在
         操作员显式点「关闭中间件」时才允许）；
      2) 承载本工具命令的 bash，命令行里本身就含 `./run.sh -c` 字样，
         `pkill -f` 会把自己一起杀掉 → 探针永远取不到，界面报「命令被切断」。
         所以杀进程必须按 **PID 精确 kill**，本模块不再生成任何 `pkill -f`。

    分类结果（每项都是原始进程行，便于原样打日志）：
      sdk_c        SDK 目录下的 run.sh，带 `-c`            → 可用
      sdk_plain    SDK 目录下的 run.sh，不带 `-c`          → sdktools 会卡住
      sdk_main     SDK 主程序（zjhrobotsdkproject）已在跑  → 启动前必须先退出
      middleware   中间件（zj_humanoid）                   → 一个都不许动
      other        认不出归属的 run.sh                     → 只提示，不杀
    """
    base = str(sdk_dir if sdk_dir is not None else SDK_DIR or "").rstrip("/")
    out = {"sdk_c": [], "sdk_plain": [], "sdk_main": [], "middleware": [], "other": []}
    for line in rows or []:
        args = proc_args(line).strip()
        if not args:
            continue
        low = args.lower()
        if MIDDLEWARE_MARK in low:
            out["middleware"].append(line)
            continue
        # 承载本工具命令的 shell（`bash -c … echo pwd | sudo -S … setsid ./run.sh -c`）
        # 命令行里也带 run.sh -c 和 SDK 目录，必须单独排除：把它算成 SDK 进程，
        # 「停止 SDK」就会去 kill 自己正在跑的那条命令。
        if "sudo -s" in low and ("| sudo" in low or "echo " in low):
            out["other"].append(line)
            continue
        if "run.sh" in low or "runcmd.sh" in low:
            # ⚠️ 只认「命令行里带 SDK 目录」的，改动过目录名/在别处手跑的归 other，
            #    宁可不动也不误杀。纯相对路径（`cd <SDK> && ./run.sh`）没有绝对路径
            #    可言，按 SDK 算——中间件的 `/home/nav01/zj_humanoid/run.sh` 是绝对路径，
            #    而且前面已按 MIDDLEWARE_MARK 拦掉了。
            if base and base in args:
                out["sdk_c" if sdk_proc_has_console(line) else "sdk_plain"].append(line)
            elif not _has_abs_path(args):
                out["sdk_c" if sdk_proc_has_console(line) else "sdk_plain"].append(line)
            else:
                out["other"].append(line)
            continue
        if SDK_MAIN_NAME in low:
            out["sdk_main"].append(line)
            continue
        out["other"].append(line)
    return out


def _background_start_cmd(log_path: str, pwd) -> str:
    """后台以 -c 启动 SDK 的公共实现（`log_path` 决定日志去向）。

    ⚠️ 三个坑都踩过，别再"优化"回去：
      1) `echo pwd | sudo -S … > log 2>&1 < /dev/null`：`< /dev/null` 是给**管道
         末端命令**的重定向，会把 sudo 的 stdin 从管道换成 /dev/null →
         sudo 回 `no password was provided`（11/26 现场就这么卡住）；
      2) `echo pwd | sudo -S -v ; nohup setsid sudo …`：sudo 的凭证缓存按 tty/父进程
         记，`setsid` 一换会话就匹配不上 → 第二条 sudo 又回 `a terminal is required`；
      3) 「sudo 放在 setsid 前面」会被改写成 `nohup setsid echo pwd | sudo`，
         setsid 作用到 echo 上，run.sh 反而没脱离会话。
      正解：**sudo 在最前、由它执行 setsid**，stdin 就是那条管道（口令），
      run.sh 继承到的是已读完的管道（读到 EOF，不会挂住）；stdout 全部进日志。
    """
    tail = f"> {log_path} 2>&1 & echo __NAVIAI_JC_STARTED__"
    if pwd is None or str(pwd) == "":
        return _prefix() + "nohup setsid sudo ./run.sh -c " + tail
    feed = f"echo {shlex.quote(str(pwd))} | sudo -S -p '' "
    return _prefix() + feed + "setsid ./run.sh -c " + tail


def start_sdk_background_cmd(pwd=None) -> str:
    """后台启动 SDK（-c 控制台模式），stdout 全部重定向，SSH 通道可立即 EOF。"""
    return _background_start_cmd(SDK_RUN_LOG, pwd)


def sdk_zeroing_start_cmd(pwd=None) -> str:
    """以 `-c`（零位模式）后台启动标零专用 SDK。

    与 `start_sdk_background_cmd()` 同一条命令，只是日志分流到 `SDK_ZERO_LOG`，
    便于把「切零位模式失败」和「手工点运行 SDK 失败」分开看。
    """
    return _background_start_cmd(SDK_ZERO_LOG, pwd)


def sdk_main_lines_cmd() -> str:
    """只列 SDK **主程序**进程行（判断零位模式用，比全量探测更干净）。"""
    return ("pgrep -af '[z]jhrobotsdkproject' 2>/dev/null ; echo " + SDK_PROBE_MARK)


def is_zeroing_mode(lines) -> bool:
    """主程序命令行里带 robotfull_zeroing.yaml 即视为零位模式。

    ⚠️ 只认配置文件，不认 `-c`：主程序自己总是 `-c <yaml>`（那是「用哪个配置」
    而不是控制台开关），用 `-c` 判断会把正常模式也判成零位模式。
    """
    for line in lines or []:
        text = str(line or "")
        if SDK_MAIN_NAME in text and ZEROING_YAML_NAME in text:
            return True
    return False


def zeroing_log_tail_cmd(lines: int = 20) -> str:
    """读零位模式启动日志末尾（切换失败时唯一能说清原因的来源）。"""
    return f"tail -n {int(lines)} {SDK_ZERO_LOG} 2>/dev/null || echo '(没有零位模式启动日志)'"


def zeroing_switch_hint(log_text) -> str:
    """零位模式起不来时给一句可执行的归因（认不出就返回空串，不猜）。"""
    low = (log_text or "").lower()
    if not low.strip():
        return ""
    rules = (
        ("程序已经运行", "旧 SDK 进程没退干净（run.sh 检测到 zjhrobotsdkproject 还在）。"
                         "先把「检测进程」里列出的 PID 全部停掉，再重试"),
        ("zeroing.py", "zeroing.py --prepare 失败：先确认 SDK 目录下 zeroing.py 存在且可执行"),
        ("配置参数和机型不一致", "配置和机型不一致（run.sh 里的 robotCrobotfull.py 校验失败）；"
                               "先确认当前 YAML 的机型与本机一致"),
        ("hardware_body", "/var/opt/hardware_body.yaml 缺失；先在 SDK 目录手工跑 "
                          "./robotfull2robot.py 生成后再切零位模式"),
        ("xenomai目录不存在", "Xenomai 环境缺失，SDK 无法以实时模式启动"),
        ("permission denied", "权限不足：切模式要用 sudo，检查小脑 sudo 是否免密"),
        ("no such file", "run.sh 或配置不存在：确认「安装目标目录」就是含 run.sh 的 SDK 目录"),
    )
    for key, hint in rules:
        if key in low:
            return hint
    return ""


def stop_middleware_cmd() -> str:
    """TABLE 14：iddp 通讯连不上时要先关中间件。"""
    return "sudo systemctl stop zj_humanoid.service"


def restart_sdk_cmd(pids=None) -> str:
    """重启 SDK：先停旧进程（按 PID），再后台以 -c 拉起。

    ⚠️ 不再用 `pkill -f 'run.sh'`，原因见 `build_sdk_start_cmd`：会杀掉承载命令的
    自身 shell（探针取不到）和同名的中间件 `/home/nav01/zj_humanoid/run.sh`。
    """
    return build_sdk_start_cmd(pids)


def check_sdk_cmd() -> str:
    """探测 SDK 相关进程（SDK 的 run.sh / runcmd.sh / 主程序 zjhrobotsdkproject）。

    三个坑（都踩过）：
      1) 只匹配 `run.sh -c`：run.sh 若 exec 成 runcmd.sh，命令行里就没有
         run.sh 字样，会被漏判成「没在跑」；
      2) `pgrep ... || true` 在 pgrep 缺失时与「没有进程」同形 —— 探不了
         和没在跑是两件事，不能都报「未检测到」；
      3) 必须回一个探针标记，调用方才分得清「确实没进程」与「探测本身失败」。

    ⚠️ 为什么要连主程序一起探：SDK 已在跑时 run.sh 会直接退出，只剩
    `zjhrobotsdkproject` 这一条。只探 run.sh 的话，界面会显示「未运行」，但
    再次启动时 run.sh 会报「程序已经运行，请先退出程序」—— 前后矛盾。
    归属由 `classify_sdk_procs()` 在 Python 侧再分（中间件的 run.sh 同名）。
    """
    return ("( command -v pgrep >/dev/null 2>&1 && pgrep -af '" + SDK_PROC_PATTERN + "' "
            "|| ps -eo pid,args 2>/dev/null | grep -E '" + SDK_PROC_PATTERN + "' | grep -v grep ) ; "
            f"echo {SDK_PROBE_MARK}")


def parse_sdk_probe(text) -> tuple[list[str], bool]:
    """拆 SDK 探测输出 → (进程行, 探针是否出现)。"""
    raw = text or ""
    probed = SDK_PROBE_MARK in raw
    rows = []
    for line in raw.splitlines():
        if SDK_PROBE_MARK in line or EXIT_MARK in line:
            continue
        line = line.strip()
        if line:
            rows.append(line)
    return rows, probed


def sdk_proc_has_console(line) -> bool:
    """进程行里是否带 `-c`。

    ⚠️ 手册 P63–P64：sdktools 卡在连接界面时，第一条就要查「运行时 sdk 是否指定 -c」。
    开机自启（sdk_autostart.service）拉起的是 `bash …/run.sh`，**不带 -c**，
    这时候 SDktools 一定连不上 —— 只看「有没有 run.sh 进程」会误判成一切正常。
    """
    parts = str(line or "").split()
    if parts and parts[0].isdigit():
        parts = parts[1:]
    return "-c" in parts


def split_sdk_procs(rows):
    """把探测到的进程行分成 (带 -c 的, 不带 -c 的)。"""
    with_c, plain = [], []
    for r in rows or []:
        (with_c if sdk_proc_has_console(r) else plain).append(r)
    return with_c, plain


def build_sdk_start_cmd(pids=None) -> str:
    """以 `-c` 启动 SDK；pids 给出时**按 PID 精确结束旧进程**。

    ⚠️ 绝不用 `pkill -f 'run.sh'`：
      - `pkill -f` 匹配整条命令行，而承载本命令的 bash 命令行里就含
        `./run.sh -c` → 会把自己杀掉，探针永远取不到（现场报「命令被切断」）；
      - 同名的 `/home/nav01/zj_humanoid/run.sh` 是**中间件**，被一起杀掉会打断
        现场动作（手册 P65 只在显式点「关闭中间件」时才允许）。
    PID 由 `classify_sdk_procs()` 在 Python 侧筛好，这里只负责 kill 指定 PID。

    `systemctl stop sdk_autostart.service` 仍然保留：该服务多半带 Restart=always，
    只 kill 进程会被 systemd 按老参数（没有 -c）立刻拉回来，白折腾。停服务只是
    停本次，不 disable，重启机器后自启照旧。
    """
    parts = [f"sudo systemctl stop sdk_autostart.service >{SDK_SERVICE_STOP_LOG} 2>&1 || true"]
    clean = [str(p) for p in (pids or []) if str(p).isdigit()]
    if clean:
        parts.append("sudo kill -9 " + " ".join(clean) + " 2>/dev/null || true")
        parts.append("sleep 1")
    parts.append(f"nohup setsid sudo ./run.sh -c > {SDK_RUN_LOG} 2>&1 < /dev/null & "
                 + "echo __NAVIAI_JC_STARTED__")
    return _prefix() + " ; ".join(parts)


def force_start_sdk_console_cmd(pids=None) -> str:
    """把「开机自启、不带 -c」的 SDK 换成带 -c 的启动方式（pids 见上）。"""
    return build_sdk_start_cmd(pids)


def build_sdk_stop_cmd(pids=None) -> str:
    """停止 SDK（手册里 `sudo ./run.sh -c` 拉起来的那个进程）。

    与 `build_sdk_start_cmd` 同一条铁律：**只按 PID 精确 kill，绝不 `pkill -f`**。
      - 承载本命令的 bash 命令行里本身就含 `./run.sh -c`，`pkill -f` 会把自己杀掉；
      - `/home/nav01/zj_humanoid/run.sh` 是中间件，同名不同物，杀它等于打断现场动作。
    PID 由 `classify_sdk_procs()` 在 Python 侧筛好（只取 sdk_c / sdk_plain / sdk_main），
    中间件与「认不出归属」的 run.sh 一个都不出现在这里。

    `systemctl stop sdk_autostart.service` 必须排在 kill 之前：该服务多半带
    `Restart=always`，只 kill 进程会被 systemd 按老参数（不带 -c）立刻拉回来 ——
    界面就会看到「点了停止，进程还在」。停服务只停本次、不 disable，重启机器后自启照旧。

    命令**不拼 `cd SDK 目录`**：停止与工作目录无关，SDK 目录被改名/删掉时
    cd 失败会把后面的 kill 一起带走（`;` 之前的分号链遇 cd 失败仍继续，但整条
    命令仍可能因 sudo 口令路径差异而不稳），这里干脆不依赖目录。
    """
    parts = [f"sudo systemctl stop sdk_autostart.service >{SDK_SERVICE_STOP_LOG} 2>&1 || true"]
    clean = [str(p) for p in (pids or []) if str(p).isdigit()]
    if clean:
        parts.append("sudo kill -9 " + " ".join(clean) + " 2>/dev/null || true")
    else:
        # 没拿到 PID 就什么都不杀：宁可让界面报「没停掉」，也不退回 pkill -f
        parts.append("echo '(没有可结束的 PID，未执行 kill)'")
    parts.append("sleep 1")
    return " ; ".join(parts)


def sdk_log_tail_cmd(lines: int = 30) -> str:
    """读 SDK 后台启动日志的末尾。启动失败时这是唯一能说清原因的来源。"""
    return f"tail -n {int(lines)} {SDK_RUN_LOG} 2>/dev/null || echo '(没有启动日志)'"


# --------------------------------------------------------------------------
# 嵌入式服务：标零收尾的「重启 SDK」= 常用工具页的「重启嵌入式」
#   `sudo systemctl restart sdk_autostart.service --no-block`（同 unit、同参数）。
# ⚠️ 与 `build_sdk_start_cmd`（手工 kill 后 setsid run.sh -c）**不是一回事**：
#    标零验证要的是服务按自己的配置整体重启、重新加载 YAML 后回零。
# --------------------------------------------------------------------------
def restart_embedded_cmd() -> str:
    """与常用工具页 `_on_restart_embedded` 逐字一致：`systemctl restart … --no-block`。"""
    return f"sudo systemctl restart {EMBEDDED_SERVICE} --no-block"


def embedded_state_cmd() -> str:
    """读服务状态（`is-active` 不需要 sudo）。"""
    return f"systemctl is-active {EMBEDDED_SERVICE} 2>/dev/null"


def embedded_unit_cmd() -> str:
    """unit 是否存在（现场有的机器只装了 SDK，没有这个 service）。"""
    return f"systemctl cat {EMBEDDED_SERVICE} 2>&1 | head -5"


def embedded_log_cmd(lines: int = 20) -> str:
    """服务最近日志：重启失败时唯一能看到真因的地方。"""
    return f"journalctl -u {EMBEDDED_SERVICE} -n {int(lines)} --no-pager 2>&1"


def cgroup_probe_cmd(pids) -> str:
    """读若干 PID 的 cgroup 归属，用来区分「服务拉起的」与「手工起的」。

    ⚠️ 只看进程名分不出来：手工 `./run.sh -c` 与服务 `run.sh` 都会起同名的
    zjhrobotsdkproject 主程序。cgroup 里带 `sdk_autostart.service` 的才是服务
    自己的（restart 会接管），其余才需要在 restart 前手工 kill。
    """
    ids = [str(p) for p in (pids or []) if str(p).strip()]
    if not ids:
        return "true"
    return " ; ".join(
        f"cat /proc/{p}/cgroup 2>/dev/null | sed 's#^#PID{p} #'" for p in ids)


def parse_cgroup_owner(text, unit: str = EMBEDDED_SERVICE) -> set[str]:
    """从 `cgroup_probe_cmd` 的输出里挑出属于该 unit 的 PID。"""
    owner: set[str] = set()
    for line in str(text or "").splitlines():
        line = line.strip()
        if not line.startswith("PID"):
            continue
        pid, _, rest = line.partition(" ")
        if unit in rest:
            owner.add(pid[3:])
    return owner


# 重启失败归因：`is-active` 只会回 activating/failed，具体原因只在 unit 日志里。
_EMBEDDED_FAIL_HINTS = (
    ("程序已经运行",
     "还有残留的 SDK 主程序占着电控。点步骤 1 的「停止 SDK」把进程清干净，"
     "再点「重启嵌入式」；或按日志里的 PID 手工 sudo kill -9 后重试"),
    ("already running",
     "还有残留的 SDK 主程序占着电控。先清掉残留进程（步骤 1「停止 SDK」）再重启"),
    ("address already in use",
     "端口/设备被占用：多半是上一个 SDK 进程没退干净，先「停止 SDK」再重启"),
    ("no such file",
     "run.sh 或主程序路径不存在：确认 SDK 目录与安装包版本，路径见 unit 的 ExecStart"),
    ("permission denied",
     "权限不足：unit 的 User/Group 与 SDK 目录属主不一致，需现场核对"),
)


def embedded_fail_hint(log_text: str) -> str:
    """从 unit 日志里挑出可执行的处理建议；认不出返回空串。"""
    low = str(log_text or "").lower()
    for key, hint in _EMBEDDED_FAIL_HINTS:
        if key.lower() in low:
            return hint
    return ""


# `systemctl restart --no-block` 只代表「已下发」。现场 unit 是 Type=forking +
# TimeoutStartSec=infinity，正常也要 20–40 秒才 active；旧版等 25 s，新版曾只等 5 s
# 就判失败（现场「状态 activating」误报）。这里统一给 60 s。
EMBEDDED_WAIT_SEC = 60.0

_EMBEDDED_TEXT = {
    "active": "active（已就绪）",
    "running": "running（主程序已就绪；该 unit 是 Type=forking 常驻脚本，"
               "systemd 会一直显示 activating）",
    "activating": "activating（启动中，尚未就绪）",
    "inactive": "inactive（未运行）",
    "deactivating": "deactivating（正在停止）",
    "failed": "failed（启动失败）",
    "unknown": "unknown（读不到状态）",
}


def embedded_state_text(state) -> str:
    """状态中文说明（日志/表格里直接给人看）。"""
    key = str(state or "").strip()
    return _EMBEDDED_TEXT.get(key, key or "unknown")


def embedded_effective_state(state, main_pids=None) -> str:
    """把 systemd 的 `is-active` 换算成「实际能不能用」。

    ⚠️ 现场（11/26 18:12 实测）这台机器的 unit 是：

        Type=forking
        TimeoutStartSec=infinity
        ExecStart=…/run.sh          # run.sh 前台常驻，不 fork 退出

    `Type=forking` 要等启动脚本 fork 完自己退出才算 start 完成。run.sh 偏不退出
    （PID 55298/55319/55503 一直在），于是 `is-active` **永远是 activating**，
    哪怕主程序 55629 已经加载 robotfull.yaml 在跑电控。旧版与上一版都拿
    `active` 当成功判据 → 现场每次都报「状态 activating」，实际早就重启好了。

    判据因此改成：`is-active == active`，或「SDK 主程序在跑」→ running。
    两者都算重启成功；`running` 额外说明 unit 语义，避免下次又被误读成失败。
    """
    st = str(state or "").strip()
    if st == "active":
        return "active"
    if main_pids and st in ("", "unknown", "activating", "active"):
        return "running"
    return st or "unknown"



_EMBEDDED_STATES = ("active", "activating", "deactivating", "inactive", "failed")


def parse_embedded_state(out) -> str:
    """归一化 `systemctl is-active` 的输出。

    ⚠️ 认不出就返回 `unknown`，**绝不把空输出当成 active** ——
       那和第 103 章「假退出码」是同一类错误：会谎报「已重启」。
    """
    for line in str(out or "").splitlines():
        t = line.strip().lower()
        if not t:
            continue
        if t == "reloading":
            return "active"
        if t in _EMBEDDED_STATES:
            return t
        if t.startswith("unknown") or "could not be found" in t:
            return "unknown"
    return "unknown"


# 启动失败归因：操作员看到「未检测到」根本无从下手，日志里通常已写明原因。
_SDK_START_HINT_RULES = (
    # ⚠️ 现场最常见的一条：SDK 主程序已经在跑，run.sh 会直接退出并打印
    #    「zjhrobotsdkproject 程序已经运行，请先退出程序后(sudo kill -9 2227)再试」
    #    日志里连 PID 都给了，照着 kill 就行，不必再猜。
    (("程序已经运行", "已经在运行", "请先退出程序"),
     "SDK 主程序已经在运行（日志里那个 sudo kill -9 <PID> 就是它）；"
     "再点一次「运行 SDK」会按 PID 精确结束它并以 -c 重新拉起，"
     "也可以直接照日志里的命令手动 kill 后重试"),
    (("address already in use", "bind:", "already running"),
     "端口/设备被占用：SDK 可能已经在跑，或中间件 zj_humanoid.service 占着；"
     "先点「重启 SDK」，仍不行就 sudo systemctl stop zj_humanoid.service 后重试（手册 TABLE 14）"),
    (("a terminal is required", "no tty", "askpass", "sudo:", "password"),
     "sudo 卡在口令上：本次没能免密提权。请在登录页填「小脑」口令后重试，"
     "或把上面 [CMD] 原文复制到终端手动执行"),
    (("command not found", "未找到命令", "not found"),
     "远端找不到命令：确认「安装目标目录」就是含 run.sh 的 SDK 目录，"
     "并 cat run.sh 看首行解释器是否装了"),
    (("no such file", "cannot open", "not exist", "没有那个文件"),
     "缺文件：SDK 目录里没有 run.sh，或 run.sh 引用的脚本/配置缺失；先确认「安装目标目录」"),
    (("permission denied", "operation not permitted", "拒绝"),
     "权限不足：本页命令已带 sudo，若仍被拒，检查 SDK 目录属主与挂载是否只读"),
)


def sdk_start_hint(log_text) -> str:
    """按启动日志给一句可执行的排查方向；匹配不到返回空串（不猜）。"""
    low = (log_text or "").lower()
    if not low.strip():
        return ""
    for keys, hint in _SDK_START_HINT_RULES:
        for k in keys:
            if k in low:
                return hint
    return ""


def cat_yaml_cmd(rel_path: str = ROBOTFULL_YAML) -> str:
    return _prefix() + f"cat {rel_path}"


def with_exit_probe(cmd: str) -> str:
    """按工程规范在**新的一行**追加退出码探针。

    ⚠️ 不能用 `;` 拼在同一行（$? 会取到别的东西），也不能在命令里写 exit
    （探针根本执行不到）。PTY 下 stderr 会被并进 stdout，只有 $? 可信。
    """
    return f"{cmd}\necho {EXIT_MARK}:$?"


def parse_exit_code(text: str) -> int | None:
    """从流式输出里捞真实退出码；取不到返回 None（调用方必须判为「未知」）。"""
    if not text:
        return None
    found = re.findall(rf"{re.escape(EXIT_MARK)}:\s*(\d+)", text)
    return int(found[-1]) if found else None


# --------------------------------------------------------------------------
# robotfull.yaml 解析（手册截图 P33/P42/P51 的关节块结构）
# --------------------------------------------------------------------------
_BLOCK_RE = re.compile(r"^\s*-\s*([A-Za-z_][A-Za-z0-9_]*)\s*:\s*$")
_FIELD_RE = re.compile(r"^\s+([A-Za-z_][A-Za-z0-9_]*)\s*:\s*([^#]*?)\s*$")


def parse_joint_yaml(text: str) -> dict:
    """按 '- <jointName>:' 分块解析，返回 {joint: {field: value}}。"""
    blocks: dict[str, dict[str, str]] = {}
    current = None
    for line in (text or "").splitlines():
        m = _BLOCK_RE.match(line)
        if m:
            current = m.group(1)
            blocks[current] = {}
            continue
        if current is None:
            continue
        f = _FIELD_RE.match(line)
        if f:
            blocks[current][f.group(1)] = f.group(2).strip()
    return blocks


def _num(value) -> float | None:
    try:
        return float(str(value).strip())
    except (TypeError, ValueError):
        return None


def verify_limits(parsed: dict, joint_names, tolerance: float = VERIFY_TOLERANCE_DEG) -> dict:
    """按手册 P32 核对 URDF 限位与自动测量限位的偏差。

    截图 P33 把 openModeMaxLimit/MinLimit 标为「URDF」、
    zeroToMaxOffset/ZeroToMinOffset 标为「自动测量结果」，故逐关节比较两组。
    结果只作辅助核对：四个原始值一并返回，最终仍以现场确认 + 肉眼回零为准。
    """
    rows, missing, bad = [], [], []
    for name in joint_names:
        d = parsed.get(name)
        if not d:
            missing.append(name)
            continue
        pairs = (
            ("Max", d.get("openModeMaxLimit"), d.get("zeroToMaxOffset")),
            ("Min", d.get("openModeMinLimit"), d.get("zeroToMinOffset")),
        )
        for side, urdf, measured in pairs:
            u, m = _num(urdf), _num(measured)
            if u is None or m is None:
                bad.append(f"{name}.{side} 字段缺失或非数值 (URDF={urdf}, 测量={measured})")
                continue
            diff = abs(u - m)
            rows.append({
                "joint": name, "side": side, "urdf": u, "measured": m,
                "diff": round(diff, 4), "over": diff > tolerance,
            })
    return {
        "rows": rows,
        "over": [r for r in rows if r["over"]],
        "missing": missing,
        "bad": bad,
        "tolerance": tolerance,
    }


def format_verify_report(result: dict) -> str:
    lines = [f"验证判据：URDF 限位与自动测量限位偏差 ≤ {result['tolerance']} 度（手册 P32）"]
    if not result["rows"]:
        lines.append("未解析到任何可比对的关节字段。")
    else:
        lines.append(f"{'关节':<22}{'方向':<6}{'URDF':>10}{'测量':>10}{'偏差':>10}  判定")
        for r in result["rows"]:
            lines.append(f"{r['joint']:<22}{r['side']:<6}{r['urdf']:>10.2f}"
                         f"{r['measured']:>10.2f}{r['diff']:>10.2f}  "
                         + ("超差" if r["over"] else "OK"))
    if result["over"]:
        lines.append("")
        lines.append("超差关节（需重测该关节；2 次仍不满足判为异常）: "
                     + ", ".join(sorted({r["joint"] for r in result["over"]})))
    for name in result["missing"]:
        lines.append(f"[WARN] YAML 中未找到关节块: {name}")
    for msg in result["bad"]:
        lines.append("[WARN] " + msg)
    lines.append("")
    lines.append("注：判据按手册 P32 与截图字段实现，仅供辅助核对；"
                 "若现场口径不同请调整 VERIFY_TOLERANCE_DEG 或比较字段，"
                 "最终以重启 SDK 后肉眼回零为准。")
    return "\n".join(lines)


# --------------------------------------------------------------------------
# TABLE 8：按关节块精确改写 zeroSide（手册 P41「需要修改 yaml 中配置」）
# --------------------------------------------------------------------------
def zero_side_plan(model: str, joint_names=None) -> dict[str, int]:
    """生成该机型应选关节的 zeroSide 目标值；未列入 TABLE 8 的关节为双向 0。"""
    key, status = normalize_model(model)
    if status != "ok" or key is None:
        return {}
    rules = ZERO_SIDE_RULES.get(key, {})
    names = list(joint_names) if joint_names else [n for _, n in joints_for_model(model)]
    return {n: int(rules.get(n, 0)) for n in names}


def build_zero_side_patch_script(plan: dict[str, int]) -> str:
    """生成远端 python3 脚本文本。

    只改「关节块内」的 zeroSide 行；任何一个目标关节找不到块或找不到
    zeroSide 字段，就整体不写并回报错误（绝不留下半套配置）。
    写前备份为 <file>.naviai.bak.<时间戳>。
    """
    payload = json.dumps({str(k): int(v) for k, v in plan.items()}, ensure_ascii=False)
    return f'''# -*- coding: utf-8 -*-
# 由 NAVIAI 标零页生成：按《自动测量和标零生产操作手册》TABLE 8 写 zeroSide
import json, os, re, shutil, time
PLAN = json.loads({payload!r})
CANDIDATES = {list(YAML_CANDIDATES)!r}
MARK = {PATCH_MARK!r}
BLOCK = re.compile(r"^\\s*-\\s*([A-Za-z_][A-Za-z0-9_]*)\\s*:\\s*$")
FIELD = re.compile(r"^(\\s*)zeroSide\\s*:\\s*[^#\\s]+(\\s*(?:#.*)?)$")

def locate(lines):
    spans = {{}}
    starts = [(i, BLOCK.match(l).group(1)) for i, l in enumerate(lines) if BLOCK.match(l)]
    for pos, (i, name) in enumerate(starts):
        end = starts[pos + 1][0] if pos + 1 < len(starts) else len(lines)
        spans[name] = (i, end)
    return spans

result = {{"ok": False, "file": "", "changed": [], "errors": [], "notes": [],
           "backup": "", "others": []}}
usable = []
for rel in CANDIDATES:
    path = os.path.join({SDK_DIR!r}, rel) if rel.startswith("./") else rel
    path = os.path.normpath(path)
    if not os.path.isfile(path):
        result["notes"].append("候选文件不存在: " + path)
        continue
    with open(path, "r", encoding="utf-8", errors="replace") as fh:
        lines = fh.read().splitlines(keepends=True)
    if any(FIELD.match(l.rstrip("\\n")) for l in lines):
        usable.append((path, lines))
    else:
        result["notes"].append("候选文件内没有 zeroSide 字段: " + path)

if not usable:
    result["errors"].append("未找到含 zeroSide 字段的 YAML 配置文件")
    print(MARK + json.dumps(result, ensure_ascii=False))
    raise SystemExit(0)

path, lines = usable[0]
result["file"] = path
if len(usable) > 1:
    result["others"] = [p for p, _ in usable[1:]]
spans = locate(lines)
errors = []
edits = []
for name, target in PLAN.items():
    if name not in spans:
        errors.append("找不到关节块: " + name)
        continue
    a, b = spans[name]
    hits = [i for i in range(a, b) if FIELD.match(lines[i].rstrip("\\n"))]
    if len(hits) != 1:
        errors.append("关节 %s 块内 zeroSide 行数=%d" % (name, len(hits)))
        continue
    i = hits[0]
    m = FIELD.match(lines[i].rstrip("\\n"))
    old = re.search(r"zeroSide\\s*:\\s*([^#\\s]+)", lines[i]).group(1)
    newline = m.group(1) + "zeroSide: " + str(target) + m.group(2) + "\\n"
    edits.append((i, newline, name, old, int(target)))

if errors:
    result["errors"].extend(errors)
    print(MARK + json.dumps(result, ensure_ascii=False))
    raise SystemExit(0)

backup = path + ".naviai.bak." + time.strftime("%Y%m%d_%H%M%S")
shutil.copy2(path, backup)
result["backup"] = backup
for i, newline, name, old, target in edits:
    lines[i] = newline
    result["changed"].append({{"joint": name, "from": old, "to": target}})
with open(path, "w", encoding="utf-8") as fh:
    fh.writelines(lines)
result["ok"] = True
print(MARK + json.dumps(result, ensure_ascii=False))
'''


def zero_side_patch_cmd(script: str) -> str:
    """把脚本 base64 后经 stdin 交给 sudo python3 -，避开多层引号转义。"""
    import base64
    b64 = base64.b64encode(script.encode("utf-8")).decode("ascii")
    return f"echo {b64} | base64 -d | sudo python3 -"


def parse_patch_result(text: str) -> dict:
    if not text:
        return {"ok": False, "errors": ["远端脚本无输出"]}
    for line in reversed((text or "").splitlines()):
        line = line.strip()
        if line.startswith(PATCH_MARK):
            try:
                return json.loads(line[len(PATCH_MARK):])
            except Exception as exc:
                return {"ok": False, "errors": [f"结果解析失败: {exc}"]}
    return {"ok": False, "errors": ["远端脚本未返回结果标记，配置未确认"]}


def format_zero_side_plan(model: str, plan: dict[str, int], parsed: dict | None = None) -> str:
    """给界面显示的「按手册 TABLE 8」对照表。"""
    lines = [f"机型 {model} 的单向标零配置（手册 TABLE 8）:",
             f"{'关节':<24}{'应设':<10}{'当前':<10}说明"]
    for name, target in sorted(plan.items(), key=lambda kv: (-kv[1], kv[0])):
        cur = ""
        if parsed and name in parsed:
            cur = parsed[name].get("zeroSide", "")
        note = "碰外壳，单向标零" if target else "双向"
        label = f"{target}({ZERO_SIDE_LABEL.get(target, '?')})"
        lines.append(f"{name:<24}{label:<12}{str(cur):<10}{note}")
    return "\n".join(lines)
