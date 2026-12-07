"""登录对话框"""
import threading
import time
from PyQt6.QtCore import Qt, QTimer, pyqtSignal
from PyQt6.QtWidgets import (
    QCheckBox, QDialog, QFrame, QHBoxLayout, QLabel, QLineEdit,
    QPushButton, QVBoxLayout,
)

try:
    from core.error_log import log_swallowed
except Exception:
    def log_swallowed(context=""):
        pass

try:
    from core import i18n
except Exception:  # 极端情况下（打包裁剪/单文件运行）退化为「只有中文」
    class _I18NStub:
        @staticmethod
        def tr(text, **kw):
            return text.format(**kw) if kw else text

        @staticmethod
        def current_lang_label():
            return "中文"

        @staticmethod
        def other_lang_label():
            # 退化桩只有中文界面，目标语言固定是 English
            return "English"

        @staticmethod
        def set_lang(code, **kw):
            return code

        @staticmethod
        def toggle_lang():
            return "zh"

    i18n = _I18NStub()


# 连接档案的出厂默认值（登录页预填值）。主界面「一键重连」在没有历史档案时用它兜底。
DEFAULT_PROFILE = {
    "ros_host": "192.168.217.100",
    "ros_port": "9090",
    "small_host": "192.168.217.66",
    "small_port": "22",
    "small_user": "nav01",
    # ⚠️ 第 79 章起判空只认空串（`_pwd_is_blank`），空格是**合法口令**；
    # 第 80 章按用户要求把这里恢复成默认预填一个空格 —— 现场小脑（Pico）的
    # 口令就是一个空格，预填后登录页直接能连，不必每次手敲。
    # 注意：预填值参与判空时算「已填」，所以密码不是空格的机型要先清空再输。
    "small_pwd": " ",
    "big_host": "192.168.217.100",
    "big_port": "22",
    "big_user": "naviai",
    "big_pwd": "naviai@2024",
    "small_via_big": False,
}


