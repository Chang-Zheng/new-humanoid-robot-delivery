# -*- coding: utf-8 -*-
"""
Upperlimb 全接口 pytest 测试

运行：
    pytest -v test_upperlimb.py
"""
import os
import sys
import time
import random
import math
import importlib.util
from typing import List

import pytest


# ============================================================
# 从 smoke/conftest.py 显式加载常量 & 工具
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

# ---- 常量 ----
LEFT_ARM_JOINTS   = _cfg.LEFT_ARM_JOINTS
RIGHT_ARM_JOINTS  = _cfg.RIGHT_ARM_JOINTS
NECK_JOINTS       = _cfg.NECK_JOINTS
WAIST_JOINTS      = _cfg.WAIST_JOINTS
DUAL_ARM_JOINTS   = _cfg.DUAL_ARM_JOINTS
WHOLE_BODY_JOINTS = _cfg.WHOLE_BODY_JOINTS

ARM_TYPE_LEFT  = _cfg.ARM_TYPE_LEFT
ARM_TYPE_RIGHT = _cfg.ARM_TYPE_RIGHT
ARM_TYPE_DUAL  = _cfg.ARM_TYPE_DUAL
ARM_TYPE_NECK  = _cfg.ARM_TYPE_NECK
ARM_TYPE_WAIST = _cfg.ARM_TYPE_WAIST
ARM_TYPE_WHOLE = _cfg.ARM_TYPE_WHOLE
ARM_TYPE_WHOLE_SPEEDL = _cfg.ARM_TYPE_WHOLE_SPEEDL

RANDOM_V         = _cfg.RANDOM_V
RANDOM_ACC       = _cfg.RANDOM_ACC
RANDOM_T         = _cfg.RANDOM_T
MOVE_SETTLE_SEC  = _cfg.MOVE_SETTLE_SEC
JOINT_CHANGE_EPS = _cfg.JOINT_CHANGE_EPS

# ---- 切片：直接复用 conftest 里的定义，不重复造 ----
JS_LEFT_ARM_SLICE  = _cfg.JS_LEFT_ARM_SLICE
JS_RIGHT_ARM_SLICE = _cfg.JS_RIGHT_ARM_SLICE
JS_NECK_SLICE      = _cfg.JS_NECK_SLICE
JS_WAIST_SLICE     = _cfg.JS_WAIST_SLICE
JS_DUAL_ARM_SLICE  = _cfg.JS_DUAL_ARM_SLICE
JS_WHOLE_SLICE     = _cfg.JS_WHOLE_SLICE

# ---- 工具函数别名 ----
_get_current_joints = _cfg.get_current_joints
_extract_positions  = _cfg._extract_positions
wait_joint_change   = _cfg.wait_joint_change
get_tcp_pose        = _cfg.get_tcp_pose
jitter_pose         = _cfg.jitter_pose
make_pose           = _cfg.make_pose

# 各组关节数
LEFT_N  = len(LEFT_ARM_JOINTS)   # 8
RIGHT_N = len(RIGHT_ARM_JOINTS)  # 8
NECK_N  = len(NECK_JOINTS)       # 2
WAIST_N = len(WAIST_JOINTS)      # 4
DUAL_N  = LEFT_N + RIGHT_N       # 16
WHOLE_N = LEFT_N + RIGHT_N + NECK_N + WAIST_N  # 22


# ============================================================
# 幅度参数（都在 home 附近小抖动）
# ============================================================
JOINT_PATH_AMP  = 0.07    # movej / movejbypath 关节抖动幅度（rad，约 ±3°）
POSE_POS_OFFSET = 0.03    # movejbypose 位置偏移（m，1cm）
POSE_ROT_OFFSET = 0.03    # movejbypose 姿态偏移（rad）

