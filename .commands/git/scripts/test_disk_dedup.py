"""disk-dedup 机制守阵与负向验收 (计划 26-12-23-2004 步骤 3-4, D10/D15/D16/D19-D22)。

全部在 TemporaryDirectory 夹具内运行: 网络侧 bank fetch / 本地预取与 repack/fsck 失败走
fake git 接缝, 真实本地 git 只用于验证 alternates/repack/fsck/state 副作用; 不联网、
不碰真实仓库与 backup.bankPath、不 taskkill。

## 测试计划
- FetchAndPrefetchTest  只增 fetch 不删分支/快照、ls-remote 去重、锁冲突、失败静默、本地预取专用 ref 与顺序
- OnboardTransactionTest 保底失败拒绝迁移、repack/fsck 失败仅回滚本工具 alternates 行、成功幂等、相对路径与 onboarded
- HeavyTierTest         7d / 64 MiB 阈值边界、重型 repack -a -d -l -> fsck -> count-objects、失败不推进档位
- HeavyReclaimTest     D15/D21 重型档 backup.py --reclaim 顺序/失败不推进/隔离守卫、D20 无 bank 跳过、opt-in 不变
- DegradedTest          D20 无银行独立工作、D16 已并入后银行不可达告警并停维护不拆 alternates
- ParseTest             git count-objects -vH 人读体积解析与中量指纹

逐用例清单 (与 def test_* 逐条对账):
- test_backup_failure_refuses_migration_and_preserves_full_clone: 保底失败拒绝迁移并保留完整 clone
- test_backup_reclaim_remains_opt_in: backup.py 默认 opt-in 语义不变, 仅显式 --reclaim 回收
- test_bank_fingerprint_changes_with_heads_and_triggers_next_sync: bank heads 变化触发下次同步
- test_cli_apply_success_and_backup_guarantee_failure: CLI --apply 成功与保底失败路径
- test_cli_from_sync_pre_with_and_without_backup_ok_and_post: CLI --from-sync pre/post 与 --backup-ok 分流
- test_cli_no_args_errors_and_safety_is_readonly: CLI 无参报错且 safety 只读
- test_existing_rel_without_onboarded_flag_retries_transaction: 既有 alternates 缺 onboarded 标记重试事务
- test_fetch_degraded_after_onboarding_d16: 并入后 bank 降级按 D16 停维护不拆链
- test_fetch_degraded_before_onboarding_d20: 并入前 bank 降级按 D20 跳过借用
- test_fetch_failure_is_silent_and_does_not_advance: fetch 失败静默且不推进档位
- test_fetch_lock_conflict_backs_off: fetch 锁冲突退避
- test_fingerprint_recomputed_after_fetch_not_stale: fetch 后重算指纹不陈旧
- test_fsck_failure_rolls_back_alternates_and_does_not_advance_state: repack 前 fsck 失败回滚且不推进状态
- test_heavy_count_objects_verification_failure_does_not_advance: 重型 count-objects 验活失败不推进
- test_heavy_no_bank_d20_skips_repack_l_and_reclaim: D20 无 bank 重型档跳过 repack -l 与 --reclaim
- test_heavy_no_bank_d20_warns_only_when_due: D20 无 bank 仅重型档到期时告警累计, 未到阈值静默跳过 (F8)
- test_heavy_reclaim_real_backup_script_gc_on_relative_backup_bank: 真 backup.py --reclaim 端到端对相对隔离 backup-bank 执行 gc, objects-bank 不受影响 (F13)
- test_heavy_noop_when_below_threshold: 低于重型阈值 no-op
- test_heavy_reclaim_called_after_repack_fsck_and_count_objects: 重型档 repack/fsck/count-objects 后调 backup.py --reclaim
- test_heavy_reclaim_failure_warns_and_does_not_advance_state: --reclaim 失败告警累计且不推进 heavy.last_run (含 OSError, F8)
- test_heavy_reclaim_missing_backup_script_warns_and_does_not_advance: 缺 backup.py 告警不推进且不启子进程 (F7)
- test_heavy_reclaim_passes_cwd_base_for_relative_backup_path: 相对 backup.bankPath 守卫与子进程 cwd 同以 base 为准, 且子进程 timeout 等于 DEFAULT_GIT_TIMEOUT (F4/F12)
- test_heavy_reclaim_rejects_backup_path_inside_clone: backup.bankPath 落在 clone 内拒绝 --reclaim
- test_heavy_reclaim_rejects_objects_bank_ancestor_and_objects_dir: objects-bank 祖先目录与 objects 子目录反向包含拒绝 (F10)
- test_heavy_reclaim_rejects_other_clones_objects_bank: 同卷其它 clone 的 objects-bank 及身份标记裸库拒绝 (F5)
- test_heavy_reclaim_rejects_tilde_alias_of_objects_bank: ~ 展开指向 objects-bank 的 backup.bankPath 拒绝 --reclaim (F2)
- test_heavy_reclaim_rejects_symlink_to_objects_bank: 符号链接指向 objects-bank 的 backup.bankPath 拒绝 --reclaim (F2)
- test_heavy_reclaim_run_post_sync_rejects_objects_bank_alias: run_post_sync 端到端拒绝 ~ 别名指向 objects-bank 的 backup.bankPath (F5)
- test_heavy_reclaim_skipped_without_backup_bank_path: 未配置 backup.bankPath 时 --reclaim no-op
- test_heavy_post_repack_fsck_failure_does_not_advance: 重型 repack 后 fsck 失败不推进
- test_heavy_repack_failure_does_not_advance_state: 重型 repack 失败不推进档位
- test_heavy_threshold_boundary_triggers_repack_and_updates_state: 重型阈值触发 repack 并更新状态
- test_ls_remote_up_to_date_skips_fetch: ls-remote 最新跳过 fetch
- test_medium_fingerprint_and_heavy_threshold_boundary: 中量指纹与重型阈值边界
- test_missing_backup_script_rejected: backup.py 缺失拒绝
- test_no_bank_works_independently_d20: D20 无 bank 独立工作
- test_non_clone_and_missing_config_rejected: 非 clone 与缺 local config 拒绝
- test_onboarded_bank_unreachable_stops_maintenance_without_removing_alternates_d16: D16 已并入后 bank 不可达停维护不拆链
- test_only_add_fetch_never_prunes_snapshots_or_local_branches: 只增 fetch 不 prune 快照或本地分支
- test_only_subprocess_rc_zero_passes: 仅子进程 rc=0 通过
- test_parse_count_objects_human_and_plain: count-objects 人读与纯数字解析
- test_post_onboarded_bank_unreachable_stops_without_removing_alternates: post 已并入 bank 不可达停维护不拆链
- test_post_repack_fsck_failure_keeps_alternates_to_avoid_corruption: repack 后 fsck 失败保留 alternates 防损坏
- test_post_sync_heavy_lock_conflict_does_not_advance: post 重型锁冲突不推进状态且不调 --reclaim (F9)
- test_pre_and_post_state_lock_conflict_does_not_advance: pre/post 状态锁冲突不推进档位
- test_pre_sync_fixed_order_bank_fetch_then_local_prefetch: pre 固定顺序 bank fetch 后本地预取
- test_pre_sync_run_light_failure_sets_light_error_and_filters_warnings: 轻量失败记错误并过滤告警
- test_pre_sync_run_light_success_cleans_and_counts_only_alerts: 轻量成功清理且仅计告警
- test_pre_sync_with_backup_ok_completes_onboarding_and_state: 保底后 pre 完成并入与状态落盘
- test_prefetch_failure_does_not_advance_medium_fingerprint: 预取失败不推进中量指纹
- test_real_git_count_objects_output_triggers_64mib_heavy_threshold: 真实 git 输出触发 64MiB 重型阈值
- test_relative_recalc_failure_refuses_migration: 相对路径回算失败拒绝迁移
- test_repack_failure_rolls_back_only_added_alternates_line: repack 失败仅回滚本工具 alternates 行
- test_success_writes_relative_alternates_and_is_idempotent: 成功写相对 alternates 且幂等
- test_up_to_date_bank_still_prefetches_and_fingerprint_converges: bank 最新仍预取且指纹收敛
- test_verbose_messages_not_counted_in_alerts: verbose 明细不计入告警
- test_write_alternates_failure_refuses_migration: 写 alternates 失败拒绝迁移
"""
from __future__ import annotations

import contextlib
import datetime as _dt
import importlib.util
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
import uuid
from pathlib import Path
from unittest import mock

_SCRIPTS = Path(__file__).parent
sys.path.insert(0, str(_SCRIPTS))
import test_bank_common as fx  # noqa: E402

_SPEC = importlib.util.spec_from_file_location("autobq_disk_dedup_test", _SCRIPTS / "disk_dedup.py")
dedup = importlib.util.module_from_spec(_SPEC)
sys.modules[_SPEC.name] = dedup
_SPEC.loader.exec_module(dedup)
common = dedup.common


class FakeCmd:
    """按命令前缀脚本化 git 接缝: 命中假响应, 远端命令默认本地离线应答, 其余委托真实本地 git。"""

    def __init__(self, responses=None, bank: Path | None = None, clone: Path | None = None):
        self.bank = str(bank) if bank is not None else ""
        self.clone = str(clone) if clone is not None else ""
        self._real_git_cmd = common.git_cmd  # 固定真 git 接缝, 避免 common.git_cmd 被 patch 时递归
        self.responses: list[tuple[tuple[str, ...], object]] = []
        self.calls: list[tuple[str, ...]] = []
        for key, value in (responses or {}).items():
            parts = tuple(key.split()) if isinstance(key, str) else tuple(key)
            self.responses.append((parts, value))
        self.responses.sort(key=lambda item: len(item[0]), reverse=True)

    def _offline_default(self, tup: tuple[str, ...]):
        """远端 ls-remote / fetch 一律走离线假响应, 绝不触网。"""
        if self.bank and tup[0] == "--git-dir" and tup[1] == self.bank:
            if tup[2] == "ls-remote":
                heads = common.bank_local_heads(self.bank)
                return 0, "".join(f"{sha}\t{ref}\n" for ref, sha in heads.items()), ""
            if tup[2] == "fetch":
                return 0, "", ""
        if self.clone and self.bank and tup[:2] == ("-C", self.clone) and tup[2:4] == ("fetch", self.bank):
            return 0, "", ""
        return None

    def __call__(self, *args, timeout=60):
        tup = tuple(str(a) for a in args)
        self.calls.append(tup)
        for key, value in self.responses:
            if tup[:len(key)] == key:
                if callable(value):
                    return value(tup)
                if isinstance(value, tuple):
                    return value
                return 0, str(value), ""
        offline = self._offline_default(tup)
        if offline is not None:
            return offline
        return self._real_git_cmd(*tup, timeout=timeout)

    def count(self, *prefix: str) -> int:
        need = tuple(prefix)
        return sum(1 for call in self.calls if call[:len(need)] == need)

    def has(self, *prefix: str) -> bool:
        return self.count(*prefix) > 0

    def first(self, *prefix: str) -> tuple[str, ...] | None:
        need = tuple(prefix)
        for call in self.calls:
            if call[:len(need)] == need:
                return call
        return None


