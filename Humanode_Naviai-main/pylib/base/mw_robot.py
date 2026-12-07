# --*--utf8--*--
from collections import deque
import rospy
import rosservice
from loguru import logger
from ..common import ROSServiceCaller
from ..common import ROSTopicSubscriber


"""
机器人基本信息
"""
class RobotBasicServiceCaller(ROSServiceCaller):
    def __init__(self, rosnode_name: str='RobotBasicCaller'):
        """
        机器人信息服务调用器初始化
        Args:
            rosnode_name (str): 节点名称, 默认为 'RobotBasicCaller'
        """
        super().__init__(rosnode_name)
        logger.info("RobotBasicCaller初始化完成")
        
    def basic_info(self):
        """
        获取机器人基本信息
        Return: 服务响应信息, 失败返回 False
        """
        service_name = '/zj_humanoid/robot/basic_info'
        return self._common_caller(service_name)
    
    def faceplay_media(self, media_file: str, loop: bool = False, duration: float = 0.0):
        """
        机器人面部显示视频
        Args:
            media_file (str): 视频文件路径, 可以是视频或图像文件
            loop (bool): 是否循环播放, 默认为 False
            duration (float): 播放时长 (秒) , 0 表示无限或默认时长
        Return: 服务响应信息, 失败返回 False
        """
        service_name = '/zj_humanoid/robot/face_show/media_play'
        request = {"media_path": media_file, "loop": loop, "duration": duration}
        return self._common_caller(service_name, request)
    
    def faceplay_text(self, txt: str, force_stop: bool=False):
        """
        机器人面部显示文字
        Args:
            txt (str): 显示的文本
            force_stop (bool): 是否强制停止当前显示, 默认为 False
        Return: 服务响应信息, 失败返回 False
        """
        service_name = '/zj_humanoid/robot/face_show/text_show'
        request = {"text": txt, "force_stop": force_stop}
        return self._common_caller(service_name, request)

    def joint_setzero(self, mode: int = 0, joint_ids: str = "0"):
        """
        启动机器人自动标零
        Args:
            mode (int): 标零模式, 默认为 0
            joint_ids (str): 关节ID列表, 逗号分隔, 如 "5,99", 默认为 "0"
        Return: 服务响应信息, 失败返回 False
        """
        service_name = '/zj_humanoid/robot/joint_motor/set_zero'
        request = {'mode': mode, 'joint_ids': joint_ids}
        return self._common_caller(service_name, request)

    def orin_wifi_connect(self, wifi_name: str, wifi_pwd: str):
        """
        Orin连接WiFi热点
        Args:
            wifi_name (str): WiFi名称
            wifi_pwd (str): WiFi密码
        Return: 服务响应信息, 失败返回 None
        """
        service_name = '/zj_humanoid/robot/orin_states/connect_wifi'
        request = {'wifi_name': wifi_name, 'wifi_password': wifi_pwd}
        return self._common_caller(service_name, request)

    def pico_wifi_connect(self, wifi_name: str, wifi_pwd: str):
        """
        Pico连接WiFi热点
        Args:
            wifi_name (str): WiFi名称
            wifi_pwd (str): WiFi密码
        Return: 服务响应信息, 失败返回 None
        """
        service_name = '/zj_humanoid/robot/pico_states/connect_wifi'
        request = {'wifi_name': wifi_name, 'wifi_password': wifi_pwd}
        return self._common_caller(service_name, request)

    def orin_wifi_list(self):
        """
        Orin查询附近WiFi热点
        Return: 服务响应信息, 失败返回 None
        """
        service_name = '/zj_humanoid/robot/orin_states/wifi_list'
        return self._common_caller(service_name)
        
    def pico_wifi_list(self):
        """
        Pico查询附近WiFi热点
        Return: 服务响应信息, 失败返回 None
        """
        service_name = '/zj_humanoid/robot/pico_states/wifi_list'
        return self._common_caller(service_name)

    def state_set_off(self):
        """
        机器人设置大小脑关机
        Return: 服务响应信息, 失败返回 False
        """
        service_name = '/zj_humanoid/robot/set_robot_state/OFF'
        return self._common_caller(service_name)

    def state_set_restart(self):
        """
        机器人设置重新进入可运动状态
        Return: 服务响应信息, 失败返回 False
        """
        service_name = '/zj_humanoid/robot/set_robot_state/restart'
        return self._common_caller(service_name)

    def state_set_run(self):
        """
        机器人设置可运动状态
        Return: 服务响应信息, 失败返回 False
        """
        service_name = '/zj_humanoid/robot/set_robot_state/run'
        return self._common_caller(service_name)

    def state_set_stop(self):
        """
        机器人设置软急停状态
        Return: 服务响应信息, 失败返回 False
        """
        service_name = '/zj_humanoid/robot/set_robot_state/stop'
        return self._common_caller(service_name)
    
    def monitor_config():
        """
        获取机器人后台监控（开机自检话题）
        Return: 服务响应信息，失败返回 False
        """
        service_name = '/zj_humanoid/robot/monitor_reload_config'
        return self._common_caller(service_name)


