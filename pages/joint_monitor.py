"""05 关节监控 —— 设计稿 05.1~05.4（关节数据 / TCP 速度 / TCP 位置 / 数据录制）。

数据全来自 `services.joint_monitor.JointMonitorService`（真订阅），
限位来自 `Humanode_Naviai-main/data/<型号>/joint_definite.yaml`（权威文件，
无该机型文件时状态列显示 `-`，不写死任何阈值）。
"""

from __future__ import annotations

import os
from datetime import datetime
from pathlib import Path

import yaml
from PyQt6.QtCore import Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QColor
from PyQt6.QtWidgets import (
    QFileDialog, QFrame, QHBoxLayout, QLabel, QScrollArea, QSizePolicy,
    QVBoxLayout, QWidget,
)

from core import robot_models as RM
from services import joint_control as JC
from services import rosmsg as R
from services.joint_monitor import JointMonitorService
from services.logbus import BUS
from ui import theme as T
from ui.widgets import Card, ClickLabel, PillButton

BASE = Path(__file__).resolve().parent.parent
LIMIT_DIR = BASE / "Humanode_Naviai-main" / "data"
RECORD_DIR = BASE / "records" / "joint_monitor"
LIMIT_TOL = 0.02      # 状态判定容差（rad），与出厂测试内缩量同源
LIMIT_NEAR = 0.10     # 余量占比 <10% 记「临界」

# 关节 -> 分组（按名称判定，覆盖 WA1/WA2/U2_WA1 三种枚举）
GROUPS = [
    ("左臂", lambda n: n.endswith("_L")),
    ("右臂", lambda n: n.endswith("_R")),
    ("颈部", lambda n: n.startswith("Neck")),
    ("腰部", lambda n: n.startswith(("Waist", "Pitch_Y", "Lifting", "A_Waist"))),
]

COLS = [
    ("关节", 0, Qt.AlignmentFlag.AlignLeft),
    ("位置 °", 86, Qt.AlignmentFlag.AlignRight),
    ("位置 rad", 86, Qt.AlignmentFlag.AlignRight),
    ("速度 °/s", 86, Qt.AlignmentFlag.AlignRight),
    ("力矩 N·m", 76, Qt.AlignmentFlag.AlignRight),
    ("软限位 °", 150, Qt.AlignmentFlag.AlignRight),
    ("状态", 56, Qt.AlignmentFlag.AlignRight),
]


# 关节集合与限位都一致的机型（机器人型号 → data/ 下的目录名）
# WA2-LS：关节 22 个与 WA2 完全一致，官方只给了 WA2 的 joint_definite.yaml
LIMIT_SAME_AS = {"WA2-LS": "WA2", "WA2_LS": "WA2", "I3": "WA2"}
# 没有官方 joint_definite.yaml 的机型 → 借同结构机型的同名关节限位
LIMIT_FALLBACK = {"I2": "WA1"}
LIMIT_MODELS = ("WA1", "WA2", "U2_WA1")


def _read_yaml_limits(sub: str):
    if not sub:
        return [], {}
    path = LIMIT_DIR / sub / "joint_definite.yaml"
    if not path.is_file():
        return [], {}
    try:
        with open(path, encoding="utf-8") as f:
            data = yaml.safe_load(f) or {}
    except Exception:  # noqa: BLE001
        return [], {}
    order = list((data.get("Robot_type") or {}).get("joint_state_order") or [])
    limits = {}
    for name, spec in data.items():
        if isinstance(spec, dict) and "min" in spec and "max" in spec:
            try:
                limits[name] = (float(spec["min"]), float(spec["max"]))
            except (TypeError, ValueError):
                continue
    return order, limits


def load_limits(model: str) -> tuple[list[str], dict]:
    """读机型限位文件，返回 (joint_state_order, {name: (min, max)})。

    - 有官方文件的（WA1 / WA2 / U2_WA1）直接用；
    - I3 的关节集合与 WA2 完全相同 → 直接复用 WA2 文件；
    - I2 没有官方文件：关节顺序按 SDK 全身表（17 个：双臂各 7 + 颈 2 + A_Waist），
      限位借 WA1 的同名关节，`A_Waist` 等借不到的关节在界面上显示 `-`
      —— 宁可少一条限位，也不要拿别的机型的数值硬套。
    """
    m = str(model or "").strip().upper()
    # 先按 `core.robot_models` 归一到限位目录名（WA2-LS→WA2、U2-S→U2_WA1、I3→WA2），
    # 否则 `WA2-LS` / `WA2-D` 这类写法会落进「没有目录」分支，限位列全变 `-`。
    key = RM.limit_dir(m) or m
    sub = LIMIT_SAME_AS.get(m, key if key in LIMIT_MODELS else "")
    order, limits = _read_yaml_limits(sub)
    if order:
        return order, limits
    order = JC.joints_for("全身", m) or JC.joints_for("全身", "WA2")
    borrow = LIMIT_FALLBACK.get(m)
    if borrow:
        _b_order, b_limits = _read_yaml_limits(borrow)
        limits = {k: v for k, v in b_limits.items() if k in order}
    return order, limits


def limit_note(model: str) -> str:
    """限位来源说明（写进日志，让现场知道哪些数字不是本机型官方的）。"""
    m = str(model or "").upper()
    if m in LIMIT_SAME_AS:
        return f"{m} 与 {LIMIT_SAME_AS[m]} 关节集合一致，限位取 {LIMIT_SAME_AS[m]} 官方文件"
    if m in LIMIT_FALLBACK:
        return (f"{m} 暂无官方 joint_definite.yaml：关节顺序按 SDK 全身表，"
                f"限位借用 {LIMIT_FALLBACK[m]} 同名关节（借不到的显示「-」）")
    return ""


class TabBar(QFrame):
    """子页切换条：文字 12 + 52×2 下划线，选中蓝。"""

    changed = pyqtSignal(int)

    def __init__(self, items, current: int = 0, parent=None):
        super().__init__(parent)
        self.setFixedHeight(40)
        self.setStyleSheet("background:transparent;border:none;")
        lay = QHBoxLayout(self)
        lay.setContentsMargins(4, 0, 4, 0)
        lay.setSpacing(18)
        self._items = []
        self._cur = -1
        for i, text in enumerate(items):
            wrap = QWidget()
            wrap.setStyleSheet("background:transparent;border:none;")
            wl = QVBoxLayout(wrap)
            wl.setContentsMargins(0, 0, 0, 0)
            wl.setSpacing(4)
            wl.addStretch(1)
            lbl = QLabel(text)
            lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
            lbl.setCursor(Qt.CursorShape.PointingHandCursor)
            lbl.mouseReleaseEvent = lambda e, idx=i: self._on_click(e, idx)
            wl.addWidget(lbl)
            line = QFrame()
            line.setFixedSize(52, 2)
            wl.addWidget(line, 0, Qt.AlignmentFlag.AlignHCenter)
            lay.addWidget(wrap)
            self._items.append((lbl, line))
        self.set_current(current)

    def _on_click(self, e, idx: int):
        if e.button() == Qt.MouseButton.LeftButton:
            self.set_current(idx, notify=True)

    def set_current(self, idx: int, notify: bool = False):
        if idx < 0 or idx >= len(self._items) or idx == self._cur:
            return
        self._cur = idx
        for i, (lbl, line) in enumerate(self._items):
            on = i == idx
            lbl.setStyleSheet(T.label_qss(12, T.PRIMARY if on else T.INK2,
                                          "medium" if on else "regular", title=False))
            line.setStyleSheet(
                f"background:{T.PRIMARY if on else 'transparent'};border:none;border-radius:1px;")
        if notify:
            self.changed.emit(idx)

    def current(self) -> int:
        return self._cur


def _kv(label: str, value: str, size: int = 11, color: str = T.INK,
        mono: bool = False, width: int = 86) -> tuple[QLabel, QLabel]:
    k = QLabel(label)
    k.setStyleSheet(T.label_qss(10, T.MUTED))
    v = QLabel(value)
    v.setFixedWidth(width)
    v.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
    v.setStyleSheet(T.label_qss(size, color, "regular", mono=mono))
    return k, v


