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
  嵌套 env 清 TMPDIR/COVERAGE_FILE 走独立实例根(防毒源)。覆盖率目标收窄到 auto_qb.infra
  (test_clock.py 真覆盖其中的 clock.py -> TOTAL>0, 其余大量未覆盖 -> 远低于阈值) —— 判据不变,
  但把 --cov=src 的 3.2 万语句插桩/报告压到 ~3 千, 消除满负载闸门下子进程与 8 个 worker 抢 I/O 的 220s
- test_gate_effective_under_xdist_dir_collection: 真实失败形态 —— `pytest tests -n 2`(目录形参 + xdist)
  下覆盖率非 0 且打出 FAIL 行(单进程用例盖不住 controller 不加载 unit conftest 的那条路径);
  清 addopts 后显式重加全部旗标(含收窄的 --cov=auto_qb.infra + -n 2 + -p no:randomly +
  -m "not real_machine"), 保留目录形参/xdist 这个被验形态不变, 只把覆盖率目标从 src 收窄到单包;
  同样清嵌套 env 走独立实例根; 600s 超时后 sidefx 清理仍在 finally 执行, TimeoutExpired 照常抛出不吞
- test_nested_cov_env_drops_shared_instance_root / test_all_nested_pytest_spawns_sanitize_cov_env:
  守阵(a) —— cov.* 泄漏探针 + 静态钉所有嵌套 spawn 必须净化 env(防复发, 不真跑嵌套 pytest-cov)
- test_pytest_exe_trampoline_points_to_this_clone: 守阵(b) —— pytest.exe 内嵌解释器必须指向本仓 .venv
- test_root_conftest_applies_covgate: 静态守阵 —— tests/conftest.py 的 pytest_configure 必须调
  `_covgate.apply`(行为用例在单进程下仍会绿, 删掉根 conftest 只有这条能抓)
