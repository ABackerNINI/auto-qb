"""宿主转发 S4 命令面与 CLI 单测: 控制帧协议 / HostService 控制面 / host_client.control / host_cli / 交互跟随。

## 测试计划
- test_protocol_control_requests_validate        控制帧 op 校验/未知字段/job 与 last 互斥/status/queue/session.end 必带 token/F7 非布尔值不归一
- test_service_status_and_queue_control          控制面 status/queue 仅当前会话作业与队列(F3 跨会话隐藏)
- test_service_job_list_scoped_and_newest_first  job.list 仅当前会话且按创建时间倒序; 跨会话作业不泄露
- test_service_job_log_chunks_and_last           job.log 按 offset 分块(含多字节边界)/--last 取最近一条/全文拼接
- test_service_job_resolution_candidates_max3    未命中只列当前会话近似候选(<=3, 不自动采用); 跨会话 id 按不存在处理
- test_service_job_cancel_queued_and_running     job.cancel 覆盖 queued/running; 终态 -> not_cancellable; 跨会话不可见
- test_service_job_cancel_running_contract       running 强杀同步确认: cancelled/error/timed_out=False/槽释放/重复幂等
- test_service_job_cancel_running_error_paths    running 强杀抛错与同步等待超时 -> cancel_failed/cancel_timeout 不谎报成功
- test_cli_job_cancel_error_paths                host.job cancel 超时/强杀失败/跨会话拒绝走 _print_control_error 返回 rc=1
- test_cli_bad_token_error_hints_session_ensure  _print_control_error 按拒绝码分流: bad_token 给会话登记 NEXT 指引, 其它码不误报
- test_service_session_control_ops               session.ensure/list/end 控制面; F2 token/归属校验/mismatch; end 后 token 失效
- test_service_session_end_accepts_alias         F20 daemon session.end 按 aliases 解析主会话, 别名不算 session_mismatch
- test_service_read_control_does_not_touch_session F8 只读控制操作不 touch 会话 last_used_at
- test_read_log_chunk_edge_cases                 F12 offset 越界/回缩钳制/多字节跨块/非法 UTF-8/推进不死循环
- test_client_control_payload_and_validation     host_client.control 构造/校验/allow_start=False 离线不拉起/F15 allow_start=True 拉起路径
- test_client_control_allow_start_paths          F15 allow_start=True 拉起成功/失败/超时/非离线错/io 错分支
- test_cli_status_queue_render                   host.status/host.queue 携带当前会话 token 与输出关键字段; 无 token 直接失败
- test_cli_job_list_log_cancel_and_candidates   host.job list(--last)/log(分块/--last)/cancel; 候选最多 3 条; 报错指引
- test_cli_session_pipe_first_and_local_fallback host.session ensure/list/end 优先管道, 离线回落本地; clone token 兜底与清理
- test_current_session_id_multi_harness           current_session_id 多 harness 候选优先级: DoubaoWork MCP_VM 优先, WorkBuddy CODEBUDDY 次之, 空值跳过, 全缺失返回空串
- test_cli_session_end_pipe_online_and_targets   F13 在线 session.end: token/session_id/env 目标, 旧 token 失效, clone token 清理
- test_cli_session_end_resolves_aliases          F20 别名会话经 host.session end(在线+离线, 无参+显式)解析主会话并吊销
- test_clone_token_concurrent_and_conflict_rotation F14 并发 ensure_clone_token_file 共享 token; F1 跨根冲突轮换覆盖
- test_cli_parser_subcommands                    host_cli main 参数解析到各子命令(status/queue/job/session)
- test_real_pipe_control_roundtrip               Windows 真命名管道控制帧往返(status/job.list/session.list); 探活走真实帧避免 WinError 232 丢连接
"""
from __future__ import annotations

import contextlib
import io
import json
import os
import sys
import tempfile
import threading
import time
import unittest
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))

import host_cli as cli  # noqa: E402
import host_client as hc  # noqa: E402
import host_daemon as hd  # noqa: E402
import host_ids  # noqa: E402
import host_protocol as proto  # noqa: E402
import host_queue as hq  # noqa: E402
import host_service as hs  # noqa: E402
import host_session as hsess  # noqa: E402
from host_protocol import HostControlRequest, HostRequest  # noqa: E402
from host_state import JobStore, SessionStore  # noqa: E402

PID = 4242
CREATED = 133000000000000000