class _Base(unittest.TestCase):
    def setUp(self):
        self._td = tempfile.TemporaryDirectory(prefix="autobq-dedup-")
        self.root = Path(self._td.name)
        self.origin = fx.make_origin(self.root)
        self.work = self.root / "work" / "tool"
        self.work.mkdir(parents=True, exist_ok=True)
        self.clone = fx.make_clone(self.work, self.origin)
        self.shared = self.root / "work" / common.SHARED_DIR_NAME
        self.bank = fx.make_bank(self.shared, self.origin)
        self.info = common.discover_bank(self.clone).bank
        self.assertIsNotNone(self.info)
        self.alternates = self.clone / ".git" / "objects" / "info" / "alternates"
        self.state_file = common.state_path_for(self.clone / ".git")
        self.now = _dt.datetime(2026, 12, 23, 12, 0, tzinfo=_dt.timezone.utc)

    def tearDown(self):
        self._td.cleanup()

    def state(self) -> dict:
        return common.load_state(self.state_file)[0]

    def remote_refs(self) -> dict[str, str]:
        return common.bank_remote_refs(self.bank)

    def local_heads(self) -> dict[str, str]:
        return common.bank_local_heads(self.bank)

    def fake_cmd(self, responses=None) -> FakeCmd:
        return FakeCmd(responses, bank=self.bank, clone=self.clone)


class ParseTest(_Base):
    def test_parse_count_objects_human_and_plain(self):
        text = (
            "count: 42\nsize: 182.50 KiB\nin-pack: 79500\npacks: 4\n"
            "size-pack: 107.20 MiB\nprune-packable: 0\ngarbage: 0\nsize-garbage: 0 bytes\n"
            "duplicates: 70000\nsize-duplicate: 70.00 MiB\n"
        )
        parsed = common.parse_count_objects(text)
        self.assertEqual(parsed["in_loose"], 42)
        self.assertEqual(parsed["in_pack"], 79500)
        self.assertEqual(parsed["size_pack"], int(107.20 * 1024 * 1024))
        self.assertEqual(parsed["duplicates"], 70000)
        self.assertEqual(parsed["size_duplicate"], int(70.00 * 1024 * 1024))
        self.assertEqual(common.parse_human_bytes("0 bytes"), 0)
        self.assertEqual(common.parse_human_bytes("1.5 GiB"), int(1.5 * 1024 ** 3))
        self.assertEqual(common.parse_count_objects("")["size_duplicate"], 0)

    def test_medium_fingerprint_and_heavy_threshold_boundary(self):
        state = common.default_state()
        self.assertTrue(common.medium_fingerprint_changed(state, "abc:def"))
        state["medium.last_fingerprint"] = "abc:def"
        self.assertFalse(common.medium_fingerprint_changed(state, "abc:def"))
        self.assertTrue(common.medium_fingerprint_changed(state, "abc:xyz"))
        # 7 天内且重复对象 < 64 MiB -> 节流; >= 64 MiB 或超过 7 天 -> 触发
        state["heavy.last_run"] = common.iso_utc(self.now - _dt.timedelta(days=2))
        self.assertFalse(common.heavy_due(state, self.now, common.HEAVY_DUP_BYTES_THRESHOLD - 1))
        self.assertTrue(common.heavy_due(state, self.now, common.HEAVY_DUP_BYTES_THRESHOLD))
        state["heavy.last_run"] = common.iso_utc(self.now - _dt.timedelta(days=7))
        self.assertTrue(common.heavy_due(state, self.now, 0))


class FetchAndPrefetchTest(_Base):
    def test_ls_remote_up_to_date_skips_fetch(self):
        cmd = self.fake_cmd()
        ok, status = common.bank_fetch_incremental(self.bank, lock_timeout=0.05, cmd_runner=cmd, warn=lambda m: None)
        self.assertTrue(ok)
        self.assertEqual(status, "up-to-date")
        self.assertEqual(cmd.count("--git-dir", str(self.bank), "ls-remote", "origin"), 1)
        self.assertEqual(cmd.count("fetch"), 0)

    def test_only_add_fetch_never_prunes_snapshots_or_local_branches(self):
        # 远端新分支 + 本地独有快照分支; 只增 fetch 必须保留两者
        fx.git_bank(self.bank, "branch", "keep-local-snapshot")
        before = self.local_heads()
        self.assertIn("refs/heads/keep-local-snapshot", before)
        remote = self.remote_refs()
        remote["refs/heads/new-remote"] = "a" * 40
        cmd = self.fake_cmd({
            ("--git-dir", str(self.bank), "ls-remote", "origin"): lambda a: (
                0, "".join(f"{sha}\t{ref}\n" for ref, sha in remote.items()), ""
            ),
        })
        ok, status = common.bank_fetch_incremental(self.bank, lock_timeout=0.05, cmd_runner=cmd, warn=lambda m: None)
        self.assertTrue(ok)
        self.assertEqual(status, "fetched")
        self.assertEqual(cmd.first("--git-dir", str(self.bank), "fetch", "origin"),
                         ("--git-dir", str(self.bank), "fetch", "origin", common.BANK_FETCH_REFSPEC))
        self.assertEqual(cmd.count("prune"), 0)
        self.assertEqual(cmd.count("gc"), 0)
        self.assertEqual(cmd.count("repack"), 0)
        # 本地分支与快照未被删 (fake fetch 不写对象, 仅核对未出现删引用命令)
        self.assertIn("refs/heads/keep-local-snapshot", self.local_heads())
        self.assertEqual(fx.git(self.clone, "fsck", "--connectivity-only"), "")

    def test_fetch_failure_is_silent_and_does_not_advance(self):
        remote = self.remote_refs()
        remote["refs/heads/remote-ahead"] = "b" * 40
        cmd = self.fake_cmd({
            ("--git-dir", str(self.bank), "ls-remote", "origin"): lambda a: (
                0, "".join(f"{sha}\t{ref}\n" for ref, sha in remote.items()), ""
            ),
            ("--git-dir", str(self.bank), "fetch", "origin"): (1, "", "fatal: fetch refused"),
        })
        warnings: list[str] = []
        ok, status = common.bank_fetch_incremental(self.bank, lock_timeout=0.05, cmd_runner=cmd, warn=warnings.append)
        self.assertFalse(ok)
        self.assertEqual(status, "fetch-failed")
        self.assertTrue(any("[WARN]" in w for w in warnings))
        self.assertFalse(common.state_path_for(self.clone / ".git").exists())

    def test_fetch_lock_conflict_backs_off(self):
        remote = self.remote_refs()
        remote["refs/heads/remote-ahead"] = "d" * 40
        cmd = self.fake_cmd({
            ("--git-dir", str(self.bank), "ls-remote", "origin"): lambda a: (
                0, "".join(f"{sha}\t{ref}\n" for ref, sha in remote.items()), ""
            ),
        })
        lock = common.FileLock(self.bank / common.BANK_FETCH_LOCK_NAME, timeout=0.0)
        lock.acquire()
        try:
            warnings: list[str] = []
            ok, status = common.bank_fetch_incremental(
                self.bank, lock_timeout=0.05, cmd_runner=cmd, warn=warnings.append
            )
        finally:
            lock.release()
        self.assertFalse(ok)
        self.assertEqual(status, "locked")
        self.assertEqual(cmd.count("fetch"), 0)
        self.assertTrue(any("[WARN]" in w for w in warnings))

    def test_pre_sync_fixed_order_bank_fetch_then_local_prefetch(self):
        remote = self.remote_refs()
        remote["refs/heads/remote-ahead"] = "c" * 40
        cmd = self.fake_cmd({
            ("--git-dir", str(self.bank), "ls-remote", "origin"): lambda a: (
                0, "".join(f"{sha}\t{ref}\n" for ref, sha in remote.items()), ""
            ),
        })
        warnings: list[str] = []
        # 保底未成功 -> 不写 alternates, 但固定顺序的前两步仍可按序验证
        res = dedup.run_pre_sync(
            self.clone, backup_ok=False, now=self.now, run_light=False,
            cmd_runner=cmd, warn=warnings.append,
        )
        self.assertTrue(res.ok, warnings)
        self.assertEqual(res.bank_fetch_status, "fetched")
        self.assertTrue(res.prefetched)
        self.assertFalse(self.alternates.exists())
        bank_fetch_idx = next(i for i, c in enumerate(cmd.calls) if c[:3] == ("--git-dir", str(self.bank), "fetch"))
        prefetch_idx = next(i for i, c in enumerate(cmd.calls) if c[:2] == ("-C", str(self.clone))
                            and common.LOCAL_PREFETCH_REFSPEC in c)
        self.assertLess(bank_fetch_idx, prefetch_idx)
        self.assertIn(common.LOCAL_PREFETCH_REF, common.LOCAL_PREFETCH_REFSPEC)
        # D22: 判滞后不走 refs/remotes/*; 预取专用 ref 不落入状态指纹
        self.assertGreaterEqual(cmd.count("--git-dir", str(self.bank), "ls-remote"), 1)
        self.assertFalse(any(
            "refs/remotes/" in " ".join(call)
            for call in cmd.calls if call[:2] != ("-C", str(self.clone)) or "fetch" not in call
        ))
        self.assertEqual(self.state()["alternates.onboarded"], False)


