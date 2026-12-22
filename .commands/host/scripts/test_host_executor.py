"""host_executor.py 单测: 命令构造/元字符拒绝 / 环境清理与标记注入 / cwd 根包含与 realpath / 日志落盘 / 整棵进程树硬超时强杀 / 归属查询 / Win32 失败分支。

## 测试计划
- test_build_commands                               Windows 命令行引用(空参数/空格/尾部反斜杠)与缺 commands.cmd/bad_args 报错; 非 Windows argv
- test_cmd_quote_arg_rules                          cmd 引用规则: 拒绝内嵌双引号/元字符/换行; 尾部反斜杠翻倍
- test_cmd_args_forbidden_data_driven               含 " & | < > ^ % ! 换行的 args/task 被拒绝(协议层不可改, 执行器双重拒绝); 安全参数生成可被 cmd 解析的命令行
- test_cmd_args_end_to_end_windows                  Windows 真实探测脚本验证含空格/逗号分号/尾部反斜杠/中文参数被 cmd 正确解析且无副作用
- test_trusted_cmd_ignores_comspec                  污染 COMSPEC/SystemRoot 不影响可信 cmd.exe 选择(固定系统目录 cmd.exe)
- test_trusted_cmd_fallback_requires_absolute_isfile 系统目录 API 失败回退固定 System32 绝对路径并校验 isfile; 均不可得抛 cmd_unavailable; 不返回裸相对名
- test_sanitize_environment_cleans_relative_paths   清 =C:/PWD/OLDPWD/CD/INIT_CWD/相对 PATH 项/相对值/旧 COMMANDS_HOST_*; 注入 JOB/SESSION 标记; job_id 控制字符拒绝
- test_tail_log                                     默认 40 行 / 自定义行数 / 字节上限截尾 / 缺失或目录返回空
- test_input_validation                            非 dict/非法 cwd/task/args(含 falsy 非列表)/timeout/root; 缺 commands.cmd; 相对 cwd 拒绝
- test_cwd_containment_and_realpath_escape         cwd 越出 root、.. 逃逸、符号链接 cwd/commands.cmd 逃逸均被拒; 根内子目录缺 commands.cmd 报错
- test_execute_success_env_markers_and_cwd          真实执行: cwd 切到 clone、"/run" "/task" 与含空格中文参数、环境标记与清理、日志 UTF-8 落盘、rc=0 -> done
- test_execute_nonzero_rc                           非零退出码 -> failed + rc
- test_log_path_sanitized                           恶意 job id 不会目录穿越出 logs 目录
- test_concurrent_jobs_logs_isolated                并发作业日志句柄互不串写(继承位串行化)
- test_timeout_kills_process_tree                   超时强杀整棵进程树(helper 起的孙进程也被杀, pid 不再存活); 超时预算宽松到能覆盖高负载下两级 python 启动
- test_job_max_seconds_hard_cap                     job_max_seconds 硬上限(无 timeout / timeout 更大时仍按上限强杀), 更小 timeout 生效
- test_posix_bounded_wait_after_kill                POSIX 执行路径打桩: 超时后两次有限等待仍超时则按 timed_out 返回且 rc=-1/error=wait_timeout_after_kill, 不无限阻塞
- test_kill_group_tolerates_errors                  _kill_group 吞 ProcessLookupError/PermissionError/OSError 不抛错
- test_ownership_logic_with_fake_job_cross_platform process_in_any_job 决策逻辑(跨平台打桩): 正确创建时间命中、错创建时间/created<=0/非成员/非法 pid 拒绝、非 Windows 恒 False
- test_win32_failure_spawn_failed                   启动失败: spawn_failed, Job 关闭、active 无残留、日志关闭
- test_win32_failure_job_assign_failed              Job 加入失败: job_assign_failed, 挂起进程被 TerminateProcess, 句柄/Job/日志清理, active 无残留
- test_win32_failure_resume_failed                  ResumeThread 失败: resume_failed, 进程/线程句柄清理, active 无残留
- test_win32_failure_wait_failed                    WaitForSingleObject 失败: wait_failed, 进程句柄/Job/日志清理, active 无残留
- test_win32_residual_descendants_terminated_on_exit 跨平台打桩: 主进程退出后 Job 仍有残留进程时 TerminateJobObject 清理; close 记录 KILL_ON_JOB_CLOSE 语义成员
- test_windows_job_object_and_ownership            Windows: JobObject 限位 KILL_ON_JOB_CLOSE/空进程表/关闭幂等; 运行中进程树归属 True、created<=0/错创建时间 False、无关进程 False、结束后 False
- test_windows_process_creation_time               Windows: 创建时间可读且稳定, 非法 pid 返回 None
- test_non_windows_degradation                     非 Windows: JobObject 抛 OSError, process_creation_time None, process_in_any_job 恒 False
- test_posix_timeout_kills_process_group            非 Windows 真实超时: 杀整组(含忽略 SIGTERM 的孙进程)并标 timed_out
- test_posix_setsid_descendant_escapes_group       非 Windows: setsid 后代脱离进程组存活(进程组隔离不等于进程树隔离, 降级边界)
- test_cancel_job_windows_kills_process_tree       Windows: cancel_job 强杀父子进程树并打标记, 返回 cancelled/error/timed_out=False, _active 清空
- test_cancel_job_posix_kills_process_group        非 Windows: cancel_job 杀整组, 返回 cancelled/error/timed_out=False, _active 清空
- test_cancel_job_missing_and_failure_rolls_back   无活跃句柄返回 False; Win terminate/POSIX killpg 失败与缺 Job 句柄(cancel_unavailable)均回退标记并上抛
- test_cancel_flag_priority_over_timeout_and_rc    跨平台打桩: cancel 标记优先于自然结束/硬超时裁决
- test_cancel_flag_priority_windows_stub           Windows 打桩: cancel 标记优先于 timed_out 与非 0 rc 裁决
- test_cancel_job_posix_reaped_pid_no_killpg       POSIX: 主进程已回收(proc.poll()非 None)/killpg 竞态 ProcessLookupError 时不发(或视为)误杀, 清标记返回 False
"""
from __future__ import annotations

import ctypes
import json
import os
import shutil
import signal
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

SCRIPTS_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPTS_DIR))

import host_executor as hx  # noqa: E402

IS_WINDOWS = hx.IS_WINDOWS

# 进程树强杀用例的启动预算: helper 先起孙进程再写两份 pid, Win32 两级 python + cmd.exe
# 冷启动在满载机器(守护进程作业 + xdist 并发)上可达数秒; 超时窗口太小会让进程在写完
# pid 前就被强杀, 造成 wait_pid_files 假红。拉长窗口后仍严格验「超时即杀、pid 不再存活」。
TREE_JOB_TIMEOUT_SECONDS = 10.0
TREE_PID_WAIT_SECONDS = 20.0
TREE_WALL_CAP_SECONDS = 20.0


def _rmtree_with_retry(path: Path, deadline_s: float = 5.0) -> None:
    """删临时目录, 对 WinError 32(共享冲突)做有界指数退避重试。

    真因不是产品缺陷: _execute_windows 的 finally 已经 close 了 log_file, 进程树也确认已死, 但
    cmd.exe 那一层对 stdout 句柄的释放比 python 子进程晚一小口, 一次性 rmtree 会撞共享冲突。
    超过 deadline 仍失败就原样抛出 —— 漏句柄必须可见, 不用 ignore_cleanup_errors 掩盖。
    """
    deadline = time.monotonic() + deadline_s
    delay = 0.05
    while True:
        try:
            shutil.rmtree(path)
            return
        except FileNotFoundError:
            return
        except PermissionError:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise
            time.sleep(min(delay, remaining))
            delay = min(delay * 2, 0.8)

ECHO_HELPER = r'''
import json, os, sys
raw = sys.argv[1:]
data = {
    "raw_args": raw,
    "cwd": os.getcwd(),
    "job": os.environ.get("COMMANDS_HOST_JOB"),
    "session": os.environ.get("COMMANDS_HOST_SESSION"),
    "rel_var": os.environ.get("REL_VAR"),
    "pwd": os.environ.get("PWD"),
    "oldpwd": os.environ.get("OLDPWD"),
    "old_marker": os.environ.get("COMMANDS_HOST_OTHER"),
    "dot_in_path": any(
        (not e.strip()) or e.strip() in (".", "..") or not os.path.isabs(e.strip())
        for e in os.environ.get("PATH", "").split(os.pathsep)
    ),
    "virtual_env": os.environ.get("VIRTUAL_ENV"),
    "unicode": os.environ.get("UNI_VAR"),
}
print(json.dumps(data, ensure_ascii=True))
print("\u4e2d\u6587\u8f93\u51fa")
'''

NONZERO_HELPER = "import sys\nsys.exit(3)\n"

SLEEP_HELPER = "import time\ntime.sleep(30)\n"

PRINT_HELPER = r'''
import sys
raw = sys.argv[1:]
print("FROM-HELPER:" + raw[2])
'''

LOG_HELPER = r'''
import sys, time
raw = sys.argv[1:]
marker = raw[2]
time.sleep(0.15)
for i in range(3):
    print("MARKER:" + marker + ":" + str(i), flush=True)
    time.sleep(0.03)
'''

CHILD_CODE = r'''
import os, sys, time
with open(sys.argv[1], "w", encoding="utf-8") as fh:
    fh.write(str(os.getpid()))
time.sleep(30)
'''

TREE_HELPER = r'''
import os, subprocess, sys, time
raw = sys.argv[1:]
args = raw[2:]
child_script, child_pid_file, parent_pid_file = args[0], args[1], args[2]
release_file = args[3] if len(args) > 3 else ""
subprocess.Popen([sys.executable, child_script, child_pid_file])
with open(parent_pid_file, "w", encoding="utf-8") as fh:
    fh.write(str(os.getpid()))
deadline = time.time() + 30
while time.time() < deadline:
    if release_file and os.path.exists(release_file):
        break
    time.sleep(0.05)
'''

