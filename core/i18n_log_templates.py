# -*- coding: utf-8 -*-
"""日志模板译文表（第 89 章）—— 含 `{}` 占位符的整句日志。

为什么单独一张表、而且要带占位符
    `core/i18n.py` 的 `_EN` 只认「整串相等」的静态文案，日志却是运行时拼出来的：
    `f"[OK] 大脑 SSH 已连接（{user}@{host}）"` 永远不会等于表里的任何 key。
    早先靠 `tr_runtime()` 的「中文片段替换」兜底，效果是**一句里一半中文一半英文**，
    比如 `[OK] Brain SSH Connected（nav01@10.0.0.2）` 这种拼出来还带中文括号的样子。

    这里的做法：key 保留 `{}`，匹配时把 `{}` 当通配符（`(.+?)`），
    命中后按顺序把捕获到的值填回译文 —— 变量的内容（IP、关节名、话题名）原样保留，
    只有句子骨架被翻译掉。

维护约定
  * **`{}` 的个数与顺序必须与中文完全一致**，否则 `_fill()` 拒绝使用该译文
    （数量不符时宁可退回片段替换，也不产出错位句子）；`build/tmp/test_page_en_full_89.py`
    里有一条断言专门扫这个。
  * 这里只放「会进日志框 / 终端面板 / 状态标签」的运行时文本，纯静态 UI 文案仍归 `_EN`。
  * 不带 `{}` 的条目也可以写在这儿，加载时会并入 `_EN`。

文件被拆成三段（PART1/PART2/PART3）只是为了让 diff 看得下去，加载时合并成一张表。
"""

EN_LOG_TPL = {}

