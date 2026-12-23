"""host_protocol.py 单测: JSON 帧编解码 / HostRequest 校验 / 宿主标记抓取 / 响应构造 / 管道客户端。

## 测试计划
- test_frame_roundtrip                    多帧顺序读写 + UTF-8 中文参数保持
- test_frame_eof_and_truncation           边界 EOF 返回 None; 帧头/帧体截断 -> truncated_frame
- test_frame_bad_json_and_limits          非 JSON / 非对象 -> bad_json; 空帧与深嵌套 RecursionError -> bad_json; 超限长度 -> frame_too_large
- test_encode_rejects_oversize            发送前超限即拒
- test_request_roundtrip                  HostRequest -> to_dict -> parse_request 全字段往返
- test_request_defaults_and_markers       缺省 args/host_marker; has_host_marker 判据、collect_host_markers 仅收 COMMANDS_HOST_*
- test_collect_host_markers_caps          收集端按共享常量过滤超长键/截断超长值/总预算封顶, 结果能通过 parse_request
- test_request_class_requires_caller_fields  HostRequest 的 caller_pid/caller_created 无非法默认值(必填)
- test_request_rejects_bad_cwd            相对路径/.. 段/非规范分隔符与尾点空格/NUL/换行 -> bad_request
- test_request_rejects_bad_fields         未知字段/task 非法/args 非法/pid 非法/版本不支持
- test_request_boundary_limits            token>64 / args>256 项或单项>32768 / marker 键>128 值>1024 或超总量 / 孤立代理项 / v=True 边界用例
- test_request_optional_wait_and_detach   S3 扩展: wait_seconds/detach 缺省与往返; 非法类型/越界/NaN -> bad_request; 默认字段不改变 S1 to_dict 字段集
- test_response_helpers                   ok_response / error_response 形状
- test_default_pipe_name                  管道名含用户名
- test_pipe_roundtrip_non_windows         非 Windows 抛 unsupported_os(Windows 真管道在 daemon 测试覆盖)
- test_pipe_server_identity_win32_mocked  真函数体+Mock Win32: High/Medium IL RID、creation_time、失败归一与非 Windows 分支(F33)
- test_pipe_roundtrip_on_connect           属主校验后、发帧前调用 on_connect; 属主不符或回调失败不发帧(F34)
"""
from __future__ import annotations

import io
import json
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))

import host_protocol as proto  # noqa: E402

VALID = {
    "token": "dh-k7m2-x9q3-f4a8-8c",
    "cwd": r"C:\Projects\demo",
    "task": "test.full",
    "args": ["--reason", "中文 参数"],
    "caller_pid": 4321,
    "caller_created": 133000000000000000,
    "host_marker": {},
}


