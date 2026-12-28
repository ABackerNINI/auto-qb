"""test_sidefx 测试计划: 测试期真实系统副作用的**记账与判定策略**(tests/sidefx.py)

**背景**: 2026-09-18 用户报"测试时会弹出系统通知框", 修完后做了一次全量副作用普查,
又挖出 AUMID 注册表键真写且不清理。普查用的探针在临时目录里会随会话消失, 于是把能力固化成
`tests/sidefx.py`(记账器 + 放行清单) + `tests/conftest.py` 的会话夹具(收尾有越界项就失败)。

## 测试计划(每个测试函数一条)
- test_sidefx_is_temp_path: 临时目录判定, 含 Windows `\\\\?\\` 长路径前缀(普查时 157 条假阳性的根因)
- test_sidefx_temp_roots_follow_tmpdir_switch: 导入后切 TMPDIR(串行 bootstrap 晚于 import sidefx)按当前根重算, 不沿用导入时快照
- test_sidefx_register_temp_root_makes_path_temp: 登记根(如越界 --basetemp)后 `is_temp_path(<basetemp>/x)` 为真, 且幂等去重
- test_sidefx_register_temp_root_invalidates_cache: 登记必须改变 `_roots_signature` ⇒ 已有 `_ROOTS_CACHE` 失效重算
- test_sidefx_unregistered_root_still_flagged: 未登记时行为不变, 临时根外的删除/建链仍判越界
- test_register_basetemp_wiring_and_hook_pin: 接线守阵(评审 F1) —— 假 config 验 _register_basetemp 真读 option.basetemp 并登记/越界打 WARN; 静态钉 pytest_configure 保留调用与快照早于 bootstrap(删接线原语单测照旧绿)
- test_path_under_any_boundaries_and_ref_roots: 参照集边界(评审 F5) —— 根/子路径/同前缀兄弟/尾分隔符 + 参照集合成来源(快照 + /tmp + /var/tmp)
- test_sidefx_is_loopback: 回环地址判定(放行 127.* / ::1 / localhost, 拒绝 0.0.0.0 与局域网)
- test_sidefx_policy_allows_known_effects: 放行清单逐条 —— node 子进程 / 外部 explorer.exe / autostart Run 键 / 临时目录删除与建链 / 回环监听
- test_sidefx_policy_flags_unknown_effects: 越界判定逐条 —— 通知器进程 / AUMID 键 / 其它值名 / 非临时目录删除与建链 / 非回环监听
- test_sidefx_recorder_installed_and_records: 会话夹具已安装且真在记账(删临时文件应留 FSDEL 记录)
- test_sidefx_rmtree_dir_fd_entries_not_flagged: rmtree 的 dir_fd 相对条目不判越界(POSIX fd 版实现传纯文件名, 不补 dir_fd 会全误判)
- test_sidefx_launch_entry_points_wrapped: `os.startfile`/`webbrowser.open` 已接进记账器(只验证包装关系, 不真调用 —— 那会真弹窗口)
- test_sidefx_connect_entry_points_wrapped: `socket.connect`/`create_connection` 已接进记账器(只验证包装关系, 不真连外网)
- test_sidefx_recorder_install_uninstall_restores: 装卸安全 —— uninstall 还原各入口, 不污染后续
- test_sidefx_aumid_write_is_stubbed: AUMID 键写入被拦成 StubRegKey; 且它**不在**放行清单(真落盘即越界)
- test_sidefx_report_shape: 台账报告可读(总数/越界数/分类计数)
- test_sidefx_ram_scratch_allowed_and_outside: 内存盘纯写面(RAM_SCRATCH_ROOTS)放行/越界双验 —— 探针删除与建链在内存盘落点不判越界(盘符路径语义前提, 放行半边按生产 _in_ram_scratch 同源门控), 面外照旧
"""
import os
import tempfile

import pytest

import sidefx

from helpers import unit_conftest as _loaded_unit_conftest

# 临时根外的确定性落点(与 --basetemp 假红同族): 不在系统 temp / /tmp / /var/tmp 任一根下
_OUTSIDE_TEMP = "C:/aqb-sidefx-probe-outside" if os.name == "nt" else "/aqb-sidefx-probe-outside"


