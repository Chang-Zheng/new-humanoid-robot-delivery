"""09 关节自动标零 —— 设计稿 09.1 ~ 09.4。

四步：① 软件安装（传 sdktools 包）→ ② 作业前检查（清单全确认才放行）
→ ③ 自动标零（勾关节 + 下发 -m 6 自动 / -m 4 手动）→ ④ 结果验证（读 zeroOffset / 同步 / 重启嵌入式）。

右列固定三块：执行状态 / YAML 参数·校验结果 / 终端。命令一律走
`services/joint_calib.py`，命令串由 `core/joint_calibration.py` 按手册拼，
界面里不出现手写的 sdktools 参数。
"""

from __future__ import annotations

import os

from PyQt6.QtCore import Qt, QTimer
from PyQt6.QtWidgets import (
    QCheckBox, QFileDialog, QFrame, QGridLayout, QHBoxLayout, QLabel, QLineEdit,
    QScrollArea, QStackedWidget, QTextEdit, QVBoxLayout, QWidget,
)

from core import joint_calibration as JC
from core import robot_models as RM
from services.joint_calib import JointCalibService
from services.logbus import BUS
from ui import theme as T
from ui.dialogs import confirm
from ui.steps import StepTabs, StatusText, field_label, field_row, hint
from ui.widgets import Card, ClickLabel, PillButton, Select, TerminalBox, fill_select

STEPS = ["软件安装", "作业前检查", "自动标零", "结果验证"]

CHECK_ITEMS = [
    ("运动范围无障碍", "所有关节运动范围内无障碍物"),
    ("已用标零件标零", "重新标零件标零后必须再次运行限位测量"),
    ("外壳干净处理", "WA1/WA2 部分关节会碰外壳，需先完成测量"),
    ("驱动限位层已拆除", "必须保证测量关节的驱动限位已拆除"),
    ("关节不在极限位置", "若触发保护/超限报警，特别是 Elbow / Knee"),
    ("WristPitch 结束", "向最大限位运行可能因线束无法到达限位，这是可接受的"),
    ("双臂展开姿态", "WA1/WA2 须双臂展开，且上臂不触碰也不碰撞"),
]

VERIFY_RULES = [
    "YAML 中 zeroOffset 值会被修改，该值为实际零位偏移量。",
    "重启嵌入式（systemctl restart sdk_autostart.service），服务重新加载 YAML，"
    "所有关节回位到指定零位。",
    "回到原位人工判别确认一次，随后才可宣告标零成功。",
]

FAQ = [
    "触发保护 / 超限保护：所有关节运行前必须不在最大/最小限位，特别是 Elbow 和 Knee。",
    "sdkp 通讯不上 / sdktools 卡在连接界面：确认运行 SDK 时指定了 -c（sudo ./run.sh -c）。",
    "仍连不上则先关中间件：sudo systemctl stop zj_humanoid.service。",
]


def _field_qss(mono: bool = False) -> str:
    return (
        f"QLineEdit{{background:{T.FIELD_BG};border:1px solid transparent;"
        f"border-radius:6px;padding:0 10px;color:{T.INK};"
        f"{T.font(11, 'regular', mono=mono, title=False)}}}"
        f"QLineEdit:focus{{border:1px solid {T.PRIMARY};background:{T.SURFACE};}}")


def _code_box(lines) -> QFrame:
    box = QFrame()
    box.setStyleSheet(f"background:{T.TERMINAL_BG};border:1px solid {T.TERMINAL_BORDER};"
                      "border-radius:6px;")
    lay = QVBoxLayout(box)
    lay.setContentsMargins(10, 6, 10, 6)
    lay.setSpacing(2)
    for text in lines:
        lb = QLabel(text)
        lb.setWordWrap(True)
        lb.setStyleSheet(T.label_qss(10, T.INK2, "regular", mono=True))
        lay.addWidget(lb)
    return box


def _bullet(text: str) -> QLabel:
    lb = QLabel("· " + text)
    lb.setWordWrap(True)
    lb.setStyleSheet(T.label_qss(11, T.INK2, "regular", title=False))
    return lb


def _wide_field(edit: QWidget, *buttons) -> QWidget:
    """输入框吃掉剩余宽度、按钮靠右（`field_row` 里非末位控件不会自动拉伸）。"""
    w = QWidget()
    lay = QHBoxLayout(w)
    lay.setContentsMargins(0, 0, 0, 0)
    lay.setSpacing(8)
    lay.addWidget(edit, 1)
    for b in buttons:
        lay.addWidget(b)
    return w