class FrameTest(unittest.TestCase):
    def test_frame_roundtrip(self):
        buf = io.BytesIO()
        first = {"a": 1, "msg": "中文"}
        second = {"nested": {"ok": True}, "list": [1, 2, 3]}
        proto.write_frame(buf, first)
        proto.write_frame(buf, second)
        buf.seek(0)
        self.assertEqual(proto.read_frame(buf), first)
        self.assertEqual(proto.read_frame(buf), second)
        self.assertIsNone(proto.read_frame(buf))

    def test_frame_eof_and_truncation(self):
        self.assertIsNone(proto.read_frame(io.BytesIO(b"")))
        with self.assertRaises(proto.ProtocolError) as ctx:
            proto.read_frame(io.BytesIO(b"\x00\x00"))
        self.assertEqual(ctx.exception.code, "truncated_frame")
        frame = proto.encode_frame({"a": 1})
        with self.assertRaises(proto.ProtocolError) as ctx:
            proto.read_frame(io.BytesIO(frame[:-2]))
        self.assertEqual(ctx.exception.code, "truncated_frame")

    def test_frame_bad_json_and_limits(self):
        for raw in (b"not json", b"[1,2]", b"\xff\xfe"):
            with self.assertRaises(proto.ProtocolError) as ctx:
                proto.read_frame(io.BytesIO(len(raw).to_bytes(4, "big") + raw))
            self.assertEqual(ctx.exception.code, "bad_json", f"raw={raw!r}")
        huge = (proto.MAX_FRAME_BYTES + 1).to_bytes(4, "big")
        with self.assertRaises(proto.ProtocolError) as ctx:
            proto.read_frame(io.BytesIO(huge))
        self.assertEqual(ctx.exception.code, "frame_too_large")
        # size == 0 空帧 -> bad_json
        with self.assertRaises(proto.ProtocolError) as ctx:
            proto.read_frame(io.BytesIO((0).to_bytes(4, "big")))
        self.assertEqual(ctx.exception.code, "bad_json")
        # 深嵌套 JSON 触发 RecursionError 也必须转成 bad_json 而不是穿出
        deep = b"[" * 3000 + b"]" * 3000
        with self.assertRaises(proto.ProtocolError) as ctx:
            proto.read_frame(io.BytesIO(len(deep).to_bytes(4, "big") + deep))
        self.assertEqual(ctx.exception.code, "bad_json")

    def test_encode_rejects_oversize(self):
        with self.assertRaises(proto.ProtocolError) as ctx:
            proto.encode_frame({"x": "a" * (proto.MAX_FRAME_BYTES + 10)})
        self.assertEqual(ctx.exception.code, "frame_too_large")
        with self.assertRaises(proto.ProtocolError):
            proto.encode_frame(["not", "dict"])  # type: ignore[arg-type]


