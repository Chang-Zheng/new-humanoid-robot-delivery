# -*- coding: utf-8 -*-
"""X11 转发：把远端（Pico / 大脑）的 GUI 窗口画到本机。

为什么单独写一套（第 82 章）
--------------------------
Linux 侧一直用「本机 sshpass + ssh -Y」这条命令行路子（见 main_window 的
`_start_plotjuggler_pico`）。它有两个硬前提：

  1. 本机有 `sshpass`（Windows 没有，也不打算装）；
  2. 本机必须**能直达**目标机 22 端口（经大脑跳转时小脑是容器名，本机解析不了，
     现场靠「让 Pico 自己报网卡地址再逐个探测」绕过去）。

paramiko 自带 X11 转发（`Channel.request_x11()` + 传输层的 `x11` 通道回调），
于是可以换一条更省事的路：**复用已经认证好的会话**开一个 X11 会话 ——
不用口令、不用 sshpass、不用本机直达目标机，Windows / Linux 同一套代码。

代价：一个 X11「连接」= 一条 paramiko 通道 + 一条本机 TCP 连接到 X server，
数据在 Python 里搬。够 GUI 用，但别指望和原生 ssh 一样快。

⚠️ cookie 说明：X11 转发的正规定式是「发一个假 cookie 给远端，本地收到连接后
把握手包里的假 cookie 换成真的」（OpenSSH 就是这么做的）。换 cookie 需要本机
`xauth` 读出真 cookie —— Windows 上没有 xauth，所以这里**不做替换**，直接透传。
⇒ 本机 X server 必须以「无访问控制」方式启动（VcXsrv 的 `-ac`）。

⚠️ 因此 Windows 版**自带 VcXsrv**（`files/xserver/vcxsrv/`，免安装、不需管理员）：
`ensure_x_server()` 先找本机已有的 X server，没有就自己拉起 `-ac` 的那个，
用户不需要去下 VcXsrv、也不需要改任何设置。
"""

import os
import socket
import struct
import subprocess
import sys
import threading
import time

IS_WINDOWS = sys.platform.startswith("win")

#: X11 连接握手（connection setup）的返回状态
SETUP_FAILED = 0
SETUP_OK = 1
SETUP_AUTHENTICATE = 2


# ──────────────────────────────────────────────────────────────
# 本机 X server
# ──────────────────────────────────────────────────────────────
def parse_display(text):
    """把 `127.0.0.1:0.0` / `:0` / `localhost:10` 解成 (host, display)。

    解析不出来返回 ("", -1)。`/tmp/.X11-unix/X0` 这种 unix socket 写法在
    Windows 上不存在，直接判为无效（宁可报「没找到」也不猜）。
    """
    s = (text or "").strip()
    if not s or s.startswith("/"):
        return ("", -1)
    host = "127.0.0.1"
    rest = s
    if ":" in s:
        head, rest = s.rsplit(":", 1)
        host = head.strip() or "127.0.0.1"
        # 去掉 X11 的传输前缀（tcp/ 之类）
        if "/" in host:
            host = host.rsplit("/", 1)[-1]
    disp = rest.split(".")[0].strip()
    try:
        n = int(disp)
    except (TypeError, ValueError):
        return ("", -1)
    if n < 0:
        return ("", -1)
    if host in ("localhost", "unix"):
        host = "127.0.0.1"
    return (host, n)


def probe_x_server(host="127.0.0.1", port=6000, timeout=2.0):
    """用最小的 X11 握手判断端口后面是不是「不用鉴权就能连」的 X server。

    返回 (state, detail)：
      ``("ok", …)``   —— 握手成功、无需 cookie（可以透传）
      ``("auth", …)`` —— 是 X server，但要 MIT-MAGIC-COOKIE（必须改成 -ac 启动）
      ``("dead", …)`` —— 连不上/不是 X server
    """
    req = b"l\x00" + struct.pack("<HHHHH", 11, 0, 0, 0, 0)
    sock = None
    try:
        sock = socket.create_connection((host, int(port)), timeout=timeout)
        sock.settimeout(timeout)
        sock.sendall(req)
        head = _recv_exact(sock, 8)
        if len(head) < 8:
            return ("dead", "对端没回 X11 握手（可能是别的服务占了这个端口）")
        status = head[0]
        extra = struct.unpack("<H", head[6:8])[0]
        reason = ""
        if extra:
            raw = _recv_exact(sock, min(extra, 512))
            reason = raw.decode("latin-1", "replace").strip("\x00").strip()
        if status == SETUP_OK:
            return ("ok", "X 服务器就绪（无访问控制）")
        if status == SETUP_AUTHENTICATE:
            return ("auth", reason or "需要 X11 鉴权（cookie）")
        return ("auth", reason or "需要 X11 鉴权（cookie）")
    except OSError as e:
        return ("dead", f"{host}:{port} 连不上（{e.__class__.__name__}: {e}）")
    finally:
        if sock is not None:
            try:
                sock.close()
            except OSError:
                pass


