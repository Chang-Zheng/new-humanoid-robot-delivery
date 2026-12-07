"""03 常用工具 —— 设计稿 03.1 / 03.2 两个分页共用一套外壳。

本文件实现 **03.1 文件传输**：左右两栏都用 `fsbrowse.BrowsePane`
（↑ 上一级 + 可编辑路径 + 刷新 / 新建文件夹 + 名称过滤 / 名称·大小·类型·修改时间），
选中后点中间 ← → 传输，文件夹递归。03.2 在 `tools_mw.py`。
03.3 远程文件编辑（`tools_remote.py`）按现场要求隐藏，不再出现在分页里。
"""

from __future__ import annotations

import os
import posixpath
import socket
from datetime import datetime
from pathlib import Path

from PyQt6.QtCore import QSize, Qt, QTimer, pyqtSignal
from PyQt6.QtWidgets import (
    QFrame, QHBoxLayout, QLabel, QListWidget, QListWidgetItem,
    QSizePolicy, QVBoxLayout, QWidget,
)

from core.host_home import default_home
from services.logbus import BUS
from services.transfer import TransferService, dir_total_bytes, human_size
from ui import theme as T
from ui.dialogs import confirm
from ui.widgets import Card, PillButton, Segmented

from .fsbrowse import BrowsePane
from .tools_mw import MiddlewareTab

# ⚠️ 「远程文件编辑」(03.3) 按要求隐藏：分页按钮不出现、也不构造该页
#    （`RemoteEditTab` 构造里就会连 SSH 拉目录，留着会白跑一次）。
#    模块 `pages/tools_remote.py` 保留，将来要恢复只需加回下面的列表。
MODE_TITLES = ["文件传输", "中间件升级"]


# ---------------------------------------------------------------- 小工具
def local_ip() -> str:
    """本机局域网 IP（设计稿栏标题右侧的「本机 · x.x.x.x」）。"""
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except Exception:  # noqa: BLE001
        return "127.0.0.1"


# ---------------------------------------------------------------- 页面壳
class ToolsPage(QWidget):
    def __init__(self, ctx=None, win=None, parent=None):
        super().__init__(parent)
        self.ctx = ctx
        self.win = win
        root = QVBoxLayout(self)
        root.setContentsMargins(24, 20, 24, 20)
        root.setSpacing(12)

        self.tabs = Segmented(
            MODE_TITLES, 0, pad=14, height=34, seg_height=28, radius=17,
            seg_radius=14, fs=12, bg="#E9ECF2", outer_pad=3, gap=2,
            active_color=T.PRIMARY,
        )
        self.tabs.setFixedWidth(0)   # 由布局给定 hug 宽度
        self.tabs.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        root.addWidget(self.tabs, 0, Qt.AlignmentFlag.AlignLeft)

        self.transfer = TransferTab(ctx, win)
        self.middleware = MiddlewareTab(ctx, win)

        self._tabs = [self.transfer, self.middleware]
        for w in self._tabs:
            w.setVisible(False)
            root.addWidget(w, 1)
        self._stack_host = root
        self.tabs.changed.connect(self._switch)
        self._switch(0)
        self._ready = True

    def _switch(self, idx: int):
        for i, w in enumerate(self._tabs):
            w.setVisible(i == idx)
        self.tabs.setFixedWidth(self.tabs.sizeHint().width())
        # 切分页也要跑该分页的 on_show（否则 03.3 首次切过去时列表是空的）。
        # 构造期的 _switch(0) 用 _ready 挡掉，避免界面还没显示就去连 SSH。
        if getattr(self, "_ready", False):
            cur = self._tabs[idx]
            if hasattr(cur, "on_show"):
                cur.on_show()

    def on_show(self):
        cur = self._tabs[self.tabs.current()]
        if hasattr(cur, "on_show"):
            cur.on_show()

    def apply_lang(self, en: bool):
        return


