"""仓库 tests 根的启动期加载面(计划 26-12-06-0854 §04 S1)。

目录形参 `pytest tests`(addopts 带 `-n 8`)下, xdist controller 启动期**不加载**
`tests/unit/conftest.py` —— 那里的覆盖率闸(retarget + 阈值)对 controller 不生效, 主进程 coverage
落仓库根 `.coverage`、worker 落实例根, 汇总 glob 不到 -> `TOTAL 0%` 假绿。本文件在 tests 根
(启动期加载面, controller 也会加载)承担五件事:

1. 把 `tests/unit` 注入 `sys.path`(共享模块 `_tmp_bootstrap` / `_covgate` 与既有 support 模块都在那);
2. 模块级 `_tmp_bootstrap.bootstrap()` 一次(lane 内核锁 + 整删重建本 lane 目录; 自身进程内幂等,
   `tests/unit/conftest.py` 里也会调, 不会建出第二个目录);
3. `pytest_configure` 调 `_covgate.apply(config)`(retarget + 平台阈值; 单点在 `_covgate`, 幂等);
4. `pytest_addoption` 注册 `--aq-lane`(计划 26-12-29-0020 D10): 只为让 pytest 认这个参数,
   取值由 `_tmp_bootstrap` 在模块导入期直接从 argv 读(优先级 CLI > env `AQ_TEST_LANE` > `pytest.main`);
   `pytest_configure` 再把 pytest 认到的 lane 与实际生效的 lane 对账(`_tmp_bootstrap.debug_dir_mismatch`),
   不一致直接 `UsageError`(rc=4)。
5. `pytest_configure` 末尾调 `_tmp_bootstrap.replay_warnings()`: 把自举期的非致命告警(`[WARN]` 行)重放到
   stderr —— pytest 加载 conftest(自举就跑在这段里)期间开着全局捕获, 那时写到 stderr 的会被吞(2026-12-21
   s4-verify 实测), 这一刻捕获已挂起。

6. 全 tests 根共享的公共 autouse 守卫夹具(副作用记账、通知/注册表拦截、HR 注册表隔离、GTM 探活、
   collection 期日志采集禁令) —— 计划 26-12-24-0053 repo-buckets 评审 F4/F5 从 tests/unit/conftest.py
   上提至此, 保证 tests 桶统一受保护(pytest 夹具按目录限定作用域)。

! 与 `tests/unit/conftest.py` 的分工: 本文件管启动期覆盖率闸 + 全桶公共 autouse 守卫与 collection 禁令;
  unit 那份只留 --basetemp 登记/日志禁令之外的 unit 专属夹具(web_env 等); 守卫原语单点在
  `tests/_guard_support.py`。
"""
from __future__ import annotations

import inspect
import re
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent / "unit"))

import sidefx  # noqa: E402
import _guard_support  # noqa: E402
import _tmp_bootstrap  # noqa: E402  (sys.path 注入后才能导入)
import _covgate  # noqa: E402

# 模块级自举一次; bootstrap() 自身进程内幂等(tests/unit/conftest.py 里也会调)。
_tmp_bootstrap.bootstrap()


def pytest_addoption(parser):
    """注册 `--aq-lane`(计划 26-12-29-0020 D10): 指定本轮 pytest 使用的 lane 名。

    取值不在这里消费: lane 自举发生在本文件模块导入期(早于 pytest 解析命令行), `_tmp_bootstrap` 直接从
    argv 读; lane 名校验与锁规则在 `scripts/_test_lanes.py`(非法名 rc=4, 锁被占 rc=3)。参数名单点取模块常量。
    只在本文件注册一次: 目录形参 `pytest tests` 下只有本文件是启动期加载面; `tests/unit/conftest.py`
    不重复注册(两处都注册 pytest 会报 option names already added)。
    """
    parser.addoption(
        _tmp_bootstrap.AQ_LANE_OPTION,
        action="store",
        default=None,
        help="本轮 pytest 的 lane 名(<pytest|cpp|gtm|e2e>.<段>[.<段>...], 默认 pytest.main; 见 scripts/_test_lanes.py)",
    )


