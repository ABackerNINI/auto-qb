r"""_tmp_bootstrap 自举的回归阵(计划 26-11-02-0657; 固定实例目录与同步清空按计划 26-12-19-0719 D19-D24)。

防四件事:
1. 候选根字面量散落 —— TMP_ROOT_CANDIDATES 必须全局唯一, 别处不得复制盘符/标记;
2. 探测/外部值自愈/幂等的核心行为漂移(本进程内可验幂等口、标记判定与外部 TMPDIR 吞并;
   锁的端到端已在本计划实施记录里实测, 这里留进程级用例);
3. 固定实例目录接管漂移(计划 26-12-19-0719 R10): 每 clone 一个固定目录只留 1 份, 三种结局(新建 /
   属主活着拒绝 / 属主已死改名暂存后新建并同步清空), 改名即原子抢占(接管锁串行化)、被瞬时占用挡住先小退避重试、仍被拒不降级成
   原地清空, 60 秒安全阀, 判活保守(标记读不动 / 查不动都按活), 排障参数只认一种形态, 旧名与别人的目录不碰;
4. 删除健壮性: 只读文件与只读目录清得掉(旧 shutil.rmtree(ignore_errors=True) 静默失败的根因),
   单个条目删不掉不拦其余, 链接条目不清只读、不顺着删到树外, 列目录途中被调包成链接也不下钻。

纪律: 一切落盘动作都在 tmp_path 下的假 base 上做, 打桩 _pick_root / _repo_hash / 判活, 绝不碰真实 base;
模块级 autouse 夹具默认让 _pick_root 当场失败, 漏打桩的用例自己会红并指名。真起子进程的用例(并发接管)从
sidefx 台账剔除自身 spawn。

## 测试计划
- test_candidates_single_source: 候选根字面量全仓库唯一, 不得复制到第二处
- test_candidates_order_is_r_h_system: 固定顺序 R->H->系统 temp 回落(None); 映射盘共享(Z:\R)不得入候选
- test_bootstrap_mark_recognition: 路径含标记即自举值, 平台绝对外部路径样本不算(Win 盘符路径 / POSIX /var 系)
- test_external_tmpdir_swallowed_with_warning: 外部 TMPDIR 不 rc=4, stderr [WARN] + 原值, 自举接管
- test_idempotent_bootstrap_value_accepted: 继承的自举值幂等复用, 不重探测
- test_lock_zombie_dual_condition: 僵尸判定 —— pid 死 / pid 活但 CreateTime 不符
- test_retarget_cov_data_file: coverage 改 _filename 保后缀, combining 改 data_file, 未自举时 no-op
- test_take_over_creates_fixed_dir_with_owner_mark_when_absent: 目录不存在 -> 就位 `<base>/<hash8>/` 并写属主标记(与锁 owner 同形), 新目录只有标记, TMPDIR / gettempdir / COVERAGE_FILE 跟过去
- test_take_over_rejects_when_owner_alive_and_prints_owner: 属主活着 -> rc=3 + 打印属主(pid / 启动 / repo 三项值都对得上, 经 repr 转义)与排障参数提示; 原目录不动、不新建、不改 TMPDIR; 拒绝后锁已释放可立刻再抢
- test_take_over_dead_owner_renames_creates_and_clears_readonly_tree: 属主已死 -> 改名暂存、新建空目录写标记、同步清空暂存(含 cov 与 cov.<host>.<pid>.<后缀> 兄弟文件 / 只读文件 / 只读目录), base 下不留 .old-*
- test_take_over_treats_missing_or_unreadable_mark_as_dead: 标记缺失 / 空 / 非 k=v / pid 非整数 / 非正数 / 非 UTF-8 字节, 都按属主已死接管
- test_live_mark_with_stray_line_still_means_alive: 活属主标记旁夹一行没有等号的杂文: 杂文行被滤掉, 属主照样判活, rc=3 目录不动
- test_take_over_mark_unreadable_means_alive: 标记文件在但读不动(拒绝访问)-> 按属主活着处理: rc=3 + 「标记读不动」+ 排障提示, 不改名不清空; 写重型锁遇读不动的标记同样不抢不删, _LOCK_HELD 不被改动
- test_staging_mark_unreadable_is_not_used_as_room: 同号暂存的 owner 标记读不动 -> 不拿它腾地方、不清它, rc=3 + 「标记读不动」, staging 与 d 原样不动
- test_sweep_keeps_leftover_with_unreadable_mark: 残骸 pid 已死但 owner 标记读不动 -> 拿不准按活, 清扫返回空且目录保留
- test_take_over_rename_denied_rejects_without_clearing_in_place: 改名暂存被拒 -> 先小退避重试(CLAIM_RETRIES 次, 合计约 2 秒), 仍被拒才 rc=3 + 打印上一轮属主 + 提示排障参数; 不降级成原地清空(内容与旧标记原样不动)
- test_take_over_rename_denied_transient_then_succeeds: 瞬时占用挡住改名(前几次 PermissionError)-> 退避后重试成功, 照常接管不拒绝
- test_stale_dead_verdict_restores_live_dir_instead_of_stealing: 读到「已死」后目录已被并发接管者换成活目录 -> 改名搬走的活目录原样还回去, 回头重读到活属主而拒绝, 不删不占
- test_restore_failure_rejects_without_clearing_staging: 活目录原样还回又失败 -> rc=3 说明现场, 不清暂存、不再重试; 残骸清扫不删里面住着活属主的暂存
- test_claimed_flag_reset_each_round_so_finally_never_clears_live_staging: 上一轮抢到暂存但就位失败, 下一轮暂存是活目录且拒绝: finally 不许沿用上一轮的 claimed 清掉活目录
- test_staging_holding_live_other_dir_is_not_used_as_room: 同号暂存名下是别的活进程的目录 -> 不拿它腾地方、不清它, rc=3
- test_atomic_takeover_lock_four_racers_exactly_one_wins: 内核级接管锁: 真起四个子进程并发接管(属主已死 / 目录不存在 两种起点; 子进程显式 PYTHONUTF8=1), 临界区内同时只有一人, 一胜三拒, 目录属主仍是赢家(活目录没被搬走), 输家读到赢家活标记, 不留暂存与暂名, 锁文件还在且 0 字节
- test_clear_stops_at_valve_and_bootstrap_continues: 安全阀到点立即停手, 恰删一个文件(与目录项顺序无关), 残留留在暂存并打一行 [WARN]; 回收不另起预算, 死 pid 残骸原样还在且被点名, 自举照常继续
- test_undeletable_leftover_is_reported: 残骸里有删不掉的条目(不走安全阀)-> 自举照常返回, [WARN] 写「有条目删不掉」并点名该残骸
- test_take_over_exhausts_attempts_and_rejects_with_rc3: 就位连续失败到 PUBLISH_ATTEMPTS 次 -> rc=3(与被占同一出口), 打印连续失败次数与最后一次的错, 自己抢到的暂存与没就位的暂名照常清空, 就位失败放锁退避后重新拿锁重试
- test_takeover_lock_exclusive_and_released_on_process_exit: G1 真子进程持锁: 持有期间父进程非阻塞抢锁失败(Windows 上删锁文件也被内核拒绝); 子进程不解锁 os._exit / 显式释放后锁立刻可再抢, 锁文件 0 字节
- test_takeover_recovers_after_holder_crash_at_every_stage: G3 持有者在 K1(改名暂存后)/ K2(建了就位暂名)/ K3(暂名带标记)/ K4(就位后放锁前)/ K5(放锁后清暂存途中)os._exit 崩溃: 锁已被内核释放, 下一个会话照常就位并回收死 pid 残骸
- test_lock_wait_timeout_rejects_with_rc3: G4 等锁到上限仍拿不到 -> rc=3「接管进行中」带锁文件路径与目录状态(目录在 / 目录不存在两种分支), 按轮询间隔等到上限, 原目录一个字节不动, 拒绝后 _INSTANCE_ROOT 为空
- test_lock_wait_then_reread_live_owner_rejects: G4/F12 被占两次后拿到锁, 锁内重读到活属主(拿锁前是死属主)-> rc=3「被占」打印活属主 pid(不是拿锁前的死属主), 活目录没被搬走
- test_lock_file_unopenable_rejects_with_path: G4 锁文件打不开(路径被同名目录占住)-> rc=3「锁文件打不开」带路径, 不无锁推进
- test_lock_posix_flock_branch_nonblocking_and_release: G5 POSIX 分支(假 fcntl 接缝): 抢锁一律 flock(LOCK_EX|LOCK_NB), BlockingIOError 算被占, 放锁调 LOCK_UN, 被拒时也关 fd
- test_lock_posix_flock_oserror_other_than_busy_is_unopenable: F1/F9 POSIX 分支非被占 OSError(如 EIO)上抛 -> rc=3「锁文件打不开」带锁路径, fd 已关, 没建实例目录
- test_lock_posix_flock_permission_error_is_unopenable_not_busy: F1 POSIX 上 flock 抛 PermissionError 不许当锁被占: 立刻「锁文件打不开」, 不轮询等满上限
- test_lock_msvcrt_branch_fake_seam_calls_and_errno13_is_busy: F13/F17 Windows msvcrt 假接缝: 每次锁定前 lseek(0, SEEK_SET), LK_NBLCK(1) 两次(第一次 errno 13 判被占), LK_UNLCK(1) 一次
- test_lock_msvcrt_branch_eio_is_unopenable: F17 msvcrt 分支 locking 抛 EIO -> 上抛成「锁文件打不开」, fd 已关, 没建实例目录
- test_preclear_failure_is_retried_after_lock_and_reported: F2/F11 同号暂存预清空失败 -> 放锁后统一出口再清一次, 仍清不掉则 [WARN] 点名, 自举照常继续
- test_preclear_failure_warned_before_systemexit_rejection: F2/F19 同号残骸预清空失败 + 同轮被拒 -> 拒绝行先出, 随后 [WARN] 点名残留
- test_preclear_failure_reported_when_claim_rename_fails: F15 同号残骸预清空失败 + 改名暂存失败拒绝 -> [WARN] 仍上报预清空残留, 锁已释放
- test_pending_clear_failure_reported_in_exhausted_message: F3/F11/F16 同号暂名清不掉 -> 重试耗尽, 拒绝文案点名 pending 路径(「没清掉的残骸」), [WARN] 先打出该残骸
- test_takeover_lock_name_never_collides_and_survives: G6 锁文件名 .<目录名>.lock 不与合法 --aq-tmp-dir 取值 / 残骸正则 / 固定目录名 / 旧名相撞; 一整轮接管加清扫后它还在、0 字节、每目录名只 1 个
- test_critical_section_does_no_clearing: G7/F8/F18 临界区(拿锁到放锁之间)零清空: 同号残骸(.old-<me> / .new-<me>)预清空都在拿锁之前, 自己抢到的暂存与死 pid 残骸都在放锁之后清(下标 > first_release)
- test_pid_alive_posix_only_missing_pid_is_dead: POSIX 探针 ESRCH 才判死, EPERM / 其它 OSError / 溢出都算查不动; 收口到 _pid_alive 只有 gone 判死
- test_pid_alive_access_denied_means_alive_windows_branch: Windows 分支 OpenProcess 失败只把 87 判死, 拒绝访问(5)判活; 退出码 259 活 / 其它死 / 查不动判活
- test_pid_alive_illegal_pids_are_dead: 非正数与超范围 pid 直接判死, 不去问操作系统; 上界 0xFFFFFFFF 是合法 pid, 照常问
- test_owner_alive_reused_pid_is_dead_on_windows_only: Windows 口径核创建时间(差恰为容差判活、再多 0.01 判死; 核不了判活), POSIX 口径不核; 真进程上按平台口径成立
- test_owner_alive_unreadable_pid_is_dead: 没有可信 pid 即判死, 不去判活; 标记读不动(None)判活
- test_reject_occupied_distinguishes_unknown_liveness: 确认活着 -> 等属主结束; 查不动(问不到 pid / 创建时间核对不了 / 标记读不动)-> 注明按活处理并提示提权重跑, 与被占同一出口, 不设按龄兜底
- test_describe_owner_escapes_and_clips_mark_fields: 属主字段经 repr 转义、限长: 控制字符与伪造的提示行不原样上终端
- test_requested_dir_name_reads_both_forms: 排障参数认 `--aq-tmp-dir=X` 与空格写法, 末次为准, 缺值 / 裸 `--` 之后不取
- test_debug_dir_reserved_prefix_case_insensitive_not_overbroad: 保留前缀 old- / new- 大小写都算(Windows 目录名不区分大小写), 但只认这两个前缀: older-1 / newest / renew 这类合法后缀不误拒
- test_debug_param_valid_takes_over_requested_dir: 合法形态生效, 指定目录走同一套接管规则(死属主旧内容清空重建), 默认固定目录不建不碰
- test_debug_param_invalid_shapes_reject_startup_before_touching_disk: 落在 base 之外 / 不是一级子目录 / 不是自己 hash8 / 空段 / 保留前缀 old- new-(含大小写变体)/ 空值 -> rc=4(区别于 rc=3), 在探测 base 之前拒绝, 盘上零落盘
- test_debug_param_occupied_dir_rejects: 指定的目录被活属主占着 -> rc=3 + 打印属主
- test_debug_param_inherited_bootstrap_root_wins: 继承了自举值的进程给排障参数 -> 形态照校验, 之后复用继承值并 [WARN] 说明已忽略, 不重新接管
- test_debug_dir_mismatch_detects_silent_channels: 对账只看 pytest 认到的取值与生效目录名是否一致: 一致 / 未给不报, 不一致返回带两个取值的说明
- test_root_conftest_reconciles_pytest_seen_debug_dir: tests/conftest.py::pytest_configure 用 getoption 取值对账, 不一致抛 pytest.UsageError(rc=4), 一致 / 未给放行
- test_take_over_sweeps_own_staging_and_pending_leftovers: 接管成功后清掉自己改名抢到的暂存与 pid 已死的 .old-<pid> / .new-<pid> 残骸; pid 活着的一概不碰(对方正在接管途中)
- test_take_over_clears_same_pid_staging_and_pending_leftovers: pid 复用: 同号的 .old-<pid> / .new-<pid> 残骸(里面是已死前主的遗留)被腾掉, 照常就位, 不 rc=3
- test_sweep_leftovers_matches_exact_shape_only: 暂存回收只认 `<目录名>.old-<ASCII 纯数字>` / `.new-<ASCII 纯数字>` 精确形态, 非 ASCII 数字尾、别的目录名的暂存、别人的排障目录一概不碰
- test_take_over_leaves_old_names_and_other_clones_untouched: 旧名 <hash8>-<pid>-<rand6>、.deleting-*、别的 hash8 目录与杂项文件原样不动
- test_stray_file_at_instance_dir_name_is_taken_over: base 下 <hash8> 被普通文件占着 -> 按标记缺失接管, 文件随暂存清掉, 目录照常就位
- test_inherited_bootstrap_root_skips_takeover: 继承自举值的子进程(xdist worker / 嵌套 pytest)复用实例目录, 不重新接管
- test_clear_tree_undeletable_entry_does_not_block_rest: 回调重试仍失败时吞掉不抛; 树里一个删不掉的条目不拦其余条目, 返回没删净
- test_clear_tree_skips_unreadable_subtree_and_deletes_rest: 读不进去的子树(受保护 ACL)只跳过它、不抛, 同树其余照删, 返回没删净
- test_clear_tree_rereads_dir_after_clearing_readonly: 列目录第一次 PermissionError -> 清该目录只读位 -> 重读成功, 子项随后被删(与平台无关的打桩验法)
- test_clear_tree_does_not_descend_when_dir_swapped_for_link: 列目录途中真目录被换成指向树外的链接 -> 清单作废, 只摘链接本身, 树外同名文件一个字节不动
- test_clear_tree_skips_readonly_clear_when_dir_swapped_after_scandir_error: 首次列目录 PermissionError 时目录已被换成指向树外只读目标的链接 -> 不清只读位(chmod 不顺着链接改树外), 只摘链接
- test_clear_tree_stops_descending_when_parent_swapped_during_child_unlink: 清子项途中父目录被换成指向树外的链接 -> 下一个子项之前停止下钻, 只摘链接, 树外同名文件不动
- test_clear_tree_removes_swapped_link_before_rmdir: 清完唯一子项、rmdir 前被换成指向树外只读文件的链接 -> 核身份认出链接, 只摘链接本身, 树外只读文件不动
- test_retry_after_readonly_clears_flag_and_retries_func: 回调传真 os.unlink 与 os.rmdir: 重试前失败项与父目录的只读位都已清掉, 原调用重试一次; _clear_readonly 对 0o400 目录清位后同时带 S_IWRITE 与 S_IRWXU
- test_retry_after_readonly_ignores_other_funcs_and_links: unlink/rmdir 以外的 func 不重试也不清只读; 链接条目不清只读, 树外只读文件 mode 不变
- test_clear_tree_does_not_follow_links_out_of_tree: 树内符号链接 / 目录符号链接 / junction 指向树外只读文件时只删链接本身, 树删净, 树外文件字节与 mode 不变
- test_acquire_instance_root_survives_staging_clear_failure: 自举层端到端: 清暂存抛异常不影响自举, 实例根照常交出, 残骸留待下一轮
- test_no_background_reap_worker_left: 后台删除 worker 整套(spawn / 脱离参数 / 年龄阈值)已删净, 模块不再引用 subprocess
- test_root_conftest_registers_aq_tmp_dir_option: 排障参数只由 tests/conftest.py 注册一次且名字取模块常量, tests/unit/conftest.py 不重复注册
"""
from __future__ import annotations

import ast
import errno
import importlib.util
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import threading
from pathlib import Path

import pytest

import _covgate
import _tmp_bootstrap as tb
from clock import wait_until

REPO = Path(__file__).resolve().parent.parent.parent
UNIT_DIR = Path(__file__).resolve().parent  # 并发接管用例的子进程从这里导入 _tmp_bootstrap
HASH8 = "abc12345"  # 假 clone 的 hash8(打桩 _repo_hash 用)
DEAD_PID = 99999999  # 约定已死的 pid(本文件判活一律打桩, 不依赖操作系统对这个号的实际回答)


@pytest.fixture(autouse=True)
def _never_touch_real_base(monkeypatch):
    """机械守卫: 默认把 base 探测换成当场失败 —— 本文件任何用例漏打桩 _pick_root 就红并指名, 绝不碰真实 base。

    用例里的 _fake_base 与 monkeypatch.setattr 后设仍然生效(后设覆盖先设)。
    """
    def unstubbed_pick_root():
        pytest.fail("用例未打桩 _pick_root, 会碰真实 base")

    monkeypatch.setattr(tb, "_pick_root", unstubbed_pick_root)


def test_candidates_single_source():
    """TMP_ROOT_CANDIDATES 字面量(盘符+标记组合)全仓库唯一, 不得复制到第二处。"""
    offenders: list[str] = []
    pat = re.compile(r'TMP_ROOT_CANDIDATES\s*=\s*\(')
    for p in REPO.rglob("*.py"):
        if ".venv" in p.parts or ".git" in p.parts:
            continue
        if p.samefile(REPO / "tests" / "unit" / "_tmp_bootstrap.py") or p.samefile(Path(__file__)):
            continue
        try:
            if pat.search(p.read_text(encoding="utf-8", errors="ignore")):
                offenders.append(str(p))
        except OSError:
            continue
    assert not offenders, f"候选根定义散落: {offenders}"


def test_candidates_order_is_r_h_system():
    r"""固定顺序 R->H->系统回落(None), 与用户拍板口径一致(26-11-28: 映射盘共享 Z:\R 不得入候选)。"""
    cands = list(tb.TMP_ROOT_CANDIDATES)
    assert cands[0][0] == "R:\\" and cands[1][0] == "H:\\"
    assert cands[-1][0] is None, "最后一级必须是系统 temp 回落(None)"
    assert not any(c[0] and str(c[0]).upper().startswith("Z:")
                   for c in cands), ("Z: 是映射盘(VMware HGFS), realpath 会解析成 UNC => 卷语义用例成片假红 —— 不得入候选(26-11-28 撤回实证)")


