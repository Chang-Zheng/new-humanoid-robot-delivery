"""06 关节控制的服务层 —— MoveJ / 灵巧手 / 示教 / 归位 / 安全锁。

对齐原版 `_on_run_movej` / `_on_run_finger_test` / `_on_enter_teach_mode` /
`_on_go_home` / `_poll_safety_lock_state`，两种通道（ROSBridge / SSH 小脑）都保留：

- MoveJ 服务名以官方清单 `interfances.json` 为准：`movej/left_arm` `right_arm`
  `dual_arm` `neck` `waist` **`lift`**（不是 lifting）`whole_body`。
- 部位必须在调用前就能确定：未知部位直接报错，**绝不静默回落到左臂**
  （旧代码 `service_map.get(arm_type, left_arm)` 就把脖子/升降全当成左臂执行过）。
- 手指走 `hand/joint_switch/{left,right,dual}`，请求字段名不能猜死：
  先按 `joint` 试，失败再退 `joints` / `position` / `positions`。
  旧代码直接把数组当请求体，roslibpy 会 `dict.update(list)` → 解包 float 崩溃。
- 指令一律丢到线程里跑，UI 只收信号（GUI 线程绝不做同步 RPC）。
"""

from __future__ import annotations

import json
import shlex
import threading

from PyQt6.QtCore import QObject, pyqtSignal

from core import robot_models as RM

# ---------------------------------------------------------------- 部位 / 关节
PART_ARM_TYPE = {"左臂": 1, "右臂": 2, "双臂": 3, "脖子": 4, "腰部": 8,
                 "升降": 16, "全身": 15}

PART_ORDER = ["左臂", "右臂", "双臂", "脖子", "腰部", "升降", "全身"]

MOVEJ_SERVICE = {
    1: "/zj_humanoid/upperlimb/movej/left_arm",
    2: "/zj_humanoid/upperlimb/movej/right_arm",
    3: "/zj_humanoid/upperlimb/movej/dual_arm",
    4: "/zj_humanoid/upperlimb/movej/neck",
    8: "/zj_humanoid/upperlimb/movej/waist",
    16: "/zj_humanoid/upperlimb/movej/lift",
    15: "/zj_humanoid/upperlimb/movej/whole_body",
}

# 归位：与原版一致（脖子单独一个服务，其余一律双臂 go_down）
GO_HOME_SERVICE = {4: "/zj_humanoid/upperlimb/go_home/neck"}
GO_HOME_DEFAULT = "/zj_humanoid/upperlimb/go_down/dual_arm"

TEACH_ENTER = "/zj_humanoid/upperlimb/teach_mode/enter"
TEACH_EXIT = "/zj_humanoid/upperlimb/teach_mode/exit"
UNLOCK_SERVICE = "/zj_humanoid/upperlimb/unlock"

FINGER_SERVICE = {
    "left": "/zj_humanoid/hand/joint_switch/left",
    "right": "/zj_humanoid/hand/joint_switch/right",
    "dual": "/zj_humanoid/hand/joint_switch/dual",
}

JOINT_TOPIC = "/zj_humanoid/upperlimb/joint_states"
FINGER_TOPIC = "/zj_humanoid/hand/joint_states"

SAFETY_LOCK_SERVICES = (
    "/zj_humanoid/upperlimb/safetyLock",
    "/zj_humanoid/upperlimb/safety_lock",
    "/zj_humanoid/upperlimb/getSafetyLock",
    "/zj_humanoid/upperlimb/get_safety_lock",
)

# 部位 → 关节数（用于提示「选错部位」，与官方 SDK 关节顺序一致）
_L_ARM_WA2 = ["Chest_Z_L", "Shoulder_Y_L", "Shoulder_X_L", "Shoulder_Z_L",
              "Elbow_L", "Wrist_Z_L", "Wrist_Y_L", "Wrist_X_L"]