# movel
MOVEL_POS_OFFSET        = 0.007
MOVEL_ROT_OFFSET        = 0.02
MOVEL_PATH_POS_OFFSET   = 0.02
MOVEL_PATH_ROT_OFFSET   = 0.02
MOVEL_RIGHT_POS_OFFSET  = 0.004
MOVEL_RIGHT_ROT_OFFSET  = 0.006
MOVEL_RIGHT_PATH_POS_OFFSET = 0.006
MOVEL_RIGHT_PATH_ROT_OFFSET = 0.02


# ============================================================
# 通用工具
# ============================================================
def _pulse(fn, duration=0.8, hz=20.0):
    end = time.time() + duration
    period = 1.0 / hz
    while time.time() < end:
        fn()
        time.sleep(period)


def _enable_speedj_persistent(base_caller, duration=0.8, hz=20.0):
    _pulse(lambda: base_caller.enable_speedj(True), duration=duration, hz=hz)


def _enable_speedl_persistent(base_caller, duration=0.8, hz=20.0):
    _pulse(lambda: base_caller.enable_speedl(True), duration=duration, hz=hz)


def _set_servo_params_persistent(base_caller, arm_type,
                                 duration=0.6, hz=20.0,
                                 v=0.5, acc=0.1, time_=0.05,
                                 lookahead_time=0.1, gain=200):
    _pulse(lambda: base_caller.set_servo_params(
        v=v, acc=acc, time=time_,
        lookahead_time=lookahead_time, gain=gain,
        arm_type=arm_type),
        duration=duration, hz=hz)


def _joints_near_home(subscriber, joint_slice, amp=JOINT_PATH_AMP):
    """从当前关节角附近小幅抖动，返回一组关节角"""
    baseline = _get_current_joints(subscriber)
    base = list(baseline[joint_slice])
    return [b + random.uniform(-amp, amp) for b in base]


def _build_joint_path_near_home(subscriber, joint_slice, n_points=5,
                                amp=JOINT_PATH_AMP):
    baseline = _get_current_joints(subscriber)
    base = list(baseline[joint_slice])
    return [[b + random.uniform(-amp, amp) for b in base]
            for _ in range(n_points)]


def _quat_of(pose):
    return [pose["orientation"][k] for k in ("x", "y", "z", "w")]


def _pos_of(pose, dz=0.0):
    p = pose["position"]
    return [p["x"], p["y"], p["z"] + dz]


def _assert_publish_enough(sent, last_exc, total, tag):
    """发布帧数 >= total*0.8 则 PASS；否则 FAIL（保留最后的异常信息）"""
    print(f"[{tag}] 发布 {sent}/{total} 帧"
          + (f"，最后异常: {last_exc!r}" if last_exc else ""))
    assert sent >= total * 0.8, \
        f"{tag} 发布帧数不足: {sent}/{total}，最后异常: {last_exc!r}"


# ============================================================
# 0. 初始状态
# ============================================================
def test_initial_state(subscriber):
    joints = _get_current_joints(subscriber, timeout=5.0)
    print(f"\n[joint_states] 共 {len(joints)} 个关节: "
          f"{[round(v, 3) for v in joints]}")

    left_pose = get_tcp_pose(subscriber, "left")
    right_pose = get_tcp_pose(subscriber, "right")
    print(f"[tcp_pose/left ] = {left_pose}")
    print(f"[tcp_pose/right] = {right_pose}")

    assert len(joints) > 0, "joint_states 为空"
    assert left_pose is not None
    assert right_pose is not None


# ============================================================
# 1. Preset 服务
# ============================================================
def test_go_down_dual(preset_caller):
    assert preset_caller.down_dual() is not False

def test_go_down_left(preset_caller):
    assert preset_caller.down_left() is not False

def test_go_down_right(preset_caller):
    assert preset_caller.down_right() is not False

def test_go_home_dual(preset_caller):
    assert preset_caller.home_dual() is not False

def test_go_home_left(preset_caller):
    assert preset_caller.home_left() is not False

def test_go_home_right(preset_caller):
    assert preset_caller.home_right() is not False

def test_go_home_neck(preset_caller):
    assert preset_caller.home_neck() is not False

