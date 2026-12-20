"""test_rule_engine 测试计划: mixins/rule_engine 规则加载/状态/引用/种子级任务

架构说明(任务队列驱动): process_torrent/_tracker_rule_refs 兼容入口已删除,
规则绑定由 _rules_for_torrent(tor) 承担(匹配 tracker 的 rules 引用解析), 执行
经种子级规则任务(_create_rule_task + _handle_rule + 队列移除)驱动。

## 测试计划(每个测试函数一条)
- test_load_rules_from_config: 从配置加载规则
- test_load_state_missing_or_broken: 状态文件缺失或损坏(且无备份) -> 空状态
- test_load_state_valid: 有效状态加载
- test_load_state_corrupt_falls_back_to_bak: 主文件损坏 -> 用 .bak 恢复进内存(写回挂起不落盘), materialize 物化后主文件修好且备份不被损坏内容盖掉
- test_load_state_corrupt_without_backup_warns: 主文件损坏且备份不可用 -> 空状态 + 两条 WARNING(损坏/备份不可用)留痕
- test_load_state_missing_file_is_silent: 首启(文件不存在)不告警 —— 与"损坏"区分
- test_load_state_recovered_writeback_failure_is_nonfatal: 自愈写回失败(磁盘满)仍返回备份恢复出的状态, 物化时只告警不抛且挂起保持
- test_load_state_recovery_writeback_deferred_not_written_before_lock: 守阵(26-11-07-0527)——load 未持锁不写盘, 恢复只挂 pending 标志; materialize 物化才写回
- test_load_state_recovery_dry_run_skips_writeback: 物化 dry-run 不落盘只留日志, 挂起保持
- test_save_while_recovery_pending_skips_backup: 挂起期间 save 以 keep_backup=False 落盘自愈, .bak 不被损坏内容覆盖(物化点之前的 save 调用面: cli fuse_release)
- test_save_failure_while_recovery_pending_keeps_flag: 守阵(复核 R2#2)——挂起期间 save 失败(OSError)保持挂起, keep_backup=False 保护延续到下次落盘
- test_load_state_unusable_backup_on_reload_clears_pending: 守阵(复核 R2#1)——备份转不可用后 load 返回空态, 陈旧挂起载荷不得活过这次 load(物化不写回)
- test_load_state_valid_reload_clears_pending: 守阵(复核 R2#3)——主文件修复后重复 load 复位挂起, 后续 save 恢复 keep_backup=True
- test_load_state_backup_unusable_falls_to_empty: 主文件损坏且备份**存在但也不可用** -> 空状态 + ERROR 留痕(正向对照: 备份可用先恢复)
- test_load_state_invalid_encoding_treated_as_corrupt: 位翻转坏编码(UnicodeDecodeError)同算损坏走告警链; 正向对照: 合法内容同一路径原样返回
- test_read_state_file_pins_utf8_encoding: 守阵(issue 26-10-31-0458)——读侧 open 显式 encoding="utf-8"(builtins.open 探针); 主文件与 .bak 两条读取都钉住
- test_load_state_nondict_json_treated_as_corrupt: 守阵(变异审计 W1)——合法 JSON 但顶层非 dict([]) 同算损坏: WARNING + 备份链兜底, 不静默清空
- test_load_state_migration_desc_recorded_and_materializable: 守阵(变异审计 W1)——真迁移发生时 migration_desc 非空且可物化落盘; 反向对照: 无迁移 desc 为空不落盘
- test_cleanup_orphan_tmp_removes_only_state_leftovers: 启动清理只删 `<state_file>.<随机>.tmp`; .bak / 中段非 .tmp / 别人的 .tmp / 空随机段不碰
- test_cleanup_orphan_tmp_missing_dir_is_nonfatal: 状态目录不可列 -> 只告警不抛
- test_cleanup_orphan_tmp_delete_failure_is_nonfatal: 单个文件删不掉(被占用) -> 只告警并继续清其余, 不抛
- test_cleanup_orphan_tmp_is_wired_after_lock: 接线守阵: 清理必须挂在 `self._lock.acquire()` 之后(未持锁时别的实例可能正在写)
- test_save_state_error_swallowed: 保存状态错误被吞掉
- test_record_and_get_exec_record: 执行记录写入与读取
- test_resolve_refs_exact_and_prefix: 引用精确与前缀解析
- test_tracker_rule_refs: tracker rules 引用 -> _rules_for_torrent 精确绑定单规则
- test_rule_task_executes_only_refs: 规则任务只执行被引用的规则(不再全量执行)
- test_handle_rule_missing_torrent: 种子不存在 -> 返回 False 任务消亡(清理由 run_due 自然承担)
- test_handle_rule_process_ok: _handle_rule 正常执行动作
- test_handle_rule_process_error: 规则处理异常被捕获 -> True
- test_load_rules_skips_non_dict_group: 非 dict 规则组 -> 跳过
- test_rules_for_torrent_uninitialized_conf_raises: 上游未走 refresh (tracker_conf=None) 早暴露 AttributeError (不静默兜底)
- test_rule_task_no_enabled_rules: 无启用规则 -> 无绑定
- test_rules_for_torrent_all_refs: 引用整个规则集 -> 绑定全部启用规则
- test_rules_for_torrent_unresolved_refs: 引用规则不存在 -> 无绑定
- test_rules_for_torrent_ignores_non_ref: tracker rules 非 @ 项(旧 ignore 标志)被忽略
- test_maybe_flush_state_periodic: 周期落盘到期触发/间隔内不重复(状态丢失窗口压到 interval 内)
- test_maybe_flush_state_disabled_zero: state_save_interval=0(关闭)恒不落盘 —— 旧行为逃生口
- test_dirty_exit_keeps_exec_history_after_periodic_flush: 验收阵: 模拟脏退出(不走 finally), 周期落盘已把 exec_history 写上盘
- test_dirty_exit_interval_zero_loses_runtime_state: 对照: 关闭周期落盘时脏退出丢运行期状态(0 = 旧行为)
- test_load_state_no_version_field_then_save_stamps: schema 版本链: 旧格式文件(无字段)加载成功, save 后带版本章
- test_load_state_future_version_fails_fast_keeps_bak: 未来版本 fail-fast 抛 SchemaVersionError(不算 _CORRUPT), 不触碰 .bak
- test_load_state_bak_recovery_passes_migration_chain: .bak 回退路径同样过迁移链, 物化后写回文件带新版本章
- test_materialize_state_migration: 物化方法: 无迁移/描述为空不落盘, dry-run 仅内存, 正常路径落盘新版本
- test_state_migration_materialize_is_wired_in_run: 接线守阵: 物化必须挂在 run() 的 ctx.state.load() 之后
- test_rule_process_resumes_from_breakpoint: 断点续跑起点取 task.resume_index(恒 0 会重放已成功动作)
"""
import json
import os
import tempfile
import time
from unittest import mock

import pytest

from auto_qb.infra import utils, versioning
from auto_qb.core import state as qb_state
from auto_qb.infra.errors import SchemaVersionError
from auto_qb.rules.base import Rule

# state 当前 schema 版本(随 infra/versioning 演化, 用例不再硬编码)
STATE_V = versioning.CURRENT_VERSIONS["state"]
from auto_qb.core.taskqueue import FINISHED, REQUEUE, Task
from helpers import FakeClient, FakeTorrent, make_manager, read_persisted_state, seed_store


def test_load_rules_from_config():
    """从 config rules_config 加载规则, 规则名带规则集前缀, enabled 过滤"""
    with tempfile.TemporaryDirectory() as td:
        mgr = make_manager(os.path.join(td, "state.json"))
        names = {r.name for r in mgr.host.get("rules").rules}
        assert names == {
            "example_rules.add_site_tag",
            "example_rules.hr_done",
            "example_rules.stop_low_ratio",
        }
        assert len(mgr.host.get("rules").enabled_rules) == 3


