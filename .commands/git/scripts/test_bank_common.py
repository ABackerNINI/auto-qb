"""bank_common 机制守阵: 发现协议/身份守卫/alternates 回算/锁与 state/白名单清理/硬链缓存。

纯标准库 unittest + 临时夹具 (TemporaryDirectory), 不碰真实仓库 config.yml / auto-qb-data/,
不联网、不遍历其它 clone、不调用 taskkill。

## 测试计划
- DiscoveryGuardTest  逐级发现 / DO-NOT-DELETE 缺失或篡改 / bankId+gc.pruneExpire+origin 篡改 / bankId 不与 HEAD 比对 / backup 重合与跨卷 / 非裸库与树内裸库 / 树外 clone / 多级候选首个合规
- AlternatesTest      相对路径换算与大小写斜杠回算 / 回算不等与跨卷拒绝写入 / 保留已有条目
- FileLockStateTest   文件锁冲突 / 原子替换与必备键 / 损坏按未命中 / 非 dict 与缺省键合并 / 24h 与 7d+64MiB 节流(含非法快照)
- ActiveProcessTest   win32 CommandLine 与 POSIX ps 解析 / 失败 fail-closed / 只读检测
- CleanupTest         白名单与排除集 / 7 天旧报告与旧子目录 / 活跃进程避让 / dry-run / 只读树与逐目录失败跳过
- ToolCacheTest       首次提升只读缓存与硬链 / 哈希不符拒链 / 可写缓存拒绝链接 / 升级校验 / 缓存锁冲突

逐用例清单 (与 def test_* 逐条对账):
- test_active_process_skips_with_warning: 活跃测试进程避让并告警
- test_bank_id_not_compared_with_head: bankId 为不可变 UUID, 不与 HEAD 比对
- test_check_identity_resolves_symlink_candidate_before_guards: 符号链接候选先解析再校验约定/同卷/身份 (F12)
- test_cache_lock_conflict_returns_warning: 缓存锁冲突返回告警
- test_corrupt_state_is_treated_as_miss: state_file 损坏按未命中幂等重算
- test_detection_failures_are_fail_closed: 进程检测失败 fail-closed
- test_directory_cache_inner_writable_refuses_link: 目录缓存内部可写拒绝链接
- test_discover_skips_rejected_near_bank_and_accepts_upper: 跳过不合规近邻裸库并接受上层合规库
- test_discover_stops_at_first_valid_near_bank: 首个合规近邻裸库即止不继续上溯
- test_discovers_first_valid_bank_on_ancestor_path: 祖先路径逐级发现首个合规裸库
- test_dry_run_removes_nothing: dry-run 零删除
- test_fetch_lock_inner_second_check_dedupes_concurrent_fetch: fetch 锁内二次检查去重并发抓取
- test_first_promotion_hash_mismatch_cleans_cache_and_link: 首次提升哈希不符清理缓存与链接
- test_first_promotion_readonly_cache_and_hardlink_second_clone: 首次提升只读缓存与次仓硬链
- test_force_rmtree_removes_readonly_tree: 只读树强制删除回退
- test_guard_rejects_backup_bank_overlap_and_cross_volume: backup-bank 重合与跨卷裸库拒绝
- test_guard_normalizes_backup_bank_path_before_overlap_check: ~ 与符号链接指向 objects-bank 的身份守卫拒绝 (F2)
- test_guard_rejects_bank_id_gc_prune_expire_and_origin_tamper: bankId/gc.pruneExpire/origin 篡改即拒绝
- test_guard_rejects_missing_or_tampered_do_not_delete: DO-NOT-DELETE.md 缺失或标记篡改即拒绝
- test_guard_rejects_non_bare_repo_and_bank_inside_clone: 非裸库与 clone 工作树内裸库拒绝
- test_hash_mismatch_refuses_link_and_cache_stays_readonly: 哈希不符拒链且缓存保持只读
- test_light_and_heavy_throttles: 轻量 24h 与重型 7d/64MiB 节流边界
- test_load_state_non_dict_and_partial_keys: 非 dict 与缺省键合并读取
- test_load_state_rejects_corrupt_value_types: 损坏值类型按未命中处理
- test_lock_conflict_and_atomic_state_write: state_file 锁冲突与原子替换写入
- test_old_report_subdir_and_continue_on_dir_failure: 旧报告子目录与逐目录失败跳过
- test_old_reports_only_and_last_json_kept: 仅清 7 天旧报告并保留 last.json
- test_outside_tree_clone_finds_no_bank: 树外 clone 发现不到 bank 并独立工作
- test_parse_count_objects_real_git_output_derives_duplicate_bytes: 真实 git 输出推导重复对象字节
- test_parse_human_bytes_and_count_objects_edge_cases: 人读体积与 count-objects 边界解析
- test_posix_parses_ps_args_and_excludes_self: POSIX ps 参数解析并排除自身
- test_prefetch_from_bank_failure_warns_and_does_not_block: 本地 bank 预取失败告警不阻断
- test_relative_backup_bank_path_resolved_against_clone: 相对 backup.bankPath 按 clone 根解析
- test_relative_path_roundtrip_case_and_slash_normalized: alternates 相对路径大小写与斜杠规范化回算
- test_restore_alternates_refuses_concurrent_change: 并发改动时拒绝恢复 alternates
- test_roundtrip_mismatch_rejects_write: 回算不等或跨卷拒写 alternates
- test_tool_cache_mkdir_failure_and_link_failure_restores_backup: 缓存建目录与链接失败回滚备份
- test_upgrade_directory_tool_relinks_and_verifies_readonly: 目录工具升级重建链接并校验只读
- test_upgrade_updates_cache_relinks_and_verifies: 升级更新缓存重建链接并校验
- test_whitelist_removes_only_allowed_and_keeps_exclusions: 白名单清理与排除集保护
- test_win32_reads_command_line_and_never_kills: win32 只读 CommandLine 且禁 taskkill
- test_windows_dir_cache_injected_writable_child_refuses_link: Windows 目录缓存子项可写拒绝链接
- test_writable_cache_refuses_link_without_repair: 可写缓存拒绝链接且不自动修复
- test_write_alternates_preserves_existing_entries: 写 alternates 保留既有条目
"""
from __future__ import annotations

