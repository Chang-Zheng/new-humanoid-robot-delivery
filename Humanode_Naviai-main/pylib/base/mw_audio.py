# --*--utf8--*--
from collections import deque
import rospy
import rosservice
from loguru import logger
from pylib.common import ROSServiceCaller
from pylib.common import ROSTopicSubscriber
from pylib.common import ROSTopicPublisher
from pylib.common import ROSActionClient

import actionlib
from typing import Optional, Dict, Callable

from audio.msg import (MediaPlayAction, MediaPlayGoal, MediaPlayFeedback, MediaPlayResult,
                       LLMChatAction, LLMChatGoal, LLMChatFeedback, LLMChatResult, AudioData,
                       StreamTTSCommand)


"""
智能交互服务调用器
"""
class InteractionCaller(ROSServiceCaller):
    def __init__(self, rosnode_name: str = 'InteractionServiceCaller', root_path: str = None, category: str = 'audio'):
        """
        智能交互服务调用器初始化
        Args:
            rosnode_name (str): 节点名称，默认为 'InteractionServiceCaller'
            root_path (str): 工程根路径，默认为False
            category (str): 服务的模块
        """
        super().__init__(rosnode_name)
        logger.info("InteractionServiceCaller 初始化完成")

    def llm_chat(self, txt: str, context: bool, save: bool, context_id: str):
        """
        LLM对话
        Args:
            txt (str): 对话的内容
            context (bool): 是否使用上下文
            save (bool): 是否保存对话内容
            context_id (str): 上下文ID
        Return: 服务响应信息，失败返回 False
        """
        service_name = '/zj_humanoid/audio/LLM_chat'
        request = {
            'raw_input': txt,
            'enable_context': context,
            'enable_save': save,
            'context_id': context_id
        }
        return self._common_caller(service_name, request)

    def listen(self):
        """
        机器人开始倾听
        Return: 服务响应信息，失败返回 False
        """
        service_name = '/zj_humanoid/audio/listen'
        return self._common_caller(service_name, None)

    def text_to_speech(self, txt, isplay: bool = False, tts_profile: str = ""):
        """
        文字转换成语音
        Args:
            txt (str | list[str]): 文字内容，字符串或字符串列表（对应 srv 的 string[] text）
            isplay (bool): 是否播放语音，默认不播放
            tts_profile (str): TTS 配置，默认空
        Return: 服务响应信息（含 file_path），失败返回 False
        """
        service_name = '/zj_humanoid/audio/tts_service'
        texts = [txt] if isinstance(txt, str) else list(txt)
        request = {
            'text': texts,
            'isPlay': isplay,
            'tts_profile': tts_profile,
        }
        return self._common_caller(service_name, request)

    def tts(self, texts, is_play: bool = False, tts_profile: str = ""):
        """
        text_to_speech 的别名，参数名与 audio/TTS.srv 对齐
        Args:
            texts (str | list[str]): 文字内容
            is_play (bool): 是否播放
            tts_profile (str): TTS 配置
        Return: 服务响应信息，失败返回 False
        """
        return self.text_to_speech(texts, is_play, tts_profile)

    def tts_cleanup(self):
        """
        清理tts缓存
        Return: 服务响应信息，失败返回 False
        """
        service_name = '/zj_humanoid/audio/tts_cleanup'
        return self._common_caller(service_name, None)

    def tts_sessions(self):
        """
        获取tts缓存列表
        Return: 服务响应信息，失败返回 False
        """
        service_name = '/zj_humanoid/audio/tts_sessions'
        return self._common_caller(service_name, None)

    def tts_stop(self):
        """
        停止tts播放
        Return: 服务响应信息，失败返回 False
        """
        service_name = '/zj_humanoid/audio/tts_stop'
        return self._common_caller(service_name, None)

    def version(self):
        """
        查看语音模块版本
        Return: 服务响应信息，失败返回 False
        """
        service_name = '/zj_humanoid/audio/version'
        return self._common_caller(service_name, None)

    def media_play(self, file_path: str):
        """
        播放音频文件
        Args:
            file_path (str): 音频文件路径
        Return: 服务响应信息，失败返回 False
        """
        service_name = '/zj_humanoid/audio/media_play'
        request = {'file_path': file_path}
        return self._common_caller(service_name, request)


"""
音频相关硬件服务调用器
"""
class AudioHardwareCaller(ROSServiceCaller):
    def __init__(self, rosnode_name: str = 'AudioHardwareServiceCaller', root_path: str = None,
                 category: str = 'audio'):
        """
        音频硬件服务调用器初始化
        Args:
            rosnode_name (str): 节点名称，默认为 'AudioHardwareServiceCaller'
            root_path (str): 工程根路径，默认为False
        """
        super().__init__(rosnode_name)
        logger.info("AudioHardwareServiceCaller 初始化完成")

    def microphone_list(self):
        """
        列出麦克风设备
        Return: 服务响应信息（含 devicelist），失败返回 False
        """
        service_name = '/zj_humanoid/audio/microphone/get_devices_list'
        return self._common_caller(service_name, None)

    def microphone_select(self, info: str):
        """
        选中麦克风
        Args:
            info (str): 需要选中的麦克风信息
        Return: 服务响应信息，失败返回 False
        """
        service_name = '/zj_humanoid/audio/microphone/select_device'
        request = {'name': info}
        return self._common_caller(service_name, request)

    def speaker_list(self):
        """
        列出扬声器设备
        Return: 服务响应信息（含 devicelist），失败返回 False
        """
        service_name = '/zj_humanoid/audio/speaker/get_devices_list'
        return self._common_caller(service_name, None)

    def speaker_select(self, info: str):
        """
        选中扬声器
        Args:
            info (str): 选中的扬声器设备信息
        Return: 服务响应信息，失败返回 False
        """
        service_name = '/zj_humanoid/audio/speaker/select_device'
        request = {'name': info}
        return self._common_caller(service_name, request)

    def speaker_volume_get(self):
        """
        获取当前扬声器音量
        Return: 服务响应信息（含 volume），失败返回 False
        """
        service_name = '/zj_humanoid/audio/speaker/get_volume'
        return self._common_caller(service_name, None)

    def speaker_volume_set(self, vol: int):
        """
        设置扬声器音量
        Args:
            vol (int): 设置扬声器音量
        Return: 服务响应信息，失败返回 False
        """
        service_name = '/zj_humanoid/audio/speaker/set_volume'
        request = {'volume': vol}
        return self._common_caller(service_name, request)

    def speaker_stop(self):
        """
        停止扬声器播放
        Return: 服务响应信息，失败返回 False
        """
        service_name = '/zj_humanoid/audio/speaker/stop'
        return self._common_caller(service_name, None)