def test_go_home_waist(preset_caller):
    assert preset_caller.home_waist() is not False

def test_go_home_whole_body(preset_caller):
    assert preset_caller.home_whole_body(arm_type=ARM_TYPE_WHOLE) is not False


# ============================================================
# 2. MoveJ（趋近 home）
# ============================================================
def _run_movej(caller, method, joints, arm_type):
    fn = getattr(caller, method)
    resp = fn(joints=joints, v=RANDOM_V, acc=RANDOM_ACC, t=RANDOM_T,
              is_async=False, arm_type=arm_type)
    assert resp is not False, f"{method} 服务调用失败"


def test_movej_left(movej_caller, subscriber):
    _run_movej(movej_caller, "movej_left",
               _joints_near_home(subscriber, JS_LEFT_ARM_SLICE),
               ARM_TYPE_LEFT)

def test_movej_right(movej_caller, subscriber):
    _run_movej(movej_caller, "movej_right",
               _joints_near_home(subscriber, JS_RIGHT_ARM_SLICE),
               ARM_TYPE_RIGHT)

def test_movej_dual(movej_caller, subscriber):
    _run_movej(movej_caller, "movej_dual",
               _joints_near_home(subscriber, JS_DUAL_ARM_SLICE),
               ARM_TYPE_DUAL)

def test_movej_neck(movej_caller, subscriber):
    _run_movej(movej_caller, "movej_neck",
               _joints_near_home(subscriber, JS_NECK_SLICE),
               ARM_TYPE_NECK)

def test_movej_waist(movej_caller, subscriber):
    _run_movej(movej_caller, "movej_waist",
               _joints_near_home(subscriber, JS_WAIST_SLICE),
               ARM_TYPE_WAIST)

def test_movej_whole_body(movej_caller, subscriber):
    _run_movej(movej_caller, "movej_whole_body",
               _joints_near_home(subscriber, JS_WHOLE_SLICE),
               ARM_TYPE_WHOLE)


# ============================================================
# 3. MoveJByPath（路径点趋近 home）
# ============================================================
def _run_movej_by_path(caller, method, path_joints, arm_type, total_time=8.0):
    fn = getattr(caller, method)
    resp = fn(path=path_joints, time=total_time, timestamp=None,
              is_async=False, arm_type=arm_type)
    assert resp is not False, f"{method} 调用失败"


_MOVEJBY_PATH_CASES = [
    # tag, method, js_slice, arm_type, total_time
    ("left",       "movejbypath_left",       JS_LEFT_ARM_SLICE,  ARM_TYPE_LEFT,  8.0),
    ("right",      "movejbypath_right",      JS_RIGHT_ARM_SLICE, ARM_TYPE_RIGHT, 8.0),
    ("dual",       "movejbypath_dual",       JS_DUAL_ARM_SLICE,  ARM_TYPE_DUAL,  8.0),
    ("neck",       "movejbypath_neck",       JS_NECK_SLICE,      ARM_TYPE_NECK,  8.0),
    ("waist",      "movejbypath_waist",      JS_WAIST_SLICE,     ARM_TYPE_WAIST, 8.0),
    ("wholebody",  "movejbypath_wholebody",  JS_WHOLE_SLICE,     ARM_TYPE_WHOLE, 8.0),
]


@pytest.mark.parametrize("tag, method, js_slice, arm_type, total_time",
                         _MOVEJBY_PATH_CASES,
                         ids=[t for t, *_ in _MOVEJBY_PATH_CASES])
def test_movejbypath(movej_caller, subscriber, tag, method,
                     js_slice, arm_type, total_time):
    path = _build_joint_path_near_home(subscriber, js_slice)
    _run_movej_by_path(movej_caller, method, path, arm_type,
                       total_time=total_time)


