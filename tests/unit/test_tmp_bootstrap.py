r"""_tmp_bootstrap 自举的回归阵(计划 26-11-02-0657; 残留清扫判据改写按计划 26-12-19-0719 D1-D5)。

防三件事:
1. 候选根字面量散落 —— TMP_ROOT_CANDIDATES 必须全局唯一, 别处不得复制盘符/标记;
2. 探测/外部值自愈/幂等的核心行为漂移(本进程内可验幂等口、标记判定与外部 TMPDIR 吞并;
   锁的端到端已在本计划实施记录里实测, 这里留进程级用例);
3. 残留清扫判据漂移(计划 26-12-19-0719): 既存根只留最近 2 个(含即将创建的当前根合计 3),
   删除候选 =（(名次 > 2 且 龄 >= 1h 宽限) 或 龄 >= 12h）且 pid 已死, 改名为占坑后 spawn 后台
   worker 删除(真起 python -c, 不只子串断言); 在 Windows 上只读文件会令旧
   shutil.rmtree(ignore_errors=True) 静默失败 ⇒ 永久残留。

## 测试计划
- test_candidates_single_source: 候选根字面量全仓库唯一, 不得复制到第二处
- test_candidates_order_is_r_h_system: 固定顺序 R→H→系统 temp 回落(None); 映射盘共享(Z:\R)不得入候选
- test_bootstrap_mark_recognition: 路径含标记即自举值, 平台绝对外部路径样本不算(Win 盘符路径 / POSIX /var 系)
- test_external_tmpdir_swallowed_with_warning: 外部 TMPDIR ⇒ 不 rc=4, stderr [WARN] + 原值, 自举接管
- test_idempotent_bootstrap_value_accepted: 继承的自举值幂等复用, 不重探测
- test_lock_zombie_dual_condition: 僵尸判定 —— pid 死 / pid 活但 CreateTime 不符
- test_retarget_cov_data_file: coverage 改 _filename 保后缀, combining 改 data_file, 未自举时 no-op
- test_reap_candidates_skips_entry_removed_between_is_dir_and_stat: is_dir 后 stat 前目录被并发删除, 跳过不抛
- test_reap_candidates_overlapping_cleaners_do_not_break_collection: 两个选名单调用重叠, 后到者不抛异常
- test_reap_candidates_propagates_other_stat_errors: 权限等非 FileNotFoundError 仍上抛, 异常收口不过宽
- test_reap_candidates_keeps_top_two_within_age: 前 2 名且未满 12h 保留(既存只留 2 个, 当前根预占第 3 名额)
- test_reap_candidates_picks_third_rank_after_1h_grace: 第 3 名满 1h 宽限即入选(不等 12h), 未满宽限不动; 选名单不动盘
- test_reap_candidates_picks_aged_top_rank: 前 2 名满了 12h 也入选(年龄上限取严)
- test_reap_candidates_tie_breaks_by_name: 同 mtime 并列时按目录名定名次, 结果确定
- test_reap_candidates_skips_alive_pid: 内嵌 pid 活着永不入选(再老也不动), 且照样占同组名次名额
- test_reap_candidates_ignores_malformed_entries: 形制不匹配的目录/形制匹配的普通文件均不碰
- test_reap_candidates_picks_claim_leftover: 占坑残骸 .deleting-<claimpid> 在 claim pid 死且龄达阈值时入选, 未达/claim 活不入选
- test_reap_candidates_quota_counts_upcoming_current_root: 同组既存根只留 2 个, 含即将创建的当前根合计 3; 分组按 hash8 互不干扰; 占坑残骸不占名次名额
- test_worker_command_and_detach_kwargs: worker 命令行走 python -c 引导同模块(多路径全落同一命令行尾部); 脱离参数 Win DETACHED_PROCESS+新进程组 / POSIX start_new_session
- test_worker_command_runs_real_subprocess_and_cleans_readonly_tree: 真起 python -c 跑 _WORKER_CODE: rc==0 且只读文件/子目录的占坑名目录被删净; 守阵自身 spawn 从 sidefx 台账剔除
- test_spawn_worker_real_seam_appends_while_dir_survives: 真调 _spawn_worker(不 monkeypatch 接缝): 不抛、进程入表、返回后第一句断言目录仍在(不与 worker 竞速), 随后目录最终消失; 同例钉 spawn 前剔除已退出项
- test_worker_deletes_tree_with_readonly_file_and_dir: 真只读文件与只读子目录被 worker 清干净(旧 ignore_errors 根因回验)
- test_worker_leaves_undeletable_tree_quietly: 删不掉时 worker 恒返回 0、不打印不记盘, 目录留原地等下轮(D4)
- test_retry_after_readonly_clears_flag_and_retries_func: onexc 回调先清失败项**与其父目录**的只读位再重试 func(只清自身在 POSIX 上删不动只读子目录; 不被整体 monkeypatch 绕过)
- test_reap_stale_claims_and_spawns_without_waiting: 选名单 → 改名占坑 → 假 spawn 接缝收到占坑路径; 两组各 1 根候选同时入选也只 spawn 1 次、命令行带全部占坑路径(D3); 目录尚未删除(自举不等删除); 空名单一根不 spawn 且 reap_worker()/[] 返回 0
- test_reap_stale_skips_candidate_when_rename_fails: 改名占坑失败即跳过该项, 其余照常占坑并 spawn
- test_reap_stale_survives_spawn_failure: spawn 抛异常不影响本轮, 占坑残骸留原地等下轮(D5)
- test_acquire_instance_root_survives_reap_failure: 自举层端到端: 清扫/spawn 失败仍正常交出实例根
"""
from __future__ import annotations