import datetime as _dt
import importlib.util
import json
import os
import stat
import subprocess
import sys
import tempfile
import unittest
import uuid
from pathlib import Path
from unittest import mock

_SPEC = importlib.util.spec_from_file_location("autobq_bank_common_test", Path(__file__).with_name("bank_common.py"))
common = importlib.util.module_from_spec(_SPEC)
sys.modules[_SPEC.name] = common
_SPEC.loader.exec_module(common)

_GIT_ENV = {
    "GIT_AUTHOR_NAME": "tester",
    "GIT_AUTHOR_EMAIL": "t@t.t",
    "GIT_COMMITTER_NAME": "tester",
    "GIT_COMMITTER_EMAIL": "t@t.t",
}


def git(repo: Path | str, *args: str, check: bool = True) -> str:
    env = os.environ.copy()
    env.update(_GIT_ENV)
    proc = subprocess.run(
        ["git", "-C", str(repo), *[str(a) for a in args]],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        env=env,
    )
    if check and proc.returncode != 0:
        raise AssertionError(f"git {' '.join(args)} failed: {proc.stderr.decode('utf-8', 'replace')}")
    return proc.stdout.decode("utf-8", "replace").strip()


def git_bank(bank: Path | str, *args: str, check: bool = True) -> str:
    env = os.environ.copy()
    env.update(_GIT_ENV)
    proc = subprocess.run(
        ["git", f"--git-dir={bank}", *[str(a) for a in args]],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        env=env,
    )
    if check and proc.returncode != 0:
        raise AssertionError(f"git --git-dir={bank} {' '.join(args)} failed: {proc.stderr.decode('utf-8', 'replace')}")
    return proc.stdout.decode("utf-8", "replace").strip()


def make_origin(root: Path) -> Path:
    bare = root / "origin.git"
    git(root, "init", "--bare", "-b", "main", str(bare))
    seed = root / "seed"
    git(root, "init", "-b", "main", str(seed))
    (seed / "README.md").write_text("seed\n", encoding="utf-8")
    git(seed, "add", "README.md")
    git(seed, "commit", "-m", "seed")
    git(seed, "remote", "add", "origin", str(bare))
    git(seed, "push", "origin", "main")
    return bare


def make_clone(root: Path, origin: Path, name: str = "clone") -> Path:
    root.mkdir(parents=True, exist_ok=True)
    clone = root / name
    git(root, "clone", str(origin), str(clone))
    git(clone, "config", "user.name", "tester")
    git(clone, "config", "user.email", "t@t.t")
    return clone


def make_bank(shared: Path, origin: Path, bank_id: str | None = None) -> Path:
    bank = shared / common.BANK_REPO_NAME
    shared.mkdir(parents=True, exist_ok=True)
    git(shared.parent, "clone", "--mirror", str(origin), str(bank))
    git_bank(bank, "config", "gc.pruneExpire", "never")
    git_bank(bank, "config", "autobq.bank", "true")
    git_bank(bank, "config", "autobq.bankId", bank_id or str(uuid.uuid4()))
    git_bank(bank, "config", "remote.origin.url", common.GITEE_MAIN_URL)
    (shared / common.TOOL_CACHE_NAME).mkdir(parents=True, exist_ok=True)
    (shared / common.DO_NOT_DELETE_NAME).write_text(
        common.do_not_delete_text(shared), encoding="utf-8", newline="\n"
    )
    return bank


def config_bank(bank: Path, key: str, value: str) -> None:
    git_bank(bank, "config", key, value)


class _Base(unittest.TestCase):
    def setUp(self):
        self._td = tempfile.TemporaryDirectory(prefix="autobq-bank-")
        self.root = Path(self._td.name)
        self.origin = make_origin(self.root)
        self.work = self.root / "work" / "tool"
        self.work.mkdir(parents=True, exist_ok=True)
        self.clone = make_clone(self.work, self.origin)
        self.shared = self.root / "work" / common.SHARED_DIR_NAME
        self.bank = make_bank(self.shared, self.origin)

    def tearDown(self):
        self._td.cleanup()

    def assert_clone_independent(self, clone: Path | None = None):
        c = clone or self.clone
        self.assertFalse((c / ".git" / "objects" / "info" / "alternates").exists())
        self.assertEqual(git(c, "status", "--porcelain"), "")
        self.assertEqual(git(c, "rev-parse", "--is-inside-work-tree"), "true")
        self.assertEqual(git(c, "fsck", "--connectivity-only"), "")