@pytest.fixture()
def _restore_registered_roots():
    """隔离并还原登记表与根缓存, 避免登记类用例污染同会话其它用例

    setup 先清空: 用 `--basetemp` 跑验收档时 `pytest_configure` 已把真实落点登记进来,
    不清空会让「未指定 basetemp 时不登记」的断言假红 —— 恰在要验的越界场景下整档失败。
    teardown 仍还原到会话原值(含那条真实登记), 不影响同会话其它用例。
    """
    saved = list(sidefx._REGISTERED_TEMP_ROOTS)
    sidefx._REGISTERED_TEMP_ROOTS[:] = []
    sidefx._ROOTS_CACHE = None
    try:
        yield
    finally:
        sidefx._REGISTERED_TEMP_ROOTS[:] = saved
        sidefx._ROOTS_CACHE = None


def test_sidefx_is_temp_path(tmp_path):
    """临时目录判定: 含 Windows 扩展长度前缀 `\\\\?\\`(abspath 不剥它, 直接比前缀会误判)"""
    assert sidefx.is_temp_path(tempfile.gettempdir())
    assert sidefx.is_temp_path(tmp_path), "pytest 的 tmp_path 也在临时目录下"
    assert sidefx.is_temp_path(os.path.join(tempfile.gettempdir(), "x", "y"))
    # 关键回归点: 普查时 157 条"仓库外删除"其实是这个前缀导致的假阳性
    assert sidefx.is_temp_path("\\\\?\\" + tempfile.gettempdir())
    assert not sidefx.is_temp_path("C:/Windows/System32")
    assert not sidefx.is_temp_path("/etc/passwd")


def test_sidefx_temp_roots_follow_tmpdir_switch(tmp_path, monkeypatch):
    """临时根按当前 TMPDIR 重算, 不能固化为导入时快照(2026-11-02 串行 12 条假阳性的回归点)

    复现条件: `tests/conftest.py` 先 `import sidefx`(此刻 `tempfile.gettempdir()` 仍是系统 temp),
    紧接着 `_tmp_bootstrap.bootstrap()` 才把 `TMPDIR` 切到 lane 目录。旧实现把根集合固化在导入时
    ⇒ 串行 `-n 0` 下 lane 目录内的删除/建链全被判"临时目录外"; 并行 xdist worker 导入时 TMPDIR
    已就位, 所以只有串行暴露。
    """
    stale = [sidefx._norm_path("C:/Windows/definitely-not-a-temp-root")]
    monkeypatch.setattr(sidefx, "_ROOTS_CACHE", (sidefx._roots_signature(), stale))
    assert not sidefx.is_temp_path(tmp_path), "构造的陈旧快照不应含 tmp_path"
    monkeypatch.setenv("TMPDIR", str(tmp_path))
    monkeypatch.setattr(tempfile, "tempdir", None)
    assert sidefx.is_temp_path(tmp_path), "TMPDIR 切换后必须按当前根重算, 不得沿用导入时快照"


def test_sidefx_register_temp_root_makes_path_temp(_restore_registered_roots):
    """登记后的根纳入临时根集: basetemp 越界时 tmp_path 内的路径也必须判为临时(S1a)

    回归点(2026-12-04 复现): `--basetemp` 落在系统 temp 之外时, `tmp_path` 内的删除/建链
    全被判越界, 会话夹具收尾让整轮假红。登记生效落点后由构造保证「tmp_path 必在临时根内」。
    """
    assert not sidefx.is_temp_path(_OUTSIDE_TEMP), "前置: 未登记前该落点不在临时根集内"
    sidefx.register_temp_root(_OUTSIDE_TEMP)
    assert sidefx.is_temp_path(_OUTSIDE_TEMP)
    assert sidefx.is_temp_path(os.path.join(_OUTSIDE_TEMP, "x"))
    assert not sidefx.is_violation(("FSDEL", os.path.join(_OUTSIDE_TEMP, "x")))
    # 幂等/去重: 重复登记(含带尾分隔符)只留一份归一化值
    sidefx.register_temp_root(_OUTSIDE_TEMP)
    sidefx.register_temp_root(_OUTSIDE_TEMP + os.sep)
    assert sidefx._REGISTERED_TEMP_ROOTS.count(sidefx._norm_path(_OUTSIDE_TEMP)) == 1


