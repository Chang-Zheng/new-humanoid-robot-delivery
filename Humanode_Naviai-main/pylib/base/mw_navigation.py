# --*--utf8--*--
import math
import rospy
import rosservice
from typing import List, Optional, Dict
from collections import deque
from actionlib_msgs.msg import GoalStatusArray, GoalID
from geometry_msgs.msg import Pose, Point, Quaternion
from std_msgs.msg import Header
from loguru import logger
from navigation.msg import (
    NavigationAction,
    NavigationGoal,
    NavigationActionFeedback,
    NavigationActionResult,
    NavigationState,
    TaskType,
    Waypoint,
    Translation,
    ErrorInfo,
)
from pylib.common import ROSServiceCaller
from pylib.common import ROSTopicSubscriber
from pylib.common import ROSTopicPublisher
from pylib.common import ROSActionClient


"""
建图服务调用器
"""
class MappingCaller(ROSServiceCaller):
    MAPPING_SERVICE = '/perception/mapping_service'
    POST_PROCESSING = '/perception/post_processing'
    RELOC = '/zj_humanoid/perception/reloc'
    MAP_LIST = '/zj_humanoid/navigation/get_map_list'
    SET_MAP = '/zj_humanoid/navigation/set_map'
    MAP_INFO = '/zj_humanoid/navigation/get_cur_map_info'

    def __init__(self, rosnode_name: str='MappingCaller', root_path: str=None, category: str='navigation'):
        """
        建图服务调用器初始化
        Args:
            rosnode_name (str): 节点名称，默认为 'MappingCaller'
            root_path (str): 工程根路径，默认为False
            category (str): 服务所属的模块
        """
        super().__init__(rosnode_name)
        logger.info("MappingCaller 初始化完成")

    def start_mapping(self, map_name: str, scene: int = 0, z_floor: float = 0.1, z_ceil: float = 2.0,
                      resolution: float = 0.05):
        """
        开始建图服务
        Args:
            map_name (str): 地图名称
            scene (int): 工况，0=室内（默认），1=室外
            z_floor (float): Z轴最低限制，默认 0.1
            z_ceil (float): Z轴最高限制，默认 2.0
            resolution (float): 地图分辨率，默认 0.05
        Returns:
            服务响应信息，失败返回 False
        """
        request = {
            'map_name': map_name,
            'scene': scene,
            'z_floor': z_floor,
            'z_ceil': z_ceil,
            'resolution': resolution,
        }
        return self._common_caller(self.MAPPING_SERVICE, request)

    def stop_mapping(self, method: int = 0):
        """
        结束建图
        Args:
            method (int): 结束方式，0=正常结束（默认），1=结束并丢弃
        Returns:
            服务响应信息，失败返回 False
        """
        request = {'method': method}
        return self._common_caller(self.POST_PROCESSING, request)

    def get_map_list(self):
        """
        获取可用地图列表服务
        Args: /
        Returns:
            服务响应信息，失败返回 False
        """
        return self._common_caller(self.MAP_LIST, None)

    def set_map(self, map_name: str):
        """
        设置地图服务
        Args:
            map_name (str): 需要设置的地图名称
        Returns:
            服务响应信息，失败返回 False
        """
        request = {'map_name': map_name}
        return self._common_caller(self.SET_MAP, request)

    def get_cur_map_info(self):
        """
        获取当前地图信息服务
        Returns:
            服务响应信息，失败返回 False
        """
        return self._common_caller(self.MAP_INFO)
    def reloc(self, method:str,map_path: str, x_pos: float, y_pos: float, z_pos: float = 0.0,
              x_ori: float = 0.0, y_ori: float = 0.0, z_ori: float = 0.0, w_ori: float = 1.0):
        """
        重定位服务
        Args:
            method (str): 重定位方法
            map_path (str): 地图路径
            x_pos, y_pos, z_pos (float): 位姿位置坐标（米）
            x_ori, y_ori, z_ori, w_ori (float): 位姿四元数，默认朝前（w=1）
        Returns:
            服务响应信息，失败返回 False
        """
        request = {
            'method': method,
            'map_path': map_path,
            'x_pos': x_pos,
            'y_pos': y_pos,
            'z_pos': z_pos,
            'x_ori': x_ori,
            'y_ori': y_ori,
            'z_ori': z_ori,
            'w_ori': w_ori
        }
        return self._common_caller(self.RELOC, request)


"""
导航、感知、定位 version服务调用器
"""
class NavigationCaller(ROSServiceCaller):
    NAV_VERSION = '/zj_humanoid/navigation/version'
    PER_VERSION = '/zj_humanoid/perception/perception_version'
    LOC_VERSION = '/zj_humanoid/perception/location_version'
    
    def __init__(self, rosnode_name: str='NavigationCaller', root_path: str=None, category: str='navigation'):
        """
        导航服务调用器初始化
        Args:
            rosnode_name (str): 节点名称，默认为 'MappingCaller'
            root_path (str): 工程根路径，默认为False
            category (str): 服务所属的模块
        """
        super().__init__(rosnode_name)
        logger.info("NavigationCaller 初始化完成")

    def navigation_version(self):
        """
        导航版本信息
        Args: /
        Returns:
            服务响应信息，失败返回 False
        """
        return self._common_caller(self.NAV_VERSION)
    def perception_version(self):
        """
        感知版本信息
        Args: /
        Returns:
            服务响应信息，失败返回 False
        """
        return self._common_caller(self.PER_VERSION)
    def location_version(self):
        """
        定位版本信息
        Args: /
        Returns:
            服务响应信息，失败返回 False
        """
        return self._common_caller(self.LOC_VERSION)


