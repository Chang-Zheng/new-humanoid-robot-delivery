# -*- coding: utf-8 -*-
import sys
import os
import queue
import threading
import yaml
import time
import json
import csv
import roslib.message
import rospy
import rostopic
from typing import Optional
import rosservice
import actionlib
from actionlib_msgs.msg import GoalStatus, GoalID, GoalStatusArray
import traceback
import importlib
from loguru import logger
from typing import Optional
from datetime import datetime
from functools import wraps
# ROS数据结构
from std_msgs.msg import String, Bool, Int8, Float64MultiArray
from std_srvs.srv import Trigger, SetBool
from geometry_msgs.msg import WrenchStamped, Point, Quaternion, Twist
from geometry_msgs.msg import Pose as GeoPose
# from audio.msg import AudioData
# from audio.srv import LLMChat, Listen, TTS, MediaPlay, GetDeviceList, SetDevice, GetVolume, SetVolume
from sensor_msgs.msg import JointState, CameraInfo, CompressedImage, Image, Imu, BatteryState
from nav_msgs.msg import Odometry
# 自定义 ROS 包在版本间有差异(旧镜像可能缺少部分 msg/srv/action 定义), 统一改为
# PEP 562 懒导入: 仅在首次访问时才真正 import, 避免版本差异阻塞 pylib.common 的加载
# 本文件主体未直接使用这些类型, 需要时通过模块属性访问即可
# ROS 官方标准包(std_msgs/sensor_msgs/nav_msgs 等)保持模块级导入, 不参与懒加载
_LAZY_ROS_TYPES = {
    'zj_robot.msg': ('Errors', 'Resource', 'ModulesMonitor', 'RobotState', 'WorkStatus'),
    'zj_robot.srv': ('BasicInfo', 'FaceScreen', 'FaceShow', 'SetZero', 'ConnectWifi', 'WifiList'),
    'hand.msg': ('PressureSensor',),
    'hand.srv': ('Gesture', 'HandJoint'),
    'upperlimb.msg': ('DualPose', 'Joints', 'Pose', 'SpeedJ', 'SpeedL', 'TcpSpeed', 'UplimbState',
                      'MotionExecuteAction', 'MotionExecuteActionGoal', 'MotionExecuteActionFeedback',
                      'MotionExecuteActionResult', 'MotionExecuteFeedback', 'MotionExecuteGoal',
                      'MotionExecuteResult'),
    'upperlimb.srv': ('ArmType', 'FK', 'IK', 'IsSingular',
                      'MoveJ', 'MoveJRequest', 'MoveJResponse',
                      'MoveJByPath', 'MoveJByPathRequest', 'MoveJByPathResponse',
                      'MoveJByPose', 'MoveL', 'MoveLByPath', 'Servo',
                      'ParamsSet', 'PayLoadGet', 'PayLoadSet',
                      'MotionsManage', 'MotionsLoadedList', 'FilesLists'),
    'navigation.msg': ('NavigationActionGoal', 'NavigationActionFeedback', 'LocalMap'),
    'module_common_msgs.msg': ('ErrorInfo', 'ModuleStatus'),
    'naviai_localization_msgs.srv': ('Mapping', 'Post_processing'),
    'map_server_msgs.srv': ('GetMapList', 'SetMap', 'GetCurMapInfo'),
}
# 别名导出: 导出名 -> (ROS 包模块, 包内属性名)
# sensor.srv.CameraInfo 以 CameraInfoSrv 别名导出, 避免与 sensor_msgs.msg.CameraInfo 冲突
_LAZY_ALIASES = {'CameraInfoSrv': ('sensor.srv', 'CameraInfo')}

# 导出名 -> (ROS 包模块, 包内属性名) 的反向映射
_LAZY_EXPORTS = {name: (module, name) for module, names in _LAZY_ROS_TYPES.items() for name in names}
_LAZY_EXPORTS.update(_LAZY_ALIASES)


def __getattr__(name):
    """
    Lazily import version-specific ROS types on first access (PEP 562).
    :param name: attribute name being accessed
    :return: resolved class from the ROS package
    :raises AttributeError: when name is not a registered lazy export
    """
    if name in _LAZY_EXPORTS:
        module_name, attr_name = _LAZY_EXPORTS[name]
        module = importlib.import_module(module_name)
        value = getattr(module, attr_name)
        globals()[name] = value  # 缓存, 后续访问不再触发本函数
        return value
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def __dir__():
    return sorted(set(list(globals().keys()) + list(_LAZY_EXPORTS.keys())))


