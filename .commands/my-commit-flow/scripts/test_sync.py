"""sync.py 的场景测试 —— **fake 为主、少量真 git 冒烟**, 覆盖 v3 同步行分类与线性历史承诺。

正常路径 / 参数 / 输出契约 / 生成物自动化解 / 选择映射 / 落后脏重叠拒绝 / 分叉 rebase 线性 /
选择映射真合并均由包内 `_fake_git.ScriptedGit` 脚本化接缝驱动(不碰生产逻辑, 行为断言迁到产物/调用策略);
同步是写状态的操作, 只留 1 条真 git 冒烟守阵 `test_diverged_conflict_rolls_back`(写状态拒绝 + 回滚,
证明假接缝与真 git 同契约), 跑真 git 临时仓库(本地 bare 远端, 建在 pytest 的 tmp_path 下);
判据引用 kb.pit show refs-ref-ship-commit-head-refs-heads-branch-loose 的环境约束。

## 测试计划
- test_in_sync_reports_same_hash        齐平 → 已同步 <hash>(HEAD 不变)

v3.1 步骤行(「改写留痕」; 纪律见 `_pipeline.py`「步骤登记」段 —— 真发生了才报, 改写必带 旧→新):
- test_no_steps_when_nothing_happened   齐平 → 零步骤行(没发生的不报, 沉默即成功不倒退)
- test_step_line_traces_head_rewrite    快进 → 一行 旧hash→新hash, 链尾 == 结果行 hash
- test_dirty_fast_forward_step_says_kept  落后+树脏快进 → 写明本地未提交改动原样保留
- test_rebase_step_explains_hash_change 分叉 rebase → 写明「重放 N 笔 旧→新」(hash 变化头号疑惑源)
- test_rebase_then_amend_steps_are_in_order 一次同步连改两次 HEAD → 两行按发生顺序排(链子不倒)
- test_main_prints_steps_above_result   main(): 步骤行在上面, 结果行压尾
- test_ahead_only_is_noop               本地领先(未推送) → 已同步, 零步骤行, 推送即快进
- test_behind_clean_fast_forwards       纯落后+树净 → 同步成功, HEAD == 远端 tip
- test_behind_dirty_without_overlap_ok  落后+树脏无重叠 → 同步成功, 本地改动原样保留
- test_behind_dirty_overlap_refuses     落后+脏重叠 → 失败(重叠), HEAD 与脏文件原样; 失败行自带解锁配方
- test_diverged_rebases_linear          分叉(不同文件) → rebase 保线性: 零 merge commit, 提交内容不变
- test_diverged_conflict_rolls_back     分叉同文件冲突 → 「同步失败需解决冲突 本地<x> 远端<y>」,
                                        rebase 已回滚(无残留状态, HEAD 不变)
- test_diverged_dirty_refuses           分叉+树脏 → 失败(自带解锁配方, 不再给「先提交」这条死锁指引)
- test_dirty_block_flag_recognized      脏类失败行被 is_dirty_block 认出; 冲突/离线类不被认成脏类
- test_offline_reports_unreachable      远端不可达 → 拿不到远端
- test_remote_branch_absent_reports_unpushed  远端通但无同名分支 → 只报「不存在(分支未推送, 非离线)」事实,
                                       不塞 push -u 指引, 不写「离线?/联网后重跑」(旧文案误导人查网络)
- test_staged_overflow_refuses          staged 暴增 → 拒绝(ref 回退信号)
- test_main_prints_one_line_contract    main() 输出形态: 无步骤时成功一行 / 冲突行恰为约定模板
- test_cli_flag_reaches_main_without_running_sync  裸调 main() 时 sys.argv 的参数必须到达
                                        (旧 `argv or []` 把 --help/--safety 丢掉 → 真同步一次)
- test_cli_unknown_flag_exits_without_action        陌生参数 Exit(2), 不下沉到 run_sync()
- test_main_empty_list_still_is_the_action_entry    显式空表([])仍是无参动作入口

生成物冲突自动化解(计划 26-10-03-1544; 用「假生成器」小脚本当白名单与重建命令, 与库内容解耦):
- test_behind_dirty_overlap_generated_autoresolves  落后+脏重叠且重叠=生成物 → 自动丢弃+快进+重跑; 成功行含标记; 内容==生成结果
- test_behind_dirty_overlap_handwritten_refuses     落后+重叠含非生成物 → 仍失败; HEAD 与脏文件原样(现状回归)
- test_diverged_conflict_generated_autoresolves     分叉冲突仅在生成物 → 自动解决; 零 merge commit(线性); 内容==生成结果
- test_diverged_conflict_handwritten_rolls_back     分叉冲突含手写文件 → 回滚; 失败行逐字不变(现状回归)
- test_autoresolve_whitelist_unavailable_refuses    白名单取不到 → 失败; 仓库状态与跑之前一致
- test_autoresolve_regen_failure_rolls_back         重跑 rc≠0 → 失败; 仓库状态与跑之前一致
- test_autoresolve_check_red_refuses                自证红 → 失败; 仓库状态与跑之前一致
- test_autoresolve_is_idempotent                    化解成功后重跑 sync → 已同步
- test_autoresolve_step_says_discarded              自动化解 → 步骤行写明「重叠 N 处全在生成物 → 丢弃本地那份」

暂存面与观测面(2026-11-01, issue 26-11-01-2140):
- test_diverged_new_generated_path_autoresolves     远端新基引入新生成物路径 + 本地重叠提交 → 自动化解;
                                                    新路径件被重跑后**入库**(不再因 MM 态 continue 被拒)
- test_conflict_failure_line_lists_conflicts        失败行自带冲突清单: 非生成物冲突给出路径(不再裸「需解决冲突」)

选择映射撞车裁决(S6/D7, 与生成物同通道):
- test_diverged_selection_map_conflict_merges      两侧各改一条映射 → 同通道裁决: 足迹按平台并集、
                                                    ts=max / base 取较老 / hash 取新, rebase 不阻塞;
                                                    结果行只报「选择映射裁决 1 处」不计入生成物重跑
- test_diverged_selection_map_corrupt_side_fails_closed  一侧坏 JSON → 写 schema 无效映射, rebase 照常完成,
                                                    消费端 load_map 拒收 → fail-closed 全跑
- test_diverged_selection_map_missing_stage_side_invalid 仅一侧存在(modify/delete) → 无效映射, rebase 完成
- test_diverged_selection_map_collector_import_fails     collector 不可导入 → 无效映射, rebase 完成
- test_selection_map_collector_confined_to_root          外置 collector 路径仓库根 confined + 合法字符集校验,
                                                        绝对路径 / .. 穿越 / 盘符 / 非法字符拒加载(F5)
- test_selection_map_rel_confined_to_root                F18: selection_map_rel 越界/非法字符在 _merge_selection_map 与
                                                        _resolve_rebase 中统一拒并 fail-closed, 合法相对路径放行
- test_diverged_selection_map_only_ignores_generator     纯映射撞车不依赖生成器白名单/重跑
- test_diverged_selection_map_plus_generated_merges      映射 + 白名单生成物同轮冲突 → 两者均落库
- test_diverged_selection_map_plus_handwritten_rolls_back 映射 + 手写冲突 → 整体回滚
- test_synthetic_collector_matches_real                本仓全量等价守卫: 真 collector 与合成夹具的
                                                    load_map / merge_maps 多组输入输出逐一比对(以根
                                                    scripts/ 目录判单拷, 在位即断言真 collector 存在)
                                                    (以上映射撞车用例: 本仓复制真 collector 脚本;
                                                    单拷环境用内嵌等价合成 collector 夹具, 裁决走真代码)

危险操作前静默备份(计划 26-12-14-2136):
- test_sync_without_bank_config_never_calls_backup  无 backup.bankPath: sync 输出契约逐字不变, backup 绝不被调用(完全无感)
- test_sync_with_bank_config_calls_backup_silently  已配置: sync 输出契约仍逐字不变, backup 静默执行过(marker 证明)
- test_backup_failure_is_silent                    已配置但 backup 非 0 退出 + 双流噪声: 静默跳过, 结果行与退出码逐字不变(误加 check=True / stderr 透出都拦住)
- test_sync_dedup_backup_exception_passes_no_backup_ok  F26: TimeoutExpired/OSError -> False, pre 不带 --backup-ok 且不写 alternates

开工 venv 路径自愈(2026-12-17): heal_venv.py 探针放在真实工作树根(快照自举后 __file__ 指向仓库外):
- test_sync_heal_script_absent_is_noop              无 heal_venv.py: 输出契约逐字不变, 不报错(老 clone / 精简仓)
- test_sync_calls_heal_silently_with_root           heal 脚本存在: 静默执行过(marker + argv 带 --root <真根>), 输出契约不变(capfd 抓 fd 级噪声)
- test_heal_failure_or_noise_is_silent              heal 非 0 + 双流噪声: 静默跳过, 结果行/退出码逐字不变(capfd 抓子进程 fd 透出)
- test_heal_timeout_is_silent                       heal 抛 TimeoutExpired: 静默跳过, 无 traceback, 结果行/退出码逐字不变(r2-N1)

fake 接缝契约(r1 评审 F4):
- test_fake_git_default_check_fail_closed  替身 git 默认 check=True 与生产接缝一致, 非零 rc 抛错

(注: 旧的「配置被自我改写后的重取」4 条守阵已随快照自举退役 —— 快照语义下自动化解一律用本进程
启动时那份配置, 不重取; 机制守阵迁到 test_snapshot.py。)

逐用例清单 (与 def test_* 逐条对账):
- test_ahead_only_is_noop: 本地领先(未推送) → 已同步, 零步骤行, 推送即快进
- test_autoresolve_check_red_refuses: 自证红 → 失败; 仓库状态与跑之前一致
- test_autoresolve_is_idempotent: 化解成功后重跑 sync → 已同步(幂等)
- test_autoresolve_regen_failure_rolls_back: 重跑 rc≠0 → 失败; 仓库状态与跑之前一致
- test_autoresolve_step_says_discarded: 自动化解 → 步骤行写明「重叠 N 处全在生成物 → 丢弃本地那份」
- test_autoresolve_whitelist_unavailable_refuses: 白名单取不到 → 失败; 仓库状态与跑之前一致
- test_backup_failure_is_silent: 已配置但 backup 非 0 + 双流噪声 → 静默跳过, 输出与退出码不变
- test_behind_clean_fast_forwards: 纯落后+树净 → 同步成功, HEAD == 远端 tip
- test_behind_dirty_overlap_generated_autoresolves: 落后+脏重叠且重叠=生成物 → 自动丢弃+快进+重跑
- test_behind_dirty_overlap_handwritten_refuses: 落后+重叠含非生成物 → 仍失败; HEAD 与脏文件原样
- test_behind_dirty_overlap_refuses: 落后+脏重叠 → 失败(自带解锁配方), HEAD 与脏文件原样
- test_behind_dirty_without_overlap_ok: 落后+树脏无重叠 → 同步成功, 本地改动原样保留
- test_cli_flag_reaches_main_without_running_sync: 裸调 main() 时 sys.argv 参数必须到达(不真跑同步)
- test_cli_unknown_flag_exits_without_action: 陌生参数 Exit(2), 不下沉到 run_sync()
- test_conflict_failure_line_lists_conflicts: 失败行自带非生成物冲突路径清单
- test_d22_lag_probe_reads_ls_remote_only: D22 判滞后只用 ls-remote 不读 refs/remotes/*
- test_dirty_block_flag_recognized: 脏类失败行被 is_dirty_block 认出; 冲突/离线类不被认成脏类
- test_dirty_fast_forward_step_says_kept: 落后+树脏快进 → 写明本地未提交改动原样保留
- test_diverged_conflict_generated_autoresolves: 分叉冲突仅在生成物 → 自动解决; 零 merge commit
- test_diverged_conflict_handwritten_rolls_back: 分叉冲突含手写文件 → 回滚; 失败行逐字不变
- test_diverged_conflict_rolls_back: 分叉同文件冲突 → 约定失败行 + 自动回滚(无残留, HEAD 不变)
- test_diverged_dirty_refuses: 分叉+树脏 → 失败(自带解锁配方)
- test_diverged_new_generated_path_autoresolves: 远端新基引入新生成物路径 + 本地重叠提交 → 自动化解且入库
- test_diverged_rebases_linear: 分叉(不同文件) → rebase 保线性: 零 merge commit, 提交内容不变
- test_diverged_selection_map_collector_import_fails: collector 不可导入 → 写无效映射, rebase 完成
- test_diverged_selection_map_conflict_merges: 两侧各改一条映射 → 同通道裁决, rebase 不阻塞
- test_diverged_selection_map_corrupt_side_fails_closed: 一侧坏 JSON → 写 schema 无效映射, 消费端 fail-closed
- test_diverged_selection_map_missing_stage_side_invalid: 仅一侧存在(modify/delete) → 无效映射, rebase 完成
- test_diverged_selection_map_only_ignores_generator: 纯映射撞车不依赖生成器白名单/重跑
- test_diverged_selection_map_plus_generated_merges: 映射 + 白名单生成物同轮冲突 → 两者均落库
- test_diverged_selection_map_plus_handwritten_rolls_back: 映射 + 手写冲突 → 整体回滚
- test_fake_git_default_check_fail_closed: 替身 git 默认 check=True 与生产接缝一致, 非零 rc 抛错
- test_heal_failure_or_noise_is_silent: heal 非 0 + 双流噪声 → 静默跳过, 结果行/退出码逐字不变
- test_heal_timeout_is_silent: heal 抛 TimeoutExpired → 静默跳过, 无 traceback, 输出不变
- test_in_sync_reports_same_hash: 齐平 → 已同步 <hash>(HEAD 不变)
- test_main_empty_list_still_is_the_action_entry: 显式空表([])仍是无参动作入口
- test_main_prints_one_line_contract: main() 输出形态: 无步骤时成功一行 / 冲突行恰为约定模板
- test_main_prints_steps_above_result: main(): 步骤行在上面, 结果行压尾
- test_no_steps_when_nothing_happened: 齐平 → 零步骤行(没发生的不报)
- test_offline_reports_unreachable: 远端不可达 → 拿不到远端
- test_rebase_step_explains_hash_change: 分叉 rebase → 写明「重放 N 笔 旧→新」
- test_rebase_then_amend_steps_are_in_order: 一次同步连改两次 HEAD → 两行按发生顺序排
- test_remote_branch_absent_reports_unpushed: 远端通但无同名分支 → 只报「不存在(分支未推送, 非离线)」事实
- test_staged_overflow_refuses: staged 暴增 → 拒绝(ref 回退信号)
- test_step_line_traces_head_rewrite: 快进 → 一行 旧hash→新hash, 链尾 == 结果行 hash
- test_selection_map_collector_confined_to_root: 外置 collector 路径越界/非法字符拒加载, 合法相对路径放行
- test_selection_map_rel_confined_to_root: 外置 selection_map_rel 越界即拒, 不写仓库外
- test_synthetic_collector_matches_real: 本仓全量比对真 collector 与合成夹具的 load_map/merge_maps 等价性
- test_sync_calls_heal_silently_with_root: heal 脚本存在 → 静默执行过(argv 带 --root 真根), 输出契约不变
- test_sync_dedup_backup_exception_passes_no_backup_ok: F26: TimeoutExpired/OSError → False, pre 不带 --backup-ok 且不写 alternates
- test_sync_dedup_backup_failure_passes_no_backup_ok: backup 非 0 时 pre 不带 --backup-ok 且不写链
- test_sync_dedup_failure_and_timeout_are_silent: 维护档失败与超时静默跳过
- test_sync_dedup_hooks_fixed_order_and_silent: D19 维护档固定顺序且静默不改输出契约
- test_sync_dedup_post_skipped_on_sync_failure_or_overflow: 同步失败或溢出拒跑时跳过 post 钩子
- test_sync_dedup_timeouts_cover_pre_and_post: F3/F6/F7/F12: 先恒验 sync_mod 的 pre/post 超时常量与实传超时, 再按 disk_dedup.DEFAULT_GIT_TIMEOUT 与 --reclaim 子进程上限核父子预算联动闭合(仅预算推导部分在单拷环境显式 skip, 本仓全量仍真执行)
- test_sync_dedup_without_backup_config_passes_no_backup_ok: 无 backup.bankPath 时 pre 不带 --backup-ok
- test_sync_heal_script_absent_is_noop: 无 heal_venv.py → 输出契约逐字不变, 不报错
- test_sync_with_bank_config_calls_backup_silently: 已配置 → 输出契约逐字不变, backup 静默执行过
- test_sync_without_bank_config_never_calls_backup: 无 backup.bankPath → 输出契约逐字不变, backup 绝不被调用
"""

