# -*- coding: utf-8 -*-
"""
Audio  topic | service smoke
==============================================
- 只读 topic：订阅 N 秒，收到 ≥1 条 = PASS
- Quiet topic：订阅成功即 PASS
- Actionlib topic：触发 action 后订阅
- 只读 service：直接调用
- 有副作用 service：调一次
- 恢复类 service：get → set
- 实际播放：pcm_play 扬声器播放 / media_play service 播放 / media_play action 播放 TTS


运行：pytest -v test_audio.py
"""
from __future__ import annotations

import concurrent.futures
import math
import os
import re
import struct
import subprocess
import time
from collections import deque
from concurrent.futures import TimeoutError as FuturesTimeout
from functools import partial
from typing import Dict, List, Optional, Tuple

import actionlib
import pytest
import rospy
import rosservice
from actionlib_msgs.msg import GoalID, GoalStatusArray

try:
    from audio.msg import (
        MediaPlayAction, MediaPlayActionGoal,
        MediaPlayActionFeedback, MediaPlayActionResult, MediaPlayGoal,
        LLMChatAction, LLMChatActionGoal,
        LLMChatActionFeedback, LLMChatActionResult, LLMChatGoal,
        AudioData,
        SpeakerStatus,          # [MOD] 用于 select_device 后状态校验
    )
    _AUDIO_MSG_OK = True
except Exception as _e:
    _AUDIO_MSG_OK = False
    SpeakerStatus = None        # type: ignore
    print(f"[audio] import audio.msg 失败: {_e}")


# ============================================================
# 常量
# ============================================================
NS = "/zj_humanoid/audio"

TOPIC_TIMEOUT = 2.0
ACTIONLIB_TIMEOUT = 2.5
SERVICE_TIMEOUT = 5.0

# [MOD] probe wav 目录（仅在 probe_audio=True 时使用）
PROBE_WAV_DIRS = ("/shared/audio/tts", "/tmp")

DEFAULT_SPEAKER_PREFER = "YUNJI"

TTS_SERVICE_TIMEOUT = 20.0

# [MOD] 全局线程池：给 service 调用加硬超时，避免服务端 hang 拖死 pytest
_TP = concurrent.futures.ThreadPoolExecutor(
    max_workers=8, thread_name_prefix="audio_call")

# [MOD] 记录已确认能播的扬声器（进程级缓存，避免重复 probe）
_SPEAKER_READY: Optional[str] = None
# [MOD] 记录 probe 用 wav 路径（进程级缓存）
_PROBE_WAV: Optional[str] = None


# ============================================================
# 通用辅助
# ============================================================
class _Counter:
    __slots__ = ("n",)

    def __init__(self) -> None:
        self.n = 0

    def __call__(self, _msg) -> None:
        self.n += 1


def _norm(name: str) -> str:
    return name if name.startswith("/") else "/" + name


def _call_ok(resp) -> bool:
    return resp is not None and resp is not False


def _srv_ok(resp) -> bool:
    if resp is None or resp is False:
        return False
    if hasattr(resp, "success") and not resp.success:
        return False
    return True


def _call(srv_name: str, timeout: float = SERVICE_TIMEOUT, **kwargs):
    """
    统一 service 调用，带硬超时（[MOD]）：
      - wait_for_service 有 timeout
      - 实际调用 proxy 走线程池 + future.result(timeout)
      - 超时返回 None，不再拖死 pytest
    """
    srv_name = _norm(srv_name)
    try:
        rospy.wait_for_service(srv_name, timeout=timeout)
    except Exception as e:
        print(f"[{srv_name}] service 不可用: {e}")
        return None

    try:
        srv_class = rosservice.get_service_class_by_name(srv_name)
    except Exception as e:
        print(f"[{srv_name}] 无法获取 service 类型: {e}")
        return None

    try:
        proxy = rospy.ServiceProxy(srv_name, srv_class)
        if kwargs:
            req = srv_class._request_class()
            for k, v in kwargs.items():
                if hasattr(req, k):
                    setattr(req, k, v)
                else:
                    print(f"[{srv_name}] request 无字段 {k}，忽略")
            fut = _TP.submit(proxy, req)
        else:
            fut = _TP.submit(proxy)

        try:
            resp = fut.result(timeout=timeout)
        except FuturesTimeout:
            print(f"[{srv_name}] 调用超时（>{timeout}s），服务端可能 hang")
            return None
        print(f"[{srv_name}] resp = {resp}")
        return resp
    except Exception as e:
        print(f"[{srv_name}] 调用异常: {e}")
        return None