POSIX_SIGTERM_IGNORE_CHILD = r'''
import os, signal, sys, time
signal.signal(signal.SIGTERM, signal.SIG_IGN)
with open(sys.argv[1], "w", encoding="utf-8") as fh:
    fh.write(str(os.getpid()))
time.sleep(30)
'''

POSIX_TREE_HELPER = r'''
import os, subprocess, sys, time
raw = sys.argv[1:]
args = raw[2:]
child_script, child_pid_file, parent_pid_file = args[0], args[1], args[2]
subprocess.Popen([sys.executable, child_script, child_pid_file])
with open(parent_pid_file, "w", encoding="utf-8") as fh:
    fh.write(str(os.getpid()))
time.sleep(30)
'''

POSIX_SETSID_HELPER = r'''
import os, subprocess, sys, time
raw = sys.argv[1:]
args = raw[2:]
child_script, child_pid_file, parent_pid_file = args[0], args[1], args[2]
subprocess.Popen([sys.executable, child_script, child_pid_file], start_new_session=True)
with open(parent_pid_file, "w", encoding="utf-8") as fh:
    fh.write(str(os.getpid()))
time.sleep(30)
'''


def _pid_alive(pid: int) -> bool:
    if IS_WINDOWS:
        from ctypes import wintypes

        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
        k32.OpenProcess.restype = wintypes.HANDLE
        k32.GetExitCodeProcess.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
        k32.GetExitCodeProcess.restype = wintypes.BOOL
        k32.CloseHandle.argtypes = [wintypes.HANDLE]
        handle = k32.OpenProcess(0x1000, False, int(pid))
        if not handle:
            return False
        try:
            code = wintypes.DWORD(0)
            if not k32.GetExitCodeProcess(handle, ctypes.byref(code)):
                return False
            return code.value == 259  # STILL_ACTIVE
        finally:
            k32.CloseHandle(handle)
    try:
        os.kill(int(pid), 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return False
    return True


class ExecutorTestBase(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="host-executor-test-"))
        self.addCleanup(_rmtree_with_retry, self.tmp)

    def make_clone(self, name: str, helper_code: str) -> Path:
        root = self.tmp / name
        (root / ".commands").mkdir(parents=True, exist_ok=True)
        helper = root / "helper.py"
        helper.write_text(helper_code, encoding="utf-8")
        if IS_WINDOWS:
            script = f'@echo off\r\n"{sys.executable}" "{helper}" %*\r\n'
        else:
            script = f'#!/bin/sh\nexec "{sys.executable}" "{helper}" "$@"\n'
        (root / "commands.cmd").write_text(script, encoding="utf-8")
        return root

    def make_executor(self, root: Path, **kwargs) -> hx.JobExecutor:
        kwargs.setdefault("base_env", dict(os.environ))
        return hx.JobExecutor(self.tmp / "logs", **kwargs)

    def make_job(self, root: Path, *, job_id="K7M2-X9QD", session_id="sess-42", task="test.full", args=(), root_override=None):
        return {
            "id": job_id, "session_id": session_id, "root": str(root_override if root_override is not None else root),
            "cwd": str(root), "task": task, "args": list(args),
        }

    def run_in_thread(self, fn):
        box = {}

        def target():
            try:
                box["result"] = fn()
            except BaseException as exc:  # noqa: BLE001
                box["error"] = exc

        thread = threading.Thread(target=target, daemon=True)
        thread.start()
        return thread, box

    def join_box(self, thread, box, timeout=20.0):
        thread.join(timeout=timeout)
        if thread.is_alive():
            self.fail(f"作业线程在 {timeout}s 内未结束")
        if "error" in box:
            raise box["error"]
        return box.get("result")

    def wait_pid_files(self, paths, timeout=10.0):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            values = []
            ready = True
            for path in paths:
                try:
                    text = Path(path).read_text(encoding="utf-8").strip()
                except OSError:
                    ready = False
                    break
                if not text:
                    ready = False
                    break
                values.append(int(text))
            if ready and len(values) == len(paths):
                return values
            time.sleep(0.03)
        self.fail(f"子进程未在 {timeout}s 内写入 pid 文件: {paths}")

    def wait_pids_dead(self, pids, timeout=8.0):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if not any(_pid_alive(pid) for pid in pids):
                return
            time.sleep(0.05)
        alive = [pid for pid in pids if _pid_alive(pid)]
        self.fail(f"进程未被清理: {alive}")