# ---------------------------------------------------------------------------
# PART 1 · 001–160：连接/部署/标定/回放的主干日志
# ---------------------------------------------------------------------------
_PART1 = {
    "--- {} (最近{}行) ---\n{}":
        "--- {} (last {} lines) ---\n{}",
    "--- {} ---\n(无日志输出)":
        "--- {} ---\n(no log output)",
    "... 还有 {} 个文件":
        "... {} more files",
    "/ 命中 {}":
        "/ {} hits",
    "===== {}日志排查 =====\n范围: {} ~ {}\n保存目录: {}\n应用层jsonl: {}\n嵌入式日志: {}\n\n"
    "--- 应用层事件 ---\n{}\n\n--- 中间件日志 ---\n{}\n\n--- Ubuntu系统日志 ---\n{}":
        "===== {} log investigation =====\nRange: {} ~ {}\nSave dir: {}\n"
        "App-layer jsonl: {}\nEmbedded logs: {}\n\n"
        "--- Application events ---\n{}\n\n--- Middleware log ---\n{}\n\n"
        "--- Ubuntu system log ---\n{}",
    "AppImage 解包目录":
        "AppImage extract dir",
    "Force {}: 左手={}  右手={}":
        "Force {}: left hand={}  right hand={}",
    "Orin 版本未填写":
        "Orin version is empty",
    "Pico 版本未填写":
        "Pico version is empty",
    "USB 端口重复（{}）: {}":
        "Duplicate USB port ({}): {}",
    "[ERR] Pico 上没有 xauth，X11 转发无法建立。请在 Pico 上执行: sudo apt install xauth，"
    "并确认 /etc/ssh/sshd_config 有 X11Forwarding yes":
        "[ERR] xauth is missing on Pico, so X11 forwarding cannot be established. "
        "Run on Pico: sudo apt install xauth, and make sure /etc/ssh/sshd_config has "
        "X11Forwarding yes",
    "[ERR] Pico 的网卡地址本机都连不上（{}），sshpass 这路起不来，安装未执行":
        "[ERR] None of the Pico interface addresses are reachable from this host ({}); "
        "the sshpass route cannot start, so installation was skipped",
    "[ERR] Pico 的网卡地址本机都连不上，sshpass 这路起不来"
    "（X11 转发用的是本机 ssh，不走 paramiko 的跳转通道）":
        "[ERR] None of the Pico interface addresses are reachable from this host, so the "
        "sshpass route cannot start (X11 forwarding uses the local ssh binary, not "
        "paramiko's jump channel)",
    "[ERR] Pico部署失败: {}":
        "[ERR] Pico deployment failed: {}",
    "[ERR] PlotJuggler 启动后立即退出（退出码 {}），未出现窗口":
        "[ERR] PlotJuggler exited right after starting (exit code {}); no window appeared",
    "[ERR] ROSBridge 连接失败：无法连接到 {}:{}":
        "[ERR] ROSBridge connection failed: cannot reach {}:{}",
    "[ERR] SSH 大脑未连接，请先在「连接」页建立连接":
        "[ERR] SSH (ORIN) is not connected; establish the connection on the Connect page first",
    "[ERR] SSH 小脑未连接，请先在「连接」页建立连接":
        "[ERR] SSH (PICO) is not connected; establish the connection on the Connect page first",
    "[ERR] SSH{}失败: {}":
        "[ERR] SSH{} failed: {}",
    "[ERR] SSH{}异常: {}":
        "[ERR] SSH{} error: {}",
    "[ERR] ServoJ SSH回放失败: {}":
        "[ERR] ServoJ SSH replay failed: {}",
    "[ERR] ServoJ 发布失败: {}":
        "[ERR] ServoJ publish failed: {}",
    "[ERR] ServoJ回放失败: {}":
        "[ERR] ServoJ replay failed: {}",
    "[ERR] {} 上未找到服务 {}，重启未执行。[HINT] 该服务只部署在小脑；"
    "服务操作卡片目标已固定为小脑，请确认小脑 SSH 已连接后重试":
        "[ERR] Service {} not found on {}. Restart skipped. [HINT] This service is deployed "
        "only on PICO, and the service card target is pinned to PICO — make sure the PICO "
        "SSH connection is up, then retry",
    "[ERR] {} 不可用且SSH未连接":
        "[ERR] {} is unavailable and SSH is not connected",
    "[ERR] {}{} 服务端返回 success=false: {}":
        "[ERR] {}{} returned success=false from the server: {}",
    "[ERR] {}失败({}): {} -> {} | {}":
        "[ERR] {} failed ({}): {} -> {} | {}",
    "[ERR] {}拉取嵌入式日志失败: {}":
        "[ERR] {} failed to fetch embedded logs: {}",
    "[ERR] {}拉取运控日志失败: {}":
        "[ERR] {} failed to fetch motion-control logs: {}",
    "[ERR] {}重启中间件失败(exit={}): {}":
        "[ERR] {} failed to restart middleware (exit={}): {}",
    "[ERR] {}重启中间件失败: {}":
        "[ERR] {} failed to restart middleware: {}",
    "[ERR] {}重启嵌入式失败(exit={}): {}":
        "[ERR] {} failed to restart the embedded service (exit={}): {}",
    "[ERR] {}重启嵌入式失败: {}":
        "[ERR] {} failed to restart the embedded service: {}",
    "[ERR] 中断位置: {} 被拒，{}已执行 ≈{}s（轨迹共 {}s，约第 {}/{} 帧）{}；机器人停在当前位置":
        "[ERR] Stop point: {} was rejected; {} had run ≈{}s (trajectory is {}s in total, "
        "around frame {}/{}){}; the robot stays where it is",
    "[ERR] 中间件部署失败({}): {}":
        "[ERR] Middleware deployment failed ({}): {}",
    "[ERR] 中间件部署失败({}, exit={}): {}":
        "[ERR] Middleware deployment failed ({}, exit={}): {}",
    "[ERR] 保存远程文件失败: {}":
        "[ERR] Failed to save the remote file: {}",
    "[ERR] 停止上肢失败：候选服务均不可用（{}）":
        "[ERR] Failed to stop the upper limb: none of the candidate services is available ({})",
    "[ERR] 列出远程目录失败: {}":
        "[ERR] Failed to list the remote directory: {}",
    "[ERR] 回放失败: {}":
        "[ERR] Replay failed: {}",
    "[ERR] 大脑 SSH 连接失败：{}":
        "[ERR] ORIN SSH connection failed: {}",
    "[ERR] 安装失败：SSH 认证被拒（地址通、账号或口令不对），安装命令未执行":
        "[ERR] Installation failed: SSH authentication was rejected (the host answers, but the "
        "account or password is wrong); no install command was run",
    "[ERR] 导出.csv失败: {}":
        "[ERR] Failed to export .csv: {}",
    "[ERR] 导出NPZ失败: {}":
        "[ERR] Failed to export NPZ: {}",
    "[ERR] 小脑 SSH 连接失败：{}":
        "[ERR] PICO SSH connection failed: {}",
    "[ERR] 开始采样失败: {}":
        "[ERR] Failed to start sampling: {}",
    "[ERR] 当前仍在示教模式，movej 会被控制器拒绝：请先点「退出示教」再回放":
        "[ERR] Still in teach mode, so the controller will reject movej: click Exit Teach "
        "Mode first, then replay",
    "[ERR] 当前会话没有 DISPLAY/WAYLAND_DISPLAY：PlotJuggler 是本机 GUI 程序，起不来"
    "（Qt 的 xcb 插件会直接 abort）。请在本机桌面会话里点启动":
        "[ERR] This session has no DISPLAY/WAYLAND_DISPLAY: PlotJuggler is a local GUI app and "
        "cannot start (Qt's xcb plugin aborts outright). Launch it from a local desktop session",
    "[ERR] 录制帧关节数 {} 与部位 {} 期望 {} 不一致，已中止（未下发任何运动）":
        "[ERR] The recorded frame has {} joints but part {} expects {}; aborted (no motion was "
        "commanded)",
    "[ERR] 打开远程文件失败: {}":
        "[ERR] Failed to open the remote file: {}",
    "[ERR] 无法把上肢复位到 Stopped，已中止回放。请依次尝试：①「结束」/stop_robot 或 stop；"
    "②「退出示教」teach_mode/exit；③ servoj/servol clear_params；④ set_robot_state/restart 重启状态机":
        "[ERR] Could not bring the upper limb back to Stopped; replay aborted. Try in order: "
        "(1) Stop / stop_robot or stop; (2) Exit Teach Mode / teach_mode/exit; "
        "(3) servoj/servol clear_params; (4) set_robot_state/restart to restart the state machine",
    "[ERR] 日志排查失败: {}":
        "[ERR] Log investigation failed: {}",
    "[ERR] 未找到 Pico PlotJuggler 安装包（文件名需含 plotjuggler 与 noetic 关键字，*.run）":
        "[ERR] No Pico PlotJuggler package found (the filename must contain both plotjuggler "
        "and noetic, *.run)",
    "[ERR] 未找到本机 PlotJuggler 安装包（文件名需含 plotjuggler，*.AppImage 优先，兼容旧的 *.run）":
        "[ERR] No local PlotJuggler package found (the filename must contain plotjuggler; "
        "*.AppImage is preferred, the legacy *.run still works)",
    "[ERR] 未找到终端模拟器，请手动运行: {}":
        "[ERR] No terminal emulator found; run it manually: {}",
    "[ERR] 未获取到 {} 的登录口令，无法执行 sudo；请重新连接一次":
        "[ERR] No login password for {} was available, so sudo cannot run; please reconnect once",
    "[ERR] 未连接 SSH({})，请先在状态监控页连接":
        "[ERR] SSH({}) is not connected; connect it on the Status page first",
    "[ERR] 本机启动失败: {}":
        "[ERR] Local launch failed: {}",
    "[ERR] 本机部署失败: {}":
        "[ERR] Local deployment failed: {}",
    "[ERR] 没拿到小脑登录口令（会话 / 登录页 / 旧字段 / 连接档案 / 环境变量都为空），"
    "sshpass 无法建立 X11 转发":
        "[ERR] No PICO login password available (session, login page, legacy field, connection "
        "profile and environment variable are all empty), so sshpass cannot establish X11 "
        "forwarding",
    "[ERR] 没有可用的回放服务: arm_type={}（{}），请检查机型与关节配置":
        "[ERR] No replay service available: arm_type={} ({}); check the robot model and joint "
        "configuration",
    "[ERR] 没有小脑登录口令 —— 安装未执行（安装包已在 {}）":
        "[ERR] No PICO login password — installation skipped (the package is already at {})",
    "[ERR] 目标机已切换（打开于「{}」，当前为「{}」）——为防写错机器已阻止保存。"
    "请切回「{}」或重新打开文件。":
        "[ERR] The target robot changed (opened on \"{}\", now \"{}\") — saving was blocked to "
        "avoid writing to the wrong machine. Switch back to \"{}\" or reopen the file.",
    "[ERR] 示教{}(SSH)失败: {}":
        "[ERR] Teach {}(SSH) failed: {}",
    "[ERR] 示教{}(SSH)异常: {}":
        "[ERR] Teach {}(SSH) error: {}",
    "[ERR] 示教{}失败：{}":
        "[ERR] Teach {} failed: {}",
    "[ERR] 编码失败: {}":
        "[ERR] Encoding failed: {}",
    "[ERR] 解析远端配置失败（内容为空或格式异常）：{}":
        "[ERR] Failed to parse the remote config (empty or malformed): {}",
    "[ERR] 该类型不支持在线编辑: {}（请改用「下载文件 → 本地编辑 → 上传」）":
        "[ERR] This type cannot be edited online: {} (use Download → edit locally → Upload "
        "instead)",
    "[ERR] 请先在 Step 1 选择软件包":
        "[ERR] Select a software package in Step 1 first",
    "[ERR] 请先连接 SSH 小脑":
        "[ERR] Connect SSH (PICO) first",
    "[ERR] 请先连接 SSH({})":
        "[ERR] Connect SSH({}) first",
    "[ERR] 请先选择本地保存路径":
        "[ERR] Choose a local save path first",
    "[ERR] 读取Ubuntu系统日志失败: {}":
        "[ERR] Failed to read the Ubuntu system log: {}",
    "[ERR] 读取中间件日志失败: {}":
        "[ERR] Failed to read the middleware log: {}",
    "[ERR] 读取嵌入式日志失败: {}":
        "[ERR] Failed to read the embedded log: {}",
    "[ERR] 这与「装到一半失败」是两件事：一行安装代码都没跑，不要按网络问题排查":
        "[ERR] This is not a half-finished install: not a single install command ran, so do not "
        "chase it as a network problem",
    "[ERR] 进入示教失败: {}":
        "[ERR] Failed to enter teach mode: {}",
    "[ERR] 退出示教失败: {}":
        "[ERR] Failed to exit teach mode: {}",
    "[ERR] 退出采样失败: {}":
        "[ERR] Failed to stop sampling: {}",
    "[ERR] 重采样失败: {}":
        "[ERR] Resampling failed: {}",
    "[HINT] 期望顺序：{}":
        "[HINT] Expected order: {}",
    "[HINT] 真机上形如 stop 的服务: {}":
        "[HINT] Services on the real robot that look like stop: {}",
    "[HINT] 这类数据多半是旧版本按错误名表录的（缺少 Chest_Z_*/Pitch_Y_* 等），请重新采样；"
    "若刚采完仍然不符，检查本页「机型」是否与实机一致":
        "[HINT] Such data was most likely recorded by an older version against a wrong name "
        "table (Chest_Z_*/Pitch_Y_* missing). Record again; if a fresh recording still "
        "mismatches, check that the model on this page matches the real robot",
    "[INFO] Pico 网卡候选: {}":
        "[INFO] Pico interface candidates: {}",
    "[INFO] SSH模式已切换为远端录制: pid={}, file={}":
        "[INFO] SSH mode switched to remote recording: pid={}, file={}",
    "[INFO] Step1: MoveJ 回到轨迹起点（{} 关节, t={}s）":
        "[INFO] Step1: MoveJ back to the trajectory start ({} joints, t={}s)",
    "[INFO] Step2: MoveJByPath service={}, 分 {} 段, 总时长≈{}s"
    "（每段 ≤{}s，段边界响应暂停；段多会顿，可设 NAVIAI_HUIYANG_CHUNK_SEC=0 改整段）":
        "[INFO] Step2: MoveJByPath service={}, split into {} chunks, total ≈{}s "
        "(each chunk ≤{}s; the pause stops at a chunk boundary; many chunks stutter — set "
        "NAVIAI_HUIYANG_CHUNK_SEC=0 for a single run)",
    "[INFO] Step2: MoveJByPath service={}, 整段一次下发（连续插补，无段间启停）, 总时长≈{}s":
        "[INFO] Step2: MoveJByPath service={}, sent as one chunk (continuous interpolation, no "
        "per-chunk start/stop), total ≈{}s",
    "[INFO] X11启动日志: {}":
        "[INFO] X11 launch log: {}",
    "[INFO] 两个办法：① 回登录页把小脑那一行的「密码」填上，再点「⟳ 一键重连」；"
    "② 启动前设环境变量 NAVIAI_SMALL_PWD=<口令>":
        "[INFO] Two options: (1) go back to the login page, fill in the password on the PICO "
        "row, then click Reconnect; (2) set NAVIAI_SMALL_PWD=<password> before launching",
    "[INFO] 两条出路：① 把本机接到与 Pico 同网段的网络（候选见上，同网段的那个可直接用，"
    "登录页改成「直连」更好）；② 手工在终端执行（OpenSSH 支持链式跳转）： "
    "ssh -Y -J {}@{} {}@{} '/opt/ros/noetic/lib/plotjuggler/plotjuggler'":
        "[INFO] Two ways out: (1) attach this host to the same subnet as the Pico (see the "
        "candidates above; the one on that subnet works directly, and switching the login page "
        "to Direct is even better); (2) run it by hand in a terminal (OpenSSH supports chained "
        "jumps): ssh -Y -J {}@{} {}@{} '/opt/ros/noetic/lib/plotjuggler/plotjuggler'",
    "[INFO] 兜底：在 Pico 上手动执行 sudo bash {}":
        "[INFO] Fallback: run sudo bash {} manually on the Pico",
    "[INFO] 发布能力探测: 空发 {} 帧（目标=当前位姿，不产生运动），单帧中位 {} ms / 平均 {} ms "
    "→ 按 {}% 余量可承受约 {} Hz":
        "[INFO] Publish capability probe: {} no-op frames (target = current pose, no motion), "
        "per-frame median {} ms / mean {} ms → with a {}% margin this sustains about {} Hz",
    "[INFO] 可直接点「本机启动PlotJuggler」，或在终端执行 {}":
        "[INFO] Click Launch PlotJuggler Locally, or run it in a terminal: {}",
    "[INFO] 回放已在第 {} 轮前结束":
        "[INFO] Replay already ended before round {}",
    "[INFO] 回放方式: {}":
        "[INFO] Replay mode: {}",
    "[INFO] 处置建议: {}":
        "[INFO] Suggested action: {}",
    "[INFO] 处置建议: ① 核对上面的 host 是否真的是小脑（经大脑跳转时容易连到大脑）；"
    "② 口令必须是**小脑**登录页那一行填的那个（第 77 章起不再借用大脑口令）；"
    "③ sshpass 只喂一次密码，空口令必然被拒":
        "[INFO] Suggested action: (1) check that the host above really is the PICO (jumping "
        "through ORIN often lands on ORIN); (2) the password must be the one filled on the "
        "**PICO** row of the login page (since chapter 77 the ORIN password is not reused); "
        "(3) sshpass feeds the password only once, so an empty password is always rejected",
    "[INFO] 处置：回登录页把**小脑**那一行的密码填上（不是大脑那行），再点「Pico部署」；"
    "也可设环境变量 NAVIAI_SMALL_PWD=<小脑口令> 后重试":
        "[INFO] Action: go back to the login page, fill in the password on the **PICO** row "
        "(not the ORIN row), then click Deploy to Pico; or set NAVIAI_SMALL_PWD=<PICO password> "
        "and retry",
    "[INFO] 如果小脑口令本身就是空白字符（例如一个空格）：在密码框里输入一个空格后直接点连接 "
    "—— 输入框不显示空格，但程序读到的是空串（长度为 0）才会走到这里，真正的空格不会被当成「没填」":
        "[INFO] If the PICO password really is a whitespace character (a single space, say): type "
        "one space in the password box and connect — the box does not show spaces, but this "
        "branch is only reached when the program read an empty string (length 0); a real space "
        "is never treated as \"not filled in\"",
    "[INFO] 安装包: {}（{} MB）":
        "[INFO] Package: {} ({} MB)",
    "[INFO] 安装包仍在 {}，可在 Pico 上手动执行: sudo bash {}":
        "[INFO] The package is still at {}; you can run sudo bash {} manually on the Pico",
    "[INFO] 安装包已在 {}，可在 Pico 上手动执行: sudo bash {}":
        "[INFO] The package is already at {}; you can run sudo bash {} manually on the Pico",
    "[INFO] 安装命令退出码 {}，但已检测到可执行文件（可能是重复安装的提示）":
        "[INFO] The install command exited with {} but the executable is present (likely just a "
        "duplicate-install notice)",
    "[INFO] 安装目标: {}":
        "[INFO] Install target: {}",
    "[INFO] 完整日志: {}":
        "[INFO] Full log: {}",
    "[INFO] 完整输出: {}；可重新执行「本机部署」修复":
        "[INFO] Full output: {}; run Local Deployment again to repair it",
    "[INFO] 小脑口令来源: {}":
        "[INFO] PICO password source: {}",
    "[INFO] 已修复 PlotJuggler 启动器（补 APPDIR → {}）":
        "[INFO] Repaired the PlotJuggler launcher (added APPDIR → {})",
    "[INFO] 已停住（约第 {}/{} 帧，保持当前位置）；点「继续」从这里接着走":
        "[INFO] Stopped (around frame {}/{}, holding the current position); click Continue to "
        "resume from here",
    "[INFO] 已建立 X11 转发会话 (本地 ssh PID: {})":
        "[INFO] X11 forwarding session established (local ssh PID: {})",
    "[INFO] 已暂停 ServoJ 回放（点击「继续」恢复）":
        "[INFO] ServoJ replay paused (click Continue to resume)",
    "[INFO] 已暂停回放：当前这一段走完即停住（≤{}s），点「继续」接着走；要终止请点「结束」":
        "[INFO] Replay pausing: it stops when the current chunk finishes (≤{}s). Click Continue "
        "to go on, or Stop to abort",
    "[INFO] 已暂停（停在第 {}/{} 段末，保持当前位置）":
        "[INFO] Paused (stopped at the end of chunk {}/{}, holding the current position)",
    "[INFO] 已暂停：当前动作走完即停住（位置保持），点「继续」接着走；要终止请点「结束」":
        "[INFO] Pausing: it stops when the current motion finishes (position held). Click "
        "Continue to go on, or Stop to abort",
    "[INFO] 已有内容未覆盖（如需更新请手动修改）：{} 项":
        "[INFO] Existing entries were left untouched (edit them by hand if they need updating): "
        "{} items",
    "[INFO] 已查找: /opt/ros/*/lib/plotjuggler/plotjuggler、/snap/bin、/usr/local/bin、/usr/bin 及 PATH":
        "[INFO] Searched: /opt/ros/*/lib/plotjuggler/plotjuggler, /snap/bin, /usr/local/bin, "
        "/usr/bin and PATH",
    "[INFO] 已清除上一轮ServoJ数据，开始采样（{} 关节：{} … {}）":
        "[INFO] Cleared the previous ServoJ data; sampling ({} joints: {} … {})",
    "[INFO] 已继续回放：从第 {}/{} 帧续播（剩余 ≈{}s，不重新回起点）":
        "[INFO] Replay resumed from frame {}/{} (≈{}s left, it does not restart from the "
        "beginning)",
    "[INFO] 已请求结束 ServoJ 回放（远端：停发 + 退出伺服模式）":
        "[INFO] Requested ServoJ replay stop (remote: stop publishing + leave servo mode)",
    "[INFO] 已通知小脑结束 ServoJ 回放（stop 哨兵 + SIGTERM）":
        "[INFO] Told the PICO to end ServoJ replay (stop sentinel + SIGTERM)",
    "[INFO] 开始 SSH 远端回放: {} 帧 × {} 轮, {} Hz, arm_type={}, topic={}":
        "[INFO] Starting SSH remote replay: {} frames × {} rounds, {} Hz, arm_type={}, topic={}",
    "[INFO] 开始ServoJ回放: {} 帧 × {} 轮, arm_type={}, topic={}, model={}":
        "[INFO] Starting ServoJ replay: {} frames × {} rounds, arm_type={}, topic={}, model={}",
    "[INFO] 开始{}({})：{} 项 / {}":
        "[INFO] Starting {} ({}): {} items / {}",
    "[INFO] 开始回放: {} 帧 × {} 轮, v={}, time_scale={}, service={}":
        "[INFO] Starting replay: {} frames × {} rounds, v={}, time_scale={}, service={}",
    "[INFO] 开始执行碰撞恢复...":
        "[INFO] Starting collision recovery...",
    "[INFO] 开始部署中间件: {}":
        "[INFO] Starting middleware deployment: {}",
    "[INFO] 找到 {} 个.csv文件":
        "[INFO] Found {} .csv files",
    "[INFO] 数据 {}×{} 已上传小脑，由本机 rospy 直发（不经 ROSBridge，节拍不受网络抖动影响）":
        "[INFO] Data {}×{} uploaded to the PICO; published directly from this host's rospy (it "
        "bypasses ROSBridge, so the cadence is immune to network jitter)",
    "[INFO] 日志将保存到本机目录: {}":
        "[INFO] Logs will be saved to the local directory: {}",
    "[INFO] 日志排查启动: 模式={}":
        "[INFO] Log investigation started: mode={}",
    "[INFO] 时间轴: {} 帧 / {}s（≈{} Hz，time_scale={}），峰值关节速度≈{} rad/s，MoveJ v={}":
        "[INFO] Timeline: {} frames / {}s (≈{} Hz, time_scale={}), peak joint speed ≈{} rad/s, "
        "MoveJ v={}",
    "[INFO] 时间轴规则化: {} 帧原始采样（段内间隔 {}~{} ms，中位 {} ms） → {} 点等间隔下发"
    "（dt={} ms / {} Hz，回放 {}s / 录制跨度 {}s）":
        "[INFO] Timeline regularization: {} raw samples (interval {}~{} ms, median {} ms) → {} "
        "evenly spaced points (dt={} ms / {} Hz, replay {}s / recorded span {}s)",
    "[INFO] 时间轴规则化: {} 帧原始采样（间隔 {}~{} ms，中位 {} ms） → {} 点等间隔下发"
    "（dt={} ms，总时长不变 {}s；间隔不均=速度不均，已拉平）":
        "[INFO] Timeline regularization: {} raw samples (interval {}~{} ms, median {} ms) → {} "
        "evenly spaced points (dt={} ms, total duration unchanged at {}s; uneven spacing means "
        "uneven speed, now levelled out)",
    "[INFO] 本机部署：解包 PlotJuggler AppImage（无需 sudo）":
        "[INFO] Local deployment: extracting the PlotJuggler AppImage (no sudo needed)",
    "[INFO] 本次 SSH(小脑) 会话没有口令记录（key / 代理认证），而 sshpass 这一路必须喂一次密码，"
    "sudo 也要密码 —— 程序手里确实没有小脑口令":
        "[INFO] This SSH(PICO) session carries no password (key / agent auth), yet the sshpass "
        "route must be fed a password once and sudo needs one too — the program genuinely has no "
        "PICO password",
    "[INFO] 机器人状态机: {}":
        "[INFO] Robot state machine: {}",
    "[INFO] 机型: {}, 部署目标: {}, 强制: {}":
        "[INFO] Model: {}, deploy target: {}, force: {}",
    "[INFO] 正在 {} 上执行部署命令...":
        "[INFO] Running the deployment command on {}...",
    "[INFO] 正在上传升级包到 {}...":
        "[INFO] Uploading the upgrade package to {}...",
    "[INFO] 正在保存远程文件({}): {}（{} / {}）":
        "[INFO] Saving the remote file ({}): {} ({} / {})",
    "[INFO] 正在写入 {}:{} …":
        "[INFO] Writing {}:{} …",
    "[INFO] 正在打包 {} 嵌入式日志...":
        "[INFO] Packaging the {} embedded logs...",
    "[INFO] 正在打包 {} 运控日志...":
        "[INFO] Packaging the {} motion-control logs...",
    "[INFO] 正在打开终端执行PlotJuggler安装...":
        "[INFO] Opening a terminal to install PlotJuggler...",
    "[INFO] 正在打开远程文件({}): {}":
        "[INFO] Opening the remote file ({}): {}",
    "[INFO] 正在扫描Pico日志目录: {}":
        "[INFO] Scanning the Pico log directory: {}",
    "[INFO] 正在本机启动PlotJuggler (路径: {})...":
        "[INFO] Launching PlotJuggler locally (path: {})...",
    "[INFO] 正在通过SSH(X11转发)在Pico上启动PlotJuggler ({}, {})...":
        "[INFO] Launching PlotJuggler on the Pico over SSH (X11 forwarding) ({}, {})...",
    "[INFO] 正在重启 {} 中间件服务(zj_humanoid.service)...":
        "[INFO] Restarting the {} middleware service (zj_humanoid.service)...",
    "[INFO] 正在重启 {} 嵌入式服务(sdk_autostart.service)...":
        "[INFO] Restarting the {} embedded service (sdk_autostart.service)...",
    "[INFO] 现状：SSH(小脑) 会话是通的（{}）。paramiko 那一侧不需要明文口令，"
    "但 X11 转发用的是本机 ssh 命令行，必须喂一次密码":
        "[INFO] Current state: the SSH(PICO) session is up ({}). paramiko does not need a "
        "plaintext password, but X11 forwarding uses the local ssh command line, which must be "
        "fed a password once",
    "[INFO] 目标: {}":
        "[INFO] Target: {}",
    "[INFO] 目标jsonl: {}":
        "[INFO] Target jsonl: {}",
    "[INFO] 第 {} 轮跳过 {} 个零位移帧（位姿与上一帧相同）":
        "[INFO] Round {} skipped {} zero-motion frames (pose identical to the previous frame)",
    "[INFO] 第 {} 轮逐帧完成: 下发 {} 次（{} 帧 → 抽稀 {} Hz），录制时长 {}s → 实际 {}s":
        "[INFO] Round {} finished frame by frame: {} publishes ({} frames → thinned to {} Hz), "
        "recorded {}s → actual {}s",
    "[INFO] 第 {}/{} 轮":
        "[INFO] Round {}/{}",
    "[INFO] 终点收敛: 单点 movej 到录制末帧（t={}s）":
        "[INFO] Final convergence: single movej to the last recorded frame (t={}s)",
    "[INFO] 若小脑口令本身就是空白字符（例如一个空格）：密码框里输入一个空格即可，"
    "程序按长度判空，单个空格算「已填」":
        "[INFO] If the PICO password itself is a whitespace character (a single space, say): "
        "type one space in the password box — the program tests emptiness by length, so a single "
        "space counts as filled in",
    "[INFO] 该地址来自 Pico 自己的 ifconfig（登录页填的是 {}）；"
    "认证被拒说明账号/口令不是这个小脑的，或该 IP:22 上是别的机器":
        "[INFO] This address comes from the Pico's own ifconfig (the login page has {}); "
        "authentication was rejected, so the account/password belongs to another machine, or "
        "something else answers on that IP:22",
    "[INFO] 请在弹出的终端窗口中输入sudo密码完成安装":
        "[INFO] Enter the sudo password in the terminal window that just opened to finish the "
        "installation",
    "[INFO] 请将安装包放入:":
        "[INFO] Put the package into:",
    "[INFO] 轨迹低通 {} Hz（去手抖）：逐点最大偏差 {}°，首末位姿不变":
        "[INFO] Trajectory low-pass at {} Hz (removes hand shake): max deviation {}° per point, "
        "first and last poses unchanged",
    "[INFO] 进入全身示教 teach_arm_type={}（采样需单独点击「开始采样」）":
        "[INFO] Entering whole-body teach mode, teach_arm_type={} (sampling starts only when you "
        "click Start Sampling)",
    "[INFO] 远端录制停止: {}":
        "[INFO] Remote recording stopped: {}",
    "[INFO] 连通性: {}":
        "[INFO] Connectivity: {}",
}
EN_LOG_TPL.update(_PART1)