def test_load_state_missing_or_broken():
    """状态文件缺失/损坏 JSON 均返回空 dict"""
    with tempfile.TemporaryDirectory() as td:
        state_file = os.path.join(td, "missing.json")
        mgr = make_manager(state_file)
        assert mgr.ctx.state.load() == {}
        # 损坏 JSON
        with open(state_file, "w", encoding="utf-8") as f:
            f.write("{not json")
        assert mgr.ctx.state.load() == {}
        # 非 dict JSON 也返回 {}
        with open(state_file, "w", encoding="utf-8") as f:
            f.write("[1,2,3]")
        assert mgr.ctx.state.load() == {}


def test_load_state_valid():
    """合法状态文件(当前版本)原样返回"""
    with tempfile.TemporaryDirectory() as td:
        state_file = os.path.join(td, "state.json")
        with open(state_file, "w", encoding="utf-8") as f:
            json.dump({"exec_history": {"k": 1}, "schema_version": STATE_V}, f)
        mgr = make_manager(state_file)
        assert mgr.ctx.state.load() == {"exec_history": {"k": 1}, "schema_version": STATE_V}


def test_load_state_corrupt_falls_back_to_bak():
    """主文件损坏 -> 用 .bak 恢复进内存, 写回挂起到持锁后物化(issue 26-11-07-0527)

    写回仍是关键: 不写回的话, 下一次 save 的 keep_backup 会把损坏的主文件复制成新的
    .bak —— 唯一一份好备份被盖掉, 这次恢复等于白做。但写回不能在 load() 里立即执行:
    load 的调用链含 __init__ 早期加载(先于持锁)与 no_lock 只读模式, 未持锁写盘违背单一
    写线程判据 —— 故 load 只挂 pending 标志, 物化在持锁后的 materialize_migration。
    """
    with tempfile.TemporaryDirectory() as td:
        state_file = os.path.join(td, "state.json")
        bak_file = state_file + utils.BACKUP_SUFFIX
        mgr = make_manager(state_file)
        first = {"exec_history": {"r:h": {"ts": 1.0}}}
        mgr.state = dict(first)
        mgr.ctx.state.save()  # 第一版: state.json=first, 无 .bak(无旧文件不凭空造)
        mgr.state = {"exec_history": {"r:h": {"ts": 2.0}}, "skip_check_day": "2026-09-21"}
        mgr.ctx.state.save()  # 第二版: .bak=first, state.json=second
        # save_state 写前盖 schema_version 章(计划 26-09-26-0506), 两版文件都带版本标记
        assert json.loads(open(bak_file, encoding="utf-8").read()) == {**first, "schema_version": STATE_V}

        with open(state_file, "w", encoding="utf-8") as f:
            f.write("{not json")  # 模拟磁盘/外部改写造成的损坏
        with mock.patch.object(qb_state.logger, "warning") as warn, \
             mock.patch.object(qb_state.logger, "info") as info, \
             mock.patch.object(qb_state.utils, "atomic_write") as m_write:
            got = mgr.ctx.state.load()

        assert got == {**first, "schema_version": STATE_V}, "损坏时应回退到 .bak 的内容, 而不是静默清空"
        assert any("损坏" in c[0][0] for c in warn.call_args_list), "损坏必须留 WARNING(此前是完全静默)"
        assert any("备份" in c[0][0] for c in info.call_args_list), "用了备份要记 INFO 便于事后核对"
        m_write.assert_not_called(), "load 处在未持锁调用链(测试 no_lock 构造), 不得写盘"
        assert mgr.ctx.state.pending_recovery_write is not None, "恢复写回必须挂起(待持锁后物化)"
        # 挂起期间损坏现场原样保留: 主文件仍是损坏内容, .bak 未被触碰
        assert open(state_file, encoding="utf-8").read() == "{not json"
        # 持锁后物化(run() 内 materialize_migration 同一入口): 恢复内容落盘(带版本章), 备份未被损坏内容盖掉
        # 期二: 物化把状态拆成分片, 真相从 state.json 迁到分片 —— 用 read_persisted_state 读真相
        mgr.ctx.state.materialize_migration(dry_run=False)
        assert read_persisted_state(state_file) == {**first, "schema_version": STATE_V}
        assert json.loads(open(bak_file, encoding="utf-8").read()) == {**first, "schema_version": STATE_V}
        assert mgr.ctx.state.pending_recovery_write is None, "物化完成即清挂起标志"


def test_load_state_corrupt_without_backup_warns():
    """主文件损坏且备份不可用 -> 仍是空状态(不阻塞启动); 损坏留 WARNING, 后果(状态丢失)升 ERROR(等级整改 26-09-27-1126 表 A1)"""
    with tempfile.TemporaryDirectory() as td:
        state_file = os.path.join(td, "state.json")
        mgr = make_manager(state_file)
        with open(state_file, "w", encoding="utf-8") as f:
            f.write("{not json")
        with mock.patch.object(qb_state.logger, "warning") as warn, \
             mock.patch.object(qb_state.logger, "error") as err:
            assert mgr.ctx.state.load() == {}
        warn_msgs = [c[0][0] for c in warn.call_args_list]
        err_msgs = [c[0][0] for c in err.call_args_list]
        assert any("损坏" in m for m in warn_msgs), "损坏必须有告警(修复前静默清空, 无任何线索)"
        assert any("备份" in m and "不可用" in m for m in err_msgs), "备份也不可用=状态丢失, 是真正危险, 必须升 ERROR"


def test_load_state_missing_file_is_silent():
    """首启(文件不存在)属正常, 不得告警 —— 与"损坏"必须分开处置"""
    with tempfile.TemporaryDirectory() as td:
        mgr = make_manager(os.path.join(td, "nope.json"))
        with mock.patch.object(qb_state.logger, "warning") as warn:
            assert mgr.ctx.state.load() == {}
        assert warn.call_count == 0, "首次启动不该报 WARNING"


def test_load_state_recovered_writeback_failure_is_nonfatal():
    """自愈写回失败(磁盘满/只读)不得影响启动/物化 —— 内存里已是备份恢复出的状态, 只告警

    这条专门钉 `_write_back_recovered` 的异常分支: 它一旦把异常放出去, "有备份可恢复"的场景
    反而比"没备份"更糟(启动直接崩), 与本次修复的意图正好相反。写回已移到持锁后的
    materialize_migration(issue 26-11-07-0527), 失败分支随之移动; 失败时挂起保持 —— 期间
    save 的 keep_backup=False 继续保护 .bak, 下次落盘再试。
    """
    with tempfile.TemporaryDirectory() as td:
        state_file = os.path.join(td, "state.json")
        mgr = make_manager(state_file)
        mgr.state = {"exec_history": {"r:h": {"ts": 1.0}}}
        mgr.ctx.state.save()
        mgr.state = {"exec_history": {"r:h": {"ts": 2.0}}}
        mgr.ctx.state.save()
        with open(state_file, "w", encoding="utf-8") as f:
            f.write("{not json")
        with mock.patch.object(qb_state.utils, "atomic_write") as m_write:
            got = mgr.ctx.state.load()
        m_write.assert_not_called(), "load 本身不写盘(写回只挂起, issue 26-11-07-0527)"
        assert got == {"exec_history": {"r:h": {"ts": 1.0}}, "schema_version": STATE_V}, \
            "恢复出的状态要完整返回(.bak 由 save_state 写出, 自带版本章)"
        with mock.patch.object(qb_state.utils, "atomic_write", side_effect=OSError("disk full")), \
             mock.patch.object(qb_state.logger, "warning") as warn:
            mgr.ctx.state.materialize_migration(dry_run=False)
        assert any("写回" in c[0][0] for c in warn.call_args_list), "写回失败要留痕"
        assert mgr.ctx.state.pending_recovery_write is not None, "写回失败保持挂起, 下次落盘继续保护 .bak"
        mgr.ctx.state.materialize_migration(dry_run=False)  # 磁盘恢复后重物化: 恢复内容落盘
        assert read_persisted_state(state_file) == \
            {"exec_history": {"r:h": {"ts": 1.0}}, "schema_version": STATE_V}
        assert mgr.ctx.state.pending_recovery_write is None, "物化成功即清挂起"