# ============================================================
# 4. MoveJByPose
# ============================================================
def _run_movej_by_pose(caller, method, pose_list, arm_type):
    fn = getattr(caller, method)
    resp = fn(pose=pose_list, q7=[0.0, 0.0], v=RANDOM_V, acc=RANDOM_ACC,
              is_async=False, arm_type=arm_type)
    assert resp is not False, f"{method} 服务调用失败"
    ok = getattr(resp, "success", True)
    if not ok:
        print(f"[{method}] success=False, "
              f"message={getattr(resp, 'message', '')!r}")
    return ok


def _build_pose_list_for(arm_type, cur_l, cur_r,
                         pos_off=POSE_POS_OFFSET,
                         rot_off=POSE_ROT_OFFSET):
    """
    MoveJByPose.srv 的 pose[2] 语义：
        单臂服务（left / right）：服务端始终读 pose[0]
        双臂 / 全身服务：           pose[0] = 左臂，pose[1] = 右臂
    所以单臂 case 的目标必须放在 pose[0]。
    """
    jittered_l = jitter_pose(cur_l, pos_off, rot_off)
    jittered_r = jitter_pose(cur_r, pos_off, rot_off)

    if arm_type == ARM_TYPE_LEFT:
        return [jittered_l, cur_r]      # 服务端只看 pose[0]
    if arm_type == ARM_TYPE_RIGHT:
        return [jittered_r, cur_r]      # 服务端只看 pose[0]
    # dual / whole_body(11) / whole(15)：pose[0]=左臂, pose[1]=右臂
    return [jittered_l, jittered_r]


_MOVEJBY_POSE_CASES = [
    # tag, method, arm_type
    ("left",       "movejbypose_left",       ARM_TYPE_LEFT),
    ("right",      "movejbypose_right",      ARM_TYPE_RIGHT),
    ("dual",       "movejbypose_dual",       ARM_TYPE_DUAL),
    ("wholebody",  "movejbypose_wholebody",  ARM_TYPE_WHOLE_SPEEDL),
]


@pytest.mark.parametrize("tag, method, arm_type", _MOVEJBY_POSE_CASES,
                         ids=[t for t, *_ in _MOVEJBY_POSE_CASES])
def test_movejbypose(movej_caller, subscriber, tag, method, arm_type):
    cur_l = get_tcp_pose(subscriber, "left")
    cur_r = get_tcp_pose(subscriber, "right")
    pose_list = _build_pose_list_for(arm_type, cur_l, cur_r)
    assert _run_movej_by_pose(movej_caller, method, pose_list, arm_type), \
        f"{method} 返回 success=False"

# ============================================================
# 5. MoveL
# ============================================================
def _run_movel(caller, method, pose_list, arm_type):
    fn = getattr(caller, method)
    resp = fn(pose=pose_list, v=RANDOM_V, acc=RANDOM_ACC,
              is_async=False, arm_type=arm_type)
    assert resp is not False, f"{method} 调用失败"


_MOVEL_CASES = [
    # tag, method, arm_type
    ("left",       "movel_left",        ARM_TYPE_LEFT),
    ("right",      "movel_right",       ARM_TYPE_RIGHT),
    ("dual",       "movel_dual",        ARM_TYPE_DUAL),
    ("whole_body", "movel_whole_body",  ARM_TYPE_WHOLE_SPEEDL),
]


@pytest.mark.parametrize("tag, method, arm_type", _MOVEL_CASES,
                         ids=[t for t, *_ in _MOVEL_CASES])
def test_movel(movel_caller, subscriber, tag, method, arm_type):
    cur_l = get_tcp_pose(subscriber, "left")
    cur_r = get_tcp_pose(subscriber, "right")

    if arm_type == ARM_TYPE_LEFT:
        pose_list = [jitter_pose(cur_l, MOVEL_POS_OFFSET, MOVEL_ROT_OFFSET),
                     cur_r]
    elif arm_type == ARM_TYPE_RIGHT:
        pose_list = [jitter_pose(cur_r, MOVEL_RIGHT_POS_OFFSET,
                                 MOVEL_RIGHT_ROT_OFFSET), cur_l]
    else:
        pose_list = [jitter_pose(cur_l, MOVEL_POS_OFFSET, MOVEL_ROT_OFFSET),
                     jitter_pose(cur_r, MOVEL_RIGHT_POS_OFFSET,
                                 MOVEL_RIGHT_ROT_OFFSET)]

    _run_movel(movel_caller, method, pose_list, arm_type)


