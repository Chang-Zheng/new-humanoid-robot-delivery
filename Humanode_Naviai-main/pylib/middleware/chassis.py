# -*- coding: utf-8 -*-
import sys
import os
import time
import threading
import rospy
import rosbag
import csv
from datetime import datetime
from typing import List, Optional, Callable, Union
from dataclasses import dataclass
from loguru import logger
from ..base import (
    ChassisSubscriber,
    ChassisPubSubscriber,
    ChassisTopicPublisher
)


# 物理常数
G = 9.80665  # 重力加速度 m/s²
EPSILON = 1e-8  # 浮点数比较阈值
MIN_DT = 1e-6  # 最小时间间隔阈值（秒）


@dataclass
class IMUFrame:
    """IMU 单帧数据结构体"""
    seq: int
    timestamp: float
    frame_id: str
    orientation: List[float]  # [x, y, z, w]
    angular_velocity: List[float]  # [wx, wy, wz] rad/s
    linear_acceleration: List[float]  # [ax, ay, az] (无量纲，需乘以 G)


class OfflineIMUProcessor:
    """离线 IMU 数据处理器（用于从 ROS bag 解析并计算速度）"""
    
    def __init__(self, gravity: float = G):
        self.gravity = gravity
        self.imu_data: List[IMUFrame] = []
        
    @staticmethod
    def quat_rotate(q: List[float], v: List[float]) -> List[float]:
        """
        用四元数 q 旋转向量 v（sensor 帧 → 世界帧）
        q: [x, y, z, w] （ROS orientation，world → sensor）
        v: [vx, vy, vz] （sensor 帧下的向量）
        返回：世界帧下的向量 [vx_world, vy_world, vz_world]
        """
        x, y, z, w = q
        vx, vy, vz = v
        
        t2 = x + x
        t3 = y + y
        t4 = z + z
        t5 = x * t2
        t6 = y * t3
        t7 = x * t4
        t8 = y * t4
        t9 = z * t5
        t10 = z * t6
        
        return [
            vx * (1 - t6 - t9) + vy * (t5 - t8) + vz * (t7 + t10),
            vx * (t5 + t8) + vy * (1 - t5 - t10) + vz * (t6 - t7),
            vx * (t7 - t10) + vy * (t8 + t6) + vz * (1 - t5 - t6)
        ]
    
    def parse_rosbag(self, bag_path: str) -> bool:
        """解析 ROS bag 文件中的 IMU 数据"""
        if not os.path.exists(bag_path):
            logger.error(f"ROS bag 文件不存在: {bag_path}")
            return False
        
        try:
            self.imu_data = []
            with rosbag.Bag(bag_path, 'r') as bag:
                imu_count = 0
                for topic, msg, t in bag.read_messages():
                    msg_type = getattr(msg, '_type', '')
                    if msg_type == 'sensor_msgs/Imu':
                        imu_data = IMUFrame(
                            seq=msg.header.seq,
                            timestamp=msg.header.stamp.to_sec(),
                            frame_id=msg.header.frame_id,
                            orientation=[
                                msg.orientation.x,
                                msg.orientation.y,
                                msg.orientation.z,
                                msg.orientation.w
                            ],
                            angular_velocity=[
                                msg.angular_velocity.x,
                                msg.angular_velocity.y,
                                msg.angular_velocity.z
                            ],
                            linear_acceleration=[
                                msg.linear_acceleration.x,
                                msg.linear_acceleration.y,
                                msg.linear_acceleration.z
                            ]
                        )
                        self.imu_data.append(imu_data)
                        imu_count += 1
                
                if imu_count == 0:
                    logger.error(f"未在 bag 文件中找到 IMU 数据: {bag_path}")
                    return False
                
                logger.info(f"解析完成，共找到 {imu_count} 条 IMU 数据")
                return True
                
        except Exception as e:
            logger.error(f"ROS bag 解析失败: {e}")
            return False
    
    def process_data(self, output_dir: str, bag_name: str, gravity: float = G) -> Optional[str]:
        """
        处理 IMU 数据并生成 CSV 文件（含角加速度 + 世界帧线速度）
        
        Args:
            output_dir: 输出目录
            bag_name: 输出CSV文件名（不含扩展名）
            gravity: 重力加速度常数，默认 G
            
        Returns:
            str: 生成的CSV文件完整路径，或None（失败）
        """
        if len(self.imu_data) < 2:
            logger.warning(f"IMU 数据点太少 ({len(self.imu_data)}), 无法计算导数")
            return None
        
        # 排序数据（按时间戳）
        self.imu_data.sort(key=lambda x: x.timestamp)
        
        # 检查并移除重复时间戳的数据
        unique_data = []
        duplicate_count = 0
        prev_timestamp = None
        for data in self.imu_data:
            if prev_timestamp is not None and abs(data.timestamp - prev_timestamp) < EPSILON:
                duplicate_count += 1
                continue
            unique_data.append(data)
            prev_timestamp = data.timestamp
        
        if duplicate_count > 0:
            logger.warning(f"移除 {duplicate_count} 个重复时间戳的数据点")
        
        self.imu_data = unique_data
        
        if len(self.imu_data) < 2:
            logger.error("处理后数据点少于 2 个，无法继续计算")
            return None
        
        # 生成 CSV 文件名
        csv_path = os.path.join(output_dir, f"{bag_name}_cal.csv")
        os.makedirs(output_dir, exist_ok=True)
        
        # CSV 表头
        fieldnames = [
            'seq', 'timestamp', 'timestamp_relative', 'frame_id',
            'orientation_x', 'orientation_y', 'orientation_z', 'orientation_w',
            'angular_velocity_x', 'angular_velocity_y', 'angular_velocity_z',
            'angular_acceleration_x', 'angular_acceleration_y', 'angular_acceleration_z',
            'linear_acceleration_x', 'linear_acceleration_y', 'linear_acceleration_z',
            'linear_acceleration_world_x', 'linear_acceleration_world_y', 'linear_acceleration_world_z',
            'linear_velocity_world_x', 'linear_velocity_world_y', 'linear_velocity_world_z',
            'linear_velocity_xy_magnitude'
        ]
        
        # 初始化
        first_timestamp = self.imu_data[0].timestamp
        prev_t = self.imu_data[0].timestamp
        prev_w = self.imu_data[0].angular_velocity
        vx_world, vy_world, vz_world = 0.0, 0.0, 0.0
        
        total_skipped = 0
        
        with open(csv_path, 'w', newline='') as f:
            writer = csv.DictWriter(f, fieldnames=fieldnames)
            writer.writeheader()
            
            for i, data in enumerate(self.imu_data):
                t = data.timestamp
                dt = t - prev_t if i > 0 else 0.0
                w = data.angular_velocity
                
                # --- 角速度相关 ---
                if i > 0:
                    if dt < MIN_DT:
                        # 时间间隔太小，跳过计算
                        angular_accel = [0.0, 0.0, 0.0]
                        total_skipped += 1
                    else:
                        angular_accel = [
                            (w[0] - prev_w[0]) / dt,
                            (w[1] - prev_w[1]) / dt,
                            (w[2] - prev_w[2]) / dt
                        ]
                else:
                    angular_accel = [0.0, 0.0, 0.0]
                
                # --- 线加速度相关 ---
                # sensor 帧下的加速度（乘以 G 得到 m/s²）
                a_sensor = [
                    data.linear_acceleration[0] * gravity,
                    data.linear_acceleration[1] * gravity,
                    data.linear_acceleration[2] * gravity
                ]
                
                # 转换到世界帧
                a_world = self.quat_rotate(data.orientation, a_sensor)
                
                # 重力补偿（假设世界帧 Z 轴向上，重力方向为 -Z）
                a_world[2] -= gravity
                
                # 世界帧下的线速度积分
                if i > 0 and dt >= MIN_DT:
                    vx_world += a_world[0] * dt
                    vy_world += a_world[1] * dt
                    vz_world += a_world[2] * dt
                
                # 计算相对时间戳和 XY 平面速度大小
                timestamp_relative = t - first_timestamp
                velocity_xy_magnitude = (vx_world ** 2 + vy_world ** 2) ** 0.5
                
                row = {
                    'seq': data.seq,
                    'timestamp': t,
                    'timestamp_relative': timestamp_relative,
                    'frame_id': data.frame_id,
                    'orientation_x': data.orientation[0],
                    'orientation_y': data.orientation[1],
                    'orientation_z': data.orientation[2],
                    'orientation_w': data.orientation[3],
                    'angular_velocity_x': w[0],
                    'angular_velocity_y': w[1],
                    'angular_velocity_z': w[2],
                    'angular_acceleration_x': angular_accel[0],
                    'angular_acceleration_y': angular_accel[1],
                    'angular_acceleration_z': angular_accel[2],
                    'linear_acceleration_x': a_sensor[0],
                    'linear_acceleration_y': a_sensor[1],
                    'linear_acceleration_z': a_sensor[2],
                    'linear_acceleration_world_x': a_world[0],
                    'linear_acceleration_world_y': a_world[1],
                    'linear_acceleration_world_z': a_world[2],
                    'linear_velocity_world_x': vx_world,
                    'linear_velocity_world_y': vy_world,
                    'linear_velocity_world_z': vz_world,
                    'linear_velocity_xy_magnitude': velocity_xy_magnitude
                }
                writer.writerow(row)
                
                # 更新上一帧数据
                prev_t = t
                prev_w = w
        
        if total_skipped > 0:
            logger.warning(f"共跳过 {total_skipped} 个时间间隔过小的数据点")
        
        logger.success(f"已生成（含角加速度+世界帧线速度）: {csv_path} (共 {len(self.imu_data)} 帧)")
        return csv_path


