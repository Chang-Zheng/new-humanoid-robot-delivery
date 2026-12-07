"""界面语言（中文 / English）—— 以「中文原文」为 key 的轻量翻译表。

**为什么用中文原文当 key**

项目是十几万行的既有工程，界面文案直接写在构建代码里（`QLabel("连接")`）。
引入 `QTranslator` + `.ts/.qm` 需要先给每一处套 `self.tr()` 并生成资源，
改动面比收益大得多。这里反过来做：**代码里保留中文原文**，只在显示时查表，

    label.setText(tr("连接"))

好处有三条：

1. 漏翻译不会出错 —— `tr()` 查不到就原样返回中文，新加文案不会变成空串或 key；
2. 中文版零成本 —— `zh` 模式下 `tr()` 直接返回入参，行为与改造前逐字节一致；
3. 可以逐页推进 —— 今天翻译登录页与外壳，明天补一个页面，互不影响。

**带参数的文案**用 `{}` 占位，中文 key 与英文译文保持同名占位：

    tr("无法连接到 {host}:{port}").format(host=h, port=p)

**持久化**写在 `~/.humanoid-robot-delivery/ui_lang.txt`（与日志同目录族），
可用环境变量 `NAVIAI_UI_LANG=zh|en` 覆盖，便于测试与临时切换。
"""

import os
import weakref

try:
    from core.app_paths import user_state_dir
except Exception:  # 独立运行（如测试直接导入本文件）时的兜底
    def user_state_dir():
        return os.path.join(os.path.expanduser("~"), ".humanoid-robot-delivery")


LANG_ZH = "zh"
LANG_EN = "en"
DEFAULT_LANG = LANG_ZH

#: 语言代码 -> 该语言自己的名字（切换按钮上显示当前语言）
LANG_LABELS = {LANG_ZH: "中文", LANG_EN: "English"}

#: 语言文件名（放在用户状态目录下）
STATE_FILENAME = "ui_lang.txt"

#: 环境变量：优先级最高，便于自动化测试与临时切语言
ENV_OVERRIDE = "NAVIAI_UI_LANG"


# --------------------------------------------------------------------------
# 翻译表：中文原文 -> English
# 只放「真的会显示给用户」的文案；纯技术名词（Host/Port/User/ROSBridge）不列。
# --------------------------------------------------------------------------
_EN = {
    # --- 登录页：标题与说明 ---
    "NAVIAI 运维工具": "NAVIAI Ops Tool",
    # 2026-11-27：三路都可跳过，不连接也能进主界面
    "三路连接都可跳过：不连接也能进入主界面（相关功能不可用）":
        "All three links are optional — the main window opens without connecting "
        "(related features stay unavailable)",
    "进入主界面": "Enter main window",
    "未连接 · 可直接进入，连上后功能更完整":
        "Offline — you can enter anyway; more features once connected",
    "以下连接至少完成一项即可进入主界面":
        "Connect at least one link below to enter the main window",
    "ROSBridge": "ROSBridge",
    # 术语：英文里「大脑」= ORIN、「小脑」= PICO（机型名，不译成 Brain/Cerebellum）
    "SSH (小脑)": "SSH (PICO)",
    "SSH (大脑)": "SSH (ORIN)",
    "密码": "Password",
    "连接": "Connect",
    "连接中...": "Connecting...",
    "已连接": "Connected",
    "已连接({mode})": "Connected ({mode})",
    "未连接": "Offline",
    "直连": "Direct",
    "经大脑跳转": "Via ORIN jump",
    "连 接": "ENTER",
    "✅ 已建立连接，可进入主界面":
        "✅ Link established — you may now enter the main window",
    "❌ {msg}": "❌ {msg}",
    # --- 登录页：跳转选项 ---
    "经大脑跳转连接（小脑不可直连时勾选）":
        "Connect via ORIN (tick when PICO cannot be reached directly)",
    "勾选后链路为：本机 → 大脑 → 小脑，由大脑把连接转发到小脑的 22 端口，"
    "需先成功连接 SSH(大脑)。\n"
    "不勾选时：先尝试直连小脑，直连失败且大脑已连接则自动改用跳转。":
        "Ticked: local → ORIN → PICO; ORIN forwards the connection to port 22 on "
        "PICO, so SSH (ORIN) must be connected first.\n"
        "Unticked: try a direct connection first; if it fails and ORIN is "
        "connected, the jump is used automatically.",
    # --- 登录页：口令提示 ---
    "口令可为一个空格": "Password may be a single space",
    "SSH 与 sudo 用的口令。\n"
    "口令本身是空白字符（例如一个空格）时，请在框内输入后再点连接；\n"
    "输入框不会显示空格，但已生效。":
        "Used by SSH and sudo.\n"
        "If the password itself is whitespace (e.g. a single space), type it in "
        "before connecting.\n"
        "The field shows nothing for a space, but it does take effect.",
    # --- 登录页：连接失败 / 超时 ---
    "无法连接到 {host}:{port}": "Cannot reach {host}:{port}",
    "连接超时（{host}:{port}），请检查网络":
        "Connection timed out ({host}:{port}) — please check the network",
    "已勾选「经大脑跳转连接」，但大脑 SSH 尚未连接，请先连接 SSH(大脑)":
        "“Connect via ORIN” is ticked but SSH (ORIN) is not connected yet — "
        "connect SSH (ORIN) first",
    "{err}（若小脑本就无法直连，请先连接 SSH(大脑) 再回来连小脑，届时会自动经大脑跳转）":
        "{err} (if PICO cannot be reached directly, connect SSH (ORIN) first and "
        "retry — the jump is then used automatically)",
    "[WARN] 小脑直连失败，正在通过大脑跳转连接...":
        "[WARN] Direct connection to PICO failed, trying via ORIN jump...",
    # --- 语言按钮 ---
    "🌐 {lang}": "🌐 {lang}",
    "语言 / Language": "Language",
    "已切换为 {lang}：界面已就地刷新。未收录译文的条目仍显示中文。":
        "Switched to {lang}: the UI has been refreshed in place; "
        "texts without a translation still show Chinese.",
    "切换界面语言（中文 / English）。\n登录页与主界面各页面立即生效；"
    "未收录译文的条目保持中文，不会变成空白。":
        "Switch the UI language (中文 / English).\n"
        "Applies immediately on the login page and to every page of the main "
        "window; texts without a translation stay in Chinese instead of going blank.",
    # --- 侧边栏 ---
    "🤖 NAVIAI 运维工具": "🤖 NAVIAI Ops Tool",
    "基础": "BASIC",
    "控制": "CONTROL",
    "测试": "TEST",
    "功能": "FEATURES",
    "状态监控": "Status",
    "全量日志": "Full Log",
    "常用工具": "Tools",
    "常用脚本": "Scripts",
    "关节监控": "Joints",
    "关节控制": "Joint Control",
    "工厂测试": "Factory Test",
    "六维力标定": "Force Calibration",
    "回放工具": "Replay",
    "视觉监控": "Vision",
    "日志排查": "Log Audit",
    "命令": "Command",
    "PlotJuggler": "PlotJuggler",
    "数据可视化": "Data Viz",
    "硬件配置": "HW Config",
    # --- 顶栏 ---
    "SSH(小脑)": "SSH(PICO)",
    "SSH(大脑)": "SSH(ORIN)",
    "机型: {model}": "Model: {model}",
    "电池: {value}": "Battery: {value}",
    "⟳ 一键重连": "⟳ Reconnect All",
    "按 大脑 → 小脑 → ROSBridge 的顺序重新建立连接。\n"
    "仍在连接的目标会先做一次健康检查，在线则跳过；\n"
    "小脑直连失败且大脑已连上时，会自动改为经大脑跳转。":
        "Re-establish connections in the order ORIN → PICO → ROSBridge.\n"
        "Targets that are still connected get a health check first and are skipped "
        "when online;\n"
        "if PICO cannot be reached directly and ORIN is up, the ORIN jump is used "
        "automatically.",
    "断开连接": "Disconnect",
    "一键重连": "Reconnect All",
    # 顶栏状态胶囊：name + 状态词由 TopBar.set_link() 运行时拼装，两者都要能翻
    "SSH 小脑": "SSH (PICO)",
    "SSH 大脑": "SSH (ORIN)",
    "机型": "Model",
    "电池": "Battery",
    "忙（通道拥塞）": "Busy (channel congestion)",
    "无响应": "No response",
    "已断开": "Disconnected",
    "NAVIAI 运维控制台": "NAVIAI Ops Console",
    "开": "On",
    "关": "Off",
    "自动滚动 开": "Auto scroll On",
    "自动滚动 关": "Auto scroll Off",
    "断开 ROSBridge / SSH(小脑) / SSH(大脑) 三条链路，并返回登录页重新连接。\n"
    "与「一键重连」的区别：重连是就地重建、界面不动；\n"
    "断开是主动下线，会先停掉探活定时器，避免拆链路时弹出「连接断开」提示。":
        "Close the ROSBridge / SSH (PICO) / SSH (ORIN) links and return to the "
        "login page.\n"
        "Unlike “Reconnect All”, which rebuilds in place without touching the UI,\n"
        "this is a deliberate sign-off: the health-check timer is stopped first so "
        "that no “connection lost” dialog pops up while tearing down.",
}