"""
智能交互话题订阅器
"""
class InteractionSubscriber(ROSTopicSubscriber):
    ASR_TEXT = '/zj_humanoid/audio/asr_text'
    AUDIO_DATA = '/zj_humanoid/audio/audio_data' #1.4.0无该接口
    LISTENING_STATE = '/zj_humanoid/audio/listen_state'
    AUDIO_DATA_RAW = '/zj_humanoid/audio/microphone/audio_data_raw'
    PLAYBACK_STATUS ='/zj_humanoid/audio/speaker/playback_status'
    REF_DATA = '/zj_humanoid/audio/speaker/ref_data'
    VAD_STATE = '/zj_humanoid/audio/vad_state'
    # ---- 新增话题（按现有命名规则推断，实际不符时改常量或调用时传 topic）----
    ASR_RESULT = '/zj_humanoid/audio/asr_result'
    INTENT = '/zj_humanoid/audio/llm/intent'  
    MIC_STATUS = '/zj_humanoid/audio/microphone/status'
    SPEAKER_STATUS = '/zj_humanoid/audio/speaker/status'
    VOICE_POSITION = '/zj_humanoid/audio/voice_position'
    VOICEPRINT_RESULT = '/zj_humanoid/audio/voiceprint_result'
    LLM_TEXT = '/zj_humanoid/audio/llm_text'    
    MAX_CACHE_SIZE = 30

    def __init__(self, rosnode_name='InteractionSubscriber', root_path: str = None, category: str = 'audio'):
        """
        智能交互话题订阅器初始化
        Args:
            rosnode_name (str): 节点名称，默认为 'InteractionSubscriber'
            root_path (str): 工程根路径，默认为None
            category (str): 话题所属的模块
        """
        super().__init__(rosnode_name)
        # ASR文本
        self.asr: deque = deque(maxlen=self.MAX_CACHE_SIZE)
        self.asr_subscriber = None
        # 倾听状态
        self.listen_state: deque = deque(maxlen=self.MAX_CACHE_SIZE)
        self.listening_state_subscriber = None
        # 音频流数据
        self.audio_data: deque = deque(maxlen=self.MAX_CACHE_SIZE)
        self.audio_data_subscriber = None
        #麦克风原始 PCM 音频流
        self.audio_data_raw: deque = deque(maxlen=self.MAX_CACHE_SIZE)
        self.audio_data_raw_subscriber = None
        #播放状态变化通知
        self.playback_status: deque = deque(maxlen=self.MAX_CACHE_SIZE)
        self.playback_status_subscriber = None
        # 扬声器回采参考数据，供 AEC 使用
        self.ref_data: deque = deque(maxlen=self.MAX_CACHE_SIZE)
        self.ref_data_subscriber = None
        # vad状态
        self.vad_state: deque = deque(maxlen=self.MAX_CACHE_SIZE)
        self.vad_state_subscriber = None
        # ---- 新增缓存 ----
        # ASRResult
        self.asr_result: deque = deque(maxlen=self.MAX_CACHE_SIZE)
        self.asr_result_subscriber = None
        # Intent
        self.intent: deque = deque(maxlen=self.MAX_CACHE_SIZE)
        self.intent_subscriber = None
        # MicStatus
        self.mic_status: deque = deque(maxlen=self.MAX_CACHE_SIZE)
        self.mic_status_subscriber = None
        # SpeakerStatus
        self.speaker_status: deque = deque(maxlen=self.MAX_CACHE_SIZE)
        self.speaker_status_subscriber = None
        # VoicePosition
        self.voice_position: deque = deque(maxlen=self.MAX_CACHE_SIZE)
        self.voice_position_subscriber = None
        # LLM 输出文本
        self.llm_text: deque = deque(maxlen=self.MAX_CACHE_SIZE)
        self.llm_text_subscriber = None
        # VoiceprintResult
        self.voiceprint_result: deque = deque(maxlen=self.MAX_CACHE_SIZE)
        self.voiceprint_result_subscriber = None
        logger.info("InteractionSubscriber 初始化完成")

    # ==================== ASR文本 ====================
    def asr_callback(self, msg):
        """
        ASR文本消息回调函数
        Args:
            msg: 字符串消息对象
        """
        try:
            self.asr.append({
                'timestamp': rospy.Time.now(),
                'asr_msg': msg
            })
        except Exception as e:
            logger.error(f"处理ASR文本消息时发生异常: {e}")
            logger.exception("捕获异常")

    def asr_start(self) -> bool:
        """
        开始订阅机器人ASR文本（回调函数形式）
        Returns:
            订阅器对象，失败返回 False
        """
        self.asr_subscriber = self._common_subscriber(self.ASR_TEXT, self.asr_callback)
        if not self.asr_subscriber:
            logger.error("ASR文本订阅器创建失败")
        return self.asr_subscriber

    def asr_stop(self) -> bool:
        """
        停止订阅ASR文本
        Returns:
            bool: 是否成功停止
        """
        try:
            if self.asr_subscriber:
                self.asr_subscriber.unregister()
                self.asr_subscriber = None
                logger.info("已停止订阅ASR文本")
            else:
                logger.warning("ASR文本订阅器不存在，无需停止")
            return True
        except Exception as e:
            logger.error(f"停止ASR文本订阅器时发生异常: {e}")
            logger.exception("捕获异常")
            return False

    def asr_msg_once(self, timeout: float = 5.0):
        """
        单次获取机器人ASR文本消息（阻塞式）
        Args:
            timeout (float): 等待消息的超时时间(s)，默认 5.0
        Returns:
            消息对象，失败返回 False
        """
        return self._common_get_once(self.ASR_TEXT, timeout)

    def get_recent_asr(self, count: int = 10) -> list:
        """
        获取最近的ASR文本消息
        Args:
            count (int): 获取最近多少条记录，默认 10 条
        Returns:
            最近获取的消息记录列表
        """
        return list(self.asr)[-count:] if self.asr else []

    # ==================== 倾听状态 ====================
    def listen_state_callback(self, msg):
        """
        倾听状态消息回调函数
        Args:
            msg: 字符串消息对象
        """
        try:
            self.listen_state.append({
                'timestamp': rospy.Time.now(),
                'listen_state': msg
            })
        except Exception as e:
            logger.error(f"处理倾听状态消息时发生异常: {e}")
            logger.exception("捕获异常")

    def listen_state_start(self) -> bool:
        """
        开始订阅机器人倾听状态（回调函数形式）
        Returns:
            订阅器对象，失败返回 False
        """
        self.listening_state_subscriber = self._common_subscriber(self.LISTENING_STATE, self.listen_state_callback)
        if not self.listening_state_subscriber:
            logger.error("倾听状态订阅器创建失败")
        return self.listening_state_subscriber

    def listen_state_stop(self) -> bool:
        """
        停止订阅倾听状态
        Returns:
            bool: 是否成功停止
        """
        try:
            if self.listening_state_subscriber:
                self.listening_state_subscriber.unregister()
                self.listening_state_subscriber = None
                logger.info("已停止订阅倾听状态")
            else:
                logger.warning("倾听状态订阅器不存在，无需停止")
            return True
        except Exception as e:
            logger.error(f"停止倾听状态订阅器时发生异常: {e}")
            logger.exception("捕获异常")
            return False

    def listen_state_msg_once(self, timeout: float = 5.0):
        """
        单次获取机器人倾听状态消息（阻塞式）
        Args:
            timeout (float): 等待消息的超时时间(s)，默认 5.0
        Returns:
            消息对象，失败返回 False
        """
        return self._common_get_once(self.LISTENING_STATE, timeout)

    def get_recent_listen_state(self, count: int = 10) -> list:
        """
        获取最近的倾听状态消息
        Args:
            count (int): 获取最近多少条记录，默认 10 条
        Returns:
            最近获取的消息记录列表
        """
        return list(self.listen_state)[-count:] if self.listen_state else []

    # ==================== 音频数据 ====================
    def audio_data_callback(self, msg):
        """
        音频数据消息回调函数
        Args:
            msg: 字符串消息对象
        """
        try:
            self.audio_data.append({
                'timestamp': rospy.Time.now(),
                'audio_data': msg
            })
        except Exception as e:
            logger.error(f"处理音频数据消息时发生异常: {e}")
            logger.exception("捕获异常")

    def audio_data_start(self):
        """
        开始订阅机器人音频数据（回调函数形式）
        Returns:
            订阅器对象，失败返回 False
        """
        self.audio_data_subscriber = self._common_subscriber(self.AUDIO_DATA, self.audio_data_callback)
        if not self.audio_data_subscriber:
            logger.error("音频数据订阅器创建失败")
        return self.audio_data_subscriber

    def audio_data_stop(self) -> bool:
        """
        停止订阅音频数据
        Returns:
            bool: 是否成功停止
        """
        try:
            if self.audio_data_subscriber:
                self.audio_data_subscriber.unregister()
                self.audio_data_subscriber = None
                logger.info("已停止订阅音频数据")
            else:
                logger.warning("音频数据订阅器不存在，无需停止")
            return True
        except Exception as e:
            logger.error(f"停止音频数据订阅器时发生异常: {e}")
            logger.exception("捕获异常")
            return False

    def audio_data_msg_once(self, timeout: float = 5.0):
        """
        单次获取机器人音频数据消息（阻塞式）
        Args:
            timeout (float): 等待消息的超时时间(s)，默认 5.0
        Returns:
            消息对象，失败返回 False
        """
        return self._common_get_once(self.AUDIO_DATA, timeout)

    def get_recent_audio_data(self, count: int = 10) -> list:
        """
        获取最近的音频数据消息
        Args:
            count (int): 获取最近多少条记录，默认 10 条
        Returns:
            最近获取的消息记录列表
        """
        return list(self.audio_data)[-count:] if self.audio_data else []

    # ==================== 原始PCM音频 ====================
    def audio_data_raw_callback(self, msg):
        """
        原始麦克风PCM音频数据消息回调函数
        Args:
            msg: 音频数据消息对象（包含 header, channels, sample_rate, audio_data, is_final）
        """
        try:
            self.audio_data_raw.append({
                'timestamp': rospy.Time.now(),
                'audio_data_raw': msg
            })
        except Exception as e:
            logger.error(f"处理原始音频数据消息时发生异常: {e}")
            logger.exception("捕获异常")

    def audio_data_raw_start(self) -> bool:
        """
        开始订阅机器人原始麦克风PCM音频数据（回调函数形式）
        Returns:
            订阅器对象，失败返回 False
        """
        self.audio_data_raw_subscriber = self._common_subscriber(
            self.AUDIO_DATA_RAW,
            self.audio_data_raw_callback
        )
        if not self.audio_data_raw_subscriber:
            logger.error("原始音频数据订阅器创建失败")
        return self.audio_data_raw_subscriber

    def audio_data_raw_stop(self) -> bool:
        """
        停止订阅原始音频数据
        Returns:
            bool: 是否成功停止
        """
        try:
            if self.audio_data_raw_subscriber:
                self.audio_data_raw_subscriber.unregister()
                self.audio_data_raw_subscriber = None
                logger.info("已停止订阅原始音频数据")
            else:
                logger.warning("原始音频数据订阅器不存在，无需停止")
            return True
        except Exception as e:
            logger.error(f"停止原始音频数据订阅器时发生异常: {e}")
            logger.exception("捕获异常")
            return False

    def audio_data_raw_msg_once(self, timeout: float = 5.0):
        """
        单次获取机器人原始音频数据消息（阻塞式）
        Args:
            timeout (float): 等待消息的超时时间(s)，默认 5.0
        Returns:
            消息对象，失败返回 False
        """
        return self._common_get_once(self.AUDIO_DATA_RAW, timeout)

    def get_recent_audio_data_raw(self, count: int = 10) -> list:
        """
        获取最近的原始音频数据消息
        Args:
            count (int): 获取最近多少条记录，默认 10 条
        Returns:
            最近获取的消息记录列表
        """
        return list(self.audio_data_raw)[-count:] if self.audio_data_raw else []

    # ==================== 播放状态 ====================
    def playback_status_callback(self, msg):
        """
        播放状态消息回调函数
        Args:
            msg: 播放状态消息对象（audio/PlaybackStatus：header, status, source）
        Return:
            status:
                0: IDLE
                1: PLAYING
                2: STOPPED
        """
        try:
            self.playback_status.append({
                'timestamp': rospy.Time.now(),
                'playback_status': msg
            })
        except Exception as e:
            logger.error(f"处理播放状态消息时发生异常: {e}")
            logger.exception("捕获异常")

    def playback_status_start(self) -> bool:
        """
        开始订阅机器人播放状态（回调函数形式）
        Returns:
            订阅器对象，失败返回 False
        """
        self.playback_status_subscriber = self._common_subscriber(
            self.PLAYBACK_STATUS,
            self.playback_status_callback
        )
        if not self.playback_status_subscriber:
            logger.error("播放状态订阅器创建失败")
        return self.playback_status_subscriber

    def playback_status_stop(self) -> bool:
        """
        停止订阅播放状态
        Returns:
            bool: 是否成功停止
        """
        try:
            if self.playback_status_subscriber:
                self.playback_status_subscriber.unregister()
                self.playback_status_subscriber = None
                logger.info("已停止订阅播放状态")
            else:
                logger.warning("播放状态订阅器不存在，无需停止")
            return True
        except Exception as e:
            logger.error(f"停止播放状态订阅器时发生异常: {e}")
            logger.exception("捕获异常")
            return False

    def playback_status_msg_once(self, timeout: float = 5.0):
        """
        单次获取机器人播放状态消息（阻塞式）
        Args:
            timeout (float): 等待消息的超时时间(s)，默认 5.0
        Returns:
            消息对象，失败返回 False
            status:
                0: IDLE
                1: PLAYING
                2: STOPPED
        """
        return self._common_get_once(self.PLAYBACK_STATUS, timeout)

    def get_recent_playback_status(self, count: int = 10) -> list:
        """
        获取最近的播放状态消息
        Args:
            count (int): 获取最近多少条记录，默认 10 条
        Returns:
            最近获取的消息记录列表
            status:
                0: IDLE
                1: PLAYING
                2: STOPPED
        """
        return list(self.playback_status)[-count:] if self.playback_status else []

    # ==================== 扬声器参考数据 ====================
    def ref_data_callback(self, msg):
        """
        扬声器参考音频数据消息回调函数
        Args:
            msg: 参考音频数据消息对象（包含 header, channels, sample_rate, audio_data, is_final）
        """
        try:
            self.ref_data.append({
                'timestamp': rospy.Time.now(),
                'ref_data': msg
            })
        except Exception as e:
            logger.error(f"处理参考音频数据消息时发生异常: {e}")
            logger.exception("捕获异常")

    def ref_data_start(self) -> bool:
        """
        开始订阅机器人扬声器参考音频数据（回调函数形式）
        Returns:
            订阅器对象，失败返回 False
        """
        self.ref_data_subscriber = self._common_subscriber(
            self.REF_DATA,
            self.ref_data_callback
        )
        if not self.ref_data_subscriber:
            logger.error("参考音频数据订阅器创建失败")
        return self.ref_data_subscriber

    def ref_data_stop(self) -> bool:
        """
        停止订阅参考音频数据
        Returns:
            bool: 是否成功停止
        """
        try:
            if self.ref_data_subscriber:
                self.ref_data_subscriber.unregister()
                self.ref_data_subscriber = None
                logger.info("已停止订阅参考音频数据")
            else:
                logger.warning("参考音频数据订阅器不存在，无需停止")
            return True
        except Exception as e:
            logger.error(f"停止参考音频数据订阅器时发生异常: {e}")
            logger.exception("捕获异常")
            return False

    def ref_data_msg_once(self, timeout: float = 5.0):
        """
        单次获取机器人参考音频数据消息（阻塞式）
        Args:
            timeout (float): 等待消息的超时时间(s)，默认 5.0
        Returns:
            消息对象，失败返回 False
        """
        return self._common_get_once(self.REF_DATA, timeout)

    def get_recent_ref_data(self, count: int = 10) -> list:
        """
        获取最近的参考音频数据消息
        Args:
            count (int): 获取最近多少条记录，默认 10 条
        Returns:
            最近获取的消息记录列表
        """
        return list(self.ref_data)[-count:] if self.ref_data else []

    # ==================== VAD状态 ====================
    def vad_state_callback(self, msg):
        """
        VAD状态消息回调函数
        Args:
            msg: std_msgs/Bool 消息对象，包含 data 字段（True/False）
        """
        try:
            self.vad_state.append({
                'timestamp': rospy.Time.now(),
                'vad_state': msg
            })
        except Exception as e:
            logger.error(f"处理VAD状态消息时发生异常: {e}")
            logger.exception("捕获异常")

    def vad_state_start(self) -> bool:
        """
        开始订阅机器人VAD状态（回调函数形式）
        Returns:
            订阅器对象，失败返回 False
        """
        self.vad_state_subscriber = self._common_subscriber(
            self.VAD_STATE,
            self.vad_state_callback
        )
        if not self.vad_state_subscriber:
            logger.error("VAD状态订阅器创建失败")
        return self.vad_state_subscriber

    def vad_state_stop(self) -> bool:
        """
        停止订阅VAD状态
        Returns:
            bool: 是否成功停止
        """
        try:
            if self.vad_state_subscriber:
                self.vad_state_subscriber.unregister()
                self.vad_state_subscriber = None
                logger.info("已停止订阅VAD状态")
            else:
                logger.warning("VAD状态订阅器不存在，无需停止")
            return True
        except Exception as e:
            logger.error(f"停止VAD状态订阅器时发生异常: {e}")
            logger.exception("捕获异常")
            return False

    def vad_state_msg_once(self, timeout: float = 5.0):
        """
        单次获取机器人VAD状态消息（阻塞式）
        Args:
            timeout (float): 等待消息的超时时间(s)，默认 5.0
        Returns:
            消息对象（std_msgs/Bool），失败返回 False
        """
        return self._common_get_once(self.VAD_STATE, timeout)

    def get_recent_vad_state(self, count: int = 10) -> list:
        """
        获取最近的VAD状态消息
        Args:
            count (int): 获取最近多少条记录，默认 10 条
        Returns:
            最近获取的消息记录列表，每个元素为 {'timestamp': ..., 'vad_state': msg}
        """
        return list(self.vad_state)[-count:] if self.vad_state else []

    # ==================== ASRResult（新增） ====================
    def asr_result_callback(self, msg):
        """
        ASRResult消息回调函数
        Args:
            msg: audio/ASRResult（header, session_id, text, lid_lang, language, is_final, source_topic）
        """
        try:
            self.asr_result.append({'timestamp': rospy.Time.now(), 'asr_result': msg})
        except Exception as e:
            logger.error(f"处理ASRResult消息时发生异常: {e}")
            logger.exception("捕获异常")

    def asr_result_start(self, topic: str = None) -> bool:
        """
        开始订阅ASRResult
        Args:
            topic (str): 话题名，默认 self.ASR_RESULT
        Returns:
            订阅器对象，失败返回 False
        """
        self.asr_result_subscriber = self._common_subscriber(
            topic or self.ASR_RESULT, self.asr_result_callback)
        if not self.asr_result_subscriber:
            logger.error("ASRResult订阅器创建失败")
        return self.asr_result_subscriber

    def asr_result_stop(self) -> bool:
        """停止订阅ASRResult"""
        try:
            if self.asr_result_subscriber:
                self.asr_result_subscriber.unregister()
                self.asr_result_subscriber = None
                logger.info("已停止订阅ASRResult")
            else:
                logger.warning("ASRResult订阅器不存在，无需停止")
            return True
        except Exception as e:
            logger.error(f"停止ASRResult订阅器时发生异常: {e}")
            logger.exception("捕获异常")
            return False

    def asr_result_msg_once(self, timeout: float = 5.0, topic: str = None):
        """
        单次获取ASRResult消息（阻塞式）
        Args:
            timeout (float): 等待消息的超时时间(s)，默认 5.0
            topic (str): 话题名，默认 self.ASR_RESULT
        Returns:
            消息对象，失败返回 False
        """
        return self._common_get_once(topic or self.ASR_RESULT, timeout)

    def get_recent_asr_result(self, count: int = 10) -> list:
        """获取最近的ASRResult消息"""
        return list(self.asr_result)[-count:] if self.asr_result else []

    # ==================== Intent（新增） ====================
    def intent_callback(self, msg):
        """
        Intent消息回调函数
        Args:
            msg: audio/Intent（header, intent_type, intent_param）
        """
        try:
            self.intent.append({'timestamp': rospy.Time.now(), 'intent': msg})
        except Exception as e:
            logger.error(f"处理Intent消息时发生异常: {e}")
            logger.exception("捕获异常")

    def intent_start(self, topic: str = None) -> bool:
        """
        开始订阅Intent
        Args:
            topic (str): 话题名，默认 self.INTENT
        Returns:
            订阅器对象，失败返回 False
        """
        self.intent_subscriber = self._common_subscriber(
            topic or self.INTENT, self.intent_callback)
        if not self.intent_subscriber:
            logger.error("Intent订阅器创建失败")
        return self.intent_subscriber

    def intent_stop(self) -> bool:
        """停止订阅Intent"""
        try:
            if self.intent_subscriber:
                self.intent_subscriber.unregister()
                self.intent_subscriber = None
                logger.info("已停止订阅Intent")
            else:
                logger.warning("Intent订阅器不存在，无需停止")
            return True
        except Exception as e:
            logger.error(f"停止Intent订阅器时发生异常: {e}")
            logger.exception("捕获异常")
            return False

    def intent_msg_once(self, timeout: float = 5.0, topic: str = None):
        """
        单次获取Intent消息（阻塞式）
        Args:
            timeout (float): 等待消息的超时时间(s)，默认 5.0
            topic (str): 话题名，默认 self.INTENT
        Returns:
            消息对象，失败返回 False
        """
        return self._common_get_once(topic or self.INTENT, timeout)

    def get_recent_intent(self, count: int = 10) -> list:
        """获取最近的Intent消息"""
        return list(self.intent)[-count:] if self.intent else []

    # ==================== MicStatus（新增） ====================
    def mic_status_callback(self, msg):
        """
        MicStatus消息回调函数
        Args:
            msg: audio/MicStatus（header, running, publishing, device_online,
                 current_device_name, current_unique_id, current_stable_id,
                 sample_rate, channels, publish_rate_hz, frame_count,
                 last_frame_time, last_error）
        """
        try:
            self.mic_status.append({'timestamp': rospy.Time.now(), 'mic_status': msg})
        except Exception as e:
            logger.error(f"处理MicStatus消息时发生异常: {e}")
            logger.exception("捕获异常")

    def mic_status_start(self, topic: str = None) -> bool:
        """
        开始订阅MicStatus
        Args:
            topic (str): 话题名，默认 self.MIC_STATUS
        Returns:
            订阅器对象，失败返回 False
        """
        self.mic_status_subscriber = self._common_subscriber(
            topic or self.MIC_STATUS, self.mic_status_callback)
        if not self.mic_status_subscriber:
            logger.error("MicStatus订阅器创建失败")
        return self.mic_status_subscriber

    def mic_status_stop(self) -> bool:
        """停止订阅MicStatus"""
        try:
            if self.mic_status_subscriber:
                self.mic_status_subscriber.unregister()
                self.mic_status_subscriber = None
                logger.info("已停止订阅MicStatus")
            else:
                logger.warning("MicStatus订阅器不存在，无需停止")
            return True
        except Exception as e:
            logger.error(f"停止MicStatus订阅器时发生异常: {e}")
            logger.exception("捕获异常")
            return False

    def mic_status_msg_once(self, timeout: float = 5.0, topic: str = None):
        """
        单次获取MicStatus消息（阻塞式）
        Args:
            timeout (float): 等待消息的超时时间(s)，默认 5.0
            topic (str): 话题名，默认 self.MIC_STATUS
        Returns:
            消息对象，失败返回 False
        """
        return self._common_get_once(topic or self.MIC_STATUS, timeout)

    def get_recent_mic_status(self, count: int = 10) -> list:
        """获取最近的MicStatus消息"""
        return list(self.mic_status)[-count:] if self.mic_status else []

    # ==================== SpeakerStatus（新增） ====================
    def speaker_status_callback(self, msg):
        """
        SpeakerStatus消息回调函数
        Args:
            msg: audio/SpeakerStatus（header, status, source, device_online,
                 current_device_name, sample_rate, channels, volume,
                 current_file, progress, queue_size, queue_duration_sec,
                 frames_played, last_error）
        Return:
            status:
                0: IDLE
                1: PLAYING
                2: STOPPED
                3: ERROR
        """
        try:
            self.speaker_status.append({'timestamp': rospy.Time.now(), 'speaker_status': msg})
        except Exception as e:
            logger.error(f"处理SpeakerStatus消息时发生异常: {e}")
            logger.exception("捕获异常")

    def speaker_status_start(self, topic: str = None) -> bool:
        """
        开始订阅SpeakerStatus
        Args:
            topic (str): 话题名，默认 self.SPEAKER_STATUS
        Returns:
            订阅器对象，失败返回 False
        """
        self.speaker_status_subscriber = self._common_subscriber(
            topic or self.SPEAKER_STATUS, self.speaker_status_callback)
        if not self.speaker_status_subscriber:
            logger.error("SpeakerStatus订阅器创建失败")
        return self.speaker_status_subscriber

    def speaker_status_stop(self) -> bool:
        """停止订阅SpeakerStatus"""
        try:
            if self.speaker_status_subscriber:
                self.speaker_status_subscriber.unregister()
                self.speaker_status_subscriber = None
                logger.info("已停止订阅SpeakerStatus")
            else:
                logger.warning("SpeakerStatus订阅器不存在，无需停止")
            return True
        except Exception as e:
            logger.error(f"停止SpeakerStatus订阅器时发生异常: {e}")
            logger.exception("捕获异常")
            return False

    def speaker_status_msg_once(self, timeout: float = 5.0, topic: str = None):
        """
        单次获取SpeakerStatus消息（阻塞式）
        Args:
            timeout (float): 等待消息的超时时间(s)，默认 5.0
            topic (str): 话题名，默认 self.SPEAKER_STATUS
        Returns:
            消息对象，失败返回 False
        """
        return self._common_get_once(topic or self.SPEAKER_STATUS, timeout)

    def get_recent_speaker_status(self, count: int = 10) -> list:
        """获取最近的SpeakerStatus消息"""
        return list(self.speaker_status)[-count:] if self.speaker_status else []

    # ==================== VoicePosition（新增） ====================
    def voice_position_callback(self, msg):
        """
        VoicePosition消息回调函数
        Args:
            msg: audio/VoicePosition（header, azimuth_rad, elevation_rad）
        """
        try:
            self.voice_position.append({'timestamp': rospy.Time.now(), 'voice_position': msg})
        except Exception as e:
            logger.error(f"处理VoicePosition消息时发生异常: {e}")
            logger.exception("捕获异常")

    def voice_position_start(self, topic: str = None) -> bool:
        """
        开始订阅VoicePosition
        Args:
            topic (str): 话题名，默认 self.VOICE_POSITION
        Returns:
            订阅器对象，失败返回 False
        """
        self.voice_position_subscriber = self._common_subscriber(
            topic or self.VOICE_POSITION, self.voice_position_callback)
        if not self.voice_position_subscriber:
            logger.error("VoicePosition订阅器创建失败")
        return self.voice_position_subscriber

    def voice_position_stop(self) -> bool:
        """停止订阅VoicePosition"""
        try:
            if self.voice_position_subscriber:
                self.voice_position_subscriber.unregister()
                self.voice_position_subscriber = None
                logger.info("已停止订阅VoicePosition")
            else:
                logger.warning("VoicePosition订阅器不存在，无需停止")
            return True
        except Exception as e:
            logger.error(f"停止VoicePosition订阅器时发生异常: {e}")
            logger.exception("捕获异常")
            return False

    def voice_position_msg_once(self, timeout: float = 5.0, topic: str = None):
        """
        单次获取VoicePosition消息（阻塞式）
        Args:
            timeout (float): 等待消息的超时时间(s)，默认 5.0
            topic (str): 话题名，默认 self.VOICE_POSITION
        Returns:
            消息对象，失败返回 False
        """
        return self._common_get_once(topic or self.VOICE_POSITION, timeout)

    def get_recent_voice_position(self, count: int = 10) -> list:
        """获取最近的VoicePosition消息"""
        return list(self.voice_position)[-count:] if self.voice_position else []

    # ==================== VoiceprintResult（新增） ====================
    def voiceprint_result_callback(self, msg):
        """
        VoiceprintResult消息回调函数
        Args:
            msg: audio/VoiceprintResult（header, recognized, user_id, confidence）
        """
        try:
            self.voiceprint_result.append({'timestamp': rospy.Time.now(), 'voiceprint_result': msg})
        except Exception as e:
            logger.error(f"处理VoiceprintResult消息时发生异常: {e}")
            logger.exception("捕获异常")

    def voiceprint_result_start(self, topic: str = None) -> bool:
        """
        开始订阅VoiceprintResult
        Args:
            topic (str): 话题名，默认 self.VOICEPRINT_RESULT
        Returns:
            订阅器对象，失败返回 False
        """
        self.voiceprint_result_subscriber = self._common_subscriber(
            topic or self.VOICEPRINT_RESULT, self.voiceprint_result_callback)
        if not self.voiceprint_result_subscriber:
            logger.error("VoiceprintResult订阅器创建失败")
        return self.voiceprint_result_subscriber

    def voiceprint_result_stop(self) -> bool:
        """停止订阅VoiceprintResult"""
        try:
            if self.voiceprint_result_subscriber:
                self.voiceprint_result_subscriber.unregister()
                self.voiceprint_result_subscriber = None
                logger.info("已停止订阅VoiceprintResult")
            else:
                logger.warning("VoiceprintResult订阅器不存在，无需停止")
            return True
        except Exception as e:
            logger.error(f"停止VoiceprintResult订阅器时发生异常: {e}")
            logger.exception("捕获异常")
            return False

    def voiceprint_result_msg_once(self, timeout: float = 5.0, topic: str = None):
        """
        单次获取VoiceprintResult消息（阻塞式）
        Args:
            timeout (float): 等待消息的超时时间(s)，默认 5.0
            topic (str): 话题名，默认 self.VOICEPRINT_RESULT
        Returns:
            消息对象，失败返回 False
        """
        return self._common_get_once(topic or self.VOICEPRINT_RESULT, timeout)

    def get_recent_voiceprint_result(self, count: int = 10) -> list:
        """获取最近的VoiceprintResult消息"""
        return list(self.voiceprint_result)[-count:] if self.voiceprint_result else []

    # ==================== LLM 输出文本（新增） ====================
    def llm_text_callback(self, msg):
        """
        LLM 输出文本消息回调函数
        Args:
            msg: std_msgs/String，字段 data: str
        """
        try:
            self.llm_text.append({'timestamp': rospy.Time.now(), 'llm_text': msg})
        except Exception as e:
            logger.error(f"处理LLM输出文本消息时发生异常: {e}")
            logger.exception("捕获异常")

    def llm_text_start(self, topic: str = None) -> bool:
        """
        开始订阅LLM输出文本
        Args:
            topic (str): 话题名，默认 self.LLM_TEXT
        Returns:
            订阅器对象，失败返回 False
        """
        self.llm_text_subscriber = self._common_subscriber(
            topic or self.LLM_TEXT, self.llm_text_callback)
        if not self.llm_text_subscriber:
            logger.error("LLM输出文本订阅器创建失败")
        return self.llm_text_subscriber

    def llm_text_stop(self) -> bool:
        """停止订阅LLM输出文本"""
        try:
            if self.llm_text_subscriber:
                self.llm_text_subscriber.unregister()
                self.llm_text_subscriber = None
                logger.info("已停止订阅LLM输出文本")
            else:
                logger.warning("LLM输出文本订阅器不存在，无需停止")
            return True
        except Exception as e:
            logger.error(f"停止LLM输出文本订阅器时发生异常: {e}")
            logger.exception("捕获异常")
            return False

    def llm_text_msg_once(self, timeout: float = 5.0, topic: str = None):
        """
        单次获取LLM输出文本消息（阻塞式）
        Args:
            timeout (float): 等待消息的超时时间(s)，默认 5.0
            topic (str): 话题名，默认 self.LLM_TEXT
        Returns:
            消息对象，失败返回 False
        """
        return self._common_get_once(topic or self.LLM_TEXT, timeout)

    def get_recent_llm_text(self, count: int = 10) -> list:
        """获取最近的LLM输出文本消息"""
        return list(self.llm_text)[-count:] if self.llm_text else []

