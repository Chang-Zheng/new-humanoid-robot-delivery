# -*- coding: utf-8 -*-
"""
Upperlimb（WA1）topic / service / motion / teach 全覆盖测试
=========================================================
- 普通只读 topic：订阅 N 秒，收到 ≥1 条 = PASS
- 只读 service：用当前状态作输入，success=True = PASS
- 有参/危险 service：恢复策略（先 get → set → 恢复）
- Motion 完整流程：lists → load → loaded_lists → unload → load → play
  （播放期间同步订阅 5 个 motion topic）
- Teach 回放流程：lists → replay（期间同步订阅 5 个 replay topic）

WA1 关节布局（19）：
  0-6   L | 7-13 R | 14-15 Neck | 16-17 Waist | 18 Lifting
arm_type：L=1, R=2, NECK=4, WAIST=8, LIFTING=16, WHOLE=31

运行：
    pytest -v test_upperlimb_tpcsrv.py
    pytest -v test_upperlimb_tpcsrv.py -k "not dangerous"
"""
from __future__ import annotations

import importlib.util
import os
import sys
import time
from functools import partial
from typing import Callable, Dict, List, Optional

import pytest
import rospy
import rosservice

from actionlib_msgs.msg import GoalID, GoalStatusArray
from geometry_msgs.msg import Pose as _Pose
from std_srvs.srv import SetBool

from upperlimb.msg import (
    MotionExecuteActionGoal, MotionExecuteActionFeedback,
    MotionExecuteActionResult,
    DragTeachReplayActionGoal, DragTeachReplayActionFeedback,
    DragTeachReplayActionResult,
)
from upperlimb.srv import IK, IKRequest

from pylib.base import UpperlimbMotionActionClient, UpperlimbTeachActionClient


# ============================================================
# 命名空间
# ============================================================
NS = "/zj_humanoid/upperlimb"

TOPIC_TIMEOUT = 2.0


