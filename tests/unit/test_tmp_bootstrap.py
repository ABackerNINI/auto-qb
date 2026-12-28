r"""lane 自举与共享 lane 核心的回归阵(计划 26-12-29-0020 lane-core / pytest-entry)。

防八件事:
1. 候选根字面量散落 —— TMP_ROOT_CANDIDATES 全局唯一, 权威在 scripts/_test_lanes.py,
   tests/unit/_tmp_bootstrap.py 只导入再导出;
2. clone 目录命名与 lane 校验漂移 —— `<slug>-<hash8>` 清洗/截断, lane 只认
   `<pytest|cpp|gtm|e2e>.<段>[.<段>...]`, 无分隔符/`..`/保留段 `old-`/`new-`, 非法 rc=4;
3. 单锁互斥 —— 一 run 一 lane 一把内核锁, 非阻塞抢锁, 被占 rc=3 打印原因, 崩溃后内核自动释放;
4. 本 lane 无条件整删重建 —— 只读文件/目录、覆盖率数据、旧 started.txt 都随本 lane 清掉;
5. 死 lane 顺手清扫龄闸 —— 逐个 try-lock 成功且 started.txt 龄 ≥ 12h 才删; 缺失回退目录 mtime,
   读不到不删; 活 lane(锁被占)跳过, 非 lane 目录与 `.locks/` 不碰;
6. lane 来源优先级与幂等复用 —— `--aq-lane` CLI > env `AQ_TEST_LANE` > `pytest.main`;
   已继承含标记 TMPDIR 复用, 外部 TMPDIR 响亮 [WARN] 后忽略; 对账经 PYTEST_ADDOPTS 给的 lane;
7. 告警通道与 CLI —— `_warn` / `replay_warnings` 不重放两遍、拒绝出口前重放;
   `exec --lane <lane> -- <cmd...>` 设 env 并透传 rc;
8. 旧形态已删净 —— 属主标记/pid 判活/接管锁/改名暂存/残骸清扫/写重型锁/--aq-tmp-dir 无残留符号。

纪律: 一切落盘动作都在 tmp_path 下的假 base 上做, 打桩 `_pick_root` / `_repo_root`, 绝不碰真实 base;
模块级 autouse 夹具默认让 `_pick_root` 当场失败, 漏打桩的用例自己会红并指名。真起子进程的用例从
sidefx 台账剔除自身 spawn。

## 测试计划
- test_candidates_single_source: 候选根字面量全仓库唯一, 权威在 _test_lanes, _tmp_bootstrap 只再导出
- test_candidates_order_is_r_h_system: 固定顺序 R->H->系统 temp 回落(None); 映射盘共享(Z:\R)不得入候选
- test_system_temp_and_pick_root_behavior: _system_temp 滤带标记 env 并回落平台系统 temp, _pick_root 首可写者胜且全不可写 rc=FATAL(评审 r2 F20)
- test_clone_dir_name_slug_clean_and_truncate: clone 目录名 slug 清洗非 [A-Za-z0-9_-] 为 '-'、截 32, 保留 '-'/'_'
- test_clone_dir_name_hash8_matches_repo_hash: hash8 沿用 sha1(norm(path))[:8], 不同仓库路径不同 hash8
- test_validate_lane_accepts_valid_lanes: 合法 lane 形态(pytest/cpp/gtm/e2e 前缀、点分段、连字符/下划线)
- test_validate_lane_rejects_invalid_and_exits_rc4: 非法 lane(前缀/路径分隔符/.. /空段/保留段 old- new-)打印原因并 rc=4
- test_env_for_sets_lane_tmp_and_cov: env_for 设 TMPDIR/TEMP/TMP 为 lane 目录, COVERAGE_FILE 为 lane/cov, 保留其余 env
- test_bootstrap_mark_recognition: 路径含标记即自举值, 平台绝对外部路径样本不算(Win 盘符路径 / POSIX /var 系)
- test_external_tmpdir_swallowed_with_warning: 外部 TMPDIR 不 rc=4, stderr [WARN] + 原值, 自举落默认 lane
- test_idempotent_bootstrap_value_accepted: 继承的自举值幂等复用, 不重新接管也不加锁
- test_lane_source_priority_cli_over_env_over_default: lane 来源优先级 --aq-lane CLI > AQ_TEST_LANE > pytest.main
- test_bootstrap_invalid_lane_rejects_before_disk: 非法 lane 名 rc=4, 在探测 base/落盘之前拒绝
- test_retarget_cov_data_file: coverage 改 _filename 保后缀, combining 改 data_file, 未自举时 no-op
- test_acquire_creates_clone_and_lane_with_started_txt: acquire 建 <clone>/<lane> 与 .locks/<lane>.lock, 写 started.txt 四字段
- test_acquire_wipes_own_lane_including_readonly_files: 本 lane 整删重建, 只读文件/只读目录/cov 兄弟文件全清, 锁文件保留
- test_acquire_releases_lock_on_acquire_failure: acquire 中途异常也放锁, 锁立刻可再抢
- test_lock_exclusive_and_released_on_process_exit: 真子进程持锁期间父进程非阻塞抢锁失败, 显式释放或 os._exit 后立刻可再抢
- test_lock_crash_auto_release_and_next_acquire: 持锁子进程 os._exit 崩溃后锁由内核自动释放, 下一个会话照常 acquire
- test_lock_file_rejects_link_and_dir_occupant_rc3: 锁文件位置被目录/链接占住 -> rc=3「锁文件打不开」带路径, 不无锁推进
- test_lock_posix_flock_branch_nonblocking_and_release: POSIX 假 fcntl 接缝: flock(LOCK_EX|LOCK_NB), BlockingIOError 算被占, 放锁 LOCK_UN
- test_lock_msvcrt_branch_fake_seam_calls_and_errno13_is_busy: Windows msvcrt 假接缝: lseek(0)+LK_NBLCK(1), errno 13 判被占, LK_UNLCK(1)
- test_sweep_deletes_stale_lane_at_12h_boundary: 兄弟死 lane started.txt 龄 ≥ 12h 且 try-lock 成功 -> 整删, 锁文件仍在
- test_sweep_skips_fresh_lane_and_unreadable_started: 龄不足 12h 或 started.txt 读不动 -> 不删
- test_sweep_started_missing_falls_back_to_dir_mtime: started.txt 缺失回退目录 mtime, 满 12h 才删
- test_sweep_skips_live_lane_by_trylock: 兄弟 lane 锁被活进程持有 -> try-lock 失败跳过, 目录一个字节不动, 本轮照常成功
- test_sweep_ignores_non_lane_dirs_and_locks_dir: 非法名目录/旧形态残骸/.locks 一概不碰
- test_debug_dir_mismatch_detects_silent_channels: 对账 pytest 认到的 --aq-lane 与实际生效 lane: 一致/未给不报, 不一致返回说明
- test_root_conftest_registers_aq_lane_option: --aq-lane 只由 tests/conftest.py 注册一次且名字取模块常量
- test_root_conftest_reconciles_pytest_seen_lane: tests/conftest.py::pytest_configure 用 getoption("aq_lane") 对账
- test_warn_stash_and_replay_contract: _warn / replay_warnings 契约: 捕获流只暂存, 直出流不暂存, 重放一次即清空且出错不抛
- test_stashed_warn_replayed_before_rejection_exit: 拒绝出口(rc=3)前重放暂存的 [WARN], 拒绝行先出
- test_cli_exec_passes_rc_and_sets_env: CLI exec --lane 设 TMPDIR/TEMP/TMP/COVERAGE_FILE 并透传子进程 rc
- test_nested_pytest_shows_external_tmpdir_warn_under_default_capture: 嵌套 pytest 默认捕获下外部 TMPDIR 的 [WARN] 出现且只出现一次
- test_nested_pytest_xdist_worker_warn_shows_once: 嵌套 xdist(-n 1) controller 与 worker 两侧 [WARN] 各出现一次
- test_no_background_reap_worker_left: 后台删除 worker 整套已删净, _tmp_bootstrap 不再引用 subprocess
- test_no_deleted_legacy_symbols_left: 属主标记/判活/接管/改名暂存/写重型锁/--aq-tmp-dir 符号全仓无残留
- test_stale_age_constant_single_source_12h: STALE_LANE_AGE_SECONDS 固定 12h 且单点定义在 _test_lanes, _tmp_bootstrap 只再导出
- test_locks_dir_sibling_of_lanes_inside_clone: .locks/ 固定在 clone 内与 lane 平级, 不在 lane 目录内, 整删本 lane 不动锁
- test_cross_type_lanes_do_not_delete_each_other: pytest/cpp/gtm/e2e 四类前缀各自独立, 本 run 整删只落自己 lane, 活锁兄弟不删
- test_runtime_code_has_no_retired_tmpdir_or_duplicate_lock: 运行代码无 --aq-tmp-dir / <base>/<hash8> / auto-qb-locks / _TEST_INSTANCE_LOCK, 测试锁原语只此一份
"""
from __future__ import annotations