# ============================================================
# 6. MoveLByPath
# ============================================================
def _run_movel_by_path(caller, method, left_path, right_path,
                       arm_type, total_time=5.0):
    fn = getattr(caller, method)
    resp = fn(left_path=left_path, right_path=right_path,
              time_duration=total_time, timestamps=None,
              is_async=False, arm_type=arm_type)
    assert resp is not False, f"{method} 调用失败"


def _build_pose_path_left(base_pose, n=5):
    return [jitter_pose(base_pose, MOVEL_PATH_POS_OFFSET, MOVEL_PATH_ROT_OFFSET)
            for _ in range(n)]


def _build_pose_path_right(base_pose, n=5):
    return [jitter_pose(base_pose, MOVEL_RIGHT_PATH_POS_OFFSET,
                        MOVEL_RIGHT_PATH_ROT_OFFSET)
            for _ in range(n)]


_MOVEL_BY_PATH_CASES = [
    # tag, method, arm_type, total_time
    ("left",       "movel_by_path_left",       ARM_TYPE_LEFT,  5.0),
    ("right",      "movel_by_path_right",      ARM_TYPE_RIGHT, 5.0),
    ("dual",       "movel_by_path_dual",       ARM_TYPE_DUAL,  5.0),
    ("whole_body", "movel_by_path_whole_body", ARM_TYPE_WHOLE, 8.0),
]


@pytest.mark.parametrize("tag, method, arm_type, total_time",
                         _MOVEL_BY_PATH_CASES,
                         ids=[t for t, *_ in _MOVEL_BY_PATH_CASES])
def test_movel_by_path(movel_caller, subscriber, tag, method,
                       arm_type, total_time):
    cur_l = get_tcp_pose(subscriber, "left")
    cur_r = get_tcp_pose(subscriber, "right")

    if arm_type == ARM_TYPE_LEFT:
        left_path, right_path = _build_pose_path_left(cur_l), None
    elif arm_type == ARM_TYPE_RIGHT:
        left_path, right_path = None, _build_pose_path_right(cur_r)
    else:
        left_path = _build_pose_path_left(cur_l)
        right_path = _build_pose_path_right(cur_r)

    _run_movel_by_path(movel_caller, method,
                       left_path, right_path, arm_type,
                       total_time=total_time)


# ============================================================
# 7. ServoJ（多关节正弦波，逐帧同步）
# ============================================================
SERVOJ_AMP        = 0.03    # 单关节摆动幅度（rad）
SERVOJ_WAVE_STEPS = 25
SERVOJ_STEPS      = 50
SERVOJ_HZ         = 50.0
SERVOJ_N_ACTIVE   = 3       # 前 N 个关节同时摆动


def _servoj_wave(base_joints, publish_fn,
                 n_steps=SERVOJ_STEPS, hz=SERVOJ_HZ,
                 amp=SERVOJ_AMP, wave_steps=SERVOJ_WAVE_STEPS,
                 n_active=SERVOJ_N_ACTIVE,
                 active_idxs=None):
    """
    同步发送正弦波到指定关节，返回 (成功帧数, 最后异常)

    active_idxs: 指定要摆动的关节索引列表（支持负数，-1=最后一个）；
                 为 None 时摆动前 n_active 个关节。
    """
    period = 1.0 / hz
    sent = 0
    last_exc = None

    if active_idxs is None:
        k = min(n_active, len(base_joints))
        idxs = list(range(k))
    else:
        idxs = [i if i >= 0 else len(base_joints) + i for i in active_idxs]

    for i in range(n_steps):
        s = amp * math.sin(2 * math.pi * i / wave_steps)
        j = list(base_joints)
        for idx in idxs:
            j[idx] += s
        try:
            publish_fn(j)
            sent += 1
        except Exception as e:
            last_exc = e
        time.sleep(period)
    return sent, last_exc


