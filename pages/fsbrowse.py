"""可复用的「目录浏览面板」。

设计稿 03.1（文件传输的本地/远程两栏）与 03.3 / 03.4（远端文件选取、选择文件弹窗）
是同一套交互：`↑ 上一级 + 可编辑路径 + 刷新`、`新建文件夹 + 名称过滤`、
`名称 / 大小 / 类型 / 修改时间` 四列。

原来各页各写一套 QTreeWidget，路径只能靠列表里的 `..` 行双击返回，窄栏里
`..` 行不显眼 ⇒ 现场反馈「没办法返回上一级」。这里统一成一个组件：
路径行永远有「↑ 上一级」按钮，路径框可直接输入回退。
"""

from __future__ import annotations

import os
import posixpath
import re
from datetime import datetime

from PyQt6.QtCore import QEvent, Qt, QThread, QTimer, pyqtSignal
from PyQt6.QtGui import QColor
from PyQt6.QtWidgets import (
    QFrame, QHBoxLayout, QLabel, QLineEdit, QStyle,
    QStyledItemDelegate, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget,
)

from services.logbus import BUS
from services.transfer import human_size
from ui import theme as T
from ui.dialogs import pick_item, prompt_name
from ui.widgets import ClickLabel, PillButton

# 类型列（设计稿样例：文件夹 / 压缩包 / YAML / PDF）
_EXT_KIND = {
    ".yaml": "YAML", ".yml": "YAML", ".toml": "TOML", ".json": "JSON",
    ".zip": "压缩包", ".gz": "压缩包", ".tgz": "压缩包", ".xz": "压缩包",
    ".tar": "压缩包", ".bz2": "压缩包", ".7z": "压缩包", ".run": "安装包",
    ".deb": "安装包", ".pdf": "PDF", ".log": "日志", ".csv": "CSV",
    ".txt": "文本", ".md": "Markdown", ".py": "Python", ".sh": "Shell",
    ".so": "库文件", ".bin": "二进制",
}
_PKG_SUFFIX = (".tar.gz", ".tar.xz", ".tar.bz2", ".tar.zst")

# 远端「漏了前导斜杠」的常见顶层目录：命中就当绝对路径补斜杠
_POSIX_TOP_DIRS = {
    "home", "root", "opt", "tmp", "usr", "var", "etc", "mnt", "media",
    "srv", "snap", "boot", "dev", "proc", "sys", "run", "lib", "bin", "sbin",
}


def clean_path_text(text: str) -> str:
    """清理粘贴进来的路径。

    资源管理器「复制为路径」带一对双引号，PowerShell 也常带单引号；直接送到
    `abspath` 会把它当成文件名的一部分，于是「输入了路径却跳不过去」。
    这里只去掉**成对**的首尾引号与空白，不动路径内部的字符。
    """
    s = str(text or "").strip()
    if len(s) >= 2 and s[0] == s[-1] and s[0] in "\"'":
        s = s[1:-1].strip()
    return s



def natural_key(text: str):
    """数字段按数值比较（`session_2.csv` 排在 `session_10.csv` 前面）。"""
    out = []
    for part in re.split(r"(\d+)", text or ""):
        if not part:
            continue
        try:
            out.append((1, int(part), ""))
        except ValueError:
            out.append((0, 0, part.lower()))
    return out


def kind_of(name: str, is_dir: bool) -> str:
    if is_dir:
        return "文件夹"
    low = (name or "").lower()
    if low.endswith(_PKG_SUFFIX):
        return "压缩包"
    ext = os.path.splitext(low)[1]
    if not ext:
        return "文件"
    return _EXT_KIND.get(ext, ext[1:].upper())


def fmt_mtime(ts) -> str:
    try:
        return datetime.fromtimestamp(float(ts)).strftime("%m-%d %H:%M")
    except (TypeError, ValueError, OSError):
        return "-"