def _recv_exact(sock, n):
    buf = b""
    while len(buf) < n:
        chunk = sock.recv(n - len(buf))
        if not chunk:
            break
        buf += chunk
    return buf


def candidate_displays():
    """按优先级给出候选 display：环境变量 → 6000~6003 逐个扫。

    Windows 上的 X server（VcXsrv / Xming / X410）默认监听 127.0.0.1:6000，
    display 号 = 端口 - 6000。只认「真的在监听」的那个，不靠进程名猜。
    """
    out = []
    env = os.environ.get("DISPLAY", "")
    host, n = parse_display(env)
    if n >= 0:
        out.append({"host": host, "display": n, "port": 6000 + n,
                    "source": f"环境变量 DISPLAY={env}"})
    for n in range(4):
        cand = {"host": "127.0.0.1", "display": n, "port": 6000 + n,
                "source": f"本机端口 {6000 + n}"}
        if not any(c["port"] == cand["port"] and c["host"] == cand["host"] for c in out):
            out.append(cand)
    return out


def pick_local_display(log=None, quiet=False):
    """挑一个可用的本机 X server，返回 (display dict, 失败说明)。

    失败说明是给现场看的：区分「压根没起 X server」和「起了但要鉴权」。
    `quiet=True` 时不打「找到了」那行（自动探测阶段会连探好几轮，刷屏没意义）。
    """
    say = (lambda _m: None) if quiet else (log or (lambda _m: None))
    auth_needed = []
    for cand in candidate_displays():
        # 6000+n 上没人监听就没必要握手（省掉 10 秒超时）
        state, detail = probe_x_server(cand["host"], cand["port"], timeout=0.8)
        if state == "ok":
            cand["detail"] = detail
            say(f"[OK] 本机 X server: {cand['host']}:{cand['port']}（display :{cand['display']}，{cand['source']}）")
            return cand, ""
        if state == "auth":
            cand["detail"] = detail
            auth_needed.append(cand)
    if auth_needed:
        c = auth_needed[0]
        return None, (
            f"本机 X server 在 {c['host']}:{c['port']} 上活着，但要求 X11 鉴权（{c.get('detail')}）。\n"
            "本程序不做 cookie 替换（Windows 上没有 xauth），需要「无访问控制」方式启动：\n"
            "· VcXsrv：命令行加 -ac（vcxsrv.exe :0 -ac -multiwindow -clipboard）\n"
            "· XLaunch：Extra settings 页勾上「Disable access control」，保存配置后启动\n"
            "· X410：勾选「Allow public clients / Loopback」并关闭访问控制"
        )
    return None, (
        "本机没有正在运行的 X server（6000~6003 都没有可用的 X11 服务）。\n"
        "Windows 版自带 VcXsrv，正常会自动启动；没起来时看这几点：\n"
        "· 包内文件是否完整：files\\xserver\\vcxsrv\\vcxsrv.exe\n"
        "· 6000~6003 是否被别的程序占用（杀软/其它 X server）\n"
        "· 手动验证：vcxsrv.exe :0 -ac -multiwindow -clipboard"
    )


# ──────────────────────────────────────────────────────────────
# 内置 X server（Windows）：用户不用自己下载安装任何东西
# ──────────────────────────────────────────────────────────────
#: 我们亲手拉起来的 X server 进程（退出时收掉，别在别人机器上留后台）
_xproc = None
_xproc_lock = threading.Lock()


