"""11 回放工具 —— 示教 / 采样 / MoveJ_By_Path 回放 / ServoJ 工具。

数据通路（沿用原版语义）：
    示教   /zj_humanoid/upperlimb/teach_mode/{enter|exit}  {"arm_type": 15}
    采样   /zj_humanoid/upperlimb/joint_states（sensor_msgs/JointState, queue_length=1）
    回放   /zj_humanoid/upperlimb/movej_by_path/{whole_body|...}
           path 元素字段是 `joint`（不是 joints），且 body 里**没有** v/acc ——
           速度只由 timestamp 时间轴决定。
    ServoJ /zj_humanoid/upperlimb/servoj/whole_body  "upperlimb/Joints" 200 Hz 直发，
           set_servo_params / clear_servo_params 包住整段。

两条通道（与旧版一致）
----------------------
**ROSBridge**：默认通道，逐帧 JSON 过 WebSocket。省事，但 ServoJ 实测只到
30~80 Hz 且抖动大（控制器把间隔抖动当速度波动 → 「一顿一顿」）。

**SSH(小脑)**：把帧序列 + 一个 rospy 脚本传到小脑（Pico），由本机 Publisher 直发，
节拍不受网络影响。示教/采样/回放/ServoJ 四件事都有对应实现：
  · 示教/回放：`rosservice call`（`services.joint_control.ssh_ros`）；
  · 采样：上传录制脚本 nohup 起，停止时 kill + SFTP 拉回 jsonl 解析；
  · ServoJ：上传帧数据 + 脚本，流式回显，凭哨兵文件 PAUSE_FLAG / STOP_FLAG
    控制暂停与结束（**结束一定 clear_servo_params**，否则控制器停在伺服模式，
    后续 movej 会被判 Protected）。

⚠️ 订阅必须 open_stream + close_stream；Topic.unsubscribe() 会连别的页面的回调一起摘掉。
"""

from __future__ import annotations

import base64
import json
import os
import shlex
import tempfile
import threading
import time

from PyQt6.QtCore import QObject, pyqtSignal

from core import robot_models as RM
from services import joint_control as JC

JOINT_TOPIC = "/zj_humanoid/upperlimb/joint_states"
TEACH_ENTER = "/zj_humanoid/upperlimb/teach_mode/enter"
TEACH_EXIT = "/zj_humanoid/upperlimb/teach_mode/exit"
MOVEJ_PATH_PREFIX = "/zj_humanoid/upperlimb/movej_by_path/"
MOVEJ_PREFIX = "/zj_humanoid/upperlimb/movej/"
SERVOJ_PREFIX = "/zj_humanoid/upperlimb/servoj/"
SERVOJ_SET = "/zj_humanoid/upperlimb/set_servo_params"
SERVOJ_CLEAR = "/zj_humanoid/upperlimb/clear_servo_params"
#: 参考口径的服务名（主名不存在时按候选链兜底，两套参数完全一致）
SERVOJ_SET_ALT = "/zj_humanoid/upperlimb/servoj/set_params"
SERVOJ_CLEAR_ALT = "/zj_humanoid/upperlimb/servoj/clear_params"
STOP_CANDIDATES = ("/zj_humanoid/upperlimb/stop_robot", "/zj_humanoid/upperlimb/stop")

MAX_FRAMES = 20000
SAMPLE_HZ = 50.0          # 采样入库上限（高了只是白占内存）
SERVOJ_PLAY_HZ = 200.0

#: 小脑上的工作目录（录制 / ServoJ 回放各一个，便于一眼认出是哪个工具留下的）
RECORD_DIR = "/tmp/naviai_record"
SERVOJ_DIR = "/tmp/naviai_servoj"


# ──────────────────────────────────────────────────────────────
# 小脑端脚本（上传后执行，占位符 @@KEY@@ 用 repr() 注入）
# ──────────────────────────────────────────────────────────────
RECORDER_SCRIPT = r'''# -*- coding: utf-8 -*-
# 小脑端录制脚本（NAVIAI 运维工具上传后执行，勿手工改）
#   订阅 joint_states，按 INTERVAL 节流写 jsonl；SIGTERM 后正常收尾退出。
import json
import signal
import sys
import time

import rospy
from sensor_msgs.msg import JointState

OUT_PATH = @@OUT@@
INTERVAL = @@INTERVAL@@
NAMES = @@NAMES@@

_latest = {}
_running = True


def _cb(msg):
    global _latest
    try:
        _latest = {str(n): float(p) for n, p in zip(list(msg.name), list(msg.position))}
    except Exception:
        pass


def _stop(*_args):
    global _running
    _running = False


signal.signal(signal.SIGTERM, _stop)
signal.signal(signal.SIGINT, _stop)
rospy.init_node("naviai_remote_recorder", anonymous=True, disable_signals=True)
rospy.Subscriber("/zj_humanoid/upperlimb/joint_states", JointState, _cb, queue_size=1)
_t0 = time.time()
_next = _t0
with open(OUT_PATH, "w", encoding="utf-8") as _f:
    while _running and not rospy.is_shutdown():
        _now = time.time()
        if _latest and _now + 1e-6 >= _next:
            _vals = [_latest.get(_n) for _n in NAMES]
            if all(_v is not None for _v in _vals):
                _f.write(json.dumps({"t": round(_now - _t0, 4),
                                     "joints": [float(_v) for _v in _vals]}) + "\n")
                _f.flush()
            _next += INTERVAL
        time.sleep(0.02)
sys.exit(0)
'''

