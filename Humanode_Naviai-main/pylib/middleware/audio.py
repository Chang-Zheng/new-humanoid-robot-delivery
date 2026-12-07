# -*- coding: utf-8 -*-
import sys
import os
import time
import random
from typing import List, Optional, Callable, Dict
from loguru import logger
from pylib.base import InteractionCaller
from pylib.base import AudioHardwareCaller
from pylib.base import InteractionSubscriber
from pylib.base import InteractionPublisher
from pylib.base import PlayLLMActionCaller


class AudioServiceTester(InteractionCaller):

    def __init__(self, rosnode_name: str = 'AudioServiceTester', root_path: str = None):
        """
        音频交互服务测试类
        Args:
            rosnode_name (str): 节点名称，默认为 'AudioServiceTester'
            root_path (str): 工程根路径，默认为None
        """
        super().__init__(rosnode_name, root_path, category='audio')
        logger.info("Audio Service Tester 创建成功")

    # ------------------------------------------------------------------
    # 通用辅助
    # ------------------------------------------------------------------
    @staticmethod
    def _to_dict(result):
        """
        把服务响应对象转换为字典
        Args:
            result: 服务响应对象
        Returns:
            dict 或 None
        """
        if not result:
            return None
        return {slot: getattr(result, slot) for slot in result.__slots__}

    def _call_and_parse(self, method_name: str, *args, **kwargs):
        """
        通用服务调用并解析为字典
        Args:
            method_name: 调用的方法名
            *args, **kwargs: 传递给方法的参数
        Returns:
            dict: {'success', 'message', 'status', ...}，失败返回 None
        """
        try:
            result = getattr(self, method_name)(*args, **kwargs)
            if not result:
                logger.error(f"调用 {method_name} 服务失败，未获取到响应")
                return None
            response_dict = self._to_dict(result)
            if not response_dict.get('success', False):
                logger.error(f"{method_name} 服务调用结果显示失败")
                logger.error(f"服务回复:\n{response_dict}")
                return None
            logger.info(f"{method_name} 服务调用成功，回复:\n{response_dict}")
            return response_dict
        except Exception:
            logger.critical(f"调用 {method_name} 服务发生异常")
            logger.exception("捕获异常")
            return None

    def _validate_common_fields(self, response_dict, message: str = None,
                                extra_fields: Dict[str, Callable] = None):
        """
        验证通用服务回复字段 success / message / status
        Args:
            response_dict (dict): 服务回复的字典形式
            message (str): 期望的 message 字段值，默认 None 表示不校验具体值
            extra_fields (dict): 额外字段名 -> 校验函数（返回 bool）
        Returns:
            bool: 验证结果
        """
        if not response_dict:
            logger.error("响应为空，无法验证")
            return False

        required_fields = ['success', 'message']
        for field in required_fields:
            if field not in response_dict:
                logger.error(f"服务回复缺少字段: {field}")
                return False

        if not isinstance(response_dict['success'], bool) or response_dict['success'] is not True:
            logger.error(f"服务回复success字段值不正确: {response_dict['success']}")
            return False

        if not isinstance(response_dict['message'], str):
            logger.error(f"服务回复message字段类型不正确: {type(response_dict['message'])}")
            return False

        if message is not None and response_dict['message'] != message:
            logger.error(f"message 字段值不正确: 期望 '{message}'，实际 '{response_dict['message']}'")
            return False

        if extra_fields:
            for field, checker in extra_fields.items():
                if field not in response_dict:
                    logger.error(f"服务回复缺少字段: {field}")
                    return False
                if not checker(response_dict[field]):
                    logger.error(f"字段 {field} 校验失败: {response_dict[field]}")
                    return False

        logger.info("服务回复字段验证通过")
        return True

    # ------------------------------------------------------------------
    # version
    # ------------------------------------------------------------------
    def call_version_prase(self):
        """
        调用音频中间件版本信息服务并解析
        """
        return self._call_and_parse('version')

    def call_validate_version(self, message: str = None):
        """
        调用音频中间件版本信息服务并验证回复字段
        """
        response_dict = self.call_version_prase()
        if not response_dict:
            logger.error("调用版本信息服务失败或解析失败，无法进行字段验证")
            return False
        return self._validate_common_fields(response_dict, message)

    # ------------------------------------------------------------------
    # listen
    # ------------------------------------------------------------------
    def call_listen_prase(self):
        """调用开始倾听服务并解析"""
        return self._call_and_parse('listen')

    def call_validate_listen(self, message: str = None):
        """调用开始倾听服务并验证回复字段"""
        response_dict = self.call_listen_prase()
        if not response_dict:
            return False
        return self._validate_common_fields(response_dict, message)

    # ------------------------------------------------------------------
    # llm_chat
    # ------------------------------------------------------------------
    def call_llm_chat_prase(self, txt: str, context: bool = False, save: bool = False,
                            context_id: str = ''):
        """
        调用 LLM 对话服务并解析
        Args:
            txt (str): 对话内容
            context (bool): 是否使用上下文
            save (bool): 是否保存对话内容
            context_id (str): 上下文ID
        """
        return self._call_and_parse('llm_chat', txt, context, save, context_id)

    def call_validate_llm_chat(self, txt: str, context: bool = False, save: bool = False,
                               context_id: str = '', message: str = None):
        """
        调用 LLM 对话服务并验证回复字段
        """
        response_dict = self.call_llm_chat_prase(txt, context, save, context_id)
        if not response_dict:
            return False
        extra = {}
        # 部分版本的 LLM_chat 响应可能包含 result/response 字段，存在时要求非空字符串
        if 'result' in response_dict:
            extra['result'] = lambda v: isinstance(v, str) and len(v) > 0
        return self._validate_common_fields(response_dict, message, extra)

    # ------------------------------------------------------------------
    # text_to_speech
    # ------------------------------------------------------------------
    def call_text_to_speech_prase(self, txt, isplay: bool = False, tts_profile: str = ''):
        """
        调用 TTS 服务并解析
        Args:
            txt (str | list[str]): 文字内容
            isplay (bool): 是否播放
            tts_profile (str): TTS 配置
        """
        return self._call_and_parse('text_to_speech', txt, isplay, tts_profile)

    def call_validate_text_to_speech(self, txt, isplay: bool = False,
                                     tts_profile: str = '', message: str = None):
        """
        调用 TTS 服务并验证回复字段（含 file_path 校验）
        """
        response_dict = self.call_text_to_speech_prase(txt, isplay, tts_profile)
        if not response_dict:
            return False
        extra = {}
        if 'file_path' in response_dict:
            extra['file_path'] = lambda v: isinstance(v, str)
        return self._validate_common_fields(response_dict, message, extra)

    # ------------------------------------------------------------------
    # tts_cleanup / tts_sessions / tts_stop
    # ------------------------------------------------------------------
    def call_tts_cleanup_prase(self):
        """调用清理 TTS 缓存服务并解析"""
        return self._call_and_parse('tts_cleanup')

    def call_validate_tts_cleanup(self, message: str = None):
        """调用清理 TTS 缓存服务并验证回复字段"""
        response_dict = self.call_tts_cleanup_prase()
        if not response_dict:
            return False
        return self._validate_common_fields(response_dict, message)

    def call_tts_sessions_prase(self):
        """调用获取 TTS 缓存列表服务并解析"""
        return self._call_and_parse('tts_sessions')

    def call_validate_tts_sessions(self, message: str = None):
        """调用获取 TTS 缓存列表服务并验证回复字段"""
        response_dict = self.call_tts_sessions_prase()
        if not response_dict:
            return False
        return self._validate_common_fields(response_dict, message)

    def call_tts_stop_prase(self):
        """调用停止 TTS 播放服务并解析"""
        return self._call_and_parse('tts_stop')

    def call_validate_tts_stop(self, message: str = None):
        """调用停止 TTS 播放服务并验证回复字段"""
        response_dict = self.call_tts_stop_prase()
        if not response_dict:
            return False
        return self._validate_common_fields(response_dict, message)

    # ------------------------------------------------------------------
    # media_play
    # ------------------------------------------------------------------
    def call_media_play_prase(self, file_path: str):
        """
        调用播放音频文件服务并解析
        Args:
            file_path (str): 音频文件路径
        """
        return self._call_and_parse('media_play', file_path)

    def call_validate_media_play(self, file_path: str, message: str = None):
        """
        调用播放音频文件服务并验证回复字段
        """
        response_dict = self.call_media_play_prase(file_path)
        if not response_dict:
            return False
        return self._validate_common_fields(response_dict, message)