def bundled_xserver_exe():
    """包内自带的 VcXsrv 可执行文件路径（找不到返回 ""）。

    随包分发（`files/xserver/vcxsrv/`），免安装、不需要管理员权限。
    兼容三种布局：PyInstaller onedir（`_internal/`）、onefile（`_MEIPASS`）、源码运行。
    """
    exe_dir = os.path.dirname(os.path.abspath(sys.executable))
    here = os.path.dirname(os.path.abspath(__file__))
    cands = []
    meipass = getattr(sys, "_MEIPASS", "")
    if meipass:
        cands.append(os.path.join(meipass, "files", "xserver", "vcxsrv", "vcxsrv.exe"))
    # 与 PlotJuggler 走同一套资源目录解析（开发期会回退到并排的 master 仓库）
    try:
        from core.app_paths import files_dir as _files_dir

        cands.append(os.path.join(_files_dir("xserver", "vcxsrv", "vcxsrv.exe")))
    except Exception:  # noqa: BLE001
        pass
    cands.append(os.path.join(os.path.dirname(here), "files", "xserver", "vcxsrv", "vcxsrv.exe"))
    cands.append(os.path.join(exe_dir, "files", "xserver", "vcxsrv", "vcxsrv.exe"))
    cands.append(os.path.join(exe_dir, "_internal", "files", "xserver", "vcxsrv", "vcxsrv.exe"))
    for c in cands:
        if c and os.path.isfile(c):
            return c
    return ""


def _port_free(host, port):
    s = socket.socket()
    try:
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        s.bind((host, port))
        return True
    except OSError:
        return False
    finally:
        try:
            s.close()
        except OSError:
            pass


def _free_display_number(limit=6):
    """找一个 6000+n 没人占的 display 号（本机已有别的 X server 时让开它）。"""
    for n in range(limit):
        if _port_free("127.0.0.1", 6000 + n):
            return n
    return -1


def _spawn_xserver(exe, display_no, say, extra_args=()):
    """拉起内置 VcXsrv：`-ac` 必须给（Windows 没有 xauth，不做 cookie 替换）。

    返回 (ok, detail)。`-multiwindow` 让远端窗口以普通 Windows 窗口出现，
    `-clipboard` 打通剪贴板，都不影响 X11 协议本身。

    `extra_args` 用来追加 XKB 相关参数（`-xkblayout us -xkbmodel pc105`），
    见 `ensure_x_server()` 里的键盘映射自检。
    """
    global _xproc
    # `-noreset`：默认行为是「最后一个客户端断开就复位服务器」，复位期间连进来的
    # 客户端会拿到不完整的 XKB 描述（远端 Qt 直接 abort）。X11 转发场景下客户端
    # 本来就是来一个走一个，必须关掉复位。
    args = [exe, f":{display_no}", "-ac", "-multiwindow", "-clipboard", "-noreset"]
    args.extend(list(extra_args or ()))
    say(f"[INFO] 启动内置 X server: {' '.join(args)}")
    try:
        _xproc = subprocess.Popen(
            args, cwd=os.path.dirname(exe),
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            close_fds=True,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0) if IS_WINDOWS else 0,
        )
    except OSError as e:
        return False, f"内置 X server 启动失败（{e}）。文件位置: {exe}"
    return True, ""


def bundled_xkbcomp_exe():
    """包内自带的 `xkbcomp.exe`（与 vcxsrv.exe 同目录），找不到返回 ""。"""
    exe = bundled_xserver_exe()
    if not exe:
        return ""
    p = os.path.join(os.path.dirname(exe), "xkbcomp.exe")
    return p if os.path.isfile(p) else ""


#: 反编译出来的 keymap 至少要有这么多字节，才算「四段齐全」。
XKB_PROBE_MIN_BYTES = 20000