class DiscoveryGuardTest(_Base):
    def test_discovers_first_valid_bank_on_ancestor_path(self):
        res = common.discover_bank(self.clone)
        self.assertIsNotNone(res.bank)
        assert res.bank is not None
        self.assertEqual(res.bank.bank_dir, self.bank)
        self.assertEqual(res.bank.tool_cache_dir, self.shared / common.TOOL_CACHE_NAME)
        self.assertEqual(res.bank.bank_id, common.git_config_get(self.bank, "autobq.bankId").lower())

    def test_guard_rejects_missing_or_tampered_do_not_delete(self):
        doc = self.shared / common.DO_NOT_DELETE_NAME
        doc.unlink()
        self.assertIsNone(common.discover_bank(self.clone).bank)
        doc.write_text("just a note without mark\n", encoding="utf-8")
        self.assertIsNone(common.discover_bank(self.clone).bank)
        doc.write_text(common.do_not_delete_text(self.shared), encoding="utf-8")
        self.assertIsNotNone(common.discover_bank(self.clone).bank)

    def test_guard_rejects_bank_id_gc_prune_expire_and_origin_tamper(self):
        for key, bad in (
            ("autobq.bankId", "not-a-uuid"),
            ("autobq.bankId", ""),
            ("gc.pruneExpire", "30.days"),
            ("autobq.bank", "false"),
            ("remote.origin.url", "https://gitee.com/other/auto-qb.git"),
        ):
            with self.subTest(key=key, bad=bad):
                config_bank(self.bank, key, bad)
                self.assertIsNone(common.discover_bank(self.clone).bank)
                good = {
                    "autobq.bankId": str(uuid.uuid4()),
                    "gc.pruneExpire": "never",
                    "autobq.bank": "true",
                    "remote.origin.url": common.GITEE_MAIN_URL,
                }[key]
                config_bank(self.bank, key, good)
        self.assertIsNotNone(common.discover_bank(self.clone).bank)

    def test_bank_id_not_compared_with_head(self):
        head_before = git_bank(self.bank, "rev-parse", "HEAD")
        (self.shared / "note.txt").write_text("x\n", encoding="utf-8")
        git(self.clone, "commit", "--allow-empty", "-m", "advance local head only")
        git(self.clone, "push", "origin", "main")
        git(self.bank, "fetch", str(self.origin), "+refs/heads/*:refs/heads/*")
        head_after = git_bank(self.bank, "rev-parse", "HEAD")
        self.assertNotEqual(head_before, head_after)
        self.assertIsNotNone(common.discover_bank(self.clone).bank)

    def test_guard_rejects_backup_bank_overlap_and_cross_volume(self):
        git(self.clone, "config", "--local", "backup.bankPath", str(self.bank))
        self.assertIsNone(common.discover_bank(self.clone).bank)
        git(self.clone, "config", "--local", "backup.bankPath", str(self.shared))
        self.assertIsNone(common.discover_bank(self.clone).bank)
        git(self.clone, "config", "--local", "--unset", "backup.bankPath")
        fake_vol = lambda p: "VOL-B" if common.BANK_REPO_NAME in str(p) else "VOL-A"
        self.assertIsNone(common.discover_bank(self.clone, volume_of=fake_vol).bank)
        self.assertIsNotNone(common.discover_bank(self.clone).bank)

    def test_guard_normalizes_backup_bank_path_before_overlap_check(self):
        """F2: backup.bankPath 的 ~ 展开与符号链接必须先规范化再判与 objects-bank 重合。"""
        rel = self.bank.relative_to(self.root).as_posix()
        with mock.patch.dict(os.environ, {"HOME": str(self.root), "USERPROFILE": str(self.root)}):
            self.assertIsNone(
                common.discover_bank(self.clone, backup_bank_path="~/" + rel).bank
            )
        link = self.root / "alias-backup.git"
        try:
            os.symlink(self.bank, link, target_is_directory=True)
        except (OSError, NotImplementedError):
            self.skipTest("当前环境不支持目录符号链接")
        self.assertIsNone(common.discover_bank(self.clone, backup_bank_path=str(link)).bank)

    def test_check_identity_resolves_symlink_candidate_before_guards(self):
        """F12: 符号链接候选先解析到真实路径, 再校验固定约定、同卷与身份守卫。"""
        alias = self.root / "alias-shared"
        try:
            os.symlink(self.shared, alias, target_is_directory=True)
        except (OSError, NotImplementedError):
            self.skipTest("当前环境不支持目录符号链接")
        candidate = alias / common.BANK_REPO_NAME
        info, why = common._check_identity(candidate, self.clone, "", common.volume_key)
        self.assertEqual(why, "")
        assert info is not None
        self.assertEqual(info.bank_dir, self.bank)

        # 不同名符号链接解析后仍按真实路径的固定约定校验
        weird = alias / "not-a-bank.git"
        os.symlink(self.bank, weird, target_is_directory=True)
        info, why = common._check_identity(weird, self.clone, "", common.volume_key)
        self.assertEqual(why, "")
        assert info is not None
        self.assertEqual(info.bank_dir, self.bank)

        # 同卷守卫看到的是解析后的真实路径
        fake_vol = lambda p: "VOL-B" if common.norm_path(p) == common.norm_path(self.bank) else "VOL-A"
        info, why = common._check_identity(candidate, self.clone, "", fake_vol)
        self.assertIsNone(info)
        self.assertIn("跨卷", why)

        # 身份守卫命中解析后的真实裸库
        config_bank(self.bank, "autobq.bankId", "bad-id")
        info, why = common._check_identity(candidate, self.clone, "", common.volume_key)
        self.assertIsNone(info)
        self.assertIn("bankId", why)

    def test_relative_backup_bank_path_resolved_against_clone(self):
        # 相对 backup.bankPath 必须相对 clone 工作树根解析, 而非进程 cwd
        git(self.clone, "config", "--local", "backup.bankPath", "../../.shared")
        self.assertIsNone(common.discover_bank(self.clone).bank)
        git(self.clone, "config", "--local", "--unset", "backup.bankPath")
        self.assertIsNotNone(common.discover_bank(self.clone).bank)

    def test_guard_rejects_non_bare_repo_and_bank_inside_clone(self):
        inside = self.clone / common.SHARED_DIR_NAME / common.BANK_REPO_NAME
        make_bank(self.clone / common.SHARED_DIR_NAME, self.origin)
        self.assertTrue(inside.is_dir())
        _, why = common._check_identity(inside, self.clone, "", common.volume_key)
        self.assertIn("工作树内", why)
        config_bank(self.bank, "core.bare", "false")
        self.assertIsNone(common.discover_bank(self.clone).bank)

    def test_outside_tree_clone_finds_no_bank(self):
        outside = make_clone(self.root / "outside", self.origin, "clone")
        res = common.discover_bank(outside)
        self.assertIsNone(res.bank)

    def test_discover_skips_rejected_near_bank_and_accepts_upper(self):
        near = make_bank(self.clone / common.SHARED_DIR_NAME, self.origin)
        config_bank(near, "autobq.bankId", "bad-id")
        res = common.discover_bank(self.clone)
        self.assertIsNotNone(res.bank)
        assert res.bank is not None
        self.assertEqual(res.bank.bank_dir, self.bank)
        self.assertTrue(res.rejections)

    def test_discover_stops_at_first_valid_near_bank(self):
        near = make_bank(self.work / common.SHARED_DIR_NAME, self.origin)
        (self.shared / common.DO_NOT_DELETE_NAME).unlink()  # 上层不合规, 不应被检视
        calls: list[Path] = []
        real_check = common._check_identity

        def counting_check(*args, **kwargs):
            calls.append(Path(args[0]))
            return real_check(*args, **kwargs)

        with mock.patch.object(common, "_check_identity", side_effect=counting_check):
            res = common.discover_bank(self.clone)
        self.assertIsNotNone(res.bank)
        assert res.bank is not None
        self.assertEqual(res.bank.bank_dir, near)
        self.assertEqual(res.rejections, ())
        self.assertEqual(calls, [near])


