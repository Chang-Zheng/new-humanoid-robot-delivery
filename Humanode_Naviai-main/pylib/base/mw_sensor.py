# -*- coding: utf-8 -*-
import os
import sys
import time
import threading
import select
import termios
import tty
import rospy
import rosservice
import cv2
import tifffile
import numpy as np
from cv_bridge import CvBridge
from loguru import logger
from collections import deque
from datetime import datetime
from typing import Optional, Callable, Union
from sensor_msgs.msg import CameraInfo, CompressedImage, Image, Imu
from ..common import ROSServiceCaller
from ..common import ROSTopicSubscriber


"""
ROS标准消息类型sensor_msg: Image/CompressedImage订阅监控器
"""
class ImageTopicMonitor:
    def __init__(self, topic: str, name: str = "Camera", msg_type: Optional[type] = None,
                 window_sec: float = 2.0, print_interval: float = 0.3,
                 image_type: str = "color",
                 custom_callback: Optional[Callable[[CompressedImage], None]] = None):
        """
        Args:
            topic: ROS topic 名称
            name: 显示名称
            msg_type: 消息类型, None 表示自动检测
            window_sec: 统计窗口时长 (秒) 
            print_interval: 刷新间隔 (秒) 
            image_type: 图像类型 ('color', 'depth', 'aligned_depth')
            custom_callback: 自定义回调函数, 接收每帧消息
        """
        self.topic = topic
        self.name = name
        self.window_sec = window_sec
        self.print_interval = print_interval
        self.image_type = image_type
        self.custom_callback = custom_callback

        # 自动检测消息类型
        if msg_type is None:
            self.msg_type = self._detect_message_type()
        else:
            self.msg_type = msg_type

        self.is_compressed = (self.msg_type == CompressedImage)

        # CV Bridge (用于 Image 类型保存) 
        self.bridge = CvBridge()

        # 统计数据
        self.ts_queue = deque()
        self.total_count = 0
        self.drop_count = 0
        self.last_seq = None
        self.last_msg = None
        self.last_stamp = 0.0
        self.last_recv_time = 0.0
        self.last_delay_ms = 0.0

        # 图像信息
        self.last_frame_id = ""
        self.last_width = 0
        self.last_height = 0
        self.last_encoding = ""  # Image: bgr8/rgb8/mono8, CompressedImage: jpeg/png

        self.lock = threading.Lock()

        # 图像保存配置
        self._save_enabled = False
        self._save_dir = None

        # 控制线程
        self._stop = threading.Event()
        self._printer_thread = None
        self._key_thread = None

        # 终端配置
        self._tty_enabled = sys.stdin.isatty()
        self._stdin_fd = None
        self._stdin_attr = None
        if self._tty_enabled:
            self._stdin_fd = sys.stdin.fileno()

        # ROS 订阅者
        self.sub = rospy.Subscriber(self.topic, self.msg_type, self._callback, queue_size=1)
        logger.info(f"初始化监控器: topic={topic}, type={self.msg_type.__name__}, image_type={image_type}")

    def _detect_message_type(self) -> type:
        """
        自动检测 topic 的消息类型
        """
        try:
            topic_type = rospy.get_published_topics()
            for topic_name, msg_type_str in topic_type:
                if topic_name == self.topic:
                    if "CompressedImage" in msg_type_str:
                        return CompressedImage
                    elif "Image" in msg_type_str:
                        return Image
            # 默认尝试 CompressedImage
            logger.warning(f"无法检测 {self.topic} 类型, 默认使用 CompressedImage")
            return CompressedImage
        except Exception as e:
            logger.warning(f"检测消息类型失败: {e}, 默认使用 CompressedImage")
            return CompressedImage

    def enable_save(self, output_dir: str):
        """
        启用图像保存功能
        """
        self._save_enabled = True
        self._save_dir = output_dir
        os.makedirs(output_dir, exist_ok=True)

    def disable_save(self):
        """
        禁用图像保存功能
        """
        self._save_enabled = False

    def _callback(self, msg):
        """ROS 回调函数 (处理 Image 和 CompressedImage) """
        recv_time = time.time()

        with self.lock:
            # 更新计数
            self.total_count += 1
            self.last_msg = msg
            self.last_seq = msg.header.seq
            self.last_frame_id = msg.header.frame_id

            # 时间戳
            self.last_stamp = msg.header.stamp.to_sec()
            self.last_recv_time = recv_time
            self.last_delay_ms = (recv_time - self.last_stamp) * 1000.0

            # ✅ 根据消息类型提取不同字段
            if self.is_compressed:
                # CompressedImage 类型
                self.last_encoding = msg.format  # jpeg/png
                self.last_width = 0  # 压缩图像需要解码才知道尺寸
                self.last_height = 0
            else:
                # Image 类型
                self.last_encoding = msg.encoding  # bgr8/rgb8/mono8 等
                self.last_width = msg.width
                self.last_height = msg.height

            # 检测丢帧
            if self.last_seq is not None:
                if self.last_seq > 0:
                    expected_seq = (self.last_seq - 1) % (2 ** 32)  # 处理序列号溢出
                    if self.last_seq != expected_seq + 1:
                        drop = self.last_seq - expected_seq - 1
                        if drop > 0:
                            self.drop_count += drop

            # 更新时间队列 (用于计算频率) 
            self.ts_queue.append(recv_time)
            while self.ts_queue and (recv_time - self.ts_queue[0]) > self.window_sec:
                self.ts_queue.popleft()

        # 自定义回调
        if self.custom_callback:
            try:
                self.custom_callback(msg)
            except Exception as e:
                logger.error(f"自定义回调异常: {e}")

    def start(self, enable_display: bool = True, enable_keyboard: bool = True):
        """
        启动监控
        Args:
            enable_display: 是否启用终端状态显示
            enable_keyboard: 是否启用键盘监听 (需要 TTY) 
        """
        if enable_display:
            self._printer_thread = threading.Thread(target=self._printer_loop, daemon=True)
            self._printer_thread.start()

        if enable_keyboard and self._tty_enabled:
            self._enable_cbreak()
            self._key_thread = threading.Thread(target=self._key_loop, daemon=True)
            self._key_thread.start()

    def stop(self):
        """停止监控"""
        self._stop.set()
        if self._tty_enabled:
            self._restore_tty()

    def get_stats(self) -> dict:
        """
        获取当前统计信息
        Returns:
            字典包含: rate_hz, total_count, drop_count, seq, stamp,
                     recv_time, delay_ms, frame_id, width, height, encoding
        """
        with self.lock:
            n = len(self.ts_queue)
            if n >= 2:
                duration = self.ts_queue[-1] - self.ts_queue[0]
                rate = (n - 1) / duration if duration > 0 else 0.0
            else:
                rate = 0.0

            return {
                'rate_hz': rate,
                'total_count': self.total_count,
                'drop_count': self.drop_count,
                'seq': self.last_seq if self.last_seq is not None else 0,
                'stamp': self.last_stamp,
                'recv_time': self.last_recv_time,
                'delay_ms': self.last_delay_ms,
                'frame_id': self.last_frame_id,
                'width': self.last_width,
                'height': self.last_height,
                'encoding': self.last_encoding,
            }

    def save_current_frame(self, filename: Optional[str] = None) -> bool:
        """
        保存当前帧
        - 彩色图 (color): 保存为 PNG
        - 深度图 (depth/aligned_depth): 保存 TIFF原始数据 + PNG伪彩色

        Args:
            filename: 可选文件名基础名 (不含扩展名) , 不指定则自动生成
        Returns:
            是否保存成功
        """
        if not self._save_enabled:
            logger.warning("截图功能未启用, 请先调用 enable_save()")
            return False

        with self.lock:
            msg = self.last_msg
            seq = self.last_seq

        if msg is None:
            return False

        # ✅ 生成基础文件名
        if filename is None:
            ts = datetime.now().strftime("%H_%M_%S_%f")[:-3]
            base_filename = f"{self.name}_seq{seq}_{ts}"
        else:
            base_filename = filename

        # ✅ 判断是否为深度图
        is_depth = self.image_type in ['depth', 'aligned']

        try:
            # 解码图像为 OpenCV 格式
            if self.is_compressed:
                # CompressedImage 解码
                np_arr = np.frombuffer(msg.data, np.uint8)
                cv_image = cv2.imdecode(np_arr, cv2.IMREAD_UNCHANGED)
            else:
                # Image 类型转换
                if not self.bridge:
                    logger.error("cv_bridge 不可用")
                    return False
                cv_image = self.bridge.imgmsg_to_cv2(msg, desired_encoding="passthrough")

            if cv_image is None:
                logger.error("图像解码失败")
                return False

            # ✅ 根据图像类型保存
            if is_depth:
                # 深度图: 保存 TIFF原始 + PNG伪彩
                self._save_depth_image(cv_image, base_filename)
            else:
                # 彩色图: 保存 PNG
                self._save_color_image(cv_image, base_filename)

            return True

        except Exception as e:
            logger.error(f"保存图像失败: {e}")
            import traceback
            traceback.print_exc()
            return False

    def _save_color_image(self, cv_image, base_filename: str):
        """保存彩色图像为PNG"""
        png_path = os.path.join(self._save_dir, f"{base_filename}.png")

        # 转换为 BGR (OpenCV标准) 
        if len(cv_image.shape) == 2:
            # 单通道图像
            cv2.imwrite(png_path, cv_image)
        elif cv_image.shape[2] == 3:
            # 3通道图像, 可能是RGB需要转BGR
            cv2.imwrite(png_path, cv_image)
        else:
            cv2.imwrite(png_path, cv_image)

        logger.info(f"✓ 彩色图已保存: {png_path}")

    def _save_depth_image(self, depth_image, base_filename: str):
        """
        保存深度图像
        - TIFF格式: 原始深度数据
        - PNG格式: 伪彩色可视化
        """
        tiff_path = os.path.join(self._save_dir, f"{base_filename}.tiff")
        png_vis_path = os.path.join(self._save_dir, f"{base_filename}_vis.png")

        # 1. 保存 TIFF 原始数据
        tifffile.imwrite(tiff_path, depth_image)
        logger.info(f"✓ 深度图(TIFF)已保存: {tiff_path}")

        # 2. 生成伪彩色可视化并保存为PNG
        # 归一化到 0-255
        depth_min = np.min(depth_image)
        depth_max = np.max(depth_image)

        if depth_max > depth_min:
            depth_norm = ((depth_image - depth_min) / (depth_max - depth_min) * 255).astype(np.uint8)
        else:
            depth_norm = np.zeros_like(depth_image, dtype=np.uint8)

        # 应用伪彩色映射
        depth_colormap = cv2.applyColorMap(depth_norm, cv2.COLORMAP_JET)
        cv2.imwrite(png_vis_path, depth_colormap)

        logger.info(f"✓ 深度图(伪彩PNG)已保存: {png_vis_path}")
        logger.info(f"  深度范围: {depth_min:.2f} ~ {depth_max:.2f}")

    def _enable_cbreak(self):
        try:
            self._stdin_attr = termios.tcgetattr(self._stdin_fd)
            tty.setcbreak(self._stdin_fd)
        except Exception:
            self._tty_enabled = False

    def _restore_tty(self):
        try:
            if self._stdin_attr is not None:
                termios.tcsetattr(self._stdin_fd, termios.TCSADRAIN, self._stdin_attr)
        except Exception:
            pass

    def _key_loop(self):
        """键盘监听循环"""
        while not rospy.is_shutdown() and not self._stop.is_set():
            try:
                rlist, _, _ = select.select([sys.stdin], [], [], 0.1)
            except Exception:
                break
            if rlist:
                ch = sys.stdin.read(1)
                if not ch:
                    continue
                if ch.lower() == 's':
                    saved = self.save_current_frame()
                    note = "✓ 已保存截图" if saved else "✗ 暂无可保存的帧"
                    print("\n" + "=" * 80)
                    print(note)
                    print("=" * 80)

    def _printer_loop(self):
        """打印线程: 定期刷新显示"""
        while not self._stop.is_set():
            time.sleep(self.print_interval)

            stats = self.get_stats()

            # 构建显示内容
            lines = []
            lines.append("=" * 80)
            lines.append(f"{'图像监控 - ' + self.name:^80}")
            lines.append("=" * 80)
            lines.append(f"Topic        : {self.topic}")
            lines.append(f"Type         : {self.msg_type.__name__}")
            lines.append(f"Frame ID     : {stats['frame_id']}")

            if self.is_compressed:
                lines.append(f"Resolution   : 需解码获取")
                lines.append(f"Encoding     : {stats['encoding']}")
            else:
                lines.append(f"Resolution   : {stats['width']}x{stats['height']}")
                lines.append(f"Encoding     : {stats['encoding']}")

            lines.append("-" * 80)
            lines.append(f"总帧数       : {stats['total_count']}")
            lines.append(f"丢帧数       : {stats['drop_count']}")
            lines.append(f"当前序列号   : {stats['seq']}")
            lines.append(f"帧率 (Hz)    : {stats['rate_hz']:.2f}")
            lines.append("-" * 80)
            lines.append(f"时间戳       : {stats['stamp']:.6f} s")
            lines.append(f"接收时刻     : {stats['recv_time']:.6f} s")
            lines.append(f"传输延迟     : {stats['delay_ms']:.2f} ms")
            lines.append("=" * 80)

            if self._save_enabled:
                lines.append("按 S 键保存当前帧截图 | 按 Ctrl+C 退出")
            else:
                lines.append("按 Ctrl+C 退出")

            lines.append("=" * 80)

            # 清屏并打印
            if self._tty_enabled:
                print("\033[2J\033[H", end="")

            print("\n".join(lines))
            sys.stdout.flush()