def test_sidefx_register_temp_root_invalidates_cache(_restore_registered_roots):
    """登记必须改变 `_roots_signature` ⇒ 已有 `_ROOTS_CACHE` 失效重算(S1c)

    签名不含登记值时缓存不失效, 先填充过缓存的会话里新登记永远不生效 —— 登记形同虚设。
    """
    outside = _OUTSIDE_TEMP + "-cache"
    assert not sidefx.is_temp_path(outside), "先填充一次缓存(此刻该落点不在根集)"
    before = sidefx._roots_signature()
    sidefx.register_temp_root(outside)
    after = sidefx._roots_signature()
    assert after != before, "签名必须含登记值, 否则缓存不失效"
    assert sidefx._norm_path(outside) in after
    assert sidefx.is_temp_path(outside), "登记后即便已有缓存也必须重算命中"


def test_sidefx_unregistered_root_still_flagged(_restore_registered_roots):
    """未登记时行为不变: 临时根外的删除/建链仍判越界(守卫宁可误报也不漏报)"""
    outside = _OUTSIDE_TEMP + "-unregistered"
    assert not sidefx.is_temp_path(outside)
    assert sidefx.is_violation(("FSDEL", os.path.join(outside, "x")))
    assert sidefx.is_violation(("SYMLINK", os.path.join(outside, "link")))


def test_register_basetemp_wiring_and_hook_pin(_restore_registered_roots, capsys, request):
    """接线守阵(评审 F1): 原语单测照不到 conftest 的接线, 这里补上 —— 假 config 走一遍
    _register_basetemp, 并静态钉住 pytest_configure 必须保留该调用。
    """
    import re
    from pathlib import Path
    from types import SimpleNamespace

    unit_conftest = _loaded_unit_conftest(request)

    fake = SimpleNamespace(option=SimpleNamespace(basetemp=None))
    unit_conftest._register_basetemp(fake)
    assert not sidefx._REGISTERED_TEMP_ROOTS, "未指定 --basetemp 时不登记"
    assert "[WARN]" not in capsys.readouterr().err

    outside = _OUTSIDE_TEMP + "-wired"
    fake.option.basetemp = outside
    unit_conftest._register_basetemp(fake)
    assert sidefx.is_temp_path(outside), "假 config 的 basetemp 必须真被登记(接线点生效)"
    err = capsys.readouterr().err
    assert "[WARN]" in err and "已并入临时根集" in err, "越界必须留下一行可见告警"

    # 独立来源取系统 temp, 不用生产代码自己的快照自证 —— 快照被挪到 bootstrap 之后时这里必须红。
    # lane 自举已把 TEMP/TMP/TMPDIR 改写成 lane 目录, 不能再拿 env 当系统 temp;
    # 从 LOCALAPPDATA(POSIX 用 /tmp) 独立拼出系统 temp, 与生产快照无共享来源。
    if os.name == "nt":
        local_appdata = os.environ.get("LOCALAPPDATA"
                                      ) or os.path.join(os.environ.get("USERPROFILE", ""), "AppData", "Local")
        independent_system_temp = os.path.join(local_appdata, "Temp")
    else:
        independent_system_temp = "/tmp"
    inside = os.path.join(independent_system_temp, "bt-inside-independent")
    fake.option.basetemp = inside
    unit_conftest._register_basetemp(fake)
    assert "[WARN]" not in capsys.readouterr().err, "系统 temp 内的落点不该告警"

    src = (Path(__file__).resolve().parent / "conftest.py").read_text(encoding="utf-8")
    hook = re.search(r"def pytest_configure\(config\):(.*?)(?=\n\ndef |\Z)", src, re.S)
    assert hook and "_register_basetemp(config)" in hook.group(1), \
        "pytest_configure 丢了 _register_basetemp 调用(接线一断, 原语单测照旧绿)"
    snap_at = src.find("_SYSTEM_TEMP_SNAPSHOT =")
    boot_match = re.search(r"^_tmp_bootstrap\.bootstrap\(\)", src, re.M)  # 行首调用, 不认注释里的同名串
    assert snap_at != -1 and boot_match and snap_at < boot_match.start(), \
        "系统 temp 快照必须在 bootstrap() 之前捕获 —— 之后 gettempdir() 已变成实例根, 告警参照系静默退化"