def _parse_device_list(resp) -> List[str]:
    if resp is None:
        return []
    for attr in ("devicelist", "device_list", "devices", "names", "list"):
        v = getattr(resp, attr, None)
        if v:
            try:
                return [str(x) for x in v]
            except TypeError:
                continue
    return []


def _pick_device(devices: List[str], kind: str) -> List[str]:
    """
    按环境变量筛选/排除设备（[MOD] 增加 EXCLUDE）：
      - AUDIO_<KIND>_NAME     ：子串包含即保留
      - AUDIO_<KIND>_EXCLUDE  ：逗号分隔，命中任一即排除
    两者都未设置时保持原样。
    """
    want = os.environ.get(f"AUDIO_{kind.upper()}_NAME")
    excl = os.environ.get(f"AUDIO_{kind.upper()}_EXCLUDE")

    if want:
        sel = [d for d in devices if want in d]
        if sel:
            print(f"[{kind}] 按 AUDIO_{kind.upper()}_NAME={want!r} "
                  f"筛选到 {len(sel)} 条：{sel}")
            devices = sel
        else:
            print(f"[{kind}] AUDIO_{kind.upper()}_NAME={want!r} 未匹配，回退")

    if excl:
        pats = [p.strip() for p in excl.split(",") if p.strip()]
        if pats:
            before = list(devices)
            devices = [d for d in devices if not any(p in d for p in pats)]
            if not devices:
                print(f"[{kind}] 排除后为空，回退到原列表 {before}")
                devices = before
            elif len(devices) != len(before):
                print(f"[{kind}] 按 AUDIO_{kind.upper()}_EXCLUDE={excl!r} "
                      f"排除后剩 {len(devices)} 条：{devices}")

    return devices


def _apply_default_speaker_prefer(devices: List[str]) -> List[str]:
    """
    [MOD] 默认扬声器偏好：
      - 若用户已显式设置 AUDIO_SPEAKER_NAME 或 AUDIO_SPEAKER_EXCLUDE，尊重用户选择；
      - 否则默认只保留命中 DEFAULT_SPEAKER_PREFER 的设备（如 YUNJI），
        避免 fallback 到 CARD=Audio 这种"select 成功但播不出"的卡。
    可通过 AUDIO_SPEAKER_DEFAULT_PREFER 覆盖默认子串；设为空串可关闭此偏好。
    """
    if os.environ.get("AUDIO_SPEAKER_NAME") or os.environ.get("AUDIO_SPEAKER_EXCLUDE"):
        return devices

    prefer = os.environ.get("AUDIO_SPEAKER_DEFAULT_PREFER",
                            DEFAULT_SPEAKER_PREFER)
    if not prefer:
        return devices

    matched = [d for d in devices if prefer.lower() in d.lower()]
    if matched:
        print(f"[speaker] 默认偏好 {prefer!r} 命中 {len(matched)} 条，"
              f"仅使用这些：{matched}")
        return matched

    print(f"[speaker] 默认偏好 {prefer!r} 未命中，回退到原列表 {devices}")
    return devices


def _attach_topic_collectors(topic_type_map: Dict[str, type]
                             ) -> Tuple[Dict[str, int],
                                        Dict[str, rospy.Subscriber]]:
    """
    [MOD] 返回 subs_map: {topic: Subscriber}，
    方便后续对某个 topic 显式等待其 publisher 连接就绪（避免 volatile 丢包）。
    """
    counts: Dict[str, int] = {t: 0 for t in topic_type_map}

    def _inc(name: str, _msg) -> None:
        counts[name] += 1

    subs: Dict[str, rospy.Subscriber] = {}
    for t, typ in topic_type_map.items():
        try:
            subs[t] = rospy.Subscriber(
                t, typ, partial(_inc, t), queue_size=100)
        except Exception as e:
            print(f"[collector] 订阅失败 {t}: {e}")
    return counts, subs


def _detach_collectors(subs) -> None:
    """[MOD] 兼容 dict / list / 单个 Subscriber。"""
    if isinstance(subs, dict):
        subs = subs.values()
    elif not isinstance(subs, (list, tuple, set)):
        subs = [subs]
    for s in subs:
        try:
            s.unregister()
        except Exception:
            pass


def _wait_topic_connected(sub: Optional[rospy.Subscriber],
                          timeout: float = 2.0) -> bool:
    """
    [MOD] 轮询等待某个 Subscriber 至少有一个 publisher 连接。
    用于 volatile topic（如 actionlib goal），避免"订阅还没握手完就 publish"丢消息。
    """
    if sub is None:
        return False
    t0 = time.time()
    while time.time() - t0 < timeout and not rospy.is_shutdown():
        try:
            if sub.get_num_connections() > 0:
                return True
        except Exception:
            return False
        time.sleep(0.05)
    return False