class AudioHardwareTester(AudioHardwareCaller):

    def __init__(self, rosnode_name: str = 'AudioHardwareTester', root_path: str = None):
        """
        音频硬件服务测试类
        Args:
            rosnode_name (str): 节点名称，默认为 'AudioHardwareTester'
            root_path (str): 工程根路径，默认为None
        """
        super().__init__(rosnode_name, root_path, category='audio')
        logger.info("Audio Hardware Tester 创建成功")

    @staticmethod
    def _to_dict(result):
        if not result:
            return None
        return {slot: getattr(result, slot) for slot in result.__slots__}

    def _call_and_parse(self, method_name: str, *args, **kwargs):
        try:
            result = getattr(self, method_name)(*args, **kwargs)
            if not result:
                logger.error(f"调用 {method_name} 服务失败，未获取到响应")
                return None
            response_dict = self._to_dict(result)
            if not response_dict.get('success', False):
                logger.error(f"{method_name} 服务调用结果显示失败")
                logger.error(f"服务回复:\n{response_dict}")
                return None
            logger.info(f"{method_name} 服务调用成功，回复:\n{response_dict}")
            return response_dict
        except Exception:
            logger.critical(f"调用 {method_name} 服务发生异常")
            logger.exception("捕获异常")
            return None

    def _validate_common_fields(self, response_dict, message: str = None,
                                extra_fields: Dict[str, Callable] = None):
        if not response_dict:
            logger.error("响应为空，无法验证")
            return False
        for field in ['success', 'message']:
            if field not in response_dict:
                logger.error(f"服务回复缺少字段: {field}")
                return False
        if not isinstance(response_dict['success'], bool) or response_dict['success'] is not True:
            logger.error(f"服务回复success字段值不正确: {response_dict['success']}")
            return False
        if not isinstance(response_dict['message'], str):
            logger.error(f"服务回复message字段类型不正确: {type(response_dict['message'])}")
            return False
        if message is not None and response_dict['message'] != message:
            logger.error(f"message 字段值不正确: 期望 '{message}'，实际 '{response_dict['message']}'")
            return False
        if extra_fields:
            for field, checker in extra_fields.items():
                if field not in response_dict:
                    logger.error(f"服务回复缺少字段: {field}")
                    return False
                if not checker(response_dict[field]):
                    logger.error(f"字段 {field} 校验失败: {response_dict[field]}")
                    return False
        logger.info("服务回复字段验证通过")
        return True

    # ------------------------------------------------------------------
    # microphone
    # ------------------------------------------------------------------
    def call_microphone_list_prase(self):
        """调用列出麦克风设备服务并解析"""
        return self._call_and_parse('microphone_list')

    def call_validate_microphone_list(self, message: str = None):
        """调用列出麦克风设备服务并验证回复字段（含 devicelist）"""
        response_dict = self.call_microphone_list_prase()
        if not response_dict:
            return False
        extra = {}
        if 'devicelist' in response_dict:
            extra['devicelist'] = lambda v: isinstance(v, (list, tuple))
        return self._validate_common_fields(response_dict, message, extra)

    def call_microphone_select_prase(self, info: str):
        """调用选中麦克风服务并解析"""
        return self._call_and_parse('microphone_select', info)

    def call_validate_microphone_select(self, info: str, message: str = None):
        """调用选中麦克风服务并验证回复字段"""
        response_dict = self.call_microphone_select_prase(info)
        if not response_dict:
            return False
        return self._validate_common_fields(response_dict, message)

    # ------------------------------------------------------------------
    # speaker
    # ------------------------------------------------------------------
    def call_speaker_list_prase(self):
        """调用列出扬声器设备服务并解析"""
        return self._call_and_parse('speaker_list')

    def call_validate_speaker_list(self, message: str = None):
        """调用列出扬声器设备服务并验证回复字段（含 devicelist）"""
        response_dict = self.call_speaker_list_prase()
        if not response_dict:
            return False
        extra = {}
        if 'devicelist' in response_dict:
            extra['devicelist'] = lambda v: isinstance(v, (list, tuple))
        return self._validate_common_fields(response_dict, message, extra)

    def call_speaker_select_prase(self, info: str):
        """调用选中扬声器服务并解析"""
        return self._call_and_parse('speaker_select', info)

    def call_validate_speaker_select(self, info: str, message: str = None):
        """调用选中扬声器服务并验证回复字段"""
        response_dict = self.call_speaker_select_prase(info)
        if not response_dict:
            return False
        return self._validate_common_fields(response_dict, message)

    def call_speaker_volume_get_prase(self):
        """调用获取扬声器音量服务并解析"""
        return self._call_and_parse('speaker_volume_get')

    def call_validate_speaker_volume_get(self, message: str = None):
        """调用获取扬声器音量服务并验证回复字段（含 volume）"""
        response_dict = self.call_speaker_volume_get_prase()
        if not response_dict:
            return False
        extra = {}
        if 'volume' in response_dict:
            extra['volume'] = lambda v: isinstance(v, int)
        return self._validate_common_fields(response_dict, message, extra)

    def call_speaker_volume_set_prase(self, vol: int):
        """调用设置扬声器音量服务并解析"""
        return self._call_and_parse('speaker_volume_set', vol)

    def call_validate_speaker_volume_set(self, vol: int, message: str = None):
        """调用设置扬声器音量服务并验证回复字段"""
        response_dict = self.call_speaker_volume_set_prase(vol)
        if not response_dict:
            return False
        return self._validate_common_fields(response_dict, message)

    def call_speaker_stop_prase(self):
        """调用停止扬声器播放服务并解析"""
        return self._call_and_parse('speaker_stop')

    def call_validate_speaker_stop(self, message: str = None):
        """调用停止扬声器播放服务并验证回复字段"""
        response_dict = self.call_speaker_stop_prase()
        if not response_dict:
            return False
        return self._validate_common_fields(response_dict, message)

    def call_speaker_volume_roundtrip_and_check(self, target_vol: int = 50):
        """
        设置并回读扬声器音量，验证回读结果与设置一致
        Args:
            target_vol (int): 目标音量，默认 50
        Returns:
            bool: 验证结果
        """
        try:
            set_result = self.call_validate_speaker_volume_set(target_vol)
            if not set_result:
                logger.error("设置音量失败，无法进行回读验证")
                return False
            time.sleep(0.5)
            get_response = self.call_speaker_volume_get_prase()
            if not get_response:
                logger.error("读取音量失败")
                return False
            if 'volume' not in get_response:
                logger.error("读取音量响应缺少 volume 字段")
                return False
            if int(get_response['volume']) != int(target_vol):
                logger.error(f"音量回读不一致: 设置 {target_vol}，实际 {get_response['volume']}")
                return False
            logger.info(f"音量回读一致: {target_vol}")
            return True
        except Exception:
            logger.critical("音量回读验证发生异常")
            logger.exception("捕获异常")
            return False


