#!/root/venv/bin/python3
# --*--utf8--*--
"""
WA1 整机老化
- 保留你原脚本语义：
  - while 内每一轮开头：全身回 Home (dual/lifting/neck/waist)
  - 单关节正负/上下限跑合：完整两方向 + 用“home后采集到的关节姿态”回到初始角 (movej实现)
  - 失败立即返回并让 pytest 失败
- 日志：每个用例入口都用 @configure_logger('_WA1_Aging_Running_in')
"""

import os
import sys
import time
from typing import Optional, List, Dict, Tuple
import pytest
from loguru import logger

project_root = os.path.abspath(os.path.join(os.path.dirname(__file__), "../../.."))
sys.path.append(project_root)

from pylib.common import configure_logger, ReadYaml
from pylib.base import UpperlimbMovejCaller, UpperlimbBaseCaller, UpperlimbPresetCaller, UpperlimbSubscriber


# =======================
# 原脚本工具：读当前关节状态
# =======================
def get_current_positions(scbr) -> Optional[List[float]]:
    recent = scbr.get_recent_joints_state(1)
    if not recent:
        return None
    return list(recent[0]["joints_msg"].position[:22])


def _require_joints_pos(joints_pos: Optional[List[float]]) -> List[float]:
    if joints_pos is None:
        pytest.fail("关节状态获取失败，无法继续执行跑合动作")
    return joints_pos


def full_home(cli_pre: UpperlimbPresetCaller) -> bool:
    if not cli_pre.home_dual():
        logger.error("跑合前双臂回到Home位置失败")
        return False
    if not cli_pre.home_lifting():
        logger.error("跑合前升降回到Home位置失败")
        return False
    if not cli_pre.home_neck():
        logger.error("跑合前头颈回到Home位置失败")
        return False
    if not cli_pre.home_waist():
        logger.error("跑合前腰部回到Home位置失败")
        return False
    return True


def snapshot_after_home(cli_scbr) -> List[float]:
    joints_pos = get_current_positions(cli_scbr)
    _require_joints_pos(joints_pos)
    return joints_pos


# =======================
# 单关节跑合：Neck_Yaw / Neck_Pitch
# 每个函数只执行动作本体，不做 while/home
# =======================
def run_neck_yaw(cli_mj, cli_scbr, JOINTS, home_snapshot: List[float]) -> bool:
    joints_pos = get_current_positions(cli_scbr)
    if joints_pos is None:
        logger.warning("关节状态获取失败，无法继续执行跑合动作")
        return False

    neck_joints = joints_pos[14:16]
    neck_joints_ori = home_snapshot[14:16].copy()

    lower_limit = JOINTS["Neck_Z"][0][0]
    upper_limit = JOINTS["Neck_Z"][0][1]

    neck_joints[0] = lower_limit
    result = cli_mj.movej_neck(
        joints=neck_joints, v=JOINTS["Neck_Z"][1], acc=JOINTS["Neck_Z"][2],
        t=0, is_async=False, arm_type=0
    )
    if not result:
        logger.error("Neck_Yaw 跑合中出错失败")
        return False

    neck_joints[0] = upper_limit
    result = cli_mj.movej_neck(
        joints=neck_joints, v=JOINTS["Neck_Z"][1], acc=JOINTS["Neck_Z"][2],
        t=0, is_async=False, arm_type=0
    )
    if not result:
        logger.error("Neck_Yaw 跑合中出错失败")
        return False

    result = cli_mj.movej_neck(
        joints=neck_joints_ori, v=JOINTS["Neck_Z"][1], acc=JOINTS["Neck_Z"][2],
        t=0, is_async=False, arm_type=0
    )
    if not result:
        logger.error("头颈跑合后回到Home点失败")
        return False

    return True


def run_neck_pitch(cli_mj, cli_scbr, JOINTS, home_snapshot: List[float]) -> bool:
    joints_pos = get_current_positions(cli_scbr)
    if joints_pos is None:
        logger.warning("关节状态获取失败，无法继续执行跑合动作")
        return False

    neck_joints = joints_pos[14:16]
    neck_joints_ori = home_snapshot[14:16].copy()

    lower_limit = JOINTS["Neck_Y"][0][0]
    upper_limit = JOINTS["Neck_Y"][0][1]

    neck_joints[1] = lower_limit
    result = cli_mj.movej_neck(
        joints=neck_joints, v=JOINTS["Neck_Y"][1], acc=JOINTS["Neck_Y"][2],
        t=0, is_async=False, arm_type=0
    )
    if not result:
        logger.error("Neck_Pitch 跑合中出错失败")
        return False

    neck_joints[1] = upper_limit
    result = cli_mj.movej_neck(
        joints=neck_joints, v=JOINTS["Neck_Y"][1], acc=JOINTS["Neck_Y"][2],
        t=0, is_async=False, arm_type=0
    )
    if not result:
        logger.error("Neck_Pitch 跑合中出错失败")
        return False

    result = cli_mj.movej_neck(
        joints=neck_joints_ori, v=JOINTS["Neck_Y"][1], acc=JOINTS["Neck_Y"][2],
        t=0, is_async=False, arm_type=0
    )
    if not result:
        logger.error("头颈跑合后回到Home点失败")
        return False

    return True


