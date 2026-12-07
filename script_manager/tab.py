"""Script Manager tab — the main widget inserted into the MainWindow QTabWidget."""

from __future__ import annotations

import json
import os
import time
from pathlib import Path
from typing import Dict, List, Optional

from PyQt6.QtCore import pyqtSignal, Qt, QTimer
from PyQt6.QtGui import QFont, QTextCursor
from PyQt6.QtWidgets import (
    QCheckBox,
    QDialog,
    QFileDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSplitter,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

# PyQt6 enum aliases for convenience
_ItemRole = Qt.ItemDataRole.UserRole
_OrientationH = Qt.Orientation.Horizontal
_AlignTop = Qt.AlignmentFlag.AlignTop
_FrameShape = QFrame.Shape.StyledPanel

from script_manager.executor import ScriptExecutor
from script_manager.history_dialog import ExecutionHistoryDialog

# 界面语言：脚本页的文案有一半是「拼接出来的」（分类名 + 数量、适用机型 + 目标 + 时长），
# 整条字符串进不了翻译表，必须在拼接处逐个 tr()（第 89 章）。
from core import i18n
from script_manager.models import (
    CATEGORY_ICONS,
    CATEGORY_LABELS,
    ExecutionStatus,
    RobotModel,
    ScriptCategory,
    ScriptItem,
    script_from_dict,
    STATUS_EMOJI,
    STATUS_LABELS,
    TargetSystem,
    TARGET_LABELS,
)
from script_manager.parameter_dialog import ParameterDialog

# Resolve scripts.json path relative to this module's directory
# Works both in normal execution and PyInstaller frozen mode
_DEFAULT_SCRIPTS_JSON = os.path.join(os.path.dirname(os.path.abspath(__file__)), "scripts.json")

#: 判定「这段文本其实是 shell 命令块」的起始词。
#:
#: 用途只有一个：**命令体**（`command_template`）原样显示、永不翻译。
#: `description` 虽然也常常是命令块，但它只用于显示（不会被复制、不会被执行），
#: 所以照样过 `tr_runtime` —— 里面的中文注释翻掉不影响任何命令。
_SHELL_HEADS = (
    "cd ", "sudo ", "ssh ", "scp ", "rsync ", "docker ", "systemctl ",
    "rosrun ", "roslaunch ", "rostopic ", "rosservice ", "rosnode ",
    "python", "./", "curl ", "wget ", "apt ", "tee ", "export ", "{",
)


def _is_command_block(text: str) -> bool:
    """首行像不像一条 shell 命令（供巡检/测试判断某段文案是不是命令体）。"""
    body = (text or "").strip()
    if not body:
        return False
    first = body.splitlines()[0].lstrip()
    return first.startswith(_SHELL_HEADS)


def _desc_display(desc: str) -> str:
    """描述文本的显示形态：只做运行时翻译，不做任何执行相关处理。"""
    return i18n.tr_runtime(desc or "")


class ScriptManagerTab(QWidget):
    """Main tab widget for the Script Manager page.

    Parameters
    ----------
    ssh_brain : SshSftpClient | None
        The MainWindow's 大脑 SSH client.
    ssh_cerebellum : SshSftpClient | None
        The MainWindow's 小脑 SSH client.
    robot_model_getter : callable
        A zero-arg callable returning the current robot model string (e.g. ``"WA2"``).
    log_dir : str
        Directory for saving execution logs.
    scripts_json : str
        Path to the scripts JSON config file.
    password_getters : dict | None
        Optional dict with keys "brain" / "cerebellum" mapping to
        zero-arg callables that return the SSH password for sudo.
    """

    def __init__(
        self,
        ssh_brain,
        ssh_cerebellum,
        robot_model_getter,
        log_dir: str = "logs",
        scripts_json: str = _DEFAULT_SCRIPTS_JSON,
        password_getters: Optional[Dict] = None,
    ):
        super().__init__()
        self.ssh_brain = ssh_brain
        self.ssh_cerebellum = ssh_cerebellum
        self.robot_model_getter = robot_model_getter
        self.log_dir = log_dir
        self.scripts_json = scripts_json

        # State
        self.scripts: List[ScriptItem] = []
        self.cards: Dict[str, "ScriptCard"] = {}
        self.executor = ScriptExecutor(
            ssh_brain, ssh_cerebellum, log_dir,
            password_getters=password_getters,
        )
        self.current_model: Optional[RobotModel] = None
        self.active_log_id: Optional[str] = None
        # 明细面板当前展示的脚本 id。第 89 章：不能再用「界面标题包含 script.title」定位，
        # 英文界面下 detail_title 显示的是译名（"1. Power-on command"），拿中文 title 去 in 必然落空，
        # 表现为「点了执行没反应」。
        self._current_script_id: Optional[str] = None

        self._build_ui()
        self._load_scripts()
        self._populate_categories()  # Re-populate now that scripts are loaded
        self._refresh_script_list()

        # Wire executor signals
        self.executor.output_line.connect(self._on_output_line)
        self.executor.finished.connect(self._on_execution_finished)

    def set_ssh_clients(self, ssh_brain, ssh_cerebellum):
        """Update SSH client references after connection is established."""
        self.ssh_brain = ssh_brain
        self.ssh_cerebellum = ssh_cerebellum
        self.executor.ssh_brain = ssh_brain
        self.executor.ssh_cerebellum = ssh_cerebellum
        # Refresh UI status if needed
        self._update_connection_status()

    def _update_connection_status(self):
        """Update connection status indicators in the UI."""
        brain_connected = self.ssh_brain is not None and getattr(self.ssh_brain, "ssh", None) is not None
        cerebellum_connected = self.ssh_cerebellum is not None and getattr(self.ssh_cerebellum, "ssh", None) is not None

        # Update the status dot labels
        brain_color = "#16a34a" if brain_connected else "#888"
        brain_text = "● 大脑" + (" (已连接)" if brain_connected else "")
        if hasattr(self, "lbl_ssh_brain"):
            self.lbl_ssh_brain.setStyleSheet(f"color: {brain_color};")
            self.lbl_ssh_brain.setText(brain_text)

        cereb_color = "#16a34a" if cerebellum_connected else "#888"
        cereb_text = "● 小脑" + (" (已连接)" if cerebellum_connected else "")
        if hasattr(self, "lbl_ssh_cereb"):
            self.lbl_ssh_cereb.setStyleSheet(f"color: {cereb_color};")
            self.lbl_ssh_cereb.setText(cereb_text)

    # ------------------------------------------------------------------
    # UI Construction
    # ------------------------------------------------------------------

    def _build_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(6, 6, 6, 6)
        root.setSpacing(4)

        # --- Top bar ---
        top_bar = QHBoxLayout()
        self.lbl_ssh_brain = self._status_dot("大脑")
        self.lbl_ssh_cereb = self._status_dot("小脑")
        self.lbl_model = QLabel("机型: --")
        self.lbl_model.setStyleSheet("font-weight: bold;")
        self.lbl_stats = QLabel("运行中: 0 | 已完成: 0 | 失败: 0")
        self.btn_history = QPushButton("📜 历史记录")
        top_bar.addWidget(self.lbl_ssh_brain)
        top_bar.addWidget(self.lbl_ssh_cereb)
        top_bar.addWidget(self.lbl_model)
        top_bar.addStretch()
        top_bar.addWidget(self.lbl_stats)
        top_bar.addWidget(self.btn_history)
        self.btn_history.clicked.connect(self._show_history)
        root.addLayout(top_bar)

        # --- Main area: left nav | center scripts | right detail + terminal ---
        main_hbox = QHBoxLayout()
        main_hbox.setSpacing(4)

        # Left: category nav + search (fixed width)
        left = QWidget()
        left.setFixedWidth(180)
        left_layout = QVBoxLayout(left)
        left_layout.setContentsMargins(0, 0, 0, 0)
        self.search_box = QLineEdit()
        self.search_box.setPlaceholderText("🔍 搜索脚本...")
        self.search_box.textChanged.connect(self._on_search_changed)
        self.category_list = QListWidget()
        self.category_list.currentRowChanged.connect(self._on_category_changed)
        left_layout.addWidget(self.search_box)
        left_layout.addWidget(self.category_list)
        self._populate_categories()
        main_hbox.addWidget(left, 0)

        # Center: script list (scrollable cards)
        self.scroll_area = QScrollArea()
        self.scroll_area.setWidgetResizable(True)
        self.scroll_area.setFixedWidth(400)
        self.scroll_container = QWidget()
        self.scroll_layout = QVBoxLayout(self.scroll_container)
        self.scroll_layout.setAlignment(_AlignTop)
        self.scroll_area.setWidget(self.scroll_container)
        main_hbox.addWidget(self.scroll_area, 0)

        # Right: detail panel + terminal (flexible)
        right = QWidget()
        right_layout = QVBoxLayout(right)
        right_layout.setContentsMargins(0, 0, 0, 0)
        right_layout.setSpacing(4)

        # Detail panel (top part of right)
        self.detail_frame = QFrame()
        self.detail_frame.setFrameShape(_FrameShape)
        self.detail_frame.setStyleSheet(
            "QFrame { background: #f8f9fa; border-radius: 6px; }"
        )
        detail_layout = QVBoxLayout(self.detail_frame)

        self.detail_title = QLabel("<b>选择一个脚本查看详情</b>")
        self.detail_desc = QLabel("")
        self.detail_desc.setWordWrap(True)
        self.detail_desc.setStyleSheet("color: #666; font-size: 12px;")
        self.detail_cmd = QTextEdit()
        self.detail_cmd.setReadOnly(True)
        self.detail_cmd.setFont(QFont("Courier New", 10))
        self.detail_cmd.setMaximumHeight(100)
        self.detail_meta = QLabel("")
        self.detail_meta.setStyleSheet("color: #888; font-size: 11px;")

        detail_layout.addWidget(self.detail_title)
        detail_layout.addWidget(self.detail_desc)
        detail_layout.addWidget(QLabel("命令:"))
        detail_layout.addWidget(self.detail_cmd)
        detail_layout.addWidget(self.detail_meta)

        # Parameter area (dynamic)
        self.param_area = QVBoxLayout()
        detail_layout.addLayout(self.param_area)

        # Action buttons
        btn_row = QHBoxLayout()
        self.btn_execute = QPushButton("▶ 执行")
        self.btn_execute.setStyleSheet(
            "background-color: #2da44e; color: white; font-weight: bold; padding: 6px 16px; border-radius: 4px;"
        )
        self.btn_execute.setEnabled(False)
        self.btn_stop = QPushButton("⏹ 停止")
        self.btn_stop.setStyleSheet(
            "background-color: #cf222e; color: white; font-weight: bold; padding: 6px 16px; border-radius: 4px;"
        )
        self.btn_stop.setEnabled(False)
        self.btn_stop.setVisible(False)
        self.btn_copy = QPushButton("📋 复制命令")
        self.btn_copy.setEnabled(False)
        btn_row.addWidget(self.btn_execute)
        btn_row.addWidget(self.btn_stop)
        btn_row.addWidget(self.btn_copy)
        detail_layout.addLayout(btn_row)

        right_layout.addWidget(self.detail_frame, 1)

        # Terminal panel (bottom part of right)
        terminal_frame = QFrame()
        terminal_frame.setFrameShape(_FrameShape)
        terminal_layout = QVBoxLayout(terminal_frame)

        term_toolbar = QHBoxLayout()
        self.btn_term_clear = QPushButton("清空")
        self.btn_term_save = QPushButton("保存")
        self.chk_auto_scroll = QCheckBox("自动滚动")
        self.chk_auto_scroll.setChecked(True)
        term_toolbar.addWidget(self.btn_term_clear)
        term_toolbar.addWidget(self.btn_term_save)
        term_toolbar.addStretch()
        term_toolbar.addWidget(self.chk_auto_scroll)
        terminal_layout.addLayout(term_toolbar)

        self.terminal = QTextEdit()
        self.terminal.setReadOnly(True)
        self.terminal.setFont(QFont("Courier New", 10))
        self.terminal.setStyleSheet(
            "background-color: #0d1117; color: #e6edf3;"
        )
        self.terminal.setMinimumHeight(200)
        terminal_layout.addWidget(self.terminal)

        right_layout.addWidget(terminal_frame, 1)

        main_hbox.addWidget(right, 1)

        root.addLayout(main_hbox, 1)

        # Button connections
        self.btn_execute.clicked.connect(self._on_execute)
        self.btn_stop.clicked.connect(self._on_stop)
        self.btn_copy.clicked.connect(self._on_copy)
        self.btn_term_clear.clicked.connect(self._term_clear)
        self.btn_term_save.clicked.connect(self._term_save)

        # Periodic SSH status refresh
        self._status_timer = QTimer(self)
        self._status_timer.timeout.connect(self._refresh_status_bar)
        self._status_timer.start(3000)

    # ------------------------------------------------------------------
    # Status bar helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _status_dot(label: str) -> QLabel:
        lbl = QLabel(f"● SSH {label}")
        lbl.setStyleSheet("color: #888;")
        return lbl

    def _refresh_status_bar(self):
        brain_connected = bool(
            self.ssh_brain and getattr(self.ssh_brain, "ssh", None)
        )
        cereb_connected = bool(
            self.ssh_cerebellum and getattr(self.ssh_cerebellum, "ssh", None)
        )

        self.lbl_ssh_brain.setStyleSheet(
            "color: #2da44e;" if brain_connected else "color: #cf222e;"
        )
        self.lbl_ssh_cereb.setStyleSheet(
            "color: #2da44e;" if cereb_connected else "color: #cf222e;"
        )

        model_str = self.robot_model_getter()
        self.lbl_model.setText(f"机型: {model_str}")
        new_model = self._parse_model(model_str)
        # 仅在机型发生变化时才重建卡片列表。
        # 定时器每 3 秒无条件重建会抹掉卡片的「运行中」状态与「上次执行」信息。
        if new_model != self.current_model:
            self.current_model = new_model
            self._refresh_script_list()

    # ------------------------------------------------------------------
    # Category nav
    # ------------------------------------------------------------------

    def _populate_categories(self):
        self.category_list.blockSignals(True)
        self.category_list.clear()
        all_item = QListWidgetItem(f"📁 {i18n.tr('全部脚本')} ({len(self.scripts)})")
        all_item.setData(_ItemRole, None)
        self.category_list.addItem(all_item)

        for cat in ScriptCategory:
            count = len([s for s in self.scripts if s.category == cat])
            icon = CATEGORY_ICONS.get(cat, "")
            label = CATEGORY_LABELS.get(cat, cat.value)
            item = QListWidgetItem(f"{icon} {i18n.tr(label)} ({count})")
            item.setData(_ItemRole, cat)
            self.category_list.addItem(item)

        self.category_list.setCurrentRow(0)
        self.category_list.blockSignals(False)

    def retranslate(self):
        """切换界面语言后刷新本页（第 89 章）。

        本页大半文案是拼接的（`📁 全部脚本 (24)`、`适用: … | 目标: …`、`上次执行: …`），
        `retranslate_tree` 只认「整条等于某个表项」的文本，改不了这些；
        而卡片的控件是每次刷新重建的 —— 所以这里重跑一次分类与列表即可。
        """
        try:
            cur_row = self.category_list.currentRow()
            self._populate_categories()
            if cur_row >= 0:
                self.category_list.setCurrentRow(cur_row)
            self._refresh_script_list()
            # 明细面板也要重画：标题/说明/机型行都是运行时拼接的，卡片重建不会碰它。
            cur = self._find_script(self._current_script_id) if self._current_script_id else None
            if cur is not None:
                self._show_detail(cur)
        except Exception:
            pass

    def _on_category_changed(self, row: int):
        item = self.category_list.item(row)
        if item is None:
            return
        cat = item.data(_ItemRole)
        self._refresh_script_list(category=cat)

    # ------------------------------------------------------------------
    # Search
    # ------------------------------------------------------------------

    def _on_search_changed(self, text: str):
        self._refresh_script_list()

    # ------------------------------------------------------------------
    # Script list (cards)
    # ------------------------------------------------------------------

    def _load_scripts(self):
        """Load scripts from JSON config."""
        try:
            with open(self.scripts_json, "r", encoding="utf-8") as f:
                data = json.load(f)
            self.scripts = [script_from_dict(d) for d in data.get("scripts", [])]
        except Exception as exc:
            self._term_append(f"[WARN] 加载脚本配置失败: {exc}", "err")
            self.scripts = []

    def _parse_model(self, model_str: str) -> Optional[RobotModel]:
        m = str(model_str or "").upper()
        if m == "WA1":
            return RobotModel.WA1
        if m in ("WA2", "WA2_LS"):
            return RobotModel.WA2
        if m == "I2":
            return RobotModel.I2
        if m == "I3":
            return RobotModel.I3
        return None

    def _refresh_script_list(self, category=None, search_text=None):
        """Rebuild script cards with optional filters."""
        # Clear existing cards
        for card in self.cards.values():
            card.setParent(None)
            card.deleteLater()
        self.cards.clear()

        # Current filters
        if category is None:
            row = self.category_list.currentRow()
            if row >= 0:
                item = self.category_list.item(row)
                if item:
                    category = item.data(_ItemRole)
        if search_text is None:
            search_text = self.search_box.text().strip().lower()

        # Filter
        filtered = []
        for s in self.scripts:
            if category is not None and s.category != category:
                continue
            if search_text:
                searchable = f"{s.title} {s.description} {' '.join(s.tags)}".lower()
                if search_text not in searchable:
                    continue
            filtered.append(s)

        # Build cards
        for script in filtered:
            card = ScriptCard(script, self)
            card.clicked.connect(self._on_card_clicked)
            card.execute_requested.connect(self._on_card_execute)
            self.cards[script.id] = card
            self.scroll_layout.addWidget(card)

        # Grey out unsupported models
        self._apply_model_filter()

    def _apply_model_filter(self):
        current = self.current_model
        for script_id, card in self.cards.items():
            script_obj = self._find_script(script_id)
            if current is None or script_obj is None:
                card.set_supported(True)
            else:
                card.set_supported(current in script_obj.supported_models)

    # ------------------------------------------------------------------
    # Card interaction
    # ------------------------------------------------------------------

    def _on_card_clicked(self, script_id: str):
        script = self._find_script(script_id)
        if script:
            self._show_detail(script)
            self.btn_execute.setEnabled(True)
            self.btn_copy.setEnabled(True)

    def _on_card_execute(self, script_id: str):
        script = self._find_script(script_id)
        if script:
            self._execute_script(script)

    def _find_script(self, script_id: str) -> Optional[ScriptItem]:
        for s in self.scripts:
            if s.id == script_id:
                return s
        return None

    # ------------------------------------------------------------------
    # Detail panel
    # ------------------------------------------------------------------

    def _show_detail(self, script: ScriptItem):
        self._current_script_id = script.id
        self.detail_title.setText(f"<b>{i18n.tr(script.title)}</b>")
        self.detail_desc.setText(_desc_display(script.description))
        self.detail_desc.setProperty("i18n_keep", False)
        # ⚠️ 命令体**永不翻译**（第 89 章决定）：这段文本会被「复制」按钮原样送进剪贴板、
        #    也会被 executor 拿去远端执行。中文只出现在 `echo "日志已保存至 …"` 这类
        #    输出文案里（全量 6 条），翻掉它换不来可读性，却可能改坏 `sed`/`echo` 的字面量。
        #    巡检工具据此跳过带 `i18n_keep` 属性的控件。
        self.detail_cmd.setPlainText(script.command_template)
        self.detail_cmd.setProperty("i18n_keep", True)
        model_str = ", ".join(m.value for m in script.supported_models)
        target = TARGET_LABELS.get(script.target, script.target.value)
        self.detail_meta.setText(
            f"{i18n.tr('适用机型')}: {model_str}   |   {i18n.tr('目标')}: {i18n.tr(target)}"
            f"   |   {i18n.tr('预估时长')}: {script.estimated_duration_sec}s"
        )

        # Clear old parameter widgets
        self._clear_param_area()

        # Add parameter widgets if needed
        if script.parameters:
            for param in script.parameters:
                row = QHBoxLayout()
                lbl = QLabel(f"{i18n.tr(param.label)}:")
                lbl.setFixedWidth(80)
                widget = self._make_param_widget(param)
                row.addWidget(lbl)
                row.addWidget(widget, 1)
                self.param_area.addLayout(row)

        # Update last-run info
        if script.last_run_time and script.last_run_status:
            emoji = STATUS_EMOJI.get(script.last_run_status, "")
            self.detail_meta.setText(
                self.detail_meta.text()
                + f"\n{i18n.tr('上次执行')}: {script.last_run_time}"
                  f" | {emoji} {i18n.tr(script.last_run_status.value)}"
            )

    def _make_param_widget(self, param):
        from PyQt6.QtWidgets import QDateTimeEdit, QLineEdit, QComboBox
        from datetime import datetime

        if param.param_type == "datetime":
            w = QDateTimeEdit()
            w.setCalendarPopup(True)
            w.setDisplayFormat("yyyy-MM-dd HH:mm:ss")
            w.setDateTime(datetime.now())
            return w
        if param.param_type == "choice" and param.choices:
            w = QComboBox()
            w.addItems(param.choices)
            return w
        w = QLineEdit()
        w.setPlaceholderText(param.label)
        return w

    def _clear_param_area(self):
        while self.param_area.count():
            item = self.param_area.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
            elif item.layout():
                while item.layout().count():
                    sub = item.layout().takeAt(0)
                    if sub.widget():
                        sub.widget().deleteLater()

    # ------------------------------------------------------------------
    # Execute
    # ------------------------------------------------------------------

    def _on_execute(self):
        # Find currently selected script from detail panel
        script = self._find_script(self._current_script_id) if self._current_script_id else None
        if script is not None:
            self._execute_script(script)

    def _execute_script(self, script: ScriptItem):
        # Check model support
        current = self.current_model
        if current and current not in script.supported_models:
            self._term_append(f"[WARN] 当前机型 {current.value} 不支持此脚本", "err")
            return

        # Check SSH
        if script.target == TargetSystem.BRAIN:
            if not self.ssh_brain or not getattr(self.ssh_brain, "ssh", None):
                self._term_append("[ERR] SSH 大脑未连接，请先在「连接」页建立连接", "err")
                return
        else:
            if not self.ssh_cerebellum or not getattr(self.ssh_cerebellum, "ssh", None):
                self._term_append("[ERR] SSH 小脑未连接，请先在「连接」页建立连接", "err")
                return

        # Collect params
        params = self._collect_params(script)
        if params is None:
            # Open dialog for parameters
            dlg = ParameterDialog(script, self)
            if dlg.exec() != QDialog.DialogCode.Accepted:
                return
            params = dlg.get_values()

        # Execute
        self.active_log_id = self.executor.execute(
            script,
            params,
            device_name="Unknown",
            device_ip="",
            # 机型用于替换脚本模板里的 {robot_model}（如「1. 上电命令」按机型选不同远端脚本）
            robot_model=current.value if current else "",
        )

        if self.active_log_id:
            # Update UI for running state
            self.btn_execute.setVisible(False)
            self.btn_stop.setVisible(True)
            self.btn_stop.setEnabled(True)

            if script.id in self.cards:
                self.cards[script.id].set_running(True)

    def _collect_params(self, script: ScriptItem) -> Optional[Dict[str, str]]:
        """Try to collect params from the detail panel; return None if any are missing."""
        if not script.parameters:
            return {}
        params = {}
        layout = self.param_area
        for i in range(layout.count()):
            item = layout.itemAt(i)
            if item and item.layout():
                h = item.layout()
                if h.count() >= 2:
                    widget = h.itemAt(1).widget()
                    if widget:
                        # Find corresponding param
                        param = script.parameters[i]
                        if hasattr(widget, "dateTime"):
                            params[param.name] = widget.dateTime().toString("yyyy-MM-dd HH:mm:ss")
                        elif hasattr(widget, "currentText"):
                            params[param.name] = widget.currentText()
                        elif hasattr(widget, "text"):
                            params[param.name] = widget.text()
        # Check if all required params are filled
        for p in script.parameters:
            if p.required and p.name not in params:
                return None
        return params if params else None

    def _on_stop(self):
        if self.active_log_id:
            self.executor.stop(self.active_log_id)
            self.btn_execute.setVisible(True)
            self.btn_stop.setVisible(False)
            self.btn_stop.setEnabled(False)

    def _on_copy(self):
        from PyQt6.QtWidgets import QApplication
        app = QApplication.instance()
        if app:
            app.clipboard().setText(self.detail_cmd.toPlainText())
            self._term_append("📋 命令已复制到剪贴板", "info")

    # ------------------------------------------------------------------
    # Executor signals
    # ------------------------------------------------------------------

    def _on_output_line(self, text: str, type_: str):
        self._term_append(text, type_)

    def _on_execution_finished(self, log_id: str, status: str, duration: float):
        self.btn_execute.setVisible(True)
        self.btn_stop.setVisible(False)
        self.btn_stop.setEnabled(False)
        self.active_log_id = None

        # 通过 log_id 找到本次执行记录，再据此定位对应脚本卡片。
        # 注意：self.executor._logs 的键是 log_id，而 self.cards 的键是 script_id，
        # 旧代码直接用 script_id 去查 _logs 永远匹配不到，导致卡片运行态无法复位。
        log = self.executor._logs.get(log_id)
        if log is not None:
            card = self.cards.get(log.script_id)
            if card is not None:
                card.set_running(False)
                card.update_last_run(log)

            # 同步脚本自身的「上次执行」信息
            for s in self.scripts:
                if s.id == log.script_id:
                    s.last_run_time = log.start_time.strftime("%Y-%m-%d %H:%M")
                    s.last_run_status = log.status
                    break

        self._refresh_stats()

    # ------------------------------------------------------------------
    # Terminal
    # ------------------------------------------------------------------

    def _term_append(self, text: str, type_: str = "out"):
        text = i18n.tr_runtime(text)      # 第 89 章：终端输出也跟界面语言走
        colors = {
            "cmd": "#58a6ff",
            "out": "#e6edf3",
            "err": "#f85149",
            "info": "#39c5cf",
            "done": "#3fb950",
        }
        color = colors.get(type_, "#e6edf3")
        timestamp = time.strftime("%H:%M:%S")
        html = f'<span style="color:#8b949e;">[{timestamp}]</span> <span style="color:{color};">{text}</span><br>'
        self.terminal.insertHtml(html)
        if self.chk_auto_scroll.isChecked():
            self.terminal.moveCursor(QTextCursor.MoveOperation.End)

    def _term_clear(self):
        self.terminal.clear()

    def _term_save(self):
        from PyQt6.QtWidgets import QFileDialog
        path, _ = QFileDialog.getSaveFileName(
            self, "保存终端输出",
            f"terminal_{time.strftime('%Y%m%d_%H%M%S')}.txt",
            "TXT Files (*.txt)",
        )
        if path:
            with open(path, "w", encoding="utf-8") as f:
                f.write(self.terminal.toPlainText())

    # ------------------------------------------------------------------
    # History
    # ------------------------------------------------------------------

    def _show_history(self):
        logs = self.executor.get_all_logs()
        if not logs:
            self._term_append("📭 暂无执行历史", "info")
            return
        dlg = ExecutionHistoryDialog(logs, self)
        dlg.exec()

    def _refresh_stats(self):
        logs = self.executor.get_all_logs()
        running = sum(1 for l in logs if l.status == ExecutionStatus.RUNNING)
        success = sum(1 for l in logs if l.status == ExecutionStatus.SUCCESS)
        failed = sum(1 for l in logs if l.status == ExecutionStatus.FAILED)
        self.lbl_stats.setText(f"运行中: {running} | 已完成: {success} | 失败: {failed}")


# ------------------------------------------------------------------
# ScriptCard widget
# ------------------------------------------------------------------

class ScriptCard(QFrame):
    """A single script card in the scrollable list."""

    clicked = pyqtSignal(str)        # script_id
    execute_requested = pyqtSignal(str)  # script_id

    def __init__(self, script: ScriptItem, parent=None):
        super().__init__(parent)
        self.script = script
        self._running = False
        self._supported = True
        self.setFrameShape(_FrameShape)
        self.setStyleSheet(
            "QFrame { background: #ffffff; border: 1px solid #e1e4e8; border-radius: 8px; margin: 4px; padding: 8px; }"
            "QFrame:hover { border: 1px solid #0969da; }"
        )
        self._build_ui()

    def _build_ui(self):
        layout = QVBoxLayout(self)
        layout.setSpacing(4)

        # Title row
        title_row = QHBoxLayout()
        cat_icon = CATEGORY_ICONS.get(self.script.category, "")
        title_lbl = QLabel(f"{cat_icon} {i18n.tr(self.script.title)}")
        title_lbl.setStyleSheet("font-weight: bold; font-size: 13px;")
        title_row.addWidget(title_lbl)
        title_row.addStretch()

        self.run_btn = QPushButton("▶")
        self.run_btn.setFixedSize(32, 28)
        self.run_btn.setToolTip(i18n.tr("执行"))
        self.run_btn.clicked.connect(lambda: self.execute_requested.emit(self.script.id))
        title_row.addWidget(self.run_btn)
        layout.addLayout(title_row)

        # Description（只用于显示，整段过运行时翻译）
        desc_text = self.script.description or ""
        desc = QLabel(_desc_display(desc_text))
        desc.setWordWrap(True)
        desc.setStyleSheet("color: #666; font-size: 11px;")
        layout.addWidget(desc)

        # Command preview
        cmd_frame = QFrame()
        cmd_frame.setStyleSheet("background: #f6f8fa; border-radius: 4px;")
        cmd_layout = QVBoxLayout(cmd_frame)
        cmd_layout.setContentsMargins(6, 4, 6, 4)
        cmd_label = QLabel(f"$ {self.script.command_template}")
        cmd_label.setProperty("i18n_keep", True)      # 命令体永不翻译，见 _show_detail
        cmd_label.setFont(QFont("Courier New", 9))
        cmd_label.setStyleSheet("color: #555;")
        cmd_label.setWordWrap(True)
        cmd_layout.addWidget(cmd_label)
        layout.addWidget(cmd_frame)

        # Meta row
        model_str = ", ".join(m.value for m in self.script.supported_models)
        target = TARGET_LABELS.get(self.script.target, self.script.target.value)
        meta = QLabel(f"{i18n.tr('适用')}: {model_str} | {i18n.tr('目标')}: {i18n.tr(target)}")
        meta.setStyleSheet("color: #888; font-size: 10px;")
        layout.addWidget(meta)

        # Last run
        self.last_run_lbl = QLabel(f"{i18n.tr('上次执行')}: {i18n.tr('未执行')}")
        self.last_run_lbl.setStyleSheet("color: #aaa; font-size: 10px;")
        # 卡片被重建（切换分类/搜索/机型）时，恢复该脚本的上次执行信息
        if self.script.last_run_time and self.script.last_run_status:
            _emoji = STATUS_EMOJI.get(self.script.last_run_status, "")
            self.last_run_lbl.setText(
                f"{i18n.tr('上次执行')}: {self.script.last_run_time} | {_emoji} {i18n.tr(self.script.last_run_status.value)}"
            )
            self.last_run_lbl.setStyleSheet("color: #666; font-size: 10px;")
        layout.addWidget(self.last_run_lbl)

        # Progress bar (hidden by default)
        from PyQt6.QtWidgets import QProgressBar
        self.progress = QProgressBar()
        self.progress.setTextVisible(False)
        self.progress.setFixedHeight(4)
        self.progress.setStyleSheet(
            "QProgressBar { border: none; background: #e1e4e8; border-radius: 2px; }"
            "QProgressBar::chunk { background: #0969da; border-radius: 2px; }"
        )
        self.progress.setVisible(False)
        layout.addWidget(self.progress)

        # Click handler
        self._click_handler = None

    def mousePressEvent(self, event):
        self.clicked.emit(self.script.id)
        super().mousePressEvent(event)

    def set_running(self, running: bool):
        self._running = running
        if running:
            self.setStyleSheet(
                "QFrame { background: #ffffff; border: 2px solid #0969da; border-radius: 8px; margin: 4px; padding: 8px; }"
            )
            self.run_btn.setText("⏹")
            self.run_btn.setEnabled(True)
            self.progress.setVisible(True)
        else:
            self._update_style()
            self.run_btn.setText("▶")
            self.progress.setVisible(False)

    def set_supported(self, supported: bool):
        self._supported = supported
        self._update_style()
        self.run_btn.setEnabled(supported)
        self.run_btn.setToolTip("" if supported else "当前机型不支持")
        if not supported:
            self.setStyleSheet(
                "QFrame { background: #f0f0f0; border: 1px solid #e1e4e8; border-radius: 8px; margin: 4px; padding: 8px; opacity: 0.6; }"
            )

    def _update_style(self):
        if self._running:
            return  # handled by set_running
        if not self._supported:
            return  # handled by set_supported
        self.setStyleSheet(
            "QFrame { background: #ffffff; border: 1px solid #e1e4e8; border-radius: 8px; margin: 4px; padding: 8px; }"
            "QFrame:hover { border: 1px solid #0969da; }"
        )

    def update_last_run(self, log):
        emoji = STATUS_EMOJI.get(log.status, "")
        ts = log.start_time.strftime("%Y-%m-%d %H:%M")
        self.last_run_lbl.setText(f"{i18n.tr('上次执行')}: {ts} | {emoji} {i18n.tr(log.status.value)}")
        self.script.last_run_time = ts
        self.script.last_run_status = log.status