def xkb_keymap_ok(host, port, timeout=8.0):
    """确认 X server 的 XKB 描述可被正常读出来：返回 (ok, detail)。

    为什么要有这一步：远端 Qt 的 xcb 插件在建窗口前，会向 X server 要一整套
    XKB 描述（keycodes/types/compat/symbols）并在本地编译成 keymap。这份描述
    不完整时，远端只会甩一句
        qt.qpa.xkeyboard: failed to compile a keymap
        qt.qpa.plugin: Could not load the Qt platform plugin "xcb"
    然后进程直接 abort —— 窗口永远不出现，而且看起来像「X11 转发失败」。

    这里用包内自带的 xkbcomp 把描述反编译一遍：它走的是同一套 XKB 请求，
    能完整反编译出来就说明远端 Qt 也能编译。
    """
    comp = bundled_xkbcomp_exe()
    if not comp:
        return True, "包内没有 xkbcomp.exe，跳过自检"
    display = f"{host}:{int(port) - 6000}.0"
    deadline = time.time() + max(1.0, float(timeout))
    detail = ""
    while True:
        try:
            proc = subprocess.run(
                [comp, "-xkb", display, "-"],
                cwd=os.path.dirname(comp), capture_output=True,
                timeout=max(3.0, deadline - time.time()), check=False,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0) if IS_WINDOWS else 0)
            out = proc.stdout or b""
            if proc.stderr:
                detail = proc.stderr.decode("utf-8", "replace").strip()[:200]
            if len(out) >= XKB_PROBE_MIN_BYTES:
                missing = [k for k in (b"xkb_keycodes", b"xkb_types",
                                       b"xkb_compat", b"xkb_symbols") if k not in out]
                if not missing:
                    return True, f"{len(out) // 1024} KB 四段齐全"
                detail = "缺 " + ",".join(m.decode() for m in missing)
            elif out:
                detail = f"只反编译出 {len(out)} 字节"
        except Exception as e:                      # 超时 / 起不来，都重试到 deadline
            detail = str(e)
        if time.time() >= deadline:
            return False, detail or "xkbcomp 没有任何输出"
        time.sleep(0.4)


def ensure_x_server(log=None, wait_sec=15.0, force_new=False, kb_layout=None):
    """确保本机有一个**可直接透传**的 X server，返回 (display dict, 失败说明)。

    顺序：已有可用的（环境变量 / 6000~6003）→ 直接复用；
          没有且是 Windows → 拉起**包内自带**的 VcXsrv（用户无需安装任何东西）；
          Linux → 不自作主张起 X server（现场通常已有 DISPLAY 或 X 转发链）。

    ⚠️ 只复用「无访问控制」的 X server。若 6000 上那个要求鉴权（别人装的 VcXsrv
    没加 -ac），不覆盖它 —— 换一个空闲 display 号起我们自己的。

    ⚠️ 起来之后还要过一道 **XKB 自检**（见 `xkb_keymap_ok()`）：VcXsrv 按 Windows
    输入法语言自动选 XKB 布局，布局不对/描述不全时远端 Qt 会 abort。自检不过就
    自动换 `-xkblayout us -xkbmodel pc105` 重开一次 —— 现场只需要一次点击。
    """
    say = log or (lambda _m: None)
    why = ""
    if not force_new:
        disp, why = pick_local_display(say, quiet=True)
        if disp:
            ok, detail = xkb_keymap_ok(disp["host"], disp["port"], timeout=2.5)
            if ok:
                say(f"[OK] 本机 X server: {disp['host']}:{disp['port']}"
                    f"（display :{disp['display']}，{disp['source']}；XKB {detail}）")
            else:
                # 别人装的 X server 不动它，只把风险说清楚（能连上就该让它用）
                say(f"[OK] 本机 X server: {disp['host']}:{disp['port']}"
                    f"（display :{disp['display']}，{disp['source']}）")
                say(f"[WARN] 该 X server 的键盘映射自检未通过（{detail}）；"
                    f"若远端报「failed to compile a keymap」，关掉它让本程序用内置 VcXsrv 重试")
            return disp, ""

    if not IS_WINDOWS:
        # Linux：不自作主张起 X server（现场用的是 DISPLAY 或 ssh -Y 那条链）
        return None, why

    exe = bundled_xserver_exe()
    if not exe:
        return None, why + "\n（包内未找到 files\\xserver\\vcxsrv\\vcxsrv.exe，无法自动启动）"

    with _xproc_lock:
        # 第一轮用默认布局（跟随 Windows 输入法），不行就换 us 再试一轮
        layouts = [kb_layout] if kb_layout else [None, "us"]
        last_detail = ""
        for idx, layout in enumerate(layouts):
            if idx:
                stop_x_server()
            n = _free_display_number()
            if n < 0:
                return None, "6000~6005 端口全被占用，无法启动内置 X server。\n" + (why or "")
            extra = ["-xkblayout", layout, "-xkbmodel", "pc105"] if layout else []
            ok, detail = _spawn_xserver(exe, n, say, extra)
            if not ok:
                return None, detail
            port = 6000 + n
            deadline = time.time() + max(3.0, float(wait_sec))
            ready = False
            info = ""
            while time.time() < deadline:
                state, info = probe_x_server("127.0.0.1", port, timeout=0.6)
                if state == "ok":
                    ready = True
                    break
                if state == "auth":
                    return None, f"内置 X server 起来了但仍要求鉴权（{info}），请把 files/xserver 换回原版"
                if _xproc.poll() is not None:
                    return None, (f"内置 X server 启动后就退出了（退出码 {_xproc.returncode}）。\n"
                                  f"文件: {exe}\n先手动跑一次看报错：{exe} :{n} -ac -multiwindow")
                time.sleep(0.4)
            if not ready:
                return None, f"内置 X server 启动超时（{wait_sec:.0f}s 内 {port} 端口没就绪）"

            # TCP 通了不等于能画窗口：远端 Qt 还要 XKB 描述
            ok_xkb, detail_xkb = xkb_keymap_ok("127.0.0.1", port, timeout=6.0)
            if ok_xkb:
                cand = {"host": "127.0.0.1", "display": n, "port": port,
                        "source": "内置 VcXsrv（自动启动）", "detail": info}
                say(f"[OK] 本机 X server 已就绪: 127.0.0.1:{port}"
                    f"（display :{n}，内置 VcXsrv 自动启动，无需手动安装）")
                say(f"[OK] XKB 自检通过: {detail_xkb}"
                    + ("" if layout else f"（布局跟随系统）")
                    + (f"（布局 {layout}）" if layout else ""))
                return cand, ""
            last_detail = detail_xkb
            more = "，改用 us 布局重开一次" if idx + 1 < len(layouts) else ""
            say(f"[WARN] 内置 X server 的键盘映射不可用（{detail_xkb}）{more}")
        return None, ("内置 X server 的键盘映射始终不可用（" + last_detail + "）。\n"
                      "远端 Qt 会报 failed to compile a keymap 然后退出；"
                      "请把这句话连同 X11 启动日志一起反馈。")