def test_load_state_recovery_writeback_deferred_not_written_before_lock():
    """守阵(issue 26-11-07-0527): 损坏恢复写回在 load() 里只挂起不落盘 —— 未持锁不写盘

    触发链: QbManager.__init__ 的 _reload_state 先于 SingleInstanceLock.acquire, no_lock
    只读模式(--export-yaml 等)更是全程无锁 —— 旧实现在 load() 里立即 _write_back_recovered,
    两态下都与正常运行实例并发写同一状态文件。修复后写回延迟到持锁后的 materialize_migration。
    红验: 写回挪回 load()(恢复分支直接 _write_back_recovered) -> 本用例 atomic_write 断言与
    「主文件仍是损坏内容」断言双红。
    """
    with tempfile.TemporaryDirectory() as td:
        state_file = os.path.join(td, "state.json")
        bak_file = state_file + utils.BACKUP_SUFFIX
        with open(state_file, "w", encoding="utf-8") as f:
            f.write("{not json")  # 主文件损坏
        with open(bak_file, "w", encoding="utf-8") as f:
            json.dump({"exec_history": {"k": 1}, "schema_version": STATE_V}, f)  # 当前版本备份(不触发迁移链)
        svc = qb_state.StateService(state_file)
        with mock.patch.object(qb_state.utils, "atomic_write") as m_write:
            got = svc.load()
        assert got == {"exec_history": {"k": 1}, "schema_version": STATE_V}, "备份内容恢复进内存"
        m_write.assert_not_called(), "load 处在未持锁调用链, 不得写盘"
        assert svc.pending_recovery_write is not None, "恢复写回挂起"
        assert open(state_file, encoding="utf-8").read() == "{not json", "主文件损坏现场原样保留"
        # 持锁后物化(run() 内 materialize_migration 同一入口): 恢复内容落盘, .bak 保持不动
        svc.materialize_migration(dry_run=False)
        assert read_persisted_state(state_file) == \
            {"exec_history": {"k": 1}, "schema_version": STATE_V}, "物化写回带版本章"
        assert json.loads(open(bak_file, encoding="utf-8").read()) == \
            {"exec_history": {"k": 1}, "schema_version": STATE_V}, "好备份未被写回路径触碰"
        assert svc.pending_recovery_write is None, "物化完成清挂起"


def test_load_state_recovery_dry_run_skips_writeback():
    """物化 dry-run: 恢复写回不落盘只留日志, 挂起保持(与迁移物化的 dry-run 口径一致)

    dry-run 进程其余写盘面均被 `if not dry_run` 闸住(退出落盘/周期落盘), 挂起保持即
    全程零写盘; 主文件损坏现场留给下次正常启动的恢复链, 与「写回失败」同收敛。
    """
    with tempfile.TemporaryDirectory() as td:
        state_file = os.path.join(td, "state.json")
        with open(state_file, "w", encoding="utf-8") as f:
            f.write("{not json")
        with open(state_file + utils.BACKUP_SUFFIX, "w", encoding="utf-8") as f:
            json.dump({"exec_history": {"k": 1}, "schema_version": STATE_V}, f)
        svc = qb_state.StateService(state_file)
        svc.load()
        assert svc.pending_recovery_write is not None
        with mock.patch.object(qb_state.utils, "atomic_write") as m_write, \
             mock.patch.object(qb_state.logger, "info") as info:
            svc.materialize_migration(dry_run=True)
        m_write.assert_not_called(), "dry-run 物化不落盘"
        assert any("dry-run" in c[0][0] for c in info.call_args_list), "挂起原因要留日志"
        assert svc.pending_recovery_write is not None, "dry-run 不清挂起(没有后续物化机会, 进程即退)"
        assert open(state_file, encoding="utf-8").read() == "{not json", "主文件仍为损坏内容"


def test_save_while_recovery_pending_skips_backup():
    """守阵(issue 26-11-07-0527): 恢复写回挂起期间 save 以 keep_backup=False 落盘自愈

    覆盖 run() 物化点之前的 save 调用面(cli fuse_release 放行即落 state, 不经 run()):
    挂起期间主文件在盘上仍是损坏内容, 照常 keep_backup=True 会把它复制成新 .bak —— 唯一
    一份好备份被盖掉。红验: save 恢复无条件 keep_backup=True -> .bak 内容断言红。
    """
    with tempfile.TemporaryDirectory() as td:
        state_file = os.path.join(td, "state.json")
        bak_file = state_file + utils.BACKUP_SUFFIX
        svc = qb_state.StateService(state_file)
        svc.data = {"exec_history": {"old": 1}, "schema_version": STATE_V}
        svc.save()  # 第一版: state.json=第一版, 无 .bak(无旧文件不凭空造)
        svc.data = {"exec_history": {"new": 2}, "schema_version": STATE_V}
        svc.save()  # 第二版: .bak=第一版(好备份), state.json=第二版
        with open(state_file, "w", encoding="utf-8") as f:
            f.write("{not json")  # 主文件损坏
        svc.load()  # 恢复挂起(主文件仍损坏; 恢复内容只进挂起载荷, 不写盘)
        assert svc.pending_recovery_write is not None
        svc.data = {"exec_history": {"post_recovery": 3}, "schema_version": STATE_V}
        svc.save()  # 挂起期间的落盘(模拟 fuse_release 路径)
        assert json.loads(open(state_file, encoding="utf-8").read())["exec_history"] == {"post_recovery": 3}, \
            "save 写的是当前内存态, 落盘本身即自愈"
        assert json.loads(open(bak_file, encoding="utf-8").read()) == \
            {"exec_history": {"old": 1}, "schema_version": STATE_V}, "好备份不被损坏内容覆盖"
        assert svc.pending_recovery_write is None, "写成功即视为已自愈, 清挂起"


def test_save_failure_while_recovery_pending_keeps_flag():
    """守阵(复核 R2#2): 挂起期间 save 失败(OSError) -> 挂起保留, keep_backup=False 保护延续

    状态机的另一半: 失败也清挂起的回归会让下次 save 照常 keep_backup=True —— 届时主文件在
    盘上仍是损坏内容, 唯一好 .bak 被盖掉。红验: save 把清挂起挪到 atomic_write 之前/异常
    之外 -> 挂起保留断言红。
    """
    with tempfile.TemporaryDirectory() as td:
        state_file = os.path.join(td, "state.json")
        bak_file = state_file + utils.BACKUP_SUFFIX
        svc = qb_state.StateService(state_file)
        svc.data = {"exec_history": {"old": 1}, "schema_version": STATE_V}
        svc.save()  # 第一版: state.json=第一版, 无 .bak(无旧文件不凭空造)
        svc.data = {"exec_history": {"new": 2}, "schema_version": STATE_V}
        svc.save()  # 第二版: .bak=第一版(好备份), state.json=第二版
        with open(state_file, "w", encoding="utf-8") as f:
            f.write("{not json")  # 主文件损坏
        svc.load()  # 恢复挂起(主文件仍损坏)
        assert svc.pending_recovery_write is not None, "前置: 恢复挂起已立"
        with mock.patch.object(qb_state.utils, "atomic_write", side_effect=OSError("disk full")), \
             mock.patch.object(qb_state.logger, "error"):
            svc.save()  # 失败: 不抛, 不清挂起
        assert svc.pending_recovery_write is not None, "save 失败保持挂起, 保护延续到下次落盘"
        assert open(state_file, encoding="utf-8").read() == "{not json", "失败写盘不留半截内容(原子写契约)"
        assert json.loads(open(bak_file, encoding="utf-8").read()) == \
            {"exec_history": {"old": 1}, "schema_version": STATE_V}, "失败路径 .bak 不被触碰"
        svc.save()  # 磁盘恢复后重试: keep_backup=False 落盘自愈 + 清挂起
        assert svc.pending_recovery_write is None, "重试成功即清挂起"
        assert json.loads(open(state_file, encoding="utf-8").read())["exec_history"] == {"new": 2}
        assert json.loads(open(bak_file, encoding="utf-8").read()) == \
            {"exec_history": {"old": 1}, "schema_version": STATE_V}, "自愈落盘不把损坏内容盖进 .bak"


