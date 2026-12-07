"""08 工厂测试 —— 设计稿 08.1 ~ 08.9（流程条 + 步骤条 + 步骤内容 + 执行日志）。

9 个步骤各自一块面板，共用一张「步骤」卡与一条横向步骤条：
- 顶部：流程状态进度、机器人 SN、开始/重置流程、生成测试报告；
- 中部左卡：当前步骤的内容 + 该步骤的动作按钮（文案带步骤号，与设计稿一致）；
- 中部右卡：执行日志（实时），所有服务层日志都汇到这里与「全量日志」。
"""

from __future__ import annotations

import os
from datetime import datetime

from PyQt6.QtCore import Qt, QTimer
from PyQt6.QtGui import QPixmap
from PyQt6.QtWidgets import (
    QCheckBox, QDialog, QFileDialog, QFrame, QGridLayout, QHBoxLayout, QLabel,
    QLineEdit, QScrollArea, QSizePolicy, QStackedWidget, QVBoxLayout, QWidget,
)

from core import robot_models as RM
from core.app_paths import app_base_dir
from services import factory_report as fr
from services.factory import (
    COLOR_ERR, COLOR_OK, COLOR_WARN, FAT_PLAN_STEPS, STEP1_ITEMS, FactoryService,
    fat_model, fat_model_note, fat_supported,
)
from services.logbus import BUS
from ui import theme as T
from ui.dialogs import confirm
from ui.steps import (
    StepDots, StatusText, Table, field_label, field_row, hint, now_hms,
)
from ui.widgets import Card, PillButton, Select, SwitchPill, TerminalBox

STEPS = ["软件模块检查", "中间件控制", "上肢 MoveJ", "灵巧手", "手指压力",
         "六维力", "语音播报", "相机图像", "底盘移动"]

STEP_KIND = ["check", "middleware", "movej", "dexhand", "pressure", "force",
             "media", "camera", "chassis"]

# 步骤7 语音：**只走 media_play**，与旧版一致。
# 中间件 1.5.2 起 /zj_humanoid/audio/tts_service 合成得出文本但播不出声，
# 旧版已统一改成 `media_play` 播机器人本地这个固定音频（内容「上肢启动成功」）。
ANNOUNCE_AUDIO = "/shared/audio/upperlimb_ready.wav"
ANNOUNCE_TEXT = "上肢启动成功"

FINGERS = ["拇指", "食指", "中指", "无名指", "小指"]

# 灵巧手脚本 --list-steps 只给步骤名，服务名按步骤语义映射（与 fat_mw_dexhand.py
# 的 SERVICE_NAMES 一一对应，仅用于展示，不影响执行）。
DEX_SERVICES = [
    ("恢复", "gesture_switch/dual · 2.0 s"),
    ("reset", "gesture_switch/dual · 2.0 s"),
    ("左手手势", "gesture_switch/left · 2.0 s"),
    ("右手手势", "gesture_switch/right · 2.0 s"),
    ("双手手势", "gesture_switch/dual · 2.0 s"),
    ("左手关节", "joint_switch/left · 2.0 s"),
    ("右手关节", "joint_switch/right · 2.0 s"),
    ("双手关节", "joint_switch/dual · 2.0 s"),
    ("关节状态", "hand/joint_states · —"),
]

SLOW_PARTS = {"waist", "walst", "lift", "lifting", "whole"}

# 步骤2 探测项 —— 必须与 `services.factory.step2_probe()` 里 emit 的顺序逐字一致，
# 否则表格拿不到行（服务端按下表名字回填）。口径 2026-11-26 按真机校准：
# 容器组是 compose 项目 `navi_project`，ROS master 不在大脑（看 rosbridge 9090）。
STEP2_ITEMS = ["BrainSense 安装", "BrainSense GUI", "中间件容器组", "compose 路径",
               "rosbridge 端口", "容器镜像版本", "异常 / 重启"]
STEP2_OK = {"通过", "命中", "可达", "运行中", "正常"}


def _dex_service(name: str) -> str:
    low = (name or "").lower()
    for key, svc in DEX_SERVICES:
        if key.lower() in low:
            return svc
    return "—"


def _field_qss() -> str:
    return (
        f"QLineEdit{{background:{T.FIELD_BG};border:1px solid transparent;"
        f"border-radius:6px;padding:0 10px;color:{T.INK};"
        f"{T.font(11, 'regular', title=False)}}}"
        f"QLineEdit:focus{{border:1px solid {T.PRIMARY};background:{T.SURFACE};}}")


def _checkbox(text: str, checked: bool = False) -> QCheckBox:
    cb = QCheckBox(text)
    cb.setChecked(checked)
    cb.setStyleSheet(
        f"QCheckBox{{color:{T.INK};{T.font(11, 'regular', title=False)}spacing:8px;}}"
        f"QCheckBox::indicator{{width:14px;height:14px;border-radius:3px;"
        f"border:1px solid {T.BTN_BORDER};background:{T.SURFACE};}}"
        f"QCheckBox::indicator:checked{{background:{T.PRIMARY};"
        f"border:1px solid {T.PRIMARY};}}"
    )
    return cb


IMAGE_TYPES = ("sensor_msgs/Image", "sensor_msgs/CompressedImage")


class AddCameraDialog(QDialog):
    """08.8「新增相机」：从现有图像话题里挑一路，起个名字加到画面墙。"""

    def __init__(self, items, existing=(), parent=None):
        super().__init__(parent)
        self.setWindowTitle("新增相机")
        self.setStyleSheet(f"QDialog{{background:{T.SURFACE};}}")
        self.setFixedSize(560, max(300, min(520, 210 + 27 * len(items))))
        self.picked = ""
        self.topic_name = ""
        self._boxes: list[tuple[QCheckBox, str, str]] = []

        lay = QVBoxLayout(self)
        lay.setContentsMargins(18, 16, 18, 14)
        lay.setSpacing(10)

        head = QWidget()
        hl = QHBoxLayout(head)
        hl.setContentsMargins(0, 0, 0, 0)
        hl.addWidget(field_label("选择话题"))
        hl.addStretch(1)
        hl.addWidget(hint(f"{len(items)} 个可用 · sensor_msgs/Image", wrap=False))
        lay.addWidget(head)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setStyleSheet(f"QScrollArea{{background:{T.SURFACE};"
                             f"border:1px solid {T.LINE};border-radius:8px;}}")
        host = QWidget()
        host.setStyleSheet("background:transparent;")
        vl = QVBoxLayout(host)
        vl.setContentsMargins(10, 8, 10, 8)
        vl.setSpacing(2)
        for name, typ in items:
            ok = str(typ) in IMAGE_TYPES
            row = QWidget()
            rl = QHBoxLayout(row)
            rl.setContentsMargins(0, 0, 0, 0)
            rl.setSpacing(10)
            cb = QCheckBox(name)
            cb.setEnabled(ok)
            cb.setStyleSheet(
                f"QCheckBox{{color:{T.INK if ok else T.MUTED};"
                f"{T.font(11, 'regular', mono=True, title=False)}spacing:8px;}}"
                f"QCheckBox::indicator{{width:14px;height:14px;border-radius:3px;"
                f"border:1px solid {T.BTN_BORDER};background:{T.SURFACE};}}"
                f"QCheckBox::indicator:checked{{background:{T.PRIMARY};"
                f"border:1px solid {T.PRIMARY};}}")
            cb.stateChanged.connect(lambda st, src=name: self._pick(src, st))
            rl.addWidget(cb, 1)
            meta = ("Image · 优先后端" if ok else f"{typ or '未发布'} · 不可选")
            mlb = hint(meta, wrap=False)
            rl.addWidget(mlb)
            vl.addWidget(row)
            if name in existing:
                cb.setEnabled(False)
                mlb.setText("已在画面墙")
            self._boxes.append((cb, name, typ))
        vl.addStretch(1)
        scroll.setWidget(host)
        lay.addWidget(scroll, 1)

        lay.addWidget(field_label("自定义名称"))
        self.ed_name = QLineEdit()
        self.ed_name.setFixedHeight(30)
        self.ed_name.setPlaceholderText("留空则取话题末段（如 head_rgb）")
        self.ed_name.setStyleSheet(
            f"QLineEdit{{background:{T.FIELD_BG};border:1px solid transparent;"
            f"border-radius:6px;padding:0 10px;color:{T.INK};"
            f"{T.font(11, 'regular', mono=True, title=False)}}}"
            f"QLineEdit:focus{{border:1px solid {T.PRIMARY};background:{T.SURFACE};}}")
        self.ed_name.textChanged.connect(self._on_name)
        lay.addWidget(self.ed_name)
        self.lbl_cnt = hint("0 / 24", wrap=False)
        lay.addWidget(field_row(
            hint("名称用于画面标题与日志；留空则取话题末段（head_rgb），同名会被覆盖。",
                 wrap=False), None, self.lbl_cnt))

        foot = QWidget()
        fl = QHBoxLayout(foot)
        fl.setContentsMargins(0, 4, 0, 0)
        fl.addStretch(1)
        btn_cancel = PillButton("取消", T.INK2, T.SURFACE, T.BTN_BORDER, height=30,
                                radius=15, pad=16)
        btn_cancel.clicked.connect(self.reject)
        fl.addWidget(btn_cancel)
        self.btn_ok = PillButton("添加相机", "#FFFFFF", T.PRIMARY, None, height=30,
                                 radius=15, pad=16)
        self.btn_ok.clicked.connect(self.accept)
        self.btn_ok.set_enabled(False)
        fl.addWidget(self.btn_ok)
        lay.addWidget(foot)

    def _pick(self, topic: str, state: int):
        if state == Qt.CheckState.Checked.value:
            for cb, name, _typ in self._boxes:
                if name != topic and cb.isChecked():
                    cb.blockSignals(True)
                    cb.setChecked(False)
                    cb.blockSignals(False)
            self.topic_name = topic
            self.picked = topic
            if not self.ed_name.text().strip():
                self.ed_name.setText(topic.rstrip("/").split("/")[-1][:24])
        elif self.topic_name == topic:
            self.topic_name = ""
            self.picked = ""
        self.btn_ok.set_enabled(bool(self.topic_name))

    def _on_name(self, text: str):
        self.lbl_cnt.setText(f"{min(len(text or ''), 24)} / 24")

    def result_values(self) -> tuple[str, str]:
        name = (self.ed_name.text() or "").strip()[:24]
        if not name:
            name = self.topic_name.rstrip("/").split("/")[-1][:24]
        return self.topic_name, name


