# --*--utf8--*--
from __future__ import annotations
import rospy
import rosservice
import time
from collections import deque
import math
from typing import Dict, List, Any, Optional, Tuple
from loguru import logger
from scipy.optimize import minimize
import numpy as np
import tf.transformations as tf_trans
from geometry_msgs.msg import Pose, Point, Quaternion
# upperlimb.msg / upperlimb.srv 的消息类型改为在各使用点按需导入(懒导入):
# 不同版本的 upperlimb 包含的消息定义不一致, 顶层统一导入会在缺失任一消息
# 类型时导致整个模块加载失败; 缺失的类型仅在调用用到它的方法时才报 ImportError.
from std_msgs.msg import Int8
import actionlib
from actionlib_msgs.msg import GoalStatus, GoalID, GoalStatusArray
from pylib.common import ROSServiceCaller
from pylib.common import ROSTopicSubscriber
from pylib.common import ROSTopicPublisher
from pylib.common import ROSActionClient


"""
手臂求解服务调用器
"""
class UpperlimbSolveCaller(ROSServiceCaller):
    FT_LEFT  = "/zj_humanoid/upperlimb/FK/left_arm"
    FT_RIGHT = "/zj_humanoid/upperlimb/FK/right_arm"
    FK_WHOLE = "/zj_humanoid/upperlimb/FK/whole_body"
    IK_LEFT  = "/zj_humanoid/upperlimb/IK/left_arm"
    IK_RIGHT = "/zj_humanoid/upperlimb/IK/right_arm"
    IK_WHOLE = "/zj_humanoid/upperlimb/IK/whole_body"

    def __init__(self, rosnode_name: str='UpperlimbSolveCaller', root_path: str=None, category: str='upperlimb'):
        """
        手臂求解调用器初始化
        Args:
            rosnode_name (str): 节点名称，默认为 'UpperlimbSolveCaller'
            root_path (str): 工程根路径，默认为False
            category (str): 服务所属的模块
        """
        super().__init__(rosnode_name)
        logger.info("UpperlimbSolveCaller初始化完成")

    def left_fk(self, joints: list, arm_type: int = 1):
        """
        左臂正解
        Args:
            joints (list): 需要正解关节角列表，[rad]
            arm_type (int): 手臂类型(1=左臂, 2=右臂),仅当全身控制时有用,用来指定当前要控制的目标部位
        Return: 服务响应信息，失败返回 False
        """
        service_name = self.FT_LEFT
        from upperlimb.srv import FKRequest
        request = FKRequest()
        request.joints = joints
        request.arm_type = arm_type
        return self._common_caller(service_name, request)

    def right_fk(self, joints: list, arm_type: int = 2):
        """
        右臂正解
        Args:
            joints (list): 需要正解关节角列表，[rad]
            arm_type (int): 手臂类型(1=左臂, 2=右臂),仅当全身控制时有用,用来指定当前要控制的目标部位
        Return: 服务响应信息，失败返回 False
        """
        service_name = self.FT_RIGHT
        from upperlimb.srv import FKRequest
        request = FKRequest()
        request.joints = joints
        request.arm_type = arm_type
        return self._common_caller(service_name, request)

    def whole_body_fk(self, joints: list, arm_type: int = 1):
        """
        全身正解
        Args:
            joints (list): 对应关节的关节角列表，[rad]
            arm_type (int): 手臂类型(1=左臂, 2=右臂),仅当全身控制时有用,用来指定当前要控制的目标部位
        Return: 服务响应信息，失败返回 False
        """
        service_name = self.FK_WHOLE
        from upperlimb.srv import FKRequest
        request = FKRequest()
        request.joints = joints
        request.arm_type = arm_type
        return self._common_caller(service_name, request)

    # def _create_pose(self, x, y, z, roll, pitch, yaw):
    #     """
    #     创建末端位姿结构
    #     Args:
    #         x, y, z: 位置坐标
    #         roll, pitch, yaw: 姿态角度(弧度)
    #     Returns:
    #         Pose: geometry_msgs/Pose对象
    #     """
    #     pose = Pose()
    #     # 设置位置
    #     pose.position.x = x
    #     pose.position.y = y
    #     pose.position.z = z
    #     # 将欧拉角转换为四元数
    #     quaternion = tf_trans.quaternion_from_euler(roll, pitch, yaw)
    #     pose.orientation.x = quaternion[0]
    #     pose.orientation.y = quaternion[1]
    #     pose.orientation.z = quaternion[2]
    #     pose.orientation.w = quaternion[3]
    #     return pose

    def left_ik_(self, pose: Pose, q7=0.0, q_init=None, q_ref=None, arm_type=1):
        """
        使用 Pose 对象进行左臂逆解（直接传入四元数）
        Args:
            pose: geometry_msgs/Pose 消息，包含位置和四元数姿态
            q7 (float): 第七关节角 [rad]，默认为0.0
            q_init (list/tuple): IK求解初始关节数组
            q_ref (list/tuple): IK求解参考关节数组
            arm_type (int): 手臂类型(1=左臂, 2=右臂)
        Return: 服务响应信息，失败返回 False
        """
        service_name = self.IK_LEFT
        from upperlimb.srv import IKRequest
        request = IKRequest()
        request.pose = [pose]   # 如果左臂IK也要求数组，则保持列表，否则直接赋值
        request.q7 = q7
        request.q_init = q_init if q_init is not None else []
        request.q_ref = q_ref if q_ref is not None else []
        request.arm_type = arm_type
        return self._common_caller(service_name, request)

    def right_ik_(self, pose: Pose, q7=0.0, q_init=None, q_ref=None, arm_type=2):
        """右臂逆解，直接传入 Pose"""
        service_name = self.IK_RIGHT
        from upperlimb.srv import IKRequest
        request = IKRequest()
        request.pose = pose
        request.q7 = q7
        request.q_init = q_init if q_init is not None else []
        request.q_ref = q_ref if q_ref is not None else []
        request.arm_type = arm_type
        return self._common_caller(service_name, request)
    
    def whole_body_ik(self, left_pose: Pose, right_pose: Pose, q7=0.0, q_init=None, q_ref=None, arm_type=1):
        service_name = self.IK_WHOLE
        from upperlimb.srv import IKRequest
        request = IKRequest()
        request.pose = [left_pose, right_pose]   # ✅ 两个
        request.q7 = q7
        request.q_init = q_init if q_init is not None else []
        request.q_ref = q_ref if q_ref is not None else []
        request.arm_type = arm_type
        return self._common_caller(service_name, request)

"""
上肢预设动作服务调用器
"""
class UpperlimbPresetCaller(ROSServiceCaller):
    DOWN_DUAL       = "/zj_humanoid/upperlimb/go_down/dual_arm"
    DOWN_LEFT       = "/zj_humanoid/upperlimb/go_down/left_arm"
    DOWN_RIGHT      = "/zj_humanoid/upperlimb/go_down/right_arm"
    HOME_DUAL       = "/zj_humanoid/upperlimb/go_home/dual_arm"
    HOME_LEFT       = "/zj_humanoid/upperlimb/go_home/left_arm"
    HOME_RIGHT      = "/zj_humanoid/upperlimb/go_home/right_arm"
    HOME_LIFT       = "/zj_humanoid/upperlimb/go_home/lifting"
    HOME_NECK       = "/zj_humanoid/upperlimb/go_home/neck"
    HOME_WAIST      = "/zj_humanoid/upperlimb/go_home/waist"
    HOME_WHOLE_BODY = "/zj_humanoid/upperlimb/go_home/whole_body"

    def __init__(self, rosnode_name: str = 'UpperlimbPresetCaller', root_path: str = None, category: str='upperlimb'):
        """
        手臂预设动作调用器
        Args:
            rosnode_name (str): 节点名称，默认为 'UpperlimbPresetCaller'
            root_path (str): 工程根路径，默认为False
            category (str): 服务的模块
        """
        super().__init__(rosnode_name)
        logger.info("UpperlimbPresetCaller初始化完成")

    def down_dual(self):
        """双臂放下"""
        return self._common_caller(self.DOWN_DUAL)

    def down_left(self):
        """左臂放下"""
        return self._common_caller(self.DOWN_LEFT)

    def down_right(self):
        """右臂放下"""
        return self._common_caller(self.DOWN_RIGHT)

    def home_dual(self):
        """双臂回到Home点"""
        return self._common_caller(self.HOME_DUAL)

    def home_left(self):
        """左臂回到Home点"""
        return self._common_caller(self.HOME_LEFT)

    def home_right(self):
        """右臂回到Home点"""
        return self._common_caller(self.HOME_RIGHT)

    def home_lifting(self):
        """升降回到Home点(轮臂)"""
        return self._common_caller(self.HOME_LIFT)

    def home_neck(self):
        """颈部回到Home点"""
        return self._common_caller(self.HOME_NECK)

    def home_waist(self):
        """腰部回到Home点"""
        return self._common_caller(self.HOME_WAIST)

    def home_whole_body(self, arm_type):
        """全身回到Home点"""
        from upperlimb.srv import ArmTypeRequest
        request = ArmTypeRequest()
        request.arm_type = arm_type
        return self._common_caller(self.HOME_WHOLE_BODY, request)