def pytest_configure(config):
    mismatch = _tmp_bootstrap.debug_dir_mismatch(config.getoption("aq_lane"))
    if mismatch:
        # 选 UsageError 而不是 [WARN]: --aq-lane 是「本轮必须用这个 lane」的显式指令, 经 PYTEST_ADDOPTS / ini addopts
        # 给出时自举看不见(它只读 argv), 只警告一声就落回默认 lane, 等于带着一条被忽略的指令跑完一整轮 ——
        # 默认 lane 被占时还会报 rc=3。pytest 的用法错误出口正是 rc=4, 与非法 lane 名同码。
        raise pytest.UsageError(mismatch)
    _covgate.apply(config)
    # 自举期的非致命告警([WARN])在加载 conftest 期间被 pytest 的全局捕获吞了; 这一刻捕获已挂起, 重放到真正的 stderr。
    # 放在拒绝出口之后: UsageError 那条路 pytest 自己会把捕获内容回写, 先重放会打两遍。重放是尽力而为, 不抛。
    _tmp_bootstrap.replay_warnings()


@pytest.fixture(autouse=True)
def reap_transfer_verify_workers(monkeypatch):
    """函数级收尾: 拦 TransferVerifyCenter.start, 收尾 stop+join 它拉起的 daemon worker。

    动机(测试卫生, 非生产行为变更): 多个测试文件构造 WebUIRuntime / TransferVerifyCenter 并递交
    批次, submit_batch 会懒启动名为 transfer-verify-worker 的 daemon 线程(runtime_transfer.py:301)。
    test_transfer_verify_center.py 自带 center_factory 会 stop+join, 但其它文件(test_transfer_routes /
    test_webui_beat_signal / test_webui_delta_* / test_web_* 等)没有 —— 泄漏的 worker 会在当前
    pytest-cov 测试上下文继续跑 _worker_loop 弧, 把 runtime_transfer.py 的假足迹污染到无关用例的
    test-selection 图上(实测曾手工剔除 19 条纯噪声条目)。

    语义不变: stop() 只置 Event + warned-once 丢弃清单, 幂等; 显式测 stop 的用例照旧有效。
    - monkeypatch.setattr 打在类上, patch 自动回滚; 若某用例自己 patch 了 start, 本 wrapper 作为
      外层先记录再放行, 不破坏其语义(当前无此类用例)。
    - 对「经其它路径已 start 的中心」(如更高 scope 的 fixture): 收尾除本用例记录的中心外, 再扫一遍
      存活的 transfer-verify-worker 线程, 从线程 target 找回属主中心一并 stop+join, 保证不漏网。
    - 断言收尾后无 transfer-verify-worker 存活; 泄漏即当场让该用例失败。
    """
    import threading

    # 延迟导入: 避免 conftest 启动期就拉起 webui/runtime 的重依赖链。
    from auto_qb.webui.runtime_transfer import TransferVerifyCenter

    started = []  # 本用例里真正拉起 worker 的中心(按身份去重)
    real_start = TransferVerifyCenter.start

    def _tracking_start(self, *args, **kwargs):
        result = real_start(self, *args, **kwargs)
        worker = getattr(self, "_worker", None)
        if worker is not None and not any(center is self for center in started):
            started.append(self)
        return result

    monkeypatch.setattr(TransferVerifyCenter, "start", _tracking_start)
    try:
        yield
    finally:
        for center in started:
            center.stop()  # 幂等: 已 stop 的中心重复调用无副作用
            worker = getattr(center, "_worker", None)
            if worker is not None and worker.is_alive():
                worker.join(timeout=2.0)
        # 兜底: 经未走本 wrapper 的路径拉起、未被上面记录的中心(如 session/module 级 fixture)。
        for thread in list(threading.enumerate()):
            if thread.name != "transfer-verify-worker" or not thread.is_alive():
                continue
            owner = getattr(getattr(thread, "_target", None), "__self__", None)
            if isinstance(owner, TransferVerifyCenter):
                owner.stop()
                thread.join(timeout=2.0)
        leaked = [
            thread.name
            for thread in threading.enumerate() if thread.name == "transfer-verify-worker" and thread.is_alive()
        ]
        assert not leaked, f"transfer-verify-worker 线程泄漏(未随用例收尾): {leaked}"