"""
建图话题订阅器
"""
class MappingSubscriber(ROSTopicSubscriber):
    MAP = '/zj_humanoid/navigation/map'
    MAPPING_CODE = '/perception/mapping_code'
    MAPPING_RESULT = '/perception/mapping_result'
    MAX_CACHE_SIZE = 30

    def __init__(self, rosnode_name='MappingSubscriber', root_path: str=None, category: str='navigation'):
        """
        建图话题订阅器初始化
        Args:
            rosnode_name (str): 节点名称，默认为 'MappingSubscriber'
            root_path (str): 工程根路径，默认为None
            category (str): 话题所属的模块
        """
        super().__init__(rosnode_name)

        # 全局地图
        self.map: deque = deque(maxlen=self.MAX_CACHE_SIZE)
        self.map_subscriber = None
        # 建图状态码
        self.mapping_code: deque = deque(maxlen=self.MAX_CACHE_SIZE)
        self.mapping_code_subscriber = None
        # 建图结果
        self.mapping_result: deque = deque(maxlen=self.MAX_CACHE_SIZE)
        self.mapping_result_subscriber = None

        logger.info("MappingSubscriber 初始化完成")

    def map_callback(self, msg):
        """
        全局地图消息回调函数
        Args:
            msg: 订阅到的消息
        """
        try:
            # 处理全局地图消息
            self.map.append({
                'timestamp': rospy.Time.now(),
                'map_msg': msg
            })
        except Exception as e:
            logger.error(f"处理全局地图消息时发生异常: {e}")
            logger.exception("捕获异常")

    def map_start(self):
        """
        开始订阅全局地图（回调函数形式）
        Return: 订阅器对象，失败返回 False
        """
        self.map_subscriber = self._common_subscriber(self.MAP, self.map_callback)
        if not self.map_subscriber:
            logger.error("全局地图订阅器创建失败")
        return self.map_subscriber

    def map_stop(self):
        """
        停止订阅全局地图
        """
        if self.map_subscriber:
            self.map_subscriber.unregister()
            self.map_subscriber = None
            logger.info("停止订阅地图消息")
        return True

    def map_once(self, timeout: float = 5.0):
        """
        单次获取机器人全局地图消息 (阻塞式)
        Args:
            timeout (float): 等待消息的超时时间(s)，默认 5.0
        Returns:
            消息对象，失败返回 False
        """
        return self._common_get_once(self.MAP, timeout)

    def get_recent_map(self, count=10):
        """
        获取最近的全局地图消息
        Args:
            count (int): 获取最近多少条记录，默认10条
        Return:
            最近获取的消息记录列表
        """
        return list(self.map)[-count:] if self.map else []

    def mapping_code_callback(self, msg):
        """
        建图状态码回调函数
        Args:
            msg: 订阅到的消息
        """
        try:
            # 处理建图状态码消息
            self.mapping_code.append({
                'timestamp': rospy.Time.now(),
                'mapping_code_msg': msg
            })
        except Exception as e:
            logger.error(f"处理建图状态码消息时发生异常: {e}")
            logger.exception("捕获异常")

    def mapping_code_start(self):
        """
        开始订阅建图状态码 (回调函数形式)
        Return: 订阅器对象，失败返回 False
        """
        self.mapping_code_subscriber = self._common_subscriber(self.MAPPING_CODE, self.mapping_code_callback)
        if not self.mapping_code_subscriber:
            logger.error("建图状态码订阅器创建失败")
        return self.mapping_code_subscriber

    def mapping_code_stop(self):
        """
        停止订阅建图状态码
        """
        if self.mapping_code_subscriber:
            self.mapping_code_subscriber.unregister()
            self.mapping_code_subscriber = None
            logger.info("停止订阅建图状态码")
        return True

    def mapping_code_once(self, timeout: float = 5.0):
        """
        单次获取机器人建图状态码 (阻塞式)
        Args:
            timeout (float): 等待消息的超时时间(s)，默认 5.0
        Returns:
            消息对象，失败返回 False
        """
        return self._common_get_once(self.MAPPING_CODE, timeout)

    def get_recent_mapping_code(self, count=10):
        """
        获取最近的建图状态码消息
        Args:
            count (int): 获取最近多少条记录，默认10条
        Return:
            最近获取的消息记录列表
        """
        return list(self.mapping_code)[-count:] if self.mapping_code else []

    def mapping_result_callback(self, msg):
        """
        建图结果回调函数
        Args:
            msg: 订阅到的消息
        """
        try:
            # 处理建图结果消息
            self.mapping_result.append({
                'timestamp': rospy.Time.now(),
                'mapping_result_msg': msg
            })
        except Exception as e:
            logger.error(f"处理建图结果消息时发生异常: {e}")
            logger.exception("捕获异常")

    def mapping_result_start(self):
        """
        开始订阅建图结果 (回调函数形式)
        Return: 订阅器对象，失败返回 False
        """
        self.mapping_code_subscriber = self._common_subscriber(self.MAPPING_CODE, self.mapping_code_callback)
        if not self.mapping_code_subscriber:
            logger.error("建图结果订阅器创建失败")
        return self.mapping_code_subscriber

    def mapping_result_stop(self):
        """
        停止订阅建图结果
        """
        if self.mapping_code_subscriber:
            self.mapping_code_subscriber.unregister()
            self.mapping_code_subscriber = None
            logger.info("停止订阅建图结果")
        return True

    def mapping_result_once(self, timeout: float = 5.0):
        """
        单次获取机器人建图结果 (阻塞式)
        Args:
            timeout (float): 等待消息的超时时间(s)，默认 5.0
        Returns:
            消息对象，失败返回 False
        """
        return self._common_get_once(self.MAPPING_CODE, timeout)

    def get_recent_mapping_result(self, count=10):
        """
        获取最近的建图结果消息
        Args:
            count (int): 获取最近多少条记录，默认10条
        Return:
            最近获取的消息记录列表
        """
        return list(self.mapping_result)[-count:] if self.mapping_result else []


