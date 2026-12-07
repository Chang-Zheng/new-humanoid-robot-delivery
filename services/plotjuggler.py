"""15 PlotJuggler —— 本机/Pico 部署与启动、导出嵌入式 csv（设计稿 15.1）。

两条路径：
    本机（Windows）：跑 `files/plotjuggler-win/plotjuggler.exe`，部署 = 检查文件是否就位
    本机（Linux）  ：AppImage 解包到 ~/.local/opt/plotjuggler，写 ~/.local/bin/plotjuggler 启动器
    Pico          ：把 `.run` 传到 /tmp，`sudo -S bash <run>` 安装，装完探测
                    /opt/ros/noetic/lib/plotjuggler/plotjuggler

远端启动一律「前台 exec」：会话一断 X11 通道就没了，所以不能加 `&`。
Windows 下走 paramiko 的 X11 通道（`core/x11_forward.start_remote_gui`），
Linux 下走 `ssh -Y -C`（与旧版一致）。
"""

from __future__ import annotations

import glob
import os
import re
import shlex
import subprocess
import sys
import threading
import time
from pathlib import Path

from PyQt6.QtCore import QObject, pyqtSignal

from core.app_paths import app_base_dir, files_dir, writable_dir

REMOTE_EXE_PATTERNS = (
    "/opt/ros/*/lib/plotjuggler/plotjuggler",
    "/opt/PlotJuggler/plotjuggler",
    "/opt/PlotJuggler/bin/plotjuggler",
    "/snap/bin/plotjuggler",
    "/usr/local/bin/plotjuggler",
    "/usr/bin/plotjuggler",
)
REMOTE_CSV_DIR = "/home/nav01/CodeFiles/sdk/zjhrobotsdkreleaseproject/LogFile"

#: 远端库搜索目录（ROS deb / 官方 deb 装完后这些目录**不在**默认搜索路径上）
REMOTE_LIB_DIRS = (
    "/opt/ros/noetic/lib",
    "/opt/PlotJuggler/lib",
    "/usr/local/lib",
    "/usr/lib/x86_64-linux-gnu",
)


def lib_path_script(exe_dir: str = "") -> str:
    """拼一段「把这些存在的目录塞进 LD_LIBRARY_PATH」的 shell 片段。

    为什么需要：Pico 上 plotjuggler 是 ROS deb 装的，`libQt5XcbQpa.so.5`、
    `libxkbcommon-x11.so.0` 这类库落在 `/opt/ros/noetic/lib`，而该目录默认
    不在 `ld.so` 搜索路径里 —— 直接起会报
    「error while loading shared libraries: libQt5XcbQpa.so.5」然后秒退。
    """
    dirs = [d for d in ((exe_dir,) + REMOTE_LIB_DIRS) if d]
    listed = " ".join(shlex.quote(d) for d in dirs)
    return (
        f"for d in {listed}; do "
        'if [ -d "$d" ]; then '
        'case ":$LD_LIBRARY_PATH:" in *":$d:"*) ;; '
        '*) LD_LIBRARY_PATH="$d${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}";; esac; '
        "fi; done; export LD_LIBRARY_PATH"
    )


def pkg_version(filename: str) -> str:
    """从安装包文件名里取版本号：plotjuggler_3.9.1_ros-noetic-focal-amd64.run → 3.9.1。"""
    m = re.search(r"_v?(\d+\.\d+(?:\.\d+)?)_", os.path.basename(filename or ""))
    return m.group(1) if m else ""


def _ver_key(v: str) -> str:
    """'3.9.1-1' → '3.9.1'；'v3.9' → '3.9'；取不出数字就返回空串。"""
    m = re.match(r"\s*v?(\d+(?:\.\d+)*)", str(v or ""))
    return m.group(1) if m else ""


def same_version(a: str, b: str) -> bool:
    """dpkg 版本（3.9.1-1）与包名版本（3.9.1）算同一个版本。"""
    ka, kb = _ver_key(a), _ver_key(b)
    if not ka or not kb:
        return False
    return ka == kb

LAUNCHER_TMPL = """#!/bin/sh
# NAVIAI 自动生成：启动本机解包的 PlotJuggler（免 FUSE / 免 snapd）
APPDIR="{appdir}"
export APPDIR
exec "$APPDIR/AppRun" "$@"
"""


def is_windows() -> bool:
    return sys.platform.startswith("win")