# ---- 全桶公共守卫原语与钩子 (repo-buckets 评审 F4/F5: 从 tests/unit/conftest.py 上提) ----
NOTIFIER_EXECUTABLES = _guard_support.NOTIFIER_EXECUTABLES
NOTIFIER_PAYLOAD_FLAG = _guard_support.NOTIFIER_PAYLOAD_FLAG
NOTIFIER_OSASCRIPT_PHRASE = _guard_support.NOTIFIER_OSASCRIPT_PHRASE
AUMID_KEY_PREFIX = _guard_support.AUMID_KEY_PREFIX
_is_notifier_cmd = _guard_support.is_notifier_cmd
_real_run = subprocess.run
_guard_run = _guard_support.make_guard_run(lambda: _real_run)
# AUMID 键的空操作替身由 sidefx 提供 —— 记账器据此识别"被守卫拦下的调用", 两个夹具谁先安装都不影响判定
_StubRegKey = sidefx.StubRegKey

# 日志采集的 collection 禁令(计划 26-12-03-1310 §04 S2): 单点白名单 + 静态形态正则。
# 路径相对 tests 根, 覆盖 tests/unit 全部桶。
_LOG_CAPTURE_ALLOWLIST = frozenset({"unit/test_logging.py::test_capture_logs_survives_qbmanager_setup_logging"})
_RAW_LOGGER_HANDLER = re.compile(r"getLogger\s*\([^)]*\)\s*\.\s*addHandler\s*\(", re.S)


def pytest_collection_modifyitems(items):
    """collection 期禁 `caplog` 签名与裸 `getLogger(...).addHandler(...)`, 不改 logging 状态。

    扫描 tests/ 下全部桶; 对照守阵 `test_capture_logs_survives_qbmanager_setup_logging` 是唯一白名单 ——
    它靠 caplog 恒空证明"别用 caplog"的前提仍成立。既有模块 logger 自建捕获器写成两行
    (`lg = getLogger(...); lg.addHandler(...)`), 不命中本正则, 语义已安全。
    """
    tests_root = Path(__file__).resolve().parent
    violations = []
    for item in items:
        path = Path(str(getattr(item, "path", None) or item.fspath)).resolve()
        if tests_root not in path.parents:
            continue
        name = getattr(item, "originalname", item.name)
        rel = path.relative_to(tests_root).as_posix()
        if f"{rel}::{name}" in _LOG_CAPTURE_ALLOWLIST:
            continue
        obj = getattr(item, "obj", None)
        if obj is None:
            continue
        try:
            params = inspect.signature(obj).parameters
        except (TypeError, ValueError):
            params = ()
        if "caplog" in params:
            violations.append(f"{rel}::{name}: 签名含 caplog(改用 helpers.capture_logs)")
        try:
            src = inspect.getsource(obj)
        except (OSError, TypeError):
            src = ""
        if _RAW_LOGGER_HANDLER.search(src):
            violations.append(f"{rel}::{name}: 源码含 getLogger(...).addHandler(...)(改用 helpers.capture_logs)")
    if violations:
        # 用 UsageError 而非 pytest.fail: collection hook 里 fail 会被 pluggy 当 INTERNALERROR,
        # 看不出是守阵拦下的; UsageError 是干净的 ERROR 行 + 非零退出码, 且不会跑任何用例。
        raise pytest.UsageError("日志采集机械禁令: 发现 " + str(len(violations)) + " 处违例:\n  " + "\n  ".join(violations))


# 并行(xdist)下各 worker 回传的台账原文(串行跑时恒为空 —— 那时台账在 sidefx.LAST_REPORT)
_WORKER_REPORTS = []

# 台账首行形如「副作用台账: 共 2036 条, 越界 0 条」
_SIDEFX_HEAD = re.compile(r"共 (\d+) 条, 越界 (\d+) 条")


