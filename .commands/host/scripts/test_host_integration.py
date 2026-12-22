"""宿主转发 S3b 真实命名管道/跨进程集成测试(仅 Windows; 其它平台跳过整类)。

覆盖: 真实 HostService+HostDaemon+host_client 往返、执行 clone 自己的 commands.cmd(真实 cmd.exe
子进程 + 宿主标记注入)、并发接入(长作业等待期间仍接收递归拒绝请求)、绕过引擎标记直连管道的
在跑作业子进程被 Job Object 进程树判据当场拒绝且不排队、--detach 立即返回。
探活统一发协议层非法 op 并等 bad_request 回帧, 避免 connect-then-close 在 Windows 撞 WinError 232 丢连接。

## 测试计划
- test_real_pipe_done_with_marker_and_log          真管道提交 -> 子进程跑 commands.cmd -> done/output/标记/日志
- test_concurrent_wait_block_does_not_block_recursion_reject  长作业等待占连接时, 带标记请求被当场拒绝不阻塞
- test_running_job_child_process_rejected_by_job_object       子进程绕过标记直连管道 -> Job Object 命中 recursion_blocked 不入队
- test_detach_returns_running_immediately           真管道 detach -> 立即 running, 作业后台完成
- test_real_pipe_cancel_running_job_releases_slot   真管道强杀运行中父子进程树 -> cancelled/error/timed_out=False, 并发槽释放
"""
from __future__ import annotations

import json
import os
import sys
import tempfile
import threading
import time
import unittest
import uuid
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))

import host_client as hc  # noqa: E402
import host_daemon as hd  # noqa: E402
import host_executor as he  # noqa: E402
import host_protocol as proto  # noqa: E402
import host_service as hs  # noqa: E402
from host_protocol import HostRequest  # noqa: E402

SCRIPTS_DIR = str(Path(__file__).resolve().parent)
PY_EXE = sys.executable


def _unique_pipe() -> str:
    return rf"\\.\pipe\commands-host-it-{uuid.uuid4().hex[:12]}"


def _unique_mutex() -> str:
    return r"Local\commands-host-it-" + uuid.uuid4().hex[:12]


def _make_repo(base: Path, body: str, name: str = "repo") -> Path:
    repo = base / name
    (repo / ".commands").mkdir(parents=True)
    (repo / "commands.cmd").write_text(body, encoding="utf-8", newline="")
    return repo


def _wait_listening(pipe_name: str, timeout: float = 5.0) -> None:
    """等守护进程开始监听: 发一帧协议层非法请求, 收到 bad_request 才算接入。

    Windows 命名管道上 connect-then-close 可能让服务端 ConnectNamedPipe 拿到
    WinError 232(ERROR_NO_DATA)而不计连接, 精确 max_connections 用例会卡住;
    真实帧由 handle_connection 回帧后才算一次接入, 不受该竞态影响。
    非法 op 在 parse_request 阶段被拒, 不进 handler、不创建作业。
    """
    deadline = time.monotonic() + timeout
    last = None
    while time.monotonic() < deadline:
        try:
            resp = proto.pipe_roundtrip(pipe_name, {"op": "__pipe_probe__"})
        except proto.ProtocolError as exc:
            if exc.code != "pipe_unavailable":
                raise
            last = exc
            time.sleep(0.02)
            continue
        if resp.get("code") != "bad_request":
            raise AssertionError(f"探活请求应被协议层拒绝, 实际 {resp!r}")
        return
    raise AssertionError(f"守护进程未在 {timeout}s 内监听管道: {last}")


def _base_request(token: str, cwd: Path, task: str = "test.full") -> dict:
    created = he.process_creation_time(os.getpid()) or 1
    return HostRequest(
        token=token,
        cwd=str(cwd),
        task=task,
        args=(),
        caller_pid=os.getpid(),
        caller_created=created,
        host_marker={},
    ).to_dict()


