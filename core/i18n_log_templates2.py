"""第 89 章 · 日志译文表（第二批）。

为什么还要一张新表：`core/i18n_log_templates.py` 是**按当时能看到的语料**写的，
而语料生成器最初只认 `log_print` / `_append_log` 这类**名字里带 log** 的调用，
漏掉了本工程最常见的 `self.log_signal.emit(f"...")` 与 `monitor_log_signal.emit(...)`
（先发信号、由槽函数落到日志框）。补上 `emit` 之后，语料从 775 涨到 1453 条，
暴露出的缺口就是本表内容 —— 全部是**真会进日志框**的句子。

规则与第一批一致：
  * 中文原文为 key；含 `{}` 的是模板（`{}` 运行时当通配），不含的并入 `_EN` 直查表；
  * 大脑 = ORIN，小脑 = PICO（机型名，不译成 Brain / Cerebellum）；
  * 技术名词保留原文：MoveJ / movej_by_path / ROSBridge / rosbridge / SSH / SFTP /
    BrainSense / Humanode / sdktools / Docker / TTS / YAML / PDF / RealSense / USB /
    Force / zeroOffset / rospack / rostopic / arm_type / catkin / tar；
  * 占位符数量必须与中文一致，否则 `_fill_template` 会判定错位并放弃翻译。

表按日志级别分批存放（ERR / INFO / OK / WARN / 状态词），便于比对定位。
"""