# ---------------------------------------------------------------------------
# PART 2 · 161–290：[OK] / [WARN] / [REQ] 结果行
# ---------------------------------------------------------------------------
_PART2 = {
    "[OK] Pico PlotJuggler已部署: {} ({})，跳过部署":
        "[OK] Pico PlotJuggler already deployed: {} ({}); deployment skipped",
    "[OK] Pico PlotJuggler部署完成: {} ({})":
        "[OK] Pico PlotJuggler deployment finished: {} ({})",
    "[OK] X11 转发将使用: {}":
        "[OK] X11 forwarding will use: {}",
    "[OK] {} ← {} SN={} 端口={}":
        "[OK] {} ← {} SN={} port={}",
    "[OK] {} 复位后下发成功":
        "[OK] {} published successfully after the reset",
    "[OK] {}嵌入式日志已下载到: {}":
        "[OK] {} embedded logs downloaded to: {}",
    "[OK] {}嵌入式日志已打包在远程: ~/CodeFiles/embedded_logs/embedded_logs.tar.gz":
        "[OK] {} embedded logs packaged remotely at: ~/CodeFiles/embedded_logs/embedded_logs.tar.gz",
    "[OK] {}成功({}): {} -> {}":
        "[OK] {} succeeded ({}): {} -> {}",
    "[OK] {}运控日志已下载到: {}":
        "[OK] {} motion-control logs downloaded to: {}",
    "[OK] {}运控日志已打包在远程: ~/CodeFiles/logs/motion_logs.tar.gz":
        "[OK] {} motion-control logs packaged remotely at: ~/CodeFiles/logs/motion_logs.tar.gz",
    "[OK] {}重启中间件完成: {}":
        "[OK] {} middleware restart finished: {}",
    "[OK] {}重启嵌入式已下发: {}":
        "[OK] {} embedded-service restart sent: {}",
    "[OK] 上肢命令状态: {}":
        "[OK] Upper-limb command state: {}",
    "[OK] 中间件部署完成({})":
        "[OK] Middleware deployment finished ({})",
    "[OK] 伺服参数已按新频率重设 [{}]: time={} ms":
        "[OK] Servo parameters re-applied for the new rate [{}]: time={} ms",
    "[OK] 伺服参数已设置 [{}]: {}（time 与下发周期同源: {} ms / {} Hz）":
        "[OK] Servo parameters applied [{}]: {} (time shares the publish period: {} ms / {} Hz)",
    "[OK] 关键字过滤 {} 后应用事件: {} 条 (过滤前 {} 条)":
        "[OK] Application events after keyword filter {}: {} entries (before filtering: {})",
    "[OK] 匹配到 {} 个嵌入式压缩日志":
        "[OK] Matched {} compressed embedded log bundles",
    "[OK] 复位后 {} 下发成功":
        "[OK] {} published successfully after the reset",
    "[OK] 复位后第 {} 帧下发成功":
        "[OK] Frame {} published successfully after the reset",
    "[OK] 大脑 SSH 已连接（{}@{}）":
        "[OK] ORIN SSH connected ({}@{})",
    "[OK] 安装将使用: {}":
        "[OK] Installation will use: {}",
    "[OK] 已从 {} 读取并回填表单":
        "[OK] Read from {} and filled the form",
    "[OK] 已停止上肢（{}）{}":
        "[OK] Upper limb stopped ({}){}",
    "[OK] 已停止上肢（{}），命令状态: {}":
        "[OK] Upper limb stopped ({}); command state: {}",
    "[OK] 已加载 {}: {} 条":
        "[OK] Loaded {}: {} entries",
    "[OK] 已定位: {}":
        "[OK] Located: {}",
    "[OK] 已导出NPZ: {} ({} 帧, shape={})":
        "[OK] NPZ exported: {} ({} frames, shape={})",
    "[OK] 已导出NPZ: {} | model={} | raw={}帧 | resampled={}帧 @ {}Hz":
        "[OK] NPZ exported: {} | model={} | raw={} frames | resampled={} frames @ {}Hz",
    "[OK] 已导出：{}":
        "[OK] Exported: {}",
    "[OK] 已成功导出 {}/{} 个.csv文件到: {}":
        "[OK] Exported {}/{} .csv files to: {}",
    "[OK] 已打开终端窗口，请在其中输入sudo密码":
        "[OK] A terminal window is open; enter the sudo password there",
    "[OK] 已打开远程文件({}): {} · {} · {} · {} 行 · {}":
        "[OK] Remote file opened ({}): {} · {} · {} · {} lines · {}",
    "[OK] 已按 上/头/下/左/右 顺序预填 {} 个空位置":
        "[OK] Pre-filled {} empty slots in the order upper/head/lower/left/right",
    "[OK] 已记录初始帧: {} 个关节；采样方式={}":
        "[OK] Initial frame recorded: {} joints; sampling mode={}",
    "[OK] 已退出伺服模式（clear_params [{}]）":
        "[OK] Left servo mode (clear_params [{}])",
    "[OK] 已退出示教, 共录制 {} 帧, 时长 {}s":
        "[OK] Teach mode exited; {} frames recorded, {}s total",
    "[OK] 已退出示教, 当前共 {} 帧, 时长 {}s":
        "[OK] Teach mode exited; {} frames so far, {}s total",
    "[OK] 已退出采样, 共录制 {} 帧, 时长 {}s":
        "[OK] Sampling stopped; {} frames recorded, {}s total",
    "[OK] 已选择远程文件({}): {}":
        "[OK] Remote file selected ({}): {}",
    "[OK] 应用层匹配jsonl文件 {} 个":
        "[OK] Matched {} app-layer jsonl files",
    "[OK] 应用层有效事件总数: {}":
        "[OK] Total valid app-layer events: {}",
    "[OK] 当前共 {} 帧, 时长 {}s":
        "[OK] {} frames so far, {}s total",
    "[OK] 整段轨迹回放完成（实际耗时 {}s）":
        "[OK] Whole-trajectory replay finished (took {}s)",
    "[OK] 时间范围内应用事件: {} 条":
        "[OK] Application events in the time window: {} entries",
    "[OK] 本机PlotJuggler已启动 (PID: {})":
        "[OK] Local PlotJuggler started (PID: {})",
    "[OK] 本机PlotJuggler已部署: {} (版本 {})，跳过部署":
        "[OK] Local PlotJuggler already deployed: {} (version {}); deployment skipped",
    "[OK] 步骤{}已完成: {}":
        "[OK] Step {} finished: {}",
    "[OK] 没有需要清理的残留":
        "[OK] Nothing left to clean up",
    "[OK] 示教{}成功 [{}]":
        "[OK] Teach {} succeeded [{}]",
    "[OK] 示教{}成功(SSH) [{}]":
        "[OK] Teach {} succeeded (SSH) [{}]",
    "[OK] 第 {} 轮完成: 发布 {} 帧, 录制时长 {}s → 实际 {}s":
        "[OK] Round {} finished: {} frames published, recorded {}s → actual {}s",
    "[OK] 草稿已保存到 {}":
        "[OK] Draft saved to {}",
    "[OK] 远程文件保存成功: {}{}":
        "[OK] Remote file saved: {}{}",
    "[OK] 采集完成：填入 {} 项":
        "[OK] Detection finished: {} fields filled",
    "[REQ] 尝试{}: {}":
        "[REQ] Trying {}: {}",
    "[WARN] Pico PlotJuggler 启动失败：SSH 认证被拒（退出码 {}）":
        "[WARN] Pico PlotJuggler failed to start: SSH authentication rejected (exit code {})",
    "[WARN] Pico PlotJuggler 进程已退出，退出码 {}":
        "[WARN] The Pico PlotJuggler process exited with code {}",
    "[WARN] ROS 调用失败 [{}]: {}":
        "[WARN] ROS call failed [{}]: {}",
    "[WARN] ROS{}调用异常，改走SSH: {}":
        "[WARN] ROS{} call errored, falling back to SSH: {}",
    "[WARN] SSH 调用失败 [{}]: {}":
        "[WARN] SSH call failed [{}]: {}",
    "[WARN] clear_params 未成功（{}），若后续 movej 报 Protected，请点「结束」或重启中间件":
        "[WARN] clear_params did not succeed ({}); if a later movej reports Protected, click "
        "Stop or restart the middleware",
    "[WARN] joint_states 的关节名与机型名表不是同一套，已按报文自身顺序对齐（{} 个关节）；"
    "若动作与示教不一致，请核对机型选择":
        "[WARN] The joint names in joint_states do not match the model name table; aligned by the "
        "message's own order ({} joints). If the motion differs from the teach run, check the "
        "model selection",
    "[WARN] {} 已调用但命令状态仍为: {}，继续试下一个候选":
        "[WARN] {} was called but the command state is still: {}; trying the next candidate",
    "[WARN] {} 被拒（上肢命令状态非 Stopped），停止上肢复位后重试一次":
        "[WARN] {} was rejected (upper-limb command state is not Stopped); stopping the limb, "
        "resetting, and retrying once",
    "[WARN] {} 被拒（上肢命令状态非 Stopped），复位后重试一次":
        "[WARN] {} was rejected (upper-limb command state is not Stopped); retrying once after "
        "the reset",
    "[WARN] {} 调用失败: {}；回退 {}":
        "[WARN] {} call failed: {}; falling back to {}",
    "[WARN] {}：关节数 {} 与部位 {} 期望 {} 不一致，控制器可能回 mask 不匹配（期望顺序：{}）":
        "[WARN] {}: {} joints but part {} expects {}; the controller may return a mask mismatch "
        "(expected order: {})",
    "[WARN] 上肢命令状态不是 Stopped: {}":
        "[WARN] Upper-limb command state is not Stopped: {}",
    "[WARN] 上肢命令状态异常（{}），尝试停止上肢复位":
        "[WARN] Upper-limb command state is abnormal ({}); trying to stop the limb and reset",
    "[WARN] 上肢命令状态无法判定（{}），按可执行处理":
        "[WARN] Upper-limb command state cannot be determined ({}); treating it as runnable",
    "[WARN] 下载失败 {}: {}":
        "[WARN] Download failed {}: {}",
    "[WARN] 停止上肢失败{}：候选服务均不可用，若运动未停下请用示教器/急停":
        "[WARN] Failed to stop the upper limb{}: no candidate service is available; if the "
        "motion has not stopped, use the teach pendant or the emergency stop",
    "[WARN] 停止服务 {} 不可用: {}":
        "[WARN] Stop service {} is unavailable: {}",
    "[WARN] 停止服务 {} 不可用{}: {}":
        "[WARN] Stop service {} is unavailable{}: {}",
    "[WARN] 停止远端录制失败: {}":
        "[WARN] Failed to stop remote recording: {}",
    "[WARN] 删除失败: {}":
        "[WARN] Delete failed: {}",
    "[WARN] 加载脚本配置失败: {}":
        "[WARN] Failed to load the script configuration: {}",
    "[WARN] 参考口径 {} 不可用，已回退 {}（参数一致）":
        "[WARN] Reference {} is unavailable; fell back to {} (same parameters)",
    "[WARN] 发布能力探测失败（{}），按配置 {} Hz 继续":
        "[WARN] Publish capability probe failed ({}); continuing at the configured {} Hz",
    "[WARN] 启动观察线程异常: {}":
        "[WARN] The watch thread errored on start: {}",
    "[WARN] 安装命令返回成功，但未找到 plotjuggler 可执行文件，安装可能未真正生效":
        "[WARN] The install command reported success but no plotjuggler executable was found; "
        "the installation may not have taken effect",
    "[WARN] 安装命令退出码 {}，未检测到 plotjuggler：{}":
        "[WARN] Install command exited with {} and no plotjuggler was detected: {}",
    "[WARN] 实际使用的目标是: {}":
        "[WARN] The target actually used is: {}",
    "[WARN] 实际耗时比录制时长长 {}%（publish 跟不上节拍）。ServoJ 靠等间隔节拍保证速度，"
    "时间被拉长意味着整段变慢；请降到 NAVIAI_SERVOJ_PLAY_HZ={} 或改用 SSH 远端通道":
        "[WARN] Actual duration is {}% longer than the recording (publishing cannot keep the "
        "cadence). ServoJ relies on evenly spaced ticks for speed, so a stretched timeline means "
        "the whole run is slower; lower NAVIAI_SERVOJ_PLAY_HZ to {} or switch to the SSH remote "
        "channel",
    "[WARN] 小脑未连接，无法检测远程文件":
        "[WARN] PICO is not connected, so remote files cannot be checked",
    "[WARN] 尝试{}失败: {}":
        "[WARN] Attempt {} failed: {}",
    "[WARN] 尝试{}执行异常: {}":
        "[WARN] Attempt {} raised: {}",
    "[WARN] 应用层未找到匹配的 jsonl 文件（目录: {}，目标: {}），将继续提取其他日志":
        "[WARN] No matching app-layer jsonl file (directory: {}, target: {}); other logs will "
        "still be extracted",
    "[WARN] 应用日志目录不存在或不可访问: {}，将继续提取其他日志":
        "[WARN] The application log directory is missing or inaccessible: {}; other logs will "
        "still be extracted",
    "[WARN] 当前机型 {} 不支持此脚本":
        "[WARN] The current model {} does not support this script",
    "[WARN] 录制帧关节数({})与当前机型关节数({})不一致，按帧原样下发，"
    "请确认录制时的机型与「型号」下拉一致":
        "[WARN] The recorded frame has {} joints but the current model has {}; frames are sent "
        "as-is — make sure the model selected when recording matches the Model dropdown",
    "[WARN] 录制断流 {} 处且两端位姿差最大 {}°：丢帧期间机器人确实动过，已按 {} rad/s "
    "限速插值过渡 {}s（该段无录制数据，请复核安全）":
        "[WARN] Recording dropped out at {} points with a max pose gap of {}°: the robot really "
        "did move while frames were lost, so the gap is bridged at {} rad/s over {}s (no "
        "recorded data there — re-check safety)",
    "[WARN] 录制断流 {} 处（最长 {}s，判定阈值 {}s）：两端位姿差 ≤ {}°，"
        "属于空闲/丢帧，已从时间轴剔除共 {}s（不会凭空造出运动）":
        "[WARN] Recording dropped out at {} points (longest {}s, threshold {}s): the pose gap is "
        "≤ {}°, i.e. idle time or lost frames, so {}s were removed from the timeline (no motion "
        "is invented)",
    "[WARN] 录制时间轴抖动 {}×（{}~{} ms）：采样率不稳，动作细节可能已丢帧；"
        "回放按等间隔拉平，但建议检查 ROSBridge 带宽/录制频率":
        "[WARN] Recording timeline jitter ×{} ({}~{} ms): the sample rate is unstable, so fine "
        "motion detail may have been dropped. Replay is levelled to even spacing, but check "
        "ROSBridge bandwidth and the recording rate",
    "[WARN] 整段回放不可用，本次及后续改用逐帧单点 movej"
    "（逐帧下发对控制器命令状态更敏感，必要时降低时间缩放）":
        "[WARN] Whole-trajectory replay is unavailable; this and later runs use per-frame single "
        "movej (frame-by-frame publishing is more sensitive to the controller command state — "
        "lower the time scale if needed)",
    "[WARN] 有 {} 帧时间戳没有前进或关节数不符，已丢弃，不影响时间轴":
        "[WARN] Dropped {} frames whose timestamp did not advance or whose joint count "
        "mismatched; the timeline is unaffected",
    "[WARN] 未找到: {}":
        "[WARN] Not found: {}",
    "[WARN] 未读取到上肢命令状态（cmd_states），跳过前置检查；"
    "若仍报 Protected，请手动点「结束」后重试":
        "[WARN] Could not read the upper-limb command state (cmd_states); the pre-check was "
        "skipped. If Protected still appears, click Stop manually and retry",
    "[WARN] 未连接 SSH({})，本次跳过该目标":
        "[WARN] SSH({}) is not connected; this target is skipped",
    "[WARN] 本机发不出 {} Hz：下发频率降为 {} Hz（点数 {} → {}，总时长不变，动作幅度不变）":
        "[WARN] This host cannot sustain {} Hz: the publish rate drops to {} Hz (points {} → {}, "
        "total duration and motion amplitude unchanged)",
    "[WARN] 本机读到的 joint_states 未能对齐机型名表，已跳过初始帧；SSH 模式由小脑侧采样":
        "[WARN] The local joint_states could not be aligned to the model name table; the initial "
        "frame was skipped. In SSH mode sampling happens on the PICO side",
    "[WARN] 本节拍落后 {}/{} 帧（最大 {} ms），已按实际时间顺延、未跳帧；"
    "若频繁出现请降低 NAVIAI_SERVOJ_PLAY_HZ（当前 {}）或改用 SSH 远端通道":
        "[WARN] This tick fell behind by {}/{} frames (max {} ms); it was shifted by the real "
        "elapsed time and no frame was skipped. If it happens often, lower "
        "NAVIAI_SERVOJ_PLAY_HZ (currently {}) or switch to the SSH remote channel",
    "[WARN] 段内采样疏密不均 {}×（{}~{} ms），已按等间隔重采样抚平":
        "[WARN] Intra-chunk sampling is uneven ×{} ({}~{} ms); resampled to even spacing",
    "[WARN] 没取到 Pico 的网卡地址（ifconfig/ip 无输出），退回登录页填的 {} 试试":
        "[WARN] Could not get the Pico interface address (ifconfig/ip produced nothing); falling "
        "back to the {} entered on the login page",
    "[WARN] 清理上次远端录制失败: {}":
        "[WARN] Failed to clean up the previous remote recording: {}",
    "[WARN] 示教{}失败 [{}]: {}":
        "[WARN] Teach {} failed [{}]: {}",
    "[WARN] 示教{}异常 [{}]: {}":
        "[WARN] Teach {} raised [{}]: {}",
    "[WARN] 第 {} 帧关节数据无法对齐机型名表（命中 {}），本帧已丢弃。"
    "期望 {} 个（{} … {}），实际收到 {} 个（{} … {}）；请核对本页「机型」是否与实际机器人一致":
        "[WARN] Frame {} joint data could not be aligned to the model name table ({} matched); "
        "the frame was dropped. Expected {} ({} … {}), received {} ({} … {}). Check that the "
        "model on this page matches the real robot",
    "[WARN] 第 {} 帧被拒（上肢命令状态非 Stopped），尝试停止上肢复位后重试一次":
        "[WARN] Frame {} was rejected (upper-limb command state is not Stopped); stopping the "
        "limb, resetting, and retrying once",
    "[WARN] 终点收敛失败（不影响轨迹本身）: {}":
        "[WARN] Final convergence failed (the trajectory itself is unaffected): {}",
    "[WARN] 该部位没有 movej_by_path 服务（{}）":
        "[WARN] This part has no movej_by_path service ({})",
    "[WARN] 该部位没有单点 movej 服务，跳过 Step1（回放将从 frames[0] 的目标位姿起步）":
        "[WARN] This part has no single-point movej service; Step1 is skipped (replay starts "
        "from the target pose of frames[0])",
    "[WARN] 读取上肢命令状态失败: {}":
        "[WARN] Failed to read the upper-limb command state: {}",
    "[WARN] 轨迹点过多（≈{} 点），自动切成 {} 段下发（每段约 {}s）；"
    "段数越多越容易顿，长轨迹建议缩短录制时长":
        "[WARN] The trajectory is long (≈{} points) and was split into {} chunks (about {}s "
        "each); more chunks stutter more, so record shorter takes for long motions",
    "[WARN] 轨迹里有 {} 个点的关节速度 >{} rad/s（峰值 {} @第 {}/{} 帧）："
    "控制器跟不上这类尖峰时会被判跟随误差 → Protected。若回放中途失败，先调大「时间缩放」重试，"
    "或重录这一段":
        "[WARN] {} points exceed {} rad/s joint speed (peak {} at frame {}/{}): when the "
        "controller cannot keep up with such spikes it reports a following error → Protected. "
        "If replay fails midway, raise the time scale and retry, or re-record this section",
    "[WARN] 远端 {} 信号发送失败: {}":
        "[WARN] Failed to send the remote {} signal: {}",
    "[WARN] 远端备份失败（继续保存）: {}":
        "[WARN] Remote backup failed (saving continues): {}",
    "[WARN] 远端录制一帧都没采到：远端脚本只在「名表里的关节全部出现」时才落盘，"
    "说明 /zj_humanoid/upperlimb/joint_states 的关节名与本页机型名表对不上（或该话题没在发布）。"
    "请核对「机型」下拉，并在小脑执行 rostopic echo -n 1 /zj_humanoid/upperlimb/joint_states "
    "看实际名字":
        "[WARN] Remote recording captured no frames: the remote script only writes once every "
        "joint in the name table has appeared, so the joint names on "
        "/zj_humanoid/upperlimb/joint_states do not match this page's model name table (or the "
        "topic is not publishing). Check the Model dropdown and run rostopic echo -n 1 "
        "/zj_humanoid/upperlimb/joint_states on the PICO to see the actual names",
    "[WARN] 远端录制回传失败: {}":
        "[WARN] Remote recording transfer failed: {}",
    "[WARN] 部位 {} 没有单点 movej，跳过回起点（直接开始伺服跟随）":
        "[WARN] Part {} has no single-point movej; skipping the return-to-start (servo tracking "
        "begins directly)",
    "[WARN] 采样帧数已达上限 {}，后续帧不再记录（长动作请分段录制，或调低 NAVIAI_HUIYANG_REC_HZ）":
        "[WARN] Sampling reached the {} frame cap; further frames are not recorded (record long "
        "motions in sections, or lower NAVIAI_HUIYANG_REC_HZ)",
    "[WARN] 高频订阅不可用，采样率只有约 1 Hz：回放会丢掉快速动作的峰值，"
        "需要更高保真请连接 ROSBridge":
        "[WARN] The high-rate subscription is unavailable, so sampling runs at about 1 Hz: "
        "replay will lose the peaks of fast motion. Connect ROSBridge for higher fidelity",
    "[WARN] 高频采样订阅失败，退回 0.5s 定时采样: {}":
        "[WARN] High-rate sampling subscription failed; falling back to 0.5s polling: {}",
}
EN_LOG_TPL.update(_PART2)

