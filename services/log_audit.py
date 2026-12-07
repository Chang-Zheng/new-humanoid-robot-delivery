"""13 日志排查 —— journalctl 时间窗抓取 + 应用层事件 + 嵌入式日志包，落一个 zip。

结果包（设计稿里的 `log_audit_2026-11-24_1552.zip`）放在 `~/logs/log_audit/`：
    application_events.jsonl   应用层事件（已按时间窗 + 关键字过滤）
    middleware.log             中间件 journalctl 原文
    ubuntu_system.log          Ubuntu 系统 journalctl 原文
    summary.txt                本次参数与匹配结果
    <嵌入式包名>               远端 /var/www/html/log/sdk/<日期>/ 下命中的压缩包

⚠️ 远端命令一律 `bash -c`（run_interactive 内部已是），不要 `bash -lc`：
登录 shell 会重新 source 一遍 profile，现场偶发把 PATH 改乱。
"""

from __future__ import annotations

import json
import os
import re
import shlex
import threading
import zipfile
from datetime import datetime, timedelta
from pathlib import Path

from PyQt6.QtCore import QObject, pyqtSignal

from core.ssh_audit import mute

MW_CMD_DEFAULT = "journalctl -u zj_humanoid.service"
UBUNTU_CMD_DEFAULT = "journalctl"

APP_LOG_DIR = "/home/naviai/navi_project/logs"
TARGET_JSONL = ("pick_log_detail.jsonl", "place_log_detail.jsonl")
KEYWORDS = ("step3_search", "step65_tactile_check")

REMOTE_ARCHIVE_ROOT = "/var/www/html/log/sdk"
EMBED_FALLBACK_DIR = "/home/nav01/CodeFiles/sdk/zjhrobotsdkreleaseproject/LogFile"
EMBED_TAIL_FILES = ("app_alg.log", "app_error.log", "err_monitor.log")
ARCHIVE_SUFFIX = (".tar.gz", ".tgz", ".tar", ".zip", ".gz")

#: 时间窗抓取上限。默认「开始时间=当天 00:00」时 journalctl 可能吐出十万行，
#: 不带 -n 会一直读满 run_interactive 的超时，用户看到的就是「执行了但没日志」。
#: 结果包保留最近这些行；界面回显仍按用户填的「预览行数」截断。
JOURNAL_RANGE_LINE_CAP = 2000

# 容器排查：用 | 分隔，避免 Go 模板里的 \t 在多层引号里被吃掉
CONTAINER_PS_CMD = "docker ps -a --format '{{.Names}}|{{.Image}}|{{.Status}}'"
EXIT_MARK = "__EXIT_CODE__"

TIME_FMT = "%Y-%m-%d %H:%M:%S"


def local_root() -> Path:
    root = Path(os.environ.get("NAVIAI_STATE_DIR") or Path.home())
    return root / "logs" / "log_audit"


def parse_time(text: str) -> datetime | None:
    for fmt in (TIME_FMT, "%Y-%m-%d %H:%M", "%Y-%m-%d",
                "%Y/%m/%d %H:%M:%S", "%m-%d %H:%M:%S"):
        try:
            dt = datetime.strptime(text.strip(), fmt)
            if fmt == "%Y-%m-%d":
                dt = dt.replace(hour=23, minute=59, second=59)
            return dt
        except (ValueError, AttributeError):
            continue
    return None


# 包名里的时间戳：20260101_101500 / 2026-01-01-10-15-00 / 20260101T1015
_NAME_TS_RES = (
    re.compile(r"(20\d{2})[-_]?(\d{2})[-_]?(\d{2})[T_\- ]?(\d{2})[-_]?(\d{2})[-_]?(\d{2})"),
    re.compile(r"(20\d{2})[-_]?(\d{2})[-_]?(\d{2})[T_\- ]?(\d{2})[-_]?(\d{2})\b"),
    re.compile(r"(20\d{2})[-_]?(\d{2})[-_]?(\d{2})"),
)


def archive_stamp(name: str) -> datetime | None:
    """从压缩包文件名里取起始时刻；取不到返回 None（调用方按目录日期放行）。"""
    base = os.path.basename(str(name or ""))
    for rx in _NAME_TS_RES:
        m = rx.search(base)
        if not m:
            continue
        parts = [int(g) for g in m.groups() if g is not None]
        try:
            if len(parts) >= 6:
                return datetime(*parts[:6])
            if len(parts) == 5:
                return datetime(*parts, 0)
            return datetime(parts[0], parts[1], parts[2])
        except ValueError:
            continue
    return None


