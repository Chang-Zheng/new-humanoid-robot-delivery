"""数据可视化 —— 只做一件事：把 CSV 画成曲线（离线看图，替代 PlotJuggler）。

不再包含 ZMQ 实时订阅 / ROS 话题浏览器 / 录制 / 导出：
真机数据先落盘成 CSV，再用本页看。少一条实时链路，也就少一堆必须
占着左侧栏的控件（占不下就把整页压扁）。
"""

import os
import time
import csv
import numpy as np
from datetime import datetime
from collections import defaultdict
from typing import Optional, Dict, List, Tuple

try:
    from core.error_log import log_swallowed
except Exception:  # 允许独立运行本模块
    def log_swallowed(context=""):
        pass


from PyQt6.QtCore import Qt, QTimer, pyqtSignal, QThread
from PyQt6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton, QCheckBox,
    QSplitter, QFileDialog, QMessageBox, QDoubleSpinBox, QGroupBox, QFrame,
    QSizePolicy, QDialog, QLineEdit, QProgressBar, QSlider, QTreeWidget,
    QTreeWidgetItem,
)

import pyqtgraph as pg

BG = "#ffffff"
SURFACE = "#f8fafc"
BORDER = "#e2e8f0"
TEXT = "#1e293b"
TEXT_M = "#64748b"
ACCENT = "#1d4ed8"
GREEN = "#16a34a"
RED = "#dc2626"
YELLOW = "#d97706"

CURVE_COLORS = [
    "#1d4ed8", "#16a34a", "#dc2626", "#d97706", "#7c3aed",
    "#0891b2", "#be185d", "#65a30d", "#ea580c", "#4f46e5",
]


# 通道分组：顺序即界面上的显示顺序
CHANNEL_GROUPS = ["左臂", "右臂", "双手", "头/腰/升降", "关节", "末端位姿",
                  "力/温度/IMU", "其它"]

# 匹配规则按顺序命中即止：部位语义优先于数据类型语义
_GROUP_RULES = [
    ("末端位姿", ("tcp", "pose", "cartesian", "eef", "end_effector", "odom",
                  "twist", "wrench", "tcp_pose")),
    ("双手", ("hand", "finger", "thumb", "gripper", "claw", "手", "指")),
    ("头/腰/升降", ("head", "neck", "waist", "torso", "lift", "spine", "body",
                    "头", "颈", "腰", "升降")),
    ("左臂", ("leftshoulder", "leftelbow", "leftwrist", "left_arm", "leftarm",
              "l_arm", "lshoulder", "lelbow", "lwrist", "左臂", "左肩", "左肘", "左腕")),
    ("右臂", ("rightshoulder", "rightelbow", "rightwrist", "right_arm", "rightarm",
              "r_arm", "rshoulder", "relbow", "rwrist", "右臂", "右肩", "右肘", "右腕")),
    # 下标式列名（joints_act_pos0…）没有左右臂语义，单独归一组，
    # 否则一两百列全糊在「其它」里，勾选时只能靠搜索
    ("关节", ("joint", "关节")),
    ("力/温度/IMU", ("force", "torque", "temp", "imu", "voltage", "current",
                     "power", "力", "温度", "电压", "电流")),
]


def classify_channel(name: str) -> str:
    """把一处列名映射到部位分组；认不出来就归到「其它」。"""
    low = (name or "").lower()
    for group, keys in _GROUP_RULES:
        if any(k in low for k in keys):
            return group
    return "其它"


class TimeAxisItem(pg.AxisItem):
    """x 轴刻度按「时刻」显示（HH:MM:SS），而不是裸数值。

    - absolute=True：数值是 epoch 秒，直接换算成本地时刻；
    - absolute=False：数值是相对秒（CSV 里本来就没有绝对时间），退回数值刻度。
    """

    def __init__(self, absolute: bool = True, **kwargs):
        super().__init__(orientation="bottom", **kwargs)
        self.absolute = absolute
        self._t0 = None

    def set_absolute(self, absolute: bool):
        self.absolute = bool(absolute)
        self.picture = None
        self.update()

    def set_reference(self, t0):
        """记录数据起点时刻，供标题/工具提示使用。"""
        self._t0 = t0

    def tickStrings(self, values, scale, spacing):
        span = 0.0
        try:
            span = float(self.range[1]) - float(self.range[0])
        except (TypeError, ValueError):
            span = 0.0
        out = []
        for v in values:
            try:
                if self.absolute and v > 1e8:
                    dt = datetime.fromtimestamp(v)
                    # 跨度超过一天就带上日期，避免跨午夜时两条曲线看着一样
                    if span > 86400:
                        out.append(dt.strftime("%m-%d %H:%M"))
                    elif spacing < 0.5:
                        out.append(dt.strftime("%H:%M:%S.") + f"{dt.microsecond // 1000:03d}")
                    else:
                        out.append(dt.strftime("%H:%M:%S"))
                else:
                    out.append(f"{v:.3f}" if spacing < 1 else f"{v:.0f}")
            except (ValueError, OSError, OverflowError):
                out.append("")
        return out


def format_clock(ts: float, absolute: bool = True) -> str:
    """把时间戳格式化成可读时刻；相对时间就返回「12.345 s」。"""
    if absolute and ts > 1e8:
        try:
            return datetime.fromtimestamp(ts).strftime("%H:%M:%S.") + \
                f"{datetime.fromtimestamp(ts).microsecond // 1000:03d}"
        except (ValueError, OSError, OverflowError):
            return "--:--:--"
    return f"{ts:.3f} s"


def _btn(text: str, **kwargs) -> QPushButton:
    bg = kwargs.get("bg", SURFACE)
    fg = kwargs.get("fg", TEXT)
    pad = kwargs.get("pad", "6px 12px")
    fs = kwargs.get("fs", "12px")
    btn = QPushButton(text)
    btn.setStyleSheet(
        f"QPushButton {{ background: {bg}; color: {fg}; border: 1px solid {BORDER}; "
        f"border-radius: 6px; padding: {pad}; font-size: {fs}; }}"
        f"QPushButton:hover {{ border-color: {ACCENT}; }}"
        f"QPushButton:pressed {{ background: {ACCENT}; color: #ffffff; }}"
    )
    return btn