class _PendingTab(QWidget):
    """未完成分页的占位（保留给后续页面复用，03 三个分页已全部实现）。"""

    def __init__(self, title: str, sub: str, parent=None):
        super().__init__(parent)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(8)
        card = Card(title, caption=sub)
        box = QLabel("该分页正在实现，功能对齐原版「常用工具」对应卡片。")
        box.setAlignment(Qt.AlignmentFlag.AlignCenter)
        box.setStyleSheet(T.label_qss(11, T.MUTED))
        card.body_layout().addWidget(box, 1)
        lay.addWidget(card, 1)


# ---------------------------------------------------------------- 03.1 文件传输
class TransferTab(QWidget):
    # 上传前的远端同名探测结果（worker → GUI）
    overwrite_probe = pyqtSignal(list, list)

    def __init__(self, ctx=None, win=None, parent=None):
        super().__init__(parent)
        self.ctx = ctx
        self.win = win
        self.svc = TransferService(ctx) if ctx is not None else None
        self._local_dir = str(Path.home())
        self._remote_dir = default_home("小脑")   # 默认目标是小脑(PICO) → /home/nav01
        self._tasks: list[dict] = []
        self._stat = {"ok": 0, "fail": 0, "pending": 0}
        self._started_at = ""
        # 两个目标机各记一份远端路径：切回小脑时不该还停在大脑的目录里。
        self._remote_paths: dict[str, str] = {"小脑": "", "大脑": ""}
        self._home_cache: dict[str, str] = {}
        self._last_target = "小脑"
        self._build()

        if self.svc:
            self.svc.row_changed.connect(self._on_row)
            self.svc.progress.connect(self._on_progress)
            self.svc.finished.connect(self._on_finished)
            self.svc.log.connect(self._on_log)
        self.overwrite_probe.connect(self._ask_overwrite)

    # ---------------- 构建 ----------------
    def _build(self):
        root = QHBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(12)

        root.addWidget(self._build_transfer_card(), 1)
        root.addWidget(self._build_right_column())

    def _build_transfer_card(self) -> QFrame:
        card = Card("文件传输", header_h=48)
        self.card_transfer = card
        card.setStyleSheet(T.card_qss())
        body = card.body_layout()
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(0)

        # --- 工具行 46：传输目标（设计稿只留这一段，上传入口改成选中后点箭头）---
        bar = QFrame()
        bar.setFixedHeight(46)
        bar.setStyleSheet("background:transparent;border:none;")
        bl = QHBoxLayout(bar)
        bl.setContentsMargins(16, 0, 14, 0)
        bl.setSpacing(8)
        lb = QLabel("传输目标")
        lb.setStyleSheet(T.label_qss(11, T.INK2))
        bl.addWidget(lb)
        self._target_items = ["小脑", "大脑"]
        self.seg_target = Segmented(self._target_items, 0, pad=12, height=28,
                                    seg_height=24, radius=14, seg_radius=12,
                                    fs=11, bg="#E9ECF2", active_color=T.PRIMARY)
        self.seg_target.changed.connect(self._on_target_changed)
        bl.addWidget(self.seg_target)
        bl.addStretch(1)
        body.addWidget(bar)

        # --- 双栏（设计稿 03.1）：目录导航 + 四列表头 ---
        panes = QWidget()
        panes.setStyleSheet("background:transparent;border:none;")
        pl = QHBoxLayout(panes)
        pl.setContentsMargins(12, 0, 12, 12)
        pl.setSpacing(8)

        self.pane_local = BrowsePane(
            "本地计算机", f"本机 · {local_ip()}",
            loader=self._local_loader, mkdir=self._mkdir_local, row_h=30,
        )
        pl.addWidget(self.pane_local, 1)

        arrows = QWidget()
        arrows.setFixedWidth(40)
        arrows.setStyleSheet("background:transparent;border:none;")
        al = QVBoxLayout(arrows)
        al.setContentsMargins(0, 0, 0, 0)
        al.setSpacing(8)
        al.addStretch(1)
        self.btn_send = self._arrow_btn("→", "上传所选文件 / 文件夹")
        self.btn_send.clicked.connect(self._on_send)
        al.addWidget(self.btn_send, 0, Qt.AlignmentFlag.AlignHCenter)
        self.btn_recv = self._arrow_btn("←", "下载所选文件 / 文件夹")
        self.btn_recv.clicked.connect(self._on_recv)
        al.addWidget(self.btn_recv, 0, Qt.AlignmentFlag.AlignHCenter)
        al.addStretch(1)
        pl.addWidget(arrows)

        self.pane_remote = BrowsePane(
            "远程计算机 · 小脑", "",
            loader=self._remote_loader, mkdir=self._mkdir_remote,
            posix=True, row_h=30, home=self._remote_dir,
        )
        pl.addWidget(self.pane_remote, 1)
        self.pane_local.set_path(self._local_dir, reload=False)
        self.pane_remote.set_path(self._remote_dir, reload=False)
        # 远端路径一变就更新表头副标题（「目标 x.x.x.x · /home/xxx」）
        self.pane_remote.path_changed.connect(lambda _p: self._refresh_titles())

        body.addWidget(panes, 1)

        # --- 底部 42 ---
        foot = QFrame()
        foot.setFixedHeight(42)
        foot.setStyleSheet(
            f"background:#FBFCFD;border:none;border-top:1px solid {T.LINE_SOFT};"
            "border-bottom-left-radius:8px;border-bottom-right-radius:8px;"
        )
        fl = QHBoxLayout(foot)
        fl.setContentsMargins(16, 0, 14, 0)
        fl.setSpacing(10)
        self.lbl_footer = QLabel("待命")
        self.lbl_footer.setStyleSheet(T.label_qss(10, T.INK2))
        fl.addWidget(self.lbl_footer)
        fl.addStretch(1)
        track = QFrame()
        track.setFixedSize(120, 4)
        track.setStyleSheet(f"background:{T.LINE};border:none;border-radius:2px;")
        tl = QHBoxLayout(track)
        tl.setContentsMargins(0, 0, 0, 0)
        tl.setSpacing(0)
        self.bar_fill = QFrame()
        self.bar_fill.setFixedHeight(4)
        self.bar_fill.setStyleSheet(
            f"background:{T.SUCCESS};border:none;border-radius:2px;"
        )
        self.bar_fill.setFixedWidth(0)
        tl.addWidget(self.bar_fill)
        tl.addStretch(1)
        fl.addWidget(track)
        self.btn_cancel = PillButton("取消", T.INK2, T.SURFACE, T.BTN_BORDER,
                                     radius=8, height=24, fs=10, pad=10)
        self.btn_cancel.set_enabled(False)
        self.btn_cancel.setToolTip("取消只停后续任务，已传完的文件保留在远端")
        self.btn_cancel.clicked.connect(self._on_cancel_transfer)
        fl.addWidget(self.btn_cancel)
        body.addWidget(foot)
        self._track = track
        return card

    def _arrow_btn(self, glyph: str, tip: str) -> PillButton:
        """设计稿 03.1 中间是两个圆形按钮（直径 30，圆角 15）。"""
        b = PillButton(glyph, T.PRIMARY, T.SURFACE, T.BTN_BORDER,
                       radius=15, height=30, pad=0, mono=True, fs=13)
        b.setFixedWidth(30)
        b.setToolTip(tip)
        b._label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        return b

    def _build_right_column(self) -> QWidget:
        col = QWidget()
        col.setFixedWidth(340)
        col.setStyleSheet("background:transparent;border:none;")
        cl = QVBoxLayout(col)
        cl.setContentsMargins(0, 0, 0, 0)
        cl.setSpacing(12)

        # --- 传输队列 ---
        qcard = Card("传输队列", caption="0 个任务", header_h=44, action="清空")
        qcard.action_map["清空"].clicked.connect(self._on_clear_queue)
        qbody = qcard.body_layout()
        qbody.setContentsMargins(0, 0, 0, 0)
        qbody.setSpacing(0)
        self.queue_list = QListWidget()
        self.queue_list.setFrameShape(QFrame.Shape.NoFrame)
        self.queue_list.setStyleSheet(
            f"QListWidget{{background:transparent;border:none;{T.font(11, 'regular')}}}"
            "QListWidget::item{height:34px;border:none;}"
        )
        qbody.addWidget(self.queue_list, 1)
        qwrap = QWidget()
        qwrap.setStyleSheet("background:transparent;border:none;")
        qwl = QVBoxLayout(qwrap)
        qwl.setContentsMargins(14, 2, 14, 8)
        qwl.setSpacing(0)
        qwl.addWidget(self.queue_list)
        qbody.addWidget(qwrap, 1)
        self.card_queue = qcard
        cl.addWidget(qcard)
        self._queue_rows = 0
        self.queue_list.setFixedHeight(0)

        # --- 本次汇总 ---
        scard = Card("本次汇总", caption="— 起", header_h=44)
        self.card_sum = scard
        sbody = scard.body_layout()
        sbody.setContentsMargins(14, 0, 14, 14)
        sbody.setSpacing(8)
        stats = QHBoxLayout()
        stats.setContentsMargins(0, 0, 0, 0)
        stats.setSpacing(8)
        self._stat_vals = {}
        for key, title, color in (("ok", "成功", T.SUCCESS), ("fail", "失败", T.DANGER),
                                  ("pending", "排队", T.MUTED), ("secs", "用时", T.PRIMARY)):
            box = QFrame()
            box.setFixedHeight(54)
            box.setStyleSheet(f"background:{T.FIELD_BG};border:none;border-radius:6px;")
            bl = QVBoxLayout(box)
            bl.setContentsMargins(0, 0, 0, 0)
            bl.setSpacing(2)
            bl.setAlignment(Qt.AlignmentFlag.AlignCenter)
            val = QLabel("0" if key != "secs" else "—")
            val.setAlignment(Qt.AlignmentFlag.AlignCenter)
            val.setStyleSheet(T.label_qss(14 if key == "secs" else 16, color,
                                          "medium", title=False))
            cap = QLabel(title)
            cap.setAlignment(Qt.AlignmentFlag.AlignCenter)
            cap.setStyleSheet(T.label_qss(10, T.INK2))
            bl.addWidget(val)
            bl.addWidget(cap)
            stats.addWidget(box, 1)
            self._stat_vals[key] = val
        sbody.addLayout(stats)
        cl.addWidget(scard)

        # --- 传输设置 ---
        ocard = Card("传输设置", caption="", header_h=44)
        self.card_opt = ocard
        obody = ocard.body_layout()
        obody.setContentsMargins(14, 0, 14, 14)
        obody.setSpacing(10)
        from PyQt6.QtWidgets import QCheckBox

        self.cb_verify = QCheckBox("传输后校验大小")
        self.cb_backup = QCheckBox("覆盖前备份 .bak")
        self.cb_keep = QCheckBox("保留权限与时间戳")
        for i, cb in enumerate((self.cb_verify, self.cb_backup, self.cb_keep)):
            cb.setStyleSheet(
                f"QCheckBox{{color:{T.INK if i < 2 else T.INK2};{T.font(11, 'regular')}"
                "spacing:8px;}"
                f"QCheckBox::indicator{{width:13px;height:13px;border-radius:3px;"
                f"border:1px solid {T.BTN_BORDER};background:{T.SURFACE};}}"
                f"QCheckBox::indicator:checked{{background:{T.PRIMARY};"
                f"border:1px solid {T.PRIMARY};}}"
            )
            cb.setChecked(i < 2)
            obody.addWidget(cb)
        # 「保留权限与时间戳」原版无实现，置灰不可勾（避免假承诺）
        self.cb_keep.setEnabled(False)
        self.cb_keep.setToolTip("paramiko SFTP 不支持保留属主/时间戳，原版亦未实现")

        note = QFrame()
        note.setStyleSheet(f"background:{T.FIELD_BG};border:none;border-radius:6px;")
        nl = QVBoxLayout(note)
        nl.setContentsMargins(10, 10, 10, 10)
        nl.setSpacing(8)
        for text in (
            "小脑走大脑的跳转通道，本机直达地址由小脑自报，不用手填。",
            "文件夹按文件逐个入队，单个文件失败不中断整个队列。",
            "取消只停后续任务，已传完的文件保留在远端。",
        ):
            lb = QLabel(text)
            lb.setWordWrap(True)
            lb.setStyleSheet(T.label_qss(10, T.INK2))
            nl.addWidget(lb)
        nl.addStretch(1)
        obody.addWidget(note, 1)
        cl.addWidget(ocard)
        # 服务操作卡（重启嵌入式 / 重启中间件 / 拉两路日志）已按现场要求迁出：
        # 两个重启按钮进了「状态监控」，拉日志进了「日志排查」的本地结果包卡。
        return col

    # ---------------- 标题 / 目标机 ----------------
    def _target(self) -> str:
        # 索引取原文：英文态下按钮显示 PICO/ORIN，SSH 目标判据仍是中文。
        idx = self.seg_target.current()
        return self._target_items[idx] if 0 <= idx < len(self._target_items) else "小脑"

    def _host_of(self, target: str) -> str:
        client = (self.ctx.ssh_big if target == "大脑" else self.ctx.ssh) if self.ctx else None
        return str(getattr(client, "host", "") or "-")

    def _target_home(self, target: str) -> str:
        """目标机的家目录（每台机只问一次；问不到按机器回落）。"""
        cached = self._home_cache.get(target)
        if cached:
            return cached
        home = ""
        if self.svc is not None:
            try:
                home = self.svc.remote_home(target)
            except Exception:  # noqa: BLE001
                home = ""
        # 小脑 /home/nav01、大脑 /home/naviai —— 别再无脑回落 naviai
        home = str(home or "").strip() or default_home(target)
        self._home_cache[target] = home
        return home

    def _refresh_titles(self):
        target = self._target()
        host = self._host_of(target)
        self.pane_local.set_subtitle(f"本机 · {local_ip()}")
        self.pane_remote.set_title(f"远程计算机 · {target}")
        self.pane_remote.set_subtitle(host if host != "-" else "未连接")
        self.card_transfer.set_caption(f"目标 {host} · {self.pane_remote.path()}")
        self.card_opt.set_caption(f"{target} · {host}")

    def _on_target_changed(self, idx: int):
        """切小脑 / 大脑：各自记住自己的目录，而不是沿用对方的路径。

        早先切过去还停在上一个目标机的路径上，大脑上没有 /home/naviai/xxx 时
        远端直接读不出来 —— 现场看到的就是「远端刷新失败」。
        """
        new_target = self._target()
        if self._last_target != new_target:
            self._remote_paths[self._last_target] = self.pane_remote.path()
        self._last_target = new_target
        home = self._target_home(new_target)
        path = self._remote_paths.get(new_target) or home
        self._remote_paths[new_target] = path
        self.pane_remote.set_home(home)
        self.pane_remote.set_path(path, reload=False)
        self._refresh_titles()
        self.pane_remote.refresh()

    # ---------------- 生命周期 ----------------
    def on_show(self):
        self._refresh_titles()
        target = self._target()
        if not self._remote_paths.get(target):
            home = self._target_home(target)
            self.pane_remote.set_home(home)
            self.pane_remote.set_path(home, reload=False)
            self._remote_paths[target] = home
        else:
            self.pane_remote.set_home(self._home_cache.get(target)
                                      or self.pane_remote.home())
        self._last_target = target
        self.pane_local.refresh()
        self.pane_remote.refresh()

    # ---------------- 目录数据 ----------------
    def _local_loader(self, path: str) -> list[dict]:
        import stat as _stat
        rows = []
        base = Path(path)
        for entry in base.iterdir():
            try:
                st = entry.stat()
                rows.append({"name": entry.name, "is_dir": entry.is_dir(),
                             "size": st.st_size, "mtime": st.st_mtime,
                             "mode": _stat.filemode(st.st_mode),
                             "hidden": entry.name.startswith(".")})
            except OSError:
                continue          # 权限不足 / 断链跳过，不打断整列
        return rows

    def _mkdir_local(self, path: str, name: str):
        os.makedirs(os.path.join(path, name), exist_ok=False)

    def _remote_loader(self, path: str):
        if self.svc is None:
            raise RuntimeError("未建立传输服务")
        target = self._target()
        try:
            return self.svc.listdir(target, path)
        except Exception:
            # 粘贴进来的是**文件**地址：退到它所在的目录并选中该文件。
            name = posixpath.basename(path.rstrip("/"))
            parent = posixpath.dirname(path.rstrip("/")) or "/"
            if name and parent != path and self.svc.isfile(target, path):
                return {"path": parent, "select": name,
                        "rows": self.svc.listdir(target, parent)}
            raise

    def _mkdir_remote(self, path: str, name: str):
        if self.svc is not None:
            try:
                sftp = self.svc.browse_sftp(self._target())
                sftp.mkdir(f"{path.rstrip('/')}/{name}")
                return
            except Exception:
                pass
        client = (self.ctx.ssh_big if self._target() == "大脑" else self.ctx.ssh) \
            if self.ctx else None
        if client is None or not getattr(client, "sftp", None):
            raise RuntimeError(f"请先连接 SSH（{self._target()}）")
        client.sftp.mkdir(f"{path.rstrip('/')}/{name}")

    # 兼容旧调用点（_on_finished 结束刷新）
    def _refresh_local(self):
        self.pane_local.refresh()

    def _refresh_remote(self):
        self.pane_remote.refresh()

    # ---------------- 入队 ----------------
    def _enqueue(self, tasks: list[dict], direction_label: str):
        if not tasks:
            return
        self._tasks.extend(tasks)
        self._stat["pending"] += len(tasks)
        for t in tasks:
            item = QListWidgetItem()
            item.setSizeHint(QSize(0, 34))
            self.queue_list.addItem(item)
            self._render_queue_row(item, t)
        self.card_queue.set_caption(f"{len(self._tasks)} 个任务")
        self._sync_queue_height()
        self._update_stats()
        BUS.info(f"[UI] {direction_label}入队 {len(tasks)} 项 → {self._remote_dir}")
        self._run_queue()

    def _render_queue_row(self, item: QListWidgetItem, task: dict, status: str = "排队"):
        arrow = "↑ 上传" if task["dir"] == "upload" else "↓ 下载"
        color = {"成功": T.SUCCESS, "失败": T.DANGER, "排队": T.MUTED,
                 "传输中…": T.PRIMARY, "已取消": T.MUTED}.get(status, T.INK2)
        row = QWidget()
        row.setStyleSheet("background:transparent;border:none;")
        rl = QHBoxLayout(row)
        rl.setContentsMargins(0, 0, 0, 0)
        rl.setSpacing(8)
        left = QVBoxLayout()
        left.setContentsMargins(0, 0, 0, 0)
        left.setSpacing(0)
        name = QLabel(task.get("name") or "-")
        name.setStyleSheet(T.label_qss(11, T.INK))
        meta = QLabel(task.get("meta") or human_size(task.get("size")))
        meta.setStyleSheet(T.label_qss(10, T.MUTED))
        left.addWidget(name)
        left.addWidget(meta)
        rl.addLayout(left, 1)
        dir_lbl = QLabel(arrow)
        dir_lbl.setStyleSheet(T.label_qss(10, T.INK2))
        rl.addWidget(dir_lbl)
        st = QLabel(status)
        st.setStyleSheet(T.label_qss(10, color))
        rl.addWidget(st)
        self.queue_list.setItemWidget(item, row)

    def _on_send(self):
        rows = self.pane_local.selected_rows()
        if not rows:
            BUS.warn("[WARN] 先在左侧选择要上传的文件或文件夹")
            return
        remote_dir = self.pane_remote.path()
        tasks = []
        for r in rows:
            name, local = r["name"], r["path"]
            remote = f"{remote_dir.rstrip('/')}/{name}"
            if r.get("is_dir"):
                files = sum(len(f) for _r, _d, f in os.walk(local))
                tasks.append({"dir": "upload", "kind": "dir", "local": local,
                              "remote": remote, "size": dir_total_bytes(local),
                              "name": name + "/", "meta": f"{files} 个文件"})
            else:
                try:
                    size = os.path.getsize(local)
                except OSError:
                    size = 0
                tasks.append({"dir": "upload", "kind": "file", "local": local,
                              "remote": remote, "size": size, "name": name})
        self._preflight(tasks)

    # ---------------- 覆盖前确认 ----------------
    def _preflight(self, tasks: list[dict]):
        """上传前探测远端同名项；有冲突才弹确认。

        探测本身是 SFTP stat（网络 IO），放到后台线程做，避免 GUI 线程卡住；
        结果经 `overwrite_probe` 回到主线程再弹窗（弹窗必须在 GUI 线程）。
        """
        if not tasks:
            return
        client = (self.ctx.ssh_big if self._target() == "大脑" else self.ctx.ssh) \
            if self.ctx else None
        if client is None or not getattr(client, "sftp", None):
            self._enqueue(tasks, "上传")
            return
        target = self._target()

        def work():
            existed = []
            for t in tasks:
                try:
                    if self.svc is not None:
                        hit = self.svc.exists(target, t["remote"])
                    else:
                        hit = client.remote_exists(t["remote"])
                    if hit:
                        existed.append(t.get("name") or t["remote"])
                except Exception:  # noqa: BLE001
                    pass          # 探测失败按「不存在」处理，不阻塞传输
            self.overwrite_probe.emit(tasks, existed)

        import threading
        threading.Thread(target=work, daemon=True).start()

    def _ask_overwrite(self, tasks: list[dict], existed: list[str]):
        if not existed:
            self._enqueue(tasks, "上传")
            return
        total = sum(int(t.get("size") or 0) for t in tasks)
        head = "、".join(existed[:5]) + ("…" if len(existed) > 5 else "")
        msg = (f"本次 {len(tasks)} 项（{human_size(total)}），"
               f"其中 {len(existed)} 项在远端已存在，将被覆盖：\n{head}\n\n继续传输？")
        ans = confirm(self, "确认覆盖", msg,
                      ok_text="继续传输", cancel_text="取消")
        if ans != "ok":
            BUS.warn(f"[WARN] 已取消：{len(tasks)} 项未传输")
            return
        self._enqueue(tasks, "上传")

    def _on_cancel_transfer(self):
        if not self.svc or not self.svc.is_running():
            return
        self.svc.cancel()
        BUS.warn("[WARN] 已请求取消：当前文件传完后停止后续任务")

    def _on_recv(self):
        rows = self.pane_remote.selected_rows()
        if not rows:
            BUS.warn("[WARN] 先在右侧选择要下载的文件或文件夹")
            return
        local_dir = self.pane_local.path()
        tasks = []
        for r in rows:
            name, remote = r["name"], r["path"]
            local = os.path.join(local_dir, name)
            if r.get("is_dir"):
                tasks.append({"dir": "download", "kind": "dir", "remote": remote,
                              "local": local, "size": 0, "name": name + "/",
                              "meta": "文件夹"})
            else:
                size = int(r.get("size") or 0)
                if not size:
                    try:
                        st = self.ctx_remote_stat(remote)
                        size = int(getattr(st, "st_size", 0) or 0) if st is not None else 0
                    except Exception:  # noqa: BLE001
                        size = 0
                tasks.append({"dir": "download", "kind": "file", "local": local,
                              "remote": remote, "size": size, "name": name})
        self._enqueue(tasks, "下载")

    def ctx_remote_stat(self, remote_path: str):
        if self.svc is not None:
            try:
                sftp = self.svc.browse_sftp(self._target())
                return sftp.stat(remote_path)
            except Exception:  # noqa: BLE001
                pass
        client = (self.ctx.ssh_big if self._target() == "大脑" else self.ctx.ssh) if self.ctx else None
        if not client or not getattr(client, "sftp", None):
            return None
        return client.remote_stat(remote_path)

    # ---------------- 执行 / 回调 ----------------
    def _run_queue(self):
        if not self.svc or self.svc.is_running():
            return
        pending = [t for t in self._tasks if t.get("_state", "排队") == "排队"]
        if not pending:
            return
        for t in pending:
            t["_state"] = "传输中…"
        self._started_at = self._started_at or datetime.now().strftime("%H:%M")
        self.card_sum.set_caption(f"{self._started_at} 起")
        self._pending_view = pending
        started = self.svc.start(
            [{k: v for k, v in t.items() if not k.startswith("_")} for t in pending],
            verify=self.cb_verify.isChecked(),
            backup=self.cb_backup.isChecked(),
            target=self._target(),
        )
        if not started:
            # ⚠️ start() 被拒（SSH 未连接 / 已有任务在跑）时必须把状态回滚成「排队」，
            #    否则这些任务永远停在「传输中…」，之后连上了也再传不动（只挑「排队」的）。
            for t in pending:
                t["_state"] = "排队"
            self._repaint_queue()
            return
        self.btn_cancel.set_enabled(True)

    def _repaint_queue(self):
        for i, t in enumerate(self._tasks):
            if i < self.queue_list.count():
                self._render_queue_row(self.queue_list.item(i), t,
                                       t.get("_state", "排队"))

    def _on_row(self, payload: dict):
        idx = payload.get("index", -1)
        items = getattr(self, "_pending_view", [])
        if idx < 0 or idx >= len(items):
            return
        task = items[idx]
        task["_state"] = payload.get("status", "")
        # 队列里找到对应行（按顺序，_pending_view 与队列尾部对齐）
        offset = len(self._tasks) - len(items)
        row = offset + idx
        if 0 <= row < self.queue_list.count():
            item = self.queue_list.item(row)
            self._render_queue_row(item, task, payload.get("status", ""))

    def _on_progress(self, done: int, total: int, name: str):
        ratio = (done / total) if total else 0
        self.bar_fill.setFixedWidth(int(self._track.width() * min(ratio, 1.0)))
        pct = int(ratio * 100)
        self.lbl_footer.setText(
            f"{name} · {human_size(done)} / {human_size(total)} · {pct}%"
        )

    def _on_finished(self, payload: dict):
        self.btn_cancel.set_enabled(False)
        self._stat["ok"] += int(payload.get("ok") or 0)
        self._stat["fail"] += int(payload.get("fail") or 0)
        self._stat["pending"] = max(0, self._stat["pending"] - int(payload.get("total") or 0))
        self._update_stats()
        self.bar_fill.setFixedWidth(self._track.width() if not payload.get("fail") else self.bar_fill.width())
        self.lbl_footer.setText(
            f"成功 {payload.get('ok', 0)} / 失败 {payload.get('fail', 0)} · "
            f"用时 {payload.get('secs', 0):.1f} s"
            + ("（已取消）" if payload.get("aborted") else "")
        )
        self._stat_vals["secs"].setText(f"{payload.get('secs', 0):.1f}s")
        if payload.get("fail"):
            for err in (payload.get("errors") or [])[:3]:
                BUS.error(f"[ERR] 传输失败：{err}")
        self._refresh_remote()
        self._refresh_local()
        # 传输期间入队的任务留在「排队」等下一轮，这里续上，不用用户再点一次
        if any(t.get("_state", "排队") == "排队" for t in self._tasks):
            QTimer.singleShot(0, self._run_queue)

    def _on_log(self, level: str, text: str):
        BUS.push(text, level)

    def _sync_queue_height(self):
        """队列卡按行数自适应（最多 5 行，超出滚动），空队列只留表头。"""
        rows = min(self.queue_list.count(), 5)
        self.queue_list.setFixedHeight(rows * 34)
        self._queue_rows = rows

    def _update_stats(self):
        self._stat_vals["ok"].setText(str(self._stat["ok"]))
        self._stat_vals["fail"].setText(str(self._stat["fail"]))
        self._stat_vals["pending"].setText(str(self._stat["pending"]))

    def _on_clear_queue(self):
        if self.svc and self.svc.is_running():
            BUS.warn("[WARN] 传输进行中，先取消再清空")
            return
        self._tasks.clear()
        self.queue_list.clear()
        self._stat = {"ok": 0, "fail": 0, "pending": 0}
        self._started_at = ""
        self.card_queue.set_caption("0 个任务")
        self._sync_queue_height()
        self.card_sum.set_caption("— 起")
        self.bar_fill.setFixedWidth(0)
        self.lbl_footer.setText("待命")
        self._update_stats()