# ---------------------------------------------------------------------------
# PART 3 · 291–446：状态行、数据可视化、工厂测试、文件选择等零散文案
# ---------------------------------------------------------------------------
_PART3 = {
    "[dry-run] 共 {} 项，可回收 {}":
        "[dry-run] {} entries in total, reclaimable {}",
    "[{}] 中间件部署结束：成功 {} 个（{}），失败 {} 个（{}）":
        "[{}] Middleware deployment finished: {} succeeded ({}), {} failed ({})",
    "[序列动作] 启动加载失败: {}":
        "[Sequence] Failed to load on startup: {}",
    "[数据可视化]   当前解释器: {}  (Python {})":
        "[Data Viz]   Current interpreter: {}  (Python {})",
    "[数据可视化]   或在本目录执行 ./setup.sh（会补齐全部依赖）":
        "[Data Viz]   Or run ./setup.sh in this directory (it installs every dependency)",
    "[数据可视化]   缺少模块 '{}' —— 用同一解释器补装即可恢复：":
        "[Data Viz]   Missing module '{}' — reinstall with the same interpreter to recover:",
    "[数据可视化]   这是打包版：缺的模块没有打进包体，需要重新打包":
        "[Data Viz]   This is the packaged build: the missing module was not bundled, so it "
        "must be re-packed",
    "[数据可视化] ✓ 模块导入成功":
        "[Data Viz] ✓ Module imported successfully",
    "[数据可视化] ✗ 页面构造失败: {}: {}":
        "[Data Viz] ✗ Page construction failed: {}: {}",
    "[远端] {}":
        "[Remote] {}",
    "[采集] {}":
        "[Detect] {}",
    "[页面切换] 切换到: {}, 索引: {}":
        "[Page] Switching to: {}, index: {}",
    "[页面切换] 警告: {} 不在 stack 中":
        "[Page] Warning: {} is not in the stack",
    "[页面切换] 警告: {} 页面不存在":
        "[Page] Warning: page {} does not exist",
    "[页面初始化] HAS_DATA_VIZ: {}":
        "[Page init] HAS_DATA_VIZ: {}",
    "[页面初始化] ✓ 已添加 data_viz 页面":
        "[Page init] ✓ data_viz page added",
    "[页面初始化] ✗ data_viz 模块未加载，改用诊断占位页":
        "[Page init] ✗ data_viz module not loaded; using the diagnostic placeholder instead",
    "matplotlib 可用但无法创建绘图窗口（{}）。建议执行 pip install pyqtgraph。":
        "matplotlib is available but no plot window could be created ({}). "
        "Consider running pip install pyqtgraph.",
    "pyqtgraph 与 matplotlib 均不可用（{}）。请执行 pip install pyqtgraph 后重试。":
        "Neither pyqtgraph nor matplotlib is available ({}). Run pip install pyqtgraph and "
        "retry.",
    "pyqtgraph 绘图失败（{}），且 matplotlib 回退也不可用。请执行 pip install pyqtgraph 后重试。":
        "pyqtgraph plotting failed ({}), and the matplotlib fallback is unavailable too. Run "
        "pip install pyqtgraph and retry.",
    "tomllib 解析失败，回退内置解析器: {}":
        "tomllib failed to parse; falling back to the built-in parser: {}",
    "{}  ({} 个分量)":
        "{}  ({} components)",
    "{} -> {} (起始时间={})":
        "{} -> {} (start={})",
    "{} / {} · 帧 {}/{}":
        "{} / {} · frame {}/{}",
    "{} | ORIN延迟: {}":
        "{} | ORIN latency: {}",
    "{} | PICO延迟: {}":
        "{} | PICO latency: {}",
    "{} 不是合法 IPv4: {}":
        "{} is not a valid IPv4 address: {}",
    "{} 传输结束：{}":
        "{} transfer finished: {}",
    "{} 最后保存帧: {}":
        "{} last saved frame: {}",
    "{} 未填写":
        "{} is empty",
    "{} 机器人":
        "{} robot",
    "{} 画面:":
        "{} view:",
    "{} 相机填了型号但没填序列号":
        "{} camera has a model but no serial number",
    "{} 等待画面":
        "{} waiting for a frame",
    "{}({}) 不通":
        "{}({}) unreachable",
    "{}({}) 可连":
        "{}({}) reachable",
    "{}. 型号={}  序列号={}  USB端口={}  主机={}":
        "{}. model={}  serial={}  USB port={}  host={}",
    "{}: 无图像":
        "{}: no image",
    "{}:无数据":
        "{}: no data",
    "{}图像":
        "{} image",
    "{}必须检测":
        "{} must be detected",
    "{}话题":
        "{} topic",
    "{}（固定：嵌入式/中间件服务仅部署在小脑）":
        "{} (fixed: embedded/middleware services are deployed only on PICO)",
    "⏱️ 执行超时 ({}s)，已自动终止":
        "⏱️ Execution timed out ({}s) and was terminated",
    "⏹️ 执行已取消":
        "⏹️ Execution cancelled",
    "▶ 继续":
        "▶ Continue",
    "● SSH 大脑 已连接":
        "● SSH ORIN connected",
    "● SSH 大脑 未连接":
        "● SSH ORIN disconnected",
    "● SSH 小脑 已连接":
        "● SSH PICO connected",
    "● SSH 小脑 未连接":
        "● SSH PICO disconnected",
    "✅ 安装完成，可进入下一步":
        "✅ Installation finished; you can move on to the next step",
    "✅ 结果已保存到 {}":
        "✅ Result saved to {}",
    "不支持的文件":
        "Unsupported file",
    "不支持的文件格式: {}":
        "Unsupported file format: {}",
    "交互会话进行中":
        "An interactive session is running",
    "以下项目未打钩: {}\n是否仍要确认完成？":
        "These items are not checked: {}\nConfirm completion anyway?",
    "共释放 {}":
        "Released {} in total",
    "关节覆盖: Chest/Shoulder/Elbow/Wrist/Neck/Waist/Lifting":
        "Joint coverage: Chest/Shoulder/Elbow/Wrist/Neck/Waist/Lifting",
    "加载配置失败: {}":
        "Failed to load the configuration: {}",
    "动作{}":
        "Motion {}",
    "动作{}.{}":
        "Motion {}.{}",
    "原始错误: {}: {}":
        "Original error: {}: {}",
    "命令格式错误":
        "Malformed command",
    "图像 {} 路 / 全部 {} 个话题":
        "{} image streams / {} topics in total",
    "备注: {}":
        "Note: {}",
    "大脑: JetPack={} 机型={} 中间件={} 基础镜像={} 软件集={}":
        "ORIN: JetPack={} model={} middleware={} base image={} software set={}",
    "头部相机必须检测: {}":
        "Head camera must be detected: {}",
    "完成时间: {}":
        "Finished at: {}",
    "容器内执行: {}":
        "Runs inside the container: {}",
    "就绪":
        "Ready",
    "已保存: {} | {}":
        "Saved: {} | {}",
    "已停止: {}帧":
        "Stopped: {} frames",
    "已导出到 {}":
        "Exported to {}",
    "已打开: {} | {}":
        "Opened: {} | {}",
    "已绘制 {} 条，缓存 {} 条（勾选即刻显示）":
        "Plotted {} series, cached {} (tick to show instantly)",
    "已订阅: {} ({})":
        "Subscribed: {} ({})",
    "已选 {} / {}":
        "Selected {} / {}",
    "序列{}":
        "Sequence {}",
    "当前: Step {}/6":
        "Now: Step {}/6",
    "当前: 第 {}/{} 遍":
        "Now: pass {}/{}",
    "当前序列型号: {}":
        "Current sequence model: {}",
    "当前序列型号: {} 条轨迹":
        "Current sequence model: {} trajectories",
    "当前无交互会话":
        "No interactive session",
    "当前机型不支持":
        "Not supported by the current model",
    "总体结果: {}":
        "Overall result: {}",
    "或 ~/Downloads":
        "or ~/Downloads",
    "把所有面板恢复到数据全览范围（快捷键 A）":
        "Restore every panel to the full data range (shortcut A)",
    "文件: {}":
        "File: {}",
    "文件信息:\n  • 文件名: {}\n  • 大小: {}\n  • 修改时间: {}\n  • ✅ 文件有效":
        "File info:\n  • Name: {}\n  • Size: {}\n  • Modified: {}\n  • ✅ File is valid",
    "文件信息:\n  未选择文件":
        "File info:\n  no file selected",
    "新工厂测试报告 (New Factory Test Report)":
        "New Factory Test Report",
    "无法创建曲线窗口。\n{}":
        "Cannot create the plot window.\n{}",
    "旧构建产物（rename 隔离）":
        "Old build artifacts (renamed aside)",
    "时长: {} s · {} 帧":
        "Duration: {} s · {} frames",
    "暂不支持命令: {}":
        "Command not supported yet: {}",
    "最多 {} 点":
        "At most {} points",
    "机型: {}":
        "Model: {}",
    "样本数: {}":
        "Samples: {}",
    "检测中...":
        "Detecting...",
    "正在解析 {}… 已读 {} 行":
        "Parsing {}… {} lines read",
    "步骤 {} / {}":
        "Step {} / {}",
    "步骤 {}/{} · {} · 目标: {} · {}":
        "Step {}/{} · {} · target: {} · {}",
    "步骤{}":
        "Step {}",
    "步骤{} {}: {}":
        "Step {} {}: {}",
    "没有可绘制的数据。":
        "No data to plot.",
    "测试内容: 全身MoveJ至Home点 → 各关节正负限位测试 → 回到Origin点":
        "Test content: whole-body MoveJ to the Home point → per-joint positive/negative limit "
        "test → return to the Origin point",
    "测试内容: 预设手势执行 → 随机手势 → 关节位置控制 → 数据帧正确性验证":
        "Test content: preset gestures → random gestures → joint position control → data-frame "
        "correctness check",
    "测试脚本: testcase/wa{}/fat/fat_mw_dexhand.py":
        "Test script: testcase/wa{}/fat/fat_mw_dexhand.py",
    "测试脚本: testcase/wa{}/fat/fat_mw_upperlimb_movej.py":
        "Test script: testcase/wa{}/fat/fat_mw_upperlimb_movej.py",
    "状态: {}":
        "Status: {}",
    "生成工具: Naviai 工厂测试系统  |  {}":
        "Generated by: Naviai Factory Test System  |  {}",
    "生成时间: {}":
        "Generated at: {}",
    "用户选择: 使用远程原有软件包":
        "User choice: use the existing package on the remote host",
    "用户选择: 覆盖上传新软件包":
        "User choice: upload and overwrite with a new package",
    "用法: rosservice call /service_name '{\"key\":\"value\"}'":
        "Usage: rosservice call /service_name '{\"key\":\"value\"}'",
    "用法: rostopic echo /topic_name [--once]":
        "Usage: rostopic echo /topic_name [--once]",
    "监听中":
        "Listening",
    "目标位置: {}":
        "Target position: {}",
    "相机: 检测到 {} 台（已按 上/头/下/左/右 顺序预填）":
        "Cameras: {} detected (pre-filled in the order upper/head/lower/left/right)",
    "相机序列号重复（{}）: {}":
        "Duplicate camera serial ({}): {}",
    "确定要部署中间件升级包吗？\n目标：{}\n机型：{}\n升级包：{}\n部署期间机器人将短时不可用。":
        "Deploy the middleware upgrade package?\nTarget: {}\nModel: {}\nPackage: {}\n"
        "The robot will be briefly unavailable during deployment.",
    "示教中":
        "Teaching",
    "移动速度: {} m/s":
        "Linear speed: {} m/s",
    "结论:":
        "Conclusion:",
    "结论: {}":
        "Conclusion: {}",
    "绘图组件加载失败：{}":
        "Failed to load the plotting components: {}",
    "胸部相机必须检测: {}":
        "Chest camera must be detected: {}",
    "脚本: {}":
        "Script: {}",
    "覆盖手型: 左手 + 右手":
        "Hand coverage: left hand + right hand",
    "路径: {}":
        "Path: {}",
    "轨迹中没有关节字段。":
        "The trajectory has no joint fields.",
    "转向速度: {} rad/s":
        "Turn speed: {} rad/s",
    "运行中: {} | 已完成: {} | 失败: {}":
        "Running: {} | Done: {} | Failed: {}",
    "这个功能只读取 CSV 文件（首行是列名，含时间列）。":
        "This feature only reads CSV files (the first row holds the column names and must "
        "include a time column).",
    "这里显示应用层jsonl事件、中间件日志、Ubuntu系统日志和嵌入式日志的排查结果。\n"
    "指定时段/就近时间：通过 journalctl 按时间窗口提取中间件与系统日志，并匹配嵌入式压缩包。\n"
    "结果会写入「保存目录」（日志包内含 application_events.jsonl / middleware.log / "
    "ubuntu_system.log / summary.txt，命中压缩包时一并下载）。":
        "This shows investigation results for app-layer jsonl events, middleware logs, Ubuntu "
        "system logs and embedded logs.\n"
        "Time window / nearest time: journalctl extracts middleware and system logs for the "
        "window and matches embedded bundles.\n"
        "Results go to the save directory (the bundle contains application_events.jsonl / "
        "middleware.log / ubuntu_system.log / summary.txt, plus the matched archive when found).",
    "连接已中断":
        "Connection lost",
    "选择上传目标目录":
        "Choose the upload target directory",
    "选择下载源文件":
        "Choose the file to download",
    "选择下载源目录":
        "Choose the directory to download",
    "选择应用日志文件":
        "Choose the application log file",
    "选择远程文件":
        "Choose a remote file",
    "通道: {}":
        "Channel: {}",
    "速度 {}: {}":
        "Speed {}: {}",
    "速度={}({})":
        "speed={}({})",
    "采样中":
        "Sampling",
    "采样中 · {} 帧":
        "Sampling · {} frames",
    "采样率: {} Hz":
        "Sample rate: {} Hz",
    "附件日志条数: {}":
        "Attached log entries: {}",
    "，传输后校验：开":
        ", verify after transfer: on",
    "，最后一次报错: {}":
        ", last error: {}",
    "📄 加载日志: {}":
        "📄 Load log: {}",
    "📋 命令已复制到剪贴板":
        "📋 Command copied to the clipboard",
    "📦 重新安装":
        "📦 Reinstall",
    "📭 暂无执行历史":
        "📭 No execution history yet",
    "🔄 标定执行中...":
        "🔄 Calibration running...",
}
EN_LOG_TPL.update(_PART3)