class CsvTable:
    """列式存放的 CSV 数据。

    10 万行 × 150 列时，「一行一个 dict」要吃掉几个 GB（每个 float 都是独立
    对象，dict 还有哈希表开销），而且每勾一个通道都要把整列重新扫一遍。
    这里按列存成 numpy：内存降到 1/8 左右，取列是 O(1)，只有取单行时才临时
    拼 dict（老代码/测试里的 data[i]["col"] 用法照旧可用）。
    """

    def __init__(self, columns: List[str], ts: np.ndarray, values: np.ndarray):
        self.columns = list(columns)
        self.ts = np.asarray(ts, dtype=float)
        self.values = values
        self.index = {c: i for i, c in enumerate(self.columns)}

    def __len__(self) -> int:
        return int(self.ts.size)

    def timestamps(self) -> np.ndarray:
        return self.ts

    def has(self, name: str) -> bool:
        return name in self.index

    def column(self, name: str) -> np.ndarray:
        return self.values[:, self.index[name]]

    def __getitem__(self, i):
        if isinstance(i, slice):
            return [self[j] for j in range(*i.indices(len(self)))]
        row = self.values[i]
        out = {"timestamp": float(self.ts[i])}
        for name, v in zip(self.columns, row):
            if v == v:  # 缺值是 NaN，不塞进 dict
                out[name] = float(v)
        return out


def _clean_column_name(raw: str) -> str:
    """`/joints/act_pos[0]` → `joints_act_pos0`（去掉路径分隔与下标括号）。"""
    name = (raw or "").strip()
    if name.startswith("/"):
        name = name[1:]
    return (name.replace("/", "_").replace("[", "").replace("]", "")
            .replace(" ", "_"))


class CSVLoaderThread(QThread):
    """后台线程解析 CSV，避免阻塞 UI。

    ⚠️ 时间戳**不再减去首帧**：x 轴要显示真实时刻（14:32:05），
    减成 0 起点就再也还原不出具体时间了。是否能把数值当时刻显示，
    由 meta["absolute"] 告诉界面（CSV 里本来就是相对秒时退回相对刻度）。
    ⚠️ 空单元格存 NaN，**不填 0**：填 0 会在曲线上画出根本不存在的台阶。
    """

    finished = pyqtSignal(object, dict)  # CsvTable, meta
    error = pyqtSignal(str)
    cancelled = pyqtSignal()             # 被新的加载请求打断
    progress = pyqtSignal(int, int)  # 已加载行数, 总行数（0 = 未知）

    CHUNK = 8192  # 行数未知，按块预分配，最后拼接

    def __init__(self, filepath: str):
        super().__init__()
        self.filepath = filepath

    @staticmethod
    def _to_seconds(raw) -> Optional[float]:
        """把各种粒度的时间戳归一化成秒。纳秒/微秒/毫秒都见过。"""
        try:
            v = float(raw)
        except (ValueError, TypeError):
            return None
        if v != v:  # NaN
            return None
        if v > 1e17:
            v /= 1e9
        elif v > 1e14:
            v /= 1e6
        elif v > 1e11:
            v /= 1e3
        return v

    @staticmethod
    def _is_blank(row: dict) -> bool:
        for v in row.values():
            if isinstance(v, str) and v.strip():
                return False
        return True

    def run(self):
        try:
            with open(self.filepath, "r", encoding="utf-8-sig",
                      errors="replace") as f:
                reader = csv.DictReader(f)
                fieldnames = reader.fieldnames
                if not fieldnames:
                    self.error.emit("文件为空")
                    return

                # 时间戳列：本项目的落盘文件用 __time（epoch 毫秒）
                ts_col = None
                for candidate in ("timestamp", "__time", "time", "t", "ts",
                                  "Timestamp", "Time", "stamp", "header_stamp"):
                    if candidate in fieldnames:
                        ts_col = candidate
                        break
                if ts_col is None:
                    ts_col = fieldnames[0]

                columns: List[str] = []
                col_idx: Dict[str, int] = {}
                raw_to_clean: Dict[str, str] = {}
                for raw in fieldnames:
                    if raw == ts_col or not raw:
                        continue
                    name = _clean_column_name(raw)
                    if not name or name in col_idx:
                        continue
                    col_idx[name] = len(columns)
                    columns.append(name)
                    raw_to_clean[raw] = name

                m = len(columns)
                ts_parts: List[float] = []
                blocks: List[np.ndarray] = []
                buf = (np.full((self.CHUNK, m), np.nan, dtype=np.float32)
                       if m else None)
                fill = 0
                rows = 0
                valid_ts = 0

                for row in reader:
                    if self.isInterruptionRequested():
                        self.cancelled.emit()
                        return
                    if not row or self._is_blank(row):
                        continue
                    ts = self._to_seconds(row.get(ts_col, ""))
                    if ts is None:
                        ts = float(rows)  # 时间列不可用：先用行号占位
                    else:
                        valid_ts += 1
                    if buf is not None:
                        for raw, name in raw_to_clean.items():
                            cell = row.get(raw)
                            if not cell:
                                continue
                            try:
                                buf[fill, col_idx[name]] = float(cell)
                            except (TypeError, ValueError):
                                log_swallowed("data_visualization.py:CSVLoaderThread")
                    ts_parts.append(ts)
                    rows += 1
                    fill += 1
                    if buf is not None and fill >= self.CHUNK:
                        blocks.append(buf)
                        buf = np.full((self.CHUNK, m), np.nan, dtype=np.float32)
                        fill = 0
                    if rows % 20000 == 0:
                        self.progress.emit(rows, 0)

                if buf is not None and fill:
                    blocks.append(buf[:fill])
                values = (np.vstack(blocks) if blocks
                          else np.empty((0, m), dtype=np.float32))
                ts_arr = (np.asarray(ts_parts, dtype=float) if ts_parts
                          else np.empty(0, dtype=float))

            table = CsvTable(columns, ts_arr, values)
            index_based = valid_ts == 0
            first = float(ts_arr[0]) if ts_arr.size else 0.0
            last = float(ts_arr[-1]) if ts_arr.size else 0.0
            duration = (last - first) if ts_arr.size > 1 else 0.0
            meta = {
                "absolute": (not index_based) and first > 1e8,
                "index_based": index_based,
                "t0": first,
                "t1": last,
                "duration": duration,
                "count": len(table),
                "columns": columns,
                "ts_col": ts_col or "",
                "fps": (len(table) - 1) / duration if duration > 0 else 0.0,
                "source": os.path.basename(self.filepath),
                "path": self.filepath,
            }
            self.finished.emit(table, meta)

        except Exception as e:
            self.error.emit(str(e))