# =======================
# 单关节跑合：左臂 Shoulder_Pitch/Roll/Yaw/Elbow_Pitch/Wrist_Yaw/Pitch/Roll
# =======================
def run_left_shoulder_pitch(cli_mj, cli_scbr, JOINTS, home_snapshot: List[float]) -> bool:
    joints_pos = get_current_positions(cli_scbr)
    if joints_pos is None:
        logger.warning("关节状态获取失败，无法继续执行跑合动作")
        return False

    leftarm_joints = joints_pos[0:7]
    leftarm_joints_ori = home_snapshot[0:7].copy()

    lower_limit = JOINTS["Shoulder_Y_L"][0][0]
    upper_limit = JOINTS["Shoulder_Y_L"][0][1]

    leftarm_joints[0] = lower_limit
    result = cli_mj.movej_left(
        joints=leftarm_joints, v=4.0, acc=JOINTS["Shoulder_Y_L"][2],
        t=0, is_async=False, arm_type=0
    )
    if not result:
        logger.error("左臂 Shoulder_Pitch 跑合中出错失败")
        return False

    leftarm_joints[0] = upper_limit
    result = cli_mj.movej_left(
        joints=leftarm_joints, v=4.0, acc=JOINTS["Shoulder_Y_L"][2],
        t=0, is_async=False, arm_type=0
    )
    if not result:
        logger.error("左臂 Shoulder_Pitch 跑合中出错失败")
        return False

    result = cli_mj.movej_left(
        joints=leftarm_joints_ori, v=4.0, acc=JOINTS["Shoulder_Y_L"][2],
        t=0, is_async=False, arm_type=0
    )
    if not result:
        logger.error("左臂跑合后回到Home点失败")
        return False

    return True


def run_left_shoulder_roll(cli_mj, cli_scbr, JOINTS, home_snapshot: List[float]) -> bool:
    joints_pos = get_current_positions(cli_scbr)
    if joints_pos is None:
        logger.warning("关节状态获取失败，无法继续执行跑合动作")
        return False

    leftarm_joints = joints_pos[0:7]
    leftarm_joints_ori = home_snapshot[0:7].copy()

    lower_limit = JOINTS["Shoulder_X_L"][0][0]
    upper_limit = JOINTS["Shoulder_X_L"][0][1]

    # 原脚本：lower 分支注释掉，这里保持不执行，只跑 upper（“不能执行注释掉”规则）
    leftarm_joints[1] = upper_limit
    result = cli_mj.movej_left(
        joints=leftarm_joints,
        v=JOINTS["Shoulder_X_L"][1],
        acc=JOINTS["Shoulder_X_L"][2],
        t=0, is_async=False, arm_type=0
    )
    if not result:
        logger.error("左臂 Shoulder_Roll 跑合中出错失败")
        return False

    result = cli_mj.movej_left(
        joints=leftarm_joints_ori,
        v=JOINTS["Shoulder_X_L"][1],
        acc=JOINTS["Shoulder_X_L"][2],
        t=0, is_async=False, arm_type=0
    )
    if not result:
        logger.error("左臂跑合后回到Home点失败")
        return False

    return True

def run_left_shoulder_yaw(cli_mj, cli_scbr, JOINTS, home_snapshot: List[float]) -> bool:
    joints_pos = get_current_positions(cli_scbr)
    if joints_pos is None:
        logger.warning("关节状态获取失败，无法继续执行跑合动作")
        return False

    leftarm_joints = joints_pos[0:7]
    leftarm_joints_ori = home_snapshot[0:7].copy()

    lower_limit = JOINTS["Shoulder_Z_L"][0][0]
    upper_limit = JOINTS["Shoulder_Z_L"][0][1]

    # 原脚本：lower 分支注释掉，这里保持不执行，只跑 upper
    leftarm_joints[2] = upper_limit
    result = cli_mj.movej_left(
        joints=leftarm_joints,
        v=JOINTS["Shoulder_Z_L"][1],
        acc=JOINTS["Shoulder_Z_L"][2],
        t=0, is_async=False, arm_type=0
    )
    if not result:
        logger.error("左臂 Shoulder_Yaw 跑合中出错失败")
        return False

    result = cli_mj.movej_left(
        joints=leftarm_joints_ori,
        v=JOINTS["Shoulder_Z_L"][1],
        acc=JOINTS["Shoulder_Z_L"][2],
        t=0, is_async=False, arm_type=0
    )
    if not result:
        logger.error("左臂跑合后回到Home点失败")
        return False

    return True


def run_left_elbow_pitch(cli_mj, cli_scbr, JOINTS, home_snapshot: List[float]) -> bool:
    joints_pos = get_current_positions(cli_scbr)
    if joints_pos is None:
        logger.warning("关节状态获取失败，无法继续执行跑合动作")
        return False

    leftarm_joints = joints_pos[0:7]
    leftarm_joints_ori = home_snapshot[0:7].copy()

    lower_limit = JOINTS["Elbow_L"][0][0]
    upper_limit = JOINTS["Elbow_L"][0][1]

    leftarm_joints[3] = lower_limit
    result = cli_mj.movej_left(
        joints=leftarm_joints, v=JOINTS["Elbow_L"][1], acc=JOINTS["Elbow_L"][2],
        t=0, is_async=False, arm_type=0
    )
    if not result:
        logger.error("左臂 Elbow_Pitch 跑合中出错失败")
        return False

    leftarm_joints[3] = upper_limit
    result = cli_mj.movej_left(
        joints=leftarm_joints, v=JOINTS["Elbow_L"][1], acc=JOINTS["Elbow_L"][2],
        t=0, is_async=False, arm_type=0
    )
    if not result:
        logger.error("左臂 Elbow_Pitch 跑合中出错失败")
        return False

    result = cli_mj.movej_left(
        joints=leftarm_joints_ori, v=JOINTS["Elbow_L"][1], acc=JOINTS["Elbow_L"][2],
        t=0, is_async=False, arm_type=0
    )
    if not result:
        logger.error("左臂跑合后回到Home点失败")
        return False

    return True