def archive_in_window(name: str, day: str, w_start: datetime,
                      w_end: datetime) -> bool:
    """压缩包是否落在时间窗内。

    文件名能解析出时刻 → 精确比较（留 10 min 余量，包一般是「本段结束时打包」，
    时间戳常是起始时刻）；解析不出 → 退回按目录日期判断，宁可多带也不漏。
    """
    ts = archive_stamp(name)
    if ts is None:
        return True
    pad = timedelta(minutes=10)
    return (ts - pad) <= w_end and (ts + pad) >= w_start


def human_size(num: int) -> str:
    for unit in ("B", "KB", "MB", "GB"):
        if num < 1024 or unit == "GB":
            return f"{num:.0f} {unit}" if unit == "B" else f"{num:.1f} {unit}"
        num /= 1024.0
    return f"{num:.1f} GB"


def _event_time(obj: dict) -> datetime | None:
    for key in ("timestamp", "ts", "time", "@timestamp", "stamp"):
        raw = obj.get(key)
        if raw is None:
            continue
        if isinstance(raw, (int, float)):
            val = float(raw)
            for div in (1e9, 1e6, 1e3, 1.0):
                try:
                    return datetime.fromtimestamp(val / div)
                except (OverflowError, OSError, ValueError):
                    continue
        if isinstance(raw, str):
            for fmt in ("%Y-%m-%dT%H:%M:%S.%f", "%Y-%m-%dT%H:%M:%S",
                        "%Y-%m-%d %H:%M:%S.%f", TIME_FMT,
                        "%Y-%m-%dT%H:%M:%S%z", "%Y-%m-%d %H:%M:%S,%f"):
                try:
                    return datetime.strptime(raw[:26], fmt)
                except ValueError:
                    continue
    return None


def _truncate(text: str, limit: int) -> str:
    lines = text.splitlines()
    if limit > 0 and len(lines) > limit:
        keep = lines[:limit]
        keep.append(f"... 已截断，其余 {len(lines) - limit} 行未显示")
        return "\n".join(keep)
    return text


def _tail(text: str, limit: int) -> str:
    """取尾部 N 行（普通日志文件用：最新的在最下面）。"""
    lines = text.splitlines()
    if limit > 0 and len(lines) > limit:
        head = [f"... 共 {len(lines)} 行，仅显示最后 {limit} 行"]
        return "\n".join(head + lines[-limit:])
    return text