class RealTimePlot(QWidget):
    """曲线区。

    两种用法共存：
    - 实时流：add_channel() 逐帧追加（时间戳是 epoch 秒，也可以按时刻显示）；
    - 离线文件：set_series() 一次把整段画完，set_selected() 只显示勾选的通道，
      播放时 set_cursor() 移动一条竖直游标——曲线不重绘，所以几万点也不卡。
    """

    # 超过这个条数就不摆图例
    LEGEND_MAX = 12

    def __init__(self, parent=None):
        super().__init__(parent)
        self._curves: Dict[str, pg.PlotDataItem] = {}
        self._series: Dict[str, Tuple[list, list]] = {}
        self._selected: set = set()
        self._color_map: Dict[str, int] = {}
        self._offline = False
        self._legend_on = True
        self._setup_ui()

    def _setup_ui(self):
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        toolbar = QHBoxLayout()
        self.btn_clear = _btn("清除", fs="11px", pad="4px 10px")
        self.btn_clear.clicked.connect(self.clear)
        toolbar.addWidget(self.btn_clear)
        self.btn_auto_range = _btn("自动缩放", fs="11px", pad="4px 10px")
        self.btn_auto_range.clicked.connect(self.auto_range)
        toolbar.addWidget(self.btn_auto_range)
        self.btn_legend = _btn("图例", fs="11px", pad="4px 10px")
        self.btn_legend.setCheckable(True)
        self.btn_legend.setChecked(True)
        self.btn_legend.clicked.connect(self._toggle_legend)
        toolbar.addWidget(self.btn_legend)
        toolbar.addStretch()
        self.lbl_channels = QLabel("通道: 0")
        self.lbl_channels.setStyleSheet(f"font-size: 11px; color: {TEXT_M};")
        toolbar.addWidget(self.lbl_channels)
        lay.addLayout(toolbar)

        self.time_axis = TimeAxisItem(absolute=True)
        self.plot_widget = pg.PlotWidget(axisItems={"bottom": self.time_axis})
        self.plot_widget.setBackground(BG)
        self.plot_widget.showGrid(x=True, y=True, alpha=0.3)
        self.plot_widget.setLabel("left", "值")
        self.plot_widget.setLabel("bottom", "时间")
        self.legend = self.plot_widget.addLegend(offset=(-10, 10))
        # 关掉自动 SI 前缀：绝对时间戳会变成「时间 (x1e+09)」，
        # 数值小的时候又会变成「值 (x0.001)」，两种都影响读数
        self.plot_widget.getAxis("left").enableAutoSIPrefix(False)
        self.time_axis.enableAutoSIPrefix(False)
        self._apply_axis_limits(absolute=True)

        # 播放游标：跟着播放进度走，不参与自动缩放
        self.cursor = pg.InfiniteLine(
            angle=90, movable=False,
            pen=pg.mkPen("#dc2626", width=1.5, style=Qt.PenStyle.DashLine))
        self.cursor.setVisible(False)
        self.plot_widget.addItem(self.cursor, ignoreBounds=True)
        lay.addWidget(self.plot_widget, 1)

    def _apply_axis_limits(self, absolute: bool):
        """绝对时间戳是 1.7e9 量级，旧的 xMax=100000 会直接把曲线挡在视野外。"""
        if absolute:
            self.plot_widget.setLimits(xMin=0, xMax=4.2e9, minXRange=0.01,
                                       maxXRange=1e9, yMin=-1e7, yMax=1e7,
                                       minYRange=1e-6, maxYRange=1e7)
        else:
            self.plot_widget.setLimits(xMin=-1e5, xMax=1e7, minXRange=0.001,
                                       maxXRange=1e6, yMin=-1e7, yMax=1e7,
                                       minYRange=1e-6, maxYRange=1e7)

    def set_time_mode(self, absolute: bool):
        self.time_axis.set_absolute(bool(absolute))
        self._apply_axis_limits(bool(absolute))

    def _toggle_legend(self, checked: bool):
        self._legend_on = bool(checked)
        self._sync_legend()

    def _sync_legend(self):
        """曲线太多时强制收起图例。

        一份 CSV 常有上百列，整组勾上后图例会盖住半个绘图区，
        刷新也跟着变慢；这时候按通道名在左侧树里找更靠谱。
        """
        on = self._legend_on and len(self._curves) <= self.LEGEND_MAX
        self.legend.setVisible(on)

    def _pen_for(self, name: str):
        # 颜色按通道名固定分配：反复勾选/取消不会变色
        if name not in self._color_map:
            self._color_map[name] = len(self._color_map)
        color = CURVE_COLORS[self._color_map[name] % len(CURVE_COLORS)]
        return pg.mkPen(color, width=1.5)

    def set_series(self, series: Dict[str, Tuple[list, list]], reset_view: bool = False):
        """离线模式：把整段数据交给绘图区。

        只做增量：已画且仍需要的曲线保持不动，避免每次勾选都重绘全部曲线。
        reset_view=True 时才自动缩放一次（之后保持用户自己的缩放）。
        """
        self._offline = True
        self._series = dict(series)
        for name in list(self._curves):
            if name not in self._series:
                self._detach(name)
        self._apply_selection()
        if reset_view and self._curves:
            self.plot_widget.autoRange(padding=0.02)
        self._update_channel_label()

    def set_selected(self, names):
        """只显示指定通道（离线模式）。未勾选的不 setData，省内存也省刷新。"""
        self._selected = set(names or [])
        if self._offline:
            self._apply_selection()
        self._update_channel_label()

    def _detach(self, name: str):
        curve = self._curves.pop(name, None)
        if curve is not None:
            self.plot_widget.removeItem(curve)

    def _apply_selection(self):
        for name in list(self._curves):
            if name not in self._selected:
                self._detach(name)
        for name, (x, y) in self._series.items():
            # y 可能是 list 也可能是 numpy 数组，不能用 `not y` 判空
            if name not in self._selected or y is None or len(y) == 0 or name in self._curves:
                continue
            curve = self.plot_widget.plot(x, y, pen=self._pen_for(name), name=name)
            # 大文件（几十万点）靠降采样 + 视口裁剪保持流畅
            curve.setDownsampling(auto=True, method="peak")
            curve.setClipToView(True)
            self._curves[name] = curve

    def _update_channel_label(self):
        n = len(self._curves)
        cached = len(self._series)
        self.lbl_channels.setText(f"通道: {n}")
        if self._offline and cached:
            self.lbl_channels.setToolTip(
                f"已绘制 {n} 条，缓存 {cached} 条（勾选即刻显示）")
        self._sync_legend()

    def set_cursor(self, ts: float, visible: bool = True):
        self.cursor.setPos(ts)
        self.cursor.setVisible(bool(visible))

    def hide_cursor(self):
        self.cursor.setVisible(False)

    def add_channel(self, name: str, x: List[float], y: List[float]):
        if y is None or len(y) == 0:
            return
        if name not in self._curves:
            curve = self.plot_widget.plot(x, y, pen=self._pen_for(name), name=name)
            self._curves[name] = curve
        else:
            self._curves[name].setData(x, y)
        self._update_channel_label()

    def remove_channel(self, name: str):
        if name in self._curves:
            self._detach(name)
            self._update_channel_label()

    def clear(self):
        for name in list(self._curves):
            self._detach(name)
        self._series.clear()
        self._selected.clear()
        self._offline = False
        self.cursor.setVisible(False)
        self._update_channel_label()

    def auto_range(self):
        if self._curves:
            self.plot_widget.autoRange(padding=0.02)

    def get_channels(self) -> List[str]:
        return list(self._curves.keys())