class BuildAndEnvTest(ExecutorTestBase):
    def test_build_commands(self):
        root = self.make_clone("clone with space", ECHO_HELPER)
        app, cmdline = hx.build_windows_command(root, "test.full", ["--x", "hello world", "\u503c \u5e26\u7a7a\u683c", "C:\\dir with space\\"])
        self.assertEqual(os.path.basename(app).lower(), "cmd.exe")
        self.assertIn("/d /s /c", cmdline)
        self.assertIn(f'""{root / "commands.cmd"}"', cmdline)
        self.assertIn('"run" "test.full"', cmdline)
        self.assertIn('"hello world"', cmdline)
        # 尾部反斜杠按 MS C 运行时规则翻倍, 防止闭合引号被转义
        self.assertIn('"C:\\dir with space\\\\"', cmdline)
        app2, cmdline2 = hx.build_windows_command(root, "t", [])
        self.assertIn('"run" "t"', cmdline2)
        self.assertEqual(app2, app)
        empty = self.tmp / "empty-clone"
        empty.mkdir()
        with self.assertRaises(hx.ExecutionError) as ctx:
            hx.build_windows_command(empty, "t", [])
        self.assertEqual(ctx.exception.code, "missing_commands_cmd")
        with self.assertRaises(hx.ExecutionError) as ctx:
            hx.build_windows_command(root, "t", "not-a-list")
        self.assertEqual(ctx.exception.code, "bad_args")
        with self.assertRaises(hx.ExecutionError) as ctx:
            hx.build_windows_command(root, "t", ["ok", 1])
        self.assertEqual(ctx.exception.code, "bad_args")
        if not IS_WINDOWS and os.path.exists("/bin/sh"):
            argv = hx.build_argv(root, "test.full", ["--x", "y"])
            self.assertEqual(argv, ["/bin/sh", str(root / "commands.cmd"), "run", "test.full", "--x", "y"])
        with self.assertRaises(hx.ExecutionError) as ctx:
            hx.build_argv(empty, "t", [])
        expected = "unsupported_os" if not IS_WINDOWS and not os.path.exists("/bin/sh") else "missing_commands_cmd"
        self.assertEqual(ctx.exception.code, expected)

    def test_cmd_quote_arg_rules(self):
        self.assertEqual(hx._cmd_quote_arg(""), '""')
        self.assertEqual(hx._cmd_quote_arg("hello world"), '"hello world"')
        self.assertEqual(hx._cmd_quote_arg("a=b,c;d"), '"a=b,c;d"')
        self.assertEqual(hx._cmd_quote_arg("C:\\dir\\"), '"C:\\dir\\\\"')
        self.assertEqual(hx._cmd_quote_arg("C:\\dir\\\\"), '"C:\\dir\\\\\\\\"')
        self.assertEqual(hx._cmd_quote_arg("plain"), '"plain"')
        for bad in ('say"hi', "a&b", "a|b", "a<b", "a>b", "a^b", "%PATH%", "a!b", "a\nb", "a\rb", "a\x00b", "a\tb"):
            with self.assertRaises(hx.ExecutionError, msg=repr(bad)) as ctx:
                hx._cmd_quote_arg(bad)
            self.assertEqual(ctx.exception.code, "bad_args")

    def test_cmd_args_forbidden_data_driven(self):
        root = self.make_clone("clone-inject", PRINT_HELPER)
        ex = self.make_executor(root)
        forbidden_args = [
            'a"b', "a&b", "a|b", "a<b", "a>b", "a^b", "%PATH%", "a!b", "a\nb", "a\rb", "a\x00b", "a\tb",
            '" & calc & "', "x%COMSPEC%y", "line1\r\nline2",
        ]
        for bad in forbidden_args:
            with self.assertRaises(hx.ExecutionError, msg=repr(bad)) as ctx:
                hx.build_windows_command(root, "test.full", [bad])
            self.assertEqual(ctx.exception.code, "bad_args")
            with self.assertRaises(hx.ExecutionError, msg=repr(bad)) as ctx:
                ex.run_job(self.make_job(root, args=[bad]))
            self.assertEqual(ctx.exception.code, "bad_args")
        forbidden_tasks = ["t&calc", "t|calc", "t<in", "t>out", "t^x", 't"x', "t%PATH%", "t!x", "t\nx", "t\rx", "t\x00x", "t\tx"]
        for bad_task in forbidden_tasks:
            with self.assertRaises(hx.ExecutionError, msg=repr(bad_task)) as ctx:
                hx.build_windows_command(root, bad_task, [])
            self.assertEqual(ctx.exception.code, "bad_task")
            with self.assertRaises(hx.ExecutionError, msg=repr(bad_task)) as ctx:
                ex.run_job(self.make_job(root, task=bad_task))
            self.assertEqual(ctx.exception.code, "bad_task")
        # 拒绝发生在启动前: 没有日志/没有作业记录性副作用
        self.assertEqual(list((self.tmp / "logs").glob("*.log")) if (self.tmp / "logs").exists() else [], [])
        # 安全字符: 引号内空格/中文/尾部反斜杠/等号分号可生成命令行
        app, cmdline = hx.build_windows_command(root, "test.full", ["ok", "值 带空格", "C:\\dir\\", "a=b;c,d"])
        self.assertIn('"ok" "\u503c \u5e26\u7a7a\u683c" "C:\\dir\\\\" "a=b;c,d"', cmdline)
        self.assertTrue(app)

    @unittest.skipUnless(IS_WINDOWS, "Windows 上真实 cmd.exe 探测脚本端到端")
    def test_cmd_args_end_to_end_windows(self):
        root = self.make_clone("clone-e2e-args", ECHO_HELPER)
        ex = self.make_executor(root)
        probe_args = ["hello world", "a=b,c;d", "C:\\dir with space\\", "\u4e2d\u6587 \u53c2\u6570", "C:\\dir\\\\"]
        outcome = ex.run_job(self.make_job(root, task="custom.task", args=probe_args))
        self.assertEqual(outcome["status"], "done", outcome)
        self.assertEqual(outcome["rc"], 0)
        log_text = Path(outcome["log_path"]).read_text(encoding="utf-8", errors="replace")
        json_lines = [line for line in log_text.splitlines() if line.startswith("{")]
        self.assertEqual(len(json_lines), 1, log_text)
        data = json.loads(json_lines[0])
        self.assertEqual(data["raw_args"], ["run", "custom.task", *probe_args])
        self.assertEqual(data["job"], "K7M2-X9QD")
        self.assertNotIn("FROM-HELPER", log_text)

    def test_trusted_cmd_ignores_comspec(self):
        root = self.make_clone("clone-comspec", PRINT_HELPER)
        fake_dir = self.tmp / "fake-system"
        fake_dir.mkdir()
        fake_cmd = fake_dir / "cmd.exe"
        fake_cmd.write_bytes(b"MZ fake")
        with mock.patch.dict(os.environ, {"COMSPEC": str(fake_cmd), "SystemRoot": str(fake_dir)}):
            app, cmdline = hx.build_windows_command(root, "t", [])
        self.assertNotEqual(os.path.normcase(app), os.path.normcase(str(fake_cmd)))
        self.assertNotIn(str(fake_cmd), cmdline)
        if IS_WINDOWS:
            self.assertTrue(os.path.isabs(app))
            self.assertTrue(os.path.isfile(app), app)
            comps = [part.lower() for part in Path(app).parts]
            self.assertTrue(any(part in ("system32", "syswow64") for part in comps), app)
        else:
            # 非 Windows 仅命令构造单测: 返回固定绝对路径常量, 不是 PATH 可解析的裸相对名
            self.assertEqual(app, hx._FIXED_CMD_EXE_FALLBACK)
            self.assertTrue(os.path.isabs(app))

    def test_trusted_cmd_fallback_requires_absolute_isfile(self):
        class _SysApi:
            def __init__(self, value):
                self.value = value

            def GetSystemDirectoryW(self, buf, size):
                if self.value is None:
                    return 0
                buf.value = self.value
                return len(self.value) + 1

        # 1) 系统目录 API 正常: 返回 <sys_dir>/cmd.exe 且必须存在
        sys_dir = self.tmp / "sys32-ok"
        sys_dir.mkdir()
        real_cmd = sys_dir / "cmd.exe"
        real_cmd.write_bytes(b"MZ")
        with mock.patch.object(hx, "IS_WINDOWS", True), \
                mock.patch.object(hx, "_k32", _SysApi(str(sys_dir)), create=True):
            self.assertEqual(os.path.normcase(hx._trusted_cmd_exe()), os.path.normcase(str(real_cmd)))
        # 2) API 失败 -> 固定绝对路径兜底, 仍校验 isfile
        fallback_dir = self.tmp / "fixed-system32"
        fallback_dir.mkdir()
        fallback_cmd = fallback_dir / "cmd.exe"
        fallback_cmd.write_bytes(b"MZ")
        with mock.patch.object(hx, "IS_WINDOWS", True), \
                mock.patch.object(hx, "_k32", _SysApi(None), create=True), \
                mock.patch.object(hx, "_FIXED_CMD_EXE_FALLBACK", str(fallback_cmd)):
            got = hx._trusted_cmd_exe()
        self.assertEqual(os.path.normcase(got), os.path.normcase(str(fallback_cmd)))
        self.assertTrue(os.path.isabs(got))
        # 3) API 返回不存在 cmd.exe 的目录 -> 回退固定路径
        empty_dir = self.tmp / "sys32-empty"
        empty_dir.mkdir()
        with mock.patch.object(hx, "IS_WINDOWS", True), \
                mock.patch.object(hx, "_k32", _SysApi(str(empty_dir)), create=True), \
                mock.patch.object(hx, "_FIXED_CMD_EXE_FALLBACK", str(fallback_cmd)):
            self.assertEqual(os.path.normcase(hx._trusted_cmd_exe()), os.path.normcase(str(fallback_cmd)))
        # 4) API 与固定路径都不可得 -> 抛 ExecutionError(cmd_unavailable), 绝不返回裸相对名
        missing = self.tmp / "missing-system32" / "cmd.exe"
        with mock.patch.object(hx, "IS_WINDOWS", True), \
                mock.patch.object(hx, "_k32", _SysApi(str(empty_dir)), create=True), \
                mock.patch.object(hx, "_FIXED_CMD_EXE_FALLBACK", str(missing)):
            with self.assertRaises(hx.ExecutionError) as ctx:
                hx._trusted_cmd_exe()
        self.assertEqual(ctx.exception.code, "cmd_unavailable")

    def test_sanitize_environment_cleans_relative_paths(self):
        abs_dir = str(self.tmp / "abs dir")
        base = {
            "PATH": f"{abs_dir}{os.pathsep}.{os.pathsep}rel{os.pathsep}..{os.sep}up",
            "PYTHONPATH": f".{os.pathsep}{abs_dir}{os.pathsep}relative/bin",
            "NODE_PATH": "only/relative",
            "PWD": "/old", "OLDPWD": "/old2", "CD": "x", "INIT_CWD": "y",
            "REL_DOT": ".", "REL_DOTDOT": "..", "REL_DOTSLASH": "./x", "REL_UPSLASH": "../y",
            "REL_DOTBACK": ".\\x", "REL_UPBACK": "..\\y",
            "REL_PLAIN": "dir/file", "REL_BACK": "dir\\file",
            "KEEP_PLAIN": "ok", "KEEP_TASK": "test.full", "KEEP_URL": "https://example.com/a/b",
            "KEEP_FLAG": "-x/foo", "EMPTY": "", "UNI": "\U0001f600\u4e2d\u6587",
            "VIRTUAL_ENV": "relative/venv", "CONDA_PREFIX": abs_dir, "TEMP": abs_dir,
            "TMPDIR": "rel/tmp", "UV_CACHE_DIR": abs_dir, "XDG_CACHE_HOME": "rel/cache",
            "=C:": str(self.tmp), "=D:": "/d", "COMMANDS_HOST_JOB": "OLD",
            "COMMANDS_HOST_FOO": "bar", "COMMANDS_HOST_SESSION": "OLD-SESS",
            "VALUE_WITH_NUL": "bad\x00value", "NUMVAL": 5,
        }
        result = hx.sanitize_environment(base, job_id="K7M2-X9QD", session_id="sess-1")
        self.assertEqual(result["PATH"].split(os.pathsep), [abs_dir])
        self.assertEqual(result["PYTHONPATH"], abs_dir)
        self.assertNotIn("NODE_PATH", result)
        for dropped in ("PWD", "OLDPWD", "CD", "INIT_CWD", "REL_DOT", "REL_DOTDOT", "REL_DOTSLASH",
                        "REL_UPSLASH", "REL_DOTBACK", "REL_UPBACK", "REL_PLAIN", "REL_BACK",
                        "VIRTUAL_ENV", "TMPDIR", "XDG_CACHE_HOME", "VALUE_WITH_NUL", "NUMVAL",
                        "=C:", "=D:", "COMMANDS_HOST_FOO"):
            self.assertNotIn(dropped, result, dropped)
        self.assertEqual(result["KEEP_PLAIN"], "ok")
        self.assertEqual(result["KEEP_TASK"], "test.full")
        self.assertEqual(result["KEEP_URL"], "https://example.com/a/b")
        self.assertEqual(result["KEEP_FLAG"], "-x/foo")
        self.assertEqual(result["EMPTY"], "")
        self.assertEqual(result["UNI"], "\U0001f600\u4e2d\u6587")
        self.assertEqual(result["CONDA_PREFIX"], abs_dir)
        self.assertEqual(result["TEMP"], abs_dir)
        self.assertEqual(result["UV_CACHE_DIR"], abs_dir)
        self.assertEqual(result["COMMANDS_HOST_JOB"], "K7M2-X9QD")
        self.assertEqual(result["COMMANDS_HOST_SESSION"], "sess-1")
        # 作业不继承调用方环境, 索引镜像差异会让 uv 重写 uv.lock(实测 864 行), 故作业冻结锁文件。
        # 用轻的 --frozen(只管不写); 更强的 --locked 在本机会因锁内索引与实际配置不符而全挂,
        # 且两者互斥, 所以 base_env 里的 UV_LOCKED 必须被摘掉
        self.assertEqual(result["UV_FROZEN"], "1")
        self.assertNotIn("UV_LOCKED", result)
        overridden = hx.sanitize_environment({"UV_FROZEN": "0", "UV_LOCKED": "1"}, job_id="J2")
        self.assertEqual(overridden["UV_FROZEN"], "1", "base_env 里的 UV_FROZEN 不得把作业翻回非冻结")
        self.assertNotIn("UV_LOCKED", overridden, "UV_LOCKED 与 UV_FROZEN 互斥, 必须摘掉")
        self.assertFalse(any("=" in key for key in result))
        no_sess = hx.sanitize_environment({"PWD": "/old", "PATH": abs_dir}, job_id="J1", session_id=None)
        self.assertEqual(no_sess["COMMANDS_HOST_JOB"], "J1")
        self.assertNotIn("COMMANDS_HOST_SESSION", no_sess)
        self.assertNotIn("COMMANDS_HOST_SESSION", hx.sanitize_environment({}, job_id="J1", session_id=""))
        # job_id 非法值: 空/None/超长/控制字符(\x00 \r \n) 均 bad_marker
        for bad_job in ("", None, "x" * (hx.MAX_MARKER_VALUE_LEN + 1), "a\nb", "a\rb", "a\x00b"):
            with self.assertRaises(hx.ExecutionError, msg=repr(bad_job)) as ctx:
                hx.sanitize_environment({}, job_id=bad_job)
            self.assertEqual(ctx.exception.code, "bad_marker")
        for bad_sess in ("a\nb", "a\rb", "a\x00b", "x" * (hx.MAX_MARKER_VALUE_LEN + 1)):
            with self.assertRaises(hx.ExecutionError) as ctx:
                hx.sanitize_environment({}, job_id="J1", session_id=bad_sess)
            self.assertEqual(ctx.exception.code, "bad_marker")
        self.assertTrue(hx.looks_like_relative_path("./x"))
        self.assertTrue(hx.looks_like_relative_path("..\\x"))
        self.assertTrue(hx.looks_like_relative_path("."))
        self.assertTrue(hx.looks_like_relative_path("dir/file"))
        self.assertFalse(hx.looks_like_relative_path("https://example.com/a"))
        self.assertFalse(hx.looks_like_relative_path("-x/foo"))
        self.assertFalse(hx.looks_like_relative_path("plain"))
        self.assertFalse(hx.looks_like_relative_path(123))
        if IS_WINDOWS:
            self.assertTrue(hx.looks_like_relative_path("C:foo"))
            self.assertTrue(hx.looks_like_relative_path("\\foo"))
            self.assertFalse(hx.looks_like_relative_path("C:\\foo\\bar"))
            self.assertFalse(hx.looks_like_relative_path("\\\\server\\share\\x"))
            win = hx.sanitize_environment(
                {"Path": f"{abs_dir};relative\\bin;;{abs_dir}", "TEMP": "C:relative"},
                job_id="J2", session_id=None,
            )
            self.assertEqual(win["Path"].split(os.pathsep), [abs_dir, abs_dir])
            self.assertNotIn("TEMP", win)
        else:
            self.assertFalse(hx.looks_like_relative_path("C:foo"))
            self.assertFalse(hx.looks_like_relative_path("/abs/path"))

    def test_tail_log(self):
        log = self.tmp / "tail.log"
        lines = [f"line-{i}" for i in range(1, 61)]
        log.write_text("\n".join(lines) + "\n", encoding="utf-8")
        self.assertEqual(hx.tail_log(log), "\n".join(lines[-40:]))
        self.assertEqual(hx.tail_log(log, max_lines=5), "\n".join(lines[-5:]))
        self.assertEqual(hx.tail_log(log, max_lines=0), "\n".join(lines))
        self.assertEqual(hx.tail_log(self.tmp / "missing.log"), "")
        self.assertEqual(hx.tail_log(self.tmp), "")
        big = self.tmp / "big.log"
        big_lines = [f"{i:04d}-" + ("x" * 96) for i in range(100)]
        big.write_text("\n".join(big_lines) + "\n", encoding="utf-8")
        tail = hx.tail_log(big, max_lines=0, max_bytes=500)
        self.assertIn(big_lines[-1], tail)
        self.assertNotIn(big_lines[0], tail)
        self.assertLessEqual(len(tail.splitlines()), 6)
        binary = self.tmp / "binary.log"
        binary.write_bytes(b"\xff\xfeabc\nXYZ\n")
        self.assertIn("XYZ", hx.tail_log(binary))

    def test_input_validation(self):
        root = self.make_clone("clone-valid", PRINT_HELPER)
        with self.assertRaises(ValueError):
            hx.JobExecutor(self.tmp / "logs", job_max_seconds=0)
        with self.assertRaises(ValueError):
            hx.JobExecutor(self.tmp / "logs", job_max_seconds=float("inf"))
        with self.assertRaises(ValueError):
            hx.JobExecutor(self.tmp / "logs", job_max_seconds=True)
        with self.assertRaises(ValueError):
            hx.JobExecutor(self.tmp / "logs", base_env=["not", "dict"])
        ex = self.make_executor(root)
        with self.assertRaises(hx.ExecutionError) as ctx:
            ex.run_job("not-a-dict")
        self.assertEqual(ctx.exception.code, "bad_job")
        for bad_cwd in (None, "", "   ", "bad\ncwd", "relative/path", str(self.tmp / "missing-dir")):
            with self.assertRaises(hx.ExecutionError, msg=repr(bad_cwd)) as ctx:
                ex.run_job({"id": "AAAA-BBBB", "root": str(root), "cwd": bad_cwd, "task": "t", "args": []})
            self.assertEqual(ctx.exception.code, "bad_cwd")
        if not IS_WINDOWS:
            with self.assertRaises(hx.ExecutionError) as ctx:
                ex.run_job({"id": "AAAA-BBBB", "root": str(root), "cwd": r"C:\clone\path", "task": "t", "args": []})
            self.assertEqual(ctx.exception.code, "bad_cwd")
        for bad_task in (None, "", "  ", "bad\ttask", "bad\ntask", "bad\rcmd", 5):
            with self.assertRaises(hx.ExecutionError, msg=repr(bad_task)) as ctx:
                ex.run_job({"id": "AAAA-BBBB", "cwd": str(root), "task": bad_task, "args": []})
            self.assertEqual(ctx.exception.code, "bad_task")
        # args: falsy 非列表值不得被 or [] 吞掉; 元字符/换行/NUL 同样 bad_args
        for bad_args in (0, "", False, {}, "str-args", [1], ["ok", None], ["a\x00b"], ["a\nb"], ["a&b"], ["a|b"], ['a"b'], 5):
            with self.assertRaises(hx.ExecutionError, msg=repr(bad_args)) as ctx:
                ex.run_job({**self.make_job(root), "args": bad_args})
            self.assertEqual(ctx.exception.code, "bad_args")
        # args 缺省/None 允许为空列表
        self.assertEqual(hx._require_args([]), [])
        for bad_timeout in (0, -1, True, float("inf"), "3"):
            with self.assertRaises(ValueError, msg=repr(bad_timeout)):
                ex.run_job(self.make_job(root), timeout_seconds=bad_timeout)
        # root 校验: 缺 root/非绝对路径/不存在/缺 .commands
        for bad_root in (None, "", "relative/root", "bad\nroot", str(self.tmp / "missing-root")):
            with self.assertRaises(hx.ExecutionError, msg=repr(bad_root)) as ctx:
                ex.run_job({"id": "AAAA-BBBB", "root": bad_root, "cwd": str(root), "task": "t", "args": []})
            self.assertEqual(ctx.exception.code, "bad_root")
        no_cmds_dir = self.tmp / "root-no-dot-commands"
        no_cmds_dir.mkdir()
        with self.assertRaises(hx.ExecutionError) as ctx:
            ex.run_job({"id": "AAAA-BBBB", "root": str(no_cmds_dir), "cwd": str(root), "task": "t", "args": []})
        self.assertEqual(ctx.exception.code, "bad_root")
        nocmd = self.tmp / "clone-nocmd"
        (nocmd / ".commands").mkdir(parents=True)
        with self.assertRaises(hx.ExecutionError) as ctx:
            ex.run_job({"id": "AAAA-BBBB", "root": str(nocmd), "cwd": str(nocmd), "task": "t", "args": []})
        self.assertEqual(ctx.exception.code, "missing_commands_cmd")
        (nocmd / "commands.cmd").mkdir()
        with self.assertRaises(hx.ExecutionError) as ctx:
            ex.run_job({"id": "AAAA-BBBB", "root": str(nocmd), "cwd": str(nocmd), "task": "t", "args": []})
        self.assertEqual(ctx.exception.code, "missing_commands_cmd")
        self.assertEqual(list((self.tmp / "logs").glob("*.log")) if (self.tmp / "logs").exists() else [], [])

    def test_cwd_containment_and_realpath_escape(self):
        root = self.make_clone("clone-contained", PRINT_HELPER)
        outside = self.make_clone("outside-clone", PRINT_HELPER)
        sub = root / "subdir"
        sub.mkdir()
        ex = self.make_executor(root)
        # cwd 指向另一 clone(带自己的 commands.cmd)但不在 root 内 -> 拒绝
        other_job = {"id": "AAAA-C001", "root": str(root), "cwd": str(outside), "task": "t", "args": []}
        with self.assertRaises(hx.ExecutionError) as ctx:
            ex.run_job(other_job)
        self.assertEqual(ctx.exception.code, "bad_cwd")
        # .. 逃逸
        escape_cwd = os.path.join(str(root), "..", "outside-clone")
        with self.assertRaises(hx.ExecutionError) as ctx:
            ex.run_job({**other_job, "cwd": escape_cwd})
        self.assertEqual(ctx.exception.code, "bad_cwd")
        # 根内子目录但缺 commands.cmd -> missing_commands_cmd(不能借用父目录脚本)
        with self.assertRaises(hx.ExecutionError) as ctx:
            ex.run_job({**other_job, "cwd": str(sub)})
        self.assertEqual(ctx.exception.code, "missing_commands_cmd")
        # 符号链接 cwd 指向 root 外 -> 拒绝(平台不允许建符号链接时跳过该子断言)
        link_dir = root / "link-out"
        try:
            os.symlink(outside, link_dir, target_is_directory=True)
        except (OSError, NotImplementedError):
            link_dir = None
        if link_dir is not None:
            with self.assertRaises(hx.ExecutionError) as ctx:
                ex.run_job({**other_job, "cwd": str(link_dir)})
            self.assertEqual(ctx.exception.code, "bad_cwd")
        # commands.cmd 符号链接指向 root 外 -> 拒绝
        bad_cmd_dir = self.tmp / "clone-link-cmd"
        bad_cmd_dir.mkdir()
        (bad_cmd_dir / ".commands").mkdir()
        try:
            os.symlink(str(outside / "commands.cmd"), bad_cmd_dir / "commands.cmd")
        except (OSError, NotImplementedError):
            bad_cmd_dir = None
        if bad_cmd_dir is not None:
            with self.assertRaises(hx.ExecutionError) as ctx:
                ex.run_job({"id": "AAAA-C002", "root": str(bad_cmd_dir), "cwd": str(bad_cmd_dir), "task": "t", "args": []})
            self.assertEqual(ctx.exception.code, "bad_commands_cmd")
        # 正常作业仍可执行, cwd 记录为 realpath
        ok = ex.run_job(self.make_job(root, job_id="AAAA-C003", args=["ok"]))
        self.assertEqual(ok["status"], "done")
        # 指向 root 自身的符号链接 cwd(realpath 在 root 内)允许
        if link_dir is not None:
            link_dir.unlink()
            try:
                os.symlink(root, root / "link-self", target_is_directory=True)
            except (OSError, NotImplementedError):
                pass
            else:
                ok2 = ex.run_job({**self.make_job(root, job_id="AAAA-C004", args=["self"]), "cwd": str(root / "link-self")})
                self.assertEqual(ok2["status"], "done")


