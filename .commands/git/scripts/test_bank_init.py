"""bank-init 守阵: 建库/身份落盘/幂等零副作用/--help/--safety/禁 prune (纯临时夹具)。

## 测试计划
- test_help_and_safety_do_not_touch_git / test_help_and_safety(冒烟探针不执行真动作)
- test_init_creates_bank_and_identity_without_prune  建库与身份落盘, 零 prune/repack/maintenance
- test_repeat_init_is_zero_side_effect               重复执行零副作用
- test_rejects_wrong_root_name_and_clone_inside_tree / test_rejects_backup_bank_overlap / test_rejects_backup_bank_overlap_via_tilde_and_symlink (F11) / test_rejects_backup_bank_overlap_via_tilde_before_creation (F4) / test_existing_bank_with_independent_backup_alias_is_noop (F11) / test_existing_bank_failing_guard_is_not_overwritten / test_rejects_git_worktree_neutral_root / test_existing_bank_missing_tool_cache_or_bad_doc_is_not_overwritten
- test_main_creates_bank_and_returns_zero / test_failure_branches_stop_without_half_baked_bank
- test_doc_text_contains_expected_template_marker_and_no_banned_symbols
"""
from __future__ import annotations

import contextlib
import importlib.util
import io
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

_SCRIPTS = Path(__file__).parent
sys.path.insert(0, str(_SCRIPTS))
import test_bank_common as fx  # noqa: E402

_SPEC = importlib.util.spec_from_file_location("autobq_bank_init_test", _SCRIPTS / "bank_init.py")
bank_init = importlib.util.module_from_spec(_SPEC)
sys.modules[_SPEC.name] = bank_init
_SPEC.loader.exec_module(bank_init)
common = bank_init.common


def _capture_main(argv):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = bank_init.main(argv)
    return code, out.getvalue(), err.getvalue()