"""
上肢关节运动服务调用器
"""
class UpperlimbMovejCaller(ROSServiceCaller):
    MOVEJ_DUAL               = '/zj_humanoid/upperlimb/movej/dual_arm'
    MOVEJ_LEFT               = '/zj_humanoid/upperlimb/movej/left_arm'
    MOVEJ_RIGHT              = '/zj_humanoid/upperlimb/movej/right_arm'
    MOVEJ_WHOLE_BODY         = '/zj_humanoid/upperlimb/movej/whole_body'
    MOVEJ_NECK               = '/zj_humanoid/upperlimb/movej/neck'
    MOVEJ_WAIST              = '/zj_humanoid/upperlimb/movej/waist'
    MOVEJ_LIFT               = '/zj_humanoid/upperlimb/movej/lifting'
    MOVEJ_BY_PATH_DUAL       = '/zj_humanoid/upperlimb/movej_by_path/dual_arm'
    MOVEJ_BY_PATH_LEFT       = '/zj_humanoid/upperlimb/movej_by_path/left_arm'
    MOVEJ_BY_PATH_RIGHT      = '/zj_humanoid/upperlimb/movej_by_path/right_arm'
    MOVEJ_BY_PATH_WHOLE_BODY = '/zj_humanoid/upperlimb/movej_by_path/whole_body'
    MOVEJ_BY_PATH_NECK       = '/zj_humanoid/upperlimb/movej_by_path/neck'
    MOVEJ_BY_PATH_WAIST      = '/zj_humanoid/upperlimb/movej_by_path/waist'
    MOVEJ_BY_PATH_LIFT       = "/zj_humanoid/upperlimb/movej_by_path/lifting"
    MOVEJ_BY_POSE_DUAL       = '/zj_humanoid/upperlimb/movej_by_pose/dual_arm'
    MOVEJ_BY_POSE_LEFT       = '/zj_humanoid/upperlimb/movej_by_pose/left_arm'
    MOVEJ_BY_POSE_RIGHT      = '/zj_humanoid/upperlimb/movej_by_pose/right_arm'
    MOVEJ_BY_POSE_WHOLE_BODY = '/zj_humanoid/upperlimb/movej_by_pose/whole_body'

    def __init__(self, rosnode_name: str = 'UpperlimbMovejCaller', root_path: str = None, category: str='upperlimb'):
        """
        Movej运动服务调用器
        Args:
            rosnode_name (str): 节点名称，默认为 'UpperlimbMovejCaller'
            root_path (str): 工程根路径，默认为False
            category (str): 服务的模块
        """
        super().__init__(rosnode_name)
        logger.info("UpperlimbMovejCaller初始化完成")

    def _movej_request(self, joints: list, v: float, acc: float, t: float, is_async:  bool, arm_type: int):
        """
        构建 movej 请求结构
        Args:
            joints (list): 目标关节角度列表，单位：弧度
            v (float): 速度，范围通常 0.0~1.0（具体取决于系统）
            acc (float): 加速度，范围通常 0.0~1.0
            t (float): 运动时间（秒），如果为0则由系统自动计算,当给定该参数的时候,忽略v和acc参数
            is_async (bool): 是否异步执行, true:立即返回,并且可以被打断;false:阻塞执行,等待执行完成后返回
            arm_type (int): 手臂类型, 3: 双臂, 1: 左臂, 2: 右臂,仅当全身控制时有用,用来指定当前要控制的目标部位
        return: request实例
        """
        from upperlimb.srv import MoveJRequest
        request = MoveJRequest()
        request.joints = joints
        request.v = v
        request.acc = acc
        request.t = t
        request.is_async = is_async
        request.arm_type = arm_type

        return request

    def movej_dual(self, joints: list, v: float, acc: float, t: float,
                   is_async:  bool, arm_type: int):
        """
        双臂Movej
        Args:
            joints (list): 目标关节角度列表，单位：弧度
            v (float): 速度，范围通常 0.0~1.0（具体取决于系统）
            acc (float): 加速度，范围通常 0.0~1.0
            t (float): 运动时间（秒），如果为0则由系统自动计算,当给定该参数的时候,忽略v和acc参数
            is_async (bool): 是否异步执行, true:立即返回,并且可以被打断;false:阻塞执行,等待执行完成后返回
            arm_type (int): 手臂类型, 3: 双臂, 1: 左臂, 2: 右臂,仅当全身控制时有用,用来指定当前要控制的目标部位
        """
        request = self._movej_request(joints, v, acc, t, is_async, arm_type)
        return self._common_caller(self.MOVEJ_DUAL, request)

    def movej_left(self, joints: list, v: float, acc: float, t: float,
                   is_async:  bool, arm_type: int):
        """
        左臂Movej
        Args:
            joints (list): 目标关节角度列表，单位：弧度
            v (float): 速度，范围通常 0.0~1.0（具体取决于系统）
            acc (float): 加速度，范围通常 0.0~1.0
            t (float): 运动时间（秒），如果为0则由系统自动计算,当给定该参数的时候,忽略v和acc参数
            is_async (bool): 是否异步执行, true:立即返回,并且可以被打断;false:阻塞执行,等待执行完成后返回
            arm_type (int): 手臂类型, 3: 双臂, 1: 左臂, 2: 右臂,仅当全身控制时有用,用来指定当前要控制的目标部位
        """
        request = self._movej_request(joints, v, acc, t, is_async, arm_type)
        return self._common_caller(self.MOVEJ_LEFT, request)

    def movej_lifting(self, joints: list, v: float, acc: float, t: float,
                   is_async:  bool, arm_type: int):
        """
        升降Movej(轮臂)
        Args:
            joints (list): 目标关节角度列表，单位：弧度
            v (float): 速度，范围通常 0.0~1.0（具体取决于系统）
            acc (float): 加速度，范围通常 0.0~1.0
            t (float): 运动时间（秒），如果为0则由系统自动计算,当给定该参数的时候,忽略v和acc参数
            is_async (bool): 是否异步执行, true:立即返回,并且可以被打断;false:阻塞执行,等待执行完成后返回
            arm_type (int): 手臂类型, 3: 双臂, 1: 左臂, 2: 右臂,仅当全身控制时有用,用来指定当前要控制的目标部位
        """
        request = self._movej_request(joints, v, acc, t, is_async, arm_type)
        return self._common_caller(self.MOVEJ_LIFT, request)

    def movej_neck(self, joints: list, v: float, acc: float, t: float,
                   is_async: bool, arm_type: int):
        """
        颈部Movej
        Args:
            joints (list): 目标关节角度列表，单位：弧度
            v (float): 速度，范围通常 0.0~1.0（具体取决于系统）
            acc (float): 加速度，范围通常 0.0~1.0
            t (float): 运动时间（秒），如果为0则由系统自动计算,当给定该参数的时候,忽略v和acc参数
            is_async (bool): 是否异步执行, true:立即返回,并且可以被打断;false:阻塞执行,等待执行完成后返回
            arm_type (int): 手臂类型, 3: 双臂, 1: 左臂, 2: 右臂,仅当全身控制时有用,用来指定当前要控制的目标部位
        """
        # 创建请求
        request = self._movej_request(joints, v, acc, t, is_async, arm_type)
        return self._common_caller(self.MOVEJ_NECK, request)

    def movej_right(self, joints: list, v: float, acc: float, t: float,
                    is_async:  bool, arm_type: int):
        """
        右臂Movej
        Args:
            joints (list): 目标关节角度列表，单位：弧度
            v (float): 速度，范围通常 0.0~1.0（具体取决于系统）
            acc (float): 加速度，范围通常 0.0~1.0
            t (float): 运动时间（秒），如果为0则由系统自动计算,当给定该参数的时候,忽略v和acc参数
            is_async (bool): 是否异步执行, true:立即返回,并且可以被打断;false:阻塞执行,等待执行完成后返回
            arm_type (int): 手臂类型, 3: 双臂, 1: 左臂, 2: 右臂,仅当全身控制时有用,用来指定当前要控制的目标部位
        """
        # 创建请求
        request = self._movej_request(joints, v, acc, t, is_async, arm_type)
        return self._common_caller(self.MOVEJ_RIGHT, request)

    def movej_waist(self, joints: list, v: float, acc: float, t: float,
                    is_async:  bool, arm_type: int):
        """
        腰部Movej
        Args:
            joints (list): 目标关节角度列表，单位：弧度
            v (float): 速度，范围通常 0.0~1.0（具体取决于系统）
            acc (float): 加速度，范围通常 0.0~1.0
            t (float): 运动时间（秒），如果为0则由系统自动计算,当给定该参数的时候,忽略v和acc参数
            is_async (bool): 是否异步执行, true:立即返回,并且可以被打断;false:阻塞执行,等待执行完成后返回
            arm_type (int): 手臂类型, 3: 双臂, 1: 左臂, 2: 右臂,仅当全身控制时有用,用来指定当前要控制的目标部位
        """
        # 创建请求
        request = self._movej_request(joints, v, acc, t, is_async, arm_type)
        return self._common_caller(self.MOVEJ_WAIST, request)

    def movej_whole_body(self, joints: list, v: float, acc: float, t: float,
                         is_async:  bool, arm_type: int):
        """
        全身Movej
        Args:
            joints (list): 目标关节角度列表，单位：弧度
            v (float): 速度，范围通常 0.0~1.0（具体取决于系统）
            acc (float): 加速度，范围通常 0.0~1.0
            t (float): 运动时间（秒），如果为0则由系统自动计算,当给定该参数的时候,忽略v和acc参数
            is_async (bool): 是否异步执行, true:发送命令后立即返回，不等待运动完成, false:等待运动完成后返回
            arm_type (int): 手臂类型, 3: 双臂, 1: 左臂, 2: 右臂,仅当全身控制时有用,用来指定当前要控制的目标部位
        """
        # 创建请求
        request = self._movej_request(joints, v, acc, t, is_async, arm_type)
        return self._common_caller(self.MOVEJ_WHOLE_BODY, request)

    def _movej_by_path_request(self, path, time, timestamp, is_async, arm_type):
        """
        构建 movej_by_path 请求结构
        Args:
            path (list): 路径点列表，每个元素是一个关节角度列表, 例如: [[j1,j2,j3,...], [j1,j2,j3,...], ...]
            time (float): 整条路径的总时间(s), 如果指定，则均匀分配到各个路径点, 如果为None且timestamp也为None，则使用0.0,当指定总时间时 忽略时间戳参数
            timestamp (list): 每个路径点的时间戳(s), 必须与path长度相同, 如果为None，则根据time均匀分配
            is_async (bool): 是否异步执行
            arm_type (int): 手臂类型(0=双臂, 1=左臂, 2=右臂),仅当使用全身控制时有用,用来指定当前要控制的目标部位
        Returns:
            dict: 请求字典
        """
        from upperlimb.msg import Joints
        # 强制校验路径不为空
        if path is None or len(path) == 0:
            rospy.logerr("路径不能为空")
            return None
        
        if not isinstance(path, list):
            rospy.logerr(f"路径格式错误，应为 list，实际为 {type(path)}")
            return None
        
        # 构建路径 - 转换为 Joints 对象列表
        path_list = []
        for i, joint_angles in enumerate(path):
            joints_msg = Joints()
            
            try:
                if isinstance(joint_angles, list):
                    # 列表格式
                    joints_msg.joint = [float(j) for j in joint_angles]
                elif isinstance(joint_angles, (tuple, dict)):
                    # tuple 或 dict 转 list
                    if isinstance(joint_angles, dict):
                        # 如果是 dict，按 key 排序后转为列表
                        joints_msg.joint = [float(v) for v in sorted(joint_angles.values())]
                    else:
                        joints_msg.joint = [float(j) for j in joint_angles]
                else:
                    rospy.logerr(f"第 {i} 个路径点格式不支持: {type(joint_angles)}")
                    return None
                
                if len(joints_msg.joint) == 0:
                    rospy.logerr(f"第 {i} 个路径点关节角度列表为空")
                    return None
                
                path_list.append(joints_msg)
                
            except (TypeError, ValueError) as e:
                rospy.logerr(f"第 {i} 个路径点转换失败: {e}, 输入: {joint_angles}")
                return None
        
        # 处理时间和时间戳
        if timestamp is not None:
            # 使用指定的时间戳
            if len(timestamp) != len(path):
                rospy.logerr(f"时间戳数量({len(timestamp)})必须与路径点数量({len(path)})相同")
                return None
            
            try:
                timestamp = [float(t) for t in timestamp]
                time = timestamp[-1] if len(timestamp) > 0 else 0.0
            except (TypeError, ValueError) as e:
                rospy.logerr(f"时间戳转换失败: {e}")
                return None
        else:
            # 根据总时间均匀分配时间戳
            if time is None:
                time = 0.0
            
            time = float(time)
            
            if len(path) > 1:
                timestamp = [time * i / (len(path) - 1) for i in range(len(path))]
            else:
                timestamp = [0.0]
            
            rospy.loginfo(f"自动生成时间戳: {len(timestamp)} 个点，时间跨度 0 ~ {time}s")
        
        # 返回字典格式
        return {
            'path': path_list,
            'time': float(time),
            'timestamp': timestamp,
            'is_async': bool(is_async),
            'arm_type': int(arm_type)
        }

    def movejbypath_dual(self, path, time, timestamp, is_async, arm_type):
        """
        双臂 MovejByPath
        Args:
            path (list): 路径点列表，每个元素是一个关节角度列表, 例如: [[j1,j2,j3,...], [j1,j2,j3,...], ...]
            time (float): 整条路径的总时间(s), 如果指定，则均匀分配到各个路径点, 如果为None且timestamp也为None，则使用0.0,当指定总时间时 忽略时间戳参数
            timestamp (list): 每个路径点的时间戳(s), 必须与path长度相同, 如果为None，则根据time均匀分配
            is_async (bool): 是否异步执行
            arm_type (int): 手臂类型(1=左臂, 2=右臂),仅当使用全身控制时有用,用来指定当前要控制的目标部位
        """
        request = self._movej_by_path_request(path, time, timestamp, is_async, arm_type)
        return self._common_caller(self.MOVEJ_BY_PATH_DUAL, request)

    def movejbypath_left(self, path, time, timestamp, is_async, arm_type):
        """
        左臂 MovejByPath
        Args:
            path (list): 路径点列表，每个元素是一个关节角度列表, 例如: [[j1,j2,j3,...], [j1,j2,j3,...], ...]
            time (float): 整条路径的总时间(s), 如果指定，则均匀分配到各个路径点, 如果为None且timestamp也为None，则使用0.0,当指定总时间时 忽略时间戳参数
            timestamp (list): 每个路径点的时间戳(s), 必须与path长度相同, 如果为None，则根据time均匀分配
            is_async (bool): 是否异步执行
            arm_type (int): 手臂类型(1=左臂, 2=右臂),仅当使用全身控制时有用,用来指定当前要控制的目标部位
        """
        request = self._movej_by_path_request(path, time, timestamp, is_async, arm_type)
        return self._common_caller(self.MOVEJ_BY_PATH_LEFT, request)

    def movejbypath_right(self, path, time, timestamp, is_async, arm_type):
        """
        右臂 MovejByPath
        Args:
            path (list): 路径点列表，每个元素是一个关节角度列表, 例如: [[j1,j2,j3,...], [j1,j2,j3,...], ...]
            time (float): 整条路径的总时间(s), 如果指定，则均匀分配到各个路径点, 如果为None且timestamp也为None，则使用0.0,当指定总时间时 忽略时间戳参数
            timestamp (list): 每个路径点的时间戳(s), 必须与path长度相同, 如果为None，则根据time均匀分配
            is_async (bool): 是否异步执行
            arm_type (int): 手臂类型(1=左臂, 2=右臂),仅当使用全身控制时有用,用来指定当前要控制的目标部位
        """
        request = self._movej_by_path_request(path, time, timestamp, is_async, arm_type)
        return self._common_caller(self.MOVEJ_BY_PATH_RIGHT, request)
    
    def movejbypath_neck(self, path, time, timestamp, is_async, arm_type):
        """
        脖子 MovejByPath
        Args:
            path (list): 路径点列表，每个元素是一个关节角度列表, 例如: [[j1,j2,j3,...], [j1,j2,j3,...], ...]
            time (float): 整条路径的总时间(s), 如果指定，则均匀分配到各个路径点, 如果为None且timestamp也为None，则使用0.0,当指定总时间时 忽略时间戳参数
            timestamp (list): 每个路径点的时间戳(s), 必须与path长度相同, 如果为None，则根据time均匀分配
            is_async (bool): 是否异步执行
            arm_type (int): 手臂类型,(1=左臂, 2=右臂),仅当使用全身控制时有用,用来指定当前要控制的目标部位
        """
        request = self._movej_by_path_request(path, time, timestamp, is_async, arm_type)
        return self._common_caller(self.MOVEJ_BY_PATH_NECK, request)
    
    def movejbypath_waist(self, path, time, timestamp, is_async, arm_type):
        """
        脖子 MovejByPath
        Args:
            path (list): 路径点列表，每个元素是一个关节角度列表, 例如: [[j1,j2,j3,...], [j1,j2,j3,...], ...]
            time (float): 整条路径的总时间(s), 如果指定，则均匀分配到各个路径点, 如果为None且timestamp也为None，则使用0.0,当指定总时间时 忽略时间戳参数
            timestamp (list): 每个路径点的时间戳(s), 必须与path长度相同, 如果为None，则根据time均匀分配
            is_async (bool): 是否异步执行
            arm_type (int): 手臂类型,(1=左臂, 2=右臂),仅当使用全身控制时有用,用来指定当前要控制的目标部位
        """
        request = self._movej_by_path_request(path, time, timestamp, is_async, arm_type)
        return self._common_caller(self.MOVEJ_BY_PATH_WAIST, request)
    
    def movejbypath_lifting(self, path, time, timestamp, is_async, arm_type):
        """
        升降 MovejByPath
        Args:
            path (list): 路径点列表，每个元素是一个关节角度列表, 例如: [[j1,j2,j3,...], [j1,j2,j3,...], ...]
            time (float): 整条路径的总时间(s), 如果指定，则均匀分配到各个路径点, 如果为None且timestamp也为None，则使用0.0,当指定总时间时 忽略时间戳参数
            timestamp (list): 每个路径点的时间戳(s), 必须与path长度相同, 如果为None，则根据time均匀分配
            is_async (bool): 是否异步执行
            arm_type (int): 手臂类型,(1=左臂, 2=右臂),仅当使用全身控制时有用,用来指定当前要控制的目标部位
        """
        request = self._movej_by_path_request(path, time, timestamp, is_async, arm_type)
        return self._common_caller(self.MOVEJ_BY_PATH_LIFT, request)
    
    def movejbypath_wholebody(self, path, time, timestamp, is_async, arm_type):
        """
        全身 MovejByPath
        Args:
            path (list): 路径点列表，每个元素是一个关节角度列表, 例如: [[j1,j2,j3,...], [j1,j2,j3,...], ...]
            time (float): 整条路径的总时间(s), 如果指定，则均匀分配到各个路径点, 如果为None且timestamp也为None，则使用0.0,当指定总时间时 忽略时间戳参数
            timestamp (list): 每个路径点的时间戳(s), 必须与path长度相同, 如果为None，则根据time均匀分配
            is_async (bool): 是否异步执行
            arm_type (int): 手臂类型,(1=左臂, 2=右臂),仅当使用全身控制时有用,用来指定当前要控制的目标部位
        """
        request = self._movej_by_path_request(path, time, timestamp, is_async, arm_type)
        return self._common_caller(self.MOVEJ_BY_PATH_WHOLE_BODY, request)

    def _movej_by_pose_request(self, pose, q7, v, acc, is_async, arm_type):
        """
        通用MovejByPose服务调用方法，支持两种输入格式：
        1. 字典格式：[{"position": {...}, "orientation": {...}}, ...]
        2. 列表格式：[[x, y, z, qx, qy, qz, qw], ...]
        
        Args:
            pose (list): 路径点列表,当调用左臂或右臂服务时,始终使用索引为0的数据;当调用双臂服务时，索引0为左臂,索引1为右臂
            q7 (list): 第七轴角度列表 [left_arm_q7, right_arm_q7],当调用左臂或右臂服务时,始终使用索引为0的数据;当调用双臂服务时，索引0为左臂,索引1为右臂
            v (float): 速度
            acc (float): 加速度
            is_async (bool): 是否异步执行,true:立即返回,并且可以被打断;false:阻塞执行,等待执行完成后返回
            arm_type (int): 手臂类型(1=左臂, 2=右臂), 参与笛卡尔空间规划的机器人身体部位(必须有左臂或右臂或双臂的索引). 仅当全身控制时有用,用来指定当前要控制的目标部位
        Returns:
            request实例
        """    
        from upperlimb.srv import MoveJByPoseRequest
        request = MoveJByPoseRequest()
        
        # 构建路径点列表
        request.pose = []
        
        for pose_point in pose:
            pose_msg = Pose()
            
            # 判断输入格式：如果是列表，则按[x,y,z,qx,qy,qz,qw]解析
            if isinstance(pose_point, list):
                # 列表格式 [x, y, z, qx, qy, qz, qw]
                if len(pose_point) >= 7:
                    pose_msg.position.x = pose_point[0]
                    pose_msg.position.y = pose_point[1]
                    pose_msg.position.z = pose_point[2]
                    pose_msg.orientation.x = pose_point[3]
                    pose_msg.orientation.y = pose_point[4]
                    pose_msg.orientation.z = pose_point[5]
                    pose_msg.orientation.w = pose_point[6]
                else:
                    rospy.logerr(f"pose点列表长度不足7: {pose_point}")
                    return None
            else:
                # 字典格式 {"position": {...}, "orientation": {...}}
                try:
                    pose_msg.position.x = pose_point['position']['x']
                    pose_msg.position.y = pose_point['position']['y']
                    pose_msg.position.z = pose_point['position']['z']
                    pose_msg.orientation.x = pose_point['orientation']['x']
                    pose_msg.orientation.y = pose_point['orientation']['y']
                    pose_msg.orientation.z = pose_point['orientation']['z']
                    pose_msg.orientation.w = pose_point['orientation']['w']
                except (KeyError, TypeError) as e:
                    rospy.logerr(f"pose点格式错误: {e}, 输入: {pose_point}")
                    return None
            
            request.pose.append(pose_msg)
        
        request.q7 = q7
        request.v = v
        request.acc = acc
        request.is_async = is_async
        request.arm_type = arm_type

        return request


    def movejbypose_left(self, pose, q7, v, acc, is_async, arm_type):
        """
        左臂 MovejByPose
        Args:
            pose (list): 路径点列表，支持两种格式：
                        1. 字典格式：[{"position": {...}, "orientation": {...}}, ...]
                        2. 列表格式：[[x, y, z, qx, qy, qz, qw], ...]
                        3. 当调用左臂或右臂服务时,始终使用索引为0的数据;当调用双臂服务时，索引0为左臂,索引1为右臂
            q7 (list): 第七轴角度列表 [left_arm_q7, right_arm_q7], 当调用左臂或右臂服务时,始终使用索引为0的数据;当调用双臂服务时，索引0为左臂,索引1为右臂
            v (float): 速度
            acc (float): 加速度
            is_async (bool): 是否异步执行,true:立即返回,并且可以被打断;false:阻塞执行,等待执行完成后返回
            arm_type (int): 手臂类型(1=左臂, 2=右臂), 参与笛卡尔空间规划的机器人身体部位(必须有左臂或右臂或双臂的索引). 仅当全身控制时有用,用来指定当前要控制的目标部位
        """
        request = self._movej_by_pose_request(pose, q7, v, acc, is_async, arm_type)
        if request is None:
            return False
        return self._common_caller(self.MOVEJ_BY_POSE_LEFT, request)
    
    def movejbypose_right(self, pose, q7, v, acc, is_async, arm_type):
        """
        右臂 MovejByPose
        Args:
            pose (list): 路径点列表，支持两种格式：
                        1. 字典格式：[{"position": {...}, "orientation": {...}}, ...]
                        2. 列表格式：[[x, y, z, qx, qy, qz, qw], ...]
                        3. 当调用左臂或右臂服务时,始终使用索引为0的数据;当调用双臂服务时，索引0为左臂,索引1为右臂
            q7 (list): 第七轴角度列表 [left_arm_q7, right_arm_q7], 当调用左臂或右臂服务时,始终使用索引为0的数据;当调用双臂服务时，索引0为左臂,索引1为右臂
            v (float): 速度
            acc (float): 加速度
            is_async (bool): 是否异步执行,true:立即返回,并且可以被打断;false:阻塞执行,等待执行完成后返回
            arm_type (int): 手臂类型(1=左臂, 2=右臂), 参与笛卡尔空间规划的机器人身体部位(必须有左臂或右臂或双臂的索引). 仅当全身控制时有用,用来指定当前要控制的目标部位
        """
        request = self._movej_by_pose_request(pose, q7, v, acc, is_async, arm_type)
        if request is None:
            return False
        return self._common_caller(self.MOVEJ_BY_POSE_RIGHT, request)


    def movejbypose_dual(self, pose, q7, v, acc, is_async, arm_type):
        """
        双臂 MovejByPose
        Args:
            pose (list): 路径点列表，支持两种格式：
                        1. 字典格式：[{"position": {...}, "orientation": {...}}, ...]
                        2. 列表格式：[[x, y, z, qx, qy, qz, qw], ...]
                        3. 当调用左臂或右臂服务时,始终使用索引为0的数据;当调用双臂服务时，索引0为左臂,索引1为右臂
            q7 (list): 第七轴角度列表 [left_arm_q7, right_arm_q7], 当调用左臂或右臂服务时,始终使用索引为0的数据;当调用双臂服务时，索引0为左臂,索引1为右臂
            v (float): 速度
            acc (float): 加速度
            is_async (bool): 是否异步执行,true:立即返回,并且可以被打断;false:阻塞执行,等待执行完成后返回
            arm_type (int): 手臂类型(1=左臂, 2=右臂), 参与笛卡尔空间规划的机器人身体部位(必须有左臂或右臂或双臂的索引). 仅当全身控制时有用,用来指定当前要控制的目标部位
        """
        request = self._movej_by_pose_request(pose, q7, v, acc, is_async, arm_type)
        if request is None:
            return False
        return self._common_caller(self.MOVEJ_BY_POSE_DUAL, request)
    
    def movejbypose_wholebody(self, pose, q7, v, acc, is_async, arm_type):
        """
        全身 MovejByPose
        Args:
           pose (list): 路径点列表，支持两种格式：
                        1. 字典格式：[{"position": {...}, "orientation": {...}}, ...]
                        2. 列表格式：[[x, y, z, qx, qy, qz, qw], ...]
                        3. 当调用左臂或右臂服务时,始终使用索引为0的数据;当调用双臂服务时，索引0为左臂,索引1为右臂
            q7 (list): 第七轴角度列表 [left_arm_q7, right_arm_q7], 当调用左臂或右臂服务时,始终使用索引为0的数据;当调用双臂服务时，索引0为左臂,索引1为右臂
            v (float): 速度
            acc (float): 加速度
            is_async (bool): 是否异步执行,true:立即返回,并且可以被打断;false:阻塞执行,等待执行完成后返回
            arm_type (int): 手臂类型(1=左臂, 2=右臂), 参与笛卡尔空间规划的机器人身体部位(必须有左臂或右臂或双臂的索引). 仅当全身控制时有用,用来指定当前要控制的目标部位
        """
        request = self._movej_by_pose_request(pose, q7, v, acc, is_async, arm_type)
        if request is None:
            return False
        return self._common_caller(self.MOVEJ_BY_POSE_WHOLE_BODY, request)



