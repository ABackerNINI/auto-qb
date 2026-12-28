"""覆盖率闸启动期生效的守阵(计划 26-12-06-0854 §04 S1)。

## 背景

`pytest tests`(addopts 带 `-n 8`)下, xdist controller 启动期不加载 tests/unit/conftest.py, 覆盖率闸
(retarget + 阈值)对 controller 不生效 -> 主进程数据落仓库根、worker 落实例根, 汇总 glob 不到 ->
`TOTAL 0%` 假绿。修复 = 逻辑下沉 `tests/unit/_covgate.py`(`apply` 单点) + `tests/conftest.py`
(仓库 tests 根, controller 也加载)在 pytest_configure 调 `apply`; unit 那份复用同一实现。

## 测试计划(每个测试函数一条)
- test_apply_retargets_and_sets_floor: apply 两个副作用 —— 调 retarget 一次(同一 config) + 设平台阈值(假 config / 假 _cov 插件)
- test_apply_respects_explicit_floor: 命令行显式 `--cov-fail-under` 非零时 apply 让路, 不改阈值
- test_apply_sets_precision_even_with_explicit_floor: 显式阈值但未给精度时仍写 COVERAGE_PRECISION
  (阈值让路与精度对齐是两条独立分支, 不能互相吞掉)
- test_apply_idempotent: 模块级哨兵 —— 第二次 apply no-op(不重复 retarget、不重设阈值)
- test_apply_without_cov_plugin_still_retargets: 无 `_cov` 插件(`--no-cov`)只 retarget, 不炸
- test_apply_sets_precision_for_fractional_floor: 未显式给精度时, 即使假插件 precision 已是 0
  (模拟 start() 回落 coverage config), 也覆盖回 COVERAGE_PRECISION(2); 否则小数档位会被
  precision=0 圆掉 -> 假红
- test_apply_respects_explicit_precision: 从 `config.invocation_params.args` 检测到显式
  `--cov-precision=N`(含 `=0`)或分离参数形式 `--cov-precision 0` 时保留, apply 不覆盖
- test_fractional_floor_requires_matching_precision: 根因回归(pure) —— 用降档期 99.2 档位复现
  coverage.results 在 precision=0 下把 (99.2556, 99.2) 判失败、precision=2 下不失败;
  当前档位 99.5 / 99.0 仍保留 2 位精度以匹配收尾摘要
- test_gate_fires_fail_line_in_subprocess: 集成 —— 子进程窄收集面跑带覆盖率的 pytest, 断言收尾出现
  `FAIL Required test coverage of`(阈值真生效)与 TOTAL>0; 非覆盖面用例清 addopts(`-o addopts=`),
  嵌套 env 清 TMPDIR/COVERAGE_FILE 并用 `--aq-lane=<父 lane>.nested.single` 另指子 lane(防毒源、防撞外层锁)。
  覆盖率目标收窄到 auto_qb.infra
  (test_clock.py 真覆盖其中的 clock.py -> TOTAL>0, 其余大量未覆盖 -> 远低于阈值) —— 判据不变,
  但把 --cov=src 的 3.2 万语句插桩/报告压到 ~3 千, 消除满负载闸门下子进程与 8 个 worker 抢 I/O 的 220s
- test_gate_effective_under_xdist_dir_collection: 真实失败形态 —— `pytest tests -n 2`(目录形参 + xdist)
  下覆盖率非 0 且打出 FAIL 行(单进程用例盖不住 controller 不加载 unit conftest 的那条路径);
  清 addopts 后显式重加全部旗标(含收窄的 --cov=auto_qb.infra + -n 2 + -p no:randomly +
  -m "not real_machine"), 保留目录形参/xdist 这个被验形态不变, 只把覆盖率目标从 src 收窄到单包;
  收集面用 --ignore/--ignore-glob 收窄到 test_clock.py(目录形参 tests 不动, controller 仍只加载
  tests/conftest.py、不加载 tests/unit/conftest.py; -k 只筛执行不省收集/导入);
  同样清嵌套 env 并用 `--aq-lane=<父 lane>.nested.xdist` 另指子 lane; 600s 超时后 sidefx 清理仍在 finally 执行,
  TimeoutExpired 照常抛出不吞
- test_nested_cov_env_drops_shared_instance_root / test_all_nested_pytest_spawns_sanitize_cov_env:
  守阵(a) —— cov.* 泄漏探针 + 静态钉所有嵌套 spawn 必须净化 env(防复发, 不真跑嵌套 pytest-cov; 扫描面 =
  test_covgate_boot.py 与 test_tmp_bootstrap.py 两文件的嵌套 pytest spawn, env 支持变量名回溯到
  _clean_nested_cov_env() 赋值); 嵌套 lane 与外层会话**真实的** lane 比: 必不同名、同属父 lane 前缀
- test_nested_lane_arg_is_stable_valid_lane / test_all_nested_pytest_spawns_pass_own_lane:
  守阵(a3) —— 嵌套 spawn 的 `--aq-lane` 值形态合法(父 lane + 稳定字面量 `.nested.<tag>`、两个 spawn 点不同名;
  外层是排障 lane 时自动带上, 并行会话互不相占) + 静态钉每个嵌套 spawn 的命令行都带它(漏带即撞外层 lane 锁被 rc=3 拦下,
  嵌套 pytest 起不来)
- test_pytest_exe_trampoline_points_to_this_clone: 守阵(b) —— pytest.exe 内嵌解释器必须指向本仓 .venv
- test_root_conftest_applies_covgate: 静态守阵 —— tests/conftest.py 的 pytest_configure 必须调
  `_covgate.apply`(行为用例在单进程下仍会绿, 删掉根 conftest 只有这条能抓)
"""
from __future__ import annotations