_SERVOJ_CASES = [
    # tag, publish_attr, arm_type, js_slice, wave_kw, enable_dur, clear_time
    ("left",       "publish_left_arm",   ARM_TYPE_LEFT,
     JS_LEFT_ARM_SLICE,  {}, 0.6, 0.03),   # ← 注意：left 的 clear_time 保持 0.03
    ("right",      "publish_right_arm",  ARM_TYPE_RIGHT,
     JS_RIGHT_ARM_SLICE, {}, 0.6, 0.01),
    ("dual",       "publish_dual_arm",   ARM_TYPE_DUAL,
     JS_DUAL_ARM_SLICE,  {"n_active": SERVOJ_N_ACTIVE * 2}, 0.6, 0.01),
    ("neck",       "publish_neck",       ARM_TYPE_NECK,
     JS_NECK_SLICE,      {"n_active": 1}, 0.6, 0.01),
    ("waist",      "publish_waist",      ARM_TYPE_WAIST,
     JS_WAIST_SLICE,     {"active_idxs": [-1]}, 0.6, 0.01),
    ("whole_body", "publish_whole_body", ARM_TYPE_WHOLE,
     JS_WHOLE_SLICE,     {"n_active": SERVOJ_N_ACTIVE * 4}, 1.0, 0.01),
]


@pytest.mark.parametrize(
    "tag, publish_attr, arm_type, js_slice, wave_kw, enable_dur, clear_time",
    _SERVOJ_CASES,
    ids=[t for t, *_ in _SERVOJ_CASES])
def test_servoj(servoj_pub, base_caller, subscriber, tag, publish_attr,
                arm_type, js_slice, wave_kw, enable_dur, clear_time):
    _set_servo_params_persistent(base_caller, arm_type, duration=enable_dur)
    try:
        baseline = _get_current_joints(subscriber)
        base = baseline[js_slice]
        publish_fn = getattr(servoj_pub, publish_attr)
        sent, exc = _servoj_wave(base, publish_fn, **wave_kw)
        moved = wait_joint_change(subscriber, baseline, JOINT_CHANGE_EPS,
                                  timeout=1.0, check_slice=js_slice)
        print(f"[servoj_{tag}] 运动观测={'是' if moved else '否'}")
        _assert_publish_enough(sent, exc, SERVOJ_STEPS, f"servoj_{tag}")
    finally:
        base_caller.clear_servo_params(v=0.1, acc=0.1, time=clear_time,
                                       lookahead_time=0.1, gain=200,
                                       arm_type=arm_type)


# ============================================================
# 8. ServoL（笛卡尔伺服，Z 轴小幅上下）
# ============================================================
SERVOL_STEPS = 50
SERVOL_HZ    = 50.0
SERVOL_Z_AMP = 0.005     # Z 轴 ±5mm


def _servol_run(base_caller, subscriber, publish_fn,
                arm_type, stop_fn, js_slice, tag):
    period = 1.0 / SERVOL_HZ
    sent = 0
    last_exc = None
    baseline = _get_current_joints(subscriber)
    cur_l = get_tcp_pose(subscriber, "left")
    cur_r = get_tcp_pose(subscriber, "right")

    for i in range(SERVOL_STEPS):
        dz = SERVOL_Z_AMP * math.sin(2 * math.pi * i / 25.0)
        try:
            publish_fn(
                _pos_of(cur_l, dz), _quat_of(cur_l),
                _pos_of(cur_r, dz), _quat_of(cur_r),
            )
            sent += 1
        except Exception as e:
            last_exc = e
        time.sleep(period)

    moved = wait_joint_change(subscriber, baseline, JOINT_CHANGE_EPS,
                              timeout=1.0, check_slice=js_slice)
    print(f"[{tag}] 发布 {sent}/{SERVOL_STEPS} 帧，"
          f"运动观测={'是' if moved else '否'}"
          + (f"，最后异常: {last_exc!r}" if last_exc else ""))
    assert sent >= SERVOL_STEPS * 0.8, \
        f"{tag} 发布帧数不足: {sent}/{SERVOL_STEPS}"

    try:
        stop_fn()
    except Exception:
        pass
    base_caller.clear_servo_params(v=0.1, acc=0.1, time=0.01,
                                   lookahead_time=0.1, gain=200,
                                   arm_type=arm_type)