class OnboardTransactionTest(_Base):
    def test_backup_failure_refuses_migration_and_preserves_full_clone(self):
        cmd = self.fake_cmd()
        warnings: list[str] = []
        state = common.default_state()
        ok, rel, metrics = dedup.onboard_transaction(
            self.clone, self.info, backup_ok=False, state=state,
            cmd_runner=cmd, warn=warnings.append,
        )
        self.assertFalse(ok)
        self.assertEqual(rel, "")
        self.assertFalse(self.alternates.exists())
        self.assertFalse(state["alternates.onboarded"])
        self.assertEqual(cmd.count("repack"), 0)
        self.assertTrue(any("[WARN]" in w for w in warnings))
        self.assertEqual(fx.git(self.clone, "fsck", "--connectivity-only"), "")

    def test_repack_failure_rolls_back_only_added_alternates_line(self):
        other = self.root / "other-objects"
        other.mkdir()
        pre_existing = "../other-objects"
        self.alternates.parent.mkdir(parents=True, exist_ok=True)
        self.alternates.write_text(pre_existing + "\n", encoding="utf-8")
        cmd = self.fake_cmd({("-C", str(self.clone), "repack"): (1, "", "fatal: repack boom")})
        warnings: list[str] = []
        state = common.default_state()
        ok, _rel, _metrics = dedup.onboard_transaction(
            self.clone, self.info, backup_ok=True, state=state,
            cmd_runner=cmd, warn=warnings.append,
        )
        self.assertFalse(ok)
        self.assertEqual(self.alternates.read_text(encoding="utf-8").strip(), pre_existing)
        self.assertFalse(state["alternates.onboarded"])
        self.assertTrue(any("回滚" in w for w in warnings))
        self.assertEqual(fx.git(self.clone, "fsck", "--connectivity-only"), "")

    def test_fsck_failure_rolls_back_alternates_and_does_not_advance_state(self):
        cmd = self.fake_cmd({("-C", str(self.clone), "fsck"): (1, "", "fatal: missing object")})
        warnings: list[str] = []
        state = common.default_state()
        ok, _rel, _metrics = dedup.onboard_transaction(
            self.clone, self.info, backup_ok=True, state=state,
            cmd_runner=cmd, warn=warnings.append,
        )
        self.assertFalse(ok)
        self.assertFalse(self.alternates.exists())
        self.assertFalse(state["alternates.onboarded"])
        self.assertTrue(any("[WARN]" in w for w in warnings))
        self.assertEqual(fx.git(self.clone, "fsck", "--connectivity-only"), "")

    def test_post_repack_fsck_failure_keeps_alternates_to_avoid_corruption(self):
        seen = {"fsck": 0}

        def _fsck(_argv):
            seen["fsck"] += 1
            if seen["fsck"] == 1:
                return 0, "", ""
            return 1, "", "fatal: missing object after repack"

        cmd = self.fake_cmd({("-C", str(self.clone), "fsck"): _fsck})
        warnings: list[str] = []
        state = common.default_state()
        ok, _rel, _metrics = dedup.onboard_transaction(
            self.clone, self.info, backup_ok=True, state=state,
            cmd_runner=cmd, warn=warnings.append,
        )
        self.assertFalse(ok)
        self.assertFalse(state["alternates.onboarded"])
        self.assertTrue(self.alternates.is_file(), "repack 已丢重复副本, 不得删 alternates 造成损坏")
        self.assertTrue(any("保留 alternates 防损坏" in w for w in warnings))

    def test_success_writes_relative_alternates_and_is_idempotent(self):
        cmd = self.fake_cmd()
        warnings: list[str] = []
        state = common.default_state()
        ok, rel, metrics = dedup.onboard_transaction(
            self.clone, self.info, backup_ok=True, state=state,
            cmd_runner=cmd, warn=warnings.append,
        )
        self.assertTrue(ok, warnings)
        self.assertTrue(state["alternates.onboarded"])
        self.assertFalse(os.path.isabs(rel))
        self.assertEqual(self.alternates.read_text(encoding="utf-8").strip(), rel)
        self.assertTrue(common.verify_alternates_roundtrip(self.clone / ".git" / "objects", self.bank / "objects", rel))
        self.assertTrue(metrics)
        self.assertEqual(fx.git(self.clone, "fsck", "--connectivity-only"), "")

        # 幂等: 已并入后 no-op, 不再跑 repack
        before_state = dict(state)
        repacks_before = cmd.count("-C", str(self.clone), "repack")
        ok2, rel2, _ = dedup.onboard_transaction(
            self.clone, self.info, backup_ok=True, state=state,
            cmd_runner=cmd, warn=warnings.append,
        )
        self.assertTrue(ok2)
        self.assertEqual(rel2, rel)
        self.assertEqual(state, before_state)
        self.assertEqual(cmd.count("-C", str(self.clone), "repack"), repacks_before)

    def test_pre_sync_with_backup_ok_completes_onboarding_and_state(self):
        cmd = self.fake_cmd()
        warnings: list[str] = []
        res = dedup.run_pre_sync(
            self.clone, backup_ok=True, now=self.now, run_light=False, cmd_runner=cmd, warn=warnings.append
        )
        self.assertTrue(res.ok, warnings)
        self.assertTrue(res.onboarded)
        self.assertTrue(self.state()["alternates.onboarded"])
        self.assertTrue(self.state()["medium.last_fingerprint"])
        self.assertTrue(res.state_written)
        # F28: 并入事务成功时同步写 heavy.last_run 与 heavy.dup_bytes_snapshot, 避免同轮重复 repack
        self.assertEqual(self.state()["heavy.last_run"], common.iso_utc(self.now))
        metrics = dedup.count_objects(self.clone, self.fake_cmd())
        self.assertEqual(self.state()["heavy.dup_bytes_snapshot"], metrics["size_duplicate"])
        self.assertEqual(res.after["size_duplicate"], metrics["size_duplicate"])
        self.assertEqual(fx.git(self.clone, "fsck", "--connectivity-only"), "")


class HeavyTierTest(_Base):
    def test_heavy_threshold_boundary_triggers_repack_and_updates_state(self):
        state = common.default_state()
        state["heavy.last_run"] = common.iso_utc(self.now - _dt.timedelta(days=1))
        common.write_state(self.state_file, state)
        low = (
            "count: 1\nsize: 4 KiB\nin-pack: 10\npacks: 1\nsize-pack: 1.00 MiB\n"
            "duplicates: 10\nsize-duplicate: 63.99 MiB\n"
        )
        cap = self.fake_cmd({("-C", str(self.clone), "count-objects"): (0, low, "")})
        res = dedup.run_post_sync(self.clone, now=self.now, cmd_runner=cap, warn=lambda m: None)
        self.assertFalse(res.heavy_ran)
        self.assertEqual(cap.count("repack"), 0)
        self.assertEqual(self.state()["heavy.last_run"], state["heavy.last_run"])

        high = low.replace("63.99 MiB", "64.00 MiB")
        cap2 = self.fake_cmd({("-C", str(self.clone), "count-objects"): (0, high, "")})
        res2 = dedup.run_post_sync(self.clone, now=self.now, cmd_runner=cap2, warn=lambda m: None)
        self.assertTrue(res2.heavy_ran)
        self.assertTrue(res2.repacked and res2.fsck_ok)
        self.assertEqual(cap2.first("-C", str(self.clone), "repack"),
                         ("-C", str(self.clone), "repack", "-a", "-d", "-l"))
        self.assertEqual(cap2.first("-C", str(self.clone), "fsck"),
                         ("-C", str(self.clone), "fsck", "--connectivity-only"))
        self.assertTrue(self.state()["heavy.last_run"])
        self.assertEqual(self.state()["heavy.dup_bytes_snapshot"], int(64.00 * 1024 * 1024))

    def test_heavy_repack_failure_does_not_advance_state(self):
        state = common.default_state()
        common.write_state(self.state_file, state)
        cap = self.fake_cmd({("-C", str(self.clone), "repack"): (1, "", "fatal: disk full")})
        warnings: list[str] = []
        res = dedup.run_post_sync(self.clone, now=self.now, force=True, cmd_runner=cap, warn=warnings.append)
        self.assertFalse(res.ok)
        self.assertEqual(self.state()["heavy.last_run"], "")
        self.assertTrue(any("[WARN]" in w for w in warnings))
        # F21: post 阶段真实告警仍须累计, 但不推进分档键
        self.assertTrue(res.state_written)
        self.assertEqual(self.state()["alerts.count"], dedup._alert_count(warnings))


class DegradedTest(_Base):
    def test_no_bank_works_independently_d20(self):
        outside = fx.make_clone(self.root / "outside", self.origin)
        cmd = self.fake_cmd()
        warnings: list[str] = []
        res = dedup.run_pre_sync(outside, backup_ok=True, now=self.now, run_light=False,
                                 cmd_runner=cmd, warn=warnings.append)
        self.assertTrue(res.ok, "D20 无银行时 clone 仍完整独立工作")
        self.assertIsNone(res.bank)
        self.assertTrue(any("[WARN]" in w for w in warnings))
        self.assertFalse((outside / ".git" / "objects" / "info" / "alternates").exists())
        self.assertEqual(fx.git(outside, "fsck", "--connectivity-only"), "")
        self.assertEqual(cmd.count("fetch"), 0)

    def test_onboarded_bank_unreachable_stops_maintenance_without_removing_alternates_d16(self):
        cmd = self.fake_cmd()
        dedup.run_pre_sync(self.clone, backup_ok=True, now=self.now, run_light=False,
                           cmd_runner=cmd, warn=lambda m: None)
        self.assertTrue(self.state()["alternates.onboarded"])
        alternates_before = self.alternates.read_bytes()
        state_before = self.state_file.read_bytes()
        # 破坏 bank 身份 -> 发现失败 (D16 已并入后不可达/不合规)
        (self.shared / common.DO_NOT_DELETE_NAME).unlink()
        warnings: list[str] = []
        cap = self.fake_cmd()
        res = dedup.run_pre_sync(self.clone, backup_ok=True, now=self.now, run_light=False,
                                 cmd_runner=cap, warn=warnings.append)
        self.assertFalse(res.ok)
        self.assertTrue(any("停止自动维护" in w for w in warnings))
        self.assertEqual(self.alternates.read_bytes(), alternates_before)
        # F6: 提前返回仍须累计告警数, 但不推进任何分档状态键
        state_after = json.loads(self.state_file.read_text(encoding="utf-8"))
        state_before_data = json.loads(state_before.decode("utf-8"))
        for key in ("alternates.onboarded", "medium.last_fingerprint", "heavy.last_run", "light.last_run"):
            self.assertEqual(state_after[key], state_before_data[key])
        self.assertEqual(state_after["alerts.count"], state_before_data["alerts.count"] + 1)
        self.assertEqual(cap.count("repack"), 0)
        fx.git(self.clone, "fsck", "--connectivity-only")  # 仅验证 rc=0 (dangling 提示属正常)
        self.assertEqual(fx.git(self.clone, "rev-parse", "--is-inside-work-tree"), "true")


