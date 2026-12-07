import os
import stat
import shlex
import time
import threading
import paramiko

try:
    from core.error_log import log_swallowed
except Exception:
    def log_swallowed(context=""):
        pass

try:
    from core.ssh_audit import SshAuditor
except Exception:  # noqa: BLE001  打包缺文件时降级为「不审计」，不影响连接
    class SshAuditor:  # type: ignore[no-redef]
        def __init__(self, role: str = ""):
            self.role = role

        def record(self, *a, **k):
            return None

        def note(self, *a, **k):
            return None


class InteractiveShellSession:
    def __init__(self, channel, on_output=None, on_exit=None):
        self._channel = channel
        self._on_output = on_output
        self._on_exit = on_exit
        self._stdout_chunks = []
        self._stderr_chunks = []
        self._pending = ""
        self._closed = threading.Event()
        self._reader = threading.Thread(target=self._pump_output, daemon=True)
        self._reader.start()

    def _emit_text(self, text: str):
        if not text:
            return
        self._pending += text.replace("\r", "\n")
        while "\n" in self._pending:
            line, self._pending = self._pending.split("\n", 1)
            if self._on_output:
                self._on_output(line)

    def _pump_output(self):
        exit_code = None
        try:
            while not self._closed.is_set():
                while self._channel.recv_ready():
                    data = self._channel.recv(4096)
                    if not data:
                        break
                    text = data.decode("utf-8", errors="ignore")
                    self._stdout_chunks.append(text)
                    self._emit_text(text)
                while self._channel.recv_stderr_ready():
                    data = self._channel.recv_stderr(4096)
                    if not data:
                        break
                    text = data.decode("utf-8", errors="ignore")
                    self._stderr_chunks.append(text)
                    self._emit_text(text)
                if self._channel.exit_status_ready() and not self._channel.recv_ready() and not self._channel.recv_stderr_ready():
                    exit_code = self._channel.recv_exit_status()
                    break
                time.sleep(0.05)
        finally:
            if self._pending and self._on_output:
                self._on_output(self._pending)
                self._pending = ""
            self._closed.set()
            if self._on_exit:
                self._on_exit(
                    "".join(self._stdout_chunks),
                    "".join(self._stderr_chunks),
                    exit_code,
                )

    def send(self, text: str = "", add_newline: bool = True):
        if self._closed.is_set() or self._channel.closed:
            raise RuntimeError("交互会话已关闭")
        payload = "" if text is None else str(text)
        if add_newline and not payload.endswith("\n"):
            payload += "\n"
        self._channel.send(payload)

    def interrupt(self):
        if self._closed.is_set() or self._channel.closed:
            return
        self._channel.send("\x03")

    def close(self):
        self._closed.set()
        try:
            self._channel.close()
        except Exception:
            log_swallowed("ssh/sftp_client.py:82 InteractiveShellSession.close")

    def is_active(self) -> bool:
        return (not self._closed.is_set()) and (not self._channel.closed)