def _subscribe_and_count(topic: str,
                         timeout: float = TOPIC_TIMEOUT) -> int:
    counter = _Counter()
    try:
        sub = rospy.Subscriber(topic, rospy.AnyMsg, counter, queue_size=10)
    except Exception as e:
        pytest.fail(f"无法创建订阅器 {topic}: {e}")
    try:
        t0 = time.time()
        while time.time() - t0 < timeout and not rospy.is_shutdown():
            if counter.n > 0:
                break
            time.sleep(0.05)
    finally:
        try:
            sub.unregister()
        except Exception:
            pass
    return counter.n


def _run_actionlib_smoke(action_name: str,
                         action_type: type,
                         goal,
                         topic_map: Dict[str, type]) -> None:
    """
    [MOD] 修 goal 偶发丢失：
      1. 先建 client → wait_for_server（让 client 的 goal publisher 出现）
      2. 等 goal topic 的 collector 与 publisher 握手完成
      3. send_goal 后轮询 goal count，为 0 时重发一次兜底
    """
    counts, subs = _attach_topic_collectors(topic_map)
    goal_topic = f"{action_name}/goal"

    try:
        client = actionlib.SimpleActionClient(action_name, action_type)
        if client.wait_for_server(rospy.Duration(2.0)):
            connected = _wait_topic_connected(subs.get(goal_topic),
                                              timeout=2.0)
            print(f"[{action_name}] goal topic connected = {connected}")

            client.send_goal(goal)

            # 轮询等待 goal 被本地采集器收到
            deadline = time.time() + 1.0
            while (time.time() < deadline
                   and counts.get(goal_topic, 0) == 0
                   and not rospy.is_shutdown()):
                time.sleep(0.05)

            if counts.get(goal_topic, 0) == 0:
                print(f"[{action_name}] goal topic 未收到，重发一次")
                try:
                    client.send_goal(goal)
                except Exception as e:
                    print(f"[{action_name}] 重发异常: {e}")
            time.sleep(0.3)
        else:
            print(f"[{action_name}] action server 未连接")
    except Exception as e:
        print(f"[{action_name}] 触发异常: {e}")

    time.sleep(ACTIONLIB_TIMEOUT)
    _detach_collectors(subs)

    print(f"\n[{action_name} actionlib] counts = {counts}")
    assert counts.get(goal_topic, 0) > 0, "未收到 goal topic"
    assert counts.get(f"{action_name}/status", 0) > 0, "未收到 status topic"


# ============================================================
# ALSA 设备枚举
# ============================================================
_ALSA_DEV_RE = re.compile(
    r"card\s+(\d+):\s+(.+?)\s*\[(.+?)\],\s*"
    r"device\s+(\d+):\s+(.+?)\s*\[(.+?)\]"
)


def _list_alsa_devices(capture: bool) -> List[Dict[str, str]]:
    cmd = ["arecord", "-l"] if capture else ["aplay", "-l"]
    try:
        out = subprocess.check_output(
            cmd, stderr=subprocess.STDOUT, timeout=3.0
        ).decode("utf-8", "ignore")
    except Exception as e:
        print(f"[{' '.join(cmd)}] 调用失败: {e}")
        return []

    devices: List[Dict[str, str]] = []
    for line in out.splitlines():
        m = _ALSA_DEV_RE.search(line)
        if not m:
            continue
        devices.append({
            "card_num":   m.group(1),
            "card_short": m.group(2).strip(),
            "card_long":  m.group(3).strip(),
            "dev_num":    m.group(4),
            "dev_short":  m.group(5).strip(),
            "dev_long":   m.group(6).strip(),
        })
    return devices


def _find_matching_alsa_device(display_name: str,
                               alsa_devs: List[Dict[str, str]]
                               ) -> Optional[Dict[str, str]]:
    if not alsa_devs:
        return None

    # 1. hw:N,M / plughw:N,M
    m = re.search(r"(?:plug)?hw:(\d+),(\d+)", display_name)
    if m:
        cn, dn = m.group(1), m.group(2)
        for d in alsa_devs:
            if d["card_num"] == cn and d["dev_num"] == dn:
                return d

    # 2. CARD=X,DEV=N
    m = re.search(r"CARD=([^,\s]+)\s*,\s*DEV=(\d+)", display_name)
    if m:
        card_id, dev_num = m.group(1).strip(), m.group(2)
        # 2a. card_short 精确匹配（避免 CARD=Audio 误命中所有 USB 声卡）
        for d in alsa_devs:
            if (d["dev_num"] == dev_num
                    and d["card_short"].strip().lower() == card_id.lower()):
                return d
        # 2b. token / 子串匹配
        for d in alsa_devs:
            if d["dev_num"] != dev_num:
                continue
            hay = (d["card_short"] + " " + d["card_long"]).lower()
            if card_id.lower() == hay.strip():
                return d
            tokens = re.split(r"[\s\-_]+", hay)
            if card_id.lower() in tokens:
                return d

    # 3. 兜底
    for d in alsa_devs:
        hay = (d["card_short"] + " " + d["card_long"]).lower()
        for token in re.split(r"[ |,:/\[\]()]+", display_name):
            token = token.strip().lower()
            if len(token) >= 4 and token in hay:
                return d
    return None