def test_path_under_any_boundaries_and_ref_roots(request):
    """参照集判定的边界(评审 F5): 根本身/子路径/同前缀兄弟/尾分隔符, 以及参照集的合成来源"""
    unit_conftest = _loaded_unit_conftest(request)

    root = sidefx._norm_path(_OUTSIDE_TEMP + "-bounds")
    assert unit_conftest._path_under_any(root, [root]), "根本身应命中"
    assert unit_conftest._path_under_any(os.path.join(root, "child"), [root]), "根下子路径应命中"
    assert not unit_conftest._path_under_any(root + "-evil", [root]), \
        "同前缀兄弟目录不得命中(裸 startswith(root) 会退化为误判)"
    assert unit_conftest._path_under_any(root + os.sep, [root]), "带尾分隔符应归一后命中"
    assert not unit_conftest._path_under_any(root, [os.path.join(root, "child")]), "根不该被子路径反命中"

    refs = unit_conftest._system_temp_ref_roots()
    assert sidefx._norm_path("/tmp") in refs and sidefx._norm_path("/var/tmp") in refs, \
        "参照集必须含 POSIX 兜底根(Windows 上按盘符归一后比对)"
    assert any(unit_conftest._path_under_any(v, refs) for v in unit_conftest._SYSTEM_TEMP_SNAPSHOT), \
        "参照集必须含自举前快照里的系统 temp"


def test_sidefx_is_loopback():
    """回环判定: 测试只允许监听本机"""
    assert sidefx.is_loopback(("127.0.0.1", 0))
    assert sidefx.is_loopback(("127.0.0.1", 8080))
    assert sidefx.is_loopback(("::1", 0))
    assert sidefx.is_loopback(("localhost", 9000))
    assert not sidefx.is_loopback(("0.0.0.0", 8080)), "监听所有网卡 = 对外暴露, 不放行"
    assert not sidefx.is_loopback(("192.168.1.1", 80))


def test_sidefx_policy_allows_known_effects(tmp_path):
    """放行清单逐条(与 2026-09-18 普查实测一一对应)"""
    assert not sidefx.is_violation(("POPEN", ["node", "--check", "app.js"])), "前端静态守阵的 node 语法校验"
    assert not sidefx.is_violation(("POPEN", ["explorer.exe", "C:/dir with space"])), "目录进入的外部 explorer.exe"
    assert not sidefx.is_violation(("POPEN", ["git", "-C", "tmp", "init"])), "git.backup 用例临时仓库 init"
    assert not sidefx.is_violation(("REG", r"Software\Microsoft\Windows\CurrentVersion\Run")), "autostart(自清理)"
    assert not sidefx.is_violation(("REGVAL", "auto-qb")), "autostart 自己那个值"
    assert not sidefx.is_violation(("FSDEL", tmp_path / "x")), "临时目录内删除"
    assert not sidefx.is_violation(("SYMLINK", tmp_path / "l")), "临时目录内建链"
    assert not sidefx.is_violation(("BIND", ("127.0.0.1", 0))), "回环监听"
    assert not sidefx.is_violation(("CONNECT", ("127.0.0.1", 8080))), "连本地假服务"


def test_sidefx_policy_flags_unknown_effects():
    """越界判定逐条: 放行清单外的真实副作用必须被抓出来"""
    assert sidefx.is_violation(("POPEN", ["notify-send", "-a", "auto-qb", "t", "b"]))
    assert sidefx.is_violation(("REG", r"Software\Classes\AppUserModelId\AutoQB.UI")), "AUMID 键不在放行清单"
    assert sidefx.is_violation(("REGVAL", "SomeOtherApp"))
    assert sidefx.is_violation(("FSDEL", "C:/Windows/System32/drivers/etc/hosts"))
    assert sidefx.is_violation(("SYMLINK", "C:/Windows/escape"))
    assert sidefx.is_violation(("BIND", ("0.0.0.0", 8080)))
    assert sidefx.is_violation(("CONNECT", ("1.2.3.4", 443))), "连外网"
    assert sidefx.is_violation(("CONNECT", ("tracker.example.com", 80))), "连外网(域名)"
    # LAUNCH: 不走 subprocess, 但同样会弹窗口 —— 一律越界, 没有"测试期可以忍"的情形
    assert sidefx.is_violation(("LAUNCH", "C:/Users/me/Downloads")), "os.startfile 开资源管理器"
    assert sidefx.is_violation(("LAUNCH", "http://localhost:12200")), "webbrowser.open 开浏览器"