def _wait_listening(pipe_name: str, timeout: float = 5.0) -> None:
    """真管道探活: 发协议层非法 op, 收到 bad_request 才算服务端接入一次连接。

    connect-then-close 在 Windows 上可能被服务端 ConnectNamedPipe 判为
    WinError 232 而不计连接, 精确 max_connections 的用例会卡住; 真实帧由
    handle_connection 回帧后才算接入, 且非法 op 在 parse_request 阶段被拒,
    不进 handler、不改变作业状态。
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


class FakeExecutor:
    """可控假执行器: 支持阻塞/写日志/进程树查询返回 False/外部强杀。"""

    def __init__(self):
        self.block = False
        self.release = threading.Event()
        self.logs: dict[str, str] = {}
        self.calls: list[str] = []
        self.cancel_calls: list[str] = []
        self.cancel_error: Exception | None = None
        self.cancel_converge_delay: float | None = None
        self.cancel_requested: set[str] = set()

    def process_in_any_job(self, pid: int, created: int = 0) -> bool:
        return False

    def cancel_job(self, job_id: str) -> bool:
        key = str(job_id)
        self.cancel_calls.append(key)
        if self.cancel_error is not None:
            raise self.cancel_error
        if key not in self.calls:
            return False

        def converge():
            self.cancel_requested.add(key)
            self.release.set()

        if self.cancel_converge_delay is not None:
            threading.Timer(self.cancel_converge_delay, converge).start()
        else:
            converge()
        return True

    def run_job(self, job: dict, *, timeout_seconds=None) -> dict:
        key = str(job.get("id"))
        self.calls.append(key)
        if self.block:
            self.release.wait(10)
        log_path = None
        text = self.logs.get(key)
        if text is not None:
            logs_dir = Path(job.get("log_path") or (Path(job.get("cwd", ".")) / "dummy")).parent
            log_path = str(job.get("log_path") or "")
        if key in self.cancel_requested:
            return {
                "status": "cancelled",
                "rc": 1,
                "elapsed": 0.01,
                "timed_out": False,
                "log_path": log_path,
                "error": "cancelled while running",
                "pid": 123,
            }
        return {
            "status": "done",
            "rc": 0,
            "elapsed": 0.01,
            "timed_out": False,
            "log_path": log_path,
            "error": None,
            "pid": 123,
        }


class ServiceControlTestBase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.base = Path(self._tmp.name)
        self.data = self.base / "data"
        self.repo = self.base / "repo"
        (self.repo / ".commands").mkdir(parents=True)
        (self.repo / "commands.cmd").write_text("@echo off\r\nexit /b 0\r\n", encoding="utf-8")
        self.executor = FakeExecutor()
        self.service = hs.HostService(self.data, executor=self.executor, job_max_seconds=60)
        self.session_a = self.service.sessions.ensure_session(self.repo, "sess-a")
        self.token_a = self.session_a["token"]
        self.session_b = self.service.sessions.ensure_session(self.repo, "sess-b")
        self.token_b = self.session_b["token"]

    def tearDown(self):
        self.executor.release.set()
        try:
            self.service.queue.shutdown(wait=True, timeout=5)
        except Exception:  # noqa: BLE001
            pass
        self.service.close()

    def submit_request(self, token=None, **overrides) -> HostRequest:
        values = {
            "token": token or self.token_a,
            "cwd": str(self.repo),
            "task": "test.full",
            "args": (),
            "caller_pid": PID,
            "caller_created": CREATED,
            "host_marker": {},
            "wait_seconds": 0.0,
            "detach": True,
        }
        values.update(overrides)
        return HostRequest(**values)

    def control(self, op: str, **fields) -> dict:
        return self.service.handle(HostControlRequest(op=op, **fields))


class ProtocolControlTest(unittest.TestCase):
    def test_protocol_control_requests_validate(self):
        req = proto.parse_request({"v": 1, "op": "status", "token": "dh-fake"})
        self.assertIsInstance(req, HostControlRequest)
        self.assertEqual((req.op, req.token), ("status", "dh-fake"))
        self.assertEqual(proto.parse_request(req.to_dict()), req)

        queue_req = proto.parse_request({"v": 1, "op": "queue", "token": "t"})
        self.assertEqual((queue_req.op, queue_req.token), ("queue", "t"))

        log_req = proto.parse_request({
            "v": 1, "op": "job.log", "token": "dh-fake", "job": "k7m2-x9qd", "offset": 12,
        })
        self.assertEqual((log_req.token, log_req.job, log_req.offset, log_req.last), ("dh-fake", "k7m2-x9qd", 12, False))
        self.assertEqual(proto.parse_request(log_req.to_dict()), log_req)

        last_req = proto.parse_request({"v": 1, "op": "job.cancel", "token": "t", "last": True})
        self.assertEqual((last_req.job, last_req.last), ("", True))

        end_token = proto.parse_request({"v": 1, "op": "session.end", "token": "t"})
        self.assertEqual((end_token.token, end_token.session_id), ("t", ""))
        end_both = proto.parse_request({"v": 1, "op": "session.end", "token": "t", "session_id": "s"})
        self.assertEqual((end_both.token, end_both.session_id), ("t", "s"))

        bad_cases = [
            {"v": 1, "op": "nope"},
            {"v": 1, "op": "status"},
            {"v": 1, "op": "status", "v2": 1, "token": "t"},
            {"v": 1, "op": "queue"},
            {"v": 1, "op": "job.list"},
            {"v": 1, "op": "job.log", "token": "t"},
            {"v": 1, "op": "job.log", "token": "t", "job": "a", "last": True},
            {"v": 1, "op": "job.log", "token": "t", "last": "yes"},
            {"v": 1, "op": "job.log", "token": "t", "job": "a", "offset": -1},
            {"v": 1, "op": "job.log", "token": "t", "job": "a", "offset": True},
            {"v": 1, "op": "session.ensure", "root": "C:\\x"},
            {"v": 1, "op": "session.ensure", "session_id": "s"},
            {"v": 1, "op": "session.end"},
            {"v": 1, "op": "session.end", "session_id": "s"},
            {"v": 1, "op": "session.list", "include_ended": "yes"},
            {"v": 2, "op": "status", "token": "t"},
            {"v": True, "op": "status", "token": "t"},
        ]
        for case in bad_cases:
            with self.assertRaises(proto.ProtocolError) as ctx:
                proto.parse_request(case)
            self.assertIn(ctx.exception.code, ("bad_request", "unsupported_version"), case)

        # F7: to_dict 原样保留非法字段值, host_client.control 先校验再发送不会被静默转成 True
        raw_bad = HostControlRequest(op="job.cancel", token="t", last="yes").to_dict()
        self.assertEqual(raw_bad["last"], "yes")
        with self.assertRaises(proto.ProtocolError) as ctx:
            proto.parse_control_request(raw_bad)
        self.assertEqual(ctx.exception.code, "bad_request")
        raw_list = HostControlRequest(op="session.list", include_ended=1).to_dict()
        self.assertEqual(raw_list["include_ended"], 1)
        with self.assertRaises(proto.ProtocolError):
            proto.parse_control_request(raw_list)
        raw_off = HostControlRequest(op="job.log", token="t", job="a", offset=False).to_dict()
        self.assertIn("offset", raw_off)
        with self.assertRaises(proto.ProtocolError):
            proto.parse_control_request(raw_off)

        valid = proto.parse_request({
            "v": 1, "op": "session.ensure", "root": "C:\\repo", "session_id": "conv-1",
            "clone_token": "dh-fake",
        })
        self.assertEqual((valid.root, valid.session_id, valid.clone_token), ("C:\\repo", "conv-1", "dh-fake"))
        self.assertEqual(proto.parse_request(valid.to_dict()), valid)
        # submit 协议兼容: 隐藏 op=submit 也按 submit 走
        submit_raw = {
            "token": "t", "cwd": r"C:\abs\path", "task": "ship.commit",
            "caller_pid": 1, "caller_created": 0, "op": "submit",
        }
        submit = proto.parse_request(submit_raw)
        self.assertIsInstance(submit, HostRequest)


class ServiceControlTest(ServiceControlTestBase):
    def test_service_status_and_queue_control(self):
        self.executor.block = True
        resp1 = self.service.handle(self.submit_request())
        self.assertTrue(resp1["ok"], resp1)
        job1 = resp1["job"]
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline and not self.service.queue.snapshot()["running"]:
            time.sleep(0.01)
        resp2 = self.service.handle(self.submit_request())
        self.assertTrue(resp2["ok"], resp2)
        job2 = resp2["job"]
        resp_b = self.service.handle(self.submit_request(token=self.token_b))
        self.assertTrue(resp_b["ok"], resp_b)
        job_b = resp_b["job"]

        status = self.control("status", token=self.token_a)
        self.assertTrue(status["ok"], status)
        self.assertEqual(status["status"], "ok")
        self.assertEqual(status["protocol_version"], proto.PROTOCOL_VERSION)
        self.assertEqual(status["queue"]["concurrency"], 1)
        self.assertEqual(len(status["active_jobs"]), 2, "F3: 只返回当前会话的作业详情")
        self.assertNotIn(job_b, {j["id"] for j in status["active_jobs"]})
        self.assertEqual(status["jobs_total"], 2)
        self.assertEqual(status["sessions_active"], 2)
        self.assertEqual(status["job_max_seconds"], 60)
        queue = status["queue"]
        self.assertIn(job1, queue["running"])
        self.assertIn(job2, queue["queued"])
        self.assertNotIn(job_b, queue["queued"], "F3: 跨会话作业 id 不下发")

        qresp = self.control("queue", token=self.token_a)
        self.assertTrue(qresp["ok"], qresp)
        ids = [j["id"] for j in qresp["jobs"]]
        self.assertEqual(set(ids), {job1, job2})
        self.assertEqual(qresp["jobs"][0]["status"], "running", "running 应排在 queued 前")
        self.assertEqual(qresp["queue"]["queued_count"], 1)
        self.assertNotIn(job_b, ids)

        qresp_b = self.control("queue", token=self.token_b)
        self.assertEqual([j["id"] for j in qresp_b["jobs"]], [job_b])
        self.assertEqual(qresp_b["queue"]["queued"], [job_b])

    def test_service_job_list_scoped_and_newest_first(self):
        jobs_dir = self.data / "jobs"
        jobs_dir.mkdir(parents=True, exist_ok=True)
        id_a1 = host_ids.new_job_id()
        id_a2 = host_ids.new_job_id()
        id_b = host_ids.new_job_id()
        self.service.store.create_job(
            session_id=self.session_a["id"], root=str(self.repo), cwd=str(self.repo),
            task="task.one", job_id=id_a1, now=100.0,
        )
        self.service.store.create_job(
            session_id=self.session_a["id"], root=str(self.repo), cwd=str(self.repo),
            task="task.two", job_id=id_a2, now=200.0,
        )
        self.service.store.create_job(
            session_id=self.session_b["id"], root=str(self.repo), cwd=str(self.repo),
            task="task.other", job_id=id_b, now=300.0,
        )
        resp = self.control("job.list", token=self.token_a)
        self.assertTrue(resp["ok"], resp)
        self.assertEqual(resp["session"], self.session_a["id"])
        self.assertEqual([j["id"] for j in resp["jobs"]], [id_a2, id_a1], "仅本会话且最新在前")
        other = self.control("job.list", token=self.token_b)
        self.assertEqual([j["id"] for j in other["jobs"]], [id_b])

    def test_service_job_log_chunks_and_last(self):
        logs = self.data / "logs"
        logs.mkdir(parents=True, exist_ok=True)
        log_path = logs / "log.txt"
        text = "中文日志 line1\n第二行 abc\n"
        log_path.write_text(text, encoding="utf-8", newline="")
        id_a1 = host_ids.new_job_id()
        id_a2 = host_ids.new_job_id()
        for jid, created in ((id_a1, 100.0), (id_a2, 200.0)):
            self.service.store.create_job(
                session_id=self.session_a["id"], root=str(self.repo), cwd=str(self.repo),
                task="task", job_id=jid, now=created,
            )
            self.service.store.update_job(
                jid, status="done", rc=0, elapsed=1.0, log_path=str(log_path), finished_at=created + 1,
            )
        with mock.patch.object(hs, "CONTROL_LOG_CHUNK_BYTES", 5):
            collected = []
            offset = 0
            rounds = 0
            while True:
                resp = self.control("job.log", token=self.token_a, job=id_a2, offset=offset)
                self.assertTrue(resp["ok"], resp)
                self.assertEqual(resp["job"], id_a2)
                self.assertEqual(resp["status"], "done")
                self.assertEqual(resp["log_path"], str(log_path))
                collected.append(resp["content"])
                offset = resp["offset"]
                rounds += 1
                if resp["eof"]:
                    break
                self.assertLess(rounds, 100)
            self.assertEqual("".join(collected), text, "分块拼接必须还原全文(多字节不截断)")
            self.assertGreater(rounds, 1)

        last_resp = self.control("job.log", token=self.token_a, last=True)
        self.assertTrue(last_resp["ok"], last_resp)
        self.assertEqual(last_resp["job"], id_a2)

        status_resp = self.control("job.status", token=self.token_a, job=id_a1)
        self.assertTrue(status_resp["ok"], status_resp)
        self.assertEqual(status_resp["job"]["id"], id_a1)

    def test_service_job_resolution_candidates_max3(self):
        id_a = host_ids.new_job_id()
        self.service.store.create_job(
            session_id=self.session_a["id"], root=str(self.repo), cwd=str(self.repo),
            task="task", job_id=id_a, now=100.0,
        )
        compact = host_ids.job_key(id_a)
        # 改一个字符形成未命中但编辑距离 1 的输入
        wrong = ("1" if compact[0] != "1" else "2") + compact[1:]
        resp = self.control("job.log", token=self.token_a, job=wrong)
        self.assertFalse(resp["ok"], resp)
        self.assertEqual(resp["code"], "job_not_found")
        self.assertEqual(resp["candidates"], [id_a], "未命中只给近似候选, 不自动采用")
        self.assertLessEqual(len(resp["candidates"]), 3)

        # 跨会话精确 id 也按当前会话不存在处理
        id_b = host_ids.new_job_id()
        self.service.store.create_job(
            session_id=self.session_b["id"], root=str(self.repo), cwd=str(self.repo),
            task="task", job_id=id_b, now=200.0,
        )
        cross = self.control("job.cancel", token=self.token_a, job=id_b)
        self.assertFalse(cross["ok"], cross)
        self.assertEqual(cross["code"], "job_not_found")
        self.assertNotIn(id_b, cross["candidates"], "候选仅限当前会话")

        empty = self.control("job.log", token=self.token_a, last=True)
        self.assertTrue(empty["ok"], "有作业时 --last 应命中")

    def test_service_job_cancel_queued_and_running(self):
        self.executor.block = True
        resp1 = self.service.handle(self.submit_request())
        self.assertTrue(resp1["ok"], resp1)
        running_id = resp1["job"]
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline and not self.service.queue.snapshot()["running"]:
            time.sleep(0.01)
        resp2 = self.service.handle(self.submit_request())
        self.assertTrue(resp2["ok"], resp2)
        queued_id = resp2["job"]

        cancelled = self.control("job.cancel", token=self.token_a, job=queued_id)
        self.assertTrue(cancelled["ok"], cancelled)
        self.assertEqual(cancelled["job"], queued_id)
        self.assertEqual(self.service.store.require_job(queued_id)["status"], "cancelled")
        self.assertEqual(self.service.queue.snapshot()["queued"], [])

        again = self.control("job.cancel", token=self.token_a, job=queued_id)
        self.assertFalse(again["ok"], again)
        self.assertEqual(again["code"], "not_cancellable")
        self.assertEqual(again["status"], "cancelled")

        running = self.control("job.cancel", token=self.token_a, job=running_id)
        self.assertTrue(running["ok"], running)
        self.assertEqual(running["status"], "cancelled")
        self.assertEqual(running["job_info"]["error"], "cancelled while running")
        self.assertFalse(running["job_info"]["timed_out"])
        self.assertEqual(self.service.store.require_job(running_id)["status"], "cancelled")
        self.assertEqual(self.service.queue.snapshot()["running"], [])

        again_running = self.control("job.cancel", token=self.token_a, job=running_id)
        self.assertFalse(again_running["ok"], again_running)
        self.assertEqual(again_running["code"], "not_cancellable")

        other = self.control("job.cancel", token=self.token_b, job=running_id)
        self.assertFalse(other["ok"], other)
        self.assertEqual(other["code"], "job_not_found")

    def test_service_job_cancel_running_contract(self):
        self.executor.block = True
        resp = self.service.handle(self.submit_request())
        self.assertTrue(resp["ok"], resp)
        running_id = resp["job"]
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline and not self.service.queue.snapshot()["running"]:
            time.sleep(0.01)
        next_id = self.service.handle(self.submit_request())["job"]
        self.assertEqual(self.service.queue.snapshot()["queued"], [next_id])

        cancelled = self.control("job.cancel", token=self.token_a, job=running_id)
        self.assertTrue(cancelled["ok"], cancelled)
        self.assertEqual(cancelled["job"], running_id)
        self.assertEqual(cancelled["status"], "cancelled")
        info = cancelled["job_info"]
        self.assertEqual(info["status"], "cancelled")
        self.assertEqual(info["error"], "cancelled while running")
        self.assertFalse(info["timed_out"])
        self.assertIsNotNone(info["finished_at"])
        self.assertEqual(self.executor.cancel_calls, [running_id])
        self.assertNotIn(running_id, self.service.queue.snapshot()["running"], "被强杀作业必须释放并发槽")

        # 终态幂等 + 跨会话拒绝
        again = self.control("job.cancel", token=self.token_a, job=running_id)
        self.assertFalse(again["ok"], again)
        self.assertEqual(again["code"], "not_cancellable")
        self.assertEqual(again["status"], "cancelled")
        cross = self.control("job.cancel", token=self.token_b, job=running_id)
        self.assertFalse(cross["ok"], cross)
        self.assertEqual(cross["code"], "job_not_found")

        self.assertTrue(self.service.queue.wait_idle(timeout=5))
        self.assertEqual(self.service.store.require_job(next_id)["status"], "done")

    def test_service_job_cancel_running_error_paths(self):
        self.executor.block = True
        resp = self.service.handle(self.submit_request())
        self.assertTrue(resp["ok"], resp)
        running_id = resp["job"]
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline and not self.service.queue.snapshot()["running"]:
            time.sleep(0.01)

        # 强杀抛错 -> cancel_failed, 不谎报成功且不私写终态; 异常文案凭据脱敏
        token = host_ids.new_token()
        compact = host_ids.token_key(token)
        self.executor.cancel_error = OSError(f"terminate denied token={token} compact={compact}")
        failed = self.control("job.cancel", token=self.token_a, job=running_id)
        self.assertFalse(failed["ok"], failed)
        self.assertEqual(failed["code"], "cancel_failed")
        self.assertIn("terminate denied", failed["message"])
        self.assertNotIn(token, failed["message"])
        self.assertNotIn(compact, failed["message"])
        self.assertIn("[token]", failed["message"])
        self.assertEqual(self.service.store.require_job(running_id)["status"], "running")
        self.executor.cancel_error = None

        # 同步等待上限超时 -> cancel_timeout, 作业线程兜底收敛
        with mock.patch.object(hq, "DEFAULT_CANCEL_WAIT_SECONDS", 0.2):
            self.executor.cancel_converge_delay = 0.6
            started = time.monotonic()
            timed_out = self.control("job.cancel", token=self.token_a, job=running_id)
            elapsed = time.monotonic() - started
        self.assertFalse(timed_out["ok"], timed_out)
        self.assertEqual(timed_out["code"], "cancel_timeout")
        self.assertLess(elapsed, 2.0)
        self.assertTrue(self.service.queue.wait_idle(timeout=5))
        self.assertEqual(self.service.store.require_job(running_id)["status"], "cancelled")

    def test_service_session_control_ops(self):
        new_repo = self.base / "repo2"
        (new_repo / ".commands").mkdir(parents=True)
        resp = self.service.handle(HostControlRequest(
            op="session.ensure", root=str(new_repo), session_id="conv-ctrl",
        ))
        self.assertTrue(resp["ok"], resp)
        self.assertEqual(resp["session"], "conv-ctrl")
        token = resp["token"]
        self.assertTrue(host_ids.validate_token(token))
        self.assertEqual(resp["session_info"]["root"], os.path.normpath(os.path.realpath(new_repo)))

        listed = self.service.handle(HostControlRequest(op="session.list"))
        self.assertTrue(listed["ok"], listed)
        ids = {s["id"] for s in listed["sessions"]}
        self.assertIn("conv-ctrl", ids)
        self.assertTrue(all("token" not in s for s in listed["sessions"]), "列表不回传凭据")

        # F2: session_id 与 token 归属不符拒绝; 仅 session_id 无 token 拒绝
        mismatch = self.service.handle(HostControlRequest(
            op="session.end", token=self.token_a, session_id="conv-ctrl",
        ))
        self.assertFalse(mismatch["ok"], mismatch)
        self.assertEqual(mismatch["code"], "session_mismatch")
        still = self.service.handle(HostControlRequest(op="job.list", token=token))
        self.assertTrue(still["ok"], "mismatch 不得吊销目标会话")
        no_token = self.service.handle(HostControlRequest(op="session.end", session_id="conv-ctrl"))
        self.assertFalse(no_token["ok"], no_token)
        self.assertEqual(no_token["code"], "bad_token")

        ended = self.service.handle(HostControlRequest(
            op="session.end", token=token, session_id="conv-ctrl",
        ))
        self.assertTrue(ended["ok"], ended)
        self.assertTrue(ended["ended"])
        bad = self.service.handle(HostControlRequest(op="job.list", token=token))
        self.assertFalse(bad["ok"], bad)
        self.assertEqual(bad["code"], "bad_token")

        active = self.control("session.list")
        self.assertNotIn("conv-ctrl", {s["id"] for s in active["sessions"]})
        all_sessions = self.service.handle(HostControlRequest(op="session.list", include_ended=True))
        conv = [s for s in all_sessions["sessions"] if s["id"] == "conv-ctrl"][0]
        self.assertEqual(conv["end_reason"], "cli")
        self.assertIsNotNone(conv["ended_at"])

        ended_by_token = self.service.handle(HostControlRequest(op="session.end", token=self.token_b))
        self.assertTrue(ended_by_token["ok"] and ended_by_token["ended"], ended_by_token)

    def test_service_session_end_accepts_alias(self):
        parent = self.service.sessions.ensure_session(self.repo, "conv-alias-parent")
        token = parent["token"]
        aliased = self.service.sessions.ensure_session(self.repo, "conv-alias-child", clone_token=token)
        self.assertEqual(aliased["id"], "conv-alias-parent", "alias 应并入父会话")
        listed = self.service.handle(HostControlRequest(op="session.list"))
        self.assertEqual([s["id"] for s in listed["sessions"]].count("conv-alias-parent"), 1)
        self.assertNotIn("conv-alias-child", {s["id"] for s in listed["sessions"]})

        # F20: daemon 比较 session_id 时先按 registry aliases 解析主会话, 别名不算 mismatch
        ended = self.service.handle(HostControlRequest(
            op="session.end", token=token, session_id="conv-alias-child",
        ))
        self.assertTrue(ended["ok"], ended)
        self.assertEqual(ended["session"], "conv-alias-parent")
        self.assertTrue(ended["ended"])
        self.assertFalse(self.service.handle(HostControlRequest(op="job.list", token=token))["ok"])

    def test_service_read_control_does_not_touch_session(self):
        logs = self.data / "logs"
        logs.mkdir(parents=True, exist_ok=True)
        log_path = logs / "log.txt"
        log_path.write_text("hello\n", encoding="utf-8")
        jid = host_ids.new_job_id()
        self.service.store.create_job(
            session_id=self.session_a["id"], root=str(self.repo), cwd=str(self.repo),
            task="task", job_id=jid, now=100.0,
        )
        self.service.store.update_job(jid, status="done", rc=0, elapsed=1.0, log_path=str(log_path))
        before = {s["id"]: s["last_used_at"] for s in self.service.sessions.list_sessions()}[self.session_a["id"]]
        time.sleep(0.05)
        for op, fields in (
            ("status", {}),
            ("queue", {}),
            ("job.list", {}),
            ("job.status", {"job": jid}),
            ("job.log", {"job": jid}),
        ):
            resp = self.control(op, token=self.token_a, **fields)
            self.assertTrue(resp["ok"], resp)
        after = {s["id"]: s["last_used_at"] for s in self.service.sessions.list_sessions()}[self.session_a["id"]]
        self.assertEqual(after, before, "F8: 只读控制操作不得 touch 会话(last_used_at 不变)")

    def test_read_log_chunk_edge_cases(self):
        file = self.data / "chunk.txt"
        raw = "中文".encode("utf-8")
        file.write_bytes(raw)
        size = len(raw)
        at_end = hs.HostService._read_log_chunk(file, size, 10)
        self.assertEqual((at_end["content"], at_end["offset"], at_end["eof"]), ("", size, True))
        beyond = hs.HostService._read_log_chunk(file, size + 99, 10)
        self.assertEqual((beyond["content"], beyond["offset"], beyond["eof"]), ("", size, True))

        # max_bytes=1: 自动补读到字符边界, 逐块拼接不失真且 offset 严格推进
        texts = []
        offset = 0
        offsets = [0]
        for _ in range(20):
            chunk = hs.HostService._read_log_chunk(file, offset, 1)
            texts.append(chunk["content"])
            self.assertGreaterEqual(chunk["offset"], offset)
            if chunk["offset"] > offset:
                offsets.append(chunk["offset"])
            offset = chunk["offset"]
            if chunk["eof"]:
                break
        self.assertEqual("".join(texts), "中文")
        self.assertEqual(offset, size)
        self.assertEqual(sorted(set(offsets)), offsets, "offset 单调推进")
        self.assertGreater(len(offsets), 2)

        # 非法 UTF-8 序列: 不抛错, replace 推进并到 eof
        bad = self.data / "bad.bin"
        bad.write_bytes(b"ok\xff\xfeend")
        collected = []
        offset = 0
        while True:
            chunk = hs.HostService._read_log_chunk(bad, offset, 2)
            self.assertGreaterEqual(chunk["offset"], offset)
            collected.append(chunk["content"])
            offset = chunk["offset"]
            if chunk["eof"]:
                break
        self.assertEqual(offset, len(b"ok\xff\xfeend"))
        joined = "".join(collected)
        self.assertIn("ok", joined)
        self.assertIn("end", joined)
        self.assertIn("\ufffd", joined)

        # 文件回缩: offset 超新文件尾按新大小钳制并 eof
        shrink = self.data / "shrink.txt"
        shrink.write_bytes(raw)
        shrink.write_bytes(b"ab")
        shrunk = hs.HostService._read_log_chunk(shrink, 4, 10)
        self.assertEqual((shrunk["offset"], shrunk["eof"]), (2, True))


class ClientControlTest(unittest.TestCase):
    def test_client_control_payload_and_validation(self):
        captured = []

        def fake_send(proto_mod, payload, *, allow_start=True):
            captured.append(dict(payload))
            return {"v": 1, "ok": True, "code": "ok"}

        with mock.patch.object(hc, "_send_payload", side_effect=fake_send):
            resp = hc.control("status", token="tok")
        self.assertTrue(resp["ok"])
        self.assertEqual(captured[0], {"v": 1, "op": "status", "token": "tok"})

        with mock.patch.object(hc, "_send_payload", side_effect=fake_send):
            hc.control("job.log", token="tok", job="k7m2-x9qd", offset=7)
        self.assertEqual(captured[-1], {"v": 1, "op": "job.log", "token": "tok", "job": "k7m2-x9qd", "offset": 7})

        with mock.patch.object(hc, "_send_payload", side_effect=fake_send):
            hc.control("job.cancel", token="tok", last=True)
        self.assertEqual(captured[-1], {"v": 1, "op": "job.cancel", "token": "tok", "last": True})

        with self.assertRaises(hc.HostClientError) as ctx:
            hc.control("bogus")
        self.assertEqual(ctx.exception.code, "bad_request")
        with self.assertRaises(hc.HostClientError) as ctx:
            hc.control("job.list")
        self.assertEqual(ctx.exception.code, "bad_request")
        with self.assertRaises(hc.HostClientError) as ctx:
            hc.control("job.log", token="t", job="a", last=True)
        self.assertEqual(ctx.exception.code, "bad_request")
        with self.assertRaises(hc.HostClientError) as ctx:
            hc.control("status", unknown_field=1, token="tok")
        self.assertEqual(ctx.exception.code, "bad_request")
        with self.assertRaises(hc.HostClientError) as ctx:
            hc.control("job.log", token="t", job="a", offset="x")
        self.assertEqual(ctx.exception.code, "bad_request")
        with self.assertRaises(hc.HostClientError) as ctx:
            hc.control("job.cancel", token="t", last="yes")
        self.assertEqual(ctx.exception.code, "bad_request")
        with self.assertRaises(hc.HostClientError) as ctx:
            hc.control("session.list", include_ended=1)
        self.assertEqual(ctx.exception.code, "bad_request")
        with self.assertRaises(hc.HostClientError) as ctx:
            hc.control("session.end", session_id="s")
        self.assertEqual(ctx.exception.code, "bad_request")

        starts = []
        offline = proto.ProtocolError("pipe_unavailable", "off")
        with mock.patch.object(hc, "_roundtrip_with_retry", side_effect=offline), \
                mock.patch.object(hc, "_try_start_task", side_effect=lambda name: starts.append(name) or True):
            with self.assertRaises(hc.HostClientError) as ctx:
                hc.control("status", token="tok", allow_start=False)
        self.assertEqual(ctx.exception.code, "pipe_unavailable")
        self.assertEqual(starts, [], "allow_start=False 时离线不得触发 schtasks 拉起")

        with mock.patch.object(hc, "_roundtrip_with_retry", side_effect=proto.ProtocolError("bad_response", "bad")), \
                mock.patch.object(hc, "_try_start_task", side_effect=AssertionError("非离线错误不得拉起")):
            with self.assertRaises(hc.HostClientError) as ctx:
                hc.control("status", token="tok")
        self.assertEqual(ctx.exception.code, "bad_response")

        with mock.patch.object(hc, "_roundtrip_with_retry", side_effect=OSError("boom")), \
                mock.patch.object(hc, "_try_start_task", side_effect=AssertionError("io 错误不得拉起")):
            with self.assertRaises(hc.HostClientError) as ctx:
                hc.control("status", token="tok")
        self.assertEqual(ctx.exception.code, "io_error")

    def test_client_control_allow_start_paths(self):
        offline = proto.ProtocolError("pipe_unavailable", "off")
        ok = {"v": 1, "ok": True, "code": "ok"}

        # allow_start=True 默认: 离线 -> 拉起成功 -> 轮询拿到响应
        starts = []
        with mock.patch.object(hc, "_roundtrip_with_retry", side_effect=offline), \
                mock.patch.object(hc, "_try_start_task", side_effect=lambda name: starts.append(name) or True), \
                mock.patch.object(hc, "_roundtrip_until", return_value=ok) as until, \
                mock.patch.object(hc, "_send_payload", wraps=hc._send_payload):
            resp = hc.control("status", token="tok")
        self.assertTrue(resp["ok"])
        self.assertEqual(starts, [proto.SCHEDULED_TASK_NAME])
        self.assertEqual(until.call_args[0][1]["op"], "status")
        self.assertEqual(until.call_args[0][2:], (hc.START_WAIT_SECONDS, hc.START_POLL_SECONDS))

        # 拉起失败 -> pipe_unavailable, 不进入轮询
        with mock.patch.object(hc, "_roundtrip_with_retry", side_effect=offline), \
                mock.patch.object(hc, "_try_start_task", return_value=False), \
                mock.patch.object(hc, "_roundtrip_until", side_effect=AssertionError("拉起失败不应轮询")):
            with self.assertRaises(hc.HostClientError) as ctx:
                hc.control("status", token="tok")
        self.assertEqual(ctx.exception.code, "pipe_unavailable")
        self.assertIn("自动拉起计划任务", str(ctx.exception))

        # 拉起成功但等待超时 -> pipe_unavailable
        with mock.patch.object(hc, "_roundtrip_with_retry", side_effect=offline), \
                mock.patch.object(hc, "_try_start_task", return_value=True), \
                mock.patch.object(hc, "_roundtrip_until", side_effect=proto.ProtocolError("pipe_unavailable", "still off")):
            with self.assertRaises(hc.HostClientError) as ctx:
                hc.control("session.ensure", root=r"C:\repo", session_id="s")
        self.assertEqual(ctx.exception.code, "pipe_unavailable")
        self.assertIn("仍未就绪", str(ctx.exception))

        # 轮询中出现非离线协议错误 -> 原码上抛; io 错误 -> io_error
        with mock.patch.object(hc, "_roundtrip_with_retry", side_effect=offline), \
                mock.patch.object(hc, "_try_start_task", return_value=True), \
                mock.patch.object(hc, "_roundtrip_until", side_effect=proto.ProtocolError("bad_response", "bad")):
            with self.assertRaises(hc.HostClientError) as ctx:
                hc.control("status", token="tok")
        self.assertEqual(ctx.exception.code, "bad_response")
        with mock.patch.object(hc, "_roundtrip_with_retry", side_effect=offline), \
                mock.patch.object(hc, "_try_start_task", return_value=True), \
                mock.patch.object(hc, "_roundtrip_until", side_effect=OSError("pipe reset")):
            with self.assertRaises(hc.HostClientError) as ctx:
                hc.control("status", token="tok")
        self.assertEqual(ctx.exception.code, "io_error")


class CliTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.base = Path(self._tmp.name)
        self.repo = self.base / "repo"
        (self.repo / ".commands").mkdir(parents=True)
        self.data = self.base / "data"

    def run_cli(self, func, *args, **kwargs):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = func(*args, **kwargs)
        return rc, out.getvalue()

    def test_cli_status_queue_render(self):
        status_resp = {
            "ok": True, "code": "ok", "status": "ok", "protocol_version": 1, "daemon_pid": 99,
            "data_dir": r"C:\data", "job_max_seconds": 7200,
            "queue": {"concurrency": 1, "running": ["AAAA-BBBB"], "queued": ["CCCC-DDDD"]},
            "active_jobs": [{}, {}], "jobs_total": 5, "sessions_active": 2,
        }
        with mock.patch.object(cli, "_find_root", return_value=self.repo), \
                mock.patch.object(cli, "_install_info", return_value={"installed": False}), \
                mock.patch.object(cli, "_current_token", return_value="tok"), \
                mock.patch.object(cli, "_control", return_value=status_resp) as ctrl:
            rc, out = self.run_cli(cli.cmd_status)
        self.assertEqual(rc, 0)
        self.assertEqual(ctrl.call_args[0][0], "status")
        self.assertEqual(ctrl.call_args.kwargs.get("token"), "tok")
        self.assertIn("daemon=online", out)
        self.assertIn("protocol=1", out)
        self.assertIn("jobs_active=2", out)
        self.assertIn("running=AAAA-BBBB", out)
        self.assertIn("queued=CCCC-DDDD", out)

        queue_resp = {
            "ok": True, "queue": {"concurrency": 1, "running": ["AAAA-BBBB"], "queued": [],
                                  "running_count": 1, "queued_count": 0},
            "jobs": [{"id": "AAAA-BBBB", "status": "running", "task": "test.full", "args": ["--reason", "x"],
                      "session_id": "s1", "root": r"C:\repo"}],
        }
        with mock.patch.object(cli, "_find_root", return_value=self.repo), \
                mock.patch.object(cli, "_current_token", return_value="tok"), \
                mock.patch.object(cli, "_control", return_value=queue_resp) as ctrl:
            rc, out = self.run_cli(cli.cmd_queue)
        self.assertEqual(rc, 0)
        self.assertEqual(ctrl.call_args[0][0], "queue")
        self.assertEqual(ctrl.call_args.kwargs.get("token"), "tok")
        self.assertIn("running=1 queued=0", out)
        self.assertIn("AAAA-BBBB", out)
        self.assertIn("test.full --reason x", out)

        # 当前会话 token 无法解析: 不发控制帧直接失败
        with mock.patch.object(cli, "_find_root", return_value=self.repo), \
                mock.patch.object(cli, "_install_info", return_value={"installed": False}), \
                mock.patch.object(cli, "_current_token", side_effect=cli.StateError("session_invalid", "bad")), \
                mock.patch.object(cli, "_control", side_effect=AssertionError("无 token 不应发控制帧")):
            rc, out = self.run_cli(cli.cmd_status)
        self.assertEqual(rc, 1)
        self.assertIn("[STOP] host.status", out)

        with mock.patch.object(cli, "_find_root", return_value=self.repo), \
                mock.patch.object(cli, "_install_info", return_value={"installed": False}), \
                mock.patch.object(cli, "_current_token", return_value="tok"), \
                mock.patch.object(cli, "_control", return_value={
                    "ok": False, "code": "pipe_unavailable", "message": "无法连接",
                }):
            rc, out = self.run_cli(cli.cmd_status)
        self.assertEqual(rc, 1)
        self.assertIn("[STOP] host.status", out)
        self.assertIn("state=offline", out)
        self.assertIn("host.install", out)
        self.assertIn("commands-host", out)

    def test_cli_job_list_log_cancel_and_candidates(self):
        jobs = [
            {"id": "ID-0002", "status": "done", "task": "t2", "args": [], "rc": 0, "elapsed": 2.5},
            {"id": "ID-0001", "status": "failed", "task": "t1", "args": ["a"], "rc": 1, "elapsed": 1.0},
        ]
        with mock.patch.object(cli, "_find_root", return_value=self.repo), \
                mock.patch.object(cli, "_current_token", return_value="tok"), \
                mock.patch.object(cli, "_control", return_value={"ok": True, "jobs": jobs}) as ctrl:
            rc, out = self.run_cli(cli.cmd_job_list)
        self.assertEqual(rc, 0)
        self.assertIn("ID-0002", out)
        self.assertIn("ID-0001", out)
        self.assertIn("rc=1", out)
        self.assertEqual(ctrl.call_args[0][0], "job.list")
        self.assertEqual(ctrl.call_args.kwargs.get("token"), "tok")

        with mock.patch.object(cli, "_find_root", return_value=self.repo), \
                mock.patch.object(cli, "_current_token", return_value="tok"), \
                mock.patch.object(cli, "_control", return_value={"ok": True, "jobs": jobs}):
            rc, out = self.run_cli(cli.cmd_job_list, last_only=True)
        self.assertEqual(rc, 0)
        self.assertIn("ID-0002", out)
        self.assertNotIn("ID-0001", out)

        # log --last 分块拼接; 第二块固定用解析出的精确 id
        responses = [
            {"ok": True, "job": "ID-0002", "content": "第一块", "offset": 9, "eof": False, "status": "running"},
            {"ok": True, "job": "ID-0002", "content": "第二块\n", "offset": 17, "eof": True, "status": "done"},
        ]
        calls = []

        def fake_control(op, *, allow_start=True, **fields):
            calls.append((op, dict(fields)))
            return responses[len(calls) - 1]

        with mock.patch.object(cli, "_find_root", return_value=self.repo), \
                mock.patch.object(cli, "_current_token", return_value="tok"), \
                mock.patch.object(cli, "_control", side_effect=fake_control):
            rc, out = self.run_cli(cli.cmd_job_log, None, last=True)
        self.assertEqual(rc, 0)
        self.assertEqual(out, "第一块第二块\n")
        self.assertEqual(calls[0][0], "job.log")
        self.assertTrue(calls[0][1]["last"])
        self.assertTrue(calls[0][1]["job"] == "")
        self.assertEqual(calls[1][0], "job.log")
        self.assertEqual(calls[1][1]["job"], "ID-0002")
        self.assertFalse(calls[1][1]["last"])
        self.assertEqual(calls[1][1]["offset"], 9)

        # 未命中候选最多显示 3 条且不自动采用
        candidates = ["AAAA-0001", "AAAA-0002", "AAAA-0003", "AAAA-0004"]
        with mock.patch.object(cli, "_find_root", return_value=self.repo), \
                mock.patch.object(cli, "_current_token", return_value="tok"), \
                mock.patch.object(cli, "_control", return_value={
                    "ok": False, "code": "job_not_found", "message": "作业不存在", "candidates": candidates,
                }):
            rc, out = self.run_cli(cli.cmd_job_log, "AAAA-0000")
        self.assertEqual(rc, 1)
        self.assertIn("近似候选", out)
        for c in candidates[:3]:
            self.assertIn(c, out)
        self.assertNotIn(candidates[3], out)

        with mock.patch.object(cli, "_find_root", return_value=self.repo), \
                mock.patch.object(cli, "_current_token", return_value="tok"), \
                mock.patch.object(cli, "_control", return_value={"ok": True, "job": "ID-0002"}) as ctrl:
            rc, out = self.run_cli(cli.cmd_job_cancel, "ID-0002")
        self.assertEqual(rc, 0)
        self.assertIn("cancelled job=ID-0002", out)
        self.assertEqual(ctrl.call_args[0][0], "job.cancel")

        rc, out = self.run_cli(cli.cmd_job_log, "ID-0002", last=True)
        self.assertEqual(rc, 1)
        self.assertIn("只能二选一", out)
        rc, out = self.run_cli(cli.cmd_job_cancel, None, last=False)
        self.assertEqual(rc, 1)
        self.assertIn("需要作业 id 或 --last", out)

    def test_cli_job_cancel_error_paths(self):
        for code, message in (
            ("cancel_timeout", "等待作业 ID-0002 强杀终态超时(8s)"),
            ("cancel_failed", "强杀作业 ID-0002 失败: OSError: terminate denied"),
            ("job_not_found", "作业不存在(当前会话): ID-0002"),
            ("not_cancellable", "作业 ID-0002 当前状态: done, 无法取消(仅排队或运行中作业可取消)"),
        ):
            with mock.patch.object(cli, "_find_root", return_value=self.repo), \
                    mock.patch.object(cli, "_current_token", return_value="tok"), \
                    mock.patch.object(cli, "_control", return_value={
                        "ok": False, "code": code, "message": message,
                    }):
                rc, out = self.run_cli(cli.cmd_job_cancel, "ID-0002")
            self.assertEqual(rc, 1, f"{code} 必须返回 rc=1, 不谎报成功")
            self.assertIn("[STOP] host.job", out)
            self.assertIn(message, out)
            self.assertIn(f"({code})", out)
            self.assertNotIn("cancelled job=", out)

    def test_cli_bad_token_error_hints_session_ensure(self):
        with mock.patch.object(cli, "_find_root", return_value=self.repo), \
                mock.patch.object(cli, "_install_info", return_value={"installed": False}), \
                mock.patch.object(cli, "_current_token", return_value="tok"), \
                mock.patch.object(cli, "_control", return_value={
                    "ok": False, "code": "bad_token", "message": "token 未登记",
                }):
            rc, out = self.run_cli(cli.cmd_status)
        self.assertEqual(rc, 1)
        self.assertIn("[STOP] host.status", out)
        self.assertIn("token 未登记 (bad_token)", out)
        self.assertIn("state=online token=rejected", out)
        self.assertNotIn("state=offline", out)
        self.assertIn("会话登记 `commands run host.session -- ensure`", out)

        with mock.patch.object(cli, "_find_root", return_value=self.repo), \
                mock.patch.object(cli, "_install_info", return_value={"installed": False}), \
                mock.patch.object(cli, "_current_token", return_value="tok"), \
                mock.patch.object(cli, "_control", return_value={
                    "ok": False, "code": "job_not_found", "message": "作业不存在",
                }):
            rc, out = self.run_cli(cli.cmd_status)
        self.assertEqual(rc, 1)
        self.assertNotIn("host.session -- ensure", out)

    def test_current_session_id_multi_harness(self):
        import host_session as hsess

        # DoubaoWork 标识优先(既有行为保持不变)
        self.assertEqual(
            hsess.current_session_id({"MCP_VM_CONVERSATION_ID": "conv-a", "CODEBUDDY_SESSION_ID": "conv-b"}),
            "conv-a",
        )
        # 仅 WorkBuddy 注入时命中其次候选(本改动核心: 走主路径而非 clone token 兜底)
        self.assertEqual(
            hsess.current_session_id({"CODEBUDDY_SESSION_ID": "73430ab3-fd32-47a6-8f8d-1f99486b4e97"}),
            "73430ab3-fd32-47a6-8f8d-1f99486b4e97",
        )
        # 首选为空/空白时跳过, 取次选(空串值不算有效标识)
        self.assertEqual(
            hsess.current_session_id({"MCP_VM_CONVERSATION_ID": "  ", "CODEBUDDY_SESSION_ID": "conv-b"}),
            "conv-b",
        )
        # 两端都缺或都空 -> 空串, 由 ensure_current_session 走 clone token 兜底
        self.assertEqual(hsess.current_session_id({}), "")
        self.assertEqual(
            hsess.current_session_id({"MCP_VM_CONVERSATION_ID": "", "CODEBUDDY_SESSION_ID": "  "}), ""
        )
        # ensure_current_session 用同一取值: WorkBuddy 标识落到主路径会话 id, 不建 clone token 文件
        with mock.patch.dict(os.environ, {"CODEBUDDY_SESSION_ID": "conv-wb-main"}, clear=False):
            os.environ.pop("MCP_VM_CONVERSATION_ID", None)
            record = hsess.ensure_current_session(self.repo, data_dir=self.data)
        self.assertEqual(record["id"], "conv-wb-main")
        self.assertFalse((self.repo / hsess.SESSION_TOKEN_REL).exists(), "主路径命中不应建 clone token 文件")

    def test_cli_session_pipe_first_and_local_fallback(self):
        env = {
            "COMMANDS_HOST_DATA_DIR": str(self.data),
            "MCP_VM_CONVERSATION_ID": "conv-cli",
        }
        with mock.patch.dict(os.environ, env, clear=False), \
                mock.patch.object(cli, "_find_root", return_value=self.repo):
            # 管道优先: daemon 在线时完全不走本地登记
            pipe_resp = {
                "ok": True, "session": "conv-pipe", "token": "dh-pipe-token",
                "session_info": {"id": "conv-pipe", "root": str(self.repo), "token": "dh-pipe-token"},
            }
            with mock.patch.object(cli, "_control", return_value=pipe_resp) as ctrl, \
                    mock.patch.object(cli.host_session, "ensure_current_session", side_effect=AssertionError("不应绕过管道")):
                rc, out = self.run_cli(cli.cmd_session_ensure)
            self.assertEqual(rc, 0)
            self.assertIn("session=conv-pipe", out)
            self.assertIn("token=dh-pipe-token", out)
            self.assertEqual(ctrl.call_args[0][0], "session.ensure")
            self.assertFalse(ctrl.call_args.kwargs.get("allow_start", True))

            # 管道离线 -> 本地登记兜底
            offline = {"ok": False, "code": "pipe_unavailable", "message": "offline"}
            with mock.patch.object(cli, "_control", return_value=offline):
                rc, out = self.run_cli(cli.cmd_session_ensure)
            self.assertEqual(rc, 0)
            self.assertIn("session=conv-cli", out)
            token_lines = [ln for ln in out.splitlines() if ln.startswith("token=")]
            self.assertEqual(len(token_lines), 1)
            token = token_lines[0].split("=", 1)[1]
            self.assertTrue(host_ids.validate_token(token))

            with mock.patch.object(cli, "_control", return_value=offline):
                rc, out = self.run_cli(cli.cmd_session_list)
            self.assertEqual(rc, 0)
            self.assertIn("conv-cli", out)

            with mock.patch.object(cli, "_control", return_value=offline):
                rc, out = self.run_cli(cli.cmd_session_end)
            self.assertEqual(rc, 0)
            self.assertIn("session=conv-cli ended=yes", out)

            with mock.patch.object(cli, "_control", return_value=offline):
                rc, out = self.run_cli(cli.cmd_session_list)
            self.assertEqual(rc, 0)
            self.assertNotIn("conv-cli", out)
            with mock.patch.object(cli, "_control", return_value=offline):
                rc, out = self.run_cli(cli.cmd_session_list, include_ended=True)
            self.assertIn("conv-cli", out)
            self.assertIn("ended=", out)

            # 非 Windows: 管道返回 unsupported_os 同样回落本地登记
            unsupported = {"ok": False, "code": "unsupported_os", "message": "仅 Windows"}
            with mock.patch.object(cli, "_control", return_value=unsupported):
                rc, out = self.run_cli(cli.cmd_session_ensure)
            self.assertEqual(rc, 0)
            self.assertIn("session=conv-cli", out)

            # 无 harness 会话标识: clone token 文件兜底 + end 后清理失效 token 文件
            # 两个候选变量都要清: 测试环境可能注入 CODEBUDDY_SESSION_ID(WorkBuddy harness)
            with mock.patch.dict(os.environ, env, clear=False):
                os.environ.pop("MCP_VM_CONVERSATION_ID", None)
                os.environ.pop("CODEBUDDY_SESSION_ID", None)
                with mock.patch.object(cli, "_control", return_value=offline):
                    rc, out = self.run_cli(cli.cmd_session_ensure)
                self.assertEqual(rc, 0)
                token_file = self.repo / ".commands" / "host" / "session.token"
                self.assertTrue(token_file.is_file())
                token2 = token_file.read_text(encoding="utf-8").strip()
                self.assertTrue(host_ids.validate_token(token2))
                with mock.patch.object(cli, "_control", return_value=offline):
                    rc, out = self.run_cli(cli.cmd_session_end)
                self.assertEqual(rc, 0)
                self.assertIn("ended=yes", out)
                self.assertFalse(token_file.exists(), "end 吊销后应清理失效 clone token 文件")
                with mock.patch.object(cli, "_control", return_value=offline):
                    rc, out = self.run_cli(cli.cmd_session_ensure)
                self.assertNotIn(token2, out, "重建会话不得复用已吊销 token")

    def test_cli_session_end_pipe_online_and_targets(self):
        env = {"COMMANDS_HOST_DATA_DIR": str(self.data)}
        verbose_env = dict(env)
        with mock.patch.dict(os.environ, verbose_env, clear=False), \
                mock.patch.object(cli, "_find_root", return_value=self.repo):
            os.environ.pop("MCP_VM_CONVERSATION_ID", None)
            os.environ.pop("CODEBUDDY_SESSION_ID", None)
            service = hs.HostService(self.data, job_max_seconds=60)
            self.addCleanup(service.close)

            def pipe(op, *, allow_start=True, **fields):
                self.assertFalse(allow_start, "session.end 在线路径不应触发拉起")
                return service.handle(HostControlRequest(op=op, **fields))

            # 目标 token: 管道在线走 daemon 停用, 旧 token 立刻失效(job.list 返回 bad_token)
            token_a = service.sessions.ensure_session(self.repo, "conv-token")["token"]
            with mock.patch.object(cli, "_control", side_effect=pipe) as ctrl:
                rc, out = self.run_cli(cli.cmd_session_end, token_a)
            self.assertEqual(rc, 0)
            self.assertIn("session=conv-token ended=yes", out)
            self.assertEqual(ctrl.call_args[0][0], "session.end")
            self.assertEqual(ctrl.call_args.kwargs.get("token"), token_a)
            self.assertEqual(ctrl.call_args.kwargs.get("session_id"), "conv-token")
            gone = service.handle(HostControlRequest(op="job.list", token=token_a))
            self.assertFalse(gone["ok"], gone)
            self.assertEqual(gone["code"], "bad_token")

            # 目标 session_id: 本地查出该会话 token 再走管道交叉校验
            token_b = service.sessions.ensure_session(self.repo, "conv-by-id")["token"]
            with mock.patch.object(cli, "_control", side_effect=pipe) as ctrl:
                rc, out = self.run_cli(cli.cmd_session_end, "conv-by-id")
            self.assertEqual(rc, 0)
            self.assertIn("session=conv-by-id ended=yes", out)
            self.assertEqual(ctrl.call_args.kwargs.get("token"), token_b)
            self.assertEqual(ctrl.call_args.kwargs.get("session_id"), "conv-by-id")
            self.assertFalse(service.handle(HostControlRequest(op="job.list", token=token_b))["ok"])

            # 当前 env 会话: 无参 end 取 env 对应 token 并在管道停用
            token_c = service.sessions.ensure_session(self.repo, "conv-current")["token"]
            with mock.patch.dict(os.environ, {"MCP_VM_CONVERSATION_ID": "conv-current"}), \
                    mock.patch.object(cli, "_control", side_effect=pipe) as ctrl:
                rc, out = self.run_cli(cli.cmd_session_end)
            self.assertEqual(rc, 0)
            self.assertIn("session=conv-current ended=yes", out)
            self.assertEqual(ctrl.call_args.kwargs.get("token"), token_c)

            # clone token 目标: 在线 end 成功后清理已失效的 clone token 文件
            clone_token = hsess.ensure_clone_token_file(self.repo, data_dir=self.data)
            token_file = self.repo / hsess.SESSION_TOKEN_REL
            self.assertTrue(token_file.is_file())
            with mock.patch.object(cli, "_control", side_effect=pipe) as ctrl:
                rc, out = self.run_cli(cli.cmd_session_end, clone_token)
            self.assertEqual(rc, 0)
            self.assertIn("ended=yes", out)
            self.assertEqual(ctrl.call_args.kwargs.get("token"), clone_token)
            self.assertFalse(token_file.exists(), "在线 end 吊销后应清理失效 clone token 文件")
            self.assertFalse(service.handle(HostControlRequest(op="job.list", token=clone_token))["ok"])

    def test_cli_session_end_resolves_aliases(self):
        env = {"COMMANDS_HOST_DATA_DIR": str(self.data)}
        with mock.patch.dict(os.environ, env, clear=False), \
                mock.patch.object(cli, "_find_root", return_value=self.repo):
            os.environ.pop("MCP_VM_CONVERSATION_ID", None)
            os.environ.pop("CODEBUDDY_SESSION_ID", None)
            service = hs.HostService(self.data, job_max_seconds=60)
            self.addCleanup(service.close)
            offline = {"ok": False, "code": "pipe_unavailable", "message": "offline"}

            # 别名会话: ensure_session 因 clone token 并入父会话产生 aliases
            parent = service.sessions.ensure_session(self.repo, "conv-alias-parent")
            token = parent["token"]
            merged = service.sessions.ensure_session(self.repo, "conv-alias-child", clone_token=token)
            self.assertEqual(merged["id"], "conv-alias-parent")

            # 无参 end + env 为别名: CLI 解析出主会话记录并下发主会话 id, daemon 接受并吊销
            def pipe(op, *, allow_start=True, **fields):
                return service.handle(HostControlRequest(op=op, **fields))

            with mock.patch.dict(os.environ, {"MCP_VM_CONVERSATION_ID": "conv-alias-child"}), \
                    mock.patch.object(cli, "_control", side_effect=pipe) as ctrl:
                rc, out = self.run_cli(cli.cmd_session_end)
            self.assertEqual(rc, 0)
            self.assertIn("session=conv-alias-parent ended=yes", out)
            self.assertEqual(ctrl.call_args.kwargs.get("token"), token)
            self.assertEqual(ctrl.call_args.kwargs.get("session_id"), "conv-alias-parent")
            self.assertFalse(service.handle(HostControlRequest(op="job.list", token=token))["ok"])

        # 显式按别名结束(离线回落): CLI 经 aliases 找到主会话并本地吊销, 不再报找不到会话/ended=no
        with mock.patch.dict(os.environ, env, clear=False), \
                mock.patch.object(cli, "_find_root", return_value=self.repo):
            os.environ.pop("MCP_VM_CONVERSATION_ID", None)
            os.environ.pop("CODEBUDDY_SESSION_ID", None)
            service2 = hs.HostService(self.data, job_max_seconds=60)
            self.addCleanup(service2.close)
            parent2 = service2.sessions.ensure_session(self.repo, "conv-alias-parent2")
            token2 = parent2["token"]
            service2.sessions.ensure_session(self.repo, "conv-alias-child2", clone_token=token2)
            with mock.patch.object(cli, "_control", return_value={"ok": False, "code": "pipe_unavailable", "message": "offline"}) as ctrl:
                rc, out = self.run_cli(cli.cmd_session_end, "conv-alias-child2")
            self.assertEqual(rc, 0)
            self.assertIn("session=conv-alias-parent2 ended=yes", out)
            self.assertEqual(ctrl.call_args.kwargs.get("token"), token2)
            self.assertEqual(ctrl.call_args.kwargs.get("session_id"), "conv-alias-parent2")
            self.assertFalse(service2.handle(HostControlRequest(op="job.list", token=token2))["ok"])

    def test_clone_token_concurrent_and_conflict_rotation(self):
        env = {"COMMANDS_HOST_DATA_DIR": str(self.data)}
        with mock.patch.dict(os.environ, env, clear=False), \
                mock.patch.object(cli, "_find_root", return_value=self.repo):
            # F14: 并发 ensure_clone_token_file 串行化, 所有调用拿到同一 token
            with ThreadPoolExecutor(max_workers=8) as pool:
                tokens = list(pool.map(
                    lambda _: hsess.ensure_clone_token_file(self.repo, data_dir=self.data),
                    range(8),
                ))
            self.assertEqual(len(set(tokens)), 1, f"并发应共享同一 token: {tokens}")
            token_file = self.repo / hsess.SESSION_TOKEN_REL
            self.assertEqual(token_file.read_text(encoding="utf-8").strip(), tokens[0])
            leftovers = [p.name for p in token_file.parent.iterdir() if ".tmp." in p.name]
            self.assertEqual(leftovers, [])
            store = SessionStore(self.data)
            record = store.resolve_token(tokens[0], touch=False)
            self.assertEqual(record["root"], os.path.normpath(os.path.realpath(self.repo)))

            # F1: 文件中的有效 token 已登记到其它 clone 根(token_conflict) -> 轮换覆盖并重新登记
            other = self.base / "other-repo"
            (other / ".commands").mkdir(parents=True)
            stale = str(host_ids.new_token())
            token_file.parent.mkdir(parents=True, exist_ok=True)
            token_file.write_text(stale + "\n", encoding="utf-8")
            other_record = store.register_token(stale, other)
            rotated = hsess.ensure_clone_token_file(self.repo, data_dir=self.data)
            self.assertNotEqual(rotated, stale)
            self.assertEqual(token_file.read_text(encoding="utf-8").strip(), rotated)
            self.assertEqual(store.resolve_token(rotated, touch=False)["root"],
                             os.path.normpath(os.path.realpath(self.repo)))
            self.assertEqual(
                store.resolve_token(stale, touch=False)["id"], other_record["id"],
                "其它 clone 根的登记不得被顶替",
            )
            self.assertTrue(host_ids.validate_token(rotated))

    def test_cli_parser_subcommands(self):
        with mock.patch.object(cli, "cmd_status", return_value=0) as status:
            self.assertEqual(cli.main(["status"]), 0)
            self.assertTrue(status.called)
        with mock.patch.object(cli, "cmd_queue", return_value=0) as queue_cmd:
            self.assertEqual(cli.main(["queue"]), 0)
            self.assertTrue(queue_cmd.called)
        with mock.patch.object(cli, "cmd_job_log", return_value=0) as log_cmd:
            self.assertEqual(cli.main(["job", "log", "--last"]), 0)
            log_cmd.assert_called_once_with(None, last=True)
        with mock.patch.object(cli, "cmd_job_cancel", return_value=0) as cancel_cmd:
            self.assertEqual(cli.main(["job", "cancel", "K7M2-X9QD"]), 0)
            cancel_cmd.assert_called_once_with("K7M2-X9QD", last=False)
        with mock.patch.object(cli, "cmd_job_list", return_value=0) as list_cmd:
            self.assertEqual(cli.main(["job", "list", "--last"]), 0)
            list_cmd.assert_called_once_with(last_only=True)
        with mock.patch.object(cli, "cmd_session_ensure", return_value=0) as ensure_cmd:
            self.assertEqual(cli.main(["session", "ensure"]), 0)
            self.assertTrue(ensure_cmd.called)
        with mock.patch.object(cli, "cmd_session_list", return_value=0) as slist_cmd:
            self.assertEqual(cli.main(["session", "list", "--all"]), 0)
            slist_cmd.assert_called_once_with(include_ended=True)
        with mock.patch.object(cli, "cmd_session_end", return_value=0) as end_cmd:
            self.assertEqual(cli.main(["session", "end", "conv-1"]), 0)
            end_cmd.assert_called_once_with("conv-1")


@unittest.skipUnless(sys.platform == "win32", "真实命名管道仅 Windows 可测")
class RealPipeControlTest(unittest.TestCase):
    def test_real_pipe_control_roundtrip(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        base = Path(tmp.name)
        repo = base / "repo"
        (repo / ".commands").mkdir(parents=True)
        (repo / "commands.cmd").write_text("@echo off\r\nexit /b 0\r\n", encoding="utf-8")
        data = base / "data"
        service = hs.HostService(data, job_max_seconds=60)
        self.addCleanup(service.close)
        token = service.sessions.ensure_session(repo, "sess-pipe")["token"]
        pipe_name = rf"\\.\pipe\commands-host-cli-{uuid.uuid4().hex[:12]}"
        mutex_name = r"Local\commands-host-cli-" + uuid.uuid4().hex[:12]
        daemon = hd.HostDaemon(pipe_name=pipe_name, mutex_name=mutex_name, handler=service.handle, on_start=service.startup)
        errors = []

        def serve():
            try:
                daemon.serve(max_connections=3)
            except Exception as exc:  # noqa: BLE001
                errors.append(exc)

        thread = threading.Thread(target=serve, daemon=True)
        thread.start()
        try:
            _wait_listening(pipe_name)
            with mock.patch.object(proto, "default_pipe_name", lambda user=None: pipe_name), \
                    mock.patch.object(hc, "_try_start_task", return_value=False):
                status = hc.control("status", token=token, allow_start=False)
                listed = hc.control("job.list", token=token, allow_start=False)
        finally:
            thread.join(timeout=10)
            if daemon._guard.owned:
                daemon._guard.release()
        self.assertEqual(errors, [])
        self.assertTrue(status["ok"], status)
        self.assertEqual(status["daemon_pid"], os.getpid())
        self.assertEqual(status["queue"]["concurrency"], 1)
        self.assertTrue(listed["ok"], listed)
        self.assertEqual(listed["session"], "sess-pipe")
        self.assertEqual(listed["jobs"], [])


if __name__ == "__main__":
    unittest.main()