def _external_tmp_samples() -> list[str]:
    """平台**绝对**外部路径样本(不含标记)。

    Windows 盘符路径字面量在 POSIX 上是相对路径 —— 容器内 cwd 为
    /root/auto-qb-tests/<slug>/code 时解析结果恰好含 BOOTSTRAP_MARK
    ("auto-qb-tests"), 会把样本误判成自举路径(2026-11-12 容器全量实证)。
    样本必须按平台取真绝对路径, 且 realpath 后不含标记。
    """
    if os.name == "nt":
        return ["C:\\Windows\\Temp", "H:\\Temp"]
    return ["/var/tmp", "/usr/tmp"]


def test_bootstrap_mark_recognition():
    assert tb._is_bootstrap_path(os.environ["TMPDIR"])  # 本进程已被自举接管
    for sample in _external_tmp_samples():
        assert not tb._is_bootstrap_path(sample), sample


def test_external_tmpdir_swallowed_with_warning(tmp_path, monkeypatch, capsys):
    """外部 TMPDIR(不含标记)-> 不再 SystemExit(4): 响亮警告后清掉外部值, 自举接管(拍板 D2)。

    红->绿: 旧实现在此直接 SystemExit(4), 本用例不包 pytest.raises, 必然红。
    """
    external = _external_tmp_samples()[0] + "-not-marked"
    base = tmp_path / tb.BOOTSTRAP_MARK  # 不复制候选根字面量, 只钉在 tmp_path 下
    base.mkdir()
    monkeypatch.setattr(tb, "_INSTANCE_ROOT", None)
    monkeypatch.setenv("TMPDIR", external)
    monkeypatch.setenv("COVERAGE_FILE", "sentinel-cov")  # setdefault 既有值不改, 也不污染全局
    monkeypatch.setattr(tb, "_pick_root", lambda: base)
    monkeypatch.setattr(tempfile, "tempdir", None)  # gettempdir 会缓存, 退出用例后由 monkeypatch 还原

    root = tb._acquire_instance_root(argv=[])

    assert root.parent == base
    assert tb._INSTANCE_ROOT == root
    assert tb._is_bootstrap_path(str(root))  # 实例根含标记(继承自 base)
    assert os.environ["TMPDIR"] == str(root)
    assert tb._norm(tempfile.gettempdir()) == tb._norm(root)
    assert os.environ["COVERAGE_FILE"] == "sentinel-cov"

    err = capsys.readouterr().err
    assert "[WARN]" in err
    assert repr(external) in err  # 警告以 {env!r} 打印原值(反斜杠转义)
    assert "外部值被忽略" in err and "自举接管" in err


def test_idempotent_bootstrap_value_accepted(monkeypatch):
    """含标记的 TMPDIR(继承自举值, xdist worker/嵌套 pytest 场景)-> 幂等复用不重探测。"""
    monkeypatch.setattr(tb, "_INSTANCE_ROOT", None)
    marked = os.environ["TMPDIR"]  # 本进程已被自举接管, 即合法样本
    monkeypatch.setenv("TMPDIR", marked)
    assert tb._acquire_instance_root(argv=[]) == Path(marked)


def test_lock_zombie_dual_condition(tmp_path):
    """僵尸判定: pid 死 -> 僵尸; pid 活 + CreateTime 不符 -> 僵尸(PID 复用)。"""
    d = tmp_path / "lock-probe"
    d.mkdir()
    assert tb._lock_zombie(d, {"pid": "99999999", "create_time": "0"})
    me = os.getpid()
    assert not tb._lock_zombie(d, {"pid": str(me), "create_time": str(tb._proc_create_time(me) or 0)})
    assert tb._lock_zombie(d, {"pid": str(me), "create_time": "1"})  # 同人不同皮


def test_retarget_cov_data_file(tmp_path, monkeypatch):
    """coverage 重定向: 主 cov 改写已缓存的 _filename(保留原后缀), combining 改 config.data_file。

    为什么必须改 _filename 而不是 config.data_file: pytest-cov 在 conftest 导入前已
    start(), CoverageData 已缓存完整文件名 —— 实测探针见 _tmp_bootstrap.retarget_cov_data_file。
    """
    root = tmp_path / "inst"
    root.mkdir()
    monkeypatch.setattr(tb, "_INSTANCE_ROOT", root)

    class _Data:
        _basename = r"C:\repo\.coverage"
        _filename = r"C:\repo\.coverage.NINI.pid1.XXXX"

    class _Cfg:
        data_file = r"C:\repo\.coverage"

    class _Cov:
        def __init__(self):
            self._data = _Data()
            self.config = _Cfg()

    class _Ctl:
        def __init__(self):
            self.cov = _Cov()
            self.combining_cov = _Cov()

    ctl = _Ctl()

    class _PM:
        def get_plugin(self, name):
            class _P:
                cov_controller = ctl

            return _P()

    class _Config:
        pluginmanager = _PM()

    tb.retarget_cov_data_file(_Config())
    target = str(root / "cov")
    assert ctl.cov._data._filename == target + ".NINI.pid1.XXXX"
    assert ctl.combining_cov.config.data_file == target

    # 无覆盖率插件 / 未自举: 静默 no-op(不炸)
    monkeypatch.setattr(tb, "_INSTANCE_ROOT", None)
    tb.retarget_cov_data_file(_Config())


# ---- 固定实例目录的接管(D19-D21) ----
# 纪律: 假 base 钉在 tmp_path 下, _pick_root / _repo_hash / 判活全部打桩, 绝不碰真实 base;
# _pick_root 漏打桩由模块级 autouse 夹具 _never_touch_real_base 当场拦下。


def _fake_base(tmp_path, monkeypatch) -> Path:
    """假 base + 打桩 base 探测与 hash8: 本文件一切落盘动作都不出 tmp_path。"""
    base = tmp_path / tb.BOOTSTRAP_MARK
    base.mkdir()
    monkeypatch.setattr(tb, "_pick_root", lambda: base)
    monkeypatch.setattr(tb, "_repo_hash", lambda: HASH8)
    return base


def _only_these_alive(monkeypatch, *pids: int) -> None:
    """判活打桩(单点 _probe_pid): 只有列出的 pid 算活着, 其余一律不存在。"""
    alive = set(pids)
    monkeypatch.setattr(tb, "_probe_pid", lambda pid: tb._PROBE_ALIVE if pid in alive else tb._PROBE_GONE)


def _no_sleep(monkeypatch) -> list[float]:
    """把退避等待换成记录器(用例不真睡), 返回记录到的秒数列表。"""
    sleeps: list[float] = []
    monkeypatch.setattr(tb, "_sleep", lambda seconds: sleeps.append(seconds))
    return sleeps


def _base_names(base: Path, name: str = HASH8) -> list[str]:
    """base 下除接管锁 `.<目录名>.lock`(0 字节、永不删)之外的条目名(排序)。"""
    lock = tb._takeover_lock_name(name)
    return sorted(p.name for p in base.iterdir() if p.name != lock)


def _assert_lock_released(base: Path, name: str = HASH8) -> None:
    """拒绝路径(临界区内抛 SystemExit)也必须放锁: 锁立刻可再抢, 再放掉。"""
    fd, backend, _ = tb._acquire_takeover_lock(base, name)
    tb._release_takeover_lock(fd, backend)


def _fresh(monkeypatch) -> None:
    """让下一次 _acquire_instance_root 从头自举: 清进程级缓存, 不继承本会话的 TMPDIR / COVERAGE_FILE。"""
    monkeypatch.setattr(tb, "_INSTANCE_ROOT", None)
    monkeypatch.delenv("TMPDIR", raising=False)
    monkeypatch.delenv("COVERAGE_FILE", raising=False)
    monkeypatch.setattr(tempfile, "tempdir", None)


def _dead_mark(pid: int = DEAD_PID) -> str:
    """一个已死属主的标记(四行 k=v, 与写重型锁的 owner 文件同形)。"""
    lines = [f"pid={pid}", "create_time=1.0", "repo=C:\\gone\\clone", "started=2026-12-19 01:02:03"]
    return "\n".join(lines) + "\n"


def test_take_over_creates_fixed_dir_with_owner_mark_when_absent(tmp_path, monkeypatch, capsys):
    """目录不存在 -> 就位固定目录 `<base>/<hash8>/` 并写属主标记; 新目录是空的, 只有标记。"""
    base = _fake_base(tmp_path, monkeypatch)
    _fresh(monkeypatch)

    root = tb._acquire_instance_root(argv=[])

    assert root == base / HASH8 and root.is_dir(), "不带排障参数时实例根恒为 <base>/<hash8>/"
    assert sorted(p.name for p in root.iterdir()) == [tb.OWNER_MARK], "会话用的目录是新建的空目录"
    assert _base_names(base) == [HASH8], "就位不留暂名"
    info = tb._read_mark(root)
    assert sorted(info) == ["create_time", "pid", "repo", "started"], "属主标记与写重型锁的 owner 文件同形"
    assert info["pid"] == str(os.getpid()) and info["repo"] == tb._norm(tb._repo_root())
    assert info["started"] and tb._owner_alive(info), "标记写的是本进程, 按真实判活为活"
    if os.name == "nt":
        assert float(info["create_time"]) == pytest.approx(tb._proc_create_time(os.getpid()))
    assert os.environ["TMPDIR"] == str(root)
    assert tb._norm(tempfile.gettempdir()) == tb._norm(root)
    assert os.environ["COVERAGE_FILE"] == str(root / "cov")
    err = capsys.readouterr().err
    assert "[WARN]" not in err and "[FATAL]" not in err, f"健康路径不打警告也不打致命行:\n{err}"


def test_take_over_rejects_when_owner_alive_and_prints_owner(tmp_path, monkeypatch, capsys):
    """属主活着 -> 直接拒绝: rc=3, 打印属主与排障参数提示; 不新建、不清空、不改 TMPDIR。"""
    base = _fake_base(tmp_path, monkeypatch)
    d = base / HASH8
    d.mkdir()
    (d / "left.txt").write_text("prev", encoding="ascii")
    (d / tb.OWNER_MARK).write_text(tb._owner_mark_text(tb._proc_create_time(os.getpid())), encoding="utf-8")
    _fresh(monkeypatch)

    with pytest.raises(SystemExit) as caught:
        tb._acquire_instance_root(argv=[])

    assert caught.value.code == tb.RC_TEST_LOCKED == 3
    err = capsys.readouterr().err
    assert "测试实例目录被占" in err and str(d) in err
    assert f"pid={os.getpid()}" in err, "打印属主 pid"
    assert f"repo={tb._norm(tb._repo_root())!r}" in err, "repo 的值要对得上(不许丢成问号; 经 repr 转义)"
    assert re.search(r"启动='\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}'", err), "启动时间的值要对得上"
    assert "等属主结束" in err and "查不动" not in err, "确认活着: 文案是等属主结束"
    assert tb.AQ_TMP_DIR_OPTION in err, "被占时提示排障参数"
    assert sorted(p.name for p in d.iterdir()) == ["left.txt", tb.OWNER_MARK], "原目录一个字节不动"
    assert tb._read_mark(d)["pid"] == str(os.getpid()), "属主标记没被覆盖"
    assert _base_names(base) == [HASH8], "不新建暂存、不另建目录"
    assert "TMPDIR" not in os.environ and tb._INSTANCE_ROOT is None
    _assert_lock_released(base)  # 临界区内抛 SystemExit 后锁已释放


def test_take_over_dead_owner_renames_creates_and_clears_readonly_tree(tmp_path, monkeypatch):
    """属主已死 -> 改名暂存(接管锁内)、新建空目录写标记、进程内同步清空暂存, 只读文件与只读目录也清得掉。

    旧实现的根因在这里回验: shutil.rmtree(ignore_errors=True) 在 Windows 上删只读文件失败被静默吞掉,
    残骸每轮重试每轮失败(计划 §02)。
    """
    base = _fake_base(tmp_path, monkeypatch)
    d = base / HASH8
    basetemp = d / "pytest-of-user" / "pytest-0"
    (basetemp / "sub").mkdir(parents=True)
    (d / "roparent" / "empty").mkdir(parents=True)
    (d / "cov").write_text("cov-data", encoding="ascii")
    # 覆盖率真实落盘形态的兄弟文件 cov.<主机名>.<pid>.<后缀>: 同样随旧目录被清, 一个不留
    for i, name in enumerate(("cov.NINI.pid4242.XXXX", "cov.HOST-9.pid77722.AbCd")):
        (d / name).write_text("cov-data", encoding="ascii")
        if i == 1:
            os.chmod(d / name, stat.S_IREAD)
    (basetemp / "ro.txt").write_text("x", encoding="ascii")
    (basetemp / "sub" / "ro2.txt").write_text("y", encoding="ascii")
    (d / tb.OWNER_MARK).write_text(_dead_mark(), encoding="utf-8")
    os.chmod(basetemp / "ro.txt", stat.S_IREAD)
    os.chmod(basetemp / "sub" / "ro2.txt", stat.S_IREAD)
    # 只读目录(POSIX 上读不了、也删不了里面的子项, 靠清只读位后重读 / 重试; Windows 只认只读位)
    os.chmod(basetemp / "sub", stat.S_IREAD)
    # 只读父目录套一个空子目录: 删子项取决于父目录的 w+x, 只清子项自身不够, 回调必须连父目录一起清
    os.chmod(d / "roparent", stat.S_IREAD | stat.S_IXUSR)
    _only_these_alive(monkeypatch, os.getpid())
    _no_sleep(monkeypatch)
    _fresh(monkeypatch)

    root = tb._acquire_instance_root(argv=[])

    assert root == d
    assert sorted(p.name for p in root.iterdir()) == [tb.OWNER_MARK], "会话目录是新建的空目录: 上一轮文件(含 cov 一族)一个不留"
    assert tb._read_mark(root)["pid"] == str(os.getpid())
    assert _base_names(base) == [HASH8], "改名走的暂存已同步清空(含只读文件 / 只读目录 / 只读父目录), 不留 .old-*"
    assert os.environ["TMPDIR"] == str(root)


@pytest.mark.parametrize(
    "mark_text",
    [None, "", "garbage without equal sign", "pid=abc\n", "pid=0\n", "pid=-5\n", b"\xff\xfe\x00pid=1\n"],
    ids=["no-mark-file", "empty", "not-kv", "pid-not-int", "pid-zero", "pid-negative", "non-utf8-bytes"],
)
def test_take_over_treats_missing_or_unreadable_mark_as_dead(tmp_path, monkeypatch, mark_text):
    """标记缺失或内容读不懂也算属主已死: 照常接管, 不因此拒绝(含非 UTF-8 字节: 读得动但读不懂)。"""
    base = _fake_base(tmp_path, monkeypatch)
    d = base / HASH8
    d.mkdir()
    (d / "old.txt").write_text("x", encoding="ascii")
    if isinstance(mark_text, bytes):
        (d / tb.OWNER_MARK).write_bytes(mark_text)
    elif mark_text is not None:
        (d / tb.OWNER_MARK).write_text(mark_text, encoding="utf-8")
    _only_these_alive(monkeypatch, os.getpid())

    root = tb._take_over_dir(base, HASH8)

    assert root == d
    assert sorted(p.name for p in root.iterdir()) == [tb.OWNER_MARK]
    assert tb._read_mark(d)["pid"] == str(os.getpid())
    assert _base_names(base) == [HASH8]


def test_live_mark_with_stray_line_still_means_alive(tmp_path, monkeypatch):
    """活属主标记旁边夹一行没有等号的杂文: 杂文行被滤掉, 属主照样判活, rc=3 目录内容不动。

    把杂文行当成整份标记解析失败 = 活属主被判成已死、目录被改名搬走, 是多删方向。
    """
    base = _fake_base(tmp_path, monkeypatch)
    d = base / HASH8
    d.mkdir()
    (d / "keep.txt").write_text("k", encoding="ascii")
    live = tb._owner_mark_text(tb._proc_create_time(os.getpid()))
    (d / tb.OWNER_MARK).write_text(f"not a kv line\n{live}another stray line", encoding="utf-8")
    _fresh(monkeypatch)

    assert tb._owner_alive(tb._read_mark(d)) is True, "杂文行不影响判活"
    with pytest.raises(SystemExit) as caught:
        tb._acquire_instance_root(argv=[])

    assert caught.value.code == tb.RC_TEST_LOCKED
    assert sorted(p.name for p in d.iterdir()) == ["keep.txt", tb.OWNER_MARK], "目录内容一个不动"
    assert _base_names(base) == [HASH8], "不新建暂存"


def test_take_over_mark_unreadable_means_alive(tmp_path, monkeypatch, capsys):
    """标记文件在、但读不动(拒绝访问): 按属主活着处理 —— rc=3、打印「标记读不动」与排障提示, 不改名不清空。

    D24 拿不准不多删: 文件里其实躺着一个死属主, 但读不到就不许据此判死。写重型锁遇读不动的标记同样不抢不删。
    """
    base = _fake_base(tmp_path, monkeypatch)
    d = base / HASH8
    d.mkdir()
    (d / "old.txt").write_text("x", encoding="ascii")
    (d / tb.OWNER_MARK).write_text(_dead_mark(), encoding="utf-8")
    _only_these_alive(monkeypatch, os.getpid())
    real_read_text = Path.read_text

    def denied_owner_read(self, *args, **kwargs):
        if self.name == tb.OWNER_MARK:
            raise PermissionError(13, "access denied")
        return real_read_text(self, *args, **kwargs)

    monkeypatch.setattr(Path, "read_text", denied_owner_read)
    _fresh(monkeypatch)

    with pytest.raises(SystemExit) as caught:
        tb._acquire_instance_root(argv=[])

    assert caught.value.code == tb.RC_TEST_LOCKED
    err = capsys.readouterr().err
    assert "测试实例目录被占" in err and "标记读不动" in err and tb.AQ_TMP_DIR_OPTION in err, err
    assert "等属主结束" not in err and "查不动" in err, "读不动属于查不动, 不是确认活着"
    assert sorted(p.name for p in d.iterdir()) == ["old.txt", tb.OWNER_MARK], "目录一个字节不动"
    assert _base_names(base) == [HASH8], "不改名、不新建暂存"
    assert "TMPDIR" not in os.environ and tb._INSTANCE_ROOT is None

    # 写重型锁: 属主标记读不动 -> 不判僵尸、不抢、不删
    lock_dir = tmp_path / "auto-qb-locks" / HASH8
    lock_dir.mkdir(parents=True)
    (lock_dir / tb.OWNER_MARK).write_text(_dead_mark(), encoding="utf-8")
    monkeypatch.setattr(tb, "_lock_dir", lambda: lock_dir)
    monkeypatch.setenv("AQ_TEST_LOCK", "force")

    assert tb._lock_zombie(lock_dir, tb._read_mark(lock_dir)) is False, "读不动不是僵尸"
    prev_held = tb._LOCK_HELD
    with pytest.raises(SystemExit) as lock_caught:
        tb.acquire_test_lock(argv=[])

    assert lock_caught.value.code == tb.RC_TEST_LOCKED
    lock_err = capsys.readouterr().err
    assert "写重型测试锁被占" in lock_err and "持锁者" in lock_err and "标记读不动" in lock_err, lock_err
    assert lock_dir.is_dir() and (lock_dir / tb.OWNER_MARK).exists(), "读不动标记的锁不抢也不删"
    assert tb._LOCK_HELD is prev_held, "没抢到锁就不许改动已持有的登记(原本没持锁仍是 None; 串行跑目录形参时保持原锁)"


