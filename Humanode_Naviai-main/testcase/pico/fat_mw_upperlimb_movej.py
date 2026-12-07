#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""NAVIAI 上肢 movej 工厂测试 —— Pico 本机直跑版

与 testcase/{wa1,wa2,u2}/fat/fat_mw_upperlimb_movej.py 的关系：
    动作序列、限位来源、服务名、判定口径全部**逐个动作**对齐
    （WA1=37 步，U2=37 步，WA2=40 步）；
    但不依赖 pylib/（不 import loguru / numpy / scipy / tf），
    因此不需要 docker 镜像，也不需要 catkin_make。

    ⚠️ WA1/U2 与 WA2 的**动作序列不同**，不能共用一份：
       WA1/U2 左臂 7 关节 = [Shoulder_Y, Shoulder_X, Shoulder_Z, Elbow,
                             Wrist_Z, Wrist_Y, Wrist_X]
       WA2    左臂 8 关节 = [Chest_Z, Shoulder_Y, Shoulder_X, Shoulder_Z, Elbow,
                             Wrist_Z, Wrist_Y, Wrist_X]      ← 多了 Chest_Z，整体后移一位
       另外 WA2 有 Chest_Z 测试、腰部是「升降双关节 Pitch_Y_B/Pitch_Y_M」，
       WA1/U2 则是「Waist_Z / Waist_Y + Lifting_Z 升降」。

    ⚠️ **U2 单独算一个口径，但动作序列与 WA1 逐条相同**（官方 `testcase/u2` 与
       `testcase/wa1` 两份脚本除了 rosnode_name 之外字节一致）。区别只在：
         * 配置目录：U2 用 `data/U2_WA1/`（原厂单独提供），WA1 用 `data/WA1/`；
            两者的 joint_definite.yaml 完全相同，movej.yaml 只有
            `running_in_wholebody` 轨迹库不同，fat 用到的 home/origin/test_ori 四点一致。
         * 报告口径：日志与动作表里显示 U2，便于现场区分机型。
       所以 `PLANS['u2']` 直接复用 `plan_wa1()`——两条序列若被改得不一致，
       说明有人动错了地方（`_design/check_fat_plans.py` 会报红）。

    为避免再次出现「用 WA1 的下标去驱动 WA2 的关节」，本脚本**不写死下标**：
    先把 joint_definite.yaml 的 Robot_type.joint_state_order 解析成
    「部位 -> 关节名列表」，每个动作按**关节名**定位下标，下发前再回查一遍。

前置条件（在 Pico 上已验证）：
    source /opt/ros/noetic/setup.bash
    ROS_MASTER_URI 指向大脑；能 import upperlimb.srv.MoveJ

用法：
    python3 fat_mw_upperlimb_movej.py --model WA2 --dry-run      # 只走流程不动机械臂
    python3 fat_mw_upperlimb_movej.py --model WA2 --max-step 3   # 只跑前 3 个动作
    python3 fat_mw_upperlimb_movej.py --model WA2                # 完整跑
    python3 fat_mw_upperlimb_movej.py --model WA2 --list-steps   # 只列动作表，不连 ROS

输出约定（GUI 侧 _parse_movej_action_results 直接复用）：
    [INFO] 3. 动作名                  进度，不计入逐动作列表
    [OK]   3. 动作名                  该动作通过
    [FAIL] 3. 动作名 原因             该动作失败
    Test Result: Pass / Fail         总结判定
    EXIT_CODE=0 / 1                  退出码