# --------------------------------------------------------------------------
# 主界面各页面内文案（第 82 章）：按页面分组，后续按页增补不影响其它页。
# 查表走 `_lookup_loose` 的空白归一化，所以源码里多一个缩进空格也能命中。
# ⚠️ 组合框（QComboBox）的条目**不翻**：业务代码拿 currentText() 当数据用
#    （机型、部位、话题名），一翻就查不到表。
# --------------------------------------------------------------------------
_EN_MAIN = {
    # --- 状态监控 ---
    "📊 状态监控": "📊 Status Monitor",
    "版本信息": "Version Info",
    "设备状态": "Device Status",
    "🔍 外设检测结果": "🔍 Peripheral Check",
    "常用工具": "Common Tools",
    "文件传输": "File Transfer",
    "传输目标": "Transfer Target",
    "ⓘ 未连接": "ⓘ Not connected",
    "待命": "Standby",
    "服务操作": "Service Operations",
    "ⓘ 目标固定为小脑": "ⓘ Target fixed to PICO",
    "中间件升级": "Middleware Upgrade",
    "升级包": "Package",
    "部署目标": "Deploy Target",
    "远程文件编辑": "Remote File Editor",
    "远程目录": "Remote Dir",
    "文件": "File",
    "查找": "Find",
    "未打开": "Not open",
    "过滤": "Filter",
    "常用脚本": "Common Scripts",
    # --- 关节监控 ---
    "关节监控": "Joint Monitor",
    "型号:": "Model:",
    "录制:": "Recording:",
    "未录制": "Not recording",
    "关节监听:": "Joint listener:",
    "未启动": "Stopped",
    "最后更新:": "Last update:",
    "robot状态:": "Robot state:",
    "关节位置 (/zj_humanoid/upperlimb/joint_states)":
        "Joint positions (/zj_humanoid/upperlimb/joint_states)",
    "末端速度 (/zj_humanoid/upperlimb/tcp_speed)":
        "TCP speed (/zj_humanoid/upperlimb/tcp_speed)",
    "左臂末端位置 (/zj_humanoid/upperlimb/tcp_pose/left_arm)":
        "Left arm TCP pose (/zj_humanoid/upperlimb/tcp_pose/left_arm)",
    "右臂末端位置 (/zj_humanoid/upperlimb/tcp_pose/right_arm)":
        "Right arm TCP pose (/zj_humanoid/upperlimb/tcp_pose/right_arm)",
    # --- 关节控制 ---
    "🎮 关节控制": "🎮 Joint Control",
    "示教模式控制": "Teach-mode Control",
    "通道:": "Channel:",
    "部位:": "Part:",
    "安全保护: -": "Protection: -",
    "MoveJ控制": "MoveJ Control",
    "MoveJ部位:": "MoveJ Part:",
    "目标数组 []（仅支持此输入方式）": "Target array [] (only this input form)",
    "手指控制": "Hand Control",
    "手:": "Hand:",
    "预设:": "Preset:",
    "序列:": "Sequence:",
    "循环次数:": "Loops:",
    "当前序列型号: -": "Sequence model: -",
    "暂无动作序列，请点击\"编辑动作序列\"开始添加":
        "No action sequence yet — click \"Edit sequence\" to add one",
    # --- 工厂测试 ---
    "🏭 工厂测试": "🏭 Factory Test",
    "流程状态": "Flow Status",
    "机器人SN": "Robot SN",
    "步骤选择": "Step",
    "操作系统": "OS",
    "Linux 内核": "Linux kernel",
    "中间件版本": "Middleware version",
    "基础镜像版本": "Base image version",
    "软件集版本": "Bundle version",
    "通过 SSH(大脑) 固定探测 BrainSense 的 launch.sh 并走本机 X11 回显；"
    "中间件控制则在 ~/navi_project 下优先尝试 docker-compose，再回退 docker compose。":
        "Probe the BrainSense launch.sh over SSH (ORIN) and render it locally via "
        "X11; for middleware control, try docker-compose under ~/navi_project "
        "first, then fall back to docker compose.",
    "机型: --": "Model: --",
    "脚本: --": "Script: --",
    "执行位置: 小脑本机直跑": "Run on: cerebellum onboard",
    "当前: 第 0/15 遍": "Current: round 0/15",
    "⚠️ 如果镜像构建失败，请手动运行以下命令后再重试：\n"
    "cd /home/naviai/Humanode_Naviai-main/docker/ && "
    "DOCKER_BUILDKIT=0 DOCKER_CONFIG=/tmp/naviai-docker-cfg bash build.sh R4":
        "⚠️ If the image build fails, run the command below manually and retry:\n"
        "cd /home/naviai/Humanode_Naviai-main/docker/ && "
        "DOCKER_BUILDKIT=0 DOCKER_CONFIG=/tmp/naviai-docker-cfg bash build.sh R4",
    "手指": "Finger",
    "左手最大值": "Left Hand Max",
    "右手最大值": "Right Hand Max",
    "项目": "Item",
    "左手Force XYZ": "Left Hand Force XYZ",
    "右手Force XYZ": "Right Hand Force XYZ",
    "7) 语音播报检测（ROSBridge服务调用）：播放固定音频，并可调音量、选扬声器设备":
        "7) Voice announce check (ROSBridge service call): play the fixed audio, adjust volume and pick a speaker",
    "音量": "Volume",
    "8) 相机图像检测（ROSBridge订阅）：根据机型自动适配相机列表":
        "8) Camera image check (ROSBridge subscribe): camera list adapts to the model",
    "8) 添加画面": "8) Add View",
    "新增一个自定义画面：可手选任意图像话题，最多 5 个":
        "Add a custom view: pick any image topic manually, up to 5",
    "自定义画面 1": "Custom view 1",
    "自定义画面 2": "Custom view 2",
    "自定义画面 3": "Custom view 3",
    "自定义画面 4": "Custom view 4",
    "自定义画面 5": "Custom view 5",
    "移除": "Remove",
    "移除该自定义画面（订阅中会同时退订这一路）":
        "Remove this custom view (also unsubscribes it if running)",
    "点击可编辑画面名称（留空则用默认名「自定义画面 N」）":
        "Click to rename this view (leave blank to use the default name \"Custom view N\")",
    "选择或输入图像话题": "Pick or type an image topic",
    "可从下拉选择机器人上实际存在的话题，也可直接手动输入话题名":
        "Pick a topic that exists on the robot, or type the topic name",
    "等待画面": "Waiting for frames",
    "8) 相机图像检测（ROSBridge订阅）：I系列 需四个相机":
        "8) Camera image check (ROSBridge subscribe): I-series needs four cameras",
    "8) 相机图像检测（ROSBridge订阅）：WA1 需头部+胸部两个相机":
        "8) Camera image check (ROSBridge subscribe): WA1 needs head + chest cameras",
    "8) 相机图像检测（ROSBridge订阅）：WA2 需头部相机":
        "8) Camera image check (ROSBridge subscribe): WA2 needs the head camera",
    "8) 相机图像检测（ROSBridge订阅）：机型未识别，默认头部+胸部两个相机":
        "8) Camera image check (ROSBridge subscribe): model not recognized, defaulting to head + chest cameras",
    # --- 步骤8「完成本项」结果反馈（第 111 章）---
    "8) 相机图像检测：未完成，请查看下方输出中的未完成原因":
        "8) Camera image check: incomplete — see the reason in the output below",
    "8) 相机图像检测：已完成，各必检相机画面已确认收到":
        "8) Camera image check: complete — all required camera frames confirmed",
    # --- 步骤8 相机话题自由选择（第 100 章）---
    "话题筛选": "Topic filter",
    "刷新话题": "Refresh topics",
    "输入关键字过滤话题，多词用空格（需全部命中）":
        "Filter topics by keyword; separate words with spaces (all must match)",
    "勾选后列出机器人上全部话题，用于确认某路相机的真实名字":
        "List all robot topics to check the exact name of a camera topic",
    "重新拉取机器人上当前存在的 ROS 话题，刷新下方各相机的候选列表":
        "Re-fetch the ROS topics currently published by the robot and refresh each camera's list",
    "可从下拉选择机器人上实际存在的话题，也可直接手动输入话题名":
        "Pick an existing robot topic from the list, or type any topic name directly",
    "状态": "Status",
    "状态: 就绪": "Status: Ready",
    "底盘移动速度 (m/s):": "Base speed (m/s):",
    "转向速度 (rad/s):": "Turn speed (rad/s):",
    # --- 六维力标定 ---
    "⚖️ 六维力标定": "⚖️ 6-Axis Force Calibration",
    # --- 回放工具 ---
    "🔄 回放工具": "🔄 Replay",
    "机型:": "Model:",
    "<b>采样控制</b>": "<b>Sampling Control</b>",
    "未采样": "No samples",
    "采样间隔:": "Sample interval:",
    "已记录帧数:": "Frames recorded:",
    "时长:": "Duration:",
    "MoveJ速度v:": "MoveJ speed v:",
    "回放时间缩放:": "Replay time scale:",
    "模式:": "Mode:",
    "导出频率Hz:": "Export rate Hz:",
    "状态:": "State:",
    "原始帧数:": "Raw frames:",
    # --- 视觉监控 ---
    "👁️ 视觉监控": "👁️ Vision Monitor",
    "图像话题": "Image topic",
    "模式": "Mode",
    "搜索": "Search",
    "图像 0 路 / 全部 0 个话题": "0 image streams / 0 topics in total",
    "等待检测": "Waiting for detection",
    # --- 日志排查 ---
    "📋 日志排查": "📋 Log Audit",
    "排查模式": "Audit mode",
    "开始时间": "Start time",
    "结束时间": "End time",
    "参考时间": "Reference time",
    "窗口分钟": "Window (min)",
    "预览行数": "Preview lines",
    "中间件journalctl": "Middleware journalctl",
    "📁 本地历史日志": "📁 Local Log History",
    # --- 测试 Demo ---
    "🧪 测试Demo": "🧪 Test Demo",
    "远端目录": "Remote dir",
    "本地目录": "Local dir",
    "utils 测试用例（按型号）": "utils test cases (by model)",
    "测试 Demo 输出": "Test Demo output",
    "未找到 utils 测试用例，请先连接 SSH(大脑) 并确认远端 ~/test-tools/Humanode/utils 下有脚本。":
        "No utils test cases found — connect SSH (ORIN) and make sure scripts exist "
        "under ~/test-tools/Humanode/utils.",
    # --- 命令 ---
    "💻 命令": "💻 Command",
    "操作日志": "Operation log",
    # --- 硬件配置 ---
    "硬件配置模块不可用：core/hw_config_manager.py 未能导入。":
        "HW config module unavailable: core/hw_config_manager.py could not be imported.",
    "硬件配置": "HW Config",
    "产线硬件信息采集 · 生成 robot_config.toml":
        "Line hardware info collection · generates robot_config.toml",
    "1. 基础信息配置": "1. Basic Info",
    "2. 传感器与外设": "2. Sensors & Peripherals",
    "📄 配置预览": "📄 Config Preview",
    "⚡ 操作": "⚡ Actions",
    "目标机": "Target machine",
    "远端路径": "Remote path",
    "写入前会二次确认。落盘顺序：写临时文件 → 校验大小 → 备份 .bak → 原子改名，\n":
        "A confirmation is requested before writing. Order: write temp file → "
        "verify size → back up .bak → atomic rename,\n",
    "步骤 1 / 3": "Step 1 / 3",
    "当前目录": "Current dir",
    "未检测到覆盖项": "No overwrite detected",
    "部位": "Part",
    "时长(s)": "Duration (s)",
    # --- 关节限位测量与零位标定 ---
    "🔧 关节限位测量与零位标定": "🔧 Joint Limit Measurement & Zero Calibration",
    "● SSH 大脑": "● SSH ORIN",
    "● SSH 小脑": "● SSH PICO",
    "当前: Step 1/6": "Current: Step 1/6",
    "执行状态": "Execution status",
    "● SDK状态: 未检测": "● SDK: not checked",
    "● 碰撞状态: 未检测": "● Collision: not checked",
    "YAML参数": "YAML params",
    "终端": "Terminal",
    "<b>📦 软件安装与更新</b>": "<b>📦 Software Install & Update</b>",
    "SDK 自带的 sdktools 可能不是最新版本，需替换为最新版。将 sdktools tar 包拷贝到 "
    "SDK 目录下，解压、替换文件、赋予执行权限。":
        "The sdktools shipped with the SDK may be out of date. Copy the sdktools tar "
        "into the SDK directory, then extract, replace the files and make them "
        "executable.",
    "安装目标目录:": "Install target dir:",
    "选择 sdktools tar 包:": "Select sdktools tar:",
    "<b>📋 作业前检查清单</b>": "<b>📋 Pre-work Checklist</b>",
    "请在开始测量前逐项确认以下条件：": "Confirm each item below before measuring:",
    "自动识别机型:": "Auto-detect model:",
    "<b>📐 关节限位测量</b>": "<b>📐 Joint Limit Measurement</b>",
    "自动运行关节到极限位置，测量并保存 zeroToMaxOffset / zeroToMinOffset":
        "Drive each joint to its limit, then measure and save "
        "zeroToMaxOffset / zeroToMinOffset",
    "当前机型:": "Current model:",
    "选择要测量的关节:": "Joints to measure:",
    "<b>💾 保存与验证</b>": "<b>💾 Save & Verify</b>",
    "保存测量参数并验证数据准确性": "Save the measured params and verify accuracy",
    "⚠️ 数据验证标准:": "⚠️ Validation criteria:",
    "<b>🎯 关节零位标定</b>": "<b>🎯 Joint Zero Calibration</b>",
    "基于已测量的限位数据，计算并保存 zeroOffset 零位偏移量":
        "Compute and save the zeroOffset from the measured limit data",
    "⚠️ 标零前置条件:": "⚠️ Preconditions:",
    "标零模式:": "Zeroing mode:",
    "选择要标定的关节:": "Joints to calibrate:",
    "<b>✅ 标零结果验证</b>": "<b>✅ Zeroing Result Check</b>",
    "验证标零结果并重启SDK": "Verify the zeroing result and restart the SDK",
    "验证标准:": "Criteria:",
    # --- 页面 / 标签页名 ---
    "全量日志": "Full Log",
    "关节角度": "Joint Angles",
    "TCP速度": "TCP Speed",
    "TCP位置": "TCP Pose",
    "示教控制": "Teach",
    "序列动作": "Sequences",
    "全身示教": "Whole-body Teach",
    "MoveJ_By_Path回放": "MoveJ_By_Path Replay",
    "ServoJ工具": "ServoJ Tool",
    # --- 通用按钮 ---
    "进入全身示教": "Enter Teach",
    "退出示教": "Exit Teach",
    "开始采样": "Start Sampling",
    "退出采样": "Stop Sampling",
    "清除数据": "Clear Data",
    "回放": "Replay",
    "导出NPZ": "Export NPZ",
    "暂停": "Pause",
    "结束": "Stop",
    "导出固定频率NPZ": "Export fixed-rate NPZ",
    "回放当前录制": "Replay Recording",
    "检测当前帧": "Check Frame",
    "结束采样": "End Sampling",
    "刷新相机话题": "Refresh Topics",
    "刷新六路话题频率": "Refresh Topic Rates",
    "🔄 刷新列表": "🔄 Refresh List",
    "📖 加载选中日志": "📖 Load Selected",
    "执行日志排查": "Run Audit",
    "查看中间件最新日志": "Middleware Log",
    "查看嵌入式最新日志": "Embedded Log",
    "查看Ubuntu系统最新日志": "Ubuntu System Log",
    "清空输出": "Clear Output",
    "跳转": "Go",
    "上一级": "Up",
    "刷新": "Refresh",
    "选择": "Select",
    "取消": "Cancel",
    "开始传输": "Start Transfer",
    "记录姿态": "Record Pose",
    "单步调试": "Step",
    "插入": "Insert",
    "删除": "Delete",
    "记录手指姿态": "Record Finger Pose",
    "🗑️ 清空日志": "🗑️ Clear Log",
    "传输后校验": "Verify after transfer",
    "大脑": "ORIN",
    "小脑": "PICO",
    "强制": "Force",
    "显示隐藏": "Show/Hide",
    "7) 播放语音": "7) Play audio",
    "播报内容": "Announcement",
    "播报内容由音频文件决定，此栏仅作说明": "Content is decided by the audio file; read-only",
    "音频文件": "Audio File",
    "机器人侧的音频文件绝对路径": "Absolute path of the audio file on the robot",
    "调用 /zj_humanoid/audio/media_play 播放机器人上的这个音频文件；文件不存在会返回失败":
        "Calls /zj_humanoid/audio/media_play to play this file on the robot; fails if the file is missing",
    "调用 media_play 播放「上肢启动成功」音频（与中间件版本无关）":
        "Calls media_play to play the 'upper limb ready' audio (independent of middleware version)",
    "显示全部话题（含非图像）": "Show all topics (incl. non-image)",
    "同名覆盖不再逐个确认": "Skip confirm on same-name overwrite",
    "回放中": "Replaying",
    "继续": "Resume",
    "运行中": "Running",
    "状态: 急停触发!": "State: E-STOP triggered!",
    "未选择容器": "No container selected",
    "退出编辑": "Exit Edit",
    "打断中…": "Interrupting…",
    "填写升降": "Enter lift value",
    "未记录": "Not recorded",
    "备注": "Note",
    "正常": "OK",
    "超限": "Over limit",
    "✓ 已完成": "✓ Done",
    "下一步 →": "Next →",
    "▶ 开始关节监控": "▶ Start Joint Monitor",
    "录制中": "Recording",
    "已停止": "Stopped",
    "采样中...": "Sampling...",
    "等待测量...": "Measuring...",
    "等待检查...": "Waiting...",
    "断开中...": "Disconnecting...",
    "重连中...": "Reconnecting...",
    "状态: 减速停止中...": "State: decelerating to stop...",
    "状态: 已停止": "State: stopped",
    "状态: 就绪 ": "Status: Ready",
    "[手指] ": "[Finger] ",
    # --- 提示 / 确认 ---
    "远程编辑器还有未保存的修改，确定要退出吗？":
        "The remote editor has unsaved changes. Exit anyway?",
    "远程编辑器还有未保存的修改，断开连接会丢失，确定继续吗？":
        "The remote editor has unsaved changes that will be lost on disconnect. "
        "Continue?",
    "当前远程文件有未保存的修改，是否保存？":
        "The current remote file has unsaved changes. Save them?",
    "以下连接已断开:\n": "The following links are down:\n",
    "[ERR] 请先连接 SSH(小脑) 以获取状态。":
        "[ERR] Connect SSH (PICO) first to read the status.",
    "确定要重启嵌入式服务吗？\n目标：小脑（sdk_autostart.service）\n"
    "这可能会导致机器人短暂失控。":
        "Restart the embedded service?\nTarget: PICO (sdk_autostart.service)\n"
        "The robot may briefly go out of control.",
    "确定要重启中间件服务吗？\n目标：小脑（zj_humanoid.service）\n"
    "这可能会导致机器人运动中断。":
        "Restart the middleware service?\nTarget: PICO (zj_humanoid.service)\n"
        "Robot motion may be interrupted.",
    # --- 输入提示 / 占位 ---
    "// 打开远程文件后可直接编辑...": "// Open a remote file to edit it...",
    "等待双臂 TCP 速度数据...": "Waiting for both-arm TCP speed...",
    "等待左臂末端位姿数据...": "Waiting for left-arm TCP pose...",
    "等待右臂末端位姿数据...": "Waiting for right-arm TCP pose...",
    "直接输入数组，例如: [0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0]":
        "Enter the array directly, e.g. [0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0]",
    "直接输入数组，例如: [0, 0.2, 1, 0.75, 1, 0]":
        "Enter the array directly, e.g. [0, 0.2, 1, 0.75, 1, 0]",
    "Brainsense与中间件控制输出...": "Brainsense & middleware output...",
    "上肢MoveJ测试输出...": "Upper-limb MoveJ test output...",
    "灵巧手测试输出...": "Dexterous hand test output...",
    "手指压力检测输出...": "Finger pressure test output...",
    "六维力检测输出...": "6-axis force test output...",
    "输入文本后调用 /zj_humanoid/audio/tts_service":
        "Text is sent to /zj_humanoid/audio/tts_service",
    "音量，例如 50": "Volume, e.g. 50",
    "语音播报检测输出...": "Voice announce test output...",
    "相机图像检测输出...": "Camera image test output...",
    "底盘移动测试输出...": "Base movement test output...",
    "[INFO] 等待操作...": "[INFO] Waiting for input...",
    "ServoJ工具日志...": "ServoJ log...",
    "输入关键字过滤话题，如 CAM_A / wrist / realsense / compressed（多词用空格，需全部命中）":
        "Filter topics by keyword, e.g. CAM_A / wrist / realsense / compressed "
        "(space-separated, all must match)",
    "点右侧箭头选择相机话题，或手动输入":
        "Pick a camera topic from the arrow on the right, or type it in",
    "这里显示应用层jsonl事件、中间件日志、Ubuntu系统日志和嵌入式日志的排查结果。\n":
        "Audit results for app-layer jsonl events, middleware, Ubuntu system and "
        "embedded logs appear here.\n",
    "远端目录（支持绝对路径，或相对 /home/<user>/）":
        "Remote dir (absolute, or relative to /home/<user>/)",
    "选择本地 Humanode_Naviai-main 目录":
        "Select the local Humanode_Naviai-main folder",
    "这里显示测试Demo的执行输出...": "Test Demo output appears here...",
    "按名称过滤（客户端过滤，不重新请求）":
        "Filter by name (client-side, no refetch)",
    "选择 sdktools_x.x.x.tar.gz 文件": "Select sdktools_x.x.x.tar.gz",
    "传输完成后比对远端与本地文件大小，不一致则标记失败":
        "Compare remote and local file sizes after transfer; a mismatch is a failure",
    "sdk_autostart / zj_humanoid 服务及运控、嵌入式日志目录均只部署在小脑，":
        "The sdk_autostart / zj_humanoid services and the motion-control and "
        "embedded log dirs live on PICO only;",
    # --- 长 tooltip ---
    "仅作用于「执行MoveJ」与「读取当前姿态」，与上方示教「部位」互不影响":
        "Only applies to “Execute MoveJ” and “Read current pose”; independent of "
        "the teach “Part” above",
    "独立开始录制 joint_states（不依赖示教模式；建议先点「进入全身示教」再采样）":
        "Start recording joint_states independently (no teach mode needed; entering "
        "whole-body teach first is recommended)",
    "停止采样，已录制的轨迹数据保留，可直接回放/导出":
        "Stop sampling; recorded trajectory data is kept and can be replayed/exported",
    "暂停：立即停在当前位置并保持（会短暂调用一次「停止上肢」），\n"
    "结束：终止本次回放，剩余轨迹不再执行（正在运动时会立刻停止上肢）":
        "Pause: hold the current position immediately (calls “stop upper limb” once)\n"
        "Stop: end this replay, the remaining trajectory is not executed (stops the "
        "upper limb at once if moving)",
    "进入全身示教模式（只切示教模式，采样需另点「开始采样」）":
        "Enter whole-body teach mode (mode only; sampling needs “Start Sampling”)",
    "独立开始 ServoJ 采样（不依赖示教模式；建议先点「全身示教」再采样）":
        "Start ServoJ sampling independently (no teach mode needed; whole-body "
        "teach first is recommended)",
    "停止 ServoJ 采样，已录制的样本保留，可导出/回放":
        "Stop ServoJ sampling; recorded samples are kept for export/replay",
    "暂停：停止发送后续帧并保持当前位置，点「继续」从下一帧接着发":
        "Pause: stop sending further frames and hold position; “Resume” continues "
        "from the next frame",
    "结束：结束本次 ServoJ 回放并退出伺服模式（clear_params）":
        "Stop: end this ServoJ replay and leave servo mode (clear_params)",
    "展开可选图像话题列表（也可直接在左侧输入话题名）":
        "Expand the selectable image topic list (you may also type the topic name)",
    "重新拉取机器人上当前存在的图像话题，刷新左侧下拉框，用于自由切换要监控的相机":
        "Re-fetch the image topics currently on the robot and refresh the dropdown "
        "so you can switch the monitored camera freely",
    "勾选后下拉框列出机器人上全部话题，用于确认某路相机到底叫什么名字":
        "When ticked the dropdown lists every topic on the robot, so you can find "
        "a camera's real name",
    "通过 SSH 读取真机信息并**只填入空字段**：\n":
        "Read machine info over SSH and fill empty fields only:\n",
    "通过 SSH 真机枚举 RealSense：优先 rs-enumerate-devices，\n":
        "Enumerate RealSense devices over SSH, preferring rs-enumerate-devices,\n",
    "真机枚举后，把「尚未被其它位置占用」的相机填入本位置；检测不到会如实提示":
        "After enumeration, cameras not already used by another slot are filled in "
        "here; if nothing is detected you get an honest notice",
    "保存到 ~/.naviai/robot_config.toml（本机），不影响机器人":
        "Save to ~/.naviai/robot_config.toml (local only; the robot is untouched)",
    "读取远端已有的 robot_config.toml 并回填表单（会覆盖当前表单内容）":
        "Read the remote robot_config.toml and fill the form (overwrites the form)",
    "先写临时文件并校验大小 → 备份原文件为 .bak.<时间戳> → 原子改名替换":
        "Write a temp file and verify its size → back up the original as "
        ".bak.<timestamp> → atomic rename",
    "点击切换是否执行此动作": "Click to toggle whether this action runs",
    "指定时段": "Time range",
    "就近时间": "Nearest time",
    "左臂": "Left Arm",
    "右臂": "Right Arm",
    "双臂": "Both Arms",
    "脖子": "Neck",
    "腰部": "Waist",
    "升降": "Lift",
    "全身": "Whole Body",
    # --- 状态监控 / 常用工具补漏 ---
    "上次执行: 未执行": "Last run: not run",
    "适用: WA1, WA2, I2, I3 | 目标: 小脑": "Applies to: WA1, WA2, I2, I3 | Target: PICO",
    "适用: WA1 | 目标: 小脑": "Applies to: WA1 | Target: PICO",
    "🔍 自动检测": "🔍 Auto-detect",
    "型号": "Model",
    "序列号": "Serial No.",
    "USB端口": "USB port",
    "清空": "Clear",
    "清空记录": "Clear History",
    "全选": "Select All",
    "取消全选": "Deselect All",
    "浏览...": "Browse...",
    "浏览…": "Browse…",
    "浏览": "Browse",
    "停止": "Stop",
    "保存": "Save",
    "⏹ 停止": "⏹ Stop",
    "← 上一步": "← Back",
    "<b>日志</b>": "<b>Log</b>",
    "自动滚动": "Auto scroll",
    "操作": "Action",
    "读取当前姿态": "Read Pose",
    "清空目标": "Clear Target",
    "ⓘ 小脑 未连接": "ⓘ PICO not connected",
    "ⓘ 小脑 未连接（固定：嵌入式/中间件服务仅部署在小脑）":
        "ⓘ PICO not connected (embedded/middleware services live on PICO only)",
    "打开": "Open",
    "重新加载": "Reload",
    "上一个": "Previous",
    "下一个": "Next",
    "刷新列表": "Refresh List",
    "部署": "Deploy",
    "机器人型号": "Robot model",
    "嵌入式版本": "Embedded version",
    "上肢版本": "Upper-limb version",
    "机器人状态": "Robot state",
    "Orin母盘版本": "ORIN image version",
    "Pico母盘版本": "PICO image version",
    "Orin 监控": "ORIN Monitor",
    "Orin 网络延迟": "ORIN Latency",
    "Pico 监控": "PICO Monitor",
    "Pico 网络延迟": "PICO Latency",
    "🔌 检查外设": "🔌 Check Peripherals",
    "🔄 刷新状态": "🔄 Refresh Status",
    " 上传文件": " Upload File",
    " 下载文件": " Download File",
    " 上传文件夹": " Upload Folder",
    " 下载文件夹": " Download Folder",
    "重启嵌入式": "Restart Embedded",
    "重启中间件": "Restart Middleware",
    "拉取运控日志": "Fetch Motion Log",
    "拉取嵌入式日志": "Fetch Embedded Log",
    # --- 常用脚本页 ---
    "<b>选择一个脚本查看详情</b>": "<b>Select a script to see details</b>",
    "命令:": "Command:",
    "▶ 执行": "▶ Run",
    "📋 复制命令": "📋 Copy Command",
    "执行命令": "Run Command",
    "停止输出": "Stop Output",
    "刷新话题/服务列表": "Refresh topic/service list",
    "执行流程：按\"远端目录\"定位到目标工程并运行 docker/run1.sh。远端目录支持手动填写，默认 test-tools/Humanode。":
        "Flow: locate the target project by \"Remote dir\" and run docker/run1.sh. "
        "The remote dir is editable; defaults to test-tools/Humanode.",
    "运行 Humanode Demo": "Run Humanode Demo",
    "刷新测试用例": "Refresh Test Cases",
    "按时间段提取系统日志": "Extract system log for a time range",
    "🔧 1. 上电命令": "🔧 1. Power-on Commands",
    "🔧 2. 扫描从站": "🔧 2. Scan Slaves",
    "🔧 3. 扫描从站_V3.4.0": "🔧 3. Scan Slaves_V3.4.0",
    "🔧 4. 关闭中间件自启": "🔧 4. Disable Middleware Autostart",
    "🔧 5. 开启中间件自启": "🔧 5. Enable Middleware Autostart",
    "🔧 6. 重启中间件自启": "🔧 6. Restart Middleware Autostart",
    "🔧 7. 关闭SDK自启": "🔧 7. Disable SDK Autostart",
    "🔧 8. 开启SDK自启": "🔧 8. Enable SDK Autostart",
    "🔧 9. 重启SDK自启": "🔧 9. Restart SDK Autostart",
    "🔧 10. 启用SDK自启": "🔧 10. Enable SDK Autostart",
    "🔧 11. SDK手动运行": "🔧 11. Run SDK Manually",
    "🔧 12. SDK版本查询": "🔧 12. SDK Version",
    "🔧 13. 系统日志提取": "🔧 13. Extract System Log",
    "🧪 14. 测试模式": "🧪 14. Test Mode",
    "💻 15. CPU频率检测": "💻 15. CPU Frequency Check",
    "💻 16. PICO版本查询": "💻 16. PICO Version",
    "⚙️ 17. 六维力开启方法": "⚙️ 17. Enable 6-axis Force",
    "🧪 18. 均舵夹爪测试": "🧪 18. Servo Gripper Test",
    "⚙️ 19. 回零模式-设为正常运行(0)": "⚙️ 19. Zeroing Mode → Normal (0)",
    "⚙️ 20. 回零模式-设为测试模式(1)": "⚙️ 20. Zeroing Mode → Test (1)",
    "⚙️ 21. 回零模式-设为不回零(2)": "⚙️ 21. Zeroing Mode → No Zeroing (2)",
    "💻 22. IP查询": "💻 22. IP Address",
    "💻 23. 母盘版本查询": "💻 23. Master Image Version",
    "💻 24. 硬盘温度查询": "💻 24. Disk Temperature",
    # --- 数据可视化页 ---
    "📊 数据可视化": "📊 Data Viz",
    "CSV 离线看图 · 勾选通道立即出图": "Offline CSV viewer · tick channels to plot",
    "清除": "Clear",
    "自动缩放": "Auto zoom",
    "图例": "Legend",
    "通道: 0": "Channels: 0",
    "加载文件": "Load File",
    "▶ 播放": "▶ Play",
    "⏸ 暂停": "⏸ Pause",
    "循环": "Loop",
    "速度:": "Speed:",
    "时长: --": "Duration: --",
    "进度:": "Progress:",
    "未加载文件": "No file loaded",
    "样本数: 0": "Samples: 0",
    "采样率: -- Hz": "Rate: -- Hz",
    "文件: --": "File: --",
    "通道选择（勾选后立即绘图）": "Channels (tick to plot)",
    "已选 0 / 0": "Selected 0 / 0",
    "未加载文件：点「加载 CSV」选择数据文件":
        "No file loaded — click “Load CSV” to pick a data file",
    # --- 硬件配置页 ---
    "基础信息配置": "Basic Info",
    "传感器与外设": "Sensors & Peripherals",
    "审核与生成": "Review & Generate",
    "✅ 校验数据": "✅ Validate",
    "💾 保存草稿到本机": "💾 Save Draft Locally",
    "📥 导出 TOML 文件…": "📥 Export TOML…",
    "📤 从机器人读取": "📤 Read from Robot",
    "⚡ 写入机器人": "⚡ Write to Robot",
    "🔍 检测全部相机": "🔍 Detect All Cameras",
    "📄 查看检测结果": "📄 View Result",
    "📸 RealSense 相机组": "📸 RealSense Cameras",
    "上视相机 (UP)": "Up Camera (UP)",
    "头部相机 (HEAD)": "Head Camera (HEAD)",
    "下视相机 (DOWN)": "Down Camera (DOWN)",
    "左侧相机 (LEFT)": "Left Camera (LEFT)",
    "右侧相机 (RIGHT)": "Right Camera (RIGHT)",
    "🔌 其他外设": "🔌 Other Peripherals",
    "Mid360 雷达 IP": "Mid360 LiDAR IP",
    "麦克风/扬声器": "Mic / Speaker",
    "灵巧手型号": "Dexterous hand model",
    "🔎 采集本机信息": "🔎 Read Local Info",
    "🖥️ 整机信息": "🖥️ Machine Info",
    "整机序列号 (SN) *": "Machine serial (SN) *",
    "整机型号 (Model) *": "Machine model (Model) *",
    "📱 底盘配置": "📱 Base Config",
    "底盘型号": "Base model",
    "底盘固件版本": "Base firmware",
    "底盘 IP 地址": "Base IP",
    "💻 计算单元版本": "💻 Compute Unit Versions",
    "Orin 版本": "ORIN version",
    "Pico 版本": "PICO version",
    "🔧 硬件版本信息": "🔧 Hardware Versions",
    "整机版本号（硬件）": "Machine HW version",
    "整机 URDF 版本号": "Machine URDF version",
    "电气硬件版本号": "Electrical HW version",
    "嵌入式软件版本号": "Embedded SW version",
    "头部型号": "Head model",
    "头部版本号": "Head version",
    "左右臂型号": "Arm model",
    "左右臂版本号": "Arm version",
    "左右手型号": "Hand model",
    "左右手版本号": "Hand version",
    "身体型号": "Body model",
    "身体版本号": "Body version",
    "下肢或底盘型号": "Lower body / base model",
    "下肢或底盘版本号": "Lower body / base version",
    # --- PlotJuggler 页 ---
    "本机部署PlotJuggler": "Deploy PlotJuggler (local)",
    "Pico部署PlotJuggler": "Deploy PlotJuggler (PICO)",
    "本机启动PlotJuggler": "Start PlotJuggler (local)",
    "Pico启动PlotJuggler": "Start PlotJuggler (PICO)",
    "导出嵌入式.csv": "Export embedded .csv",
    # --- 视觉 / 回放 卡片标题 ---
    "<b>六路话题频率</b>": "<b>Six-topic Rates</b>",
    "<b>图像预览</b>": "<b>Image Preview</b>",
    "<b>输出信息</b>": "<b>Output</b>",
    "<b>控制栏</b>": "<b>Controls</b>",
    "<b>状态信息</b>": "<b>Status</b>",
    "<b>示教控制</b>": "<b>Teach Control</b>",
    "<b>数据信息</b>": "<b>Data</b>",
    "<b>回放设置</b>": "<b>Replay Settings</b>",
    "当前: Step 1/4": "Current: Step 1/4",
    "<b>执行状态</b>": "<b>Execution</b>",
    "<b>Step 4/4  结果保存</b>": "<b>Step 4/4  Save Result</b>",
    "标定结果: --": "Result: --",
    "\n远程结果文件:": "\nRemote result file:",
    "\n本地保存路径:": "\nLocal save path:",
    "📥 下载全部结果": "📥 Download All Results",
    "<b>Step 3/4  执行标定</b>": "<b>Step 3/4  Run Calibration</b>",
    "⚠️ 安全提示": "⚠️ Safety Notice",
    "✅ 确认周围已清空，开始标定": "✅ Area is clear — start calibration",
    # --- 关节限位 / 零位标定 步骤与检查项 ---
    "② 作业前检查": "② Pre-work Check",
    "③ 限位测量": "③ Limit Measurement",
    "④ 保存验证": "④ Save & Verify",
    "⑤ 零位标定": "⑤ Zero Calibration",
    "⑥ 结果验证": "⑥ Verify Result",
    "• YAML 中 zeroOffset 值会被修改，该值为实际零位偏移量":
        "• zeroOffset in the YAML is modified; it is the real zero offset",
    "• 重启 SDK，所有关节回零时应能回到指定零位":
        "• After restarting the SDK, every joint should return to the specified zero",
    "• 肉眼观察无明显偏差": "• No visible deviation by eye",
    "💾 保存并同步标零参数": "💾 Save & Sync Zero Params",
    "🔄 重启 SDK": "🔄 Restart SDK",
    "✅ 完成整个流程": "✅ Finish Whole Flow",
    "• 设备已完成关节限位测量": "• Joint limit measurement is done",
    "• 关节运动范围内无障碍": "• No obstacles within the joint range",
    "• 外壳干涉处理（必要时采用单向标零）":
        "• Shell interference handled (use one-way zeroing if needed)",
    "🎯 开始零位标定": "🎯 Start Zero Calibration",
    "💾 保存参数 (zeroing.py --save)": "💾 Save Params (zeroing.py --save)",
    "• 对比 URDF 限位与自动测量限位，偏差不应大于 1 度":
        "• URDF limits vs measured limits: deviation should be ≤ 1°",
    "• 若部分关节存在较大误差：重新针对该关节进行范围测量":
        "• Big error on a joint: re-measure the range for that joint",
    "• 若 2 次测量仍无法满足条件：认为该关节存在异常":
        "• Still failing after two runs: treat the joint as faulty",
    "✓ 完成，进入零位标定 →": "✓ Done — go to zero calibration →",
    "🚀 开始限位测量": "🚀 Start Limit Measurement",
    "运动范围无障碍": "Clear range",
    "所有关节运动范围内无障碍物": "No obstacles within any joint range",
    "已用标零件标零": "Zeroed with the fixture",
    "测量前确保已经使用过标零件标零":
        "Make sure fixture zeroing has been done before measuring",
    "外壳干涉处理": "Shell interference",
    "WA1/WA2部分关节运动时会碰到外壳，需先拆壳":
        "Some joints on WA1/WA2 hit the shell — remove it first",
    "驱动层限位已删除": "Driver limits removed",
    "必须确保测量关节的驱动层限位已经删除":
        "Make sure driver-level limits are removed before measuring",
    "关节不在极限位置": "Joints not at limits",
    "测量前关节不得处于最大/最小限位":
        "Joints must not sit at max/min limits before measuring",
    "双臂展开姿态": "Arms extended",
    "WA1/WA2须分别处于双臂展开姿态": "WA1/WA2 must have both arms extended",
    "🔄 刷新机型": "🔄 Refresh Model",
    "✓ 确认完成，进入限位测量 →": "✓ Confirmed — go to limit measurement →",
    "📦 安装 sdktools": "📦 Install sdktools",
    # --- 工厂测试流程 ---
    "工厂测试流程：选择步骤后执行，完成后点击“完成本项”，全部完成后生成测试报告。":
        "Factory flow: pick a step, run it, click “Mark Done”; generate the report "
        "once every step is done.",
    "开始/重置流程": "Start / Reset Flow",
    "生成测试报告": "Generate Report",
    "底盘移动测试": "Base Movement Test",
    "速度控制": "Speed",
    "方向控制": "Direction",
    "↑ 前进": "↑ Forward",
    "← 左移": "← Left",
    "■ 停止": "■ Stop",
    "→ 右移": "→ Right",
    "↓ 后退": "↓ Back",
    "↺ 左转": "↺ Turn Left",
    "↻ 右转": "↻ Turn Right",
    "🛑 急停": "🛑 E-Stop",
    "测试项目检查": "Checklist",
    "前进": "Forward",
    "后退": "Back",
    "左移": "Left",
    "右移": "Right",
    "左转": "Turn Left",
    "右转": "Turn Right",
    "急停": "E-Stop",
    "9) 完成本项": "9) Mark Done",
    "相机状态与控制": "Camera Status & Control",
    "8) 开始相机订阅": "8) Start Camera Subscribe",
    "8) 停止相机订阅": "8) Stop Camera Subscribe",
    "8) 完成本项": "8) Mark Done",
    "头部相机话题": "Head camera topic",
    "头部相机图像": "Head camera image",
    "头部相机 等待画面": "Head camera — waiting for frames",
    # 步骤8 的槽位标题是 f"{label}话题 / {label}图像 / {label} 等待画面" 拼出来的，
    # 中文原文作 key 必须整串登记，否则切英文后这些标题仍是中文。
    # 第 100 章补齐：以前只登记了头部，WA1 / I 系列 / 腕部相机切英文都会残留中文。
    "胸部相机话题": "Chest camera topic",
    "胸部相机图像": "Chest camera image",
    "胸部相机 等待画面": "Chest camera — waiting for frames",
    "腹部相机话题": "Abdomen camera topic",
    "腹部相机图像": "Abdomen camera image",
    "腹部相机 等待画面": "Abdomen camera — waiting for frames",
    "左眼画面话题": "Left eye view topic",
    "左眼画面图像": "Left eye view image",
    "左眼画面 等待画面": "Left eye view — waiting for frames",
    "右眼画面话题": "Right eye view topic",
    "右眼画面图像": "Right eye view image",
    "右眼画面 等待画面": "Right eye view — waiting for frames",
    "右侧画面话题": "Right-side view topic",
    "右侧画面图像": "Right-side view image",
    "右侧画面 等待画面": "Right-side view — waiting for frames",
    "左侧画面话题": "Left-side view topic",
    "左侧画面图像": "Left-side view image",
    "左侧画面 等待画面": "Left-side view — waiting for frames",
    "左手腕相机话题": "Left wrist camera topic",
    "左手腕相机图像": "Left wrist camera image",
    "左手腕相机 等待画面": "Left wrist camera — waiting for frames",
    "右手腕相机话题": "Right wrist camera topic",
    "右手腕相机图像": "Right wrist camera image",
    "右手腕相机 等待画面": "Right wrist camera — waiting for frames",
    "胸部相机": "Chest camera",
    "左眼画面": "Left eye view",
    "右眼画面": "Right eye view",
    "右侧画面": "Right view",
    "左侧画面": "Left view",
    "左手腕相机": "Left wrist camera",
    "右手腕相机": "Right wrist camera",
    "语音播报控制": "Voice Announcement",
    "扬声器设备": "Speaker Device",
    "扬声器": "Speaker",
    "先点「7) 查找扬声器」，也可直接手输设备名（如 plughw:3,0）":
        "Click '7) Find speakers' first, or type a device name (e.g. plughw:3,0)",
    "7) 查找扬声器": "7) Find Speakers",
    "7) 选择扬声器": "7) Select Speaker",
    "7) 设置音量": "7) Set Volume",
    "7) 完成本项": "7) Mark Done",
    "六维力状态": "6-axis Force Status",
    "初始值": "Baseline",
    "检测值": "Measured",
    "偏差": "Deviation",
    "6) 配置六维力传感器": "6) Configure Force Sensor",
    "6) 重启中间件": "6) Restart Middleware",
    "6) 采集Force基线": "6) Capture Force Baseline",
    "6) 开始Force检测": "6) Start Force Check",
    "6) 停止Force检测": "6) Stop Force Check",
    # 按钮实际文案带空格（2026-12-07 重排后），两种写法都要有词条，
    # 否则英文态下这三个按钮仍是中文。
    "6) 采集 Force 基线": "6) Capture Force Baseline",
    "6) 开始 Force 检测": "6) Start Force Check",
    "6) 停止 Force 检测": "6) Stop Force Check",
    # 六维力表下方的排查指引（黄字）
    "缺少基线时，尝试先配置六维力传感器，再重启中间件":
        "If the baseline is missing, configure the force sensor first, "
        "then restart the middleware",
    "结论": "Conclusion",
    "传感器配置": "Sensor Config",
    "6) 完成本项": "6) Mark Done",
    "手指压力检测": "Finger Pressure Test",
    "5) 开始压力采集": "5) Start Pressure Capture",
    "5) 完成本项": "5) Mark Done",
    "压力最大值": "Max pressure",
    "灵巧手测试": "Dexterous Hand Test",
    "4) 执行灵巧手测试": "4) Run Hand Test",
    "4) 完成本项": "4) Mark Done",
    "上肢MoveJ测试": "Upper-limb MoveJ Test",
    "3) 执行上肢MoveJ测试": "3) Run MoveJ Test",
    "3) 完成本项": "3) Mark Done",
    "Brainsense与中间件控制": "Brainsense & Middleware",
    "2) 启动 BrainSense GUI": "2) Launch BrainSense GUI",
    "2) 关闭中间件": "2) Stop Middleware",
    "2) 开启中间件": "2) Start Middleware",
    "2) 完成本项": "2) Mark Done",
    "系统软件模块检查": "System Software Check",
    "1) 系统软件模块检查": "1) System Software Check",
    "1) 完成本项": "1) Mark Done",
    # --- 关节控制页 ---
    "进入示教模式": "Enter Teach Mode",
    "退出示教模式": "Exit Teach Mode",
    "归位": "Home",
    "解除保护": "Release Protection",
    "执行MoveJ": "Execute MoveJ",
    "删除预设": "Delete Preset",
    "执行手指测试": "Run Finger Test",
    "添加预设": "Add Preset",
    "新增序列": "New Sequence",
    "重命名序列": "Rename Sequence",
    "删除序列": "Delete Sequence",
    "编辑动作序列": "Edit Sequence",
    "添加轨迹": "Add Trajectory",
    "添加手指序列": "Add Finger Sequence",
    "删除轨迹": "Delete Trajectory",
    "完成编辑": "Finish Editing",
    "执行动作序列": "Run Sequence",
    "打断执行": "Interrupt",
    "控制Plot": "Plot Control",
    "加载序列": "Load Sequence",
    "导出dance-yaml": "Export dance-yaml",
    "导出序列": "Export Sequence",
    "导出Python": "Export Python",
    "当前序列型号: 0 条轨迹": "Sequence model: 0 trajectories",
    "🎙️ 开始录制": "🎙️ Start Recording",
    "⏹ 结束录制": "⏹ Stop Recording",
    " 绘图": " Plot",
    " 左臂关节": " Left Arm Joints",
    " 右臂关节": " Right Arm Joints",
    " 颈部关节": " Neck Joints",
    " 腰部关节": " Waist Joints",
    "运行中: 0 | 已完成: 0 | 失败: 0": "Running: 0 | Done: 0 | Failed: 0",
    "📜 历史记录": "📜 History",
    # --- 六维力标定安装向导 ---
    "⏹️ 停止标定": "⏹️ Stop Calibration",
    "🛠️ 碰撞恢复": "🛠️ Collision Recovery",
    "<b>Step 1/4  软件包准备</b>": "<b>Step 1/4  Package Prep</b>",
    "<b>Step 2/4  安装到小脑</b>": "<b>Step 2/4  Install to PICO</b>",
    "目标设备: --": "Target device: --",
    "\n安装步骤:": "\nInstall steps:",
    "📦 开始安装": "📦 Start Install",
    "请选择六维力标定软件包（wrist_force_control.zip）":
        "Select the 6-axis force calibration package (wrist_force_control.zip)",
    "文件信息：\n  未选择文件": "File info:\n  No file selected",
    "① 软件安装": "① Software Install",
    "步骤 1/3 · ○已同步 · 目标: 大脑 (ssh_big) · /home/naviai/robot_config.toml":
        "Step 1/3 · ○ Synced · Target: ORIN (ssh_big) · /home/naviai/robot_config.toml",
}