def run_left_wrist_yaw(cli_mj, cli_scbr, JOINTS, home_snapshot: List[float]) -> bool:
    joints_pos = get_current_positions(cli_scbr)
    if joints_pos is None:
        logger.warning("关节状态获取失败，无法继续执行跑合动作")
        return False

    leftarm_joints = joints_pos[0:7]
    leftarm_joints_ori = home_snapshot[0:7].copy()

    lower_limit = JOINTS["Wrist_Z_L"][0][0]
    upper_limit = JOINTS["Wrist_Z_L"][0][1]

    leftarm_joints[4] = lower_limit
    result = cli_mj.movej_left(
        joints=leftarm_joints, v=4.0, acc=JOINTS["Wrist_Z_L"][2],
        t=0, is_async=False, arm_type=0
    )
    if not result:
        logger.error("左臂 Wrist_Yaw 跑合中出错失败")
        return False

    leftarm_joints[4] = upper_limit
    result = cli_mj.movej_left(
        joints=leftarm_joints, v=4.0, acc=JOINTS["Wrist_Z_L"][2],
        t=0, is_async=False, arm_type=0
    )
    if not result:
        logger.error("左臂 Wrist_Yaw 跑合中出错失败")
        return False

    result = cli_mj.movej_left(
        joints=leftarm_joints_ori, v=4.0, acc=JOINTS["Wrist_Z_L"][2],
        t=0, is_async=False, arm_type=0
    )
    if not result:
        logger.error("左臂跑合后回到Home点失败")
        return False

    return True


def run_left_wrist_pitch(cli_mj, cli_scbr, JOINTS, home_snapshot: List[float]) -> bool:
    joints_pos = get_current_positions(cli_scbr)
    if joints_pos is None:
        logger.warning("关节状态获取失败，无法继续执行跑合动作")
        return False

    leftarm_joints = joints_pos[0:7]
    leftarm_joints_ori = home_snapshot[0:7].copy()

    lower_limit = JOINTS["Wrist_Y_L"][0][0]
    upper_limit = JOINTS["Wrist_Y_L"][0][1]

    leftarm_joints[5] = lower_limit
    result = cli_mj.movej_left(
        joints=leftarm_joints, v=JOINTS["Wrist_Y_L"][1], acc=JOINTS["Wrist_Y_L"][2],
        t=0, is_async=False, arm_type=0
    )
    if not result:
        logger.error("左臂 Wrist_Pitch 跑合中出错失败")
        return False

    leftarm_joints[5] = upper_limit
    result = cli_mj.movej_left(
        joints=leftarm_joints, v=JOINTS["Wrist_Y_L"][1], acc=JOINTS["Wrist_Y_L"][2],
        t=0, is_async=False, arm_type=0
    )
    if not result:
        logger.error("左臂 Wrist_Pitch 跑合中出错失败")
        return False

    result = cli_mj.movej_left(
        joints=leftarm_joints_ori, v=JOINTS["Wrist_Y_L"][1], acc=JOINTS["Wrist_Y_L"][2],
        t=0, is_async=False, arm_type=0
    )
    if not result:
        logger.error("左臂跑合后回到Home点失败")
        return False

    return True


def run_left_wrist_roll(cli_mj, cli_scbr, JOINTS, home_snapshot: List[float]) -> bool:
    joints_pos = get_current_positions(cli_scbr)
    if joints_pos is None:
        logger.warning("关节状态获取失败，无法继续执行跑合动作")
        return False

    leftarm_joints = joints_pos[0:7]
    leftarm_joints_ori = home_snapshot[0:7].copy()

    lower_limit = JOINTS["Wrist_X_L"][0][0]
    upper_limit = JOINTS["Wrist_X_L"][0][1]

    leftarm_joints[6] = lower_limit
    result = cli_mj.movej_left(
        joints=leftarm_joints, v=JOINTS["Wrist_X_L"][1], acc=JOINTS["Wrist_X_L"][2],
        t=0, is_async=False, arm_type=0
    )
    if not result:
        logger.error("左臂 Wrist_Roll 跑合中出错失败")
        return False

    leftarm_joints[6] = upper_limit
    result = cli_mj.movej_left(
        joints=leftarm_joints, v=JOINTS["Wrist_X_L"][1], acc=JOINTS["Wrist_X_L"][2],
        t=0, is_async=False, arm_type=0
    )
    if not result:
        logger.error("左臂 Wrist_Roll 跑合中出错失败")
        return False

    result = cli_mj.movej_left(
        joints=leftarm_joints_ori, v=JOINTS["Wrist_X_L"][1], acc=JOINTS["Wrist_X_L"][2],
        t=0, is_async=False, arm_type=0
    )
    if not result:
        logger.error("左臂跑合后回到Home点失败")
        return False

    return True


# =======================
# 单关节跑合：右臂 Shoulder_Pitch/Roll/Yaw/Elbow_Pitch/Wrist_Yaw/Pitch/Roll
# =======================
def run_right_shoulder_pitch(cli_mj, cli_scbr, JOINTS, home_snapshot: List[float]) -> bool:
    joints_pos = get_current_positions(cli_scbr)
    if joints_pos is None:
        logger.warning("关节状态获取失败，无法继续执行跑合动作")
        return False

    rightarm_joints = joints_pos[7:14]
    rightarm_joints_ori = home_snapshot[7:14].copy()

    lower_limit = JOINTS["Shoulder_Y_R"][0][0]
    upper_limit = JOINTS["Shoulder_Y_R"][0][1]

    rightarm_joints[0] = lower_limit
    result = cli_mj.movej_right(
        joints=rightarm_joints, v=4.0, acc=JOINTS["Shoulder_Y_R"][2],
        t=0, is_async=False, arm_type=0
    )
    if not result:
        logger.error("右臂 Shoulder_Pitch 跑合中出错失败")
        return False

    rightarm_joints[0] = upper_limit
    result = cli_mj.movej_right(
        joints=rightarm_joints, v=4.0, acc=JOINTS["Shoulder_Y_R"][2],
        t=0, is_async=False, arm_type=0
    )
    if not result:
        logger.error("右臂 Shoulder_Pitch 跑合中出错失败")
        return False

    result = cli_mj.movej_right(
        joints=rightarm_joints_ori, v=4.0, acc=JOINTS["Shoulder_Y_R"][2],
        t=0, is_async=False, arm_type=0
    )
    if not result:
        logger.error("右臂跑合后回到Home点失败")
        return False

    return True