def pkg_dir() -> Path:
    """安装包目录（*.AppImage / *noetic*.run）。

    `new/files/` 在开发期可能是空的，`files_dir()` 会回退到并排的 master 仓库，
    打包后则命中程序目录下的 `files/`。
    """
    return Path(files_dir("plotjuggler"))


def win_exe() -> Path:
    return Path(files_dir("plotjuggler-win", "plotjuggler.exe"))


def local_appimage() -> str:
    for pat in ("*.AppImage", "*.appimage", "*.run"):
        hits = sorted(glob.glob(str(pkg_dir() / pat)))
        if hits:
            return hits[0]
    return ""


def remote_run_pkg() -> str:
    for name in glob.glob(str(pkg_dir() / "*.run")):
        low = os.path.basename(name).lower()
        if "plotjuggler" in low and "noetic" in low:
            return name
    return ""


class PlotJugglerService(QObject):
    log = pyqtSignal(str, str)
    busy = pyqtSignal(bool)

    def __init__(self, ctx, parent=None):
        super().__init__(parent)
        self.ctx = ctx
        self._proc = None
        self._session = None
        self._lock = threading.Lock()

    # ---------------- 基础 ----------------
    def _ssh(self):
        ssh = getattr(self.ctx, "ssh", None)
        if ssh is None or not getattr(self.ctx, "small_ok", lambda: False)():
            return None
        return ssh

    def _thread(self, fn):
        def wrap():
            self.busy.emit(True)
            try:
                fn()
            finally:
                self.busy.emit(False)

        threading.Thread(target=wrap, daemon=True).start()

    def _say(self, level: str, text: str):
        self.log.emit(level, text)

    # ---------------- 本机 ----------------
    def deploy_local(self):
        def work():
            if is_windows():
                exe = win_exe()
                if exe.is_file():
                    self._say("OK", f"[OK] 本机 PlotJuggler 已就位：{exe}")
                else:
                    self._say("ERR", "[ERR] 缺少 files/plotjuggler-win/plotjuggler.exe")
                    self._say("INFO", f"[INFO] 放到 {exe.parent} 后重试")
                return

            found = self._probe_local()
            if found:
                self._say("OK", f"[OK] 本机已安装 PlotJuggler：{found}")
                return
            pkg = local_appimage()
            if not pkg:
                self._say("ERR", f"[ERR] 没找到安装包（{pkg_dir()} 下需有 *.AppImage）")
                return
            self._say("INFO", f"[CMD] {os.path.basename(pkg)} --appimage-extract")
            try:
                os.chmod(pkg, os.stat(pkg).st_mode | 0o111)
                tmp = writable_dir("plotjuggler_extract")
                subprocess.run([pkg, "--appimage-extract"], cwd=tmp,
                               stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                               timeout=600, check=False)
                root = Path(tmp) / "squashfs-root"
                if not (root / "AppRun").exists():
                    self._say("ERR", "[ERR] 解包失败：没有 squashfs-root/AppRun")
                    return
                target = Path.home() / ".local" / "opt" / "plotjuggler"
                target.parent.mkdir(parents=True, exist_ok=True)
                if target.exists():
                    subprocess.run(["rm", "-rf", str(target)], check=False)
                root.rename(target)
                launcher = Path.home() / ".local" / "bin" / "plotjuggler"
                launcher.parent.mkdir(parents=True, exist_ok=True)
                launcher.write_text(LAUNCHER_TMPL.format(appdir=target), encoding="utf-8")
                launcher.chmod(0o755)
                (target / ".naviai-version").write_text(
                    Path(pkg).stem, encoding="utf-8")
                self._say("OK", f"[OK] 已部署到 {target}（启动器 {launcher}）")
            except Exception as e:  # noqa: BLE001
                self._say("ERR", f"[ERR] 本机部署失败：{e}")

        self._thread(work)

    @staticmethod
    def _probe_local() -> str:
        cands = ["/usr/bin/plotjuggler", "/usr/local/bin/plotjuggler",
                 "/snap/bin/plotjuggler",
                 str(Path.home() / ".local" / "bin" / "plotjuggler"),
                 str(Path.home() / ".local" / "opt" / "plotjuggler" / "AppRun")]
        for c in cands:
            if os.path.isfile(c) and os.access(c, os.X_OK):
                return c
        return ""

    def start_local(self):
        def work():
            if is_windows():
                exe = win_exe()
                if not exe.is_file():
                    self._say("ERR", "[ERR] 先放好 plotjuggler.exe 再启动")
                    return
                try:
                    self._proc = subprocess.Popen(
                        [str(exe)], stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL, close_fds=True)
                    time.sleep(1.2)
                    if self._proc.poll() is None:
                        self._say("OK", f"[OK] 本机 PlotJuggler 已启动 (PID {self._proc.pid})")
                    else:
                        self._say("ERR", f"[ERR] 启动后立即退出（rc={self._proc.returncode}）")
                except Exception as e:  # noqa: BLE001
                    self._say("ERR", f"[ERR] 启动失败：{e}")
                return

            exe = self._probe_local()
            if not exe:
                self._say("ERR", "[ERR] 未找到可执行的 PlotJuggler，先点「本机部署」")
                return
            if not os.environ.get("DISPLAY") and not os.environ.get("WAYLAND_DISPLAY"):
                self._say("ERR", "[ERR] 没有 DISPLAY / WAYLAND_DISPLAY，图形界面起不来")
                return
            log_path = Path.home() / ".local" / "opt" / "plotjuggler" / "plotjuggler.log"
            log_path.parent.mkdir(parents=True, exist_ok=True)
            try:
                fp = open(log_path, "ab")
                self._proc = subprocess.Popen([exe], stdin=subprocess.DEVNULL,
                                              stdout=fp, stderr=fp, close_fds=True,
                                              start_new_session=True)
                time.sleep(1.5)
                if self._proc.poll() is None:
                    self._say("OK", f"[OK] 本机 PlotJuggler 已启动 (PID {self._proc.pid})")
                else:
                    self._say("ERR", f"[ERR] 启动后立即退出（rc={self._proc.returncode}），"
                                     f"日志 {log_path}")
            except Exception as e:  # noqa: BLE001
                self._say("ERR", f"[ERR] 启动失败：{e}")

        self._thread(work)

    # ---------------- Pico ----------------
    def _resolve_password(self, ssh):
        """装 PlotJuggler 要 sudo，必须拿到小脑口令。

        ⚠️ 只认空串、绝不 strip（现场小脑口令可能就是一个空格）。
        旧版只用 ctx.small_pwd，一旦登录页那一栏是空的（走 key/代理认证、
        或一键重连后档案被覆盖），明明会话已经认证过也报「口令为空」而不装。
        这里把「本次会话真正通过认证的口令」和环境变量都算进来。
        """
        cands = (
            (getattr(self.ctx, "small_pwd", ""), "登录页·小脑口令"),
            (getattr(ssh, "password", ""), "本次 SSH 会话口令"),
            (os.environ.get("NAVIAI_SMALL_PWD", ""), "环境变量 NAVIAI_SMALL_PWD"),
        )
        for val, src in cands:
            if val is not None and val != "":
                return str(val), src
        return "", ""

    def deploy_pico(self):
        def work():
            ssh = self._ssh()
            if ssh is None:
                self._say("ERR", "[ERR] 先连接 SSH(小脑)")
                return
            pkg = remote_run_pkg()
            if not pkg or not os.path.isfile(pkg):
                self._say("ERR", f"[ERR] 没找到 Pico 安装包（{pkg_dir()} 下需有 *noetic*.run）")
                self._say("INFO", f"[INFO] 把 plotjuggler_*_ros-noetic-*.run 放到 {pkg_dir()} 后重试")
                return
            name = os.path.basename(pkg)
            ver = pkg_version(name)
            remote = f"/tmp/{name}"

            # 1. 先看目标机现状（只用于把日志说清楚，不再「已装就跳过」——
            #    现场点「部署」就是要装/覆盖，跳过会被当成「点了没反应」）
            old_path, old_ver = self._probe_remote(ssh)
            if old_path:
                self._say("INFO",
                          f"[INFO] 目标机已有 {old_path}（{old_ver or '版本未知'}），"
                          f"按本次操作覆盖为 {ver or name}")
                if ver and same_version(old_ver, ver):
                    self._say("INFO", "[INFO] 版本相同，仍会重装一遍以确保文件完整")

            # 2. 上传 + 大小校验
            try:
                size = os.path.getsize(pkg)
                self._say("INFO", f"[INFO] 上传 {name}（{size / 1048576.0:.1f} MB）→ {remote}")
                ssh.upload(pkg, remote)
                st = ssh.remote_stat(remote)
                rsize = int(getattr(st, "st_size", -1)) if st is not None else -1
                if rsize != size:
                    raise RuntimeError(f"上传后大小不一致（本地 {size} / 远端 {rsize}）")
                ssh.execute_command(f"chmod +x {shlex.quote(remote)}")
                self._say("OK", f"[OK] 安装包已就位：{remote}（{size} B）")
            except Exception as e:  # noqa: BLE001
                self._say("ERR", f"[ERR] 上传安装包失败：{e}")
                return

            # 3. 口令（sudo 用）
            pwd, src = self._resolve_password(ssh)
            if not pwd:
                self._say("ERR", f"[ERR] 没有小脑口令，sudo 安装未执行（安装包已在 {remote}）")
                self._say("INFO", "[INFO] 处置：回登录页把**小脑**那一行的密码填上，"
                                  "或设 NAVIAI_SMALL_PWD 后重试")
                self._say("INFO", f"[INFO] 兜底：在 Pico 上手动执行 sudo bash {remote}")
                return
            self._say("INFO", f"[INFO] 小脑口令来源：{src}")

            # 4. 安装。--nox11：Makeself 包默认会在装完后拉一个 xterm 显示结尾信息，
            #    远端没有 X 或 xterm 时会挂住直到超时，看起来就像「部署失败」。
            #    DEBIAN_FRONTEND=noninteractive：dpkg 出提示时不等人。
            cmd = ("export DEBIAN_FRONTEND=noninteractive; "
                   f"printf '%s\\n' {shlex.quote(pwd)} | "
                   f"sudo -S -p '' bash {shlex.quote(remote)} --nox11")
            self._say("INFO", "[CMD] sudo -S bash <run> --nox11（内部 dpkg -i，约 30~60 s）")
            try:
                out, err, rc = ssh.run_interactive(cmd, timeout=420)
            except TimeoutError:
                self._say("ERR", "[ERR] 安装超时（>420 s）：大概率是 dpkg 在等输入或网络慢")
                self._say("INFO", f"[INFO] 安装包仍在 {remote}，可在 Pico 上手动执行："
                                  f"sudo bash {remote} --nox11")
                return
            except Exception as e:  # noqa: BLE001
                self._say("ERR", f"[ERR] 安装命令执行失败：{e}")
                return

            tail = [ln for ln in (out or "").strip().splitlines() if ln.strip()][-14:]
            for line in tail:
                self._say("INFO", line[:300])
            if rc:
                self._say("WARN", f"[WARN] 安装命令退出码 {rc}"
                                  + (f"：{(err or '').strip().splitlines()[-1][:200]}"
                                     if (err or "").strip() else ""))

            # 5. 以「装完实测探测」为准，而不是只看返回码
            found, fver = self._probe_remote(ssh)
            if found:
                self._say("OK", f"[OK] Pico 部署完成：{found}（{fver or ver or '版本未知'}）")
                return
            self._say("ERR", "[ERR] 安装命令结束，但仍找不到 plotjuggler 可执行文件")
            for line in tail[-4:]:
                self._say("ERR", f"    {line[:200]}")
            self._say("INFO", f"[INFO] 安装包仍在 {remote}，可在 Pico 上手动执行："
                              f"sudo bash {remote}")

        self._thread(work)

    def _probe_remote(self, ssh):
        """探测目标机上 PlotJuggler 的绝对路径，返回 (路径, 版本)。

        ⚠️ 不能用 `which`：ROS deb 把可执行文件装在
        `/opt/ros/noetic/lib/plotjuggler/plotjuggler`，该目录**不在 PATH** 上，
        装成功了 `which` 依然是空 —— 于是「部署报失败、其实装好了」。
        """
        script = (
            "for p in " + " ".join(REMOTE_EXE_PATTERNS) + "; do "
            "if [ -x \"$p\" ]; then echo \"$p\"; exit 0; fi; done; "
            "command -v plotjuggler 2>/dev/null || echo ''"
        )
        try:
            out, _e, _rc = ssh.run_interactive(script, timeout=40)
        except Exception:  # noqa: BLE001
            return "", ""
        path = ""
        for line in reversed((out or "").splitlines()):
            cand = line.strip()
            if cand.startswith("/") and cand.endswith("plotjuggler") and " " not in cand:
                path = cand
                break
        if not path:
            return "", ""
        ver = ""
        try:
            vout, _e2, _r2 = ssh.run_interactive(
                "dpkg-query -W ros-noetic-plotjuggler 2>/dev/null | awk '{print $2}'"
                " || true", timeout=30)
            ver = (vout or "").strip().splitlines()[-1].strip() if (vout or "").strip() else ""
        except Exception:  # noqa: BLE001
            ver = ""
        return path, ver

    def start_pico(self):
        def work():
            ssh = self._ssh()
            if ssh is None:
                self._say("ERR", "[ERR] 先连接 SSH(小脑)")
                return
            exe, _ver = self._probe_remote(ssh)
            if not exe:
                self._say("ERR", "[ERR] Pico 上没有 plotjuggler，先点「Pico 部署」")
                return
            # 库目录补齐：ROS deb 把 Qt 插件和依赖装在 /opt/ros/noetic/lib 等处，
            # 这些目录不在默认搜索路径上，直接起会报
            # 「error while loading shared libraries: libQt5XcbQpa.so.5」
            env = lib_path_script(os.path.dirname(exe))
            missing = self._missing_libs(ssh, exe, env)
            if missing:
                self._say("WARN", f"[WARN] ldd 检出 {len(missing)} 个缺失动态库：")
                for line in missing[:8]:
                    self._say("WARN", "    " + line[:180])
                self._say("WARN", "[WARN] 已把 /opt/ros/noetic/lib、/opt/PlotJuggler/lib、"
                                  "/usr/local/lib 加进 LD_LIBRARY_PATH 再试；仍失败就在 Pico 上执行："
                                  "sudo apt install -y libqt5xcbqpa5 libxcb-xinerama0 libxkbcommon-x11-0")
            else:
                self._say("INFO", "[INFO] 动态库自检通过（ldd 无 not found）")
            inner = (
                "source /opt/ros/noetic/setup.bash >/dev/null 2>&1 || true; "
                f"{env}; "
                "export QT_X11_NO_MITSHM=1 QT_AUTO_SCREEN_SCALE_FACTOR=0 "
                "QT_XCB_GL_INTEGRATION=none; "
                f"exec {exe} --disable_opengl --nosplash")
            log_dir = writable_dir("logs")
            log_path = os.path.join(
                log_dir, f"x11_Pico_plotjuggler_{time.strftime('%Y%m%d_%H%M%S')}.log")
            if is_windows():
                self._start_pico_x11(ssh, inner, log_path)
            else:
                self._start_pico_sshy(inner, log_path)

        # ⚠️ 这行以前被误缩进到 `_missing_libs()` 的 `return` 之后（死代码），
        # `start_pico()` 于是只定义 work 却从不启动线程 —— 点「Pico 启动」什么都不发生，
        # 页面上连一行日志都没有。必须留在这里。
        self._thread(work)

    def _missing_libs(self, ssh, exe: str, env: str = "") -> list[str]:
        """`ldd` 里报 not found 的库（先带上补齐后的 LD_LIBRARY_PATH 再查）。"""
        script = (f"{env}; " if env else "") + \
            f"ldd {shlex.quote(exe)} 2>&1 | grep 'not found' || true"
        try:
            out, _e, _rc = ssh.run_interactive(script, timeout=40)
        except Exception:  # noqa: BLE001
            return []
        return [ln.strip() for ln in (out or "").splitlines() if "not found" in ln]

    def _start_pico_x11(self, ssh, remote_cmd: str, log_path: str):
        try:
            from core import x11_forward as X
        except Exception as e:  # noqa: BLE001
            self._say("ERR", f"[ERR] X11 转发模块不可用：{e}")
            return
        try:
            # ensure_x_server 返回 (display dict, 失败说明) 元组，不是 dict
            display, why = X.ensure_x_server(log=lambda m: self._say("INFO", m))
            if not display:
                self._say("ERR", f"[ERR] 本机 X server 起不来：{why}")
                return
            self._say("OK", f"[OK] 本机 X server {display.get('display') or display}")
            session = X.start_remote_gui(ssh, remote_cmd, display, log_path,
                                         on_log=lambda m: self._say("INFO", m))
            with self._lock:
                self._session = session
            time.sleep(8.0)
            if session.alive():
                self._say("OK", "[OK] 远程进程仍在运行，窗口应已出现")
            else:
                self._say("WARN", "[WARN] 远程进程已退出，看下方日志尾部")
            self._dump_tail(log_path)
        except Exception as e:  # noqa: BLE001
            self._say("ERR", f"[ERR] X11 启动失败：{e}")
            self._dump_tail(log_path)

    def _start_pico_sshy(self, inner: str, log_path: str):
        """Linux 兜底：本机 `sshpass + ssh -Y`（`inner` 是已经拼好的远端启动串）。

        ⚠️ 目标必须是**小脑自己**：`ctx.ros_host` 是大脑/ROS 主机地址，用它 + `naviai`
        账号去连 Pico 只会 Permission denied。真实连接目标与通过认证的口令都记在
        SSH 会话上（`ssh.host` / `ssh._username` / `ssh.password`，见第 71/72 章）。
        """
        if not os.environ.get("DISPLAY"):
            self._say("ERR", "[ERR] 没有 DISPLAY，无法做 X11 转发")
            return
        ssh = self._ssh()
        host = str(getattr(ssh, "host", "") or "")
        user = str(getattr(ssh, "_username", "") or "")
        pwd, _src = self._resolve_password(ssh)
        if not host or not user:
            self._say("ERR", "[ERR] 拿不到小脑地址或账号，先重连 SSH(小脑)")
            return
        if not pwd:
            self._say("ERR", "[ERR] 没有小脑口令，ssh -Y 无法自动认证（可配免密后重试）")
            return
        cmd = ["sshpass", "-p", pwd, "ssh",
               "-o", "StrictHostKeyChecking=no",
               "-o", "UserKnownHostsFile=/dev/null",
               "-o", "ConnectTimeout=10",
               "-o", "PubkeyAuthentication=no",
               "-Y", "-C",
               f"{user}@{host}", f"bash -c {shlex.quote(inner)}"]
        try:
            fp = open(log_path, "ab")
            self._proc = subprocess.Popen(cmd, stdin=subprocess.DEVNULL,
                                          stdout=fp, stderr=fp, close_fds=True)
            self._say("INFO", f"[INFO] ssh -Y 已发起，日志 {os.path.basename(log_path)}")
            time.sleep(8.0)
            if self._proc.poll() is None:
                self._say("OK", "[OK] 远程进程仍在运行，窗口应已出现")
            else:
                self._say("WARN", f"[WARN] ssh 已退出（rc={self._proc.returncode}）")
            self._dump_tail(log_path)
        except FileNotFoundError:
            self._say("ERR", "[ERR] 缺 sshpass：sudo apt install sshpass")
        except Exception as e:  # noqa: BLE001
            self._say("ERR", f"[ERR] 启动失败：{e}")

    def _dump_tail(self, log_path: str, lines: int = 8):
        try:
            if not os.path.isfile(log_path):
                return
            text = Path(log_path).read_text(encoding="utf-8", errors="ignore")
            tail = text.strip().splitlines()[-lines:]
            for line in tail:
                self._say("INFO", f"[LOG] {line[:300]}")
            low = text.lower()
            if "aborted" in low or "tkill" in low:
                self._say("WARN", "[WARN] 日志出现 aborted/tkill：远端进程被杀，不是转发断了")
        except Exception:  # noqa: BLE001
            pass

    # ---------------- 导出 csv ----------------
    def export_csv(self, local_dir: str):
        def work():
            ssh = self._ssh()
            if ssh is None:
                self._say("ERR", "[ERR] 先连接 SSH(小脑)")
                return
            if not local_dir or not os.path.isdir(local_dir):
                self._say("ERR", "[ERR] 本地目录无效")
                return
            try:
                cmd = f"ls -1 {REMOTE_CSV_DIR}/*.csv 2>/dev/null"
                self._say("INFO", f"[CMD] {cmd}")
                out, _e, _rc = ssh.run_interactive(cmd, timeout=60)
                files = [ln.strip() for ln in (out or "").splitlines() if ln.strip().endswith(".csv")]
                if not files:
                    self._say("WARN", "[WARN] 远端没有 csv 文件")
                    return
                self._say("OK", f"[OK] 找到 {len(files)} 个 csv")
                ok = 0
                for remote in files:
                    name = os.path.basename(remote)
                    local = os.path.join(local_dir, name)
                    try:
                        ssh.download(remote, local)
                        size = os.path.getsize(local) / 1024.0
                        self._say("OK", f"[OK] {name}（{size:.1f} KB）")
                        ok += 1
                    except Exception as e:  # noqa: BLE001
                        self._say("WARN", f"[WARN] {name} 下载失败：{e}")
                self._say("OK", f"[OK] 导出完成 {ok}/{len(files)} → {local_dir}")
            except Exception as e:  # noqa: BLE001
                self._say("ERR", f"[ERR] 导出失败：{e}")

        self._thread(work)

    # ---------------- 收尾 ----------------
    def stop_all(self):
        with self._lock:
            session, self._session = self._session, None
        if session is not None:
            try:
                session.close()
            except Exception:  # noqa: BLE001
                pass
        proc, self._proc = self._proc, None
        if proc is not None and proc.poll() is None:
            try:
                proc.terminate()
            except Exception:  # noqa: BLE001
                pass