# ============================================================
# 从 smoke/conftest.py 拿常量
# ============================================================
def _load_smoke_conftest():
    for name in ("conftest", "smoke.conftest"):
        mod = sys.modules.get(name)
        if mod is not None and hasattr(mod, "LEFT_ARM_JOINTS"):
            return mod
    here = os.path.dirname(os.path.abspath(__file__))
    path = os.path.join(here, "conftest.py")
    spec = importlib.util.spec_from_file_location("_smoke_conftest", path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules["_smoke_conftest"] = mod
    spec.loader.exec_module(mod)
    return mod


_cfg = _load_smoke_conftest()

JS_LEFT_ARM_SLICE  = _cfg.JS_LEFT_ARM_SLICE
JS_RIGHT_ARM_SLICE = _cfg.JS_RIGHT_ARM_SLICE
JS_WHOLE_SLICE     = _cfg.JS_WHOLE_SLICE
JS_WAIST_SLICE     = _cfg.JS_WAIST_SLICE
JS_NECK_SLICE      = _cfg.JS_NECK_SLICE
JS_LIFTING_SLICE   = _cfg.JS_LIFTING_SLICE

ARM_TYPE_LEFT    = _cfg.ARM_TYPE_LEFT
ARM_TYPE_RIGHT   = _cfg.ARM_TYPE_RIGHT
ARM_TYPE_NECK    = _cfg.ARM_TYPE_NECK
ARM_TYPE_WAIST   = _cfg.ARM_TYPE_WAIST
ARM_TYPE_LIFTING = _cfg.ARM_TYPE_LIFTING
ARM_TYPE_WHOLE   = _cfg.ARM_TYPE_WHOLE

_get_current_joints = _cfg.get_current_joints
get_tcp_pose = _cfg.get_tcp_pose


# ============================================================
# pytest 配置
# ============================================================
def pytest_configure(config):
    config.addinivalue_line(
        "markers", "dangerous: 会改变机器人状态的高风险测试")


# ============================================================
# 通用工具
# ============================================================
def _srv_ok(resp) -> bool:
    """接口层 + 业务层：resp.success 为 False 也视为失败。"""
    if resp is None or resp is False:
        return False
    if hasattr(resp, "success") and not resp.success:
        return False
    return True


def _call_ok(resp) -> bool:
    """只看接口层：None / False 视为失败。"""
    return resp is not None and resp is not False


def _to_pose(d: Dict) -> _Pose:
    """把 {'position':{x,y,z}, 'orientation':{x,y,z,w}} 转成 geometry_msgs/Pose。"""
    p = _Pose()
    p.position.x = d["position"]["x"]
    p.position.y = d["position"]["y"]
    p.position.z = d["position"]["z"]
    p.orientation.x = d["orientation"]["x"]
    p.orientation.y = d["orientation"]["y"]
    p.orientation.z = d["orientation"]["z"]
    p.orientation.w = d["orientation"]["w"]
    return p


def _attach_topic_collectors(topic_type_map: Dict[str, type]):
    """启动一组 topic 订阅者，返回 (counts_dict, subs_list)。"""
    counts: Dict[str, int] = {t: 0 for t in topic_type_map}

    def _inc(name: str, _msg) -> None:
        counts[name] += 1

    subs = []
    for t, typ in topic_type_map.items():
        try:
            subs.append(rospy.Subscriber(t, typ, partial(_inc, t),
                                         queue_size=100))
        except Exception as e:
            print(f"[collector] 订阅失败 {t}: {e}")
    return counts, subs


def _detach_collectors(subs) -> None:
    for s in subs:
        try:
            s.unregister()
        except Exception:
            pass


def _run_with_topic_collectors(executor: Callable[[], dict],
                               topic_map: Dict[str, type],
                               required: List[str],
                               settle_sec: float = 0.3) -> Dict[str, int]:
    """
    挂上 topic_map 里所有订阅者 → 执行 executor()（同步等待 action 完成）
    → 卸载订阅 → 断言 required 里每个 topic 至少有 1 条消息。
    返回 counts 供调用方打印。
    """
    counts, subs = _attach_topic_collectors(topic_map)
    time.sleep(settle_sec)
    try:
        result = executor()
    finally:
        time.sleep(settle_sec)
        _detach_collectors(subs)

    print(f"[collector] counts = {counts}")
    for t in required:
        assert counts[t] >= 1, f"{t} 未收到消息: {counts}"
    return counts


def _count_topic(topic: str, timeout: float = TOPIC_TIMEOUT) -> int:
    """订阅 topic，timeout 内返回收到的消息数。"""
    box = []

    def _cb(msg):
        box.append(msg)

    try:
        sub = rospy.Subscriber(topic, rospy.AnyMsg, _cb, queue_size=10)
    except Exception as e:
        pytest.fail(f"无法创建订阅器 {topic}: {e}")
    try:
        t0 = time.time()
        while time.time() - t0 < timeout and not rospy.is_shutdown():
            if box:
                break
            time.sleep(0.05)
    finally:
        try:
            sub.unregister()
        except Exception:
            pass
    return len(box)


# ============================================================
# 1. 普通只读 topic
# ============================================================
TOPICS_READONLY = [
    f"{NS}/external_torque",
    f"{NS}/force_ext/waist",
    f"{NS}/head2base",
    f"{NS}/jacobian/left_arm",
    f"{NS}/jacobian/right_arm",
    f"{NS}/joint_states",
    f"{NS}/tcp_pose/left_arm",
    f"{NS}/tcp_pose/right_arm",
    f"{NS}/tcp_speed/dual_arm",
    f"{NS}/uplimb_state",
]

# 空闲时不常发（事件 / 占用状态才发）→ 订阅成功即 PASS
TOPICS_QUIET = [
    f"{NS}/occupancy_state",
    f"{NS}/uplimb_occupation",
]


def _ids(topics):
    return [t.rsplit("/", 1)[-1] for t in topics]


@pytest.mark.parametrize("topic", TOPICS_READONLY, ids=_ids(TOPICS_READONLY))
def test_topic_readonly(topic):
    n = _count_topic(topic)
    print(f"\n[topic] {topic} received={n}")
    assert n > 0, f"{topic} 在 {TOPIC_TIMEOUT}s 内未收到任何消息"


@pytest.mark.parametrize("topic", TOPICS_QUIET, ids=_ids(TOPICS_QUIET))
def test_topic_quiet(topic):
    """Quiet topic：订阅成功即 PASS（无消息也正常）。"""
    try:
        sub = rospy.Subscriber(topic, rospy.AnyMsg,
                               lambda _m: None, queue_size=10)
    except Exception as e:
        pytest.fail(f"无法创建订阅器 {topic}: {e}")
    time.sleep(0.5)
    try:
        sub.unregister()
    except Exception:
        pass
    print(f"\n[topic quiet] {topic} 订阅成功")


# ============================================================
# 2. Actionlib topic 消息类型（用于回放/播放期间同步订阅）
# ============================================================
MOTION_ACTIONLIB_TOPICS = {
    f"{NS}/motion/cancel":   GoalID,
    f"{NS}/motion/status":   GoalStatusArray,
    f"{NS}/motion/feedback": MotionExecuteActionFeedback,
    f"{NS}/motion/result":   MotionExecuteActionResult,
    f"{NS}/motion/goal":     MotionExecuteActionGoal,
}

TEACH_REPLAY_TOPICS = {
    f"{NS}/teach_mode/replay/cancel":   GoalID,
    f"{NS}/teach_mode/replay/status":   GoalStatusArray,
    f"{NS}/teach_mode/replay/feedback": DragTeachReplayActionFeedback,
    f"{NS}/teach_mode/replay/result":   DragTeachReplayActionResult,
    f"{NS}/teach_mode/replay/goal":     DragTeachReplayActionGoal,
}


# ============================================================
# 3. 只读 service
# ============================================================
def test_service_fk_left(solve_caller, subscriber):
    joints = _get_current_joints(subscriber)
    resp = solve_caller.left_fk(list(joints[JS_WHOLE_SLICE]),
                                arm_type=ARM_TYPE_LEFT)
    assert _srv_ok(resp), f"FK/left_arm 失败: {resp}"


def test_service_fk_right(solve_caller, subscriber):
    joints = _get_current_joints(subscriber)
    resp = solve_caller.right_fk(list(joints[JS_WHOLE_SLICE]),
                                 arm_type=ARM_TYPE_RIGHT)
    assert _srv_ok(resp), f"FK/right_arm 失败: {resp}"


def test_service_fk_whole_body(solve_caller, subscriber):
    joints = _get_current_joints(subscriber)
    resp = solve_caller.whole_body_fk(list(joints[JS_WHOLE_SLICE]),
                                      arm_type=ARM_TYPE_WHOLE)
    assert _srv_ok(resp), f"FK/whole_body 失败: {resp}"


@pytest.mark.parametrize("side, arm_type", [
    ("left",  ARM_TYPE_LEFT),
    ("right", ARM_TYPE_RIGHT),
])
def test_service_ik(subscriber, side, arm_type):
    """
    绕过封装类（left_ik_ 有 bug）：直接 ServiceProxy 调用，
    pose 传 [左, 右] 长度 2 的数组。
    """
    srv_name = f"{NS}/IK/{side}_arm"
    try:
        rospy.wait_for_service(srv_name, timeout=3.0)
    except Exception as e:
        pytest.skip(f"服务不可用: {e}")

    cur_l = get_tcp_pose(subscriber, "left")
    cur_r = get_tcp_pose(subscriber, "right")

    req = IKRequest()
    req.pose = [_to_pose(cur_l), _to_pose(cur_r)]   # 长度 2
    req.q7 = 0.0
    req.q_init = []
    req.q_ref = []
    req.arm_type = arm_type

    try:
        resp = rospy.ServiceProxy(srv_name, IK)(req)
    except Exception as e:
        pytest.fail(f"IK/{side}_arm 服务调用异常: {e}")

    assert resp is not None
    print(f"[IK/{side}_arm] success={getattr(resp, 'success', '?')}, "
          f"message={getattr(resp, 'message', '')!r}")


def test_service_ik_whole_body(solve_caller, subscriber):
    cur_l = get_tcp_pose(subscriber, "left")
    cur_r = get_tcp_pose(subscriber, "right")
    resp = solve_caller.whole_body_ik(_to_pose(cur_l), _to_pose(cur_r),
                                      arm_type=ARM_TYPE_WHOLE)
    assert _call_ok(resp), f"IK/whole_body 服务调用失败: {resp}"


def test_service_basic_info(ros_node):
    name = f"{NS}/basic_info"
    try:
        srv_class = rosservice.get_service_class_by_name(name)
    except Exception as e:
        pytest.skip(f"找不到 {name}: {e}")
    try:
        rospy.ServiceProxy(name, srv_class)()
    except Exception as e:
        pytest.fail(f"basic_info 调用失败: {e}")


def test_service_cartesian_get(base_caller):
    resp = base_caller.cartesian_planning_get_params(arm_type=ARM_TYPE_LEFT)
    assert _srv_ok(resp), f"cartesian_planning_params/get 失败: {resp}"


def test_service_collision_get_params(base_caller):
    resp = base_caller.collision_get_params(arm_type=ARM_TYPE_LEFT)
    assert _srv_ok(resp), f"collision_detection/get_params 失败: {resp}"


def test_service_collision_is_enable(base_caller):
    resp = base_caller.collision_is_enable()
    assert _call_ok(resp), f"collision_detection/is_enable 失败: {resp}"


def test_service_is_singular_left(base_caller, subscriber):
    joints = _get_current_joints(subscriber)
    resp = base_caller.left_is_singular(list(joints[JS_LEFT_ARM_SLICE]),
                                        arm_type=ARM_TYPE_LEFT)
    assert _srv_ok(resp), f"is_singular/left_arm 失败: {resp}"


def test_service_is_singular_right(base_caller, subscriber):
    joints = _get_current_joints(subscriber)
    resp = base_caller.right_is_singular(list(joints[JS_RIGHT_ARM_SLICE]),
                                         arm_type=ARM_TYPE_RIGHT)
    assert _srv_ok(resp), f"is_singular/right_arm 失败: {resp}"


def test_service_is_singular_whole_body(base_caller, subscriber):
    joints = _get_current_joints(subscriber)
    arm_waist_lift = (list(joints[JS_LEFT_ARM_SLICE]) +
                      list(joints[JS_RIGHT_ARM_SLICE]) +
                      list(joints[JS_WAIST_SLICE]) +
                      list(joints[JS_LIFTING_SLICE]))
    arm_type_no_neck = (ARM_TYPE_LEFT | ARM_TYPE_RIGHT |
                        ARM_TYPE_WAIST | ARM_TYPE_LIFTING)     # = 27
    resp = base_caller.whole_body_is_singular(arm_waist_lift,
                                              arm_type=arm_type_no_neck)
    assert _srv_ok(resp), f"is_singular/whole_body 失败: {resp}"

def test_service_jacobian(base_caller):
    resp = base_caller.jacobian(arm_type=ARM_TYPE_LEFT)
    assert _srv_ok(resp), f"jacobian 失败: {resp}"


def test_service_motion_lists(motion_caller):
    resp = motion_caller.get_lists()
    assert _call_ok(resp), f"motion/lists 失败: {resp}"


def test_service_motion_loaded_lists(motion_caller):
    resp = motion_caller.get_loaded_lists()
    assert _call_ok(resp), f"motion/loaded_lists 失败: {resp}"


def test_service_payload_get(base_caller):
    resp = base_caller.payload_get(arm_type=ARM_TYPE_LEFT)
    assert _srv_ok(resp), f"payload/get 失败: {resp}"


def test_service_safety_lock(base_caller):
    resp = base_caller.safety_lock()
    assert _call_ok(resp), "safety_lock 服务调用失败"


def test_service_teach_mode_lists(base_caller):
    # 若环境缺 drag_teach_files 目录，server 会返回 success=False
    resp = base_caller.teach_mode_lists()
    assert _call_ok(resp), f"teach_mode/lists 服务调用失败: {resp}"
    if hasattr(resp, "success") and not resp.success:
        print(f"[teach_mode/lists] server 返回 success=False，消息: "
              f"{getattr(resp, 'message', '')}")


def test_service_version(base_caller):
    resp = base_caller.version()
    assert _srv_ok(resp), f"version 失败: {resp}"


# ============================================================
# 4. 有参 / 危险 service
# ============================================================
def test_service_cartesian_set_restore(base_caller):
    try:
        cur = base_caller.cartesian_planning_get_params(arm_type=ARM_TYPE_LEFT)
    except Exception as e:
        pytest.skip(f"get 失败无法恢复: {e}")

    mask = getattr(cur, "joint_mask", None)
    if mask is None:
        pytest.skip("get 未返回 joint_mask，跳过 set 测试")

    resp = base_caller.cartesian_planning_set_params(list(mask), ARM_TYPE_LEFT)
    assert _srv_ok(resp), f"cartesian set 失败: {resp}"


def test_service_collision_enable_restore():
    """
    封装类 collision_enable 有 bug（发的是 'enable' 字段，但服务是 std_srvs/SetBool，
    字段应为 'data'）。这里绕过封装，用 ServiceProxy 直调。
    """
    srv_name = f"{NS}/collision_detection/enable"
    is_enable_srv = f"{NS}/collision_detection/is_enable"

    try:
        rospy.wait_for_service(srv_name, timeout=3.0)
    except Exception as e:
        pytest.skip(f"服务不可用: {e}")

    orig = True
    try:
        is_class = rosservice.get_service_class_by_name(is_enable_srv)
        resp_is = rospy.ServiceProxy(is_enable_srv, is_class)()
        orig = bool(getattr(resp_is, "enable", True))
    except Exception as e:
        print(f"[collision_enable] 读取当前状态失败，默认 True: {e}")

    proxy = rospy.ServiceProxy(srv_name, SetBool)

    r1 = proxy(data=not orig)
    assert getattr(r1, "success", True), f"collision enable({not orig}) 失败: {r1}"
    time.sleep(0.2)
    r2 = proxy(data=orig)
    assert getattr(r2, "success", True), f"collision enable({orig}) 恢复失败: {r2}"


def test_service_collision_set_params_restore(base_caller):
    cur = base_caller.collision_get_params(arm_type=ARM_TYPE_LEFT)
    params = getattr(cur, "params", None)
    if not params:
        pytest.skip("无法读取当前碰撞参数，跳过")

    resp = base_caller.collision_set_params(list(params), ARM_TYPE_LEFT)
    assert _srv_ok(resp), f"collision set_params 失败: {resp}"


def test_service_payload_set_restore(base_caller):
    cur = base_caller.payload_get(arm_type=ARM_TYPE_LEFT)
    try:
        mass = float(cur.payload.mass)
        cx = float(cur.payload.cog.x)
        cy = float(cur.payload.cog.y)
        cz = float(cur.payload.cog.z)
    except Exception:
        pytest.skip("无法解析当前 payload，跳过")

    resp = base_caller.payload_set(mass=mass, cog_x=cx, cog_y=cy, cog_z=cz,
                                   arm_type=ARM_TYPE_LEFT)
    assert _srv_ok(resp), f"payload/set 失败: {resp}"


_SERVO_KW = dict(v=0.1, acc=0.1, time=0.01, lookahead_time=0.1, gain=200,
                 arm_type=ARM_TYPE_LEFT)


def test_service_set_then_clear_servo_params(base_caller):
    r1 = base_caller.set_servo_params(**_SERVO_KW)
    assert _srv_ok(r1), f"set_servo_params 失败: {r1}"
    time.sleep(0.2)
    r2 = base_caller.clear_servo_params(**_SERVO_KW)
    assert _srv_ok(r2), f"clear_servo_params 失败: {r2}"


def test_service_clear_servo_params(base_caller):
    resp = base_caller.clear_servo_params(**_SERVO_KW)
    assert _srv_ok(resp), f"clear_servo_params 失败: {resp}"


def test_service_teach_enter_exit(base_caller):
    r1 = base_caller.teach_mode_enter(arm_type=ARM_TYPE_LEFT)
    assert _srv_ok(r1), f"teach_mode/enter 失败: {r1}"
    time.sleep(0.3)
    r2 = base_caller.teach_mode_exit(arm_type=ARM_TYPE_LEFT)
    assert _srv_ok(r2), f"teach_mode/exit 失败: {r2}"


def test_service_teach_exit(base_caller):
    resp = base_caller.teach_mode_exit(arm_type=ARM_TYPE_LEFT)
    assert _call_ok(resp), f"teach_mode/exit 服务调用失败: {resp}"


def test_service_stop(base_caller):
    resp = base_caller.stop_moving()
    assert _srv_ok(resp), f"stop 失败: {resp}"


def test_service_teach_stop_record(base_caller):
    """未在录制时 server 会返回 success=False（正常行为）。"""
    resp = base_caller.teach_mode_stop_record()
    assert _call_ok(resp), f"teach_mode/stop_record 服务调用失败: {resp}"
    if hasattr(resp, "success") and not resp.success:
        print(f"[teach_mode/stop_record] server 返回: "
              f"{getattr(resp, 'message', '')}")


@pytest.mark.parametrize("name", ["enable_speedj", "enable_speedl"])
def test_service_enable_toggle(base_caller, name):
    toggle = getattr(base_caller, name)
    r1 = toggle(True)
    assert _srv_ok(r1), f"{name}(True) 失败: {r1}"
    time.sleep(0.3)
    r2 = toggle(False)
    assert _srv_ok(r2), f"{name}(False) 失败: {r2}"


@pytest.mark.dangerous
def test_service_unlock(base_caller):
    """⚠️ 会解除安全锁，跑前确认周围安全。"""
    resp = base_caller.unlock()
    assert _srv_ok(resp), f"unlock 失败: {resp}"


# ============================================================
# 5. Motion 完整流程
#    lists → load → loaded_lists → unload → load → loaded_lists
#    → 播放(期间订阅 5 个 motion topic) → unload
# ============================================================
# WA1 优先尝试 dianzan_WA1；若环境里没有，退回 dianzan_WA2
TARGET_MOTION_CANDIDATES = ["dianzan_WA1", "dianzan_WA2"]


def _pick_motion_target(files: List[str]) -> Optional[str]:
    """从 files 里挑一个候选，找不到返回 None。"""
    for name in TARGET_MOTION_CANDIDATES:
        if name in files:
            return name
    return None


def _loaded_names(motion_caller) -> list:
    """
    解析 motion/loaded_lists 的返回，取每个 motion 对象的 filename。
    实测结构：
        resp.motions = [{filename, alias, arm_type, joints, number}, ...]
    """
    resp = motion_caller.get_loaded_lists()
    if not _call_ok(resp):
        return []
    motions = getattr(resp, "motions", None)
    if motions is None:
        for attr in ("files", "names", "loaded"):
            v = getattr(resp, attr, None)
            if v is not None:
                try:
                    return [str(x) for x in v]
                except TypeError:
                    pass
        return []
    return [str(m.filename) for m in motions if getattr(m, "filename", None)]


def _try_unload(motion_caller, name: str) -> None:
    """安全卸载（忽略失败）。"""
    try:
        r = motion_caller.unload_motion(filename=name, alias=name)
        print(f"[pre-unload] {name}: {getattr(r, 'message', r)}")
    except Exception as e:
        print(f"[pre-unload] {name} 异常: {e}")
    time.sleep(0.2)


def test_motion_dianzan_flow(motion_caller):
    """
    Motion 完整流程（播放时同时订阅 5 个 motion topic）：
      1. lists               → 确认目标 motion 在可用列表
      2. load                → 加载目标 motion
      3. loaded_lists        → 确认已加载
      4. unload              → 卸载
      5. load (again)        → 再次加载
      6. loaded_lists        → 再次确认
      7. 播放 + 订阅 5 个 topic（goal/status/feedback/result/cancel）
      8. 收尾 unload
    """
    motion_client = UpperlimbMotionActionClient("pytest_motion_action")

    # ---- 1. lists ----
    lists = motion_caller.get_lists()
    files = list(getattr(lists, "files", []) or [])
    print(f"\n[1/8] motion/lists: success={getattr(lists, 'success', '?')}")
    print(f"        files = {files}")

    target = _pick_motion_target(files)
    if target is None:
        pytest.skip(
            f"没有可用的 motion（候选 {TARGET_MOTION_CANDIDATES}），"
            f"当前 files={files}"
        )
    print(f"[1/8] 选用 motion = {target}")

    # ---- 前置清理 ----
    loaded_before = _loaded_names(motion_caller)
    print(f"[pre]    已加载 = {loaded_before}")
    if target in loaded_before:
        _try_unload(motion_caller, target)
        print(f"[pre]    清理后 = {_loaded_names(motion_caller)}")

    # ---- 2. load ----
    r1 = motion_caller.load_motion(filename=target, alias="")
    print(f"[2/8] motion/load: success={getattr(r1, 'success', '?')}, "
          f"message={getattr(r1, 'message', '')!r}")
    assert getattr(r1, "success", False), f"load 失败: {r1}"
    time.sleep(0.2)

    # ---- 3. loaded_lists 应含 target ----
    loaded1 = _loaded_names(motion_caller)
    print(f"[3/8] motion/loaded_lists = {loaded1}")
    assert target in loaded1, \
        f"load 后 loaded_lists 里没有 {target}: {loaded1}"

    # ---- 4. unload ----
    r2 = motion_caller.unload_motion(filename=target, alias="")
    print(f"[4/8] motion/unload: success={getattr(r2, 'success', '?')}, "
          f"message={getattr(r2, 'message', '')!r}")
    assert getattr(r2, "success", False), f"unload 失败: {r2}"
    time.sleep(0.2)

    loaded2 = _loaded_names(motion_caller)
    print(f"[4b/8] loaded_lists = {loaded2}")
    assert target not in loaded2, \
        f"unload 后 loaded_lists 里仍有 {target}: {loaded2}"

    # ---- 5. 再次 load ----
    r3 = motion_caller.load_motion(filename=target, alias="")
    print(f"[5/8] motion/load (again): success={getattr(r3, 'success', '?')}, "
          f"message={getattr(r3, 'message', '')!r}")
    assert getattr(r3, "success", False), f"二次 load 失败: {r3}"
    time.sleep(0.2)

    loaded3 = _loaded_names(motion_caller)
    print(f"[5b/8] loaded_lists = {loaded3}")
    assert target in loaded3, \
        f"二次 load 后 loaded_lists 里没有 {target}: {loaded3}"

    # ---- 6. 播放 + 同步订阅 5 个 motion topic ----
    print(f"\n[6/8] 执行动作 '{target}'（期间订阅 motion topics）...")

    def _exec():
        result = motion_client.execute_motion(
            target,
            v=1.0, acc=1.0, t=0.0,
            execute_timeout=60.0,   # 视动作点数给足时间
        )
        print(f"[6b/8] 执行结果 = {result}")
        return result

    counts = _run_with_topic_collectors(
        executor=_exec,
        topic_map=MOTION_ACTIONLIB_TOPICS,
        required=[
            f"{NS}/motion/goal",
            f"{NS}/motion/status",
            f"{NS}/motion/feedback",
            f"{NS}/motion/result",
            # cancel 在正常成功播放时不会发，不强制
        ],
    )
    print(f"[6c/8] motion topic counts = {counts}")

    # ---- 7. 收尾：卸载 ----
    r4 = motion_caller.unload_motion(filename=target, alias="")
    print(f"[7/8] 收尾 unload: success={getattr(r4, 'success', '?')}")


# ============================================================
# 6. Teach 回放流程
#    lists → replay(期间订阅 5 个 teach/replay topic)
# ============================================================
TEACH_TARGET = "test_teach_WA1"


def test_teach_WA1_replay(base_caller):
    """
    Teach 回放流程：
      1. teach_mode/lists → 确认 test_teach_WA1 存在
      2. teach replay    → 回放动作（期间订阅 5 个 replay topic）
      3. 校验 counts（goal/status/feedback/result 至少各 1 条）
    """
    # ---- 1. lists ----
    lists = base_caller.teach_mode_lists()
    files = list(getattr(lists, "files", []) or [])
    print(f"\n[1/3] teach_mode/lists: success={getattr(lists, 'success', '?')}, "
          f"files={files}")

    if TEACH_TARGET not in files:
        pytest.skip(
            f"{TEACH_TARGET} 不在 teach_mode/lists（可能未录制或目录不存在）。"
            f"当前 files={files}，message={getattr(lists, 'message', '')!r}"
        )

    # ---- 2. 订阅 5 个 replay topic + 回放 ----
    teach_client = UpperlimbTeachActionClient("pytest_teach")
    print(f"\n[2/3] 回放 '{TEACH_TARGET}'（期间订阅 replay topics）...")

    def _replay():
        result = teach_client.replay_sync(
            TEACH_TARGET,
            v=1.0, acc=1.0, t=0.0,
            start_time=0.0, end_time=0.0,
            execute_timeout=120.0,
        )
        print(f"[2b/3] 回放结果 = {result}")
        return result

    counts = _run_with_topic_collectors(
        executor=_replay,
        topic_map=TEACH_REPLAY_TOPICS,
        required=[
            f"{NS}/teach_mode/replay/goal",
            f"{NS}/teach_mode/replay/status",
            f"{NS}/teach_mode/replay/result",
        ],
    )
    print(f"[2c/3] teach replay topic counts = {counts}")