import ast
import errno
import hashlib
import io
import os
import re
import stat
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import pytest

import _covgate
import _test_lanes as lanes
import _tmp_bootstrap as tb
from clock import wait_until
from test_covgate_boot import _clean_nested_cov_env  # 嵌套 pytest 的 env 单点: 不继承外层 lane 的 TMPDIR / COVERAGE_FILE

REPO = Path(__file__).resolve().parent.parent.parent
UNIT_DIR = Path(__file__).resolve().parent
SCRIPTS_DIR = REPO / "scripts"
CLONE_SRC = Path("C:/work/auto-qb-wbai-c1")  # 假仓库路径, 仅用于算 clone_dir_name
CLONE_NAME = lanes.clone_dir_name(CLONE_SRC)
_REAL_PICK_ROOT = lanes._pick_root  # autouse 守卫前的真实现(供 _system_temp/_pick_root 行为用例取用)


@pytest.fixture(autouse=True)
def _never_touch_real_base(monkeypatch):
    """机械守卫: 默认把 base 探测换成当场失败 —— 本文件任何用例漏打桩 _pick_root 就红并指名。"""
    def unstubbed_pick_root():
        pytest.fail("用例未打桩 _pick_root, 会碰真实 base")

    monkeypatch.setattr(tb, "_pick_root", unstubbed_pick_root)
    monkeypatch.setattr(lanes, "_pick_root", unstubbed_pick_root)


@pytest.fixture(autouse=True)
def _isolate_warn_stash(monkeypatch):
    monkeypatch.setattr(tb, "_WARN_STASH", [])


@pytest.fixture(autouse=True)
def _always_release_lane_lock():
    yield
    lanes.release()


def _fake_base(tmp_path, monkeypatch) -> Path:
    """假 base + 打桩 base 探测与 repo_root: 本文件一切落盘动作都不出 tmp_path。"""
    base = tmp_path / tb.BOOTSTRAP_MARK
    base.mkdir()
    monkeypatch.setattr(tb, "_pick_root", lambda: base)
    monkeypatch.setattr(lanes, "_pick_root", lambda: base)
    monkeypatch.setattr(tb, "_repo_root", lambda: CLONE_SRC)
    monkeypatch.setattr(lanes, "_repo_root", lambda: CLONE_SRC)
    return base


def _fresh(monkeypatch) -> None:
    """让下一次自举从头开始: 清进程级缓存, 不继承本会话的 TMPDIR / AQ_TEST_LANE / COVERAGE_FILE。"""
    lanes.release()
    monkeypatch.setattr(tb, "_INSTANCE_ROOT", None)
    monkeypatch.setattr(tb, "_ACTIVE_LANE", None)
    monkeypatch.setattr(tb, "_BOOTSTRAPPED", False)
    for key in ("TMPDIR", "TEMP", "TMP", "COVERAGE_FILE", "AQ_TEST_LANE"):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setattr(tempfile, "tempdir", None)


def _external_tmp_samples() -> list[str]:
    """平台**绝对**外部路径样本(不含标记): Windows 盘符路径字面量在 POSIX 上是相对路径。"""
    if os.name == "nt":
        return ["C:\\Windows\\Temp", "H:\\Temp"]
    return ["/var/tmp", "/usr/tmp"]


def _try_symlink(src: Path, dst: Path) -> bool:
    try:
        os.symlink(src, dst)
    except (OSError, NotImplementedError, AttributeError):
        return False
    return os.path.islink(dst)


def _started_text(age_seconds: float, lane: str = "pytest.old") -> str:
    ts = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(time.time() - age_seconds))
    return f"started={ts}\nrepo=C:\\gone\\clone\nbranch=develop\nlane={lane}\n"


def _make_sibling_lane(clone: Path, name: str, *, age: float | None = None, started_text: str | None = None) -> Path:
    """造一个兄弟 lane 目录(可写 started.txt 与 mtime), 不拿锁。"""
    d = clone / name
    d.mkdir(parents=True)
    (d / "junk.txt").write_text("x", encoding="ascii")
    mark = d / lanes.STARTED_FILE
    if started_text is not None:
        mark.write_text(started_text, encoding="utf-8")
    if age is not None:
        old = time.time() - age
        os.utime(d, (old, old))
        if mark.exists():
            os.utime(mark, (old, old))
    return d


def _strip_popen(sidefx_recorder, cmd: list[str]) -> None:
    sidefx_recorder.records[:] = [
        r for r in sidefx_recorder.records
        if not (r[0] == "POPEN" and isinstance(r[1], (list, tuple)) and list(r[1]) == cmd)
    ]


# ---- 候选根与命名 ----


def test_candidates_single_source():
    """TMP_ROOT_CANDIDATES 字面量(盘符+标记组合)全仓库唯一, _tmp_bootstrap 只再导出。"""
    assert tb.TMP_ROOT_CANDIDATES is lanes.TMP_ROOT_CANDIDATES
    assert tb.BOOTSTRAP_MARK == lanes.BOOTSTRAP_MARK == "auto-qb-tests"
    allowed = {
        REPO / "scripts" / "_test_lanes.py",
        REPO / "tests" / "unit" / "_tmp_bootstrap.py",
        Path(__file__),
    }
    offenders: list[str] = []
    pat = re.compile(r"TMP_ROOT_CANDIDATES\s*=\s*\(")
    for p in REPO.rglob("*.py"):
        if ".venv" in p.parts or ".git" in p.parts or p.resolve() in allowed:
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


def test_system_temp_and_pick_root_behavior(tmp_path, monkeypatch):
    """评审 r2 F20 行为面: _system_temp 滤带标记 env 并回落平台系统 temp; _pick_root 首可写者胜/全不可写 FATAL。"""
    marked = str(tmp_path / "auto-qb-tests" / "pytest.main")
    for key in ("TMP", "TEMP", "TMPDIR"):
        monkeypatch.setenv(key, marked)
    monkeypatch.setattr(tempfile, "gettempdir", lambda: marked)
    chosen = lanes._system_temp()
    assert not lanes._is_bootstrap_path(chosen), "系统 temp 回落不许选带自举标记的路径"
    if os.name == "nt":
        assert chosen.lower().endswith("temp"), chosen
    else:
        assert chosen in ("/tmp", "/var/tmp"), chosen
    plain = "C:\\plain-tmp" if os.name == "nt" else "/tmp/plain-tmp"
    monkeypatch.setenv("TMP", plain)
    assert lanes._system_temp() == plain, "未带标记的 TMP 优先"

    sys_tmp = tmp_path / "sys"
    second = tmp_path / "second"
    monkeypatch.setattr(lanes, "_pick_root", _REAL_PICK_ROOT)
    monkeypatch.setattr(lanes, "_system_temp", lambda: str(sys_tmp))
    monkeypatch.setattr(lanes, "TMP_ROOT_CANDIDATES", ((str(tmp_path), "first"), (str(tmp_path), "second"), (None, "")))
    monkeypatch.setattr(
        lanes, "_writable", lambda root: lanes._norm(root) == lanes._norm(second / lanes.BOOTSTRAP_MARK)
    )
    assert lanes._pick_root() == second / lanes.BOOTSTRAP_MARK, "首个可写候选胜"
    monkeypatch.setattr(lanes, "_writable", lambda _root: False)
    with pytest.raises(SystemExit) as caught:
        lanes._pick_root()
    assert "[FATAL] 临时根探测失败" in str(caught.value)
    assert "TMP_ROOT_CANDIDATES" in str(caught.value)