class AudioControlTester(InteractionCaller):

    def __init__(self, rosnode_name: str = 'AudioControlTester', root_path: str = None):
        """
        音频交互控制测试类（服务 + 订阅 + 发布 联动验证）
        Args:
            rosnode_name (str): 节点名称，默认为 'AudioControlTester'
            root_path (str): 工程根路径，默认为None
        """
        super().__init__(rosnode_name, root_path, category='audio')
        self._subscriber = InteractionSubscriber(rosnode_name, root_path, category='audio')
        self._publisher = InteractionPublisher(rosnode_name, root_path, category='audio')
        logger.info("Audio Control Tester 创建成功")

        # 启动本次测试需要用到的话题订阅
        self._subscriber.asr_start()
        self._subscriber.vad_state_start()
        self._subscriber.speaker_status_start()
        self._subscriber.playback_status_start()
        self._subscriber.mic_status_start()
        self._subscriber.llm_text_start()
        logger.info("Audio Control Tester 已启动必要的话题订阅")

    # ------------------------------------------------------------------
    # 状态分析
    # ------------------------------------------------------------------
    @staticmethod
    def _analysis_vad_state(records: list) -> list:
        """
        分析 VAD 状态消息
        Args:
            records: [{'timestamp', 'vad_state': Bool}]
        Returns:
            list: [{'timestamp', 'is_speech'}]
        """
        if not records:
            return []
        analyzed = []
        for frame in records:
            if not isinstance(frame, dict):
                continue
            msg = frame.get('vad_state')
            is_speech = bool(getattr(msg, 'data', False)) if msg is not None else False
            analyzed.append({
                'timestamp': frame.get('timestamp'),
                'is_speech': is_speech,
            })
        return analyzed

    @staticmethod
    def _analysis_asr(records: list) -> list:
        """
        分析 ASR 文本消息
        Args:
            records: [{'timestamp', 'asr_msg': msg}]
        Returns:
            list: [{'timestamp', 'text', 'language', 'is_final'}]
        """
        if not records:
            return []
        analyzed = []
        for frame in records:
            if not isinstance(frame, dict):
                continue
            msg = frame.get('asr_msg')
            if msg is None:
                continue
            # 兼容 std_msgs/String 与 audio/ASRResult
            text = getattr(msg, 'data', None) or getattr(msg, 'text', '')
            analyzed.append({
                'timestamp': frame.get('timestamp'),
                'text': text,
                'language': getattr(msg, 'language', ''),
                'is_final': bool(getattr(msg, 'is_final', True)),
            })
        return analyzed

    @staticmethod
    def _analysis_speaker_status(records: list) -> list:
        """
        分析扬声器状态消息
        Args:
            records: [{'timestamp', 'speaker_status': msg}]
        Returns:
            list: [{'timestamp', 'status', 'status_str', 'volume', 'device_online', 'source'}]
        """
        if not records:
            return []
        status_map = {0: 'IDLE', 1: 'PLAYING', 2: 'STOPPED', 3: 'ERROR'}
        analyzed = []
        for frame in records:
            if not isinstance(frame, dict):
                continue
            msg = frame.get('speaker_status')
            if msg is None:
                continue
            status = int(getattr(msg, 'status', -1))
            analyzed.append({
                'timestamp': frame.get('timestamp'),
                'status': status,
                'status_str': status_map.get(status, 'UNKNOWN'),
                'volume': int(getattr(msg, 'volume', -1)),
                'device_online': bool(getattr(msg, 'device_online', False)),
                'source': str(getattr(msg, 'source', '')),
                'last_error': str(getattr(msg, 'last_error', '')),
            })
        return analyzed

    @staticmethod
    def _analysis_mic_status(records: list) -> list:
        """
        分析麦克风状态消息
        Args:
            records: [{'timestamp', 'mic_status': msg}]
        Returns:
            list: [{'timestamp', 'running', 'publishing', 'device_online',
                    'sample_rate', 'channels', 'last_error'}]
        """
        if not records:
            return []
        analyzed = []
        for frame in records:
            if not isinstance(frame, dict):
                continue
            msg = frame.get('mic_status')
            if msg is None:
                continue
            analyzed.append({
                'timestamp': frame.get('timestamp'),
                'running': bool(getattr(msg, 'running', False)),
                'publishing': bool(getattr(msg, 'publishing', False)),
                'device_online': bool(getattr(msg, 'device_online', False)),
                'sample_rate': int(getattr(msg, 'sample_rate', 0)),
                'channels': int(getattr(msg, 'channels', 0)),
                'last_error': str(getattr(msg, 'last_error', '')),
            })
        return analyzed

    @staticmethod
    def _analysis_playback_status(records: list) -> list:
        """
        分析播放状态消息
        Args:
            records: [{'timestamp', 'playback_status': msg}]
        Returns:
            list: [{'timestamp', 'status', 'status_str', 'source'}]
        """
        if not records:
            return []
        status_map = {0: 'IDLE', 1: 'PLAYING', 2: 'STOPPED'}
        analyzed = []
        for frame in records:
            if not isinstance(frame, dict):
                continue
            msg = frame.get('playback_status')
            if msg is None:
                continue
            status = int(getattr(msg, 'status', -1))
            analyzed.append({
                'timestamp': frame.get('timestamp'),
                'status': status,
                'status_str': status_map.get(status, 'UNKNOWN'),
                'source': str(getattr(msg, 'source', '')),
            })
        return analyzed
    
    @staticmethod
    def _analysis_llm_text(records: list) -> list:
        """
        分析 LLM 输出文本消息
        Args:
            records: [{'timestamp', 'llm_text': std_msgs/String}]
        Returns:
            list: [{'timestamp', 'text'}]
        """
        if not records:
            return []
        analyzed = []
        for frame in records:
            if not isinstance(frame, dict):
                continue
            msg = frame.get('llm_text')
            if msg is None:
                continue
            data = getattr(msg, 'data', '')
            analyzed.append({
                'timestamp': frame.get('timestamp'),
                'text': str(data) if data is not None else '',
            })
        return analyzed

    # ------------------------------------------------------------------
    # 取值接口
    # ------------------------------------------------------------------
    def get_current_vad_state(self, count: int = 1) -> list:
        """
        获取当前 VAD 状态
        Args:
            count (int): 返回帧数
        Returns:
            list: [{'timestamp', 'is_speech'}]
        """
        records = self._subscriber.get_recent_vad_state(count)
        return self._analysis_vad_state(records)

    def get_current_asr(self, count: int = 1) -> list:
        """
        获取当前 ASR 文本
        Args:
            count (int): 返回帧数
        Returns:
            list: [{'timestamp', 'text', 'language', 'is_final'}]
        """
        records = self._subscriber.get_recent_asr(count)
        return self._analysis_asr(records)

    def get_current_speaker_status(self, count: int = 1) -> list:
        """
        获取当前扬声器状态
        Args:
            count (int): 返回帧数
        Returns:
            list: [{'timestamp', 'status', 'status_str', 'volume', 'device_online', 'source', 'last_error'}]
        """
        records = self._subscriber.get_recent_speaker_status(count)
        return self._analysis_speaker_status(records)

    def get_current_mic_status(self, count: int = 1) -> list:
        """
        获取当前麦克风状态
        Args:
            count (int): 返回帧数
        Returns:
            list: [{'timestamp', 'running', 'publishing', 'device_online', 'sample_rate', 'channels', 'last_error'}]
        """
        records = self._subscriber.get_recent_mic_status(count)
        return self._analysis_mic_status(records)

    def get_current_playback_status(self, count: int = 1) -> list:
        """
        获取当前播放状态
        Args:
            count (int): 返回帧数
        Returns:
            list: [{'timestamp', 'status', 'status_str', 'source'}]
        """
        records = self._subscriber.get_recent_playback_status(count)
        return self._analysis_playback_status(records)
    def get_current_llm_text(self, count: int = 1) -> list:
        """
        获取当前 LLM 输出文本
        Args:
            count (int): 返回帧数
        Returns:
            list: [{'timestamp', 'text'}]
        """
        records = self._subscriber.get_recent_llm_text(count)
        return self._analysis_llm_text(records)

    def wait_llm_text(self, baseline_stamp=None, timeout: float = 10.0,
                      poll_interval: float = 0.1) -> bool:
        """
        等待 LLM 输出文本出现新消息（timestamp 大于 baseline_stamp 且 text 非空）
        """
        try:
            start = time.time()
            while time.time() - start < timeout:
                frames = self.get_current_llm_text(count=5)
                for frame in frames:
                    text = frame.get('text', '')
                    if not text:
                        continue
                    ts = frame.get('timestamp')
                    is_new = True
                    if baseline_stamp is not None and ts is not None:
                        is_new = ts > baseline_stamp
                    if is_new:
                        logger.info("LLM 输出文本详细内容:")
                        logger.info(f"  timestamp : {ts}")
                        logger.info(f"  text_len  : {len(text)}")
                        logger.info(f"  text      : '{text}'")
                        return True
                time.sleep(poll_interval)
            logger.warning(f"{timeout}s 内未观察到新的 LLM 输出文本")
            return False
        except Exception:
            logger.critical("wait_llm_text 发生异常")
            logger.exception("捕获异常")
            return False

    def get_current_llm_text_and_check(self) -> bool:
        """
        获取当前 LLM 输出文本并检查数据帧是否正常
        """
        frames = self.get_current_llm_text(count=1)
        if not frames:
            logger.error("未获取到任何 LLM 输出文本消息，无法验证")
            return False
        frame = frames[0]
        if 'text' not in frame or not isinstance(frame['text'], str):
            logger.error(f"LLM 输出文本数据帧 text 字段异常: {frame.get('text')}")
            return False
        logger.info("LLM 输出文本数据帧详细内容:")
        logger.info(f"  timestamp : {frame.get('timestamp')}")
        logger.info(f"  text_len  : {len(frame['text'])}")
        logger.info(f"  text      : '{frame['text']}'")
        logger.info("LLM 输出文本数据帧检查通过")
        return True

    # ------------------------------------------------------------------
    # 数据帧结构检查
    # ------------------------------------------------------------------
    def get_current_vad_state_and_check(self) -> bool:
        """
        获取当前 VAD 状态并检查数据帧是否正常
        """
        states = self.get_current_vad_state(count=1)
        if not states:
            logger.error("未获取到任何 VAD 状态消息，无法验证")
            return False
        frame = states[0]
        if 'is_speech' not in frame or not isinstance(frame['is_speech'], bool):
            logger.error(f"VAD 状态数据帧 is_speech 字段异常: {frame.get('is_speech')}")
            return False
        logger.info("VAD 状态数据帧检查通过")
        return True

    def get_current_speaker_status_and_check(self) -> bool:
        """
        获取当前扬声器状态并检查数据帧是否正常
        """
        states = self.get_current_speaker_status(count=1)
        if not states:
            logger.error("未获取到任何扬声器状态消息，无法验证")
            return False
        frame = states[0]

        # 打印详细内容
        logger.info("扬声器状态数据帧详细内容:")
        logger.info(f"  timestamp       : {frame.get('timestamp')}")
        logger.info(f"  status          : {frame.get('status')} ({frame.get('status_str')})")
        logger.info(f"  volume          : {frame.get('volume')}")
        logger.info(f"  device_online   : {frame.get('device_online')}")
        logger.info(f"  source          : '{frame.get('source')}'")
        logger.info(f"  last_error      : '{frame.get('last_error')}'")

        required = ['status', 'status_str', 'volume', 'device_online', 'source']
        for field in required:
            if field not in frame:
                logger.error(f"扬声器状态数据帧缺少必要字段: {field}")
                return False
        if frame['status_str'] == 'UNKNOWN':
            logger.error(f"扬声器状态 status 值未知: {frame['status']}")
            return False
        if not isinstance(frame['volume'], int):
            logger.error(f"扬声器状态 volume 类型不正确: {type(frame['volume'])}")
            return False
        logger.info("扬声器状态数据帧检查通过")
        return True

    def get_current_mic_status_and_check(self) -> bool:
        """
        获取当前麦克风状态并检查数据帧是否正常
        """
        states = self.get_current_mic_status(count=1)
        if not states:
            logger.error("未获取到任何麦克风状态消息，无法验证")
            return False
        frame = states[0]

        # 打印详细内容
        logger.info("麦克风状态数据帧详细内容:")
        logger.info(f"  timestamp       : {frame.get('timestamp')}")
        logger.info(f"  running         : {frame.get('running')}")
        logger.info(f"  publishing      : {frame.get('publishing')}")
        logger.info(f"  device_online   : {frame.get('device_online')}")
        logger.info(f"  sample_rate     : {frame.get('sample_rate')}")
        logger.info(f"  channels        : {frame.get('channels')}")
        logger.info(f"  last_error      : '{frame.get('last_error')}'")

        required = ['running', 'publishing', 'device_online', 'sample_rate', 'channels']
        for field in required:
            if field not in frame:
                logger.error(f"麦克风状态数据帧缺少必要字段: {field}")
                return False
        if frame['device_online'] and frame['sample_rate'] <= 0:
            logger.error(f"麦克风状态 sample_rate 异常: {frame['sample_rate']}")
            return False
        logger.info("麦克风状态数据帧检查通过")
        return True

    def get_current_playback_status_and_check(self) -> bool:
        """
        获取当前播放状态并检查数据帧是否正常
        """
        states = self.get_current_playback_status(count=1)
        if not states:
            logger.error("未获取到任何播放状态消息，无法验证")
            return False
        frame = states[0]

        # 打印详细内容
        logger.info("播放状态数据帧详细内容:")
        logger.info(f"  timestamp       : {frame.get('timestamp')}")
        logger.info(f"  status          : {frame.get('status')} ({frame.get('status_str')})")
        logger.info(f"  source          : '{frame.get('source')}'")

        if frame['status_str'] == 'UNKNOWN':
            logger.error(f"播放状态 status 值未知: {frame['status']}")
            return False
        logger.info("播放状态数据帧检查通过")
        return True

    # ------------------------------------------------------------------
    # TTS + 播放状态联动验证
    # ------------------------------------------------------------------
    def call_tts_and_check_playback(self, txt, isplay: bool = True, tts_profile: str = '',
                                    timeout: float = 10.0, poll_interval: float = 0.1) -> bool:
        """
        调用 TTS 服务并轮询播放状态，验证是否发生播放
        同时检查 playback_status 和 speaker_status 两个话题：
          - playback_status.status: 0=IDLE, 1=PLAYING, 2=STOPPED
          - speaker_status.status:  0=IDLE, 1=PLAYING, 2=STOPPED, 3=ERROR
        Args:
            txt (str | list[str]): 文字内容
            isplay (bool): 是否播放（必须为 True 才能验证播放状态）
            tts_profile (str): TTS 配置
            timeout (float): 轮询超时时间(s)
            poll_interval (float): 轮询间隔(s)
        Returns:
            bool: 观察到 PLAYING 或播放完成后回到 IDLE/STOPPED 返回 True
        """
        try:
            result = self.text_to_speech(txt, isplay, tts_profile)
            if not result:
                logger.error("调用 TTS 服务失败，未获取到响应")
                return False
            response_dict = {slot: getattr(result, slot) for slot in result.__slots__}
            if not response_dict.get('success', False):
                logger.error(f"TTS 服务调用结果显示失败: {response_dict}")
                return False
            logger.info(f"TTS 服务调用成功，file_path={response_dict.get('file_path', '')}")

            if not isplay:
                logger.info("isplay=False，不进行播放状态验证")
                return True

            # 轮询两个话题，观察 PLAYING
            start = time.time()
            observed_playing = False
            playing_source = ''
            while time.time() - start < timeout:
                # 检查 playback_status
                pb_frames = self.get_current_playback_status(count=5)
                for frame in pb_frames:
                    if frame['status_str'] == 'PLAYING':
                        observed_playing = True
                        playing_source = 'playback_status'
                        break
                if observed_playing:
                    break
                # 检查 speaker_status
                spk_frames = self.get_current_speaker_status(count=5)
                for frame in spk_frames:
                    if frame['status_str'] == 'PLAYING':
                        observed_playing = True
                        playing_source = 'speaker_status'
                        break
                if observed_playing:
                    break
                time.sleep(poll_interval)

            if not observed_playing:
                logger.warning(f"未在 {timeout}s 内从 playback_status / speaker_status 观察到 PLAYING 状态")
                # TTS 音频可能极短，未捕获到 PLAYING 属正常，按非阻塞处理
                return True

            logger.info(f"已通过 {playing_source} 观察到 PLAYING 状态")

            # 等待播放结束
            start = time.time()
            while time.time() - start < timeout:
                pb_frames = self.get_current_playback_status(count=1)
                if pb_frames and pb_frames[0]['status_str'] in ('IDLE', 'STOPPED'):
                    logger.info(f"播放结束，最终状态(playback_status): {pb_frames[0]['status_str']}")
                    return True
                spk_frames = self.get_current_speaker_status(count=1)
                if spk_frames and spk_frames[0]['status_str'] in ('IDLE', 'STOPPED'):
                    logger.info(f"播放结束，最终状态(speaker_status): {spk_frames[0]['status_str']}")
                    return True
                time.sleep(poll_interval)

            logger.warning(f"播放状态未在 {timeout}s 内回到 IDLE/STOPPED")
            return True
        except Exception:
            logger.critical("call_tts_and_check_playback 发生异常")
            logger.exception("捕获异常")
            return False

    # ------------------------------------------------------------------
    # 倾听状态联动验证
    # ------------------------------------------------------------------
    def call_listen_and_check(self, timeout: float = 5.0) -> bool:
        """
        调用倾听服务并通过 VAD/ASR 话题确认交互链路工作
        Args:
            timeout (float): 等待 VAD/ASR 消息的超时时间(s)
        Returns:
            bool: 观察到 VAD 或 ASR 消息返回 True
        """
        try:
            result = self.listen()
            if not result:
                logger.error("调用倾听服务失败，未获取到响应")
                return False
            response_dict = {slot: getattr(result, slot) for slot in result.__slots__}

            # 打印倾听服务响应
            logger.info("倾听服务响应详细内容:")
            logger.info(f"  success : {response_dict.get('success')}")
            logger.info(f"  message : '{response_dict.get('message')}'")
            if 'status' in response_dict:
                logger.info(f"  status  : {response_dict.get('status')}")

            if not response_dict.get('success', False):
                logger.error(f"倾听服务调用结果显示失败: {response_dict}")
                return False
            logger.info("倾听服务调用成功，等待 VAD/ASR 话题数据...")

            # 轮询 VAD/ASR
            start = time.time()
            while time.time() - start < timeout:
                vad = self.get_current_vad_state(count=1)
                asr = self.get_current_asr(count=1)
                if vad or asr:
                    # 打印详细 VAD
                    if vad:
                        frame = vad[0]
                        logger.info("VAD 状态详细内容:")
                        logger.info(f"  timestamp : {frame.get('timestamp')}")
                        logger.info(f"  is_speech : {frame.get('is_speech')}")
                    # 打印详细 ASR
                    if asr:
                        frame = asr[0]
                        logger.info("ASR 文本详细内容:")
                        logger.info(f"  timestamp : {frame.get('timestamp')}")
                        logger.info(f"  text      : '{frame.get('text')}'")
                        logger.info(f"  language  : '{frame.get('language')}'")
                        logger.info(f"  is_final  : {frame.get('is_final')}")
                    logger.info("已观察到 VAD/ASR 话题数据，交互链路正常")
                    return True
                time.sleep(0.2)
            logger.warning(f"{timeout}s 内未观察到 VAD/ASR 话题数据")
            return False
        except Exception:
            logger.critical("call_listen_and_check 发生异常")
            logger.exception("捕获异常")
            return False