_R_ARM_WA2 = ["Chest_Z_R", "Shoulder_Y_R", "Shoulder_X_R", "Shoulder_Z_R",
              "Elbow_R", "Wrist_Z_R", "Wrist_Y_R", "Wrist_X_R"]
_L_ARM_WA1 = _L_ARM_WA2[1:]
_R_ARM_WA1 = _R_ARM_WA2[1:]
_NECK = ["Neck_Z", "Neck_Y"]
_WAIST_WA2 = ["Pitch_Y_B", "Pitch_Y_M", "Waist_Z", "Waist_Y"]
_WAIST_WA1 = ["Waist_Z", "Waist_Y", "Lifting_Z"]
_LIFT_WA1 = ["Lifting_Z"]


def model_of(ctx) -> str:
    m = str(getattr(ctx, "robot_model", "") or "").strip().upper()
    return m or "WA2"


def ssh_ros(ctx, cmd: str, timeout: int = 20):
    """在小脑上跑一条已 source 过 ROS 环境的命令（其他服务层共用）。"""
    client = getattr(ctx, "ssh", None)
    if client is None or not getattr(client, "ssh", None):
        raise RuntimeError("SSH(小脑) 未连接")
    inner = (
        "source ~/.bashrc >/dev/null 2>&1 || true; "
        "source /opt/ros/noetic/setup.bash >/dev/null 2>&1 || true; "
        "for d in \"$HOME/catkin_ws/devel\" \"$HOME/catkin_ws/install\" \"$HOME/ros_ws/devel\"; do "
        "if [ -f \"$d/setup.bash\" ]; then source \"$d/setup.bash\" >/dev/null 2>&1 || true; fi; "
        "done; "
        f"if command -v timeout >/dev/null 2>&1; then timeout {int(timeout)} bash -c "
        f"{shlex.quote(cmd)}; else bash -c {shlex.quote(cmd)}; fi"
    )
    return client.run(f"bash -lc {shlex.quote(inner)}")


def ros_env_exports(ctx, timeout: int = 15) -> str:
    """给远端 Python 脚本补 ROS 环境变量前缀。

    `SshSftpClient.run_interactive_stream` 走的是**非登录** `bash -c`，而小脑
    `~/.bashrc` 顶部的 `case $- in *i*) ;; *) return;; esac` 会直接 return，
    里面的 `export ROS_MASTER_URI=http://192.168.217.1:11311` 根本不执行。
    后果分两级：
      · 脚本只 `import rospy` 的 → `ModuleNotFoundError: No module named 'rospy'`
        （连 PYTHONPATH 都没有，工厂页第 3/4 步就是这样）；
      · 能 import 但没建好节点的 → rospy 去连 `localhost:11311`，刷
        `Unable to register with master node`，一帧不发（ServoJ 远端脚本）。

    这里先用登录 shell（`ssh_ros` 内部是 `bash -lc`）探一次真实值，
    再把三个变量显式 export 到命令前面 —— 不改「远端命令用 bash -c」的约定。
    """
    try:
        out, _err = ssh_ros(ctx, 'echo "$ROS_MASTER_URI|$ROS_HOSTNAME|$ROS_IP"',
                            timeout=timeout)
    except Exception:  # noqa: BLE001
        return ""
    line = ""
    for raw in (out or "").splitlines():
        if "|" in raw:
            line = raw.strip()
            break
    if not line:
        return ""
    parts = [p.strip() for p in line.split("|")]
    keys = ("ROS_MASTER_URI", "ROS_HOSTNAME", "ROS_IP")
    envs = [f"{k}={shlex.quote(v)}" for k, v in zip(keys, parts) if v]
    if not envs:
        return ""
    return "export " + " ".join(envs) + "; "