class SshSftpClient:
    def __init__(self):
        self.ssh = None
        self.sftp = None
        self._username = ""
        # 连接方式：False=本机直连；True=经跳板机（大脑）转发
        # 供界面状态与后续排障判断使用（参考 zj_humanoid_qt-test_version_1.0 的写法）
        self.via_jump = False
        self.jump_host = ""
        # ⚠️ **真实连接目标**必须记在这里（第 71 章）：
        # `transport.getpeername()` 拿到的是**底层 socket 的对端**——经大脑跳转时底层 socket 是
        # direct-tcpip 通道，getpeername 返回的是**大脑**的地址，不是小脑。
        # 谁要拿 host/port 去另开一路连接（sshpass、scp、X11 转发）都必须读这两个字段，
        # 否则会「用大脑的地址 + 小脑的账号密码」去认证 → Permission denied。
        self.host = ""
        self.port = 22
        # ⚠️ **通过认证的那个口令**（第 72 章）：只留在内存里，不落盘、不进日志。
        #    为什么必须记：`sshpass` / `sudo -S` 这些「另开一路」的操作只能拿到明文口令，
        #    而主界面的 `_small_pwd` 会被「一键重连 / 就地自愈」用连接档案覆盖，
        #    档案里可能是空串或占位空格 → 明明会话还活着，却提示「没拿到密码」。
        #    会话自己记的这一份是**刚刚真正通过认证**的，最可信。
        self.password = ""

        # 全量日志审计（旧版 `_run_bash` 的口径）：远端命令与返回都汇入日志总线。
        # role 决定「全量日志」页的来源分色 —— 必须是「大脑」/「小脑」。
        self.role = ""
        self._audit = SshAuditor("")
        # 输出审计开关：页面已经在逐行显示同一份输出时，调用方用
        # `core.ssh_audit.mute(client)` 临时关掉，避免全量日志里出现两份。
        self.audit_output = True

    # ---------------- 审计 ----------------
    def set_role(self, role: str):
        """标记这条连接是大脑还是小脑（登录页建立连接后调用）。"""
        self.role = str(role or "")
        self._audit.role = self.role
        return self

    @property
    def user_home(self) -> str:
        """Return the home directory path for the connected user."""
        return f"/home/{self._username}" if self._username else ""

    def check_connection(self, timeout: float = 3.0) -> bool:
        """Active health check: verify the SSH link with a real round-trip.

        为什么不能只看 `transport.is_active()`：paramiko 的 is_active() 只表示
        「本地 transport 线程还在跑」。对端断电 / 拔网线 / 关机时，这条 TCP 连接
        在本地看起来仍然完好——is_active() 会继续返回 True 直到 transport 线程
        自己死掉，而这一步要等 TCP 超时或 keepalive 失败，现场实测可达数分钟。
        结果就是顶栏出现「ROSBridge 已红、SSH(大脑)/SSH(小脑) 还是绿的」。

        探活方式：向对端**开一条会话通道**再立刻关掉。channel-open 是要等服务端
        确认的真实往返，对端不在就会在 timeout 内抛异常；而且 open_channel 内部
        是「0.1s 轮询 + 截止时间」实现，**有界**。

        ⚠️ 特意不用 `chan.exec_command(...)` + `recv_exit_status()`：
        paramiko 这两步内部是 `event.wait()` / `status_event.wait()`（无超时），
        对端假死时会**永远挂住**，把探活线程和「探活进行中」标志一起卡死，
        反而让监控静默停摆。
        """
        if self.ssh is None:
            return False
        try:
            transport = self.ssh.get_transport()
        except Exception:
            return False
        if transport is None or not transport.is_active():
            return False
        chan = None
        try:
            chan = transport.open_session(timeout=max(0.5, float(timeout)))
            return True
        except Exception:
            return False
        finally:
            if chan is not None:
                try:
                    chan.close()
                except Exception:
                    log_swallowed("ssh/sftp_client.py:check_connection close")

    def connect(self, host: str, port: int, username: str, password: str):
        self._username = username
        self.via_jump = False
        self.jump_host = ""
        self.host = str(host or "")
        self.password = password or ""
        try:
            self.port = int(port or 22)
        except (TypeError, ValueError):
            self.port = 22
        self.ssh = paramiko.SSHClient()
        self.ssh.set_missing_host_key_policy(paramiko.AutoAddPolicy())
        self.ssh.connect(
            hostname=host,
            port=port,
            username=username,
            password=password,
            timeout=15,
            allow_agent=False,
            look_for_keys=False,
        )
        transport = self.ssh.get_transport()
        if transport:
            transport.set_keepalive(30)  # Enable SSH-level keepalive every 30s
        self.sftp = self.ssh.open_sftp()

    def connect_via_jump(self, jump_client: "SshSftpClient", host: str, port: int, username: str, password: str):
        """经跳板机（大脑）建立到目标机（小脑）的 SSH + SFTP。

        现场拓扑里操作电脑常常只能直达大脑，小脑（默认 192.168.217.66）位于
        机器人内部网络。这里用 paramiko 的 `direct-tcpip` 通道，让大脑把本机
        到小脑 22 端口的 TCP 连接转发出去，再在该通道上完成到小脑的 SSH 握手。
        握手成功后 `self.ssh` / `self.sftp` 与直连完全同构，
        后续所有以小脑为目标的操作（文件传输、脚本、服务操作）都无需改动。
        """
        self._username = username
        self.via_jump = False
        self.jump_host = ""
        # 目标（小脑）的真实地址：不是 transport.getpeername()（那会是**大脑**的地址）
        self.host = str(host or "")
        self.password = password or ""
        try:
            self.port = int(port or 22)
        except (TypeError, ValueError):
            self.port = 22
        if not jump_client or not jump_client.ssh:
            raise RuntimeError("跳板机（大脑）SSH 未连接，无法跳转")
        jump_transport = jump_client.ssh.get_transport()
        if not jump_transport or not jump_transport.is_active():
            raise RuntimeError("跳板机（大脑）连接不可用，无法跳转")
        try:
            _peer = jump_transport.getpeername()
            self.jump_host = _peer[0] if _peer else ""
        except Exception:
            self.jump_host = ""

        # 在大脑这条传输上开 direct-tcpip 通道：目标即小脑的 (host, port)
        try:
            channel = jump_transport.open_channel(
                "direct-tcpip", (host, int(port)), ("127.0.0.1", 0))
        except Exception as e:
            raise RuntimeError(
                f"经大脑({self.jump_host or '?'})转发到 {host}:{port} 失败：{e}"
                "（请确认大脑 sshd 未禁用 TCP 转发 AllowTcpForwarding）")

        self.ssh = paramiko.SSHClient()
        self.ssh.set_missing_host_key_policy(paramiko.AutoAddPolicy())
        try:
            self.ssh.connect(
                hostname=host,
                port=int(port),
                username=username,
                password=password,
                timeout=8,
                sock=channel,
                allow_agent=False,
                look_for_keys=False,
            )
        except Exception as e:
            # 通道已开但握手失败：关掉通道/客户端，避免半连接状态
            try:
                self.ssh.close()
            except Exception:
                pass
            try:
                channel.close()
            except Exception:
                pass
            self.ssh = None
            raise RuntimeError(
                f"已建立到大脑的转发通道，但 {host}:{port} 的 SSH 握手失败：{e}"
                "（请确认小脑地址/端口/账号口令，以及小脑 sshd 确实在监听）")
        self.via_jump = True
        transport = self.ssh.get_transport()
        if transport:
            transport.set_keepalive(30)  # Enable SSH-level keepalive every 30s
        self.sftp = self.ssh.open_sftp()

    def close(self):
        if self.sftp:
            self.sftp.close()
            self.sftp = None
        if self.ssh:
            self.ssh.close()
            self.ssh = None

    def run(self, cmd: str):
        if not self.ssh:
            raise RuntimeError("SSH 未连接")
        try:
            _, stdout, stderr = self.ssh.exec_command(cmd)
            out = stdout.read().decode("utf-8", errors="ignore")
            err = stderr.read().decode("utf-8", errors="ignore")
        except Exception as e:
            self._audit.record(cmd, exc=e)
            raise
        self._audit.record(cmd, out, err,
                           with_output=getattr(self, "audit_output", True))
        return out, err

    def run_interactive(self, cmd: str, timeout: int = 120):
        """Execute an interactive command with timeout."""
        try:
            return self._run_interactive(cmd, timeout)
        except Exception as e:
            self._audit.record(cmd, exc=e)
            raise

    def _run_interactive(self, cmd: str, timeout: int = 120):
        if not self.ssh:
            raise RuntimeError("SSH 未连接")
        if self._username:
            cmd = cmd.replace("$HOME", self.user_home)
            cmd = cmd.replace("~/", self.user_home + "/")
            shell_cmd = f"HOME={self.user_home} bash -c {shlex.quote(cmd)}"
        else:
            shell_cmd = f"bash -c {shlex.quote(cmd)}"
        _, stdout, stderr = self.ssh.exec_command(shell_cmd, get_pty=True)
        channel = stdout.channel
        stdout_chunks = []
        stderr_chunks = []
        start = time.time()

        while True:
            elapsed = time.time() - start
            if elapsed >= timeout:
                channel.close()
                raise TimeoutError(f"Command timed out after {timeout}s: {cmd[:80]}")
            while channel.recv_ready():
                data = channel.recv(4096)
                if not data:
                    break
                stdout_chunks.append(data.decode("utf-8", errors="ignore"))
            while channel.recv_stderr_ready():
                data = channel.recv_stderr(4096)
                if not data:
                    break
                stderr_chunks.append(data.decode("utf-8", errors="ignore"))
            if channel.exit_status_ready() and not channel.recv_ready() and not channel.recv_stderr_ready():
                break
            time.sleep(0.05)

        # Drain remaining output
        while channel.recv_ready():
            data = channel.recv(4096)
            if data:
                stdout_chunks.append(data.decode("utf-8", errors="ignore"))
        while channel.recv_stderr_ready():
            data = channel.recv_stderr(4096)
            if data:
                stderr_chunks.append(data.decode("utf-8", errors="ignore"))

        try:
            exit_code = channel.recv_exit_status()
        except Exception:
            exit_code = -1

        self._audit.record(cmd, "".join(stdout_chunks), "".join(stderr_chunks),
                           rc=exit_code,
                           with_output=getattr(self, "audit_output", True))
        return "".join(stdout_chunks), "".join(stderr_chunks), exit_code

    def run_with_x11(self, cmd: str, timeout: int = 300):
        """执行命令并启用 X11 Forwarding（需要本地有 X Server）"""
        try:
            return self._run_with_x11(cmd, timeout)
        except Exception as e:
            self._audit.record(cmd, exc=e)
            raise

    def _run_with_x11(self, cmd: str, timeout: int = 300):
        if not self.ssh:
            raise RuntimeError("SSH 未连接")
        transport = self.ssh.get_transport()
        if not transport or not transport.is_active():
            raise RuntimeError("SSH 连接不可用")

        channel = transport.open_session()
        channel.setblocking(0)
        channel.request_x11(single_connection=True)
        channel.get_pty()
        if self._username:
            cmd = cmd.replace("$HOME", self.user_home)
            cmd = cmd.replace("~/", self.user_home + "/")
            shell_cmd = f"HOME={self.user_home} bash -lc {shlex.quote(cmd)}"
        else:
            shell_cmd = f"bash -lc {shlex.quote(cmd)}"
        channel.exec_command(shell_cmd)

        stdout_chunks = []
        stderr_chunks = []
        start_time = time.time()

        while time.time() - start_time < timeout:
            try:
                # 处理 X11 转发请求
                if channel.eof_received:
                    break

                while channel.recv_ready():
                    data = channel.recv(4096)
                    if not data:
                        break
                    stdout_chunks.append(data.decode("utf-8", errors="ignore"))

                while channel.recv_stderr_ready():
                    data = channel.recv_stderr(4096)
                    if not data:
                        break
                    stderr_chunks.append(data.decode("utf-8", errors="ignore"))

                if channel.exit_status_ready():
                    break

                time.sleep(0.1)
            except Exception:
                break

        exit_code = channel.recv_exit_status()
        self._audit.record(cmd, "".join(stdout_chunks), "".join(stderr_chunks),
                           rc=exit_code, tag="X11 转发")
        return "".join(stdout_chunks), "".join(stderr_chunks), exit_code

    def run_interactive_stream(self, cmd: str, on_output=None, timeout: int = 120, stop_event=None):
        try:
            out, err = self._run_interactive_stream(cmd, on_output, timeout, stop_event)
        except Exception as e:
            self._audit.record(cmd, exc=e, tag="流式")
            raise
        self._audit.record(cmd, out, err, tag="流式", with_output=False)
        return out, err

    def _run_interactive_stream(self, cmd: str, on_output=None, timeout: int = 120, stop_event=None):
        """Execute a command via SSH with real-time output streaming.

        Parameters
        ----------
        cmd : str
            The command to execute.
        on_output : callable | None
            Callback(line: str) for each output line.
        timeout : int
            Maximum seconds to wait. Raises TimeoutError if exceeded.
        stop_event : threading.Event | None
            If set, abort execution early.
        """
        if not self.ssh:
            raise RuntimeError("SSH 未连接")
        if self._username:
            cmd = cmd.replace("$HOME", self.user_home)
            cmd = cmd.replace("~/", self.user_home + "/")
            shell_cmd = f"HOME={self.user_home} bash -c {shlex.quote(cmd)}"
        else:
            shell_cmd = f"bash -c {shlex.quote(cmd)}"
        _, stdout, stderr = self.ssh.exec_command(shell_cmd, get_pty=True)
        channel = stdout.channel
        stdout_chunks = []
        stderr_chunks = []
        pending = ""
        start = time.time()

        def _push_text(text: str):
            nonlocal pending
            if not text:
                return
            pending += text.replace("\r", "\n")
            while "\n" in pending:
                line, pending = pending.split("\n", 1)
                if on_output:
                    on_output(line)

        while True:
            # Check stop_event
            if stop_event and stop_event.is_set():
                if on_output:
                    on_output("⏹️ 执行已取消")
                channel.close()
                break
            # Check timeout
            elapsed = time.time() - start
            if elapsed >= timeout:
                if on_output:
                    on_output(f"⏱️ 执行超时 ({timeout}s)，已自动终止")
                channel.close()
                raise TimeoutError(f"Command timed out after {timeout}s: {cmd[:80]}")
            # Poll
            while channel.recv_ready():
                data = channel.recv(4096)
                if not data:
                    break
                text = data.decode("utf-8", errors="ignore")
                stdout_chunks.append(text)
                _push_text(text)
            while channel.recv_stderr_ready():
                data = channel.recv_stderr(4096)
                if not data:
                    break
                text = data.decode("utf-8", errors="ignore")
                stderr_chunks.append(text)
                _push_text(text)
            if channel.exit_status_ready() and not channel.recv_ready() and not channel.recv_stderr_ready():
                break
            time.sleep(0.05)

        if pending and on_output:
            on_output(pending)

        return "".join(stdout_chunks), "".join(stderr_chunks)

    def start_interactive_session(self, cmd: str, on_output=None, on_exit=None):
        if not self.ssh:
            raise RuntimeError("SSH 未连接")
        if self._username:
            cmd = cmd.replace("$HOME", self.user_home)
            cmd = cmd.replace("~/", self.user_home + "/")
            shell_cmd = f"HOME={self.user_home} bash -ic {shlex.quote(cmd)}"
        else:
            shell_cmd = f"bash -ic {shlex.quote(cmd)}"
        transport = self.ssh.get_transport()
        if not transport or not transport.is_active():
            raise RuntimeError("SSH 连接不可用")
        channel = transport.open_session()
        channel.get_pty()
        channel.exec_command(shell_cmd)
        return InteractiveShellSession(channel, on_output=on_output, on_exit=on_exit)

    def upload(self, local_path: str, remote_path: str):
        if not self.sftp:
            raise RuntimeError("SFTP 未连接")
        self.sftp.put(local_path, remote_path)

    def download(self, remote_path: str, local_path: str):
        if not self.sftp:
            raise RuntimeError("SFTP 未连接")
        parent = os.path.dirname(local_path)
        if parent:
            os.makedirs(parent, exist_ok=True)
        self.sftp.get(remote_path, local_path)

    # ── 传输进度 / 远端元信息 / 原子替换 支撑 ──────────────────────────
    def upload_file_progress(self, local_path: str, remote_path: str, on_progress=None):
        """Upload one file with a byte-level progress callback.

        on_progress(transferred_bytes, total_bytes)
        """
        if not self.sftp:
            raise RuntimeError("SFTP 未连接")
        if on_progress:
            self.sftp.put(local_path, remote_path,
                          callback=lambda done, total: on_progress(done, total))
        else:
            self.sftp.put(local_path, remote_path)

    def download_file_progress(self, remote_path: str, local_path: str, on_progress=None):
        """Download one file with a byte-level progress callback.

        on_progress(transferred_bytes, total_bytes)
        """
        if not self.sftp:
            raise RuntimeError("SFTP 未连接")
        parent = os.path.dirname(local_path)
        if parent:
            os.makedirs(parent, exist_ok=True)
        if on_progress:
            self.sftp.get(remote_path, local_path,
                          callback=lambda done, total: on_progress(done, total))
        else:
            self.sftp.get(remote_path, local_path)

    def remote_exists(self, remote_path: str) -> bool:
        """Return True if the remote path exists (file or directory)."""
        if not self.sftp:
            raise RuntimeError("SFTP 未连接")
        try:
            self.sftp.stat(remote_path)
            return True
        except Exception:
            return False

    def remote_stat(self, remote_path: str):
        """Return the SFTPAttributes for a remote path, or None if missing."""
        if not self.sftp:
            raise RuntimeError("SFTP 未连接")
        try:
            return self.sftp.stat(remote_path)
        except Exception:
            return None

    def remote_size(self, remote_path: str) -> int:
        """远端文件字节数；不存在/取不到返回 -1。

        ⚠️ `paramiko.SFTPClient.stat()` 返回的是 **SFTPAttributes 对象**，
        不是 dict：只能 `st.st_size`，写 `st.get("size")` 必定
        `AttributeError: 'SFTPAttributes' object has no attribute 'get'`。
        现场踩过一次：上传判定走 `or {}.get("size", -1)` → 抛异常 → 被外层
        `except` 吞成一句 WARN，于是**用的是小脑上那份旧脚本**照样跑真机。
        统一走这里，别再自己手搓 getattr。
        """
        st = self.remote_stat(remote_path)
        if st is None:
            return -1
        try:
            return int(getattr(st, "st_size", -1))
        except (TypeError, ValueError):
            return -1

    def remote_rename(self, src: str, dst: str, overwrite: bool = True):
        """Rename/move a remote path (same directory rename is atomic).

        ⚠️ SFTP v3 的 SSH_FXP_RENAME 语义**不允许覆盖已存在目标**：
        OpenSSH 的 sftp-server 在目标存在时直接回 SSH_FX_FAILURE，
        paramiko 只会抛 `IOError("Failure")`（连原因都没有）。
        「写临时文件 → 改名覆盖」这种保存方式如果直接用 sftp.rename，
        在目标文件已存在时 100% 失败 —— 所以覆盖场景必须先走
        posix-rename@openssh.com 扩展（paramiko 的 posix_rename），
        服务端不支持该扩展时退化为 remove(dst) + rename（非原子但能完成）。
        """
        if not self.sftp:
            raise RuntimeError("SFTP 未连接")
        if not overwrite:
            self.sftp.rename(src, dst)
            return
        posix_rename = getattr(self.sftp, "posix_rename", None)
        if posix_rename is not None:
            try:
                posix_rename(src, dst)
                return
            except Exception as e:
                log_swallowed(f"ssh/sftp_client.py posix_rename -> {type(e).__name__}: {e}")
        # 回退：先删目标再改名（目标可能不存在，删失败忽略）
        if self.remote_exists(dst):
            try:
                self.sftp.remove(dst)
            except Exception as e:
                log_swallowed(f"ssh/sftp_client.py remote_rename remove dst -> {type(e).__name__}: {e}")
                raise
        self.sftp.rename(src, dst)

    def remote_remove(self, remote_path: str) -> bool:
        """Best-effort remove of a remote file; returns True on success."""
        if not self.sftp:
            raise RuntimeError("SFTP 未连接")
        try:
            self.sftp.remove(remote_path)
            return True
        except Exception:
            log_swallowed("ssh/sftp_client.py remote_remove")
            return False

    def remote_read_bytes(self, remote_path: str) -> bytes:
        """Read a remote file as raw bytes."""
        if not self.sftp:
            raise RuntimeError("SFTP 未连接")
        with self.sftp.open(remote_path, "rb") as fh:
            return fh.read()

    def remote_write_bytes(self, remote_path: str, blob: bytes):
        """Write raw bytes to a remote file."""
        if not self.sftp:
            raise RuntimeError("SFTP 未连接")
        with self.sftp.open(remote_path, "wb") as fh:
            fh.write(blob)

    def remote_copy(self, src: str, dst: str):
        """Copy a remote file server-side via SFTP read/write (small files ok)."""
        blob = self.remote_read_bytes(src)
        self.remote_write_bytes(dst, blob)
        return len(blob)

    def _is_remote_dir(self, remote_path: str) -> bool:
        if not self.sftp:
            raise RuntimeError("SFTP 未连接")
        try:
            mode = self.sftp.stat(remote_path).st_mode
            return stat.S_ISDIR(mode)
        except Exception:
            return False

    def _mkdir_p(self, remote_dir: str):
        if not self.sftp:
            raise RuntimeError("SFTP 未连接")
        remote_dir = remote_dir.replace("\\", "/")
        parts = [p for p in remote_dir.split("/") if p]
        cur = "/" if remote_dir.startswith("/") else ""
        for p in parts:
            cur = f"{cur}/{p}" if cur else p
            try:
                self.sftp.stat(cur)
            except Exception:
                self.sftp.mkdir(cur)

    def upload_dir(self, local_dir: str, remote_dir: str, exclude_dirs=None, on_progress=None,
                   exclude_globs=None, stop_event=None):
        """Upload directory with optional exclusion lists and progress callback.

        Parameters
        ----------
        exclude_dirs : list[str] | None
            Directory names to skip (e.g. ['data', '.venv', '__pycache__', '.git'])
        on_progress : callable | None
            Callback(file_count_done, file_count_total, relative_name, file_size)
            called after each uploaded file.
        exclude_globs : list[str] | None
            File-name globs to skip (e.g. ['*.pyc', '*.log', '.DS_Store'])
        stop_event : threading.Event | None
            If set mid-run, abort with RuntimeError('传输已取消').
        """
        if not self.sftp:
            raise RuntimeError("SFTP 未连接")
        import fnmatch
        exclude_dirs = set(exclude_dirs or [])
        exclude_globs = list(exclude_globs or [])
        local_dir = os.path.abspath(local_dir)

        # 先统计总文件数，便于进度显示
        planned = []
        for root, dirs, files in os.walk(local_dir):
            dirs[:] = [d for d in dirs if d not in exclude_dirs]
            rel_root = os.path.relpath(root, local_dir)
            rel_root = "" if rel_root == "." else rel_root.replace("\\", "/")
            for f in files:
                if any(fnmatch.fnmatch(f, pat) for pat in exclude_globs):
                    continue
                rel_name = f"{rel_root}/{f}" if rel_root else f
                planned.append((root, f, rel_name))
        total_files = len(planned)

        self._mkdir_p(remote_dir)

        uploaded_dir = set()
        done_files = 0
        for root, f, rel_name in planned:
            if stop_event is not None and stop_event.is_set():
                raise RuntimeError("传输已取消")
            rel_root = os.path.dirname(rel_name)
            remote_root = remote_dir.rstrip("/") if not rel_root else f"{remote_dir.rstrip('/')}/{rel_root}"
            if remote_root not in uploaded_dir:
                self._mkdir_p(remote_root)
                uploaded_dir.add(remote_root)

            local_path = os.path.join(root, f)
            remote_path = f"{remote_root}/{f}"
            self.sftp.put(local_path, remote_path)
            done_files += 1
            if on_progress:
                try:
                    file_size = os.path.getsize(local_path)
                    on_progress(done_files, total_files, rel_name, file_size)
                except Exception:
                    log_swallowed("ssh/sftp_client.py upload_dir.on_progress")

    def download_dir(self, remote_dir: str, local_dir: str, on_progress=None, stop_event=None):
        """Download a directory tree.

        on_progress(files_done, files_total, relative_name)
        """
        if not self.sftp:
            raise RuntimeError("SFTP 未连接")
        os.makedirs(local_dir, exist_ok=True)

        # 先遍历统计总文件数
        file_list = []

        def _collect(rdir: str, rel: str):
            for entry in self.sftp.listdir_attr(rdir):
                rpath = f"{rdir.rstrip('/')}/{entry.filename}"
                rrel = f"{rel}/{entry.filename}" if rel else entry.filename
                if stat.S_ISDIR(entry.st_mode):
                    _collect(rpath, rrel)
                else:
                    file_list.append((rpath, rrel))

        _collect(remote_dir, "")
        total_files = len(file_list)
        done_files = 0

        for rpath, rrel in file_list:
            if stop_event is not None and stop_event.is_set():
                raise RuntimeError("传输已取消")
            lpath = os.path.join(local_dir, rrel.replace("/", os.sep))
            parent = os.path.dirname(lpath)
            if parent:
                os.makedirs(parent, exist_ok=True)
            self.sftp.get(rpath, lpath)
            done_files += 1
            if on_progress:
                try:
                    on_progress(done_files, total_files, rrel)
                except Exception:
                    log_swallowed("ssh/sftp_client.py download_dir.on_progress")

    def export_logs(self, remote_log_dir: str, local_dir: str):
        os.makedirs(local_dir, exist_ok=True)
        remote_tar = "/tmp/robot_logs_export.tar.gz"
        self.run(f"tar -czf {remote_tar} -C {remote_log_dir} .")
        local_tar = os.path.join(local_dir, "robot_logs_export.tar.gz")
        self.download(remote_tar, local_tar)
        return local_tar

    # Convenience aliases（兼容 main_window.py 使用的旧 API 命名）
    def upload_file(self, local_path: str, remote_path: str):
        return self.upload(local_path, remote_path)

    def download_file(self, remote_path: str, local_path: str):
        return self.download(remote_path, local_path)

    def execute_command(self, cmd: str):
        return self.run(cmd)