def test_load_state_unusable_backup_on_reload_clears_pending():
    """守阵(复核 R2#1): 备份转不可用后的 load 返回空态, 陈旧挂起载荷不得活过这次 load

    旧实现即时写回时, 第二次 load 会从已自愈的主文件读到恢复内容; 延迟物化后主文件在盘上
    仍是损坏内容, 第二次 load 重走恢复链 —— 若备份此时已不可用, 返回空态的同时挂起必须复位:
    否则 materialize 把陈旧载荷写回主文件, 内存却是空态, 下一次落盘再盖掉(白写还说谎)。
    红验: load 入口的挂起复位被删 -> 本用例挂起断言与物化不写盘断言红。
    """
    with tempfile.TemporaryDirectory() as td:
        state_file = os.path.join(td, "state.json")
        bak_file = state_file + utils.BACKUP_SUFFIX
        with open(state_file, "w", encoding="utf-8") as f:
            f.write("{not json")  # 主文件损坏
        with open(bak_file, "w", encoding="utf-8") as f:
            json.dump({"exec_history": {"k": 1}, "schema_version": STATE_V}, f)  # 当前版本备份
        svc = qb_state.StateService(state_file)
        assert svc.load()["exec_history"] == {"k": 1}, "第一次 load: 备份可用, 恢复进内存"
        assert svc.pending_recovery_write is not None, "前置: 恢复挂起已立"
        with open(bak_file, "w", encoding="utf-8") as f:
            f.write("{also broken")  # 备份转不可用
        with mock.patch.object(qb_state.logger, "error"):
            assert svc.load() == {}, "第二次 load: 备份也不可用 -> 空状态"
        assert svc.pending_recovery_write is None, "陈旧挂起不得活过返回空态的 load"
        svc.materialize_migration(dry_run=False)
        # 期二: 物化把空态拆成分片 —— 陈旧载荷(exec_history k=1)不得复活
        persisted = read_persisted_state(state_file)
        assert not (persisted or {}).get("exec_history"), "空态后物化不得把陈旧载荷写回状态"
        assert os.path.exists(state_file + ".pre-shard"), "损坏现场改名留档(只读)"


def test_load_state_valid_reload_clears_pending():
    """守阵(复核 R2#3): 主文件修复后的重复 load 复位挂起, 后续 save 恢复 keep_backup=True

    复位转移丢失的回归后果: 陈旧挂起让 materialize 把恢复内容重写一遍(无害但说谎), 且期间
    任何 save 恒 keep_backup=False —— .bak 不再随落盘更新。红验: load 入口复位被删 -> 挂起
    断言红; save 的 keep_backup=not healed 被回归成恒 False -> .bak 更新断言红。
    """
    with tempfile.TemporaryDirectory() as td:
        state_file = os.path.join(td, "state.json")
        bak_file = state_file + utils.BACKUP_SUFFIX
        with open(state_file, "w", encoding="utf-8") as f:
            f.write("{not json")  # 主文件损坏
        with open(bak_file, "w", encoding="utf-8") as f:
            json.dump({"exec_history": {"k": 1}, "schema_version": STATE_V}, f)
        svc = qb_state.StateService(state_file)
        svc.load()
        assert svc.pending_recovery_write is not None, "前置: 恢复挂起已立"
        repaired = {"exec_history": {"fixed": 1}, "schema_version": STATE_V}
        with open(state_file, "w", encoding="utf-8") as f:
            json.dump(repaired, f)  # 主文件被(外部/他实例)修好
        assert svc.load() == repaired, "第二次 load: 主文件可读, 原样返回"
        assert svc.pending_recovery_write is None, "主文件修复后再 load, 挂起必须复位"
        svc.data = {"exec_history": {"after": 2}, "schema_version": STATE_V}
        svc.save()
        assert json.loads(open(bak_file, encoding="utf-8").read()) == repaired, \
            "挂起复位后 save 恢复 keep_backup=True: 修复好的主文件随落盘留为备份"
        assert json.loads(open(state_file, encoding="utf-8").read())["exec_history"] == {"after": 2}


def test_load_state_backup_unusable_falls_to_empty():
    """主文件损坏且备份**存在但也不可用** -> 空状态 + ERROR 留痕, 不许崩

    与「没有备份文件」同处置但分支不同: `_read_backup_dict` 的 (None, "备份内容不可用") 支路
    (备份读出来是 _CORRUPT)。正向对照先行: 同一现场备份可用时必须恢复成功。
    """
    with tempfile.TemporaryDirectory() as td:
        state_file = os.path.join(td, "state.json")
        bak_file = state_file + utils.BACKUP_SUFFIX
        mgr = make_manager(state_file)
        first = {"exec_history": {"r:h": {"ts": 1.0}}}
        mgr.state = dict(first)
        mgr.ctx.state.save()
        mgr.state = {"exec_history": {"r:h": {"ts": 2.0}}}  # 第二版: .bak=first(首版无旧文件不凭空造 .bak)
        mgr.ctx.state.save()
        with open(state_file, "w", encoding="utf-8") as f:
            f.write("{not json")
        assert mgr.ctx.state.load() == {**first, "schema_version": STATE_V}, "对照: 备份可用必须恢复"
        # 备份也损坏 -> 状态从空开始, 不得崩
        with open(state_file, "w", encoding="utf-8") as f:
            f.write("{not json")
        with open(bak_file, "w", encoding="utf-8") as f:
            f.write("{also broken")
        with mock.patch.object(qb_state.logger, "error") as err:
            assert mgr.ctx.state.load() == {}
        err_msgs = [c[0][0] for c in err.call_args_list]
        assert any("备份" in m and "不可用" in m for m in err_msgs), "备份存在但不可用同样要 ERROR 留痕"


def test_load_state_invalid_encoding_treated_as_corrupt():
    """位翻转先坏编码(UnicodeDecodeError)与坏 JSON 同算损坏 —— 走告警链, 不许崩

    `_read_state_file` 把 UnicodeDecodeError 与 JSONDecodeError 并入同一 _CORRUPT 态
    (docstring 明文口径); 正向对照: 合法内容走同一路径原样返回。
    """
    with tempfile.TemporaryDirectory() as td:
        state_file = os.path.join(td, "state.json")
        mgr = make_manager(state_file)
        with open(state_file, "wb") as f:
            f.write(b"\xff\xfe{\x00}")  # 非 UTF-8 字节
        with mock.patch.object(qb_state.logger, "warning") as warn:
            assert mgr.ctx.state.load() == {}, "编码坏 = 损坏, 无备份 -> 空状态"
        assert any("损坏" in c[0][0] for c in warn.call_args_list), "编码损坏也要留 WARNING"
        with open(state_file, "w", encoding="utf-8") as f:
            json.dump({"exec_history": {"k": 1}, "schema_version": STATE_V}, f)
        assert mgr.ctx.state.load() == {"exec_history": {"k": 1}, "schema_version": STATE_V}, "对照: 合法内容原样返回"


