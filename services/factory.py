"""08 工厂测试的服务层 —— 9 个测试项的真实执行口。

每个方法都只在有对应连接时才动手，取不到就如实报 `-` / `未连接`，
不给假数据（工厂报告要签字，假数据比空值更危险）。

| 步骤 | 依赖 | 主要命令 / 话题 |
|------|------|-----------------|
| 1 软件模块检查 | SSH 大脑 | `/etc/nv_tegra_release`、`dpkg nvidia-l4t-core`、`/etc/os-release` … |
| 2 中间件控制 | SSH 大脑 | `docker ps`、`compose` 路径、`ss -ltn` 11311、`pgrep BrainSense` |
| 3 上肢 MoveJ | SSH 小脑 | `/tmp/naviai_fat/fat_mw_upperlimb_movej.py --model` |
| 4 灵巧手 | SSH 小脑 | `/tmp/naviai_fat/fat_mw_dexhand.py --model` |
| 5 手指压力 | ROS | `hand/finger_pressures/{left,right}` |
| 6 六维力 | ROS | `hand/wrist_force_sensor/{left,right}` |
| 7 语音播报 | SSH + ROS | `pactl list short sinks`、`audio/media_play` 服务 |
| 8 相机图像 | ROS | `sensor_msgs/Image` / `CompressedImage` |
| 9 底盘移动 | ROS | 发布 `geometry_msgs/Twist` 到 `/cmd_vel` |
"""

from __future__ import annotations

import base64
import json
import os
import re
import shlex
import subprocess
import threading
import time

from PyQt6.QtCore import QObject, pyqtSignal
from PyQt6.QtGui import QImage

from core import robot_models as RM
from core.app_paths import writable_dir
from core.host_home import HOME_SMALL, home_of
from services import joint_control as JC

FAT_DIR = "/tmp/naviai_fat"
FAT_ROOT = f"{FAT_DIR}/Humanode_Naviai-main"
#: 远端放脚本的目录。放 `testcase/pico` 而不是以前的 `testcase/wa2/fat`：
#: 那是**官方** pytest 版的目录，把我们的直跑版传进去等于覆盖原厂脚本，
#: 现场日志里会出现 `cd .../testcase/wa2/fat && --model WA1` 这种自相矛盾的路径。
#: 直跑版不 import pylib、也不靠 `__file__/../../..` 找数据（data-dir 显式传），
#: 所以放哪一层都行。
FAT_RUN_DIR = f"{FAT_ROOT}/testcase/pico"
#: 运行环境版本。**改了 `FAT_RUNTIME_FILES` / 部署命令就必须 +1**：marker 名带版本，
#: 否则现场那个旧的 `.runtime_ok` 会让新文件永远不重传（曾漏掉 WA1 配置就是这样）。
#: v3：补 `data/U2_WA1`（原厂新包把 U2 单列），并把三份限位表换成 2026-11 新版。
#: v4：运行目录改成 `testcase/pico`，并清掉以前误传到 `testcase/wa2/fat` 的直跑版。
FAT_RUNTIME_VERSION = 4
FAT_MARK = f"{FAT_ROOT}/.runtime_ok_v{FAT_RUNTIME_VERSION}"
#: 运行环境只需要这些；20 MB 的 npz 动作库脚本用不到，不要传。
#: ⚠️ 三份机型配置 **必须都带**：脚本按 `--data-dir` 读自己那份，
#:    少一份该机型在第 3 步会直接「找不到 joint_definite.yaml」，一个动作都跑不了。
#:    WA1：7 关节臂 + Waist + Lifting_Z；WA2：8 关节臂（多 Chest_Z）+ 双关节升降；
#:    U2_WA1：与 WA1 同关节表（原厂单独目录，动作序列也相同）。
FAT_RUNTIME_FILES = (
    "data/WA1/movej.yaml",
    "data/WA1/joint_definite.yaml",
    "data/U2_WA1/movej.yaml",
    "data/U2_WA1/joint_definite.yaml",
    "data/WA2/movej.yaml",
    "data/WA2/joint_definite.yaml",
    "data/hand/gesture.yaml",
    "data/hand/joint_limit.yaml",
)
#: 三套动作序列的步数（与 testcase/pico 里 plan_wa1 / plan_wa2 / plan_u2 对齐，
#: 仅用于界面展示，由 `_design/check_fat_plans.py` 钉住；真正下发的是脚本里那份）。
#: U2 与 WA1 同为 37 步（官方两个脚本除节点名外一致）。
FAT_PLAN_STEPS = {"WA1": 37, "WA2": 40, "U2": 37}
FAT_SCRIPTS = {
    "movej": ("fat_mw_upperlimb_movej.py", "Humanode_Naviai-main/testcase/pico/fat_mw_upperlimb_movej.py"),
    "dexhand": ("fat_mw_dexhand.py", "Humanode_Naviai-main/testcase/pico/fat_mw_dexhand.py"),
}


def fat_model(model: str) -> str:
    """机型 → 出厂脚本口径（WA1 / WA2 / U2）；不支持或认不出返回空串。

    口径统一走 `core.robot_models.fat_family()`（机型事实只有那一处）：
      * `WA1*`   → WA1
      * `U2*`    → **U2**（原厂新包单独给了 `testcase/u2` 与 `data/U2_WA1`；
                    动作序列与 WA1 逐条相同，但配置目录与报告口径单列）
      * `WA2*`（含 `WA2-LS`）→ WA2（WA2-LS 是衍生型号，不单列）
    `I2` / `I3` 原厂没有出厂脚本 → 返回空串，由 `fat_supported()` 拦在门口。
    **绝不兜底成 WA2**：机型不匹配还在真机上下发 movej 会真动机械臂。
    """
    return RM.fat_family(model)


def fat_supported(model: str) -> bool:
    """该机型是否支持工厂测试（I2 / I3 暂不支持）。"""
    return RM.fat_supported(model)


def fat_data_dir(model: str) -> str:
    """机型 → 小脑上的配置目录名（`U2` → `U2_WA1`，其余同母型号）。"""
    return RM.fat_data_dir(model)


def fat_model_note(model: str) -> str:
    """只给「不支持」的机型一句原因；支持的机型返回空串（不做多余区分）。"""
    if RM.fat_supported(model):
        return ""
    m = str(model or "").strip().upper()
    if not m:
        return "机型未识别，请先在状态监控读回机型后再做工厂测试"
    return f"{m} 暂不支持工厂测试（原厂未提供出厂测试脚本，仅 WA1 / WA2 系列可用）"

#: 大脑上 BrainSense 的 launch.sh 可能在的目录（相对家目录，按命中概率排序）。
#: 现场机器装法不统一：有的在 `~/navi_project`（中间件工程根），有的在
#: `~/test-tools/BrainSense/scripts`。旧版 `_brainsense_remote_launch_command()`
#: 就是按这份候选表逐个探的 —— 写死单一路径会有机器直接「找不到脚本」。
BRAINSENSE_LAUNCH_DIRS = (
    "navi_project",
    "test-tools/BrainSense/scripts",
    "test-tools/BrainSense",
    "BrainSense/scripts",
    "BrainSense",
    "source/test-tools/BrainSense/scripts",
    "navi_project/test-tools/BrainSense/scripts",
)


#: BrainSense GUI 的进程探测。
#:
#: ⚠️ 不能用 `pgrep -af BrainSense`：`~/BrainSense/scripts/launch.sh` 里是
#: `cd ~/BrainSense/ui && ./main.py`，进程命令行就是 `./main.py`（或裸 python + 相对路径），
#: **一个 BrainSense 字样都没有** —— 现场点了「启动 GUI」、窗口已弹出来，
#: 探测照样报「未启动 / 未通过」（2026-11-27 现场复现）。
#: 正确口径是按**进程工作目录**归属：GUI 的 cwd 必然是 `<某处>/BrainSense/ui`。
#: `main[.]py` 是为了不让这条命令**自己**（`bash -c` 的 cmdline 里含同样的字面量）
#: 被 pgrep 命中；即便命中也过不了 cwd 判定，双保险。
BRAINSENSE_PROC_CMD = (
    "for p in $(pgrep -f 'python|main[.]py' 2>/dev/null || true); do "
    "c=$(readlink -f /proc/$p/cwd 2>/dev/null || true); "
    'case "$c" in *BrainSense*) echo "$p|$c";; esac; '
    "done | head -3"
)


def brainsense_first_proc(out: str) -> str:
    """从 BRAINSENSE_PROC_CMD 的输出里取第一条，拼成给人看的「pid 1234 · 路径」。"""
    for line in (out or "").splitlines():
        line = line.strip()
        if not line:
            continue
        pid, _, cwd = line.partition("|")
        pid, cwd = pid.strip(), cwd.strip()
        # 只显示 BrainSense 之后的部分，`/home/naviai/BrainSense/ui` → `BrainSense/ui`
        short = cwd[cwd.rfind("BrainSense"):] if "BrainSense" in cwd else cwd
        return f"pid {pid} · {short}" if pid else short
    return ""


def brainsense_running(out: str) -> bool:
    return bool(brainsense_first_proc(out))


# ---------------------------------------------------------------- 扬声器 / 音量
#: 现场 `get_devices_list` 回的是「声卡名 + (hw:c,d)」，而 /speaker 节点的
#: `set_volume` 只认能解析出声卡索引的名字（`plughw:3,0`）。原版界面提示里那句
#: 「也可直接手输设备名（如 plughw:3,0）」就是这个原因 —— 现场报
#: `无法根据设备名 'UAC1.0 Device: USB Audio (hw:3,0)' 解析到声卡索引`。
_HW_IN_NAME = re.compile(r"(?:plughw|hw)\s*:\s*(\d+)(?:\s*,\s*(\d+))?")
#: amixer 上可能承载音量的控件名（与 BrainSense `audio_play._find_speaker_device` 同序）
AMIXER_VOLUME_CONTROLS = ("Headphone Playback Volume", "Master",
                          "Speaker", "PCM Playback Volume")


#: 设备列表里那句「上一次使用的设备:XXX」的识别（现场中英文/全半角/带括号都见过）。
#: 分隔符（`:` `：` `=`）必须**可选**：`上一次使用的设备 plughw:3,0` 里第一个冒号
#: 是设备名自带的，按「第一个冒号切」会切成 `3,0`。
_LAST_USED_RE = re.compile(
    r"^[\s\[\]【】()（）]*"
    r"(?:上一次使用|上次使用|last[\s_-]*used)"
    r"\s*(?:的)?\s*(?:设备|device)?"
    r"\s*[:：=]?\s*"
    r"(?P<name>.+?)\s*$",
    re.IGNORECASE,
)
_LAST_USED_HEAD = ("上一次使用", "上次使用", "last used", "last-used", "last_used")


def parse_speaker_devices(raw) -> tuple[list[str], str]:
    """拆 `get_devices_list` 的 devicelist → (设备名列表, 上一次使用的设备)。

    与原版 1.0.2 `_parse_speaker_devices()` 同一口径：服务会把
    「上一次使用的设备:YUNJI31993Ultra」这种**说明项**一起塞进列表，它不是
    可选设备名，要单独抽出来做预选。

    与旧实现的差别有两点，都是现场踩出来的：
      ① 说明项不一定以「上一次使用的设备」开头（有 `[上一次使用的设备]`、
         英文 `Last used device:` 等写法），这里按「包含关键字」判；
      ② 上一次使用的名字**未必出现在列表里**（列表给的是
         `UAC1.0 Device: USB Audio (hw:3,0)`，而记录是声卡短名）。旧实现
         `if last_used in rows` 才插到首位，不成立就直接丢掉 —— 现场看到框里
         永远是「按排序的第一个」。这里无条件保留 last_used，由调用方决定展示。
    """
    devices: list[str] = []
    last_used = ""
    for item in raw or []:
        name = str(item or "").strip()
        if not name:
            continue
        norm = name.replace("：", ":")
        low = norm.lower()
        if any(head in low for head in _LAST_USED_HEAD):
            m = _LAST_USED_RE.match(norm)
            value = m.group("name") if m else ""
            value = value.strip().strip("[]【】()（） ").strip()
            if value:
                last_used = value
            continue
        if name not in devices:
            devices.append(name)
    if last_used:
        if last_used in devices:
            devices.remove(last_used)
        devices.insert(0, last_used)
    return devices, last_used


def alsa_plughw(name: str) -> str:
    """从设备名/报错里抽出 `plughw:c,d`；抽不到返回空串。"""
    m = _HW_IN_NAME.search(str(name or ""))
    if not m:
        return ""
    return f"plughw:{m.group(1)},{m.group(2) or 0}"


def _aplay_cards(text: str) -> list[tuple[str, str]]:
    """解析 `aplay -l` → [(card 号, '声卡名 设备名'), ...]。"""
    cards: list[tuple[str, str]] = []
    for line in (text or "").splitlines():
        m = re.match(r"card\s+(\d+):\s*([^\[]*)\[([^\]]*)\][^:]*:\s*([^\[]*)\[([^\]]*)\]",
                     line)
        if not m:
            continue
        card = m.group(1)
        desc = " ".join(x.strip() for x in (m.group(3), m.group(5)) if x.strip())
        cards.append((card, f"{m.group(2).strip()} {desc}".strip()))
    return cards


def pick_amixer_numid(controls_text: str) -> str:
    """从 `amixer controls` 里挑音量控件的 numid（挑不到返回空串）。"""
    found: dict[str, str] = {}
    for line in (controls_text or "").splitlines():
        m = re.search(r"numid=(\d+),\s*iface=[^,]+,\s*name='([^']+)'", line)
        if not m:
            continue
        numid, cname = m.group(1), m.group(2)
        for want in AMIXER_VOLUME_CONTROLS:
            # 精确匹配优先，其次子串（`Master Playback Volume` 也认）
            if cname == want:
                return numid
            if want in cname:
                found.setdefault(want, numid)
    for want in AMIXER_VOLUME_CONTROLS:
        if want in found:
            return found[want]
    return ""


def amixer_volume_pct(cget_text: str) -> str:
    """`amixer cget` 输出 → `'50%'`（values 最后一个是当前值，max 是满量程）。"""
    vals = re.findall(r"values=([\d,\s]+)", cget_text or "")
    maxs = re.findall(r"max=(\d+)", cget_text or "")
    if not vals or not maxs:
        return ""
    try:
        cur = int(vals[-1].split(",")[-1].strip())
        top = int(maxs[0])
        if top <= 0:
            return ""
        return f"{int(cur / top * 100)}%"
    except (ValueError, IndexError):
        return ""


def brainsense_launch_script(front: bool = True) -> str:
    """拼「定位 launch.sh 并启动」的远端脚本（POSIX sh，可直接喂 `bash -c`）。

    :param front: True = 前台 `exec`（X11 通道必须这样：会话一断窗口就没了）；
                  False = `nohup` 后台（没有 X server 时的兜底）。

    只在候选目录里逐个判 `-f launch.sh`，全落空才 `find $HOME -maxdepth 6`
    兜一次 —— 全盘 find 在 Orin 上要好几秒，能不用就不用。
    """
    dirs = " ".join(f'"$HOME/{d}"' for d in BRAINSENSE_LAUNCH_DIRS)
    tail = ("exec ./launch.sh" if front else
            "nohup ./launch.sh >/tmp/brainsense.log 2>&1 & echo started")
    return (
        'DIR=""; '
        f"for d in {dirs}; do "
        'if [ -f "$d/launch.sh" ]; then DIR="$d"; break; fi; '
        "done; "
        'if [ -z "$DIR" ]; then '
        'f=$(find "$HOME" -maxdepth 6 -type f -path "*/BrainSense/scripts/launch.sh" '
        "2>/dev/null | head -n 1); "
        '[ -n "$f" ] && DIR=$(dirname "$f"); '
        "fi; "
        'if [ -z "$DIR" ]; then echo "[ERR] 未找到 BrainSense 的 launch.sh"; exit 3; fi; '
        'echo "[INFO] launch.sh: $DIR"; cd "$DIR" || exit 4; '
        "chmod +x ./launch.sh 2>/dev/null; "
        "export QT_X11_NO_MITSHM=1 QT_AUTO_SCREEN_SCALE_FACTOR=0; "
        + tail
    )