"""
ROS标准消息类型sensor_msgs/Imu订阅监控器
"""
class IMUTopicMonitor:
    def __init__(self, topic: str, name: str = "IMU",
                 window_sec: float = 2.0, print_interval: float = 0.3,
                 custom_callback: Optional[Callable[[Imu], None]] = None):
        """
        Args:
            topic: ROS topic 名称
            name: 显示名称
            window_sec: 统计窗口时长 (秒) 
            print_interval: 刷新间隔 (秒) 
            custom_callback: 自定义回调函数
        """
        self.topic = topic
        self.name = name
        self.window_sec = window_sec
        self.print_interval = print_interval
        self.custom_callback = custom_callback

        # 统计数据
        self.ts_queue = deque()
        self.total_count = 0
        self.last_seq = None
        self.last_stamp = 0.0
        self.last_recv_time = 0.0
        self.last_delay_ms = 0.0

        # IMU 数据
        self.last_frame_id = ""
        self.last_orientation = (0.0, 0.0, 0.0, 0.0)  # x, y, z, w
        self.last_angular_velocity = (0.0, 0.0, 0.0)  # x, y, z
        self.last_linear_acceleration = (0.0, 0.0, 0.0)  # x, y, z

        self.lock = threading.Lock()

        # 控制线程
        self._stop = threading.Event()
        self._printer_thread = None

        # 终端配置
        self._tty_enabled = sys.stdin.isatty()

        # ROS 订阅者
        self.sub = rospy.Subscriber(self.topic, Imu, self._callback, queue_size=10)

        logger.info(f"初始化IMU监控器: topic={topic}")

    def _callback(self, msg: Imu):
        """ROS 回调函数"""
        recv_time = time.time()

        with self.lock:
            # 更新计数
            self.total_count += 1
            self.last_seq = msg.header.seq
            self.last_frame_id = msg.header.frame_id
            self.last_stamp = msg.header.stamp.to_sec()
            self.last_recv_time = recv_time
            self.last_delay_ms = (recv_time - self.last_stamp) * 1000.0

            # 提取IMU数据
            self.last_orientation = (
                msg.orientation.x,
                msg.orientation.y,
                msg.orientation.z,
                msg.orientation.w
            )

            self.last_angular_velocity = (
                msg.angular_velocity.x,
                msg.angular_velocity.y,
                msg.angular_velocity.z
            )

            self.last_linear_acceleration = (
                msg.linear_acceleration.x,
                msg.linear_acceleration.y,
                msg.linear_acceleration.z
            )

            # 更新时间队列
            self.ts_queue.append(recv_time)
            while self.ts_queue and (recv_time - self.ts_queue[0]) > self.window_sec:
                self.ts_queue.popleft()

        # 自定义回调
        if self.custom_callback:
            try:
                self.custom_callback(msg)
            except Exception as e:
                logger.error(f"自定义回调异常: {e}")

    def get_stats(self) -> dict:
        """获取统计信息"""
        with self.lock:
            # 计算频率
            n = len(self.ts_queue)
            if n > 1:
                dt = self.ts_queue[-1] - self.ts_queue[0]
                rate_hz = (n - 1) / dt if dt > 0 else 0.0
            else:
                rate_hz = 0.0

            # 计算欧拉角 (从四元数) 
            roll, pitch, yaw = self._quaternion_to_euler(*self.last_orientation)

            return {
                'total_count': self.total_count,
                'seq': self.last_seq or 0,
                'frame_id': self.last_frame_id,
                'rate_hz': rate_hz,
                'stamp': self.last_stamp,
                'recv_time': self.last_recv_time,
                'delay_ms': self.last_delay_ms,
                'orientation': self.last_orientation,
                'angular_velocity': self.last_angular_velocity,
                'linear_acceleration': self.last_linear_acceleration,
                'roll': roll,
                'pitch': pitch,
                'yaw': yaw,
            }

    @staticmethod
    def _quaternion_to_euler(x, y, z, w):
        """四元数转欧拉角 (roll, pitch, yaw) 单位: 度"""
        import math

        # Roll (x-axis rotation)
        sinr_cosp = 2 * (w * x + y * z)
        cosr_cosp = 1 - 2 * (x * x + y * y)
        roll = math.atan2(sinr_cosp, cosr_cosp)

        # Pitch (y-axis rotation)
        sinp = 2 * (w * y - z * x)
        if abs(sinp) >= 1:
            pitch = math.copysign(math.pi / 2, sinp)
        else:
            pitch = math.asin(sinp)

        # Yaw (z-axis rotation)
        siny_cosp = 2 * (w * z + x * y)
        cosy_cosp = 1 - 2 * (y * y + z * z)
        yaw = math.atan2(siny_cosp, cosy_cosp)

        # 转换为度
        return math.degrees(roll), math.degrees(pitch), math.degrees(yaw)

    def start(self):
        """启动监控 (启动打印线程) """
        if self._printer_thread is not None:
            logger.warning("监控已在运行")
            return

        self._stop.clear()
        self._printer_thread = threading.Thread(target=self._printer_loop, daemon=True)
        self._printer_thread.start()
        logger.info(f"{self.name} 监控已启动")

    def stop(self):
        """停止监控"""
        self._stop.set()
        if self._printer_thread:
            self._printer_thread.join(timeout=1.0)
            self._printer_thread = None

        logger.info(f"{self.name} 监控已停止")

    def _printer_loop(self):
        """打印线程: 定期刷新显示"""
        while not self._stop.is_set():
            time.sleep(self.print_interval)

            stats = self.get_stats()

            # 构建显示内容
            lines = []
            lines.append("=" * 80)
            lines.append(f"{'IMU 监控 - ' + self.name:^80}")
            lines.append("=" * 80)
            lines.append(f"Topic        : {self.topic}")
            lines.append(f"Frame ID     : {stats['frame_id']}")
            lines.append("-" * 80)
            lines.append(f"总帧数       : {stats['total_count']}")
            lines.append(f"当前序列号   : {stats['seq']}")
            lines.append(f"频率 (Hz)    : {stats['rate_hz']:.2f}")
            lines.append("-" * 80)

            # 姿态 (欧拉角) 
            lines.append(f"姿态 (度):")
            lines.append(f"  Roll       : {stats['roll']:>8.2f}°")
            lines.append(f"  Pitch      : {stats['pitch']:>8.2f}°")
            lines.append(f"  Yaw        : {stats['yaw']:>8.2f}°")
            lines.append("-" * 80)

            # 角速度
            gyro = stats['angular_velocity']
            lines.append(f"角速度 (rad/s):")
            lines.append(f"  X          : {gyro[0]:>8.3f}")
            lines.append(f"  Y          : {gyro[1]:>8.3f}")
            lines.append(f"  Z          : {gyro[2]:>8.3f}")
            lines.append("-" * 80)

            # 加速度
            acc = stats['linear_acceleration']
            lines.append(f"加速度 (m/s²):")
            lines.append(f"  X          : {acc[0]:>8.3f}")
            lines.append(f"  Y          : {acc[1]:>8.3f}")
            lines.append(f"  Z          : {acc[2]:>8.3f}")
            lines.append("-" * 80)

            lines.append(f"时间戳       : {stats['stamp']:.6f} s")
            lines.append(f"接收时刻     : {stats['recv_time']:.6f} s")
            lines.append(f"传输延迟     : {stats['delay_ms']:.2f} ms")
            lines.append("=" * 80)
            lines.append("按 Ctrl+C 退出")
            lines.append("=" * 80)

            # 清屏并打印
            if self._tty_enabled:
                print("\033[H\033[J", end="")

            print("\n".join(lines))
            sys.stdout.flush()

    def __enter__(self):
        """上下文管理器入口"""
        self.start()
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        """上下文管理器退出"""
        self.stop()