class _Loader(QThread):
    """目录列举丢到线程（SFTP listdir 会阻塞 UI）。"""

    # ⚠️ 第二个参数必须是 object 而不是 list：loader 允许回 dict
    #    （{"path","rows","select"}，文件地址退父目录用），signal 声明成 list 时
    #    PyQt 会按类型转换，dict 直接变成空列表 —— 表现为「输入文件地址没反应」。
    done = pyqtSignal(str, object)
    failed = pyqtSignal(str, str)

    def __init__(self, path: str, fn, parent=None):
        super().__init__(parent)
        self._path = path
        self._fn = fn

    def run(self):
        try:
            # ⚠️ 不要在这里 `list(...)` 强转：loader 允许直接回一个
            #    {"path","rows","select"} 的字典（「输入的是文件」时退父目录用），
            #    强转会把字典变成键名列表，列表出来就是空表。
            data = self._fn(self._path)
            self.done.emit(self._path, [] if data is None else data)
        except Exception as e:  # noqa: BLE001
            self.failed.emit(self._path, str(e))


class _NoFocusDelegate(QStyledItemDelegate):
    """去掉选中行外面那圈黑框。

    Windows 11 风格在 `State_HasFocus` 时给当前项画一个圆角描边，
    QSS 的 `item:selected{border:none}` 压不住它（样式串没错、也不报错）。
    这里在绘制前把焦点位从 option 里剔掉，选中底色仍由 QSS 决定。
    """

    def paint(self, p, opt, idx):
        opt.state &= ~QStyle.StateFlag.State_HasFocus
        super().paint(p, opt, idx)