from __future__ import annotations

import ast
import contextlib
import importlib.util
import inspect
import io
import json
import os
import re
import runpy
import shlex
import shutil
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
REPO_ROOT = Path(__file__).resolve().parents[3]

import sync as sync_mod  # noqa: E402
from _fake_git import FakeProc, ScriptedGit  # noqa: E402
from _pipeline import run_capture  # noqa: E402
from _ship_config import find_root  # noqa: E402

PKG = Path(__file__).resolve().parent.parent
HASH_RE = re.compile(r"^[0-9a-f]{8}$")
MAP_REL = "memory-bank/testing/test-selection-map.json"  # 本仓回填的 selection_map_rel 原值
ROOT_SCRIPTS = REPO_ROOT / "scripts"
REAL_COLLECTOR = ROOT_SCRIPTS / "collect_test_selection_map.py"


def _git(cwd: Path, *args: str) -> str:
    # 走 run_capture 而非裸 subprocess.run: Windows 上高负载 + 大量 spawn 时
    # `CreateProcess` / `communicate()` 会**无限挂住**(根因见 _pipeline.run_capture 注释),
    # 裸调会把整条 test_sync / 提交闸门冻死 —— 见 kb.pit show parallel-run-n-0-my-commit-flow-2026-10-03。
    proc = run_capture(["git", *args], cwd=cwd)
    assert proc.returncode == 0, f"git {' '.join(args)} 失败: {proc.stderr}"
    return proc.stdout.strip()


def _commit_file(repo: Path, name: str, content: str, msg: str) -> None:
    (repo / name).parent.mkdir(parents=True, exist_ok=True)  # 新生成物路径可能带新目录(issue 26-11-01-2140 回归)
    (repo / name).write_text(content, encoding="utf-8")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-m", msg)


@pytest.fixture()
def env(tmp_path, monkeypatch):
    """bare 远端 origin.git + 工作仓 a(已推送 base 提交); cwd 钉在 a, 配置指向本包。"""
    monkeypatch.setenv("COMMAND_FLOW_PACK_DIR", str(PKG))
    origin = tmp_path / "origin.git"
    _git(tmp_path, "init", "--bare", "-b", "develop", origin.name)
    a = tmp_path / "a"
    _git(tmp_path, "init", "-b", "develop", "a")
    _git(a, "config", "user.email", "t@t")
    _git(a, "config", "user.name", "t")
    _commit_file(a, "base.txt", "base\n", "base")
    _git(a, "remote", "add", "origin", str(origin))
    _git(a, "push", "-u", "origin", "develop")
    monkeypatch.chdir(a)
    return SimpleNamespace(tmp=tmp_path, origin=origin, a=a)


def _push_remote_commit(env: dict, name: str, content: str, msg: str = "remote") -> Path:
    """第二个工作仓 b: 模拟"别的 clone 推了新提交"(仅保留给真实状态机冒烟用例)。"""
    b = env.tmp / "b"
    if not b.exists():
        _git(env.tmp, "clone", "-b", "develop", env.origin.name, "b")
        _git(b, "config", "user.email", "t@t")
        _git(b, "config", "user.name", "t")
    _commit_file(b, name, content, msg)
    _git(b, "push", "origin", "develop")
    return b


# ------------------------------------------------------------------ fake 接缝夹具(计划 26-12-22-0428 D3/D9)
# 只替换 git 调用接缝: run_sync / _resolve_rebase / _resolve_behind_overlap / 生成器脚本与产物
# 全走生产代码; 写状态的拒绝/回滚/远端前移另有真 git 冒烟守阵。
H0, H1, H2, H3 = "1" * 40, "2" * 40, "3" * 40, "4" * 40


def _fake_env(tmp_path, monkeypatch, *, head: str = H0, remote: str | None = H1,
              left_right: str = "0 0", staged=(), unstaged=(), responses=None,
              silent: bool = True):
    """最小工作树 + 脚本化 git 接缝; 返回与真 env 同形的 SimpleNamespace, 另带 g(调用记录器)。"""
    tmp = tmp_path
    a = tmp / "a"
    a.mkdir(exist_ok=True)
    monkeypatch.chdir(a)
    monkeypatch.setenv("COMMAND_FLOW_PACK_DIR", str(PKG))
    base = {
        "ls-remote": (f"{remote}\trefs/heads/develop\n" if remote
                      else FakeProc("", "fatal: unable to access 'origin/'", 128)),
        "rev-list --left-right --count": left_right + "\n",
    }
    base.update(responses or {})
    g = ScriptedGit(head=head, root=str(a).replace("\\", "/"), staged=staged,
                    unstaged=unstaged, responses=base)
    g.install(monkeypatch, sync_mod, silent=silent)
    # 单拷环境等价合成 fixture: 根 scripts/ 整体缺失时才落一份等价纯函数脚本,
    # 让 _load_collector 仍然加载 load_map / merge_maps 真代码; 根 scripts/ 在位则断言真 collector 存在。
    if not ROOT_SCRIPTS.is_dir():
        sdir = a / "scripts"
        sdir.mkdir(exist_ok=True)
        (sdir / "collect_test_selection_map.py").write_text(SYNTHETIC_COLLECTOR, encoding="utf-8")
    else:
        assert REAL_COLLECTOR.is_file(), "根 scripts/ 在位但缺真 collector"
    # _ship_config.resolve_main_remote / resolve_branch 直接读 _pipeline.git, 不走 sync 的接缝 —— 一并钉住
    monkeypatch.setattr(sync_mod, "resolve_main_remote", lambda cfg: ("origin", "origin.git"))
    monkeypatch.setattr(sync_mod, "resolve_branch", lambda cfg: cfg.get("branch") or "develop")
    return SimpleNamespace(tmp=tmp, a=a, g=g, origin=tmp / "origin.git")


def _moves_head(sha: str) -> str:
    """脚本化快进 / rebase 落地 / amend: 更新假 HEAD 并返回 rc=0。"""
    return "@HEAD:" + sha


def _rebase_conflict(*conflicts: str):
    return FakeProc("", "error: could not apply", 1)


def _unmerged(*paths: str) -> str:
    """`git diff --name-only --diff-filter=U` 的 stdout。"""
    return "".join(p + "\n" for p in paths)


def _behind_gen_responses(*, ff_ok: bool = True) -> dict:
    """`_resolve_behind_overlap` 的脚本化命令面(生成物白名单由假生成器脚本真跑)。

    第一次 merge --ff-only(主流程)被树脏挡下; 自动化解丢弃本地那份后第二次才快进成功。
    """
    seen = []

    def _merge(_argv):
        seen.append(1)
        if len(seen) == 1:
            return FakeProc("", "error: Your local changes would be overwritten", 1)
        return _moves_head(H1) if ff_ok else FakeProc("", "error: still blocked", 1)

    return {
        "merge --ff-only": _merge,
        "diff --name-only HEAD": "gen/a.md\n",
        "diff --name-only --diff-filter=M": "gen/a.md\n",
        "diff --cached --name-only --diff-filter=M": "",
        "cat-file -e": FakeProc(),
        "status --porcelain -uall": " M gen/a.md\n",
        "checkout HEAD": FakeProc(),
    }


def _rebase_gen_responses(*, extra_changed: str = "") -> dict:
    """`_resolve_rebase` 的脚本化命令面(生成物白名单 / 重跑 / 自证由假生成器真跑)。"""
    seen = []

    def _status(_argv):
        seen.append(1)
        # 首次(冲突循环内)重跑写出生成物; rebase --continue 之后冲突件已入库, 只剩 extra_changed
        return (" M gen/a.md\n" if len(seen) == 1 else "") + extra_changed

    return {
        "rebase": _rebase_conflict("gen/a.md"),
        "diff --name-only --diff-filter=U": _unmerged("gen/a.md"),
        "checkout --ours": FakeProc(),
        "status --porcelain -uall": _status,
        "add": FakeProc(),
        "rebase --continue": _moves_head(H2),
        "commit --amend --no-edit": _moves_head(H3),
    }


def _map_stage_responses(local: str, remote: str) -> dict:
    """`_merge_selection_map` 两侧 stage blob 的脚本化响应。"""
    return {
        "show :2:": local if local is not None else FakeProc("", "fatal: path does not exist", 128),
        "show :3:": remote if remote is not None else FakeProc("", "fatal: path does not exist", 128),
    }


# ------------------------------------------------------------------ 生成物自动化解夹具
# 用一个「假生成器」小脚本当白名单(--list)与重建/自证命令: 写固定内容, 与真实 memory-bank 解耦,
# 也不受库内索引真实漂移影响。配置指向它即可(见 _install_fake_generator)。
NL = chr(10)


def _gen_content(path: str) -> str:
    return "generated:" + path + NL


# 注意: 模板里**不出现任何反斜杠**(用 chr(10) 代换行), 免得跨工具/跨平台的转义差异污染夹具。
FAKE_GEN = '''import sys
from pathlib import Path

PATHS = {paths!r}
TAG = {tag!r}
LIST_OK = {list_ok!r}
REGEN_OK = {regen_ok!r}
CHECK_OK = {check_ok!r}


def content(p):
    return "generated:" + TAG + p + chr(10)


def main():
    args = sys.argv[1:]
    if "--list" in args:
        if not LIST_OK:
            return 3
        for p in PATHS:
            print(p)
        return 0
    if "--check" in args:
        if not CHECK_OK:
            return 1
        for p in PATHS:
            f = Path(p)
            if not f.exists() or f.read_text(encoding="utf-8") != content(p):
                return 1
        return 0
    if not REGEN_OK:
        return 1
    for p in PATHS:
        f = Path(p)
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(content(p), encoding="utf-8")
    return 0


raise SystemExit(main())
'''

CONFIG_TEMPLATE = '''confirmed = true
branch = ""
main_candidates = ["origin"]
auto_resolve_generated = {auto}
generated_list_cmd = '<python> "{gen}" --list'
generated_regen_cmd = '<python> "{gen}"'
selection_map_rel = "memory-bank/testing/test-selection-map.json"
selection_map_collector = "scripts/collect_test_selection_map.py"
'''


def _cfg_text(gen: Path, *, auto: str = "true") -> str:
    """外置配置文本(生成器写绝对 posix 路径) —— `auto` 用字符串, TOML 只认小写 true/false。"""
    return CONFIG_TEMPLATE.format(gen=gen.as_posix(), auto=auto)