def pytest_testnodedown(node, error):
    """xdist 钩子: 收各 worker 回传的副作用台账(串行跑时不会被调用; xdist 未装时本钩子不被注册)"""
    report = (getattr(node, "workeroutput", None) or {}).get("sidefx_report")
    if report:
        _WORKER_REPORTS.append(report)


def pytest_terminal_summary(terminalreporter):
    """把副作用台账打进收尾总结 —— 没有越界时守卫是静默的, 不打印就没人知道它在工作

    !并行(xdist)下每个 worker 各跑一个会话, 而**终端总结只在控制器上产出** ⇒ worker 的台账若不回传,
    「越界 0 条」这行在日常输出里会**静默消失**(拦截仍在: 越界时 worker 自己的会话夹具已让本次运行失败,
    见 `sidefx_recorder` —— 丢的只是**可见性**)。回传走 xdist 的 `workeroutput`:
    worker 侧写进 `config.workeroutput`, 控制器侧在 `pytest_testnodedown` 里从 `node.workeroutput` 收。
    串行跑时 `pytest_testnodedown` 不会被调用, 走下面的原路径。
    """
    if _WORKER_REPORTS:
        # 汇总成一行 —— 逐 worker 打 8 行会把收尾刷屏, 而这行的用处正是"扫一眼确认越界 0";
        # 但**只要有越界就把该 worker 的全文打出来**, 否则真出事时反而看不到细节。
        total = violations = 0
        offending = []
        for i, rep in enumerate(_WORKER_REPORTS, 1):
            m = _SIDEFX_HEAD.search(rep)
            if not m:
                continue
            total += int(m.group(1))
            bad = int(m.group(2))
            violations += bad
            if bad:
                offending.append((i, rep))
        terminalreporter.write_sep("=", "测试期真实系统副作用台账 (守卫见 tests/sidefx.py)")
        terminalreporter.write_line(f"副作用台账({len(_WORKER_REPORTS)} 个并行 worker 汇总): 共 {total} 条, 越界 {violations} 条")
        for i, rep in offending:
            terminalreporter.write_line(f"--- worker {i} 有越界 ---")
            for line in rep.splitlines():
                terminalreporter.write_line(line)
        return
    report = sidefx.LAST_REPORT
    if not report:
        return
    terminalreporter.write_sep("=", "测试期真实系统副作用台账 (守卫见 tests/sidefx.py)")
    for line in report.splitlines():
        terminalreporter.write_line(line)


def _is_real_machine_session(session) -> bool:
    """真机轨会话判定: 收集到的 items **全部**带 real_machine 标。

    依据: real.run/real.suite 固定 `-m real_machine` 反选(771ee69c0 防误收集四件套③), 主套件
    addopts 固定 `-m "not real_machine"` ⇒ 两类会话天然不相交; items 取不到或为空按 unit 会话
    处理(fail-closed 朝记账器安装侧倾斜)。
    """
    items = getattr(session, "items", None) or []
    return bool(items) and all(item.get_closest_marker("real_machine") is not None for item in items)


@pytest.fixture(scope="session", autouse=True)
def sidefx_recorder(request):
    """会话级: 全程记录真实系统副作用; 收尾时如有越界项**让本次运行失败**(详见 tests/unit/conftest.py docstring 3.)

    测试可请求本夹具取用记账器(如断言"某个操作没有产生副作用")。

    **真机轨会话不装记账器**(2027-01-02, issue 27-01-01-1750 首次真机跑实测): a4dfe1a67
    (2026-12-24)把本夹具从 tests/unit/conftest.py 上提到 tests 根后, 覆盖面随之扩到 tests/real,
    而真机轨的例行动作 —— guard 探针 netstat/powershell、产品进程拉起(`-m auto_qb` 与 cpp
    二进制)、`.work` 用例目录 rmtree —— 全部本来就是**真实系统副作用**, 是该轨的存在目的;
    台账的「越界」判据是 unit 轨密闭性语义, 套到真机轨上等于每条用例收尾必红(2026-12-05
    之后的首次 real.run 才暴露, 上提到首跑之间真机轨零运行, 回归潜伏一个月)。真机轨自有一套
    守卫: real.guard 白名单/看门狗/种子红线, 规程单点 memory-bank/testing/real-machine.md §01。
    """
    if _is_real_machine_session(request.session):
        sidefx.SESSION = None
        yield None
        sidefx.LAST_REPORT = ""
        return
    recorder = sidefx.SideFxRecorder()
    sidefx.SESSION = recorder
    recorder.install()
    try:
        yield recorder
    finally:
        recorder.uninstall()
        sidefx.SESSION = None
        sidefx.LAST_REPORT = recorder.report()  # 交给 pytest_terminal_summary 打印
        # 并行时把台账回传给控制器 —— 否则终端总结(只在控制器上产出)看不到它, 「越界 0 条」会静默消失
        workeroutput = getattr(request.config, "workeroutput", None)
        if workeroutput is not None:
            workeroutput["sidefx_report"] = sidefx.LAST_REPORT
        violations = recorder.violations
        if violations:
            raise AssertionError(
                f"测试期出现 {len(violations)} 条越界的真实系统副作用"
                "(放行清单见 tests/sidefx.py, 确认新出现的副作用是必须的再到那里登记):\n" + recorder.report()
            )