import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

import _tmp_bootstrap as tb

REPO = Path(__file__).resolve().parent.parent.parent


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
    r"""固定顺序 R→H→系统回落(None), 与用户拍板口径一致(26-11-28: 映射盘共享 Z:\R 不得入候选)。"""
    cands = list(tb.TMP_ROOT_CANDIDATES)
    assert cands[0][0] == "R:\\" and cands[1][0] == "H:\\"
    assert cands[-1][0] is None, "最后一级必须是系统 temp 回落(None)"
    assert not any(c[0] and str(c[0]).upper().startswith("Z:")
                   for c in cands), ("Z: 是映射盘(VMware HGFS), realpath 会解析成 UNC ⇒ 卷语义用例成片假红 —— 不得入候选(26-11-28 撤回实证)")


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
    """外部 TMPDIR(不含标记)→ 不再 SystemExit(4): 响亮警告后清掉外部值, 自举接管(拍板 D2)。

    红→绿: 旧实现在此直接 SystemExit(4), 本用例不包 pytest.raises, 必然红。
    """
    external = _external_tmp_samples()[0] + "-not-marked"
    base = tmp_path / tb.BOOTSTRAP_MARK  # 不复制候选根字面量, 只钉在 tmp_path 下
    base.mkdir()
    monkeypatch.setattr(tb, "_INSTANCE_ROOT", None)
    monkeypatch.setenv("TMPDIR", external)
    monkeypatch.setenv("COVERAGE_FILE", "sentinel-cov")  # setdefault 既有值不改, 也不污染全局
    monkeypatch.setattr(tb, "_pick_root", lambda: base)
    monkeypatch.setattr(tempfile, "tempdir", None)  # gettempdir 会缓存, 退出用例后由 monkeypatch 还原

    root = tb._acquire_instance_root()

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
    """含标记的 TMPDIR(继承自举值, xdist worker/嵌套 pytest 场景)→ 幂等复用不重探测。"""
    monkeypatch.setattr(tb, "_INSTANCE_ROOT", None)
    marked = os.environ["TMPDIR"]  # 本进程已被自举接管, 即合法样本
    monkeypatch.setenv("TMPDIR", marked)
    assert tb._acquire_instance_root() == Path(marked)


def test_lock_zombie_dual_condition(tmp_path):
    """僵尸判定: pid 死 → 僵尸; pid 活 + CreateTime 不符 → 僵尸(PID 复用)。"""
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


def _stale_instance_dir(base: Path) -> Path:
    """造一个满龄且内嵌已死 pid 的实例根(名次之外靠年龄入选的那类)。"""
    d = base / "deadbeef-99999999-abc123"
    d.mkdir()
    old = time.time() - (tb.CLEAN_AGE_HOURS + 1) * 3600
    os.utime(d, (old, old))
    return d


def test_reap_candidates_skips_entry_removed_between_is_dir_and_stat(tmp_path, monkeypatch):
    """确定性竞态: is_dir 返回 True 后另一清理者删目录, stat 抛 FileNotFoundError 应被跳过。"""
    base = tmp_path / "auto-qb-tests"
    base.mkdir()
    stale = _stale_instance_dir(base)
    monkeypatch.setattr(tb, "_pid_alive", lambda pid: False)

    real_is_dir, real_stat = Path.is_dir, Path.stat

    def is_dir_before_race(self):
        if self == stale:
            return True  # 钉住 is_dir 的结果, 模拟检查已完成
        return real_is_dir(self)

    def stat_after_removal(self, *args, **kwargs):
        if self == stale:
            shutil.rmtree(self, ignore_errors=True)  # 另一清理者在窗口内删真实目录
        return real_stat(self, *args, **kwargs)

    monkeypatch.setattr(Path, "is_dir", is_dir_before_race)
    monkeypatch.setattr(Path, "stat", stat_after_removal)

    assert tb.reap_candidates(base) == []