SERVOJ_SCRIPT = r'''# -*- coding: utf-8 -*-
# 小脑端 ServoJ 回放脚本（NAVIAI 运维工具上传后执行，勿手工改）
#   MoveJ 回起点 -> set_servo_params -> 按录制时间戳发布 upperlimb/Joints
#   结束一定 clear_servo_params，否则控制器停在伺服模式，后续 movej 会被拒（Protected）
#   暂停/结束通过哨兵文件控制（PAUSE_FLAG / STOP_FLAG），也可直接 SIGTERM
import json
import os
import signal
import sys
import time

import rospy
from upperlimb.msg import Joints
from upperlimb.srv import MoveJ, MoveJRequest, Servo, ServoRequest

DATA_PATH = @@DATA@@
PID_PATH = @@PID@@
STOP_FLAG = @@STOP@@
PAUSE_FLAG = @@PAUSE@@

_running = True


def log(text):
    print(text, flush=True)


def _on_term(*_args):
    global _running
    _running = False


def main():
    # ⚠️ 必须声明 global：下面暂停分支里有 `_running = False`，
    # 不声明的话 Python 会把 _running 当 main 的局部变量，
    # 第一个 `if not _running` 就抛 UnboundLocalError，
    # 表现是「MoveJ 回起点 + set_params 都成功，然后立刻异常，一帧不发」。
    global _running
    payload = json.load(open(DATA_PATH, encoding="utf-8"))
    frames = payload.get("frames") or []
    times = payload.get("times") or []
    loops = max(1, int(payload.get("loop") or 1))
    hz = float(payload.get("hz") or 50.0)
    arm_type = int(payload.get("arm_type") or 15)
    topic_name = payload.get("servoj_topic") or ""
    movej_service = payload.get("movej_service") or ""
    movej_v = float(payload.get("movej_v") or 0.2)
    set_service = payload.get("set_service") or ""
    clear_service = payload.get("clear_service") or ""
    alt_set = payload.get("alt_set") or ""
    alt_clear = payload.get("alt_clear") or ""
    prm = payload.get("params") or {}

    if len(frames) < 2:
        log("[ERR] frames 不足 2 帧")
        return 1
    # 长度必须先于任何运动校验：ServoJ 帧是裸数组，长度不符时控制器只会回
    # `joint data length does not match mask, expected=22, actual=20`，
    # 而那一步已经可能把机器人拽向错误位姿。
    expected_len = int(payload.get("expected_len") or 0)
    if expected_len and len(frames[0]) != expected_len:
        log("[ERR] 帧关节数 %d 与部位 %d 期望 %d 不一致，已中止（未下发任何运动）"
            % (len(frames[0]), arm_type, expected_len))
        return 1
    if not topic_name:
        log("[ERR] servoj_topic 为空")
        return 1
    if len(times) != len(frames):
        times = [i / max(1.0, hz) for i in range(len(frames))]
    base_t = float(times[0])

    def call_servo(name, values):
        rospy.wait_for_service(name, timeout=5.0)
        proxy = rospy.ServiceProxy(name, Servo)
        req = ServoRequest()
        req.v = float(values.get("v", 0.0))
        req.acc = float(values.get("acc", 0.0))
        req.time = float(values.get("time", 0.0))
        req.lookahead_time = float(values.get("lookahead_time", 0.0))
        req.gain = int(values.get("gain", 0))
        req.arm_type = arm_type
        return proxy(req)

    def apply_params(primary, alt, values, what):
        for index, name in enumerate((primary, alt)):
            if not name:
                continue
            try:
                resp = call_servo(name, values)
                if index > 0:
                    log("[WARN] 参考口径 %s 不可用，已回退 %s（参数一致）" % (primary, name))
                log("[OK] %s [%s] -> %s" % (what, name, resp))
                return name
            except Exception as exc:
                log("[WARN] %s 调用失败: %s" % (name, exc))
        log("[ERR] %s 所有候选服务均失败" % what)
        return None

    rospy.init_node("naviai_servoj_playback", anonymous=True, disable_signals=True)
    pub = None
    params_set = False
    try:
        if movej_service:
            log("[INFO] Step1: MoveJ 回起点 %s（%d 关节, t=3.0s）"
                % (movej_service, len(frames[0])))
            try:
                rospy.wait_for_service(movej_service, timeout=10.0)
            except Exception as exc:
                log("[WARN] 服务 %s 不可用（%s），跳过回起点，直接开始伺服跟随"
                    % (movej_service, exc))
                movej_service = ""
            if movej_service:
                movej = rospy.ServiceProxy(movej_service, MoveJ)
                req = MoveJRequest()
                req.joints = [float(v) for v in frames[0]]
                req.v = movej_v
                req.acc = 1.0
                req.t = 3.0
                req.is_async = False
                req.arm_type = arm_type
                try:
                    log("[OK] 已回到录制起点: %s" % (movej(req),))
                except Exception as exc:
                    log("[ERR] MoveJ 回起点失败: %s" % exc)
                    return 1
        else:
            log("[WARN] 没有单点 movej，跳过回起点（直接开始伺服跟随）")

        used = apply_params(set_service, alt_set, {
            "v": prm.get("v", 0.1),
            "acc": prm.get("acc", 0.5),
            "time": 1.0 / max(1.0, hz),
            "lookahead_time": prm.get("lookahead_time", 0.2),
            "gain": prm.get("gain", 100),
        }, "set_servo_params")
        if not used:
            return 1
        params_set = True

        pub = rospy.Publisher(topic_name, Joints, queue_size=1)
        wait_until = time.time() + 3.0
        while pub.get_num_connections() == 0 and time.time() < wait_until and _running:
            time.sleep(0.05)
        conns = pub.get_num_connections()
        if conns == 0:
            log("[WARN] 话题 %s 3 秒内无订阅者（控制器未启动或部位号不对），仍继续发布"
                % topic_name)
        else:
            log("[INFO] ServoJ 订阅者 %d 个，开始发布: %s, %d 帧, %.1f Hz, %d 轮"
                % (conns, topic_name, len(frames), hz, loops))

        total = 0
        publish_errors = 0
        for loop_idx in range(1, loops + 1):
            if not _running:
                break
            log("[INFO] 第 %d/%d 轮" % (loop_idx, loops))
            start_ts = time.monotonic()
            idx = 0
            n = len(frames)
            lag_max = 0.0
            lag_n = 0
            while idx < n:
                if not _running:
                    break
                if STOP_FLAG and os.path.exists(STOP_FLAG):
                    log("[STOP] 收到结束信号，停止发布")
                    _running = False
                    break
                if PAUSE_FLAG and os.path.exists(PAUSE_FLAG):
                    log("[INFO] 已暂停（等待继续…）")
                    pause_beg = time.monotonic()
                    while os.path.exists(PAUSE_FLAG):
                        if not _running or (STOP_FLAG and os.path.exists(STOP_FLAG)):
                            _running = False
                            break
                        time.sleep(0.05)
                    if not _running:
                        break
                    # 暂停期间的时间从总账里扣掉，否则「继续」后会疯狂补帧
                    start_ts += time.monotonic() - pause_beg
                    log("[INFO] 已继续（时间基准已顺延，不补发暂停期间的帧）")
                # ★ 绝对时刻调度：第 i 帧的目标时刻 = 起点 + times[i]。
                # 旧写法「睡到下一帧的差值」会把每次 publish 的耗时和 sleep 的超时
                # 误差逐帧累加，越到后面越慢，末段尤其明显。
                deadline = start_ts + (float(times[idx]) - base_t)
                wait = deadline - time.monotonic()
                if wait > 0.0015:
                    time.sleep(wait - 0.001)
                    while time.monotonic() < deadline:
                        if not _running:
                            break
                elif wait < -0.002:
                    # 不跳帧：跳过一帧就是位置突变（一顿），宁可整体略慢也要连续
                    lag_n += 1
                    if -wait > lag_max:
                        lag_max = -wait
                msg = Joints()
                msg.joint = [float(v) for v in frames[idx]]
                # 1.5.0 起控制数据结构新增 header；旧版没有，取不到就跳过
                try:
                    msg.header.stamp = rospy.Time.now()
                except AttributeError:
                    pass
                try:
                    pub.publish(msg)
                    total += 1
                except Exception as exc:
                    publish_errors += 1
                    if publish_errors <= 3:
                        log("[ERR] 发布失败: %s" % exc)
                    if publish_errors >= 20:
                        log("[ERR] 连续发布失败，已中止")
                        return 1
                idx += 1
            if lag_n:
                log("[WARN] 本节拍落后 %d 帧（最大 %.0f ms），已按实际时间顺延，未跳帧"
                    % (lag_n, lag_max * 1000.0))
            log("[OK] 第 %d 轮完成（累计发布 %d 帧）" % (loop_idx, total))
        if _running:
            log("[OK] ServoJ回放完成")
        else:
            log("[INFO] ServoJ 回放已结束（剩余样本未发布）")
        return 0
    finally:
        if pub is not None:
            try:
                pub.unadvertise()
            except Exception:
                pass
        if params_set:
            try:
                ok = apply_params(clear_service, alt_clear, {
                    "v": 0.0, "acc": 0.0, "time": 0.0,
                    "lookahead_time": 0.0, "gain": 0,
                }, "clear_servo_params")
                if not ok:
                    log("[WARN] clear_servo_params 未成功，若后续 movej 报 Protected，请重启中间件")
            except Exception as exc:
                log("[WARN] clear_servo_params 异常: %s" % exc)


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, _on_term)
    signal.signal(signal.SIGINT, _on_term)
    try:
        open(PID_PATH, "w").write(str(os.getpid()))
    except Exception:
        pass
    try:
        _rc = main()
    except Exception as exc:
        log("[ERR] 回放异常: %s" % exc)
        _rc = 1
    log("[DONE] RC=%d" % _rc)
    sys.exit(_rc)
'''


