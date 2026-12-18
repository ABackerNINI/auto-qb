"""宿主转发 S4 引擎交互终端跟随输出单测(commands 引擎 run.py 的 _host_follow / 交互分支)。

## 测试计划
- test_interactive_detection_safe             isatty 判定 stdout/stderr 任一 TTY 为真, 全假/全异常为假
- test_host_follow_streams_chunks_to_done     detach 提交拿 job + job.log 分块增量打印 + done rc=0 返回 0
- test_host_follow_done_multichunk_waits_eof  终态 done 但日志跨多块(eof=False)继续拉取到 eof 再返回 0
- test_host_follow_failed_multichunk_waits_eof 终态 failed 跨多块继续拉取, 拼全日志后渲染 [FAIL] 返回 1
- test_host_follow_non_terminal_polls_then_done 非终态空进度 eof=False sleep 轮询, 后续 done 返回 0
- test_host_follow_failure_renders_fail       终态失败打印 [FAIL] + 日志位置并返回 1
- test_host_follow_keyboard_interrupt_keeps_job Ctrl-C 停止跟随打印 running job=… 并返回 0
- test_host_forward_interactive_uses_follow   交互终端且未 --detach/--host-wait 时走跟随分支
- test_host_forward_noninteractive_wait_block 非交互仍按等待时间块提交(行为不变)
- test_host_forward_detach_skips_follow       --detach 或显式 --host-wait 不走跟随分支
"""
from __future__ import annotations

import contextlib
import importlib.util
import io
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

ENGINE_PATH = Path(__file__).resolve().parents[3] / ".agents" / "skills" / "commands" / "scripts" / "run.py"


def load_engine():
    spec = importlib.util.spec_from_file_location("_commands_engine_for_host_follow_test", ENGINE_PATH)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


ENGINE = load_engine()


class FakeControl:
    def __init__(self, responses=None, exc=None):
        self.responses = list(responses or [])
        self.exc = exc
        self.calls = []

    def __call__(self, op, **fields):
        self.calls.append((op, dict(fields)))
        if self.exc is not None:
            raise self.exc
        return self.responses.pop(0)


def run_capture(func, *args, **kwargs):
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        rc = func(*args, **kwargs)
    return rc, out.getvalue()