def ros_source_prefix() -> str:
    """source ROS 环境的前缀（补 PYTHONPATH，`rospy` 与 `pylib` 都靠它）。"""
    return (
        "source /opt/ros/noetic/setup.bash >/dev/null 2>&1 || true; "
        "for d in \"$HOME/catkin_ws/devel\" \"$HOME/catkin_ws/install\" "
        "\"$HOME/ros_ws/devel\"; do "
        "if [ -f \"$d/setup.bash\" ]; then source \"$d/setup.bash\" >/dev/null 2>&1 || true; fi; "
        "done; "
    )


def call_service(ctx, transport: str, service: str, request: dict,
                 timeout: float = 20.0):
    """按通道调用服务：`("ros"|"ssh", service, request)` → (ok, 文本)。

    ROS 通道走 roslibpy；SSH 通道在小脑上 `rosservice call`（YAML 用 JSON 代替，
    YAML 是 JSON 的超集，`{arm_type: 1}` 同 `{"arm_type": 1}`）。
    """
    if transport == "ssh":
        payload = json.dumps(request or {}, ensure_ascii=False)
        out, err = ssh_ros(ctx, f"rosservice call {service} {shlex.quote(payload)}",
                           timeout=int(timeout))
        text = ((out or "") + "\n" + (err or "")).strip()
        low = text.lower()
        if "is not available" in low or "does not exist" in low or "error" in low:
            raise RuntimeError(text or f"服务不可用: {service}")
        return True, text
    ros = getattr(ctx, "ros", None)
    if ros is None or not getattr(ros, "check_connection", lambda: False)():
        raise RuntimeError("ROSBridge 未连接")
    ros.call_service(service, request or {}, timeout=timeout)
    return True, "调用完成"


def joints_for(part: str, model: str = "WA2") -> list[str]:
    """部位 → 关节名列表（仅用于校验关节数与回填顺序）。

    机型只影响**关节集合**，所以先归到家族（`core.robot_models`）：
    `U2`/`U2-S`/`U2_WA1` 都是 WA1 结构，只是下拉里单列；`WA2_LS`/`WA2-D`
    都是 WA2。认不出的型号仍按 WA2 兜底（历史行为，别改，否则旧配置全崩）。
    """
    m = RM.joint_family(model) or "WA2"
    left = _L_ARM_WA1 if m in ("WA1", "I2") else _L_ARM_WA2
    right = _R_ARM_WA1 if m in ("WA1", "I2") else _R_ARM_WA2
    if part == "左臂":
        return list(left)
    if part == "右臂":
        return list(right)
    if part == "双臂":
        return list(left) + list(right)
    if part == "脖子":
        return list(_NECK)
    if part == "腰部":
        if m == "WA1":
            return list(_WAIST_WA1)
        if m == "I2":
            return ["A_Waist"]
        return list(_WAIST_WA2)
    if part == "升降":
        return list(_LIFT_WA1) if m == "WA1" else []
    if part == "全身":
        if m == "WA1":
            return list(left) + list(right) + _NECK + _WAIST_WA1
        if m == "I2":
            return list(left) + list(right) + _NECK + ["A_Waist"]
        return list(left) + list(right) + _NECK + _WAIST_WA2
    return []


def sorted_joint_positions(msg: dict, model: str = "WA2") -> list[float]:
    """从 JointState 里按官方关节顺序取位置。

    ⚠️ 不能按名字排序取前 N 个：真机 position 是「前段左臂、后段右臂」，
    按名字排会把左右手混在一起（历史 bug）。先按 joint_states 自带顺序原样取，
    数量对不上才按名字顺序兜底。
    """
    if not isinstance(msg, dict):
        return []
    names = [str(n) for n in (msg.get("name") or [])]
    pos = [float(p) for p in (msg.get("position") or [])]
    if not pos:
        return []
    if not names or len(names) != len(pos):
        return pos
    return pos