"""
相机服务调用
"""
class NaviCameraCaller(ROSServiceCaller):
    # 相机配置字典: 相机名 -> 服务地址
    CAMERA_CONFIG = {
        'CAM_A': '/zj_humanoid/sensor/CAM_A/camera_info',
        'CAM_B': '/zj_humanoid/sensor/CAM_B/camera_info',
        'CAM_C': '/zj_humanoid/sensor/CAM_C/camera_info',
        'CAM_D': '/zj_humanoid/sensor/CAM_D/camera_info',
    }

    def __init__(self, rosnode_name: str = 'NaviCameraCaller'):
        """
        相机服务调用器初始化
        Args:
            rosnode_name (str): 节点名称, 默认为 'NaviCameraCaller'
        """
        super().__init__(rosnode_name)
        logger.info("NaviCameraCaller初始化完成")

    def get_camera_info(self, camera_name: str):
        """
        获取导航相机信息 (通用方法) 
        Args:
            camera_name: 相机名称, 如 'CAM_A', 'CAM_B', 'CAM_C', 'CAM_D'
        Returns:
            服务响应信息, 失败返回 False
        """
        # 标准化相机名称
        camera_name = camera_name.upper()
        # 检查相机名称是否有效
        if camera_name not in self.CAMERA_CONFIG:
            logger.error(f"无效的相机名称: {camera_name}, 支持的名称: {list(self.CAMERA_CONFIG.keys())}")
            return False
        # 从配置字典获取服务地址
        service_name = self.CAMERA_CONFIG[camera_name]
        return self._common_caller(service_name)

    def get_all_cameras_info(self):
        """
        获取所有相机信息
        Returns:
            dict: {camera_name: response, ...}, 失败的相机对应值为 False
        """
        results = {}
        for camera_name in self.CAMERA_CONFIG.keys():
            logger.info(f"正在查询 {camera_name} 信息...")
            results[camera_name] = self.get_camera_info(camera_name)
        # 统计成功数量
        success_count = sum(1 for v in results.values() if v is not False)
        logger.info(f"批量查询完成: {success_count}/{len(self.CAMERA_CONFIG)} 成功")
        return results

    def list_cameras(self):
        """
        列出所有可用的相机名称和服务地址
        Returns:
            dict: 相机配置字典
        """
        return self.CAMERA_CONFIG.copy()

    def cama_info(self):
        """获取导航相机CamA信息"""
        return self.get_camera_info('CAM_A')

    def camb_info(self):
        """获取导航相机CamB信息"""
        return self.get_camera_info('CAM_B')

    def camc_info(self):
        """获取导航相机CamC信息"""
        return self.get_camera_info('CAM_C')

    def camd_info(self):
        """获取导航相机CamD信息"""
        return self.get_camera_info('CAM_D')


