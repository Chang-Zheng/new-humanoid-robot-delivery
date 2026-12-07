"""06 关节控制 —— 设计稿 06.1（顶部工具栏 + MoveJ 控制 / 灵巧手控制双栏）。

功能与原版「关节控制」子页一致：
- MoveJ：部位（左臂/右臂/双臂/脖子/腰部/升降/全身）→ `movej/<part>` 服务，
  目标数组 15 位、显示 4 位小数；「读取当前姿态」按部位切段回填。
- 灵巧手：左手/右手/双手 → `hand/joint_switch/<side>`，预设读自
  `config/finger_joints.yaml`（original + preset_N + custom）。
- 示教模式 / 退出示教 / 归位 只作用于顶部「示教部位」，与 MoveJ 卡的部位**互不影响**
  （历史缺陷：UI 有两个部位下拉，执行时读错一个）。
"""

from __future__ import annotations

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QFrame, QHBoxLayout, QLabel, QVBoxLayout, QWidget

from services import joint_control as JC
from services.joint_control import JointControlService
from services.logbus import BUS
from core import robot_models as RM
from ui import theme as T
from ui.dialogs import confirm, info, prompt_name
from ui.steps import (
    ArrayBox, ExecList, StatusText, field_label, field_row, hint, now_hms,
)
from ui.widgets import Card, PillButton, Segmented, Select, fill_select

PART_LABELS = {
    "左臂": "左臂 (arm_l)",
    "右臂": "右臂 (arm_r)",
    "双臂": "双臂 (dual)",
    "脖子": "脖子 (neck)",
    "腰部": "腰部 (waist)",
    "升降": "升降 (lift)",
    "全身": "全身 (whole)",
}
HANDS = ["双手", "左手", "右手"]   # 与原版一致：默认「双手」，走 joint_switch/dual
# 单臂示教（原版 _teach_service_candidates 支持 arm_type=1/2）：只动一条胳膊时
# 用「全身」会把另一侧也解锁，现场嫌危险，所以分开列。
TEACH_PARTS = ["全身", "双臂", "左臂", "右臂", "脖子", "腰部", "升降"]

#: 本页型号下拉的候选（**不要**直接用 `RM.JOINT_MODELS`）。
#: 现场要求：关节控制页不出现 WA2-LS —— 它和 WA2 是同一套关节表 / 同一套限位，
#: 在这一页再单列一项只会让现场多点一次、还可能选错；机型真的是 WA2-LS 时
#: 按 `_norm_model()` 归到 WA2。候选与归一函数都在 `core.robot_models`，
#: 序列动作页（07）复用同一份，两页口径永远一致。
CONTROL_MODELS = RM.CONTROL_MODELS


def _norm_model(name: str) -> str:
    """把全局机型归一到本页下拉口径：WA2-LS 系列 → WA2，其余原样。"""
    return RM.control_model(name)


def _part_of(text: str) -> str:
    return str(text or "").split(" (")[0].strip() or "双臂"


