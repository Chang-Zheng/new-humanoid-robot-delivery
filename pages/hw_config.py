"""17 硬件配置 —— 三步向导（设计稿 17.1 / 17.2 / 17.3）。

    1 基础信息配置：整机 / 底盘 / 计算单元 + 硬件版本信息（右侧整列）
    2 传感器与外设：5 个 RealSense 位置卡 + 其他外设 + 检测结果
    3 审核与生成：TOML 预览 + 校验/保存/导出/读写远端 + 页面日志

第 1 步的「整机序列号 / 整机型号」是必填项，不填不让进第 3 步。
"""

from __future__ import annotations

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (
    QComboBox, QFileDialog, QFormLayout, QGridLayout, QHBoxLayout, QLabel,
    QLineEdit, QSizePolicy, QStackedWidget, QTextEdit, QVBoxLayout, QWidget,
)

from core import robot_models as RM
from core.hw_config_manager import (
    CAMERA_POSITIONS, COMPONENT_NAMES, COMPONENT_TITLES,
)
from services.hw_config import REMOTE_DEFAULT, HwConfigService
from ui import theme as T
from ui.dialogs import confirm
from ui.steps import StepDots, hint
from ui.widgets import Card, PillButton, Select, TerminalBox, fill_select

POS_TITLES = {
    "up": "上视相机 (UP)",
    "head": "头部相机 (HEAD)",
    "down": "下视相机 (DOWN)",
    "left": "左侧相机 (LEFT)",
    "right": "右侧相机 (RIGHT)",
}
COMPONENT_LABELS = {
    "head": "头部型号",
    "arm": "左右摆臂号",
    "hand": "左右手型号",
    "body": "身体型号",
    "leg": "下肢或底盘型号",
}


def _field_qss() -> str:
    return (
        f"QLineEdit{{background:{T.FIELD_BG};border:1px solid transparent;"
        f"border-radius:6px;padding:0 10px;color:{T.INK};"
        f"{T.font(11, 'regular', title=False)}}}"
        f"QLineEdit:focus{{border:1px solid {T.PRIMARY};background:{T.SURFACE};}}"
    )


def _edit(value: str = "", placeholder: str = "") -> QLineEdit:
    e = QLineEdit(str(value or ""))
    e.setFixedHeight(28)
    e.setPlaceholderText(placeholder)
    e.setStyleSheet(_field_qss())
    return e


def _field_text(w) -> str:
    """字段值：普通输入框取 text()，下拉框取 currentText()。"""
    if isinstance(w, QComboBox):
        return w.currentText().strip()
    return w.text().strip()


def _field_set(w, value) -> None:
    """回填字段值（下拉框认不出的机型按需补一项，不静默丢值）。"""
    text = str(value or "")
    if isinstance(w, QComboBox):
        fill_select(w, text)
    elif w.text() != text:
        w.setText(text)


def _req_label(text: str, required: bool = False) -> QLabel:
    lb = QLabel(text + (" <span style='color:#DC2626'>*</span>" if required else ""))
    lb.setTextFormat(Qt.TextFormat.RichText)
    lb.setStyleSheet(T.label_qss(11, T.INK2, "regular", title=False))
    lb.setFixedWidth(118)
    return lb


class CamCard(Card):
    """单台 RealSense 位置卡：标题 + 「自动检测」 + 型号/序列号/USB 端口。"""

    def __init__(self, pos: str, on_auto, parent=None):
        super().__init__(POS_TITLES.get(pos, pos), parent=parent)
        self.pos = pos
        self.header.setFixedHeight(36)
        hl = self.header.layout()
        self.action = PillButton("自动检测", T.PRIMARY, T.SURFACE, None,
                                 height=22, radius=11, pad=8, fs=10)
        self.action.clicked.connect(lambda: on_auto(pos))
        hl.addWidget(self.action)

        body = QWidget()
        grid = QGridLayout(body)
        grid.setContentsMargins(14, 4, 14, 10)
        grid.setHorizontalSpacing(10)
        grid.setVerticalSpacing(6)
        grid.setColumnStretch(1, 1)
        self.ed_model = _edit("", "型号")
        self.ed_serial = _edit("", "序列号")
        self.ed_usb = _edit("", "USB 端口")
        for r, (label, widget) in enumerate((("型号", self.ed_model),
                                             ("序列号", self.ed_serial),
                                             ("USB 端口", self.ed_usb))):
            lb = QLabel(label)
            lb.setFixedWidth(58)
            lb.setStyleSheet(T.label_qss(10, T.INK2, "regular", title=False))
            grid.addWidget(lb, r, 0)
            grid.addWidget(widget, r, 1)
        self.body_layout().addWidget(body)

    def values(self) -> tuple[str, str, str]:
        return (self.ed_model.text().strip(), self.ed_serial.text().strip(),
                self.ed_usb.text().strip())

    def set_values(self, model: str, serial: str, usb: str):
        self.ed_model.setText(model or "")
        self.ed_serial.setText(serial or "")
        self.ed_usb.setText(usb or "")