"""
机器人关节信息订阅器
"""
class JointSubscriber(ROSTopicSubscriber):
    JOINT_ERROR = '/zj_humanoid/robot/joint_motor/errors'
    JOINT_TEMPERATURE = '/zj_humanoid/robot/joint_motor/temperatures'
    MONITOR = '/zj_humanoid/robot/monitor_status'
    MAX_CACHE_SIZE = 30

    def __init__(self, rosnode_name='JointSubscriber'):
        """
        机器人关节话题订阅器初始化
        Args:
            rosnode_name (str): 节点名称, 默认为 'JointSubscriber'
        """
        super().__init__(rosnode_name)
        # 关节错误
        self.error: deque = deque(maxlen=self.MAX_CACHE_SIZE)
        self.error_subscriber = None
        # 关节温度
        self.temperature: deque = deque(maxlen=self.MAX_CACHE_SIZE)
        self.temperature_subscriber = None   
        #状态检测
        self.monitor: deque = deque(maxlen=self.MAX_CACHE_SIZE)
        self.monitor_subscriber = None

        logger.info("JointSubscriber初始化完成")

    def error_callback(self, msg):
        """
        关节错误消息回调函数
        Args:
            msg: 关节错误消息
        """
        try:
            # 处理关节错误消息
            self.error.append({
                'timestamp': rospy.Time.now(),
                'error_msg': msg
            })
        except Exception as e:
            logger.error(f"处理关节错误消息时发生异常: {e}")
            logger.exception("捕获异常")

    def error_start(self):
        """
        开始订阅机器人关节错误 (回调函数形式)
        Return: 订阅器对象, 失败返回 False
        """
        self.error_subscriber = self._common_subscriber(self.JOINT_ERROR, self.error_callback)
        if not self.error_subscriber:
            logger.error("关节错误消息订阅器创建失败")
        return self.error_subscriber

    def error_stop(self):
        """
        停止订阅关节错误
        Returns:
            bool: 是否成功停止
        """
        try:
            if self.error_subscriber:
                self.error_subscriber.unregister()
                self.error_subscriber = None
                logger.info("已停止订阅关节错误")
            else:
                logger.warning("关节错误订阅器不存在, 无需停止")
            return True
        except Exception as e:
            logger.error(f"停止关节错误订阅器时发生异常: {e}")
            logger.exception("捕获异常")
            return False

    def error_msg_once(self, timeout: float = 5.0):
        """
        单次获取关节错误消息 (阻塞式) 
        Args:
            timeout (float): 等待消息的超时时间(s), 默认 5.0
        Returns:
            消息对象, 失败返回 False
        """
        return self._common_get_once(self.JOINT_ERROR, timeout)

    def get_recent_error(self, count: int = 10) -> list:
        """
        获取最近的关节错误消息
        Args:
            count (int): 获取最近多少条记录, 默认 10 条
        Returns:
            电池记录列表
        """
        return list(self.error)[-count:] if self.error else []

    def temperature_callback(self, msg):
        """
        关节温度消息回调函数
        Args:
            msg: 关节温度消息
        """
        try:
            # 处理关节温度消息
            self.temperature.append({
                'timestamp': rospy.Time.now(),
                'temperature_msg': msg
            })
        except Exception as e:
            logger.error(f"处理关节温度消息时发生异常: {e}")
            logger.exception("捕获异常")

    def temperature_start(self):
        """
        开始订阅机器人关节温度(回调函数形式)
        Return: 订阅器对象, 失败返回 False
        """
        self.temperature_subscriber = self._common_subscriber(self.JOINT_TEMPERATURE, self.temperature_callback)
        if not self.temperature_subscriber:
            logger.error("关节温度订阅器创建失败")
        return self.temperature_subscriber

    def temperature_stop(self):
        """
        停止订阅关节温度
        Returns:
            bool: 是否成功停止
        """
        try:
            if self.temperature_subscriber:
                self.temperature_subscriber.unregister()
                self.temperature_subscriber = None
                logger.info("已停止订阅关节温度")
            else:
                logger.warning("关节温度订阅器不存在, 无需停止")
            return True
        except Exception as e:
            logger.error(f"停止关节温度订阅器时发生异常: {e}")
            logger.exception("捕获异常")
            return False

    def temperature_msg_once(self, timeout: float = 5.0):
        """
        单次获取关节温度消息 (阻塞式) 
        Args:
            timeout (float): 等待消息的超时时间(s), 默认 5.0
        Returns:
            消息对象, 失败返回 False
        """
        return self._common_get_once(self.JOINT_ERROR, timeout)

    def get_recent_temperatures(self, count: int = 10) -> list:
        """
        获取最近的关节温度消息
        Args:
            count (int): 获取最近多少条记录, 默认 10 条
        Returns:
            关节温度记录列表
        """
        return list(self.temperature)[-count:] if self.temperature else []
    
    def monitor_callback(self, msg):
        """
        监控状态消息回调函数
        Args:
            msg: zj_robot/ModulesMonitor 消息对象
        """
        try:
            self.monitor.append({
                'timestamp': rospy.Time.now(),
                'monitor_msg': msg
            })
        except Exception as e:
            logger.error(f"处理监控状态消息时发生异常: {e}")
            logger.exception("捕获异常")

    def monitor_start(self) -> bool:
        """
        开始订阅机器人监控状态 (回调函数形式) 
        Returns:
            bool: 订阅器创建成功返回 True, 失败返回 False
        """
        self.monitor_subscriber = self._common_subscriber(self.MONITOR, self.monitor_callback)
        if not self.monitor_subscriber:
            logger.error("监控状态订阅器创建失败")
            return False
        return True

    def monitor_stop(self) -> bool:
        """
        停止订阅监控状态
        Returns:
            bool: 是否成功停止
        """
        try:
            if self.monitor_subscriber:
                self.monitor_subscriber.unregister()
                self.monitor_subscriber = None
                logger.info("已停止订阅监控状态")
            else:
                logger.warning("监控状态订阅器不存在, 无需停止")
            return True
        except Exception as e:
            logger.error(f"停止监控状态订阅器时发生异常: {e}")
            logger.exception("捕获异常")
            return False

    def monitor_msg_once(self, timeout: float = 5.0):
        """
        单次获取监控状态消息 (阻塞式) 
        Args:
            timeout (float): 等待消息的超时时间(s), 默认 5.0
        Returns:
            消息对象 (zj_robot/ModulesMonitor) , 失败返回 False
        """
        return self._common_get_once(self.MONITOR, timeout)

    def get_recent_monitor(self, count: int = 10) -> list:
        """
        获取最近的监控状态消息记录
        Args:
            count (int): 获取记录数量, 默认 10
        Returns:
            list: 包含时间戳和消息对象的记录列表
        """
        return list(self.monitor)[-count:] if self.monitor else []