def test_staging_mark_unreadable_is_not_used_as_room(tmp_path, monkeypatch, capsys):
    """同号暂存的 owner 标记读不动(拒绝访问): 不把它当成死属主遗留下来腾地方、更不清它; 按被占拒绝 rc=3,
    stderr 带「标记读不动」; staging 与 d 都原样不动。"""
    base = _fake_base(tmp_path, monkeypatch)
    d = base / HASH8
    d.mkdir()
    (d / "old.txt").write_text("x", encoding="ascii")
    (d / tb.OWNER_MARK).write_text(_dead_mark(), encoding="utf-8")
    staging = base / tb._staging_name(HASH8, os.getpid())
    staging.mkdir()
    (staging / "peer.txt").write_text("p", encoding="ascii")
    (staging / tb.OWNER_MARK).write_text("pid=4242\n", encoding="utf-8")
    real_read = tb._read_mark

    def read_none_for_staging(path):
        if path == staging:
            return None  # owner 标记读不动
        return real_read(path)

    monkeypatch.setattr(tb, "_read_mark", read_none_for_staging)
    _only_these_alive(monkeypatch, os.getpid(), 4242)

    with pytest.raises(SystemExit) as caught:
        tb._take_over_dir(base, HASH8)

    assert caught.value.code == tb.RC_TEST_LOCKED
    err = capsys.readouterr().err
    assert "标记读不动" in err and str(staging) in err, err
    assert sorted(p.name for p in staging.iterdir()) == sorted(["peer.txt", tb.OWNER_MARK]), "读不动的暂存一个不动"
    assert sorted(p.name for p in d.iterdir()) == sorted(["old.txt", tb.OWNER_MARK]), "d 也没动"
    assert _base_names(base) == sorted([HASH8, staging.name])


def test_sweep_keeps_leftover_with_unreadable_mark(tmp_path, monkeypatch):
    """残骸名字里的 pid 已死, 但 owner 标记读不动: 拿不准按活处理, 不删; 清扫返回空清单且目录保留。"""
    base = _fake_base(tmp_path, monkeypatch)
    leftover = base / tb._staging_name(HASH8, 777)
    leftover.mkdir()
    (leftover / "junk").write_text("j", encoding="ascii")
    (leftover / tb.OWNER_MARK).write_text(_dead_mark(), encoding="utf-8")
    real_read = tb._read_mark

    def read_none_for_leftover(path):
        if path == leftover:
            return None  # owner 标记读不动
        return real_read(path)

    monkeypatch.setattr(tb, "_read_mark", read_none_for_leftover)
    _only_these_alive(monkeypatch, os.getpid())

    assert tb._sweep_leftovers(base, HASH8, tb._now() + tb.CLEAR_TIME_LIMIT) == []

    assert leftover.is_dir() and (leftover / "junk").exists(), "标记读不动的残骸保留, 不清"
    assert [p.name for p in base.iterdir()] == [leftover.name]


def test_take_over_rename_denied_rejects_without_clearing_in_place(tmp_path, monkeypatch, capsys):
    """改名暂存一直被拒(占用 / 权限)-> 先小退避重试, 仍被拒才按被占拒绝 rc=3 并打印上一轮属主; 不降级成原地清空,
    原目录与旧标记原样不动。"""
    base = _fake_base(tmp_path, monkeypatch)
    d = base / HASH8
    for i in range(3):
        (d / f"d{i}").mkdir(parents=True)
        (d / f"d{i}" / "f.txt").write_text("x", encoding="ascii")
    (d / tb.OWNER_MARK).write_text(_dead_mark(), encoding="utf-8")
    before = sorted(str(p.relative_to(base)) for p in base.rglob("*"))
    real_rename = os.rename
    attempts: list[str] = []

    def deny_staging(src, dst, *args, **kwargs):
        if os.fspath(src) == str(d):
            attempts.append(os.fspath(dst))
            raise PermissionError(13, "in use")
        return real_rename(src, dst, *args, **kwargs)

    monkeypatch.setattr(os, "rename", deny_staging)
    _only_these_alive(monkeypatch, os.getpid())
    sleeps = _no_sleep(monkeypatch)
    _fresh(monkeypatch)

    with pytest.raises(SystemExit) as caught:
        tb._acquire_instance_root(argv=[])

    assert caught.value.code == tb.RC_TEST_LOCKED
    assert len(attempts) == tb.CLAIM_RETRIES + 1, "被拒不立刻拒绝: 先小退避重试 CLAIM_RETRIES 次"
    assert sleeps == [tb.CLAIM_RETRY_DELAY] * tb.CLAIM_RETRIES and sum(sleeps) <= 2.0 + 1e-9, "退避合计不超过 2 秒量级"
    err = capsys.readouterr().err
    assert "改名暂存失败" in err and str(d) in err and tb.AQ_TMP_DIR_OPTION in err
    assert f"已小退避重试 {tb.CLAIM_RETRIES} 次" in err and "in use" in err, "说明重试过、最后一次的错是什么"
    assert f"pid={DEAD_PID}" in err, "改名被拒同样打印属主(上一轮的), 排障时知道是谁留下的"
    after = sorted(str(p.relative_to(base)) for p in base.rglob("*") if p.name != tb._takeover_lock_name(HASH8))
    assert after == before, "不降级成原地清空: 内容一个不少(只多了 0 字节的接管锁文件)"
    assert (base / tb._takeover_lock_name(HASH8)).is_file() and (base / tb._takeover_lock_name(HASH8)
                                                                ).stat().st_size == 0, "接管锁文件还在, 0 字节"
    assert (d / tb.OWNER_MARK).read_text(encoding="utf-8") == _dead_mark(), "属主标记没被覆盖"
    assert "TMPDIR" not in os.environ and tb._INSTANCE_ROOT is None
    _assert_lock_released(base)  # 临界区内抛 SystemExit 后锁已释放


def test_take_over_rename_denied_transient_then_succeeds(tmp_path, monkeypatch, capsys):
    """改名抢占被瞬时占用挡住(杀软 / 索引器 / 上一轮 worker 收尾): 小退避重试后成功, 照常接管, 不拒绝。

    旧实现这一下抛 PermissionError 就立刻 rc=3「改名暂存失败」, 背靠背连跑会撞上瞬时占用而假红。
    """
    base = _fake_base(tmp_path, monkeypatch)
    d = base / HASH8
    d.mkdir()
    (d / "old.txt").write_text("x", encoding="ascii")
    (d / tb.OWNER_MARK).write_text(_dead_mark(), encoding="utf-8")
    _only_these_alive(monkeypatch, os.getpid())
    real_rename = os.rename
    state = {"denied": 2}

    def flaky_rename(src, dst, *args, **kwargs):
        if os.fspath(src) == str(d) and state["denied"] > 0:
            state["denied"] -= 1
            raise PermissionError(32, "sharing violation")
        return real_rename(src, dst, *args, **kwargs)

    monkeypatch.setattr(os, "rename", flaky_rename)
    sleeps = _no_sleep(monkeypatch)
    _fresh(monkeypatch)

    root = tb._acquire_instance_root(argv=[])

    assert root == d and tb._read_mark(d)["pid"] == str(os.getpid()), "第三次改名成功, 照常接管"
    assert sleeps == [tb.CLAIM_RETRY_DELAY] * 2, "被挡两次就退避两次, 成功之后不再等"
    assert sorted(p.name for p in root.iterdir()) == [tb.OWNER_MARK], "旧内容随暂存被清"
    assert _base_names(base) == [HASH8]
    err = capsys.readouterr().err
    assert "[FATAL]" not in err, f"瞬时占用不该升级成拒绝:\n{err}"


def _peer_publishes_live_dir(real_rename, base, d, live_mark, tag):
    """模拟并发接管者整体换防: 把 d 现在的目录改名带走, 再让一个带活属主标记的新目录就位。"""
    real_rename(d, base / tb._staging_name(HASH8, tag))
    fresh = base / tb._pending_name(HASH8, tag)
    fresh.mkdir()
    (fresh / tb.OWNER_MARK).write_text(live_mark, encoding="utf-8")
    (fresh / "live.txt").write_text("live", encoding="ascii")
    real_rename(fresh, d)


def test_restore_failure_rejects_without_clearing_staging(tmp_path, monkeypatch, capsys):
    """复核发现搬走的是活目录、原样还回又失败(d 已被别人再占): 按被占拒绝 rc=3 并说明现场; 不清暂存、不再重试。

    旧实现只打一行 [WARN] 就回到接管循环: 下一轮会经「同号残骸先腾地方」把暂存名下那份活目录清掉, 本进程一退出
    它还会被下一轮当成残骸删 —— 都是「只会多拒绝不会多删」的反例。残骸清扫这里一并钉住: 名字里的 pid 已死, 但里面
    住着活属主的暂存不删。
    """
    base = _fake_base(tmp_path, monkeypatch)
    d = base / HASH8
    d.mkdir()
    (d / "old.txt").write_text("x", encoding="ascii")
    (d / tb.OWNER_MARK).write_text(_dead_mark(), encoding="utf-8")
    live_mark = tb._owner_mark_text(tb._proc_create_time(os.getpid()))
    real_read = tb._read_mark
    real_rename = os.rename
    staging = base / tb._staging_name(HASH8, os.getpid())
    state = {"swapped": False}

    def read_then_peer_publishes(dir_path):
        info = real_read(dir_path)  # 读到的仍是死属主: 判据从这一刻开始会过期
        if dir_path == d and not state["swapped"]:
            state["swapped"] = True
            _peer_publishes_live_dir(real_rename, base, d, live_mark, 777)
        return info

    def rename_then_d_reoccupied(src, dst, *args, **kwargs):
        if os.fspath(src) == str(staging) and os.fspath(dst) == str(d):
            raise PermissionError(13, "in use")  # 还回去: d 已被第三方占住, 失败
        res = real_rename(src, dst, *args, **kwargs)
        if os.fspath(src) == str(d) and os.fspath(dst) == str(staging):
            d.mkdir()  # 第三方在 d 又就位了一个目录
            (d / "third.txt").write_text("t", encoding="ascii")
        return res

    monkeypatch.setattr(tb, "_read_mark", read_then_peer_publishes)
    monkeypatch.setattr(os, "rename", rename_then_d_reoccupied)
    _only_these_alive(monkeypatch, os.getpid())
    _fresh(monkeypatch)

    with pytest.raises(SystemExit) as caught:
        tb._acquire_instance_root(argv=[])

    assert caught.value.code == tb.RC_TEST_LOCKED
    err = capsys.readouterr().err
    assert "原样还回又失败" in err and str(staging) in err and f"pid={os.getpid()}" in err, "说明现场: 谁的目录留在哪"
    assert "没有删任何东西" in err and tb.AQ_TMP_DIR_OPTION in err
    assert sorted(p.name for p in staging.iterdir()) == ["live.txt", tb.OWNER_MARK], "那份活目录原样留在暂存, 没被清"
    assert sorted(p.name for p in d.iterdir()) == ["third.txt"], "d 上是第三方的目录, 没被本进程占"
    assert (base / tb._staging_name(HASH8, 777) / "old.txt").exists(), "对方搬走的死目录不归本进程清"
    assert "TMPDIR" not in os.environ and tb._INSTANCE_ROOT is None
    _assert_lock_released(base)  # 临界区内抛 SystemExit(_reject_restore_failed) 后锁已释放

    # 残骸清扫: 名字里的 pid 已死, 也要看里面住的是谁 —— 别的活属主的不删, 死属主的照常回收
    peer_mark = "pid=4242\ncreate_time=\nrepo=peer\nstarted=2026-12-20 00:00:00\n"
    _only_these_alive(monkeypatch, os.getpid(), 4242)
    live_inside = base / tb._staging_name(HASH8, 555)
    live_inside.mkdir()
    (live_inside / "peer").write_text("p", encoding="ascii")
    (live_inside / tb.OWNER_MARK).write_text(peer_mark, encoding="utf-8")
    dead_inside = base / tb._staging_name(HASH8, 556)
    dead_inside.mkdir()
    (dead_inside / "junk").write_text("j", encoding="ascii")
    (dead_inside / tb.OWNER_MARK).write_text(_dead_mark(), encoding="utf-8")
    monkeypatch.setattr(tb, "_read_mark", real_read)

    assert tb._sweep_leftovers(base, HASH8, tb._now() + tb.CLEAR_TIME_LIMIT) == []

    assert live_inside.is_dir() and (live_inside / "peer").exists(), "名字里的 pid 已死但里面住着活属主: 不删"
    assert not dead_inside.exists(), "里面是死属主的残骸: 照常回收"
    assert staging.is_dir(), "本进程自己的暂存(pid 活着)不归清扫管"


def test_claimed_flag_reset_each_round_so_finally_never_clears_live_staging(tmp_path, monkeypatch, capsys):
    """F31: 第一轮抢到死目录暂存(claimed=True)但就位失败, 第二轮暂存里是活目录、复核还回失败而拒绝:
    finally 不许沿用上一轮的 claimed 把那份活目录清掉。"""
    base = _fake_base(tmp_path, monkeypatch)
    d = base / HASH8
    d.mkdir()
    (d / "old.txt").write_text("x", encoding="ascii")
    (d / tb.OWNER_MARK).write_text(_dead_mark(), encoding="utf-8")
    staging = base / tb._staging_name(HASH8, os.getpid())
    live_mark = tb._owner_mark_text(tb._proc_create_time(os.getpid()))
    state = {"publish_calls": 0, "claim_calls": 0}
    real_claim = tb._claim_dead_dir

    def publish_fails_first(base_dir, dir_name, deadline):
        state["publish_calls"] += 1
        if state["publish_calls"] == 1:
            # 就位失败后 d 又被一个死属主目录占着, 让第二轮再进 _claim_dead_dir
            d.mkdir()
            (d / tb.OWNER_MARK).write_text(_dead_mark(), encoding="utf-8")
            raise FileExistsError(17, "busy")
        return tb._publish_dir(base_dir, dir_name, deadline)

    def claim_then_restore_failed(d_path, staging_path, deadline, info):
        state["claim_calls"] += 1
        if state["claim_calls"] == 1:
            return real_claim(d_path, staging_path, deadline, info)
        # 第二轮: 复核发现搬走的是活目录, 还回失败 -> 真实实现直接拒绝退出
        if staging_path.exists():
            shutil.rmtree(staging_path)
        staging_path.mkdir()
        (staging_path / "live.txt").write_text("live", encoding="ascii")
        (staging_path / tb.OWNER_MARK).write_text(live_mark, encoding="utf-8")
        tb._reject_restore_failed(d_path, staging_path, tb._read_mark(staging_path))
        return False

    monkeypatch.setattr(tb, "_publish_dir", publish_fails_first)
    monkeypatch.setattr(tb, "_claim_dead_dir", claim_then_restore_failed)
    _only_these_alive(monkeypatch, os.getpid())
    _no_sleep(monkeypatch)

    with pytest.raises(SystemExit) as caught:
        tb._take_over_dir(base, HASH8)

    assert caught.value.code == tb.RC_TEST_LOCKED
    assert state["claim_calls"] == 2 and state["publish_calls"] == 1
    assert (staging / "live.txt").exists() and (staging / tb.OWNER_MARK).exists(), "finally 不许清掉这份活目录"
    assert sorted(p.name for p in staging.iterdir()) == sorted(["live.txt", tb.OWNER_MARK])
    _assert_lock_released(base)  # 临界区内抛 SystemExit 后锁已释放


def test_staging_holding_live_other_dir_is_not_used_as_room(tmp_path, monkeypatch, capsys):
    """同号暂存名下留着一个别的活进程的目录(上一轮接管没还回去的): 不拿它腾地方、不清它, 按被占拒绝 rc=3。"""
    base = _fake_base(tmp_path, monkeypatch)
    d = base / HASH8
    d.mkdir()
    (d / tb.OWNER_MARK).write_text(_dead_mark(), encoding="utf-8")
    staging = base / tb._staging_name(HASH8, os.getpid())
    staging.mkdir()
    (staging / "peer.txt").write_text("p", encoding="ascii")
    (staging /
     tb.OWNER_MARK).write_text("pid=4242\ncreate_time=\nrepo=peer\nstarted=2026-12-20 00:00:00\n", encoding="utf-8")
    _only_these_alive(monkeypatch, os.getpid(), 4242)

    with pytest.raises(SystemExit) as caught:
        tb._take_over_dir(base, HASH8)

    assert caught.value.code == tb.RC_TEST_LOCKED
    err = capsys.readouterr().err
    assert "不清它" in err and str(staging) in err and "pid=4242" in err, err
    assert sorted(p.name for p in staging.iterdir()) == sorted(["peer.txt", tb.OWNER_MARK]), "暂存名下的活目录一个不动"
    assert (d / tb.OWNER_MARK).read_text(encoding="utf-8") == _dead_mark(), "d 也没动(没改名成功, 更没清空)"
    assert _base_names(base) == sorted([HASH8, staging.name])


def test_stale_dead_verdict_restores_live_dir_instead_of_stealing(tmp_path, monkeypatch, capsys):
    """读到「属主已死」之后、改名之前, 目录已被并发接管者换成它的活目录: 改名这一下搬走的是活人的目录。

    认出来 -> 原样还回去, 回头重读到活属主而拒绝; 不删、不占。「对方」的属主用本进程充当: 真活着。
    """
    base = _fake_base(tmp_path, monkeypatch)
    d = base / HASH8
    d.mkdir()
    (d / "old.txt").write_text("x", encoding="ascii")
    (d / tb.OWNER_MARK).write_text(_dead_mark(), encoding="utf-8")
    live_mark = tb._owner_mark_text(tb._proc_create_time(os.getpid()))
    real_read = tb._read_mark
    state = {"swapped": False}

    def read_then_peer_publishes(dir_path):
        info = real_read(dir_path)  # 读到的仍是死属主: 判据从这一刻开始会过期
        if dir_path == d and not state["swapped"]:
            state["swapped"] = True
            os.rename(d, base / tb._staging_name(HASH8, 777))  # 对方: 把死目录改名带走
            fresh = base / tb._pending_name(HASH8, 777)
            fresh.mkdir()
            (fresh / tb.OWNER_MARK).write_text(live_mark, encoding="utf-8")
            (fresh / "live.txt").write_text("live", encoding="ascii")
            os.rename(fresh, d)  # 对方: 新目录就位
        return info

    monkeypatch.setattr(tb, "_read_mark", read_then_peer_publishes)
    _fresh(monkeypatch)

    with pytest.raises(SystemExit) as caught:
        tb._acquire_instance_root(argv=[])

    assert caught.value.code == tb.RC_TEST_LOCKED
    err = capsys.readouterr().err
    assert "测试实例目录被占" in err and f"pid={os.getpid()}" in err, "回头重读, 读到的是对方的活标记"
    assert sorted(p.name for p in d.iterdir()) == ["live.txt", tb.OWNER_MARK], "活人的目录原样还回去, 一个字节不少"
    assert not (base / tb._staging_name(HASH8, os.getpid())).exists(), "不把活目录留在自己的暂存名下"
    assert (base / tb._staging_name(HASH8, 777) / "old.txt").exists(), "对方搬走的死目录不归本进程清"
    assert "TMPDIR" not in os.environ and tb._INSTANCE_ROOT is None
    _assert_lock_released(base)  # 临界区内抛 SystemExit 后锁已释放


# 并发接管的子进程(G2): 四个接管者在「就位」这一步举旗等父进程放行 —— 持锁的那一个进到临界区里,
# 其余三个卡在等锁上; 父进程看到恰好一面旗就放行, 于是「临界区内同时只有一个人」可被确定性地观察到。
# 胜者留驻到其余三个都退出(*.done 四个)才退: 属主活着, 输的一方才读得到它的活标记。
_RACER_CODE = r"""
import os, sys, time
from pathlib import Path
unit_dir, base, name, flags_dir = sys.argv[1:5]
sys.path.insert(0, unit_dir)
import _tmp_bootstrap as tb
flags = Path(flags_dir)
pid = str(os.getpid())
real_publish = tb._publish_dir


def publish_with_flag(base_dir, dir_name, deadline):
    (flags / (pid + ".in-crit")).write_text("x", encoding="ascii")
    deadline_t = time.time() + 30
    while not (flags / "go").exists() and time.time() < deadline_t:
        time.sleep(0.01)
    return real_publish(base_dir, dir_name, deadline)


tb._publish_dir = publish_with_flag
code = 0
try:
    tb._take_over_dir(Path(base), name)
except SystemExit as exc:
    code = exc.code or 0
(flags / (pid + ".done")).write_text("x", encoding="ascii")
print("AQB_RACER %d %d" % (os.getpid(), code), flush=True)
if code == 0:
    deadline_t = time.time() + 30
    while len(list(flags.glob("*.done"))) < 4 and time.time() < deadline_t:
        time.sleep(0.01)
"""


