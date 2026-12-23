"""pytest 全局夹具: 测试期禁止**真实系统副作用**。

覆盖六类 autouse 夹具(1/2/3/4/6 会话级; 第 5 类 GTM 探活是函数级) —— 拦在"真实副作用入口"之前:
1. 系统通知: 通知器进程不启动; 2. AUMID 注册表键: 不落盘; 3. 全程记账: 越界副作用直接让本次运行失败;
4. HR 实例注册表: 不写用户真实 app-data(测试的 `data_dir` 每例唯一 ⇒ 不隔离就是每例一条死条目);
5. 全局流量监视器只读探活: 不连真实 GTM 控制面; 6. 真仓坑档 `_data` 只读守阵: 整轮清单与字节不变;
另有一个函数级 autouse 夹具清 `AQ_PITFALL_INDEX_DB` / `AQ_PITFALL_MISSES`(D9 外置口不泄漏到测试)。
另外在 collection 期机械禁 `caplog` 签名与裸 `getLogger(...).addHandler(...)`(见 pytest_collection_modifyitems)。

## 1. 真实系统通知 (2026-09-18 实测)

**背景**: `notify.py` 的通知渠道在**后台线程真实执行外部命令** ——
win32 = PowerShell 调 WinRT toast / linux = `notify-send` / darwin = `osascript`。
测试里写 `PlatformChannel("linux")` 只是**换了个后端**, 并不等于"不发": 实测跑全量测试时
确实启动过 `notify-send` 进程(用 subprocess 探针抓到的)。在装了通知器的机器
(Linux 开发机 / CI)上, 那就是**真的弹出系统通知** —— 即"跑测试时弹出系统通知框"。

**处置**: 会话级把**通知载荷形态**的命令统一拦在 `subprocess.run` 之前 —— 进程不启动、
通知不弹出; 且 `PlatformChannel.send()` 仍走"发送失败"分支(返回 False, 只记 DEBUG),
与"机器上没装通知器"的表现完全一致, 调用方语义不变。
判别维度是「用来干什么」(argv 命中通知专属载荷)而非「谁」(命令名)—— 此前按裸命令名拦
`powershell`/`pwsh`, 把非通知用途的调用(port_owner 的端口探针走 `-Command` 跑
`Get-NetTCPConnection`)也在 `Popen` 构造前拦下, `sidefx` 台账漏记这条 `POPEN` ⇒
同一用例 Windows 假绿、Linux 红(issue 26-11-03-2216)。

**不拦什么**:
- 通知命令的**构造**不拦 —— `PlatformChannel._build_windows/_build_linux/_build_darwin` 照常返回命令列表,
  `test_notify_channel_*` 的命令结构断言不受影响;
- 需要真实 `subprocess.run` 行为的用例(如 `test_notify_channel_send_failure`)自行 monkeypatch
  `subprocess.run`, 会自然覆盖本夹具;
- `node --check`、powershell `-Command` 端口探针等**非通知载荷**子进程原样放行 ——
  放行后它们作为真实 `POPEN` 进 sidefx 台账, 越界照判, 不再被本守卫提前遮蔽。

## 2. AUMID 注册表键 (2026-09-18 副作用普查发现)

**背景**: `PlatformChannel("win32")` 构造时会调 `_ensure_appid_registered()` 真写
`HKCU\\Software\\Classes\\AppUserModelId\\AutoQB.UI`(通知来源显示名/图标)。
**它写完不清理** —— 每跑一次测试就在用户注册表里留一个持久键。与 `autostart` 的
`...\\CurrentVersion\\Run` 键不同: 后者由 `test_autostart_windows_registry` 在 `finally` 里
`disable()` 自清理(见 testing.md 的明文说明), 前者没有任何清理。

**处置**: 会话级把**只属于 AUMID 键**的写入变成空操作(`CreateKeyEx` 返回不落盘的替身、
`SetValueEx` 对它直接返回), 其余注册表写入**原样放行** —— 所以 `autostart` 的 Run 键
测试行为完全不变。让写入"静默成功"而不是抛异常是刻意的: `_ensure_appid_registered()`
只 catch `OSError` 并在异常时回退 `WINDOWS_TOAST_APPID_FALLBACK`, 抛异常会让
`channel._appid` 变成回退值、打乱既有断言。

**不拦什么**: 非 AUMID 键(如 `autostart` 的 Run 键)照常真实读写 —— 那是既有明文约定且自清理。

## 3. 副作用记账器 (2026-09-18 普查的临时探针固化而来)

**背景**: 1.2.都是"已经发现的"副作用。普查用的临时探针在 `%TEMP%` 里会随会话消失,
同类问题下次还得靠人肉发现。本文件把它固化成常驻守卫 —— `sidefx.py` 记账器全程记录五类
真实副作用, 收尾时按放行清单判定, **有越界项就让本次 pytest 失败**。

放行清单与判定策略见 [sidefx.py](sidefx.py) 模块 docstring; 策略本身有单测
(`tests/test_sidefx.py`), 改清单时同步。

## 4. HR 实例注册表 (2026-10-16 用户实报「发现产生很多无关条目」)

**背景**: `hr.runtime._build_discovery()` 经 `InstanceRegistry(default_registry_path(entry_id))` 把本实例
心跳登记进**用户真实 app-data**(计划 26-11-10-0515 S1 起 = `%LOCALAPPDATA%/auto-qb-hr/<entry_id>.json`
按 clone 拆分; 旧共享文件 instances.json 已退役)。条目 id 是
`sha1(config.data_dir)[:12]`, 而测试的 `data_dir` 是**每个用例唯一的 `tmp_path`** ⇒ 每个用例都算
「一个全新实例」, upsert 的去重键对不上, 只能新增 —— 实测跑一次 `test_hr_runtime.py` 就往真实
文件追加 **24 条**死条目(端口随机 / token 随机 / 永不再心跳)。累积到 684 条后, 扩展「立即发现」
在 `INSTANCE_TTL_S`(120s)窗口内把整批死条目当存活实例整批采纳: 列表里全是无关条目, 且后端按
文件序(最后心跳升序)返回 ⇒ `instances[0]` 恒为最旧的死实例 ⇒ 主实例自测报 `Failed to fetch`。
旧形态只有 `test_hr_discovery._isolate_registry` 一个文件做了隔离, 其余文件全部漏网。

**处置**: 会话级把 `auto_qb.hr.runtime` 命名空间里的 `default_registry_path` 指向临时目录。
**只 patch runtime 的引用**, 不动 `hr.discovery.default_registry_path` 本身 —— 所以
`test_default_registry_path_platform_shape` 仍能断言真实平台形态; 需要**逐用例**独立文件的用例
(如 `test_hr_discovery._isolate_registry`)照旧 monkeypatch, 会自然覆盖本夹具。

**不拦什么**: 生产路径照旧; 用户真实注册表与 `auto-qb-data/` 一个字节都不写。

## 5. 全局流量监视器只读探活 (2026-11-03, 计划 26-11-03-1102 S7b)

**背景**: 流量快照 `refresh()` 新增了告警段取数(`agent.fetch_last_spike()`, 只读 `GET /status`)。
指针放在**用户级平台目录**(`endpoint.json`), 本机若真装着 GTM, 既有刷新用例就会连上真实控制面 ——
用例结果随机器状态漂移(有没有工具、工具有没有 `last_spike`)。

**处置**: 函数级 autouse 把 `agent.fetch_last_spike` 换成恒 `(False, None)` 的替身(= 不可达,
保留旧段、不发请求)。需要真实行为的用例(`fetch_last_spike` 的失败矩阵 / 快照告警段 T28-T34)
自行再 `monkeypatch.setattr` 覆盖本夹具。

**不拦什么**: 回环 HTTP 仍在 `sidefx` 放行面内(真需要连本机假服务时照旧); 本夹具只钉 GTM 取数这一个入口。

## 6. 日志采集的 collection 禁令 (2026-12-03, 计划 26-12-03-1310 S2)

**背景**: caplog 依赖 root 传播, 而 `setup_logging` 清 root handlers / root 出厂 level=WARNING /
xdist 邻居改全局日志状态三层伤害面叠加, 日志断言会偶发落空或恒空(坑档复发 3 次)。
统一出口 `helpers.capture_logs` 直挂模块 logger 并显式设级, 已全量迁移完毕。

**处置**: collection 期扫每个用例的签名与源码, 发现 `caplog` 参数或裸
`getLogger(...).addHandler(...)` 即让收集失败 —— 只查静态形态, 不碰 logging 状态;
白名单单点 = `test_logging.py::test_capture_logs_survives_qbmanager_setup_logging`
(它是坑存在性的对照守阵, 故意保留 caplog)。既有 `lg = getLogger(...); lg.addHandler(...)`
那些模块 logger 自建捕获器是另一语义, 不在本禁令内。
"""
import functools
import inspect
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