_EN.update(_EN_MAIN)


# --------------------------------------------------------------------------
# 对话框文案（第 86 章）：标准按钮 + 各页面弹窗标题 + 常见按钮动词。
#
# 为什么单独一组：页面里的弹窗都是**用的时候才 new 出来**的，切换语言时它还不存在，
# `retranslate_tree(主窗口)` 自然管不到；等用户点开时，按钮文字是源码里的中文字面量。
# 现在 QDialog 一 Show 就按这张表刷一遍（main_window._DialogLanguageGuard），
# 所以这里要覆盖「弹窗里会出现的那批短词」——尤其是 确定 / 取消 / 关闭 这类标准按钮。
# --------------------------------------------------------------------------
_EN_DIALOG = {
    # --- 标准按钮（与 main_window._STD_BUTTON_TEXT 的中文侧保持一致）---
    "确定": "OK",
    "全部保存": "Save All",
    "打开": "Open",
    "是": "Yes",
    "全部是": "Yes to All",
    "否": "No",
    "全部否": "No to All",
    "中止": "Abort",
    "重试": "Retry",
    "忽略": "Ignore",
    "关闭": "Close",
    "不保存": "Discard",
    "帮助": "Help",
    "应用": "Apply",
    "重置": "Reset",
    "恢复默认": "Restore Defaults",
    # --- 常见按钮动词 ---
    "开始": "Start",
    "停止": "Stop",
    "添加": "Add",
    "删除": "Delete",
    "导出": "Export",
    "导入": "Import",
    "复制": "Copy",
    "粘贴": "Paste",
    "编辑": "Edit",
    "查看": "View",
    "完成": "Done",
    "浏览": "Browse",
    "已停止": "Stopped",
    "复制诊断信息": "Copy Diagnostics",
    "已复制 ✓": "Copied ✓",
    # --- 弹窗标题（现场出现过的全部标题）---
    "提示": "Notice",
    "警告": "Warning",
    "错误": "Error",
    "确认": "Confirm",
    "保存失败": "Save Failed",
    "打开失败": "Open Failed",
    "导出失败": "Export Failed",
    "读取失败": "Read Failed",
    "写入失败": "Write Failed",
    "启动失败": "Launch Failed",
    "校验失败": "Validation Failed",
    "校验通过": "Validation Passed",
    "不支持": "Not Supported",
    "参数不完整": "Incomplete Parameters",
    "绘图不可用": "Plotting Unavailable",
    "路径不合法": "Invalid Path",
    "密码缺失": "Password Missing",
    "缺少 sshpass": "sshpass Not Found",
    "本地图形环境缺失": "No Local Display",
    "请先修正以下问题": "Fix the following issues first",
    "RealSense 检测结果": "RealSense Check Result",
    # --- 弹窗标题 / 内部控件 ---
    "连接断开": "Connection Lost",
    "未保存的修改": "Unsaved Changes",
    "确认操作": "Confirm Action",
    "确认传输": "Confirm Transfer",
    "确认完成": "Confirm Completion",
    "执行历史": "Run History",
    "导出 JSON": "Export JSON",
    "导出 TXT": "Export TXT",
    "加载 CSV": "Load CSV",
    "加载失败": "Failed to Load",
    "正在加载…": "Loading…",
    "筛选:": "Filter:",
    "✅ 标定已完成": "✅ Calibration Complete",
    "🔄 安装中...": "🔄 Installing...",
    "🔄 重试标定": "🔄 Retry Calibration",
    "<b>脚本执行历史</b>": "<b>Script Run History</b>",
    # --- 弹窗正文（现场会整句弹出的那些；带运行时数据的句子仍回退中文）---
    "硬件配置有未保存的改动，切换到其它页面 会丢失这些改动。":
        "The hardware config has unsaved changes; switching pages will discard them.",
    "预览行数必须是正整数": "Preview rows must be a positive integer",
    "预览行数必须是整数": "Preview rows must be an integer",
    "窗口分钟必须是正整数": "Window minutes must be a positive integer",
    "该入口当前仅支持 Ubuntu/Linux。":
        "This entry currently supports Ubuntu/Linux only.",
    "当前会话没有 DISPLAY/WAYLAND_DISPLAY，无法接收远端 GUI。":
        "This session has no DISPLAY / WAYLAND_DISPLAY, so the remote GUI cannot be shown.",
    "请先填写大脑的 Host 和 User。": "Fill in the ORIN host and user first.",
    "请先完成 SSH 连接以获取密码。": "Connect via SSH first to obtain the password.",
    "无法获取 BrainSense 启动命令。": "Cannot get the BrainSense launch command.",
    "远端路径必须是绝对路径。": "The remote path must be absolute.",
    "请先选择一个文件，或输入完整文件路径。":
        "Select a file or enter a full file path first.",
    "请安装 sshpass: sudo apt install sshpass":
        "Install sshpass: sudo apt install sshpass",
    "录制数据不足，请先录制至少2帧再绘图。":
        "Not enough recorded data — record at least 2 frames before plotting.",
    "未找到可绘制的关节数据。": "No joint data available for plotting.",
    "所选关节分组无可用数据。": "The selected joint group has no data.",
    "写入成功": "Written successfully",
    "硬件配置未保存": "Hardware Config Not Saved",
    "确认写入机器人": "Confirm Writing to Robot",
    "确认覆盖": "Confirm Overwrite",
    "不支持编辑": "Editing Not Supported",
    "目标机不一致": "Target Mismatch",
    "测试对话框": "Test Dialog",
    "这是一个测试消息，应该显示为圆角窗口":
        "This is a test message; it should appear in a rounded window",
}

_EN.update(_EN_DIALOG)


# --------------------------------------------------------------------------
# 第 89 章：逐页补全（由 build/tmp/scan_en_residue.py 巡检驱动，缺口驱动补表）
#
# 这里既有「整条控件文案」（表头、占位提示、下拉条目、tooltip），也有
# 「日志 / 脚本命令体里会出现的片段」——后者供 tr_runtime() 做最长优先替换。
# 注意：片段式 key 至少 4 个汉字才会进替换表，避免「状态」「值」这种短词误伤。
# --------------------------------------------------------------------------
_EN_PAGES = {
    # —— 表头 ——
    "方向": "Direction",
    "大小": "Size",
    "进度": "Progress",

    # —— 等待/占位类状态 ——
    "等待检查...": "Waiting for check...",
    "等待测量...": "Waiting for measurement...",
    "全量日志页已就绪，等待系统日志...":
        "Full log page ready; waiting for system logs...",
    "标定结果: --": "Calibration result: --",

    # —— 常用工具页 ——
    "选择本地 Middleware 升级包": "Select a local Middleware upgrade package",
    "查找内容（Ctrl+F / F3 / Shift+F3）": "Find (Ctrl+F / F3 / Shift+F3)",
    "按名称过滤（客户端过滤，不发请求）":
        "Filter by name (client-side, no request to the robot)",
    "sdk_autostart / zj_humanoid 服务及运控、嵌入式日志目录均只部署在小脑，因此本卡片操作恒定为小脑，不受「文件传输」的传输目标影响":
        "The sdk_autostart / zj_humanoid services and the motion-control and "
        "embedded log directories are deployed on PICO only, so this card always "
        "operates on PICO regardless of the transfer target chosen above.",

    # —— 常用脚本页（分类、元信息、搜索）——
    "🔍 搜索脚本...": "🔍 Search scripts...",
    "全部脚本": "All scripts",
    "运维": "Ops",
    "测试": "Test",
    "标定": "Calibration",
    "系统检测": "System check",
    "适用": "Applies to",
    "目标": "Target",
    "上次执行": "Last run",
    "未执行": "Never run",
    "预估时长": "Est. duration",

    # —— 脚本标题（scripts.json: title）——
    "1. 上电命令": "1. Power-on command",
    "2. 扫描从站": "2. Scan slaves",
    "3. 扫描从站_V3.4.0": "3. Scan slaves_V3.4.0",
    "4. 关闭中间件自启": "4. Disable middleware autostart",
    "5. 开启中间件自启": "5. Enable middleware autostart",
    "6. 重启中间件自启": "6. Restart middleware autostart",
    "7. 关闭SDK自启": "7. Disable SDK autostart",
    "8. 开启SDK自启": "8. Enable SDK autostart",
    "9. 重启SDK自启": "9. Restart SDK autostart",
    "10. 启用SDK自启": "10. Enable SDK autostart",
    "11. SDK手动运行": "11. Run SDK manually",
    "12. SDK版本查询": "12. SDK version check",
    "13. 系统日志提取": "13. Collect system logs",
    "14. 测试模式": "14. Test mode",
    "15. CPU频率检测": "15. CPU frequency check",
    "16. PICO版本查询": "16. PICO version check",
    "17. 六维力开启方法": "17. Enable 6-axis force",
    "18. 均舵夹爪测试": "18. Servo gripper test",
    "19. 回零模式-设为正常运行(0)": "19. Homing mode - normal (0)",
    "20. 回零模式-设为测试模式(1)": "20. Homing mode - test (1)",
    "21. 回零模式-设为不回零(2)": "21. Homing mode - no homing (2)",
    "22. IP查询": "22. IP lookup",
    "23. 母盘版本查询": "23. Master-disk version",
    "24. 硬盘温度查询": "24. Disk temperature",

    # —— 脚本命令体里的中文片段（供 tr_runtime 替换）——
    "按时间段提取系统日志": "Extract system logs for a given time range",
    "新开界面运行测试脚本-手爪": "run the hand test script in a new terminal",
    "新开界面运行测试脚本": "run the test script in a new terminal",
    "如果PICO版本是5.10.214，则需要重刷系统，联系运维人员执行":
        "If the PICO version is 5.10.214 the OS must be reflashed; contact support",
    "YAML路径:": "YAML path:",
    "hands-leftHand-force设置为1": "set hands-leftHand-force to 1",
    "hands-rightHand-force设置为1": "set hands-rightHand-force to 1",
    "0 -- 正常运行": "0 -- normal operation",
    "1 -- 测试模式": "1 -- test mode",
    "2 -- 正常运行但不执行回零": "2 -- normal operation without homing",
    "打开终端: CTRL + ALT + T": "Open a terminal: CTRL + ALT + T",
    "IP查询: ifconfig": "IP lookup: ifconfig",
    "如未安装nvme-cli会自动安装": "nvme-cli is installed automatically if missing",
    "关闭中间件自启": "Disable middleware autostart",
    "开启中间件自启": "Enable middleware autostart",
    "重启中间件自启": "Restart middleware autostart",
    "关闭SDK自启": "Disable SDK autostart",
    "开启SDK自启": "Enable SDK autostart",
    "重启SDK自启": "Restart SDK autostart",
    "启用SDK自启": "Enable SDK autostart at boot",

    # —— 脚本标签（chips）——
    "上电": "Power-on",
    "初始化": "Init",
    "从站": "Slaves",
    "中间件": "Middleware",
    "自启": "Autostart",
    "手动运行": "Manual run",
    "版本": "Version",
    "日志": "Logs",
    "系统": "System",
    "标定": "Calibration",
    "六维力": "6-axis force",
    "夹爪": "Gripper",
    "测试": "Test",
    "回零": "Homing",
    "网络": "Network",
    "硬盘": "Disk",
    "温度": "Temperature",

    # —— 关节控制 / 工厂测试：下拉条目 ——
    "双手": "Both hands",
    "左手": "Left hand",
    "右手": "Right hand",
    "序列1": "Sequence 1",
    "步骤1 系统软件模块检查": "Step 1 System software module check",
    "步骤2 Brainsense与中间件控制": "Step 2 BrainSense and middleware control",
    "步骤3 上肢MoveJ测试": "Step 3 Upper-body MoveJ test",
    "步骤4 灵巧手测试": "Step 4 Dexterous hand test",
    "步骤5 手指压力检测": "Step 5 Finger pressure check",
    "步骤6 六维力检测": "Step 6 6-axis force check",
    "步骤7 语音播报检测": "Step 7 Voice announce check",
    "步骤8 相机图像检测": "Step 8 Camera image check",
    "步骤9 底盘移动测试": "Step 9 Chassis movement test",
    "手动输入机器人SN码": "Enter the robot SN manually",
    "6) 初始值 左手: Fx,Fy,Fz": "6) Initial  left hand: Fx,Fy,Fz",
    "6) 初始值 右手: Fx,Fy,Fz": "6) Initial  right hand: Fx,Fy,Fz",
    "6) 检测值 左手: Fx,Fy,Fz": "6) Measured  left hand: Fx,Fy,Fz",
    "6) 检测值 右手: Fx,Fy,Fz": "6) Measured  right hand: Fx,Fy,Fz",
    "6) 偏差 左手: Fx,Fy,Fz": "6) Deviation  left hand: Fx,Fy,Fz",
    "6) 偏差 右手: Fx,Fy,Fz": "6) Deviation  right hand: Fx,Fy,Fz",

    # —— 关节标零 / 回放 / 视觉 / 日志审计 / 硬件配置：下拉条目 ——
    "双向 (zeroSide=0)": "Bidirectional (zeroSide=0)",
    "单正向 (zeroSide=1)": "Positive only (zeroSide=1)",
    "单反向 (zeroSide=2)": "Negative only (zeroSide=2)",
    "ROSBridge录制+发布": "ROSBridge record + publish",
    "SSH(小脑)录制+发布": "SSH (PICO) record + publish",
    "单帧": "Single frame",
    "多帧": "Multiple frames",
    "指定时段": "Custom time range",
    "就近时间": "Nearest to now",
    "大脑 (ssh_big)": "ORIN (ssh_big)",
    "小脑 (ssh)": "PICO (ssh)",

    # —— 硬件配置页：占位提示 ——
    "例如: Intel RealSense D435": "e.g. Intel RealSense D435",
    "相机序列号": "Camera serial number",
    "例如: 192.168.217.200": "e.g. 192.168.217.200",
    "例如: card0: HDA Intel PCH": "e.g. card0: HDA Intel PCH",
    "例如: 灵巧手型号": "e.g. dexterous-hand model",
    "例如: ROBOT-2024-001": "e.g. ROBOT-2024-001",
    "例如: WA2": "e.g. WA2",
    "例如: CHASSIS-A1": "e.g. CHASSIS-A1",
    "例如: v2.1.3": "e.g. v2.1.3",
    "例如: 192.168.217.100": "e.g. 192.168.217.100",
    "例如: JetPack 5.1.2": "e.g. JetPack 5.1.2",
    "例如: v1.0.0": "e.g. v1.0.0",
    "例如: HEAD-A1": "e.g. HEAD-A1",
    "例如: ARM-A1": "e.g. ARM-A1",
    "例如: HAND-A1": "e.g. HAND-A1",
    "例如: BODY-A1": "e.g. BODY-A1",
    "例如: LEG-A1": "e.g. LEG-A1",

    # —— 其它页：占位与提示 ——
    "选择 wrist_force_control.zip...": "Select wrist_force_control.zip...",
    "选择本地保存路径...": "Select a local save path...",
    "(无结果文件)": "(no result file)",
    "rosservice call /xxx '{}'  |  rostopic echo /xxx（回车即执行）":
        "rosservice call /xxx '{}'  |  rostopic echo /xxx (press Enter to run)",
    "搜索通道…": "Search channels…",
    "① 创建 catkin_ws": "① Create catkin_ws",
    "② 上传软件包": "② Upload the package",
    "③ 解压软件包": "③ Extract the package",
    "④ 执行安装脚本": "④ Run the install script",
    "⑤ catkin_make + 验证": "⑤ catkin_make + verify",
    "① 软件包准备": "① Prepare the package",
    "② 安装到小脑": "② Install to PICO",
    "③ 执行标定": "③ Run calibration",
    "④ 结果保存": "④ Save the result",
    "⏳ 标定执行: 等待中...": "⏳ Calibration: waiting...",

    # —— tooltip（多行，整条翻译）——
    "仅作用于「执行MoveJ」与「读取当前姿态」，与上方示教「部位」互不影响":
        "Only affects 'Run MoveJ' and 'Read current pose'; independent of the "
        "teaching 'Part' selector above.",
    "暂停：立即停在当前位置并保持（会短暂调用一次「停止上肢」），点「继续」从停下的那一帧接着走，不会重新回起点":
        "Pause: stop and hold at the current position (issues a brief 'stop upper "
        "body'); 'Resume' continues from the frame where it stopped, not from the "
        "beginning.",
    "结束：终止本次回放，剩余轨迹不再执行（正在运动时会立刻停止上肢）":
        "Stop: end this replay; the remaining trajectory is not executed (the upper "
        "body is stopped immediately if it is moving).",
}

_EN.update(_EN_PAGES)