class AlternatesTest(_Base):
    def test_relative_path_roundtrip_case_and_slash_normalized(self):
        src = self.clone / ".git" / "objects"
        rel = common.alternates_relative(src, self.bank / "objects")
        self.assertIsNotNone(rel)
        assert rel is not None
        self.assertFalse(os.path.isabs(rel))
        self.assertTrue(common.verify_alternates_roundtrip(src, self.bank / "objects", rel))
        self.assertTrue(common.verify_alternates_roundtrip(src, self.bank / "objects", "./" + rel))
        if sys.platform == "win32":
            self.assertTrue(common.verify_alternates_roundtrip(src, self.bank / "objects", rel.replace("/", "\\")))
        else:
            # POSIX 下反斜杠是普通文件名字符, 合法规范化形式为多余斜杠 / ./
            self.assertFalse(common.verify_alternates_roundtrip(src, self.bank / "objects", rel.replace("/", "\\")))
        ok, written = common.write_alternates(src, self.bank / "objects")
        self.assertTrue(ok)
        self.assertEqual(written, rel)
        self.assertEqual(common.read_alternates(src), [rel])
        self.assertTrue(common.write_alternates(src, self.bank / "objects")[0])

    def test_roundtrip_mismatch_rejects_write(self):
        src = self.clone / ".git" / "objects"
        dst = self.bank / "objects"
        for bad in ("../wrong", "objects", "//other//path", ""):
            self.assertFalse(common.verify_alternates_roundtrip(src, dst, bad))
        cross_vol = lambda p: "VOL-B" if common.BANK_REPO_NAME in str(p) else "VOL-A"
        self.assertIsNone(common.alternates_relative(src, dst, volume_of=cross_vol))
        ok, why = common.write_alternates(src, dst, volume_of=cross_vol)
        self.assertFalse(ok)
        self.assertIn("回算", why)
        self.assertFalse((src / "info" / "alternates").exists())

    def test_write_alternates_preserves_existing_entries(self):
        src = self.clone / ".git" / "objects"
        dst = self.bank / "objects"
        info_file = src / "info" / "alternates"
        info_file.parent.mkdir(parents=True, exist_ok=True)
        other = "../../other/objects"
        info_file.write_text(other + "\n", encoding="utf-8")
        rel = common.alternates_relative(src, dst)
        assert rel is not None
        ok, written = common.write_alternates(src, dst)
        self.assertTrue(ok)
        self.assertEqual(written, rel)
        self.assertEqual(common.read_alternates(src), [other, rel])
        mtime = info_file.stat().st_mtime_ns
        self.assertTrue(common.write_alternates(src, dst)[0])
        self.assertEqual(info_file.stat().st_mtime_ns, mtime)


class FileLockStateTest(_Base):
    def test_lock_conflict_and_atomic_state_write(self):
        lock_path = self.clone / ".git" / "test.lock"
        held = common.FileLock(lock_path, timeout=0.05)
        held.acquire()
        try:
            with self.assertRaises(common.LockError):
                common.FileLock(lock_path, timeout=0.05).acquire()
        finally:
            held.release()
        with common.FileLock(lock_path, timeout=0.2):
            pass
        state_file = self.clone / ".git" / "auto-qb-maintenance-state.json"
        with common.FileLock(lock_path, timeout=0.2):
            common.write_state(state_file, common.default_state())
        raw = state_file.read_text(encoding="utf-8")
        for key in common.STATE_REQUIRED_KEYS:
            self.assertIn(key, raw)
        self.assertEqual(json.loads(raw), common.default_state())

    def test_corrupt_state_is_treated_as_miss(self):
        state_file = self.clone / ".git" / "auto-qb-maintenance-state.json"
        state_file.write_text("{broken json", encoding="utf-8")
        state, corrupt = common.load_state(state_file)
        self.assertTrue(corrupt)
        self.assertEqual(state, common.default_state())

    def test_load_state_non_dict_and_partial_keys(self):
        state_file = self.clone / ".git" / "auto-qb-maintenance-state.json"
        state_file.write_text('["x"]', encoding="utf-8")
        state, corrupt = common.load_state(state_file)
        self.assertTrue(corrupt)
        self.assertEqual(state, common.default_state())
        state_file.write_text('{"light.last_run": "2026-01-01T00:00:00+00:00"}', encoding="utf-8")
        state, corrupt = common.load_state(state_file)
        self.assertFalse(corrupt)
        self.assertEqual(state["light.last_run"], "2026-01-01T00:00:00+00:00")
        for key in common.STATE_REQUIRED_KEYS:
            self.assertIn(key, state)
        self.assertEqual(state["alerts.count"], 0)

    def test_load_state_rejects_corrupt_value_types(self):
        state_file = self.clone / ".git" / "auto-qb-maintenance-state.json"
        for bad in ('{"alerts.count": "not-a-number"}', '{"heavy.dup_bytes_snapshot": "oops"}',
                    '{"alternates.onboarded": "yes"}', '{"light.last_run": 123}',
                    '{"alerts.count": -1}', '{"alerts.count": true}'):
            with self.subTest(bad=bad):
                state_file.write_text(bad, encoding="utf-8")
                state, corrupt = common.load_state(state_file)
                self.assertTrue(corrupt)
                self.assertEqual(state, common.default_state())
        self.assertEqual(common.safe_alerts_count({"alerts.count": "bad"}), 0)
        self.assertEqual(common.safe_alerts_count({"alerts.count": 3}), 3)

    def test_light_and_heavy_throttles(self):
        now = common.utc_now()
        state = common.default_state()
        self.assertFalse(common.light_throttled(state, now))
        state["light.last_run"] = common.iso_utc(now - _dt.timedelta(hours=1))
        self.assertTrue(common.light_throttled(state, now))
        state["light.last_run"] = common.iso_utc(now - _dt.timedelta(hours=25))
        self.assertFalse(common.light_throttled(state, now))
        state["heavy.last_run"] = common.iso_utc(now - _dt.timedelta(days=1))
        state["heavy.dup_bytes_snapshot"] = 1
        self.assertTrue(common.heavy_throttled(state, now))
        state["heavy.dup_bytes_snapshot"] = common.HEAVY_DUP_BYTES_THRESHOLD
        self.assertFalse(common.heavy_throttled(state, now))
        for bad in ("not-a-number", [], object()):
            state["heavy.dup_bytes_snapshot"] = bad
            self.assertTrue(common.heavy_throttled(state, now))
        state["heavy.last_run"] = common.iso_utc(now - _dt.timedelta(days=8))
        state["heavy.dup_bytes_snapshot"] = 1
        self.assertFalse(common.heavy_throttled(state, now))
        state["light.last_run"] = common.iso_utc(now + _dt.timedelta(hours=1))
        self.assertFalse(common.light_throttled(state, now))  # 时钟回拨不节流