def run_in_thread(func):
    """
    Decorator for Running Function in Separate Threads
    :param func:
    :return:
    """

    def wrapper(*args, **kwargs):
        result_queue = queue.Queue()
        stop_event = threading.Event()

        def wrapped_func():
            try:
                # 在函数中周期性检查停止信号
                kwargs['_stop_event'] = stop_event  # 传入停止事件供函数内部检查
                result = func(*args, **kwargs)
                result_queue.put(('result', result))
            except Exception as e:
                result_queue.put(('error', e))

        thread = threading.Thread(target=func, args=args, kwargs=kwargs)
        thread.start()
        return thread

    return wrapper


def init_logger(
        filename: str = "test.log",
        console_level: str = "INFO",
        file_level: str = "INFO",
        rotation: str = "500 MB",
        retention: str = "10 days",
        compression: Optional[str] = "zip"
):
    """
    初始化logger
    :param filename: filename of log file
    :param console_level: logging level to output to console
    :param file_level: logging level to output to log file
    :param rotation: how to create a new log file
    :param retention: log file retention period
    :param compression: Compression Format for old files
    :return:
    """
    logger.remove()  # 移除默认处理器

    # 添加控制台输出
    logger.add(
        sys.stderr,
        format="<green>{time:YYYY-MM-DD HH:mm:ss}</green> | "
               "<level>{level}</level> | "
               "<cyan>{name}</cyan>:<cyan>{line}</cyan> | "
               "<level>{message}</level>",
        level=console_level
    )
    # 项目根目录: pylib/common/lib_common.py 向上两级
    project_root = os.path.abspath(os.path.join(os.path.dirname(__file__), "../.."))
    path = os.path.join(project_root, "log")
    full_path = os.path.join(path, filename)
    # 添加文件输出
    logger.add(
        full_path,
        format="{time:YYYY-MM-DD HH:mm:ss} | {level} | {name}:{line} | {message}",
        level=file_level,
        rotation=rotation,
        retention=retention,
        compression=compression,
        enqueue=True,  # 启用队列模式, 确保线程安全
        encoding="utf-8",
        backtrace=True,
    )

    return logger


def configure_logger(log_file_prefix):
    """
    配置日志记录器的装饰器。
    Args:
    log_file_prefix (str): 日志文件名前缀。
    Returns:
    function: 装饰器函数。
    """

    def decorator(func):
        @wraps(func)
        def wrapper(*args, **kwargs):
            # 获取当前时间并格式化
            now = datetime.now().strftime('%Y-%m-%d_%H-%M-%S')
            # 构建完整日志文件名
            log_file = f"{now}_{log_file_prefix}.log"
            # 添加日志处理器, 配置日志文件路径
            init_logger(log_file)
            try:
                # 执行被装饰的函数
                result = func(*args, **kwargs)
                return result
            finally:
                # 移除日志处理器
                logger.remove()

        return wrapper

    return decorator


def testcase_runner(func):
    """
    测试用例执行器
    Args:
    func (function): 要装饰的测试函数。
    Returns:
    function: 包装函数。
    """

    @wraps(func)
    def wrapper(*args, **kwargs):
        logger.info('testcase begins to run')
        try:
            result = func(*args, **kwargs)  # 执行测试函数并获取结果
            if result:
                logger.info('Test Result: Pass')
            else:
                logger.error('Test Result: Fail')
        except Exception as e:
            error_msg = traceback.format_exc()
            logger.error(f'Test Result: Error\nException: {str(e)}\nTraceback:\n{error_msg}')
            return False
        finally:
            logger.info('testcase ends')
        return result  # 返回测试结果

    return wrapper




def get_topic_type(topic_name: str, retries: int = 10, delay: float = 0.2) -> Optional[str]:
    """
    获取话题类型字符串, 使用 rostopic 模块直接查询 Master, 更可靠。
    如果失败, 会重试 retries 次, 每次间隔 delay 秒。
    """
    for attempt in range(retries):
        try:
            # rostopic.get_topic_type 返回 (type_str, real_topic, real_type)
            # 在 ROS1 中, 第一个元素就是类型字符串
            type_str, _, _ = rostopic.get_topic_type(topic_name)
            if type_str:
                return type_str
        except Exception as e:
            # 可能因为话题未注册等原因抛出异常
            logger.debug(f"rostopic.get_topic_type 尝试 {attempt+1}/{retries} 失败: {e}")
        rospy.sleep(delay)
    logger.warning(f"无法获取话题 '{topic_name}' 的类型, 已重试 {retries} 次")
    return None