"""
机器人电池信息订阅器
"""
class BatterySubscriber(ROSTopicSubscriber):
    BATTERY_INFO = '/zj_humanoid/robot/battery_info'
    MAX_CACHE_SIZE = 50

    def __init__(self, rosnode_name='BatterySubscriber'):
        """
        机器人电池话题订阅器初始化
        Args:
            rosnode_name (str): 节点名称, 默认为 'BatterySubscriber'
        """
        super().__init__(rosnode_name)
        # 电池信息
        self.battery: deque = deque(maxlen=self.MAX_CACHE_SIZE)
        self.battery_subscriber = None

        logger.info("BatterySubscriber初始化完成")

    def battery_callback(self, msg):
        """
        电池信息消息回调函数
        Args:
            msg: sensor_msgs/BatteryState 消息对象
        """
        try:
            self.battery.append({
                'timestamp': rospy.Time.now(),
                'battery_msg': msg
            })
        except Exception as e:
            logger.error(f"处理电池信息消息时发生异常: {e}")
            logger.exception("捕获异常")

    def battery_start(self) -> bool:
        """
        开始订阅机器人电池信息 (回调函数形式) 
        Returns:
            订阅器对象, 失败返回 False
        """
        self.battery_subscriber = self._common_subscriber(self.BATTERY_INFO, self.battery_callback)
        if not self.battery_subscriber:
            logger.error("电池信息订阅器创建失败")
        return self.battery_subscriber

    def battery_stop(self) -> bool:
        """
        停止订阅电池信息
        Returns:
            bool: 是否成功停止
        """
        try:
            if self.battery_subscriber:
                self.battery_subscriber.unregister()
                self.battery_subscriber = None
                logger.info("已停止订阅电池信息")
            else:
                logger.warning("电池信息订阅器不存在, 无需停止")
            return True
        except Exception as e:
            logger.error(f"停止电池信息订阅器时发生异常: {e}")
            logger.exception("捕获异常")
            return False

    def battery_msg_once(self, timeout: float = 5.0):
        """
        单次获取机器人电池信息消息 (阻塞式) 
        Args:
            timeout (float): 等待消息的超时时间(s), 默认 5.0
        Returns:
            消息对象, 失败返回 False
        """
        return self._common_get_once(self.BATTERY_INFO, timeout)

    def get_recent_info(self, count: int = 10) -> list:
        """
        获取最近的电池信息消息
        Args:
            count (int): 获取最近多少条记录, 默认 10 条
        Returns:
            电池记录列表
        """
        return list(self.battery)[-count:] if self.battery else []