"""
导航话题订阅器
"""
class NavigationSubscriber(ROSTopicSubscriber):
    NAVIGATION_CODE = '/zj_humanoid/navigation/navigation_code'
    LOCAL_MAP = '/zj_humanoid/navigation/local_map'
    ODOM_INFO = '/zj_humanoid/navigation/odom_info'
    MAX_CACHE_SIZE = 30

    def __init__(self, rosnode_name='NavigationSubscriber', root_path: str=None, category: str='navigation'):
        """
        导航话题订阅器初始化
        Args:
            rosnode_name (str): 节点名称，默认为 'NavigationSubscriber'
            root_path (str): 工程根路径，默认为None
            category (str): 话题所属的模块
        """
        super().__init__(rosnode_name)
        # 导航状态
        self.navigation_code: deque = deque(maxlen=self.MAX_CACHE_SIZE)
        self.navigation_code_subscriber = None
        # 局部地图
        self.local_map: deque = deque(maxlen=self.MAX_CACHE_SIZE)
        self.local_map_subscriber = None
        # 里程计
        self.odom: deque = deque(maxlen=self.MAX_CACHE_SIZE)
        self.odom_subscriber = None

        logger.info("NavigationSubscriber 初始化完成")

    def navigation_code_callback(self, msg):
        """
        导航状态码回调函数
        Args:
            msg: 订阅到的消息
        """
        try:
            # 处理导航状态消息
            self.navigation_code.append({
                'timestamp': rospy.Time.now(),
                'code_msg': msg
            })
        except Exception as e:
            logger.error(f"处理导航状态码时发生异常: {e}")
            logger.exception("捕获异常")

    def navigation_code_start(self):
        """
        开始订阅导航状态码（回调函数形式)
        Return:
            订阅器对象，失败返回 False
        """
        self.navigation_code_subscriber = self._common_subscriber(self.NAVIGATION_CODE, self.navigation_code_callback)
        if not self.navigation_code_subscriber:
            logger.error("导航状态码订阅器创建失败")
        return self.navigation_code_subscriber

    def navigation_code_stop(self):
        """
        停止订阅导航状态码
        """
        try:
            if self.navigation_code_subscriber:
                self.navigation_code_subscriber.unregister()
                self.navigation_code_subscriber = None
                logger.info("停止订阅导航状态码")
            else:
                logger.warning("导航状态码订阅器不存在，无需停止")
            return True
        except Exception as e:
            logger.error(f"停止订阅导航状态码时发生异常: {e}")
            logger.exception("捕获异常")
            return False

    def navigation_code_once(self, timeout: float = 5.0):
        """
        单次获取机器人导航状态码（阻塞式）
        Args:
            timeout (float): 等待消息的超时时间(s)，默认 5.0
        Returns:
            消息对象，失败返回 False
        """
        return self._common_get_once(self.NAVIGATION_CODE, timeout)

    def get_recent_navigation_code(self, count=10) ->list:
        """
        获取最近的导航状态码
        Args:
            count (int): 获取最近多少条记录，默认10条
        Return:
            最近获取的消息记录列表
        """
        return list(self.navigation_code)[-count:] if self.navigation_code else []

    def local_map_callback(self, msg):
        """
        局部地图回调函数
        Args:
            msg: 订阅到的消息
        """
        try:
            # 处理局部地图消息
            self.local_map.append({
                'timestamp': rospy.Time.now(),
                'map_msg': msg
            })
        except Exception as e:
            logger.error(f"处理局部地图消息时发生异常: {e}")
            logger.exception("捕获异常")

    def local_map_start(self):
        """
        开始订阅局部地图（回调函数形式)
        Return:
            订阅器对象，失败返回 False
        """
        self.local_map_subscriber = self._common_subscriber(self.LOCAL_MAP, self.local_map_callback)
        if not self.local_map_subscriber:
            logger.error("局部地图订阅器创建失败")
        return self.local_map_subscriber

    def local_map_stop(self):
        """
        停止订阅局部地图
        """
        try:
            if self.local_map_subscriber:
                self.local_map_subscriber.unregister()
                self.local_map_subscriber = None
                logger.info("停止订阅局部地图")
            else:
                logger.warning("局部地图订阅器不存在，无需停止")
            return True
        except Exception as e:
            logger.error(f"停止订阅局部地图时发生异常: {e}")
            logger.exception("捕获异常")
            return False

    def local_map_once(self, timeout: float = 5.0):
        """
        单次获取机器人局部地图（阻塞式）
        Args:
            timeout (float): 等待消息的超时时间(s)，默认 5.0
        Returns:
            消息对象，失败返回 False
        """
        return self._common_get_once(self.LOCAL_MAP, timeout)

    def get_recent_local_map(self, count=10) ->list:
        """
        获取最近的局部地图
        Args:
            count (int): 获取最近多少条记录，默认10条
        Return:
            最近获取的消息记录列表
        """
        return list(self.local_map)[-count:] if self.local_map else []

    def odom_callback(self, msg):
        """
        里程计回调函数
        Args:
            msg: 订阅到的消息
        """
        try:
            # 处理里程计消息
            self.odom.append({
                'timestamp': rospy.Time.now(),
                'odom_msg': msg
            })
        except Exception as e:
            logger.error(f"处理里程计消息时发生异常: {e}")
            logger.exception("捕获异常")

    def odom_start(self):
        """
        开始订阅局部地图（回调函数形式)
        Return:
            订阅器对象，失败返回 False
        """
        self.local_map_subscriber = self._common_subscriber(self.LOCAL_MAP, self.local_map_callback)
        if not self.local_map_subscriber:
            logger.error("局部地图订阅器创建失败")
        return self.local_map_subscriber

    def odom_stop(self):
        """
        停止订阅局部地图
        """
        try:
            if self.odom_subscriber:
                self.odom_subscriber.unregister()
                self.odom_subscriber = None
                logger.info("停止订阅里程计")
            else:
                logger.warning("局部地图订阅器不存在，无需停止")
            return True
        except Exception as e:
            logger.error(f"停止订阅里程计时发生异常: {e}")
            logger.exception("捕获异常")
            return False

    def odom_once(self, timeout: float = 5.0):
        """
        单次获取机器人局部地图（阻塞式）
        Args:
            timeout (float): 等待消息的超时时间(s)，默认 5.0
        Returns:
            消息对象，失败返回 False
        """
        return self._common_get_once(self.ODOM_INFO, timeout)

    def get_recent_odom(self, count=10) ->list:
        """
        获取最近的里程计信息
        Args:
            count (int): 获取最近多少条记录，默认10条
        Return:
            最近获取的消息记录列表
        """
        return list(self.odom)[-count:] if self.odom else []