class ChannelSelector(QWidget):
    """按部位分组的通道勾选树。

    分组的价值：一份 CSV 常有上百列（31 关节 × position/velocity/…），
    平铺列表根本找不到东西；按「左臂 / 右臂 / 双手 …」分组后可以整组勾。
    """

    selection_changed = pyqtSignal(set)

    _FLAGS = (Qt.ItemFlag.ItemIsUserCheckable
              | Qt.ItemFlag.ItemIsEnabled
              | Qt.ItemFlag.ItemIsSelectable)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._all: List[str] = []
        self._group_items: Dict[str, QTreeWidgetItem] = {}
        self._updating = False
        self._setup_ui()

    def _setup_ui(self):
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(4)

        row = QHBoxLayout()
        row.setSpacing(4)
        self.search = QLineEdit()
        self.search.setPlaceholderText("搜索通道…")
        self.search.setStyleSheet(
            f"QLineEdit {{ background: {SURFACE}; border: 1px solid {BORDER}; "
            f"border-radius: 4px; padding: 3px 6px; font-size: 11px; color: {TEXT}; }}")
        self.search.textChanged.connect(self._apply_filter)
        row.addWidget(self.search, 1)
        self.btn_all = _btn("全选", fs="11px", pad="2px 8px")
        self.btn_all.clicked.connect(self.select_all)
        row.addWidget(self.btn_all)
        self.btn_none = _btn("清空", fs="11px", pad="2px 8px")
        self.btn_none.clicked.connect(self.clear_all)
        row.addWidget(self.btn_none)
        lay.addLayout(row)

        self.tree = QTreeWidget()
        self.tree.setHeaderHidden(True)
        self.tree.setRootIsDecorated(True)
        self.tree.setUniformRowHeights(True)
        self.tree.setStyleSheet(
            f"QTreeWidget {{ background: {SURFACE}; border: 1px solid {BORDER}; "
            f"border-radius: 4px; font-size: 11px; color: {TEXT}; }}"
            f"QTreeWidget::item {{ padding: 1px 0; }}"
            f"QTreeWidget::item:selected {{ background: #dbeafe; color: {TEXT}; }}")
        self.tree.itemChanged.connect(self._on_item_changed)
        lay.addWidget(self.tree, 1)

        self.lbl_count = QLabel("已选 0 / 0")
        self.lbl_count.setStyleSheet(f"font-size: 11px; color: {TEXT_M};")
        lay.addWidget(self.lbl_count)

    def set_channels(self, names: List[str], selected: Optional[List[str]] = None):
        """重建通道树；selected 为空时默认不勾任何项（由调用方决定默认值）。"""
        self._updating = True
        self._all = list(names)
        self._group_items.clear()
        self.tree.clear()

        buckets: Dict[str, List[str]] = defaultdict(list)
        for name in names:
            buckets[classify_channel(name)].append(name)

        chosen = set(selected or [])
        for group in CHANNEL_GROUPS:
            children = buckets.get(group) or []
            if not children:
                continue
            gitem = QTreeWidgetItem(self.tree, [f"{group}（{len(children)}）"])
            gitem.setFlags(self._FLAGS)
            gitem.setCheckState(0, Qt.CheckState.Unchecked)
            for name in children:
                citem = QTreeWidgetItem(gitem, [name])
                citem.setFlags(self._FLAGS)
                citem.setCheckState(
                    0, Qt.CheckState.Checked if name in chosen else Qt.CheckState.Unchecked)
                citem.setToolTip(0, name)
            self._group_items[group] = gitem
            self._refresh_group_state(gitem)
            # 含默认勾选项的组要自动展开，否则用户看不到到底勾了什么
            has_checked = any(n in chosen for n in children)
            gitem.setExpanded(has_checked
                              or (group in ("左臂", "右臂") and len(children) <= 40))

        self._updating = False
        self._update_count()
        self._apply_filter(self.search.text())

    def selected_names(self) -> set:
        out = set()
        for i in range(self.tree.topLevelItemCount()):
            gitem = self.tree.topLevelItem(i)
            for j in range(gitem.childCount()):
                c = gitem.child(j)
                if c.checkState(0) == Qt.CheckState.Checked:
                    out.add(c.text(0))
        return out

    def set_selected(self, names):
        """程序化设置选中项（不触发逐项信号，最后统一 emit 一次）。"""
        chosen = set(names or [])
        self._updating = True
        for i in range(self.tree.topLevelItemCount()):
            gitem = self.tree.topLevelItem(i)
            for j in range(gitem.childCount()):
                c = gitem.child(j)
                c.setCheckState(
                    0, Qt.CheckState.Checked if c.text(0) in chosen
                    else Qt.CheckState.Unchecked)
            self._refresh_group_state(gitem)
        self._updating = False
        self._update_count()
        self.selection_changed.emit(self.selected_names())

    def select_all(self):
        self.set_selected(self._all)

    def clear_all(self):
        self.set_selected([])

    def _refresh_group_state(self, gitem: QTreeWidgetItem):
        total = gitem.childCount()
        checked = sum(1 for j in range(total)
                      if gitem.child(j).checkState(0) == Qt.CheckState.Checked)
        if total and checked == total:
            state = Qt.CheckState.Checked
        elif checked == 0:
            state = Qt.CheckState.Unchecked
        else:
            state = Qt.CheckState.PartiallyChecked
        was = self._updating
        self._updating = True
        gitem.setCheckState(0, state)
        self._updating = was

    def _on_item_changed(self, item: QTreeWidgetItem, column: int):
        if self._updating:
            return
        self._updating = True
        try:
            if item.parent() is None:
                # 点组节点：整组跟着走（半选状态下点一下变全选）
                target = (Qt.CheckState.Checked if item.checkState(0) != Qt.CheckState.Checked
                          else Qt.CheckState.Unchecked)
                for j in range(item.childCount()):
                    item.child(j).setCheckState(0, target)
            else:
                self._refresh_group_state(item.parent())
        finally:
            self._updating = False
        self._update_count()
        self.selection_changed.emit(self.selected_names())

    def _update_count(self):
        sel = self.selected_names()
        self.lbl_count.setText(f"已选 {len(sel)} / {len(self._all)}")

    def _apply_filter(self, text: str):
        kw = (text or "").strip().lower()
        for i in range(self.tree.topLevelItemCount()):
            gitem = self.tree.topLevelItem(i)
            group_hit = kw in gitem.text(0).lower()
            any_child = False
            for j in range(gitem.childCount()):
                c = gitem.child(j)
                hit = (not kw) or group_hit or kw in c.text(0).lower()
                c.setHidden(not hit)
                any_child = any_child or hit
            gitem.setHidden(bool(kw) and not any_child)