"""
导航相机订阅器
"""
class NaviCameraSubscriber(ROSTopicSubscriber):
    # 相机话题配置
    CAMERA_TOPICS = {
        "CamA": {
            "raw": "/zj_humanoid/sensor/CAM_A/image_raw",
            "jpg": "/zj_humanoid/sensor/CAM_A/compressed",
        },
        "CamB": {
            "raw": "/zj_humanoid/sensor/CAM_B/image_raw",
            "jpg": "/zj_humanoid/sensor/CAM_B/compressed",
        },
        "CamC": {
            "raw": "/zj_humanoid/sensor/CAM_C/image_raw",
            "jpg": "/zj_humanoid/sensor/CAM_C/compressed",
        },
        "CamD": {
            "raw": "/zj_humanoid/sensor/CAM_D/image_raw",
            "jpg": "/zj_humanoid/sensor/CAM_D/compressed",
        },
    }

    def __init__(self, rosnode_name='NaviCameraSubscriber'):
        """
        导航相机话题订阅器初始化
        Args:
            rosnode_name (str): 节点名称, 默认为 'NaviCameraSubscriber'
        """
        super().__init__(rosnode_name)
        logger.info("NaviCameraSubscriber初始化完成")

    def get_image_once(self, camera_name: str, compressed: bool = True, timeout: float = 5.0):
        """
        获取指定相机的一帧图像 (阻塞式) 
        Args:
            camera_name (str):  相机名称, 可选 "CamA" / "CamB" / "CamC" / "CamD"
            compressed (bool): True=压缩图像 (CompressedImage), False=原始图像 (Image), 默认 True
            timeout (float):  超时时间 (秒) , 默认 5.0
        Returns:
            消息对象, 失败返回 False
        """
        if camera_name not in self.CAMERA_TOPICS:
            logger.error(f"无效的相机名称: {camera_name}, 可选: {list(self.CAMERA_TOPICS.keys())}")
            return False

        topic_key = "jpg" if compressed else "raw"
        topic_name = self.CAMERA_TOPICS[camera_name][topic_key]
        type_str = "JPG" if compressed else "Raw"

        msg = self._common_get_once(topic_name, timeout)
        if msg:
            logger.info(f"获取一次 {camera_name} {type_str} 成功")
            return msg
        else:
            logger.error(f"获取一次 {camera_name} {type_str} 失败")
            return False

    def create_monitor(self, camera_name: str, compressed: bool = True, output_dir: str = None,
                       window_sec: float = 2.0, print_interval: float = 0.3, custom_callback=None):
        """
        创建相机监控器
        Args:
            camera_name (str): 相机名称, 可选 "CamA", "CamB", "CamC", "CamD"
            compressed (bool): True=压缩图像(CompressedImage), False=原始图像(Image)
            output_dir (str): 截图保存目录, None 表示不启用截图
            window_sec (float): 统计窗口时长 (秒) 
            print_interval (float): 刷新间隔 (秒) 
            custom_callback: 自定义回调函数
        Returns:
            CompressedImageMonitor: 监控器对象
            None: 相机名称无效时返回 None

        """
        if camera_name not in self.CAMERA_TOPICS:
            logger.error(f"无效的相机名称: {camera_name}, 可选: {list(self.CAMERA_TOPICS.keys())}")
            return None

        topic_key = "jpg" if compressed else "raw"
        topic_name = self.CAMERA_TOPICS[camera_name][topic_key]
        msg_type = CompressedImage if compressed else Image

        # 检查话题可用性
        if not self._check_topic_availability(topic_name):
            logger.error(f"话题 {topic_name} 不存在")
            return None

        # 创建监控器
        monitor = ImageTopicMonitor(
            topic=topic_name,
            name=camera_name,
            msg_type=msg_type,
            window_sec=window_sec,
            print_interval=print_interval,
            custom_callback=custom_callback
        )
        # 如果指定了输出目录, 启用截图
        if output_dir:
            monitor.enable_save(output_dir)

        type_str = "compressed" if compressed else "raw"
        logger.info(f"已创建 {camera_name} 监控器 (type={type_str}, topic={topic_name})")
        return monitor