def test_clone_dir_name_slug_clean_and_truncate():
    """clone 目录名的 slug 清洗非 [A-Za-z0-9_-] 为 '-'、截 32, '-'/'_' 照留。"""
    name = lanes.clone_dir_name(Path("C:/work/auto.qb#wbai c1"))
    assert name.startswith("auto-qb-wbai-c1-") and re.fullmatch(r"[0-9a-f]{8}", name.rsplit("-", 1)[1])
    long_name = lanes.clone_dir_name(Path("C:/work/" + "a" * 40))
    assert long_name.startswith("a" * 32 + "-")
    keep_name = lanes.clone_dir_name(Path("C:/work/my_repo-v1"))
    assert keep_name.startswith("my_repo-v1-")


def test_clone_dir_name_hash8_matches_repo_hash():
    """hash8 沿用 sha1(norm(path))[:8], 不同仓库路径不同 hash8。"""
    p = Path("C:/work/auto-qb-wbai-c1")
    expect = hashlib.sha1(lanes._norm(p).encode()).hexdigest()[:8]
    assert lanes.clone_dir_name(p).endswith("-" + expect)
    assert lanes._repo_hash(p) == expect
    assert lanes.clone_dir_name(p) != lanes.clone_dir_name(Path("D:/other/auto-qb-wbai-c1"))


# ---- lane 校验与 env ----


@pytest.mark.parametrize(
    "name",
    [
        "pytest.main", "pytest.full", "pytest.gate.3-0", "pytest.dbg.one", "pytest.main.nested.single", "cpp.unit",
        "gtm.unit", "e2e.main", "pytest.a_b-c"
    ],
)
def test_validate_lane_accepts_valid_lanes(name):
    assert lanes.validate_lane(name) == name


@pytest.mark.parametrize(
    "name",
    [
        "", "pytest", "unknown.main", ".pytest.main", "pytest.main.", "pytest..main", "pytest.main/../evil",
        "pytest.main\\evil", "pytest.C:evil", "pytest.main.old-1", "pytest.main.NEW-2", "pytest.new-", "pytest.main x"
    ],
)
def test_validate_lane_rejects_invalid_and_exits_rc4(name, capsys):
    with pytest.raises(SystemExit) as caught:
        lanes.validate_lane(name)
    assert caught.value.code == lanes.RC_BAD_LANE == 4
    err = capsys.readouterr().err
    assert "[FATAL] lane 名不合法" in err and repr(name) in err and "NEXT" in err


def test_env_for_sets_lane_tmp_and_cov(monkeypatch):
    monkeypatch.setenv("AQ_ENV_SENTINEL", "keep-me")
    lane_dir = Path("C:/tmp/base/clone/pytest.main")
    env = lanes.env_for(lane_dir)
    assert env["TMPDIR"] == env["TEMP"] == env["TMP"] == str(lane_dir)
    assert env["COVERAGE_FILE"] == str(lane_dir / "cov")
    assert env["AQ_ENV_SENTINEL"] == "keep-me"
    assert "TMPDIR" not in os.environ or os.environ["TMPDIR"] != str(lane_dir), "env_for 只读复制, 不改父进程 env"


# ---- 自举入口 ----


def test_bootstrap_mark_recognition():
    assert tb._is_bootstrap_path(os.environ["TMPDIR"])  # 本进程已被自举接管
    for sample in _external_tmp_samples():
        assert not tb._is_bootstrap_path(sample), sample


def test_external_tmpdir_swallowed_with_warning(tmp_path, monkeypatch, capsys):
    """外部 TMPDIR(不含标记)-> 不再 rc=4: 响亮警告后清掉外部值, 落默认 lane。"""
    external = _external_tmp_samples()[0] + "-not-marked"
    base = _fake_base(tmp_path, monkeypatch)
    _fresh(monkeypatch)
    monkeypatch.setenv("TMPDIR", external)

    root = tb._acquire_instance_root(argv=[])

    assert root == base / CLONE_NAME / "pytest.main"
    assert tb._INSTANCE_ROOT == root and tb._ACTIVE_LANE == "pytest.main"
    assert os.environ["TMPDIR"] == os.environ["TEMP"] == os.environ["TMP"] == str(root)
    assert os.environ["COVERAGE_FILE"] == str(root / "cov")
    assert tb._norm(tempfile.gettempdir()) == tb._norm(root)
    assert (root / lanes.STARTED_FILE).is_file()
    tb.replay_warnings()
    err = capsys.readouterr().err
    assert "[WARN]" in err and repr(external) in err
    assert "外部值被忽略" in err and "自举接管" in err


def test_idempotent_bootstrap_value_accepted(monkeypatch):
    """含标记的 TMPDIR(继承自举值, xdist worker/嵌套 pytest)-> 幂等复用不重探测、不加锁。"""
    marked = os.environ["TMPDIR"]
    _fresh(monkeypatch)
    monkeypatch.setenv("TMPDIR", marked)
    monkeypatch.setenv("AQ_TEST_LANE", Path(marked).name)  # 生效 lane 与继承值一致(排障 lane 下同样成立)
    assert tb._acquire_instance_root(argv=[]) == Path(marked)
    assert lanes._ACTIVE_LOCK is None, "幂等复用不另加锁"


@pytest.mark.parametrize(
    ("argv", "env_lane", "expected"),
    [
        ([], None, "pytest.main"),
        ([], "pytest.dbg.env", "pytest.dbg.env"),
        (["--aq-lane=pytest.dbg.cli"], "pytest.dbg.env", "pytest.dbg.cli"),
        (["--aq-lane", "pytest.dbg.space"], "pytest.dbg.env", "pytest.dbg.space"),
    ],
)
def test_lane_source_priority_cli_over_env_over_default(tmp_path, monkeypatch, argv, env_lane, expected):
    base = _fake_base(tmp_path, monkeypatch)
    _fresh(monkeypatch)
    if env_lane is not None:
        monkeypatch.setenv("AQ_TEST_LANE", env_lane)

    root = tb._acquire_instance_root(argv=argv)

    assert root == base / CLONE_NAME / expected
    assert f"lane={expected}" in (root / lanes.STARTED_FILE).read_text(encoding="utf-8")
    assert tb._ACTIVE_LANE == expected


def test_bootstrap_invalid_lane_rejects_before_disk(tmp_path, monkeypatch, capsys):
    base = _fake_base(tmp_path, monkeypatch)
    _fresh(monkeypatch)
    monkeypatch.setenv("AQ_TEST_LANE", "bad/../lane")

    with pytest.raises(SystemExit) as caught:
        tb._acquire_instance_root(argv=[])

    assert caught.value.code == 4
    assert "[FATAL] lane 名不合法" in capsys.readouterr().err
    assert not (base / CLONE_NAME).exists(), "形态校验先于一切落盘动作"