"""
from __future__ import annotations

import os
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


def _clean_nested_cov_env() -> dict[str, str]:
    """子进程 env 副本: 清掉指向外层共享实例根的 TMPDIR/COVERAGE_FILE。

    毒源机理(附件 C): 嵌套 pytest-cov 在 `pytest_load_initial_conftests`(早于 conftest 的
    bootstrap)就 `Coverage(...).erase()`, 按 `COVERAGE_FILE` 的 `<path>.*` 通配删文件;若继承
    外层 TMPDIR/COVERAGE_FILE(都指向外层实例根), 这一 erase 连锅端外层 worker 的 `cov.*`,
    带 contexts 时即刻显形(0 字节库 -> `no such table: context` -> xdist INTERNALERROR)。

    - 清 COVERAGE_FILE: 让 erase 落到 cwd 的 `.coverage.*`, 不碰外层实例根;
    - 清 TMPDIR: 让 `_tmp_bootstrap` 的幂等口不再复用外层实例根, 改探测独立新根并把
      COVERAGE_FILE setdefault 到新根 —— 只清 COVERAGE_FILE 无效(按继承的 TMPDIR 回灌外层根,
      且 retarget 无条件重绑)。两者一起清才得到真正独立的实例根。
    本函数只读复制, 不改父进程 env。
    """
    env = dict(os.environ)
    env.pop("TMPDIR", None)
    env.pop("COVERAGE_FILE", None)
    return env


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
    env 走 `_clean_nested_cov_env()`: 不继承外层 TMPDIR/COVERAGE_FILE(毒源), 子进程用独立实例根;
    与外层数据文件不再共用, 故不再有分支/语句混写的约束 —— 仍保留 `--cov-branch` 以贴合全量口径。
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
    自己就 apply 了)。这里保留 xdist 与目录形参, 只把收集面用 `-k` 收窄控耗时。

    被验形态 = 目录形参 `tests` + xdist `-n 2` + 覆盖率旗标存在, 三者一个不动(controller 不加载
    unit conftest 的路径正由此触发)。覆盖率目标从 `--cov=src`(3.2 万语句)收窄到单个包
    `--cov=auto_qb.infra`(~3 千语句): test_clock.py 真覆盖其中的 clock.py -> TOTAL>0, 其余大量
    未覆盖 -> 远低于阈值, 判据不变; 满负载闸门下这条子进程曾与 8 worker 抢 I/O 跑到 44s。
    清 addopts 后显式重加全部旗标(否则继承的 --cov=src 会与收窄目标叠加), 包括 -p no:randomly
    与 -m "not real_machine" 对齐外层口径。嵌套 env 清 TMPDIR/COVERAGE_FILE 走独立实例根,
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
        "-n",
        "2",
        "-p",
        "no:randomly",
        "-m",
        "not real_machine",
        "--cov=auto_qb.infra",
        "--cov-branch",
        "--cov-report=term",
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


def test_nested_cov_env_drops_shared_instance_root(monkeypatch, tmp_path):
    """守阵(a): cov.* 泄漏探针 —— 嵌套 pytest 的 env 不得继承外层实例根的两个指针。

    用 `_tmp_bootstrap` 的 BOOTSTRAP_MARK 造一个「看似外层实例根」的假路径:若哪天有人把
    `_clean_nested_cov_env` 删掉, 或改成只清 COVERAGE_FILE(setdefault 会按继承的 TMPDIR
    回灌外层根), 这条立即红 —— 不依赖真跑嵌套 pytest-cov(那会重演毒化)。
    """
    shared = tmp_path / "auto-qb-tests" / "aaaaaaaa-4242-abc123"
    monkeypatch.setenv("TMPDIR", str(shared))
    monkeypatch.setenv("COVERAGE_FILE", str(shared / "cov"))
    env = _clean_nested_cov_env()

    assert "TMPDIR" not in env, "继承外层 TMPDIR -> 嵌套 run 复用同一实例根 -> cov.* 被 erase 连锅端"
    assert "COVERAGE_FILE" not in env, "继承外层 COVERAGE_FILE -> erase() 通配删外层 cov.*"
    # cov.* 泄漏探针: 净化 env 不得有任何值指向外层根; 且按 _tmp_bootstrap 的 fresh-root
    # 推导(清 TMPDIR 后 _pick_root 从候选盘/系统 temp 重选 base)得到的实例根必与外层不同。
    shared_norm = os.path.normcase(str(shared))
    assert not any(shared_norm in os.path.normcase(str(v)) for v in env.values()), (f"净化 env 仍含指向外层实例根 {shared} 的值")
    with monkeypatch.context() as m:
        m.delenv("TMPDIR", raising=False)
        m.delenv("COVERAGE_FILE", raising=False)
        m.setattr(_covgate._tmp_bootstrap, "_writable", lambda base: True)  # 纯探测: 不落 .probe 文件
        fresh_base = _covgate._tmp_bootstrap._pick_root()
    assert not str((fresh_base / "cov").resolve()).startswith(str(shared.resolve())
                                                             ), (f"净化 env 推出的实例根仍在外层实例根 {shared} 下")
    # 只读副本: 不得改父进程 env(否则会污染同一会话里的其它用例)。
    assert os.environ["TMPDIR"] == str(shared)
    assert os.environ["COVERAGE_FILE"] == str(shared / "cov")


def test_all_nested_pytest_spawns_sanitize_cov_env():
    """守阵(a2): 静态钉本文件所有 subprocess 起 pytest 的调用都必须走净化 env。

    防复发: 后续新增嵌套 spawn 若忘清 TMPDIR/COVERAGE_FILE, 静态守阵先红。用 ast 而非全文
    子串(模块 docstring/注释里也提 subprocess.run, 子串匹配挡不住真调用被改坏)。
    """
    import ast

    path = Path(__file__)
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    spawn_names = {
        a.asname or a.name
        for n in ast.walk(tree) if isinstance(n, ast.ImportFrom) and n.module == "subprocess"
        for a in n.names if a.name in ("run", "Popen")
    }
    is_spawn = lambda n: (
        isinstance(n.func, ast.Attribute) and n.func.attr in
        ("run", "Popen") and isinstance(n.func.value, ast.Name) and n.func.value.id == "subprocess"
    ) or (isinstance(n.func, ast.Name) and n.func.id in spawn_names)
    spawns = [n for n in ast.walk(tree) if isinstance(n, ast.Call) and is_spawn(n)]
    assert len(spawns) >= 2, f"本文件至少两处嵌套 pytest spawn, 实得 {len(spawns)}"
    for node in spawns:
        env_kw = next((kw.value for kw in node.keywords if kw.arg == "env"), None)
        assert env_kw is not None, f"subprocess.run 未传净化 env(line {node.lineno})"
        assert (
            isinstance(env_kw, ast.Call) and isinstance(env_kw.func, ast.Name) and
            env_kw.func.id == "_clean_nested_cov_env"
        ), f"subprocess.run 的 env 必须来自 _clean_nested_cov_env(line {node.lineno})"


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