# ── [ERR] / [ERROR] / [DEBUG] / [HINT] / [REQ] / [ROS*] / [SSH*] ───────────
EN_LOG_TPL2 = {

    "- {} | SN={} | 端口={} [{}]":
        "- {} | SN={} | port={} [{}]",

    # ── MoveJ / 标定 / 运动 ──
    "MoveJ 移动失败":
        "MoveJ move failed",
    "[ERR] MoveJ 未确认成功（未收到 success: true），已中止后续标定":
        "[ERR] MoveJ not confirmed (no success: true received); calibration aborted",
    "[ERR] MoveJ 移动失败: {}":
        "[ERR] MoveJ move failed: {}",
    "[ERR] MoveJ 移动失败，请检查 SSH(小脑) 连接及中间件服务状态":
        "[ERR] MoveJ move failed; check the SSH (PICO) connection and the middleware service",
    "[ERR] movej单步失败: {}\n{}":
        "[ERR] movej single-step failed: {}\n{}",
    "[ERR] movej单步异常: {} -> {}":
        "[ERR] movej single-step error: {} -> {}",
    "[OK] movej单步完成: {}":
        "[OK] movej single-step done: {}",
    "[REQ] movej单步: {} {} -> {}":
        "[REQ] movej single-step: {} {} -> {}",
    "[ERR] {} 未找到 movej 服务: arm_type={}":
        "[ERR] No movej service for {}: arm_type={}",
    "[ERR] {} 未找到可用服务(movej / movej_by_path): arm_type={}":
        "[ERR] No available service for {} (movej / movej_by_path): arm_type={}",
    "[ERR] 未找到 movej_by_path 服务: arm_type={}":
        "[ERR] movej_by_path service not found: arm_type={}",
    "[ERR] 不支持的 MoveJ 部位「{}」，可用：左臂 / 右臂 / 双臂 / 脖子 / 腰部 / 升降 / 全身":
        "[ERR] Unsupported MoveJ part \"{}\"; available: Left Arm / Right Arm / Dual Arms / "
        "Neck / Waist / Lift / Whole Body",
    "[INFO] MoveJ 部位「{}」→ 服务 {}":
        "[INFO] MoveJ part \"{}\" -> service {}",
    "[OK] MoveJ执行完成({})":
        "[OK] MoveJ finished ({})",
    "[OK] MoveJ执行完成({}, SSH)":
        "[OK] MoveJ finished ({}, SSH)",
    "[ERR] 动作{} 不是全身(arm_type={})，无法导出 dance-yaml":
        "[ERR] Action {} is not whole-body (arm_type={}); cannot export dance-yaml",
    "[ERR] 动作序列执行异常: {}":
        "[ERR] Action sequence error: {}",
    "[ERR] 异步执行失败: {}":
        "[ERR] Async execution failed: {}",
    "[ERR] 归位失败: {}":
        "[ERR] Homing failed: {}",
    "[ERR] 归位失败: {} -> {}":
        "[ERR] Homing failed: {} -> {}",
    "[OK] 归位完成: {} [{}] -> {}":
        "[OK] Homing finished: {} [{}] -> {}",
    "[OK] 归位成功: {} [{}] -> {}":
        "[OK] Homing succeeded: {} [{}] -> {}",
    "[REQ] 归位(ros): part={}, service={}":
        "[REQ] Homing (ros): part={}, service={}",
    "[INFO] 使用 SSH(小脑) 归位":
        "[INFO] Homing via SSH (PICO)",
    "[INFO] 正在通过 MoveJ 将双臂移动到标定点位...":
        "[INFO] Moving both arms to the calibration pose via MoveJ...",
    "[OK] 双臂已到达标定点位":
        "[OK] Both arms reached the calibration pose",
    "[INFO] 等待 5 秒，确保双臂稳定到达目标位置...":
        "[INFO] Waiting 5 s for both arms to settle at the target...",
    "[INFO] 请观察关节回零是否正常":
        "[INFO] Check that the joints return to zero correctly",
    "[INFO] 请进入步骤3保存并验证参数":
        "[INFO] Go to Step 3 to save and verify the parameters",
    "[INFO] 请进入步骤5验证结果":
        "[INFO] Go to Step 5 to verify the result",

    # ── SSH / 连接 / 链路 ──
    "SSH单次刷新":
        "SSH single refresh",
    "[ERR] SSH {} 未连接，请先在「连接」页建立连接":
        "[ERR] SSH {} is not connected; establish the connection on the Connect page first",
    "[ERR] SSH 连接失败: {}":
        "[ERR] SSH connection failed: {}",
    "[ERR] SSH(大脑) 连接失败: {}":
        "[ERR] SSH (ORIN) connection failed: {}",
    "[ERR] SSH(小脑) 断开失败: {}":
        "[ERR] Failed to disconnect SSH (PICO): {}",
    "[ERR] 大脑 SSH 未连接":
        "[ERR] ORIN SSH is not connected",
    "[ERR] 小脑 SSH 未连接":
        "[ERR] PICO SSH is not connected",
    "[ERR] 大脑SSH未连接，位姿估计采样已停止":
        "[ERR] ORIN SSH is not connected; pose-estimation sampling stopped",
    "[OK] SSH/SFTP(小脑) 已通过大脑跳转连接（链路：本机 → 大脑 → 小脑）":
        "[OK] SSH/SFTP (PICO) connected through ORIN (path: local -> ORIN -> PICO)",
    "[SSH命令] {}":
        "[SSH cmd] {}",
    "[SSH返回] {}":
        "[SSH out] {}",
    "[SSH错误] {}":
        "[SSH err] {}",
    "[SSH异常] {}":
        "[SSH error] {}",
    "[WARN] 未连接 SSH(大脑)，跳过 Orin/中间件版本采集":
        "[WARN] SSH (ORIN) is not connected; skipping ORIN/middleware version collection",
    "[WARN] 未连接 SSH(小脑)，跳过 Pico 版本/IP/音频采集":
        "[WARN] SSH (PICO) is not connected; skipping PICO version/IP/audio collection",

    # ── ROSBridge / ROS 调用 ──
    "[ERR] ROS 断开失败: {}":
        "[ERR] Failed to disconnect ROS: {}",
    "[ERR] ROSBridge 未连接，无法发布底盘控制指令":
        "[ERR] ROSBridge is not connected; cannot publish base control commands",
    "[ERR] ROSBridge 未连接，无法发送急停指令":
        "[ERR] ROSBridge is not connected; cannot send an emergency-stop command",
    "[ERR] 请先连接 ROSBridge":
        "[ERR] Connect ROSBridge first",
    "[ERR] 发布 Twist 失败: {}":
        "[ERR] Failed to publish Twist: {}",
    "[ERR] 急停服务调用失败: {}":
        "[ERR] Emergency-stop service call failed: {}",
    "[OK] 急停服务调用成功: {}":
        "[OK] Emergency-stop service call succeeded: {}",
    "[ROS请求] {} -> {}":
        "[ROS req] {} -> {}",
    "[ROS响应] {} <- {}":
        "[ROS res] {} <- {}",
    "[ROS错误] {} -> {}":
        "[ROS err] {} -> {}",
    "[WARN] ROSBridge 取话题列表失败: {}":
        "[WARN] Failed to get the topic list from ROSBridge: {}",
    "[WARN] 订阅关节状态失败: {}":
        "[WARN] Failed to subscribe to joint states: {}",
    "[WARN] 订阅机器人状态话题失败: {}，改用 SSH 读取":
        "[WARN] Failed to subscribe to the robot state topic: {}; falling back to SSH",
    "[WARN] 订阅 TCP 话题失败 {}":
        "[WARN] Failed to subscribe to the TCP topic {}",
    "[INFO] 已订阅机器人状态话题 {}（类型 {}）":
        "[INFO] Subscribed to the robot state topic {} (type {})",
    "[OK] 订阅成功，话题类型: {}":
        "[OK] Subscribed; topic type: {}",
    "[ERR] 未取到任何 ROS 话题（来源 {}），请确认 rosbridge / ROS 环境是否就绪（可在命令页试 `rostopic list`）":
        "[ERR] No ROS topic obtained (source {}); make sure rosbridge / ROS is up "
        "(try `rostopic list` on the command page)",
    "[INFO] 步骤8：话题 {} 类型={}":
        "[INFO] Step 8: topic {} type={}",
    "[OK] 话题/服务列表已刷新":
        "[OK] Topic/service list refreshed",

    # ── 视觉 / 相机 / 图像 ──
    "[ERR] {} 是压缩深度流（compressedDepth），本页只能解 sensor_msgs/Image 与 sensor_msgs/CompressedImage，请改选同一路相机的 image_raw 话题":
        "[ERR] {} is a compressed depth stream (compressedDepth); this page only decodes "
        "sensor_msgs/Image and sensor_msgs/CompressedImage — switch to the image_raw topic "
        "of the same camera",
    "[ERR] 图像解析失败: {}":
        "[ERR] Failed to decode image: {}",
    "[ERR] 刷新相机话题失败: {}":
        "[ERR] Failed to refresh camera topics: {}",
    "[ERR] 相机设备检查失败: {}":
        "[ERR] Camera device check failed: {}",
    "[ERR] 视觉检测订阅失败: {}":
        "[ERR] Vision detection subscription failed: {}",
    "[ERR] 步骤8启动异常: {}":
        "[ERR] Step 8 start error: {}",
    "[ERR] 步骤8图像解析失败({}): {}":
        "[ERR] Step 8: image decoding failed ({}): {}",
    "[ERR] 步骤8未完成：未收到{}图像":
        "[ERR] Step 8 incomplete: no {} image received",
    "[ERR] 步骤8相机订阅启动失败: {}":
        "[ERR] Step 8: failed to start camera subscription: {}",
    "[ERR] 步骤8：ROSBridge 未连接":
        "[ERR] Step 8: ROSBridge is not connected",
    "[ERR] 步骤8：没有成功订阅任何话题":
        "[ERR] Step 8: no topic was subscribed successfully",
    "[ERR] 步骤8：订阅 {} 失败: {}":
        "[ERR] Step 8: failed to subscribe {}: {}",
    "[INFO] 步骤8：rosbridge 话题清单共 {} 个，用于判断腕部相机是否存在":
        "[INFO] Step 8: rosbridge returned {} topics (used to detect wrist cameras)",
    "[INFO] 步骤8：已订阅 {}":
        "[INFO] Step 8: subscribed {}",
    "[INFO] 步骤8：开始订阅相机话题，机型={}":
        "[INFO] Step 8: subscribing to camera topics, model={}",
    "[INFO] 步骤8：待订阅话题={}":
        "[INFO] Step 8: topics to subscribe={}",
    "[INFO] 步骤8：未检测到{}话题 {}（选配），已隐藏对应窗口":
        "[INFO] Step 8: no {} topic {} detected (optional); its window was hidden",
    "[INFO] 步骤8：正在刷新可选相机话题...":
        "[INFO] Step 8: refreshing available camera topics...",
    "[INFO] 步骤8：正在停止相机订阅...":
        "[INFO] Step 8: stopping camera subscription...",
    "[INFO] 步骤8：相机订阅已在运行":
        "[INFO] Step 8: camera subscription is already running",
    "[INFO] 步骤8：相机订阅未在运行":
        "[INFO] Step 8: camera subscription is not running",
    "[OK] 步骤8: 相机图像检测已确认 ({})":
        "[OK] Step 8: camera image detection confirmed ({})",
    "[OK] 步骤8收到「{}」画面: {}":
        "[OK] Step 8: received \"{}\" frame: {}",
    "[OK] 步骤8相机订阅已停止":
        "[OK] Step 8: camera subscription stopped",
    "[OK] 步骤8相机订阅已启动":
        "[OK] Step 8: camera subscription started",
    "[WARN] 步骤8：未启用任何相机检测":
        "[WARN] Step 8: no camera detection enabled",
    "[WARN] 步骤8：话题清单查询失败({})，腕部相机按「收到画面才显示」处理":
        "[WARN] Step 8: topic list query failed ({}); wrist cameras will appear only after a frame arrives",
    "[WARN] 6 秒内没有收到 {} 的图像帧：该话题可能没有发布（可在「命令」页执行 rostopic hz {} 确认），或消息类型不对。已停止本次采样":
        "[WARN] No frame from {} within 6 s: the topic may not be publishing "
        "(run `rostopic hz {}` on the Command page to check) or the message type is wrong. "
        "Sampling stopped",
    "[WARN] 压缩帧解码失败（{}），退回未压缩重新订阅 （带宽会明显变大，建议改选 .../compressed 话题）":
        "[WARN] Failed to decode the compressed frame ({}); resubscribing uncompressed "
        "(bandwidth will rise sharply — prefer a .../compressed topic)",
    "[WARN] 取消订阅异常({}): {}":
        "[WARN] Unsubscribe error ({}): {}",
    "[WARN] 当前选中的 {} 不在机器人当前话题列表里（相机可能没启动，或名字不对），请从下拉框改选；勾选「显示全部话题」可核对真实话题名":
        "[WARN] The selected {} is not in the robot's topic list (camera may be off, or the "
        "name is wrong); pick another one from the drop-down — tick \"Show all topics\" to "
        "see the real names",
    "[WARN] 未从机器人上取到图像话题：可在下拉框中手动输入话题名，或勾选「显示全部话题」核对话题是否真的存在":
        "[WARN] No image topic obtained from the robot: type the topic name manually, or tick "
        "\"Show all topics\" to verify it exists",
    "[WARN] 未查到 {} 的消息类型（该话题可能当前没有发布 / rosapi 无响应），按话题名推断为 {} 继续订阅":
        "[WARN] Message type of {} unknown (topic may be idle / rosapi not responding); "
        "inferred {} from the name and subscribed anyway",
    "[WARN] 话题类型查询失败({}): {}":
        "[WARN] Topic type query failed ({}): {}",
    "[WARN] 未检测到 /dev/video* 设备":
        "[WARN] No /dev/video* device detected",
    "[WARN] 未压缩图像会把网络打满：640×480×3 在 10 fps 下约 321 Mbps，千兆网被挤满后 WebSocket 阻塞，就会看到「过一会儿提示连接断开」。建议改选同一相机的 .../compressed 话题，或把预览帧率降到 5 fps":
        "[WARN] Uncompressed images saturate the link: 640x480x3 at 10 fps is about 321 Mbps; "
        "once the gigabit link is full the WebSocket blocks and you will see "
        "\"disconnected\" after a while. Prefer the .../compressed topic of the same camera, "
        "or drop the preview rate to 5 fps",
    "[INFO] 视觉检测已订阅 {}，等待首帧...":
        "[INFO] Vision detection subscribed to {}; waiting for the first frame...",
    "[INFO] 连续采样已订阅 {}，点击\"结束采样\"停止":
        "[INFO] Continuous sampling subscribed to {}; click \"End sampling\" to stop",
    "[INFO] 连续采样中：收到 {} 帧 / 显示 {} 帧 / 落盘 {} 张（桥接端节流 {} fps，落盘 1 张/秒）":
        "[INFO] Sampling: {} frames received / {} displayed / {} saved "
        "(bridge throttled to {} fps, saving 1 per second)",
    "[OK] 已结束采样: {}（本次显示 {} 帧、落盘 {} 张）":
        "[OK] Sampling ended: {} ({} frames displayed, {} saved)",
    "[OK] 已保存视觉帧: {}":
        "[OK] Vision frame saved: {}",
    "[OK] 已刷新可选相机图像话题 {} 路（机器人上共 {} 个话题{}）；可在「搜索」框里按关键字过滤，勾选「显示全部话题」可看未识别为图像的条目":
        "[OK] Refreshed {} image topics ({} topics on the robot{}); filter by keyword in the "
        "Search box, and tick \"Show all topics\" to include entries not recognised as images",
    "[INFO] 已上传 {} 个文件 ({}MB)...":
        "[INFO] Uploaded {} files ({} MB)...",

    # ── Force / 六维力 / TTS / 音频 ──
    "[ERR] 步骤5：Force检测启动失败: {}":
        "[ERR] Step 5: failed to start Force detection: {}",
    "[ERR] 步骤5：请先连接 ROSBridge":
        "[ERR] Step 5: connect ROSBridge first",
    "[ERR] 步骤5：采集Force {} 失败: {}":
        "[ERR] Step 5: Force {} capture failed: {}",
    "[ERR] 步骤6Force XYZ 计算失败: {}":
        "[ERR] Step 6: Force XYZ computation failed: {}",
    "[ERR] 步骤6Force基线采集失败: {}":
        "[ERR] Step 6: Force baseline capture failed: {}",
    "[ERR] 步骤6Force基线采集失败: 请先连接 ROSBridge 或 SSH(小脑)":
        "[ERR] Step 6: Force baseline capture failed — connect ROSBridge or SSH (PICO) first",
    "[ERR] 步骤6Force检测启动失败: {}":
        "[ERR] Step 6: failed to start Force detection: {}",
    "[ERR] 步骤6Force检测启动失败: 请先连接 ROSBridge 或 SSH(小脑)":
        "[ERR] Step 6: failed to start Force detection — connect ROSBridge or SSH (PICO) first",
    "[ERR] 步骤6Force解析失败({}): {}":
        "[ERR] Step 6: Force parsing failed ({}): {}",
    "[ERR] 步骤6配置六维力传感器失败: {}":
        "[ERR] Step 6: failed to configure the 6-axis force sensor: {}",
    "[ERR] 步骤6配置失败: 请先连接 SSH(小脑)":
        "[ERR] Step 6: configuration failed — connect SSH (PICO) first",
    "[ERR] 步骤6：TTS服务调用失败: {}":
        "[ERR] Step 6: TTS service call failed: {}",
    "[ERR] 步骤6：请先采集基线和检测值":
        "[ERR] Step 6: capture the baseline and the measured value first",
    "[ERR] 步骤6：音量设置失败: {}":
        "[ERR] Step 6: failed to set volume: {}",
    "[ERR] 步骤7停止异常: {}":
        "[ERR] Step 7 stop error: {}",
    "[INFO] 步骤4：已停止手指压力采集":
        "[INFO] Step 4: finger pressure capture stopped",
    "[INFO] 步骤4：已开启手指压力采集":
        "[INFO] Step 4: finger pressure capture started",
    "[INFO] 步骤5：开始Force检测":
        "[INFO] Step 5: starting Force detection",
    "[INFO] 步骤5：已停止Force检测":
        "[INFO] Step 5: Force detection stopped",
    "[INFO] 步骤5：开始采集Force {}":
        "[INFO] Step 5: capturing Force {}",
    "[INFO] 步骤6Force基线采集使用 SSH(小脑)":
        "[INFO] Step 6: Force baseline capture uses SSH (PICO)",
    "[INFO] 步骤6Force检测已在运行":
        "[INFO] Step 6: Force detection is already running",
    "[INFO] 步骤6已停止 Force 检测":
        "[INFO] Step 6: Force detection stopped",
    "[INFO] 步骤6开始配置六维力传感器: {}":
        "[INFO] Step 6: configuring the 6-axis force sensor: {}",
    "[INFO] 步骤6开始采集 Force 基线":
        "[INFO] Step 6: capturing the Force baseline",
    "[INFO] 步骤6配置目标用户: {}":
        "[INFO] Step 6: configuring the target user: {}",
    "[INFO] 步骤6：开始TTS语音播报 — 文本=\"{}\"，播放={}":
        "[INFO] Step 6: starting TTS playback — text=\"{}\", play={}",
    "[INFO] 步骤6：设置音量 — volume={}":
        "[INFO] Step 6: setting volume — volume={}",
    "[OK] 步骤5：已采集Force {} 值":
        "[OK] Step 5: Force {} value captured",
    "[OK] 步骤6Force XYZ 偏差计算完成":
        "[OK] Step 6: Force XYZ deviation computed",
    "[OK] 步骤6Force基线采集完成: {}":
        "[OK] Step 6: Force baseline captured: {}",
    "[OK] 步骤6六维力传感器已启用（未自动重启中间件）":
        "[OK] Step 6: 6-axis force sensor enabled (middleware not restarted automatically)",
    "[OK] 步骤6已开始监听双手 Force XYZ":
        "[OK] Step 6: listening to Force XYZ on both hands",
    "[OK] 步骤6已开始监听双手 Force XYZ(SSH脚本)":
        "[OK] Step 6: listening to Force XYZ on both hands (SSH script)",
    "[OK] 步骤6：TTS服务调用成功 — {}":
        "[OK] Step 6: TTS service call succeeded — {}",
    "[OK] 步骤6：音量设置成功 — {}":
        "[OK] Step 6: volume set — {}",
    "[WARN] 请输入TTS文本":
        "[WARN] Enter the TTS text",
    "[WARN] 请输入音量值":
        "[WARN] Enter a volume value",
    "[REQ] TTS服务: /zj_humanoid/audio/tts_service {}":
        "[REQ] TTS service: /zj_humanoid/audio/tts_service {}",
    "[REQ] 音量服务: /zj_humanoid/audio/speaker/set_volume {}":
        "[REQ] Volume service: /zj_humanoid/audio/speaker/set_volume {}",
    "[INFO] 音频设备: {}":
        "[INFO] Audio device: {}",
    "[WARN] Force监听SSH读取失败({}): {}":
        "[WARN] Force monitor: SSH read failed ({}): {}",
    "[WARN] 压力监听SSH读取失败({}): {}":
        "[WARN] Pressure monitor: SSH read failed ({}): {}",
    "[ERR] 启动手部压力监听失败: {}":
        "[ERR] Failed to start hand pressure monitoring: {}",
    "[INFO] 已停止双手压力监听":
        "[INFO] Hand pressure monitoring stopped",
    "[OK] 已开始监听双手手部压力传感器":
        "[OK] Started listening to hand pressure sensors on both hands",
    "[OK] 已开始监听双手手部压力传感器(SSH脚本)":
        "[OK] Started listening to hand pressure sensors on both hands (SSH script)",
    "[INFO] 手部压力监听已在运行":
        "[INFO] Hand pressure monitoring is already running",
    "[INFO] 手部关节状态：{}（消息未带 header.stamp，无法校验新鲜度）":
        "[INFO] Hand joint state: {} (no header.stamp, freshness cannot be verified)",
    "[INFO] 手部关节状态：{}，最新帧 stamp={}（与本机时钟相差 {}s，机器人/上位机时钟可能不同步，无法据此判断新旧）":
        "[INFO] Hand joint state: {}, latest stamp={} ({}s off the local clock — robot and host "
        "may not be time-synced, so freshness is inconclusive)",
    "[INFO] 手部关节状态：{}，最新帧距今 {}s":
        "[INFO] Hand joint state: {}, latest frame {}s old",
    "[WARN] 最新一帧已过期 {}s（阈值 {}s）：读到的是历史位姿，请确认手部节点仍在发布（rostopic hz /zj_humanoid/hand/joint_states）":
        "[WARN] Latest frame is {}s old (threshold {}s): the pose is stale; make sure the hand "
        "node is still publishing (`rostopic hz /zj_humanoid/hand/joint_states`)",

    # ── 关节 / 标定 / 限位 ──
    "[ERR] 关节状态缺少 {}/{} 个关节（{}），为避免把缺失关节当成零位回填后误执行，已取消回填。":
        "[ERR] Joint state is missing {}/{} joints ({}); refill cancelled so that missing "
        "joints are not treated as zero and executed by mistake.",
    "[ERR] 处理关节数据异常: {}":
        "[ERR] Joint data error: {}",
    "[ERR] 记录失败，缺少关节数据: {}":
        "[ERR] Recording failed; joint data missing: {}",
    "[ERR] 请至少选择一个关节":
        "[ERR] Select at least one joint",
    "[ERR] 限位测量失败: {}":
        "[ERR] Limit measurement failed: {}",
    "[ERR] 零位标定失败: {}":
        "[ERR] Zero calibration failed: {}",
    "[OK] 限位测量完成":
        "[OK] Limit measurement finished",
    "[OK] 零位标定完成":
        "[OK] Zero calibration finished",
    "[WARN] 关节名称未匹配（收到样例: {}）":
        "[WARN] Joint names did not match (sample received: {})",
    "[WARN] 关节状态缓存已过期 {}s（阈值 {}s），已忽略缓存并改用实时订阅":
        "[WARN] Joint state cache is {}s old (threshold {}s); ignored it and switched to a live "
        "subscription",
    "[INFO] 已加载动作序列: model={}, count={}":
        "[INFO] Action sequences loaded: model={}, count={}",

    # ── 出厂测试 / 用例 ──
    "[DEBUG] 点击测试用例: {}":
        "[DEBUG] Test case clicked: {}",
    "[DEBUG] 详细错误:\n{}":
        "[DEBUG] Details:\n{}",
    "[DEBUG] 镜像检测结果: {}":
        "[DEBUG] Image detection result: {}",
    "[ERROR] 读取日志失败: {}":
        "[ERROR] Failed to read the log: {}",
    "[ERR] 测试用例执行失败: {}":
        "[ERR] Test case failed: {}",
    "[OK] 测试用例执行完成: {}":
        "[OK] Test case finished: {}",
    "[ERR] 运行 Humanode Demo 失败: {}":
        "[ERR] Failed to run the Humanode Demo: {}",
    "[OK] Humanode Demo 运行完成，容器: {}":
        "[OK] Humanode Demo finished; container: {}",
    "[WARN] 灵巧手测试退出码: {}":
        "[WARN] Dexterous-hand test exit code: {}",
    "[OK] 灵巧手测试通过":
        "[OK] Dexterous-hand test passed",
    "[ERR] 手指单步调试失败: {}":
        "[ERR] Finger single-step debugging failed: {}",
    "[ERR] 手指测试失败: {}":
        "[ERR] Finger test failed: {}",
    "[ERR] 手指目标格式错误: {}":
        "[ERR] Finger target has an invalid format: {}",
    "[ERR] {} 手指执行失败: {}":
        "[ERR] {} finger execution failed: {}",
    "[OK] {} 手指执行完成: {}":
        "[OK] {} finger execution finished: {}",
    "[OK] 手指单步调试完成({})":
        "[OK] Finger single-step debugging finished ({})",
    "[OK] 手指单步调试完成({}, SSH)\n{}\n{}":
        "[OK] Finger single-step debugging finished ({}, SSH)\n{}\n{}",
    "[OK] 手指测试执行完成({})":
        "[OK] Finger test finished ({})",
    "[OK] 手指测试执行完成({}, SSH) -> {}":
        "[OK] Finger test finished ({}, SSH) -> {}",
    "[WARN] 已有测试用例正在执行，请稍后再试":
        "[WARN] A test case is already running; try again later",
    "[INFO] 已请求停止 MoveJ 测试":
        "[INFO] Requested to stop the MoveJ test",
    "[INFO] 已请求停止灵巧手测试":
        "[INFO] Requested to stop the dexterous-hand test",
    "上肢 MoveJ 出厂测试 — 计划执行 {} 遍":
        "[INFO] Upper-limb MoveJ factory test — {} round(s) planned",
    "[INFO] 开始第 {}/{} 轮: {}":
        "[INFO] Round {}/{} started: {}",
    "[INFO] 第{}轮 {}/{} {}: {} time={}s {} service={}":
        "[INFO] Round {} {}/{} {}: {} time={}s {} service={}",
    "[INFO] 第{}轮 {}/{} {}: 手指动作({})":
        "[INFO] Round {} {}/{} {}: finger action ({})",
    "[OK] 第 {} 遍通过":
        "[OK] Round {} passed",
    "[WARN] 第 {} 遍未通过":
        "[WARN] Round {} failed",
    "[OK] 步骤1: 系统软件模块检查完成":
        "[OK] Step 1: system software module check passed",
    "[ERR] 步骤1执行失败: {}":
        "[ERR] Step 1 failed: {}",
    "[WARN] 步骤1: 部分版本信息获取失败":
        "[WARN] Step 1: some version information could not be fetched",
    "[INFO] 切换到步骤{}":
        "[INFO] Switched to Step {}",
    "[OK] 步骤{}: {}":
        "[OK] Step {}: {}",

    # ── 容器 / Docker / SDK 部署 ──
    "[ERR] Docker 镜像构建失败: {}":
        "[ERR] Docker image build failed: {}",
    "[ERR] Docker 镜像构建完成但未检测到镜像":
        "[ERR] Docker image build finished but no image was found",
    "[OK] Docker 镜像构建成功":
        "[OK] Docker image built successfully",
    "[OK] run1.sh 执行完成":
        "[OK] run1.sh finished",
    "[INFO] 开始执行 docker/run1.sh 创建容器: {}":
        "[INFO] Running docker/run1.sh to create the container: {}",
    "[INFO] 容器就绪: {}":
        "[INFO] Container ready: {}",
    "[INFO] 容器已在运行: {}":
        "[INFO] Container already running: {}",
    "[INFO] 容器当前状态={}，开始执行: docker start {}":
        "[INFO] Container state={}; running: docker start {}",
    "[INFO] 等待容器创建完成...":
        "[INFO] Waiting for the container to be created...",
    "[INFO] 扫描到 {} 个目录挂载到容器":
        "[INFO] {} directories mounted into the container",
    "[INFO] 在容器内找到安装器: {}":
        "[INFO] Installer found inside the container: {}",
    "[INFO] 容器内未检测到 MotionExecuteAction，开始安装中间件":
        "[INFO] MotionExecuteAction not found in the container; installing the middleware",
    "[OK] MotionExecuteAction 相关消息安装完成":
        "[OK] MotionExecuteAction messages installed",
    "[OK] 容器内已存在 MotionExecuteAction，无需安装":
        "[OK] MotionExecuteAction already present in the container; nothing to install",
    "[OK] 容器已创建: {}":
        "[OK] Container created: {}",
    "[OK] 已保存容器文件: {}:{}":
        "[OK] Container file saved: {}:{}",
    "[OK] 已打开容器文件: {}:{}":
        "[OK] Container file opened: {}:{}",
    "[OK] 已读取 docker ps -a，共 {} 个容器":
        "[OK] Read docker ps -a; {} containers",
    "[WARN] 容器内未找到中间件安装器: {}":
        "[WARN] Middleware installer not found in the container: {}",
    "[INFO] 本地未找到 test_rosenv 镜像，开始构建: {}":
        "[INFO] No local test_rosenv image; building: {}",
    "[INFO] 机器人上未找到 test_rosenv Docker 镜像，开始自动构建...":
        "[INFO] No test_rosenv Docker image on the robot; building it automatically...",
    "[INFO] 已存在 test_rosenv 镜像，跳过构建":
        "[INFO] test_rosenv image already exists; skipping the build",
    "[INFO] 发现镜像 {}，创建 R3 标签别名":
        "[INFO] Image {} found; creating the R3 tag alias",
    "[OK] 已创建 test_rosenv:R3 标签":
        "[OK] test_rosenv:R3 tag created",
    "[INFO] Docker 镜像: test_rosenv:R4":
        "[INFO] Docker image: test_rosenv:R4",
    "[INFO] Docker 镜像: {}":
        "[INFO] Docker image: {}",
    "[INFO] 构建可能需要 5-10 分钟，请耐心等待...":
        "[INFO] The build may take 5-10 minutes; please wait...",
    "[INFO] 这可能需要 5-10 分钟，请耐心等待...":
        "[INFO] This may take 5-10 minutes; please wait...",
    "[INFO] 尝试重新编译容器工作空间...":
        "[INFO] Rebuilding the container workspace...",
    "[INFO] 小脑 基础镜像={} 软件集={}":
        "[INFO] PICO base image={} package set={}",
    "[INFO] 小脑 局域网 IP: {}":
        "[INFO] PICO LAN IP: {}",
    "[ERR] 创建工作空间失败: {}":
        "[ERR] Failed to create the workspace: {}",
    "[ERR] {}失败（目录 {}）":
        "[ERR] {} failed (directory {})",
    "[ERR] 重启SDK失败: {}":
        "[ERR] Failed to restart the SDK: {}",
    "[OK] SDK重启完成":
        "[OK] SDK restarted",
    "[INFO] 正在重启 SDK...":
        "[INFO] Restarting the SDK...",
    "[ERR] rospack 找不到 wrist_force_control，请检查包是否在 src/ 下":
        "[ERR] rospack cannot find wrist_force_control; check that the package lives under src/",
    "[WARN] 未匹配到常见外设关键字":
        "[WARN] No common peripheral keyword matched",
    "[WARN] 未检测到常见串口设备":
        "[WARN] No common serial device detected",
    "[WARN] 未检测到 UP 状态的非容器网卡":
        "[WARN] No non-container network interface in the UP state",
    "[WARN] lsusb 输出错误: {}":
        "[WARN] lsusb returned an error: {}",
    "[WARN] 网络检查输出错误: {}":
        "[WARN] Network check returned an error: {}",
    "[WARN] 探测大脑 SDK 目录失败: {}":
        "[WARN] Failed to probe the ORIN SDK directory: {}",
    "[ERR] 未找到大脑 SDK 目录，碰撞恢复已中止（未对机器人下发任何指令）":
        "[ERR] ORIN SDK directory not found; collision recovery aborted (no command was sent)",
    "[ERR] 未找到 BrainSense_Naviai-main 目录，请先克隆到本地":
        "[ERR] BrainSense_Naviai-main not found; clone it locally first",
    "[ERR] 未找到 Humanode_Naviai-main 目录，请先克隆到本地":
        "[ERR] Humanode_Naviai-main not found; clone it locally first",
    "[INFO] 大脑未检测到 BrainSense，开始部署...":
        "[INFO] BrainSense not found on ORIN; starting deployment...",
    "[INFO] 大脑未检测到 Humanode，开始部署...":
        "[INFO] Humanode not found on ORIN; starting deployment...",
    "[OK] 大脑已存在 BrainSense":
        "[OK] BrainSense already present on ORIN",
    "[OK] Humanode 部署完成":
        "[OK] Humanode deployed",
    "[INFO] 本地 BrainSense: {}":
        "[INFO] Local BrainSense: {}",
    "[INFO] 本地 Humanode: {}":
        "[INFO] Local Humanode: {}",
    "[INFO] 大脑 SDK 目录{}: {}":
        "[INFO] ORIN SDK directory {}: {}",
    "[INFO] 正在上传 BrainSense 到 大脑（排除 data/.venv/__pycache__），请稍候...":
        "[INFO] Uploading BrainSense to ORIN (skipping data/.venv/__pycache__), please wait...",
    "[INFO] 正在上传 Humanode 到 大脑，请稍候（首次部署可能需要几分钟）...":
        "[INFO] Uploading Humanode to ORIN, please wait (the first deployment may take minutes)...",
    "[INFO] 正在上传 {} 到机器人...":
        "[INFO] Uploading {} to the robot...",
    "[OK] BrainSense 上传完成：{} 个文件，共 {}MB":
        "[OK] BrainSense uploaded: {} files, {} MB total",
    "[WARN] 字体文件不存在: {}":
        "[WARN] Font file does not exist: {}",
    "[WARN] 字体注册失败: {} - {}":
        "[WARN] Font registration failed: {} - {}",
    "[INFO] 中文字体注册成功: {}":
        "[INFO] Font registered: {}",
    "[INFO] 使用 Python: {}":
        "[INFO] Using Python: {}",
    "[INFO] 使用 pip 安装依赖...":
        "[INFO] Installing dependencies with pip...",
    "[INFO] 使用 uv pip 安装依赖...":
        "[INFO] Installing dependencies with uv pip...",
    "[INFO] 确定 Python 环境...":
        "[INFO] Resolving the Python environment...",
    "[INFO] CUDA 版本: {}":
        "[INFO] CUDA version: {}",
    "[INFO] cuDNN 版本: {}":
        "[INFO] cuDNN version: {}",
    "[OK] Video设备: {}":
        "[OK] Video device: {}",
    "[OK] 依赖检查完成":
        "[OK] Dependency check finished",
    "[OK] 在{}上枚举到 {} 个 Intel USB 视频设备":
        "[OK] Found {} Intel USB video devices on {}",
    "[INFO] 在{}上枚举 RealSense…":
        "[INFO] Enumerating RealSense on {}...",
    "[INFO] 未检测到 RealSense 设备":
        "[INFO] No RealSense device detected",
    "[ERR] RealSense检查失败: {}":
        "[ERR] RealSense check failed: {}",
    "[ERR] USB检查失败: {}":
        "[ERR] USB check failed: {}",
    "[ERR] 串口检查失败: {}":
        "[ERR] Serial port check failed: {}",
    "[ERR] 网络接口检查失败: {}":
        "[ERR] Network interface check failed: {}",
    "[ERR] 外设检查异常: {}":
        "[ERR] Peripheral check error: {}",
    "[WARN] {} sysfs 枚举失败: {}":
        "[WARN] {} sysfs enumeration failed: {}",

    # ── 版本 / 报告 / 配置读写 ──
    "[ERR] PDF 构建失败: {}":
        "[ERR] PDF build failed: {}",
    "[INFO] PDF 输出路径: {}":
        "[INFO] PDF output path: {}",
    "[OK] PDF报告已保存: {}":
        "[OK] PDF report saved: {}",
    "[OK] 报告已保存: {}":
        "[OK] Report saved: {}",
    "[ERR] 保存报告失败: {}":
        "[ERR] Failed to save the report: {}",
    "[WARN] PDF JSON 附件保存失败: {}":
        "[WARN] Failed to save the PDF JSON attachment: {}",
    "[WARN] PDF报告生成失败: {}":
        "[WARN] Failed to generate the PDF report: {}",
    "[ERR] 保存参数失败: {}":
        "[ERR] Failed to save parameters: {}",
    "[ERR] 保存标零参数失败: {}":
        "[ERR] Failed to save zero-offset parameters: {}",
    "[ERR] 同步参数失败: {}":
        "[ERR] Failed to sync parameters: {}",
    "[OK] 参数保存完成":
        "[OK] Parameters saved",
    "[OK] 参数同步完成":
        "[OK] Parameters synced",
    "[OK] 标零参数保存完成":
        "[OK] Zero-offset parameters saved",
    "[OK] 标零参数同步完成":
        "[OK] Zero-offset parameters synced",
    "[INFO] 正在保存参数...":
        "[INFO] Saving parameters...",
    "[INFO] 正在保存标零参数...":
        "[INFO] Saving zero-offset parameters...",
    "[INFO] 正在同步参数到全局...":
        "[INFO] Syncing parameters globally...",
    "[INFO] 同步参数到全局...":
        "[INFO] Syncing parameters globally...",
    "[ERR] 读取YAML失败: {}":
        "[ERR] Failed to read YAML: {}",
    "[ERR] 读取zeroOffset失败: {}":
        "[ERR] Failed to read zeroOffset: {}",
    "[ERR] 读取序列文件失败: {}":
        "[ERR] Failed to read the sequence file: {}",
    "[WARN] 未找到YAML参数":
        "[WARN] YAML parameters not found",
    "[OK] YAML参数读取完成":
        "[OK] YAML parameters loaded",
    "[OK] zeroOffset读取完成":
        "[OK] zeroOffset loaded",
    "[INFO] 读取 robotfull.yaml 参数...":
        "[INFO] Reading robotfull.yaml...",
    "[INFO] 读取 zeroOffset 参数...":
        "[INFO] Reading zeroOffset...",
    "[OK] JSON已保存: {}":
        "[OK] JSON saved: {}",
    "[OK] 可执行脚本已生成: {}":
        "[OK] Executable script generated: {}",
    "[ERR] 导出序列失败: {}":
        "[ERR] Failed to export the sequence: {}",
    "[ERR] 导出脚本失败: {}":
        "[ERR] Failed to export the script: {}",
    "[OK] 动作序列已导出: {}":
        "[OK] Action sequence exported: {}",
    "[OK] 已导出序列: {}":
        "[OK] Sequence exported: {}",
    "[OK] 已切换型号: {}，关节面板已刷新":
        "[OK] Model switched to {}; joint panel refreshed",
    "[OK] 已切换型号: {}，已加载该型号动作序列":
        "[OK] Model switched to {}; action sequences loaded",
    "[INFO] {} 已切换为{}，请重新记录姿态":
        "[INFO] {} switched to {}; please re-record the pose",
    "[OK] 已删除动作序列: {}":
        "[OK] Action sequence deleted: {}",
    "[OK] 已新增动作序列: {}":
        "[OK] Action sequence added: {}",
    "[OK] 已重命名动作序列: {} -> {}":
        "[OK] Action sequence renamed: {} -> {}",
    "[OK] 已加载动作序列: {}":
        "[OK] Action sequence loaded: {}",
    "[OK] 已删除预设: {}":
        "[OK] Preset deleted: {}",
    "[OK] 已添加预设: {}":
        "[OK] Preset added: {}",
    "[WARN] 加载手指预设失败: {}":
        "[WARN] Failed to load finger presets: {}",
    "[WARN] 保存动作序列失败: {}":
        "[WARN] Failed to save the action sequence: {}",
    "[WARN] 读取动作序列存档失败: {}":
        "[WARN] Failed to read the action-sequence archive: {}",
    "[OK] 已添加手指序列: {}":
        "[OK] Finger sequence added: {}",
    "[OK] 已添加轨迹: {}":
        "[OK] Trajectory added: {}",
    "[OK] 已填写{}: {}={}":
        "[OK] Filled {}: {}={}",
    "[OK] 已完成动作序列编辑: 共{}条，已记录{}条":
        "[OK] Action sequence edited: {} entries, {} recorded",
    "[OK] 已记录{}: {}, joints={}":
        "[OK] Recorded {}: {}, joints={}",
    "[OK] 已记录{}: 手指({}) joints={}":
        "[OK] Recorded {}: finger ({}) joints={}",
    "[OK] 已绘制 {} ({}个关节)":
        "[OK] Plotted {} ({} joints)",
    "[OK] 已绘制控制轨迹: {} ({}个关节)":
        "[OK] Plotted the control trajectory: {} ({} joints)",
    "[OK] 已读取双手姿态: left={}, right={}":
        "[OK] Both hand poses read: left={}, right={}",
    "[OK] 已读取右手姿态: {}":
        "[OK] Right hand pose read: {}",
    "[OK] 已读取左手姿态: {}":
        "[OK] Left hand pose read: {}",
    "[OK] 已读取当前{}姿态（{} 个关节{}）":
        "[OK] Current {} pose read ({} joints{})",
    "[OK] 已进入{}示教模式":
        "[OK] Entered {} teach mode",
    "[OK] 已进入{}示教模式(SSH)":
        "[OK] Entered {} teach mode (SSH)",
    "[OK] 已退出{}示教模式":
        "[OK] Exited {} teach mode",
    "[OK] 已退出{}示教模式(SSH)":
        "[OK] Exited {} teach mode (SSH)",
    "[ERR] 读取当前姿态失败: {}":
        "[ERR] Failed to read the current pose: {}",
    "[ERR] 读取手指姿态失败: {}":
        "[ERR] Failed to read finger pose: {}",
    "[ERR] 进入示教模式失败: {}":
        "[ERR] Failed to enter teach mode: {}",
    "[ERR] 退出示教模式失败: {}":
        "[ERR] Failed to exit teach mode: {}",
    "[ERR] {} 未记录姿态，无法单步调试":
        "[ERR] {} has no recorded pose; single-step debugging is unavailable",
    "[ERR] {} 未记录手指姿态，无法单步调试":
        "[ERR] {} has no recorded finger pose; single-step debugging is unavailable",
    "[ERR] {} 未记录部位，请重新记录该轨迹":
        "[ERR] {} has no recorded part; please re-record this trajectory",
    "[ERR] {} 目标姿态包含非数值项":
        "[ERR] {} target pose contains non-numeric values",
    "[ERR] {} 目标无效: {}":
        "[ERR] {} target is invalid: {}",
    "[ERR] {} 时长必须 > 0":
        "[ERR] {} duration must be > 0",
    "[ERR] {} 时长格式错误":
        "[ERR] {} duration has an invalid format",
    "[ERR] 数据格式无效: {}":
        "[ERR] Invalid data format: {}",
    "[INFO] {}结果:\n{}":
        "[INFO] {} result:\n{}",
    "[INFO] 已加载 {} 个本地日志文件":
        "[INFO] Loaded {} local log files",
    "[OK] 已加载日志: {}":
        "[OK] Log loaded: {}",
    "[WARN] 保存日志失败: {}":
        "[WARN] Failed to save the log: {}",
    "[ERR] 停止输出失败: {}":
        "[ERR] Failed to stop output: {}",
    "[OK] 已停止输出: {}":
        "[OK] Output stopped: {}",
    "[ERR] 命令执行失败: {}":
        "[ERR] Command failed: {}",
    "[ERR] 命令超时（>{}s），已中断: {}":
        "[ERR] Command timed out (>{}s); aborted: {}",
    "[ERR] 命令退出码: {}":
        "[ERR] Command exit code: {}",
    "[WARN] 命令退出码: {}":
        "[WARN] Command exit code: {}",
    "[WARN] 远程命令退出码: {}":
        "[WARN] Remote command exit code: {}",
    "[ERR] 远程文件不存在: {}":
        "[ERR] Remote file does not exist: {}",
    "[ERR] 本地文件不存在: {}":
        "[ERR] Local file does not exist: {}",
    "[ERR] 启动 GUI 失败: {}":
        "[ERR] Failed to start the GUI: {}",
    "[ERR] 启动监控失败: {}":
        "[ERR] Failed to start monitoring: {}",
    "[ERR] 刷新话题/服务失败: {}":
        "[ERR] Failed to refresh topics/services: {}",
    "[ERR] 刷新话题频率失败: {}":
        "[ERR] Failed to refresh topic rates: {}",
    "[WARN] 展开话题列表失败: {}":
        "[WARN] Failed to expand the topic list: {}",
    "[ERR] 标定脚本不存在: {}\n请先完成 Step 2（安装到小脑）再尝试执行标定":
        "[ERR] Calibration script not found: {}\ncomplete Step 2 (install to PICO) before running calibration",
    "[ERR] 标定脚本异常: {}":
        "[ERR] Calibration script error: {}",
    "[INFO] 找到标定脚本: {}":
        "[INFO] Calibration script found: {}",
    "[INFO] 执行脚本: {}":
        "[INFO] Running script: {}",
    "[INFO] 远程命令: {}...":
        "[INFO] Remote command: {}...",
    "[INFO] X11 启动日志: {}":
        "[INFO] X11 startup log: {}",
    "[INFO] X11 转发已启用，GUI 将显示在本地":
        "[INFO] X11 forwarding enabled; the GUI will be shown locally",
    "[INFO] 已通过 ssh -Y 启动 BrainSense GUI (PID: {})":
        "[INFO] BrainSense GUI started via ssh -Y (PID: {})",
    "[INFO] 已在远程主机上启动 BrainSense GUI":
        "[INFO] BrainSense GUI started on the remote host",
    "[INFO] 准备启动 BrainSense GUI: {}@{}:{}":
        "[INFO] Preparing to start the BrainSense GUI: {}@{}:{}",
    "[INFO] GUI 窗口将在几秒内弹出，请稍候...":
        "[INFO] The GUI window will appear in a few seconds, please wait...",
    "[INFO] 正在启动 BrainSense GUI，请稍候...":
        "[INFO] Starting the BrainSense GUI, please wait...",
    "[INFO] 正在执行标零，请稍候...":
        "[INFO] Running zero calibration, please wait...",
    "[INFO] 正在执行测量，请稍候...":
        "[INFO] Running the measurement, please wait...",
    "[INFO] 正在替换文件...":
        "[INFO] Replacing files...",
    "[INFO] 正在清理临时文件...":
        "[INFO] Cleaning up temporary files...",
    "[INFO] 正在解压 tar 包...":
        "[INFO] Extracting the tar package...",
    "[INFO] 正在赋予执行权限...":
        "[INFO] Applying execute permission...",
    "[INFO] 收集系统版本信息...":
        "[INFO] Collecting system version information...",
    "[INFO] 验证 sdktools 版本...":
        "[INFO] Verifying the sdktools version...",
    "[ERR] 请先选择 sdktools tar 包":
        "[ERR] Select the sdktools tar package first",
    "[ERR] 安装失败: {}":
        "[ERR] Installation failed: {}",
    "[ERR] 上传失败: {}":
        "[ERR] Upload failed: {}",
    "[ERR] 下载失败: {}":
        "[ERR] Download failed: {}",
    "[OK] 上传完成: {}":
        "[OK] Upload finished: {}",
    "[OK] 已保存到 {}":
        "[OK] Saved to {}",
    "[OK] ✅ sdktools 安装完成":
        "[OK] sdktools installed",
    "[OK] ✅ 关节限位测量与零位标定流程全部完成！":
        "[OK] Joint limit measurement and zero calibration are fully complete!",
    "[ERR] 解除保护失败: {}":
        "[ERR] Failed to release protection: {}",
    "[WARN] 小脑信息采集失败: {}":
        "[WARN] Failed to collect PICO information: {}",
    "[WARN] 大脑信息采集失败: {}":
        "[WARN] Failed to collect ORIN information: {}",
    "[WARN] 读取机器人状态失败: {}":
        "[WARN] Failed to read the robot state: {}",
    "[WARN] 获取版本快照失败: {}":
        "[WARN] Failed to get the version snapshot: {}",
    "[ERR] 小脑重启中间件失败(exit={}): {}":
        "[ERR] Failed to restart PICO middleware (exit={}): {}",
    "[ERR] 小脑重启中间件失败: {}":
        "[ERR] Failed to restart PICO middleware: {}",
    "[OK] 小脑重启中间件完成: {}":
        "[OK] PICO middleware restarted: {}",
    "[ERR] 小脑上未找到服务 {}，重启未执行。[HINT] 请确认当前连接的确是小脑，且中间件服务已安装":
        "[ERR] Service {} not found on PICO; restart skipped. [HINT] Make sure you are really "
        "connected to PICO and the middleware service is installed",
    "[ERR] 碰撞恢复未成功，失败步骤: {}":
        "[ERR] Collision recovery did not succeed; failed step: {}",
    "[ERR] 采集异常: {}":
        "[ERR] Capture error: {}",
    "[ERR] 音量必须是数字":
        "[ERR] Volume must be a number",
    "[HINT] 在小脑执行 `rostopic echo -n 1 /zj_humanoid/upperlimb/joint_states` 核对 name 字段与机型是否匹配":
        "[HINT] On PICO run `rostopic echo -n 1 /zj_humanoid/upperlimb/joint_states` and check "
        "that the name field matches the robot model",
    "[HINT] 请在小脑执行 `rostopic list | grep tcp` 确认话题名与当前中间件版本一致；并用 `rostopic hz <话题>` 确认有发布。若话题名不同，改源码 constants（_tcp_pose_left_monitor_topic / _tcp_speed_monitor_topic_candidates）即可。":
        "[HINT] On PICO run `rostopic list | grep tcp` to confirm the topic names match your "
        "middleware version, and `rostopic hz <topic>` to confirm it publishes. If the names "
        "differ, edit the constants in the source (_tcp_pose_left_monitor_topic / "
        "_tcp_speed_monitor_topic_candidates).",
}