"""
手臂末端位姿直线控制服务调用器
"""
class UpperlimbMovelCaller(ROSServiceCaller):
    MOVEL_DUAL          = "/zj_humanoid/upperlimb/movel/dual_arm"
    MOVEL_LEFT          = "/zj_humanoid/upperlimb/movel/left_arm"
    MOVEL_RIGHT         = "/zj_humanoid/upperlimb/movel/right_arm"
    MOVEL_WHOLE_BODY    = "/zj_humanoid/upperlimb/movel/whole_body"
    MOVEL_BY_PATH_DUAL  = "/zj_humanoid/upperlimb/movel_by_path/dual_arm"
    MOVEL_BY_PATH_LEFT  = "/zj_humanoid/upperlimb/movel_by_path/left_arm"
    MOVEL_BY_PATH_RIGHT = "/zj_humanoid/upperlimb/movel_by_path/right_arm"
    MOVEL_BY_PATH_WHOLE_BODY = "/zj_humanoid/upperlimb/movel_by_path/whole_body"

    def __init__(self, rosnode_name: str = 'UpperlimbMovelCaller', root_path: str = None, category: str='upperlimb'):
        """
        Movel 运动服务调用器
        Args:
            rosnode_name (str): 节点名称，默认为 'UpperlimbMovelCaller'
            root_path (str): 工程根路径，默认为False
            category (str): 服务的模块
        """
        super().__init__(rosnode_name)
        logger.info("UpperlimbMovelCaller初始化完成")
        
    def _movel_request(self, pose: list, v: float, acc: float, is_async: bool, arm_type: int):
        """
        构建 movel 请求结构
        Args:
            pose (list): 目标位姿列表[起点, 终点]
        """
        pose_list = []
    
        # 将单个dict转换为list
        if isinstance(pose, dict):
            pose = [pose]
        
        # 遍历所有pose点
        for i, pose_point in enumerate(pose):
            pose_msg = Pose()
            
            try:
                if isinstance(pose_point, list):
                    # 列表格式 [x, y, z, qx, qy, qz, qw]
                    if len(pose_point) < 7:
                        rospy.logerr(f"第{i}个pose点列表长度不足7: {pose_point}")
                        return None
                    
                    pose_msg.position.x = float(pose_point[0])
                    pose_msg.position.y = float(pose_point[1])
                    pose_msg.position.z = float(pose_point[2])
                    pose_msg.orientation.x = float(pose_point[3])
                    pose_msg.orientation.y = float(pose_point[4])
                    pose_msg.orientation.z = float(pose_point[5])
                    pose_msg.orientation.w = float(pose_point[6])
                    
                elif isinstance(pose_point, dict):
                    # 字典格式
                    pose_msg.position.x = float(pose_point['position']['x'])
                    pose_msg.position.y = float(pose_point['position']['y'])
                    pose_msg.position.z = float(pose_point['position']['z'])
                    
                    # ✓ 兼容 'quaternion' 和 'orientation'
                    quat_key = 'quaternion' if 'quaternion' in pose_point else 'orientation'
                    pose_msg.orientation.x = float(pose_point[quat_key]['x'])
                    pose_msg.orientation.y = float(pose_point[quat_key]['y'])
                    pose_msg.orientation.z = float(pose_point[quat_key]['z'])
                    pose_msg.orientation.w = float(pose_point[quat_key]['w'])
                else:
                    rospy.logerr(f"第{i}个pose点格式不支持: {type(pose_point)}")
                    return None
                
                # 四元数归一化
                import math
                qx, qy, qz, qw = (pose_msg.orientation.x, pose_msg.orientation.y, 
                                pose_msg.orientation.z, pose_msg.orientation.w)
                norm = math.sqrt(qx*qx + qy*qy + qz*qz + qw*qw)
                if norm > 1e-6:
                    pose_msg.orientation.x = qx / norm
                    pose_msg.orientation.y = qy / norm
                    pose_msg.orientation.z = qz / norm
                    pose_msg.orientation.w = qw / norm
                
                pose_list.append(pose_msg)
                
            except (KeyError, TypeError, ValueError) as e:
                rospy.logerr(f"第{i}个pose点格式错误: {e}, pose_point: {pose_point}")
                return None
        
        # 检查至少有一个pose
        if len(pose_list) == 0:
            rospy.logerr("pose列表为空")
            return None
        
        # 返回字典而不是 MoveL 对象！
        return {
            'pose': pose_list,
            'v': float(v),
            'acc': float(acc),
            'is_async': bool(is_async),
            'arm_type' : int(arm_type)
        }
    
    def movel_left(self, pose: list, v: float, acc: float, is_async: bool, arm_type: int):
        """
        左臂 MoveL
        Args:
            pose (list): 目标关节角度列表，单位：弧度
            v (float): 速度，范围通常 0.0~1.0（具体取决于系统）
            acc (float): 加速度，范围通常 0.0~1.0
            is_async (bool): 是否异步执行, True: 发送命令后立即返回，不等待运动完成, False: 等待运动完成后返回
            arm_type(int):关节类型,仅当全身控制时有用,用来指定当前要控制的目标部位
        """
        request = self._movel_request(pose, v, acc, is_async, arm_type)
        return self._common_caller(self.MOVEL_LEFT, request)
    
    def movel_right(self, pose: list, v: float, acc: float, is_async: bool, arm_type: int):
        """
        左臂Movel
        Args:
            pose (list): 目标关节角度列表，单位：弧度
            v (float): 速度，范围通常 0.0~1.0（具体取决于系统）
            acc (float): 加速度，范围通常 0.0~1.0
            is_async (bool): 是否异步执行, True: 发送命令后立即返回，不等待运动完成, False: 等待运动完成后返回
            arm_type(int):关节类型,仅当全身控制时有用,用来指定当前要控制的目标部位
        """
        request = self._movel_request(pose, v, acc, is_async, arm_type)
        return self._common_caller(self.MOVEL_RIGHT, request)

    def movel_dual(self, pose: list, v: float, acc: float, is_async: bool, arm_type: int):
        """
        双臂Movel
        Args:
            pose (list): 目标关节角度列表，单位：弧度, 当控制双臂时索引0为左臂,索引1为右臂
            v (float): 速度，范围通常 0.0~1.0（具体取决于系统）
            acc (float): 加速度，范围通常 0.0~1.0
            is_async (bool): 是否异步执行, True: 发送命令后立即返回，不等待运动完成, False: 等待运动完成后返回
            arm_type(int):关节类型,仅当全身控制时有用,用来指定当前要控制的目标部位
        """
        request = self._movel_request(pose, v, acc, is_async, arm_type)
        return self._common_caller(self.MOVEL_DUAL, request)
    
    def movel_whole_body(self, pose: list, v: float, acc: float, is_async: bool, arm_type: int):
        """
        全身Movel
        Args:
            pose (list): 目标关节角度列表，单位：弧度
            v (float): 速度，范围通常 0.0~1.0（具体取决于系统）
            acc (float): 加速度，范围通常 0.0~1.0
            is_async (bool): 是否异步执行, True: 发送命令后立即返回，不等待运动完成, False: 等待运动完成后返回
            arm_type(int):关节类型,参与笛卡尔空间规划的机器人身体部位(必须有左臂或右臂或双臂的索引)
        """
        request = self._movel_request(pose, v, acc, is_async, arm_type)
        return self._common_caller(self.MOVEL_WHOLE_BODY, request)
    
    def _movelbypath_request(self, left_path=None, right_path=None, time: float = 0.0, 
                             timestamp=None, is_async: bool = False, arm_type:int = 1):
        """
        构建 MoveLByPath 请求结构
        Args:
            left_path: 左臂路径 (list of dict/list)，可选但不补齐
            right_path: 右臂路径 (list of dict/list)，可选但不补齐
            time (float): 总运动时间（秒）
            timestamp (list): 时间戳数组，可选。不指定时会自动均匀分配
            is_async (bool): 是否异步执行
            arm_type (int): 手臂类型(1=左臂, 2=右臂),仅当使用全身控制时有用,用来指定当前要控制的目标部位
        
        Returns:
            dict: 请求字典
        """
        left_arm_path = []
        right_arm_path = []
        
        # 处理左臂路径（强制校验，不补齐）
        if left_path is not None:
            if not isinstance(left_path, list):
                left_path = [left_path]
            
            if len(left_path) == 0:
                rospy.logerr("左臂路径不能为空列表")
                return None
            
            for i, pose_point in enumerate(left_path):
                pose_msg = self._convert_pose(pose_point, i, "左臂")
                if pose_msg is None:
                    return None
                left_arm_path.append(pose_msg)
        
        # 处理右臂路径（强制校验，不补齐）
        if right_path is not None:
            if not isinstance(right_path, list):
                right_path = [right_path]
            
            if len(right_path) == 0:
                rospy.logerr("右臂路径不能为空列表")
                return None
            
            for i, pose_point in enumerate(right_path):
                pose_msg = self._convert_pose(pose_point, i, "右臂")
                if pose_msg is None:
                    return None
                right_arm_path.append(pose_msg)
        
        # 强制校验：至少有一个路径不为空
        total_points = len(left_arm_path) + len(right_arm_path)
        if total_points == 0:
            rospy.logerr("左臂路径和右臂路径不能同时为空")
            return None
        
        # 处理时间戳（可以补齐）
        if timestamp is None:
            # 根据总路径点数均匀分配时间
            timestamp = [time * i / (total_points - 1) for i in range(total_points)]
            rospy.loginfo(f"自动生成时间戳: {len(timestamp)} 个点，时间跨度 0 ~ {time}s")
        else:
            # 校验时间戳数量
            if len(timestamp) != total_points:
                rospy.logerr(f"时间戳数量 {len(timestamp)} 与路径点数 {total_points} 不匹配")
                return None
        
        return {
            'left_arm_path': left_arm_path,
            'right_arm_path': right_arm_path,
            'time': float(time),
            'timestamp': [float(t) for t in timestamp],
            'is_async': bool(is_async),
            'arm_type': int(arm_type)
        }

    def _convert_pose(self, pose_point, index: int, arm_name: str):
        """
        将 pose 点转换为 Pose 消息对象
        """
        pose_msg = Pose()
        
        try:
            if isinstance(pose_point, list):
                # 列表格式 [x, y, z, qx, qy, qz, qw]
                if len(pose_point) < 7:
                    rospy.logerr(f"{arm_name}第{index}个pose点列表长度不足7: {pose_point}")
                    return None
                
                pose_msg.position.x = float(pose_point[0])
                pose_msg.position.y = float(pose_point[1])
                pose_msg.position.z = float(pose_point[2])
                pose_msg.orientation.x = float(pose_point[3])
                pose_msg.orientation.y = float(pose_point[4])
                pose_msg.orientation.z = float(pose_point[5])
                pose_msg.orientation.w = float(pose_point[6])
                
            elif isinstance(pose_point, dict):
                # 字典格式
                pose_msg.position.x = float(pose_point['position']['x'])
                pose_msg.position.y = float(pose_point['position']['y'])
                pose_msg.position.z = float(pose_point['position']['z'])
                
                quat_key = 'quaternion' if 'quaternion' in pose_point else 'orientation'
                pose_msg.orientation.x = float(pose_point[quat_key]['x'])
                pose_msg.orientation.y = float(pose_point[quat_key]['y'])
                pose_msg.orientation.z = float(pose_point[quat_key]['z'])
                pose_msg.orientation.w = float(pose_point[quat_key]['w'])
            else:
                logger.warning(f"{arm_name}第{index}个pose点格式不支持: {type(pose_point)}")
                return None
            
            # 四元数归一化
            qx, qy, qz, qw = (pose_msg.orientation.x, pose_msg.orientation.y, 
                            pose_msg.orientation.z, pose_msg.orientation.w)
            norm = math.sqrt(qx*qx + qy*qy + qz*qz + qw*qw)
            if norm > 1e-6:
                pose_msg.orientation.x = qx / norm
                pose_msg.orientation.y = qy / norm
                pose_msg.orientation.z = qz / norm
                pose_msg.orientation.w = qw / norm
            
            return pose_msg
            
        except (KeyError, TypeError, ValueError) as e:
            logger.error(f"{arm_name}第{index}个pose点格式错误: {e}, pose_point: {pose_point}")
            return None

    def movel_by_path_left(self, left_path, right_path, time_duration, timestamps, is_async, arm_type):
        """
        调用左臂路径运动服务（需同时提供右臂路径）
        左臂Movel_by_Path
        Args:
            left_path: 左臂路径 (list of dict/list)，当控制单臂时始终使用索引为0的数据,当控制双臂时索引0为左臂,索引1为右臂
            right_path: 右臂路径 (list of dict/list)，当控制单臂时始终使用索引为0的数据,当控制双臂时索引0为左臂,索引1为右臂
            time (float): 总运动时间（秒）
            timestamp (list): 时间戳数组，可选。不指定时会自动均匀分配
            is_async (bool): 是否异步执行
            arm_type (int): 手臂类型(1=左臂, 2=右臂),仅当使用全身控制时有用,用来指定当前要控制的目标部位
        """
        request = self._movelbypath_request(left_path, right_path, time_duration, timestamps, is_async, arm_type)
        return self._common_caller(self.MOVEL_BY_PATH_LEFT, request)

    def movel_by_path_right(self, left_path, right_path, time_duration, timestamps, is_async, arm_type):
        """
        调用右臂路径运动服务（需同时提供左臂路径）
        右臂Movel_by_Path
        Args:
            left_path: 左臂路径 (list of dict/list)，当控制单臂时始终使用索引为0的数据,当控制双臂时索引0为左臂,索引1为右臂
            right_path: 右臂路径 (list of dict/list)，当控制单臂时始终使用索引为0的数据,当控制双臂时索引0为左臂,索引1为右臂
            time (float): 总运动时间（秒）
            timestamp (list): 时间戳数组，可选。不指定时会自动均匀分配
            is_async (bool): 是否异步执行
            arm_type (int): 手臂类型(1=左臂, 2=右臂),仅当使用全身控制时有用,用来指定当前要控制的目标部位
        """
        request = self._movelbypath_request(left_path, right_path, time_duration, timestamps, is_async, arm_type)
        return self._common_caller(self.MOVEL_BY_PATH_RIGHT, request)

    def movel_by_path_dual(self, left_path, right_path, time_duration, timestamps, is_async,arm_type):
        """
        调用双臂路径运动服务
        双臂Movel_by_Path
        Args:
            left_path: 左臂路径 (list of dict/list)，当控制单臂时始终使用索引为0的数据,当控制双臂时索引0为左臂,索引1为右臂
            right_path: 右臂路径 (list of dict/list)，当控制单臂时始终使用索引为0的数据,当控制双臂时索引0为左臂,索引1为右臂
            time (float): 总运动时间（秒）
            timestamp (list): 时间戳数组，可选。不指定时会自动均匀分配
            is_async (bool): 是否异步执行
            arm_type (int): 手臂类型(1=左臂, 2=右臂),仅当使用全身控制时有用,用来指定当前要控制的目标部位
        """
        request = self._movelbypath_request(left_path, right_path, time_duration, timestamps, is_async, arm_type)
        return self._common_caller(self.MOVEL_BY_PATH_DUAL, request)
    
    def movel_by_path_whole_body (self, left_path, right_path, time_duration, timestamps, is_async, arm_type):
        """
        调用全身路径运动服务
        全身Movel_by_Path
        Args:
            left_path: 左臂路径 (list of dict/list)，当控制单臂时始终使用索引为0的数据,当控制双臂时索引0为左臂,索引1为右臂
            right_path: 右臂路径 (list of dict/list)，当控制单臂时始终使用索引为0的数据,当控制双臂时索引0为左臂,索引1为右臂
            time (float): 总运动时间（秒）
            timestamp (list): 时间戳数组，可选。不指定时会自动均匀分配
            is_async (bool): 是否异步执行
            arm_type (int): 手臂类型(1=左臂, 2=右臂),参与笛卡尔空间规划的机器人身体部位(必须有左臂或右臂或双臂的索引),仅当使用全身控制时有用,用来指定当前要控制的目标部位
        """
        request = self._movelbypath_request(left_path, right_path, time_duration, timestamps, is_async, arm_type)
        return self._common_caller(self.MOVEL_BY_PATH_WHOLE_BODY, request)
        