@pytest.mark.slow  # 测试提速改造(26-11-30): recorder 装卸属 slow 族, 移出 quick
def test_sidefx_recorder_installed_and_records(sidefx_recorder, tmp_path):
    """会话夹具已安装且真的在记账: 删一个临时文件应留下 FSDEL 记录(且不判越界)"""
    assert sidefx_recorder.installed
    assert sidefx.SESSION is sidefx_recorder, "模块级单例应指向会话记账器, 便于测试取用"
    target = tmp_path / "x.txt"
    target.write_text("x", encoding="utf-8")
    before = len(sidefx_recorder.records)
    os.remove(target)
    new = sidefx_recorder.records[before:]
    assert any(kind == "FSDEL" and str(detail).endswith("x.txt") for kind, detail in new), f"未记录到删除: {new}"
    assert not any(kind == "FSDEL" for kind, _ in sidefx_recorder.violations), "临时目录内删除不应判越界"


def test_sidefx_rmtree_dir_fd_entries_not_flagged(tmp_path):
    """`shutil.rmtree` 删临时目录: 内部条目**一个都不判越界**(无论 Windows 还是 POSIX)

    回归点(2026-09-19 Linux CI): POSIX 上 rmtree 走 fd 版实现(`_rmtree_safe_fd`), 删目录内
    条目时传的是**纯文件名 + dir_fd**; Windows 不支持 dir_fd, 走的是拼接好绝对路径的另一支。
    只记 `path` 的话 Linux 上会记到 `'state.json'`, realpath 后落在 CWD(仓库根) ⇒ 判越界。
    那次 78 条越界里 76 条是这个假阳性, 表现就是"Windows 全绿 / Linux 全红"。
    """
    import shutil
    target = tmp_path / "inner"
    target.mkdir()
    (target / "state.json").write_text("{}", encoding="utf-8")
    recorder = sidefx.SideFxRecorder()
    recorder.install()
    try:
        shutil.rmtree(target)
        new = [r for r in recorder.records if r[0] == "FSDEL"]
    finally:
        recorder.uninstall()
    assert new, f"rmtree 应被记账: {recorder.records}"
    bad = [r for r in new if sidefx.is_violation(r)]
    assert not bad, f"临时目录内删除不应判越界(注意 POSIX 的 dir_fd 形态): {bad}"


def test_sidefx_launch_entry_points_wrapped():
    """LAUNCH 类入口确实接进了记账器 —— **只验证包装关系, 不真调用**

    真调 `os.startfile`/`webbrowser.open`/`os.system`/`utils._win_shell_open` 就是真弹
    资源管理器/浏览器/起 shell, 那本身就是越界副作用(会让会话夹具报错)。所以这里只装一层记账器、
    看入口是否已被包装。

    !`utils._win_shell_open` 是 ctypes 直调 shell32 的 PIDL 路线, **不经过任何 stdlib 入口** ——
    它是否被包装与宿主平台无关, 所以这里**不做平台跳过**(漏包装 = 守阵盲区, 任何宿主都得查)。
    """
    import webbrowser

    from auto_qb.infra import utils

    original_browser_open = webbrowser.open
    original_startfile = getattr(os, "startfile", None)
    original_shell_open = utils._win_shell_open
    recorder = sidefx.SideFxRecorder()
    recorder.install()
    try:
        assert webbrowser.open is not original_browser_open, "webbrowser.open 应被包装"
        if original_startfile is not None:  # 非 Windows 上 os.startfile 不存在, 跳过
            assert os.startfile is not original_startfile, "os.startfile 应被包装"
        assert utils._win_shell_open is not original_shell_open, "utils._win_shell_open 应被包装"
    finally:
        recorder.uninstall()
    assert webbrowser.open is original_browser_open, "uninstall 必须还原"
    assert utils._win_shell_open is original_shell_open, "uninstall 必须还原 _win_shell_open"


def test_sidefx_connect_entry_points_wrapped():
    """出站连接入口已接进记账器 —— 同样**只验证包装关系, 不真连外网**

    真连一次外网既是越界副作用、又慢且不稳定; 这里只确认入口已被包装。
    """
    import socket

    original_connect = socket.socket.connect
    original_create_connection = socket.create_connection
    recorder = sidefx.SideFxRecorder()
    recorder.install()
    try:
        assert socket.socket.connect is not original_connect, "socket.connect 应被包装"
        assert socket.create_connection is not original_create_connection, "create_connection 应被包装"
    finally:
        recorder.uninstall()
    assert socket.socket.connect is original_connect, "uninstall 必须还原"