def run_right_shoulder_roll(cli_mj, cli_scbr, JOINTS, home_snapshot: List[float]) -> bool:
    joints_pos = get_current_positions(cli_scbr)
    if joints_pos is None:
        logger.warning("关节状态获取失败，无法继续执行跑合动作")
        return False

    rightarm_joints = joints_pos[7:14]
    rightarm_joints_ori = home_snapshot[7:14].copy()

    lower_limit = JOINTS["Shoulder_X_R"][0][0]
    upper_limit = JOINTS["Shoulder_X_R"][0][1]

    # 原脚本：upper 分支注释掉，这里保持不执行，只跑 lower
    rightarm_joints[1] = lower_limit
    result = cli_mj.movej_right(
        joints=rightarm_joints,
        v=JOINTS["Shoulder_X_R"][1],
        acc=JOINTS["Shoulder_X_R"][2],
        t=0, is_async=False, arm_type=0
    )
    if not result:
        logger.error("右臂 Shoulder_Roll 跑合中出错失败")
        return False

    result = cli_mj.movej_right(
        joints=rightarm_joints_ori,
        v=JOINTS["Shoulder_X_R"][1],
        acc=JOINTS["Shoulder_X_R"][2],
        t=0, is_async=False, arm_type=0
    )
    if not result:
        logger.error("右臂跑合后回到Home点失败")
        return False

    return True


def run_right_shoulder_yaw(cli_mj, cli_scbr, JOINTS, home_snapshot: List[float]) -> bool:
    joints_pos = get_current_positions(cli_scbr)
    if joints_pos is None:
        logger.warning("关节状态获取失败，无法继续执行跑合动作")
        return False

    rightarm_joints = joints_pos[7:14]
    rightarm_joints_ori = home_snapshot[7:14].copy()

    lower_limit = JOINTS["Shoulder_Z_R"][0][0]
    upper_limit = JOINTS["Shoulder_Z_R"][0][1]

    # 原脚本：upper 分支注释掉，这里保持不执行，只跑 lower
    rightarm_joints[2] = lower_limit
    result = cli_mj.movej_right(
        joints=rightarm_joints,
        v=JOINTS["Shoulder_Z_R"][1],
        acc=JOINTS["Shoulder_Z_R"][2],
        t=0, is_async=False, arm_type=0
    )
    if not result:
        logger.error("右臂 Shoulder_Roll 跑合中出错失败")
        return False

    result = cli_mj.movej_right(
        joints=rightarm_joints_ori,
        v=JOINTS["Shoulder_Z_R"][1],
        acc=JOINTS["Shoulder_Z_R"][2],
        t=0, is_async=False, arm_type=0
    )
    if not result:
        logger.error("右臂跑合后回到Home点失败")
        return False

    return True


def run_right_elbow_pitch(cli_mj, cli_scbr, JOINTS, home_snapshot: List[float]) -> bool:
    joints_pos = get_current_positions(cli_scbr)
    if joints_pos is None:
        logger.warning("关节状态获取失败，无法继续执行跑合动作")
        return False

    rightarm_joints = joints_pos[7:14]
    rightarm_joints_ori = home_snapshot[7:14].copy()

    lower_limit = JOINTS["Elbow_R"][0][0]
    upper_limit = JOINTS["Elbow_R"][0][1]

    rightarm_joints[3] = lower_limit
    result = cli_mj.movej_right(
        joints=rightarm_joints, v=JOINTS["Elbow_R"][1], acc=JOINTS["Elbow_R"][2],
        t=0, is_async=False, arm_type=0
    )
    if not result:
        logger.error("右臂 Elbow_Pitch 跑合中出错失败")
        return False

    rightarm_joints[3] = upper_limit
    result = cli_mj.movej_right(
        joints=rightarm_joints, v=JOINTS["Elbow_R"][1], acc=JOINTS["Elbow_R"][2],
        t=0, is_async=False, arm_type=0
    )
    if not result:
        logger.error("右臂 Elbow_Pitch 跑合中出错失败")
        return False

    result = cli_mj.movej_right(
        joints=rightarm_joints_ori, v=JOINTS["Elbow_R"][1], acc=JOINTS["Elbow_R"][2],
        t=0, is_async=False, arm_type=0
    )
    if not result:
        logger.error("右臂跑合后回到Home点失败")
        return False

    return True


def run_right_wrist_yaw(cli_mj, cli_scbr, JOINTS, home_snapshot: List[float]) -> bool:
    joints_pos = get_current_positions(cli_scbr)
    if joints_pos is None:
        logger.warning("关节状态获取失败，无法继续执行跑合动作")
        return False

    rightarm_joints = joints_pos[7:14]
    rightarm_joints_ori = home_snapshot[7:14].copy()

    lower_limit = JOINTS["Wrist_Z_R"][0][0]
    upper_limit = JOINTS["Wrist_Z_R"][0][1]

    rightarm_joints[4] = lower_limit
    result = cli_mj.movej_right(
        joints=rightarm_joints, v=4.0, acc=JOINTS["Wrist_Z_R"][2],
        t=0, is_async=False, arm_type=0
    )
    if not result:
        logger.error("右臂 Wrist_Yaw 跑合中出错失败")
        return False

    rightarm_joints[4] = upper_limit
    result = cli_mj.movej_right(
        joints=rightarm_joints, v=4.0, acc=JOINTS["Wrist_Z_R"][2],
        t=0, is_async=False, arm_type=0
    )
    if not result:
        logger.error("右臂 Wrist_Yaw 跑合中出错失败")
        return False

    result = cli_mj.movej_right(
        joints=rightarm_joints_ori, v=4.0, acc=JOINTS["Wrist_Z_R"][2],
        t=0, is_async=False, arm_type=0
    )
    if not result:
        logger.error("右臂跑合后回到Home点失败")
        return False

    return True