# ── [INFO] 序列 / 底盘 / 相机 / 采样 ────────────────────────────────────────
EN_LOG_TPL2.update({

    "[INFO] 动作序列已打断：{} 执行完成后停止":
        "[INFO] Sequence interrupted: stopping once {} finishes",
    "[INFO] 动作序列已打断：{} 未执行":
        "[INFO] Sequence interrupted: {} was not executed",
    "[INFO] 动作序列已打断：第{}轮未开始":
        "[INFO] Sequence interrupted: round {} never started",
    "[INFO] 已请求打断：{} 执行完成后停止，后续动作不再下发":
        "[INFO] Interrupt requested: stop after {}; later actions will not be sent",
    "[INFO] 单帧{}数据约 {} MB（线上体积），{} fps 约需 {} Mbps":
        "[INFO] One {} frame is about {} MB on the wire; {} fps needs roughly {} Mbps",
    "[INFO] 底盘减速停止中...":
        "[INFO] Base decelerating to a stop...",
    "[INFO] 底盘控制: {} (vx={}, vy={}, wz={})":
        "[INFO] Base control: {} (vx={}, vy={}, wz={})",
    "[INFO] 底盘控制发布器已停止":
        "[INFO] Base control publisher stopped",
    "[INFO] 底盘控制发布器已启动 (10Hz)":
        "[INFO] Base control publisher started (10 Hz)",
    "[INFO] SSH 正在连接中，请勿重复点击":
        "[INFO] SSH is connecting; please do not click again",

    # ── 标定安装步骤（install_progress 的进度文案） ──
    "创建 catkin_ws":
        "Create catkin_ws",
    "上传软件包":
        "Upload the package",
    "解压软件包":
        "Extract the package",
    "执行安装脚本":
        "Run the install script",
    "编译工作空间":
        "Build the workspace",
    "自动移动至标定位姿":
        "Move to the calibration pose automatically",
    "正在上传软件包...":
        "Uploading the package...",
    "正在解压软件包...":
        "Extracting the package...",
    "正在编译工作空间...":
        "Building the workspace...",
    "正在执行安装脚本...":
        "Running the install script...",
    "正在创建 catkin_ws...":
        "Creating catkin_ws...",
    "正在下载标定结果到 {}...":
        "Downloading calibration results to {}...",
    "正在{}...":
        "{}...",

    # ── 标定流程状态 / 步骤 ──
    "[OK] 等待完成，开始执行标定脚本":
        "[OK] Wait finished; running the calibration script",
    "[OK] 自动重连成功，连接已恢复（之前的探活失败按网络抖动处理，当前页面与订阅均未打断）":
        "[OK] Auto-reconnect succeeded; the connection is back (the earlier probe failure was "
        "treated as a network glitch — the current page and subscriptions were untouched)",
    "[OK] 已停止录制，共 {} 帧 ({}s)":
        "[OK] Recording stopped: {} frames ({}s)",
    "[OK] {} 执行完成":
        "[OK] {} finished",
    "[OK] {}大脑中间件完成":
        "[OK] {} ORIN middleware finished",
    "✅ rospack 找到包: {}":
        "[OK] rospack found the package: {}",
    "✅ 安装完成":
        "[OK] Installation complete",
    "✅ 已恢复，可重新尝试标定":
        "[OK] Recovered; you can run the calibration again",
    "✅ 标定执行成功":
        "[OK] Calibration succeeded",
    "✅ 测试总体通过":
        "[OK] Overall test passed",
    "✅ 结果下载完成":
        "[OK] Results downloaded",
    "✅ 远程文件验证通过":
        "[OK] Remote file verified",
    "✓ 完成":
        "[OK] Done",
    "✗ 失败":
        "[FAIL] Failed",
    "⏹️ 已发送停止信号":
        "[STOP] Stop signal sent",
    "⏹️ 标定已停止":
        "[STOP] Calibration stopped",
    "❌ 标定执行失败 (退出码: {})":
        "[FAIL] Calibration failed (exit code: {})",
    "❌ 测试总体未通过 — 失败遍次:":
        "[FAIL] Overall test did not pass — failed rounds:",
    "测试汇总报告":
        "Test summary report",
    "逐动作汇总:":
        "Per-action summary:",
    "失败遍次: {}":
        "Failed rounds: {}",
    "通过遍次: {}":
        "Passed rounds: {}",
    "总执行遍次: {}":
        "Total rounds run: {}",
    "总计: {}/{} 通过":
        "Total: {}/{} passed",
    "本遍: {}/{} 通过":
        "This round: {}/{} passed",
    "{}: {}/{} 通过":
        "{}: {}/{} passed",
    "{} {} | 耗时: {}s":
        "{} {} | elapsed: {}s",
    "{}:{} 不存在":
        "{}:{} does not exist",
    "已尝试:":
        "Attempted:",
    "退出码: {}":
        "Exit code: {}",
    "文件大小: {} MB":
        "File size: {} MB",
    "本地文件: {}":
        "Local file: {}",
    "远程路径: {}":
        "Remote path: {}",
    "文件为空":
        "File is empty",
    "标定完成":
        "Calibration complete",
    "标定脚本不存在，请先完成安装":
        "Calibration script not found; finish the installation first",
    "未获取到状态（话题无数据）":
        "State unavailable (no data on the topic)",
    "未找到大脑 SDK 目录":
        "ORIN SDK directory not found",
    "安全保护: {}":
        "Safety guard: {}",
    "碰撞恢复失败:":
        "Collision recovery failed:",
    "临时文件大小校验失败（远端 {} != 本地 {}），已放弃写入":
        "Temporary file size check failed (remote {} != local {}); write abandoned",
    "写入后大小校验异常：远端 {} != 本地 {}":
        "Post-write size check failed: remote {} != local {}",
    "跳过上传，使用远程已有软件包":
        "Skipping the upload; using the existing package on the robot",
    "可在机器人大脑手动复核: cd {} && sudo ./runcmd.sh home":
        "Verify manually on ORIN: cd {} && sudo ./runcmd.sh home",
    "请在机器人大脑执行 `find ~ -maxdepth 5 -name runcmd.sh 2>/dev/null` 确认实际目录":
        "On ORIN run `find ~ -maxdepth 5 -name runcmd.sh 2>/dev/null` to locate the real directory",
    "以及 $HOME/CodeFiles/sdk/*/":
        "and $HOME/CodeFiles/sdk/*/",
    "相机话题监听中":
        "Listening to camera topics",
    "双手压力监听中":
        "Listening to hand pressure",
    "双手压力监听中(SSH脚本)":
        "Listening to hand pressure (SSH script)",
    "空闲":
        "Idle",
    "示教模式":
        "Teach mode",
})

