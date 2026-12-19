"""host_daemon.py 单测: 单实例互斥体 / 仅当前用户 ACL / 管道服务骨架 / 桩 handler。

Windows 专有的命名管道与 DACL 用例在非 Windows 平台跳过(CI Linux 只跑跨平台部分)。

## 测试计划
- test_default_mutex_name               互斥体名含 Local\\ 前缀与用户名
- test_single_instance_exclusion        同名第二实例 acquire 失败; release 后可再获得; 重复 acquire 幂等
- test_user_only_sddl                   只允许单个用户 SID 的 GA 保护 DACL; 非法/畸形 SID 拒绝
- test_windows_only_guards              非 Windows 下 SID/管道入口明确报 OSError
- test_current_user_sid_format          Windows 当前用户 SID 形如 S-1-...
- test_pipe_dacl_only_current_user       CreateNamedPipeW 建出的管道 DACL 只有当前用户一个 GA ACE 且句柄不可继承
- test_pipe_first_instance_flag         FIRST_PIPE_INSTANCE: 同名管道已存在时创建失败(防抢占)
- test_daemon_pipe_roundtrip             真管道多连接: 自定义 handler / 默认桩 not_implemented / 坏请求错误帧
- test_handle_connection_error_branches  真管道错误分支: 协议层非法 op / handler 抛异常 / 返回非 dict / 返回不可序列化对象(探活走真实帧, 防 232 竞态丢连接)
- test_pipe_roundtrip_rejects_foreign_owner  客户端校验管道属主 SID, 不匹配拒绝发送(serve 未退出时补连接, 防 232 竞态丢连接)
- test_surrogate_marker_rejected_keepalive  孤立代理项 host_marker 帧回 bad_request 且 serve 继续服务
- test_main_once_smoke                    main(["--once", "--stub"]) 真管道冒烟: 桩 not_implemented 后返回 0
- test_main_returns_2_when_mutex_held     互斥体被占用时 main() 返回 2 并打印 [STOP]
- test_main_rejects_invalid_config        非法配置(--concurrency 0 / --job-max-seconds 0) main() 返回 2 且 stderr 含 [STOP]
- test_serve_releases_guard_when_on_start_raises  on_start 抛异常时 serve 仍释放互斥体(不留锁)
- test_main_wires_service_and_marks_interrupted  main(["--once", "--data-dir", tmp]) 真服务接线: startup 标 interrupted 并回 bad_token
- test_daemon_rejects_second_instance    互斥体被占用时 serve 立即抛 AlreadyRunningError 不阻塞
- test_serve_concurrent_connections       长等待连接占用时仍可接入并处理第二条连接(并发 accept 不队头阻塞)
- test_serve_joins_connection_threads     max_connections 达到后 serve 等待连接线程写完响应再释放互斥体
- test_main_returns_2_when_serve_raises_oserror  serve 管道监听致命失败抛 OSError -> main 打 [STOP] 返回 2
- test_effective_request_timeout_boundaries    请求处理超时边界: wait=0/<=floor/==floor/>floor(全平台)
- test_timed_handler_wait_equal_and_above_floor  handler 处理超时 wait_seconds==floor 与 >floor 均给等待块加宽限(全平台)
- test_timeout_pipe_stream_broken_pipe_and_errors  _TimeoutPipeStream 断管返回 b"" / 其它错误抛 OSError(全平台打桩)
- test_timeout_pipe_stream_slow_partial_read_then_ready  慢发/分片到达时轮询等待再读(全平台)
- test_timeout_pipe_stream_read_timeout         _TimeoutPipeStream 读超时抛 ProtocolError(read_timeout)(全平台)
- test_timeout_pipe_stream_write_success_and_timeout  写路径成功与写超时关闭连接(全平台)
- test_serve_accept_oserror_retries_fake_pipe   accept 抛 OSError 重试并记录 [WARN](全平台假管道)
- test_serve_connection_cap_dispatches_busy_fake_pipe  并发超上限在独立线程回 server_busy(全平台假管道)
- test_serve_busy_rejection_does_not_block_accept_loop  超限连接排空不阻塞 accept 主循环(全平台假管道)
- test_create_listener_fatal_error_raises_without_retry  致命 winerror 立即抛出由 main 打 [STOP]
- test_create_listener_transient_retries_bounded_with_backoff  瞬时错误指数退避、重试有上限、日志限频
- test_create_listener_transient_then_success  瞬时错误重试后可成功
- test_serve_next_listener_failure_closes_conn_and_releases_guard  next_listener 创建失败关闭已建连接并释放互斥体
- test_read_timeout_returns_error_frame   连接发送前阻塞超 read_timeout -> 回 read_timeout 错误帧(Windows 真管道)
- test_request_timeout_returns_error      handler 超 request_timeout -> 回 request_timeout 错误帧(Windows 真管道)
- test_slow_reader_write_timeout_releases_slot  客户端不读超 64KB 响应 -> 写超时关闭连接释放槽位(Windows 真管道)
"""
from __future__ import annotations

import contextlib
import io
import json
import struct
import sys
import threading
import time
import unittest
import uuid
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))

import host_daemon as hd  # noqa: E402
import host_protocol as proto  # noqa: E402

VALID = {
    "token": "dh-k7m2-x9q3-f4a8-8c",
    "cwd": r"C:\Projects\demo",
    "task": "test.full",
    "args": [],
    "caller_pid": 4321,
    "caller_created": 133000000000000000,
    "host_marker": {},
}


def _unique(kind: str) -> str:
    return f"commands-host-test-{kind}-{uuid.uuid4().hex[:12]}"


def _encoded_frame(obj: dict) -> bytes:
    raw = json.dumps(obj, ensure_ascii=True, separators=(",", ":")).encode("utf-8")
    return struct.pack(">I", len(raw)) + raw


class _MemoryConn:
    """跨平台假连接: 预置一帧请求, 记录写出的响应帧; 供 serve 循环在非 Windows 上打桩测试。"""

    def __init__(self, request: dict | None = None):
        self._in = io.BytesIO()
        if request is not None:
            self._in.write(_encoded_frame(request))
            self._in.seek(0)
        self._out = bytearray()
        self.closed = False

    def read(self, n: int = -1) -> bytes:
        return self._in.read(n)

    def write(self, data) -> int:
        chunk = bytes(data)
        self._out.extend(chunk)
        return len(chunk)

    def flush(self) -> None:
        pass

    def close(self) -> None:
        self.closed = True

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()
        return False

    def has_data(self) -> bool:
        return len(self._out) >= 4

    def response(self) -> dict | None:
        data = bytes(self._out)
        if len(data) < 4:
            return None
        size = struct.unpack(">I", data[:4])[0]
        if len(data) < 4 + size:
            return None
        return json.loads(data[4:4 + size].decode("utf-8"))