@pytest.mark.parametrize("stage", ["dead-owner", "absent-dir"])
def test_atomic_takeover_lock_four_racers_exactly_one_wins(tmp_path, monkeypatch, sidefx_recorder, stage):
    """内核级接管锁: 四个并发接管者同时冲, 临界区内同时只有一个人, 恰好一个赢、三个 rc=3。

    赢家就位后放锁; 输家拿到锁重读到的是赢家的活标记 -> rc=3 打印赢家属主。已就位的活目录永不被搬走:
    赛后目录属主仍是赢家, 赢家放进去的文件原样还在; 不留暂存与暂名; 锁文件还在且 0 字节。
    """
    base = _fake_base(tmp_path, monkeypatch)
    if stage == "dead-owner":
        d = base / HASH8
        d.mkdir()
        (d / "old.txt").write_text("x", encoding="ascii")
        (d / tb.OWNER_MARK).write_text(_dead_mark(), encoding="utf-8")
    flags = tmp_path / "flags"
    flags.mkdir()
    cmd = [sys.executable, "-c", _RACER_CODE, str(UNIT_DIR), str(base), HASH8, str(flags)]
    env = {**os.environ, "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8"}
    procs = [
        subprocess.Popen(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
            env=env,
        ) for _ in range(4)
    ]
    try:
        assert wait_until(lambda: len(list(flags.glob("*.in-crit"))) >= 1, timeout=30.0, interval=0.02), \
            "持锁者没进就位步骤(旗子没出现)"
        assert len(list(flags.glob("*.in-crit"))) == 1, "持锁者进了就位步骤, 其余三个必须卡在等锁上(临界区内只有一人)"
        threading.Event().wait(0.3)  # 真窗观察: 0.3 秒内临界区仍只该有持锁者一人(合法等待, 非轮询)
        assert len(list(flags.glob("*.in-crit"))) == 1, "0.3 秒过去临界区内仍只有持锁者一人"
        (flags / "go").write_text("x", encoding="ascii")
        outs = [p.communicate(timeout=90) for p in procs]
    finally:
        sidefx_recorder.records[:] = [
            r for r in sidefx_recorder.records
            if not (r[0] == "POPEN" and isinstance(r[1], (list, tuple)) and list(r[1]) == cmd)
        ]
        for p in procs:
            if p.poll() is None:
                try:
                    p.communicate(timeout=60)
                except subprocess.TimeoutExpired:
                    pass
    results = []
    for proc, (out, err) in zip(procs, outs):
        m = re.search(r"^AQB_RACER (\d+) (\d+)$", out, re.MULTILINE)
        assert m is not None, f"子进程没报结果(rc={proc.returncode}):\n{out}\n{err}"
        results.append((int(m.group(1)), int(m.group(2)), err))
    codes = sorted(code for _pid, code, _err in results)
    assert codes == [0, tb.RC_TEST_LOCKED, tb.RC_TEST_LOCKED, tb.RC_TEST_LOCKED], f"四个接管者必须一胜三拒: {results}"
    winner = next(pid for pid, code, _err in results if code == 0)
    for _pid, code, err in results:
        if code == tb.RC_TEST_LOCKED:
            assert f"pid={winner}" in err and "测试实例目录被占" in err, "输家读到的是赢家的活标记"
    assert tb._read_mark(base / HASH8)["pid"] == str(winner), "目录属主仍是赢家(活目录没被搬走)"
    assert sorted(p.name for p in (base / HASH8).iterdir()) == [tb.OWNER_MARK], "赢家目录原样, 上一轮文件随暂存被清"
    assert _base_names(base) == [HASH8], "暂存与暂名都不留"
    lock = base / tb._takeover_lock_name(HASH8)
    assert lock.is_file() and lock.stat().st_size == 0, "锁文件还在且 0 字节"


# G1: 锁由真子进程持有, 父进程抢不到; 子进程不解锁直接 os._exit / 显式释放后, 锁都由内核释放。
_LOCK_HOLDER_CODE = r"""
import os, sys, time
from pathlib import Path
unit_dir, base, name, flags_dir, mode = sys.argv[1:6]
sys.path.insert(0, unit_dir)
import _tmp_bootstrap as tb
flags = Path(flags_dir)
pid = str(os.getpid())
fd, backend, path = tb._acquire_takeover_lock(Path(base), name)
(flags / (pid + ".locked")).write_text("x", encoding="ascii")
deadline_t = time.time() + 30
while not (flags / "release").exists() and time.time() < deadline_t:
    time.sleep(0.01)
if mode == "exit-without-unlock":
    os._exit(0)
tb._release_takeover_lock(fd, backend)
os._exit(0)
"""


@pytest.mark.parametrize("mode", ["exit-without-unlock", "explicit-release"])
def test_takeover_lock_exclusive_and_released_on_process_exit(tmp_path, monkeypatch, sidefx_recorder, mode):
    """G1: 锁是真互斥 —— 子进程持有期间父进程非阻塞抢锁必须失败(Windows 上连删锁文件都被内核拒绝);
    子进程退出(不解锁的 os._exit 或显式释放)后锁立刻可再抢。"""
    base = _fake_base(tmp_path, monkeypatch)
    flags = tmp_path / "flags"
    flags.mkdir()
    cmd = [sys.executable, "-c", _LOCK_HOLDER_CODE, str(UNIT_DIR), str(base), HASH8, str(flags), mode]
    env = {**os.environ, "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8"}
    proc = subprocess.Popen(
        cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding="utf-8", errors="replace", env=env
    )
    lock = base / tb._takeover_lock_name(HASH8)
    try:
        assert wait_until(lambda: bool(list(flags.glob("*.locked"))), timeout=30.0, interval=0.02), \
            f"子进程没拿到锁: {proc.poll()}"
        assert lock.is_file() and lock.stat().st_size == 0, "锁文件 0 字节"
        fd = os.open(lock, os.O_RDWR | getattr(os, "O_BINARY", 0))
        try:
            assert tb._try_lock_fd(fd, tb._lock_backend()) is False, "锁被持有, 父进程非阻塞抢锁必须失败"
        finally:
            os.close(fd)
        if os.name == "nt":
            with pytest.raises(OSError):
                os.unlink(lock)  # 持有期间删不掉: 内核强制
        (flags / "release").write_text("x", encoding="ascii")
        proc.communicate(timeout=60)
        assert proc.returncode == 0, f"子进程未正常退出: rc={proc.returncode}"
        fd2, backend, _ = tb._acquire_takeover_lock(base, HASH8)
        tb._release_takeover_lock(fd2, backend)
    finally:
        sidefx_recorder.records[:] = [
            r for r in sidefx_recorder.records
            if not (r[0] == "POPEN" and isinstance(r[1], (list, tuple)) and list(r[1]) == cmd)
        ]
        if proc.poll() is None:
            try:
                proc.communicate(timeout=60)
            except subprocess.TimeoutExpired:
                pass


# G3: 持有者在接管序列的任一点崩溃(os._exit), 锁随进程退出被内核释放; 下一个会话能就位并回收死 pid 残骸。
_CRASHER_CODE = r"""
import os, sys
from pathlib import Path
unit_dir, base, name, crash_at = sys.argv[1:5]
sys.path.insert(0, unit_dir)
import _tmp_bootstrap as tb
base_path = Path(base)
pid = os.getpid()
real_publish = tb._publish_dir
real_clear = tb._clear_tree


def publish_crash(base_dir, dir_name, deadline):
    pending = base_dir / tb._pending_name(dir_name, pid)
    if crash_at == "K2":
        pending.mkdir()
        os._exit(9)
    pending.mkdir()
    (pending / tb.OWNER_MARK).write_text(tb._owner_mark_text(None), encoding="utf-8")
    os._exit(9)


if crash_at == "K1":
    tb._publish_dir = lambda base_dir, dir_name, deadline: os._exit(9)
elif crash_at in ("K2", "K3"):
    tb._publish_dir = publish_crash
elif crash_at == "K4":
    tb._release_takeover_lock = lambda fd, backend: os._exit(9)
elif crash_at == "K5":
    def clear_crash(path, deadline):
        if os.path.basename(os.fspath(path)).startswith(name + tb._STAGING_SEP):
            os._exit(9)
        return real_clear(path, deadline)
    tb._clear_tree = clear_crash
tb._take_over_dir(base_path, name)
os._exit(0)
"""


@pytest.mark.parametrize("crash_at", ["K1", "K2", "K3", "K4", "K5"])
def test_takeover_recovers_after_holder_crash_at_every_stage(tmp_path, monkeypatch, sidefx_recorder, crash_at):
    """G3: 持有者死在 K1(改名暂存后)/ K2(建了就位暂名)/ K3(暂名带标记)/ K4(就位后放锁前)/ K5(放锁后清暂存途中):
    锁已被内核释放, 下一个会话照常就位新目录并把死 pid 残骸全回收。"""
    base = _fake_base(tmp_path, monkeypatch)
    d = base / HASH8
    d.mkdir()
    (d / "old.txt").write_text("x", encoding="ascii")
    (d / tb.OWNER_MARK).write_text(_dead_mark(), encoding="utf-8")
    cmd = [sys.executable, "-c", _CRASHER_CODE, str(UNIT_DIR), str(base), HASH8, crash_at]
    env = {**os.environ, "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8"}
    proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60, env=env)
    sidefx_recorder.records[:] = [
        r for r in sidefx_recorder.records
        if not (r[0] == "POPEN" and isinstance(r[1], (list, tuple)) and list(r[1]) == cmd)
    ]
    assert proc.returncode == 9, f"子进程应在 {crash_at} 崩溃退出: rc={proc.returncode}\n{proc.stderr}"
    _only_these_alive(monkeypatch, os.getpid())
    _no_sleep(monkeypatch)

    root = tb._take_over_dir(base, HASH8)

    assert root == d and tb._read_mark(d)["pid"] == str(os.getpid()), "锁已随崩溃释放, 下一个会话照常就位"
    assert sorted(p.name for p in root.iterdir()) == [tb.OWNER_MARK], "会话目录是新的空目录"
    assert _base_names(base) == [HASH8], "死 pid 残骸(.old-* / .new-*)全被回收"
    lock = base / tb._takeover_lock_name(HASH8)
    assert lock.is_file() and lock.stat().st_size == 0, "锁文件还在且 0 字节"


def _fake_clock(monkeypatch) -> list[float]:
    """假钟 + 记录睡眠: _sleep 推进 _now 并记下秒数(等锁轮询不真睡)。"""
    clock = {"t": 0.0}
    sleeps: list[float] = []

    def sleep(seconds):
        sleeps.append(seconds)
        clock["t"] += seconds

    monkeypatch.setattr(tb, "_now", lambda: clock["t"])
    monkeypatch.setattr(tb, "_sleep", sleep)
    return sleeps


@pytest.mark.parametrize("dir_state", ["present", "absent"])
def test_lock_wait_timeout_rejects_with_rc3(tmp_path, monkeypatch, capsys, dir_state):
    """G4: 等锁到上限仍拿不到 -> rc=3「接管进行中」带锁文件路径与目录状态(目录在 / 目录不存在两种分支),
    盘上一个字节不动(只多 0 字节锁文件); 拒绝后 _INSTANCE_ROOT 仍为空。"""
    base = _fake_base(tmp_path, monkeypatch)
    d = base / HASH8
    if dir_state == "present":
        d.mkdir()
        (d / "old.txt").write_text("x", encoding="ascii")
        (d / tb.OWNER_MARK).write_text(_dead_mark(), encoding="utf-8")
    _only_these_alive(monkeypatch, os.getpid())
    _fresh(monkeypatch)
    sleeps = _fake_clock(monkeypatch)
    tries: list[int] = []
    monkeypatch.setattr(tb, "_try_lock_fd", lambda fd, backend: tries.append(1) or False)

    with pytest.raises(SystemExit) as caught:
        tb._take_over_dir(base, HASH8)

    assert caught.value.code == tb.RC_TEST_LOCKED
    err = capsys.readouterr().err
    lock = base / tb._takeover_lock_name(HASH8)
    assert "接管进行中" in err and str(lock) in err and str(d) in err, err
    if dir_state == "present":
        assert "目录在" in err and f"pid={DEAD_PID}" in err
        assert sorted(p.name for p in d.iterdir()) == ["old.txt", tb.OWNER_MARK], "没拿到锁: 原目录一个字节不动"
    else:
        assert "目录不存在" in err and "目录在" not in err
        assert not d.exists(), "没拿到锁: 实例目录不许出现"
    assert tb.AQ_TMP_DIR_OPTION in err
    assert len(tries) >= int(tb.LOCK_WAIT_LIMIT / tb.LOCK_POLL_INTERVAL), "按轮询间隔一直等到上限"
    assert sleeps and all(s == tb.LOCK_POLL_INTERVAL for s in sleeps) and sum(sleeps) >= tb.LOCK_WAIT_LIMIT
    assert lock.is_file() and lock.stat().st_size == 0
    assert tb._INSTANCE_ROOT is None, "超时拒绝后不许设置实例根"


def test_lock_wait_then_reread_live_owner_rejects(tmp_path, monkeypatch, capsys):
    """G4/F12: 等锁期间被占, 第三次(拿到锁)时 d 已被另一个会话换成活属主目录 -> 必须是在拿到锁之后重读,
    被拒文案打印的是活属主 pid(不是拿锁前缓存的死属主), 且只成功拿锁一次。"""
    base = _fake_base(tmp_path, monkeypatch)
    d = base / HASH8
    d.mkdir()
    (d / tb.OWNER_MARK).write_text(_dead_mark(), encoding="utf-8")  # 拿锁前读到的是死属主
    _fresh(monkeypatch)
    _fake_clock(monkeypatch)
    calls: list[int] = []
    live_mark = tb._owner_mark_text(tb._proc_create_time(os.getpid()))

    def busy_twice_then_peer_publishes(fd, backend):
        calls.append(1)
        if len(calls) <= 2:
            return False
        if len(calls) == 3:
            # 拿到锁的那一刻: 另一个会话已把 d 换成活属主目录(拿锁前读到的是死属主, 锁内必须重读)
            shutil.rmtree(d)
            d.mkdir()
            (d / tb.OWNER_MARK).write_text(live_mark, encoding="utf-8")
            (d / "live.txt").write_text("live", encoding="ascii")
        return True

    monkeypatch.setattr(tb, "_try_lock_fd", busy_twice_then_peer_publishes)

    with pytest.raises(SystemExit) as caught:
        tb._take_over_dir(base, HASH8)

    assert caught.value.code == tb.RC_TEST_LOCKED
    err = capsys.readouterr().err
    assert len(calls) == 3, "被占两次, 第三次拿到锁(只成功拿锁一次)"
    assert "测试实例目录被占" in err and f"pid={os.getpid()}" in err and "接管进行中" not in err
    assert "dead" not in err.lower() and f"pid={DEAD_PID}" not in err, "打印的是锁内重读到的活属主, 不是拿锁前的死属主"
    assert sorted(p.name for p in d.iterdir()) == ["live.txt", tb.OWNER_MARK], "活属主目录原样不动(没被改名搬走)"


def test_lock_file_unopenable_rejects_with_path(tmp_path, monkeypatch, capsys):
    """G4: 锁文件打不开(路径被同名目录占住)-> rc=3「锁文件打不开」带路径, 不无锁推进, 目录与占位都不动。"""
    base = _fake_base(tmp_path, monkeypatch)
    lock = base / tb._takeover_lock_name(HASH8)
    lock.mkdir()
    _fake_clock(monkeypatch)

    with pytest.raises(SystemExit) as caught:
        tb._take_over_dir(base, HASH8)

    assert caught.value.code == tb.RC_TEST_LOCKED
    err = capsys.readouterr().err
    assert "锁文件打不开" in err and str(lock) in err, err
    assert lock.is_dir(), "占着路径的目录不动"
    assert [p.name for p in base.iterdir()] == [lock.name], "没无锁推进: 实例目录都没建"


def test_lock_posix_flock_branch_nonblocking_and_release(tmp_path, monkeypatch):
    """G5: POSIX 分支(Windows 上用假 fcntl 接缝): 抢锁一律 flock(LOCK_EX|LOCK_NB), BlockingIOError 算被占;
    放锁调 flock(LOCK_UN); 被拒时也把 fd 关掉(不调 LOCK_UN, 关 fd 即释放)。"""
    base = _fake_base(tmp_path, monkeypatch)
    calls: list[tuple[int, int]] = []
    state = {"fail": 2}

    class _FakeFcntl:
        LOCK_EX = 2
        LOCK_NB = 4
        LOCK_UN = 8

        @staticmethod
        def flock(fd, op):
            calls.append((fd, op))
            if op == (_FakeFcntl.LOCK_EX | _FakeFcntl.LOCK_NB):
                if state["fail"] > 0:
                    state["fail"] -= 1
                    raise BlockingIOError(11, "locked")
                return None
            if op == _FakeFcntl.LOCK_UN:
                return None
            raise AssertionError(f"非阻塞之外的操作: {op}")

    monkeypatch.setitem(sys.modules, "fcntl", _FakeFcntl)
    monkeypatch.setattr(tb, "_lock_backend", lambda: "flock")
    _no_sleep(monkeypatch)
    d = base / HASH8
    d.mkdir()
    (d / tb.OWNER_MARK).write_text(_dead_mark(), encoding="utf-8")
    _only_these_alive(monkeypatch, os.getpid())

    root = tb._take_over_dir(base, HASH8)

    assert root == d and tb._read_mark(d)["pid"] == str(os.getpid())
    ops = [op for _fd, op in calls]
    assert ops.count(_FakeFcntl.LOCK_EX | _FakeFcntl.LOCK_NB) == 3, "抢锁一律 LOCK_EX|LOCK_NB(非阻塞), 被占重试"
    assert ops[-1] == _FakeFcntl.LOCK_UN and ops.count(_FakeFcntl.LOCK_UN) == 1, "放锁调 LOCK_UN 一次"
    assert all(
        op in (_FakeFcntl.LOCK_EX | _FakeFcntl.LOCK_NB, _FakeFcntl.LOCK_UN) for op in ops
    ), "每次调用都带 LOCK_NB 或 LOCK_UN"

    # 被拒时也释放: 锁一直被占 -> 等锁超时 rc=3, 不调 LOCK_UN, 但 fd 必须关掉
    calls.clear()
    state["fail"] = 100000
    _fake_clock(monkeypatch)
    closed: list[int] = []
    real_close = os.close
    monkeypatch.setattr(os, "close", lambda fd: (closed.append(fd), real_close(fd))[1])

    with pytest.raises(SystemExit) as caught:
        tb._take_over_dir(base, HASH8)

    assert caught.value.code == tb.RC_TEST_LOCKED
    assert [op for _fd, op in calls] == [_FakeFcntl.LOCK_EX | _FakeFcntl.LOCK_NB] * len(calls), "被拒路径也不调 LOCK_UN"
    assert closed, "被拒时 fd 必须关掉(不泄漏)"


def test_lock_posix_flock_oserror_other_than_busy_is_unopenable(tmp_path, monkeypatch, capsys):
    """F1/F9: POSIX 分支只把 BlockingIOError 判被占; 其余 OSError(如 EIO / EACCES)上抛, 由 _reject_lock_unopenable
    收口: rc=3「锁文件打不开」带锁路径, fd 已关, 没建实例目录。"""
    base = _fake_base(tmp_path, monkeypatch)
    lock = base / tb._takeover_lock_name(HASH8)

    class _FakeFcntl:
        LOCK_EX = 2
        LOCK_NB = 4
        LOCK_UN = 8

        @staticmethod
        def flock(fd, op):
            raise OSError(errno.EIO, "io error")

    monkeypatch.setitem(sys.modules, "fcntl", _FakeFcntl)
    monkeypatch.setattr(tb, "_lock_backend", lambda: "flock")
    _no_sleep(monkeypatch)
    closed: list[int] = []
    real_close = os.close
    monkeypatch.setattr(os, "close", lambda fd: (closed.append(fd), real_close(fd))[1])

    with pytest.raises(SystemExit) as caught:
        tb._take_over_dir(base, HASH8)

    assert caught.value.code == tb.RC_TEST_LOCKED
    err = capsys.readouterr().err
    assert "锁文件打不开" in err and str(lock) in err and "接管进行中" not in err, err
    assert closed, "抢锁抛非被占 OSError 时 fd 必须关掉(不泄漏)"
    assert _base_names(base) == [], "没建实例目录"


