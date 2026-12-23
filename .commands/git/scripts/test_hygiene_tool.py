"""hygiene-tool 守阵与负向验收 (计划 26-12-23-2004 机械守卫与负向验收)。

每项负向断言: [WARN] + 不写 alternates + clone 完整独立可用 (git status / fsck / log);
全部在 TemporaryDirectory 夹具内运行, 不碰真实仓库 / 不联网 / 不 taskkill。

## 测试计划
- HygienePositiveTest  默认执行清理/alternates/硬链/state_file, 24h 节流 no-op, dry-run, 损坏重算, 冒烟探针, CLI --upgrade 绕过节流
- HygieneNegativeTest  禁删标记/身份守卫逐项/backup 重合/跨卷/树外/非 clone/state 锁冲突与 OSError/活跃进程/回算不等不推进档位/缓存哈希不符、可写与只读冲突
"""
from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import os
import stat
import sys
import tempfile
import unittest
import uuid
from pathlib import Path
from unittest import mock

_SCRIPTS = Path(__file__).parent
sys.path.insert(0, str(_SCRIPTS))
import test_bank_common as fx  # noqa: E402

_SPEC = importlib.util.spec_from_file_location("autobq_hygiene_test", _SCRIPTS / "hygiene_tool.py")
hygiene = importlib.util.module_from_spec(_SPEC)
sys.modules[_SPEC.name] = hygiene
_SPEC.loader.exec_module(hygiene)
common = hygiene.common
NO_PROCS = lambda: ()


class _Base(unittest.TestCase):
    def setUp(self):
        self._td = tempfile.TemporaryDirectory(prefix="autobq-hygiene-")
        self.root = Path(self._td.name)
        self.origin = fx.make_origin(self.root)
        self.work = self.root / "work" / "tool"
        self.work.mkdir(parents=True, exist_ok=True)
        self.clone = fx.make_clone(self.work, self.origin)
        self.shared = self.root / "work" / common.SHARED_DIR_NAME
        self.bank = fx.make_bank(self.shared, self.origin)
        self.alternates = self.clone / ".git" / "objects" / "info" / "alternates"
        self.state_file = common.state_path_for(self.clone / ".git")
        (self.clone / "__pycache__").mkdir(exist_ok=True)
        (self.clone / "__pycache__" / "a.pyc.123").write_bytes(b"orphan")
        (self.clone / ".tools").mkdir(exist_ok=True)
        (self.clone / ".tools" / "vnu.jar").write_bytes(b"vnu-v1")
        (self.clone / "config.yml").write_text("k: v\n", encoding="utf-8")
        (self.clone / ".test-reports").mkdir(exist_ok=True)
        (self.clone / ".test-reports" / "last.json").write_text("{}", encoding="utf-8")

    def tearDown(self):
        self._td.cleanup()

    def run_h(self, **kwargs):
        kwargs.setdefault("active_process_check", NO_PROCS)
        kwargs.setdefault("lock_timeout", 0.05)
        try:
            self._alerts_before = common.safe_alerts_count(json.loads(self.state_file.read_text(encoding="utf-8")))
        except (OSError, ValueError, AttributeError):
            self._alerts_before = 0
        out: list[str] = []
        res = hygiene.run_hygiene(self.clone, warn=out.append, **kwargs)
        return res, out

    def assert_negative(self, res, out, state_unchanged=False):
        self.assertTrue(any(w.startswith("[WARN]") for w in out), out)
        self.assertTrue(res.warnings)
        self.assertFalse(self.alternates.exists(), "负向场景不得写 alternates")
        self.assertTrue(self.clone.is_dir())
        status = fx.git(self.clone, "status", "--porcelain")
        self.assertTrue(all(line.startswith("??") for line in status.splitlines()), status)
        self.assertTrue(self.clone.joinpath("config.yml").is_file())
        self.assertTrue(self.clone.joinpath(".test-reports", "last.json").is_file())
        self.assertEqual(fx.git(self.clone, "rev-parse", "--is-inside-work-tree"), "true")
        self.assertEqual(fx.git(self.clone, "fsck", "--connectivity-only"), "")
        self.assertEqual(fx.git(self.clone, "log", "-1", "--oneline"), fx.git(self.origin, "log", "-1", "--oneline"))
        if state_unchanged:
            self.assertFalse(self.state_file.exists())
        elif self.state_file.exists():
            state = json.loads(self.state_file.read_text(encoding="utf-8"))
            self.assertEqual(state["alerts.count"], getattr(self, "_alerts_before", 0) + len(res.warnings))