"""
主控话题订阅器
"""
class ControllerSubscriber(ROSTopicSubscriber):
    ORIN_ERROR = '/zj_humanoid/robot/orin_states/errors'
    PICO_ERROR = '/zj_humanoid/robot/pico_states/errors'
    ORIN_RESOURCE = '/zj_humanoid/robot/orin_states/resource'
    PICO_RESOURCE = '/zj_humanoid/robot/pico_states/resource'
    CONNECTION_STATE = '/zj_humanoid/robot/connection_status'
    MAX_CACHE_SIZE = 50

    def __init__(self, rosnode_name='ControllerSubscriber'):
        """
        主控单元相关话题订阅器初始化
        Args:
            rosnode_name (str): 节点名称, 默认为 'ControllerSubscriber'
        """
        super().__init__(rosnode_name)
        # Orin错误
        self.OrinErrs: deque = deque(maxlen=self.MAX_CACHE_SIZE)
        self.OrinErrs_subscriber = None
        # Orin资源
        self.OrinResource: deque = deque(maxlen=self.MAX_CACHE_SIZE)
        self.OrinResource_subscriber = None
        # Pico错误
        self.PicoErrs: deque = deque(maxlen=self.MAX_CACHE_SIZE)
        self.PicoErrs_subscriber = None
        # Pico资源
        self.PicoResource: deque = deque(maxlen=self.MAX_CACHE_SIZE)
        self.PicoResource_subscriber = None
        #连接状态
        self.connection_states: deque = deque(maxlen=self.MAX_CACHE_SIZE)
        self.connection_subscriber = None

        logger.info("ControllerSubscriber初始化完成")

    def orin_error_callback(self, msg):
        """
        Orin错误消息回调函数
        Args:
            msg: 订阅到的消息
        """
        try:
            # 处理orin错误消息
            self.OrinErrs.append({
                'timestamp': rospy.Time.now(),
                'error_msg': msg
            })
        except Exception as e:
            logger.error(f"处理Orin错误消息时发生异常: {e}")
            logger.exception("捕获异常")

    def orin_error_start(self):
        """
        开始订阅Orin错误 (回调函数形式)
        Return:
            订阅器对象, 失败返回 False
        """
        self.OrinErrs_subscriber = self._common_subscriber(self.ORIN_ERROR, self.orin_error_callback)
        if not self.OrinErrs_subscriber:
            logger.error("Orin错误订阅器创建失败")
        return self.OrinErrs_subscriber

    def orin_error_stop(self):
        """
        停止订阅Orin错误
        """
        try:
            if self.OrinErrs_subscriber:
                self.OrinErrs_subscriber.unregister()
                self.OrinErrs_subscriber = None
                logger.info("已停止订阅Orin错误")
            else:
                logger.warning("Orin错误订阅器不存在, 无需停止")
            return True
        except Exception as e:
            logger.error(f"停止Orin错误订阅器时发生异常: {e}")
            logger.exception("捕获异常")
            return False

    def get_recent_orin_error(self, count=10):
        """
        获取最近的Orin错误消息
        Args:
            count (int): 获取最近多少条记录, 默认10条
        Return: 获取到的消息记录列表
        """
        return list(self.OrinErrs)[-count:] if self.OrinErrs else []

    def orin_error_msg_once(self, timeout: float = 5.0):
        """
        单次获取机器人Orin错误消息 (阻塞式) 
        Args:
            timeout (float): 等待消息的超时时间(s), 默认 5.0
        Returns:
            消息对象, 失败返回 False
        """
        return self._common_get_once(self.ORIN_ERROR, timeout)

    def pico_error_callback(self, msg):
        """
        Pico错误消息回调函数
        Args:
            msg: 订阅到的消息
        """
        try:
            # 处理pico错误消息
            self.PicoErrs.append({
                'timestamp': rospy.Time.now(),
                'error_msg': msg
            })
        except Exception as e:
            logger.error(f"处理Pico错误消息时发生异常: {e}")
            logger.exception("捕获异常")

    def pico_error_start(self):
        """
        开始订阅Pico错误/回调函数形式
        Return: 订阅器对象, 失败返回 False
        """
        self.PicoErrs_subscriber = self._common_subscriber(self.PICO_ERROR, self.pico_error_callback)
        if not self.PicoErrs_subscriber:
            logger.error("Pico错误订阅器创建失败")
        return self.PicoErrs_subscriber

    def pico_error_stop(self):
        """
        停止订阅Pico错误
        """
        try:
            if self.PicoErrs_subscriber:
                self.PicoErrs_subscriber.unregister()
                self.PicoErrs_subscriber = None
                logger.info("已停止订阅Pico错误")
            else:
                logger.warning("Pico错误订阅器不存在, 无需停止")
            return True
        except Exception as e:
            logger.error(f"停止Pico错误订阅器时发生异常: {e}")
            logger.exception("捕获异常")
            return False

    def get_recent_pico_error(self, count=10):
        """
        获取最近的Pico错误消息
        Args:
            count (int): 获取最近多少条记录, 默认10条
        Return: 获取到的消息记录列表
        """
        return list(self.PicoErrs)[-count:] if self.PicoErrs else []

    def pico_error_msg_once(self, timeout: float = 5.0):
        """
        单次获取机器人Pico错误消息 (阻塞式) 
        Args:
            timeout (float): 等待消息的超时时间(s), 默认 5.0
        Returns:
            消息对象, 失败返回 False
        """
        return self._common_get_once(self.PICO_ERROR, timeout)

    def orin_resource_callback(self, msg):
        """
        Orin资源消息回调函数
        Args:
            msg: 订阅到的消息
        """
        try:
            # 处理orin资源消息
            self.OrinResource.append({
                'timestamp': rospy.Time.now(),
                'resource_msg': msg
            })
        except Exception as e:
            logger.error(f"处理Orin资源消息时发生异常: {e}")
            logger.exception("捕获异常")

    def orin_resource_start(self):
        """
        开始订阅Orin资源/回调函数形式
        Return: 订阅器对象, 失败返回 False
        """
        self.OrinResource_subscriber = self._common_subscriber(self.ORIN_RESOURCE, self.orin_resource_callback)
        if not self.OrinResource_subscriber:
            logger.error("Orin资源订阅器创建失败")
        return self.OrinResource_subscriber

    def orin_resource_stop(self):
        """
        停止订阅Orin资源
        """
        try:
            if self.OrinResource_subscriber:
                self.OrinResource_subscriber.unregister()
                self.OrinResource_subscriber = None
                logger.info("已停止订阅Orin资源")
            else:
                logger.warning("Orin资源订阅器不存在, 无需停止")
            return True
        except Exception as e:
            logger.error(f"停止Orin资源订阅器时发生异常: {e}")
            logger.exception("捕获异常")
            return False

    def get_recent_orin_resource(self, count=10):
        """
        获取最近的Orin资源消息
        Args:
            count (int): 获取最近多少条记录, 默认10条
        Return: orin资源记录列表
        """
        return list(self.OrinResource)[-count:] if self.OrinResource else []

    def orin_resource_msg_once(self, timeout: float = 5.0):
        """
        单次获取机器人Orin资源消息 (阻塞式) 
        Args:
            timeout (float): 等待消息的超时时间(s), 默认 5.0
        Returns:
            消息对象, 失败返回 False
        """
        return self._common_get_once(self.ORIN_RESOURCE, timeout)

    def pico_resource_callback(self, msg):
        """
        Pico资源消息回调函数
        Args:
            msg: 订阅到的消息
        """
        try:
            # 处理pico资源消息
            self.PicoResource.append({
                'timestamp': rospy.Time.now(),
                'resource_msg': msg
            })
        except Exception as e:
            logger.error(f"处理Pico资源消息时发生异常: {e}")
            logger.exception("捕获异常")

    def pico_resource_start(self):
        """
        开始订阅Pico资源/回调函数形式
        Return: 订阅器对象, 失败返回 False
        """
        self.PicoResource_subscriber = self._common_subscriber(self.PICO_RESOURCE, self.pico_resource_callback)
        if not self.PicoResource_subscriber:
            logger.error("Pico资源订阅器创建失败")
        return self.PicoResource_subscriber

    def pico_resource_stop(self):
        """
        停止订阅Pico资源
        """
        try:
            if self.PicoResource_subscriber:
                self.PicoResource_subscriber.unregister()
                self.PicoResource_subscriber = None
                logger.info("已停止订阅Pico资源")
            else:
                logger.warning("Pico资源订阅器不存在, 无需停止")
            return True
        except Exception as e:
            logger.error(f"停止Pico资源订阅器时发生异常: {e}")
            logger.exception("捕获异常")
            return False

    def get_recent_pico_resource(self, count=10):
        """
        获取最近的Pico资源消息
        Args:
            count (int): 获取最近多少条记录, 默认10条
        Return: 获取到的消息记录列表
        """
        return list(self.PicoResource)[-count:] if self.PicoResource else []

    def pico_resource_msg_once(self, timeout: float = 5.0):
        """
        单次获取机器人Pico资源消息 (阻塞式) 
        Args:
            timeout (float): 等待消息的超时时间(s), 默认 5.0
        Returns:
            消息对象, 失败返回 False
        """
        return self._common_get_once(self.PICO_RESOURCE, timeout)
    
    def connection_callback(self, msg):
        """
        连接状态消息的回调函数
        Args:
            msg: zj_robot/RobotState 消息对象
        """
        try:
            self.connection_states.append({
                'timestamp': rospy.Time.now(),
                'state_msg': msg
            })
            # 可选: 打印或记录关键信息
            logger.debug(f"收到连接状态: state={msg.state}, state_info={msg.state_info}")
        except Exception as e:
            logger.error(f"处理连接状态消息时发生异常: {e}")
            logger.exception("捕获异常")

    def connection_start(self) -> bool:
        """
        开始订阅连接状态话题 (回调形式) 
        Returns:
            bool: 订阅器是否创建成功
        """
        self.connection_subscriber = self._common_subscriber(self.CONNECTION_STATE, self.connection_callback)
        if not self.connection_subscriber:
            logger.error("连接状态订阅器创建失败")
            return False
        return True

    def connection_stop(self) -> bool:
        """
        停止订阅连接状态话题
        Returns:
            bool: 是否成功停止
        """
        try:
            if self.connection_subscriber:
                self.connection_subscriber.unregister()
                self.connection_subscriber = None
                logger.info("已停止订阅连接状态")
            else:
                logger.warning("连接状态订阅器不存在, 无需停止")
            return True
        except Exception as e:
            logger.error(f"停止连接状态订阅器时发生异常: {e}")
            logger.exception("捕获异常")
            return False

    def get_recent_connection(self, count: int = 10) -> list:
        """
        获取最近 count 条连接状态消息记录
        Args:
            count (int): 获取记录数量, 默认 10
        Returns:
            list: 包含时间戳和消息对象的记录列表
        """
        return list(self.connection_states)[-count:] if self.connection_states else []

    def connection_msg_once(self, timeout: float = 5.0):
        """
        单次获取连接状态消息 (阻塞式) 
        Args:
            timeout (float): 等待超时时间 (秒) , 默认 5.0
        Returns:
            消息对象 (zj_robot/RobotState) , 失败返回 False
        """
        return self._common_get_once(self.CONNECTION_STATE, timeout)