def test_lock_posix_flock_permission_error_is_unopenable_not_busy(tmp_path, monkeypatch, capsys):
    """F1: POSIX 上 flock 抛 PermissionError(真权限错误)不许当锁被占(否则白等满 LOCK_WAIT_LIMIT 报「接管进行中」):
    直接按「锁文件打不开」拒绝, 不等满上限。"""
    base = _fake_base(tmp_path, monkeypatch)
    lock = base / tb._takeover_lock_name(HASH8)
    sleeps = _fake_clock(monkeypatch)

    class _FakeFcntl:
        LOCK_EX = 2
        LOCK_NB = 4
        LOCK_UN = 8

        @staticmethod
        def flock(fd, op):
            raise PermissionError(errno.EACCES, "permission denied")

    monkeypatch.setitem(sys.modules, "fcntl", _FakeFcntl)
    monkeypatch.setattr(tb, "_lock_backend", lambda: "flock")

    with pytest.raises(SystemExit) as caught:
        tb._take_over_dir(base, HASH8)

    assert caught.value.code == tb.RC_TEST_LOCKED
    err = capsys.readouterr().err
    assert "锁文件打不开" in err and str(lock) in err and "接管进行中" not in err, err
    assert sleeps == [], "真权限错误不轮询等待: 立刻拒绝"
    assert _base_names(base) == [], "没建实例目录"


def test_lock_msvcrt_branch_fake_seam_calls_and_errno13_is_busy(tmp_path, monkeypatch):
    """F13/F17(nit): Windows msvcrt 分支假接缝: 每次锁定前 lseek(fd, 0, SEEK_SET) 归零; locking(LK_NBLCK, 1);
    errno 13 判被占; 放锁调 locking(LK_UNLCK, 1); 其他 OSError 上抛成「锁文件打不开」且 fd 已关。"""
    base = _fake_base(tmp_path, monkeypatch)
    calls: list[tuple] = []
    seeks: list[tuple] = []
    state = {"fail": 1}
    real_lseek = os.lseek

    def spy_lseek(fd, offset, whence):
        seeks.append((offset, whence))
        return real_lseek(fd, offset, whence)

    class _FakeMsvcrt:
        LK_NBLCK = 2
        LK_UNLCK = 0

        @staticmethod
        def locking(fd, mode, nbytes):
            calls.append((mode, nbytes))
            if mode == _FakeMsvcrt.LK_NBLCK and state["fail"] > 0:
                state["fail"] -= 1
                raise OSError(errno.EACCES, "locked")
            return None

    monkeypatch.setitem(sys.modules, "msvcrt", _FakeMsvcrt)
    monkeypatch.setattr(tb, "_lock_backend", lambda: "msvcrt")
    monkeypatch.setattr(os, "lseek", spy_lseek)
    _no_sleep(monkeypatch)
    d = base / HASH8
    d.mkdir()
    (d / tb.OWNER_MARK).write_text(_dead_mark(), encoding="utf-8")
    _only_these_alive(monkeypatch, os.getpid())

    root = tb._take_over_dir(base, HASH8)

    assert root == d and tb._read_mark(d)["pid"] == str(os.getpid())
    assert calls == [(_FakeMsvcrt.LK_NBLCK, 1), (_FakeMsvcrt.LK_NBLCK, 1), (_FakeMsvcrt.LK_UNLCK, 1)], \
        "抢锁两次 LK_NBLCK(字节数 1)后放锁一次 LK_UNLCK(字节数 1)"
    assert len(seeks) == len(calls) and all(s == (0, os.SEEK_SET) for s in seeks), \
        f"每次锁定前偏移归 0(lseek(fd, 0, SEEK_SET)): {seeks}"


def test_lock_msvcrt_branch_eio_is_unopenable(tmp_path, monkeypatch, capsys):
    """F17(nit): msvcrt 分支 locking 抛 errno 非 13/11 的 OSError(EIO) -> 上抛成「锁文件打不开」, fd 已关。"""
    base = _fake_base(tmp_path, monkeypatch)
    lock = base / tb._takeover_lock_name(HASH8)
    closed: list[int] = []
    real_close = os.close

    class _FakeMsvcrt:
        LK_NBLCK = 2
        LK_UNLCK = 0

        @staticmethod
        def locking(fd, mode, nbytes):
            raise OSError(errno.EIO, "io error")

    monkeypatch.setitem(sys.modules, "msvcrt", _FakeMsvcrt)
    monkeypatch.setattr(tb, "_lock_backend", lambda: "msvcrt")
    monkeypatch.setattr(os, "close", lambda fd: (closed.append(fd), real_close(fd))[1])
    _no_sleep(monkeypatch)

    with pytest.raises(SystemExit) as caught:
        tb._take_over_dir(base, HASH8)

    assert caught.value.code == tb.RC_TEST_LOCKED
    err = capsys.readouterr().err
    assert "锁文件打不开" in err and str(lock) in err and "接管进行中" not in err, err
    assert closed, "抢锁抛非被占 OSError 时 fd 必须关掉(不泄漏)"
    assert _base_names(base) == [], "没建实例目录"


def test_takeover_lock_name_never_collides_and_survives(tmp_path, monkeypatch):
    """G6: 锁文件名 `.<目录名>.lock` 与任何合法 --aq-tmp-dir 取值、残骸回收正则、固定目录名、旧名都不撞;
    一整轮接管加清扫之后它还在、0 字节、每个目录名只 1 个。"""
    base = _fake_base(tmp_path, monkeypatch)
    for name in (HASH8, f"{HASH8}.nested.single"):
        lock_name = tb._takeover_lock_name(name)
        assert lock_name == f".{name}.lock"
        with pytest.raises(SystemExit) as caught:
            tb._validate_dir_name(lock_name, HASH8)
        assert caught.value.code == tb.RC_BAD_TMP_DIR, "前导点: 排障参数校验直接拒绝锁文件名"
        (base / lock_name).write_bytes(b"")
        assert tb._sweep_leftovers(base, name, tb._now() + tb.CLEAR_TIME_LIMIT) == []
        assert (base / lock_name).is_file(), "回收不碰锁文件"
        (base / lock_name).unlink()

    d = base / HASH8
    d.mkdir()
    (d / tb.OWNER_MARK).write_text(_dead_mark(), encoding="utf-8")
    _only_these_alive(monkeypatch, os.getpid())
    _no_sleep(monkeypatch)

    root = tb._take_over_dir(base, HASH8)

    lock = base / tb._takeover_lock_name(HASH8)
    assert root == d and lock.is_file() and lock.stat().st_size == 0, "整轮之后锁文件还在, 0 字节"
    assert [p.name for p in base.iterdir() if "lock" in p.name] == [lock.name], "每目录名每 clone 只 1 个锁文件"
    assert _base_names(base) == [HASH8]


def test_critical_section_does_no_clearing(tmp_path, monkeypatch):
    """G7/F8: 临界区(拿锁到放锁之间)零清空: 同号残骸(.old-<me> / .new-<me>)预清空在拿锁之前, 自己抢到的暂存与
    死 pid 残骸都在放锁之后清。"""
    base = _fake_base(tmp_path, monkeypatch)
    d = base / HASH8
    d.mkdir()
    (d / "old.txt").write_text("x", encoding="ascii")
    (d / tb.OWNER_MARK).write_text(_dead_mark(), encoding="utf-8")
    leftover = base / tb._staging_name(HASH8, 777)
    leftover.mkdir()
    (leftover / "junk").write_text("j", encoding="ascii")
    me = os.getpid()
    own_staging = base / tb._staging_name(HASH8, me)  # 同号残骸: 必须在拿锁之前清掉
    own_staging.mkdir()
    (own_staging / "stale.txt").write_text("s", encoding="ascii")
    (own_staging / tb.OWNER_MARK).write_text(_dead_mark(me), encoding="utf-8")
    own_pending = base / tb._pending_name(HASH8, me)  # 同号就位暂名: 必须在拿锁之前清掉
    own_pending.mkdir()
    (own_pending / tb.OWNER_MARK).write_text(_dead_mark(me), encoding="utf-8")
    events: list[tuple[str, str]] = []
    real_acquire = tb._acquire_takeover_lock
    real_release = tb._release_takeover_lock
    real_clear = tb._clear_tree

    def acquire(base_path, name):
        res = real_acquire(base_path, name)
        events.append(("acquire", ""))
        return res

    def release(fd, backend):
        events.append(("release", ""))
        return real_release(fd, backend)

    def clear(path, deadline):
        events.append(("clear", os.path.basename(os.fspath(path))))
        return real_clear(path, deadline)

    monkeypatch.setattr(tb, "_acquire_takeover_lock", acquire)
    monkeypatch.setattr(tb, "_release_takeover_lock", release)
    monkeypatch.setattr(tb, "_clear_tree", clear)
    _only_these_alive(monkeypatch, me)
    _no_sleep(monkeypatch)

    root = tb._take_over_dir(base, HASH8)

    assert root == d
    inside = False
    for kind, arg in events:
        if kind == "acquire":
            inside = True
        elif kind == "release":
            inside = False
        else:
            assert not inside, f"临界区内不许清空: {events}"
    clears = [arg for kind, arg in events if kind == "clear"]
    assert leftover.name in clears and own_staging.name in clears, f"残骸与暂存都在锁外清: {events}"
    first_acquire = next(i for i, e in enumerate(events) if e[0] == "acquire")
    first_release = next(i for i, e in enumerate(events) if e[0] == "release")
    for name in (own_staging.name, own_pending.name):
        idx = next(i for i, e in enumerate(events) if e == ("clear", name))
        assert idx < first_acquire, f"同号残骸 {name} 的预清空必须在拿锁之前: {events}"
    leftover_idx = next(i for i, e in enumerate(events) if e == ("clear", leftover.name))
    assert leftover_idx > first_release, f"死 pid 残骸在放锁之后才清: {events}"
    assert not own_staging.exists() and not own_pending.exists(), "同号残骸已清"
    assert leftover.name in clears and not leftover.exists(), "死 pid 残骸在放锁之后被清"


def test_preclear_failure_is_retried_after_lock_and_reported(tmp_path, monkeypatch, capsys):
    """F2/F11: 同号残骸(staging)预清空失败(返回 False 并保留)时: 放锁后的统一出口再清一次, 仍清不掉则 [WARN] 点名,
    自举照常继续(d 不存在 -> 直接就位, 不被残骸挡路)。"""
    base = _fake_base(tmp_path, monkeypatch)
    me = os.getpid()
    own_staging = base / tb._staging_name(HASH8, me)
    own_staging.mkdir()
    (own_staging / "stuck.txt").write_text("s", encoding="ascii")
    (own_staging / tb.OWNER_MARK).write_text(_dead_mark(me), encoding="utf-8")
    real_clear = tb._clear_tree
    clear_calls: list[str] = []

    def clear_refusing_staging(path, deadline):
        if os.fspath(path) == str(own_staging):
            clear_calls.append(os.path.basename(os.fspath(path)))
            return False  # 清不掉: 目录原样保留
        return real_clear(path, deadline)

    monkeypatch.setattr(tb, "_clear_tree", clear_refusing_staging)
    _only_these_alive(monkeypatch, me)
    _no_sleep(monkeypatch)

    root = tb._take_over_dir(base, HASH8)

    assert root == base / HASH8 and tb._read_mark(root)["pid"] == str(me), "预清空失败不挡自举"
    assert len(clear_calls) >= 2, "预清空失败后在放锁后的统一出口再清一次(至少两回)"
    assert own_staging.is_dir(), "清不掉的残骸原样留着"
    err = capsys.readouterr().err
    warns = [line for line in err.splitlines() if "[WARN]" in line]
    assert len(warns) == 1 and own_staging.name in warns[0] and "有条目删不掉" in warns[0], f"[WARN] 要点名没清掉的残骸:\n{err}"


def test_preclear_failure_warned_before_systemexit_rejection(tmp_path, monkeypatch, capsys):
    """F2/F19: 同号残骸预清空失败 + 同轮随后被拒(属主活着 -> 临界区内抛 SystemExit): 残留不许无声 ——
    拒绝文案([FATAL] 测试实例目录被占)之后、异常抛出之前 [WARN] 点名该残骸。"""
    base = _fake_base(tmp_path, monkeypatch)
    d = base / HASH8
    d.mkdir()
    (d / tb.OWNER_MARK).write_text(tb._owner_mark_text(tb._proc_create_time(os.getpid())), encoding="utf-8")
    me = os.getpid()
    own_staging = base / tb._staging_name(HASH8, me)
    own_staging.mkdir()
    (own_staging / "stuck.txt").write_text("s", encoding="ascii")
    (own_staging / tb.OWNER_MARK).write_text(_dead_mark(me), encoding="utf-8")
    real_clear = tb._clear_tree

    def clear_refusing_staging(path, deadline):
        if os.fspath(path) == str(own_staging):
            return False
        return real_clear(path, deadline)

    monkeypatch.setattr(tb, "_clear_tree", clear_refusing_staging)
    _only_these_alive(monkeypatch, me)
    _no_sleep(monkeypatch)

    with pytest.raises(SystemExit) as caught:
        tb._take_over_dir(base, HASH8)

    assert caught.value.code == tb.RC_TEST_LOCKED
    err = capsys.readouterr().err
    assert "测试实例目录被占" in err
    fatal_pos = err.index("测试实例目录被占")
    warn_pos = err.index("[WARN]")
    assert own_staging.name in err and "[WARN]" in err, f"被拒出口前也要上报残留:\n{err}"
    assert fatal_pos < warn_pos, "拒绝行先出, 随后 [WARN] 点名残留(实现顺序: 临界区内拒绝 -> 放锁出口补报)"
    assert own_staging.is_dir(), "清不掉的残骸原样留着"


def test_preclear_failure_reported_when_claim_rename_fails(tmp_path, monkeypatch, capsys):
    """F15: 同号残骸预清空失败(stale_may_clear=True)后 _claim_dead_dir 因改名失败抛 SystemExit:
    finish_stale 仍要重试/记录 staging, 预清空失败的 [WARN] 上报不许丢。"""
    base = _fake_base(tmp_path, monkeypatch)
    d = base / HASH8
    d.mkdir()
    (d / tb.OWNER_MARK).write_text(_dead_mark(), encoding="utf-8")
    me = os.getpid()
    own_staging = base / tb._staging_name(HASH8, me)
    own_staging.mkdir()
    (own_staging / "stuck.txt").write_text("s", encoding="ascii")
    (own_staging / tb.OWNER_MARK).write_text(_dead_mark(me), encoding="utf-8")
    real_clear = tb._clear_tree
    real_rename = os.rename

    def clear_refusing_staging(path, deadline):
        if os.fspath(path) == str(own_staging):
            return False
        return real_clear(path, deadline)

    def deny_staging(src, dst, *args, **kwargs):
        if os.fspath(src) == str(d):
            raise PermissionError(13, "in use")
        return real_rename(src, dst, *args, **kwargs)

    monkeypatch.setattr(tb, "_clear_tree", clear_refusing_staging)
    monkeypatch.setattr(os, "rename", deny_staging)
    _only_these_alive(monkeypatch, me)
    _no_sleep(monkeypatch)

    with pytest.raises(SystemExit) as caught:
        tb._take_over_dir(base, HASH8)

    assert caught.value.code == tb.RC_TEST_LOCKED
    err = capsys.readouterr().err
    assert "改名暂存失败" in err
    assert "[WARN]" in err and own_staging.name in err, f"改名失败拒绝路径也要上报预清空残留:\n{err}"
    assert own_staging.is_dir(), "清不掉的残骸原样留着"
    _assert_lock_released(base)  # 临界区内抛 SystemExit 后锁已释放


def test_pending_clear_failure_reported_in_exhausted_message(tmp_path, monkeypatch, capsys):
    """F3/F11: 同号就位暂名(pending)清不掉时: 重试到耗尽, 拒绝文案点名 pending 路径(归因不误导成「瞬时占用」),
    且 [WARN] 已先打出该残骸名。"""
    base = _fake_base(tmp_path, monkeypatch)
    d = base / HASH8
    d.mkdir()
    (d / tb.OWNER_MARK).write_text(_dead_mark(), encoding="utf-8")
    me = os.getpid()
    own_pending = base / tb._pending_name(HASH8, me)
    own_pending.mkdir()
    (own_pending / tb.OWNER_MARK).write_text(_dead_mark(me), encoding="utf-8")
    real_clear = tb._clear_tree

    def clear_refusing_pending(path, deadline):
        if os.fspath(path) == str(own_pending):
            return False  # 清不掉: pending 一直在, _publish_dir 的 mkdir 会失败
        return real_clear(path, deadline)

    monkeypatch.setattr(tb, "_clear_tree", clear_refusing_pending)
    _only_these_alive(monkeypatch, me)
    _no_sleep(monkeypatch)

    with pytest.raises(SystemExit) as caught:
        tb._take_over_dir(base, HASH8)

    assert caught.value.code == tb.RC_TEST_LOCKED
    err = capsys.readouterr().err
    assert f"连续失败 {tb.PUBLISH_ATTEMPTS} 次" in err, err
    assert f"没清掉的残骸: {own_pending.name}" in err, f"拒绝文案要点名 pending 路径:\n{err}"
    assert "[WARN]" in err and own_pending.name in err
    assert own_pending.is_dir(), "清不掉的暂名原样留着"


def test_clear_stops_at_valve_and_bootstrap_continues(tmp_path, monkeypatch, capsys):
    """安全阀到点立即停手: 恰好只删掉一个文件(哪一个取决于目录项顺序, 不钉顺序), 残留留在暂存里, 打一行 [WARN],
    自举照常继续(带着残留跑)。残骸回收与暂存清空共用同一份预算: 到点后死 pid 残骸原样还在, 也在 [WARN] 里被点名。"""
    base = _fake_base(tmp_path, monkeypatch)
    d = base / HASH8
    for i in range(4):
        (d / f"d{i}").mkdir(parents=True)
        (d / f"d{i}" / "f.txt").write_text("x", encoding="ascii")
    (d / tb.OWNER_MARK).write_text(_dead_mark(), encoding="utf-8")
    leftover = base / tb._staging_name(HASH8, 777)  # 死 pid 残骸: 本该回收, 但预算已到点
    leftover.mkdir()
    (leftover / "junk").write_text("j", encoding="ascii")
    clock = {"t": 0.0}
    monkeypatch.setattr(tb, "_now", lambda: clock["t"])
    real_unlink = os.unlink

    def slow_unlink(path, *args, **kwargs):
        real_unlink(path, *args, **kwargs)
        clock["t"] = tb.CLEAR_TIME_LIMIT + 1.0  # 第一个文件删完, 单调钟就过了安全阀

    monkeypatch.setattr(os, "unlink", slow_unlink)
    _only_these_alive(monkeypatch, os.getpid())
    _no_sleep(monkeypatch)
    _fresh(monkeypatch)

    root = tb._acquire_instance_root(argv=[])

    assert root == d and tb._read_mark(d)["pid"] == str(os.getpid()), "安全阀到点自举照常继续"
    assert os.environ["TMPDIR"] == str(root)
    staging = base / tb._staging_name(HASH8, os.getpid())
    files = [tb.OWNER_MARK, *(f"d{i}/f.txt" for i in range(4))]
    deleted = [name for name in files if not (staging / name).exists()]
    assert len(deleted) == 1, f"到点即停: 恰好只删掉一个文件(哪一个取决于目录项顺序, 不钉顺序), 实删 {deleted}"
    # 手头这个条目会做完: 被删文件所在目录若已空, 随即被移除; 删的是 owner 时四个子目录都还在
    emptied = [] if deleted == [tb.OWNER_MARK] else [deleted[0].split("/")[0]]
    left_dirs = [f"d{i}" for i in range(4) if (staging / f"d{i}").is_dir()]
    assert left_dirs == [f"d{i}" for i in range(4) if f"d{i}" not in emptied], f"只动得了被删文件所在的目录: {left_dirs}"
    assert sum((staging / f"d{i}" / "f.txt").exists() for i in range(4)) == 4 - len(emptied), "没被删到的 f.txt 一个不少"
    assert staging.is_dir(), "到点停手: 残留留在暂存里(已删的不回滚)"
    assert leftover.is_dir() and (leftover / "junk").exists(), "回收不另起预算: 到点后死 pid 残骸原样还在"
    err = capsys.readouterr().err
    warns = [line for line in err.splitlines() if "[WARN]" in line]
    assert len(warns) == 1 and "安全阀到点" in warns[0], "带着残留继续要响亮说明原因"
    assert staging.name in warns[0] and leftover.name in warns[0], "没清净的每个都要在 [WARN] 里点名"


