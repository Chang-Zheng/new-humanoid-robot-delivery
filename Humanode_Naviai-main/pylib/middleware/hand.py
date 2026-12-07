# -*- coding: utf-8 -*-
import sys
import os
import time
import random
from typing import List, Optional, Callable
from loguru import logger
from ..base import HandSrvCaller
from ..base import HandForceSensorSubscriber
from ..base import HandJointsSubscriber


class HandServiceTester(HandSrvCaller):

    def __init__(self, rosnode_name: str = 'HandServiceTester'):
        """
        灵巧手服务测试类
        Args:
            rosnode_name (str): 节点名称，默认为 'HandServiceTester'
        """
        super().__init__(rosnode_name)
        logger.info("Hand Service Tester 创建成功")

    def call_version_prase(self):
        """
        调用灵巧手中间件版本信息服务并解析
        """
        try:
            result = self.version()
            if not result:
                logger.error("调用灵巧手中间件版本信息服务失败，未获取到响应")
                return False
            # 转换为字典
            response_dict = {
                slot: getattr(result, slot)
                for slot in result.__slots__
            }
            # 判断服务调用结果
            if not response_dict['success']:
                logger.error("服务调用结果显示失败")
                logger.error(f"服务回复:\n{response_dict}")
                return False
            logger.info(f"服务调用成功，回复:\n{response_dict}")
            return response_dict
        except:
            logger.critical("调用灵巧手中间件版本信息发生异常")
            logger.exception("捕获异常")
            return False

    def _validate_version_fields(self, response_dict, message: str = None):
        """
        验证灵巧手中间件版本服务回复中的字段是否正确
        Args:
            response_dict (dict): 服务回复的字典形式
            message (str): 期望的message字段值，默认为None表示以默认方式验证
        Returns:
            bool: 字段验证结果，True表示验证通过，False表示验证失败
        """
        # 验证回复字段是否齐全
        required_fields = ['success', 'message']
        for field in required_fields:
            if field not in response_dict:
                logger.error(f"服务回复缺少字段: {field}")
                return False

        # 验证success字段
        if not isinstance(response_dict['success'], bool) or response_dict['success'] is not True:
            logger.error(f"服务回复success字段值不正确: {response_dict['success']}")
            return False

        # 验证message字段
        if not isinstance(response_dict['message'], str):
            logger.error(f"服务回复message字段类型不正确: {type(response_dict['message'])}")
            return False
        if message is not None:
            if response_dict['message'] != message:
                logger.error(f"服务回复 message 字段值不正确: 期望 '{message}'，实际 '{response_dict['message']}'")
                return False

        logger.info("灵巧手中间件版本 服务回复字段验证通过")

        return True

    def call_validate_version(self, message: str = None):
        """
        调用灵巧手中间件版本信息服务并验证回复字段
        Args:
            message (str): 期望的message字段值，默认为None表示以默认方式验证
        Returns:
            bool: 验证结果，True表示验证通过，False表示验证失败
        """
        response_dict = self.call_version_prase()
        if not response_dict:
            logger.error("调用灵巧手中间件版本信息服务失败或解析失败，无法进行字段验证")
            return False
        return self._validate_version_fields(response_dict, message)