class _FakeRaw:
    """_TimeoutPipeStream 用的假 raw 流。"""

    def __init__(self, *, read_data: bytes = b"", block_write: threading.Event | None = None):
        self.read_data = read_data
        self.block_write = block_write
        self.written = bytearray()
        self.closed = False
        self.read_calls = 0
        self.write_calls = 0

    def read(self, n: int = -1) -> bytes:
        self.read_calls += 1
        if n is None or n < 0:
            n = len(self.read_data)
        data, self.read_data = self.read_data[:n], self.read_data[n:]
        return data

    def write(self, data) -> int:
        self.write_calls += 1
        if self.block_write is not None:
            self.block_write.wait(5)
        chunk = bytes(data)
        self.written.extend(chunk)
        return len(chunk)

    def flush(self) -> None:
        pass

    def close(self) -> None:
        self.closed = True

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()
        return False


class CrossPlatformTest(unittest.TestCase):
    def test_default_mutex_name(self):
        self.assertEqual(hd.default_mutex_name("alice"), r"Local\commands-host-alice")
        self.assertTrue(hd.default_mutex_name().startswith("Local\\commands-host-"))

    def test_single_instance_exclusion(self):
        name = "Local\\" + _unique("mutex") if hd.IS_WINDOWS else _unique("mutex")
        first, second = hd.SingleInstance(name), hd.SingleInstance(name)
        try:
            self.assertTrue(first.acquire())
            self.assertTrue(first.acquire(), "重复 acquire 幂等")
            self.assertFalse(second.acquire(), "同名第二实例必须被挡住")
            first.release()
            self.assertFalse(first.owned)
            self.assertTrue(second.acquire())
            second.release()
        finally:
            first.release()
            second.release()

    def test_user_only_sddl(self):
        sid = "S-1-5-21-100-200-300-1000"
        # owner/group 显式写用户 SID: 计划任务 High IL 下默认属主是 Administrators,
        # 客户端防伪造校验(owner == 当前用户 SID)会因此误报(2026-12-18 实机实测)
        self.assertEqual(hd.user_only_sddl(sid), f"O:{sid}G:{sid}D:P(A;;GA;;;{sid})")
        for bad in (
            "S-2-1-2", "S-1-5-21)(A;;GA;;;WD", "", None, 123, "S-1-abc",
            "S-1-", "S-1--1", "S-1-5-21-", "S-1-5-21-1000\n", "S-1-\u0665-\u0661",
        ):
            with self.assertRaises(ValueError):
                hd.user_only_sddl(bad)

    def test_main_returns_2_when_mutex_held(self):
        import contextlib
        import io

        name = ("Local\\" if hd.IS_WINDOWS else "") + _unique("main-mutex")
        hold = hd.SingleInstance(name)
        self.assertTrue(hold.acquire())
        try:
            err = io.StringIO()
            with contextlib.redirect_stderr(err):
                rc = hd.main(["--once", "--mutex-name", name, "--pipe-name", r"\\.\pipe\commands-host-test-unused"])
            self.assertEqual(rc, 2)
            self.assertIn("[STOP]", err.getvalue())
        finally:
            hold.release()

    def test_main_rejects_invalid_config(self):
        import contextlib
        import io
        import tempfile

        for args in (["--concurrency", "0"], ["--job-max-seconds", "0"], ["--job-max-seconds", "-5"]):
            with self.subTest(args=args), tempfile.TemporaryDirectory() as tmp:
                err = io.StringIO()
                with contextlib.redirect_stderr(err):
                    rc = hd.main(
                        [
                            "--data-dir", tmp,
                            "--pipe-name", r"\\.\pipe\commands-host-test-unused",
                            "--mutex-name", "Local\\commands-host-test-invalid",
                            *args,
                        ]
                    )
                self.assertEqual(rc, 2)
                self.assertIn("[STOP]", err.getvalue())
                self.assertIn("守护进程配置非法", err.getvalue())

    def test_main_returns_2_when_serve_raises_oserror(self):
        """F18: serve 因管道监听致命失败/重试耗尽抛 OSError 时 main 打 [STOP] 返回 2。"""
        err = io.StringIO()
        with mock.patch.object(hd.HostDaemon, "serve", side_effect=OSError("listener setup fatal")), \
                contextlib.redirect_stderr(err):
            rc = hd.main([
                "--stub", "--once",
                "--pipe-name", r"\\.\pipe\commands-host-test-unused",
                "--mutex-name", "Local\\commands-host-test-fatal",
            ])
        self.assertEqual(rc, 2)
        self.assertIn("[STOP]", err.getvalue())
        self.assertIn("listener setup fatal", err.getvalue())

    def test_serve_releases_guard_when_on_start_raises(self):
        name = ("Local\\" if hd.IS_WINDOWS else "") + _unique("onstart")

        def boom():
            raise RuntimeError("startup failed")

        daemon = hd.HostDaemon(
            pipe_name=r"\\.\pipe\commands-host-test-unused", mutex_name=name, on_start=boom
        )
        with self.assertRaises(RuntimeError):
            daemon.serve(max_connections=1)
        self.assertFalse(daemon._guard.owned, "on_start 异常必须释放互斥体")
        again = hd.SingleInstance(name)
        self.assertTrue(again.acquire(), "异常退出后同名实例应可再次获得互斥体")
        again.release()

    def test_windows_only_guards(self):
        if hd.IS_WINDOWS:
            self.skipTest("仅非 Windows 覆盖")
        with self.assertRaises(OSError):
            hd.current_user_sid()
        with self.assertRaises(OSError):
            hd._create_pipe_handle(r"\\.\pipe\x")