# 第二批：长文案整条翻译（多行拼接的说明 / tooltip）。这些字符串在源码里是
# 相邻字面量隐式拼接，片段替换会留下半英半中，必须整条进表。
_EN_PAGES2 = {
    "本地": "Local",
    "远端": "Remote",
    "当前": "Current",
    "目标设备": "Target device",
    "PICO (小脑)": "PICO",
    "找到结果文件": "result file found",
    "[INFO] 全量日志页已就绪，等待系统日志...":
        "[INFO] Full log page ready; waiting for system logs...",
    "切换界面语言（中文 / English）。\n登录页与主界面各页面立即生效；"
    "未收录译文的条目保持中文，不会变成空白。":
        "Switch the UI language (Chinese / English).\n"
        "The login page and every page of the main window update immediately; "
        "entries without a translation stay in Chinese instead of going blank.",
    '执行流程：按"远端目录"定位到目标工程并运行 docker/run1.sh。'
    '远端目录支持手动填写，默认 test-tools/Humanode；测试用例默认从远端 utils 目录读取。':
        'Flow: locate the target project via "Remote dir" and run docker/run1.sh. '
        'Remote dir can be typed manually and defaults to test-tools/Humanode; '
        'test cases are read from the remote utils directory by default.',
    "通过 SSH 读取真机信息并**只填入空字段**：\n"
    "大脑 → JetPack(Orin) / 机型 / 中间件版本 / 基础镜像\n"
    "小脑 → 基础镜像版本(Pico) / 局域网 IP / 音频设备 / RealSense 相机":
        "Read machine info over SSH and fill **empty fields only**:\n"
        "ORIN → JetPack(Orin) / model / middleware version / base image\n"
        "PICO → base image version (Pico) / LAN IP / audio devices / RealSense cameras",
    "通过 SSH 真机枚举 RealSense：优先 rs-enumerate-devices，\n"
    "不可用时读 /sys/bus/usb/devices 的 Intel(8086) 设备序列号":
        "Enumerate RealSense devices over SSH: prefer rs-enumerate-devices;\n"
        "otherwise read the Intel(8086) device serial from /sys/bus/usb/devices",
    "写入前会二次确认。落盘顺序：写临时文件 → 校验大小 → 备份 .bak → 原子改名，\n"
    "失败或断网时原文件保持完好。写入后建议重启中间件使配置生效。":
        "Writing asks for confirmation. Order: write a temp file → verify size → "
        "back up as .bak → atomic rename;\nif it fails or the network drops, the "
        "original file stays intact. Restart the middleware afterwards so the "
        "configuration takes effect.",
    "标定脚本会自动进入示教模式并引导您将双臂\n"
    "调整到标定固定位置，请确保周围区域已清空。\n\n"
    "脚本执行流程：\n"
    "  1. 自动进入示教模式\n"
    "  2. 提示您手动调整双臂到安全位置\n"
    "  3. 您确认到位后，脚本自动继续执行六维力数据采集":
        "The calibration script switches to teach mode automatically and guides you "
        "to move both arms\nto the fixed calibration pose; make sure the area around "
        "the robot is clear.\n\nScript flow:\n"
        "  1. Enter teach mode automatically\n"
        "  2. Prompt you to move both arms to a safe position\n"
        "  3. Once you confirm, continue with 6-axis force data collection",
}

_EN.update(_EN_PAGES2)

# --------------------------------------------------------------------------
# 第 100 章：关节测量与标零页（jointcalib）英文词条
# --------------------------------------------------------------------------
# 第 100 章：关节测量与标零页（jointcalib）英文词条。
# key = 界面上的中文原文；value = 英文译文。带 {x} 的是模板，占位符必须一一对应。
_EN_JOINTCALIB = {
    # —— 页头 / 右侧状态面板 ——
    "🎯 关节自动标零": "🎯 Joint Auto Zeroing",
    "关节自动标零": "Joint Auto Zeroing",
    "🔧 关节限位测量与零位标定": "🔧 Joint Limit Measurement & Zero Calibration",
    "依据《自动标零数据参考》": "Per the Auto Zeroing Data Reference",
    "依据《自动测量和标零生产操作手册》": "Per the Automatic Measurement & Zeroing Production Manual",
    "● SSH 大脑(ORIN): 未检测": "● SSH ORIN: Not checked",
    "● SSH 小脑(PICO): 未检测": "● SSH PICO: Not checked",
    # 状态行整行模板：_jc_refresh_status 拼「已连接/未连接」时用，避免英文界面中英混排
    "● SSH 大脑(ORIN): {s}": "● SSH ORIN: {s}",
    "● SSH 小脑(PICO): {s}": "● SSH PICO: {s}",
    "当前: Step {n}/4": "Current: Step {n}/4",
    "当前: Step {n}/6": "Current: Step {n}/6",
    "步骤 {n} / {t}": "Step {n} / {t}",
    "● SDK 进程: 未检测": "● SDK process: Not checked",
    "● SDK 进程: 运行中": "● SDK process: Running",
    "● SDK 进程: 运行中（-c 模式）": "● SDK process: Running (-c mode)",
    "● SDK 进程: 运行中（未带 -c，sdktools 会卡住）":
        "● SDK process: Running without -c (sdktools will hang)",
    "● SDK 进程: 未运行": "● SDK process: Not running",
    "● SDK 进程: 未运行/未检测": "● SDK process: Not running / not checked",
    "● 命令状态: 空闲": "● Command: Idle",
    "● 命令状态: 执行中": "● Command: Running",
    "检测连接/SDK": "Check connection / SDK",
    "⏹ 停止当前命令": "⏹ Stop current command",
    "YAML 参数 / 校验结果": "YAML params / verification",
    "尚未读取远端 YAML。点击各步骤中的「读取 / 校验」按钮。":
        "Remote YAML not loaded yet. Use the Read / Verify buttons in each step.",
    "-j （未选关节）": "-j (no joints selected)",
    "（未选关节）": "(no joints selected)",

    # —— 六步导航 ——
    "① 软件安装": "1. Software install",
    "② 作业前检查": "2. Pre-operation check",
    "③ 自动标零": "3. Auto zeroing",
    "④ 结果验证": "4. Result verification",
    # —— 横向步骤进度条的纯标题（第 123 章：去掉左侧列表后圆点旁只写标题）——
    "软件安装": "Software install",
    "作业前检查": "Pre-operation check",
    "自动标零": "Auto zeroing",
    "结果验证": "Result verification",
    "软件包准备": "Package prep",
    "安装到小脑": "Install to PICO",
    "执行标定": "Run calibration",
    "结果保存": "Save result",
    "③ 限位测量": "3. Limit measurement",
    "④ 保存验证": "4. Save & verify",
    "⑤ 零位标定": "5. Zero calibration",
    "⑥ 结果验证": "6. Result verification",

    # —— 步骤 1 软件安装 ——
    "📦 软件安装与更新": "📦 Software install & update",
    "SDK 自带的 sdktools 可能不是最新版本，需替换为最新版。将 tar 包拷贝到 SDK 目录下，解压、替换文件并赋予执行权限。":
        "The bundled sdktools may be outdated. Copy the tar package into the SDK directory, unpack it, replace the files and make them executable.",
    "安装目标目录（手册 P8）": "Install target directory (Manual P8)",
    "本页命令只发小脑(PICO)：SDK、sdktools、zeroing.yaml 都装在小脑上，大脑(ORIN)不参与。":
        "Every command on this page targets the cerebellum (PICO): the SDK, sdktools and "
        "zeroing.yaml all live there; the cerebrum (ORIN) is not involved.",
    "解压：cd /home/nav01/CodeFiles/sdk/zjhrobotsdkreleaseproject && tar -zxvf sdktools_1.2.0.tar.gz":
        "Unpack: cd /home/nav01/CodeFiles/sdk/zjhrobotsdkreleaseproject && tar -zxvf sdktools_1.2.0.tar.gz",
    "替换：cp ./sdktools_1.2.0/* ./": "Copy: cp ./sdktools_1.2.0/* ./",
    "赋权：chmod +x sdktools zeroing.py": "Permissions: chmod +x sdktools zeroing.py",
    "选择 sdktools tar 包": "Select sdktools tar package",
    "选择 sdktools_x.x.x.tar.gz 文件": "Select sdktools_x.x.x.tar.gz file",
    "▶ 运行 SDK": "▶ Run SDK",
    "停止 SDK": "Stop SDK",
    "⏹ 停止 SDK": "⏹ Stop SDK",

    # —— 步骤 2 作业前检查 ——
    "📋 作业前检查清单": "📋 Pre-operation checklist",
    "以下每一项都来自手册「特别注意」，未全部确认不得开始测量。":
        "Every item comes from the manual's Special Notes; all must be checked before measuring.",
    "以下每一项都来自手册「特别注意」，未全部确认不得开始自动标零。":
        "Every item comes from the manual's Special Notes; all must be checked before auto zeroing.",
    "运动范围无障碍": "Clear range of motion",
    "所有关节运动范围内无障碍物（P14）": "No obstacles within the range of motion of any joint (P14)",
    "已用标零件标零": "Zeroed with calibration fixture",
    "测量前确保已使用标零件标零；后续生产重新标零件标零后，必须再次运行限位测量（P15）":
        "Zero with the calibration fixture before measuring; if it is used again in production, re-run the limit measurement (P15)",
    "外壳干涉处理": "Shell interference handled",
    "装了外壳时，WA1/WA2 部分关节运动会碰到外壳，需先拆壳完成测量（P16）":
        "With the shell fitted, some WA1/WA2 joints hit it; remove the shell before measuring (P16)",
    "驱动层限位已删除": "Driver-level limits removed",
    "必须确保测量关节的驱动层限位已经删除（P17）":
        "Make sure the driver-level limits of the joints to be measured are removed (P17)",
    "关节不在极限位置": "Joints away from end stops",
    "测量前关节不得处于最大/最小限位，否则触发力矩超限报警，特别是 Elbow / Knee（P18、P59）":
        "Joints must not sit at max/min limits before measuring, or torque-limit alarms fire, especially Elbow / Knee (P18, P59)",
    "WristPitch 线束": "WristPitch harness",
    "测量 WristPitch 时向最大限位运行可能因线束无法到达限位，这是可接受的（P19）":
        "WristPitch may not reach its max limit because of the harness; this is acceptable (P19)",
    "双臂展开姿态": "Arms-extended pose",
    "WA1/WA2 须分别处于双臂展开姿态，且不上使能时双臂也不会掉落（P20）":
        "WA1/WA2 must be in the arms-extended pose and the arms must not drop even without enable (P20)",
    "机型（编号表来源）": "Model (joint table source)",
    "自动识别": "Auto detect",
    "🔄 读取机器人型号": "🔄 Read robot model",
    "机型 {m} → 手册编号表 {k}（{n} 个可标零关节）":
        "Model {m} -> manual joint table {k} ({n} zeroable joints)",
    "机型 {m} → 手册编号表 {k}（{n} 个可测关节）":
        "Model {m} -> manual joint table {k} ({n} measurable joints)",
    "手册 TABLE 2 明确「所有关节都不支持」，已禁止自动标零：{m}":
        "Manual TABLE 2 explicitly states no joint is supported; auto zeroing blocked: {m}",
    "手册 TABLE 2 明确不支持自动测量/标零，已禁止下发：{m}":
        "Manual TABLE 2 explicitly disables automatic measurement/zeroing; dispatch blocked: {m}",
    "手册未给出该机型关节编号表，已禁止下发；请向厂商索取后补录：{m}":
        "No joint table in the manual for this model; dispatch blocked. Ask the vendor for the table first: {m}",
    "手册未识别的机型，已禁止下发：{m}": "Unrecognized model in the manual; dispatch blocked: {m}",
    "手册 TABLE 2：I2 / U1 所有关节都支持；WA1 排除 lift、waistPitch；WA2 排除 lwaistYaw、waistPitch、kneePitch、anklePitch；I3 / 180 所有关节都不支持。":
        "Manual TABLE 2: I2 / U1 support all joints; WA1 excludes lift and waistPitch; WA2 excludes lwaistYaw, waistPitch, kneePitch, anklePitch; I3 / 180 support none.",
    "手册附录只给了 WA1 / WA2 / I2 三张编号表；U1 等机型没有编号表时禁止自动下发，绝不能拿别的机型编号顶替（WA2-LS 与 WA2 同表，按 WA2 下发）。":
        "The appendix only provides tables for WA1 / WA2 / I2. Models without a table (e.g. U1) are blocked; never substitute another model's IDs (WA2-LS shares WA2's table and uses it).",
    "✓ 已逐项确认，进入自动标零 →": "✓ All confirmed, go to auto zeroing →",
    "✓ 已逐项确认，进入限位测量 →": "✓ All confirmed, go to limit measurement →",

    # —— 步骤 3 自动标零 ——
    "🎯 自动标零": "🎯 Auto zeroing",
    "按《自动标零数据参考》：先运行 SDK（sudo ./run.sh -c），选好机型分组后下发 sdktools -m 6；命令尾部自动串上 sudo ./zeroing.py --save，测量与零位一次落盘。":
        "Per the Auto Zeroing Data Reference: run the SDK first (sudo ./run.sh -c), pick the model group and dispatch "
        "sdktools -m 6; the command automatically appends sudo ./zeroing.py --save so measurement and zeroing land in one go.",
    "sdktools -P 参数": "sdktools -P parameter",
    "文档正文用 -P 0；仅 WA2 + SDK 3.4.1 用 -P 2":
        "The reference uses -P 0; only WA2 with SDK 3.4.1 uses -P 2",
    "选择要标零的关节（按手册分组，编号 0 基）":
        "Select joints to zero (manual groups, 0-based IDs)",
    "🎯 开始自动标零": "🎯 Start auto zeroing",
    "✅ 验证一遍": "✅ Verify once",
    "🔧 手动标零": "🔧 Manual zeroing",

    # —— 步骤 3 限位测量（旧版，仅留译文兼容） ——
    "📐 关节限位测量": "📐 Joint limit measurement",
    "按手册先运行 SDK（sudo ./run.sh -c），再执行 sdktools -m 6；-j 参数必须来自本机型附录编号表。":
        "Run the SDK first (sudo ./run.sh -c), then sdktools -m 6; the -j IDs must come from this model's appendix table.",
    "当前机型": "Current model",
    "① 运行 SDK": "1. Run SDK",
    "按手册分组选择关节（编号 0 基）": "Select joints by manual groups (0-based IDs)",
    "左右臂": "Both arms",
    "脖子": "Neck",
    "腰和脖子": "Waist & neck",
    "左右腿": "Both legs",
    "全部": "All",
    "（当前机型无编号表，未提供分组）": "(No joint table for this model; groups unavailable)",
    "② 开始限位测量（-m 6）": "2. Start limit measurement (-m 6)",
    "③ 保存参数（sudo ./zeroing.py --save）": "3. Save params (sudo ./zeroing.py --save)",

    # —— 步骤 4 保存验证 ——
    "💾 保存与验证": "💾 Save & verify",
    "测量完成后保存参数；robotfull.yaml 中 URDF 限位与自动测量限位偏差不应大于 1 度。":
        "Save the params after measuring; in robotfull.yaml the URDF limits and measured limits must differ by no more than 1 degree.",
    "💾 保存参数（sudo ./zeroing.py --save）": "💾 Save params (sudo ./zeroing.py --save)",
    "📖 读取 robotfull.yaml 并按 1 度判据校验": "📖 Read robotfull.yaml and verify the 1-degree criterion",
    "🔄 同步参数到全局": "🔄 Sync params globally",
    "验证与重测（P32 / P34 / P35）": "Verification & re-measure (P32 / P34 / P35)",
    "对比 URDF 限位与自动测量限位，偏差不应大于 1 度。":
        "Compare URDF limits with measured limits; deviation must not exceed 1 degree.",
    "若部分关节存在较大误差，重新针对该关节进行范围测量；2 次测量仍不满足条件，认为该关节存在异常。":
        "Re-measure any joint with a large error; if two attempts still fail, treat the joint as abnormal.",
    "与 URDF 偏差较大时，可用 -P 0 -m 4 -j <编号> 手动掰关节到最大最小，查看终端实际输出的限位。":
        "For a large URDF deviation, use -P 0 -m 4 -j ID and move the joint by hand to both ends; read the printed limits in the terminal.",
    "手动检测关节编号": "Joint ID for manual probe",
    "🔧 手动检测关节范围（-P 0 -m 4）": "🔧 Manual joint range probe (-P 0 -m 4)",
    "常见问题排查（P58–P65）": "Troubleshooting (P58–P65)",
    "触发力矩超限保护：所有关节运行前必须不在最大/最小限位，特别是 Elbow 和 Knee。":
        "Torque-limit protection: no joint may start at its max/min limit, especially Elbow and Knee.",
    "iddp 通讯连不上 / sdktools 一直卡在连接界面：确认运行 SDK 时指定了 -c 参数（sudo ./run.sh -c）。":
        "iddp connection failure / sdktools stuck on the connect screen: make sure the SDK was started with -c (sudo ./run.sh -c).",
    "若仍连不上，关闭中间件：sudo systemctl stop zj_humanoid.service。":
        "If it still fails, stop the middleware: sudo systemctl stop zj_humanoid.service.",
    "检查 SDK 进程": "Check SDK process",
    "运行 SDK（-c）": "Run SDK (-c)",
    "关闭中间件": "Stop middleware",
    "✓ 已保存并同步，进入零位标定 →": "✓ Saved and synced, go to zero calibration →",

    # —— 步骤 5 零位标定 ——
    "🎯 关节零位标定": "🎯 Joint zero calibration",
    "按手册先运行 SDK，再按机型编号表执行 sdktools -m 5；碰外壳关节需在 YAML 中按 TABLE 8 配置 zeroSide。":
        "Run the SDK first, then sdktools -m 5 with this model's IDs; joints hitting the shell need zeroSide set in YAML per TABLE 8.",
    "标零前置条件（P39–P41）": "Zeroing prerequisites (P39–P41)",
    "确保设备已完成关节测量，即 YAML 中 zeroToMaxOffset / zeroToMinOffset 已保存正确范围。":
        "Make sure limit measurement is done, i.e. zeroToMaxOffset / zeroToMinOffset hold correct ranges in YAML.",
    "标零前确保关节运动范围内无障碍。": "Clear the range of motion before zeroing.",
    "WA1 的 ShoulderRoll、WA2 的 TorsoYaw / ShoulderPitch 运动会碰外壳：把关节放到合适位置，或采用单向标零（仅根据最大或最小限位计算零位），需修改 YAML 中的 zeroSide。":
        "WA1 ShoulderRoll and WA2 TorsoYaw / ShoulderPitch hit the shell: position the joints safely, or use one-way zeroing (from max or min limit only) by editing zeroSide in YAML.",
    "zeroSide 单向标零配置（TABLE 8）": "zeroSide one-way configuration (TABLE 8)",
    "机型 {m} 的单向标零配置（手册 TABLE 8）":
        "One-way zeroing plan for model {m} (manual TABLE 8)",
    "关节 / 应设 / 当前 / 说明": "Joint / Target / Current / Note",
    "碰外壳，单向标零": "Hits shell, one-way zeroing",
    "双向": "Two-way",
    "单正向": "Positive only",
    "单反向": "Negative only",
    "碰外壳：单向标零 zeroSide=": "Hits shell: one-way zeroing zeroSide=",
    "📖 读取当前 zeroSide": "📖 Read current zeroSide",
    "✏️ 按 TABLE 8 写入 zeroSide": "✏️ Write zeroSide per TABLE 8",
    "选择要标定的关节（与测量页相互独立）":
        "Select joints to calibrate (independent of the measurement page)",
    "② 开始零位标定（-m 5）": "2. Start zero calibration (-m 5)",
    "确认标零前置条件": "Confirm zeroing prerequisites",
    "手册 P39 要求先完成限位测量并保存 zeroToMaxOffset / zeroToMinOffset。本会话尚未记录测量完成。若机器人确实已测量过，可继续；否则请先回到步骤 3。是否继续？":
        "Manual P39 requires limit measurement to be done with zeroToMaxOffset / zeroToMinOffset saved. This session has no record of it. Continue only if the robot really was measured; otherwise go back to step 3. Continue?",

    # —— 步骤 6 结果验证 ——
    "✅ 标零结果验证": "✅ Zeroing result verification",
    "完成标零后 YAML 中 zeroOffset 会被修改（实际零位偏移量）；重启嵌入式后所有关节回零应回到指定零位，肉眼无明显偏差。":
        "Zeroing updates zeroOffset in YAML (the actual zero offset). After restarting the embedded service, all joints should return to their zero positions with no visible deviation.",
    "完成标零后 YAML 中 zeroOffset 会被修改（实际零位偏移量）；重启 SDK 后所有关节回零应回到指定零位，肉眼无明显偏差。":
        "Zeroing updates zeroOffset in YAML (the actual zero offset). After restarting the SDK, all joints should return to their zero positions with no visible deviation.",
    "验证标准（P50–P52）": "Verification criteria (P50–P52)",
    "YAML 中 zeroOffset 值会被修改，该值为实际零位偏移量。":
        "zeroOffset in YAML is updated; it is the actual zero offset.",
    "重启嵌入式（sudo systemctl restart sdk_autostart.service），服务重新加载 YAML，所有关节回零时应能回到指定零位。":
        "Restart the embedded service (sudo systemctl restart sdk_autostart.service) so it reloads the YAML; "
        "all joints should then return to their zero positions.",
    "重启 SDK（sudo ./run.sh -c），所有关节回零时应能回到指定零位。":
        "Restart the SDK (sudo ./run.sh -c); all joints should return to their zero positions.",
    "肉眼观察无明显偏差；最终判定以现场确认为准。":
        "No visible deviation by eye; final acceptance is on-site confirmation.",
    "💾 保存并同步标零参数（--save + robotfull2robot.py）":
        "💾 Save & sync zeroing params (--save + robotfull2robot.py)",
    "📖 读取 zeroOffset": "📖 Read zeroOffset",
    "🔄 重启嵌入式": "🔄 Restart embedded service",
    "🔄 重启 SDK（run.sh -c）": "🔄 Restart SDK (run.sh -c)",
    "确定要重启嵌入式服务吗？\n目标：小脑（sdk_autostart.service）\n与「常用工具 → 服务操作 → 重启嵌入式」是同一条命令，重启期间机器人会短暂失控。":
        "Restart the embedded service?\nTarget: PICO (sdk_autostart.service)\n"
        "This is the same command as Tools -> Service operations -> Restart embedded; "
        "the robot briefly loses control during the restart.",
    "已重启嵌入式并肉眼确认所有关节回零无偏差（手册 P52）":
        "Embedded service restarted; all joints visually confirmed back at zero with no visible deviation (manual P52)",
    # —— 第 101 章：P34 / P52 流程闭环 ——
    "机器人上报型号: {m}；{status}": "Robot-reported model: {m}; {status}",
    "已重启 SDK 并肉眼确认所有关节回零无偏差（手册 P52）":
        "SDK restarted; all joints visually confirmed back at zero with no visible deviation (manual P52)",
    "按手册 P34 连续 2 次超差判为异常的关节: {j}":
        "Joints judged abnormal after 2 consecutive out-of-tolerance checks (manual P34): {j}",
}

# 只补缺失词条，绝不覆盖已有译文（避免影响其它页面的既有口径）
for _k, _v in _EN_JOINTCALIB.items():
    _EN.setdefault(_k, _v)


# 第三批：日志片段（走 tr_runtime 的片段替换，长 key 优先）
_EN_LOG_FRAG = {
    # 这些是「拼接用的短词」：`f"{tr('标定结果')}: --"`，漏一个整行就会半中半英
    "标定结果": "Calibration result",
    "适用机型": "Applies to models",
    "执行": "Run",
    "大脑家目录": "ORIN home directory",
    "小脑家目录": "PICO home directory",
    "无法获取小脑家目录": "Cannot determine the PICO home directory",
    "使用默认值": "using the default value",
    "请求失败": "request failed",
    "执行失败": "execution failed",
    "连接失败": "connection failed",
    "正在执行": "running",
    "已完成": "done",
}

# ⚠️ 片段表**只补空缺，不覆盖**已有键。
#    第 89 章曾用 `_EN.update(_EN_LOG_FRAG)`，其中 "未连接": "not connected" 把基础表的
#    "未连接": "Offline" 顶掉了 —— 日志句子读着是顺了，界面上的状态灯却变成
#    「SSH(PICO): not connected」，chip 里塞一整个短语，回切中文也会因为快照记的是译名而错乱。
#    片段替换本来就只在「整串查不到」时才用，让它降级成兜底值即可。
for _frag_zh, _frag_en in _EN_LOG_FRAG.items():
    _EN.setdefault(_frag_zh, _frag_en)