def read_positions(ctx, transport: str, part: str, model: str = "WA2") -> list[float]:
    """读取某部位当前关节角（阻塞调用，调用方自己放线程）。

    ROS 通道用 `read_latest` 收 0.7 s 取最后一帧；SSH 通道 `rostopic echo -n 3`
    取最后一个消息块（只 echo 一帧会拿到订阅瞬间积压的旧帧）。
    """
    vals: list[float] = []
    ros = getattr(ctx, "ros", None)
    if transport != "ssh" and ros is not None and getattr(ros, "check_connection", lambda: False)():
        out = ros.read_latest(JOINT_TOPIC, collect_sec=0.7, timeout_sec=3.0)
        msg = out.get("msg")
        if msg is None:
            raise RuntimeError(f"3 s 内没收到 {JOINT_TOPIC} 的帧")
        vals = sorted_joint_positions(msg, model)
    else:
        out, err = ssh_ros(ctx, f"timeout 3 rostopic echo -n 3 {JOINT_TOPIC}", timeout=8)
        text = (out or "") + "\n" + (err or "")
        blocks = [b for b in text.split("---") if "position" in b]
        if not blocks:
            raise RuntimeError("SSH 未取到关节状态：" + (text.strip()[:160] or "空输出"))
        vals = _parse_joint_state_block(blocks[-1])
    names = joints_for(part, model)
    if names and len(vals) >= len(names):
        vals = _slice_for_part(vals, part, model)
    if not vals:
        raise RuntimeError("无法解析关节状态")
    return vals


def read_finger_positions(ctx, transport: str, hand: str) -> list[float]:
    """读取手指当前位姿（12 个值；单侧返回 6 个）。"""
    vals: list[float] = []
    ros = getattr(ctx, "ros", None)
    if transport != "ssh" and ros is not None and getattr(ros, "check_connection", lambda: False)():
        out = ros.read_latest(FINGER_TOPIC, collect_sec=0.7, timeout_sec=3.0)
        vals = [float(p) for p in ((out.get("msg") or {}).get("position") or [])]
    else:
        out, err = ssh_ros(ctx, f"timeout 3 rostopic echo -n 5 {FINGER_TOPIC}", timeout=8)
        text = (out or "") + "\n" + (err or "")
        blocks = [b for b in text.split("---") if "position" in b]
        if not blocks:
            raise RuntimeError("SSH 未取到手指状态")
        vals = _parse_joint_state_block(blocks[-1])
    if not vals:
        raise RuntimeError("无法解析手指关节状态")
    key = _hand_key(hand)
    if len(vals) >= 12:
        vals = vals[:6] if key == "left" else (vals[6:12] if key == "right" else vals[:12])
    return vals