"""
yaml文件处理基类
"""
class ReadYaml:
    def __init__(self, file_path):
        self.file_path = file_path

    def read_yaml(self, filename):
        """
        读取yaml文件
        :param filename: 文件名
        :return:
        """
        path_full = os.path.join(self.file_path, filename)
        try:
            with open(path_full, 'r', encoding='utf-8') as f:
                data = yaml.safe_load(f)
            return data
        except yaml.YAMLError as e:
            logger.info(f"YAML解析错误: {e}")
            raise
        except FileNotFoundError:
            logger.info(f"文件不存在: {path_full}")
            raise
        except Exception as e:
            logger.info(f"读取文件错误: {e}")
            raise


"""
json文件处理基类
"""
class ReadJson:
    def __init__(self, file_path):
        self.file_path = file_path

    def read(self, filename):
        """
        读取json文件
        :param filename: 文件名
        :return:
        """
        path_full = os.path.join(self.file_path, filename)
        try:
            with open(path_full, 'r', encoding='utf-8') as f:
                data = json.load(f)
            return data
        except json.JSONDecodeError as e:
            logger.info(f"JSON解析错误: {e}")
            raise
        except FileNotFoundError:
            logger.info(f"文件不存在: {path_full}")
            raise
        except Exception as e:
            logger.info(f"读取文件错误: {e}")
            raise


"""
csv文件处理基类
"""
class ReadWriteCsv:
    def __init__(self):
        # 工程根目录: pylib/common/lib_common.py 向上两级
        self.project_root = os.path.abspath(os.path.join(os.path.dirname(__file__), "../.."))
        # 默认输出目录
        self.output_dir = os.path.join(self.project_root, "output")

    def read(self, file_path):
        """
        读取csv文件
        :param file_path: 完整文件绝对路径
        :return: 二维列表, 每个元素为一行数据
        """
        if not os.path.isabs(file_path):
            logger.error(f"csv读取需要完整绝对路径, 当前传入: {file_path}")
            raise ValueError(f"csv读取需要完整绝对路径: {file_path}")
        try:
            with open(file_path, 'r', encoding='utf-8', newline='') as f:
                data = [row for row in csv.reader(f)]
            return data
        except FileNotFoundError:
            logger.error(f"文件不存在: {file_path}")
            raise
        except Exception as e:
            logger.error(f"读取csv文件错误: {e}")
            raise

    def write(self, rows, filename=None, path=None, header=None):
        """
        写入csv文件
        :param rows: 二维列表, 每个元素为一行数据
        :param filename: 文件名或完整路径; None 时按 年_月_日_时_分_秒_脚本名.csv 自动命名
        :param path: 目标目录; None 时默认工程 output/ 目录 (filename 为完整路径时忽略)
        :param header: 可选表头行, 一维列表
        :return: 写入的完整文件路径
        """
        full_path = self._build_write_path(filename, path)
        try:
            os.makedirs(os.path.dirname(full_path), exist_ok=True)
            with open(full_path, 'w', encoding='utf-8', newline='') as f:
                writer = csv.writer(f)
                if header:
                    writer.writerow(header)
                writer.writerows(rows)
            logger.info(f"csv文件写入成功: {full_path}")
            return full_path
        except Exception as e:
            logger.error(f"写入csv文件错误: {e}")
            raise

    def _build_write_path(self, filename, path):
        # 未指定文件名: 按 时间_脚本名.csv 自动命名
        if filename is None:
            script_name = os.path.splitext(os.path.basename(sys.argv[0]))[0] or "script"
            filename = datetime.now().strftime("%Y_%m_%d_%H_%M_%S") + f"_{script_name}.csv"
        # 指定了完整路径 (绝对路径或含目录) : 直接使用
        if os.path.isabs(filename) or os.sep in filename:
            return os.path.abspath(filename)
        # 仅传入文件名: 与目录拼接, 默认工程 output/ 目录
        return os.path.join(path if path else self.output_dir, filename)