# ──────────────────────────────────────────────────────────────
# 通道判定 / 返回值判定
# ──────────────────────────────────────────────────────────────
def has_ros(ctx) -> bool:
    ros = getattr(ctx, "ros", None)
    try:
        return bool(ros is not None and ros.check_connection())
    except Exception:  # noqa: BLE001
        return False


def has_ssh(ctx) -> bool:
    """SSH(小脑) 可用 = 会话活着 **且** SFTP 就绪（上传/下载都要用）。"""
    c = getattr(ctx, "ssh", None)
    return bool(c is not None and getattr(c, "ssh", None) and getattr(c, "sftp", None))


def ros_env_exports(ctx) -> str:
    """给远端 Python 脚本补上 ROS 环境变量（见 `joint_control.ros_env_exports`）。

    保留这层薄封装，是为了让 `_design/live_servoj.py` 之类的脚本仍可从这里导入。
    """
    return JC.ros_env_exports(ctx)


def text_success(text: str) -> bool:
    """`rosservice call` 的文本输出里有没有 `success: True`。

    服务端明确回 success:false 时要判失败 —— 同一份请求换个通道再发一遍不会
    变成功，只会掩盖真实原因（参数非法、点数不足）。
    """
    low = (text or "").lower()
    if "success: false" in low or "success:false" in low:
        return False
    return ("success: true" in low) or ("success:true" in low)


def resp_success(resp) -> bool:
    """ROSBridge 的响应判定。没有 success 字段的服务（空响应）按成功处理。"""
    if not isinstance(resp, dict):
        return True
    if "success" not in resp:
        return True
    val = resp.get("success")
    if isinstance(val, bool):
        return val
    return str(val).strip().lower() in ("true", "1")


def align_whole_body(names, frames, model: str):
    """把录到的帧按官方全身关节顺序重排，返回 (帧, 期望关节数)。

    回放时控制器的 mask 顺序是固定的（左臂 → 右臂 → 脖子 → 腰），而 joint_states
    的 name 顺序由驱动决定。名字全对上就按名字重排；缺任何一个就原样返回 0，
    让上层别拿它当「长度校验基准」（宁可少校验，也不要按错顺序发）。
    """
    target = JC.joints_for("全身", model)
    if not target or not names or not frames:
        return frames, 0
    idx = {str(n): i for i, n in enumerate(names)}
    if any(n not in idx for n in target):
        return frames, 0
    order = [idx[n] for n in target]
    return [[f[i] for i in order] for f in frames], len(target)


def arm_type_of(model: str, whole: bool = True) -> int:
    """WA1（含 U2 系）全身是 31，其余 15（原版 _huiyang_control_arm_type 同款）。

    U2 与 WA1 关节结构一致，所以必须跟 WA1 一样取 31 —— 原来按字符串前缀
    判 `startswith("WA1")`，选 U2 会退成 15，标零/回放会驱动错关节。
    """
    if whole:
        return 31 if RM.joint_family(model) == "WA1" else 15
    return 15


def path_service(model: str) -> str:
    return MOVEJ_PATH_PREFIX + "whole_body"


def movej_service(model: str) -> str:
    return MOVEJ_PREFIX + "whole_body"


def servoj_topic(model: str) -> str:
    return SERVOJ_PREFIX + "whole_body"


def _stamp_of(msg: dict) -> float | None:
    head = msg.get("header") if isinstance(msg, dict) else None
    if not isinstance(head, dict):
        return None
    st = head.get("stamp")
    if isinstance(st, dict):
        sec = st.get("sec", st.get("secs", 0)) or 0
        nsec = st.get("nanosec", st.get("nsecs", 0)) or 0
        try:
            return float(sec) + float(nsec) / 1e9
        except (TypeError, ValueError):
            return None
    return None


def _joint_map(msg: dict) -> dict:
    names = msg.get("name") or []
    pos = msg.get("position") or []
    out = {}
    for n, p in zip(names, pos):
        try:
            out[str(n)] = float(p)
        except (TypeError, ValueError):
            continue
    return out