class ExecuteTest(ExecutorTestBase):
    def test_execute_success_env_markers_and_cwd(self):
        root = self.make_clone("clone-echo", ECHO_HELPER)
        env = dict(os.environ)
        env.update({
            "REL_VAR": ".\\rel",
            "PWD": str(self.tmp),
            "OLDPWD": str(self.tmp),
            "CD": str(self.tmp),
            "INIT_CWD": str(self.tmp),
            "COMMANDS_HOST_JOB": "STALE-JOB",
            "COMMANDS_HOST_OTHER": "stale",
            "VIRTUAL_ENV": "relative/venv",
            "UNI_VAR": "\U0001f600\u4e2d\u6587",
        })
        env["PATH"] = env.get("PATH", "") + os.pathsep + "." + os.pathsep + "relative/bin"
        if IS_WINDOWS:
            env["=C:"] = str(self.tmp)
            env["PATH"] += os.pathsep + "relative\\bin"
        ex = hx.JobExecutor(self.tmp / "logs", base_env=env)
        job = self.make_job(root, args=["--flag", "\u503c \u5e26\u7a7a\u683c"])
        outcome = ex.run_job(job)
        self.assertEqual(outcome["status"], "done")
        self.assertEqual(outcome["rc"], 0)
        self.assertFalse(outcome["timed_out"])
        self.assertIsNone(outcome["error"])
        self.assertGreaterEqual(outcome["elapsed"], 0.0)
        self.assertIsInstance(outcome["pid"], int)
        self.assertGreater(outcome["pid"], 0)
        log_path = self.tmp / "logs" / "K7M2-X9QD.log"
        self.assertEqual(outcome["log_path"], str(log_path))
        self.assertTrue(log_path.is_file())
        log_text = log_path.read_text(encoding="utf-8", errors="replace")
        self.assertIn("\u4e2d\u6587\u8f93\u51fa", log_text)
        json_lines = [line for line in log_text.splitlines() if line.startswith("{")]
        self.assertEqual(len(json_lines), 1, log_text)
        data = json.loads(json_lines[0])
        self.assertEqual(data["raw_args"], ["run", "test.full", "--flag", "\u503c \u5e26\u7a7a\u683c"])
        self.assertEqual(os.path.normcase(os.path.realpath(data["cwd"])), os.path.normcase(os.path.realpath(root)))
        self.assertEqual(data["job"], "K7M2-X9QD")
        self.assertEqual(data["session"], "sess-42")
        self.assertIsNone(data["rel_var"])
        self.assertIsNone(data["pwd"])
        self.assertIsNone(data["oldpwd"])
        self.assertIsNone(data["old_marker"])
        self.assertIsNone(data["virtual_env"])
        self.assertFalse(data["dot_in_path"])
        self.assertEqual(data["unicode"], "\U0001f600\u4e2d\u6587")
        self.assertFalse(ex.process_in_any_job(os.getpid(), 0))
        job2 = self.make_job(root, job_id="K7M2-X9QF", session_id="", args=["only"])
        outcome2 = ex.run_job(job2)
        self.assertEqual(outcome2["status"], "done")
        log_text2 = (self.tmp / "logs" / "K7M2-X9QF.log").read_text(encoding="utf-8", errors="replace")
        data2 = json.loads([line for line in log_text2.splitlines() if line.startswith("{")][0])
        self.assertIsNone(data2["session"])
        self.assertEqual(data2["job"], "K7M2-X9QF")

    def test_execute_nonzero_rc(self):
        root = self.make_clone("clone-nonzero", NONZERO_HELPER)
        ex = self.make_executor(root)
        outcome = ex.run_job(self.make_job(root, job_id="K7M2-X9QH"))
        self.assertEqual(outcome["status"], "failed")
        self.assertEqual(outcome["rc"], 3)
        self.assertFalse(outcome["timed_out"])
        self.assertIsNone(outcome["error"])
        self.assertTrue(Path(outcome["log_path"]).is_file())

    def test_log_path_sanitized(self):
        root = self.make_clone("clone-logpath", PRINT_HELPER)
        ex = self.make_executor(root)
        outcome = ex.run_job(self.make_job(root, job_id="../evil id", args=["marker"]))
        self.assertEqual(outcome["status"], "done")
        log_path = Path(outcome["log_path"])
        self.assertEqual(log_path.parent.resolve(), (self.tmp / "logs").resolve())
        self.assertNotIn("evil", str(log_path.parent.name))
        self.assertTrue(log_path.is_file())
        self.assertIn("FROM-HELPER:marker", log_path.read_text(encoding="utf-8", errors="replace"))

    def test_concurrent_jobs_logs_isolated(self):
        root_a = self.make_clone("clone-log-a", LOG_HELPER)
        root_b = self.make_clone("clone-log-b", LOG_HELPER)
        ex = self.make_executor(root_a)
        box_a, box_b = {}, {}

        def run(box, job):
            try:
                box["result"] = ex.run_job(job)
            except BaseException as exc:  # noqa: BLE001
                box["error"] = exc

        ja = self.make_job(root_a, job_id="AAAA-AA01", session_id="sa", args=["alpha"])
        jb = self.make_job(root_b, job_id="AAAA-AA02", session_id="sb", args=["beta"])
        ta = threading.Thread(target=run, args=(box_a, ja), daemon=True)
        tb = threading.Thread(target=run, args=(box_b, jb), daemon=True)
        ta.start()
        tb.start()
        ta.join(timeout=20)
        tb.join(timeout=20)
        self.assertFalse(ta.is_alive() or tb.is_alive())
        self.assertNotIn("error", box_a)
        self.assertNotIn("error", box_b)
        self.assertEqual(box_a["result"]["status"], "done")
        self.assertEqual(box_b["result"]["status"], "done")
        log_a = Path(box_a["result"]["log_path"]).read_text(encoding="utf-8", errors="replace")
        log_b = Path(box_b["result"]["log_path"]).read_text(encoding="utf-8", errors="replace")
        self.assertIn("MARKER:alpha:0", log_a)
        self.assertIn("MARKER:alpha:2", log_a)
        self.assertNotIn("beta", log_a)
        self.assertIn("MARKER:beta:0", log_b)
        self.assertIn("MARKER:beta:2", log_b)
        self.assertNotIn("alpha", log_b)

    def test_timeout_kills_process_tree(self):
        root = self.make_clone("clone-tree", TREE_HELPER)
        child_py = root / "child.py"
        child_py.write_text(CHILD_CODE, encoding="utf-8")
        child_pid_file = root / "child.pid"
        parent_pid_file = root / "parent.pid"
        ex = self.make_executor(root, job_max_seconds=60)
        job = self.make_job(root, session_id="sess-tree", args=[str(child_py), str(child_pid_file), str(parent_pid_file)])
        started = time.monotonic()
        thread, box = self.run_in_thread(lambda: ex.run_job(job, timeout_seconds=TREE_JOB_TIMEOUT_SECONDS))
        pids = self.wait_pid_files([parent_pid_file, child_pid_file], timeout=TREE_PID_WAIT_SECONDS)
        self.assertTrue(thread.is_alive(), "超时前作业应仍在运行")
        outcome = self.join_box(thread, box, timeout=TREE_PID_WAIT_SECONDS)
        wall = time.monotonic() - started
        self.assertEqual(outcome["status"], "timed_out")
        self.assertTrue(outcome["timed_out"])
        self.assertLess(wall, TREE_WALL_CAP_SECONDS)
        self.assertLess(outcome["elapsed"], TREE_WALL_CAP_SECONDS)
        self.wait_pids_dead(pids, timeout=8.0)
        self.assertFalse(_pid_alive(pids[0]))
        self.assertFalse(_pid_alive(pids[1]))
        self.assertTrue(Path(outcome["log_path"]).is_file())

    def test_job_max_seconds_hard_cap(self):
        root = self.make_clone("clone-sleep", SLEEP_HELPER)
        ex = self.make_executor(root, job_max_seconds=0.8)
        t0 = time.monotonic()
        out1 = ex.run_job(self.make_job(root, job_id="AAAA-BB01"))
        wall1 = time.monotonic() - t0
        self.assertEqual(out1["status"], "timed_out")
        self.assertTrue(out1["timed_out"])
        self.assertGreaterEqual(out1["elapsed"], 0.5)
        self.assertLess(wall1, 6.0)
        t0 = time.monotonic()
        out2 = ex.run_job(self.make_job(root, job_id="AAAA-BB02"), timeout_seconds=30)
        wall2 = time.monotonic() - t0
        self.assertEqual(out2["status"], "timed_out")
        self.assertTrue(out2["timed_out"])
        self.assertGreaterEqual(out2["elapsed"], 0.5)
        self.assertLess(wall2, 6.0)
        ex2 = self.make_executor(root, job_max_seconds=10)
        t0 = time.monotonic()
        out3 = ex2.run_job(self.make_job(root, job_id="AAAA-BB03"), timeout_seconds=0.5)
        wall3 = time.monotonic() - t0
        self.assertEqual(out3["status"], "timed_out")
        self.assertLess(wall3, 5.0)
        self.assertGreaterEqual(out3["elapsed"], 0.3)
        self.assertLess(out3["elapsed"], 3.0)