def test_read_state_file_pins_utf8_encoding(monkeypatch):
    """守阵(issue 26-10-31-0458, 变异审计 W1): 读侧 open 必须显式 encoding="utf-8"

    背景: 变异 `_read_state_file__mutmut_3`(encoding="utf-8" -> None)与 `__mutmut_6`(丢掉
    encoding 形参)在 origin/develop 全套件 SURVIVED —— 测试宿主是 UTF-8 locale, 缺省编码
    落到 locale 仍是 utf-8, 内容面分不出差异; 而 CPython 3.13 的 open() 缺省编码走 C 层
    locale 查询, monkeypatch locale.getencoding/getpreferredencoding 实证不可达(2026-10-31)。
    回归后果: Windows GBK/cp936 生产机读 UTF-8 state(含中文规则名) -> UnicodeDecodeError
    -> 误入损坏链(.bak 回退/静默清空)或 mojibake 入库; 而 save 侧显式 utf-8 => 读写不对称。

    守阵方式与 test_exporter 的 encoding 守阵同法: builtins.open 探针把 encoding 实参本身
    钉成全平台可观测断言(不读源码文本, 故无需 mutants deselect); 中文内容往返作加强。
    红验: 读侧 encoding 改为 None 或整体删除 -> 本用例红。
    """
    import builtins

    real_open = builtins.open
    seen = {}

    def spy(file, mode="r", *args, **kwargs):
        seen[os.fspath(file)] = (mode, kwargs.get("encoding"))
        return real_open(file, mode, *args, **kwargs)

    payload = {"备注": "中文规则名", "schema_version": STATE_V}
    with tempfile.TemporaryDirectory() as td:
        state_file = os.path.join(td, "state.json")
        with real_open(state_file, "w", encoding="utf-8") as f:
            json.dump(payload, f, ensure_ascii=False)
        monkeypatch.setattr(builtins, "open", spy)

        svc = qb_state.StateService(state_file)
        assert svc.load() == payload, "对照: 合法 UTF-8 中文内容原样返回"
        assert seen.get(state_file) == ("r", "utf-8"), f"主文件读侧必须显式 utf-8: {seen}"

        # 损坏链的 .bak 读取同走 _read_state_file —— 同一守阵覆盖(备份也必须按 utf-8 读)
        bak_file = state_file + utils.BACKUP_SUFFIX
        with real_open(bak_file, "w", encoding="utf-8") as f:
            json.dump(payload, f, ensure_ascii=False)
        assert svc._read_backup_dict() == (payload, None), "对照: 备份可用"
        assert seen.get(bak_file) == ("r", "utf-8"), f"备份读侧必须显式 utf-8: {seen}"


def test_load_state_nondict_json_treated_as_corrupt():
    """守阵(变异审计 W1): 合法 JSON 但顶层非 dict(数组/标量)同算损坏 —— 告警 + 备份链兜底, 不静默清空

    「损坏时静默清空」根因的再现面: _read_state_file 的 isinstance 判据一旦放宽(变异 or True),
    [] 原样返回、load 的 isinstance 兜底接住成静默 {} —— 损坏告警与备份恢复链全被绕过。

    红验: `isinstance(data, dict)` 被变异(or True) -> 无 WARNING(告警断言红)且 .bak 不被启用(恢复断言红)。
    """
    with tempfile.TemporaryDirectory() as td:
        state_file = os.path.join(td, "state.json")
        with open(state_file, "w", encoding="utf-8") as f:
            f.write("[]")  # 合法 JSON, 顶层非 dict
        mgr = make_manager(state_file)
        with mock.patch.object(qb_state.logger, "warning") as warn:
            assert mgr.ctx.state.load() == {}, "无备份: 空状态, 但必须走损坏链"
        assert any("损坏" in c[0][0] for c in warn.call_args_list), "非 dict 顶层 = 损坏, 必须 WARNING 留痕"
        # 备份链兜底: .bak 合法 -> 恢复备份内容(而不是静默从空开始)
        with open(state_file + utils.BACKUP_SUFFIX, "w", encoding="utf-8") as f:
            json.dump({"exec_history": {"k": 1}}, f)
        assert mgr.ctx.state.load() == {"exec_history": {"k": 1}, "field_snapshots": {}, "schema_version": STATE_V}, \
            "顶层非 dict 也必须走备份恢复链(v1 备份照常过迁移)"


def test_load_state_migration_desc_recorded_and_materializable():
    """守阵(变异审计 W1): 真迁移发生时 migration_desc 必须非空且可物化落盘(计划 26-09-26-0506)

    描述丢失的回归后果: materialize_migration 早退 -> schema 迁移永不物化, 磁盘版本恒旧,
    每次启动内存重放同一条链(幂等兜底所以不炸, 但与物化设计相悖)。

    红验: `_migrate_state_dict` 的 `self.migration_desc = desc` 被变异成 None -> desc 非空断言红 +
    materialize 早退不落盘(文件存在性断言红)。
    """
    with tempfile.TemporaryDirectory() as td:
        state_file = os.path.join(td, "state.json")
        with open(state_file, "w", encoding="utf-8") as f:
            json.dump({"exec_history": {"k": 1}}, f)  # 存量: 无 schema_version = v1
        svc = qb_state.StateService(state_file)
        svc.load()
        assert svc.migration_desc, "v1 旧档装载发生真迁移, 描述必须非空"
        svc.materialize_migration(dry_run=False)
        assert read_persisted_state(state_file)["schema_version"] == STATE_V, \
            "迁移必须可物化落盘(磁盘版本章)"

        # 反向对照: 首启(文件不存在)无迁移 -> desc 为空串, materialize 不落盘(不伪造「已迁移」)
        fresh = os.path.join(td, "fresh.json")
        svc2 = qb_state.StateService(fresh)
        svc2.load()
        assert svc2.migration_desc == "", "无迁移时描述为空"
        svc2.materialize_migration(dry_run=False)
        assert not os.path.exists(fresh), "无迁移不得落盘"


def test_load_state_no_version_field_then_save_stamps():
    """schema 版本链(计划 26-09-26-0506): 旧格式文件(无字段)按 v1 识别, 在内存沿链迁到当前版本; save 后文件带当前版本章"""
    with tempfile.TemporaryDirectory() as td:
        state_file = os.path.join(td, "state.json")
        with open(state_file, "w", encoding="utf-8") as f:
            json.dump({"exec_history": {"k": 1}}, f)  # 存量文件: 无 schema_version
        mgr = make_manager(state_file)
        assert mgr.ctx.state.load() == {"exec_history": {"k": 1}, "field_snapshots": {}, "schema_version": STATE_V}, \
            "字段缺失 = v1, 内存沿链迁到当前版本(v1→v3 补空 field_snapshots)"
        mgr.state = {"exec_history": {"k": 1}}
        mgr.ctx.state.save()
        assert json.loads(open(state_file, encoding="utf-8").read()) == {
            "exec_history": {
                "k": 1
            },
            "schema_version": STATE_V,
        }, "写点统一盖版本章"


def test_load_state_future_version_fails_fast_keeps_bak():
    """未来版本 fail-fast: 抛 SchemaVersionError(不算 _CORRUPT, 不触发 .bak 回退), 现场保留"""
    with tempfile.TemporaryDirectory() as td:
        state_file = os.path.join(td, "state.json")
        mgr = make_manager(state_file)
        mgr.state = {"exec_history": {"k": 1}}
        mgr.ctx.state.save()
        mgr.state = {"exec_history": {"k": 2}}
        mgr.ctx.state.save()  # 造出 .bak
        with open(state_file, "w", encoding="utf-8") as f:
            json.dump({"schema_version": 99, "exec_history": {"k": 9}}, f)
        with pytest.raises(SchemaVersionError):
            mgr.ctx.state.load()
        # 主文件原样保留(留证); .bak 未被"回退"写坏 —— 备份里也是同一体系, 回退没有意义
        assert json.loads(open(state_file, encoding="utf-8").read())["schema_version"] == 99
        assert json.loads(open(state_file + utils.BACKUP_SUFFIX, encoding="utf-8").read())["schema_version"] == STATE_V