def _install_fake_generator(
    env: dict,
    monkeypatch,
    paths=("gen/a.md", ),
    tag: str = "",
    list_ok: bool = True,
    regen_ok: bool = True,
    check_ok: bool = True
) -> Path:
    """把外置配置指向一个「假生成器」—— 覆盖 COMMAND_FLOW_PACK_DIR, 用临时包目录当配置源。"""
    gen = env.tmp / "fake_gen.py"
    gen.write_text(
        FAKE_GEN.format(paths=list(paths), tag=tag, list_ok=list_ok, regen_ok=regen_ok, check_ok=check_ok),
        encoding="utf-8"
    )
    pack = env.tmp / "pack"
    pack.mkdir(exist_ok=True)
    (pack / ".my-commit-flow.toml").write_text(_cfg_text(gen), encoding="utf-8")
    monkeypatch.setenv("COMMAND_FLOW_PACK_DIR", str(pack))

    # 进程内执行接缝: 生产 _whitelist/_regen/_self_check 经 sync_mod._expand_and_run 起真 python
    # 子进程跑 fake_gen.py(--list / 默认 regen / --check), 单次 0.5s+。这里只钉这一个接缝:
    # 命令含 fake_gen.py 的调用改为 runpy 在进程内跑同一份脚本(注入 argv / 捕获 stdout / 传 cwd),
    # 返回 CompletedProcess 形状与原子进程逐字一致; 其它命令原样走生产函数。三条分支与失败路径
    # 仍由 FAKE_GEN 脚本本体裁决, 测试不另写一套逻辑, 断言口径不变。
    real_expand = sync_mod._expand_and_run

    def _inproc_expand(cmd: str, root: str, timeout: int = 120):
        argv = shlex.split(cmd)
        if not any(Path(tok).name == gen.name for tok in argv):
            return real_expand(cmd, root, timeout)
        script = next(tok for tok in argv if Path(tok).name == gen.name)
        script_argv = [script, *argv[argv.index(script) + 1:]]
        buf = io.StringIO()
        saved_argv, saved_cwd = sys.argv, os.getcwd()
        rc = 0
        try:
            sys.argv = script_argv
            os.chdir(root)
            with contextlib.redirect_stdout(buf):
                try:
                    runpy.run_path(script, run_name="__main__")
                except SystemExit as exc:  # FAKE_GEN 用 raise SystemExit(main()) 返回 rc
                    rc = exc.code if isinstance(exc.code, int) else (0 if exc.code is None else 1)
        finally:
            os.chdir(saved_cwd)
            sys.argv = saved_argv
        return subprocess.CompletedProcess(argv, rc, buf.getvalue(), "")

    monkeypatch.setattr(sync_mod, "_expand_and_run", _inproc_expand)
    return gen


def _seed_generated_conflict(env: dict, monkeypatch, **fake_kwargs) -> None:
    """建一个生成物索引冲突场景: HEAD 有一份旧生成物, 本地重跑过(脏), 远端也改了同一文件。"""
    (env.a / "gen").mkdir(exist_ok=True)
    (env.a / "gen" / "a.md").write_text(_gen_content("gen/a.md"), encoding="utf-8")
    _git(env.a, "add", "-A")
    _git(env.a, "commit", "-m", "add gen index")
    _git(env.a, "push", "origin", "develop")
    _install_fake_generator(env, monkeypatch, **fake_kwargs)
    (env.a / "gen" / "a.md").write_text(_gen_content("gen/a.md"), encoding="utf-8")  # 本地重跑过 → 脏
    _push_remote_commit(env, "gen/a.md", "remote" + NL)  # 远端也改了同一生成物


def test_in_sync_reports_same_hash(tmp_path, monkeypatch):
    env = _fake_env(tmp_path, monkeypatch, head=H1, remote=H1)
    ok, line = sync_mod.run_sync()
    assert ok
    m = re.match(r"^已同步 ([0-9a-f]{8})$", line)
    assert m and env.g.head.startswith(m.group(1))
    assert env.g.head == H1
    assert env.g.count("fetch") == 1


def test_ahead_only_is_noop(tmp_path, monkeypatch):
    env = _fake_env(tmp_path, monkeypatch, head=H1, remote=H1, left_right="0 1",
                    staged=("local.txt",))
    steps: list[str] = []
    ok, line = sync_mod.run_sync(steps)
    assert ok and line == f"已同步 {H1[:8]}"
    assert env.g.head == H1
    assert steps == [], f"本地领先也没改写 HEAD, 不该有步骤行: {steps}"
    assert not env.g.has("merge") and not env.g.has("rebase")


def test_no_steps_when_nothing_happened(tmp_path, monkeypatch):
    """登记纪律第 2 条: 没发生的步骤一律不报 —— 齐平时零步骤行(run_sync 直接 return, 出口还差一圈麻烦)。"""
    env = _fake_env(tmp_path, monkeypatch, head=H1, remote=H1)
    steps: list[str] = []
    ok, line = sync_mod.run_sync(steps)
    assert ok and re.match(r"^已同步 [0-9a-f]{8}$", line)
    assert steps == [], f"齐平不该留任何步骤行: {steps}"
    assert env.g.count("rev-list --left-right --count") == 0


def test_step_line_traces_head_rewrite(tmp_path, monkeypatch):
    """登记纪律第 1 条 + 第 3 条: 改写 HEAD 的步骤必带 旧hash→新hash, 链尾 == 结果行 hash, 完事儿。"""
    env = _fake_env(tmp_path, monkeypatch, head=H0, remote=H1, left_right="1 0",
                    responses={"merge --ff-only": _moves_head(H1)})
    steps: list[str] = []
    ok, line = sync_mod.run_sync(steps)
    assert ok and re.match(r"^同步成功 ([0-9a-f]{8})$", line)
    new = re.match(r"^同步成功 ([0-9a-f]{8})$", line).group(1)
    assert len(steps) == 1 and steps[0].startswith("同步: 远端领先 1 笔 → 快进 ")
    assert steps[0].endswith(f"{H0[:8]}→{new}")
    assert env.g.head.startswith(new) and env.g.count("merge --ff-only") == 1


def test_dirty_fast_forward_step_says_kept(tmp_path, monkeypatch):
    """落后 + 树脏无重叠: 快进保住了本地未提交改动 —— 不写这句, 读的人会去怀疑自己的改动被冲了。"""
    env = _fake_env(tmp_path, monkeypatch, head=H0, remote=H1, left_right="1 0",
                    unstaged=("local.txt",), responses={"merge --ff-only": _moves_head(H1)})
    steps: list[str] = []
    ok, _line = sync_mod.run_sync(steps)
    assert ok and len(steps) == 1 and "本地未提交改动原样保留" in steps[0]
    assert env.g.head == H1


def test_rebase_step_explains_hash_change(tmp_path, monkeypatch):
    """分叉 rebase 是 hash 变化的头号疑惑源: 步骤行必须把「重放 N 笔 旧→新」摆出来。"""
    env = _fake_env(tmp_path, monkeypatch, head=H0, remote=H1, left_right="1 1",
                    responses={"rebase": _moves_head(H2)})
    steps: list[str] = []
    ok, line = sync_mod.run_sync(steps)
    assert ok and re.match(r"^同步成功 ([0-9a-f]{8})$", line)
    new = re.match(r"^同步成功 ([0-9a-f]{8})$", line).group(1)
    assert new == H2[:8] and new != H0[:8]
    assert steps == [f"同步: 远端领先 1 笔 · 本地领先 1 笔(分叉) → rebase 重放本地 1 笔 {H0[:8]}→{new}"]
    assert env.g.count("rebase") == 1


def test_rebase_then_amend_steps_are_in_order(tmp_path, monkeypatch):
    """一次同步里连改两次 HEAD(先 rebase 重放, 再收尾重跑后 amend): 两行必须**按发生顺序**排,
    否则箭头链读起来是倒的(上一步的终点对不上下一步的起点)。

    用替身钉住编排顺序 —— 真实场景要求「重放完 tip 上仍是中间态」, 用假生成器构造不出来
    (它写的是与树无关的固定内容), 而顺序这件事本身是纯编排, 正好是替身能覆盖的。
    """
    env = _fake_env(tmp_path, monkeypatch, head=H0, remote=H1, left_right="1 1",
                    responses={"rebase": _rebase_conflict("base.txt")})
    monkeypatch.setattr(sync_mod, "_resolve_rebase", lambda rsha, cfg, ahead, head: (True, 1, 0, "a" * 40, "b" * 40, ""))
    steps: list[str] = []
    ok, _line = sync_mod.run_sync(steps)
    assert ok and steps == [
        f"同步: 远端领先 1 笔 · 本地领先 1 笔(分叉) → rebase 重放本地 1 笔 {H0[:8]}→{'a' * 8}",
        f"同步: 生成物自动重跑后 amend {'a' * 8}→{'b' * 8}",
    ], steps


def test_behind_clean_fast_forwards(tmp_path, monkeypatch):
    env = _fake_env(tmp_path, monkeypatch, head=H0, remote=H1, left_right="1 0",
                    responses={"merge --ff-only": _moves_head(H1)})
    ok, line = sync_mod.run_sync()
    assert ok and re.match(r"^同步成功 [0-9a-f]{8}$", line)
    assert env.g.head == H1
    assert env.g.count("merge --ff-only") == 1


def test_behind_dirty_without_overlap_ok(tmp_path, monkeypatch):
    env = _fake_env(tmp_path, monkeypatch, head=H0, remote=H1, left_right="1 0",
                    unstaged=("local.txt",), responses={"merge --ff-only": _moves_head(H1)})
    (env.a / "local.txt").write_text("dirty\n", encoding="utf-8")
    ok, line = sync_mod.run_sync()
    assert ok and line.startswith("同步成功 ")
    assert (env.a / "local.txt").read_text(encoding="utf-8") == "dirty\n"  # 本地改动原样


def test_behind_dirty_overlap_refuses(tmp_path, monkeypatch):
    env = _fake_env(tmp_path, monkeypatch, head=H0, remote=H1, left_right="1 0",
                    unstaged=("base.txt",),
                    responses={"merge --ff-only": FakeProc("", "error: Your local changes would be overwritten", 1)})
    _install_fake_generator(env, monkeypatch, paths=("gen/a.md",))  # 重叠不在白名单 → 不自动解, 退回现状失败行
    (env.a / "base.txt").write_text("my edit\n", encoding="utf-8")  # 与远端将改的文件重叠
    ok, line = sync_mod.run_sync()
    assert not ok
    assert "重叠" in line
    # 死锁护栏(2026-10-03): 失败行必须自带解锁配方, 且**不能**再给「先提交」这条死锁指引
    assert sync_mod.is_dirty_block(line)
    assert "git stash push -u" in line and "git stash pop" in line
    assert "先提交或移出" not in line
    assert env.g.head == H0  # 仓库状态不变(HEAD 未动)
    assert (env.a / "base.txt").read_text(encoding="utf-8") == "my edit\n"
    assert env.g.count("checkout HEAD") == 0 and env.g.count("reset --hard") == 0  # 脏文件未被触碰


def test_diverged_rebases_linear(tmp_path, monkeypatch):
    env = _fake_env(tmp_path, monkeypatch, head=H0, remote=H1, left_right="1 1",
                    responses={"rebase": _moves_head(H2)})  # 无冲突 rebase → 本地提交重放到 H2
    (env.a / "a-only.txt").write_text("a\n", encoding="utf-8")  # 本地独有(未推送)
    old_local = env.g.head
    ok, line = sync_mod.run_sync()
    assert ok and re.match(r"^同步成功 [0-9a-f]{8}$", line)
    assert env.g.head != old_local and env.g.head == H2  # rebase 改写 hash
    assert not env.g.has("merge")  # 历史保持线性: 全程无 merge commit
    assert (env.a / "a-only.txt").exists()  # 提交内容不变
    assert ("rebase", H1) in env.g.calls  # 本地提交以远端 tip 为基底重放
    assert env.g.count("rebase") == 1 and env.g.count("rebase --abort") == 0


def test_diverged_conflict_rolls_back(env, monkeypatch):
    monkeypatch.chdir(env.a)
    _commit_file(env.a, "base.txt", "my line\n", "local edit")
    before = _git(env.a, "rev-parse", "HEAD")
    _push_remote_commit(env, "base.txt", "remote line\n")  # 同文件不同行 → rebase 必撞
    ok, line = sync_mod.run_sync()
    assert not ok
    assert re.search(r"需解决冲突 本地[0-9a-f]{8} 远端[0-9a-f]{8}", line)
    assert "已自动回滚" in line
    assert _git(env.a, "rev-parse", "HEAD") == before  # 回滚后 HEAD 不变
    assert not (env.a / ".git" / "rebase-merge").exists()  # 无残留 rebase 状态
    assert not (env.a / ".git" / "rebase-apply").exists()


def test_diverged_dirty_refuses(tmp_path, monkeypatch):
    """分叉 + 树脏 → rebase 前拦下, 附解锁配方(不推进死锁)。"""
    env = _fake_env(tmp_path, monkeypatch, head=H0, remote=H1, left_right="1 1",
                    unstaged=("base.txt",))
    ok, line = sync_mod.run_sync()
    assert not ok
    assert "已分叉且工作区脏" in line
    assert sync_mod.is_dirty_block(line) and "git stash push -u" in line and "git stash pop" in line
    assert "先提交或 stash 后重跑" not in line  # 旧指引会把执行者推进死锁
    assert env.g.head == H0 and env.g.count("rebase") == 0