class ActiveProcessTest(unittest.TestCase):
    def _proc(self, stdout: bytes, returncode: int = 0):
        return subprocess.CompletedProcess(args=[], returncode=returncode, stdout=stdout, stderr=b"")

    def test_win32_reads_command_line_and_never_kills(self):
        out = (
            b"python.exe C:\\proj\\.venv\\Scripts\\pytest.exe -q\n"
            b"node.exe C:\\proj\\node_modules\\playwright\\cli.js test\n"
            b"python.exe C:\\other\\run_e2e.py\n"
            b"explorer.exe \n"
        )

        def fake_run(cmd, **kwargs):
            self.assertIn("Get-CimInstance", " ".join(cmd))
            self.assertNotIn("taskkill", " ".join(cmd))
            self.assertEqual(kwargs.get("timeout"), 15)
            return self._proc(out)

        with mock.patch.object(sys, "platform", "win32"), \
             mock.patch.object(common.subprocess, "run", side_effect=fake_run):
            found = common.active_test_processes()
        self.assertEqual(len(found), 3)
        self.assertTrue(all("pytest" in x or "playwright" in x or "e2e" in x for x in found))

    def test_posix_parses_ps_args_and_excludes_self(self):
        out = (
            f"{os.getpid()} python -c pass\n"
            "1234 /usr/bin/python -m pytest -q\n"
            "2345 node ./node_modules/.bin/playwright test\n"
        ).encode("utf-8")

        def fake_run(cmd, **kwargs):
            self.assertEqual(cmd[:2], ["ps", "-eo"])
            self.assertNotIn("kill", " ".join(cmd))
            return self._proc(out)

        with mock.patch.object(sys, "platform", "linux"), \
             mock.patch.object(common.subprocess, "run", side_effect=fake_run):
            found = common.active_test_processes()
        self.assertEqual(len(found), 2)

    def test_detection_failures_are_fail_closed(self):
        cases = [
            self._proc(b"", returncode=1),
            OSError("no ps"),
            subprocess.TimeoutExpired(cmd="ps", timeout=15),
        ]
        for case in cases:
            with self.subTest(case=type(case).__name__):
                run_fn = mock.Mock(return_value=case) if isinstance(case, subprocess.CompletedProcess) \
                    else mock.Mock(side_effect=case)
                with mock.patch.object(sys, "platform", "win32"), \
                     mock.patch.object(common.subprocess, "run", run_fn):
                    self.assertEqual(common.active_test_processes(), ("unknown",))


class CleanupTest(_Base):
    def test_whitelist_removes_only_allowed_and_keeps_exclusions(self):
        root = self.clone
        keep_files = {
            ".test-reports/last.json": b"{}",
            "config.yml": b"key: value",
            "auto-qb-data/state.db": b"data",
            ".mypy_cache/x.json": b"x",
            ".venv/pyvenv.cfg": b"venv",
            ".tools/vnu.jar": b"tool",
            "node_modules/pkg/index.js": b"mod",
            ".shared/auto-qb.git/HEAD": b"ref: refs/heads/main\n",
            ".shared/DO-NOT-DELETE.md": b"DO-NOT-DELETE\n",
        }
        for rel, data in keep_files.items():
            p = root / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_bytes(data)
        (root / ".git" / "keep-me").write_bytes(b"git")
        for rel in (
            "__pycache__/a.pyc",
            "__pycache__/b.pyc.12345",
            "pkg/__pycache__/c.pyc",
            ".pytest_cache/v/cache/lastfailed",
            "playwright-report/index.html",
            "test-results/r.xml",
            "htmlcov/index.html",
            ".review-cache/r.json",
        ):
            p = root / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_bytes(b"cache")
        (root / ".venv" / "__pycache__").mkdir(exist_ok=True)
        (root / ".venv" / "__pycache__" / "safe.pyc").write_bytes(b"safe")

        res = common.cleanup_whitelist(root, active_process_check=lambda: ())
        self.assertEqual(len(res.removed_dirs), 7)
        for rel in keep_files:
            self.assertTrue((root / rel).is_file(), rel)
        self.assertTrue((root / ".git" / "keep-me").is_file())
        self.assertTrue((root / ".venv" / "__pycache__" / "safe.pyc").is_file())
        self.assertFalse((root / "__pycache__").exists())

    def test_old_reports_only_and_last_json_kept(self):
        reports = self.clone / ".test-reports"
        reports.mkdir(exist_ok=True)
        old = reports / "2020-01-01.json"
        fresh = reports / "today.json"
        old.write_text("{}", encoding="utf-8")
        fresh.write_text("{}", encoding="utf-8")
        (reports / "last.json").write_text("{}", encoding="utf-8")
        now = common.utc_now()
        os.utime(old, (now.timestamp() - 10 * 86400, now.timestamp() - 10 * 86400))
        os.utime(fresh, (now.timestamp(), now.timestamp()))
        res = common.cleanup_whitelist(self.clone, now=now, active_process_check=lambda: ())
        self.assertEqual(res.removed_files, [".test-reports/2020-01-01.json"])
        self.assertTrue((reports / "last.json").is_file())
        self.assertTrue(fresh.is_file())

    def test_active_process_skips_with_warning(self):
        (self.clone / "__pycache__").mkdir(exist_ok=True)
        (self.clone / "__pycache__" / "x.pyc").write_bytes(b"x")
        res = common.cleanup_whitelist(self.clone, active_process_check=lambda: ("pytest",))
        self.assertTrue(res.warnings and res.warnings[0].startswith("[WARN]"))
        self.assertEqual(res.removed_dirs, [])
        self.assertTrue((self.clone / "__pycache__" / "x.pyc").is_file())

    def test_dry_run_removes_nothing(self):
        (self.clone / "__pycache__").mkdir(exist_ok=True)
        (self.clone / "__pycache__" / "x.pyc").write_bytes(b"x")
        res = common.cleanup_whitelist(self.clone, dry_run=True, active_process_check=lambda: ())
        self.assertEqual(res.removed_dirs, ["__pycache__"])
        self.assertTrue((self.clone / "__pycache__" / "x.pyc").is_file())

    def test_force_rmtree_removes_readonly_tree(self):
        target = self.clone / "__pycache__"
        target.mkdir(exist_ok=True)
        ro = target / "ro.pyc"
        ro.write_bytes(b"ro")
        os.chmod(ro, stat.S_IREAD)
        common._force_rmtree(target)
        self.assertFalse(target.exists())

    def test_old_report_subdir_and_continue_on_dir_failure(self):
        reports = self.clone / ".test-reports"
        reports.mkdir(exist_ok=True)
        (reports / "last.json").write_text("{}", encoding="utf-8")
        old_sub = reports / "old-subdir"
        old_sub.mkdir(parents=True, exist_ok=True)
        (old_sub / "a.json").write_text("{}", encoding="utf-8")
        good = self.clone / "__pycache__"
        good.mkdir(exist_ok=True)
        (good / "ok.pyc").write_bytes(b"ok")
        bad = self.clone / "pkg" / "__pycache__"
        bad.mkdir(parents=True, exist_ok=True)
        (bad / "x.pyc").write_bytes(b"x")
        now = common.utc_now()
        os.utime(old_sub, (now.timestamp() - 10 * 86400, now.timestamp() - 10 * 86400))
        real_force = common._force_rmtree

        def flaky(path):
            if Path(path) == bad:
                raise OSError("denied")
            return real_force(path)

        with mock.patch.object(common, "_force_rmtree", side_effect=flaky):
            res = common.cleanup_whitelist(self.clone, now=now, active_process_check=lambda: ())
        self.assertIn(".test-reports/old-subdir", res.removed_dirs)
        self.assertIn("__pycache__", res.removed_dirs)
        self.assertNotIn("pkg/__pycache__", res.removed_dirs)
        self.assertTrue((reports / "last.json").is_file())
        self.assertTrue(bad.is_dir())
        self.assertTrue(any("清理目录跳过" in w for w in res.warnings))