@pytest.fixture(scope="session", autouse=True)
def _no_real_system_notification():
    """会话级: 通知器命令一律不启动(详见 tests/unit/conftest.py docstring 1.)"""
    subprocess.run = _guard_run
    try:
        yield
    finally:
        subprocess.run = _real_run


@pytest.fixture(scope="session", autouse=True)
def _no_real_aumid_registry_write():
    """会话级: 只把 AUMID 键的写入变成空操作, 其余注册表写入放行(详见 tests/unit/conftest.py docstring 2.)"""
    try:
        import winreg
    except ImportError:  # 非 Windows: notify 不会走 win32 后端, 无需处理
        yield
        return

    real_create_key_ex = winreg.CreateKeyEx
    real_set_value_ex = winreg.SetValueEx

    def create_key_ex(key, sub_key, *args, **kwargs):
        if str(sub_key).startswith(AUMID_KEY_PREFIX):
            return _StubRegKey()
        return real_create_key_ex(key, sub_key, *args, **kwargs)

    def set_value_ex(key, name, *args, **kwargs):
        if isinstance(key, _StubRegKey):
            return None
        return real_set_value_ex(key, name, *args, **kwargs)

    winreg.CreateKeyEx = create_key_ex
    winreg.SetValueEx = set_value_ex
    try:
        yield
    finally:
        winreg.CreateKeyEx = real_create_key_ex
        winreg.SetValueEx = real_set_value_ex


@pytest.fixture(scope="session", autouse=True)
def _isolated_hr_registry(tmp_path_factory):
    """会话级: HR 实例注册表重定向到临时目录(详见 tests/unit/conftest.py docstring 4.); 返回该路径供守阵断言

    !只 patch `auto_qb.hr.runtime` 命名空间里的引用 —— `hr.discovery.default_registry_path` 本身
    不动, 否则 `test_default_registry_path_platform_shape`(断言真实平台形态)会跟着被改掉。
    """
    from auto_qb.hr import runtime as hr_runtime

    path = str(tmp_path_factory.mktemp("hr-registry") / "registry.json")
    real = hr_runtime.default_registry_path
    # 签名随 per-clone 拆分(计划 26-11-10-0515 S1): default_registry_path(entry_id) —— 拦下
    # entry_id 参数, 整个会话仍指到同一个临时文件(隔离面不变)
    hr_runtime.default_registry_path = lambda entry_id: path
    try:
        yield path
    finally:
        hr_runtime.default_registry_path = real


@pytest.fixture(autouse=True)
def gtm_spike_isolation(monkeypatch):
    """测试期 GTM 告警取数一律「不可达」(详见 tests/unit/conftest.py docstring 5.)

    默认替身 = 保留旧段、零请求: 快照刷新用例不受本机真实 GTM 影响。要覆盖的用例在测试体内
    再 monkeypatch 本模块属性即可(后设的替身生效)。
    """
    from auto_qb.core.traffic_source import agent as _agent

    monkeypatch.setattr(_agent, "fetch_last_spike", lambda *a, **k: (False, None))