"""
上肢基础服务调用器
"""
class UpperlimbBaseCaller(ROSServiceCaller):
    CLEAR_SERVO_PARAMS = "/zj_humanoid/upperlimb/clear_servo_params"
    SET_SERVO_PARAMS   = "/zj_humanoid/upperlimb/set_servo_params"
    COLLISION_SET_PARAMS   = "/zj_humanoid/upperlimb/collision_detection/set_params"
    COLLISION_ENABLE   = "/zj_humanoid/upperlimb/collision_detection/enable"
    COLLISION_IS_ENABLE = "/zj_humanoid/upperlimb/collision_detection/is_enable"
    COLLISION_GET_PARAMS   = "/zj_humanoid/upperlimb/collision_detection/get_params"
    IS_SINGULAR_LEFT   = "/zj_humanoid/upperlimb/is_singular/left_arm"
    IS_SINGULAR_RIGHT  = "/zj_humanoid/upperlimb/is_singular/right_arm"
    IS_SINGULAR_WHOLE_BODY = "/zj_humanoid/upperlimb/is_singular/whole_body"
    STOP_MOVING        = "/zj_humanoid/upperlimb/stop"
    TEACH_ENTER        = "/zj_humanoid/upperlimb/teach_mode/enter"
    TEACH_EXIT         = "/zj_humanoid/upperlimb/teach_mode/exit"
    STOP_RECORD        = "/zj_humanoid/upperlimb/teach_mode/stop_record"
    LISTS              = "/zj_humanoid/upperlimb/teach_mode/lists"
    VERSION            = "/zj_humanoid/upperlimb/version"
    SAFETY_LOCK        = "/zj_humanoid/upperlimb/safety_lock"
    SAFETY_UNLOCK      = "/zj_humanoid/upperlimb/unlock"
    PAYLOAD_SET        = "/zj_humanoid/upperlimb/payload/set"
    PAYLOAD_GET        = "/zj_humanoid/upperlimb/payload/get"
    SPEEDJ_ENABLE      = "/zj_humanoid/upperlimb/enable_speedj"
    SPEEDL_ENABLE      = "/zj_humanoid/upperlimb/enable_speedl"
    JACOBIAN          = "/zj_humanoid/upperlimb/jacobian"
    CARTESIAN_PALNNING_SET_PARAMS = "/zj_humanoid/upperlimb/cartesian_planning_params/set"
    CARTESIAN_PALNNING_GET_PARAMS = "/zj_humanoid/upperlimb/cartesian_planning_params/get"
    

    def __init__(self, rosnode_name: str = 'UpperlimbBaseCaller', root_path: str = None,
                 category: str = 'upperlimb'):
        """
        上肢运动服务调用器
        Args:
            rosnode_name (str): 节点名称，默认为 'UpperlimbBaseCaller'
            root_path (str): 工程根路径，默认为False
            category (str): 服务的模块
        """
        super().__init__(rosnode_name)
        logger.info("UpperlimbBaseCaller初始化完成")

    def clear_servo_params(self, v: float, acc: float, time: float, lookahead_time: float,gain:int, arm_type: int):
        """
        清除伺服参数
        Args:
            servo 参数指的是 servoj和servol的参数而非关节伺服参数
            v (float): 速度
            acc (float): 加速度
            time (float): 时间,间隔点之间的运行时间
            lookahead_time (float): 前瞻时间
            gain (float): 增益,该参数越大，跟踪越慢，超调量越小，范围[100, 1000]
            arm_type (int): 机器人身体部位, 仅当全身控制时有用,用来指定当前要控制的目标部位,可以通过8421码进行叠加
        Returns:
            服务响应信息，失败返回 False
        """
        # 创建 Servo 服务请求
        from upperlimb.srv import ServoRequest
        request = ServoRequest()
        
        # 设置请求字段
        request.v = v
        request.acc = acc
        request.time = time
        request.lookahead_time = lookahead_time
        request.gain = gain
        request.arm_type = arm_type
        
        logger.debug(f"调用 clear_servo_params 服务: v={v}, acc={acc}, time={time}, "
                    f"lookahead_time={lookahead_time}, gain={gain}, arm_type={arm_type}")
        
        return self._common_caller(self.CLEAR_SERVO_PARAMS, request)
    
    def set_servo_params(self, v: float, acc: float, time: float, lookahead_time: float, gain: int, arm_type: int):
        """
        设置伺服参数
        Args:
            servo 参数指的是 servoj和servol的参数而非关节伺服参数
            v (float): 速度
            acc (float): 加速度
            time (float): 时间
            lookahead_time (float): 前瞻时间
            gain (int): 增益 (必须是整数),位置跟踪参数，该参数越大，跟踪越慢，超调量越小，范围[100, 1000]
            arm_type (int): 手臂类型 (1:左臂, 2:右臂), 仅当全身控制时有用,用来指定当前要控制的目标部位
        Returns:
            服务响应信息，失败返回 False
        """
        # 创建 Servo 服务请求
        from upperlimb.srv import ServoRequest
        request = ServoRequest()
        
        # 设置请求字段，强制类型转换确保正确
        request.v = float(v)
        request.acc = float(acc)
        request.time = float(time)
        request.lookahead_time = float(lookahead_time)
        request.gain = int(gain)  # 强制转换为整数
        request.arm_type = int(arm_type)
        
        logger.debug(f"调用 set_servo_params 服务: v={v}, acc={acc}, time={time}, "
                    f"lookahead_time={lookahead_time}, gain={gain}, arm_type={arm_type}")
        
        return self._common_caller(self.SET_SERVO_PARAMS, request)

    def collision_set_params(self, params: List[float], arm_type: int):
        """
        设置碰撞保护参数
        Args:
            params (list[float]): 参数数组（float64[]），具体含义由服务端约定
            arm_type (int):       手臂类型 (1:左臂, 2:右臂)
        Returns:
            服务响应（含 success: bool, message: str），失败返回 None
        """
        request = {
            'params':   [float(p) for p in params],
            'arm_type': int(arm_type),
        }
        logger.debug(
            f"调用 collision_set_params 服务: "
            f"params={request['params']}, arm_type={arm_type}"
        )
        return self._common_caller(self.COLLISION_SET_PARAMS, request)
    
    def collision_enable(self, data: bool):
        """
        启用或禁用碰撞保护
        Args:
            data (bool):  True: 启用, False: 禁用
        Returns:
            服务响应（含 success: bool, message: str），失败返回 None
        """
        request = {
            'enable':   bool(data),
        }
        logger.debug(
            f"调用 collision_enable 服务: "
            f"enable={data}"
        )
        return self._common_caller(self.COLLISION_ENABLE, request)
    
    def collision_is_enable(self):
        """
        查询碰撞保护是否启用
        Returns:
            服务响应（含 enable: bool, message: str），失败返回 None
        """
        logger.debug("调用 collision_is_enable 服务")
        return self._common_caller(self.COLLISION_IS_ENABLE)
    def collision_get_params(self, arm_type: int):
        """
        获取碰撞保护参数
        Args:
            arm_type (int): 手臂类型 (1:左臂, 2:右臂)
        Returns:
            服务响应（含 params: list[float], message: str），失败返回 None
        """
        request = {
            'arm_type': int(arm_type),
        }
        logger.debug(
            f"调用 collision_get_params 服务: "
            f"arm_type={arm_type}"
        )
        return self._common_caller(self.COLLISION_GET_PARAMS, request)

    def left_is_singular(self, joints: list, arm_type: int):
        """
        检查左臂是否处于奇异点
        Args:
            joints (list): 7个关节角的列表 [弧度]
            arm_type (int): 手臂类型 (1:左臂, 2:右臂),仅当全身控制时有用,用来指定当前要控制的目标部位
        Returns:
            服务响应信息，是否奇异通过bool值表示，返回包含 singular 字段的响应对象
        """
        from upperlimb.srv import IsSingularRequest
        request = IsSingularRequest()
        request.joints = joints
        request.arm_type = arm_type
        logger.debug(f"调用 left_is_singular 服务: joints={joints}, arm_type={arm_type}")
        return self._common_caller(self.IS_SINGULAR_LEFT, request)
    
    def right_is_singular(self, joints: list, arm_type: int):
        """
        检查右臂是否处于奇异点
        Args:
            joints (list): 7个关节角的列表 [弧度]
            arm_type (int): 手臂类型 (1:左臂, 2:右臂),仅当全身控制时有用,用来指定当前要控制的目标部位
        Returns:
            服务响应信息，是否奇异通过bool值表示，返回包含 singular 字段的响应对象
        """
        from upperlimb.srv import IsSingularRequest
        request = IsSingularRequest()
        request.joints = joints
        request.arm_type = arm_type    
        logger.debug(f"调用 right_is_singular 服务: joints={joints}, arm_type={arm_type}")  
        return self._common_caller(self.IS_SINGULAR_RIGHT, request)
    
    def whole_body_is_singular(self, joints: list, arm_type: int):
        """
        检查全身是否处于奇异点
        Args:
            joints (list): 关节角的列表 [弧度]
            arm_type (int): 手臂类型 (1:左臂, 2:右臂),仅当全身控制时有用,用来指定当前要控制的目标部位
            参与笛卡尔空间规划的机器人身体部位,(必须有左臂或右臂或双臂的索引)
        Returns:
            服务响应信息，是否奇异通过bool值表示，返回包含 singular 字段的响应对象
        """
        from upperlimb.srv import IsSingularRequest
        request = IsSingularRequest()
        request.joints = joints
        request.arm_type = arm_type    
        logger.debug(f"调用 whole_body_is_singular 服务: joints={joints}, arm_type={arm_type}")
        return self._common_caller(self.IS_SINGULAR_WHOLE_BODY, request)    
    
        
    def stop_moving(self):
        """
        停止上肢运动
        """
        logger.debug("调用 stop_moving 服务")
        return self._common_caller(self.STOP_MOVING)
    
    def teach_mode_enter(self, arm_type):
        """
        进入示教模式
        Args:
            arm_type (int): 手臂类型，可以通过位或操作组合多个部位
               1: 左臂 (LEFT_ARM)
               2: 右臂 (RIGHT_ARM)
               4: 颈部 (NECK)
               8: 腰部 (WAIST)
               16: 升降 (LIFT)
               例如: 3 (1|2) 表示左臂+右臂（双臂）
                    7 (1|2|4) 表示左臂+右臂+颈部
        """
        # 创建请求
        from upperlimb.srv import ArmTypeRequest
        request = ArmTypeRequest()
        request.arm_type = arm_type
        return self._common_caller(self.TEACH_ENTER, request)

    def teach_mode_exit(self, arm_type):
        """
        退出示教模式
        Args:
            arm_type (int): 手臂类型，可以通过位或操作组合多个部位
               1: 左臂 (LEFT_ARM)
               2: 右臂 (RIGHT_ARM)
               4: 颈部 (NECK)
               8: 腰部 (WAIST)
               16: 升降 (LIFT)
               例如: 3 (1|2) 表示左臂+右臂（双臂）
                    7 (1|2|4) 表示左臂+右臂+颈部
        """
        # 创建请求
        from upperlimb.srv import ArmTypeRequest
        request = ArmTypeRequest()
        request.arm_type = arm_type
        return self._common_caller(self.TEACH_EXIT, request)
    
    def teach_mode_stop_record(self):
        """
        停止录制拖拽轨迹文件
        """
        return self._common_caller(self.STOP_RECORD)
    
    def teach_mode_lists(self):
        """
       获取录制拖拽轨迹文件
        """
        return self._common_caller(self.LISTS)

    def payload_set(self, mass: float = 0.0, cog_x: float = 0.0,
                    cog_y: float = 0.0, cog_z: float = 0.0,
                    arm_type: int = 1):
        """
        设置负载参数
        mass: 负载质量，单位：kg
        cog_x, cog_y, cog_z: 负载质心位置，单位：m，表示相对于末端执行器的坐标系
        arm_type: 手�臂类型 (1:左臂, 2:右臂)
        """
        from upperlimb.srv import PayLoadSetRequest
        request = PayLoadSetRequest()
        request.payload.mass = mass
        request.payload.cog.x = cog_x
        request.payload.cog.y = cog_y
        request.payload.cog.z = cog_z
        request.arm_type = arm_type  
        return self._common_caller(self.PAYLOAD_SET, request)

    def payload_get(self, arm_type: int = 1):
        """
        获取负载参数
        arm_type: 手臂类型 (1:左臂, 2:右臂)
        """
        from upperlimb.srv import PayLoadGetRequest
        request = PayLoadGetRequest()
        request.arm_type = arm_type
        return self._common_caller(self.PAYLOAD_GET, request)

    def version(self):
        """
        获取上肢控制版本
        """
        return self._common_caller(self.VERSION)
    
    def unlock(self):
        """
       解除锁定
        """
        return self._common_caller(self.SAFETY_UNLOCK)
    
    def safety_lock(self):
        """
       查看是否进入安全锁定状态 
        """
        return self._common_caller(self.SAFETY_LOCK)

    def enable_speedj(self, data: bool):
        """
        关节速度控制开关
        
        Args:
            data: bool - True表示开启关节速度控制，False表示关闭
        
        Returns:
            服务响应结果，包含success和message字段
        """
        return self._common_caller(self.SPEEDJ_ENABLE, {'data': data})
    
    def enable_speedl(self, data: bool):
        """
        关节速度控制开关
        
        Args:
            data: bool - True表示开启关节速度控制，False表示关闭
        
        Returns:
            服务响应结果，包含success和message字段
        """
        return self._common_caller(self.SPEEDL_ENABLE, {'data': data})
    
    def jacobian(self, arm_type: int):
        """
        获取雅可比矩阵
        
        Args:
            arm_type: int - 手臂类型 (1:左臂, 2:右臂)
        
        Returns:
            服务响应结果，包含雅可比矩阵信息
        """
        from upperlimb.srv import JacobianMatrixGetRequest
        request = JacobianMatrixGetRequest()
        request.arm_type = arm_type
        return self._common_caller(self.JACOBIAN, request)
    
    def cartesian_planning_set_params(self, joint_mask: List[bool], arm_type: int):
        """
        设置笛卡尔空间规划参数
        
        Args:
            joint_mask: List[bool] - 指定部位参与笛卡尔空间规划的机器人身体部位关节开关数组. true为参与, false为不参与
            arm_type: int - 手臂类型 (1:左臂, 2:右臂)
        
        Returns:
            服务响应结果，包含success和message字段
        """
        from upperlimb.srv import CartesianPlanningParamsSetRequest
        request = CartesianPlanningParamsSetRequest()
        request.joint_mask = joint_mask
        request.arm_type = arm_type
        return self._common_caller(self.CARTESIAN_PALNNING_SET_PARAMS, request)
    def cartesian_planning_get_params(self, arm_type: int):
        """
        获取笛卡尔空间规划参数
        
        Args:
            arm_type: int - 手臂类型 (1:左臂, 2:右臂)
        
        Returns:
            服务响应结果，包含joint_mask和message字段
        """
        from upperlimb.srv import CartesianPlanningParamsGetRequest
        request = CartesianPlanningParamsGetRequest()
        request.arm_type = arm_type
        return self._common_caller(self.CARTESIAN_PALNNING_GET_PARAMS, request)


"""
上肢动作调用器
"""
class UpperlimbMotionCaller(ROSServiceCaller):
    LISTS = "/zj_humanoid/upperlimb/motion/lists"
    LOAD  = "/zj_humanoid/upperlimb/motion/load"
    LOAD_LISTS = "/zj_humanoid/upperlimb/motion/loaded_lists"
    UNLOAD = "/zj_humanoid/upperlimb/motion/unload"

    def __init__(self, rosnode_name: str = 'UpperlimbMotionCaller', root_path: str = None, category: str='upperlimb'):
        """
        Motion服务调用器
        Args:
            rosnode_name (str): 节点名称，默认为 'UpperlimbMotionCaller'
            root_path (str): 工程根路径，默认为False
            category (str): 服务的模块
        """
        super().__init__(rosnode_name)
        logger.info("UpperlimbMotionCaller 初始化完成")
        
    def get_lists(self):
        """
        获取可用的动作文件列表
        :return: FilesListsResponse 对象（成功时）或 False（失败时）
        """
        return self._common_caller(self.LISTS)

    def load_motion(self, filename: str, alias: str = ""):
        """
        加载一个动作文件
            :param filename: 动作文件名（如 "wave.dcp"）
            :param alias: 可选别名，用于后续操作
        :return: MotionsManageResponse 对象（成功时）或 False（失败时）
        """
        from upperlimb.srv import MotionsManageRequest
        req = MotionsManageRequest(filename=filename, alias=alias)
        return self._common_caller(self.LOAD, req)

    def get_loaded_lists(self):
        """
        获取已加载的动作文件列表
        :return: MotionsLoadedListResponse 对象（成功时）或 False（失败时）
        """
        from upperlimb.srv import MotionsLoadedListRequest
        req = MotionsLoadedListRequest()
        return self._common_caller(self.LOAD_LISTS, req)

    def unload_motion(self, filename: str = "", alias: str = ""):
        """
        卸载一个动作文件
        :param filename: 动作文件名（与加载时一致）
        :param alias: 别名（与加载时一致）
        :return: MotionsManageResponse 对象（成功时）或 False（失败时）
        """
        from upperlimb.srv import MotionsManageRequest
        req = MotionsManageRequest(filename=filename, alias=alias)
        return self._common_caller(self.UNLOAD, req)



