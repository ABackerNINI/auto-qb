"""host_client.py 单测: 提交载荷/等待与 detach 扩展/离线 schtasks 拉起一次/错误指引(全平台可跑)。

管道读写用打桩替换(Windows 真管道 + 跨进程见 test_host_integration.py)。

## 测试计划
- test_submit_augments_payload_without_mutation   请求 dict 不改原对象, 追加 wait_seconds/detach 后透传
- test_submit_rejects_bad_arguments               非 dict 请求/非法 wait_seconds(含 10**400 OverflowError)/非布尔 detach -> bad_request
- test_submit_oserror_maps_to_io_error            pipe_roundtrip 读写阶段 OSError -> HostClientError(io_error), 不触发拉起/重试
- test_offline_tries_schtasks_once_and_reports_guidance  管道不可用 -> 拉起一次; 失败报 pipe_unavailable + host.install/日志指引
- test_offline_start_success_retries_connection   拉起成功后重试连接并返回响应(顺序: 初连->拉起->重连)
- test_offline_start_success_but_never_ready      拉起成功但超时未就绪 -> pipe_unavailable 带说明
- test_other_protocol_errors_not_retried          属主不匹配/非 Windows 不触发拉起, 保留短码
- test_try_start_task_schtasks_command             schtasks /run /tn 成功/非零/异常 -> True/False/False
- test_schtasks_exe_trusted_absolute_only          Windows 实测 GetSystemDirectoryW 绝对路径; 非 Windows 返回 None
- test_schtasks_exe_no_fallback_when_system_directory_unavailable  系统目录 API 不可用直接 None, 不回退硬编码盘符/裸名(全平台)
- test_sibling_protocol_prefers_loaded_module      _protocol() 复用已加载的同路径 host_protocol 模块
- test_sibling_module_fallback_dynamic_load        sys.modules 无同路径模块时按路径动态加载 host_protocol
- test_sibling_module_missing_package_error        spec 不可得 -> HostClientError(host_package_missing)
- test_control_on_connect_passthrough              on_connect 经 control/_send_payload/_roundtrip_with_retry/_roundtrip_until 透传至 pipe_roundtrip, 失败中断不拉起(F34)
"""
from __future__ import annotations

import importlib.util
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))

import host_client as hc  # noqa: E402
import host_protocol as proto  # noqa: E402

REQUEST = {
    "v": 1,
    "token": "dh-k7m2-x9q3-f4a8-8c",
    "cwd": r"C:\Projects\demo",
    "task": "test.full",
    "args": ["--reason", "x"],
    "caller_pid": 4321,
    "caller_created": 133000000000000000,
    "host_marker": {},
}


def _pipe_unavailable() -> proto.ProtocolError:
    return proto.ProtocolError("pipe_unavailable", "无法连接守护进程管道")