def run_right_wrist_pitch(cli_mj, cli_scbr, JOINTS, home_snapshot: List[float]) -> bool:
    joints_pos = get_current_positions(cli_scbr)
    if joints_pos is None:
        logger.warning("关节状态获取失败，无法继续执行跑合动作")
        return False

    rightarm_joints = joints_pos[7:14]
    rightarm_joints_ori = home_snapshot[7:14].copy()

    lower_limit = JOINTS["Wrist_Y_R"][0][0]
    upper_limit = JOINTS["Wrist_Y_R"][0][1]

    rightarm_joints[5] = lower_limit
    result = cli_mj.movej_right(
        joints=rightarm_joints, v=JOINTS["Wrist_Y_R"][1], acc=JOINTS["Wrist_Y_R"][2],
        t=0, is_async=False, arm_type=0
    )
    if not result:
        logger.error("右臂 Wrist_Pitch 跑合中出错失败")
        return False

    rightarm_joints[5] = upper_limit
    result = cli_mj.movej_right(
        joints=rightarm_joints, v=JOINTS["Wrist_Y_R"][1], acc=JOINTS["Wrist_Y_R"][2],
        t=0, is_async=False, arm_type=0
    )
    if not result:
        logger.error("右臂 Wrist_Pitch 跑合中出错失败")
        return False

    result = cli_mj.movej_right(
        joints=rightarm_joints_ori, v=JOINTS["Wrist_Y_R"][1], acc=JOINTS["Wrist_Y_R"][2],
        t=0, is_async=False, arm_type=0
    )
    if not result:
        logger.error("右臂跑合后回到Home点失败")
        return False

    return True


def run_right_wrist_roll(cli_mj, cli_scbr, JOINTS, home_snapshot: List[float]) -> bool:
    joints_pos = get_current_positions(cli_scbr)
    if joints_pos is None:
        logger.warning("关节状态获取失败，无法继续执行跑合动作")
        return False

    rightarm_joints = joints_pos[7:14]
    rightarm_joints_ori = home_snapshot[7:14].copy()

    lower_limit = JOINTS["Wrist_X_R"][0][0]
    upper_limit = JOINTS["Wrist_X_R"][0][1]

    rightarm_joints[6] = lower_limit
    result = cli_mj.movej_right(
        joints=rightarm_joints, v=JOINTS["Wrist_X_R"][1], acc=JOINTS["Wrist_X_R"][2],
        t=0, is_async=False, arm_type=0
    )
    if not result:
        logger.error("右臂 Wrist_Roll 跑合中出错失败")
        return False

    rightarm_joints[6] = upper_limit
    result = cli_mj.movej_right(
        joints=rightarm_joints, v=JOINTS["Wrist_X_R"][1], acc=JOINTS["Wrist_X_R"][2],
        t=0, is_async=False, arm_type=0
    )
    if not result:
        logger.error("右臂 Wrist_Roll 跑合中出错失败")
        return False

    result = cli_mj.movej_right(
        joints=rightarm_joints_ori, v=JOINTS["Wrist_X_R"][1], acc=JOINTS["Wrist_X_R"][2],
        t=0, is_async=False, arm_type=0
    )
    if not result:
        logger.error("右臂跑合后回到Home点失败")
        return False

    return True


# =======================
# 单关节跑合：腰部 Waist_Yaw / Waist_Pitch
# =======================
def run_waist_yaw(cli_mj, cli_scbr, JOINTS, home_snapshot: List[float]) -> bool:
    joints_pos = get_current_positions(cli_scbr)
    if joints_pos is None:
        logger.warning("关节状态获取失败，无法继续执行跑合动作")
        return False

    waist_joints = joints_pos[16:18]
    waist_joints_ori = home_snapshot[16:18].copy()

    lower_limit = JOINTS["Waist_Z"][0][0]
    upper_limit = JOINTS["Waist_Z"][0][1]

    # 原脚本：Yaw 用硬编码 -1.9/3.0
    waist_joints[0] = -1.9
    result = cli_mj.movej_waist(
        joints=waist_joints, v=2.0, acc=JOINTS["Waist_Z"][2],
        t=0, is_async=False, arm_type=0
    )
    if not result:
        logger.error("Waist_Yaw 跑合中出错失败")
        return False

    waist_joints[0] = 3.0
    result = cli_mj.movej_waist(
        joints=waist_joints, v=2.0, acc=JOINTS["Waist_Z"][2],
        t=0, is_async=False, arm_type=0
    )
    if not result:
        logger.error("Waist_Yaw 跑合中出错失败")
        return False

    result = cli_mj.movej_waist(
        joints=waist_joints_ori, v=2.0, acc=JOINTS["Waist_Z"][2],
        t=0, is_async=False, arm_type=0
    )
    if not result:
        logger.error("腰部跑合后回到Home点失败")
        return False

    return True


def run_waist_pitch(cli_mj, cli_scbr, JOINTS, home_snapshot: List[float]) -> bool:
    joints_pos = get_current_positions(cli_scbr)
    if joints_pos is None:
        logger.warning("关节状态获取失败，无法继续执行跑合动作")
        return False

    waist_joints = joints_pos[16:18]
    waist_joints_ori = home_snapshot[16:18].copy()

    lower_limit = JOINTS["Waist_Y"][0][0]
    upper_limit = JOINTS["Waist_Y"][0][1]

    waist_joints[1] = lower_limit
    result = cli_mj.movej_waist(
        joints=waist_joints, v=JOINTS["Waist_Y"][1], acc=JOINTS["Waist_Y"][2],
        t=0, is_async=False, arm_type=0
    )
    if not result:
        logger.error("Waist_Pitch 跑合中出错失败")
        return False

    waist_joints[1] = upper_limit
    result = cli_mj.movej_waist(
        joints=waist_joints, v=JOINTS["Waist_Y"][1], acc=JOINTS["Waist_Y"][2],
        t=0, is_async=False, arm_type=0
    )
    if not result:
        logger.error("Waist_Pitch 跑合中出错失败")
        return False

    result = cli_mj.movej_waist(
        joints=waist_joints_ori, v=JOINTS["Waist_Y"][1], acc=JOINTS["Waist_Y"][2],
        t=0, is_async=False, arm_type=0
    )
    if not result:
        logger.error("腰部跑合后回到Home点失败")
        return False

    return True


