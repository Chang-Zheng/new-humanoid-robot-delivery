"""04 常用脚本 —— 设计稿 04.1（三栏：分类 180 · 脚本列表 400 · 详情与终端）。

数据与执行完全复用原版 `script_manager`：`scripts.json` 清单、`ScriptItem` 模型、
`ScriptExecutor`（含 sudo 喂口令、`--no-block` 轮询、日志落盘）。

UI 全部按设计稿重写：分类侧栏、脚本卡（标题 + 运行 + 描述 + 命令块 + meta）、
右侧详情面板与输出回显。
"""

from __future__ import annotations

import json
import os
import re
from datetime import datetime

from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtWidgets import (
    QCheckBox, QDialog, QFileDialog, QFrame, QHBoxLayout, QLabel, QLineEdit,
    QScrollArea, QVBoxLayout, QWidget,
)

from core.app_paths import writable_log_root
from script_manager.executor import ScriptExecutor
from script_manager.models import (
    CATEGORY_LABELS, TARGET_LABELS, ExecutionStatus, RobotModel, ScriptCategory,
    script_from_dict,
)
from script_manager.parameter_dialog import ParameterDialog
from services.logbus import BUS
from ui import theme as T
from ui.widgets import Card, ClickLabel, PillButton, TerminalBox

CAT_ORDERS = [
    ("all", "全部脚本"),
    (ScriptCategory.OPERATIONS, "运维"),
    (ScriptCategory.TESTING, "测试"),
    (ScriptCategory.CALIBRATION, "标定"),
    (ScriptCategory.SYSTEM, "系统检测"),
]

CARD_RUN_BG = "#E8EFFD"
CARD_STOP_BG = "#FBE8E6"
BTN_OK = "#2CA34E"
BTN_STOP = "#CF212D"


def natural_key(text: str):
    """自然排序 key：数字段按数值比较。

    ⚠️ 脚本标题形如 `1. 上电命令` … `10. 启用SDK自启` `19. 回零模式…`，
    直接 `sort(key=lambda s: s.title)` 是字典序，会把 10 排到 2 前面、
    2 排到 19 后面。这里把标题切成「文字段 / 数字段」交替的元组列表，
    数字段转 int 参与比较，文字段统一小写。
    """
    out = []
    for part in re.split(r"(\d+)", text or ""):
        if not part:
            continue
        try:
            out.append((1, int(part), ""))
        except ValueError:          # 非纯数字（含全角、上标等）按文字处理
            out.append((0, 0, part.lower()))
    return out