class RequestTest(unittest.TestCase):
    def test_request_roundtrip(self):
        req = proto.parse_request(dict(VALID, v=1))
        self.assertEqual(req.token, VALID["token"])
        self.assertEqual(req.cwd, VALID["cwd"])
        self.assertEqual(req.task, VALID["task"])
        self.assertEqual(req.args, ("--reason", "中文 参数"))
        self.assertEqual((req.caller_pid, req.caller_created), (4321, 133000000000000000))
        self.assertEqual(proto.parse_request(req.to_dict()), req)

    def test_request_defaults_and_markers(self):
        minimal = {"token": "t", "cwd": r"C:\abs\path", "task": "ship.commit", "caller_pid": 1, "caller_created": 0}
        req = proto.parse_request(minimal)
        self.assertEqual(req.args, ())
        self.assertEqual(req.host_marker, {})
        self.assertFalse(req.has_host_marker)
        req2 = proto.parse_request(dict(minimal, host_marker={"COMMANDS_HOST_JOB": "k7m2-x9qd"}))
        self.assertTrue(req2.has_host_marker)
        env = {"COMMANDS_HOST_JOB": "x", "COMMANDS_HOST_SESSION": "y", "OTHER": "z", "PATH": "p"}
        self.assertEqual(proto.collect_host_markers(env), {"COMMANDS_HOST_JOB": "x", "COMMANDS_HOST_SESSION": "y"})

    def test_request_rejects_bad_cwd(self):
        bad_cwds = (
            "relative/path", "", "  ", "C:\\a\x00b", "C:\\a\nb", 123, "x" * 40000,
            r"C:\a\..\b", r"C:\..\b", r"C:\a\.\b", r"C:\a\\b", r"C:\a\b\\",
            r"C:\a\b\.", r"C:\a\b ", r"C:/a/b", r"C:\a\..\..\b",
        )
        for cwd in bad_cwds:
            with self.assertRaises(proto.ProtocolError) as ctx:
                proto.parse_request(dict(VALID, cwd=cwd))
            self.assertEqual(ctx.exception.code, "bad_request", f"cwd={cwd!r}")

    def test_request_rejects_bad_fields(self):
        bad_cases = [
            dict(VALID, unknown=1),
            dict(VALID, v=2),
            dict(VALID, v="1"),
            dict(VALID, token=""),
            dict(VALID, token="a\nb"),
            dict(VALID, token=123),
            dict(VALID, task=""),
            dict(VALID, task="--bad"),
            dict(VALID, task="a b"),
            dict(VALID, args="not-list"),
            dict(VALID, args=[1]),
            dict(VALID, args=["ok", "bad\x00arg"]),
            dict(VALID, caller_pid=0),
            dict(VALID, caller_pid=True),
            dict(VALID, caller_pid="123"),
            dict(VALID, caller_created=-1),
            dict(VALID, caller_created=None),
            dict(VALID, host_marker=[]),
            dict(VALID, host_marker={"K": 1}),
            dict(VALID, host_marker={"": "v"}),
        ]
        for case in bad_cases:
            with self.assertRaises(proto.ProtocolError) as ctx:
                proto.parse_request(case)
            self.assertIn(ctx.exception.code, ("bad_request", "unsupported_version"), f"case={case!r}")
        with self.assertRaises(proto.ProtocolError) as ctx:
            proto.parse_request(["not", "dict"])
        self.assertEqual(ctx.exception.code, "bad_request")
        with self.assertRaises(proto.ProtocolError) as ctx:
            proto.parse_request(dict(VALID, v=2))
        self.assertEqual(ctx.exception.code, "unsupported_version")

    def test_request_boundary_limits(self):
        marker_big_value = dict(VALID, host_marker={"K": "v" * (proto.MAX_MARKER_VALUE_LEN + 1)})
        marker_big_key = dict(VALID, host_marker={"K" * (proto.MAX_MARKER_KEY_LEN + 1): "v"})
        marker_big_total = dict(VALID, host_marker={f"K{i:04d}": "v" * 1000 for i in range(80)})
        cases = [
            dict(VALID, token="t" * 65),
            dict(VALID, args=["a"] * 257),
            dict(VALID, args=["a" * 32769]),
            marker_big_value,
            marker_big_key,
            marker_big_total,
            dict(VALID, host_marker={"K": "\ud800"}),
            dict(VALID, v=True),
        ]
        for case in cases:
            with self.assertRaises(proto.ProtocolError) as ctx:
                proto.parse_request(case)
            self.assertEqual(ctx.exception.code, "bad_request", f"case keys={sorted(case)}")
        # 恰在边界内应通过
        ok = proto.parse_request(dict(
            VALID,
            token="t" * 64,
            args=["a"] * 256,
            host_marker={"K" * proto.MAX_MARKER_KEY_LEN: "v" * proto.MAX_MARKER_VALUE_LEN},
        ))
        self.assertEqual(len(ok.token), 64)
        self.assertEqual(len(ok.args), 256)
        self.assertEqual(len(ok.host_marker), 1)

    def test_request_optional_wait_and_detach(self):
        base = proto.parse_request(dict(VALID))
        self.assertEqual((base.wait_seconds, base.detach), (0.0, False))
        self.assertNotIn("wait_seconds", base.to_dict(), "S1 兼容: 默认值不扩字段集")
        self.assertNotIn("detach", base.to_dict())

        ext = proto.parse_request(dict(VALID, wait_seconds=12.5, detach=True))
        self.assertEqual((ext.wait_seconds, ext.detach), (12.5, True))
        self.assertIs(ext.to_dict()["detach"], True)
        self.assertEqual(ext.to_dict()["wait_seconds"], 12.5)
        self.assertEqual(proto.parse_request(ext.to_dict()), ext)

        zero = proto.parse_request(dict(VALID, wait_seconds=0, detach=False))
        self.assertEqual((zero.wait_seconds, zero.detach), (0.0, False))
        for bad_wait in (-0.1, "1", True, None, float("nan"), float("inf"), 10**400, proto.MAX_WAIT_SECONDS + 1):
            with self.assertRaises(proto.ProtocolError) as ctx:
                proto.parse_request(dict(VALID, wait_seconds=bad_wait))
            self.assertEqual(ctx.exception.code, "bad_request", f"wait_seconds={bad_wait!r}")
        for bad_detach in (1, 0, "true", None, []):
            with self.assertRaises(proto.ProtocolError) as ctx:
                proto.parse_request(dict(VALID, detach=bad_detach))
            self.assertEqual(ctx.exception.code, "bad_request", f"detach={bad_detach!r}")

    def test_collect_host_markers_caps(self):
        long_key = proto.HOST_MARKER_PREFIX + "K" * (proto.MAX_MARKER_KEY_LEN + 10)
        env = {
            long_key: "x",
            "COMMANDS_HOST_LONG": "v" * (proto.MAX_MARKER_VALUE_LEN + 500),
            "COMMANDS_HOST_SHORT": "ok",
        }
        markers = proto.collect_host_markers(env)
        self.assertNotIn(long_key, markers)
        self.assertEqual(len(markers["COMMANDS_HOST_LONG"]), proto.MAX_MARKER_VALUE_LEN)
        self.assertEqual(markers["COMMANDS_HOST_SHORT"], "ok")
        req = proto.parse_request(dict(VALID, host_marker=markers))
        self.assertTrue(req.has_host_marker)
        # 总预算封顶: 超出 MAX_MARKER_BYTES 的整批标记被截到预算内, 且仍能通过 parse_request
        bulk = {f"COMMANDS_HOST_BULK_{i:03d}": "b" * 1000 for i in range(80)}
        capped = proto.collect_host_markers(bulk)
        self.assertLess(len(capped), len(bulk))
        self.assertGreater(len(capped), 0)
        self.assertLessEqual(
            len(json.dumps(capped, ensure_ascii=False, separators=(",", ":")).encode("utf-8")),
            proto.MAX_MARKER_BYTES,
        )
        self.assertEqual(proto.parse_request(dict(VALID, host_marker=capped)).host_marker, capped)

    def test_request_class_requires_caller_fields(self):
        with self.assertRaises(TypeError):
            proto.HostRequest(token="t", cwd=r"C:\x", task="test.full")  # type: ignore[call-arg]
        req = proto.HostRequest(token="t", cwd=r"C:\x", task="test.full", caller_pid=1, caller_created=2)
        self.assertEqual(proto.parse_request(req.to_dict()), req)

    def test_response_helpers(self):
        ok = proto.ok_response("done", job="k7m2-x9qd")
        self.assertEqual(ok["v"], proto.PROTOCOL_VERSION)
        self.assertTrue(ok["ok"])
        self.assertEqual((ok["code"], ok["message"], ok["job"]), ("ok", "done", "k7m2-x9qd"))
        err = proto.error_response("bad_request", "坏了")
        self.assertFalse(err["ok"])
        self.assertEqual((err["code"], err["message"]), ("bad_request", "坏了"))

    def test_default_pipe_name(self):
        name = proto.default_pipe_name("alice")
        self.assertEqual(name, r"\\.\pipe\commands-host-alice")
        self.assertIn(r"\\.\pipe\commands-host-", proto.default_pipe_name())

    def test_pipe_roundtrip_non_windows(self):
        if sys.platform == "win32":
            self.skipTest("Windows 真管道在 test_host_daemon 覆盖")
        with self.assertRaises(proto.ProtocolError) as ctx:
            proto.pipe_roundtrip("pipe", {})
        self.assertEqual(ctx.exception.code, "unsupported_os")

    def test_pipe_server_identity_win32_mocked(self):
        """F33/真实 Windows 修复: 以假 WinDLL/conn 走 pipe_server_identity 真函数体,
        覆盖 GetSidSubAuthorityCount 的 PUCHAR 指针契约、IL RID/创建时间/失败归一/非 Windows。"""
        import ctypes
        from ctypes import wintypes

        state = {"rid": 0x3000, "count": 1, "fail": "", "creation": (0x01D00000, 0x12345678)}
        sid_buf = ctypes.create_string_buffer(16)
        sid_buf[0] = 1  # SID_REVISION
        sid_buf[1] = 1  # SubAuthorityCount

        class _FakeK32:
            def __init__(self, *a, **k):
                self.GetNamedPipeServerProcessId = lambda h, out: (
                    0 if state["fail"] == "pipeid" else (setattr(out._obj, "value", 4242) or 1)
                )
                self.OpenProcess = lambda access, inherit, pid: (
                    0 if state["fail"] == "openproc" else 0x1234
                )

                def _times(handle, created, *rest):
                    if state["fail"] == "times":
                        return 0
                    # 真 Windows 上 3 个可选 out 参数传 NULL 会 access violation, 须全给可写缓冲区
                    state["times_out_params"] = rest
                    created._obj.dwHighDateTime, created._obj.dwLowDateTime = state["creation"]
                    return 1

                self.GetProcessTimes = _times
                self.CloseHandle = lambda handle: 1

        class _SidCount:
            """模拟 Win32 GetSidSubAuthorityCount 的 PUCHAR 契约: 返回指向 count 字节的指针。

            同时记录生产代码声明的 restype, 以便 restype 退化成 c_ubyte 时被断言捕获。
            """

            def __init__(self):
                self.argtypes = None
                self.restype = None
                self.returns = []

            def __call__(self, sid_ptr):
                state["count_restype"] = self.restype
                if state["fail"] == "count":
                    ptr = None
                else:
                    sid_buf[1] = state["count"]
                    ptr = ctypes.cast(ctypes.byref(sid_buf, 1), ctypes.POINTER(ctypes.c_ubyte))
                self.returns.append(ptr)
                return ptr

        class _FakeAdv:
            def __init__(self, *a, **k):
                state["adv"] = self

                def _token(handle, access, out):
                    if state["fail"] == "token":
                        return 0
                    out._obj.value = 0x5678
                    return 1

                def _tok_info(handle, cls, buf, size, ret):
                    if state["fail"] == "tokinfo":
                        return 0
                    if buf is None:
                        ret._obj.value = ctypes.sizeof(ctypes.c_void_p) + ctypes.sizeof(wintypes.DWORD)
                        return 1
                    ctypes.memmove(buf, ctypes.byref(ctypes.c_void_p(ctypes.addressof(sid_buf))),
                                   ctypes.sizeof(ctypes.c_void_p))
                    return 1

                def _sid_sub(sid_ptr, index):
                    if state["fail"] == "sub":
                        return None
                    addr = sid_ptr + 8 + 4 * index
                    ctypes.memmove(addr, ctypes.byref(ctypes.c_uint32(state["rid"])), 4)
                    return ctypes.cast(addr, ctypes.POINTER(wintypes.DWORD))

                self.OpenProcessToken = _token
                self.GetTokenInformation = _tok_info
                self.GetSidSubAuthorityCount = _SidCount()
                self.GetSidSubAuthority = _sid_sub

        def _fake_windll(name, *a, **k):
            return _FakeK32() if name == "kernel32" else _FakeAdv()

        class _Conn:
            def fileno(self):
                return 0

        with mock.patch.object(ctypes, "WinDLL", side_effect=_fake_windll), \
                mock.patch("msvcrt.get_osfhandle", return_value=0x99, create=True):
            ident = proto.pipe_server_identity(_Conn())
            self.assertEqual(ident["pid"], 4242)
            self.assertEqual(ident["creation_time"], (0x01D00000 << 32) | 0x12345678)
            self.assertEqual(ident["integrity_level"], 0x3000)  # High IL
            # PUCHAR 契约: 生产必须把 restype 声明为指针, 且 mock 返回的是指针而非字节值
            self.assertEqual(state["count_restype"], ctypes.POINTER(ctypes.c_ubyte))
            self.assertIsInstance(state["adv"].GetSidSubAuthorityCount.returns[0],
                                  ctypes.POINTER(ctypes.c_ubyte))
            # GetProcessTimes 须提供全部 4 个可写 FILETIME 缓冲区(真 Windows 传 NULL 会访问违规)
            self.assertEqual(len(state["times_out_params"]), 3)
            self.assertTrue(all(p is not None for p in state["times_out_params"]))
            state["rid"] = 0x2000  # Medium IL
            self.assertEqual(proto.pipe_server_identity(_Conn())["integrity_level"], 0x2000)
            for fail in ("pipeid", "openproc", "times", "token", "tokinfo", "count", "sub"):
                with self.subTest(fail=fail):
                    state["fail"] = fail
                    with self.assertRaises(proto.ProtocolError) as ctx:
                        proto.pipe_server_identity(_Conn())
                    self.assertEqual(ctx.exception.code, "pipe_peer_check_failed")
            state["fail"] = ""
            state["count"] = 0
            with self.assertRaises(proto.ProtocolError) as ctx:
                proto.pipe_server_identity(_Conn())
            self.assertEqual(ctx.exception.code, "pipe_peer_check_failed")
            with mock.patch.object(sys, "platform", "linux"):
                with self.assertRaises(OSError):
                    proto.pipe_server_identity(_Conn())

    def test_pipe_roundtrip_on_connect(self):
        """F34: 属主校验通过后发帧前调 on_connect; 属主不符或回调抛错则不发帧。"""
        from unittest import mock

        events = []

        class _FakeConn:
            def fileno(self):
                return 0

            def write(self, data):
                return len(data)

            def flush(self):
                pass

            def read(self, n):
                return b""

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

        conn = _FakeConn()
        with mock.patch.object(sys, "platform", "win32"), \
                mock.patch("builtins.open", return_value=conn), \
                mock.patch.object(proto, "current_user_sid", return_value="S-1-5-21-1-2-3-4"), \
                mock.patch.object(proto, "pipe_owner_sid", return_value="S-1-5-21-1-2-3-4"), \
                mock.patch.object(proto, "write_frame", side_effect=lambda c, o: events.append("frame")), \
                mock.patch.object(proto, "read_frame", return_value={"ok": True, "code": "ok"}):
            cb = lambda c: events.append("cb")
            resp = proto.pipe_roundtrip("pipe", {"op": "status"}, on_connect=cb)
            self.assertEqual(resp["ok"], True)
            self.assertEqual(events, ["cb", "frame"])

        events.clear()
        with mock.patch.object(sys, "platform", "win32"), \
                mock.patch("builtins.open", return_value=conn), \
                mock.patch.object(proto, "current_user_sid", return_value="S-1-5-21-1-2-3-4"), \
                mock.patch.object(proto, "pipe_owner_sid", return_value="S-1-5-9"), \
                mock.patch.object(proto, "write_frame", side_effect=lambda c, o: events.append("frame")):
            with self.assertRaises(proto.ProtocolError) as ctx:
                proto.pipe_roundtrip("pipe", {"op": "status"}, on_connect=lambda c: events.append("cb"))
            self.assertEqual(ctx.exception.code, "pipe_owner_mismatch")
            self.assertEqual(events, [])

        events.clear()
        with mock.patch.object(sys, "platform", "win32"), \
                mock.patch("builtins.open", return_value=conn), \
                mock.patch.object(proto, "current_user_sid", return_value="S-1-5-21-1-2-3-4"), \
                mock.patch.object(proto, "pipe_owner_sid", return_value="S-1-5-21-1-2-3-4"), \
                mock.patch.object(proto, "write_frame", side_effect=lambda c, o: events.append("frame")):
            def _deny(c):
                events.append("cb")
                raise proto.ProtocolError("pipe_peer_untrusted", "Medium IL")

            with self.assertRaises(proto.ProtocolError) as ctx:
                proto.pipe_roundtrip("pipe", {"op": "status"}, on_connect=_deny)
            self.assertEqual(ctx.exception.code, "pipe_peer_untrusted")
            self.assertEqual(events, ["cb"])


if __name__ == "__main__":
    unittest.main()