class JointCalibPage(QWidget):
    def __init__(self, ctx=None, win=None, parent=None):
        super().__init__(parent)
        self.ctx = ctx
        self.win = win
        self.svc = JointCalibService(ctx) if ctx is not None else None
        self.cur = 0
        self.model = str(getattr(ctx, "robot_model", "") or "WA2").upper()
        if self.svc is not None:
            self.svc.model = self.model
        self._panels: dict[int, QWidget] = {}
        self._build()
        if self.svc is not None:
            self._bind()

    # ---------------------------------------------------------------- 外壳
    def _build(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(24, 20, 24, 20)
        root.setSpacing(13)

        tab_wrap = QFrame()
        tab_wrap.setStyleSheet(f"background:{T.SURFACE};border:1px solid {T.LINE};"
                               f"border-radius:{T.CARD_R}px;")
        tl = QVBoxLayout(tab_wrap)
        tl.setContentsMargins(0, 0, 0, 0)
        self.tabs = StepTabs(STEPS, 0)
        self.tabs.changed.connect(self._goto)
        tl.addWidget(self.tabs)
        root.addWidget(tab_wrap)

        body = QHBoxLayout()
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(13)
        self.card = Card(f"步骤 1 · {STEPS[0]}", caption="", header_h=44)
        cb = self.card.body_layout()
        cb.setContentsMargins(0, 0, 0, 0)
        cb.setSpacing(0)
        self.stack = QStackedWidget()
        self.stack.setStyleSheet("background:transparent;")
        cb.addWidget(self.stack, 1)
        cb.addWidget(self._build_nav())
        body.addWidget(self.card, 1)
        body.addWidget(self._build_right())
        root.addLayout(body, 1)

        for i in range(len(STEPS)):
            self.stack.addWidget(self._placeholder(i))
        self._switch(0, log=False)

    def _placeholder(self, i: int) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(16, 12, 16, 12)
        lay.addWidget(hint(f"步骤 {i + 1} · {STEPS[i]}"))
        lay.addStretch(1)
        return w

    def _build_nav(self) -> QWidget:
        bar = QFrame()
        bar.setFixedHeight(46)
        bar.setStyleSheet(f"background:transparent;border:none;"
                          f"border-top:1px solid {T.LINE_SOFT};")
        lay = QHBoxLayout(bar)
        lay.setContentsMargins(16, 0, 16, 0)
        lay.setSpacing(8)
        self.lbl_step = QLabel("步骤 1 / 4")
        self.lbl_step.setStyleSheet(T.label_qss(10, T.MUTED, "regular", mono=True))
        lay.addWidget(self.lbl_step)
        lay.addStretch(1)
        self.btn_prev = PillButton("← 上一步", T.INK2, T.SURFACE, T.BTN_BORDER,
                                   height=30, radius=15, pad=14)
        self.btn_prev.clicked.connect(lambda: self._goto(self.cur - 1))
        lay.addWidget(self.btn_prev)
        self.btn_next = PillButton("下一步 →", "#FFFFFF", T.PRIMARY, None,
                                   height=30, radius=15, pad=14)
        self.btn_next.clicked.connect(lambda: self._goto(self.cur + 1))
        lay.addWidget(self.btn_next)
        return bar

    def _build_right(self) -> QWidget:
        col = QWidget()
        col.setFixedWidth(300)
        col.setStyleSheet("background:transparent;border:none;")
        lay = QVBoxLayout(col)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(13)

        self.card_status = Card("执行状态", header_h=44)
        sb = self.card_status.body_layout()
        sb.setContentsMargins(14, 8, 14, 12)
        sb.setSpacing(8)
        self.st_sdk = StatusText("SDK 进程: 未检测", T.MUTED)
        self.st_cmd = StatusText("命令状态: 空闲", T.SUCCESS)
        self.st_emb = StatusText("嵌入式: 未知", T.MUTED)
        for w in (self.st_sdk, self.st_cmd, self.st_emb):
            sb.addWidget(w)
        row = QWidget()
        rl = QHBoxLayout(row)
        rl.setContentsMargins(0, 0, 0, 0)
        rl.setSpacing(8)
        self.btn_check = PillButton("检测进程", T.INK2, T.SURFACE, T.BTN_BORDER,
                                    height=28, radius=14, pad=10)
        self.btn_check.clicked.connect(self._check_sdk)
        rl.addWidget(self.btn_check)
        # 前置自检：sudo 免密 / SDK 目录 / 中间件占用 —— 这三项任一不过，
        # 后面点「开始自动标零」都只会得到一句「命令失败」
        self.btn_pre = PillButton("前置自检", T.INK2, T.SURFACE, T.BTN_BORDER,
                                  height=28, radius=14, pad=10)
        self.btn_pre.clicked.connect(self._preflight)
        rl.addWidget(self.btn_pre)
        self.btn_stop_cmd = PillButton("停止当前命令", T.MUTED, T.SURFACE,
                                       T.BTN_BORDER, height=28, radius=14, pad=10)
        self.btn_stop_cmd.clicked.connect(self._stop)
        rl.addWidget(self.btn_stop_cmd)
        rl.addStretch(1)
        sb.addWidget(row)
        lay.addWidget(self.card_status)

        self.card_yaml = Card("YAML 参数 / 校验结果", header_h=40)
        yb = self.card_yaml.body_layout()
        yb.setContentsMargins(10, 6, 10, 10)
        self.txt_yaml = QTextEdit()
        self.txt_yaml.setReadOnly(True)
        self.txt_yaml.setMinimumHeight(120)
        self.txt_yaml.setStyleSheet(
            f"QTextEdit{{background:{T.TERMINAL_BG};"
            f"border:1px solid {T.TERMINAL_BORDER};border-radius:6px;"
            f"padding:8px;color:{T.INK2};"
            f"{T.font(10, 'regular', mono=True)}}}")
        self.txt_yaml.setPlainText(
            "尚未读取渲染 YAML。\n点击步骤 3 / 4 中的「读取」按钮。")
        yb.addWidget(self.txt_yaml, 1)
        lay.addWidget(self.card_yaml, 1)

        self.card_term = Card("终端", header_h=40, actions=[("清空", T.MUTED, "regular")])
        self.card_term.action_map["清空"].clicked.connect(self._clear_term)
        tb = self.card_term.body_layout()
        tb.setContentsMargins(10, 6, 10, 10)
        self.term_box = TerminalBox(source="小脑")
        tb.addWidget(self.term_box, 1)
        self.term = self.term_box.terminal
        lay.addWidget(self.card_term, 2)
        return col

    # ---------------------------------------------------------------- 绑定
    def _bind(self):
        self.svc.log.connect(self._log)
        self.svc.sdk_dir.connect(self._on_sdk_dir)
        self.svc.embedded.connect(self._on_embedded)
        self.svc.yaml_ready.connect(self._on_yaml)
        self.svc.verify_ready.connect(self._on_verify)
        self.svc.offsets.connect(self._on_offsets)
        self.svc.progress.connect(self._on_progress)
        self.svc.busy.connect(self._on_busy)
        self.svc.done.connect(self._on_done)

    def _log(self, level: str, text: str):
        # Terminal.append_line 自己会镜像进全量日志，这里不再重复 push
        self.term.append_line(level, text)

    def _clear_term(self):
        self.term.clear()

    # ---------------------------------------------------------------- 导航
    def _panel(self, i: int) -> QWidget:
        if i not in self._panels:
            w = getattr(self, f"_p{i + 1}")()
            self._panels[i] = w
            self.stack.addWidget(w)
        return self._panels[i]

    def _goto(self, idx: int):
        """切步：第 2 步的清单必须全确认，才能进入第 3 / 4 步。"""
        if idx < 0 or idx >= len(STEPS):
            return
        if idx > 1 and not self._all_checked():
            self._log("WARN", "[WARN] 作业前检查清单未全部确认，不能进入自动标零")
            self.tabs.set_current(self.cur)
            return
        self._switch(idx)

    def _switch(self, idx: int, log: bool = True):
        self.cur = idx
        self.stack.setCurrentWidget(self._panel(idx))
        self.tabs.set_current(idx)
        self.card.title_label.setText(f"步骤 {idx + 1} · {STEPS[idx]}")
        self.card.set_caption(self._caption(idx))
        self.lbl_step.setText(f"步骤 {idx + 1} / {len(STEPS)}")
        self.btn_prev.set_enabled(idx > 0)
        last = idx == len(STEPS) - 1
        self.btn_next.set_text("✓ 已完成" if last else "下一步 →")
        self.btn_next.set_enabled(not last)
        if log:
            self._log("INFO", f"[INFO] 步骤{idx + 1} · {STEPS[idx]}")

    def _caption(self, idx: int) -> str:
        return {
            0: "命令只发小脑 PICO · 装完包后必须进入零位模式（-c）",
            1: "未全部确认不得进入下一步",
            2: "sdktools -m 6 · 自动模式 --save",
            3: "以现场确认为准",
        }.get(idx, "")

    # ---------------------------------------------------------------- 步骤 1
    def _p1(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(16, 12, 16, 12)
        lay.setSpacing(10)
        lay.addWidget(hint("SDK 自带的 sdktools 可能不是最新版。把 tar 包拷到 SDK 目录，"
                           "解压、替换文件并 chmod +x；本页命令只发小脑（PICO），"
                           "大脑（ORIN）不参与。", size=11, color=T.INK2))

        lay.addWidget(hint("① 安装目标目录", size=11, color=T.INK2, wrap=False))
        self.ed_dir = QLineEdit(JC.SDK_DIR)
        self.ed_dir.setReadOnly(True)
        self.ed_dir.setFixedHeight(28)
        self.ed_dir.setStyleSheet(_field_qss(mono=True))
        btn_probe = PillButton("重新探测", T.INK2, T.SURFACE, T.BTN_BORDER,
                               height=28, radius=14, pad=12)
        btn_probe.clicked.connect(self._probe)
        lay.addWidget(_wide_field(self.ed_dir, btn_probe))

        lay.addWidget(_code_box([
            "解压：cd " + JC.SDK_DIR + " && tar -zxvf sdktools_x.x.x.tar.gz",
            "替换：cp -rf ./sdktools_x.x.x/* ./",
            "赋权：chmod +x sdktools zeroing.py",
        ]))

        lay.addWidget(hint("② 选择 sdktools tar 包", size=11, color=T.INK2, wrap=False))
        self.ed_tar = QLineEdit()
        self.ed_tar.setReadOnly(True)
        self.ed_tar.setFixedHeight(28)
        self.ed_tar.setPlaceholderText("选择 sdktools_x.x.x.tar.gz 文件")
        self.ed_tar.setStyleSheet(_field_qss(mono=True))
        btn_browse = PillButton("浏览…", T.INK2, T.SURFACE, T.BTN_BORDER,
                                height=28, radius=14, pad=12)
        btn_browse.clicked.connect(self._pick_tar)
        lay.addWidget(_wide_field(self.ed_tar, btn_browse))

        self.bar_install = QFrame()
        self.bar_install.setFixedHeight(6)
        self.bar_install.setStyleSheet(f"background:{T.LINE};border:none;border-radius:3px;")
        self.bar_install_fill = QFrame(self.bar_install)
        self.bar_install_fill.setGeometry(0, 0, 0, 6)
        self.bar_install_fill.setStyleSheet(f"background:{T.PRIMARY};border:none;"
                                            "border-radius:3px;")
        self.lbl_install = hint("0 %", wrap=False)
        prow = QWidget()
        prl = QHBoxLayout(prow)
        prl.setContentsMargins(0, 0, 0, 0)
        prl.setSpacing(8)
        prl.addWidget(hint("安装进度", wrap=False))
        prl.addWidget(self.bar_install, 1)
        prl.addWidget(self.lbl_install)
        lay.addWidget(prow)

        # 手册第一步的最后一句是「安装包安装完毕后进入零位模式 -c」。这句放在安装进度**下方**：
        # 装完包紧接着就要做，位置跟着进度条走比堆在页首更顺。
        # 漏了它后面 sdktools 只会回一句「SDK 运行中」——所以单独一条蓝底提示 + 蓝色按钮。
        must = QFrame()
        must.setObjectName("jcMustBar")
        # 容器 QSS 必须带选择器：无选择器会把 border 一起套给子 QLabel（双描边）。
        must.setStyleSheet(f"QFrame#jcMustBar{{background:{T.PRIMARY_SOFT};"
                           f"border:1px solid {T.PRIMARY};border-radius:6px;}}")
        ml = QHBoxLayout(must)
        ml.setContentsMargins(10, 7, 10, 7)
        ml.setSpacing(8)
        mtxt = QLabel("安装包安装完毕后必须进入零位模式（-c）才能执行标零")
        mtxt.setWordWrap(True)
        mtxt.setStyleSheet(T.label_qss(11, T.INK, "regular", title=False))
        ml.addWidget(mtxt, 1)
        lay.addWidget(must)

        lay.addStretch(1)
        row = QWidget()
        rl = QHBoxLayout(row)
        rl.setContentsMargins(0, 0, 0, 0)
        rl.setSpacing(8)
        btn = PillButton("安装 sdktools", "#FFFFFF", T.PRIMARY, None, height=32,
                         radius=16, pad=16)
        btn.clicked.connect(self._install)
        rl.addWidget(btn)
        # 手册要求：安装完包必须「重启嵌入式 -c」。原来这里只有一个灰色「运行 SDK」，
        # 它直接 nohup run.sh -c，不会先关掉开机自启的正常 SDK，等于让两个进程抢电控。
        # 现在改成一个动作做完整件事：停嵌入式 → 按 PID 结束旧进程 → run.sh -c。
        btn_zero = PillButton("零位模式", "#FFFFFF", T.PRIMARY, None,
                              height=32, radius=16, pad=16)
        btn_zero.setToolTip("进入零位模式（-c）：先停 sdk_autostart.service 并结束旧 SDK 进程，"
                            "再以 ./run.sh -c 启动，等待主程序加载 robotfull_zeroing.yaml")
        btn_zero.clicked.connect(self._run_zero_sdk)
        rl.addWidget(btn_zero)
        for text, fn in (("停止 SDK", self._stop_sdk), ("关闭中间件", self._stop_mw)):
            b = PillButton(text, T.INK2, T.SURFACE, T.BTN_BORDER, height=32,
                           radius=16, pad=14)
            b.clicked.connect(fn)
            rl.addWidget(b)
        rl.addStretch(1)
        lay.addWidget(row)
        return w

    def _pick_tar(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "选择 sdktools 安装包", "",
            "压缩包 (*.tar.gz *.tgz);;所有文件 (*)")
        if path:
            self.ed_tar.setText(path)

    def _install(self):
        if self.svc is None:
            return
        self.svc.install(self.ed_tar.text())

    def _probe(self):
        if self.svc is not None:
            self.svc.probe()

    def _preflight(self):
        if self.svc is not None:
            self.svc.preflight()

    def _run_sdk(self):
        if self.svc is not None:
            self.svc.run_sdk()

    def _run_zero_sdk(self):
        """步骤 1 的「零位模式」——安装完包后的必做动作。"""
        if self.svc is None:
            return
        ans = confirm(self, "进入零位模式（-c）",
                      "将依次执行：\n"
                      "  ① 停止嵌入式服务 sdk_autostart.service；\n"
                      "  ② 按 PID 结束当前 SDK 进程；\n"
                      "  ③ 以 ./run.sh -c 启动（主程序加载 robotfull_zeroing.yaml）。\n\n"
                      "过程中机器人电控失能约 10–40 秒，不可运动。\n"
                      "确认现场已做好支撑、并允许中断当前运行？",
                      ok_text="开始", cancel_text="取消")
        if ans != "ok":
            self._log("INFO", "[INFO] 已取消切零位模式")
            return
        self.svc.run_zero_sdk()

    def _stop_sdk(self):
        if self.svc is not None:
            self.svc.stop_sdk()

    def _stop_mw(self):
        if self.svc is not None:
            self.svc.stop_middleware()

    # ---------------------------------------------------------------- 步骤 2
    def _p2(self) -> QWidget:
        w = QWidget()
        outer = QVBoxLayout(w)
        outer.setContentsMargins(16, 12, 16, 12)
        outer.setSpacing(8)
        outer.addWidget(hint("以下每一项都必须逐条确认，未全部确认不得开始自动标零。",
                             size=11, color=T.INK2))

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setStyleSheet("QScrollArea{background:transparent;border:none;}")
        scroll.viewport().setStyleSheet("background:transparent;")
        host = QWidget()
        host.setStyleSheet("background:transparent;border:none;")
        lay = QVBoxLayout(host)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(7)
        lay.addWidget(hint("作业前检查清单", size=11, color=T.INK, wrap=False))
        self.chk2: list[QCheckBox] = []
        for title, desc in CHECK_ITEMS:
            row = QWidget()
            rl = QHBoxLayout(row)
            rl.setContentsMargins(0, 0, 0, 0)
            rl.setSpacing(14)
            cb = QCheckBox(title)
            cb.setStyleSheet(
                f"QCheckBox{{color:{T.INK};{T.font(11, 'regular', title=False)}spacing:8px;}}"
                f"QCheckBox::indicator{{width:14px;height:14px;border-radius:3px;"
                f"border:1px solid {T.BTN_BORDER};background:{T.SURFACE};}}"
                f"QCheckBox::indicator:checked{{background:{T.PRIMARY};"
                f"border:1px solid {T.PRIMARY};}}")
            cb.stateChanged.connect(lambda *_: self._refresh_ready())
            rl.addWidget(cb)
            rl.addWidget(hint(desc, size=10, color=T.MUTED, wrap=False), 1)
            lay.addWidget(row)
            self.chk2.append(cb)

        lay.addSpacing(6)
        # 关节口径的机型只有 4 套结构；U2 与 WA1 同表、WA2-LS 与 WA2 同表，
        # 但现场要能明确选到，所以在下拉里单列（`core.robot_models.JOINT_MODELS`）。
        self.sel_model = Select(list(RM.JOINT_MODELS), width=112)
        fill_select(self.sel_model, self.model)
        self.sel_model.currentTextChanged.connect(self._on_model)
        btn_read = PillButton("读取机器人型号", T.INK2, T.SURFACE, T.BTN_BORDER,
                              height=28, radius=14, pad=12)
        btn_read.clicked.connect(self._read_model)
        mrow = field_row(field_label("机型"), self.sel_model,
                         hint("自动识别", wrap=False), btn_read, None)
        lay.addWidget(mrow)
        self.hint_model = hint(JC.model_status_text(self.model))
        lay.addWidget(self.hint_model)
        lay.addStretch(1)
        scroll.setWidget(host)
        outer.addWidget(scroll, 1)

        self.btn_ready = PillButton("✓ 已逐项确认，进入自动标零 →", "#FFFFFF",
                                    T.PRIMARY, None, height=34, radius=17, pad=18)
        self.btn_ready.clicked.connect(lambda: self._goto(2))
        bhold = QWidget()
        bhl = QHBoxLayout(bhold)
        bhl.setContentsMargins(0, 0, 0, 0)
        bhl.addWidget(self.btn_ready)
        bhl.addStretch(1)
        outer.addWidget(bhold)
        self._refresh_ready()
        return w

    def _all_checked(self) -> bool:
        if not hasattr(self, "chk2"):
            return False
        return all(cb.isChecked() for cb in self.chk2)

    def _refresh_ready(self):
        on = self._all_checked()
        if hasattr(self, "btn_ready"):
            self.btn_ready.set_enabled(on)

    def _on_model(self, text: str):
        self.model = (text or "WA2").upper()
        if self.svc is not None:
            self.svc.model = self.model
        self.hint_model.setText(JC.model_status_text(self.model))
        if 2 in self._panels:
            self._rebuild_joints()

    def _read_model(self):
        model = str(getattr(self.ctx, "robot_model", "") or "").upper()
        if not model:
            self._log("WARN", "[WARN] 未从连接信息读到机型，请手动选择")
            return
        if self.sel_model.findText(model) < 0:
            self.sel_model.addItem(model)
        self.sel_model.setCurrentText(model)
        self._log("OK", f"[OK] 读取到机型 {model} · {JC.model_status_text(model)}")

    # ---------------------------------------------------------------- 步骤 3
    def _p3(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(16, 12, 16, 12)
        lay.setSpacing(8)

        self.lbl_cur_model = hint(f"当前机型 {self.model}", size=11, color=T.INK,
                                  wrap=False)
        self.sel_p = Select(["0", "2"], width=70)
        lay.addWidget(field_row(self.lbl_cur_model, None,
                                field_label("sdktools -P"), self.sel_p,
                                hint("默认 0；仅 WA2 + SDK3.4.1 用 2", wrap=False)))
        self.sel_p.currentIndexChanged.connect(lambda *_: self._refresh_cmd())

        head = QWidget()
        hl = QHBoxLayout(head)
        hl.setContentsMargins(0, 0, 0, 0)
        hl.setSpacing(10)
        hl.addWidget(hint("选择要标零的关节（编号 0 基，即 -j 参数值）· 默认全选本机型全部可标零关节",
                          size=11, color=T.INK, wrap=False))
        hl.addStretch(1)
        # 分组按机型的《自动标零数据参考》来（core.joint_calibration.JOINT_GROUPS）：
        # I2 有 28 个可标零关节，只靠「全选 / 逐个勾」没法只做左右腿
        self._group_host = QWidget()
        self._group_host.setStyleSheet("background:transparent;border:none;")
        self._group_lay = QHBoxLayout(self._group_host)
        self._group_lay.setContentsMargins(0, 0, 0, 0)
        self._group_lay.setSpacing(10)
        hl.addWidget(self._group_host)
        clear_lb = ClickLabel("取消全选", 11, T.PRIMARY, "regular")
        clear_lb.clicked.connect(lambda: self._select_ids([]))
        hl.addWidget(clear_lb)
        lay.addWidget(head)

        grid_host = QWidget()
        grid_host.setStyleSheet("background:transparent;border:none;")
        self.grid = QGridLayout(grid_host)
        self.grid.setContentsMargins(0, 0, 0, 0)
        self.grid.setSpacing(6)
        lay.addWidget(grid_host)

        self.ed_ids = QLineEdit()
        self.ed_ids.setFixedHeight(28)
        self.ed_ids.setPlaceholderText("关节编号（逗号分隔，留空则按勾选自动拼）")
        self.ed_ids.setStyleSheet(_field_qss(mono=True))
        lay.addWidget(self.ed_ids)

        self.lbl_cmd = QLabel("")
        self.lbl_cmd.setWordWrap(True)
        self.lbl_cmd.setStyleSheet(
            f"background:{T.TERMINAL_BG};border:1px solid {T.TERMINAL_BORDER};"
            f"border-radius:6px;padding:8px 10px;color:{T.INK2};"
            f"{T.font(10, 'regular', mono=True)}")
        lay.addWidget(self.lbl_cmd)
        lay.addStretch(1)

        row = QWidget()
        rl = QHBoxLayout(row)
        rl.setContentsMargins(0, 0, 0, 0)
        rl.setSpacing(8)
        btn = PillButton("开始自动标零", "#FFFFFF", T.PRIMARY, None, height=32,
                         radius=16, pad=16)
        btn.clicked.connect(self._zero)
        rl.addWidget(btn)
        btn_stop = PillButton("停止", T.INK2, T.SURFACE, T.BTN_BORDER, height=32,
                              radius=16, pad=14)
        btn_stop.clicked.connect(self._stop)
        rl.addWidget(btn_stop)
        # 2026-11-30 现场要求加回：-m 4 手动标零（人工把关节掰到最大/最小）。
        # 排在「停止」之后、只读按钮之前：低频重操作，不和自动标零挤在一起好防误点。
        btn_manual = PillButton("手动标零", T.INK2, T.SURFACE, T.BTN_BORDER,
                                height=32, radius=16, pad=14)
        btn_manual.setToolTip("sdktools -m 4：人工把关节掰到最大/最小后按当前范围写零位")
        btn_manual.clicked.connect(self._manual_zero)
        rl.addWidget(btn_manual)
        btn_read = PillButton("读取 / 校验 YAML", T.INK2, T.SURFACE, T.BTN_BORDER,
                              height=32, radius=16, pad=14)
        btn_read.clicked.connect(self._read_yaml)
        rl.addWidget(btn_read)
        rl.addStretch(1)
        lay.addWidget(row)

        self._build_joints()
        return w

    def _build_joints(self):
        while self.grid.count():
            item = self.grid.takeAt(0)
            if item.widget():
                item.widget().setParent(None)
        self.joint_checks: dict[int, QCheckBox] = {}
        joints = JC.joints_for_model(self.model)
        if not joints:
            lb = hint(JC.model_status_text(self.model), size=10, color=T.DANGER)
            self.grid.addWidget(lb, 0, 0, 1, 3)
            self._build_groups()
            self._refresh_cmd()
            return
        for i, (jid, name) in enumerate(joints):
            cb = QCheckBox(f"{jid:<3}{name}")
            cb.setStyleSheet(
                f"QCheckBox{{color:{T.INK};{T.font(11, 'regular', mono=True, title=False)}"
                f"spacing:6px;}}"
                f"QCheckBox::indicator{{width:13px;height:13px;border-radius:3px;"
                f"border:1px solid {T.BTN_BORDER};background:{T.SURFACE};}}"
                f"QCheckBox::indicator:checked{{background:{T.PRIMARY};"
                f"border:1px solid {T.PRIMARY};}}")
            # 默认全选：标零通常就是整机一批做完，逐台勾 18 个太费事。
            # 勾选项来自 `joints_for_model()`，已按机型归一（WA2-LS 走 WA2 表），
            # 换机型时 `_rebuild_joints()` 会重建并重新全选，不会串到别的机型。
            cb.setChecked(True)
            cb.stateChanged.connect(lambda *_: self._refresh_cmd())
            self.grid.addWidget(cb, i // 3, i % 3)
            self.joint_checks[jid] = cb
        self._build_groups()
        self._refresh_cmd()

    def _build_groups(self):
        """按机型的分组（左右臂 / 脖子 / 左右腿 / 全部）生成快捷选择标签。"""
        if not hasattr(self, "_group_lay"):
            return
        while self._group_lay.count():
            item = self._group_lay.takeAt(0)
            w = item.widget()
            if w is not None:
                w.setParent(None)
        key, _status = JC.normalize_model(self.model)
        groups = JC.JOINT_GROUPS.get(key or "", {})
        for name, ids in groups.items():
            lb = ClickLabel(f"{name} ({len(ids)})", 11, T.PRIMARY, "regular")
            lb.setToolTip("勾选：" + ",".join(str(i) for i in ids))
            lb.clicked.connect(lambda _=None, ids=list(ids): self._select_ids(ids))
            self._group_lay.addWidget(lb)

    def _select_ids(self, ids):
        """只勾选给定编号（其余清空），供分组/取消全选使用。"""
        want = {int(i) for i in (ids or [])}
        for jid, cb in self.joint_checks.items():
            cb.blockSignals(True)
            cb.setChecked(jid in want)
            cb.blockSignals(False)
        self._refresh_cmd()

    def _rebuild_joints(self):
        self.lbl_cur_model.setText(f"当前机型 {self.model}")
        self._build_joints()

    def _selected_ids(self) -> list[int]:
        text = self.ed_ids.text().strip()
        if text:
            ids = []
            for tok in text.replace("，", ",").split(","):
                tok = tok.strip()
                if tok.isdigit():
                    ids.append(int(tok))
            return ids
        return [jid for jid, cb in self.joint_checks.items() if cb.isChecked()]

    def _refresh_cmd(self):
        ids = self._selected_ids()
        if not ids:
            self.lbl_cmd.setText("（未选择关节，命令预览为空）")
            return
        try:
            joined = JC.order_selected(self.model, ids)
        except ValueError as e:
            self.lbl_cmd.setText(f"[ERR] {e}")
            return
        self.lbl_cmd.setText(JC.auto_zero_cmd(joined, self.model, self._sdk341()))

    def _sdk341(self) -> bool:
        return hasattr(self, "sel_p") and self.sel_p.currentText() == "2"

    def _zero(self):
        ids = self._selected_ids()
        if self.svc is None:
            return
        if not ids:
            self._log("ERR", "[ERR] 先勾选要标零的关节")
            return
        ans = confirm(self, "确认开始自动标零（-m 6）",
                      "标零要求 SDK 以 -c 零位模式运行。\n"
                      "若当前是正常运行模式（开机自启的 run.sh），工具会：\n"
                      "  ① 先停止当前 SDK；\n"
                      "  ② 以 -c 零位模式重新启动（约 10–40 秒，过程中机器人不可运动）。\n\n"
                      "确认机械臂周围无人、已做好支撑，且现场允许中断当前运行？",
                      ok_text="开始标零", cancel_text="取消")
        if ans != "ok":
            self._log("INFO", "[INFO] 已取消自动标零")
            return
        self.svc.zero(ids, self.model, self._sdk341())

    def _manual_zero(self):
        """-m 4 手动标零：人工把关节掰到最大/最小，按掰出来的范围算零位并落盘。

        比自动标零更容易出事：范围是人工掰出来的，掰错就直接把错误的零位写进
        YAML（命令尾部自带 `&& sudo ./zeroing.py --save`），所以单独拦一道确认。
        """
        ids = self._selected_ids()
        if self.svc is None:
            return
        if not ids:
            self._log("ERR", "[ERR] 先勾选要手动标零的关节")
            return
        ans = confirm(self, "确认开始手动标零（-m 4）",
                      "手动标零需要人工把每个选中的关节依次掰到最大/最小位置，"
                      "程序按掰出来的范围计算零位，并在末尾执行 "
                      "sudo ./zeroing.py --save 落盘。\n\n"
                      "前置要求：\n"
                      "  ① 已进入零位模式（-c）；\n"
                      "  ② 相关关节的驱动限位已拆除；\n"
                      "  ③ 关节不在极限位置，运动范围内无障碍。\n\n"
                      "范围掰错会把错误的零位写进 YAML。确认继续？",
                      ok_text="开始手动标零", cancel_text="取消")
        if ans != "ok":
            self._log("INFO", "[INFO] 已取消手动标零")
            return
        self.svc.manual_zero(ids, self.model, self._sdk341())

    def _read_yaml(self):
        if self.svc is not None:
            self.svc.read_yaml()

    # 说明：本页的下发入口是「-m 6 自动标零」与「-m 4 手动标零」两个。
    # -m 5 验证仍按 2026-11-26 现场要求从界面移除（服务层方法保留，需要时可由脚本直接调用）；
    # -m 4 手动标零于 2026-11-30 按要求加回（人工掰范围写零位，走独立确认弹窗）。

    # ---------------------------------------------------------------- 步骤 4
    def _p4(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(16, 12, 16, 12)
        lay.setSpacing(8)
        lay.addWidget(hint("完成标零后 YAML 中 zeroOffset 会被修改（实际零位偏移量）；"
                           "重启嵌入式后所有关节应回到指定零位，且无明显偏差。",
                           size=11, color=T.INK2))
        lay.addWidget(hint("验证标准", size=11, color=T.INK, wrap=False))
        for text in VERIFY_RULES:
            lay.addWidget(_bullet(text))

        self.chk4 = QCheckBox("已重启嵌入式并确认所有关节回到零位")
        self.chk4.setStyleSheet(
            f"QCheckBox{{color:{T.INK};{T.font(11, 'regular', title=False)}spacing:8px;}}"
            f"QCheckBox::indicator{{width:14px;height:14px;border-radius:3px;"
            f"border:1px solid {T.BTN_BORDER};background:{T.SURFACE};}}"
            f"QCheckBox::indicator:checked{{background:{T.PRIMARY};"
            f"border:1px solid {T.PRIMARY};}}")
        lay.addWidget(self.chk4)

        row1 = QWidget()
        r1 = QHBoxLayout(row1)
        r1.setContentsMargins(0, 0, 0, 0)
        r1.setSpacing(8)
        # 顺序提示：先同步参数到全局（robotfull2robot.py 把 zeroOffset 写进全局配置），
        # 再重启嵌入式让它重新加载 YAML。反过来的话嵌入式读的还是旧参数，关节不回零。
        order = QFrame()
        order.setObjectName("jcOrderBar")
        order.setStyleSheet(f"QFrame#jcOrderBar{{background:{T.PRIMARY_SOFT};"
                            f"border:1px solid {T.PRIMARY};border-radius:6px;}}")
        ol = QHBoxLayout(order)
        ol.setContentsMargins(10, 7, 10, 7)
        otxt = QLabel("完成自动标零后请先「同步参数到全局」，再「重启嵌入式」。")
        otxt.setWordWrap(True)
        otxt.setStyleSheet(T.label_qss(11, T.INK, "medium", title=False))
        ol.addWidget(otxt, 1)
        lay.addWidget(order)

        row1 = QWidget()
        r1 = QHBoxLayout(row1)
        r1.setContentsMargins(0, 0, 0, 0)
        r1.setSpacing(8)
        for text, fn in (("同步参数到全局", self._sync), ("重启嵌入式", self._restart_embedded)):
            b = PillButton(text, "#FFFFFF", T.PRIMARY, None, height=30, radius=15,
                           pad=14)
            b.clicked.connect(fn)
            r1.addWidget(b)
        for text, fn in (("读取 zeroOffset", self._read_yaml),
                         ("检查 SDK 进程", self._check_sdk)):
            b = PillButton(text, T.INK2, T.SURFACE, T.BTN_BORDER, height=30,
                           radius=15, pad=12)
            b.clicked.connect(fn)
            r1.addWidget(b)
        r1.addStretch(1)
        lay.addWidget(row1)

        lay.addWidget(hint("常见问题排查", size=11, color=T.INK, wrap=False))
        for text in FAQ:
            lay.addWidget(_bullet(text))

        row2 = QWidget()
        r2 = QHBoxLayout(row2)
        r2.setContentsMargins(0, 0, 0, 0)
        r2.setSpacing(8)
        for text, fn in (("运行 SDK", self._run_sdk), ("停止 SDK", self._stop_sdk),
                         ("关闭中间件", self._stop_mw)):
            b = PillButton(text, T.INK2, T.SURFACE, T.BTN_BORDER, height=30,
                           radius=15, pad=12)
            b.clicked.connect(fn)
            r2.addWidget(b)
        r2.addStretch(1)
        lay.addWidget(row2)

        lay.addStretch(1)
        btn = PillButton("完成整个流程", "#FFFFFF", T.PRIMARY, None, height=32,
                         radius=16, pad=16)
        btn.clicked.connect(self._finish)
        lay.addWidget(btn, 0, Qt.AlignmentFlag.AlignLeft)
        return w

    def _sync(self):
        if self.svc is not None:
            self.svc.sync_params()

    def _restart_embedded(self):
        if self.svc is not None:
            self.svc.restart_embedded()

    def _finish(self):
        if not getattr(self, "chk4", None) or not self.chk4.isChecked():
            self._log("WARN", "[WARN] 还没确认关节回零，不能宣告标零成功")
            return
        self._log("OK", "[OK] 关节自动标零流程完成（以现场确认为准）")
        self.btn_next.set_text("✓ 已完成")
        self.btn_next.set_enabled(False)

    # ---------------------------------------------------------------- 服务回调
    def _check_sdk(self):
        if self.svc is not None:
            self.svc.check_sdk()

    def _stop(self):
        if self.svc is not None:
            self.svc.stop()

    def _on_sdk_dir(self, path: str):
        if hasattr(self, "ed_dir") and path:
            self.ed_dir.setText(path)

    def _on_embedded(self, state: str):
        # running = 服务 is-active 还是 activating（Type=forking + run.sh 常驻），
        # 但主程序已经在跑 → 对现场就是「运行中」，别显示成黄色「启动中」。
        color = T.SUCCESS if state in ("active", "running") else (
            T.DANGER if state == "failed" else T.MUTED)
        text = "运行中（主程序已就绪）" if state == "running" else state
        self.st_emb.set_state(f"嵌入式: {text}", color)

    def _on_progress(self, pct: int):
        if not hasattr(self, "bar_install"):
            return
        self._pct = max(0, min(100, int(pct)))
        self._apply_progress()
        self.lbl_install.setText(f"{self._pct} %")

    def _apply_progress(self):
        pct = getattr(self, "_pct", 0)
        self.bar_install_fill.setGeometry(
            0, 0, int(self.bar_install.width() * pct / 100), 6)

    def resizeEvent(self, e):
        super().resizeEvent(e)
        if hasattr(self, "bar_install"):
            self._apply_progress()

    def _on_busy(self, busy: bool):
        self.st_cmd.set_state("命令状态: 执行中" if busy else "命令状态: 空闲",
                              T.WARN if busy else T.SUCCESS)
        self.btn_stop_cmd.set_enabled(busy)

    def _on_done(self, name: str, ok: bool, msg: str):
        self._log("OK" if ok else "ERR", f"[{'OK' if ok else 'ERR'}] {name} {msg}".strip())
        if name in ("读取 SDK 目录", "检测 SDK 进程"):
            self.st_sdk.set_state(f"SDK 进程: {msg}", T.SUCCESS if ok else T.WARN)

    def _on_yaml(self, parsed: dict):
        lines = [f"共 {len(parsed)} 个关节块（{JC.ROBOTFULL_YAML}）", ""]
        for name, fields in list(parsed.items())[:40]:
            off = fields.get("zeroOffset", "-")
            lines.append(f"{name:<22} zeroOffset={off}")
        self.txt_yaml.setPlainText("\n".join(lines))

    def _on_verify(self, report: str, ok: bool):
        res = getattr(self.svc, "last_verify", None)
        if res:
            lines = [f"判据 ≤ {res['tolerance']}° · 超差 {len(res['over'])} 条 · "
                     f"缺块 {len(res['missing'])} 个", ""]
            rows = res["over"] or res["rows"]
            for r in rows[:12]:
                lines.append(f"{r['joint']}  {r['side']}  "
                             f"{r['diff']:.2f}°  {'超差' if r['over'] else 'OK'}")
            if len(rows) > 12:
                lines.append(f"… 其余 {len(rows) - 12} 条见终端输出")
            self.txt_yaml.setPlainText("\n".join(lines))
        else:
            self.txt_yaml.setPlainText(report)
        self._log("OK" if ok else "WARN",
                  f"[{'OK' if ok else 'WARN'}] 限位校验："
                  + ("全部在 1.0° 以内" if ok else "存在超差或缺块，见右侧"))

    def _on_offsets(self, rows: list):
        self._log("INFO", f"[INFO] zeroOffset 读取 {len(rows)} 条")

    # ---------------------------------------------------------------- 生命周期
    def on_show(self):
        if self.svc is None:
            return
        self.svc.model = self.model
        QTimer.singleShot(0, self.svc.probe)