class CameraTile(QFrame):
    """相机瓦片（固定槽位）：标题 + 画面 + 尺寸/帧率。

    ⚠️⚠️ **画面会「越订阅越大」的根因就在这个类**：`QLabel` 一旦
    `setPixmap()`，它的 `sizeHint`/`minimumSizeHint` 就变成**这张图的大小**；
    而这里缩放的尺寸又取自 `view.size()` —— 于是「布局给多大 → 缩这么大 →
    标签最小尺寸变成这么大 → 布局只好再给更大」正反馈，几帧之后瓦片撑爆
    容器、把旁边的格子挤出可视区。

    解法：画面的 `QLabel` 用 `QSizePolicy.Ignored` + `setMinimumSize(1, 1)`
    （`minimumSize` 优先级高于 `minimumSizeHint`，图的尺寸再也带不动布局）。
    另外保留一份原图，`resizeEvent` 里重绘，窗口缩放不用等下一帧。
    """

    def __init__(self, slot: int, parent=None):
        super().__init__(parent)
        self.slot = slot            # 0..5，位置固定，不随相机增删变
        self.setObjectName("camTile")
        self.name = ""              # 绑定的图像话题；空 = 空位
        self.title = ""
        self._img = None
        self._style_empty()
        self.setMinimumHeight(120)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(1, 1, 1, 1)
        lay.setSpacing(0)
        head = QFrame()
        head.setFixedHeight(26)
        head.setStyleSheet("background:transparent;border:none;"
                           f"border-bottom:1px solid {T.LINE_SOFT};")
        hl = QHBoxLayout(head)
        hl.setContentsMargins(10, 0, 10, 0)
        self.lbl_title = QLabel("空位")
        self.lbl_title.setStyleSheet(T.label_qss(10, T.INK2, "medium", title=False))
        hl.addWidget(self.lbl_title)
        hl.addStretch(1)
        lay.addWidget(head)
        self.view = QLabel("空位")
        self.view.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.view.setStyleSheet(self._view_style(empty=True))
        # 关键两行：别再让 pixmap 的尺寸决定控件尺寸
        self.view.setSizePolicy(QSizePolicy.Policy.Ignored,
                                QSizePolicy.Policy.Ignored)
        self.view.setMinimumSize(1, 1)
        lay.addWidget(self.view, 1)
        self.foot = QLabel("—")
        self.foot.setFixedHeight(24)
        self.foot.setStyleSheet(T.label_qss(10, T.MUTED, "regular", mono=True)
                                + "padding-left:10px;")
        lay.addWidget(self.foot)

    # ---------------------------------------------------------------- 样式
    def _style_occupied(self):
        # 必须带选择器：无选择器的 border 会一起套到子控件（标题条 / 画面标签），
        # 出现「格子里面还有一圈描边」的老问题（见项目红线第 13 条）。
        self.setStyleSheet(f"QFrame#camTile{{background:{T.SURFACE};"
                           f"border:1px solid {T.LINE};border-radius:8px;}}")

    @staticmethod
    def _view_style(empty: bool) -> str:
        """画面区底色：有相机 = 深色画布；空位 = 透明（露出外层虚线框）。"""
        bg = "transparent" if empty else "#1B1D21"
        return (f"background:{bg};color:{T.MUTED};"
                f"{T.font(10, 'regular', title=False)}")

    def _style_empty(self):
        """空位用虚线框：一眼看出「这是预留格，不是没信号的相机」。"""
        self.setStyleSheet(f"QFrame#camTile{{background:transparent;"
                           f"border:1px dashed {T.BTN_BORDER};border-radius:8px;}}")

    # ---------------------------------------------------------------- 绑定
    def bind(self, name: str, title: str, note: str = ""):
        self.name = name
        self.title = title or name
        self._img = None
        self._style_occupied()
        self.view.setStyleSheet(self._view_style(empty=False))
        self.lbl_title.setText(self.title)
        self.lbl_title.setStyleSheet(T.label_qss(10, T.INK, "medium", title=False))
        self.view.setText("等待图像")
        self.view.setPixmap(QPixmap())          # 清掉上一台相机的残影
        self.foot.setText(note or "—")
        self.setToolTip(name)

    def unbind(self):
        self.name = ""
        self.title = ""
        self._img = None
        self._style_empty()
        self.view.setStyleSheet(self._view_style(empty=True))
        self.lbl_title.setText("空位")
        self.lbl_title.setStyleSheet(T.label_qss(10, T.INK2, "medium", title=False))
        self.view.setPixmap(QPixmap())
        self.view.setText("空位 · 点「+ 新增相机」补充")
        self.foot.setText("—")
        self.setToolTip("")

    # ---------------------------------------------------------------- 画面
    def set_frame(self, image, meta: str):
        """QImage → 画面。

        ⚠️ `QImage.scaled()` 返回的还是 QImage，直接喂 `QLabel.setPixmap()`
        在 PyQt6 里是 TypeError；槽里未捕获异常会让 PyQt 直接 abort 整个进程
        —— 表现是「点开始订阅，程序无声退出、日志无 traceback」（真机实测
        exit=127）。必须先 `QPixmap.fromImage()`。
        """
        if image is None or image.isNull() or not self.name:
            return
        self._img = image
        self._render()
        self.foot.setText(meta)

    def _render(self):
        if self._img is None or self._img.isNull():
            return
        size = self.view.size()
        if size.width() < 24 or size.height() < 18:
            return                     # 还没布局好，等 resizeEvent 再来
        scaled = self._img.scaled(size, Qt.AspectRatioMode.KeepAspectRatio,
                                  Qt.TransformationMode.SmoothTransformation)
        self.view.setPixmap(QPixmap.fromImage(scaled))

    def resizeEvent(self, event):      # noqa: N802 - Qt 命名
        super().resizeEvent(event)
        self._render()