"""
上肢运控话题订阅器
"""
class UpperlimbSubscriber(ROSTopicSubscriber):
    JOINT_STATE     = '/zj_humanoid/upperlimb/joint_states'
    JACOBIAN_LEFT   = '/zj_humanoid/upperlimb/jacobian/left_arm'
    JACOBIAN_RIGHT  = '/zj_humanoid/upperlimb/jacobian/right_arm'
    OCCUPANCY_STATE = '/zj_humanoid/upperlimb/occupancy_state'
    POSE_TCP_LEFT   = '/zj_humanoid/upperlimb/tcp_pose/left_arm'
    POSE_TCP_RIGHT  = '/zj_humanoid/upperlimb/tcp_pose/right_arm'
    SPEED_TCP       = '/zj_humanoid/upperlimb/tcp_speed/dual_arm'
    UPPERLIMB_STATE = '/zj_humanoid/upperlimb/uplimb_state'
    UPLIMB_OCCUPANCY = '/zj_humanoid/upperlimb/uplimb_occupation'

    MAX_CACHE_SIZE = 30

    def __init__(self, rosnode_name='UpperlimbSubscriber', root_path: str=None, category: str='upperlimb'):
        """
        机器人信息话题订阅器初始化
        Args:
            rosnode_name (str): 节点名称，默认为 'UpperlimbSubscriber'
            root_path (str): 工程根路径，默认为None
            category (str): 话题所属的模块
        """
        super().__init__(rosnode_name)

        # 上肢关节信息
        self.joints: deque = deque(maxlen=self.MAX_CACHE_SIZE)
        self.joints_subscriber = None
        # 左臂雅可比矩阵
        self.jacobian_left:deque = deque(maxlen=self.MAX_CACHE_SIZE)
        self.jacobian_left_subscriber = None
        # 右臂雅可比矩阵
        self.jacobian_right:deque = deque(maxlen=self.MAX_CACHE_SIZE)
        self.jacobian_right_subscriber = None
        # 上肢占用状态
        self.occupancy_state: deque = deque(maxlen=self.MAX_CACHE_SIZE)
        self.occupancy_state_subscriber = None
        # 左臂Tcp位姿
        self.pose_tcp_left: deque = deque(maxlen=self.MAX_CACHE_SIZE)
        self.pose_tcp_left_subscriber = None
        # 右臂Tcp位姿
        self.pose_tcp_right: deque = deque(maxlen=self.MAX_CACHE_SIZE)
        self.pose_tcp_right_subscriber = None
        # TCP速度
        self.speed_tcp: deque = deque(maxlen=self.MAX_CACHE_SIZE)
        self.speed_tcp_subscriber = None
        #上肢状态
        self.upperlimb_state: deque = deque(maxlen=self.MAX_CACHE_SIZE)
        self.upperlimb_state_subscriber = None
        #上肢占用状态
        self.uperlimb_state: deque = deque(maxlen=self.MAX_CACHE_SIZE)
        self.uperlimb_state_subscriber = None
        

        logger.info("UpperlimbSubscriber初始化完成")

    def joints_state_callback(self, msg):
        """
        上肢关节状态消息回调函数
        Args:
            msg: 订阅到的消息对象
        """
        try:
            # 处理关节状态消息
            self.joints.append({
                'timestamp': rospy.Time.now(),
                'joints_msg': msg
            })
        except Exception as e:
            logger.error(f"处理上肢关节状态消息时发生异常: {e}")
            logger.exception("捕获异常")

    def joints_state_start(self) -> bool:
        """
        开始订阅上肢关节状态（回调函数形式）
        Returns:
            订阅器对象，失败返回 False
        """
        self.joints_subscriber = self._common_subscriber(self.JOINT_STATE, self.joints_state_callback)
        if not self.joints_subscriber:
            logger.error("上肢关节状态订阅器创建失败")
        return self.joints_subscriber

    def joints_state_stop(self) -> bool:
        """
        停止订阅上肢关节状态
        Returns:
            bool: 是否成功停止
        """
        try:
            if self.joints_subscriber:
                self.joints_subscriber.unregister()
                self.joints_subscriber = None
                logger.info("已停止订阅上肢关节状态数据")
            else:
                logger.warning("上肢关节状态订阅器不存在，无需停止")
            return True
        except Exception as e:
            logger.error(f"停止上肢关节状态订阅器时发生异常: {e}")
            logger.exception("捕获异常")
            return False

    def joints_state_once(self, timeout: float = 5.0):
        """
        单次获取机器人上肢关节状态消息（阻塞式）
        Args:
            timeout (float): 等待消息的超时时间(s)，默认 5.0
        Returns:
            消息对象，失败返回 False
        """
        return self._common_get_once(self.JOINT_STATE, timeout)

    def get_recent_joints_state(self, count: int = 10) -> list:
        """
        获取最近的上肢关节状态消息记录
        Args:
            count (int): 获取最近多少条记录，默认 10 条
        Returns:
            最近获取的消息记录列表
        """
        return list(self.joints)[-count:] if self.joints else []

    def jacobian_callback_left(self, msg):
        try:
            # 处理雅可比矩阵消息
            self.jacobian_left.append({
                'timestamp': rospy.Time.now(),
                'jacobian_msg': msg})
        except Exception as e:
            logger.error(f"处理雅可比矩阵消息异常: {e}")
            logger.exception("捕获异常")
            
    def jacobian_callback_right(self, msg):
        try:
            # 处理雅可比矩阵消息
            self.jacobian_right.append({
                'timestamp': rospy.Time.now(),
                'jacobian_msg': msg})
        except Exception as e:
            logger.error(f"处理雅可比矩阵消息异常: {e}")
            logger.exception("捕获异常")

    def jacobian_left_start(self) -> bool:
        self.jacobian_left_subscriber = self._common_subscriber(self.JACOBIAN_LEFT, self.jacobian_callback_left)
        if not self.jacobian_left_subscriber:
            logger.error("左臂雅可比矩阵订阅器创建失败")
        return self.jacobian_left_subscriber

    def jacobian_left_stop(self) -> bool:
        """
        停止订阅左臂雅可比矩阵
        Returns:
            bool: 是否成功停止
        """
        try:
            if self.jacobian_left_subscriber:
                self.jacobian_left_subscriber.unregister()
                self.jacobian_left_subscriber = None
                logger.info("已停止订阅左臂雅可比矩阵")
            else:
                logger.warning("左臂雅可比矩阵订阅器不存在，无需停止")
            return True
        except Exception as e:
            logger.error(f"停止订阅左臂雅可比矩阵时发生异常: {e}")
            logger.exception("捕获异常")
            return False

    def jacobian_left_once(self, timeout: float = 5.0):
        """
        单次获取机器人左臂雅可比矩阵消息（阻塞式）
        Args:
            timeout (float): 等待消息的超时时间(s)，默认 5.0
        Returns:
            消息对象，失败返回 False
        """
        return self._common_get_once(self.JACOBIAN_LEFT, timeout)

    def get_recent_jacobian_left(self, count: int = 10) -> list:
        """
        获取最近的左臂雅可比矩阵消息记录
        Args:
            count (int): 获取最近多少条记录，默认 10 条
        Returns:
            最近获取的消息记录列表
        """
        return list(self.jacobian_left)[-count:] if self.jacobian_left else []

    def jacobian_right_start(self) -> bool:
        self.jacobian_right_subscriber = self._common_subscriber(self.JACOBIAN_RIGHT, self.jacobian_callback_right)
        if not self.jacobian_right_subscriber:
            logger.error("右臂雅可比矩阵订阅器创建失败")
        return self.jacobian_right_subscriber

    def jacobian_right_stop(self) -> bool:
        """
        停止订阅右臂雅可比矩阵
        Returns:
            bool: 是否成功停止
        """
        try:
            if self.jacobian_right_subscriber:
                self.jacobian_right_subscriber.unregister()
                self.jacobian_right_subscriber = None
                logger.info("已停止订阅右臂雅可比矩阵")
            else:
                logger.warning("右臂雅可比矩阵订阅器不存在，无需停止")
            return True
        except Exception as e:
            logger.error(f"停止订阅右臂雅可比矩阵时发生异常: {e}")
            logger.exception("捕获异常")
            return False

    def jacobian_right_once(self, timeout: float = 5.0):
        """
        单次获取机器人右臂雅可比矩阵消息（阻塞式）
        Args:
            timeout (float): 等待消息的超时时间(s)，默认 5.0
        Returns:
            消息对象，失败返回 False
        """
        return self._common_get_once(self.JACOBIAN_RIGHT, timeout)

    def get_recent_jacobian_right(self, count: int = 10) -> list:
        """
        获取最近的右臂雅可比矩阵消息记录
        Args:
            count (int): 获取最近多少条记录，默认 10 条
        Returns:
            最近获取的消息记录列表
        """
        return list(self.jacobian_right)[-count:] if self.jacobian_right else []

    def occupancy_callback(self, msg):
        """
        占用状态消息回调函数
        Args:
            msg: 订阅到的消息对象
        """
        try:
            # 处理上肢占用状态消息
            self.occupancy_state.append({
                'timestamp': rospy.Time.now(),
                'occupied_msg': msg
            })
        except Exception as e:
            logger.error(f"处理上肢占用状态消息时发生异常: {e}")
            logger.exception("捕获异常")

    def occupancy_state_start(self) -> bool:
        """
        开始订阅上肢占用状态（直接使用 rospy.Subscriber，绕过映射表）
        """
        try:
            self.occupancy_state_subscriber = rospy.Subscriber(
                self.OCCUPANCY_STATE,
                Int8, 
                self.occupancy_callback
            )
            logger.info("上肢占用状态订阅器创建成功")
            return True
        except Exception as e:
            logger.error(f"上肢占用状态订阅器创建失败: {e}")
            return False

    def occupancy_state_stop(self) -> bool:
        """
        停止订阅上肢关节状态
        Returns:
            bool: 是否成功停止
        """
        try:
            if self.occupancy_state_subscriber:
                self.occupancy_state_subscriber.unregister()
                self.occupancy_state_subscriber = None
                logger.info("已停止订阅上肢占用状态数据")
            else:
                logger.warning("上肢占用状态订阅器不存在，无需停止")
            return True
        except Exception as e:
            logger.error(f"停止上肢占用状态订阅器时发生异常: {e}")
            logger.exception("捕获异常")
            return False

    def occupancy_state_once(self, timeout: float = 5.0):
        """
        单次获取机器人上肢占用状态消息（阻塞式）
        Args:
            timeout (float): 等待消息的超时时间(s)，默认 5.0
        Returns:
            消息对象，失败返回 False
        """
        return self._common_get_once(self.OCCUPANCY_STATE, timeout)

    def get_recent_occupancy_state(self, count: int = 10) -> list:
        """
        获取最近的上肢占用状态消息记录
        Args:
            count (int): 获取最近多少条记录，默认 10 条
        Returns:
            最近获取的消息记录列表
        """
        return list(self.occupancy_state)[-count:] if self.occupancy_state else []

    def pose_tcp_left_callback(self, msg):
        """
        左臂Tcp位姿消息回调函数
        Args:
            msg: 订阅到的消息对象
        """
        try:
            # 处理左臂Tcp位姿消息
            self.pose_tcp_left.append({
                'timestamp': rospy.Time.now(),
                'pose_msg': msg
            })
        except Exception as e:
            logger.error(f"处理左臂Tcp位姿消息时发生异常: {e}")
            logger.exception("捕获异常")

    def pose_tcp_right_callback(self, msg):
        """
        右臂Tcp位姿消息回调函数
        Args:
            msg: 订阅到的消息对象
        """
        try:
            # 处理右臂Tcp位姿消息
            self.pose_tcp_right.append({
                'timestamp': rospy.Time.now(),
                'pose_msg': msg
            })
        except Exception as e:
            logger.error(f"处理右臂Tcp位姿消息时发生异常: {e}")
            logger.exception("捕获异常")

    def pose_tcp_left_start(self) -> bool:
        """
        开始订阅左臂Tcp位姿（回调函数形式）
        Returns:
            订阅器对象，失败返回 False
        """
        self.pose_tcp_left_subscriber = self._common_subscriber(self.POSE_TCP_LEFT, self.pose_tcp_left_callback)
        if not self.pose_tcp_left_subscriber:
            logger.error("左臂Tcp位姿订阅器创建失败")
        return self.pose_tcp_left_subscriber

    def pose_tcp_left_stop(self) -> bool:
        """
        停止订阅左臂Tcp位姿
        Returns:
            bool: 是否成功停止
        """
        try:
            if self.pose_tcp_left_subscriber:
                self.pose_tcp_left_subscriber.unregister()
                self.pose_tcp_left_subscriber = None
                logger.info("已停止订阅左臂Tcp位姿")
            else:
                logger.warning("左臂Tcp位姿订阅器不存在，无需停止")
            return True
        except Exception as e:
            logger.error(f"停止左臂Tcp位姿订阅器时发生异常: {e}")
            logger.exception("捕获异常")
            return False

    def pose_tcp_left_once(self, timeout: float = 5.0):
        """
        单次获取机器人左臂tcp位姿（阻塞式）
        Args:
            timeout (float): 等待消息的超时时间(s)，默认 5.0
        Returns:
            消息对象，失败返回 False
        """
        return self._common_get_once(self.POSE_TCP_LEFT, timeout)

    def get_recent_pose_tcp_left(self, count: int = 10) -> list:
        """
        获取最近的左臂Tcp消息记录
        Args:
            count (int): 获取最近多少条记录，默认 10 条
        Returns:
            最近获取的消息记录列表
        """
        return list(self.pose_tcp_left)[-count:] if self.pose_tcp_left else []

    def pose_tcp_right_start(self):
        """
        开始订阅右臂Tcp位姿（回调函数形式）
        Returns:
            订阅器对象，失败返回 False
        """
        self.pose_tcp_right_subscriber = self._common_subscriber(self.POSE_TCP_RIGHT, self.pose_tcp_right_callback)
        if not self.pose_tcp_right_subscriber:
            logger.error("右臂Tcp位姿订阅器创建失败")
        return self.pose_tcp_right_subscriber

    def pose_tcp_right_stop(self) -> bool:
        """
        停止订阅右臂Tcp位姿
        Returns:
            bool: 是否成功停止
        """
        try:
            if self.pose_tcp_right_subscriber:
                self.pose_tcp_right_subscriber.unregister()
                self.pose_tcp_right_subscriber = None
                logger.info("已停止订阅右臂Tcp位姿")
            else:
                logger.warning("右臂Tcp位姿订阅器不存在，无需停止")
            return True
        except Exception as e:
            logger.error(f"停止右臂Tcp位姿订阅器时发生异常: {e}")
            logger.exception("捕获异常")
            return False

    def pose_tcp_right_once(self, timeout: float = 5.0):
        """
        单次获取机器人右臂Tcp位姿消息（阻塞式）
        Args:
            timeout (float): 等待消息的超时时间(s)，默认 5.0
        Returns:
            消息对象，失败返回 False
        """
        return self._common_get_once(self.POSE_TCP_RIGHT, timeout)

    def get_recent_pose_tcp_right(self, count: int = 10) -> list:
        """
        获取最近的右臂Tcp位姿消息记录
        Args:
            count (int): 获取最近多少条记录，默认 10 条
        Returns:
            最近获取的消息记录列表
        """
        return list(self.pose_tcp_right)[-count:] if self.pose_tcp_right else []

    def speed_tcp_callback(self, msg):
        """
        双臂Tcp速度消息回调函数
        Args:
            msg: 订阅到的消息对象
        """
        try:
            # 处理双臂Tcp速度消息
            self.speed_tcp.append({
                'timestamp': rospy.Time.now(),
                'speed_msg': msg
            })
        except Exception as e:
            logger.error(f"处理双臂Tcp速度消息时发生异常: {e}")
            logger.exception("捕获异常")

    def speed_tcp_start(self) -> bool:
        """
        开始订阅双臂Tcp速度（回调函数形式）
        Returns:
            订阅器对象，失败返回 False
        """
        self.speed_tcp_subscriber = self._common_subscriber(self.SPEED_TCP, self.speed_tcp_callback)
        if not self.speed_tcp_subscriber:
            logger.error("双臂Tcp速度订阅器创建失败")
        return self.speed_tcp_subscriber

    def speed_tcp_stop(self) -> bool:
        """
        停止订阅双臂Tcp速度
        Returns:
            bool: 是否成功停止
        """
        try:
            if self.speed_tcp_subscriber:
                self.speed_tcp_subscriber.unregister()
                self.speed_tcp_subscriber = None
                logger.info("已停止订阅双臂Tcp速度")
            else:
                logger.warning("双臂Tcp速度订阅器不存在，无需停止")
            return True
        except Exception as e:
            logger.error(f"停止双臂Tcp速度订阅器时发生异常: {e}")
            logger.exception("捕获异常")
            return False

    def speed_tcp_once(self, timeout: float = 5.0):
        """
        单次获取机器人双臂Tcp速度消息（阻塞式）
        Args:
            timeout (float): 等待消息的超时时间(s)，默认 5.0
        Returns:
            消息对象，失败返回 False
        """
        return self._common_get_once(self.SPEED_TCP, timeout)

    def get_recent_speed_tcp(self, count: int = 10) -> list:
        """
        获取最近的双臂Tcp速度消息记录
        Args:
            count (int): 获取最近多少条记录，默认 10 条
        Returns:
            最近获取的消息记录列表
        """
        return list(self.speed_tcp)[-count:] if self.speed_tcp else []

    def upperlimb_state_callback(self, msg):
        """
        上肢状态消息回调函数
        Args:
            msg: 订阅到的消息对象
        """
        try:
            # 处理上肢状态消息
            self.upperlimb_state.append({
                'timestamp': rospy.Time.now(),
                'uplimb_state_msg': msg
            })
        except Exception as e:
            logger.error(f"处理上肢状态消息时发生异常: {e}")
            logger.exception("捕获异常")

    def upperlimb_state_start(self):
        """
        开始订阅上肢状态（回调函数形式）
        Returns:
            订阅器对象，失败返回 False
        """
        self.upperlimb_state_subscriber = self._common_subscriber(self.UPPERLIMB_STATE, self.upperlimb_state_callback)
        if not self.upperlimb_state_subscriber:
            logger.error("上肢状态订阅器创建失败")
        return self.upperlimb_state_subscriber

    def upperlimb_state_stop(self) -> bool:
        """
        停止订阅上肢状态
        Returns:
            bool: 是否成功停止
        """
        try:
            if self.upperlimb_state_subscriber:
                self.upperlimb_state_subscriber.unregister()
                self.upperlimb_state_subscriber = None
                logger.info("已停止订阅上肢状态")
            else:
                logger.warning("上肢状态订阅器不存在，无需停止")
            return True
        except Exception as e:
            logger.error(f"停止上肢状态订阅器时发生异常: {e}")
            logger.exception("捕获异常")
            return False

    def upperlimb_state_once(self, timeout: float = 5.0):
        """
        单次获取机器人上肢状态消息（阻塞式）
        Args:
            timeout (float): 等待消息的超时时间(s)，默认 5.0
        Returns:
            消息对象，失败返回 False
        """
        return self._common_get_once(self.UPPERLIMB_STATE, timeout)

    def get_recent_upperlimb_state(self, count: int = 10) -> list:
        """
        获取最近的上肢状态消息记录
        Args:
            count (int): 获取最近多少条记录，默认 10 条
        Returns:
            最近获取的消息记录列表
        """
        return list(self.upperlimb_state)[-count:] if self.upperlimb_state else []

    def uplimb_occupany_callback(self, msg):
        """
        上肢状态消息回调函数
        Args:
            msg: 订阅到的消息对象
        """
        try:
            # 处理上肢状态消息
            self.uperlimb_state.append({
                'timestamp': rospy.Time.now(),
                'uplimb_state_msg': msg
            })
        except Exception as e:
            logger.error(f"处理上肢状态消息时发生异常: {e}")
            logger.exception("捕获异常")

    def uplimb_occupany_start(self):
        """
        开始订阅上肢状态（回调函数形式）
        Returns:
            订阅器对象，失败返回 False
        """
        self.upperlimb_state_subscriber = self._common_subscriber(self.UPLIMB_OCCUPANCY, self.uplimb_occupany_callback)
        if not self.upperlimb_state_subscriber:
            logger.error("上肢状态订阅器创建失败")
        return self.upperlimb_state_subscriber

    def uplimb_occupany_stop(self) -> bool:
        """
        停止订阅上肢状态
        Returns:
            bool: 是否成功停止
        """
        try:
            if self.upperlimb_state_subscriber:
                self.upperlimb_state_subscriber.unregister()
                self.upperlimb_state_subscriber = None
                logger.info("已停止订阅上肢状态")
            else:
                logger.warning("上肢状态订阅器不存在，无需停止")
            return True
        except Exception as e:
            logger.error(f"停止上肢状态订阅器时发生异常: {e}")
            logger.exception("捕获异常")
            return False

    def uplimb_occupany_once(self, timeout: float = 5.0):
        """
        单次获取机器人上肢状态消息（阻塞式）
        Args:
            timeout (float): 等待消息的超时时间(s)，默认 5.0
        Returns:
            消息对象，失败返回 False
        """
        return self._common_get_once(self.UPLIMB_OCCUPANCY, timeout)

    def uplimb_occupany_state(self, count: int = 10) -> list:
        """
        获取最近的上肢状态消息记录
        Args:
            count (int): 获取最近多少条记录，默认 10 条
        Returns:
            最近获取的消息记录列表
        """
        return list(self.uperlimb_state)[-count:] if self.uperlimb_state else []

