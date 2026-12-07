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
  `FAIL Required test coverage of`(阈值真生效); TMPDIR 由既有自举接管, 不手工加前缀
- test_gate_effective_under_xdist_dir_collection: 真实失败形态 —— `pytest tests -n 2`(目录形参 + xdist)
  下覆盖率非 0 且打出 FAIL 行(单进程用例盖不住 controller 不加载 unit conftest 的那条路径);
  600s 超时后 sidefx 清理仍在 finally 执行, TimeoutExpired 照常抛出不吞
- test_root_conftest_applies_covgate: 静态守阵 —— tests/conftest.py 的 pytest_configure 必须调
  `_covgate.apply`(行为用例在单进程下仍会绿, 删掉根 conftest 只有这条能抓)
"""
from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
from coverage.results import display_covered, should_fail_under

import _covgate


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
    """集成: 窄收集面 + 覆盖率, 阈值真生效 -> 打出 `FAIL Required test coverage of`。

    不手工设 TMPDIR/COVERAGE_FILE —— 子进程继承本进程已自举的 TMPDIR(`_tmp_bootstrap` 幂等复用)。
    `-o addopts=` 清掉默认 `-n 8`/覆盖率旗标, 显式 `--cov=src --cov-branch` 让闸门有东西可测;
    !必须带 `--cov-branch`: 子进程与父进程共用实例根数据文件, 父进程(test.full)按 addopts 的
    `--cov-branch` 收集分支数据 —— 子进程若写语句数据, 收尾 combine 会报
    "Can't combine branch coverage data with statement data"(实测)。单文件覆盖率远低于阈值 -> FAIL 行。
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
        "--cov=src",
        "--cov-branch",
        "--cov-report=term",
    ]
    proc = subprocess.run(
        cmd, cwd=str(repo), capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=240
    )
    # 这次 POPEN 是**守阵自己**发起的嵌套 pytest(不是被测代码的真实副作用); 其内部副作用都在子进程
    # 里, 父进程台账只会记到这一次 spawn。从台账剔除, 否则会被 sidefx 判越界(守阵手段 != 真实副作用)。
    sidefx_recorder.records[:] = [
        r for r in sidefx_recorder.records
        if not (r[0] == "POPEN" and isinstance(r[1], (list, tuple)) and list(r[1]) == cmd)
    ]
    out = proc.stdout + proc.stderr
    assert "FAIL Required test coverage of" in out, f"阈值未生效, 未见 FAIL 行:\n{out[-4000:]}"
    assert proc.returncode != 0, "覆盖率低于阈值时 rc 必须非 0(假绿会 rc=0)"


def test_gate_effective_under_xdist_dir_collection(sidefx_recorder):
    """真实失败形态: `pytest tests -n 2`(目录形参 + xdist)下闸门必须生效。

    11-27..12-06 失效的正是这条路径 —— controller 启动期不加载 tests/unit/conftest.py, 阈值与
    retarget 双失效 -> `TOTAL 0%` 且不 FAIL。上面那条单进程用例盖不住它(单进程下 unit conftest
    自己就 apply 了)。这里保留 xdist 与目录形参, 只把收集面用 `-k` 收窄控耗时。
    嵌套 pytest 给 600s 超时; sidefx 清理放 finally, 超时也剔除守阵自己的 POPEN,
    异常照常抛出不吞, 不污染后续用例。
    """
    repo = Path(__file__).resolve().parents[2]
    cmd = [
        sys.executable,
        "-m",
        "pytest",
        "tests",
        "-q",
        "-k",
        "test_clock",
        "-n",
        "2",
        "--cov-branch",
        "--cov-report=term",
    ]
    try:
        proc = subprocess.run(
            cmd, cwd=str(repo), capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=600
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
    import ast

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