import ast
import os
import re
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
from coverage.results import display_covered, should_fail_under

import _covgate
import _tmp_bootstrap
import _test_lanes


class _PM:
    def __init__(self, plugin):
        self._plugin = plugin

    def getplugin(self, name):
        return self._plugin if name == "_cov" else None


class _Config:
    def __init__(self, plugin, args=()):
        self.pluginmanager = _PM(plugin)
        self.invocation_params = SimpleNamespace(args=list(args))


def _plugin(fail_under=None, precision=0):
    return SimpleNamespace(options=SimpleNamespace(cov_fail_under=fail_under, cov_precision=precision))


def _expected_floor():
    return _covgate.COVERAGE_FLOOR_WIN if sys.platform == "win32" else _covgate.COVERAGE_FLOOR_OTHER


def _clean_nested_cov_env() -> dict[str, str]:
    """子进程 env 副本: 清掉指向外层共享实例根的 TMPDIR/COVERAGE_FILE 与外层 xdist worker 身份。

    毒源机理(附件 C): 嵌套 pytest-cov 在 `pytest_load_initial_conftests`(早于 conftest 的
    bootstrap)就 `Coverage(...).erase()`, 按 `COVERAGE_FILE` 的 `<path>.*` 通配删文件;若继承
    外层 TMPDIR/COVERAGE_FILE(都指向外层实例根), 这一 erase 连锅端外层 worker 的 `cov.*`,
    带 contexts 时即刻显形(0 字节库 -> `no such table: context` -> xdist INTERNALERROR)。

    - 清 COVERAGE_FILE: 让 erase 落到 cwd 的 `.coverage.*`, 不碰外层实例目录;
    - 清 TMPDIR: 让 `_tmp_bootstrap` 的幂等口不再复用外层 lane 目录 —— 只清 COVERAGE_FILE 无效(按继承的
      TMPDIR 回灌外层目录, 且 retarget 无条件重绑)。两者一起清才不再连锅端外层 worker 的 `cov.*`。
    - 清 AQ_TEST_LANE: 外层 `test.full` / 闸门会给子进程 env 注入 `AQ_TEST_LANE`(pytest.full /
      pytest.gate.<g>-<c>); 嵌套会话不继承外层 lane 身份, 由自己的 `--aq-lane` 或默认 lane 决定,
      否则会落进外层 lane 目录(撞锁 rc=3 或断言落点不在预期 lane)。
    - 清 PYTEST_XDIST_WORKER / PYTEST_XDIST_WORKER_COUNT / PYTEST_XDIST_TESTRUNUID: 外层全量在 xdist
      worker 里跑时 xdist 会设这三个变量(remote.py); 嵌套 pytest 是独立会话, 不该继承外层 worker 身份
      (否则嵌套 controller 也带着 worker id, 按 worker 身份分支的插件 / 守阵在 controller 与 worker 各触发一次)。
    清掉 TMPDIR 之后嵌套 pytest 会照常自举: 若不带自己的 lane, 会落到与外层会话同一个 lane、撞外层内核锁被
    rc=3 拦下 —— 所以每个 spawn 点的命令行还必须带 `_nested_lane_arg(...)`, 另指一个自己的子 lane
    (静态钉在 test_all_nested_pytest_spawns_pass_own_lane; 外层是排障 lane 时子 lane 自动带上父 lane 前缀,
    同一 clone 的两个并行会话互不相占)。
    本函数只读复制, 不改父进程 env。
    """
    env = dict(os.environ)
    env.pop("TMPDIR", None)
    env.pop("COVERAGE_FILE", None)
    env.pop(_test_lanes.AQ_TEST_LANE_ENV, None)
    for key in ("PYTEST_XDIST_WORKER", "PYTEST_XDIST_WORKER_COUNT", "PYTEST_XDIST_TESTRUNUID"):
        env.pop(key, None)
    return env


def _outer_lane() -> str:
    """外层会话实际生效的 lane 名(优先 `_ACTIVE_LANE`, 回退 `_INSTANCE_ROOT.name` / 默认 lane)。"""
    if _tmp_bootstrap._ACTIVE_LANE:
        return _tmp_bootstrap._ACTIVE_LANE
    if _tmp_bootstrap._INSTANCE_ROOT is not None:
        return _tmp_bootstrap._INSTANCE_ROOT.name
    return _test_lanes.DEFAULT_LANE


def _nested_lane_arg(tag: str) -> str:
    """嵌套 pytest 的 lane 参数: `--aq-lane=<父 lane>.nested.<tag>`(父 lane 运行时现算)。

    每个 spawn 点各拿一把自己的子 lane 内核锁、各用各的 lane 目录; 外层是排障 lane(如 `pytest.dbg.one`)
    时子 lane 自动变成 `pytest.dbg.one.nested.<tag>`, 同一 clone 的两个并行会话不会互撞。两个 spawn 点的
    tag 必须不同: 这两条用例可能同时在两个 worker 上执行, 同名会互相被占。
    """
    return f"{_tmp_bootstrap.AQ_LANE_OPTION}={_outer_lane()}.nested.{tag}"