def test_undeletable_leftover_is_reported(tmp_path, monkeypatch, capsys):
    """残骸里有一个删不掉的条目(不走安全阀): 自举照常返回, [WARN] 写「有条目删不掉」并点名该残骸; 删得掉的照删。"""
    base = _fake_base(tmp_path, monkeypatch)
    stuck_dir = base / tb._staging_name(HASH8, 777)
    stuck_dir.mkdir()
    stuck = stuck_dir / "stuck.txt"
    stuck.write_text("s", encoding="ascii")
    free = base / tb._pending_name(HASH8, 888)
    free.mkdir()
    (free / "x").write_text("x", encoding="ascii")
    real_unlink = os.unlink

    def flaky_unlink(path, *args, **kwargs):
        if os.fspath(path) == str(stuck):
            raise PermissionError(13, "in use")
        return real_unlink(path, *args, **kwargs)

    monkeypatch.setattr(os, "unlink", flaky_unlink)
    monkeypatch.setattr(tb, "_now", lambda: 0.0)  # 时钟不走: 排除安全阀那一支
    _only_these_alive(monkeypatch, os.getpid())
    _no_sleep(monkeypatch)

    root = tb._take_over_dir(base, HASH8)

    assert root == base / HASH8 and tb._read_mark(root)["pid"] == str(os.getpid()), "残骸删不掉不挡自举"
    err = capsys.readouterr().err
    warns = [line for line in err.splitlines() if "[WARN]" in line]
    assert len(warns) == 1 and "有条目删不掉" in warns[0] and stuck_dir.name in warns[0], f"残骸静默留存:\n{err}"
    assert "安全阀" not in warns[0]
    assert stuck.exists() and not free.exists(), "删不掉的留着, 删得掉的照删"


def test_take_over_exhausts_attempts_and_rejects_with_rc3(tmp_path, monkeypatch, capsys):
    """就位连续失败到上限: rc=3(与被占同一出口), 打印「连续失败 PUBLISH_ATTEMPTS 次」与最后一次的错; 最后被拒也要
    清掉自己改名抢到的暂存与自己这一轮没就位的暂名; 就位恰好试 PUBLISH_ATTEMPTS 次(就位失败放锁退避后重新拿锁重试)。"""
    base = _fake_base(tmp_path, monkeypatch)
    d = base / HASH8
    d.mkdir()
    (d / "old.txt").write_text("x", encoding="ascii")
    (d / tb.OWNER_MARK).write_text(_dead_mark(), encoding="utf-8")
    _only_these_alive(monkeypatch, os.getpid())
    calls: list[str] = []

    def always_busy(base_dir, dir_name, deadline):
        calls.append(dir_name)
        raise FileExistsError(17, "target busy")

    monkeypatch.setattr(tb, "_publish_dir", always_busy)
    sleeps = _no_sleep(monkeypatch)
    _fresh(monkeypatch)

    with pytest.raises(SystemExit) as caught:
        tb._acquire_instance_root(argv=[])

    assert caught.value.code == tb.RC_TEST_LOCKED == 3, "耗尽与被占同一出口(不再是一个字符串消息的退出码 1)"
    assert calls == [HASH8] * tb.PUBLISH_ATTEMPTS, "就位恰好试 PUBLISH_ATTEMPTS 次"
    assert sleeps == [tb.PUBLISH_RETRY_DELAY] * (tb.PUBLISH_ATTEMPTS - 1), "每两次尝试之间退避一次, 最后一次之后不等"
    err = capsys.readouterr().err
    assert f"连续失败 {tb.PUBLISH_ATTEMPTS} 次" in err and str(d) in err and "target busy" in err, err
    assert tb.AQ_TMP_DIR_OPTION in err
    assert not (base / tb._staging_name(HASH8, os.getpid())).exists(), "被拒也要清掉自己改名抢到的暂存"
    assert not (base / tb._pending_name(HASH8, os.getpid())).exists(), "被拒也要清掉自己这一轮没就位的暂名"
    assert "TMPDIR" not in os.environ and tb._INSTANCE_ROOT is None
    _assert_lock_released(base)  # 耗尽拒绝后锁已释放


# ---- 判活保守(D24) ----


def test_pid_alive_posix_only_missing_pid_is_dead(monkeypatch):
    """POSIX 探针: 只有 ESRCH(pid 不存在)判死; EPERM / 其它 OSError / 溢出都算查不动 -> 判活。"""
    verdicts = {}
    for exc in (ProcessLookupError(3), PermissionError(1), OSError(22), OverflowError("too big")):

        def fake_kill(pid, sig, _exc=exc):
            raise _exc

        monkeypatch.setattr(os, "kill", fake_kill)
        verdicts[type(exc).__name__] = tb._probe_pid_posix(4242)
    assert verdicts == {
        "ProcessLookupError": tb._PROBE_GONE,
        "PermissionError": tb._PROBE_UNKNOWN,
        "OSError": tb._PROBE_UNKNOWN,
        "OverflowError": tb._PROBE_UNKNOWN,
    }
    monkeypatch.setattr(os, "kill", lambda pid, sig: None)
    assert tb._probe_pid_posix(4242) == tb._PROBE_ALIVE
    for probe, expected in ((tb._PROBE_GONE, False), (tb._PROBE_UNKNOWN, True), (tb._PROBE_ALIVE, True)):
        monkeypatch.setattr(tb, "_probe_pid", lambda pid, _probe=probe: _probe)
        assert tb._pid_alive(4242) is expected, "收口到判活: 只有 gone 判死"


class _FakeKernel32:
    """OpenProcess / GetExitCodeProcess / CloseHandle 的替身: 返回值与 last error 由用例指定。"""
    def __init__(self, handle=0, exit_code=tb._WIN_STILL_ACTIVE, exit_query_ok=True):
        self.handle = handle
        self.exit_code = exit_code
        self.exit_query_ok = exit_query_ok
        self.closed = []

    def OpenProcess(self, access, inherit, pid):
        return self.handle

    def GetExitCodeProcess(self, h, out):
        if not self.exit_query_ok:
            return 0
        out._obj.value = self.exit_code
        return 1

    def CloseHandle(self, h):
        self.closed.append(h)
        return 1


def test_pid_alive_access_denied_means_alive_windows_branch(monkeypatch):
    """Windows 分支: OpenProcess 失败只把 87(查无此 pid)判死, 拒绝访问(5)等一律判活; 退出码 259 活 / 其它死。"""
    cases = [
        (_FakeKernel32(handle=0), 5, tb._PROBE_UNKNOWN),  # ERROR_ACCESS_DENIED: 活着但无权问
        (_FakeKernel32(handle=0), tb._WIN_ERROR_INVALID_PARAMETER, tb._PROBE_GONE),
        (_FakeKernel32(handle=4321, exit_code=tb._WIN_STILL_ACTIVE), 0, tb._PROBE_ALIVE),
        (_FakeKernel32(handle=4321, exit_code=0), 0, tb._PROBE_GONE),  # 已退出
        (_FakeKernel32(handle=4321, exit_query_ok=False), 0, tb._PROBE_UNKNOWN),
    ]
    for fake, last_error, expected in cases:
        monkeypatch.setattr(tb, "_kernel32", lambda: fake)
        monkeypatch.setattr(tb, "_last_error", lambda: last_error)
        monkeypatch.setattr(tb, "_probe_pid", lambda pid: tb._probe_pid_nt(pid))  # 让判活走 Windows 分支
        assert tb._probe_pid_nt(4242) == expected, (last_error, expected)
        assert fake.closed == ([4321] if fake.handle else []), "拿到的句柄必须关掉"
        fake.closed.clear()
        assert tb._pid_alive(4242) is (expected != tb._PROBE_GONE), (last_error, expected)


def test_pid_alive_illegal_pids_are_dead(monkeypatch):
    probes: list[int] = []
    monkeypatch.setattr(tb, "_probe_pid", lambda pid: probes.append(pid) or tb._PROBE_ALIVE)
    assert tb._pid_alive(0) is False and tb._pid_alive(-1) is False and tb._pid_alive(2**40) is False
    assert probes == [], "非法 pid 不去问操作系统"
    assert tb._pid_alive(0xFFFFFFFF) is True and probes == [0xFFFFFFFF], "上界 0xFFFFFFFF 是合法 pid: 照常问系统"


def test_owner_alive_reused_pid_is_dead_on_windows_only(monkeypatch):
    """Windows 口径核创建时间: 对不上 = pid 被复用, 判死; 核不了(标记没记 / 现役创建时间查不到)判活。POSIX 不核。"""
    live = {"pid": "4242", "create_time": "100.5"}
    with monkeypatch.context() as m:
        m.setattr(tb, "_probe_pid", lambda pid: tb._PROBE_ALIVE)  # 4242 活着
        m.setattr(tb, "_reuse_check_enabled", lambda: True)
        m.setattr(tb, "_proc_create_time", lambda pid: 101.0)
        assert tb._owner_alive(live) is True, "容差内对得上: 活"
        m.setattr(tb, "_proc_create_time", lambda pid: 100.5 + tb.CREATE_TIME_TOLERANCE)
        assert tb._owner_alive(live) is True, "差恰为容差: 仍判活(边界含等号)"
        m.setattr(tb, "_proc_create_time", lambda pid: 100.5 + tb.CREATE_TIME_TOLERANCE + 0.01)
        assert tb._owner_alive(live) is False, "差比容差多 0.01 秒: pid 被复用, 判死"
        m.setattr(tb, "_proc_create_time", lambda pid: 999.0)
        assert tb._owner_alive(live) is False, "对不上: pid 被复用, 判死"
        m.setattr(tb, "_proc_create_time", lambda pid: 101.0)
        assert tb._owner_alive({"pid": "4242", "create_time": ""}) is True, "标记没记创建时间: 核不了, 判活"
        assert tb._owner_alive({"pid": "4242", "create_time": "not-a-number"}) is True
        m.setattr(tb, "_proc_create_time", lambda pid: None)
        assert tb._owner_alive(live) is True, "现役创建时间查不到: 核不了, 判活"
        assert tb._owner_state(live) == tb._OWNER_UNKNOWN, "核不了是「查不动」, 不是「确认活着」"
        m.setattr(tb, "_reuse_check_enabled", lambda: False)
        m.setattr(tb, "_proc_create_time", lambda pid: 999.0)
        assert tb._owner_alive(live) is True, "POSIX 口径不核创建时间: pid 活着就拒绝"
        assert tb._owner_state(live) == tb._OWNER_ALIVE
        m.setattr(tb, "_probe_pid", lambda pid: tb._PROBE_GONE)
        assert tb._owner_alive(live) is False, "pid 死了: 两种口径都判死"
    # 真进程上按平台口径成立(不打桩): 本进程 + 真创建时间 -> 活; 创建时间对不上 -> 只在 Windows 判死
    me = os.getpid()
    assert tb._owner_alive({"pid": str(me), "create_time": str(tb._proc_create_time(me))}) is True
    assert tb._owner_alive({"pid": str(me), "create_time": "1"}) is (not tb._reuse_check_enabled())


def test_owner_alive_unreadable_pid_is_dead(monkeypatch):
    monkeypatch.setattr(tb, "_probe_pid", lambda pid: pytest.fail("没有可信 pid 就不该去判活"))
    for info in ({}, {"pid": ""}, {"pid": "abc"}, {"pid": None}, {"pid": "1.5"}):
        assert tb._owner_alive(info) is False, info
    assert tb._owner_alive(None) is True and tb._owner_state(None) == tb._OWNER_UNKNOWN, "标记读不动: 查不动, 按活"


def test_reject_occupied_distinguishes_unknown_liveness(tmp_path, monkeypatch, capsys):
    """拒绝文案区分「确认活着」与「查不动」: 前者让等属主结束; 后者注明是问不到 pid / 创建时间核对不了 / 标记
    读不动、按活处理, 并给出「提权重跑一次即可按创建时间核对」的出路。查不动与被占同一出口; 不设按龄兜底
    (属主标记再旧也一样拒绝 —— 按龄放行是多删方向, 违反 D24)。"""
    base = _fake_base(tmp_path, monkeypatch)
    d = base / HASH8
    d.mkdir()
    # 属主「启动」于 2000 年: 若有人加了按龄兜底, 下面查不动的几例就会被放行而变红
    old_mark = re.sub(
        r"started=[^\n]+", "started=2000-01-01 00:00:00", tb._owner_mark_text(tb._proc_create_time(os.getpid()))
    )
    assert "started=2000-01-01" in old_mark
    (d / tb.OWNER_MARK).write_text(old_mark, encoding="utf-8")
    monkeypatch.setattr(tb, "_reuse_check_enabled", lambda: True)  # 两种平台都走「核创建时间」这一支来验文案

    monkeypatch.setattr(tb, "_probe_pid", lambda pid: tb._PROBE_ALIVE)  # 确认活着
    assert tb._owner_state(tb._read_mark(d)) == tb._OWNER_ALIVE
    with pytest.raises(SystemExit) as caught:
        tb._reject_occupied(d, tb._read_mark(d))
    alive_err = capsys.readouterr().err
    assert caught.value.code == tb.RC_TEST_LOCKED
    assert "等属主结束" in alive_err and "查不动" not in alive_err and "提权" not in alive_err

    for why, patch in (
        ("问不到 pid(权限不足)", lambda m: m.setattr(tb, "_probe_pid", lambda pid: tb._PROBE_UNKNOWN)),
        ("创建时间核对不了", lambda m: m.setattr(tb, "_proc_create_time", lambda pid: None)),
        ("标记读不动", lambda m: m.setattr(tb, "_read_mark", lambda path: None)),
    ):
        with monkeypatch.context() as m:
            patch(m)
            info = tb._read_mark(d)
            assert tb._owner_state(info) == tb._OWNER_UNKNOWN, why
            assert tb._owner_alive(info) is True, f"{why}: 拿不准按活"
            with pytest.raises(SystemExit) as unknown_caught:
                tb._reject_occupied(d, info)
        unknown_err = capsys.readouterr().err
        assert unknown_caught.value.code == tb.RC_TEST_LOCKED, f"{why}: 与被占同一出口"
        assert "查不动" in unknown_err and "按属主活着处理" in unknown_err, f"{why}: 要说明是查不动、按活处理"
        assert "提权" in unknown_err and tb.AQ_TMP_DIR_OPTION in unknown_err, f"{why}: 给出提权重跑与排障参数两条出路"
        assert "等属主结束" not in unknown_err, f"{why}: 查不动时让人干等属主结束是误导"


def test_describe_owner_escapes_and_clips_mark_fields(tmp_path, monkeypatch, capsys):
    """属主字段来自磁盘: 控制字符(终端转义序列 / 回车)经 repr 转义, 超长字段截断, 伪造的提示行不许另起一行
    原样出现在被拒会话的输出里。"""
    base = _fake_base(tmp_path, monkeypatch)
    forged = {
        "pid": "evil\r[FATAL] forged",
        "started": "2026-12-20\x1b[31m\rNEXT: delete everything",
        "repo": "x" * 5000,
    }

    with pytest.raises(SystemExit) as caught:
        tb._reject_occupied(base / HASH8, forged)

    assert caught.value.code == tb.RC_TEST_LOCKED
    text = tb._describe_owner(forged)
    assert "\r" not in text and "\n" not in text and "\x1b" not in text, "控制字符必须被转义"
    assert len(text) < 400 and "已截断" in text, "超长字段截断"
    err = capsys.readouterr().err
    lines = err.splitlines()
    assert sum(1 for line in lines if line.startswith("NEXT:")) == 1, f"伪造的提示行不许另起一行:\n{err}"
    assert lines[-1].startswith("NEXT: 等属主结束"), "真正的提示行还在最后一行"
    assert tb._describe_owner(None) == "标记读不动(权限不足或被占用), 按属主活着处理"
    assert tb._describe_owner({"pid": " 4242 ", "started": "s", "repo": "r"}) == "pid=4242 启动='s' repo='r'", \
        "pid 收成整数, 其余字段带引号原样"


# ---- 排障参数 --aq-tmp-dir(D22) ----


def test_requested_dir_name_reads_both_forms():
    opt = tb.AQ_TMP_DIR_OPTION
    assert tb._requested_dir_name([]) is None and tb._requested_dir_name(["tests", "-q"]) is None
    assert tb._requested_dir_name(["tests", f"{opt}=abc.nested"]) == "abc.nested"
    assert tb._requested_dir_name(["tests", opt, "abc.nested", "-q"]) == "abc.nested"
    assert tb._requested_dir_name([f"{opt}=a", f"{opt}=b"]) == "b", "重复给出时末次为准(与 argparse 一致)"
    assert tb._requested_dir_name(["tests", opt]) is None, "缺值交给 pytest 自己报用法错误"
    assert tb._requested_dir_name(["tests", "--", f"{opt}=a"]) is None, "裸 -- 之后是普通参数"


@pytest.mark.parametrize(
    "argv_of", [lambda v: [f"{tb.AQ_TMP_DIR_OPTION}={v}"], lambda v: [tb.AQ_TMP_DIR_OPTION, v]],
    ids=["eq-form", "space-form"]
)
def test_debug_param_valid_takes_over_requested_dir(tmp_path, monkeypatch, argv_of):
    """合法形态生效: 指定的目录走同一套接管规则(死属主的旧内容清空重建), 默认固定目录不建不碰。"""
    base = _fake_base(tmp_path, monkeypatch)
    name = f"{HASH8}.nested.single"
    (base / name).mkdir()
    (base / name / "old.txt").write_text("x", encoding="ascii")
    (base / name / tb.OWNER_MARK).write_text(_dead_mark(), encoding="utf-8")
    _only_these_alive(monkeypatch, os.getpid())
    _no_sleep(monkeypatch)
    _fresh(monkeypatch)

    root = tb._acquire_instance_root(argv=["tests", "-q", *argv_of(name)])

    assert root == base / name
    assert sorted(p.name for p in root.iterdir()) == [tb.OWNER_MARK], "指定目录同样只留 1 份: 旧内容随暂存被清"
    assert tb._read_mark(root)["pid"] == str(os.getpid())
    assert not (base / HASH8).exists(), "默认固定目录不建、不碰"
    assert _base_names(base, name) == [name]
    assert tb._norm(tempfile.gettempdir()) == tb._norm(root)
    assert os.environ["COVERAGE_FILE"] == str(root / "cov")


_BAD_DEBUG_VALUES = [
    "../x",
    "/abs/x",
    r"C:\x",
    r"\\server\share\x",
    f"{HASH8}.nested/x",
    f"{HASH8}.nested\\x",
    "other1234.x",
    "ABC12345.x",
    f"{HASH8}-x",
    HASH8,
    f"{HASH8}..x",
    f"{HASH8}.",
    ".abc",
    f"{HASH8}.x y",
    f"{HASH8}.old-1",
    f"{HASH8}.new-1",
    f"{HASH8}.nested.old-12",
    f"{HASH8}.nested.new-3",
    f"{HASH8}.OLD-1",
    f"{HASH8}.New-1",
    f"{HASH8}.nested.Old-12",
    f"{HASH8}.nested.NEW-3",
    "",
]
_BAD_DEBUG_IDS = [
    "dotdot",
    "abs-posix",
    "abs-win",
    "unc",
    "sep-inside",
    "backslash-inside",
    "other-hash",
    "upper-hash",
    "dash-separator",
    "bare-hash",
    "empty-segment",
    "trailing-dot",
    "leading-dot",
    "space",
    "reserved-old",
    "reserved-new",
    "reserved-old-nested",
    "reserved-new-nested",
    "reserved-old-upper",
    "reserved-new-mixed",
    "reserved-old-nested-mixed",
    "reserved-new-nested-upper",
    "empty",
]