class FingerprintAndAlertTest(_Base):
    """F1/F5/F6: 预取失败不推进指纹、verbose 不计告警、提前返回仍计告警。"""

    def test_prefetch_failure_does_not_advance_medium_fingerprint(self):
        remote = self.remote_refs()
        remote["refs/heads/remote-ahead"] = "e" * 40
        ahead = lambda a: (0, "".join(f"{sha}\t{ref}\n" for ref, sha in remote.items()), "")
        cmd = self.fake_cmd({
            ("--git-dir", str(self.bank), "ls-remote", "origin"): ahead,
            ("-C", str(self.clone), "fetch", str(self.bank)): (1, "", "fatal: prefetch refused"),
        })
        warnings: list[str] = []
        res = dedup.run_pre_sync(
            self.clone, backup_ok=False, now=self.now, run_light=False,
            cmd_runner=cmd, warn=warnings.append,
        )
        self.assertTrue(res.ok, warnings)
        self.assertEqual(res.bank_fetch_status, "fetched")
        self.assertFalse(res.prefetched)
        self.assertEqual(self.state()["medium.last_fingerprint"], "")
        self.assertTrue(any("[WARN] 本地 bank 预取失败" in w for w in warnings))
        self.assertEqual(self.state()["alerts.count"], dedup._alert_count(warnings))

        # 下轮同指纹仍会重试预取; 成功后才推进指纹
        cmd2 = self.fake_cmd({("--git-dir", str(self.bank), "ls-remote", "origin"): ahead})
        res2 = dedup.run_pre_sync(
            self.clone, backup_ok=False, now=self.now, run_light=False,
            cmd_runner=cmd2, warn=lambda m: None,
        )
        self.assertTrue(res2.prefetched)
        self.assertTrue(self.state()["medium.last_fingerprint"])

    def test_verbose_messages_not_counted_in_alerts(self):
        cmd = self.fake_cmd()
        res = dedup.run_pre_sync(
            self.clone, backup_ok=True, now=self.now, run_light=False,
            cmd_runner=cmd, warn=lambda m: None,
        )
        self.assertTrue(res.ok and res.onboarded)
        self.assertEqual(self.state()["alerts.count"], 0)
        # 指纹命中 + 已并入 + 重型档未到阈值: 仅 verbose 明细, 不进 alerts.count
        state = self.state()
        state["heavy.last_run"] = dedup.common.iso_utc(self.now)
        dedup.common.write_state(self.state_file, state)
        warnings: list[str] = []
        res2 = dedup.run_pre_sync(
            self.clone, backup_ok=True, now=self.now, run_light=False,
            cmd_runner=self.fake_cmd(), warn=warnings.append, verbose=True,
        )
        self.assertTrue(res2.ok)
        self.assertTrue(any("[disk-dedup]" in w for w in warnings))
        self.assertEqual(dedup._alert_count(warnings), 0)
        self.assertEqual(self.state()["alerts.count"], 0)
        low = (
            "count: 1\nsize: 4 KiB\nin-pack: 10\npacks: 1\nsize-pack: 1.00 MiB\n"
            "duplicates: 10\nsize-duplicate: 0 bytes\n"
        )
        post_warnings: list[str] = []
        res3 = dedup.run_post_sync(
            self.clone, now=self.now, cmd_runner=self.fake_cmd({
                ("-C", str(self.clone), "count-objects"): (0, low, ""),
            }), warn=post_warnings.append, verbose=True,
        )
        self.assertTrue(res3.ok)
        self.assertFalse(res3.heavy_ran)
        self.assertTrue(any("[disk-dedup] 重型档未到阈值" in w for w in post_warnings))
        self.assertEqual(self.state()["alerts.count"], 0)


class DegradedBranchTest(_Base):
    """F10: D16/D20 中量档只增 fetch 失败/不可达/锁冲突, onboarded 两路均停维护且状态不推进。"""

    def _status_cmd(self, status: str):
        remote = self.remote_refs()
        remote["refs/heads/remote-ahead"] = "f" * 40
        ahead = lambda a: (0, "".join(f"{sha}\t{ref}\n" for ref, sha in remote.items()), "")
        if status == "unreachable":
            return self.fake_cmd({("--git-dir", str(self.bank), "ls-remote", "origin"): (1, "", "fatal: down")}), None
        if status == "fetch-failed":
            return self.fake_cmd({
                ("--git-dir", str(self.bank), "ls-remote", "origin"): ahead,
                ("--git-dir", str(self.bank), "fetch", "origin"): (1, "", "fatal: fetch refused"),
            }), None
        lock = common.FileLock(self.bank / common.BANK_FETCH_LOCK_NAME, timeout=0.0)
        lock.acquire()
        return self.fake_cmd({("--git-dir", str(self.bank), "ls-remote", "origin"): ahead}), lock

    def _assert_tier_unchanged(self, before: dict):
        after = self.state()
        for key in ("alternates.onboarded", "medium.last_fingerprint", "heavy.last_run",
                    "heavy.dup_bytes_snapshot", "light.last_run"):
            self.assertEqual(after[key], before[key], key)
        return after

    def test_fetch_degraded_before_onboarding_d20(self):
        before = common.default_state()
        for status in ("unreachable", "fetch-failed", "locked"):
            with self.subTest(status=status):
                cmd, lock = self._status_cmd(status)
                warnings: list[str] = []
                try:
                    res = dedup.run_pre_sync(
                        self.clone, backup_ok=True, now=self.now, run_light=False, force=True,
                        cmd_runner=cmd, warn=warnings.append,
                    )
                finally:
                    if lock is not None:
                        lock.release()
                self.assertTrue(res.ok, warnings)
                self.assertEqual(res.bank_fetch_status, status)
                self.assertFalse(res.prefetched)
                self.assertFalse(res.onboarded)
                self.assertTrue(any("跳过本地预取与 alternates (D20)" in w for w in warnings))
                self.assertFalse(self.alternates.exists())
                self.assertEqual(cmd.count("-C", str(self.clone), "fetch", str(self.bank),
                                           common.LOCAL_PREFETCH_REFSPEC), 0)
                self.assertEqual(cmd.count("repack"), 0)
                before["alerts.count"] += dedup._alert_count(warnings)
                self.assertEqual(self._assert_tier_unchanged(before)["alerts.count"], before["alerts.count"])
                before = self.state()

    def test_fetch_degraded_after_onboarding_d16(self):
        dedup.run_pre_sync(
            self.clone, backup_ok=True, now=self.now, run_light=False,
            cmd_runner=self.fake_cmd(), warn=lambda m: None,
        )
        self.assertTrue(self.state()["alternates.onboarded"])
        alternates_before = self.alternates.read_bytes()
        before = self.state()
        for status in ("unreachable", "fetch-failed", "locked"):
            with self.subTest(status=status):
                cmd, lock = self._status_cmd(status)
                warnings: list[str] = []
                try:
                    res = dedup.run_pre_sync(
                        self.clone, backup_ok=True, now=self.now, run_light=False, force=True,
                        cmd_runner=cmd, warn=warnings.append,
                    )
                finally:
                    if lock is not None:
                        lock.release()
                self.assertFalse(res.ok)
                self.assertEqual(res.bank_fetch_status, status)
                self.assertFalse(res.prefetched)
                self.assertTrue(any("停止自动维护并告警 (D16)" in w for w in warnings))
                self.assertEqual(self.alternates.read_bytes(), alternates_before)
                self.assertEqual(cmd.count("-C", str(self.clone), "fetch", str(self.bank),
                                           common.LOCAL_PREFETCH_REFSPEC), 0)
                self.assertEqual(cmd.count("repack"), 0)
                before["alerts.count"] += dedup._alert_count(warnings)
                self.assertEqual(self._assert_tier_unchanged(before)["alerts.count"], before["alerts.count"])
                before = self.state()


class LockAndLightIntegrationTest(_Base):
    """F12/F13: state/heavy 锁冲突与 run_light=True 轻量档集成及 [WARN] 过滤。"""

    def test_pre_and_post_state_lock_conflict_does_not_advance(self):
        lock = common.state_lock_for(self.clone / ".git", timeout=0.05)
        lock.acquire()
        try:
            cmd1 = self.fake_cmd()
            warnings1: list[str] = []
            pre = dedup.run_pre_sync(
                self.clone, backup_ok=True, now=self.now, run_light=False,
                cmd_runner=cmd1, warn=warnings1.append,
            )
            cmd2 = self.fake_cmd()
            warnings2: list[str] = []
            post = dedup.run_post_sync(
                self.clone, now=self.now, cmd_runner=cmd2, warn=warnings2.append,
            )
        finally:
            lock.release()
        for res, cmd, warnings in ((pre, cmd1, warnings1), (post, cmd2, warnings2)):
            self.assertFalse(res.ok)
            self.assertTrue(res.state_lock_conflict)
            self.assertFalse(res.state_written)
            self.assertTrue(any("state_file 锁冲突" in w for w in warnings))
            self.assertEqual(cmd.count("repack"), 0)
        self.assertFalse(self.state_file.exists())
        self.assertFalse(self.alternates.exists())

    def test_post_sync_heavy_lock_conflict_does_not_advance(self):
        # F9: 备齐 backup.py 与 backup.bankPath, 用 spy 断言锁冲突时不触发 --reclaim
        scripts = self.clone / ".commands" / "git" / "scripts"
        scripts.mkdir(parents=True, exist_ok=True)
        (scripts / "backup.py").write_text("raise SystemExit(0)\n", encoding="utf-8")
        backup_path = self.root / "backup-bank.git"
        fx.git(self.root, "init", "--bare", str(backup_path))
        fx.git(self.clone, "config", "--local", "backup.bankPath", str(backup_path))
        called: list[tuple] = []
        reclaim = lambda *a, **k: (called.append(a), mock.Mock(returncode=0))[1]
        heavy_lock = common.FileLock(self.clone / ".git" / common.HEAVY_LOCK_NAME, timeout=0.0)
        heavy_lock.acquire()
        try:
            cmd = self.fake_cmd()
            warnings: list[str] = []
            res = dedup.run_post_sync(
                self.clone, now=self.now, force=True, cmd_runner=cmd, warn=warnings.append,
                reclaim_runner=reclaim,
            )
        finally:
            heavy_lock.release()
        self.assertFalse(res.ok)
        self.assertFalse(res.heavy_ran)
        self.assertEqual(cmd.count("repack"), 0)
        self.assertEqual(called, [])
        self.assertTrue(any("重型档锁冲突" in w for w in warnings))
        # F21: post 锁冲突告警累计到 state, 但不推进任何分档键
        self.assertEqual(self.state()["alerts.count"], dedup._alert_count(warnings))
        self.assertEqual(self.state()["heavy.last_run"], "")

    def test_pre_sync_run_light_success_cleans_and_counts_only_alerts(self):
        (self.clone / "__pycache__").mkdir(exist_ok=True)
        (self.clone / "__pycache__" / "a.pyc.123").write_bytes(b"orphan")
        warnings: list[str] = []
        res = dedup.run_pre_sync(
            self.clone, backup_ok=True, now=self.now, run_light=True,
            active_process_check=lambda: (),
            cmd_runner=self.fake_cmd(), warn=warnings.append, verbose=True,
        )
        self.assertTrue(res.ok, warnings)
        self.assertFalse(res.light_error)
        self.assertFalse((self.clone / "__pycache__").exists())
        self.assertTrue(self.state()["light.last_run"])
        # 次轮指纹命中 + 已并入 + verbose: 明细进 warnings 但不计 alerts.count
        warnings2: list[str] = []
        res2 = dedup.run_pre_sync(
            self.clone, backup_ok=True, now=self.now, run_light=True,
            active_process_check=lambda: (),
            cmd_runner=self.fake_cmd(), warn=warnings2.append, verbose=True,
        )
        self.assertTrue(res2.ok and not res2.light_error)
        self.assertTrue(any("[disk-dedup]" in w for w in warnings2))
        self.assertEqual(dedup._alert_count(warnings2), 0)
        self.assertEqual(self.state()["alerts.count"], dedup._alert_count(warnings))

    def test_pre_sync_run_light_failure_sets_light_error_and_filters_warnings(self):
        def failing_light(*_args, **kwargs):
            kwargs["warn"]("[WARN] 轻量档模拟失败")
            kwargs["warn"]("[hygiene-tool] verbose 明细")
            return False

        warnings: list[str] = []
        with mock.patch.object(dedup, "_run_light", side_effect=failing_light):
            res = dedup.run_pre_sync(
                self.clone, backup_ok=True, now=self.now, run_light=True,
                cmd_runner=self.fake_cmd(), warn=warnings.append,
            )
        self.assertTrue(res.light_error)
        self.assertTrue(res.ok)
        self.assertTrue(any("[WARN] 轻量档模拟失败" in w for w in warnings))
        self.assertFalse(any("verbose 明细" in w for w in warnings))

        # 真实 hygiene.run_hygiene 锁冲突也应显性传导为 light_error
        lock = common.state_lock_for(self.clone / ".git", timeout=0.05)
        lock.acquire()
        try:
            warnings2: list[str] = []
            res2 = dedup.run_pre_sync(
                self.clone, backup_ok=True, now=self.now, run_light=True, lock_timeout=0.05,
                active_process_check=lambda: (),
                cmd_runner=self.fake_cmd(), warn=warnings2.append,
            )
        finally:
            lock.release()
        self.assertTrue(res2.light_error)
        self.assertFalse(res2.ok)
        self.assertTrue(res2.state_lock_conflict)
        self.assertTrue(any("[WARN] state_file 锁冲突" in w for w in warnings2))