class ResourceBoundaryTest(unittest.TestCase):
    """F15/F17/F18/F19/F21: 资源边界逻辑跨平台单测(打桩管道层/PeekNamedPipe, Linux CI 不跳过)。"""

    def _daemon(self, **kwargs):
        name = ("Local\\" if hd.IS_WINDOWS else "") + _unique("res")
        return hd.HostDaemon(
            pipe_name=r"\\.\pipe\commands-host-test-res", mutex_name=name, **kwargs
        )

    @staticmethod
    def _request(**overrides):
        values = {
            "token": "dh-k7m2-x9q3-f4a8-8c",
            "cwd": r"C:\Projects\demo",
            "task": "test.full",
            "caller_pid": 4321,
            "caller_created": 133000000000000000,
        }
        values.update(overrides)
        return proto.HostRequest(**values)

    # ---------------------------------------------------------------- F17 超时边界
    def test_effective_request_timeout_boundaries(self):
        calc = hd.HostDaemon._effective_request_timeout
        with mock.patch.object(hd, "REQUEST_TIMEOUT_GRACE_SECONDS", 60.0):
            self.assertEqual(calc(300.0, 0), 300.0)
            self.assertEqual(calc(300.0, 0.0), 300.0)
            self.assertEqual(calc(300.0, 240.0), 300.0)
            self.assertEqual(calc(300.0, 300.0), 360.0, "wait_seconds==floor 必须给等待块加宽限")
            self.assertEqual(calc(300.0, 301.0), 361.0)
            self.assertEqual(calc(300.0, -1), 300.0)
            self.assertEqual(calc(300.0, float("nan")), 300.0)

    def test_timed_handler_wait_equal_and_above_floor(self):
        gate = threading.Event()
        self.addCleanup(gate.set)

        def handler(req):
            gate.wait(5)
            return proto.ok_response("ok")

        daemon = self._daemon(handler=handler, request_timeout_seconds=0.15)
        with mock.patch.object(hd, "REQUEST_TIMEOUT_GRACE_SECONDS", 0.15):
            started = time.monotonic()
            resp_eq = daemon.handler(self._request(task="eq", wait_seconds=0.15))
            elapsed_eq = time.monotonic() - started
            self.assertEqual(resp_eq["code"], "request_timeout", resp_eq)
            self.assertGreaterEqual(elapsed_eq, 0.24, "wait_seconds==floor 应等 floor+grace=0.30s 而非 0.15s")
            self.assertLess(elapsed_eq, 2.0)

            started = time.monotonic()
            resp_gt = daemon.handler(self._request(task="gt", wait_seconds=0.25))
            elapsed_gt = time.monotonic() - started
            self.assertEqual(resp_gt["code"], "request_timeout", resp_gt)
            self.assertGreaterEqual(elapsed_gt, 0.34, "wait_seconds>floor 应为 wait+grace=0.40s")
            self.assertLess(elapsed_gt, 2.0)

    # ---------------------------------------------------------------- F15/F21 读写超时包装
    def test_timeout_pipe_stream_broken_pipe_and_errors(self):
        raw = _FakeRaw()
        stream = hd._TimeoutPipeStream(raw, 0.1, 0.1)
        for code in (hd._ERROR_BROKEN_PIPE, hd._ERROR_NO_DATA, hd._ERROR_PIPE_NOT_CONNECTED):
            with self.subTest(code=code), \
                    mock.patch.object(hd, "_pipe_stream_handle", return_value=123), \
                    mock.patch.object(hd, "_peek_pipe_available", return_value=(None, code)):
                self.assertEqual(stream.read(4), b"")
        with mock.patch.object(hd, "_pipe_stream_handle", return_value=123), \
                mock.patch.object(hd, "_peek_pipe_available", return_value=(None, 999)):
            with self.assertRaises(OSError):
                stream.read(4)

    def test_timeout_pipe_stream_slow_partial_read_then_ready(self):
        raw = _FakeRaw(read_data=b"abcd")
        stream = hd._TimeoutPipeStream(raw, 0.5, 0.5)
        avail_seq = [(2, 0), (4, 0)]

        def fake_peek(handle):
            self.assertEqual(handle, 123)
            return avail_seq.pop(0) if len(avail_seq) > 1 else avail_seq[0]

        with mock.patch.object(hd, "_pipe_stream_handle", return_value=123), \
                mock.patch.object(hd, "_peek_pipe_available", side_effect=fake_peek) as peek_mock:
            self.assertEqual(stream.read(4), b"abcd")
        self.assertEqual(raw.read_calls, 1)
        self.assertEqual(peek_mock.call_count, 2, "首次字节不足应轮询等待, 就绪后再 read")

    def test_timeout_pipe_stream_read_timeout(self):
        raw = _FakeRaw()
        stream = hd._TimeoutPipeStream(raw, 0.02, 0.02)
        with mock.patch.object(hd, "_pipe_stream_handle", return_value=123), \
                mock.patch.object(hd, "_peek_pipe_available", return_value=(0, 0)):
            started = time.monotonic()
            with self.assertRaises(proto.ProtocolError) as ctx:
                stream.read(4)
            elapsed = time.monotonic() - started
        self.assertEqual(ctx.exception.code, "read_timeout")
        self.assertLess(elapsed, 1.0)
        self.assertEqual(raw.read_calls, 0)

    def test_timeout_pipe_stream_write_success_and_timeout(self):
        raw = _FakeRaw()
        stream = hd._TimeoutPipeStream(raw, 1.0, 1.0)
        self.assertEqual(stream.write(b"abc"), 3)
        self.assertEqual(stream.write(b"de"), 2)
        self.assertEqual(bytes(raw.written), b"abcde")
        stream.flush()
        self.assertIsNone(stream._write_deadline)

        gate = threading.Event()
        self.addCleanup(gate.set)
        blocked_raw = _FakeRaw(block_write=gate)
        blocked = hd._TimeoutPipeStream(blocked_raw, 1.0, 0.05)
        started = time.monotonic()
        with self.assertRaises(OSError) as ctx:
            blocked.write(b"x" * 10)
        elapsed = time.monotonic() - started
        self.assertIn("写响应帧超时", str(ctx.exception))
        self.assertTrue(blocked_raw.closed, "写超时必须关闭连接")
        self.assertLess(elapsed, 1.5)

    # ---------------------------------------------------------------- F19/F21 超限拒绝不阻塞 accept
    def test_serve_accept_oserror_retries_fake_pipe(self):
        conn = _MemoryConn(dict(VALID))
        calls = []

        def fake_accept(*args, **kwargs):
            calls.append(1)
            if len(calls) == 1:
                raise OSError("transient accept failure")
            return conn

        daemon = self._daemon(handler=lambda req: proto.ok_response("ok"))
        errors = []

        def serve():
            try:
                daemon.serve(max_connections=1)
            except Exception as exc:  # noqa: BLE001
                errors.append(exc)

        err = io.StringIO()
        with mock.patch.object(hd, "_create_pipe_handle", return_value=object()), \
                mock.patch.object(hd, "_accept_pipe", side_effect=fake_accept), \
                mock.patch.object(hd.HostDaemon, "_close_listener_handle"), \
                mock.patch.object(hd, "_TimeoutPipeStream", side_effect=lambda raw, *a, **kw: raw), \
                mock.patch.object(hd, "ACCEPT_RETRY_DELAY_SECONDS", 0.0), \
                contextlib.redirect_stderr(err):
            thread = threading.Thread(target=serve, daemon=True)
            thread.start()
            thread.join(timeout=10)
        self.assertFalse(thread.is_alive())
        self.assertEqual(errors, [])
        self.assertGreaterEqual(len(calls), 2, "首次 accept OSError 后必须重试")
        resp = conn.response()
        self.assertTrue(resp and resp["ok"], resp)
        self.assertEqual(daemon.served_count, 1)
        self.assertFalse(daemon._guard.owned)
        self.assertIn("[WARN]", err.getvalue())

    def test_serve_connection_cap_dispatches_busy_fake_pipe(self):
        entered = threading.Event()
        release = threading.Event()
        self.addCleanup(release.set)

        def handler(req):
            if req.task == "slow":
                entered.set()
                release.wait(5)
            return proto.ok_response(req.task, status="done", rc=0)

        conn1 = _MemoryConn(dict(VALID, task="slow"))
        conn2 = _MemoryConn(dict(VALID, task="busy"))
        daemon = self._daemon(handler=handler, max_concurrent_connections=1)
        errors = []

        def serve():
            try:
                daemon.serve(max_connections=2)
            except Exception as exc:  # noqa: BLE001
                errors.append(exc)

        with mock.patch.object(hd, "_create_pipe_handle", return_value=object()), \
                mock.patch.object(hd, "_accept_pipe", side_effect=[conn1, conn2]), \
                mock.patch.object(hd.HostDaemon, "_close_listener_handle"), \
                mock.patch.object(hd, "_TimeoutPipeStream", side_effect=lambda raw, *a, **kw: raw):
            thread = threading.Thread(target=serve, daemon=True)
            thread.start()
            try:
                self.assertTrue(entered.wait(5), "第一条连接应进入阻塞 handler")
                deadline = time.monotonic() + 2.0
                while time.monotonic() < deadline and conn2.response() is None:
                    time.sleep(0.01)
                busy = conn2.response()
                self.assertIsNotNone(busy, "超限连接应收到 server_busy 错误帧")
                self.assertFalse(busy["ok"])
                self.assertEqual(busy["code"], "server_busy")
                self.assertIn("上限", busy["message"])
                release.set()
                thread.join(timeout=10)
            finally:
                release.set()
                if daemon._guard.owned:
                    daemon._guard.release()
        self.assertFalse(thread.is_alive())
        self.assertEqual(errors, [])
        slow = conn1.response()
        self.assertTrue(slow and slow["ok"], slow)
        self.assertEqual(daemon.served_count, 2)
        self.assertFalse(daemon._guard.owned)

    def test_serve_busy_rejection_does_not_block_accept_loop(self):
        entered = threading.Event()
        slow_release = threading.Event()
        drain_started = threading.Event()
        drain_release = threading.Event()
        for ev in (entered, slow_release, drain_started, drain_release):
            self.addCleanup(ev.set)

        class BlockingReadConn(_MemoryConn):
            def read(self, n: int = -1) -> bytes:
                drain_started.set()
                drain_release.wait(5)
                raise proto.ProtocolError("read_timeout", "fake drain timeout")

        conn1 = _MemoryConn(dict(VALID, task="slow"))
        conn2 = BlockingReadConn()
        conn3 = _MemoryConn(dict(VALID, task="third"))

        def handler(req):
            if req.task == "slow":
                entered.set()
                slow_release.wait(5)
            return proto.ok_response(req.task, status="done", rc=0)

        daemon = self._daemon(handler=handler, max_concurrent_connections=1)
        errors = []

        def serve():
            try:
                daemon.serve(max_connections=3)
            except Exception as exc:  # noqa: BLE001
                errors.append(exc)

        with mock.patch.object(hd, "_create_pipe_handle", return_value=object()), \
                mock.patch.object(hd, "_accept_pipe", side_effect=[conn1, conn2, conn3]), \
                mock.patch.object(hd.HostDaemon, "_close_listener_handle"), \
                mock.patch.object(hd, "_TimeoutPipeStream", side_effect=lambda raw, *a, **kw: raw):
            thread = threading.Thread(target=serve, daemon=True)
            thread.start()
            try:
                self.assertTrue(entered.wait(5), "第一条连接应进入阻塞 handler")
                self.assertTrue(drain_started.wait(5), "第二条超限连接应已交给拒绝线程排空")
                deadline = time.monotonic() + 1.0
                while time.monotonic() < deadline and conn3.response() is None:
                    time.sleep(0.01)
                third = conn3.response()
                self.assertIsNotNone(third, "F19: accept 主循环被超限连接排空阻塞, 第三条连接未收到响应")
                self.assertEqual(third["code"], "server_busy")
                self.assertIsNone(conn2.response(), "第二条连接仍在排空(拒绝路径在独立线程运行)")
                drain_release.set()
                deadline = time.monotonic() + 2.0
                while time.monotonic() < deadline and conn2.response() is None:
                    time.sleep(0.01)
                second = conn2.response()
                self.assertIsNotNone(second)
                self.assertEqual(second["code"], "server_busy")
                slow_release.set()
                thread.join(timeout=10)
            finally:
                drain_release.set()
                slow_release.set()
                if daemon._guard.owned:
                    daemon._guard.release()
        self.assertFalse(thread.is_alive())
        self.assertEqual(errors, [])
        first = conn1.response()
        self.assertTrue(first and first["ok"], first)
        self.assertEqual(daemon.served_count, 3)
        self.assertFalse(daemon._guard.owned)

    # ---------------------------------------------------------------- F18 监听实例创建失败边界
    def test_create_listener_fatal_error_raises_without_retry(self):
        daemon = self._daemon(handler=lambda req: proto.ok_response("ok"))
        fatal = hd._make_pipe_oserror(5, "access denied (pipe squatted)")
        with mock.patch.object(hd, "IS_WINDOWS", True), \
                mock.patch.object(hd, "_create_pipe_handle", side_effect=fatal) as create_mock, \
                mock.patch.object(hd, "ACCEPT_RETRY_DELAY_SECONDS", 0.0), \
                contextlib.redirect_stderr(io.StringIO()):
            with self.assertRaises(OSError) as ctx:
                daemon._create_listener(first_instance=True)
        self.assertEqual(create_mock.call_count, 1, "致命错误不得重试空转")
        self.assertIn("winerror=5", str(ctx.exception))

    def test_create_listener_transient_retries_bounded_with_backoff(self):
        daemon = self._daemon(handler=lambda req: proto.ok_response("ok"))
        transient = hd._make_pipe_oserror(231, "pipe busy")
        with mock.patch.object(hd, "IS_WINDOWS", True), \
                mock.patch.object(hd, "_create_pipe_handle", side_effect=transient) as create_mock, \
                mock.patch.object(hd, "ACCEPT_RETRY_DELAY_SECONDS", 0.01), \
                mock.patch.object(hd, "ACCEPT_RETRY_MAX_ATTEMPTS", 2), \
                mock.patch.object(hd.time, "sleep") as sleep_mock, \
                contextlib.redirect_stderr(io.StringIO()) as err:
            with self.assertRaises(OSError) as ctx:
                daemon._create_listener(first_instance=True)
        self.assertEqual(create_mock.call_count, 3, "1 次初试 + 2 次重试后抛出")
        self.assertEqual([c.args[0] for c in sleep_mock.call_args_list], [0.01, 0.02], "指数退避")
        self.assertIn("尝试 3 次", str(ctx.exception))
        self.assertEqual(err.getvalue().count("[WARN]"), 1, "失败重试日志限频(首次+每 N 次)")

    def test_create_listener_transient_then_success(self):
        daemon = self._daemon(handler=lambda req: proto.ok_response("ok"))
        transient = hd._make_pipe_oserror(231, "pipe busy")
        with mock.patch.object(hd, "IS_WINDOWS", True), \
                mock.patch.object(hd, "_create_pipe_handle", side_effect=[transient, "HANDLE"]) as create_mock, \
                mock.patch.object(hd, "ACCEPT_RETRY_DELAY_SECONDS", 0.0), \
                mock.patch.object(hd.time, "sleep"), \
                contextlib.redirect_stderr(io.StringIO()):
            handle = daemon._create_listener(first_instance=False)
        self.assertEqual(handle, "HANDLE")
        self.assertEqual(create_mock.call_count, 2)

    def test_serve_next_listener_failure_closes_conn_and_releases_guard(self):
        conn = _MemoryConn(dict(VALID))
        error = hd._make_pipe_oserror(5, "next listener denied")
        daemon = self._daemon(handler=lambda req: proto.ok_response("ok"))
        with mock.patch.object(hd, "_create_pipe_handle", side_effect=[object(), error]), \
                mock.patch.object(hd, "_accept_pipe", return_value=conn), \
                mock.patch.object(hd.HostDaemon, "_close_listener_handle"):
            with self.assertRaises(OSError):
                daemon.serve(max_connections=1)
        self.assertTrue(conn.closed, "next_listener 创建失败必须关闭已建连接")
        self.assertFalse(daemon._guard.owned)
        self.assertEqual(daemon.served_count, 0)