class PlaybackController(QWidget):
    """离线回放控制。

    只负责「游标该走到哪个时刻」：曲线在加载时就整段画好了，
    播放/暂停只是让游标在曲线上移动，不重建数据、也不重绘曲线。

    旧实现是「每 100ms 推一条样本」，等价于假设数据永远是 10 Hz；
    实际 CSV 可能是 100 Hz 甚至不等间隔，必须按数据自身的时间轴推进。
    """

    cursor_moved = pyqtSignal(float, int)
    playback_started = pyqtSignal()
    playback_stopped = pyqtSignal()
    file_loaded = pyqtSignal(dict)

    TICK_MS = 33

    def __init__(self, parent=None):
        super().__init__(parent)
        self._data: List[dict] = []
        self._meta: dict = {}
        self._ts_arr = np.empty(0, dtype=float)
        self._ts_mono = np.empty(0, dtype=float)
        self._t0 = 0.0
        self._t1 = 0.0
        self._cursor_ts = 0.0
        self._playing = False
        self._speed = 1.0
        self._anchor_ts = 0.0
        self._anchor_wall = 0.0
        self._slider_dragging = False
        self._setup_ui()
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._on_timer)
        self._update_buttons()

    def _setup_ui(self):
        lay = QVBoxLayout(self)
        lay.setContentsMargins(4, 4, 4, 4)
        lay.setSpacing(4)

        ctrl = QHBoxLayout()
        ctrl.setSpacing(6)
        self.btn_load = _btn("加载文件", fs="11px", pad="4px 10px")
        self.btn_load.clicked.connect(self._on_load_file)
        ctrl.addWidget(self.btn_load)
        self.btn_play = _btn("▶ 播放", fs="11px", pad="4px 10px")
        self.btn_play.clicked.connect(self._on_play)
        ctrl.addWidget(self.btn_play)
        self.btn_pause = _btn("⏸ 暂停", fs="11px", pad="4px 10px")
        self.btn_pause.clicked.connect(self._on_pause)
        ctrl.addWidget(self.btn_pause)
        self.btn_stop = _btn("⏹ 停止", fs="11px", pad="4px 10px")
        self.btn_stop.clicked.connect(self._on_stop)
        ctrl.addWidget(self.btn_stop)
        self.chk_loop = QCheckBox("循环")
        self.chk_loop.setStyleSheet(f"font-size: 11px; color: {TEXT};")
        ctrl.addWidget(self.chk_loop)
        lbl_spd = QLabel("速度:")
        lbl_spd.setStyleSheet(f"font-size: 11px; color: {TEXT};")
        ctrl.addWidget(lbl_spd)
        self.spd_spin = QDoubleSpinBox()
        self.spd_spin.setRange(0.1, 20.0)
        self.spd_spin.setValue(1.0)
        self.spd_spin.setSingleStep(0.1)
        self.spd_spin.setSuffix(" x")
        self.spd_spin.setFixedWidth(72)
        self.spd_spin.valueChanged.connect(self._on_speed_changed)
        ctrl.addWidget(self.spd_spin)
        ctrl.addStretch()
        self.lbl_duration = QLabel("时长: --")
        self.lbl_duration.setStyleSheet(f"font-size: 11px; color: {TEXT_M};")
        ctrl.addWidget(self.lbl_duration)
        lay.addLayout(ctrl)

        progress_lay = QHBoxLayout()
        progress_lay.setSpacing(6)
        lbl_prog = QLabel("进度:")
        lbl_prog.setStyleSheet(f"font-size: 11px; color: {TEXT};")
        progress_lay.addWidget(lbl_prog)
        self.progress_slider = QSlider(Qt.Orientation.Horizontal)
        self.progress_slider.setRange(0, 1000)
        self.progress_slider.setValue(0)
        self.progress_slider.setEnabled(False)
        self.progress_slider.sliderPressed.connect(self._on_slider_pressed)
        self.progress_slider.sliderMoved.connect(self._on_slider_moved)
        self.progress_slider.sliderReleased.connect(self._on_slider_released)
        self.progress_slider.setStyleSheet(
            f"QSlider::groove:horizontal {{ background: {SURFACE}; border: 1px solid {BORDER}; "
            f"border-radius: 4px; height: 8px; }} "
            f"QSlider::handle:horizontal {{ background: {ACCENT}; border: 1px solid {ACCENT}; "
            f"border-radius: 4px; width: 12px; margin: -2px 0; }} "
            f"QSlider::add-page:horizontal {{ background: {BORDER}; border-radius: 4px; }} "
            f"QSlider::sub-page:horizontal {{ background: {ACCENT}; border-radius: 4px; }}")
        progress_lay.addWidget(self.progress_slider, 1)
        lay.addLayout(progress_lay)

        self.time_label = QLabel("未加载文件")
        self.time_label.setStyleSheet(f"font-size: 11px; color: {TEXT_M};")
        lay.addWidget(self.time_label)

    def _on_load_file(self):
        filepath, _ = QFileDialog.getOpenFileName(
            self, "选择 CSV 数据文件",
            os.path.expanduser("~"),
            "CSV 文件 (*.csv *.CSV);;所有文件 (*)")
        if not filepath:
            return
        if os.path.splitext(filepath)[1].lower() != ".csv":
            QMessageBox.warning(self, "不支持的文件",
                                "这个功能只读取 CSV 文件（首行是列名，含时间列）。")
            return

        self._reset_playback()
        if hasattr(self, "csv_loader") and self.csv_loader.isRunning():
            self.csv_loader.requestInterruption()
            self.csv_loader.quit()
            self.csv_loader.wait(3000)

        self._data = []
        self._meta = {}
        self._ts_arr = np.empty(0, dtype=float)
        self.progress_slider.setEnabled(False)
        self.progress_slider.setValue(0)
        self.time_label.setText("正在加载…")

        ext = os.path.splitext(filepath)[1].lower()
        try:
            if ext == ".csv":
                self._load_csv_with_progress(filepath)
            else:
                QMessageBox.warning(self, "警告", f"不支持的文件格式: {ext}")
        except Exception as e:
            QMessageBox.critical(self, "错误", f"加载失败: {e}")

    def _load_csv_with_progress(self, filepath: str):
        # 上一份还没解析完就先把它那个模态进度框关掉，否则它会一直挡在最前面
        self._drop_loading_dialog()
        loading_dialog = QDialog(self)
        loading_dialog.setWindowTitle("加载 CSV")
        loading_dialog.setModal(True)
        loading_dialog.setFixedSize(360, 96)
        lay = QVBoxLayout(loading_dialog)
        label = QLabel(f"正在解析 {os.path.basename(filepath)}…")
        label.setStyleSheet("font-size: 12px;")
        lay.addWidget(label)
        progress = QProgressBar()
        progress.setRange(0, 0)  # 行数事先不知道，用忙碌条
        lay.addWidget(progress)

        self.csv_loader = CSVLoaderThread(filepath)
        # 大文件（几十万行）解析要几秒，至少让用户看到行数在涨
        self.csv_loader.progress.connect(
            lambda rows, total: label.setText(
                f"正在解析 {os.path.basename(filepath)}… 已读 {rows} 行"))
        self.csv_loader.finished.connect(
            lambda data, meta: self._on_csv_loaded(data, meta, loading_dialog))
        self.csv_loader.error.connect(
            lambda err: self._on_csv_load_error(err, loading_dialog))
        self.csv_loader.cancelled.connect(self._drop_loading_dialog)
        self._csv_dialog = loading_dialog
        self.csv_loader.start()
        loading_dialog.show()

    def _drop_loading_dialog(self):
        """关掉当前的加载进度框（可重复调用）。"""
        dialog = getattr(self, "_csv_dialog", None)
        self._csv_dialog = None
        if dialog is not None:
            self._close_dialog(dialog)

    @staticmethod
    def _close_dialog(dialog):
        """用户可能提前点掉对话框；C++ 对象已销毁时再 close() 会抛 RuntimeError。"""
        try:
            dialog.close()
            dialog.deleteLater()
        except RuntimeError:
            log_swallowed("data_visualization.py:_close_dialog")

    def _on_csv_loaded(self, data, meta: dict, dialog: QDialog):
        self._csv_dialog = None
        self._close_dialog(dialog)
        self._data = data
        self._meta = meta or {}
        self._finalize_loaded()

    def _on_csv_load_error(self, error: str, dialog: QDialog):
        self._csv_dialog = None
        self._close_dialog(dialog)
        self.time_label.setText("加载失败")
        QMessageBox.critical(self, "错误", f"加载失败: {error}")

    def _finalize_loaded(self):
        n = len(self._data)
        if n == 0:
            self._meta.setdefault("count", 0)
            self._update_buttons()
            self.file_loaded.emit(self._meta)
            return

        # 列式表直接给时间数组；老格式（list[dict]）才逐行取
        if hasattr(self._data, "timestamps"):
            ts = np.asarray(self._data.timestamps(), dtype=float)
        else:
            ts = np.fromiter((float(s.get("timestamp", 0.0)) for s in self._data),
                             dtype=float, count=n)
        self._ts_arr = ts
        # 时间戳若不单调（个别文件混了不同时钟），用累计最大值做查找索引，
        # 这样 searchsorted 不会乱跳；画图仍用原始时间戳。
        self._ts_mono = np.maximum.accumulate(ts) if np.any(np.diff(ts) < 0) else ts
        self._t0 = float(self._ts_mono[0])
        self._t1 = float(self._ts_mono[-1])
        if self._t1 <= self._t0:
            self._t1 = self._t0 + 1.0

        self._meta.setdefault("count", n)
        self._meta.setdefault("t0", self._t0)
        self._meta.setdefault("t1", self._t1)
        self._meta.setdefault("duration", self._t1 - self._t0)
        self._meta.setdefault("absolute", self._t0 > 1e8)
        self._meta.setdefault("index_based", False)
        self._meta.setdefault("columns", [k for k in self._data[0].keys() if k != "timestamp"])

        self._cursor_ts = self._t0
        self.progress_slider.setEnabled(True)
        self.progress_slider.setValue(0)
        dur = float(self._meta.get("duration") or 0.0)
        self.lbl_duration.setText(f"时长: {dur:.2f} s · {n} 帧")
        self._emit_cursor(self._t0)
        self.file_loaded.emit(self._meta)
        self._update_buttons()

    def _index_at(self, ts: float) -> int:
        if self._ts_mono.size == 0:
            return 0
        idx = int(np.searchsorted(self._ts_mono, ts, side="right")) - 1
        return max(0, min(idx, self._ts_mono.size - 1))

    def _sync_labels(self, ts: float, idx: int):
        absolute = bool(self._meta.get("absolute", True))
        if not self._slider_dragging:
            span = self._t1 - self._t0
            pos = 0 if span <= 0 else int(round((ts - self._t0) / span * 1000))
            self.progress_slider.blockSignals(True)
            self.progress_slider.setValue(max(0, min(1000, pos)))
            self.progress_slider.blockSignals(False)
        total = len(self._data)
        self.time_label.setText(
            f"{format_clock(ts, absolute)} / {format_clock(self._t1, absolute)}"
            f" · 帧 {min(idx + 1, total)}/{total}")

    def _emit_cursor(self, ts: float):
        self._cursor_ts = ts
        idx = self._index_at(ts)
        self._sync_labels(ts, idx)
        self.cursor_moved.emit(ts, idx)

    def _update_buttons(self):
        has = len(self._data) > 0
        self.btn_play.setEnabled(has and not self._playing)
        self.btn_pause.setEnabled(has and self._playing)
        self.btn_stop.setEnabled(has)
        # 暂停后按钮改叫「继续」，避免误以为会从头播
        self.btn_play.setText("▶ 播放" if self._cursor_ts <= self._t0 + 1e-9 else "▶ 继续")

    def _reset_playback(self):
        self._playing = False
        self._timer.stop()

    def _on_play(self):
        if not self._data:
            return
        if self._cursor_ts >= self._t1 - 1e-9:
            self._cursor_ts = self._t0
        self._anchor_ts = self._cursor_ts
        self._anchor_wall = time.monotonic()
        self._playing = True
        self._timer.start(self.TICK_MS)
        self._update_buttons()
        self.playback_started.emit()

    def _on_pause(self):
        if not self._playing:
            return
        self._reset_playback()
        self._update_buttons()

    def _on_stop(self):
        self._reset_playback()
        self._cursor_ts = self._t0
        self._emit_cursor(self._t0)
        self._update_buttons()
        self.playback_stopped.emit()

    def _on_speed_changed(self, speed: float):
        # 变速时把播放锚点挪到当前位置，否则会把已经过去的时间也重新按新速度算一遍
        self._anchor_ts = self._cursor_ts
        self._anchor_wall = time.monotonic()
        self._speed = float(speed) if speed else 1.0

    def _on_timer(self):
        if not self._playing:
            return
        elapsed = (time.monotonic() - self._anchor_wall) * self._speed
        ts = self._anchor_ts + elapsed
        if ts >= self._t1:
            if self.chk_loop.isChecked():
                self._anchor_ts = self._t0
                self._anchor_wall = time.monotonic()
                self._emit_cursor(self._t0)
                return
            self._emit_cursor(self._t1)
            self._reset_playback()
            self._update_buttons()
            self.playback_stopped.emit()
            return
        self._emit_cursor(ts)

    def _on_slider_pressed(self):
        self._slider_dragging = True

    def _on_slider_moved(self, value: int):
        if not self._data:
            return
        span = self._t1 - self._t0
        ts = self._t0 + span * (value / 1000.0)
        if self._playing:
            # 播放中拖动：把锚点挪到新位置，接着从这里往前跑
            self._anchor_ts = ts
            self._anchor_wall = time.monotonic()
        self._emit_cursor(ts)

    def _on_slider_released(self):
        self._slider_dragging = False
        if not self._data:
            return
        self._on_slider_moved(self.progress_slider.value())

    def get_loaded_data(self):
        """解析结果。CSV 是列式 CsvTable —— 直接返回，别 list() 成 dict 列表。"""
        if hasattr(self._data, "timestamps"):
            return self._data
        return list(self._data)

    def get_meta(self) -> dict:
        return dict(self._meta)