class SubmitTest(unittest.TestCase):
    def test_submit_augments_payload_without_mutation(self):
        captured = []

        def fake_roundtrip(p, payload, attempts, delay):
            captured.append(dict(payload))
            return {"v": 1, "ok": True, "code": "ok", "status": "done", "job": "K7M2-X9QD", "rc": 0}

        original = dict(REQUEST)
        with mock.patch.object(hc, "_roundtrip_with_retry", side_effect=fake_roundtrip):
            resp = hc.submit(REQUEST, wait_seconds=12.5, detach=False)
        self.assertEqual(resp["status"], "done")
        self.assertEqual(REQUEST, original, "不得修改调用方请求 dict")
        self.assertEqual(captured[0], dict(REQUEST, wait_seconds=12.5, detach=False))
        self.assertIsInstance(captured[0]["wait_seconds"], float)

        captured.clear()
        with mock.patch.object(hc, "_roundtrip_with_retry", side_effect=fake_roundtrip):
            hc.submit(REQUEST, wait_seconds=240, detach=True)
        self.assertEqual(captured[0]["wait_seconds"], 240.0)
        self.assertIs(captured[0]["detach"], True)

    def test_submit_rejects_bad_arguments(self):
        for bad in (None, "req", [], 123):
            with self.assertRaises(hc.HostClientError) as ctx:
                hc.submit(bad, wait_seconds=1.0, detach=False)
            self.assertEqual(ctx.exception.code, "bad_request")
        for bad_wait in (-1, float("nan"), float("inf"), True, "5", 10**400, proto.MAX_WAIT_SECONDS + 1):
            with self.assertRaises(hc.HostClientError) as ctx:
                hc.submit(REQUEST, wait_seconds=bad_wait, detach=False)
            self.assertEqual(ctx.exception.code, "bad_request", bad_wait)
        with self.assertRaises(hc.HostClientError) as ctx:
            hc.submit(REQUEST, wait_seconds=1.0, detach="yes")
        self.assertEqual(ctx.exception.code, "bad_request")

    def test_submit_oserror_maps_to_io_error(self):
        starts = []
        with mock.patch.object(hc, "IS_WINDOWS", True), \
                mock.patch.object(proto, "pipe_roundtrip", side_effect=OSError("broken pipe during read")), \
                mock.patch.object(hc, "_try_start_task", side_effect=lambda name: starts.append(name) or True):
            with self.assertRaises(hc.HostClientError) as ctx:
                hc.submit(REQUEST, wait_seconds=1.0, detach=False)
        self.assertEqual(ctx.exception.code, "io_error")
        self.assertIn("broken pipe during read", str(ctx.exception))
        self.assertEqual(starts, [], "读写阶段 OSError 不得触发 schtasks 拉起")

    def test_offline_tries_schtasks_once_and_reports_guidance(self):
        calls = []

        def fake_start(task_name):
            calls.append(task_name)
            return False

        with mock.patch.object(hc, "IS_WINDOWS", True), \
                mock.patch.object(proto, "pipe_roundtrip", side_effect=_pipe_unavailable()), \
                mock.patch.object(hc, "CONNECT_RETRY_DELAY", 0.0), \
                mock.patch.object(hc, "_try_start_task", side_effect=fake_start):
            with self.assertRaises(hc.HostClientError) as ctx:
                hc.submit(REQUEST, wait_seconds=1.0, detach=False)
        self.assertEqual(ctx.exception.code, "pipe_unavailable")
        self.assertEqual(calls, [proto.SCHEDULED_TASK_NAME], "离线只拉起一次")
        msg = str(ctx.exception)
        self.assertIn(proto.HOST_INSTALL_HINT, msg)
        self.assertIn(proto.HOST_LOG_HINT, msg)
        self.assertIn(proto.SCHEDULED_TASK_NAME, msg)

    def test_offline_start_success_retries_connection(self):
        events = []

        def fake_roundtrip(pipe_name, payload):
            events.append(("connect", payload.get("wait_seconds"), payload.get("detach")))
            if len(events) <= hc.CONNECT_ATTEMPTS:
                raise _pipe_unavailable()
            return {"v": 1, "ok": True, "code": "ok", "status": "running", "job": "K7M2-X9QD", "elapsed": 0.0}

        def fake_start(task_name):
            events.append(("start", task_name))
            return True

        with mock.patch.object(hc, "IS_WINDOWS", True), \
                mock.patch.object(proto, "pipe_roundtrip", side_effect=fake_roundtrip), \
                mock.patch.object(hc, "CONNECT_RETRY_DELAY", 0.0), \
                mock.patch.object(hc, "START_POLL_SECONDS", 0.0), \
                mock.patch.object(hc, "START_WAIT_SECONDS", 1.0), \
                mock.patch.object(hc, "_try_start_task", side_effect=fake_start):
            resp = hc.submit(REQUEST, wait_seconds=3.0, detach=True)
        self.assertEqual(resp["status"], "running")
        self.assertEqual([e[0] for e in events], ["connect", "connect", "start", "connect"])
        self.assertEqual(events[2][1], proto.SCHEDULED_TASK_NAME)
        self.assertEqual(events[-1], ("connect", 3.0, True))

    def test_offline_start_success_but_never_ready(self):
        attempts = []

        def fake_roundtrip(pipe_name, payload):
            attempts.append(1)
            raise _pipe_unavailable()

        with mock.patch.object(hc, "IS_WINDOWS", True), \
                mock.patch.object(proto, "pipe_roundtrip", side_effect=fake_roundtrip), \
                mock.patch.object(hc, "CONNECT_RETRY_DELAY", 0.0), \
                mock.patch.object(hc, "START_POLL_SECONDS", 0.01), \
                mock.patch.object(hc, "START_WAIT_SECONDS", 0.05), \
                mock.patch.object(hc, "_try_start_task", return_value=True):
            with self.assertRaises(hc.HostClientError) as ctx:
                hc.submit(REQUEST, wait_seconds=1.0, detach=False)
        self.assertEqual(ctx.exception.code, "pipe_unavailable")
        self.assertIn("schtasks /run", str(ctx.exception))
        self.assertIn(proto.HOST_INSTALL_HINT, str(ctx.exception))
        self.assertGreaterEqual(len(attempts), 1)

    def test_other_protocol_errors_not_retried(self):
        calls = []
        mismatch = proto.ProtocolError("pipe_owner_mismatch", "管道属主 SID 不匹配")
        with mock.patch.object(hc, "IS_WINDOWS", True), \
                mock.patch.object(proto, "pipe_roundtrip", side_effect=mismatch), \
                mock.patch.object(hc, "_try_start_task", side_effect=lambda name: calls.append(name) or True):
            with self.assertRaises(hc.HostClientError) as ctx:
                hc.submit(REQUEST, wait_seconds=1.0, detach=False)
        self.assertEqual(ctx.exception.code, "pipe_owner_mismatch")
        self.assertEqual(calls, [], "非管道不可用错误不得触发拉起")

        unsupported = proto.ProtocolError("unsupported_os", "命名管道客户端仅支持 Windows")
        with mock.patch.object(hc, "IS_WINDOWS", False), \
                mock.patch.object(proto, "pipe_roundtrip", side_effect=unsupported), \
                mock.patch.object(hc, "_try_start_task", side_effect=lambda name: calls.append(name) or True):
            with self.assertRaises(hc.HostClientError) as ctx:
                hc.submit(REQUEST, wait_seconds=1.0, detach=False)
        self.assertEqual(ctx.exception.code, "unsupported_os")
        self.assertEqual(calls, [])

    def test_try_start_task_schtasks_command(self):
        fake_exe = r"C:\Windows\System32\schtasks.exe"
        completed = subprocess.CompletedProcess(args=["schtasks"], returncode=0, stdout=b"", stderr=b"")
        with mock.patch.object(hc, "IS_WINDOWS", True), \
                mock.patch.object(hc, "_schtasks_exe", return_value=fake_exe), \
                mock.patch.object(hc.subprocess, "run", return_value=completed) as run_mock:
            self.assertTrue(hc._try_start_task("SomeTask"))
        args = run_mock.call_args[0][0]
        self.assertEqual(args[0], fake_exe, "必须用可信绝对路径, 不得裸名 schtasks")
        self.assertIn("/run", args)
        self.assertEqual(args[args.index("/tn") + 1], "SomeTask")
        self.assertEqual(run_mock.call_args.kwargs["timeout"], hc.SCHTASKS_TIMEOUT_SECONDS)

        failed = subprocess.CompletedProcess(args=["schtasks"], returncode=1, stdout=b"", stderr=b"")
        with mock.patch.object(hc, "IS_WINDOWS", True), \
                mock.patch.object(hc, "_schtasks_exe", return_value=fake_exe), \
                mock.patch.object(hc.subprocess, "run", return_value=failed):
            self.assertFalse(hc._try_start_task("SomeTask"))

        with mock.patch.object(hc, "IS_WINDOWS", True), \
                mock.patch.object(hc, "_schtasks_exe", return_value=fake_exe), \
                mock.patch.object(hc.subprocess, "run", side_effect=OSError("missing")):
            self.assertFalse(hc._try_start_task("SomeTask"))

        with mock.patch.object(hc, "IS_WINDOWS", True), \
                mock.patch.object(hc, "_schtasks_exe", return_value=fake_exe), \
                mock.patch.object(hc.subprocess, "run", side_effect=subprocess.TimeoutExpired("schtasks", 1)):
            self.assertFalse(hc._try_start_task("SomeTask"))

        with mock.patch.object(hc, "IS_WINDOWS", True), \
                mock.patch.object(hc, "_schtasks_exe", return_value=None), \
                mock.patch.object(hc.subprocess, "run") as run_mock:
            self.assertFalse(hc._try_start_task("SomeTask"), "找不到可信 schtasks 路径必须直接 False 不拉起")
            self.assertFalse(run_mock.called)

        with mock.patch.object(hc, "IS_WINDOWS", False):
            calls = mock.Mock()
            with mock.patch.object(hc.subprocess, "run", calls):
                self.assertFalse(hc._try_start_task("SomeTask"))
            self.assertFalse(calls.called)

    @unittest.skipUnless(sys.platform == "win32", "GetSystemDirectoryW 实测仅 Windows")
    def test_schtasks_exe_trusted_absolute_only(self):
        with mock.patch.object(hc, "IS_WINDOWS", False):
            self.assertIsNone(hc._schtasks_exe())
        exe = hc._schtasks_exe()
        self.assertIsNotNone(exe, "Windows 下应能经 GetSystemDirectoryW 拿到系统目录的 schtasks.exe")
        self.assertTrue(os.path.isabs(exe))
        self.assertTrue(os.path.isfile(exe))
        self.assertEqual(os.path.basename(exe).lower(), "schtasks.exe")
        self.assertIn("system32", exe.lower())

    def test_schtasks_exe_no_fallback_when_system_directory_unavailable(self):
        """F16/F20: 系统目录 API 不可用时不回退硬编码 C 盘或 PATH 裸名, 返回 None(全平台可跑)。"""
        # API 失败 + 即使同路径/任意路径文件探测强制为真, 也不得返回硬编码候选
        with mock.patch.object(hc, "IS_WINDOWS", True), \
                mock.patch.object(hc.os.path, "isfile", return_value=True), \
                mock.patch("ctypes.WinDLL", side_effect=OSError("kernel32 unavailable"), create=True):
            self.assertIsNone(hc._schtasks_exe())
        # API 返回相对路径(异常情况)同样拒绝
        self.assertFalse(hasattr(hc, "_FIXED_SCHTASKS_EXE"), "不得保留硬编码盘符候选")

    def test_sibling_protocol_prefers_loaded_module(self):
        hc._MODULE_CACHE.pop(str(Path(proto.__file__).resolve()), None)
        self.assertIs(hc._protocol(), proto)
        self.assertIs(hc._protocol().MAX_WAIT_SECONDS, proto.MAX_WAIT_SECONDS)

    def test_sibling_module_fallback_dynamic_load(self):
        path = Path(proto.__file__).resolve()
        key = str(path)
        hc._MODULE_CACHE.pop(key, None)
        saved = sys.modules.pop("host_protocol", None)
        loaded = None
        try:
            # 清掉任何同路径已加载模块, 强制走 spec_from_file_location 动态加载分支
            same_path = [name for name, mod in list(sys.modules.items())
                         if isinstance(getattr(mod, "__file__", None), str)
                         and Path(mod.__file__).resolve() == path]
            removed = [(name, sys.modules.pop(name)) for name in same_path]
            try:
                loaded = hc._sibling_module("host_protocol")
            finally:
                for name, mod in removed:
                    sys.modules[name] = mod
            self.assertIsNot(loaded, proto)
            self.assertEqual(loaded.MAX_WAIT_SECONDS, proto.MAX_WAIT_SECONDS)
            self.assertTrue(callable(loaded.pipe_roundtrip))
            self.assertIs(hc._protocol(), loaded, "动态加载结果应进入缓存")
        finally:
            if loaded is not None:
                sys.modules.pop(getattr(loaded, "__name__", ""), None)
            if saved is not None:
                sys.modules["host_protocol"] = saved
            hc._MODULE_CACHE.clear()

    def test_sibling_module_missing_package_error(self):
        hc._MODULE_CACHE.clear()
        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch.object(hc, "_DIR", Path(tmp)), \
                    mock.patch.object(importlib.util, "spec_from_file_location", return_value=None):
                with self.assertRaises(hc.HostClientError) as ctx:
                    hc._sibling_module("host_protocol")
        self.assertEqual(ctx.exception.code, "host_package_missing")
        self.assertIn("host_protocol.py", str(ctx.exception))

    def test_control_on_connect_passthrough(self):
        """F34: on_connect 经 control/_send_payload/_roundtrip_with_retry/_roundtrip_until 透传至 pipe_roundtrip。"""
        import host_protocol as proto

        events = []

        def _cb(conn):
            events.append("cb")

        def _fake_roundtrip(pipe_name, payload, *, on_connect=None):
            events.append("roundtrip")
            if on_connect is not None:
                on_connect(object())
            return {"ok": True, "code": "ok", "op": payload.get("op")}

        with mock.patch.object(hc, "_protocol", return_value=proto), \
                mock.patch.object(proto, "pipe_roundtrip", side_effect=_fake_roundtrip):
            resp = hc.control("status", allow_start=False, token="tok", on_connect=_cb)
        self.assertEqual(resp["op"], "status")
        self.assertEqual(events, ["roundtrip", "cb"])

        # 重试路径: 首次 pipe_unavailable, 第二次成功, 两轮均透传 on_connect
        events.clear()
        seq = iter([proto.ProtocolError("pipe_unavailable", "offline"), {"ok": True, "code": "ok"}])

        def _retry_roundtrip(pipe_name, payload, *, on_connect=None):
            if on_connect is not None:
                on_connect(object())
            item = next(seq)
            if isinstance(item, Exception):
                raise item
            return item

        with mock.patch.object(hc, "_protocol", return_value=proto), \
                mock.patch.object(proto, "pipe_roundtrip", side_effect=_retry_roundtrip), \
                mock.patch.object(hc, "CONNECT_RETRY_DELAY", 0.0):
            resp = hc.control("status", allow_start=False, token="tok", on_connect=_cb)
        self.assertTrue(resp["ok"])
        self.assertEqual(events, ["cb", "cb"])

        # until 路径: 初连失败 -> schtasks 拉起 -> 重试就绪, on_connect 逐轮透传
        events.clear()
        seq2 = iter([
            proto.ProtocolError("pipe_unavailable", "offline"),
            proto.ProtocolError("pipe_unavailable", "offline"),
            {"ok": True, "code": "ok"},
        ])

        def _until_roundtrip(pipe_name, payload, *, on_connect=None):
            if on_connect is not None:
                on_connect(object())
            item = next(seq2)
            if isinstance(item, Exception):
                raise item
            return item

        with mock.patch.object(hc, "_protocol", return_value=proto), \
                mock.patch.object(proto, "pipe_roundtrip", side_effect=_until_roundtrip), \
                mock.patch.object(hc, "CONNECT_RETRY_DELAY", 0.0), \
                mock.patch.object(hc, "START_POLL_SECONDS", 0.0), \
                mock.patch.object(hc, "_try_start_task", return_value=True):
            resp = hc.control("status", allow_start=True, token="tok", on_connect=_cb)
        self.assertTrue(resp["ok"])
        self.assertEqual(events, ["cb", "cb", "cb"])

        # on_connect 自身抛 pipe_peer_untrusted 立即中断, 不重试、不触发拉起
        events.clear()
        with mock.patch.object(hc, "_protocol", return_value=proto), \
                mock.patch.object(proto, "pipe_roundtrip",
                                  side_effect=proto.ProtocolError("pipe_peer_untrusted", "Medium IL")), \
                mock.patch.object(hc, "_try_start_task") as start_task:
            with self.assertRaises(hc.HostClientError) as ctx:
                hc.control("status", allow_start=True, token="tok", on_connect=_cb)
        self.assertEqual(ctx.exception.code, "pipe_peer_untrusted")
        start_task.assert_not_called()


if __name__ == "__main__":
    unittest.main()