import sidefx

# flaky 治理单点(计划 26-11-05-0118 S1): 统一假钟夹具注册进全局命名空间 ——
# 用例直接 `def test_x(fake_clock):` 即用; 条件轮询 helper 直连 `from clock import wait_until`
# (单一实现在 tests/clock.py), 详见 tests/clock.py 的用法规范。
from clock import fake_clock  # noqa: F401  (pytest 夹具再导出)

# 临时目录自举 + 写重型互斥锁(计划 26-11-02-0657): 必须在任何插件固化 tempfile 缓存前跑,
# 模块级调用一次; 外部 TMPDIR 不含自举标记 → 警告后忽略并自举接管; 实例目录 / 写重型锁被占 → rc=3;
# 接管锁等不到(另一个会话正接管中)或锁文件打不开 → 同样 rc=3;
# 排障参数 --aq-tmp-dir 形态不对时 rc=4(选项由 tests/conftest.py 注册, 这里从 argv 读)。
import _tmp_bootstrap

import _covgate

# 自举前的系统 temp 快照: 必须在 `_tmp_bootstrap.bootstrap()` **之前**捕获 —— bootstrap()
# 会把 `TMPDIR` 改写成实例目录(`<系统temp>/auto-qb-tests/<hash8>`, 每 clone 一个固定目录), 之后
# `tempfile.gettempdir()` 返回实例目录而不是系统 temp。拿调用期的 gettempdir() 当 `--basetemp`
# 越界判据, 会把「系统 temp 内但在实例根外」误判成越界(见 `_system_temp_ref_roots`)。
# 计划 26-12-06-0854 §04 S1: 自举上提到 tests/conftest.py 后, 本文件的本地快照会晚于自举;
# 快照改由 `_tmp_bootstrap` 在模块导入期捕获(早于任何 bootstrap), 这里只取用。
_SYSTEM_TEMP_SNAPSHOT = _tmp_bootstrap.SYSTEM_TEMP_SNAPSHOT