# --------------------------------------------------------------------------
# 第 89 章：日志行整条翻译
#
# 日志是「运行时拼出来的」，但这些模板本身是稳定的字面量：把它们整条收进表，
# `tr_runtime()` 先整串命中，命中不了才退回片段替换 —— 比逐词拼英文准确得多。
# 只收「会出现在日志框里」的行；纯按钮/标签的文案在上面几批里。
# --------------------------------------------------------------------------
_EN_LOG89 = {
    "[附件]": "[attachment]",
    "写入完成": "Write completed",
    "调用完成": "Call completed",
    "远端诊断：": "Remote diagnosis:",
    "[步骤结果概览]": "[Step result overview]",
    "[自动数据校验]": "[Automatic data validation]",
    "（图片加载失败）": "(image failed to load)",
    "[OK] 回放完成": "[OK] Replay finished",
    "(.+?)\\s+失败": "(.+?)\\s+failed",
    "[OK] 命令已执行": "[OK] Command executed",
    "[OK] 已记录初始帧": "[OK] Initial frame recorded",
    "[ERR] 无数据可回放": "[ERR] No data to replay",
    "[ERR] 时间范围无效": "[ERR] Invalid time range",
    "[INFO] 已取消上传": "[INFO] Upload cancelled",
    "[INFO] 已取消下载": "[INFO] Download cancelled",
    "[INFO] 已取消导出": "[INFO] Export cancelled",
    "[INFO] 已继续回放": "[INFO] Replay resumed",
    "[INFO] 数据已清除": "[INFO] Data cleared",
    "[OK] 已回到录制起点": "[OK] Back to the recording start",
    "[OK] 已回到轨迹起点": "[OK] Back to the trajectory start",
    "[OK] 已解除上肢保护": "[OK] Upper-body protection released",
    "[OK] 已进入全身示教": "[OK] Entered whole-body teach mode",
    "[OK] 已退出全身示教": "[OK] Left whole-body teach mode",
    "[WARN] 已在采样中": "[WARN] Sampling is already running",
    "[ERR] 暂无数据可回放": "[ERR] No data available for replay",
    "[ERR] 暂无数据可导出": "[ERR] No data available for export",
    "[ERR] 请先选择升级包": "[ERR] Select an upgrade package first",
    "[INFO] 当前未在录制": "[INFO] Not recording now",
    "[OK] 已收敛到轨迹终点": "[OK] Settled at the trajectory end point",
    "[OK] 开始录制关节数据": "[OK] Started recording joint data",
    "[ERR] 关节数组格式无效": "[ERR] Invalid joint array format",
    "[ERR] 序列文件格式错误": "[ERR] Invalid sequence file format",
    "[ERR] 无法获取关节状态": "[ERR] Cannot read joint states",
    "[ERR] 无法解析关节状态": "[ERR] Cannot parse joint states",
    "[ERR] 请先选择图像话题": "[ERR] Select an image topic first",
    "[ERR] 轨迹时长格式错误": "[ERR] Invalid trajectory duration",
    "[INFO] 关节监控已停止": "[INFO] Joint monitor stopped",
    "[INFO] 等待操作...": "[INFO] Waiting for action...",
    "[OK] 六路话题频率已刷新": "[OK] Six-topic rates refreshed",
    "[OK] 已进入动作序列编辑": "[OK] Entered motion-sequence editing",
    "[WARN] 回放正在运行中": "[WARN] Replay is running",
    "[WARN] 已在示教模式中": "[WARN] Already in teach mode",
    "[WARN] 当前未在采样中": "[WARN] Not sampling now",
    "[WARN] 请输入查找内容": "[WARN] Enter something to search for",
    "[DONE] 动作序列执行结束": "[DONE] Motion sequence finished",
    "[ERR] 当前部位不支持记录": "[ERR] Recording is not supported for this part",
    "[INFO] 已取消中间件部署": "[INFO] Middleware deployment cancelled",
    "[INFO] 已取消文件夹上传": "[INFO] Folder upload cancelled",
    "[INFO] 已取消文件夹下载": "[INFO] Folder download cancelled",
    "[INFO] 本地日志目录为空": "[INFO] Local log directory is empty",
    "[INFO] 至少保留一个序列": "[INFO] Keep at least one sequence",
    "[OK] PDF 报告生成完成": "[OK] PDF report generated",
    "[INFO] 报告编码: {}": "[INFO] Report code: {}",
    "[OK] ServoJ回放完成": "[OK] ServoJ replay finished",
    "[OK] 暂停时已走到轨迹末尾": "[OK] Reached the end of the trajectory while paused",
    "[OK] 话题/服务列表已刷新": "[OK] Topic/service list refreshed",
    "[WARN] 初始预设不能删除": "[WARN] The default preset cannot be deleted",
    "[WARN] 请先选择一个预设": "[WARN] Select a preset first",
    "[ERR] 循环次数必须 > 0": "[ERR] Loop count must be > 0",
    "[ERR] 手指目标包含非数值项": "[ERR] Finger targets contain non-numeric values",
    "[ERR] 请先完成当前序列编辑": "[ERR] Finish editing the current sequence first",
    "[ERR] 请输入要打开的文件名": "[ERR] Enter the file name to open",
    "[ERR] 轨迹时长必须 > 0": "[ERR] Trajectory duration must be > 0",
    "[INFO] 刷新测试用例...": "[INFO] Refreshing test cases...",
    "[INFO] 已取消执行动作序列": "[INFO] Motion sequence execution cancelled",
    "[INFO] 已进入持续输出模式": "[INFO] Entered continuous output mode",
    "[INFO] 用户取消了报告保存": "[INFO] Report saving cancelled by user",
    "[OK] 已开始ServoJ采样": "[OK] ServoJ sampling started",
    "[WARN] X11 日志尾部：": "[WARN] Tail of the X11 log:",
    "[WARN] 当前正在录制或回放": "[WARN] Recording or replay is in progress",
    "[WARN] 请输入手指关节数组": "[WARN] Enter the finger joint array",
    " [INFO] 开始采集真机信息…": " [INFO] Reading live machine info...",
    "[ERR] SSH(小脑) 未连接": "[ERR] SSH (PICO) is not connected",
    "[ERR] 文件中没有可加载的序列": "[ERR] No loadable sequence in this file",
    "[ERR] 未能读取到手部关节状态": "[ERR] Could not read hand joint states",
    "[ERR] 请先连接SSH(小脑)": "[ERR] Connect SSH (PICO) first",
    "[INFO] 已取消重启中间件操作": "[INFO] Middleware restart cancelled",
    "[INFO] 已取消重启嵌入式操作": "[INFO] Embedded restart cancelled",
    "[INFO] 开始刷新六路话题频率": "[INFO] Refreshing the six topic rates",
    "[INFO] 当前没有连续采样任务": "[INFO] No continuous sampling task",
    "[INFO] 新工厂测试流程已重置": "[INFO] Factory test flow reset",
    "[OK] 关节测量与标零流程已完成": "[OK] Joint measurement and zeroing finished",
    "[OK] 关节监控已启动(ROS)": "[OK] Joint monitor started (ROS)",
    "[OK] 关节监控已启动(SSH)": "[OK] Joint monitor started (SSH)",
    "[OK] 已解除上肢保护(SSH)": "[OK] Upper-body protection released (SSH)",
    "[OK] 已订阅 TCP 话题: ": "[OK] Subscribed to TCP topic: ",
    "[WARN] 尚未打开任何远程文件": "[WARN] No remote file is open",
    "[WARN] 请先输入手指关节数组": "[WARN] Enter the finger joint array first",
    "[WARN] 请先选择一个日志文件": "[WARN] Select a log file first",
    "[ERROR] 无法获取日志文件路径": "[ERROR] Cannot resolve the log file path",
    "[ERR] 当前序列没有已记录的轨迹": "[ERR] This sequence has no recorded trajectory",
    "[ERR] 当前没有可导出的动作序列": "[ERR] No motion sequence to export",
    "[ERR] 请先连接 SSH(大脑)": "[ERR] Connect SSH (ORIN) first",
    "[ERR] 请先连接 SSH(小脑)": "[ERR] Connect SSH (PICO) first",
    "[INFO] ServoJ数据已清除": "[INFO] ServoJ data cleared",
    "[INFO] 视觉检测进行中，请稍候": "[INFO] Vision check running, please wait",
    "[INFO] 退出示教前自动停止采样": "[INFO] Sampling stops automatically when leaving teach mode",
    "[OK] ROSBridge 已断开": "[OK] ROSBridge disconnected",
    "[OK] ROSBridge 已连接": "[OK] ROSBridge connected",
    "[OK] 步骤6: 六维力检测已确认": "[OK] Step 6: 6-axis force check confirmed",
    "[一键重连] 完成：三条链路全部恢复": "[Reconnect] Done: all three links restored",
    "[步骤4 灵巧手测试 - 详细信息]": "[Step 4 Dexterous hand test - details]",
    "[步骤6 六维力检测 - 详细信息]": "[Step 6 6-axis force check - details]",
    "[DONE] 动作序列已按打断请求停止": "[DONE] Motion sequence stopped on request",
    "[ERR] ROSBridge 未连接": "[ERR] ROSBridge is not connected",
    "[ERR] 请先打开一个远程文件再保存": "[ERR] Open a remote file before saving",
    "[ERR] 请先添加并记录至少一组动作": "[ERR] Add and record at least one motion set first",
    "[INFO] 监控已启动，无需重复订阅": "[INFO] Monitor already running; no need to subscribe again",
    "[INFO] 相机话题正在刷新，请稍候": "[INFO] Camera topics are refreshing, please wait",
    "[OK] TCP 位姿/速度数据已就绪": "[OK] TCP pose/velocity data ready",
    "[OK] 大脑 SSH 仍在连接，跳过": "[OK] ORIN SSH still connecting, skipped",
    "[OK] 小脑 SSH 仍在连接，跳过": "[OK] PICO SSH still connecting, skipped",
    "[OK] 小脑 SSH 已连接（直连）": "[OK] PICO SSH connected (direct)",
    "[WARN] 传输进行中，无法清空记录": "[WARN] Transfer in progress; cannot clear records",
    "[WARN] 回放进行中，无法开始采样": "[WARN] Replay in progress; cannot start sampling",
    "[WARN] 当前没有可保存的远程文件": "[WARN] No remote file to save",
    "[WARN] 正在采样中，请先退出采样": "[WARN] Sampling is running; leave sampling first",
    "[断开连接] 已取消：还有未保存的修改": "[Disconnect] Cancelled: there are unsaved changes",
    "[步骤5 手指压力检测 - 详细信息]": "[Step 5 Finger pressure check - details]",
    "[步骤8 相机图像检测 - 详细信息]": "[Step 8 Camera image check - details]",
    "[步骤9 底盘移动测试 - 详细信息]": "[Step 9 Chassis movement test - details]",
    "[ERR] 原始样本不足，无法导出NPZ": "[ERR] Not enough raw samples to export NPZ",
    "[ERR] 请先连接 ROSBridge": "[ERR] Connect ROSBridge first",
    "[INFO] SSH(小脑) 当前未连接": "[INFO] SSH (PICO) is not connected",
    "[INFO] 动作序列未在执行，无需打断": "[INFO] No motion sequence running; nothing to interrupt",
    "[INFO] 已继续 ServoJ 回放": "[INFO] ServoJ replay resumed",
    "[INFO] 开始读取小脑中间件最新日志": "[INFO] Reading the latest PICO middleware log",
    "[INFO] 开始读取小脑嵌入式最新日志": "[INFO] Reading the latest PICO embedded log",
    "[INFO] 当前没有正在持续输出的话题": "[INFO] No topic is currently streaming",
    "[OK] 步骤7: 语音播报检测已确认": "[OK] Step 7: voice announce check confirmed",
    "[INFO] 步骤7：查找扬声器设备": "[INFO] Step 7: listing speaker devices",
    "[REQ] 扬声器服务: /zj_humanoid/audio/speaker/get_devices_list {}":
        "[REQ] Speaker service: /zj_humanoid/audio/speaker/get_devices_list {}",
    "[WARN] 步骤7：返回的设备列表为空": "[WARN] Step 7: the device list is empty",
    "[WARN] 请先「查找扬声器」后从下拉框选择，或直接输入设备名":
        "[WARN] Click '7) Find Speakers' and pick from the list, or type a device name",
    "[OK] 远程进程仍在运行，窗口应已出现": "[OK] Remote process is alive; the window should be visible",
    "[WARN] 当前正在回放，无法开始采样": "[WARN] Replay is running; cannot start sampling",
    "[一键重连] 上一次重连尚未结束，请稍候": "[Reconnect] The previous attempt is still running, please wait",
    "[步骤7 语音播报检测 - 详细信息]": "[Step 7 voice announce check - details]",
    "（暂无检测结果，请先点「检测全部相机」）":
        "(no result yet; click 'Detect all cameras' first)",
    "[ERR] 无初始帧，请先重新进入示教录制": "[ERR] No initial frame; re-enter teach recording first",
    "[INFO] 六路话题频率正在刷新，请稍候": "[INFO] Refreshing the six topic rates, please wait",
    "[INFO] 回放已结束（剩余轨迹未执行）": "[INFO] Replay ended (remaining trajectory not executed)",
    "[INFO] 开始生成 PDF 报告...": "[INFO] Generating the PDF report...",
    "[INFO] 本地日志目录不存在，跳过加载": "[INFO] Local log directory is missing; skipping load",
    "[OK] SSH/SFTP(大脑) 已连接": "[OK] SSH/SFTP (ORIN) connected",
    "[OK] SSH/SFTP(小脑) 已断开": "[OK] SSH/SFTP (PICO) disconnected",
    "[OK] SSH/SFTP(小脑) 已直连": "[OK] SSH/SFTP (PICO) connected directly",
    "[OK] SSH/SFTP(小脑) 已连接": "[OK] SSH/SFTP (PICO) connected",
    "[WARN] 回放进行中，请先结束本次回放": "[WARN] Replay in progress; end it first",
    "[断开连接] 已断开，正在返回登录页...": "[Disconnect] Disconnected; returning to the login page...",
    "[步骤1 系统软件模块检查 - 详细信息]": "[Step 1 System software module check - details]",
    "[ERR] MoveJ目标格式错误，应为数组": "[ERR] Invalid MoveJ target: expected an array",
    "[ERR] 存在未记录部位的轨迹，请重新记录":
        "[ERR] Some parts have unrecorded trajectories; record again",
    "[ERR] 手指目标格式错误，应为有效的数组":
        "[ERR] Invalid finger target: expected a valid array",
    "[ERR] 无法获取Pico SSH连接信息": "[ERR] Cannot obtain the PICO SSH connection info",
    "[INFO] ROSBridge 当前未连接": "[INFO] ROSBridge is not connected",
    "[INFO] 已清除上一轮录制数据，开始采样": "[INFO] Previous recording cleared; sampling started",
    "[OK] ROSBridge 仍在连接，跳过": "[OK] ROSBridge still connecting, skipped",
    "[OK] 上肢已复位，可直接再点「回放」重试":
        "[OK] Upper body reset; click 'Replay' to try again",
    "[OK] 小脑 SSH 已连接（经大脑跳转）": "[OK] PICO SSH connected (through ORIN)",
    "[WARN] 当前正在回放，请稍后再进入示教": "[WARN] Replay is running; enter teach mode later",
    "[步骤3 上肢MoveJ测试 - 详细信息]": "[Step 3 Upper-body MoveJ test - details]",
    "[ERR] 未连接到ROSBridge或SSH": "[ERR] Neither ROSBridge nor SSH is connected",
    "[ERR] 请先点击\"完成编辑\"再执行动作序列":
        "[ERR] Click 'Finish editing' before running the motion sequence",
    "[INFO] ROS 正在连接中，请勿重复点击": "[INFO] ROS is connecting; do not click again",
    "[INFO] SSH 正在连接中，请勿重复点击": "[INFO] SSH is connecting; do not click again",
    "[WARN] Pico上未找到.csv日志文件": "[WARN] No .csv log file found on PICO",
    "[WARN] 正在保存中，请稍候再打开其他文件": "[WARN] Saving; open another file in a moment",
    "[ERR] 大脑SSH未连接，位姿估计采样已停止":
        "[ERR] ORIN SSH is not connected; pose sampling stopped",
    "[ERR] 编辑中不能切换序列，请先\"完成编辑\"":
        "[ERR] Cannot switch sequences while editing; click 'Finish editing' first",
    "[ERR] 进入全身示教失败：示教模式服务未生效":
        "[ERR] Failed to enter whole-body teach mode: the service did not take effect",
    "[INFO] 已请求打断：当前动作执行完成后停止":
        "[INFO] Interrupt requested: stops after the current motion finishes",
    "[INFO] 已请求结束回放：当前这一段走完就停":
        "[INFO] End requested: stops after the current segment",
    "[INFO] 需要录制轨迹时，请点击「开始采样」":
        "[INFO] To record a trajectory, click 'Start sampling'",
    "[OK] SSH 远端回放完成（伺服模式已退出）":
        "[OK] Remote replay over SSH finished (servo mode exited)",
    "[WARN] ROS连接不可用，无法订阅关节状态":
        "[WARN] ROS is unavailable; cannot subscribe to joint states",
    " [ERR] 请先建立 SSH 连接（状态监控页）":
        " [ERR] Establish an SSH connection first (Status page)",
    "[ERR] 请先连接 SSH(小脑) 以获取状态。":
        "[ERR] Connect SSH (PICO) first to read the status.",
    "[INFO] 全量日志页已就绪，等待系统日志...":
        "[INFO] Full log page ready; waiting for system logs...",
    "[INFO] 正在返回登录页，请重新建立连接...":
        "[INFO] Returning to the login page; reconnect there...",
    "[WARN] 8 秒内未收到以下 TCP 数据: ":
        "[WARN] No TCP data received within 8 s: ",
    "[WARN] 已请求取消传输（当前文件传完后停止）":
        "[WARN] Cancellation requested (stops after the current file)",
    "[断开连接] 当前三条链路均未连接，直接返回登录页":
        "[Disconnect] No link is connected; returning to the login page",
    " [INFO] 开始检测 RealSense 相机…": " [INFO] Detecting RealSense cameras...",
    "[ERR] ServoJ回放需使用ROSBridge": "[ERR] ServoJ replay requires ROSBridge",
    "[ERR] 已勾选的目标均未连接 SSH，部署未执行":
        "[ERR] None of the selected targets has SSH; nothing deployed",
    "[ERR] 请至少勾选一个部署目标（大脑 / 小脑）":
        "[ERR] Select at least one deploy target (ORIN / PICO)",
    "[INFO] 动作序列正在执行中，请先打断或等待完成":
        "[INFO] Motion sequence running; interrupt it or wait for it to finish",
    "[INFO] 已请求结束回放：正在中断当前这段运动…":
        "[INFO] End requested: aborting the current segment...",
    "[INFO] 未选择保存目录，本次只打包并保留在远程":
        "[INFO] No save directory chosen; the bundle stays on the remote side",
    "[WARN] 已有传输任务在进行，请等待完成或先取消":
        "[WARN] A transfer is already running; wait or cancel it",
    "[INFO] SSH(大脑) 正在连接中，请勿重复点击":
        "[INFO] SSH (ORIN) is connecting; do not click again",
    "[INFO] 开始读取小脑 Ubuntu 系统最新日志":
        "[INFO] Reading the latest PICO Ubuntu system log",
    "[INFO] 未匹配到压缩包，尝试回退提取整个日志目录":
        "[INFO] No archive matched; falling back to extracting the whole log directory",
    "[ERR] 回放未开始: 前置检查未通过（见上面的指引）":
        "[ERR] Replay did not start: pre-checks failed (see the guidance above)",
    "[INFO] ServoJ 回放已结束（剩余样本未发布）":
        "[INFO] ServoJ replay finished (remaining samples were not published)",
    "[INFO] 还没有拉到话题清单，请先点「刷新相机话题」":
        "[INFO] The topic list is not loaded yet; click 'Refresh camera topics' first",
    " [WARN] 检测到的相机都已被其它位置占用，未自动填入":
        " [WARN] All detected cameras are already used elsewhere; none filled in",
    "[WARN] SSH(小脑)未连接，跳过嵌入式压缩日志匹配":
        "[WARN] SSH (PICO) is not connected; skipping the embedded log archive match",
    "[WARN] 未找到可用的中文字体，跳过 PDF 报告生成":
        "[WARN] No usable CJK font found; skipping PDF report generation",
    "[一键重连] [ERR] 无可用连接参数，请回到登录页连接":
        "[Reconnect] [ERR] No connection parameters; connect from the login page",
    "[断开连接] 「⟳ 一键重连」正在执行，请等它结束后再断开":
        "[Disconnect] 'Reconnect' is running; disconnect after it finishes",
    "[步骤2 Brainsense与中间件控制 - 详细信息]":
        "[Step 2 BrainSense and middleware control - details]",
    "[ERR] 消息里没有右手数据，未回填（避免把左手值当右手）":
        "[ERR] No right-hand data in the message; not filled (avoids using left values)",
    "[ERR] 消息里没有左手数据，未回填（避免把右手值当左手）":
        "[ERR] No left-hand data in the message; not filled (avoids using right values)",
    "[ERR] 请先在「手指目标」框输入关节数组，再记录手指姿态":
        "[ERR] Enter the joint array in 'Finger target' before recording the hand pose",
    "[ERR] 请先连接 ROSBridge 或 SSH(小脑)":
        "[ERR] Connect ROSBridge or SSH (PICO) first",
    "[INFO] 已继续回放（从停下的位置接着走，不重新回起点）":
        "[INFO] Replay resumed (continues from where it stopped, not from the start)",
    "[INFO] 窗口通常 3~8 秒内出现；期间请勿关闭本软件":
        "[INFO] The window usually appears within 3-8 s; do not close this app meanwhile",
    "[OK] 小脑 SSH 已连接（直连失败，已自动经大脑跳转）":
        "[OK] PICO SSH connected (direct failed; routed through ORIN)",
    "提示：点各相机右下角「自动检测」可把未占用的相机填入该位置。":
        "Tip: click 'Auto-detect' at the bottom-right of a camera to fill an unused camera in.",
    "[ERR] PlotJuggler未安装，请先执行「本机部署」":
        "[ERR] PlotJuggler is not installed; run 'Deploy locally' first",
    "[ERR] ServoJ SSH模式需要先连接 SSH(小脑)":
        "[ERR] ServoJ SSH mode requires an SSH (PICO) connection",
    "[INFO] ROSBridge未连接，使用SSH读取关节数据":
        "[INFO] ROSBridge is not connected; reading joint data over SSH",
    "[WARN] ROSBridge 未连接时，视觉监控仅支持单帧":
        "[WARN] Without ROSBridge, vision monitoring supports single frames only",
    "[WARN] 有效路径点不足 2 个，改用逐帧单点 movej":
        "[WARN] Fewer than 2 valid waypoints; falling back to per-frame single-point movej",
    "[ERR] ROSBridge未连接且SSH未连接，无法启动监控":
        "[ERR] Neither ROSBridge nor SSH is connected; monitoring cannot start",
    "[INFO] 已请求结束 ServoJ 回放（随后退出伺服模式）":
        "[INFO] ServoJ replay end requested (servo mode exits afterwards)",
    "[WARN] 未安装 reportlab，跳过 PDF 报告生成":
        "[WARN] reportlab is not installed; skipping PDF report generation",
    "[WARN] 未安装 reportlab，跳过 PDF 报告生成（本机 pip install reportlab Pillow 后重启即可）":
        "[WARN] reportlab is not installed; skipping PDF report generation "
        "(run `pip install reportlab Pillow` and restart)",
    "[WARN] 退出示教服务未生效，界面保持示教态，可再点一次退出":
        "[WARN] The exit-teach service did not take effect; still in teach mode, try again",
    "[一键重连] 开始，顺序：大脑 → 小脑 → ROSBridge":
        "[Reconnect] Started, order: ORIN → PICO → ROSBridge",
    "[ERR] Pico启动PlotJuggler仅支持Linux平台":
        "[ERR] Starting PlotJuggler on PICO is supported on Linux only",
    "[ERR] 未找到plotjuggler命令，请先执行「本机部署」":
        "[ERR] plotjuggler command not found; run 'Deploy locally' first",
    "[INFO] 未连接 SSH(大脑)，跳过应用层 jsonl 提取":
        "[INFO] SSH (ORIN) is not connected; skipping application-level jsonl extraction",
    "[INFO] 正在上传PlotJuggler安装包到Pico...":
        "[INFO] Uploading the PlotJuggler package to PICO...",
    "[ERR] ServoJ回放未开始: 前置检查未通过（见上面的指引）":
        "[ERR] ServoJ replay did not start: pre-checks failed (see the guidance above)",
    "[INFO] Step1: MoveJ 回到录制起点（t=3.0s）":
        "[INFO] Step 1: MoveJ back to the recording start (t=3.0s)",
    "[INFO] Pico PlotJuggler 已退出（用户关闭窗口）":
        "[INFO] PICO PlotJuggler exited (window closed by user)",
    "[INFO] ROSBridge 不可用，改用 SSH(小脑) 单帧抓图":
        "[INFO] ROSBridge unavailable; grabbing a single frame over SSH (PICO)",
    "[INFO] ROSBridge 未连接，改用 SSH(小脑) 执行命令":
        "[INFO] ROSBridge is not connected; running the command over SSH (PICO)",
    "[INFO] 回放中断，尝试把上肢复位到 Stopped（方便直接重试）":
        "[INFO] Replay interrupted; resetting the upper body to Stopped for a quick retry",
    "[WARN] 安装超时 (>180s)，请检查Pico网络或手动运行安装":
        "[WARN] Install timed out (>180s); check the PICO network or install manually",
    "[WARN] ROSBridge 与 SSH 均不可用，无法获取机器人状态":
        "[WARN] Neither ROSBridge nor SSH is available; cannot read the robot state",
    " [WARN] 未检测到 RealSense 相机（已如实提示，未编造数据）":
        " [WARN] No RealSense camera detected (reported as-is, no fabricated data)",
    "[ERR] Pico上未安装PlotJuggler，请先执行「Pico部署」":
        "[ERR] PlotJuggler is not installed on PICO; run 'Deploy to PICO' first",
    "[INFO] 已暂停：正在停住（整段连续回放无段边界，立即停止、位置保持）…":
        "[INFO] Paused: holding position (continuous replay has no segment boundary; "
        "stops immediately and holds)",
    "[INFO] 当前为SSH采样，已切换为小脑本地文件录制，退出采样后自动回传":
        "[INFO] Sampling over SSH; switching to local recording on PICO and uploading afterwards",
    "导出嵌入式.csv日志：从Pico的LogFile目录下载.csv文件到本地":
        "Export embedded .csv logs: download the .csv files from PICO's LogFile directory",
    "[ERR] MoveJ目标格式错误，应为有效的数组，例如: [0.0, 0.0]":
        "[ERR] Invalid MoveJ target: expected a valid array, e.g. [0.0, 0.0]",
    "[INFO] 小脑经大脑跳转连接：读取 Pico 各网卡地址，挑本机可达的那个…":
        "[INFO] PICO reached through ORIN: reading its NIC addresses and picking a reachable one...",
    "[INFO] 当前有 rostopic echo 正在输出，请先点击'停止输出'":
        "[INFO] rostopic echo is streaming; click 'Stop output' first",
    "[WARN] 当前未处于示教模式，采样将记录机器人当前运动（建议先进入全身示教）":
        "[WARN] Not in teach mode; sampling will record the current motion "
        "(entering whole-body teach mode first is recommended)",
    "[HINT] 应用日志目录为本工具内置固定值（main_window.LOG_AUDIT_APP_LOG_DIR）；现场路径不同时需修改该常量后重新出包":
        "[HINT] The application log directory is a built-in constant "
        "(main_window.LOG_AUDIT_APP_LOG_DIR); change it and rebuild if the on-site path differs",
    "[INFO] 正在Pico上执行PlotJuggler安装 (需要sudo)...":
        "[INFO] Installing PlotJuggler on PICO (requires sudo)...",
    "[INFO] 轨迹低通已关闭（NAVIAI_SERVOJ_SMOOTH_HZ=0）":
        "[INFO] Trajectory smoothing disabled (NAVIAI_SERVOJ_SMOOTH_HZ=0)",
    "[INFO] Pico PlotJuggler 已在运行（如需重启请先关掉那个窗口）":
        "[INFO] PICO PlotJuggler is already running (close that window to restart)",
    "[ERR] 手指目标格式错误，应为数组或 {\"left\":[],\"right\":[]}":
        "[ERR] Invalid finger target: expected an array or {\"left\":[],\"right\":[]}",
    "ubuntu_system.log / summary.txt，命中压缩包时一并下载）。":
        "ubuntu_system.log / summary.txt; downloaded together with the matching archive).",
    "[ERR] 小脑重启中间件失败: 未获取到小脑登录口令，无法执行 sudo；请重新连接一次":
        "[ERR] Failed to restart middleware on PICO: no login password available for "
        "sudo; reconnect once",
    "[ERR] 缺少sshpass，请安装: sudo apt install sshpass":
        "[ERR] sshpass is missing; install it: sudo apt install sshpass",
    "[ERR] ServoJ采样需要 ROSBridge 持续订阅，请先连接 ROSBridge":
        "[ERR] ServoJ sampling needs a persistent ROSBridge subscription; connect ROSBridge first",
    "[ERR] 当前会话没有 DISPLAY/WAYLAND_DISPLAY，无法接收远端GUI":
        "[ERR] This session has no DISPLAY/WAYLAND_DISPLAY; cannot show the remote GUI",
}