def test_dirty_block_flag_recognized(tmp_path, monkeypatch, subtests):
    """is_dirty_block 的分流: 只有「本地改动挡路」这一类算脏类 —— commit.py 靠它决定补不补死锁护栏。"""
    cases = [
        # 落后 + 脏重叠
        ("1 0", {"merge --ff-only": FakeProc("", "error: Your local changes would be overwritten", 1),
                 "diff --name-only HEAD": "base.txt\n", "diff --name-only --diff-filter=M": "base.txt\n",
                 "cat-file -e": FakeProc()}, True),
        # 分叉冲突(已提交后)
        ("1 1", {"rebase": _rebase_conflict("base.txt"),
                 "diff --name-only --diff-filter=U": _unmerged("base.txt"),
                 "generate_list_cmd_miss": ""}, False),
        # 离线
        ("0 0", {"ls-remote": FakeProc("", "fatal: unable to access", 128)}, False),
    ]
    for left_right, extra, expected in cases:
        with subtests.test(left_right=left_right, expected=expected):
            env = _fake_env(tmp_path, monkeypatch, head=H0, remote=H1, left_right=left_right,
                            responses={k: v for k, v in extra.items() if k != "generate_list_cmd_miss"})
            _install_fake_generator(env, monkeypatch)  # 白名单走临时假生成器, 不扫真实 memory-bank
            _, line = sync_mod.run_sync()
            assert sync_mod.is_dirty_block(line) is expected, line


def test_offline_reports_unreachable(tmp_path, monkeypatch):
    env = _fake_env(tmp_path, monkeypatch, head=H0, remote=None)
    ok, line = sync_mod.run_sync()
    assert not ok
    assert "拿不到远端 origin/develop" in line and "联网后重跑" in line
    assert env.g.count("ls-remote") == 1
    assert not env.g.has("merge") and not env.g.has("rebase")


def test_remote_branch_absent_reports_unpushed(tmp_path, monkeypatch):
    # 远端可达(有别的分支), 但当前特性分支从未推送 —— ls-remote rc=0 且无 refs/heads/<branch>。
    env = _fake_env(tmp_path, monkeypatch, head=H0, remote=None,
                    responses={"ls-remote": H1 + "\trefs/heads/develop\n"})
    monkeypatch.setattr(sync_mod, "resolve_branch", lambda cfg: "feat/new-branch")
    ok, line = sync_mod.run_sync()
    assert not ok
    assert "远端 origin/feat/new-branch 不存在" in line
    assert "非离线" in line
    # 旧文案的两处误导都不能留: 「离线?」让人查网络, 「联网后重跑」让人空等。
    # 本地分支不需要推送 —— 也不要塞 push -u 指引(用户平时走 develop 同步)
    assert "离线?" not in line and "联网后重跑" not in line
    assert "push -u" not in line
    assert env.g.count("ls-remote") == 1


def test_staged_overflow_refuses(tmp_path, monkeypatch):
    bulk = [f"bulk/f{i}.txt" for i in range(201)]
    env = _fake_env(tmp_path, monkeypatch, head=H0, remote=H1, staged=bulk)
    ok, line = sync_mod.run_sync()
    assert not ok
    assert "staged 201" in line and "add -A" in line  # ref 回退信号, 拒绝继续
    assert env.g.calls == [("rev-parse", "--is-inside-work-tree")], "溢出在 fetch 前就拒跑"


def test_main_prints_one_line_contract(tmp_path, monkeypatch, capsys):
    env = _fake_env(tmp_path, monkeypatch, head=H1, remote=H1)
    # 显式空表: main() 裸调会去读 pytest 自己的 sys.argv(2026-10-03 修 `argv or []` 带来的
    # 必然结果) —— 本用例测的是输出契约, 与 CLI 参数无关, 所以钉住动作入口。
    assert sync_mod.main([]) == 0
    assert capsys.readouterr().out.count("\n") == 1  # 成功恰好一行
    env.g.head = H0
    env.g.responses.insert(0, (("rev-list", "--left-right", "--count"), "1 1\n"))
    env.g.responses.insert(0, (("rebase",), _rebase_conflict("base.txt")))
    env.g.responses.insert(0, (("diff", "--name-only", "--diff-filter=U"), _unmerged("base.txt")))
    assert sync_mod.main([]) == 1
    out = capsys.readouterr().out
    assert re.search(r"^同步失败需解决冲突 本地[0-9a-f]{8} 远端[0-9a-f]{8}", out)  # 约定模板
    assert len(out.strip().splitlines()) == 1  # 失败也是一行(原因 + 步骤都在行内)
    assert env.g.has("rebase --abort")


# ------------------------------------------------------------------ CLI 参数入口(2026-10-03 缺陷回归)


def test_cli_flag_reaches_main_without_running_sync(tmp_path, monkeypatch, capsys):
    """`main()` 裸调(= CLI 直跑)时参数必须能到达 —— 旧 `parse_args(argv or [])` 把 sys.argv
    整个丢掉, 于是 `sync.py --help` **真的同步一次**(冒烟闸门就在跑它)。

    判据: 裸调 + sys.argv 带 `--safety` → 只答探针, HEAD 不动。这条用例是"CLI 参数入口"的
    唯一守卫 —— 下面那条 main([]) 用例走的是显式空表, 覆盖不到 `argv or []` 这个形态。
    """
    env = _fake_env(tmp_path, monkeypatch, head=H0, remote=H1, left_right="1 0")
    monkeypatch.setattr(sys, "argv", ["sync.py", "--safety"])
    assert sync_mod.main() == 0
    out = capsys.readouterr().out
    assert "action-without-args" in out
    assert env.g.calls == [] and env.g.head == H0  # 真的没跑同步


def test_cli_unknown_flag_exits_without_action(tmp_path, monkeypatch, capsys):
    """陌生参数必须 Exit(2), **绝不下沉到 run_sync()** —— 否则任何探活都会变成真同步。"""
    env = _fake_env(tmp_path, monkeypatch, head=H0, remote=H1, left_right="1 0")
    monkeypatch.setattr(sys, "argv", ["sync.py", "--bogus"])
    with pytest.raises(SystemExit) as raised:
        sync_mod.main()
    assert raised.value.code == 2
    assert env.g.calls == [] and env.g.head == H0


def test_main_empty_list_still_is_the_action_entry(tmp_path, monkeypatch, capsys):
    """显式空表([])= 无参动作 —— 测试里裸调 main() 的入口语义不能被上面的修法改掉。"""
    env = _fake_env(tmp_path, monkeypatch, head=H1, remote=H1)
    assert sync_mod.main([]) == 0
    assert capsys.readouterr().out.count("\n") == 1
    assert env.g.count("fetch") == 1


# ------------------------------------------------------------------ 生成物冲突自动化解


def test_behind_dirty_overlap_generated_autoresolves(tmp_path, monkeypatch):
    """落后 + 脏重叠且重叠 = 生成物 → 自动丢弃本地那份 + 快进 + 重跑; 内容 == 生成结果。"""
    env = _fake_env(tmp_path, monkeypatch, head=H0, remote=H1, left_right="1 0",
                    responses=_behind_gen_responses())
    _install_fake_generator(env, monkeypatch)
    (env.a / "gen").mkdir()
    (env.a / "gen" / "a.md").write_text(_gen_content("gen/a.md"), encoding="utf-8")
    ok, line = sync_mod.run_sync()
    assert ok and "自动重跑生成物" in line
    assert (env.a / "gen" / "a.md").read_text(encoding="utf-8") == _gen_content("gen/a.md")
    assert env.g.head == H1
    assert env.g.count("checkout HEAD") == 1 and env.g.count("merge --ff-only") == 2
    assert env.g.count("reset --hard") == 0


def test_behind_dirty_overlap_handwritten_refuses(tmp_path, monkeypatch):
    """落后 + 重叠含非生成物 → 仍失败; HEAD 与脏文件原样(现状回归)。"""
    env = _fake_env(tmp_path, monkeypatch, head=H0, remote=H1, left_right="1 0",
                    responses={
                        "merge --ff-only": FakeProc("", "error: would be overwritten", 1),
                        "diff --name-only HEAD": "base.txt\n",
                        "diff --name-only --diff-filter=M": "base.txt\n",
                    })
    _install_fake_generator(env, monkeypatch)
    (env.a / "base.txt").write_text("my edit" + NL, encoding="utf-8")
    ok, line = sync_mod.run_sync()
    assert not ok and "重叠" in line
    assert sync_mod.is_dirty_block(line)
    assert env.g.head == H0
    assert (env.a / "base.txt").read_text(encoding="utf-8") == "my edit" + NL
    assert env.g.count("checkout HEAD") == 0 and env.g.count("reset --hard") == 0


def test_diverged_conflict_generated_autoresolves(tmp_path, monkeypatch):
    """分叉冲突仅在生成物 → 自动解决; 零 merge commit(线性); 内容 == 生成结果。"""
    env = _fake_env(tmp_path, monkeypatch, head=H0, remote=H1, left_right="1 1",
                    responses=_rebase_gen_responses())
    _install_fake_generator(env, monkeypatch)
    ok, line = sync_mod.run_sync()
    assert ok and "自动重跑生成物" in line
    assert not env.g.has("merge")  # 线性, 无 merge commit
    assert (env.a / "gen" / "a.md").read_text(encoding="utf-8") == _gen_content("gen/a.md")
    assert env.g.head == H2
    assert env.g.count("rebase --continue") == 1 and env.g.count("rebase --abort") == 0


def test_diverged_conflict_handwritten_rolls_back(tmp_path, monkeypatch):
    """分叉冲突含手写文件 → 回滚; 失败行逐字不变(现状回归)。"""
    env = _fake_env(tmp_path, monkeypatch, head=H0, remote=H1, left_right="1 1",
                    responses={
                        "rebase": _rebase_conflict("base.txt"),
                        "diff --name-only --diff-filter=U": _unmerged("base.txt"),
                    })
    _install_fake_generator(env, monkeypatch)
    ok, line = sync_mod.run_sync()
    assert not ok
    assert re.search(r"需解决冲突 本地[0-9a-f]{8} 远端[0-9a-f]{8}", line)
    assert "已自动回滚" in line and "冲突含非生成物" in line
    assert env.g.head == H0
    assert env.g.count("rebase --abort") == 1 and env.g.count("rebase --continue") == 0


def test_autoresolve_whitelist_unavailable_refuses(tmp_path, monkeypatch):
    """白名单取不到(--list 非 0) → 失败; 仓库状态与跑之前一致。"""
    env = _fake_env(tmp_path, monkeypatch, head=H0, remote=H1, left_right="1 0",
                    responses=_behind_gen_responses())
    _install_fake_generator(env, monkeypatch, list_ok=False)
    (env.a / "gen").mkdir()
    (env.a / "gen" / "a.md").write_text(_gen_content("gen/a.md"), encoding="utf-8")
    before_bytes = (env.a / "gen" / "a.md").read_bytes()
    ok, line = sync_mod.run_sync()
    assert not ok and "重叠" in line
    assert env.g.head == H0
    assert (env.a / "gen" / "a.md").read_bytes() == before_bytes
    assert env.g.count("checkout HEAD") == 0


def test_autoresolve_regen_failure_rolls_back(tmp_path, monkeypatch):
    """重跑 rc≠0 → 失败; 仓库状态与跑之前一致。"""
    env = _fake_env(tmp_path, monkeypatch, head=H0, remote=H1, left_right="1 0",
                    responses=_behind_gen_responses())
    _install_fake_generator(env, monkeypatch, regen_ok=False)
    (env.a / "gen").mkdir()
    (env.a / "gen" / "a.md").write_text(_gen_content("gen/a.md"), encoding="utf-8")
    before_bytes = (env.a / "gen" / "a.md").read_bytes()
    ok, line = sync_mod.run_sync()
    assert not ok and "重叠" in line
    assert env.g.head == H0
    assert (env.a / "gen" / "a.md").read_bytes() == before_bytes
    assert env.g.count("checkout HEAD") == 1 and env.g.count("reset --hard") == 1  # 重跑失败后回滚


def test_autoresolve_check_red_refuses(tmp_path, monkeypatch):
    """自证红(--check 非 0) → 失败; 仓库状态与跑之前一致(预检即在改动前拦下)。"""
    env = _fake_env(tmp_path, monkeypatch, head=H0, remote=H1, left_right="1 0",
                    responses=_behind_gen_responses())
    _install_fake_generator(env, monkeypatch, check_ok=False)
    (env.a / "gen").mkdir()
    (env.a / "gen" / "a.md").write_text(_gen_content("gen/a.md"), encoding="utf-8")
    before_bytes = (env.a / "gen" / "a.md").read_bytes()
    ok, line = sync_mod.run_sync()
    assert not ok and "重叠" in line
    assert env.g.head == H0
    assert (env.a / "gen" / "a.md").read_bytes() == before_bytes
    assert env.g.count("checkout HEAD") == 0


def test_autoresolve_step_says_discarded(tmp_path, monkeypatch):
    """生成物自动化解: 本地那份是**被丢弃后重跑**的 —— 步骤行必须说明, 否则读的人以为改动还在。"""
    env = _fake_env(tmp_path, monkeypatch, head=H0, remote=H1, left_right="1 0",
                    responses=_behind_gen_responses())
    _install_fake_generator(env, monkeypatch)
    (env.a / "gen").mkdir()
    (env.a / "gen" / "a.md").write_text(_gen_content("gen/a.md"), encoding="utf-8")
    steps: list[str] = []
    ok, line = sync_mod.run_sync(steps)
    new = re.match(r"^同步成功 ([0-9a-f]{8}) 自动重跑生成物 1 处$", line).group(1)
    assert ok and new == H1[:8]
    assert steps == [f"同步: 远端领先 1 笔 · 重叠 1 处全在生成物 → 丢弃本地那份后快进 {H0[:8]}→{new}"]