_tmp_bootstrap.bootstrap()

# 覆盖率闸阈值单点在 _covgate(计划 26-12-06-0854 §04 S1); 这里再导出一次, 保持
# `tests/unit/conftest.py::COVERAGE_FLOOR_*` 仍可被 pitfalls / 基线切片按此路径检索。
from _covgate import COVERAGE_FLOOR_OTHER, COVERAGE_FLOOR_WIN  # noqa: E402,F401

# 通知器可执行名(小写、不含 .exe): 与 notify.PlatformChannel 的三个平台后端一一对应。
# !只作 _is_notifier_cmd 的第一道筛, 不单独成判据 —— powershell/pwsh 还有非通知用途,
# 最终判据是「argv 命中通知载荷形态」(见该函数 docstring / 模块 docstring 1.)。
NOTIFIER_EXECUTABLES = frozenset({"notify-send", "osascript", "powershell", "pwsh"})

# 通知载荷特征(与 notify.PlatformChannel._build_* 的 argv 形态一一对应):
# - windows: powershell -EncodedCommand <toast 脚本双 base64> —— -EncodedCommand 是 toast 专用
#   传递通道(port_owner 的端口探针走 -Command, 非通知用途, 不得误拦);
# - darwin: osascript -e 'display notification ...' —— 按脚本短语认;
# - linux: notify-send 没有非通知用途, 命中命令名即算。
NOTIFIER_PAYLOAD_FLAG = "-encodedcommand"
NOTIFIER_OSASCRIPT_PHRASE = "display notification"

# AUMID 键前缀: PlatformChannel("win32") 构造时会真写这个键(见模块 docstring 2.)
AUMID_KEY_PREFIX = "Software\\Classes\\AppUserModelId\\"

_real_run = subprocess.run


