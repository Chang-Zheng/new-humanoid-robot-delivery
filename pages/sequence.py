"""07 序列动作 —— 设计稿 07.1 / 07.2（序列列表 · 步骤编辑 · 执行三栏）。

- 序列存档与原版同文件（`.runtime/motion_sequences_<机型>.json`），
  旧序列能直接读出来，新写的行也保留旧键（旧版本仍可打开）。
- 步骤编辑：MoveJ（部位 + 目标数组 + 速度/加速度）与灵巧手（手 + 预设 + 目标数组）
  两个页签，「动作后延时」「失败重试」两者共用。
- 执行：逐步下发 + 进度条；「打断执行」= 当前动作跑完就停，后续不再下发。
"""

from __future__ import annotations

import copy
import os

from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtWidgets import (
    QFileDialog, QFrame, QHBoxLayout, QLabel, QLineEdit, QScrollArea,
    QVBoxLayout, QWidget,
)

from services import joint_control as JC
from services import sequence as SQ
from services.joint_control import JointControlService
from core import robot_models as RM
from services.logbus import BUS
from services.sequence import SequenceService
from ui import theme as T
from ui.dialogs import confirm, info, pick_item, prompt_name
from ui.steps import ArrayBox, field_label, field_row, hint
from ui.widgets import (
    Card, ClickLabel, PillButton, Segmented, Select, fill_select,
)

# 机型候选与关节控制页（06）**共用一份** `core.robot_models.CONTROL_MODELS`：
# WA1 / WA2 / I2 / I3 / U2，不含 WA2-LS（现场 2026-11-27 要求，WA2-LS 归到 WA2）。
# 存档仍按 `SQ.model_tag()` 归一（U2→WA1、I3→WA2，与同族共用一份序列文件）。
MODELS = list(RM.CONTROL_MODELS)

HAND_TEXT = {"左手": "left", "右手": "right", "双手": "dual"}
PART_TEXT = JC.PART_LABELS if hasattr(JC, "PART_LABELS") else {
    p: f"{p}" for p in JC.PART_ORDER}
PART_ITEMS = [f"{p} ({code})" for p, code in (
    ("左臂", "arm_l"), ("右臂", "arm_r"), ("双臂", "dual"), ("脖子", "neck"),
    ("腰部", "waist"), ("升降", "lift"), ("全身", "whole"))]
PART_LIST = [p for p, _ in (("左臂", 1), ("右臂", 2), ("双臂", 3), ("脖子", 4),
                            ("腰部", 8), ("升降", 16), ("全身", 15))]


def _part_of(text: str) -> str:
    return str(text or "").split(" (")[0].strip() or "左臂"


class NumEdit(QLineEdit):
    """无边框数字输入：右对齐、等宽，改动即回调。"""

    def __init__(self, text: str, width: int = 64, parent=None):
        super().__init__(text, parent)
        self.setFixedSize(width, 26)
        self.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.setStyleSheet(
            f"QLineEdit{{background:{T.FIELD_BG};border:1px solid transparent;"
            f"border-radius:6px;padding:0 8px;color:{T.INK};"
            f"{T.font(11, 'regular', mono=True)}}}"
            f"QLineEdit:focus{{border:1px solid {T.PRIMARY};background:{T.SURFACE};}}")


class EnableDot(QFrame):
    """10×10 小方块：绿=执行，灰=跳过。点它只切开关，不选中整行。

    原版就是这个交互（`enable_btn` 16×16 方块）。执行层 `services/sequence.py`
    一直按 `enabled` 过滤，没有这个开关时旧存档里停用的步骤会静默跳过且无法恢复。
    """

    clicked = pyqtSignal()

    def __init__(self, on: bool = True, parent=None):
        super().__init__(parent)
        self._on = bool(on)
        self.setFixedSize(10, 10)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip("点击切换是否执行此动作")
        self._paint()

    def _paint(self):
        color = T.SUCCESS if self._on else T.MUTED
        self.setStyleSheet(f"background:{color};border:none;border-radius:2px;")

    def mouseReleaseEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton:
            self._on = not self._on
            self._paint()
            self.clicked.emit()
            e.accept()
            return
        super().mouseReleaseEvent(e)


class StepRow(QFrame):
    clicked = pyqtSignal(int)
    toggled = pyqtSignal(int, bool)

    def __init__(self, index: int, step: dict, parent=None):
        super().__init__(parent)
        self.index = index
        self._enabled = bool(step.get("enabled", True))
        self.setFixedHeight(34)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self._selected = False
        lay = QHBoxLayout(self)
        lay.setContentsMargins(12, 0, 12, 0)
        lay.setSpacing(8)
        self.dot = EnableDot(self._enabled)
        self.dot.clicked.connect(lambda: self.toggled.emit(self.index, self.dot._on))
        lay.addWidget(self.dot)
        self.num = QLabel(f"{index + 1:02d}")
        lay.addWidget(self.num)
        self.name = QLabel(str(step.get("name") or "未命名步骤"))
        lay.addWidget(self.name, 1)
        self.state = QLabel("待执行")
        lay.addWidget(self.state)
        self.set_selected(False)

    def set_selected(self, on: bool, state_text: str | None = None):
        self._selected = on
        bg = T.PRIMARY_SOFT if on else "transparent"
        self.setStyleSheet(f"background:{bg};border:none;border-radius:6px;")
        self.num.setStyleSheet(T.label_qss(10, T.PRIMARY if on else T.MUTED,
                                          "medium", mono=True))
        # 停用的步骤名一律灰掉（选中也不例外），一眼能看出「这步不会跑」
        name_color = T.INK if (on and self._enabled) else (
            T.INK3 if self._enabled else T.MUTED)
        self.name.setStyleSheet(T.label_qss(11, name_color,
                                            "bold" if on else "regular", title=False))
        if state_text is not None:
            self._state_text = state_text
        self._apply_state()

    def _apply_state(self):
        text = getattr(self, "_state_text", "待执行")
        color = T.MUTED
        if text == "完成":
            color = T.SUCCESS
        elif text in ("编辑中", "运行中"):
            color = T.PRIMARY
        elif text == "失败":
            color = T.DANGER
        self.state.setText(text)
        self.state.setStyleSheet(T.label_qss(10, color, "regular", title=False))

    def set_state(self, text: str):
        self._state_text = text
        self._apply_state()

    def mouseReleaseEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit(self.index)
        super().mouseReleaseEvent(e)