class ScriptCard(QFrame):
    """脚本卡：标题 + 运行按钮 / 描述 / 命令块 / meta。"""

    run_clicked = pyqtSignal(str)
    stop_clicked = pyqtSignal(str)
    selected = pyqtSignal(str)

    def __init__(self, script, parent=None):
        super().__init__(parent)
        self.script = script
        self._running = False
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setStyleSheet(
            f"background:{T.SURFACE};border:1px solid {T.TOPBAR_BORDER};"
            "border-radius:8px;"
        )
        lay = QVBoxLayout(self)
        lay.setContentsMargins(12, 10, 12, 10)
        lay.setSpacing(6)

        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(8)
        title = QLabel(script.title)
        title.setStyleSheet(T.label_qss(11, T.INK, "bold"))
        row.addWidget(title, 1)
        self.btn = QLabel("运行")
        self.btn.setFixedHeight(22)
        self.btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.btn.setStyleSheet(
            f"background:{CARD_RUN_BG};color:{T.PRIMARY};border:none;"
            f"border-radius:11px;padding:0 10px;{T.font(10, 'medium')}"
        )
        row.addWidget(self.btn)
        lay.addLayout(row)

        desc = QLabel(self._short(script.description))
        desc.setWordWrap(True)
        desc.setStyleSheet(T.label_qss(10, T.INK2))
        lay.addWidget(desc)

        cmd = script.command_template or ""
        first = cmd.splitlines()[0] if cmd else "-"
        block = QLabel(first[:96] + ("…" if len(first) > 96 else ""))
        block.setWordWrap(True)
        block.setStyleSheet(
            f"background:#F6F8F9;border:none;border-radius:4px;"
            f"padding:6px 8px;{T.font(10, 'regular', mono=True)}color:{T.INK2};"
        )
        lay.addWidget(block)

        self.meta = QLabel(self._meta_text())
        self.meta.setStyleSheet(T.label_qss(10, T.MUTED))
        lay.addWidget(self.meta)

        self.btn.mouseReleaseEvent = self._on_btn

    @staticmethod
    def _short(text: str, limit: int = 64) -> str:
        line = (text or "").strip().splitlines()[0] if text else ""
        return line[:limit] + ("…" if len(line) > limit else "")

    def _meta_text(self) -> str:
        models = "/".join(m.value for m in self.script.supported_models) or "全机型"
        target = TARGET_LABELS.get(self.script.target, "-")
        last = self.script.last_run_time or "尚未执行"
        return f"适用 {models} · 目标 {target} · {last}"

    def _on_btn(self, e):
        if e.button() != Qt.MouseButton.LeftButton:
            return
        if self._running:
            self.stop_clicked.emit(self.script.id)
        else:
            self.run_clicked.emit(self.script.id)

    def mouseReleaseEvent(self, e):
        self.selected.emit(self.script.id)
        super().mouseReleaseEvent(e)

    def set_running(self, running: bool):
        self._running = running
        if running:
            self.setStyleSheet(
                f"background:{T.SURFACE};border:1px solid {T.PRIMARY};border-radius:8px;")
            self.btn.setText("停止")
            self.btn.setStyleSheet(
                f"background:{CARD_STOP_BG};color:{BTN_STOP};border:none;"
                f"border-radius:11px;padding:0 10px;{T.font(10, 'medium')}"
            )
            self.meta.setText(f"执行中… · 目标 {TARGET_LABELS.get(self.script.target, '-')}")
            self.meta.setStyleSheet(T.label_qss(10, T.PRIMARY))
        else:
            self.setStyleSheet(
                f"background:{T.SURFACE};border:1px solid {T.TOPBAR_BORDER};border-radius:8px;")
            self.btn.setText("运行")
            self.btn.setStyleSheet(
                f"background:{CARD_RUN_BG};color:{T.PRIMARY};border:none;"
                f"border-radius:11px;padding:0 10px;{T.font(10, 'medium')}"
            )
            self.meta.setText(self._meta_text())
            self.meta.setStyleSheet(T.label_qss(10, T.MUTED))

    def set_supported(self, ok: bool):
        self.setEnabled(ok)
        self.setStyleSheet(
            f"background:{T.SURFACE};border:1px solid {T.LINE_SOFT};border-radius:8px;")
        if not ok:
            self.meta.setText("当前机型不支持该脚本")
            self.meta.setStyleSheet(T.label_qss(10, T.MUTED))


