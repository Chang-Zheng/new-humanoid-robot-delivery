#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
上肢机器人统一测试框架
支持以下测试模式：
  joint_limits, movej_quality, movej_multi_speed, movej_playback,
  movel_quality, servoj_test, servol_test, speedj_test
"""

import os
import sys
import argparse
import time
import yaml
import threading
import numpy as np
import rospy
from loguru import logger
from datetime import datetime
from collections import deque
from geometry_msgs.msg import Pose, PoseStamped
from sensor_msgs.msg import JointState
from upperlimb.msg import Joints, DualPose

# ===================== 路径初始化 =====================
CURRENT_DIR = os.path.dirname(os.path.abspath(__file__))
project_root = os.path.abspath(os.path.join(CURRENT_DIR, "../../.."))
sys.path.append(project_root)
sys.path.append(os.path.join(project_root, "scripts"))

from pylib.base import (
    UpperlimbMovejCaller, UpperlimbSubscriber, UpperlimbMonitor,
    UpperlimbMotionValidator, UpperlimbSolveCaller, UpperlimbMovelCaller,
    UpperlimbServoJPublisher, UpperlimbServoLPublisher, UpperlimbSpeedJPublisher,
    UpperlimbBaseCaller, UpperlimbPresetCaller
)
from upper_control.csv import save_to_csv

# ===================== 全局常量 =====================
JOINT_NAMES_ALL = [
    'Chest_Z_L', 'Shoulder_Y_L', 'Shoulder_X_L', 'Shoulder_Z_L', 'Elbow_L',
    'Wrist_Z_L', 'Wrist_Y_L', 'Wrist_X_L', 'Chest_Z_R', 'Shoulder_Y_R',
    'Shoulder_X_R', 'Shoulder_Z_R', 'Elbow_R', 'Wrist_Z_R', 'Wrist_Y_R', 'Wrist_X_R',
    'Neck_Z', 'Neck_Y', 'Pitch_Y_B', 'Pitch_Y_M', 'Waist_Z', 'Waist_Y'
]

NUM_LEFT_JOINTS = 8
NUM_RIGHT_JOINTS = 8
NUM_NECK_JOINTS = 2
NUM_WAIST_JOINTS = 4
TOTAL_JOINTS = NUM_LEFT_JOINTS + NUM_RIGHT_JOINTS + NUM_NECK_JOINTS + NUM_WAIST_JOINTS

SPEEDJ_MONITOR_JOINT_INDEXES = [5, 6, 7, 13, 14, 15]
SPEEDJ_MONITOR_JOINT_NAMES = ["Wrist_Z_L", "Wrist_Y_L", "Wrist_X_L",
                              "Wrist_Z_R", "Wrist_Y_R", "Wrist_X_R"]

# ===================== 公共辅助函数 =====================
def init_logger(mode_name):
    timestamp = datetime.now().strftime('%Y%m%d_%H%M%S')
    log_dir = os.path.join(CURRENT_DIR, "logs")
    os.makedirs(log_dir, exist_ok=True)
    log_filename = os.path.join(log_dir, f"{mode_name}_{timestamp}.txt")
    logger.remove()
    logger.add(sys.stderr, level="INFO", format="{time:YYYY-MM-DD HH:mm:ss.SSS} | {level:8} | {message}")
    logger.add(log_filename, level="DEBUG", format="{time:YYYY-MM-DD HH:mm:ss.SSS} | {level:8} | {message}", encoding="utf-8")
    return log_filename

def get_quat(pose_msg):
    """从 Pose 或 PoseStamped 中提取四元数，若缺失则抛出异常（不使用默认值）"""
    if hasattr(pose_msg, 'quaternion'):
        q = pose_msg.quaternion
        return [q.x, q.y, q.z, q.w]
    elif hasattr(pose_msg, 'orientation'):
        o = pose_msg.orientation
        return [o.x, o.y, o.z, o.w]
    else:
        raise ValueError("Pose 消息中既没有 quaternion 也没有 orientation 字段")

def load_movej_targets(yaml_path, key='test1'):
    with open(yaml_path, 'r') as f:
        data = yaml.safe_load(f)
    frames_dict = data.get(key, {})
    if not frames_dict:
        logger.error(f"YAML中未找到 '{key}' 键")
        return []
    target_list = []
    for fid in sorted(frames_dict.keys()):
        frame = frames_dict[fid]
        left = frame.get('left', [])[:8] + [0.0] * (8 - len(frame.get('left', [])))
        right = frame.get('right', [])[:8] + [0.0] * (8 - len(frame.get('right', [])))
        neck = frame.get('neck', [])[:2] + [0.0] * (2 - len(frame.get('neck', [])))
        waist = frame.get('waist', [])[:4] + [0.0] * (4 - len(frame.get('waist', [])))
        target_list.append(left + right + neck + waist)
    logger.info(f"加载了 {len(target_list)} 个 movej 点位")
    return target_list

def load_movel_frames(yaml_path, key='frames'):
    with open(yaml_path, 'r') as f:
        data = yaml.safe_load(f)
    frames_dict = data.get(key, {})
    if not frames_dict:
        logger.error(f"YAML中未找到 '{key}' 键")
        return []
    frames = []
    for fid in sorted(frames_dict.keys()):
        frame = frames_dict[fid]
        left = frame.get('left')
        right = frame.get('right')
        if left and right:
            frames.append((fid, left, right))
    logger.info(f"加载了 {len(frames)} 个 movel 位姿点")
    return frames

def quaternion_angle_error(q1, q2):
    from scipy.spatial.transform import Rotation as R
    r1 = R.from_quat(q1)
    r2 = R.from_quat(q2)
    return (r1.inv() * r2).magnitude()

def extract_monitor_data(monitor, group_id):
    data_list = []
    for cmd_ts, cmd_pos in list(monitor.cmd_joints_buffer):
        # 找到时间上最接近的实际位姿
        closest = min(list(monitor.actual_joints_buffer), key=lambda x: abs(x[0] - cmd_ts))
        actual_pos = closest[1]
        if len(cmd_pos) == len(actual_pos):
            error = [abs(c - a) for c, a in zip(cmd_pos, actual_pos)]
            data_list.append({
                "group": group_id,
                "sample_idx": len(data_list)+1,
                "time": cmd_ts,
                "target": cmd_pos,
                "actual": actual_pos,
                "error": error
            })
    return data_list

def safe_mean(values):
    arr = np.array([v for v in values if not np.isnan(v)])
    return np.mean(arr) if len(arr) > 0 else float('nan')

def run_movej_sequence(movej, target_list, speed, acc, arm_type=15,
                       with_monitor=False, validator=None, joint_names=None):
    """
    执行 movej 点位序列，可选监控和质量评估
    返回 (all_results, all_monitor_data)
    """
    all_results = []
    all_monitor_data = []
    for idx, target in enumerate(target_list, 1):
        monitor = None
        if with_monitor:
            monitor = UpperlimbMonitor(f"monitor_{idx}", project_root,
                                       expected_joint_state_hz=50.0, init_node=False)
            if monitor.joint_state_sub is None:
                logger.error(f"点位{idx}无法创建监控，跳过")
                continue
            monitor.set_target_joints(target, timestamp=rospy.Time.now().to_sec())

        result = movej.movej_whole_body(target, speed, acc, 0, False, arm_type)
        if not result:
            logger.error(f"点位{idx}运动失败")
            if monitor:
                monitor.stop_monitoring()
            continue

        rospy.sleep(0.3)

        if with_monitor and monitor:
            vel_noise = monitor.get_velocity_noise()
            loss_rate = monitor.get_frame_drop_rate()
            velocity_jumps = monitor.get_velocity_jumps()
            max_vel_noise = max(vel_noise['velocity_std_radps']) if vel_noise else float('nan')
            jump_cnt = len(velocity_jumps)

            # 到点误差（使用 validator）
            max_final_err = float('nan')
            if validator:
                validation = validator.validate_joint_target(target, 'left', 1e9, 2.0)
                if validation.get('success'):
                    max_final_err = validation.get('max_error_rad', float('nan'))

            all_results.append({
                'frame': idx, 'loss_rate': loss_rate,
                'vel_noise_max_radps': max_vel_noise,
                'final_err_max_rad': max_final_err,
                'velocity_jump_count': jump_cnt
            })
            all_monitor_data.extend(extract_monitor_data(monitor, idx))
            logger.info(f"点位{idx}: 丢帧率{loss_rate:.2%} 速度噪声{max_vel_noise:.6f} 到点误差{max_final_err:.6f}")
            monitor.stop_monitoring()

    if with_monitor and all_monitor_data and joint_names:
        csv_path = save_to_csv(all_monitor_data, joint_names,
                               output_dir=os.path.join(CURRENT_DIR, "output"),
                               custom_name="movej_quality")
        logger.warning(f"CSV 已导出: {csv_path}")

    return all_results, all_monitor_data

def run_servo_trajectory(publisher, trajectory, hz):
    """以固定频率发送轨迹（trajectory 为列表，每个元素是适合 publish 的参数）"""
    rate = rospy.Rate(hz)
    for point in trajectory:
        publisher(*point)      # 假定 publisher 是接受位置/四元数等参数的可调用对象
        rate.sleep()

# ===================== 各测试模式实现 =====================
def test_joint_limits(args):
    log_file = init_logger("joint_limits")
    logger.info("启动关节限位测试")
    client = UpperlimbMovejCaller(rosnode_name="joint_limits_test")
    yaml_path = os.path.join(project_root, "scripts/upper_control/WA2/data/WA2_URDF.yaml")
    with open(yaml_path, 'r') as f:
        limits = yaml.safe_load(f)["joint_limits"]

    start_pose = [0.00017976337858272018, -0.02562227356065705, 0.3827761541288055, 3.5952675716544036e-05,
                  -9.982859623960395e-05, 0.00011984225238848012, 0.0010757325348059019, 0.011982326747721065,
                  8.388957667193608e-05, -0.004637895167434181, -0.3965819816039584, 7.190535143308807e-05,
                  7.921572882878536e-05, -0.00015579492810502416, -1.7205075837950115e-05, -1.690843659936477e-05,
                  0.0, 0.0, -4.194478833596804e-05, 1.1984225238848012e-05, -5.992112619424006e-06, 1.1984225238848012e-05]

    speed, acc = 2.0, 0.5
    for idx, jname in enumerate(JOINT_NAMES_ALL):
        if idx in [2,10,18,19]:
            continue
        if jname in ['Pitch_Y_B', 'Pitch_Y_M', 'Waist_Z', 'Waist_Y']:
            speed, acc = 0.2, 0.1
        min_val = limits[jname]['min'] + 0.02
        max_val = limits[jname]['max'] - 0.02
        q_min = start_pose.copy(); q_min[idx] = min_val
        q_max = start_pose.copy(); q_max[idx] = max_val

        logger.info(f"测试关节 {idx}: {jname}")
        if not client.movej_whole_body(start_pose, speed, acc, 0, False, 15):
            logger.error("起点运动失败"); return False
        rospy.sleep(0.3)
        if not client.movej_whole_body(q_min, speed, acc, 0, False, 15):
            logger.error("最小值运动失败"); return False
        rospy.sleep(0.3)
        if not client.movej_whole_body(q_max, speed, acc, 0, False, 15):
            logger.error("最大值运动失败"); return False
        rospy.sleep(0.3)
        logger.success(f"{jname} 测试完成")
    logger.info("所有关节测试完成，回到起点")
    client.movej_whole_body(start_pose, speed, acc, 0, False, 15)
    return True

def test_movej_quality(args):
    log_file = init_logger("movej_quality")
    logger.info("启动 movej 质量评估")
    movej = UpperlimbMovejCaller(rosnode_name="movej_quality")
    sub = UpperlimbSubscriber(rosnode_name="movej_quality")
    sub.joints_state_start()
    rospy.sleep(0.5)
    validator = UpperlimbMotionValidator(solve_caller=None, subscriber=sub)
    yaml_path = os.path.join(project_root, 'scripts/upper_control/WA2/data/movej_joints.yaml')
    target_list = load_movej_targets(yaml_path, key='test1')
    if not target_list:
        return False
    joint_names = [f"L{i+1}" for i in range(8)] + [f"R{i+1}" for i in range(8)] + ["N1","N2"] + ["W1","W2","W3","W4"]
    results, monitor_data = run_movej_sequence(movej, target_list, args.speed, args.acc,
                                               with_monitor=True, validator=validator,
                                               joint_names=joint_names)
    # 输出汇总
    logger.info("="*80)
    logger.info("movej 质量评估汇总")
    for r in results:
        logger.info(f"点位{r['frame']}: 丢帧率{r['loss_rate']:.2%} 速度噪声{r['vel_noise_max_radps']:.6f} 到点误差{r['final_err_max_rad']:.6f}")
    sub.joints_state_stop()
    return True

def test_movej_multi_speed(args):
    log_file = init_logger("movej_multi_speed")
    logger.info("启动 movej 多速度评估")
    movej = UpperlimbMovejCaller(rosnode_name="movej_multi")
    sub = UpperlimbSubscriber(rosnode_name="movej_multi")
    sub.joints_state_start()
    solve_caller = UpperlimbSolveCaller(rosnode_name="movej_multi")
    validator = UpperlimbMotionValidator(solve_caller, sub)
    yaml_path = os.path.join(project_root, 'scripts/upper_control/WA2/data/movej_joints.yaml')
    target_list = load_movej_targets(yaml_path, key='test1')
    if not target_list:
        return False
    joint_names = [f"L{i+1}" for i in range(8)] + [f"R{i+1}" for i in range(8)] + ["N1","N2"] + ["W1","W2","W3","W4"]
    speeds = [0.03, 0.04, 0.05, 0.06]
    for speed in speeds:
        logger.warning(f"\n===== 速度 {speed} 开始 =====")
        results, monitor_data = run_movej_sequence(movej, target_list, speed, args.acc,
                                                   with_monitor=True, validator=validator)
        avg_follow = safe_mean([r.get('follow_err', float('nan')) for r in results])
        avg_vel = safe_mean([r.get('vel_noise_max_radps', float('nan')) for r in results])
        avg_final = safe_mean([r.get('final_err_max_rad', float('nan')) for r in results])
        logger.info(f"速度 {speed} 平均指标: 跟随误差={avg_follow:.6f}, 速度噪声={avg_vel:.6f}, 到点误差={avg_final:.6f}")
        if monitor_data:
            csv_path = save_to_csv(monitor_data, joint_names,
                                   output_dir=os.path.join(CURRENT_DIR, "output"),
                                   custom_name=f"movej_multi_speed_{speed}")
            logger.warning(f"速度{speed} CSV: {csv_path}")
    sub.joints_state_stop()
    return True

def test_movej_playback(args):
    log_file = init_logger("movej_playback")
    logger.info("启动 movej 回放")
    client = UpperlimbMovejCaller(rosnode_name="movej_playback")
    yaml_path = os.path.join(project_root, 'scripts/upper_control/WA2/data/movej_alltype.yaml')
    target_list = load_movej_targets(yaml_path, key='test1')
    if not target_list:
        return False
    for idx, target in enumerate(target_list, 1):
        logger.info(f"执行点位 {idx}")
        if not client.movej_whole_body(target, args.speed, args.acc, 0, False, 15):
            logger.error(f"点位{idx}失败"); return False
        rospy.sleep(0.1)
    logger.info("回放完成")
    return True

def test_movel_quality(args):
    log_file = init_logger("movel_quality")
    logger.info("启动 movel 质量评估")
    movel = UpperlimbMovelCaller(rosnode_name="movel_quality")
    sub = UpperlimbSubscriber(rosnode_name="movel_quality")
    home = UpperlimbPresetCaller(rosnode_name="movel_quality")
    sub.joints_state_start()
    sub.pose_tcp_left_start()
    sub.pose_tcp_right_start()
    rospy.sleep(0.5)
    home.home_whole_body(arm_type=15)
    rospy.sleep(2.0)

    yaml_path = os.path.join(project_root, 'scripts/upper_control/WA2/data/movel.yaml')
    frames = load_movel_frames(yaml_path, key='frames')
    if not frames:
        return False

    all_results = []
    for fid, left, right in frames:
        left_pose_dict = {
            'position': {k: left['position'][k] for k in ('x','y','z')},
            'orientation': {k: left['quaternion'][k] for k in ('x','y','z','w')}
        }
        right_pose_dict = {
            'position': {k: right['position'][k] for k in ('x','y','z')},
            'orientation': {k: right['quaternion'][k] for k in ('x','y','z','w')}
        }
        sub.pose_tcp_left.clear()
        sub.pose_tcp_right.clear()
        sub.joints.clear()

        result = movel.movel_dual([left_pose_dict, right_pose_dict],
                                  v=args.speed, acc=args.acc, is_async=False)
        if not result:
            logger.error(f"帧{fid}运动失败")
            continue
        rospy.sleep(0.5)

        left_cache = sub.get_recent_pose_tcp_left(1000)
        right_cache = sub.get_recent_pose_tcp_right(1000)
        joint_cache = sub.get_recent_joints_state(1000)

        def extract_final_pose(cache):
            if not cache: return None, None
            pos = np.zeros(3)
            quat = np.zeros(4)
            cnt = 0
            for entry in cache[-5:]:
                msg = entry['pose_msg']
                pose = msg.pose if hasattr(msg, 'pose') else msg
                if hasattr(pose, 'position'):
                    pos[0] += pose.position.x
                    pos[1] += pose.position.y
                    pos[2] += pose.position.z
                else:
                    continue
                try:
                    q = get_quat(pose)
                    quat += np.array(q)
                except ValueError:
                    pass
                cnt += 1
            if cnt == 0: return None, None
            pos /= cnt
            quat /= cnt
            quat /= np.linalg.norm(quat)
            return pos, quat

        target_left_pos = np.array([left['position']['x'], left['position']['y'], left['position']['z']])
        target_left_quat = np.array([left['quaternion']['x'], left['quaternion']['y'], left['quaternion']['z'], left['quaternion']['w']])
        target_left_quat /= np.linalg.norm(target_left_quat)
        target_right_pos = np.array([right['position']['x'], right['position']['y'], right['position']['z']])
        target_right_quat = np.array([right['quaternion']['x'], right['quaternion']['y'], right['quaternion']['z'], right['quaternion']['w']])
        target_right_quat /= np.linalg.norm(target_right_quat)

        final_left_pos, final_left_quat = extract_final_pose(left_cache)
        final_right_pos, final_right_quat = extract_final_pose(right_cache)

        pos_err_left = np.linalg.norm(final_left_pos - target_left_pos) if final_left_pos is not None else float('nan')
        pos_err_right = np.linalg.norm(final_right_pos - target_right_pos) if final_right_pos is not None else float('nan')
        quat_err_left = quaternion_angle_error(final_left_quat, target_left_quat) if final_left_quat is not None else float('nan')
        quat_err_right = quaternion_angle_error(final_right_quat, target_right_quat) if final_right_quat is not None else float('nan')

        if len(joint_cache) > 1:
            velocities = np.array([d['joints_msg'].velocity[:16] for d in joint_cache])
            max_vel_noise = np.max(np.std(velocities, axis=0))
        else:
            max_vel_noise = float('nan')

        all_results.append({
            'frame': fid,
            'pos_err_left': pos_err_left, 'pos_err_right': pos_err_right,
            'quat_err_left': quat_err_left, 'quat_err_right': quat_err_right,
            'max_vel_noise': max_vel_noise
        })
        logger.info(f"帧{fid}: 左位置误差{pos_err_left:.4f}m 右{pos_err_right:.4f}m 速度噪声{max_vel_noise:.6f}")

    logger.info("="*80)
    logger.info("movel 质量评估汇总")
    header = f"{'点位':<6} {'左位置误差(m)':<14} {'右位置误差(m)':<14} {'左姿态误差(rad)':<16} {'右姿态误差(rad)':<16} {'速度噪声max(rad/s)':<20}"
    logger.info(header)
    for r in all_results:
        logger.info(f"{r['frame']:<6} {r['pos_err_left']:<14.6f} {r['pos_err_right']:<14.6f} "
                    f"{r['quat_err_left']:<16.6f} {r['quat_err_right']:<16.6f} {r['max_vel_noise']:<20.6f}")

    sub.joints_state_stop()
    sub.pose_tcp_left_stop()
    sub.pose_tcp_right_stop()
    return True

def test_servoj_test(args):
    if args.hz is None:
        import subprocess
        for hz in [100, 500, 1000]:
            logger.warning(f"开始测试频率 {hz} Hz")
            cmd = [sys.executable, __file__, '--mode', 'servoj_test', '--hz', str(hz)]
            if args.speed != 1.0: cmd += ['--speed', str(args.speed)]
            if args.acc != 0.5: cmd += ['--acc', str(args.acc)]
            ret = subprocess.run(cmd)
            if ret.returncode != 0:
                logger.error(f"频率 {hz} Hz 测试失败")
            time.sleep(1)
        return True
    else:
        return run_servoj_single(args.hz, args)

def run_servoj_single(hz, args):
    log_file = init_logger(f"servoj_{hz}hz")
    logger.info(f"servoj测试 {hz} Hz")
    preset = UpperlimbPresetCaller(rosnode_name=f"servoj_{hz}")
    sub = UpperlimbSubscriber(rosnode_name=f"servoj_{hz}")
    servoj = UpperlimbServoJPublisher(rosnode_name=f"servoj_{hz}", publish_hz=hz)
    base = UpperlimbBaseCaller(rosnode_name=f"servoj_{hz}")

    preset.home_whole_body(15)
    rospy.sleep(1.0)
    sub.joints_state_start()
    rospy.sleep(0.5)
    cache = sub.get_recent_joints_state(1)
    if not cache:
        logger.error("未获取关节状态"); return False
    base_joints = list(cache[-1]['joints_msg'].position)

    t = np.linspace(0, 2*np.pi*5, int(hz*10))
    offsets = 0.05 * np.sin(t)
    trajectory = []
    for off in offsets:
        joint = base_joints.copy()
        joint[2] += off   # 左臂 Shoulder_X_L
        joint[10] += off  # 右臂 Shoulder_X_R
        trajectory.append(joint)

    base.set_servo_params(v=1.2, acc=0.2, time=0.05, lookahead_time=10.0, gain=800, arm_type=15)
    # 等待话题连接
    pub = rospy.Publisher(servoj.SERVOJ_WHOLE_BODY, Joints, queue_size=1)
    timeout = time.time()+10
    while time.time()<timeout and pub.get_num_connections()==0:
        rospy.sleep(0.2)
    pub.unregister()

    monitor = UpperlimbMonitor(f"monitor_{hz}", project_root, expected_joint_state_hz=hz, init_node=False)
    rospy.Subscriber(UpperlimbSubscriber.JOINT_STATE, JointState,
                     lambda msg: None)  # 仅用于保持数据流

    rate = rospy.Rate(hz)
    for target in trajectory:
        monitor.set_target_joints(target, timestamp=rospy.Time.now().to_sec())
        servoj.publish_whole_body(target)
        rate.sleep()
    rospy.sleep(1.0)

    follow_err = monitor.compute_following_error()
    vel_noise = monitor.get_velocity_noise()
    drop_rate = monitor.get_frame_drop_rate()
    logger.info(f"跟随误差最大: {max([j['max_abs_rad'] for j in follow_err['joints']]) if follow_err else 'nan'}")
    logger.info(f"速度噪声max: {max(vel_noise['velocity_std_radps']) if vel_noise else 'nan'}")
    logger.info(f"丢帧率: {drop_rate}")
    monitor.stop_monitoring()
    base.clear_servo_params(0,0,0,0,0,15)
    sub.joints_state_stop()
    return True

def test_servol_test(args):
    if args.hz is None:
        import subprocess
        for hz in [100, 500, 1000]:
            logger.warning(f"开始测试频率 {hz} Hz")
            cmd = [sys.executable, __file__, '--mode', 'servol_test', '--hz', str(hz)]
            if args.speed != 1.0: cmd += ['--speed', str(args.speed)]
            if args.acc != 0.5: cmd += ['--acc', str(args.acc)]
            ret = subprocess.run(cmd)
            if ret.returncode != 0:
                logger.error(f"频率 {hz} Hz 测试失败")
            time.sleep(1)
        return True
    else:
        return run_servol_single(args.hz, args)

def run_servol_single(hz, args):
    log_file = init_logger(f"servol_{hz}hz")
    logger.info(f"servol测试 {hz} Hz")
    preset = UpperlimbPresetCaller(rosnode_name=f"servol_{hz}")
    sub = UpperlimbSubscriber(rosnode_name=f"servol_{hz}")
    servol = UpperlimbServoLPublisher(rosnode_name=f"servol_{hz}", publish_hz=hz)
    base = UpperlimbBaseCaller(rosnode_name=f"servol_{hz}")

    preset.home_whole_body(15)
    rospy.sleep(1.0)

    sub.pose_tcp_left_start()
    sub.pose_tcp_right_start()
    sub.joints_state_start()
    rospy.sleep(0.5)

    left_cache = sub.get_recent_pose_tcp_left(1)
    right_cache = sub.get_recent_pose_tcp_right(1)
    if not left_cache or not right_cache:
        logger.error("未获取TCP位姿缓存"); return False

    left_pose = left_cache[-1]['pose_msg']
    right_pose = right_cache[-1]['pose_msg']
    if hasattr(left_pose, 'pose'):
        left_pose = left_pose.pose
    if hasattr(right_pose, 'pose'):
        right_pose = right_pose.pose

    left_pos = [left_pose.position.x, left_pose.position.y, left_pose.position.z]
    right_pos = [right_pose.position.x, right_pose.position.y, right_pose.position.z]

    try:
        left_quat = get_quat(left_pose)
        right_quat = get_quat(right_pose)
    except ValueError as e:
        logger.error(str(e))
        return False

    t = np.linspace(0, 2*np.pi*5, int(hz*10))
    offsets = 0.02 * np.sin(t)
    trajectory = []
    for off in offsets:
        new_left = left_pos.copy(); new_left[2] += off
        new_right = right_pos.copy(); new_right[2] += off
        trajectory.append((new_left, left_quat, new_right, right_quat))

    base.set_servo_params(v=1.2, acc=0.2, time=0.05, lookahead_time=10.0, gain=800, arm_type=3)

    pub = rospy.Publisher(servol.SERVOL_DUAL, DualPose, queue_size=1)
    timeout = time.time()+10
    while time.time()<timeout and pub.get_num_connections()==0:
        rospy.sleep(0.2)
    pub.unregister()

    monitor = UpperlimbMonitor(f"monitor_{hz}", project_root, expected_joint_state_hz=hz, init_node=False)
    rospy.Subscriber(UpperlimbSubscriber.JOINT_STATE, JointState, lambda msg: None)

    rate = rospy.Rate(hz)
    for (lp, lq, rp, rq) in trajectory:
        servol.publish_dual_arm(lp, lq, rp, rq)
        rate.sleep()
    rospy.sleep(1.0)

    vel_noise = monitor.get_velocity_noise()
    drop_rate = monitor.get_frame_drop_rate()
    logger.info(f"速度噪声max: {max(vel_noise['velocity_std_radps']) if vel_noise else 'nan'}")
    logger.info(f"丢帧率: {drop_rate}")

    monitor.stop_monitoring()
    base.clear_servo_params(0,0,0,0,0,3)
    sub.joints_state_stop()
    sub.pose_tcp_left_stop()
    sub.pose_tcp_right_stop()
    return True

def test_speedj_test(args):
    log_file = init_logger("speedj_test")
    logger.info("启动 speedj 速度跟随测试")
    base = UpperlimbBaseCaller(rosnode_name="speedj_test")
    speedj = UpperlimbSpeedJPublisher(rosnode_name="speedj_test")
    movej = UpperlimbMovejCaller(rosnode_name="speedj_test")
    sub = UpperlimbSubscriber(rosnode_name="speedj_test")
    sub.joints_state_start()
    rospy.sleep(0.5)

    # 运动到初始安全姿态（仅双臂16维）
    start_point = [0,0,1.3,0,0,0,0,0, 0,0,-1.3,0,0,0,0,0]
    movej.movej_dual(start_point, 1, 0.5, 0, False, 3)
    rospy.sleep(1.0)

    base.enable_speedj(True)
    keep_running = True
    def keep_speedj():
        while keep_running and not rospy.is_shutdown():
            base.enable_speedj(True)
            time.sleep(1)
    threading.Thread(target=keep_speedj, daemon=True).start()

    yaml_path = os.path.join(project_root, 'scripts/upper_control/WA2/data/speedj.yaml')
    with open(yaml_path, 'r') as f:
        data = yaml.safe_load(f)
    targets = data.get('test1', {})
    if not targets:
        logger.error("未找到 test1 配置"); return False
    target_items = sorted(targets.items(), key=lambda x: int(x[0]))
    acc_list = [0.1, 0.3, 0.5]
    monitor_data = []

    for group_idx, (_, cfg) in enumerate(target_items, 1):
        left_vel = cfg.get('left', [0]*8)
        right_vel = cfg.get('right', [0]*8)
        dual_vel = left_vel + right_vel
        current_acc = acc_list[group_idx-1]
        logger.info(f"第{group_idx}组速度: {dual_vel[:3]}... 加速度{current_acc}")

        sub.joints.clear()
        collecting = True
        sample_queue = deque(maxlen=100)
        start_time = time.time()

        def sampler():
            nonlocal collecting
            stable_start = None
            while collecting:
                if time.time() - start_time > 3:
                    break
                if sub.joints:
                    actual = list(sub.joints[-1]['joints_msg'].velocity)
                    if len(actual) >= 16:
                        if stable_start is None:
                            stable_start = time.time()
                        if time.time() - stable_start > 2.0 and len(sample_queue) < 100:
                            target_mon = [dual_vel[i] for i in SPEEDJ_MONITOR_JOINT_INDEXES]
                            actual_mon = [actual[i] for i in SPEEDJ_MONITOR_JOINT_INDEXES]
                            error = [abs(t-a) for t,a in zip(target_mon, actual_mon)]
                            sample_queue.append({
                                'group': group_idx,
                                'sample_idx': len(sample_queue)+1,
                                'time': time.time()-start_time,
                                'target': target_mon,
                                'actual': actual_mon,
                                'error': error
                            })
                time.sleep(0.008)

        t_sampler = threading.Thread(target=sampler, daemon=True)
        t_sampler.start()

        pub_start = time.time()
        while time.time() - pub_start < 3.0 and collecting:
            speedj.publish_dual_arm(dual_vel, current_acc, 3)
            rospy.Rate(100).sleep()
        collecting = False
        t_sampler.join()
        monitor_data.extend(list(sample_queue))

        if sample_queue:
            stats = {}
            for jname in SPEEDJ_MONITOR_JOINT_NAMES:
                idx = SPEEDJ_MONITOR_JOINT_NAMES.index(jname)
                errs = [s['error'][idx] for s in sample_queue]
                stats[jname] = {
                    'mean': np.mean(errs),
                    'max': np.max(errs),
                    'min': np.min(errs),
                    'pass_rate': sum(1 for e in errs if e <= 0.02) / len(errs) * 100
                }
            logger.info(f"第{group_idx}组统计: {stats}")
        rospy.sleep(0.5)

    if monitor_data:
        csv_path = save_to_csv(monitor_data, SPEEDJ_MONITOR_JOINT_NAMES,
                               output_dir=os.path.join(CURRENT_DIR, "output"),
                               custom_name="speedj_test")
        logger.warning(f"CSV 已导出: {csv_path}")

    keep_running = False
    base.enable_speedj(False)
    sub.joints_state_stop()
    return True

# ===================== 主入口 =====================
def main():
    parser = argparse.ArgumentParser(description="上肢机器人统一测试框架")
    parser.add_argument("--mode", required=True, choices=[
        "joint_limits", "movej_quality", "movej_multi_speed", "movej_playback",
        "movel_quality", "servoj_test", "servol_test", "speedj_test"
    ])
    parser.add_argument("--speed", type=float, default=1.0)
    parser.add_argument("--acc", type=float, default=0.5)
    parser.add_argument("--hz", type=int, choices=[100,500,1000])
    args = parser.parse_args()

    test_func = {
        "joint_limits": test_joint_limits,
        "movej_quality": test_movej_quality,
        "movej_multi_speed": test_movej_multi_speed,
        "movej_playback": test_movej_playback,
        "movel_quality": test_movel_quality,
        "servoj_test": test_servoj_test,
        "servol_test": test_servol_test,
        "speedj_test": test_speedj_test
    }[args.mode]

    try:
        success = test_func(args)
        logger.success(f"测试{'成功' if success else '失败'}")
    except rospy.ROSInterruptException:
        logger.warning("ROS 中断")
    except Exception as e:
        logger.exception(f"异常: {e}")

if __name__ == "__main__":
    main()