class SequencePage(QWidget):
    def __init__(self, ctx=None, win=None, parent=None):
        super().__init__(parent)
        self.ctx = ctx
        self.win = win
        self.svc = SequenceService(ctx) if ctx is not None else None
        self.jc = JointControlService(ctx) if ctx is not None else None
        # 机型可在这页临时切换：切档会换一份存档（motion_sequences_<机型>.json）
        # 口径与关节控制页一致：`RM.control_model()` 归一（WA2-LS → WA2）
        self.model = RM.control_model(SQ.model_tag(ctx)) or SQ.model_tag(ctx)
        #: 上一次「自动匹配」得到的机型；用户手动切过就不再覆盖（见 on_show）
        self._auto_model = self.model
        self._user_model = False
        self._syncing = False
        self.data = SQ.load_sequences(ctx, self.model)
        self.cur_seq = int(self.data.get("current_index", 0) or 0)
        self.cur_step = 0
        self.editing = False
        self._rows: list[StepRow] = []
        self._loop = 1
        # 未保存修改：进入步骤时拍快照，改字段只标脏，点「保存此步」才落盘
        self._snap: dict | None = None
        self._snap_key: tuple[int, int] | None = None
        self._dirty = False
        self._build()
        self._bind_service()
        self._refresh_all()
        self._snapshot()

    # ---------------- 构建 ----------------
    def _build(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(24, 20, 24, 20)
        root.setSpacing(13)
        root.addWidget(self._build_toolbar())

        body = QHBoxLayout()
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(13)
        body.addWidget(self._build_list_card(), 0)
        body.addWidget(self._build_editor_card(), 1)
        body.addWidget(self._build_run_card(), 0)
        root.addLayout(body, 1)

    def _build_toolbar(self) -> QFrame:
        bar = QFrame()
        bar.setObjectName("seqBar")
        bar.setStyleSheet(f"QFrame#seqBar{{background:{T.SURFACE};border:1px solid {T.LINE};"
                          f"border-radius:{T.CARD_R}px;}}")
        bar.setFixedHeight(56)
        lay = QHBoxLayout(bar)
        lay.setContentsMargins(16, 0, 16, 0)
        lay.setSpacing(8)
        lay.addWidget(field_label("序列"))
        self.sel_seq = Select([], width=150)
        self.sel_seq.currentIndexChanged.connect(self._on_seq_changed)
        lay.addWidget(self.sel_seq)
        lay.addSpacing(2)
        lay.addWidget(field_label("机型"))
        self.sel_model = Select(MODELS, width=96)
        fill_select(self.sel_model, self.model)
        self.sel_model.currentTextChanged.connect(self._on_model_changed)
        lay.addWidget(self.sel_model)

        for text, slot in (("新增序列", self._add_sequence),
                           ("重命名", self._rename_sequence),
                           ("删除", self._delete_sequence)):
            b = PillButton(text, T.INK2, T.SURFACE, T.BTN_BORDER, height=30, pad=12)
            b.clicked.connect(slot)
            lay.addWidget(b)

        self.btn_edit = PillButton("开始编辑", "#FFFFFF", T.PRIMARY, None,
                                   height=30, pad=14)
        self.btn_edit.clicked.connect(self._toggle_edit)
        lay.addWidget(self.btn_edit)
        self.btn_save = PillButton("保存编辑", T.INK2, T.SURFACE, T.BTN_BORDER,
                                   height=30, pad=12)
        self.btn_save.clicked.connect(self._save_sequence)
        lay.addWidget(self.btn_save)

        lay.addStretch(1)
        for text, slot in (("加载序列", self._load_from_file),
                           ("导出 YAML", lambda: self._export("yaml")),
                           ("导出 Python", lambda: self._export("py"))):
            b = PillButton(text, T.INK2, T.SURFACE, T.BTN_BORDER, height=30, pad=12)
            b.clicked.connect(slot)
            lay.addWidget(b)
        return bar

    def _build_list_card(self) -> Card:
        card = Card("序列", caption="0 步", header_h=44,
                    actions=[("新增", T.PRIMARY, "medium")])
        card.setFixedWidth(268)
        card.action_map["新增"].clicked.connect(self._add_step)
        body = card.body_layout()
        body.setContentsMargins(10, 10, 10, 10)
        body.setSpacing(0)
        self.list_card = card

        self.step_host = QWidget()
        self.step_host.setStyleSheet("background:transparent;border:none;")
        self.step_lay = QVBoxLayout(self.step_host)
        self.step_lay.setContentsMargins(0, 0, 0, 0)
        self.step_lay.setSpacing(2)
        self.step_lay.addStretch(1)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setStyleSheet("QScrollArea{background:transparent;border:none;}")
        scroll.viewport().setStyleSheet("background:transparent;")
        scroll.setWidget(self.step_host)
        body.addWidget(scroll, 1)

        row = QWidget()
        rl = QHBoxLayout(row)
        rl.setContentsMargins(0, 8, 0, 0)
        rl.setSpacing(6)
        for text, slot, color in (("上移", lambda: self._move_step(-1), T.INK2),
                                  ("下移", lambda: self._move_step(1), T.INK2),
                                  ("删除", self._delete_step, T.DANGER)):
            b = PillButton(text, color, T.SURFACE, T.BTN_BORDER, height=28, pad=10)
            b.clicked.connect(slot)
            rl.addWidget(b)
        rl.addStretch(1)
        body.addWidget(row)
        return card

    def _build_editor_card(self) -> Card:
        card = Card("步骤", caption="", action="读取当前姿态", header_h=44)
        self.edit_card = card
        card.action_map["读取当前姿态"].clicked.connect(self._read_pose)
        self._build_name_editor(card)
        body = card.body_layout()
        body.setContentsMargins(16, 10, 16, 14)
        body.setSpacing(8)

        self.seg_kind = Segmented(["MoveJ", "灵巧手"], height=30, seg_height=26,
                                  radius=8, seg_radius=6, fs=11)
        self.seg_kind.changed.connect(self._on_kind)
        body.addWidget(field_row(self.seg_kind, None))

        # MoveJ 页：部位
        self.box_movej = QWidget()
        ml = QVBoxLayout(self.box_movej)
        ml.setContentsMargins(0, 0, 0, 0)
        ml.setSpacing(8)
        self.sel_part = Select(PART_ITEMS, width=130)
        self.sel_part.currentIndexChanged.connect(lambda *_: self._on_part())
        ml.addWidget(field_row(field_label("部位"), self.sel_part,
                               self._part_hint()))
        ml.addWidget(self._target_head("目标数组 (rad)", "15 位 · 显示 4 位小数"))
        self.lbl_movej_span = self._head_notes[-1]
        self.box_pose = ArrayBox("读取当前姿态或直接粘贴数组", height=104)
        self.box_pose.textChanged.connect(self._on_pose_edit)
        ml.addWidget(self.box_pose)
        ml.addWidget(hint("每行 5 个 · 支持最多 15 个关节（全身）· "
                          "原始 16 位小数统一四舍五入到 4 位，不丢关节"))
        body.addWidget(self.box_movej)

        # 灵巧手页：手 + 预设
        self.box_hand = QWidget()
        hl = QVBoxLayout(self.box_hand)
        hl.setContentsMargins(0, 0, 0, 0)
        hl.setSpacing(8)
        self.sel_hand = Select(list(HAND_TEXT.keys()), width=130)
        self.sel_hand.currentIndexChanged.connect(lambda *_: self._on_hand())
        hl.addWidget(field_row(field_label("手"), self.sel_hand,
                               hint("右手 / 左手 / 双手", wrap=False)))
        self.sel_preset = Select([], width=170)
        self.sel_preset.currentIndexChanged.connect(lambda *_: self._apply_preset())
        self.lbl_finger_span = hint("12 位 · 显示 4 位小数", wrap=False)
        hl.addWidget(field_row(field_label("预设"), self.sel_preset, None,
                               self.lbl_finger_span))
        hl.addWidget(self._target_head("目标数组 (rad)", ""))
        self.box_finger = ArrayBox("每行 4 个，共 12 个值", height=104)
        self.box_finger.textChanged.connect(self._on_pose_edit)
        hl.addWidget(self.box_finger)
        hl.addWidget(hint("每行 4 个 · 0~1.3 rad，1.3 = 闭合；显示 4 位小数"))
        body.addWidget(self.box_hand)

        body.addWidget(self._sep())
        body.addWidget(self._num_row("速度 / 加速度", "v", "acc", mono=True))
        body.addWidget(self._num_row("动作后延时", "delay", None, unit="s"))
        body.addWidget(self._num_row("失败重试", "retry", None, unit="次"))
        self.lbl_note = hint("腰部与升降步骤速度自动降到 0.5 / 1.0，避免踩到限位看门狗。")
        body.addWidget(self.lbl_note)
        body.addStretch(1)

        row = QWidget()
        rl = QHBoxLayout(row)
        rl.setContentsMargins(0, 0, 0, 0)
        rl.setSpacing(10)
        b_read = PillButton("读取当前姿态", T.INK2, T.SURFACE, T.BTN_BORDER,
                            height=32, radius=8, pad=14)
        b_read.clicked.connect(self._read_pose)
        rl.addWidget(b_read)
        self.btn_save_step = PillButton("保存此步", "#FFFFFF", T.PRIMARY, None,
                                        height=32, radius=8, pad=16)
        self.btn_save_step.clicked.connect(lambda: self._save_step())
        self.btn_save_step.set_enabled(False)
        rl.addWidget(self.btn_save_step)
        rl.addStretch(1)
        self.btn_try = PillButton("试运行此步", "#FFFFFF", T.PRIMARY, None,
                                  height=32, radius=8, pad=16)
        self.btn_try.clicked.connect(self._try_step)
        rl.addWidget(self.btn_try)
        body.addWidget(row)
        return card

    def _build_run_card(self) -> Card:
        card = Card("执行", caption="0 / 0", header_h=44)
        card.setFixedWidth(268)
        self.run_card = card
        body = card.body_layout()
        body.setContentsMargins(14, 10, 14, 12)
        body.setSpacing(10)

        self.bar = QFrame()
        self.bar.setFixedHeight(4)
        self.bar.setStyleSheet(f"background:{T.LINE};border:none;border-radius:2px;")
        self.bar_fill = QFrame(self.bar)
        self.bar_fill.setStyleSheet(
            f"background:{T.SUCCESS};border:none;border-radius:2px;")
        self.bar_fill.setGeometry(0, 0, 0, 4)
        body.addWidget(self.bar)

        self.row_loop = self._kv_click("循环", "关闭")
        body.addWidget(self.row_loop[0])
        self.row_break = self._kv_static("中断方式", "movej stop")
        body.addWidget(self.row_break[0])

        self.btn_run = PillButton("执行序列", "#FFFFFF", T.PRIMARY, None,
                                  height=34, radius=8, pad=16)
        self.btn_run.clicked.connect(self._run)
        body.addWidget(self.btn_run)
        self.btn_pause = PillButton("暂停", T.INK2, T.SURFACE, T.BTN_BORDER,
                                    height=34, radius=8, pad=16)
        self.btn_pause.clicked.connect(self._toggle_pause)
        body.addWidget(self.btn_pause)
        self.btn_stop = PillButton("打断执行", T.DANGER, "#FCE9E7", None,
                                   height=34, radius=8, pad=16)
        self.btn_stop.clicked.connect(self._stop)
        body.addWidget(self.btn_stop)

        self.btn_plot = PillButton("控制Plot", T.INK2, T.SURFACE, T.BTN_BORDER,
                                   height=30, radius=8, pad=12)
        self.btn_plot.setToolTip("画上一轮「执行序列 / 单步调试」的期望轨迹与实时反馈")
        self.btn_plot.clicked.connect(self._plot)
        body.addWidget(self.btn_plot)

        body.addSpacing(6)
        body.addWidget(hint("导出", wrap=False))
        self.seg_export = Segmented(["JSON", "YAML", "PY"], height=30, seg_height=26,
                                    radius=8, seg_radius=6, fs=11)
        self.seg_export.changed.connect(lambda i: self._export(("json", "yaml", "py")[i]))
        body.addWidget(self.seg_export, 0, Qt.AlignmentFlag.AlignLeft)
        body.addStretch(1)
        return card

    # ---- 小件 ----
    def _build_name_editor(self, card: Card):
        """把卡片标题换成可编辑的步骤名称（用户要求：名称位置直接能改）。"""
        card.title_label.setVisible(False)
        hl = card.header.layout()

        self.lbl_step_no = QLabel("步骤 00")
        self.lbl_step_no.setStyleSheet(T.label_qss(10, T.MUTED, "medium", mono=True))
        hl.insertWidget(0, self.lbl_step_no)

        self.ed_name = QLineEdit()
        self.ed_name.setFixedSize(196, 28)
        self.ed_name.setPlaceholderText("请输入步骤名称")
        self.ed_name.textChanged.connect(self._on_name_edit)
        hl.insertWidget(1, self.ed_name)
        # 可编辑时是输入框（浅底 + 描边），只读时退回纯文字，看着就像标题
        self._set_name_error(False)

        self.lbl_dirty = hint("未保存", 10, T.WARN_TEXT, wrap=False)
        self.lbl_dirty.setVisible(False)
        hl.insertWidget(2, self.lbl_dirty)

    def _part_hint(self) -> QLabel:
        lb = hint("左臂 / 右臂 / 双臂 / 脖子 / 腰部 / 全身 / 升降", wrap=False)
        lb.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        return lb

    def _target_head(self, title: str, note: str) -> QWidget:
        w = QWidget()
        lay = QHBoxLayout(w)
        lay.setContentsMargins(0, 4, 0, 0)
        lay.setSpacing(8)
        lb = QLabel(title)
        lb.setStyleSheet(T.label_qss(11, T.INK, "medium", title=False))
        lay.addWidget(lb)
        lay.addStretch(1)
        self._head_notes = getattr(self, "_head_notes", [])
        n = hint(note, wrap=False)
        self._head_notes.append(n)
        lay.addWidget(n)
        return w

    @staticmethod
    def _sep() -> QFrame:
        f = QFrame()
        f.setFixedHeight(1)
        f.setStyleSheet(f"background:{T.LINE_SOFT};border:none;")
        return f

    def _num_row(self, label: str, key: str, key2: str | None,
                 mono: bool = False, unit: str = "") -> QWidget:
        w = QWidget()
        lay = QHBoxLayout(w)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(6)
        lb = field_label(label)
        lay.addWidget(lb)
        lay.addStretch(1)
        e1 = NumEdit("", 62)
        e1.editingFinished.connect(lambda: self._on_num(key, e1.text()))
        lay.addWidget(e1)
        if key2:
            s = QLabel("/")
            s.setStyleSheet(T.label_qss(11, T.MUTED, "regular", mono=True))
            lay.addWidget(s)
            e2 = NumEdit("", 62)
            e2.editingFinished.connect(lambda: self._on_num(key2, e2.text()))
            lay.addWidget(e2)
            self.__dict__[f"ed_{key2}"] = e2
        if unit:
            u = QLabel(unit)
            u.setStyleSheet(T.label_qss(10, T.MUTED, "regular", title=False))
            u.setFixedWidth(14)
            lay.addWidget(u)
        self.__dict__[f"ed_{key}"] = e1
        return w

    def _kv_click(self, key: str, value: str):
        w = QWidget()
        lay = QHBoxLayout(w)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(8)
        k = QLabel(key)
        k.setStyleSheet(T.label_qss(11, T.INK2, "regular", title=False))
        v = ClickLabel(value, 11, T.INK, "regular")
        v.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        v.setFixedWidth(70)
        v.clicked.connect(self._cycle_loop)
        lay.addWidget(k)
        lay.addStretch(1)
        lay.addWidget(v)
        return w, v

    def _kv_static(self, key: str, value: str):
        w = QWidget()
        lay = QHBoxLayout(w)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(8)
        k = QLabel(key)
        k.setStyleSheet(T.label_qss(11, T.INK2, "regular", title=False))
        v = QLabel(value)
        v.setStyleSheet(T.label_qss(11, T.MUTED, "regular", mono=True))
        lay.addWidget(k)
        lay.addStretch(1)
        lay.addWidget(v)
        return w, v

    # ---------------- 数据 ----------------
    def _seqs(self) -> list[dict]:
        return self.data.setdefault("sequences", [])

    def _seq(self) -> dict:
        seqs = self._seqs()
        if not seqs:
            seqs.append({"id": 1, "name": "默认序列",
                         "rows": [dict(s) for s in SQ.DEFAULT_SEQUENCE]})
            self.cur_seq = 0
        idx = min(max(0, self.cur_seq), len(seqs) - 1)
        self.cur_seq = idx
        return seqs[idx]

    def _steps(self) -> list[dict]:
        return self._seq().setdefault("rows", [])

    def _step(self) -> dict | None:
        steps = self._steps()
        if not steps:
            return None
        self.cur_step = min(max(0, self.cur_step), len(steps) - 1)
        return steps[self.cur_step]

    # ---------------- 刷新 ----------------
    def _refresh_all(self):
        self._refresh_seq_combo()
        self._refresh_steps()
        self._refresh_editor()
        self._refresh_run()

    def _refresh_seq_combo(self):
        self.sel_seq.blockSignals(True)
        self.sel_seq.clear()
        for seq in self._seqs():
            self.sel_seq.addItem(str(seq.get("name") or "序列"))
        self.sel_seq.setCurrentIndex(self.cur_seq)
        self.sel_seq.blockSignals(False)

    def _refresh_steps(self):
        for row in self._rows:
            row.setParent(None)
            row.deleteLater()
        self._rows.clear()
        steps = self._steps()
        for i, step in enumerate(steps):
            row = StepRow(i, step)
            row.clicked.connect(self._select_step)
            row.toggled.connect(self._toggle_step_enabled)
            row.set_state("编辑中" if (self.editing and i == self.cur_step) else "待执行")
            self.step_lay.insertWidget(self.step_lay.count() - 1, row)
            self._rows.append(row)
        if self._rows:
            self._rows[min(self.cur_step, len(self._rows) - 1)].set_selected(True)
        self.list_card.set_caption(f"{len(steps)} 步")
        self.lbl_step_no.setText(f"步骤 {self.cur_step + 1:02d}")

    def _toggle_step_enabled(self, index: int, on: bool):
        """切某一步的启用开关：只改 enabled 并落盘，不进入编辑态、不打断当前选中。"""
        steps = self._steps()
        if not (0 <= index < len(steps)):
            return
        steps[index]["enabled"] = bool(on)
        # 当前步骤正在编辑时，快照里的 enabled 也要跟着走，否则会被判成「有未保存修改」
        if (self._snap is not None
                and getattr(self, "_snap_key", None) == (self.cur_seq, index)):
            self._snap["enabled"] = bool(on)
        name = str(steps[index].get("name") or f"步骤 {index + 1:02d}")
        if self._save_sequence(quiet=True):
            BUS.ok(f"[OK] 已{'启用' if on else '停用'}步骤「{name}」")
        self._refresh_steps()
        self._refresh_dirty()

    def _refresh_editor(self):
        step = self._step()
        enabled = bool(step) and self.editing
        for w in (self.box_movej, self.box_hand, self.seg_kind, self.btn_try,
                  self.sel_part, self.sel_hand, self.sel_preset, self.ed_name):
            w.setEnabled(enabled)
        self.btn_save_step.set_enabled(enabled)
        self.lbl_step_no.setText(f"步骤 {self.cur_step + 1:02d}")
        self.ed_name.blockSignals(True)
        self.ed_name.setText(str((step or {}).get("name") or ""))
        self.ed_name.blockSignals(False)
        self._set_name_error(False)
        if not step:
            self.edit_card.set_caption("")
            self.box_pose.clear_values()
            self.box_finger.clear_values()
            self._refresh_dirty()
            return
        is_finger = step.get("kind") == SQ.KIND_GESTURE
        self.seg_kind.blockSignals(True)
        self.seg_kind.set_current(1 if is_finger else 0)
        self.seg_kind.blockSignals(False)
        self.box_movej.setVisible(not is_finger)
        self.box_hand.setVisible(is_finger)
        self.edit_card.set_caption(
            f"{'gesture' if is_finger else 'movej'} · "
            f"{step.get('hand', '') if is_finger else step.get('part', '')}")
        self._refresh_span_hint(is_finger, step)
        # ⚠️ 必须屏蔽信号：否则回填下拉会反过来触发 _on_part / _on_hand，
        # 既把步骤误标成「有未保存修改」（切步骤就弹询问），
        # 又会把腰部/升降的 v/acc 重置成 1.0/5.0。
        self.sel_part.blockSignals(True)
        self.sel_hand.blockSignals(True)
        try:
            if is_finger:
                side = (step.get("hand") or "dual")
                label = SQ.HAND_LABELS.get(side, "双手")
                self.sel_hand.setCurrentIndex(max(0, list(HAND_TEXT).index(label)))
            else:
                part = step.get("part") or "左臂"
                self.sel_part.setCurrentIndex(max(0, PART_LIST.index(part)
                                                  if part in PART_LIST else 0))
        finally:
            self.sel_part.blockSignals(False)
            self.sel_hand.blockSignals(False)
        box = self.box_finger if is_finger else self.box_pose
        box.blockSignals(True)
        pose = step.get("pose")
        if pose:
            box.set_values(pose, per_line=4 if is_finger else 5)
        else:
            box.clear_values()
        box.blockSignals(False)
        self.ed_v.setText(str(step.get("v", 1.0)))
        self.ed_acc.setText(str(step.get("acc", 5.0)))
        self.ed_delay.setText(str(step.get("delay", 0.5)))
        self.ed_retry.setText(str(step.get("retry", 0)))
        self._refresh_dirty()

    def _refresh_span_hint(self, is_finger: bool, step: dict):
        """目标数组位宽提示：跟着机型 / 部位 / 单双手走，别写死一个数。"""
        if is_finger:
            n = 12 if (step.get("hand") or "dual") == "dual" else 6
            self.lbl_finger_span.setText(f"{n} 位 · 显示 4 位小数")
            return
        n = len(JC.joints_for(step.get("part") or "左臂", self.model))
        self.lbl_movej_span.setText(
            f"{n} 位 · 显示 4 位小数" if n else "该机型无此自由度")

    def _refresh_run(self):
        steps = self._steps()
        total = max(1, len(steps))
        self.run_card.set_caption(f"0 / {len(steps)}")
        self._set_progress(0, total)
        self.row_loop[1].setText("关闭" if self._loop <= 1 else f"{self._loop} 遍")
        running = bool(self.svc and self.svc.is_running())
        self.btn_run._enabled = not running
        self.btn_pause._enabled = running
        self.btn_stop._enabled = running

    def _set_progress(self, done: int, total: int):
        pct = 0.0 if total <= 0 else min(1.0, done / total)
        w = max(0, self.bar.width())
        self.bar_fill.setGeometry(0, 0, int(w * pct), self.bar.height() or 4)
        self.run_card.set_caption(f"{done} / {total}")

    def resizeEvent(self, e):
        super().resizeEvent(e)
        # 进度条按父宽重算（窗口拉伸时填充段不能停在旧宽度）
        total = max(1, len(self._steps()))
        done = int(getattr(self, "_done_steps", 0))
        self._set_progress(done, total)

    # ---------------- 未保存修改 ----------------
    def _snapshot(self):
        """记录当前步骤的干净副本（「不保存」时回滚到它）。"""
        step = self._step()
        self._snap = copy.deepcopy(step) if step is not None else None
        self._snap_key = (self.cur_seq, self.cur_step)
        self._dirty = False
        self._refresh_dirty()

    def _mark_dirty(self):
        """标脏前先跟快照逐字段比一遍：值没变（含信号回灌、改了又改回去）就不算修改。"""
        if not self.editing:
            return
        step = self._step()
        same = (
            step is not None
            and self._snap is not None
            and getattr(self, "_snap_key", None) == (self.cur_seq, self.cur_step)
            and step == self._snap
        )
        self._dirty = not same
        self._refresh_dirty()

    def _refresh_dirty(self):
        on = bool(self.editing and self._dirty)
        self.lbl_dirty.setVisible(on)
        self.btn_save_step.set_enabled(bool(self.editing))

    def _set_name_error(self, on: bool):
        """名称框配色：可编辑 = 输入框外观；只读 = 纯文字；空名 = 红框。"""
        line = T.DANGER if on else T.BTN_BORDER
        hover = T.DANGER if on else T.PRIMARY
        self.ed_name.setStyleSheet(
            f"QLineEdit{{background:{T.FIELD_BG};border:1px solid {line};"
            f"border-radius:6px;padding:0 8px;color:{T.INK};"
            f"{T.font(12, 'bold', title=True)}}}"
            f"QLineEdit:hover{{border:1px solid {hover};background:{T.SURFACE};}}"
            f"QLineEdit:focus{{border:1px solid {hover};background:{T.SURFACE};}}"
            f"QLineEdit:disabled{{background:transparent;border:1px solid transparent;"
            f"padding:0 4px;color:{T.INK};}}")

    def _revert_step(self):
        """丢弃未保存的修改：用快照把当前步骤覆盖回去。"""
        step = self._step()
        if step is None or self._snap is None:
            return
        step.clear()
        step.update(copy.deepcopy(self._snap))
        self._dirty = False
        self._refresh_dirty()

    def _save_step(self) -> bool:
        """保存此步：校验名称 → 落盘 → 重拍快照。返回是否成功。"""
        step = self._step()
        if step is None:
            return True
        name = str(self.ed_name.text() or "").strip()
        if not name:
            self._set_name_error(True)
            self.ed_name.setFocus()
            info(self, "请输入步骤名称", "步骤名称不能为空，填好名称再点「保存此步」。")
            return False
        self._set_name_error(False)
        step["name"] = name
        if not self._save_sequence(quiet=True):
            return False
        self._snapshot()
        self._refresh_steps()
        BUS.ok(f"[OK] 已保存步骤「{name}」")
        return True

    def _leave_ok(self) -> bool:
        """离开当前步骤前的把关：有未保存修改就问一句。"""
        if not (self.editing and self._dirty):
            return True
        step = self._step() or {}
        name = str(step.get("name") or "").strip() or "当前步骤"
        r = confirm(self, "未保存的修改",
                    f"「{name}」的修改还没有保存，切换前要保存吗？",
                    ok_text="保存", alt_text="不保存", cancel_text="取消")
        if r == "ok":
            return self._save_step()
        if r == "alt":
            self._revert_step()
            self._refresh_steps()
            self._refresh_editor()
            BUS.warn(f"[WARN] 已放弃「{name}」的未保存修改")
            return True
        return False

    # ---------------- 交互 ----------------
    def _bind_service(self):
        if self.svc is not None:
            self.svc.log.connect(self._on_log)
            self.svc.progress.connect(self._on_progress)
            self.svc.step_state.connect(self._on_step_state)
            self.svc.running_changed.connect(lambda *_: self._refresh_run())
        if self.jc is not None:
            self.jc.log.connect(lambda lv, tx: BUS.push(tx, lv))
            self.jc.movej_filled.connect(lambda vals: self._fill_pose(vals))
            self.jc.finger_filled.connect(lambda vals, _n: self._fill_pose(vals, True))
            self.jc.action_done.connect(self._on_read_done)
        self._load_presets()

    def _on_log(self, level: str, text: str):
        BUS.push(text, level)

    def _on_progress(self, done: int, total: int):
        self._done_steps = done
        self._set_progress(done, total)

    def _on_step_state(self, index: int, state: str):
        if index < len(self._rows):
            text = {"running": "运行中", "done": "完成", "error": "失败",
                    "skip": "跳过"}.get(state, "待执行")
            self._rows[index].set_state(text)

    def _select_step(self, index: int):
        if index == self.cur_step:
            return
        if not self._leave_ok():
            # 用户取消：把高亮还原到原步骤
            self._refresh_steps()
            return
        self.cur_step = index
        for i, row in enumerate(self._rows):
            row.set_selected(i == index, "编辑中" if (self.editing and i == index) else
                             getattr(row, "_state_text", "待执行"))
        self._refresh_steps()
        self._snapshot()
        self._refresh_editor()

    def _on_seq_changed(self, idx: int):
        if idx < 0 or idx == self.cur_seq:
            return
        if not self._leave_ok():
            self.sel_seq.blockSignals(True)
            self.sel_seq.setCurrentIndex(self.cur_seq)
            self.sel_seq.blockSignals(False)
            return
        self.cur_seq = idx
        self.cur_step = 0
        self.data["current_index"] = idx
        SQ.save_sequences(self.ctx, self.data, self.model)
        self._refresh_all()
        self._snapshot()

    def _on_model_changed(self, text: str):
        """切机型 = 换一份存档；改动没保存先问一句。"""
        text = str(text or "").strip()
        if not text or text == self.model:
            return
        if not self._syncing:
            self._user_model = True          # 手动切过，进页自动匹配就不再覆盖
        if not self._leave_ok():
            self.sel_model.blockSignals(True)
            self.sel_model.setCurrentText(self.model)
            self.sel_model.blockSignals(False)
            return
        self._switch_model(text)

    def _switch_model(self, text: str, auto: bool = False):
        """真正换档：重读该机型的存档并重画（不含「未保存」确认）。"""
        self.model = text
        self.data = SQ.load_sequences(self.ctx, self.model)
        self.cur_seq = int(self.data.get("current_index", 0) or 0)
        self.cur_step = 0
        self._refresh_all()
        self._snapshot()
        BUS.info(f"[INFO] 机型{'自动匹配' if auto else '切换'}为 {self.model} · 存档 "
                 f"{os.path.basename(SQ.storage_path(self.ctx, self.model))}")

    # ---------------- 生命周期 ----------------
    def on_show(self):
        # 机型由状态监控读回，页面在软件启动时就建好了 → 每次进页补一次自动匹配。
        # 与关节控制页（06）同一套规则：手动切过不覆盖、有未保存改动不动。
        self._sync_model_from_ctx()

    def _sync_model_from_ctx(self):
        if getattr(self, "sel_model", None) is None:
            return
        if self._user_model or self._dirty or self.editing:
            return
        want = RM.control_model(SQ.model_tag(self.ctx))
        if not want or want in (self._auto_model, self.model):
            return
        self._syncing = True
        try:
            self.sel_model.blockSignals(True)
            try:
                ok = fill_select(self.sel_model, want)
            finally:
                self.sel_model.blockSignals(False)
            if not ok:
                return
            # 自动匹配时不该弹「未保存」确认，所以直接走 `_switch_model`
            self._switch_model(want, auto=True)
        finally:
            self._syncing = False
        self._auto_model = want

    def _toggle_edit(self):
        if self.editing and not self._leave_ok():
            return
        self.editing = not self.editing
        self.btn_edit.set_text("完成编辑" if self.editing else "开始编辑")
        self.btn_save._enabled = self.editing
        if self.editing:
            self._snapshot()
        else:
            self._dirty = False
        self._refresh_steps()
        self._refresh_editor()

    def _save_sequence(self, quiet: bool = False) -> bool:
        try:
            path = SQ.save_sequences(self.ctx, self.data, self.model)
            if not quiet:
                BUS.ok(f"[OK] 序列已保存 → {path}")
            return True
        except Exception as e:  # noqa: BLE001
            BUS.error(f"[ERR] 保存序列失败：{e}")
            return False

    # ---- 序列增删改 ----
    def _add_sequence(self):
        if self.editing:
            BUS.error("[ERR] 请先完成当前序列编辑")
            return
        name = prompt_name(self, "新增序列", "新序列名称（中文 ≤ 6 字 / 英文 ≤ 12 字符）",
                           f"序列{len(self._seqs()) + 1}", "请输入序列名称",
                           exists={str(s.get("name") or "") for s in self._seqs()})
        if not name:
            return
        self._seqs().append({"id": len(self._seqs()) + 1, "name": name, "rows": []})
        self.cur_seq = len(self._seqs()) - 1
        self.cur_step = 0
        self._save_sequence(quiet=True)
        self._refresh_all()
        self._snapshot()
        BUS.ok(f"[OK] 已新增序列「{name}」")

    def _rename_sequence(self):
        if self.editing:
            BUS.error("[ERR] 请先完成当前序列编辑")
            return
        seq = self._seq()
        old = str(seq.get("name") or "")
        others = {str(s.get("name") or "") for s in self._seqs()} - {old}
        name = prompt_name(self, "重命名序列", "序列名称（中文 ≤ 6 字 / 英文 ≤ 12 字符）",
                           old, "请输入序列名称", exists=others)
        if not name or name == old:
            return
        seq["name"] = name
        self._save_sequence(quiet=True)
        self._refresh_seq_combo()
        BUS.ok(f"[OK] 已重命名序列「{old}」→「{name}」")

    def _delete_sequence(self):
        if self.editing:
            BUS.error("[ERR] 请先完成当前序列编辑")
            return
        if len(self._seqs()) <= 1:
            BUS.warn("[WARN] 至少保留一个序列")
            return
        removed = self._seqs().pop(self.cur_seq)
        self.cur_seq = min(self.cur_seq, len(self._seqs()) - 1)
        self.cur_step = 0
        self._save_sequence(quiet=True)
        self._refresh_all()
        self._snapshot()
        BUS.ok(f"[OK] 已删除序列：{removed.get('name')}")

    def _move_step(self, delta: int):
        if not self.editing:
            BUS.warn("[WARN] 先点「开始编辑」")
            return
        if not self._leave_ok():
            return
        steps = self._steps()
        i = self.cur_step
        j = i + delta
        if i < 0 or j < 0 or j >= len(steps):
            return
        steps[i], steps[j] = steps[j], steps[i]
        self.cur_step = j
        self._save_sequence(quiet=True)
        self._refresh_steps()
        self._snapshot()
        self._refresh_editor()

    def _add_step(self):
        if not self.editing:
            BUS.warn("[WARN] 先点「开始编辑」再新增步骤")
            return
        if not self._leave_ok():
            return
        # 新步骤沿用当前步骤的类型，少点一次页签
        cur = self._step()
        kind = (cur or {}).get("kind", SQ.KIND_MOVEJ)
        step = SQ.new_step(f"步骤 {len(self._steps()) + 1}", kind)
        steps = self._steps()
        steps.insert(self.cur_step + 1, step)
        self.cur_step = min(self.cur_step + 1, len(steps) - 1)
        self._save_sequence(quiet=True)
        self._refresh_steps()
        self._snapshot()
        self._refresh_editor()
        self.ed_name.setFocus()
        self.ed_name.selectAll()

    def _delete_step(self):
        if not self.editing:
            BUS.warn("[WARN] 先点「开始编辑」")
            return
        steps = self._steps()
        if not steps:
            return
        if not self._leave_ok():
            return
        removed = steps.pop(self.cur_step)
        self.cur_step = min(self.cur_step, max(0, len(steps) - 1))
        self._save_sequence(quiet=True)
        self._refresh_steps()
        self._snapshot()
        self._refresh_editor()
        BUS.ok(f"[OK] 已删除步骤：{removed.get('name')}")

    # ---- 编辑器 ----
    def _on_name_edit(self, text: str):
        """名称边打边同步到步骤（内存），点「保存此步」才落盘。"""
        step = self._step()
        if step is None or not self.editing:
            return
        step["name"] = str(text)
        if self.cur_step < len(self._rows):
            self._rows[self.cur_step].name.setText(str(text) or "未命名步骤")
        self._set_name_error(not str(text).strip())
        self._mark_dirty()

    def _on_kind(self, idx: int):
        step = self._step()
        if step is None or not self.editing:
            return
        step["kind"] = SQ.KIND_GESTURE if idx else SQ.KIND_MOVEJ
        if idx:
            step.setdefault("hand", "dual")
            step.setdefault("pose", None)
        else:
            step.setdefault("part", "左臂")
            step.setdefault("pose", None)
        self._refresh_editor()
        self._refresh_steps()
        self._mark_dirty()

    def _on_part(self):
        step = self._step()
        if step is None or not self.editing:
            return
        part = _part_of(self.sel_part.currentText())
        step["part"] = part
        # 腰部/升降/全身回位用低速档，避免踩限位看门狗（原版 2026-11-23 现场教训）
        if part in ("腰部", "升降"):
            step["v"], step["acc"] = 0.5, 1.0
        else:
            step["v"], step["acc"] = 1.0, 5.0
        self.ed_v.setText(str(step["v"]))
        self.ed_acc.setText(str(step["acc"]))
        self._mark_dirty()

    def _on_hand(self):
        step = self._step()
        if step is None or not self.editing:
            return
        step["hand"] = HAND_TEXT.get(self.sel_hand.currentText(), "dual")
        self._mark_dirty()

    def _on_pose_edit(self):
        step = self._step()
        if step is None or not self.editing:
            return
        box = self.box_finger if step.get("kind") == SQ.KIND_GESTURE else self.box_pose
        if box.signalsBlocked():
            return
        vals = box.values()
        step["pose"] = vals or None
        self._mark_dirty()

    def _on_num(self, key: str, text: str):
        step = self._step()
        if step is None or not self.editing:
            return
        try:
            step[key] = float(text) if key in ("v", "acc", "delay") else int(text)
        except ValueError:
            return
        self._mark_dirty()

    def _read_pose(self):
        step = self._step()
        if self.jc is None or step is None:
            return
        self.jc.transport = getattr(self.svc, "transport", "ros")
        if step.get("kind") == SQ.KIND_GESTURE:
            self.jc.read_finger(SQ.HAND_LABELS.get(step.get("hand"), "双手"))
        else:
            self.jc.read_movej(step.get("part") or "左臂", model=self.model)

    def _fill_pose(self, values, finger: bool = False):
        step = self._step()
        box = self.box_finger if finger else self.box_pose
        box.blockSignals(True)
        box.set_values(values, per_line=4 if finger else 5)
        box.blockSignals(False)
        if step is not None and self.editing:
            step["pose"] = list(values)
            self._mark_dirty()

    def _on_read_done(self, kind: str, ok: bool, msg: str):
        if kind in ("read_movej", "read_finger") and ok and self.jc is not None:
            BUS.ok("[OK] 已回填目标数组")

    # ---- 执行 ----
    def _cycle_loop(self):
        self._loop = {1: 2, 2: 5, 5: 1}.get(self._loop, 1)
        self.row_loop[1].setText("关闭" if self._loop <= 1 else f"{self._loop} 遍")

    def _run(self):
        if self.svc is None:
            return
        self.svc.transport = self._transport()
        self.svc.run(self._steps(), loop=self._loop)
        self._refresh_run()

    def _try_step(self):
        if self.svc is None:
            return
        step = self._step()
        if step is None:
            return
        self.svc.transport = self._transport()

        def work():
            try:
                self.svc.log.emit("INFO", f"[REQ] 试运行：{step.get('name')}")
                ok = self.svc.run_step(step)
                self.svc.log.emit("OK" if ok else "WARN",
                                  "[OK] 试运行完成" if ok else "[WARN] 该步骤未配置目标，已跳过")
            except Exception as e:  # noqa: BLE001
                self.svc.log.emit("ERR", f"[ERR] 试运行失败：{e}")

        import threading
        threading.Thread(target=work, daemon=True).start()

    def _toggle_pause(self):
        if self.svc is None:
            return
        self._paused = not getattr(self, "_paused", False)
        if self._paused:
            self.svc.pause()
            self.btn_pause.set_text("继续")
        else:
            self.svc.resume()
            self.btn_pause.set_text("暂停")

    def _stop(self):
        if self.svc is not None:
            self.svc.stop()

    # ---- 控制Plot ----
    def _transport(self) -> str:
        """有 ROSBridge 走 ROS，只有 SSH(小脑) 时退回 SSH（否则执行会直接报未连接）。"""
        try:
            if self.ctx.ros_ok():
                return "ros"
            if self.ctx.small_ok():
                return "ssh"
        except Exception:  # noqa: BLE001
            pass
        return "ros"

    def _plot(self):
        """期望 vs 反馈：画上一轮「执行序列 / 单步调试」记录下来的曲线。"""
        svc = self.svc
        if svc is None:
            return
        seq = svc.trace("seq")
        single = svc.trace("single")
        options = []
        if seq:
            options.append("动作序列")
        if single:
            options.append("单步调试")
        if not options:
            info(self, "暂无控制轨迹",
                 "先执行一次「执行序列」或「试运行」，再回来点控制Plot。")
            return
        kind = options[0] if len(options) == 1 else pick_item(
            self, "选择数据", "要画哪一轮的控制轨迹？", options, options[0])
        if not kind:
            return
        data = seq if kind == "动作序列" else single
        names: list[str] = []
        for it in data:
            for n in list(it.get("desired") or {}) + list(it.get("actual") or {}):
                if n not in names:
                    names.append(n)
        ts = [float(it.get("t", 0.0)) for it in data]
        panels = []
        for name in names:
            d_vals = [(it.get("desired") or {}).get(name) for it in data]
            a_vals = [(it.get("actual") or {}).get(name) for it in data]
            curves = []
            if any(v is not None for v in d_vals):
                curves.append(("期望", ts, d_vals))
            if any(v is not None for v in a_vals):
                curves.append(("反馈", ts, a_vals))
            if curves:
                panels.append((name, name, curves))
        if not panels:
            info(self, "无可绘制曲线", "这一轮轨迹里没有关节字段。")
            return
        try:
            from curve_plot import plot_panels
        except Exception as e:  # noqa: BLE001
            info(self, "绘图不可用", f"绘图组件加载失败：{e}")
            return
        win = plot_panels(self, f"控制Plot - {kind}", panels)
        if win is None:
            info(self, "绘图不可用", "无法创建曲线窗口。")
            return
        svc.log.emit("OK", f"[OK] 已绘制控制轨迹：{kind}（{len(panels)} 个关节）")

    # ---- 预设 / 导入导出 ----
    def _load_presets(self):
        try:
            presets = JC.load_finger_presets()
        except Exception:  # noqa: BLE001
            presets = []
        self.sel_preset.blockSignals(True)
        self.sel_preset.clear()
        for name, values in presets:
            self.sel_preset.addItem(name, values)
        self.sel_preset.blockSignals(False)

    def _apply_preset(self):
        idx = self.sel_preset.currentIndex()
        if idx < 0:
            return
        vals = self.sel_preset.itemData(idx)
        if vals:
            self._fill_pose(vals, True)

    def _load_from_file(self):
        if not self._leave_ok():
            return
        path, _ = QFileDialog.getOpenFileName(self, "加载序列", "",
                                              "JSON Files (*.json)")
        if not path:
            return
        try:
            import json
            with open(path, "r", encoding="utf-8") as fh:
                payload = json.load(fh) or {}
            seqs = payload.get("sequences") or []
            if not seqs:
                raise ValueError("文件里没有序列")
            name = str(seqs[0].get("name") or os.path.basename(path))
            rows = [r for r in (seqs[0].get("rows") or [])]
            steps = []
            for row in rows:
                steps.append(row if row.get("kind") in (SQ.KIND_MOVEJ, SQ.KIND_GESTURE)
                             else SQ._legacy_to_step(row))
            self._seqs().append({"id": len(self._seqs()) + 1, "name": name, "rows": steps})
            self.cur_seq = len(self._seqs()) - 1
            self.cur_step = 0
            self._save_sequence(quiet=True)
            self._refresh_all()
            self._snapshot()
            BUS.ok(f"[OK] 已加载序列：{name}（{len(steps)} 步）")
        except Exception as e:  # noqa: BLE001
            BUS.error(f"[ERR] 加载序列失败：{e}")

    def _export(self, kind: str):
        seq = self._seq()
        steps = self._steps()
        if not steps:
            BUS.warn("[WARN] 当前序列为空")
            return
        name = str(seq.get("name") or "sequence")
        ext = {"json": ("JSON Files (*.json)", ".json"),
               "yaml": ("YAML Files (*.yaml *.yml)", ".yaml"),
               "py": ("Python Files (*.py)", ".py")}[kind]
        path, _ = QFileDialog.getSaveFileName(self, f"导出 {kind.upper()}",
                                              f"{name}{ext[1]}", ext[0])
        if not path:
            return
        try:
            if kind == "json":
                SQ.export_json(path, name, steps, self.model)
            elif kind == "yaml":
                SQ.export_yaml(path, steps, self.model)
            else:
                SQ.export_python(path, steps)
            BUS.ok(f"[OK] 已导出 {kind.upper()}：{path}")
        except Exception as e:  # noqa: BLE001
            BUS.error(f"[ERR] 导出失败：{e}")