class ScriptsPage(QWidget):
    def __init__(self, ctx=None, win=None, parent=None):
        super().__init__(parent)
        self.ctx = ctx
        self.win = win
        self._cat = "all"
        self._search = ""
        self._current_id = ""
        self._cards: dict[str, ScriptCard] = {}
        self._active_log_id = ""
        self._param_cache: dict[str, dict] = {}
        self.scripts = self._load_scripts()
        self.executor = self._build_executor()
        self._build()
        if self.executor:
            self.executor.output_line.connect(self._on_output)
            self.executor.finished.connect(self._on_finished)

    # ---------------- 数据 ----------------
    def _load_scripts(self):
        path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                            "script_manager", "scripts.json")
        try:
            with open(path, encoding="utf-8") as f:
                data = json.load(f)
            return [script_from_dict(d) for d in data.get("scripts", [])]
        except Exception as e:  # noqa: BLE001
            BUS.error(f"[ERR] 读取脚本清单失败：{e}")
            return []

    def _build_executor(self):
        if self.ctx is None:
            return None
        return ScriptExecutor(
            ssh_brain=getattr(self.ctx, "ssh_big", None),
            ssh_cerebellum=getattr(self.ctx, "ssh", None),
            log_dir=writable_log_root(),
            password_getters={
                "brain": lambda: getattr(self.ctx, "big_pwd", "") or "",
                "cerebellum": lambda: getattr(self.ctx, "small_pwd", "") or "",
            },
        )

    def _model(self) -> str:
        m = str(getattr(self.ctx, "robot_model", "") or "WA2")
        try:
            return RobotModel(m).value
        except Exception:  # noqa: BLE001
            return "WA2"

    # ---------------- 构建 ----------------
    def _build(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(24, 20, 24, 20)
        root.setSpacing(16)
        root.addWidget(self._build_status_bar())

        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(16)
        row.addWidget(self._build_category_col())
        row.addWidget(self._build_list_col())
        row.addWidget(self._build_right_col(), 1)
        root.addLayout(row, 1)

    def _build_status_bar(self) -> QWidget:
        bar = QWidget()
        bar.setStyleSheet("background:transparent;border:none;")
        lay = QHBoxLayout(bar)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(12)
        self.lbl_brain = QLabel("● SSH 大脑")
        self.lbl_small = QLabel("● SSH 小脑")
        for lbl in (self.lbl_brain, self.lbl_small):
            lbl.setStyleSheet(T.label_qss(11, T.MUTED))
            lay.addWidget(lbl)
        self.lbl_model = QLabel(f"机型: {self._model()}")
        self.lbl_model.setStyleSheet(T.label_qss(11, T.INK, "medium"))
        lay.addWidget(self.lbl_model)
        lay.addStretch(1)
        self.lbl_stats = QLabel("运行中 0 · 已完成 0 · 失败 0")
        self.lbl_stats.setStyleSheet(T.label_qss(11, T.INK2))
        lay.addWidget(self.lbl_stats)
        btn = PillButton("历史记录", T.INK2, T.SURFACE, T.BTN_BORDER, weight="regular")
        btn.setFixedHeight(26)
        btn.clicked.connect(self._show_history)
        lay.addWidget(btn)
        return bar

    def _build_category_col(self) -> QWidget:
        col = QWidget()
        col.setFixedWidth(180)
        col.setStyleSheet("background:transparent;border:none;")
        lay = QVBoxLayout(col)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(8)

        self.ed_search = QLineEdit()
        self.ed_search.setFixedHeight(32)
        self.ed_search.setPlaceholderText("搜索脚本…")
        self.ed_search.setStyleSheet(
            f"QLineEdit{{background:{T.SURFACE};border:1px solid {T.TOPBAR_BORDER};"
            f"border-radius:8px;padding:0 10px;color:{T.INK};{T.font(11, 'regular')}}}"
            f"QLineEdit:focus{{border:1px solid {T.PRIMARY};}}"
        )
        self.ed_search.textChanged.connect(self._on_search)
        lay.addWidget(self.ed_search)

        card = QFrame()
        card.setStyleSheet(
            f"background:{T.SURFACE};border:1px solid {T.TOPBAR_BORDER};"
            "border-radius:8px;")
        cl = QVBoxLayout(card)
        cl.setContentsMargins(6, 6, 6, 6)
        cl.setSpacing(0)
        self._cat_rows: dict[str, tuple[QFrame, QLabel, QLabel]] = {}
        for key, name in CAT_ORDERS:
            row = QFrame()
            row.setFixedHeight(32)
            row.setCursor(Qt.CursorShape.PointingHandCursor)
            rl = QHBoxLayout(row)
            rl.setContentsMargins(8, 0, 8, 0)
            rl.setSpacing(8)
            nl = QLabel(name)
            cnt = QLabel("0")
            rl.addWidget(nl)
            rl.addStretch(1)
            rl.addWidget(cnt)
            row.mouseReleaseEvent = lambda e, k=key: self._on_cat(k)
            cl.addWidget(row)
            self._cat_rows[key] = (row, nl, cnt)
        cl.addStretch(1)
        lay.addWidget(card, 1)
        return col

    def _build_list_col(self) -> QWidget:
        col = QWidget()
        col.setFixedWidth(400)
        col.setStyleSheet("background:transparent;border:none;")
        lay = QVBoxLayout(col)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(8)
        self.lbl_list_title = QLabel("全部脚本 · 0 个脚本")
        self.lbl_list_title.setStyleSheet(T.label_qss(11, T.INK2, "medium"))
        lay.addWidget(self.lbl_list_title)

        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll.setStyleSheet("QScrollArea{background:transparent;border:none;}")
        self.scroll.viewport().setStyleSheet("background:transparent;")
        self._cards_host = QWidget()
        self._cards_host.setStyleSheet("background:transparent;border:none;")
        self._cards_lay = QVBoxLayout(self._cards_host)
        self._cards_lay.setContentsMargins(0, 0, 0, 0)
        self._cards_lay.setSpacing(8)
        self._cards_lay.addStretch(1)
        self.scroll.setWidget(self._cards_host)
        lay.addWidget(self.scroll, 1)
        return col

    def _build_right_col(self) -> QWidget:
        col = QWidget()
        col.setStyleSheet("background:transparent;border:none;")
        lay = QVBoxLayout(col)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(16)

        # --- 详情面板 ---
        panel = QFrame()
        panel.setStyleSheet("background:#F8F8F9;border:none;border-radius:8px;")
        pl = QVBoxLayout(panel)
        pl.setContentsMargins(16, 14, 16, 14)
        pl.setSpacing(10)
        self.detail_title = QLabel("选择一个脚本")
        self.detail_title.setStyleSheet(T.label_qss(14, T.INK, "bold"))
        pl.addWidget(self.detail_title)
        self.detail_desc = QLabel("左侧列表点选脚本即可查看说明与完整命令。")
        self.detail_desc.setWordWrap(True)
        self.detail_desc.setStyleSheet(T.label_qss(11, T.INK2))
        pl.addWidget(self.detail_desc)
        cmd_label = QLabel("命令:")
        cmd_label.setStyleSheet(T.label_qss(10, T.INK2))
        pl.addWidget(cmd_label)
        self.cmd_box = QLabel("-")
        self.cmd_box.setWordWrap(True)
        self.cmd_box.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.cmd_box.setStyleSheet(
            f"background:{T.SURFACE};border:none;border-radius:6px;"
            f"padding:8px 10px;{T.font(10, 'regular', mono=True)}color:{T.INK};"
        )
        pl.addWidget(self.cmd_box)
        self.detail_meta = QLabel("")
        self.detail_meta.setWordWrap(True)
        self.detail_meta.setStyleSheet(T.label_qss(10, T.MUTED))
        pl.addWidget(self.detail_meta)

        self._param_host = QWidget()
        self._param_host.setStyleSheet("background:transparent;border:none;")
        self._param_lay = QVBoxLayout(self._param_host)
        self._param_lay.setContentsMargins(0, 0, 0, 0)
        self._param_lay.setSpacing(6)
        self._param_host.setVisible(False)
        pl.addWidget(self._param_host)

        actions = QHBoxLayout()
        actions.setContentsMargins(0, 0, 0, 0)
        actions.setSpacing(8)
        self.btn_exec = PillButton("执行", "#FFFFFF", BTN_OK, None)
        self.btn_exec.clicked.connect(self._on_execute)
        actions.addWidget(self.btn_exec)
        self.btn_stop = PillButton("停止", "#FFFFFF", BTN_STOP, None)
        self.btn_stop.clicked.connect(self._on_stop)
        self.btn_stop.setEnabled(False)
        actions.addWidget(self.btn_stop)
        self.btn_copy = PillButton("复制命令", T.INK2, T.SURFACE, T.BTN_BORDER)
        self.btn_copy.clicked.connect(self._on_copy)
        actions.addWidget(self.btn_copy)
        actions.addStretch(1)
        pl.addLayout(actions)
        lay.addWidget(panel)

        # --- 输出回显 ---
        card = Card("输出回显", caption="", header_h=44,
                    actions=[("保存", T.INK2, "regular"), ("清空", T.INK2, "regular")])
        self.card_out = card
        card.action_map["保存"].clicked.connect(self._on_save_output)
        card.action_map["清空"].clicked.connect(self._on_clear_output)
        hdr = card.header
        self.cb_auto = QCheckBox("自动滚动")
        self.cb_auto.setChecked(True)
        self.cb_auto.setStyleSheet(
            f"QCheckBox{{color:{T.INK2};{T.font(11, 'regular')}spacing:6px;}}"
            f"QCheckBox::indicator{{width:13px;height:13px;border-radius:3px;"
            f"border:1px solid {T.BTN_BORDER};background:{T.SURFACE};}}"
            f"QCheckBox::indicator:checked{{background:{T.PRIMARY};border:1px solid {T.PRIMARY};}}"
        )
        hdr.layout().addWidget(self.cb_auto)
        body = card.body_layout()
        body.setContentsMargins(12, 10, 12, 12)
        body.setSpacing(0)
        self.term_box = TerminalBox(source="小脑")
        body.addWidget(self.term_box, 1)
        self.term = self.term_box.terminal
        lay.addWidget(card, 1)
        return col

    # ---------------- 生命周期 ----------------
    def on_show(self):
        self._refresh_conn()
        self._refresh_categories()
        self._refresh_list()
        self._refresh_stats()

    def _refresh_conn(self):
        if self.ctx is None:
            return
        for lbl, ok in ((self.lbl_brain, self.ctx.big_ok()),
                        (self.lbl_small, self.ctx.small_ok())):
            color = T.SUCCESS if ok else T.MUTED
            lbl.setStyleSheet(T.label_qss(11, color))
        self.lbl_model.setText(f"机型: {self._model()}")

    # ---------------- 分类 / 列表 ----------------
    def _counts(self) -> dict:
        out = {"all": len(self.scripts)}
        for s in self.scripts:
            out[s.category] = out.get(s.category, 0) + 1
        return out

    def _refresh_categories(self):
        counts = self._counts()
        for key, (row, nl, cnt) in self._cat_rows.items():
            cnt.setText(str(counts.get(key, 0)))
            active = key == self._cat
            row.setStyleSheet(
                f"background:{T.PRIMARY_SOFT if active else 'transparent'};"
                "border:none;border-radius:6px;"
            )
            nl.setStyleSheet(T.label_qss(11, T.PRIMARY if active else T.INK,
                                         "bold" if active else "medium",
                                         title=False))
            cnt.setStyleSheet(T.label_qss(10, T.PRIMARY if active else T.MUTED))

    def _on_cat(self, key):
        self._cat = key
        self._refresh_categories()
        self._refresh_list()

    def _on_search(self, text: str):
        self._search = (text or "").strip().lower()
        self._refresh_list()

    def _visible_scripts(self) -> list:
        model = self._model()
        out = []
        for s in self.scripts:
            if self._cat != "all" and s.category != self._cat:
                continue
            if self._search:
                hay = f"{s.title} {s.description} {' '.join(s.tags)}".lower()
                if self._search not in hay:
                    continue
            out.append(s)
        out.sort(key=lambda s: natural_key(s.title))
        return out

    def _refresh_list(self):
        for card in self._cards.values():
            card.setParent(None)
            card.deleteLater()
        self._cards.clear()
        while self._cards_lay.count() > 1:
            item = self._cards_lay.takeAt(0)
            if item.widget() is not None:
                item.widget().deleteLater()

        rows = self._visible_scripts()
        cat_name = dict((k, v) for k, v in CAT_ORDERS).get(self._cat, "全部脚本")
        self.lbl_list_title.setText(f"{cat_name} · {len(rows)} 个脚本")
        for s in rows:
            card = ScriptCard(s)
            card.run_clicked.connect(self._run_script)
            card.stop_clicked.connect(lambda _sid: self._on_stop())
            card.selected.connect(self._show_detail)
            card.set_supported(self._model() in [m.value for m in s.supported_models])
            self._cards[s.id] = card
            self._cards_lay.insertWidget(self._cards_lay.count() - 1, card)
        if self._current_id in self._cards:
            self._show_detail(self._current_id)
        elif rows:
            self._show_detail(rows[0].id)

    # ---------------- 详情 ----------------
    def _find(self, sid: str):
        for s in self.scripts:
            if s.id == sid:
                return s
        return None

    def _show_detail(self, sid: str):
        s = self._find(sid)
        if s is None:
            return
        self._current_id = sid
        self.detail_title.setText(s.title)
        self.detail_desc.setText(s.description or "-")
        self.cmd_box.setText(s.command_template or "-")
        models = "/".join(m.value for m in s.supported_models) or "全机型"
        target = TARGET_LABELS.get(s.target, "-")
        self.detail_meta.setText(
            f"适用 {models} · 目标 {target} · 预计 {s.estimated_duration_sec} s · "
            f"参数 {len(s.parameters)} 个")
        self._build_params(s)

    def _build_params(self, script):
        while self._param_lay.count():
            item = self._param_lay.takeAt(0)
            if item.widget() is not None:
                item.widget().deleteLater()
        if not script.parameters:
            self._param_host.setVisible(False)
            return
        self._param_host.setVisible(True)
        for p in script.parameters:
            row = QHBoxLayout()
            row.setContentsMargins(0, 0, 0, 0)
            row.setSpacing(8)
            lb = QLabel(p.label or p.name)
            lb.setFixedWidth(90)
            lb.setStyleSheet(T.label_qss(10, T.INK2))
            row.addWidget(lb)
            ed = QLineEdit(str(self._param_cache.get(script.id, {}).get(p.name, p.default or "")))
            ed.setFixedHeight(26)
            ed.setStyleSheet(
                f"QLineEdit{{background:{T.SURFACE};border:1px solid {T.BTN_BORDER};"
                f"border-radius:6px;padding:0 8px;{T.font(11, 'regular')}color:{T.INK};}}")
            ed.textChanged.connect(
                lambda t, sid=script.id, name=p.name: self._param_cache.setdefault(sid, {}).__setitem__(name, t))
            row.addWidget(ed, 1)
            self._param_lay.addLayout(row)

    # ---------------- 执行 ----------------
    def _run_script(self, sid: str):
        s = self._find(sid)
        if s is None or self.executor is None:
            return
        if self._model() not in [m.value for m in s.supported_models]:
            self._term_line("ERR", f"[WARN] 当前机型 {self._model()} 不支持该脚本")
            return
        client = getattr(self.ctx, "ssh_big" if s.target.value == "brain" else "ssh", None)
        if client is None or not getattr(client, "ssh", None):
            name = "大脑" if s.target.value == "brain" else "小脑"
            self._term_line("ERR", f"[ERR] SSH {name} 未连接，请先建立连接")
            return

        params = dict(self._param_cache.get(s.id, {}))
        if s.parameters:
            missing = [p.name for p in s.parameters
                       if p.required and not str(params.get(p.name, "")).strip()]
            if missing or not params:
                dlg = ParameterDialog(s, self, defaults=params)
                if dlg.exec() != QDialog.DialogCode.Accepted:
                    return
                params = dlg.get_values()
                self._param_cache[s.id] = dict(params)

        self._show_detail(s.id)
        self._active_log_id = self.executor.execute(
            s, params, device_name="unknown",
            device_ip=str(getattr(client, "host", "") or ""),
            robot_model=self._model())
        if not self._active_log_id:
            self._term_line("ERR", "[ERR] 脚本未能启动（SSH 不可用）")
            return
        if s.id in self._cards:
            self._cards[s.id].set_running(True)
        self.btn_exec.setEnabled(False)
        self.btn_stop.setEnabled(True)
        self.card_out.set_caption(s.title)
        BUS.info(f"[脚本] 执行 {s.title} · 目标 {TARGET_LABELS.get(s.target, '-')}")

    def _on_execute(self):
        if self._current_id:
            self._run_script(self._current_id)

    def _on_stop(self):
        if self.executor is None:
            return
        self.executor.stop(self._active_log_id)
        self._term_line("WARN", "[WARN] 已请求停止当前脚本")
        self.btn_stop.setEnabled(False)

    def _on_output(self, text: str, kind: str):
        level = {"err": "ERR", "info": "INFO", "cmd": "DBG", "done": "OK"}.get(kind, "INFO")
        self._term_line(level, text)

    def _on_finished(self, log_id: str, status: str, duration: float):
        for card in self._cards.values():
            card.set_running(False)
        self.btn_exec.setEnabled(True)
        self.btn_stop.setEnabled(False)
        ok = status == ExecutionStatus.SUCCESS.value
        self._term_line("OK" if ok else "ERR",
                        f"[{'OK' if ok else 'ERR'}] {'执行完成' if ok else '执行失败'}"
                        f"（{status}）· 用时 {duration or 0:.1f} s")
        self._refresh_stats()

    def _term_line(self, level: str, text: str):
        self.term.append_line(level, text)
        if self.cb_auto.isChecked():
            bar = self.term.verticalScrollBar()
            bar.setValue(bar.maximum())

    def _refresh_stats(self):
        if self.executor is None:
            return
        logs = self.executor.get_all_logs()
        running = sum(1 for l in logs if l.status == ExecutionStatus.RUNNING)
        done = sum(1 for l in logs if l.status == ExecutionStatus.SUCCESS)
        fail = sum(1 for l in logs if l.status == ExecutionStatus.FAILED)
        self.lbl_stats.setText(f"运行中 {running} · 已完成 {done} · 失败 {fail}")

    def _show_history(self):
        if self.executor is None:
            return
        logs = self.executor.get_all_logs()
        if not logs:
            self._term_line("INFO", "[INFO] 暂无执行历史")
            return
        from script_manager.history_dialog import ExecutionHistoryDialog

        ExecutionHistoryDialog(logs, self).exec()

    def _on_copy(self):
        from PyQt6.QtWidgets import QApplication

        s = self._find(self._current_id) if self._current_id else None
        if s is None:
            return
        QApplication.clipboard().setText(s.command_template or "")
        BUS.info("[UI] 脚本命令已复制")

    def _on_clear_output(self):
        self.term.clear_all()

    def _on_save_output(self):
        text = self.term.toPlainText()
        if not text.strip():
            return
        default = os.path.join(writable_log_root(),
                               f"script_{datetime.now():%Y%m%d_%H%M%S}.log")
        path, _ = QFileDialog.getSaveFileName(self, "保存输出", default, "日志 (*.log);;文本 (*.txt)")
        if not path:
            return
        try:
            os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
            with open(path, "w", encoding="utf-8") as f:
                f.write(text)
            BUS.ok(f"[OK] 输出已保存：{path}")
        except Exception as e:  # noqa: BLE001
            BUS.error(f"[ERR] 保存输出失败：{e}")