class HygienePositiveTest(_Base):
    def test_default_run_cleans_writes_relative_alternates_and_hardlinks(self):
        res, out = self.run_h()
        self.assertTrue(res.ok, out)
        self.assertIsNotNone(res.bank)
        self.assertFalse((self.clone / "__pycache__").exists())
        self.assertTrue(self.alternates.is_file())
        rel = self.alternates.read_text(encoding="utf-8").strip()
        self.assertFalse(os.path.isabs(rel))
        self.assertTrue(common.verify_alternates_roundtrip(self.clone / ".git" / "objects", self.bank / "objects", rel))
        cached = self.shared / common.TOOL_CACHE_NAME / ".tools" / "vnu.jar"
        self.assertTrue(cached.is_file())
        self.assertEqual(os.stat(self.clone / ".tools" / "vnu.jar").st_ino, os.stat(cached).st_ino)
        self.assertTrue(self.clone.joinpath("config.yml").is_file())
        self.assertTrue(self.clone.joinpath(".test-reports", "last.json").is_file())
        state = json.loads(self.state_file.read_text(encoding="utf-8"))
        for key in common.STATE_REQUIRED_KEYS:
            self.assertIn(key, state)
        self.assertTrue(state["alternates.onboarded"])
        self.assertTrue(state["light.last_run"])
        self.assertEqual(state["alerts.count"], 0)
        # 正向并入后 clone 仍完整可用 (只新增未跟踪工具/配置, 无跟踪文件被改动)
        status = fx.git(self.clone, "status", "--porcelain")
        self.assertTrue(all(line.startswith("??") for line in status.splitlines()), status)
        self.assertEqual(fx.git(self.clone, "fsck", "--connectivity-only"), "")
        self.assertEqual(fx.git(self.clone, "log", "-1", "--oneline"),
                         fx.git(self.origin, "log", "-1", "--oneline"))
        self.assertEqual(fx.git(self.clone, "rev-parse", "--is-inside-work-tree"), "true")

    def test_repeat_run_within_24h_is_noop(self):
        self.run_h()
        before_state = self.state_file.read_bytes()
        before_alt = self.alternates.read_bytes()
        (self.clone / "__pycache__").mkdir(exist_ok=True)
        (self.clone / "__pycache__" / "b.pyc").write_bytes(b"new")
        res, _ = self.run_h()
        self.assertTrue(res.light_throttled)
        self.assertEqual(self.state_file.read_bytes(), before_state)
        self.assertEqual(self.alternates.read_bytes(), before_alt)
        self.assertTrue((self.clone / "__pycache__" / "b.pyc").is_file())
        # verbose 节流提示不进 warnings / alerts.count, 不重写 state_file
        res_v, out_v = self.run_h(verbose=True)
        self.assertTrue(res_v.light_throttled)
        self.assertEqual(res_v.warnings, [])
        self.assertFalse(res_v.state_written)
        self.assertTrue(any("命中节流" in w for w in out_v))
        self.assertEqual(self.state_file.read_bytes(), before_state)

    def test_dry_run_writes_nothing(self):
        res, _ = self.run_h(dry_run=True)
        self.assertTrue(res.dry_run)
        self.assertEqual(res.cleanup.removed_dirs, ["__pycache__"])
        self.assertTrue((self.clone / "__pycache__" / "a.pyc.123").is_file())
        self.assertFalse(self.alternates.exists())
        self.assertFalse(self.state_file.exists())
        self.assertFalse((self.shared / common.TOOL_CACHE_NAME / ".tools" / "vnu.jar").exists())

    def test_corrupt_state_recomputed_idempotently(self):
        self.state_file.write_text("{corrupt", encoding="utf-8")
        res, _ = self.run_h()
        self.assertTrue(res.ok)
        state = json.loads(self.state_file.read_text(encoding="utf-8"))
        for key in common.STATE_REQUIRED_KEYS:
            self.assertIn(key, state)
        self.assertTrue(self.alternates.is_file())

    def test_corrupt_alerts_count_value_recomputed_without_crash(self):
        self.state_file.write_text('{"alerts.count": "not-a-number"}', encoding="utf-8")
        res, out = self.run_h()
        self.assertTrue(res.ok, out)
        state = json.loads(self.state_file.read_text(encoding="utf-8"))
        self.assertIsInstance(state["alerts.count"], int)
        self.assertEqual(state["alerts.count"], len(res.warnings))
        self.assertTrue(self.alternates.is_file())

    def test_state_loaded_inside_lock(self):
        real_load = common.load_state
        lock_path = common.state_path_for(self.clone / ".git").with_suffix(".json.lock")

        def checking_load(path):
            probe = common.FileLock(lock_path, timeout=0.0)
            try:
                with self.assertRaises(common.LockError):
                    probe.acquire()
            finally:
                with contextlib.suppress(RuntimeError):
                    probe.release()
            return real_load(path)

        with mock.patch.object(hygiene.common, "load_state", side_effect=checking_load):
            res, out = self.run_h()
        self.assertTrue(res.ok, out)
        self.assertTrue(self.alternates.is_file())

    def test_upgrade_when_throttled_refreshes_cache_without_advancing_state(self):
        self.run_h()
        before_state = self.state_file.read_bytes()
        vnu = self.clone / ".tools" / "vnu.jar"
        os.chmod(vnu, vnu.stat().st_mode | stat.S_IWUSR)
        vnu.unlink()
        vnu.write_bytes(b"vnu-v2")
        res, out = self.run_h(upgrade=True)
        self.assertTrue(res.ok, out)
        self.assertTrue(res.light_throttled)
        self.assertIn(".tools/vnu.jar", res.tools.promoted)
        self.assertEqual((self.shared / common.TOOL_CACHE_NAME / ".tools" / "vnu.jar").read_bytes(), b"vnu-v2")
        self.assertEqual(self.state_file.read_bytes(), before_state)
        self.assertFalse(res.state_written)

    def test_cli_main_passes_upgrade_and_bypasses_throttle(self):
        self.run_h()
        before_state = self.state_file.read_bytes()
        vnu = self.clone / ".tools" / "vnu.jar"
        os.chmod(vnu, vnu.stat().st_mode | stat.S_IWUSR)
        vnu.unlink()
        vnu.write_bytes(b"vnu-v2")
        real_run = hygiene.run_hygiene
        seen: list[bool | None] = []

        def recording_run(*args, **kwargs):
            seen.append(kwargs.get("upgrade"))
            return real_run(*args, **kwargs)

        out, err = io.StringIO(), io.StringIO()
        with mock.patch.object(hygiene, "run_hygiene", side_effect=recording_run), \
             mock.patch.object(hygiene.common, "active_test_processes", NO_PROCS), \
             contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = hygiene.main(["--root", str(self.clone), "--upgrade", "-v"])
        self.assertEqual(code, 0, out.getvalue() + err.getvalue())
        self.assertEqual(seen, [True])
        self.assertEqual((self.shared / common.TOOL_CACHE_NAME / ".tools" / "vnu.jar").read_bytes(), b"vnu-v2")
        self.assertEqual(self.state_file.read_bytes(), before_state)

    def test_cli_dry_run_and_default_root_write_nothing(self):
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.object(hygiene.common, "active_test_processes", NO_PROCS), \
             contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = hygiene.main(["--root", str(self.clone), "--dry-run"])
        self.assertEqual(code, 0, out.getvalue() + err.getvalue())
        self.assertFalse(self.alternates.exists())
        self.assertFalse(self.state_file.exists())
        self.assertFalse((self.shared / common.TOOL_CACHE_NAME / ".tools" / "vnu.jar").exists())
        with contextlib.chdir(self.clone), \
             mock.patch.object(hygiene.common, "active_test_processes", NO_PROCS), \
             contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code2 = hygiene.main(["--dry-run", "-v"])
        self.assertEqual(code2, 0, out.getvalue() + err.getvalue())
        self.assertFalse(self.alternates.exists())
        self.assertFalse(self.state_file.exists())

    def test_help_and_safety(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            with self.assertRaises(SystemExit) as cm:
                hygiene.main(["--help"])
            self.assertEqual(cm.exception.code, 0)
        with contextlib.redirect_stdout(out):
            code = hygiene.main(["--safety"])
        self.assertEqual(code, 0)
        self.assertIn("action-without-args", out.getvalue())


class HygieneNegativeTest(_Base):
    def test_missing_do_not_delete(self):
        (self.shared / common.DO_NOT_DELETE_NAME).unlink()
        res, out = self.run_h()
        self.assert_negative(res, out)

    def test_tampered_do_not_delete_marker(self):
        (self.shared / common.DO_NOT_DELETE_NAME).write_text("plain note\n", encoding="utf-8")
        res, out = self.run_h()
        self.assert_negative(res, out)

    def test_tampered_bank_id_gc_prune_and_origin(self):
        for key, bad in (
            ("autobq.bankId", "not-a-uuid"),
            ("gc.pruneExpire", "7.days"),
            ("remote.origin.url", "https://gitee.com/other/auto-qb.git"),
            ("autobq.bank", "false"),
        ):
            with self.subTest(key=key):
                fx.config_bank(self.bank, key, bad)
                res, out = self.run_h()
                self.assert_negative(res, out)
                good = {
                    "autobq.bankId": str(uuid.uuid4()),
                    "gc.pruneExpire": "never",
                    "remote.origin.url": common.GITEE_MAIN_URL,
                    "autobq.bank": "true",
                }[key]
                fx.config_bank(self.bank, key, good)

    def test_backup_bank_path_overlap(self):
        fx.git(self.clone, "config", "--local", "backup.bankPath", str(self.bank))
        res, out = self.run_h()
        self.assert_negative(res, out)

    def test_cross_volume_bank_rejected(self):
        real_discover = common.discover_bank
        fake_vol = lambda p: "VOL-B" if common.BANK_REPO_NAME in str(p) else "VOL-A"
        with mock.patch.object(hygiene.common, "discover_bank",
                               side_effect=lambda c, backup_bank_path=None: real_discover(
                                   c, backup_bank_path=backup_bank_path, volume_of=fake_vol)):
            res, out = self.run_h()
        self.assert_negative(res, out)

    def test_outside_tree_clone_works_independently(self):
        outside = fx.make_clone(self.root / "outside", self.origin, "clone")
        out: list[str] = []
        res = hygiene.run_hygiene(outside, active_process_check=NO_PROCS, warn=out.append)
        self.assertTrue(res.ok)
        self.assertTrue(any("[WARN]" in w for w in out))
        self.assertIsNone(res.bank)
        self.assertFalse((outside / ".git" / "objects" / "info" / "alternates").exists())
        self.assertEqual(fx.git(outside, "status", "--porcelain"), "")
        self.assertEqual(fx.git(outside, "fsck", "--connectivity-only"), "")

    def test_non_clone_root_stops_without_state(self):
        plain = self.root / "plain"
        plain.mkdir()
        out: list[str] = []
        res = hygiene.run_hygiene(plain, warn=out.append)
        self.assertFalse(res.ok)
        self.assertTrue(any("[STOP]" in w for w in out))
        self.assertFalse(common.state_path_for(plain / ".git").exists())
        main_out, main_err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(main_out), contextlib.redirect_stderr(main_err):
            code = hygiene.main(["--root", str(plain)])
        self.assertEqual(code, 1)
        self.assertIn("[STOP]", main_out.getvalue())
        with mock.patch.object(hygiene.common, "run_git", return_value=""):
            out2, err2 = io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(out2), contextlib.redirect_stderr(err2):
                code2 = hygiene.main([])
        self.assertEqual(code2, 1)
        self.assertIn("[STOP]", out2.getvalue())

    def test_state_file_lock_conflict_does_not_advance(self):
        lock = common.state_lock_for(self.clone / ".git", timeout=0.05)
        lock.acquire()
        try:
            res, out = self.run_h()
        finally:
            lock.release()
        self.assertTrue(res.state_lock_conflict)
        self.assert_negative(res, out, state_unchanged=True)
        self.assertTrue((self.clone / "__pycache__" / "a.pyc.123").is_file())

    def test_state_file_lock_oserror_does_not_advance(self):
        fake_lock = mock.Mock()
        fake_lock.acquire.side_effect = OSError("lock dir not writable")
        with mock.patch.object(hygiene.common, "state_lock_for", return_value=fake_lock):
            res, out = self.run_h()
        self.assertTrue(res.state_lock_conflict)
        self.assert_negative(res, out, state_unchanged=True)
        self.assertTrue((self.clone / "__pycache__" / "a.pyc.123").is_file())

    def test_active_test_process_skips_cleanup_and_alternates(self):
        res, out = self.run_h(active_process_check=lambda: ("pytest",))
        self.assert_negative(res, out)
        self.assertTrue(res.state_written)
        self.assertTrue(self.state_file.is_file())
        state = json.loads(self.state_file.read_text(encoding="utf-8"))
        self.assertEqual(state["alerts.count"], 1)
        self.assertEqual(state["light.last_run"], "")
        self.assertTrue((self.clone / "__pycache__" / "a.pyc.123").is_file())

    def test_alternates_roundtrip_mismatch_refuses_write(self):
        with mock.patch.object(hygiene.common, "write_alternates",
                               return_value=(False, "[WARN] alternates 回算不等: ../bad")):
            res, out = self.run_h()
        self.assert_negative(res, out)
        state = json.loads(self.state_file.read_text(encoding="utf-8"))
        self.assertFalse(state["alternates.onboarded"])
        self.assertEqual(state["light.last_run"], "")  # alternates 失败不推进 light 档

    def test_writable_cache_refuses_link_and_alternates(self):
        cache = self.shared / common.TOOL_CACHE_NAME
        (cache / ".tools").mkdir(parents=True, exist_ok=True)
        cached = cache / ".tools" / "vnu.jar"
        cached.write_bytes(b"vnu-v1")
        res, out = self.run_h()
        self.assert_negative(res, out, state_unchanged=True)
        self.assertFalse(any("首次提升" in w for w in out))
        self.assertTrue(any("非只读" in w for w in out))
        self.assertTrue(cached.stat().st_mode & stat.S_IWUSR)

    def test_tool_cache_hash_mismatch_refuses_link_and_alternates(self):
        cache = self.shared / common.TOOL_CACHE_NAME
        (cache / ".tools").mkdir(parents=True, exist_ok=True)
        (cache / ".tools" / "vnu.jar").write_bytes(b"vnu-CACHE-DIFFERENT")
        os.chmod(cache / ".tools" / "vnu.jar", stat.S_IREAD)
        res, out = self.run_h()
        self.assert_negative(res, out, state_unchanged=True)
        self.assertEqual((cache / ".tools" / "vnu.jar").read_bytes(), b"vnu-CACHE-DIFFERENT")
        self.assertEqual((self.clone / ".tools" / "vnu.jar").read_bytes(), b"vnu-v1")

    def test_tool_cache_read_only_conflict_does_not_advance(self):
        with mock.patch.object(common, "_set_readonly", side_effect=OSError("read-only cache")):
            res, out = self.run_h()
        self.assert_negative(res, out, state_unchanged=True)


if __name__ == "__main__":
    unittest.main(verbosity=2)