"""
ROS服务调用基类
"""
class ROSServiceCaller:
    def __init__(self, rosnode_name='ros_service_caller'):
        try:
            if not rospy.core.is_initialized():
                rospy.init_node(rosnode_name, anonymous=True)
                logger.info(f"ROS节点 '{rosnode_name}' 初始化成功")
            else:
                current_node_name = rospy.get_name()
                if current_node_name != rosnode_name:
                    logger.warning(f"ROS 节点已存在 ({current_node_name}), 跳过重新初始化 {rosnode_name}")
                else:
                    logger.info(f"ROS 节点 {rosnode_name} 已存在, 继续使用")
        except Exception as e:
            logger.critical(f"ROS 节点初始化失败: {e}")
            sys.exit(1)

    def _check_service_availability(self, service_address: str) -> bool:
        try:
            available_services = rosservice.get_service_list()
            return service_address in available_services
        except Exception as e:
            logger.error(f"检查服务可用性异常: {e}")
            return False

    def call_service(self, service_name: str, service_type, request=None):
        if not self._check_service_availability(service_name):
            logger.error(f"服务 {service_name} 不可用")
            return False
        try:
            rospy.wait_for_service(service_name, timeout=5)
            service_proxy = rospy.ServiceProxy(service_name, service_type)
            if request is None:
                response = service_proxy()
            elif isinstance(request, dict):
                response = service_proxy(**request)
            else:
                response = service_proxy(request)
            return response
        except rospy.ServiceException as e:
            logger.error(f"服务调用失败: {e}")
            raise
        except rospy.ROSException as e:
            logger.error(f"等待服务超时: {e}")
            raise
        except Exception as e:
            logger.error(f"调用服务时出现异常: {e}")
            raise

    def _get_service_type(self, service_address: str):
        """动态获取服务类型 (返回服务类) """
        try:
            type_str = rosservice.get_service_type(service_address)
            if not type_str:
                logger.error(f"无法获取服务 '{service_address}' 的类型")
                return None
            # 使用 roslib.message.get_service_class 获取服务类
            service_class = roslib.message.get_service_class(type_str)
            if service_class is None:
                logger.error(f"无法根据类型字符串 '{type_str}' 加载服务类")
                return None
            return service_class
        except Exception as e:
            logger.error(f"获取服务类型异常: {e}")
            return None

    def _common_caller(self, service_name: str, request=None, service_type=None):
        """
        通用服务调用方法, 不判断成功/失败, 直接返回服务响应内容。
        :param service_name: 服务名称
        :param request: 请求参数, 可以是对象或字典
        :param service_type: 可选, 手动指定服务类型 (类) 
        :return: 服务响应对象, 如果服务类型解析失败或发生异常则返回 None
        """
        
        service_address = service_name
        final_service_type = service_type
        if final_service_type is None:
            final_service_type = self._get_service_type(service_address)
            if final_service_type is None:
                logger.error(f"无法解析服务类型: {service_address}")
                return None
        try:
            response = self.call_service(service_address, final_service_type, request)
            return response
        except Exception as e:
            logger.critical(f"调用服务 '{service_address}' 时发生异常: {e}")
            return None

    def shutdown(self):
        try:
            rospy.signal_shutdown("ROSServiceCaller 主动关闭")
            logger.info("ROS 节点已关闭")
        except Exception as e:
            logger.error(f"关闭节点时发生异常: {e}")

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        self.shutdown()
        return False