def _system_temp_ref_roots():
    """`--basetemp` 越界告警的参照集(已归一): 自举前快照 + `/tmp`、`/var/tmp` + 候选的系统 temp 项。

    不能用调用期的 `tempfile.gettempdir()` 当判据: bootstrap() 已把 TMPDIR 改写成实例根,
    gettempdir() 返回实例根而非系统 temp。POSIX 上 `TMP`/`TEMP` 常未设, 所以必须靠自举前快照
    兜住「系统 temp 内但在实例根外」这一情形。
    """
    raw = list(_SYSTEM_TEMP_SNAPSHOT) + ["/tmp", "/var/tmp"]
    for drive, _sub in _tmp_bootstrap.TMP_ROOT_CANDIDATES:
        if drive is None:  # 系统 temp 候选: 自举前的 gettempdir 即其解析值(快照首位)
            raw.append(_SYSTEM_TEMP_SNAPSHOT[0])
    roots = []
    for value in raw:
        try:
            roots.append(sidefx._norm_path(value))
        except (OSError, ValueError):
            continue
    return roots


def _path_under_any(path, roots) -> bool:
    try:
        target = sidefx._norm_path(path)
    except (OSError, ValueError):
        return False
    for root in roots:
        if target == root or target.startswith(root.rstrip("\\/") + os.sep):
            return True
    return False


def _register_basetemp(config) -> None:
    """把生效的 `--basetemp` 登记进 sidefx 临时根集; 落点越界时打一行 `[WARN]`(S1a/S1b)。

    !登记点必须是这里(pytest_configure): 目录形参(`pytest tests -n 8`, 闸门默认口径)下
    controller 不加载本 conftest, worker 的 `sys.argv` 只有 `['-c']` —— 在
    `_tmp_bootstrap.bootstrap()` 里解析 argv 会整个空转; 而 `config.option.basetemp` 在 worker
    里是权威值(`<master>/popen-gwN`)。与 `sidefx_recorder` 同文件同加载面, 登记到谁就护到谁。

    !不做存在性前置: pytest 首次取 `tmp_path` 才创建 basetemp(已存在会先 `rm_rf`), 配置期
    该目录必然不存在。越界只告警、不拒绝、不改写路径(显式参数不替用户改道)。
    """
    basetemp = getattr(config.option, "basetemp", None)
    if not basetemp:
        return
    sidefx.register_temp_root(basetemp)
    if _path_under_any(str(basetemp), _system_temp_ref_roots()):
        return
    print(
        f"[WARN] --basetemp 落在系统 temp 之外: {basetemp!r}。"
        f"已并入临时根集, 不再是假红来源(不拒绝、不改写路径)。",
        file=sys.stderr,
    )


def pytest_configure(config):
    """覆盖率闸按平台定档 —— 两侧分母天然不同, 单一阈值必有一侧恒红。

    实测(2026-10-30): Windows 侧 99.27%, Linux 侧 **98.74%**。差额几乎全在**Windows 独有代码**:
    `infra/alias_fs.py` 的 ctypes / junction 封装一项就 91 语句 + 25 分支(占差额 ~3/4), 另有
    autostart 注册表后端、relocate_journal、traffic_sample 等。这些行在 Linux 上**跑不到**, 也不该
    为它们编假测试 —— 于是 ubuntu CI 在 `--cov-fail-under=99` 下**恒红**(实测
    `FAIL Required test coverage of 99% not reached. Total coverage: 98.74%`), 而同一阈值对
    Windows 是有效卡口。⇒ 分档: 档位数字**不写在这里**, 单点在 `_covgate.COVERAGE_FLOOR_WIN` /
    `COVERAGE_FLOOR_OTHER`(当前 Windows 99.5 / 其余 99.0 —— 2026-12-06 覆盖债补测后抬回原档,
    见 issue 26-12-06-0925-test-coverage-debt-99-26)。口径与
    `tools/global-traffic-monitor` 的「双 OS 阈值取较低者」一致。

    !闸值单点(计划 26-12-06-0854 §04 S1): 阈值与 retarget 收进 `tests/unit/_covgate.py::apply`,
    本钩子只做 basetemp 登记 + 转调; tests/conftest.py(仓库 tests 根, xdist controller 启动期也会
    加载)调同一 apply, 保证 `pytest tests -n 8` 下闸门真正生效。
    显式传 `--cov-fail-under=<非零>` 时让路; `=0` 按「未设」处理 —— pytest-cov 自己就把 0 当
    「不卡」(`> 0` 才判), 语义一致。要彻底不测覆盖率用 `--no-cov`。

    !为什么改的是**插件实例**而不是 `config.option`(机制见 `_covgate.apply`): pytest-cov 在
    `pytest_load_initial_conftests` 阶段就用**早期解析的命名空间**建好了 `_cov` 插件, 之后只读
    自己那份 —— 改 `config.option` 不生效, 必须取插件对象改它的 `options`。
    """
    _register_basetemp(config)  # --basetemp 登记进 sidefx 临时根集 + 越界一行 [WARN](S1a/S1b)
    _covgate.apply(config)  # 覆盖率闸单点: retarget + 平台阈值(幂等; 见 tests/unit/_covgate.py)