class ReplayService(QObject):
    log = pyqtSignal(str, str)                 # level, text
    teach_changed = pyqtSignal(bool)
    sample_changed = pyqtSignal(bool)
    play_changed = pyqtSignal(bool, str)       # running, kind
    stats = pyqtSignal(int, float, int)        # 帧数, 时长, kind(0 movej / 1 servoj)
    npz_saved = pyqtSignal(str)
    progress = pyqtSignal(int, int)            # 当前轮, 总轮数

    def __init__(self, ctx, parent=None):
        super().__init__(parent)
        self.ctx = ctx
        self.model = "WA2"

        self.frames: list[list[float]] = []
        self.times: list[float] = []
        self.joint_names: list[str] = []

        self._stream = None
        self._sampling = False
        self._last_t = 0.0
        self._kind = 0
        self._stop = threading.Event()
        self._pause = threading.Event()
        self._playing = False
        # SSH 远端录制/回放的状态（录制三件套 + ServoJ 哨兵文件路径）
        self._remote: dict = {}
        self._servoj_remote: dict = {}

    # ---------------- 基础 ----------------
    def _ros(self):
        ros = getattr(self.ctx, "ros", None)
        if ros is None or not has_ros(self.ctx):
            return None
        return ros

    def _ssh(self):
        c = getattr(self.ctx, "ssh", None)
        return c if (c is not None and getattr(c, "ssh", None)) else None

    def _thread(self, fn):
        threading.Thread(target=fn, daemon=True).start()

    def channel(self, prefer: str = "") -> str:
        """当前该走哪条通道：`ssh` / `ros` / ``""``（都不通）。

        `prefer="ssh"` 时优先 SSH（界面「模式」选了 SSH）；否则 ROS 优先。
        """
        ssh_ok = has_ssh(self.ctx)
        ros_ok = self._ros() is not None
        if prefer == "ssh" and ssh_ok:
            return "ssh"
        if ros_ok:
            return "ros"
        if ssh_ok:
            return "ssh"
        return ""

    # ---------------- 服务调用（ROS 优先，传输层异常回退 SSH）----------------
    def _call(self, service: str, req: dict, timeout: float, label: str = "",
              prefer: str = "") -> bool:
        """下发一条服务，返回是否真的成功（成功/失败都已在日志里说清）。"""
        tag = f"({label})" if label else ""
        ros = None if prefer == "ssh" else self._ros()
        if ros is not None:
            try:
                resp = ros.call_service(service, req or {}, timeout=timeout)
            except Exception as e:  # noqa: BLE001
                self.log.emit("WARN", f"[WARN] ROS{tag} 调用异常，改走 SSH：{e}")
            else:
                if resp_success(resp):
                    return True
                detail = ""
                if isinstance(resp, dict):
                    detail = str(resp.get("message") or "").strip() or \
                        json.dumps(resp, ensure_ascii=False)[:300]
                self.log.emit("ERR",
                              f"[ERR] {service}{tag} 服务端返回 success=false：{detail[:200]}")
                return False
        if not has_ssh(self.ctx):
            self.log.emit("ERR", f"[ERR] {service}{tag} 不可用：ROSBridge 与 SSH(小脑) 都不可用")
            return False
        try:
            _ok, text = JC.call_service(self.ctx, "ssh", service, req or {},
                                        timeout=max(10.0, float(timeout)))
        except Exception as e:  # noqa: BLE001
            self.log.emit("ERR", f"[ERR] SSH{tag} 调用失败：{e}")
            return False
        if not text_success(text):
            self.log.emit("ERR", f"[ERR] SSH{tag} 未返回 success：{(text or '')[:200]}")
            return False
        return True

    # ---------------- 示教 ----------------
    def teach(self, enter: bool):
        def work():
            ch = self.channel()
            if not ch:
                self.log.emit("ERR", "[ERR] 需要 ROSBridge 或 SSH(小脑)")
                return
            name = TEACH_ENTER if enter else TEACH_EXIT
            req = {"arm_type": arm_type_of(self.model)}
            self.log.emit("INFO", f"[REQ] {name} arm_type={req['arm_type']}"
                                  f"（{'SSH' if ch == 'ssh' else 'ROSBridge'}）")
            if self._call(name, req, 15.0, label="示教", prefer="ssh" if ch == "ssh" else ""):
                self.teach_changed.emit(bool(enter))
                self.log.emit("OK", f"[OK] 已{'进入' if enter else '退出'}示教模式")

        self._thread(work)

    # ---------------- 采样 ----------------
    def start_sample(self, kind: int = 0, export_hz: float = 200.0, channel: str = "ros"):
        if self._sampling:
            return
        want_ssh = str(channel).lower().startswith("ssh")
        ch = self.channel("ssh" if want_ssh else "")
        if not ch:
            self.log.emit("ERR", "[ERR] 需要 ROSBridge 或 SSH(小脑)")
            return
        if want_ssh and ch != "ssh":
            self.log.emit("WARN", "[WARN] SSH(小脑) 未就绪（缺 SFTP？），改用 ROSBridge 录制")

        self._kind = int(kind)
        self._sampling = True
        self._last_t = 0.0
        self.frames.clear()
        self.times.clear()
        self.joint_names = []
        self._stop.clear()
        self.sample_changed.emit(True)

        interval = (0.0 if self._kind == 0
                    else 1.0 / max(50.0, min(500.0, export_hz)))
        if ch == "ssh":
            self._start_remote_record(1.0 / SAMPLE_HZ if self._kind == 0 else interval)
            return

        origin = {"t0": None, "seq": 0}

        def on_msg(msg: dict):
            if not self._sampling:
                return
            try:
                stamp = _stamp_of(msg) or time.time()
                if origin["t0"] is None:
                    origin["t0"] = stamp
                    self.joint_names = [str(n) for n in (msg.get("name") or [])]
                rel = stamp - origin["t0"]
                if rel < 0:
                    return
                if self._kind == 0:
                    if rel - self._last_t < (1.0 / SAMPLE_HZ) * 0.9:
                        return
                else:
                    if rel - self._last_t < interval * 0.9:
                        return
                mapping = _joint_map(msg)
                values = [mapping.get(n) for n in self.joint_names]
                if not values or any(v is None for v in values):
                    return
                self._last_t = rel
                self.frames.append(values)
                self.times.append(rel)
                if len(self.frames) > MAX_FRAMES:
                    self.stop_sample()
                    self.log.emit("WARN", f"[WARN] 帧数达到上限 {MAX_FRAMES}，已自动停止采样")
                elif len(self.frames) % 10 == 0:
                    self.stats.emit(len(self.frames), rel, self._kind)
            except Exception:  # noqa: BLE001
                return

        def work():
            ros = self._ros()
            if ros is None:
                self._sampling = False
                self.sample_changed.emit(False)
                self.log.emit("ERR", "[ERR] ROSBridge 已断开，无法订阅采样")
                return
            try:
                self._stream = ros.open_stream(
                    JOINT_TOPIC, on_msg, topic_type="sensor_msgs/JointState",
                    queue_length=1, throttle_ms=0)
                self.log.emit("OK", f"[OK] 开始采样 {JOINT_TOPIC}"
                                    f"（ROSBridge · "
                                    f"{'MoveJ' if self._kind == 0 else f'ServoJ {export_hz:g} Hz'}）")
            except Exception as e:  # noqa: BLE001
                self._sampling = False
                self.sample_changed.emit(False)
                self.log.emit("ERR", f"[ERR] 采样订阅失败：{e}")
                return
            while self._sampling:
                time.sleep(0.1)
            self._close_stream()
            if self.times:
                self.log.emit("OK", f"[OK] 采样结束 · {len(self.frames)} 帧 · "
                                    f"{self.times[-1]:.2f} s")
            else:
                self.log.emit("WARN", "[WARN] 采样结束 · 0 帧（确认已经订阅到 joint_states）")

        self._thread(work)

    # ---- SSH 远端录制 ----
    def _start_remote_record(self, interval: float):
        def work():
            names = JC.joints_for("全身", self.model)
            stamp = time.strftime("%Y%m%d_%H%M%S") + f"_{int(time.time() * 1000) % 1000:03d}"
            info = {
                "script": f"{RECORD_DIR}/recorder_{stamp}.py",
                "data": f"{RECORD_DIR}/frames_{stamp}.jsonl",
                "pid": f"{RECORD_DIR}/frames_{stamp}.pid",
                "log": f"{RECORD_DIR}/frames_{stamp}.log",
            }
            body = (RECORDER_SCRIPT
                    .replace("@@OUT@@", repr(info["data"]))
                    .replace("@@INTERVAL@@", repr(float(max(0.002, interval))))
                    .replace("@@NAMES@@", repr(list(names))))
            b64 = base64.b64encode(body.encode("utf-8")).decode("ascii")
            cmd = (
                f"mkdir -p {RECORD_DIR}; "
                f"echo {b64} | base64 -d > {info['script']}; chmod +x {info['script']}; "
                f"rm -f {info['data']} {info['pid']} {info['log']}; "
                f"nohup python3 -u {info['script']} > {info['log']} 2>&1 & "
                f"echo $! > {info['pid']}; sleep 0.4; cat {info['pid']}"
            )
            try:
                out, err = JC.ssh_ros(self.ctx, cmd, timeout=40)
            except Exception as e:  # noqa: BLE001
                self._sampling = False
                self.sample_changed.emit(False)
                self.log.emit("ERR", f"[ERR] 远端录制启动失败：{e}")
                return
            pid = ""
            for line in (out or "").strip().splitlines()[::-1]:
                if line.strip().isdigit():
                    pid = line.strip()
                    break
            if not pid:
                self._sampling = False
                self.sample_changed.emit(False)
                detail = ((out or "") + " " + (err or "")).strip()[:200]
                self.log.emit("ERR", f"[ERR] 远端录制没起来：{detail or '无输出'}")
                return
            info["on"] = True
            self._remote = info
            self.log.emit("OK", f"[OK] 开始采样 · SSH 远端录制 pid={pid}")
            self.log.emit("INFO", f"[INFO] 小脑上落盘 {info['data']}（停止后自动拉回）")

        self._thread(work)

    def _finish_remote_record(self):
        info, self._remote = self._remote, {}
        if not info:
            return
        client = self._ssh()
        try:
            JC.ssh_ros(self.ctx,
                       f"if [ -f {info['pid']} ]; then kill $(cat {info['pid']}) "
                       f">/dev/null 2>&1 || true; fi; sleep 0.8; "
                       f"wc -l {info['data']} 2>/dev/null || true", timeout=30)
        except Exception as e:  # noqa: BLE001
            self.log.emit("WARN", f"[WARN] 停止远端录制出错：{e}")
        frames: list[list[float]] = []
        times: list[float] = []
        names: list[str] = []
        local = ""
        try:
            fd, local = tempfile.mkstemp(prefix="naviai_rec_", suffix=".jsonl")
            os.close(fd)
            if client is None or not getattr(client, "sftp", None):
                raise RuntimeError("SFTP 不可用，无法拉回录制数据")
            client.download(info["data"], local)
            with open(local, "r", encoding="utf-8", errors="ignore") as f:
                for line in f:
                    raw = line.strip()
                    if not raw:
                        continue
                    try:
                        item = json.loads(raw)
                    except Exception:  # noqa: BLE001
                        continue
                    jt = item.get("joints") if isinstance(item, dict) else None
                    if isinstance(jt, list) and jt:
                        frames.append([float(v) for v in jt])
                        times.append(float(item.get("t", 0.0)))
        except Exception as e:  # noqa: BLE001
            self.log.emit("ERR", f"[ERR] 拉回录制数据失败：{e}")
        finally:
            if local:
                try:
                    os.remove(local)
                except OSError:
                    pass
            try:
                JC.ssh_ros(self.ctx,
                           f"rm -f {info['data']} {info['pid']} {info['log']} "
                           f"{info['script']}", timeout=20)
            except Exception:  # noqa: BLE001
                pass

        if frames:
            names = JC.joints_for("全身", self.model)
            self.joint_names = list(names)
            self.frames = frames
            self.times = [t - times[0] for t in times] if times else []
            self.stats.emit(len(self.frames), self.times[-1] if self.times else 0.0, self._kind)
            self.log.emit("OK", f"[OK] 采样结束 · {len(self.frames)} 帧 · "
                                f"{(self.times[-1] if self.times else 0.0):.2f} s"
                                f"（SSH 远端录制）")
        else:
            self.log.emit("WARN", "[WARN] 采样结束 · 0 帧（远端脚本没收到 joint_states？"
                                  "看小脑 /tmp/naviai_record 下的日志）")

    def _close_stream(self):
        ros = getattr(self.ctx, "ros", None)
        handle, self._stream = self._stream, None
        if handle is not None and ros is not None:
            try:
                ros.close_stream(handle)
            except Exception:  # noqa: BLE001
                pass

    def stop_sample(self):
        if not self._sampling:
            return
        self._sampling = False
        self.sample_changed.emit(False)
        if self._remote:
            # 远端录制要先 kill 再 SFTP 拉回，别卡住 GUI 线程
            self._thread(self._finish_remote_record)
            return
        self.stats.emit(len(self.frames), self.times[-1] if self.times else 0.0, self._kind)

    def clear(self):
        self.frames.clear()
        self.times.clear()
        self.joint_names = []
        self.stats.emit(0, 0.0, self._kind)
        self.log.emit("OK", "[OK] 已清除采样数据")

    # ---------------- 回放：MoveJ_By_Path ----------------
    def play_movej(self, v: float = 0.2, time_scale: float = 1.0, loops: int = 1):
        if self._playing:
            return
        if len(self.frames) < 2:
            self.log.emit("WARN", "[WARN] 至少需要 2 帧才能回放")
            return
        if not self.channel():
            self.log.emit("ERR", "[ERR] 需要 ROSBridge 或 SSH(小脑)")
            return
        self._playing = True
        self._stop.clear()
        self._pause.clear()
        self.play_changed.emit(True, "movej")
        at = arm_type_of(self.model)
        frames, expect = align_whole_body(self.joint_names, self.frames, self.model)
        frames = [list(f) for f in frames]
        if expect and len(frames[0]) != expect:
            self._playing = False
            self.play_changed.emit(False, "movej")
            self.log.emit("ERR", f"[ERR] 帧关节数 {len(frames[0])} ≠ 机型期望 {expect}，已中止")
            return
        raw = [max(0.0, t - self.times[0]) for t in self.times]
        scale = max(0.01, float(time_scale))
        times = [round(t / scale, 4) for t in raw]
        # 严格递增（同一时间戳的两帧会让控制器直接拒收）
        for i in range(1, len(times)):
            if times[i] <= times[i - 1]:
                times[i] = round(times[i - 1] + 0.004, 4)

        def work():
            ok = False
            try:
                loops_n = max(1, int(loops))
                for idx in range(loops_n):
                    if self._stop.is_set():
                        break
                    self.progress.emit(idx + 1, loops_n)
                    self.log.emit("INFO", f"[INFO] 第 {idx + 1}/{loops_n} 轮 · "
                                          f"回起点 movej v={v:.2f}")
                    if not self._call(movej_service(self.model),
                                      {"joints": frames[0], "v": float(v), "acc": 1.0,
                                       "t": 5.0, "is_async": False, "arm_type": at},
                                      timeout=40.0, label="回起点"):
                        raise RuntimeError("回起点 movej 失败（见上一条）")
                    self._wait_pause()
                    if self._stop.is_set():
                        break
                    req = {"path": [{"joint": f} for f in frames],
                           "time": times[-1],
                           "timestamp": times,
                           "is_async": False,
                           "arm_type": at}
                    self.log.emit("INFO", f"[CMD] movej_by_path · "
                                          f"{len(frames)} 点 / {times[-1]:.2f} s")
                    if not self._call(path_service(self.model), req,
                                      timeout=max(60.0, times[-1] * 2 + 40),
                                      label="回放"):
                        raise RuntimeError("movej_by_path 失败（见上一条）")
                    self.log.emit("OK", f"[OK] 第 {idx + 1} 轮回放完成")
                ok = True
            except Exception as e:  # noqa: BLE001
                self.log.emit("ERR", f"[ERR] 回放失败：{e}")
            finally:
                self._playing = False
                self.play_changed.emit(False, "movej")
                if ok and not self._stop.is_set():
                    self.log.emit("OK", "[OK] 回放结束")

        self._thread(work)

    # ---------------- 回放：ServoJ ----------------
    def play_servoj(self, loops: int = 1, hz: float = SERVOJ_PLAY_HZ,
                    channel: str = "ros"):
        if self._playing:
            return
        if len(self.frames) < 2:
            self.log.emit("WARN", "[WARN] 至少需要 2 帧才能回放")
            return
        want_ssh = str(channel).lower().startswith("ssh")
        ch = self.channel("ssh" if want_ssh else "")
        if not ch:
            self.log.emit("ERR", "[ERR] 需要 ROSBridge 或 SSH(小脑)")
            return
        if want_ssh and ch != "ssh":
            self.log.emit("WARN", "[WARN] SSH(小脑) 未就绪，改用 ROSBridge 发布")

        at = arm_type_of(self.model)
        frames, expect = align_whole_body(self.joint_names, self.frames, self.model)
        if expect and len(frames[0]) != expect:
            self.log.emit("ERR", f"[ERR] 帧关节数 {len(frames[0])} ≠ 机型期望 {expect}，"
                                 "已中止（未下发任何运动）")
            return
        frames = [list(f) for f in frames]
        raw = [max(0.0, t - self.times[0]) for t in self.times]
        hz = max(50.0, min(500.0, float(hz)))
        dt = 1.0 / hz
        # 按导出频率重采样到恒定 dt（控制器等点会顿，周期必须等于实际下发周期）
        times: list[float] = []
        t = 0.0
        span = raw[-1]
        while t <= span + 1e-9:
            times.append(round(t, 6))
            t += dt
        values = []
        j = 0
        for tt in times:
            while j + 1 < len(raw) and raw[j + 1] < tt:
                j += 1
            values.append(frames[j])

        self._playing = True
        self._stop.clear()
        self._pause.clear()
        self.play_changed.emit(True, "servoj")
        if ch == "ssh":
            self._thread(lambda: self._play_servoj_remote(values, times, loops, hz, at, expect))
        else:
            self._thread(lambda: self._play_servoj_ros(values, dt, loops, hz, at))

    def _servoj_params(self, hz: float) -> dict:
        return {"v": 0.1, "acc": 0.5, "time": 1.0 / max(1.0, hz),
                "lookahead_time": 0.2, "gain": 100}

    def _use_servoj_params(self, params: dict, at: int) -> bool:
        """set_servo_params：主名失败自动换参考口名的服务（两套参数一致）。"""
        for name in (SERVOJ_SET, SERVOJ_SET_ALT):
            req = dict(params)
            req["arm_type"] = at
            if self._call(name, req, 15.0, label="set_params"):
                if name != SERVOJ_SET:
                    self.log.emit("WARN", f"[WARN] 参考口径可用，已回退 {name}（参数一致）")
                return True
        return False

    def _clear_servoj_params(self, at: int) -> None:
        for name in (SERVOJ_CLEAR, SERVOJ_CLEAR_ALT):
            if self._call(name, {"v": 0.0, "acc": 0.0, "time": 0.0,
                                 "lookahead_time": 0.0, "gain": 0, "arm_type": at},
                          10.0, label="clear_params"):
                return
        self.log.emit("WARN", "[WARN] clear_servo_params 未成功，"
                              "若后续 movej 报 Protected 请重启中间件")

    def _read_whole_body(self):
        """读一次全身当前关节角（失败返回 None，不抛）。"""
        try:
            vals = JC.read_positions(self.ctx, "ros", "全身", self.model)
            return [float(v) for v in vals] or None
        except Exception:  # noqa: BLE001
            return None

    def _check_servoj_moved(self, values) -> None:
        """ROS 通道 ServoJ 的「静默失效」检测。

        现场实测（WA2_LS / 中间件 v1.3.5）：大脑 rosbridge 侧 `upperlimb/Joints`
        带 header，小脑只有 `float64[] joint`，两侧序列化结构不同 →
        控制器把整段帧全部丢弃。表现是 401 帧「发布完成」、日志全绿、
        机器人一动不动，服务也不会返回任何错误（roslibpy 的 publish 是单向的）。

        只能在结束后拿反馈比对：轨迹本身有明显位移，而实测几乎没动，就明确报警。
        """
        if not values:
            return
        try:
            first = [float(v) for v in values[0]]
            step = max(1, len(values) // 20)
            want = 0.0
            for frame in values[::step]:
                want = max(want, max(abs(float(a) - b) for a, b in zip(frame, first)))
        except Exception:  # noqa: BLE001
            return
        if want < 0.005:
            return                      # 轨迹本身几乎是静止的，不判断
        after = self._read_whole_body()
        if not after or len(after) != len(first):
            return
        moved = max(abs(a - b) for a, b in zip(after, first))
        if moved < want * 0.2:
            self.log.emit(
                "WARN",
                f"[WARN] ServoJ 在 ROSBridge 通道下几乎没有产生位移"
                f"（轨迹 {want:.3f} rad，实测 {moved:.3f} rad）。"
                "本现场的 rosbridge 侧 upperlimb/Joints 定义与中间件不一致，"
                "帧被控制器丢弃 —— 请把「模式」切到 SSH(小脑) 再回放。")
        else:
            self.log.emit("OK", f"[OK] ServoJ 位移校验通过（轨迹 {want:.3f} / "
                                f"实测 {moved:.3f} rad）")

    def _play_servoj_ros(self, values, dt, loops, hz, at):
        pub = None
        ros = self._ros()
        try:
            if ros is None:
                raise RuntimeError("ROSBridge 已断开")
            self.log.emit("INFO", "[INFO] Step1 回起点 movej（首帧）")
            if not self._call(movej_service(self.model),
                              {"joints": values[0], "v": 0.2, "acc": 1.0, "t": 3.0,
                               "is_async": False, "arm_type": at},
                              timeout=30.0, label="回起点"):
                raise RuntimeError("回起点 movej 失败")
            if not self._use_servoj_params(self._servoj_params(hz), at):
                raise RuntimeError("set_servo_params 全部候选服务都失败")
            pub = ros.open_publisher(servoj_topic(self.model), "upperlimb/Joints")
            self.log.emit("OK", f"[OK] 开始 ServoJ 直发 {hz:g} Hz · {len(values)} 点"
                                "（ROSBridge）")
            for idx_loop in range(max(1, int(loops))):
                if self._stop.is_set():
                    break
                self.progress.emit(idx_loop + 1, max(1, int(loops)))
                t_start = time.time()
                for i, joints in enumerate(values):
                    if self._stop.is_set():
                        break
                    self._wait_pause()
                    if self._stop.is_set():
                        break
                    deadline = t_start + i * dt
                    delay = deadline - time.time()
                    if delay > 0:
                        time.sleep(delay)
                    pub.publish({"joint": joints})
                    if i % 50 == 0:
                        self.progress.emit(idx_loop + 1, max(1, int(loops)))
                self.log.emit("OK", f"[OK] 第 {idx_loop + 1} 轮发布完成")
        except Exception as e:  # noqa: BLE001
            self.log.emit("ERR", f"[ERR] ServoJ 回放失败：{e}")
        finally:
            if pub is not None:
                try:
                    pub.unadvertise()
                except Exception:  # noqa: BLE001
                    pass
            self._clear_servoj_params(at)
            self._check_servoj_moved(values)
            self._playing = False
            self.play_changed.emit(False, "servoj")
            self.log.emit("OK", "[OK] 已退出伺服模式")

    def _play_servoj_remote(self, values, times, loops, hz, at, expect: int):
        """SSH 远端 ServoJ：帧序列 + rospy 脚本上传小脑，由小脑本机直发。"""
        client = self._ssh()
        local_data = local_script = ""
        stamp = time.strftime("%Y%m%d_%H%M%S") + f"_{int(time.time() * 1000) % 1000:03d}"
        info = {
            "data": f"{SERVOJ_DIR}/playback_{stamp}.json",
            "script": f"{SERVOJ_DIR}/playback_{stamp}.py",
            "stop": f"{SERVOJ_DIR}/playback_{stamp}.stop",
            "pause": f"{SERVOJ_DIR}/playback_{stamp}.pause",
            "pid": f"{SERVOJ_DIR}/playback_{stamp}.pid",
        }
        try:
            if client is None or not getattr(client, "sftp", None):
                raise RuntimeError("SSH(小脑) 未连接或 SFTP 不可用")
            payload = {
                "arm_type": int(at),
                "expected_len": int(expect or len(values[0])),
                "hz": float(hz),
                "loop": max(1, int(loops)),
                "servoj_topic": servoj_topic(self.model),
                "movej_service": movej_service(self.model),
                "movej_v": 0.2,
                "set_service": SERVOJ_SET,
                "clear_service": SERVOJ_CLEAR,
                "alt_set": SERVOJ_SET_ALT,
                "alt_clear": SERVOJ_CLEAR_ALT,
                "params": self._servoj_params(hz),
                "times": list(times),
                "frames": [list(map(float, v)) for v in values],
            }
            script = SERVOJ_SCRIPT
            for key, val in (("@@DATA@@", info["data"]), ("@@PID@@", info["pid"]),
                             ("@@STOP@@", info["stop"]), ("@@PAUSE@@", info["pause"])):
                script = script.replace(key, repr(val))

            fd, local_data = tempfile.mkstemp(prefix="servoj_pb_", suffix=".json")
            os.close(fd)
            with open(local_data, "w", encoding="utf-8") as f:
                json.dump(payload, f, ensure_ascii=False)
            fd, local_script = tempfile.mkstemp(prefix="servoj_pb_", suffix=".py")
            os.close(fd)
            with open(local_script, "w", encoding="utf-8") as f:
                f.write(script)

            client.run(f"mkdir -p {SERVOJ_DIR}")
            client.upload(local_data, info["data"])
            client.upload(local_script, info["script"])
            client.run(f"rm -f {info['stop']} {info['pause']} {info['pid']}")

            self._servoj_remote = dict(info)
            n_joint = len(values[0])
            self.log.emit("INFO", f"[INFO] 开始 SSH 远端回放：{len(values)} 帧 × "
                                  f"{max(1, int(loops))} 轮 · {hz:g} Hz · arm_type={at}")
            self.log.emit("INFO", f"[INFO] 数据 {len(values)}×{n_joint} 已上传小脑，"
                                  "由本机 rospy 直发（不经 ROSBridge，节拍不受网络抖动影响）")
            cmd = (
                ros_env_exports(self.ctx)
                + "source ~/.bashrc >/dev/null 2>&1 || true; "
                "source /opt/ros/noetic/setup.bash >/dev/null 2>&1 || true; "
                "for d in \"$HOME/catkin_ws/devel\" \"$HOME/catkin_ws/install\" \"$HOME/ros_ws/devel\"; do "
                "if [ -f \"$d/setup.bash\" ]; then source \"$d/setup.bash\" >/dev/null 2>&1 || true; fi; "
                "done; "
                f"python3 -u {shlex.quote(info['script'])}"
            )
            out, err = client.run_interactive_stream(
                cmd,
                on_output=lambda line: self.log.emit(
                    "INFO" if not line.startswith("[ERR]") else "ERR", f"[远端] {line}"),
                timeout=1800,
                stop_event=None,   # 结束靠 STOP_FLAG，别直接掐通道（否则跳过 clear_params）
            )
            text = f"{out or ''}\n{err or ''}"
            if "[DONE] RC=0" not in text:
                tail = [x for x in text.strip().splitlines() if x.strip()][-6:]
                raise RuntimeError("远端脚本未正常结束：" +
                                   (" / ".join(tail) if tail else "无输出"))
            self.log.emit("OK", "[OK] SSH 远端回放完成（伺服模式已退出）")
        except Exception as e:  # noqa: BLE001
            self.log.emit("ERR", f"[ERR] ServoJ 远端回放失败：{e}")
        finally:
            for path in (local_data, local_script):
                if path:
                    try:
                        os.remove(path)
                    except OSError:
                        pass
            try:
                if client is not None and getattr(client, "ssh", None):
                    client.run(f"rm -f {info['data']} {info['script']} {info['stop']} "
                               f"{info['pause']} {info['pid']}")
            except Exception:  # noqa: BLE001
                pass
            self._servoj_remote = {}
            self._playing = False
            self.play_changed.emit(False, "servoj")

    def _wait_pause(self):
        while self._pause.is_set() and not self._stop.is_set():
            time.sleep(0.05)

    def toggle_pause(self):
        if not self._playing:
            return
        if self._servoj_remote:
            # 远端回放：暂停靠哨兵文件，脚本自己在帧边界上看它
            flag = self._servoj_remote.get("pause")
            pausing = not self._pause.is_set()
            if pausing:
                self._pause.set()
            else:
                self._pause.clear()
            self.log.emit("WARN" if pausing else "OK",
                          f"[{'WARN' if pausing else 'OK'}] "
                          f"{'已暂停（当前帧后停在段边界）' if pausing else '继续回放'}")
            self._thread(lambda: self._touch_flag(flag, pausing))
            return
        if self._pause.is_set():
            self._pause.clear()
            self.log.emit("OK", "[OK] 继续回放")
        else:
            self._pause.set()
            self.log.emit("WARN", "[WARN] 已暂停（当前动作跑完后停在段边界）")

    def _touch_flag(self, path: str, on: bool):
        if not path:
            return
        try:
            JC.ssh_ros(self.ctx, f"touch {shlex.quote(path)}" if on
                       else f"rm -f {shlex.quote(path)}", timeout=15)
        except Exception:  # noqa: BLE001
            pass

    def stop(self):
        self._stop.set()
        self._pause.clear()
        remote = dict(self._servoj_remote)
        if remote:
            # 先立哨兵：脚本读到它就在帧边界退出，并走 finally 里的 clear_servo_params
            flag = remote.get("stop")
            path = remote.get("pause")
            self.log.emit("WARN", "[WARN] 结束回放 · 已通知小脑停止")
            self._thread(lambda: (self._touch_flag(flag, True),
                                  self._touch_flag(path, False)))
        if self._playing:
            if not remote:
                self.log.emit("WARN", "[WARN] 结束回放 · 请求停止上肢")
                self._request_stop()

    def _request_stop(self):
        def work():
            for name in STOP_CANDIDATES:
                if self._call(name, {}, 8.0, label="停止"):
                    self.log.emit("OK", f"[OK] 已下发停止：{name}")
                    return
            self.log.emit("WARN", "[WARN] 两个停止服务都不可用")

        self._thread(work)

    # ---------------- NPZ ----------------
    def export_npz(self, path: str, fixed_hz: float = 0.0) -> bool:
        try:
            import numpy as np
        except Exception as e:  # noqa: BLE001
            self.log.emit("ERR", f"[ERR] 缺少 numpy：{e}")
            return False
        if not self.frames:
            self.log.emit("WARN", "[WARN] 没有可导出的帧")
            return False
        try:
            joints = np.asarray(self.frames, dtype=np.float64)
            times = np.asarray(self.times, dtype=np.float64)
            if fixed_hz > 0 and len(times) > 1:
                dt = 1.0 / fixed_hz
                grid = np.arange(0.0, times[-1] + 1e-9, dt)
                out = np.empty((grid.size, joints.shape[1]), dtype=np.float64)
                j = 0
                for i, t in enumerate(grid):
                    while j + 1 < times.size and times[j + 1] < t:
                        j += 1
                    out[i] = joints[j]
                joints, times = out, grid
            np.savez_compressed(path, joints=joints, timestamps=times,
                                joint_names=np.asarray(self.joint_names, dtype=object),
                                model=np.asarray(self.model),
                                hz=np.asarray(fixed_hz or 0.0))
            self.npz_saved.emit(path)
            self.log.emit("OK", f"[OK] 已导出 NPZ · {joints.shape[0]} 帧 × "
                                f"{joints.shape[1]} 关节 → {os.path.basename(path)}")
            return True
        except Exception as e:  # noqa: BLE001
            self.log.emit("ERR", f"[ERR] 导出 NPZ 失败：{e}")
            return False

    # ---------------- 状态 ----------------
    def is_playing(self) -> bool:
        return self._playing

    def is_sampling(self) -> bool:
        return self._sampling