class HwConfigPage(QWidget):
    def __init__(self, ctx, win=None, parent=None):
        super().__init__(parent)
        self.ctx = ctx
        self.win = win
        self.svc = HwConfigService(ctx, self)
        self._fields: dict[tuple, QLineEdit] = {}
        self._cams: dict[str, CamCard] = {}
        self._idx = 0
        # 未保存改动：改字段/相机、采集回填、从机器人读取都会置位；
        # 保存草稿 / 导出 / 写入成功才清零。切页与切步骤都要拦一次。
        self._dirty = False
        self._build()
        self._wire()
        self._sync_fields()

    # ------------------------------------------------------------ 布局
    def _build(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(20, 14, 20, 14)
        root.setSpacing(10)

        top = Card("")
        top.header.setVisible(False)
        top.header.setFixedHeight(0)
        self.dots = StepDots(["基础信息配置", "传感器与外设", "审核与生成"], current=0)
        self.dots.changed.connect(self._goto)
        holder = QWidget()
        hl = QVBoxLayout(holder)
        hl.setContentsMargins(0, 4, 0, 4)
        hl.addWidget(self.dots)
        top.body_layout().addWidget(holder)
        root.addWidget(top)

        self.stack = QStackedWidget()
        self.stack.addWidget(self._p1())
        self.stack.addWidget(self._p2())
        self.stack.addWidget(self._p3())
        root.addWidget(self.stack, 1)

        nav = QHBoxLayout()
        nav.setContentsMargins(0, 0, 0, 0)
        nav.setSpacing(10)
        self.btn_prev = PillButton("← 上一步", T.INK2, T.SURFACE, T.BTN_BORDER,
                                   height=32, radius=16, pad=14)
        self.btn_next = PillButton("下一步 →", "#FFFFFF", T.PRIMARY, None,
                                   height=32, radius=16, pad=16)
        self.lb_step = hint("步骤 1 / 3", size=11, color=T.INK2, wrap=False)
        nav.addWidget(self.btn_prev)
        nav.addStretch(1)
        nav.addWidget(self.lb_step)
        nav.addStretch(1)
        nav.addWidget(self.btn_next)
        root.addLayout(nav)
        self._update_nav()

    # ---------------- 第 1 步 ----------------
    def _p1(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(10)

        head = QHBoxLayout()
        head.setContentsMargins(2, 0, 2, 0)
        title = QLabel("1. 基础信息配置")
        title.setStyleSheet(T.label_qss(14, T.INK, "bold"))
        head.addWidget(title)
        head.addStretch(1)
        self.btn_collect = PillButton("采集本机信息", T.PRIMARY, T.SURFACE, T.PRIMARY,
                                      height=28, radius=14, pad=12)
        head.addWidget(self.btn_collect)
        lay.addLayout(head)

        cols = QHBoxLayout()
        cols.setContentsMargins(0, 0, 0, 0)
        cols.setSpacing(10)

        left = QVBoxLayout()
        left.setContentsMargins(0, 0, 0, 0)
        left.setSpacing(10)
        left.addWidget(self._card_device())
        left.addWidget(self._card_chassis())
        left.addWidget(self._card_compute())
        left.addStretch(1)
        cols.addLayout(left, 1)

        right = QVBoxLayout()
        right.setContentsMargins(0, 0, 0, 0)
        right.setSpacing(10)
        right.addWidget(self._card_versions())
        right.addStretch(1)
        cols.addLayout(right, 1)
        lay.addLayout(cols, 1)
        return w

    def _form_card(self, title: str, rows, caption: str = "") -> Card:
        card = Card(title, caption=caption)
        body = QWidget()
        grid = QGridLayout(body)
        grid.setContentsMargins(16, 8, 16, 12)
        grid.setHorizontalSpacing(12)
        grid.setVerticalSpacing(8)
        grid.setColumnStretch(1, 1)
        for r, row in enumerate(rows):
            label, path, required, ph = row[:4]
            choices = row[4] if len(row) > 4 else ()
            grid.addWidget(_req_label(label, required), r, 0)
            if choices:
                # 型号必须是产品型号表里的固定值：手打容易写错（WA2 / WA2-D / WA2_LS
                # 混着用），下拉选完直接落到配置里。
                ed = Select([""] + list(choices))
                ed.currentTextChanged.connect(lambda t, p=path: self._on_value(p, t))
            else:
                ed = _edit("", ph)
                ed.editingFinished.connect(
                    lambda p=path, e=ed: self._on_edit(p, e))
            self._fields[path] = ed
            grid.addWidget(ed, r, 1)
        card.body_layout().addWidget(body)
        return card

    def _card_device(self) -> Card:
        return self._form_card("整机信息", [
            ("整机序列号 (S/N)", ("device_info", "serial_number"), True, "ROBOT-2026-0117"),
            # 整机型号 = 产品型号（11 个 SKU）+ 表外现场机型（WA2-LS）
            ("整机型号 (Model)", ("device_info", "model"), True, "", RM.MODEL_CHOICES),
        ])

    def _card_chassis(self) -> Card:
        return self._form_card("底盘配置", [
            ("底盘型号", ("chassis", "model"), False, "CHASSIS-A1"),
            ("底盘固件版本", ("chassis", "firmware_version"), False, "v2.1.3"),
            ("底盘 IP 地址", ("chassis", "ip_address"), False, "192.168.217.100"),
        ])

    def _card_compute(self) -> Card:
        return self._form_card("计算单元版本", [
            ("Orin 版本", ("compute_unit", "orin_version"), False, "JetPack 5.1.2"),
            ("Pico 版本", ("compute_unit", "pico_version"), False, "v1.0.0"),
        ])

    def _card_versions(self) -> Card:
        card = Card("硬件版本信息", caption="部件行依次填型号 / 版本号")
        body = QWidget()
        form = QFormLayout(body)
        form.setContentsMargins(16, 8, 16, 12)
        form.setHorizontalSpacing(12)
        form.setVerticalSpacing(6)
        form.setLabelAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)

        singles = [
            ("整机版本号（硬件）", ("device_info", "hardware_version"), "v1.0.0"),
            ("整机 URDF 版本号", ("device_info", "urdf_version"), "v1.0.0"),
            ("电气硬件版本号", ("device_info", "electrical_version"), "v1.0.0"),
            ("嵌入式软件版本号", ("device_info", "embedded_version"), "v1.0.0"),
        ]
        for label, path, ph in singles:
            ed = _edit("", ph)
            self._fields[path] = ed
            ed.editingFinished.connect(lambda p=path, e=ed: self._on_edit(p, e))
            form.addRow(_req_label(label), ed)

        for name in COMPONENT_NAMES:
            label = COMPONENT_LABELS.get(name, COMPONENT_TITLES.get(name, name))
            ed_m = _edit("", f"{name.upper()}-A1")
            ed_v = _edit("", "v1.0.0")
            self._fields[("components", name, "model")] = ed_m
            self._fields[("components", name, "version")] = ed_v
            ed_m.editingFinished.connect(
                lambda p=("components", name, "model"), e=ed_m: self._on_edit(p, e))
            ed_v.editingFinished.connect(
                lambda p=("components", name, "version"), e=ed_v: self._on_edit(p, e))
            row = QWidget()
            hl = QHBoxLayout(row)
            hl.setContentsMargins(0, 0, 0, 0)
            hl.setSpacing(10)
            hl.addWidget(ed_m, 1)
            hl.addWidget(ed_v, 1)
            form.addRow(_req_label(label), row)

        card.body_layout().addWidget(body)
        return card

    # ---------------- 第 2 步 ----------------
    def _p2(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(10)

        head = QHBoxLayout()
        head.setContentsMargins(2, 0, 2, 0)
        title = QLabel("2. 传感器与外设")
        title.setStyleSheet(T.label_qss(14, T.INK, "bold"))
        head.addWidget(title)
        head.addStretch(1)
        self.btn_detect = PillButton("检测全部相机", T.PRIMARY, T.SURFACE, T.PRIMARY,
                                     height=28, radius=14, pad=12)
        self.btn_view = PillButton("查看检测结果", T.INK2, T.SURFACE, T.BTN_BORDER,
                                   height=28, radius=14, pad=12)
        head.addWidget(self.btn_detect)
        head.addWidget(self.btn_view)
        lay.addLayout(head)

        cols = QHBoxLayout()
        cols.setContentsMargins(0, 0, 0, 0)
        cols.setSpacing(10)
        cols.addWidget(self._card_cameras(), 1)
        cols.addWidget(self._side2(), 0)
        lay.addLayout(cols, 1)
        return w

    def _card_cameras(self) -> Card:
        card = Card("RealSense 相机组", caption="5 个位置 · 自动检测只填未被占用的相机")
        body = QWidget()
        grid = QGridLayout(body)
        grid.setContentsMargins(12, 8, 12, 12)
        grid.setHorizontalSpacing(10)
        grid.setVerticalSpacing(10)
        for i, pos in enumerate(CAMERA_POSITIONS):
            cam = CamCard(pos, self._auto_camera)
            cam.ed_model.editingFinished.connect(
                lambda p=pos: self._on_cam_edit(p))
            cam.ed_serial.editingFinished.connect(
                lambda p=pos: self._on_cam_edit(p))
            self._cams[pos] = cam
            grid.addWidget(cam, i // 2, i % 2)
        card.body_layout().addWidget(body)
        return card

    def _side2(self) -> QWidget:
        side = QWidget()
        side.setFixedWidth(300)
        lay = QVBoxLayout(side)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(10)

        card = Card("其他外设")
        body = QWidget()
        grid = QGridLayout(body)
        grid.setContentsMargins(16, 8, 16, 12)
        grid.setHorizontalSpacing(10)
        grid.setVerticalSpacing(8)
        grid.setColumnStretch(1, 1)
        rows = [
            ("MD360 雷达 IP", ("peripherals", "lidar_ip"), "192.168.217.200"),
            ("麦克风/扬声器", ("peripherals", "audio_device"), "card8: HDA Intel PCH"),
            ("灵巧手型号", ("peripherals", "dexterous_hand"), "均舵X2"),
        ]
        for r, (label, path, ph) in enumerate(rows):
            grid.addWidget(_req_label(label), r, 0)
            ed = _edit("", ph)
            self._fields[path] = ed
            ed.editingFinished.connect(lambda p=path, e=ed: self._on_edit(p, e))
            grid.addWidget(ed, r, 1)
        card.body_layout().addWidget(body)
        lay.addWidget(card)

        card2 = Card("检测结果", caption="真机枚举输出 · 只读")
        b2 = QWidget()
        l2 = QVBoxLayout(b2)
        l2.setContentsMargins(14, 8, 14, 12)
        l2.setSpacing(0)
        self.box_detect = TerminalBox()
        l2.addWidget(self.box_detect)
        card2.body_layout().addWidget(b2)
        lay.addWidget(card2, 1)
        return side

    # ---------------- 第 3 步 ----------------
    def _p3(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(10)

        cols = QHBoxLayout()
        cols.setContentsMargins(0, 0, 0, 0)
        cols.setSpacing(10)
        cols.addWidget(self._card_preview(), 1)
        cols.addWidget(self._side3(), 0)
        lay.addLayout(cols, 1)
        return w

    def _card_preview(self) -> Card:
        card = Card("配置预览", caption="robot_config.toml · 只读预览")
        body = QWidget()
        lay = QVBoxLayout(body)
        lay.setContentsMargins(14, 8, 14, 12)
        lay.setSpacing(0)
        self.txt_toml = QTextEdit()
        self.txt_toml.setReadOnly(True)
        self.txt_toml.setFrameShape(QTextEdit.Shape.NoFrame)
        self.txt_toml.setStyleSheet(
            f"QTextEdit{{background:{T.TERMINAL_BG};border:1px solid {T.TERMINAL_BORDER};"
            f"border-radius:6px;padding:8px 10px;color:{T.INK2};"
            f"{T.font(11, 'regular', mono=True)}}}")
        lay.addWidget(self.txt_toml)
        card.body_layout().addWidget(body)
        return card

    def _side3(self) -> QWidget:
        side = QWidget()
        side.setFixedWidth(300)
        lay = QVBoxLayout(side)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(10)

        card = Card("操作")
        body = QWidget()
        bl = QVBoxLayout(body)
        bl.setContentsMargins(14, 8, 14, 12)
        bl.setSpacing(8)
        self.btn_validate = PillButton("校验数据", T.INK, T.SURFACE, T.BTN_BORDER,
                                       height=28, radius=14, pad=12)
        self.btn_save = PillButton("保存草稿到本机", T.INK, T.SURFACE, T.BTN_BORDER,
                                   height=28, radius=14, pad=12)
        self.btn_export = PillButton("导出 TOML 文件…", T.INK, T.SURFACE, T.BTN_BORDER,
                                     height=28, radius=14, pad=12)
        for b in (self.btn_validate, self.btn_save, self.btn_export):
            b.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
            bl.addWidget(b)

        bl.addSpacing(2)
        bl.addWidget(hint("目标机", size=10, wrap=False))
        self.sel_target = Select(["大脑 (ssh_big)", "小脑 (ssh_small)"], width=0)
        bl.addWidget(self.sel_target)
        bl.addWidget(hint("远端路径", size=10, wrap=False))
        self.ed_remote = _edit(REMOTE_DEFAULT)
        bl.addWidget(self.ed_remote)

        self.btn_read = PillButton("从机器人读取", T.INK, T.SURFACE, T.BTN_BORDER,
                                   height=28, radius=14, pad=12)
        self.btn_write = PillButton("写入机器人", T.DANGER, "#FDF0EF", "#F3C9C4",
                                    height=28, radius=14, pad=12)
        for b in (self.btn_read, self.btn_write):
            b.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
            bl.addWidget(b)
        bl.addWidget(hint(
            "写入前二次确认：写临时文件 → 校验大小 → 备份 .bak → 原子改名，"
            "失败或断开时原文件保持不变；写入后建议重启中间件。", size=10))
        card.body_layout().addWidget(body)
        lay.addWidget(card)

        card2 = Card("页面日志", caption="采集 / 读取 / 写入输出")
        b2 = QWidget()
        l2 = QVBoxLayout(b2)
        l2.setContentsMargins(14, 8, 14, 12)
        l2.setSpacing(0)
        self.box_log = TerminalBox()
        l2.addWidget(self.box_log)
        card2.body_layout().addWidget(b2)
        lay.addWidget(card2, 1)
        return side

    # ------------------------------------------------------------ 绑定
    def _wire(self):
        svc = self.svc
        svc.log.connect(lambda lv, tx: self.box_log.terminal.append_line(lv, tx))
        # 「检测结果」框只收检测链路（detect_log），不再镜像全部日志
        svc.detect_log.connect(self._on_detect_log)
        svc.cameras.connect(self._on_cameras)
        svc.camera_filled.connect(self._on_camera_filled)
        svc.collected.connect(self._on_collected)
        svc.toml_ready.connect(self.txt_toml.setPlainText)
        svc.validated.connect(self._on_validated)
        svc.remote_loaded.connect(self._on_remote_loaded)
        svc.saved.connect(self._on_saved)
        svc.wrote_remote.connect(self._on_wrote)
        svc.exported.connect(lambda _p, ok: self._clear_dirty() if ok else None)
        svc.busy.connect(self._on_busy)

        self.btn_collect.clicked.connect(svc.collect)
        self.btn_detect.clicked.connect(svc.detect_cameras)
        self.btn_view.clicked.connect(
            lambda: self._goto(1, force=True))
        self.btn_validate.clicked.connect(svc.validate)
        self.btn_save.clicked.connect(svc.save_draft)
        self.btn_export.clicked.connect(self._export)
        self.btn_read.clicked.connect(self._on_read_clicked)
        self.btn_write.clicked.connect(self._on_write_clicked)

        self.btn_prev.clicked.connect(lambda: self._goto(self._idx - 1))
        self.btn_next.clicked.connect(self._next)

    # ------------------------------------------------------------ 导航
    def _next(self):
        if self._idx >= 2:
            return
        if self._idx == 0 and not self._check_required():
            return
        self._goto(self._idx + 1)

    def _check_required(self) -> bool:
        ok = True
        for path, title in ((("device_info", "serial_number"), "整机序列号 (S/N)"),
                            (("device_info", "model"), "整机型号 (Model)")):
            ed = self._fields.get(path)
            if ed is None or not _field_text(ed):
                ok = False
                self._log("WARN", f"[WARN] {title} 为空")
        if not ok:
            self._log("WARN", "[WARN] 整机序列号 / 整机型号为必填项，补齐后再继续")
        return ok

    def _goto(self, idx: int, force: bool = False):
        if idx < 0 or idx >= 3:
            return
        if idx == 2 and not force and not self._check_required():
            return
        if idx != self._idx and not force and not self._confirm_dirty("切换步骤"):
            # 用户选了「留在本页」：把步骤指示器拨回当前步
            self.dots.set_current(self._idx, notify=False)
            return
        self._idx = idx
        self.stack.setCurrentIndex(idx)
        self.dots.set_current(idx, notify=False)
        if idx == 2:
            self.svc.render_toml()
        self._update_nav()

    # ---------------- 未保存拦截 ----------------
    def _mark_dirty(self, why: str = ""):
        if self._dirty:
            self._update_nav()
            return
        self._dirty = True
        self._update_nav()
        if why:
            self._log("INFO", f"[INFO] 有未保存的改动（{why}）")

    def _clear_dirty(self):
        if not self._dirty:
            return
        self._dirty = False
        self._update_nav()

    def _confirm_dirty(self, action: str) -> bool:
        """有未保存改动时问一次：返回 False = 留在本页。"""
        if not self._dirty:
            return True
        ans = confirm(self, "有未保存的改动",
                      f"当前配置还没保存到本机，{action}会丢失这些改动。\n"
                      "要放弃改动并继续吗？",
                      ok_text="放弃并继续", cancel_text="留在本页")
        if ans == "ok":
            self._clear_dirty()
            return True
        return False

    def confirm_leave(self) -> bool:
        """外壳切页前调用（ui/shell.show_page）：False 阻止离开本页。"""
        return self._confirm_dirty("离开本页")

    def _update_nav(self):
        self.btn_prev.set_enabled(self._idx > 0)
        if self._idx >= 2:
            self.btn_next.set_text("✓ 已完成")
            self.btn_next.set_enabled(False)
        else:
            self.btn_next.set_text("下一步 →")
            self.btn_next.set_enabled(True)
        self.lb_step.setText(f"步骤 {self._idx + 1} / 3" + (" · 未保存" if self._dirty else ""))

    # ------------------------------------------------------------ 字段
    def _on_edit(self, path: tuple, edit: QLineEdit):
        self.svc.set_field(path, edit.text().strip())
        self._mark_dirty("字段已改")

    def _on_value(self, path: tuple, text: str):
        """下拉框选值 → 写配置（与 `_on_edit` 同一路径，只是取值方式不同）。"""
        self.svc.set_field(path, str(text or "").strip())
        self._mark_dirty("字段已改")

    def _on_cam_edit(self, pos: str):
        cam = self._cams.get(pos)
        if cam is None:
            return
        model, serial, usb = cam.values()
        self.svc.apply_camera(pos, model, serial, usb)
        self._mark_dirty("相机信息已改")

    def _sync_fields(self):
        cfg = self.svc.config()
        for path, edit in self._fields.items():
            node = cfg
            ok = True
            for key in path:
                if isinstance(node, dict) and key in node:
                    node = node[key]
                else:
                    ok = False
                    break
            if ok and _field_text(edit) != str(node or ""):
                _field_set(edit, node)
        cams = cfg.get("sensors", {}).get("realsense", {})
        for pos, cam in self._cams.items():
            data = cams.get(pos) or {}
            cam.set_values(data.get("model", ""), data.get("serial_number", ""),
                           data.get("usb_port", ""))

    # ------------------------------------------------------------ 相机
    def _auto_camera(self, pos: str):
        self.svc.auto_fill_position(pos)
        self._sync_fields()

    def _on_cameras(self, devices: list):
        """检测到的相机明细（命令与汇总行由 detect_log 负责，避免重复）。"""
        box = self.box_detect.terminal
        for model, serial in devices:
            box.append_line("INFO", f"{serial}   {model}")
        if not devices:
            box.append_line("WARN", "[WARN] 未枚举到相机")
        self._sync_fields()
        if devices:
            self._mark_dirty("检测回填")

    def _on_collected(self, _data: dict):
        self._sync_fields()
        self._mark_dirty("采集回填")

    def _on_remote_loaded(self, _data: dict):
        self._sync_fields()
        self._mark_dirty("从机器人读取")

    def _on_saved(self, path: str):
        self._clear_dirty()

    def _on_wrote(self, path: str, ok: bool):
        if ok:
            self._clear_dirty()

    # ------------------------------------------------------------ 读写远端
    def _on_read_clicked(self):
        target, path = self.sel_target.currentText(), self.ed_remote.text().strip()
        if not path:
            self._log("WARN", "[WARN] 远端路径为空")
            return
        if self._dirty and not self._confirm_dirty("从机器人读取"):
            return
        self.svc.read_remote(target, path)

    def _on_write_clicked(self):
        """写入是不可逆的远端覆盖 —— 目标、路径、备份策略都要在确认框里说清。"""
        target, path = self.sel_target.currentText(), self.ed_remote.text().strip()
        if not path:
            self._log("WARN", "[WARN] 远端路径为空")
            return
        ok, errors = self.svc.validate()
        if not ok:
            self._log("WARN", "[WARN] 校验未通过，已取消写入（见上方错误项）")
            return
        ans = confirm(
            self, "确认写入机器人",
            f"即将写入：\n目标：{target}\n路径：{path}\n\n"
            "写入方式：临时文件 → 大小校验 → 带时间戳备份 .bak → 原子改名。\n"
            "写入后需要重启中间件才会生效，确定继续吗？",
            ok_text="写入", cancel_text="取消")
        if ans != "ok":
            self._log("INFO", "[INFO] 已取消写入")
            return
        self.svc.write_remote(target, path)

    def _on_camera_filled(self, pos: str, model: str, serial: str, usb: str):
        cam = self._cams.get(pos)
        if cam is not None:
            cam.set_values(model, serial, usb)

    def _on_detect_log(self, level: str, text: str):
        """「检测全部相机」这条链路的输出（含失败原因与命令）。"""
        if "[CMD]" in text:
            text, level = f"$ {text.split('[CMD]', 1)[1].strip()}", "INFO"
        self.box_detect.terminal.append_line(level, text)

    # ------------------------------------------------------------ 其它
    def _on_validated(self, ok: bool, errors: list):
        if ok:
            self._log("OK", "[OK] 校验通过")
        else:
            for e in errors:
                self._log("WARN", f"[WARN] {e}")

    def _on_busy(self, busy: bool):
        for b in (self.btn_collect, self.btn_detect, self.btn_validate,
                  self.btn_save, self.btn_export, self.btn_read, self.btn_write):
            b.set_enabled(not busy)

    def _export(self):
        path, _f = QFileDialog.getSaveFileName(
            self, "导出 TOML", "robot_config.toml", "TOML (*.toml);;所有文件 (*)")
        if path:
            self.svc.export_toml(path)

    def _log(self, level: str, text: str):
        self.box_log.terminal.append_line(level, text)

    # ------------------------------------------------------------ 生命周期
    def on_show(self):
        if not self.box_log.terminal.toPlainText():
            self._log("INFO", "[INFO] 硬件配置向导就绪 · 配置草稿在 ~/.naviai/robot_config.toml")
            self._log("INFO", "[INFO] 每步填完可直接点「下一步」，第 3 步生成 TOML")
        self._sync_fields()