@pytest.mark.parametrize("value", _BAD_DEBUG_VALUES, ids=_BAD_DEBUG_IDS)
def test_debug_param_invalid_shapes_reject_startup_before_touching_disk(tmp_path, monkeypatch, capsys, value):
    """形态不对直接拒绝启动: rc=4(区别于被占的 3), 打印原因; 在探测 base 之前拒绝, 盘上零落盘。"""
    base = tmp_path / tb.BOOTSTRAP_MARK
    base.mkdir()
    monkeypatch.setattr(tb, "_repo_hash", lambda: HASH8)

    def must_not_probe():
        pytest.fail("形态不对必须在探测 base 之前就拒绝")

    monkeypatch.setattr(tb, "_pick_root", must_not_probe)
    _fresh(monkeypatch)

    with pytest.raises(SystemExit) as caught:
        tb._acquire_instance_root(argv=["tests", f"{tb.AQ_TMP_DIR_OPTION}={value}"])

    assert caught.value.code == tb.RC_BAD_TMP_DIR == 4
    assert caught.value.code != tb.RC_TEST_LOCKED, "形态不对与被占要能区分"
    err = capsys.readouterr().err
    assert tb.AQ_TMP_DIR_OPTION in err and repr(value) in err and "NEXT" in err, err
    assert list(base.iterdir()) == [] and "TMPDIR" not in os.environ and tb._INSTANCE_ROOT is None


def test_debug_dir_reserved_prefix_case_insensitive_not_overbroad():
    """保留前缀 old- / new- 大小写都算(Windows 目录名不区分大小写: <hash8>.OLD-1 就是暂存名 <hash8>.old-1,
    不拒的话同号 pid 的会话自举时会把排障目录当残骸清掉); 但只认这两个前缀 —— older-1 / newest / renew-x
    这类合法后缀不许被误拒。"""
    for bad in ("OLD-1", "New-1", "nested.Old-12", "nested.NEW-3", "new-", "OLD-"):
        with pytest.raises(SystemExit) as caught:
            tb._validate_dir_name(f"{HASH8}.{bad}", HASH8)
        assert caught.value.code == tb.RC_BAD_TMP_DIR, bad
    for good in ("older-1", "newest", "renew-x", "folder", "old", "new", "x.old", "nested.older"):
        assert tb._validate_dir_name(f"{HASH8}.{good}", HASH8) == f"{HASH8}.{good}", good


def test_debug_param_occupied_dir_rejects(tmp_path, monkeypatch, capsys):
    """指定的目录被活属主占着 -> 同样拒绝: rc=3 + 打印属主。"""
    base = _fake_base(tmp_path, monkeypatch)
    name = f"{HASH8}.nested.single"
    (base / name).mkdir()
    (base / name / tb.OWNER_MARK).write_text(tb._owner_mark_text(tb._proc_create_time(os.getpid())), encoding="utf-8")
    _fresh(monkeypatch)

    with pytest.raises(SystemExit) as caught:
        tb._acquire_instance_root(argv=[f"{tb.AQ_TMP_DIR_OPTION}={name}"])

    assert caught.value.code == tb.RC_TEST_LOCKED
    err = capsys.readouterr().err
    assert "测试实例目录被占" in err and str(base / name) in err and f"pid={os.getpid()}" in err
    assert _base_names(base, name) == [name]
    _assert_lock_released(base, name)  # 排障目录被占拒绝后锁已释放


def test_debug_param_inherited_bootstrap_root_wins(tmp_path, monkeypatch, capsys):
    """继承了自举值的进程给了排障参数: 形态照校验; 合法则复用继承值并响亮说明已忽略, 不重新接管。"""
    inherited = tmp_path / tb.BOOTSTRAP_MARK / f"{HASH8}.inherited"
    inherited.mkdir(parents=True)

    def must_not(*args, **kwargs):
        pytest.fail("继承自举值的进程复用实例目录, 不重新接管")

    monkeypatch.setattr(tb, "_take_over_dir", must_not)
    monkeypatch.setattr(tb, "_pick_root", must_not)
    monkeypatch.setattr(tb, "_repo_hash", lambda: HASH8)
    _fresh(monkeypatch)
    monkeypatch.setenv("TMPDIR", str(inherited))

    with pytest.raises(SystemExit) as caught:
        tb._acquire_instance_root(argv=[f"{tb.AQ_TMP_DIR_OPTION}=../bad"])

    assert caught.value.code == tb.RC_BAD_TMP_DIR, "继承了自举值也照样校验形态"
    assert tb._INSTANCE_ROOT is None
    assert tb._acquire_instance_root(argv=[f"{tb.AQ_TMP_DIR_OPTION}={HASH8}.other"]) == inherited
    err = capsys.readouterr().err
    assert "[WARN]" in err and tb.AQ_TMP_DIR_OPTION in err and "已忽略" in err, "参数被忽略要响亮说明"
    assert tb._INSTANCE_ROOT == inherited


def test_debug_dir_mismatch_detects_silent_channels(monkeypatch):
    """对账只看「pytest 认到的取值」与「自举实际生效的目录名」是否一致: 一致 / pytest 没认到取值都不报;
    不一致(经 PYTEST_ADDOPTS / ini addopts 给的、或继承自举值时被忽略的)返回带两个取值的说明。"""
    effective = Path("X:/temp/auto-qb-tests") / f"{HASH8}.dbg"  # 纯假路径: 只比名字, 不落盘
    with monkeypatch.context() as m:
        m.setattr(tb, "_INSTANCE_ROOT", effective)
        assert tb.debug_dir_mismatch(None) is None, "pytest 没认到取值: 无从对账, 不报"
        assert tb.debug_dir_mismatch(f"{HASH8}.dbg") is None, "一致(含继承自举值的子进程: 名字对得上)"
        problem = tb.debug_dir_mismatch(f"{HASH8}.other")
        assert problem and repr(f"{HASH8}.other") in problem and repr(f"{HASH8}.dbg") in problem, problem
        assert "PYTEST_ADDOPTS" in problem and "addopts" in problem and tb.AQ_TMP_DIR_OPTION in problem
        m.setattr(tb, "_INSTANCE_ROOT", None)
        assert tb.debug_dir_mismatch(f"{HASH8}.x") is not None, "pytest 认到取值而自举没有生效目录: 同样要报"


def test_root_conftest_reconciles_pytest_seen_debug_dir(monkeypatch):
    """行为面: tests/conftest.py::pytest_configure 必须用 config.getoption 取 pytest 认到的值去对账 ——
    不一致抛 pytest.UsageError(用法错误出口 rc=4), 一致 / 未给放行。

    pytest 经 PYTEST_ADDOPTS / ini addopts 认到的取值不写回 sys.argv, 自举(只读 argv)看不见; 不在这里对账,
    本轮就静默落回默认目录。把根 conftest 当普通模块另加载一份来调(不注册成插件, bootstrap 幂等不另建目录)。
    """
    monkeypatch.setattr(_covgate, "_APPLIED", True)  # 本用例只验对账: 放行的两例不许真去动覆盖率控制器
    spec = importlib.util.spec_from_file_location("_root_conftest_probe", REPO / "tests" / "conftest.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    asked: list[str] = []

    class _Config:
        def __init__(self, value):
            self.value = value

        def getoption(self, name):
            asked.append(name)
            return self.value

    effective = tb._INSTANCE_ROOT
    assert effective is not None, "本会话已被自举接管, 外层实例目录必须存在"
    module.pytest_configure(_Config(None))
    module.pytest_configure(_Config(effective.name))
    dest = tb.AQ_TMP_DIR_OPTION.lstrip("-").replace("-", "_")
    assert asked == [dest, dest] == ["aq_tmp_dir", "aq_tmp_dir"], "对账取的就是 --aq-tmp-dir 注册出来的选项目录名"

    with pytest.raises(pytest.UsageError) as caught:
        module.pytest_configure(_Config(f"{effective.name}.other"))

    assert repr(f"{effective.name}.other") in str(caught.value) and repr(effective.name) in str(caught.value)
    assert asked[-1] == "aq_tmp_dir"


# ---- 暂存回收(D20) ----


def test_take_over_sweeps_own_staging_and_pending_leftovers(tmp_path, monkeypatch):
    """接管成功后: 自己改名抢到的暂存被清; pid 已死的 .old-<pid> / .new-<pid> 残骸被清; pid 活着的一概不碰。"""
    base = _fake_base(tmp_path, monkeypatch)
    d = base / HASH8
    d.mkdir()
    (d / tb.OWNER_MARK).write_text(_dead_mark(), encoding="utf-8")
    stale_old = base / tb._staging_name(HASH8, 777)  # 改名者被杀在清空途中留下的暂存
    stale_old.mkdir()
    (stale_old / "junk").write_text("j", encoding="ascii")
    stale_new = base / tb._pending_name(HASH8, 888)  # 建好还没就位就被杀留下的暂名
    stale_new.mkdir()
    (stale_new / tb.OWNER_MARK).write_text("x", encoding="ascii")
    live = []  # pid 还活着: 那个进程正在接管途中, 名下可能是它刚抢到还没处理的目录
    for name in (tb._pending_name(HASH8, 4242), tb._staging_name(HASH8, 4243)):
        (base / name).mkdir()
        (base / name / tb.OWNER_MARK).write_text("x", encoding="ascii")
        live.append(name)
    _only_these_alive(monkeypatch, os.getpid(), 4242, 4243)
    _no_sleep(monkeypatch)

    root = tb._take_over_dir(base, HASH8)

    assert root == d and tb._read_mark(d)["pid"] == str(os.getpid())
    assert sorted(p.name for p in root.iterdir()) == [tb.OWNER_MARK]
    assert not stale_old.exists() and not stale_new.exists(), "死 pid 的暂存与暂名都被清掉"
    assert _base_names(base) == sorted([HASH8, *live]), "自己抢到的暂存已清; 活 pid 的一个不碰"
    assert all((base / name).is_dir() for name in live)
    assert (base / tb._takeover_lock_name(HASH8)).is_file(), "接管锁文件还在"


def test_take_over_clears_same_pid_staging_and_pending_leftovers(tmp_path, monkeypatch):
    """pid 复用: 上次清到一半被杀, 新会话恰好拿到同一个 pid —— 同号的 .old-<pid> / .new-<pid> 残骸被腾掉,
    照常就位, 不 rc=3(否则每次启动都失败, 直到换一个 pid)。

    同号暂存里放的是同号 pid 的标记: 名字按 pid 归属本进程, 不看里面标记的「死活」就清 —— POSIX 不核创建时间,
    看了就会把已死的前主判成活着的自己, 暂存名永远腾不出来。
    """
    base = _fake_base(tmp_path, monkeypatch)
    me = os.getpid()
    d = base / HASH8
    d.mkdir()
    (d / tb.OWNER_MARK).write_text(_dead_mark(), encoding="utf-8")
    same_staging = base / tb._staging_name(HASH8, me)  # 前主(同号)改名抢到、没清完的暂存
    same_staging.mkdir()
    (same_staging / "junk").write_text("j", encoding="ascii")
    (same_staging / tb.OWNER_MARK).write_text(_dead_mark(me), encoding="utf-8")
    same_pending = base / tb._pending_name(HASH8, me)  # 前主建好还没就位的暂名(带的是它自己的标记)
    same_pending.mkdir()
    (same_pending / tb.OWNER_MARK).write_text(_dead_mark(me), encoding="utf-8")
    _only_these_alive(monkeypatch, me)
    _no_sleep(monkeypatch)

    root = tb._take_over_dir(base, HASH8)

    assert root == d and tb._read_mark(d)["pid"] == str(me), "同号残骸不挡就位"
    assert _base_names(base) == [HASH8], "两个同号残骸被腾掉, 抢到的暂存也清了"


def test_sweep_leftovers_matches_exact_shape_only(tmp_path, monkeypatch):
    """暂存回收只认精确形态: 非 ASCII 数字尾、别的目录名的暂存、别人的排障目录一概不碰(不做前缀匹配)。"""
    base = _fake_base(tmp_path, monkeypatch)
    untouched = [
        f"{HASH8}.old-x",
        f"{HASH8}.old-12x",
        f"{HASH8}.old-",
        f"{HASH8}.new-",
        f"{HASH8}.new-x7",
        f"{HASH8}.old-5.new-7",
        f"{HASH8}.other-5",
        f"{HASH8}x.old-5",
        f"{HASH8}-123-abc123.deleting-456",
        "other9999.old-5",
        f"{HASH8}.old-٤٢",  # 非 ASCII 十进制数字: \d 与 int() 都认, 但它不是本代码写出来的 pid
        f"{HASH8}.new-४२",
        f"{HASH8}.nested.single",  # 别人正在用的排障目录
        f"{HASH8}.nested.single.old-5",  # 那个排障目录自己的暂存, 不归默认目录名的回收管
    ]
    for name in untouched:
        (base / name).mkdir()
        (base / name / "keep").write_text("k", encoding="ascii")
    for name, junk in ((f"{HASH8}.old-777", "junk"), (f"{HASH8}.new-888", tb.OWNER_MARK)):
        (base / name).mkdir()
        (base / name / junk).write_text("x", encoding="ascii")
    _only_these_alive(monkeypatch, os.getpid())

    assert tb._sweep_leftovers(base, HASH8, tb._now() + tb.CLEAR_TIME_LIMIT) == []

    assert sorted(p.name for p in base.iterdir()) == sorted(untouched)
    assert all((base / name / "keep").read_text(encoding="ascii") == "k" for name in untouched)


def test_take_over_leaves_old_names_and_other_clones_untouched(tmp_path, monkeypatch):
    """旧名 <hash8>-<pid>-<rand6>、.deleting-*、别的 hash8 目录与杂项文件原样不动(不写旧名兼容)。"""
    base = _fake_base(tmp_path, monkeypatch)
    outsiders = [
        f"{HASH8}-123-abc123",
        f"{HASH8}-123-abc123.deleting-456",
        f"{HASH8}-123-abc123.deleting-456.deleting-789",
        "other9999",
        "other9999.old-5",
        "b5-collision-rehearsal.py",
    ]
    for name in outsiders:
        p = base / name
        if name.endswith(".py"):
            p.write_text("x", encoding="ascii")
        else:
            p.mkdir()
            (p / "keep").write_text("k", encoding="ascii")
            (p / tb.OWNER_MARK).write_text(_dead_mark(), encoding="utf-8")
    before = {
        p.name: (p.is_dir(), p.read_bytes() if p.is_file() else sorted(str(q) for q in p.rglob("*")))
        for p in base.iterdir()
    }
    _fresh(monkeypatch)

    root = tb._acquire_instance_root(argv=[])

    assert root == base / HASH8
    after = {
        p.name: (p.is_dir(), p.read_bytes() if p.is_file() else sorted(str(q) for q in p.rglob("*")))
        for p in base.iterdir() if p.name not in (HASH8, tb._takeover_lock_name(HASH8))
    }
    assert after == before, "旧名条目与别人的目录一个字节不动"
    assert _base_names(base) == sorted([*outsiders, HASH8])


def test_stray_file_at_instance_dir_name_is_taken_over(tmp_path, monkeypatch):
    """base 下 <hash8> 这个名字被一个普通文件占着(不是目录, 没有属主): 按「标记缺失」接管 —— 文件随暂存被清,
    目录照常就位; 不因为读标记报「不是目录」就当成属主活着而永远拒绝。"""
    base = _fake_base(tmp_path, monkeypatch)
    (base / HASH8).write_text("not a dir", encoding="ascii")
    _only_these_alive(monkeypatch, os.getpid())
    _no_sleep(monkeypatch)

    root = tb._take_over_dir(base, HASH8)

    assert root == base / HASH8 and root.is_dir() and tb._read_mark(root)["pid"] == str(os.getpid())
    assert _base_names(base) == [HASH8], "占着名字的杂散文件随暂存被清"


def test_inherited_bootstrap_root_skips_takeover(tmp_path, monkeypatch):
    """继承自举值的子进程(xdist worker / 嵌套 pytest)复用实例目录, 不重新接管、不重探测。"""
    inherited = tmp_path / tb.BOOTSTRAP_MARK / HASH8
    inherited.mkdir(parents=True)

    def must_not(*args, **kwargs):
        pytest.fail("继承自举值的子进程复用实例目录, 不重新接管")

    monkeypatch.setattr(tb, "_take_over_dir", must_not)
    monkeypatch.setattr(tb, "_pick_root", must_not)
    _fresh(monkeypatch)
    monkeypatch.setenv("TMPDIR", str(inherited))

    assert tb._acquire_instance_root(argv=[]) == inherited == tb._INSTANCE_ROOT


# ---- 删除健壮性(D24) ----


def test_clear_tree_undeletable_entry_does_not_block_rest(tmp_path, monkeypatch):
    """树里一个删不掉的条目只跳过它(及其祖先目录), 同树其余条目照删; 返回没删净。

    钉两处: 回调本体在重试仍失败时必须吞掉(否则第一个失败就拦住整棵树的后续条目); 清空遍历确实照删其余。
    """
    root = tmp_path / "tree"
    for rel in ("a_stuck/keep.txt", "b.txt", "c/d.txt", "c/e.txt"):
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text("x", encoding="ascii")
    stuck = root / "a_stuck" / "keep.txt"
    real_unlink = os.unlink

    def flaky_unlink(path, *args, **kwargs):
        if os.fspath(path) == str(stuck):
            raise PermissionError(13, "in use")
        return real_unlink(path, *args, **kwargs)

    monkeypatch.setattr(os, "unlink", flaky_unlink)

    tb._retry_after_readonly(os.unlink, str(stuck), PermissionError("in use"))  # 重试仍失败: 吞掉, 不抛

    assert tb._clear_tree(root, tb._now() + tb.CLEAR_TIME_LIMIT) is False
    assert stuck.exists() and stuck.parent.is_dir() and root.is_dir(), "删不掉的条目与其祖先目录留着"
    assert not (root / "b.txt").exists() and not (root / "c").exists(), "同树其余条目照删"


def test_clear_tree_skips_unreadable_subtree_and_deletes_rest(tmp_path, monkeypatch):
    """读不进去的子树(如提权会话建的受保护 ACL, 清只读位也读不进去)只跳过它, 同树其余照删(计划 §08.3 第 8 条)。"""
    root = tmp_path / "tree"
    for rel in ("locked/inner.txt", "open/a.txt", "b.txt"):
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text("x", encoding="ascii")
    locked = str(root / "locked")
    real_scandir = os.scandir

    def denied_scandir(path=".", *args, **kwargs):
        if os.fspath(path) == locked:
            raise PermissionError(13, "access denied")
        return real_scandir(path, *args, **kwargs)

    monkeypatch.setattr(os, "scandir", denied_scandir)
    deadline = tb._now() + tb.CLEAR_TIME_LIMIT

    tb._clear_entry(locked, deadline)  # 读不进去的子树: 不抛, 原样留下
    assert tb._clear_tree(root, deadline) is False
    assert (root / "locked" / "inner.txt").exists() and (root / "locked").is_dir(), "读不进去的子树原样跳过"
    assert not (root / "open").exists() and not (root / "b.txt").exists(), "同树其余照删"


def test_clear_tree_rereads_dir_after_clearing_readonly(tmp_path, monkeypatch):
    """列目录第一次被挡(PermissionError): 清该目录的只读位后重读成功, 子项随后被删。

    与平台无关的打桩验法: 真只读位在 Windows 上不挡列目录, Linux CI 又以 root 跑(权限检查被绕过), 这条分支
    在两边都不会自然走到 —— 只能钉出来, 否则非 root 的 POSIX 开发机上只读子树每轮都被跳过、永久残留。
    """
    root = tmp_path / "tree"
    sub = root / "ro-dir"
    sub.mkdir(parents=True)
    (sub / "inner.txt").write_text("x", encoding="ascii")
    (root / "b.txt").write_text("y", encoding="ascii")
    real_scandir = os.scandir
    denied = {"left": 1}

    def flaky_scandir(path=".", *args, **kwargs):
        if os.fspath(path) == str(sub) and denied["left"] > 0:
            denied["left"] -= 1
            raise PermissionError(13, "access denied")
        return real_scandir(path, *args, **kwargs)

    monkeypatch.setattr(os, "scandir", flaky_scandir)
    cleared: list[str] = []
    real_clear_readonly = tb._clear_readonly
    monkeypatch.setattr(tb, "_clear_readonly", lambda p: (cleared.append(os.fspath(p)), real_clear_readonly(p)))

    assert tb._clear_tree(root, tb._now() + tb.CLEAR_TIME_LIMIT) is True

    assert cleared == [str(sub)], "第一次被挡后必须清「该目录」的只读位, 再重读一次"
    assert denied["left"] == 0 and not root.exists(), "重读成功: 子项与整棵树删净"


def test_retry_after_readonly_clears_flag_and_retries_func(tmp_path, monkeypatch):
    """回调本体(传真 os.unlink / os.rmdir): 先清失败项与其父目录的只读位, 再重试; 只读位在重试之前就已清掉。"""
    parent = tmp_path / "sub"
    parent.mkdir()
    ro = parent / "ro.txt"
    ro.write_text("x", encoding="ascii")
    os.chmod(ro, stat.S_IREAD)
    os.chmod(parent, stat.S_IREAD)  # 只读父目录: POSIX 下 0o400 无 w+x, unlink 子项必 EACCES
    calls: list[str] = []
    real_unlink = os.unlink

    def checked_unlink(p, *args, **kwargs):
        calls.append(os.fspath(p))
        assert os.stat(p).st_mode & stat.S_IWRITE, "重试前必须已清失败项只读位"
        assert os.stat(parent).st_mode & stat.S_IWRITE, "重试前必须已清父目录只读位(POSIX 删子项需父目录 w+x)"
        return real_unlink(p, *args, **kwargs)

    monkeypatch.setattr(os, "unlink", checked_unlink)

    tb._retry_after_readonly(os.unlink, str(ro), PermissionError("denied"))

    assert calls == [str(ro)], "原调用被重试一次"
    assert not ro.exists()

    # rmdir 同理: 删不了子目录时, 重试之前父目录的只读位已清掉
    ro_parent = tmp_path / "ro-parent"
    child = ro_parent / "child"
    child.mkdir(parents=True)
    os.chmod(ro_parent, stat.S_IREAD | stat.S_IXUSR)
    calls.clear()
    real_rmdir = os.rmdir

    def checked_rmdir(p, *args, **kwargs):
        calls.append(os.fspath(p))
        assert os.stat(ro_parent).st_mode & stat.S_IWRITE, "重试前必须已清父目录只读位(POSIX 删子目录需父目录 w+x)"
        return real_rmdir(p, *args, **kwargs)

    monkeypatch.setattr(os, "rmdir", checked_rmdir)

    tb._retry_after_readonly(os.rmdir, str(child), PermissionError("denied"))

    assert calls == [str(child)] and not child.exists()

    # _clear_readonly 本体对一个 0o400 目录: 清位后同时带 S_IWRITE 与 S_IRWXU(POSIX 删子项要 w+x, 只补 S_IWRITE
    # 的 0o600 仍删不动子文件; Windows 只认只读位, 多送位无影响)
    ro_dir = tmp_path / "ro-dir"
    (ro_dir / "child").mkdir(parents=True)
    os.chmod(ro_dir, 0o400)
    assert not (os.stat(ro_dir).st_mode & stat.S_IWRITE), "前置: 目录确已只读"

    tb._clear_readonly(str(ro_dir))

    mode = os.stat(ro_dir).st_mode
    assert mode & stat.S_IWRITE and mode & stat.S_IRWXU, "清位后属主 rwx 齐备(oct: %o)" % (mode & 0o777)


def _try_symlink(target: Path, link: Path, *, target_is_directory=False) -> bool:
    """尽力建符号链接并复核(少数重定向层会假成功: 不抛异常但建不出链接); 建不出返回 False 并清掉残留。"""
    try:
        os.symlink(target, link, target_is_directory=target_is_directory)
    except (OSError, NotImplementedError, AttributeError):
        return False
    if os.path.islink(link):
        return True
    if link.is_dir():
        shutil.rmtree(link, ignore_errors=True)
    elif link.exists():
        link.unlink()
    return False


def _symlink_or_skip(target: Path, link: Path) -> None:
    """本进程建不出符号链接时 skip(环境能力缺失不是代码缺陷)。"""
    if not _try_symlink(target, link):
        pytest.skip("本进程建不出符号链接(如 Windows 非特权缺 SeCreateSymbolicLinkPrivilege)")


def test_retry_after_readonly_ignores_other_funcs_and_links(tmp_path):
    """unlink / rmdir 以外的 func 不重试也不清只读; 链接条目不碰(chmod 会顺着链接改到树外文件的权限)。"""
    ro = tmp_path / "ro.txt"
    ro.write_text("x", encoding="ascii")
    os.chmod(ro, stat.S_IREAD)
    calls: list[str] = []
    tb._retry_after_readonly(calls.append, str(ro), PermissionError("denied"))
    assert calls == [] and ro.exists() and not (os.stat(ro).st_mode & stat.S_IWRITE), "别的 func 不是只读问题: 不动它"

    outside = tmp_path / "outside" / "ro.txt"
    outside.parent.mkdir()
    outside.write_text("keep", encoding="ascii")
    os.chmod(outside, stat.S_IREAD)
    link = tmp_path / "link-to-outside"
    _symlink_or_skip(outside, link)

    tb._retry_after_readonly(os.unlink, str(link), PermissionError("denied"))

    assert os.path.islink(link), "链接条目不动(不清只读也不删), 交给 _remove_entry 的链接分支"
    assert not (os.stat(outside).st_mode & stat.S_IWRITE), "树外只读文件的 mode 不变"


def test_clear_tree_does_not_follow_links_out_of_tree(tmp_path):
    """树内符号链接 / 目录符号链接 / junction 指向树外只读文件: 只删链接本身, 树删净, 树外字节与 mode 不变。"""
    outside = tmp_path / "outside"
    outside.mkdir()
    ro = outside / "ro.txt"
    ro.write_text("keep", encoding="ascii")
    os.chmod(ro, stat.S_IREAD)
    tree = tmp_path / "tree"
    (tree / "sub").mkdir(parents=True)
    (tree / "sub" / "f.txt").write_text("x", encoding="ascii")
    (tree / "sub" / "ro.txt").write_text("y", encoding="ascii")
    os.chmod(tree / "sub" / "ro.txt", stat.S_IREAD)
    kinds = []
    if _try_symlink(ro, tree / "sub" / "link-to-outside-file"):
        kinds.append("file-symlink")
    if _try_symlink(outside, tree / "dirlink-to-outside", target_is_directory=True):
        kinds.append("dir-symlink")
    if os.name == "nt":
        junction = tree / "junction-to-outside"
        made = subprocess.run(["cmd", "/c", "mklink", "/J", str(junction), str(outside)], capture_output=True)
        if made.returncode == 0:
            kinds.append("junction")
    assert kinds, "至少要验到一种链接"

    assert tb._clear_tree(tree, tb._now() + tb.CLEAR_TIME_LIMIT) is True

    assert not tree.exists(), "树(含只读文件与链接条目)删净"
    assert ro.read_text(encoding="ascii") == "keep", "树外文件一个字节不碰"
    assert not (os.stat(ro).st_mode & stat.S_IWRITE), "树外只读文件的 mode 不变(chmod 没顺着链接改过去)"
    assert sorted(p.name for p in outside.iterdir()) == ["ro.txt"], "树外目录没被顺着链接清空"


def _swap_dir_for_link(target: Path, victim: Path) -> str | None:
    """把 victim 这个真目录换成指向 target 的链接, 返回链接类型; 本机建不出链接返回 None。"""
    if os.path.lexists(victim):
        shutil.rmtree(victim)
    if os.name == "nt":
        made = subprocess.run(["cmd", "/c", "mklink", "/J", str(victim), str(target)], capture_output=True)
        return "junction" if made.returncode == 0 else None
    try:
        os.symlink(target, victim, target_is_directory=True)
    except (OSError, NotImplementedError):
        return None
    return "dir-symlink"


def test_clear_tree_does_not_descend_when_dir_swapped_for_link(tmp_path, monkeypatch):
    """判完是真目录、去列目录的途中它被换成指向树外的链接: 清单作废, 只摘链接本身, 树外一个字节不动。

    树外文件与被换走的目录里的文件同名 —— 顺着清单走下去删到的正是它, 所以这条能抓住「列完不核身份」。
    """
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "decoy.txt").write_text("outside", encoding="ascii")
    tree = tmp_path / "tree"
    victim = tree / "victim"
    victim.mkdir(parents=True)
    (victim / "decoy.txt").write_text("inside", encoding="ascii")
    (tree / "b.txt").write_text("b", encoding="ascii")
    real_scandir = os.scandir
    link = {}
    swapping = {"now": False}

    def scandir_then_swap(path=".", *args, **kwargs):
        if swapping["now"] or os.fspath(path) != str(victim):
            return real_scandir(path, *args, **kwargs)  # 调包动作自己要用的 scandir 不拦

        it = real_scandir(path, *args, **kwargs)

        class _ListThenSwap:
            def __enter__(self):
                it.__enter__()
                return self

            def __exit__(self, *exc):
                it.__exit__(*exc)
                swapping["now"] = True
                try:
                    link["kind"] = _swap_dir_for_link(outside, victim)  # 清单到手之后、递归之前: 调包
                finally:
                    swapping["now"] = False
                return False

            def __iter__(self):
                return iter(it)

        return _ListThenSwap()

    monkeypatch.setattr(os, "scandir", scandir_then_swap)

    assert tb._clear_tree(tree, tb._now() + tb.CLEAR_TIME_LIMIT) is True

    if link.get("kind") is None:
        pytest.skip("本机建不出指向目录的链接, 验不到调包分支")
    assert (outside / "decoy.txt").read_text(encoding="ascii") == "outside", "树外同名文件一个字节不动"
    assert sorted(p.name for p in outside.iterdir()) == ["decoy.txt"], "树外目录没被顺着链接清空"
    assert not tree.exists() and not victim.exists(), f"只摘了链接本身({link['kind']}), 整棵树删净"


