"""host_service.py 单测: 请求校验/会话根绑定/递归兜底/队列等待与响应构造(全平台可跑)。

用 FakeExecutor 提供 run_job + process_in_any_job 注入 JobQueue(不真正起进程)。

## 测试计划
- test_done_response_has_output_and_log_path    完成作业: ok/status=done/rc=0/output 日志内容/log_path
- test_failed_response_includes_tail_and_path   失败作业: ok=False/code=failed/rc/log_tail 尾部/log_path
- test_terminal_statuses_render_failure         timed_out/cancelled/interrupted 响应形状与错误码
- test_wait_block_times_out_to_running          等待块到期未完成 -> ok=True status=running + job/elapsed
- test_detach_returns_immediately               detach=True 立即返回 running(不等待作业完成)
- test_bad_token_rejected_and_redacted         非法格式/未登记 token -> bad_token, 消息不含 token 原值
- test_cross_root_rejected_with_bound_message   会话绑定根外的 cwd -> cwd_outside_session + 「已绑定 clone」
- test_same_root_subdir_allowed                 同根子目录(含 commands.cmd)放行
- test_missing_commands_cmd_and_missing_dir_rejected  cwd 缺 commands.cmd / 不存在 -> bad_cwd 不入队
- test_host_marker_nonempty_rejected_no_enqueue host_marker 非空(任意键) -> recursion_blocked 不入队
- test_caller_in_job_tree_rejected_no_enqueue   调用方命中在跑作业进程树 -> recursion_blocked 不入队
- test_caller_created_required                   caller_created=0 -> caller_created_required(不允许仅凭 PID)
- test_startup_marks_unfinished_interrupted     startup 把 queued/running 标 interrupted 不重放, 终态不动(钉死 clock, 高负载下 elapsed 断言不飘)
- test_running_elapsed_uses_clock               running 响应 elapsed 由 started_at + clock 计算
- test_oversize_output_truncated_to_tail        超长日志只留末尾并注明全文路径
- test_non_request_object_bad_request           非 HostRequest 入参 -> bad_request
- test_queue_error_and_unexpected_exception_branches  队列拒绝/意外异常统一错误响应并脱敏
- test_submit_state_error_and_value_error_branches  queue.submit 抛 StateError/ValueError -> 对应 code + 脱敏
- test_outer_state_error_branch                  resolve_token 抛 StateError -> 外层 handle 捕获保留 code + 脱敏
"""
from __future__ import annotations

import sys
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))

import host_ids  # noqa: E402
import host_service as hs  # noqa: E402
from host_protocol import HostRequest  # noqa: E402
from host_state import JobStore, StateError  # noqa: E402

PID = 4242
CREATED = 133000000000000000
SESSION_ID = "sess-001"


class FakeExecutor:
    """测试执行器: 提供 run_job + process_in_any_job, 可控结果/阻塞/命中集合。"""

    def __init__(self):
        self.outcomes: dict[str, object] = {}
        self.hits: set[tuple[int, int]] = set()
        self.calls: list[dict] = []
        self.raise_on_run: Exception | None = None

    def process_in_any_job(self, pid: int, created: int = 0) -> bool:
        return (int(pid), int(created)) in self.hits

    def run_job(self, job: dict, *, timeout_seconds=None) -> dict:
        self.calls.append({"id": job["id"], "task": job["task"], "timeout_seconds": timeout_seconds})
        if self.raise_on_run is not None:
            raise self.raise_on_run
        outcome = self.outcomes.get(job["task"], {"status": "done", "rc": 0, "elapsed": 0.01})
        if callable(outcome):
            outcome = outcome(job)
        result = {
            "status": "done",
            "rc": 0,
            "elapsed": 0.01,
            "timed_out": False,
            "log_path": None,
            "error": None,
            "pid": 123,
        }
        result.update(outcome or {})
        return result