class LoginDialog(QDialog):
    all_connected = pyqtSignal()
    # (ros_client, ssh_small, ssh_big, small_pwd, big_pwd, ros_host, ssh_small_mode, profile)
    connect_result = pyqtSignal(object, object, object, str, str, str, str, object)

    def __init__(self, parent=None, profile=None):
        super().__init__(parent)
        # 传入档案时用于「回到登录页」场景预填上次用过的连接参数
        self._profile = dict(DEFAULT_PROFILE)
        if isinstance(profile, dict):
            self._profile.update({k: v for k, v in profile.items() if v is not None})
        self._result_emitted = False
        self.setWindowFlags(Qt.WindowType.FramelessWindowHint)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setModal(True)
        self.resize(420, 650)  # 小脑卡片新增「经大脑跳转」选项，高度留足
        # 锁定宽度：状态栏报错文本可能很长，不允许把对话框撑宽
        self.setFixedWidth(420)

        self._ros_client = None
        self._ssh_small = None
        self._ssh_big = None
        self._dots = {}
        self._btns = {}
        self._edits = {}
        self._drag_pos = None
        # 静态文案绑定表：[(控件, 中文原文, 类型)]，语言切换时就地改写，
        # **不重建对话框** —— 重建会丢掉已建立的连接对象与对外的信号连接。
        self._i18n_widgets = []
        # 正在连接的通道（按钮显示「连接中…」），语言切换时按此保持三态文案
        self._connecting = set()

        self._ros_connected = False
        self._ssh_small_connected = False
        self._ssh_big_connected = False

        # 小脑实际链路：「直连」或「经大脑跳转」
        self._ssh_small_mode = "直连"

        # 连接结果轮询定时器（key -> QTimer），保证对象不被 GC
        self._conn_timers = {}

        self._build_ui()
        # 初始态就是「一路都没连」：刷一次，底部立刻显示「未连接 · 可直接进入」，
        # 不能让 lbl_st 停在空串上（老版是空串 + 按钮禁用，看起来像必须连接）。
        self._update_step_ui()

    def _build_ui(self):
        # Outer layout - wraps everything in a rounded frame
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)

        box = QFrame()
        box.setObjectName("box")
        box.setStyleSheet(
            "QFrame#box { background: #fff; border-radius: 16px; border: 1px solid #e2e8f0; }"
        )
        lay = QVBoxLayout(box)
        lay.setContentsMargins(24, 12, 24, 20)
        lay.setSpacing(10)

        # Top bar: 语言按钮 + 关闭按钮（右对齐）
        top = QHBoxLayout()
        top.setContentsMargins(0, 0, 0, 0)
        top.addStretch()
        # 语言切换：放在 ✕ 左边，不动原有标题与表单布局。
        # 只改写控件文案、不重建对话框，避免丢掉已连上的 ROSBridge / SSH 对象。
        self.btn_lang = QPushButton()
        self.btn_lang.setFixedHeight(24)
        self.btn_lang.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_lang.setStyleSheet(
            "QPushButton { background: #ffffff; border: 1px solid #e2e8f0; color: #64748b;"
            " font-size: 11px; border-radius: 12px; padding: 0 10px; }"
            "QPushButton:hover { background: #2563eb; color: #fff; border-color: #2563eb; }"
        )
        self.btn_lang.clicked.connect(self._on_toggle_lang)
        top.addWidget(self.btn_lang)
        self.btn_x = QPushButton("✕")
        self.btn_x.setFixedSize(24, 24)
        self.btn_x.setStyleSheet(
            "QPushButton { background: #ffffff; border: 1px solid #e2e8f0; color: #64748b;"
            " font-size: 14px; font-weight: bold; border-radius: 12px; }"
            "QPushButton:hover { background: #16a34a; color: #fff; border-color: #16a34a; }"
        )
        self.btn_x.clicked.connect(self.reject)
        top.addWidget(self.btn_x)
        lay.addLayout(top)

        # Title（标题用黑体，正文沿用全局宋体）
        title = QLabel()
        title.setStyleSheet("font-family:'SimHei','黑体',sans-serif;"
                            "font-size: 16px; font-weight: bold; color: #2563eb;")
        title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._bind_i18n(title, "NAVIAI 运维工具")
        lay.addWidget(title)

        sub = QLabel()
        sub.setStyleSheet("font-size: 10px; color: #64748b;")
        sub.setAlignment(Qt.AlignmentFlag.AlignCenter)
        sub.setWordWrap(True)          # 文案变长后不允许被左右裁掉
        # 现场要求（2026-11-27）：**三路都可以不连**，直接进主界面看历史数据 /
        # 改设置 / 导入导出序列；只有真正要下发动作、读机器人状态时才需要连接。
        self._bind_i18n(sub, "三路连接都可跳过：不连接也能进入主界面（相关功能不可用）")
        lay.addWidget(sub)

        # --- ROSBridge ---
        p = self._profile
        f1 = self._make_frame("sec", "ROSBridge")
        self._add_row(f1, "ros", "Host", p["ros_host"], "Port", p["ros_port"])
        self._add_conn_btn(f1, "ros")
        lay.addWidget(f1)

        # --- SSH 小脑 ---
        f2 = self._make_frame("sec2", "SSH (小脑)")
        self._add_row_ext(f2, "ssh_small",
                          "Host", p["small_host"], "Port", p["small_port"],
                          "User", p["small_user"], "密码", p["small_pwd"])
        self._add_jump_opt(f2)  # 小脑专用：可经大脑跳板转发
        self._add_conn_btn(f2, "ssh_small")
        lay.addWidget(f2)

        # --- SSH 大脑 ---
        f3 = self._make_frame("sec3", "SSH (大脑)")
        self._add_row_ext(f3, "ssh_big",
                          "Host", p["big_host"], "Port", p["big_port"],
                          "User", p["big_user"], "密码", p["big_pwd"])
        self._add_conn_btn(f3, "ssh_big")
        lay.addWidget(f3)

        # --- Progress steps ---
        prog = QFrame()
        prog.setStyleSheet("background: transparent;")
        ph = QHBoxLayout(prog)
        ph.setContentsMargins(0, 0, 0, 0)
        ph.setSpacing(4)
        s1 = self._step("1"); b1 = self._bar()
        s2 = self._step("2"); b2 = self._bar()
        s3 = self._step("3")
        self._step_widgets = [s1, s2, s3]
        self._step_bars = [b1, b2]
        ph.addWidget(s1); ph.addWidget(b1)
        ph.addWidget(s2); ph.addWidget(b2)
        ph.addWidget(s3)
        lay.addWidget(prog)

        # --- Status label ---
        self.lbl_st = QLabel("")
        self.lbl_st.setWordWrap(True)  # 长报错自动换行，避免撑宽界面
        self.lbl_st.setStyleSheet("font-size: 10px; color: #64748b;")
        self.lbl_st.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lbl_st.setMinimumHeight(16)
        lay.addWidget(self.lbl_st)

        # --- Enter button ---
        # 现场要求（2026-11-27）：**不连任何一路也能进主界面**，所以这里恒为可用态，
        # 不再等「至少连上一路」才放行。文案也从「连 接」改成「进入主界面」——
        # 连接动作由上面三张卡片各自的按钮承担，这个大按钮只负责进软件。
        self.btn_go = QPushButton()
        self._bind_i18n(self.btn_go, "进入主界面")
        self.btn_go.setFixedHeight(36)
        self.btn_go.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_go.setStyleSheet(
            "QPushButton { background: #ffffff; color: #16a34a; border: 1px solid #16a34a;"
            " font-size: 13px; font-weight: bold; border-radius: 6px; }"
            "QPushButton:hover { background: #16a34a; color: #fff; border-color: #16a34a; }"
            "QPushButton:pressed { background: #16a34a; color: #fff; border-color: #16a34a; }"
        )
        self.btn_go.setEnabled(True)
        self.btn_go.clicked.connect(self._on_enter)
        lay.addWidget(self.btn_go)

        outer.addWidget(box)
        # 构造完成即按当前语言刷一遍：语言按钮的初始文字也由这里给，
        # 否则中文态下按钮是个空框（只有点击后才被填上）。
        self._apply_language()

    # ------------------------------------------------------------------
    # 显示兜底（第 83 章）：保证窗口真的出现在屏幕上
    # ------------------------------------------------------------------
    def showEvent(self, event):
        super().showEvent(event)
        try:
            self._ensure_on_screen()
        except Exception:
            log_swallowed("login_dialog.py:showEvent")

    def _ensure_on_screen(self):
        """尺寸自适应 + 位置兜底，保证窗口完整可见。

        两件事，都是现场的「看不见」类问题：

        1. **高度**：`resize(420, 650)` 是写死的，第 81 章加了一行语言按钮后内容变高，
           底部的「连 接」大按钮被裁掉一截（按钮还在，但只露出一半，看起来像缺控件）。
           这里按 `sizeHint()` 放宽，上限取屏幕可用高度的 92%。
        2. **位置**：无边框 + 半透明窗口在某些会话下会被摆到屏幕外
           （Wayland 强制走 xcb、拔掉副屏、缩放突变），
           表现为**进程活着、日志正常、但屏幕上什么都看不到**，只能 Ctrl+C 结束。
           窗口与任何一块屏幕都不相交时，挪回当前屏居中并置顶。
        """
        from PyQt6.QtGui import QGuiApplication

        screens = QGuiApplication.screens()
        if not screens:
            return                       # 真没有屏幕（离屏测试）就不动
        target = self.screen() or QGuiApplication.primaryScreen()
        avail = target.availableGeometry()

        # 1) 高度不足就按内容放宽（不缩小已够的尺寸）；+8 是给底部留一点余量，
        #    sizeHint 在 2 倍缩放下会少算一两个像素，底部大按钮会被切掉下沿。
        hint_h = self.sizeHint().height() + 8
        max_h = max(480, int(avail.height() * 0.92))
        if hint_h > self.height():
            self.resize(self.width(), min(hint_h, max_h))

        # 2) 位置：完全在屏外才动，正常时不碰
        frame = self.frameGeometry()
        if not any(s.availableGeometry().intersects(frame) for s in screens):
            w, h = self.width(), self.height()
            self.move(avail.x() + (avail.width() - w) // 2,
                      avail.y() + (avail.height() - h) // 2)
            self.raise_()
            self.activateWindow()
            return

        # 3) 在屏内但被切掉一截（例如底边超出可用区域）时往上挪
        g = self.frameGeometry()
        if g.bottom() > avail.bottom():
            self.move(g.x(), max(avail.y(), avail.bottom() - g.height()))

    # ------------------------------------------------------------------
    # 语言（第 81 章）：静态文案登记 + 就地刷新，不重建对话框
    # ------------------------------------------------------------------
    def _bind_i18n(self, widget, key, kind="text"):
        """登记一个控件的静态文案；返回控件本身，方便链式使用。

        kind: text / html（加粗包裹）/ tooltip / placeholder
        """
        self._i18n_widgets.append((widget, key, kind))
        self._apply_i18n_one(widget, key, kind)
        return widget

    @staticmethod
    def _apply_i18n_one(widget, key, kind):
        text = i18n.tr(key)
        if kind == "html":
            widget.setText("<b>" + text + "</b>")
        elif kind == "tooltip":
            widget.setToolTip(text)
        elif kind == "placeholder":
            widget.setPlaceholderText(text)
        else:
            widget.setText(text)

    def _on_toggle_lang(self):
        """点击「🌐 语言」：中文 ↔ English，立即就地刷新本页。"""
        i18n.toggle_lang()
        self._apply_language()

    def _apply_language(self):
        """按当前语言刷新登录页全部文案与动态状态。

        ⚠️ 只改文本，**不碰** `_ros_client` / `_ssh_small` / `_ssh_big`，
        所以切换语言不会断开已经连上的链路，也不会丢 `connect_result` 的订阅关系。
        """
        # 三个连接按钮的文字由状态决定（连接中 / 已连接 / 可连接），
        # 这里先跳过「连接」这条静态绑定，交给下面的状态逻辑统一处理。
        btn_ids = {id(b) for b in getattr(self, "_btns", {}).values()}
        for widget, key, kind in getattr(self, "_i18n_widgets", []):
            if id(widget) in btn_ids:
                continue
            try:
                self._apply_i18n_one(widget, key, kind)
            except RuntimeError:
                # 控件已被销毁（对话框关闭过程中触发），忽略即可
                continue
        # 语言按钮自身：写**点一下会切到的**语言（中文界面 → English，英文界面 → 中文），
        # 而不是当前语言 —— 写「当前语言」用户看不出这按钮是干什么的。
        try:
            self.btn_lang.setText("🌐 " + i18n.other_lang_label())
            self.btn_lang.setToolTip(i18n.tr(
                "切换界面语言（中文 / English）。\n登录页与主界面各页面立即生效；"
                "未收录译文的条目保持中文，不会变成空白。"))
        except Exception:
            log_swallowed("login_dialog.py:_apply_language:btn_lang")
        # 三个连接按钮：连接中 / 已连接 / 可连接
        states = {
            "ros": self._ros_connected,
            "ssh_small": self._ssh_small_connected,
            "ssh_big": self._ssh_big_connected,
        }
        for key, btn in getattr(self, "_btns", {}).items():
            if key in getattr(self, "_connecting", set()):
                btn.setText(i18n.tr("连接中..."))
            elif states.get(key):
                if key == "ssh_small":
                    btn.setText(i18n.tr("已连接({mode})").format(
                        mode=i18n.tr(self._ssh_small_mode)))
                else:
                    btn.setText(i18n.tr("已连接"))
            else:
                btn.setText(i18n.tr("连接"))
        # 已连上至少一路时，状态栏那行成功提示也要跟着换语言
        count = sum(1 for v in states.values() if v)
        if count >= 1 and hasattr(self, "lbl_st"):
            self.lbl_st.setText(i18n.tr("✅ 已建立连接，可进入主界面"))

    def _make_frame(self, obj_name, title_text):
        """Create a section frame with title."""
        f = QFrame()
        f.setObjectName(obj_name)
        f.setStyleSheet(
            "QFrame#" + obj_name + " {"
            "  background: #f8fafc; border-radius: 8px; border: 1px solid #e2e8f0; }"
        )
        vl = QVBoxLayout(f)
        vl.setContentsMargins(12, 8, 12, 8)
        vl.setSpacing(6)
        # Title row
        h = QHBoxLayout()
        h.setContentsMargins(0, 0, 0, 0)
        d = QLabel("●")
        d.setStyleSheet("color: #64748b; font-size: 11px;")
        self._dots[obj_name] = d
        h.addWidget(d)
        tl = QLabel()
        self._bind_i18n(tl, title_text, "html")
        h.addWidget(tl)
        h.addStretch()
        vl.addLayout(h)
        return f

    def _add_row(self, parent_frame, key, l1, v1, l2, v2):
        """Add one row: Label Input | Label Input"""
        vl = parent_frame.layout()
        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(4)
        # Col 1
        lab1 = QLabel()
        lab1.setMinimumWidth(40)
        self._bind_i18n(lab1, l1)
        row.addWidget(lab1)
        e1 = QLineEdit(v1)
        e1.setMinimumHeight(24)
        e1.setStyleSheet("background:#fff; border:1px solid #e2e8f0; border-radius:3px; padding:2px 6px;")
        row.addWidget(e1)
        self._edits[key + "_" + l1] = e1
        # Col 2
        lab2 = QLabel()
        lab2.setMinimumWidth(40)
        self._bind_i18n(lab2, l2)
        row.addWidget(lab2)
        e2 = QLineEdit(v2)
        e2.setMinimumHeight(24)
        e2.setStyleSheet("background:#fff; border:1px solid #e2e8f0; border-radius:3px; padding:2px 6px;")
        row.addWidget(e2)
        self._edits[key + "_" + l2] = e2
        vl.addLayout(row)

    def _add_row_ext(self, parent_frame, key, l1, v1, l2, v2, l3, v3, l4, v4):
        """Add two rows."""
        vl = parent_frame.layout()
        # Row 1
        row1 = QHBoxLayout()
        row1.setContentsMargins(0, 0, 0, 0)
        row1.setSpacing(4)
        lab1 = QLabel(); lab1.setMinimumWidth(40); self._bind_i18n(lab1, l1); row1.addWidget(lab1)
        e1 = QLineEdit(v1); e1.setMinimumHeight(24)
        e1.setStyleSheet("background:#fff; border:1px solid #e2e8f0; border-radius:3px; padding:2px 6px;")
        row1.addWidget(e1)
        self._edits[key + "_" + l1] = e1
        lab2 = QLabel(); lab2.setMinimumWidth(40); self._bind_i18n(lab2, l2); row1.addWidget(lab2)
        e2 = QLineEdit(v2); e2.setMinimumHeight(24)
        e2.setStyleSheet("background:#fff; border:1px solid #e2e8f0; border-radius:3px; padding:2px 6px;")
        row1.addWidget(e2)
        self._edits[key + "_" + l2] = e2
        vl.addLayout(row1)
        # Row 2
        row2 = QHBoxLayout()
        row2.setContentsMargins(0, 0, 0, 0)
        row2.setSpacing(4)
        lab3 = QLabel(); lab3.setMinimumWidth(40); self._bind_i18n(lab3, l3); row2.addWidget(lab3)
        e3 = QLineEdit(v3); e3.setMinimumHeight(24)
        e3.setStyleSheet("background:#fff; border:1px solid #e2e8f0; border-radius:3px; padding:2px 6px;")
        row2.addWidget(e3)
        self._edits[key + "_" + l3] = e3
        lab4 = QLabel(); lab4.setMinimumWidth(40); self._bind_i18n(lab4, l4); row2.addWidget(lab4)
        e4 = QLineEdit(v4); e4.setMinimumHeight(24)
        e4.setEchoMode(QLineEdit.EchoMode.Password)
        e4.setStyleSheet("background:#fff; border:1px solid #e2e8f0; border-radius:3px; padding:2px 6px;")
        # 第 79 章：口令允许是空白字符（现场的小脑口令就是一个空格）。
        # 输入框对空格不显示任何内容，容易让人以为「没填进去」，这里用占位文字和提示说清楚。
        # 中英双语：占位文字与提示都登记，切换语言时就地改写
        self._bind_i18n(e4, "口令可为一个空格", "placeholder")
        self._bind_i18n(e4,
                        "SSH 与 sudo 用的口令。\n"
                        "口令本身是空白字符（例如一个空格）时，请在框内输入后再点连接；\n"
                        "输入框不会显示空格，但已生效。", "tooltip")
        row2.addWidget(e4)
        self._edits[key + "_" + l4] = e4
        vl.addLayout(row2)

    def _add_jump_opt(self, parent_frame):
        """小脑专用选项：经大脑（跳板机）转发连接。

        不勾选 → 先尝试本机直连小脑；直连失败且大脑 SSH 已连接时自动降级为跳转。
        勾选   → 跳过直连尝试，直接经大脑转发（适合小脑本来就不可直连的场景，
                  省掉每次等待直连超时的时间）。
        """
        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(4)
        cb = QCheckBox()
        self._bind_i18n(cb, "经大脑跳转连接（小脑不可直连时勾选）")
        self._bind_i18n(
            cb,
            "勾选后链路为：本机 → 大脑 → 小脑，由大脑把连接转发到小脑的 22 端口，"
            "需先成功连接 SSH(大脑)。\n"
            "不勾选时：先尝试直连小脑，直连失败且大脑已连接则自动改用跳转。",
            "tooltip")
        cb.setStyleSheet("font-size: 10px; color: #475569;")
        row.addWidget(cb)
        row.addStretch()
        parent_frame.layout().addLayout(row)
        # 回到登录页时保留上次的选择
        cb.setChecked(bool(self._profile.get("small_via_big", False)))
        self.chk_small_via_big = cb

    def _add_conn_btn(self, parent_frame, key):
        """Add connection button."""
        vl = parent_frame.layout()
        btn = QPushButton()
        self._bind_i18n(btn, "连接")
        btn.setFixedHeight(28)
        btn.setStyleSheet(
            "QPushButton { background: #ffffff; color: #2563eb; border: 1px solid #2563eb; border-radius: 4px;"
            " font-size: 11px; font-weight: bold; padding: 0 16px; }"
            "QPushButton:hover { background: #16a34a; color: #fff; border-color: #16a34a; }"
            "QPushButton:pressed { background: #16a34a; color: #fff; border-color: #16a34a; }"
        )
        btn.clicked.connect(lambda: self._connect(key))
        self._btns[key] = btn
        vl.addWidget(btn)

    def _step(self, n):
        l = QLabel(n)
        l.setStyleSheet("background: #e2e8f0; color: #64748b; border-radius: 12px;"
                        "font-size: 10px; font-weight: bold;")
        l.setAlignment(Qt.AlignmentFlag.AlignCenter)
        l.setFixedSize(24, 24)
        return l

    def _bar(self):
        f = QFrame()
        f.setStyleSheet("background: #e2e8f0; border-radius: 1px;")
        f.setFixedHeight(2)
        return f

    def _connect(self, key):
        if key == "ros":
            self._connect_ros()
        elif key == "ssh_small":
            self._connect_ssh_small()
        elif key == "ssh_big":
            self._connect_ssh_big()

    def _watch_connect(self, key, result, deadline_sec, host, port, timeout_msg):
        """轮询后台连接结果：**一旦完成立即刷新 UI**，并保留超时兜底。

        旧实现只在固定 `QTimer.singleShot(7000/16000, ...)` 里检查结果，
        即使 0.3 秒就连上了，界面也要等到 7s/16s 后才变「已连接」，
        表现为「连接页连接速度变慢」。这里改为短周期轮询 + 硬超时截止。
        """
        btn = self._btns.get(key)
        # 若该通道已有轮询器（重复点击），先停掉旧的，避免重复回调
        old = self._conn_timers.pop(key, None)
        if old is not None:
            try:
                old.stop()
            except Exception:
                log_swallowed("login_dialog.py:_watch_connect")
        timer = QTimer(self)
        timer.setInterval(120)
        deadline = time.monotonic() + float(deadline_sec)

        def poll():
            if result["done"]:
                timer.stop()
                self._conn_timers.pop(key, None)
                self._connecting.discard(key)
                if result["ok"]:
                    self._on_connect_success(key, result.get("mode", ""))
                else:
                    self._on_connect_fail(
                        key, result["err"] or i18n.tr("无法连接到 {host}:{port}").format(
                            host=host, port=port))
                if btn:
                    btn.setEnabled(True)
                return
            if time.monotonic() >= deadline:
                timer.stop()
                self._conn_timers.pop(key, None)
                self._connecting.discard(key)
                # 标记取消：worker 完成后会丢弃连接对象，避免状态漂移
                result["cancelled"] = True
                result["done"] = True
                self._on_connect_fail(key, timeout_msg)
                if btn:
                    btn.setEnabled(True)

        timer.timeout.connect(poll)
        self._conn_timers[key] = timer
        timer.start()

    def _on_connect_success(self, key, mode: str = ""):
        if key == "ros":
            self._ros_connected = True
        elif key == "ssh_small":
            self._ssh_small_connected = True
            self._ssh_small_mode = mode or "直连"
        elif key == "ssh_big":
            self._ssh_big_connected = True
        self._update_step_ui()
        btn = self._btns.get(key)
        if btn:
            # 小脑按钮上标出实际链路（直连 / 经大脑跳转），便于现场确认走了哪条路
            if key == "ssh_small":
                btn.setText(i18n.tr("已连接({mode})").format(
                    mode=i18n.tr(self._ssh_small_mode)))
            else:
                btn.setText(i18n.tr("已连接"))
            btn.setStyleSheet(
                "QPushButton { background: #ffffff; color: #16a34a; border: 1px solid #16a34a; border-radius: 4px;"
                " font-size: 11px; font-weight: bold; padding: 0 16px; }"
                "QPushButton:hover { background: #16a34a; color: #fff; border-color: #16a34a; }"
            )
        dot = self._dots.get(key)
        if dot:
            dot.setStyleSheet(
                "background: #16a34a; color: #fff; border-radius: 12px;"
                "font-size: 10px; font-weight: bold;"
            )

    def _on_connect_fail(self, key, msg):
        if key == "ros":
            self._ros_connected = False
            self._ros_client = None
        elif key == "ssh_small":
            self._ssh_small_connected = False
            self._ssh_small = None
        elif key == "ssh_big":
            self._ssh_big_connected = False
            self._ssh_big = None
        self._update_step_ui()
        btn = self._btns.get(key)
        if btn:
            btn.setText(i18n.tr("连接"))
            btn.setStyleSheet(
                "QPushButton { background: #ffffff; color: #dc2626; border: 1px solid #dc2626; border-radius: 4px;"
                " font-size: 11px; font-weight: bold; padding: 0 16px; }"
                "QPushButton:hover { background: #16a34a; color: #fff; border-color: #16a34a; }"
                "QPushButton:pressed { background: #16a34a; color: #fff; border-color: #16a34a; }"
            )
            QTimer.singleShot(2000, lambda: btn.setStyleSheet(
                "QPushButton { background: #ffffff; color: #2563eb; border: 1px solid #2563eb; border-radius: 4px;"
                " font-size: 11px; font-weight: bold; border: none; padding: 0 16px; }"
            ))
        dot = self._dots.get(key)
        if dot:
            dot.setStyleSheet(
                "background: #e2e8f0; color: #64748b; border-radius: 12px;"
                "font-size: 10px; font-weight: bold;"
            )
        # 尚无任何连接成功时，把失败原因显示出来（便于排查网络/密码问题）
        count = sum([self._ros_connected, self._ssh_small_connected, self._ssh_big_connected])
        if hasattr(self, "lbl_st") and msg and count == 0:
            self.lbl_st.setText(f"❌ {msg}")
            self.lbl_st.setStyleSheet("font-size: 10px; color: #dc2626;")

    def _update_step_ui(self):
        count = sum([self._ros_connected, self._ssh_small_connected, self._ssh_big_connected])
        steps = getattr(self, "_step_widgets", [])
        bars = getattr(self, "_step_bars", [])
        for i, s in enumerate(steps):
            if i < count:
                s.setStyleSheet(
                    "background: #16a34a; color: #fff; border-radius: 12px;"
                    "font-size: 10px; font-weight: bold;"
                )
            else:
                s.setStyleSheet(
                    "background: #e2e8f0; color: #64748b; border-radius: 12px;"
                    "font-size: 10px; font-weight: bold;"
                )
        for i, b in enumerate(bars):
            if i < count - 1:
                b.setStyleSheet("background: #16a34a; border-radius: 1px;")
            else:
                b.setStyleSheet("background: #e2e8f0; border-radius: 1px;")
        if count >= 1:
            self.btn_go.setEnabled(True)
            self.btn_go.setStyleSheet(
                "QPushButton { background: #ffffff; color: #16a34a; border: 1px solid #16a34a;"
                " font-size: 13px; font-weight: bold; border-radius: 6px; }"
                "QPushButton:hover { background: #16a34a; color: #fff; border-color: #16a34a; }"
                "QPushButton:pressed { background: #16a34a; color: #fff; border-color: #16a34a; }"
            )
            self.lbl_st.setText(i18n.tr("✅ 已建立连接，可进入主界面"))
            self.lbl_st.setStyleSheet("font-size: 10px; color: #16a34a;")
        else:
            # 一路都没连：**照样可以进**（现场要求）。按钮保持可用，
            # 只把提示改成中性说明，避免看起来像「必须连接才能继续」。
            self.btn_go.setEnabled(True)
            self.btn_go.setStyleSheet(
                "QPushButton { background: #ffffff; color: #16a34a; border: 1px solid #16a34a;"
                " font-size: 13px; font-weight: bold; border-radius: 6px; }"
                "QPushButton:hover { background: #16a34a; color: #fff; border-color: #16a34a; }"
                "QPushButton:pressed { background: #16a34a; color: #fff; border-color: #16a34a; }"
            )
            self.lbl_st.setText(i18n.tr("未连接 · 可直接进入，连上后功能更完整"))
            self.lbl_st.setStyleSheet("font-size: 10px; color: #64748b;")

    def _connect_ros(self):
        from ros.connection import BridgeClient
        host = self._edits.get("ros_Host").text().strip()
        port = int(self._edits.get("ros_Port").text().strip() or "9090")

        btn = self._btns.get("ros")
        if btn:
            self._connecting.add("ros")
            btn.setText(i18n.tr("连接中..."))
            btn.setEnabled(False)

        result = {"done": False, "ok": False, "err": "", "cancelled": False}

        def worker():
            try:
                client = BridgeClient(host=host, port=port)
                ok = client.connect(timeout=6.0)
                if result["cancelled"]:
                    # UI 已判超时，不再回写连接对象，避免状态漂移
                    try:
                        client.disconnect()
                    except Exception:
                        log_swallowed("login_dialog.py:373")
                    return
                if ok:
                    self._ros_client = client
                    result["ok"] = True
                else:
                    result["err"] = f"无法连接到 {host}:{port}"
            except Exception as e:
                result["err"] = str(e)
            finally:
                result["done"] = True

        threading.Thread(target=worker, daemon=True).start()

        # UI 超时略大于底层 ROS 连接超时(6s)；完成即刻生效
        self._watch_connect("ros", result, 7.0, host, port,
                            i18n.tr("连接超时（{host}:{port}），请检查网络").format(
                                host=host, port=port))

    def _connect_ssh_small(self):
        """连接小脑 SSH，支持「经大脑跳转」。

        链路选择（与参考版本 zj_humanoid_qt-test_version_1.0 的 `connect_ssh()` 一致）：
          - 默认：先尝试本机直连小脑；直连失败且大脑 SSH 已连接 → 自动经大脑跳转；
          - 勾选「经大脑跳转连接」：跳过直连尝试，直接经大脑转发，省去等待
            直连超时的时间（适合小脑本来就不可直连的现场）。

        跳转原理：在大脑的 SSH Transport 上开一条 `direct-tcpip` 通道，
        由大脑把连接转发到小脑的 22 端口，再在该通道上完成到小脑的 SSH 握手。
        握手成功后获得的 client 与直连完全同构（同样有 .ssh/.sftp/.run()），
        因此文件传输、常用脚本、服务操作等所有下游功能都无需改动。
        """
        from ssh.sftp_client import SshSftpClient
        host = self._edits.get("ssh_small_Host").text().strip()
        port = int(self._edits.get("ssh_small_Port").text().strip() or "22")
        user = self._edits.get("ssh_small_User").text().strip()
        pwd = self._edits.get("ssh_small_密码").text()

        btn = self._btns.get("ssh_small")
        if btn:
            self._connecting.add("ssh_small")
            btn.setText(i18n.tr("连接中..."))
            btn.setEnabled(False)

        prefer_jump = bool(getattr(self, "chk_small_via_big", None)
                           and self.chk_small_via_big.isChecked())
        big_ready = bool(self._ssh_big and getattr(self._ssh_big, "ssh", None)
                         and getattr(self._ssh_big, "sftp", None))
        if prefer_jump and not big_ready:
            # 明确要求走跳板却没连大脑：直接给出可执行的提示，避免干等超时
            self._on_connect_fail(
                "ssh_small",
                i18n.tr("已勾选「经大脑跳转连接」，但大脑 SSH 尚未连接，请先连接 SSH(大脑)"))
            if btn:
                btn.setText(i18n.tr("连接"))
                btn.setEnabled(True)
            return

        result = {"done": False, "ok": False, "err": "", "cancelled": False,
                  "mode": "直连"}

        def worker():
            try:
                if self._ssh_small:
                    try:
                        self._ssh_small.close()
                    except Exception:
                        log_swallowed("login_dialog.py:_connect_ssh_small")
                    self._ssh_small = None
                client = SshSftpClient()
                client.set_role("小脑")
                if prefer_jump:
                    client.connect_via_jump(
                        jump_client=self._ssh_big, host=host, port=port,
                        username=user, password=pwd)
                    result["mode"] = "经大脑跳转"
                else:
                    try:
                        client.connect(host=host, port=port,
                                       username=user, password=pwd)
                        result["mode"] = "直连"
                    except Exception as direct_err:
                        # 直连失败：大脑已连则经大脑做跳板转发再试一次
                        big_ok = bool(self._ssh_big
                                      and getattr(self._ssh_big, "ssh", None)
                                      and getattr(self._ssh_big, "sftp", None))
                        if not big_ok:
                            # 大脑也没连：原样报直连错误，并指出下一步该做什么
                            raise RuntimeError(i18n.tr(
                                "{err}（若小脑本就无法直连，请先连接 SSH(大脑) "
                                "再回来连小脑，届时会自动经大脑跳转）").format(err=direct_err))
                        self.lbl_st.setText(
                            i18n.tr("[WARN] 小脑直连失败，正在通过大脑跳转连接..."))
                        client.connect_via_jump(
                            jump_client=self._ssh_big, host=host, port=port,
                            username=user, password=pwd)
                        result["mode"] = "经大脑跳转"
                if result["cancelled"]:
                    try:
                        client.close()
                    except Exception:
                        log_swallowed("login_dialog.py:_connect_ssh_small")
                    return
                self._ssh_small = client
                self._ssh_small_mode = result["mode"]
                result["ok"] = True
            except Exception as e:
                result["err"] = str(e)
            finally:
                result["done"] = True

        threading.Thread(target=worker, daemon=True).start()

        # UI 超时略大于底层 SSH 连接超时(15s)；若大脑已连则可能还要再走一次跳转(8s)，故放宽
        deadline = 16.0 if (prefer_jump or not big_ready) else 25.0
        self._watch_connect("ssh_small", result, deadline, host, port,
                            i18n.tr("连接超时（{host}:{port}），请检查网络").format(
                                host=host, port=port))

    def _connect_ssh_big(self):
        from ssh.sftp_client import SshSftpClient
        host = self._edits.get("ssh_big_Host").text().strip()
        port = int(self._edits.get("ssh_big_Port").text().strip() or "22")
        user = self._edits.get("ssh_big_User").text().strip()
        pwd = self._edits.get("ssh_big_密码").text()

        btn = self._btns.get("ssh_big")
        if btn:
            self._connecting.add("ssh_big")
            btn.setText(i18n.tr("连接中..."))
            btn.setEnabled(False)

        result = {"done": False, "ok": False, "err": "", "cancelled": False}

        def worker():
            try:
                client = SshSftpClient()
                client.set_role("大脑")
                client.connect(host=host, port=port, username=user, password=pwd)
                if result["cancelled"]:
                    try:
                        client.close()
                    except Exception:
                        log_swallowed("login_dialog.py:480")
                    return
                self._ssh_big = client
                result["ok"] = True
            except Exception as e:
                result["err"] = str(e)
            finally:
                result["done"] = True

        threading.Thread(target=worker, daemon=True).start()

        # UI 超时略大于底层 SSH 连接超时(15s)；完成即刻生效
        self._watch_connect("ssh_big", result, 16.0, host, port,
                            i18n.tr("连接超时（{host}:{port}），请检查网络").format(
                                host=host, port=port))

    # --- Drag support for frameless window ---
    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            pos = event.globalPosition().toPoint() - self.pos()
            self._drag_pos = pos if pos.y() < 40 else None
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if hasattr(self, '_drag_pos') and self._drag_pos is not None:
            self.move(event.globalPosition().toPoint() - self._drag_pos)
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        self._drag_pos = None
        super().mouseReleaseEvent(event)

    def _current_profile(self) -> dict:
        """把当前表单内容导出为连接档案，供主界面「一键重连」复用。

        只包含连接参数，不含已建立的连接对象——重连时要用这些参数新建 client。
        """
        def v(key, default=""):
            e = self._edits.get(key)
            return e.text() if e is not None else default
        return {
            "ros_host": v("ros_Host", "192.168.217.100"),
            "ros_port": v("ros_Port", "9090"),
            "small_host": v("ssh_small_Host", "192.168.217.66"),
            "small_port": v("ssh_small_Port", "22"),
            "small_user": v("ssh_small_User", "nav01"),
            "small_pwd": v("ssh_small_密码", ""),
            "big_host": v("ssh_big_Host", "192.168.217.100"),
            "big_port": v("ssh_big_Port", "22"),
            "big_user": v("ssh_big_User", "naviai"),
            "big_pwd": v("ssh_big_密码", ""),
            "small_via_big": bool(getattr(self, "chk_small_via_big", None)
                                  and self.chk_small_via_big.isChecked()),
        }

    def _emit_result(self):
        """补发/发出连接结果（幂等，避免「进入主界面」与关闭时重复 emit）。"""
        if self._result_emitted:
            return
        self._result_emitted = True
        h = self._edits.get("ros_Host")
        host = h.text().strip() if h else "192.168.217.100"
        self.connect_result.emit(
            self._ros_client, self._ssh_small, self._ssh_big,
            self._edits.get("ssh_small_密码").text() if self._edits.get("ssh_small_密码") else "",
            self._edits.get("ssh_big_密码").text() if self._edits.get("ssh_big_密码") else "",
            host, self._ssh_small_mode, self._current_profile())

    def _on_enter(self):
        self._emit_result()
        self.all_connected.emit()
        self.accept()

    def closeEvent(self, event):
        """关闭时仅在确有连接建立的情况下补发连接结果，避免 emit 半连接对象。"""
        if self._ros_client or self._ssh_small or self._ssh_big:
            self._emit_result()
        super().closeEvent(event)