_SERVOL_CASES = [
    # tag, publish_attr, stop_attr, arm_type, js_slice, enable_dur
    ("left",       "publish_left_arm",   "stop_dual_arm",
     ARM_TYPE_LEFT,         JS_LEFT_ARM_SLICE,  0.6),
    ("right",      "publish_right_arm",  "stop_dual_arm",
     ARM_TYPE_RIGHT,        JS_RIGHT_ARM_SLICE, 0.6),
    ("dual",       "publish_dual_arm",   "stop_dual_arm",
     ARM_TYPE_DUAL,         JS_DUAL_ARM_SLICE,  0.6),
    ("whole_body", "publish_whole_body", "stop_whole_body",
     ARM_TYPE_WHOLE_SPEEDL, JS_DUAL_ARM_SLICE,  1.0),
]


@pytest.mark.parametrize(
    "tag, pub_attr, stop_attr, arm_type, js_slice, enable_dur",
    _SERVOL_CASES, ids=[t for t, *_ in _SERVOL_CASES])
def test_servol(servol_pub, base_caller, subscriber, tag,
                pub_attr, stop_attr, arm_type, js_slice, enable_dur):
    _set_servo_params_persistent(base_caller, arm_type, duration=enable_dur)
    _servol_run(base_caller, subscriber,
                getattr(servol_pub, pub_attr),
                arm_type,
                getattr(servol_pub, stop_attr),
                js_slice,
                f"servol_{tag}")


# ============================================================
# 9. SpeedJ（同步版）
# ============================================================
SPEEDJ_STEPS = 50
SPEEDJ_HZ    = 50.0
SPEEDJ_AMP   = 0.2


def _speedj_wave_sync(publish_fn, arm_type, n_joints,
                      n=SPEEDJ_STEPS, hz=SPEEDJ_HZ, amp=SPEEDJ_AMP):
    period = 1.0 / hz
    sent = 0
    last_exc = None
    for i in range(n):
        s = amp * math.sin(2 * math.pi * i / 20.0)
        v = [s] * n_joints
        try:
            publish_fn(v, 0.5, arm_type)
            sent += 1
        except Exception as e:
            last_exc = e
        time.sleep(period)
    try:
        publish_fn([0.0] * n_joints, 0.5, arm_type)
    except Exception as e:
        last_exc = e
    time.sleep(0.2)
    return sent, last_exc


def _speedj_case(base_caller, publish_fn, arm_type, n_joints, tag,
                 enable_dur=0.8):
    _enable_speedj_persistent(base_caller, duration=enable_dur)
    try:
        sent, exc = _speedj_wave_sync(publish_fn, arm_type, n_joints)
        _assert_publish_enough(sent, exc, SPEEDJ_STEPS, tag)
    finally:
        try:
            publish_fn([0.0] * n_joints, 0.5, arm_type)
        except Exception:
            pass
        time.sleep(0.2)
        base_caller.enable_speedj(False)


_SPEEDJ_CASES = [
    # tag, publish_attr, arm_type, n_joints, enable_dur
    ("left",       "publish_left_arm",   ARM_TYPE_LEFT,  LEFT_N,  0.8),
    ("right",      "publish_right_arm",  ARM_TYPE_RIGHT, RIGHT_N, 0.8),
    ("dual",       "publish_dual_arm",   ARM_TYPE_DUAL,  DUAL_N,  0.8),
    ("neck",       "publish_neck",       ARM_TYPE_NECK,  NECK_N,  0.8),
    ("waist",      "publish_waist",      ARM_TYPE_WAIST, WAIST_N, 0.8),
    ("whole_body", "publish_whole_body", ARM_TYPE_WHOLE, WHOLE_N, 1.0),
]