class OnboardBranchesTest(_Base):
    """F14: alternates_relative 失败、已有 rel 未标 onboarded、write_alternates 失败。"""

    def test_relative_recalc_failure_refuses_migration(self):
        with mock.patch.object(dedup.common, "alternates_relative", return_value=None):
            warnings: list[str] = []
            ok, rel, metrics = dedup.onboard_transaction(
                self.clone, self.info, backup_ok=True, state=common.default_state(),
                cmd_runner=self.fake_cmd(), warn=warnings.append,
            )
        self.assertFalse(ok)
        self.assertEqual(rel, "")
        self.assertEqual(metrics, {})
        self.assertFalse(self.alternates.exists())
        self.assertTrue(any("相对路径回算失败或跨卷" in w for w in warnings))

    def test_existing_rel_without_onboarded_flag_retries_transaction(self):
        rel = common.alternates_relative(self.clone / ".git" / "objects", self.bank / "objects")
        assert rel is not None
        self.alternates.parent.mkdir(parents=True, exist_ok=True)
        self.alternates.write_text(rel + "\n", encoding="utf-8")
        state = common.default_state()
        ok, written, metrics = dedup.onboard_transaction(
            self.clone, self.info, backup_ok=True, state=state,
            cmd_runner=self.fake_cmd(), warn=lambda m: None,
        )
        self.assertTrue(ok)
        self.assertEqual(written, rel)
        self.assertTrue(metrics)
        self.assertTrue(state["alternates.onboarded"])
        self.assertEqual(self.alternates.read_text(encoding="utf-8").strip(), rel)
        self.assertEqual(fx.git(self.clone, "fsck", "--connectivity-only"), "")

    def test_write_alternates_failure_refuses_migration(self):
        with mock.patch.object(dedup.common, "write_alternates", return_value=(False, "测试写入失败")):
            cmd = self.fake_cmd()
            warnings: list[str] = []
            state = common.default_state()
            ok, rel, _metrics = dedup.onboard_transaction(
                self.clone, self.info, backup_ok=True, state=state,
                cmd_runner=cmd, warn=warnings.append,
            )
        self.assertFalse(ok)
        self.assertEqual(rel, "")
        self.assertFalse(state["alternates.onboarded"])
        self.assertEqual(cmd.count("repack"), 0)
        self.assertTrue(any("测试写入失败" in w for w in warnings))
        self.assertFalse(self.alternates.exists())


class HeavyBranchesTest(_Base):
    """F15: 重型档未到阈值 no-op、repack 后 fsck 失败、count-objects 验活失败。"""

    def test_heavy_noop_when_below_threshold(self):
        state = common.default_state()
        state["heavy.last_run"] = dedup.common.iso_utc(self.now - _dt.timedelta(days=1))
        dedup.common.write_state(self.state_file, state)
        low = (
            "count: 1\nsize: 4 KiB\nin-pack: 10\npacks: 1\nsize-pack: 1.00 MiB\n"
            "duplicates: 10\nsize-duplicate: 63.99 MiB\n"
        )
        cmd = self.fake_cmd({("-C", str(self.clone), "count-objects"): (0, low, "")})
        warnings: list[str] = []
        res = dedup.run_post_sync(
            self.clone, now=self.now, cmd_runner=cmd, warn=warnings.append, verbose=True,
        )
        self.assertTrue(res.ok)
        self.assertFalse(res.heavy_ran)
        self.assertFalse(res.state_written)
        self.assertEqual(cmd.count("repack"), 0)
        self.assertEqual(self.state()["heavy.last_run"], state["heavy.last_run"])
        self.assertTrue(any("[disk-dedup] 重型档未到阈值" in w for w in warnings))

    def test_heavy_post_repack_fsck_failure_does_not_advance(self):
        state = common.default_state()
        dedup.common.write_state(self.state_file, state)
        cmd = self.fake_cmd({("-C", str(self.clone), "fsck"): (1, "", "fatal: fsck after repack failed")})
        warnings: list[str] = []
        res = dedup.run_post_sync(
            self.clone, now=self.now, force=True, cmd_runner=cmd, warn=warnings.append,
        )
        self.assertFalse(res.ok)
        self.assertTrue(res.repacked)
        self.assertFalse(res.fsck_ok)
        self.assertFalse(res.heavy_ran)
        self.assertEqual(self.state()["heavy.last_run"], "")
        self.assertEqual(self.state()["alerts.count"], dedup._alert_count(warnings))
        self.assertTrue(any("重型档 fsck --connectivity-only 失败" in w for w in warnings))

    def test_heavy_count_objects_verification_failure_does_not_advance(self):
        state = common.default_state()
        dedup.common.write_state(self.state_file, state)
        cmd = self.fake_cmd({("-C", str(self.clone), "count-objects"): (1, "", "fatal: count-objects failed")})
        warnings: list[str] = []
        res = dedup.run_post_sync(
            self.clone, now=self.now, force=True, cmd_runner=cmd, warn=warnings.append,
        )
        self.assertFalse(res.ok)
        self.assertTrue(res.repacked and res.fsck_ok)
        self.assertFalse(res.heavy_ran)
        self.assertEqual(self.state()["heavy.last_run"], "")
        self.assertEqual(self.state()["alerts.count"], dedup._alert_count(warnings))
        self.assertTrue(any("重型档 count-objects -vH 验活失败" in w for w in warnings))