def test_reap_candidates_overlapping_cleaners_do_not_break_collection(tmp_path, monkeypatch):
    """两次并发选名单重叠: 先到者停在 stat 前, 后到者删掉同目录, 先到者恢复后不得抛异常。"""
    base = tmp_path / "auto-qb-tests"
    base.mkdir()
    stale = _stale_instance_dir(base)
    monkeypatch.setattr(tb, "_pid_alive", lambda pid: False)

    at_stat = threading.Event()
    let_go = threading.Event()
    real_is_dir, real_stat = Path.is_dir, Path.stat
    outcome: dict[str, object] = {}

    def is_dir_stays_true(self):
        if self == stale and not at_stat.is_set():
            return True
        return real_is_dir(self)

    def stat_pauses_first_cleaner(self, *args, **kwargs):
        if self == stale and threading.current_thread() is first:
            at_stat.set()
            assert let_go.wait(5), "first cleaner was never released"
        return real_stat(self, *args, **kwargs)

    def run_cleaner(key):
        try:
            got = tb.reap_candidates(base)
            outcome[key] = got
            if key == "second":
                # 新架构下删除者在占坑后的后台 worker 里(选名单本身不删); 这里同步模拟它删净,
                # 以造出「先到者停在 stat 前、目录已被别人删掉」的那个窗口。
                for d in got:
                    shutil.rmtree(d, ignore_errors=True)
        except BaseException as exc:  # 线程内异常不会自动让 pytest 失败, 显式带出来
            outcome[key] = exc

    monkeypatch.setattr(Path, "is_dir", is_dir_stays_true)
    monkeypatch.setattr(Path, "stat", stat_pauses_first_cleaner)

    first = threading.Thread(target=run_cleaner, args=("first", ))
    first.start()
    assert at_stat.wait(5), "first cleaner never reached stat"
    second = threading.Thread(target=run_cleaner, args=("second", ))
    second.start()
    second.join(timeout=5)
    assert not second.is_alive(), "second cleaner hung"
    let_go.set()
    first.join(timeout=5)
    assert not first.is_alive(), "first cleaner hung"

    assert not isinstance(outcome.get("first"), BaseException), outcome
    assert outcome["first"] == []
    assert [p.name for p in outcome["second"]] == [stale.name]


def test_reap_candidates_propagates_other_stat_errors(tmp_path, monkeypatch):
    """异常收口只覆盖竞态: 权限等真实 OSError 仍上抛, 不被静默跳过。"""
    base = tmp_path / "auto-qb-tests"
    base.mkdir()
    stale = _stale_instance_dir(base)
    monkeypatch.setattr(tb, "_pid_alive", lambda pid: False)

    real_is_dir, real_stat = Path.is_dir, Path.stat

    def is_dir_before_error(self):
        if self == stale:
            return True
        return real_is_dir(self)

    def stat_denied(self, *args, **kwargs):
        if self == stale:
            raise PermissionError(f"denied: {self}")
        return real_stat(self, *args, **kwargs)

    monkeypatch.setattr(Path, "is_dir", is_dir_before_error)
    monkeypatch.setattr(Path, "stat", stat_denied)

    with pytest.raises(PermissionError):
        tb.reap_candidates(base)


# ---- 残留清单选股判据(计划 26-12-19-0719 D1/D2/D5) ----


def _mk_root(base: Path, pid: int, *, age_hours: float, hash8: str = "abc12345", rand6: str = "abc123") -> Path:
    """造一个形制匹配的实例根, mtime 按给定根龄倒推(age 越小越新)。"""
    d = base / f"{hash8}-{pid}-{rand6}"
    d.mkdir()
    ts = time.time() - age_hours * 3600
    os.utime(d, (ts, ts))
    return d


def _mk_stub(
    base: Path,
    root_pid: int,
    claim_pid: int,
    *,
    age_hours: float,
    hash8: str = "abc12345",
    rand6: str = "abc123"
) -> Path:
    """造一个占坑残骸 <name>.deleting-<claimpid>(D5)。"""
    d = base / f"{hash8}-{root_pid}-{rand6}{tb.CLAIM_MARK}{claim_pid}"
    d.mkdir()
    ts = time.time() - age_hours * 3600
    os.utime(d, (ts, ts))
    return d