class HostFollowTest(unittest.TestCase):
    def task(self, quiet_ok=True):
        return SimpleNamespace(id="test.full", quiet_ok=quiet_ok)

    def test_interactive_detection_safe(self):
        class TTY:
            def isatty(self):
                return True

        class PIPE:
            def isatty(self):
                return False

        class Broken:
            def isatty(self):
                raise OSError("boom")

        self.assertTrue(ENGINE._host_is_interactive(TTY()))
        self.assertFalse(ENGINE._host_is_interactive(PIPE()))
        self.assertFalse(ENGINE._host_is_interactive(Broken()))

        # F5: 未显式给 stream 时 stdout/stderr 任一 TTY 即视为交互终端
        with mock.patch.object(ENGINE.sys, "stdout", PIPE()), \
                mock.patch.object(ENGINE.sys, "stderr", TTY()):
            self.assertTrue(ENGINE._host_is_interactive())
        with mock.patch.object(ENGINE.sys, "stdout", TTY()), \
                mock.patch.object(ENGINE.sys, "stderr", PIPE()):
            self.assertTrue(ENGINE._host_is_interactive())
        with mock.patch.object(ENGINE.sys, "stdout", PIPE()), \
                mock.patch.object(ENGINE.sys, "stderr", PIPE()):
            self.assertFalse(ENGINE._host_is_interactive())
        with mock.patch.object(ENGINE.sys, "stdout", Broken()), \
                mock.patch.object(ENGINE.sys, "stderr", TTY()):
            self.assertTrue(ENGINE._host_is_interactive())

    def test_host_follow_streams_chunks_to_done(self):
        control = FakeControl([
            {"ok": True, "job": "K7M2-X9QD", "content": "line1\n", "offset": 6, "eof": True,
             "status": "running", "rc": None, "elapsed": 0.2, "log_path": "x.log"},
            {"ok": True, "job": "K7M2-X9QD", "content": "line2\n", "offset": 12, "eof": True,
             "status": "done", "rc": 0, "elapsed": 0.5, "log_path": "x.log"},
        ])
        fake_client = SimpleNamespace(control=control)
        submits = []
        sleeps = []

        def fake_submit(root, request, *, wait_seconds, detach):
            submits.append({"root": root, "request": request, "wait_seconds": wait_seconds, "detach": detach})
            return {"ok": True, "status": "running", "job": "K7M2-X9QD", "elapsed": 0.0}

        with mock.patch.object(ENGINE, "_host_load_module", return_value=fake_client), \
                mock.patch.object(ENGINE, "_host_submit_request", side_effect=fake_submit), \
                mock.patch.object(ENGINE.time, "sleep", side_effect=lambda s: sleeps.append(s)):
            rc, out = run_capture(ENGINE._host_follow, self.task(quiet_ok=True), Path("."), "tok", {"req": 1})
        self.assertEqual(rc, 0)
        self.assertEqual(out, "line1\nline2\n")
        self.assertEqual(submits[0]["wait_seconds"], 0.0)
        self.assertTrue(submits[0]["detach"])
        self.assertEqual([c[0] for c in control.calls], ["job.log", "job.log"])
        self.assertEqual(control.calls[0][1], {"token": "tok", "job": "K7M2-X9QD", "offset": 0})
        self.assertEqual(control.calls[1][1], {"token": "tok", "job": "K7M2-X9QD", "offset": 6})
        self.assertEqual(sleeps, [ENGINE.HOST_FOLLOW_POLL_SECONDS])

    def test_host_follow_done_multichunk_waits_eof(self):
        control = FakeControl([
            {"ok": True, "job": "K7M2-X9QD", "content": "part1\n", "offset": 6, "eof": False,
             "status": "done", "rc": 0, "elapsed": 0.5, "log_path": "x.log"},
            {"ok": True, "job": "K7M2-X9QD", "content": "part2\n", "offset": 12, "eof": True,
             "status": "done", "rc": 0, "elapsed": 0.6, "log_path": "x.log"},
        ])
        fake_client = SimpleNamespace(control=control)
        sleeps = []
        with mock.patch.object(ENGINE, "_host_load_module", return_value=fake_client), \
                mock.patch.object(ENGINE, "_host_submit_request",
                                  return_value={"ok": True, "status": "running", "job": "K7M2-X9QD", "elapsed": 0.0}), \
                mock.patch.object(ENGINE.time, "sleep", side_effect=lambda s: sleeps.append(s)):
            rc, out = run_capture(ENGINE._host_follow, self.task(quiet_ok=True), Path("."), "tok", {})
        self.assertEqual(rc, 0)
        self.assertEqual(out, "part1\npart2\n", "F4: 终态但 eof=False 不得提前结算丢后续日志")
        self.assertEqual([c[1]["offset"] for c in control.calls], [0, 6])
        self.assertEqual(sleeps, [], "有进度且 eof=False 应立即续拉不 sleep")

    def test_host_follow_failed_multichunk_waits_eof(self):
        control = FakeControl([
            {"ok": True, "job": "K7M2-X9QD", "content": "boom1", "offset": 5, "eof": False,
             "status": "failed", "rc": 2, "elapsed": 0.4, "log_path": "x.log"},
            {"ok": True, "job": "K7M2-X9QD", "content": "boom2\n", "offset": 11, "eof": True,
             "status": "failed", "rc": 2, "elapsed": 0.5, "log_path": "x.log"},
        ])
        fake_client = SimpleNamespace(control=control)
        with mock.patch.object(ENGINE, "_host_load_module", return_value=fake_client), \
                mock.patch.object(ENGINE, "_host_submit_request",
                                  return_value={"ok": True, "status": "running", "job": "K7M2-X9QD", "elapsed": 0.0}):
            rc, out = run_capture(ENGINE._host_follow, self.task(), Path("."), "tok", {})
        self.assertEqual(rc, 1)
        self.assertEqual(len(control.calls), 2)
        self.assertEqual([c[1]["offset"] for c in control.calls], [0, 5])
        self.assertIn("boom1boom2\n", out)
        self.assertIn("[FAIL] test.full", out)

    def test_host_follow_non_terminal_polls_then_done(self):
        control = FakeControl([
            {"ok": True, "job": "K7M2-X9QD", "content": "", "offset": 0, "eof": False,
             "status": "running", "rc": None, "elapsed": 0.1, "log_path": "x.log"},
            {"ok": True, "job": "K7M2-X9QD", "content": "later\n", "offset": 6, "eof": True,
             "status": "done", "rc": 0, "elapsed": 0.3, "log_path": "x.log"},
        ])
        fake_client = SimpleNamespace(control=control)
        sleeps = []
        with mock.patch.object(ENGINE, "_host_load_module", return_value=fake_client), \
                mock.patch.object(ENGINE, "_host_submit_request",
                                  return_value={"ok": True, "status": "running", "job": "K7M2-X9QD", "elapsed": 0.0}), \
                mock.patch.object(ENGINE.time, "sleep", side_effect=lambda s: sleeps.append(s)):
            rc, out = run_capture(ENGINE._host_follow, self.task(quiet_ok=True), Path("."), "tok", {})
        self.assertEqual(rc, 0)
        self.assertEqual(out, "later\n")
        self.assertEqual(sleeps, [ENGINE.HOST_FOLLOW_POLL_SECONDS])
        self.assertEqual([c[1]["offset"] for c in control.calls], [0, 0])

    def test_host_follow_failure_renders_fail(self):
        control = FakeControl([
            {"ok": True, "job": "K7M2-X9QD", "content": "boom\n", "offset": 5, "eof": True,
             "status": "failed", "rc": 2, "elapsed": 1.5, "log_path": "C:\\logs\\j.log"},
        ])
        fake_client = SimpleNamespace(control=control)
        with mock.patch.object(ENGINE, "_host_load_module", return_value=fake_client), \
                mock.patch.object(ENGINE, "_host_submit_request",
                                  return_value={"ok": True, "status": "running", "job": "K7M2-X9QD", "elapsed": 0.0}):
            rc, out = run_capture(ENGINE._host_follow, self.task(), Path("."), "tok", {})
        self.assertEqual(rc, 1)
        self.assertIn("boom", out)
        self.assertIn("[FAIL] test.full", out)
        self.assertIn("failed", out)
        self.assertIn(r"C:\logs\j.log", out)

    def test_host_follow_keyboard_interrupt_keeps_job(self):
        control = FakeControl(exc=KeyboardInterrupt())
        fake_client = SimpleNamespace(control=control)
        with mock.patch.object(ENGINE, "_host_load_module", return_value=fake_client), \
                mock.patch.object(ENGINE, "_host_submit_request",
                                  return_value={"ok": True, "status": "running", "job": "K7M2-X9QD", "elapsed": 0.3}):
            rc, out = run_capture(ENGINE._host_follow, self.task(), Path("."), "tok", {})
        self.assertEqual(rc, 0)
        self.assertIn("running job=K7M2-X9QD", out)
        self.assertIn("host.job -- log K7M2-X9QD", out)

    def test_host_forward_interactive_uses_follow(self):
        task = self.task()
        with mock.patch.object(ENGINE, "_host_wait_seconds", return_value=240.0), \
                mock.patch.object(ENGINE, "_host_ensure_token", return_value="tok"), \
                mock.patch.object(ENGINE, "_host_build_request", return_value={"req": 1}), \
                mock.patch.object(ENGINE, "_host_is_interactive", return_value=True), \
                mock.patch.object(ENGINE, "_host_follow", return_value=7) as follow, \
                mock.patch.object(ENGINE, "_host_submit_request", side_effect=AssertionError("不应走默认提交")):
            rc = ENGINE._host_forward(task, Path("."), [])
        self.assertEqual(rc, 7)
        follow.assert_called_once()

    def test_host_forward_noninteractive_wait_block(self):
        task = self.task(quiet_ok=True)
        submits = []

        def fake_submit(root, request, *, wait_seconds, detach):
            submits.append((wait_seconds, detach))
            return {"ok": True, "status": "done", "job": "x", "rc": 0, "output": "done-out\n", "elapsed": 0.2}

        with mock.patch.object(ENGINE, "_host_wait_seconds", return_value=240.0), \
                mock.patch.object(ENGINE, "_host_ensure_token", return_value="tok"), \
                mock.patch.object(ENGINE, "_host_build_request", return_value={"req": 1}), \
                mock.patch.object(ENGINE, "_host_is_interactive", return_value=False), \
                mock.patch.object(ENGINE, "_host_follow", side_effect=AssertionError("非交互不走跟随")), \
                mock.patch.object(ENGINE, "_host_submit_request", side_effect=fake_submit):
            rc, out = run_capture(ENGINE._host_forward, task, Path("."), ["--x"])
        self.assertEqual(rc, 0)
        self.assertEqual(submits, [(240.0, False)])
        self.assertEqual(out, "done-out\n")

    def test_host_forward_detach_skips_follow(self):
        task = self.task()
        submits = []

        def fake_submit(root, request, *, wait_seconds, detach):
            submits.append((wait_seconds, detach))
            return {"ok": True, "status": "running", "job": "K7M2-X9QD", "elapsed": 0.0}

        with mock.patch.object(ENGINE, "_host_wait_seconds", return_value=240.0), \
                mock.patch.object(ENGINE, "_host_ensure_token", return_value="tok"), \
                mock.patch.object(ENGINE, "_host_build_request", return_value={"req": 1}), \
                mock.patch.object(ENGINE, "_host_is_interactive", return_value=True), \
                mock.patch.object(ENGINE, "_host_follow", side_effect=AssertionError("detach 不走跟随")), \
                mock.patch.object(ENGINE, "_host_submit_request", side_effect=fake_submit):
            rc, out = run_capture(ENGINE._host_forward, task, Path("."), [], detach=True)
        self.assertEqual(rc, 0)
        self.assertEqual(submits, [(240.0, True)])
        self.assertEqual(out.strip(), "running job=K7M2-X9QD elapsed=0.0s")

        with mock.patch.object(ENGINE, "_host_wait_seconds", return_value=30.0), \
                mock.patch.object(ENGINE, "_host_ensure_token", return_value="tok"), \
                mock.patch.object(ENGINE, "_host_build_request", return_value={"req": 1}), \
                mock.patch.object(ENGINE, "_host_is_interactive", return_value=True), \
                mock.patch.object(ENGINE, "_host_follow", side_effect=AssertionError("显式等待块不走跟随")), \
                mock.patch.object(ENGINE, "_host_submit_request", side_effect=fake_submit):
            rc, out = run_capture(ENGINE._host_forward, task, Path("."), [], wait_override="30")
        self.assertEqual(rc, 0)
        self.assertEqual(submits[-1], (30.0, False))


if __name__ == "__main__":
    unittest.main()