class BrowsePane(QFrame):
    """目录浏览面板。

    loader(path) -> [{"name","is_dir","size","mtime"}, ...]
    mkdir(path, name) -> None（缺省则不显示「新建文件夹」）
    """

    file_activated = pyqtSignal(str)      # 双击文件（文件夹自己处理跳转）
    path_changed = pyqtSignal(str)
    selection_changed = pyqtSignal()

    def __init__(self, title: str = "", subtitle: str = "", *,
                 loader=None, mkdir=None, compact: bool = False,
                 posix: bool = False, framed: bool = True, row_h: int = 30,
                 show_title: bool = True, home: str = "", parent=None):
        super().__init__(parent)
        self._loader = loader
        self._mkdir_fn = mkdir
        self._compact = compact
        self._posix = posix
        self._row_h = row_h
        self._show_title = show_title
        self._rows: list[dict] = []
        self._home = str(home or "")
        self._path = self._clean_home()
        self._filter = ""
        self._show_hidden = False
        # 访问过的路径（最近的在前，最多 12 条）——对应旧版「地址栏下拉历史」
        self._history: list[str] = []
        self._worker = None
        # 同一时刻只允许一个列举线程在跑：SFTP 会话不是线程安全的，
        # 连点几次刷新会让两个线程同时 listdir_attr → 远端直接报会话错误。
        self._loading = False
        self._pending = False
        self._select_pending = ""
        self.setObjectName("BrowsePane")
        if framed:
            self.setStyleSheet(
                f"#BrowsePane{{background:{T.SURFACE};"
                f"border:1px solid {T.LINE};border-radius:8px;}}")
        else:
            self.setStyleSheet("#BrowsePane{background:transparent;border:none;}")
        self._build(title, subtitle)
        self._sync_path_text()

    # ---------------- 构建 ----------------
    def _build(self, title: str, subtitle: str):
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)

        if self._show_title:
            head = QFrame()
            head.setFixedHeight(38)
            head.setStyleSheet("background:transparent;border:none;")
            hl = QHBoxLayout(head)
            hl.setContentsMargins(14, 0, 14, 0)
            hl.setSpacing(8)
            self.lbl_title = QLabel(title)
            self.lbl_title.setStyleSheet(T.label_qss(12, T.INK, "bold"))
            self.lbl_sub = QLabel(subtitle)
            self.lbl_sub.setStyleSheet(T.label_qss(10, T.MUTED))
            hl.addWidget(self.lbl_title)
            hl.addStretch(1)
            hl.addWidget(self.lbl_sub)
            lay.addWidget(head)

        # --- 路径行：↑ 上一级 | 路径（可编辑） | 刷新 ---
        prow = QFrame()
        prow.setFixedHeight(42)
        prow.setStyleSheet("background:transparent;border:none;")
        pl = QHBoxLayout(prow)
        pl.setContentsMargins(10, 0, 10, 0)
        pl.setSpacing(6)
        # 与顶栏 / 各页胶囊按钮同一套规格（28 高 / r14 / 12 内边距 / 11px），
        # 箭头单独走等宽字体，否则宋体把 ↑ 撑成半个汉字宽，按钮看着是两截（2026-11-25）
        self.btn_up = PillButton("上一级", T.INK2, T.SURFACE, T.BTN_BORDER,
                                 weight="regular", icon="↑")
        self.btn_up.setToolTip("返回上一级目录")
        self.btn_up.clicked.connect(self.go_up)
        pl.addWidget(self.btn_up)
        self.ed_path = QLineEdit()
        self.ed_path.setFixedHeight(28)
        self.ed_path.setPlaceholderText("输入路径后回车")
        self.ed_path.setStyleSheet(
            f"QLineEdit{{background:{T.FIELD_BG};border:1px solid transparent;"
            f"border-radius:6px;padding:0 8px;color:{T.INK};"
            f"{T.font(11, 'regular', mono=True)}}}"
            f"QLineEdit:focus{{border:1px solid {T.PRIMARY};background:{T.SURFACE};}}")
        self.ed_path.returnPressed.connect(self._on_path_entered)
        pl.addWidget(self.ed_path, 1)
        self.btn_refresh = ClickLabel("刷新", 10, T.PRIMARY, "regular")
        self.btn_refresh.setToolTip("按输入框里的路径重新读取（回车同样生效）")
        self.btn_refresh.clicked.connect(self.refresh)
        pl.addWidget(self.btn_refresh)
        self.btn_history = ClickLabel("历史", 10, T.INK2, "regular")
        self.btn_history.setToolTip("最近访问过的 12 个路径")
        self.btn_history.clicked.connect(self._on_history)
        pl.addWidget(self.btn_history)
        lay.addWidget(prow)

        # --- 操作行：+ 新建文件夹 | 名称过滤 ---
        orow = QFrame()
        orow.setFixedHeight(40)
        orow.setStyleSheet("background:transparent;border:none;")
        ol = QHBoxLayout(orow)
        ol.setContentsMargins(10, 0, 10, 0)
        ol.setSpacing(8)
        if self._mkdir_fn is not None:
            self.btn_mkdir = ClickLabel("+ 新建文件夹", 10, T.PRIMARY, "regular")
            self.btn_mkdir.clicked.connect(self._on_mkdir)
            ol.addWidget(self.btn_mkdir)
        else:
            ol.addSpacing(2)
        self.btn_hidden = ClickLabel("显示隐藏", 10, T.MUTED, "regular")
        self.btn_hidden.setToolTip("切换是否显示以 . 开头的隐藏项")
        self.btn_hidden.clicked.connect(self._toggle_hidden)
        ol.addWidget(self.btn_hidden)
        if not self._compact:
            ol.addStretch(1)        # 宽栏：搜索框靠右固定宽；窄栏让它吃满剩余
        self.ed_filter = QLineEdit()
        self.ed_filter.setFixedHeight(28)
        self.ed_filter.setPlaceholderText("搜索文件名…")
        if self._compact:
            self.ed_filter.setMinimumWidth(90)      # 窄栏里随宽度伸展
        else:
            self.ed_filter.setFixedWidth(180)
        self.ed_filter.setStyleSheet(
            f"QLineEdit{{background:{T.FIELD_BG};border:1px solid transparent;"
            f"border-radius:13px;padding:0 10px;color:{T.INK};"
            f"{T.font(10, 'regular')}}}"
            f"QLineEdit:focus{{border:1px solid {T.PRIMARY};background:{T.SURFACE};}}")
        self.ed_filter.textChanged.connect(self._on_filter)
        ol.addWidget(self.ed_filter, 1 if self._compact else 0)
        lay.addWidget(orow)

        # --- 表头 ---
        self._cols = [("名称", 0), ("大小", 64)]
        if not self._compact:
            # 权限列与旧版一致（drwxr-xr-x）。双栏并排时可用宽度只有 ~400 px，
            # 固定列合计超过 260 就会把「名称」压成 7~8 个字符（真机截图里
            # CodeF... / Docum... 全被截断），所以这里把其余列都收紧：
            # 大小 50 / 类型 44 / 权限 66 / 修改时间 74 = 234，名称留 ~160 px。
            self._cols = [("名称", 0), ("大小", 46), ("类型", 40), ("权限", 64),
                          ("修改时间", 82)]
        hdr = QFrame()
        hdr.setFixedHeight(28)
        hdr.setStyleSheet(
            "background:transparent;border:none;"
            f"border-bottom:1px solid {T.LINE_SOFT};")
        hl = QHBoxLayout(hdr)
        # ⚠️ 左右边距必须与列表容器（wrap 的 2px）一致，否则名称列宽度差出来的量
        # 会把「大小 / 类型 / 修改时间」整体顶偏，表头与数值对不上。
        # 右侧还要让出竖滚动条的宽度：滚动条出现后 viewport 变窄，固定列会左移。
        hl.setContentsMargins(2, 0, 2, 0)
        hl.setSpacing(0)
        self._hdr_lay = hl
        for text, width in self._cols:
            lb = QLabel(text)
            lb.setStyleSheet(T.label_qss(10, T.INK2, "medium")
                             + ("" if width else "padding-left:10px;"))
            if width:
                lb.setFixedWidth(width)
                lb.setAlignment(Qt.AlignmentFlag.AlignRight
                                | Qt.AlignmentFlag.AlignVCenter)
            hl.addWidget(lb, 0 if width else 1)
        lay.addWidget(hdr)

        # --- 列表 ---
        self.tree = QTreeWidget()
        self.tree.setColumnCount(len(self._cols))
        self.tree.setHeaderHidden(True)
        self.tree.setRootIsDecorated(False)
        self.tree.setUniformRowHeights(True)
        self.tree.setFrameShape(QFrame.Shape.NoFrame)
        self.tree.setSelectionMode(QTreeWidget.SelectionMode.ExtendedSelection)
        self.tree.setStyleSheet(
            f"QTreeWidget{{background:transparent;border:none;color:{T.INK};"
            f"{T.font(11, 'regular', mono=True)}}}"
            f"QTreeWidget::item{{height:{self._row_h}px;border:none;}}"
            f"QTreeWidget::item:selected{{background:{T.PRIMARY_SOFT};"
            f"color:{T.PRIMARY};}}")
        th = self.tree.header()
        th.setStretchLastSection(False)
        th.setSectionResizeMode(0, th.ResizeMode.Stretch)
        for i, (_t, w) in enumerate(self._cols[1:], start=1):
            th.setSectionResizeMode(i, th.ResizeMode.Fixed)
            self.tree.setColumnWidth(i, w)
        self.tree.itemDoubleClicked.connect(self._on_double_click)
        self.tree.itemSelectionChanged.connect(self.selection_changed.emit)
        self.tree.setItemDelegate(_NoFocusDelegate(self.tree))   # 去掉焦点黑框
        sb = self.tree.verticalScrollBar()
        sb.rangeChanged.connect(lambda *_: self._sync_header_pad())
        sb.installEventFilter(self)
        wrap = QWidget()
        wrap.setStyleSheet("background:transparent;border:none;")
        wl = QVBoxLayout(wrap)
        wl.setContentsMargins(2, 2, 2, 6)
        wl.setSpacing(0)
        wl.addWidget(self.tree)
        lay.addWidget(wrap, 1)

    # ---------------- 表头对齐 ----------------
    def _sync_header_pad(self):
        """表头右侧跟着竖滚动条的显隐走，保证「修改时间」列头和数值齐边。"""
        if not hasattr(self, "_hdr_lay"):
            return
        sb = self.tree.verticalScrollBar()
        extra = T.SCROLL_W if sb.maximum() > sb.minimum() else 0
        self._hdr_lay.setContentsMargins(2, 0, 2 + extra, 0)

    def eventFilter(self, obj, e):
        # 滚动条显隐不发信号，只能靠 Show/Hide 事件补一次对齐
        if e.type() in (QEvent.Type.Show, QEvent.Type.Hide):
            self._sync_header_pad()
        return super().eventFilter(obj, e)

    # ---------------- 路径 ----------------
    def _clean_home(self) -> str:
        if self._home:
            return self._home
        return "/" if self._posix else os.path.expanduser("~")

    def home(self) -> str:
        return self._clean_home()

    def set_home(self, p: str):
        """设置 `~` 与相对路径的基准目录（远端由调用方给真实 home）。"""
        if str(p or "").strip():
            self._home = str(p).strip()

    def _norm(self, p: str) -> str:
        """把用户输入的字符串归一成绝对路径。

        必须容忍现场几种粘贴方式，否则「输入了却跳不过去」：
          - 带引号（资源管理器「复制为路径」）：先剥成对引号；
          - 远端 `~` / `~/xxx` / 相对路径：以 home 为基准展开；
          - 本地 `%USERPROFILE%` 之类的环境变量：expandvars；
          - 空串：回到 home。
        """
        s = clean_path_text(p)
        if self._posix:
            if not s:
                return self.home()
            if s == "~":
                return self.home()
            if s.startswith("~/"):
                rest = s[2:].strip("/")
                s = posixpath.join(self.home().rstrip("/") or "/", rest) if rest else self.home()
            elif not s.startswith("/"):
                # 相对路径两种来源混在一起：
                #   · 现场粘贴时漏了前导斜杠（home/xxx、opt/xxx）→ 按绝对路径补斜杠；
                #   · 真想相对家目录（navi_project）→ 拼到 home 上。
                # 用首段是不是系统顶层目录来区分，比一律补斜杠更贴近现场。
                first = s.split("/", 1)[0]
                if first in _POSIX_TOP_DIRS:
                    s = "/" + s
                else:
                    s = posixpath.join(self.home().rstrip("/") or "/", s)
            return posixpath.normpath(s) or "/"
        if not s:
            return os.path.expanduser("~")
        s = os.path.expandvars(os.path.expanduser(s))
        return os.path.abspath(s)

    def path(self) -> str:
        return self._path

    def _parse_input(self, text: str) -> tuple[str, str]:
        """输入 → (要打开的目录, 要选中的文件名)。

        用户经常直接把**文件**的完整路径粘进来（「文件地址」），本地这边能判断：
        退到它所在的目录并选中该文件；远端拿不到本地 stat，交给 loader 回退。
        """
        target = self._norm(text)
        if not self._posix:
            try:
                if os.path.isfile(target):
                    return os.path.dirname(target) or target, os.path.basename(target)
            except OSError:
                pass
        return target, ""

    def set_path(self, p: str, reload: bool = True, select: str = ""):
        new = self._norm(p)
        changed = new != self._path
        self._path = new
        self._select_pending = select or ""
        self._remember(new)
        self._sync_path_text()
        if changed:
            self.path_changed.emit(self._path)
        if reload:
            self.refresh(commit=False)

    # ---------------- 历史 / 隐藏项 ----------------
    def _remember(self, path: str):
        """记一条访问历史（最近的在前，最多 12 条，与旧版下拉长度一致）。"""
        p = str(path or "").strip()
        if not p:
            return
        if p in self._history:
            self._history.remove(p)
        self._history.insert(0, p)
        del self._history[12:]

    def history(self) -> list[str]:
        return list(self._history)

    def _on_history(self):
        if not self._history:
            BUS.info("[INFO] 还没有访问历史")
            return
        sel = pick_item(self, "访问历史", "选择要跳转的路径（最近 12 条）",
                        self._history, self._path)
        if sel:
            self.set_path(sel)

    def _toggle_hidden(self):
        self._show_hidden = not self._show_hidden
        self.btn_hidden.setText("已显示隐藏" if self._show_hidden else "显示隐藏")
        self.btn_hidden.set_color(T.PRIMARY if self._show_hidden else T.MUTED)
        self._rebuild()

    def _sync_path_text(self):
        self.ed_path.setText(self._path)
        self.ed_path.setCursorPosition(len(self._path))

    def _on_path_entered(self):
        """回车 = 按输入框内容跳转。"""
        target, select = self._parse_input(self.ed_path.text())
        self.set_path(target, reload=True, select=select)

    def parent_path(self) -> str:
        cur = self._path
        if self._posix:
            return posixpath.dirname(cur.rstrip("/")) or "/"
        parent = os.path.dirname(cur.rstrip("\\/"))
        return parent or cur

    def go_up(self):
        parent = self.parent_path()
        if parent == self._path:
            return
        self.set_path(parent)

    def set_subtitle(self, text: str):
        if hasattr(self, "lbl_sub"):
            self.lbl_sub.setText(text)

    def set_title(self, text: str):
        if hasattr(self, "lbl_title"):
            self.lbl_title.setText(text)

    # ---------------- 数据 ----------------
    def refresh(self, commit: bool = True):
        """重新读取当前目录。

        commit=True（点「刷新」的默认行为）**先把输入框里的内容提交成路径**：
        用户改了地址却没按回车就直接点刷新，之前的实现会拿旧路径去读，列表当然
        不动 —— 现场看到的就是「刷新没用 / 只刷新了另一边」。
        """
        if self._loader is None:
            return
        if commit:
            target, select = self._parse_input(self.ed_path.text())
            if target != self._path:
                self._path = target
                self._sync_path_text()
                self.path_changed.emit(self._path)
            self._select_pending = select
        else:
            self._select_pending = self._select_pending or ""
            if self.ed_path.text() != self._path:
                self._sync_path_text()
        if self._loading:
            self._pending = True       # 正在读：合并成「读完再读一次」
            return
        self._start_load()

    def _start_load(self):
        if self._loader is None:
            return
        self._pending = False
        self._loading = True
        if not self._rows:
            self._show_notice("读取中…", T.MUTED)
        w = _Loader(self._path, self._loader, self)
        w.done.connect(self.set_rows)
        w.failed.connect(self._on_load_failed)
        w.finished.connect(w.deleteLater)
        self._worker = w
        w.start()

    def _friendly(self, msg: str) -> str:
        low = str(msg or "").lower()
        # 中文 Windows 的 WinError 文案是「系统找不到指定的路径」，不能只判英文
        if ("no such file" in low or "not found" in low or "不存在" in low
                or "找不到" in low):
            return "目录不存在"
        if "permission" in low or "拒绝访问" in low or "权限" in low:
            return "没有访问权限"
        if "not a directory" in low or "不是目录" in low:
            return "这不是一个目录"
        if "timeout" in low or "timed out" in low or "超时" in low:
            return "连接超时"
        if ("socket" in low or "connection" in low or "eof" in low
                or "连接" in low or "已断开" in low):
            return "连接已断开，请重新连接后再试"
        return str(msg or "").strip()[:120] or "未知错误"

    def _on_load_failed(self, path: str, msg: str):
        self._loading = False
        if path == self._path:
            self._rows = []
            self._rebuild()
            self._show_notice(f"读取失败：{self._friendly(msg)}", T.DANGER)
            BUS.error(f"[ERR] 读取目录失败 {path}：{msg}")
        if self._pending:
            QTimer.singleShot(0, self._start_load)

    def set_rows(self, path, rows):
        if isinstance(path, list):        # 兼容 set_rows(rows) 的调用
            rows, path = path, self._path
        select = ""
        if isinstance(rows, dict):
            # 远端把「输入的是文件」这种情况解析成 {path: 父目录, rows: 列表, select: 文件名}
            select = str(rows.get("select") or "")
            new_path = str(rows.get("path") or path)
            rows = rows.get("rows") or []
        else:
            new_path = path
        if new_path != self._path:
            if path != self._path:
                # 过期请求（期间用户又跳走了）：丢弃结果，但必须放开 _loading，
                # 否则后续刷新永远被当成「还在读」而排队，列表再也不动。
                self._loading = False
                if self._pending:
                    QTimer.singleShot(0, self._start_load)
                return
            self._path = new_path
            self._sync_path_text()
            self.path_changed.emit(self._path)
        self._loading = False
        self._rows = [r for r in (rows or []) if isinstance(r, dict)]
        self._rebuild()
        want = select or self._select_pending
        self._select_pending = ""
        if want:
            self.select_name(want)
        if self._pending:
            QTimer.singleShot(0, self._start_load)

    def _show_notice(self, text: str, color: str = T.MUTED):
        """在列表区顶行显示一条不可选的提示（读取中 / 读取失败）。"""
        item = QTreeWidgetItem([text] + [""] * (len(self._cols) - 1))
        item.setFlags(Qt.ItemFlag.NoItemFlags)
        item.setForeground(0, QColor(color))
        item.setData(0, Qt.ItemDataRole.UserRole, None)
        self.tree.addTopLevelItem(item)

    def select_name(self, name: str) -> bool:
        if not name:
            return False
        for i in range(self.tree.topLevelItemCount()):
            it = self.tree.topLevelItem(i)
            d = it.data(0, Qt.ItemDataRole.UserRole) or {}
            if isinstance(d, dict) and str(d.get("name", "")) == name:
                self.tree.clearSelection()
                it.setSelected(True)
                self.tree.setCurrentItem(it)
                self.tree.scrollToItem(it)
                return True
        return False

    def rows(self) -> list[dict]:
        return list(self._rows)

    def _on_filter(self, text: str):
        self._filter = (text or "").strip().lower()
        self._rebuild()

    def _visible_rows(self) -> list[dict]:
        rows = self._rows
        if not self._show_hidden:
            rows = [r for r in rows if not r.get("hidden")
                    and not str(r.get("name", "")).startswith(".")]
        if self._filter:
            rows = [r for r in rows if self._filter in str(r.get("name", "")).lower()]
        return sorted(rows, key=lambda r: (not r.get("is_dir"),
                                          natural_key(str(r.get("name", "")))))

    def _rebuild(self):
        self.tree.clear()
        for r in self._visible_rows():
            self._add_row(r)

    def _add_row(self, r: dict):
        name = str(r.get("name", ""))
        is_dir = bool(r.get("is_dir"))
        full = self.join(name)
        cols = [name + ("/" if is_dir else ""),
                "-" if is_dir else human_size(int(r.get("size") or 0))]
        if not self._compact:
            cols += [kind_of(name, is_dir),
                     str(r.get("mode") or ("d---------" if is_dir else "----------")),
                     fmt_mtime(r.get("mtime"))]
        item = QTreeWidgetItem(cols)
        item.setData(0, Qt.ItemDataRole.UserRole,
                     {"name": name, "is_dir": is_dir,
                      "size": int(r.get("size") or 0), "mtime": r.get("mtime"),
                      "mode": r.get("mode"), "hidden": bool(r.get("hidden")),
                      "path": full})
        for i in range(1, len(cols)):
            item.setTextAlignment(i, Qt.AlignmentFlag.AlignRight
                                  | Qt.AlignmentFlag.AlignVCenter)
            item.setForeground(i, Qt.GlobalColor.gray)
        self.tree.addTopLevelItem(item)

    def join(self, name: str) -> str:
        if self._posix:
            return posixpath.join(self._path.rstrip("/") or "/", name)
        return os.path.join(self._path, name)

    # ---------------- 交互 ----------------
    def _on_double_click(self, item: QTreeWidgetItem, _col: int = 0):
        d = item.data(0, Qt.ItemDataRole.UserRole) or {}
        if d.get("is_dir"):
            self.set_path(d.get("path") or self.join(str(d.get("name", ""))))
        elif d:
            self.file_activated.emit(d.get("path") or "")

    def selected_rows(self) -> list[dict]:
        out = []
        for it in self.tree.selectedItems():
            d = it.data(0, Qt.ItemDataRole.UserRole)
            if isinstance(d, dict):
                out.append(dict(d))
        return out

    def _on_mkdir(self):
        if self._mkdir_fn is None:
            return
        # ⚠️ 不用 QInputDialog：父级链上的 background:transparent 会把顶层弹窗染黑
        #    （2026-11-26 现场反馈）。统一走自建对话框。
        name = prompt_name(self, "新建文件夹", f"在 {self._path} 下创建",
                           placeholder="文件夹名称", max_cn=20, max_en=40)
        name = (name or "").strip()
        if not name:
            return
        if "/" in name or "\\" in name:
            BUS.warn("[WARN] 文件夹名称不能包含路径分隔符")
            return
        try:
            self._mkdir_fn(self._path, name)
        except Exception as e:  # noqa: BLE001
            BUS.error(f"[ERR] 新建文件夹失败：{e}")
            return
        BUS.ok(f"[OK] 已创建 {name}")
        self.refresh(commit=False)