"""
ROS Topic订阅基类
"""
class ROSTopicSubscriber:
    def __init__(self, rosnode_name='ros_topic_subscriber'):
        try:
            if not rospy.core.is_initialized():
                rospy.init_node(rosnode_name, anonymous=True)
                logger.info(f"ROS节点 '{rosnode_name}' 初始化成功")
            else:
                current_node_name = rospy.get_name()
                if current_node_name != rosnode_name:
                    logger.warning(f"ROS 节点已存在 ({current_node_name}), 跳过重新初始化 {rosnode_name}")
                else:
                    logger.info(f"ROS 节点 {rosnode_name} 已存在, 继续使用")
        except Exception as e:
            logger.critical(f"ROS 节点初始化失败: {e}")
            sys.exit(1)

    def _check_topic_availability(self, topic_name: str):
        try:
            available_topics = [topic[0] for topic in rospy.get_published_topics()]
            return topic_name in available_topics
        except Exception as e:
            logger.critical(f"检查Topic可用性异常: {e}")
            return False

    def _get_topic_type(self, topic_name: str):
        """动态获取话题消息类型"""
        try:
            type_str = get_topic_type(topic_name)   # 使用模块级函数
            if not type_str:
                logger.error(f"无法获取话题 '{topic_name}' 的类型")
                return None
            msg_class = roslib.message.get_message_class(type_str) 
            if msg_class is None:
                logger.error(f"无法根据类型字符串 '{type_str}' 加载消息类")
                return None
            return msg_class
        except Exception as e:
            logger.error(f"获取话题类型异常: {e}")
            return None

    def subscribe_topic(self, topic_name: str, topic_type, callback, queue_size: int = 10):
        try:
            subscriber = rospy.Subscriber(topic_name, topic_type, callback, queue_size=queue_size)
            logger.info(f"成功订阅Topic '{topic_name}'")
            return subscriber
        except Exception as e:
            logger.error(f"订阅Topic '{topic_name}' 失败: {e}")
            raise

    def get_msg_once(self, topic_name: str, topic_type, timeout: float = 5.0):
        if not self._check_topic_availability(topic_name):
            logger.error(f"话题 {topic_name} 不可用")
            return False
        try:
            message = rospy.wait_for_message(topic_name, topic_type, timeout=timeout)
            logger.info(f"成功获取Topic '{topic_name}' 的一条消息")
            return message
        except rospy.ROSException as e:
            logger.error(f"等待Topic '{topic_name}' 消息超时: {e}")
            raise
        except Exception as e:
            logger.error(f"获取Topic '{topic_name}' 消息时出现异常: {e}")
            raise

    def _common_subscriber(self, topic_name: str, callback, queue_size: int = 10, topic_type=None):
        """
        通用订阅方法, 直接返回订阅器对象, 不判断成功/失败。
        若任何步骤失败 (解析类型、检查可用性、创建订阅器) , 均返回 None。
        """
        topic_address = topic_name

        if topic_type is None:
            topic_type = self._get_topic_type(topic_address)
            if topic_type is None:
                logger.error(f"无法获取话题类型: {topic_address}")
                return None

        if not self._check_topic_availability(topic_address):
            logger.error(f"话题 '{topic_address}' 不可用")
            return None

        try:
            subscriber = self.subscribe_topic(topic_address, topic_type, callback, queue_size)
            if subscriber is not None:
                logger.info(f"订阅 {topic_name} 成功")
            else:
                logger.error(f"订阅 {topic_name} 失败 (subscribe_topic 返回 None) ")
            return subscriber  
        except Exception as e:
            logger.critical(f"创建话题 '{topic_address}' 订阅器时发生异常: {e}")
            return None

    def _common_get_once(self, topic_name: str, timeout: float = 5.0, topic_type=None):
        topic_address = topic_name
        if topic_type is None:
            topic_type = self._get_topic_type(topic_address)
            if topic_type is None:
                return False
        try:
            return self.get_msg_once(topic_address, topic_type, timeout)
        except Exception as e:
            logger.critical(f"单次获取话题 '{topic_address}' 消息时发生异常: {e}")
            return False

    def shutdown(self):
        try:
            rospy.signal_shutdown("ROSTopicSubscriber 主动关闭")
            logger.info("ROS 节点已关闭")
        except Exception as e:
            logger.error(f"关闭节点时发生异常: {e}")

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        self.shutdown()
        return False