def _enclosing_function(tree: ast.AST, node: ast.AST) -> ast.AST | None:
    """node 所在的最内层函数(按行号范围取最小者); 不在任何函数里返回 None。"""
    line = node.lineno
    owners = [
        f for f in ast.walk(tree)
        if isinstance(f, (ast.FunctionDef, ast.AsyncFunctionDef)) and f.lineno <= line <= (f.end_lineno or f.lineno)
    ]
    return min(owners, key=lambda f: (f.end_lineno or f.lineno) - f.lineno) if owners else None


def _assigned_lists(func: ast.AST | None, name: str) -> list[ast.List]:
    """函数体内 `name = [...]` 形式的列表字面量赋值。"""
    if func is None:
        return []
    out = []
    for n in ast.walk(func):
        if isinstance(n, ast.Assign) and isinstance(n.value, ast.List):
            if any(isinstance(t, ast.Name) and t.id == name for t in n.targets):
                out.append(n.value)
    return out


def _looks_like_pytest_cmd(lst: ast.List) -> bool:
    """命令行列表里出现字符串常量 pytest(如 `[sys.executable, "-m", "pytest", ...]`)。"""
    return any(isinstance(e, ast.Constant) and e.value == "pytest" for e in lst.elts)


def _nested_pytest_spawns(tree: ast.AST) -> list[ast.Call]:
    """AST 里 subprocess 起嵌套 pytest 的调用(两条静态守阵共用的扫描面)。

    只认命令行确实起 pytest 的 spawn: 首参是 cmd 变量(回溯到函数内 `cmd = [...]` 且含 "pytest" 字面量)或
    直接是含 "pytest" 的列表字面量; 其它子进程(并发竞态 / 崩溃持有者 / mklink 等)不算嵌套 pytest spawn。
    """
    spawn_names = {
        a.asname or a.name
        for n in ast.walk(tree) if isinstance(n, ast.ImportFrom) and n.module == "subprocess"
        for a in n.names if a.name in ("run", "Popen")
    }

    def is_spawn(n):
        return (
            isinstance(n.func, ast.Attribute) and n.func.attr in ("run", "Popen") and
            isinstance(n.func.value, ast.Name) and n.func.value.id == "subprocess"
        ) or (isinstance(n.func, ast.Name) and n.func.id in spawn_names)

    out = []
    for n in ast.walk(tree):
        if not (isinstance(n, ast.Call) and is_spawn(n)) or not n.args:
            continue
        first = n.args[0]
        if isinstance(first, ast.Name):
            cmd_lists = _assigned_lists(_enclosing_function(tree, n), first.id)
            if any(_looks_like_pytest_cmd(lst) for lst in cmd_lists):
                out.append(n)
        elif isinstance(first, ast.List) and _looks_like_pytest_cmd(first):
            out.append(n)
    return out


def _env_is_clean_nested_cov_env(tree: ast.AST, node: ast.Call, env_kw: ast.AST) -> bool:
    """env 实参是否来自 _clean_nested_cov_env(): 直接调用, 或函数内变量回溯到 `变量 = _clean_nested_cov_env()` 赋值。"""
    if isinstance(env_kw, ast.Call) and isinstance(env_kw.func, ast.Name) and env_kw.func.id == "_clean_nested_cov_env":
        return True
    if not isinstance(env_kw, ast.Name):
        return False
    func = _enclosing_function(tree, node)
    if func is None:
        return False
    for n in ast.walk(func):
        if not isinstance(n, ast.Assign) or not isinstance(n.value, ast.Call):
            continue
        call = n.value
        if not (isinstance(call.func, ast.Name) and call.func.id == "_clean_nested_cov_env"):
            continue
        if any(isinstance(t, ast.Name) and t.id == env_kw.id for t in n.targets):
            return True
    return False


@pytest.fixture()
def _reset_applied(monkeypatch):
    """apply 的幂等哨兵是模块全局(会话里已被 pytest_configure 置 True); 每例复位, 事后自动还原。"""
    monkeypatch.setattr(_covgate, "_APPLIED", False)
    yield


def test_apply_retargets_and_sets_floor(_reset_applied, monkeypatch):
    calls = []
    monkeypatch.setattr(_covgate._tmp_bootstrap, "retarget_cov_data_file", lambda c: calls.append(c))
    plugin = _plugin()
    cfg = _Config(plugin)
    _covgate.apply(cfg)
    assert calls == [cfg], "retarget 必须被调用一次且拿到同一个 config"
    assert plugin.options.cov_fail_under == _expected_floor(), "未显式给阈值时必须按平台定档"


def test_apply_respects_explicit_floor(_reset_applied, monkeypatch):
    monkeypatch.setattr(_covgate._tmp_bootstrap, "retarget_cov_data_file", lambda c: None)
    plugin = _plugin(fail_under=42.0)
    _covgate.apply(_Config(plugin))
    assert plugin.options.cov_fail_under == 42.0, "命令行显式阈值必须让路, 不得覆盖"