class DataVisualizationPage(QWidget):
    """数据可视化页面 —— 只做一件事：把 CSV 画成曲线。

    上一版左侧塞了「通道选择 / 话题浏览器 / ZMQ 连接 / 录制控制 / 数据导出 /
    日志」六块。一份机器人 CSV 动辄上百列，窗口高度就那么多，六块均摊之后
    每块都被压到几十像素：按钮压成一条红线、日志框只剩一行、勾选框和相邻
    控件互相重叠——看起来就是「整页被压缩」。

    这一版按要求只保留 CSV 看图链路：
      左：通道选择（按部位分组，可搜索、可整组勾选，占满高度）
      右：曲线区 + 回放控制 + 统计行
    ZMQ 实时订阅 / ROS 话题浏览 / 录制 / 导出全部移除（真机数据走 CSV 落盘再看）。
    """

    # 行号/时间列不是观测量，默认曲线里不占位（它们量级差太多，
    # 混进共用 y 轴会把真正要看的通道压成一条直线）
    META_COLUMNS = {"index", "idx", "row", "rowid", "seq", "sequence", "no", "num",
                    "time", "timestamp", "__time", "stamp", "header_stamp"}
    DEFAULT_CURVES = 6

    def __init__(self, parent=None):
        super().__init__(parent)
        self.parent_window = parent
        # 离线数据缓存：整段只解析一次，勾选通道时按需取列
        self._viz_data: List[dict] = []
        self._viz_columns: List[str] = []
        self._viz_series: Dict[str, Tuple[np.ndarray, np.ndarray]] = {}
        self._viz_x: np.ndarray = np.empty(0, dtype=float)
        self._meta: dict = {}
        self._setup_ui()
        self._setup_connections()

    # ── 界面 ──────────────────────────────────────────────────
    def _setup_ui(self):
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)

        hdr = QFrame()
        hdr.setStyleSheet(f"background:{BG};border-bottom:1px solid {BORDER};")
        hl = QHBoxLayout(hdr)
        hl.setContentsMargins(16, 0, 16, 0)
        t = QLabel("📊 数据可视化")
        t.setStyleSheet(f"font-size:14px;font-weight:600;color:{ACCENT};margin:0;")
        hl.addWidget(t)
        sub = QLabel("CSV 离线看图 · 勾选通道立即出图")
        sub.setStyleSheet(f"font-size:11px;color:{TEXT_M};margin-left:10px;")
        hl.addWidget(sub)
        hl.addStretch()
        hdr.setFixedHeight(36)
        lay.addWidget(hdr)

        splitter = QSplitter(Qt.Orientation.Horizontal)
        splitter.setHandleWidth(4)
        left = self._create_left_panel()
        left.setMinimumWidth(280)
        splitter.addWidget(left)
        right = self._create_right_panel()
        right.setMinimumWidth(460)
        splitter.addWidget(right)
        # 左窄右宽：曲线区是主角，窗口放大时只让曲线变宽
        splitter.setStretchFactor(0, 0)
        splitter.setStretchFactor(1, 1)
        splitter.setSizes([320, 860])
        lay.addWidget(splitter, 1)

    def _make_hint_label(self) -> QLabel:
        """多行提示标签（自动换行 + 不吃最小宽度）。

        QLabel 不换行时 minimumSizeHint 等于整行文本的像素宽；文件名一长，
        QScrollArea/QSplitter 就会按这个宽度把整页顶宽。
        """
        lbl = QLabel("")
        lbl.setWordWrap(True)
        lbl.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        lbl.setMinimumWidth(0)
        return lbl

    def _create_left_panel(self) -> QWidget:
        panel = QWidget()
        outer = QVBoxLayout(panel)
        outer.setContentsMargins(8, 8, 8, 8)
        outer.setSpacing(6)

        chan_group = QGroupBox("通道选择（勾选后立即绘图）")
        chan_lay = QVBoxLayout(chan_group)
        chan_lay.setContentsMargins(6, 6, 6, 6)
        self.channel_selector = ChannelSelector()
        # 左侧只剩这一块：给它撑满，同时保一个下限，窗口很矮时也看得到几行
        self.channel_selector.setMinimumHeight(240)
        chan_lay.addWidget(self.channel_selector, 1)
        outer.addWidget(chan_group, 1)

        # 原来那个 QPlainTextEdit 日志框换成一条状态提示：
        # 日志只对开发者有用，却固定占掉 100+ 像素
        self.viz_status = self._make_hint_label()
        self.viz_status.setStyleSheet(f"font-size:11px;color:{TEXT_M};")
        self.viz_status.setText("未加载文件：点「加载 CSV」选择数据文件")
        outer.addWidget(self.viz_status, 0)
        return panel

    def _create_right_panel(self) -> QWidget:
        panel = QWidget()
        lay = QVBoxLayout(panel)
        lay.setContentsMargins(8, 8, 8, 8)
        lay.setSpacing(8)
        self.realtime_plot = RealTimePlot()
        lay.addWidget(self.realtime_plot, 1)
        self.playback_ctrl = PlaybackController()
        lay.addWidget(self.playback_ctrl)

        stats = QHBoxLayout()
        stats.setSpacing(12)
        self.lbl_sample_count = QLabel("样本数: 0")
        self.lbl_fps = QLabel("采样率: -- Hz")
        self.lbl_source = self._make_hint_label()
        self.lbl_source.setText("文件: --")
        for lbl in (self.lbl_sample_count, self.lbl_fps, self.lbl_source):
            lbl.setStyleSheet(f"font-size:11px;color:{TEXT_M};")
        stats.addWidget(self.lbl_sample_count)
        stats.addWidget(self.lbl_fps)
        stats.addWidget(self.lbl_source, 1)
        lay.addLayout(stats)
        return panel

    def _setup_connections(self):
        self.playback_ctrl.cursor_moved.connect(self._on_cursor_moved)
        self.playback_ctrl.file_loaded.connect(self._on_file_loaded)
        self.channel_selector.selection_changed.connect(self._on_channel_selection_changed)

    # ── 状态提示 ──────────────────────────────────────────────
    def _set_status(self, text: str, tone: str = "info"):
        color = {"ok": GREEN, "err": RED, "warn": YELLOW}.get(tone, TEXT_M)
        self.viz_status.setStyleSheet(f"font-size:11px;color:{color};")
        self.viz_status.setText(text)
        self.viz_status.setToolTip(text)

    def _log(self, msg: str):
        """保留旧调用点：只把最后一条写进状态行，全文进 tooltip。"""
        self._set_status(str(msg))

    # ── 数据 → 曲线 ───────────────────────────────────────────
    def _build_x_axis(self):
        """全通道共用同一个 x 数组（时间戳），省内存。"""
        n = len(self._viz_data)
        if n == 0:
            return np.empty(0, dtype=float)
        if hasattr(self._viz_data, "timestamps"):
            return np.asarray(self._viz_data.timestamps(), dtype=float)
        return np.fromiter((float(s.get("timestamp", 0.0)) for s in self._viz_data),
                           dtype=float, count=n)

    def _column_values(self, name: str) -> np.ndarray:
        """取一列。列式表是切片（微秒级），老格式才逐行捞。"""
        if hasattr(self._viz_data, "column") and self._viz_data.has(name):
            return np.asarray(self._viz_data.column(name), dtype=float)
        return np.array([s.get(name, np.nan) for s in self._viz_data], dtype=float)

    def _ensure_series(self, names):
        """按需把某个通道的 y 列算出来；已算过的直接复用。"""
        for name in names:
            if name in self._viz_series:
                continue
            try:
                y = self._column_values(name)
            except (KeyError, ValueError):
                continue
            if y.size == 0 or np.all(np.isnan(y)):
                continue
            self._viz_series[name] = (self._viz_x, y)
        return self._viz_series

    def _default_channels(self) -> List[str]:
        """默认曲线：优先挑「整段真的有变化」的列。

        机器人 CSV 里大量列整段是 0（如 hands/act_pos、act_tau），
        按列序取前 6 条会得到几条贴在地板上的直线，看着像「没画出来」。
        抽样最多 200 帧判断幅度，只为挑默认项，不做全表扫描。
        """
        cols = [c for c in self._viz_columns
                if c and c.lower() not in self.META_COLUMNS and c != "timestamp"]
        if not cols:
            return []
        n = len(self._viz_data)
        step = max(1, n // 200)
        picks: List[str] = []
        for name in cols:
            try:
                y = self._column_values(name)[::step]
            except (KeyError, ValueError):
                continue
            y = y[~np.isnan(y)]
            if y.size < 2:
                continue
            if float(np.max(y) - np.min(y)) <= 1e-9:
                continue
            picks.append(name)
            if len(picks) >= self.DEFAULT_CURVES:
                break
        if not picks:
            # 整份文件都是常量：退回前几列，至少让用户看到曲线画出来了
            picks = cols[:self.DEFAULT_CURVES]
        return picks

    def _on_cursor_moved(self, ts: float, idx: int):
        """播放/暂停/拖动进度条：只移动游标，不重绘曲线。"""
        self.realtime_plot.set_cursor(ts)

    def _on_channel_selection_changed(self, selected):
        if not self._viz_data:
            return
        self._ensure_series(selected)
        self.realtime_plot.set_series(self._viz_series)
        self.realtime_plot.set_selected(selected)
        n = len(self.realtime_plot.get_channels())
        if n == 0:
            self._set_status("未勾选任何通道，曲线区为空（左侧点通道名或勾组节点即可）",
                             "warn")
        else:
            self._set_status(f"当前显示 {n} 条曲线（已选 {len(selected)} 个通道）")

    def _on_file_loaded(self, meta: dict = None):
        """文件加载完成：整段建曲线 + 按真实时间设置 x 轴。"""
        meta = meta if meta is not None else self.playback_ctrl.get_meta()
        self._meta = dict(meta or {})
        self.realtime_plot.clear()
        self._viz_series = {}
        self._viz_data = self.playback_ctrl.get_loaded_data()

        cols = [c for c in (meta.get("columns") or []) if c]
        if not cols and self._viz_data:
            if hasattr(self._viz_data, "columns"):
                cols = list(self._viz_data.columns)
            else:
                cols = [k for k in self._viz_data[0].keys() if k != "timestamp"]
        self._viz_columns = cols
        self._viz_x = self._build_x_axis()

        absolute = bool(meta.get("absolute", True))
        self.realtime_plot.set_time_mode(absolute)

        count = len(self._viz_data)
        self.lbl_sample_count.setText(f"样本数: {count}")
        fps = float(meta.get("fps") or 0.0)
        self.lbl_fps.setText(f"采样率: {fps:.1f} Hz" if fps > 0 else "采样率: -- Hz")
        src = meta.get("source") or "文件"
        self.lbl_source.setText(f"文件: {src}")
        self.lbl_source.setToolTip(meta.get("path") or src)

        if count == 0 or not cols:
            self._set_status("这个文件里没有可绘制的数值列", "err")
            return

        default = self._default_channels()
        self.channel_selector.set_channels(cols, selected=default)
        self._ensure_series(default)
        self.realtime_plot.set_series(self._viz_series, reset_view=True)
        self.realtime_plot.set_selected(default)

        if absolute:
            axis_hint = "x 轴按真实时刻显示"
        elif meta.get("index_based"):
            axis_hint = "时间列解析不出来，x 轴按帧序号显示"
        else:
            axis_hint = "文件里没有绝对时间戳，x 轴按相对秒显示"
        dur = float(meta.get("duration") or 0.0)
        self._set_status(
            f"已加载 {src}：{count} 帧 / {len(cols)} 列，时长 {dur:.2f} s，{axis_hint}；"
            f"默认勾选 {len(default)} 条有变化的通道，可在左侧改", "ok")

    def cleanup(self):
        """页面销毁前停掉播放计时器（没有后台线程，其余不用收尾）。"""
        try:
            self.playback_ctrl._reset_playback()
        except Exception:
            log_swallowed("data_visualization.py:cleanup")