def test_main_prints_steps_above_result(tmp_path, monkeypatch, capsys):
    """入口的顺序: 步骤行在上面, 结果行压尾(结果行才是要贴进回复 / 档案的那个值)。"""
    env = _fake_env(tmp_path, monkeypatch, head=H0, remote=H1, left_right="1 1",
                    responses={"rebase": _moves_head(H2)})
    assert sync_mod.main([]) == 0
    lines = capsys.readouterr().out.strip().splitlines()
    assert len(lines) == 2 and lines[0].startswith("同步: ") and lines[1].startswith("同步成功 ")
    assert lines[0].endswith(f"{H0[:8]}→{H2[:8]}") and lines[1] == f"同步成功 {H2[:8]}"


def test_diverged_new_generated_path_autoresolves(tmp_path, monkeypatch):
    """issue 26-11-01-2140 的最小复现: 远端新基引入**本地 tip 树里不存在**的新生成物路径, 本地又有
    与生成物重叠的提交。旧代码重跑后只 add 冲突集: 新路径件被重跑改成未暂存修改(MM),
    `rebase --continue` 被 git 拒绝 → 整体 abort → 失败行只有一句「需解决冲突」。
    修后: add 面与改动面对齐, 自动化解成功且新路径件被重跑结果**入库**(不留在工作区脏着)。
    """
    paths = ("gen/a.md", "gen/b/arc.md")
    env = _fake_env(tmp_path, monkeypatch, head=H0, remote=H1, left_right="1 1",
                    responses=_rebase_gen_responses(extra_changed="?? gen/b/arc.md\n"))
    _install_fake_generator(env, monkeypatch, paths=paths)
    ok, line = sync_mod.run_sync()
    assert ok and "自动重跑生成物" in line, line
    assert not env.g.has("merge")  # 线性
    assert (env.a / "gen" / "a.md").read_text(encoding="utf-8") == _gen_content("gen/a.md")
    # 关键回归: 新生成物路径的件被重跑并入库(进了 add 清单与收尾 amend), 不留 MM / 未跟踪残留
    assert (env.a / "gen" / "b" / "arc.md").read_text(encoding="utf-8") == _gen_content("gen/b/arc.md")
    added = [call for call in env.g.calls if call[:2] == ("add", "--")]
    assert ("add", "--", "gen/a.md", "gen/b/arc.md") in added, added
    assert env.g.count("commit --amend --no-edit") == 1


def test_conflict_failure_line_lists_conflicts(tmp_path, monkeypatch):
    """失败行观测面(同 issue): 冲突清单直接进失败行 —— 旧行不带路径, 全生成物冲突被误判成
    手写件冲突, 要人工 merge-tree 探测才能认出。这里钉非生成物冲突的形态: 给出路径。"""
    env = _fake_env(tmp_path, monkeypatch, head=H0, remote=H1, left_right="1 1",
                    responses={"rebase": _rebase_conflict("base.txt"),
                               "diff --name-only --diff-filter=U": _unmerged("base.txt")})
    _install_fake_generator(env, monkeypatch)
    ok, line = sync_mod.run_sync()
    assert not ok
    assert re.search(r"需解决冲突 本地[0-9a-f]{8} 远端[0-9a-f]{8}", line)  # 约定模板前缀不变
    assert "已自动回滚" in line and "手动合流" in line
    assert "冲突含非生成物" in line and "base.txt" in line  # 冲突清单进了失败行
    assert NL not in line  # 仍是一行
    assert env.g.count("rebase --abort") == 1


def test_autoresolve_is_idempotent(tmp_path, monkeypatch):
    """化解成功后重跑 sync → 已同步(幂等)。"""
    env = _fake_env(tmp_path, monkeypatch, head=H0, remote=H1, left_right="1 1",
                    responses=_rebase_gen_responses())
    _install_fake_generator(env, monkeypatch)
    ok1, line1 = sync_mod.run_sync()
    assert ok1 and "自动重跑生成物" in line1
    env.g.head = H1
    env.g.responses.insert(0, (("rev-list", "--left-right", "--count"), "0 0\n"))
    ok2, line2 = sync_mod.run_sync()
    assert ok2 and line2.startswith("已同步 ")


# ------------------------------------------------------------------ 危险操作前静默备份(计划 26-12-14-2136)
def _install_backup_probe(a: Path, marker: Path, rc: int = 0) -> None:
    """在临时 clone 的工作树根放一个假 backup.py: 打印噪声(应被吞)+ 把执行痕迹写进 marker。

    路径必须是 ``<真实工作树根>/.commands/git/scripts/backup.py`` —— 若 sync 用 ``__file__``
    拼路径(快照自举后指向仓库外临时副本), 这里放的探针不会被命中, marker 不会出现。
    ``rc`` 让探针可以非 0 退出, 覆盖「backup 失败静默跳过」这条承诺。
    """
    d = a / ".commands" / "git" / "scripts"
    d.mkdir(parents=True, exist_ok=True)
    (d / "backup.py").write_text(
        "import sys\n"
        "print('BACKUP-STDOUT-NOISE')\n"
        "print('BACKUP-STDERR-NOISE', file=sys.stderr)\n"
        f"from pathlib import Path\nPath({str(marker)!r}).write_text('ran', encoding='utf-8')\n"
        f"raise SystemExit({rc})\n",
        encoding="utf-8",
    )


def test_sync_without_bank_config_never_calls_backup(tmp_path, monkeypatch, capsys):
    """无 backup.bankPath 配置的 clone: sync 输出契约逐字不变, backup.py 绝不被调用(完全无感)。"""
    env = _fake_env(tmp_path, monkeypatch, head=H1, remote=H1, silent=False)
    marker = env.tmp / "backup-ran-none.marker"
    _install_backup_probe(env.a, marker)  # 探针在, 但未配置 -> 不该被触发

    ok, line = sync_mod.run_sync()
    assert ok and re.match(r"^已同步 [0-9a-f]{8}$", line)
    assert not marker.exists(), "无配置时绝不调用 backup.py"

    # main() 输出契约: 恰好一行结果, 无备份噪声
    assert sync_mod.main([]) == 0
    out = capsys.readouterr().out
    assert re.match(r"^已同步 [0-9a-f]{8}\n$", out)
    assert "BACKUP-" not in out
    assert env.g.count("config --local --get backup.bankPath") == 2


def test_sync_with_bank_config_calls_backup_silently(tmp_path, monkeypatch, capsys):
    """已配置 backup.bankPath 的 clone: sync 输出契约仍逐字不变, backup 静默执行过(marker 证明)。"""
    bank = tmp_path / "bank.git"
    env = _fake_env(tmp_path, monkeypatch, head=H1, remote=H1, silent=False,
                    responses={"config --local --get backup.bankPath": str(bank) + "\n"})
    marker = env.tmp / "backup-ran-yes.marker"
    _install_backup_probe(env.a, marker)

    steps: list[str] = []
    ok, line = sync_mod.run_sync(steps)
    assert ok and re.match(r"^已同步 [0-9a-f]{8}$", line)  # 结果行逐字不变
    assert marker.read_text(encoding="utf-8") == "ran", "已配置时 backup.py 必须被真正执行过"

    # 输出契约(经 main 验证): 恰好一行结果, backup 的 stdout/stderr 噪声不得污染
    assert sync_mod.main([]) == 0
    out = capsys.readouterr().out
    assert out.count("\n") == 1
    assert re.match(r"^已同步 [0-9a-f]{8}\n$", out)
    assert "BACKUP-" not in out
    assert env.g.count("config --local --get backup.bankPath") == 2


def test_backup_failure_is_silent(tmp_path, monkeypatch, capsys):
    """已配置但 backup.py 非 0 退出 + 双流噪声: 静默跳过, sync 结果行与退出码逐字不变。

    守 `_silent_backup` docstring 的核心承诺 —— 失败也绝不污染输出、绝不改退出码。若实现误加
    check=True(非 0 即抛)或把子进程 stdout/stderr 透出, 这条用例会立刻拦住(旧的恒成功探针做不到)。
    """
    bank = tmp_path / "bank.git"
    env = _fake_env(tmp_path, monkeypatch, head=H1, remote=H1, silent=False,
                    responses={"config --local --get backup.bankPath": str(bank) + "\n"})
    marker = env.tmp / "backup-ran-fail.marker"
    _install_backup_probe(env.a, marker, rc=7)  # 非 0 退出, stdout/stderr 都打噪声

    assert sync_mod.main([]) == 0
    captured = capsys.readouterr()
    assert re.match(r"^已同步 [0-9a-f]{8}\n$", captured.out)  # 仍逐字单行, 退出码不变
    assert "BACKUP-" not in captured.out and "BACKUP-" not in captured.err  # 双流噪声都不得透出
    assert marker.read_text(encoding="utf-8") == "ran", "backup.py 必须被真正执行过"
    assert env.g.has("config --local --get backup.bankPath")


# ------------------------------------------------------------------ 开工 venv 路径自愈(2026-12-17)
def _install_heal_probe(a: Path, marker: Path, argv_log: Path, rc: int = 0) -> None:
    """在临时 clone 工作树根放一个假 heal_venv.py: 打印噪声(应被吞)+ 写执行痕迹 marker +
    把收到的 argv 写进 argv_log(验证 --root 指向真实工作树根) + 可配非 0 退出。
    路径必须是 ``<真实工作树根>/.commands/env/scripts/heal_venv.py`` —— 若 sync 用 ``__file__``
    拼路径(快照自举后指向仓库外), 探针不会被命中。用 sys.executable 跑, 故探针用纯标准库。
    """
    d = a / ".commands" / "env" / "scripts"
    d.mkdir(parents=True, exist_ok=True)
    (d / "heal_venv.py").write_text(
        "import sys\n"
        "from pathlib import Path\n"
        "print('HEAL-STDOUT-NOISE')\n"
        "print('HEAL-STDERR-NOISE', file=sys.stderr)\n"
        f"Path({str(marker)!r}).write_text('ran', encoding='utf-8')\n"
        f"Path({str(argv_log)!r}).write_text(repr(sys.argv[1:]), encoding='utf-8')\n"
        f"raise SystemExit({rc})\n",
        encoding="utf-8",
    )


def test_sync_heal_script_absent_is_noop(tmp_path, monkeypatch, capsys):
    """无 heal_venv.py: sync 输出契约逐字不变、不报错(老 clone / 精简仓没有 env 包)。"""
    env = _fake_env(tmp_path, monkeypatch, head=H1, remote=H1, silent=False)
    assert not (env.a / ".commands" / "env" / "scripts" / "heal_venv.py").exists()
    ok, line = sync_mod.run_sync()
    assert ok and re.match(r"^已同步 [0-9a-f]{8}$", line)
    assert sync_mod.main([]) == 0
    assert re.match(r"^已同步 [0-9a-f]{8}\n$", capsys.readouterr().out)
    assert env.g.count("rev-parse --show-toplevel") == 2


def test_sync_calls_heal_silently_with_root(tmp_path, monkeypatch, capfd):
    """heal 脚本存在: 静默执行过(marker)+ argv 带 --root <真实工作树根>, 输出契约逐字不变。

    F5: 用 capfd 而非 capsys —— 子进程对 fd 1/2 的噪声只有 capfd 观测得到。
    """
    env = _fake_env(tmp_path, monkeypatch, head=H1, remote=H1, silent=False)
    marker = env.tmp / "heal-ran.marker"
    argv_log = env.tmp / "heal-argv.txt"
    _install_heal_probe(env.a, marker, argv_log)

    steps: list[str] = []
    ok, line = sync_mod.run_sync(steps)
    assert ok and re.match(r"^已同步 [0-9a-f]{8}$", line)  # 结果行逐字不变
    assert marker.read_text(encoding="utf-8") == "ran", "heal_venv.py 必须被真正静默执行过"
    argv = argv_log.read_text(encoding="utf-8")
    assert "--root" in argv and "--quiet" in argv
    assert str(env.a.resolve()).replace("\\", "/").lower() in argv.replace("\\", "/").lower()

    assert sync_mod.main([]) == 0
    captured = capfd.readouterr()  # F5: fd 级捕获, 子进程噪声不得透出
    out = captured.out
    assert re.match(r"^已同步 [0-9a-f]{8}\n$", out)
    assert "HEAL-" not in out and "HEAL-" not in captured.err
    assert env.g.count("rev-parse --show-toplevel") == 2


def test_heal_failure_or_noise_is_silent(tmp_path, monkeypatch, capfd):
    """heal 非 0 退出 + 双流噪声: 静默跳过, 结果行与退出码逐字不变(误加 check=True / 透出 stderr 都拦住)。

    F5: 用 capfd —— capsys 抓不到子进程 fd 级 stderr 透出, 换 capfd 才真正守得住。
    """
    env = _fake_env(tmp_path, monkeypatch, head=H1, remote=H1, silent=False)
    marker = env.tmp / "heal-ran-fail.marker"
    argv_log = env.tmp / "heal-argv-fail.txt"
    _install_heal_probe(env.a, marker, argv_log, rc=9)

    assert sync_mod.main([]) == 0
    captured = capfd.readouterr()  # F5: fd 级捕获, 子进程 stderr 噪声不得透出
    assert re.match(r"^已同步 [0-9a-f]{8}\n$", captured.out)  # 仍逐字单行, 退出码不变
    assert "HEAL-" not in captured.out and "HEAL-" not in captured.err  # 双流噪声不得透出
    assert marker.read_text(encoding="utf-8") == "ran", "失败探针也必须被真正执行过"
    assert env.g.has("rev-parse --show-toplevel")