class HeavyReclaimTest(_Base):
    """D15/D20/D21: 重型档 backup.py --reclaim 调用顺序、失败告警不推进、隔离守卫与无 bank 跳过。"""

    def _install_backup_script(self, rc: int = 0) -> tuple[Path, Path]:
        d = self.clone / ".commands" / "git" / "scripts"
        d.mkdir(parents=True, exist_ok=True)
        backup_py = d / "backup.py"
        backup_py.write_text(f"raise SystemExit({rc})\n", encoding="utf-8")
        backup_path = self.root / "backup-bank.git"
        fx.git(self.root, "init", "--bare", str(backup_path))
        fx.git(self.clone, "config", "--local", "backup.bankPath", str(backup_path))
        return backup_py, backup_path

    def test_heavy_reclaim_called_after_repack_fsck_and_count_objects(self):
        backup_py, backup_path = self._install_backup_script(rc=0)
        common.write_state(self.state_file, common.default_state())
        events: list[str] = []
        cap = self.fake_cmd()

        def cmd(*args, timeout=60):
            tup = tuple(str(a) for a in args)
            if tup[:3] == ("-C", str(self.clone), "repack"):
                events.append("repack")
            elif tup[:3] == ("-C", str(self.clone), "fsck"):
                events.append("fsck")
            elif tup[:3] == ("-C", str(self.clone), "count-objects"):
                events.append("count-objects")
            return cap(*args, timeout=timeout)

        def reclaim(argv, **kwargs):
            events.append(argv)
            return mock.Mock(returncode=0, stdout=b"", stderr=b"")

        warnings: list[str] = []
        res = dedup.run_post_sync(
            self.clone, now=self.now, force=True, cmd_runner=cmd,
            warn=warnings.append, reclaim_runner=reclaim,
        )
        self.assertTrue(res.ok, warnings)
        self.assertTrue(res.heavy_ran and res.reclaimed)
        self.assertEqual(events[:4], ["count-objects", "repack", "fsck", "count-objects"], events)
        self.assertEqual(events[4], [sys.executable, str(backup_py), "--repo", str(self.clone), "--reclaim"], events)
        self.assertEqual(len(events), 5)
        self.assertEqual(fx.git(self.clone, "config", "--local", "--get", "backup.bankPath"),
                         str(backup_path), "重型档不得改写 backup.bankPath")
        self.assertTrue(self.state()["heavy.last_run"])
        self.assertEqual(self.state()["alerts.count"], 0)

    def test_heavy_reclaim_failure_warns_and_does_not_advance_state(self):
        self._install_backup_script(rc=7)

        def make_reclaim(outcome):
            def _run(*args, **kwargs):
                if isinstance(outcome, Exception):
                    raise outcome
                return outcome
            return _run

        for label, outcome in (
            ("rc", mock.Mock(returncode=7, stdout=b"", stderr=b"gc failed")),
            ("timeout", subprocess.TimeoutExpired(["backup.py"], 600)),
            ("oserror", OSError("spawn failed")),  # F8: process_runner 抛 OSError
        ):
            with self.subTest(outcome=label):
                common.write_state(self.state_file, common.default_state())
                warnings: list[str] = []
                res = dedup.run_post_sync(
                    self.clone, now=self.now, force=True, cmd_runner=self.fake_cmd(),
                    warn=warnings.append, reclaim_runner=make_reclaim(outcome),
                )
                self.assertFalse(res.ok)
                self.assertTrue(res.repacked and res.fsck_ok)
                self.assertFalse(res.heavy_ran or res.reclaimed)
                self.assertTrue(any("[WARN]" in w and "--reclaim" in w for w in warnings), warnings)
                self.assertEqual(self.state()["heavy.last_run"], "")
                self.assertEqual(self.state()["alerts.count"], dedup._alert_count(warnings))
                self.assertEqual(self.state()["alerts.count"], 1)

    def test_heavy_reclaim_skipped_without_backup_bank_path(self):
        common.write_state(self.state_file, common.default_state())
        called: list[tuple] = []

        def reclaim(*args, **kwargs):
            called.append(args)
            return mock.Mock(returncode=0)

        res = dedup.run_post_sync(
            self.clone, now=self.now, force=True, cmd_runner=self.fake_cmd(),
            warn=lambda m: None, reclaim_runner=reclaim,
        )
        self.assertTrue(res.ok and res.heavy_ran)
        self.assertFalse(res.reclaimed)
        self.assertEqual(called, [])
        self.assertTrue(self.state()["heavy.last_run"])

    def test_heavy_reclaim_rejects_backup_path_inside_clone(self):
        self._install_backup_script(rc=0)
        called: list[tuple] = []
        reclaim = lambda *a, **k: (called.append(a), mock.Mock(returncode=0))[1]
        fx.git(self.clone, "config", "--local", "backup.bankPath", str(self.clone / ".git"))
        common.write_state(self.state_file, common.default_state())
        warnings: list[str] = []
        res = dedup.run_post_sync(
            self.clone, now=self.now, force=True, cmd_runner=self.fake_cmd(),
            warn=warnings.append, reclaim_runner=reclaim,
        )
        self.assertFalse(res.ok)
        self.assertFalse(res.heavy_ran or res.reclaimed)
        self.assertEqual(called, [])
        self.assertTrue(any("[WARN]" in w and "拒绝 --reclaim" in w for w in warnings), warnings)
        self.assertEqual(self.state()["heavy.last_run"], "")
        self.assertEqual(self.state()["alerts.count"], dedup._alert_count(warnings))

    def _assert_reclaim_rejects_objects_bank_alias(self, backup_value: str, env=None):
        """直接考 reclaim_backup_bank 隔离守卫: 身份守卫会先拒 bank, 因此须显式注入 bank。"""
        self._install_backup_script(rc=0)
        called: list[tuple] = []
        reclaim = lambda *a, **k: (called.append(a), mock.Mock(returncode=0))[1]
        fx.git(self.clone, "config", "--local", "backup.bankPath", backup_value)
        warnings: list[str] = []
        ctx = mock.patch.dict(os.environ, env) if env else contextlib.nullcontext()
        with ctx:
            ok, invoked = dedup.reclaim_backup_bank(
                self.clone, bank=self.info, cmd_runner=self.fake_cmd(),
                warn=warnings.append, process_runner=reclaim,
            )
        self.assertFalse(ok)
        self.assertFalse(invoked)
        self.assertEqual(called, [])
        self.assertTrue(any("objects-bank" in w and "拒绝 --reclaim" in w for w in warnings), warnings)

    def test_heavy_reclaim_rejects_tilde_alias_of_objects_bank(self):
        """F2: ~ 展开后恰为 objects-bank 的 backup.bankPath 不得绕过 D15 隔离守卫。"""
        rel = self.bank.relative_to(self.root).as_posix()
        self._assert_reclaim_rejects_objects_bank_alias(
            "~/" + rel, {"HOME": str(self.root), "USERPROFILE": str(self.root)},
        )

    def test_heavy_reclaim_rejects_symlink_to_objects_bank(self):
        """F2: 符号链接指向 objects-bank 的 backup.bankPath 不得绕过 D15 隔离守卫。"""
        link = self.root / "alias-backup.git"
        try:
            os.symlink(self.bank, link, target_is_directory=True)
        except (OSError, NotImplementedError):
            self.skipTest("当前环境不支持目录符号链接")
        self._assert_reclaim_rejects_objects_bank_alias(str(link))

    def test_heavy_reclaim_rejects_objects_bank_ancestor_and_objects_dir(self):
        """F10: backup.bankPath 为 objects-bank 祖先目录(.shared)或 bank/objects 时反向包含守卫拒绝。"""
        for label, value in (("ancestor", self.shared), ("objects", self.bank / "objects")):
            with self.subTest(label=label):
                self._assert_reclaim_rejects_objects_bank_alias(str(value))

    def test_heavy_reclaim_run_post_sync_rejects_objects_bank_alias(self):
        """F5: run_post_sync 真链路对 ~ 别名指向 objects-bank 的 backup.bankPath 一致拒绝。"""
        self._install_backup_script(rc=0)
        other = fx.make_bank(self.root / "other-work" / common.SHARED_DIR_NAME, self.origin)
        rel = other.relative_to(self.root).as_posix()
        fx.git(self.clone, "config", "--local", "backup.bankPath", "~/" + rel)
        common.write_state(self.state_file, common.default_state())
        called: list[tuple] = []
        reclaim = lambda *a, **k: (called.append(a), mock.Mock(returncode=0))[1]
        warnings: list[str] = []
        with mock.patch.dict(os.environ, {"HOME": str(self.root), "USERPROFILE": str(self.root)}):
            res = dedup.run_post_sync(
                self.clone, now=self.now, force=True, cmd_runner=self.fake_cmd(),
                warn=warnings.append, reclaim_runner=reclaim,
            )
        self.assertFalse(res.ok)
        self.assertFalse(res.heavy_ran or res.reclaimed)
        self.assertEqual(called, [])
        self.assertTrue(any("[WARN]" in w and "objects-bank" in w and "拒绝 --reclaim" in w for w in warnings), warnings)
        self.assertEqual(self.state()["heavy.last_run"], "")
        self.assertEqual(self.state()["alerts.count"], dedup._alert_count(warnings))
        self.assertEqual(self.state()["alerts.count"], 1)

    def test_heavy_reclaim_passes_cwd_base_for_relative_backup_path(self):
        """F4/F12: 隔离守卫按 base 解析相对 backup.bankPath, 子进程 cwd 与 timeout 均钉在 base/基准。"""
        self._install_backup_script(rc=0)
        backup_path = self.root / "backup-bank.git"
        rel = os.path.relpath(backup_path, self.clone).replace("\\", "/")
        fx.git(self.clone, "config", "--local", "backup.bankPath", rel)
        called: list[dict] = []

        def reclaim(argv, **kwargs):
            called.append(kwargs)
            return mock.Mock(returncode=0, stdout=b"", stderr=b"")

        ok, invoked = dedup.reclaim_backup_bank(
            self.clone, bank=self.info, cmd_runner=self.fake_cmd(),
            warn=lambda m: None, process_runner=reclaim,
        )
        self.assertTrue(ok and invoked)
        self.assertEqual(len(called), 1)
        self.assertEqual(called[0].get("cwd"), str(self.clone))
        self.assertEqual(called[0].get("timeout"), dedup.DEFAULT_GIT_TIMEOUT)
        self.assertEqual(common.resolve_backup_bank_path(self.clone, rel), backup_path)

    def test_heavy_reclaim_rejects_other_clones_objects_bank(self):
        """F5: 同卷另一 clone 的 objects-bank 及带身份标记的裸库一律拒绝 --reclaim。"""
        self._install_backup_script(rc=0)
        other_bank = fx.make_bank(self.root / "other-work" / common.SHARED_DIR_NAME, self.origin)
        opaque_gc = self.root / "opaque-gc.git"
        opaque_flag = self.root / "opaque-flag.git"
        fx.git(self.root, "init", "--bare", str(opaque_gc))
        fx.config_bank(opaque_gc, "gc.pruneExpire", "never")
        fx.git(self.root, "init", "--bare", str(opaque_flag))
        fx.config_bank(opaque_flag, "autobq.bank", "true")
        for label, value in (
            ("other-clone-convention", other_bank),
            ("gc-prune-expire-never", opaque_gc),
            ("autobq-bank-true", opaque_flag),
        ):
            with self.subTest(label=label):
                called: list[tuple] = []
                reclaim = lambda *a, **k: (called.append(a), mock.Mock(returncode=0))[1]
                fx.git(self.clone, "config", "--local", "backup.bankPath", str(value))
                warnings: list[str] = []
                ok, invoked = dedup.reclaim_backup_bank(
                    self.clone, bank=self.info, cmd_runner=self.fake_cmd(),
                    warn=warnings.append, process_runner=reclaim,
                )
                self.assertFalse(ok)
                self.assertFalse(invoked)
                self.assertEqual(called, [])
                self.assertTrue(any("objects-bank" in w and "拒绝 --reclaim" in w for w in warnings), warnings)

    def test_heavy_reclaim_missing_backup_script_warns_and_does_not_advance(self):
        """F7: 缺 backup.py 时告警、累计 alerts.count、不推进 heavy.last_run 且不启子进程。"""
        backup_path = self.root / "backup-bank.git"
        fx.git(self.root, "init", "--bare", str(backup_path))
        fx.git(self.clone, "config", "--local", "backup.bankPath", str(backup_path))
        common.write_state(self.state_file, common.default_state())
        called: list[tuple] = []
        reclaim = lambda *a, **k: (called.append(a), mock.Mock(returncode=0))[1]
        warnings: list[str] = []
        res = dedup.run_post_sync(
            self.clone, now=self.now, force=True, cmd_runner=self.fake_cmd(),
            warn=warnings.append, reclaim_runner=reclaim,
        )
        self.assertFalse(res.ok)
        self.assertFalse(res.heavy_ran or res.reclaimed)
        self.assertEqual(called, [])
        self.assertTrue(any("[WARN]" in w and "backup.py 不存在" in w for w in warnings), warnings)
        self.assertEqual(self.state()["heavy.last_run"], "")
        self.assertEqual(self.state()["alerts.count"], dedup._alert_count(warnings))
        self.assertEqual(self.state()["alerts.count"], 1)

    def test_heavy_no_bank_d20_skips_repack_l_and_reclaim(self):
        outside = fx.make_clone(self.root / "outside", self.origin)
        outside_state = common.state_path_for(outside / ".git")
        common.write_state(outside_state, common.default_state())
        cap = self.fake_cmd()
        called: list[tuple] = []
        reclaim = lambda *a, **k: (called.append(a), mock.Mock(returncode=0))[1]
        warnings: list[str] = []
        res = dedup.run_post_sync(
            outside, now=self.now, force=True, cmd_runner=cap,
            warn=warnings.append, reclaim_runner=reclaim,
        )
        self.assertTrue(res.ok)
        self.assertFalse(res.heavy_ran)
        self.assertEqual(cap.count("repack"), 0)
        self.assertEqual(cap.count("fsck"), 0)
        self.assertEqual(called, [])
        self.assertTrue(any("[WARN]" in w and "D20" in w for w in warnings), warnings)
        after = common.load_state(outside_state)[0]
        self.assertEqual(after["heavy.last_run"], "")
        self.assertEqual(after["alerts.count"], dedup._alert_count(warnings))

    def test_heavy_no_bank_d20_warns_only_when_due(self):
        """F8: D20 无 bank 只在重型档到期时告警并累计 alerts.count, 未到阈值静默跳过。"""
        outside = fx.make_clone(self.root / "outside", self.origin)
        outside_state = common.state_path_for(outside / ".git")
        state = common.default_state()
        state["heavy.last_run"] = common.iso_utc(self.now - _dt.timedelta(days=1))
        common.write_state(outside_state, state)
        cap = self.fake_cmd()
        warnings: list[str] = []
        res = dedup.run_post_sync(outside, now=self.now, cmd_runner=cap, warn=warnings.append)
        self.assertTrue(res.ok)
        self.assertFalse(res.heavy_ran)
        self.assertEqual(cap.count("repack"), 0)
        self.assertEqual(warnings, [])
        self.assertFalse(res.state_written)
        self.assertEqual(common.load_state(outside_state)[0]["alerts.count"], 0)

        state["heavy.last_run"] = common.iso_utc(self.now - _dt.timedelta(days=8))
        common.write_state(outside_state, state)
        warnings.clear()
        res = dedup.run_post_sync(outside, now=self.now, cmd_runner=cap, warn=warnings.append)
        self.assertTrue(res.ok)
        self.assertTrue(res.state_written)
        self.assertEqual(len(warnings), 1)
        self.assertIn("D20", warnings[0])
        self.assertEqual(common.load_state(outside_state)[0]["alerts.count"], 1)

    def test_heavy_reclaim_real_backup_script_gc_on_relative_backup_bank(self):
        """F13: disk_dedup -> 真 backup.py --reclaim -> ensure_bank -> git gc --prune=7.days 端到端。"""
        scripts = self.clone / ".commands" / "git" / "scripts"
        scripts.mkdir(parents=True, exist_ok=True)
        shutil.copy2(Path(__file__).with_name("backup.py"), scripts / "backup.py")
        backup_path = self.root / "backup-bank.git"
        fx.git(self.root, "init", "--bare", "-q", str(backup_path))
        rel = os.path.relpath(backup_path, self.clone).replace("\\", "/")
        fx.git(self.clone, "config", "--local", "backup.bankPath", rel)
        # 无人可达的陈旧 loose blob: 证明真 git gc --prune=7.days 在隔离 backup-bank 上执行
        sha = subprocess.run(
            ["git", "--git-dir", str(backup_path), "hash-object", "-w", "--stdin"],
            input=b"stale-reclaim-probe", stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=True,
        ).stdout.decode("ascii").strip()
        stale = backup_path / "objects" / sha[:2] / sha[2:]
        old = _dt.datetime(2020, 1, 1, tzinfo=_dt.timezone.utc).timestamp()
        os.utime(stale, (old, old))
        common.write_state(self.state_file, common.default_state())
        warnings: list[str] = []
        res = dedup.run_post_sync(
            self.clone, now=self.now, force=True, cmd_runner=self.fake_cmd(), warn=warnings.append,
        )
        self.assertTrue(res.ok, warnings)
        self.assertTrue(res.heavy_ran and res.reclaimed)
        self.assertFalse(stale.exists(), "真 backup.py --reclaim 须对隔离 backup-bank 执行 git gc --prune")
        self.assertEqual(common.git_config_get(self.bank, "gc.pruneExpire"), "never")
        self.assertTrue(self.state()["heavy.last_run"])
        self.assertEqual(self.state()["alerts.count"], 0)

    def test_backup_reclaim_remains_opt_in(self):
        text = Path(__file__).with_name("backup.py").read_text(encoding="utf-8")
        self.assertIn('ap.add_argument("--reclaim", action="store_true"', text)
        self.assertIn("if args.reclaim:", text)