"""
智能交互话题发布器
"""
class InteractionPublisher(ROSTopicPublisher):
    STREAM_TTS_COMMAND = '/zj_humanoid/audio/tts/stream_command'

    def __init__(self, rosnode_name='InteractionPublisher', root_path: str = None, category: str = 'audio'):
        """
        智能交互话题发布器初始化
        Args:
            rosnode_name (str): 节点名称，默认为 'InteractionPublisher'
            root_path (str): 工程根路径，默认为None
            category (str): 话题所属的模块
        """
        super().__init__(rosnode_name)
        # 倾听状态切换发布器
        self.listen_topic_name = '/zj_humanoid/audio/listen'
        self.listen_publisher = None

        logger.info("InteractionPublisher初始化完成")

    def listen_publish(self, msg, queue_size: int = None, latch: bool = None) -> bool:
        """
        发布倾听状态
        发布器由基类懒创建，无需手动调用创建方法；
        queue_size / latch 传入时生效，不传则使用基类默认值。
        Args:
            msg: std_msgs/Bool 类型消息对象
            queue_size (int): 队列大小，None 时使用基类默认值
            latch (bool): 是否锁存，None 时使用基类默认值
        Returns:
            bool: 是否发布成功
        """
        return self._common_publish(self.listen_topic_name, msg, queue_size, latch)

    def listen_stop(self) -> bool:
        """
        注销倾听状态发布器，释放资源
        Returns:
            bool: 是否注销成功
        """
        return self.unregister_publisher(self.listen_topic_name)

    def pcm_play(self, audio_data: list, channels: int, sample_rate: int,
                 is_final: bool = False, queue_size: int = None, latch: bool = None) -> bool:
        """
        发布PCM音频数据到扬声器播放（单帧）
        Args:
            audio_data: PCM数据列表（int16 值）
            channels: 声道数（1/2/8 等）
            sample_rate: 采样率（如 16000）
            is_final: 是否为最后一帧（结束标志）
            queue_size: 发布队列大小，None 时使用基类默认值
            latch: 是否锁存，None 时使用基类默认值
        Returns:
            bool: 是否发布成功
        """
        topic = '/zj_humanoid/audio/speaker/pcm_play'
        msg = AudioData()
        msg.header.stamp = rospy.Time.now()
        msg.header.frame_id = 'audio_frame'
        msg.channels = channels
        msg.sample_rate = sample_rate
        msg.audio_data = audio_data
        msg.is_final = is_final
        return self._common_publish(topic, msg, queue_size, latch)

    def pcm_play_msg(self, msg: AudioData, queue_size: int = None, latch: bool = None) -> bool:
        """
        直接发布预构造的 AudioData 消息
        Args:
            msg: AudioData 消息对象
            queue_size: 队列大小，None 时使用基类默认值
            latch: 是否锁存，None 时使用基类默认值
        Returns:
            bool: 是否发布成功
        """
        topic = '/zj_humanoid/audio/speaker/pcm_play'
        return self._common_publish(topic, msg, queue_size, latch)

    def stream_tts_publish(self, session_id: str, op: str, text: str = "",
                           tts_profile: str = "", topic: str = None,
                           queue_size: int = None, latch: bool = None) -> bool:
        """
        发布流式 TTS 命令（audio/StreamTTSCommand）
        Args:
            session_id: 会话 ID
            op:         操作类型（如 start / chunk / end / cancel，按实际协议传）
            text:       文本内容
            tts_profile: TTS 配置
            topic:      话题名，默认 self.STREAM_TTS_COMMAND
            queue_size: 队列大小，None 时使用基类默认值
            latch:      是否锁存，None 时使用基类默认值
        Returns:
            bool: 是否发布成功
        """
        msg = StreamTTSCommand()
        msg.header.stamp = rospy.Time.now()
        msg.header.frame_id = 'tts_stream'
        msg.session_id = session_id
        msg.op = op
        msg.text = text
        msg.tts_profile = tts_profile
        return self._common_publish(topic or self.STREAM_TTS_COMMAND, msg, queue_size, latch)

    def stream_tts_publish_msg(self, msg: StreamTTSCommand, topic: str = None,
                               queue_size: int = None, latch: bool = None) -> bool:
        """
        直接发布预构造的 StreamTTSCommand 消息
        Args:
            msg: StreamTTSCommand 消息对象
            topic: 话题名，默认 self.STREAM_TTS_COMMAND
            queue_size: 队列大小，None 时使用基类默认值
            latch: 是否锁存，None 时使用基类默认值
        Returns:
            bool: 是否发布成功
        """
        return self._common_publish(topic or self.STREAM_TTS_COMMAND, msg, queue_size, latch)

    def stream_tts_stop(self, topic: str = None) -> bool:
        """
        注销流式 TTS 命令发布器
        Args:
            topic: 话题名，默认 self.STREAM_TTS_COMMAND
        Returns:
            bool: 是否注销成功
        """
        return self.unregister_publisher(topic or self.STREAM_TTS_COMMAND)