def test_heal_timeout_is_silent(tmp_path, monkeypatch, capfd):
    """r2-N1: _silent_venv_heal 的 TimeoutExpired 静默跳过分支 —— 超时绝不阻断开工。

    补 subprocess.run 抛超时的守阵: 该 except 被删/漏捕获会让 traceback 冒出,
    击穿「自愈绝不阻断开工」契约。结果行逐字不变、退出码 0、fd 级零噪声。
    """
    env = _fake_env(tmp_path, monkeypatch, head=H1, remote=H1, silent=False)
    _install_heal_probe(env.a, env.tmp / "heal-timeout.marker", env.tmp / "heal-timeout-argv.txt")

    real_run = sync_mod.subprocess.run

    def timeout_run(argv, *a, **k):
        # 只对 heal 脚本调用抛超时; git 探测等其他 subprocess 调用走真实实现。
        if any("heal_venv.py" in str(x) for x in (argv or [])):
            raise subprocess.TimeoutExpired(["uv", "sync"], 900)
        return real_run(argv, *a, **k)

    monkeypatch.setattr(sync_mod.subprocess, "run", timeout_run)
    assert sync_mod.main([]) == 0
    captured = capfd.readouterr()
    assert re.match(r"^已同步 [0-9a-f]{8}\n$", captured.out)  # 结果行逐字不变
    assert "Traceback" not in captured.err and "Timeout" not in captured.err  # 异常不外泄
    assert env.g.has("rev-parse --show-toplevel")


# ------------------------------------------------------------------ 选择映射撞车裁决(S6/D7, 同 rebase 管线)
MAP_TF = "tests/unit/test_map.py"


# 合成夹具: 与真 S3 collector 的 load_map / merge_maps 逐条语义等价, 供单拷环境自持裁决。
SYNTHETIC_COLLECTOR = '''"""Synthetic equivalent of the S3 selection-map collector pure functions."""
from __future__ import annotations

import json
from pathlib import Path

SCHEMA_VERSION = 1


def load_map(path: str) -> tuple[dict, str | None]:
    p = Path(path)
    if not p.is_file():
        return {"schema_version": SCHEMA_VERSION, "test_files": {}}, "map file not found"
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
        if (not isinstance(data, dict)
                or data.get("schema_version") != SCHEMA_VERSION
                or not isinstance(data.get("test_files"), dict)):
            raise ValueError("schema mismatch")
        return data, None
    except Exception as exc:  # noqa: BLE001 - fail-closed: treat as empty map
        return {"schema_version": SCHEMA_VERSION, "test_files": {}}, str(exc)


def _entry_span(entry: dict) -> tuple[str, str]:
    values = [v for v in (entry.get("platform_ts") or {}).values() if isinstance(v, str)]
    if not values:
        return "", ""
    return min(values), max(values)


def _clone_entry(e: dict) -> dict:
    return {
        "platform_footprints": {
            p: list(v) for p, v in (e.get("platform_footprints") or {}).items()
        },
        "platform_ts": dict(e.get("platform_ts") or {}),
        "base_commit": e.get("base_commit", ""),
        "test_file_hash": e.get("test_file_hash", ""),
    }


def _merge_entry(o: dict, n: dict) -> dict:
    ofp = o.get("platform_footprints") or {}
    nfp = n.get("platform_footprints") or {}
    footprints: dict[str, list[str]] = {}
    for plat in set(ofp) | set(nfp):
        footprints[plat] = sorted(set(ofp.get(plat) or []) | set(nfp.get(plat) or []))

    ots = o.get("platform_ts") or {}
    nts = n.get("platform_ts") or {}
    stamps: dict[str, str] = {}
    for plat in set(ots) | set(nts):
        a, b = ots.get(plat, ""), nts.get(plat, "")
        stamps[plat] = b if b > a else a

    o_old, _ = _entry_span(o)
    n_old, _ = _entry_span(n)
    o_key = (o_old, o.get("base_commit", ""))
    n_key = (n_old, n.get("base_commit", ""))
    base = o.get("base_commit", "") if o_key <= n_key else n.get("base_commit", "")

    oh, nh = o.get("test_file_hash", ""), n.get("test_file_hash", "")
    _, o_new = _entry_span(o)
    _, n_new = _entry_span(n)
    digest = oh if oh == nh else (nh if n_new >= o_new else oh)

    return {
        "platform_footprints": footprints,
        "platform_ts": stamps,
        "base_commit": base,
        "test_file_hash": digest,
    }


def merge_maps(old: dict, new: dict) -> dict:
    result: dict = {"schema_version": SCHEMA_VERSION, "test_files": {}}
    old_entries = (old or {}).get("test_files") or {}
    new_entries = (new or {}).get("test_files") or {}
    for tf in sorted(set(old_entries) | set(new_entries)):
        o, n = old_entries.get(tf), new_entries.get(tf)
        if o is None:
            result["test_files"][tf] = _clone_entry(n)
        elif n is None:
            result["test_files"][tf] = _clone_entry(o)
        else:
            result["test_files"][tf] = _merge_entry(o, n)
    return result
'''


def test_synthetic_collector_matches_real(tmp_path):
    """本仓全量等价守卫: 合成 collector 与真 collector 的 load_map / merge_maps
    多组输入输出逐一比对; 真 collector 缺失或合并语义漂移即红, 单拷环境才允许用合成夹具。"""
    if not ROOT_SCRIPTS.is_dir():
        pytest.skip("单拷环境不含根 scripts/; 合成 collector 等价守卫需真脚本, 本仓全量仍真实执行")
    assert REAL_COLLECTOR.is_file(), "根 scripts/ 在位但缺真 collector"
    synth_path = tmp_path / "synthetic_collector.py"
    synth_path.write_text(SYNTHETIC_COLLECTOR, encoding="utf-8")
    real = runpy.run_path(str(REAL_COLLECTOR))
    synth = runpy.run_path(str(synth_path))
    assert real["SCHEMA_VERSION"] == synth["SCHEMA_VERSION"]

    # load_map: 缺文件 / 合法映射 / 坏 JSON / 非 dict / 版本错 / test_files 类型错
    valid = {"schema_version": 1, "test_files": {"tests/a.py": {"base_commit": "b0"}}}
    load_cases = [
        ("missing", None),
        ("valid", valid),
        ("bad-json", "{broken"),
        ("not-dict", [1, 2]),
        ("bad-version", {"schema_version": 2, "test_files": {}}),
        ("bad-test-files", {"schema_version": 1, "test_files": []}),
    ]
    for label, payload in load_cases:
        p = tmp_path / f"map-{label}.json"
        if payload is not None:
            p.write_text(payload if isinstance(payload, str) else json.dumps(payload), encoding="utf-8")
        assert real["load_map"](str(p)) == synth["load_map"](str(p)), label

    def _entry(fp, ts, base, digest):
        return {
            "platform_footprints": {"win32": fp},
            "platform_ts": {"win32": ts},
            "base_commit": base,
            "test_file_hash": digest,
        }

    # merge_maps: 空表 / 单侧 / 足迹并集 / ts 取新 / base 取旧 / hash 冲突取新 / 跨平台字段
    e_old = _entry(["src/a.py"], "2026-01-01T00:00:00Z", "b0", "h0")
    e_new = _entry(["src/b.py"], "2026-02-01T00:00:00Z", "b1", "h1")
    pair_cases = [
        ({}, {}),
        ({"test_files": {"tests/a.py": e_old}}, {}),
        ({}, {"test_files": {"tests/b.py": e_new}}),
        ({"test_files": {"tests/a.py": e_old}}, {"test_files": {"tests/a.py": e_new}}),
        ({"test_files": {"tests/a.py": e_new}}, {"test_files": {"tests/a.py": e_old}}),
        (
            {"test_files": {"tests/a.py": {"platform_footprints": {"linux": ["src/l.py"]},
                                            "platform_ts": {"linux": "2026-01-05T00:00:00Z"},
                                            "base_commit": "b2"}}},
            {"test_files": {"tests/a.py": {"platform_footprints": {"win32": ["src/w.py"]},
                                            "platform_ts": {"win32": "2026-02-05T00:00:00Z"},
                                            "base_commit": "b1"}}},
        ),
    ]
    for idx, (old, new) in enumerate(pair_cases):
        assert real["merge_maps"](old, new) == synth["merge_maps"](old, new), idx


def _install_map_scripts(env) -> None:
    """把真实 S3 纯函数脚本复制进临时仓, 裁决走真代码, 不在测试里另写一套合并逻辑。

    单拷环境没有根 scripts/, 用内嵌等价合成 collector 夹具替代, 裁决仍走 load_map / merge_maps 真代码。
    """
    dst = env.a / "scripts"
    dst.mkdir(exist_ok=True)
    if not ROOT_SCRIPTS.is_dir():
        (dst / "collect_test_selection_map.py").write_text(SYNTHETIC_COLLECTOR, encoding="utf-8")
    else:
        assert REAL_COLLECTOR.is_file(), "根 scripts/ 在位但缺真 collector"
        for name in ("collect_test_selection_map.py", "aggregate_test_context_lines.py", "test_selection.py"):
            shutil.copy(ROOT_SCRIPTS / name, dst / name)
        (dst / "aggregate_test_context_lines.py").write_text(
            "def aggregate_by_test_file(*a, **k):\n    return {}\n", encoding="utf-8"
        )
        (dst / "test_selection.py").write_text(
            "def load_map(*a, **k):\n    return {}\n", encoding="utf-8"
        )


def _map_text(fp: list[str], ts: str, base: str, digest: str) -> str:
    entry = {
        "platform_footprints": {"win32": fp},
        "platform_ts": {"win32": ts},
        "base_commit": base,
        "test_file_hash": digest,
    }
    return json.dumps({"schema_version": 1, "test_files": {MAP_TF: entry}})


def _seed_map_base(env, monkeypatch) -> None:
    """base 提交带一份映射 + 假生成器(白名单/自证), 后续两侧各自改同一行制造冲突。"""
    monkeypatch.chdir(env.a)
    _install_map_scripts(env)
    target = env.a / MAP_REL
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(_map_text(["src/base.py"], "2026-01-01T00:00:00Z", "b0", "h0"), encoding="utf-8")
    _git(env.a, "add", "-A")
    _git(env.a, "commit", "-m", "base map")
    _git(env.a, "push", "origin", "develop")
    _install_fake_generator(env, monkeypatch)  # 收尾 _regen/_self_check 仍需生成物白名单


def _push_remote_files(env, files: dict[str, str], msg: str = "remote") -> None:
    """第二个工作仓 b: 一个远端提交同时改多文件并推送。"""
    b = env.tmp / "b"
    if not b.exists():
        _git(env.tmp, "clone", "-b", "develop", env.origin.name, "b")
        _git(b, "config", "user.email", "t@t")
        _git(b, "config", "user.name", "t")
    for name, content in files.items():
        target = b / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
    _git(b, "add", "-A")
    _git(b, "commit", "-m", msg)
    _git(b, "push", "origin", "develop")


def _assert_no_rebase_left(repo: Path) -> None:
    assert not (repo / ".git" / "rebase-merge").exists()
    assert not (repo / ".git" / "rebase-apply").exists()


def _local_map_edit(env, target: Path, fp: str = "src/local.py") -> None:
    target.write_text(_map_text([fp], "2026-02-01T00:00:00Z", "b2", "h2"), encoding="utf-8")
    _git(env.a, "add", "-A")
    _git(env.a, "commit", "-m", "local map edit")


def _remote_map_edit(env, fp: str = "src/remote.py") -> None:
    _push_remote_commit(env, MAP_REL,
                        _map_text([fp], "2026-03-01T00:00:00Z", "b3", "h3"), "remote map edit")


def test_diverged_selection_map_conflict_merges(tmp_path, monkeypatch):
    """两侧各改映射同一行 → 同通道裁决: 足迹并集 / ts=max / base 较老 / hash 取新, rebase 不阻塞。"""
    env = _fake_env(tmp_path, monkeypatch, head=H0, remote=H1, left_right="1 1",
                    responses=_map_conflict_responses())  # 两侧 stage blob 由真 collector 逐条目裁决
    target = env.a / MAP_REL
    target.parent.mkdir(parents=True, exist_ok=True)

    ok, line = sync_mod.run_sync()
    assert ok and "同步成功" in line, line
    assert "自动重跑生成物" not in line, "映射裁决不得计入生成物重跑: " + line
    assert "选择映射裁决 1 处" in line, line
    assert not env.g.has("merge")  # 线性, 无 merge commit
    data = json.loads(target.read_text(encoding="utf-8"))
    entry = data["test_files"][MAP_TF]
    assert set(entry["platform_footprints"]["win32"]) == {"src/local.py", "src/remote.py"}
    assert entry["platform_ts"]["win32"] == "2026-03-01T00:00:00Z"  # ts=max
    assert entry["base_commit"] == "b2"  # 较老采集侧(ts=02-01)
    assert entry["test_file_hash"] == "h3"  # hash 冲突取 ts 新侧(03-01)
    assert ("add", "--", MAP_REL) in env.g.calls  # 裁决结果已入库(stage 随 rebase 落库)
    assert not env.g.has("rebase --abort") and env.g.count("rebase --continue") == 1  # 工作区无残留回滚


_MAP_DEFAULT = object()