"""
感知话题订阅器
"""
class PerceptionSubscriber(ROSTopicSubscriber):
    PERCEPTION_CODE = '/zj_humanoid/perception/perception_code'
    LOCATION_CODE = '/zj_humanoid/perception/location_code'

    MAX_CACHE_SIZE = 30

    def __init__(self, rosnode_name='PerceptionSubscriber', root_path: str=None, category: str='perception'):
        """
        感知话题订阅器初始化
        Args:
            rosnode_name (str): 节点名称，默认为 'PerceptionSubscriber'
            root_path (str): 工程根路径，默认为None
            category (str): 话题所属的模块
        """
        super().__init__(rosnode_name)

        # 感知错误码
        self.perception_code: deque = deque(maxlen=self.MAX_CACHE_SIZE)
        self.perception_code_subscriber = None
        # 定位错误码
        self.location_code: deque = deque(maxlen=self.MAX_CACHE_SIZE)
        self.location_code_subscriber = None

        logger.info("PerceptionSubscriber 初始化完成")

    def perception_code_callback(self, msg):
        """
        感知状态码消息回调函数
        Args:
            msg: 订阅到的消息
        """
        try:
            # 处理感知状态码消息
            self.perception_code.append({
                'timestamp': rospy.Time.now(),
                'perception_msg': msg
            })
        except Exception as e:
            logger.error(f"处理感知状态消息时发生异常: {e}")
            logger.exception("捕获异常")

    def perception_start(self):
        """
        开始订阅感知状态码 (回调函数形式)
        Return: 订阅器对象，失败返回 False
        """
        self.perception_code_subscriber = self._common_subscriber(self.PERCEPTION_CODE, self.perception_code_callback)
        if not self.perception_code_subscriber:
            logger.error("感知状态码订阅器创建失败")
        return self.perception_code_subscriber

    def perception_stop(self):
        """
        停止订阅感知状态码
        """
        if self.perception_code_subscriber:
            self.perception_code_subscriber.unregister()
            self.perception_code_subscriber = None
            logger.info("停止订阅感知状态码")
        return True
    
    def perception_once(self, timeout: float = 5.0):
        """
        单次获取机器人感知错误码（阻塞式）
        Args:
            timeout (float): 等待消息的超时时间(s)，默认 5.0
        Returns:
            消息对象，失败返回 False
        """
        return self._common_get_once(self.PERCEPTION_CODE, timeout)

    def get_recent_perception(self, count=10):
        """
        获取最近的感知状态码
        Args:
            count (int): 获取最近多少条记录，默认10条
        Return:
            最近获取的消息记录列表
        """
        return list(self.perception_code)[-count:] if self.perception_code else []

    def location_code_callback(self, msg):
        """
        定位状态码回调函数
        Args:
            msg: 订阅到的消息
        """
        try:
            # 处理定位状态消息
            self.location_code.append({
                'timestamp': rospy.Time.now(),
                'location_msg': msg
            })
        except Exception as e:
            logger.error(f"处理定位状态消息时发生异常: {e}")
            logger.exception("捕获异常")

    def location_start(self):
        """
        开始订阅定位状态码 (回调函数形式)
        Return: 订阅器对象，失败返回 False
        """
        self.location_code_subscriber = self._common_subscriber(self.LOCATION_CODE, self.location_code_callback)
        if not self.location_code_subscriber:
            logger.error("定位状态码订阅器创建失败")
        return self.location_code_subscriber

    def location_stop(self):
        """
        停止订阅定位状态码
        """
        if self.location_code_subscriber:
            self.location_code_subscriber.unregister()
            self.location_code_subscriber = None
            logger.info("停止订阅定位状态码")
        return True

    def location_once(self, timeout: float = 5.0):
        """
        单次获取机器人定位状态码消息（阻塞式）
        Args:
            timeout (float): 等待消息的超时时间(s)，默认 5.0
        Returns:
            消息对象，失败返回 False
        """
        return self._common_get_once(self.LOCATION_CODE, timeout)

    def get_recent_location(self, count=10):
        """
        获取最近的定位状态码
        Args:
            count (int): 获取最近多少条记录，默认10条
        Return:
            最近获取的消息记录列表
        """
        return list(self.location_code)[-count:] if self.location_code else []