# 日志采集的 collection 禁令(计划 26-12-03-1310 §04 S2): 单点白名单 + 静态形态正则。
# 路径相对 tests/unit, 保证从仓库根跑全量或从子目录定向跑时 nodeid 形态一致。
_LOG_CAPTURE_ALLOWLIST = frozenset({"test_logging.py::test_capture_logs_survives_qbmanager_setup_logging"})
_RAW_LOGGER_HANDLER = re.compile(r"getLogger\s*\([^)]*\)\s*\.\s*addHandler\s*\(", re.S)


def pytest_collection_modifyitems(items):
    """collection 期禁 `caplog` 签名与裸 `getLogger(...).addHandler(...)`, 不改 logging 状态。

    只扫 tests/unit 下的用例(本 conftest 对全量收集的每个 item 都会被调用); 对照守阵
    `test_capture_logs_survives_qbmanager_setup_logging` 是唯一白名单 —— 它靠 caplog 恒空
    证明"别用 caplog"的前提仍成立。既有模块 logger 自建捕获器写成两行
    (`lg = getLogger(...); lg.addHandler(...)`), 不命中本正则, 语义已安全。
    """
    unit_root = Path(__file__).resolve().parent
    violations = []
    for item in items:
        path = Path(str(getattr(item, "path", None) or item.fspath)).resolve()
        if unit_root not in path.parents:
            continue
        name = getattr(item, "originalname", item.name)
        rel = path.relative_to(unit_root).as_posix()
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


def _is_notifier_cmd(cmd) -> bool:
    """argv 是否命中**通知载荷形态**(判「用来干什么」, 不是「谁」—— 动机见模块 docstring 1.)

    与 `notify.PlatformChannel._build_windows/_build_darwin` 的 argv 形态一一对应;
    notify-send 没有非通知用途, 命中命令名即算。非 list/tuple(如 shell=True 的命令串)
    与旧守卫同口径: 不拦(真实执行后由 sidefx 台账按 POPEN 记账判定)。
    """
    if not isinstance(cmd, (list, tuple)) or not cmd:
        return False
    exe = os.path.basename(str(cmd[0])).lower().removesuffix(".exe")
    if exe not in NOTIFIER_EXECUTABLES:
        return False
    if exe == "notify-send":
        return True
    return any(str(a).lower() == NOTIFIER_PAYLOAD_FLAG or NOTIFIER_OSASCRIPT_PHRASE in str(a).lower() for a in cmd[1:])


def _guard_run(cmd, *args, **kwargs):
    """拦掉通知载荷(抛 OSError 等价于"机器上没装通知器"); 其余子进程原样交给真实 subprocess.run"""
    if _is_notifier_cmd(cmd):
        raise FileNotFoundError(2, "测试期禁止真实系统通知(conftest 拦截)", cmd[0])
    return _real_run(cmd, *args, **kwargs)


# AUMID 键的空操作替身由 sidefx 提供 —— 记账器据此识别"被守卫拦下的调用", 两个夹具谁先安装都不影响判定
_StubRegKey = sidefx.StubRegKey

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


@pytest.fixture(scope="session", autouse=True)
def sidefx_recorder(request):
    """会话级: 全程记录真实系统副作用; 收尾时如有越界项**让本次运行失败**(详见模块 docstring 3.)

    测试可请求本夹具取用记账器(如断言"某个操作没有产生副作用")。
    """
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
    """会话级: 通知器命令一律不启动(详见模块 docstring 1.)"""
    subprocess.run = _guard_run
    try:
        yield
    finally:
        subprocess.run = _real_run