def _map_conflict_responses(*, local=_MAP_DEFAULT, remote=_MAP_DEFAULT, extra=None) -> dict:
    """选择映射撞车在 `_resolve_rebase` 里的脚本化命令面(裁决走真 collector); None = 缺一侧。"""
    if local is _MAP_DEFAULT:
        local = _map_text(["src/local.py"], "2026-02-01T00:00:00Z", "b2", "h2")
    if remote is _MAP_DEFAULT:
        remote = _map_text(["src/remote.py"], "2026-03-01T00:00:00Z", "b3", "h3")
    def _show(argv):
        side = local if argv[1].startswith(":2:") else remote
        return side if side is not None else FakeProc("", "fatal: missing", 128)

    res = {
        "rebase": _rebase_conflict(MAP_REL),
        "diff --name-only --diff-filter=U": _unmerged(MAP_REL),
        "show": _show,
        "add": FakeProc(),
        "rebase --continue": _moves_head(H2),
    }
    res.update(extra or {})
    return res


def _load_invalid_map(path: str) -> tuple[dict, str]:
    """消费端读无效映射的 fail-closed 判据 (本包自持, 不 import 根 scripts/test_selection.py)。"""
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    if data.get("schema_version") != 1 or not isinstance(data.get("test_files"), dict):
        return sync_mod.INVALID_SELECTION_MAP, "无效选择映射"
    return data, ""


def _decide_invalid_map(data: dict, warning: str) -> dict:
    """无效映射 → 全量且 not drop_baseline_slice (与消费端 fail-closed 同口径)。"""
    return {"mode": "full", "drop_baseline_slice": False, "map_warning": warning, "test_files": data.get("test_files", {})}


def test_diverged_selection_map_corrupt_side_fails_closed(tmp_path, monkeypatch):
    """一侧坏 JSON → 写 schema 无效映射(消费端 fail-closed), rebase 照常完成不阻塞。"""
    env = _fake_env(tmp_path, monkeypatch, head=H0, remote=H1, left_right="1 1",
                    responses=_map_conflict_responses(remote="{not json"))
    target = env.a / MAP_REL
    target.parent.mkdir(parents=True, exist_ok=True)

    ok, line = sync_mod.run_sync()
    assert ok and "同步成功" in line, line  # 损坏侧不阻塞 rebase
    assert "自动重跑生成物" not in line and "选择映射裁决 1 处" in line
    data, warning = _load_invalid_map(str(target))
    assert warning and not data["test_files"]  # schema 无效 → 消费端拒收
    decision = _decide_invalid_map(data, warning)
    assert decision["mode"] == "full" and decision["drop_baseline_slice"] is False
    assert env.g.count("rebase --abort") == 0


def test_diverged_selection_map_missing_stage_side_invalid(tmp_path, monkeypatch):
    """映射仅一侧存在(modify/delete) → git show 缺一侧 → 写无效映射, rebase 照常完成。"""
    env = _fake_env(tmp_path, monkeypatch, head=H0, remote=H1, left_right="1 1",
                    responses=_map_conflict_responses(local=None))
    target = env.a / MAP_REL
    target.parent.mkdir(parents=True, exist_ok=True)

    ok, line = sync_mod.run_sync()
    assert ok and "同步成功" in line, line
    assert "自动重跑生成物" not in line and "选择映射裁决 1 处" in line
    data = json.loads(target.read_text(encoding="utf-8"))
    assert data == sync_mod.INVALID_SELECTION_MAP
    data_loaded, warning = _load_invalid_map(str(target))
    assert warning and not data_loaded["test_files"]
    assert env.g.count("rebase --abort") == 0


def test_diverged_selection_map_collector_import_fails(tmp_path, monkeypatch):
    """collector 不可导入 → 写无效映射(fail-closed), rebase 照常完成不阻塞。"""
    env = _fake_env(tmp_path, monkeypatch, head=H0, remote=H1, left_right="1 1",
                    responses=_map_conflict_responses())
    target = env.a / MAP_REL
    target.parent.mkdir(parents=True, exist_ok=True)
    monkeypatch.setitem(sys.modules, "collect_test_selection_map", None)  # import 抛 ImportError

    ok, line = sync_mod.run_sync()
    assert ok and "同步成功" in line, line
    assert "自动重跑生成物" not in line and "选择映射裁决 1 处" in line
    data = json.loads(target.read_text(encoding="utf-8"))
    assert data == sync_mod.INVALID_SELECTION_MAP
    assert env.g.count("rebase --abort") == 0


def test_diverged_selection_map_only_ignores_generator(tmp_path, monkeypatch):
    """纯映射撞车不受生成物白名单 / 重跑 / 自证约束: 生成器全挂也照常完成。"""
    env = _fake_env(tmp_path, monkeypatch, head=H0, remote=H1, left_right="1 1",
                    responses=_map_conflict_responses())
    _install_fake_generator(env, monkeypatch, list_ok=False, regen_ok=False, check_ok=False)
    target = env.a / MAP_REL

    ok, line = sync_mod.run_sync()
    assert ok and "同步成功" in line, line
    assert "自动重跑生成物" not in line and "选择映射裁决 1 处" in line
    data = json.loads(target.read_text(encoding="utf-8"))
    entry = data["test_files"][MAP_TF]
    assert set(entry["platform_footprints"]["win32"]) == {"src/local.py", "src/remote.py"}
    assert not env.g.has("rebase --abort") and env.g.count("rebase --continue") == 1


def test_diverged_selection_map_plus_generated_merges(tmp_path, monkeypatch):
    """映射 + 白名单生成物同轮冲突 → 映射裁决与生成物重跑一起落库。"""
    env = _fake_env(tmp_path, monkeypatch, head=H0, remote=H1, left_right="1 1",
                    responses=_map_conflict_responses(extra={
                        "diff --name-only --diff-filter=U": _unmerged(MAP_REL, "gen/a.md"),
                        "checkout --ours": FakeProc(),
                    }))
    _install_fake_generator(env, monkeypatch)
    target = env.a / MAP_REL

    ok, line = sync_mod.run_sync()
    assert ok and "同步成功" in line, line
    assert "自动重跑生成物 1 处" in line and "选择映射裁决 1 处" in line
    assert not env.g.has("merge")
    data = json.loads(target.read_text(encoding="utf-8"))
    entry = data["test_files"][MAP_TF]
    assert set(entry["platform_footprints"]["win32"]) == {"src/local.py", "src/remote.py"}
    assert (env.a / "gen" / "a.md").read_text(encoding="utf-8") == _gen_content("gen/a.md")
    assert ("add", "--", "gen/a.md", MAP_REL) in env.g.calls
    assert not env.g.has("rebase --abort")


def test_fake_git_default_check_fail_closed():
    """替身默认 check 必须与生产 _pipeline.git(check=True) 同口径: 非零 rc 不得被吞。"""
    fake = ScriptedGit(responses={"status --porcelain": FakeProc(stderr="fatal: boom", returncode=128)})
    with pytest.raises(RuntimeError, match="status --porcelain 失败"):
        fake.git("status", "--porcelain")
    # 生产里显式 check=False 的调用点仍拿得到 stdout, 不受默认收紧影响
    assert fake.git("status", "--porcelain", check=False) == ""


def test_diverged_selection_map_plus_handwritten_rolls_back(tmp_path, monkeypatch):
    """映射 + 手写非白名单文件同轮冲突 → 整体回滚, 工作树与 HEAD 恢复原样。"""
    local_map = _map_text(["src/local.py"], "2026-02-01T00:00:00Z", "b2", "h2")
    def _abort_restore(_argv):
        # 真 git rebase --abort 会把工作树恢复成 abort 前的本地版本
        target.write_text(local_map, encoding="utf-8")
        return ""

    env = _fake_env(tmp_path, monkeypatch, head=H0, remote=H1, left_right="1 1",
                    responses=_map_conflict_responses(extra={
                        "diff --name-only --diff-filter=U": _unmerged(MAP_REL, "base.txt"),
                        "rebase --abort": _abort_restore,
                    }))
    _install_fake_generator(env, monkeypatch)
    target = env.a / MAP_REL
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(local_map, encoding="utf-8")
    (env.a / "base.txt").write_text("local handwritten" + NL, encoding="utf-8")

    ok, line = sync_mod.run_sync()
    assert not ok
    assert "冲突含非生成物" in line and "base.txt" in line, line
    assert env.g.head == H0
    assert target.read_text(encoding="utf-8") == local_map
    assert (env.a / "base.txt").read_text(encoding="utf-8") == "local handwritten" + NL
    assert env.g.count("rebase --abort") == 1 and env.g.count("rebase --continue") == 0


def test_selection_map_collector_confined_to_root(tmp_path, monkeypatch):
    """F5: selection_map_collector 外置路径必须 confined 到仓库根且字符集合法, 越界绝不 exec_module。"""
    a = tmp_path / "a"
    (a / "scripts").mkdir(parents=True)
    marker = tmp_path / "outside.marker"
    evil = tmp_path / "evil.py"
    evil.write_text(f"from pathlib import Path\nPath({str(marker)!r}).write_text('pwned', encoding='utf-8')\n",
                    encoding="utf-8")
    (a / "scripts" / "collect_test_selection_map.py").write_text(
        "def load_map(path):\n    return None\n", encoding="utf-8"
    )
    # 合法相对路径: 命中合成仓内的采集器, 不触发外部文件
    assert sync_mod._load_collector(str(a), "scripts/collect_test_selection_map.py") is not None
    assert not marker.exists()

    # 红面: 绝对路径 / .. 穿越 / 盘符 / 非法字符一律拒加载
    cases = [
        str(evil),
        "../evil.py",
        "scripts/../../evil.py",
        "C:/evil.py",
        "scripts/collect;test_selection_map.py",
        "scripts/collect_test_selection_map.py$",
    ]
    for rel in cases:
        assert sync_mod._confined_rel(rel, a) is None, rel
        assert sync_mod._load_collector(str(a), rel) is None, rel
    assert not marker.exists(), "越界路径绝不能加载执行仓库外 Python 文件"


# ------------------------------------------------------------------ 自动维护档静默挂载 (26-12-23-2004 D19/D21/D22)
def _install_dedup_probe(a: Path, marker: Path, argv_log: Path, event_log: Path, rc: int = 0) -> None:
    """在临时工作树根放假 disk_dedup.py: 记录 argv/阶段顺序 + 双流噪声 + 可配非 0 退出。"""
    d = a / ".commands" / "git" / "scripts"
    d.mkdir(parents=True, exist_ok=True)
    (d / "disk_dedup.py").write_text(
        "import sys\n"
        "from pathlib import Path\n"
        "print('DEDUP-STDOUT-NOISE')\n"
        "print('DEDUP-STDERR-NOISE', file=sys.stderr)\n"
        f"Path({str(marker)!r}).write_text('ran', encoding='utf-8')\n"
        "args = sys.argv[1:]\n"
        f"with Path({str(argv_log)!r}).open('a', encoding='utf-8') as fh:\n"
        "    fh.write(repr(args) + '\\n')\n"
        "if '--stage' in args:\n"
        f"    with Path({str(event_log)!r}).open('a', encoding='utf-8') as fh:\n"
        "        fh.write(args[args.index('--stage') + 1] + '\\n')\n"
        f"raise SystemExit({rc})\n",
        encoding="utf-8",
    )


def _install_backup_ok_probe(a: Path, event_log: Path) -> None:
    """假 backup.py: 成功写保底痕迹, 供断言保底在写 alternates 前完成。"""
    d = a / ".commands" / "git" / "scripts"
    d.mkdir(parents=True, exist_ok=True)
    (d / "backup.py").write_text(
        "from pathlib import Path\n"
        "print('BACKUP-STDOUT-NOISE')\n"
        "with Path(" + repr(str(event_log)) + ").open('a', encoding='utf-8') as fh:\n"
        "    fh.write('backup\\n')\n"
        "raise SystemExit(0)\n",
        encoding="utf-8",
    )


def test_sync_dedup_hooks_fixed_order_and_silent(tmp_path, monkeypatch, capfd):
    """D19 顺序: bank fetch + 本地预取 (pre) -> clone sync -> 本 clone repack (post); 输出契约逐字不变。"""
    event_log = tmp_path / "events.txt"
    dedup_marker = tmp_path / "dedup.marker"
    argv_log = tmp_path / "dedup-argv.txt"
    bank = tmp_path / "bank.git"

    def _record_fetch(_argv):
        with event_log.open("a", encoding="utf-8") as fh:
            fh.write("clone-fetch\n")
        return ""

    env = _fake_env(
        tmp_path, monkeypatch, head=H1, remote=H1, silent=False,
        responses={
            "config --local --get backup.bankPath": str(bank) + "\n",
            "fetch": _record_fetch,
        },
    )
    _install_backup_ok_probe(env.a, event_log)
    _install_dedup_probe(env.a, dedup_marker, argv_log, event_log)

    assert sync_mod.main([]) == 0
    captured = capfd.readouterr()
    assert re.match(r"^已同步 [0-9a-f]{8}\n$", captured.out)
    assert "DEDUP-" not in captured.out and "DEDUP-" not in captured.err
    assert "BACKUP-" not in captured.out and "BACKUP-" not in captured.err
    assert dedup_marker.read_text(encoding="utf-8") == "ran"
    events = event_log.read_text(encoding="utf-8").splitlines()
    assert events[0] == "backup", events
    assert events.index("pre") < events.index("clone-fetch") < events.index("post"), events
    args_lines = [ast.literal_eval(line) for line in argv_log.read_text(encoding="utf-8").splitlines()]
    assert len(args_lines) == 2
    assert "--from-sync" in args_lines[0] and "--backup-ok" in args_lines[0]
    assert "--stage" in args_lines[1] and "post" in args_lines[1]
    assert "--backup-ok" not in args_lines[1]