class JointControlService(QObject):
    log = pyqtSignal(str, str)             # level, text
    movej_filled = pyqtSignal(list)        # 读取到的当前姿态
    finger_filled = pyqtSignal(list, str)  # 12 个值, 说明
    safety = pyqtSignal(str, str)          # 文本, 颜色
    busy = pyqtSignal(str, bool)           # 动作名, 是否在跑
    action_done = pyqtSignal(str, bool, str)   # 动作名, 是否成功, 错误文本

    def __init__(self, ctx, parent=None):
        super().__init__(parent)
        self.ctx = ctx
        self.transport = "ros"
        self._lock = threading.Lock()

    # ---------------- 内部 ----------------
    def _ros(self):
        ros = getattr(self.ctx, "ros", None)
        if ros is not None and getattr(ros, "check_connection", lambda: False)():
            return ros
        return None

    def _ssh(self):
        client = getattr(self.ctx, "ssh", None)
        if client is not None and getattr(client, "ssh", None):
            return client
        return None

    def _ssh_ros(self, cmd: str, timeout: int = 20):
        """在小脑上跑一条已经 source 过 ROS 环境的命令。"""
        return ssh_ros(self.ctx, cmd, timeout)

    def _call(self, service: str, request: dict, timeout: float = 20.0):
        """按当前通道调用一个服务；返回 (ok, 文本)。"""
        return call_service(self.ctx, self.transport, service, request, timeout)

    def _async(self, kind: str, fn):
        def run():
            self.busy.emit(kind, True)
            ok, msg = True, ""
            try:
                fn()
            except Exception as e:  # noqa: BLE001
                ok, msg = False, str(e)
                self.log.emit("ERR", f"[ERR] {msg}")
            finally:
                self.busy.emit(kind, False)
                self.action_done.emit(kind, ok, msg)

        threading.Thread(target=run, daemon=True).start()

    # ---------------- MoveJ ----------------
    def read_movej(self, part: str, model: str | None = None):
        def work():
            # `model` 由页面传（序列动作页可临时切机型）；不传才用全局型号
            mdl = model or model_of(self.ctx)
            self.log.emit("INFO", f"[REQ] 读取当前姿态（{part}）…")
            vals = read_positions(self.ctx, self.transport, part, mdl)
            self.log.emit("OK", f"[OK] 已读取当前{part}姿态（{len(vals)} 个关节）")
            self.movej_filled.emit(vals)

        self._async("read_movej", work)

    def exec_movej(self, part: str, joints, v: float = 1.0, acc: float = 5.0,
                   model: str | None = None):
        arm_type = PART_ARM_TYPE.get(part)
        service = MOVEJ_SERVICE.get(arm_type or -1)
        if not service:
            self.log.emit("ERR", f"[ERR] 不支持的 MoveJ 部位「{part}」，"
                                 "可用：左臂 / 右臂 / 双臂 / 脖子 / 腰部 / 升降 / 全身")
            return
        # `model` 由页面传（关节控制页可临时切 WA1/WA2-LS 等口径）；
        # 不传才用全局型号 —— 长度校验必须和实际下单的机型口径一致。
        mdl = model or model_of(self.ctx)
        expect = joints_for(part, mdl)
        if expect and len(expect) != len(joints):
            self.log.emit("WARN", f"[WARN] 目标数组有 {len(joints)} 个值，但「{part}」"
                                   f"按 {mdl} 需要 {len(expect)} 个"
                                   f"（{', '.join(expect)}），请确认部位/机型是否选对")

        def work():
            self.log.emit("INFO", f"[REQ] MoveJ「{part}」→ {service}")
            req = {"joints": [float(x) for x in joints], "v": float(v),
                   "acc": float(acc), "t": 0.0, "is_async": False,
                   "arm_type": arm_type}
            _ok, text = self._call(service, req, timeout=30.0)
            self.log.emit("OK", f"[OK] MoveJ 执行完成（{part}）"
                                + (f" · {text[:80]}" if text and text != "调用完成" else ""))

        self._async("movej", work)

    # ---------------- 灵巧手 ----------------
    def read_finger(self, hand: str):
        def work():
            self.log.emit("INFO", f"[REQ] 读取{hand}手指位姿 …")
            vals = read_finger_positions(self.ctx, self.transport, hand)
            self.log.emit("OK", f"[OK] 已读取{hand}手指姿态（{len(vals)} 个值）")
            self.finger_filled.emit(vals, f"读取{hand}")

        self._async("read_finger", work)

    def exec_finger(self, hand: str, joints):
        key = _hand_key(hand)
        service = FINGER_SERVICE[key]
        vals = [float(x) for x in joints]
        if key == "dual" and len(vals) == 6:
            self.log.emit("WARN", f"[WARN] 双手执行需要 12 个值，当前 {len(vals)} 个，"
                                  "将按同一组值下发给双手")
            vals = vals * 2

        def work():
            self.log.emit("INFO", f"[REQ] 手指测试「{hand}」→ {service}")
            last_err = None
            # 真机 `rossrv show hand/HandJoint` = `float32[] q` ——
            # 只有 `q` 是对的；旧版按 joint/joints/position/positions 试，
            # 四个字段全不存在，手指测试在真机上 100% 失败。
            for field in ("q", "joint", "joints", "position", "positions"):
                try:
                    self._call(service, {field: vals}, timeout=20.0)
                    self.log.emit("OK", f"[OK] 手指测试执行完成（{hand}）")
                    return
                except Exception as e:  # noqa: BLE001
                    last_err = e
            raise RuntimeError(f"手指测试失败：{last_err}")

        self._async("finger", work)

    # ---------------- 示教 / 归位 / 安全锁 ----------------
    def teach(self, enter: bool, part: str = "全身"):
        arm_type = PART_ARM_TYPE.get(part, 15)
        service = TEACH_ENTER if enter else TEACH_EXIT
        word = "进入" if enter else "退出"

        def work():
            self.log.emit("INFO", f"[REQ] {word}示教模式（{part}，arm_type={arm_type}）")
            self._call(service, {"arm_type": arm_type}, timeout=15.0)
            self.log.emit("OK", f"[OK] 已{word}{part}示教模式")

        self._async("teach", work)

    def go_home(self, part: str = "全身"):
        arm_type = PART_ARM_TYPE.get(part, 15)
        service = GO_HOME_SERVICE.get(arm_type, GO_HOME_DEFAULT)

        def work():
            self.log.emit("INFO", f"[REQ] 归位（{part}）→ {service}")
            _ok, text = self._call(service, {}, timeout=25.0)
            self.log.emit("OK", f"[OK] 归位完成（{part}）"
                                + (f" · {text[:80]}" if text and text != "调用完成" else ""))

        self._async("home", work)

    def unlock(self):
        """解除上肢保护（原版 `_on_unlock_upperlimb` 8042）。

        解锁后安全锁状态会变，顺手重查一次，避免顶部胶囊还显示「已锁定」。
        """
        def work():
            self.log.emit("INFO", f"[REQ] 解除上肢保护 → {UNLOCK_SERVICE}")
            ok, text = self._call(UNLOCK_SERVICE, {}, timeout=15.0)
            if ok:
                self.log.emit("OK", "[OK] 已解除上肢保护"
                                    + (f" · {text[:80]}" if text and text != "调用完成" else ""))
                self.check_safety()
            else:
                self.log.emit("ERR", f"[ERR] 解除保护失败：{text[:120]}")

        self._async("unlock", work)

    def check_safety(self):
        def work():
            state = None
            for service in SAFETY_LOCK_SERVICES:
                try:
                    if self.transport == "ssh":
                        out, err = self._ssh_ros(f"rosservice call {service} '{{}}'", timeout=6)
                        text = ((out or "") + "\n" + (err or "")).strip()
                        low = text.lower()
                        if "is not available" in low or "does not exist" in low:
                            continue
                        state = _parse_lock(_parse_yaml(text))
                    else:
                        ros = self._ros()
                        if ros is None:
                            raise RuntimeError("未连接")
                        resp = ros.call_service(service, {}, timeout=2.5)
                        state = _parse_lock(resp if isinstance(resp, dict) else {})
                    if state is not None:
                        break
                except Exception:  # noqa: BLE001
                    continue
            if state is None:
                self.safety.emit("安全保护: 未知", "#9AA0A6")
            else:
                self.safety.emit("安全保护正常" if not state else "安全保护已锁定",
                                 "#34A853" if not state else "#EA4335")

        self._async("safety", work)

    # ---------------- 手指预设（config/finger_joints.yaml） ----------------
    def finger_presets(self) -> list[tuple[str, list[float]]]:
        return load_finger_presets()

    def save_custom_preset(self, values) -> str:
        path = save_custom_preset(values)
        self.log.emit("OK", f"[OK] 已保存自定义预设 → {path}")
        return path