def test_retarget_cov_data_file(tmp_path, monkeypatch):
    """coverage 重定向: 主 cov 改写已缓存的 _filename(保留原后缀), combining 改 config.data_file。"""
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

    monkeypatch.setattr(tb, "_INSTANCE_ROOT", None)
    tb.retarget_cov_data_file(_Config())  # 未自举: 静默 no-op


# ---- acquire: 整删重建、started.txt、锁 ----


def test_acquire_creates_clone_and_lane_with_started_txt(tmp_path, monkeypatch):
    base = _fake_base(tmp_path, monkeypatch)
    root = lanes.acquire("pytest.main", base=base)
    clone = base / CLONE_NAME

    assert root == clone / "pytest.main" and root.is_dir()
    lock = clone / ".locks" / "pytest.main.lock"
    assert lock.is_file() and lock.stat().st_size == 0, "锁文件在 clone/.locks/ 下, 不在 lane 目录内、0 字节"
    started = (root / lanes.STARTED_FILE).read_text(encoding="utf-8")
    for key in ("started=", "repo=", "branch=", "lane=pytest.main"):
        assert key in started
    assert sorted(p.name for p in root.iterdir()) == [lanes.STARTED_FILE]
    assert lanes._ACTIVE_LOCK is not None
    lanes.release()
    assert lanes._ACTIVE_LOCK is None


def test_acquire_wipes_own_lane_including_readonly_files(tmp_path, monkeypatch):
    """本 lane 无条件整删重建: 只读文件 / 只读目录 / cov 兄弟文件 / 旧 started.txt 全清; 锁文件不动。"""
    base = _fake_base(tmp_path, monkeypatch)
    clone = base / CLONE_NAME
    lane_dir = clone / "pytest.main"
    (lane_dir / "pytest-of-user" / "pytest-0").mkdir(parents=True)
    (lane_dir / "cov").write_text("cov-data", encoding="ascii")
    ro_cov = lane_dir / "cov.HOST.pid77722.AbCd"
    ro_cov.write_text("cov-data", encoding="ascii")
    os.chmod(ro_cov, stat.S_IREAD)
    ro_file = lane_dir / "pytest-of-user" / "pytest-0" / "ro.txt"
    ro_file.write_text("x", encoding="ascii")
    os.chmod(ro_file, stat.S_IREAD)
    os.chmod(lane_dir / "pytest-of-user" / "pytest-0", stat.S_IREAD)
    (lane_dir / lanes.STARTED_FILE).write_text(_started_text(48 * 3600, "pytest.main"), encoding="utf-8")

    root = lanes.acquire("pytest.main", base=base)

    assert root == lane_dir
    assert sorted(p.name for p in root.iterdir()) == [lanes.STARTED_FILE], "上一轮文件(含 cov 一族)一个不留"
    started = (root / lanes.STARTED_FILE).read_text(encoding="utf-8")
    assert abs(
        time.time() - time.mktime(
            time.strptime(
                re.search(r"^started=(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2})$", started, re.M).group(1),
                "%Y-%m-%d %H:%M:%S",
            )
        )
    ) < 60, "started.txt 是本轮新写的"
    assert (clone / ".locks" / "pytest.main.lock").is_file()


def test_acquire_releases_lock_on_acquire_failure(tmp_path, monkeypatch):
    base = _fake_base(tmp_path, monkeypatch)
    calls = {"n": 0}

    def boom(*args, **kwargs):
        calls["n"] += 1
        if calls["n"] == 1:
            raise RuntimeError("bug in started.txt")
        return lanes._write_started(*args, **kwargs)

    monkeypatch.setattr(lanes, "_write_started", boom)
    with pytest.raises(RuntimeError, match="bug in started.txt"):
        lanes.acquire("pytest.main", base=base)
    assert lanes._ACTIVE_LOCK is None
    locks = base / CLONE_NAME / ".locks"
    assert lanes._try_lock_quiet(locks, "pytest.main") is not None, "异常出口已放锁, 立刻可再抢"
    lanes.release()


# ---- 锁互斥与崩溃自动释放(真子进程) ----

_LOCK_HOLDER_CODE = r"""
import os, sys, time
from pathlib import Path
scripts_dir, base, clone_name, lane, flags_dir, mode = sys.argv[1:7]
sys.path.insert(0, scripts_dir)
import _test_lanes as lanes
flags = Path(flags_dir)
pid = str(os.getpid())
locks = Path(base) / clone_name / lanes.LOCKS_DIR
locks.mkdir(parents=True, exist_ok=True)
fd, backend, path = lanes._acquire_lock(locks, lane)
(flags / (pid + ".locked")).write_text("x", encoding="ascii")
deadline_t = time.time() + 30
while not (flags / "release").exists() and time.time() < deadline_t:
    time.sleep(0.01)
if mode == "exit-without-unlock":
    os._exit(0)
lanes._free_lock(fd, backend)
os._exit(0)
"""


def _run_lock_holder(tmp_path, base: Path, lane: str, mode: str, sidefx_recorder):
    flags = tmp_path / f"flags-{mode}"
    flags.mkdir(exist_ok=True)
    cmd = [sys.executable, "-c", _LOCK_HOLDER_CODE, str(SCRIPTS_DIR), str(base), CLONE_NAME, lane, str(flags), mode]
    env = {**os.environ, "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8"}
    proc = subprocess.Popen(
        cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding="utf-8", errors="replace", env=env
    )
    return proc, flags, cmd


@pytest.mark.parametrize("mode", ["exit-without-unlock", "explicit-release"])
def test_lock_exclusive_and_released_on_process_exit(tmp_path, monkeypatch, sidefx_recorder, mode):
    """真互斥: 子进程持锁期间父进程非阻塞抢锁失败(Windows 上连删锁文件都被内核拒绝); 子进程退出后立即可再抢。"""
    base = _fake_base(tmp_path, monkeypatch)
    locks = base / CLONE_NAME / ".locks"
    proc, flags, cmd = _run_lock_holder(tmp_path, base, "pytest.main", mode, sidefx_recorder)
    lock = locks / "pytest.main.lock"
    try:
        assert wait_until(lambda: bool(list(flags.glob("*.locked"))), timeout=30.0, interval=0.02), \
            f"子进程没拿到锁: {proc.poll()}"
        assert lock.is_file() and lock.stat().st_size == 0
        assert lanes._try_lock_quiet(locks, "pytest.main") is None, "锁被持有, 父进程非阻塞抢锁必须失败"
        if os.name == "nt":
            with pytest.raises(OSError):
                os.unlink(lock)
        (flags / "release").write_text("x", encoding="ascii")
        proc.communicate(timeout=60)
        assert proc.returncode == 0, f"子进程未正常退出: rc={proc.returncode}"
        got = lanes._try_lock_quiet(locks, "pytest.main")
        assert got is not None, "子进程退出(含不解锁 os._exit)后锁由内核自动释放"
        lanes._free_lock(got[0], got[1])
    finally:
        _strip_popen(sidefx_recorder, cmd)
        if proc.poll() is None:
            try:
                proc.communicate(timeout=60)
            except subprocess.TimeoutExpired:
                pass


def test_lock_crash_auto_release_and_next_acquire(tmp_path, monkeypatch, sidefx_recorder):
    """持锁子进程崩溃(os._exit 不解锁)→ 锁随进程退出被内核释放, 下一个会话照常 acquire。"""
    base = _fake_base(tmp_path, monkeypatch)
    cmd = [
        sys.executable,
        "-c",
        "import os, sys; sys.path.insert(0, sys.argv[1]); import _test_lanes as l; "
        "from pathlib import Path; d = Path(sys.argv[2]) / sys.argv[3] / l.LOCKS_DIR; d.mkdir(parents=True, exist_ok=True); "
        "l._acquire_lock(d, 'pytest.main'); os._exit(9)",
        str(SCRIPTS_DIR),
        str(base),
        CLONE_NAME,
    ]
    env = {**os.environ, "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8"}
    proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60, env=env)
    _strip_popen(sidefx_recorder, cmd)
    assert proc.returncode == 9, f"子进程应崩溃退出: rc={proc.returncode}\n{proc.stderr}"

    root = lanes.acquire("pytest.main", base=base)

    assert root == base / CLONE_NAME / "pytest.main"
    assert (root / lanes.STARTED_FILE).is_file(), "崩溃后无需 pid 判活/残骸清扫, 照常整删重建"
    assert (base / CLONE_NAME / ".locks" / "pytest.main.lock").stat().st_size == 0