# ── [WARN] 连接判活 / 链路 / 订阅 ──────────────────────────────────────────
EN_LOG_TPL2.update({

    "[WARN] SSH 执行 rostopic list 未返回话题: {}":
        "[WARN] `rostopic list` over SSH returned no topic: {}",
    "[WARN] {} ping {} 无响应且服务级探活也失败（疑似断电/拔线），先等 {}s 宽限再确认":
        "[WARN] {} cannot ping {} and the service-level probe failed too (power off / cable "
        "pulled?); waiting {}s of grace before confirming",
    "[WARN] {} ping 无响应但连接正常（ICMP 可能被防火墙/ACL 拦截），已忽略 ping 结果、按连接实际状态判定":
        "[WARN] {} does not answer ping but the connection is fine (ICMP may be blocked by a "
        "firewall/ACL); ignoring ping and judging by the real connection state",
    "[WARN] {} 已持续 {}s 不可用，正在就地自动重连（无需回登录页，当前页面会保留）…":
        "[WARN] {} has been unavailable for {}s; reconnecting in place (no need to go back to "
        "the login page — this page stays as is)...",
    "[WARN] {} 已断开（主动探活无响应），顶栏指示灯已转红":
        "[WARN] {} is disconnected (active probe got no response); the top-bar indicator turned red",
    "[WARN] {} 探活失败（已持续 {}s，需 {}s 才判断开）：先按网络抖动处理，继续重试，不打断当前页面":
        "[WARN] {} probe failed ({}s so far; {}s needed before declaring it down): treating it "
        "as a network glitch, retrying, and keeping the current page",
    "[WARN] {} 探活连续 {} 轮无响应（约 {}s），连接仍在但通道很忙（视觉大图/高频发布），已按「忙」处理、不判断开":
        "[WARN] {} missed {} probe rounds (~{}s); the link is up but the channel is busy "
        "(large images / high-rate publishing) — treating it as busy, not down",
    "[WARN] {} 未能读取{}当前姿态，path 起终点相同（机器人可能不会插补运动）；请在小脑确认 rostopic hz /zj_humanoid/upperlimb/joint_states":
        "[WARN] {} could not read the current {} pose; the path start equals the end (the robot may "
        "not interpolate). Check `rostopic hz /zj_humanoid/upperlimb/joint_states` on PICO",
    "[WARN] {} 连接曾短暂中断，roslibpy 已自动重连成功（订阅自动恢复，无需操作）":
        "[WARN] {} was briefly interrupted; roslibpy reconnected automatically "
        "(subscriptions resumed, no action needed)",
    "[WARN] 已保持断开状态。需要恢复时，点击右上角「一键重连」即可，无需重启软件":
        "[WARN] Staying disconnected. To recover, click \"Reconnect all\" at the top right — "
        "no need to restart the app",
    "[WARN] 断连确认（ping）:":
        "[WARN] Disconnect confirmation (ping):",
    "[WARN] 未能解析服务 {} 的请求字段名，暂按「{}」发送；若服务端报字段不存在，请在小脑执行 rosservice type {}，再 rossrv show <上一步输出的类型> 查看真实字段名":
        "[WARN] Could not resolve the request fields of service {}; sending \"{}\" for now. If "
        "the server reports a missing field, run `rosservice type {}` on PICO and then "
        "`rossrv show <that type>` to see the real field names",
    "[WARN] 检测到本地连接状态变化: {}（若只是网络抖动，roslibpy 会自动重连，最多等 25s 再判断开）":
        "[WARN] Local connection state changed: {} (if it is just a glitch, roslibpy will "
        "reconnect by itself — waiting up to 25s before declaring it down)",
    "[WARN] 检测到连接断开，正在确认三路（ROSBridge / 大脑 / 小脑）…":
        "[WARN] Disconnection detected; verifying all three links (ROSBridge / ORIN / PICO)...",
    "[WARN] 目标数组有 {} 个值，但「{}」需要 {} 个（{}），请确认部位与数值是否匹配":
        "[WARN] Target array has {} values but \"{}\" needs {} ({}); check that the part and the "
        "values match",
    "[WARN] 相机检测失败: {}":
        "[WARN] Camera detection failed: {}",
    "[WARN] 结构化解析失败，原始数据已填入下方位姿框: {}":
        "[WARN] Structured parsing failed; raw data put into the pose boxes below: {}",
    "[WARN] 自动重连未恢复：{}，请确认机器人电源与网线":
        "[WARN] Auto-reconnect did not recover: {}; check the robot's power and network cable",
    "[WARN] 最新一帧已过期":
        "[WARN] The latest frame has expired",
    "[{}] 视觉流 {} ({})：传输={}，桥接端节流={}，队列=1（只留最新帧）":
        "[{}] Vision stream {} ({}): transport={}, bridge throttle={}, queue=1 (latest frame only)",
    "[一键重连] {}":
        "[Reconnect all] {}",
    "[一键重连] 完成：全部失败。请检查网线/机器人上电状态，或回到登录页重连":
        "[Reconnect all] Done: all attempts failed. Check the cable and that the robot is "
        "powered, or reconnect from the login page",
    "[一键重连] 完成：恢复 {}/3，未恢复的目标见上方 [ERR]":
        "[Reconnect all] Done: {}/3 recovered; see the [ERR] lines above for the rest",
    "[断开连接] [WARN] {} 关闭时报错（已忽略）：{}":
        "[Disconnect] [WARN] {} raised an error while closing (ignored): {}",
    "[断开连接] {} 已关闭":
        "[Disconnect] {} closed",
    "[断开连接] 已关闭 {} 条链路":
        "[Disconnect] Closed {} link(s)",
    "[UI-Auto] 已自动确认":
        "[UI-Auto] Auto-confirmed",
})