# ---------------------------------------------------------------------------
# PART 4 · 脚本页：唯一一段「散文夹命令」的长描述
#
# 这段文字里嵌了 3 条命令与若干『1. 上电命令』『11. SDK手动运行』的按钮名（那些按钮名
# 本身是 _EN 里的词条）。靠片段替换只会得到
# `【前置条件】1) First run "1. Power-on command" …` 这种半中半英的怪句，
# 所以整条翻译。scripts.json 的其余 17 条描述要么是纯命令块（原样显示，不翻），
# 要么是「中文标签: 命令」的短句（片段替换已能整句覆盖）。
# ---------------------------------------------------------------------------
_PART4 = {
    "【前置条件】1) 先执行「1. 上电命令」完成上电；2) 再执行「11. SDK手动运行」"
    "（cd CodeFiles/sdk/zjhrobotsdkreleaseproject/ && sudo ./run.sh）并确认 SDK 已运行。\n"
    "【本脚本】依次测试左、右均舵夹爪，两者独立执行、互不阻断，各自回显退出码，"
    "只有左右都成功才算通过。\n"
    "【失败特征】出现 RAGRead rx too short, len=0 / RAGGetPosition failed: handid=1 "
    "且退出码 255，表示夹爪对指令无应答：多为 SDK 未运行、夹爪未上电或接线松动。\n"
    "【适用机型】WA1（其余机型无此均舵夹爪，脚本卡片会置灰不可执行；"
    "如需在其它机型上使用，请先在界面顶部把型号切到 WA1）。\n"
    "【原厂步骤】cd CodeFiles/sdk/zjhrobotsdkreleaseproject/ && sudo ./run.sh，"
    "然后 cd Config/ShellScript/test_rag && sudo ./left && sudo ./right":
        "[Prerequisites] 1) Run \"1. Power-on command\" to power up first; 2) then run "
        "\"11. Run SDK manually\" (cd CodeFiles/sdk/zjhrobotsdkreleaseproject/ && sudo ./run.sh) "
        "and make sure the SDK is running.\n"
        "[This script] Tests the left and right steering grippers in turn. They run "
        "independently and do not block each other, each echoing its own exit code; only when "
        "both succeed does the test pass.\n"
        "[Failure signature] RAGRead rx too short, len=0 / RAGGetPosition failed: handid=1 with "
        "exit code 255 means the gripper does not answer the command: usually the SDK is not "
        "running, the gripper is not powered, or a cable is loose.\n"
        "[Applies to models] WA1 (other models have no such steering grippers and the script "
        "card is greyed out; to use it on another model, switch the model selector at the top "
        "to WA1 first).\n"
        "[Vendor steps] cd CodeFiles/sdk/zjhrobotsdkreleaseproject/ && sudo ./run.sh, then "
        "cd Config/ShellScript/test_rag && sudo ./left && sudo ./right",
}
EN_LOG_TPL.update(_PART4)