"""
导航IMU订阅器
"""
class NaviIMUSubscriber(ROSTopicSubscriber):
    IMU_TOPIC = "/zj_humanoid/sensor/head_imu"

    def __init__(self, rosnode_name='NaviIMUSubscriber'):
        """
        导航相机话题订阅器初始化
        Args:
            rosnode_name (str): 节点名称, 默认为 'NaviIMUSubscriber'
        """
        super().__init__(rosnode_name)
        # 监控器管理
        self.monitor = None
        logger.info("NaviIMUSubscriber初始化完成")

    def get_imu_once(self, timeout: float = 5):
        """
        获取一次 IMU 消息 (阻塞式) 
        Args:
            timeout (float): 超时时间 (秒) , 默认 5.0
        Returns:
            消息对象, 失败返回 False
        """
        return self._common_get_once(self.IMU_TOPIC, timeout)

    def create_monitor(self) -> IMUTopicMonitor:
        """
        创建IMU监控器
        Returns:
            IMUTopicMonitor 实例
        """
        monitor = IMUTopicMonitor(
            topic=self.IMU_TOPIC,
            name="HeadIMU",
            window_sec=2.0,
            print_interval=0.3
        )
        self.monitor = monitor
        logger.info(f"已创建 IMU 监控器 (topic={self.IMU_TOPIC})")
        return monitor