class JointControlPage(QWidget):
    def __init__(self, ctx=None, win=None, parent=None):
        super().__init__(parent)
        self.ctx = ctx
        self.win = win
        self.svc = JointControlService(ctx) if ctx is not None else None
        self._teaching = False
        self._presets: list[tuple[str, list[float]]] = []
        # 本页的关节口径：默认跟全局机型（ctx.robot_model），下拉可以临时切。
        # 只影响「关节数 / 目标数组位宽 / 长度校验」，不改机器人也不改全局机型。
        self.model = _norm_model(JC.model_of(ctx)) or JC.model_of(ctx)
        #: 上一次「自动匹配」得到的机型；用户手动切过就不再覆盖（见 on_show）
        self._auto_model = self.model
        self._user_model = False
        self._syncing = False
        self._build()
        if self.svc is not None:
            self.svc.log.connect(self._on_log)
            self.svc.movej_filled.connect(self._on_movej_filled)
            self.svc.finger_filled.connect(self._on_finger_filled)
            self.svc.safety.connect(self._on_safety)
            self.svc.action_done.connect(self._on_action_done)
        self._load_presets()
        # 初始位宽提示必须按 self.model 算：硬编码「15 位」对 WA1/WA2 都不一定对
        self._refresh_part_hint()

    # ---------------- 构建 ----------------
    def _build(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(24, 20, 24, 20)
        root.setSpacing(13)

        root.addWidget(self._build_toolbar())

        body = QHBoxLayout()
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(13)
        body.addWidget(self._build_movej_card(), 1)
        body.addWidget(self._build_finger_card(), 1)
        root.addLayout(body, 1)

    def _build_toolbar(self) -> QFrame:
        bar = QFrame()
        bar.setObjectName("jcBar")
        # ⚠️ 选择器必须带 #jcBar：无选择器的 QSS 会连 border 一起套到子控件上
        bar.setStyleSheet(f"QFrame#jcBar{{background:{T.SURFACE};border:1px solid {T.LINE};"
                          f"border-radius:{T.CARD_R}px;}}")
        bar.setFixedHeight(56)
        lay = QHBoxLayout(bar)
        lay.setContentsMargins(16, 0, 16, 0)
        lay.setSpacing(10)

        lay.addWidget(field_label("型号"))
        # 关节口径机型（WA1 / WA2 / I2 / I3 / U2）：WA1 原来缺项，
        # 现场 WA1 机器只能用默认 WA2 的 22 关节口径，位宽对不上。
        # ⚠️ 这里只改本页关节口径，不下发、不改 ctx.robot_model。
        # ⚠️ WA2-LS 不在本页候选里（与 WA2 同表，机型是 WA2-LS 时归一为 WA2）。
        self.sel_model = Select(list(CONTROL_MODELS), width=120)
        fill_select(self.sel_model, self.model)
        self.sel_model.setToolTip("仅作用于本页：关节数 / 目标数组位宽 / 长度校验")
        self.sel_model.currentTextChanged.connect(self._on_model)
        lay.addWidget(self.sel_model)

        lay.addSpacing(10)
        lay.addWidget(field_label("通道"))
        self.seg_transport = Segmented(
            ["ROSBridge", "SSH"], height=32, seg_height=28, radius=16,
            seg_radius=14, fs=11, active_color=T.PRIMARY)
        self.seg_transport.changed.connect(self._on_transport)
        lay.addWidget(self.seg_transport)

        lay.addStretch(1)
        lay.addWidget(field_label("示教部位"))
        self.sel_teach_part = Select([PART_LABELS[p] for p in TEACH_PARTS], width=150)
        lay.addWidget(self.sel_teach_part)

        self.btn_teach = PillButton("进入示教模式", "#FFFFFF", T.PRIMARY, None,
                                    height=32, radius=8, pad=14)
        self.btn_teach.clicked.connect(lambda: self._teach(True))
        lay.addWidget(self.btn_teach)
        self.btn_teach_exit = PillButton("退出示教", T.INK2, T.SURFACE, T.BTN_BORDER,
                                         height=32, radius=8, pad=14)
        self.btn_teach_exit.clicked.connect(lambda: self._teach(False))
        lay.addWidget(self.btn_teach_exit)
        self.btn_home = PillButton("归位", T.INK2, T.SURFACE, T.BTN_BORDER,
                                   height=32, radius=8, pad=14)
        self.btn_home.clicked.connect(self._go_home)
        lay.addWidget(self.btn_home)
        # 解除上肢保护（原版 `_on_unlock_upperlimb`）：现场碰撞/超限后要能从这里放开
        self.btn_unlock = PillButton("解除保护", T.INK2, T.SURFACE, T.BTN_BORDER,
                                     height=32, radius=8, pad=14)
        self.btn_unlock.clicked.connect(self._unlock)
        lay.addWidget(self.btn_unlock)

        self.lbl_safety = StatusText("安全保护: 待检测", T.MUTED)
        wrap = QFrame()
        wrap.setObjectName("jcSafety")
        wrap.setStyleSheet(f"QFrame#jcSafety{{background:{T.SWITCH_ON_BG};"
                           "border:none;border-radius:16px;}")
        wrap.setFixedHeight(32)
        wl = QHBoxLayout(wrap)
        wl.setContentsMargins(12, 0, 12, 0)
        wl.setSpacing(0)
        self.lbl_safety.setParent(wrap)
        wl.addWidget(self.lbl_safety)
        self.safety_pill = wrap
        lay.addSpacing(4)
        lay.addWidget(wrap)
        return bar

    def _build_movej_card(self) -> Card:
        card = Card("MoveJ 控制", caption="部位只作用于本卡", action="读取当前姿态",
                    header_h=44)
        body = card.body_layout()
        body.setContentsMargins(16, 12, 16, 14)
        body.setSpacing(8)
        card.action_map["读取当前姿态"].clicked.connect(self._read_movej)

        self.sel_part = Select([PART_LABELS[p] for p in JC.PART_ORDER], current=2,
                               width=120)
        self.sel_part.currentIndexChanged.connect(lambda *_: self._refresh_part_hint())
        body.addWidget(field_row(field_label("部位"), self.sel_part, None,
                                 hint("注意 movej 共用同一个速度", wrap=False)))

        head = QWidget()
        hl = QHBoxLayout(head)
        hl.setContentsMargins(0, 0, 0, 0)
        hl.setSpacing(8)
        cap = QLabel("目标数组 (rad)")
        cap.setStyleSheet(T.label_qss(11, T.INK, "medium", title=False))
        hl.addWidget(cap)
        hl.addStretch(1)
        self.lbl_movej_span = hint("15 位 · 显示 4 位小数", wrap=False)
        hl.addWidget(self.lbl_movej_span)
        body.addWidget(head)

        self.box_movej = ArrayBox("从「读取当前姿态」回填，或直接粘贴数组", height=96)
        body.addWidget(self.box_movej)
        self.lbl_movej_tip = hint(
            "最多 15 个关节（全身）· 读取姿态按 4 位小数回填，超长小数四舍五入")
        body.addWidget(self.lbl_movej_tip)

        body.addSpacing(6)
        body.addWidget(self._section("最近执行"))
        self.list_movej = ExecList(6)
        body.addWidget(self.list_movej)
        body.addStretch(1)

        row = QWidget()
        rl = QHBoxLayout(row)
        rl.setContentsMargins(0, 0, 0, 0)
        rl.setSpacing(10)
        btn_clear = PillButton("清空目标", T.INK2, T.SURFACE, T.BTN_BORDER,
                               height=34, radius=8, pad=16)
        btn_clear.clicked.connect(self.box_movej.clear_values)
        rl.addWidget(btn_clear)
        rl.addStretch(1)
        self.btn_movej = PillButton("执行 MoveJ", "#FFFFFF", T.PRIMARY, None,
                                    height=34, radius=8, pad=18)
        self.btn_movej.setFixedWidth(200)
        self.btn_movej.clicked.connect(self._run_movej)
        rl.addWidget(self.btn_movej)
        body.addWidget(row)
        return card

    def _build_finger_card(self) -> Card:
        card = Card("灵巧手控制", caption="gesture/dual · 每手 12 DOF",
                    action="读取当前姿态", header_h=44)
        body = card.body_layout()
        body.setContentsMargins(16, 12, 16, 14)
        body.setSpacing(8)
        card.action_map["读取当前姿态"].clicked.connect(self._read_finger)

        self.seg_hand = Segmented(HANDS, height=28, seg_height=24,
                                  radius=8, seg_radius=6, fs=11)
        self.seg_hand.changed.connect(lambda *_: self._refresh_hand_hint())
        body.addWidget(field_row(field_label("手"), self.seg_hand, None,
                                 hint("0~1.13 rad · 1.3 = 闭合", wrap=False)))

        self.sel_preset = Select([], width=180)
        self.sel_preset.currentIndexChanged.connect(lambda *_: self._apply_preset())
        btn_read_preset = PillButton("读取预设", T.INK2, T.SURFACE, T.BTN_BORDER,
                                     height=28, radius=8, pad=12)
        btn_read_preset.clicked.connect(self._apply_preset)
        body.addWidget(field_row(field_label("预设"), self.sel_preset, btn_read_preset,
                                 None))
        body.addWidget(hint("内置预设 original / preset_1~13 只读；"
                            "自定义预设可增可改，存在 config/finger_joints.yaml"))

        head = QWidget()
        hl = QHBoxLayout(head)
        hl.setContentsMargins(0, 0, 0, 0)
        hl.setSpacing(8)
        cap = QLabel("目标数组 (rad)")
        cap.setStyleSheet(T.label_qss(11, T.INK, "medium", title=False))
        hl.addWidget(cap)
        hl.addStretch(1)
        self.lbl_finger_span = hint("12 位 · 显示 4 位小数", wrap=False)
        hl.addWidget(self.lbl_finger_span)
        # 手指目标原来只能一格一格手删，给一个「清空目标」（与 MoveJ 卡同语义）
        self.btn_clear_finger = PillButton("清空目标", T.INK2, T.SURFACE, T.BTN_BORDER,
                                           height=24, radius=6, pad=10)
        self.btn_clear_finger.clicked.connect(lambda: self.box_finger.clear_values())
        hl.addWidget(self.btn_clear_finger)
        body.addWidget(head)

        self.box_finger = ArrayBox("每行 4 个，共 12 个值", height=104)
        body.addWidget(self.box_finger)
        body.addWidget(hint("每行 4 个 · 读取按四舍五入保留 4 位，可再逐格微调"))
        self._refresh_hand_hint()

        body.addSpacing(6)
        body.addWidget(self._section("最近执行"))
        self.list_finger = ExecList(6)
        body.addWidget(self.list_finger)
        body.addStretch(1)

        row = QWidget()
        rl = QHBoxLayout(row)
        rl.setContentsMargins(0, 0, 0, 0)
        rl.setSpacing(8)
        btn_add = PillButton("添加预设", T.INK2, T.SURFACE, T.BTN_BORDER,
                             height=34, radius=8, pad=14)
        btn_add.clicked.connect(self._add_preset)
        rl.addWidget(btn_add)
        btn_save = PillButton("保存", T.INK2, T.SURFACE, T.BTN_BORDER,
                              height=34, radius=8, pad=14)
        btn_save.clicked.connect(self._save_preset)
        rl.addWidget(btn_save)
        btn_del = PillButton("删除预设", T.DANGER, T.SURFACE, T.BTN_BORDER,
                             height=34, radius=8, pad=12)
        btn_del.setToolTip("只删自定义预设；内置的 original / preset_N 不可删")
        btn_del.clicked.connect(self._del_preset)
        rl.addWidget(btn_del)
        rl.addStretch(1)
        self.btn_finger = PillButton("执行手指测试", "#FFFFFF", T.PRIMARY, None,
                                     height=34, radius=8, pad=18)
        # 与「执行 MoveJ」同尺寸（用户 2026-11-25 要求：原来靠 stretch 铺满整行太大）
        self.btn_finger.setFixedWidth(200)
        self.btn_finger.clicked.connect(self._run_finger)
        rl.addWidget(self.btn_finger)
        body.addWidget(row)
        return card

    @staticmethod
    def _section(text: str) -> QLabel:
        lb = QLabel(text)
        lb.setStyleSheet(T.label_qss(10, T.MUTED, "regular", title=False))
        return lb

    # ---------------- 生命周期 ----------------
    def on_show(self):
        # 机型可能是页面建好之后才由状态监控读回的 → 进页先自动匹配一次
        self._sync_model_from_ctx()
        # 每次进页面按当前口径重算位宽提示（换部位/换机型后这条提示最容易过期）
        self._refresh_part_hint()
        if self.svc is None:
            return
        self.svc.check_safety()

    def apply_lang(self, en: bool):
        return

    # ---------------- 工具栏动作 ----------------
    def _on_transport(self, idx: int):
        if self.svc is not None:
            self.svc.transport = "ros" if idx == 0 else "ssh"
        BUS.info(f"[UI] 通道切换为 {'ROSBridge' if idx == 0 else 'SSH(小脑)'}")

    def _teach_part(self) -> str:
        return _part_of(self.sel_teach_part.currentText())

    def _teach(self, enter: bool):
        if self.svc is None:
            return
        if enter and self._teaching:
            BUS.warn("[WARN] 已在示教模式，先点「退出示教」")
            return
        self.svc.teach(enter, self._teach_part())
        self._teaching = enter
        # 与老界面一致：进入后「进入」置灰、「退出」可点（反之亦然），
        # 避免连点两次进入把控制器状态搞乱
        self._set_btn_enabled(self.btn_teach, not enter)
        self._set_btn_enabled(self.btn_teach_exit, enter)

    @staticmethod
    def _set_btn_enabled(btn: PillButton, on: bool):
        """PillButton 的可用态要走自己的 _enabled（QWidget.setEnabled 不改它）。"""
        btn._enabled = bool(on)
        btn.setCursor(Qt.CursorShape.PointingHandCursor if on
                      else Qt.CursorShape.ArrowCursor)
        if on:
            btn._apply("#FFFFFF", T.BTN_BORDER, T.INK2)
        else:
            btn._apply("#F1F3F7", T.LINE_SOFT, T.MUTED)

    def _go_home(self):
        if self.svc is not None:
            self.svc.go_home(self._teach_part())

    def _unlock(self):
        if self.svc is not None:
            self.svc.unlock()

    # ---------------- MoveJ ----------------
    def _part(self) -> str:
        return _part_of(self.sel_part.currentText())

    def _on_model(self, text: str):
        """切换型号：只改本页关节口径（关节数 / 目标数组位宽 / 长度校验）。

        不下发动作、不写 `ctx.robot_model` —— 全局机型由硬件配置/自动识别负责，
        这里改的是「按哪套关节表读/发」，避免把 WA1 机器按 WA2 的 22 关节切段。
        """
        # WA2-LS 不在本页候选里：万一从别处带进来（老配置/自动匹配），一律按 WA2 算
        self.model = _norm_model(text) or JC.model_of(self.ctx)
        if not self._syncing:
            self._user_model = True      # 手动切过就不再被「自动匹配」覆盖
        self._refresh_part_hint()
        BUS.info(f"[INFO] 关节控制机型切到 {RM.model_brief(self.model)}"
                 f" · 只影响本页关节口径与目标数组长度")

    def _sync_model_from_ctx(self):
        """进页时按全局机型自动匹配一次本页口径。

        页面在软件启动时就建好了，那一刻 `ctx.robot_model` 往往还是空 → 落成默认 WA2；
        真机型要等状态监控读回 ROBOT_TYPE 才有。以前这里从不回读，于是 WA1 机器
        整页按 22 关节显示（位宽对不上）。现在每次进页补一次，**用户手动切过就不动**。
        """
        if self.sel_model is None or self._user_model:
            return
        want = _norm_model(JC.model_of(self.ctx))
        if not want or want in (self._auto_model, self.model):
            return
        self._syncing = True
        try:
            # 屏蔽信号后自己调一次 `_on_model`，避免 fill_select 触发的
            # currentTextChanged 与手动调用重复打两条日志
            self.sel_model.blockSignals(True)
            try:
                ok = fill_select(self.sel_model, want)
            finally:
                self.sel_model.blockSignals(False)
            if not ok:
                return
            self._on_model(want)
        finally:
            self._syncing = False
        self._auto_model = want

    def _refresh_part_hint(self):
        part = self._part()
        model = getattr(self, "model", "") or JC.model_of(self.ctx)
        names = JC.joints_for(part, model)
        if names:
            self.lbl_movej_span.setText(f"{len(names)} 位 · 显示 4 位小数")
        else:
            self.lbl_movej_span.setText("该机型无此自由度")
        self.lbl_movej_tip.setText(
            f"{part} 需要 {len(names)} 个关节"
            f"（{', '.join(names) if names else '—'}）"
            if names else f"{model} 没有「{part}」自由度")

    def _read_movej(self):
        if self.svc is not None:
            self.svc.read_movej(self._part(), model=self.model)

    def _on_movej_filled(self, values):
        self.box_movej.set_values(values, per_line=5)

    def _run_movej(self):
        if self.svc is None:
            return
        vals = self.box_movej.values()
        if not vals:
            BUS.error("[ERR] MoveJ 目标数组为空，请先读取姿态或粘贴数组")
            return
        self.svc.exec_movej(self._part(), vals, model=self.model)

    # ---------------- 灵巧手 ----------------
    def _hand(self) -> str:
        return HANDS[self.seg_hand.current()]

    def _refresh_hand_hint(self):
        """切手时同步位宽提示：双手 12 位、单手 6 位（读取也只回填对应个数）。"""
        n = 12 if self._hand() == "双手" else 6
        self.lbl_finger_span.setText(f"{n} 位 · 显示 4 位小数")
        self.box_finger.setPlaceholderText(f"每行 4 个，共 {n} 个值")

    def _read_finger(self):
        if self.svc is not None:
            self.svc.read_finger(self._hand())

    def _on_finger_filled(self, values, note: str):
        self.box_finger.set_values(values, per_line=4)

    def _run_finger(self):
        if self.svc is None:
            return
        vals = self.box_finger.values()
        if not vals:
            BUS.error("[ERR] 手指目标数组为空")
            return
        self.svc.exec_finger(self._hand(), vals)

    # ---------------- 预设 ----------------
    def _load_presets(self, select: str = ""):
        try:
            self._presets = JC.load_finger_presets()
        except Exception as e:  # noqa: BLE001
            BUS.warn(f"[WARN] 加载手指预设失败：{e}")
            self._presets = []
        self.sel_preset.blockSignals(True)
        self.sel_preset.clear()
        for name, values in self._presets:
            self.sel_preset.addItem(f"{name}", values)
        self.sel_preset.blockSignals(False)
        if self._presets:
            idx = self.sel_preset.findText(select) if select else -1
            self.sel_preset.setCurrentIndex(idx if idx >= 0 else 0)

    def _apply_preset(self):
        idx = self.sel_preset.currentIndex()
        if idx < 0:
            return
        values = self.sel_preset.itemData(idx)
        if values:
            self.box_finger.set_values(values, per_line=4)

    def _add_preset(self):
        """新增命名预设：名称一律走弹窗输入，不再用会变黑框的 QInputDialog。"""
        vals = self.box_finger.values()
        if not vals:
            BUS.warn("[WARN] 请先填写手指目标数组")
            return
        name = prompt_name(
            self, "添加预设", "给这组手指目标起个名字（中文 ≤ 6 字 / 英文 ≤ 12 字符）",
            "", "请输入预设名称", exists={n for n, _ in self._presets})
        if not name:
            return
        try:
            path = JC.save_named_preset(name, vals)
        except Exception as e:  # noqa: BLE001
            BUS.error(f"[ERR] 添加预设失败：{e}")
            return
        self._load_presets(select=name)
        BUS.ok(f"[OK] 已添加预设「{name}」并保存 → {path}")

    def _save_preset(self):
        """把当前数组覆盖到选中的自定义预设；内置预设只读。"""
        name = str(self.sel_preset.currentText() or "").strip()
        if not name:
            BUS.warn("[WARN] 请先选择一个预设")
            return
        if JC.is_builtin_preset(name):
            info(self, "内置预设不可覆盖",
                 f"「{name}」是出厂内置预设，不能改写。\n"
                 "要保存当前数组，请点「添加预设」另存一份。")
            return
        vals = self.box_finger.values()
        if not vals:
            BUS.warn("[WARN] 请先填写手指目标数组")
            return
        try:
            path = JC.save_named_preset(name, vals)
        except Exception as e:  # noqa: BLE001
            BUS.error(f"[ERR] 保存预设失败：{e}")
            return
        self._load_presets(select=name)
        BUS.ok(f"[OK] 已保存预设「{name}」→ {path}")

    def _del_preset(self):
        """删除选中的自定义预设（内置 original / preset_N 拒绝删除）。"""
        name = str(self.sel_preset.currentText() or "").strip()
        if not name:
            BUS.warn("[WARN] 请先选择一个预设")
            return
        if JC.is_builtin_preset(name):
            info(self, "内置预设不可删除",
                 f"「{name}」是出厂内置预设，删掉现场没法恢复。\n"
                 "只能删自己「添加预设」存下来的那些。")
            return
        if confirm(self, "删除预设", f"确定删除自定义预设「{name}」？\n"
                                    "删除后该预设会从 config/finger_joints.yaml 里移除。",
                   ok_text="删除", cancel_text="取消") != "ok":
            return
        try:
            path = JC.delete_named_preset(name)
        except Exception as e:  # noqa: BLE001
            BUS.error(f"[ERR] 删除预设失败：{e}")
            return
        self._load_presets()
        BUS.ok(f"[OK] 已删除预设「{name}」→ {path}")

    # ---------------- 服务回调 ----------------
    def _on_log(self, level: str, text: str):
        BUS.push(text, level)
        if text.startswith(("[OK]", "[ERR]", "[WARN]")):
            target = self.list_finger if ("手指" in text or "预设" in text) else self.list_movej
            target.add(now_hms(), text, "")

    def _on_safety(self, text: str, color: str):
        self.lbl_safety.set_state(text, color)
        on = color == T.SUCCESS
        self.safety_pill.setStyleSheet(
            f"QFrame#jcSafety{{background:{T.SWITCH_ON_BG if on else T.CHIP_BG};"
            "border:none;border-radius:16px;}")

    def _on_action_done(self, kind: str, ok: bool, msg: str):
        # 只有 MoveJ / 手指两族的动作进「最近执行」，
        # 示教 / 归位 / 安全锁查询不进列表（否则列表里全是「读取姿态」）
        if kind not in ("movej", "finger", "read_movej", "read_finger"):
            return
        status = "已到达" if ok else "失败"
        if kind in ("movej", "read_movej"):
            if kind == "movej":
                self.list_movej.add(now_hms(), "movej", status, ok)
        else:
            if kind == "finger":
                self.list_finger.add(now_hms(), "gesture", status, ok)
