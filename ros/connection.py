import json
import shlex
import threading
import time
from typing import Any, Callable, Dict, Optional
from urllib.parse import urlparse

import roslibpy
import yaml

try:
    from core.error_log import log_swallowed
except Exception:  # 允许在未安装 core 包时独立导入
    def log_swallowed(context=""):
        pass


# roslibpy 的 `op:"png"` 类级补丁是否已装（见 BridgeClient._install_png_handler）
_PNG_PATCHED = False


class BridgeClient:
    def __init__(self, host: str = "127.0.0.1", port: int = 9090):
        self.host = host
        self.port = int(port)
        self.ros = roslibpy.Ros(host=self.host, port=self.port)
        self._conn_lock = threading.RLock()
        self._subscriptions: Dict[str, roslibpy.Topic] = {}
        self._rpc_lock = threading.RLock()
        self._service_type_cache: Dict[str, str] = {}
        self._topic_type_cache: Dict[str, str] = {}

    # 解析话题类型的两轮超时（秒）。第一轮保持原值不拖慢正常路径；
    # 只有超时/服务未起才进第二轮，给「桥接端正被高频话题刷满」留出余量。
    _TOPIC_TYPE_TIMEOUTS = (3.0, 8.0)

    def _install_png_handler(self):
        """给 roslibpy 补上 `op:"png"` 的处理（视觉页取帧必需）。

        roslibpy 的 `RosBridgeProtocol._message_handlers` 只认 publish / service_response
        / action_* 等，收到 rosbridge 的压缩图像帧（`{"op":"png","topic":...,"data":"..."}）
        会直接抛 `RosBridgeException: No handler registered for operation "png"`，
        整条回调链断掉 —— 表现就是「已订阅 /xxx，但 6 秒内没有收到帧」，且控制台刷
        traceback（2026-11-26 真机复现）。

        只有 `Topic(compression="png")` 订阅 `sensor_msgs/Image` 时服务端才发这种帧，
        所以把 base64 PNG 原样塞进 publish 的 msg 里交给原分发器即可；解码侧
        `services.camera.decode_msg_image` 本来就会按 PNG 魔数识别。

        ⚠️ 只能 patch **类**，不能 patch 实例：`Ros.factory` 是 Twisted 的
        `AutobahnRosBridgeClientFactory`（里面没有 `_message_handlers`），真正的
        protocol 实例是它 connect 时才 build 的，拿不到引用。类级 hook 对
        twisted / asyncio 两种 transport 都生效。
        """
        global _PNG_PATCHED
        if _PNG_PATCHED:
            return
        try:
            import json as _json

            from roslibpy.comm.comm import RosBridgeProtocol
            from roslibpy.core import Message as _Message

            original = RosBridgeProtocol.on_message

            def on_message(self, payload):
                try:
                    raw = _json.loads(payload.decode("utf8"))
                except Exception:  # noqa: BLE001
                    return original(self, payload)
                if raw.get("op") != "png":
                    return original(self, payload)
                try:
                    message = _Message(raw)
                    # `self.factory` 就是 Ros 对象，emit 会分发到该话题的回调
                    self.factory.emit(message.get("topic", ""),
                                      {"data": message.get("data", ""),
                                       "format": "png"})
                except Exception:  # noqa: BLE001
                    log_swallowed("ros/connection.py:png")

            RosBridgeProtocol.on_message = on_message
            _PNG_PATCHED = True
        except Exception:  # noqa: BLE001
            log_swallowed("ros/connection.py:install_png")

    def connect(self, timeout: float = 6.0):
        with self._conn_lock:
            if self.ros.is_connected:
                self._install_png_handler()
                return True

            def _wait_connected() -> bool:
                deadline = time.time() + float(timeout)
                while time.time() < deadline:
                    if self.ros.is_connected:
                        return True
                    time.sleep(0.1)
                return False

            # 先尝试复用当前对象，失败后再重建对象尝试
            try:
                self.ros.run()
                if _wait_connected():
                    self._install_png_handler()
                    return True
            except Exception:
                log_swallowed("ros/connection.py:42")

            try:
                self.ros.close()
            except Exception:
                log_swallowed("ros/connection.py:47")

            self.ros = roslibpy.Ros(host=self.host, port=self.port)
            try:
                self.ros.run()
            except Exception:
                return False
            ok = _wait_connected()
            if ok:
                self._install_png_handler()
            return ok

    def is_alive(self) -> bool:
        """轻量连通性判断：只读本地 WebSocket 状态，**不发任何服务请求**。

        和 `check_connection()` 的区别：那个是主动健康检查（调 `/rosapi/get_time`，
        超时 2 ~ 3 s），在 GUI 线程调用会让界面卡住；本方法可以随便在 UI 线程调。
        需要真实可用性判定（TCP 还在但 rosbridge 已卡死）时用 `check_connection()`。
        """
        try:
            return bool(self.ros.is_connected)
        except Exception:
            return False

    def check_connection(self, timeout: float = 2.0):
        """Active health check: 只要 WebSocket 还在就算可用。

        ⚠️ 第 68 章改口径：**只有 WebSocket 真的断了才算不可用**。
        旧实现「RPC 2 s 没回来 = 断开」在业务繁忙时会大面积误判：

          * 视觉监控收未压缩 `sensor_msgs/Image`，单帧 4 MB，roslibpy 的
            `onMessage` 在 reactor 线程里同步 `json.loads` 要 40 ms，30 Hz 就是
            120% 的单核占用 —— reactor 被塞满，`/rosapi/get_time` 的回复排在
            几十帧后面，2 s 根本轮不到；
          * 200 Hz 回放时出方向每秒 200 次 `callFromThread`，同样挤占 reactor。

        这两种情况连接**是好的**，只是忙。把「忙」当「断」会摘掉连接、杀掉
        roslibpy 自带的自动重连、弹「连接断开」——现场看到的就是「看图/回放
        一会儿就提示断开」。需要区分两者时用 `link_state()`。

        This detects network drops / bridge crashes much faster than passive
        is_connected checks, which rely on TCP keepalive (can take minutes).
        """
        return self.link_state(timeout=timeout) != "dead"

    def link_state(self, timeout: float = 2.0) -> str:
        """链路三态：``"ok"`` / ``"busy"`` / ``"dead"``。

        * ``dead``：WebSocket 已断开（对端关闭、网络中断、握手失败）——可以判死；
        * ``ok``  ：`/rosapi/get_time` 在 timeout 内返回；
        * ``busy``：WebSocket 仍在，但 RPC 没在 timeout 内返回。

        **busy 不等于断开**：它只说明事件循环或网络被业务流量占满。判定链路
        死活应当以 ``dead`` 为准；持续 busy 才值得降级（多次轮询仍 busy，且
        ping 也不通）。
        """
        try:
            if not self.ros.is_connected:
                return "dead"
        except Exception:
            return "dead"
        try:
            service = roslibpy.Service(self.ros, "/rosapi/get_time", "rosapi/GetTime")
            request = roslibpy.ServiceRequest({})
            result = service.call(request, timeout=timeout)
            if result is not None:
                return "ok"
        except Exception:
            log_swallowed("ros/connection.py:link_state.rpc")
        try:
            # RPC 没回来：WebSocket 还连着就是忙，断了才是死
            return "busy" if self.ros.is_connected else "dead"
        except Exception:
            return "dead"

    def disconnect(self):
        with self._conn_lock:
            for _, sub in list(self._subscriptions.items()):
                try:
                    sub.unsubscribe()
                except Exception:
                    log_swallowed("ros/connection.py:79")
            self._subscriptions.clear()
            self._service_type_cache.clear()
            self._topic_type_cache.clear()

            # 不调用 terminate，避免底层事件循环被停止后无法重连
            try:
                self.ros.close()
            except Exception:
                log_swallowed("ros/connection.py:88")

            deadline = time.time() + 2.0
            while time.time() < deadline:
                if not self.ros.is_connected:
                    break
                time.sleep(0.05)

            # 主动重建对象，避免复用已关闭对象导致后续 run 行为不稳定
            self.ros = roslibpy.Ros(host=self.host, port=self.port)

    def _normalize_response(self, value: Any):
        if value is None or isinstance(value, (str, int, float, bool)):
            return value
        if isinstance(value, dict):
            return {str(k): self._normalize_response(v) for k, v in value.items()}
        if isinstance(value, (list, tuple, set)):
            return [self._normalize_response(v) for v in value]

        data = getattr(value, "data", None)
        if isinstance(data, dict):
            return self._normalize_response(data)

        values = getattr(value, "values", None)
        if isinstance(values, dict):
            return self._normalize_response(values)

        try:
            attrs = vars(value)
        except Exception:
            attrs = None
        if isinstance(attrs, dict) and attrs:
            public_attrs = {k: v for k, v in attrs.items() if not str(k).startswith("_")}
            if public_attrs:
                return self._normalize_response(public_attrs)

        return str(value)

    def _call_service_sync(self, service_name: str, service_type: str, request: Optional[Dict[str, Any]] = None, timeout: float = 20.0):
        with self._rpc_lock:
            done = threading.Event()
            box: Dict[str, Any] = {"resp": None, "err": None}
            service = roslibpy.Service(self.ros, service_name, service_type)

            def cb(resp: Dict[str, Any]):
                box["resp"] = resp
                done.set()

            def eb(err: Any):
                box["err"] = err
                done.set()

            service.call(roslibpy.ServiceRequest(request or {}), callback=cb, errback=eb)
            done.wait(timeout=timeout)

            if box["err"] is not None:
                raise RuntimeError(str(box["err"]))
            if box["resp"] is None:
                raise TimeoutError(f"Service call timeout: {service_name}")
            return self._normalize_response(box["resp"])

    def _get_service_type(self, service_name: str) -> str:
        cached = self._service_type_cache.get(service_name)
        if cached:
            return cached
        
        # 常见服务类型的硬编码 fallback
        known_service_types = {
            "/zj_humanoid/upperlimb/FK/left_arm": "upperlimb/FK",
            "/zj_humanoid/upperlimb/FK/right_arm": "upperlimb/FK",
            "/zj_humanoid/upperlimb/IK/left_arm": "upperlimb/IK",
            "/zj_humanoid/upperlimb/IK/right_arm": "upperlimb/IK",
            "/zj_humanoid/hand/joint_switch/left": "hand/HandJoint",
            "/zj_humanoid/hand/joint_switch/right": "hand/HandJoint",
            "/zj_humanoid/hand/joint_switch/dual": "hand/HandJoint",
            # 示教服务
            "/zj_humanoid/upperlimb/teach_mode/enter": "upperlimb/ArmType",
            "/zj_humanoid/upperlimb/teach_mode/exit": "upperlimb/ArmType",
            # MoveJ 服务
            "/zj_humanoid/upperlimb/movej/left_arm": "upperlimb/MoveJ",
            "/zj_humanoid/upperlimb/movej/right_arm": "upperlimb/MoveJ",
            "/zj_humanoid/upperlimb/movej/dual_arm": "upperlimb/MoveJ",
            "/zj_humanoid/upperlimb/movej/whole_body": "upperlimb/MoveJ",
            "/zj_humanoid/upperlimb/movej/neck": "upperlimb/MoveJ",
            "/zj_humanoid/upperlimb/movej/waist": "upperlimb/MoveJ",
            "/zj_humanoid/upperlimb/movej/lifting": "upperlimb/MoveJ",
            # 兼容旧路径
            "/zj_humanoid/upperlimb/left_movej": "upperlimb/MoveJ",
            "/zj_humanoid/upperlimb/right_movej": "upperlimb/MoveJ",
            "/zj_humanoid/upperlimb/dual_movej": "upperlimb/MoveJ",
            "/zj_humanoid/upperlimb/whole_body_movej": "upperlimb/MoveJ",
            # 解锁服务
            "/zj_humanoid/upperlimb/unlock": "std_srvs/Trigger",
            # 停止上肢：清单口径 stop_robot / SDK 口径 stop，两者都是 std_srvs/Trigger。
            # 真机只部署其中一个，写进 fallback 表后即使 rosapi 的 service_type 查不到，
            # 也能把请求发出去（rosapi 查不到时 roslibpy 会直接抛
            # "Cannot resolve service type"，现场看到的就是「复位手段全废」）。
            "/zj_humanoid/upperlimb/stop_robot": "std_srvs/Trigger",
            "/zj_humanoid/upperlimb/stop": "std_srvs/Trigger",
            # 语音一族：类型取自厂商 `pylib/common/interfances.json`。
            # 不写进表里时，每次调用都要先花最多 3 s 问 `/rosapi/service_type`
            # （而且这段是在 `_rpc_lock` 里等的，其它 RPC 全排队）—— 工厂第 7 步
            # 现场感受就是「点一下要卡好几秒」，服务不存在时还要再等满 8 s 超时。
            "/zj_humanoid/audio/speaker/get_devices_list": "audio/GetDeviceList",
            "/zj_humanoid/audio/speaker/get_volume": "audio/GetVolume",
            "/zj_humanoid/audio/speaker/select_device": "audio/SetDevice",
            "/zj_humanoid/audio/speaker/set_volume": "audio/SetVolume",
            "/zj_humanoid/audio/microphone/get_devices_list": "audio/GetDeviceList",
            "/zj_humanoid/audio/microphone/select_device": "audio/SetDevice",
            "/zj_humanoid/audio/media_play": "audio/MediaPlay",
            "/zj_humanoid/audio/tts_service": "audio/TTS",
            "/zj_humanoid/audio/version": "std_srvs/Trigger",
        }
        
        if service_name in known_service_types:
            self._service_type_cache[service_name] = known_service_types[service_name]
            return known_service_types[service_name]
        
        try:
            resp = self._call_service_sync("/rosapi/service_type", "rosapi/ServiceType", {"service": service_name}, timeout=3.0)
            st = resp.get("type", "")
            if st:
                self._service_type_cache[service_name] = st
                return st
        except Exception:
            # rosapi 服务不可用时，返回空字符串
            pass
        
        return ""

    def _get_topic_type(self, topic_name: str, timeouts=None) -> str:
        """问 rosapi 要话题类型，**必须是「忙」和「没有」区分开**。

        rosbridge 的服务应答和话题数据走同一条 websocket：一旦订阅了高频话题
        （joint_states 100 Hz、图像流），`/rosapi/topic_type` 的应答就排在消息洪流
        后面，3 秒一次不成是常态而不是故障。原来的单次 3 秒超时会把这种情况直接
        抛成 TimeoutError，调用方（订阅方）于是整条订阅失败 —— 现场表现为
        「[WARN] 订阅 TCP 话题失败 左臂: Service call timeout: /rosapi/topic_type」，
        TCP 位置/速度两个子页永远没有数据。

        `timeouts` 可按调用点覆盖：**手上有官方清单类型做兜底**的调用方应该传一个
        短值（如 `(1.5,)`），问不到就立刻走兜底，别为了发现类型把 worker 卡住十几秒。
        """
        cached = self._topic_type_cache.get(topic_name)
        if cached:
            return cached
        plan = tuple(timeouts) if timeouts else self._TOPIC_TYPE_TIMEOUTS
        last_err: Optional[Exception] = None
        for timeout in plan:
            try:
                resp = self._call_service_sync("/rosapi/topic_type", "rosapi/TopicType",
                                               {"topic": topic_name}, timeout=timeout)
            except Exception as e:      # noqa: BLE001 —— 超时/服务未起都归到重试
                last_err = e
                continue
            tt = resp.get("type", "")
            if tt:
                self._topic_type_cache[topic_name] = tt
            return tt                    # 服务正常答复，空串就是「确实没有」
        raise last_err if last_err else RuntimeError(f"Cannot resolve topic type: {topic_name}")

    def request_service(self, service_name: str, request: Optional[Dict[str, Any]] = None, service_type: Optional[str] = None, timeout: float = 20.0):
        # rosbridge 的服务请求体必须是「字段名 → 值」的 dict。
        # 传裸列表时 roslibpy 会走 dict.update(list)，报出与真实原因无关的
        # "cannot unpack non-iterable float object"（手指服务就踩过这个坑）。
        # 这里提前给出可操作的报错，避免同类问题再次以误导性信息出现。
        if request is not None and not isinstance(request, dict):
            raise TypeError(
                f"ROS 服务请求必须是 dict（字段名→值），实际收到 {type(request).__name__}：{service_name}；"
                f"单字段列表服务应传 {{'字段名': [...]}}（字段名可用 "
                f"/rosapi/service_request_details 查询）"
            )
        if not service_type:
            service_type = self._get_service_type(service_name)
        if not service_type:
            raise RuntimeError(f"Cannot resolve service type: {service_name}")
        return self._call_service_sync(service_name, service_type, request or {}, timeout=float(timeout))

    def call_service(self, service_name: str, request: Optional[Dict[str, Any]] = None, service_type: Optional[str] = None, timeout: float = 20.0):
        """Alias for request_service for backward compatibility."""
        return self.request_service(service_name, request, service_type, timeout)

    def list_nodes(self):
        resp = self._call_service_sync("/rosapi/nodes", "rosapi/Nodes", {})
        return resp.get("nodes", [])

    def list_topics(self, timeout: float = 20.0):
        # timeout 可调：订阅高频话题后桥接端应答会排队，监控启动路径上只该等几秒，
        # 不该为了拿一份话题清单把 worker 卡满 20 秒。
        resp = self._call_service_sync("/rosapi/topics", "rosapi/Topics", {}, timeout=float(timeout))
        return resp.get("topics", [])

    def list_topics_with_types(self, timeout: float = 20.0) -> list:
        """返回 `[(话题, 消息类型)]`。

        `/rosapi/topics` 回的是 **两条平行数组** `topics` / `types`（不是
        `[{name,type}]`）。想要类型就必须按索引 zip —— 之前工厂第 8 步拿
        `list_topics()` 的字符串当 dict 取 `.get("name")`，直接
        `'str' object has no attribute 'get'`，话题列表永远是空的。
        """
        resp = self._call_service_sync("/rosapi/topics", "rosapi/Topics", {}, timeout=float(timeout))
        names = resp.get("topics") or []
        types = resp.get("types") or []
        out = []
        for i, name in enumerate(names):
            typ = types[i] if i < len(types) else ""
            if name:
                out.append((str(name), str(typ)))
        return out

    def list_services(self):
        resp = self._call_service_sync("/rosapi/services", "rosapi/Services", {})
        return resp.get("services", [])

    def publish(self, topic_name: str, msg, topic_type: Optional[str] = None):
        """Publish a message to a ROS topic via rosbridge.

        Args:
            topic_name: ROS topic name, e.g. "/zj_humanoid/hand/joint_switch/left"
            msg: Either a roslibpy.Message, a dict, or an object with a __dict__ / data attribute
            topic_type: ROS message type, e.g. "std_msgs/Float64MultiArray". Auto-resolved if None.
        """
        if not topic_type:
            topic_type = self._get_topic_type(topic_name)
        if not topic_type:
            raise RuntimeError(f"无法获取话题类型: {topic_name}")

        # Convert msg to dict if needed
        if isinstance(msg, dict):
            payload = msg
        else:
            # Try to extract data from ROS msg object
            payload = self._msg_to_dict(msg)

        topic = roslibpy.Topic(self.ros, topic_name, topic_type)
        topic.publish(roslibpy.Message(payload))

    def _msg_to_dict(self, msg) -> dict:
        """Convert a ROS message object to a dict suitable for rosbridge."""
        if hasattr(msg, "__dict__"):
            return {k: v for k, v in vars(msg).items() if not k.startswith("_")}
        if hasattr(msg, "data"):
            return {"data": msg.data}
        return {"data": msg}

    def subscribe(self, topic_name: str, callback: Callable[[Dict[str, Any]], None], topic_type: Optional[str] = None,
                  queue_length: int = 0, throttle_rate: int = 0, compression: Optional[str] = None):
        """订阅一个话题。

        ⚠️ `queue_length` 默认 0 在 rosbridge 侧等于**不限队列**：客户端消费慢时
        帧只进不出，延迟与内存都会一路涨（第 68 章视觉断连的根因之一）。
        **高频数据流一律显式传 queue_length=1**，让桥接端只保留最新一帧。

        `throttle_rate` 单位毫秒，是**桥接端**的节流：在数据离开机器人之前就
        把帧率降下来，省的是网络带宽，而不仅是客户端 CPU。
        """
        if not topic_type:
            topic_type = self._get_topic_type(topic_name)
        if not topic_type:
            raise RuntimeError(f"无法获取话题类型: {topic_name}")
        topic = roslibpy.Topic(self.ros, topic_name, topic_type,
                               throttle_rate=int(throttle_rate),
                               queue_length=int(queue_length),
                               compression=compression)
        topic.subscribe(callback)
        self._subscriptions[topic_name] = topic
        return topic_type

    def open_stream(self, topic_name: str, callback: Callable[[Dict[str, Any]], None],
                    topic_type: Optional[str] = None, queue_length: int = 1,
                    throttle_ms: int = 0, compression: Optional[str] = None) -> Dict[str, Any]:
        """开一条**长期**订阅（高频数据流用），返回句柄，交给 close_stream 收尾。

        为什么不复用 subscribe()/unsubscribe()：
          roslibpy 的 `Topic.unsubscribe()` 内部是 `Ros.off(topic_name)`（不带 callback），
          会把本进程里**同话题的所有回调**一起清掉 —— 示教采样订阅 joint_states 时顺手
          关掉，会把「关节监控」页的订阅一起杀掉（表现为监控突然不刷新、缓存一直返回旧位姿）。
        这里用 `Ros.off(name, 自己的 callback)` 精确摘除，再单独发一条 unsubscribe 指令。

        queue_length=1：桥接端只保留最新一帧，采样端天然不会积压旧数据。

        throttle_ms：**桥接端**节流（毫秒）。第 68 章的视觉流必须传它 ——
        未压缩 `sensor_msgs/Image` 单帧 JSON 就有 4 MB，不节流时 30 Hz 需要
        964 Mbps，千兆网会被打满，随后 WebSocket 阻塞、被对端关闭。

        compression：``"png"`` 时由 rosbridge 把 `sensor_msgs/Image` 的 data
        压成 PNG（base64），单帧 4 MB → 约 0.4 MB；解码端需按 PNG 魔数识别
        （见 `main_window._decode_ros_image`）。
        """
        if not topic_type:
            topic_type = self._get_topic_type(topic_name)
        if not topic_type:
            raise RuntimeError(f"无法获取话题类型: {topic_name}")
        topic = roslibpy.Topic(self.ros, topic_name, topic_type,
                               throttle_rate=int(throttle_ms), queue_length=int(queue_length),
                               compression=compression)
        topic.subscribe(callback)
        return {"topic": topic, "callback": callback, "name": topic_name}

    def close_stream(self, handle: Optional[Dict[str, Any]]):
        """精确关闭 open_stream 开的订阅（不影响其它页面同话题的回调）。"""
        if not handle:
            return
        name = handle.get("name") or ""
        cb = handle.get("callback")
        topic = handle.get("topic")
        try:
            self.ros.off(name, cb)
        except Exception:
            log_swallowed("ros/connection.py:close_stream.off")
        try:
            sub_id = getattr(topic, "_subscribe_id", None) if topic is not None else None
            if sub_id:
                self.ros.send_on_ready(
                    roslibpy.Message({"op": "unsubscribe", "id": sub_id, "topic": name})
                )
            if topic is not None:
                topic._subscribe_id = None
        except Exception:
            log_swallowed("ros/connection.py:close_stream.unsubscribe")

    def open_publisher(self, topic_name: str, topic_type: str) -> roslibpy.Topic:
        """创建并 advertise 一个**常驻**发布器（高频发布用，不要每帧新建 Topic）。

        每次 publish 都新建 Topic 会反复 advertise/unadvertise，rosbridge 侧订阅者
        会不断掉线重连，真机上表现为「发了几十帧就断」。
        """
        topic = roslibpy.Topic(self.ros, topic_name, topic_type, queue_length=1)
        topic.advertise()
        return topic

    def unsubscribe(self, topic_name: str):
        sub = self._subscriptions.get(topic_name)
        if sub:
            sub.unsubscribe()
            self._subscriptions.pop(topic_name, None)

    def read_latest(
        self,
        topic_name: str,
        collect_sec: float = 0.7,
        timeout_sec: float = 3.0,
        topic_type: Optional[str] = None,
    ) -> Dict[str, Any]:
        """订阅一次，收 collect_sec 秒，返回窗口内**最后一帧**（最接近"当前状态"）。

        为什么不用 `subscribe()` + `unsubscribe()` 做一次性读取：
          ① `subscribe()` 只保留第一条到达的消息——若订阅瞬间客户端/桥接端已积压了旧帧，
             读到的就是旧位姿；
          ② roslibpy 的 `Topic.unsubscribe()` 内部调用 `Ros.off(topic_name)`（不带 callback），
             会把该话题在**本进程内注册的所有回调**一起清掉，别的页面正在用的订阅会被误杀。
        这里改为自建 Topic（`queue_length=1`，桥接端只保留最新一帧），结束时用
        `Ros.off(topic_name, 自己的回调)` 精确摘除，再单独发 unsubscribe 指令。

        返回: {"msg": 最新消息, "frames": 窗口内收到的帧数, "first_stamp": 首帧时间戳,
               "last_stamp": 末帧时间戳}；超时未收到任何消息返回 {"msg": None, "frames": 0, ...}
        """
        if not topic_type:
            topic_type = self._get_topic_type(topic_name)
        if not topic_type:
            raise RuntimeError(f"无法获取话题类型: {topic_name}")

        got = []
        got_lock = threading.Lock()

        def _cb(msg):
            with got_lock:
                got.append((time.monotonic(), msg))

        # queue_length=1：桥接端只排队最新一帧，天然过滤积压的旧数据
        topic = roslibpy.Topic(self.ros, topic_name, topic_type, throttle_rate=0, queue_length=1)
        try:
            topic.subscribe(_cb)
        except Exception as exc:
            raise RuntimeError(f"订阅 {topic_name} 失败: {exc}") from exc

        try:
            start = time.monotonic()
            collect_until = start + max(0.0, float(collect_sec))
            deadline = start + max(0.05, float(timeout_sec))
            while time.monotonic() < deadline:
                time.sleep(0.02)
                with got_lock:
                    has_msg = bool(got)
                # 已经收到数据时，仍多收一会儿，确保拿到的是窗口内最新的一帧
                if has_msg and time.monotonic() >= collect_until:
                    break
            with got_lock:
                frames = len(got)
                if frames:
                    stamps = [self._msg_stamp_secs(m) for _, m in got]
                    stamps = [s for s in stamps if s]
                    last = got[-1][1]
                    return {
                        "msg": last,
                        "frames": frames,
                        "first_stamp": stamps[0] if stamps else None,
                        "last_stamp": stamps[-1] if stamps else None,
                    }
                return {"msg": None, "frames": 0, "first_stamp": None, "last_stamp": None}
        finally:
            # 精确摘除自己的回调（而不是 Ros.off(name) 清空别人的订阅）
            try:
                self.ros.off(topic_name, _cb)
            except Exception:
                log_swallowed("ros/connection.py:read_latest.off")
            try:
                sub_id = getattr(topic, "_subscribe_id", None)
                if sub_id:
                    self.ros.send_on_ready(
                        roslibpy.Message({"op": "unsubscribe", "id": sub_id, "topic": topic_name})
                    )
                topic._subscribe_id = None
            except Exception:
                log_swallowed("ros/connection.py:read_latest.unsubscribe")

    @staticmethod
    def _msg_stamp_secs(msg) -> Optional[float]:
        """从消息的 header.stamp 取 ROS 时间戳（秒，float）；取不到返回 None。"""
        if not isinstance(msg, dict):
            return None
        hdr = msg.get("header")
        if not isinstance(hdr, dict):
            return None
        stamp = hdr.get("stamp")
        if isinstance(stamp, dict):
            secs = stamp.get("secs", stamp.get("sec"))
            nsecs = stamp.get("nsecs", stamp.get("nanosec", 0)) or 0
            try:
                return float(secs) + float(nsecs) / 1e9
            except (TypeError, ValueError):
                return None
        if isinstance(stamp, (int, float)):
            return float(stamp)
        return None

    def _parse_rosservice_request(self, req_tokens):
        if not req_tokens:
            return {}

        req_text = " ".join(req_tokens).strip()
        if not req_text:
            return {}

        # 1) JSON
        try:
            parsed = json.loads(req_text)
            if parsed is None:
                return {}
            if not isinstance(parsed, dict):
                raise ValueError("请求体必须是对象")
            return parsed
        except Exception:
            log_swallowed("ros/connection.py:296")

        # 2) ROS CLI 常见写法: key:=value
        cli_style = {}
        cli_ok = True
        for t in req_tokens:
            if ":=" not in t:
                cli_ok = False
                break
            k, v = t.split(":=", 1)
            k = k.strip()
            if not k:
                cli_ok = False
                break
            # 尝试把值解析为数字/布尔/列表等，否则保留字符串
            try:
                vv = yaml.safe_load(v)
            except Exception:
                vv = v
            cli_style[k] = vv
        if cli_ok:
            return cli_style

        # 3) YAML: 支持 "{arm_type: 1}" 或 "arm_type: 1"
        try:
            parsed = yaml.safe_load(req_text)
            if parsed is None:
                return {}
            if not isinstance(parsed, dict):
                raise ValueError("请求体必须是对象")
            return parsed
        except Exception as e:
            raise ValueError(f"无法解析 service 请求参数: {req_text} ({e})")

    def execute_command(self, command: str, on_output: Callable[[str], None]):
        tokens = shlex.split(command.strip())
        if len(tokens) < 2:
            on_output("命令格式错误")
            return None

        if tokens[0] == "rosservice" and tokens[1] == "call":
            if len(tokens) < 3:
                on_output("用法: rosservice call /service_name '{\"key\":\"value\"}'")
                return None
            service_name = tokens[2]
            req = self._parse_rosservice_request(tokens[3:])
            resp = self.request_service(service_name, req)
            on_output(json.dumps(resp, ensure_ascii=False, indent=2))
            return {"kind": "service_call", "service": service_name}

        if tokens[0] == "rostopic" and tokens[1] == "echo":
            if len(tokens) < 3:
                on_output("用法: rostopic echo /topic_name [--once]")
                return None
            topic_name = tokens[2]
            once = "--once" in tokens

            got_first = {"done": False}

            def _topic_cb(msg: Dict[str, Any]):
                on_output(json.dumps(msg, ensure_ascii=False))
                if once and not got_first["done"]:
                    got_first["done"] = True
                    try:
                        self.unsubscribe(topic_name)
                    except Exception:
                        log_swallowed("ros/connection.py:362")

            topic_type = self.subscribe(topic_name, _topic_cb)
            on_output(f"已订阅: {topic_name} ({topic_type})")
            if once:
                return {"kind": "topic_echo_once", "topic": topic_name, "topic_type": topic_type}
            return {"kind": "topic_echo", "topic": topic_name, "topic_type": topic_type}

        on_output(f"暂不支持命令: {command}")
        return None

    def find_file(self, file_name: str, find_service: str = "/find_file"):
        return self.request_service(find_service, {"file_name": file_name})

    # 注：原 transfer_file() 桩（raise NotImplementedError）已移除。
    # 本项目的文件传输统一走 ssh/sftp_client.SshSftpClient（SFTP），BridgeClient 不负责传输。


class ROSConnection(BridgeClient):
    """兼容旧调用: ROSConnection(master_uri)"""

    def __init__(self, master_uri: str):
        host, port = self._parse_master_uri(master_uri)
        super().__init__(host=host, port=port)
        self.master_uri = master_uri

    @staticmethod
    def _parse_master_uri(master_uri: str):
        if master_uri.startswith("ws://") or master_uri.startswith("wss://"):
            p = urlparse(master_uri)
            return p.hostname or "127.0.0.1", p.port or 9090
        if master_uri.startswith("http://") or master_uri.startswith("https://"):
            p = urlparse(master_uri)
            return p.hostname or "127.0.0.1", 9090
        if ":" in master_uri:
            host, port = master_uri.split(":", 1)
            return host.strip(), int(port.strip())
        return master_uri.strip(), 9090