class PosixFallbackTest(ExecutorTestBase):
    def test_posix_bounded_wait_after_kill(self):
        root = self.make_clone("clone-posix-fake", PRINT_HELPER)
        ex = hx.JobExecutor(self.tmp / "logs", base_env={"PATH": str(root)})
        log_path = self.tmp / "logs" / "POSIXJOB.log"
        log_path.parent.mkdir(parents=True, exist_ok=True)
        fake = mock.MagicMock()
        fake.pid = 43210
        wait_timeouts = []

        def fake_wait(timeout=None):
            wait_timeouts.append(timeout)
            raise hx.subprocess.TimeoutExpired("cmd", timeout if timeout is not None else 0)

        fake.wait.side_effect = fake_wait
        kills = []
        with mock.patch.object(hx.subprocess, "Popen", return_value=fake), \
                mock.patch.object(hx, "_kill_group", side_effect=lambda pgid: kills.append(pgid)):
            outcome = ex._execute_posix("POSIXJOB", root, "t", [], {"PATH": str(root)}, log_path, 0.5)
        self.assertEqual(outcome["status"], "timed_out")
        self.assertTrue(outcome["timed_out"])
        self.assertEqual(outcome["rc"], -1)
        self.assertEqual(outcome["error"], "wait_timeout_after_kill")
        self.assertEqual(wait_timeouts, [0.5, 5, 5], "所有等待必须带有限超时")
        self.assertTrue(fake.kill.called, "二次等待仍超时后必须 proc.kill() 兜底")
        self.assertGreaterEqual(len(kills), 2)
        self.assertIn(43210, kills)
        self.assertEqual(ex._active, {})
        self.assertTrue(log_path.is_file())

    def test_kill_group_tolerates_errors(self):
        for exc in (ProcessLookupError("gone"), PermissionError("denied"), OSError("other")):
            with mock.patch.object(hx.os, "killpg", side_effect=exc, create=True) as spy:
                hx._kill_group(12345)  # 不抛错
                spy.assert_called_once_with(12345, getattr(signal, "SIGKILL", signal.SIGTERM))