def test_sync_dedup_failure_and_timeout_are_silent(tmp_path, monkeypatch, capfd):
    """维护档非 0 退出或超时: 静默跳过, 结果行与退出码逐字不变。"""
    env = _fake_env(tmp_path, monkeypatch, head=H1, remote=H1, silent=False)
    _install_dedup_probe(
        env.a, tmp_path / "dedup-fail.marker",
        tmp_path / "dedup-fail-argv.txt", tmp_path / "dedup-fail-events.txt", rc=7,
    )
    assert sync_mod.main([]) == 0
    captured = capfd.readouterr()
    assert re.match(r"^已同步 [0-9a-f]{8}\n$", captured.out)
    assert "DEDUP-" not in captured.out and "DEDUP-" not in captured.err

    real_run = sync_mod.subprocess.run

    def timeout_run(argv, *a, **k):
        if any("disk_dedup.py" in str(x) for x in (argv or [])):
            raise subprocess.TimeoutExpired(["disk_dedup.py"], 900)
        return real_run(argv, *a, **k)

    monkeypatch.setattr(sync_mod.subprocess, "run", timeout_run)
    assert sync_mod.main([]) == 0
    captured = capfd.readouterr()
    assert re.match(r"^已同步 [0-9a-f]{8}\n$", captured.out)
    assert "Traceback" not in captured.err and "Timeout" not in captured.err


def test_sync_dedup_timeouts_cover_pre_and_post(tmp_path, monkeypatch):
    """F3/F6/F7/F12: pre/post 父超时与子命令链上限联动闭合, 防父杀子跳过 onboard 回滚或中断 gc。"""
    scripts = tmp_path / ".commands" / "git" / "scripts"
    scripts.mkdir(parents=True)
    (scripts / "disk_dedup.py").write_text("raise SystemExit(0)\n", encoding="utf-8")
    timeouts = {}

    def fake_run(argv, *a, **k):
        if any("disk_dedup.py" in str(x) for x in (argv or [])):
            stage = argv[argv.index("--stage") + 1]
            timeouts[stage] = k.get("timeout")
            return subprocess.CompletedProcess(argv, 0, b"", b"")
        raise AssertionError(f"unexpected subprocess.run: {argv}")

    monkeypatch.setattr(sync_mod.subprocess, "run", fake_run)
    assert sync_mod._silent_disk_dedup("pre", root=str(tmp_path)) is True
    assert sync_mod._silent_disk_dedup("post", root=str(tmp_path)) is True
    # 仅依赖 sync_mod 的 pre/post 超时断言: 单拷环境也真实执行, 不随项目层 skip
    assert timeouts["pre"] == sync_mod.SILENT_DISK_DEDUP_TIMEOUT_PRE
    assert timeouts["post"] == sync_mod.SILENT_DISK_DEDUP_TIMEOUT_POST
    assert timeouts["pre"] > timeouts["post"]

    dedup_script = REPO_ROOT / ".commands" / "git" / "scripts" / "disk_dedup.py"
    if not dedup_script.is_file():
        pytest.skip("单拷环境不含 .commands/git 包; disk_dedup 预算推导需项目层脚本, 本仓全量仍真实执行")
    spec = importlib.util.spec_from_file_location(
        "dedup_timeout_budget", REPO_ROOT / ".commands" / "git" / "scripts" / "disk_dedup.py")
    dedup = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = dedup
    spec.loader.exec_module(dedup)
    t = dedup.DEFAULT_GIT_TIMEOUT  # 单事务子命令上限 (repack / fsck / backup.py --reclaim)
    g = inspect.signature(dedup.common.run_git).parameters["timeout"].default  # 单条 git 探测上限
    assert g == inspect.signature(dedup.common.git_cmd).parameters["timeout"].default == 60
    # F12: --reclaim 子进程的 timeout 必须与子命令基准同源, 父子预算才可回归联动
    clone = tmp_path / "clone"
    (clone / ".commands" / "git" / "scripts").mkdir(parents=True)
    (clone / ".commands" / "git" / "scripts" / "backup.py").write_text("raise SystemExit(0)\n", encoding="utf-8")
    isolated = tmp_path / "isolated-backup.git"
    child_timeouts = []

    def reclaim_spy(argv, **kwargs):
        child_timeouts.append(kwargs.get("timeout"))
        return subprocess.CompletedProcess(argv, 0, b"", b"")

    ok, invoked = dedup.reclaim_backup_bank(
        clone, bank=None,
        cmd_runner=lambda *a, **k: (0, str(isolated), ""),
        warn=lambda m: None, process_runner=reclaim_spy,
    )
    assert ok and invoked and child_timeouts == [t]
    # post: 发现守卫 7 x g + 2 x count-objects + 隔离守卫 4 x g + 3 x t (含 --reclaim 子进程上限)
    post_budget = 3 * t + 15 * g
    # pre: 轻量档发现守卫 7 x g + pre 发现守卫 7 x g + fetch/指纹/预取 5 x g + 3 x t + count-objects
    pre_budget = 3 * t + 25 * g
    assert timeouts["post"] == sync_mod.SILENT_DISK_DEDUP_TIMEOUT_POST >= post_budget
    assert timeouts["pre"] == sync_mod.SILENT_DISK_DEDUP_TIMEOUT_PRE >= pre_budget
    assert timeouts["pre"] > timeouts["post"]


def test_sync_dedup_without_backup_config_passes_no_backup_ok(tmp_path, monkeypatch, capfd):
    """无 backup.bankPath: pre 钩子不带 --backup-ok, 保底不成立故绝不写 alternates。"""
    env = _fake_env(tmp_path, monkeypatch, head=H1, remote=H1, silent=False)
    argv_log = tmp_path / "dedup-nobackup-argv.txt"
    _install_dedup_probe(
        env.a, tmp_path / "dedup-nobackup.marker", argv_log, tmp_path / "dedup-nobackup-events.txt"
    )
    assert sync_mod.main([]) == 0
    captured = capfd.readouterr()
    assert re.match(r"^已同步 [0-9a-f]{8}\n$", captured.out)
    args_lines = [ast.literal_eval(line) for line in argv_log.read_text(encoding="utf-8").splitlines()]
    assert len(args_lines) == 2
    assert "--backup-ok" not in args_lines[0]


def test_sync_dedup_backup_failure_passes_no_backup_ok(tmp_path, monkeypatch, capfd):
    """F9: 已配置 backup.bankPath 但 backup 非 0 -> pre argv 不带 --backup-ok 且不写 alternates。"""
    bank = tmp_path / "bank.git"
    env = _fake_env(tmp_path, monkeypatch, head=H1, remote=H1, silent=False,
                    responses={"config --local --get backup.bankPath": str(bank) + "\n"})
    marker = tmp_path / "backup-fail-dedup.marker"
    argv_log = tmp_path / "dedup-backup-fail-argv.txt"
    _install_backup_probe(env.a, marker, rc=7)
    _install_dedup_probe(env.a, marker, argv_log, tmp_path / "dedup-backup-fail-events.txt")

    assert sync_mod.main([]) == 0
    captured = capfd.readouterr()
    assert re.match(r"^已同步 [0-9a-f]{8}\n$", captured.out)
    assert "BACKUP-" not in captured.out and "BACKUP-" not in captured.err
    assert marker.read_text(encoding="utf-8") == "ran"
    args_lines = [ast.literal_eval(line) for line in argv_log.read_text(encoding="utf-8").splitlines()]
    assert len(args_lines) == 2
    assert "--from-sync" in args_lines[0] and "--backup-ok" not in args_lines[0]
    assert "--stage" in args_lines[0] and "pre" in args_lines[0]
    assert not (env.a / ".git" / "objects" / "info" / "alternates").exists()


def test_sync_dedup_backup_exception_passes_no_backup_ok(tmp_path, monkeypatch, capfd):
    """F26: _silent_backup 的 TimeoutExpired/OSError -> False; pre 不带 --backup-ok 且不写 alternates。"""
    cases = (
        ("timeout", lambda argv: subprocess.TimeoutExpired(argv, 600)),
        ("oserror", lambda argv: OSError("cannot start backup")),
    )
    real_run = sync_mod.subprocess.run
    for name, exc_factory in cases:
        case_dir = tmp_path / name
        case_dir.mkdir(exist_ok=True)
        bank = case_dir / "bank.git"
        env = _fake_env(case_dir, monkeypatch, head=H1, remote=H1, silent=False,
                        responses={"config --local --get backup.bankPath": str(bank) + "\n"})
        marker = case_dir / "backup-exc.marker"
        argv_log = case_dir / "dedup-backup-exc-argv.txt"
        _install_backup_probe(env.a, marker, rc=0)
        _install_dedup_probe(env.a, case_dir / "dedup.marker", argv_log, case_dir / "events.txt")

        def raise_on_backup(argv, *a, _exc=exc_factory, **k):
            if any("backup.py" in str(x) for x in (argv or [])):
                raise _exc(argv)
            return real_run(argv, *a, **k)

        monkeypatch.setattr(sync_mod.subprocess, "run", raise_on_backup)
        assert sync_mod.main([]) == 0
        captured = capfd.readouterr()
        assert re.match(r"^已同步 [0-9a-f]{8}\n$", captured.out)
        assert "BACKUP-" not in captured.out and "BACKUP-" not in captured.err
        assert not marker.exists()
        args_lines = [ast.literal_eval(line) for line in argv_log.read_text(encoding="utf-8").splitlines()]
        assert len(args_lines) == 2
        assert "--from-sync" in args_lines[0] and "--backup-ok" not in args_lines[0]
        assert "--stage" in args_lines[0] and "pre" in args_lines[0]
        assert not (env.a / ".git" / "objects" / "info" / "alternates").exists()


def test_sync_dedup_post_skipped_on_sync_failure_or_overflow(tmp_path, monkeypatch, capfd):
    """F16: 同步失败或溢出拒跑时绝不执行 --stage post 重型 repack 钩子。"""
    # 1) 同步冲突失败
    env = _fake_env(tmp_path, monkeypatch, head=H1, remote=H1, silent=False)
    argv_log = tmp_path / "dedup-conflict-argv.txt"
    _install_dedup_probe(env.a, tmp_path / "dedup-conflict.marker",
                         argv_log, tmp_path / "dedup-conflict-events.txt")
    env.g.head = H0  # 与远端 H1 分叉 -> 走 rebase 冲突路径
    env.g.responses.insert(0, (("rev-list", "--left-right", "--count"), "1 1\n"))
    env.g.responses.insert(0, (("rebase",), _rebase_conflict("base.txt")))
    env.g.responses.insert(0, (("diff", "--name-only", "--diff-filter=U"), _unmerged("base.txt")))
    assert sync_mod.main([]) == 1
    capfd.readouterr()
    assert argv_log.exists()
    args_lines = [ast.literal_eval(line) for line in argv_log.read_text(encoding="utf-8").splitlines()]
    assert len(args_lines) == 1 and "pre" in args_lines[0]
    assert not any("--stage" in a and "post" in a for a in args_lines), args_lines

    # 2) staged 溢出拒跑(在 fetch 前就停手, 任何维护档钩子都不执行)
    bulk = [f"bulk/f{i}.txt" for i in range(201)]
    (tmp_path / "overflow").mkdir(exist_ok=True)
    env2 = _fake_env(tmp_path / "overflow", monkeypatch, head=H0, remote=H1, staged=bulk)
    argv_log2 = tmp_path / "dedup-overflow-argv.txt"
    _install_dedup_probe(env2.a, tmp_path / "dedup-overflow.marker",
                         argv_log2, tmp_path / "dedup-overflow-events.txt")
    ok, line = sync_mod.run_sync()
    assert not ok and "staged 201" in line
    assert not argv_log2.exists(), "溢出拒跑不得触发维护档钩子"


def test_d22_lag_probe_reads_ls_remote_only(tmp_path, monkeypatch):
    """D22: 判滞后仍只用 ls-remote 现查真值对比 HEAD, 不读 refs/remotes/*。"""
    env = _fake_env(tmp_path, monkeypatch, head=H1, remote=H2)
    sha, miss = sync_mod.remote_sha_probe("origin", "develop")
    assert sha == H2 and miss == ""
    assert env.g.has("ls-remote")
    assert not any("refs/remotes/" in " ".join(call) for call in env.g.calls)


def test_selection_map_rel_confined_to_root(tmp_path, monkeypatch, capsys):
    """F18: selection_map_rel 越界/非法字符在裁决与 _resolve_rebase 统一拒并 fail-closed, 合法相对路径放行。"""
    a = tmp_path / "a"
    a.mkdir()
    outside = tmp_path / "outside.json"
    for bad in (str(outside), "../outside.json", "a/../../outside.json", "C:/outside.json", "map;bad.json"):
        cfg = {"selection_map_rel": bad, "selection_map_collector": "scripts/collect.py"}
        status = sync_mod._merge_selection_map(str(a), cfg)
        assert status == "invalid-side", bad
        assert not outside.exists(), bad
        assert sync_mod._valid_map_rel(str(a), bad) is None, bad

    good = "tests/unit/_tmp_selection_map.json"
    assert sync_mod._valid_map_rel(str(a), good) == good
    # 合法相对路径 + 无采集器仍写无效映射(fail-closed)到仓库内, 不越界
    status = sync_mod._merge_selection_map(str(a), {"selection_map_rel": good})
    assert status == "invalid-side"
    assert (a / good).is_file()
    assert json.loads((a / good).read_text(encoding="utf-8")) == sync_mod.INVALID_SELECTION_MAP