def stop_x_server():
    """收掉我们自己拉起的 X server（用户自己起的那个不动）。"""
    global _xproc
    p = _xproc
    _xproc = None
    if p is None:
        return False
    try:
        if p.poll() is None:
            p.terminate()
            try:
                p.wait(timeout=3)
            except Exception:
                p.kill()
            return True
    except Exception:
        pass
    return False



# ──────────────────────────────────────────────────────────────
# 远端 GUI 会话（paramiko X11 转发）
# ──────────────────────────────────────────────────────────────
class X11ForwardSession:
    """一次「远端 GUI + X11 转发」的会话。

    对外只暴露 `poll()` / `pid` / `close()` —— 与 `subprocess.Popen` 同形，
    这样 main_window 里的观察线程（判「8 秒还在跑就是起来了」）两种实现共用。
    """

    def __init__(self, chan, log_path, transport=None):
        self._chan = chan
        self._transport = transport
        self._lock = threading.Lock()
        self._exit = None
        self.pid = -1
        self.log_path = log_path
        self.kind = "paramiko-x11"
        self.connections = 0        # 已转发的 X11 连接数（诊断用）

    # —— 与 Popen 同形 ——
    def poll(self):
        if self._exit is not None:
            return self._exit
        chan = self._chan
        if chan is None:
            self._exit = 0
            return 0
        try:
            if chan.closed or chan.eof_received:
                rc = None
                try:
                    if chan.exit_status_ready():
                        rc = chan.recv_exit_status()
                except Exception:
                    rc = None
                # paramiko 拿不到 exit-status 时返回 -1；对 GUI 来说那是「窗口关了」，
                # 不是「异常退出」，别让日志打出吓人的负退出码。
                self._exit = 0 if (rc is None or rc < 0) else int(rc)
                return self._exit
        except Exception:
            self._exit = 255
            return self._exit
        return None

    def alive(self):
        return self.poll() is None

    def close(self):
        chan = self._chan
        self._chan = None
        try:
            if chan is not None:
                chan.close()
        except Exception:
            pass