class OwnershipLogicTest(ExecutorTestBase):
    def test_ownership_logic_with_fake_job_cross_platform(self):
        ex = hx.JobExecutor(self.tmp / "logs", base_env={})

        class FakeJob:
            def __init__(self, pids):
                self._pids = list(pids)

            def process_ids(self):
                return list(self._pids)

        ex._active["J1"] = hx._ActiveJob(job_id="J1", job=FakeJob([100, 200]), pid=100, created=111)

        def fake_created(pid):
            return {200: 222}.get(pid)

        with mock.patch.object(hx, "IS_WINDOWS", True), \
                mock.patch.object(hx, "process_creation_time", side_effect=fake_created):
            self.assertTrue(ex.process_in_any_job(100, 111), "创建时间取不到时 fail-closed 命中")
            self.assertTrue(ex.process_in_any_job(200, 222))
            self.assertFalse(ex.process_in_any_job(200, 999), "错创建时间必须拒绝(防 PID 复用)")
            self.assertFalse(ex.process_in_any_job(100, 0), "created<=0 不得仅凭 PID 命中")
            self.assertFalse(ex.process_in_any_job(200, 0))
            self.assertFalse(ex.process_in_any_job(300, 111), "不在 Job 进程表")
            self.assertFalse(ex.process_in_any_job(0, 111))
            self.assertFalse(ex.process_in_any_job(-1, 111))
            self.assertFalse(ex.process_in_any_job("bad", 111))
        ex._active.clear()
        with mock.patch.object(hx, "IS_WINDOWS", False):
            self.assertFalse(ex.process_in_any_job(100, 111))


class _FakeK32:
    def __init__(self, *, resume=0, wait=0xFFFFFFFF, exit_code=7):
        self.resume = resume
        self.wait = wait
        self.exit_code = exit_code
        self.closed = []
        self.terminated = []
        self.waited = []

    def CloseHandle(self, handle):
        self.closed.append(handle)
        return 1

    def TerminateProcess(self, handle, code):
        self.terminated.append((handle, code))
        return 1

    def ResumeThread(self, handle):
        return self.resume

    def WaitForSingleObject(self, handle, wait_ms):
        self.waited.append((handle, wait_ms))
        return self.wait

    def OpenProcess(self, access, inherit, pid):
        return 0

    def GetExitCodeProcess(self, handle, ptr):
        ptr._obj.value = self.exit_code  # ctypes.byref(...) 的 CArgObject
        return 1


class _FakeJobObject:
    instances = []
    assign_error = None
    process_ids_result = []

    def __init__(self):
        self.assigned = []
        self.terminated = []
        self.closed = False
        self.handle = 0x5555
        self.killed_on_close = []
        self.__class__.instances.append(self)

    def assign(self, process_handle):
        if self.__class__.assign_error is not None:
            raise OSError(self.__class__.assign_error)
        self.assigned.append(process_handle)

    def terminate(self, exit_code=1):
        self.terminated.append(exit_code)

    def process_ids(self):
        return list(self.__class__.process_ids_result)

    def close(self):
        # 模拟 JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE: 关闭 Job 句柄时清掉已加入的整棵进程树成员
        if self.handle is not None:
            self.killed_on_close = list(self.assigned)
        self.closed = True
        self.handle = None


class _FakeMsvcrt:
    @staticmethod
    def get_osfhandle(fd):
        return 777


class Win32FailureBranchesTest(ExecutorTestBase):
    def _case(self, spawn_return=..., spawn_effect=None, assign_error=None, resume=0, wait=0xFFFFFFFF):
        root = self.make_clone("clone-fb", PRINT_HELPER)
        logs_dir = self.tmp / "fb-logs"
        logs_dir.mkdir(exist_ok=True)
        log_path = logs_dir / "JOBFB.log"
        if log_path.exists():
            log_path.unlink()
        ex = hx.JobExecutor(logs_dir, base_env={"PATH": str(root)})
        _FakeJobObject.instances.clear()
        _FakeJobObject.assign_error = assign_error
        _FakeJobObject.process_ids_result = []
        fake_k32 = _FakeK32(resume=resume, wait=wait)
        if spawn_effect is not None:
            spawn_kwargs = {"side_effect": spawn_effect}
        else:
            spawn_kwargs = {"return_value": spawn_return}
        with mock.patch.object(hx, "JobObject", _FakeJobObject), \
                mock.patch.object(hx, "msvcrt", _FakeMsvcrt, create=True), \
                mock.patch.object(hx, "_k32", fake_k32, create=True), \
                mock.patch.object(hx, "_spawn_windows", **spawn_kwargs):
            with self.assertRaises(hx.ExecutionError) as ctx:
                ex._execute_windows("JOBFB", root, "test.full", [], {"PATH": str(root)}, log_path, 10.0)
        self.assertEqual(ex._active, {}, "异常后 _active 必须无残留")
        self.assertEqual(len(_FakeJobObject.instances), 1)
        job_obj = _FakeJobObject.instances[0]
        self.assertTrue(job_obj.closed, "Job Object 必须关闭")
        if IS_WINDOWS:
            log_path.unlink()  # 文件已关闭才可删除
        else:
            self.assertTrue(log_path.is_file())
        return ctx.exception.code, fake_k32, job_obj, ex, log_path

    def test_win32_failure_spawn_failed(self):
        code, fake_k32, job_obj, ex, log_path = self._case(spawn_effect=OSError("spawn boom"))
        self.assertEqual(code, "spawn_failed")
        self.assertEqual(fake_k32.closed, [])
        self.assertEqual(fake_k32.terminated, [])
        self.assertEqual(job_obj.killed_on_close, [])

    def test_win32_failure_job_assign_failed(self):
        code, fake_k32, job_obj, ex, log_path = self._case(spawn_return=(101, 102, 4242), assign_error="assign boom")
        self.assertEqual(code, "job_assign_failed")
        self.assertIn((101, 1), fake_k32.terminated, "挂起进程必须被终止")
        self.assertIn(102, fake_k32.closed)
        self.assertIn(101, fake_k32.closed)
        self.assertEqual(job_obj.assigned, [])
        self.assertEqual(job_obj.killed_on_close, [], "未加入 Job 的进程不由 close 清理")

    def test_win32_failure_resume_failed(self):
        code, fake_k32, job_obj, ex, log_path = self._case(spawn_return=(201, 202, 4243), resume=0xFFFFFFFF)
        self.assertEqual(code, "resume_failed")
        self.assertEqual(job_obj.assigned, [201])
        self.assertEqual(job_obj.killed_on_close, [201], "close(KILL_ON_JOB_CLOSE) 记录清理已加入的进程")
        self.assertIn((201, 1), fake_k32.terminated)
        self.assertIn(202, fake_k32.closed)
        self.assertIn(201, fake_k32.closed)
        self.assertTrue(ex._active == {})

    def test_win32_failure_wait_failed(self):
        code, fake_k32, job_obj, ex, log_path = self._case(spawn_return=(301, 302, 4244), resume=0, wait=0xFFFFFFFF)
        self.assertEqual(code, "wait_failed")
        self.assertEqual(job_obj.assigned, [301])
        self.assertEqual(job_obj.killed_on_close, [301], "close(KILL_ON_JOB_CLOSE) 记录清理已加入的进程")
        self.assertIn(302, fake_k32.closed, "ResumeThread 成功后应立即关闭线程句柄")
        self.assertIn(301, fake_k32.closed)
        self.assertEqual(fake_k32.terminated, [], "主线程已恢复, finally 不应再 TerminateProcess")
        self.assertEqual(job_obj.terminated, [], "正常 wait_failed 路径由 close(KILL_ON_JOB_CLOSE) 清树")

    def test_win32_residual_descendants_terminated_on_exit(self):
        # 跨平台打桩验证 Windows 主进程正常退出但 Job 内仍有残留子孙时 TerminateJobObject 清理整棵树
        root = self.make_clone("clone-residual", PRINT_HELPER)
        logs_dir = self.tmp / "residual-logs"
        logs_dir.mkdir(exist_ok=True)
        log_path = logs_dir / "JOBRES.log"
        if log_path.exists():
            log_path.unlink()
        ex = hx.JobExecutor(logs_dir, base_env={"PATH": str(root)})
        _FakeJobObject.instances.clear()
        _FakeJobObject.assign_error = None
        _FakeJobObject.process_ids_result = [4242, 9999]
        fake_k32 = _FakeK32(resume=0, wait=0x00000000, exit_code=0)
        with mock.patch.object(hx, "JobObject", _FakeJobObject), \
                mock.patch.object(hx, "msvcrt", _FakeMsvcrt, create=True), \
                mock.patch.object(hx, "_k32", fake_k32, create=True), \
                mock.patch.object(hx, "_spawn_windows", return_value=(401, 402, 4242)):
            outcome = ex._execute_windows("JOBRES", root, "test.full", [], {"PATH": str(root)}, log_path, 10.0)
        self.assertEqual(outcome["status"], "done")
        self.assertEqual(outcome["rc"], 0)
        self.assertEqual(outcome["pid"], 4242)
        self.assertEqual(ex._active, {})
        job_obj = _FakeJobObject.instances[0]
        self.assertEqual(job_obj.assigned, [401])
        self.assertEqual(job_obj.terminated, [1], "主进程退出后残留子孙必须 TerminateJobObject 清理")
        self.assertEqual(job_obj.killed_on_close, [401], "close 记录 KILL_ON_JOB_CLOSE 语义成员")
        self.assertTrue(job_obj.closed)
        self.assertIn(402, fake_k32.closed)
        self.assertIn(401, fake_k32.closed)
        self.assertTrue(log_path.is_file())
        if IS_WINDOWS:
            log_path.unlink()