def test_load_state_bak_recovery_passes_migration_chain(monkeypatch):
    """.bak 回退路径同样过迁移链: 备份是旧版本 -> 内存迁移 + 写回的新文件带新版本章"""
    def step_1_2(d):
        return {**d, "v2": True}

    monkeypatch.setitem(versioning.CURRENT_VERSIONS, "state", 2)
    monkeypatch.setitem(versioning.MIGRATIONS, "state", {1: step_1_2})
    with tempfile.TemporaryDirectory() as td:
        state_file = os.path.join(td, "state.json")
        bak_file = state_file + utils.BACKUP_SUFFIX
        with open(state_file, "w", encoding="utf-8") as f:
            f.write("{not json")  # 主文件损坏
        with open(bak_file, "w", encoding="utf-8") as f:
            json.dump({"exec_history": {"k": 1}}, f)  # 备份是旧版本(无字段 = v1)
        mgr = make_manager(state_file)
        got = mgr.ctx.state.load()
        assert got["v2"] is True and got["schema_version"] == 2, "备份恢复出的状态也必须过链"
        mgr.ctx.state.materialize_migration(dry_run=False)  # 写回挂起, 持锁后物化(issue 26-11-07-0527)
        assert read_persisted_state(state_file)["schema_version"] == 2, "自愈写回带新版本章"


def test_materialize_state_migration():
    """物化方法: 描述为空(无迁移)不落盘; dry-run 仅内存生效; 正常路径落盘并带版本章"""
    with tempfile.TemporaryDirectory() as td:
        state_file = os.path.join(td, "state.json")
        mgr = make_manager(state_file)
        mgr.ctx.state.materialize_migration(dry_run=False)
        assert not os.path.exists(state_file), "无迁移不得落盘(启动即无意义重写)"
        mgr.ctx.state.migration_desc = f"v1→v{STATE_V}"
        mgr.ctx.state.materialize_migration(dry_run=True)
        assert not os.path.exists(state_file), "dry-run 仅内存生效, 不落盘"
        mgr.ctx.state.materialize_migration(dry_run=False)
        assert read_persisted_state(state_file)["schema_version"] == STATE_V


def test_state_migration_materialize_is_wired_in_run():
    """接线守阵: 物化必须挂在 run() 的 state 加载(`_reload_state()`)之后 —— 加载才有迁移描述"""
    import inspect

    from auto_qb.core.qbmanager import QbManager

    src = inspect.getsource(QbManager.run)
    i_load = src.find("self._reload_state()")
    i_mat = src.find("materialize_migration")
    assert i_load >= 0 and i_mat > i_load, "物化必须在加载之后(run() 内, 已持锁)"


def test_cleanup_orphan_tmp_removes_only_state_leftovers():
    """启动清理只认 `<state_file>.<随机>.tmp`; `.bak` / 别人的 `.tmp` / 空随机段一律不碰

    `.bak` 那条是关键反例 —— 它是恢复凭据(见 test_load_state_corrupt_falls_back_to_bak),
    清理一旦放宽成"同目录所有 .tmp/-like 文件", 就会把唯一的退路删掉。
    """
    with tempfile.TemporaryDirectory() as td:
        mgr = make_manager(os.path.join(td, "state.json"))
        orphans = [os.path.join(td, "state.json.ab12cd34.tmp"), os.path.join(td, "state.json.zz99.tmp")]
        keeps = [
            os.path.join(td, "state.json.bak"),  # 恢复凭据
            os.path.join(td, "state.json.xyzzy"),  # 中段随机但非 .tmp: 长度闸救不下, 全靠 startswith+endswith 双判据(变异审计 W1 反例)
            os.path.join(td, "web.token.tmp"),  # 别人的临时文件
            os.path.join(td, "state.json..tmp"),  # 空随机段: 不是 mkstemp 的产物
        ]
        for p in orphans + keeps:
            with open(p, "w", encoding="utf-8") as f:
                f.write("x")
        mgr.ctx.state.cleanup_orphan_tmp()
        for p in orphans:
            assert not os.path.exists(p), f"孤儿临时文件应被清理: {p}"
        for p in keeps:
            assert os.path.exists(p), f"不该被清理: {p}"
        # 幂等: 再跑一次(已无孤儿)不得误伤任何保留项
        mgr.ctx.state.cleanup_orphan_tmp()
        for p in keeps:
            assert os.path.exists(p), f"二次清理后不该消失: {p}"


def test_cleanup_orphan_tmp_missing_dir_is_nonfatal():
    """状态目录列不出来 -> 只告警不抛(启动清场不该成为新的启动失败点)"""
    with tempfile.TemporaryDirectory() as td:
        mgr = make_manager(os.path.join(td, "state.json"))
        # 目录"列不出来"用打桩模拟: 真造一个不可列目录跨平台不可靠(Windows 上 chmod 无效)
        with mock.patch.object(qb_state.os, "listdir", side_effect=OSError("denied")), \
             mock.patch.object(qb_state.logger, "warning") as warn:
            mgr.ctx.state.cleanup_orphan_tmp()  # 不应抛
        assert warn.call_count == 1


def test_cleanup_orphan_tmp_delete_failure_is_nonfatal():
    """单个文件删不掉(被占用) -> 只告警并**继续清其余**, 不抛

    钉的是循环内 `os.remove` 的异常分支: 它若向外抛, 一个被占用的文件就能让启动清场整段失效
    (顺带把后面的删除也一起带走)。
    """
    with tempfile.TemporaryDirectory() as td:
        mgr = make_manager(os.path.join(td, "state.json"))
        locked = os.path.join(td, "state.json.aaaa.tmp")
        other = os.path.join(td, "state.json.bbbb.tmp")
        for p in (locked, other):
            with open(p, "w", encoding="utf-8") as f:
                f.write("x")
        real_remove = os.remove

        def flaky(path):
            if path == locked:
                raise OSError("locked")
            real_remove(path)

        with mock.patch.object(qb_state.os, "remove", side_effect=flaky), \
             mock.patch.object(qb_state.logger, "warning") as warn:
            mgr.ctx.state.cleanup_orphan_tmp()  # 不应抛
        assert os.path.exists(locked)
        assert not os.path.exists(other), "一个删不掉不该挡住其余"
        assert any("删除孤儿临时文件失败" in c[0][0] for c in warn.call_args_list)


def test_cleanup_orphan_tmp_is_wired_after_lock():
    """接线守阵: 清理必须挂在 `self._lock.acquire()` 之后, 且在 `no_lock` 分支内

    **持锁才清**是这个方法的安全前提: 没拿到锁说明有别的实例在跑, 它的临时文件正在使用中,
    删掉等于破坏别人的写盘(而且 atomic_write 的 os.replace 会失败 ⇒ 状态丢一次更新)。
    只读模式(`--export-yaml` 等 no_lock=True)也不该有这次磁盘副作用。
    """
    import inspect

    from auto_qb.core.qbmanager import QbManager

    src = inspect.getsource(QbManager.__init__)
    i_lock = src.find("self._lock.acquire()")
    i_clean = src.find("cleanup_orphan_tmp")
    assert i_lock >= 0 and i_clean > i_lock, "清理必须在 acquire() 之后"
    assert "if not no_lock" in src[:i_clean], "清理必须只在持锁(非 no_lock)分支内"


def test_save_state_error_swallowed():
    """保存失败仅告警不抛异常"""
    with tempfile.TemporaryDirectory() as td:
        mgr = make_manager(os.path.join(td, "state.json"))
        mgr.state = {"a": 1}
        with mock.patch("builtins.open", side_effect=OSError("disk full")):
            mgr.ctx.state.save()  # 不应抛异常


