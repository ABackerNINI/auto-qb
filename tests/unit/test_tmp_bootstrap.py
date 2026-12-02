r"""_tmp_bootstrap 自举的回归阵(计划 26-11-02-0657)。

防两件事:
1. 候选根字面量散落 —— TMP_ROOT_CANDIDATES 必须全局唯一, 别处不得复制盘符/标记;
2. 探测/外部值自愈/幂等的核心行为漂移(本进程内可验幂等口、标记判定与外部 TMPDIR 吞并;
   锁的端到端已在本计划实施记录里实测, 这里留进程级用例)。

## 测试计划
- test_candidates_single_source: 候选根字面量全仓库唯一, 不得复制到第二处
- test_candidates_order_is_r_h_system: 固定顺序 R→H→系统 temp 回落(None); 映射盘共享(Z:\R)不得入候选
- test_bootstrap_mark_recognition: 路径含标记即自举值, 平台绝对外部路径样本不算(Win 盘符路径 / POSIX /var 系)
- test_external_tmpdir_swallowed_with_warning: 外部 TMPDIR ⇒ 不 rc=4, stderr [WARN] + 原值, 自举接管
- test_idempotent_bootstrap_value_accepted: 继承的自举值幂等复用, 不重探测
- test_lock_zombie_dual_condition: 僵尸判定 —— pid 死 / pid 活但 CreateTime 不符
- test_retarget_cov_data_file: coverage 改 _filename 保后缀, combining 改 data_file, 未自举时 no-op
- test_clean_stale_skips_entry_removed_between_is_dir_and_stat: is_dir 后 stat 前目录被并发删除, 跳过不抛
- test_clean_stale_overlapping_cleaners_do_not_break_collection: 两个清理调用重叠, 后到者不抛异常
- test_clean_stale_propagates_other_stat_errors: 权限等非 FileNotFoundError 仍上抛, 异常收口不过宽
"""
from __future__ import annotations

import os
import re
import shutil
import tempfile
import threading
import time
from pathlib import Path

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
    """造一个符合清扫双条件的实例根: mtime 超阈值 + 名字内嵌已死 pid。"""
    d = base / "deadbeef-99999999-abc123"
    d.mkdir()
    old = time.time() - (tb.CLEAN_AGE_HOURS + 1) * 3600
    os.utime(d, (old, old))
    return d


def test_clean_stale_skips_entry_removed_between_is_dir_and_stat(tmp_path, monkeypatch):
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

    assert tb._clean_stale(base) == []


def test_clean_stale_overlapping_cleaners_do_not_break_collection(tmp_path, monkeypatch):
    """两次并发清扫重叠: 先到者停在 stat 前, 后到者删掉同目录, 先到者恢复后不得抛异常。"""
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
            outcome[key] = tb._clean_stale(base)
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
    assert outcome["second"] == [stale.name]


def test_clean_stale_propagates_other_stat_errors(tmp_path, monkeypatch):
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
        tb._clean_stale(base)