class BackupGuaranteeTest(_Base):
    """F8: 显式 --apply 保底门槛的全部拒绝分支与唯一成功条件 rc=0。"""

    def test_non_clone_and_missing_config_rejected(self):
        plain = self.root / "plain"
        plain.mkdir()
        self.assertFalse(dedup.run_backup_guarantee(plain))
        self.assertFalse(dedup.run_backup_guarantee(
            self.clone,
            cmd_runner=lambda *a, **k: (1, "", "no backup.bankPath"),
        ))
        self.assertFalse(dedup.run_backup_guarantee(
            self.clone,
            cmd_runner=lambda *a, **k: (0, "", ""),
        ))

    def test_missing_backup_script_rejected(self):
        cmd = self.fake_cmd({
            ("-C", str(self.clone), "config", "--local", "--get", "backup.bankPath"):
                (0, str(self.root / "backup-target.git"), ""),
        })
        self.assertFalse(dedup.run_backup_guarantee(self.clone, cmd_runner=cmd))

    def test_only_subprocess_rc_zero_passes(self):
        d = self.clone / ".commands" / "git" / "scripts"
        d.mkdir(parents=True, exist_ok=True)
        script = d / "backup.py"
        script.write_text("raise SystemExit(0)\n", encoding="utf-8")
        cmd = self.fake_cmd({
            ("-C", str(self.clone), "config", "--local", "--get", "backup.bankPath"):
                (0, str(self.root / "backup-target.git"), ""),
        })
        expected_argv = [sys.executable, str(script), "--repo", str(self.clone)]
        for outcome in (
            mock.Mock(returncode=0),
            mock.Mock(returncode=7),
            OSError("cannot start backup"),
            subprocess.TimeoutExpired(expected_argv, 600),
        ):
            with self.subTest(outcome=outcome):
                side_effect = outcome if isinstance(outcome, Exception) else None
                return_value = None if side_effect else outcome
                with mock.patch("subprocess.run", side_effect=side_effect, return_value=return_value) as run_mock:
                    ok = dedup.run_backup_guarantee(self.clone, cmd_runner=cmd)
                self.assertEqual(ok, return_value is not None and return_value.returncode == 0)
                run_mock.assert_called_once()
                self.assertEqual(run_mock.call_args[0][0], expected_argv)
                self.assertEqual(run_mock.call_args[1]["timeout"], 600)