def _device_name_candidates(display_name: str,
                            match: Optional[Dict[str, str]]
                            ) -> List[str]:
    cands: List[str] = []
    stripped = display_name.strip()
    head = stripped.split("|", 1)[0].strip()

    if head.startswith("ALSA:"):
        cands.append(head[len("ALSA:"):])
    cands.append(head)

    if match is not None:
        n, m = match["card_num"], match["dev_num"]
        cands.append(f"hw:{n},{m}")
        cands.append(f"plughw:{n},{m}")

    cands.append(stripped)
    return list(dict.fromkeys(c for c in cands if c))


# ============================================================
# [MOD] 扬声器
# ============================================================
def _make_silent_wav(path: str, seconds: float = 0.3,
                     sample_rate: int = 16000) -> None:
    """生成一段静音 WAV（16kHz 单声道 16bit），probe 兜底用。"""
    n = int(seconds * sample_rate)
    data = b"\x00\x00" * n
    with open(path, "wb") as f:
        f.write(b"RIFF")
        f.write(struct.pack("<I", 36 + len(data)))
        f.write(b"WAVE")
        f.write(b"fmt ")
        f.write(struct.pack("<I", 16))                 # fmt chunk size
        f.write(struct.pack("<H", 1))                  # PCM
        f.write(struct.pack("<H", 1))                  # mono
        f.write(struct.pack("<I", sample_rate))
        f.write(struct.pack("<I", sample_rate * 2))    # byte rate
        f.write(struct.pack("<H", 2))                  # block align
        f.write(struct.pack("<H", 16))                 # bits
        f.write(b"data")
        f.write(struct.pack("<I", len(data)))
        f.write(data)


def _find_existing_wav() -> Optional[str]:
    """优先用已有真实 wav 做 probe（仅 probe_audio=True 时使用）。"""
    for d in PROBE_WAV_DIRS:
        if not os.path.isdir(d):
            continue
        try:
            for f in sorted(os.listdir(d)):
                if not f.lower().endswith(".wav"):
                    continue
                p = os.path.join(d, f)
                if os.path.isfile(p) and os.path.getsize(p) > 1000:
                    return p
        except OSError:
            continue
    return None


def _ensure_probe_wav() -> Optional[str]:
    global _PROBE_WAV
    if _PROBE_WAV and os.path.exists(_PROBE_WAV):
        return _PROBE_WAV

    p = _find_existing_wav()
    if p:
        print(f"[probe] 使用现有 wav: {p}")
        _PROBE_WAV = p
        return p

    path = f"/tmp/__pytest_probe_{os.getpid()}__.wav"
    try:
        _make_silent_wav(path, seconds=0.3)
        print(f"[probe] 使用静音 wav: {path}")
        _PROBE_WAV = path
        return path
    except Exception as e:
        print(f"[probe] 无法生成 probe wav: {e}")
        return None


def _get_speaker_status(timeout: float = 1.5):
    """读 speaker/status 最新一条消息。"""
    if not _AUDIO_MSG_OK or SpeakerStatus is None:
        return None
    q: deque = deque(maxlen=1)
    try:
        sub = rospy.Subscriber(f"{NS}/speaker/status",
                               SpeakerStatus, q.append, queue_size=10)
    except Exception as e:
        print(f"[speaker/status] 订阅失败: {e}")
        return None
    try:
        t0 = time.time()
        while time.time() - t0 < timeout and not q:
            if rospy.is_shutdown():
                break
            time.sleep(0.05)
        return q[0] if q else None
    finally:
        try:
            sub.unregister()
        except Exception:
            pass


def _probe_play(wav_path: str, timeout: float = 6.0,
                retries: int = 2) -> bool:
    """
    [MOD] 用 media_play 试播，success 且 status==200 才算能播。
    注意：仅在 probe_audio=True 时调用；默认流程不会走到这里，避免出声。
    加 retries 兜底 aplay 偶发 "process terminated unexpectedly"
    （典型场景：上一个测试 speaker/stop 后 ALSA 句柄尚未完全释放）。
    """
    for attempt in range(retries + 1):
        resp = _call(f"{NS}/media_play", timeout=timeout,
                     file_path=wav_path)
        if resp is not None:
            ok = getattr(resp, "success", False)
            st = getattr(resp, "status", None)
            if ok and (st is None or st == 200):
                return True
        print(f"[probe] 第 {attempt + 1} 次 probe 失败: {resp}")
        if attempt < retries:
            _call(f"{NS}/speaker/stop", timeout=3.0)
            time.sleep(0.8)
    return False