# =======================
# pytest fixture：创建 ROS caller/subscriber + 读取 YAML 限位
# =======================
@pytest.fixture(scope="function")
def ros_ctx():
    cli_mj = UpperlimbMovejCaller(rosnode_name="WA1_Aging_Running_in", root_path=project_root)
    cli_be = UpperlimbBaseCaller(rosnode_name="WA1_Aging_Running_in", root_path=project_root)
    cli_pre = UpperlimbPresetCaller(rosnode_name="WA1_Aging_Running_in", root_path=project_root)
    cli_scbr = UpperlimbSubscriber(rosnode_name="WA1_Aging_Running_in", root_path=project_root)

    path_yaml = os.path.abspath(os.path.join(project_root, "config"))
    yaml_reader = ReadYaml(path_yaml)
    joints_info = yaml_reader.read_yaml("wa1_joint_definition.yaml")

    JOINTS: Dict[str, Tuple[List[float], List[float], List[float]]] = {}
    for i in joints_info:
        k, v = next(iter(i.items()))
        JOINTS[k] = (v["pos_limit"], v["vel_limit"], v["acc_limit"])

    cli_scbr.joints_state_start()
    time.sleep(1)

    return {"cli_mj": cli_mj, "cli_be": cli_be, "cli_pre": cli_pre, "cli_scbr": cli_scbr, "JOINTS": JOINTS}


# =======================
# 48h while 调度：每轮 home -> snapshot -> 单关节动作 -> 失败即 pytest.fail
# =======================
DURATION_SECONDS = 172800  # 48h


def _run_joint_aging_loop(ros_ctx, run_fn, label: str):
    cli_mj = ros_ctx["cli_mj"]
    cli_scbr = ros_ctx["cli_scbr"]
    cli_pre = ros_ctx["cli_pre"]
    JOINTS = ros_ctx["JOINTS"]

    time_start = time.time()
    num = 0
    while time.time() - time_start < DURATION_SECONDS:
        num += 1
        logger.info(f"开始整机第{num}次老化跑合（{label}）")

        logger.info("跑合前全身回到Home位置")
        if not full_home(cli_pre):
            pytest.fail(f"{label}：跑合前全身回到Home位置失败")

        home_snapshot = snapshot_after_home(cli_scbr)

        ok = run_fn(cli_mj, cli_scbr, JOINTS, home_snapshot)
        if not ok:
            pytest.fail(f"{label} 跑合失败（立即返回）")

    # while 结束后再做一次全身 home（和你原脚本 while 结束后 return True 前的行为一致）
    if not full_home(cli_pre):
        pytest.fail(f"{label}：while 结束后全身回到Home位置失败")


# =======================
# 下面是：单关节用例（左右区分）
# pytest 运行选择方式（示例）：
#   pytest -q -k "Elbow_Pitch_L"
# 或 marker 方式（可用：scope_joint / joint_name）
# =======================

@configure_logger("_WA1_Aging_Running_in")
@pytest.mark.scope_joint
def test_joint_aging_Neck_Yaw(ros_ctx):
    _run_joint_aging_loop(ros_ctx, run_neck_yaw, "Neck_Yaw")


@configure_logger("_WA1_Aging_Running_in")
@pytest.mark.scope_joint
def test_joint_aging_Neck_Pitch(ros_ctx):
    _run_joint_aging_loop(ros_ctx, run_neck_pitch, "Neck_Pitch")


@configure_logger("_WA1_Aging_Running_in")
@pytest.mark.scope_joint
def test_joint_aging_Shoulder_Pitch_L(ros_ctx):
    _run_joint_aging_loop(ros_ctx, run_left_shoulder_pitch, "Shoulder_Pitch_L")


@configure_logger("_WA1_Aging_Running_in")
@pytest.mark.scope_joint
def test_joint_aging_Shoulder_Roll_L(ros_ctx):
    _run_joint_aging_loop(ros_ctx, run_left_shoulder_roll, "Shoulder_Roll_L")


@configure_logger("_WA1_Aging_Running_in")
@pytest.mark.scope_joint
def test_joint_aging_Shoulder_Yaw_L(ros_ctx):
    _run_joint_aging_loop(ros_ctx, run_left_shoulder_yaw, "Shoulder_Yaw_L")


@configure_logger("_WA1_Aging_Running_in")
@pytest.mark.scope_joint
def test_joint_aging_Elbow_Pitch_L(ros_ctx):
    _run_joint_aging_loop(ros_ctx, run_left_elbow_pitch, "Elbow_Pitch_L")


@configure_logger("_WA1_Aging_Running_in")
@pytest.mark.scope_joint
def test_joint_aging_Wrist_Yaw_L(ros_ctx):
    _run_joint_aging_loop(ros_ctx, run_left_wrist_yaw, "Wrist_Yaw_L")


@configure_logger("_WA1_Aging_Running_in")
@pytest.mark.scope_joint
def test_joint_aging_Wrist_Pitch_L(ros_ctx):
    _run_joint_aging_loop(ros_ctx, run_left_wrist_pitch, "Wrist_Pitch_L")


@configure_logger("_WA1_Aging_Running_in")
@pytest.mark.scope_joint
def test_joint_aging_Wrist_Roll_L(ros_ctx):
    _run_joint_aging_loop(ros_ctx, run_left_wrist_roll, "Wrist_Roll_L")


@configure_logger("_WA1_Aging_Running_in")
@pytest.mark.scope_joint
def test_joint_aging_Shoulder_Pitch_R(ros_ctx):
    _run_joint_aging_loop(ros_ctx, run_right_shoulder_pitch, "Shoulder_Pitch_R")