PRESSURE_TOPICS = {
    "left": "/zj_humanoid/hand/finger_pressures/left",
    "right": "/zj_humanoid/hand/finger_pressures/right",
}

#: 手指压力 6 通道的名字别名（1.5.0 起消息多带 `string[] name`，顺序不再保证）
_FINGER_ALIASES = (
    ("拇指", "thumb"),
    ("食指", "index"),
    ("中指", "middle"),
    ("无名指", "ring"),
    ("小指", "pinky", "little"),
    ("掌心", "palm"),
)

#: 步骤5 的小脑直读脚本（rosbridge 收不到自定义消息时用）。
#: 在小脑上按 ROS 环境跑：订阅 → 每 100 ms 打一行 JSON，最多 `secs` 秒自退。
PRESSURE_SSH_SCRIPT = r'''
import json, sys, time
import rospy
from hand.msg import PressureSensor

secs = float(sys.argv[1]) if len(sys.argv) > 1 else 20.0
topics = json.loads(sys.argv[2])
state = {}

def make(side):
    def cb(msg):
        try:
            state[side] = {"pressure": [float(v) for v in msg.pressure],
                           "name": [str(v) for v in (getattr(msg, "name", None) or [])]}
        except Exception:
            pass
    return cb

rospy.init_node("naviai_pressure_probe", anonymous=True, disable_signals=True)
for side, topic in topics.items():
    rospy.Subscriber(topic, PressureSensor, make(side), queue_size=1)
end = time.time() + secs
while time.time() < end:
    for side in topics:
        item = state.get(side)
        if item:
            print(json.dumps({"side": side, "pressure": item["pressure"],
                              "name": item["name"]}, ensure_ascii=False), flush=True)
    time.sleep(0.1)
print("__DONE__", flush=True)
'''


def align_pressure(values, names=None) -> list[float]:
    """按 `name` 把压力值归位到 6 个标准通道（旧版 `_align_finger_pressures` 同口径）。

    只有 6 个通道**全部**定位成功才重排，否则原样下标返回 —— 宁可保持旧口径，
    也不能把未知名字的数据错位（工厂报告要签字）。
    """
    vals = []
    for v in (values or []):
        try:
            vals.append(float(v))
        except (TypeError, ValueError):
            continue
    if not isinstance(names, (list, tuple)) or len(names) != len(vals) or len(vals) < 6:
        return vals
    pos: dict[int, int] = {}
    for i, raw in enumerate(names):
        key = str(raw or "").strip().lower()
        for idx, aliases in enumerate(_FINGER_ALIASES):
            if any(a.lower() in key for a in aliases):
                pos.setdefault(idx, i)
                break
    if len(pos) != 6:
        return vals
    return [vals[pos[j]] for j in range(6)]

FORCE_TOPICS = {
    "left": "/zj_humanoid/hand/wrist_force_sensor/left",
    "right": "/zj_humanoid/hand/wrist_force_sensor/right",
}
MEDIA_PLAY = "/zj_humanoid/audio/media_play"
# ⚠️ 仅作记录，**不再调用**：中间件 1.5.2 起 tts_service 能回 success 但不出声，
# 旧版与现版都统一走 media_play 播本地固定音频（见 play_audio()）。
TTS_SERVICE = "/zj_humanoid/audio/tts_service"
SPEAKER_LIST = "/zj_humanoid/audio/speaker/get_devices_list"
SPEAKER_SELECT = "/zj_humanoid/audio/speaker/select_device"
SPEAKER_VOLUME = "/zj_humanoid/audio/speaker/set_volume"
SPEAKER_GET_VOLUME = "/zj_humanoid/audio/speaker/get_volume"
SPEAKER_STOP = "/zj_humanoid/audio/speaker/stop"
# ⚠️ 步骤6 **不设判定阈值**（用户 2026-12-07 定）：原版 1.0.2 只累积显示每轴最大差，
# 从来不做合格/超差判定；先前按报告模板里的「±0.50 N」自行判过一版，实测偏严
# （静止重采 Fy 漂移 0.81 N 就判超差，见 _design/新旧版本功能对照与验收清单.md）。
# 现在只记录偏差，不再引入 FORCE_THRESHOLD，别再加回来。
CMD_VEL = "/jzhw/joy_ctrl"      # 原版底盘控制话题（geometry_msgs/Twist）
ROBOT_STOP = "/zj_humanoid/robot/set_robot_state/stop"
CHASSIS_HZ = 10

# 步骤 6：在中间件 YAML 的 hand: 段里插入/改写 enable_force_sensor: true。
# 用远端 python3 执行（不依赖 sed 的缩进处理），原样沿用原版脚本。
# ⚠️ 改前先落一份带时间戳的 .bak：这份 yaml 一旦被改坏，中间件整份配置读不出来，
#    六维力话题不发、后续步骤全测不出来。有 .bak 现场能一条 cp 回滚。
FORCE_SENSOR_SCRIPT = r'''
import re, sys, shutil, time
p = sys.argv[1]
with open(p, 'r', encoding='utf-8') as f:
    lines = f.readlines()
hand_idx = -1
hand_indent = 0
for i, ln in enumerate(lines):
    if re.match(r'^\s*hand\s*:\s*(#.*)?$', ln):
        hand_idx = i
        hand_indent = len(ln) - len(ln.lstrip(' '))
        break
if hand_idx < 0:
    raise RuntimeError('未找到 hand 配置段')
bak = p + '.bak.' + time.strftime('%Y%m%d_%H%M%S')
shutil.copy2(p, bak)
found = False
insert_idx = hand_idx + 1
for j in range(hand_idx + 1, len(lines)):
    cur = lines[j]
    stripped = cur.strip()
    if stripped and (len(cur) - len(cur.lstrip(' ')) <= hand_indent) and (not stripped.startswith('#')):
        break
    insert_idx = j + 1
    m = re.match(r'^([ \t]*enable_force_sensor[ \t]*:[ \t]*)(true|false)([ \t]*(?:#.*)?)?[ \t]*$', cur)
    if m:
        lines[j] = f"{m.group(1)}true{m.group(3) or ''}\n"
        found = True
        break
if not found:
    pad = ' ' * (hand_indent + 2)
    lines.insert(insert_idx, f"{pad}enable_force_sensor: true\n")
with open(p, 'w', encoding='utf-8') as f:
    f.writelines(lines)
# 写完立刻回读：yaml 能解析、hand.enable_force_sensor 真的是 true 才算成功。
# 任何一项不满足就从 .bak 恢复并报错 —— 宁可这一步失败，也不能留一份坏配置
# 在机器上（中间件读不出来 = 六维力话题消失 = 后续全测不出来）。
try:
    import yaml
    with open(p, 'r', encoding='utf-8') as f:
        doc = yaml.safe_load(f) or {}
    hand = doc.get('hand') or {}
    if str(hand.get('enable_force_sensor')).lower() != 'true':
        raise RuntimeError('回读 hand.enable_force_sensor 不是 true')
except ImportError:
    pass
except Exception as e:
    shutil.copy2(bak, p)
    raise RuntimeError('配置校验失败，已从备份恢复：%s' % e)
print('enable_force_sensor=true; bak=%s' % bak)
'''

STEP1_ITEMS = [
    ("Bootloader L4T", "l4t_boot"),
    ("RootFS L4T", "l4t_root"),
    ("Bootloader JetPack", "jp_boot"),
    ("RootFS JetPack", "jp_root"),
    ("操作系统", "os"),
    ("Linux 内核", "kernel"),
    ("CUDA", "cuda"),
    ("cuDNN", "cudnn"),
    ("ROBOT_TYPE", "robot_type"),
    ("ROBOT_NAME", "robot_name"),
    ("中间件版本", "mw_ver"),
    ("嵌入式版本", "embed_ver"),
    ("上肢版本", "upper_ver"),
    ("Orin 母盘版本", "orin_img"),
    ("Pico 母盘版本", "pico_img"),
    ("机器人状态", "robot_state"),
    ("软件集版本", "softset"),
]

COLOR_OK = "#34A853"
COLOR_ERR = "#EA4335"
COLOR_WARN = "#B06000"


def _ver(text: str, pattern: str = r"\d+(?:\.\d+)+") -> str:
    m = re.search(pattern, str(text or ""))
    return m.group(0) if m else ""


#: 步骤2 探测结果里算「通过」的取值（页面同口径，改这里要同步 pages/factory.STEP2_OK）
STEP2_OK = {"通过", "命中", "可达", "运行中", "正常"}

#: `docker compose` 的哪个动作对应界面上的哪个按钮
COMPOSE_ACTIONS = {"mw_down": "stop", "mw_up": "start", "restart": "restart"}

#: compose 项目名（`docker compose ls` / 容器标签都是这个）
COMPOSE_PROJECT = "navi_project"

#: compose 文件里写的是 `${VAR:?…}`（**缺了直接拒绝解析**），而现场并没有 `.env`：
#: 这些变量由厂商 `zj_humanoid.sh` 按机型注入登录 shell，非登录的 `bash -c`
#: 里全是空 → `docker compose stop` 直接 rc=1、一个容器都不停。所以动作前必须
#: 从**正在运行的容器**里把真值回读出来（机型换机器也不用改代码）。
COMPOSE_REQUIRED = ("ROS_MASTER_URI", "ROS_IP")
COMPOSE_OPTIONAL = ("SENSOR_IMAGE_TAG", "ROBOT_TYPE")

#: 机型 → compose profile（同厂商 `zj_humanoid.sh` 的 case 分支）
#: ⚠️ U2 的关节结构按 WA1 算，但**profile 是 h1**（厂商脚本：H1|U1|U2_WA1|U2-S|U2-D → h1），
#: 不能直接拿 `joint_family()` 套，所以先按型号字面判断。
COMPOSE_PROFILE_PREFIX = (("U2", "h1"), ("H1", "h1"), ("U1", "h1"),
                          ("WA1", "wa1"), ("WA2", "wa2"),
                          ("I2", "rx"), ("I3", "rx"))


def compose_profile_of(model: str) -> str:
    """机型 → compose profile（`wa1` / `wa2` / `rx` / `h1`），认不出返回空串。

    profile 决定 `perception` / `navigation` / `nviz` 这些机型专属服务是否参与，
    少了它 `stop` 只停基础服务、`start` 也起不全。
    """
    text = str(model or "").strip().upper().replace("_", "-")
    for prefix, profile in COMPOSE_PROFILE_PREFIX:
        if text.startswith(prefix):
            return profile
    return ""


def compose_env_probe_cmd() -> str:
    """读出运行中容器的环境变量（每行 `KEY=VALUE`，已去重）。"""
    return ("for c in $(docker ps --filter label=com.docker.compose.project="
            f"{COMPOSE_PROJECT} -q); do docker inspect -f "
            "'{{range .Config.Env}}{{println .}}{{end}}' \"$c\"; done "
            "| grep -E '^(" + "|".join(COMPOSE_REQUIRED + COMPOSE_OPTIONAL) + ")=' "
            "| sort -u")


def compose_action_cmd(action: str, env: dict | None = None,
                       profile: str = "") -> str:
    """大脑中间件的 compose 命令（旧版口径：`stop` / `start` / `restart`）。

    模板取自 `core.middleware_profile` 的 `service.commands`（两条：先
    `docker-compose`，失败再 `docker compose`），与旧版
    `_run_big_brain_middleware_compose` 完全一致；表里读不到时用同样的兜底。

    ``env`` / ``profile`` 会被拼成每个模板前面的 `export`：现场没有 `.env`，
    不带这些变量 compose 会在插值阶段就失败（见 ``COMPOSE_REQUIRED`` 注释）。
    """
    action = str(action or "").strip().lower()
    try:
        from core import middleware_profile as mwprof
        templates = tuple(mwprof.resolve("").get("service.commands") or ())
    except Exception:  # noqa: BLE001
        templates = ()
    if not templates:
        templates = ("cd ~/navi_project && docker-compose {action}",
                     "cd ~/navi_project && docker compose {action}")

    pairs = {k: str(v) for k, v in (env or {}).items() if str(v or "").strip()}
    if profile:
        pairs["COMPOSE_PROFILES"] = profile
    pairs["COMPOSE_PROJECT_NAME"] = COMPOSE_PROJECT

    prefix = "export " + " ".join(f"{k}={shlex.quote(v)}" for k, v in pairs.items()) + "; " \
        if pairs else ""
    return " || ".join("( " + prefix + str(t).format(action=action) + " )"
                       for t in templates)


def compose_fallback_cmd(action: str) -> str:
    """compose 解析不了时的兜底：按**项目标签**直接对容器做 stop/start/restart。

    语义与 `docker compose <action>` 对齐（就地操作，不删容器、不重建）：
    `stop`/`restart` 只作用于运行中的，`start` 把已停的（含原本 exited 的）拉起。
    """
    sel = f'--filter label=com.docker.compose.project={COMPOSE_PROJECT}'
    if action == "stop":
        return f"ids=$(docker ps -q {sel}); [ -z \"$ids\" ] || docker stop $ids"
    if action == "start":
        return f"ids=$(docker ps -aq {sel}); [ -z \"$ids\" ] || docker start $ids"
    return f"ids=$(docker ps -q {sel}); [ -z \"$ids\" ] || docker restart $ids"