class FactoryPage(QWidget):
    def __init__(self, ctx=None, win=None, parent=None):
        super().__init__(parent)
        self.ctx = ctx
        self.win = win
        self.svc = FactoryService(ctx) if ctx is not None else None
        self.state = 0                     # 已完成的步骤数
        self.cur = 0                       # 当前步骤索引
        self.done = [False] * len(STEPS)
        self.sn = ""
        self.tiles: dict[str, CameraTile] = {}     # 话题 → 已绑定的瓦片
        self._slots: list[CameraTile] = []         # 6 个固定槽位（位置不随增删变）
        self._slot_names: list[str] = []           # 槽位里的话题（按槽位顺序）
        self.customs: dict[str, str] = {}          # 话题 → 自定义名称
        self.values: dict[int, dict] = {i: {} for i in range(len(STEPS))}
        self._frames: dict[str, str] = {}      # 话题 → 最新帧 PNG（进报告用）
        self._frame_ts: dict[str, float] = {}
        self._live_names: set[str] = set()     # 真收到画面的路
        self._live_meta: dict[str, str] = {}   # 话题 → "1280×720"
        self._sub_names: list[str] = []        # 本次订阅的路（核对静默用）
        self._panels: dict[int, QWidget] = {}
        self._probed: set[int] = set()
        # 每个步骤**独立的日志缓冲**：原实现只有一个终端，切步骤时旧内容留在原地，
        # 于是步骤5 的日志里混着步骤3 的 37 行动作输出，现场没法按步看。
        # 这里按「日志属于哪一步」分桶，切步骤时重放本步那桶。
        self._logs: dict[int, list[tuple[str, str]]] = {
            i: [] for i in range(len(STEPS))}
        self._busy: set[int] = set()        # 正在跑后台任务的步（0 基）
        self._hint_step: int | None = None  # 还没等到结果的短请求属于哪一步
        self._done_at: dict[int, str] = {}  # 步骤 → 完成时间（进报告）
        self._build()
        if self.svc is not None:
            self._bind()

    # ---------------- 外壳 ----------------
    def _build(self):
        # 正常内容与「暂不支持」说明面板共用整页：I2 / I3 进来直接切到说明，
        # 底下任何按钮都点不到（见 _apply_support）。
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        self.view_stack = QStackedWidget()
        outer.addWidget(self.view_stack)

        self._normal = QWidget()
        root = QVBoxLayout(self._normal)
        root.setContentsMargins(24, 20, 24, 20)
        root.setSpacing(13)

        root.addWidget(self._build_flow())
        dots_card = QFrame()
        dots_card.setStyleSheet(f"background:{T.SURFACE};border:1px solid {T.LINE};"
                                f"border-radius:{T.CARD_R}px;")
        dl = QVBoxLayout(dots_card)
        dl.setContentsMargins(8, 2, 8, 2)
        self.dots = StepDots(STEPS, 0, clickable=True, auto_done=False)
        self.dots.changed.connect(self._switch)
        # 完成标记只由「完成本项」写入，点图标切步骤不会把前序步骤涂绿
        self.dots.set_done(self.done)
        dl.addWidget(self.dots)
        root.addWidget(dots_card)

        body = QHBoxLayout()
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(13)
        self.card = Card("步骤 1", caption="", header_h=44)
        self.stack = QStackedWidget()
        self.stack.setStyleSheet("background:transparent;")
        cb = self.card.body_layout()
        cb.setContentsMargins(0, 0, 0, 0)
        cb.setSpacing(0)
        cb.addWidget(self.stack)
        body.addWidget(self.card, 1)

        self.log_card = Card("执行日志", caption="步骤1 · 检查输出", header_h=44)
        self.log_card.setFixedWidth(300)
        lb = self.log_card.body_layout()
        lb.setContentsMargins(10, 10, 10, 12)
        self.term_box = TerminalBox(source="小脑")
        lb.addWidget(self.term_box, 1)
        self.term = self.term_box.terminal
        body.addWidget(self.log_card)
        root.addLayout(body, 1)

        for i in range(len(STEPS)):
            self.stack.addWidget(self._placeholder_panel(i))
        self._switch(0, log=False)

        self.view_stack.addWidget(self._normal)
        self._unsup = self._build_unsupported()
        self.view_stack.addWidget(self._unsup)
        self.view_stack.setCurrentWidget(self._normal)

    def _build_unsupported(self) -> QWidget:
        """I2 / I3 暂不支持工厂测试 —— 整页说明，不进任何远端动作。"""
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(24, 20, 24, 20)
        lay.setSpacing(13)
        card = Card("工厂测试", caption="当前机型不可用", header_h=44)
        cb = card.body_layout()
        cb.setContentsMargins(20, 18, 20, 18)
        cb.setSpacing(10)
        self._unsup_title = QLabel("当前机型暂不支持工厂测试")
        self._unsup_title.setStyleSheet(T.label_qss(15, T.INK, "bold"))
        cb.addWidget(self._unsup_title)
        self._unsup_detail = QLabel("")
        self._unsup_detail.setWordWrap(True)
        self._unsup_detail.setStyleSheet(
            T.label_qss(12, T.INK2, "regular", title=False))
        cb.addWidget(self._unsup_detail)
        cb.addWidget(hint("支持范围：WA1 系列（含衍生型号 U2）、WA2 系列（含衍生型号 "
                          "WA2-LS）；两者都按母型号的动作序列执行。", size=11))
        cb.addStretch(1)
        lay.addWidget(card, 1)
        return w

    def _build_flow(self) -> QFrame:
        bar = QFrame()
        bar.setStyleSheet(f"background:{T.SURFACE};border:1px solid {T.LINE};"
                          f"border-radius:{T.CARD_R}px;")
        bar.setFixedHeight(56)
        lay = QHBoxLayout(bar)
        lay.setContentsMargins(16, 0, 16, 0)
        lay.setSpacing(10)

        lay.addWidget(field_label("流程状态"))
        track = QFrame()
        track.setFixedSize(170, 6)
        track.setStyleSheet(f"background:{T.LINE};border:none;border-radius:3px;")
        self.flow_fill = QFrame(track)
        self.flow_fill.setGeometry(0, 0, 0, 6)
        self.flow_fill.setStyleSheet(f"background:{T.PRIMARY};border:none;"
                                     "border-radius:3px;")
        lay.addWidget(track)
        self.lbl_flow = QLabel("0 / 9")
        self.lbl_flow.setStyleSheet(T.label_qss(11, T.INK2, "medium", mono=True))
        lay.addWidget(self.lbl_flow)

        lay.addSpacing(8)
        lay.addWidget(field_label("机器人 SN"))
        self.ed_sn = QLineEdit()
        self.ed_sn.setFixedSize(160, 30)
        self.ed_sn.setPlaceholderText("WA2-2026-0042")
        self.ed_sn.setStyleSheet(
            f"QLineEdit{{background:{T.FIELD_BG};border:1px solid transparent;"
            f"border-radius:8px;padding:0 10px;color:{T.INK};"
            f"{T.font(11, 'regular', mono=True)}}}"
            f"QLineEdit:focus{{border:1px solid {T.PRIMARY};background:{T.SURFACE};}}")
        lay.addWidget(self.ed_sn)

        lay.addStretch(1)
        self.btn_start = PillButton("开始 / 重置流程", T.INK2, T.SURFACE, T.BTN_BORDER,
                                    height=32, pad=14)
        self.btn_start.clicked.connect(self._reset_flow)
        lay.addWidget(self.btn_start)
        self.btn_report = PillButton("生成测试报告", "#FFFFFF", T.PRIMARY, None,
                                     height=32, pad=14)
        self.btn_report.clicked.connect(self._make_report)
        lay.addWidget(self.btn_report)
        return bar

    def _placeholder_panel(self, i: int) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(16, 12, 16, 12)
        lay.addWidget(hint(f"步骤 {i + 1} · {STEPS[i]}"))
        lay.addStretch(1)
        return w

    # ---------------- 步骤切换 ----------------
    def _panel(self, i: int) -> QWidget:
        if i not in self._panels:
            w = getattr(self, f"_p{i + 1}")(i)
            self._panels[i] = w
            self.stack.addWidget(w)
        return self._panels[i]

    def _switch(self, idx: int, log: bool = True):
        if idx < 0 or idx >= len(STEPS):
            return
        self.cur = idx
        w = self._panel(idx)
        self.stack.setCurrentWidget(w)
        self.dots.set_current(idx)
        self.card.title_label.setText(f"步骤 {idx + 1} · {STEPS[idx]}")
        self.card.set_caption(str(self.values[idx].get("caption", "")))
        self.log_card.set_caption(f"步骤{idx + 1} · 实时")
        self._replay_log(idx)
        if log:
            # 这一行属于刚打开的这一步，不能走 _log（后台任务在跑时会落到那一步去）
            self._append_step_log(idx, "INFO", f"[INFO] 步骤{idx + 1} · {STEPS[idx]}")
        self._auto_probe(idx)

    def _auto_probe(self, idx: int):
        """步骤 1 / 2 是纯读取类，进入时自动采集一次（需对应 SSH 已连接）。"""
        if self.svc is None:
            return
        # 步骤8（相机图像）：每次进页都重列一遍话题，并让 `_on_topics` 按当前机型
        # 重新铺窗口。现场相机节点常常比软件晚起来，早先只在建面板时列过一次，
        # 进页看到的还是旧列表（甚至是空墙），必须手点「刷新话题」。
        if idx == 7:
            ctx = getattr(self, "ctx", None)
            ros_live = False
            try:
                ros_live = bool(ctx is not None and ctx.ros is not None
                                and ctx.ros_ok())
            except Exception:  # noqa: BLE001
                ros_live = False
            if ros_live:
                self._refresh_topics()
            return
        if idx in self._probed:
            return
        if not fat_supported(getattr(self.svc, "model", "")):
            return
        if idx == 0:
            c = getattr(self.ctx, "ssh", None)
            if c is None or not getattr(c, "ssh", None):
                return
            self._probed.add(idx)
            self.svc.step1_run()
        elif idx == 1:
            c = getattr(self.ctx, "ssh_big", None)
            if c is None or not getattr(c, "ssh", None):
                return
            self._probed.add(idx)
            self.svc.step2_probe()

    # ---------------- 机型可用性 ----------------
    def _apply_support(self, announce: bool = False) -> bool:
        """按当前机型决定整页是否可用：I2 / I3 暂不支持工厂测试。

        机型口径走 `core.robot_models.fat_supported()`（U2 单列为第三个口径，
        WA2-LS 归 WA2，三者都算支持）。不支持时整页切到说明面板 —— 不是把按钮
        灰掉，而是根本不给点：这一页往下都是真机动作（movej / 灵巧手 / 底盘）。
        """
        model = getattr(self.svc, "model", "") or ""
        ok = fat_supported(model)
        if getattr(self, "view_stack", None) is not None:
            self.view_stack.setCurrentWidget(self._normal if ok else self._unsup)
        if ok:
            return True
        note = fat_model_note(model) or "暂不支持工厂测试"
        if getattr(self, "_unsup_detail", None) is not None:
            self._unsup_detail.setText(
                f"当前机型：{model or '未识别'}\n"
                "原厂只提供 WA1 / WA2 两套出厂脚本与动作表，该机型没有对应脚本，"
                "因此本页不开放。\n\n"
                "本页不会向小脑下发任何动作。若机型识别有误，请先到状态监控"
                "读回机型再回到本页。")
        if announce and not getattr(self, "_support_logged", False):
            self._support_logged = True
            self._log("WARN", f"[WARN] {note}")
        return False

    # ---------------- 日志 ----------------
    def _log(self, level: str, text: str):
        """写日志到**发起这一步**的缓冲，而不是当前显示的那一页。

        跑步骤3 时切到步骤5 看表格，步骤3 的输出仍然要落回步骤3 ——
        否则一边跑一边翻页，两个步骤的日志会串成一锅。
        """
        idx = self._log_target()
        self._append_step_log(idx, level, text)

    def _append_step_log(self, idx: int, level: str, text: str):
        buf = self._logs.setdefault(idx, [])
        buf.append((level, text))
        if len(buf) > 800:                 # 一个步骤跑 40 遍也就几千行，留 800 够回看
            del buf[:200]
        if self.cur == idx:
            self.term.append_line(level, text)
        else:
            # 不在本步页面：只进「全量日志」，等切回来时重放
            self.term.mirror_only(level, text)

    def _log_target(self) -> int:
        """当前日志归属的步骤。

        优先级：短请求（读动作表）挂起的步 → 唯一在跑的后台步 → 当前页。
        短请求必须单独记一笔：步骤3 的「读取动作表」是 200 ms 后才发起的异步调用，
        用户这期间翻到步骤5，回来那几行日志就落进步骤5 了（原来就这样串）。
        """
        if self._hint_step is not None:
            return self._hint_step
        if len(self._busy) == 1:
            return next(iter(self._busy))
        return self.cur

    def _request_actions(self, kind: str):
        """读动作表（步骤3/4 共用）：先记住这一步，日志才不会跑到别的页去。"""
        if self.svc is None:
            return
        self._hint_step = 2 if kind == "movej" else 3
        self.svc.list_actions(kind)
        # 兜底：万一那边一声不响（SSH 卡住），别让后续日志一直算到这一步头上
        QTimer.singleShot(12000, self._clear_hint)

    def _clear_hint(self):
        self._hint_step = None

    def _replay_log(self, idx: int):
        """切换步骤时重放该步的缓冲（重放不再镜像，避免全量日志重复）。"""
        self.term.clear_all()
        for level, text in self._logs.get(idx, []):
            self.term.append_line(level, text, mirror=False)

    def _bind(self):
        self.svc.log.connect(self._log)
        self.svc.step1_row.connect(self._on_step1_row)
        self.svc.step1_done.connect(self._on_step1_done)
        self.svc.step2_row.connect(self._on_step2_row)
        self.svc.actions.connect(self._on_actions)
        self.svc.pressure.connect(self._on_pressure)
        self.svc.force.connect(self._on_force)
        self.svc.force_rows.connect(self._on_force_rows)
        self.svc.audio_result.connect(self._on_audio_result)
        self.svc.camera_frame.connect(self._on_camera)
        self.svc.topics.connect(self._on_topics)
        self.svc.speakers.connect(self._on_speakers)
        self.svc.step_result.connect(self._on_step_result)
        self.svc.step_state.connect(self._on_step_state)
        self.svc.auto_done.connect(self._mark_done)

    def _mark_done(self, step: int, note: str = ""):
        """脚本判定通过后自动标记本项完成（不自动跳步，避免打乱现场节奏）。"""
        if 0 < step <= len(STEPS):
            self.done[step - 1] = True
            self._done_at[step - 1] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            self._set_flow()
            self._log("OK", f"[OK] 步骤{step} 已自动标记完成"
                             + (f" · {note}" if note else ""))

    # ---------------- 顶部动作 ----------------
    def _reset_flow(self):
        self.state = 0
        self.done = [False] * len(STEPS)
        self._done_at.clear()
        self._busy.clear()
        self._hint_step = None
        # 每步日志随流程一起清空：重置后再点步骤3 不该看到上一轮的 37 行输出
        for i in range(len(STEPS)):
            self._logs[i] = []
            self.values[i].clear()
            if i in self._panels:
                old = self._panels.pop(i)
                self.stack.removeWidget(old)
                old.deleteLater()
        self._set_flow()
        self._switch(0)
        self._log("INFO", "[INFO] 流程已重置")

    def _set_flow(self):
        done = sum(1 for d in self.done if d)
        self.lbl_flow.setText(f"{done} / {len(STEPS)}")
        track = self.flow_fill.parentWidget()
        if track is not None:
            self.flow_fill.setGeometry(
                0, 0, int(track.width() * done / len(STEPS)), track.height())
        self.btn_start.set_text("重置流程" if done else "开始 / 重置流程")
        # 圆点的完成标记跟着数据走（点图标切步骤不会改这个列表）
        if getattr(self, "dots", None) is not None:
            self.dots.set_done(self.done)

    def _make_report(self):
        self.sn = (self.ed_sn.text() or "").strip() or "UNKNOWN"
        # 报告口径对齐原版 1.0.2：带机型、带每步完成时间、总体结果三档
        # （PASS / INCOMPLETE / INCOMPLETE(数据校验未通过)），报告编码也换成
        # NAVIAI-FT-日期-SN-6位随机，便于和原版报告一起归档检索。
        model = (getattr(self.svc, "model", "") or "").strip()
        data = fr.build(self.sn, self.done, self.values, STEPS, frames=self._frames,
                        model=model, done_at=self._done_at)
        root = os.path.join(app_base_dir(), "records", "factory")
        os.makedirs(root, exist_ok=True)
        default = os.path.join(root, f"{data['code']}_{self.sn}.txt")
        path, _ = QFileDialog.getSaveFileName(
            self, "保存工厂测试报告", default,
            "文本报告 (*.txt);;所有文件 (*)")
        if not path:
            self._log("INFO", "[INFO] 已取消生成报告")
            return
        try:
            out = fr.write_all(data, path, self._frames)
            self._log("OK", f"[OK] 测试报告已生成（总体 {data['result']}）→ {out['txt']}")
            self._log("INFO", f"[INFO] JSON → {out['json']}")
            if str(out.get("pdf", "")).endswith(".pdf"):
                self._log("INFO", f"[INFO] PDF → {out['pdf']}")
            else:
                self._log("WARN", f"[WARN] {out.get('pdf')}")
            for it in data["issues"]:
                self._log("WARN", f"[WARN] 自动校验：{it}")
        except Exception as e:  # noqa: BLE001
            self._log("ERR", f"[ERR] 生成报告失败：{e}")

    def _complete(self, step: int, note: str = ""):
        if 0 < step <= len(STEPS) and self.done[step - 1]:
            # 已完成的步骤再点一次：不重复计数，直接前进
            self._log("INFO", f"[INFO] 步骤{step} 已是完成状态")
            if step < len(STEPS):
                QTimer.singleShot(200, lambda: self._switch(step))
            return
        self.done[step - 1] = True
        self._done_at[step - 1] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        self._set_flow()
        self._log("OK", f"[OK] 步骤{step} 完成{(' · ' + note) if note else ''}")
        if step < len(STEPS):
            QTimer.singleShot(400, lambda: self._switch(step))

    # ---------------- 服务回调 ----------------
    def _on_step1_row(self, item: str, value: str):
        self.values[0][item] = value
        row = getattr(self, "_step1_rows", {}).get(item)
        if row is None:
            return
        row.labels[1].setText(value)
        missing = value in ("", "-")
        row.labels[1].setStyleSheet(
            T.label_qss(11, T.MUTED if missing else T.INK2, "regular", mono=True,
                        title=False))

    def _on_step1_done(self, total: int, missing: int):
        self.values[0]["caption"] = (f"共 {total} 项已采集 · 缺失 {missing} 项 · "
                                     "与状态监控页同一采集口径")

    def _on_step2_row(self, item: str, now: str, result: str):
        self.values[1][item] = f"{now} | {result}"
        row = getattr(self, "_step2_rows", {}).get(item)
        if row is None:
            return
        row.labels[1].setText(now)
        row.labels[2].setText(result)
        ok = result in STEP2_OK
        row.labels[2].setStyleSheet(
            T.label_qss(11, T.SUCCESS if ok else T.DANGER, "regular", title=False))

    def _on_actions(self, kind: str, rows: list):
        table = self.tbl_movej if kind == "movej" else self.tbl_dex
        self._clear_hint()                 # 结果到了，日志归属回到「谁在跑」的判定
        table.clear_rows()
        for row in rows:
            no, name = row["no"], row["name"]
            if kind == "movej":
                part = row.get("part", "")
                slow = part.lower() in SLOW_PARTS
                colors = [T.INK, T.MUTED,
                          T.WARN if slow else T.INK2, T.WARN if slow else T.INK2]
                table.add_row([f"{no:02d} {name}", part, row.get("v", ""),
                               row.get("acc", "")], colors=colors, mono=True)
            else:
                table.add_row([f"{no:02d} {name}", _dex_service(name)],
                              colors=[T.INK, T.INK2], mono=True)
        self.values[2 if kind == "movej" else 3]["caption"] = (
            f"{self.svc.model} · {len(rows)} 个动作 · "
            + ("腰部 0.5 / 升降 0.05（v，rad/s）" if kind == "movej" else "容差 0.02 rad（超差只告警）"))
        if self.cur == (2 if kind == "movej" else 3):
            self.card.set_caption(self.values[self.cur]["caption"])

    def _on_pressure(self, side: str, values: list):
        table = getattr(self, "tbl_pressure", None)
        if table is None or len(table.rows) < len(FINGERS) + 2:
            return
        idx = 1 if side == "left" else 2
        total = 0.0
        # 前 6 行 = 五指 + 掌心，逐通道写真实峰值（不再只取前 5 个）
        for i, v in enumerate(list(values)[:6]):
            if i >= len(FINGERS) + 1:
                break
            table.rows[i].labels[idx].setText(f"{v:.1f} N")
        for v in list(values)[:5]:
            total += float(v)
        table.rows[len(FINGERS) + 1].labels[idx].setText(f"{total:.1f} N")
        # 报告要按原版写出「各手指最大压力值」，这里把峰值同时落到步骤明细里，
        # 否则报告里的步骤5 只有一行备注、没有数据（原版是逐指一行的）。
        self.values[4]["左手" if side == "left" else "右手"] = " / ".join(
            f"{float(v):.1f}" for v in list(values)[:6]) + " N"

    def _on_force(self, side: str, values: list):
        table = getattr(self, "tbl_force", None)
        if table is None or len(table.rows) <= 2:
            return
        idx = 1 if side == "left" else 2
        table.rows[2].labels[idx].setText(", ".join(f"{v:.2f}" for v in values[:3]))

    def _on_force_rows(self, rows: list):
        """补「初始值 / 检测值 / 结论 / 传感器配置」四行 —— 面板懒加载，需判空。"""
        table = getattr(self, "tbl_force", None)
        if table is None:
            return
        for idx, left, right in rows:
            if idx >= len(table.rows):
                continue
            row = table.rows[idx]
            row.labels[1].setText(str(left))
            row.labels[2].setText(str(right))
            # 同上：步骤6 的明细要进报告（原版写的是 Force baseline/current/delta）
            name = row.labels[0].text()
            self.values[5][name] = f"左手={left}  右手={right}"
            if idx == 3:      # 结论行：采到数据绿，没采到/缺基线橙（本步不判合格）
                txt = f"{left}{right}"
                bad = ("未采到" in txt) or ("缺少" in txt)
                color = T.WARN if bad else T.SUCCESS
                for c in (1, 2):
                    row.labels[c].setStyleSheet(
                        T.label_qss(11, color, "regular", title=False))

    def _on_audio_result(self, kind: str, ok: bool, info: dict):
        """步骤7 六行统一回填 —— 全部按服务真实返回写，不再预填「已播放」。"""
        table = getattr(self, "tbl_tts", None)
        if table is None:
            return

        def put(row: int, col: int, text: str, color: str = "") -> None:
            if row >= len(table.rows) or col > 2:
                return
            row_obj = table.rows[row]
            row_obj.labels[col].setText(str(text))
            if color:
                row_obj.labels[col].setStyleSheet(
                    T.label_qss(11, color, "regular", title=False))

        good = T.SUCCESS if ok else T.DANGER
        if kind == "speakers":
            rows = info.get("rows") or []
            last = str(info.get("last_used") or "")
            # 值列显示「上一次使用的设备」（框里预选的也是它），别只堆前三个名字
            show = last or (rows[0] if rows else "")
            if len(rows) > 1 and not last:
                show = ", ".join(rows[:3]) + (" …" if len(rows) > 3 else "")
            put(0, 1, show or "-", T.INK if show else T.INK2)
            secs = info.get("elapsed")
            put(0, 2, (f"{len(rows)} 个" if rows else "未找到")
                + (f" · {float(secs):.1f} s" if secs is not None else ""), good)
        elif kind == "select":
            name = info.get("name") or "-"
            put(0, 1, name, T.INK)
            put(0, 2, "已选择" if ok else "失败", good)
        elif kind == "volume":
            vol = info.get("volume")
            put(3, 1, str(vol), T.INK)
            put(3, 2, "已设置" if ok else "失败", good)
        elif kind == "play":
            put(1, 1, info.get("text") or info.get("file_path") or "-", T.INK)
            put(1, 2, "已播" if ok else "失败", good)
            path = info.get("file_path") or "-"
            put(2, 1, path, T.INK)
            # 不再硬编码「存在」：媒体节点在 192.168.217.100，本机查不到这只文件，
            # 只在服务明确报「文件不存在」时才标缺失。
            note = str(info.get("note") or "")
            missing = ("不存在" in note or "no such file" in note.lower()
                       or "not found" in note.lower())
            put(2, 2, "缺失" if missing else ("已下发" if ok else "-"),
                T.DANGER if missing else good)
            put(3, 1, str(info.get("volume")), T.INK)
            put(3, 2, "已设置" if info.get("vol_ok") else "失败",
                T.SUCCESS if info.get("vol_ok") else T.WARN)
            put(4, 1, f"{float(info.get('elapsed') or 0):.1f} s", T.INK)
            put(4, 2, "成功" if ok else "失败", good)
            put(5, 1, "/zj_humanoid/audio/media_play", T.INK2)
            put(5, 2, "media_play" if ok else "调用失败", good)
            self.values[6]["播报"] = ("media_play 完成" if ok else f"失败：{note}")

    def _on_camera(self, name: str, image, meta: str):
        tile = self.tiles.get(name)
        if tile is not None:
            tile.set_frame(image, meta + " · 实时")
        self._cache_frame(name, image)
        self._live_names.add(name)
        self._live_meta[name] = meta
        self._update_cam_caption()

    def _update_cam_caption(self):
        """步骤8 状态文案按**真实收帧**统计。

        原来这里是一句写死的 `"4 路在线 · 2 路适配未接入 · 1280×720 30 fps"`：
        实测订阅 5 路、每路 5 Hz，界面照样报 4 路 / 30 fps —— 纯假数据。
        """
        live = len(self._live_names)
        total = len(getattr(self, "_sub_names", []) or [])
        res = next(iter(self._live_meta.values()), "-")
        if live:
            self.values[7]["caption"] = (
                f"{live} 路在线" + (f" / 共订阅 {total} 路" if total else "")
                + f" · 最新帧 {res}")
        else:
            self.values[7]["caption"] = (
                f"共订阅 {total} 路 · 尚未收到画面" if total else "未订阅")
        if self.cur == 7:
            self.card.set_caption(self.values[7]["caption"])

    def _verify_frames(self):
        """订阅 6 s 后核对：哪些订阅了却一帧都没来（离线/死话题要显性告警）。"""
        names = list(getattr(self, "_sub_names", []) or [])
        silent = [n for n in names if n not in self._live_names]
        if not names:
            return
        if silent:
            self._log("WARN", f"[WARN] {len(silent)} 路订阅后无画面："
                              + ", ".join(silent[:4])
                              + "（检查相机是否在线 / 话题是否有发布者）")
            for n in silent:
                tile = self.tiles.get(n)
                if tile is not None:
                    tile.foot.setText("无数据 · 6 s 未收到画面")
        else:
            self._log("OK", f"[OK] {len(names)} 路相机全部有画面")

    def _cache_frame(self, name: str, image):
        """给报告留一张最新帧（每路限流 1 s，避免每帧写盘）。"""
        import time

        now = time.monotonic()
        if now - self._frame_ts.get(name, 0.0) < 1.0:
            return
        self._frame_ts[name] = now
        try:
            d = os.path.join(app_base_dir(), "records", "factory", ".frames")
            os.makedirs(d, exist_ok=True)
            safe = "".join(c if c.isalnum() else "_" for c in name)[:40]
            p = os.path.join(d, f"{safe}.png")
            if image is not None and image.save(p, "PNG"):
                self._frames[name] = p
        except Exception:  # noqa: BLE001
            pass

    # 相机话题 → 短名（瓦片标题用；原始话题名保留在 tooltip 里，不在标题栏截半行）
    # ⚠️ 现场 WA1 的胸部/腹部 RealSense 话题叫 `realsense_up` / `realsense_down`
    # （厂商 pylib `UpRealsenseSubscriber` = 胸部、`DownRealsenseSubscriber` = 下腹部），
    # 不写这两条就只能显示「image_raw/compressed」这种半截路径。
    _CAM_ALIAS = (
        # 对齐深度先按机型专属名判，剩下的才落到通用「头部对齐深度」
        ("realsense_up/aligned", "胸部对齐深度"),
        ("realsense_down/aligned", "腹部对齐深度"),
        ("aligned_depth_to_color", "头部对齐深度"),
        ("realsense_head/depth", "头部深度"),
        ("realsense_head/color", "头部彩色"),
        ("realsense_head", "头部相机"),
        ("realsense_up/color", "胸部彩色"),
        ("realsense_up/depth", "胸部深度"),
        ("realsense_up", "胸部相机"),
        ("realsense_down/color", "腹部彩色"),
        ("realsense_down/depth", "腹部深度"),
        ("realsense_down", "腹部相机"),
        ("left_wrist", "左腕 (手部 USB)"),
        ("right_wrist", "右腕 (手部 USB)"),
        ("left_hand", "左手 (手部 USB)"),
        ("right_hand", "右手 (手部 USB)"),
        ("chest", "胸部相机"),
        ("torso", "胸部相机"),
        ("abdomen", "腹部相机"),
        ("belly", "腹部相机"),
        ("quad", "头部四目"),
        ("four_view", "头部四目"),
        ("fourview", "头部四目"),
        # 四目在中间件接口清单里是 CAM_A ~ CAM_D
        ("cam_a", "头部四目 A"),
        ("cam_b", "头部四目 B"),
        ("cam_c", "头部四目 C"),
        ("cam_d", "头部四目 D"),
    )

    @classmethod
    def _cam_alias(cls, topic: str) -> str:
        low = str(topic or "").lower()
        suffix = "·压缩" if low.endswith("/compressed") else ""
        for key, label in cls._CAM_ALIAS:
            if key in low:
                return label + suffix
        parts = [p for p in str(topic or "").split("/") if p]
        head = "/".join(parts[-2:]) or str(topic or "")
        return head + suffix

    # ---------------------------------------------------------------- 选流
    @staticmethod
    def _stream_score(item: tuple[str, str]) -> int:
        """同一台相机的多路流里挑「主画面」的分值。

        压缩流优先（裸 `sensor_msgs/Image` 走 rosbridge 是 base64 JSON，
        头部彩色 1280×720 单帧 2.7 MB，6 路能把桥接打死）；彩色优先于深度；
        `aligned_depth` 与 `depth` 是同一路相机的派生流，排最后。
        """
        low = str(item[0] or "").lower()
        score = 0
        if low.endswith("/compressed"):
            score += 100
        if "color" in low:
            score += 40
        if "depth" in low:
            score -= 30
        if "aligned" in low:
            score -= 20
        return score

    def _cam_pool(self) -> list[tuple[str, str]]:
        """可用图像话题（服务层已按类型 + 死话题筛过一遍）。"""
        return [(n, t) for n, t in getattr(self, "_topic_items", [])
                if t and t in IMAGE_TYPES]

    def _unit_streams(self, pool, unit: str) -> list[str]:
        """一个相机单元的主画面；手部 USB 是左右两只，各给一路。"""
        cand = [(n, t) for n, t in pool if RM.camera_unit_of(n) == unit]
        if not cand:
            return []
        if unit == "hand":
            picked = []
            for side in ("left", "right"):
                side_items = [(n, t) for n, t in cand if side in n.lower()]
                if side_items:
                    picked.append(max(side_items, key=self._stream_score)[0])
            if picked:
                return picked
        return [max(cand, key=self._stream_score)[0]]

    def _required_units(self) -> tuple[str, ...]:
        """本机型默认要摆的相机单元（家族口径，见 `RM.default_cameras`）。

        ⚠️ 不能只看 `CAMERA_TABLE` 的 SKU 行：现场 `ROBOT_TYPE` 只到家族级
        （`WA1`），`product_model()` 认不出 SKU，而 `WA1-S` 那行胸部写的是
        「选装」→ 会把客户机上真有的胸口相机藏掉（2026-11-27 现场反馈）。
        """
        model = getattr(self.svc, "model", "") if self.svc is not None else ""
        return RM.default_cameras(model)

    def _desired_layout(self) -> list[str]:
        """画面墙默认放哪几路。

        只放**该机型默认要检**的相机（`RM.default_cameras`：WA1 = 头部 + 胸部、
        WA2 = 头部、I 系列 = 头部 + 四目，再并上该 SKU 配置表里的「有」；
        每台一张主画面）；选装的相机由用户点「+ 新增相机」自己加，最多 6 格。
        机型认不出时**不猜**：退回「每个单元各一张主画面」，避免把现场真有的
        相机藏掉（宁可多显示，也不要让现场看不到画面）。
        """
        pool = self._cam_pool()
        need = self._required_units()
        if not need:
            need = tuple(u for u, _lb in RM.CAMERA_UNITS)
        names: list[str] = []
        for unit in need:
            for name in self._unit_streams(pool, unit):
                if name not in names:
                    names.append(name)
        # 手动加的相机排在必有的之后，超出 6 格就不放（订阅时也会裁）
        for topic in getattr(self, "customs", {}):
            if topic not in names:
                names.append(topic)
        return names[:self.MAX_CAM_STREAMS]

    def _type_of(self, topic: str) -> str:
        for n, t in getattr(self, "_topic_items", []):
            if n == topic:
                return t or "sensor_msgs/Image"
        return "sensor_msgs/Image"

    def _bind_slots(self, names: list[str]):
        """把话题按顺序绑到 6 个固定槽位；多出来的槽位显示「空位」。"""
        valid = {n for n, _t in getattr(self, "_topic_items", [])}
        order = [n for n in names if n in valid][:self.MAX_CAM_STREAMS]
        self.tiles = {}
        for i, tile in enumerate(self._slots):
            name = order[i] if i < len(order) else ""
            if not name:
                tile.unbind()
                tile.setVisible(True)
                continue
            title = self.customs.get(name) or self._cam_alias(name)
            tile.bind(name, title, self._type_of(name))
            tile.setVisible(True)
            self.tiles[name] = tile
        self._slot_names = order

    def _on_topics(self, items: list):
        self._topic_items = items
        if not self._slots:                 # 面板还没建过
            return
        order = self._desired_layout()
        self._bind_slots(order)
        model = getattr(self.svc, "model", "") if self.svc is not None else ""
        need = self._required_units()
        if need:
            labels = "、".join(RM.unit_label(u) for u in need)
            self._log("INFO", f"[INFO] 机型 {model or '-'} 默认相机：{labels}"
                              f" · 默认只显示这些，选装相机用「+ 新增相机」")
            # 该有的单元一条图像话题都没有 → 直接点名，省得现场猜「为什么少一格」
            # （典型：WA1 的胸口相机话题叫 `realsense_up`，或节点没起来）
            blank = [u for u in need if not self._unit_streams(self._cam_pool(), u)]
            if blank:
                self._log("WARN", "[WARN] 以下相机没有可用图像话题："
                                  + "、".join(RM.unit_label(u) for u in blank)
                                  + "（确认相机节点是否在线 / 话题名是否变了）")
        elif RM.camera_table_missing(model):
            self._log("WARN", f"[WARN] 机型「{model}」在产品型号表里，但相机配置表"
                              f"没有这一行（未录入）→ 暂按检测到的相机显示"
                              f"（每类一台）；请把该机型的相机配置补进 "
                              f"core/robot_models.py 的 CAMERA_TABLE")
        else:
            self._log("INFO", f"[INFO] 机型「{model or '-'}」未识别，默认按检测到的"
                              f"相机显示（每类一台）")
        self._log("INFO", f"[INFO] 图像话题 {len(items)} 路 · 画面墙 "
                          f"{len(order)}/{self.MAX_CAM_STREAMS} 格："
                          + (", ".join(order[:4]) + (" …" if len(order) > 4 else "")
                             if order else "无"))

    def _add_camera(self):
        # 用「刷新话题」实际列出的话题（勾了「显示全部话题」时含非图像，
        # 对话框里会自动置灰不可选 —— 保留这个入口是为了让现场看得到都有什么）
        items = getattr(self, "_topic_items", [])
        if not items:
            self._log("WARN", "[WARN] 还没有话题列表，先点「刷新话题」")
            return
        if len(self.tiles) >= self.MAX_CAM_STREAMS:
            self._log("WARN", f"[WARN] 画面墙已满（最多 {self.MAX_CAM_STREAMS} 个相机框），"
                              f"先「停止相机订阅」再删掉用不上的")
            return
        dlg = AddCameraDialog(items, existing=list(self.customs), parent=self)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        topic, name = dlg.result_values()
        if not topic:
            return
        if topic in self.tiles:
            self._log("WARN", f"[WARN] 「{topic}」已经在画面墙上了")
            return
        self.customs[topic] = name or self._cam_alias(topic)
        self._log("OK", f"[OK] 已新增相机「{self.customs[topic]}」→ {topic}"
                        f"（{len(self.tiles) + 1}/{self.MAX_CAM_STREAMS}）")
        if (self._type_of(topic) == "sensor_msgs/Image"
                and topic + "/compressed" in {n for n, _t in items}):
            self._log("WARN", f"[WARN] {topic} 有压缩版：裸图走 rosbridge 是 base64 "
                              f"JSON（1280×720 单帧约 2.7 MB），多开会拖慢桥接")
        self._bind_slots(self._desired_layout())

    def _on_speakers(self, rows: list, last_used: str = ""):
        """查找扬声器的回填（GUI 线程）。

        预选顺序按现场要求：**上一次使用的设备** → 用户手输的名字 → 列表第一项。
        旧实现只把「上次使用」挪到列表首位就完事，一旦那个名字不在设备表里
        （列表是 `UAC1.0 Device: USB Audio (hw:3,0)`，记录里是声卡短名），
        下拉就落回「排序第一个」—— 现场反馈的正是这个。
        """
        sel = getattr(self, "sel_speaker", None)
        if sel is None:
            return
        cur = sel.currentText().strip()
        prev_rows = list(getattr(self, "_speaker_items", []))
        sel.blockSignals(True)
        sel.clear()
        for name in rows:
            sel.addItem(name)
        target = ""
        if last_used:
            # 现场要求：查找完必须落在「上一次使用的设备」上（即使它不在列表里）
            target = last_used
        elif (cur and cur.startswith(("plughw:", "hw:"))
              and sel.findText(cur) < 0 and cur not in prev_rows):
            # 没有「上次使用」时，才保留用户手输的 ALSA 名（如 `plughw:3,0`）。
            # `cur not in prev_rows` 很关键：上一轮列表里的项不是「手输」，
            # 否则第一次刷新之后那个自定义项会永远粘住、换台机器也不变。
            target = cur
            sel.addItem(cur)
        elif cur and sel.findText(cur) >= 0:
            # 当前值仍在新列表里（同一台机器的下一轮刷新）：不动，别把现场选好的换掉
            target = cur
        elif rows:
            target = rows[0]
        if target:
            idx = sel.findText(target)
            if idx >= 0:
                sel.setCurrentIndex(idx)
            else:
                sel.setCurrentText(target)      # editable：显示上一次使用的设备
        sel.blockSignals(False)
        self._speaker_items = list(rows)
        self._log("OK" if rows else "WARN",
                  f"[{'OK' if rows else 'WARN'}] 扬声器 {len(rows)} 个"
                  + (f" · 上次使用 {last_used}" if last_used else "")
                  + f" · 当前选中 {sel.currentText().strip() or '-'}")

    def _on_step_result(self, step: int, ok: bool, note: str):
        # 失败也是结果：原实现只在 ok 时才刷新卡片副标题，于是步骤2 探测完
        # 明明表格已是「6/7 通过」、副标题还挂着「未探测」，自相矛盾。
        self.values[step - 1]["caption"] = note
        self._busy.discard(step - 1)       # 这一步的日志不再「活跃」，回到跟随当前页
        if self.cur == step - 1:
            self.card.set_caption(note)

    def _on_step_state(self, step: int, text: str):
        idx = step - 1
        if text in ("执行中", "检查中"):
            self._busy.add(idx)
        elif text == "空闲":
            self._busy.discard(idx)
        self._append_step_log(idx, "INFO", f"[INFO] 步骤{step} {text}")

    # ---------------- 面板 1：软件模块检查 ----------------
    def _p1(self, i: int) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(16, 10, 16, 12)
        lay.setSpacing(0)
        self.tbl_step1 = Table(["检查项", "版本值"], ratios=[1, 1])
        self._step1_rows = {}
        for item, _key in STEP1_ITEMS:
            self._step1_rows[item] = self.tbl_step1.add_row([item, "-"])
        lay.addWidget(self.tbl_step1)
        lay.addStretch(1)
        lay.addWidget(self._bottom_row(i, [("1) 系统软件模块检查",
                                           self._step1_run, False)],
                                      primary="1) 完成本项", slot=lambda: self._complete(1)))
        self.values[0]["caption"] = "17 项版本与软件集一次采集 · 缺失项标灰并计入结果"
        return w

    def _step1_run(self):
        if self.svc is not None:
            self.svc.step1_run()

    def _p2(self, i: int) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(16, 10, 16, 12)
        lay.setSpacing(0)
        self.tbl_step2 = Table(["检查项", "现状", "结果"],
                               ratios=[1.1, 1.2, 0.5],
                               aligns=[Qt.AlignmentFlag.AlignLeft,
                                       Qt.AlignmentFlag.AlignRight,
                                       Qt.AlignmentFlag.AlignRight])
        self._step2_rows = {}
        for item in STEP2_ITEMS:
            self._step2_rows[item] = self.tbl_step2.add_row([item, "-", "-"])
        lay.addWidget(self.tbl_step2)
        lay.addStretch(1)
        lay.addWidget(self._bottom_row(i, [
            ("2) 探测中间件", self._step2_probe, False),
            ("2) 启动 BrainSense GUI", lambda: self.svc and self.svc.step2_action("gui"), False),
            ("2) 关闭中间件", lambda: self._step2_compose("mw_down"), False),
            ("2) 启动中间件", lambda: self._step2_compose("mw_up"), False),
            ("2) 重启中间件", lambda: self._step2_compose("restart"), False),
        ], primary="2) 完成本项", slot=lambda: self._complete(2)))
        self.values[1]["caption"] = ("未探测 · SSH 直探 BrainSense / navi_project 容器组 / "
                                     "compose 文件 / rosbridge 端口")
        return w

    def _step2_compose(self, kind: str):
        """关闭/重启中间件会**连带停掉 rosbridge**（本工具自己的 ROS 通道），先确认。"""
        if self.svc is None:
            return
        texts = {
            "mw_down": ("关闭中间件", "会 `docker compose stop` 停掉 navi_project 全部容器，"
                                     "包括 rosbridge —— 本工具的 ROS 连接会断开。" ),
            "mw_up": ("启动中间件", "会 `docker compose start` 就地拉起 navi_project 全部容器。"),
            "restart": ("重启中间件", "会 `docker compose restart` 就地重启全部容器，"
                                      "过程中的 ROS 连接会短暂中断。"),
        }
        title, msg = texts.get(kind, ("中间件", ""))
        if confirm(self, title, msg, ok_text=title) != "ok":
            self._log("INFO", f"[INFO] 已取消：{title}")
            return
        self._log("INFO", f"[INFO] 步骤2 {title} …")
        self.svc.step2_action(kind)

    def _step2_probe(self):
        if self.svc is not None:
            self.svc.step2_probe()

    def _step6_restart_mw(self):
        """步骤 6：在**小脑(PICO)**重启 zj_humanoid.service，让六维力开关生效。

        与步骤 2 的「重启中间件」区分：那个打**大脑(ORIN)** 的 docker compose
        （rosbridge 容器组），只做话题转发；六维力开关写在小脑的
        `~/.zj_humanoid/config/naviai_default.yaml`，必须重启小脑的中间件本体
        （`zj_humanoid.service`）才会重新读配置。
        """
        if self.svc is None:
            return
        if confirm(self, "重启小脑中间件",
                   "在小脑(PICO)上执行 `systemctl restart zj_humanoid.service`，"
                   "让 hand.enable_force_sensor 生效。\n\n"
                   "过程中 ROS 话题会中断数秒，请让机器人保持静止。",
                   ok_text="重启") != "ok":
            self._log("INFO", "[INFO] 已取消：重启小脑中间件")
            return
        self._log("INFO", "[INFO] 步骤6 重启小脑中间件 …")
        self.svc.restart_mw_small()

    def _p3(self, i: int) -> QWidget:
        return self._script_panel(i, "movej")

    def _p4(self, i: int) -> QWidget:
        return self._script_panel(i, "dexhand")

    def _script_panel(self, i: int, kind: str) -> QWidget:
        step = 3 if kind == "movej" else 4
        script = ("fat_mw_upperlimb_movej.py" if kind == "movej" else "fat_mw_dexhand.py")
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(16, 10, 16, 12)
        lay.setSpacing(8)
        head = QWidget()
        hl = QHBoxLayout(head)
        hl.setContentsMargins(0, 0, 0, 0)
        hl.setSpacing(10)
        # 机型要显示**实际跑的脚本口径**：脚本只认 WA1 / WA2 / U2，而现场机型是
        # 产品 SKU（WA2-LS / U2-S …）。U2 是原厂单列的第三套口径（配置走
        # data/U2_WA1，动作序列与 WA1 逐条相同）；WA2-LS 归 WA2、不单列。
        # 这里如实写出「跑的是哪一套」。
        model = getattr(self.svc, "model", "") or "-"
        mdl = fat_model(model)
        if kind == "movej":
            same = "，与 WA1 相同" if mdl == "U2" else ""
            plan = f"动作序列 {mdl}（{FAT_PLAN_STEPS.get(mdl, '?')} 个动作{same}）"
        else:
            plan = "动作序列 WA1/WA2 共用（18 个动作）"
        head_hint = hint(f"机型 {model} → {plan}", wrap=False)
        head_hint.setToolTip(f"小脑执行：python3 /tmp/naviai_fat/{script} "
                             f"--model {mdl}")
        hl.addWidget(head_hint)
        hl.addStretch(1)
        btn_list = PillButton("读取动作表", T.INK2, T.SURFACE, T.BTN_BORDER,
                              height=26, radius=13, pad=10)
        btn_list.clicked.connect(lambda: self._request_actions(kind))
        hl.addWidget(btn_list)
        lay.addWidget(head)
        note = fat_model_note(model)
        if note:
            lay.addWidget(hint(note, size=11, color=T.WARN))
        if kind == "movej":
            lay.addWidget(hint("前置 joint_states 5 路取数 → 双手握拳 ROCK/ROCK · 每步下发 movej · "
                               "0.5 s 后回读比对 · 超限位移标红 ±0.02 rad"))
            table = Table(["动作", "部位", "v", "acc"],
                          ratios=[1, 0.30, 0.16, 0.16],
                          aligns=[Qt.AlignmentFlag.AlignLeft, Qt.AlignmentFlag.AlignLeft,
                                  Qt.AlignmentFlag.AlignRight,
                                  Qt.AlignmentFlag.AlignRight])
            self.tbl_movej = table
        else:
            lay.addWidget(hint("每步下发手势/关节目标 → 等待 2.0 s → 回读 joint_states 校验 · "
                               "关节控制 3 组位置逐一比对"))
            table = Table(["步骤", "服务 · 等待"], ratios=[1, 0.62],
                          aligns=[Qt.AlignmentFlag.AlignLeft,
                                  Qt.AlignmentFlag.AlignRight])
            self.tbl_dex = table
        lay.addWidget(table, 1)

        # 2026-12-07 现场要求：上肢 MoveJ 与灵巧手的**循环次数默认都改成 1 遍**
        # （原来上肢默认 15 遍是耐久口径，一次全流程要跑十几分钟；现场大多只验一遍）。
        # 仍可手输，校验逻辑不变。
        loop = QLineEdit("1")
        loop.setFixedSize(50, 26)
        loop.setAlignment(Qt.AlignmentFlag.AlignCenter)
        loop.setStyleSheet(
            f"QLineEdit{{background:{T.FIELD_BG};border:1px solid {T.BTN_BORDER};"
            f"border-radius:6px;color:{T.INK};{T.font(11, 'regular', mono=True)}}}")
        self.__dict__[f"ed_loop{step}"] = loop
        lbl = QLabel("当前第 0 / %s 遍" % loop.text())
        lbl.setStyleSheet(T.label_qss(10, T.MUTED, "regular", title=False))
        loop.textChanged.connect(lambda t, lb=lbl: lb.setText(f"当前第 0 / {t} 遍"))

        extra = QWidget()
        el = QHBoxLayout(extra)
        el.setContentsMargins(0, 0, 0, 0)
        el.setSpacing(6)
        el.addWidget(field_label("循环次数"))
        el.addWidget(loop)
        el.addWidget(lbl)
        el.addStretch(1)
        lay.addWidget(self._bottom_row(i, [
            (f"{step}) 执行{'上肢 MoveJ' if kind == 'movej' else '灵巧手'}测试",
             lambda: self.svc and self.svc.run_script(
                 kind, int(loop.text() or 1)), True),
            (f"{step}) 停止", lambda: self.svc and self.svc.stop(), False),
        ], primary=f"{step}) 完成本项", slot=lambda: self._complete(step),
            extra=extra))
        if self.svc is not None and fat_supported(model):
            QTimer.singleShot(200, lambda: self._request_actions(kind))
        return w

    def _p5(self, i: int) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(16, 10, 16, 12)
        lay.setSpacing(0)
        self.tbl_pressure = Table(["通道", "左手峰值", "右手峰值"],
                                  ratios=[1, 1, 1],
                                  aligns=[Qt.AlignmentFlag.AlignLeft,
                                          Qt.AlignmentFlag.AlignRight,
                                          Qt.AlignmentFlag.AlignRight])
        # 真机上 /zj_humanoid/hand/finger_pressures/* 是 6 个通道：
        # 拇指 / 食指 / 中指 / 无名指 / 小指 / 掌心（旧版 _FINGER_CHANNEL_ALIASES 同口径）。
        # 原来只显示 5 指 + 一个「双手合计」，第 6 通道直接被丢掉。
        for name in FINGERS + ["掌心", "五指合计"]:
            self.tbl_pressure.add_row([name, "-", "-"])
        lay.addWidget(self.tbl_pressure)
        lay.addStretch(1)
        lay.addWidget(self._bottom_row(i, [
            ("5) 开始压力采集", lambda: self.svc and self.svc.start_pressure(20), True),
            ("5) 停止", lambda: self.svc and self.svc.stop(), False),
        ], primary="5) 完成本项", slot=lambda: self._complete(5)))
        self.values[4]["caption"] = "采样 20 s · 6 通道（五指 + 掌心）· ROS 收不到自动切小脑直读"
        return w

    def _p6(self, i: int) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(16, 10, 16, 12)
        lay.setSpacing(0)
        self.tbl_force = Table(["项目", "左手 Fx/Fy/Fz", "右手 Fx/Fy/Fz"],
                               ratios=[1, 1, 1],
                               aligns=[Qt.AlignmentFlag.AlignLeft,
                                       Qt.AlignmentFlag.AlignRight,
                                       Qt.AlignmentFlag.AlignRight])
        # 行序即服务端下发的下标：0 初始值 / 1 检测值 / 2 偏差 / 3 结论 / 4 传感器配置。
        # 「判定阈值」行已删（用户 2026-12-07：本步不判合格，这一栏没有意义）。
        for name in ("初始值", "检测值", "偏差", "结论", "传感器配置"):
            self.tbl_force.add_row([name, "-", "-"])
        lay.addWidget(self.tbl_force)

        # 测不出六维力的两个成因（配置没写 / 写了没重启）就在这里点名，
        # 别再让人对着「缺少基线」猜。黄底提示框放表格下方空白区，不占按钮行。
        # 颜色用意：底 #FFF0A6（明显的黄）· 描边 #EDC64B · 字 #6B4200（深琥珀，
        # 在黄底上对比度 ≈8:1，用 #FBBC04 那种纯黄写字会糊成一片）。
        self.box_force_hint = QFrame()
        self.box_force_hint.setObjectName("forceHint")
        self.box_force_hint.setStyleSheet(
            "QFrame#forceHint{background:#FFF0A6;border:1px solid #EDC64B;"
            "border-radius:8px;}")
        hb = QHBoxLayout(self.box_force_hint)
        hb.setContentsMargins(14, 14, 14, 14)
        hb.setSpacing(0)
        self.lbl_force_hint = QLabel("缺少基线时，尝试先配置六维力传感器，再重启中间件")
        self.lbl_force_hint.setWordWrap(True)
        self.lbl_force_hint.setStyleSheet(
            T.label_qss(11, "#6B4200", "medium", title=False))
        hb.addWidget(self.lbl_force_hint)
        holder = QWidget()
        hl = QVBoxLayout(holder)
        hl.setContentsMargins(0, 22, 0, 0)
        hl.setSpacing(0)
        hl.addWidget(self.box_force_hint)
        lay.addWidget(holder)
        lay.addStretch(1)
        lay.addWidget(self._bottom_row(i, [
            # 三个必点操作按执行先后排在最前：基线 → 检测 → 停止
            ("6) 采集 Force 基线", lambda: self.svc and self.svc.force_capture("baseline"), False),
            ("6) 开始 Force 检测", lambda: self.svc and self.svc.force_capture("detect"), True),
            ("6) 停止 Force 检测", lambda: self.svc and self.svc.stop(), False),
            # 前置配置类操作靠后：平时不用点，出问题才动
            ("6) 配置六维力传感器", self._enable_force_sensor, False),
            ("6) 重启中间件", self._step6_restart_mw, False),
        ], primary="6) 完成本项", slot=lambda: self._complete(6)))
        self.values[5]["caption"] = "采样 0.6 s 窗口 · 只记录偏差，不判定合格/超差"
        return w

    def _p7(self, i: int) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(16, 10, 16, 12)
        lay.setSpacing(8)

        self.sel_speaker = Select([], width=220)
        # 与原版一致：允许直接手输设备名（现场常用 `plughw:3,0`）。
        # 服务端 `set_volume` 认的是能解析出声卡索引的名字，列表里那种
        # 「...(hw:3,0)」的形式它会报「无法根据设备名解析到声卡索引」。
        self.sel_speaker.setEditable(True)
        if self.sel_speaker.lineEdit() is not None:
            self.sel_speaker.lineEdit().setPlaceholderText(
                "选设备，或手输 plughw:3,0")
        lay.addWidget(field_row(field_label("扬声器"), self.sel_speaker, None,
                                hint("可手动输入设备名", wrap=False)))
        # 与旧版一致：播报固定走 media_play 播机器人本地音频，文本只作说明。
        # 原来这里是「上肢启动成功 / 自定义」分段 + 文本框，实际发的是 tts_service，
        # 现场 1.5.2 上合成得出但不出声 —— 改回 media_play。
        self.ed_tts = QLineEdit(ANNOUNCE_TEXT)
        self.ed_tts.setFixedHeight(28)
        self.ed_tts.setReadOnly(True)
        self.ed_tts.setStyleSheet(_field_qss())
        row = QWidget()
        rl = QHBoxLayout(row)
        rl.setContentsMargins(0, 0, 0, 0)
        rl.setSpacing(8)
        rl.addWidget(field_label("播报内容"))
        rl.addWidget(self.ed_tts, 1)
        self.ed_audio = QLineEdit(ANNOUNCE_AUDIO)
        self.ed_audio.setFixedHeight(28)
        self.ed_audio.setStyleSheet(_field_qss())
        rl.addWidget(field_label("音频文件"))
        rl.addWidget(self.ed_audio, 1)
        rl.addWidget(field_label("音量"))
        self.ed_vol = QLineEdit("50")
        self.ed_vol.setFixedSize(50, 28)
        self.ed_vol.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.ed_vol.setStyleSheet(_field_qss())
        rl.addWidget(self.ed_vol)
        lay.addWidget(row)
        lay.addWidget(hint("播放走 media_play（文件在机器人侧，内容由音频文件决定）；"
                           "文本只用于报告，不参与下发。", size=10, color=T.MUTED))

        self.tbl_tts = Table(["项目", "取值", "结果"],
                             ratios=[1, 1.1, 0.45],
                             aligns=[Qt.AlignmentFlag.AlignLeft,
                                     Qt.AlignmentFlag.AlignRight,
                                     Qt.AlignmentFlag.AlignRight])
        for name in ("扬声器设备", "播报内容", "音频文件", "音量", "调用耗时", "服务"):
            self.tbl_tts.add_row([name, "-", "-"])
        lay.addWidget(self.tbl_tts)
        lay.addStretch(1)
        lay.addWidget(self._bottom_row(i, [
            ("7) 查找扬声器", lambda: self.svc and self.svc.list_speakers(), False),
            ("7) 选择扬声器", self._pick_speaker, False),
            ("7) 设置音量", self._set_volume, False),
            ("7) 播放语音", self._play_audio, True),
        ], primary="7) 完成本项", slot=lambda: self._complete(7)))
        self.values[6]["caption"] = "media_play · plughw:3,0 · 音量 50 · 调用 2.4 s"
        return w

    def _p8(self, i: int) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(16, 10, 16, 12)
        lay.setSpacing(8)

        top = QWidget()
        tl = QHBoxLayout(top)
        tl.setContentsMargins(0, 0, 0, 0)
        tl.setSpacing(8)
        tl.addWidget(field_label("话题筛选"))
        self.ed_filter = QLineEdit()
        self.ed_filter.setFixedHeight(28)
        self.ed_filter.setPlaceholderText("输入关键字过滤话题 · 多词用空格 · 需全部命中")
        self.ed_filter.setStyleSheet(_field_qss())
        self.ed_filter.textChanged.connect(self._filter_tiles)
        tl.addWidget(self.ed_filter, 1)
        self.chk_all = _checkbox("显示全部话题（含非图像）")
        # 原来这个勾选框只建了控件、没接任何槽 —— 点了没反应。接上后
        # 勾选即重新列一遍（含非图像话题），取消勾选回到只列图像话题。
        self.chk_all.toggled.connect(self._refresh_topics)
        tl.addWidget(self.chk_all)
        btn_refresh = PillButton("刷新话题", T.INK2, T.SURFACE, T.BTN_BORDER,
                                 height=28, radius=14, pad=10)
        btn_refresh.clicked.connect(self._refresh_topics)
        tl.addWidget(btn_refresh)
        btn_add = PillButton("+ 新增相机", "#FFFFFF", T.PRIMARY, None, height=28,
                             radius=14, pad=12)
        btn_add.clicked.connect(self._add_camera)
        tl.addWidget(btn_add)
        lay.addWidget(top)

        # 画面墙 = **固定的 3×2 六宫格**，槽位一次性建好、位置永不移动：
        # 相机增删只改槽位内容，不改布局 —— 之前每次刷新都 takeAt 重建，
        # 加上「pixmap 撑大 QLabel」的正反馈，格子会越刷越大、把第三列挤出可视区
        # （出现横向滚动条、画面被压扁）。固定槽位后不会超出边界、也不需要滚动。
        host = QWidget()
        host.setStyleSheet("background:transparent;")
        host.setMinimumHeight(2 * 150 + 10)
        self.tile_grid = QGridLayout(host)
        self.tile_grid.setContentsMargins(0, 0, 0, 0)
        self.tile_grid.setSpacing(10)
        for c in range(3):
            self.tile_grid.setColumnStretch(c, 1)
        for r in range(2):
            self.tile_grid.setRowStretch(r, 1)
        self._slots = []
        for idx in range(self.MAX_CAM_STREAMS):
            tile = CameraTile(idx)
            self.tile_grid.addWidget(tile, idx // 3, idx % 3)
            self._slots.append(tile)
        lay.addWidget(host, 1)
        if getattr(self, "_topic_items", None):
            self._bind_slots(self._desired_layout())

        lay.addWidget(self._bottom_row(i, [
            ("8) 开始相机订阅", self._start_cameras, True),
            ("8) 停止相机订阅", lambda: self.svc and self.svc.stop_all(), False),
        ], primary="8) 完成本项", slot=lambda: self._finish_step8()))
        self.values[7]["caption"] = "订阅后按真实收帧统计路数与最新帧尺寸"
        return w

    def _p9(self, i: int) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(16, 10, 16, 12)
        lay.setSpacing(10)
        self.values[8]["caption"] = "移动 0.1 m/s · 转向 0.5 rad/s · 六向点动 → 急停"

        head = QWidget()
        hl = QHBoxLayout(head)
        hl.setContentsMargins(0, 0, 0, 0)
        hl.setSpacing(8)
        hl.addWidget(field_label("底盘移动速度 (m/s)"))
        self.ed_lin = QLineEdit("0.1")
        self.ed_lin.setFixedSize(64, 28)
        self.ed_lin.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.ed_lin.setStyleSheet(_field_qss())
        hl.addWidget(self.ed_lin)
        hl.addWidget(field_label("转向速度 (rad/s)"))
        self.ed_ang = QLineEdit("0.5")
        self.ed_ang.setFixedSize(64, 28)
        self.ed_ang.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.ed_ang.setStyleSheet(_field_qss())
        hl.addWidget(self.ed_ang)
        hl.addStretch(1)
        self.lbl_chassis = StatusText("状态: 就绪", T.SUCCESS)
        hl.addWidget(self.lbl_chassis)
        lay.addWidget(head)

        pad = QWidget()
        grid = QGridLayout(pad)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setSpacing(8)
        for c in range(3):
            grid.setColumnStretch(c, 1)
        specs = [("↑ 前进", "forward", 0, 1), ("← 左移", "left", 1, 0),
                 ("■ 停止", "stop", 1, 1), ("→ 右移", "right", 1, 2),
                 ("↓ 后退", "back", 2, 1), ("↶ 左转", "turn_l", 3, 0),
                 ("↷ 右转", "turn_r", 3, 2)]
        for text, axis, r, c in specs:
            b = PillButton(text, T.INK, T.SURFACE, T.BTN_BORDER, height=44,
                           radius=8, pad=14)
            b.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
            b.clicked.connect(lambda _=False, a=axis: self._chassis(a))
            grid.addWidget(b, r, c)
        stop = PillButton("急停", "#FFFFFF", T.DANGER, None, height=44, radius=8,
                          pad=14)
        stop.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        stop.clicked.connect(self._emergency_stop)
        grid.addWidget(stop, 3, 1)
        lay.addWidget(pad)
        # 列宽交给 stretch 均分，左右两侧的空白由水平留白吸收
        self.pad = pad

        lay.addWidget(hint("测试项目检查 · 试过哪一项就手工打钩（点方向按钮也会自动打钩）",
                           wrap=False))
        chk_row = QWidget()
        cl = QHBoxLayout(chk_row)
        cl.setContentsMargins(0, 0, 0, 0)
        cl.setSpacing(14)
        # 旧版就是 QCheckBox，现场按实际试过的项目自己打钩；原实现做成只读 QLabel，
        # 「○ → ✓」全靠代码点亮，人不能改，也就没法如实记录「这一项没试」。
        self._chk: dict[str, QCheckBox] = {}
        for text, axis in (("前进", "forward"), ("后退", "back"), ("左移", "left"),
                           ("右移", "right"), ("左转", "turn_l"), ("右转", "turn_r"),
                           ("急停", "stop")):
            cb = _checkbox(text)
            self._chk[axis] = cb
            cl.addWidget(cb)
        cl.addStretch(1)
        lay.addWidget(chk_row)
        lay.addStretch(1)
        lay.addWidget(self._bottom_row(i, [], primary="9) 完成本项",
                                       slot=self._finish_step9))
        return w

    def _finish_step9(self):
        """未打钩的项目先问一句再放行（旧版 `_factory_new_step9_done_click` 同口径）。"""
        missing = [cb.text() for cb in self._chk.values() if not cb.isChecked()]
        if missing:
            note = "、".join(missing)
            if confirm(self, "确认完成",
                       f"以下项目未打钩：{note}\n是否仍要确认完成？",
                       ok_text="仍然完成", cancel_text="回去打钩") != "ok":
                self._log("WARN", f"[WARN] 步骤9 未完成项目：{note}")
                return
            self._log("WARN", f"[WARN] 步骤9 带未打钩项确认完成：{note}")
        self._complete(9)

    # ---------------- 小件 ----------------
    def _bottom_row(self, i: int, buttons, primary: str, slot, extra=None) -> QWidget:
        w = QWidget()
        lay = QHBoxLayout(w)
        lay.setContentsMargins(0, 10, 0, 0)
        lay.setSpacing(8)
        for text, fn, _primary in buttons:
            b = PillButton(text, T.INK2, T.SURFACE, T.BTN_BORDER, height=30,
                           radius=15, pad=12)
            b.clicked.connect(fn)
            lay.addWidget(b)
        lay.addStretch(1)
        if extra is not None:
            lay.addWidget(extra)
        b = PillButton(primary, "#FFFFFF", T.PRIMARY, None, height=30, radius=15,
                       pad=14)
        b.clicked.connect(slot)
        lay.addWidget(b)
        return w

    # ---- 步骤 7 ----
    def _pick_speaker(self):
        name = self.sel_speaker.currentText()
        if not name:
            self._log("WARN", "[WARN] 先「查找扬声器」后从下拉框选择设备")
            return
        self.values[6]["扬声器设备"] = name
        self.tbl_tts.rows[0].labels[1].setText(name)
        self.tbl_tts.rows[0].labels[2].setText("下发中…")
        self.tbl_tts.rows[0].labels[2].setStyleSheet(
            T.label_qss(11, T.PRIMARY, "regular", title=False))
        if self.svc is not None:
            self.svc.select_speaker(name)

    def _set_volume(self):
        raw = (self.ed_vol.text() or "").strip()
        try:
            vol = int(float(raw))
        except (TypeError, ValueError):
            self._log("WARN", "[WARN] 音量必须是数字")
            return
        self.values[6]["音量"] = str(vol)
        self.tbl_tts.rows[3].labels[1].setText(str(vol))
        self.tbl_tts.rows[3].labels[2].setText("下发中…")
        self.tbl_tts.rows[3].labels[2].setStyleSheet(
            T.label_qss(11, T.PRIMARY, "regular", title=False))
        if self.svc is not None:
            self.svc.set_volume(vol, speaker=self.sel_speaker.currentText().strip())

    def _play_audio(self):
        """只置「进行中」，结果等 `audio_result` 回来再写。

        原实现在调用**之前**就把「播报内容=已播放 / 音频文件=存在」写进表里，
        服务失败也不回改 —— 现场 media_play 字段错误连挂几十次，表格照样全绿。
        """
        if self.svc is None:
            return
        try:
            vol = int(float(self.ed_vol.text() or 50))
        except (TypeError, ValueError):
            vol = 50
        for row, text in ((1, self.ed_tts.text()), (2, self.ed_audio.text())):
            self.tbl_tts.rows[row].labels[1].setText(text)
            self.tbl_tts.rows[row].labels[2].setText("进行中…")
            self.tbl_tts.rows[row].labels[2].setStyleSheet(
                T.label_qss(11, T.PRIMARY, "regular", title=False))
        self.tbl_tts.rows[5].labels[1].setText("/zj_humanoid/audio/media_play")
        self.svc.play_audio(self.ed_tts.text(), self.ed_audio.text(), vol,
                            speaker=self.sel_speaker.currentText().strip())

    # ---- 步骤 8 ----
    MAX_CAM_STREAMS = 6

    def _start_cameras(self):
        if self.svc is None:
            return
        targets = [(n, self._type_of(n)) for n in self._slot_names]
        if not targets:
            self._log("WARN", "[WARN] 画面墙还没有相机，先点「刷新话题」或「+ 新增相机」")
            return
        self._sub_names = [n for n, _ in targets]
        self._live_names.clear()
        self._live_meta.clear()
        self._log("INFO", f"[INFO] 订阅 {len(targets)} 路画面："
                          + ", ".join(self._cam_alias(n) for n, _ in targets))
        self.svc.camera_subscribe(targets)
        QTimer.singleShot(6000, self._verify_frames)

    def _refresh_topics(self, *_a):
        if self.svc is None:
            return
        all_topics = bool(getattr(self, "chk_all", None) and self.chk_all.isChecked())
        self.svc.camera_topics(include_all=all_topics)

    def _filter_tiles(self, text: str):
        """按关键字隐藏不相关的格子（槽位本身不动，隐藏只是 setVisible(False)）。"""
        words = [w for w in str(text or "").lower().split() if w]
        for tile in self._slots:
            if not tile.name:
                tile.setVisible(not words)      # 有筛选条件时空位一律收起来
                continue
            ok = all(w in tile.name.lower() for w in words) if words else True
            tile.setVisible(ok)

    # ---- 步骤 9 ----
    def _chassis(self, axis: str):
        if self.svc is None:
            return
        try:
            lin = float(self.ed_lin.text() or 0.1)
            ang = float(self.ed_ang.text() or 0.5)
        except ValueError:
            lin, ang = 0.1, 0.5
        self.svc.chassis_vel(lin, ang, axis)
        self.lbl_chassis.set_state(f"状态: {axis}", T.PRIMARY)
        cb = self._chk.get(axis)
        if cb is not None:
            cb.setChecked(True)      # 点过就自动打钩，人也可以再手工取消

    def _finish_step8(self):
        """步骤8 完成前置校验：一路画面都没收到就不许标记完成。

        原版 `_factory_new_camera_requirement` + `factory_new_step8_finish`：
        相机是「看得见才算测过」的项目，空点完成会让报告带假通过。
        """
        if not self._live_names:
            self._log("WARN", "[WARN] 还没收到任何相机画面，先点「开始订阅」并确认画面出现")
            self.values[7]["caption"] = "未收到画面，暂不能标记完成"
            return
        self.values[7]["caption"] = f"已收到 {len(self._live_names)} 路画面"
        self._complete(8)

    def _enable_force_sensor(self):
        if self.svc is None:
            return
        self.tbl_force.rows[4].labels[1].setText("下发中…")
        self._log("INFO", "[INFO] 正在把 enable_force_sensor: true 写入小脑(PICO)中间件配置")
        self.svc.enable_force_sensor()

    def _emergency_stop(self):
        """急停：先服务后软停止，与「■ 停止」（只减速）区分开。"""
        if self.svc is None:
            return
        self.svc.chassis_emergency()
        self.lbl_chassis.set_state("状态: 急停触发", T.DANGER)
        cb = getattr(self, "_chk", {}).get("stop")
        if cb is not None:
            cb.setChecked(True)

    # ---------------- 生命周期 ----------------
    def on_show(self):
        if self.svc is None:
            return
        # 机型可能是页面建好之后才被状态监控读回的 —— 每次进页重读一次
        before = self.svc.model
        self.svc.refresh_model()
        changed = before != self.svc.model
        # I2 / I3 暂不支持工厂测试：整页切说明，且不触发任何自动探测
        if not self._apply_support(announce=True):
            if changed:
                self._drop_script_panels()      # 不支持就不重建，反正整页被遮住
            return
        if changed:
            self._drop_script_panels()
            self._switch(self.cur, log=False)
        self._auto_probe(self.cur)

    def _drop_script_panels(self):
        """机型变了就丢掉步骤 3 / 4 的面板，让「机型 → 动作序列」按新机型重画。"""
        for i in (2, 3):
            old = self._panels.pop(i, None)
            if old is not None:
                self.stack.removeWidget(old)
                old.deleteLater()