class BankInitTest(unittest.TestCase):
    def setUp(self):
        self._td = tempfile.TemporaryDirectory(prefix="autobq-init-")
        self.root = Path(self._td.name)
        self.origin = fx.make_origin(self.root)
        self.work = self.root / "work" / "tool"
        self.work.mkdir(parents=True, exist_ok=True)
        self.clone = fx.make_clone(self.work, self.origin)
        self.shared = self.root / "work" / common.SHARED_DIR_NAME

    def tearDown(self):
        self._td.cleanup()

    def test_help_and_safety_do_not_touch_git(self):
        with mock.patch.object(bank_init, "init_bank", side_effect=AssertionError("must not run")):
            with self.assertRaises(SystemExit) as cm:
                _capture_main(["--help"])
            self.assertEqual(cm.exception.code, 0)
            code, out, _ = _capture_main(["--safety"])
            self.assertEqual(code, 0)
            self.assertIn("read-only-default", out)
            with contextlib.redirect_stderr(io.StringIO()):
                with self.assertRaises(SystemExit) as cm2:
                    _capture_main([])
                self.assertEqual(cm2.exception.code, 2)
        self.assertFalse(self.shared.exists())

    def test_init_creates_bank_and_identity_without_prune(self):
        calls: list[tuple] = []
        real_git = common.run_git

        def recording_git(*args, **kwargs):
            calls.append(args)
            return real_git(*args, **kwargs)

        res = bank_init.init_bank(self.shared, source_url=str(self.origin), git_runner=recording_git)
        self.assertTrue(res.ok, res.warnings)
        self.assertFalse(res.no_op)
        bank = self.shared / common.BANK_REPO_NAME
        self.assertTrue(bank.is_dir())
        self.assertTrue((self.shared / common.TOOL_CACHE_NAME).is_dir())
        self.assertTrue(common.is_do_not_delete_ok(self.shared / common.DO_NOT_DELETE_NAME))
        self.assertEqual(common.git_config_get(bank, "gc.pruneExpire"), "never")
        self.assertEqual(common.git_config_get(bank, "autobq.bank"), "true")
        self.assertEqual(common.git_config_get(bank, "remote.origin.url"), common.GITEE_MAIN_URL)
        bank_id = common.git_config_get(bank, "autobq.bankId")
        self.assertTrue(common.is_valid_uuid(bank_id))
        self.assertIsNotNone(common.discover_bank(self.clone).bank)
        # 不执行任何 prune / repack -ad / maintenance
        for args in calls:
            self.assertNotIn("prune", args)
            self.assertNotIn("repack", args)
            self.assertNotIn("maintenance", args)
            self.assertNotIn("-ad", args)

    def test_repeat_init_is_zero_side_effect(self):
        first = bank_init.init_bank(self.shared, source_url=str(self.origin))
        self.assertTrue(first.ok)
        bank = self.shared / common.BANK_REPO_NAME
        bank_id = common.git_config_get(bank, "autobq.bankId")
        doc = self.shared / common.DO_NOT_DELETE_NAME
        doc_mtime = doc.stat().st_mtime_ns
        real_git = bank_init.common.run_git

        def only_reads(*args, **kwargs):
            self.assertNotIn("clone", args)
            if "config" in args:
                self.assertIn("--get", args)
            return real_git(*args, **kwargs)

        with mock.patch.object(bank_init.common, "run_git", side_effect=only_reads):
            second = bank_init.init_bank(self.shared, source_url=str(self.origin))
        self.assertTrue(second.ok)
        self.assertTrue(second.no_op)
        self.assertEqual(common.git_config_get(bank, "autobq.bankId"), bank_id)
        self.assertEqual(doc.stat().st_mtime_ns, doc_mtime)

    def test_rejects_wrong_root_name_and_clone_inside_tree(self):
        bad_name = self.root / "work" / "not-shared"
        res = bank_init.init_bank(bad_name, source_url=str(self.origin))
        self.assertFalse(res.ok)
        self.assertTrue(any("[STOP]" in w for w in res.warnings))
        self.assertFalse(bad_name.exists())
        inside_clone = self.clone / common.SHARED_DIR_NAME
        res = bank_init.init_bank(inside_clone, source_url=str(self.origin), cwd=self.clone)
        self.assertFalse(res.ok)
        self.assertFalse(inside_clone.exists())

    def test_rejects_backup_bank_overlap(self):
        fx.git(self.clone, "config", "--local", "backup.bankPath", str(self.shared))
        res = bank_init.init_bank(self.shared, source_url=str(self.origin), cwd=self.clone)
        self.assertFalse(res.ok)
        self.assertFalse(self.shared.exists())

    def test_rejects_backup_bank_overlap_via_tilde_and_symlink(self):
        """F11: ~ 与符号链接别名指向中立根时拒绝重合, 且不改写已有 bank。"""
        bank = fx.make_bank(self.shared, self.origin)
        head_before = fx.git_bank(bank, "rev-parse", "HEAD")
        bank_id_before = common.git_config_get(bank, "autobq.bankId")
        rel = self.shared.relative_to(self.root).as_posix()
        with mock.patch.dict(os.environ, {"HOME": str(self.root), "USERPROFILE": str(self.root)}):
            fx.git(self.clone, "config", "--local", "backup.bankPath", "~/" + rel)
            res = bank_init.init_bank(self.shared, source_url=str(self.origin), cwd=self.clone)
        self.assertFalse(res.ok)
        self.assertTrue(any("[STOP]" in w and "backup.bankPath" in w for w in res.warnings), res.warnings)
        self.assertEqual(fx.git_bank(bank, "rev-parse", "HEAD"), head_before)
        self.assertEqual(common.git_config_get(bank, "autobq.bankId"), bank_id_before)

        link = self.root / "alias-shared"
        try:
            os.symlink(self.shared, link, target_is_directory=True)
        except (OSError, NotImplementedError):
            self.skipTest("当前环境不支持目录符号链接")
        fx.git(self.clone, "config", "--local", "backup.bankPath", str(link))
        res = bank_init.init_bank(self.shared, source_url=str(self.origin), cwd=self.clone)
        self.assertFalse(res.ok)
        self.assertTrue(any("[STOP]" in w and "backup.bankPath" in w for w in res.warnings), res.warnings)
        self.assertEqual(fx.git_bank(bank, "rev-parse", "HEAD"), head_before)
        self.assertEqual(common.git_config_get(bank, "autobq.bankId"), bank_id_before)

    def test_rejects_backup_bank_overlap_via_tilde_before_creation(self):
        """F4: 中立根未创建时 ~ 别名指向中立根仍须在建库前拦截, 且不创建中立根。"""
        rel = self.shared.relative_to(self.root).as_posix()
        with mock.patch.dict(os.environ, {"HOME": str(self.root), "USERPROFILE": str(self.root)}):
            fx.git(self.clone, "config", "--local", "backup.bankPath", "~/" + rel)
            res = bank_init.init_bank(self.shared, source_url=str(self.origin), cwd=self.clone)
        self.assertFalse(res.ok)
        self.assertTrue(any("[STOP]" in w and "backup.bankPath" in w for w in res.warnings), res.warnings)
        self.assertFalse(self.shared.exists())

    def test_existing_bank_with_independent_backup_alias_is_noop(self):
        """F11: 已有合规 bank 且 backup.bankPath 为 ~ / 相对 / 符号链接指向独立备份库时零副作用 no-op。"""
        bank = fx.make_bank(self.shared, self.origin)
        head_before = fx.git_bank(bank, "rev-parse", "HEAD")
        bank_id_before = common.git_config_get(bank, "autobq.bankId")
        doc = self.shared / common.DO_NOT_DELETE_NAME
        doc_mtime = doc.stat().st_mtime_ns
        home = self.root / "fakehome"
        home.mkdir()
        independent = home / "independent-backup.git"
        fx.git(self.root, "init", "--bare", "-q", str(independent))
        rel_independent = os.path.relpath(independent, self.clone).replace("\\", "/")
        cases = [("~/independent-backup.git", {"HOME": str(home), "USERPROFILE": str(home)}),
                 (rel_independent, None)]
        link = self.root / "alias-independent-backup.git"
        try:
            os.symlink(independent, link, target_is_directory=True)
        except (OSError, NotImplementedError):
            pass
        else:
            cases.append((str(link), None))
        for value, env in cases:
            with self.subTest(backup_bank_path=value):
                with mock.patch.dict(os.environ, env or {}):
                    fx.git(self.clone, "config", "--local", "backup.bankPath", value)
                    res = bank_init.init_bank(self.shared, source_url=str(self.origin), cwd=self.clone)
                self.assertTrue(res.ok, res.warnings)
                self.assertTrue(res.no_op)
                self.assertEqual(res.bank, bank)
                self.assertEqual(fx.git_bank(bank, "rev-parse", "HEAD"), head_before)
                self.assertEqual(common.git_config_get(bank, "autobq.bankId"), bank_id_before)
                self.assertEqual(doc.stat().st_mtime_ns, doc_mtime)

    def test_existing_bank_failing_guard_is_not_overwritten(self):
        bank = fx.make_bank(self.shared, self.origin)
        fx.config_bank(bank, "autobq.bankId", "bad-id")
        before_head = fx.git_bank(bank, "rev-parse", "HEAD")
        res = bank_init.init_bank(self.shared, source_url=str(self.origin))
        self.assertFalse(res.ok)
        self.assertFalse(res.no_op)
        self.assertEqual(fx.git_bank(bank, "rev-parse", "HEAD"), before_head)
        self.assertEqual(common.git_config_get(bank, "autobq.bankId"), "bad-id")

    def test_rejects_git_worktree_neutral_root(self):
        (self.shared / ".git").mkdir(parents=True, exist_ok=True)
        res = bank_init.init_bank(self.shared, source_url=str(self.origin))
        self.assertFalse(res.ok)
        self.assertTrue(any("[STOP]" in w and "git 工作树" in w for w in res.warnings))
        self.assertFalse((self.shared / common.BANK_REPO_NAME).exists())
        self.assertFalse((self.shared / common.TOOL_CACHE_NAME).exists())
        self.assertFalse((self.shared / common.DO_NOT_DELETE_NAME).exists())

    def test_existing_bank_missing_tool_cache_or_bad_doc_is_not_overwritten(self):
        bank = fx.make_bank(self.shared, self.origin)
        before_head = fx.git_bank(bank, "rev-parse", "HEAD")
        (self.shared / common.TOOL_CACHE_NAME).rmdir()
        res = bank_init.init_bank(self.shared, source_url=str(self.origin))
        self.assertFalse(res.ok)
        self.assertTrue(any("[STOP]" in w for w in res.warnings))
        self.assertFalse((self.shared / common.TOOL_CACHE_NAME).exists())
        self.assertEqual(fx.git_bank(bank, "rev-parse", "HEAD"), before_head)

        (self.shared / common.TOOL_CACHE_NAME).mkdir()
        doc = self.shared / common.DO_NOT_DELETE_NAME
        doc.write_text("plain note\n", encoding="utf-8")
        res = bank_init.init_bank(self.shared, source_url=str(self.origin))
        self.assertFalse(res.ok)
        self.assertTrue(any("[STOP]" in w for w in res.warnings))
        self.assertEqual(doc.read_text(encoding="utf-8"), "plain note\n")
        self.assertEqual(fx.git_bank(bank, "rev-parse", "HEAD"), before_head)

        # 直接命中「禁删说明不合规」改写守卫(身份检查注入放行)
        fake_info = common.BankInfo(bank, self.shared, bank / "objects",
                                    self.shared / common.TOOL_CACHE_NAME, "fake-id")
        with mock.patch.object(bank_init.common, "_check_identity", return_value=(fake_info, "")):
            res = bank_init.init_bank(self.shared, source_url=str(self.origin))
        self.assertFalse(res.ok)
        self.assertTrue(any("缺少 tool-cache 或合规禁删说明" in w for w in res.warnings))
        self.assertEqual(doc.read_text(encoding="utf-8"), "plain note\n")

    def test_main_creates_bank_and_returns_zero(self):
        code, out, err = _capture_main(["--root", str(self.shared), "--source-url", str(self.origin)])
        self.assertEqual(code, 0, out + err)
        self.assertTrue((self.shared / common.BANK_REPO_NAME / "HEAD").is_file())

    def test_failure_branches_stop_without_half_baked_bank(self):
        bank = self.shared / common.BANK_REPO_NAME
        res = bank_init.init_bank(self.shared, source_url=str(self.origin), git_runner=lambda *a, **k: "")
        self.assertFalse(res.ok)
        self.assertTrue(any("[STOP]" in w and "clone" in w for w in res.warnings))
        self.assertFalse(bank.exists())

        real_git = common.run_git

        def skip_config(*args, **kwargs):
            if "config" in args and "--get" not in args:
                return ""
            return real_git(*args, **kwargs)

        res = bank_init.init_bank(self.shared, source_url=str(self.origin), git_runner=skip_config)
        self.assertFalse(res.ok)
        self.assertTrue(any("落盘身份配置失败" in w for w in res.warnings))
        self.assertFalse(bank.exists())

        (self.shared / common.DO_NOT_DELETE_NAME).mkdir(parents=True, exist_ok=True)
        res = bank_init.init_bank(self.shared, source_url=str(self.origin))
        self.assertFalse(res.ok)
        self.assertTrue(any("写入禁删说明失败" in w for w in res.warnings))
        self.assertFalse(bank.exists())

        blocked = self.root / "work" / "blocked" / common.SHARED_DIR_NAME
        blocked.parent.mkdir(parents=True, exist_ok=True)
        blocked.write_text("blocker", encoding="utf-8")
        res = bank_init.init_bank(blocked, source_url=str(self.origin))
        self.assertFalse(res.ok)
        self.assertTrue(any("创建中立根失败" in w for w in res.warnings))
        self.assertTrue(blocked.is_file())

        # 新建裸库后 _check_identity 失败 -> _fail 清理半成品裸库
        (self.shared / common.DO_NOT_DELETE_NAME).rmdir()
        with mock.patch.object(bank_init.common, "_check_identity", return_value=(None, "bad")):
            res = bank_init.init_bank(self.shared, source_url=str(self.origin))
        self.assertFalse(res.ok)
        self.assertTrue(any("新建裸库未通过身份守卫" in w for w in res.warnings))
        self.assertFalse(bank.exists())

        def fake_init(*args, **kwargs):
            print("[STOP] fake")
            return bank_init.InitResult(ok=False, warnings=["[STOP] fake"])

        with mock.patch.object(bank_init, "init_bank", side_effect=fake_init):
            code, out, _ = _capture_main(["--root", str(self.shared), "--source-url", str(self.origin)])
        self.assertEqual(code, 1)
        self.assertIn("[STOP]", out)

    def test_doc_text_contains_expected_template_marker_and_no_banned_symbols(self):
        text = common.do_not_delete_text(self.shared)
        for needle in ("禁止删除", "DO-NOT-DELETE", "gc.pruneExpire=never", "repack -ad", "autobq.bankId"):
            self.assertIn(needle, text)
        self.assertIn(str(self.shared), text)
        self.assertTrue(all(not (0x2460 <= ord(ch) <= 0x24FF) for ch in text))


if __name__ == "__main__":
    unittest.main(verbosity=2)