def test_apply_sets_precision_even_with_explicit_floor(_reset_applied, monkeypatch):
    monkeypatch.setattr(_covgate._tmp_bootstrap, "retarget_cov_data_file", lambda c: None)
    plugin = _plugin(fail_under=_expected_floor())
    _covgate.apply(_Config(plugin))
    assert plugin.options.cov_precision == _covgate.COVERAGE_PRECISION, ("显式阈值不应吞掉精度对齐, 未给精度时仍设 COVERAGE_PRECISION")
    assert plugin.options.cov_fail_under == _expected_floor(), "显式阈值必须保留"


def test_apply_idempotent(_reset_applied, monkeypatch):
    calls = []
    monkeypatch.setattr(_covgate._tmp_bootstrap, "retarget_cov_data_file", lambda c: calls.append(c))
    plugin = _plugin()
    cfg = _Config(plugin)
    _covgate.apply(cfg)
    plugin.options.cov_fail_under = None  # 模拟被外部重置; 第二次不应再设
    _covgate.apply(cfg)
    assert len(calls) == 1, "第二次 apply 必须 no-op(不重复 retarget)"
    assert plugin.options.cov_fail_under is None, "第二次 apply 不得重设阈值"


def test_apply_without_cov_plugin_still_retargets(_reset_applied, monkeypatch):
    calls = []
    monkeypatch.setattr(_covgate._tmp_bootstrap, "retarget_cov_data_file", lambda c: calls.append(c))
    cfg = _Config(None)  # 无 _cov 插件(--no-cov / 无 --cov)
    _covgate.apply(cfg)
    assert calls == [cfg], "无覆盖率插件也要 retarget(主进程数据文件仍要落实例根), 且不得抛异常"


def test_apply_sets_precision_for_fractional_floor(_reset_applied, monkeypatch):
    monkeypatch.setattr(_covgate._tmp_bootstrap, "retarget_cov_data_file", lambda c: None)
    plugin = _plugin()
    assert plugin.options.cov_precision == 0, "假插件默认 precision=0, 模拟 start() 回落 coverage config 的 0"
    _covgate.apply(_Config(plugin))
    assert plugin.options.cov_precision == _covgate.COVERAGE_PRECISION == 2, (
        "未显式传 --cov-precision 时必须覆盖 start() 回落的 0: 档位要配 2 位精度, "
        "否则小数档位被 precision=0 圆掉 -> 假红"
    )


@pytest.mark.parametrize(
    ("flag_arg", "precision"),
    [("--cov-precision=1", 1), ("--cov-precision=0", 0), ("--cov-precision", 0)],
)
def test_apply_respects_explicit_precision(_reset_applied, monkeypatch, flag_arg, precision):
    monkeypatch.setattr(_covgate._tmp_bootstrap, "retarget_cov_data_file", lambda c: None)
    plugin = _plugin(precision=precision)
    args = [flag_arg] + ([str(precision)] if flag_arg == "--cov-precision" else [])
    _covgate.apply(_Config(plugin, args=args))
    assert plugin.options.cov_precision == precision, ("显式 --cov-precision=N(含 =0)或分离参数形式必须保留, apply 不得覆盖")


def test_fractional_floor_requires_matching_precision():
    """根因回归(pure): 用降档期 99.2 档位复现 —— 99.2556%(显示 99.26%)precision=0 假失败,
    precision=2 才与摘要一致; 99.2 是历史用例值, 非当前配置档位(现为 99.5 / 99.0)。"""
    total, floor = 99.2556, 99.2  # 历史降档档位, 仅用于精度根因复现
    assert should_fail_under(total, floor, 0) is True, "默认 precision=0 把 99.2556 圆成 99.0 -> 假失败"
    assert should_fail_under(total, floor, _covgate.COVERAGE_PRECISION) is False
    assert display_covered(total, 0) == "99"
    assert display_covered(total, _covgate.COVERAGE_PRECISION) == "99.26"


def test_gate_fires_fail_line_in_subprocess(sidefx_recorder):
    """集成: 窄收集面 + 覆盖率, 阈值真生效 -> 打出 `FAIL Required test coverage of` 与 TOTAL>0。

    非覆盖面用例: `-o addopts=` 清掉默认 `-n 8`/覆盖率旗标, 显式 `--cov=auto_qb.infra --cov-branch`
    让闸门有东西可测; !必须带 `--cov-branch`: 否则收尾 combine 会报
    "Can't combine branch coverage data with statement data"(实测)。test_clock.py 真覆盖 infra.clock
    (TOTAL>0), 但 infra 包整体远低于阈值 -> FAIL 行。覆盖率目标收窄到单个包而非 --cov=src: 判据
    (TOTAL>0 / FAIL 行 / rc!=0)完全不变, 只把插桩与报告面从 3.2 万语句压到 ~3 千 —— 满负载闸门下
    这条子进程曾与 8 个 worker 抢 I/O 跑到 220s(隔离仅 6s), 收窄后量级回归可控。
    env 走 `_clean_nested_cov_env()`: 不继承外层 TMPDIR/COVERAGE_FILE(毒源); 命令行带
    `_nested_lane_arg("single")`: 嵌套 run 用自己的子 lane `<父 lane>.nested.single`, 与外层数据文件
    不再共用, 故不再有分支/语句混写的约束 —— 仍保留 `--cov-branch` 以贴合全量口径。
    """
    repo = Path(__file__).resolve().parents[2]
    target = repo / "tests" / "unit" / "test_clock.py"
    cmd = [
        sys.executable,
        "-m",
        "pytest",
        str(target),
        "-q",
        "-o",
        "addopts=",
        "--cov=auto_qb.infra",
        "--cov-branch",
        "--cov-report=term",
        _nested_lane_arg("single"),
    ]
    proc = subprocess.run(
        cmd,
        cwd=str(repo),
        env=_clean_nested_cov_env(),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=240
    )
    # 这次 POPEN 是**守阵自己**发起的嵌套 pytest(不是被测代码的真实副作用); 其内部副作用都在子进程
    # 里, 父进程台账只会记到这一次 spawn。从台账剔除, 否则会被 sidefx 判越界(守阵手段 != 真实副作用)。
    sidefx_recorder.records[:] = [
        r for r in sidefx_recorder.records
        if not (r[0] == "POPEN" and isinstance(r[1], (list, tuple)) and list(r[1]) == cmd)
    ]
    out = proc.stdout + proc.stderr
    totals = re.search(r"^TOTAL\s+\d+\s+\d+\s+(?:\d+\s+)*?(\d+(?:\.\d+)?)%", out, re.MULTILINE)
    assert totals is not None, f"未见 TOTAL 行(覆盖率报告没生成):\n{out[-4000:]}"
    assert float(totals.group(1)) > 0, f"覆盖率仍为 0% —— controller 侧的 retarget/阈值没生效:\n{out[-4000:]}"
    assert "FAIL Required test coverage of" in out, f"阈值未生效, 未见 FAIL 行:\n{out[-4000:]}"
    assert proc.returncode != 0, "覆盖率低于阈值时 rc 必须非 0(假绿会 rc=0)"