class ServiceTestBase(unittest.TestCase):
    def setUp(self):
        import tempfile

        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.base = Path(self._tmp.name)
        self.data = self.base / "data"
        self.repo = self.base / "repo"
        (self.repo / ".commands").mkdir(parents=True)
        (self.repo / "commands.cmd").write_text("@echo off\r\nexit /b 0\r\n", encoding="utf-8")
        self.executor = FakeExecutor()
        self.service = hs.HostService(self.data, executor=self.executor)
        self.session = self.service.sessions.ensure_session(self.repo, SESSION_ID)
        self.token = self.session["token"]

    def tearDown(self):
        self.service.close()

    def make_request(self, **overrides) -> HostRequest:
        values = {
            "token": self.token,
            "cwd": str(self.repo),
            "task": "test.full",
            "args": (),
            "caller_pid": PID,
            "caller_created": CREATED,
            "host_marker": {},
            "wait_seconds": 5.0,
            "detach": False,
        }
        values.update(overrides)
        return HostRequest(**values)

    def write_log(self, name: str, text: str) -> str:
        logs = self.data / "logs"
        logs.mkdir(parents=True, exist_ok=True)
        path = logs / name
        path.write_text(text, encoding="utf-8")
        return str(path)


class ResponseTest(ServiceTestBase):
    def test_done_response_has_output_and_log_path(self):
        log_path = self.write_log("ok.log", "inner line 1\n[ok] test.full\n")

        def outcome(job):
            target = self.write_log(f"{job['id']}.log", "inner line 1\n[ok] test.full\n")
            return {"status": "done", "rc": 0, "elapsed": 0.42, "log_path": target, "pid": 99}

        self.executor.outcomes["test.full"] = outcome
        resp = self.service.handle(self.make_request())
        self.assertTrue(resp["ok"], resp)
        self.assertEqual(resp["code"], "ok")
        self.assertEqual(resp["status"], "done")
        self.assertEqual(resp["job"], self.service.store.list_jobs()[0]["id"])
        self.assertEqual(resp["rc"], 0)
        self.assertAlmostEqual(resp["elapsed"], 0.42)
        self.assertIn("inner line 1", resp["output"])
        self.assertIn("[ok] test.full", resp["output"])
        self.assertTrue(resp["log_path"].endswith(".log"))
        self.assertTrue(Path(log_path).exists())

    def test_failed_response_includes_tail_and_path(self):
        lines = "\n".join(f"log-line-{i:03d}" for i in range(1, 61)) + "\n"

        def outcome(job):
            target = self.write_log(f"{job['id']}.log", lines)
            return {"status": "failed", "rc": 2, "elapsed": 1.5, "log_path": target, "error": None}

        self.executor.outcomes["test.full"] = outcome
        resp = self.service.handle(self.make_request())
        self.assertFalse(resp["ok"])
        self.assertEqual(resp["code"], "failed")
        self.assertEqual(resp["status"], "failed")
        self.assertEqual(resp["rc"], 2)
        self.assertAlmostEqual(resp["elapsed"], 1.5)
        self.assertIn("log-line-060", resp["log_tail"])
        self.assertNotIn("log-line-001", resp["log_tail"])
        self.assertTrue(resp["log_path"].endswith(".log"))

    def test_terminal_statuses_render_failure(self):
        log_path = self.write_log("term.log", "boom line\n")
        cases = [
            ({"id": "K7M2-X9QD", "status": "timed_out", "rc": 1, "elapsed": 3.0, "log_path": log_path}, "timed_out"),
            ({"id": "K7M2-X9QD", "status": "cancelled", "rc": None, "elapsed": None, "log_path": None}, "cancelled"),
            (
                {"id": "K7M2-X9QD", "status": "interrupted", "rc": None, "elapsed": 0.5, "log_path": None,
                 "error": "daemon_restart"},
                "interrupted",
            ),
        ]
        for record, code in cases:
            with self.subTest(code=code):
                resp = self.service._build_response(record)
                self.assertFalse(resp["ok"])
                self.assertEqual(resp["code"], code)
                self.assertEqual(resp["status"], code)
                self.assertEqual(resp["job"], "K7M2-X9QD")
                if code == "timed_out":
                    self.assertIn("boom line", resp["log_tail"])
                    self.assertEqual(resp["rc"], 1)
                if code == "interrupted":
                    self.assertIn("daemon_restart", resp["message"])

    def test_wait_block_times_out_to_running(self):
        gate = threading.Event()
        entered = threading.Event()
        self.addCleanup(gate.set)

        def slow(job):
            entered.set()
            gate.wait(10)
            return {"status": "done", "rc": 0, "elapsed": 0.2}

        self.executor.outcomes["test.full"] = slow
        started = time.monotonic()
        resp = self.service.handle(self.make_request(wait_seconds=0.05))
        elapsed = time.monotonic() - started
        self.assertTrue(entered.is_set())
        self.assertLess(elapsed, 3.0)
        self.assertTrue(resp["ok"], resp)
        self.assertEqual(resp["status"], "running")
        self.assertTrue(resp["job"])
        self.assertIn("elapsed", resp)
        gate.set()
        self.assertTrue(self.service.queue.wait_idle(5))

    def test_detach_returns_immediately(self):
        gate = threading.Event()
        self.addCleanup(gate.set)

        def slow(job):
            gate.wait(10)
            return {"status": "done", "rc": 0, "elapsed": 0.2}

        self.executor.outcomes["test.full"] = slow
        started = time.monotonic()
        resp = self.service.handle(self.make_request(wait_seconds=10.0, detach=True))
        elapsed = time.monotonic() - started
        self.assertLess(elapsed, 2.0)
        self.assertTrue(resp["ok"], resp)
        self.assertEqual(resp["status"], "running")
        self.assertTrue(resp["job"])
        gate.set()
        self.assertTrue(self.service.queue.wait_idle(5))

    def test_running_elapsed_uses_clock(self):
        service = hs.HostService(self.base / "clock-data", executor=FakeExecutor(), clock=lambda: 105.5)
        self.addCleanup(service.close)
        resp = service._build_response({"id": "K7M2-X9QD", "status": "running", "started_at": 100.0})
        self.assertEqual(resp["status"], "running")
        self.assertAlmostEqual(resp["elapsed"], 5.5)

    def test_oversize_output_truncated_to_tail(self):
        big = ("a" * 1000 + "\n") * 300
        path = self.write_log("big.log", "HEAD-MARKER\n" + big + "TAIL-MARKER\n")
        resp = self.service._build_response(
            {"id": "K7M2-X9QD", "status": "done", "rc": 0, "elapsed": 1.0, "log_path": path}
        )
        self.assertTrue(resp["ok"])
        self.assertIn("输出过长", resp["output"])
        self.assertIn("TAIL-MARKER", resp["output"])
        self.assertNotIn("HEAD-MARKER", resp["output"])
        self.assertLess(len(resp["output"]), hs.MAX_OUTPUT_BYTES + 1024)

    def test_non_request_object_bad_request(self):
        resp = self.service.handle({"token": self.token})
        self.assertFalse(resp["ok"])
        self.assertEqual(resp["code"], "bad_request")

    def test_queue_error_and_unexpected_exception_branches(self):
        # 队列已关闭 -> queue_closed(QueueError 分支)
        self.service.queue.shutdown(wait=False)
        resp = self.service.handle(self.make_request())
        self.assertFalse(resp["ok"])
        self.assertEqual(resp["code"], "queue_closed")

        # 意外异常 -> internal_error 且脱敏
        service = hs.HostService(self.base / "err-data", executor=self.executor)
        self.addCleanup(service.close)
        token = service.sessions.ensure_session(self.repo, "sess-err")["token"]

        def boom(req):
            raise RuntimeError(f"token leaked {token}")

        service._handle = boom
        resp = service.handle(HostRequest(token=token, cwd=str(self.repo), task="test.full", caller_pid=1, caller_created=1))
        self.assertFalse(resp["ok"])
        self.assertEqual(resp["code"], "internal_error")
        self.assertNotIn(token, resp["message"])
        self.assertIn("[token]", resp["message"])

        # 畸形会话记录缺少 root -> session_invalid
        service2 = hs.HostService(self.base / "bad-sess", executor=self.executor)
        self.addCleanup(service2.close)
        token2 = service2.sessions.ensure_session(self.repo, "sess-bad")["token"]
        orig = service2.sessions.resolve_token
        service2.sessions.resolve_token = lambda raw, **kw: {"id": "sess-bad", "token": token2}
        resp = service2.handle(
            HostRequest(token=token2, cwd=str(self.repo), task="test.full", caller_pid=PID, caller_created=CREATED)
        )
        self.assertFalse(resp["ok"])
        self.assertEqual(resp["code"], "session_invalid")
        service2.sessions.resolve_token = orig

    def test_submit_state_error_and_value_error_branches(self):
        token = self.token
        cases = (
            (StateError("bad_root", f"会话根非法 {token}"), "bad_root"),
            (ValueError(f"参数非法 {token}"), "bad_request"),
        )
        for exc, expected_code in cases:
            with self.subTest(code=expected_code):
                with mock.patch.object(self.service.queue, "submit", side_effect=exc):
                    resp = self.service.handle(self.make_request())
                self.assertFalse(resp["ok"], resp)
                self.assertEqual(resp["code"], expected_code)
                self.assertNotIn(token, resp["message"])
                self.assertIn("[token]", resp["message"])
        self.assertEqual(self.executor.calls, [])

    def test_outer_state_error_branch(self):
        service = hs.HostService(self.base / "outer-state", executor=self.executor)
        self.addCleanup(service.close)
        token = service.sessions.ensure_session(self.repo, "sess-outer")["token"]
        err = StateError("session_store_corrupt", f"会话登记表损坏 {token}")
        with mock.patch.object(service.sessions, "resolve_token", side_effect=err):
            resp = service.handle(
                HostRequest(token=token, cwd=str(self.repo), task="test.full", caller_pid=PID, caller_created=CREATED)
            )
        self.assertFalse(resp["ok"], resp)
        self.assertEqual(resp["code"], "session_store_corrupt")
        self.assertNotIn(token, resp["message"])
        self.assertIn("[token]", resp["message"])
        self.assertEqual(self.executor.calls, [])