# ── 分节横幅（出厂测试 / 外设检查的 `=== … ===` 标题行） ────────────────────
EN_LOG_TPL2.update({

    "--- 第 {} 遍 逐动作结果 ---":
        "--- Round {} per-action results ---",
    "--- 第 {}/{} 遍 ---":
        "--- Round {}/{} ---",
    "=== Step 2: 安装到小脑 ===":
        "=== Step 2: Install to PICO ===",
    "=== USB设备检查 ===":
        "=== USB device check ===",
    "=== {}大脑中间件 ===":
        "=== {} ORIN middleware ===",
    "=== 串口设备检查 ===":
        "=== Serial device check ===",
    "=== 外设检查完成 ===":
        "=== Peripheral check finished ===",
    "=== 开始执行: {} ===":
        "=== Starting: {} ===",
    "=== 开始限位测量 [{}] ===":
        "=== Limit measurement started [{}] ===",
    "=== 开始零位标定 [{}] ===":
        "=== Zero calibration started [{}] ===",
    "=== 执行测试用例: {} ===":
        "=== Running test case: {} ===",
    "=== 步骤1: 系统软件模块检查 ===":
        "=== Step 1: System software module check ===",
    "=== 步骤3: 灵巧手测试 ({}) ===":
        "=== Step 3: Dexterous-hand test ({}) ===",
    "=== 相机设备检查 ===":
        "=== Camera device check ===",
    "=== 网络接口检查 ===":
        "=== Network interface check ===",
    "=== 逐动作执行结果 ===":
        "=== Per-action results ===",

    # ── 无前缀的状态行（直接 emit 给终端面板/标签） ──
    "[ERR] {}大脑中间件失败: {}":
        "[ERR] {} ORIN middleware failed: {}",
    "[ERR] 3秒内未收到手部关节状态消息（确认手部节点在线：rostopic hz {}）":
        "[ERR] No hand joint state message within 3 s (check the hand node is running: "
        "`rostopic hz {}`)",
    "大脑 SSH 未连接":
        "ORIN SSH is not connected",
    "小脑 SSH 未连接":
        "PICO SSH is not connected",
    "正在执行 build_wrist_force_env.sh...":
        "Running build_wrist_force_env.sh...",
    "正在执行 catkin_make...":
        "Running catkin_make...",
    "等待中... {}s":
        "Waiting... {}s",
    "启动中...":
        "Starting...",
    "传输中…":
        "Transferring...",
    "连接 ROS":
        "Connect ROS",
    "连接 SSH(大脑)":
        "Connect SSH (ORIN)",
    "连接 SSH(小脑)":
        "Connect SSH (PICO)",
    # ── 第 90/91 章新增日志的英文条目（第 92 章重新生成语料时发现遗漏）─────
    "--- {} 逐动作结果 ---":
        "--- {} per-action results ---",
    "=== 步骤{}: {} ({}) ===":
        "=== Step {}: {} ({}) ===",
    "[ERR] Humanode 未部署到大脑，{}未执行":
        "[ERR] Humanode is not deployed on ORIN; {} was not executed",
    "[ERR] Humanode 未部署到大脑，无法构建测试镜像":
        "[ERR] Humanode is not deployed on ORIN; cannot build the test image",
    "[ERR] 机器人上未找到 test_rosenv 镜像，测试未执行":
        "[ERR] test_rosenv image not found on the robot; the test was not executed",
    "[INFO] 已按用户请求停止本遍测试":
        "[INFO] This round was stopped at user request",
    "[INFO] 已请求停止{}":
        "[INFO] Stop requested: {}",
    "[INFO] 机器人上未找到 test_rosenv 镜像，开始自动构建...":
        "[INFO] test_rosenv image not found on the robot; starting an automatic build...",
    "[INFO] 首次构建要装整套 ROS/MoveIt 依赖（约 3.8 GB），20-40 分钟属正常，请耐心等待...":
        "[INFO] The first build installs the whole ROS/MoveIt stack (~3.8 GB); "
        "20-40 minutes is normal, please wait...",
    "[INFO] 构建进度: Step {}/{}":
        "[INFO] Build progress: step {}/{}",
    "[INFO] 已处理 {} 个安装条目，本段折叠 {} 行安装日志":
        "[INFO] {} install entries processed; {} log lines collapsed in this segment",
    "[WARN] 第 {} 遍未通过（环境未就绪）":
        "[WARN] Round {} failed (environment not ready)",
    "echo '[INFO] 复用已存在的测试容器 testcontainer'":
        "echo '[INFO] Reusing the existing test container testcontainer'",
    "⚠️ 没有任何遍次被执行，本项测试未完成":
        "⚠️ No round was executed; this test is incomplete",
    "❌ {}未通过（{}）":
        "❌ {} failed ({})",
    "计划执行 {} 遍":
        "Planned rounds: {}",
    "通过 {}/{}":
        "Passed {}/{}",
    # ── 第 92 章：test_rosenv 镜像构建（buildx 写 ~/.docker 权限失败）─────────
    "[WARN] 构建报权限不足，改用 sudo 重试一次...":
        "[WARN] Build hit a permission error; retrying once with sudo...",
    "[ERR] sudo 构建同样失败: {}":
        "[ERR] sudo build failed as well: {}",
    "[ERR] 机器人上缺少 docker 构建目录: {}":
        "[ERR] docker build directory missing on the robot: {}",
    "[ERR] 当前用户无法访问 docker: {}":
        "[ERR] Current user cannot access docker: {}",
    "[HINT] 当前用户不在 docker 组或守护进程没起：sudo systemctl start docker && sudo usermod -aG docker $USER（重新登录后生效），或改用 sudo 执行":
        "[HINT] The user is not in the docker group, or the daemon is not running: "
        "sudo systemctl start docker && sudo usermod -aG docker $USER (re-login to take "
        "effect), or run it with sudo",
    "[HINT] 权限问题可先修 home 下的 docker 配置目录：sudo chown -R $(id -u):$(id -g) ~/.docker":
        "[HINT] For permission problems, fix the docker config dir in home first: "
        "sudo chown -R $(id -u):$(id -g) ~/.docker",
    "[HINT] 磁盘空间不足：docker system prune -af 后重试":
        "[HINT] Not enough disk space: run docker system prune -af and retry",
    "[HINT] docker 守护进程未运行：sudo systemctl start docker":
        "[HINT] The docker daemon is not running: sudo systemctl start docker",
    "[HINT] 拉取基础镜像失败，检查机器人的网络 / 镜像源配置":
        "[HINT] Failed to pull the base image; check the robot's network / registry config",
    "[HINT] 也可以手动重试（已规避 buildx 写 ~/.docker 的权限问题）：":
        "[HINT] You can also retry manually (this bypasses the buildx ~/.docker write issue):",
    "[HINT]   cd /home/naviai/Humanode_Naviai-main/docker && DOCKER_BUILDKIT=0 DOCKER_CONFIG=/tmp/naviai-docker-cfg bash build.sh R4":
        "[HINT]   cd /home/naviai/Humanode_Naviai-main/docker && DOCKER_BUILDKIT=0 DOCKER_CONFIG=/tmp/naviai-docker-cfg bash build.sh R4",
    "[INFO] DOCKER_CONFIG={}  DOCKER_BUILDKIT={}":
        "[INFO] DOCKER_CONFIG={}  DOCKER_BUILDKIT={}",

    # ── 第 93/94 章：步骤3/4 在小脑（Pico）本机直跑 ──
    "[INFO] 执行位置: 小脑本机直跑（Pico，不建镜像不编译）":
        "[INFO] Run location: cerebellum onboard (Pico), no image build and no compile",
    "[ERR] 小脑未连接，Pico 本机模式不可用":
        "[ERR] Cerebellum not connected; Pico onboard mode unavailable",
    "[ERR] 小脑未设置 ROS_MASTER_URI，rospy 连不上大脑的 master":
        "[ERR] ROS_MASTER_URI is not set on the cerebellum; rospy cannot reach "
        "the brain's master",
    "[HINT] 在 Pico 上确认 /etc/profile 或 ~/.bashrc 里的 ROS_MASTER_URI":
        "[HINT] Check ROS_MASTER_URI in /etc/profile or ~/.bashrc on the Pico",
    "[ERR] 小脑无法 import upperlimb.srv，缺少消息包，Pico 本机模式不可用":
        "[ERR] Cannot import upperlimb.srv on the cerebellum (message package "
        "missing); Pico onboard mode unavailable",
    "[HINT] 先在小脑补齐 upperlimb 消息包（catkin_make 生成）后重试":
        "[HINT] Install the upperlimb message package (built by catkin_make) on the "
        "cerebellum and retry",
    "[INFO] 小脑环境就绪：ROS_MASTER_URI={}":
        "[INFO] Cerebellum ready: ROS_MASTER_URI={}",
    "[ERR] 本地未找到 Humanode_Naviai-main，无法上传测试脚本":
        "[ERR] Humanode_Naviai-main not found locally; cannot upload the test script",
    "[ERR] 暂无 Pico 版脚本 testcase/pico/{}":
        "[ERR] No Pico edition script at testcase/pico/{}",
    "[HINT] 先在 Humanode_Naviai-main/testcase/pico/ 补一份同名脚本":
        "[HINT] Add an identically named script under Humanode_Naviai-main/testcase/pico/ first",
    "[ERR] 本地缺少 data/{} 参数目录":
        "[ERR] Local data/{} parameter directory is missing",
    "[ERR] 上传 {} 失败: {}":
        "[ERR] Failed to upload {}: {}",
    "[INFO] 已上传 {} 个文件到小脑 {}":
        "[INFO] Uploaded {} file(s) to the cerebellum {}",
    "[ERR] 本地 data/{} 缺少参数文件: {}":
        "[ERR] Missing parameter file(s) under local data/{}: {}",
    "[ERR] 小脑缺少灵巧手脚本所需的 ROS 模块（rospy / rosservice / roslib / sensor_msgs）":
        "[ERR] Cerebellum lacks the ROS modules the dexterous-hand script needs "
        "(rospy / rosservice / roslib / sensor_msgs)",
    "[HINT] 检查 Pico 上的 ROS 环境是否完整后重试":
        "[HINT] Check whether the ROS environment on the Pico is complete, then retry",
    "[ERR] {}：请先连接 SSH(小脑)":
        "[ERR] {}: connect SSH (PICO) first",
    "[ERR] {}：请先连接 SSH(大脑)":
        "[ERR] {}: connect SSH (ORIN) first",
    "[ERR] {}：Pico 本机模式需要先连接 SSH(小脑)":
        "[ERR] {}: Pico onboard mode requires SSH (PICO) to be connected first",
})