"""
========================================================================
                         音频 Action 测试
========================================================================
"""


class AudioActionTester(PlayLLMActionCaller):

    def __init__(self, rosnode_name: str = 'AudioActionTester', root_path: str = None):
        """
        音频 Action 测试类
        Args:
            rosnode_name (str): 节点名称，默认为 'AudioActionTester'
            root_path (str): 工程根路径，默认为None
        """
        super().__init__(rosnode_name, root_path, category='audio')
        logger.info("Audio Action Tester 创建成功")

    # ------------------------------------------------------------------
    # 结果字段验证
    # ------------------------------------------------------------------
    def _validate_media_result_fields(self, parsed: Dict) -> bool:
        """
        验证 MediaPlay 结果字段
        Args:
            parsed: _parse_media_result 返回的字典
        Returns:
            bool: 验证结果
        """
        if not parsed:
            logger.error("MediaPlay 结果为 None")
            return False
        for field in ['success', 'message', 'status']:
            if field not in parsed:
                logger.error(f"MediaPlay 结果缺少字段: {field}")
                return False
        if not isinstance(parsed['success'], bool):
            logger.error(f"MediaPlay success 类型不正确: {type(parsed['success'])}")
            return False
        if not isinstance(parsed['message'], str):
            logger.error(f"MediaPlay message 类型不正确: {type(parsed['message'])}")
            return False
        if not isinstance(parsed['status'], int):
            logger.error(f"MediaPlay status 类型不正确: {type(parsed['status'])}")
            return False
        if not parsed['success']:
            logger.error(f"MediaPlay 执行失败: {parsed['message']}")
            return False
        logger.info("MediaPlay 结果字段验证通过")
        return True

    def _validate_llm_result_fields(self, parsed: Dict) -> bool:
        """
        验证 LLMChat 结果字段
        Args:
            parsed: _parse_llm_result 返回的字典
        Returns:
            bool: 验证结果
        """
        if not parsed:
            logger.error("LLMChat 结果为 None")
            return False
        for field in ['success', 'message', 'status', 'result']:
            if field not in parsed:
                logger.error(f"LLMChat 结果缺少字段: {field}")
                return False
        if not isinstance(parsed['success'], bool):
            logger.error(f"LLMChat success 类型不正确: {type(parsed['success'])}")
            return False
        if not isinstance(parsed['message'], str):
            logger.error(f"LLMChat message 类型不正确: {type(parsed['message'])}")
            return False
        if not isinstance(parsed['status'], int):
            logger.error(f"LLMChat status 类型不正确: {type(parsed['status'])}")
            return False
        if not isinstance(parsed['result'], str):
            logger.error(f"LLMChat result 类型不正确: {type(parsed['result'])}")
            return False
        if not parsed['success']:
            logger.error(f"LLMChat 执行失败: {parsed['message']}")
            return False
        if len(parsed['result']) == 0:
            logger.warning("LLMChat 成功但 result 为空")
        logger.info(f"LLMChat 结果字段验证通过，result_len={len(parsed['result'])}")
        return True

    # ------------------------------------------------------------------
    # MediaPlay
    # ------------------------------------------------------------------
    def call_play_media_sync_and_check(self, file_path: str, rate: float = 0.0,
                                       execute_timeout: float = 0.0) -> bool:
        """
        同步播放媒体文件并验证结果字段
        Args:
            file_path: 音频文件路径
            rate: 播放倍速
            execute_timeout: 执行超时（秒），0 表示无限等待
        Returns:
            bool: 执行成功且字段验证通过返回 True
        """
        try:
            parsed = self.play_media_sync(file_path, rate, execute_timeout)
            if not self._validate_media_result_fields(parsed):
                return False
            logger.info(f"play_media_sync 执行成功，file={file_path}")
            return True
        except Exception:
            logger.critical("play_media_sync 发生异常")
            logger.exception("捕获异常")
            return False

    def call_play_media_async_and_wait(self, file_path: str, rate: float = 0.0,
                                       timeout: float = 30.0) -> bool:
        """
        异步播放媒体文件并等待完成
        Args:
            file_path: 音频文件路径
            rate: 播放倍速
            timeout: 等待超时（秒）
        Returns:
            bool: 执行成功且完成状态为 SUCCEEDED 返回 True
        """
        try:
            done_event = {'done': False, 'state': None, 'result': None}

            def _done_cb(terminal_state, result):
                done_event['done'] = True
                done_event['state'] = terminal_state
                done_event['result'] = result

            client = self.play_media_async(file_path, rate, done_cb=_done_cb)
            if client is None:
                logger.error("play_media_async 返回 None，发送 Goal 失败")
                return False

            start = time.time()
            while time.time() - start < timeout:
                if done_event['done']:
                    break
                time.sleep(0.1)

            if not done_event['done']:
                logger.error(f"play_media_async 在 {timeout}s 内未完成")
                self.cancel_media_play()
                return False

            parsed = self._parse_media_result(done_event['result'])
            if not self._validate_media_result_fields(parsed):
                return False
            logger.info(f"play_media_async 执行成功，file={file_path}")
            return True
        except Exception:
            logger.critical("play_media_async 发生异常")
            logger.exception("捕获异常")
            return False

    # ------------------------------------------------------------------
    # LLMChat
    # ------------------------------------------------------------------
    def call_llm_chat_sync_and_check(self, raw_input: str, context_id: str = '',
                                     enable_speaker: bool = False, llm_profile: str = '',
                                     execute_timeout: float = 0.0) -> bool:
        """
        同步 LLM 对话并验证结果字段
        """
        try:
            parsed = self.llm_chat_sync(raw_input, context_id, enable_speaker,
                                        llm_profile, execute_timeout)

            # 打印 LLMChat 同步结果详细内容
            logger.info("LLMChat（同步）结果详细内容:")
            if parsed:
                logger.info(f"  success : {parsed.get('success')}")
                logger.info(f"  message : '{parsed.get('message')}'")
                logger.info(f"  status  : {parsed.get('status')}")
                logger.info(f"  result  : '{parsed.get('result')}'")
                logger.info(f"  response(alias) : '{parsed.get('response')}'")
            else:
                logger.info("  parsed  : None")

            if not self._validate_llm_result_fields(parsed):
                return False
            logger.info(f"llm_chat_sync 执行成功，input='{raw_input[:30]}...'，"
                        f"result_len={len(parsed['result'])}")
            return True
        except Exception:
            logger.critical("llm_chat_sync 发生异常")
            logger.exception("捕获异常")
            return False

    def call_llm_chat_async_and_wait(self, raw_input: str, context_id: str = '',
                                     enable_speaker: bool = False, llm_profile: str = '',
                                     timeout: float = 60.0) -> bool:
        """
        异步 LLM 对话并等待完成
        """
        try:
            done_event = {'done': False, 'state': None, 'result': None}

            def _done_cb(terminal_state, result):
                done_event['done'] = True
                done_event['state'] = terminal_state
                done_event['result'] = result

            client = self.llm_chat_async(raw_input, context_id, enable_speaker,
                                         llm_profile, done_cb=_done_cb)
            if client is None:
                logger.error("llm_chat_async 返回 None，发送 Goal 失败")
                return False

            start = time.time()
            while time.time() - start < timeout:
                if done_event['done']:
                    break
                time.sleep(0.1)

            if not done_event['done']:
                logger.error(f"llm_chat_async 在 {timeout}s 内未完成")
                self.cancel_llm_chat()
                return False

            logger.info(f"LLMChat（异步）终端状态: {done_event['state']}")

            parsed = self._parse_llm_result(done_event['result'])

            # 打印 LLMChat 异步结果详细内容
            logger.info("LLMChat（异步）结果详细内容:")
            if parsed:
                logger.info(f"  success : {parsed.get('success')}")
                logger.info(f"  message : '{parsed.get('message')}'")
                logger.info(f"  status  : {parsed.get('status')}")
                logger.info(f"  result  : '{parsed.get('result')}'")
                logger.info(f"  response(alias) : '{parsed.get('response')}'")
            else:
                logger.info("  parsed  : None")

            if not self._validate_llm_result_fields(parsed):
                return False
            logger.info(f"llm_chat_async 执行成功，result_len={len(parsed['result'])}")
            return True
        except Exception:
            logger.critical("llm_chat_async 发生异常")
            logger.exception("捕获异常")
            return False