"""
上肢ServoJ发布器
"""
class UpperlimbServoJPublisher(ROSTopicPublisher):
    SERVOJ_LEFT       = '/zj_humanoid/upperlimb/servoj/left_arm'
    SERVOJ_RIGHT      = '/zj_humanoid/upperlimb/servoj/right_arm'
    SERVOJ_DUAL       = '/zj_humanoid/upperlimb/servoj/dual_arm'
    SERVOJ_NECK       = '/zj_humanoid/upperlimb/servoj/neck'
    SERVOJ_WAIST      = '/zj_humanoid/upperlimb/servoj/waist'
    SERVOJ_LIFTING      = '/zj_humanoid/upperlimb/servoj/lifting'
    SERVOJ_WHOLE_BODY = '/zj_humanoid/upperlimb/servoj/whole_body'

    DEFAULT_HZ = 50.0

    # ServoJ 高频控制推荐参数
    DEFAULT_QUEUE_SIZE = 1
    DEFAULT_LATCH = False
    DEFAULT_TCP_NODELAY = True

    def __init__(
        self,
        rosnode_name='upperlimb_servoj_publisher',
        root_path: str = None,
        category: str = 'upperlimb',
        publish_hz: float = DEFAULT_HZ,
        auto_create: bool = False,
        wait_for_subscribers: bool = False,
        wait_timeout: float = 2.0
    ):
        """
        上肢 ServoJ 发布器初始化
        Args:
            rosnode_name (str):        节点名称
            root_path (str):           工程根路径
            category (str):            话题所属模块
            publish_hz (float):        建议发布频率，由调用方控制
            auto_create (bool):        是否初始化时自动创建所有 ServoJ 发布器
            wait_for_subscribers(bool):创建发布器后是否等待订阅者连接
            wait_timeout (float):      等待订阅者超时时间
        """
        super().__init__(rosnode_name)

        self.publish_hz = publish_hz

        # 方便按逻辑名管理 topic
        self.servoj_topics = {
            "left_arm": self.SERVOJ_LEFT,
            "right_arm": self.SERVOJ_RIGHT,
            "dual_arm": self.SERVOJ_DUAL,
            "neck": self.SERVOJ_NECK,
            "waist": self.SERVOJ_WAIST,
            "lifting": self.SERVOJ_LIFTING,
            "whole_body": self.SERVOJ_WHOLE_BODY,
        }

        logger.info(
            f"UpperlimbServoJPublisher 初始化完成，建议发布频率: {publish_hz} Hz"
        )

        if auto_create:
            self.create_all_publishers(
                wait_for_subscribers=wait_for_subscribers,
                timeout=wait_timeout
            )

    @staticmethod
    def _build_joints_msg(joint: list) -> Joints:
        """构造 Joints 消息"""
        from upperlimb.msg import Joints
        msg = Joints()
        msg.joint = joint
        return msg

    def create_servoj_publisher(
        self,
        part: str,
        queue_size: int = None,
        latch: bool = None,
        tcp_nodelay: bool = None,
        wait_for_subscribers: bool = False,
        timeout: float = 2.0
    ):
        """
        创建指定部位 ServoJ 发布器
        Args:
            part (str): 部位名称，可选：
                left_arm, right_arm, dual_arm, neck, waist, whole_body
            queue_size (int): 发布队列长度
            latch (bool): 是否锁存
            tcp_nodelay (bool): 是否启用 TCP_NODELAY
            wait_for_subscribers (bool): 是否等待订阅者
            timeout (float): 等待订阅者超时时间
        Returns:
            rospy.Publisher 或 None
        """
        if part not in self.servoj_topics:
            logger.error(f"未知 ServoJ 部位: {part}")
            return None

        topic_address = self.servoj_topics[part]

        queue_size = self.DEFAULT_QUEUE_SIZE if queue_size is None else queue_size
        latch = self.DEFAULT_LATCH if latch is None else latch
        tcp_nodelay = self.DEFAULT_TCP_NODELAY if tcp_nodelay is None else tcp_nodelay

        from upperlimb.msg import Joints
        publisher = self.create_publisher(
            topic_address,
            Joints,
            queue_size=queue_size,
            latch=latch,
            tcp_nodelay=tcp_nodelay
        )

        if publisher is None:
            logger.error(f"ServoJ 发布器创建失败: part={part}, topic={topic_address}")
            return None

        if wait_for_subscribers:
            self._wait_for_subscribers(topic_address, timeout)

        return publisher

    def create_left_arm_publisher(self, **kwargs):
        """创建左臂 ServoJ 发布器"""
        return self.create_servoj_publisher("left_arm", **kwargs)

    def create_right_arm_publisher(self, **kwargs):
        """创建右臂 ServoJ 发布器"""
        return self.create_servoj_publisher("right_arm", **kwargs)

    def create_dual_arm_publisher(self, **kwargs):
        """创建双臂 ServoJ 发布器"""
        return self.create_servoj_publisher("dual_arm", **kwargs)

    def create_neck_publisher(self, **kwargs):
        """创建颈部 ServoJ 发布器"""
        return self.create_servoj_publisher("neck", **kwargs)

    def create_waist_publisher(self, **kwargs):
        """创建腰部 ServoJ 发布器"""
        return self.create_servoj_publisher("waist", **kwargs)

    def create_lifting_publisher(self, **kwargs):
        """创建升降 ServoJ 发布器"""
        return self.create_servoj_publisher("lifting", **kwargs)

    def create_whole_body_publisher(self, **kwargs):
        """创建全身 ServoJ 发布器"""
        return self.create_servoj_publisher("whole_body", **kwargs)

    def create_all_publishers(
        self,
        queue_size: int = None,
        latch: bool = None,
        tcp_nodelay: bool = None,
        wait_for_subscribers: bool = False,
        timeout: float = 2.0
    ) -> bool:
        """
        创建全部 ServoJ 发布器
        """
        ok = True

        for part in self.servoj_topics.keys():
            pub = self.create_servoj_publisher(
                part,
                queue_size=queue_size,
                latch=latch,
                tcp_nodelay=tcp_nodelay,
                wait_for_subscribers=wait_for_subscribers,
                timeout=timeout
            )
            if pub is None:
                ok = False

        return ok

    def _wait_for_subscribers(self, topic_address: str, timeout: float = 2.0) -> int:
        """
        等待指定 topic 至少有一个订阅者
        Args:
            topic_address (str): 完整 topic 地址
            timeout (float): 超时时间
        Returns:
            int: 最终订阅者数量
        """
        if topic_address not in self.publishers:
            logger.warning(f"发布器尚未创建，无法等待订阅者: {topic_address}")
            return 0

        publisher = self.publishers[topic_address]["publisher"]

        start_time = time.time()
        while not rospy.is_shutdown():
            num = publisher.get_num_connections()
            if num > 0:
                logger.info(f"ServoJ 发布器已有订阅者连接: {topic_address}, connections={num}")
                return num

            if time.time() - start_time >= timeout:
                logger.warning(f"等待 ServoJ 订阅者超时: {topic_address}")
                return publisher.get_num_connections()

            rospy.sleep(0.05)

        return publisher.get_num_connections()

    def _publish_servoj(self, part: str, joint: list) -> bool:
        """
        通用 ServoJ 发布方法。只负责发布，不负责创建发布器。

        Args:
            part (str):  部位名称
            joint (list):关节角列表

        Returns:
            bool: 是否发布成功
        """
        if part not in self.servoj_topics:
            logger.error(f"未知 ServoJ 部位: {part}")
            return False

        topic_address = self.servoj_topics[part]

        if topic_address not in self.publishers:
            logger.error(
                f"ServoJ 发布器尚未创建: part={part}, topic={topic_address}。"
                f"请先调用 create_{part}_publisher() 或 create_servoj_publisher('{part}')"
            )
            return False

        msg = self._build_joints_msg(joint)
        return self.publish_message(topic_address, msg)

    def publish_left_arm(self, joint: list) -> bool:
        """发布左臂 ServoJ 命令"""
        return self._publish_servoj("left_arm", joint)

    def publish_right_arm(self, joint: list) -> bool:
        """发布右臂 ServoJ 命令"""
        return self._publish_servoj("right_arm", joint)

    def publish_dual_arm(self, joint: list) -> bool:
        """发布双臂 ServoJ 命令"""
        return self._publish_servoj("dual_arm", joint)

    def publish_neck(self, joint: list) -> bool:
        """发布颈部 ServoJ 命令"""
        return self._publish_servoj("neck", joint)

    def publish_waist(self, joint: list) -> bool:
        """发布腰部 ServoJ 命令"""
        return self._publish_servoj("waist", joint)

    def publish_lifting(self, joint: list) -> bool:
        """发布升降 ServoJ 命令"""
        return self._publish_servoj("lifting", joint)

    def publish_whole_body(self, joint: list) -> bool:
        """发布全身 ServoJ 命令"""
        return self._publish_servoj("whole_body", joint)


"""
上肢SpeedJ发布器
"""
class UpperlimbSpeedJPublisher(ROSTopicPublisher):
    SPEEDJ_LEFT    = '/zj_humanoid/upperlimb/speedj/left_arm'
    SPEEDJ_RIGHT   = '/zj_humanoid/upperlimb/speedj/right_arm'
    SPEEDJ_DUAL    = '/zj_humanoid/upperlimb/speedj/dual_arm'
    SPEEDJ_LIFTING = '/zj_humanoid/upperlimb/speedj/lifting'
    SPEEDJ_NECK    = '/zj_humanoid/upperlimb/speedj/neck'
    SPEEDJ_WAIST   = '/zj_humanoid/upperlimb/speedj/waist'
    SPEEDJ_WHOLE_BODY = '/zj_humanoid/upperlimb/speedj/whole_body'

    def __init__(self, rosnode_name='upperlimb_speedj_publisher', root_path: str = None, category: str = 'upperlimb'):
        """
        上肢SpeedJ发布器初始化
        Args:
            rosnode_name (str): 节点名称
            root_path (str):    工程根路径，默认为 None
            category (str):     话题所属的模块
        """
        super().__init__(rosnode_name)
        logger.info("UpperlimbSpeedJPublisher 初始化完成")

    def _build_speedj_msg(self, joint_speed: list, acc: float, arm_type: int) -> SpeedJ:
        """构造 SpeedJ 消息"""
        from upperlimb.msg import SpeedJ
        msg = SpeedJ()
        msg.joint_speed = joint_speed
        msg.acc = acc
        msg.arm_type = arm_type
        return msg

    def _publish_speedj(self, topic_address: str, joint_speed: list, acc: float, arm_type: int) -> bool:
        """
        通用 SpeedJ 发布方法
        Args:
            topic_address (str): 完整 topic 地址
            joint_speed (list):  关节速度列表（rad/s）
            acc (float):         加速度，范围通常 0.0~1.0
            arm_type (int):      手臂类型，1: 左臂  2: 右臂
        Returns:
            bool: 是否发布成功
        """
        from upperlimb.msg import SpeedJ
        publisher = self.create_publisher(topic_address, SpeedJ)
        if publisher is None:
            return False
        return self.publish_message(topic_address, self._build_speedj_msg(joint_speed, acc, arm_type))

    def publish_left_arm(self, joint_speed: list, acc: float, arm_type: int) -> bool:
        """发布左臂 SpeedJ 命令"""
        return self._publish_speedj(self.SPEEDJ_LEFT, joint_speed, acc, arm_type)

    def publish_right_arm(self, joint_speed: list, acc: float, arm_type: int) -> bool:
        """发布右臂 SpeedJ 命令"""
        return self._publish_speedj(self.SPEEDJ_RIGHT, joint_speed, acc, arm_type)

    def publish_dual_arm(self, joint_speed: list, acc: float, arm_type: int) -> bool:
        """发布双臂 SpeedJ 命令"""
        return self._publish_speedj(self.SPEEDJ_DUAL, joint_speed, acc, arm_type)

    def publish_lifting(self, joint_speed: list, acc: float, arm_type: int) -> bool:
        """发布升降轴 SpeedJ 命令"""
        return self._publish_speedj(self.SPEEDJ_LIFTING, joint_speed, acc, arm_type)

    def publish_neck(self, joint_speed: list, acc: float, arm_type: int) -> bool:
        """发布颈部 SpeedJ 命令"""
        return self._publish_speedj(self.SPEEDJ_NECK, joint_speed, acc, arm_type)

    def publish_waist(self, joint_speed: list, acc: float, arm_type: int) -> bool:
        """发布腰部 SpeedJ 命令"""
        return self._publish_speedj(self.SPEEDJ_WAIST, joint_speed, acc, arm_type)
    
    def publish_whole_body(self, joint_speed: list, acc: float, arm_type: int) -> bool:
        """发布全身 SpeedJ 命令"""
        return self._publish_speedj(self.SPEEDJ_WHOLE_BODY, joint_speed, acc, arm_type)

"""
上肢SpeedL发布器
"""
class UpperlimbSpeedLPublisher(ROSTopicPublisher):
    SPEEDL_LEFT    = '/zj_humanoid/upperlimb/speedl/left_arm'
    SPEEDL_RIGHT   = '/zj_humanoid/upperlimb/speedl/right_arm'
    SPEEDL_DUAL    = '/zj_humanoid/upperlimb/speedl/dual_arm'
    SPEEDL_WHOLE   = '/zj_humanoid/upperlimb/speedl/whole_body'

    def __init__(self, rosnode_name='upperlimb_speedl_publisher', root_path: str = None, category: str = 'upperlimb'):
        """
        上肢SpeedL发布器初始化
        Args:
            rosnode_name (str): 节点名称
            root_path (str):    工程根路径，默认为 None
            category (str):     话题所属的模块
        """
        super().__init__(rosnode_name)
        logger.info("UpperlimbSpeedLPublisher 初始化完成")

    def _build_speedl_msg(self, tcp_speed: list, acc: float, arm_type: int) -> SpeedL:
        """构造 SpeedL 消息"""
        from upperlimb.msg import SpeedL
        msg = SpeedL()
        msg.tcp_speed = tcp_speed
        msg.acc = acc
        msg.arm_type = arm_type
        return msg

    def _publish_speedl(self, topic_address: str, tcp_speed: list, acc: float, arm_type: int) -> bool:
        """
        通用 SpeedL 发布方法
        Args:
            topic_address (str): 完整 topic 地址
            tcp_speed (list):    关节速度列表（rad/s）
            acc (float):         加速度，范围通常 0.0~1.0
            arm_type (int):      手臂类型，1: 左臂 2: 右臂
        Returns:
            bool: 是否发布成功
        """
        from upperlimb.msg import SpeedL
        publisher = self.create_publisher(topic_address, SpeedL)
        if publisher is None:
            return False
        return self.publish_message(topic_address, self._build_speedl_msg(tcp_speed, acc, arm_type))

    def publish_left_arm(self, tcp_speed: list, acc: float, arm_type: int) -> bool:
        """发布左臂 SpeedL 命令"""
        return self._publish_speedl(self.SPEEDL_LEFT, tcp_speed, acc, arm_type)

    def publish_right_arm(self, tcp_speed: list, acc: float, arm_type: int) -> bool:
        """发布右臂 SpeedL 命令"""
        return self._publish_speedl(self.SPEEDL_RIGHT, tcp_speed, acc, arm_type)

    def publish_dual_arm(self, tcp_speed: list, acc: float, arm_type: int) -> bool:
        """发布双臂 SpeedL 命令"""
        return self._publish_speedl(self.SPEEDL_DUAL, tcp_speed, acc, arm_type)

    def publish_whole_body(self, tcp_speed: list, acc: float, arm_type: int) -> bool:
        """发布全身 SpeedL 命令"""
        return self._publish_speedl(self.SPEEDL_WHOLE, tcp_speed, acc, arm_type)

 

"""
上肢ServoL发布器
"""
class UpperlimbServoLPublisher(ROSTopicPublisher):
    SERVOL_LEFT  = '/zj_humanoid/upperlimb/servol/left_arm'
    SERVOL_RIGHT = '/zj_humanoid/upperlimb/servol/right_arm'
    SERVOL_DUAL  = '/zj_humanoid/upperlimb/servol/dual_arm'
    SERVOL_WHOLE_BODY = '/zj_humanoid/upperlimb/servol/whole_body'

    DEFAULT_HZ = 50.0

    def __init__(self, rosnode_name='upperlimb_servol_publisher', root_path: str = None,
                 category: str = 'upperlimb', publish_hz: float = DEFAULT_HZ):
        """
        上肢ServoL发布器初始化
        Args:
            rosnode_name (str): 节点名称
            root_path (str):    工程根路径
            category (str):     话题类别
            publish_hz (float): 定时发布频率
        """
        super().__init__(rosnode_name)

        if publish_hz <= 0:
            raise ValueError(f"publish_hz 必须大于 0，当前值: {publish_hz}")

        self.publish_hz = publish_hz
        # { topic_address: {"msg": DualPose, "timer": rospy.Timer} }
        self._timer_tasks: dict = {}

        logger.info(f"UpperlimbServoLPublisher 初始化完成，发布频率: {publish_hz} Hz")

    @staticmethod
    def _default_pose() -> Pose:
        """生成默认 Pose"""
        pose = Pose()
        pose.orientation.w = 1.0
        return pose

    @staticmethod
    def _build_pose(position: list, orientation: list) -> Pose:
        """
        构造 Pose 消息
        Args:
            position (list): [x, y, z]
            orientation (list): [x, y, z, w]
        """
        if len(position) != 3:
            raise ValueError(f"position 长度必须为 3，当前值: {position}")
        if len(orientation) != 4:
            raise ValueError(f"orientation 长度必须为 4，当前值: {orientation}")

        pose = Pose()
        pose.position.x = position[0]
        pose.position.y = position[1]
        pose.position.z = position[2]
        pose.orientation.x = orientation[0]
        pose.orientation.y = orientation[1]
        pose.orientation.z = orientation[2]
        pose.orientation.w = orientation[3]
        return pose

    def _build_dual_pose_msg(self, left_pose: Pose = None, right_pose: Pose = None) -> DualPose:
        """构造 DualPose 消息"""
        from upperlimb.msg import DualPose
        msg = DualPose()
        msg.left_arm_pose = left_pose if left_pose is not None else self._default_pose()
        msg.right_arm_pose = right_pose if right_pose is not None else self._default_pose()
        return msg

    def _start_timer(self, topic_address: str, msg: DualPose):
        """
        启动或更新指定 topic 的定时发布任务
        """
        if topic_address in self._timer_tasks:
            self._timer_tasks[topic_address]["msg"] = msg
            logger.debug(f"更新 '{topic_address}' 目标位姿")
            return

        from upperlimb.msg import DualPose
        publisher = self.create_publisher(topic_address, DualPose)
        if publisher is None:
            logger.error(f"'{topic_address}' 发布器创建失败，定时任务未启动")
            return

        def _timer_cb(event):
            self.publish_message(topic_address, self._timer_tasks[topic_address]["msg"])

        timer = rospy.Timer(rospy.Duration(1.0 / self.publish_hz), _timer_cb)
        self._timer_tasks[topic_address] = {"msg": msg, "timer": timer}
        logger.info(f"已启动 '{topic_address}' 定时发布任务（{self.publish_hz} Hz）")

    def _stop_timer(self, topic_address: str) -> bool:
        """停止指定 topic 的定时发布任务"""
        if topic_address not in self._timer_tasks:
            logger.warning(f"'{topic_address}' 无正在运行的定时任务")
            return True
        try:
            self._timer_tasks[topic_address]["timer"].shutdown()
            del self._timer_tasks[topic_address]
            logger.info(f"已停止 '{topic_address}' 定时发布任务")
            return True
        except Exception as e:
            logger.error(f"停止 '{topic_address}' 定时任务时发生异常: {e}")
            logger.exception("捕获异常")
            return False

    # def publish_left_arm(self, position: list, orientation: list):
    #     """
    #     启动或更新左臂 ServoL 定时发布
    #     Args:
    #         position (list): [x, y, z]
    #         orientation (list): [x, y, z, w]
    #     """
    #     left_pose = self._build_pose(position, orientation)
    #     msg = self._build_dual_pose_msg(left_pose=left_pose)
    #     self._start_timer(self.SERVOL_LEFT, msg)

    # def publish_right_arm(self, position: list, orientation: list):
    #     """
    #     启动或更新右臂 ServoL 定时发布
    #     Args:
    #         position (list): [x, y, z]
    #         orientation (list): [x, y, z, w]
    #     """
    #     right_pose = self._build_pose(position, orientation)
    #     msg = self._build_dual_pose_msg(right_pose=right_pose)
    #     self._start_timer(self.SERVOL_RIGHT, msg)
    def publish_left_arm(self,
                        left_position: list, left_orientation: list,
                        right_position: list, right_orientation: list):
        """
        启动或更新左臂 ServoL 定时发布
        """
        left_pose = self._build_pose(left_position, left_orientation)
        right_pose = self._build_pose(right_position, right_orientation)
        msg = self._build_dual_pose_msg(left_pose=left_pose, right_pose=right_pose)
        self._start_timer(self.SERVOL_DUAL, msg)

    def publish_right_arm(self,
                         left_position: list, left_orientation: list,
                         right_position: list, right_orientation: list):
        """
        启动或更新右臂 ServoL 定时发布
        """
        left_pose = self._build_pose(left_position, left_orientation)
        right_pose = self._build_pose(right_position, right_orientation)
        msg = self._build_dual_pose_msg(left_pose=left_pose, right_pose=right_pose)
        self._start_timer(self.SERVOL_DUAL, msg)

    def publish_dual_arm(self,
                         left_position: list, left_orientation: list,
                         right_position: list, right_orientation: list):
        """
        启动或更新双臂 ServoL 定时发布
        """
        left_pose = self._build_pose(left_position, left_orientation)
        right_pose = self._build_pose(right_position, right_orientation)
        msg = self._build_dual_pose_msg(left_pose=left_pose, right_pose=right_pose)
        self._start_timer(self.SERVOL_DUAL, msg)
        
    def publish_whole_body(self,
                           left_position: list, left_orientation: list,
                           right_position: list, right_orientation: list):
        """
        启动或更新全身 ServoL 定时发布
        """
        left_pose = self._build_pose(left_position, left_orientation)
        right_pose = self._build_pose(right_position, right_orientation)
        msg = self._build_dual_pose_msg(left_pose=left_pose, right_pose=right_pose)
        self._start_timer(self.SERVOL_WHOLE_BODY, msg)

    def stop_left_arm(self) -> bool:
        return self._stop_timer(self.SERVOL_LEFT)

    def stop_right_arm(self) -> bool:
        return self._stop_timer(self.SERVOL_RIGHT)

    def stop_dual_arm(self) -> bool:
        return self._stop_timer(self.SERVOL_DUAL)
    
    def stop_whole_body(self) -> bool:
        return self._stop_timer(self.SERVOL_WHOLE_BODY)

    def stop_all(self) -> bool:
        all_topics = list(self._timer_tasks.keys())
        results = [self._stop_timer(t) for t in all_topics]
        return all(results)

    def is_publishing(self, topic_address: str) -> bool:
        return topic_address in self._timer_tasks

    def get_active_tasks(self) -> list:
        return list(self._timer_tasks.keys())

    def shutdown(self):
        self.stop_all()
        super().shutdown()