def test_maybe_flush_state_periodic():
    """周期落盘: 到期触发一次并顺延到下个周期; 间隔内不重复(丢失窗口 = interval + 1 tick)"""
    with tempfile.TemporaryDirectory() as td:
        mgr = make_manager(os.path.join(td, "state.json"))
        mgr.config.state_save_interval = 120.0
        mgr.ctx.state.next_flush_at = 1000.0
        with mock.patch.object(mgr.ctx.state, "save") as m_save:
            mgr.ctx.state.maybe_flush(999.0, mgr.config.state_save_interval)
            assert m_save.call_count == 0, "未到期不落盘"
            mgr.ctx.state.maybe_flush(1000.0, mgr.config.state_save_interval)
            assert m_save.call_count == 1, "到期落盘"
            mgr.ctx.state.maybe_flush(1119.0, mgr.config.state_save_interval)
            assert m_save.call_count == 1, "间隔内不重复"
            mgr.ctx.state.maybe_flush(1120.0, mgr.config.state_save_interval)
            assert m_save.call_count == 2, "新周期到期再落盘"


def test_maybe_flush_state_disabled_zero():
    """state_save_interval=0(关闭)恒不落盘 —— 旧行为(仅优雅退出落盘)的逃生口不被误改"""
    with tempfile.TemporaryDirectory() as td:
        mgr = make_manager(os.path.join(td, "state.json"))
        mgr.config.state_save_interval = 0.0
        mgr.ctx.state.next_flush_at = 0.0
        with mock.patch.object(mgr.ctx.state, "save") as m_save:
            mgr.ctx.state.maybe_flush(10**12, mgr.config.state_save_interval)
            assert m_save.call_count == 0, "关闭时即使远超任何到期点也不落盘"


def test_dirty_exit_keeps_exec_history_after_periodic_flush():
    """验收阵(issue 26-09-21-1347): 模拟脏退出 —— 记录执行历史 → 周期落盘触发 → 实例被弃

    (不走 finally, 等价 taskkill /F) → 新实例重启加载, exec_history 必须已在盘上。
    """
    with tempfile.TemporaryDirectory() as td:
        path = os.path.join(td, "state.json")
        mgr = make_manager(path)
        mgr.config.state_save_interval = 30.0
        mgr.ctx.state.next_flush_at = 0.0  # 立即到期
        mgr.ctx.state.record_execution("example_rules.add_site_tag", "HASH1")
        mgr.ctx.state.maybe_flush(time.time(), mgr.config.state_save_interval)  # 真实写盘(非 mock)
        mgr2 = make_manager(path)  # 新实例 = 重启; 旧实例的 finally 从未执行
        assert mgr2.state["exec_history"]["example_rules.add_site_tag:HASH1"], "周期落盘后脏退出不得丢执行历史"


def test_dirty_exit_interval_zero_loses_runtime_state():
    """对照: interval=0(关闭周期落盘)时同样的脏退出丢运行期状态 —— 钉住 0 的语义 = 旧行为"""
    with tempfile.TemporaryDirectory() as td:
        path = os.path.join(td, "state.json")
        mgr = make_manager(path)
        mgr.config.state_save_interval = 0.0
        mgr.ctx.state.next_flush_at = 0.0
        mgr.ctx.state.record_execution("example_rules.add_site_tag", "HASH1")
        mgr.ctx.state.maybe_flush(time.time(), mgr.config.state_save_interval)  # 关闭: no-op
        mgr2 = make_manager(path)
        assert "exec_history" not in mgr2.state, "关闭周期落盘时运行期状态不上盘(旧行为)"


def test_record_and_get_exec_record():
    """记录/查询执行历史: key = '规则名:hash'"""
    with tempfile.TemporaryDirectory() as td:
        mgr = make_manager(os.path.join(td, "state.json"))
        mgr.ctx.state.record_execution("example_rules.add_site_tag", "HASH123")
        rec = mgr.ctx.state.get_exec_record("example_rules.add_site_tag", "HASH123")
        assert rec is not None and "ts" in rec and "date" in rec and "hour" in rec
        assert mgr.ctx.state.get_exec_record("other.rule", "HASH123") is None


def test_resolve_refs_exact_and_prefix():
    """规则引用解析: 精确 '集合.规则' / 前缀 '集合' / 去重"""
    with tempfile.TemporaryDirectory() as td:
        mgr = make_manager(os.path.join(td, "state.json"))
        exact = mgr.host.get("rules")._resolve_refs(["example_rules.add_site_tag"])
        assert [r.name for r in exact] == ["example_rules.add_site_tag"]
        prefix = mgr.host.get("rules")._resolve_refs(["example_rules"])
        assert len(prefix) == 3
        # 前缀+精确去重
        both = mgr.host.get("rules")._resolve_refs(["example_rules", "example_rules.add_site_tag"])
        assert len(both) == 3
        # 未知引用 -> 空
        assert mgr.host.get("rules")._resolve_refs(["nope"]) == []


def test_tracker_rule_refs():
    """tracker rules 引用 -> 种子绑定规则: 精确 '@set.rule' -> 只绑定该规则"""
    with tempfile.TemporaryDirectory() as td:
        mgr = make_manager(os.path.join(td, "state.json"), tracker_rules=["@example_rules.add_site_tag"])
        client = FakeClient()
        mgr.client = client
        tor = FakeTorrent(tags="")
        tor.tracker_conf = mgr.config.trackers["HHan"]  # 显式 setUp: 模拟 _refresh_torrents 匹配结果
        bound = mgr.host.get("rules")._rules_for_torrent(tor)
        assert [r.name for r in bound] == ["example_rules.add_site_tag"]


def test_rule_task_executes_only_refs():
    """种子级规则任务只执行 tracker 引用的规则(不再全量执行; 含 set_category 不会被触发)"""
    with tempfile.TemporaryDirectory() as td:
        mgr = make_manager(os.path.join(td, "state.json"), tracker_rules=["@example_rules.add_site_tag"])
        client = FakeClient()
        mgr.client = client
        tor = FakeTorrent(tags="")
        seed_store(mgr, [tor])
        tor.tracker_conf = mgr.ctx.trackers.match(tor)  # 等效 _refresh_torrents 对新增种子的处理
        rules = mgr.host.get("rules")._rules_for_torrent(tor)
        assert [r.name for r in rules] == ["example_rules.add_site_tag"], "只应绑定被引用的规则"
        for rule in rules:
            task = mgr.host.get("rules")._create_rule_task(rule, tor.hash)
            assert mgr.host.get("rules")._handle_rule(rule, task, dry_run=False) is True
        # 只应执行 add_site_tag(加标签); 未引用的 hr_done(设分类)/stop_low_ratio 不执行
        assert ("add_tags", ["HHan", "seed-3D"]) in client.calls
        assert all(c[0] != "set_category" for c in client.calls), f"未引用规则不应执行: {client.calls}"


def test_handle_rule_missing_torrent():
    """store 无该种子: _handle_rule 返回 False 任务消亡(清理由 run_due 自然承担, 不崩溃)"""
    with tempfile.TemporaryDirectory() as td:
        mgr = make_manager(os.path.join(td, "state.json"))
        client = FakeClient()
        mgr.client = client
        task = Task("rule", "t", hash="H1", store=mgr.store, interval=0)
        real = Rule("t", {"conditions": [{"state": "is_complete&is_uploading"}], "actions": []}, mgr)
        assert mgr.host.get("rules")._handle_rule(real, task, dry_run=False) is False
        assert client.calls == [], "种子不存在不应执行动作"
        # 任务清理: 种子删除后任务由 run_due 到期执行时自然消亡(handler 返回 False), 不再显式移除
        tq = mgr.task_queue
        r1 = Task("rule", "r1", hash="H1", interval=60, handler=lambda t, d: FINISHED)
        r2 = Task("rule", "r2", hash="H1", interval=60, handler=lambda t, d: FINISHED)
        r3 = Task("rule", "r3", hash="H2", interval=60, handler=lambda t, d: REQUEUE)
        tq.add_task(r1, now=1000.0)
        tq.add_task(r2, now=1000.0)
        tq.add_task(r3, now=1000.0)
        assert tq.run_due(False, now=1000.0) == 3, "删除种子的任务到期执行一轮"
        assert [t.hash for t in tq._fast] == ["H2"], "H1 任务应自然消亡, H2 保留"