# ---------------------------------------------------------------- 预设文件
def _preset_path() -> str:
    import os
    import sys

    meipass = getattr(sys, "_MEIPASS", "")
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    candidates = []
    if meipass:
        candidates.append(os.path.join(meipass, "config", "finger_joints.yaml"))
    candidates.append(os.path.join(root, "config", "finger_joints.yaml"))
    candidates.append(os.path.join(root, "Humanode_Naviai-main", "utils", "finger_joints.yaml"))
    return next((p for p in candidates if os.path.isfile(p)), candidates[0])


def is_builtin_preset(name: str) -> bool:
    """内置预设（original / preset_N）不可覆盖、不可删除。"""
    n = str(name or "").strip()
    return n == "original" or n.startswith("preset_")


def _read_preset_file(path: str) -> dict:
    import os

    if not os.path.isfile(path):
        return {}
    try:
        import yaml

        with open(path, "r", encoding="utf-8") as fh:
            data = yaml.safe_load(fh) or {}
    except Exception:  # noqa: BLE001
        return {}
    return data if isinstance(data, dict) else {}


def _custom_presets(data: dict) -> dict[str, list[float]]:
    """自定义预设 `{名称: [值]}`。

    新版写 `custom_presets`（可命名的多条）；旧版只有一个单槽 `custom_preset`
    （list，或 `{left:…, right:…}` 字典），这里都兼容成一条名为 `custom` 的预设，
    保证老存档里的值不会凭空消失。
    """
    out: dict[str, list[float]] = {}
    named = data.get("custom_presets")
    if isinstance(named, dict):
        for key, vals in named.items():
            if not isinstance(vals, list) or not vals:
                continue
            try:
                out[str(key)] = [float(x) for x in vals]
            except (TypeError, ValueError):
                continue
    if out:
        return out
    legacy = data.get("custom_preset")
    if isinstance(legacy, dict):
        legacy = legacy.get("left") or legacy.get("right") or []
    if isinstance(legacy, list) and legacy:
        try:
            out["custom"] = [float(x) for x in legacy]
        except (TypeError, ValueError):
            pass
    return out


