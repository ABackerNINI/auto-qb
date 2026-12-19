"""host_state.py / host_session.py 单测: 原子写 / 会话与 token 登记幂等 / 跨根拒绝 / 作业存储 / 重启中断标记。

## 测试计划
- test_default_data_dir_and_validation            COMMANDS_HOST_DATA_DIR 覆盖与平台默认目录; 正数校验/非法 idle_ttl
- test_atomic_write_json_and_read                 原子写/覆盖/失败清理临时文件; read_json 缺失/损坏/非对象
- test_session_ensure_idempotent_and_persistent   同会话同根幂等复用有效 token(跨实例持久化), 刷新 last_used, 根内子目录放行
- test_session_root_binding_and_validation        仓库根校验(存在且含 .commands); 同标识跨根拒绝; 非法会话标识
- test_session_token_merge_and_register           同 clone token 并入父会话(别名不换 token); register_token 冲突/幂等; 跨根不复用
- test_session_validation_order_and_lifecycle     校验顺序 格式->校验位->登记表; end 吊销; 空闲 TTL 过期重建; list/cleanup
- test_session_concurrent_ensure_threads         多线程并发 ensure 幂等(同一 token)
- test_session_concurrent_ensure_processes        多进程并发 ensure 幂等(跨进程文件锁 + 原子写)
- test_host_session_ensure_token_adapter          host_session.ensure_token 衔接层: 会话标识映射 + clone 兜底 token 复用/损坏忽略
- test_job_store_create_get_update                作业记录创建/校验/宽松 id 读取/原子更新/列表排序/损坏检测
- test_job_store_mark_unfinished_interrupted      重启恢复: 非终态标 interrupted(不重放), 终态不动, 重复调用幂等
- test_path_helpers                               root_key 平台大小写折叠; is_within_root 子目录放行/越界拒绝
- test_file_lock_timeout_and_exception_release    跨进程锁超时/异常释放/持锁等待
- test_file_lock_rejects_invalid_timeout          FileLock timeout 校验: 拒绝 bool/非数值/NaN/inf/非正数(不退化永久阻塞)
- test_file_lock_concurrent_threads_fresh_path    多线程同时首次 acquire 同一空锁文件: 全部成功、临界区串行、无 PermissionError、Windows 下锁文件非空
- test_file_lock_concurrent_processes_fresh_path  多进程同时首次 acquire 同一空锁文件: 全部成功返回、Windows 下锁文件非空
- test_file_lock_first_byte_write_failure_typed   首字节落盘失败不冒泡裸 OSError: 归为 typed StateError(lock_init_failed)
- test_register_token_edge_branches               register_token 缺省 sid/token 类型错误/同 sid 跨根 root_mismatch
- test_register_token_alias_conflict_preserves_alias 别名指向活跃会话时冲突不改写别名
- test_ensure_session_token_corruption_rebuild    登记表损坏/token 脱登记时重建换新并吊销旧 token
- test_token_errors_and_records_do_not_leak_credentials 错误与记录不泄漏 token 明文/紧凑形态
- test_create_job_rejects_control_chars           create_job 拒绝 NUL/CR/LF
- test_job_store_error_field_redacted             作业 error 字段落盘前脱敏
- test_read_json_non_utf8_and_io_errors           read_json 非 UTF-8 -> corrupt_json, OSError -> read_failed
- test_atomic_write_windows_protective_dacl       Windows 原子写保护性 DACL 仅当前用户 FA
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

SCRIPTS_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPTS_DIR))

import host_ids  # noqa: E402
import host_session  # noqa: E402
import host_state as hs  # noqa: E402


def _make_root(base: Path, name: str = "repo") -> Path:
    root = base / name
    (root / ".commands").mkdir(parents=True, exist_ok=True)
    return root


class TempDirCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix="host-state-test-")
        self.tmp = Path(self._tmp.name)
        self.addCleanup(self._tmp.cleanup)


class HelpersTest(TempDirCase):
    def test_default_data_dir_and_validation(self):
        self.assertEqual(hs.default_data_dir({"COMMANDS_HOST_DATA_DIR": "/custom/host"}), Path("/custom/host"))
        if sys.platform == "win32":
            self.assertEqual(hs.default_data_dir({"LOCALAPPDATA": r"C:\Users\x\AppData\Local"}), Path(r"C:\Users\x\AppData\Local") / "commands-host")
        else:
            self.assertEqual(hs.default_data_dir({"XDG_DATA_HOME": "/x/data"}), Path("/x/data") / "commands-host")
        for good in (1, 0.5, 7200):
            self.assertEqual(hs.require_positive_number(good, "n"), float(good))
        for bad in (0, -1, True, False, "1", None, float("inf"), float("nan")):
            with self.assertRaises(ValueError, msg=repr(bad)):
                hs.require_positive_number(bad, "n")
        with self.assertRaises(ValueError):
            hs.SessionStore(self.tmp / "d", idle_ttl=0)
        with self.assertRaises(ValueError):
            hs.SessionStore(self.tmp / "d", idle_ttl=True)

    def test_atomic_write_json_and_read(self):
        path = self.tmp / "nested" / "data.json"
        payload = {"k": "中文", "n": [1, 2, 3]}
        hs.atomic_write_json(path, payload)
        self.assertEqual(hs.read_json(path), payload)
        self.assertEqual([p.name for p in path.parent.glob("*.tmp")], [])
        self.assertEqual([p.name for p in path.parent.glob(".*.tmp")], [])
        # 覆盖已有文件
        hs.atomic_write_json(path, {"k": "v2"})
        self.assertEqual(hs.read_json(path), {"k": "v2"})
        # 编码失败: 原文件不动, 临时文件清理
        with self.assertRaises(hs.StateError) as ctx:
            hs.atomic_write_json(path, {"bad": object()})
        self.assertEqual(ctx.exception.code, "encode_failed")
        self.assertEqual(hs.read_json(path), {"k": "v2"})
        self.assertEqual([p for p in path.parent.iterdir() if p.name.endswith(".tmp")], [])
        # 缺失 / 损坏 / 非对象
        self.assertIsNone(hs.read_json(self.tmp / "missing.json"))
        bad = self.tmp / "bad.json"
        bad.write_text("{not json", encoding="utf-8")
        with self.assertRaises(hs.StateError) as ctx:
            hs.read_json(bad)
        self.assertEqual(ctx.exception.code, "corrupt_json")
        bad.write_text("[1, 2]", encoding="utf-8")
        with self.assertRaises(hs.StateError) as ctx:
            hs.read_json(bad)
        self.assertEqual(ctx.exception.code, "corrupt_json")

    def test_path_helpers(self):
        root = _make_root(self.tmp, "root")
        sub = root / "pkg" / "deep"
        sub.mkdir(parents=True)
        outside = _make_root(self.tmp, "other")
        self.assertTrue(hs.is_within_root(root, root))
        self.assertTrue(hs.is_within_root(root, sub))
        self.assertFalse(hs.is_within_root(root, outside))
        self.assertFalse(hs.is_within_root(root, root / ".." / "other"))
        if sys.platform == "win32":
            self.assertEqual(hs.root_key(r"C:\A\b"), hs.root_key(r"c:\a\B"))
            self.assertEqual(hs.root_key("C:/A/b"), hs.root_key(r"c:\a\b"))
        else:
            self.assertEqual(hs.root_key("/A/b"), "/A/b")
            self.assertNotEqual(hs.root_key("/A/b"), hs.root_key("/a/b"))


class SessionStoreTest(TempDirCase):
    def setUp(self):
        super().setUp()
        self.data_dir = self.tmp / "data"
        self.store = hs.SessionStore(self.data_dir)
        self.root = _make_root(self.tmp, "clone-a")

    def test_session_ensure_idempotent_and_persistent(self):
        rec1 = self.store.ensure_session(self.root, "conv-1", now=1000)
        token = rec1["token"]
        self.assertEqual(host_ids.validate_token(token), token)
        self.assertEqual(rec1["id"], "conv-1")
        self.assertEqual(rec1["root"], os.path.normpath(os.path.realpath(self.root)))
        self.assertEqual(rec1["created_at"], 1000.0)
        self.assertEqual(rec1["last_used_at"], 1000.0)
        self.assertIsNone(rec1["ended_at"])
        self.assertTrue((self.data_dir / "sessions" / "registry.json").is_file())
        # 重复 ensure 幂等: 同一 token, 只刷新 last_used_at
        rec2 = self.store.ensure_session(self.root, "conv-1", now=2000)
        self.assertEqual(rec2["token"], token)
        self.assertEqual(rec2["created_at"], 1000.0)
        self.assertEqual(rec2["last_used_at"], 2000.0)
        # 新实例(模拟 daemon 重启)仍读回同一 token
        rec3 = hs.SessionStore(self.data_dir).ensure_session(self.root, "conv-1", now=2500)
        self.assertEqual(rec3["token"], token)
        # resolve_token 校验并返回会话, 刷新 last_used_at
        rec4 = self.store.resolve_token(token, now=3000)
        self.assertEqual(rec4["id"], "conv-1")
        self.assertEqual(rec4["last_used_at"], 3000.0)
        fresh = hs.SessionStore(self.data_dir).resolve_token(token, now=3001, touch=False)
        self.assertEqual(fresh["last_used_at"], 3000.0)
        # 同根子目录放行, 跨根拒绝
        sub = self.root / "sub" / "dir"
        sub.mkdir(parents=True)
        self.assertTrue(self.store.session_allows_cwd(rec4, sub))
        self.assertTrue(self.store.session_allows_cwd(rec4, self.root))
        self.assertFalse(self.store.session_allows_cwd(rec4, self.tmp / "outside"))
        # 宽松输入 token(带空格/小写)仍能校验
        loose = "  " + token.lower().replace("-", " ") + " "
        self.assertEqual(self.store.resolve_token(loose, now=3010)["id"], "conv-1")

    def test_session_root_binding_and_validation(self):
        bad_root = self.tmp / "no-commands"
        bad_root.mkdir()
        with self.assertRaises(hs.StateError) as ctx:
            self.store.ensure_session(bad_root, "conv-1")
        self.assertEqual(ctx.exception.code, "bad_root")
        with self.assertRaises(hs.StateError) as ctx:
            self.store.ensure_session(self.tmp / "missing-dir", "conv-1")
        self.assertEqual(ctx.exception.code, "bad_root")
        with self.assertRaises(hs.StateError) as ctx:
            self.store.ensure_session(self.root, "  ")
        self.assertEqual(ctx.exception.code, "bad_session_id")
        for bad_sid in ("", "a\nb", "a\x00b", None, 123, "x" * 300):
            with self.assertRaises(hs.StateError, msg=repr(bad_sid)):
                self.store.ensure_session(self.root, bad_sid)
        token = self.store.ensure_session(self.root, "conv-1", now=100)["token"]
        other = _make_root(self.tmp, "clone-b")
        with self.assertRaises(hs.StateError) as ctx:
            self.store.ensure_session(other, "conv-1", now=200)
        self.assertEqual(ctx.exception.code, "root_mismatch")
        self.assertIn(str(self.root.resolve()), str(ctx.exception))
        # 拒绝跨根后原会话/token 不受影响, last_used 未被刷新
        rec = self.store.resolve_token(token, now=150, touch=False)
        self.assertEqual(rec["id"], "conv-1")
        self.assertEqual(rec["last_used_at"], 100.0)

    def test_session_token_merge_and_register(self):
        parent = self.store.ensure_session(self.root, "parent", now=100)
        token = parent["token"]
        # 同 clone token(同根) -> 并入父会话(别名), 不换 token、不新建 token
        merged = self.store.ensure_session(self.root, "child", clone_token=token, now=150)
        self.assertEqual(merged["token"], token)
        self.assertEqual(merged["id"], "parent")
        self.assertEqual(merged["last_used_at"], 150.0)
        self.assertEqual(self.store.ensure_session(self.root, "child", now=160)["token"], token)
        registry = json.loads((self.data_dir / "sessions" / "registry.json").read_text(encoding="utf-8"))
        self.assertEqual(len(registry["tokens"]), 1)
        self.assertEqual(registry["aliases"].get("child"), "parent")
        # 无效 clone token 被忽略, 新建会话
        other_sid = self.store.ensure_session(self.root, "bad-clone-token", clone_token="not-a-token", now=170)
        self.assertNotEqual(other_sid["token"], token)
        # 未登记的有效 clone token 直接登记为该会话 token
        fresh_token = host_ids.new_token()
        fresh = self.store.ensure_session(self.root, "fresh", clone_token=fresh_token, now=180)
        self.assertEqual(fresh["token"], fresh_token)
        self.assertEqual(self.store.resolve_token(fresh_token, now=181)["id"], "fresh")
        # register_token: 幂等 / 同根别名 / 跨根冲突 / 会话冲突 / 格式校验顺序
        reg_token = host_ids.new_token()
        r1 = self.store.register_token(reg_token, self.root, "explicit", now=200)
        self.assertEqual(r1["token"], reg_token)
        r2 = self.store.register_token(reg_token, self.root, "explicit", now=210)
        self.assertEqual(r2["token"], reg_token)
        self.assertEqual(r2["last_used_at"], 210.0)
        # 同根不同会话标识登记同一 token -> 并入已有会话
        r3 = self.store.register_token(reg_token, self.root, "explicit-alias", now=220)
        self.assertEqual(r3["id"], "explicit")
        self.assertEqual(self.store.resolve_token(reg_token, now=221)["id"], "explicit")
        other_root = _make_root(self.tmp, "clone-other")
        with self.assertRaises(hs.StateError) as ctx:
            self.store.register_token(reg_token, other_root, "explicit-2", now=230)
        self.assertEqual(ctx.exception.code, "token_conflict")
        with self.assertRaises(hs.StateError) as ctx:
            self.store.register_token(host_ids.new_token(), self.root, "explicit", now=240)
        self.assertEqual(ctx.exception.code, "session_conflict")
        with self.assertRaises(host_ids.IdentifierError) as ctx:
            self.store.register_token("dh-bad", self.root, "bad-token", now=250)
        self.assertEqual(ctx.exception.code, "format")
        good_token = host_ids.new_token()
        bad_check = good_token[:-1] + ("0" if good_token[-1] != "0" else "1")
        with self.assertRaises(host_ids.IdentifierError) as ctx:
            self.store.register_token(bad_check, self.root, "bad-check", now=251)
        self.assertEqual(ctx.exception.code, "checksum")
        # 属于其它根的 clone token 不跨根复用: 新建本根会话 + 新 token
        root2 = _make_root(self.tmp, "clone-c")
        b_sess = self.store.ensure_session(root2, "root2-session", now=300)
        b_token = b_sess["token"]
        c_sess = self.store.ensure_session(self.root, "root1-new", clone_token=b_token, now=310)
        self.assertNotEqual(c_sess["token"], b_token)
        self.assertEqual(self.store.resolve_token(b_token, now=311)["id"], "root2-session")
        self.assertEqual(self.store.resolve_token(c_sess["token"], now=311)["id"], "root1-new")

    def test_session_validation_order_and_lifecycle(self):
        token = self.store.ensure_session(self.root, "conv-1", now=100)["token"]
        with self.assertRaises(host_ids.IdentifierError) as ctx:
            self.store.resolve_token("garbage", now=101)
        self.assertEqual(ctx.exception.code, "format")
        # 改动校验位(仍合法字符): 必须是 checksum 而不是 unregistered
        compact = host_ids.token_key(token)
        wrong_check = compact[:-1] + ("0" if compact[-1] != "0" else "1")
        with self.assertRaises(host_ids.IdentifierError) as ctx:
            self.store.resolve_token(wrong_check, now=102)
        self.assertEqual(ctx.exception.code, "checksum")
        fresh_unregistered = host_ids.new_token()
        with self.assertRaises(host_ids.IdentifierError) as ctx:
            self.store.resolve_token(fresh_unregistered, now=103)
        self.assertEqual(ctx.exception.code, "unregistered")
        # end_session 吊销 token; 再次 ensure 新建不同 token
        self.assertTrue(self.store.end_session("conv-1", now=110))
        self.assertFalse(self.store.end_session("conv-1", now=111))
        with self.assertRaises(host_ids.IdentifierError) as ctx:
            self.store.resolve_token(token, now=112)
        self.assertEqual(ctx.exception.code, "unregistered")
        new_rec = self.store.ensure_session(self.root, "conv-1", now=120)
        self.assertNotEqual(new_rec["token"], token)
        self.assertEqual(new_rec["created_at"], 120.0)
        self.assertIsNone(new_rec["ended_at"])
        # 空闲 TTL: 默认 7 天; 独立 store 设短 TTL 验证过期
        short = hs.SessionStore(self.data_dir, idle_ttl=10)
        t2 = new_rec["token"]
        self.assertEqual(short.resolve_token(t2, now=125)["id"], "conv-1")
        self.assertEqual(short.resolve_token(t2, now=135)["id"], "conv-1", "刚 touch 过, 未超 TTL")
        with self.assertRaises(host_ids.IdentifierError) as ctx:
            short.resolve_token(t2, now=146)
        self.assertEqual(ctx.exception.code, "unregistered")
        self.assertEqual(short.list_sessions(now=146), [])
        all_sessions = short.list_sessions(now=146, include_ended=True)
        self.assertTrue(any(rec["end_reason"] == "idle_ttl" for rec in all_sessions))
        # ensure 过期会话 -> 新建 token, 旧 token 保持失效
        rec3 = short.ensure_session(self.root, "conv-1", now=146)
        self.assertNotEqual(rec3["token"], t2)
        self.assertEqual(short.resolve_token(rec3["token"], now=147)["id"], "conv-1")
        with self.assertRaises(host_ids.IdentifierError):
            short.resolve_token(t2, now=147)
        # cleanup_expired 返回新过期数量并落盘
        self.assertEqual(short.cleanup_expired(now=147 + 11), 1)
        self.assertEqual(short.cleanup_expired(now=147 + 12), 0)
        self.assertEqual(self.store.cleanup_expired(now=157), 0)

    def test_session_concurrent_ensure_threads(self):
        results = []
        errors = []
        barrier = threading.Barrier(8)

        def worker():
            try:
                store = hs.SessionStore(self.data_dir)
                barrier.wait(timeout=5)
                results.append(store.ensure_token(self.root, "thread-sess", now=500))
            except Exception as exc:  # noqa: BLE001
                errors.append(exc)

        threads = [threading.Thread(target=worker) for _ in range(8)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=15)
        self.assertEqual(errors, [])
        self.assertEqual(len(results), 8)
        self.assertEqual(len(set(results)), 1, results)
        registry = json.loads((self.data_dir / "sessions" / "registry.json").read_text(encoding="utf-8"))
        self.assertEqual(list(registry["sessions"]), ["thread-sess"])
        self.assertEqual(len(registry["tokens"]), 1)

    def test_session_concurrent_ensure_processes(self):
        root = _make_root(self.tmp, "clone-proc")
        code = (
            "import sys; sys.path.insert(0, sys.argv[1]); "
            "import host_session; print(host_session.ensure_token(sys.argv[2], sys.argv[3]), flush=True)"
        )
        env = dict(os.environ)
        env[hs.DATA_DIR_ENV] = str(self.data_dir)
        procs = [
            subprocess.Popen(
                [sys.executable, "-c", code, str(SCRIPTS_DIR), str(root), "proc-sess"],
                stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=env,
            )
            for _ in range(3)
        ]
        outputs = []
        try:
            for proc in procs:
                out, err = proc.communicate(timeout=40)
                self.assertEqual(proc.returncode, 0, f"stderr: {err}")
                outputs.append(out.strip())
        finally:
            for proc in procs:
                if proc.poll() is None:
                    proc.kill()
                    proc.wait(timeout=5)
        self.assertEqual(len(set(outputs)), 1, outputs)
        self.assertEqual(host_ids.validate_token(outputs[0]), outputs[0])
        registry = json.loads((self.data_dir / "sessions" / "registry.json").read_text(encoding="utf-8"))
        self.assertEqual(list(registry["sessions"]), ["proc-sess"])
        self.assertEqual(len(registry["tokens"]), 1)

    def test_register_token_edge_branches(self):
        # 省略 sid: 默认会话标识 token:<紧凑键>
        tok = host_ids.new_token()
        rec = self.store.register_token(tok, self.root, now=10)
        expected_sid = f"token:{host_ids.token_key(tok)}"
        self.assertEqual(rec["id"], expected_sid)
        self.assertEqual(self.store.resolve_token(tok, now=11)["id"], expected_sid)
        # token 非 str: bad_token 类型早退, 登记表不被改写
        before = self.store.registry_path.read_text(encoding="utf-8")
        for bad in (123, [tok], tok.encode("utf-8"), None, object()):
            with self.assertRaises(hs.StateError, msg=repr(bad)) as ctx:
                self.store.register_token(bad, self.root, "sid-x", now=12)
            self.assertEqual(ctx.exception.code, "bad_token")
        self.assertEqual(self.store.registry_path.read_text(encoding="utf-8"), before)
        # 同 sid 不同根登记另一 token -> session_conflict
        other_root = _make_root(self.tmp, "clone-other")
        with self.assertRaises(hs.StateError) as ctx:
            self.store.register_token(host_ids.new_token(), other_root, expected_sid, now=13)
        self.assertEqual(ctx.exception.code, "session_conflict")
        # 活跃会话记录存在且 token 相同、但 tokens 索引脱登记 -> root_mismatch 分支
        token_a = host_ids.new_token()
        rec_a = self.store.register_token(token_a, self.root, "sid-bound", now=20)
        registry = json.loads(self.store.registry_path.read_text(encoding="utf-8"))
        registry["tokens"].pop(host_ids.token_key(token_a), None)
        hs.atomic_write_json(self.store.registry_path, registry)
        with self.assertRaises(hs.StateError) as ctx:
            self.store.register_token(token_a, other_root, "sid-bound", now=21)
        self.assertEqual(ctx.exception.code, "root_mismatch")
        registry2 = json.loads(self.store.registry_path.read_text(encoding="utf-8"))
        self.assertEqual(registry2["sessions"]["sid-bound"]["root"], rec_a["root"])
        self.assertEqual(registry2["sessions"]["sid-bound"]["token"], token_a)
        self.assertNotIn(host_ids.token_key(token_a), registry2["tokens"])

    def test_register_token_alias_conflict_preserves_alias(self):
        token_a = host_ids.new_token()
        self.store.register_token(token_a, self.root, "parent", now=10)
        self.store.register_token(token_a, self.root, "child", now=11)  # alias child -> parent
        registry = json.loads(self.store.registry_path.read_text(encoding="utf-8"))
        self.assertEqual(registry["aliases"]["child"], "parent")
        token_b = host_ids.new_token()
        for sid in ("child", "parent"):
            with self.assertRaises(hs.StateError, msg=sid) as ctx:
                self.store.register_token(token_b, self.root, sid, now=20)
            self.assertEqual(ctx.exception.code, "session_conflict")
        registry = json.loads(self.store.registry_path.read_text(encoding="utf-8"))
        self.assertEqual(registry["aliases"]["child"], "parent")
        self.assertNotIn(host_ids.token_key(token_b), registry["tokens"])
        self.assertEqual(list(registry["tokens"].values()), ["parent"])
        with self.assertRaises(host_ids.IdentifierError) as ctx:
            self.store.resolve_token(token_b, now=21)
        self.assertEqual(ctx.exception.code, "unregistered")

    def test_ensure_session_token_corruption_rebuild(self):
        root = self.root
        old_token = self.store.ensure_session(root, "conv-a", now=10)["token"]
        self.store.ensure_session(root, "alias-sub", clone_token=old_token, now=11)
        registry = json.loads(self.store.registry_path.read_text(encoding="utf-8"))
        self.assertEqual(registry["aliases"]["alias-sub"], "conv-a")
        # 场景 1: 活跃记录 token 校验位损坏(登记表仍含旧 key)
        broken = host_ids.new_token()
        broken_bad = broken[:-1] + ("0" if broken[-1] != "0" else "1")
        registry["sessions"]["conv-a"]["token"] = broken_bad
        hs.atomic_write_json(self.store.registry_path, registry)
        new_rec = hs.SessionStore(self.data_dir).ensure_session(root, "conv-a", now=20)
        self.assertNotEqual(new_rec["token"], old_token)
        self.assertEqual(host_ids.validate_token(new_rec["token"]), new_rec["token"])
        reg = json.loads(self.store.registry_path.read_text(encoding="utf-8"))
        self.assertEqual(reg["sessions"]["conv-a"]["token"], new_rec["token"])
        self.assertEqual(reg["tokens"], {host_ids.token_key(new_rec["token"]): "conv-a"})
        self.assertEqual(reg["aliases"]["alias-sub"], "conv-a")
        with self.assertRaises(host_ids.IdentifierError):
            self.store.resolve_token(old_token, now=21)
        self.assertEqual(self.store.resolve_token(new_rec["token"], now=21)["id"], "conv-a")
        # 有效 token 不无谓轮换
        self.assertEqual(self.store.ensure_session(root, "alias-sub", now=22)["token"], new_rec["token"])
        # 场景 2: 记录 token 有效但 tokens 索引脱登记
        reg = json.loads(self.store.registry_path.read_text(encoding="utf-8"))
        reg["tokens"].pop(host_ids.token_key(new_rec["token"]), None)
        hs.atomic_write_json(self.store.registry_path, reg)
        rec2 = self.store.ensure_session(root, "conv-a", now=30)
        self.assertNotEqual(rec2["token"], new_rec["token"])
        reg = json.loads(self.store.registry_path.read_text(encoding="utf-8"))
        self.assertEqual(reg["sessions"]["conv-a"]["token"], rec2["token"])
        self.assertEqual(reg["tokens"], {host_ids.token_key(rec2["token"]): "conv-a"})
        self.assertEqual(reg["aliases"]["alias-sub"], "conv-a")
        with self.assertRaises(host_ids.IdentifierError) as ctx:
            self.store.resolve_token(new_rec["token"], now=31)
        self.assertEqual(ctx.exception.code, "unregistered")
        self.assertEqual(self.store.resolve_token(rec2["token"], now=31)["id"], "conv-a")

    def test_token_errors_and_records_do_not_leak_credentials(self):
        token = self.store.ensure_session(self.root, "conv-secret", now=10)["token"]
        compact = host_ids.token_key(token)
        self.store.end_session("conv-secret", now=11)
        for raw in (token, compact):
            with self.assertRaises(host_ids.IdentifierError) as ctx:
                self.store.resolve_token(raw, now=12)
            self.assertEqual(ctx.exception.code, "unregistered")
            msg = str(ctx.exception)
            self.assertNotIn(token, msg)
            self.assertNotIn(token.upper(), msg.upper())
            self.assertNotIn(compact, msg.upper())
        fresh = host_ids.new_token()
        with self.assertRaises(host_ids.IdentifierError) as ctx:
            self.store.resolve_token(fresh, now=13)
        self.assertNotIn(fresh, str(ctx.exception))
        self.assertNotIn(host_ids.token_key(fresh), str(ctx.exception).upper())
        for text in (f"x {token} y", f"x {compact} y", f"x {token.replace('-', ' ')} y", f"x dh-{compact} y"):
            red = hs.redact_credentials(text)
            self.assertNotIn(host_ids.token_key(token), red.upper(), text)
            self.assertIn("[token]", red)
        self.assertEqual(hs.redact_credentials("nothing here"), "nothing here")
        self.assertEqual(hs.redact_credentials(""), "")
        self.assertEqual(hs.redact_credentials(None), "")

    def test_file_lock_timeout_and_exception_release(self):
        lock_path = self.tmp / "locks" / "test.lock"
        lock = hs.FileLock(lock_path, timeout=1.0)
        # 上下文内异常退出后锁必须释放, 可再次获取
        with self.assertRaises(RuntimeError):
            with lock.locked():
                raise RuntimeError("boom")
        self.assertIsNone(lock._fd)
        with hs.FileLock(lock_path, timeout=1.0).locked():
            self.assertTrue(lock_path.is_file())
        # 子进程持锁不放: 主进程等待超时抛 StateError(lock_timeout)
        code = (
            "import sys, time; sys.path.insert(0, sys.argv[1]); import host_state; "
            "lock = host_state.FileLock(sys.argv[2], timeout=5); lock.acquire(); "
            "print('LOCKED', flush=True); time.sleep(4)"
        )
        proc = subprocess.Popen(
            [sys.executable, "-c", code, str(SCRIPTS_DIR), str(lock_path)],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
        )
        try:
            line = proc.stdout.readline().strip()
            self.assertEqual(line, "LOCKED", f"子进程未持锁: {proc.stderr.read() if line != 'LOCKED' else ''}")
            waiter = hs.FileLock(lock_path, timeout=0.3)
            t0 = time.monotonic()
            with self.assertRaises(hs.StateError) as ctx:
                waiter.acquire()
            elapsed = time.monotonic() - t0
            self.assertEqual(ctx.exception.code, "lock_timeout")
            self.assertGreaterEqual(elapsed, 0.2)
            self.assertLess(elapsed, 3.0)
            self.assertIsNone(waiter._fd)
        finally:
            if proc.poll() is None:
                proc.kill()
            proc.wait(timeout=5)
            for stream in (proc.stdout, proc.stderr):
                try:
                    stream.close()
                except Exception:  # noqa: BLE001
                    pass
        # 子进程退出后锁已释放, 可再次获取
        with hs.FileLock(lock_path, timeout=1.0).locked():
            pass

    def test_file_lock_rejects_invalid_timeout(self):
        lock_path = self.tmp / "locks" / "invalid-timeout.lock"
        bad_values = (
            True, False, 0, -1, -0.5, float("nan"), float("inf"), float("-inf"),
            None, "5", [], object(),
        )
        for bad in bad_values:
            with self.assertRaises(ValueError, msg=repr(bad)):
                hs.FileLock(lock_path, timeout=bad)
        # 合法有限正数: int/float 均可, 存为 float
        self.assertEqual(hs.FileLock(lock_path, timeout=1).timeout, 1.0)
        self.assertEqual(hs.FileLock(lock_path, timeout=0.5).timeout, 0.5)
        self.assertEqual(hs.FileLock(lock_path).timeout, float(hs._LOCK_TIMEOUT_SECONDS))

    def test_file_lock_concurrent_threads_fresh_path(self):
        lock_path = self.tmp / "locks" / "concurrent-thread.lock"
        errors: list[Exception] = []
        state = {"active": 0, "max_active": 0}
        state_lock = threading.Lock()
        barrier = threading.Barrier(8)

        def worker():
            try:
                lock = hs.FileLock(lock_path, timeout=5.0)
                barrier.wait(timeout=5)
                for _ in range(5):
                    lock.acquire()
                    try:
                        with state_lock:
                            state["active"] += 1
                            state["max_active"] = max(state["max_active"], state["active"])
                        time.sleep(0.002)
                        with state_lock:
                            state["active"] -= 1
                    finally:
                        lock.release()
            except Exception as exc:  # noqa: BLE001
                errors.append(exc)

        threads = [threading.Thread(target=worker) for _ in range(8)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=20)
        self.assertEqual(errors, [], f"并发持锁出现异常: {errors}")
        self.assertEqual(state["max_active"], 1, f"临界区未串行(并发持有者: {state})")
        if sys.platform == "win32":  # 只有 msvcrt 分支要落首字节; POSIX flock 不写文件, 保持 0 字节
            self.assertGreaterEqual(lock_path.stat().st_size, 1, "持锁成功后锁文件至少 1 字节")

    def test_file_lock_concurrent_processes_fresh_path(self):
        lock_path = self.tmp / "locks" / "concurrent-proc.lock"
        code = (
            "import sys, time; sys.path.insert(0, sys.argv[1]); import host_state; "
            "lock = host_state.FileLock(sys.argv[2], timeout=5); "
            "[(lock.acquire(), time.sleep(0.002), lock.release()) for _ in range(5)]; "
            "print('OK', flush=True)"
        )
        procs = [
            subprocess.Popen(
                [sys.executable, "-c", code, str(SCRIPTS_DIR), str(lock_path)],
                stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
            )
            for _ in range(3)
        ]
        outputs: list[str] = []
        try:
            for proc in procs:
                out, err = proc.communicate(timeout=40)
                self.assertEqual(proc.returncode, 0, f"子进程失败: {err}")
                outputs.append(out.strip())
        finally:
            for proc in procs:
                if proc.poll() is None:
                    proc.kill()
                    proc.wait(timeout=5)
        self.assertEqual(outputs, ["OK", "OK", "OK"], outputs)
        if sys.platform == "win32":  # 只有 msvcrt 分支要落首字节; POSIX flock 不写文件, 保持 0 字节
            self.assertGreaterEqual(lock_path.stat().st_size, 1, "持锁成功后锁文件至少 1 字节")

    def test_file_lock_first_byte_write_failure_typed(self):
        if sys.platform != "win32":
            self.skipTest("首字节落盘路径仅 Windows msvcrt 分支使用")
        lock_path = self.tmp / "locks" / "init-fail.lock"

        def _boom(fd, data):
            raise PermissionError(33, "另一个进程已锁定文件的一部分")

        lock = hs.FileLock(lock_path, timeout=2.0)
        with mock.patch.object(hs.os, "write", side_effect=_boom):
            with self.assertRaises(hs.StateError) as ctx:
                lock.acquire()
        self.assertEqual(ctx.exception.code, "lock_init_failed")
        self.assertIsNone(lock._fd)

    def test_host_session_ensure_token_adapter(self):
        root = _make_root(self.tmp, "clone-adapter")
        data_dir = self.tmp / "adapter-data"
        with mock.patch.dict(os.environ, {hs.DATA_DIR_ENV: str(data_dir)}):
            t1 = host_session.ensure_token(root, "conv-adapter", now=100)
            t2 = host_session.ensure_token(root, "conv-adapter", now=200)
            self.assertEqual(t1, t2)
            self.assertEqual(host_ids.validate_token(t1), t1)
            # clone 兜底 token 文件: 未登记有效 token -> 新会话直接登记该 token
            token_file = root / ".commands" / "host" / "session.token"
            token_file.parent.mkdir(parents=True, exist_ok=True)
            clone_tok = host_ids.new_token()
            token_file.write_text(clone_tok + "\n", encoding="utf-8")
            t3 = host_session.ensure_token(root, "conv-from-token", now=300)
            self.assertEqual(t3, clone_tok)
            # 损坏 token 文件被忽略: 同会话复用有效 token
            token_file.write_text("broken\n", encoding="utf-8")
            self.assertEqual(host_session.ensure_token(root, "conv-from-token", now=400), clone_tok)
            self.assertEqual(host_session.read_clone_token(root), None)
            # token 文件含非法 UTF-8: 按内容损坏忽略并新建
            token_file.write_bytes(b"\xff\xfe\x00broken")
            self.assertIsNone(host_session.read_clone_token(root))
            t_bin = host_session.ensure_token(root, "conv-binary-junk", now=520)
            self.assertEqual(host_ids.validate_token(t_bin), t_bin)
            self.assertNotEqual(t_bin, clone_tok)
            # 父/子会话同 clone token 合并: token 文件恢复有效, 已登记 token 的同根会话 -> 别名复用
            token_file.write_text(clone_tok, encoding="utf-8")
            t4 = host_session.ensure_token(root, "conv-subagent", now=500)
            self.assertEqual(t4, clone_tok)
            store = hs.SessionStore(data_dir)
            self.assertEqual(store.resolve_token(clone_tok, now=501)["id"], "conv-from-token")
        # 数据目录覆盖缺失时回落默认目录(只验证 host_session 走 default_data_dir 指针)
        with mock.patch.object(host_session, "default_data_dir", return_value=data_dir) as spy:
            self.assertEqual(host_session.ensure_token(root, "conv-default", now=600), host_session.ensure_token(root, "conv-default", now=601))
            self.assertTrue(spy.called)


class JobStoreTest(TempDirCase):
    def setUp(self):
        super().setUp()
        self.store = hs.JobStore(self.tmp / "data")
        self.root = _make_root(self.tmp, "clone-a")

    def _create(self, **overrides):
        kwargs = dict(
            session_id="conv-1",
            root=str(self.root),
            cwd=str(self.root),
            task="test.full",
            args=["--reason", "中文 参数"],
            now=100,
            timeout_seconds=60,
            job_max_seconds=7200,
        )
        kwargs.update(overrides)
        return self.store.create_job(**kwargs)

    def test_job_store_create_get_update(self):
        rec = self._create()
        jid = rec["id"]
        self.assertEqual(host_ids.validate_job_id(jid), jid)
        self.assertEqual(rec["status"], "queued")
        self.assertEqual(rec["args"], ["--reason", "中文 参数"])
        self.assertEqual(rec["timeout_seconds"], 60.0)
        self.assertEqual(rec["job_max_seconds"], 7200.0)
        self.assertIsNone(rec["started_at"])
        self.assertIsNone(rec["rc"])
        self.assertFalse(rec["timed_out"])
        path = self.store.dir / f"{host_ids.job_key(jid)}.json"
        self.assertTrue(path.is_file())
        self.assertEqual(list(self.store.dir.glob("*.tmp")), [])
        # 宽松形式(小写无连字符)读取同一记录
        self.assertEqual(self.store.get_job(jid.lower().replace("-", ""))["id"], jid)
        self.assertIsNone(self.store.get_job(host_ids.new_job_id()))
        with self.assertRaises(host_ids.IdentifierError):
            self.store.get_job("bad-id")
        with self.assertRaises(hs.StateError) as ctx:
            self.store.require_job(host_ids.new_job_id())
        self.assertEqual(ctx.exception.code, "job_not_found")
        # 原子更新
        updated = self.store.update_job(jid, status="running", started_at=150, pid=4321)
        self.assertEqual(updated["status"], "running")
        self.assertEqual(updated["started_at"], 150)
        self.assertEqual(self.store.require_job(jid)["pid"], 4321)
        with self.assertRaises(ValueError):
            self.store.update_job(jid, id="XXXX-XXXX")
        with self.assertRaises(ValueError):
            self.store.update_job(jid, version=9)
        # 入参校验
        with self.assertRaises(ValueError):
            self._create(args="not-a-list")
        with self.assertRaises(ValueError):
            self._create(args=[1, 2])
        with self.assertRaises(ValueError):
            self._create(task="")
        with self.assertRaises(ValueError):
            self._create(session_id=" ")
        with self.assertRaises(ValueError):
            self._create(timeout_seconds=0)
        with self.assertRaises(hs.StateError) as ctx:
            self._create(job_id=jid)
        self.assertEqual(ctx.exception.code, "job_exists")
        with self.assertRaises(host_ids.IdentifierError):
            self._create(job_id="not-valid")
        # 显式 job_id 合法可用
        explicit = self._create(job_id=host_ids.new_job_id(), now=200)
        self.assertEqual(self.store.require_job(explicit["id"])["id"], explicit["id"])
        # 列表按 created_at 排序, 忽略临时文件
        self._create(now=50)
        (self.store.dir / ".ignored.tmp").write_text("x", encoding="utf-8")
        jobs = self.store.list_jobs()
        self.assertEqual([j["created_at"] for j in jobs], sorted(j["created_at"] for j in jobs))
        self.assertTrue(all(not j["id"].startswith(".") for j in jobs))
        # 损坏记录检测: 非 JSON / 非 UTF-8 / OSError / id 不符
        bad_path = self.store.dir / f"{host_ids.job_key(host_ids.new_job_id())}.json"
        bad_path.write_text("{oops", encoding="utf-8")
        with self.assertRaises(hs.StateError) as ctx:
            self.store.list_jobs()
        self.assertEqual(ctx.exception.code, "corrupt_json")
        bad_path.write_bytes(b"\xff\xfe\x00not-utf8")
        with self.assertRaises(hs.StateError) as ctx:
            self.store.list_jobs()
        self.assertEqual(ctx.exception.code, "corrupt_json")
        bad_path.unlink()
        wrong_path = self.store.dir / f"{host_ids.job_key(host_ids.new_job_id())}.json"
        wrong_path.write_text(json.dumps({"id": host_ids.new_job_id()}), encoding="utf-8")
        with self.assertRaises(hs.StateError) as ctx:
            self.store.get_job(wrong_path.stem)
        self.assertEqual(ctx.exception.code, "corrupt_job")

    def test_job_store_mark_unfinished_interrupted(self):
        queued = self._create(now=1)
        running = self._create(now=2, job_id=host_ids.new_job_id())
        self.store.update_job(running["id"], status="running", started_at=50.0, pid=555)
        done = self._create(now=3, job_id=host_ids.new_job_id())
        self.store.update_job(done["id"], status="done", rc=0, started_at=10.0, finished_at=20.0, elapsed=10.0)
        failed = self._create(now=4, job_id=host_ids.new_job_id())
        self.store.update_job(failed["id"], status="failed", rc=2, finished_at=30.0, elapsed=5.0)
        cancelled = self._create(now=5, job_id=host_ids.new_job_id())
        self.store.update_job(cancelled["id"], status="cancelled", finished_at=40.0)
        timed_out = self._create(now=6, job_id=host_ids.new_job_id())
        self.store.update_job(timed_out["id"], status="timed_out", rc=1, timed_out=True, finished_at=60.0)
        affected = self.store.mark_unfinished_interrupted(now=100)
        self.assertEqual(affected, [queued["id"], running["id"]])
        q = self.store.require_job(queued["id"])
        self.assertEqual(q["status"], "interrupted")
        self.assertEqual(q["finished_at"], 100.0)
        self.assertIsNone(q["elapsed"])
        self.assertEqual(q["error"], "daemon_restart")
        r = self.store.require_job(running["id"])
        self.assertEqual(r["status"], "interrupted")
        self.assertEqual(r["elapsed"], 50.0)
        self.assertFalse(r["timed_out"])
        # 终态不受影响
        self.assertEqual(self.store.require_job(done["id"])["status"], "done")
        self.assertEqual(self.store.require_job(failed["id"])["status"], "failed")
        self.assertEqual(self.store.require_job(cancelled["id"])["status"], "cancelled")
        self.assertEqual(self.store.require_job(timed_out["id"])["status"], "timed_out")
        # 重复调用幂等(不重放, 不再改动)
        self.assertEqual(self.store.mark_unfinished_interrupted(now=200), [])
        self.assertEqual(self.store.require_job(queued["id"])["finished_at"], 100.0)

    def test_create_job_rejects_control_chars(self):
        base = dict(session_id="s", root=str(self.root), cwd=str(self.root), task="t", args=[], now=1)
        for field in ("session_id", "root", "cwd", "task"):
            for bad in ("bad\x00x", "bad\nx", "bad\rx"):
                kwargs = dict(base)
                kwargs[field] = bad
                with self.assertRaises(ValueError, msg=f"{field}={bad!r}"):
                    self.store.create_job(**kwargs)
        for bad_args in (["ok", "bad\x00arg"], ["ok", "bad\narg"], ["ok", "bad\rarg"]):
            with self.assertRaises(ValueError, msg=repr(bad_args)):
                self.store.create_job(**{**base, "args": bad_args})
        self.assertEqual(self.store.list_jobs(), [])

    def test_job_store_error_field_redacted(self):
        rec = self._create(now=10)
        token = host_ids.new_token()
        compact = host_ids.token_key(token)
        updated = self.store.update_job(rec["id"], error=f"runner failed token {token} compact {compact}")
        self.assertNotIn(token, updated["error"])
        self.assertNotIn(compact, updated["error"].upper())
        self.assertIn("[token]", updated["error"])
        on_disk = json.loads((self.store.dir / f"{host_ids.job_key(rec['id'])}.json").read_text(encoding="utf-8"))
        self.assertNotIn(token, on_disk["error"])
        self.assertNotIn(compact, on_disk["error"].upper())


class CorruptionAndAclTest(TempDirCase):
    def test_read_json_non_utf8_and_io_errors(self):
        bad = self.tmp / "nonutf8.json"
        bad.write_bytes(b"\xff\xfe\x00bad")
        with self.assertRaises(hs.StateError) as ctx:
            hs.read_json(bad)
        self.assertEqual(ctx.exception.code, "corrupt_json")
        with mock.patch.object(hs.Path, "read_text", side_effect=OSError("io boom")):
            with self.assertRaises(hs.StateError) as ctx:
                hs.read_json(self.tmp / "whatever.json")
            self.assertEqual(ctx.exception.code, "read_failed")
        root = _make_root(self.tmp, "clone-corrupt")
        store = hs.SessionStore(self.tmp / "bad-reg")
        store.dir.mkdir(parents=True, exist_ok=True)
        store.registry_path.write_bytes(b"\xff\xfe{}")
        with self.assertRaises(hs.StateError) as ctx:
            store.ensure_session(root, "s", now=1)
        self.assertEqual(ctx.exception.code, "corrupt_json")
        with mock.patch.object(hs.Path, "read_text", side_effect=OSError("io boom")):
            with self.assertRaises(hs.StateError) as ctx:
                store.ensure_session(root, "s", now=1)
            self.assertEqual(ctx.exception.code, "read_failed")

    @unittest.skipUnless(sys.platform == "win32", "Windows 保护性 DACL 专属")
    def test_atomic_write_windows_protective_dacl(self):
        import ctypes
        from ctypes import wintypes

        import host_protocol

        target = self.tmp / "secure" / "registry.json"
        hs.atomic_write_json(target, {"a": 1})
        advapi32 = ctypes.WinDLL("advapi32", use_last_error=True)
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.LocalFree.argtypes = [ctypes.c_void_p]
        kernel32.LocalFree.restype = ctypes.c_void_p
        get_named = advapi32.GetNamedSecurityInfoW
        get_named.argtypes = [
            wintypes.LPCWSTR, ctypes.c_int, wintypes.DWORD, ctypes.c_void_p,
            ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p), ctypes.c_void_p,
            ctypes.POINTER(ctypes.c_void_p),
        ]
        get_named.restype = wintypes.DWORD
        p_sd = ctypes.c_void_p()
        p_dacl = ctypes.c_void_p()
        res = get_named(str(target), 1, 0x4, None, None, ctypes.byref(p_dacl), None, ctypes.byref(p_sd))
        self.assertEqual(res, 0)
        try:
            ctrl = wintypes.WORD()
            rev = wintypes.DWORD()
            advapi32.GetSecurityDescriptorControl.argtypes = [
                ctypes.c_void_p, ctypes.POINTER(wintypes.WORD), ctypes.POINTER(wintypes.DWORD),
            ]
            advapi32.GetSecurityDescriptorControl.restype = wintypes.BOOL
            self.assertTrue(advapi32.GetSecurityDescriptorControl(p_sd, ctypes.byref(ctrl), ctypes.byref(rev)))
            self.assertTrue(ctrl.value & 0x1000, "DACL 应为保护性(禁继承)")

            class _AclSize(ctypes.Structure):
                _fields_ = [
                    ("AceCount", wintypes.DWORD),
                    ("AclBytesInUse", wintypes.DWORD),
                    ("AclBytesFree", wintypes.DWORD),
                ]

            advapi32.GetAclInformation.argtypes = [ctypes.c_void_p, ctypes.c_void_p, wintypes.DWORD, wintypes.DWORD]
            advapi32.GetAclInformation.restype = wintypes.BOOL
            size_info = _AclSize()
            self.assertTrue(advapi32.GetAclInformation(p_dacl, ctypes.byref(size_info), ctypes.sizeof(size_info), 2))
            self.assertEqual(size_info.AceCount, 1)
            advapi32.GetAce.argtypes = [ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(ctypes.c_void_p)]
            advapi32.GetAce.restype = wintypes.BOOL
            p_ace = ctypes.c_void_p()
            self.assertTrue(advapi32.GetAce(p_dacl, 0, ctypes.byref(p_ace)))
            ace_type = ctypes.c_ubyte.from_address(p_ace.value).value
            self.assertEqual(ace_type, 0)  # ACCESS_ALLOWED_ACE_TYPE
            mask = ctypes.c_uint32.from_address(p_ace.value + 4).value
            self.assertEqual(mask & 0x1F01FF, 0x1F01FF)  # FA: 完全访问
            p_sid_str = wintypes.LPWSTR()
            advapi32.ConvertSidToStringSidW.argtypes = [ctypes.c_void_p, ctypes.POINTER(wintypes.LPWSTR)]
            advapi32.ConvertSidToStringSidW.restype = wintypes.BOOL
            self.assertTrue(advapi32.ConvertSidToStringSidW(p_ace.value + 8, ctypes.byref(p_sid_str)))
            try:
                self.assertEqual(p_sid_str.value, host_protocol.current_user_sid())
            finally:
                kernel32.LocalFree(p_sid_str)
        finally:
            kernel32.LocalFree(p_sd)
        # 覆盖写入后仍保持保护性 DACL
        hs.atomic_write_json(target, {"a": 2})
        self.assertEqual(hs.read_json(target), {"a": 2})
        self.assertEqual([p.name for p in target.parent.glob("*.tmp")], [])


if __name__ == "__main__":
    unittest.main()