"""
ROS Topic发布基类
"""
class ROSTopicPublisher:
    DEFAULT_QUEUE_SIZE = 10
    DEFAULT_LATCH = False

    def __init__(self, rosnode_name='ros_topic_publisher'):
        # 不再需要 root_path 和 category
        try:
            if not rospy.core.is_initialized():
                rospy.init_node(rosnode_name, anonymous=True)
                logger.info(f"ROS节点 '{rosnode_name}' 初始化成功")
            else:
                current_node_name = rospy.get_name()
                if current_node_name != rosnode_name:
                    logger.warning(f"ROS 节点已存在 ({current_node_name}), 跳过重新初始化 {rosnode_name}")
                else:
                    logger.info(f"ROS 节点 {rosnode_name} 已存在, 继续使用")
        except Exception as e:
            logger.critical(f"ROS 节点初始化失败: {e}")
            sys.exit(1)
        self.publishers: dict = {}
    
    def _get_topic_type(self, topic_name: str):
        try:
            type_str = get_topic_type(topic_name)
            if not type_str:
                logger.error(f"无法获取话题 '{topic_name}' 的类型")
                return None
            msg_class = roslib.message.get_message_class(type_str) 
            if msg_class is None:
                logger.error(f"无法根据类型字符串 '{type_str}' 加载消息类")
                return None
            return msg_class
        except Exception as e:
            logger.error(f"获取话题类型异常: {e}")
            return None

    def create_publisher(self, topic_name: str, topic_type, queue_size=None, latch=None, tcp_nodelay=False):
        queue_size = queue_size if queue_size is not None else self.DEFAULT_QUEUE_SIZE
        latch = latch if latch is not None else self.DEFAULT_LATCH
        try:
            if topic_name in self.publishers:
                cached = self.publishers[topic_name]
                if cached["queue_size"] == queue_size and cached["latch"] == latch:
                    logger.debug(f"发布器 '{topic_name}' 已存在且参数一致, 复用")
                    return cached["publisher"]
                else:
                    logger.info(f"发布器 '{topic_name}' 参数变更, 重建")
                    cached["publisher"].unregister()
                    del self.publishers[topic_name]

            publisher = rospy.Publisher(topic_name, topic_type, queue_size=queue_size, latch=latch, tcp_nodelay=tcp_nodelay)
            self.publishers[topic_name] = {"publisher": publisher, "queue_size": queue_size, "latch": latch}
            logger.info(f"成功创建发布器 '{topic_name}'")
            return publisher
        except Exception as e:
            logger.error(f"创建发布器 '{topic_name}' 失败: {e}")
            return None

    def publish_message(self, topic_name: str, message) -> bool:
        try:
            if topic_name not in self.publishers:
                logger.error(f"发布器 '{topic_name}' 不存在, 请先调用 create_publisher")
                return False
            self.publishers[topic_name]["publisher"].publish(message)
            logger.debug(f"成功向 '{topic_name}' 发布消息")
            return True
        except Exception as e:
            logger.error(f"向 '{topic_name}' 发布消息失败: {e}")
            return False

    def _common_publish(self, topic_name: str, message, queue_size=None, latch=None, topic_type=None):
        topic_address = topic_name
        if topic_type is None:
            topic_type = self._get_topic_type(topic_address)
            if topic_type is None:
                return False
        publisher = self.create_publisher(topic_address, topic_type, queue_size, latch)
        if publisher is None:
            return False
        return self.publish_message(topic_address, message)

    def check_subscribers(self, topic_name: str):
        if topic_name not in self.publishers:
            return None
        try:
            return self.publishers[topic_name]["publisher"].get_num_connections()
        except Exception as e:
            logger.error(f"检查订阅者数量异常: {e}")
            return None

    def unregister_publisher(self, topic_name: str) -> bool:
        try:
            if topic_name in self.publishers:
                self.publishers[topic_name]["publisher"].unregister()
                del self.publishers[topic_name]
                logger.info(f"发布器 '{topic_name}' 已注销")
            else:
                logger.warning(f"发布器 '{topic_name}' 不存在, 无需注销")
            return True
        except Exception as e:
            logger.error(f"注销发布器异常: {e}")
            return False

    def shutdown(self):
        for topic_name, cached in list(self.publishers.items()):
            try:
                cached["publisher"].unregister()
            except Exception:
                pass
        self.publishers.clear()
        logger.info("所有发布器已关闭")

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        self.shutdown()
        return False