"""
导航指令动作调用器
对应接口：/zj_humanoid/navigation/navigation
数据类型：navigation/Navigation
Goal     → 任务类型 + 路径点 + 平移要求
Feedback → 实时导航状态 + 故障列表
Result   → 最终状态 + 到达偏差 + 故障原因
"""
class NavigationActionClient(ROSActionClient):
    NAVI_TASK = "/zj_humanoid/navigation/navigation"
    # NavigationState 枚举 → 可读字符串
    NAV_STATE_MAP = {
        0: "Idle",
        1: "Active",
        2: "Running",
        3: "Arrived",
        4: "Canceling",
        5: "Cancelled",
        6: "Succeeded",
        7: "Failed",
        8: "Error",
        9: "Aborted",
    }

    def __init__(self, rosnode_name: str = "NavigationInvoker", root_path: str = None, category: str = "navigation"):
        """
        导航 Action 调用器初始化
        Args:
            rosnode_name (str): 节点名称，默认为 'NavigationInvoker'
            root_path (str):    工程根路径，默认为 None
            category (str):     接口所属的模块类别
        """
        self.ROS_ACTION_types = {
            "navigation/Navigation": NavigationAction,
        }
        super().__init__(rosnode_name)
        logger.info("NavigationActionInvoker 初始化完成")

    @staticmethod
    def build_waypoint(x: float, y: float, z: float = 0.0,
                       qx: float = 0.0, qy: float = 0.0, qz: float = 0.0, qw: float = 1.0,
                       distance_tolerance: float = 0.1, heading_tolerance: float = 0.1,
                       ) -> Waypoint:
        """
        构建单个路径点
        Args:
            x, y, z (float):               位置坐标（米）
            qx, qy, qz, qw (float):        姿态四元数，默认朝前（w=1）
            distance_tolerance (float):    距离容差（米），默认 0.1m
            heading_tolerance (float):     航向容差（弧度），默认 0.1rad ≈ 5.7°
        Returns:
            Waypoint
        """
        wp = Waypoint()
        # 构建位置和姿态
        wp.pose = Pose(
            position=Point(x=x, y=y, z=z),
            orientation=Quaternion(x=qx, y=qy, z=qz, w=qw),
        )
        # 设置容差
        wp.distance_tolerance = distance_tolerance
        wp.heading_tolerance = heading_tolerance
        return wp

    @staticmethod
    def yaw_to_quaternion(yaw_rad: float) -> Quaternion:
        """
        将偏航角 (yaw，弧度) 转换为四元数 (绕 Z 轴旋转)
        Args:
            yaw_rad (float): 偏航角，单位弧度
        Returns:
            Quaternion
        """
        return Quaternion(x=0.0, y=0.0, z=math.sin(yaw_rad / 2.0), w=math.cos(yaw_rad / 2.0))

    @staticmethod
    def build_waypoint_from_yaw(x: float, y: float, yaw: float, z: float = 0.0,
                                distance_tolerance: float = 0.1, heading_tolerance: float = 0.1
                                ) -> Waypoint:
        """
        从位置和偏航角快速构建路径点
        Args:
            x, y (float):               位置坐标（米）
            yaw (float):                偏航角（弧度）
            z (float):                  高度，默认 0
            distance_tolerance (float): 距离容差，默认 0.1m
            heading_tolerance (float):  航向容差，默认 0.1rad
        Returns:
            Waypoint
        """
        quat = NavigationActionClient.yaw_to_quaternion(yaw)
        return NavigationActionClient.build_waypoint(
            x=x,
            y=y,
            z=z,
            qx=quat.x,
            qy=quat.y,
            qz=quat.z,
            qw=quat.w,
            distance_tolerance=distance_tolerance,
            heading_tolerance=heading_tolerance,
        )

    def build_goal(self,
                   waypoints: List[Waypoint],
                   task_type: int = TaskType.Routine,
                   frame_id: str = "map",
                   translation_enable: bool = False,
                   translation_heading: float = 0.0
                   ) -> NavigationGoal:
        """
        构建 NavigationGoal 消息
        Args:
            waypoints (list[Waypoint]): 路径点列表，最后一个为终点，其余为途经点，至少 1 个
            task_type (int):            任务类型枚举值，默认 TaskType.Routine(0)
                                        - 0: Routine (常规导航)
                                        - 1: Charge (充电)
                                        - 2: Parking (停车)
                                        - 3: Carry (搬运)
                                        - 4: Pushing (推动)
                                        - 5: Towing (拖动)
                                        - 默认 None（使用 0=Routine）
            frame_id (str):             坐标系，默认 'map'，其他常用值: 'odom', 'base_link'
            translation_enable (bool):  是否启用平移，默认 False
            translation_heading (float):平移朝向（弧度），仅 enable=True 时生效
        Returns:
            NavigationGoal: 完整的导航目标消息
        Raises:
            ValueError: waypoints 为空时抛出
        """
        # 参数检查
        if not waypoints:
            raise ValueError("waypoints 不能为空，至少需要 1 个路径点")

        # 创建Goal对象
        goal = NavigationGoal()

        # 设置 header (包含时间戳和坐标系)
        goal.header = Header(stamp=rospy.Time.now(), frame_id=frame_id)

        # 设置任务类型
        if task_type is None:
            task_type = TaskType.Routine  # 默认常规导航
        goal.task_type = TaskType()
        goal.task_type.value = task_type
        # 设置路径点
        goal.waypoints = waypoints
        # 设置平移配置
        goal.translation = Translation()
        goal.translation.enable = translation_enable
        goal.translation.heading = translation_heading
        logger.debug(
            f"构建 Goal 完成: {len(waypoints)} 个路径点, "
            f"task_type={task_type}, frame_id='{frame_id}'"
        )
        return goal

    def _navigation_feedback_cb(self, feedback: NavigationActionFeedback):
        """
        导航专用 feedback 回调，解析并打印实时状态与故障信息
        Args:
            feedback (NavigationActionFeedback): 包含：
                - header: 时间戳和坐标系
                - status: actionlib 状态（PENDING, ACTIVE, SUCCEEDED 等）
                - feedback: 实际导航反馈
                  - state: NavigationState (Idle, Running, Arrived 等)
                  - faults: ErrorInfo 数组 (故障代码和消息)
        注：此方法也会更新基类的 _last_feedback 缓存，确保线程安全
        """
        with self._feedback_lock:
            self._last_feedback = feedback

        # 提取导航状态
        nav_state = feedback.feedback.state.value
        state_str = self.NAV_STATE_MAP.get(nav_state, str(nav_state))

        # 处理故障信息
        if feedback.feedback.faults:
            faults_str = "; ".join(
                f"[{fault.code}] {fault.msg}"
                for fault in feedback.feedback.faults
            )
            logger.warning(f"[导航反馈] 状态: {state_str} | 故障: {faults_str}")
        else:
            # 无故障时输出 debug 日志
            logger.debug(f"[导航反馈] 状态: {state_str}")

    def get_navigation_feedback(self) -> NavigationActionFeedback:
        """
        获取最近一次导航 feedback (线程安全)
        Returns:
            NavigationActionFeedback 或 None
        """
        return self.get_last_feedback()

    def get_navigation_feedback_state(self) -> str:
        """
        获取最近一次 feedback 中的导航状态（可读字符串）
        Returns:
            str，如 'Running' / 'Arrived'，未收到时返回 'N/A'
        """
        fb = self.get_last_feedback()
        if fb is None:
            return "N/A"
        nav_state = fb.feedback.state.value
        return self.NAV_STATE_MAP.get(nav_state, str(nav_state))

    def get_navigation_feedback_faults(self) -> list:
        """
        获取最近一次 feedback 中的故障列表
        Returns:
            list[ErrorInfo] 或 []（无故障或尚未收到时）
        """
        fb = self.get_last_feedback()
        if fb is None or not fb.feedback.faults:
            return []
        return fb.feedback.faults

    def get_navigation_feedback_faults_str(self) -> str:
        """
        将故障列表转换为可读字符串
        Returns:
            str，如 "[1001] Motor failed; [2002] GPS error"，无故障时返回 "None"
        """
        faults = self.get_navigation_feedback_faults()
        if not faults:
            return "None"
        return "; ".join(f"[{f.code}] {f.msg}" for f in faults)

    def parse_result(self, action_result: NavigationActionResult) -> dict:
        """
        将 NavigationActionResult 解析为结构化字典，便于断言与日志打印
        Args:
            action_result (NavigationActionResult): 来自 send_goal_and_wait() 的完整 result
                包含嵌套结构：
                - action_result.result.state
                - action_result.result.duration
                - action_result.result.distance_deviation
                - action_result.result.heading_deviation
                - action_result.result.causes
        Returns:
            dict，包含：
            {
                "state_value":         int,      # NavigationState 枚举值
                "state_str":           str,      # "Succeeded", "Failed" 等
                "succeeded":           bool,     # state == Succeeded
                "duration_sec":        float,    # 执行时长（秒）
                "duration_min":        float,    # 执行时长（分钟）
                "distance_deviation":  float,    # 位置偏差（米）
                "heading_deviation":   float,    # 角度偏差（弧度）
                "causes":              list[dict] # [{"code": int, "msg": str}, ...]
            }
            action_result 为 None 时返回空字典 {}
        """
        if action_result is None:
            return {}

        # 访问嵌套的 result 对象
        nav_result = action_result.result

        state_val = nav_result.state.value
        duration_sec = nav_result.duration.to_sec()

        return {
            "state_value": state_val,
            "state_str": self.NAV_STATE_MAP.get(state_val, str(state_val)),
            "succeeded": state_val == NavigationState.Succeeded,
            "duration_sec": duration_sec,
            "duration_min": duration_sec / 60.0,
            "distance_deviation": nav_result.distance_deviation,
            "heading_deviation": nav_result.heading_deviation,
            "causes": [
                {"code": cause.code, "msg": cause.msg}
                for cause in nav_result.causes
            ],
        }

    def get_navigation_result(self) -> dict:
        """
        获取最近一次导航的结果（线程安全）
        Returns:
            dict（通过 parse_result() 解析后的结果），未结束时返回 {}
        """
        action_result = self.get_result(self.NAVI_TASK)
        return self.parse_result(action_result)

    def parse_goal_status_array(self, status_array: GoalStatusArray) -> list:
        """
        解析 GoalStatusArray，转换为结构化列表
        Args:
            status_array (GoalStatusArray): 来自 /navigation/status topic 的消息，包含多个 GoalStatus
        Returns:
            list[dict]，每个 dict 包含：
            {
                "goal_id":      str,           # goal 唯一标识
                "status":       int,           # GoalStatus 枚举值 (0-9)
                "status_str":   str,           # "PENDING", "ACTIVE", "SUCCEEDED" 等
                "text":         str,           # 状态描述文本
                "timestamp":    float          # goal 创建时间戳 (秒)
            }

            status_array 为 None 时返回 []
        """
        if status_array is None:
            return []

        result = []
        for goal_status in status_array.status_list:
            result.append({
                "goal_id": goal_status.goal_id.id,
                "status": goal_status.status,
                "status_str": self.GOAL_STATUS_MAP.get(goal_status.status, str(goal_status.status)),
                "text": goal_status.text,
                "timestamp": goal_status.goal_id.stamp.to_sec(),
            })
        return result

    def get_current_goal_status(self) -> dict:
        """
        获取当前导航任务的 actionlib 状态（来自 status topic）
        该方法订阅 status topic 并返回最近一次收到的状态信息。
        通常用于与 get_state() 配合进行状态监控。
        Returns:
            dict，包含：
            {
                "goal_id":      str,
                "status":       int,
                "status_str":   str,
                "text":         str
            }
            未收到时返回 {}
        Note:
            这是对 SimpleActionClient.get_state() 的补充，
            提供了 status topic 中的额外信息（如 text 描述）
        """
        current_state = self.get_state(self.NAVI_TASK)
        if current_state is None:
            return {}

        return {
            "goal_id": "current",  # 实际 ID 需通过订阅 status 获取
            "status": current_state,
            "status_str": self.GOAL_STATUS_MAP.get(current_state, str(current_state)),
            "text": "当前导航状态",
        }

    def _status_callback(self, status_array: GoalStatusArray):
        """
        Status topic 的订阅回调（可选）
        该方法可在 __init__ 中注册，用于实时监控 goal 状态变化。
        Args:
            status_array (GoalStatusArray): 最新的状态数组
        """
        parsed_statuses = self.parse_goal_status_array(status_array)

        # 只关注当前导航任务的状态变化
        for status in parsed_statuses:
            status_str = status["status_str"]
            logger.debug(
                f"[Status] Goal: {status['goal_id'][:8]}... "
                f"Status: {status_str} - {status['text']}"
            )

    def subscribe_status(self):
        """
        订阅 status topic 以实时监控 goal 状态（可选）
        该方法在需要实时监控时调用，比如在后台持续监测导航状态。
        """
        rospy.Subscriber(
            f"{self.NAVI_TASK}/status",
            GoalStatusArray,
            self._status_callback
        )
        logger.info(f"已订阅 {self.NAVI_TASK}/status")

    def cancel_navigation(self) -> bool:
        """
        取消当前导航任务

        该方法发送取消请求，但不阻塞等待取消完成。
        可通过 wait_for_cancellation() 等待取消完成。

        Returns:
            bool，True 表示成功发送取消请求
        """
        try:
            self.cancel_goal(self.NAVI_TASK)
            logger.info("导航取消请求已发送")
            return True
        except Exception as e:
            logger.error(f"发送取消请求失败: {e}")
            return False

    def navigate(self,
                 waypoints: List[Waypoint],
                 task_type: int = TaskType.Routine,
                 frame_id: str = "map",
                 translation_enable: bool = False,
                 translation_heading: float = 0.0,
                 execute_timeout: float = 0.0,
                 feedback_cb = None,
                 server_timeout: float = 5.0
                 ) -> dict:
        """
        【同步】发送导航任务，阻塞直到任务结束，返回解析后的结果字典
        Args:
            waypoints (list[Waypoint]):     路径点列表（≥1个，最后一个为终点）
            task_type (int):                任务类型，默认 Routine(0)
            frame_id (str):                 坐标系，默认 'map'
            translation_enable (bool):      是否启用平移
            translation_heading (float):    平移朝向（弧度）
            execute_timeout (float):        执行超时秒数，0=无限等待
            feedback_cb (Callable):         自定义 feedback 回调，None 使用内置导航回调
            server_timeout (float):         等待 server 超时秒数
        Returns:
            解析后的结果字典（见 parse_result），失败时返回空字典
        """
        try:
            goal = self.build_goal(
                waypoints=waypoints,
                task_type=task_type,
                frame_id=frame_id,
                translation_enable=translation_enable,
                translation_heading=translation_heading,
            )
        except ValueError as e:
            logger.error(f"[navigate] goal 构建失败: {e}")
            return {}

        cb = feedback_cb if feedback_cb else self._navigation_feedback_cb

        terminal_state, result = self._common_action_caller(
            action_name=self.NAVI_TASK,
            goal=goal,
            description="导航任务",
            execute_timeout=execute_timeout,
            feedback_cb=cb,
        )

        parsed = self.parse_result(result)
        if parsed:
            logger.info(
                f"[navigate] 结果 → 状态: {parsed['state_str']} | "
                f"耗时: {parsed['duration_min']:.2f}min | "
                f"距离偏差: {parsed['distance_deviation']:.3f}m | "
                f"航向偏差: {parsed['heading_deviation']:.4f}rad"
            )
            if parsed["causes"]:
                for c in parsed["causes"]:
                    logger.warning(f"[navigate] 故障原因 [{c['code']}]: {c['msg']}")
        return parsed

    def navigate_async(self, waypoints: List[Waypoint],
                       task_type: int = TaskType.Routine,
                       frame_id: str = "map",
                       translation_enable: bool = False,
                       translation_heading: float = 0.0,
                       done_cb=None,
                       feedback_cb=None,
                       server_timeout: float = 5.0
                       ):
        """
        【异步】发送导航任务，立即返回，不阻塞
        Args:
            waypoints (list[Waypoint]):     路径点列表
            task_type (int):                任务类型
            frame_id (str):                 坐标系
            translation_enable (bool):      是否启用平移
            translation_heading (float):    平移朝向
            done_cb (Callable):             完成回调，签名为 (terminal_state, result) -> None
            feedback_cb (Callable):         反馈回调，默认使用内置导航回调
            server_timeout (float):         等待 server 超时秒数
        Returns:
            SimpleActionClient 对象，可用于后续查询/取消
        """
        try:
            goal = self.build_goal(
                waypoints=waypoints,
                task_type=task_type,
                frame_id=frame_id,
                translation_enable=translation_enable,
                translation_heading=translation_heading,
            )
        except ValueError as e:
            logger.error(f"[navigate_async] goal 构建失败: {e}")
            return None
        cb = feedback_cb if feedback_cb else self._navigation_feedback_cb
        return self.send_goal_async(
            action_name=self.NAVI_TASK,
            goal=goal,
            done_cb=done_cb,
            feedback_cb=cb,
        )

    def navigate_to_single_point(self, x: float, y: float, yaw: float = None,
                                 timeout: float = 120.0) -> dict:
        """
        同步导航到单个点
        Args:
            x, y (float):      目标位置坐标（米）
            yaw (float):       目标偏航角（弧度），None=不指定方向
            timeout (float):   执行超时秒数，默认 120s
        Returns:
            解析后的结果字典
        """
        if yaw is not None:
            waypoint = self.build_waypoint_from_yaw(x, y, yaw)
        else:
            waypoint = self.build_waypoint(x, y)

        return self.navigate(
            waypoints=[waypoint],
            execute_timeout=timeout,
        )

    def navigate_to_waypoints(self, waypoints: List[Waypoint], task_type: int = TaskType.Routine,
                              timeout: float = 300.0) -> Optional[Dict]:
        """
        同步导航到多个路径点
        Args:
            waypoints (List[Waypoint]): 路径点列表
            task_type (int):            任务类型，默认 Routine(0)
            timeout (float):            执行超时秒数，默认 300s
        Returns:
            解析后的结果字典
        """
        return self.navigate(
            waypoints=waypoints,
            task_type=task_type,
            execute_timeout=timeout,
        )

    def is_navigating(self) -> bool:
        """
        判断是否正在导航（状态为 ACTIVE）
        Returns:
            bool
        """
        return self.is_active(self.NAVI_TASK)

    def get_navigation_state(self) -> str:
        """
        获取当前导航的 GoalStatus 状态（可读字符串）
        Returns:
            str，如 'ACTIVE', 'SUCCEEDED', 'ABORTED' 等
        """
        return self.get_state_str(self.NAVI_TASK)

    def get_navigation_result_summary(self) -> str:
        """
        获取导航结果的人类可读摘要
        Returns:
            str，如：
            "✓ 导航成功！耗时 2.5 分钟，位置偏差 0.15m，角度偏差 0.05rad，无故障"
            "✗ 导航失败（Failed），耗时 5.0 分钟，故障: [1001] Motor error; [2002] GPS lost"
            "未获取到导航结果" （未结束时）
        """
        result_dict = self.get_navigation_result()

        if not result_dict:
            return "未获取到导航结果"

        state_str = result_dict["state_str"]
        duration = result_dict["duration_min"]
        dist_dev = result_dict["distance_deviation"]
        head_dev = result_dict["heading_deviation"]
        causes = result_dict["causes"]

        if result_dict["succeeded"]:
            causes_str = "无故障" if not causes else "; ".join(
                f"[{c['code']}] {c['msg']}" for c in causes
            )
            return (
                f"✓ 导航成功！"
                f"耗时 {duration:.2f} 分钟，"
                f"位置偏差 {dist_dev:.3f}m，"
                f"角度偏差 {head_dev:.4f}rad，"
                f"{causes_str}"
            )
        else:
            causes_str = "; ".join(
                f"[{c['code']}] {c['msg']}" for c in causes
            ) if causes else "无故障信息"
            return (
                f"✗ 导航失败（{state_str}），"
                f"耗时 {duration:.2f} 分钟，"
                f"故障: {causes_str}"
            )

    def get_status_summary(self, status_array: GoalStatusArray) -> str:
        """
        将 GoalStatusArray 转换为人类可读的总结
        Args:
            status_array (GoalStatusArray): 状态数组
        Returns:
            str，如：
            "3 个 goal，其中 1 个 ACTIVE，2 个 SUCCEEDED"
        """
        if status_array is None or not status_array.status_list:
            return "未收到状态信息"

        statuses = self.parse_goal_status_array(status_array)

        # 统计各状态的数量
        status_count = {}
        for status in statuses:
            status_str = status["status_str"]
            status_count[status_str] = status_count.get(status_str, 0) + 1

        # 生成摘要
        summary_parts = [f"{len(statuses)} 个 goal"]
        for status_str, count in sorted(status_count.items()):
            summary_parts.append(f"{count} 个 {status_str}")

        return "，其中 ".join(summary_parts)