def test_reap_candidates_keeps_top_two_within_age(tmp_path, monkeypatch):
    """前 2 名且未满 12h: 保留(当前运行根清扫后才创建, 预先占掉第 3 个名额)。"""
    base = tmp_path / "auto-qb-tests"
    base.mkdir()
    monkeypatch.setattr(tb, "_pid_alive", lambda pid: False)
    _mk_root(base, 111, age_hours=1.0, rand6="aaa111")
    _mk_root(base, 112, age_hours=2.0, rand6="bbb222")
    assert tb.reap_candidates(base) == []


def test_reap_candidates_picks_third_rank_after_1h_grace(tmp_path, monkeypatch):
    """第 3 名满 1h 宽限即入选(不等 12h); 未满宽限的第 3 名不动(防父进程刚死就清掉它在写的根)。"""
    base = tmp_path / "auto-qb-tests"
    base.mkdir()
    monkeypatch.setattr(tb, "_pid_alive", lambda pid: False)
    newest = _mk_root(base, 121, age_hours=2.0, rand6="aaa111")
    second = _mk_root(base, 122, age_hours=3.0, rand6="bbb222")
    third = _mk_root(base, 123, age_hours=4.0, rand6="ccc333")
    for i, age in enumerate((0.1, 0.2, 0.3)):  # 另一 clone 组: 第 3 名才 0.3h < 宽限 ⇒ 一根不选
        _mk_root(base, 150 + i, age_hours=age, hash8="bbbb2222", rand6=f"ddd{i}dd")
    assert [p.name for p in tb.reap_candidates(base)] == [third.name]
    assert third.is_dir(), "只挑名单不动盘(s1 判据)"
    assert newest.is_dir() and second.is_dir()


def test_reap_candidates_picks_aged_top_rank(tmp_path, monkeypatch):
    """前 2 名满了 12h 也入选(年龄上限取严: 久远的留着没用)。"""
    base = tmp_path / "auto-qb-tests"
    base.mkdir()
    monkeypatch.setattr(tb, "_pid_alive", lambda pid: False)
    top = _mk_root(base, 131, age_hours=tb.CLEAN_AGE_HOURS + 1, rand6="aaa111")
    second = _mk_root(base, 132, age_hours=tb.CLEAN_AGE_HOURS + 18, rand6="bbb222")
    assert sorted(p.name for p in tb.reap_candidates(base)) == sorted([top.name, second.name])
    assert top.is_dir() and second.is_dir(), "只挑名单不动盘(s1 判据)"


def test_reap_candidates_tie_breaks_by_name(tmp_path, monkeypatch):
    """同 mtime 并列时按目录名定名次(结果确定, 不依赖 iterdir 顺序)。"""
    base = tmp_path / "auto-qb-tests"
    base.mkdir()
    monkeypatch.setattr(tb, "_pid_alive", lambda pid: False)
    roots = [_mk_root(base, 140 + i, age_hours=1.0, rand6=r) for i, r in enumerate(("aaa111", "bbb222", "ccc333"))]
    ts = time.time() - 3600
    for r in roots:
        os.utime(r, (ts, ts))  # 三者 mtime 抖成同一个值
    assert [p.name for p in tb.reap_candidates(base)] == [roots[2].name]


def test_reap_candidates_skips_alive_pid(tmp_path, monkeypatch):
    """内嵌 pid 活着永不入选(再老、名次再靠后也不动); 它照样占同组名次名额(否则保留数会变 4)。"""
    base = tmp_path / "auto-qb-tests"
    base.mkdir()
    monkeypatch.setattr(tb, "_pid_alive", lambda pid: pid in {4242})
    alive_newest = _mk_root(base, 4242, age_hours=0.5, rand6="aaa111")  # 名次 1(活着)
    _mk_root(base, 4243, age_hours=1.0, rand6="bbb222")  # 名次 2 → 保留
    dead_third = _mk_root(base, 4244, age_hours=2.0, rand6="ccc333")  # 名次 3 → 入选
    # 另一 clone 组: 唯一一根 pid 活着且已满 12h(年龄上限命中但活 pid 必跳过)
    alive_aged = _mk_root(base, 4242, age_hours=tb.CLEAN_AGE_HOURS + 6, hash8="bbbb2222", rand6="eee555")

    picked = {p.name for p in tb.reap_candidates(base)}
    assert picked == {dead_third.name}, picked
    assert alive_newest.is_dir() and alive_aged.is_dir()
    assert alive_newest.name not in picked and alive_aged.name not in picked