@configure_logger("_WA1_Aging_Running_in")
@pytest.mark.scope_joint
def test_joint_aging_Shoulder_Roll_R(ros_ctx):
    _run_joint_aging_loop(ros_ctx, run_right_shoulder_roll, "Shoulder_Roll_R")


@configure_logger("_WA1_Aging_Running_in")
@pytest.mark.scope_joint
def test_joint_aging_Shoulder_Yaw_R(ros_ctx):
    _run_joint_aging_loop(ros_ctx, run_right_shoulder_yaw, "Shoulder_Yaw_R")


@configure_logger("_WA1_Aging_Running_in")
@pytest.mark.scope_joint
def test_joint_aging_Elbow_Pitch_R(ros_ctx):
    _run_joint_aging_loop(ros_ctx, run_right_elbow_pitch, "Elbow_Pitch_R")


@configure_logger("_WA1_Aging_Running_in")
@pytest.mark.scope_joint
def test_joint_aging_Wrist_Yaw_R(ros_ctx):
    _run_joint_aging_loop(ros_ctx, run_right_wrist_yaw, "Wrist_Yaw_R")


@configure_logger("_WA1_Aging_Running_in")
@pytest.mark.scope_joint
def test_joint_aging_Wrist_Pitch_R(ros_ctx):
    _run_joint_aging_loop(ros_ctx, run_right_wrist_pitch, "Wrist_Pitch_R")


@configure_logger("_WA1_Aging_Running_in")
@pytest.mark.scope_joint
def test_joint_aging_Wrist_Roll_R(ros_ctx):
    _run_joint_aging_loop(ros_ctx, run_right_wrist_roll, "Wrist_Roll_R")


@configure_logger("_WA1_Aging_Running_in")
@pytest.mark.scope_joint
def test_joint_aging_Waist_Yaw(ros_ctx):
    _run_joint_aging_loop(ros_ctx, run_waist_yaw, "Waist_Yaw")


@configure_logger("_WA1_Aging_Running_in")
@pytest.mark.scope_joint
def test_joint_aging_Waist_Pitch(ros_ctx):
    _run_joint_aging_loop(ros_ctx, run_waist_pitch, "Waist_Pitch")


# =======================
# 头颈部用例
# （每轮 while：全身 home -> snapshot -> Neck_Yaw -> Neck_Pitch -> 左臂7个 -> 右臂7个 -> 腰部2个）
# while 结束后再 home（_run_joint_aging_loop 做不到“串联”，这里单独写）
# =======================
@configure_logger("_WA1_Aging_Running_in")
@pytest.mark.scope_all
def test_system_aging_all(ros_ctx):
    cli_mj = ros_ctx["cli_mj"]
    cli_scbr = ros_ctx["cli_scbr"]
    cli_pre = ros_ctx["cli_pre"]
    JOINTS = ros_ctx["JOINTS"]

    time_start = time.time()
    num = 0
    while time.time() - time_start < DURATION_SECONDS:
        num += 1
        logger.info(f"开始整机第{num}次老化跑合（scope_all）")

        logger.info("跑合前全身回到Home位置")
        if not full_home(cli_pre):
            pytest.fail("scope_all：跑合前全身回到Home位置失败")

        home_snapshot = snapshot_after_home(cli_scbr)

        # --- 头颈 ---
        if not run_neck_yaw(cli_mj, cli_scbr, JOINTS, home_snapshot):
            pytest.fail("scope_all：Neck_Yaw 跑合失败（立即返回）")
        if not run_neck_pitch(cli_mj, cli_scbr, JOINTS, home_snapshot):
            pytest.fail("scope_all：Neck_Pitch 跑合失败（立即返回）")

        # --- 左臂 ---
        if not run_left_shoulder_pitch(cli_mj, cli_scbr, JOINTS, home_snapshot):
            pytest.fail("scope_all：Shoulder_Pitch_L 跑合失败（立即返回）")
        if not run_left_shoulder_roll(cli_mj, cli_scbr, JOINTS, home_snapshot):
            pytest.fail("scope_all：Shoulder_Roll_L 跑合失败（立即返回）")
        if not run_left_shoulder_yaw(cli_mj, cli_scbr, JOINTS, home_snapshot):
            pytest.fail("scope_all：Shoulder_Yaw_L 跑合失败（立即返回）")
        if not run_left_elbow_pitch(cli_mj, cli_scbr, JOINTS, home_snapshot):
            pytest.fail("scope_all：Elbow_Pitch_L 跑合失败（立即返回）")
        if not run_left_wrist_yaw(cli_mj, cli_scbr, JOINTS, home_snapshot):
            pytest.fail("scope_all：Wrist_Yaw_L 跑合失败（立即返回）")
        if not run_left_wrist_pitch(cli_mj, cli_scbr, JOINTS, home_snapshot):
            pytest.fail("scope_all：Wrist_Pitch_L 跑合失败（立即返回）")
        if not run_left_wrist_roll(cli_mj, cli_scbr, JOINTS, home_snapshot):
            pytest.fail("scope_all：Wrist_Roll_L 跑合失败（立即返回）")

        # --- 右臂 ---
        if not run_right_shoulder_pitch(cli_mj, cli_scbr, JOINTS, home_snapshot):
            pytest.fail("scope_all：Shoulder_Pitch_R 跑合失败（立即返回）")
        if not run_right_shoulder_roll(cli_mj, cli_scbr, JOINTS, home_snapshot):
            pytest.fail("scope_all：Shoulder_Roll_R 跑合失败（立即返回）")
        if not run_right_shoulder_yaw(cli_mj, cli_scbr, JOINTS, home_snapshot):
            pytest.fail("scope_all：Shoulder_Yaw_R 跑合失败（立即返回）")
        if not run_right_elbow_pitch(cli_mj, cli_scbr, JOINTS, home_snapshot):
            pytest.fail("scope_all：Elbow_Pitch_R 跑合失败（立即返回）")
        if not run_right_wrist_yaw(cli_mj, cli_scbr, JOINTS, home_snapshot):
            pytest.fail("scope_all：Wrist_Yaw_R 跑合失败（立即返回）")
        if not run_right_wrist_pitch(cli_mj, cli_scbr, JOINTS, home_snapshot):
            pytest.fail("scope_all：Wrist_Pitch_R 跑合失败（立即返回）")
        if not run_right_wrist_roll(cli_mj, cli_scbr, JOINTS, home_snapshot):
            pytest.fail("scope_all：Wrist_Roll_R 跑合失败（立即返回）")

        # --- 腰部 ---
        if not run_waist_yaw(cli_mj, cli_scbr, JOINTS, home_snapshot):
            pytest.fail("scope_all：Waist_Yaw 跑合失败（立即返回）")
        if not run_waist_pitch(cli_mj, cli_scbr, JOINTS, home_snapshot):
            pytest.fail("scope_all：Waist_Pitch 跑合失败（立即返回）")

    if not full_home(cli_pre):
        pytest.fail("scope_all：while 结束后全身回到Home位置失败")