def test_gate_effective_under_xdist_dir_collection(sidefx_recorder):
    """真实失败形态: `pytest tests -n 2`(目录形参 + xdist)下闸门必须生效。

    11-27..12-06 失效的正是这条路径 —— controller 启动期不加载 tests/unit/conftest.py, 阈值与
    retarget 双失效 -> `TOTAL 0%` 且不 FAIL。上面那条单进程用例盖不住它(单进程下 unit conftest
    自己就 apply 了)。这里保留 xdist 与目录形参, 收集面用 --ignore/--ignore-glob 收窄控耗时。

    被验形态 = 目录形参 `tests` + xdist `-n 2` + 覆盖率旗标存在, 三者一个不动(controller 不加载
    unit conftest 的路径正由此触发)。覆盖率目标从 `--cov=src`(3.2 万语句)收窄到单个包
    `--cov=auto_qb.infra`(~3 千语句): test_clock.py 真覆盖其中的 clock.py -> TOTAL>0, 其余大量
    未覆盖 -> 远低于阈值, 判据不变; 满负载闸门下这条子进程曾与 8 worker 抢 I/O 跑到 44s。
    收集面同样收窄: 只用 `-k` 时仍要导入 tests/unit 全部 383 个 test 模块(controller + 2 worker
    各一遍, 单条曾 34-44s), 故用 --ignore/--ignore-glob 只留下 tests/unit/test_clock.py 参与收集
    (tests 目录形参不变, controller 仍只加载 tests/conftest.py); tests/real 的 40 个文件一并
    忽略(带 real_machine 标记本就不执行, 收集仍会导入)。
    清 addopts 后显式重加全部旗标(否则继承的 --cov=src 会与收窄目标叠加), 包括 -p no:randomly
    与 -m "not real_machine" 对齐外层口径。嵌套 env 清 TMPDIR/COVERAGE_FILE, 命令行带
    `_nested_lane_arg("xdist")`: 嵌套 run(含它的 xdist worker)用自己的子 lane `<父 lane>.nested.xdist`,
    不触碰外层 worker 的 cov.*。600s 超时; sidefx 清理放 finally, 超时也剔除守阵自己的 POPEN,
    异常照常抛出不吞, 不污染后续用例。
    """
    repo = Path(__file__).resolve().parents[2]
    cmd = [
        sys.executable,
        "-m",
        "pytest",
        "tests",
        "-q",
        "-o",
        "addopts=",
        "-k",
        "test_clock",
        # 收集面收窄到 tests/unit/test_clock.py(glob 取反写法避开 fnmatch 无负向): 不匹配
        # 非 c 开头 / c 非 l 开头 / cl 非 o 开头(留下 test_clock.py, 忽略 test_cli.py),
        # 其余 cl* 文件显式忽略; 目录形参 tests 保持不变。
        "--ignore=tests/real",
        "--ignore=tests/unit/test_clone_kill_script.py",
        "--ignore-glob=tests/unit/test_[!c]*.py",
        "--ignore-glob=tests/unit/test_c[!l]*.py",
        "--ignore-glob=tests/unit/test_cl[!o]*.py",
        "-n",
        "2",
        "-p",
        "no:randomly",
        "-m",
        "not real_machine",
        "--cov=auto_qb.infra",
        "--cov-branch",
        "--cov-report=term",
        _nested_lane_arg("xdist"),
    ]
    try:
        proc = subprocess.run(
            cmd,
            cwd=str(repo),
            env=_clean_nested_cov_env(),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=600
        )
    finally:
        # 守阵自己发起的嵌套 pytest 的 POPEN 必须剔除; 即使 subprocess.run 超时(TimeoutExpired)
        # 也走这里, 否则 sidefx teardown 判越界会连带把别的用例打成 ERROR。异常照常抛出不吞。
        sidefx_recorder.records[:] = [
            r for r in sidefx_recorder.records
            if not (r[0] == "POPEN" and isinstance(r[1], (list, tuple)) and list(r[1]) == cmd)
        ]
    out = proc.stdout + proc.stderr
    totals = re.search(r"^TOTAL\s+\d+\s+\d+\s+(?:\d+\s+)*?(\d+(?:\.\d+)?)%", out, re.MULTILINE)
    assert totals is not None, f"未见 TOTAL 行(覆盖率报告没生成):\n{out[-4000:]}"
    assert float(totals.group(1)) > 0, f"覆盖率仍为 0% —— controller 侧的 retarget/阈值没生效:\n{out[-4000:]}"
    assert "FAIL Required test coverage of" in out, f"阈值未生效, 未见 FAIL 行:\n{out[-4000:]}"