def test_lock_file_rejects_link_and_dir_occupant_rc3(tmp_path, monkeypatch, capsys):
    """锁文件位置被目录/链接占住 -> rc=3「锁文件打不开」带路径, 不无锁推进。"""
    base = _fake_base(tmp_path, monkeypatch)
    locks = base / CLONE_NAME / ".locks"
    locks.mkdir(parents=True)
    lock = locks / "pytest.main.lock"
    lock.mkdir()
    with pytest.raises(SystemExit) as caught:
        lanes.acquire("pytest.main", base=base)
    err = capsys.readouterr().err
    assert caught.value.code == 3
    assert "锁文件打不开" in err and str(lock) in err
    assert lock.is_dir() and not (base / CLONE_NAME / "pytest.main").exists(), "没无锁推进: lane 目录不许出现"
    lock.rmdir()

    outside = tmp_path / "outside.lock"
    outside.write_text("keep", encoding="ascii")
    if not _try_symlink(outside, lock):
        return  # Windows 无符号链接权限: 目录占位段已覆盖
    with pytest.raises(SystemExit) as caught2:
        lanes.acquire("pytest.main", base=base)
    assert caught2.value.code == 3
    assert "锁文件打不开" in capsys.readouterr().err
    assert outside.read_text(encoding="ascii") == "keep" and not (base / CLONE_NAME / "pytest.main").exists()


def test_lock_posix_flock_branch_nonblocking_and_release(tmp_path, monkeypatch):
    """POSIX 假 fcntl 接缝: flock(LOCK_EX|LOCK_NB), BlockingIOError 算被占, 放锁 LOCK_UN。"""
    calls: list[tuple[int, int]] = []
    state = {"fail": 1}

    class _FakeFcntl:
        LOCK_EX = 2
        LOCK_NB = 4
        LOCK_UN = 8

        @staticmethod
        def flock(fd, op):
            calls.append((fd, op))
            if op == _FakeFcntl.LOCK_EX | _FakeFcntl.LOCK_NB and state["fail"] > 0:
                state["fail"] -= 1
                raise BlockingIOError(11, "resource temporarily unavailable")
            return None

    monkeypatch.setitem(sys.modules, "fcntl", _FakeFcntl)
    base = _fake_base(tmp_path, monkeypatch)
    locks = base / CLONE_NAME / ".locks"
    locks.mkdir(parents=True)
    fd, _err = lanes._open_lock_file(locks / "pytest.main.lock")
    assert fd is not None
    try:
        assert lanes._try_lock_fd(fd, "flock") is False
        assert lanes._try_lock_fd(fd, "flock") is True
        lanes._unlock_fd(fd, "flock")
    finally:
        lanes._close_fd(fd)
    assert calls == [(fd, 6), (fd, 6), (fd, 8)]


def test_lock_msvcrt_branch_fake_seam_calls_and_errno13_is_busy(tmp_path, monkeypatch):
    """Windows msvcrt 假接缝: 每次锁定前 lseek(0, SEEK_SET), LK_NBLCK(1) 两次(第一次 errno 13 判被占), LK_UNLCK(1) 一次。"""
    calls: list[tuple] = []
    state = {"fail": 1}

    class _FakeMsvcrt:
        LK_NBLCK = 2
        LK_UNLCK = 3

        @staticmethod
        def locking(fd, mode, length):
            calls.append((fd, mode, length, os.lseek(fd, 0, os.SEEK_CUR)))
            if mode == _FakeMsvcrt.LK_NBLCK and state["fail"] > 0:
                state["fail"] -= 1
                raise OSError(errno.EACCES, "locking violation")
            return None

    monkeypatch.setitem(sys.modules, "msvcrt", _FakeMsvcrt)
    base = _fake_base(tmp_path, monkeypatch)
    locks = base / CLONE_NAME / ".locks"
    locks.mkdir(parents=True)
    fd, _err = lanes._open_lock_file(locks / "pytest.main.lock")
    assert fd is not None
    try:
        assert lanes._try_lock_fd(fd, "msvcrt") is False
        assert lanes._try_lock_fd(fd, "msvcrt") is True
        lanes._unlock_fd(fd, "msvcrt")
    finally:
        lanes._close_fd(fd)
    assert calls == [(fd, 2, 1, 0), (fd, 2, 1, 0), (fd, 3, 1, 0)]


# ---- 兄弟死 lane 龄闸清扫 ----


@pytest.mark.parametrize("age", [12 * 3600 + 60, 12 * 3600])
def test_sweep_deletes_stale_lane_at_12h_boundary(tmp_path, monkeypatch, age):
    base = _fake_base(tmp_path, monkeypatch)
    clone = base / CLONE_NAME
    stale = _make_sibling_lane(clone, "pytest.dbg.stale", age=age, started_text=_started_text(age, "pytest.dbg.stale"))
    lock = clone / ".locks" / "pytest.dbg.stale.lock"
    lock.parent.mkdir(parents=True, exist_ok=True)
    lock.write_text("", encoding="ascii")

    lanes.acquire("pytest.main", base=base)

    assert not stale.exists(), f"started.txt 龄 {age}s ≥ 12h 且锁空闲 -> 整删"
    assert lock.is_file() and lock.stat().st_size == 0, "锁文件永不删"
    assert (clone / "pytest.main" / lanes.STARTED_FILE).is_file()


def test_sweep_skips_fresh_lane_and_unreadable_started(tmp_path, monkeypatch):
    base = _fake_base(tmp_path, monkeypatch)
    clone = base / CLONE_NAME
    age = 11 * 3600
    fresh = _make_sibling_lane(clone, "pytest.dbg.fresh", age=age, started_text=_started_text(age, "pytest.dbg.fresh"))
    unreadable = _make_sibling_lane(
        clone, "pytest.dbg.unreadable", age=24 * 3600, started_text=_started_text(24 * 3600)
    )
    real_read_text = Path.read_text

    def deny_unreadable(self, *args, **kwargs):
        if self.parent == unreadable and self.name == lanes.STARTED_FILE:
            raise PermissionError(13, "access denied", str(self))
        return real_read_text(self, *args, **kwargs)

    monkeypatch.setattr(Path, "read_text", deny_unreadable)

    lanes.acquire("pytest.main", base=base)

    assert fresh.is_dir() and (fresh / "junk.txt").exists(), "龄不足 12h 不删"
    assert unreadable.is_dir() and (unreadable / "junk.txt").exists(), "started.txt 读不到不删(拿不准不多删)"


def test_sweep_started_missing_falls_back_to_dir_mtime(tmp_path, monkeypatch):
    base = _fake_base(tmp_path, monkeypatch)
    clone = base / CLONE_NAME
    old = _make_sibling_lane(clone, "pytest.dbg.old", age=13 * 3600)
    fresh = _make_sibling_lane(clone, "pytest.dbg.young", age=1 * 3600)

    lanes.acquire("pytest.main", base=base)

    assert not old.exists(), "started.txt 缺失回退目录 mtime, 满 12h 删"
    assert fresh.is_dir() and (fresh / "junk.txt").exists(), "回退 mtime 未满 12h 不删"