_EN.update(_EN_LOG89)

# 第四批：日志/报告里的短词、表格头与远端诊断行（补齐上一批的零头）
_EN_LOG89B = {
    "反馈": "Feedback",
    "期望": "Expected",
    "缺失": "Missing",
    "通过": "Passed",
    "四元数": "Quaternion",
    "无输出": "No output",
    "✅ 通过": "✅ Passed",
    "全部通过": "All passed",
    "其他字段": "Other fields",
    "加载方式": "Load mode",
    "动作序列": "Motion sequence",
    "执行确认": "Confirm execution",
    "新名称:": "New name:",
    "环境变量": "Environment variables",
    "连接档案": "Connection profile",
    "选择关节": "Select joints",
    "选择数据": "Select data",
    "⚠ 覆盖 ": "⚠ Overwrite ",
    "❌ 未执行": "❌ Not executed",
    "右臂位姿 ": "Right-arm pose ",
    "左臂位姿 ": "Left-arm pose ",
    "序列名称:": "Sequence name:",
    "测试项目:": "Test item:",
    "预设名称:": "Preset name:",
    "ROS节点名": "ROS node name",
    "位置 (m)": "Position (m)",
    "工厂测试报告": "Factory test report",
    "报告生成完毕": "Report generated",
    "步骤结果概览": "Step result overview",
    "系统与内核:": "System and kernel:",
    "自动数据校验": "Automatic data validation",
    "请输入节点名": "Enter the node name",
    "选择本地文件": "Select a local file",
    "  测试项目:": "  Test item:",
    "(无匹配日志)": "(no matching log)",
    "L4T 版本:": "L4T version:",
    "请选择加载方式": "Choose a load mode",
    "选择本地文件夹": "Select a local folder",
    "默认jsonl": "default jsonl",
    "（已通知小脑）": "(PICO notified)",
    "— 报告结束 —": "— End of report —",
    "全部 jsonl": "all jsonl",
    "姿态 (deg)": "Pose (deg)",
    "姿态 (rad)": "Pose (rad)",
    "手指压力最大值:": "Max finger pressure:",
    "选择本地保存目录": "Select a local save directory",
    "六维力偏差最大值:": "Max 6-axis force deviation:",
    "请选择控制轨迹来源": "Choose the control trajectory source",
    "选择需要绘图的关节": "Select the joints to plot",
    "(.+?)\\s+成功": "(.+?)\\s+succeeded",
    "(无中间件日志输出)": "(no middleware log output)",
    "(无嵌入式日志输出)": "(no embedded log output)",
    "发布频率: 10Hz": "Publish rate: 10Hz",
    "JetPack 版本:": "JetPack version:",
    "导出ServoJ NPZ": "Export ServoJ NPZ",
    "选择.csv文件保存目录": "Select a .csv save directory",
    "  右手各手指最大压力值:": "  Max pressure per right-hand finger:",
    "  左手各手指最大压力值:": "  Max pressure per left-hand finger:",
    "[INFO] 远端诊断:\n": "[INFO] Remote diagnosis:\n",
    "存在缺失数据，请复测相关项": "Missing data detected; re-test the affected items",
    "  --- 产品信息 ---": "  --- Product info ---",
    "  --- 开发环境 ---": "  --- Dev environment ---",
    "  --- 系统与内核 ---": "  --- System and kernel ---",
    "(无Ubuntu系统日志输出)": "(no Ubuntu system log output)",
    "  --- L4T 版本 ---": "  --- L4T version ---",
    "工厂测试输出日志: 见报告附件章节":
        "Factory test output: see the appendix section of the report",
    "选择 Middleware 升级包": "Select a Middleware package",
    "选择 sdktools tar 包": "Select the sdktools tar package",
    "相机: 未检测到 RealSense": "Camera: no RealSense detected",
    "选择日志保存目录（取消则保留在远程）":
        "Select a log save directory (cancelling keeps it remote)",
    "  --- JetPack 版本 ---": "  --- JetPack version ---",
    "控制话题: /jzhw/joy_ctrl": "Control topic: /jzhw/joy_ctrl",
    "选择本地 Humanode Demo 目录": "Select a local Humanode Demo directory",
    "字段（未匹配到 position/quaternion）": "Fields (no position/quaternion matched)",
    "[ERR] ServoJ示教/采样需要 ROSBridge 持续订阅，请先连接 ROSBridge":
        "[ERR] ServoJ teaching/sampling needs a persistent ROSBridge subscription; "
        "connect ROSBridge first",
    "[WARN] ROSBridge 未返回任何话题，改用 SSH(小脑) rostopic list":
        "[WARN] ROSBridge returned no topics; falling back to SSH (PICO) rostopic list",
    "[ERR] 请先连接 SSH(小脑)：无法在未连接时判断/启动 Pico 上的 PlotJuggler":
        "[ERR] Connect SSH (PICO) first: without it, PlotJuggler on PICO cannot be "
        "checked or started",
    "[INFO] 正在订阅 /zj_humanoid/upperlimb/joint_states ...":
        "[INFO] Subscribing to /zj_humanoid/upperlimb/joint_states ...",
    "[INFO] ROSBridge 未连接，改用 SSH(小脑) rostopic list 获取相机话题":
        "[INFO] ROSBridge is not connected; using SSH (PICO) rostopic list for camera topics",
    "消息既不是sensor_msgs/Image也不是sensor_msgs/CompressedImage":
        "The message is neither sensor_msgs/Image nor sensor_msgs/CompressedImage",
    "拆分失败步骤/关键字：分隔符与去重规则同 `_parse_log_audit_target_names`。":
        "Split failure steps/keywords: same separators and de-duplication rules as "
        "`_parse_log_audit_target_names`.",
    "[ERR] 本机缺少 xauth，X11 转发必然失败，请安装: sudo apt install xauth":
        "[ERR] xauth is missing locally, so X11 forwarding will always fail; "
        "install it: sudo apt install xauth",
    "ROS1/ROS2 两种写法归一：sensor_msgs/msg/Image → sensor_msgs/Image。":
        "ROS1/ROS2 spellings are normalized: sensor_msgs/msg/Image → sensor_msgs/Image.",
    "解码ROS相机消息，自动识别sensor_msgs/Image或sensor_msgs/CompressedImage":
        "Decode ROS camera messages, auto-detecting sensor_msgs/Image or "
        "sensor_msgs/CompressedImage",
    "结果会写入「保存目录」（日志包内含 application_events.jsonl / middleware.log / ":
        "Results are written to the save directory (the bundle contains "
        "application_events.jsonl / middleware.log / ",
}

_EN.update(_EN_LOG89B)

# 第五批：**带 `{}` 占位符的日志模板**（第 89 章）。
#
# ⚠️ 为什么不能只靠 tr_runtime 的片段替换：
#   片段替换是「逐词换」，`[OK] 大脑 SSH 已连接（nav01@10.0.0.2）` 会变成
#   `[OK] ORIN SSH Connected（nav01@10.0.0.2）` —— 括号还是全角中文括号，
#   句式也还是中文语序。整句模板才能给出自然的英文。
#
# 表在 core/i18n_log_templates.py（440+ 条）与 core/i18n_log_templates2.py（510+ 条），
# 这里只负责合并：没有 `{}` 的并入 _EN，有 `{}` 的进模板索引（惰性编译）。
try:
    from .i18n_log_templates import EN_LOG_TPL
    from .i18n_log_templates2 import EN_LOG_TPL2
except ImportError:                                    # 打包后按顶层模块加载
    from i18n_log_templates import EN_LOG_TPL
    from i18n_log_templates2 import EN_LOG_TPL2

EN_LOG_TPL.update(EN_LOG_TPL2)

for _tpl_zh, _tpl_en in EN_LOG_TPL.items():
    if "{}" not in _tpl_zh:
        _EN.setdefault(_tpl_zh, _tpl_en)



# --------------------------------------------------------------------------
# 运行期状态
# --------------------------------------------------------------------------
_current = None          # None = 还没加载过
_listeners = []          # 语言变化回调：cb(lang)
_NORM_INDEX = {}         # 空白归一化后的 key -> 译文（惰性建一次）


def _state_path() -> str:
    return os.path.join(user_state_dir(), STATE_FILENAME)


def normalize(code) -> str:
    """把任意输入归一为 "zh"/"en"；不认识的一律回到默认中文。"""
    c = str(code or "").strip().lower()
    if c in ("en", "en_us", "en-us", "english", "英文"):
        return LANG_EN
    if c in ("zh", "zh_cn", "zh-cn", "chinese", "中文"):
        return LANG_ZH
    return DEFAULT_LANG


def load_saved_lang() -> str:
    """读持久化的语言；环境变量优先。任何异常都安静回落中文。"""
    env = (os.environ.get(ENV_OVERRIDE) or "").strip()
    if env:
        return normalize(env)
    try:
        with open(_state_path(), "r", encoding="utf-8") as fh:
            return normalize(fh.read())
    except Exception:
        return DEFAULT_LANG


def save_lang(code: str) -> bool:
    """把语言写盘（失败只返回 False，绝不抛）。"""
    text = normalize(code)
    try:
        path = _state_path()
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(text)
        return True
    except Exception:
        return False


def ensure_loaded() -> str:
    """惰性加载一次（模块导入时不碰磁盘，便于测试控制）。"""
    global _current
    if _current is None:
        _current = load_saved_lang()
    return _current


def current_lang() -> str:
    return ensure_loaded()


def current_lang_label() -> str:
    """当前语言自己的名字，用于按钮文字。"""
    return LANG_LABELS.get(current_lang(), LANG_LABELS[DEFAULT_LANG])


def other_lang_label() -> str:
    """**另一种**语言的名字 —— 语言切换按钮要显示「点一下会切到哪」。

    ⚠️ 按钮写「当前语言」是个典型迷路点（第 97 章用户反馈）：
    中文界面下按钮写着「中文」，用户根本不知道点它是切英文；
    反过来英文界面写着「English」，等于告诉用户「已经是英文了」。
    所以统一按「目标语言」显示：中文界面 → English，英文界面 → 中文。
    """
    target = LANG_EN if current_lang() == LANG_ZH else LANG_ZH
    return LANG_LABELS.get(target, LANG_LABELS[LANG_EN])


def add_listener(cb) -> None:
    """注册语言变化回调。重复注册会被忽略。"""
    if callable(cb) and cb not in _listeners:
        _listeners.append(cb)


def remove_listener(cb) -> None:
    try:
        _listeners.remove(cb)
    except ValueError:
        pass


def _notify(lang: str) -> None:
    for cb in list(_listeners):
        try:
            cb(lang)
        except Exception:
            # 单个监听者出错不能影响其它界面刷新
            pass


def set_lang(code, persist: bool = True, notify: bool = True) -> str:
    """切换语言并通知监听者，返回归一后的语言代码。"""
    global _current
    lang = normalize(code)
    changed = (_current != lang)
    _current = lang
    if persist:
        save_lang(lang)
    if notify and changed:
        _notify(lang)
    return lang


def toggle_lang() -> str:
    """中文 ↔ English。"""
    return set_lang(LANG_EN if current_lang() == LANG_ZH else LANG_ZH)


def is_en() -> bool:
    return current_lang() == LANG_EN


def tr(text, **kwargs) -> str:
    """把中文原文翻译成当前语言。查不到就原样返回（中文）。

    kwargs 非空时按 `{}` 占位做 format，失败则返回原文，避免 KeyError 冒到槽函数。
    """
    src = text
    if current_lang() == LANG_EN:
        # 两侧都归一化空白，避免源码里换行缩进与表里的写法差一个空格就查不到
        out = _EN.get(src)
        if out is None:
            out = _lookup_loose(src)
        if out is not None:
            src = out
    if kwargs:
        try:
            return src.format(**kwargs)
        except Exception:
            return src
    return src


def _lookup_loose(src: str):
    """按「压缩空白后等价」再查一遍，容忍多行字符串的缩进差异。

    建一次性索引后是 O(1)；此前是每条遍历整张表，整窗口刷新时要跑上千次。
    """
    if not _NORM_INDEX:
        for k, v in _EN.items():
            _NORM_INDEX["".join(str(k).split())] = v
    return _NORM_INDEX.get("".join(str(src).split()))


def translation_table() -> dict:
    """只读副本，供测试核对（不要在此修改）。"""
    return dict(_EN)


def missing_translations(samples) -> list:
    """返回 samples 中当前没有英文译文的条目（测试与巡检用）。"""
    out = []
    for s in samples:
        if s not in _EN and _lookup_loose(s) is None:
            out.append(s)
    return out


# --------------------------------------------------------------------------
# 控件树就地翻译（第 82 章）
#
# 主界面 30 个页面、几千个控件，逐个手写 tr() 不现实。改成：切语言时遍历一次
# 控件树，凡是「文本只是给人看的」控件（标签 / 按钮 / 勾选框 / 分组框 / 输入框
# 占位 / 页签标题 / tooltip）都用查表方式就地改写。
#
# 三条安全边界（都是踩过才知道的）：
#   1. **组合框（QComboBox）条目绝不改** —— 业务代码拿 currentText() 当数据用
#      （机型 WA1/WA2、部位 左臂/右臂、相机话题名），一翻就查不到表、直接跑错分支。
#   2. 表格单元格与文本编辑框内容不动 —— 那是运行数据，不是界面文案。
#   3. 必须记住「原文」而不是反查英文 —— 否则英文态下再切回中文，原文已经丢了。
#      同时保留「上次写进去的译文」：程序若自己改过文本（例如状态变化），
#      当前值与译文不一致，就把当前值当成新的原文，避免把动态值渲染成旧文案。
# --------------------------------------------------------------------------

_WIDGET_SNAPSHOTS = weakref.WeakKeyDictionary()


def _tr_apply(widget, slot, getter, setter, store) -> int:
    """改写单个文本槽位；返回 1 表示真的改了。任何 Qt 异常都安静跳过。"""
    try:
        cur = getter()
    except RuntimeError:          # 控件已被销毁
        return 0
    if not cur:
        return 0
    rec = store.get(widget)
    if rec is None:
        rec = {}
        store[widget] = rec
    pair = rec.get(slot)
    orig = cur
    # 控件自己写文本时可以用 `i18n_orig` 记住中文原文：整树刷新时别把译文当原文，
    # 否则从英文切回中文会「回不去」（动态状态 / 运行时卡片都会踩）。
    prop = None
    try:
        prop = widget.property("i18n_orig")
    except RuntimeError:
        pass
    if isinstance(prop, str) and prop:
        orig = prop
    if pair is not None:
        orig, rendered = pair
        if cur != rendered:
            # 程序自己改过 → 当前值就是新的原文（没显式留原文时）
            orig = cur
    if isinstance(prop, str) and prop:
        orig = prop          # 显式留的原文优先级最高
    new = tr(orig)
    if len(orig) > 3:
        # 整条查表可能只翻掉一小段（旧 key 和新源码差几个字）：只要还剩中文，
        # 就用片段替换再补一遍，取「剩余中文更少」的那个结果。
        import re as _re
        _cjk = lambda s: len(_re.findall(r"[\u4e00-\u9fff]", str(s)))
        if _cjk(new):
            alt = tr_runtime(orig)
            if _cjk(alt) < _cjk(new):
                new = alt
    if new != cur:
        try:
            setter(new)
        except RuntimeError:
            return 0
        rec[slot] = (orig, new)
        return 1
    rec[slot] = (orig, cur)
    return 0


def retranslate_tree(root, store=None, include_tooltips: bool = True,
                     combo_store=None, translate_combos: bool = True) -> int:
    """把 `root` 及其所有子控件的界面文案按当前语言就地刷新，返回改动条数。

    不重建任何控件，因此不会断开连接、不会丢信号。

    `translate_combos=False` 用于**新 UI 主窗口**：那边的页面直接拿
    `currentText()` 当业务判据（机型、部位、话题名），没有统一的 `combo_value()`
    取值层，翻条目会选错分支；只翻标签 / 按钮 / 表头即可。
    """
    try:
        from PyQt6.QtWidgets import (
            QWidget, QLabel, QAbstractButton, QGroupBox, QLineEdit,
            QTabWidget, QComboBox,
        )
    except Exception:             # 非 GUI 环境（纯逻辑测试）
        return 0
    if store is None:
        store = _WIDGET_SNAPSHOTS
    try:
        widgets = [root] + list(root.findChildren(QWidget))
    except RuntimeError:
        return 0
    changed = 0
    for w in widgets:
        try:
            # ⓪ `i18n_keep` = 刻意保持原样的控件（脚本命令体、命令预览）。
            #    这些文本会被复制到终端执行，翻掉就改坏了；巡检工具也据此跳过。
            if w.property("i18n_keep"):
                continue
            # ① 组合框：条目文本翻译，原文进快照，业务侧改用 combo_value() 取值
            if isinstance(w, QComboBox):
                if translate_combos:
                    changed += retranslate_combo(w, combo_store)
                # 组合框的 tooltip 也要翻：`continue` 会把下面的 tip 分支一起跳过
                if include_tooltips:
                    changed += _tr_apply(w, "tip", w.toolTip, w.setToolTip, store)
                continue
            if isinstance(w, QTabWidget):
                for i in range(w.count()):
                    changed += _tr_apply(
                        w, ("tab", i),
                        (lambda k: (lambda: w.tabText(k)))(i),
                        (lambda k: (lambda t: w.setTabText(k, t)))(i),
                        store)
                continue
            if isinstance(w, QLineEdit):
                changed += _tr_apply(w, "ph", w.placeholderText,
                                     w.setPlaceholderText, store)
            elif isinstance(w, QLabel) or isinstance(w, QAbstractButton):
                changed += _tr_apply(w, "text", w.text, w.setText, store)
            elif isinstance(w, QGroupBox):
                changed += _tr_apply(w, "title", w.title, w.setTitle, store)
            else:
                # ③ 表格表头 / 列表条目：第 89 章补（此前整类漏翻，
                #    「文件传输」的表头、标定页的步骤列表就是这些）
                changed += _retranslate_headers(w, store)
            # ② 表格 / 文本编辑框的**单元格内容**一律不碰（运行数据）
            if include_tooltips:
                changed += _tr_apply(w, "tip", w.toolTip, w.setToolTip, store)
        except RuntimeError:
            continue
    return changed


# --------------------------------------------------------------------------
# 第 89 章：下拉框 / 表头 / 列表条目，以及「运行时拼接文本」
#
# 第 82 章为什么把 QComboBox 整只跳过：业务代码拿 `currentText()` 当数据用
# （机型 WA1、部位 左臂、传输目标 小脑…），一翻就查不到分支。
# 现在要显式翻译条目，就必须同时给出「取原始值」的入口 —— `combo_value()`。
# 原文存在**控件快照**里而不是 itemData(UserRole)：UserRole 已经被列表/树
# 拿去存业务数据了（日志文件路径、远端文件条目），抢用会互相踩。
# --------------------------------------------------------------------------

_COMBO_SNAP = weakref.WeakKeyDictionary()


def retranslate_combo(combo, store=None) -> int:
    """就地翻译下拉框条目的显示文本，返回改动条数（幂等，可反复调）。"""
    store = _COMBO_SNAP if store is None else store
    try:
        n = combo.count()
    except RuntimeError:
        return 0
    try:
        rec = store[combo]
    except KeyError:
        rec = {}
        try:
            store[combo] = rec
        except TypeError:
            return 0
    changed = 0
    for i in range(n):
        try:
            cur = combo.itemText(i)
        except RuntimeError:
            return changed
        pair = rec.get(i)
        orig = cur
        if pair is not None:
            prev_orig, rendered = pair
            # 条目文本被程序自己换过（重新填充列表）→ 当前值就是新原文
            orig = cur if cur != rendered else prev_orig
        new = tr(orig)
        rec[i] = (orig, new)
        if new != cur:
            try:
                combo.setItemText(i, new)
            except RuntimeError:
                return changed
            changed += 1
    return changed