"""
底盘IMU测试
"""    
class ChassisMoveTester:

    def __init__(self, rosnode_name: str = 'ChassisMoveTester', record_vel: bool = True):
        """
        Args:
            rosnode_name (str): 节点名称，默认为 'ChassisMoveTester'
            record_vel (bool): 是否同时录制 calib_vel 话题，默认 True
        """
        # 订阅器：用于录制IMU数据
        self.imu_subscriber = ChassisSubscriber(rosnode_name)
        logger.info("Chassis Move Tester 创建成功")

        logger.info("创建底盘 IMU 订阅器")
        self.imu_subscriber.agv_imu_start()
        
        # 如果需要录制速度指令，启动 calib_vel 订阅
        self._record_vel = record_vel
        if self._record_vel:
            logger.info("创建底盘 calib_vel 订阅器")
            self.imu_subscriber.calib_vel_start()
        
        # 发布器：用于发布移动指令
        self._publisher = ChassisTopicPublisher(rosnode_name)
        self.move_puber = self._publisher.create_moving_publisher(timeout=2.0)
        logger.info("创建底盘移动指令发布器")
        
        # 录制相关初始化
        self._recording_lock = threading.Lock()
        self._recording_active = False
        self._recording_buffer = []
        self._recording_thread = None
        self._recording_output_path = None

    def _prase_chassis_imu(self, imu) -> Union[dict, List[dict]]:
        """
        解析 AGV IMU 数据帧
        
        Args:
            imu: 单帧IMU数据或多帧IMU数据列表
                - 单帧: 可以是 ROS Imu 消息对象，或者 {'timestamp': rospy.Time, 'imu_msg': sensor_msgs.msg.Imu}
                - 多帧: ROS Imu 消息对象列表，或者 [{'timestamp': rospy.Time, 'imu_msg': sensor_msgs.msg.Imu}, ...]
        Returns:
            解析后的字典或字典列表，包含以下键:
            - seq: 序列号
            - timestamp: datetime对象（真实时间）
            - frame_id: 帧ID
            - orientation: 四元数 dict (x, y, z, w)
            - orientation_covariance: 9元素列表
            - angular_velocity: 角速度 dict (x, y, z)
            - angular_velocity_covariance: 9元素列表
            - linear_acceleration: 线加速度 dict (x, y, z)
            - linear_acceleration_covariance: 9元素列表
        """
        def _parse_single_frame(frame) -> dict:
            """解析单帧IMU数据"""
            # 检查是否是字典格式（包含 'imu_msg' 键）
            if isinstance(frame, dict) and 'imu_msg' in frame:
                msg = frame['imu_msg']
            else:
                # 直接是ROS Imu消息对象
                msg = frame
            
            header = msg.header
            
            # 转换时间戳为datetime对象
            # ROS时间戳：secs + nsecs/1e9
            timestamp = datetime.fromtimestamp(header.stamp.secs + header.stamp.nsecs / 1e9)
            
            return {
                'seq': header.seq,
                'timestamp': timestamp,
                'frame_id': header.frame_id,
                'orientation': {
                    'x': msg.orientation.x,
                    'y': msg.orientation.y,
                    'z': msg.orientation.z,
                    'w': msg.orientation.w
                },
                'orientation_covariance': list(msg.orientation_covariance),
                'angular_velocity': {
                    'x': msg.angular_velocity.x,
                    'y': msg.angular_velocity.y,
                    'z': msg.angular_velocity.z
                },
                'angular_velocity_covariance': list(msg.angular_velocity_covariance),
                'linear_acceleration': {
                    'x': msg.linear_acceleration.x,
                    'y': msg.linear_acceleration.y,
                    'z': msg.linear_acceleration.z
                },
                'linear_acceleration_covariance': list(msg.linear_acceleration_covariance)
            }
        
        if isinstance(imu, list):
            return [_parse_single_frame(frame) for frame in imu]
        else:
            return _parse_single_frame(imu)

    def _parse_chassis_vel(self, vel) -> Union[dict, List[dict]]:
        """
        解析 calib_vel（Twist）数据帧
        
        Args:
            vel: 单帧calib_vel数据或多帧calib_vel数据列表
                - 单帧: 可以是 ROS Twist 消息对象，或者 {'timestamp': rospy.Time, 'twist_msg': geometry_msgs.msg.Twist}
                - 多帧: ROS Twist 消息对象列表，或者 [{'timestamp': rospy.Time, 'twist_msg': geometry_msgs.msg.Twist}, ...]
        Returns:
            解析后的字典或字典列表，包含以下键:
            - timestamp: datetime对象（真实时间）
            - linear_x: X方向线速度
            - linear_y: Y方向线速度
            - linear_z: Z方向线速度
            - angular_x: X方向角速度
            - angular_y: Y方向角速度
            - angular_z: Z方向角速度
        """
        def _parse_single_frame(frame) -> dict:
            """解析单帧calib_vel数据"""
            # 检查是否是字典格式（包含 'twist_msg' 键）
            if isinstance(frame, dict) and 'twist_msg' in frame:
                msg = frame['twist_msg']
                timestamp_ros = frame.get('timestamp')
            else:
                # 直接是ROS Twist消息对象
                msg = frame
                timestamp_ros = None
            
            # 获取时间戳
            if timestamp_ros is not None:
                # 使用存储的 rospy.Time 对象
                timestamp = datetime.fromtimestamp(timestamp_ros.to_sec())
            else:
                # 使用当前时间（兼容旧版本）
                timestamp = datetime.now()
            
            return {
                'timestamp': timestamp,
                'linear_x': msg.linear.x,
                'linear_y': msg.linear.y,
                'linear_z': msg.linear.z,
                'angular_x': msg.angular.x,
                'angular_y': msg.angular.y,
                'angular_z': msg.angular.z
            }
        
        if isinstance(vel, list):
            return [_parse_single_frame(frame) for frame in vel]
        else:
            return _parse_single_frame(vel)

    def get_parsed_chassis_vel(self, count: int = 1) -> Union[dict, List[dict]]:
        """
        获得解析后的底盘 calib_vel 数据
        
        Args:
            count (int): 要获取的calib_vel数据帧数，默认1
        
        Returns:
            如果count=1，返回单帧解析后的字典
            如果count>1，返回多帧解析后的字典列表
            字典包含键: timestamp, linear_x, linear_y, linear_z, angular_x, angular_y, angular_z
        """
        vel = self.imu_subscriber.get_recent_calib_vel(count)
        return self._parse_chassis_vel(vel)

    def get_parsed_chassis_imu(self, count: int = 1) -> Union[dict, List[dict]]:
        """
        获得解析后的底盘 IMU 数据
        
        Args:
            count (int): 要获取的IMU数据帧数，默认1
        
        Returns:
            如果count=1，返回单帧解析后的字典
            如果count>1，返回多帧解析后的字典列表
            字典包含键: seq, timestamp, frame_id, orientation, orientation_covariance,
            angular_velocity, angular_velocity_covariance, linear_acceleration, 
            linear_acceleration_covariance
        """
        imu = self.imu_subscriber.get_recent_agv_imu(count)
        return self._prase_chassis_imu(imu)

    def start_recording(self, output_path: str):
        """
        启动IMU数据录制
        使用后台线程持续收集IMU数据，直到调用stop_recording()
        Args:
            output_path (str): 输出路径
                - 如果是目录: 停止录制时自动生成时间戳_imu.bag
                - 如果是完整路径: 直接使用
        Raises:
            RuntimeError: 如果已在录制中
        """
        if self._recording_active:
            logger.warning("录制已在进行中")
            raise RuntimeError("录制已在进行中，请先调用stop_recording()")
        
        self._recording_active = True
        self._recording_output_path = output_path
        self._recording_buffer = []
        
        # 启动录制工作线程
        self._recording_thread = threading.Thread(
            target=self._recording_worker,
            daemon=True
        )
        self._recording_thread.start()
        logger.info(f"开始录制IMU数据到: {output_path}")

    def _recording_worker(self):
        """录制工作线程，定期从订阅器获取IMU和calib_vel数据并存入缓冲区"""
        while self._recording_active:
            try:
                # 获取最新的IMU数据
                imu_data = self.imu_subscriber.get_recent_agv_imu(1)
                if imu_data:
                    if not isinstance(imu_data, list):
                        imu_data = [imu_data]
                    with self._recording_lock:
                        self._recording_buffer.extend(imu_data)
                
                # 获取最新的calib_vel数据（如果启用录制）
                if self._record_vel:
                    vel_data = self.imu_subscriber.get_recent_calib_vel(1)
                    if vel_data:
                        if not isinstance(vel_data, list):
                            vel_data = [vel_data]
                        with self._recording_lock:
                            self._recording_buffer.extend(vel_data)
                
                time.sleep(0.01)  # 10ms轮询间隔
            except Exception as e:
                logger.error(f"录制过程中出错: {e}")
                break

    def stop_recording(self) -> str:
        """
        停止录制并保存数据到ROSbag文件
        
        Returns:
            str: 实际保存的ROSbag文件完整路径
        
        Raises:
            RuntimeError: 如果未在录制状态
        """
        if not self._recording_active:
            logger.warning("未在录制状态")
            raise RuntimeError("未在录制状态，请先调用start_recording()")
        
        # 停止录制线程
        self._recording_active = False
        if self._recording_thread:
            self._recording_thread.join(timeout=2.0)
        
        # 获取录制数据
        output_path = self._recording_output_path
        with self._recording_lock:
            buffer = self._recording_buffer[:]
        
        # 清理录制状态
        self._recording_buffer = []
        self._recording_thread = None
        self._recording_output_path = None
        
        # 处理输出路径
        if os.path.isdir(output_path):
            timestamp = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
            bag_filename = f"{timestamp}_imu.bag"
            full_path = os.path.join(output_path, bag_filename)
        else:
            full_path = output_path
            bag_dir = os.path.dirname(full_path)
            if bag_dir and not os.path.exists(bag_dir):
                os.makedirs(bag_dir, exist_ok=True)
        
        # 写入ROSbag
        with rosbag.Bag(full_path, 'w') as bag:
            for data in buffer:
                if isinstance(data, dict) and 'imu_msg' in data:
                    # IMU 消息：使用存储的 timestamp（已为 rospy.Time 对象）
                    msg = data['imu_msg']
                    timestamp = data.get('timestamp', msg.header.stamp if hasattr(msg, 'header') else rospy.Time.now())
                    bag.write('/zj_humanoid/chassis/agv_imu', msg, timestamp)
                elif isinstance(data, dict) and 'twist_msg' in data:
                    # calib_vel 消息：使用存储的 timestamp
                    msg = data['twist_msg']
                    timestamp = data.get('timestamp', rospy.Time.now())
                    bag.write('/zj_humanoid/chassis/calib_vel', msg, timestamp)
                else:
                    # 原始消息对象（兼容旧版本）
                    msg = data
                    if hasattr(msg, '_type'):
                        if msg._type == 'sensor_msgs/Imu':
                            bag.write('/zj_humanoid/chassis/agv_imu', msg, msg.header.stamp)
                        elif msg._type == 'geometry_msgs/Twist':
                            bag.write('/zj_humanoid/chassis/calib_vel', msg, rospy.Time.now())
        
        logger.info(f"录制已停止，保存{len(buffer)}帧IMU数据到: {full_path}")
        return full_path

    def rosbag_to_csv(self, rosbag_path: str, csv_path: str) -> str:
        """
        将ROSbag中的IMU数据解析并导出为CSV文件
        Args:
            rosbag_path (str): ROSbag文件路径
            csv_path (str): CSV输出路径
                - 如果是目录: 自动生成时间戳_imu.csv
                - 如果是完整路径: 直接使用
        Returns:
            str: 实际生成的CSV文件完整路径
        Raises:
            ImportError: 如果rosbag或csv库不可用
            FileNotFoundError: 如果rosbag文件不存在
        """  
        if not os.path.exists(rosbag_path):
            raise FileNotFoundError(f"ROSbag文件不存在: {rosbag_path}")
        
        # 处理CSV输出路径
        if os.path.isdir(csv_path):
            timestamp = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
            csv_filename = f"{timestamp}_imu.csv"
            full_csv_path = os.path.join(csv_path, csv_filename)
        else:
            full_csv_path = csv_path
            csv_dir = os.path.dirname(full_csv_path)
            if csv_dir and not os.path.exists(csv_dir):
                os.makedirs(csv_dir, exist_ok=True)
        
        # 读取rosbag中的IMU消息
        imu_messages = []
        try:
            with rosbag.Bag(rosbag_path, 'r') as bag:
                # 直接读取所有消息并筛选IMU类型（兼容Noetic/Python3.8）
                for topic, msg, _ in bag.read_messages():
                    msg_type = getattr(msg, '_type', None)
                    if msg_type == 'sensor_msgs/Imu':
                        imu_messages.append(msg)
                
                if not imu_messages:
                    logger.warning(f"ROSbag中未找到sensor_msgs/Imu类型的消息: {rosbag_path}")
                    # 创建空CSV文件
                    with open(full_csv_path, 'w', newline='') as f:
                        pass
                    return full_csv_path
        except Exception as e:
            logger.error(f"读取ROSbag文件时出错: {e}")
            raise
        
        if not imu_messages:
            logger.warning(f"ROSbag中未找到sensor_msgs/Imu类型的消息: {rosbag_path}")
            # 创建空CSV文件
            with open(full_csv_path, 'w', newline='') as f:
                pass
            return full_csv_path
        
        # 解析消息（使用现有方法）
        parsed_data = self._prase_chassis_imu(imu_messages)
        
        # 确保是列表
        if not isinstance(parsed_data, list):
            parsed_data = [parsed_data]
        
        # 获取扁平化的CSV表头
        fieldnames = self._get_csv_fieldnames(parsed_data[0] if parsed_data else {})
        
        # 将解析后的数据写入CSV
        with open(full_csv_path, 'w', newline='') as f:
            writer = csv.DictWriter(f, fieldnames=fieldnames)
            writer.writeheader()
            
            for item in parsed_data:
                flattened = self._flatten_imu_dict(item)
                writer.writerow(flattened)
        
        logger.info(f"ROSbag数据已导出到CSV: {full_csv_path} (共{len(parsed_data)}帧)")
        return full_csv_path

    def _get_csv_fieldnames(self, data: dict) -> List[str]:
        """
        获取扁平化的CSV字段名列表
        Args:
            data (dict): 解析后的单帧IMU数据
        Returns:
            List[str]: 扁平化的字段名列表
        """
        fieldnames = []
        for key, value in data.items():
            if isinstance(value, dict):
                for sub_key in value.keys():
                    fieldnames.append(f"{key}_{sub_key}")
            elif isinstance(value, list):
                for i in range(len(value)):
                    fieldnames.append(f"{key}_{i}")
            else:
                fieldnames.append(key)
        return fieldnames

    def _flatten_imu_dict(self, data: dict) -> dict:
        """
        将嵌套的IMU数据字典扁平化为一维字典, 用于CSV写入
        Args:
            data (dict): 解析后的IMU数据字典
        Returns:
            dict: 扁平化的字典
        """
        flattened = {}
        for key, value in data.items():
            if isinstance(value, dict):
                for sub_key, sub_value in value.items():
                    flattened[f"{key}_{sub_key}"] = self._format_csv_value(sub_value)
            elif isinstance(value, list):
                for i, item in enumerate(value):
                    flattened[f"{key}_{i}"] = self._format_csv_value(item)
            else:
                flattened[key] = self._format_csv_value(value)
        return flattened

    def _format_csv_value(self, value):
        """
        格式化值以便写入CSV，特别处理datetime对象保留毫秒精度
        
        Args:
            value: 任意类型的值
        
        Returns:
            格式化后的值
        """
        if isinstance(value, datetime):
            # 格式化为包含毫秒的字符串：YYYY-MM-DD HH:MM:SS.sss
            return value.strftime("%Y-%m-%d %H:%M:%S.%f")[:-3]
        return value
    
    def moving_cmd(self, x: float, y: float, z: float):
        """
        单次发布移动指令
        Args:
            x (float): X方向线速度
            y (float): Y方向线速度
            z (float): Z方向角速度
        Returns:
            bool: 是否发布成功
        """
        if self.move_puber is None:
            logger.error("底盘移动指令发布器未创建")
            return False
        return self._publisher.publish_moving_cmd(x, y, z)

    def start_moving(self, x: float, y: float, z: float, duration: float, 
                       rate_hz: float = 20.0, smooth_stop: bool = True, brake_time: float = 2):
        """
        持续发布移动指令
        Args:
            x (float): X方向线速度
            y (float): Y方向线速度
            z (float): Z方向角速度
            duration (float): 持续时间（秒）
            rate_hz (float): 发布频率（Hz），默认20
            smooth_stop (bool): 是否启用平滑停止，默认True
            brake_time (float): 刹车时间（秒），默认2
        """
        # 匀速运动阶段
        start_time = time.time()
        rate = rospy.Rate(rate_hz)
        while not rospy.is_shutdown() and (time.time() - start_time) < duration:
            self.moving_cmd(x, y, z)
            rate.sleep()
        
        # 停止阶段
        if smooth_stop:
            self._smooth_stop(x, y, z, rate_hz, brake_time)
        else:
            self.moving_cmd(0, 0, 0)

    def _smooth_stop(self, x: float, y: float, z: float, rate_hz: float, brake_time: float):
        """
        平滑停止（线性减速）
        Args:
            x (float): X方向当前速度
            y (float): Y方向当前速度
            z (float): Z方向当前角速度
            rate_hz (float): 发布频率（Hz）
            brake_time (float): 刹车时间（秒）
        """
        steps = int(brake_time * rate_hz)
        rate = rospy.Rate(rate_hz)
        
        for i in range(steps):
            if rospy.is_shutdown():
                break
            progress = float(i) / steps
            # 线性插值，速度从当前值降到0
            current_x = x * (1.0 - progress)
            current_y = y * (1.0 - progress)
            current_z = z * (1.0 - progress)
            self.moving_cmd(current_x, current_y, current_z)
            rate.sleep()
        
        # 最后强制发0
        self.moving_cmd(0, 0, 0)
        rospy.sleep(0.1)
        self.moving_cmd(0, 0, 0)


