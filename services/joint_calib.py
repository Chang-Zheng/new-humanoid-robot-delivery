"""09 关节自动标零 —— 服务层。

界面只做「选项 + 展示」，命令一律由 `core/joint_calibration.py` 里的构造器按手册
口径拼（第 108 章核对过 -m/-P/--save 的取值），这里只负责：发命令、收输出、
把结果解析成界面能直接摆的数据。

两条硬规则（都在 core/joint_calibration.py 里注释过，这里再提一次）：
- 标零 = `-m 6`，验证 = `-m 5`；旧版把两者搞反，等于每次都只验证没标零。
- 每条 sdktools 命令都必须跟 `&& sudo ./zeroing.py --save`，否则 YAML 不落盘。
"""

from __future__ import annotations

import os
import re
import shlex
import threading
import time

from PyQt6.QtCore import QObject, pyqtSignal

from core import joint_calibration as JC

# 命令里的 `sudo` → 「先把口令喂给它」。现场小脑的 sudo **不免密**，
# 而 paramiko 的 exec_command 没有 tty，`sudo xxx` 只会回一句
# 「sudo: a password is required」——旧实现假定免密，于是安装/切模式/标零
# 全部在第一步就失败，界面上只看到一句命令失败。
_SUDO_RE = re.compile(r"(?<![\w-])sudo\s+")