def test_handle_rule_process_ok():
    """_handle_rule: 正常执行规则 -> True 任务保留"""
    with tempfile.TemporaryDirectory() as td:
        mgr = make_manager(os.path.join(td, "state.json"))
        client = FakeClient()
        mgr.client = client
        # 显式给 FakeTorrent 配 conf: 模拟 _refresh_torrents 阶段的 tracker_conf 匹配结果
        # (不依赖隐式 make_ctx, 让 setUp 显式)
        tor = FakeTorrent(tags="")
        tor.tracker_conf = mgr.config.trackers["HHan"]
        client.torrents["HASH123"] = tor
        seed_store(mgr)
        rule = Rule("t", {"actions": [{"add_tags": ["X"]}]}, mgr)
        task = Task("rule", "t", hash="HASH123", store=mgr.store, interval=0)
        assert mgr.host.get("rules")._handle_rule(rule, task, dry_run=False) is True
        assert ("add_tags", ["X"]) in client.calls


def test_handle_rule_process_error():
    """_handle_rule: 规则执行抛异常 -> 捕获并返回 True"""
    with tempfile.TemporaryDirectory() as td:
        mgr = make_manager(os.path.join(td, "state.json"))
        client = FakeClient()
        mgr.client = client
        client.torrents["HASH123"] = FakeTorrent(tags="")
        seed_store(mgr)
        rule = mock.MagicMock()
        rule.process.side_effect = RuntimeError("boom")
        task = Task("rule", "t", hash="HASH123", store=mgr.store, interval=0)
        assert mgr.host.get("rules")._handle_rule(rule, task, dry_run=False) is True


def test_load_rules_skips_non_dict_group():
    """load_rules: 非 dict 规则组 -> 跳过该组不崩溃"""
    with tempfile.TemporaryDirectory() as td:
        mgr = make_manager(os.path.join(td, "state.json"))
        mgr.host.get("rules").rules = []
        mgr.config.rules_config = {
            "bad_group": ["not", "a", "dict"],
            "example_rules": {
                "only_rule": {
                    "actions": []
                }
            },
        }
        mgr.host.get("rules").load_rules()
        assert [r.name for r in mgr.host.get("rules").rules] == ["example_rules.only_rule"]
        assert [r.name for r in mgr.host.get("rules").enabled_rules] == ["example_rules.only_rule"]


def test_rules_for_torrent_uninitialized_conf_raises():
    """_rules_for_torrent: 上游未走 refresh (tracker_conf=None) 早暴露 AttributeError, 不静默兜底

    哲学: 防御性 fallback 隐藏调用路径错误, 这里反之让 NoneType.rules 早崩溃
    暴露"种子入 store 后未走 _match_tracker_conf"的设计错误。
    """
    with tempfile.TemporaryDirectory() as td:
        mgr = make_manager(os.path.join(td, "state.json"))
        client = FakeClient()
        mgr.client = client
        with pytest.raises(AttributeError):
            mgr.host.get("rules")._rules_for_torrent(FakeTorrent(tags=""))


def test_rule_task_no_enabled_rules():
    """无启用规则: 引用解析空 -> 种子不绑定规则任务"""
    with tempfile.TemporaryDirectory() as td:
        mgr = make_manager(os.path.join(td, "state.json"), tracker_rules=["@example_rules"])
        client = FakeClient()
        mgr.client = client
        mgr.host.get("rules").enabled_rules = []
        tor = FakeTorrent(tags="")
        tor.tracker_conf = mgr.config.trackers["HHan"]
        assert mgr.host.get("rules")._rules_for_torrent(tor) == []


def test_rules_for_torrent_all_refs():
    """tracker rules 引用整个规则集(@example_rules) -> 绑定全部启用规则; 无引用 -> 不绑定"""
    with tempfile.TemporaryDirectory() as td:
        mgr = make_manager(os.path.join(td, "state.json"), tracker_rules=["@example_rules"])
        client = FakeClient()
        mgr.client = client
        tor = FakeTorrent(tags="")
        tor.tracker_conf = mgr.config.trackers["HHan"]
        bound = mgr.host.get("rules")._rules_for_torrent(tor)
        names = {r.name for r in bound}
        assert names == {"example_rules.add_site_tag", "example_rules.hr_done", "example_rules.stop_low_ratio"}
        # 无 tracker 引用: 种子不绑定任何规则(不再回退执行全部启用规则)
        mgr2 = make_manager(os.path.join(td, "state.json"))  # tracker_rules=None -> conf.rules=[]
        client2 = FakeClient()
        mgr2.client = client2
        tor2 = FakeTorrent(tags="")
        tor2.tracker_conf = mgr2.config.trackers["HHan"]
        assert mgr2.host.get("rules")._rules_for_torrent(tor2) == []


def test_rules_for_torrent_unresolved_refs():
    """tracker 引用存在但规则解析为空 -> 种子不绑定规则不执行任何动作"""
    with tempfile.TemporaryDirectory() as td:
        mgr = make_manager(os.path.join(td, "state.json"), tracker_rules=["@nonexistent.rule"])
        client = FakeClient()
        mgr.client = client
        tor = FakeTorrent(tags="")
        tor.tracker_conf = mgr.config.trackers["HHan"]
        assert mgr.host.get("rules")._rules_for_torrent(tor) == []


def test_rules_for_torrent_ignores_non_ref():
    """tracker rules 中非 @ 前缀项(旧 ignore_next_rule_error 标志)不被收集为规则引用"""
    with tempfile.TemporaryDirectory() as td:
        mgr = make_manager(
            os.path.join(td, "state.json"),
            tracker_rules=["@example_rules.add_site_tag", "ignore_next_rule_error: true"],
        )
        client = FakeClient()
        mgr.client = client
        tor = FakeTorrent(tags="")
        tor.tracker_conf = mgr.config.trackers["HHan"]
        bound = mgr.host.get("rules")._rules_for_torrent(tor)
        assert [r.name for r in bound] == ["example_rules.add_site_tag"]


def test_rule_process_resumes_from_breakpoint():
    """断点续跑: 起点必须取 task.resume_index, 断点前已成功的动作不得重复执行

    起点被改成恒 0 时, 校验 pending 恢复的续跑轮会把前面的真实种子动作(改分类/停种/移动)
    再执行一遍。
    """
    with tempfile.TemporaryDirectory() as td:
        mgr = make_manager(os.path.join(td, "state.json"))
        client = FakeClient()
        mgr.client = client
        tor = FakeTorrent(tags="")
        tor.tracker_conf = mgr.config.trackers["HHan"]
        client.torrents["HASH123"] = tor
        seed_store(mgr)
        rule = Rule("t", {"actions": [{"add_tags": ["FIRST"]}, {"add_tags": ["SECOND"]}]}, mgr)
        task = Task("rule", "t", hash="HASH123", store=mgr.store, interval=0)
        task.resume_index = 1  # 第 0 个动作已成功(pending 恢复, 断点=下一个动作索引)
        assert mgr.host.get("rules")._handle_rule(rule, task, dry_run=False) is True
        assert ("add_tags", ["SECOND"]) in client.calls, "断点后的动作应继续执行"
        assert ("add_tags", ["FIRST"]) not in client.calls, "断点前已成功的动作不得重复执行"
        assert task.resume_index is None, "续跑完成后断点应被消费"