def test_reap_candidates_ignores_malformed_entries(tmp_path, monkeypatch):
    """形制不匹配的条目不碰; 形制匹配但是普通文件(非目录)也不碰。"""
    base = tmp_path / "auto-qb-tests"
    base.mkdir()
    monkeypatch.setattr(tb, "_pid_alive", lambda pid: False)
    odd_names = (
        "not-a-root",
        "ABC12345-131-abc123",  # hash8 非小写 hex
        "abc12345-131-abc12",  # rand5
        "abc12345-131-abc123.bak",
        "abc12345-131-abc123.deleting-",  # 占坑后缀无 pid
        "abc12345-131-abc123.deleting-x",
        "deadbeef-131-abc123-abc123",  # 多一段
    )
    old = time.time() - (tb.CLEAN_AGE_HOURS + 5) * 3600
    for name in odd_names:
        d = base / name
        d.mkdir()
        os.utime(d, (old, old))
    plain_file = base / "abc12345-132-abc124"  # 形制匹配但不是目录
    plain_file.write_text("x", encoding="ascii")
    os.utime(plain_file, (old, old))

    assert tb.reap_candidates(base) == []
    for name in odd_names:
        assert (base / name).is_dir(), name


def test_reap_candidates_picks_claim_leftover(tmp_path, monkeypatch):
    """占坑残骸(D5): claim pid 已死 且 龄 >= 12h 才入选; 未达年龄 / claim pid 还活着都留原地。"""
    base = tmp_path / "auto-qb-tests"
    base.mkdir()
    monkeypatch.setattr(tb, "_pid_alive", lambda pid: pid in {5555})
    dead_claim_aged = _mk_stub(base, 9999, 7777, age_hours=tb.CLEAN_AGE_HOURS + 1, rand6="aaa111")
    _mk_stub(base, 9999, 7778, age_hours=1.0, rand6="bbb222")  # claim 已死但未满 12h
    _mk_stub(base, 9999, 5555, age_hours=tb.CLEAN_AGE_HOURS + 3, rand6="ccc333")  # claim pid 还活着
    ts = time.time() - (tb.CLEAN_AGE_HOURS + 4) * 3600
    # 叠加后缀: 末节才是 claim pid ⇒ 5555 活/7777 死的那根入选, 节序相反的不入选
    last_dead = base / f"abc12345-9999-abc123{tb.CLAIM_MARK}5555{tb.CLAIM_MARK}7777"
    last_alive = base / f"abc12345-9999-abc123{tb.CLAIM_MARK}7777{tb.CLAIM_MARK}5555"
    for d in (last_dead, last_alive):
        d.mkdir()
        os.utime(d, (ts, ts))

    assert sorted(p.name for p in tb.reap_candidates(base)) == sorted([dead_claim_aged.name, last_dead.name])


def test_reap_candidates_quota_counts_upcoming_current_root(tmp_path, monkeypatch):
    """每 clone 既存根只留最近 2 个(含即将创建的当前根合计 3); 分组按 hash8, 互不干扰。

    顺带钉住: 占坑残骸不占名次名额(已在删的残骸不是可用根) —— 若它吃了名次, 下面的
    既存根名次会被挠一位, 保留数就不再是 2。
    """
    base = tmp_path / "auto-qb-tests"
    base.mkdir()
    monkeypatch.setattr(tb, "_pid_alive", lambda pid: False)
    group_a = [_mk_root(base, 200 + i, age_hours=1.0 + i, hash8="aaaa1111", rand6=f"aaa{i:03d}") for i in range(5)]
    group_b = [_mk_root(base, 300 + i, age_hours=1.0 + i, hash8="bbbb2222", rand6=f"bbb{i:03d}") for i in range(2)]
    # 同组占坑残骸: 最新、claim pid 已死但未满 12h 也不入选; 也不得吃掉名次名额
    stub_fresh = _mk_stub(base, 9999, 8888, age_hours=0.2, hash8="aaaa1111", rand6="ddd888")

    picked = {p.name for p in tb.reap_candidates(base)}
    kept_a = [r.name for r in group_a if r.name not in picked]
    assert picked == {r.name for r in group_a[2:]}, picked
    assert stub_fresh.name not in picked
    assert len(kept_a) == tb.KEEP_EXISTING_ROOTS == 2
    assert len(kept_a) + 1 == 3, "既存保留 2 + 即将创建的当前根 1 = 同组保留总数 3"
    assert all(r.name not in picked for r in group_b), "另一个 clone 的 2 根新鲜根一根都不该被清"


# ---- 异步删除: worker / 占坑改名 / spawn 编排(计划 26-12-19-0719 D3/D4) ----


def _unlock_tree(root: Path) -> None:
    """测试收尾用: 把只读属性放开后删干净(只在本用例断言失败时才会真删东西)。"""
    for p in sorted(root.rglob("*"), reverse=True) + [root]:
        try:
            os.chmod(p, stat.S_IRWXU)
        except OSError:
            pass
    shutil.rmtree(root, ignore_errors=True)