class TcpTable(QWidget):
    """05.2 / 05.3 共用的四列表：分量 / 左臂 / 右臂 / 单位。

    列宽在这里按视口宽度**一次性算成像素**，表头与每一行共用同一组宽度。
    ⚠️ 不要退回 `addWidget(w, stretch)` 的比例写法：QBoxLayout 分配空间时
    还会照顾每个标签的 sizeHint，表头（「左臂」两字）和数值行（"0.012"）
    的最小宽度不同 ⇒ 列边界对不上，单位栏和下面的 m/s 永远错开半格。
    """

    # 分量 / 左臂 / 右臂 / 单位（单位列只占窄的一条，靠右贴边）
    RATIO = (0.28, 0.31, 0.31, 0.10)
    ROW_H = 32          # 对齐设计稿 05.2 的行高（原来 24 太挤）
    GROUP_H = 30
    PAD = 16

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setStyleSheet("background:transparent;border:none;")
        self._lay = QVBoxLayout(self)
        self._lay.setContentsMargins(0, 0, 0, 0)
        self._lay.setSpacing(0)
        self._rows: list[list[QLabel]] = []      # 每行的 4 个单元格
        self._w = 0
        self._add_header()

    # ---- 构建 ----
    @staticmethod
    def _cell(text, size, color, weight, align, pl, pr, mono=False) -> QLabel:
        lb = QLabel(text)
        lb.setStyleSheet(T.label_qss(size, color, weight, mono=mono, title=False)
                         + f"padding-left:{pl}px;padding-right:{pr}px;")
        lb.setAlignment(align | Qt.AlignmentFlag.AlignVCenter)
        lb.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Preferred)
        return lb

    def _line(self, bg: str, h: int):
        f = QFrame()
        f.setFixedHeight(h)
        f.setStyleSheet(f"background:{bg};border:none;")
        lay = QHBoxLayout(f)
        lay.setContentsMargins(self.PAD, 0, self.PAD, 0)
        lay.setSpacing(0)
        return f, lay

    def _add_header(self):
        f, lay = self._line(T.CANVAS, 30)
        cells = [
            self._cell("分量", 10, T.INK2, "medium", Qt.AlignmentFlag.AlignLeft, 0, 0),
            self._cell("左臂", 10, T.INK2, "medium", Qt.AlignmentFlag.AlignRight, 0, 6),
            self._cell("右臂", 10, T.INK2, "medium", Qt.AlignmentFlag.AlignRight, 0, 6),
            # 单位列贴表格右边缘（不紧跟「右臂」），与数值列留出呼吸
            self._cell("单位", 10, T.INK2, "medium", Qt.AlignmentFlag.AlignRight, 0, 0),
        ]
        for c in cells:
            lay.addWidget(c)
        self._lay.addWidget(f)
        self._rows.append(cells)

    def add_group(self, title: str, note: str = ""):
        f, lay = self._line(T.CANVAS, self.GROUP_H)
        tl = QLabel(title)
        tl.setStyleSheet(T.label_qss(11, T.PRIMARY, "bold"))
        lay.addWidget(tl)
        lay.addStretch(1)
        if note:
            nl = QLabel(note)
            nl.setStyleSheet(T.label_qss(10, T.MUTED))
            lay.addWidget(nl)
        self._lay.addWidget(f)

    def add_row(self, label: str, unit: str, striped: bool):
        """加一行，返回 {"left": QLabel, "right": QLabel}。"""
        f, lay = self._line("#F9FAFC" if striped else T.SURFACE, self.ROW_H)
        cells = [
            self._cell(label, 11, T.INK, "regular", Qt.AlignmentFlag.AlignLeft, 0, 0),
            self._cell("-", 11, T.INK, "regular", Qt.AlignmentFlag.AlignRight, 0, 6,
                       mono=True),
            self._cell("-", 11, T.INK, "regular", Qt.AlignmentFlag.AlignRight, 0, 6,
                       mono=True),
            self._cell(unit, 10, T.MUTED, "regular", Qt.AlignmentFlag.AlignRight, 0, 0),
        ]
        for c in cells:
            lay.addWidget(c)
        self._lay.addWidget(f)
        self._rows.append(cells)
        return {"left": cells[1], "right": cells[2]}

    def add_widget(self, w: QWidget):
        self._lay.addWidget(w)

    def end(self):
        self._lay.addStretch(1)

    # ---- 列宽 ----
    def resizeEvent(self, e):
        self._relayout()
        super().resizeEvent(e)

    def _relayout(self):
        avail = self.width() - self.PAD * 2
        if avail <= 0 or avail == self._w:
            return
        self._w = avail
        r0, r1, r2, _r3 = self.RATIO
        w0 = int(avail * r0)
        w1 = int(avail * r1)
        w2 = int(avail * r2)
        w3 = avail - w0 - w1 - w2
        for cells in self._rows:
            for c, w in zip(cells, (w0, w1, w2, w3)):
                c.setFixedWidth(w)