class LogAuditService(QObject):
    log = pyqtSignal(str, str)              # level, text
    bundles = pyqtSignal(list)              # [(path, size_text, mtime_text), ...]
    containers = pyqtSignal(list)           # [{"name","image","status"}, ...]
    busy = pyqtSignal(bool)
    progress = pyqtSignal(str)              # 当前阶段文案

    def __init__(self, ctx, parent=None):
        super().__init__(parent)
        self.ctx = ctx
        self.last_bundle = ""

    # ---------------- 基础 ----------------
    def _ssh(self):
        ssh = getattr(self.ctx, "ssh", None)
        if ssh is None or not getattr(self.ctx, "small_ok", lambda: False)():
            return None
        return ssh

    def _sh(self, cmd: str, timeout: int = 180):
        ssh = self._ssh()
        if ssh is None:
            raise RuntimeError("SSH(小脑) 未连接")
        with mute(ssh):
            out, err, rc = ssh.run_interactive(cmd, timeout=timeout)
        return out or "", err or "", rc

    def _thread(self, fn):
        threading.Thread(target=fn, daemon=True).start()

    # ---------------- 参数整理 ----------------
    def _window(self, mode: str, start: str, end: str, ref: str, minutes: int):
        if mode == "near":
            center = parse_time(ref) or datetime.now()
            minutes = max(1, int(minutes or 10))
            return (center - timedelta(minutes=minutes),
                    center + timedelta(minutes=minutes))
        s = parse_time(start)
        e = parse_time(end)
        if s is None or e is None:
            raise ValueError("时间格式应为 YYYY-MM-DD HH:MM:SS")
        if s > e:
            raise ValueError("开始时间不能晚于结束时间")
        return s, e

    # ---------------- 执行排查 ----------------
    def run_audit(self, mode: str, start: str, end: str, ref: str, minutes: int,
                  preview_lines: int, mw_cmd: str, ubuntu_cmd: str):
        def work():
            self.busy.emit(True)
            try:
                w_start, w_end = self._window(mode, start, end, ref, minutes)
                self.log.emit("INFO", f"[INFO] 时间窗 {w_start:%Y-%m-%d %H:%M:%S} → "
                                      f"{w_end:%Y-%m-%d %H:%M:%S}")
                ssh = self._ssh()
                if ssh is None:
                    self.log.emit("ERR", "[ERR] 需要先连接 SSH(小脑)")
                    return
                since = w_start.strftime(TIME_FMT)
                until = w_end.strftime(TIME_FMT)
                mw_cmd_full = self._norm_journal(mw_cmd or MW_CMD_DEFAULT)
                ub_cmd_full = self._norm_journal(ubuntu_cmd or UBUNTU_CMD_DEFAULT)
                limit = max(1, int(preview_lines or 200))
                fetch_n = max(limit, JOURNAL_RANGE_LINE_CAP)
                self.log.emit("INFO", f"[INFO] journalctl 每次最多取 {fetch_n} 行"
                                      "（长时段不限行会读满 SSH 超时）")

                self.progress.emit("抓取中间件日志…")
                mw_text = self._grab(f"{mw_cmd_full} --since {shlex.quote(since)} "
                                     f"--until {shlex.quote(until)} -n {fetch_n}")
                self.log.emit("OK", f"[OK] 中间件日志 {len(mw_text.splitlines())} 行")
                self._dump("中间件（时间窗）", _truncate(mw_text, min(limit, 200)))

                self.progress.emit("抓取 Ubuntu 系统日志…")
                ub_text = self._grab(f"{ub_cmd_full} --since {shlex.quote(since)} "
                                     f"--until {shlex.quote(until)} -n {fetch_n}")
                self.log.emit("OK", f"[OK] Ubuntu 日志 {len(ub_text.splitlines())} 行")
                self._dump("Ubuntu 系统（时间窗）", _truncate(ub_text, min(limit, 200)))

                self.progress.emit("过滤应用层事件…")
                events, total = self._app_events(w_start, w_end)
                self.log.emit("OK", f"[OK] 应用层事件 {len(events)} 条（关键字过滤前 {total} 条）")

                self.progress.emit("匹配嵌入式日志包…")
                archives = self._archives(w_start, w_end)
                self.log.emit("OK" if archives else "WARN",
                              f"[{'OK' if archives else 'WARN'}] "
                              f"匹配到 {len(archives)} 个嵌入式压缩日志")
                # 压缩包只进结果包，界面原本看不到嵌入式文本；补上与预览按钮同一路径的回显
                self._dump("嵌入式最新日志（不按时间窗过滤，供对照）",
                           self._embedded_tail_text(min(limit, 200)))

                self.progress.emit("打包结果…")
                path = self._write_bundle(w_start, w_end, mode, events,
                                          mw_text, ub_text, archives,
                                          mw_cmd_full, ub_cmd_full)
                self.last_bundle = str(path)
                self.log.emit("OK", f"[OK] 已保存结果包 {path.name}")

                self.log.emit("INFO", f"[INFO] 应用事件预览 {min(limit, len(events))} / "
                                      f"{len(events)} 条")
                for ev in events[:limit]:
                    self.log.emit("INFO", f"[{w_end:%H:%M:%S}] [EVT] {ev.strip()[:200]}")
                self.log.emit("OK", "[OK] 排查完成")
                self.list_local()
            except Exception as e:  # noqa: BLE001
                self.log.emit("ERR", f"[ERR] 排查失败：{e}")
            finally:
                self.busy.emit(False)
                self.progress.emit("")

        self._thread(work)

    @staticmethod
    def _norm_journal(cmd: str) -> str:
        cmd = (cmd or "").strip()
        if "journalctl" in cmd and "--no-pager" not in cmd:
            cmd += " --no-pager"
        return cmd

    def _grab(self, cmd: str) -> str:
        self.log.emit("INFO", f"[CMD] {cmd}")
        try:
            out, err, rc = self._sh(cmd, timeout=240)
        except Exception as e:  # noqa: BLE001
            self.log.emit("ERR", f"[ERR] {e}")
            return ""
        if rc not in (0, None) and err.strip():
            self.log.emit("WARN", f"[WARN] rc={rc} {err.strip()[:200]}")
        return out

    # ---------------- 应用层事件 ----------------
    def _app_events(self, w_start: datetime, w_end: datetime):
        """应用层 jsonl 在**大脑**（原版 17560 就是走大脑 SSH）。

        新版之前只走小脑，`/home/naviai/navi_project/logs` 在小脑上不存在，
        所以应用事件永远是 0 条。这里大脑优先、小脑兜底，并把实际主机打进日志。
        """
        client, _pwd = self._client_of("big")
        host = "大脑"
        if client is None:
            client, _pwd = self._client_of("small")
            host = "小脑"
        if client is None:
            self.log.emit("WARN", "[WARN] 大脑/小脑 SSH 都未连接，跳过应用层事件")
            return [], 0

        def run(cmd: str, timeout: int = 60):
            with mute(client):
                return client.run_interactive(cmd, timeout=timeout)

        self.log.emit("INFO", f"[INFO] 应用层事件走{host} SSH（{APP_LOG_DIR}）")
        files = " ".join(f"{APP_LOG_DIR}/{n}" for n in TARGET_JSONL)
        cmd = f"ls -1 {files} 2>/dev/null"
        self.log.emit("INFO", f"[CMD] {cmd}")
        try:
            listing, _e, _rc = run(cmd, timeout=30)
        except Exception:  # noqa: BLE001
            listing = ""
        found = [ln.strip() for ln in (listing or "").splitlines() if ln.strip()]
        if not found:
            self.log.emit("WARN", f"[WARN] {host} 上未找到应用日志（{APP_LOG_DIR}）")
        events: list[str] = []
        total = 0
        for remote in found:
            try:
                raw, _err, _rc = run(f"cat {shlex.quote(remote)}", timeout=180)
            except Exception as e:  # noqa: BLE001
                self.log.emit("WARN", f"[WARN] 读取 {remote} 失败：{e}")
                continue
            n_file = 0
            for line in (raw or "").splitlines():
                line = line.strip()
                if not line:
                    continue
                n_file += 1
                total += 1
                if not any(k in line for k in KEYWORDS):
                    continue
                try:
                    obj = json.loads(line)
                    ts = _event_time(obj) if isinstance(obj, dict) else None
                except (ValueError, TypeError):
                    ts = None
                if ts is not None and not (w_start <= ts <= w_end):
                    continue
                events.append(line)
            self.log.emit("OK", f"[OK] {os.path.basename(remote)}：扫描 {n_file} 行")
        return events, total

    # ---------------- 嵌入式压缩包 ----------------
    def _archives(self, w_start: datetime, w_end: datetime) -> list[str]:
        days = []
        day = w_start.date()
        while day <= w_end.date():
            days.append(day.strftime("%Y%m%d"))
            day += timedelta(days=1)
        found: list[str] = []
        for day in days[:8]:
            cmd = f"ls -1 {REMOTE_ARCHIVE_ROOT}/{day} 2>/dev/null"
            self.log.emit("INFO", f"[CMD] {cmd}")
            try:
                out, _e, _rc = self._sh(cmd, timeout=30)
            except Exception:  # noqa: BLE001
                continue
            for name in out.splitlines():
                name = name.strip()
                if not name or not name.lower().endswith(ARCHIVE_SUFFIX):
                    continue
                # 包名里带起始时刻（xxx_20260101_101500.tar.gz）时按真实时段过滤：
                # 原来只按「日期目录」取，选 3 小时窗口也会把当天 20 多个大包全拖回来。
                if not archive_in_window(name, day, w_start, w_end):
                    self.log.emit("INFO", f"[FILTER] 跳过时段外的包 {name}")
                    continue
                found.append(f"{REMOTE_ARCHIVE_ROOT}/{day}/{name}")
        return found

    # ---------------- 打包 ----------------
    def _write_bundle(self, w_start, w_end, mode, events, mw_text, ub_text,
                      archives, mw_cmd, ub_cmd) -> Path:
        root = local_root()
        root.mkdir(parents=True, exist_ok=True)
        name = f"log_audit_{w_start:%Y-%m-%d_%H%M}.zip"
        path = root / name
        ssh = self._ssh()
        with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as zf:
            zf.writestr("application_events.jsonl", "\n".join(events) + ("\n" if events else ""))
            zf.writestr("middleware.log", mw_text)
            zf.writestr("ubuntu_system.log", ub_text)
            summary = [
                f"mode={mode}",
                f"range_start={w_start:{TIME_FMT}}",
                f"range_end={w_end:{TIME_FMT}}",
                f"middleware_cmd={mw_cmd}",
                f"ubuntu_cmd={ub_cmd}",
                f"app_log_dir={APP_LOG_DIR}",
                f"target_jsonl={','.join(TARGET_JSONL)}",
                f"keywords={','.join(KEYWORDS)}",
                f"app_events={len(events)}",
                f"middleware_lines={len(mw_text.splitlines())}",
                f"ubuntu_lines={len(ub_text.splitlines())}",
                f"embedded_archive_count={len(archives)}",
                f"embedded_archives={','.join(archives)}",
                f"generated={datetime.now():{TIME_FMT}}",
            ]
            zf.writestr("summary.txt", "\n".join(summary) + "\n")
            for remote in archives:
                if ssh is None:
                    break
                try:
                    self.progress.emit(f"下载 {os.path.basename(remote)}…")
                    data = ssh.remote_read_bytes(remote)
                    zf.writestr(os.path.basename(remote), data)
                    self.log.emit("OK", f"[OK] 已收进结果包：{os.path.basename(remote)} "
                                        f"({human_size(len(data))})")
                except Exception as e:  # noqa: BLE001
                    self.log.emit("WARN", f"[WARN] 下载 {remote} 失败：{e}")
        return path

    # ---------------- 最新日志预览 ----------------
    def preview(self, kind: str, lines: int = 200):
        def work():
            ssh = self._ssh()
            if ssh is None:
                self.log.emit("ERR", "[ERR] 需要先连接 SSH(小脑)")
                return
            n = max(1, int(lines or 200))
            try:
                if kind == "mw":
                    cmd = f"{self._norm_journal(MW_CMD_DEFAULT)} -n {n}"
                    self.log.emit("INFO", f"[CMD] {cmd}")
                    out, _e, _rc = self._sh(cmd, timeout=120)
                    self._dump("中间件最新日志", out)
                elif kind == "ubuntu":
                    cmd = f"{self._norm_journal(UBUNTU_CMD_DEFAULT)} -n {n}"
                    self.log.emit("INFO", f"[CMD] {cmd}")
                    out, _e, _rc = self._sh(cmd, timeout=120)
                    self._dump("Ubuntu 系统最新日志", out)
                else:
                    for name in EMBED_TAIL_FILES:
                        cmd = f"tail -n {n} {EMBED_FALLBACK_DIR}/{name} 2>/dev/null"
                        self.log.emit("INFO", f"[CMD] {cmd}")
                        out, _e, _rc = self._sh(cmd, timeout=60)
                        self._dump(name, out)
            except Exception as e:  # noqa: BLE001
                self.log.emit("ERR", f"[ERR] 读取失败：{e}")

        self._thread(work)

    def _dump(self, title: str, text: str):
        lines = (text or "").rstrip().splitlines()
        self.log.emit("INFO", f"[INFO] ── {title} · {len(lines)} 行 ──")
        if not lines:
            self.log.emit("WARN", "[WARN] 无输出")
            return
        for line in lines:
            self.log.emit("INFO", line[:400])

    def _embedded_tail_text(self, lines: int = 200) -> str:
        """三份嵌入式文本日志的尾部，与「查看嵌入式最新日志」走同一路径。

        执行排查原本只下载压缩包，界面里一条嵌入式文本都不显示；现场会误以为
        「执行日志排查没有日志」。这里把同样的 tail 结果并进执行输出。
        """
        n = max(1, int(lines or 200))
        blocks = []
        for name in EMBED_TAIL_FILES:
            cmd = f"tail -n {n} {EMBED_FALLBACK_DIR}/{name} 2>/dev/null"
            try:
                out, _e, _rc = self._sh(cmd, timeout=60)
            except Exception as exc:  # noqa: BLE001
                out = f"(读取失败: {exc})"
            blocks.append(f"--- {name} (最多{n}行) ---\n{(out or '').rstrip() or '(无日志输出)'}")
        return "\n\n".join(blocks)

    # ---------------- 容器日志排查 ----------------
    def _client_of(self, target: str = "small"):
        """target: small / big → (ssh 客户端, 口令)。口令判空只认空串，绝不 strip。"""
        if target == "big":
            client = getattr(self.ctx, "ssh_big", None)
            pwd = getattr(self.ctx, "big_pwd", "")
            ok = getattr(self.ctx, "big_ok", None)
        else:
            client = getattr(self.ctx, "ssh", None)
            pwd = getattr(self.ctx, "small_pwd", "")
            ok = getattr(self.ctx, "small_ok", None)
        if client is None:
            return None, ""
        if callable(ok) and not ok():
            return None, ""
        return client, ("" if pwd is None else str(pwd))

    def _docker(self, cmd: str, target: str = "small", timeout: int = 120):
        """执行 docker 命令；遇到 docker.sock 权限不足时用登录口令 sudo 重试一次。"""
        client, pwd = self._client_of(target)
        if client is None:
            raise RuntimeError(f"SSH({'大脑' if target == 'big' else '小脑'}) 未连接")
        with mute(client):
            out, err, rc = client.run_interactive(cmd, timeout=timeout)
        text = f"{out or ''}\n{err or ''}".lower()
        if rc == 0:
            return out or "", err or "", 0
        need_sudo = ("permission denied" in text or "docker.sock" in text
                     or "sudo" in text)
        if need_sudo and pwd != "":
            self.log.emit("INFO", "[INFO] docker 需要提权，改用登录口令 sudo 重试")
            inner = f"set +e; {cmd}; rc=$?; printf '\\n{EXIT_MARK}:%s\\n' \"$rc\""
            full = f"echo {shlex.quote(pwd)} | sudo -S -p '' bash -c {shlex.quote(inner)}"
            with mute(client):
                out, err, rc = client.run_interactive(full, timeout=timeout)
            kept, real_rc = [], rc
            for line in (out or "").splitlines():
                if EXIT_MARK in line:
                    tail = line.split(EXIT_MARK + ":", 1)[-1].strip()
                    if tail.lstrip("-").isdigit():
                        real_rc = int(tail)
                    continue
                kept.append(line)
            return "\n".join(kept), err or "", real_rc
        return out or "", err or "", rc

    def list_containers(self, target: str = "small"):
        def work():
            self.busy.emit(True)
            self.progress.emit("查找容器…")
            self.log.emit("INFO", f"[CMD] {CONTAINER_PS_CMD}")
            rows: list[dict] = []
            try:
                out, err, rc = self._docker(CONTAINER_PS_CMD, target, timeout=60)
            except Exception as e:  # noqa: BLE001
                self.log.emit("ERR", f"[ERR] 查找容器失败：{e}")
                self.containers.emit([])
                self.busy.emit(False)
                self.progress.emit("")
                return
            text = f"{out}\n{err}".lower()
            if rc != 0 and ("command not found" in text or "no such file" in text):
                self.log.emit("ERR", "[ERR] 对端没有 docker 命令"
                                     "[HINT] 该机型可能是原生进程部署，改用上方时间窗排查")
                self.containers.emit([])
            else:
                for line in (out or "").splitlines():
                    line = line.strip()
                    if not line or "|" not in line:
                        continue
                    parts = line.split("|")
                    name = parts[0].strip()
                    if not name:
                        continue
                    rows.append({
                        "name": name,
                        "image": parts[1].strip() if len(parts) > 1 else "",
                        "status": parts[2].strip() if len(parts) > 2 else "",
                    })
                if rows:
                    self.log.emit("OK", f"[OK] 找到 {len(rows)} 个容器")
                else:
                    self.log.emit("WARN", "[WARN] 没有查到容器"
                                          + (f"（rc={rc}）" if rc not in (0, None) else ""))
                self.containers.emit(rows)
            self.busy.emit(False)
            self.progress.emit("")

        self._thread(work)

    def container_logs(self, name: str, lines: int = 200, target: str = "small",
                       save_path: str = ""):
        def work():
            # 别写 name = (name or ...)：闭包里赋值会让 name 变局部变量 → UnboundLocalError
            cname = (name or "").strip()
            if not cname:
                self.log.emit("WARN", "[WARN] 先选择一个容器")
                return
            self.busy.emit(True)
            try:
                n = max(1, int(lines or 200))
                cmd = f"docker logs --tail {n} --timestamps {shlex.quote(cname)}"
                self.log.emit("INFO", f"[CMD] {cmd}")
                out, err, rc = self._docker(cmd, target, timeout=120)
                # docker logs 把普通输出写 stderr，两路都要看
                body = "\n".join(x for x in (out or "", err or "") if x.strip())
                if not body.strip():
                    self.log.emit("WARN", f"[WARN] 容器 {cname} 没有日志输出"
                                          + (f"（rc={rc}）" if rc not in (0, None) else ""))
                    return
                rows = body.rstrip().splitlines()
                self.log.emit("OK", f"[OK] 容器 {cname} 最近 {len(rows)} 行")
                for line in rows:
                    self.log.emit("INFO", line[:400])
                if save_path:
                    with open(save_path, "w", encoding="utf-8") as fh:
                        fh.write(f"# container={cname}\n"
                                 f"# target={'大脑' if target == 'big' else '小脑'}\n"
                                 f"# command={cmd}\n"
                                 f"# exported={datetime.now():{TIME_FMT}}\n\n")
                        fh.write("\n".join(rows) + "\n")
                    self.log.emit("OK", f"[OK] 已保存到 {save_path}")
            except Exception as e:  # noqa: BLE001
                self.log.emit("ERR", f"[ERR] 获取容器日志失败：{e}")
            finally:
                self.busy.emit(False)
                self.progress.emit("")

        self._thread(work)

    # ---------------- 本地历史 ----------------
    def list_local(self):
        def work():
            root = local_root()
            out = []
            if root.is_dir():
                # 结果包（zip）与本机 .log / .txt 一起列：现场经常要直接翻
                # 拷贝来的单文件日志，原来只能看 zip。
                pats = ("*.zip", "*.log", "*.txt", "*.log.gz", "*.tar.gz")
                paths = []
                for pat in pats:
                    paths.extend(root.glob(pat))
                for p in sorted(paths, key=lambda x: x.stat().st_mtime, reverse=True):
                    try:
                        st = p.stat()
                        out.append((str(p), human_size(st.st_size),
                                    datetime.fromtimestamp(st.st_mtime).strftime(TIME_FMT)))
                    except OSError:
                        continue
            self.bundles.emit(out)

        self._thread(work)

    def load_bundle(self, path: str, lines: int = 200):
        """载入本地结果包（zip）；也支持单个 .log / .txt（尾部 N 行）。"""
        def work():
            try:
                if not path or not os.path.isfile(path):
                    self.log.emit("ERR", "[ERR] 文件不存在")
                    return
                n = max(1, int(lines))
                if not zipfile.is_zipfile(path):
                    self._load_plain(path, n)
                    return
                with zipfile.ZipFile(path) as zf:
                    names = zf.namelist()
                    self.log.emit("OK", f"[OK] 载入 {os.path.basename(path)} · "
                                        f"{len(names)} 个条目")
                    if "summary.txt" in names:
                        for line in zf.read("summary.txt").decode("utf-8", "ignore").splitlines():
                            self.log.emit("INFO", f"[SUMMARY] {line}")
                    for entry in ("middleware.log", "ubuntu_system.log"):
                        if entry not in names:
                            continue
                        text = zf.read(entry).decode("utf-8", "ignore")
                        self._dump(entry, _truncate(text, n))
                    if "application_events.jsonl" in names:
                        text = zf.read("application_events.jsonl").decode("utf-8", "ignore")
                        rows = [r for r in text.splitlines() if r.strip()]
                        self._dump("application_events", "\n".join(rows[:n]))
            except Exception as e:  # noqa: BLE001
                self.log.emit("ERR", f"[ERR] 载入失败：{e}")

        self._thread(work)

    def _load_plain(self, path: str, lines: int):
        """普通文本日志：按关键字过滤可选，默认取尾部 N 行。"""
        name = os.path.basename(path)
        if name.lower().endswith(".gz"):
            import gzip
            with gzip.open(path, "rt", encoding="utf-8", errors="ignore") as f:
                text = f.read()
        else:
            with open(path, "r", encoding="utf-8", errors="ignore") as f:
                text = f.read()
        total = len(text.splitlines())
        self.log.emit("OK", f"[OK] 载入 {name} · {total} 行 · 预览尾部 {lines} 行")
        self._dump(name, _tail(text, lines))