def test_worker_command_and_detach_kwargs():
    """worker 命令行与脱离参数(纯函数): python -c 引导同模块 reap_worker; 平台脱离语义齐备。"""
    cmd = tb._worker_command(["C:/x/y"])
    assert cmd[0] == sys.executable and cmd[1] == "-c"
    assert "reap_worker" in cmd[2] and "sys.path.insert" in cmd[2]
    assert cmd[3] == str(Path(tb.__file__).resolve().parent)
    assert cmd[4:] == ["C:/x/y"]
    multi = tb._worker_command(["C:/a/1", "C:/b/2"])
    assert multi[4:] == ["C:/a/1", "C:/b/2"], "D3: 一轮多根占坑全带进同一条命令行(不拆多次 spawn)"

    kwargs = tb._spawn_kwargs()
    if os.name == "nt":
        flags = kwargs["creationflags"]
        assert flags & 0x00000008, "Windows 必须 DETACHED_PROCESS(脱离控制台)"
        assert flags & 0x00000200, "Windows 必须 CREATE_NEW_PROCESS_GROUP(不被父组 Ctrl-C/taskkill 连坐)"
    else:
        assert kwargs == {"start_new_session": True}


def test_worker_command_runs_real_subprocess_and_cleans_readonly_tree(tmp_path, sidefx_recorder):
    """真起 `python -c` 跑 _WORKER_CODE(不只子串断言): 只读文件+只读子目录的占坑名目录被删净, rc==0。"""
    root = tmp_path / f"abc12345-161-abc123{tb.CLAIM_MARK}161"
    (root / "sub").mkdir(parents=True)
    for p in (root / "ro.txt", root / "sub" / "ro2.txt"):
        p.write_text("x", encoding="ascii")
        os.chmod(p, stat.S_IREAD)
    os.chmod(root / "sub", stat.S_IREAD)
    try:
        done = subprocess.run(tb._worker_command([str(root)]), timeout=30)
        sidefx_recorder.records[:] = [
            r for r in sidefx_recorder.records if r[0] != "POPEN" or str(root) not in list(r[1])
        ]
        assert done.returncode == 0, "worker 引导/退出码坏了 ⇒ D4 下静默零删除"
        assert not root.exists(), "真 worker 没把只读树删净 ⇒ 又回到旧实现的永久残留"
    finally:
        if root.exists():
            _unlock_tree(root)


def test_spawn_worker_real_seam_appends_while_dir_survives(tmp_path, monkeypatch, sidefx_recorder):
    """真调 _spawn_worker(接缝不 monkeypatch): 不抛、进程入表、返回时目录仍在(不等删除), 随后消失。"""
    root = tmp_path / f"abc12345-171-abc123{tb.CLAIM_MARK}171"
    root.mkdir()
    monkeypatch.setattr(tb, "_WORKER_PROCS", [])
    tb._spawn_worker([root])
    assert root.is_dir(), "返回时目录仍在 ⇒ 确实没等删除完成(D3); 紧跟 spawn 返回断言, 不与 worker 删完竞速"
    sidefx_recorder.records[:] = [r for r in sidefx_recorder.records if r[0] != "POPEN" or str(root) not in list(r[1])]
    assert len(tb._WORKER_PROCS) == 1, "新 worker 已入表(持引用防 ResourceWarning)"
    proc = tb._WORKER_PROCS[0]
    assert str(root) in proc.args, "命令行带着占坑目录"
    from clock import wait_until
    try:
        # 短轮询等真 worker 删净(唯一合法等待入口, 超时由下面 finally 兜底)
        assert wait_until(lambda: not root.exists(), timeout=30.0, interval=0.1), "真 worker 30s 内没删掉占坑目录"
        assert proc.wait(timeout=10) == 0
        # spawn 前回收: 已退出的旧项被 poll 剔除(不阻塞等待), 表里只剩新进程
        monkeypatch.setattr(tb.subprocess, "Popen", lambda *a, **k: SimpleNamespace(poll=lambda: 0, wait=lambda t=0: 0))
        tb._spawn_worker([root])
        assert len(tb._WORKER_PROCS) == 1, "已退出的旧 worker 在 spawn 前被剔除"
    finally:
        if root.exists():
            _unlock_tree(root)