def test_root_conftest_applies_covgate():
    """静态守阵: tests/conftest.py 的 pytest_configure 函数体里必须真调 `_covgate.apply`。

    行为用例只能证明「某处让闸生效」: 删掉 tests/conftest.py 后, 单进程形态仍会由 unit conftest
    apply 而保持绿, 真实闸门却回到 0% 假绿 —— 这条钉住「启动期加载面」这个不可替代的载体。
    用 ast 而非全文子串: 模块 docstring 里就提了 `_covgate.apply`, 子串匹配在真实接线被注释掉时
    仍会绿(假守阵)。
    """
    root_conftest = Path(__file__).resolve().parents[1] / "conftest.py"
    tree = ast.parse(root_conftest.read_text(encoding="utf-8"), filename=str(root_conftest))
    configure = next(
        (
            n for n in tree.body
            if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name == "pytest_configure"
        ),
        None,
    )
    assert configure is not None, "tests/conftest.py 缺 pytest_configure(启动期加载面)"
    called = any(
        isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr == "apply" and
        isinstance(n.func.value, ast.Name) and n.func.value.id == "_covgate" for n in ast.walk(configure)
    )
    assert called, "tests/conftest.py::pytest_configure 未真正调用 _covgate.apply(注释掉也会被抓)"


def test_nested_cov_env_drops_shared_instance_root(monkeypatch, tmp_path):
    """守阵(a): cov.* 泄漏探针 + 外层 xdist worker 身份剥离 —— 嵌套 pytest 的 env 不得继承外层实例目录的两个
    指针, 也不得继承外层 xdist worker 身份(PYTEST_XDIST_WORKER / PYTEST_XDIST_WORKER_COUNT /
    PYTEST_XDIST_TESTRUNUID; 嵌套 pytest 是独立会话)。

    用 `_tmp_bootstrap` 的 BOOTSTRAP_MARK 造一个「看似外层实例目录」的假路径:若哪天有人把
    `_clean_nested_cov_env` 删掉, 或改成只清 COVERAGE_FILE(setdefault 会按继承的 TMPDIR
    回灌外层目录), 这条立即红 —— 不依赖真跑嵌套 pytest-cov(那会重演毒化)。
    """
    shared = tmp_path / "auto-qb-tests" / "aaaaaaaa-4242-abc123"
    monkeypatch.setenv("TMPDIR", str(shared))
    monkeypatch.setenv("COVERAGE_FILE", str(shared / "cov"))
    monkeypatch.setenv(_test_lanes.AQ_TEST_LANE_ENV, "pytest.full")
    monkeypatch.setenv("PYTEST_XDIST_WORKER", "gw0")
    monkeypatch.setenv("PYTEST_XDIST_WORKER_COUNT", "8")
    monkeypatch.setenv("PYTEST_XDIST_TESTRUNUID", "testrun-uid-1")
    env = _clean_nested_cov_env()

    assert "TMPDIR" not in env, "继承外层 TMPDIR -> 嵌套 run 复用同一实例目录 -> cov.* 被 erase 连锅端"
    assert "COVERAGE_FILE" not in env, "继承外层 COVERAGE_FILE -> erase() 通配删外层 cov.*"
    assert _test_lanes.AQ_TEST_LANE_ENV not in env, "继承外层 AQ_TEST_LANE -> 嵌套 run 撞外层 lane 锁 rc=3"
    for key in ("PYTEST_XDIST_WORKER", "PYTEST_XDIST_WORKER_COUNT", "PYTEST_XDIST_TESTRUNUID"):
        assert key not in env, f"继承外层 xdist worker 身份 {key}: 嵌套 controller 会按 worker 身份再触发一次"
    # cov.* 泄漏探针: 净化 env 不得有任何值指向外层目录; 且嵌套 run 自己的 lane(<父 lane>.nested.<tag>)
    # 必与外层 lane 不同 —— 漏带 --aq-lane 时会撞外层 lane 锁被 rc=3 拦下。
    shared_norm = os.path.normcase(str(shared))
    assert not any(shared_norm in os.path.normcase(str(v)) for v in env.values()), (f"净化 env 仍含指向外层实例目录 {shared} 的值")
    outer = _tmp_bootstrap._INSTANCE_ROOT
    assert outer is not None, "本会话已被自举接管, 外层 lane 目录必须存在"
    nested_lane = _nested_lane_arg("probe").split("=", 1)[1]
    assert _test_lanes.validate_lane(nested_lane) == nested_lane
    # 与外层会话**真实的** lane 比(不是与本用例的假路径比 —— 那是同义反复): 子 lane 退化成父 lane 时这里立即红。
    assert nested_lane != outer.name, f"嵌套 run 的 lane 必须与外层不同, 否则撞外层锁被 rc=3 拦下: {nested_lane}"
    assert nested_lane.startswith(_outer_lane() + ".nested."), "嵌套 lane 以父 lane 为前缀"
    assert _tmp_bootstrap._is_bootstrap_path(str(outer.parent / nested_lane)), "嵌套 lane 目录同样带自举标记"
    # 只读副本: 不得改父进程 env(否则会污染同一会话里的其它用例)。
    assert os.environ["TMPDIR"] == str(shared)
    assert os.environ["COVERAGE_FILE"] == str(shared / "cov")