class ToolCacheTest(_Base):
    def _mk_tools(self, clone: Path, vnu: bytes, pkg: bytes) -> None:
        (clone / ".tools").mkdir(exist_ok=True)
        (clone / ".tools" / "vnu.jar").write_bytes(vnu)
        mod = clone / "node_modules" / "pkg"
        mod.mkdir(parents=True, exist_ok=True)
        (mod / "index.js").write_bytes(pkg)

    def test_first_promotion_readonly_cache_and_hardlink_second_clone(self):
        cache = self.shared / common.TOOL_CACHE_NAME
        self._mk_tools(self.clone, b"vnu-v1", b"pkg-v1")
        first = common.promote_or_link_tools(self.clone, cache)
        self.assertTrue(first.ok, first.warnings)
        self.assertEqual(first.promoted, [".tools/vnu.jar", "node_modules"])
        cached_vnu = cache / ".tools" / "vnu.jar"
        self.assertTrue(cached_vnu.is_file())
        self.assertFalse(cached_vnu.stat().st_mode & (stat.S_IWUSR | stat.S_IWGRP | stat.S_IWOTH))

        other = make_clone(self.work, self.origin, "clone2")
        self._mk_tools(other, b"vnu-v1", b"pkg-v1")
        second = common.promote_or_link_tools(other, cache)
        self.assertTrue(second.ok, second.warnings)
        self.assertEqual(second.linked, [".tools/vnu.jar", "node_modules"])
        self.assertEqual(os.stat(other / ".tools" / "vnu.jar").st_ino, os.stat(cached_vnu).st_ino)
        self.assertEqual(common.hash_tree(other / "node_modules"), common.hash_tree(cache / "node_modules"))
        third = common.promote_or_link_tools(other, cache)
        self.assertEqual(third.unchanged, [".tools/vnu.jar", "node_modules"])

    def test_hash_mismatch_refuses_link_and_cache_stays_readonly(self):
        cache = self.shared / common.TOOL_CACHE_NAME
        self._mk_tools(self.clone, b"vnu-v1", b"pkg-v1")
        self.assertTrue(common.promote_or_link_tools(self.clone, cache).ok)
        other = make_clone(self.work, self.origin, "clone2")
        self._mk_tools(other, b"vnu-TAMPERED", b"pkg-v1")
        res = common.promote_or_link_tools(other, cache)
        self.assertFalse(res.ok)
        self.assertTrue(any("哈希不符" in w for w in res.warnings))
        self.assertEqual((cache / ".tools" / "vnu.jar").read_bytes(), b"vnu-v1")
        self.assertEqual((other / ".tools" / "vnu.jar").read_bytes(), b"vnu-TAMPERED")

    def test_upgrade_updates_cache_relinks_and_verifies(self):
        cache = self.shared / common.TOOL_CACHE_NAME
        self._mk_tools(self.clone, b"vnu-v1", b"pkg-v1")
        self.assertTrue(common.promote_or_link_tools(self.clone, cache).ok)
        # 模拟首个 clone 升级工具 (解除只读硬链, 写新内容)
        vnu = self.clone / ".tools" / "vnu.jar"
        os.chmod(vnu, vnu.stat().st_mode | stat.S_IWUSR)
        vnu.unlink()
        vnu.write_bytes(b"vnu-v2")
        res = common.promote_or_link_tools(self.clone, cache, upgrade=True)
        self.assertTrue(res.ok, res.warnings)
        self.assertEqual((cache / ".tools" / "vnu.jar").read_bytes(), b"vnu-v2")
        self.assertEqual(os.stat(vnu).st_ino, os.stat(cache / ".tools" / "vnu.jar").st_ino)

    def test_writable_cache_refuses_link_without_repair(self):
        cache = self.shared / common.TOOL_CACHE_NAME
        self._mk_tools(self.clone, b"vnu-v1", b"pkg-v1")
        self.assertTrue(common.promote_or_link_tools(self.clone, cache).ok)
        cached_vnu = cache / ".tools" / "vnu.jar"
        os.chmod(cached_vnu, cached_vnu.stat().st_mode | stat.S_IWUSR)
        with mock.patch.object(common, "_set_readonly", side_effect=AssertionError("must not repair")):
            res = common.promote_or_link_tools(self.clone, cache)
        self.assertFalse(res.ok)
        self.assertTrue(any("非只读" in w for w in res.warnings))
        self.assertTrue(cached_vnu.stat().st_mode & stat.S_IWUSR)

    def test_directory_cache_inner_writable_refuses_link(self):
        cache = self.shared / common.TOOL_CACHE_NAME
        self._mk_tools(self.clone, b"vnu-v1", b"pkg-v1")
        self.assertTrue(common.promote_or_link_tools(self.clone, cache).ok)
        other = make_clone(self.work, self.origin, "clone2")
        self._mk_tools(other, b"vnu-v1", b"pkg-v1")
        # 目录缓存内部单个文件可写 -> 递归只读校验拒绝链接 (F21)
        inner = cache / "node_modules" / "pkg" / "index.js"
        os.chmod(inner, inner.stat().st_mode | stat.S_IWUSR)
        res = common.promote_or_link_tools(other, cache)
        self.assertFalse(res.ok)
        self.assertTrue(any("非只读 node_modules" in w for w in res.warnings))
        self.assertNotIn("node_modules", res.linked)

    def test_windows_dir_cache_injected_writable_child_refuses_link(self):
        # Windows 目录只读属性不阻止目录内新建文件, 每次建链前须递归复核只读位 (F22)
        cache = self.shared / common.TOOL_CACHE_NAME
        self._mk_tools(self.clone, b"vnu-v1", b"pkg-v1")
        self.assertTrue(common.promote_or_link_tools(self.clone, cache).ok)
        other = make_clone(self.work, self.origin, "clone2")
        self._mk_tools(other, b"vnu-v1", b"pkg-v1")
        injected = cache / "node_modules" / "pkg" / "injected.js"
        injected.write_bytes(b"injected")
        res = common.promote_or_link_tools(other, cache)
        self.assertFalse(res.ok)
        self.assertTrue(any("非只读 node_modules" in w for w in res.warnings))
        self.assertNotIn("node_modules", res.linked)

    def test_first_promotion_hash_mismatch_cleans_cache_and_link(self):
        cache = self.shared / common.TOOL_CACHE_NAME
        self._mk_tools(self.clone, b"vnu-v1", b"pkg-v1")
        def drifting_hash(path):
            return "cached-hash" if Path(path).is_relative_to(cache) else "src-hash"

        with mock.patch.object(common, "hash_tree", side_effect=drifting_hash):
            res = common.promote_or_link_tools(self.clone, cache)
        self.assertFalse(res.ok)
        self.assertTrue(any("首次提升哈希不符 node_modules" in w for w in res.warnings))
        self.assertEqual(res.promoted, [])
        self.assertFalse((cache / "node_modules").exists())
        self.assertFalse((self.clone / "node_modules").exists())
        self.assertFalse((cache / ".tools" / "vnu.jar").exists())
        self.assertFalse((self.clone / ".tools" / "vnu.jar").exists())

    def test_upgrade_directory_tool_relinks_and_verifies_readonly(self):
        cache = self.shared / common.TOOL_CACHE_NAME
        self._mk_tools(self.clone, b"vnu-v1", b"pkg-v1")
        self.assertTrue(common.promote_or_link_tools(self.clone, cache).ok)
        # 解除只读硬链并修改目录工具内容
        pkg = self.clone / "node_modules" / "pkg" / "index.js"
        os.chmod(pkg, pkg.stat().st_mode | stat.S_IWUSR)
        pkg.unlink()
        pkg.write_bytes(b"pkg-v2")
        res = common.promote_or_link_tools(self.clone, cache, upgrade=True)
        self.assertTrue(res.ok, res.warnings)
        self.assertIn("node_modules", res.promoted)
        cached_pkg = cache / "node_modules" / "pkg" / "index.js"
        self.assertEqual(cached_pkg.read_bytes(), b"pkg-v2")
        self.assertEqual(os.stat(pkg).st_ino, os.stat(cached_pkg).st_ino)
        self.assertFalse(os.stat(cached_pkg).st_mode & (stat.S_IWUSR | stat.S_IWGRP | stat.S_IWOTH))
        self.assertTrue(common._is_readonly_tree(cache / "node_modules"))

    def test_tool_cache_mkdir_failure_and_link_failure_restores_backup(self):
        cache = self.shared / common.TOOL_CACHE_NAME
        self._mk_tools(self.clone, b"vnu-v1", b"pkg-v1")
        real_mkdir = Path.mkdir

        def blocked_mkdir(self, *args, **kwargs):
            if self == cache:
                raise OSError("cache dir readonly")
            return real_mkdir(self, *args, **kwargs)

        with mock.patch.object(Path, "mkdir", blocked_mkdir):
            res = common.promote_or_link_tools(self.clone, cache)
        self.assertFalse(res.ok)
        self.assertTrue(any("工具缓存只读冲突" in w for w in res.warnings))

        # 目录型硬链中途失败: .bak-* 回滚恢复原 dst 内容
        self.assertTrue(common.promote_or_link_tools(self.clone, cache).ok)
        other = make_clone(self.work, self.origin, "clone2")
        self._mk_tools(other, b"vnu-v1", b"pkg-v1")
        real_link = os.link

        def flaky_link(src, dst):
            if "node_modules" in str(dst):
                raise OSError("link denied")
            return real_link(src, dst)

        with mock.patch.object(common.os, "link", side_effect=flaky_link):
            res2 = common.promote_or_link_tools(other, cache)
        self.assertFalse(res2.ok)
        self.assertTrue(any("建立硬链失败 node_modules" in w for w in res2.warnings))
        self.assertEqual((other / "node_modules" / "pkg" / "index.js").read_bytes(), b"pkg-v1")
        self.assertFalse(list((other / "node_modules").parent.glob(".bak-node_modules-*")))

    def test_cache_lock_conflict_returns_warning(self):
        cache = self.shared / common.TOOL_CACHE_NAME
        self._mk_tools(self.clone, b"vnu-v1", b"pkg-v1")
        held = common.FileLock(cache.parent / ".tool-cache.lock", timeout=0.05)
        held.acquire()
        try:
            res = common.promote_or_link_tools(self.clone, cache, lock_timeout=0.05)
        finally:
            held.release()
        self.assertFalse(res.ok)
        self.assertTrue(any("锁冲突" in w for w in res.warnings))
        self.assertFalse((cache / ".tools" / "vnu.jar").exists())