@unittest.skipUnless(sys.platform == "win32", "真实命名管道/Job Object 仅 Windows 可测")
class RealPipeIntegrationTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.base = Path(self._tmp.name)
        self.data = self.base / "data"
        self.pipe_name = _unique_pipe()
        self.mutex_name = _unique_mutex()
        self._daemons: list = []
        self._services: list = []

    def tearDown(self):
        for service in self._services:
            service.close()
        for daemon in self._daemons:
            if daemon._guard.owned:
                daemon._guard.release()

    def client_submit(self, request: dict, *, wait_seconds: float, detach: bool) -> dict:
        """测试用唯一管道名覆盖 proto.default_pipe_name(生产缺省同名), 走真实 host_client.submit。

        同时打桩 hc._try_start_task 返回 False 并断言未被调用: 集成用例里管道必须始终可用,
        不允许意外走入 schtasks 拉起分支(否则会静默掩盖管道空窗/连接失败)。
        """
        with mock.patch.object(proto, "default_pipe_name", lambda user=None: self.pipe_name), \
                mock.patch.object(hc, "_try_start_task", return_value=False) as start_mock:
            resp = hc.submit(request, wait_seconds=wait_seconds, detach=detach)
        self.assertFalse(start_mock.called, "集成测试中管道应始终可用, 不得触发 schtasks 拉起分支")
        return resp

    def client_control(self, op: str, **fields) -> dict:
        with mock.patch.object(proto, "default_pipe_name", lambda user=None: self.pipe_name), \
                mock.patch.object(hc, "_try_start_task", return_value=False) as start_mock:
            resp = hc.control(op, **fields)
        self.assertFalse(start_mock.called)
        return resp

    def start_daemon(self, service: hs.HostService, max_connections: int):
        daemon = hd.HostDaemon(
            pipe_name=self.pipe_name,
            mutex_name=self.mutex_name,
            handler=service.handle,
            on_start=service.startup,
        )
        self._daemons.append(daemon)
        errors = []

        def serve():
            try:
                daemon.serve(max_connections=max_connections)
            except Exception as exc:  # noqa: BLE001
                errors.append(exc)

        thread = threading.Thread(target=serve, daemon=True)
        thread.start()
        return daemon, thread, errors

    # ------------------------------------------------------------------ 用例

    def test_real_pipe_done_with_marker_and_log(self):
        repo = _make_repo(
            self.base,
            "@echo off\r\n"
            "echo HELLO-FROM-HOST\r\n"
            "echo JOB=%COMMANDS_HOST_JOB%\r\n"
            "echo SESSION=%COMMANDS_HOST_SESSION%\r\n"
            "exit /b 0\r\n",
        )
        service = hs.HostService(self.data, job_max_seconds=60)
        self._services.append(service)
        token = service.sessions.ensure_session(repo, "it-sess-done")["token"]
        daemon, thread, errors = self.start_daemon(service, max_connections=2)
        _wait_listening(self.pipe_name)  # 1 个探活连接
        try:
            resp = self.client_submit(_base_request(token, repo), wait_seconds=30.0, detach=False)
        finally:
            thread.join(timeout=20)
        self.assertFalse(thread.is_alive(), "服务端应接入探活+提交 2 个连接后退出")
        self.assertEqual(errors, [])
        self.assertEqual(daemon.served_count, 2)
        self.assertTrue(resp["ok"], resp)
        self.assertEqual(resp["code"], "ok")
        self.assertEqual(resp["status"], "done")
        self.assertEqual(resp["rc"], 0)
        job_id = resp["job"]
        self.assertTrue(job_id)
        self.assertIn("HELLO-FROM-HOST", resp["output"])
        self.assertIn(f"JOB={job_id}", resp["output"], "作业内必须注入 COMMANDS_HOST_JOB 标记")
        self.assertIn("SESSION=it-sess-done", resp["output"])
        self.assertTrue(Path(resp["log_path"]).is_file())
        record = service.store.require_job(job_id)
        self.assertEqual(record["status"], "done")
        self.assertEqual(record["rc"], 0)
        self.assertEqual(record["session_id"], "it-sess-done")
        self.assertEqual(Path(record["root"]), repo.resolve())

    def test_concurrent_wait_block_does_not_block_recursion_reject(self):
        repo = _make_repo(
            self.base,
            "@echo off\r\n"
            "ping -n 3 127.0.0.1 >nul\r\n"
            "echo LONG-DONE\r\n"
            "exit /b 0\r\n",
        )
        service = hs.HostService(self.data, job_max_seconds=60)
        self._services.append(service)
        token = service.sessions.ensure_session(repo, "it-sess-conc")["token"]
        # 探活 1 + 长作业提交 1 + 递归拒绝 1 = 3
        daemon, thread, errors = self.start_daemon(service, max_connections=3)
        _wait_listening(self.pipe_name)

        request = _base_request(token, repo)
        request["caller_pid"] = os.getpid()
        long_result = []
        long_error = []

        def long_call():
            try:
                long_result.append(self.client_submit(request, wait_seconds=30.0, detach=False))
            except Exception as exc:  # noqa: BLE001
                long_error.append(exc)

        long_thread = threading.Thread(target=long_call, daemon=True)
        long_thread.start()
        try:
            deadline = time.monotonic() + 10.0
            while time.monotonic() < deadline:
                if service.queue.snapshot()["running"]:
                    break
                time.sleep(0.02)
            self.assertTrue(service.queue.snapshot()["running"], "长作业应已开跑并占住等待连接")

            marked = dict(request, host_marker={"COMMANDS_HOST_JOB": "K7M2-X9QD"})
            started = time.monotonic()
            rejected = proto.pipe_roundtrip(self.pipe_name, dict(marked, wait_seconds=30.0, detach=False))
            reject_elapsed = time.monotonic() - started
            self.assertFalse(rejected["ok"], rejected)
            self.assertEqual(rejected["code"], "recursion_blocked")
            self.assertLess(reject_elapsed, 1.5, "递归拒绝必须在长作业等待期间当场返回, 不被队头阻塞")
            self.assertEqual(len(service.store.list_jobs()), 1, "被拒请求不得入队")
            long_thread.join(timeout=20)
            self.assertEqual(long_error, [])
            self.assertEqual(len(long_result), 1)
            self.assertTrue(long_result[0]["ok"], long_result[0])
            self.assertEqual(long_result[0]["status"], "done")
            self.assertIn("LONG-DONE", long_result[0]["output"])
            thread.join(timeout=10)
            self.assertFalse(thread.is_alive())
            self.assertEqual(errors, [])
            self.assertEqual(daemon.served_count, 3)
        finally:
            long_thread.join(timeout=2)
            for svc in self._services:
                svc.queue.shutdown(wait=False)

    def test_running_job_child_process_rejected_by_job_object(self):
        """绕过引擎标记: 作业子进程(Job Object 内)直连管道 -> 按进程树命中当场拒绝, 不入队不死锁。"""
        repo = _make_repo(self.base, "@echo off\r\nexit /b 0\r\n")
        service = hs.HostService(self.data, job_max_seconds=60)
        self._services.append(service)
        token = service.sessions.ensure_session(repo, "it-sess-tree")["token"]
        out_file = self.base / "inner_response.json"
        inner_script = self.base / "inner_client.py"
        inner_script.write_text(
            "import json, os, sys, time\n"
            "sys.path.insert(0, r'%s')\n"
            "import host_protocol as hp\n"
            "import ctypes\n"
            "from ctypes import wintypes\n"
            "class FT(ctypes.Structure):\n"
            "    _fields_ = [('lo', wintypes.DWORD), ('hi', wintypes.DWORD)]\n"
            "k32 = ctypes.WinDLL('kernel32', use_last_error=True)\n"
            "k32.GetCurrentProcess.restype = wintypes.HANDLE\n"
            "k32.GetProcessTimes.argtypes = [wintypes.HANDLE, ctypes.POINTER(FT), ctypes.POINTER(FT), ctypes.POINTER(FT), ctypes.POINTER(FT)]\n"
            "k32.GetProcessTimes.restype = wintypes.BOOL\n"
            "ts = [FT() for _ in range(4)]\n"
            "k32.GetProcessTimes(k32.GetCurrentProcess(), *[ctypes.byref(t) for t in ts])\n"
            "created = (int(ts[0].hi) << 32) | int(ts[0].lo)\n"
            "payload = {\n"
            "    'token': %r, 'cwd': %r, 'task': 'test.full', 'args': [],\n"
            "    'caller_pid': os.getpid(), 'caller_created': created,\n"
            "    'host_marker': {}, 'wait_seconds': 5.0, 'detach': False,\n"
            "}\n"
            "resp = None\n"
            "for _ in range(40):\n"
            "    try:\n"
            "        resp = hp.pipe_roundtrip(%r, payload)\n"
            "        break\n"
            "    except hp.ProtocolError as exc:\n"
            "        if exc.code != 'pipe_unavailable':\n"
            "            resp = {'ok': False, 'code': exc.code, 'message': str(exc)}\n"
            "            break\n"
            "        time.sleep(0.05)\n"
            "if resp is None:\n"
            "    resp = {'ok': False, 'code': 'inner_timeout', 'message': 'never reached daemon'}\n"
            "with open(%r, 'w', encoding='utf-8') as fh:\n"
            "    json.dump(resp, fh, ensure_ascii=False)\n"
            % (SCRIPTS_DIR, token, str(repo), self.pipe_name, str(out_file)),
            encoding="utf-8",
        )
        (repo / "commands.cmd").write_text(
            "@echo off\r\n"
            f'"{PY_EXE}" "{inner_script}"\r\n'
            "if errorlevel 1 exit /b 1\r\n"
            "echo INNER-DONE\r\n"
            "exit /b 0\r\n",
            encoding="utf-8",
            newline="",
        )
        # 探活 1 + 外层提交 1 + 子进程直连 1 = 3
        daemon, thread, errors = self.start_daemon(service, max_connections=3)
        _wait_listening(self.pipe_name)
        started = time.monotonic()
        try:
            resp = self.client_submit(_base_request(token, repo), wait_seconds=30.0, detach=False)
        finally:
            thread.join(timeout=20)
        elapsed = time.monotonic() - started
        inner_detail = out_file.read_text(encoding="utf-8") if out_file.exists() else "<missing>"
        log_detail = ""
        if isinstance(resp.get("log_path"), str) and Path(resp["log_path"]).is_file():
            log_detail = Path(resp["log_path"]).read_text(encoding="utf-8", errors="replace")
        self.assertFalse(
            thread.is_alive(),
            f"服务端应接入探活/外层/子进程 3 个连接后退出; served={daemon.served_count} resp={resp} inner={inner_detail} log={log_detail}",
        )
        self.assertEqual(errors, [])
        self.assertEqual(daemon.served_count, 3)
        self.assertTrue(resp["ok"], resp)
        self.assertEqual(resp["status"], "done", resp)
        self.assertIn("INNER-DONE", resp["output"])
        self.assertLess(elapsed, 12.0, "子进程请求必须当场被拒, 不能等满 wait_seconds 或自锁")
        inner_resp = json.loads(out_file.read_text(encoding="utf-8"))
        self.assertFalse(inner_resp["ok"], inner_resp)
        self.assertEqual(inner_resp["code"], "recursion_blocked", inner_resp)
        jobs = service.store.list_jobs()
        self.assertEqual(len(jobs), 1, "子进程请求不得入队(只有外层作业)")
        self.assertEqual(jobs[0]["id"], resp["job"])
        self.assertEqual(service.queue.snapshot()["queued"], [])

    def test_detach_returns_running_immediately(self):
        repo = _make_repo(
            self.base,
            "@echo off\r\n"
            "ping -n 3 127.0.0.1 >nul\r\n"
            "echo DETACHED-DONE\r\n"
            "exit /b 0\r\n",
        )
        service = hs.HostService(self.data, job_max_seconds=60)
        self._services.append(service)
        token = service.sessions.ensure_session(repo, "it-sess-detach")["token"]
        daemon, thread, errors = self.start_daemon(service, max_connections=2)
        _wait_listening(self.pipe_name)
        started = time.monotonic()
        try:
            resp = self.client_submit(_base_request(token, repo), wait_seconds=30.0, detach=True)
        finally:
            thread.join(timeout=10)
        elapsed = time.monotonic() - started
        self.assertLess(elapsed, 1.5, "detach 必须立即返回, 不等作业完成")
        self.assertTrue(resp["ok"], resp)
        self.assertEqual(resp["status"], "running")
        job_id = resp["job"]
        self.assertFalse(thread.is_alive())
        self.assertEqual(errors, [])
        self.assertEqual(daemon.served_count, 2)
        finished = service.queue.wait(job_id, timeout=15.0, session_id="it-sess-detach")
        self.assertEqual(finished["status"], "done")
        self.assertIn("DETACHED-DONE", Path(finished["log_path"]).read_text(encoding="utf-8", errors="replace"))

    def test_real_pipe_cancel_running_job_releases_slot(self):
        """真管道 + 真 Job Object: cancel 强杀运行中父子进程树, 落 cancelled 并释放并发槽。"""
        from test_host_executor import _pid_alive

        repo = _make_repo(self.base, "@echo off\r\nexit /b 0\r\n", name="repo-cancel")
        tree_helper = repo / "tree_helper.py"
        tree_helper.write_text(
            "import os, subprocess, sys, time\n"
            "child_script, child_pid_file, parent_pid_file = sys.argv[1:4]\n"
            "subprocess.Popen([sys.executable, child_script, child_pid_file])\n"
            "with open(parent_pid_file, 'w', encoding='utf-8') as fh:\n"
            "    fh.write(str(os.getpid()))\n"
            "time.sleep(30)\n",
            encoding="utf-8",
        )
        child_script = repo / "child.py"
        child_script.write_text(
            "import os, sys, time\n"
            "with open(sys.argv[1], 'w', encoding='utf-8') as fh:\n"
            "    fh.write(str(os.getpid()))\n"
            "time.sleep(30)\n",
            encoding="utf-8",
        )
        child_pid_file = self.base / "child.pid"
        parent_pid_file = self.base / "parent.pid"
        (repo / "commands.cmd").write_text(
            "@echo off\r\n"
            f'"{PY_EXE}" "{tree_helper}" "{child_script}" "{child_pid_file}" "{parent_pid_file}"\r\n'
            "exit /b 0\r\n",
            encoding="utf-8",
            newline="",
        )
        service = hs.HostService(self.data, concurrency=1, job_max_seconds=60)
        self._services.append(service)
        token = service.sessions.ensure_session(repo, "it-sess-cancel")["token"]
        # 探活 1 + 长作业 detach 提交 1 + cancel 1 + 释放槽后短作业提交 1 = 4
        daemon, thread, errors = self.start_daemon(service, max_connections=4)
        _wait_listening(self.pipe_name)
        try:
            submitted = self.client_submit(_base_request(token, repo), wait_seconds=0.0, detach=True)
            self.assertTrue(submitted["ok"], submitted)
            self.assertEqual(submitted["status"], "running")
            job_id = submitted["job"]
            deadline = time.monotonic() + 20.0
            while time.monotonic() < deadline:
                if child_pid_file.is_file() and parent_pid_file.is_file() and service.queue.snapshot()["running"]:
                    break
                time.sleep(0.03)
            self.assertTrue(child_pid_file.is_file() and parent_pid_file.is_file(), "父子进程应已启动")
            pids = [int(parent_pid_file.read_text(encoding="utf-8").strip()),
                    int(child_pid_file.read_text(encoding="utf-8").strip())]

            cancelled = self.client_control("job.cancel", token=token, job=job_id)
            self.assertTrue(cancelled["ok"], cancelled)
            self.assertEqual(cancelled["status"], "cancelled")
            self.assertEqual(cancelled["job_info"]["error"], "cancelled while running")
            self.assertFalse(cancelled["job_info"]["timed_out"])
            self.assertEqual(service.queue.snapshot()["running"], [], "并发槽必须已释放")
            deadline = time.monotonic() + 8.0
            while time.monotonic() < deadline and any(_pid_alive(pid) for pid in pids):
                time.sleep(0.05)
            self.assertFalse(any(_pid_alive(pid) for pid in pids), "父子进程树必须全部被杀")

            (repo / "commands.cmd").write_text(
                "@echo off\r\necho SLOT-RELEASED-DONE\r\nexit /b 0\r\n", encoding="utf-8", newline="",
            )
            follow = self.client_submit(_base_request(token, repo), wait_seconds=30.0, detach=False)
            self.assertTrue(follow["ok"], follow)
            self.assertEqual(follow["status"], "done")
            self.assertIn("SLOT-RELEASED-DONE", follow["output"])
            thread.join(timeout=10)
        finally:
            for svc in self._services:
                svc.queue.shutdown(wait=False)
        self.assertFalse(thread.is_alive())
        self.assertEqual(errors, [])
        self.assertEqual(daemon.served_count, 4)
        record = service.store.require_job(job_id)
        self.assertEqual(record["status"], "cancelled")
        self.assertEqual(record["error"], "cancelled while running")
        self.assertFalse(record["timed_out"])


if __name__ == "__main__":
    unittest.main()