class ValidationTest(ServiceTestBase):
    def test_bad_token_rejected_and_redacted(self):
        bad = self.service.handle(self.make_request(token="not-a-token"))
        self.assertFalse(bad["ok"])
        self.assertEqual(bad["code"], "bad_token")

        unregistered = host_ids.new_token()
        resp = self.service.handle(self.make_request(token=unregistered))
        self.assertFalse(resp["ok"])
        self.assertEqual(resp["code"], "bad_token")
        self.assertIn("未登记", resp["message"])
        self.assertNotIn(unregistered, resp["message"])
        self.assertNotIn(host_ids.token_key(unregistered), resp["message"])
        self.assertEqual(self.service.store.list_jobs(), [])

    def test_cross_root_rejected_with_bound_message(self):
        other = self.base / "other-repo"
        (other / ".commands").mkdir(parents=True)
        (other / "commands.cmd").write_text("@echo off\r\nexit /b 0\r\n", encoding="utf-8")
        resp = self.service.handle(self.make_request(cwd=str(other)))
        self.assertFalse(resp["ok"])
        self.assertEqual(resp["code"], "cwd_outside_session")
        self.assertIn("当前会话已绑定 clone", resp["message"])
        self.assertIn(str(self.repo.resolve()).lower(), resp["message"].lower())
        self.assertEqual(self.service.store.list_jobs(), [])
        self.assertEqual(self.executor.calls, [])

    def test_same_root_subdir_allowed(self):
        sub = self.repo / "pkg" / "scripts"
        sub.mkdir(parents=True)
        (sub / "commands.cmd").write_text("@echo off\r\nexit /b 0\r\n", encoding="utf-8")
        resp = self.service.handle(self.make_request(cwd=str(sub), wait_seconds=5.0))
        self.assertTrue(resp["ok"], resp)
        self.assertEqual(resp["status"], "done")
        job = self.service.store.list_jobs()[0]
        self.assertEqual(Path(job["cwd"]), sub.resolve())
        self.assertEqual(Path(job["root"]), self.repo.resolve())

    def test_missing_commands_cmd_and_missing_dir_rejected(self):
        root2 = self.base / "repo-no-cmd"
        (root2 / ".commands").mkdir(parents=True)
        sess2 = self.service.sessions.ensure_session(root2, "sess-no-cmd")
        resp = self.service.handle(self.make_request(token=sess2["token"], cwd=str(root2)))
        self.assertFalse(resp["ok"])
        self.assertEqual(resp["code"], "bad_cwd")
        self.assertIn("commands.cmd", resp["message"])

        resp2 = self.service.handle(self.make_request(cwd=str(self.repo / "no-such-subdir")))
        self.assertFalse(resp2["ok"])
        self.assertEqual(resp2["code"], "bad_cwd")
        self.assertEqual(self.service.store.list_jobs(), [])

    def test_host_marker_nonempty_rejected_no_enqueue(self):
        for marker in ({"COMMANDS_HOST_JOB": "K7M2-X9QD"}, {"ANY_KEY": "1"}):
            with self.subTest(marker=marker):
                resp = self.service.handle(self.make_request(host_marker=marker))
                self.assertFalse(resp["ok"])
                self.assertEqual(resp["code"], "recursion_blocked")
        self.assertEqual(self.service.store.list_jobs(), [])
        self.assertEqual(self.executor.calls, [])

    def test_caller_in_job_tree_rejected_no_enqueue(self):
        self.executor.hits.add((PID, CREATED))
        resp = self.service.handle(self.make_request())
        self.assertFalse(resp["ok"])
        self.assertEqual(resp["code"], "recursion_blocked")
        self.assertIn("进程树", resp["message"])
        self.assertEqual(self.service.store.list_jobs(), [])
        self.assertEqual(self.executor.calls, [])

    def test_caller_created_required(self):
        resp = self.service.handle(self.make_request(caller_created=0))
        self.assertFalse(resp["ok"])
        self.assertEqual(resp["code"], "caller_created_required")
        self.assertEqual(self.service.store.list_jobs(), [])

    def test_startup_marks_unfinished_interrupted(self):
        # startup 与断言各读一次 clock; 默认 time.time 在满载闸门下两次可读差近 2s,
        # 把 clock 钉死成常量后 elapsed 仍是 started_at=102 到 startup 的差, 断言强度不变。
        self.service._clock = lambda: 200.0
        store = JobStore(self.data)
        queued = store.create_job(session_id=SESSION_ID, root=str(self.repo), cwd=str(self.repo), task="q.task", now=100.0)
        running = store.create_job(session_id=SESSION_ID, root=str(self.repo), cwd=str(self.repo), task="r.task", now=101.0)
        store.update_job(running["id"], status="running", started_at=102.0)
        done = store.create_job(session_id=SESSION_ID, root=str(self.repo), cwd=str(self.repo), task="d.task", now=103.0)
        store.update_job(done["id"], status="done", rc=0, finished_at=104.0)

        affected = self.service.startup()
        self.assertCountEqual(affected, [queued["id"], running["id"]])
        q = store.require_job(queued["id"])
        r = store.require_job(running["id"])
        d = store.require_job(done["id"])
        self.assertEqual(q["status"], "interrupted")
        self.assertEqual(q["error"], "daemon_restart")
        self.assertEqual(r["status"], "interrupted")
        self.assertEqual(r["error"], "daemon_restart")
        self.assertAlmostEqual(r["elapsed"], self.service._clock() - 102.0, delta=0.5)
        self.assertEqual(d["status"], "done")
        self.assertEqual(d["error"], None)
        # 不重放: 队列为空且执行器没被调用
        self.assertEqual(self.service.queue.snapshot()["queued"], [])
        self.assertEqual(self.service.queue.snapshot()["running"], [])
        self.assertEqual(self.executor.calls, [])


if __name__ == "__main__":
    unittest.main()