def test_worker_deletes_tree_with_readonly_file_and_dir(tmp_path):
    """真只读文件 + 只读子目录被 worker 清干净(旧 ignore_errors 静默失败根因的回归钉)。

    Windows 上只读文件令 shutil.rmtree(ignore_errors=True) 静默删不动 ⇒ 残骸 mtime 仍老、
    pid 仍死 ⇒ 每轮重试每轮失败 ⇒ 永久残留(计划 §02)。本用例要求新判据把它删净。
    """
    root = tmp_path / f"abc12345-141-abc123{tb.CLAIM_MARK}141"
    (root / "sub").mkdir(parents=True)
    ro_file = root / "ro.txt"
    ro_deep = root / "sub" / "ro2.txt"
    ro_file.write_text("x", encoding="ascii")
    ro_deep.write_text("y", encoding="ascii")
    try:
        os.chmod(ro_file, stat.S_IREAD)
        os.chmod(ro_deep, stat.S_IREAD)
        os.chmod(root / "sub", stat.S_IREAD)
        assert tb.reap_worker([str(root)]) == 0
        assert not root.exists(), "只读条目没被清干净 ⇒ 又回到旧实现的永久残留"
    finally:
        if root.exists():
            _unlock_tree(root)


def test_worker_leaves_undeletable_tree_quietly(tmp_path, monkeypatch, capsys):
    """删不掉(占用等 OSError)时: 恒返回 0、不打印不记盘, 目录留原地等下轮重试(D4)。"""
    root = tmp_path / f"abc12345-151-abc123{tb.CLAIM_MARK}151"
    root.mkdir()
    (root / "busy.txt").write_text("x", encoding="ascii")

    def boom(path, *args, **kwargs):
        raise PermissionError(f"in use: {path}")

    monkeypatch.setattr(shutil, "rmtree", boom)
    assert tb.reap_worker([str(root)]) == 0
    assert root.is_dir(), "删不掉就留原地, 由 D5 占坑残骸规则下轮回收"
    assert tb._force_rmtree(root) is False, "删不净时布尔返回值为 False"
    captured = capsys.readouterr()
    assert (captured.out, captured.err) == ("", ""), "D4: 删除失败不打印不记盘"


def test_retry_after_readonly_clears_flag_and_retries_func(tmp_path):
    """onexc 回调本体: 先清失败项与其父目录的只读属性, 再用原路径重试 func(被整体 monkeypatch rmtree 绕过的缺口)。"""
    parent = tmp_path / "sub"
    parent.mkdir()
    ro = parent / "ro.txt"
    ro.write_text("x", encoding="ascii")
    os.chmod(ro, stat.S_IREAD)
    os.chmod(parent, stat.S_IREAD)  # 只读父目录: POSIX 下 0o400 无 w+x, unlink 子项必 EACCES
    calls: list[str] = []

    def retried(p):
        calls.append(str(p))
        assert os.stat(p).st_mode & stat.S_IWRITE, "重试前必须已清失败项只读位"
        assert os.stat(parent).st_mode & stat.S_IWRITE, "重试前必须已清父目录只读位(POSIX 删子项需父目录 w+x)"

    tb._retry_after_readonly(retried, str(ro), PermissionError("denied"))
    assert calls == [str(ro)], "func 被重试一次"


def test_reap_stale_claims_and_spawns_without_waiting(tmp_path, monkeypatch):
    """编排: 选名单 -> 改名占坑(带本进程 pid) -> spawn 收到占坑路径; 目录尚未删除(自举不等)。

    两组各 1 根候选同时入选: 仍只 spawn 一次, 命令行带全部占坑路径(D3 不拆多次 spawn/不少删)。
    """
    base = tmp_path / "auto-qb-tests"
    base.mkdir()
    monkeypatch.setattr(tb, "_pid_alive", lambda pid: False)
    spawns: list[list[Path]] = []
    monkeypatch.setattr(tb, "_spawn_worker", lambda paths: spawns.append(list(paths)))
    _mk_root(base, 611, age_hours=1.0, hash8="aaaa1111", rand6="aaa111")
    _mk_root(base, 612, age_hours=2.0, hash8="aaaa1111", rand6="bbb222")
    cand_a = _mk_root(base, 613, age_hours=3.0, hash8="aaaa1111", rand6="ccc333")
    _mk_root(base, 621, age_hours=1.0, hash8="bbbb2222", rand6="ddd444")
    _mk_root(base, 622, age_hours=2.0, hash8="bbbb2222", rand6="eee555")
    cand_b = _mk_root(base, 623, age_hours=3.0, hash8="bbbb2222", rand6="fff666")

    claimed = tb.reap_stale(base)

    expect = [base / f"{cand_a.name}{tb.CLAIM_MARK}{os.getpid()}", base / f"{cand_b.name}{tb.CLAIM_MARK}{os.getpid()}"]
    assert claimed == expect, "两组候选都占坑, 按名排序"
    assert len(spawns) == 1, "一轮只 spawn 一个 worker"
    assert spawns == [expect], "spawn 命令行收到全部已占坑路径(D3)"
    assert all(p.is_dir() for p in expect), "占坑后目录仍在 ⇒ 自举没有等删除完成"
    assert not cand_a.exists() and not cand_b.exists()
    # 常态分支: 空名单(无基数)不 spawn 任何进程; reap_worker 无参/空列表也恒返 0
    empty = tmp_path / "no-candidates"
    empty.mkdir()
    spawns.clear()
    assert tb.reap_stale(empty) == [] and spawns == [], "空名单不许白起 python 进程"
    assert tb.reap_worker([]) == 0 and tb.reap_worker(None) == 0