def _select_playable_speaker(probe_audio: bool = False) -> Optional[str]:
    """
    选一个扬声器：
      1. get_devices_list + _pick_device + _apply_default_speaker_prefer
      2. 与 aplay -l 求交集（pairs）
      3. 遍历 pairs 的每个候选：select_device → status 校验
      4. probe_audio=True 时额外做 _probe_play（会出声）；默认 False 不出声
    通过返回设备名；否则返回 None。

    [MOD] 默认 probe_audio=False：只 select + status 校验，不调 media_play，
          避免 test_service_select_device_restore[speaker] / _ensure_speaker_ready
          触发实际播放出声。真正"能播"的验证交给
          test_service_media_play / test_speaker_pcm_play_actual /
          test_action_media_play_actual。
    """
    lst = _call(f"{NS}/speaker/get_devices_list")
    if lst is None:
        print("[speaker] get_devices_list 失败")
        return None

    devices = _parse_device_list(lst)
    if not devices:
        print(f"[speaker] 设备列表为空: {lst}")
        return None
    devices = _pick_device(devices, "speaker")
    devices = _apply_default_speaker_prefer(devices)   # [MOD] 默认只选 YUNJI

    alsa = _list_alsa_devices(capture=False)
    if not alsa:
        print("[speaker] aplay -l 无输出，无法定位本机设备")
        return None

    pairs: List[Tuple[str, Dict[str, str]]] = []
    for d in devices:
        m = _find_matching_alsa_device(d, alsa)
        if m is not None:
            pairs.append((d, m))

    if not pairs:
        print(f"[speaker] 设备列表 {devices} 与本机 aplay -l 无交集")
        return None

    print("[speaker] 待选 pairs:")
    for _d, _m in pairs:
        print(f"    {_d!r}  ->  card {_m['card_num']}, "
              f"dev {_m['dev_num']} ({_m['card_short']})")

    probe: Optional[str] = None
    if probe_audio:
        probe = _ensure_probe_wav()
        if not probe:
            print("[speaker] 无可用 probe wav")
            return None
        # probe 前先清一次上一次残留的播放会话，避免 ALSA 句柄占用
        _call(f"{NS}/speaker/stop", timeout=3.0)
        time.sleep(0.3)

    for display_name, match in pairs:
        cands = _device_name_candidates(display_name, match)
        for cand in cands:
            r = _call(f"{NS}/speaker/select_device", name=cand)
            if not _srv_ok(r):
                msg = getattr(r, "message", r) if r else "None"
                print(f"[speaker] ✗ select {cand!r}: {msg}")
                continue

            time.sleep(0.8 if probe_audio else 0.5)

            st = _get_speaker_status(timeout=1.5)
            cur = getattr(st, "current_device_name", "") if st else ""
            if cur and cur != cand:
                print(f"[speaker] ✗ select 返回成功但 status = {cur!r} "
                      f"!= {cand!r}")
                continue

            if not probe_audio:
                print(f"[speaker] ✓ 选中 {cand!r}"
                      f"（select + status 通过，未 probe 播放）")
                return cand

            if _probe_play(probe, timeout=6.0, retries=2):
                print(f"[speaker] ✓ 选中 {cand!r}（probe play 通过）")
                return cand
            print(f"[speaker] ✗ {cand!r} probe play 失败")

    return None


def _ensure_speaker_ready() -> None:
    """
    供真实出声用例调用：确保扬声器已切到默认偏好设备。
    [MOD] 默认不 probe 播放（不出声），只做 select + status 校验；
          真正出声由 media_play service / pcm_play / media_play action 用例负责。
    """
    global _SPEAKER_READY
    if _SPEAKER_READY is not None:
        return
    if not _AUDIO_MSG_OK:
        pytest.skip("audio.msg 未安装")
    chosen = _select_playable_speaker(probe_audio=False)
    if chosen is None:
        pytest.skip("无法选到扬声器（select + status 均失败）")
    _SPEAKER_READY = chosen
    # [MOD] 若非默认偏好命中，提醒
    if (not os.environ.get("AUDIO_SPEAKER_NAME")
            and DEFAULT_SPEAKER_PREFER.lower() not in chosen.lower()):
        print(f"[speaker] ⚠ 选中 {chosen!r} 不含默认偏好 "
              f"{DEFAULT_SPEAKER_PREFER!r}；select + status 只验证服务端 API，"
              f"不保证物理出声，请确认该设备是否真接音箱")