def test_sweep_skips_live_lane_by_trylock(tmp_path, monkeypatch, sidefx_recorder):
    """兄弟 lane 锁被活进程持有 -> try-lock 失败跳过, 目录一个字节不动, 本轮照常成功。"""
    base = _fake_base(tmp_path, monkeypatch)
    clone = base / CLONE_NAME
    live = _make_sibling_lane(clone, "pytest.dbg.live", age=24 * 3600, started_text=_started_text(24 * 3600))
    proc, flags, cmd = _run_lock_holder(tmp_path, base, "pytest.dbg.live", "explicit-release", sidefx_recorder)
    try:
        assert wait_until(lambda: bool(list(flags.glob("*.locked"))), timeout=30.0, interval=0.02)
        root = lanes.acquire("pytest.main", base=base)
        assert root == clone / "pytest.main"
        assert live.is_dir() and (live / "junk.txt").exists(), "活 lane(锁被占)永不删, 即使龄满 12h"
        (flags / "release").write_text("x", encoding="ascii")
        proc.communicate(timeout=60)
        assert proc.returncode == 0
    finally:
        _strip_popen(sidefx_recorder, cmd)
        if proc.poll() is None:
            try:
                proc.communicate(timeout=60)
            except subprocess.TimeoutExpired:
                pass


def test_sweep_ignores_non_lane_dirs_and_locks_dir(tmp_path, monkeypatch):
    base = _fake_base(tmp_path, monkeypatch)
    clone = base / CLONE_NAME
    keepers = [clone / "random-dir", clone / "pytest.main.old-123", clone / "pytest..bad", clone / ".locks" / "sub"]
    for k in keepers:
        k.mkdir(parents=True)
        old = time.time() - 24 * 3600
        os.utime(k, (old, old))

    lanes.acquire("pytest.main", base=base)

    for k in keepers:
        assert k.is_dir(), f"非 lane 目录与残骸一概不碰: {k}"


# ---- 对账、注册与结构守卫 ----


def test_debug_dir_mismatch_detects_silent_channels(monkeypatch):
    base = Path("C:/tmp/auto-qb-tests") / CLONE_NAME
    monkeypatch.setattr(tb, "_INSTANCE_ROOT", base / "pytest.main")
    monkeypatch.setattr(tb, "_ACTIVE_LANE", "pytest.main")
    assert tb.debug_dir_mismatch(None) is None
    assert tb.debug_dir_mismatch("pytest.main") is None
    msg = tb.debug_dir_mismatch("pytest.dbg.one")
    assert msg is not None
    assert "pytest.dbg.one" in msg and "pytest.main" in msg
    assert "PYTEST_ADDOPTS" in msg and "addopts" in msg and tb.AQ_LANE_OPTION in msg


def test_root_conftest_registers_aq_lane_option():
    """--aq-lane 只由 tests/conftest.py 注册一次, 名字取模块常量; tests/unit/conftest.py 不重复注册。"""
    option = tb.AQ_LANE_OPTION
    assert option == "--aq-lane", "参数名是对外契约(计划 D10), 改名须连文档一起改"
    root_tree = ast.parse((REPO / "tests" / "conftest.py").read_text(encoding="utf-8"))
    addoption = next(
        (n for n in root_tree.body if isinstance(n, ast.FunctionDef) and n.name == "pytest_addoption"), None
    )
    assert addoption is not None, "tests/conftest.py 缺 pytest_addoption: pytest 不认 --aq-lane"
    first_args = [
        n.args[0] for n in ast.walk(addoption)
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr == "addoption" and n.args
    ]
    assert any(
        (isinstance(a, ast.Constant) and a.value == option) or
        (isinstance(a, ast.Attribute) and a.attr == "AQ_LANE_OPTION") for a in first_args
    ), "注册的参数名必须取 _tmp_bootstrap.AQ_LANE_OPTION(或与它同字面)"
    unit_tree = ast.parse((REPO / "tests" / "unit" / "conftest.py").read_text(encoding="utf-8"))
    assert not any(
        isinstance(n, ast.FunctionDef) and n.name == "pytest_addoption" for n in unit_tree.body
    ), "两处都注册 pytest 会报 option names already added"


def test_root_conftest_reconciles_pytest_seen_lane():
    """tests/conftest.py::pytest_configure 必须用 getoption("aq_lane") 调 debug_dir_mismatch 对账。"""
    tree = ast.parse((REPO / "tests" / "conftest.py").read_text(encoding="utf-8"))
    configure = next((n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "pytest_configure"), None)
    assert configure is not None
    calls = [
        n for n in ast.walk(configure)
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr == "debug_dir_mismatch"
    ]
    assert len(calls) == 1, "pytest_configure 必须调 debug_dir_mismatch"
    arg = calls[0].args[0] if calls[0].args else None
    assert isinstance(arg, ast.Call) and isinstance(arg.func, ast.Attribute) and arg.func.attr == "getoption"
    assert arg.args and isinstance(arg.args[0], ast.Constant) and arg.args[0].value == "aq_lane"


# ---- 告警通道与 CLI ----


def test_warn_stash_and_replay_contract(monkeypatch):
    """_warn / replay_warnings 契约: 捕获流只暂存不直接写, -s 口径直出不暂存, 重放一次即清空且出错不抛。"""
    monkeypatch.setattr(tb, "_WARN_STASH", [])
    startup = sys.__stderr__
    sink = io.StringIO()
    monkeypatch.setattr(sys, "stderr", sink)
    tb._warn("[WARN] captured-one")
    assert sink.getvalue() == "" and tb._WARN_STASH == ["[WARN] captured-one"]
    monkeypatch.setattr(sys, "__stderr__", sink)
    tb._warn("[WARN] direct-two")
    assert sink.getvalue() == "[WARN] direct-two\n" and tb._WARN_STASH == ["[WARN] captured-one"]
    monkeypatch.setattr(sys, "__stderr__", startup)
    live = io.StringIO()
    monkeypatch.setattr(sys, "stderr", live)
    monkeypatch.setattr(sys, "__stderr__", live)
    tb.replay_warnings()
    assert live.getvalue() == "[WARN] captured-one\n" and tb._WARN_STASH == []
    tb.replay_warnings()
    assert live.getvalue() == "[WARN] captured-one\n", "重复进入不打两遍"
    tb._WARN_STASH.append("[WARN] broken-three")

    class _Broken:
        def write(self, _data):
            raise OSError("stream closed")

        def flush(self):
            raise ValueError("flush of closed file")

    monkeypatch.setattr(sys, "stderr", _Broken())
    tb.replay_warnings()
    assert tb._WARN_STASH == []


def test_stashed_warn_replayed_before_rejection_exit(tmp_path, monkeypatch):
    """拒绝出口(rc=3)前重放暂存的 [WARN](外部 TMPDIR 已忽略), 拒绝行先出, 暂存告警不丢。"""
    _fake_base(tmp_path, monkeypatch)
    _fresh(monkeypatch)
    external = _external_tmp_samples()[0] + "-not-marked"
    monkeypatch.setenv("TMPDIR", external)
    monkeypatch.setattr(lanes, "_try_lock_fd", lambda fd, backend: False)
    monkeypatch.setattr(sys, "stderr", io.StringIO())  # 模拟捕获流开着: _warn 只暂存

    with pytest.raises(SystemExit) as caught:
        tb._acquire_instance_root(argv=[])

    assert caught.value.code == 3
    assert tb._WARN_STASH == [], "拒绝出口前已重放并清空暂存"
    captured = sys.stderr.getvalue()
    assert "[WARN] 外部 TMPDIR 已忽略" in captured and repr(external) in captured
    assert "lane 被占" in captured, "[FATAL] 拒绝行照旧直写"
    assert captured.index("lane 被占") < captured.index("[WARN] 外部 TMPDIR 已忽略"), "拒绝行先出, 暂存告警随后重放"