"""
RealSense深度相机订阅器
"""
class RealsenseSubscriber(ROSTopicSubscriber):
    # 子类覆盖此字典, key 固定为以下6个, value 替换为对应的话题路径
    REALSENSE_TOPICS: dict = {}
    # camera_info 类型的 key 集合, 用于校验
    _INFO_KEYS = {'color_info', 'depth_info', 'aligned_info'}
    # 最大缓存大小
    MAX_CACHE_SIZE = 10

    def __init__(self, rosnode_name='RealsenseSubscriber'):
        """
        RealSense深度相机订阅器初始化
        Args:
            rosnode_name (str): 节点名称, 默认为 'RealsenseSubscriber'
        """
        super().__init__(rosnode_name)
        # 监控器管理
        self.monitors: dict = {}
        
        # 图像数据缓存
        self.color_images: deque = deque(maxlen=self.MAX_CACHE_SIZE)
        self.depth_images: deque = deque(maxlen=self.MAX_CACHE_SIZE)
        self.aligned_images: deque = deque(maxlen=self.MAX_CACHE_SIZE)
        
        # 订阅器管理
        self.color_subscriber = None
        self.depth_subscriber = None
        self.aligned_subscriber = None
        
        logger.info("RealsenseSubscriber初始化完成")

    def create_monitor(self, image_type: str, compressed: bool = True, output_dir: Optional[str] = None):
        """
        创建图像监控器
        Args:
            image_type: 图像类型, 可选 'color', 'depth', 'aligned'
            compressed: 是否订阅压缩格式, 默认 True
            output_dir: 截图保存目录, None 表示不启用保存功能
        Returns:
            ImageTopicMonitor 实例, 失败返回 None
        """
        # 检查图像类型
        if image_type not in self.REALSENSE_TOPICS:
            logger.error(f"无效的图像类型: {image_type}, 支持: {list(self.REALSENSE_TOPICS.keys())}")
            return None

        # 构建 topic
        base_topic = self.REALSENSE_TOPICS[image_type]
        topic = base_topic + '/compressed' if compressed else base_topic

        if not self._check_topic_availability(topic):
            logger.error(f"话题 '{topic}' 不可用")
            return None

        # 创建监控器
        monitor = ImageTopicMonitor(
            topic=topic,
            name=f"Realsense_{image_type}",
            msg_type=CompressedImage if compressed else Image,
            window_sec=2.0,
            print_interval=0.3,
            image_type=image_type
        )

        # 如果指定了输出目录, 启用保存功能
        if output_dir:
            monitor.enable_save(output_dir)
            logger.info(f"已启用截图保存: {output_dir}")

        # 保存到管理字典
        key = f"{image_type}_{'compressed' if compressed else 'raw'}"
        self.monitors[key] = monitor
        logger.info(f"已创建 {image_type} 监控器 (compressed={compressed}, topic={topic})")

        return monitor

    def get_camera_info(self, info_type: str, timeout: int = 5):
        """
        获取相机信息 (一次性获取) 
        Args:
            info_type: 信息类型, 可选 'color_info', 'depth_info', 'aligned_info'
            timeout: 超时时间 (秒) , 默认 5
        Returns:
            CameraInfo 消息对象, 失败返回 False
        """
        if info_type not in self._INFO_KEYS:
            logger.error(f"无效的信息类型: {info_type}, 支持: {sorted(self._INFO_KEYS)}")
            return False

        msg = self._common_get_once(self.REALSENSE_TOPICS[info_type], timeout)
        if msg:
            logger.info(f"获取 {info_type} 成功")
            return msg
        else:
            logger.error(f"获取 {info_type} 失败")
            return False

    # 便捷方法
    def get_color_info(self, timeout: int = 5):
        """获取彩色相机信息"""
        return self.get_camera_info('color_info', timeout)

    def get_depth_info(self, timeout: int = 5):
        """获取深度相机信息"""
        return self.get_camera_info('depth_info', timeout)

    def get_aligned_depth_info(self, timeout: int = 5):
        """获取对齐深度相机信息"""
        return self.get_camera_info('aligned_info', timeout)

    def get_image_once(self, image_type: str, compressed: bool = True, timeout: float = 5.0):
        """
        获取指定类型的一帧图像 (阻塞式) 
        Args:
            image_type (str): 图像类型, 可选 'color' / 'depth' / 'aligned'
            compressed (bool): True=压缩图像, False=原始图像, 默认 True
            timeout (float): 超时时间 (秒) , 默认 5.0
        Returns:
            消息对象, 失败返回 False
        """
        if image_type not in self.REALSENSE_TOPICS:
            logger.error(f"无效的图像类型: {image_type}, 支持: {list(self.REALSENSE_TOPICS.keys())}")
            return False

        base_topic = self.REALSENSE_TOPICS[image_type]
        topic = base_topic + '/compressed' if compressed else base_topic
        type_str = "compressed" if compressed else "raw"

        msg = self._common_get_once(topic, timeout)
        if msg:
            logger.info(f"获取一次 {image_type} {type_str} 成功")
            return msg
        else:
            logger.error(f"获取一次 {image_type} {type_str} 失败")
            return False

    def list_topics(self) -> dict:
        """列出所有可用的图像类型和话题路径"""
        return self.REALSENSE_TOPICS.copy()

    def measure_rate(self, image_type: str, duration: float = 5.0, compressed: bool = True,
                     window_size: int = 100, wall_time: bool = False,
                     sample_interval: float = 1.0):
        """
        测量指定图像话题的帧率, 口径与 rostopic hz 完全一致
        (直接复用 rostopic.ROSTopicHz, 基于 header.stamp 统计, 不做本地时间戳计算)
        Args:
            image_type (str): 图像类型, 可选 'color' / 'depth' / 'aligned'
            duration (float): 测量时长 (秒) , 默认 5.0
            compressed (bool): 是否订阅压缩格式, 默认 True
            window_size (int): 统计窗口大小 (最近 N 条消息) , 默认 100
            wall_time (bool): True 使用墙钟时间 (对应 rostopic hz --wall), 默认 False
            sample_interval (float): 监控期间周期采样窗口帧率的间隔 (秒) , 默认 1.0;
                                     <=0 时仅最终统计, 不做中间采样
        Returns:
            dict: {
                'rate_hz': 平均帧率 (rostopic hz 口径) ,
                'min_interval_s' / 'max_interval_s' / 'std_interval_s': 帧间隔统计 (秒) ,
                'hz_count': 窗口消息数,
                'hz_result': rostopic hz get_hz() 原始元组, 供直接对数,
                'rate_stats': 瞬时帧率统计 {'average', 'min', 'max', 'std', 'count'} (Hz) ,
                              帧数不足时为 None,
                'rate_samples': 监控期间周期采样的窗口帧率列表,
                                [{'timestamp': 采样时刻(epoch秒), 'elapsed_s': 距开始秒数,
                                  'rate_hz': 当前窗口平均帧率, 'hz_count': 窗口消息数}, ...]
            }
            测量期间无足够消息返回 None; 话题无效/不可用返回 False
        """
        try:
            from rostopic import ROSTopicHz
        except ImportError as e:
            logger.error(f"无法导入 rostopic.ROSTopicHz, 无法测量帧率: {e}")
            return False

        if image_type not in self.REALSENSE_TOPICS:
            logger.error(f"无效的图像类型: {image_type}, 支持: {list(self.REALSENSE_TOPICS.keys())}")
            return False

        base_topic = self.REALSENSE_TOPICS[image_type]
        topic = base_topic + '/compressed' if compressed else base_topic
        msg_type = CompressedImage if compressed else Image

        if not self._check_topic_availability(topic):
            logger.error(f"话题 '{topic}' 不可用")
            return False

        # 兼容不同 ROS1 版本的 ROSTopicHz 构造签名 (老版本无 use_wtime 参数)
        try:
            hz = ROSTopicHz(window_size=window_size, use_wtime=wall_time)
        except TypeError:
            hz = ROSTopicHz(window_size=window_size)

        # 回调同时喂给 rostopic hz 和逐帧时间戳缓存, 用于结束后计算瞬时帧率统计
        stamps = []

        def _callback(msg):
            hz.callback_hz(msg)
            if wall_time:
                stamps.append(time.time())
            else:
                stamp = msg.header.stamp.to_sec()
                stamps.append(stamp if stamp > 0 else time.time())

        sub = rospy.Subscriber(topic, msg_type, _callback, queue_size=10)
        logger.info(f"开始测量 {topic} 帧率: 时长={duration}s, 窗口={window_size} 条 (rostopic hz 口径)")
        # 监控期间按 sample_interval 周期采样当前窗口帧率 (get_hz 口径) , 供上层落盘记录帧率随时间变化
        # 注: ROSTopicHz.get_hz() 是消费式读取 (noetic: 无新消息返回 None, 成功后置 last_printed_tn) ,
        # 循环最后一次采样已消费最新消息, 结束后立刻再调一次必然返回 None 而误判 NO_DATA,
        # 因此最终统计沿用循环内最后一次成功采样 (同为测量结束时窗口内最近 N 条消息的统计)
        rate_samples = []
        result = None
        try:
            if sample_interval and sample_interval > 0:
                start = time.time()
                elapsed = 0.0
                while elapsed < duration:
                    # 与剩余时长取小, 避免采样等待超出监控时长
                    rospy.sleep(min(sample_interval, duration - elapsed))
                    elapsed = time.time() - start
                    sample = hz.get_hz()
                    if sample:
                        rate_samples.append({
                            'timestamp': time.time(),
                            'elapsed_s': elapsed,
                            'rate_hz': sample[0],
                            'hz_count': sample[4],
                        })
                        result = sample
            else:
                rospy.sleep(duration)
                result = hz.get_hz()
        finally:
            sub.unregister()

        if not result:
            logger.warning(f"测量期间未收到足够消息: {topic}")
            return None

        # 基于逐帧时间戳计算瞬时帧率 (1/相邻间隔) 的 min/max/std/average
        rate_stats = None
        deltas = [b - a for a, b in zip(stamps, stamps[1:]) if b > a]
        if deltas:
            inst_rates = [1.0 / d for d in deltas]
            rate_stats = {
                'average': float(np.mean(inst_rates)),
                'min': float(np.min(inst_rates)),
                'max': float(np.max(inst_rates)),
                'std': float(np.std(inst_rates)),
                'count': len(inst_rates),
            }

        logger.info(f"测量完成 {topic}: rate={result[0]:.2f} Hz")
        return {
            'rate_hz': result[0],
            'min_interval_s': result[1],
            'max_interval_s': result[2],
            'std_interval_s': result[3],
            'hz_count': result[4],
            'hz_result': result,
            'rate_stats': rate_stats,
            'rate_samples': rate_samples,
        }

    def color_image_callback(self, msg):
        """
        彩色图像消息回调函数
        Args:
            msg: 订阅到的消息对象
        """
        try:
            # 处理彩色图像消息 (记录消息自身时间戳, 为 0 时回退到接收时刻)
            self.color_images.append({
                'timestamp': msg.header.stamp if msg.header.stamp.to_sec() > 0 else rospy.Time.now(),
                'image_msg': msg
            })
        except Exception as e:
            logger.error(f"处理彩色图像消息时发生异常: {e}")
            logger.exception("捕获异常")

    def depth_image_callback(self, msg):
        """
        深度图像消息回调函数
        Args:
            msg: 订阅到的消息对象
        """
        try:
            # 处理深度图像消息 (记录消息自身时间戳, 为 0 时回退到接收时刻)
            self.depth_images.append({
                'timestamp': msg.header.stamp if msg.header.stamp.to_sec() > 0 else rospy.Time.now(),
                'image_msg': msg
            })
        except Exception as e:
            logger.error(f"处理深度图像消息时发生异常: {e}")
            logger.exception("捕获异常")

    def aligned_image_callback(self, msg):
        """
        对齐深度图像消息回调函数
        Args:
            msg: 订阅到的消息对象
        """
        try:
            # 处理对齐深度图像消息 (记录消息自身时间戳, 为 0 时回退到接收时刻)
            self.aligned_images.append({
                'timestamp': msg.header.stamp if msg.header.stamp.to_sec() > 0 else rospy.Time.now(),
                'image_msg': msg
            })
        except Exception as e:
            logger.error(f"处理对齐深度图像消息时发生异常: {e}")
            logger.exception("捕获异常")

    def color_image_start(self, compressed: bool = True):
        """
        开始订阅彩色图像
        Args:
            compressed (bool): 是否订阅压缩格式, 默认 True
        Returns:
            订阅器对象, 失败返回 False
        """
        if 'color' not in self.REALSENSE_TOPICS:
            logger.error("彩色图像话题未配置")
            return False
            
        base_topic = self.REALSENSE_TOPICS['color']
        topic = base_topic + '/compressed' if compressed else base_topic
        
        if compressed:
            self.color_subscriber = self._common_subscriber(topic, self.color_image_callback)
        else:
            # 对于原始图像, 需要获取消息类型
            topic_type = self._get_topic_type(topic)
            if topic_type:
                self.color_subscriber = self._common_subscriber(topic, self.color_image_callback, topic_type=topic_type)
            else:
                logger.error(f"无法获取话题 {topic} 的消息类型")
                return False
                
        if not self.color_subscriber:
            logger.error("彩色图像订阅器创建失败")
            return False
        return self.color_subscriber

    def color_image_stop(self) -> bool:
        """
        停止订阅彩色图像
        Returns:
            bool: 是否成功停止
        """
        try:
            if self.color_subscriber:
                self.color_subscriber.unregister()
                self.color_subscriber = None
                logger.info("已停止订阅彩色图像数据")
            else:
                logger.warning("彩色图像订阅器不存在, 无需停止")
            return True
        except Exception as e:
            logger.error(f"停止彩色图像订阅器时发生异常: {e}")
            logger.exception("捕获异常")
            return False

    def depth_image_start(self, compressed: bool = True):
        """
        开始订阅深度图像
        Args:
            compressed (bool): 是否订阅压缩格式, 默认 True
        Returns:
            订阅器对象, 失败返回 False
        """
        if 'depth' not in self.REALSENSE_TOPICS:
            logger.error("深度图像话题未配置")
            return False
            
        base_topic = self.REALSENSE_TOPICS['depth']
        topic = base_topic + '/compressed' if compressed else base_topic
        
        if compressed:
            self.depth_subscriber = self._common_subscriber(topic, self.depth_image_callback)
        else:
            # 对于原始图像, 需要获取消息类型
            topic_type = self._get_topic_type(topic)
            if topic_type:
                self.depth_subscriber = self._common_subscriber(topic, self.depth_image_callback, topic_type=topic_type)
            else:
                logger.error(f"无法获取话题 {topic} 的消息类型")
                return False
                
        if not self.depth_subscriber:
            logger.error("深度图像订阅器创建失败")
            return False
        return self.depth_subscriber

    def depth_image_stop(self) -> bool:
        """
        停止订阅深度图像
        Returns:
            bool: 是否成功停止
        """
        try:
            if self.depth_subscriber:
                self.depth_subscriber.unregister()
                self.depth_subscriber = None
                logger.info("已停止订阅深度图像数据")
            else:
                logger.warning("深度图像订阅器不存在, 无需停止")
            return True
        except Exception as e:
            logger.error(f"停止深度图像订阅器时发生异常: {e}")
            logger.exception("捕获异常")
            return False

    def aligned_image_start(self, compressed: bool = True):
        """
        开始订阅对齐深度图像
        Args:
            compressed (bool): 是否订阅压缩格式, 默认 True
        Returns:
            订阅器对象, 失败返回 False
        """
        if 'aligned' not in self.REALSENSE_TOPICS:
            logger.error("对齐深度图像话题未配置")
            return False
            
        base_topic = self.REALSENSE_TOPICS['aligned']
        topic = base_topic + '/compressed' if compressed else base_topic
        
        if compressed:
            self.aligned_subscriber = self._common_subscriber(topic, self.aligned_image_callback)
        else:
            # 对于原始图像, 需要获取消息类型
            topic_type = self._get_topic_type(topic)
            if topic_type:
                self.aligned_subscriber = self._common_subscriber(topic, self.aligned_image_callback, topic_type=topic_type)
            else:
                logger.error(f"无法获取话题 {topic} 的消息类型")
                return False
                
        if not self.aligned_subscriber:
            logger.error("对齐深度图像订阅器创建失败")
            return False
        return self.aligned_subscriber

    def aligned_image_stop(self) -> bool:
        """
        停止订阅对齐深度图像
        Returns:
            bool: 是否成功停止
        """
        try:
            if self.aligned_subscriber:
                self.aligned_subscriber.unregister()
                self.aligned_subscriber = None
                logger.info("已停止订阅对齐深度图像数据")
            else:
                logger.warning("对齐深度图像订阅器不存在, 无需停止")
            return True
        except Exception as e:
            logger.error(f"停止对齐深度图像订阅器时发生异常: {e}")
            logger.exception("捕获异常")
            return False

    def get_recent_color_images(self, count: int = 10) -> list:
        """
        获取最近的彩色图像消息记录
        Args:
            count (int): 获取最近多少条记录, 默认 10 条
        Returns:
            最近获取的消息记录列表
        """
        return list(self.color_images)[-count:] if self.color_images else []

    def get_recent_depth_images(self, count: int = 10) -> list:
        """
        获取最近的深度图像消息记录
        Args:
            count (int): 获取最近多少条记录, 默认 10 条
        Returns:
            最近获取的消息记录列表
        """
        return list(self.depth_images)[-count:] if self.depth_images else []

    def get_recent_aligned_images(self, count: int = 10) -> list:
        """
        获取最近的对齐深度图像消息记录
        Args:
            count (int): 获取最近多少条记录, 默认 10 条
        Returns:
            最近获取的消息记录列表
        """
        return list(self.aligned_images)[-count:] if self.aligned_images else []

    def stop_all_subscribers(self) -> bool:
        """
        停止所有图像订阅器
        Returns:
            bool: 是否所有订阅器都成功停止
        """
        results = []
        results.append(self.color_image_stop())
        results.append(self.depth_image_stop())
        results.append(self.aligned_image_stop())
        return all(results)