@pytest.mark.slow  # 测试提速改造(26-11-30): recorder 装卸属 slow 族, 移出 quick
def test_sidefx_recorder_install_uninstall_restores():
    """装卸安全: uninstall 后各入口还原(会话记账器之外再装一层也不留痕)"""
    original_remove = os.remove
    recorder = sidefx.SideFxRecorder()
    recorder.install()
    try:
        assert os.remove is not original_remove, "安装后入口应被包装"
    finally:
        recorder.uninstall()
    assert os.remove is original_remove, "uninstall 必须还原"
    assert not recorder.installed


def test_sidefx_aumid_write_is_stubbed():
    """AUMID 键写入被 conftest 拦成 StubRegKey(不落盘); 且它**不在**放行清单

    回归点: 普查发现 `PlatformChannel("win32")` 会真写 HKCU 的 AUMID 键且写完不清理。
    **本测试刻意不构造 PlatformChannel** —— 那会顺带跑 `.lnk` 清理循环(可能真删开始菜单
    里的旧快捷方式); 直接调 `CreateKeyEx` 验证守卫即可。
    """
    try:
        import winreg
    except ImportError:
        pytest.skip("非 Windows: 无 winreg, AUMID 守卫不适用")
    aumid_key = "Software\\Classes\\AppUserModelId\\AutoQB.UI"
    key = winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, aumid_key, 0, winreg.KEY_SET_VALUE)
    assert isinstance(key, sidefx.StubRegKey), "AUMID 键应被拦成不落盘的替身"
    # 反向断言: 放行清单里没有 AUMID —— 守卫一旦失效、真的写下去, 记账器必须判越界
    assert sidefx.is_violation(("REG", aumid_key))


def test_sidefx_ram_scratch_allowed_and_outside():
    """内存盘纯写面(26-11-28): FSDEL/SYMLINK 落在 RAM_SCRATCH_ROOTS(种子/rm04 探针落点)不判越界; 面外照旧越界。

    放行半边的前提是 **Windows 盘符路径语义 + 映射盘当前可用**: 两侧同经 _norm_path 归一,
    Z:\\R 映射盘 realpath 解析成 UNC 后仍同源; 盘符不可用时 realpath 退回原样, 根与目标归一后
    无共同前缀(2026-11-30 提交闸门 recorder 族假红根因, 26-12-22 日期取自 `commands run kb.time date`
    复核)。门控直接复用生产判据 `_in_ram_scratch`(与 is_violation 同源, 不硬编码根串/不靠
    isdir 代理): 归一失配时跳过该样本的放行断言而不放宽生产策略。面外半边平台无关, **无条件照跑**。
    """
    for op, sample in (
        ("FSDEL", r"Z:/R/qbt-fake/.probe-1"), ("SYMLINK", r"Z:/R/qbt-fake/rm04/link"),
        ("FSDEL", r"R:/qbt-fake/rm04/.probe-2")
    ):
        if sidefx._in_ram_scratch(sample):
            assert not sidefx.is_violation((op, sample)), (op, sample)
    # 面外样本: 仓库内文件与内存盘白名单外的兄弟路径, 必须照旧判越界 —— 平台无关(POSIX 上这些
    # 字面量归一后落在 CWD 下, 同样不在临时目录/内存盘任何放行面内)
    assert sidefx.is_violation(("FSDEL", r"Z:/R/elsewhere/x.bin"))
    assert sidefx.is_violation(("SYMLINK", r"Z:/R/other/link"))
    assert sidefx.is_violation(("FSDEL", "src/auto_qb/infra/utils.py"))


def test_sidefx_report_shape():
    """台账报告可读: 含总数 / 越界数 / 分类计数"""
    recorder = sidefx.SideFxRecorder()
    recorder.records = [
        ("FSDEL", tempfile.gettempdir() + "/a"), ("BIND", ("127.0.0.1", 0)),
        ("REG", r"Software\Classes\AppUserModelId\AutoQB.UI")
    ]
    text = recorder.report()
    assert "共 3 条" in text and "越界 1 条" in text
    assert "FSDEL" in text and "BIND" in text
    assert "!!" in text, "越界项要逐条列出来"