def load_finger_presets() -> list[tuple[str, list[float]]]:
    """`original` + `finger_dof.preset_N` + 自定义预设（按文件里的顺序）。"""
    data = _read_preset_file(_preset_path())
    presets: list[tuple[str, list[float]]] = []
    original = data.get("original")
    if isinstance(original, dict) and isinstance(original.get("Position"), list):
        presets.append(("original", [float(x) for x in original["Position"]]))
    dof = data.get("finger_dof") or {}
    if isinstance(dof, dict):
        for key in sorted(dof.keys(), key=lambda it: int(it) if str(it).isdigit() else str(it)):
            pos = (dof.get(key) or {}).get("Position")
            if isinstance(pos, list) and pos:
                presets.append((f"preset_{key}", [float(x) for x in pos]))
    for name, vals in _custom_presets(data).items():
        presets.append((name, vals))
    return presets


def save_named_preset(name: str, values) -> str:
    """新增 / 覆盖一条自定义预设，写回 `config/finger_joints.yaml`。

    内置预设名（original / preset_N）一律拒绝，避免把出厂预设改坏。
    """
    import yaml

    key = str(name or "").strip()
    if not key:
        raise ValueError("预设名称不能为空")
    if is_builtin_preset(key):
        raise ValueError(f"「{key}」是内置预设名，请换一个名称")
    path = _preset_path()
    data = _read_preset_file(path)
    customs = _custom_presets(data)
    vals = [float(x) for x in values]
    customs[key] = vals
    data["custom_presets"] = {k: [float(x) for x in v] for k, v in customs.items()}
    # 旧版程序只认单槽 custom_preset：镜像一份最近保存的值，老版本至少能读到
    data["custom_preset"] = vals
    with open(path, "w", encoding="utf-8") as fh:
        yaml.dump(data, fh, allow_unicode=True, default_flow_style=False,
                  sort_keys=False)
    return path


def save_custom_preset(values) -> str:
    """兼容旧调用：等价于保存名为 `custom` 的自定义预设。"""
    return save_named_preset("custom", values)