"""
下腹部 RealSense 深度相机订阅器
"""
class DownRealsenseSubscriber(RealsenseSubscriber):
    # RealSense话题配置: 图像类型 -> 话题路径
    REALSENSE_TOPICS = {
        'color': '/zj_humanoid/sensor/realsense_down/color/image_raw',
        'depth': '/zj_humanoid/sensor/realsense_down/depth/image_rect_raw',
        'aligned': '/zj_humanoid/sensor/realsense_down/aligned_depth_to_color/image_raw',
        'color_info': '/zj_humanoid/sensor/realsense_down/color/camera_info',
        'depth_info': '/zj_humanoid/sensor/realsense_down/depth/camera_info',
        'aligned_info': '/zj_humanoid/sensor/realsense_down/aligned_depth_to_color/camera_info'
    }

    def __init__(self, rosnode_name: str = 'DownRealsenseSubscriber'):
        """
        下腹部RealSense深度相机订阅器初始化
        Args:
            rosnode_name (str): 节点名称, 默认为 'DownRealsenseSubscriber'
        """
        super().__init__(rosnode_name)


"""
胸部 RealSense 深度相机订阅器
"""
class UpRealsenseSubscriber(RealsenseSubscriber):
    # RealSense话题配置: 图像类型 -> 话题路径
    REALSENSE_TOPICS = {
        'color': '/zj_humanoid/sensor/realsense_up/color/image_raw',
        'depth': '/zj_humanoid/sensor/realsense_up/depth/image_rect_raw',
        'aligned': '/zj_humanoid/sensor/realsense_up/aligned_depth_to_color/image_raw',
        'color_info': '/zj_humanoid/sensor/realsense_up/color/camera_info',
        'depth_info': '/zj_humanoid/sensor/realsense_up/depth/camera_info',
        'aligned_info': '/zj_humanoid/sensor/realsense_up/aligned_depth_to_color/camera_info'
    }

    def __init__(self, rosnode_name='UpRealsenseSubscriber'):
        """
        胸部RealSense深度相机订阅器初始化
        Args:
            rosnode_name (str): 节点名称, 默认为 'UpRealsenseSubscriber'
        """
        super().__init__(rosnode_name)


"""
头部 RealSense 深度相机订阅器
"""
class HeadRealsenseSubscriber(RealsenseSubscriber):
    # RealSense话题配置: 图像类型 -> 话题路径
    REALSENSE_TOPICS = {
        'color': '/zj_humanoid/sensor/realsense_head/color/image_raw',
        'depth': '/zj_humanoid/sensor/realsense_head/depth/image_rect_raw',
        'aligned': '/zj_humanoid/sensor/realsense_head/aligned_depth_to_color/image_raw',
        'color_info': '/zj_humanoid/sensor/realsense_head/color/camera_info',
        'depth_info': '/zj_humanoid/sensor/realsense_head/depth/camera_info',
        'aligned_info': '/zj_humanoid/sensor/realsense_head/aligned_depth_to_color/camera_info'
    }

    def __init__(self, rosnode_name='HeadRealsenseSubscriber'):
        """
        头部RealSense深度相机订阅器初始化
        Args:
            rosnode_name (str): 节点名称, 默认为 'HeadRealsenseSubscriber'
        """
        super().__init__(rosnode_name)