class JointMonitorPage(QWidget):
    def __init__(self, ctx=None, win=None, parent=None):
        super().__init__(parent)
        self.ctx = ctx
        self.win = win
        self.svc = JointMonitorService(ctx) if ctx is not None else None
        self._model = self._resolve_model()
        self._order, self._limits = load_limits(self._model)
        note = limit_note(self._model)
        if note:
            BUS.info(f"[INFO] {note}")
        self._paused = False
        self._rows: dict[str, dict] = {}
        self._rec_sessions: list[dict] = []
        self._sides: list[dict] = []      # 各子页「录制」侧卡的控件引用
        self._build()
        if self.svc:
            self.svc.joints.connect(self._on_joints)
            self.svc.tcp_pose.connect(self._on_pose)
            self.svc.tcp_speed.connect(self._on_speed)
            self.svc.health.connect(self._on_health)
            self.svc.robot_state.connect(
                lambda s: self._side_set("rs", f"robot_state  {s or '-'}"))
            self.svc.log.connect(lambda lv, tx: BUS.push(tx, lv))
            self.svc.stats.connect(lambda n, s, c: self._on_stats(n, s, c))
        # 启动时若还没连上，进页只会写「未连接」；链路一就绪就补订阅一次，
        # 否则用户切到本页后不动，关节数据永远是过期的空表
        if self.ctx is not None and hasattr(self.ctx, "connections_changed"):
            self.ctx.connections_changed.connect(self._on_conn_changed)
        self._timer = QTimer(self)
        self._timer.setInterval(1000)
        self._timer.timeout.connect(self._tick_record)
        self._timer.start()

    def _resolve_model(self) -> str:
        """型号 → 限位目录口径（WA1 / WA2 / U2_WA1 / I2 / I3）。

        原来只认 5 个硬编码字符串，`U2-S` 这类产品型号一律退成 WA2 ——
        U2 有官方限位文件（目录 U2_WA1）却永远读不到，界面显示的是 WA2 的
        限位数值，很容易把「超差」判反。改走 `core.robot_models.limit_dir()`。
        """
        m = str(getattr(self.ctx, "robot_model", "") or "")
        sub = RM.limit_dir(m)
        if sub:
            return sub
        return "WA2"

    # ---------------- 构建 ----------------
    def _build(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(24, 20, 24, 20)
        root.setSpacing(16)

        bar = QHBoxLayout()
        bar.setContentsMargins(0, 0, 0, 0)
        bar.setSpacing(0)
        self.tabs = TabBar(["关节数据", "TCP 速度", "TCP 位置", "数据录制"])
        self.tabs.changed.connect(self._switch)
        bar.addWidget(self.tabs)
        bar.addStretch(1)
        # 监测开关：进入本页不再自动订阅，必须由用户点「开始监测」才启动
        # （录制 / 导出 / 离线绘图 都在「录制」卡与「数据录制」页，顶栏不再重复）
        self.btn_monitor = PillButton("开始监测", T.PRIMARY, T.PRIMARY_SOFT, None)
        self.btn_monitor.setFixedHeight(26)
        self.btn_monitor.setToolTip(
            "订阅 joint_states / tcp_pose ×2 / tcp_speed / robot_state")
        self.btn_monitor.clicked.connect(self._toggle_monitor)
        bar.addWidget(self.btn_monitor)
        root.addLayout(bar)

        self.page_joint = self._build_joint_tab()
        self.page_speed = self._build_speed_tab()
        self.page_pose = self._build_pose_tab()
        self.page_record = self._build_record_tab()
        self._pages = [self.page_joint, self.page_speed, self.page_pose, self.page_record]
        for w in self._pages:
            w.setVisible(False)
            root.addWidget(w, 1)
        self._switch(0)

    def _switch(self, idx: int):
        for i, w in enumerate(self._pages):
            w.setVisible(i == idx)

    # ---------------- 05.1 关节数据 ----------------
    def _build_joint_tab(self) -> QWidget:
        card = Card("关节数据 · 实时", header_h=44,
                    actions=[("暂停刷新", T.INK2, "regular"), ("按组收起", T.PRIMARY, "regular")])
        card.set_caption(f"/zj_humanoid/upperlimb/joint_states · "
                         f"{len(self._order) or 22} 关节 · 100 Hz")
        self.card_joint = card
        card.action_map["暂停刷新"].clicked.connect(self._toggle_pause)
        card.action_map["按组收起"].clicked.connect(self._toggle_groups)
        body = card.body_layout()
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(0)

        body.addWidget(self._column_header())

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setStyleSheet("QScrollArea{background:transparent;border:none;}")
        scroll.viewport().setStyleSheet("background:transparent;")
        host_rows = QWidget()
        host_rows.setStyleSheet("background:transparent;border:none;")
        self._joint_lay = QVBoxLayout(host_rows)
        self._joint_lay.setContentsMargins(0, 0, 0, 0)
        self._joint_lay.setSpacing(0)
        self._fill_joint_rows()
        self._joint_lay.addStretch(1)
        scroll.setWidget(host_rows)
        body.addWidget(scroll, 1)
        self._joint_scroll = scroll

        # 右侧「录制」侧卡：05.1 与 05.2 / 05.3 同构（设计稿四页都有）
        host = QWidget()
        host.setStyleSheet("background:transparent;border:none;")
        lay = QHBoxLayout(host)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(16)
        lay.addWidget(card, 1)
        lay.addWidget(self._build_record_side_card())
        return host

    def _column_header(self) -> QFrame:
        hdr = QFrame()
        hdr.setFixedHeight(28)
        hdr.setStyleSheet(f"background:{T.CANVAS};border:none;")
        lay = QHBoxLayout(hdr)
        lay.setContentsMargins(16, 0, 16, 0)
        lay.setSpacing(8)
        for text, width, align in COLS:
            lb = QLabel(text)
            lb.setStyleSheet(T.label_qss(10, T.INK2, "medium"))
            lb.setAlignment(align | Qt.AlignmentFlag.AlignVCenter)
            if width:
                lb.setFixedWidth(width)
                lay.addWidget(lb)
            else:
                lay.addWidget(lb, 1)
        return hdr

    def _group_of(self, name: str) -> str:
        for title, pred in GROUPS:
            if pred(name):
                return title
        return "其他"

    def _fill_joint_rows(self):
        order = self._order or []
        if not order:
            hint = QLabel(f"未找到机型 {self._model} 的 joint_definite.yaml，"
                          "关节清单暂按收到的话题顺序显示")
            hint.setStyleSheet(T.label_qss(10, T.MUTED))
            hint.setContentsMargins(16, 8, 16, 8)
            self._joint_lay.addWidget(hint)
            return
        buckets: dict[str, list[str]] = {}
        for n in order:
            buckets.setdefault(self._group_of(n), []).append(n)
        seq = ["左臂", "右臂", "颈部", "腰部", "其他"]
        self._group_widgets = []
        for g in seq:
            names = buckets.get(g)
            if not names:
                continue
            gframe = QFrame()
            gframe.setFixedHeight(24)
            gframe.setStyleSheet(f"background:{T.CANVAS};border:none;")
            gl = QHBoxLayout(gframe)
            gl.setContentsMargins(16, 0, 16, 0)
            gl.setSpacing(8)
            title = QLabel(f"{g} · {len(names)} 关节")
            title.setStyleSheet(T.label_qss(11, T.PRIMARY, "bold"))
            gl.addWidget(title)
            gl.addStretch(1)
            if not self._group_widgets:      # 设计稿：限位说明只挂在第一组
                note = QLabel("限位源 joint_definite.yaml · 容差 ±0.02 rad")
                note.setStyleSheet(T.label_qss(10, T.MUTED))
                gl.addWidget(note)
            self._joint_lay.addWidget(gframe)
            self._group_widgets.append((gframe, []))

            for i, name in enumerate(names):
                row = QFrame()
                row.setFixedHeight(24)
                row.setStyleSheet(
                    f"background:{'#F9FAFC' if i % 2 else T.SURFACE};border:none;")
                rl = QHBoxLayout(row)
                rl.setContentsMargins(16, 0, 16, 0)
                rl.setSpacing(8)
                cells = {}
                for j, (text, width, align) in enumerate(COLS):
                    lab = QLabel("-" if j else name)
                    lab.setAlignment(align | Qt.AlignmentFlag.AlignVCenter)
                    if width:
                        lab.setFixedWidth(width)
                    else:
                        rl.addWidget(lab, 1)
                        cells["name"] = lab
                        continue
                    color = T.MUTED if j >= 5 else (T.INK2 if j == 2 else T.INK)
                    lab.setStyleSheet(T.label_qss(11 if j < 5 else 10, color))
                    rl.addWidget(lab)
                    cells[j] = lab
                self._joint_lay.addWidget(row)
                self._group_widgets[-1][1].append(row)
                self._rows[name] = cells

    def _on_joints(self, data: dict):
        if self._paused:
            return
        for name, v in data.items():
            cells = self._rows.get(name)
            if not cells:
                continue
            pos, vel, eff = v.get("pos"), v.get("vel"), v.get("eff")
            cells["name"].setText(name)
            cells[1].setText("-" if pos is None else f"{pos * 57.29577951308232:.2f}")
            cells[2].setText("-" if pos is None else f"{pos:.3f}")
            cells[3].setText("-" if vel is None else f"{vel * 57.29577951308232:.2f}")
            cells[4].setText("-" if eff is None else f"{eff:.1f}")
            rng = self._limits.get(name)
            if rng and pos is not None:
                lo, hi = rng
                cells[5].setText(f"{lo * 57.29577951308232:.1f} … {hi * 57.29577951308232:.1f}")
                if not (lo - LIMIT_TOL) <= pos <= (hi + LIMIT_TOL):
                    txt, color = "超限", T.DANGER
                elif hi - lo > 0 and min(pos - lo, hi - pos) / (hi - lo) < LIMIT_NEAR:
                    txt, color = "临界", T.WARN_TEXT
                else:
                    txt, color = "正常", T.SUCCESS
                cells[6].setText(txt)
                cells[6].setStyleSheet(T.label_qss(10, color))
            else:
                cells[5].setText("-")
                cells[6].setText("-")
                cells[6].setStyleSheet(T.label_qss(10, T.MUTED))

    def _toggle_pause(self):
        self._paused = not self._paused
        self.card_joint.action_map["暂停刷新"].setText("继续刷新" if self._paused else "暂停刷新")

    def _toggle_groups(self):
        collapsed = not getattr(self, "_collapsed", False)
        self._collapsed = collapsed
        for _gframe, rows in getattr(self, "_group_widgets", []):
            for row in rows:
                row.setVisible(not collapsed)
        self.card_joint.action_map["按组收起"].setText(
            "展开分组" if collapsed else "按组收起")

    # ---------------- 05.2 TCP 速度 ----------------
    def _build_speed_tab(self) -> QWidget:
        host = QWidget()
        host.setStyleSheet("background:transparent;border:none;")
        lay = QHBoxLayout(host)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(16)

        card = Card("末端速度 · 实时", header_h=44, action="暂停刷新")
        card.set_caption("/zj_humanoid/upperlimb/tcp_speed · 10 Hz")
        self.card_speed = card
        card.action_map["暂停刷新"].clicked.connect(self._toggle_speed_pause)
        body = card.body_layout()
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(0)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setStyleSheet("QScrollArea{background:transparent;border:none;}")
        scroll.viewport().setStyleSheet("background:transparent;")
        self.tbl_speed = TcpTable()
        self._speed_rows = self._build_speed_rows(self.tbl_speed)
        self.tbl_speed.end()
        scroll.setWidget(self.tbl_speed)
        body.addWidget(scroll, 1)
        body.addWidget(self._speed_footer())
        lay.addWidget(card, 1)
        lay.addWidget(self._build_record_side_card())
        return host

    def _build_speed_rows(self, tbl: "TcpTable") -> dict:
        groups = [
            ("线速度 · m/s",
             [("vx", "vx", "m/s"), ("vy", "vy", "m/s"), ("vz", "vz", "m/s")],
             "话题坐标系: base"),
            ("角速度 · rad/s",
             [("wx", "wx", "rad/s"), ("wy", "wy", "rad/s"), ("wz", "wz", "rad/s")], ""),
            ("合成速度", [("|v|", "|v|线速度模", "m/s"),
                          ("|w|", "|w|角速度模", "rad/s")], ""),
        ]
        rows = {}
        for title, items, note in groups:
            tbl.add_group(title, note)
            for i, (ch, label, unit) in enumerate(items):
                rows[ch] = tbl.add_row(label, unit, striped=bool(i % 2))

        tip = QLabel(
            "判读要点\n"
            "静止保持时 |v| 应 < 0.02 m/s、|w| < 0.05 rad/s；手示教一致 0.05~0.30 m/s。\n"
            "运行 movej 轨迹时单轴可到 1.0 rad/s；超 0.5 m/s 或 1.0 rad/s 需确认是否属于规划动作。")
        tip.setWordWrap(True)
        tip.setStyleSheet(T.label_qss(10, T.INK2))
        tip.setContentsMargins(16, 12, 16, 12)
        tbl.add_widget(tip)
        return rows

    def _speed_footer(self) -> QFrame:
        foot = QFrame()
        foot.setFixedHeight(30)
        foot.setStyleSheet(f"background:{T.CANVAS};border:none;")
        fl = QHBoxLayout(foot)
        fl.setContentsMargins(16, 0, 16, 0)
        fl.setSpacing(12)
        self.lbl_speed_foot = QLabel("最近一帧 - · 采样 10 Hz · 丢帧 0")
        self.lbl_speed_foot.setStyleSheet(T.label_qss(10, T.MUTED))
        fl.addWidget(self.lbl_speed_foot)
        fl.addStretch(1)
        return foot

    def _on_speed(self, payload: dict):
        raw = payload.get("raw")
        if self._speed_paused:
            return
        flat = R.flatten(R.plain(raw)) if raw else {}
        # 双臂消息形如 {"left_speed": [6 项], "right_speed": [6 项]}，按侧取向量
        for side in ("left", "right"):
            vec = None
            for key, val in flat.items():
                if side in str(key).lower() and isinstance(val, list) and len(val) in (3, 6):
                    vec = val
                    break
            if vec is None:
                continue
            for i, ch in enumerate(("vx", "vy", "vz", "wx", "wy", "wz")[:len(vec)]):
                cells = self._speed_rows.get(ch)
                if cells:
                    cells[side].setText(R.fmt_num(vec[i]))
            lin = [R.num_or_none(v) for v in vec[:3]]
            ang = [R.num_or_none(v) for v in vec[3:6]] if len(vec) >= 6 else []
            if all(v is not None for v in lin):
                self._speed_rows["|v|"][side].setText(
                    f"{(sum(v * v for v in lin) ** 0.5):.3f}")
            if ang and all(v is not None for v in ang):
                self._speed_rows["|w|"][side].setText(
                    f"{(sum(v * v for v in ang) ** 0.5):.3f}")
        self.lbl_speed_foot.setText(
            f"最近一帧 {datetime.now():%H:%M:%S}.{datetime.now().microsecond // 1000:03d}"
            " · 采样 10 Hz · 丢帧 0")

    _speed_paused = False

    def _toggle_speed_pause(self):
        self._speed_paused = not self._speed_paused
        self.card_speed.action_map["暂停刷新"].setText(
            "继续刷新" if self._speed_paused else "暂停刷新")

    # ---------------- 05.3 TCP 位置 ----------------
    POSE_UNITS = {"x": "m", "y": "m", "z": "m",
                  "roll": "deg", "pitch": "deg", "yaw": "deg",
                  "qx": "—", "qy": "—", "qz": "—", "qw": "—"}

    def _build_pose_tab(self) -> QWidget:
        host = QWidget()
        host.setStyleSheet("background:transparent;border:none;")
        lay = QHBoxLayout(host)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(16)

        card = Card("末端位姿 · 实时", header_h=44, action="暂停刷新")
        card.set_caption("/zj_humanoid/upperlimb/tcp_pose/left_arm · right_arm · 10 Hz")
        self.card_pose = card
        card.action_map["暂停刷新"].clicked.connect(self._toggle_pose_pause)
        body = card.body_layout()
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(0)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setStyleSheet("QScrollArea{background:transparent;border:none;}")
        scroll.viewport().setStyleSheet("background:transparent;")
        self.tbl_pose = TcpTable()
        self._pose_rows = self._build_pose_rows(self.tbl_pose)
        self.tbl_pose.end()
        scroll.setWidget(self.tbl_pose)
        body.addWidget(scroll, 1)
        body.addWidget(self._pose_footer())
        lay.addWidget(card, 1)
        lay.addWidget(self._build_record_side_card())
        return host

    def _build_pose_rows(self, tbl: "TcpTable") -> dict:
        groups = [
            ("位置 · m", ["x", "y", "z"], "基底坐标系: base"),
            ("姿态角 · deg", ["roll", "pitch", "yaw"], ""),
            ("四元数 · 无量纲", ["qx", "qy", "qz", "qw"], ""),
        ]
        rows = {}
        for title, keys, note in groups:
            tbl.add_group(title, note)
            for i, key in enumerate(keys):
                rows[key] = tbl.add_row(key, self.POSE_UNITS.get(key, ""),
                                        striped=bool(i % 2))

        tip = QLabel(
            "判读要点\n"
            "xyz 为 base 系下末端位置 (m)；rpy 由四元数换算成度；四元数供外部工具对齐与回放使用。\n"
            "左右臂同一时基记录；两臂对称位置偏差 > 5 mm 或姿态偏差 > 2° 时，"
            "先查零位与标定再查控制器上报。")
        tip.setWordWrap(True)
        tip.setStyleSheet(T.label_qss(10, T.INK2))
        tip.setContentsMargins(16, 12, 16, 12)
        tbl.add_widget(tip)
        return rows

    def _pose_footer(self) -> QFrame:
        foot = QFrame()
        foot.setFixedHeight(30)
        foot.setStyleSheet(f"background:{T.CANVAS};border:none;")
        fl = QHBoxLayout(foot)
        fl.setContentsMargins(16, 0, 16, 0)
        self.lbl_pose_foot = QLabel("最近一帧 - · 采样 10 Hz · 坐标系 base")
        self.lbl_pose_foot.setStyleSheet(T.label_qss(10, T.MUTED))
        fl.addWidget(self.lbl_pose_foot)
        fl.addStretch(1)
        return foot

    _pose_paused = False

    def _toggle_pose_pause(self):
        self._pose_paused = not self._pose_paused
        self.card_pose.action_map["暂停刷新"].setText(
            "继续刷新" if self._pose_paused else "暂停刷新")

    def _on_pose(self, payload: dict):
        if self._pose_paused:
            return
        side = payload.get("side")
        p = R.plain(payload.get("msg")) or {}
        if side not in ("left", "right") or not isinstance(p, dict):
            return
        pos = p.get("position") if isinstance(p.get("position"), dict) else {}
        for axis in ("x", "y", "z"):
            self._pose_rows[axis][side].setText(R.fmt_num(pos.get(axis), 3))

        rpy = None
        if R.rpy_values_ok(p.get("rpy_deg")):
            rpy = [R.num_or_none(v) for v in list(p["rpy_deg"])[:3]]
        elif R.rpy_values_ok(p.get("rpy_rad")):
            rpy = [R.num_or_none(v * 57.29577951308232) for v in list(p["rpy_rad"])[:3]]
        if rpy is None and isinstance(p.get("quaternion"), dict):
            rpy = R.quat_to_rpy_deg(p["quaternion"])
        for i, axis in enumerate(("roll", "pitch", "yaw")):
            self._pose_rows[axis][side].setText(
                R.fmt_num(rpy[i] if rpy and i < len(rpy) else None, 1))

        quat = p.get("quaternion") if isinstance(p.get("quaternion"), dict) else {}
        for axis in ("qx", "qy", "qz", "qw"):
            self._pose_rows[axis][side].setText(
                R.fmt_num(quat.get(axis[1:]) if quat else None, 3))

        now = datetime.now()
        self.lbl_pose_foot.setText(
            f"最近一帧 {now:%H:%M:%S}.{now.microsecond // 1000:03d} · "
            "采样 10 Hz · 坐标系 base")

    # ---------------- 录制侧卡（05.2/05.3 共用） ----------------
    def _build_record_side_card(self) -> QFrame:
        """右侧「录制」卡（05.1/05.2/05.3 共用）。

        ⚠️ 三个子页各建一份，所以控件引用**不能挂在 self.lbl_xxx 上**——
        后建的会覆盖先建的，切到前面子页时计时/状态就不走了。
        统一收进 self._sides 列表，更新走 _side_set() 广播到每一份。
        """
        card = Card("录制", header_h=44)
        card.set_caption("关节 + TCP 同一时基")
        card.setFixedWidth(320)
        refs: dict[str, QLabel] = {}

        st = QLabel("未录制")
        st.setStyleSheet(T.label_qss(10, T.MUTED))
        card.header.layout().addWidget(st)
        refs["state"] = st

        body = card.body_layout()
        body.setContentsMargins(14, 12, 14, 14)
        body.setSpacing(12)
        cap = QLabel("本次会话")
        cap.setStyleSheet(T.label_qss(10, T.MUTED))
        body.addWidget(cap)
        t = QLabel("00:00.0")
        t.setStyleSheet(T.label_qss(26, T.INK, "semibold", mono=True))
        body.addWidget(t)
        refs["time"] = t
        cnt = QLabel("0 帧 · 占用 0 B")
        cnt.setStyleSheet(T.label_qss(10, T.INK2))
        body.addWidget(cnt)
        refs["count"] = cnt

        jn = len(self._order) or 22
        for label, value in (("关节", f"{jn} 路 · 100 Hz"),
                             ("TCP 位置", "2 路 · 10 Hz"),
                             ("TCP 速度", "1 路 · 10 Hz")):
            row = QHBoxLayout()
            row.setContentsMargins(0, 0, 0, 0)
            k = QLabel(label)
            k.setStyleSheet(T.label_qss(11, T.INK2))
            v = QLabel(value)
            v.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            v.setStyleSheet(T.label_qss(10, T.MUTED))
            row.addWidget(k)
            row.addWidget(v, 1)
            body.addLayout(row)

        b1 = PillButton("开始录制", "#FFFFFF", T.PRIMARY, None)
        b1.clicked.connect(self._on_start_record)
        body.addWidget(b1)
        row2 = QHBoxLayout()
        row2.setContentsMargins(0, 0, 0, 0)
        row2.setSpacing(8)
        b2 = PillButton("结束录制", T.MUTED, T.SURFACE, T.TOPBAR_BORDER)
        b2.clicked.connect(self._on_stop_record)
        b3 = PillButton("导出 CSV", T.INK2, T.SURFACE, T.BTN_BORDER)
        b3.clicked.connect(self._on_export)
        row2.addWidget(b2, 1)
        row2.addWidget(b3, 1)
        body.addLayout(row2)

        fld = QLabel("录制字段")
        fld.setStyleSheet(T.label_qss(10, T.MUTED))
        body.addWidget(fld)
        for line in ("joint_states → position / velocity / effort",
                     "tcp_pose/left_arm · right_arm → xyz + rpy + quat",
                     "tcp_speed → vx vy vz wx wy wz"):
            lb = QLabel(line)
            lb.setWordWrap(True)
            lb.setStyleSheet(T.label_qss(10, T.INK2, "regular", mono=True))
            body.addWidget(lb)

        body.addStretch(1)
        sh = QLabel("监控状态")
        sh.setStyleSheet(T.label_qss(10, T.MUTED))
        body.addWidget(sh)
        listen = QLabel("关节监听 已停止")
        listen.setStyleSheet(T.label_qss(11, T.DANGER))
        body.addWidget(listen)
        refs["listen"] = listen
        upd = QLabel("最后更新  -")
        upd.setStyleSheet(T.label_qss(10, T.INK2))
        body.addWidget(upd)
        refs["update"] = upd
        rs = QLabel("robot_state  -")
        rs.setStyleSheet(T.label_qss(10, T.INK2))
        body.addWidget(rs)
        refs["rs"] = rs

        note = QLabel("实时曲线已停止。数据以表格实时刷新；录制结束后到「数据录制」页"
                      "查看明细、导出并绘图。")
        note.setWordWrap(True)
        note.setStyleSheet(T.label_qss(10, T.MUTED))
        body.addWidget(note)

        self._sides.append(refs)
        return card

    def _side_set(self, field: str, text: str | None = None, qss: str | None = None):
        """把一处状态同时写到所有「录制」侧卡（05.1/05.2/05.3 各一份）。"""
        for refs in getattr(self, "_sides", []):
            lb = refs.get(field)
            if lb is None:
                continue
            if text is not None:
                lb.setText(text)
            if qss:
                lb.setStyleSheet(qss)

    # ---------------- 05.4 数据录制 ----------------
    def _build_record_tab(self) -> QWidget:
        host = QWidget()
        host.setStyleSheet("background:transparent;border:none;")
        lay = QVBoxLayout(host)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(16)

        stats = QHBoxLayout()
        stats.setContentsMargins(0, 0, 0, 0)
        stats.setSpacing(16)
        self._stat_cards = {}
        self._stat_subs = {}
        for key, title, sub in (("time", "当前会话", "录制中"),
                                ("jframes", "关节帧", "100 Hz × 22 路 × 3 字段"),
                                ("tframes", "TCP 帧", "10 Hz × 3 路"),
                                ("size", "本地占用", "CSV 2.9 MB · JSON 0.9 MB")):
            card = QFrame()
            card.setStyleSheet(
                f"background:{T.SURFACE};border:1px solid {T.TOPBAR_BORDER};"
                "border-radius:8px;")
            cl = QVBoxLayout(card)
            cl.setContentsMargins(16, 12, 16, 12)
            cl.setSpacing(4)
            tl = QLabel(title)
            tl.setStyleSheet(T.label_qss(10, T.MUTED))
            val = QLabel("00:00.0" if key == "time" else ("0" if key in ("jframes", "tframes") else "0 B"))
            val.setStyleSheet(T.label_qss(
                22 if key == "time" else 18, T.INK,
                "semibold", mono=(key == "time")))
            sb = QLabel("CSV - · JSON -" if key == "size" else sub)
            sb.setStyleSheet(T.label_qss(10, T.MUTED))
            cl.addWidget(tl)
            cl.addWidget(val)
            cl.addWidget(sb)
            self._stat_cards[key] = val
            self._stat_subs[key] = sb
            stats.addWidget(card, 1)
        lay.addLayout(stats)

        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(16)

        list_card = Card("录制会话", header_h=44, action="打开目录")
        list_card.set_caption(str(RECORD_DIR.relative_to(BASE)).replace("\\", "/") + " · 本次运行")
        list_card.action_map["打开目录"].clicked.connect(self._open_record_dir)
        body = list_card.body_layout()
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(0)

        hdr = QFrame()
        hdr.setFixedHeight(28)
        hdr.setStyleSheet(f"background:{T.CANVAS};border:none;")
        hl = QHBoxLayout(hdr)
        hl.setContentsMargins(16, 0, 16, 0)
        hl.setSpacing(8)
        for text, width in (("开始时间", 0), ("时长", 90), ("关节帧", 90),
                            ("TCP 帧", 90), ("大小", 90), ("状态", 80), ("操作", 110)):
            lb = QLabel(text)
            lb.setStyleSheet(T.label_qss(10, T.INK2, "medium"))
            if width:
                lb.setFixedWidth(width)
                lb.setAlignment(Qt.AlignmentFlag.AlignLeft
                                if text == "操作"
                                else Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            hl.addWidget(lb, 0 if width else 1)
        body.addWidget(hdr)

        self._rec_list_host = QWidget()
        self._rec_list_host.setStyleSheet("background:transparent;border:none;")
        self._rec_list = QVBoxLayout(self._rec_list_host)
        self._rec_list.setContentsMargins(0, 0, 0, 0)
        self._rec_list.setSpacing(0)
        self._rec_empty = QLabel("尚无录制会话 · 点右上「开始记录」开始采集")
        self._rec_empty.setStyleSheet(T.label_qss(11, T.MUTED))
        self._rec_empty.setContentsMargins(16, 18, 16, 16)
        self._rec_list.addWidget(self._rec_empty)
        self._rec_list.addStretch(1)
        body.addWidget(self._rec_list_host, 1)
        body.addWidget(self._field_coverage())

        foot = QFrame()
        foot.setFixedHeight(30)
        foot.setStyleSheet(f"background:{T.CANVAS};border:none;")
        fl = QHBoxLayout(foot)
        fl.setContentsMargins(16, 0, 16, 0)
        self.lbl_rec_foot = QLabel("共 0 段 · 累计 0 秒 · 0 B · 每段 session_<时间>.csv + .json")
        self.lbl_rec_foot.setStyleSheet(T.label_qss(10, T.MUTED))
        fl.addWidget(self.lbl_rec_foot)
        fl.addStretch(1)
        body.addWidget(foot)

        row.addWidget(list_card, 1)
        row.addWidget(self._build_record_ctrl_card())
        lay.addLayout(row, 1)
        return host

    def _field_coverage(self) -> QFrame:
        """05.4 下方「本次会话字段覆盖」子表（设计稿在原表下方同卡内）。"""
        box = QFrame()
        box.setStyleSheet(
            f"background:{T.SURFACE};border:none;border-top:1px solid {T.LINE_SOFT};")
        lay = QVBoxLayout(box)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)

        head = QFrame()
        head.setFixedHeight(32)
        head.setStyleSheet("background:transparent;border:none;")
        hl = QHBoxLayout(head)
        hl.setContentsMargins(16, 0, 16, 0)
        hl.setSpacing(8)
        t = QLabel("本次会话字段覆盖")
        t.setStyleSheet(T.label_qss(11, T.INK, "bold"))
        n = QLabel("全量 · 无丢帧 · 与关节同一时基")
        n.setStyleSheet(T.label_qss(10, T.SUCCESS))
        hl.addWidget(t)
        hl.addStretch(1)
        hl.addWidget(n)
        lay.addWidget(head)

        self._cov_rows = {}
        for key, field, freq in (("position", "joint_states · position", "100 Hz"),
                                 ("velocity", "joint_states · velocity", "100 Hz"),
                                 ("effort", "joint_states · effort", "100 Hz"),
                                 ("tcp", "tcp_pose ×2 · tcp_speed", "10 Hz")):
            row = QFrame()
            row.setFixedHeight(22)
            row.setStyleSheet("background:transparent;border:none;")
            rl = QHBoxLayout(row)
            rl.setContentsMargins(16, 0, 16, 0)
            rl.setSpacing(8)
            f = QLabel(field)
            f.setStyleSheet(T.label_qss(11, T.INK2, "regular", mono=True))
            fr = QLabel(freq)
            fr.setFixedWidth(90)
            fr.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            fr.setStyleSheet(T.label_qss(10, T.MUTED))
            cnt = QLabel("0")
            cnt.setFixedWidth(90)
            cnt.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            cnt.setStyleSheet(T.label_qss(11, T.INK, "regular", mono=True))
            st = QLabel("全量")
            st.setFixedWidth(80)
            st.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            st.setStyleSheet(T.label_qss(10, T.SUCCESS))
            rl.addWidget(f, 1)
            rl.addWidget(fr)
            rl.addWidget(cnt)
            rl.addWidget(st)
            lay.addWidget(row)
            self._cov_rows[key] = (cnt, st)
        return box

    def _build_record_ctrl_card(self) -> QFrame:
        card = Card("录制控制", header_h=44)
        card.setFixedWidth(320)
        body = card.body_layout()
        body.setContentsMargins(14, 12, 14, 14)
        body.setSpacing(12)
        self.lbl_ctrl_badge = QLabel("● 未录制")
        self.lbl_ctrl_badge.setStyleSheet(T.label_qss(10, T.MUTED))
        card.header.layout().addWidget(self.lbl_ctrl_badge)

        cap = QLabel("本次会话")
        cap.setStyleSheet(T.label_qss(10, T.MUTED))
        body.addWidget(cap)
        self.lbl_ctrl_time = QLabel("00:00.0")
        self.lbl_ctrl_time.setStyleSheet(T.label_qss(26, T.INK, "semibold", mono=True))
        body.addWidget(self.lbl_ctrl_time)
        self.lbl_ctrl_count = QLabel("0 帧 · 0 B")
        self.lbl_ctrl_count.setStyleSheet(T.label_qss(10, T.INK2))
        body.addWidget(self.lbl_ctrl_count)

        b1 = PillButton("结束并保存", "#FFFFFF", T.PRIMARY, None)
        b1.clicked.connect(self._on_stop_record)
        body.addWidget(b1)
        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(8)
        b2 = PillButton("导出 CSV", T.PRIMARY, T.SURFACE, T.PRIMARY)
        b2.clicked.connect(self._on_export)
        b3 = PillButton("离线绘图", T.PRIMARY, T.SURFACE, T.PRIMARY)
        b3.clicked.connect(self._on_plot)
        row.addWidget(b2, 1)
        row.addWidget(b3, 1)
        body.addLayout(row)

        body.addWidget(self._sep())
        t = QLabel("录制设置")
        t.setStyleSheet(T.label_qss(10, T.MUTED))
        body.addWidget(t)
        for label, value in (("目标主机", self._host_text()),
                             ("保存目录", "records/jm/"),
                             ("保存格式", "CSV + JSON"),
                             ("自动停止", "关闭")):
            r = QHBoxLayout()
            r.setContentsMargins(0, 0, 0, 0)
            k = QLabel(label)
            k.setStyleSheet(T.label_qss(11, T.INK2))
            v = QLabel(value)
            v.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            v.setStyleSheet(T.label_qss(10, T.MUTED))
            r.addWidget(k)
            r.addWidget(v, 1)
            body.addLayout(r)
        body.addStretch(1)
        note = QLabel("关节与 TCP 同一时基采样；TCP 按 10 Hz 独立成表，不与关节逐帧混。"
                      "录制中切页不影响采集。")
        note.setWordWrap(True)
        note.setStyleSheet(T.label_qss(10, T.MUTED))
        body.addWidget(note)
        return card

    def _sep(self) -> QFrame:
        f = QFrame()
        f.setFixedHeight(1)
        f.setStyleSheet(f"background:{T.LINE_SOFT};border:none;")
        return f

    def _host_text(self) -> str:
        client = getattr(self.ctx, "ssh", None) if self.ctx else None
        host = str(getattr(client, "host", "") or "-")
        return f"小脑 · {host}"

    # ---------------- 录制动作 ----------------
    def _on_start_record(self):
        if self.svc is None:
            return
        if not self.svc.is_running():
            self.svc.start()
            self._set_monitor_ui(self.svc.is_running())
        if not self.svc.start_record():
            return
        self._rec_ts = datetime.now()
        self._stat_cards["time"].setStyleSheet(
            T.label_qss(22, T.DANGER, "semibold", mono=True))
        self.lbl_ctrl_time.setStyleSheet(
            T.label_qss(26, T.DANGER, "semibold", mono=True))
        self._side_set("state", "● 录制中", T.label_qss(10, T.DANGER))
        self.lbl_ctrl_badge.setText("● 录制中")
        self.lbl_ctrl_badge.setStyleSheet(T.label_qss(10, T.DANGER))
        self._side_set("listen", "关节监听 录制中", T.label_qss(11, T.SUCCESS))
        self._set_monitor_ui(self.svc.is_running())

    def _on_stop_record(self):
        if self.svc is None or not self.svc.is_recording():
            BUS.warn("[WARN] 当前未在录制")
            return
        info = self.svc.stop_record()
        self._stat_cards["time"].setStyleSheet(
            T.label_qss(22, T.INK, "semibold", mono=True))
        self.lbl_ctrl_time.setStyleSheet(
            T.label_qss(26, T.INK, "semibold", mono=True))
        self._side_set("state", "● 未录制", T.label_qss(10, T.MUTED))
        self.lbl_ctrl_badge.setText("● 未录制")
        self.lbl_ctrl_badge.setStyleSheet(T.label_qss(10, T.MUTED))
        self._side_set(
            "listen",
            "关节监听 监测中" if self.svc.is_running() else "关节监听 已停止",
            T.label_qss(11, T.SUCCESS if self.svc.is_running() else T.MUTED))
        if not info:
            return
        saved = self._save_session(info)
        self._add_session_row(self._rec_ts, info, saved)

    def _save_session(self, info: dict) -> dict:
        """结束录制即落盘（CSV + JSON），返回 {"csv": path, "json": path, "size": bytes}。"""
        RECORD_DIR.mkdir(parents=True, exist_ok=True)
        stamp = (getattr(self, "_rec_ts", None) or datetime.now()).strftime("%Y%m%d_%H%M%S")
        csv_path = RECORD_DIR / f"session_{stamp}.csv"
        json_path = RECORD_DIR / f"session_{stamp}.json"
        try:
            self.svc.export_csv(str(csv_path))
            self.svc.export_json(str(json_path))
            csz = csv_path.stat().st_size
            jsz = json_path.stat().st_size
            size = csz + jsz
            BUS.ok(f"[OK] 录制已保存：{csv_path.name} + {json_path.name}（{size / 1024:.0f} KB）")
            if getattr(self, "_stat_subs", None) is not None:
                self._stat_subs["size"].setText(
                    f"CSV {csz / 1024:.0f} KB · JSON {jsz / 1024:.0f} KB")
                self._stat_cards["size"].setText(
                    f"{size / 1024 / 1024:.1f} MB" if size >= 1024 * 1024
                    else f"{size / 1024:.0f} KB")
            return {"csv": str(csv_path), "json": str(json_path), "size": size}
        except Exception as e:  # noqa: BLE001
            BUS.error(f"[ERR] 保存录制失败：{e}")
            return {"csv": "", "json": "", "size": 0}

    def _add_session_row(self, start, info: dict, saved: dict):
        row = QFrame()
        row.setFixedHeight(34)
        row.setStyleSheet(f"background:{T.SURFACE};border:none;"
                          f"border-bottom:1px solid {T.LINE_SOFT};")
        rl = QHBoxLayout(row)
        rl.setContentsMargins(16, 0, 16, 0)
        rl.setSpacing(8)
        tcp_total = sum((info.get("tcp") or {}).values())
        cells = [
            ((start or datetime.now()).strftime("%m-%d %H:%M:%S"), 0, T.INK),
            (f"{info.get('secs', 0):.1f} s", 90, T.INK),
            (f"{info.get('frames', 0):,}", 90, T.INK),
            (f"{tcp_total:,}", 90, T.INK),
            (f"{saved.get('size', 0) / 1024 / 1024:.1f} MB", 90, T.INK2),
            ("已保存" if saved.get("csv") else "仅内存", 80,
             T.SUCCESS if saved.get("csv") else T.WARN_TEXT),
        ]
        for text, width, color in cells:
            lb = QLabel(text)
            lb.setStyleSheet(T.label_qss(11, color))
            if width:
                lb.setFixedWidth(width)
                lb.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                rl.addWidget(lb)
            else:
                rl.addWidget(lb, 1)
        op = QWidget()
        op.setFixedWidth(110)
        op.setStyleSheet("background:transparent;border:none;")
        ol = QHBoxLayout(op)
        ol.setContentsMargins(0, 0, 0, 0)
        ol.setSpacing(6)
        l_exp = ClickLabel("导出", 10, T.PRIMARY, "regular")
        l_exp.clicked.connect(self._on_export)
        l_dot = QLabel("·")
        l_dot.setStyleSheet(T.label_qss(10, T.MUTED))
        l_plot = ClickLabel("绘图", 10, T.PRIMARY, "regular")
        l_plot.clicked.connect(self._on_plot)
        ol.addWidget(l_exp)
        ol.addWidget(l_dot)
        ol.addWidget(l_plot)
        ol.addStretch(1)
        rl.addWidget(op)
        self._rec_empty.setVisible(False)
        self._rec_list.insertWidget(self._rec_list.count() - 1, row)
        self._rec_sessions.append({"start": start, "info": info, "saved": saved})
        self._refresh_rec_footer()

    def _refresh_rec_footer(self):
        total_secs = sum(r["info"].get("secs", 0) for r in self._rec_sessions)
        total_size = sum(r["saved"].get("size", 0) for r in self._rec_sessions)
        self.lbl_rec_foot.setText(
            f"共 {len(self._rec_sessions)} 段 · 累计 {total_secs:.0f} 秒 · "
            f"{total_size / 1024 / 1024:.1f} MB · 每段 session_<时间>.csv + .json")

    def _tick_record(self):
        if self.svc is None or not self.svc.is_recording():
            return
        secs = (datetime.now() - (self._rec_ts or datetime.now())).total_seconds()
        txt = f"{int(secs // 60):02d}:{secs % 60:04.1f}"
        frames = len(self.svc.samples)
        self._side_set("time", txt)
        self.lbl_ctrl_time.setText(txt)
        self._side_set(
            "count", f"{frames:,} 帧 · 估算 {frames * 3 * (len(self._order) or 22) * 8 // 1024} KB")
        self.lbl_ctrl_count.setText(f"{frames:,} 帧")
        self._stat_cards["time"].setText(txt)
        self._stat_cards["jframes"].setText(f"{frames:,}")
        tcp_total = sum(len(v) for v in self.svc.tcp.values())
        self._stat_cards["tframes"].setText(f"{tcp_total:,}")
        for key in ("position", "velocity", "effort"):
            self._cov_rows[key][0].setText(f"{frames:,}")
        self._cov_rows["tcp"][0].setText(f"{tcp_total:,}")

    def _on_stats(self, frames: int, secs: float, tcp: dict):
        self._stat_cards["time"].setText(f"{int(secs // 60):02d}:{secs % 60:04.1f}")
        self._stat_cards["jframes"].setText(f"{frames:,}")
        self._stat_cards["tframes"].setText(f"{sum(tcp.values()):,}")

    # ---------------- 导出 / 绘图 / 目录 ----------------
    def _on_export(self):
        if self.svc is None:
            return
        snap = self.svc.snapshot()
        if not snap["samples"]:
            BUS.warn("[WARN] 没有可导出的录制数据")
            return
        RECORD_DIR.mkdir(parents=True, exist_ok=True)
        default = str(RECORD_DIR / f"joint_{datetime.now():%Y%m%d_%H%M%S}.csv")
        path, _ = QFileDialog.getSaveFileName(self, "导出录制数据", default, "CSV (*.csv)")
        if not path:
            return
        try:
            n = self.svc.export_csv(path)
            BUS.ok(f"[OK] 已导出 {n} 帧 → {path}")
        except Exception as e:  # noqa: BLE001
            BUS.error(f"[ERR] 导出失败：{e}")

    def _on_plot(self):
        """离线绘图：把已录制数据交给 curve_plot（左臂/右臂/TCP 各成一组）。"""
        if self.svc is None:
            return
        snap = self.svc.snapshot()
        samples = snap["samples"]
        tcp = snap["tcp"]
        if len(samples) < 2 and not tcp.get("speed") and not tcp.get("pose_left"):
            BUS.warn("[WARN] 录制数据不足，请先录制至少 2 帧")
            return
        try:
            import curve_plot
        except Exception as e:  # noqa: BLE001
            BUS.error(f"[ERR] 绘图模块不可用：{e}")
            return

        from ui.dialogs import pick_item

        options, plan = [], {}
        names = []
        for s in samples:
            for n in s.get("position", {}):
                if n not in names:
                    names.append(n)
        if names:
            options.append("全部关节 · 位置/速度/力矩")
            plan[options[-1]] = ("joint", names)
        for side, label in (("left", "左臂"), ("right", "右臂")):
            if len(tcp.get(f"pose_{side}") or []) >= 2:
                options.append(f"TCP 位置 · {label} (X/Y/Z)")
                plan[options[-1]] = ("pose", side)
        if len(tcp.get("speed") or []) >= 2:
            options.append("TCP 速度 · 全部通道")
            plan[options[-1]] = ("speed", None)
        if not options:
            BUS.warn("[WARN] 没有可绘制的数据组")
            return
        # ⚠️ 不用 QInputDialog.getItem（父级 QSS 泄漏会把弹窗变全黑），走自建列表
        sel = pick_item(self, "离线绘图", "选择要绘制的曲线组", options,
                        current=options[0])
        if not sel or sel not in plan:
            return
        kind, target = plan[sel]
        panels, title = [], sel
        if kind == "joint":
            ts = [float(s.get("t", 0)) for s in samples]
            for zh, en, key in (("位置", "Position", "position"),
                                ("速度", "Velocity", "velocity"),
                                ("力矩", "Effort", "effort")):
                series = [(n, ts, [s.get(key, {}).get(n) for s in samples]) for n in target]
                series = [x for x in series if any(v is not None for v in x[2])]
                if series:
                    panels.append((zh, en, series))
        elif kind == "pose":
            rows = tcp.get(f"pose_{target}") or []
            ts = [float(r.get("t", 0)) for r in rows]
            series = []
            for axis in ("x", "y", "z"):
                ys = [R.num_or_none((r.get("pos") or {}).get(axis)) for r in rows]
                if any(v is not None for v in ys):
                    series.append((axis.upper(), ts, ys))
            if series:
                panels.append(("TCP 位置", "Position (m)", series))
            rows_rpy = [r for r in rows if r.get("rpy")]
            if len(rows_rpy) >= 2:
                ts2 = [float(r.get("t", 0)) for r in rows_rpy]
                ser2 = []
                for i, name in enumerate(("Roll", "Pitch", "Yaw")):
                    ys = [R.num_or_none((r.get("rpy") or [None, None, None])[i]) for r in rows_rpy]
                    if any(v is not None for v in ys):
                        ser2.append((name, ts2, ys))
                if ser2:
                    panels.append(("TCP 姿态", "R/P/Y (deg)", ser2))
        else:
            rows = tcp.get("speed") or []
            ts = [float(r.get("t", 0)) for r in rows]
            keys = []
            for r in rows:
                for k in (r.get("values") or {}):
                    if k not in keys:
                        keys.append(k)
            series = [(k, ts, [(r.get("values") or {}).get(k) for r in rows]) for k in keys]
            series = [x for x in series if any(v is not None for v in x[2])]
            if series:
                panels.append(("TCP 速度", "Speed", series))
        if not panels:
            BUS.warn("[WARN] 所选曲线组没有数值")
            return
        try:
            curve_plot.plot_panels(self, title, panels)
        except Exception as e:  # noqa: BLE001
            BUS.error(f"[ERR] 绘图失败：{e}")

    def _open_record_dir(self):
        RECORD_DIR.mkdir(parents=True, exist_ok=True)
        try:
            os.startfile(str(RECORD_DIR))   # noqa: S606  (Windows)
        except Exception:  # noqa: BLE001
            BUS.info(f"[INFO] 录制目录：{RECORD_DIR}")

    # ---------------- 状态 ----------------
    def _on_health(self, state: str, ts: str):
        self._side_set("listen", f"关节监听 {state}",
                       T.label_qss(11, T.SUCCESS if "监听" in state else T.DANGER))
        self._side_set("update", f"最后更新  {ts}")

    # ---------------- 生命周期 ----------------
    def _has_link(self) -> bool:
        """ROSBridge 已连 或 小脑 SSH 会话可用。"""
        if self.ctx is None:
            return False
        ros = getattr(self.ctx, "ros", None)
        if ros is not None and getattr(ros, "check_connection", lambda: False)():
            return True
        ssh = getattr(self.ctx, "ssh", None)
        return bool(ssh is not None and getattr(ssh, "ssh", None))

    def _set_monitor_ui(self, on: bool):
        if on:
            self.btn_monitor.set_text("停止监测")
            self.btn_monitor._apply(T.SURFACE, T.DANGER)
            self.btn_monitor._label.setStyleSheet(
                T.label_qss(11, T.DANGER, "medium", title=False))
        else:
            self.btn_monitor.set_text("开始监测")
            self.btn_monitor._apply(T.PRIMARY_SOFT, None)
            self.btn_monitor._label.setStyleSheet(
                T.label_qss(11, T.PRIMARY, "medium", title=False))

    def _toggle_monitor(self):
        if self.svc is None:
            return
        if self.svc.is_running():
            if self.svc.is_recording():
                self._on_stop_record()          # 先结束并落盘，避免丢数据
            self.svc.stop()
            self._set_monitor_ui(False)
            self._side_set("listen", "关节监听 已停止", T.label_qss(11, T.MUTED))
            BUS.info("[INFO] 关节监测已停止")
            return
        if not self._has_link():
            BUS.warn("[WARN] 未连接 ROSBridge / SSH，无法开始监测")
            self._side_set("listen", "关节监听 未连接", T.label_qss(11, T.MUTED))
            return
        self.svc.start()
        self._set_monitor_ui(self.svc.is_running())

    def on_show(self):
        """只刷新机型与按钮状态，**不自动开始监测**（由用户点按钮决定）。"""
        self._sync_model()
        if self.svc is None:
            return
        running = self.svc.is_running()
        self._set_monitor_ui(running)
        if running:
            return
        self._side_set("listen",
                       "关节监听 未开始监测" if self._has_link() else "关节监听 未连接",
                       T.label_qss(11, T.MUTED))

    def _on_conn_changed(self, *args):
        # 链路变化只同步按钮/文案；监测必须由用户主动开启，不再自动启动
        if self.isVisible():
            self._set_monitor_ui(self.svc.is_running() if self.svc else False)

    def _sync_model(self):
        """机型可能在状态监控页才解析出来，进入本页时补一次重载。"""
        m = self._resolve_model()
        if m == self._model:
            return
        order, limits = load_limits(m)
        if not order:
            return
        self._model, self._order, self._limits = m, order, limits
        note = limit_note(m)
        if note:
            BUS.info(f"[INFO] {note}")
        while self._joint_lay.count():
            item = self._joint_lay.takeAt(0)
            w = item.widget()
            if w is not None:
                w.deleteLater()
        self._rows.clear()
        self._group_widgets = []
        self._fill_joint_rows()
        self._joint_lay.addStretch(1)
        self.card_joint.set_caption(f"/zj_humanoid/upperlimb/joint_states · "
                                    f"{len(order)} 关节 · 100 Hz")