class FactoryService(QObject):
    log = pyqtSignal(str, str)                 # level, text
    step1_row = pyqtSignal(str, str)           # 检查项, 版本值
    step1_done = pyqtSignal(int, int)          # 项数, 缺失数
    step2_row = pyqtSignal(str, str, str)      # 检查项, 现状, 结果
    actions = pyqtSignal(str, list)            # kind, [{no,name,meta}]
    pressure = pyqtSignal(str, list)           # side, 6 个值
    force = pyqtSignal(str, list)              # side, 6 个值
    force_rows = pyqtSignal(list)              # [(行号, 左手文本, 右手文本)]
    audio_result = pyqtSignal(str, bool, dict)  # kind, ok, info
    camera_frame = pyqtSignal(str, object, str)  # 名称, QImage, meta
    topics = pyqtSignal(list)                  # [(topic, type, size)]
    speakers = pyqtSignal(list, str)           # 设备名列表（首位=上次使用）, 上次使用的设备
    step_state = pyqtSignal(int, str)          # 步骤号, 状态文本
    step_result = pyqtSignal(int, bool, str)   # 步骤号, 成功, 说明
    auto_done = pyqtSignal(int, str)           # 步骤号, 说明（脚本跑通后自动标记完成）

    def __init__(self, ctx, parent=None):
        super().__init__(parent)
        self.ctx = ctx
        self.model = JC.model_of(ctx)
        self._stop = threading.Event()
        self._subs: list[str] = []
        self._img_ref: dict[str, QImage] = {}
        self.pressure_max = {"left": [0.0] * 6, "right": [0.0] * 6}
        self._pressure_frames = {"left": 0, "right": 0}
        self._pressure_seen: set[str] = set()
        self.force_base: dict[str, list[float]] = {}
        self.force_last: dict[str, list[float]] = {}
        # 步骤 9 底盘：原版是「点方向 → 10 Hz 持续发 → 点停止/急停」，
        # 只发一帧底盘不动，所以这里保留目标速度与发布线程。
        self._chassis_target = {"vx": 0.0, "vy": 0.0, "wz": 0.0}
        self._chassis_lock = threading.Lock()
        self._chassis_run = threading.Event()
        self._chassis_pub: threading.Thread | None = None
        # 步骤 2 的 BrainSense GUI 会话：X11 转发（paramiko 通道）或本机 `ssh -Y`
        # 进程。**必须留引用** —— 被 GC 掉的话通道跟着断，窗口闪一下就没了。
        self._x11_session = None
        self._sshy_proc = None
        #: 最近一次「选择扬声器」真正生效的设备名（音量设置要用它解析声卡）
        self._speaker_name = ""

    # ---------------- 连接 ----------------
    def refresh_model(self) -> str:
        """重读全局机型。

        `self.model` 是构造时的快照，而 `ctx.robot_model` 要等状态监控读回才写入
        （工厂页常常先被打开）。不重读的话会把 I3 一直当 WA2，整页拦截就失效。
        """
        self.model = JC.model_of(self.ctx)
        return self.model

    def _ssh_small(self):
        c = getattr(self.ctx, "ssh", None)
        return c if c is not None and getattr(c, "ssh", None) else None

    def _ssh_big(self):
        c = getattr(self.ctx, "ssh_big", None)
        return c if c is not None and getattr(c, "ssh", None) else None

    def _ros(self):
        ros = getattr(self.ctx, "ros", None)
        return ros if ros is not None and getattr(ros, "check_connection", lambda: False)() else None

    def _run(self, client, cmd: str) -> str:
        if client is None:
            raise RuntimeError("SSH 未连接")
        out, err = client.run(cmd)
        return ((out or "") + (("\n" + err) if err else "")).strip()

    def _thread(self, fn):
        threading.Thread(target=fn, daemon=True).start()

    def stop_all(self):
        self._stop.set()
        # 界面退出时把 BrainSense 的 X11 会话/ssh -Y 进程收掉（远端 BrainSense 本身
        # 不杀 —— 它是中间件的一部分，用户可能还要用）。
        self._close_gui_session()
        for topic in list(self._subs):
            try:
                ros = self._ros()
                if ros is not None:
                    ros.unsubscribe(topic)
            except Exception:  # noqa: BLE001
                pass
        self._subs.clear()

    # ---------------- 步骤 1：软件模块检查 ----------------
    def step1_run(self):
        def work():
            missing = 0
            values: dict[str, str] = {}
            big = self._ssh_big()
            small = self._ssh_small()
            self.step_state.emit(1, "检查中")
            self.log.emit("INFO", f"[INFO] 步骤1 开始 · 采集 {len(STEP1_ITEMS)} 项")
            if big is None and small is None:
                self.log.emit("ERR", "[ERR] 步骤1 需要 SSH（大脑/小脑），当前未连接")
                self.step_result.emit(1, False, "未连接")
                return
            script = " ; ".join(
                f'printf "@@{key}@@%s\\n" "$({cmd})"'
                for key, cmd in _step1_commands().items())
            try:
                text = self._run(big or small, f"bash -lc {_q(script)}")
            except Exception as e:  # noqa: BLE001
                self.log.emit("ERR", f"[ERR] 步骤1 采集失败：{e}")
                self.step_result.emit(1, False, str(e))
                return
            for line in text.splitlines():
                m = re.match(r"@@(\w+)@@(.*)", line.strip())
                if m:
                    values[m.group(1)] = m.group(2).strip()
            # 上肢版本走 ROS 服务（拿不到不算缺失，单独告警）
            try:
                out = JC.ssh_ros(self.ctx, "rosservice call /zj_humanoid/upperlimb/version '{}'",
                                 timeout=8)
                txt = (out[0] or "") if isinstance(out, tuple) else str(out)
                v = re.search(r"message:\s*\"?([\w.\-]+)", txt)
                values["upper_ver"] = v.group(1) if v else ""
            except Exception:  # noqa: BLE001
                values.setdefault("upper_ver", "")
            # 机器人状态
            try:
                ros = self._ros()
                if ros is not None:
                    latest = ros.read_latest("/zj_humanoid/robot/robot_state",
                                             collect_sec=0.5, timeout_sec=2.0)
                    msg = latest.get("msg") or {}
                    values["robot_state"] = str(
                        msg.get("robot_state", msg.get("state", msg.get("data", ""))))[:24]
            except Exception:  # noqa: BLE001
                pass

            # ⚠️ 母盘版本必须**分别**到两台机器上读：`/var/opt/base_harddisk_version`
            # 在 Orin 上是 ORIN-ubuntu22_v1.0.14、在 Pico 上是 PICO-ubuntu20-U_v1.0.17，
            # 而整组探测命令只在一台机上跑（big or small），于是「Pico 母盘版本」会
            # 显示成 Orin 的镜像名（2026-11-26 真机复现）。这里两台各补一次。
            for _key, _client in (("orin_img", getattr(self.ctx, "ssh_big", None)),
                                  ("pico_img", getattr(self.ctx, "ssh", None))):
                if _client is None:
                    continue
                try:
                    _v = (self._run(_client, "bash -lc "
                                    "'cat /var/opt/base_harddisk_version 2>/dev/null'") or "").strip()
                    if _v:
                        values[_key] = _v
                except Exception:  # noqa: BLE001
                    pass

            # 嵌入式软件版本：`/opt/zj_humanoid/version` 在真机上不存在，
            # 真正的版本号要跑 SDK 的 `./runcmd.sh version`，而它**必须以 root 运行**
            # （非 root 只回一句「此脚本必须以root用户权限运行」）。这里用小脑口令补一次。
            if not str(values.get("embed_ver", "")).strip() and getattr(self.ctx, "ssh", None):
                try:
                    home = getattr(self.ctx.ssh, "user_home", "") or "/home/nav01"
                    pwd = getattr(self.ctx, "small_pwd", "")
                    cmd = f"cd {home}/CodeFiles/sdk/zjhrobotsdkreleaseproject && ./runcmd.sh version"
                    if pwd:
                        cut = f"echo {_q(pwd)} | sudo -S -p '' bash -lc {_q(cmd)}"
                    else:
                        cut = f"sudo bash -lc {_q(cmd)}"
                    out = self._run(self.ctx.ssh, cut) or ""
                    m_ver = re.search(r"Version:\s*([\w.\-]+)", out)
                    if m_ver:
                        values["embed_ver"] = m_ver.group(1)
                except Exception:  # noqa: BLE001
                    pass

            l4t = _ver(values.get("l4t_root", "")) or _ver(values.get("l4t_boot", ""))
            values["l4t_root"] = l4t or values.get("l4t_root", "")
            values["l4t_boot"] = _ver(values.get("l4t_boot", "")) or values["l4t_root"]
            jp = _jetpack_of(values["l4t_root"])
            values["jp_boot"] = jp
            values["jp_root"] = jp
            for item, key in STEP1_ITEMS:
                val = str(values.get(key, "") or "").strip()
                if not val:
                    val = "-"
                    if key not in ("orin_img", "upper_ver"):
                        missing += 1
                self.step1_row.emit(item, val)
                self.log.emit("OK" if val != "-" else "WARN", f"[{item}] {val}")
            self.step1_done.emit(len(STEP1_ITEMS), missing)
            self.log.emit("OK" if missing == 0 else "WARN",
                          f"[{'OK' if missing == 0 else 'WARN'}] 步骤1 完成 · "
                          f"{len(STEP1_ITEMS)} 项已采集 · 缺失 {missing} 项")
            self.step_result.emit(1, missing == 0, f"缺失 {missing} 项")

        self._thread(work)

    # ---------------- 步骤 2：中间件控制 ----------------
    def step2_probe(self):
        """步骤2 探测：只读，全部打在**大脑**上。

        ⚠️ 这里的判定口径全部按现场真机校准过（2026-11-26）：
          · 容器不叫 `navi_middleware`，compose 项目是 `navi_project`（17 个容器，
            名字形如 `naviai_rosbridge`）——原实现按名字里有没有 `middleware`
            过滤，永远「未运行」；
          · compose 文件名是 `docker-compose.yaml`，原实现只查 `.yml`/`compose.yml`；
          · ROS master 不在大脑（在 192.168.217.1），`ss :11311` 永远未监听，
            改看大脑上真正该看的 rosbridge 9090；
          · `pgrep -af BrainSense` 会匹配到包着这条命令的 `bash -c` 自己，
            原实现因此**永远报「已启动」**（假通过），必须排掉 pgrep/bash -c。
        """

        def work():
            big = self._ssh_big()
            self.log.emit("INFO", "[INFO] 步骤2 开始 · SSH 探测 BrainSense / 中间件")
            if big is None:
                self.log.emit("ERR", "[ERR] 步骤2 需要 SSH(大脑)")
                self.step_result.emit(2, False, "未连接大脑")
                return
            rows = []
            try:
                launch = self._run(
                    big, "ls -1 ~/BrainSense/scripts/launch.sh 2>/dev/null | head -1")
                rows.append(("BrainSense 安装",
                             "launch.sh 就位" if launch else "未找到 launch.sh",
                             "通过" if launch else "未通过"))
                gui = self._run(big, BRAINSENSE_PROC_CMD)
                first = brainsense_first_proc(gui)
                rows.append(("BrainSense GUI",
                             f"运行中 · {first[:60]}" if first else "未启动",
                             "通过" if first else "未通过"))
                ls_out = self._run(
                    big, "docker compose ls 2>/dev/null | grep -m1 navi_project")
                m = re.search(r"running\((\d+)\)", ls_out or "")
                # 按 compose 项目标签统计（`docker compose ps` 需要 env 文件，现场返回空）
                pj = self._run(
                    big, "docker ps -a --filter "
                         "\"label=com.docker.compose.project=navi_project\" "
                         "--format '{{.Names}}|{{.State}}' 2>/dev/null")
                conts = [ln for ln in (pj or "").splitlines() if "|" in ln]
                n_all = len(conts)
                stopped = [ln.split("|")[0].strip() for ln in conts
                           if not ln.split("|", 1)[1].strip().startswith("running")]
                n_run = n_all - len(stopped)
                rows.append(("中间件容器组",
                             f"navi_project · 运行 {n_run}/{n_all} 个"
                             if n_all else (f"运行 {m.group(1)} 个" if m else "未运行"),
                             "运行中" if n_run else "未通过"))
                comp = self._run(
                    big, "ls -1 ~/navi_project/docker-compose.yaml "
                         "~/navi_project/docker-compose.yml "
                         "~/navi_project/compose.yml 2>/dev/null | head -1")
                rows.append(("compose 路径", comp or "未找到",
                             "命中" if comp else "未命中"))
                port = self._run(big, "ss -ltn 2>/dev/null | grep -c ':9090'")
                ok_port = str(port).strip() not in ("", "0")
                rows.append(("rosbridge 端口", "9090 监听" if ok_port else "未监听",
                             "可达" if ok_port else "不可达"))
                ver = self._run(big, "docker inspect -f '{{.Config.Image}}' "
                                     "naviai_rosbridge 2>/dev/null")
                ver_txt = (ver.strip().rsplit(":", 1)[-1] if ver.strip() else "-")
                rows.append(("容器镜像版本", ver_txt, "通过" if ver.strip() else "未取到"))
                bad = stopped[:4]
                rows.append(("异常 / 重启",
                             f"{len(stopped)} 个未运行（{', '.join(bad)}）" if stopped
                             else "全部运行中",
                             "需检查" if stopped else "正常"))
            except Exception as e:  # noqa: BLE001
                self.log.emit("ERR", f"[ERR] 步骤2 探测失败：{e}")
                self.step_result.emit(2, False, str(e))
                return
            for item, now, res in rows:
                self.step2_row.emit(item, now, res)
                self.log.emit("OK" if res in STEP2_OK else "WARN",
                              f"[{item}] {now} · {res}")
            ok = all(r[2] in STEP2_OK for r in rows)
            n_ok = sum(1 for r in rows if r[2] in STEP2_OK)
            self.log.emit("OK" if ok else "WARN",
                          f"[{'OK' if ok else 'WARN'}] 步骤2 探测完成 · "
                          f"{n_ok}/{len(rows)} 项通过")
            self.step_result.emit(2, ok, f"探测完成 · {n_ok}/{len(rows)} 项通过")

        self._thread(work)

    def step2_action(self, kind: str):
        """步骤 2 的三个容器动作，全部按**旧版口径**打在大脑的 compose 上。

        ⚠️ 原实现有三处错的：
          · 关闭/启动用 `down` / `up -d` —— `down` 会删容器和网络、`up -d` 重新
            创建（还可能去拉镜像）。旧版是 `stop` / `start`（就地停/启，不动容器）。
          · 「重启中间件」发的是 `sudo systemctl restart zj_humanoid.service` ——
            这个服务在**小脑**，打在大脑上必然 `inactive`，而且 sudo 没口令会挂住。
            现在统一成 `docker compose restart`。
          · **命令里不带现场环境**：compose 文件用 `${ROS_MASTER_URI:?…}` 这类必填
            插值，而现场没有 `.env`（变量是厂商脚本按机型注入登录 shell 的），
            非登录 `bash -c` 里全空 → rc=1、一个容器都不停，界面只显示「失败」。
            现在先从运行中的容器回读真值再拼 `export`，仍失败才退到按项目标签
            直接 `docker stop/start/restart`（见 `compose_fallback_cmd`）。
        命令模板走 `core.middleware_profile` 的 `service.commands`（先 docker-compose
        再 docker compose，与旧版一致），不再在业务代码里写字面量。
        """
        if kind == "gui":
            self._step2_gui()
            return
        action = COMPOSE_ACTIONS.get(kind)
        if not action:
            return

        def work():
            big = self._ssh_big()
            if big is None:
                self.log.emit("ERR", "[ERR] 步骤2 需要 SSH(大脑)")
                return

            base_run, base_all, _port = self._compose_counts(big)
            self.log.emit("INFO", f"[INFO] 步骤2 {action} 前：容器 running "
                                  f"{base_run}/{base_all}")

            env = self._compose_env(big)
            if env:
                self.log.emit("INFO", "[INFO] 步骤2 现场环境（从运行容器回读）："
                                      + " · ".join(f"{k}={v}" for k, v in env.items()))
            missing = [k for k in COMPOSE_REQUIRED if not env.get(k)]
            profile = compose_profile_of(getattr(self.ctx, "robot_model", ""))

            cmd = compose_action_cmd(action, env, profile)
            self.log.emit("INFO", f"[REQ] 步骤2 中间件 {action}：{cmd}")
            try:
                rc, text = self._run_rc(big, cmd)
            except Exception as e:  # noqa: BLE001
                self.log.emit("ERR", f"[ERR] 步骤2 {action} 失败：{e}")
                return

            for line in [ln for ln in (text or "").splitlines() if ln.strip()][-12:]:
                self.log.emit("INFO", f"[MW ] {line[:180]}")

            if rc != 0:
                why = ("回读不到 " + "、".join(missing)) if missing else f"rc={rc}"
                self.log.emit("WARN", f"[WARN] compose {action} 未生效（{why}），"
                                      "改按项目标签直接操作容器")
                try:
                    rc, text = self._run_rc(big, compose_fallback_cmd(action))
                except Exception as e:  # noqa: BLE001
                    self.log.emit("ERR", f"[ERR] 步骤2 {action} 兜底失败：{e}")
                    return
                for line in [ln for ln in (text or "").splitlines() if ln.strip()][-8:]:
                    self.log.emit("INFO", f"[DKR] {line[:180]}")

            self.log.emit("OK" if rc == 0 else "ERR",
                          f"[{'OK' if rc == 0 else 'ERR'}] 步骤2 中间件 {action} "
                          f"{'完成' if rc == 0 else f'失败（rc={rc}）'}")

            run_n, all_n = self._wait_compose_state(big, action, base_run, base_all)
            done = (run_n == 0) if action == "stop" else (run_n > 0)
            self.log.emit("OK" if done else "WARN",
                          f"[INFO] 步骤2 {action} 后：容器 running {run_n}/{all_n}")
            self.step2_probe()

        self._thread(work)

    # ---- 步骤 2 的容器组状态：动作前后各数一次，别拿「命令返回 0」当成功 ----
    def _compose_counts(self, client) -> tuple[int, int, int]:
        """(running, total, rosbridge 端口数) —— 按项目标签数，不依赖 compose 能否解析。"""
        cmd = (f"echo $(docker ps --filter label=com.docker.compose.project="
               f"{COMPOSE_PROJECT} -q | wc -l) "
               f"$(docker ps -a --filter label=com.docker.compose.project="
               f"{COMPOSE_PROJECT} -q | wc -l) "
               f"$(ss -ltn 2>/dev/null | grep -c ':9090')")
        try:
            out = self._run(client, cmd)
            parts = (out or "").split()
            return int(parts[0]), int(parts[1]), int(parts[2])
        except Exception:  # noqa: BLE001
            return -1, -1, -1

    def _compose_env(self, client) -> dict[str, str]:
        """从运行中的容器回读 compose 需要的现场变量（同名取第一个非空）。"""
        env: dict[str, str] = {}
        try:
            out = self._run(client, compose_env_probe_cmd())
        except Exception:  # noqa: BLE001
            return env
        for line in (out or "").splitlines():
            key, sep, value = line.partition("=")
            key, value = key.strip(), value.strip()
            if sep and key and value and key not in env:
                env[key] = value
        return env

    def _wait_compose_state(self, client, action: str,
                            base_run: int, base_all: int) -> tuple[int, int]:
        """等容器组**真到位**再复探。

        两段都要等：
          · 容器：stop 等到 0 个 running；start/restart 等回到动作前的 running 数；
          · 端口：start/restart 还要等 rosbridge 的 **9090 重新监听**——
            容器 `Started` 到节点起完实测差约 10 s，只等容器就会误报「未监听」。
        """
        deadline = time.monotonic() + (40.0 if action == "stop" else 150.0)
        target = 0 if action == "stop" else max(1, base_run if base_run > 0 else base_all)
        run_n, all_n, port = self._compose_counts(client)
        last: tuple[int, int] | None = None
        while time.monotonic() < deadline and not self._stop.is_set():
            count_ok = (run_n == 0) if action == "stop" else (run_n >= target and run_n > 0)
            port_ok = True if action == "stop" else port > 0
            if count_ok and port_ok:
                break
            if (run_n, port) != last:
                self.log.emit("INFO", f"[MW ] 容器进度 running {run_n}/{all_n} · "
                                      f"rosbridge 9090 {'在线' if port > 0 else '未监听'}")
                last = (run_n, port)
            time.sleep(1.5)
            run_n, all_n, port = self._compose_counts(client)
        return run_n, all_n

    # ---- 步骤 2「启动 BrainSense GUI」：优先 X11 回显，退而求其次才后台 ----
    def _step2_gui(self):
        """旧版是 `ssh -Y` 让窗口弹在本机；新版先试 paramiko X11 通道，
        Linux 上退回 `ssh -Y`，两条都不通才 nohup 后台（并明确告知看不到窗口）。
        """

        def work():
            big = self._ssh_big()
            if big is None:
                self.log.emit("ERR", "[ERR] 步骤2 BrainSense 需要 SSH(大脑)")
                self.step_result.emit(2, False, "未连接大脑")
                return
            try:
                running = self._run(big, BRAINSENSE_PROC_CMD)
            except Exception as e:  # noqa: BLE001
                running = ""
                self.log.emit("WARN", f"[WARN] 探测 BrainSense 进程失败：{e}")
            if brainsense_running(running):
                self.log.emit("OK", "[OK] BrainSense 已在运行，不重复启动")
                self.log.emit("INFO", f"[INFO] {brainsense_first_proc(running)}")
                self.step_result.emit(2, True, "已在运行")
                self.step2_probe()      # 表格里的「未启动」要跟着改，别只改副标题
                return

            log_path = os.path.join(
                writable_dir("logs"),
                f"x11_BrainSense_{time.strftime('%Y%m%d_%H%M%S')}.log")
            self.log.emit("INFO", "[INFO] 定位 launch.sh 并尝试 X11 回显到本机")
            state = self._start_brainsense_x11(big, log_path)
            if state == "ok":
                self.step_state.emit(2, "BrainSense · 本机 X11")
                # 窗口已经起来了，表格里的「BrainSense GUI 未启动」必须同步刷新，
                # 否则现场看到的是「弹窗了但结果仍写未通过」。
                self.step2_probe()
                return
            if state == "dead":
                # 连上了、进程却退出了 → 再拉一次也没意义，直接把日志尾巴给现场
                self.step_result.emit(2, False, "GUI 启动后退出")
                return
            state = self._start_brainsense_sshy(big, log_path)
            if state == "ok":
                self.step_state.emit(2, "BrainSense · ssh -Y")
                self.step2_probe()
                return
            if state == "dead":
                self.step_result.emit(2, False, "GUI 启动后退出")
                return
            # 没有任何 X11 通道可用：后台起，并把「看不到窗口」和日志位置说清楚
            self.log.emit("WARN", "[WARN] 本机没有可用的 X11 通道，改后台启动（不会弹窗）")
            try:
                out = self._run(big, "bash -c " + _q(brainsense_launch_script(front=False)))
                tail = (out or "").strip().splitlines()
                for line in tail[-3:]:
                    self.log.emit("INFO", f"[INFO] {line[:160]}")
                ok = any("[ERR]" in ln for ln in tail) is False
                self.log.emit("OK" if ok else "ERR",
                              "[OK] 已后台启动 · 日志 /tmp/brainsense.log" if ok
                              else "[ERR] 后台启动失败（上面一行是远端报错）")
                self.step_result.emit(2, ok, "后台启动" if ok else "启动失败")
                if ok:
                    self.step2_probe()
            except Exception as e:  # noqa: BLE001
                self.log.emit("ERR", f"[ERR] 后台启动失败：{e}")
                self.step_result.emit(2, False, str(e))

        self._thread(work)

    def _start_brainsense_x11(self, big, log_path: str) -> str:
        """paramiko X11 通道（Windows 自带 VcXsrv / Linux 有可直连 X server 时）。

        返回 ``"ok"`` / ``"no-x11"``（通道建不起来，调用方可以换路子）/
        ``"dead"``（建起来了但远端进程退出）。
        """
        try:
            from core import x11_forward as X
        except Exception as e:  # noqa: BLE001
            self.log.emit("WARN", f"[WARN] X11 转发模块不可用：{e}")
            return "no-x11"
        display, why = X.ensure_x_server(log=lambda m: self.log.emit("INFO", m))
        if not display:
            self.log.emit("WARN", f"[WARN] 本机 X server 不可用：{why}")
            return "no-x11"
        cmd = "bash -c " + _q(brainsense_launch_script(front=True))
        try:
            session = X.start_remote_gui(big, cmd, display, log_path,
                                         on_log=lambda m: self.log.emit("INFO", m))
        except Exception as e:  # noqa: BLE001
            self.log.emit("WARN", f"[WARN] X11 会话建立失败：{e}")
            return "no-x11"
        self._close_gui_session()
        self._x11_session = session
        self.log.emit("INFO", f"[INFO] 远端前台启动中，输出写到 {os.path.basename(log_path)}")
        time.sleep(8.0)
        if session.alive():
            self.log.emit("OK", "[OK] BrainSense 已在本机弹窗（8s 内未退出）")
            self.step_result.emit(2, True, "GUI 已启动 · 本机 X11")
            return "ok"
        self.log.emit("WARN", "[WARN] 远端进程 8s 内退出，下面是输出尾部")
        self._dump_tail(log_path)
        return "dead"

    def _start_brainsense_sshy(self, big, log_path: str) -> str:
        """Linux 兜底：本机 `ssh -Y`（旧版路子，现场主流）。"""
        if os.name == "nt":
            return "no-x11"
        if not os.environ.get("DISPLAY"):
            self.log.emit("WARN", "[WARN] 本机没有 DISPLAY，X11 转发无从谈起")
            return "no-x11"
        host = str(getattr(big, "host", "") or "").strip()
        user = str(getattr(big, "_username", "") or "naviai")
        pwd = getattr(big, "password", "") or ""
        if not host:
            self.log.emit("WARN", "[WARN] 拿不到大脑地址，无法发起 ssh -Y")
            return "no-x11"
        import shutil
        bin_ = ["sshpass", "-p", pwd, "ssh"] if (pwd and shutil.which("sshpass")) else ["ssh"]
        if pwd and bin_[0] != "sshpass":
            self.log.emit("WARN", "[WARN] 缺 sshpass，改走免密 ssh -Y（若未配秘钥会要求输入口令）")
        cmd = bin_ + [
            "-o", "StrictHostKeyChecking=no", "-o", "UserKnownHostsFile=/dev/null",
            "-o", "ConnectTimeout=10", "-Y", "-C",
            f"{user}@{host}", "bash -c", brainsense_launch_script(front=True),
        ]
        try:
            fp = open(log_path, "ab")
            proc = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=fp,
                                    stderr=fp, close_fds=True)
        except FileNotFoundError:
            self.log.emit("ERR", "[ERR] 找不到 ssh 命令，无法做 X11 转发")
            return "no-x11"
        except Exception as e:  # noqa: BLE001
            self.log.emit("WARN", f"[WARN] ssh -Y 发起失败：{e}")
            return "no-x11"
        self._close_gui_session()
        self._sshy_proc = proc
        self.log.emit("INFO", f"[INFO] ssh -Y 已发起，输出写到 {os.path.basename(log_path)}")
        time.sleep(8.0)
        if proc.poll() is None:
            self.log.emit("OK", "[OK] BrainSense 已在本机弹窗（8s 内未退出）")
            self.step_result.emit(2, True, "GUI 已启动 · ssh -Y")
            return "ok"
        self.log.emit("WARN", f"[WARN] ssh -Y 已退出（rc={proc.returncode}），下面是输出尾部")
        self._dump_tail(log_path)
        return "dead"

    def _dump_tail(self, log_path: str, lines: int = 8):
        try:
            if not os.path.isfile(log_path):
                return
            text = open(log_path, "rb").read().decode("utf-8", "replace")
            tail = [ln for ln in text.strip().splitlines() if ln.strip()][-lines:]
            for ln in tail:
                self.log.emit("INFO", f"[X11] {ln[:200]}")
        except Exception:  # noqa: BLE001
            pass

    def _close_gui_session(self):
        sess, self._x11_session = self._x11_session, None
        if sess is not None:
            try:
                sess.close()
            except Exception:  # noqa: BLE001
                pass
        proc, self._sshy_proc = self._sshy_proc, None
        if proc is not None and proc.poll() is None:
            try:
                proc.terminate()
            except Exception:  # noqa: BLE001
                pass

    # ---------------- 步骤 3 / 4：远端脚本 ----------------
    def _pack_runtime(self) -> str:
        """把 pylib + 需要的 yaml 打成一个 tar.gz（本地临时文件），返回路径。"""
        import tarfile
        import tempfile

        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        src = os.path.join(root, "Humanode_Naviai-main")
        fd, path = tempfile.mkstemp(prefix="naviai_fat_rt_", suffix=".tar.gz")
        os.close(fd)
        with tarfile.open(path, "w:gz") as tf:
            tf.add(os.path.join(src, "pylib"), arcname="Humanode_Naviai-main/pylib")
            for rel in FAT_RUNTIME_FILES:
                local = os.path.join(src, rel)
                if os.path.isfile(local):
                    tf.add(local, arcname=f"Humanode_Naviai-main/{rel}")
        return path

    def _ensure_runtime(self, client) -> str:
        """确保小脑上有 pylib + 配置（首次才传，之后靠 marker 跳过）。

        出厂脚本是 `from pylib.common import ...` 的硬 import，且
        `project_root = __file__/../../..` —— 只传脚本本身会
        `ModuleNotFoundError: No module named 'pylib'`。
        """
        client.run(f"mkdir -p {FAT_ROOT}")
        if client.remote_exists(FAT_MARK):
            return FAT_ROOT
        self.log.emit("INFO", f"[INFO] 部署出厂测试运行环境 v{FAT_RUNTIME_VERSION}"
                              "（pylib + WA1/U2_WA1/WA2 三份机型配置）…")
        local = ""
        try:
            local = self._pack_runtime()
            size = os.path.getsize(local)
            remote_tar = f"{FAT_DIR}/runtime.tar.gz"
            client.upload(local, remote_tar)
            # 解包后逐个确认两份机型配置都在：少一份就在这一步暴露，
            # 而不是等现场点了步骤 3 才报「找不到 joint_definite.yaml」。
            out, err = client.run(
                f"cd {FAT_DIR} && tar xzf {remote_tar} && rm -f {remote_tar} "
                "&& for d in WA1 U2_WA1 WA2; do "
                f"  [ -f {FAT_ROOT}/data/$d/joint_definite.yaml ] "
                '  && echo "OK data/$d" || echo "MISS data/$d"; '
                "done "
                # v4：把以前错误传到官方目录 `testcase/wa2/fat` 的直跑版删掉 ——
                # 那份会被误当成原厂脚本（日志里 `cd testcase/wa2/fat && --model WA1`
                # 就是这么来的），而且上传失败时**会拿它顶上继续跑真机**。
                f"&& mkdir -p {FAT_RUN_DIR} "
                f"&& rm -f {FAT_ROOT}/testcase/wa2/fat/fat_mw_upperlimb_movej.py "
                f"         {FAT_ROOT}/testcase/wa2/fat/fat_mw_dexhand.py "
                f"&& touch {FAT_MARK} && echo RUNTIME_OK")
            text = ((out or "") + "\n" + (err or "")).strip()
            if "RUNTIME_OK" not in text:
                raise RuntimeError(text[:200] or "解压失败")
            missing = re.findall(r"MISS (data/\S+)", text)
            if missing:
                # marker 已经建了，删掉它才能下次重试
                client.run(f"rm -f {FAT_MARK}")
                raise RuntimeError("缺少机型配置：" + "、".join(missing))
            self.log.emit("OK", f"[OK] 运行环境 v{FAT_RUNTIME_VERSION} 已就绪"
                                f"（{size // 1024} KB，WA1/U2_WA1/WA2 三份配置 · "
                                f"共 {len(FAT_RUNTIME_FILES)} 个文件）")
        except Exception as e:  # noqa: BLE001
            # 不再「WARN 一句就当成功」：运行环境缺 pylib/配置时脚本一定跑不起来，
            # 继续往下只会在真机上白等 5 s 再报一个看不懂的错。
            self.log.emit("ERR", f"[ERR] 运行环境部署失败：{e}")
            raise
        finally:
            if local:
                try:
                    os.remove(local)
                except OSError:
                    pass
        return FAT_ROOT

    def _ensure_script(self, kind: str) -> str:
        """确保小脑上的直跑脚本与本机这份**byte 数一致**，返回远端路径。

        ⚠️ 这里**不允许静默降级**。原来整段包在 `try/except` 里，任何异常都只打一句
        `[WARN] 脚本上传跳过`，然后照样返回远端路径去跑 —— 也就是说上传失败时
        用小脑上那份**旧脚本**跑真机。2026-11-27 现场就是这样：判定语句写成
        `(client.remote_stat(remote) or {}).get("size")`，而 paramiko 返回的是
        `SFTPAttributes` 对象（只能 `.st_size`），于是每台机器都走「跳过上传」分支，
        跑的是上一版脚本，日志里的动作/判定全是旧的。
        """
        client = self._ssh_small()
        if client is None:
            raise RuntimeError("SSH(小脑) 未连接")
        remote_name, local_rel = FAT_SCRIPTS[kind]
        remote = f"{FAT_RUN_DIR}/{remote_name}"
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        local = os.path.join(root, local_rel)
        if not os.path.isfile(local):
            raise RuntimeError(f"本地脚本缺失：{local}")
        self._ensure_runtime(client)
        client.run(f"mkdir -p {FAT_RUN_DIR}")
        want = os.path.getsize(local)
        if client.remote_size(remote) != want:
            self.log.emit("INFO", f"[INFO] 上传 {remote_name} → {remote}"
                                  f"（{want} B）")
            client.upload(local, remote)
            got = client.remote_size(remote)
            if got != want:
                raise RuntimeError(f"上传后大小不一致（本地 {want} / 远端 {got}）")
        return remote

    def list_actions(self, kind: str):
        if not fat_supported(self.model):
            self.log.emit("ERR", f"[ERR] {fat_model_note(self.model)}")
            return

        def work():
            try:
                remote = self._ensure_script(kind)
                out = self._run(self._ssh_small(),
                                self._fat_cmd(remote, kind, " --list-steps"))
            except Exception as e:  # noqa: BLE001
                self.log.emit("ERR", f"[ERR] 读取动作表失败：{e}")
                return
            rows = []
            for line in out.splitlines():
                m = re.match(r"\s*(\d+)\s+(\S+)\s*v=(\S+)\s+acc=(\S+)\s*(.*)", line)
                if m:
                    no, part, v, acc, name = m.groups()
                    rows.append({"no": int(no), "part": part, "v": v, "acc": acc,
                                 "name": name.strip()})
            if not rows:
                # dexhand 的 --list-steps 是「N. 步骤名」
                for line in out.splitlines():
                    m = re.match(r"\s*(\d+)\.\s*(.+)", line)
                    if m:
                        rows.append({"no": int(m.group(1)), "part": "", "v": "",
                                     "acc": "", "name": m.group(2).strip()})
            self.log.emit("OK" if rows else "WARN",
                          f"[{'OK' if rows else 'WARN'}] 动作表 {len(rows)} 条")
            self.actions.emit(kind, rows)

        self._thread(work)

    def _fat_cmd(self, remote: str, kind: str, extra: str = "") -> str:
        """组装远端执行命令：ROS 环境 + PYTHONPATH + 显式 data-dir。

        少了这三样，脚本在真机上连第一行 import 都过不去
        （`ModuleNotFoundError: no module named 'rospy' / 'pylib'`），
        而 data-dir 必须显式给 —— 脚本按 `__file__` 相对路径找不到配置。
        """
        mdl = fat_model(self.model)
        # movej 要 joint_definite.yaml + movej.yaml（按机型分目录，U2 用 U2_WA1）；
        # dexhand 要 gesture.yaml + joint_limit.yaml（都在 data/hand）。
        data_dir = (f"{FAT_ROOT}/data/hand" if kind == "dexhand"
                    else f"{FAT_ROOT}/data/{fat_data_dir(self.model) or mdl}")
        return (
            JC.ros_env_exports(self.ctx)
            + JC.ros_source_prefix()
            + f"cd {FAT_RUN_DIR} && python3 {remote}"
              f" --model {mdl} --data-dir {data_dir}"
            + (" --gesture-wait 2.0" if kind == "dexhand" else "")
            + extra
        )

    def run_script(self, kind: str, loop: int = 1,
                   dry_run: bool = False, max_step: int = 0):
        step = 3 if kind == "movej" else 4
        # 服务层兜底：I2 / I3 暂不支持工厂测试。页面已整页拦住，这里再拦一次 ——
        # 万一页面先按「机型未知 → WA2」建好、随后才读回 I3，按钮仍然可点。
        if not fat_supported(self.model):
            note = fat_model_note(self.model)
            self.log.emit("ERR", f"[ERR] {note}")
            self.step_result.emit(step, False, note)
            return

        def work():
            client = self._ssh_small()
            if client is None:
                self.log.emit("ERR", "[ERR] SSH(小脑) 未连接")
                self.step_result.emit(3 if kind == "movej" else 4, False, "未连接小脑")
                return
            self._stop.clear()
            step = 3 if kind == "movej" else 4
            self.step_state.emit(step, "执行中")
            mdl = fat_model(self.model)
            if kind == "movej":
                self.log.emit("INFO",
                              f"[INFO] 机型 {self.model or '-'} → 脚本口径 {mdl}"
                              f"（{FAT_PLAN_STEPS.get(mdl, '?')} 个动作）")
            else:
                self.log.emit("INFO",
                              f"[INFO] 机型 {self.model or '-'} → 灵巧手动作序列"
                              "（WA1/WA2 共用，仅节点名带机型）")
            try:
                remote = self._ensure_script(kind)
                extra = ""
                if kind == "movej":
                    if dry_run:
                        extra += " --dry-run"
                    if max_step:
                        extra += f" --max-step {int(max_step)}"
                cmd = self._fat_cmd(remote, kind, extra)
                self.log.emit("INFO", f"[CMD] {cmd}")
                passed = failed = 0
                last_note = ""
                total = max(1, int(loop or 1))
                for i in range(total):
                    if self._stop.is_set():
                        break
                    if total > 1:
                        self.log.emit("INFO", f"[INFO] 第 {i + 1}/{total} 遍")
                    buf: list[str] = []

                    def on_line(line, _buf=buf):
                        _buf.append(line)
                        low = str(line).lower()
                        if "[fail]" in low or "❌" in line:
                            lv = "ERR"
                        elif "[warn]" in low or "warning" in low or "超差" in line:
                            lv = "WARN"
                        elif "[info]" in low:
                            lv = "INFO"
                        else:
                            lv = "OK"
                        self.log.emit(lv, line)

                    client.run_interactive_stream(
                        cmd, on_output=on_line, timeout=1800, stop_event=self._stop)
                    ok_i, note = judge_fat_output(buf)
                    last_note = note
                    if ok_i:
                        passed += 1
                    else:
                        failed += 1
                    self.log.emit("OK" if ok_i else "ERR",
                                  f"[{'OK' if ok_i else 'ERR'}] 第 {i + 1}/{total} 遍判定：{note}")
                stopped = self._stop.is_set()
                ok = passed > 0 and failed == 0 and not stopped
                summary = (f"{passed} 遍通过 / {failed} 遍失败"
                           + ("（已停止）" if stopped else "")
                           + (f" · {last_note}" if last_note and not ok else ""))
                self.log.emit("OK" if ok else "WARN",
                              f"[{'OK' if ok else 'WARN'}] 步骤{step} {summary}")
                self.step_result.emit(step, ok, summary)
                if ok:
                    self.auto_done.emit(step, summary)
            except Exception as e:  # noqa: BLE001
                self.log.emit("ERR", f"[ERR] 步骤{step} 失败：{e}")
                self.step_result.emit(step, False, str(e))
            finally:
                self.step_state.emit(step, "空闲")

        self._thread(work)

    def stop(self):
        self._stop.set()
        self.log.emit("WARN", "[WARN] 已请求停止当前测试")

    # ---------------- 步骤 5 / 6：话题采样 ----------------
    def start_pressure(self, seconds: float = 20.0):
        # 采集会阻塞 20 s 上下，必须放后台线程（原实现也是 `_thread(work)`）
        self._thread(lambda: self._sample_pressure(seconds))

    def _apply_pressure(self, side: str, values, names=None):
        """把一路压力并入峰值表并推给页面（6 通道，含掌心）。"""
        side = str(side or "").strip().lower()
        if side not in ("left", "right"):
            return
        vals = align_pressure(values, names)
        if not vals:
            return
        self._pressure_frames[side] += 1
        mx = self.pressure_max[side]
        for i, v in enumerate(vals[:6]):
            if v > mx[i]:
                mx[i] = v
        self.pressure.emit(side, list(mx))

    def _pressure_finish(self) -> bool:
        got = [s for s in ("left", "right") if self._pressure_frames.get(s, 0) > 0]
        ok = len(got) == 2
        for s in ("left", "right"):
            mx = self.pressure_max.get(s) or []
            tag = "OK" if self._pressure_frames.get(s, 0) else "WARN"
            self.log.emit(tag, f"[{tag}] 步骤5 {s} 峰值 "
                                + (" / ".join(f"{v:.1f}" for v in mx[:6]) if mx else "-"))
        if ok:
            self.log.emit("OK", "[OK] 步骤5 双手压力均已采集")
        else:
            miss = "、".join({"left": "左手", "right": "右手"}[s]
                             for s in ("left", "right") if s not in got)
            self.log.emit("WARN", f"[WARN] 步骤5 {miss}没有收到压力数据")
        self.step_result.emit(5, ok, "双手已采集" if ok else "仅一路有数据")
        return ok

    def _sample_pressure(self, seconds: float):
        """步骤5 手指压力：先走 ROSBridge，收不到就**自动改走小脑 SSH 直读**。

        为什么要兜底：`hand/PressureSensor` 是厂商自定义消息，rosbridge 容器里
        没有这个包，订阅能成功但**一帧都不回**（现场 200 Hz 正常出数，界面上却是
        十个 `-`）。旧版遇到同样情况就是切 SSH（`rostopic echo` 轮询 + YAML 解析）。
        这里换成在小脑上跑一个 rospy 订阅脚本，200 Hz 全量收，不再靠轮询采样。
        """
        seconds = max(3.0, float(seconds or 20.0))
        self._stop.clear()
        self.pressure_max = {"left": [0.0] * 6, "right": [0.0] * 6}
        self._pressure_frames = {"left": 0, "right": 0}
        self._pressure_seen: set[str] = set()

        ros = self._ros()
        if ros is not None:
            self.log.emit("INFO", f"[INFO] 步骤5 开始 · ROSBridge 订阅双手压力 {seconds:g} s")
            if self._pressure_via_ros(ros, seconds):
                return
            self.log.emit("WARN", "[WARN] ROSBridge 侧一帧未收到（hand/PressureSensor 是厂商"
                                  "自定义消息，rosbridge 容器未加载该包）→ 改走小脑 SSH 直读")
        else:
            self.log.emit("WARN", "[WARN] ROSBridge 未连接 → 步骤5 直接走小脑 SSH 直读")
        self._pressure_via_ssh(seconds)

    def _pressure_via_ros(self, ros, seconds: float) -> bool:
        """返回 True 表示走通了（已经落 step_result），False 表示该换 SSH。"""
        try:
            for side, topic in PRESSURE_TOPICS.items():
                ros.subscribe(topic, lambda m, s=side: self._pressure_ros_msg(s, m),
                              queue_length=1, throttle_rate=50)
                self._subs.append(topic)
        except Exception as e:  # noqa: BLE001
            self.log.emit("WARN", f"[WARN] 步骤5 ROSBridge 订阅失败：{e}")
            self._unsub_pressure(ros)
            return False
        # 先给 2.5 s（或总时长的一半，取小）看有没有帧；没有就当这条路不通
        probe = min(2.5, max(1.5, seconds / 4))
        end = time.monotonic() + probe
        while time.monotonic() < end:
            if self._stop.is_set():
                break
            if self._pressure_frames["left"] or self._pressure_frames["right"]:
                break
            time.sleep(0.1)
        if not (self._pressure_frames["left"] or self._pressure_frames["right"]):
            self._unsub_pressure(ros)
            return False
        end = time.monotonic() + max(0.0, seconds - probe)
        while time.monotonic() < end and not self._stop.is_set():
            time.sleep(0.2)
        self._unsub_pressure(ros)
        self._pressure_finish()
        return True

    def _pressure_ros_msg(self, side: str, msg: dict):
        if side not in self._pressure_seen:
            self._pressure_seen.add(side)
            self.log.emit("INFO", f"[INFO] 步骤5 {side} 压力消息字段："
                                  f"{sorted(k for k in (msg or {}).keys() if k != 'header')}")
        raw = (msg or {}).get("pressure") or (msg or {}).get("data") or \
              (msg or {}).get("values") or []
        self._apply_pressure(side, raw, (msg or {}).get("name"))

    def _unsub_pressure(self, ros):
        for topic in list(PRESSURE_TOPICS.values()):
            try:
                ros.unsubscribe(topic)
            except Exception:  # noqa: BLE001
                pass
            if topic in self._subs:
                self._subs.remove(topic)

    def _pressure_via_ssh(self, seconds: float):
        small = self._ssh_small()
        if small is None:
            self.log.emit("ERR", "[ERR] 步骤5 需要 SSH(小脑) 或可用的 ROSBridge")
            self.step_result.emit(5, False, "未连接小脑")
            return
        env = JC.ros_env_exports(self.ctx) + JC.ros_source_prefix()
        payload = json.dumps(PRESSURE_TOPICS, ensure_ascii=False)
        cmd = (env + "python3 -u -c " + shlex.quote(PRESSURE_SSH_SCRIPT)
               + f" {float(seconds):.1f} " + shlex.quote(payload))
        self.log.emit("INFO", f"[INFO] 步骤5 小脑 rospy 订阅（{seconds:g} s，"
                              f"6 通道含掌心）")

        def on_line(line: str):
            text = (line or "").strip()
            if not text or text.startswith("__DONE__"):
                return
            if not text.startswith("{"):
                self.log.emit("INFO", f"[SSH] {text[:180]}")
                return
            try:
                evt = json.loads(text)
            except Exception:  # noqa: BLE001
                return
            self._apply_pressure(evt.get("side"), evt.get("pressure"), evt.get("name"))

        try:
            small.run_interactive_stream(cmd, on_output=on_line,
                                         timeout=int(seconds) + 25,
                                         stop_event=self._stop)
        except Exception as e:  # noqa: BLE001
            self.log.emit("ERR", f"[ERR] 步骤5 小脑读取失败：{e}")
        self._pressure_finish()

    # ---------------- 步骤 6：配置传感器 ----------------
    def _run_rc(self, client, cmd: str) -> tuple[int, str]:
        """带退出码执行（client.run 本身不返回 rc）。"""
        out, err = client.run(f"set +e; {cmd}; rc=$?; printf '\\n__RC__:%s\\n' \"$rc\"")
        text = ((out or "") + "\n" + (err or "")).strip()
        rc = -1
        for line in text.splitlines():
            if "__RC__:" in line:
                tail = line.split("__RC__:")[1].strip()
                if tail.lstrip("-").isdigit():
                    rc = int(tail)
        clean = "\n".join(ln for ln in text.splitlines() if "__RC__:" not in ln).strip()
        return rc, clean

    def enable_force_sensor(self):
        """步骤 6：把 enable_force_sensor: true 写进**小脑(PICO)**中间件配置的 hand: 段。

        ⚠️ 目标机器是小脑（PICO），不是大脑（ORIN）：`_ssh_small()` = 登录页的
        「SSH (小脑)」（i18n 术语：小脑=PICO、大脑=ORIN）。中间件本体
        `zj_humanoid.service` 与它的配置目录 `~/.zj_humanoid/config/` 都只在小脑上。
        写错机器 → 配置不生效 → 六维力话题不发 → 后面必然测不出来。

        原版 `factory_enable_force_sensor`：1.4.0 起是「默认配置 + 项目配置」双层，
        项目配置会覆盖默认配置 —— 只改默认配置会被盖掉，看起来生效、重启后其实没开。
        """
        def work():
            client = self._ssh_small()
            if client is None:
                self.log.emit("ERR", "[ERR] 步骤6 需要 SSH(小脑)")
                return
            try:
                # ⚠️ `user_home` 是 **@property**（ssh/sftp_client.py:145），不是方法。
                # 旧代码写 `client.user_home()` → TypeError 被 except 吞掉 → 兜底成
                # `/home/naviai`，而现场真实用户是 nav01（000732d28064 上只有
                # `~/zj_humanoid/config/naviai_default.yaml`），路径整条错，
                # 结果永远是「未找到中间件配置」。2026-12-07 现场即此因。
                # 约定：**小脑=PICO 一律 /home/nav01，大脑=ORIN 一律 /home/naviai**。
                # 这里先问登录用户，再补一条 HOME_SMALL 兜底（万一用 root 登录，
                # user_home 会算出 /home/root，而配置实际在 nav01 家目录下）。
                home = home_of(client, "小脑")
                prefixes = [home] if home == HOME_SMALL else [home, HOME_SMALL]
                # 候选顺序 = 生效优先级（core/middleware_profile.py 的 write_priority）：
                #   有 `~/.zj_humanoid/config/` 的机型优先，没有就用 `~/zj_humanoid/config/`。
                # 两处文件名都叫 naviai_default.yaml —— 不存在 naviai_project.yaml，别猜。
                cands = [f"{p}/{sub}"
                         for p in prefixes
                         for sub in (".zj_humanoid/config/naviai_default.yaml",
                                     "zj_humanoid/config/naviai_default.yaml")]
                # 按 cands 顺序逐条试，输出顺序即优先级（echo 出来是展开后的绝对路径）
                probe = " ; ".join(f"[ -f {c} ] && echo {c}" for c in cands)
                out, _ = client.run(probe)
                hits = [ln.strip() for ln in (out or "").splitlines() if ln.strip()]
                target = hits[0] if hits else ""
                if not target:
                    # 标准路径都没有时**绝不猜文件**：六维力开关写错 yaml 会让
                    # 中间件整份配置失效（后续话题全不发，六维力直接测不出来），
                    # 比不写更糟。这里只定位、只报告，交给现场人工确认。
                    found, _ = client.run(
                        f"find {home} -maxdepth 4 -name 'naviai_*.yaml' "
                        "2>/dev/null | head -8")
                    hits2 = [ln.strip() for ln in (found or "").splitlines() if ln.strip()]
                    hits2.sort(key=lambda p: (0 if "/.zj_humanoid/" in p else 1, len(p)))
                    self.log.emit(
                        "ERR",
                        "[ERR] 小脑(PICO)上两个标准路径都没有 naviai_default.yaml，"
                        "已停止写入（避免改错文件导致中间件配置失效）")
                    self.log.emit(
                        "ERR",
                        (f"[ERR] 实际找到：{'、'.join(hits2)}" if hits2
                         else "[ERR] 家目录下没有任何 naviai_*.yaml"))
                    self.step_result.emit(6, False, "未找到中间件配置")
                    return
                host = str(getattr(client, "host", "") or "").strip()
                self.log.emit(
                    "INFO",
                    f"[INFO] 步骤6 配置六维力传感器 → 小脑(PICO)"
                    f"{' ' + host if host else ''} · {target}")
                rc, out = self._run_rc(
                    client, f"python3 -c {shlex.quote(FORCE_SENSOR_SCRIPT)} "
                            f"{shlex.quote(target)}")
                if rc != 0:
                    self.log.emit("ERR", f"[ERR] 更新配置失败（exit={rc}）：{out[:300]}")
                    self.force_rows.emit([(4, "配置失败", "-")])
                    self.step_result.emit(6, False, "六维力配置未写入")
                    return
                if out:
                    self.log.emit("INFO", f"[OUT] {out}")
                self.force_rows.emit([(4, "已写入", "待重启")])
                self.log.emit(
                    "OK",
                    "[OK] 六维力开关已写入小脑(PICO)配置；点本页「6) 重启中间件」"
                    "重启小脑 zj_humanoid.service 后生效")
            except Exception as e:  # noqa: BLE001
                self.force_rows.emit([(4, "配置失败", "-")])
                self.log.emit("ERR", f"[ERR] 配置六维力传感器失败：{e}")
                self.step_result.emit(6, False, "六维力配置失败")

        self._thread(work)

    def _mw_unit_state(self, client) -> tuple[str, str]:
        """回读小脑 zj_humanoid.service 的 (ActiveState, MainPID)。"""
        out, _ = client.run(
            "systemctl show -p ActiveState -p MainPID zj_humanoid.service 2>/dev/null")
        kv = {}
        for ln in (out or "").splitlines():
            if "=" in ln:
                k, v = ln.split("=", 1)
                kv[k.strip()] = v.strip()
        return kv.get("ActiveState", ""), kv.get("MainPID", "")

    def restart_mw_small(self):
        """步骤 6：在**小脑(PICO)**重启 zj_humanoid.service，让六维力开关生效。

        和步骤 2 的「重启中间件」不是一回事：
          · 开关 `hand.enable_force_sensor` 写在**小脑**的
            `~/.zj_humanoid/config/naviai_default.yaml`，读它的是小脑上的
            `zj_humanoid.service`（中间件本体）。
          · 步骤 2 打的是**大脑(ORIN)** 的 docker compose（navi_project /
            rosbridge 容器组），只做话题转发；重启它小脑不会重读配置，
            于是「配置写了、也重启了」但六维力依然测不出来。

        成功判据 = ActiveState=active 且 MainPID 与重启前不同、连续两次采样一致 ——
        只看 is-active 会在旧进程还没退干净时误报成功。
        """
        unit = "zj_humanoid.service"

        def run_sudo(cmd: str) -> str:
            client = self._ssh_small()
            if client is None:
                raise RuntimeError("需要 SSH(小脑)")
            pwd = getattr(self.ctx, "small_pwd", "")
            inner = "set +e; " + cmd
            if pwd:
                full = (f"echo {shlex.quote(pwd)} | "
                        f"sudo -S -p '' bash -lc {shlex.quote(inner)}")
            else:
                full = f"sudo bash -lc {shlex.quote(inner)}"
            out, err = client.run(full)
            return ((out or "") + (("\n" + err) if err else "")).strip()

        def work():
            try:
                client = self._ssh_small()
                if client is None:
                    self.log.emit("ERR", "[ERR] 步骤6 重启中间件需要 SSH(小脑)")
                    self.step_result.emit(6, False, "重启中间件需要 SSH(小脑)")
                    return
                # 与服务操作页同口径：list-units 覆盖已加载、list-unit-files 覆盖
                # 已安装未加载，任一命中即算存在 —— 不存在就别让 restart 安静"成功"。
                probe, _ = client.run(
                    f"systemctl list-units --all --no-legend {unit} 2>/dev/null | wc -l; "
                    f"systemctl list-unit-files --no-legend {unit} 2>/dev/null | wc -l")
                nums = [t for t in (probe or "").split() if t.isdigit()]
                if not any(n != "0" for n in nums):
                    self.log.emit(
                        "ERR",
                        f"[ERR] 小脑(PICO)上未找到 {unit}，重启未执行"
                        "（该服务只部署在小脑，请确认 SSH(小脑) 已连接）")
                    self.step_result.emit(6, False, "小脑无 zj_humanoid.service")
                    return
                old_state, old_pid = self._mw_unit_state(client)
                self.log.emit(
                    "INFO",
                    f"[INFO] 步骤6 在小脑(PICO)重启中间件 {unit}"
                    f"（重启前 {old_state or '未知'} · PID {old_pid or '-'}）…")
                run_sudo(f"systemctl restart {unit} --no-block")
                state, pid, stable = old_state, old_pid, 0
                end = time.monotonic() + 25.0
                while time.monotonic() < end:
                    time.sleep(0.6)
                    state, pid = self._mw_unit_state(client)
                    if state == "failed":
                        break
                    if state == "active" and pid and pid != old_pid:
                        stable += 1
                        if stable >= 2:
                            break
                    else:
                        stable = 0
                ok = state == "active" and bool(pid) and pid != old_pid
                if ok:
                    self.log.emit(
                        "OK",
                        f"[OK] 中间件已重启：active · PID {old_pid or '-'} → {pid}")
                    self.log.emit(
                        "INFO",
                        "[INFO] 再点「6) 采集 Force 基线」；仍收不到数据就在小脑上跑 "
                        f"rostopic hz {FORCE_TOPICS['left']} 看话题是否在发")
                else:
                    self.log.emit(
                        "ERR",
                        f"[ERR] 中间件未起来：{state or '未知'} · "
                        f"PID {old_pid or '-'} → {pid or '-'}"
                        "（看 journalctl -u zj_humanoid.service）")
                self.step_result.emit(6, ok,
                                      "中间件已重启" if ok else "中间件未起来")
            except Exception as e:  # noqa: BLE001
                self.log.emit("ERR", f"[ERR] 步骤6 重启中间件失败：{e}")
                self.step_result.emit(6, False, str(e))

        self._thread(work)

    def force_capture(self, mode: str):
        """mode: baseline | detect

        六维力表有 5 行（初始值/检测值/偏差/结论/传感器配置），
        原实现只回填「偏差」一行，其余行永远 `-` —— 报告里看不出基线、
        也看不出到底采到没有。这里采集/检测两个阶段都把该写的行一次补齐。

        ⚠️ **不判定合格/超差**（用户 2026-12-07 定，与原版 1.0.2 一致），
        **也不再有「判定阈值」行**（2026-12-07 用户要求删掉）。「结论」行只写
        「基线已采集」/「已采集」，偏差只记录不评价。
        """
        ros = self._ros()
        if ros is None:
            self.log.emit("ERR", "[ERR] 步骤6 需要 ROSBridge")
            self.step_result.emit(6, False, "未连接 ROS")
            return

        def _fmt(vals: list) -> str:
            return ", ".join(f"{v:.2f}" for v in vals[:3])

        def work():
            self.log.emit("INFO", f"[INFO] 步骤6 {mode} · 采样 0.6 s 窗口")
            try:
                out = {}
                missing = []
                for side, topic in FORCE_TOPICS.items():
                    latest = ros.read_latest(
                        topic, collect_sec=0.6, timeout_sec=3.0,
                        topic_type="geometry_msgs/WrenchStamped")
                    msg = latest.get("msg")
                    if not msg:
                        missing.append((side, topic, "3 s 内未收到任何消息"))
                        continue
                    force = (msg.get("wrench") or {}).get("force") or {}
                    if not all(k in force for k in ("x", "y", "z")):
                        missing.append((side, topic, "消息缺少 wrench.force.x/y/z"))
                        continue
                    out[side] = [float(force.get(k) or 0.0) for k in ("x", "y", "z")]
                # 无数据绝不能按 0 参与判定：基线 0 + 检测 0 → 偏差 0 → 假「合格」。
                # 2026-12-07 现场就是这条：配置没写进去、话题不发，界面照样显示合格。
                if missing:
                    for side, topic, why in missing:
                        self.log.emit("ERR", f"[ERR] 步骤6 {side} 无有效读数 · {topic} · {why}")
                    self.log.emit(
                        "ERR",
                        "[ERR] 步骤6 判为未完成：先点「6) 配置六维力传感器」写入"
                        "小脑(PICO)配置，再点「6) 重启中间件」重启小脑 "
                        "zj_humanoid.service，然后在小脑上 "
                        f"rostopic hz {FORCE_TOPICS['left']} 核对话题是否在发")
                    if mode == "baseline":
                        self.force_base = {}      # 旧基线可能是无效的 0，直接作废
                    self.force_rows.emit([(1, "-", "-"), (2, "-", "-"),
                                          (3, "未采到数据", "未采到数据")])
                    self.step_result.emit(6, False, "未收到六维力数据")
                    return
                if mode == "baseline":
                    self.force_base = out
                    rows = [(0, _fmt(out.get("left") or []), _fmt(out.get("right") or []))]
                    rows.append((3, "基线已采集", "基线已采集"))
                    self.force_rows.emit(rows)
                    for side, vals in out.items():
                        self.force.emit(side, vals)
                    self.log.emit("OK", "[OK] 步骤6 基线已采集")
                else:
                    # 基线缺失不是"判合格"问题，而是**偏差无从计算**：仍然拦下，
                    # 免得又回到「Δ 按 0 算」那条老路。
                    if any(side not in self.force_base for side in FORCE_TOPICS):
                        self.log.emit("ERR", "[ERR] 步骤6 无有效基线，无法计算偏差"
                                             "（请先点「6) 采集 Force 基线」）")
                        self.force_rows.emit([(2, "-", "-"),
                                              (3, "缺少基线", "缺少基线")])
                        self.step_result.emit(6, False, "缺少基线")
                        return
                    self.force_last = out
                    rows = []
                    side_max = {}
                    for side in ("left", "right"):
                        vals = out.get(side) or [0.0, 0.0, 0.0]
                        base = self.force_base[side]
                        delta = [abs(a - b) for a, b in zip(vals, base)]
                        self.force.emit(side, delta)
                        side_max[side] = max(delta) if delta else 0.0
                        self.log.emit("OK", f"[OK] {side} 偏差 "
                                            f"{', '.join(f'{d:.2f}' for d in delta)} N"
                                            f" · max {side_max[side]:.2f} N")
                    rows.insert(0, (1, _fmt(out.get("left") or []),
                                    _fmt(out.get("right") or [])))
                    # 出厂口径（用户 2026-12-07 定）：**不判定合格/超差**，只如实记录
                    # 偏差，与原版 1.0.2 行为一致 —— 原版只累积显示每轴最大差，无阈值。
                    rows.append((3, "已采集", "已采集"))
                    self.force_rows.emit(rows)
                    worst = max(side_max.values()) if side_max else 0.0
                    self.log.emit("OK", f"[OK] 步骤6 检测完成 · 最大偏差 {worst:.2f} N"
                                        "（只记录，不判定）")
                    self.step_result.emit(6, True, f"max Δ {worst:.2f} N")
                    return
                self.step_result.emit(6, True, mode)
            except Exception as e:  # noqa: BLE001
                self.log.emit("ERR", f"[ERR] 步骤6 {mode} 失败：{e}")
                self.step_result.emit(6, False, str(e))

        self._thread(work)

    # ---------------- 步骤 7：语音播报 ----------------
    def _svc(self, name: str, req: dict, timeout: float = 8.0) -> dict:
        """直连 rosbridge 调服务并**保留响应体**。

        `JC.call_service` 把响应丢掉、只回 `(True, "调用完成")`；可 audio 这一族
        服务把成败写在 `success` / `message` 里，丢了响应就只能报「调用完成」，
        等于给假绿。这里直连，拿回 dict 自己判。
        """
        ros = self._ros()
        if ros is None:
            raise RuntimeError("ROSBridge 未连接")
        return ros.call_service(name, req or {}, timeout=timeout) or {}

    def list_speakers(self):
        """查找扬声器 —— 只问 ROS `/zj_humanoid/audio/speaker/get_devices_list`。

        旧实现还会顺手 SSH 大脑 + 小脑各跑一次 `pactl list short sinks`，把结果
        并进列表。这两条**从来没给出过可用设备**（小脑只有 `auto_null`、大脑只有
        HDMI），却要串行等两次 SSH（paramiko 的 `stdout.read()` 没有超时，命令
        一挂就拖十几秒）—— 现场感受就是「点一下查找扬声器，整页卡住不动」。
        设备清单本来就由 `/speaker` 节点维护，问它就够；只有 ROS 完全没连上
        （`_svc` 抛异常）时才用一次**限时 4 s** 的 SSH 兜底，避免现场连不上
        ROS 时连列表都看不到。

        另外：`get_devices_list` 里那句「上一次使用的设备:XXX」要单独抽出来，
        并且**即使它不在设备表里**也要放在首位 —— 列表给的名字常是
        `UAC1.0 Device: USB Audio (hw:3,0)`，而记录里是声卡短名，旧实现因为
        「不在列表就不插」把这条丢了，下拉永远停在排序第一项。
        """
        def work():
            t0 = time.monotonic()
            rows: list[str] = []
            last_used = ""
            via = ""
            self.log.emit("INFO", f"[REQ] {SPEAKER_LIST} · 正在查询扬声器列表…")
            try:
                resp = self._svc(SPEAKER_LIST, {})
                if resp.get("success") is False:
                    self.log.emit("WARN", f"[WARN] get_devices_list 返回失败："
                                           f"{resp.get('message') or resp.get('status')}")
                rows, last_used = parse_speaker_devices(resp.get("devicelist"))
                if rows:
                    via = "ROS"
                self.log.emit("INFO", f"[RESP] get_devices_list 共 "
                                      f"{len(resp.get('devicelist') or [])} 项"
                                      f" · 可用 {len(rows)} 个"
                                      + (f" · 上次使用 {last_used}" if last_used else ""))
            except Exception as e:  # noqa: BLE001
                self.log.emit("WARN", f"[WARN] get_devices_list 不可用：{e}")
            if not rows:
                # ROS 不可用才兜底：只问大脑（小脑板子没有声卡），远端 `timeout`
                # 兜住 paramiko 无超时的问题，最多 4 s。
                big = self._ssh_big()
                if big is not None:
                    try:
                        out = self._run(big, "timeout 4 pactl list short sinks"
                                             " 2>/dev/null")
                    except Exception:  # noqa: BLE001
                        out = ""
                    for line in (out or "").splitlines():
                        parts = line.split()
                        if not parts or not parts[0].isdigit():
                            continue
                        name = parts[1] if len(parts) > 1 else parts[0]
                        if name and name not in rows:
                            rows.append(name)
                    if rows:
                        via = "SSH(大脑)"
                        self.log.emit("WARN", "[WARN] ROS 未给出设备，已退回大脑 "
                                              "pactl 结果（可能只是 HDMI/空设备）")
            self.speakers.emit(rows, last_used)
            ok = bool(rows)
            self.audio_result.emit("speakers", ok,
                                   {"rows": rows, "via": via,
                                    "last_used": last_used,
                                    "elapsed": round(time.monotonic() - t0, 2)})
            self.log.emit("OK" if ok else "WARN",
                          f"[{'OK' if ok else 'WARN'}] 找到 {len(rows)} 个扬声器"
                          + (f"（来源 {via}）" if via else "")
                          + f" · {time.monotonic() - t0:.1f} s")

        self._thread(work)

    def select_speaker(self, name: str):
        """选择扬声器 —— 原版 `factory_new_step7_select_speaker`，必须真调服务。"""
        def work():
            ok, note = self._select_speaker_sync(name)
            self.audio_result.emit("select", ok, {"name": name, "note": note})
            self.log.emit("OK" if ok else "ERR",
                          (f"[OK] 扬声器已选择：{name}" if ok
                           else f"[ERR] 选择扬声器被拒：{note or '-'}"))

        self._thread(work)

    def _select_speaker_sync(self, name: str) -> tuple[bool, str]:
        """同步选设备；名字带 `(hw:c,d)` 时**先**用 `plughw:c,d` 试。

        现场 `get_devices_list` 给的名字是
        `UAC1.0 Device: USB Audio (hw:3,0)`，而 `/speaker` 节点只认能解析出声卡
        索引的名字 —— 直接传原名必然先失败一次（还要多等一个 8 s 超时，界面就
        显得卡）。`plughw:3,0` 一定能解析，所以把它排前面；真的不行再退回原名。
        """
        name = str(name or "").strip()
        if not name:
            return False, "设备名为空"
        alias = alsa_plughw(name)
        cands = [name] if (not alias or alias == name) else [alias, name]
        note = ""
        for i, cand in enumerate(cands):
            try:
                self.log.emit("INFO", f"[REQ] {SPEAKER_SELECT} name={cand}")
                resp = self._svc(SPEAKER_SELECT, {"name": cand})
            except Exception as e:  # noqa: BLE001
                note = str(e)
                continue
            note = str(resp.get("message") or "")
            if resp.get("success") is not False:
                self._speaker_name = cand
                return True, note
            if i + 1 < len(cands):
                self.log.emit("WARN", f"[WARN] 选择 {cand} 被拒（{note}），"
                                      f"改用 {cands[i + 1]} 再试")
        return False, note

    def set_volume(self, volume: int, speaker: str = ""):
        """设置音量 —— 原版 `factory_new_step7_set_volume`，失败时按原版 amixer 兜底。

        现场 `set_volume` 只回一句「无法根据设备名 '...(hw:3,0)' 解析到声卡索引」：
        服务端要的是能解析出声卡索引的名字，而设备列表给的是「声卡名 + (hw:c,d)」。
        所以这里按「重选设备 → 再设一次 → 仍不行就直接 amixer」三级走，
        最后一级与 BrainSense `audio_play.set_volume()` 完全同一套做法。
        """
        def work():
            ok, note = self._apply_volume(int(volume), speaker)
            self.audio_result.emit("volume", ok,
                                   {"volume": int(volume), "note": note})
            self.log.emit("OK" if ok else "ERR",
                          (f"[OK] 音量已设置：{volume}" if ok
                           else f"[ERR] 设置音量被拒：{note or '-'}"))

        self._thread(work)

    def _apply_volume(self, volume: int, speaker: str = "") -> tuple[bool, str]:
        """把音量真的写下去，返回 (成功, 说明)。

        第一级就是现场给的那个接口：``/zj_humanoid/audio/speaker/set_volume``
        请求体 ``{"volume": 50}``（与厂商 `mw_audio.speaker_volume_set()` 一致）。

        ⚠️ **不要在设音量前自动 `select_device`**：旧实现只要下拉里的名字和上次
        选中的不同就先重选一次，而现场列表给的是
        `UAC1.0 Device: USB Audio (hw:3,0)` —— 这个重选本身就会失败/把当前设备
        弄乱，随后的 `set_volume` 才报「无法根据设备名解析到声卡索引」。
        选择设备是「7) 选择扬声器」那一步的事，这里直接设音量。

        失败仍保留两级兜底（与 BrainSense 原做法一致）：把名字换成 `plughw:c,d`
        重选一次再设；仍不行就在大脑上 `amixer` 直设。
        """
        vol = max(0, min(100, int(volume)))
        name = str(speaker or "").strip()
        self.log.emit("INFO", f"[REQ] {SPEAKER_VOLUME} volume={vol}"
                              + (f" · 设备 {name}" if name else ""))
        note = ""
        try:
            resp = self._svc(SPEAKER_VOLUME, {"volume": vol})
            if resp.get("success") is not False:
                return True, self._volume_note(vol, str(resp.get("message") or ""))
            note = str(resp.get("message") or resp or "服务返回失败")
        except Exception as e:  # noqa: BLE001
            note = str(e)
        self.log.emit("WARN", f"[WARN] 音量 {vol} 被服务拒绝：{note[:120]}")

        # ── 第二级：名字带 `(hw:c,d)` 时换成 `plughw:c,d` 重选一次再设 ──
        alias = alsa_plughw(name) or alsa_plughw(note) or alsa_plughw(self._speaker_name)
        if alias and alias != self._speaker_name:
            if self._select_speaker_sync(alias)[0]:
                try:
                    resp = self._svc(SPEAKER_VOLUME, {"volume": vol})
                    if resp.get("success") is not False:
                        self.log.emit("OK", f"[OK] 改按 {alias} 选设备后音量设置成功")
                        return True, self._volume_note(
                            vol, f"{alias} · {resp.get('message') or ''}".strip(" ·"))
                    note = str(resp.get("message") or note)
                except Exception as e:  # noqa: BLE001
                    note = str(e)
                self.log.emit("WARN", f"[WARN] 重选 {alias} 后仍失败：{note[:120]}")

        # ── 第三级：直接在大脑上 amixer（与原版 BrainSense 同一套）──
        ok, why = self._amixer_set_volume(vol, hint=note, name=name)
        if ok:
            self.log.emit("OK", f"[OK] 音量 {vol} 已用 amixer 直设（{why}）")
            return True, f"amixer 直设 · {why}"
        self.log.emit("ERR", f"[ERR] amixer 兜底也失败：{why}")
        return False, f"{note}；amixer 兜底失败：{why}"

    def _read_volume(self) -> str:
        """回读当前音量（`audio/GetVolume`）；读不到返回空串，不抛。"""
        try:
            r = self._svc(SPEAKER_GET_VOLUME, {}, timeout=4.0)
        except Exception:  # noqa: BLE001
            return ""
        val = r.get("volume")
        if val is None:
            return ""
        try:
            return str(int(float(val)))
        except (TypeError, ValueError):
            return str(val)

    def _volume_note(self, vol: int, base: str = "") -> str:
        """设置成功后的说明：带上服务消息 + **回读值**。

        只信 `success=True` 不够（现场踩过「服务回成功但没生效」的假绿），
        回读一次 `get_volume` 才能确认真的写进去了。
        """
        back = self._read_volume()
        if not back:
            return base
        if back != str(vol):
            self.log.emit("WARN", f"[WARN] 音量回读 {back} ≠ 设定 {vol}"
                                  "（服务报成功，但没真正生效）")
            return f"{base} · 回读 {back}（≠{vol}）".strip(" ·")
        self.log.emit("OK", f"[OK] 音量回读 {back}")
        return f"{base} · 回读 {back}".strip(" ·")

    def _amixer_set_volume(self, vol: int, hint: str = "",
                           name: str = "") -> tuple[bool, str]:
        """大脑上直接 `amixer -c <card> cset numid=<n> <vol>%`（BrainSense 的原做法）。

        /speaker 节点跑在大脑（192.168.217.100），声卡也在同一台机器上，
        所以 SSH 过去就能直接改，绕开服务端那个「设备名 → 声卡索引」的解析。
        `hint` 通常是服务报错原文，里面往往就带着 `(hw:3,0)`。
        """
        big = self._ssh_big()
        if big is None:
            return False, "未连接大脑"
        name = str(name or self._speaker_name or "")
        card = ""
        m = _HW_IN_NAME.search(name) or _HW_IN_NAME.search(str(hint or ""))
        if m:
            card = m.group(1)
        try:
            aplay = self._run(big, "timeout 5 aplay -l 2>/dev/null")
        except Exception as e:  # noqa: BLE001
            return False, f"aplay -l 失败：{e}"
        cards = _aplay_cards(aplay)
        if not card:
            # 名字里没有 hw:x,y 时按声卡名/设备名匹配一次
            for c, desc in cards:
                if name and (name in desc or desc in name):
                    card = c
                    break
            if not card:
                # 扬声器是 USB 声卡：优先挑 USB 那张，别再落到 HDMI 上
                usb = [c for c, d in cards if "usb" in d.lower()]
                if len(usb) == 1:
                    card = usb[0]
            if not card and len(cards) == 1:
                card = cards[0][0]
        if not card:
            return False, "在 aplay -l 里认不出该声卡"
        try:
            controls = self._run(big, f"timeout 5 amixer -c {card} controls 2>/dev/null")
        except Exception as e:  # noqa: BLE001
            return False, f"amixer controls 失败：{e}"
        numid = pick_amixer_numid(controls)
        if not numid:
            return False, f"声卡 {card} 没有可写的音量控件"
        try:
            rc, out = self._run_rc(
                big, f"timeout 5 amixer -c {card} cset numid={numid} {vol}%")
        except Exception as e:  # noqa: BLE001
            return False, f"amixer cset 失败：{e}"
        if rc != 0:
            return False, (out or f"rc={rc}")[:120]
        try:
            _rc, cget = self._run_rc(
                big, f"timeout 5 amixer -c {card} cget numid={numid}")
        except Exception:  # noqa: BLE001
            cget = ""
        pct = amixer_volume_pct(cget)
        return True, f"card {card} numid={numid} → {pct or f'{vol}%'}"

    def play_audio(self, text: str, file_path: str, volume: int = 50,
                   speaker: str = ""):
        """语音播报 —— **只走 media_play**（与旧版一致，播机器人本地固定音频）。

        现场与旧版结论（2026-11-26 复核）：
          - 中间件 1.5.2 起 `/zj_humanoid/audio/tts_service` 能回 success 但**不出声**；
          - `audio/MediaPlay` 请求只有 `string file_path`，在本机播放该文件；
          - 所以旧版早就把「按版本分流 TTS / 文件」统一成了 media_play。
        本次改回旧版口径：不再调 tts_service，`text` 只用于日志与报告展示。

        另一条历史教训：旧代码把 `{text, file_path, volume}` 一股脑发给 media_play，
        rosbridge 回 `Message type audio/MediaPlayRequest does not have a field text`，
        播报 100% 失败；请求体只能有 `file_path`。
        """
        def work():
            t0 = time.time()
            self.log.emit("INFO", f"[REQ] 播报：{text or file_path}（音量 {volume}）")
            vol_ok, vol_note = True, ""
            try:
                vol_ok, vol_note = self._apply_volume(int(volume), speaker)
                self.log.emit("OK" if vol_ok else "WARN",
                              f"[{'OK' if vol_ok else 'WARN'}] 音量 {volume}"
                              + ("" if vol_ok else f"：{vol_note}"))
            except Exception as e:  # noqa: BLE001
                vol_ok, vol_note = False, str(e)
                self.log.emit("WARN", f"[WARN] 音量设置失败（继续播放）：{e}")

            ok, note = False, ""
            try:
                self.log.emit("INFO", f"[REQ] {MEDIA_PLAY} file_path={file_path}")
                r = self._svc(MEDIA_PLAY, {"file_path": str(file_path)}, timeout=15.0)
                ok = r.get("success") is not False
                note = str(r.get("message") or "")
            except Exception as e:  # noqa: BLE001
                ok, note = False, str(e)
            elapsed = time.time() - t0
            self.audio_result.emit("play", ok, {
                "mode": "file", "elapsed": elapsed, "note": note,
                "text": text, "file_path": file_path,
                "volume": int(volume), "vol_ok": vol_ok, "vol_note": vol_note,
            })
            low = note.lower()
            if not ok and ("not found" in low or "不存在" in note):
                self.log.emit("WARN",
                              "[WARN] 媒体节点上没有这个文件（节点 /speaker @ 192.168.217.100，"
                              "不是本机）。可先用 /usr/share/sounds/alsa/Front_Center.wav "
                              "验证通路，再把音频放到该节点同路径下。")
            if ok:
                self.log.emit("OK", f"[OK] media_play 播放完成 · {elapsed:.1f}s · 音量 {volume}")
                self.step_result.emit(7, True, f"media_play 完成 · {elapsed:.1f}s")
            else:
                self.log.emit("ERR", f"[ERR] media_play 播放失败：{note}")
                self.step_result.emit(7, False, note or "播报失败")

        self._thread(work)

    # ---------------- 步骤 8：相机图像 ----------------
    CAMERA_TYPES = ("sensor_msgs/Image", "sensor_msgs/CompressedImage")
    # 有注册、但**永远不出帧**的派生话题：realsense 会 advertise
    # `.../compressedDepth`（类型也是 CompressedImage），实测订阅 8 s 零帧；
    # `theora` / `parameter_updates` 更不是图像。只有按类型筛不够，必须按名字剔。
    CAMERA_SKIP = ("/compresseddepth", "/compressed_depth", "/theora",
                   "/parameter_updates", "/parameter_descriptions")

    def camera_topics(self, include_all: bool = False):
        """刷新图像话题。

        原实现拿 `ros.list_topics()` 的元素当 dict 取 `.get("name")`，但
        `/rosapi/topics` 回的是平行数组 → `'str' object has no attribute 'get'`
        被 except 吞成一条 ERR，`topics` 信号从不发，画面墙永远空。改走
        `list_topics_with_types()`，并且**按消息类型 + 名字双重筛**。

        include_all=True 时连非图像话题一起列出（对应「显示全部话题」勾选框，
        之前那个框只建了控件没接槽，点了没反应）。
        """
        def work():
            ros = self._ros()
            if ros is None:
                self.log.emit("ERR", "[ERR] 步骤8 需要 ROSBridge")
                return
            try:
                pairs = ros.list_topics_with_types()
            except Exception as e:  # noqa: BLE001
                self.log.emit("ERR", f"[ERR] 列出相机话题失败：{e}")
                return
            out, dead = [], 0
            for name, typ in pairs:
                low = name.lower()
                if any(k in low for k in self.CAMERA_SKIP):
                    dead += 1
                    continue
                if typ not in self.CAMERA_TYPES and not include_all:
                    continue
                out.append((name, typ))
            self.topics.emit(out)
            self.log.emit("OK" if out else "WARN",
                          f"[{'OK' if out else 'WARN'}] 找到 {len(out)} 路"
                          f"{'话题（含非图像）' if include_all else '图像话题'}"
                          f"（共 {len(pairs)} 个话题，已剔 {dead} 个 compressedDepth/theora）")
            for name, typ in out[:12]:
                self.log.emit("INFO", f"[话题] {name} · {typ}")

        self._thread(work)

    def camera_subscribe(self, targets: list[tuple[str, str]]):
        ros = self._ros()
        if ros is None:
            self.log.emit("ERR", "[ERR] 步骤8 需要 ROSBridge")
            return
        self._stop.clear()

        def on_img(name: str, msg: dict, typ: str):
            img = _msg_to_image(msg, typ)
            if img is None:
                return
            h, w = img.height(), img.width()
            self.camera_frame.emit(name, img, f"{w}×{h}")

        def work():
            try:
                for name, typ in targets:
                    ros.subscribe(name, lambda m, n=name, t=typ: on_img(n, m, t),
                                  queue_length=1, throttle_rate=200, topic_type=typ)
                    self._subs.append(name)
                    self.log.emit("OK", f"[OK] 已订阅 {name}")
                while not self._stop.is_set():
                    time.sleep(0.2)
            except Exception as e:  # noqa: BLE001
                self.log.emit("ERR", f"[ERR] 相机订阅失败：{e}")
            finally:
                for name, _typ in targets:
                    try:
                        ros.unsubscribe(name)
                    except Exception:  # noqa: BLE001
                        pass
                self._subs.clear()

        self._thread(work)

    # ---------------- 步骤 9：底盘 ----------------
    def chassis_vel(self, linear: float, angular: float, axis: str = "both"):
        """方向点动。

        原版口径是「点方向 → 定时器 10 Hz 持续发 → 点停止/急停」，
        单发一帧底盘不会持续移动，所以这里维护目标速度并由后台线程循环发布。
        axis: forward / back / left / right / turn_l / turn_r / stop
        """
        if axis == "stop":
            self._thread(lambda: self._chassis_soft_stop(call_service=False))
            return

        speed = abs(float(linear or 0))
        turn = abs(float(angular or 0))
        vx = vy = wz = 0.0
        if axis == "forward":
            vx = speed
        elif axis == "back":
            vx = -speed
        elif axis == "left":
            vy = speed
        elif axis == "right":
            vy = -speed
        elif axis == "turn_l":
            wz = turn
        elif axis == "turn_r":
            wz = -turn

        if self._ros() is None:
            self.log.emit("ERR", "[ERR] 步骤9 需要 ROSBridge")
            self.step_result.emit(9, False, "未连接 ROS")
            return

        with self._chassis_lock:
            prev = dict(self._chassis_target)
        # 反向切换前先发一帧零速，消除方向抖动（原版 _step7_set_speeds 同口径）
        if (prev["vx"] * vx < 0) or (prev["vy"] * vy < 0) or (prev["wz"] * wz < 0):
            with self._chassis_lock:
                self._chassis_target.update({"vx": 0.0, "vy": 0.0, "wz": 0.0})
            self._chassis_publish_once()
        with self._chassis_lock:
            self._chassis_target.update({"vx": vx, "vy": vy, "wz": wz})

        self._ensure_chassis_pub()
        self.log.emit("OK", f"[OK] 底盘 {axis} · vx={vx:.2f} vy={vy:.2f} wz={wz:.2f}"
                            f"（{CHASSIS_HZ} Hz 持续发布，点「停止/急停」结束）")
        self.step_result.emit(9, True, axis)

    def _chassis_publish_once(self):
        ros = self._ros()
        if ros is None:
            return
        with self._chassis_lock:
            t = dict(self._chassis_target)
        ros.publish(CMD_VEL,
                    {"linear": {"x": t["vx"], "y": t["vy"], "z": 0.0},
                     "angular": {"x": 0.0, "y": 0.0, "z": t["wz"]}},
                    topic_type="geometry_msgs/Twist")

    def _ensure_chassis_pub(self):
        if self._chassis_pub is not None and self._chassis_pub.is_alive():
            return
        self._chassis_run.set()
        self._chassis_pub = threading.Thread(target=self._chassis_loop, daemon=True)
        self._chassis_pub.start()
        self.log.emit("INFO", f"[INFO] 底盘发布器已启动（{CHASSIS_HZ} Hz）")

    def _chassis_loop(self):
        period = 1.0 / CHASSIS_HZ
        while self._chassis_run.is_set():
            if self._ros() is None:
                break
            try:
                self._chassis_publish_once()
            except Exception as e:  # noqa: BLE001
                self.log.emit("WARN", f"[WARN] 底盘发布失败：{e}")
            self._chassis_run.wait(period)

    def chassis_emergency(self):
        """急停按钮：调整机停止服务 + 软停止。"""
        self._thread(lambda: self._chassis_soft_stop(call_service=True))

    def _chassis_soft_stop(self, call_service: bool = False):
        """软停止：速度按 0.7 逐级衰减，避免直接归零导致机器人摔倒。"""
        if call_service:
            try:
                JC.call_service(self.ctx, "ros", ROBOT_STOP, {}, timeout=5.0)
                self.log.emit("OK", f"[OK] 急停服务调用成功 {ROBOT_STOP}")
            except Exception as e:  # noqa: BLE001
                self.log.emit("ERR", f"[ERR] 急停服务调用失败：{e}")

        with self._chassis_lock:
            cur = dict(self._chassis_target)
        if any(cur.values()):
            steps = 8
            for i in range(steps):
                k = max(0.0, 1.0 - (i + 1) / steps)
                with self._chassis_lock:
                    self._chassis_target.update({"vx": cur["vx"] * k,
                                                 "vy": cur["vy"] * k,
                                                 "wz": cur["wz"] * k})
                time.sleep(0.05)
        with self._chassis_lock:
            self._chassis_target.update({"vx": 0.0, "vy": 0.0, "wz": 0.0})
        time.sleep(0.12)          # 让循环再发一帧零速
        self._chassis_run.clear()
        self.log.emit("OK", "[OK] 底盘已停止（软停止完成，发布器已停）")
        self.step_result.emit(9, True, "stop")

    def stop_chassis(self):
        """离开页面/重置时兜底：停发布器但不调急停服务。"""
        with self._chassis_lock:
            self._chassis_target.update({"vx": 0.0, "vy": 0.0, "wz": 0.0})
        self._chassis_run.clear()