def test_clear_tree_skips_readonly_clear_when_dir_swapped_after_scandir_error(tmp_path, monkeypatch):
    """首次列目录抛 PermissionError 时目录已被换成指向树外只读目标的链接: 先核身份, 不清只读位(否则 chmod 顺着
    链接改到树外), 只摘链接本身。"""
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "decoy.txt").write_text("outside", encoding="ascii")
    os.chmod(outside, stat.S_IREAD | stat.S_IXUSR)  # 树外只读目录: 顺着链接 chmod 会改到它
    tree = tmp_path / "tree"
    victim = tree / "victim"
    victim.mkdir(parents=True)
    (victim / "inner.txt").write_text("inside", encoding="ascii")
    real_scandir = os.scandir
    link = {}
    swapping = {"now": False}

    def scandir_swap_then_deny(path=".", *args, **kwargs):
        if swapping["now"] or os.fspath(path) != str(victim):
            return real_scandir(path, *args, **kwargs)
        swapping["now"] = True
        try:
            link["kind"] = _swap_dir_for_link(outside, victim)
        finally:
            swapping["now"] = False
        raise PermissionError(13, "access denied")

    cleared: list[str] = []
    real_clear_readonly = tb._clear_readonly

    def spy_clear_readonly(p):
        cleared.append(os.fspath(p))
        real_clear_readonly(p)

    monkeypatch.setattr(os, "scandir", scandir_swap_then_deny)
    monkeypatch.setattr(tb, "_clear_readonly", spy_clear_readonly)

    assert tb._clear_tree(tree, tb._now() + tb.CLEAR_TIME_LIMIT) is True

    if link.get("kind") is None:
        pytest.skip("本机建不出指向目录的链接, 验不到调包分支")
    assert cleared == [], "已换成链接就不许清只读位(chmod 会顺着链接改到树外)"
    assert os.stat(outside).st_mode & stat.S_IWRITE == 0, "树外目录的只读位不变"
    assert (outside / "decoy.txt").read_text(encoding="ascii") == "outside", "树外文件一个字节不动"
    assert not tree.exists() and not victim.exists(), f"只摘了链接本身({link['kind']}), 整棵树删净"


def test_clear_tree_stops_descending_when_parent_swapped_during_child_unlink(tmp_path, monkeypatch):
    """清子项的途中(删完第一个子项之后)父目录被换成指向树外的链接: 下一个子项之前重核父目录身份, 停止下钻、只摘
    链接本身 —— 否则沿链接会把树外同名文件当普通文件删掉。"""
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "b.txt").write_text("outside", encoding="ascii")
    tree = tmp_path / "tree"
    victim = tree / "victim"
    victim.mkdir(parents=True)
    (victim / "a.txt").write_text("a", encoding="ascii")
    (victim / "b.txt").write_text("b", encoding="ascii")
    real_unlink = os.unlink
    link = {}
    guard = {"now": False}

    def unlink_then_swap(path, *args, **kwargs):
        # 删掉 victim 里第一个子项之后就把 victim 换成指向树外的链接(下一个子项之前必须重核父目录身份)
        if not guard["now"] and not link and os.path.dirname(os.fspath(path)) == str(victim):
            res = real_unlink(path, *args, **kwargs)
            guard["now"] = True
            try:
                link["kind"] = _swap_dir_for_link(outside, victim)
            finally:
                guard["now"] = False
            return res
        return real_unlink(path, *args, **kwargs)

    monkeypatch.setattr(os, "unlink", unlink_then_swap)

    assert tb._clear_tree(tree, tb._now() + tb.CLEAR_TIME_LIMIT) is True

    if link.get("kind") is None:
        pytest.skip("本机建不出指向目录的链接, 验不到调包分支")
    assert (outside / "b.txt").read_text(encoding="ascii") == "outside", "树外同名文件不许被沿链接删掉"
    assert sorted(p.name for p in outside.iterdir()) == ["b.txt"], "树外目录没被顺着链接清空"
    assert not tree.exists() and not victim.exists(), f"只摘了链接本身({link['kind']}), 整棵树删净"


def test_clear_tree_removes_swapped_link_before_rmdir(tmp_path, monkeypatch):
    """清完唯一子项、rmdir 之前父目录被换成指向树外只读文件的链接: 核身份认出链接, 只摘链接本身, 不 rmdir 树外。"""
    outside = tmp_path / "outside"
    outside.mkdir()
    ro = outside / "ro.txt"
    ro.write_text("outside", encoding="ascii")
    os.chmod(ro, stat.S_IREAD)
    tree = tmp_path / "tree"
    victim = tree / "victim"
    victim.mkdir(parents=True)
    (victim / "only.txt").write_text("only", encoding="ascii")
    real_unlink = os.unlink
    link = {}
    guard = {"now": False}

    def unlink_then_swap(path, *args, **kwargs):
        if not guard["now"] and os.fspath(path) == str(victim / "only.txt"):
            res = real_unlink(path, *args, **kwargs)
            guard["now"] = True
            try:
                shutil.rmtree(victim)  # 空目录, 腾出名字
                if _try_symlink(ro, victim):
                    link["kind"] = "file-symlink"
                else:
                    link["kind"] = _swap_dir_for_link(outside, victim)
            finally:
                guard["now"] = False
            return res
        return real_unlink(path, *args, **kwargs)

    monkeypatch.setattr(os, "unlink", unlink_then_swap)

    assert tb._clear_tree(tree, tb._now() + tb.CLEAR_TIME_LIMIT) is True

    if link.get("kind") is None:
        pytest.skip("本机建不出指向目标的链接, 验不到调包分支")
    assert ro.read_text(encoding="ascii") == "outside", "树外只读文件一个字节不动"
    assert os.stat(ro).st_mode & stat.S_IWRITE == 0, "树外只读文件 mode 不变"
    assert not tree.exists() and not victim.exists(), f"只摘了链接本身({link['kind']}), 整棵树删净"


def test_acquire_instance_root_survives_staging_clear_failure(tmp_path, monkeypatch):
    """自举层端到端: 清暂存时抛出非 OSError 的异常(实现缺陷类), 自举仍照常交出实例根(残骸留原地, 下一轮再清)。"""
    base = _fake_base(tmp_path, monkeypatch)
    d = base / HASH8
    d.mkdir()
    (d / "old.txt").write_text("x", encoding="ascii")
    (d / tb.OWNER_MARK).write_text(_dead_mark(), encoding="utf-8")
    _only_these_alive(monkeypatch, os.getpid())
    _no_sleep(monkeypatch)

    def boom(path, deadline):
        raise RuntimeError("bug in clear")

    monkeypatch.setattr(tb, "_clear_tree", boom)  # 改名抢到的暂存正要清空
    _fresh(monkeypatch)

    root = tb._acquire_instance_root(argv=[])

    assert root == d and tb._read_mark(d)["pid"] == str(os.getpid())
    assert os.environ["TMPDIR"] == str(root)
    assert (base / tb._staging_name(HASH8, os.getpid()) / "old.txt").exists(), "残骸留原地, 下一轮再清"


# ---- 结构守卫: 后台 worker 已删净 / 排障参数只注册一次 ----


def test_no_background_reap_worker_left():
    """D20: 后台删除 worker 整套(spawn / 脱离参数 / 年龄阈值)已删净, 模块不再引用 subprocess。"""
    gone = (
        "reap_stale",
        "reap_candidates",
        "claim_and_spawn",
        "reap_worker",
        "_spawn_worker",
        "_spawn_kwargs",
        "_worker_command",
        "_force_rmtree",
        "CLEAN_AGE_HOURS",
        "RANK_EVICT_MIN_AGE_HOURS",
        "KEEP_EXISTING_ROOTS",
        "CLAIM_MARK",
        "_WORKER_PROCS",
        "_WORKER_CODE",
    )
    assert [name for name in gone if hasattr(tb, name)] == [], "异步回收的接缝还在, 会被误用回来"
    src = Path(tb.__file__).read_text(encoding="utf-8")
    for needle in ("import subprocess", "DETACHED_PROCESS", "start_new_session", "Popen"):
        assert needle not in src, needle


def test_root_conftest_registers_aq_tmp_dir_option():
    """排障参数只由 tests/conftest.py 注册一次, 名字取模块常量; tests/unit/conftest.py 不重复注册。"""
    option = tb.AQ_TMP_DIR_OPTION
    assert option == "--aq-tmp-dir", "参数名是对外契约(计划 D22), 改名须连文档一起改"
    root_tree = ast.parse((REPO / "tests" / "conftest.py").read_text(encoding="utf-8"))
    addoption = next(
        (n for n in root_tree.body if isinstance(n, ast.FunctionDef) and n.name == "pytest_addoption"), None
    )
    assert addoption is not None, "tests/conftest.py 缺 pytest_addoption: pytest 不认 --aq-tmp-dir, 带参数即用法错误"
    first_args = [
        n.args[0] for n in ast.walk(addoption)
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr == "addoption" and n.args
    ]
    assert any(
        (isinstance(a, ast.Constant) and a.value == option) or
        (isinstance(a, ast.Attribute) and a.attr == "AQ_TMP_DIR_OPTION") for a in first_args
    ), "注册的参数名必须取 _tmp_bootstrap.AQ_TMP_DIR_OPTION(或与它同字面)"
    unit_tree = ast.parse((REPO / "tests" / "unit" / "conftest.py").read_text(encoding="utf-8"))
    assert not any(
        isinstance(n, ast.FunctionDef) and n.name == "pytest_addoption" for n in unit_tree.body
    ), "两处都注册 pytest 会报 option names already added"