def delete_named_preset(name: str) -> str:
    """删除一条自定义预设，返回文件路径。

    内置预设（original / preset_N）拒绝删除 —— 那是出厂数据，删了现场没法恢复。
    删的若是旧版单槽 `custom_preset` 镜像，一并清掉，避免旧版程序又把它读回来。
    """
    import yaml

    key = str(name or "").strip()
    if not key:
        raise ValueError("预设名称不能为空")
    if is_builtin_preset(key):
        raise ValueError(f"「{key}」是内置预设，不可删除")
    path = _preset_path()
    data = _read_preset_file(path)
    customs = _custom_presets(data)
    if key not in customs:
        raise ValueError(f"没有名为「{key}」的自定义预设")
    removed = customs.pop(key)
    data["custom_presets"] = {k: [float(x) for x in v] for k, v in customs.items()}
    legacy = data.get("custom_preset")
    if isinstance(legacy, dict):
        legacy = legacy.get("left") or legacy.get("right") or []
    try:
        same = [float(x) for x in (legacy or [])] == [float(x) for x in removed]
    except (TypeError, ValueError):
        same = False
    if same:
        data.pop("custom_preset", None)
    with open(path, "w", encoding="utf-8") as fh:
        yaml.dump(data, fh, allow_unicode=True, default_flow_style=False,
                  sort_keys=False)
    return path


# ---------------------------------------------------------------- 解析工具
def _hand_key(hand: str) -> str:
    if "双" in hand:
        return "dual"
    return "left" if "左" in hand else "right"


def _parse_joint_state_block(text: str) -> list[float]:
    """解析 `rostopic echo` 输出的 JointState 块，取出 position 数组。"""
    vals: list[float] = []
    grab = False
    for raw in str(text or "").splitlines():
        s = raw.strip()
        if s.startswith("position:"):
            rest = s.split(":", 1)[1].strip()
            grab = True
            if rest.startswith("["):
                grab = False
                for tok in rest.strip("[]").replace(",", " ").split():
                    try:
                        vals.append(float(tok))
                    except ValueError:
                        pass
            continue
        if grab:
            if s.startswith("- ") or s.startswith("-"):
                tok = s[1:].strip()
                try:
                    vals.append(float(tok))
                    continue
                except ValueError:
                    pass
            if s and not s.startswith("-"):
                grab = False
    return vals


def _parse_yaml(text: str) -> dict:
    """只认单行 `key: value` 的简易 YAML 解析（够读 bool/int）。"""
    out = {}
    for raw in str(text or "").splitlines():
        if ":" not in raw:
            continue
        k, _, v = raw.partition(":")
        k, v = k.strip(), v.strip().strip('"\'')
        if not k:
            continue
        low = v.lower()
        if low in ("true", "false"):
            out[k] = low == "true"
            continue
        try:
            out[k] = int(v)
        except ValueError:
            out[k] = v
    return out


def _parse_lock(resp: dict):
    if not isinstance(resp, dict):
        return None
    for key in ("active", "state", "locked", "is_locked"):
        if key in resp:
            val = resp[key]
            if isinstance(val, bool):
                return val
            if isinstance(val, (int, float)):
                return bool(val)
    # 真机 `/zj_humanoid/upperlimb/safety_lock` 返回的是 Trigger 风格：
    #     {'success': False, 'message': 'Currently not in safetty lock state.'}
    # 没有 active/locked 字段 —— 只按字段找会让页面永远显示「安全保护: 未知」。
    # 注意固件把 safety 拼成了 "safetty"，所以只认 "lock" 这个子串，别做精确单词匹配。
    msg = str(resp.get("message", "") or "").lower()
    if "lock" in msg:
        if "not in" in msg or "no " in msg:
            return False
        if "release" in msg or "failed" in msg:
            return None
        return True
    return None


def _slice_for_part(vals: list[float], part: str, model: str) -> list[float]:
    """从整串关节位置里切出目标部位（顺序与 joints_for 一致）。"""
    full = joints_for("全身", model)
    names = joints_for(part, model)
    if len(vals) != len(full) or not names:
        return vals
    try:
        start = full.index(names[0])
    except ValueError:
        return vals
    return vals[start:start + len(names)]