class JointCalibService(QObject):
    log = pyqtSignal(str, str)            # level, text
    sdk_dir = pyqtSignal(str)             # 命中的 SDK 目录
    embedded = pyqtSignal(str)            # 嵌入式服务状态 active/inactive/…
    yaml_ready = pyqtSignal(dict)         # {joint: {field: value}}
    verify_ready = pyqtSignal(str, bool)  # 报告文本, 是否完全通过
    offsets = pyqtSignal(list)            # [(joint, zeroOffset)]
    progress = pyqtSignal(int)            # 安装进度 0~100
    busy = pyqtSignal(bool)
    done = pyqtSignal(str, bool, str)     # 任务名, ok, 说明

    def __init__(self, ctx, parent=None):
        super().__init__(parent)
        self.ctx = ctx
        self.dir = JC.SDK_DIR
        self.model = ""
        self.sdk341 = False
        self.last_verify = None
        self._stop = threading.Event()

    # ---------------- 基础 ----------------
    def _client(self):
        c = getattr(self.ctx, "ssh", None)
        return c if c is not None and getattr(c, "ssh", None) else None

    def _sudoize(self, cmd: str) -> str:
        """把命令里的每个 `sudo` 改成「先喂口令再执行」。

        ⚠️ 口令**只判空串、绝不 strip**：现场小脑口令可能就是一个空格，
           一旦 strip 掉就会退化成「免密假设」，每条 sudo 又会失败。
        """
        pwd = getattr(self.ctx, "small_pwd", "")
        pwd = "" if pwd is None else str(pwd)
        if pwd == "":
            return cmd  # 未配置口令 → 保持原样（免密机器照旧可用）
        feed = f"echo {shlex.quote(pwd)} | sudo -S -p '' "
        return _SUDO_RE.sub(feed, cmd)

    def _pwd(self) -> str:
        """小脑口令原样返回（**不 strip**：现场口令可能就是一个空格）。"""
        pwd = getattr(self.ctx, "small_pwd", "")
        return "" if pwd is None else str(pwd)

    def _sh(self, cmd: str) -> str:
        client = self._client()
        if client is None:
            raise RuntimeError("SSH(小脑/PICO) 未连接")
        out, err = client.run(self._sudoize(cmd))
        return ((out or "") + (("\n" + err) if err else "")).strip()

    def _sh_raw(self, cmd: str) -> str:
        """原样下发（不再做 sudo 替换）。

        只给「后台常驻启动」这类命令用：它们的 sudo 位置是精心排的
        （sudo 自己 setsid），交给通用替换会被改成 `nohup setsid echo … | sudo`，
        setsid 就作用到 echo 上了。口令在这些命令里由构造器自己注入。
        """
        client = self._client()
        if client is None:
            raise RuntimeError("SSH(小脑/PICO) 未连接")
        out, err = client.run(cmd)
        return ((out or "") + (("\n" + err) if err else "")).strip()

    def _sh_rc(self, cmd: str) -> tuple[int | None, str]:
        """执行并取**真实退出码**，返回 (rc, 已剔除探针行的输出)。

        `_sh` 不追加探针，`parse_exit_code()` 必然返回 None —— 用它做
        `rc in (0, None)` 判断等于永远判成功（旧版专门修过这类「假 OK」）。
        需要判成败的命令一律走这里；取不到退出码按失败处理。
        """
        client = self._client()
        if client is None:
            raise RuntimeError("SSH(小脑/PICO) 未连接")
        out, err = client.run(JC.with_exit_probe(self._sudoize(cmd)))
        text = ((out or "") + (("\n" + err) if err else "")).strip()
        rc = JC.parse_exit_code(text)
        clean = "\n".join(
            ln for ln in text.splitlines() if JC.EXIT_MARK not in ln
        ).strip()
        return rc, clean

    def _stream(self, cmd: str, timeout: int = 1800) -> tuple[int | None, str]:
        """流式执行（长命令），返回 (退出码, 合并输出)。"""
        client = self._client()
        if client is None:
            raise RuntimeError("SSH(小脑/PICO) 未连接")
        buf: list[str] = []

        def on_line(line: str):
            if JC.EXIT_MARK in line:
                return
            text = str(line).rstrip()
            if not text:
                return
            buf.append(text)
            low = text.lower()
            if "error" in low or "fail" in low or "traceback" in low:
                level = "ERR"
            elif "warn" in low:
                level = "WARN"
            else:
                level = "OK"
            self.log.emit(level, text)

        self._stop.clear()
        client.run_interactive_stream(JC.with_exit_probe(self._sudoize(cmd)),
                                      on_output=on_line,
                                      timeout=timeout, stop_event=self._stop)
        text = "\n".join(buf)
        return JC.parse_exit_code(text), text

    def _task(self, name: str, fn):
        def work():
            self.busy.emit(True)
            ok, msg = False, ""
            try:
                ok, msg = fn()
            except Exception as e:  # noqa: BLE001
                self.log.emit("ERR", f"[ERR] {name} 失败：{e}")
                ok, msg = False, str(e)
            finally:
                self.busy.emit(False)
            self.done.emit(name, bool(ok), msg or "")

        threading.Thread(target=work, daemon=True).start()

    def stop(self):
        self._stop.set()
        self.log.emit("WARN", "[WARN] 已请求停止当前命令")

    # ---------------- 步骤 1：软件安装 ----------------
    def probe(self):
        def work():
            text = self._sh(JC.sdk_dir_probe_cmd())
            found, scanned = JC.parse_sdk_dir(text)
            if found:
                self.dir = found
            self.sdk_dir.emit(self.dir)
            if found:
                self.log.emit("OK", f"[OK] SDK 目录：{self.dir}")
            elif scanned:
                self.log.emit("WARN", "[WARN] 未命中标准目录，扫描到：" + "、".join(scanned))
            else:
                self.log.emit("WARN", "[WARN] 小脑上未找到 SDK 目录")
            try:
                raw = self._sh(JC.embedded_state_cmd()).strip()
                state = JC.parse_embedded_state(raw) or (raw or "未知")
                # 现场 unit 是 Type=forking + run.sh 常驻 → is-active 恒 activating；
                # 主程序在跑就说 running，否则状态栏永远显示「启动中」误导现场。
                state = JC.embedded_effective_state(state, self._main_pids())
            except Exception as e:  # noqa: BLE001
                state = "未知"
                self.log.emit("WARN", f"[WARN] 嵌入式状态读取失败：{e}")
            self.embedded.emit(state)
            return bool(found), f"SDK 目录 {self.dir} · 嵌入式 {state}"

        self._task("读取 SDK 目录", work)

    def install(self, tar_path: str):
        """上传 sdktools tar 包 → 解压 → 替换文件 → 赋权（手册 P6–P11）。"""
        def work():
            path = " ".join(str(tar_path or "").split())
            if not path or not os.path.isfile(path):
                self.log.emit("ERR", f"[ERR] 请先选择本地存在的 sdktools tar 包：{path}")
                return False, "未选择文件"
            if not path.lower().endswith((".tar.gz", ".tgz")):
                self.log.emit("ERR", "[ERR] 手册要求 .tar.gz / .tgz 包")
                return False, "包格式不符"
            client = self._client()
            if client is None:
                self.log.emit("ERR", "[ERR] SSH(小脑/PICO) 未连接，安装中止")
                return False, "未连接"

            fname = os.path.basename(path)
            stem = fname[:-7] if fname.endswith(".tar.gz") else fname[:-4]
            q_dir = shlex.quote(self.dir)
            remote = f"{self.dir}/{fname}"
            self.progress.emit(5)

            self.log.emit("INFO", f"[INFO] 上传 {fname} → {remote}（小脑/PICO）")
            client.upload(path, remote)
            self.progress.emit(30)
            self.log.emit("OK", "[OK] 上传完成")

            self.log.emit("INFO", f"[CMD] cd {q_dir} && tar -zxvf {fname}")
            rc, out = self._sh_rc(f"cd {q_dir} && tar -zxvf {shlex.quote(fname)}")
            if rc != 0:
                self.log.emit("ERR", f"[ERR] 解压失败（rc={rc}），未做清理以免删错现场文件")
                return False, "解压失败"
            self.progress.emit(55)
            self.log.emit("OK", "[OK] 解压完成")

            pkg = self._sh(f"ls -1dt {q_dir}/sdktools*/ 2>/dev/null | head -1").strip()
            pkg = os.path.basename(pkg.rstrip("/")) if pkg else ""
            if not pkg:
                self.log.emit("ERR", f"[ERR] 解压后在 {self.dir} 下找不到 sdktools*/ 目录")
                return False, "找不到解压目录"
            if pkg != stem:
                self.log.emit("WARN", f"[WARN] 包内顶层目录是 {pkg}/（手册示例为 {stem}/），按它替换")
            self.log.emit("INFO", f"[CMD] cd {q_dir} && cp -rf ./{pkg}/* ./")
            rc, out = self._sh_rc(f"cd {q_dir} && cp -rf ./{shlex.quote(pkg)}/* ./")
            if rc != 0:
                self.log.emit("ERR", f"[ERR] 替换文件失败（rc={rc}）")
                return False, "替换失败"
            self.progress.emit(75)

            rc, out = self._sh_rc(f"cd {q_dir} && chmod +x sdktools zeroing.py")
            if rc != 0:
                self.log.emit("WARN", "[WARN] 包内可能没有 zeroing.py，改为只对 sdktools 赋权")
                rc2, _ = self._sh_rc(f"cd {q_dir} && chmod +x sdktools")
                if rc2 != 0:
                    self.log.emit("ERR", "[ERR] 赋权失败，安装中止")
                    return False, "赋权失败"
            self.progress.emit(90)

            probe = self._sh(f'test -e {q_dir}/sdktools && echo __JC_OK__:1')
            if "__JC_OK__:1" not in probe:
                self.log.emit("ERR", f"[ERR] 替换后 {self.dir}/sdktools 仍不存在，请核对包内容")
                return False, "sdktools 未落地"
            self.progress.emit(100)
            self.log.emit("OK", f"[OK] sdktools 安装完成（手册 P6–P11）目录：{self.dir}")
            return True, "安装完成"

        self._task("安装 sdktools", work)

    # ---------------- SDK 进程 / 中间件 ----------------
    def preflight(self):
        """标零前置自检 —— 「启动了没起来 / 停了还在跑」要在这里说清原因。

        三项都是**必然**会踩的：
          ① `sudo` 若不是免密，每条 sdktools 命令都会失败（paramiko 没有 tty，
             现场只看到一句 no tty present，看不出是 sudoers 问题）；
          ② SDK 目录/sdktools 不存在 = 上一步没装好；
          ③ 中间件还占着控制器时下发标零，指令会被拒或零位写不进 YAML。
        """

        def work():
            client = self._client()
            if client is None:
                self.log.emit("ERR", "[ERR] SSH(小脑/PICO) 未连接，无法自检")
                return False, "未连接"
            user = str(getattr(client, "_username", "") or "naviai")
            bad = 0

            # 口令由 _sudoize 注入（现场小脑 sudo 不免密）：
            # 这里校验的是「填在登录页的小脑口令能不能提权」，不是 sudoers 是否免密。
            rc, out = self._sh_rc("sudo -v")
            if rc == 0:
                self.log.emit("OK", "[OK] sudo 提权可用（已用小脑口令校验）")
            else:
                bad += 1
                self.log.emit("WARN", "[WARN] sudo 提权失败：标零命令全部带 sudo，"
                                      "口令不对就没有一条能执行")
                first = ((out or "").strip().splitlines() or [""])[0]
                if first:
                    self.log.emit("WARN", "  " + first[:160])
                self.log.emit(
                    "WARN", "      先确认登录页「小脑口令」与 Pico 上 nav01 的密码一致；"
                            "需要免密可执行：")
                self.log.emit(
                    "WARN", f"      echo '{user} ALL=(ALL) NOPASSWD:ALL' "
                            "| sudo tee /etc/sudoers.d/naviai && "
                            "sudo chmod 440 /etc/sudoers.d/naviai")

            for what, probe in (("SDK 目录", f"test -d {shlex.quote(self.dir)}"),
                                ("sdktools 可执行",
                                 f"test -x {shlex.quote(self.dir + '/sdktools')}")):
                rc, _o = self._sh_rc(probe)
                if rc == 0:
                    self.log.emit("OK", f"[OK] {what}：{self.dir}")
                else:
                    bad += 1
                    self.log.emit("WARN", f"[WARN] {what} 不存在：{self.dir}"
                                          "（先回步骤 1 安装 sdktools）")

            mw = self._sh("pgrep -af 'zj_humanoid|sdk_autostart' | grep -v pgrep | head -3")
            if mw:
                self.log.emit("WARN", "[WARN] 中间件/嵌入式服务仍在运行，建议先在步骤 2 关闭，"
                                      "否则控制器占用设备时标零会失败")
                for line in mw.splitlines()[:2]:
                    self.log.emit("WARN", "  " + line[:140])
            else:
                self.log.emit("OK", "[OK] 中间件/嵌入式服务未占用")

            ok = bad == 0
            self.log.emit("OK" if ok else "WARN",
                          f"[{'OK' if ok else 'WARN'}] 前置自检完成 · "
                          f"{'全部通过' if ok else f'{bad} 项需要处理'}")
            return ok, "自检通过" if ok else f"{bad} 项需处理"

        self._task("标零前置自检", work)

    def check_sdk(self):
        def work():
            text = self._sh(JC.check_sdk_cmd())
            rows, running = JC.parse_sdk_probe(text)
            for line in rows[:6]:
                self.log.emit("OK", "  " + line)
            self.log.emit("OK" if running else "WARN",
                          f"[{'OK' if running else 'WARN'}] SDK 进程"
                          f"{'在运行' if running else '：未检测到'}")
            return running, "运行中" if running else "未检测到"

        self._task("检测 SDK 进程", work)

    def run_sdk(self):
        def work():
            self.log.emit("INFO", "[CMD] " + JC.run_sdk_cmd())
            self._sh_raw(JC.start_sdk_background_cmd(self._pwd()))
            # 起进程后立刻判一次不够：sdktools 常见是「1 秒后自己退」，
            # 等 3 轮再判，避免把刚起来又挂掉的当成成功
            rows, running = JC.parse_sdk_probe(self._sh(JC.check_sdk_cmd()))
            for _ in range(3):
                if running:
                    break
                time.sleep(0.8)
                rows, running = JC.parse_sdk_probe(self._sh(JC.check_sdk_cmd()))
            if not running:
                tail = self._sh(JC.sdk_log_tail_cmd(20))
                hint = JC.sdk_start_hint(tail)
                self.log.emit("WARN", "[WARN] SDK 启动后进程不在，看日志：")
                for line in (tail or "").splitlines()[-8:]:
                    self.log.emit("WARN", "  " + line)
                if hint:
                    self.log.emit("WARN", "[WARN] 建议：" + hint)
                else:
                    self.log.emit("WARN", "[WARN] 建议：先跑「前置自检」确认 SDK 目录与 sudo；"
                                          "仍失败就手工执行 sdktools 看它自己的报错")
                return False, "进程未起来"
            self.log.emit("OK", "[OK] SDK 已启动（进程在运行）")
            return True, "已启动"

        self._task("运行 SDK", work)

    def run_zero_sdk(self):
        """步骤 1「零位模式」：停嵌入式 → 结束旧进程 → `run.sh -c`。

        与 `run_sdk()` 的区别：`run_sdk()` 只是 nohup 起一条 `run.sh -c`，
        **不会先停掉开机自启的 sdk_autostart**（那套跑的是正常模式的 run.sh），
        两个进程会抢同一块电控。手册要求「安装包安装完毕后进入零位模式 -c」，
        所以这里复用 `_prepare_zeroing_sdk()`：停服务 → 按 PID kill →
        `run.sh -c` → 轮询到主程序加载 `robotfull_zeroing.yaml` 才判成功。
        """
        def work():
            ok, msg = self._prepare_zeroing_sdk()
            return ok, msg

        self._task("进入零位模式", work)

    def stop_sdk(self):
        def work():
            text = self._sh(JC.check_sdk_cmd())
            rows, _running = JC.parse_sdk_probe(text)
            groups = JC.classify_sdk_procs(rows, self.dir)
            pids = [JC.proc_pid(line) for key in ("sdk_c", "sdk_plain", "sdk_main")
                    for line in groups.get(key, [])]
            pids = [p for p in pids if p]
            if not pids:
                self.log.emit("WARN", "[WARN] 没有探到 SDK 进程，无需停止")
                return True, "无进程"
            cmd = JC.build_sdk_stop_cmd(pids)
            self.log.emit("INFO", "[CMD] " + cmd)
            rc, _ = self._sh_rc(cmd)
            # 「停止后还在跑」是旧版最常见的假成功：kill 发出去了但进程死不掉
            # （被 shell 重新拉起 / 卡在 D 状态），必须复查再下结论
            left = []
            for _ in range(4):
                time.sleep(0.6)
                rows2, _run2 = JC.parse_sdk_probe(self._sh(JC.check_sdk_cmd()))
                groups2 = JC.classify_sdk_procs(rows2, self.dir)
                left = [JC.proc_pid(x) for key in ("sdk_c", "sdk_plain", "sdk_main")
                        for x in groups2.get(key, [])]
                left = [p for p in left if p]
                if not left:
                    break
            if left:
                self.log.emit("WARN", f"[WARN] 已下发 kill，但仍有 {len(left)} 个 SDK 进程："
                                      + " ".join(left[:6]))
                self.log.emit("WARN", "[WARN] 建议：再点一次停止；仍不行就手工 "
                                      "`sudo kill -9 <PID>` 或重启嵌入式服务")
                return False, f"仍有 {len(left)} 个进程"
            ok = rc == 0
            self.log.emit("OK" if ok else "WARN",
                          f"[{'OK' if ok else 'WARN'}] 已停止 SDK（{len(pids)} 个 PID）rc={rc}")
            return ok, f"{len(pids)} 个进程"

        self._task("停止 SDK", work)

    def stop_middleware(self):
        def work():
            self.log.emit("INFO", "[CMD] " + JC.stop_middleware_cmd())
            rc, _ = self._sh_rc(JC.stop_middleware_cmd())
            ok = rc == 0
            self.log.emit("OK" if ok else "WARN",
                          f"[{'OK' if ok else 'WARN'}] 关闭中间件（rc={rc}）")
            return ok, "已下发"

        self._task("关闭中间件", work)

    def _clear_manual_sdk(self):
        """重启服务前清掉**不属于** sdk_autostart 的手工 SDK 进程。

        现场 18:03 的失败就是这一步漏了：步骤 1 用 `./run.sh -c` 手工起的进程不在
        服务 cgroup 里，`systemctl restart` 又拉一套 → run.sh 回
        「zjhrobotsdkproject 程序已经运行，请先退出程序后(sudo kill -9 22012)再试」
        然后 exit 1，服务从 activating 掉到 failed。

        只清 `sdk_c`（run.sh -c）与 `sdk_main`（主程序）：`sdk_plain` 是服务自己拉的，
        restart 会接管它，多杀只会让 systemd 按老参数再拉一个。
        """
        rows, probed = JC.parse_sdk_probe(self._sh(JC.check_sdk_cmd()))
        if not probed:
            return
        groups = JC.classify_sdk_procs(rows, self.dir)
        pids = [JC.proc_pid(x) for key in ("sdk_c", "sdk_main")
                for x in groups.get(key, [])]
        pids = [p for p in pids if p]
        if not pids:
            return
        # 进程名分不出归属（服务与手工起的都是 zjhrobotsdkproject），只有 cgroup 能。
        # 服务自己的进程交给 restart 的 KillMode=control-group 收掉，多杀只会多一次失能。
        raw = self._sh(JC.cgroup_probe_cmd(pids))
        owned = JC.parse_cgroup_owner(raw, JC.EMBEDDED_SERVICE)
        manual = [p for p in pids if p not in owned]
        if not manual:
            self.log.emit("INFO", f"[INFO] 现存 SDK 进程都属于 {JC.EMBEDDED_SERVICE}"
                                  "（cgroup 一致），交给 restart 接管，不额外 kill")
            return
        self.log.emit("WARN",
                      f"[WARN] 检出 {len(manual)} 个**不属于** {JC.EMBEDDED_SERVICE} 的 SDK 进程"
                      f"（{', '.join(manual)}），先按 PID 结束再重启服务，"
                      "避免两个主程序抢同一块电控")
        stop_cmd = JC.build_sdk_stop_cmd(manual)
        self.log.emit("INFO", "[CMD] " + stop_cmd)
        self._sh_rc(stop_cmd)
        for _ in range(15):
            time.sleep(0.8)
            if not [p for p in self._main_pids() if p in manual]:
                self.log.emit("OK", "[OK] 手工 SDK 进程已清空")
                return
        self.log.emit("WARN", "[WARN] 手工进程没确认停干净，仍继续重启；"
                              "若随后报「程序已经运行」，先点「停止 SDK」再重试")

    def _main_pids(self) -> list[str]:
        """当前 SDK 主程序 PID 列表（用来判断「重启后是否起了**新**进程」）。"""
        lines, _ = JC.parse_sdk_probe(self._sh(JC.sdk_main_lines_cmd()))
        return [p for p in (JC.proc_pid(x) for x in lines if JC.SDK_MAIN_NAME in x) if p]

    def restart_embedded(self):
        def work():
            # 必须先清手工进程，否则服务必然报「程序已经运行」→ failed（现场 11/26 18:03）
            self._clear_manual_sdk()
            before = set(self._main_pids())
            cmd = JC.restart_embedded_cmd()
            self.log.emit("INFO", "[CMD] " + cmd)
            rc, out = self._sh_rc(cmd)
            if rc != 0:
                first = ((out or "").strip().splitlines() or [""])[0]
                self.log.emit("ERR", f"[ERR] 重启命令未成功（rc={rc}）" +
                              (("：" + first[:160]) if first else ""))
                self.embedded.emit("unknown")
                return False, f"命令失败 rc={rc}"

            # 判据不能只看 is-active：现场 unit 是 Type=forking + run.sh 常驻，
            # is-active 恒为 activating（详见 JC.embedded_effective_state 注释）。
            # 所以「新 PID 的主程序连续两次出现」同样算启动完成。
            state, elapsed = "unknown", 0.0
            new_pids: list[str] = []
            stable = 0
            t0 = time.time()
            while True:
                state = JC.parse_embedded_state(self._sh(JC.embedded_state_cmd())) or "unknown"
                cur = [p for p in self._main_pids() if p not in before]
                elapsed = time.time() - t0
                if state == "active":
                    break
                if cur:
                    if cur == new_pids:
                        stable += 1
                    else:
                        new_pids, stable = cur, 1
                    if stable >= 2:
                        break
                else:
                    new_pids, stable = [], 0
                # 只有 failed 且已过 3 s 才算「真失败」：刚下发时短暂 failed 是正常中间态
                if state == "failed" and elapsed >= 3.0:
                    break
                if elapsed >= JC.EMBEDDED_WAIT_SEC:
                    break
                time.sleep(1.0)

            eff = JC.embedded_effective_state(state, new_pids)
            self.embedded.emit(eff)
            if eff in ("active", "running"):
                if eff == "running":
                    self.log.emit("OK", f"[OK] 主程序已起来（新 PID {', '.join(new_pids)}，"
                                        f"{elapsed:.0f}s）· 加载 robotfull.yaml 正常模式")
                    self.log.emit("INFO", "[INFO] 服务 is-active 显示 activating 是 unit 本身"
                                          "（Type=forking + run.sh 常驻，不 fork 退出）导致的，"
                                          "主程序在跑就是重启成功")
                else:
                    self.log.emit("OK", f"[OK] 重启嵌入式完成（{elapsed:.0f}s 后确认）："
                                        f"{JC.embedded_state_text(eff)}")
                return True, f"{elapsed:.0f}s 后就绪"

            # 失败：把 unit 日志末尾与归因一起打出来，别只给一个 activating
            self.log.emit("ERR", f"[ERR] 重启嵌入式未就绪（等了 {elapsed:.0f}s）："
                                 f"{JC.embedded_state_text(state)}")
            tail = self._sh(JC.embedded_log_cmd(20))
            lines = [ln for ln in (tail or "").splitlines() if ln.strip()]
            for ln in lines[-8:]:
                self.log.emit("ERR", "  " + ln[:170])
            hint = JC.embedded_fail_hint(tail)
            if hint:
                self.log.emit("ERR", "[ERR] 处理建议：" + hint)
            return False, f"状态 {state}（{elapsed:.0f}s）"

        self._task("重启嵌入式", work)

    # ---------------- YAML ----------------
    def read_yaml(self):
        def work():
            text = self._sh(JC.cat_yaml_cmd())
            parsed = JC.parse_joint_yaml(text)
            if not parsed:
                self.log.emit("ERR", f"[ERR] 没读到 YAML（{JC.ROBOTFULL_YAML}），"
                                     "确认文件存在且当前用户可读")
                return False, "读取失败"
            self.yaml_ready.emit(parsed)
            names = [n for _, n in JC.joints_for_model(self.model)]
            res = JC.verify_limits(parsed, names)
            self.last_verify = res
            ok = not res["over"] and not res["missing"]
            self.verify_ready.emit(JC.format_verify_report(res), ok)
            self.log.emit("OK" if ok else "WARN",
                          f"[{'OK' if ok else 'WARN'}] 读取 {len(parsed)} 个关节块 · "
                          f"超差 {len(res['over'])} 条 · 缺块 {len(res['missing'])} 个")
            offs = []
            for name, d in parsed.items():
                v = str(d.get("zeroOffset", "")).strip()
                if v:
                    offs.append((name, v))
            self.offsets.emit(offs)
            return ok, f"{len(parsed)} 个关节块"

        self._task("读取 YAML", work)

    def sync_params(self):
        def work():
            self.log.emit("INFO", "[CMD] " + JC.sync_cmd())
            rc, _ = self._sh_rc(JC.sync_cmd())
            ok = rc == 0
            self.log.emit("OK" if ok else "ERR",
                          f"[{'OK' if ok else 'ERR'}] 同步参数到全局（robotfull2robot.py）rc={rc}")
            return ok, "已同步"

        self._task("同步参数", work)

    # ---------------- 标零 / 验证 ----------------
    def _prepare_zeroing_sdk(self) -> tuple[bool, str]:
        """把 SDK 切到 `-c` 零位模式；已经是零位模式就直接放行。

        为什么必须切：`run.sh`（无参）是 run_mode=0，用 robotfull.yaml 的正常模式，
        由 sdk_autostart.service 开机自启；`run.sh -c` 才是 run_mode=2 的零位模式
        （先 rm robotfull_zeroing.yaml + zeroing.py --prepare，再用它启动主程序）。
        正常模式的 SDK 占着电控时，sdktools 只会回一句「SDK 运行中」就退出 ——
        现场看到的「点自动标零没反应/提示 sdk 运行中」就是这个原因。

        本函数只负责**切换**，不负责标零本身；调用方拿到 False 必须中止，不许硬跑。
        """
        # ① 已在零位模式？
        probe = self._sh(JC.sdk_main_lines_cmd())
        lines, probed = JC.parse_sdk_probe(probe)
        if not probed:
            self.log.emit("ERR", "[ERR] 无法探测 SDK 主程序（pgrep/ps 均不可用），已中止")
            return False, "探测 SDK 失败"
        if JC.is_zeroing_mode(lines):
            self.log.emit("OK", "[OK] SDK 已在 -c 零位模式，直接开始")
            return True, "已在零位模式"

        # ② 停掉当前 SDK：先停服务（该 unit 的 KillMode 默认 control-group，
        #    run.sh 与主程序会一起收掉），再按 PID 精确补刀
        rows_all, _ = JC.parse_sdk_probe(self._sh(JC.check_sdk_cmd()))
        groups = JC.classify_sdk_procs(rows_all, self.dir)
        pids = [JC.proc_pid(x) for key in ("sdk_c", "sdk_plain", "sdk_main")
                for x in groups.get(key, [])]
        pids = [p for p in pids if p]
        if pids:
            self.log.emit("WARN", f"[WARN] 当前 SDK 不是零位模式，先停止（{len(pids)} 个进程）")
        stop_cmd = JC.build_sdk_stop_cmd(pids)
        self.log.emit("INFO", "[CMD] " + stop_cmd)
        self._sh_rc(stop_cmd)

        left: list[str] = []
        for _ in range(10):
            time.sleep(0.8)
            l2, _ = JC.parse_sdk_probe(self._sh(JC.sdk_main_lines_cmd()))
            left = [x for x in l2 if JC.SDK_MAIN_NAME in x]
            if not left:
                break
        if left:
            self.log.emit("ERR", f"[ERR] SDK 主程序仍有 {len(left)} 个没退，未切零位模式：")
            for line in left[:4]:
                self.log.emit("ERR", "  " + line[:150])
            self.log.emit("ERR", "[ERR] 建议：先点「停止 SDK」，仍不行就按上面的 PID "
                                  "手工 sudo kill -9 后再重试")
            return False, "旧 SDK 未停掉"

        # ③ 以 -c 拉起零位模式
        self.log.emit("INFO", "[INFO] 以 -c（零位模式）重启 SDK …")
        self.log.emit("INFO", "[CMD] " + JC.sdk_zeroing_start_cmd(self._pwd()))
        self._sh_raw(JC.sdk_zeroing_start_cmd(self._pwd()))

        for i in range(45):
            time.sleep(1.0)
            l3, _ = JC.parse_sdk_probe(self._sh(JC.sdk_main_lines_cmd()))
            if JC.is_zeroing_mode(l3):
                self.log.emit("OK", f"[OK] SDK 已切到零位模式（约 {i + 1}s）")
                return True, "已切零位模式"
            if i >= 6:
                # 起不来就别干等到超时：读日志、给归因、立刻中止
                tail = self._sh(JC.zeroing_log_tail_cmd(15))
                hint = JC.zeroing_switch_hint(tail)
                if hint and not any(JC.SDK_MAIN_NAME in str(x) for x in l3):
                    self.log.emit("ERR", "[ERR] 零位模式没起来，启动日志末尾：")
                    for line in (tail or "").splitlines()[-10:]:
                        self.log.emit("ERR", "  " + line[:160])
                    self.log.emit("ERR", "[ERR] 建议：" + hint)
                    return False, "零位模式启动失败"

        tail = self._sh(JC.zeroing_log_tail_cmd(15))
        self.log.emit("ERR", "[ERR] 45s 内未看到零位模式主程序，启动日志末尾：")
        for line in (tail or "").splitlines()[-10:]:
            self.log.emit("ERR", "  " + line[:160])
        hint = JC.zeroing_switch_hint(tail)
        if hint:
            self.log.emit("ERR", "[ERR] 建议：" + hint)
        return False, "零位模式超时"

    def zero(self, joint_ids, model: str = "", sdk341: bool = False):
        def work():
            ids = JC.order_selected(model, joint_ids)
            if not ids:
                self.log.emit("ERR", "[ERR] 没有可下发的关节编号（先在第 3 步勾选）")
                return False, "未选关节"
            ok, msg = self._prepare_zeroing_sdk()
            if not ok:
                return False, f"SDK 未切零位模式：{msg}"
            cmd = JC.auto_zero_cmd(ids, model, sdk341)
            self.log.emit("INFO", f"[INFO] 自动标零 · {len(ids.split(','))} 个关节 · -m 6")
            self.log.emit("INFO", "[CMD] " + cmd)
            rc, text = self._stream(cmd)
            ok = rc == 0
            self.log.emit("OK" if ok else "ERR",
                          f"[{'OK' if ok else 'ERR'}] 自动标零结束 rc={rc}"
                          + ("" if rc is not None else "（未取到退出码，按失败处理）"))
            return ok, f"{len(ids.split(','))} 个关节"

        self._task("自动标零", work)

    def manual_zero(self, joint_ids, model: str = "", sdk341: bool = False,
                    save: bool = True):
        """-m 4：手动标零（现场手册里「人工把关节掰到最大/最小」那一步）。"""
        def work():
            ids = JC.order_selected(model, joint_ids)
            if not ids:
                self.log.emit("ERR", "[ERR] 没有可下发的关节编号（先勾选关节）")
                return False, "未选关节"
            ok, msg = self._prepare_zeroing_sdk()
            if not ok:
                return False, f"SDK 未切零位模式：{msg}"
            cmd = JC.manual_zero_cmd(ids, model, sdk341, save)
            self.log.emit("INFO", f"[INFO] 手动标零 · {len(ids.split(','))} 个关节 · -m 4"
                                  + ("（带 --save）" if save else "（试跑，不落盘）"))
            self.log.emit("INFO", "[CMD] " + cmd)
            rc, _text = self._stream(cmd)
            ok = rc == 0
            self.log.emit("OK" if ok else "ERR",
                          f"[{'OK' if ok else 'ERR'}] 手动标零结束 rc={rc}"
                          + ("" if rc is not None else "（未取到退出码，按失败处理）"))
            return ok, f"{len(ids.split(','))} 个关节"

        self._task("手动标零", work)

    def verify(self, joint_ids, model: str = "", sdk341: bool = False):
        def work():
            ids = JC.order_selected(model, joint_ids)
            if not ids:
                self.log.emit("ERR", "[ERR] 没有可下发的关节编号")
                return False, "未选关节"
            ok, msg = self._prepare_zeroing_sdk()
            if not ok:
                return False, f"SDK 未切零位模式：{msg}"
            cmd = JC.verify_cmd(ids, model, sdk341)
            self.log.emit("INFO", f"[INFO] 验证 · {len(ids.split(','))} 个关节 · -m 5")
            self.log.emit("INFO", "[CMD] " + cmd)
            rc, _text = self._stream(cmd)
            ok = rc == 0
            self.log.emit("OK" if ok else "ERR",
                          f"[{'OK' if ok else 'ERR'}] 验证结束 rc={rc}"
                          + ("" if rc is not None else "（未取到退出码，按失败处理）"))
            return ok, f"{len(ids.split(','))} 个关节"

        self._task("验证", work)