# ---------------------------------------------------------------- 工具
FAIL_RE = re.compile(r"\[FAIL\]|❌|失败|Traceback|Test\s*Result\s*[:：]\s*Fail", re.I)
OK_RE = re.compile(r"\[OK\]|✅|成功|Test\s*Result\s*[:：]\s*Pass", re.I)
RC_RE = re.compile(r"EXIT_CODE\s*[:=]\s*(-?\d+)|__RC__:\s*(-?\d+)")


def judge_fat_output(lines) -> tuple[bool, str]:
    """按原版 `_judge_fat_output` 口径判定一遍脚本输出。

    出现 `[FAIL]` / Traceback / `Test Result: Fail` 即失败；有 EXIT_CODE 且非 0 也失败。
    取不到退出码时只看文本，不因未知就判失败。

    ⚠️ 失败处数**只数 `[FAIL]` 行**（一个动作一行）。以前是拿 `失败` 这个词到处数，
    于是「共执行 1 个动作，失败 1 个」这句汇总本身又被数成第 2 处、`Test Result: Fail`
    第 3 处 —— 现场一个动作没到位，界面却写「失败 3 处」，跟原版报告对不上。
    """
    text = "\n".join(str(x) for x in (lines or []))
    if not text.strip():
        return False, "没有输出"
    # 先把脚本自己的「汇总性说明」整行剔掉，剩下的才可能是逐动作的失败行：
    #   · 「共执行 40 个动作，失败 0 个，超差 3 处」 movej 收尾统计
    #   · 「以上超差按原厂判据不计失败（如需严格判定加 --strict）」 dexhand / movej
    judged = "\n".join(
        line for line in text.splitlines()
        if not re.search(r"共执行\s*\d+\s*个动作", line))
    # 失败处数 = `[FAIL]` 行数（一个动作一行）。`Test Result: Fail` / Traceback
    # 是同一件事的终局结论，只在没有 [FAIL] 行时兜底算 1 处。
    fails = len(re.findall(r"\[FAIL\]", judged, re.I))
    if not fails and re.search(r"Traceback|Test\s*Result\s*[:：]\s*Fail",
                               judged, re.I):
        fails = 1
    warns = 0
    for line in judged.splitlines():
        if "[WARN]" not in line.upper():
            continue
        if "不计失败" in line or "如需严格" in line:
            continue
        warns += 1
    oks = len(OK_RE.findall(text))
    rcs = [int(a or b) for a, b in RC_RE.findall(text) if (a or b)]
    rc = rcs[-1] if rcs else None
    warn_note = f" · 超差 {warns} 处" if warns else ""
    # 脚本自己会给终局结论，优先信它，关键词只作兜底
    explicit_pass = bool(re.search(r"Test\s*Result\s*[:：]\s*Pass", text, re.I))
    if explicit_pass and (rc is None or rc == 0) and not fails:
        return True, f"通过 {oks} 项{warn_note}" + (
            f" · EXIT_CODE={rc}" if rc is not None else "")
    if fails or (rc is not None and rc != 0):
        parts = []
        if fails:
            parts.append(f"失败 {fails} 处")
        if warns:
            parts.append(f"超差 {warns} 处")
        if rc is not None:
            parts.append(f"EXIT_CODE={rc}")
        return False, " · ".join(parts)
    return True, f"通过 {oks} 项{warn_note}" + (
        f" · EXIT_CODE={rc}" if rc is not None else "")