@pytest.fixture(scope="session", autouse=True)
def _no_real_aumid_registry_write():
    """会话级: 只把 AUMID 键的写入变成空操作, 其余注册表写入放行(详见模块 docstring 2.)"""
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
    """会话级: HR 实例注册表重定向到临时目录(详见模块 docstring 4.); 返回该路径供守阵断言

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


# ---- D8/D9 真仓只读守阵 (计划 26-12-19-0719): 本进程不得写真仓 memory-bank/pitfalls/_data ----
# 两道, 判据实现单点在 kb_test_support:
#   (1) 写入口绊线 —— conftest 加载即装, 覆盖 import / collection / 全部用例, 进程级不卸载:
#      pitfall_index.ensure_index 与 pitfall_find.log_miss 的落点解析到真仓 _data 之下时当场报错,
#      错误里带 PYTEST_CURRENT_TEST(按用例归因)。只判「本进程写没写」, 不受并行会话的生产 kb.find 影响。
#   (2) 快照层 —— 会话级 autouse 夹具收尾比对; 跑前快照在本块(conftest 加载时)取, 早于任何测试模块
#      import; 兜绊线管不到的写穿(子进程、绕开写入口直接写文件), 生产合法差异(db / _misses.jsonl
#      纯追加)只告警。
# 此前只有快照层、且跑前快照取在首个用例 setup 时: 窗口既漏 import/collection 期, 又会把并行会话的
# 一次零命中 kb.find 判成「被测试写穿」(假红且无归因)。
_MB_SKILL_SCRIPTS = Path(__file__).resolve().parents[2] / ".agents" / "skills" / "memory-bank" / "scripts"
if str(_MB_SKILL_SCRIPTS) not in sys.path:
    sys.path.append(str(_MB_SKILL_SCRIPTS))

import pitfall_find as _pf  # noqa: E402
import pitfall_index as _pi  # noqa: E402
from kb_test_support import (  # noqa: E402
    PITFALL_DATA,
    assert_real_data_unchanged,
    real_data_snapshot,
    real_miss_log_bytes,
)


def _install_real_pitfall_data_tripwire() -> None:
    """守阵(1): 包住两个写入口(不是解析点 —— 只解析不写的调用不触发), 落点在真仓 _data 之下即报错。"""
    real_root = PITFALL_DATA.resolve()

    def _check(kind: str, target) -> None:
        resolved = Path(target).resolve()
        if resolved == real_root or real_root in resolved.parents:
            raise AssertionError(
                f"真仓 memory-bank/pitfalls/_data 被测试写穿: 本进程要把{kind}写到 {resolved} "
                f"(用例: {os.environ.get('PYTEST_CURRENT_TEST', 'import/collection 阶段')})。"
                " 只读用例必须把索引 db / _misses.jsonl 落点外置到 tmp "
                "(pitfall_index.ensure_index(db_path=...) 或 AQ_PITFALL_INDEX_DB, "
                "pitfall_find.resolve_misses_path 或 AQ_PITFALL_MISSES)"
            )

    real_ensure_index = _pi.ensure_index
    real_log_miss = _pf.log_miss

    @functools.wraps(real_ensure_index)
    def ensure_index(root, *, force=False, db_path=None):
        _check("索引 db ", _pi.resolve_db_path(Path(root), db_path))
        return real_ensure_index(root, force=force, db_path=db_path)

    @functools.wraps(real_log_miss)
    def log_miss(path, *args, **kwargs):
        _check("零命中落盘 ", path)
        return real_log_miss(path, *args, **kwargs)

    _pi.ensure_index = ensure_index
    _pf.log_miss = log_miss


_install_real_pitfall_data_tripwire()

# 跑前快照: conftest 加载时取(早于本目录全部测试模块 import / collection), 会话收尾比对
_REAL_PITFALL_DATA_AT_START = real_data_snapshot()
_REAL_MISS_LOG_AT_START = real_miss_log_bytes()


@pytest.fixture(scope="session", autouse=True)
def _real_pitfall_data_guard():
    """会话级 D8/D9 守阵(快照层): 收尾比对跑前快照, 条目/词表/目录变了或 `_misses.jsonl` 被截断改写即判红。

    新加直读真仓的模块自动受保护; 本进程经写入口的写穿由绊线 `_install_real_pitfall_data_tripwire`
    当场拦并按用例归因(见上)。
    """
    yield
    assert_real_data_unchanged(
        _REAL_PITFALL_DATA_AT_START,
        real_data_snapshot(),
        miss_log_before=_REAL_MISS_LOG_AT_START,
        data_dir=PITFALL_DATA,
    )


@pytest.fixture(autouse=True)
def no_pitfall_placement_env(monkeypatch):
    """函数级: 清掉两个 D9 外置口, 外部导出的环境变量不得重定向任何用例的 db / `_misses.jsonl` 落点。

    需要外置的用例自己 `monkeypatch.setenv` 覆盖(如 test_kb_pit_find.real_corpus, 夹具/用例体内
    后设仍生效, 且收尾复原)。名字取脚本常量, 改名时这里跟着变; 常量与对外文档化的环境变量名的
    对账钉在 test_kb_pit_find.test_conftest_d9_env_cleared_and_guard_wired。
    """
    monkeypatch.delenv(_pi.DB_ENV_VAR, raising=False)
    monkeypatch.delenv(_pf.MISSES_ENV_VAR, raising=False)


@pytest.fixture(autouse=True)
def gtm_spike_isolation(monkeypatch):
    """测试期 GTM 告警取数一律「不可达」(详见模块 docstring 5.)

    默认替身 = 保留旧段、零请求: 快照刷新用例不受本机真实 GTM 影响。要覆盖的用例在测试体内
    再 monkeypatch 本模块属性即可(后设的替身生效)。
    """
    from auto_qb.core.traffic_source import agent as _agent

    monkeypatch.setattr(_agent, "fetch_last_spike", lambda *a, **k: (False, None))


@pytest.fixture()
def web_env(tmp_path, request):
    """带 TestClient 的 WEB 环境(manager 替身 + 密钥已生成)

    **单点扩参数**(issue 26-10-21-0502-refactor-test-web-env-param-dup): 经 indirect
    参数化传 ``request.param``(dict), 只给「形态」参数, 默认路径与参数化前逐字等价:

    - ``config_text``: 配置文本, 缺省 ``WEB_ENV_CONFIG_TEXT``(即本夹具此前硬编码那段,
      现与 webui_helpers 单点常量同一份);
    - ``client_addr``: TestClient 对端地址, 缺省 None = starlette 缺省 ``testclient``
      (与参数化前逐字等价)。鉴权用例要 loopback 免鉴权/跨站闸分支时显式传
      ``("127.0.0.1", 50000)`` —— 缺省对端非 loopback, 缺省 Host=testserver 也不在
      白名单(坑档 kb.pit show web-auth-test-forms-testclient-loopback)。

    同一 app 上要第二个对端(remote 等)不新建装配: ``TestClient(client.app, client=...)``
    (既有约定, 见 test_web_auth.test_config_public_endpoint_no_auth)。
    ``web.skip_local_verify`` 由鉴权闸 **per-request** 读(create_app 装配期不读配置),
    用例拿到底座后自行置位即可, 无需重建 app。
    """
    from fastapi.testclient import TestClient

    from auto_qb.webui import create_app, ensure_web_token
    # 延迟导入(issue 26-12-21-0425 重尾): webui_helpers 会拉起 auto_qb.webui/fastapi 重依赖链(~1s),
    # 只在本夹具用; 放模块级会让每个 pytest 进程(含 xdist controller/worker 与嵌套 pytest)都付一次。
    from webui_helpers import WEB_ENV_CONFIG_TEXT, _make_web_manager

    params = getattr(request, "param", None) or {}
    mgr = _make_web_manager(tmp_path, params.get("config_text", WEB_ENV_CONFIG_TEXT))
    mgr.web.token = ensure_web_token(mgr)
    app = create_app(mgr)
    client_addr = params.get("client_addr")
    client = TestClient(app) if client_addr is None else TestClient(app, client=client_addr)
    return mgr, client


def pytest_sessionfinish(session, exitstatus):
    """写重型锁双释放之一(另一是 _tmp_bootstrap 内 atexit; 被强杀时靠下一位僵尸自愈)。"""
    _tmp_bootstrap.pytest_session_finish_hook()