"""
ROS Action 调用基类
"""
class ROSActionClient:
    GOAL_STATUS_MAP = {
        GoalStatus.PENDING: "PENDING",
        GoalStatus.ACTIVE: "ACTIVE",
        GoalStatus.PREEMPTED: "PREEMPTED",
        GoalStatus.SUCCEEDED: "SUCCEEDED",
        GoalStatus.ABORTED: "ABORTED",
        GoalStatus.REJECTED: "REJECTED",
        GoalStatus.PREEMPTING: "PREEMPTING",
        GoalStatus.RECALLING: "RECALLING",
        GoalStatus.RECALLED: "RECALLED",
        GoalStatus.LOST: "LOST",
    }

    def __init__(self, rosnode_name: str = "ros_action_caller"):
        try:
            if not rospy.core.is_initialized():
                rospy.init_node(rosnode_name, anonymous=True)
                logger.info(f"ROS节点 '{rosnode_name}' 初始化成功")
            else:
                current_node_name = rospy.get_name()
                if current_node_name != rosnode_name:
                    logger.warning(f"ROS 节点已存在 ({current_node_name}), 跳过重新初始化 {rosnode_name}")
                else:
                    logger.info(f"ROS 节点 {rosnode_name} 已存在, 继续使用")
        except Exception as e:
            logger.critical(f"ROS 节点初始化失败: {e}")
            sys.exit(1)
        self._clients: dict = {}
        self._clients_lock = threading.Lock()
        self._last_feedback = None
        self._feedback_lock = threading.Lock()

    def _get_action_type_from_goal_topic(self, action_name: str):
        """通过 goal 话题推断 Action 类型"""
        goal_topic = action_name + '/goal'
        try:
            type_str = get_topic_type(goal_topic)
            logger.debug(f"【调试】查询 {goal_topic} 结果 type_str = {type_str}")
            if not type_str:
                return None
            suffix = "ActionGoal"
            if not type_str.endswith(suffix) or "/" not in type_str:
                logger.error(f"推断 Action 类型失败: 非标准goal类型 {type_str}")
                return None
            base_type_str = type_str[:-len(suffix)]
            pkg_name, base_msg = base_type_str.split("/")
            mod = importlib.import_module(f"{pkg_name}.msg")
            action_class = getattr(mod, f"{base_msg}Action")
            if action_class:
                logger.debug(f"推断 Action 类型: {action_name} -> {base_type_str}")
                return action_class
        except Exception as e:
            logger.error(f"推断 Action 类型失败: {e}")
        return None

    def _get_action_type(self, action_name: str, retries: int = 5, delay: float = 0.5):
        """
        带重试的 Action 类型自动解析
        :param action_name: action 名称
        :param retries:    最大重试次数
        :param delay:      每次重试间隔 (秒) 
        :return: Action 类, 或 None
        """
        for attempt in range(retries):
            action_type = self._get_action_type_from_goal_topic(action_name)
            if action_type is not None:
                logger.debug(f"成功解析 Action 类型: {action_name} (尝试 {attempt+1}/{retries})")
                return action_type
            if attempt < retries - 1:
                logger.debug(f"解析 Action 类型失败 ({attempt+1}/{retries}), {delay}s 后重试 ...")
                rospy.sleep(delay)
        logger.error(f"无法解析 Action 类型: {action_name}, 已重试 {retries} 次")
        return None

    def _get_client(self, action_name: str, action_type, wait_timeout: float = 5.0):
        key = (action_name, action_type.__name__)   # 用 action_type 的名字作为 type_str
        with self._clients_lock:
            if key in self._clients:
                return self._clients[key]

        client = actionlib.SimpleActionClient(action_name, action_type)
        logger.info(f"等待 Action Server: {action_name} ...")
        connected = client.wait_for_server(timeout=rospy.Duration(wait_timeout))
        if not connected:
            logger.error(f"Action Server '{action_name}' 连接超时 ({wait_timeout}s) ")
            return None

        with self._clients_lock:
            if key not in self._clients:
                self._clients[key] = client
                logger.info(f"创建并连接 ActionClient: {action_name} [{action_type.__name__}]")
            return self._clients[key]

    def _default_feedback_cb(self, feedback):
        with self._feedback_lock:
            self._last_feedback = feedback
        logger.debug(f"[feedback] {feedback}")

    def _default_done_cb(self, terminal_state, result):
        state_str = self.GOAL_STATUS_MAP.get(terminal_state, str(terminal_state))
        logger.info(f"[done_cb] 任务结束, 状态: {state_str}")

    def get_last_feedback(self):
        with self._feedback_lock:
            return self._last_feedback

    def send_goal_and_wait(self, action_name: str, goal, execute_timeout: float = 0.0, preempt_timeout: float = 0.0,
                           feedback_cb=None, server_timeout: float = 5.0, action_type=None):
        if rospy.is_shutdown():
            logger.error("ROS 节点已关闭, 无法发送 goal")
            return None, None

        if action_type is None:
            action_type = self._get_action_type(action_name)
            if action_type is None:
                return None, None

        client = self._get_client(action_name, action_type, server_timeout)
        if client is None:
            return None, None

        cb = feedback_cb if feedback_cb else self._default_feedback_cb
        client.send_goal(goal, feedback_cb=cb)
        logger.info(f"[{action_name}] goal 已发送 (同步等待) ")

        if execute_timeout > 0:
            finished = client.wait_for_result(rospy.Duration(execute_timeout))
        else:
            finished = client.wait_for_result()

        if not finished:
            logger.warning(f"[{action_name}] 执行超时, 发送抢占请求 ...")
            client.cancel_goal()
            if preempt_timeout > 0:
                client.wait_for_result(rospy.Duration(preempt_timeout))

        terminal_state = client.get_state()
        result = client.get_result()
        logger.info(f"[{action_name}] 执行结束, 状态: {self.GOAL_STATUS_MAP.get(terminal_state, terminal_state)}")
        return terminal_state, result

    def send_goal_async(self, action_name: str, goal, done_cb=None, feedback_cb=None,
                        server_timeout: float = 5.0, action_type=None):
        if rospy.is_shutdown():
            logger.error("ROS 节点已关闭, 无法发送 goal")
            return None

        if action_type is None:
            action_type = self._get_action_type(action_name)
            if action_type is None:
                return None

        client = self._get_client(action_name, action_type, server_timeout)
        if client is None:
            return None

        fb_cb = feedback_cb if feedback_cb else self._default_feedback_cb
        done_fn = done_cb if done_cb else self._default_done_cb
        client.send_goal(goal, done_cb=done_fn, feedback_cb=fb_cb)
        logger.info(f"[{action_name}] goal 已发送 (异步) ")
        return client

    def get_state(self, action_name: str, type_str: str = None):
        client = self._find_client(action_name, type_str)
        if client is None:
            return None
        return client.get_state()

    def get_state_str(self, action_name: str, type_str: str = None):
        state = self.get_state(action_name, type_str)
        if state is None:
            return "UNKNOWN"
        return self.GOAL_STATUS_MAP.get(state, str(state))

    def get_result(self, action_name: str, type_str: str = None):
        client = self._find_client(action_name, type_str)
        if client is None:
            return None
        return client.get_result()

    def is_active(self, action_name: str, type_str: str = None):
        return self.get_state(action_name, type_str) == GoalStatus.ACTIVE

    def is_pending_or_active(self, action_name: str, type_str: str = None):
        state = self.get_state(action_name, type_str)
        return state in (GoalStatus.PENDING, GoalStatus.ACTIVE)

    def cancel_goal(self, action_name: str, type_str: str = None):
        client = self._find_client(action_name, type_str)
        if client:
            client.cancel_goal()
            logger.info(f"[{action_name}] 当前 goal 已发送取消请求")

    def cancel_all_goals(self, action_name: str, type_str: str = None):
        client = self._find_client(action_name, type_str)
        if client:
            client.cancel_all_goals()
            logger.info(f"[{action_name}] 所有 goal 已发送取消请求")

    def _common_action_caller(self, action_name: str, goal, description: str,
                          execute_timeout: float = 0.0, feedback_cb=None, action_type=None):
        """
        通用 Action 调用方法, 直接返回 (terminal_state, result), 不判断终端状态。
        异常时返回 (None, None)。
        """
        try:
            terminal_state, result = self.send_goal_and_wait(
                action_name, goal,
                execute_timeout=execute_timeout,
                feedback_cb=feedback_cb,
                action_type=action_type,
            )
            state_str = self.GOAL_STATUS_MAP.get(terminal_state, str(terminal_state))
            logger.info(f"{description} 执行结束, 终端状态: {state_str}")
            return terminal_state, result
        except Exception as e:
            logger.critical(f"调用 action '{action_name}' 时发生异常: {e}")
            return None, None

    def shutdown(self):
        with self._clients_lock:
            for (name, _), client in self._clients.items():
                try:
                    if not rospy.is_shutdown():
                        client.cancel_all_goals()
                    logger.info(f"[{name}] 已取消所有 goal")
                except Exception as e:
                    logger.warning(f"[{name}] 关闭时异常: {e}")
            self._clients.clear()
        logger.info("ROSActionClient 已关闭")

    def _find_client(self, action_name: str, type_str: str = None):
        with self._clients_lock:
            if type_str is not None:
                # 由于 key 中存储的是 action_type.__name__, 我们需匹配 type_str 是否等于某个 key 的第二个元素
                for (name, tname), client in self._clients.items():
                    if name == action_name and (type_str is None or tname == type_str):
                        return client
            else:
                for (name, _), client in self._clients.items():
                    if name == action_name:
                        return client
        return None