"""

import argparse
import os
import sys
import threading
import time
from collections import deque

import rospy
import yaml
from sensor_msgs.msg import JointState
from upperlimb.srv import MoveJ, MoveJRequest


JOINT_TOPIC = '/zj_humanoid/upperlimb/joint_states'
SERVICE_PREFIX = '/zj_humanoid/upperlimb/movej/'

# arm_type(8421 码) -> 服务名后缀
# U2 与 WA1 **完全共用**：同一套 19 关节表、同一组 movej 服务号（全身 31、升降 16）。
SERVICE_NAMES = {
    'wa1': {1: 'left_arm', 2: 'right_arm', 3: 'dual_arm', 4: 'neck',
            8: 'waist', 16: 'lifting', 31: 'whole_body'},
    'u2':  {1: 'left_arm', 2: 'right_arm', 3: 'dual_arm', 4: 'neck',
            8: 'waist', 16: 'lifting', 31: 'whole_body'},
    'wa2': {1: 'left_arm', 2: 'right_arm', 3: 'dual_arm', 4: 'neck',
            8: 'waist', 15: 'whole_body'},
}

# 各动作类别 -> arm_type（WA1/U2 全身是 31，WA2 没有升降所以是 15）
KIND_ARM_TYPE = {
    'wa1': {'dual': 3, 'neck': 4, 'waist': 8, 'lift': 16, 'whole': 31},
    'u2':  {'dual': 3, 'neck': 4, 'waist': 8, 'lift': 16, 'whole': 31},
    'wa2': {'dual': 3, 'neck': 4, 'waist': 8, 'whole': 15},
}

# 口径名 -> 配置目录名。U2 用原厂单独提供的 `data/U2_WA1`（不是 `data/U2`）。
DATA_DIR_NAME = {'wa1': 'WA1', 'wa2': 'WA2', 'u2': 'U2_WA1'}

# 口径名 -> joint_definite.yaml 里 `Robot_type.type` 的合法取值。
# ⚠️ U2 的 yaml 里 type 写的是 **WA1**（原厂文件就是这样），
# 不能拿命令行机型直接跟它比，否则 U2 会被判成「数据目录机型不符」而拒绝执行。
DATA_MODEL = {'wa1': 'wa1', 'wa2': 'wa2', 'u2': 'wa1'}

# 口径名 -> 报告里显示的名字
MODEL_LABEL = {'wa1': 'WA1', 'wa2': 'WA2', 'u2': 'U2'}

# 动作类别 -> 载荷由哪些部位拼成（顺序必须与 movej 服务一致）
KIND_PARTS = {
    'dual': ('left', 'right'),
    'neck': ('neck',),
    'waist': ('waist',),
    'lift': ('lift',),
}

PARTS_ORDER = ('left', 'right', 'neck', 'waist', 'lift')
WHOLE_BODY_ORDER = ('left', 'right', 'neck', 'waist', 'lift')

# 目标点在 movej.yaml 里的取法
TARGET_KEYS = {
    'whole_home': 'home',        # 全身 home（有哪些部位就拼哪些）
    'whole_origin': 'origin',    # 全身 origin
    'arms_home': 'home',         # 只有左右臂
    'roll_ori': 'Shoulder_Roll_test_ori',   # 只有左右臂
    'yaw_ori': 'Shoulder_Yaw_test_ori',     # 只有左右臂
}
TARGET_PART_SCOPES = {
    'whole_home': WHOLE_BODY_ORDER,
    'whole_origin': WHOLE_BODY_ORDER,
    'arms_home': ('left', 'right'),
    'roll_ori': ('left', 'right'),
    'yaw_ori': ('left', 'right'),
}

# 限位侧：0=min，1=max
MIN, MAX = 0, 1

# ⚠️ 顶限位目标的内缩量 [rad]，照抄旧版方法
# `scripts/upper_control/WA2/uplimb_test.py::test_joint_limits`：
#   min_val = limits[jname]['min'] + 0.02
#   max_val = limits[jname]['max'] - 0.02
# 原因：机器人自身软限位（`scripts/upper_control/WA2/data/WA2_URDF.yaml`，标题就是
# 「22 关节软限位配置」）只比算法限位宽 0.0003~0.0012 rad。如果目标直接等于限位值，
# 1.2 mrad 的正常跟踪超调就会踩机器人 POSITION 看门狗并进保护
# （2026-11-18 现场：目标 -2.9140，实测 -2.9152，越软限位 ±2.9147 → 报警，
#  随后的腰部 movej 被拒，表现为第 26 步 0/1 失败）。
LIMIT_MARGIN = 0.02

# 全表统一的速度/加速度。
# 2026-11-23 现场要求：上肢测试**各个关节**（含腰部、升降、全身回原点）统一 1.0 / 5.0。
# 原表是逐条照抄 pytest 旧版的（手臂 3.0/20.0、Home 2.0/10.0、腰部 0.2/0.1），
# 改为单点常量后，以后调速度只改这一行，不用在 77 条动作里找。
DEFAULT_V, DEFAULT_ACC = 1.0, 5.0

# 腰部（Waist_Z / Waist_Y、WA2 升降双关节、WA1 的 Lifting_Z）。
# 2026-11-18 现场保护事故：当时「全身 movej 至 Origin 点」下发 v=1.0/acc=10.0，
# 腰部要从 +3.088 一次拉回 0，跟踪超调踩 POSITION 看门狗 → 保护 → 后续 movej 全被拒。
# 2026-11-23 上午按要求统一成 1.0/5.0 后，**现场再次出现同一处保护**，
# 故腰部单独压到 0.5/1.0：速度减半、加速度按默认值的 1/5。
# 手臂/头颈仍保持 DEFAULT_V/DEFAULT_ACC。
# 2026-12-07 现场明确：要压的是**升降**（Lifting_Z），腰部保持 0.5 不动 —— 别再把这两层合到一起。
# 再要调速只改这一行；不要再把腰部跟 DEFAULT 合回去。
WAIST_V, WAIST_ACC = 0.5, 1.0

# 腰部测完极值后「回原点 / 回 Home」的**全身**动作速度。
# 这些步骤要把腰部从 +2.37 / ±2.04 / +3.088 一次性拉回 0，是整个计划里行程最大的腰部运动
# （两次事故都出在这一步）。整条 movej 只能给一个速度，所以手臂跟着一起降到 0.5/1.0。
WAIST_RETURN_V, WAIST_RETURN_ACC = WAIST_V, WAIST_ACC

# 升降（**只有 WA1 / U2 有**：Lifting_Z，行程 0.000~0.234 rad）。
# 2026-12-04 现场：WA1/U2 从第 35 步开始进保护，WA2 同一步没问题。原因不是「WA1 腰更快」
# ——三机型腰部数字早就统一成 0.5/1.0 了，而是 **升降的 vel_limit 只有 0.5 rad/s**：
#   `data/WA1/joint_definite.yaml`: Lifting_Z vel_limit=0.5 / acc_limit=10，
#     而手臂 5.0、腰部（Waist_Z/Waist_Y）2.5、WA2 的腰部四轴也全是 2.5。
#   于是同样下发 0.5：手臂=额定 20%、腰部=20%，**升降=100%（跑满额定）**，
#   电机侧就是 `0x8480 速度跟踪误差超限` / `0x2220 过流` / `0x5200 最大速度限制` 一类保护。
#   WA2 没有升降轴（腰部是 Pitch_Y_B/Pitch_Y_M 双关节，limit 2.5），所以永远踩不到这条。
# 取值照抄原厂 WA1 脚本自己用的那一档：`Lifting_Z 正限位` 与「全身回 origin」都是 **0.1**，
# 只有**空载下行**的负限位是 0.5。本表三个会真正带动升降的步骤统一按 **0.05 / 0.5** 走：
#   #35 负限位（0.0035→0.020）、#36 正限位（0.020→0.214）、#37 全身 origin（0.214→0.0035）。
# 2026-12-07 现场再压一档：0.1 → **0.05**（额定 0.5 的 10%，与腰部 0.5/2.5 同一比例）。
# ⚠️ 除这三步以外的全身动作**不跟着降**：那些步骤升降本来就停在 home，降了只会让手臂陪跑。
LIFT_V, LIFT_ACC = 0.05, 0.5


# ────────────────────────────── 动作表 ──────────────────────────────
# 每一步：
#   name      日志/报告里的动作名（GUI 用它做逐动作 key）
#   kind      dual / neck / waist / lift / whole
#   v / acc   速度、加速度（逐条照抄原脚本）
#   target    固定目标点（movej.yaml 里的组合），与 limits 二选一
#   limits    [(关节名, MIN/MAX), ...]，其余关节取当前实测值
#   sleep     动作完成后额外等待（秒）

def plan_wa1():
    """WA1：37 个动作，逐条对齐 testcase/wa1/fat/fat_mw_upperlimb_movej.py
    （**U2 共用这一份**，见 `plan_u2()`）

    动作名照抄原脚本（含它自身的笔误，如 #9 写成 Shoulder_Y 而实际驱动 Shoulder_Z、
    #12/#13 写成 Elbow_Y）。故意不改：两种执行位置产出的报告要能按名字合并。
    """
    home = dict(kind='whole', target='whole_home', name='全身 movej 至 Home 点')
    home2 = dict(kind='whole', target='whole_home', name='全身 movej 至Home点')
    return [
        dict(home, v=DEFAULT_V, acc=DEFAULT_ACC),                                        # 1
        dict(kind='dual', name='Shoulder_Y 双臂 movej 至负限位',            # 2
             limits=[('Shoulder_Y_L', MIN), ('Shoulder_Y_R', MIN)], v=DEFAULT_V, acc=DEFAULT_ACC),
        dict(kind='dual', name='Shoulder_Y 双臂 movej 至正限位',            # 3
             limits=[('Shoulder_Y_L', MAX), ('Shoulder_Y_R', MAX)], v=DEFAULT_V, acc=DEFAULT_ACC),
        dict(kind='dual', target='roll_ori', name='双臂 movej 至肩部 Roll 测试起点',
             v=DEFAULT_V, acc=DEFAULT_ACC),                                              # 4
        dict(kind='dual', name='Shoulder_X 双臂 movej 至负限位',            # 5
             limits=[('Shoulder_X_L', MIN), ('Shoulder_X_R', MIN)], v=DEFAULT_V, acc=DEFAULT_ACC),
        dict(kind='dual', name='Shoulder_X 双臂 movej 至正限位',            # 6
             limits=[('Shoulder_X_L', MAX), ('Shoulder_X_R', MAX)], v=DEFAULT_V, acc=DEFAULT_ACC),
        dict(kind='dual', target='yaw_ori', name='双臂 movej 至肩部 Yaw 测试起点',
             v=DEFAULT_V, acc=DEFAULT_ACC),                                              # 7
        dict(kind='dual', name='Shoulder_Z 左臂 movej 至正限位，右臂 movej 至负限位',  # 8
             limits=[('Shoulder_Z_L', MAX), ('Shoulder_Z_R', MIN)], v=DEFAULT_V, acc=DEFAULT_ACC),
        dict(kind='dual', name='Shoulder_Y 双臂 movej 至正限位',            # 9（原脚本笔误）
             limits=[('Shoulder_Z_L', MIN), ('Shoulder_Z_R', MAX)], v=DEFAULT_V, acc=DEFAULT_ACC),
        dict(kind='dual', target='yaw_ori', name='双臂 movej 至肩部 Yaw 测试起点',
             v=DEFAULT_V, acc=DEFAULT_ACC),                                              # 10
        dict(home, v=DEFAULT_V, acc=DEFAULT_ACC),                                        # 11
        dict(kind='dual', name='Elbow_Y 双臂 movej 至负限位',               # 12
             limits=[('Elbow_L', MIN), ('Elbow_R', MIN)], v=DEFAULT_V, acc=DEFAULT_ACC),
        dict(kind='dual', name='Elbow_Y 双臂 movej 至正限位',               # 13
             limits=[('Elbow_L', MAX), ('Elbow_R', MAX)], v=DEFAULT_V, acc=DEFAULT_ACC),
        dict(home, v=DEFAULT_V, acc=DEFAULT_ACC),                                        # 14
        dict(kind='dual', name='Wrist_X 双臂 movej 至负限位',               # 15
             limits=[('Wrist_X_L', MIN), ('Wrist_X_R', MIN)], v=DEFAULT_V, acc=DEFAULT_ACC),
        dict(kind='dual', name='Wrist_X 双臂 movej 至正限位',               # 16
             limits=[('Wrist_X_L', MAX), ('Wrist_X_R', MAX)], v=DEFAULT_V, acc=DEFAULT_ACC),
        dict(home, v=DEFAULT_V, acc=DEFAULT_ACC),                                        # 17
        dict(kind='dual', name='Wrist_Y 双臂 movej 至负限位',               # 18
             limits=[('Wrist_Y_L', MIN), ('Wrist_Y_R', MIN)], v=DEFAULT_V, acc=DEFAULT_ACC),
        dict(kind='dual', name='Wrist_Y 双臂 movej 至正限位',               # 19
             limits=[('Wrist_Y_L', MAX), ('Wrist_Y_R', MAX)], v=DEFAULT_V, acc=DEFAULT_ACC),
        dict(home, v=DEFAULT_V, acc=DEFAULT_ACC),                                        # 20
        dict(kind='dual', name='Wrist_Z 双臂 movej 至负限位',               # 21
             limits=[('Wrist_Z_L', MIN), ('Wrist_Z_R', MIN)], v=DEFAULT_V, acc=DEFAULT_ACC),
        dict(kind='dual', name='Wrist_Z 双臂 movej 至正限位',               # 22
             limits=[('Wrist_Z_L', MAX), ('Wrist_Z_R', MAX)], v=DEFAULT_V, acc=DEFAULT_ACC),
        dict(home, v=DEFAULT_V, acc=DEFAULT_ACC),                                        # 23
        dict(kind='neck', name='Neck_Z 头颈 movej 至负限位',                # 24
             limits=[('Neck_Z', MIN)], v=DEFAULT_V, acc=DEFAULT_ACC),
        dict(kind='neck', name='Neck_Z 头颈 movej 至正限位',                # 25
             limits=[('Neck_Z', MAX)], v=DEFAULT_V, acc=DEFAULT_ACC),
        dict(home2, v=DEFAULT_V, acc=DEFAULT_ACC),                                       # 26
        dict(kind='neck', name='Neck_Y 头颈 movej 至负限位',                # 27
             limits=[('Neck_Y', MIN)], v=DEFAULT_V, acc=DEFAULT_ACC),
        dict(kind='neck', name='Neck_Y 头颈 movej 至正限位',                # 28
             limits=[('Neck_Y', MAX)], v=DEFAULT_V, acc=DEFAULT_ACC),
        dict(home, v=DEFAULT_V, acc=DEFAULT_ACC),                                        # 29
        dict(kind='waist', name='Waist_Z 腰部 movej 至负限位',              # 30
             limits=[('Waist_Z', MIN)], v=WAIST_V, acc=WAIST_ACC),
        # 原脚本此处「Waist_Z 正限位」整段被注释掉，故这里也跳过
        dict(home, v=WAIST_RETURN_V, acc=WAIST_RETURN_ACC),                  # 31
        dict(kind='waist', name='Waist_Y 腰部 movej 至负限位',              # 32
             limits=[('Waist_Y', MIN)], v=WAIST_V, acc=WAIST_ACC),
        dict(kind='waist', name='Waist_Y 腰部 movej 至正限位',              # 33
             limits=[('Waist_Y', MAX)], v=WAIST_V, acc=WAIST_ACC),
        dict(home, v=WAIST_RETURN_V, acc=WAIST_RETURN_ACC),                  # 34
        dict(kind='lift', name='Lifting_Z 腰部 movej 至负限位',             # 35
             limits=[('Lifting_Z', MIN)], v=LIFT_V, acc=LIFT_ACC, sleep=1.0),
        dict(kind='lift', name='Lifting_Z 腰部 movej 至正限位',             # 36
             limits=[('Lifting_Z', MAX)], v=LIFT_V, acc=LIFT_ACC, sleep=3.0),
        # 上一步刚把 Lifting_Z 推到正限位，这一步要把它拉回 0 —— 与腰部极值回位同性质，
        # 必须用升降速度（原来误用 DEFAULT 1.0/5.0，是 2026-11-23 保护的可疑来源之一；
        # 2026-12-04 又发现跟着腰部 0.5 走也不行：0.5 就是升降的额定上限）。
        dict(kind='whole', target='whole_origin', name='全身 movej 至 origin 点',
             v=LIFT_V, acc=LIFT_ACC),                                                   # 37
    ]


def plan_wa2():
    """WA2：40 个动作，逐条对齐 testcase/wa2/fat/fat_mw_upperlimb_movej.py

    与 WA1 的差别不是「换个关节表就行」：WA2 有 Chest_Z（左臂 8 关节，整体后移一位）、
    腰部是「升降双关节 Pitch_Y_B / Pitch_Y_M」，且**没有升降关节**；
    WA1 则是 7 关节臂 + Waist_Z/Waist_Y + Lifting_Z。
    动作名同样照抄原脚本（含 #3 写成 Shoulder_Y 而实际驱动 Chest_Z 的笔误）。
    """
    home = dict(kind='whole', target='whole_home', name='全身movej至Home点')
    arms_home = dict(kind='dual', target='arms_home', name='双臂 movej 至 Home 点')
    origin = dict(kind='whole', target='whole_origin', name='全身 movej 至 Origin 点')
    return [
        dict(home, v=DEFAULT_V, acc=DEFAULT_ACC),                                        # 1
        dict(kind='dual', name='Chest_Z_L movej 至负限位',                  # 2
             limits=[('Chest_Z_L', MIN), ('Chest_Z_R', MIN)], v=DEFAULT_V, acc=DEFAULT_ACC),
        dict(kind='dual', name='Shoulder_Y 双臂 movej 至正限位',            # 3（原脚本笔误）
             limits=[('Chest_Z_L', MAX), ('Chest_Z_R', MAX)], v=DEFAULT_V, acc=DEFAULT_ACC),
        dict(arms_home, v=DEFAULT_V, acc=DEFAULT_ACC),                                   # 4
        dict(kind='dual', name='Shoulder_Y 双臂 movej 至负限位',            # 5
             limits=[('Shoulder_Y_L', MIN), ('Shoulder_Y_R', MIN)], v=DEFAULT_V, acc=DEFAULT_ACC),
        dict(kind='dual', name='Shoulder_Y 双臂 movej 至正限位',            # 6
             limits=[('Shoulder_Y_L', MAX), ('Shoulder_Y_R', MAX)], v=DEFAULT_V, acc=DEFAULT_ACC),
        dict(kind='dual', target='roll_ori', name='双臂 movej 至肩部 Roll 测试起点',
             v=DEFAULT_V, acc=DEFAULT_ACC),                                              # 7
        dict(kind='dual', name='Shoulder_X 双臂 movej 至负限位',            # 8
             limits=[('Shoulder_X_L', MIN), ('Shoulder_X_R', MIN)], v=DEFAULT_V, acc=DEFAULT_ACC),
        dict(kind='dual', name='Shoulder_X 双臂 movej 至正限位',            # 9
             limits=[('Shoulder_X_L', MAX), ('Shoulder_X_R', MAX)], v=DEFAULT_V, acc=DEFAULT_ACC),
        dict(kind='dual', target='yaw_ori', name='双臂 movej 至 Shoulder_Z 测试起点',
             v=DEFAULT_V, acc=DEFAULT_ACC),                                              # 10
        dict(kind='dual', name='Shoulder_Z 双臂 movej 至负限位',            # 11
             limits=[('Shoulder_Z_L', MIN), ('Shoulder_Z_R', MIN)], v=DEFAULT_V, acc=DEFAULT_ACC),
        dict(kind='dual', name='Shoulder_Z 双臂 movej 至正限位',            # 12
             limits=[('Shoulder_Z_L', MAX), ('Shoulder_Z_R', MAX)], v=DEFAULT_V, acc=DEFAULT_ACC),
        dict(arms_home, v=DEFAULT_V, acc=DEFAULT_ACC),                                   # 13
        dict(kind='dual', name='Elbow_Y 双臂 movej 至负限位',               # 14
             limits=[('Elbow_L', MIN), ('Elbow_R', MIN)], v=DEFAULT_V, acc=DEFAULT_ACC),
        dict(kind='dual', name='Elbow_Y 双臂 movej 至正限位',               # 15
             limits=[('Elbow_L', MAX), ('Elbow_R', MAX)], v=DEFAULT_V, acc=DEFAULT_ACC),
        dict(arms_home, v=DEFAULT_V, acc=DEFAULT_ACC),                                   # 16
        dict(kind='dual', name='Wrist_X 双臂 movej 至负限位',               # 17
             limits=[('Wrist_X_L', MIN), ('Wrist_X_R', MIN)], v=DEFAULT_V, acc=DEFAULT_ACC),
        dict(kind='dual', name='Wrist_X 双臂 movej 至正限位',               # 18
             limits=[('Wrist_X_L', MAX), ('Wrist_X_R', MAX)], v=DEFAULT_V, acc=DEFAULT_ACC),
        dict(arms_home, v=DEFAULT_V, acc=DEFAULT_ACC),                                   # 19
        dict(kind='dual', name='Wrist_Y 左臂 movej 至负限位, 右臂 movej 至正限位',
             limits=[('Wrist_Y_L', MIN), ('Wrist_Y_R', MAX)], v=DEFAULT_V, acc=DEFAULT_ACC),   # 20
        dict(kind='dual', name='Wrist_Y 左臂 movej 至正限位, 右臂 movej 至负限位',
             limits=[('Wrist_Y_L', MAX), ('Wrist_Y_R', MIN)], v=DEFAULT_V, acc=DEFAULT_ACC),   # 21
        dict(arms_home, v=DEFAULT_V, acc=DEFAULT_ACC),                                   # 22
        dict(kind='dual', name='Wrist_Z 双臂 movej 至负限位',               # 23
             limits=[('Wrist_Z_L', MIN), ('Wrist_Z_R', MIN)], v=DEFAULT_V, acc=DEFAULT_ACC),
        dict(kind='dual', name='Wrist_Z 双臂 movej 至正限位',               # 24
             limits=[('Wrist_Z_L', MAX), ('Wrist_Z_R', MAX)], v=DEFAULT_V, acc=DEFAULT_ACC),
        dict(arms_home, v=DEFAULT_V, acc=DEFAULT_ACC),                                   # 25
        dict(kind='waist', name='Waist 升降双关节 底部 movej 至正限位, 中部 movej 至负限位',
             limits=[('Pitch_Y_B', MAX), ('Pitch_Y_M', MIN)], v=WAIST_V, acc=WAIST_ACC),   # 26
        dict(kind='waist', name='Waist 升降双关节 底部 movej 至负限位, 中部 movej 至正限位',
             limits=[('Pitch_Y_B', MIN), ('Pitch_Y_M', MAX)], v=WAIST_V, acc=WAIST_ACC),   # 27
        dict(origin, v=WAIST_RETURN_V, acc=WAIST_RETURN_ACC),               # 28
        dict(kind='waist', name='Waist_Z movej 至负限位',                   # 29
             limits=[('Waist_Z', MIN)], v=WAIST_V, acc=WAIST_ACC),
        dict(kind='waist', name='Waist_Z movej 至正限位',                   # 30
             limits=[('Waist_Z', MAX)], v=WAIST_V, acc=WAIST_ACC),
        dict(origin, v=WAIST_RETURN_V, acc=WAIST_RETURN_ACC),               # 31
        dict(kind='waist', name='Waist_Y movej 至负限位',                   # 32
             limits=[('Waist_Y', MIN)], v=WAIST_V, acc=WAIST_ACC),
        dict(kind='waist', name='Waist_Y movej 至正限位',                   # 33
             limits=[('Waist_Y', MAX)], v=WAIST_V, acc=WAIST_ACC),
        dict(origin, v=WAIST_RETURN_V, acc=WAIST_RETURN_ACC),               # 34
        dict(kind='neck', name='Neck_Z movej 至负限位',                     # 35
             limits=[('Neck_Z', MIN)], v=DEFAULT_V, acc=DEFAULT_ACC),
        dict(kind='neck', name='Neck_Z movej 至正限位',                     # 36
             limits=[('Neck_Z', MAX)], v=DEFAULT_V, acc=DEFAULT_ACC),
        dict(origin, v=DEFAULT_V, acc=DEFAULT_ACC),                                      # 37
        dict(kind='neck', name='Neck_Y movej 至负限位',                     # 38
             limits=[('Neck_Y', MIN)], v=DEFAULT_V, acc=DEFAULT_ACC),
        dict(kind='neck', name='Neck_Y movej 至正限位',                     # 39
             limits=[('Neck_Y', MAX)], v=DEFAULT_V, acc=DEFAULT_ACC),
        dict(origin, v=DEFAULT_V, acc=DEFAULT_ACC),                                      # 40
    ]


def plan_u2():
    """U2：37 个动作，与 WA1 **逐条相同**（官方 `testcase/u2` 与 `testcase/wa1` 同为 456 行，
    除 rosnode_name 外字节一致）。

    原厂把 U2 单独放了一个目录、单独给了 `data/U2_WA1`，所以这里也单列一个口径；
    但动作序列/限位/服务号与 WA1 完全一致，直接复用 `plan_wa1()`。
    **不要**为了「看起来像两套」而复制粘贴一份 —— 两份一旦漂移，
    U2 就会跑出与 WA1 不同的动作，而原厂并没有这个区别。
    """
    return plan_wa1()


PLANS = {'wa1': plan_wa1, 'wa2': plan_wa2, 'u2': plan_u2}


class StopRequested(Exception):
    """达到 --max-step 上限"""


def log_info(text):
    print('[INFO] ' + text, flush=True)


def log_warn(text):
    print('[WARN] ' + text, flush=True)


def log_ok(text):
    print('[OK] ' + text, flush=True)


def log_fail(text):
    print('[FAIL] ' + text, flush=True)


# ──────────────────────── 双手手势（动作前先握拳） ────────────────────────

HAND_GESTURE_SRV = '/zj_humanoid/hand/gesture_switch/dual'
# 握拳。原版两手张开跑上肢动作时，两掌摆到身前会互相擦碰，所以动作一开始就把手合上。
# 服务定义形如 `string[] gesture_name`（顺序为 左, 右），与现场命令
# `rosservice call /zj_humanoid/hand/gesture_switch/dual "gesture_name: ['ROCK','ROCK']"` 等价。
HAND_GESTURE_FIST = 'ROCK'


def close_hands(timeout=5.0):
    """双手切握拳。**失败只告警、不抛异常**：手势节点没起来不能把整轮测试堵死。"""
    try:
        import rosservice
        import roslib.message
        if HAND_GESTURE_SRV not in rosservice.get_service_list():
            log_warn('未找到 %s，跳过「双手握拳」（动作期间请留意两手会不会擦碰）' % HAND_GESTURE_SRV)
            return False
        type_str = rosservice.get_service_type(HAND_GESTURE_SRV)
        srv_cls = roslib.message.get_service_class(type_str) if type_str else None
        if srv_cls is None:
            log_warn('无法解析 %s 的服务类型（%s），跳过握拳' % (HAND_GESTURE_SRV, type_str))
            return False
        rospy.wait_for_service(HAND_GESTURE_SRV, timeout=timeout)
        request = srv_cls._request_class()
        request.gesture_name = [HAND_GESTURE_FIST, HAND_GESTURE_FIST]
        rospy.ServiceProxy(HAND_GESTURE_SRV, srv_cls)(request)
        # ⚠️ 这里只能用 [INFO]：GUI 的逐动作汇总用 `\[OK\].+` 抓行，
        # 打 [OK] 会凭空多出一条「双手已握拳」的假动作。文案里也避开「成功/失败」二字
        # ——`(.+?)\s+失败` 那条正则同样会把告警算成一个失败动作。
        log_info('双手已握拳（%s），开始上肢动作' % HAND_GESTURE_FIST)
        return True
    except Exception as exc:  # noqa: BLE001 —— 握拳只是保险，任何异常都不该中断测试
        log_warn('双手握拳未生效（继续执行）: %s' % exc)
        return False


# ──────────────────────── 关节布局（名字 -> 下标） ────────────────────────

def part_of(joint_name):
    """按关节名判断属于哪个部位。右臂先判（_R 结尾），再判左臂。"""
    if joint_name.endswith('_R'):
        return 'right'
    if joint_name.endswith('_L'):
        return 'left'
    if joint_name.startswith('Neck'):
        return 'neck'
    if joint_name.startswith('Lifting'):
        return 'lift'
    return 'waist'


def build_layout(order):
    """joint_state_order -> ({部位: [关节名...]}, {部位: (start, end)})

    同时校验三点，任何一条不满足都直接报错而不是带着错位的下标去驱动机械臂：
      1. 每个部位内部连续（不能左右臂交错）
      2. 部位顺序必须是 left -> right -> neck -> waist -> lift
      3. 所有关节名都认得（不会落到 waist 兜底而实际是别的部位）
    """
    layout = {}
    for name in order:
        layout.setdefault(part_of(name), []).append(name)

    spans = {}
    offset = 0
    seen = []
    for part in PARTS_ORDER:
        if part not in layout:
            continue
        # 连续性：该部位在 order 里必须是连续的一段
        indexes = [i for i, n in enumerate(order) if n in layout[part]]
        if indexes and indexes[-1] - indexes[0] + 1 != len(indexes):
            raise ValueError('关节表里 %s 部位不连续: %s' % (part, layout[part]))
        spans[part] = (offset, offset + len(layout[part]))
        offset += len(layout[part])
        seen += layout[part]

    if offset != len(order):
        raise ValueError('关节表有未归类项: %d 个关节只归了 %d 个'
                         % (len(order), offset))
    if seen != list(order):
        raise ValueError('关节表部位顺序异常（应为 left/right/neck/waist/lift）：%s'
                         % list(order))
    return layout, spans


class JointStateCache(object):
    """缓存 /zj_humanoid/upperlimb/joint_states 最新若干帧

    除了「最新帧」，还带一个自增序号：判定到位之前必须**等到序号变新的那一帧**，
    否则读到的是下发 movej 之前就缓存住的老数据。2026-11-27 现场就是这个坑 ——
    `Shoulder_Y_L 实际=-0.2280 目标=-0.2500 误差=0.0220` 看着像机械臂没走到位，
    实际是拿到了一帧运动过程中的旧关节值（只差 2 mrad 就过线，非常像）。
    """

    def __init__(self, keep=30):
        self._frames = deque(maxlen=keep)
        self._lock = threading.Lock()
        self._seq = 0
        self._sub = rospy.Subscriber(JOINT_TOPIC, JointState, self._on_msg,
                                     queue_size=10)

    def _on_msg(self, msg):
        try:
            positions = list(msg.position)
        except Exception:
            return
        with self._lock:
            self._frames.append(positions)
            self._seq += 1

    def seq(self):
        """当前已收到的帧数（用来判断「这一帧是不是新的」）。"""
        with self._lock:
            return self._seq

    def latest(self, timeout=5.0, after=None):
        """取最新一帧；给了 after 就等到序号 > after 的帧（最多等 timeout 秒）。"""
        deadline = time.time() + timeout
        while time.time() < deadline:
            if rospy.is_shutdown():
                return None
            with self._lock:
                if self._frames and (after is None or self._seq > after):
                    return list(self._frames[-1])
            time.sleep(0.02)
        return None

    def unregister(self):
        try:
            self._sub.unregister()
        except Exception:
            pass


class MoveJRobot(object):
    """movej 服务封装：按 arm_type 分发，并按部位取实测关节角"""

    def __init__(self, model, order):
        self.model = model
        self.layout, self.spans = build_layout(order)
        self.arm_types = KIND_ARM_TYPE[model]
        self._proxies = {}
        self.cache = JointStateCache()

    # ---- 布局查询 ----
    def part_names(self, part):
        return list(self.layout.get(part) or [])

    def index_of(self, part, joint_name):
        names = self.layout.get(part) or []
        if joint_name not in names:
            raise KeyError('%s 不在 %s 部位（%s 只有: %s）'
                           % (joint_name, part, self.model.upper(),
                              ', '.join(names) or '空'))
        return names.index(joint_name)

    def names_for(self, arm_type):
        for kind, code in self.arm_types.items():
            if code != arm_type:
                continue
            if kind == 'whole':
                names = []
                for part in WHOLE_BODY_ORDER:
                    names += self.part_names(part)
                return names
            names = []
            for part in KIND_PARTS[kind]:
                names += self.part_names(part)
            return names
        return []

    # ---- 服务 ----
    def _proxy(self, arm_type):
        if arm_type in self._proxies:
            return self._proxies[arm_type]
        suffix = SERVICE_NAMES[self.model].get(arm_type)
        if not suffix:
            raise ValueError('arm_type %s 在当前机型下没有对应服务' % arm_type)
        name = SERVICE_PREFIX + suffix
        rospy.wait_for_service(name, timeout=5.0)
        proxy = rospy.ServiceProxy(name, MoveJ)
        self._proxies[arm_type] = proxy
        return proxy

    def current(self, timeout=5.0, after=None):
        """按部位切分关节角。after 非空时只接受序号更新的新帧（见 JointStateCache）。"""
        positions = self.cache.latest(timeout, after=after)
        if positions is None:
            return None
        result = {}
        for part, (start, end) in self.spans.items():
            if len(positions) < end:
                log_warn('关节状态维度不足: 拿到 %d 维，部位 %s 需要 %d 维'
                         % (len(positions), part, end))
                return None
            result[part] = positions[start:end]
        return result

    def movej(self, arm_type, joints, v, acc, t=0.0):
        proxy = self._proxy(arm_type)
        request = MoveJRequest()
        request.joints = [float(x) for x in joints]
        request.v = float(v)
        request.acc = float(acc)
        request.t = float(t)
        request.is_async = False
        request.arm_type = int(arm_type)
        return proxy(request)

    def close(self):
        self.cache.unregister()


class Runner(object):
    """动作调度 + 判定 + 日志"""

    def __init__(self, robot, definition, vectors, tolerance=0.02,
                 check_delay=0.5, dry_run=False, max_step=0, lenient=False,
                 limit_margin=LIMIT_MARGIN):
        self.robot = robot
        self.definition = definition
        self.vectors = vectors
        self.tolerance = tolerance
        self.check_delay = check_delay
        self.dry_run = dry_run
        self.max_step = max_step
        self.lenient = lenient
        self.limit_margin = max(0.0, float(limit_margin))
        self.step = 0
        self.failures = 0
        self.warned = 0
        self.label = ''

    # ---- 目标构造 ----
    def payload_dim(self, step):
        """不读实测值，只按关节表推算该步下发的维数（dry-run 也要校验名字）"""
        if 'target' in step:
            return len(self.vectors[step['target']])
        parts = KIND_PARTS[step['kind']]
        total = 0
        for part in parts:
            total += len(self.robot.part_names(part))
            if not self.robot.part_names(part):
                raise KeyError('当前机型没有 %s 部位，动作「%s」无法执行'
                               % (part, step['name']))
        for joint_name, _ in step['limits']:
            self.robot.index_of(part_of(joint_name), joint_name)
        return total

    def build_joints(self, step):
        if 'target' in step:
            return list(self.vectors[step['target']])

        cur = self.robot.current()
        if cur is None:
            raise RuntimeError('取不到当前关节角')
        parts = KIND_PARTS[step['kind']]
        values = {}
        for part in parts:
            values[part] = list(cur.get(part) or [])
        for joint_name, side in step['limits']:
            part = part_of(joint_name)
            limit = self.definition.get(joint_name)
            if limit is None:
                raise KeyError('关节表里没有 %s 的限位' % joint_name)
            index = self.robot.index_of(part, joint_name)
            low, high = float(limit[MIN]), float(limit[MAX])
            # 顶限位时向内收 LIMIT_MARGIN（与旧版方法一致），避免跟踪超调踩到
            # 机器人自身软限位。行程本身不足 4×余量时按 1/4 行程收，防止目标穿到对侧。
            margin = self.limit_margin
            if high > low:
                margin = min(margin, (high - low) / 4.0)
            else:
                margin = 0.0
            values[part][index] = (low + margin) if side == MIN else (high - margin)
        joints = []
        for part in parts:
            joints += values[part]
        return joints

    def check_limits(self, arm_type, joints):
        """下发前拦一刀：目标超限位就不发，避免把关节顶到限位之外"""
        names = self.robot.names_for(arm_type)
        for index, value in enumerate(joints):
            name = names[index] if index < len(names) else '#%d' % index
            limit = self.definition.get(name)
            if not limit:
                continue
            low, high = limit[MIN], limit[MAX]
            eps = 1e-4
            if value < low - eps or value > high + eps:
                return ('%s 目标=%.4f 超出限位 [%.4f, %.4f]（已拦下，未下发）'
                        % (name, value, low, high))
        return ''

    def _begin(self, name):
        # 先判上限再计数：否则会多打一条「第 N+1 个动作」的进度行，
        # 末尾「共执行 N 个动作」也会多 1
        if self.max_step and self.step >= self.max_step:
            raise StopRequested()
        self.step += 1
        self.label = '%d. %s' % (self.step, name)
        log_info(self.label)

    def _fail(self, reason):
        """失败分两行打：动作名保持干净（GUI 拿它当逐动作 key），原因另起一行。

        合成一行会让「位置超差: xxx 实际=… 目标=…」整串变成动作名，
        同一个动作不同误差就成了不同 key，汇总表每次都不一样。
        """
        log_fail(self.label)
        print('原因: ' + str(reason), flush=True)
        self.failures += 1
        return False

    def _diff(self, actual, target, tolerance, names):
        if len(actual) != len(target):
            return '维度不匹配 实际%d/目标%d' % (len(actual), len(target))
        for index in range(len(target)):
            error = abs(actual[index] - target[index])
            if error > tolerance:
                name = names[index] if index < len(names) else '#%d' % index
                return ('%s 实际=%.4f 目标=%.4f 误差=%.4f>%.4f'
                        % (name, actual[index], target[index], error, tolerance))
        return ''

    def run_step(self, step):
        self._begin(step['name'])
        kind = step['kind']
        arm_type = self.robot.arm_types.get(kind)
        if arm_type is None:
            return self._fail('当前机型不支持「%s」这类动作' % kind)

        try:
            dim = self.payload_dim(step)
        except Exception as exc:
            return self._fail('目标构造失败: %s' % exc)

        if self.dry_run:
            log_info('  (dry-run) 跳过下发，目标 %d 维' % dim)
            log_ok(self.label)
            return True

        try:
            joints = self.build_joints(step)
        except Exception as exc:
            return self._fail('目标构造失败: %s' % exc)

        blocked = self.check_limits(arm_type, joints)
        if blocked:
            return self._fail(blocked)

        try:
            # 记下发前的帧序号：运动后的判定必须用**新的那一帧**，不能用缓存旧帧
            seq = self.robot.cache.seq()
            response = self.robot.movej(arm_type, joints, step.get('v', 1.0),
                                        step.get('acc', 10.0))
        except Exception as exc:
            return self._fail('服务调用异常: %s' % exc)

        if not response or not getattr(response, 'success', False):
            message = getattr(response, 'message', '') if response else '无响应'
            return self._fail('服务返回失败: %s' % message)

        if step.get('sleep'):
            time.sleep(float(step['sleep']))
        time.sleep(self.check_delay)

        actual = self.robot.current(after=seq)
        if actual is None:
            # 等新帧超时：宁可拿旧帧判一次，也不要直接判失败（服务已经到位了）
            log_warn('  运动后 %.1f s 内没等到新的 joint_states 帧，改用缓存帧判定'
                     % self.check_delay)
            actual = self.robot.current()
        if actual is None:
            return self._fail('运动后未取到关节状态')
        if arm_type in (31, 15):
            measured = []
            for part in WHOLE_BODY_ORDER:
                measured += list(actual.get(part) or [])
        else:
            measured = []
            for part in KIND_PARTS[kind]:
                measured += list(actual.get(part) or [])

        detail = self._diff(measured, joints, self.tolerance,
                            self.robot.names_for(arm_type))
        if detail:
            if self.lenient:
                # 原厂判据：`_is_joints_reached()` 里超差只 `logger.warning`，
                # 函数照样 return True —— 37 个动作要全部跑完，不能因为
                # 一个关节差 2 mrad 就停在第一个动作。严格判定加 --strict。
                self.warned += 1
                log_warn('  位置超差: ' + detail)
                log_warn('  以上超差按原厂判据不计失败（如需严格判定加 --strict）')
                log_ok(self.label)
                return True
            return self._fail('位置超差: ' + detail)

        log_ok(self.label)
        return True


# ────────────────────────────── 数据加载 ──────────────────────────────

def load_yaml(path):
    with open(path, 'r') as handle:
        return yaml.safe_load(handle)


def load_definition(path):
    """joint_definite.yaml -> (机型, 关节顺序, {关节: (min,max,vel,acc,home,tol)})"""
    raw = load_yaml(path)
    info = raw.get('Robot_type') or {}
    model = str(info.get('type', 'WA1')).strip().lower()
    order = [str(x) for x in (info.get('joint_state_order') or [])]
    definition = {}
    for key, value in raw.items():
        if key == 'Robot_type' or not isinstance(value, dict):
            continue
        if 'min' not in value or 'max' not in value:
            continue
        definition[key] = (
            float(value['min']),
            float(value['max']),
            float(value.get('vel_limit', 1.0)),
            float(value.get('acc_limit', 1.0)),
            float(value.get('home', 0.0)),
            float(value.get('tolerance', 0.02)),
        )
    return model, order, definition


def resolve_data_dir(explicit, model):
    if explicit:
        candidates = [explicit]
    else:
        here = os.path.dirname(os.path.abspath(__file__))
        name = DATA_DIR_NAME.get(model, model.upper())
        candidates = [
            os.path.join(here, 'data'),
            os.path.join(here, '..', '..', 'data', name),
            os.path.join(here, '..', 'data', name),
            # U2 在没有单独目录的旧包里退回 WA1（两者限位完全相同，
            # 只有 running_in_wholebody 轨迹库不同，fat 用不到）
            os.path.join(here, '..', '..', 'data', DATA_MODEL.get(model, model).upper()),
            os.path.join(os.getcwd(), 'data'),
        ]
    for candidate in candidates:
        if os.path.isfile(os.path.join(candidate, 'joint_definite.yaml')):
            return os.path.abspath(candidate)
    return ''


def build_vectors(action_lib):
    """把 movej.yaml 里的动作条目拼成 body 向量，键与动作表的 target 对应"""
    vectors = {}
    for target, key in TARGET_KEYS.items():
        entry = action_lib.get(key)
        if not isinstance(entry, dict):
            raise KeyError('movej.yaml 缺少动作 %s' % key)
        joints = []
        # whole_* 用全套部位；arms_* / *_ori 只要左右臂
        parts = TARGET_PART_SCOPES[target]
        for part in WHOLE_BODY_ORDER:
            if part not in parts:
                continue
            if part in entry:
                joints += [float(x) for x in entry[part]]
        vectors[target] = joints
    return vectors


# ────────────────────────────── 入口 ──────────────────────────────

def parse_args(argv):
    parser = argparse.ArgumentParser(
        description='NAVIAI 上肢 movej 工厂测试（Pico 本机直跑）')
    parser.add_argument('--model', default='WA1', help='WA1 / WA2 / U2')
    parser.add_argument('--data-dir', default='', help='joint_definite.yaml / movej.yaml 所在目录')
    parser.add_argument('--tolerance', type=float, default=0.02, help='到位容差 [rad]')
    parser.add_argument('--limit-margin', type=float, default=LIMIT_MARGIN,
                        help='顶限位目标的内缩量 [rad]（默认 %.2f，与旧版方法一致；'
                             '设 0 表示严格顶到限位值）' % LIMIT_MARGIN)
    parser.add_argument('--check-delay', type=float, default=0.5, help='运动后等待多久再读关节 [s]')
    parser.add_argument('--dry-run', action='store_true', help='只走流程，不真正下发运动')
    parser.add_argument('--max-step', type=int, default=0, help='只跑前 N 个动作（0 表示全部）')
    parser.add_argument('--strict', action='store_true',
                        help='关节未到位即判失败（默认按原厂判据：超差只告警）')
    # 兼容老命令行：--lenient 是以前「打开宽松模式」的开关，现在宽是默认行为
    parser.add_argument('--lenient', action='store_true', help=argparse.SUPPRESS)
    parser.add_argument('--list-steps', action='store_true', help='只打印动作表，不连 ROS')
    return parser.parse_args(argv)


def main(argv=None):
    args = parse_args(argv if argv is not None else sys.argv[1:])
    model = args.model.strip().lower()
    if model not in SERVICE_NAMES:
        log_fail('不支持的机型: %s（只认 WA1 / WA2 / U2）' % args.model)
        print('Test Result: Error', flush=True)
        print('EXIT_CODE=2', flush=True)
        return 2

    if args.list_steps:
        plan = PLANS[model]()
        for index, step in enumerate(plan, 1):
            print('%2d  %-6s v=%-4s acc=%-5s %s'
                  % (index, step['kind'], step.get('v'), step.get('acc'), step['name']))
        print('共 %d 个动作（%s）' % (len(plan), MODEL_LABEL.get(model, model.upper())))
        print('EXIT_CODE=0', flush=True)
        return 0

    data_dir = resolve_data_dir(args.data_dir, model)
    if not data_dir:
        log_fail('找不到 joint_definite.yaml，请用 --data-dir 指定')
        print('Test Result: Error', flush=True)
        print('EXIT_CODE=2', flush=True)
        return 2

    log_info('数据目录: ' + data_dir)
    definition_path = os.path.join(data_dir, 'joint_definite.yaml')
    action_path = os.path.join(data_dir, 'movej.yaml')
    try:
        yaml_model, order, definition = load_definition(definition_path)
        action_lib = load_yaml(action_path)
        vectors = build_vectors(action_lib)
    except Exception as exc:
        log_fail('读取 yaml 失败: %s' % exc)
        print('Test Result: Error', flush=True)
        print('EXIT_CODE=2', flush=True)
        return 2

    # U2 的 joint_definite.yaml 里 `Robot_type.type` 写的是 WA1（原厂文件如此），
    # 所以要比对 DATA_MODEL[model]，不能直接跟命令行口径比。
    want_model = DATA_MODEL.get(model, model)
    if yaml_model != want_model:
        log_fail('数据目录机型是 %s，命令行是 %s（应为 %s），拒绝执行（用错关节表会顶坏机械臂）'
                 % (yaml_model.upper(), MODEL_LABEL.get(model, model.upper()),
                    want_model.upper()))
        print('Test Result: Error', flush=True)
        print('EXIT_CODE=2', flush=True)
        return 2

    if not order:
        log_fail('joint_definite.yaml 缺少 Robot_type.joint_state_order')
        print('Test Result: Error', flush=True)
        print('EXIT_CODE=2', flush=True)
        return 2

    plan = PLANS[model]()

    label = MODEL_LABEL.get(model, model.upper())
    if model == 'u2':
        log_info('机型: U2（原厂单独口径，动作序列与 WA1 相同）')
    log_info('机型: %s  关节表: %d 项  动作: %d 个  容差: %.3f rad  限位内缩: %.3f rad'
             % (label, len(definition), len(plan), args.tolerance,
                args.limit_margin))
    log_info('判定口径: %s' % ('严格 —— 关节未到位即判失败'
                              if args.strict else '原厂判据 —— 超差只告警、动作继续'))

    if args.dry_run:
        log_info('dry-run 模式：只校验 yaml / 关节名 / 服务可达性，不下发运动')

    rospy.init_node('naviai_pico_fat_movej', anonymous=True)

    try:
        robot = MoveJRobot(model, order)
    except Exception as exc:
        log_fail('关节表解析失败: %s' % exc)
        print('Test Result: Error', flush=True)
        print('EXIT_CODE=2', flush=True)
        return 2

    # 把解析出来的「部位 -> 关节名」打出来：现场万一遇到关节顺序与预期不同，
    # 一眼就能看出是哪一段错位，不用去猜「下标 0 到底是哪个关节」。
    for part in PARTS_ORDER:
        names = robot.part_names(part)
        if names:
            log_info('%s 关节顺序: %s' % (part, ', '.join(names)))

    runner = Runner(robot,
                    definition=definition,
                    vectors=vectors,
                    tolerance=args.tolerance,
                    check_delay=args.check_delay,
                    dry_run=args.dry_run,
                    max_step=args.max_step,
                    lenient=not args.strict,
                    limit_margin=args.limit_margin)

    # 服务与话题前置检查：缺一个就别往下走，否则第一个动作会等 5 s 才报错
    if not args.dry_run:
        if robot.cache.latest(timeout=5.0) is None:
            log_fail('5 秒内没收到 %s 的数据，检查大脑侧节点与 ROS_MASTER_URI' % JOINT_TOPIC)
            robot.close()
            print('Test Result: Fail', flush=True)
            print('EXIT_CODE=1', flush=True)
            return 1
        # 动作前先把手合上：原版张手跑上肢动作，两掌会在身前擦碰。
        # 放在关节数据检查之后——先确认机器人真的在线，再动手指。
        close_hands()

    exit_code = 1
    try:
        passed = True
        for step in plan:
            if not runner.run_step(step):
                passed = False
                break
        if passed and runner.failures == 0:
            exit_code = 0
    except StopRequested:
        log_info('已到 --max-step 上限（%d），提前结束' % args.max_step)
        exit_code = 0 if runner.failures == 0 else 1
    except Exception as exc:
        log_fail('执行中断: %s' % exc)
        exit_code = 1
    finally:
        robot.close()

    log_info('共执行 %d 个动作，失败 %d 个，超差 %d 处'
             % (runner.step, runner.failures, runner.warned))
    print('Test Result: %s' % ('Pass' if exit_code == 0 else 'Fail'), flush=True)
    print('EXIT_CODE=%d' % exit_code, flush=True)
    return exit_code


if __name__ == '__main__':
    sys.exit(main())