class PlayLLMActionCaller(ROSActionClient):
    """
    音频播放与LLM对话 Action 客户端
    """
    # Action 服务器名称
    ACTION_MEDIA_PLAY = '/zj_humanoid/audio/media_play'
    ACTION_LLM_CHAT   = '/zj_humanoid/audio/llm/chat'

    # ---------- MediaPlay 结果状态码映射 ----------
    RESULT_CODE_MEDIA_PLAY = {
        0: "PENDING",
        1: "ACTIVE",
        2: "PREEMPTED",
        3: "SUCCEEDED",
        4: "ABORTED",
        5: "REJECTED",
        6: "PREEMPTING",
        7: "RECALLING",
        8: "RECALLED",
        9: "LOST",
    }

    # ---------- LLMChat 结果状态码映射 ----------
    RESULT_CODE_LLM_CHAT = {
        0: "PENDING",
        1: "ACTIVE",
        2: "PREEMPTED",
        3: "SUCCEEDED",
        4: "ABORTED",
        5: "REJECTED",
        6: "PREEMPTING",
        7: "RECALLING",
        8: "RECALLED",
        9: "LOST",
    }

    def __init__(self, rosnode_name: str = 'PlayLLMActionCaller',
                 root_path: str = None, category: str = 'audio'):
        """
        初始化 Audio Action 客户端
        Args:
            rosnode_name: ROS 节点名称
            root_path:    工程根路径（传递至基类）
            category:     模块类别
        """
        super().__init__(rosnode_name)
        logger.info("PlayLLMActionCaller 初始化完成")

    # ==================== 结果解析 ====================
    # 注：若基类 ROSActionClient 已实现 _parse_media_result / _parse_llm_result，
    # 可删除以下两个方法，避免覆盖基类行为。

    @staticmethod
    def _parse_media_result(result) -> Dict:
        """
        解析 MediaPlayResult
        Args:
            result: MediaPlayResult（success: bool, message: str, status: int）
        Returns:
            dict: {'success': bool, 'message': str, 'status': int}
        """
        if result is None:
            return {'success': False, 'message': '无返回结果', 'status': -1}
        return {
            'success': bool(getattr(result, 'success', False)),
            'message': str(getattr(result, 'message', '')),
            'status': int(getattr(result, 'status', -1)),
        }

    @staticmethod
    def _parse_llm_result(result) -> Dict:
        """
        解析 LLMChatResult
        Args:
            result: LLMChatResult（success: bool, message: str, status: int, result: str）
        Returns:
            dict: {'success', 'message', 'status', 'result', 'response'}
                  response 为 result 的别名，兼容旧字段名
        """
        if result is None:
            return {'success': False, 'message': '无返回结果', 'status': -1,
                    'result': '', 'response': ''}
        text = str(getattr(result, 'result', ''))
        return {
            'success': bool(getattr(result, 'success', False)),
            'message': str(getattr(result, 'message', '')),
            'status': int(getattr(result, 'status', -1)),
            'result': text,
            'response': text,
        }

    # ==================== Media Play ====================
    @staticmethod
    def _build_media_goal(file_path: str, rate: float = 0.0) -> MediaPlayGoal:
        """
        构造媒体播放 Goal
        Args:
            file_path: 音频文件路径
            rate:      播放倍速（0.0 表示默认，通常 1.0 为正常速度）
        Returns:
            MediaPlayGoal 消息
        """
        goal = MediaPlayGoal()
        goal.file_path = file_path
        goal.rate = rate
        return goal

    def _media_feedback_cb(self, feedback: MediaPlayFeedback):
        """
        媒体播放反馈回调
        Args:
            feedback: MediaPlayFeedback（progress: float32）
        """
        with self._feedback_lock:
            self._last_feedback = feedback
        progress = getattr(feedback, 'progress', -1.0)
        logger.debug(f"[MediaPlay feedback] progress={progress}%")

    def play_media_sync(self, file_path: str, rate: float = 0.0,
                        execute_timeout: float = 0.0) -> Dict:
        """
        【同步】播放媒体文件，阻塞直到结束
        Args:
            file_path:       音频文件路径
            rate:            播放倍速
            execute_timeout: 执行超时（秒），0 表示无限等待
        Returns:
            解析后的结果字典 {'success', 'message', 'status'}
        """
        goal = self._build_media_goal(file_path, rate)
        terminal_state, result = self._common_action_caller(
            action_name=self.ACTION_MEDIA_PLAY,
            goal=goal,
            description=f"播放媒体: {file_path}",
            execute_timeout=execute_timeout,
            feedback_cb=self._media_feedback_cb,
        )
        parsed = self._parse_media_result(result)
        logger.info(f"[MediaPlay] file={file_path}, success={parsed['success']}, msg={parsed['message']}")
        return parsed

    def play_media_async(self, file_path: str, rate: float = 0.0,
                         done_cb: Optional[Callable] = None,
                         feedback_cb: Optional[Callable] = None) -> Optional[actionlib.SimpleActionClient]:
        """
        【异步】发送媒体播放请求，立即返回
        Args:
            file_path:   音频文件路径
            rate:        播放倍速
            done_cb:     结束回调，签名为 (terminal_state, result) -> None
            feedback_cb: 反馈回调，默认使用 _media_feedback_cb
        Returns:
            SimpleActionClient 实例，失败返回 None
        """
        goal = self._build_media_goal(file_path, rate)
        fb_cb = feedback_cb if feedback_cb else self._media_feedback_cb
        return self.send_goal_async(
            action_name=self.ACTION_MEDIA_PLAY,
            goal=goal,
            done_cb=done_cb,
            feedback_cb=fb_cb,
        )

    def cancel_media_play(self) -> bool:
        """取消当前媒体播放"""
        try:
            self.cancel_goal(self.ACTION_MEDIA_PLAY)
            logger.info("[MediaPlay] 已发送取消请求")
            return True
        except Exception as e:
            logger.error(f"[MediaPlay] 取消失败: {e}")
            return False

    def get_media_play_state(self) -> Optional[int]:
        """获取当前媒体播放 Action 的状态码 (GoalStatus)"""
        return self.get_state(self.ACTION_MEDIA_PLAY)

    def get_media_play_state_str(self) -> str:
        """获取当前媒体播放状态的可读字符串"""
        return self.get_state_str(self.ACTION_MEDIA_PLAY)

    # ==================== LLM Chat ====================
    @staticmethod
    def _build_llm_goal(raw_input: str, context_id: str = "",
                        enable_speaker: bool = False,
                        llm_profile: str = "") -> LLMChatGoal:
        """
        构造 LLM 对话 Goal
        Args:
            raw_input:       用户输入的文本
            context_id:      上下文 ID（用于多轮对话）
            enable_speaker:  是否启用语音播报（TTS）
            llm_profile:     LLM 配置（如模型名称）
        Returns:
            LLMChatGoal 消息
        """
        goal = LLMChatGoal()
        goal.raw_input = raw_input
        goal.context_id = context_id
        goal.enable_speaker = enable_speaker
        goal.llm_profile = llm_profile
        return goal

    def _llm_feedback_cb(self, feedback: LLMChatFeedback):
        """
        LLM 对话反馈回调
        Args:
            feedback: LLMChatFeedback（response: str）
        """
        with self._feedback_lock:
            self._last_feedback = feedback
        # LLMChatFeedback 实际字段为 response（原 partial_response 已修正）
        partial = getattr(feedback, 'response', '')
        if partial:
            logger.debug(f"[LLM feedback] partial: {partial}")

    def llm_chat_sync(self, raw_input: str, context_id: str = "",
                      enable_speaker: bool = False, llm_profile: str = "",
                      execute_timeout: float = 0.0) -> Dict:
        """
        【同步】发送 LLM 对话请求，阻塞直到结束
        Args:
            raw_input:       用户输入文本
            context_id:      上下文 ID（留空则自动生成新会话）
            enable_speaker:  是否播报回复
            llm_profile:     LLM 配置
            execute_timeout: 执行超时（秒），0 表示无限等待
        Returns:
            解析后的结果字典 {'success', 'message', 'status', 'result', 'response'}
        """
        goal = self._build_llm_goal(raw_input, context_id, enable_speaker, llm_profile)
        terminal_state, result = self._common_action_caller(
            action_name=self.ACTION_LLM_CHAT,
            goal=goal,
            description=f"LLM 对话: {raw_input[:30]}...",
            execute_timeout=execute_timeout,
            feedback_cb=self._llm_feedback_cb,
        )
        parsed = self._parse_llm_result(result)
        # LLMChatResult 最终回复字段为 result（response 为兼容别名）
        logger.info(f"[LLMChat] success={parsed['success']}, result_len={len(parsed['result'])}")
        return parsed

    def llm_chat_async(self, raw_input: str, context_id: str = "",
                       enable_speaker: bool = False, llm_profile: str = "",
                       done_cb: Optional[Callable] = None,
                       feedback_cb: Optional[Callable] = None) -> Optional[actionlib.SimpleActionClient]:
        """
        【异步】发送 LLM 对话请求，立即返回
        Args:
            raw_input:       用户输入文本
            context_id:      上下文 ID
            enable_speaker:  是否播报
            llm_profile:     LLM 配置
            done_cb:         结束回调
            feedback_cb:     反馈回调，默认使用 _llm_feedback_cb
        Returns:
            SimpleActionClient 实例，失败返回 None
        """
        goal = self._build_llm_goal(raw_input, context_id, enable_speaker, llm_profile)
        fb_cb = feedback_cb if feedback_cb else self._llm_feedback_cb
        return self.send_goal_async(
            action_name=self.ACTION_LLM_CHAT,
            goal=goal,
            done_cb=done_cb,
            feedback_cb=fb_cb,
        )

    def cancel_llm_chat(self) -> bool:
        """取消当前 LLM 对话"""
        try:
            self.cancel_goal(self.ACTION_LLM_CHAT)
            logger.info("[LLMChat] 已发送取消请求")
            return True
        except Exception as e:
            logger.error(f"[LLMChat] 取消失败: {e}")
            return False

    def get_llm_chat_state(self) -> Optional[int]:
        """获取当前 LLM 对话 Action 的状态码 (GoalStatus)"""
        return self.get_state(self.ACTION_LLM_CHAT)

    def get_llm_chat_state_str(self) -> str:
        """获取当前 LLM 对话状态的可读字符串"""
        return self.get_state_str(self.ACTION_LLM_CHAT)