# ---------------------------------------------------------------------------
# 第 99 章 · 中间件版本路由（<1.4.0 旧版执行 / >=1.4.0 新版执行）
# 不含 {} 的界面词条由 core/i18n.py 自动并入 _EN；含 {} 的进日志模板索引。
# ---------------------------------------------------------------------------
EN_LOG_TPL2.update({
    "中间件执行口径": "Middleware execution profile",
    "执行口径": "Execution profile",
    "旧版(<1.4.0)": "Legacy (<1.4.0)",
    "新版(≥1.4.0)": "V1.4.0+ (>=1.4.0)",
    # 升级页下拉用全角括号，profile.label 用半角括号，两种都要覆盖
    "旧版（<1.4.0）": "Legacy (<1.4.0)",
    "新版（≥1.4.0）": "V1.4.0+ (>=1.4.0)",
    "自动（按检测版本）": "Auto (by detected version)",
    "自动(按检测版本)": "Auto (by detected version)",
    "按连接时读到的 ZJ_VERSION 自动选择：<1.4.0 旧版执行，>=1.4.0 新版执行；"
    "读不到版本默认旧版。也可用环境变量 NAVIAI_MW_PROFILE 强制指定。":
        "Selected automatically from ZJ_VERSION read on connect: <1.4.0 uses the legacy "
        "profile, >=1.4.0 uses the new profile; legacy is the fallback when the "
        "version cannot be read. NAVIAI_MW_PROFILE can force a profile.",
    "[INFO] 中间件执行口径: {}（{}）":
        "[INFO] Middleware execution profile: {} ({})",
    "[INFO] 本次未读到 ZJ_VERSION，沿用上次检测的 {}":
        "[INFO] ZJ_VERSION not read this time; keeping the last detected {}",
    "[INFO] 未找到项目配置 {}，回退默认配置":
        "[INFO] Project config {} not found; falling back to the default config",
    "[INFO] 未读到 ROBOT_TYPE，型号保持当前选择":
        "[INFO] ROBOT_TYPE not read; keeping the current model selection",
    "[WARN] 从{}读取 ROBOT_TYPE 失败: {}":
        "[WARN] Failed to read ROBOT_TYPE from {}: {}",
    # 比上面那条泛化模板更具体（字面量更长），会优先命中，保证 大脑/小脑 → ORIN/PICO
    "[WARN] 从大脑读取 ROBOT_TYPE 失败: {}":
        "[WARN] Failed to read ROBOT_TYPE from ORIN: {}",
    "[WARN] 从小脑读取 ROBOT_TYPE 失败: {}":
        "[WARN] Failed to read ROBOT_TYPE from PICO: {}",
})