def test_cli_exec_passes_rc_and_sets_env(tmp_path, sidefx_recorder):
    """CLI exec --lane 设 TMPDIR/TEMP/TMP/COVERAGE_FILE 并透传子进程 rc。"""
    lane = "pytest.dbg.cli"
    child = "import os, sys; print(os.environ['TMPDIR']); print(os.environ['COVERAGE_FILE']); sys.exit(7)"
    launcher = (
        "import os, sys; sys.path.insert(0, sys.argv[1]); import _test_lanes as l; "
        "from pathlib import Path; "
        "l._pick_root = lambda: Path(os.environ['AQ_CLI_BASE']); "
        "l._repo_root = lambda: Path(sys.argv[2]); "
        "sys.exit(l.main(sys.argv[3:]))"
    )
    cmd = [
        sys.executable, "-c", launcher,
        str(SCRIPTS_DIR),
        str(CLONE_SRC), "exec", "--lane", lane, "--", sys.executable, "-c", child
    ]
    env = _clean_nested_cov_env()
    env.update(
        {
            "AQ_CLI_BASE": str(tmp_path / tb.BOOTSTRAP_MARK),
            "TEMP": str(tmp_path),
            "TMP": str(tmp_path),
            "PYTHONUTF8": "1",
            "PYTHONIOENCODING": "utf-8",
        }
    )
    try:
        proc = subprocess.run(
            cmd,
            cwd=str(REPO),
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=120
        )
    finally:
        _strip_popen(sidefx_recorder, cmd)
    assert proc.returncode == 7, f"rc 未透传: {proc.returncode}\n{proc.stdout}\n{proc.stderr}"
    lane_dir = tmp_path / tb.BOOTSTRAP_MARK / CLONE_NAME / lane
    assert proc.stdout.splitlines()[:2] == [str(lane_dir), str(lane_dir / "cov")], proc.stdout
    assert (lane_dir / lanes.STARTED_FILE).is_file()


# ---- 嵌套 pytest 告警通道(真子进程) ----

_WARN_GUARD_PLUGIN = "aq_warn_guard_child"
_WARN_GUARD_PLUGIN_SRC = r'''
import os
import sys
from pathlib import Path

sys.path.insert(0, os.path.join(os.getcwd(), "scripts"))
sys.path.insert(0, os.path.join(os.getcwd(), "tests", "unit"))
import _test_lanes as lanes
import _tmp_bootstrap as tb

tb._pick_root = lambda: Path(os.environ["AQ_WARN_GUARD_BASE"])
lanes._pick_root = lambda: Path(os.environ["AQ_WARN_GUARD_BASE"])
lanes._repo_root = lambda: Path("C:/work/auto-qb-wbai-c1")
worker_warn = os.environ.get("AQ_WARN_GUARD_WORKER_WARN")
if worker_warn and os.environ.get("PYTEST_XDIST_WORKER"):
    _real_bootstrap = tb.bootstrap

    def _bootstrap_with_warn(argv=None):
        if not tb._BOOTSTRAPPED:
            tb._warn("[WARN] 工作进程守阵(%s): %s" % (os.environ.get("PYTEST_XDIST_WORKER"), worker_warn))
        return _real_bootstrap(argv)

    tb.bootstrap = _bootstrap_with_warn
controller_warn = os.environ.get("AQ_WARN_GUARD_CONTROLLER_WARN")
if controller_warn and not os.environ.get("PYTEST_XDIST_WORKER"):
    _real_bootstrap_ctl = tb.bootstrap

    def _bootstrap_with_ctl_warn(argv=None):
        if not tb._BOOTSTRAPPED:
            tb._warn("[WARN] 控制器守阵: %s" % controller_warn)
        return _real_bootstrap_ctl(argv)

    tb.bootstrap = _bootstrap_with_ctl_warn
'''


def _run_nested_pytest(
    sidefx_recorder, tmp_path, base: Path, extra_env: dict[str, str], *, n: str = "0"
) -> subprocess.CompletedProcess:
    """真起嵌套 pytest: 收 test_clock.py, base 经 -p 插件桩到 tmp_path, env 走 _clean_nested_cov_env()。"""
    (tmp_path / f"{_WARN_GUARD_PLUGIN}.py").write_text(_WARN_GUARD_PLUGIN_SRC, encoding="utf-8")
    base.mkdir(parents=True, exist_ok=True)
    cmd = [
        sys.executable, "-m", "pytest", "tests/unit/test_clock.py", "-q", "-n", n, "--no-cov", "-p", _WARN_GUARD_PLUGIN
    ]
    env = _clean_nested_cov_env()
    env.update(
        {
            "PYTHONUTF8": "1",
            "PYTHONIOENCODING": "utf-8",
            "PYTHONPATH": str(tmp_path),
            "AQ_WARN_GUARD_BASE": str(base),
            **extra_env,
        }
    )
    try:
        return subprocess.run(
            cmd,
            cwd=str(REPO),
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=240
        )
    finally:
        _strip_popen(sidefx_recorder, cmd)


def test_nested_pytest_shows_external_tmpdir_warn_under_default_capture(tmp_path, sidefx_recorder):
    """嵌套 pytest 默认捕获下外部 TMPDIR 的 [WARN] 在 stderr 出现且只出现一次, 会话 rc=0。"""
    base = tmp_path / tb.BOOTSTRAP_MARK
    external = _external_tmp_samples()[0] + "-not-marked"
    proc = _run_nested_pytest(sidefx_recorder, tmp_path, base, {"TMPDIR": external})
    tail = f"\n--- stdout ---\n{proc.stdout[-1500:]}\n--- stderr ---\n{proc.stderr[-1500:]}"
    assert proc.returncode == 0, f"嵌套会话没正常跑完: rc={proc.returncode}{tail}"
    assert re.search(r"\d+ passed", proc.stdout), f"嵌套会话要用例跑绿:{tail}"
    assert proc.stderr.count("[WARN] 外部 TMPDIR 已忽略") == 1, f"[WARN] 要在 stderr 里出现且只出现一次:{tail}"
    assert repr(external) in proc.stderr
    assert (base / CLONE_NAME / "pytest.main" / lanes.STARTED_FILE).is_file(), "外部值被忽略: lane 目录落在桩好的 base 下"


def test_nested_pytest_xdist_worker_warn_shows_once(tmp_path, sidefx_recorder):
    """嵌套 xdist(-n 1, 默认捕获) controller 与 worker 两侧 [WARN] 各只出现一次, 会话 rc=0。"""
    base = tmp_path / tb.BOOTSTRAP_MARK
    proc = _run_nested_pytest(
        sidefx_recorder,
        tmp_path,
        base,
        {
            "AQ_WARN_GUARD_WORKER_WARN": "xdist-worker-guard",
            "AQ_WARN_GUARD_CONTROLLER_WARN": "xdist-controller-guard",
        },
        n="1",
    )
    tail = f"\n--- stdout ---\n{proc.stdout[-1500:]}\n--- stderr ---\n{proc.stderr[-1500:]}"
    assert proc.returncode == 0, f"嵌套会话没正常跑完: rc={proc.returncode}{tail}"
    assert re.search(r"\d+ passed", proc.stdout), f"嵌套会话要用例跑绿:{tail}"
    assert proc.stderr.count("[WARN] 工作进程守阵") == 1, f"worker 的 [WARN] 只出现一次:{tail}"
    assert proc.stderr.count("[WARN] 控制器守阵") == 1, f"controller 的 [WARN] 只出现一次:{tail}"
    assert (base / CLONE_NAME / "pytest.main" / lanes.STARTED_FILE).is_file(), "lane 目录由 controller 就位"