# =======================
# 全身用例：把你原 while 内动作顺序串起来
# （每轮 while：全身 home -> snapshot -> Neck_Yaw -> Neck_Pitch -> 左臂7个 -> 右臂7个 -> 腰部2个）
# while 结束后再 home（_run_joint_aging_loop 做不到“串联”，这里单独写）
# =======================
@configure_logger("_WA1_Aging_Running_in")
@pytest.mark.scope_all
def test_system_aging_all(ros_ctx):
    cli_mj = ros_ctx["cli_mj"]
    cli_scbr = ros_ctx["cli_scbr"]
    cli_pre = ros_ctx["cli_pre"]
    JOINTS = ros_ctx["JOINTS"]

    time_start = time.time()
    num = 0
    while time.time() - time_start < DURATION_SECONDS:
        num += 1
        logger.info(f"开始整机第{num}次老化跑合（scope_all）")

        logger.info("跑合前全身回到Home位置")
        if not full_home(cli_pre):
            pytest.fail("scope_all：跑合前全身回到Home位置失败")

        home_snapshot = snapshot_after_home(cli_scbr)

        # --- 头颈 ---
        if not run_neck_yaw(cli_mj, cli_scbr, JOINTS, home_snapshot):
            pytest.fail("scope_all：Neck_Yaw 跑合失败（立即返回）")
        if not run_neck_pitch(cli_mj, cli_scbr, JOINTS, home_snapshot):
            pytest.fail("scope_all：Neck_Pitch 跑合失败（立即返回）")

        # --- 左臂 ---
        if not run_left_shoulder_pitch(cli_mj, cli_scbr, JOINTS, home_snapshot):
            pytest.fail("scope_all：Shoulder_Pitch_L 跑合失败（立即返回）")
        if not run_left_shoulder_roll(cli_mj, cli_scbr, JOINTS, home_snapshot):
            pytest.fail("scope_all：Shoulder_Roll_L 跑合失败（立即返回）")
        if not run_left_shoulder_yaw(cli_mj, cli_scbr, JOINTS, home_snapshot):
            pytest.fail("scope_all：Shoulder_Yaw_L 跑合失败（立即返回）")
        if not run_left_elbow_pitch(cli_mj, cli_scbr, JOINTS, home_snapshot):
            pytest.fail("scope_all：Elbow_Pitch_L 跑合失败（立即返回）")
        if not run_left_wrist_yaw(cli_mj, cli_scbr, JOINTS, home_snapshot):
            pytest.fail("scope_all：Wrist_Yaw_L 跑合失败（立即返回）")
        if not run_left_wrist_pitch(cli_mj, cli_scbr, JOINTS, home_snapshot):
            pytest.fail("scope_all：Wrist_Pitch_L 跑合失败（立即返回）")
        if not run_left_wrist_roll(cli_mj, cli_scbr, JOINTS, home_snapshot):
            pytest.fail("scope_all：Wrist_Roll_L 跑合失败（立即返回）")

        # --- 右臂 ---
        if not run_right_shoulder_pitch(cli_mj, cli_scbr, JOINTS, home_snapshot):
            pytest.fail("scope_all：Shoulder_Pitch_R 跑合失败（立即返回）")
        if not run_right_shoulder_roll(cli_mj, cli_scbr, JOINTS, home_snapshot):
            pytest.fail("scope_all：Shoulder_Roll_R 跑合失败（立即返回）")
        if not run_right_shoulder_yaw(cli_mj, cli_scbr, JOINTS, home_snapshot):
            pytest.fail("scope_all：Shoulder_Yaw_R 跑合失败（立即返回）")
        if not run_right_elbow_pitch(cli_mj, cli_scbr, JOINTS, home_snapshot):
            pytest.fail("scope_all：Elbow_Pitch_R 跑合失败（立即返回）")
        if not run_right_wrist_yaw(cli_mj, cli_scbr, JOINTS, home_snapshot):
            pytest.fail("scope_all：Wrist_Yaw_R 跑合失败（立即返回）")
        if not run_right_wrist_pitch(cli_mj, cli_scbr, JOINTS, home_snapshot):
            pytest.fail("scope_all：Wrist_Pitch_R 跑合失败（立即返回）")
        if not run_right_wrist_roll(cli_mj, cli_scbr, JOINTS, home_snapshot):
            pytest.fail("scope_all：Wrist_Roll_R 跑合失败（立即返回）")

        # --- 腰部 ---
        if not run_waist_yaw(cli_mj, cli_scbr, JOINTS, home_snapshot):
            pytest.fail("scope_all：Waist_Yaw 跑合失败（立即返回）")
        if not run_waist_pitch(cli_mj, cli_scbr, JOINTS, home_snapshot):
            pytest.fail("scope_all：Waist_Pitch 跑合失败（立即返回）")

    if not full_home(cli_pre):
        pytest.fail("scope_all：while 结束后全身回到Home位置失败")