def start_remote_gui(ssh_client, remote_cmd, display, log_path,
                     on_log=None, open_timeout=15.0):
    """在已认证的 SSH 会话上开一个 X11 转发会话并执行 `remote_cmd`。

    :param ssh_client: `SshSftpClient` 实例（内部持有 paramiko.SSHClient）
    :param remote_cmd: 远端命令（**前台 exec**，不能加 `&`：会话一结束 X11 通道就没了）
    :param display:   `pick_local_display()` 的返回值
    :param log_path:  远端 stdout/stderr 落到这个文件（观察线程要读尾部）
    :param on_log:    诊断信息回调（页面日志）
    :return: `X11ForwardSession`
    """
    say = on_log or (lambda _m: None)
    inner = getattr(ssh_client, "ssh", None)
    if inner is None:
        raise RuntimeError("SSH 会话不存在（请先连接）")
    transport = inner.get_transport()
    if transport is None or not transport.is_active():
        raise RuntimeError("SSH 传输层已失效（请重新连接）")

    xhost, xport = display["host"], display["port"]
    log_fp = open(log_path, "ab")
    try:
        chan = transport.open_session(timeout=open_timeout)
        session = X11ForwardSession(chan, log_path, transport)

        def on_x11(channel, src_addr):
            """远端每弹一个 X11 连接就来一次（Qt 基本只有一个）。"""
            session.connections += 1
            say(f"[INFO] 远端 X11 连接 #{session.connections} 来自 {src_addr[0]}:{src_addr[1]}，"
                f"转发到 {xhost}:{xport}")
            threading.Thread(
                target=_pump_x11, args=(channel, xhost, xport, session, say),
                daemon=True, name="x11-pump").start()

        # 1) 申请 X11 转发（sshd 会把 DISPLAY 设成 localhost:10.0 之类）
        try:
            chan.request_x11(handler=on_x11)
        except Exception as e:
            raise RuntimeError(
                "远端 sshd 拒绝了 X11 转发请求（检查 /etc/ssh/sshd_config 是否有 "
                f"`X11Forwarding yes`，并确认远端装了 xauth）：{e}")

        # 2) 前台执行（不加 &，见模块说明）
        chan.exec_command(remote_cmd)

        # 3) 远端输出落日志（观察线程要按特征给建议）
        threading.Thread(target=_drain, args=(chan, log_fp), daemon=True,
                         name="x11-log").start()
        return session
    except Exception:
        try:
            log_fp.close()
        except Exception:
            pass
        raise


def _drain(chan, fp):
    """把远端 stdout/stderr 抄进日志文件（GUI 的日志就是它的 stderr）。"""
    try:
        while True:
            got = False
            for reader in (chan.recv, chan.recv_stderr):
                try:
                    data = reader(8192)
                except Exception:
                    data = b""
                if data:
                    got = True
                    try:
                        fp.write(data)
                        fp.flush()
                    except Exception:
                        pass
            if not got:
                if chan.closed or chan.eof_received:
                    break
                time.sleep(0.15)
    finally:
        try:
            fp.close()
        except Exception:
            pass


def _pump_x11(chan, xhost, xport, session, say):
    """一条 X11 连接：远端通道 ⇄ 本机 X server，双向透传。"""
    sock = None
    err = None
    try:
        sock = socket.create_connection((xhost, xport), timeout=8)
        sock.settimeout(None)

        def chan_to_sock():
            try:
                while True:
                    data = chan.recv(65536)
                    if not data:
                        break
                    sock.sendall(data)
            except Exception:
                pass
            finally:
                try:
                    sock.shutdown(socket.SHUT_WR)
                except OSError:
                    pass

        threading.Thread(target=chan_to_sock, daemon=True, name="x11-c2s").start()
        while True:
            data = sock.recv(65536)
            if not data:
                break
            chan.sendall(data)
    except Exception as e:
        err = e
    finally:
        try:
            if sock is not None:
                sock.close()
        except OSError:
            pass
        try:
            chan.close()
        except Exception:
            pass

    # 远端 GUI 退出时，X server 端常会发 RST → WinError 10054 / Linux ECONNRESET。
    # 当进程已经正常退出时，这不是错误，不报 WARN 以免误导用户。
    if err is not None and session.alive():
        say(f"[WARN] X11 转发出错（{xhost}:{xport}）：{err}")
        say("[INFO] 若报「Authorization required」：X server 需以 -ac（无访问控制）启动")


def platform_note():
    """给页面日志的一句「本机 X 环境」描述。"""
    if IS_WINDOWS:
        return "Windows 版：X11 转发走 paramiko（复用已认证会话，不需要口令/sshpass）"
    return "Linux 版：X11 转发走 paramiko（会话内，不经 sshpass）"