# ---- 旧形态已删净 ----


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
    assert [name for name in gone if hasattr(tb, name) or hasattr(lanes, name)] == []
    src = Path(tb.__file__).read_text(encoding="utf-8")
    for needle in ("import subprocess", "DETACHED_PROCESS", "start_new_session", "Popen"):
        assert needle not in src, needle


def test_no_deleted_legacy_symbols_left():
    """属主标记/pid 判活/接管锁/改名暂存/写重型锁/--aq-tmp-dir 符号全仓无残留。"""
    gone = (
        "OWNER_MARK",
        "LOCK_MARK",
        "AQ_TMP_DIR_OPTION",
        "RC_BAD_TMP_DIR",
        "AQ_TEST_LOCK",
        "CLEAR_TIME_LIMIT",
        "LOCK_WAIT_LIMIT",
        "LOCK_POLL_INTERVAL",
        "PUBLISH_ATTEMPTS",
        "CLAIM_RETRIES",
        "CREATE_TIME_TOLERANCE",
        "_STAGING_SEP",
        "_PENDING_SEP",
        "_LOCK_SUFFIX",
        "_owner_mark_text",
        "_read_mark",
        "_owner_alive",
        "_owner_state",
        "_pid_alive",
        "_probe_pid",
        "_sweep_leftovers",
        "_takeover_lock_name",
        "_acquire_takeover_lock",
        "_take_over_dir",
        "_lock_dir",
        "acquire_test_lock",
        "_release_test_lock",
        "_requested_dir_name",
        "_validate_dir_name",
    )
    assert [name for name in gone if hasattr(tb, name)] == [], "已删符号不许留在 _tmp_bootstrap"
    assert "acquire_test_lock" not in dir(lanes), "写重型锁不许回到共享模块"
    root_tree = ast.parse((REPO / "tests" / "conftest.py").read_text(encoding="utf-8"))
    strings = [n.value for n in ast.walk(root_tree) if isinstance(n, ast.Constant) and isinstance(n.value, str)]
    assert "--aq-tmp-dir" not in strings and "aq_tmp_dir" not in strings, "旧排障参数已退役、不兼容"


# ---- 单点与跨类型守阵(guards-docs) ----


def test_stale_age_constant_single_source_12h():
    """兄弟死 lane 12h 龄闸常量单点在 _test_lanes, _tmp_bootstrap 只再导出, 无第二处定义。"""
    assert lanes.STALE_LANE_AGE_SECONDS == tb.STALE_LANE_AGE_SECONDS == 12 * 3600
    pat = re.compile(r"^STALE_LANE_AGE_SECONDS\s*=\s*\d", re.M)
    owners: list[Path] = []
    for folder in (REPO / "scripts", REPO / "tests", REPO / ".commands"):
        for p in folder.rglob("*.py"):
            if "__pycache__" in p.parts:
                continue
            try:
                if pat.search(p.read_text(encoding="utf-8", errors="ignore")):
                    owners.append(p)
            except OSError:
                continue
    assert owners == [SCRIPTS_DIR / "_test_lanes.py"], f"龄闸常量定义散落: {owners}"


def test_locks_dir_sibling_of_lanes_inside_clone(tmp_path, monkeypatch):
    """.locks/ 固定在 clone 目录内、与 lane 平级, 不在 lane 目录内; 本 lane 整删不动 .locks/。"""
    base = _fake_base(tmp_path, monkeypatch)
    clone = base / CLONE_NAME
    assert lanes.LOCKS_DIR == ".locks"

    first = lanes.acquire("pytest.main", base=base)
    first_lock = clone / lanes.LOCKS_DIR / "pytest.main.lock"
    assert first_lock.is_file() and first_lock.stat().st_size == 0
    assert first_lock not in first.parents and lanes.LOCKS_DIR not in [p.name for p in first.parents]
    assert sorted(p.name for p in first.iterdir()) == [lanes.STARTED_FILE]
    lanes.release()

    second = lanes.acquire("pytest.gate.3-0", base=base)
    assert (clone / lanes.LOCKS_DIR / "pytest.gate.3-0.lock").is_file()
    assert first_lock.is_file(), ".locks 永不删, 兄弟 lane 的锁文件保留"
    assert sorted(p.name for p in clone.iterdir()) == [lanes.LOCKS_DIR, "pytest.gate.3-0", "pytest.main"]
    assert sorted(p.name for p in second.iterdir()) == [lanes.STARTED_FILE]


@pytest.mark.parametrize("active_lane", ["pytest.main", "cpp.unit", "gtm.unit", "e2e.main"])
def test_cross_type_lanes_do_not_delete_each_other(tmp_path, monkeypatch, active_lane):
    """pytest/cpp/gtm/e2e 四类前缀各自独立; 本 run 整删只落自己 lane, 其它类型目录与活锁不删。"""
    base = _fake_base(tmp_path, monkeypatch)
    clone = base / CLONE_NAME
    locks_dir = clone / lanes.LOCKS_DIR
    locks_dir.mkdir(parents=True)
    all_lanes = ("pytest.main", "cpp.unit", "gtm.unit", "e2e.main")
    assert tuple(lanes.LANE_PREFIXES) == ("pytest", "cpp", "gtm", "e2e")
    for name in all_lanes:
        d = clone / name
        d.mkdir(parents=True)
        (d / f"{name.replace('.', '_')}.txt").write_text("keep-me", encoding="ascii")
    held = []
    for name in all_lanes:
        if name != active_lane:
            got = lanes._try_lock_quiet(locks_dir, name)
            assert got is not None, f"跨类型兄弟 lane 活锁未建: {name}"
            held.append(got)
    try:
        root = lanes.acquire(active_lane, base=base)
        assert root == clone / active_lane
        assert sorted(p.name for p in root.iterdir()) == [lanes.STARTED_FILE]
        for name in all_lanes:
            if name != active_lane:
                assert (clone / name / f"{name.replace('.', '_')}.txt").read_text(encoding="ascii") == "keep-me"
                assert (locks_dir / f"{name}.lock").is_file()
    finally:
        for fd, backend, _path in held:
            lanes._free_lock(fd, backend)
        lanes.release()


def test_runtime_code_has_no_retired_tmpdir_or_duplicate_lock():
    """运行代码不写旧参数/旧目录形态/写重型锁/串行锁; 测试 lane 锁原语只此一份。"""
    retired = ("--aq-tmp-dir", "auto-qb-locks", "_TEST_INSTANCE_LOCK", "acquire_test_lock", "<base>/<hash8>")
    lane_family = ("AQ_TEST_LANE", "BOOTSTRAP_MARK", "_test_lanes", "auto-qb-tests")
    lock_primitives = ("LK_NBLCK", "fcntl.LOCK_EX")
    runtime: list[Path] = []
    for folder in (REPO / "scripts", REPO / "tests", REPO / ".commands"):
        for p in folder.rglob("*.py"):
            if p.name.startswith("test_") or "__pycache__" in p.parts:
                continue
            runtime.append(p)
    for path in runtime:
        try:
            src = path.read_text(encoding="utf-8", errors="replace")
            tree = ast.parse(src)
        except (OSError, SyntaxError):
            continue
        doc_nodes = {
            id(n.body[0].value)
            for n in ast.walk(tree) if isinstance(n, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef,
                                                      ast.ClassDef)) and n.body and isinstance(n.body[0], ast.Expr) and
            isinstance(n.body[0].value, ast.Constant) and isinstance(n.body[0].value.value, str)
        }
        for node in ast.walk(tree):
            if isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in doc_nodes:
                for token in retired:
                    assert token not in node.value, f"退役写法回到运行代码: {path}: {token}"
        if path != SCRIPTS_DIR / "_test_lanes.py" and any(k in src for k in lane_family):
            for token in lock_primitives:
                assert token not in src, f"测试 lane 锁/清扫原语须单点在 _test_lanes.py: {path}: {token}"