def test_all_nested_pytest_spawns_sanitize_cov_env():
    """守阵(a2): 静态钉 tests/unit 下两处嵌套 pytest 文件(test_covgate_boot.py 与 test_tmp_bootstrap.py)里
    所有 subprocess 起 pytest 的调用都必须走净化 env(评审 r2 F10: 扫描面扩到 test_tmp_bootstrap.py 的 4 个
    嵌套 spawn, env 支持变量名回溯到 _clean_nested_cov_env() 赋值)。

    防复发: 后续新增嵌套 spawn 若忘清 TMPDIR/COVERAGE_FILE/xdist 身份, 静态守阵先红。用 ast 而非全文
    子串(模块 docstring/注释里也提 subprocess.run, 子串匹配挡不住真调用被改坏)。
    """
    here = Path(__file__)
    unit = here.parent
    scanned = {
        here:
            ast.parse(here.read_text(encoding="utf-8"), filename=str(here)),
        unit / "test_tmp_bootstrap.py":
            ast.parse(
                (unit / "test_tmp_bootstrap.py").read_text(encoding="utf-8"),
                filename=str(unit / "test_tmp_bootstrap.py")
            ),
    }
    for path, tree in scanned.items():
        spawns = _nested_pytest_spawns(tree)
        assert len(spawns) >= 1, f"{path.name} 至少一处嵌套 pytest spawn, 实得 {len(spawns)}"
        for node in spawns:
            env_kw = next((kw.value for kw in node.keywords if kw.arg == "env"), None)
            assert env_kw is not None, f"{path.name}:{node.lineno} subprocess.run 未传净化 env"
            assert _env_is_clean_nested_cov_env(tree, node, env_kw), \
                f"{path.name}:{node.lineno} subprocess.run 的 env 必须来自 _clean_nested_cov_env()"
    assert sum(len(_nested_pytest_spawns(tree)) for tree in scanned.values()) >= 3, \
        "两文件合计至少三处嵌套 pytest spawn(本文件 2 + test_tmp_bootstrap 1)"
    # 净化函数本体必须弹掉 AQ_TEST_LANE(评审 r2 F17: 光有调用面用例不够, 删这一行行为用例也会红)
    cleaner = next(
        (n for n in ast.walk(scanned[here]) if isinstance(n, ast.FunctionDef) and n.name == "_clean_nested_cov_env"),
        None
    )
    assert cleaner is not None
    cleaner_src = ast.get_source_segment(here.read_text(encoding="utf-8"), cleaner) or ""
    for token in ('env.pop("TMPDIR"', 'env.pop("COVERAGE_FILE"', "_test_lanes.AQ_TEST_LANE_ENV"):
        assert token in cleaner_src, f"_clean_nested_cov_env 必须清 {token}"


def test_nested_lane_arg_is_stable_valid_lane(tmp_path, monkeypatch):
    """守阵(a3)行为面: 嵌套 spawn 的 `--aq-lane` 值形态合法 —— 父 lane 运行时现算、后缀是稳定字面量、
    两个 spawn 点不同名; 外层是排障 lane 时自动带上父 lane 前缀(并行会话互不相占)。

    后缀若混进 pid / 时间戳 / 随机数, 每个 clone 的 clone 目录下会只增不减; 两个 spawn 点若同名, 并行跑到
    两个 worker 上时后起的会被先起的锁以 rc=3 拦下(假红); 外层前缀若不带, 默认会话与排障会话并行时嵌套
    pytest 指到同一个 lane, 后起的被拦下(假红)。
    """
    opt = _tmp_bootstrap.AQ_LANE_OPTION
    single, xdist = _nested_lane_arg("single"), _nested_lane_arg("xdist")
    assert single != xdist, "两个 spawn 点必须各指一个 lane"
    for tag, value in (("single", single), ("xdist", xdist)):
        name = value.split("=", 1)[1]
        assert name.startswith(_outer_lane() + ".nested.") and name.endswith(f".nested.{tag}"), value
        assert _test_lanes.validate_lane(name) == name, value  # 不合法会 SystemExit(4)
    assert single == _nested_lane_arg("single"), "同一 tag 两次取值一致(稳定, 不含时间 / 随机成分)"

    clone = tmp_path / "auto-qb-tests" / _test_lanes.clone_dir_name(_test_lanes._repo_root())
    with monkeypatch.context() as m:  # 默认会话: 外层是 pytest.main
        m.setattr(_tmp_bootstrap, "_INSTANCE_ROOT", clone / "pytest.main")
        m.setattr(_tmp_bootstrap, "_ACTIVE_LANE", "pytest.main")
        assert _nested_lane_arg("single") == f"{opt}=pytest.main.nested.single"
        assert _nested_lane_arg("xdist") == f"{opt}=pytest.main.nested.xdist"
    with monkeypatch.context() as m:  # 外层是排障 lane: 父 lane 前缀带上
        m.setattr(_tmp_bootstrap, "_INSTANCE_ROOT", clone / "pytest.dbg.one")
        m.setattr(_tmp_bootstrap, "_ACTIVE_LANE", "pytest.dbg.one")
        assert _nested_lane_arg("single") == f"{opt}=pytest.dbg.one.nested.single"
        assert _nested_lane_arg("xdist") == f"{opt}=pytest.dbg.one.nested.xdist"
        m.setattr(_tmp_bootstrap, "_ACTIVE_LANE", "pytest.dbg.two")
        assert _nested_lane_arg("single") == f"{opt}=pytest.dbg.two.nested.single", "两个排障会话各用各的嵌套 lane"
    with monkeypatch.context() as m:  # 认不出外层: 退回默认 lane 前缀
        m.setattr(_tmp_bootstrap, "_INSTANCE_ROOT", None)
        m.setattr(_tmp_bootstrap, "_ACTIVE_LANE", None)
        assert _nested_lane_arg("single") == f"{opt}={_test_lanes.DEFAULT_LANE}.nested.single"