@unittest.skipUnless(IS_WINDOWS, "Windows Job Object 专属")
class WindowsJobTest(ExecutorTestBase):
    def test_windows_job_object_and_ownership(self):
        ex = self.make_executor(self.tmp, job_max_seconds=30)
        with hx.JobObject() as job_obj:
            self.assertEqual(job_obj.process_ids(), [])
            self.assertFalse(job_obj.contains_pid(os.getpid()))
            info = hx._JOBOBJECT_EXTENDED_LIMIT_INFORMATION()
            ok = hx._k32.QueryInformationJobObject(
                job_obj.handle, hx._JOB_OBJECT_EXTENDED_LIMIT_INFORMATION,
                ctypes.byref(info), ctypes.sizeof(info), None,
            )
            self.assertTrue(ok)
            self.assertTrue(info.BasicLimitInformation.LimitFlags & hx._JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE)
        self.assertIsNone(job_obj.handle)
        self.assertEqual(job_obj.process_ids(), [])
        job_obj.close()
        job_obj.terminate()
        with self.assertRaises(OSError):
            job_obj.assign(1234)

        root = self.make_clone("clone-owner", TREE_HELPER)
        child_py = root / "child.py"
        child_py.write_text(CHILD_CODE, encoding="utf-8")
        child_pid_file = root / "child.pid"
        parent_pid_file = root / "parent.pid"
        release_file = root / "release.flag"
        job = self.make_job(
            root, job_id="AAAA-CC01", session_id="sess-owner",
            args=[str(child_py), str(child_pid_file), str(parent_pid_file), str(release_file)],
        )
        thread, box = self.run_in_thread(lambda: ex.run_job(job, timeout_seconds=25))
        parent_pid, child_pid = self.wait_pid_files([parent_pid_file, child_pid_file], timeout=10.0)
        try:
            self.assertTrue(thread.is_alive())
            created = hx.process_creation_time(parent_pid)
            child_created = hx.process_creation_time(child_pid)
            self.assertIsNotNone(created)
            self.assertIsNotNone(child_created)
            self.assertTrue(ex.process_in_any_job(parent_pid, created), "作业主进程应归属运行中作业")
            self.assertTrue(ex.process_in_any_job(child_pid, child_created), "孙进程应归属同一 Job")
            self.assertFalse(ex.process_in_any_job(parent_pid, 0), "created<=0 不得仅凭 PID 命中")
            self.assertFalse(ex.process_in_any_job(child_pid, 0))
            self.assertFalse(ex.process_in_any_job(child_pid, child_created + 1), "创建时间不一致应拒绝")
            self.assertFalse(ex.process_in_any_job(parent_pid, created + 1))
            self.assertFalse(ex.process_in_any_job(os.getpid(), created), "自身进程不属于作业")
            self.assertFalse(ex.process_in_any_job(0, created))
            self.assertFalse(ex.process_in_any_job(-5, created))
            self.assertFalse(ex.process_in_any_job("not-a-pid", created))
            release_file.write_text("go", encoding="utf-8")
            outcome = self.join_box(thread, box, timeout=15.0)
        finally:
            release_file.write_text("go", encoding="utf-8")
        self.assertEqual(outcome["status"], "done")
        self.assertEqual(outcome["rc"], 0)
        self.assertFalse(outcome["timed_out"])
        self.wait_pids_dead([parent_pid, child_pid], timeout=8.0)
        deadline = time.monotonic() + 5.0
        while time.monotonic() < deadline and (ex.process_in_any_job(parent_pid, created) or ex.process_in_any_job(child_pid, child_created)):
            time.sleep(0.05)
        self.assertFalse(ex.process_in_any_job(parent_pid, created))
        self.assertFalse(ex.process_in_any_job(child_pid, child_created))
        self.assertEqual(ex._active, {})

    def test_windows_process_creation_time(self):
        first = hx.process_creation_time(os.getpid())
        second = hx.process_creation_time(os.getpid())
        self.assertIsInstance(first, int)
        self.assertGreater(first, 0)
        self.assertEqual(first, second)
        self.assertIsNone(hx.process_creation_time("not-a-pid"))
        self.assertIsNone(hx.process_creation_time(-1))
        self.assertIsNone(hx.process_creation_time(0))


@unittest.skipIf(IS_WINDOWS, "非 Windows 降级行为专属")
class NonWindowsTest(ExecutorTestBase):
    def test_non_windows_degradation(self):
        with self.assertRaises(OSError):
            hx.JobObject()
        self.assertIsNone(hx.process_creation_time(os.getpid()))
        ex = hx.JobExecutor(self.tmp / "logs", base_env={})
        self.assertFalse(ex.process_in_any_job(os.getpid(), 0))
        self.assertFalse(ex.process_in_any_job(os.getpid(), 123))
        self.assertFalse(ex.process_in_any_job(1))
        with self.assertRaises(OSError):
            hx._spawn_windows("cmd.exe", "cmd", str(self.tmp), {}, 0, 0)

    def _make_posix_clone(self, name, helper_code):
        root = self.tmp / name
        (root / ".commands").mkdir(parents=True, exist_ok=True)
        helper = root / "helper.py"
        helper.write_text(helper_code, encoding="utf-8")
        (root / "commands.cmd").write_text(
            f'#!/bin/sh\nexec "{sys.executable}" "{helper}" "$@"\n', encoding="utf-8",
        )
        return root

    def test_posix_timeout_kills_process_group(self):
        root = self._make_posix_clone("clone-posix-tree", POSIX_TREE_HELPER)
        child_py = root / "child.py"
        child_py.write_text(POSIX_SIGTERM_IGNORE_CHILD, encoding="utf-8")
        child_pid_file = root / "child.pid"
        parent_pid_file = root / "parent.pid"
        ex = hx.JobExecutor(self.tmp / "logs", base_env=dict(os.environ), job_max_seconds=60)
        job = self.make_job(root, session_id="sess-posix", args=[str(child_py), str(child_pid_file), str(parent_pid_file)])
        thread, box = self.run_in_thread(lambda: ex.run_job(job, timeout_seconds=2.5))
        pids = self.wait_pid_files([parent_pid_file, child_pid_file], timeout=10.0)
        self.assertTrue(thread.is_alive())
        outcome = self.join_box(thread, box, timeout=15.0)
        self.assertEqual(outcome["status"], "timed_out")
        self.assertTrue(outcome["timed_out"])
        self.wait_pids_dead(pids, timeout=8.0)

    def test_posix_setsid_descendant_escapes_group(self):
        # 降级边界: POSIX 只隔离进程组(start_new_session + killpg), 不是进程树隔离;
        # 自行 setsid 的后代会脱离进程组并可能在作业超时被杀后存活。
        root = self._make_posix_clone("clone-setsid", POSIX_SETSID_HELPER)
        child_py = root / "child.py"
        child_py.write_text(CHILD_CODE, encoding="utf-8")
        child_pid_file = root / "child.pid"
        parent_pid_file = root / "parent.pid"
        ex = hx.JobExecutor(self.tmp / "logs", base_env=dict(os.environ), job_max_seconds=60)
        job = self.make_job(root, session_id="sess-setsid", args=[str(child_py), str(child_pid_file), str(parent_pid_file)])
        thread, box = self.run_in_thread(lambda: ex.run_job(job, timeout_seconds=2.5))
        parent_pid, child_pid = self.wait_pid_files([parent_pid_file, child_pid_file], timeout=10.0)
        try:
            outcome = self.join_box(thread, box, timeout=15.0)
            self.assertEqual(outcome["status"], "timed_out")
            self.wait_pids_dead([parent_pid], timeout=8.0)
            self.assertTrue(_pid_alive(child_pid), "setsid 后代脱离进程组, 进程组隔离无法杀死它(降级边界)")
        finally:
            try:
                os.kill(child_pid, signal.SIGKILL)
            except OSError:
                pass
            self.wait_pids_dead([child_pid], timeout=5.0)