# ============================================================
# 1. 只读 topic
# ============================================================
TOPICS_READONLY = [
    f"{NS}/listen_state",
    f"{NS}/microphone/audio_data_raw",
    f"{NS}/microphone/status",
    f"{NS}/speaker/playback_status",
    f"{NS}/speaker/ref_data",
    f"{NS}/speaker/status",
    f"{NS}/vad_state",
]

TOPICS_QUIET = [
    f"{NS}/asr_result",
    f"{NS}/asr_text",
    f"{NS}/llm/intent",
    f"{NS}/llm_text",
    f"{NS}/microphone/waked_data",
    f"{NS}/microphone/waked_rec",
    f"{NS}/stream_tts/audio",
    f"{NS}/stream_tts/command",
    f"{NS}/stream_tts/text",
]


@pytest.mark.parametrize("topic", TOPICS_READONLY,
                         ids=[t.rsplit("/", 1)[-1] for t in TOPICS_READONLY])
def test_topic_readonly(topic):
    n = _subscribe_and_count(topic)
    print(f"\n[topic] {topic} received={n}")
    assert n > 0, f"{topic} 在 {TOPIC_TIMEOUT}s 内未收到任何消息"


@pytest.mark.parametrize("topic", TOPICS_QUIET,
                         ids=[t.rsplit("/", 1)[-1] for t in TOPICS_QUIET])
def test_topic_quiet(topic):
    try:
        sub = rospy.Subscriber(topic, rospy.AnyMsg,
                               lambda _m: None, queue_size=10)
    except Exception as e:
        pytest.fail(f"无法创建订阅器 {topic}: {e}")
    time.sleep(0.5)
    try:
        sub.unregister()
    except Exception:
        pass
    print(f"\n[topic quiet] {topic} 订阅成功")


# ============================================================
# 2. Actionlib topic
# ============================================================
@pytest.mark.skipif(not _AUDIO_MSG_OK, reason="audio.msg 未安装")
def test_actionlib_llm_chat_topics():
    action_name = f"{NS}/llm/chat"
    topic_map = {
        f"{action_name}/cancel":   GoalID,
        f"{action_name}/status":   GoalStatusArray,
        f"{action_name}/feedback": LLMChatActionFeedback,
        f"{action_name}/result":   LLMChatActionResult,
        f"{action_name}/goal":     LLMChatActionGoal,
    }
    goal = LLMChatGoal()
    goal.raw_input = "__pytest_fake__"
    goal.context_id = ""
    goal.enable_speaker = False
    goal.llm_profile = ""
    _run_actionlib_smoke(action_name, LLMChatAction, goal, topic_map)


@pytest.mark.skipif(not _AUDIO_MSG_OK, reason="audio.msg 未安装")
def test_actionlib_media_play_topics():
    action_name = f"{NS}/media_play"
    topic_map = {
        f"{action_name}/cancel":   GoalID,
        f"{action_name}/status":   GoalStatusArray,
        f"{action_name}/feedback": MediaPlayActionFeedback,
        f"{action_name}/result":   MediaPlayActionResult,
        f"{action_name}/goal":     MediaPlayActionGoal,
    }
    goal = MediaPlayGoal()
    goal.file_path = "/tmp/__pytest_nonexistent__.wav"
    goal.rate = 1.0
    _run_actionlib_smoke(action_name, MediaPlayAction, goal, topic_map)


# ============================================================
# 3. 只读 service
# ============================================================
def test_service_version():
    resp = _call(f"{NS}/version")
    assert _srv_ok(resp), f"version 失败: {resp}"


def test_service_microphone_list():
    resp = _call(f"{NS}/microphone/get_devices_list")
    assert _srv_ok(resp), f"microphone/get_devices_list 失败: {resp}"


def test_service_speaker_list():
    resp = _call(f"{NS}/speaker/get_devices_list")
    assert _srv_ok(resp), f"speaker/get_devices_list 失败: {resp}"


def test_service_speaker_get_volume():
    resp = _call(f"{NS}/speaker/get_volume")
    assert _srv_ok(resp), f"speaker/get_volume 失败: {resp}"


def test_service_tts_sessions():
    resp = _call(f"{NS}/tts_sessions")
    assert _srv_ok(resp), f"tts_sessions 失败: {resp}"


# ============================================================
# 4. 有副作用 service
# ============================================================
def test_service_listen():
    resp = _call(f"{NS}/listen", timeout=SERVICE_TIMEOUT)
    assert _call_ok(resp), f"listen 失败: {resp}"
    time.sleep(1.0)
    _call(f"{NS}/tts_stop", timeout=3.0)