def test_all_nested_pytest_spawns_pass_own_lane():
    """守阵(a3)静态面: 每个嵌套 pytest spawn 真正执行的命令行都必须带 `--aq-lane`(值经 _nested_lane_arg)。

    漏带即撞外层 lane 锁被 rc=3 拦下, 嵌套 pytest 起不来。用 ast 而非全文子串, 并且顺着
    spawn 实际传的那个 `cmd` 变量去找它的列表定义 —— 只在别的列表里带参数不算数。
    """
    path = Path(__file__)
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    spawns = _nested_pytest_spawns(tree)
    assert len(spawns) >= 2, f"本文件至少两处嵌套 pytest spawn, 实得 {len(spawns)}"
    functions = [n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef)]
    tags_seen: list[str] = []
    for spawn in spawns:
        assert isinstance(spawn.args[0],
                          ast.Name) and spawn.args[0].id == "cmd", f"spawn 必须执行局部变量 cmd(line {spawn.lineno})"
        owners = [f for f in functions if f.lineno <= spawn.lineno <= (f.end_lineno or f.lineno)]
        lists = [
            n.value for f in owners for n in ast.walk(f)
            if isinstance(n, ast.Assign) and any(isinstance(t, ast.Name) and t.id == "cmd"
                                                 for t in n.targets) and isinstance(n.value, ast.List)
        ]
        assert lists, f"spawn(line {spawn.lineno}) 所在函数找不到 cmd = [...] 列表定义"
        for cmd_list in lists:
            arg_calls = [
                e for e in cmd_list.elts
                if isinstance(e, ast.Call) and isinstance(e.func, ast.Name) and e.func.id == "_nested_lane_arg"
            ]
            assert arg_calls, f"嵌套 pytest 的命令行必须带 _nested_lane_arg(...)(line {cmd_list.lineno})"
            tag = arg_calls[0].args[0]
            assert isinstance(tag, ast.Constant) and isinstance(tag.value, str) and tag.value, "tag 必须是稳定的字面量"
            tags_seen.append(tag.value)
    assert len(set(tags_seen)) == len(tags_seen) >= 2, f"每个 spawn 点的 tag 必须互不相同, 实得 {tags_seen}"


def test_pytest_exe_trampoline_points_to_this_clone():
    """守阵(b): `.venv/Scripts/pytest.exe` 内嵌解释器必须指向本仓 .venv, 不是兄弟 clone。

    附属地雷(附件 B): uv trampoline 曾内嵌兄弟 clone 的 python.exe 绝对路径 —— 本仓
    `uv run pytest` 实际跑别人的解释器 + site-packages, 依赖版本一漂移就静默换轨;
    `env.sync` 重建即修, 本条把它钉成永久机检。非 Windows / 无 venv 入口点时 skip。
    """
    if sys.platform != "win32":
        pytest.skip("uv trampoline 是 Windows .venv/Scripts 形态")
    repo = Path(__file__).resolve().parents[2]
    exe = repo / ".venv" / "Scripts" / "pytest.exe"
    assert exe.exists(), f"未找到 venv 入口点: {exe}(入口点改名/venv 不在该路径即红, 不再静默 skip)"

    # uv trampoline 把解释器路径以裸 ASCII 字节写进二进制; latin-1 解码可无损取回该片段。
    blob = exe.read_bytes().decode("latin-1")
    embedded = re.findall(r"[A-Za-z]:\\[^\x00-\x1f\x22\x3c\x3e]*?\.venv\\Scripts\\python\.exe", blob, re.IGNORECASE)
    assert embedded, "未在 pytest.exe 中找到内嵌解释器路径(入口点形态变了, 需更新本守阵)"

    this_python = (repo / ".venv" / "Scripts" / "python.exe").resolve()
    for raw in embedded:
        assert Path(raw).resolve(
        ) == this_python, (f"pytest.exe 内嵌解释器指向别的 clone: {raw}(应为 {this_python}); "
                           "跑 commands run env.sync 重建")