def test_reap_stale_skips_candidate_when_rename_fails(tmp_path, monkeypatch):
    """改名占坑失败(被别人抢占/忙)即跳过该项, 其余照常占坑并 spawn, 不抛异常。"""
    base = tmp_path / "auto-qb-tests"
    base.mkdir()
    monkeypatch.setattr(tb, "_pid_alive", lambda pid: False)
    spawns: list[list[Path]] = []
    monkeypatch.setattr(tb, "_spawn_worker", lambda paths: spawns.append(list(paths)))
    blocked = _mk_root(base, 621, age_hours=1.0, hash8="aaaa1111", rand6="aaa111")
    _mk_root(base, 622, age_hours=2.0, hash8="aaaa1111", rand6="bbb222")
    cand_a = _mk_root(base, 623, age_hours=3.0, hash8="aaaa1111", rand6="ccc333")  # A 组候选(改名会失败)
    _mk_root(base, 631, age_hours=1.0, hash8="bbbb2222", rand6="ddd444")
    _mk_root(base, 632, age_hours=2.0, hash8="bbbb2222", rand6="eee555")
    cand_b = _mk_root(base, 633, age_hours=3.0, hash8="bbbb2222", rand6="fff666")  # B 组候选(改名能成)

    real_rename = os.rename

    def flaky_rename(src, dst, *args, **kwargs):
        if Path(src).name == cand_a.name:
            raise PermissionError(f"rename denied: {src}")
        return real_rename(src, dst, *args, **kwargs)

    monkeypatch.setattr(os, "rename", flaky_rename)

    claimed = tb.reap_stale(base)

    expect = base / f"{cand_b.name}{tb.CLAIM_MARK}{os.getpid()}"
    assert claimed == [expect]
    assert spawns == [[expect]], "spawn 只收到改名成功的那个"
    assert blocked.is_dir() and cand_a.is_dir(), "改名失败的留在原地(未占坑、未删), 不动别人的现场"


def test_reap_stale_survives_spawn_failure(tmp_path, monkeypatch):
    """spawn 失败不影响本轮: 不抛异常、占坑残骸留原地等下轮(D5)。"""
    base = tmp_path / "auto-qb-tests"
    base.mkdir()
    monkeypatch.setattr(tb, "_pid_alive", lambda pid: False)

    def no_spawn(paths):
        raise OSError("cannot spawn")

    monkeypatch.setattr(tb, "_spawn_worker", no_spawn)
    for i, age in enumerate((1.0, 2.0, 3.0)):
        _mk_root(base, 640 + i, age_hours=age, rand6=f"aaa{i}aa")

    claimed = tb.reap_stale(base)  # 不抛

    assert len(claimed) == 1 and claimed[0].is_dir(), "占坑了但没删: 残骸留给 D5 下轮回收"
    assert claimed[0].name.endswith(f"{tb.CLAIM_MARK}{os.getpid()}")


def test_acquire_instance_root_survives_reap_failure(tmp_path, monkeypatch):
    """自举层端到端: 清扫名录里 spawn 抛异常, 自举仍照常交出可用实例根。"""
    base = tmp_path / tb.BOOTSTRAP_MARK
    base.mkdir()
    stale = _stale_instance_dir(base)
    external = _external_tmp_samples()[0] + "-not-marked"
    monkeypatch.setattr(tb, "_INSTANCE_ROOT", None)
    monkeypatch.setattr(tb, "_pick_root", lambda: base)
    monkeypatch.setattr(tb, "_pid_alive", lambda pid: False)
    monkeypatch.setenv("TMPDIR", external)  # 外部值 ⇒ 走真实探测路径, 不被幂等口短路
    monkeypatch.setenv("COVERAGE_FILE", "sentinel-cov")
    monkeypatch.setattr(tempfile, "tempdir", None)

    def no_spawn(paths):
        raise OSError("cannot spawn")

    monkeypatch.setattr(tb, "_spawn_worker", no_spawn)

    root = tb._acquire_instance_root()

    assert root.parent == base and root.is_dir()
    assert (base / f"{stale.name}{tb.CLAIM_MARK}{os.getpid()}").is_dir(), "候选已被占坑(等 D5 回收)"
    assert os.environ["COVERAGE_FILE"] == "sentinel-cov"