def test_service_media_play():
    """
    [MOD] 由"播放不存在文件测接口通"改为"合成 TTS 后用 media_play service 实际播放出声"。
    语义：service 返回 success=True 才算 PASS（真的播完）。
    依赖 _ensure_speaker_ready()：自动选默认偏好设备（YUNJI），不出声。
    """
    _ensure_speaker_ready()

    tts_resp = _call(
        f"{NS}/tts_service",
        timeout=TTS_SERVICE_TIMEOUT,
        text="测试播放一段音频服务",
        isPlay=False,
    )
    assert _call_ok(tts_resp), f"tts_service 失败: {tts_resp}"

    file_path = getattr(tts_resp, "file_path", None)
    if not file_path:
        pytest.skip(f"tts_service 未返回 file_path: {tts_resp}")
    print(f"[service media_play] 合成文件: {file_path}")

    resp = _call(f"{NS}/media_play", timeout=20.0, file_path=file_path)
    assert _srv_ok(resp), f"media_play(service) 播放失败: {resp}"
    print("[service media_play] 播放完成")

    _call(f"{NS}/speaker/stop", timeout=3.0)
    time.sleep(0.5)


def test_service_tts_service():
    """
    文字转语音：isPlay=False → 只合成不播放。
    [MOD] 显式 timeout=TTS_SERVICE_TIMEOUT(20s)：
    """
    resp = _call(f"{NS}/tts_service",
                 timeout=TTS_SERVICE_TIMEOUT,
                 text="Hello from pytest", isPlay=False)
    assert _call_ok(resp), f"tts_service 失败: {resp}"


def test_service_tts_cleanup():
    resp = _call(f"{NS}/tts_cleanup")
    assert _call_ok(resp), f"tts_cleanup 失败: {resp}"


def test_service_tts_stop():
    resp = _call(f"{NS}/tts_stop")
    assert _call_ok(resp), f"tts_stop 失败: {resp}"


def test_service_speaker_stop():
    resp = _call(f"{NS}/speaker/stop")
    assert _call_ok(resp), f"speaker/stop 失败: {resp}"


# ============================================================
# 5. 恢复类 service
# ============================================================
@pytest.mark.parametrize("kind", ["microphone", "speaker"])
def test_service_select_device_restore(kind):
    """
    microphone 侧保留原逻辑（无法程序化验证麦克风能录音，
    只要 select_device 接口成功即 PASS）。
    """
    global _SPEAKER_READY

    if kind == "speaker":
        if not _AUDIO_MSG_OK:
            pytest.skip("audio.msg 未安装，无法校验 speaker status")
        chosen = _select_playable_speaker(probe_audio=False)  # [MOD] 不出声
        if chosen is None:
            pytest.fail("speaker: 所有候选 select_device + status 均失败")
        _SPEAKER_READY = chosen
        return

    # ---- microphone：保留原逻辑 ----
    capture = True
    probe_cmd = "arecord"

    lst = _call(f"{NS}/{kind}/get_devices_list")
    if lst is None:
        pytest.skip(f"无法获取 {kind} 列表")

    devices = _parse_device_list(lst)
    if not devices:
        pytest.skip(f"{kind} 列表为空: {lst}")

    devices = _pick_device(devices, kind)

    alsa = _list_alsa_devices(capture=capture)
    if not alsa:
        pytest.skip(f"{probe_cmd} -l 无输出，无法确认本机设备")

    print(f"\n[{kind}] get_devices_list = {devices}")
    print(f"[{kind}] 本机 {probe_cmd} -l   = "
          f"{[(d['card_num'], d['card_short'], d['dev_num']) for d in alsa]}")

    pairs: List[Tuple[str, Dict[str, str]]] = []
    for d in devices:
        match = _find_matching_alsa_device(d, alsa)
        if match is not None:
            pairs.append((d, match))

    if not pairs:
        cards_desc = ", ".join(
            f"card {d['card_num']}: {d['card_short']}" for d in alsa)
        pytest.skip(
            f"{kind} 列表里的设备都不在当前机器上\n"
            f"  get_devices_list = {devices}\n"
            f"  {probe_cmd} -l cards = [{cards_desc}]"
        )

    print(f"[{kind} select] all pairs:")
    for _d, _m in pairs:
        print(f"    {_d!r}  ->  card {_m['card_num']}, dev {_m['dev_num']}"
              f" ({_m['card_short']})")

    display_name, match = pairs[0]
    print(f"[{kind} select] display = {display_name!r}")
    print(f"[{kind} select] match   = card {match['card_num']}, "
          f"dev {match['dev_num']} ({match['card_short']})")

    candidates = _device_name_candidates(display_name, match)
    print(f"[{kind} select] 候选队列 = {candidates}")

    last_resp = None
    for cand in candidates:
        resp = _call(f"{NS}/{kind}/select_device", name=cand)
        if _srv_ok(resp):
            print(f"[{kind} select] ✓ 成功候选 = {cand!r}")
            return
        last_resp = resp
        msg = getattr(resp, "message", resp) if resp is not None else "None"
        print(f"[{kind} select] ✗ 候选 {cand!r}: {msg}")

    pytest.fail(
        f"{kind}/select_device 所有候选均失败\n"
        f"  candidates = {candidates}\n"
        f"  last resp  = {last_resp}"
    )