@pytest.mark.parametrize("tag, pub_attr, arm_type, n_joints, enable_dur",
                         _SPEEDJ_CASES,
                         ids=[t for t, *_ in _SPEEDJ_CASES])
def test_speedj(speedj_pub, base_caller, subscriber, tag,
                pub_attr, arm_type, n_joints, enable_dur):
    _speedj_case(base_caller, getattr(speedj_pub, pub_attr),
                 arm_type, n_joints,
                 f"speedj_n{n_joints}", enable_dur=enable_dur)


# ============================================================
# 10. SpeedL（同步版，whole_body 用 11）
# ============================================================
SPEEDL_STEPS = 50
SPEEDL_HZ    = 50.0
SPEEDL_AMP   = 0.02


def _speedl_case(base_caller, publish_fn, arm_type, n_dims, tag):
    _enable_speedl_persistent(base_caller)
    period = 1.0 / SPEEDL_HZ
    sent = 0
    last_exc = None

    for i in range(SPEEDL_STEPS):
        v = SPEEDL_AMP * math.sin(2 * math.pi * i / 20.0)
        if n_dims == 6:
            cmd = [0.0, 0.0, v, 0.0, 0.0, 0.0]
        else:  # 12
            cmd = [0.0, 0.0, v, 0.0, 0.0, 0.0,
                   0.0, 0.0, v, 0.0, 0.0, 0.0]
        try:
            publish_fn(cmd, 0.5, arm_type)
            sent += 1
        except Exception as e:
            last_exc = e
        time.sleep(period)

    try:
        publish_fn([0.0] * n_dims, 0.5, arm_type)
    except Exception:
        pass
    time.sleep(0.2)
    base_caller.enable_speedl(False)

    _assert_publish_enough(sent, last_exc, SPEEDL_STEPS, tag)


_SPEEDL_CASES = [
    # tag, publish_attr, arm_type, n_dims
    ("left",       "publish_left_arm",   ARM_TYPE_LEFT,        6),
    ("right",      "publish_right_arm",  ARM_TYPE_RIGHT,       6),
    ("dual",       "publish_dual_arm",   ARM_TYPE_DUAL,        12),
    ("whole_body", "publish_whole_body", ARM_TYPE_WHOLE_SPEEDL, 12),
]


@pytest.mark.parametrize("tag, pub_attr, arm_type, n_dims", _SPEEDL_CASES,
                         ids=[t for t, *_ in _SPEEDL_CASES])
def test_speedl(speedl_pub, base_caller, subscriber,
                tag, pub_attr, arm_type, n_dims):
    _speedl_case(base_caller, getattr(speedl_pub, pub_attr),
                 arm_type, n_dims, f"speedl_{tag}")


# ============================================================
# 11. Base services
# ============================================================
def test_set_servo_params(base_caller):
    assert base_caller.set_servo_params(
        v=0.1, acc=0.1, time=0.01, lookahead_time=0.1, gain=200,
        arm_type=ARM_TYPE_LEFT) is not False


def test_clear_servo_params(base_caller):
    assert base_caller.clear_servo_params(
        v=0.1, acc=0.1, time=0.01, lookahead_time=0.1, gain=200,
        arm_type=ARM_TYPE_LEFT) is not False


def test_enable_speedj(base_caller):
    assert base_caller.enable_speedj(True) is not False
    time.sleep(0.1)
    assert base_caller.enable_speedj(False) is not False


def test_enable_speedl(base_caller):
    assert base_caller.enable_speedl(True) is not False
    time.sleep(0.1)
    assert base_caller.enable_speedl(False) is not False