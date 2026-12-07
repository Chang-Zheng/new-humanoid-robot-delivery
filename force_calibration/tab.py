"""Wrist Force Calibration tab — wizard-style with 4 steps."""

from __future__ import annotations

import os
import time
from pathlib import Path
from typing import Callable, Dict, Optional

from PyQt6.QtCore import Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QFont, QTextCursor
from PyQt6.QtWidgets import (
    QCheckBox,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from core import i18n
from force_calibration.executor import ForceCalibrator
from force_calibration.models import (
    PHASE_LABELS,
    ExecPhase,
)


class ForceCalibrationTab(QWidget):
    """Main tab widget for Wrist Force Calibration.

    Parameters
    ----------
    ssh_brain : SshSftpClient | None
        Brain (Orin) SSH client.
    ssh_cerebellum : SshSftpClient | None
        Cerebellum (PICO) SSH client.
    password_getters : dict[str, callable] | None
        {"brain": fn, "cerebellum": fn} returning password strings.
    """

    # Thread-safe signals for cross-thread UI updates
    install_finished_signal = pyqtSignal(bool)
    term_append_signal = pyqtSignal(str, str)
    install_btn_enabled_signal = pyqtSignal(bool, str)

    # 步骤进度条配色：与主窗口「硬件配置」页 BG / BORDER / ACCENT / GREEN 同值。
    # 本文件是独立模块，不 import main_window（会循环导入），故就地留一份。
    _C_BG = "#ffffff"
    _C_BORDER = "#e2e8f0"
    _C_TEXT = "#1e293b"
    _C_ACCENT = "#1d4ed8"
    _C_GREEN = "#16a34a"
    _STEP_TITLES = ["软件包准备", "安装到小脑", "执行标定", "结果保存"]

    def __init__(
        self,
        ssh_brain,
        ssh_cerebellum,
        password_getters: Optional[Dict[str, Callable[[], str]]] = None,
    ):
        super().__init__()
        self.ssh_brain = ssh_brain
        self.ssh_cerebellum = ssh_cerebellum
        self.password_getters = password_getters or {}
        self.calibrator = ForceCalibrator(
            ssh_brain, ssh_cerebellum, self.password_getters
        )
        self.selected_zip_path = ""
        self.install_done = False
        self.current_step = 0

        self._build_ui()
        self._wire_signals()

    # ------------------------------------------------------------------
    # UI Construction
    # ------------------------------------------------------------------

    def _build_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(6, 6, 6, 6)
        root.setSpacing(4)

        # --- Top status bar ---
        top_bar = QHBoxLayout()
        self.lbl_brain = self._status_dot("大脑")
        self.lbl_cereb = self._status_dot("小脑")
        top_bar.addWidget(self.lbl_brain)
        top_bar.addWidget(self.lbl_cereb)
        top_bar.addStretch()
        root.addLayout(top_bar)

        # --- 横向步骤进度条（与「硬件配置」页同一口径，第 123 章）---
        # 原来左侧是 140px 竖排 QListWidget：吃掉内容宽度，又与底部按钮重复。
        root.addWidget(self._build_step_indicator())

        # --- Horizontal splitter: center content | right status + terminal ---
        from PyQt6.QtWidgets import QSplitter
        splitter = QSplitter(Qt.Orientation.Horizontal)

        # Center: step content (stacked)
        center = QWidget()
        center_layout = QVBoxLayout(center)
        center_layout.setContentsMargins(0, 0, 0, 0)

        self.stacked = QStackedWidget()

        # Step 1: Package
        self.step1 = self._build_step1()
        self.stacked.addWidget(self.step1)

        # Step 2: Install
        self.step2 = self._build_step2()
        self.stacked.addWidget(self.step2)

        # Step 3: Execute
        self.step3 = self._build_step3()
        self.stacked.addWidget(self.step3)

        # Step 4: Save
        self.step4 = self._build_step4()
        self.stacked.addWidget(self.step4)

        center_layout.addWidget(self.stacked)
        splitter.addWidget(center)

        # Right: status panel + terminal
        right = QWidget()
        right_layout = QVBoxLayout(right)
        right_layout.setContentsMargins(0, 0, 0, 0)
        right_layout.setSpacing(4)

        # Status panel
        status_frame = QFrame()
        status_frame.setFrameShape(QFrame.Shape.StyledPanel)
        status_frame.setStyleSheet("QFrame { background: #f8f9fa; border-radius: 6px; }")
        status_layout = QVBoxLayout(status_frame)

        status_layout.addWidget(QLabel("<b>执行状态</b>"))
        self.auto_steps = QListWidget()
        self.auto_steps.addItem("⏳ 标定执行: 等待中...")
        status_layout.addWidget(self.auto_steps)
        right_layout.addWidget(status_frame, 0)

        # Terminal
        terminal_frame = QFrame()
        terminal_frame.setFrameShape(QFrame.Shape.StyledPanel)
        term_layout = QVBoxLayout(terminal_frame)
        term_toolbar = QHBoxLayout()
        self.btn_term_clear = QPushButton("清空")
        self.chk_auto_scroll = QCheckBox("自动滚动")
        self.chk_auto_scroll.setChecked(True)
        term_toolbar.addWidget(self.btn_term_clear)
        term_toolbar.addStretch()
        term_toolbar.addWidget(self.chk_auto_scroll)
        term_layout.addLayout(term_toolbar)

        from PyQt6.QtGui import QFont
        self.terminal = _TextEdit()
        self.terminal.setReadOnly(True)
        self.terminal.setFont(QFont("Courier New", 10))
        self.terminal.setStyleSheet("background-color: #0d1117; color: #e6edf3;")
        self.terminal.setMinimumHeight(200)
        term_layout.addWidget(self.terminal)
        right_layout.addWidget(terminal_frame, 1)

        splitter.addWidget(right)

        # 去掉左侧列表后只剩两栏：内容区吃宽度、右侧固定
        splitter.setStretchFactor(0, 1)
        splitter.setStretchFactor(1, 0)

        # Set fixed width for right panel
        # Use minimum/maximum width instead of fixed to allow some flexibility
        right.setMinimumWidth(380)
        right.setMaximumWidth(500)

        root.addWidget(splitter, 1)

        # Navigation buttons at bottom（与硬件配置页 / 关节标零页同布局：
        # 左「上一步」、中「步骤 n / 4」、右「下一步」）
        nav_btn_row = QHBoxLayout()
        self.btn_prev = QPushButton("← 上一步")
        self.btn_prev.setEnabled(False)
        self.lbl_step_info = QLabel("")
        self.lbl_step_info.setStyleSheet(f"font-size:11px;color:{self._C_TEXT};")
        self.btn_next = QPushButton("下一步 →")
        nav_btn_row.addWidget(self.btn_prev)
        nav_btn_row.addStretch()
        nav_btn_row.addWidget(self.lbl_step_info)
        nav_btn_row.addStretch()
        nav_btn_row.addWidget(self.btn_next)
        root.addLayout(nav_btn_row)

        # Connections
        self.btn_prev.clicked.connect(self._prev_step)
        self.btn_next.clicked.connect(self._next_step)
        self.btn_term_clear.clicked.connect(self._term_clear)
        self._go_to_step(0)

    def _build_step_indicator(self):
        """横向进度条：数字圆点 + 标题 + 连接线（取自硬件配置页 `_build_hw_step_indicator`）。"""
        indicator = QFrame()
        indicator.setStyleSheet(
            f"background:{self._C_BG};border-bottom:1px solid {self._C_BORDER};")
        lay = QHBoxLayout(indicator)
        lay.setContentsMargins(10, 8, 10, 8)
        lay.setSpacing(8)
        self.step_dots = []
        titles = list(self._STEP_TITLES)
        for i, title in enumerate(titles):
            circle = QFrame()
            circle.setFixedSize(24, 24)
            circle.setStyleSheet(self._dot_style(i + 1, 1))
            cl = QVBoxLayout(circle)
            cl.setContentsMargins(0, 0, 0, 0)
            num = QLabel(str(i + 1))
            num.setAlignment(Qt.AlignmentFlag.AlignCenter)
            num.setStyleSheet("font-size:11px;font-weight:700;color:#ffffff;")
            cl.addWidget(num)
            self.step_dots.append((circle, num))
            lay.addWidget(circle)
            tl = QLabel(i18n.tr(title))
            tl.setStyleSheet(f"font-size:11px;font-weight:500;color:{self._C_TEXT};")
            lay.addWidget(tl)
            if i < len(titles) - 1:
                ln = QFrame()
                ln.setFixedHeight(2)
                ln.setStyleSheet(f"background:{self._C_BORDER};")
                lay.addWidget(ln, 1)
        return indicator

    def _dot_style(self, step_num: int, current: int) -> str:
        """当前步=蓝、已完成=绿打勾、未到=灰。"""
        if step_num == current:
            return f"background:{self._C_ACCENT};border-radius:12px;"
        if step_num < current:
            return f"background:{self._C_GREEN};border-radius:12px;"
        return f"background:{self._C_BORDER};border-radius:12px;"

    @staticmethod
    def _status_dot(label: str) -> QLabel:
        lbl = QLabel(f"● SSH {label}")
        lbl.setStyleSheet("color: #888;")
        return lbl

    def refresh_connection_status(self):
        """Update the SSH connection status indicators."""
        brain_ok = bool(self.ssh_brain and getattr(self.ssh_brain, "ssh", None))
        cereb_ok = bool(self.ssh_cerebellum and getattr(self.ssh_cerebellum, "ssh", None))
        
        if brain_ok:
            self.lbl_brain.setText("● SSH 大脑 已连接")
            self.lbl_brain.setStyleSheet("color: #3fb950;")
        else:
            self.lbl_brain.setText("● SSH 大脑 未连接")
            self.lbl_brain.setStyleSheet("color: #888;")
        
        if cereb_ok:
            self.lbl_cereb.setText("● SSH 小脑 已连接")
            self.lbl_cereb.setStyleSheet("color: #3fb950;")
        else:
            self.lbl_cereb.setText("● SSH 小脑 未连接")
            self.lbl_cereb.setStyleSheet("color: #888;")

    # ------------------------------------------------------------------
    # Step panels
    # ------------------------------------------------------------------

    def _build_step1(self) -> QWidget:
        w = QWidget()
        layout = QVBoxLayout(w)

        layout.addWidget(QLabel("<b>Step 1/4  软件包准备</b>"))
        layout.addWidget(QLabel("请选择六维力标定软件包（wrist_force_control.zip）"))

        # File selector
        file_row = QHBoxLayout()
        self.pkg_path_edit = QLineEdit()
        self.pkg_path_edit.setPlaceholderText("选择 wrist_force_control.zip...")
        self.btn_browse = QPushButton("浏览...")
        file_row.addWidget(self.pkg_path_edit)
        file_row.addWidget(self.btn_browse)
        layout.addLayout(file_row)

        # File info
        self.file_info = QLabel("文件信息：\n  未选择文件")
        self.file_info.setStyleSheet("color: #666; font-size: 12px;")
        layout.addWidget(self.file_info)

        layout.addStretch()

        self.btn_browse.clicked.connect(self._browse_pkg)
        self.pkg_path_edit.textChanged.connect(self._on_pkg_path_changed)
        return w

    def _build_step2(self) -> QWidget:
        w = QWidget()
        layout = QVBoxLayout(w)

        layout.addWidget(QLabel("<b>Step 2/4  安装到小脑</b>"))

        self.install_target = QLabel("目标设备: --")
        layout.addWidget(self.install_target)

        layout.addWidget(QLabel("\n安装步骤:"))

        self.install_steps_list = QListWidget()
        self.install_steps_list.addItem("① 创建 catkin_ws")
        self.install_steps_list.addItem("② 上传软件包")
        self.install_steps_list.addItem("③ 解压软件包")
        self.install_steps_list.addItem("④ 执行安装脚本")
        self.install_steps_list.addItem("⑤ catkin_make + 验证")
        layout.addWidget(self.install_steps_list)

        # Install progress bar
        from PyQt6.QtWidgets import QProgressBar
        self.install_progress = QProgressBar()
        self.install_progress.setTextVisible(True)
        layout.addWidget(self.install_progress)

        self.btn_install = QPushButton("📦 开始安装")
        self.btn_install.setStyleSheet(
            "background-color: #0969da; color: white; font-weight: bold; padding: 8px; border-radius: 4px;"
        )
        layout.addWidget(self.btn_install)

        layout.addStretch()

        self.btn_install.clicked.connect(self._do_install)
        return w

    def _build_step3(self) -> QWidget:
        w = QWidget()
        layout = QVBoxLayout(w)

        layout.addWidget(QLabel("<b>Step 3/4  执行标定</b>"))

        # Safety hint
        safety_frame = QFrame()
        safety_frame.setStyleSheet(
            "QFrame { background: #fff8c5; border: 2px solid #d4a017; border-radius: 8px; padding: 12px; }"
        )
        safety_layout = QVBoxLayout(safety_frame)

        warning_title = QLabel("⚠️ 安全提示")
        warning_title.setStyleSheet("font-size: 16px; font-weight: bold; color: #9a6700;")
        safety_layout.addWidget(warning_title)

        warning_text = QLabel(
            "标定脚本会自动进入示教模式并引导您将双臂\n"
            "调整到标定固定位置，请确保周围区域已清空。\n\n"
            "脚本执行流程：\n"
            "  1. 自动进入示教模式\n"
            "  2. 提示您手动调整双臂到安全位置\n"
            "  3. 您确认到位后，脚本自动继续执行六维力数据采集"
        )
        warning_text.setStyleSheet("font-size: 13px; color: #5a4300;")
        safety_layout.addWidget(warning_text)

        # Main action button
        self.btn_calibrate = QPushButton("✅ 确认周围已清空，开始标定")
        self.btn_calibrate.setStyleSheet(
            "background-color: #2da44e; color: white; font-weight: bold; font-size: 14px; padding: 10px; border-radius: 6px;"
        )
        safety_layout.addWidget(self.btn_calibrate)

        # 停止标定 / 碰撞恢复
        ctrl_row = QHBoxLayout()
        self.btn_stop_calibration = QPushButton("⏹️ 停止标定")
        self.btn_stop_calibration.setEnabled(False)
        self.btn_stop_calibration.setStyleSheet(
            "background-color: #ffffff; color: #24292f; border: 1px solid #d0d7de; "
            "font-weight: bold; font-size: 13px; padding: 8px; border-radius: 6px;"
        )
        self.btn_stop_calibration.clicked.connect(self._on_stop_calibration_clicked)
        ctrl_row.addWidget(self.btn_stop_calibration)

        self.btn_recover = QPushButton("🛠️ 碰撞恢复")
        self.btn_recover.setStyleSheet(
            "background-color: #ffffff; color: #24292f; border: 1px solid #d0d7de; "
            "font-weight: bold; font-size: 13px; padding: 8px; border-radius: 6px;"
        )
        self.btn_recover.clicked.connect(self._on_recover_clicked)
        ctrl_row.addWidget(self.btn_recover)
        safety_layout.addLayout(ctrl_row)
        layout.addWidget(safety_frame)

        layout.addStretch()

        self.btn_calibrate.clicked.connect(self._on_calibrate_clicked)
        return w

    def _build_step4(self) -> QWidget:
        w = QWidget()
        layout = QVBoxLayout(w)

        layout.addWidget(QLabel("<b>Step 4/4  结果保存</b>"))

        self.lbl_result_status = QLabel(i18n.tr("标定结果: --"))
        layout.addWidget(self.lbl_result_status)

        layout.addWidget(QLabel("\n远程结果文件:"))
        self.remote_files = QListWidget()
        self.remote_files.setMaximumHeight(150)
        layout.addWidget(self.remote_files)

        layout.addWidget(QLabel("\n本地保存路径:"))
        save_row = QHBoxLayout()
        self.save_path_edit = QLineEdit()
        self.save_path_edit.setPlaceholderText("选择本地保存路径...")
        self.btn_save_browse = QPushButton("浏览...")
        save_row.addWidget(self.save_path_edit)
        save_row.addWidget(self.btn_save_browse)
        layout.addLayout(save_row)

        self.btn_download = QPushButton("📥 下载全部结果")
        self.btn_download.setEnabled(False)
        layout.addWidget(self.btn_download)

        layout.addStretch()

        self.btn_save_browse.clicked.connect(self._browse_save_path)
        self.btn_download.clicked.connect(self._do_download)
        return w

    # ------------------------------------------------------------------
    # Signal wiring
    # ------------------------------------------------------------------

    def _wire_signals(self):
        self.calibrator.phase_changed.connect(self._on_phase_changed)
        self.calibrator.progress.connect(self._on_progress)
        self.calibrator.output_line.connect(self._term_append)
        self.calibrator.recovered.connect(self._on_recovered)
        self.calibrator.completed.connect(self._on_completed)
        self.calibrator.install_progress.connect(self._on_install_progress)

        # Thread-safe signal connections for worker thread → main thread
        self.install_finished_signal.connect(self._on_install_finished, Qt.ConnectionType.QueuedConnection)
        self.term_append_signal.connect(self._term_append, Qt.ConnectionType.QueuedConnection)
        self.install_btn_enabled_signal.connect(self._set_install_btn_state, Qt.ConnectionType.QueuedConnection)

    # ------------------------------------------------------------------
    # Navigation
    # ------------------------------------------------------------------

    def _go_to_step(self, step: int):
        self.current_step = step
        self.stacked.setCurrentIndex(step)
        # 进度条：当前步蓝、已完成绿打勾（与硬件配置页步骤指示器一致）
        for i, (circle, num) in enumerate(getattr(self, "step_dots", []), 1):
            circle.setStyleSheet(self._dot_style(i, step + 1))
            num.setText("✓" if i - 1 < step else str(i))
        if hasattr(self, "lbl_step_info"):
            self.lbl_step_info.setText(f"步骤 {step + 1} / 4")
        self.btn_prev.setEnabled(step > 0)
        last = (step >= 3)
        self.btn_next.setEnabled(not last)
        self.btn_next.setText("✓ 已完成" if last else "下一步 →")

        # Refresh step-specific info
        if step == 1:
            self._refresh_install_target()
        elif step == 3:
            self._refresh_remote_files()

    def _next_step(self):
        if self.current_step < 3:
            self._go_to_step(self.current_step + 1)

    def _prev_step(self):
        if self.current_step > 0:
            self._go_to_step(self.current_step - 1)

    # ------------------------------------------------------------------
    # Step 1: Package
    # ------------------------------------------------------------------

    def _browse_pkg(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "选择六维力标定软件包",
            "", "ZIP Files (*.zip);;All Files (*)",
        )
        if path:
            self.pkg_path_edit.setText(path)

    def _on_pkg_path_changed(self, path: str):
        path = path.strip()
        if path and os.path.isfile(path):
            size = os.path.getsize(path)
            size_str = f"{size / (1024 * 1024):.1f} MB" if size > 1024 * 1024 else f"{size / 1024:.1f} KB"
            mtime = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(os.path.getmtime(path)))
            self.file_info.setText(
                f"文件信息:\n"
                f"  • 文件名: {os.path.basename(path)}\n"
                f"  • 大小: {size_str}\n"
                f"  • 修改时间: {mtime}\n"
                f"  • ✅ 文件有效"
            )
            self.selected_zip_path = path
        else:
            self.file_info.setText("文件信息:\n  未选择文件")
            self.selected_zip_path = ""

    # ------------------------------------------------------------------
    # Step 2: Install
    # ------------------------------------------------------------------

    def _refresh_install_target(self):
        cereb_connected = bool(
            self.ssh_cerebellum and getattr(self.ssh_cerebellum, "ssh", None)
        )
        if cereb_connected:
            self.install_target.setText(
                f"{i18n.tr('目标设备')}: {i18n.tr('PICO (小脑)')} ● {i18n.tr('已连接')}")
            self.install_target.setStyleSheet("color: #2da44e;")
        else:
            self.install_target.setText(
                f"{i18n.tr('目标设备')}: {i18n.tr('PICO (小脑)')} ● {i18n.tr('未连接')}")
            self.install_target.setStyleSheet("color: #cf222e;")

    def _do_install(self):
        if not self.selected_zip_path:
            self._term_append("[ERR] 请先在 Step 1 选择软件包", "err")
            return

        # 检测远程是否有同名文件
        upload_new = True
        if self.ssh_cerebellum and getattr(self.ssh_cerebellum, "sftp", None):
            try:
                # 解析远程路径
                out, _ = self.ssh_cerebellum.run("echo $HOME")
                remote_home = out.strip().split("\n")[-1] if out else "/home/nav01"
                remote_zip = f"{remote_home}/catkin_ws/wrist_force_control.zip"
                self.ssh_cerebellum.sftp.stat(remote_zip)
                # 文件存在，弹窗询问
                reply = QMessageBox.question(
                    self,
                    "检测到同名软件包",
                    f"远程设备已存在同名安装包：\n{remote_zip}\n\n是否继续安装？",
                    QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                    QMessageBox.StandardButton.No,
                )
                if reply == QMessageBox.StandardButton.Yes:
                    # 是，继续安装 -> 覆盖上传
                    upload_new = True
                    self._term_append("用户选择: 覆盖上传新软件包", "info")
                else:
                    # 否，使用原有软件包 -> 跳过上传
                    upload_new = False
                    self._term_append("用户选择: 使用远程原有软件包", "info")
            except Exception:
                # 文件不存在或检测失败，正常上传
                upload_new = True
        else:
            self._term_append("[WARN] 小脑未连接，无法检测远程文件", "err")

        self.btn_install.setEnabled(False)
        self.btn_install.setText("🔄 安装中...")
        # Reset steps
        for i in range(self.install_steps_list.count()):
            item = self.install_steps_list.item(i)
            item.setText(item.text().replace("✅", "  ").replace("❌", "  "))
        import threading
        def worker():
            try:
                success = self.calibrator.install_package(self.selected_zip_path, upload_new=upload_new)
                # Use signals for thread-safe UI updates
                self.install_finished_signal.emit(success)
            except Exception as e:
                self.term_append_signal.emit(f"[ERR] 安装失败: {e}", "err")
                self.install_btn_enabled_signal.emit(True, "📦 开始安装")
        threading.Thread(target=worker, daemon=True).start()

    def _set_install_btn_state(self, enabled: bool, text: str):
        """Set install button state (thread-safe via signal)."""
        self.btn_install.setEnabled(enabled)
        self.btn_install.setText(text)

    def _on_install_finished(self, success):
        self.install_done = success
        self.btn_install.setEnabled(True)
        self.btn_install.setText("📦 重新安装" if success else "📦 开始安装")
        self.install_progress.setValue(100 if success else 0)
        if success:
            for i in range(self.install_steps_list.count()):
                item = self.install_steps_list.item(i)
                item.setText(f"✅ {item.text().split(' ', 1)[1] if ' ' in item.text() else item.text()}")
            self._term_append("✅ 安装完成，可进入下一步", "done")

    def _on_install_progress(self, label: str, percent: int):
        self.install_progress.setValue(percent)
        # Update corresponding step item
        for i in range(self.install_steps_list.count()):
            item = self.install_steps_list.item(i)
            text = item.text()
            if label in text:
                if percent == 100:
                    item.setText(f"✅ {text.split(' ', 1)[1] if ' ' in text else text}")
                elif percent > 0:
                    item.setText(f"🔄 {text.split(' ', 1)[1] if ' ' in text else text}")

    # ------------------------------------------------------------------
    # Step 3: Execute
    # ------------------------------------------------------------------

    def _on_calibrate_clicked(self):
        cereb_ok = bool(self.ssh_cerebellum and getattr(self.ssh_cerebellum, "ssh", None))
        if not cereb_ok:
            self._term_append("[ERR] 请先连接 SSH 小脑", "err")
            return

        self.btn_calibrate.setEnabled(False)
        self.btn_calibrate.setText("🔄 标定执行中...")
        self.btn_calibrate.setStyleSheet(
            "background-color: #888; color: white; font-weight: bold; font-size: 14px; padding: 10px; border-radius: 6px;"
        )
        self.calibrator.start_calibration()
        self.btn_stop_calibration.setEnabled(True)

    def _on_stop_calibration_clicked(self):
        """停止正在执行的标定。"""
        self.calibrator.stop_calibration()
        self.btn_stop_calibration.setEnabled(False)
        self.btn_calibrate.setEnabled(True)
        self.btn_calibrate.setText("✅ 确认周围已清空，开始标定")
        self.btn_calibrate.setStyleSheet(
            "background-color: #2da44e; color: white; font-weight: bold; font-size: 14px; padding: 10px; border-radius: 6px;"
        )
        self._update_auto_step(0, "⏹️", "标定执行: 已停止")

    def _on_recover_clicked(self):
        """执行碰撞恢复（重置保护 → 关闭示教 → 归位），需二次确认。"""
        reply = QMessageBox.question(
            self,
            "碰撞恢复",
            "将执行：重置保护状态 → 关闭示教模式 → 双臂归位。\n请确认周围已清空，是否继续？",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if reply != QMessageBox.StandardButton.Yes:
            return
        self.btn_recover.setEnabled(False)
        self.btn_stop_calibration.setEnabled(False)
        self._term_append("[INFO] 开始执行碰撞恢复...", "info")
        self.calibrator.start_recovery()

    def _on_phase_changed(self, phase: str, label: str):
        """Update the execution phase display."""
        if phase == ExecPhase.CALIBRATING.value:
            self._update_auto_step(0, "🔄", "标定执行: 进行中...")
        elif phase == ExecPhase.DONE.value:
            self._update_auto_step(0, "✅", "标定执行: 完成")

    def _on_progress(self, component: str, status: str):
        """Unused now (pose/teach removed), kept for compatibility."""
        pass

    def _update_auto_step(self, index: int, emoji: str, text: str):
        """Update a specific auto-step item."""
        if 0 <= index < self.auto_steps.count():
            self.auto_steps.item(index).setText(f"{emoji} {text.split(': ', 1)[1] if ': ' in text else text}")

    def _on_recovered(self):
        self._reset_auto_steps()
        self.btn_calibrate.setEnabled(True)
        self.btn_calibrate.setText("✅ 确认周围已清空，开始标定")
        self.btn_calibrate.setStyleSheet(
            "background-color: #2da44e; color: white; font-weight: bold; font-size: 14px; padding: 10px; border-radius: 6px;"
        )
        if hasattr(self, "btn_recover"):
            self.btn_recover.setEnabled(True)

    def _on_completed(self, phase: str, success: bool, message: str):
        self.btn_calibrate.setEnabled(True)
        if success:
            self.btn_calibrate.setText("✅ 标定已完成")
            self.btn_calibrate.setStyleSheet(
                "background-color: #888; color: white; font-weight: bold; font-size: 14px; padding: 10px; border-radius: 6px;"
            )
            self._update_auto_step(0, "✅", "标定执行: 完成")
        else:
            self.btn_calibrate.setText("🔄 重试标定")
            self.btn_calibrate.setStyleSheet(
                "background-color: #cf222e; color: white; font-weight: bold; font-size: 14px; padding: 10px; border-radius: 6px;"
            )
        if hasattr(self, "btn_stop_calibration"):
            self.btn_stop_calibration.setEnabled(False)
        if hasattr(self, "btn_recover"):
            self.btn_recover.setEnabled(True)

    def _reset_auto_steps(self):
        self.auto_steps.clear()
        self.auto_steps.addItem("⏳ 标定执行: 等待中...")

    # ------------------------------------------------------------------
    # Step 4: Save
    # ------------------------------------------------------------------

    def _refresh_remote_files(self):
        self.remote_files.clear()
        files = self.calibrator.list_remote_results()
        if files:
            for f in sorted(files):
                self.remote_files.addItem(f"✅ {f}")
            self.lbl_result_status.setText(
                f"{i18n.tr('标定结果')}: ✅ {i18n.tr('找到结果文件')}")
            self.lbl_result_status.setStyleSheet("color: #2da44e;")
            self.btn_download.setEnabled(True)
        else:
            self.remote_files.addItem(i18n.tr("(无结果文件)"))
            self.lbl_result_status.setText(f"{i18n.tr('标定结果')}: --")

    def _browse_save_path(self):
        path = QFileDialog.getExistingDirectory(self, "选择本地保存路径")
        if path:
            self.save_path_edit.setText(path)

    def _do_download(self):
        save_path = self.save_path_edit.text().strip()
        if not save_path:
            self._term_append("[ERR] 请先选择本地保存路径", "err")
            return
        success = self.calibrator.download_results(save_path)
        if success:
            self._term_append(f"✅ 结果已保存到 {save_path}", "done")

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
        self.terminal.append_html(
            f'<span style="color:#8b949e;">[{timestamp}]</span> '
            f'<span style="color:{color};">{text}</span>'
        )
        if self.chk_auto_scroll.isChecked():
            self.terminal.moveCursor(QTextCursor.MoveOperation.End)

    def _term_clear(self):
        self.terminal.clear()


class _TextEdit(QWidget):
    """Wrapper around QTextEdit that provides append_html without threading issues."""

    def __init__(self, parent=None):
        from PyQt6.QtWidgets import QTextEdit
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self._edit = QTextEdit()
        self._edit.setReadOnly(True)
        layout.addWidget(self._edit)

    def setReadOnly(self, v):
        self._edit.setReadOnly(v)

    def setFont(self, font):
        self._edit.setFont(font)

    def setStyleSheet(self, style):
        self._edit.setStyleSheet(style)

    def append_html(self, html: str):
        self._edit.insertHtml(html + "<br>")

    def clear(self):
        self._edit.clear()

    def moveCursor(self, cursor_pos):
        self._edit.moveCursor(cursor_pos)