class CancelRunningJobTest(ExecutorTestBase):
    """host.job cancel 强杀运行中作业的底层执行器契约(Windows/POSIX 两条路径)。"""

    @unittest.skipUnless(IS_WINDOWS, "Windows Job Object 强杀仅 Windows 可测")
    def test_cancel_job_windows_kills_process_tree(self):
        root = self.make_clone("clone-cancel-win", TREE_HELPER)
        child_py = root / "child.py"
        child_py.write_text(CHILD_CODE, encoding="utf-8")
        child_pid_file = root / "child.pid"
        parent_pid_file = root / "parent.pid"
        ex = self.make_executor(root, job_max_seconds=60)
        job = self.make_job(
            root, session_id="sess-cancel-win",
            args=[str(child_py), str(child_pid_file), str(parent_pid_file)],
        )
        thread, box = self.run_in_thread(lambda: ex.run_job(job, timeout_seconds=TREE_JOB_TIMEOUT_SECONDS))
        pids = self.wait_pid_files([parent_pid_file, child_pid_file], timeout=TREE_PID_WAIT_SECONDS)
        self.assertTrue(thread.is_alive(), "强杀前作业应仍在运行")
        self.assertTrue(ex.cancel_job(job["id"]), "活跃句柄必须存在并可触发强杀")
        outcome = self.join_box(thread, box, timeout=TREE_WALL_CAP_SECONDS)
        self.assertEqual(outcome["status"], "cancelled")
        self.assertEqual(outcome["error"], "cancelled while running")
        self.assertFalse(outcome["timed_out"])
        self.assertNotEqual(outcome["rc"], 0)
        self.wait_pids_dead(pids, timeout=8.0)
        self.assertEqual(ex._active, {})

    @unittest.skipIf(IS_WINDOWS, "POSIX 进程组强杀仅非 Windows 可测")
    def test_cancel_job_posix_kills_process_group(self):
        root = self.tmp / "clone-cancel-posix"
        (root / ".commands").mkdir(parents=True, exist_ok=True)
        (root / "helper.py").write_text(POSIX_TREE_HELPER, encoding="utf-8")
        (root / "commands.cmd").write_text(
            f'#!/bin/sh\nexec "{sys.executable}" "{root / "helper.py"}" "$@"\n', encoding="utf-8",
        )
        child_py = root / "child.py"
        child_py.write_text(CHILD_CODE, encoding="utf-8")
        child_pid_file = root / "child.pid"
        parent_pid_file = root / "parent.pid"
        ex = hx.JobExecutor(self.tmp / "logs", base_env=dict(os.environ), job_max_seconds=60)
        job = self.make_job(
            root, session_id="sess-cancel-posix",
            args=[str(child_py), str(child_pid_file), str(parent_pid_file)],
        )
        thread, box = self.run_in_thread(lambda: ex.run_job(job, timeout_seconds=TREE_JOB_TIMEOUT_SECONDS))
        pids = self.wait_pid_files([parent_pid_file, child_pid_file], timeout=TREE_PID_WAIT_SECONDS)
        self.assertTrue(thread.is_alive(), "强杀前作业应仍在运行")
        self.assertTrue(ex.cancel_job(job["id"]), "活跃句柄必须存在并可触发强杀")
        outcome = self.join_box(thread, box, timeout=TREE_WALL_CAP_SECONDS)
        self.assertEqual(outcome["status"], "cancelled")
        self.assertEqual(outcome["error"], "cancelled while running")
        self.assertFalse(outcome["timed_out"])
        self.wait_pids_dead(pids, timeout=8.0)
        self.assertEqual(ex._active, {})

    def test_cancel_job_missing_and_failure_rolls_back(self):
        ex = hx.JobExecutor(self.tmp / "logs", base_env={})
        self.assertFalse(ex.cancel_job("NOPE-0001"), "无活跃句柄返回 False(F4 不强改状态)")

        fake_job = mock.MagicMock()
        fake_job.terminate.side_effect = OSError("terminate denied")
        active = hx._ActiveJob(job_id="FAIL-0001", job=fake_job, pid=999, created=0)
        ex._active["FAIL-0001"] = active
        try:
            with mock.patch.object(hx, "IS_WINDOWS", True):
                with self.assertRaises(OSError):
                    ex.cancel_job("FAIL-0001")
            fake_job.terminate.assert_called_once_with(1)
            self.assertFalse(active.cancel_requested.is_set(), "强杀抛错必须回退 cancel 标记")

            # POSIX: cancel 路径必须传播 killpg 失败, 清除标记并上抛, 不虚报成功
            active.cancel_requested.clear()
            with mock.patch.object(hx, "IS_WINDOWS", False), \
                    mock.patch.object(hx.os, "killpg", side_effect=PermissionError("killpg denied"),
                                      create=True) as spy:
                with self.assertRaises(PermissionError):
                    ex.cancel_job("FAIL-0001")
            spy.assert_called_once_with(999, getattr(signal, "SIGKILL", signal.SIGTERM))
            self.assertFalse(active.cancel_requested.is_set())

            # Windows 缺失 Job Object 句柄: 抛 cancel_unavailable 并回退标记
            active_no_job = hx._ActiveJob(job_id="NOJOB-0001", job=None, pid=1000, created=0)
            ex._active["NOJOB-0001"] = active_no_job
            with mock.patch.object(hx, "IS_WINDOWS", True):
                with self.assertRaises(hx.ExecutionError) as ctx:
                    ex.cancel_job("NOJOB-0001")
            self.assertEqual(ctx.exception.code, "cancel_unavailable")
            self.assertFalse(active_no_job.cancel_requested.is_set(), "缺失 Job 句柄必须回退 cancel 标记")
        finally:
            ex._active.clear()

    def test_cancel_flag_priority_over_timeout_and_rc(self):
        ex = hx.JobExecutor(self.tmp / "logs", base_env={})
        root = self.make_clone("clone-cancel-prio", PRINT_HELPER)
        log_path = self.tmp / "logs" / "PRIOJOB.log"
        log_path.parent.mkdir(parents=True, exist_ok=True)
        fake = mock.MagicMock()
        fake.pid = 55555

        def fake_wait_natural(timeout=None):
            ex._active["PRIOJOB"].cancel_requested.set()
            return 0  # 自然退出码为 0, 但 cancel 标记优先

        fake.wait.side_effect = fake_wait_natural
        with mock.patch.object(hx.subprocess, "Popen", return_value=fake), \
                mock.patch.object(hx, "_kill_group"):
            outcome = ex._execute_posix("PRIOJOB", root, "t", [], {"PATH": str(root)}, log_path, 5.0)
        self.assertEqual(outcome["status"], "cancelled")
        self.assertEqual(outcome["error"], "cancelled while running")
        self.assertFalse(outcome["timed_out"])
        self.assertEqual(ex._active, {})

        def fake_wait_timeout(timeout=None):
            ex._active["PRIOJOB"].cancel_requested.set()
            raise hx.subprocess.TimeoutExpired("cmd", timeout)

        fake.reset_mock()
        fake.wait.side_effect = fake_wait_timeout
        with mock.patch.object(hx.subprocess, "Popen", return_value=fake), \
                mock.patch.object(hx, "_kill_group"):
            outcome = ex._execute_posix("PRIOJOB", root, "t", [], {"PATH": str(root)}, log_path, 5.0)
        self.assertEqual(outcome["status"], "cancelled")
        self.assertEqual(outcome["error"], "cancelled while running")
        self.assertFalse(outcome["timed_out"])
        self.assertEqual(ex._active, {})

    def test_cancel_flag_priority_windows_stub(self):
        ex = hx.JobExecutor(self.tmp / "logs", base_env={})
        root = self.make_clone("clone-win-prio", PRINT_HELPER)
        log_path = self.tmp / "logs" / "WINPRIO.log"
        log_path.parent.mkdir(parents=True, exist_ok=True)
        fake_k32 = mock.MagicMock()
        fake_k32.ResumeThread.return_value = 1
        fake_k32.CloseHandle.return_value = 1

        def fake_wait(handle, wait_ms):
            if "WINPRIO" in ex._active:
                ex._active["WINPRIO"].cancel_requested.set()
            return hx._WAIT_TIMEOUT  # 配合 effective_timeout=0 令 timed_out=True 同时 cancel_requested 置位

        fake_k32.WaitForSingleObject.side_effect = fake_wait
        fake_job = mock.MagicMock()
        fake_job.process_ids.return_value = []
        fake_msvcrt = mock.MagicMock(get_osfhandle=lambda fd: 1)
        with mock.patch.object(hx, "IS_WINDOWS", True), \
                mock.patch.object(hx, "_k32", fake_k32, create=True), \
                mock.patch.object(hx, "msvcrt", fake_msvcrt, create=True), \
                mock.patch.object(hx, "JobObject", return_value=fake_job), \
                mock.patch.object(hx, "_spawn_windows", return_value=(101, 102, 4321)), \
                mock.patch.object(hx, "_get_exit_code", return_value=1):
            outcome = ex._execute_windows("WINPRIO", root, "t", [], {"PATH": str(root)}, log_path, 0.0)
        self.assertEqual(outcome["status"], "cancelled")
        self.assertEqual(outcome["error"], "cancelled while running")
        self.assertFalse(outcome["timed_out"])
        self.assertEqual(outcome["rc"], 1)
        self.assertEqual(ex._active, {})

    def test_cancel_job_posix_reaped_pid_no_killpg(self):
        ex = hx.JobExecutor(self.tmp / "logs", base_env={})
        proc = mock.MagicMock()
        proc.poll.return_value = 0  # 主进程已被 wait 回收, pid 可能复用
        active = hx._ActiveJob(job_id="REAPED", job=None, pid=777, created=0, proc=proc)
        ex._active["REAPED"] = active
        try:
            with mock.patch.object(hx, "IS_WINDOWS", False), \
                    mock.patch.object(hx.os, "killpg", create=True) as spy:
                self.assertFalse(ex.cancel_job("REAPED"), "已回收进程不得再发 killpg")
            spy.assert_not_called()
            self.assertFalse(active.cancel_requested.is_set(), "已回收进程须清除 cancel 标记")

            proc.poll.return_value = None
            active.cancel_requested.clear()
            with mock.patch.object(hx, "IS_WINDOWS", False), \
                    mock.patch.object(hx.os, "killpg", side_effect=ProcessLookupError("gone"), create=True):
                self.assertFalse(ex.cancel_job("REAPED"), "poll 与 killpg 间退出视为已结束, 不虚报 cancel_failed")
            self.assertFalse(active.cancel_requested.is_set())
        finally:
            ex._active.clear()


if __name__ == "__main__":
    unittest.main()