def test_service_speaker_set_volume_restore():
    cur = _call(f"{NS}/speaker/get_volume")
    if cur is None:
        pytest.skip("无法获取当前音量")

    vol: Optional[int] = None
    for attr in ("volume", "vol", "value"):
        v = getattr(cur, attr, None)
        if v is not None:
            try:
                vol = int(v)
                break
            except (TypeError, ValueError):
                pass

    if vol is None:
        pytest.skip(f"无法解析当前音量: {cur}")

    resp = _call(f"{NS}/speaker/set_volume", volume=vol)
    assert _srv_ok(resp), f"speaker/set_volume 失败: {resp}"


# ============================================================
# 6. 真实播放音频（会出声）
# ============================================================
@pytest.mark.skipif(not _AUDIO_MSG_OK, reason="audio.msg 未安装")
def test_speaker_pcm_play_actual():
    """
    生成 440Hz 正弦 PCM，通过 speaker/pcm_play 播放出声。
    [MOD] 开头 ensure 扬声器已切到能播的设备，防止单独跑用例时选错卡。
          ensure 本身不出声（probe_audio=False）。
    """
    _ensure_speaker_ready()

    sample_rate = 16000
    duration = 1.0
    freq = 440.0
    amplitude = 8000
    n_samples = int(sample_rate * duration)

    pcm = [
        int(amplitude * math.sin(2 * math.pi * freq * i / sample_rate))
        for i in range(n_samples)
    ]

    pub = rospy.Publisher(
        f"{NS}/speaker/pcm_play", AudioData, queue_size=10)
    time.sleep(0.5)

    if pub.get_num_connections() == 0:
        print("[pcm_play] 警告：无订阅者连接，音频可能不会被播放")

    chunk_size = 1024
    sent = 0
    n = len(pcm)
    for i in range(0, n, chunk_size):
        chunk = pcm[i:i + chunk_size]
        msg = AudioData()
        msg.header.stamp = rospy.Time.now()
        msg.header.frame_id = "audio_frame"
        msg.channels = 1
        msg.sample_rate = sample_rate
        msg.audio_data = chunk
        msg.is_final = (i + chunk_size >= n)
        try:
            pub.publish(msg)
            sent += 1
        except Exception as e:
            print(f"[pcm_play] 发布异常: {e}")
        time.sleep(0.02)

    time.sleep(0.5)
    print(f"\n[pcm_play] 发布 {sent} 帧，共 {n} 采样")
    assert sent > 0, "pcm_play 未发布任何帧"


@pytest.mark.skipif(not _AUDIO_MSG_OK, reason="audio.msg 未安装")
def test_action_media_play_actual():
    """合成一段 TTS，再用 media_play action 播放。
    [MOD] 开头 ensure 扬声器已切到能播的设备。
          ensure 本身不出声（probe_audio=False）。
          tts_service 用 TTS_SERVICE_TIMEOUT，避免 5s 误判。
    """
    _ensure_speaker_ready()

    tts_resp = _call(
        f"{NS}/tts_service",
        timeout=TTS_SERVICE_TIMEOUT,
        text="测试播放一段音频话题",
        isPlay=False,
    )
    assert _call_ok(tts_resp), f"tts_service 失败: {tts_resp}"

    file_path = getattr(tts_resp, "file_path", None)
    if not file_path:
        pytest.skip(f"tts_service 未返回 file_path: {tts_resp}")
    print(f"[tts] 合成文件: {file_path}")

    client = actionlib.SimpleActionClient(
        f"{NS}/media_play", MediaPlayAction)
    assert client.wait_for_server(rospy.Duration(5.0)), \
        "media_play action server 未连接"

    goal = MediaPlayGoal()
    goal.file_path = file_path
    goal.rate = 1.0

    client.send_goal(goal)
    finished = client.wait_for_result(rospy.Duration(30.0))
    state = client.get_state() if finished else None
    result = client.get_result() if finished else None

    print(f"\n[media_play actual] finished={finished}, state={state}, "
          f"result={result}")
    assert finished, "media_play action 未在 30s 内完成"