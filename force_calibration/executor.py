"""Calibration execution engine — uses brain SSH for pose/teach and cerebellum SSH for calibration."""

from __future__ import annotations

import os
import shlex
import threading
import time
from datetime import datetime
from typing import Callable, Dict, Optional

from PyQt6.QtCore import QObject, pyqtSignal

try:
    from core.error_log import log_swallowed
except Exception:
    def log_swallowed(context=""):
        pass

from core.host_home import HOME_BRAIN
from force_calibration.models import (
    CALIBRATION_POSE,
    CALIBRATION_MOVEJ_POSE,
    ExecPhase,
    SDK_DIR,
    SDK_DIR_CANDIDATES,
)


class ForceCalibrator(QObject):
    """
    Executes wrist force calibration steps.

    Parameters
    ----------
    ssh_brain : SshSftpClient | None
        Brain (Orin) SSH client for pose adjustment, teach mode, recovery.
    ssh_cerebellum : SshSftpClient | None
        Cerebellum (PICO) SSH client for uploading zip and running calibration.
    password_getters : dict[str, callable] | None
        {"brain": fn, "cerebellum": fn} returning password strings.
    """

    # Signals
    phase_changed = pyqtSignal(str, str)         # (phase_value, label)
    progress = pyqtSignal(str, str)              # (arm_or_component, status)
    output_line = pyqtSignal(str, str)           # (text, type)
    recovered = pyqtSignal()
    completed = pyqtSignal(str, bool, str)       # (phase, success, message)
    install_progress = pyqtSignal(str, int)      # (step_label, percent)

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
        self._stop_flag = threading.Event()
        self._channel = None

        # Resolved remote paths (set during install or explicitly)
        self.remote_home = ""
        self.brain_home = ""
        self.brain_sdk_dir = ""
        self._sdk_dir_checked = False
        self.remote_catkin_dir = ""
        self.remote_calib_dir = ""
        self.remote_data_dir = ""
        self.remote_calib_script = ""

    def resolve_remote_paths(self):
        """Resolve ~ in remote paths to actual home directory."""
        if self.remote_home:
            return
        # Cerebellum (PICO) home
        try:
            out, err = self.ssh_cerebellum.run("echo $HOME")
            self.remote_home = out.strip().split("\n")[-1] if out else ""
            if not self.remote_home:
                self.remote_home = "/home/nav01"
            self.output_line.emit(f"小脑家目录: {self.remote_home}", "info")
        except Exception as e:
            self.output_line.emit(f"[WARN] 无法获取小脑家目录: {e}，使用默认值 /home/nav01", "err")
            self.remote_home = "/home/nav01"

        self.remote_catkin_dir = f"{self.remote_home}/catkin_ws"
        self.remote_calib_dir = f"{self.remote_home}/catkin_ws/src/wrist_force_control"
        self.remote_data_dir = f"{self.remote_home}/catkin_ws/src/wrist_force_control/data/"
        self.remote_calib_script = f"{self.remote_home}/catkin_ws/src/wrist_force_control/run_wrist_force_cali.sh"

        # Brain (Orin) home — needed for SDK_DIR resolution under sudo
        # ⚠️ 大脑(ORIN) 的账号是 naviai，小脑(PICO) 才是 nav01，别拿错兜底值。
        if self.ssh_brain and getattr(self.ssh_brain, "ssh", None):
            try:
                _, stdout, _ = self.ssh_brain.ssh.exec_command("echo $HOME")
                out_text = stdout.read().decode().strip()
                self.brain_home = out_text if out_text else HOME_BRAIN
            except Exception:
                self.brain_home = HOME_BRAIN
        else:
            self.brain_home = HOME_BRAIN

        # Resolve SDK_DIR: replace ~ with brain_home.
        # 注意：这只是「按约定拼出来的默认值」，不保证存在。真实目录由
        # _resolve_brain_sdk_dir() 在大脑上探测后覆盖，不要拿这个值直接下发命令。
        self.brain_sdk_dir = SDK_DIR.replace("~", self.brain_home)
        self.output_line.emit(f"大脑家目录: {self.brain_home}", "info")

    # ------------------------------------------------------------------
    # Step 2: Install to cerebellum
    # ------------------------------------------------------------------

    def install_package(self, zip_path: str, upload_new: bool = True):
        """Upload wrist_force_control.zip to cerebellum, unzip, and build.
        
        Parameters
        ----------
        zip_path : str
            Local path to the zip package.
        upload_new : bool
            If True, upload the local zip to remote.
            If False, skip upload and use the existing remote zip.
        """
        if not self.ssh_cerebellum or not getattr(self.ssh_cerebellum, "sftp", None):
            self.output_line.emit("[ERR] 小脑 SSH 未连接", "err")
            return False

        # Resolve remote paths first
        self.resolve_remote_paths()

        self.output_line.emit("=== Step 2: 安装到小脑 ===", "info")
        self.install_progress.emit("创建 catkin_ws", 5)

        # 1. mkdir ~/catkin_ws/src
        try:
            out, err = self._run_cerebellum(
                f"mkdir -p {self.remote_catkin_dir}/src"
            )
            if err:
                self.output_line.emit(f"[WARN] mkdir stderr: {err.strip()}", "err")
            self.install_progress.emit("创建 catkin_ws", 15)
        except Exception as e:
            self.output_line.emit(f"[ERR] 创建工作空间失败: {e}", "err")
            return False

        # 2. Upload zip (optional)
        remote_zip = f"{self.remote_catkin_dir}/wrist_force_control.zip"
        if upload_new:
            self.output_line.emit("正在上传软件包...", "info")
            self.output_line.emit(f"本地文件: {zip_path}", "info")
            self.output_line.emit(f"远程路径: {remote_zip}", "info")
            self.install_progress.emit("上传软件包", 25)
            try:
                import os
                if not os.path.isfile(zip_path):
                    self.output_line.emit(f"[ERR] 本地文件不存在: {zip_path}", "err")
                    return False
                file_size = os.path.getsize(zip_path)
                self.output_line.emit(f"文件大小: {file_size / (1024*1024):.1f} MB", "info")
                self.ssh_cerebellum.upload(zip_path, remote_zip)
                self.install_progress.emit("上传软件包", 50)
            except Exception as e:
                self.output_line.emit(f"[ERR] 上传失败: {e}", "err")
                self._run_cerebellum("rm -f " + remote_zip)
                return False
        else:
            # Use existing remote zip
            self.output_line.emit("跳过上传，使用远程已有软件包", "info")
            self.output_line.emit(f"远程路径: {remote_zip}", "info")
            try:
                self.ssh_cerebellum.sftp.stat(remote_zip)
                self.output_line.emit("✅ 远程文件验证通过", "done")
            except Exception:
                self.output_line.emit(f"[ERR] 远程文件不存在: {remote_zip}", "err")
                return False
            self.install_progress.emit("上传软件包", 50)

        # 3. Unzip
        self.output_line.emit("正在解压软件包...", "info")
        self.install_progress.emit("解压软件包", 60)
        out, err = self._run_cerebellum(
            f"cd {self.remote_home}/catkin_ws/src && unzip -o {self.remote_home}/catkin_ws/wrist_force_control.zip"
        )
        if out:
            self.output_line.emit(out.strip(), "out")
        if err:
            self.output_line.emit(err.strip(), "err")
        self.install_progress.emit("解压软件包", 70)

        # 4. Run build_wrist_force_env.sh (installs deps, checks environment)
        self.output_line.emit("正在执行 build_wrist_force_env.sh...", "info")
        self.install_progress.emit("执行安装脚本", 70)
        out, err = self._run_cerebellum(
            f"cd {self.remote_calib_dir} && chmod +x build_wrist_force_env.sh && ./build_wrist_force_env.sh"
        )
        if out:
            self.output_line.emit(out.strip(), "out")
        if err:
            for line in err.strip().splitlines():
                if "error" in line.lower():
                    self.output_line.emit(f"[WARN] {line.strip()}", "err")
        self.install_progress.emit("执行安装脚本", 80)

        # 5. catkin_make + verify (single interactive bash shell so ROS sources properly)
        self.output_line.emit("正在执行 catkin_make...", "info")
        self.install_progress.emit("编译工作空间", 80)

        build_cmd = (
            f"source /opt/ros/noetic/setup.bash 2>/dev/null; "
            f"cd {self.remote_catkin_dir} && "
            # Remove stale build/devel dirs (may have been created by 'catkin build')
            f"rm -rf build devel install && "
            f"catkin_make 2>&1 && "
            f"echo '---ROSPACK_CHECK---' && "
            f"source {self.remote_catkin_dir}/devel/setup.bash && "
            f"rospack find wrist_force_control"
        )
        out, err, _ = self.ssh_cerebellum.run_interactive(build_cmd)
        if out:
            for line in out.strip().splitlines():
                line = line.strip()
                if "---ROSPACK_CHECK---" in line:
                    continue
                elif line.startswith("/"):
                    self.output_line.emit(f"✅ rospack 找到包: {line}", "done")
                elif line:
                    self.output_line.emit(line, "out")
        if err:
            for line in err.strip().splitlines():
                if "error" in line.lower():
                    self.output_line.emit(f"[ERR] {line.strip()}", "err")
                    self.install_progress.emit("编译工作空间", 0)
                    return False

        if not out or "wrist_force_control" not in out:
            self.output_line.emit("[ERR] rospack 找不到 wrist_force_control，请检查包是否在 src/ 下", "err")
            return False

        self.install_progress.emit("编译工作空间", 100)
        self.output_line.emit("✅ 安装完成", "done")
        return True

    # ------------------------------------------------------------------
    # Step 3: Execute calibration (run script, auto-reply y to confirm prompt)
    # ------------------------------------------------------------------

    def start_calibration(self):
        """自动执行标定流程：先 MoveJ 到标定点位，再进入示教模式执行标定脚本。"""
        self._stop_flag.clear()
        self.resolve_remote_paths()
        threading.Thread(target=self._run_calibration_with_auto_move, daemon=True).start()

    def _run_calibration_with_auto_move(self):
        """Step 1: MoveJ to calibration pose; Step 2: Run calibration script."""
        # Step 1: 通过 MoveJ 将双臂自动移动到标定点位
        self.output_line.emit("[INFO] 正在通过 MoveJ 将双臂移动到标定点位...", "info")
        self.phase_changed.emit(ExecPhase.POSE_ADJUST.value, "自动移动至标定位姿")
        movej_success = self._auto_move_to_calibration_pose()
        if not movej_success:
            self.output_line.emit("[ERR] MoveJ 移动失败，已中止（可在「关节控制」页用同一点位复核）", "err")
            self.completed.emit("movej", False, "MoveJ 移动失败")
            return

        self.output_line.emit("[OK] 双臂已到达标定点位", "done")
        
        # 等待 5 秒确保双臂稳定到达目标位置
        self.output_line.emit("[INFO] 等待 5 秒，确保双臂稳定到达目标位置...", "info")
        for remaining in range(5, 0, -1):
            if self._stop_flag.is_set():
                self.output_line.emit("⏹️ 标定已停止", "info")
                return
            self.output_line.emit(f"  等待中... {remaining}s", "info")
            time.sleep(1)
        
        self.output_line.emit("[OK] 等待完成，开始执行标定脚本", "done")
        self.phase_changed.emit(ExecPhase.TEACH_MODE.value, "示教模式")

        # Step 2: 执行标定脚本（自动回复确认提示）
        self._run_calibration_script()

    def start_recovery(self):
        """异步执行碰撞恢复（与 start_calibration 同一模式，避免阻塞 UI 线程）。"""
        # 先让正在运行的标定 / 碰撞监控线程退出，再执行恢复动作
        self._stop_flag.set()
        threading.Thread(target=self.recover_from_collision, daemon=True).start()

    def stop_calibration(self):
        """Stop the running calibration."""
        self._stop_flag.set()
        if self._channel and self._channel.is_active():
            try:
                self._channel.interrupt()
            except Exception:
                log_swallowed("force_calibration/executor.py:288")
        self.output_line.emit("⏹️ 标定已停止", "info")

    def _run_calibration_script(self):
        """Run the calibration script on the cerebellum via interactive SSH, auto-replying y."""
        if not self.ssh_cerebellum or not getattr(self.ssh_cerebellum, "ssh", None):
            self.output_line.emit("[ERR] 小脑 SSH 未连接", "err")
            self.completed.emit("calibrate", False, "小脑 SSH 未连接")
            return

        # Pre-flight: check if calibration script exists; try multiple possible names
        calib_script_names = [
            "run_wrist_force_cali.sh",
            "run_wrist_force_calibration.sh",
            "wrist_force_cali.sh",
            "calibration.sh",
            "run_cali.sh",
        ]
        found_script = None
        for script_name in calib_script_names:
            candidate = f"{self.remote_calib_dir}/{script_name}"
            try:
                self.ssh_cerebellum.sftp.stat(candidate)
                found_script = candidate
                break
            except Exception:
                continue

        if not found_script:
            # Fallback: list the directory to find any .sh files
            try:
                entries = self.ssh_cerebellum.sftp.listdir(self.remote_calib_dir)
                sh_files = [f for f in entries if f.endswith(".sh") and f != "build_wrist_force_env.sh"]
                if sh_files:
                    found_script = f"{self.remote_calib_dir}/{sh_files[0]}"
                    self.output_line.emit(f"[INFO] 找到标定脚本: {sh_files[0]}", "info")
            except Exception:
                log_swallowed("force_calibration/executor.py:325")

        if not found_script:
            self.output_line.emit(
                f"[ERR] 标定脚本不存在: {self.remote_calib_dir}\n"
                f"请先完成 Step 2（安装到小脑）再尝试执行标定",
                "err",
            )
            self.completed.emit("calibrate", False, "标定脚本不存在，请先完成安装")
            return

        try:
            session = self.ssh_cerebellum.start_interactive_session(
                f"cd {self.remote_calib_dir} && ./{found_script.split('/')[-1]}",
                on_output=self._on_calib_output,
                on_exit=self._on_calib_exit,
            )
            self._channel = session

            # Wait for session to finish or stop
            while not self._stop_flag.is_set() and session.is_active():
                time.sleep(0.2)

        except Exception as exc:
            self.output_line.emit(f"[ERR] 标定脚本异常: {exc}", "err")
            self.completed.emit("calibrate", False, str(exc))
        finally:
            if self._channel:
                try:
                    self._channel.close()
                except Exception:
                    log_swallowed("force_calibration/executor.py:362")
                self._channel = None

    def _on_calib_output(self, line: str):
        """Process each line from the calibration script."""
        line = line.rstrip()
        if not line:
            return
        self.output_line.emit(line, "out")

        # Auto-reply to interactive prompt
        if "确认机器人已移动到安全位置" in line or "(y/n):" in line:
            time.sleep(0.5)
            if self._channel and self._channel.is_active():
                try:
                    self._channel.send("y\n")
                    self.output_line.emit("[UI-Auto] 已自动确认", "info")
                except Exception:
                    log_swallowed("force_calibration/executor.py:380")

    def _on_calib_exit(self, stdout: str, stderr: str, exit_code: Optional[int]):
        """Called when the calibration script exits."""
        if exit_code == 0:
            self.output_line.emit("✅ 标定执行成功", "done")
            self.completed.emit("calibrate", True, "标定完成")
            self.phase_changed.emit(ExecPhase.DONE.value, "完成")
        else:
            self.output_line.emit(f"❌ 标定执行失败 (退出码: {exit_code})", "err")
            self.completed.emit("calibrate", False, f"退出码: {exit_code}")

    # ------------------------------------------------------------------
    # Collision monitoring
    # ------------------------------------------------------------------

    # 说明：原「自动碰撞检测」（后台轮询碰撞状态话题）已按用户要求移除 ——
    # 实机检查确认多数机型并无该话题，无法通用，改为不再自动中断标定。
    # 手动「碰撞恢复」保留，见下方 recover_from_collision / start_recovery。

    # ------------------------------------------------------------------
    # Recovery
    # ------------------------------------------------------------------

    def _auto_move_to_calibration_pose(self) -> bool:
        """通过 MoveJ 自动将双臂移动到标定点位（使用 SSH(小脑) 调用 ROS 服务）。"""
        if not self.ssh_cerebellum or not getattr(self.ssh_cerebellum, "ssh", None):
            self.output_line.emit("[ERR] 小脑 SSH 未连接", "err")
            return False

        # 先看有没有关节正在报错：有报警时中间件必然拒绝 MoveJ，
        # 与其让机器人白等一次失败，不如先说清是哪个关节。
        pre_alarms = self._recent_joint_alarms()
        if pre_alarms:
            self.output_line.emit("[ERR] 中间件正在报关节错误，MoveJ 会被拒绝，已中止（近 3 分钟）：", "err")
            for line in pre_alarms:
                self.output_line.emit("      " + line, "err")
            self.output_line.emit(
                "[ERR] 先处理报警关节：状态监控页查看 → 常用工具「重启嵌入式」→ 仍报错则断电重启电控",
                "err")
            return False

        try:
            service_name = "/zj_humanoid/upperlimb/movej/dual_arm"
            joints_list = ", ".join(str(j) for j in CALIBRATION_MOVEJ_POSE)
            
            # 构建 rosservice 命令（与关节控制页一致的方式）
            cmd = (
                f'rosservice call {service_name} '
                f'"{{joints: [{joints_list}], v: 0.5, acc: 0.1, t: 0.0, is_async: false, arm_type: 0}}"'
            )
            self.output_line.emit(f"[CMD] rosservice call {service_name} ...", "info")
            self.output_line.emit(f"  joints: [{joints_list}]", "info")
            self.output_line.emit(f"  v: 0.5, acc: 0.1, t: 0.0, is_async: false, arm_type: 0", "info")
            
            # 容错加载 ROS 环境后执行（与小脑 ROS CLI 一致）。
            # 注意：这里调用的是**中间件**服务 /zj_humanoid/upperlimb/movej/dual_arm，
            # 并不依赖标定工作区；而 `~/catkin_ws/devel/setup.bash` 在未安装标定工作区的机器上
            # 并不存在 —— 原来用 `&&` 连接会让 rosservice 一行都不执行（直接判 MoveJ 失败）。
            catkin_setup = f"{self.remote_catkin_dir}/devel/setup.bash"
            inner = (
                "source /opt/ros/noetic/setup.bash >/dev/null 2>&1 || true; "
                f"if [ -f {shlex.quote(catkin_setup)} ]; then source {shlex.quote(catkin_setup)} >/dev/null 2>&1 || true; fi; "
                f"{cmd}"
            )
            out, err = self.ssh_cerebellum.run(f"bash -lc {shlex.quote(inner)}")
            
            if out:
                for line in out.strip().splitlines():
                    self.output_line.emit(line.strip(), "out")
            if err:
                for line in err.strip().splitlines():
                    self.output_line.emit(line.strip(), "err")

            # 解析 rosservice 返回：MoveJ 服务返回 success/message 字段。
            # 必须明确 success: true 才算移动成功；否则（success: false / 报错 / 无明确成功标志）判为失败，
            # 避免“命令未抛异常就当成功”导致标定在错误位姿下继续执行。
            if self._service_text_success((out or "") + "\n" + (err or "")):
                return True
            self._explain_movej_failure((out or "") + "\n" + (err or ""))
            return False
        except Exception as e:
            self.output_line.emit(f"[ERR] MoveJ 移动失败: {e}", "err")
            return False

    @staticmethod
    def _service_text_success(text: str) -> bool:
        """判断 rosservice 文本输出是否表示调用成功。

        仅当输出中明确出现 `success: true` 时判为成功；出现 `success: false`
        或错误特征时判为失败；无任何明确成功标志时同样判为失败（安全优先）。
        """
        low = (text or "").lower()
        if "success: false" in low or "success=false" in low:
            return False
        if "success: true" in low or "success=true" in low:
            return True
        for kw in ("is not available", "unable to communicate", "traceback",
                   "error", "exception", "failed"):
            if kw in low:
                return False
        return False

    # 关节报警日志格式：`Joint rightWristYaw error: 0x7304 (Unknown error: 0x7304)`
    _JOINT_ALARM_GREP = (r"grep -oE 'Joint [A-Za-z_]+ error: 0x[0-9a-fA-F]+'"
                         r" | sort | uniq -c | sort -rn | head -5")

    def _recent_joint_alarms(self) -> list[str]:
        """读中间件最近 3 分钟的关节报警（只读），返回 `次数 关节 错误码` 行。

        单独一句「MoveJ 移动失败」现场根本没法排查：真正常见的原因是某个关节
        一直在报伺服错误（例如 `rightWristYaw error: 0x7304`，每 2 秒一条），
        中间件因此拒绝执行 MoveJ。这里直接把报警原文捞出来。
        """
        if not self.ssh_cerebellum or not getattr(self.ssh_cerebellum, "ssh", None):
            return []
        try:
            out, _ = self.ssh_cerebellum.run(
                "journalctl -u zj_humanoid --since '-3min' --no-pager 2>/dev/null | "
                + self._JOINT_ALARM_GREP)
            return [ln.strip() for ln in (out or "").splitlines() if ln.strip()]
        except Exception:
            return []

    def _explain_movej_failure(self, text: str):
        """把 MoveJ 失败的服务原文 + 关节报警讲清楚，再下结论（不猜原因）。"""
        message = ""
        for line in (text or "").splitlines():
            s = line.strip()
            if s.lower().startswith("message:"):
                message = s.split(":", 1)[1].strip().strip('"').strip("'")
        if message:
            self.output_line.emit(f"[ERR] 服务返回 message: {message}", "err")
        self.output_line.emit("[ERR] MoveJ 未确认成功（未收到 success: true），已中止后续标定", "err")

        alarms = self._recent_joint_alarms()
        if alarms:
            self.output_line.emit("[ERR] 同时检测到中间件在报关节错误（近 3 分钟）：", "err")
            for line in alarms:
                self.output_line.emit("      " + line, "err")
            self.output_line.emit(
                "[ERR] 有关节在报错时中间件会拒绝 MoveJ。先按下面的顺序处理，再重试标定：", "err")
            self.output_line.emit(
                "      ① 状态监控页看该关节状态；② 常用工具 → 重启嵌入式（sdk_autostart）；"
                "③ 仍报错则断电重启电控后复查", "err")
            return
        if message:
            self.output_line.emit(
                f"[ERR] 服务明确拒绝了本次移动：{message}（按该提示检查安全锁/限位/示教模式）", "err")
            return
        self.output_line.emit(
            "[ERR] 服务无明确返回：检查小脑 ROS 环境（ROS_MASTER_URI）与中间件是否在运行，"
            "可在「关节控制」页用同一点位试一次 MoveJ 复核", "err")

    def _run_bash_interactive(self, cmd: str, timeout: int = 30) -> tuple:
        """Run a command via brain SSH (non-sudo, interactive for ROS)."""
        if not self.ssh_brain or not getattr(self.ssh_brain, "ssh", None):
            return "", "SSH not connected"
        try:
            # 使用 bash -lc 确保加载 ~/.bashrc 和 ROS 环境
            full_cmd = f"bash -lc '{cmd}'"
            _, stdout, stderr = self.ssh_brain.ssh.exec_command(full_cmd)
            exit_code = stdout.channel.recv_exit_status()
            out_text = stdout.read().decode("utf-8", errors="ignore")
            err_text = stderr.read().decode("utf-8", errors="ignore")
            return out_text, err_text
        except Exception as e:
            return "", str(e)

    def _probe_brain_sdk_dir(self):
        """在大脑上探测真实 SDK 目录（含 runcmd.sh）。

        不同机型/出厂镜像的账号 home 与目录名都不统一（见过 /home/naviai、/home/nav01、
        /home/robot、/root，目录名也可能带版本后缀），写死 ~/CodeFiles/sdk/... 在不少真机上
        根本不存在。这里依次：① 候选绝对路径；② $HOME/CodeFiles/sdk/*/ 通配；
        ③ $HOME 下 find 兜底；④ /home /opt /data /workspace /root 浅层 find 兜底。

        Returns
        -------
        str
            找到的绝对路径；找不到返回空字符串。
        """
        if not self.ssh_brain or not getattr(self.ssh_brain, "ssh", None):
            return ""
        if not self.brain_home:
            try:
                _, stdout, _ = self.ssh_brain.ssh.exec_command("echo $HOME")
                self.brain_home = stdout.read().decode("utf-8", errors="ignore").strip() or HOME_BRAIN
            except Exception:
                self.brain_home = HOME_BRAIN
        # 引号里的 ~ 不会被 shell 展开，先把候选里的 ~ 换成大脑实际 home
        home = self.brain_home
        resolved = [c.replace("~", home) if "~" in c else c for c in SDK_DIR_CANDIDATES]
        candidates = " ".join(shlex.quote(c) for c in resolved)
        probe = (
            f"for d in {candidates}; do "
            '  if [ -f "$d/runcmd.sh" ]; then echo "SDKDIR=$d"; exit 0; fi; '
            "done; "
            'for d in "$HOME"/CodeFiles/sdk/*/; do '
            '  if [ -f "$d/runcmd.sh" ]; then echo "SDKDIR=${d%/}"; exit 0; fi; '
            "done; "
            'f=$(find "$HOME"/CodeFiles/sdk -maxdepth 3 -name runcmd.sh 2>/dev/null | head -1); '
            'if [ -n "$f" ]; then echo "SDKDIR=$(dirname "$f")"; exit 0; fi; '
            'f=$(find "$HOME" /opt /data /workspace /root -maxdepth 5 -name runcmd.sh 2>/dev/null | head -1); '
            'if [ -n "$f" ]; then echo "SDKDIR=$(dirname "$f")"; exit 0; fi; '
            "echo SDKDIR="
        )
        try:
            _, stdout, _ = self.ssh_brain.ssh.exec_command(f"bash -lc {shlex.quote(probe)}")
            try:
                stdout.channel.settimeout(20)
            except Exception:
                log_swallowed("force_calibration/executor.py:settimeout(probe_sdk)")
            text = stdout.read().decode("utf-8", errors="ignore")
            for line in text.splitlines():
                line = line.strip()
                if line.startswith("SDKDIR="):
                    return line[len("SDKDIR="):].strip()
        except Exception as e:
            self.output_line.emit(f"[WARN] 探测大脑 SDK 目录失败: {e}", "err")
        return ""

    def _resolve_brain_sdk_dir(self) -> str:
        """返回可用的大脑 SDK 目录；探测不到返回空字符串（调用方必须据此中止，不许蒙着下发）。"""
        if self._sdk_dir_checked and self.brain_sdk_dir:
            return self.brain_sdk_dir
        if not self.brain_home:
            try:
                _, stdout, _ = self.ssh_brain.ssh.exec_command("echo $HOME")
                self.brain_home = stdout.read().decode("utf-8", errors="ignore").strip() or HOME_BRAIN
            except Exception:
                self.brain_home = HOME_BRAIN
        found = self._probe_brain_sdk_dir()
        self._sdk_dir_checked = True
        if found:
            self.brain_sdk_dir = found
            default_dir = SDK_DIR.replace("~", self.brain_home)
            tag = "" if found == default_dir else "（自动探测，非默认路径）"
            self.output_line.emit(f"[INFO] 大脑 SDK 目录{tag}: {found}", "info")
            return found
        return ""

    def recover_from_collision(self):
        """Recover from collision: reset protection, disable teach mode, home.

        任一步失败都会如实报 [ERR]，不再无条件打印「✅ 已恢复」——旧实现忽略
        _run_sudo_bash 的返回值，目录不存在时也是一片绿。
        """
        self.phase_changed.emit(ExecPhase.IDLE.value, "空闲")
        if not self.ssh_brain or not getattr(self.ssh_brain, "ssh", None):
            self.output_line.emit("[ERR] 大脑 SSH 未连接", "err")
            self.completed.emit("recover", False, "大脑 SSH 未连接")
            return

        sdk_dir = self._resolve_brain_sdk_dir()
        if not sdk_dir:
            self.output_line.emit("[ERR] 未找到大脑 SDK 目录，碰撞恢复已中止（未对机器人下发任何指令）", "err")
            self.output_line.emit("      已尝试: " + "、".join(SDK_DIR_CANDIDATES) + " 以及 $HOME/CodeFiles/sdk/*/", "err")
            self.output_line.emit("      请在机器人大脑执行 `find ~ -maxdepth 5 -name runcmd.sh 2>/dev/null` 确认实际目录", "err")
            self.completed.emit("recover", False, "未找到大脑 SDK 目录")
            return

        password = self.password_getters.get("brain", lambda: "")()

        steps = [
            ("退出保护状态", f"cd {sdk_dir} && sudo ./runcmd.sh protection reset", 10),
            ("关闭示教模式", f"cd {sdk_dir} && sudo ./runcmd.sh teach_mode off", 10),
            ("双臂归位", f"cd {sdk_dir} && sudo ./runcmd.sh home", 30),
        ]
        failed = []
        for label, cmd, timeout in steps:
            self.output_line.emit(f"正在{label}...", "info")
            ok = self._run_sudo_bash(self.ssh_brain, password, cmd, timeout=timeout)
            if not ok:
                failed.append(label)
                self.output_line.emit(f"[ERR] {label}失败（目录 {sdk_dir}）", "err")

        if failed:
            self.output_line.emit(f"[ERR] 碰撞恢复未成功，失败步骤: {'、'.join(failed)}", "err")
            self.output_line.emit(f"      可在机器人大脑手动复核: cd {sdk_dir} && sudo ./runcmd.sh home", "err")
            self.completed.emit("recover", False, "碰撞恢复失败: " + "、".join(failed))
            return

        self.recovered.emit()
        self.output_line.emit("✅ 已恢复，可重新尝试标定", "done")

    # ------------------------------------------------------------------
    # Step 4: Download results
    # ------------------------------------------------------------------

    def download_results(self, local_dir: str) -> bool:
        """Download data directory from cerebellum to local path."""
        self.resolve_remote_paths()
        if not self.ssh_cerebellum or not getattr(self.ssh_cerebellum, "sftp", None):
            self.output_line.emit("[ERR] 小脑 SSH 未连接", "err")
            return False

        self.output_line.emit(f"正在下载标定结果到 {local_dir}...", "info")
        try:
            os.makedirs(local_dir, exist_ok=True)
            self.ssh_cerebellum.download_dir(self.remote_data_dir.rstrip("/"), local_dir)
            self.output_line.emit("✅ 结果下载完成", "done")
            return True
        except Exception as exc:
            self.output_line.emit(f"[ERR] 下载失败: {exc}", "err")
            return False

    def list_remote_results(self) -> list[str]:
        """List files in the remote data directory."""
        self.resolve_remote_paths()
        if not self.ssh_cerebellum or not getattr(self.ssh_cerebellum, "sftp", None):
            return []
        try:
            return self.ssh_cerebellum.sftp.listdir(self.remote_data_dir.rstrip("/"))
        except Exception:
            return []

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    def _run_sudo_bash(self, ssh, password: str, cmd: str, timeout: int = 10) -> Optional[bool]:
        """Run a sudo command via SSH, return True if exit_code==0, False if failed, None if exception/timeout.

        `recv_exit_status()` 本身没有超时参数，会一直等到对端结束；`runcmd.sh` 若卡住
        （等输入、等设备），调用它的 worker 线程会永久阻塞，界面上「碰撞恢复」按钮一直是禁用态。
        这里在取退出码前先等 status_event(timeout)，超时就关掉通道返回 None。
        """
        try:
            sudo_cmd = f"echo {shlex.quote(password)} | sudo -S -p '' bash -lc {shlex.quote(cmd)}"
            _, stdout, stderr = ssh.ssh.exec_command(sudo_cmd)
            chan = getattr(stdout, "channel", None)
            wait_event = getattr(chan, "status_event", None)
            if wait_event is not None and not wait_event.wait(timeout):
                try:
                    chan.close()
                except Exception:
                    log_swallowed("force_calibration/executor.py:close_on_timeout")
                self.output_line.emit(f"[ERR] 命令超时（>{timeout}s），已中断: {cmd}", "err")
                return None
            exit_code = stdout.channel.recv_exit_status()
            out_text = stdout.read().decode("utf-8", errors="ignore").strip()
            err_text = stderr.read().decode("utf-8", errors="ignore").strip()
            if out_text:
                self.output_line.emit(out_text, "out")
            if err_text:
                self.output_line.emit(err_text, "err")
            if exit_code == 0:
                return True
            else:
                self.output_line.emit(f"[WARN] 命令退出码: {exit_code}", "err")
                return False
        except Exception as exc:
            self.output_line.emit(f"[ERR] {exc}", "err")
            return None

    def _run_cerebellum(self, cmd: str):
        """Run a command on the cerebellum."""
        return self.ssh_cerebellum.run(cmd)
