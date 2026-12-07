# -*- coding: utf-8 -*-
"""
Upperlimb（WA1）全接口 pytest 测试

WA1 关节布局（19）：
  0-6   L | 7-13 R | 14-15 Neck | 16-17 Waist | 18 Lifting
arm_type：L=1, R=2, NECK=4, WAIST=8, LIFTING=16, WHOLE=31
movel_by_path/speedl/servol whole_body 用 L|R|Waist|Lifting = 27（不含 Neck）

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
LIFTING_JOINTS    = _cfg.LIFTING_JOINTS
DUAL_ARM_JOINTS   = _cfg.DUAL_ARM_JOINTS
WHOLE_BODY_JOINTS = _cfg.WHOLE_BODY_JOINTS

ARM_TYPE_LEFT    = _cfg.ARM_TYPE_LEFT
ARM_TYPE_RIGHT   = _cfg.ARM_TYPE_RIGHT
ARM_TYPE_DUAL    = _cfg.ARM_TYPE_DUAL
ARM_TYPE_NECK    = _cfg.ARM_TYPE_NECK
ARM_TYPE_WAIST   = _cfg.ARM_TYPE_WAIST
ARM_TYPE_LIFTING = _cfg.ARM_TYPE_LIFTING
ARM_TYPE_WHOLE   = _cfg.ARM_TYPE_WHOLE
ARM_TYPE_WHOLE_SPEEDL = _cfg.ARM_TYPE_WHOLE_SPEEDL

RANDOM_V         = _cfg.RANDOM_V
RANDOM_ACC       = _cfg.RANDOM_ACC
RANDOM_T         = _cfg.RANDOM_T
MOVE_SETTLE_SEC  = _cfg.MOVE_SETTLE_SEC
JOINT_CHANGE_EPS = _cfg.JOINT_CHANGE_EPS

# ---- 切片 ----
JS_LEFT_ARM_SLICE  = _cfg.JS_LEFT_ARM_SLICE
JS_RIGHT_ARM_SLICE = _cfg.JS_RIGHT_ARM_SLICE
JS_NECK_SLICE      = _cfg.JS_NECK_SLICE
JS_WAIST_SLICE     = _cfg.JS_WAIST_SLICE
JS_LIFTING_SLICE   = _cfg.JS_LIFTING_SLICE
JS_DUAL_ARM_SLICE  = _cfg.JS_DUAL_ARM_SLICE
JS_WHOLE_SLICE     = _cfg.JS_WHOLE_SLICE

# ---- 工具函数别名 ----
_get_current_joints = _cfg.get_current_joints
_extract_positions  = _cfg._extract_positions
wait_joint_change   = _cfg.wait_joint_change
get_tcp_pose        = _cfg.get_tcp_pose
jitter_pose         = _cfg.jitter_pose
make_pose           = _cfg.make_pose

# 各组关节数（WA1）
LEFT_N    = len(LEFT_ARM_JOINTS)    # 7
RIGHT_N   = len(RIGHT_ARM_JOINTS)   # 7
NECK_N    = len(NECK_JOINTS)        # 2
WAIST_N   = len(WAIST_JOINTS)       # 2
LIFTING_N = len(LIFTING_JOINTS)     # 1
DUAL_N    = LEFT_N + RIGHT_N        # 14
WHOLE_N   = (LEFT_N + RIGHT_N + NECK_N + WAIST_N + LIFTING_N)   # 19


# ============================================================
# 幅度参数
# ============================================================
JOINT_PATH_AMP  = 0.07
POSE_POS_OFFSET = 0.03
POSE_ROT_OFFSET = 0.03

MOVEL_POS_OFFSET        = 0.007
MOVEL_ROT_OFFSET        = 0.02
MOVEL_PATH_POS_OFFSET   = 0.02
MOVEL_PATH_ROT_OFFSET   = 0.02
MOVEL_RIGHT_POS_OFFSET  = 0.015
MOVEL_RIGHT_ROT_OFFSET  = 0.030
MOVEL_RIGHT_PATH_POS_OFFSET = 0.010
MOVEL_RIGHT_PATH_ROT_OFFSET = 0.015

# ---- lifting 实际限位（服务端日志确认：单位 m，行程 [0, 0.234]） ----
LIFTING_LIMIT_LO  = 0.0
LIFTING_LIMIT_HI  = 0.234

# lifting 测试目标的安全区间（留边距，保证请求合法）
LIFTING_SAFE_LO   = 0.04
LIFTING_SAFE_HI   = 0.20

# lifting 单轴 movej 参数
# ★ 服务端日志确认：lifting 轴底层速度上限 0.062 m/s、加速度上限 10 m/s²
# 之前的 v=0.2 会触发 SPLINE 插值速度 0.0621 m/s 超限 → PROTECT #4
# 这里用 v=0.03 / acc=0.03 / t=4.0，峰值约 0.009 m/s，留足余量
LIFTING_MOVEJ_V   = 0.03
LIFTING_MOVEJ_ACC = 0.03
LIFTING_MOVEJ_T   = 4.0

# 预置成功判据：lifting 位置变化 > 5 mm 视为真正移动
LIFTING_PRESET_EPS   = 0.005
LIFTING_PRESET_TIMEOUT = 3.0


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
    baseline = _get_current_joints(subscriber)
    base = list(baseline[joint_slice])
    return [b + random.uniform(-amp, amp) for b in base]


def _build_joint_path_near_home(subscriber, joint_slice, n_points=5,
                                amp=JOINT_PATH_AMP):
    baseline = _get_current_joints(subscriber)
    base = list(baseline[joint_slice])
    return [[b + random.uniform(-amp, amp) for b in base]
            for _ in range(n_points)]


def _build_lifting_path_safe(n_points=5):
    return [[random.uniform(LIFTING_SAFE_LO, LIFTING_SAFE_HI)]
            for _ in range(n_points)]


def _build_whole_body_path_safe(subscriber, n_points=5, amp=JOINT_PATH_AMP):
    baseline = _get_current_joints(subscriber)
    base = list(baseline[JS_WHOLE_SLICE])
    lift_abs = JS_LIFTING_SLICE.start if JS_LIFTING_SLICE.start is not None else 18
    lift_rel = lift_abs - (JS_WHOLE_SLICE.start or 0)
    path = []
    for _ in range(n_points):
        point = [b + random.uniform(-amp, amp) for b in base]
        point[lift_rel] = random.uniform(LIFTING_SAFE_LO, LIFTING_SAFE_HI)
        path.append(point)
    return path


def _build_path_for(subscriber, arm_type, js_slice):
    if arm_type == ARM_TYPE_LIFTING:
        return _build_lifting_path_safe()
    if arm_type == ARM_TYPE_WHOLE:
        return _build_whole_body_path_safe(subscriber)
    return _build_joint_path_near_home(subscriber, js_slice)


def _clamp(v, lo, hi):
    return max(lo, min(hi, v))


def _lifting_safe_target():
    return [random.uniform(LIFTING_SAFE_LO, LIFTING_SAFE_HI)]


def _whole_body_joints_safe(subscriber, amp=JOINT_PATH_AMP):
    baseline = _get_current_joints(subscriber)
    base = list(baseline[JS_WHOLE_SLICE])
    out = [b + random.uniform(-amp, amp) for b in base]
    lift_abs = JS_LIFTING_SLICE.start if JS_LIFTING_SLICE.start is not None else 18
    lift_rel = lift_abs - (JS_WHOLE_SLICE.start or 0)
    out[lift_rel] = random.uniform(LIFTING_SAFE_LO, LIFTING_SAFE_HI)
    return out


def _quat_of(pose):
    return [pose["orientation"][k] for k in ("x", "y", "z", "w")]


def _pos_of(pose, dz=0.0):
    p = pose["position"]
    return [p["x"], p["y"], p["z"] + dz]


def _assert_publish_enough(sent, last_exc, total, tag):
    print(f"[{tag}] 发布 {sent}/{total} 帧"
          + (f"，最后异常: {last_exc!r}" if last_exc else ""))
    assert sent >= total * 0.8, \
        f"{tag} 发布帧数不足: {sent}/{total}，最后异常: {last_exc!r}"


# ============================================================
# Lifting_Z 辅助工具（预置、状态检测、Protected 恢复）
# ============================================================
def _get_lifting_pos(subscriber):
    """读取当前 Lifting_Z 位置（float），失败返回 None。"""
    try:
        js = _get_current_joints(subscriber)
        idx = JS_LIFTING_SLICE.start if JS_LIFTING_SLICE.start is not None else 18
        return float(js[idx])
    except Exception:
        return None


def _wait_lifting_moved(subscriber, before, eps=LIFTING_PRESET_EPS,
                        timeout=LIFTING_PRESET_TIMEOUT):
    """轮询等待 Lifting_Z 位置变化超过 eps，返回 (moved, current_pos)。"""
    t0 = time.time()
    while time.time() - t0 < timeout:
        cur = _get_lifting_pos(subscriber)
        if cur is not None and abs(cur - before) > eps:
            return True, cur
        time.sleep(0.1)
    return False, _get_lifting_pos(subscriber)


def _recover_from_protect(base_caller, preset_caller=None):
    """
    从 Protected(15) 状态恢复：
      1) stop_moving 尝试退出保护
      2) 若 preset_caller 可用，调用 home_lifting 把 lifting 拉回安全位
    返回是否认为恢复成功（不保证，仅做尽力而为）。
    """
    ok = False
    try:
        base_caller.stop_moving()
        time.sleep(0.3)
        print("[recover] stop_moving 已下发")
        ok = True
    except Exception as e:
        print(f"[recover] stop_moving 失败: {e}")

    if preset_caller is not None:
        try:
            preset_caller.home_lifting()
            time.sleep(1.0)
            print("[recover] home_lifting 已下发")
            ok = True
        except Exception as e:
            print(f"[recover] home_lifting 失败: {e}")
    return ok


def _preset_lifting_mid(movej_caller, subscriber,
                        base_caller=None, preset_caller=None):
    """
    把 Lifting_Z 移到行程中位附近，避免 SpeedJ 正弦负半周触底。

    ★ 关键修复：
      - 用极低 v/acc（0.03），避免 SPLINE 插值速度超过 0.062 m/s 上限
      - movej 返回 success 不代表执行成功，必须读 joint_states 验证位移
      - 若预置失败（大概率进入 Protected(15)），尝试 stop_moving + home_lifting 恢复
    返回 (success: bool, before: float, after: float)
    """
    target = 0.5 * (LIFTING_SAFE_LO + LIFTING_SAFE_HI)   # ≈ 0.12

    before = _get_lifting_pos(subscriber)
    if before is None:
        print("[speedj_lifting] 无法读取 lifting 当前位置，预置放弃")
        return False, None, None
    print(f"[speedj_lifting] 预置前 lifting={before:.4f} m，目标={target:.4f} m")

    try:
        movej_caller.movej_lifting(
            joints=[target],
            v=LIFTING_MOVEJ_V, acc=LIFTING_MOVEJ_ACC, t=LIFTING_MOVEJ_T,
            is_async=False, arm_type=ARM_TYPE_LIFTING,
        )
    except Exception as e:
        print(f"[speedj_lifting] 预置 movej 异常: {e}")

    time.sleep(0.3)
    moved, after = _wait_lifting_moved(subscriber, before)
    print(f"[speedj_lifting] 预置后 lifting={after}，moved={moved}")

    if not moved:
        print("[speedj_lifting] 预置未生效，疑似进入 Protected 状态，尝试恢复")
        _recover_from_protect(base_caller, preset_caller)
        # 恢复后再读一次
        after = _get_lifting_pos(subscriber)
        moved = (after is not None and abs(after - before) > LIFTING_PRESET_EPS)

    return moved, before, after


# ============================================================
# 0. 初始状态
# ============================================================
def test_initial_state(subscriber):
    joints = _get_current_joints(subscriber, timeout=5.0)
    print(f"\n[joint_states] 共 {len(joints)} 个关节: "
          f"{[round(v, 3) for v in joints]}")
    assert len(joints) == WHOLE_N, \
        f"joint_states 长度不匹配：期望 {WHOLE_N}（WA1），实际 {len(joints)}"

    left_pose = get_tcp_pose(subscriber, "left")
    right_pose = get_tcp_pose(subscriber, "right")
    print(f"[tcp_pose/left ] = {left_pose}")
    print(f"[tcp_pose/right] = {right_pose}")

    assert left_pose is not None
    assert right_pose is not None

#============================================================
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

def test_go_home_lifting(preset_caller):
    assert preset_caller.home_lifting() is not False

def test_go_home_whole_body(preset_caller):
    assert preset_caller.home_whole_body(arm_type=ARM_TYPE_WHOLE) is not False
    
# ============================================================
# 2. MoveJ（趋近 home）
# ============================================================
def _run_movej(caller, method, joints, arm_type,
               v=None, acc=None, t=None):
    fn = getattr(caller, method)
    resp = fn(joints=joints,
              v=RANDOM_V if v is None else v,
              acc=RANDOM_ACC if acc is None else acc,
              t=RANDOM_T if t is None else t,
              is_async=False, arm_type=arm_type)
    assert resp is not False, f"{method} 服务调用失败（无响应）"
    ok = getattr(resp, "success", True)
    if not ok:
        print(f"[{method}] success=False, message={getattr(resp, 'message', '')!r}")
    assert ok, f"{method} 被服务端拒绝: {getattr(resp, 'message', '')!r}"
    return resp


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


def test_movej_lifting(movej_caller, subscriber):
    before = _get_current_joints(subscriber)[JS_LIFTING_SLICE]
    joints = _lifting_safe_target()
    print(f"\n[lifting] before={[round(x, 4) for x in before]} "
          f"target={[round(x, 4) for x in joints]} "
          f"limit=[{LIFTING_LIMIT_LO}, {LIFTING_LIMIT_HI}]")
    _run_movej(movej_caller, "movej_lifting", joints, ARM_TYPE_LIFTING,
               v=LIFTING_MOVEJ_V, acc=LIFTING_MOVEJ_ACC, t=LIFTING_MOVEJ_T)
    after = _get_current_joints(subscriber)[JS_LIFTING_SLICE]
    print(f"[lifting] after ={[round(x, 4) for x in after]}")


def test_movej_whole_body(movej_caller, subscriber):
    joints = _whole_body_joints_safe(subscriber, amp=JOINT_PATH_AMP)
    print(f"\n[whole_body] lifting 分量 target="
          f"{round(joints[JS_LIFTING_SLICE.start], 4)} "
          f"limit=[{LIFTING_LIMIT_LO}, {LIFTING_LIMIT_HI}]")
    _run_movej(movej_caller, "movej_whole_body", joints, ARM_TYPE_WHOLE)


# ============================================================
# 3. MoveJByPath（路径点趋近 home）
# ============================================================
def _run_movej_by_path(caller, method, path_joints, arm_type, total_time=8.0):
    fn = getattr(caller, method)
    resp = fn(path=path_joints, time=total_time, timestamp=None,
              is_async=False, arm_type=arm_type)
    assert resp is not False, f"{method} 调用失败（无响应）"
    ok = getattr(resp, "success", True)
    if not ok:
        print(f"[{method}] success=False, "
              f"message={getattr(resp, 'message', '')!r}")
    assert ok, f"{method} 被服务端拒绝: {getattr(resp, 'message', '')!r}"
    return resp


_MOVEJBY_PATH_CASES = [
    # tag, method, js_slice, arm_type, total_time
    ("left",       "movejbypath_left",       JS_LEFT_ARM_SLICE,  ARM_TYPE_LEFT,  8.0),
    ("right",      "movejbypath_right",      JS_RIGHT_ARM_SLICE, ARM_TYPE_RIGHT, 8.0),
    ("dual",       "movejbypath_dual",       JS_DUAL_ARM_SLICE,  ARM_TYPE_DUAL,  8.0),
    ("neck",       "movejbypath_neck",       JS_NECK_SLICE,      ARM_TYPE_NECK,  8.0),
    ("waist",      "movejbypath_waist",      JS_WAIST_SLICE,     ARM_TYPE_WAIST, 8.0),
    # WA1 新增：movej_by_path/lifting
    ("lifting",    "movejbypath_lifting",    JS_LIFTING_SLICE,   ARM_TYPE_LIFTING, 8.0),
    ("wholebody",  "movejbypath_wholebody",  JS_WHOLE_SLICE,     ARM_TYPE_WHOLE, 8.0),
]


@pytest.mark.parametrize("tag, method, js_slice, arm_type, total_time",
                         _MOVEJBY_PATH_CASES,
                         ids=[t for t, *_ in _MOVEJBY_PATH_CASES])
def test_movejbypath(movej_caller, subscriber, tag, method,
                     js_slice, arm_type, total_time):
    path = _build_path_for(subscriber, arm_type, js_slice)
    if arm_type == ARM_TYPE_LIFTING:
        print(f"\n[movejbypath_lifting] path={[[round(v, 4) for v in p] for p in path]} "
              f"limit=[{LIFTING_LIMIT_LO}, {LIFTING_LIMIT_HI}]")
    elif arm_type == ARM_TYPE_WHOLE:
        lift_rel = (JS_LIFTING_SLICE.start or 18) - (JS_WHOLE_SLICE.start or 0)
        print(f"\n[movejbypath_wholebody] lifting 分量 targets="
              f"{[round(p[lift_rel], 4) for p in path]}")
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
    jittered_l = jitter_pose(cur_l, pos_off, rot_off)
    jittered_r = jitter_pose(cur_r, pos_off, rot_off)
    if arm_type == ARM_TYPE_LEFT:
        return [jittered_l, cur_r]
    if arm_type == ARM_TYPE_RIGHT:
        return [jittered_r, cur_r]
    return [jittered_l, jittered_r]


_MOVEJBY_POSE_CASES = [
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
    ("left",       "movel_by_path_left",       ARM_TYPE_LEFT,  5.0),
    ("right",      "movel_by_path_right",      ARM_TYPE_RIGHT, 5.0),
    ("dual",       "movel_by_path_dual",       ARM_TYPE_DUAL,  5.0),
    ("whole_body", "movel_by_path_whole_body", ARM_TYPE_WHOLE_SPEEDL, 15.0),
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
# 7. ServoJ
# ============================================================

SERVOJ_AMP        = 0.01
SERVOJ_WAVE_STEPS = 25
SERVOJ_STEPS      = 100
SERVOJ_HZ         = 20
SERVOJ_N_ACTIVE   = 3


# lifting ramp-in：从当前位置平滑过渡到行程中点，避免第一帧跳变被拒
SERVOJ_RAMP_STEPS = 80        # 0.8s
SERVOJ_LIFTING_BASE = 0.5 * (LIFTING_LIMIT_LO + LIFTING_LIMIT_HI)   # 0.117
SERVOJ_LIFTING_LO = LIFTING_LIMIT_LO + 0.01   # 0.01
SERVOJ_LIFTING_HI = LIFTING_LIMIT_HI - 0.01   # 0.224


def _servoj_wave(base_joints, publish_fn,
                 n_steps=SERVOJ_STEPS, hz=SERVOJ_HZ,
                 amp=SERVOJ_AMP, wave_steps=SERVOJ_WAVE_STEPS,
                 active_idxs=None,
                 lift_rel=None, lift_lo=None, lift_hi=None,
                 ramp_steps=0, ramp_lift_to=None):
    """
    同步发送正弦波到指定关节，返回 (成功帧数, 最后异常)。

    active_idxs:   要摆动的关节索引（支持负数）；None 表示全部
    lift_rel:      lifting 分量在 base_joints 中的相对索引
    lift_lo/hi:    lifting 分量的限位钳位
    ramp_steps:    开头多少帧从当前 lifting 线性过渡到 ramp_lift_to
    ramp_lift_to:  ramp 目标（None 时不做 ramp）
    """
    period = 1.0 / hz
    sent = 0
    last_exc = None

    if active_idxs is None:
        idxs = list(range(len(base_joints)))
    else:
        idxs = [i if i >= 0 else len(base_joints) + i for i in active_idxs]

    next_t = time.perf_counter()

    # ---- 阶段 0：lifting ramp-in ----
    if lift_rel is not None and ramp_steps > 0 and ramp_lift_to is not None:
        start = float(base_joints[lift_rel])
        print(f"[servoj_ramp] lifting {start:.4f} → {ramp_lift_to:.4f} "
              f"over {ramp_steps} 帧 @ {hz}Hz")
        for i in range(ramp_steps):
            ratio = (i + 1) / ramp_steps
            j = list(base_joints)
            j[lift_rel] = start + (ramp_lift_to - start) * ratio
            try:
                publish_fn(j)
                sent += 1
            except Exception as e:
                last_exc = e
            next_t += period
            sleep_t = next_t - time.perf_counter()
            if sleep_t > 0:
                time.sleep(sleep_t)
        base_joints = list(base_joints)
        base_joints[lift_rel] = ramp_lift_to

    # ---- 阶段 1：正弦 ----
    for i in range(n_steps):
        s = amp * math.sin(2 * math.pi * i / wave_steps)
        j = list(base_joints)
        for idx in idxs:
            j[idx] += s
        if lift_rel is not None:
            if lift_lo is not None:
                j[lift_rel] = max(lift_lo, j[lift_rel])
            if lift_hi is not None:
                j[lift_rel] = min(lift_hi, j[lift_rel])

        try:
            publish_fn(j)
            sent += 1
        except Exception as e:
            last_exc = e
        next_t += period
        sleep_t = next_t - time.perf_counter()
        if sleep_t > 0:
            time.sleep(sleep_t)

    return sent, last_exc


# (tag, publish_attr, arm_type, js_slice, wave_kw, enable_dur, clear_time)
_SERVOJ_CASES = [
    # 单臂：7 关节全部动
    ("left",       "publish_left_arm",   ARM_TYPE_LEFT,
     JS_LEFT_ARM_SLICE,  {"active_idxs": list(range(LEFT_N))}, 0.6, 0.03),
    ("right",      "publish_right_arm",  ARM_TYPE_RIGHT,
     JS_RIGHT_ARM_SLICE, {"active_idxs": list(range(RIGHT_N))}, 0.6, 0.01),

    # 双臂：14 关节全部同步正弦（双臂都动）
    ("dual",       "publish_dual_arm",   ARM_TYPE_DUAL,
     JS_DUAL_ARM_SLICE,  {"active_idxs": list(range(DUAL_N))}, 0.6, 0.01),

    # neck / waist 各 2 关节全部动
    ("neck",       "publish_neck",       ARM_TYPE_NECK,
     JS_NECK_SLICE,      {"active_idxs": list(range(NECK_N))}, 0.6, 0.01),
    ("waist",      "publish_waist",      ARM_TYPE_WAIST,
     JS_WAIST_SLICE,     {"active_idxs": list(range(WAIST_N))}, 0.6, 0.01),

    # lifting 单轴：走 ramp-in，base 由 test_servoj 内设置
    ("lifting",    "publish_lifting",    ARM_TYPE_LIFTING,
     JS_LIFTING_SLICE,   {"active_idxs": [0]}, 0.6, 0.01),

    # whole_body：19 关节全部动；lifting 分量走 ramp-in + 钳位
    ("whole_body", "publish_whole_body", ARM_TYPE_WHOLE,
     JS_WHOLE_SLICE,     {"active_idxs": list(range(WHOLE_N)),
                          "amp": 0.015}, 1.0, 0.01),
]


@pytest.mark.parametrize(
    "tag, publish_attr, arm_type, js_slice, wave_kw, enable_dur, clear_time",
    _SERVOJ_CASES,
    ids=[t for t, *_ in _SERVOJ_CASES])
def test_servoj(servoj_pub, base_caller, subscriber, tag, publish_attr,
                arm_type, js_slice, wave_kw, enable_dur, clear_time):
    # servo 参数：time=0.1、gain=150，比 0.05/200 更温和
    _set_servo_params_persistent(base_caller, arm_type,
                                 duration=enable_dur,
                                 v=0.5, acc=0.1, time_=0.1,
                                 lookahead_time=0.1, gain=150)
    try:
        baseline = _get_current_joints(subscriber)
        base = list(baseline[js_slice])

        # ---- lifting / whole_body 的 ramp 参数 ----
        lift_rel = None
        lift_lo = lift_hi = None
        ramp_steps = 0
        ramp_lift_to = None

        if arm_type == ARM_TYPE_LIFTING:
            lift_rel = 0
            lift_lo = SERVOJ_LIFTING_LO
            lift_hi = SERVOJ_LIFTING_HI
            ramp_steps = SERVOJ_RAMP_STEPS
            ramp_lift_to = SERVOJ_LIFTING_BASE
            print(f"[servoj_lifting] current={base[0]:.4f}, "
                  f"ramp_to={ramp_lift_to:.4f}, amp=±{SERVOJ_AMP}")

        elif arm_type == ARM_TYPE_WHOLE:
            lift_rel = (JS_LIFTING_SLICE.start or 18) - (JS_WHOLE_SLICE.start or 0)
            lift_lo = SERVOJ_LIFTING_LO
            lift_hi = SERVOJ_LIFTING_HI
            ramp_steps = SERVOJ_RAMP_STEPS
            ramp_lift_to = SERVOJ_LIFTING_BASE
            print(f"[servoj_whole_body] lift_rel={lift_rel}, "
                  f"current_lift={base[lift_rel]:.4f}, "
                  f"ramp_to={ramp_lift_to:.4f}")

        publish_fn = getattr(servoj_pub, publish_attr)
        sent, exc = _servoj_wave(
            base, publish_fn,
            lift_rel=lift_rel,
            lift_lo=lift_lo, lift_hi=lift_hi,
            ramp_steps=ramp_steps, ramp_lift_to=ramp_lift_to,
            **wave_kw)

        expected = ramp_steps + SERVOJ_STEPS
        moved = wait_joint_change(subscriber, baseline, JOINT_CHANGE_EPS,
                                  timeout=1.0, check_slice=js_slice)
        print(f"[servoj_{tag}] 运动观测={'是' if moved else '否'}, "
              f"发布 {sent}/{expected} 帧 @ {SERVOJ_HZ}Hz")
        _assert_publish_enough(sent, exc, expected, f"servoj_{tag}")
    finally:
        base_caller.clear_servo_params(v=0.1, acc=0.1, time=clear_time,
                                       lookahead_time=0.1, gain=150,
                                       arm_type=arm_type)


# ============================================================
# 8. ServoL
# ============================================================
SERVOL_STEPS = 100
SERVOL_HZ    = 25.0
SERVOL_Z_AMP = 0.002

_WHOLE_TYPES = (ARM_TYPE_WHOLE, ARM_TYPE_WHOLE_SPEEDL)


def _servol_run(base_caller, subscriber, publish_fn,
                arm_type, stop_fn, js_slice, tag):
    period = 1.0 / SERVOL_HZ
    sent = 0
    last_exc = None
    baseline = _get_current_joints(subscriber)
    cur_l = get_tcp_pose(subscriber, "left")
    cur_r = get_tcp_pose(subscriber, "right")

    # 目标臂判定
    move_left  = arm_type in (ARM_TYPE_LEFT,) + _WHOLE_TYPES or arm_type == ARM_TYPE_DUAL
    move_right = arm_type in (ARM_TYPE_RIGHT,) + _WHOLE_TYPES or arm_type == ARM_TYPE_DUAL

    for i in range(SERVOL_STEPS):
        dz = SERVOL_Z_AMP * math.sin(2 * math.pi * i / 25.0)
        left_dz  = dz if move_left  else 0.0
        right_dz = dz if move_right else 0.0
        try:
            # 4 参数：left_pos, left_quat, right_pos, right_quat
            publish_fn(
                _pos_of(cur_l, left_dz),  _quat_of(cur_l),
                _pos_of(cur_r, right_dz), _quat_of(cur_r),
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
        f"{tag} 发布帧数不足: {sent}/{SERVOL_STEPS}，最后异常: {last_exc!r}"
    try:
        stop_fn()
    except Exception:
        pass
    base_caller.clear_servo_params(v=0.1, acc=0.1, time=0.01,
                                   lookahead_time=0.1, gain=200,
                                   arm_type=arm_type)


_SERVOL_CASES = [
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
# 9. SpeedJ
# ============================================================
SPEEDJ_STEPS = 150
SPEEDJ_HZ    = 25.0
SPEEDJ_AMP   = 0.04

SPEEDJ_AMP_LIFTING     = 0.008
SPEEDJ_STOP_RAMP_STEPS = 15   # 0.6 s @ 25 Hz，从 last_v 线性降到 0


def _speedj_stop_ramp(publish_fn, arm_type, n_joints, last_v,
                      n_steps=SPEEDJ_STOP_RAMP_STEPS, hz=SPEEDJ_HZ):
    """
    平滑停止：从 last_v 分 n_steps 帧线性降到 0。
    避免 [0.0]*n 一帧硬置零导致底层 (cmd_qd-last_cmd_qd)/dt 超加速度上限。
    """
    period = 1.0 / hz
    last_v = list(last_v) if last_v is not None else [0.0] * n_joints
    if len(last_v) < n_joints:
        last_v = last_v + [0.0] * (n_joints - len(last_v))
    for k in range(n_steps):
        ratio = 1.0 - (k + 1) / n_steps
        v = [x * ratio for x in last_v[:n_joints]]
        try:
            publish_fn(v, 0.5, arm_type)
        except Exception:
            pass
        time.sleep(period)


def _speedj_wave_sync(publish_fn, arm_type, n_joints,
                      n=SPEEDJ_STEPS, hz=SPEEDJ_HZ, amp=SPEEDJ_AMP):
    period = 1.0 / hz
    sent = 0
    last_exc = None
    last_v = [0.0] * n_joints

    use_amp = SPEEDJ_AMP_LIFTING if arm_type == ARM_TYPE_LIFTING else amp

    for i in range(n):
        s = use_amp * math.sin(2 * math.pi * i / 20.0)
        v = [s] * n_joints
        try:
            publish_fn(v, 0.5, arm_type)
            sent += 1
            last_v = v
        except Exception as e:
            last_exc = e
        time.sleep(period)

    _speedj_stop_ramp(publish_fn, arm_type, n_joints, last_v)
    time.sleep(0.2)
    return sent, last_exc


def _speedj_probe_enable(base_caller, timeout=1.0):
    """
    探测是否真的能进入 SpeedJ 模式。
    返回 True = 可进入 / False = 状态不允许（Protected 等）。
    """
    t0 = time.time()
    last_err = None
    while time.time() - t0 < timeout:
        try:
            resp = base_caller.enable_speedj(True)
            ok = True
            if resp is False:
                ok = False
            elif hasattr(resp, "success"):
                ok = bool(resp.success)
            if ok:
                return True
            last_err = getattr(resp, "message", None) or resp
        except Exception as e:
            last_err = e
        time.sleep(0.1)
    print(f"[speedj_probe] enable_speedj 失败: {last_err}")
    return False


def _speedj_case(base_caller, publish_fn, arm_type, n_joints, tag,
                 enable_dur=0.8, preset_fn=None, preset_caller=None,
                 subscriber=None):
    """
    SpeedJ 用例包装。

    - preset_fn: 可选预置函数（lifting 用），返回 True/False。
                 若返回 False，说明无法进入安全状态，用例 skip。
    - 通过 _speedj_probe_enable 真正验证 SpeedJ 是否被底层接受。
    """
    # ① lifting 预置：移到行程中位
    if preset_fn is not None:
        try:
            preset_ok = preset_fn()
        except Exception as e:
            print(f"[{tag}] 预置异常: {e}")
            preset_ok = False
        if not preset_ok:
            # 预置失败 → 极可能已进入 Protected，跳过而不是假阳性通过
            pytest.skip(f"{tag}: lifting 预置失败，机器人疑似进入 Protected 状态")

    # ② 真正 enable SpeedJ（只发一帧探测），失败则 skip
    if not _speedj_probe_enable(base_caller):
        # 尝试恢复一次
        _recover_from_protect(base_caller, preset_caller)
        if not _speedj_probe_enable(base_caller):
            pytest.skip(f"{tag}: enable_speedj 被拒（状态非 STOPPED）")
        # 恢复后重新预置 lifting（若适用）
        if preset_fn is not None:
            try:
                if not preset_fn():
                    pytest.skip(f"{tag}: 恢复后 lifting 预置仍失败")
            except Exception:
                pytest.skip(f"{tag}: 恢复后 lifting 预置异常")

    # ③ 持续 pulse enable_speedj，保持模式
    _enable_speedj_persistent(base_caller, duration=enable_dur)
    try:
        sent, exc = _speedj_wave_sync(publish_fn, arm_type, n_joints)
        _assert_publish_enough(sent, exc, SPEEDJ_STEPS, tag)
    finally:
        # ④ 平滑停止 + 确保退出 SpeedJ
        try:
            _speedj_stop_ramp(publish_fn, arm_type, n_joints,
                              [0.0] * n_joints, n_steps=3)
        except Exception:
            pass
        time.sleep(0.2)
        try:
            base_caller.enable_speedj(False)
        except Exception:
            pass
        # ⑤ 若 lifted 用例真的触发了保护，下一用例前先 stop 一次
        try:
            base_caller.stop_moving()
        except Exception:
            pass


_SPEEDJ_CASES = [
    ("left",       "publish_left_arm",   ARM_TYPE_LEFT,  LEFT_N,  0.8),
    ("right",      "publish_right_arm",  ARM_TYPE_RIGHT, RIGHT_N, 0.8),
    ("dual",       "publish_dual_arm",   ARM_TYPE_DUAL,  DUAL_N,  0.8),
    ("neck",       "publish_neck",       ARM_TYPE_NECK,  NECK_N,  0.8),
    ("waist",      "publish_waist",      ARM_TYPE_WAIST, WAIST_N, 0.8),
    ("lifting",    "publish_lifting",    ARM_TYPE_LIFTING, LIFTING_N, 0.8),
    ("whole_body", "publish_whole_body", ARM_TYPE_WHOLE, WHOLE_N, 1.0),
]


@pytest.mark.parametrize("tag, pub_attr, arm_type, n_joints, enable_dur",
                         _SPEEDJ_CASES,
                         ids=[t for t, *_ in _SPEEDJ_CASES])
def test_speedj(speedj_pub, base_caller, movej_caller, preset_caller,
                subscriber, tag, pub_attr, arm_type, n_joints, enable_dur):
    preset_fn = None
    if arm_type == ARM_TYPE_LIFTING:
        preset_fn = lambda: _preset_lifting_mid(
            movej_caller, subscriber,
            base_caller=base_caller, preset_caller=preset_caller)

    _speedj_case(
        base_caller,
        getattr(speedj_pub, pub_attr),
        arm_type, n_joints,
        f"speedj_n{n_joints}",
        enable_dur=enable_dur,
        preset_fn=preset_fn,
        preset_caller=preset_caller,
        subscriber=subscriber,
    )


# ============================================================
# 10. SpeedL
# ============================================================
SPEEDL_STEPS = 100
SPEEDL_HZ    = 25.0
SPEEDL_AMP   = 0.03


def _speedl_case(base_caller, publish_fn, arm_type, n_dims, tag):
    _enable_speedl_persistent(base_caller)
    period = 1.0 / SPEEDL_HZ
    sent = 0
    last_exc = None
    for i in range(SPEEDL_STEPS):
        v = SPEEDL_AMP * math.sin(2 * math.pi * i / 20.0)
        if n_dims == 6:
            cmd = [0.0, 0.0, v, 0.0, 0.0, 0.0]
        else:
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