class DedupHelperTest(_Base):
    """F11/F17/F18: 回滚并发保护、预取失败告警与体积解析边界。"""

    def test_restore_alternates_refuses_concurrent_change(self):
        src = self.clone / ".git" / "objects"
        info_file = src / "info" / "alternates"
        before = ["../../other-objects"]
        info_file.parent.mkdir(parents=True, exist_ok=True)
        info_file.write_text("\n".join(before) + "\n", encoding="utf-8")
        ok, rel = common.write_alternates(src, self.bank / "objects")
        self.assertTrue(ok)
        self.assertNotIn(rel, before)
        self.assertEqual(common.read_alternates(src), [*before, rel])
        # 第三方在回滚前追加一行 -> 拒绝覆盖
        with info_file.open("a", encoding="utf-8", newline="\n") as fh:
            fh.write("../third-party-objects\n")
        self.assertFalse(common.restore_alternates(src, before, rel))
        self.assertEqual(common.read_alternates(src), [*before, rel, "../third-party-objects"])
        self.assertEqual(git(self.clone, "fsck", "--connectivity-only"), "")

    def test_prefetch_from_bank_failure_warns_and_does_not_block(self):
        cmd = mock.Mock(return_value=(1, "", "fatal: prefetch refused"))
        warnings: list[str] = []
        ok = common.prefetch_from_bank(self.clone, self.bank, cmd_runner=cmd, warn=warnings.append)
        self.assertFalse(ok)
        self.assertTrue(any("[WARN] 本地 bank 预取失败" in w for w in warnings))
        self.assertTrue(any("退回普通网络 fetch" in w for w in warnings))
        cmd.assert_called_once_with(
            "-C", str(self.clone), "fetch", str(self.bank), common.LOCAL_PREFETCH_REFSPEC
        )
        self.assert_clone_independent()

    def test_parse_human_bytes_and_count_objects_edge_cases(self):
        for text, expected in (
            ("", 0), ("not-a-size", 0), ("12 bytes + junk", 0),
            ("0 bytes", 0), ("12", 12 * 1024), ("12 KiB", 12 * 1024),
            ("2.00 MiB", 2 * 1024 * 1024), ("1.5 GiB", int(1.5 * 1024 ** 3)),
        ):
            with self.subTest(text=text):
                self.assertEqual(common.parse_human_bytes(text), expected)
        parsed = common.parse_count_objects(
            "count: abc\nin-pack: 12 junk\nsize: 182.50 KiB\n"
            "size_duplicates: 65.00 MiB\nalternate: C:/some/objects\n"
            "size-garbage: 0 bytes\n"
        )
        self.assertEqual(parsed["in_loose"], 0)  # 非整数容忍
        self.assertEqual(parsed["in_pack"], 12)
        self.assertEqual(parsed["size"], int(182.50 * 1024))
        self.assertEqual(parsed["size_duplicate"], int(65.00 * 1024 * 1024))  # 别名
        self.assertNotIn("alternate", parsed)  # alternate 行是路径, 不当体积解析
        self.assertEqual(parsed["size_garbage"], 0)

    def test_parse_count_objects_real_git_output_derives_duplicate_bytes(self):
        """F20: 真实 git 不输出 size-duplicate; 以 size + size-pack 代理本地重复字节。"""
        text = (
            "count: 1\nsize: 182.50 KiB\nin-pack: 12\npacks: 1\nsize-pack: 64.00 MiB\n"
            "prune-packable: 0\ngarbage: 0\nsize-garbage: 0 bytes\n"
            "alternate: C:/volume/.shared/auto-qb.git/objects\n"
        )
        parsed = common.parse_count_objects(text)
        self.assertNotIn("alternate", parsed)
        self.assertEqual(parsed["size_duplicate"], parsed["size"] + parsed["size_pack"])
        self.assertGreaterEqual(parsed["size_duplicate"], common.HEAVY_DUP_BYTES_THRESHOLD)
        explicit = common.parse_count_objects(text + "size-duplicate: 0 bytes\n")
        self.assertEqual(explicit["size_duplicate"], 0)  # 显式字段优先, 不覆盖

    def test_fetch_lock_inner_second_check_dedupes_concurrent_fetch(self):
        """F27: 抢锁后锁内 ls-remote/for-each-ref 与本地一致 -> up-to-date, 零重复 fetch。"""
        remote = common.bank_remote_refs(self.bank)
        remote["refs/heads/remote-ahead"] = "c" * 40
        remote_out = "".join(f"{sha}\t{ref}\n" for ref, sha in remote.items())
        local_out = "".join(f"{sha}\t{ref}\n" for ref, sha in common.bank_local_heads(self.bank).items())
        calls = {"ls": 0, "fetch": 0}

        def cmd_runner(*args, **kwargs):
            if args[0] == "--git-dir" and args[1] == str(self.bank):
                if args[2] == "ls-remote":
                    calls["ls"] += 1
                    return 0, remote_out if calls["ls"] == 1 else local_out, ""
                if args[2] == "fetch":
                    calls["fetch"] += 1
                    return 0, "", ""
            return common.git_cmd(*args, **kwargs)

        ok, status = common.bank_fetch_incremental(
            self.bank, lock_timeout=0.05, cmd_runner=cmd_runner, warn=lambda m: None
        )
        self.assertTrue(ok)
        self.assertEqual(status, "up-to-date")
        self.assertEqual(calls["ls"], 2)
        self.assertEqual(calls["fetch"], 0)


if __name__ == "__main__":
    unittest.main(verbosity=2)