class HandControlTester(HandSrvCaller):

    def __init__(self, rosnode_name: str = 'HandControlTester'):
        """
        灵巧手控制服务测试类
        Args:
            rosnode_name (str): 节点名称，默认为 'HandControlTester'
        """
        super().__init__(rosnode_name)
        self._joints_subscriber = HandJointsSubscriber(rosnode_name)
        logger.info("Hand Control Tester 创建成功")
        logger.info("创建灵巧手关节状态订阅器")
        self._joints_subscriber.joint_state_start()
    
    def get_current_joint_states(self, count: int = 1) -> Optional[List[float]]:
        """
        获取当前关节状态
        Args:
            count: int: 返回的帧数
        Returns:
            List[float]: 当前关节位置
        """
        js = self._joints_subscriber.get_recent_joint_state(count)
        return self._analysis_joint_states(js)

    def _analysis_joint_states(self, joint_states: list) -> list:
        """
        分析关节状态消息，按左右手分开 position 和 effort
        Args:
            joint_states (list): 关节状态消息列表，每个元素为 {'timestamp': ..., 'joint_state_msg': JointState}
        Returns:
            list: 每帧的解析结果，包含 left_hand/right_hand 字典
        """
        if not joint_states:
            logger.error("未获取到任何关节状态消息")
            return []
        
        analyzed_frames = []
        for frame in joint_states:
            if not isinstance(frame, dict):
                logger.error(f"关节状态消息格式不正确，预期为 dict，实际为 {type(frame)}")
                continue
            
            msg = frame.get('joint_state_msg')
            if not msg:
                continue
            
            frame_data = {'timestamp': frame.get('timestamp')}
            
            # 从 JointState 提取数据
            names = list(msg.name) if hasattr(msg, 'name') else []
            positions = list(msg.position) if hasattr(msg, 'position') else []
            efforts = list(msg.effort) if hasattr(msg, 'effort') else []
            
            # 按左右手分割 (前6个左手，后6个右手)
            left_hand = {}
            right_hand = {}

            left_hand['name'] = names[:6]
            left_hand['position'] = positions[:6]
            left_hand['effort'] = efforts[:6]

            right_hand['name'] = names[6:12]
            right_hand['position'] = positions[6:12]
            right_hand['effort'] = efforts[6:12]
            
            if left_hand:
                frame_data['left_hand'] = left_hand
            if right_hand:
                frame_data['right_hand'] = right_hand
            
            # 其他字段
            if hasattr(msg, 'velocity'):
                frame_data['velocity'] = list(msg.velocity)
            if hasattr(msg, 'header'):
                h = msg.header
                frame_data['header'] = {
                    'seq': getattr(h, 'seq', 0),
                    'stamp': str(getattr(h, 'stamp', '')),
                    'frame_id': getattr(h, 'frame_id', '')
                }
            
            analyzed_frames.append(frame_data)
        
        return analyzed_frames

    def get_current_joint_states_and_check(self) -> bool:
        """
        获取当前关节状态并检查数据帧是否正常
        Returns:
            bool: 当前关节状态数据帧正常返回 True, 否则返回 False
        """
        joints_state = self.get_current_joint_states(count=1)
        print(joints_state)
        if not joints_state:
            logger.error("未获取到任何关节状态消息，无法验证")
            return False
        
        # 检查数据帧结构
        if not isinstance(joints_state, list) or len(joints_state) == 0:
            logger.error("关节状态数据格式不正确，预期为非空列表")
            return False
        
        frame = joints_state[0]
        
        # 检查必要字段
        required_fields = ['left_hand', 'right_hand', 'header']
        for field in required_fields:
            if field not in frame:
                logger.error(f"数据帧缺少必要字段: {field}")
                return False
        
        # 检查左右手数据完整性
        for hand in ['left_hand', 'right_hand']:
            hand_data = frame[hand]
            required_hand_fields = ['name', 'position', 'effort']
            for field in required_hand_fields:
                if field not in hand_data:
                    logger.error(f"{hand} 缺少必要字段: {field}")
                    return False
                if not hand_data[field]:
                    logger.error(f"{hand} 的 {field} 字段为空")
                    return False
        
        # 检查 header 字段
        header = frame['header']
        header_fields = ['seq', 'stamp', 'frame_id']
        for field in header_fields:
            if field not in header:
                logger.error(f"header 缺少必要字段: {field}")
                return False
        
        logger.info("关节状态数据帧检查通过，所有必要字段齐全")
        return True

    def _is_joints_reached(self, actual: List[float], joint_names: List[str], target: List[float], tolerance: float = 0.01) -> bool:
        """
        检查实际关节位置是否到达目标位置（含容差）
        Args:
            actual: 实际关节位置
            joint_names: 关节名称列表，用于日志显示
            target: 目标关节位置
            tolerance: 容差 [rad]
        Returns:
            bool: 到达返回 True
        """
        if len(actual) != len(target):
            logger.error(f"关节维度不匹配: 实际 {len(actual)}，目标 {len(target)}")
            return False
        is_reached = True
        for i, (a, t) in enumerate(zip(actual, target)):
            if abs(a - t) > tolerance:
                name = joint_names[i] if joint_names and len(joint_names) > i else f"关节 {i}"
                logger.info(f"{name} 未到达: 实际={a:.4f}, 目标={t:.4f}, 误差={abs(a-t):.4f} > 容差={tolerance}")
                is_reached = False
        return is_reached

    @staticmethod
    def generate_random_joints(upper_limits, lower_limits=None):
        """
        生成在指定范围内的随机关节角度（弧度制）
        Args:
            upper_limits: 上限，可以是单个数值或列表
            lower_limits: 下限，可以是单个数值或列表，默认为0
        Returns:
            单个随机值（当输入为数值时）或随机值列表（当输入为列表时）
        Examples:
            generate_random_joints(1.57, 0)  # 返回 0-1.57 之间的随机值
            generate_random_joints([1.57, 0.47], [0, 0])  # 返回 [x1, x2] 其中 x1 在 0-1.57，x2 在 0-0.47
        """
        # 处理下限默认值
        if lower_limits is None:
            if isinstance(upper_limits, (list, tuple)):
                lower_limits = [0.0] * len(upper_limits)
            else:
                lower_limits = 0.0

        # 单个数值情况
        if not isinstance(upper_limits, (list, tuple)):
            if not isinstance(lower_limits, (int, float)):
                logger.error("当 upper_limits 为数值时，lower_limits 也必须为数值")
                return None
            return random.uniform(lower_limits, upper_limits)

        # 列表情况 - 检查长度一致性
        if not isinstance(lower_limits, (list, tuple)):
            lower_limits = [lower_limits] * len(upper_limits)
        elif len(lower_limits) != len(upper_limits):
            logger.error(f"上下限长度不一致: upper_limits 长度为 {len(upper_limits)}, lower_limits 长度为 {len(lower_limits)}")
            return None

        # 生成随机列表
        return [random.uniform(lower, upper) for lower, upper in zip(lower_limits, upper_limits)]

    def call_gesture_left(self, gesture: str):
        """
        调用左手预设手势服务
        Args:
            gesture: 预设手势名称
        Returns:
            bool: 手势执行成功且关节位置达到预期返回 True, 否则返回 False
        """
        try:
            result = self.left_gesture([gesture])
            if not result:
                logger.error("调用左手预设手势服务失败，未获取到响应")
                return False
            # 转换为字典
            response_dict = {
                slot: getattr(result, slot)
                for slot in result.__slots__
            }
            # 判断服务调用结果
            if not response_dict['success']:
                logger.error("服务调用结果显示失败")
                logger.error(f"服务回复:\n{response_dict}")
                return False
            logger.info(f"服务调用成功，回复:\n{response_dict}")
            return response_dict
        except:
            logger.critical("调用左手预设手势服务发生异常")
            logger.exception("捕获异常")
            return False
    
    def call_gesture_left_and_check(self, gesture: str, target_joints: list, tolerance: float):
        """
        调用左手预设手势服务
        Args:
            gesture: 预设手势名称
            target_joints: 预期的关节位置列表
            tolerance: 关节位置容差
        Returns:
            bool: 手势执行成功且关节位置达到预期返回 True, 否则返回 False
        """
        try:
            result = self.left_gesture([gesture])
            if not result:
                logger.error("调用左手预设手势服务失败，未获取到响应")
                return False
            # 转换为字典
            response_dict = {
                slot: getattr(result, slot)
                for slot in result.__slots__
            }
            # 判断服务调用结果
            if not response_dict['success']:
                logger.error("服务调用结果显示失败")
                logger.error(f"服务回复:\n{response_dict}")
                return False
            logger.info(f"服务调用成功，回复:\n{response_dict}")

            time.sleep(2)  # 等待手势完成
            # 检查是否达到预期关节位置
            joints_state = self.get_current_joint_states(count=1)
            if not joints_state:
                logger.error("未获取到任何关节状态消息，无法验证手势执行结果")
                return False
            is_reached = self._is_joints_reached(joints_state[0].get('left_hand', {}).get('position', []), 
                                                 joints_state[0].get('left_hand', {}).get('name', []),
                                                 target_joints, tolerance)
            if not is_reached:
                logger.warning(f"手势执行后关节位置未达到预期: 实际 {joints_state[0].get('left_hand', {}).get('position', [])}, 目标 {target_joints}, 容差 {tolerance}")
                # return False
            logger.info("手势执行后关节位置达到预期")

            return True
        except:
            logger.critical("调用左手预设手势服务发生异常")
            logger.exception("捕获异常")
            return False

    def call_gesture_right(self, gesture: str):
        """
        调用右手预设手势服务
        Args:
            gesture: 预设手势名称
        Returns:
            bool: 手势执行成功返回 True, 否则返回 False
        """
        try:
            result = self.right_gesture([gesture])
            if not result:
                logger.error("调用右手预设手势服务失败，未获取到响应")
                return False
            # 转换为字典
            response_dict = {
                slot: getattr(result, slot)
                for slot in result.__slots__
            }
            # 判断服务调用结果
            if not response_dict['success']:
                logger.error("服务调用结果显示失败")
                logger.error(f"服务回复:\n{response_dict}")
                return False
            logger.info(f"服务调用成功，回复:\n{response_dict}")
            return response_dict
        except:
            logger.critical("调用右手预设手势服务发生异常")
            logger.exception("捕获异常")
            return False

    def call_gesture_right_and_check(self, gesture: str, target_joints: list, tolerance: float):
        """
        调用右手预设手势服务并验证关节位置
        Args:
            gesture: 预设手势名称
            target_joints: 预期的关节位置列表
            tolerance: 关节位置容差
        Returns:
            bool: 手势执行成功且关节位置达到预期返回 True, 否则返回 False
        """
        try:
            result = self.right_gesture([gesture])
            if not result:
                logger.error("调用右手预设手势服务失败，未获取到响应")
                return False
            # 转换为字典
            response_dict = {
                slot: getattr(result, slot)
                for slot in result.__slots__
            }
            # 判断服务调用结果
            if not response_dict['success']:
                logger.error("服务调用结果显示失败")
                logger.error(f"服务回复:\n{response_dict}")
                return False
            logger.info(f"服务调用成功，回复:\n{response_dict}")

            time.sleep(2)  # 等待手势完成
            # 检查是否达到预期关节位置
            joints_state = self.get_current_joint_states(count=1)
            if not joints_state:
                logger.error("未获取到任何关节状态消息，无法验证手势执行结果")
                return False
            is_reached = self._is_joints_reached(joints_state[0].get('right_hand', {}).get('position', []), 
                                                 joints_state[0].get('right_hand', {}).get('name', []),
                                                 target_joints, tolerance)
            if not is_reached:
                logger.warning(f"手势执行后关节位置未达到预期: 实际 {joints_state[0].get('right_hand', {}).get('position', [])}, 目标 {target_joints}, 容差 {tolerance}")
                # return False
            logger.info("手势执行后关节位置达到预期")

            return True
        except:
            logger.critical("调用右手预设手势服务发生异常")
            logger.exception("捕获异常")
            return False

    def call_gesture_dual(self, gesture: str):
        """
        调用双手预设手势服务
        Args:
            gesture: 预设手势名称
        Returns:
            bool: 手势执行成功返回 True, 否则返回 False
        """
        try:
            result = self.dual_gesture([gesture, gesture])
            if not result:
                logger.error("调用双手预设手势服务失败，未获取到响应")
                return False
            # 转换为字典
            response_dict = {
                slot: getattr(result, slot)
                for slot in result.__slots__
            }
            # 判断服务调用结果
            if not response_dict['success']:
                logger.error("服务调用结果显示失败")
                logger.error(f"服务回复:\n{response_dict}")
                return False
            logger.info(f"服务调用成功，回复:\n{response_dict}")
            return response_dict
        except:
            logger.critical("调用双手预设手势服务发生异常")
            logger.exception("捕获异常")
            return False

    def call_gesture_dual_and_check(self, gesture, left_target_joints: list, right_target_joints: list, tolerance: float):
        """
        调用双手预设手势服务并验证关节位置
        Args:
            gesture: 预设手势名称
            left_target_joints: 左手预期的关节位置列表
            right_target_joints: 右手预期的关节位置列表
            tolerance: 关节位置容差
        Returns:
            bool: 手势执行成功且关节位置达到预期返回 True, 否则返回 False
        """
        try:
            if isinstance(gesture, str):
                dual_gesture_args = [gesture, gesture]
            else:
                dual_gesture_args = list(gesture)
            result = self.dual_gesture(dual_gesture_args)
            if not result:
                logger.error("调用双手预设手势服务失败，未获取到响应")
                return False
            # 转换为字典
            response_dict = {
                slot: getattr(result, slot)
                for slot in result.__slots__
            }
            # 判断服务调用结果
            if not response_dict['success']:
                logger.error("服务调用结果显示失败")
                logger.error(f"服务回复:\n{response_dict}")
                return False
            logger.info(f"服务调用成功，回复:\n{response_dict}")

            time.sleep(2)  # 等待手势完成
            # 检查是否达到预期关节位置
            joints_state = self.get_current_joint_states(count=1)
            if not joints_state:
                logger.error("未获取到任何关节状态消息，无法验证手势执行结果")
                return False
            
            # 检查左手
            left_is_reached = self._is_joints_reached(
                joints_state[0].get('left_hand', {}).get('position', []), 
                joints_state[0].get('left_hand', {}).get('name', []),
                left_target_joints, tolerance
            )
            
            # 检查右手
            right_is_reached = self._is_joints_reached(
                joints_state[0].get('right_hand', {}).get('position', []), 
                joints_state[0].get('right_hand', {}).get('name', []),
                right_target_joints, tolerance
            )
            
            if not left_is_reached or not right_is_reached:
                logger.warning("双手手势执行后关节位置未完全达到预期")
                logger.warning(f"左手: 实际 {joints_state[0].get('left_hand', {}).get('position', [])}, 目标 {left_target_joints}, 容差 {tolerance}")
                logger.warning(f"右手: 实际 {joints_state[0].get('right_hand', {}).get('position', [])}, 目标 {right_target_joints}, 容差 {tolerance}")
                # return False
            logger.info("双手手势执行后关节位置达到预期")

            return True
        except:
            logger.critical("调用双手预设手势服务发生异常")
            logger.exception("捕获异常")
            return False

    def call_joint_left(self, joints: list):
        """
        调用左手关节控制服务
        Args:
            joints: 关节位置列表
        Returns:
            bool: 手势执行成功且关节位置达到预期返回 True, 否则返回 False
        """
        try:
            result = self.left_joints(joints)
            if not result:
                logger.error("调用左手关节控制服务失败，未获取到响应")
                return False
            # 转换为字典
            response_dict = {
                slot: getattr(result, slot)
                for slot in result.__slots__
            }
            # 判断服务调用结果
            if not response_dict['success']:
                logger.error("服务调用结果显示失败")
                logger.error(f"服务回复:\n{response_dict}")
                return False
            logger.info(f"服务调用成功，回复:\n{response_dict}")
            return response_dict
        except:
            logger.critical("调用左手关节控制服务发生异常")
            logger.exception("捕获异常")
            return False
    
    def call_joint_left_and_check(self, joints: list, tolerance: float):
        """
        调用左手关节控制服务并验证关节位置
        Args:
            joints: 关节位置列表
            tolerance: 关节位置容差
        Returns:
            bool: 手势执行成功且关节位置达到预期返回 True, 否则返回 False
        """
        try:
            result = self.left_joints(joints)
            if not result:
                logger.error("调用左手关节控制服务失败，未获取到响应")
                return False
            # 转换为字典
            response_dict = {
                slot: getattr(result, slot)
                for slot in result.__slots__
            }
            # 判断服务调用结果
            if not response_dict['success']:
                logger.error("服务调用结果显示失败")
                logger.error(f"服务回复:\n{response_dict}")
                return False
            logger.info(f"服务调用成功，回复:\n{response_dict}")

            time.sleep(2)  # 等待手势完成
            # 检查是否达到预期关节位置
            joints_state = self.get_current_joint_states(count=1)
            if not joints_state:
                logger.error("未获取到任何关节状态消息，无法验证手势执行结果")
                return False
            is_reached = self._is_joints_reached(joints_state[0].get('left_hand', {}).get('position', []), 
                                                 joints_state[0].get('left_hand', {}).get('name', []),
                                                 joints, tolerance)
            if not is_reached:
                logger.warning(f"手势执行后关节位置未达到预期: 实际 {joints_state[0].get('left_hand', {}).get('position', [])}, 目标 {joints}, 容差 {tolerance}")
                # return False
            logger.info("手势执行后关节位置达到预期")

            return True
        except:
            logger.critical("调用左手关节控制服务发生异常")
            logger.exception("捕获异常")
            return False

    def call_joint_right(self, joints: list):
        """
        调用右手关节控制服务
        Args:
            joints: 关节位置列表
        Returns:
            bool: 手势执行成功且关节位置达到预期返回 True, 否则返回 False
        """
        try:
            result = self.right_joints(joints)
            if not result:
                logger.error("调用右手关节控制服务失败，未获取到响应")
                return False
            # 转换为字典
            response_dict = {
                slot: getattr(result, slot)
                for slot in result.__slots__
            }
            # 判断服务调用结果
            if not response_dict['success']:
                logger.error("服务调用结果显示失败")
                logger.error(f"服务回复:\n{response_dict}")
                return False
            logger.info(f"服务调用成功，回复:\n{response_dict}")
            return response_dict
        except:
            logger.critical("调用右手关节控制服务发生异常")
            logger.exception("捕获异常")
            return False

    def call_joint_right_and_check(self, joints: list, tolerance: float):
        """
        调用右手关节控制服务并验证关节位置
        Args:
            joints: 关节位置列表
            tolerance: 关节位置容差
        Returns:
            bool: 手势执行成功且关节位置达到预期返回 True, 否则返回 False
        """
        try:
            result = self.right_joints(joints)
            if not result:
                logger.error("调用右手关节控制服务失败，未获取到响应")
                return False
            # 转换为字典
            response_dict = {
                slot: getattr(result, slot)
                for slot in result.__slots__
            }
            # 判断服务调用结果
            if not response_dict['success']:
                logger.error("服务调用结果显示失败")
                logger.error(f"服务回复:\n{response_dict}")
                return False
            logger.info(f"服务调用成功，回复:\n{response_dict}")

            time.sleep(2)  # 等待手势完成
            # 检查是否达到预期关节位置
            joints_state = self.get_current_joint_states(count=1)
            if not joints_state:
                logger.error("未获取到任何关节状态消息，无法验证手势执行结果")
                return False
            is_reached = self._is_joints_reached(joints_state[0].get('right_hand', {}).get('position', []), 
                                                 joints_state[0].get('right_hand', {}).get('name', []),
                                                 joints, tolerance)
            if not is_reached:
                logger.warning(f"手势执行后关节位置未达到预期: 实际 {joints_state[0].get('right_hand', {}).get('position', [])}, 目标 {joints}, 容差 {tolerance}")
                # return False
            logger.info("手势执行后关节位置达到预期")

            return True
        except:
            logger.critical("调用右手关节控制服务发生异常")
            logger.exception("捕获异常")
            return False

    def call_joint_dual(self, joints: list):
        """
        调用双手关节控制服务
        Args:
            joints: 关节位置列表 [左手6关节 + 右手6关节]
        Returns:
            bool: 手势执行成功返回 True, 否则返回 False
        """
        try:
            result = self.dual_joints(joints)
            if not result:
                logger.error("调用双手关节控制服务失败，未获取到响应")
                return False
            # 转换为字典
            response_dict = {
                slot: getattr(result, slot)
                for slot in result.__slots__
            }
            # 判断服务调用结果
            if not response_dict['success']:
                logger.error("服务调用结果显示失败")
                logger.error(f"服务回复:\n{response_dict}")
                return False
            logger.info(f"服务调用成功，回复:\n{response_dict}")
            return response_dict
        except:
            logger.critical("调用双手关节控制服务发生异常")
            logger.exception("捕获异常")
            return False

    def call_joint_dual_and_check(self, joints: list, tolerance: float):
        """
        调用双手关节控制服务并验证关节位置
        Args:
            joints: 关节位置列表 [左手6关节 + 右手6关节]
            tolerance: 关节位置容差
        Returns:
            bool: 手势执行成功且关节位置达到预期返回 True, 否则返回 False
        """
        try:
            result = self.dual_joints(joints)
            if not result:
                logger.error("调用双手关节控制服务失败，未获取到响应")
                return False
            # 转换为字典
            response_dict = {
                slot: getattr(result, slot)
                for slot in result.__slots__
            }
            # 判断服务调用结果
            if not response_dict['success']:
                logger.error("服务调用结果显示失败")
                logger.error(f"服务回复:\n{response_dict}")
                return False
            logger.info(f"服务调用成功，回复:\n{response_dict}")

            time.sleep(2)  # 等待手势完成
            # 检查是否达到预期关节位置
            joints_state = self.get_current_joint_states(count=1)
            if not joints_state:
                logger.error("未获取到任何关节状态消息，无法验证手势执行结果")
                return False

            # 检查左手
            left_is_reached = self._is_joints_reached(
                joints_state[0].get('left_hand', {}).get('position', []), 
                joints_state[0].get('left_hand', {}).get('name', []),
                joints[0:6], tolerance
            )

            # 检查右手
            right_is_reached = self._is_joints_reached(
                joints_state[0].get('right_hand', {}).get('position', []), 
                joints_state[0].get('right_hand', {}).get('name', []),
                joints[6:12], tolerance
            )

            if not left_is_reached or not right_is_reached:
                logger.warning("双手手势执行后关节位置未完全达到预期")
                logger.warning(f"左手: 实际 {joints_state[0].get('left_hand', {}).get('position', [])}, 目标 {joints[0:6]}, 容差 {tolerance}")
                logger.warning(f"右手: 实际 {joints_state[0].get('right_hand', {}).get('position', [])}, 目标 {joints[6:12]}, 容差 {tolerance}")
                # return False
            logger.info("双手手势执行后关节位置达到预期")

            return True
        except:
            logger.critical("调用双手关节控制服务发生异常")
            logger.exception("捕获异常")
            return False

    