def _q(text: str) -> str:
    import shlex
    return shlex.quote(text)


def _step1_commands() -> dict:
    return {
        "l4t_boot": "cat /etc/nv_tegra_release 2>/dev/null | head -1",
        "l4t_root": "dpkg-query -W -f='${Version}' nvidia-l4t-core 2>/dev/null",
        "os": ". /etc/os-release 2>/dev/null; echo \"$PRETTY_NAME\"",
        "kernel": "uname -r",
        # JetPack 6 起 CUDA 的版本文件是 version.json（version.txt 已不再生成）；
        # cuDNN 在 JetPack 6 上是 libcudnn9-cuda-12（不是 libcudnn8）。
        # 只认旧路径会让这两项永远显示 "-"（2026-11-26 真机核实）。
        "cuda": ("if [ -f /usr/local/cuda/version.txt ]; then head -1 /usr/local/cuda/version.txt; "
                 "else sed -n 's/.*\"version\"[^\"]*\"\\([^\"]*\\)\".*/\\1/p' "
                 "/usr/local/cuda/version.json 2>/dev/null | head -1; fi"),
        "cudnn": ("v=$(dpkg-query -W -f='${Version}' libcudnn8 2>/dev/null); "
                  "[ -n \"$v\" ] || v=$(dpkg-query -W -f='${Version}' libcudnn9-cuda-12 2>/dev/null); "
                  "[ -n \"$v\" ] || v=$(dpkg-query -W -f='${Version}' libcudnn9 2>/dev/null); "
                  "echo \"$v\""),
        "robot_type": "printenv ROBOT_TYPE",
        "robot_name": "printenv ROBOT_NAME",
        "mw_ver": "printenv ZJ_VERSION",
        "embed_ver": "cat /opt/zj_humanoid/version 2>/dev/null || dpkg-query -W -f='${Version}' zj-humanoid 2>/dev/null",
        "orin_img": "cat /var/opt/base_harddisk_version 2>/dev/null",
        "pico_img": "cat /var/opt/base_harddisk_version 2>/dev/null",
        # 软件集 = `/var/opt/harddisk_version`（厂商/官方口径，见 BrainSense
        # `pylib/environment/os_info.py`：HARDDISK_FILE 对应 yaml 的 software_set；
        # 旧版 1.0.2 的 `_collect_system_info` 也是在大脑上 cat 这个文件）。
        # ⚠️ 2026-12-07 现场：WA1 这一行一直是 "-"，因为原先读的
        # `/opt/naviai/softset_version` 和 `/etc/naviai_version` 真机都不存在。
        # 值形如 `WA2LS_Ubuntu22.04_V1.0.16` / `WA1_Ubuntu22.04_V1.0.xx`，自带机型前缀。
        # 后两条只作老机型/自定义镜像的兜底，顺序不能反过来。
        "softset": ("cat /var/opt/harddisk_version 2>/dev/null "
                    "|| cat /opt/naviai/softset_version 2>/dev/null "
                    "|| cat /etc/naviai_version 2>/dev/null"),
        "upper_ver": "echo",
    }


def _jetpack_of(l4t: str) -> str:
    """L4T 版本 → JetPack 版本（官方对照表，够用即可）。"""
    try:
        major, minor = [int(x) for x in str(l4t).split(".")[:2]]
    except (TypeError, ValueError):
        return ""
    table = {(35, 1): "5.0.2", (35, 2): "5.0.2", (35, 3): "5.1", (35, 4): "5.1.1",
             (35, 5): "5.1.2", (36, 2): "6.0", (36, 3): "6.0", (36, 4): "6.1"}
    return table.get((major, minor), "")


def _numbers(values) -> list[float]:
    out = []
    for v in values or []:
        try:
            out.append(float(v))
        except (TypeError, ValueError):
            continue
    return out


def _msg_to_image(msg: dict, typ: str) -> "QImage | None":
    """ROS Image / CompressedImage → QImage（实现在 services/camera.py）。"""
    from services.camera import decode_msg_image
    return decode_msg_image(msg, typ)