def combo_value(combo, index=None) -> str:
    """取下拉框的**原始中文值**（业务判据用这个，别用 `currentText()`）。

    英文界面下 `currentText()` 是译文，拿去做 `== "左臂"` 之类的比较必然落空；
    这里回查快照里的原文。用户手输的可编辑组合框照原样返回输入内容。

    ⚠️ 对「非 QComboBox 的鸭子类型对象」必须退化成 `currentText()`，不能抛异常：
    调用方普遍写成 `try: v = combo_value(cb) except Exception: v = ""`，
    一旦这里抛 `AttributeError`，异常会被吞成空串，业务侧再回落默认值 ——
    「选哪个部位都跑左臂」这类历史缺陷就是这么复发的（第 89 章回归现场）。
    """
    try:
        cur = combo.currentText()
    except RuntimeError:
        return ""
    except AttributeError:
        return ""
    try:
        idx = combo.currentIndex() if index is None else index
    except (RuntimeError, AttributeError, TypeError):
        idx = index
    if idx is None:
        return cur
    try:
        rec = _COMBO_SNAP.get(combo) or {}
    except TypeError:
        # 不支持弱引用的鸭子类型对象：没有快照可言，直接给当前文本
        return cur
    pair = rec.get(idx)
    if pair:
        orig, rendered = pair
        # 指定下标：直接给该条目的原文；未指定时只在「显示值确实是译文」才回原文，
        # 否则用户手输/程序改过的文本会被错误地换回旧条目。
        if index is not None or cur == rendered:
            return orig
    return cur


def _retranslate_headers(w, store) -> int:
    """表格表头（横/纵）与列表条目。单元格内容仍然不碰。"""
    try:
        from PyQt6.QtWidgets import QTableWidget, QListWidget
    except Exception:
        return 0
    changed = 0
    if isinstance(w, QTableWidget):
        for c in range(w.columnCount()):
            it = w.horizontalHeaderItem(c)
            if it is None:
                continue
            changed += _tr_apply(w, ("hhead", c), it.text, it.setText, store)
        for r in range(w.rowCount()):
            it = w.verticalHeaderItem(r)
            if it is None:
                continue
            changed += _tr_apply(w, ("vhead", r), it.text, it.setText, store)
    elif isinstance(w, QListWidget):
        for i in range(w.count()):
            item = w.item(i)
            if item is None:
                continue
            changed += _tr_apply(
                w, ("litem", i), item.text, item.setText, store)
    return changed


_CJK_RE = None
_PHRASES = []            # [(中文片段, English)]，按长度降序，供 tr_runtime 用
_PHRASES_BUILT = [False]

# 运行时拼出来的文案（"0 帧 · 占用 0 B" / "本机 · 172.16.11.168"）整条不可能收录，
# 这里放**带上下文的短语**：短词前面留空格或用 2~4 字词，避免 "运行" 被 "行" 切成
# "运lines"。只在整条查表失败后按长度降序替换，不会影响已收录的静态文案。
_EN_FRAG = {
    "小脑": "PICO", "大脑": "ORIN", "左臂": "Left arm", "右臂": "Right arm",
    "颈部": "Neck", "腰部": "Waist", "双手": "Both hands", "全身": "Whole body",
    "最近一次": "Last", "最近一帧": "Last frame", "最后更新": "Last update",
    "未连接": "Offline", "未读取": "Not loaded", "左右臂": "Both arms",
    "安全保护:": "Safety:", "待检测": "Not checked", "每手": "per hand",
    "动作序列": "Motion sequence", "版本信息": "Version Info",
    "上电脚本": "power-on script", "路径说明": "Path notes",
    "失败特征": "Failure signature", "退出码": "Exit code",
    "文件名不符": "filename mismatch", "按机型改名": "rename by model",
    "个来源": " sources", " 个": " ", " 步": " steps", "运行中": "Running",
    "失败": "Failed", "适用": "Applicable to", "闭合": "closed",
    "每行": "Per row", "读取按": "Reading rounds", "四舍五入": "rounded",
    "逐格微调": "fine-tune cell by cell", "双臂": "Both arms",
    "脖子": "Neck", "升降": "Lift", "右手": "Right hand", "左手": "Left hand",
    "支持最多": "supports up to", "原始": "raw", "小数": "decimals",
    "不丢": "no missing", "灵巧手": "Dexterous hand", "解压：": "Extract: ",
    "替换：": "Replace: ", "选择Force Calibration软件包": "Select the Force Calibration package",
    "连上后点": "then click", "执行结果": "execution result",
    "写出": "write", "写入": "write", "建议": "recommended",
    "远程计算机": "Remote computer", "关节监听": "Joint listener",
    "真机枚举输出": "On-robot enumeration", "只读预览": "read-only preview",
    "双击直接载入": "double-click to load", "共用时间轴": "shared time axis",
    "鼠标拖拽移动": "drag to pan", "无丢帧": "no dropped frames",
    "未被占用": "unoccupied", "本次运行": "this run", "本次会话": "Current session",
    "尚未执行": "Not run yet", "软件安装": "Software Install",
    "作业前检查": "Pre-job Check", "自动标零": "Auto Zero",
    "结果验证": "Result Verify", "六维力": "6-axis force", "中间件控制": "Middleware Control",
    "选择软件包": "Select package", "文件有效": "Valid", "等待中": "Waiting",
    "实时追加": "appended live", "未开始": "not started", "自动检测": "Auto detect",
    "个任务": " tasks", "个脚本": " scripts", "个包": " packages", "共 ": "total ",
    " 个包": " packages", " 个任务": " tasks", " 个脚本": " scripts",
    "个位置": " positions", "条通道": " channels", "双击": "Double-click",
    "目标": "Target", "本机": "Local", "目录 ": "Folder ",
    "SDK 进程:": "SDK process:", "命令状态:": "Command status:",
    "嵌入式:": "Embedded:", "标定执行:": "Calibration:",
    "当前部件:": "Current part:", "小脑链接:": "PICO link:",
    "PICO（小脑）:": "PICO:", "话题坐标系:": "Topic frame:",
    "基底坐标系:": "Base frame:", "文件名": "File", "容差": "Tolerance",
    "已完成": "Done", "已选": "Selected", "已存": "Saved", "空闲": "Idle",
    "未知": "Unknown", "预计": "Est.", "参数": "Params", "采样": "Sample",
    "丢帧": "Dropped", "坐标系": "frame", "字段": "fields", "累计": "total",
    "占用": "used", "排队": "Queued", "验证": "Verify", "只读": "Read only",
    "实时": "Live", "时长": "Duration", "来源": "sources", "任务": "tasks",
    "脚本": "scripts", "步骤": "Step", "关节": "joints", "验证": "Verify",
    " 行": " lines", " 帧": " frames", " 路": " ch", " 张": " images",
    " 段": " segments", " 秒": " s", " 次": " times", " 起": " start",
}


def _phrases():
    """从主表里派生「可做片段替换」的条目：纯 CJK 且长度 ≥ 4（短词误伤太大）。"""
    global _CJK_RE
    if _PHRASES_BUILT[0]:
        return _PHRASES
    import re as _re
    _CJK_RE = _re.compile(r"[\u4e00-\u9fff]")
    pairs = []
    for k, v in _EN.items():
        if not isinstance(k, str) or not isinstance(v, str):
            continue
        if len(k) < 4 or not _CJK_RE.search(k):
            continue
        if "{" in k or "}" in k:      # 带占位符的模板不适合直接 substring 替换
            continue
        if v == k:
            continue
        pairs.append((k, v))
    # 短语境片段（含空格的计数单位、设备名等）单独补进来
    pairs.extend((k, v) for k, v in _EN_FRAG.items() if v != k)
    pairs.sort(key=lambda x: -len(x[0]))
    _PHRASES.extend(pairs)
    _PHRASES_BUILT[0] = True
    return _PHRASES


def tr_runtime(text):
    """翻译**运行时拼出来的文本**：日志行、脚本命令体这类带变量的长串。

    四级匹配，从严到宽：
      1. `_EN` 整串相等  —— 静态文案；
      2. `_lookup_loose()` 空白归一后相等 —— 源码里换行拼接、运行时成了单行；
      3. **模板匹配**（`[OK] 大脑 SSH 已连接（{}@{}）`）—— 带变量的日志行；
      4. 中文片段替换 —— 兜底，处理第 3 级没覆盖到的零散中文。

    中文模式下原样返回（零行为变化）。
    """
    if not is_en():
        return text
    if text is None:
        return text
    s = str(text)
    if not s:
        return s
    if _CJK_RE is None:
        import re as _re
        globals()["_CJK_RE"] = _re.compile(r"[\u4e00-\u9fff]")
    if not _CJK_RE.search(s):
        return s
    hit = _EN.get(s)
    if hit is not None:
        return hit
    hit = _lookup_loose(s)
    if hit is not None:
        return hit
    hit = _tr_template_text(s)
    # 模板只在「整条译干净」时才采用：日志模板里有 `步骤 {} · {}` 这类泛化条目，
    # 套到界面标题上会只翻一半（"步骤 8 · 相机 image"），后面的片段替换再也对不回来。
    if hit is not None and not _CJK_RE.search(hit):
        s = hit
    for zh, en in _phrases():
        if zh in s:
            s = s.replace(zh, en)
    return s


# ---------------------------------------------------------------------------
# 日志模板匹配（第 89 章）
# ---------------------------------------------------------------------------
_TPL_INDEX = []          # [(原文前缀, 归一化前缀, 正则, 英文模板)]
_TPL_BUILT = [False]


def _norm_ws(x):
    import re as _re
    return _re.sub(r"\s+", " ", x)


def _tpl_index():
    """把 `{}` 编译成 `(.+?)`；空白段编译成 `\\s+`（容忍运行时多/少空格与换行）。"""
    if _TPL_BUILT[0]:
        return _TPL_INDEX
    import re as _re
    for zh, en in EN_LOG_TPL.items():
        if "{}" not in zh:
            continue
        prefix = zh.split("{}", 1)[0]
        parts = []
        i, n = 0, len(zh)
        while i < n:
            if zh.startswith("{}", i):
                parts.append("(.+?)")
                i += 2
                continue
            ch = zh[i]
            if ch.isspace():
                j = i
                while j < n and zh[j].isspace():
                    j += 1
                parts.append(r"\s+")
                i = j
                continue
            parts.append(_re.escape(ch))
            i += 1
        try:
            rx = _re.compile("^" + "".join(parts) + "$", _re.S)
        except _re.error:
            continue          # 写坏的模板跳过，不影响其余
        # 具体度 = **字面量**字符数（不含 `{}` 那两个字符）。
        # 只看总长会踩坑：`[ERR] {} 重启中间件失败: {}`（20 字）比
        # `[ERR] 小脑重启中间件失败: {}`（19 字）更长，于是泛化模板抢先命中，
        # 把「小脑」当成变量吞进捕获组，输出还是 `[ERR] 小脑 failed to restart middleware`。
        # 按字面量排序，写死更多中文的那条自然更具体、优先命中。
        literal = len(zh) - 2 * zh.count("{}")
        _TPL_INDEX.append((prefix, _norm_ws(prefix), rx, en, len(zh), literal))
    # ⚠️ 按**字面量**长度降序（具体 → 泛化），同分再按整条长度：
    #    `[OK] 已停止上肢（{}）{}` 与 `[OK] 已停止上肢（{}），命令状态: {}` 前缀相同，
    #    前者会用 `(.+?)` 把「，命令状态: Stopped」整个吞掉并匹配成功，
    #    于是长句永远走不到自己的译文，翻出来是半中半英。
    _TPL_INDEX.sort(key=lambda x: (-x[5], -x[4]))
    _TPL_BUILT[0] = True
    return _TPL_INDEX


def _fill_template(en, groups):
    """按顺序把捕获值填回译文；占位符数量对不上就返回 None（宁可不翻，也不错位）。"""
    if en.count("{}") != len(groups):
        return None
    out, idx = [], 0
    for g in groups:
        k = en.find("{}", idx)
        out.append(en[idx:k])
        out.append(g)
        idx = k + 2
    out.append(en[idx:])
    return "".join(out)


def _tr_template_text(s):
    """整句模板匹配。返回 None 表示没有可用模板（调用方继续走片段替换）。"""
    idx = _tpl_index()
    if not idx:
        return None
    sn = None
    for prefix, cprefix, rx, en, _ln, _lit in idx:
        if prefix:
            if s.startswith(prefix):
                pass
            else:
                # 运行时若把多行/多空格压成单行，直接 startswith 会漏；
                # 用空白归一后的前缀再判一次（只在需要时算，避免每次都做正则）
                if sn is None:
                    sn = _norm_ws(s)
                if not sn.startswith(cprefix):
                    continue
        m = rx.match(s)
        if m is None and sn is not None:
            m = rx.match(sn)
        if m is None:
            continue
        val = _fill_template(en, m.groups())
        if val is not None:
            return val
    return None



# --------------------------------------------------------------------------
# 新 UI 各页巡检补漏（2026-12-02）：由 _design/check_i18n_pages.py 扫出仍为中文
# 的可见文案后逐条核对；运行时拼出来的数字 / 路径不写死在这里，交给 tr_runtime()
# 的短语文案替换。命令体（贴到终端执行的内容）刻意不翻。
# --------------------------------------------------------------------------
_EN_NEWUI = {
    "重新读取": "Reload",
    "服务操作 · 小脑": "Service Actions · PICO",
    "外设检测结果": "Peripheral Check Result",
    "检查外设": "Check Peripherals",
    "界面": "UI",
    "导出日志": "Export Log",
    "日志流": "Log Stream",
    "定位最新": "Jump to Latest",
    "本地计算机": "Local Computer",
    "历史": "History",
    "+ 新建文件夹": "+ New Folder",
    "名称": "Name",
    "类型": "Type",
    "权限": "Permission",
    "修改时间": "Modified",
    "传输队列": "Transfer Queue",
    "本次汇总": "Summary",
    "— 起": "— Start",
    "成功": "Success",
    "失败": "Failed",
    "排队": "Queued",
    "用时": "Duration",
    "传输设置": "Transfer Settings",
    "小脑走大脑的跳转通道，本机直达地址由小脑自报，不用手填。": "PICO uses ORIN as a jump host; the local direct address is reported by PICO itself — no manual entry needed.",
    "文件夹按文件逐个入队，单个文件失败不中断整个队列。": "Folders are queued file by file; one failed file does not abort the queue.",
    "取消只停后续任务，已传完的文件保留在远端。": "Cancel stops only pending tasks; already transferred files stay on the remote.",
    "选择包": "Select Package",
    "当前版本": "Current Version",
    "目标版本": "Target Version",
    "包名中未识别到 vX.Y.Z，无法判断是否跨越 1.4.0":
        "No vX.Y.Z found in the package name; cannot determine whether it crosses 1.4.0",
    "跨版本升级提醒": "Cross-Version Upgrade Notice",
    "我已了解": "I Understand",
    "本次跨越 1.4.0 分界线，请按刚才提醒同步修改配置文件。":
        "This upgrade crosses the 1.4.0 boundary. Update the configuration files as reminded above.",
    "跨 1.4.0 升级或降级需同步修改配置文件（操作时会再次提醒）":
        "Upgrading or downgrading across 1.4.0 requires configuration changes (you will be reminded again).",
    "本次升级跨越 1.4.0 分界线：v1.3.x（旧版）→ v1.4.0 及以上（新版）。\n\n"
    "新版改为「项目配置优先」，需要同步修改配置文件，否则新配置可能不生效：\n"
    "  • ~/.zj_humanoid/config/naviai_default.yaml（项目配置，新版优先读取）\n"
    "  • ~/zj_humanoid/config/naviai_default.yaml（默认配置，保留作回退）\n"
    "  • /etc/profile.d/zj_humanoid.sh（环境变量，如 COMPOSE_PROFILES）\n\n"
    "请先备份现有配置，升级后核对上述文件。细节见《ZJ-Humanoid 固件使用手册》。":
        "This upgrade crosses the 1.4.0 boundary: v1.3.x (legacy) to v1.4.0 or newer.\n\n"
        "The new profile reads project configuration first. Update these files or the "
        "new settings may not take effect:\n"
        "  • ~/.zj_humanoid/config/naviai_default.yaml (project config, read first)\n"
        "  • ~/zj_humanoid/config/naviai_default.yaml (default config, kept as fallback)\n"
        "  • /etc/profile.d/zj_humanoid.sh (environment variables, e.g. COMPOSE_PROFILES)\n\n"
        "Back up the current configuration and verify these files after upgrading. "
        "See the ZJ-Humanoid Firmware User Guide for details.",
    "本次升级跨越 1.4.0 分界线：v1.4.0 及以上（新版）→ v1.3.x（旧版）。\n\n"
    "降级后需把配置文件改回旧版口径：\n"
    "  • 移除或忽略 ~/.zj_humanoid/config/naviai_default.yaml（新版项目配置）\n"
    "  • 确认 ~/zj_humanoid/config/naviai_default.yaml（默认配置）为生效版本\n"
    "  • 核对 /etc/profile.d/zj_humanoid.sh 环境变量\n\n"
    "请先备份现有配置，降级后核对上述文件。细节见《ZJ-Humanoid 固件使用手册》。":
        "This upgrade crosses the 1.4.0 boundary: v1.4.0 or newer (new) to v1.3.x (legacy).\n\n"
        "After downgrading, restore the legacy configuration:\n"
        "  • Remove or ignore ~/.zj_humanoid/config/naviai_default.yaml (new project config)\n"
        "  • Confirm ~/zj_humanoid/config/naviai_default.yaml (default config) is effective\n"
        "  • Check environment variables in /etc/profile.d/zj_humanoid.sh\n\n"
        "Back up the current configuration and verify these files after downgrading. "
        "See the ZJ-Humanoid Firmware User Guide for details.",
    "未选择": "None Selected",
    "SHA256 校验": "SHA256 Check",
    "安装路径": "Install Path",
    "开始升级": "Start Upgrade",
    "升级要点": "Upgrade Notes",
    "升级前先停 sdk_autostart，避免库文件被占用": "Stop sdk_autostart before upgrading to avoid locked library files.",
    "失败自动回滚到上一版本，不需重置配置": "Automatic rollback to the previous version on failure; no configuration reset needed.",
    "完成后回读版本号并刷新「Version Info」卡": "Read back the version after completion and refresh the Version Info card.",
    "升级期间所有 movej 操作应暂停": "Pause all movej operations during the upgrade.",
    "升级日志": "Upgrade Log",
    "复制全部": "Copy All",
    "传输后校验大小": "Verify size after transfer",
    "覆盖前备份 .bak": "Back up as .bak before overwrite",
    "保留权限与时间戳": "Preserve permissions and timestamps",
    "历史记录": "Run History",
    "运行": "Run",
    "按机型执行小脑上的上电脚本：": "Power-on script on PICO by model:",
    "V3.4.0 时期的扫描从站命令（与「2. Scan slaves」同一实现，保留此卡供按版本号引用）：": "V3.4.0-era scan-slave command (same implementation as \"2. Scan slaves\"; kept here for version-specific reference):",
    "当前机型不支持该脚本": "Current model does not support this script",
    "复制命令": "Copy Command",
    "输出回显": "Output Echo",
    "关节数据": "Joint Data",
    "数据录制": "Data Recording",
    "开始监测": "Start Monitoring",
    "关节数据 · 实时": "Joint Data · Live",
    "暂停刷新": "Pause Refresh",
    "按组收起": "Collapse by Group",
    "关节": "Joints",
    "位置 °": "Position °",
    "位置 rad": "Position rad",
    "速度 °/s": "Speed °/s",
    "力矩 N·m": "Torque N·m",
    "软限位 °": "Soft Limit °",
    "限位源 joint_definite.yaml · 容差 ±0.02 rad": "Limit source joint_definite.yaml · tolerance ±0.02 rad",
    "录制": "Record",
    "关节 + TCP 同一时基": "Joints + TCP on the same time base",
    "本次会话": "Current Session",
    "开始录制": "Start Recording",
    "结束录制": "Stop Recording",
    "导出 CSV": "Export CSV",
    "录制字段": "Recorded Fields",
    "监控状态": "Monitor Status",
    "实时曲线已停止。数据以表格实时刷新；录制结束后到「数据录制」页查看明细、导出并绘图。": "Live curve stopped. The table keeps refreshing; after recording, open Data Recording to inspect, export and plot.",
    "末端速度 · 实时": "TCP Speed · Live",
    "分量": "Component",
    "单位": "Unit",
    "线速度 · m/s": "Linear Speed · m/s",
    "话题坐标系: base": "Topic frame: base",
    "角速度 · rad/s": "Angular Speed · rad/s",
    "合成速度": "Resultant Speed",
    "|v|线速度模": "|v| linear speed magnitude",
    "|w|角速度模": "|w| angular speed magnitude",
    "判读要点 静止保持时 |v| 应 < 0.02 m/s、|w| < 0.05 rad/s；手示教一致 0.05~0.30 m/s。 运行 movej 轨迹时单轴可到 1.0 rad/s；超 0.5 m/s 或 1.0 rad/s 需确认是否属于规划动作。": "Note at standstill: |v| < 0.02 m/s and |w| < 0.05 rad/s; hand teaching around 0.05~0.30 m/s. A single axis may reach 1.0 rad/s during movej; above 0.5 m/s or 1.0 rad/s, check whether it belongs to a planned motion.",
    "末端位姿 · 实时": "TCP Pose · Live",
    "位置 · m": "Position · m",
    "基底坐标系: base": "Base frame: base",
    "姿态角 · deg": "Attitude · deg",
    "四元数 · 无量纲": "Quaternion · unitless",
    "判读要点 xyz 为 base 系下末端Position (m)；rpy 由四元数换算成度；四元数供外部工具对齐与回放使用。 左右臂同一时基记录；两臂对称位置偏差 > 5 mm 或姿态偏差 > 2° 时，先查零位与标定再查控制器上报。": "Note: xyz is the TCP position in the base frame (m); rpy is derived from the quaternion in degrees; the quaternion is for external tools to align and replay. Both arms are recorded on the same time base; if symmetric position differs by > 5 mm or attitude by > 2°, check zeroing and calibration before the controller.",
    "当前会话": "Current Session",
    "关节帧": "Joint Frame",
    "TCP 帧": "TCP Frame",
    "本地占用": "Local Usage",
    "录制会话": "Recording Session",
    "打开目录": "Open Folder",
    "时长": "Duration",
    "尚无录制会话 · 点右上「开始记录」开始采集": "No recording session yet — click \"Start Recording\" at top right to capture.",
    "本次会话字段覆盖": "Current Session Field Coverage",
    "全量": "Full",
    "录制控制": "Recording Control",
    "● 未录制": "● Not Recording",
    "结束并保存": "Finish & Save",
    "离线绘图": "Offline Plot",
    "录制设置": "Recording Settings",
    "目标主机": "Target Host",
    "保存目录": "Save Folder",
    "保存格式": "Save Format",
    "自动停止": "Auto Stop",
    "关节与 TCP 同一时基采样；TCP 按 10 Hz 独立成表，不与关节逐帧混。录制中切页不影响采集。": "Joints and TCP are sampled on the same time base; TCP goes to its own table at 10 Hz and is not mixed frame by frame with joints. Switching pages during recording does not affect capture.",
    "通道": "Channel",
    "示教部位": "Teach Part",
    "安全保护: 未知": "Safety: Unknown",
    "部位只作用于本卡": "Part applies only to this card",
    "注意 movej 共用同一个速度": "Note: movej shares the same speed",
    "目标数组 (rad)": "Target Array (rad)",
    "16 位 · 显示 4 位小数": "16 values · 4 decimals shown",
    "双臂 需要 16 个关节（Chest_Z_L, Shoulder_Y_L, Shoulder_X_L, Shoulder_Z_L, Elbow_L, Wrist_Z_L, Wrist_Y_L, Wrist_X_L, Chest_Z_R, Shoulder_Y_R, Shoulder_X_R, Shoulder_Z_R, Elbow_R, Wrist_Z_R, Wrist_Y_R, Wrist_X_R）": "Dual arm requires 16 joints (Chest_Z_L, Shoulder_Y_L, Shoulder_X_L, Chest_Z_R, Shoulder_Y_R, Shoulder_X_R, Elbow_L/R, Wrist_Z/Y/X_L/R)",
    "最近执行": "Last Run",
    "灵巧手控制": "Dexterous Hand Control",
    "手": "Hand",
    "预设": "Preset",
    "读取预设": "Read Presets",
    "内置预设 original / preset_1~13 只读；自定义预设可增可改，存在 config/finger_joints.yaml": "Built-in presets original / preset_1~13 are read-only; custom presets can be added or edited in config/finger_joints.yaml.",
    "12 位 · 显示 4 位小数": "12 values · 4 decimals shown",
    "序列": "Sequence",
    "重命名": "Rename",
    "开始编辑": "Start Editing",
    "保存编辑": "Save Editing",
    "导出 YAML": "Export YAML",
    "新增": "Add New",
    "双手握拳": "Both Hands Fist",
    "待执行": "Pending",
    "左臂抬至肩高": "Left Arm to Shoulder Height",
    "右臂抬至肩高": "Right Arm to Shoulder Height",
    "双手张掌": "Both Hands Open",
    "腰部前倾 5 度": "Waist Lean 5°",
    "腰部归中": "Waist Center",
    "全身回位": "Whole Body Home",
    "上移": "Move Up",
    "下移": "Move Down",
    "步骤": "Step",
    "未保存": "Unsaved",
    "灵巧手": "Dexterous Hand",
    "15 位 · 显示 4 位小数": "15 values · 4 decimals shown",
    "速度 / 加速度": "Speed / Acceleration",
    "动作后延时": "Post-action Delay",
    "失败重试": "Retry on Failure",
    "次": "times",
    "腰部与升降步骤速度自动降到 0.5 / 1.0，避免踩到限位看门狗。": "Waist and lift step speeds drop to 0.5 / 1.0 to avoid the limit watchdog.",
    "保存此步": "Save This Step",
    "试运行此步": "Dry Run This Step",
    "中断方式": "Abort Mode",
    "执行序列": "Run Sequence",
    "当前机型不可用": "Current model unavailable",
    "当前机型暂不支持工厂测试": "Factory test not supported for the current model",
    "支持范围：WA1 系列（含衍生型号 U2）、WA2 系列（含衍生型号 WA2-LS）；两者都按母型号的Motion sequence执行。": "Supported: WA1 family (incl. U2) and WA2 family (incl. WA2-LS); both follow the parent model's Motion sequence.",
    "软件模块检查": "Software Module Check",
    "中间件控制": "Middleware Control",
    "上肢 MoveJ": "Upper-limb MoveJ",
    "手指压力": "Finger Pressure",
    "语音播报": "Voice Announcement",
    "相机图像": "Camera Images",
    "底盘移动": "Chassis Movement",
    "17 项版本与软件集一次采集 · 缺失项标灰并计入结果": "17 version and software checks are collected in one pass · missing items are greyed out and counted in the result",
    "检查项": "Check Item",
    "版本值": "Version Value",
    "执行日志": "Execution Log",
    "命令只发小脑 PICO · 装完包后必须进入零位模式（-c）": "Commands go only to PICO; after installing the package you must enter zero mode (-c) before zeroing.",
    "SDK 自带的 sdktools 可能不是最新版。把 tar 包拷到 SDK 目录，解压、替换文件并 chmod +x；本页命令只发小脑（PICO），大脑（ORIN）不参与。": "The sdktools bundled with the SDK may be outdated. Copy the tar package into the SDK directory, extract, replace the files and chmod +x. Commands on this page go only to PICO; ORIN is not involved.",
    "① 安装目标目录": "① Install Target Folder",
    "重新探测": "Re-detect",
    "安装进度": "Installation Progress",
    "安装包安装完毕后必须进入零位模式（-c）才能执行标零": "After installing the package, enter zero mode (-c) before running zero calibration.",
    "安装 sdktools": "Install sdktools",
    "零位模式": "Zero Mode",
    "命令状态: 空闲": "Command status: Idle",
    "嵌入式: 未知": "Embedded: Unknown",
    "检测进程": "Detect Process",
    "前置自检": "Pre-check",
    "停止当前命令": "Stop Current Command",
    "选择Force Calibration软件包（wrist_force_control.zip），Validation Passed后直接上传到小脑（PICO）解压安装；本页命令只发小脑，大脑（ORIN）不参与。": "Select the Force Calibration package (wrist_force_control.zip). After Validation Passed, upload it to PICO and extract/install there; commands on this page go only to PICO, not ORIN.",
    "① 选择软件包": "① Select Package",
    "② 目标设备": "② Target Device",
    "③ 安装步骤": "③ Installation Steps",
    "开始安装": "Start Installation",
    "示教 → 采样 → 回放 → 导出 NPZ": "Teach → Sample → Replay → Export NPZ",
    "ServoJ 采样需在示教状态下进行": "ServoJ sampling requires teach mode",
    "采样控制": "Sampling Control",
    "可仅做录制 · 导出频率直发": "Record only · export frequency directly",
    "导出频率 Hz": "Export Frequency Hz",
    "数据信息": "Data Info",
    "ServoJ 采集统计 · 只读": "ServoJ Capture Stats · Read Only",
    "原始帧数": "Raw Frames",
    "回放设置": "Replay Settings",
    "暂停/结束仅在回放中启用": "Pause/Stop only enabled during replay",
    "MoveJ 速度 v": "MoveJ Speed v",
    "循环次数": "Loop Count",
    "示教与采样已解除": "Teach and sampling released",
    "不依赖Teach mode，建议先进入示教再采样": "Does not depend on Teach mode; entering teach first is recommended",
    "按 0.5 s 间隔记录 joint_states": "Record joint_states every 0.5 s",
    "采样间隔": "Sampling Interval",
    "已记录帧数": "Recorded Frames",
    "回放时间缩放": "Replay Time Scale",
    "检测当前帖": "Detect Current Frame",
    "保存当前帧": "Save Current Frame",
    "图像预览": "Image Preview",
    "选中话题实时画面 · 单帧 / 多帧": "Live view of the selected topic · single / multi frame",
    "六路话题频率": "Six Topic Frequencies",
    "刷新后逐路测量": "Measure each topic after refresh",
    "上视 · color": "Upward · color",
    "上视 · depth": "Upward · depth",
    "上视 · aligned": "Upward · aligned",
    "头部 · color": "Head · color",
    "头部 · depth": "Head · depth",
    "头部 · aligned": "Head · aligned",
    "输出信息": "Output Info",
    "最近一次检测结果": "Last Detection Result",
    "需要先连接 ROSBridge": "Connect ROSBridge first",
    "单帖只取一帧；多帖逐路连续采样，需点「End Sampling」退出。": "Single frame takes one shot; multi-frame samples continuously — click \"End Sampling\" to exit.",
    "连续采样": "Continuous Sampling",
    "按间隔把原图存到本机": "Save original images to the local PC at the set interval",
    "间隔 ms": "Interval ms",
    "上限": "Limit",
    "开始连续采样": "Start Continuous Sampling",
    "报错码筛选": "Error Code Filter",
    "数据源": "Data Source",
    "远程日志来自机器人 · 离线文件来自本机": "Remote logs come from the robot; offline files come from this PC",
    "远程日志": "Remote Log",
    "离线文件": "Offline File",
    "读取并筛选": "Load & Filter",
    "离线文件同样按关节状态行解析；.gz 自动解压。刷新按钮可重新读取最新内容。": "Offline files are parsed by joint-state lines too; .gz is auto-extracted. Refresh reloads the latest content.",
    "目录": "Folder",
    "选择目录后点「Refresh List」· 双击文件直接读取": "Select a folder, click \"Refresh List\", then double-click a file to load",
    "尾部行数": "Tail Lines",
    "0 = 全量": "0 = All",
    "🔄 刷新日志": "🔄 Refresh Log",
    "日志总行数": "Total Log Lines",
    "关节状态行数": "Joint-state Lines",
    "报错行数": "Error Lines",
    "报错关节数": "Faulty Joints",
    "错误码种类": "Error Code Types",
    "筛选": "Filter",
    "条件可叠加 · 导出按当前筛选结果": "Conditions combine · export uses the current filtered result",
    "清空筛选": "Clear Filters",
    "报错码": "Error Code",
    "解析结果": "Parsed Result",
    "报错行标红 · 悬停看原始日志": "Error rows are red · hover to see the raw log",
    "尚未读取日志": "No log loaded yet",
    "读取日志": "Load Log",
    "排查参数": "Troubleshooting Params",
    "中间件命令": "Middleware Commands",
    "Ubuntu命令": "Ubuntu Commands",
    "本地历史日志": "Local History Logs",
    "加载选中日志": "Load Selected Log",
    "拉取运控日志包": "Pull Motion-control Log Package",
    "拉取嵌入式日志包": "Pull Embedded Log Package",
    "浏览本机日志文件…": "Browse Local Log File…",
    "容器日志排查": "Container Log Audit",
    "查找容器": "Find Container",
    "行数": "Line Count",
    "获取日志": "Get Log",
    "保存到文件": "Save to File",
    "未查找 · 点右上「查找容器」": "Not searched · click \"Find Container\" at top right",
    "排查输出": "Audit Output",
    "⚠ 仅显示报错": "⚠ Errors Only",
    "日志时间": "Log Time",
    "驱动": "Drive",
    "索引": "Index",
    "含义": "Meaning",
    "位置": "Position",
    "来源": "Source",
    "双击填入命令模板": "Double-click to insert a command template",
    "命令输出": "Command Output",
    "部署 → 启动 → 导出嵌入版 .csv，过程逐条写入下方日志": "Deploy → Start → export embedded .csv; each step is written to the log below",
    "导出嵌入版 .csv": "Export Embedded .csv",
    "远端启动 · bash -c · 前台执行 · X11 转发": "Remote start · bash -c · foreground · X11 forwarding",
    "远端窗口依赖 X11 转发（本机 X server 需 -noreset）；窗口未出现时先看日志尾部是否有 aborted / tkill，而不是转发断了。": "Remote GUI needs X11 forwarding (local X server needs -noreset). If the window does not appear, check the log tail for aborted / tkill instead of assuming forwarding failed.",
    "通道选择": "Channel Selection",
    "勾选后立即绘图": "Plot immediately after selection",
    "曲线": "Curve",
    "勾选左侧通道后在此绘图": "Select channels on the left to plot here",
    "回放控制": "Replay Control",
    "‖ 暂停": "‖ Pause",
    "需要先Connect ROSBridge": "Connect ROSBridge first",
    "配置预览": "Config Preview",
    "校验数据": "Validate Data",
    "保存草稿到本机": "Save Draft Locally",
    "导出 TOML 文件…": "Export TOML File…",
    "从机器人读取": "Read from Robot",
    "写入机器人": "Write to Robot",
    "写入前二次确认：写临时文件 → 校验大小 → 备份 .bak → 原子改名，失败或断开时原文件保持不变；写入后建议Restart Middleware。": "A second confirmation is required before writing: temp file → size check → .bak backup → atomic rename; the original is left untouched on failure or disconnect. Restart Middleware after writing.",
    "页面日志": "Page Log",
    "采集 / 读取 / 写入输出": "Read / Write Output",
    "检测全部相机": "Detect All Cameras",
    "查看检测结果": "View Detection",
    "RealSense 相机组": "RealSense Cameras",
    "自动检测": "Auto Detect",
    "其他外设": "Other Peripherals",
    "MD360 雷达 IP": "MD360 Lidar IP",
    "检测结果": "Detection Result",
    "采集本机信息": "Collect Local Info",
    "整机信息": "System Info",
    "整机序列号 (S/N) <span style='color:#DC2626'>*</span>": "Serial number (S/N) <span style='color:#DC2626'>*</span>",
    "整机型号 (Model) <span style='color:#DC2626'>*</span>": "Robot model (Model) <span style='color:#DC2626'>*</span>",
    "底盘配置": "Chassis Config",
    "计算单元版本": "Compute Unit Version",
    "硬件版本信息": "Hardware Version Info",
    "部件行依次填型号 / 版本号": "Fill model / version number in each component row",
    "左右摆臂号": "Left/Right Swing Arm IDs",
}
_EN.update(_EN_NEWUI)