"""
上肢 Motion Action 客户端
"""
class UpperlimbMotionActionClient(ROSActionClient):
    ACTION_NAME = '/zj_humanoid/upperlimb/motion'

    def __init__(self, rosnode_name='UpperlimbMotionActionClient', root_path: str = None, category: str = 'upperlimb'):
        """
        上肢 Motion Action 客户端初始化
        Args:
            rosnode_name (str): ROS 节点名称
            root_path (str):    工程根路径
            category (str):     模块类别
        """
        super().__init__(rosnode_name)
        from upperlimb.msg import MotionExecuteResult
        # MotionExecuteResult 状态码 → 可读字符串(延迟到 __init__ 构建, 兼容缺少该消息定义的环境)
        self.RESULT_CODE_MAP = {
            MotionExecuteResult.SUCCESS: "SUCCESS",
            MotionExecuteResult.MOTION_CANT_EXECUTE: "MOTION_CANT_EXECUTE",
            MotionExecuteResult.MOTION_NOT_FOUND: "MOTION_NOT_FOUND",
            MotionExecuteResult.MOTION_ALREADY_RUNNING: "MOTION_ALREADY_RUNNING",
            MotionExecuteResult.MOVE_TO_FIRST_POINT_FAILED: "MOVE_TO_FIRST_POINT_FAILED",
            MotionExecuteResult.MOTION_START_FAILED: "MOTION_START_FAILED",
            MotionExecuteResult.MOVE_TO_FIRST_POINT_PREEMPTED: "MOVE_TO_FIRST_POINT_PREEMPTED",
            MotionExecuteResult.MOTION_RUNNING_PREEMPTED: "MOTION_RUNNING_PREEMPTED",
            MotionExecuteResult.MOTION_EXECUTION_EXCEPTION: "MOTION_EXECUTION_EXCEPTION",
        }
        logger.info("UpperlimbMotionActionClient 初始化完成")

    @staticmethod
    def _build_goal(name: str, v: float, acc: float, t: float) -> MotionExecuteGoal:
        """
        构造 MotionExecuteGoal
        Args:
            name (str): 动作名称
            v (float): 速度比例，范围通常 0.0~1.0
            acc (float): 加速度比例，范围通常 0.0~1.0
            t (float): 混合时间
        """
        from upperlimb.msg import MotionExecuteGoal
        goal = MotionExecuteGoal()
        goal.name = name
        goal.v = v
        goal.acc = acc
        goal.t = t
        return goal

    def _motion_feedback_cb(self, feedback: MotionExecuteFeedback):
        """
        Motion feedback 回调
        feedback 字段：
            name (str):     当前正在执行的动作名称
            progress (int): 执行进度（0~100）
        """
        with self._feedback_lock:
            self._last_feedback = feedback
        logger.debug(f"[motion feedback] name={feedback.name}, progress={feedback.progress}%")

    def _parse_result(self, result: MotionExecuteResult) -> dict:
        """
        解析 MotionExecuteResult 为可读字典
        Returns:
            {
                "success": bool,
                "message": str,
                "state_code": int,
                "state_str": str
            }
        """
        if result is None:
            return {"success": False, "message": "result 为空", "state_code": -1, "state_str": "UNKNOWN"}

        return {
            "success":    result.success,
            "message":    result.message,
            "state_code": result.state_code,
            "state_str":  self.RESULT_CODE_MAP.get(result.state_code, str(result.state_code))
        }

    def execute_motion(self, name: str, v: float = 1.0, acc: float = 1.0, t: float = 0.0,
                       execute_timeout: float = 0.0) -> dict:
        """
        【同步】执行指定动作，阻塞直到结束
        Args:
            name (str):              动作名称
            v (float):               速度比例，默认 1.0
            acc (float):             加速度比例，默认 1.0
            t (float):               混合时间，默认 0.0
            execute_timeout (float): 执行超时秒数，0 表示无限等待
        Returns:
            解析后的结果字典，失败时 success=False
        """
        goal = self._build_goal(name, v, acc, t)
        terminal_state, result = self._common_action_caller(
            action_name=self.ACTION_NAME,
            goal=goal,
            description=f"执行动作 '{name}'",
            execute_timeout=execute_timeout,
            feedback_cb=self._motion_feedback_cb,
        )
        parsed = self._parse_result(result)
        logger.info(
            f"[motion] name={name}, success={parsed['success']}, "
            f"state={parsed['state_str']}, msg={parsed['message']}"
        )
        return parsed

    def execute_motion_async(self, name: str, v: float = 1.0, acc: float = 1.0, t: float = 0.0,
                             done_cb=None, feedback_cb=None) -> Optional[actionlib.SimpleActionClient]:
        """
        【异步】发送动作 goal，立即返回
        Args:
            name (str):     动作名称
            v (float):      速度比例，默认 1.0
            acc (float):    加速度比例，默认 1.0
            t (float):      混合时间，默认 0.0
            done_cb:        结束回调 (terminal_state, result)，None 使用基类默认
            feedback_cb:    feedback 回调，None 使用 _motion_feedback_cb
        Returns:
            SimpleActionClient（可用于后续查询/取消），失败返回 None
        """
        goal = self._build_goal(name, v, acc, t)
        fb_cb = feedback_cb if feedback_cb else self._motion_feedback_cb
        return self.send_goal_async(
            action_name=self.ACTION_NAME,
            goal=goal,
            done_cb=done_cb,
            feedback_cb=fb_cb,
        )

    def get_motion_state_str(self) -> str:
        """获取当前动作的 actionlib 状态（可读字符串）"""
        return self.get_state_str(self.ACTION_NAME)

    def get_motion_progress(self) -> Optional[int]:
        """
        获取最近一次 feedback 中的执行进度
        Returns:
            progress (int 0~100) 或 None（尚未收到 feedback）
        """
        feedback = self.get_last_feedback()
        if feedback is None:
            return None
        return feedback.feedback.progress

    def cancel(self):
        """
        取消当前正在执行的 goal
        对应发布到 /zj_humanoid/upperlimb/motion/cancel (actionlib_msgs/GoalID)
        """
        self.cancel_goal(self.ACTION_NAME)
        logger.info("[motion] 已发送取消请求（当前 goal）")

    def cancel_all(self):
        """
        取消该 action server 上的所有 goal
        """
        self.cancel_all_goals(self.ACTION_NAME)
        logger.info("[motion] 已发送取消请求（所有 goal）")

    def get_status(self) -> Optional[int]:
        """
        获取当前 goal 的 actionlib 状态码
        对应订阅 /zj_humanoid/upperlimb/motion/status (actionlib_msgs/GoalStatusArray)
        Returns:
            GoalStatus.* 整数状态码，未创建客户端时返回 None
        """
        return self.get_state(self.ACTION_NAME)

    def get_status_str(self) -> str:
        """
        获取当前 goal 的状态可读字符串
        Returns:
            如 "ACTIVE" / "SUCCEEDED" / "ABORTED" 等
        """
        return self.get_state_str(self.ACTION_NAME)

    def is_running(self) -> bool:
        """
        判断当前是否有 goal 正在执行中（PENDING 或 ACTIVE）
        """
        return self.is_pending_or_active(self.ACTION_NAME)

"""
上肢示教模式 Action 客户端（录制与回放）
"""
class UpperlimbTeachActionClient(ROSActionClient):
    # Action 服务器名称
    ACTION_RECORD = '/zj_humanoid/upperlimb/teach_mode/start_record'
    ACTION_REPLAY = '/zj_humanoid/upperlimb/teach_mode/replay'

    def __init__(self, rosnode_name='UpperlimbTeachActionClient', root_path: str = None, category: str = 'upperlimb'):
        """
        上肢示教 Action 客户端初始化
        Args:
            rosnode_name (str): ROS 节点名称
            root_path (str):    工程根路径
            category (str):     模块类别
        """
        super().__init__(rosnode_name)
        from upperlimb.msg import DragTeachRecordResult, DragTeachReplayResult
        # 状态码映射(延迟到 __init__ 构建, 兼容缺少相应消息定义的环境)
        self.RESULT_CODE_MAP_RECORD = {
            DragTeachRecordResult.SUCCESS: "SUCCESS",
            DragTeachRecordResult.ROBOT_CONTROL_STATE_EXCEPTION: "ROBOT_CONTROL_STATE_EXCEPTION",
            DragTeachRecordResult.FILE_NAME_EXISTED: "FILE_NAME_EXISTED",
            DragTeachRecordResult.FILE_SAVE_FAILED: "FILE_SAVE_FAILED",
            DragTeachRecordResult.USER_OPERATION_EXCEPTION: "USER_OPERATION_EXCEPTION",
        }
        self.RESULT_CODE_MAP_REPLAY = {
            DragTeachReplayResult.SUCCESS: "SUCCESS",
            DragTeachReplayResult.ROBOT_CONTROL_STATE_EXCEPTION: "ROBOT_CONTROL_STATE_EXCEPTION",
            DragTeachReplayResult.FILE_NAME_INVALID: "FILE_NAME_INVALID",
            DragTeachReplayResult.FILE_NOT_FOUND: "FILE_NOT_FOUND",
            DragTeachReplayResult.FILE_INVALID: "FILE_INVALID",
            DragTeachReplayResult.FILE_READ_FAILED: "FILE_READ_FAILED",
            DragTeachReplayResult.REPLAY_START_FAILED: "REPLAY_START_FAILED",
            DragTeachReplayResult.USER_OPERATION_EXCEPTION: "USER_OPERATION_EXCEPTION",
            DragTeachReplayResult.REPLAY_INTERRUPTED: "REPLAY_INTERRUPTED",
            DragTeachReplayResult.MOVE_TO_FIRST_POINT_FAILED: "MOVE_TO_FIRST_POINT_FAILED",
            DragTeachReplayResult.MOVE_TO_FIRST_POINT_PREEMPTED: "MOVE_TO_FIRST_POINT_PREEMPTED",
            DragTeachReplayResult.INPUT_PARAM_INVALID: "INPUT_PARAM_INVALID",
        }
        logger.info("UpperlimbTeachActionClient 初始化完成")

    # ------------------- 录制部分 -------------------
    @staticmethod
    def _build_record_goal(name: str) -> DragTeachRecordGoal:
        """
        构造录制动作的 Goal
        Args:
            name (str): 录制文件保存名称
        """
        from upperlimb.msg import DragTeachRecordGoal
        goal = DragTeachRecordGoal()
        goal.name = name
        return goal

    def _record_feedback_cb(self, feedback: DragTeachRecordFeedback):
        """录制动作的 feedback 回调"""
        with self._feedback_lock:
            self._last_feedback = feedback
        try:
            progress = getattr(feedback, 'progress', -1)
            logger.debug(f"[teach record feedback] progress={progress}%")
        except Exception:
            pass

    def _parse_record_result(self, result: DragTeachRecordResult) -> dict:
        """解析录制结果"""
        if result is None:
            return {"success": False, "message": "result 为空", "state_code": -1, "state_str": "UNKNOWN"}
        return {
            "success":    getattr(result, 'success', False),
            "message":    getattr(result, 'message', ''),
            "state_code": getattr(result, 'state_code', -1),
            "state_str":  self.RESULT_CODE_MAP_RECORD.get(getattr(result, 'state_code', -1), "UNKNOWN")
        }

    def start_record(self, name: str, execute_timeout: float = 0.0) -> dict:
        """
        【同步】开始录制示教轨迹
        Args:
            name (str):              保存文件名
            execute_timeout (float): 执行超时（0 表示无限等待，通常录制需要手动停止）
        Returns:
            解析后的结果字典
        """
        goal = self._build_record_goal(name)
        terminal_state, result = self._common_action_caller(
            action_name=self.ACTION_RECORD,
            goal=goal,
            description=f"开始录制示教 '{name}'",
            execute_timeout=execute_timeout,
            feedback_cb=self._record_feedback_cb,
        )
        parsed = self._parse_record_result(result)
        logger.info(f"[teach record] name={name}, success={parsed['success']}, msg={parsed['message']}")
        return parsed

    def start_record_async(self, name: str, done_cb=None, feedback_cb=None) -> Optional[actionlib.SimpleActionClient]:
        """
        【异步】发送录制 goal，立即返回
        Args:
            name (str):     保存文件名
            done_cb:        结束回调 (terminal_state, result)
            feedback_cb:    feedback 回调，默认使用 _record_feedback_cb
        Returns:
            SimpleActionClient，失败返回 None
        """
        goal = self._build_record_goal(name)
        fb_cb = feedback_cb if feedback_cb else self._record_feedback_cb
        return self.send_goal_async(
            action_name=self.ACTION_RECORD,
            goal=goal,
            done_cb=done_cb,
            feedback_cb=fb_cb,
        )

    def cancel_record(self):
        """取消录制（发送取消 goal）"""
        self.cancel_goal(self.ACTION_RECORD)
        logger.info("[teach record] 已发送取消录制请求")

    # ------------------- 回放部分 -------------------
    @staticmethod
    def _build_replay_goal(name: str, v: float = 1.0, acc: float = 1.0, t: float = 0.0,
                           start_time: float = 0.0, end_time: float = 0.0) -> DragTeachReplayGoal:
        """
        构造回放动作的 Goal
        Args:
            name (str):       要回放的动作文件名
            v (float):        速度比例
            acc (float):      加速度比例
            t (float):        混合时间
            start_time (float): 开始时间偏移（秒）
            end_time (float):   结束时间偏移（秒），0 表示到结尾
        """
        from upperlimb.msg import DragTeachReplayGoal
        goal = DragTeachReplayGoal()
        goal.name = name
        goal.v = v
        goal.acc = acc
        goal.t = t
        goal.start_time = start_time
        goal.end_time = end_time
        return goal

    def _replay_feedback_cb(self, feedback: DragTeachReplayFeedback):
        """回放动作的 feedback 回调"""
        with self._feedback_lock:
            self._last_feedback = feedback
        try:
            progress = getattr(feedback, 'progress', -1)
            current_time = getattr(feedback, 'current_time', -1.0)
            logger.debug(f"[teach replay feedback] progress={progress}%, time={current_time:.2f}s")
        except Exception:
            pass

    def _parse_replay_result(self, result: DragTeachReplayResult) -> dict:
        """解析回放结果"""
        if result is None:
            return {"success": False, "message": "result 为空", "state_code": -1, "state_str": "UNKNOWN"}
        return {
            "success":    getattr(result, 'success', False),
            "message":    getattr(result, 'message', ''),
            "state_code": getattr(result, 'state_code', -1),
            "state_str":  self.RESULT_CODE_MAP_REPLAY.get(getattr(result, 'state_code', -1), "UNKNOWN")
        }

    def replay_sync(self, name: str, v: float = 1.0, acc: float = 1.0, t: float = 0.0,
                    start_time: float = 0.0, end_time: float = 0.0, execute_timeout: float = 0.0) -> dict:
        """
        【同步】回放示教轨迹，阻塞直到结束
        """
        goal = self._build_replay_goal(name, v, acc, t, start_time, end_time)
        terminal_state, result = self._common_action_caller(
            action_name=self.ACTION_REPLAY,
            goal=goal,
            description=f"回放示教 '{name}'",
            execute_timeout=execute_timeout,
            feedback_cb=self._replay_feedback_cb,
        )
        parsed = self._parse_replay_result(result)
        logger.info(f"[teach replay] name={name}, success={parsed['success']}, msg={parsed['message']}")
        return parsed

    def replay_async(self, name: str, v: float = 1.0, acc: float = 1.0, t: float = 0.0,
                     start_time: float = 0.0, end_time: float = 0.0,
                     done_cb=None, feedback_cb=None) -> Optional[actionlib.SimpleActionClient]:
        """
        【异步】发送回放 goal，立即返回
        """
        goal = self._build_replay_goal(name, v, acc, t, start_time, end_time)
        fb_cb = feedback_cb if feedback_cb else self._replay_feedback_cb
        return self.send_goal_async(
            action_name=self.ACTION_REPLAY,
            goal=goal,
            done_cb=done_cb,
            feedback_cb=fb_cb,
        )

    def cancel_replay(self):
        """取消当前回放"""
        self.cancel_goal(self.ACTION_REPLAY)
        logger.info("[teach replay] 已发送取消回放请求")

    # ------------------- 通用状态查询 -------------------
    def get_record_state(self) -> Optional[int]:
        """获取录制 Action 的当前状态码"""
        return self.get_state(self.ACTION_RECORD)

    def get_replay_state(self) -> Optional[int]:
        """获取回放 Action 的当前状态码"""
        return self.get_state(self.ACTION_REPLAY)

    def get_record_state_str(self) -> str:
        """获取录制 Action 的状态可读字符串"""
        return self.get_state_str(self.ACTION_RECORD)

    def get_replay_state_str(self) -> str:
        """获取回放 Action 的状态可读字符串"""
        return self.get_state_str(self.ACTION_REPLAY)

    def get_replay_progress(self) -> Optional[int]:
        """获取回放进度（若 feedback 中包含 progress 字段）"""
        fb = self.get_last_feedback()
        if fb is None:
            return None
        return getattr(fb, 'progress', -1)

    def get_record_progress(self) -> Optional[int]:
        """获取录制进度（若 feedback 中包含 progress 字段）"""
        fb = self.get_last_feedback()
        if fb is None:
            return None
        return getattr(fb, 'progress', -1)