class CliOrchestrationTest(_Base):
    """F7: disk_dedup.main CLI 编排 (--apply/--from-sync/阶段/保底/-v/无参)。"""

    def _static_bank_cmd(self, responses=None) -> FakeCmd:
        # 只读本地 heads 拼静态 ls-remote/heads 响应: 全程离线, 不触 Gitee origin
        heads = self.local_heads()
        remote_out = "".join(f"{sha}\t{ref}\n" for ref, sha in heads.items())
        heads_out = "".join(f"{sha} {ref}\n" for ref, sha in heads.items())
        static = {
            ("--git-dir", str(self.bank), "ls-remote", "origin"): (0, remote_out, ""),
            ("--git-dir", str(self.bank), "for-each-ref"): (0, heads_out, ""),
        }
        static.update(responses or {})
        return self.fake_cmd(static)

    def _install_fake_backup(self, rc: int = 0) -> Path:
        d = self.clone / ".commands" / "git" / "scripts"
        d.mkdir(parents=True, exist_ok=True)
        marker = self.root / "backup-marker.txt"
        (d / "backup.py").write_text(
            "from pathlib import Path\n"
            f"Path({str(marker)!r}).write_text('ran', encoding='utf-8')\n"
            f"raise SystemExit({rc})\n",
            encoding="utf-8",
        )
        fx.git(self.clone, "config", "--local", "backup.bankPath", str(self.root / "backup-target.git"))
        return marker

    def _run_main(self, argv: list[str], cmd) -> tuple[int, str]:
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.object(dedup.common, "git_cmd", cmd), \
             contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = dedup.main(argv)
        return code, err.getvalue()

    def test_cli_apply_success_and_backup_guarantee_failure(self):
        marker = self._install_fake_backup(rc=0)
        metrics = (
            "count: 1\nsize: 4 KiB\nin-pack: 10\npacks: 1\nsize-pack: 1.00 MiB\n"
            "duplicates: 0\nsize-duplicate: 0 bytes\n"
        )
        apply_cmd = self._static_bank_cmd({
            ("-C", str(self.clone), "fsck", "--connectivity-only"): (0, "", ""),
            ("-C", str(self.clone), "repack", "-a", "-d", "-l"): (0, "", ""),
            ("-C", str(self.clone), "count-objects"): (0, metrics, ""),
        })
        code, err = self._run_main(["--root", str(self.clone), "--apply", "-v"], apply_cmd)
        self.assertEqual(code, 0, err)
        self.assertEqual(marker.read_text(encoding="utf-8"), "ran")
        self.assertTrue(self.state()["alternates.onboarded"], err)
        self.assertFalse(os.path.isabs(self.alternates.read_text(encoding="utf-8").strip()))
        fsck_rc, _fsck_out, _fsck_err = dedup.common.git_cmd("-C", str(self.clone), "fsck", "--connectivity-only")
        self.assertEqual(fsck_rc, 0, _fsck_err)

        # 保底失败 -> 拒绝写 alternates/state, 非零退出
        other = fx.make_clone(self.root / "outside", self.origin)
        d = other / ".commands" / "git" / "scripts"
        d.mkdir(parents=True, exist_ok=True)
        fail_marker = self.root / "backup-fail-marker.txt"
        (d / "backup.py").write_text(
            "from pathlib import Path\n"
            f"Path({str(fail_marker)!r}).write_text('ran', encoding='utf-8')\n"
            "raise SystemExit(7)\n",
            encoding="utf-8",
        )
        fx.git(other, "config", "--local", "backup.bankPath", str(self.root / "backup-target.git"))
        code2, err2 = self._run_main(["--root", str(other), "--apply"], self.fake_cmd())
        self.assertEqual(code2, 1, err2)
        self.assertIn("[WARN] 保底备份未成功", err2)
        self.assertEqual(fail_marker.read_text(encoding="utf-8"), "ran")
        self.assertFalse((other / ".git" / "objects" / "info" / "alternates").exists())
        self.assertFalse(common.state_path_for(other / ".git").exists())

    def test_cli_from_sync_pre_with_and_without_backup_ok_and_post(self):
        metrics = (
            "count: 1\nsize: 4 KiB\nin-pack: 10\npacks: 1\nsize-pack: 1.00 MiB\n"
            "duplicates: 0\nsize-duplicate: 0 bytes\n"
        )
        cmd = self._static_bank_cmd({
            ("-C", str(self.clone), "fsck", "--connectivity-only"): (0, "", ""),
            ("-C", str(self.clone), "repack", "-a", "-d", "-l"): (0, "", ""),
            ("-C", str(self.clone), "count-objects"): (0, metrics, ""),
        })
        code, err = self._run_main(
            ["--root", str(self.clone), "--from-sync", "--stage", "pre", "--backup-ok", "-v"],
            cmd,
        )
        self.assertEqual(code, 0, err)
        self.assertTrue(self.state()["alternates.onboarded"],
                        f"err={err!r} remote_refs={self.remote_refs()!r} calls={cmd.calls!r}")
        self.assertTrue(self.alternates.is_file())

        outside = fx.make_clone(self.root / "no-backup-ok", self.origin)
        code2, err2 = self._run_main(
            ["--root", str(outside), "--from-sync", "--stage", "pre"],
            self.fake_cmd(),
        )
        self.assertEqual(code2, 0, err2)
        outside_state = common.load_state(common.state_path_for(outside / ".git"))[0]
        self.assertFalse(outside_state["alternates.onboarded"])
        self.assertFalse((outside / ".git" / "objects" / "info" / "alternates").exists())

        state = self.state()
        state["heavy.last_run"] = dedup.common.iso_utc(self.now)
        dedup.common.write_state(self.state_file, state)
        low = (
            "count: 1\nsize: 4 KiB\nin-pack: 10\npacks: 1\nsize-pack: 1.00 MiB\n"
            "duplicates: 10\nsize-duplicate: 0 bytes\n"
        )
        post_cmd = self._static_bank_cmd({("-C", str(self.clone), "count-objects"): (0, low, "")})
        code3, err3 = self._run_main(
            ["--root", str(self.clone), "--from-sync", "--stage", "post", "-v"], post_cmd
        )
        self.assertEqual(code3, 0, err3)
        self.assertEqual(post_cmd.count("repack"), 0)
        self.assertEqual(self.state()["heavy.last_run"], state["heavy.last_run"])

    def test_cli_no_args_errors_and_safety_is_readonly(self):
        with self.assertRaises(SystemExit) as cm:
            dedup.main([])
        self.assertEqual(cm.exception.code, 2)
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = dedup.main(["--safety"])
        self.assertEqual(code, 0)
        self.assertIn("action-without-args", out.getvalue())


class MediumTierConvergenceTest(_Base):
    """F19/F20/F25: bank 已最新仍本地预取、fetch 后重算指纹、指纹随 bank heads 变化、真实 git 64 MiB 阈值。"""

    def test_up_to_date_bank_still_prefetches_and_fingerprint_converges(self):
        cmd = self.fake_cmd()
        warnings: list[str] = []
        res = dedup.run_pre_sync(
            self.clone, backup_ok=False, now=self.now, run_light=False,
            cmd_runner=cmd, warn=warnings.append,
        )
        self.assertTrue(res.ok, warnings)
        self.assertEqual(res.bank_fetch_status, "up-to-date")
        self.assertTrue(res.prefetched)
        self.assertEqual(cmd.count("-C", str(self.clone), "fetch", str(self.bank),
                                   common.LOCAL_PREFETCH_REFSPEC), 1)
        fp = self.state()["medium.last_fingerprint"]
        self.assertEqual(fp, dedup.bank_fingerprint(self.info, cmd))
        # 指纹收敛后下轮 no-op: 不重复 bank fetch 与本地预取
        cmd2 = self.fake_cmd()
        res2 = dedup.run_pre_sync(
            self.clone, backup_ok=False, now=self.now, run_light=False,
            cmd_runner=cmd2, warn=warnings.append,
        )
        self.assertTrue(res2.ok, warnings)
        self.assertFalse(res2.prefetched)
        self.assertEqual(cmd2.count("-C", str(self.clone), "fetch", str(self.bank),
                                    common.LOCAL_PREFETCH_REFSPEC), 0)
        self.assertEqual(cmd2.count("--git-dir", str(self.bank), "fetch"), 0)

    def test_fingerprint_recomputed_after_fetch_not_stale(self):
        old_heads = self.local_heads()
        new_heads = dict(old_heads)
        new_heads["refs/heads/develop"] = "a" * 40
        remote_out = "".join(f"{sha}\t{ref}\n" for ref, sha in new_heads.items())
        calls = {"heads": 0}

        def heads_out(_argv):
            calls["heads"] += 1
            # fp_before(1) + 锁外/锁内比对(2,3) 用旧 heads, fetch 后 fp_after(4) 用新 heads
            src = old_heads if calls["heads"] <= 3 else new_heads
            return 0, "".join(f"{sha} {ref}\n" for ref, sha in src.items()), ""

        fake = self.fake_cmd({
            ("--git-dir", str(self.bank), "for-each-ref"): heads_out,
            ("--git-dir", str(self.bank), "ls-remote", "origin"): (0, remote_out, ""),
        })
        res = dedup.run_pre_sync(
            self.clone, backup_ok=False, now=self.now, run_light=False,
            cmd_runner=fake, warn=lambda m: None,
        )
        self.assertEqual(res.bank_fetch_status, "fetched")
        self.assertTrue(res.prefetched)
        heads_probe = lambda out: (0, out, "")
        expected_fp = dedup.bank_fingerprint(self.info, lambda *_a, **_k: heads_probe(
            "".join(f"{sha} {ref}\n" for ref, sha in new_heads.items())
        ))
        stale_fp = dedup.bank_fingerprint(self.info, lambda *_a, **_k: heads_probe(
            "".join(f"{sha} {ref}\n" for ref, sha in old_heads.items())
        ))
        self.assertNotEqual(expected_fp, stale_fp)
        self.assertEqual(self.state()["medium.last_fingerprint"], expected_fp)

    def test_bank_fingerprint_changes_with_heads_and_triggers_next_sync(self):
        fp1 = dedup.bank_fingerprint(self.info, self.fake_cmd())
        fx.git_bank(self.bank, "branch", "fingerprint-bump", "main")
        fp2 = dedup.bank_fingerprint(self.info, self.fake_cmd())
        self.assertNotEqual(fp1, fp2)
        state = common.default_state()
        state["medium.last_fingerprint"] = fp1
        common.write_state(self.state_file, state)
        cmd = self.fake_cmd()
        res = dedup.run_pre_sync(
            self.clone, backup_ok=False, now=self.now, run_light=False,
            cmd_runner=cmd, warn=lambda m: None,
        )
        self.assertTrue(res.prefetched)
        self.assertEqual(self.state()["medium.last_fingerprint"], fp2)

    def test_real_git_count_objects_output_triggers_64mib_heavy_threshold(self):
        state = common.default_state()
        state["heavy.last_run"] = common.iso_utc(self.now - _dt.timedelta(days=1))
        common.write_state(self.state_file, state)
        low = (
            "count: 1\nsize: 4 KiB\nin-pack: 10\npacks: 1\nsize-pack: 63.99 MiB\n"
            "prune-packable: 0\ngarbage: 0\nsize-garbage: 0 bytes\n"
            "alternate: C:/volume/.shared/auto-qb.git/objects\n"
        )
        cap = self.fake_cmd({("-C", str(self.clone), "count-objects"): (0, low, "")})
        res = dedup.run_post_sync(self.clone, now=self.now, cmd_runner=cap, warn=lambda m: None)
        self.assertFalse(res.heavy_ran)
        self.assertEqual(cap.count("repack"), 0)
        high = low.replace("63.99 MiB", "64.00 MiB")
        cap2 = self.fake_cmd({("-C", str(self.clone), "count-objects"): (0, high, "")})
        res2 = dedup.run_post_sync(self.clone, now=self.now, cmd_runner=cap2, warn=lambda m: None)
        self.assertTrue(res2.heavy_ran)
        self.assertEqual(self.state()["heavy.dup_bytes_snapshot"], int(64.00 * 1024 * 1024) + 4 * 1024)


class PostDegradedAndAlertsTest(_Base):
    """F21/F24: post 阶段 D16 已并入后 bank 不可达停维护、不拆 alternates、告警累计。"""

    def test_post_onboarded_bank_unreachable_stops_without_removing_alternates(self):
        dedup.run_pre_sync(
            self.clone, backup_ok=True, now=self.now, run_light=False,
            cmd_runner=self.fake_cmd(), warn=lambda m: None,
        )
        self.assertTrue(self.state()["alternates.onboarded"])
        alternates_before = self.alternates.read_bytes()
        before = self.state()
        (self.shared / common.DO_NOT_DELETE_NAME).unlink()
        warnings: list[str] = []
        cmd = self.fake_cmd()
        res = dedup.run_post_sync(self.clone, now=self.now, cmd_runner=cmd, warn=warnings.append)
        self.assertFalse(res.ok)
        self.assertFalse(res.heavy_ran)
        self.assertTrue(any("停止自动维护并告警 (D16)" in w for w in warnings))
        self.assertEqual(self.alternates.read_bytes(), alternates_before)
        self.assertEqual(cmd.count("repack"), 0)
        after = self.state()
        for key in ("alternates.onboarded", "medium.last_fingerprint", "heavy.last_run",
                    "heavy.dup_bytes_snapshot", "light.last_run"):
            self.assertEqual(after[key], before[key], key)
        self.assertEqual(after["alerts.count"], before["alerts.count"] + dedup._alert_count(warnings))
        self.assertEqual(after["alerts.count"], before["alerts.count"] + 1)


if __name__ == "__main__":
    unittest.main(verbosity=2)