# 快照原文补漏：控件文本被程序改过后，原文与源码字面量不同，按快照原文再补一次。
_EN_SNAPSHOT_FIX = {
    "完成后回读版本号并刷新「版本信息」卡": "Read back the version after completion and refresh the Version Info card",
    "V3.4.0 时期的扫描从站命令（与「2. 扫描从站」同一实现，保留此卡供按版本号引用）：": "V3.4.0-era scan-slave command (same implementation as \"2. Scan slaves\"; kept here for version-specific reference):",
    "【前置条件】1) 先执行「1. 上电命令」完成上电；2) 再执行「11. SDK手动运行」（cd CodeFiles/sdk/z…": "Prerequisites: 1) run \"1. Power-on command\" first; 2) then \"11. Run SDK manually\" (cd CodeFiles/sdk/...)",
    "按机型执行小脑上的上电脚本：\nWA1/WA2: ~/Downloads/install_package_gpio_lb.sh\nI2: ~/Downloads/install_package_gpio_start.sh\nI3: ~/Downloads/install_package_gpio_I3_start.sh\n\n【路径说明】一律按「登录用户 home」拼绝对路径（不依赖当前工作目录），\n因为本工具的命令是被包进 `sudo bash -lc` 里执行的，此时 $HOME 可能已被 sudo 改成 /root，\n故先用 $SUDO_USER 反查真实 home，取不到才退回 $HOME。\n\n【失败特征】退出码 127 + 「未找到上电脚本」：脚本还没上传到小脑 ~/Downloads/；\n日志会同时列出 ~/Downloads 下的实际内容，文件名不符时按机型改名为上面三个之一即可。": "Power-on script on PICO by model:\nWA1/WA2: ~/Downloads/install_package_gpio_lb.sh\nI2: ~/Downloads/install_package_gpio_start.sh\nI3: ~/Downloads/install_package_gpio_I3_start.sh\n\nPath notes: always build an absolute path from the login user's home (not the current working directory), because this tool's commands run inside `sudo bash -lc` where $HOME may have been changed to /root. Resolve the real home with $SUDO_USER first and fall back to $HOME.\n\nFailure signature: exit code 127 with \"power-on script not found\" means the script has not been uploaded to PICO ~/Downloads/. The log also lists the actual contents of ~/Downloads/; rename the file to one of the three names above for the model.",
    "判读要点\nxyz 为 base 系下末端位置 (m)；rpy 由四元数换算成度；四元数供外部工具对齐与回放使用。\n左右臂同一时基记录；两臂对称位置偏差 > 5 mm 或姿态偏差 > 2° 时，先查零位与标定再查控制器上报。": "Note: xyz is the TCP position in the base frame (m); rpy is derived from the quaternion in degrees; the quaternion is for external tools to align and replay. Both arms are recorded on the same time base; if symmetric position differs by > 5 mm or attitude by > 2°, check zeroing and calibration before the controller.",
    "全量 · 无丢帧 · 与关节同一时基": "Full · no dropped frames · same time base as joints",
    "共 0 段 · 累计 0 秒 · 0 B · 每段 session_<时间>.csv + .json": "0 segments · 0 s total · 0 B · each segment is session_<time>.csv + .json",
    "每行 4 个 · 读取按四舍五入保留 4 位，可再逐格微调": "Per row 4 · reading rounds to 4 decimals · can fine-tune cell by cell",
    "7 步": "7 steps",
    "每行 5 个 · 支持最多 15 个关节（全身）· 原始 16 位小数统一四舍五入到 4 位，不丢关节": "Per row 5 · up to 15 joints (whole body) · raw 16 decimals rounded to 4, no joints dropped",
    "每行 4 个 · 0~1.3 rad，1.3 = 闭合；显示 4 位小数": "Per row 4 · 0~1.3 rad, 1.3 = closed · 4 decimals shown",
    "支持范围：WA1 系列（含衍生型号 U2）、WA2 系列（含衍生型号 WA2-LS）；两者都按母型号的动作序列执行。": "Supported: WA1 family (incl. U2) and WA2 family (incl. WA2-LS); both follow the parent model's Motion sequence.",
    "SDK 进程: 未检测": "SDK process: Not checked",
    "选择软件包 · 上传安装到小脑": "Select package · Upload & install to PICO",
    "选择六维力标定软件包（wrist_force_control.zip），校验通过后直接上传到小脑（PICO）解压安装；本页命令只发小脑，大脑（ORIN）不参与。": "Select the Force Calibration package (wrist_force_control.zip). After validation passes, upload it directly to PICO and extract/install there; commands on this page go only to PICO, not ORIN.",
    "大小：-": "Size: -",
    "不依赖示教模式，建议先进入示教再采样": "Independent of Teach mode; entering teach first is recommended",
    "单帖只取一帧；多帖逐路连续采样，需点「结束采样」退出。": "Single frame takes one shot; multi-frame samples continuously — click \"End Sampling\" to exit.",
    "选择目录后点「刷新列表」· 双击文件直接读取": "Select a folder, click \"Refresh List\", then double-click a file to load",
    "未读取 · 选目录 → 刷新列表 → 双击文件": "Not loaded · select folder → Refresh List → double-click a file",
    "写入前二次确认：写临时文件 → 校验大小 → 备份 .bak → 原子改名，失败或断开时原文件保持不变；写入后建议重启中间件。": "A second confirmation is required before writing: temp file → size check → .bak backup → atomic rename; the original is unchanged on failure or disconnect. Restart Middleware after writing.",
    "5 个位置 · 自动检测只填未被占用的相机": "5 positions · auto-detect fills only unoccupied cameras",
}
_EN.update(_EN_SNAPSHOT_FIX)


# --------------------------------------------------------------------------
# 2026-12-02 译文准确性审查修正（最后一层，优先级最高）
#
# 逐条中英对照后确认的问题：
# - 16 关节清单漏掉 Shoulder_Z_L/R；"采集" 被漏掉；小脑/大脑被直译成
#   cerebellum/cerebrum，与全工程统一的 PICO/ORIN 口径冲突。
# - 7/8/9 号脚本实际执行 systemctl stop/start/restart，中文标题写"关闭/开启/
#   重启 XX 自启"是历史叫法；照字面翻成 Disable/Enable Autostart 会让操作员
#   误以为改了开机自启配置（真正改开机配置的是 10 号 enable）。
# - 若干日志/提示里引用的按钮名与实际标签不一致（Refresh Topics、Resume、
#   Reconnect All、Read Pose、Execute MoveJ、Auto Detect），英文用户按提示找不到按钮。
# --------------------------------------------------------------------------
_EN_AUDIT_FIX = {
    # 关节清单：原文逐一列出 16 个，译文不能缩写更不能漏项
    "双臂 需要 16 个关节（Chest_Z_L, Shoulder_Y_L, Shoulder_X_L, Shoulder_Z_L, Elbow_L, Wrist_Z_L, Wrist_Y_L, Wrist_X_L, Chest_Z_R, Shoulder_Y_R, Shoulder_X_R, Shoulder_Z_R, Elbow_R, Wrist_Z_R, Wrist_Y_R, Wrist_X_R）":
        "Dual arm requires 16 joints (Chest_Z_L, Shoulder_Y_L, Shoulder_X_L, Shoulder_Z_L, Elbow_L, Wrist_Z_L, Wrist_Y_L, Wrist_X_L, Chest_Z_R, Shoulder_Y_R, Shoulder_X_R, Shoulder_Z_R, Elbow_R, Wrist_Z_R, Wrist_Y_R, Wrist_X_R)",
    # 漏译：采集
    "采集 / 读取 / 写入输出": "Capture / Read / Write Output",
    # 术语：小脑=PICO，大脑=ORIN，不用解剖学词
    "本页命令只发小脑(PICO)：SDK、sdktools、zeroing.yaml 都装在小脑上，大脑(ORIN)不参与。":
        "Commands on this page target PICO only: the SDK, sdktools and zeroing.yaml all live there; ORIN is not involved.",
    # 菜单路径要与顶栏/侧边栏实际标签一致
    "确定要重启嵌入式服务吗？\n目标：小脑（sdk_autostart.service）\n与「常用工具 → 服务操作 → 重启嵌入式」是同一条命令，重启期间机器人会短暂失控。":
        "Restart the embedded service?\nTarget: PICO (sdk_autostart.service)\nThis is the same command as Common Tools → Service Operations → Restart Embedded; the robot briefly loses control during the restart.",
    # 步骤6：六维力开关在小脑，重启的是 PICO 的 zj_humanoid.service（不是 ORIN 的容器组）
    "重启小脑中间件": "Restart PICO middleware",
    "在小脑(PICO)上执行 `systemctl restart zj_humanoid.service`，让 hand.enable_force_sensor 生效。\n\n过程中 ROS 话题会中断数秒，请让机器人保持静止。":
        "Runs `systemctl restart zj_humanoid.service` on PICO so hand.enable_force_sensor takes effect.\n\nROS topics drop for a few seconds; keep the robot still.",
    "[INFO] 步骤6 重启小脑中间件 …": "[INFO] Step 6 restarting PICO middleware …",
    "[INFO] 已取消：重启小脑中间件": "[INFO] Cancelled: restart PICO middleware",
    # 提示里引用的按钮名按实际标签纠正
    "仅作用于「执行MoveJ」与「读取当前姿态」，与上方示教「部位」互不影响":
        "Only affects 'Execute MoveJ' and 'Read Pose'; independent of the teaching 'Part' selector above.",
    "独立开始录制 joint_states（不依赖示教模式；建议先点「进入全身示教」再采样）":
        "Start recording joint_states independently (teach mode is not required; click 'Enter Teach' before sampling if needed)",
    "[INFO] 还没有拉到话题清单，请先点「刷新相机话题」":
        "[INFO] Topic list not loaded yet; click 'Refresh Topics' first",
    "[INFO] 已暂停：当前动作走完即停住（位置保持），点「继续」接着走；要终止请点「结束」":
        "[INFO] Pausing: it stops when the current motion finishes (position held). Click 'Resume' to continue, or 'Stop' to terminate",
    "[断开连接] 「⟳ 一键重连」正在执行，请等它结束后再断开":
        "[Disconnect] '⟳ Reconnect All' is running; wait for it to finish before disconnecting",
    "[INFO] 两个办法：① 回登录页把小脑那一行的「密码」填上，再点「⟳ 一键重连」；② 启动前设环境变量 NAVIAI_SMALL_PWD=<口令>":
        "[INFO] Two options: (1) go back to the login page, fill in the password on the PICO row, then click '⟳ Reconnect All'; (2) set NAVIAI_SMALL_PWD=<password> before launching",
    "提示：点各相机右下角「自动检测」可把未占用的相机填入该位置。":
        "Tip: click 'Auto Detect' at the bottom-right of a camera to fill an unoccupied position.",
    # 停止/启动/重启 ≠ 改开机自启（只有 10 号 enable 才是改开机配置）
    "4. 关闭中间件自启": "4. Stop middleware service",
    "5. 开启中间件自启": "5. Start middleware service",
    "6. 重启中间件自启": "6. Restart middleware service",
    "7. 关闭SDK自启": "7. Stop SDK service",
    "8. 开启SDK自启": "8. Start SDK service",
    "9. 重启SDK自启": "9. Restart SDK service",
    "10. 启用SDK自启": "10. Enable SDK autostart at boot",
    "关闭中间件自启": "Stop middleware service",
    "开启中间件自启": "Start middleware service",
    "重启中间件自启": "Restart middleware service",
    "关闭SDK自启": "Stop SDK service",
    "开启SDK自启": "Start SDK service",
    "重启SDK自启": "Restart SDK service",
    "🔧 4. 关闭中间件自启": "🔧 4. Stop middleware service",
    "🔧 5. 开启中间件自启": "🔧 5. Start middleware service",
    "🔧 6. 重启中间件自启": "🔧 6. Restart middleware service",
    "🔧 7. 关闭SDK自启": "🔧 7. Stop SDK service",
    "🔧 8. 开启SDK自启": "🔧 8. Start SDK service",
    "🔧 9. 重启SDK自启": "🔧 9. Restart SDK service",
    "🔧 10. 启用SDK自启": "🔧 10. Enable SDK autostart at boot",
    # 排版：原文两个空格，英文合并成一个
    "6) 初始值 左手: Fx,Fy,Fz": "6) Initial left hand: Fx,Fy,Fz",
    "6) 初始值 右手: Fx,Fy,Fz": "6) Initial right hand: Fx,Fy,Fz",
    "6) 检测值 左手: Fx,Fy,Fz": "6) Measured left hand: Fx,Fy,Fz",
    "6) 检测值 右手: Fx,Fy,Fz": "6) Measured right hand: Fx,Fy,Fz",
    "6) 偏差 左手: Fx,Fy,Fz": "6) Deviation left hand: Fx,Fy,Fz",
    "6) 偏差 右手: Fx,Fy,Fz": "6) Deviation right hand: Fx,Fy,Fz",
}
_EN.update(_EN_AUDIT_FIX)
_NORM_INDEX.clear()   # 空白归一化索引是惰性建的，修正后需重建