# ---------- 1. 综合监测类：跟随误差、速度/力矩突变、速度噪声、丢帧率 ----------
class UpperlimbMonitor(ROSTopicSubscriber):
    """
    上肢运动质量监测器
    - 跟随误差（指令 vs 实际关节位置）
    - 速度突变检测（关节速度差分）
    - 速度噪声（速度标准差）
    - 丢帧率（基于订阅话题的时间戳）
    """
    def __init__(self, rosnode_name='UpperlimbMonitor', root_path=None, category='upperlimb',
                 joint_state_topic=UpperlimbSubscriber.JOINT_STATE,
                 expected_joint_state_hz=50.0,
                 init_node=False):   # 新增参数，默认为 False 表示不强制初始化节点
        # 处理节点初始化问题
        self._node_initialized = rospy.core.is_initialized()
        if self._node_initialized and not init_node:
            # 临时替换 rospy.init_node 为空函数，避免重复初始化
            self._original_init_node = rospy.init_node
            def dummy_init_node(*args, **kwargs):
                pass
            rospy.init_node = dummy_init_node
            super().__init__(rosnode_name)
            rospy.init_node = self._original_init_node
        else:
            super().__init__(rosnode_name)
        
        self.joint_state_topic = joint_state_topic
        self.expected_hz = expected_joint_state_hz
        
        # 存储实际关节状态（带时间戳）
        self.actual_joints_buffer: deque = deque(maxlen=1000)  # (timestamp, joint_positions, joint_velocities)
        # 存储指令关节位置（来自MoveJ等）
        self.cmd_joints_buffer: deque = deque(maxlen=100)      # (timestamp, joint_positions)
        
        # 速度突变记录
        self.velocity_jumps: List[Dict] = []
        
        # 丢帧统计
        self.last_recv_time = None
        self.expected_interval = 1.0 / expected_joint_state_hz
        self.frame_drop_count = 0
        self.total_expected_frames = 0
        self.total_actual_frames = 0
        
        # 订阅关节状态
        self.joint_state_sub = None
        self.start_monitoring()
        
        logger.info("UpperlimbMonitor 初始化完成，期望关节状态频率: %.1f Hz", expected_joint_state_hz)
    
    def start_monitoring(self):
        """开始订阅关节状态话题"""
        if self.joint_state_sub is None:
            self.joint_state_sub = self._common_subscriber(self.joint_state_topic, self._joint_state_callback)
            if self.joint_state_sub:
                logger.info("开始监测关节状态")
            else:
                logger.error("无法订阅关节状态话题，监测功能不可用")
    
    def stop_monitoring(self):
        """停止订阅"""
        if self.joint_state_sub:
            self.joint_state_sub.unregister()
            self.joint_state_sub = None
            logger.info("停止监测关节状态")
    
    def _joint_state_callback(self, msg):
        """关节状态回调：记录实际位置/速度，进行丢帧和突变检测"""
        now = rospy.Time.now().to_sec()
        # 提取位置和速度（假设消息有position和velocity字段，且为list）
        if hasattr(msg, 'position'):
            positions = list(msg.position)
        else:
            # 兼容自定义Joints消息
            positions = list(msg.joint) if hasattr(msg, 'joint') else []
        velocities = list(msg.velocity) if hasattr(msg, 'velocity') else []
        
        # 存入缓冲区
        self.actual_joints_buffer.append((now, positions, velocities))
        self.total_actual_frames += 1
        
        # 丢帧检测
        if self.last_recv_time is not None:
            gap = now - self.last_recv_time
            expected_frames_this_interval = max(1, int(round(gap / self.expected_interval)))
            self.total_expected_frames += expected_frames_this_interval
            if gap > self.expected_interval * 1.5:  # 超过1.5倍间隔视为丢帧
                lost = max(0, expected_frames_this_interval - 1)
                self.frame_drop_count += lost
                logger.debug(f"丢帧检测: 实际间隔 {gap:.3f}s, 预期 {self.expected_interval:.3f}s, 丢失 {lost} 帧")
        self.last_recv_time = now
        
        # 速度突变检测（如果提供了速度）
        if velocities and len(self.actual_joints_buffer) >= 2:
            prev_vel = self.actual_joints_buffer[-2][2]
            if prev_vel and len(prev_vel) == len(velocities):
                for i, (v_prev, v_curr) in enumerate(zip(prev_vel, velocities)):
                    delta = abs(v_curr - v_prev)
                    # 阈值可配置，这里用经验值 10 rad/s^2 视为突变（需要调优）
                    if delta > 10.0:
                        self.velocity_jumps.append({
                            'time': now,
                            'joint_idx': i,
                            'delta': delta,
                            'prev': v_prev,
                            'curr': v_curr
                        })
                        logger.warning(f"速度突变: 关节{i} 从 {v_prev:.3f} -> {v_curr:.3f} rad/s, 变化 {delta:.3f}")
    
    def set_target_joints(self, joints: List[float], timestamp: float = None):
        """
        记录指令关节位置（用于跟随误差）
        Args:
            joints: 目标关节角度列表
            timestamp: 指令发出时间，默认使用当前时间
        """
        if timestamp is None:
            timestamp = rospy.Time.now().to_sec()
        self.cmd_joints_buffer.append((timestamp, joints))
        # 清理过于陈旧的指令（保留最近5秒）
        while self.cmd_joints_buffer and timestamp - self.cmd_joints_buffer[0][0] > 5.0:
            self.cmd_joints_buffer.popleft()
    
    def compute_following_error(self) -> Dict[str, Any]:
        if not self.cmd_joints_buffer or not self.actual_joints_buffer:
            return {}
        errors = []
        # 创建快照，防止迭代过程中被修改
        actual_snapshot = list(self.actual_joints_buffer)
        cmd_snapshot = list(self.cmd_joints_buffer)
        for cmd_ts, cmd_pos in cmd_snapshot:
            # 找到实际状态中时间戳最接近的
            closest = min(actual_snapshot, key=lambda x: abs(x[0] - cmd_ts))
            actual_pos = closest[1]
            if len(cmd_pos) != len(actual_pos):
                logger.warning(f"指令关节数({len(cmd_pos)})与实际({len(actual_pos)})不一致，跳过")
                continue
            err = [cmd - act for cmd, act in zip(cmd_pos, actual_pos)]
            errors.append((cmd_ts, err))
        
        if not errors:
            return {}
        # 按关节汇总
        n_joints = len(errors[0][1])
        joint_stats = []
        for j in range(n_joints):
            err_vals = [e[1][j] for e in errors]
            mean = np.mean(err_vals)
            std = np.std(err_vals)
            max_abs = np.max(np.abs(err_vals))
            joint_stats.append({
                'joint': j,
                'mean_rad': mean,
                'mean_deg': np.degrees(mean),
                'std_rad': std,
                'std_deg': np.degrees(std),
                'max_abs_rad': max_abs,
                'max_abs_deg': np.degrees(max_abs)
            })
        return {
            'timestamp': rospy.Time.now().to_sec(),
            'num_samples': len(errors),
            'joints': joint_stats
        }
    
    def get_velocity_noise(self) -> Dict[str, Any]:
        if len(self.actual_joints_buffer) < 2:
            return {}
        # 创建快照
        snapshot = list(self.actual_joints_buffer)
        # 收集所有速度样本
        velocities = [[] for _ in range(len(snapshot[0][2]))] if snapshot[0][2] else []
        if not velocities:
            return {}
        for _, _, vel in snapshot:
            if vel and len(vel) == len(velocities):
                for i, v in enumerate(vel):
                    velocities[i].append(v)
        stds = [np.std(v) for v in velocities]
        return {
            'velocity_std_radps': stds,
            'velocity_std_degps': [np.degrees(s) for s in stds]
        }
    
    def get_frame_drop_rate(self) -> float:
        """获取丢帧率（0~1）"""
        if self.total_expected_frames == 0:
            return 0.0
        return self.frame_drop_count / self.total_expected_frames
    
    def get_velocity_jumps(self) -> List[Dict]:
        """获取所有速度突变记录"""
        return self.velocity_jumps
    
    def reset(self):
        # 清空数据前先获取快照
        _ = list(self.actual_joints_buffer)
        self.actual_joints_buffer.clear()
        self.cmd_joints_buffer.clear()
        self.velocity_jumps.clear()
        self.frame_drop_count = 0
        self.total_expected_frames = 0
        self.total_actual_frames = 0
        self.last_recv_time = None
        logger.info("监测数据已重置")


# ---------- 2. 到点误差检测（运动完成后） ----------
class UpperlimbMotionValidator:
    """
    运动完成后验证实际末端位姿/关节角度是否达到目标
    """
    def __init__(self, solve_caller: UpperlimbSolveCaller, subscriber: UpperlimbSubscriber):
        """
        Args:
            solve_caller: 正逆解服务调用器
            subscriber:   订阅器（用于获取实际关节/TCP位姿）
        """
        self.solve_caller = solve_caller
        self.sub = subscriber
    
    def validate_joint_target(self, target_joints: List[float], arm: str = 'left',
                              pos_tolerance_rad: float = 0.05,
                              timeout: float = 2.0) -> Dict[str, Any]:
        """
        检查实际关节角度是否达到目标值（通常运动结束后调用）
        Args:
            target_joints: 目标关节角度列表（7个）
            arm: 'left' 或 'right'
            pos_tolerance_rad: 位置误差容忍度（弧度）
            timeout: 等待实际状态更新的超时时间（秒）
        Returns:
            dict: 包含是否达到、各关节误差、最大误差等
        """
        # 获取当前实际关节状态
        actual_msg = self.sub.joints_state_once(timeout)
        if not actual_msg:
            return {'success': False, 'message': '无法获取关节状态', 'errors': None}
        if hasattr(actual_msg, 'position'):
            actual_joints = list(actual_msg.position)
        else:
            actual_joints = list(actual_msg.joint) if hasattr(actual_msg, 'joint') else []
        
        if len(target_joints) != len(actual_joints):
            return {'success': False, 'message': f'关节数不匹配: 目标{len(target_joints)} vs 实际{len(actual_joints)}'}
        
        errors = [t - a for t, a in zip(target_joints, actual_joints)]
        max_error = max(abs(e) for e in errors)
        within_tol = max_error <= pos_tolerance_rad
        return {
            'success': within_tol,
            'max_error_rad': max_error,
            'max_error_deg': np.degrees(max_error),
            'errors_rad': errors,
            'errors_deg': [np.degrees(e) for e in errors],
            'target': target_joints,
            'actual': actual_joints,
            'tolerance_rad': pos_tolerance_rad
        }
    
    def validate_pose_target(self, target_pose: Pose, arm: str = 'left',
                             pos_tolerance_m: float = 0.01,
                             rot_tolerance_rad: float = 0.05,
                             timeout: float = 2.0) -> Dict[str, Any]:
        """
        检查实际TCP位姿是否达到目标位姿
        Args:
            target_pose: 目标位姿（geometry_msgs/Pose）
            arm: 'left' 或 'right'
            pos_tolerance_m: 位置误差容忍度（米）
            rot_tolerance_rad: 姿态误差容忍度（弧度，基于四元数夹角）
            timeout: 等待实际位姿的超时时间（秒）
        Returns:
            dict: 包含位置/姿态误差、是否达标
        """
        # 获取实际TCP位姿
        if arm == 'left':
            actual_pose_msg = self.sub.pose_tcp_left_once(timeout)
        else:
            actual_pose_msg = self.sub.pose_tcp_right_once(timeout)
        if not actual_pose_msg:
            return {'success': False, 'message': '无法获取TCP位姿'}
        
        # 位置误差
        pos_err = np.sqrt((target_pose.position.x - actual_pose_msg.position.x)**2 +
                          (target_pose.position.y - actual_pose_msg.position.y)**2 +
                          (target_pose.position.z - actual_pose_msg.position.z)**2)
        # 姿态误差（四元数夹角）
        q_target = [target_pose.orientation.x, target_pose.orientation.y,
                    target_pose.orientation.z, target_pose.orientation.w]
        q_actual = [actual_pose_msg.orientation.x, actual_pose_msg.orientation.y,
                    actual_pose_msg.orientation.z, actual_pose_msg.orientation.w]
        # 归一化
        def norm(q): return q / np.linalg.norm(q)
        q_target_n = norm(q_target)
        q_actual_n = norm(q_actual)
        dot = np.clip(np.dot(q_target_n, q_actual_n), -1.0, 1.0)
        rot_err = 2 * np.arccos(dot)  # 弧度
        within_pos = pos_err <= pos_tolerance_m
        within_rot = rot_err <= rot_tolerance_rad
        return {
            'success': within_pos and within_rot,
            'position_error_m': pos_err,
            'rotation_error_rad': rot_err,
            'rotation_error_deg': np.degrees(rot_err),
            'target': target_pose,
            'actual': actual_pose_msg,
            'tolerances': {'pos_m': pos_tolerance_m, 'rot_rad': rot_tolerance_rad}
        }


class UpperlimbTrajectoryConverter:
    """
    将末端位姿路径转换为关节角度路径（使用数值逆解，不调用IK服务）
    """
    def __init__(self, solve_caller: UpperlimbSolveCaller):
        self.solve_caller = solve_caller

    def _fk_error(self, joints: list, target_pose: Pose, arm: str) -> float:
        """
        给定关节角度，计算 FK 结果与目标位姿的误差（位置误差 + 姿态误差）
        Args:
            joints: 关节角度列表（长度7）
            target_pose: 目标位姿
            arm: 'left' 或 'right'
        Returns:
            标量误差值
        """
        if arm == 'left':
            resp = self.solve_caller.left_fk(joints)
        else:
            resp = self.solve_caller.right_fk(joints)
        if not resp or not hasattr(resp, 'pose'):
            return 1e6  # 错误情况返回大值

        # 位置误差（欧氏距离）
        pos_err = np.sqrt((resp.pose.position.x - target_pose.position.x)**2 +
                          (resp.pose.position.y - target_pose.position.y)**2 +
                          (resp.pose.position.z - target_pose.position.z)**2)
        # 姿态误差（四元数夹角）
        q_actual = [resp.pose.orientation.x, resp.pose.orientation.y,
                    resp.pose.orientation.z, resp.pose.orientation.w]
        q_target = [target_pose.orientation.x, target_pose.orientation.y,
                    target_pose.orientation.z, target_pose.orientation.w]
        # 归一化
        q_actual = q_actual / np.linalg.norm(q_actual)
        q_target = q_target / np.linalg.norm(q_target)
        dot = np.clip(np.dot(q_actual, q_target), -1.0, 1.0)
        rot_err = 2 * np.arccos(dot)  # 弧度

        # 总误差：位置权重1.0，姿态权重0.5（可根据需要调整）
        return pos_err + 0.5 * rot_err

    def _ik_numeric(self, target_pose: Pose, arm: str, initial_joints: list,
                    bounds: list = None, method='L-BFGS-B') -> list:
        """
        数值优化求解逆解
        Args:
            target_pose: 目标位姿
            arm: 'left' 或 'right'
            initial_joints: 初始关节角度（例如当前实际关节）
            bounds: 关节限位 [(min,max), ...] 可选
            method: 优化方法
        Returns:
            求解得到的关节角度列表，失败返回 None
        """
        def objective(x):
            return self._fk_error(x.tolist(), target_pose, arm)

        x0 = np.array(initial_joints, dtype=float)
        # 关节限位（根据实际机器人设置，这里使用较大的范围[-π, π]）
        if bounds is None:
            bounds = [(-3.14, 3.14)] * len(initial_joints)
        res = minimize(objective, x0, method=method, bounds=bounds,
                       options={'maxiter': 200, 'ftol': 1e-6})
        if res.success:
            return res.x.tolist()
        else:
            logger.warning(f"数值逆解失败: {res.message}")
            return None

    def poses_to_joints(self, poses: List[Pose], arm: str = 'left', q7: float = 0.0,
                        skip_failed: bool = False,
                        initial_joints: List[float] = None) -> Tuple[List[List[float]], List[bool]]:
        """
        将一组末端位姿转换为关节角度（使用数值逆解，不调用 IK 服务）
        Args:
            poses: Pose消息列表
            arm: 'left' 或 'right'
            q7: 第七关节角（若模型包含，这里仅用于保留接口，实际优化中会一起优化）
            skip_failed: 如果某个点逆解失败，是否跳过（否则返回None）
            initial_joints: 初始关节角度（若不提供，则使用全零）
        Returns:
            joint_path: 关节角度列表（每个元素为7个角度的列表）
            success_flags: 每个点的逆解是否成功
        """
        joint_path = []
        success_flags = []
        # 如果没有提供初始关节，从当前实际关节状态获取（需要外部传入或订阅）
        # 这里简单使用全零或上一个成功解作为初值
        if initial_joints is None:
            # 尝试从全局 subscriber 获取当前关节（需要传入 sub，这里简化：使用全零）
            logger.warning("未提供初始关节角度，使用全零初值（可能导致收敛困难）")
            current_joints = [0.0] * 7
        else:
            current_joints = initial_joints

        for i, pose in enumerate(poses):
            # 数值优化求解
            sol = self._ik_numeric(pose, arm, current_joints)
            if sol is not None:
                # 如果需要 q7，可以扩展关节列表（这里假设返回的已经是包含 q7 的7维）
                joint_path.append(sol)
                success_flags.append(True)
                # 更新初值为当前解，用于下一个点（更平滑）
                current_joints = sol
            else:
                logger.warning(f"位姿点 {i} 数值逆解失败: {pose}")
                if skip_failed:
                    continue
                else:
                    joint_path.append(None)
                    success_flags.append(False)
        return joint_path, success_flags

    def pose_lists_to_dual_joints(self, left_poses: List[Pose], right_poses: List[Pose],
                                  left_q7: float = 0.0, right_q7: float = 0.0,
                                  skip_failed: bool = False,
                                  left_initial: List[float] = None,
                                  right_initial: List[float] = None) -> Tuple[List, List, List[bool]]:
        """
        将双臂位姿路径转换为双臂关节路径（数值逆解）
        """
        left_joints, left_ok = self.poses_to_joints(left_poses, 'left', left_q7, skip_failed, left_initial)
        right_joints, right_ok = self.poses_to_joints(right_poses, 'right', right_q7, skip_failed, right_initial)
        min_len = min(len(left_ok), len(right_ok))
        combined_ok = [left_ok[i] and right_ok[i] for i in range(min_len)]
        return left_joints[:min_len], right_joints[:min_len], combined_ok
    
    