"""
机器人状态机话题订阅器
"""
class StateSubscriber(ROSTopicSubscriber):
    ROBOT_STATE = '/zj_humanoid/robot/robot_state'
    WORK_STATUS = '/zj_humanoid/robot/work_status_from_start'
    MAX_CACHE_SIZE = 50

    def __init__(self, rosnode_name='StateSubscriber'):
        """
        软件模块话题订阅器初始化
        Args:
            rosnode_name (str): 节点名称, 默认为 'StateSubscriber'
        """
        super().__init__(rosnode_name)
        # 机器人状态机
        self.state: deque = deque(maxlen=self.MAX_CACHE_SIZE)
        self.state_subscriber = None
        # 机器人单次启动工作状态
        self.wstatus: deque = deque(maxlen=self.MAX_CACHE_SIZE)
        self.wstatus_subscriber = None

        logger.info("StateSubscriber初始化完成")

    def robot_state_callback(self, msg):
        """
        机器人状态机消息回调函数
        Args:
            msg: 订阅到的消息
        """
        try:
            # 处理机器人状态机消息
            self.state.append({
                'timestamp': rospy.Time.now(),
                'error_msg': msg
            })
        except Exception as e:
            logger.error(f"处理机器人状态机消息时发生异常: {e}")
            logger.exception("捕获异常")

    def robot_state_start(self):
        """
        开始订阅机器人状态机/回调函数形式
        Return: 订阅器对象, 失败返回 False
        """
        self.state_subscriber = self._common_subscriber(self.ROBOT_STATE, self.robot_state_callback)
        if not self.state_subscriber:
            logger.error("机器人状态机订阅器创建失败")
        return self.state_subscriber

    def robot_state_stop(self):
        """
        停止订阅机器人状态机
        """
        try:
            if self.state_subscriber:
                self.state_subscriber.unregister()
                self.state_subscriber = None
                logger.info("已停止订阅机器人状态机")
            else:
                logger.warning("机器人状态机订阅器不存在, 无需停止")
            return True
        except Exception as e:
            logger.error(f"停止机器人状态机订阅器时发生异常: {e}")
            logger.exception("捕获异常")
            return False

    def get_recent_robot_state(self, count=10):
        """
        获取最近的机器人状态机消息
        Args:
            count (int): 获取最近多少条记录, 默认10条
        Return: 机器人状态机记录列表
        """
        return list(self.state)[-count:] if self.state else []

    def robot_state_msg_once(self, timeout: float = 5.0):
        """
        单次获取机器人状态机消息 (阻塞式) 
        Args:
            timeout (float): 等待消息的超时时间(s), 默认 5.0
        Returns:
            消息对象, 失败返回 False
        """
        return self._common_get_once(self.ROBOT_STATE, timeout)

    def work_status_callback(self, msg):
        """
        工作状态消息回调函数
        Args:
            msg: 订阅到的消息
        """
        try:
            # 处理工作状态消息
            self.wstatus.append({
                'timestamp': rospy.Time.now(),
                'status_msg': msg
            })
        except Exception as e:
            logger.error(f"处理工作状态消息时发生异常: {e}")
            logger.exception("捕获异常")

    def work_status_start(self):
        """
        开始订阅工作状态/回调函数形式
        Return: 订阅器对象, 失败返回 False
        """
        self.wstatus_subscriber = self._common_subscriber(self.WORK_STATUS, self.work_status_callback)
        if not self.wstatus_subscriber:
            logger.error("工作状态消息订阅器创建失败")
        return self.wstatus_subscriber

    def work_status_stop(self):
        """
        停止订阅工作状态
        """
        try:
            if self.wstatus_subscriber:
                self.wstatus_subscriber.unregister()
                self.wstatus_subscriber = None
                logger.info("已停止订阅工作状态")
            else:
                logger.warning("工作状态订阅器不存在, 无需停止")
            return True
        except Exception as e:
            logger.error(f"停止工作状态订阅器时发生异常: {e}")
            logger.exception("捕获异常")
            return False

    def get_recent_work_status(self, count=10):
        """
        获取最近的工作状态消息
        Args:
            count (int): 获取最近多少条记录, 默认10条
        Return: 工作状态消息记录列表
        """
        return list(self.wstatus)[-count:] if self.wstatus else []

    def work_status_msg_once(self, timeout: float = 5.0):
        """
        单次获取工作状态消息 (阻塞式) 
        Args:
            timeout (float): 等待消息的超时时间(s), 默认 5.0
        Returns:
            消息对象, 失败返回 False
        """
        return self._common_get_once(self.WORK_STATUS, timeout)