@unittest.skipUnless(sys.platform == "win32", "命名管道/DACL 只能在 Windows 实测")
class WindowsPipeTest(unittest.TestCase):
    def _pipe(self) -> str:
        return rf"\\.\pipe\commands-host-test-{uuid.uuid4().hex[:12]}"

    def test_current_user_sid_format(self):
        sid = hd.current_user_sid()
        self.assertTrue(sid.startswith("S-1-"), sid)

    def test_pipe_dacl_only_current_user(self):
        import ctypes
        from ctypes import wintypes

        handle = hd._create_pipe_handle(self._pipe())
        try:
            adv = ctypes.WinDLL("advapi32", use_last_error=True)
            adv.GetSecurityInfo.argtypes = [
                wintypes.HANDLE, ctypes.c_int, wintypes.DWORD,
                ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p,
                ctypes.POINTER(ctypes.c_void_p),
            ]
            adv.GetSecurityInfo.restype = wintypes.DWORD
            adv.ConvertSecurityDescriptorToStringSecurityDescriptorW.argtypes = [
                ctypes.c_void_p, wintypes.DWORD, wintypes.DWORD,
                ctypes.POINTER(wintypes.LPWSTR), ctypes.POINTER(wintypes.DWORD),
            ]
            adv.ConvertSecurityDescriptorToStringSecurityDescriptorW.restype = wintypes.BOOL
            sd = ctypes.c_void_p()
            err = adv.GetSecurityInfo(handle, 6, 4, None, None, None, None, ctypes.byref(sd))
            self.assertEqual(err, 0, f"GetSecurityInfo 失败: {err}")
            try:
                out = wintypes.LPWSTR()
                ok = adv.ConvertSecurityDescriptorToStringSecurityDescriptorW(sd, 1, 4, ctypes.byref(out), None)
                self.assertTrue(ok, f"转 SDDL 失败: {ctypes.get_last_error()}")
                try:
                    sddl = out.value
                finally:
                    hd._k32.LocalFree(out)
            finally:
                hd._k32.LocalFree(sd)
            k32 = ctypes.WinDLL("kernel32", use_last_error=True)
            k32.GetHandleInformation.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
            k32.GetHandleInformation.restype = wintypes.BOOL
            flags = wintypes.DWORD(1)
            self.assertTrue(k32.GetHandleInformation(handle, ctypes.byref(flags)), "GetHandleInformation 失败")
            self.assertEqual(flags.value & 0x1, 0, "管道句柄必须不可继承(HANDLE_FLAG_INHERIT=0)")
        finally:
            hd._k32.CloseHandle(handle)
        sid = hd.current_user_sid()
        # GA 在 SDDL 规范输出里显示为等价的 FA(FILE_ALL_ACCESS)
        self.assertEqual(sddl, f"D:P(A;;FA;;;{sid})", f"DACL 必须只含当前用户 {sid}")
        self.assertEqual(sddl.count("(A;"), 1, f"只能有一个 ACE: {sddl}")

    def test_pipe_first_instance_flag(self):
        name = self._pipe()
        handle = hd._create_pipe_handle(name)
        try:
            with self.assertRaises(OSError, msg="同名管道已存在时 FIRST_PIPE_INSTANCE 必须创建失败"):
                hd._create_pipe_handle(name)
        finally:
            hd._k32.CloseHandle(handle)
        # 关闭后名字释放, 可再次创建
        again = hd._create_pipe_handle(name)
        hd._k32.CloseHandle(again)

    def test_daemon_pipe_roundtrip(self):
        pipe_name = self._pipe()
        mutex_name = r"Local\commands-host-test-" + uuid.uuid4().hex[:12]
        seen = []

        def handler(req):
            seen.append(req)
            if req.task == "test.raw":
                return hd.HostDaemon._stub_handler(req)
            return proto.ok_response("ok", task=req.task, has_marker=req.has_host_marker)

        daemon = hd.HostDaemon(pipe_name=pipe_name, mutex_name=mutex_name, handler=handler)
        errors = []

        def serve():
            try:
                daemon.serve(max_connections=3)
            except Exception as exc:  # noqa: BLE001
                errors.append(exc)

        thread = threading.Thread(target=serve, daemon=True)
        thread.start()
        try:
            resp1 = self._roundtrip(pipe_name, dict(VALID, token="dh-a", host_marker={"COMMANDS_HOST_JOB": "x"}))
            self.assertTrue(resp1["ok"], resp1)
            self.assertEqual(resp1["task"], "test.full")
            self.assertTrue(resp1["has_marker"])
            resp2 = self._roundtrip(pipe_name, dict(VALID, task="test.raw"))
            self.assertFalse(resp2["ok"])
            self.assertEqual(resp2["code"], "not_implemented")
            resp3 = self._roundtrip(pipe_name, dict(VALID, cwd="relative/path"))
            self.assertFalse(resp3["ok"])
            self.assertEqual(resp3["code"], "bad_request")
            thread.join(timeout=10)
            self.assertFalse(thread.is_alive(), "服务 3 个连接后应退出")
            self.assertEqual(errors, [])
            self.assertEqual(daemon.served_count, 3)
            self.assertEqual(daemon._guard.owned, False, "serve 退出必须释放互斥体")
            self.assertEqual([r.task for r in seen], ["test.full", "test.raw"], "坏请求不应到达 handler")
        finally:
            if daemon._guard.owned:
                daemon._guard.release()

    @staticmethod
    def _roundtrip(pipe_name: str, obj: dict, timeout: float = 5.0) -> dict:
        deadline = time.monotonic() + timeout
        last = None
        while time.monotonic() < deadline:
            try:
                return proto.pipe_roundtrip(pipe_name, obj)
            except proto.ProtocolError as exc:
                last = exc
                if exc.code != "pipe_unavailable":
                    raise
                time.sleep(0.02)
        raise AssertionError(f"连不上测试管道: {last}")

    def test_handle_connection_error_branches(self):
        pipe_name = self._pipe()
        mutex_name = r"Local\commands-host-test-" + uuid.uuid4().hex[:12]
        replies = []

        class RecordingDaemon(hd.HostDaemon):
            def handle_connection(self, conn, handler):
                resp = hd.HostDaemon.handle_connection(conn, handler)
                replies.append(resp)
                return resp

        def handler(req):
            if req.task == "test.raise":
                raise RuntimeError("boom")
            if req.task == "test.nondict":
                return "not-a-dict"
            return {"bad": object()}  # 不可 JSON 序列化

        daemon = RecordingDaemon(pipe_name=pipe_name, mutex_name=mutex_name, handler=handler)
        errors = []

        def serve():
            try:
                daemon.serve(max_connections=4)
            except Exception as exc:  # noqa: BLE001
                errors.append(exc)

        thread = threading.Thread(target=serve, daemon=True)
        thread.start()
        try:
            probe = self._probe_live(pipe_name)
            self.assertEqual(probe["code"], "bad_request")
            r1 = self._roundtrip(pipe_name, dict(VALID, task="test.raise"))
            self.assertFalse(r1["ok"])
            self.assertEqual(r1["code"], "internal_error")
            self.assertIn("RuntimeError", r1["message"])
            r2 = self._roundtrip(pipe_name, dict(VALID, task="test.nondict"))
            self.assertEqual(r2["code"], "internal_error")
            self.assertIn("不是响应对象", r2["message"])
            r3 = self._roundtrip(pipe_name, dict(VALID, task="test.unserializable"))
            self.assertEqual(r3["code"], "internal_error")
            self.assertIn("无法编码", r3["message"])
            thread.join(timeout=10)
            self.assertFalse(thread.is_alive(), "错误分支后 serve 必须继续并服务满 4 个连接")
            self.assertEqual(errors, [])
            self.assertEqual(daemon.served_count, 4)
            self.assertEqual(
                [r["code"] for r in replies],
                ["bad_request", "internal_error", "internal_error", "internal_error"],
            )
            self.assertFalse(daemon._guard.owned, "serve 退出必须释放互斥体")
        finally:
            if daemon._guard.owned:
                daemon._guard.release()

    @staticmethod
    def _probe_live(pipe_name: str, timeout: float = 5.0) -> dict:
        """发一帧协议层非法 op 探活, 收到 bad_request 才算服务端真正接入一次连接。

        connect-then-close 在 Windows 上可能让服务端 ConnectNamedPipe 拿到
        WinError 232(ERROR_NO_DATA)而不计连接, 精确 max_connections 用例会卡住;
        真实帧由 handle_connection 回帧后才算接入, 非法 op 在 parse_request 阶段被拒,
        不进 handler、不改变后续错误分支断言。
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
            return resp
        raise AssertionError(f"连不上测试管道: {last}")

    def test_pipe_roundtrip_rejects_foreign_owner(self):
        pipe_name = self._pipe()
        mutex_name = r"Local\commands-host-test-" + uuid.uuid4().hex[:12]
        daemon = hd.HostDaemon(pipe_name=pipe_name, mutex_name=mutex_name, handler=lambda req: proto.ok_response("ok"))
        thread = threading.Thread(target=daemon.serve, kwargs={"max_connections": 1}, daemon=True)
        thread.start()
        orig = proto.current_user_sid
        proto.current_user_sid = lambda: "S-1-5-21-0-0-0-0"
        try:
            deadline = time.monotonic() + 5.0
            while True:
                self.assertLess(time.monotonic(), deadline, "连不上测试管道")
                try:
                    proto.pipe_roundtrip(pipe_name, dict(VALID))
                except proto.ProtocolError as exc:
                    if exc.code == "pipe_unavailable":
                        time.sleep(0.02)
                        continue
                    self.assertEqual(exc.code, "pipe_owner_mismatch")
                    break
            thread.join(timeout=10)
            if thread.is_alive():
                # 属主校验在客户端先关连接, 服务端 ConnectNamedPipe 可能撞 WinError 232
                # 只记日志重试而不计 served_count; 此时补一条真实连接让 serve 收满 max_connections。
                # 必须恢复真实 SID 才能通过客户端属主校验, 否则补连仍被拒。
                proto.current_user_sid = orig
                self._roundtrip(pipe_name, dict(VALID))
                thread.join(timeout=10)
            self.assertFalse(thread.is_alive())
        finally:
            proto.current_user_sid = orig
            if daemon._guard.owned:
                daemon._guard.release()

    def test_surrogate_marker_rejected_keepalive(self):
        pipe_name = self._pipe()
        mutex_name = r"Local\commands-host-test-" + uuid.uuid4().hex[:12]
        daemon = hd.HostDaemon(pipe_name=pipe_name, mutex_name=mutex_name, handler=lambda req: proto.ok_response("ok"))
        errors = []

        def serve():
            try:
                daemon.serve(max_connections=2)
            except Exception as exc:  # noqa: BLE001
                errors.append(exc)

        thread = threading.Thread(target=serve, daemon=True)
        thread.start()
        try:
            bad = self._send_raw_frame(pipe_name, dict(VALID, host_marker={"COMMANDS_HOST_JOB": "\ud800"}))
            self.assertFalse(bad["ok"])
            self.assertEqual(bad["code"], "bad_request")
            good = self._roundtrip(pipe_name, dict(VALID))
            self.assertTrue(good["ok"], good)
            thread.join(timeout=10)
            self.assertFalse(thread.is_alive(), "孤立代理项单帧不得打掉 serve")
            self.assertEqual(errors, [])
            self.assertEqual(daemon.served_count, 2)
            self.assertFalse(daemon._guard.owned)
        finally:
            if daemon._guard.owned:
                daemon._guard.release()

    @staticmethod
    def _send_raw_frame(pipe_name: str, obj: dict, timeout: float = 5.0) -> dict:
        raw = json.dumps(obj, ensure_ascii=True, separators=(",", ":")).encode("utf-8")
        frame = struct.pack(">I", len(raw)) + raw
        deadline = time.monotonic() + timeout
        last = None
        while time.monotonic() < deadline:
            try:
                conn = open(pipe_name, "r+b", buffering=0)
            except OSError as exc:
                last = exc
                time.sleep(0.02)
                continue
            with conn:
                view = memoryview(frame)
                while view:
                    sent = conn.write(view)
                    if not sent:
                        raise AssertionError("管道写入未推进")
                    view = view[sent:]
                resp = proto.read_frame(conn)
            if resp is None:
                raise AssertionError("服务端未返回响应帧")
            return resp
        raise AssertionError(f"连不上测试管道: {last}")

    def test_main_once_smoke(self):
        pipe_name = self._pipe()
        mutex_name = r"Local\commands-host-test-" + uuid.uuid4().hex[:12]
        result = []
        thread = threading.Thread(
            target=lambda: result.append(
                hd.main(["--once", "--stub", "--pipe-name", pipe_name, "--mutex-name", mutex_name])
            ),
            daemon=True,
        )
        thread.start()
        resp = self._roundtrip(pipe_name, dict(VALID))
        self.assertFalse(resp["ok"])
        self.assertEqual(resp["code"], "not_implemented")
        thread.join(timeout=10)
        self.assertFalse(thread.is_alive())
        self.assertEqual(result, [0])

    def test_main_wires_service_and_marks_interrupted(self):
        """main 默认接真实 HostService: 启动先标 interrupted 不重放; 未登记 token 回 bad_token。"""
        import tempfile

        import host_state

        pipe_name = self._pipe()
        mutex_name = r"Local\commands-host-test-" + uuid.uuid4().hex[:12]
        with tempfile.TemporaryDirectory() as tmp:
            store = host_state.JobStore(tmp)
            root = Path(tmp) / "repo"
            (root / ".commands").mkdir(parents=True)
            queued = store.create_job(
                session_id="s1", root=str(root), cwd=str(root), task="test.full", now=100.0,
            )
            result = []
            thread = threading.Thread(
                target=lambda: result.append(
                    hd.main(["--once", "--data-dir", tmp, "--pipe-name", pipe_name, "--mutex-name", mutex_name])
                ),
                daemon=True,
            )
            thread.start()
            resp = self._roundtrip(pipe_name, dict(VALID))
            thread.join(timeout=10)
            self.assertFalse(thread.is_alive())
            self.assertEqual(result, [0])
            self.assertFalse(resp["ok"])
            self.assertEqual(resp["code"], "bad_token")
            after = store.require_job(queued["id"])
            self.assertEqual(after["status"], "interrupted")
            self.assertEqual(after["error"], "daemon_restart")
            self.assertEqual(host_state.JobStore(tmp).list_jobs()[0]["status"], "interrupted")

    def test_daemon_rejects_second_instance(self):
        hold = hd.SingleInstance(r"Local\commands-host-test-" + uuid.uuid4().hex[:12])
        self.assertTrue(hold.acquire())
        try:
            daemon = hd.HostDaemon(pipe_name=self._pipe(), mutex_name=hold.name)
            with self.assertRaises(hd.AlreadyRunningError):
                daemon.serve(max_connections=1)
            self.assertEqual(daemon.served_count, 0)
        finally:
            hold.release()

    def test_serve_concurrent_connections(self):
        """第一条连接在 handler 里阻塞等待时, 第二条连接仍能被 accept 并立即得到响应。"""
        pipe_name = self._pipe()
        mutex_name = r"Local\commands-host-test-" + uuid.uuid4().hex[:12]
        entered = threading.Event()
        release = threading.Event()

        class BlockingDaemon(hd.HostDaemon):
            def handle_connection(self, conn, handler):
                try:
                    raw = proto.read_frame(conn)
                    if raw is None:
                        resp = proto.error_response("empty_request", "空连接")
                    else:
                        req = proto.parse_request(raw)
                        if req.task == "slow":
                            entered.set()
                            release.wait(10)
                            resp = proto.ok_response("slow-done", status="done", rc=0)
                        else:
                            resp = handler(req)
                except proto.ProtocolError as exc:
                    resp = proto.error_response(exc.code, str(exc))
                proto.write_frame(conn, resp)
                return resp

        daemon = BlockingDaemon(
            pipe_name=pipe_name,
            mutex_name=mutex_name,
            handler=lambda req: proto.ok_response("fast", task=req.task),
        )
        result = []
        thread = threading.Thread(target=lambda: result.append(daemon.serve(max_connections=2)), daemon=True)
        thread.start()
        try:
            slow_result = []

            def slow_call():
                slow_result.append(self._roundtrip(pipe_name, dict(VALID, task="slow")))

            slow_thread = threading.Thread(target=slow_call, daemon=True)
            slow_thread.start()
            self.assertTrue(entered.wait(5), "第一条连接应已进入 handler")
            started = time.monotonic()
            fast = self._roundtrip(pipe_name, dict(VALID, task="fast"))
            elapsed = time.monotonic() - started
            self.assertTrue(fast["ok"], fast)
            self.assertEqual(fast["task"], "fast")
            self.assertLess(elapsed, 2.0, "长等待连接不得阻塞第二条连接的接入与响应")
            release.set()
            slow_thread.join(timeout=5)
            self.assertEqual(slow_result[0]["status"], "done")
            thread.join(timeout=10)
            self.assertFalse(thread.is_alive())
            self.assertEqual(daemon.served_count, 2)
            self.assertFalse(daemon._guard.owned)
        finally:
            release.set()
            if daemon._guard.owned:
                daemon._guard.release()

    def test_serve_joins_connection_threads(self):
        """max_connections 达到后 serve 必须等 handler 线程写完响应才返回(不截断最后一帧)。"""
        pipe_name = self._pipe()
        mutex_name = r"Local\commands-host-test-" + uuid.uuid4().hex[:12]
        started = threading.Event()
        finish = threading.Event()

        def handler(req):
            started.set()
            finish.wait(5)
            return proto.ok_response("late", status="done", rc=0)

        daemon = hd.HostDaemon(pipe_name=pipe_name, mutex_name=mutex_name, handler=handler)
        result = []
        thread = threading.Thread(target=lambda: result.append(daemon.serve(max_connections=1)), daemon=True)
        thread.start()
        resp_box = []

        def client():
            resp_box.append(self._roundtrip(pipe_name, dict(VALID)))

        try:
            client_thread = threading.Thread(target=client, daemon=True)
            client_thread.start()
            self.assertTrue(started.wait(5), "连接应已进入 handler")
            # handler 尚未返回, serve 仍被 join 挡住
            time.sleep(0.1)
            self.assertTrue(thread.is_alive())
            finish.set()
            client_thread.join(timeout=10)
            self.assertEqual(len(resp_box), 1)
            resp = resp_box[0]
            self.assertTrue(resp["ok"], resp)
            self.assertEqual(resp["message"], "late")
            thread.join(timeout=10)
            self.assertFalse(thread.is_alive())
            self.assertEqual(result, [1])
            self.assertFalse(daemon._guard.owned)
        finally:
            finish.set()
            if daemon._guard.owned:
                daemon._guard.release()

    def test_slow_reader_write_timeout_releases_slot(self):
        """F15: 客户端不读超 64KB 响应导致写阻塞, 超 write_timeout 后关闭连接并释放连接槽位。"""
        pipe_name = self._pipe()
        mutex_name = r"Local\commands-host-test-" + uuid.uuid4().hex[:12]
        big_output = "x" * (200 * 1024)

        def handler(req):
            if req.task == "big":
                return proto.ok_response("big", status="done", rc=0, output=big_output)
            return proto.ok_response("small", status="done", rc=0)

        daemon = hd.HostDaemon(
            pipe_name=pipe_name,
            mutex_name=mutex_name,
            handler=handler,
            max_concurrent_connections=1,
            write_timeout_seconds=0.2,
            read_timeout_seconds=2.0,
        )
        errors = []

        def serve():
            try:
                daemon.serve(max_connections=2)
            except Exception as exc:  # noqa: BLE001
                errors.append(exc)

        thread = threading.Thread(target=serve, daemon=True)
        thread.start()
        conn1 = None
        try:
            deadline = time.monotonic() + 5.0
            while time.monotonic() < deadline:
                try:
                    conn1 = open(pipe_name, "r+b", buffering=0)
                    break
                except OSError:
                    time.sleep(0.02)
            self.assertIsNotNone(conn1, "连不上测试管道")
            proto.write_frame(conn1, dict(VALID, task="big"))
            # 不读响应: 200KB 响应超出 64KB 管道缓冲, 服务端写阻塞直至 write_timeout 触发并释放槽位
            time.sleep(1.2)
            resp = self._roundtrip(pipe_name, dict(VALID, task="small"))
            self.assertTrue(resp["ok"], resp)
            self.assertEqual(resp["message"], "small")
            thread.join(timeout=10)
        finally:
            if conn1 is not None:
                conn1.close()
            if daemon._guard.owned:
                daemon._guard.release()
        self.assertFalse(thread.is_alive(), "写超时后连接线程必须退出, 第二条请求才能正常接入")
        self.assertEqual(errors, [])
        self.assertEqual(daemon.served_count, 2)
        self.assertFalse(daemon._guard.owned)

    def test_read_timeout_returns_error_frame(self):
        """连接建立后不发请求帧, 超过 read_timeout 服务端回 read_timeout 错误帧并关闭连接。"""
        pipe_name = self._pipe()
        mutex_name = r"Local\commands-host-test-" + uuid.uuid4().hex[:12]
        daemon = hd.HostDaemon(
            pipe_name=pipe_name,
            mutex_name=mutex_name,
            handler=lambda req: proto.ok_response("ok"),
            read_timeout_seconds=0.15,
        )
        errors = []

        def serve():
            try:
                daemon.serve(max_connections=1)
            except Exception as exc:  # noqa: BLE001
                errors.append(exc)

        thread = threading.Thread(target=serve, daemon=True)
        thread.start()
        conn = None
        try:
            deadline = time.monotonic() + 5.0
            while time.monotonic() < deadline:
                try:
                    conn = open(pipe_name, "r+b", buffering=0)
                    break
                except OSError:
                    time.sleep(0.02)
            self.assertIsNotNone(conn, "连不上测试管道")
            started = time.monotonic()
            resp = proto.read_frame(conn)
            elapsed = time.monotonic() - started
            self.assertIsNotNone(resp, "读超时应返回错误帧")
            self.assertFalse(resp["ok"])
            self.assertEqual(resp["code"], "read_timeout")
            self.assertLess(elapsed, 3.0)
            thread.join(timeout=10)
        finally:
            if conn is not None:
                conn.close()
            if daemon._guard.owned:
                daemon._guard.release()
        self.assertFalse(thread.is_alive())
        self.assertEqual(errors, [])
        self.assertFalse(daemon._guard.owned)

    def test_request_timeout_returns_error(self):
        """handler 超过 request_timeout 未返回 -> 回 request_timeout 错误帧, 不无限占用连接线程。"""
        pipe_name = self._pipe()
        mutex_name = r"Local\commands-host-test-" + uuid.uuid4().hex[:12]
        gate = threading.Event()

        def slow_handler(req):
            gate.wait(10)
            return proto.ok_response("late", status="done", rc=0)

        daemon = hd.HostDaemon(
            pipe_name=pipe_name,
            mutex_name=mutex_name,
            handler=slow_handler,
            request_timeout_seconds=0.15,
        )
        errors = []

        def serve():
            try:
                daemon.serve(max_connections=1)
            except Exception as exc:  # noqa: BLE001
                errors.append(exc)

        thread = threading.Thread(target=serve, daemon=True)
        thread.start()
        try:
            started = time.monotonic()
            resp = self._roundtrip(pipe_name, dict(VALID))
            elapsed = time.monotonic() - started
            self.assertFalse(resp["ok"], resp)
            self.assertEqual(resp["code"], "request_timeout")
            self.assertLess(elapsed, 3.0)
            gate.set()
            thread.join(timeout=10)
        finally:
            gate.set()
            if daemon._guard.owned:
                daemon._guard.release()
        self.assertFalse(thread.is_alive())
        self.assertEqual(errors, [])
        self.assertFalse(daemon._guard.owned)


if __name__ == "__main__":
    unittest.main()