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
- test_handle_connection_error_branches  真管道错误分支: 空连接 / handler 抛异常 / 返回非 dict / 返回不可序列化对象
- test_pipe_roundtrip_rejects_foreign_owner  客户端校验管道属主 SID, 不匹配拒绝发送
- test_surrogate_marker_rejected_keepalive  孤立代理项 host_marker 帧回 bad_request 且 serve 继续服务
- test_main_once_smoke                    main(["--once"]) 真管道冒烟: 桩 not_implemented 后返回 0
- test_main_returns_2_when_mutex_held     互斥体被占用时 main() 返回 2 并打印 [STOP]
- test_daemon_rejects_second_instance    互斥体被占用时 serve 立即抛 AlreadyRunningError 不阻塞
"""
from __future__ import annotations

import json
import struct
import sys
import threading
import time
import unittest
import uuid
from pathlib import Path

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
    return f"doubao-host-test-{kind}-{uuid.uuid4().hex[:12]}"


class CrossPlatformTest(unittest.TestCase):
    def test_default_mutex_name(self):
        self.assertEqual(hd.default_mutex_name("alice"), r"Local\doubao-host-alice")
        self.assertTrue(hd.default_mutex_name().startswith("Local\\doubao-host-"))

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
        self.assertEqual(hd.user_only_sddl(sid), f"D:P(A;;GA;;;{sid})")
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
                rc = hd.main(["--once", "--mutex-name", name, "--pipe-name", r"\\.\pipe\doubao-host-test-unused"])
            self.assertEqual(rc, 2)
            self.assertIn("[STOP]", err.getvalue())
        finally:
            hold.release()

    def test_windows_only_guards(self):
        if hd.IS_WINDOWS:
            self.skipTest("仅非 Windows 覆盖")
        with self.assertRaises(OSError):
            hd.current_user_sid()
        with self.assertRaises(OSError):
            hd._create_pipe_handle(r"\\.\pipe\x")


@unittest.skipUnless(sys.platform == "win32", "命名管道/DACL 只能在 Windows 实测")
class WindowsPipeTest(unittest.TestCase):
    def _pipe(self) -> str:
        return rf"\\.\pipe\doubao-host-test-{uuid.uuid4().hex[:12]}"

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
        mutex_name = r"Local\doubao-host-test-" + uuid.uuid4().hex[:12]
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
            resp1 = self._roundtrip(pipe_name, dict(VALID, token="dh-a", host_marker={"DOUBAO_HOST_JOB": "x"}))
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
        mutex_name = r"Local\doubao-host-test-" + uuid.uuid4().hex[:12]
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
            self._connect_and_close(pipe_name)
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
                ["empty_request", "internal_error", "internal_error", "internal_error"],
            )
            self.assertFalse(daemon._guard.owned, "serve 退出必须释放互斥体")
        finally:
            if daemon._guard.owned:
                daemon._guard.release()

    @staticmethod
    def _connect_and_close(pipe_name: str, timeout: float = 5.0) -> None:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            try:
                conn = open(pipe_name, "r+b", buffering=0)
            except OSError:
                time.sleep(0.02)
                continue
            conn.close()
            return
        raise AssertionError("连不上测试管道(空连接)")

    def test_pipe_roundtrip_rejects_foreign_owner(self):
        pipe_name = self._pipe()
        mutex_name = r"Local\doubao-host-test-" + uuid.uuid4().hex[:12]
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
            self.assertFalse(thread.is_alive())
        finally:
            proto.current_user_sid = orig
            if daemon._guard.owned:
                daemon._guard.release()

    def test_surrogate_marker_rejected_keepalive(self):
        pipe_name = self._pipe()
        mutex_name = r"Local\doubao-host-test-" + uuid.uuid4().hex[:12]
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
            bad = self._send_raw_frame(pipe_name, dict(VALID, host_marker={"DOUBAO_HOST_JOB": "\ud800"}))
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
        mutex_name = r"Local\doubao-host-test-" + uuid.uuid4().hex[:12]
        result = []
        thread = threading.Thread(
            target=lambda: result.append(hd.main(["--once", "--pipe-name", pipe_name, "--mutex-name", mutex_name])),
            daemon=True,
        )
        thread.start()
        resp = self._roundtrip(pipe_name, dict(VALID))
        self.assertFalse(resp["ok"])
        self.assertEqual(resp["code"], "not_implemented")
        thread.join(timeout=10)
        self.assertFalse(thread.is_alive())
        self.assertEqual(result, [0])

    def test_daemon_rejects_second_instance(self):
        hold = hd.SingleInstance(r"Local\doubao-host-test-" + uuid.uuid4().hex[:12])
        self.assertTrue(hold.acquire())
        try:
            daemon = hd.HostDaemon(pipe_name=self._pipe(), mutex_name=hold.name)
            with self.assertRaises(hd.AlreadyRunningError):
                daemon.serve(max_connections=1)
            self.assertEqual(daemon.served_count, 0)
        finally:
            hold.release()


if __name__ == "__main__":
    unittest.main()