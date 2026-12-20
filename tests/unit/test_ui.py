"""test_ui 测试计划: 托盘 UI 支撑设施(ui.py 可测部分 + run 事件参数 + autostart)

## 测试计划(每个测试函数一条)
- test_run_stop_event_exit: stop_event 置位 -> run 立即退出并落盘
- test_run_join_timeout_warns: TrayUi.run 退出 join 预算 10s, 超时未退打 WARNING(状态未落盘)且退出不抛
- test_run_unmanaged_connect_fail_raises: 非托管模式首连失败抛 QbConnectError(fail-fast, 不重试)
- test_run_managed_connect_retry: 托管模式首连失败按 tick 重试直至成功, 期间不退出
- test_run_pause_event_skips_ticks: pause_event 置位期间完全不执行 _tick, 停止信号仍响应
- test_status_snapshot: 只读快照(种子数/连接态/暂停态)
- test_ui_log_handler_drain: 日志环形缓冲 drain 增量消费
- test_ipc_show_roundtrip: IPC server 真实回环收 "show" 触发回调, stop 后端口文件清理
- test_send_show_missing_port_file: 端口文件缺失 -> send_show 返回 False
- test_notify_handler_enabled_toggle: 通知热开关关闭时 emit 不入队
- test_autostart_windows_registry: Windows 注册表注册/注销(真注册表, 专属键名, 测试后清理)
- test_autostart_linux_desktop: XDG autostart desktop 文件写入/注销(平台 patch)
- test_autostart_macos_plist: macOS LaunchAgents plist 写入/注销
- test_autostart_error_paths: 注册失败 OSError 转 AutoQbError / 未注册注销幂等 / 注销失败转 AutoQbError(平台 patch)
- test_log_dir_resolves_and_creates: 日志目录解析(相对路径绝对化/file 为空兜底 state_file 目录/确保存在)
- test_run_connection_restored_updates_state: 断开后 tick 成功即恢复 _last_conn_ok(否则 UI 永远显示断开)
- test_run_autoqb_error_propagates: AutoQbError 致命错误穿透主循环
- test_connect_failure_throttles_logging: connect 失败节流: 首次 ERROR, 断开期间重试静默
"""
import logging
import os
import signal
from types import SimpleNamespace
import sys
import threading
import time
import types

import pytest

from auto_qb.infra import autostart, notify as notify_mod
from auto_qb.config import NotifyConfig
from auto_qb.infra.notify import NotifyHandler, PlatformChannel
from auto_qb.core.qbmanager import QbConnectError
from auto_qb.tray import ShowIpcServer, TrayUi, UiLogHandler, send_show
from auto_qb.config import QbittorrentConfig
from helpers import FakeClient, FakeConfig, FakeQbServer, FakeTorrent, make_manager, read_persisted_state, seed_store
from clock import wait_until  # noqa: E402  条件轮询单点(禁裸 time.sleep 睡等: tests/clock.py)


def test_log_dir_resolves_and_creates(tmp_path):
    """_log_dir: 相对路径绝对化并确保目录存在; logging.file 为空兜底 state_file 目录(data_dir)

    注意用新 LoggingConfig 实例替换而非就地改字段 —— FakeConfig.__init__ 已对非标量类属性
    逐个 copy.deepcopy 成实例属性(tests/helpers.py, 实例间隔离), 换整实例只是让本测试的
    配置意图局部化, 不依赖就地改默认值。
    """
    from auto_qb.config import LoggingConfig

    mgr = make_manager(str(tmp_path / "data" / "state.json"))
    mgr.client = FakeClient()

    mgr.config.logging = LoggingConfig(level="WARNING", file="", max_bytes=10 * 1024**2)
    log_dir = TrayUi._log_dir(mgr)
    expected = os.path.dirname(os.path.abspath(str(tmp_path / "data" / "state.json")))
    assert os.path.isdir(log_dir) and os.path.samefile(log_dir, expected)

    mgr.config.logging = LoggingConfig(
        level="WARNING", file=str(tmp_path / "logs" / "auto-qb.log"), max_bytes=10 * 1024**2
    )
    log_dir = TrayUi._log_dir(mgr)
    assert os.path.isdir(log_dir) and log_dir.endswith("logs")


def _make_ready_manager(tmp_path):
    """构造 connect 直通的管理器(测试不连真实 qB)"""
    mgr = make_manager(str(tmp_path / "state.json"))
    mgr.client = FakeClient()
    mgr.connect = lambda: True
    return mgr


def test_run_stop_event_exit(tmp_path):
    """stop_event 置位 -> run 立即退出并落盘(退出语义)"""
    mgr = _make_ready_manager(tmp_path)
    stop = threading.Event()
    stop.set()
    mgr.run(dry_run=False, stop_event=stop)
    # 期二: run() 物化后状态在分片, 用 read_persisted_state 读真相
    assert read_persisted_state(str(tmp_path / "state.json")) is not None, "退出前应保存状态"


def test_run_unmanaged_connect_fail_raises(tmp_path):
    """非托管模式(无 stop_event)首连失败抛 QbConnectError(fail-fast -> CLI 退出码 1), 不重试"""
    mgr = make_manager(str(tmp_path / "state.json"))
    mgr.client = FakeClient()
    calls = []
    mgr.connect = lambda: calls.append(1) and False
    with pytest.raises(QbConnectError):
        mgr.run(dry_run=True)
    assert len(calls) == 1, "首连失败应立即抛出, 不重试"


def test_run_managed_connect_retry(tmp_path):
    """托管模式首连失败按 tick 重试直至成功(托盘应用保持常驻)"""
    mgr = make_manager(str(tmp_path / "state.json"))
    mgr.client = FakeClient()
    stop = threading.Event()
    mgr.config.main_tick = 0.01
    calls = []

    def fake_connect():
        calls.append(1)
        if len(calls) >= 3:
            stop.set()
            return True
        return False

    mgr.connect = fake_connect
    mgr.run(dry_run=False, stop_event=stop)
    assert len(calls) == 3, "应重试至连接成功"


def test_run_connection_restored_updates_state(tmp_path):
    """断开后 tick 成功即恢复 _last_conn_ok 为 True(connect() 仅启动时调用一次, 恢复只能在此翻转)"""
    mgr = _make_ready_manager(tmp_path)
    mgr._last_conn_ok = False  # 模拟曾断开
    stop = threading.Event()
    ticks = []
    real_tick = mgr._tick

    def tick_then_stop(dry_run, force=False):
        real_tick(dry_run, force=force)
        ticks.append(1)
        stop.set()  # 一次真实 tick 即足以验证恢复, 事件同步替代挂钟睡等

    mgr._tick = tick_then_stop
    mgr.run(dry_run=True, stop_event=stop)
    assert ticks, "至少应跑过一拍"
    assert mgr._last_conn_ok is True, "tick 成功后应恢复已连接状态"


def test_run_pause_event_skips_ticks(tmp_path):
    """pause_event 置位期间完全不执行 _tick(纯旁观), 停止信号仍即时响应"""
    mgr = _make_ready_manager(tmp_path)
    pause = threading.Event()
    pause.set()
    stop = threading.Event()
    ticks = []
    mgr._tick = lambda dry_run, force=False: ticks.append(1)

    def runner():
        mgr.run(dry_run=True, stop_event=stop, pause_event=pause)

    loop = threading.Thread(target=runner, daemon=True)
    loop.start()
    try:
        # 正向同步证明暂停轮次真的在转: 主循环每轮 clear 唤醒位, 等它清零即消费了一轮;
        # 连续 3 轮零 tick 后再叫停 —— 不靠挂钟睡等出「暂停期间没跑 tick」的结论
        for _ in range(3):
            mgr._wake_event.set()
            assert wait_until(lambda: not mgr._wake_event.is_set(), timeout=3.0), "暂停期间主循环应保持轮转"
        assert ticks == [], "暂停期间不应执行任何 tick"
    finally:
        stop.set()
        loop.join(timeout=5.0)
    assert ticks == [], "暂停期间不应执行任何 tick"


def test_status_snapshot(tmp_path):
    """只读快照: 种子数/连接态/暂停态, 基本类型"""
    mgr = make_manager(str(tmp_path / "state.json"))
    mgr.client = FakeClient()
    seed_store(mgr, [FakeTorrent()])
    snap = mgr.status_snapshot()
    assert snap["torrents"] == 1
    assert snap["paused"] is False
    assert snap["connected"] is None  # 未连接过
    mgr._last_conn_ok = False
    mgr._pause_event = threading.Event()
    mgr._pause_event.set()
    snap = mgr.status_snapshot()
    assert snap["paused"] is True
    assert snap["connected"] is False


def test_ui_log_handler_drain():
    """UiLogHandler: emit 入队, drain 增量取走后清空"""
    handler = UiLogHandler()
    record = logging.LogRecord("auto_qb.test", logging.WARNING, "p", 1, "hello %s", ("world", ), None)
    handler.emit(record)
    assert handler.drain() == ["[WARNING] hello world"]
    assert handler.drain() == []


def test_ipc_show_roundtrip(tmp_path):
    """IPC 真实回环: server 收 "show" 触发回调; stop 后端口文件清理"""
    port_file = tmp_path / "ui.port"
    got = []
    server = ShowIpcServer(str(port_file), lambda: got.append(True))
    server.start()
    try:
        assert wait_until(lambda: port_file.exists(), timeout=2.0), "server 启动后应写入端口文件"
        assert send_show(str(port_file)) is True
        assert wait_until(lambda: got == [True], timeout=2.0), "应收到第二实例的唤起请求"
    finally:
        server.stop()
    assert not port_file.exists(), "stop 后应删除端口文件"


def test_send_show_missing_port_file(tmp_path):
    """端口文件缺失(首实例非托盘/已清理) -> send_show 返回 False"""
    assert send_show(str(tmp_path / "none.port")) is False


def test_notify_handler_enabled_toggle():
    """通知热开关: enabled=False 时 emit 直接丢弃"""
    handler = NotifyHandler(
        NotifyConfig(enabled=True, min_level="WARNING", max_per_hour=100, dedup_window=0),
        PlatformChannel("linux"),
    )
    try:
        record = logging.LogRecord("auto_qb.test", logging.WARNING, "p", 1, "x", None, None)
        handler.enabled = False
        handler.emit(record)
        assert handler._queue.empty()
        handler.enabled = True
        handler.emit(record)
        assert not handler._queue.empty()
    finally:
        handler.close()


@pytest.mark.skipif(not sys.platform.startswith("win32"), reason="Windows 注册表专属(真注册表, 专属键名, 测试后清理)")  # owner: abacker
def test_autostart_windows_registry():
    """Windows: HKCU Run 键注册/查询/注销"""
    autostart.enable("config.yml")
    try:
        assert autostart.is_enabled("config.yml")
    finally:
        autostart.disable()
    assert not autostart.is_enabled("config.yml")


def test_autostart_linux_desktop(monkeypatch, tmp_path):
    """Linux: XDG autostart desktop 文件写入/注销(平台与路径均 patch)"""
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setattr(autostart, "LINUX_DESKTOP", tmp_path / "autostart" / "auto-qb.desktop")
    autostart.enable("cfg.yml")
    text = autostart.LINUX_DESKTOP.read_text(encoding="utf-8")
    assert "Exec=" in text and "--tray" in text
    assert autostart.is_enabled("cfg.yml")
    autostart.disable()
    assert not autostart.is_enabled("cfg.yml")


def test_autostart_macos_plist(monkeypatch, tmp_path):
    """macOS: LaunchAgents plist 写入/注销(平台与路径均 patch)"""
    import plistlib

    monkeypatch.setattr(sys, "platform", "darwin")
    monkeypatch.setattr(autostart, "MACOS_PLIST", tmp_path / "com.autoqb.app.plist")
    autostart.enable("cfg.yml")
    with open(autostart.MACOS_PLIST, "rb") as f:
        data = plistlib.load(f)
    assert data["RunAtLoad"] is True and data["ProgramArguments"][-1] == "--tray"
    assert autostart.is_enabled("cfg.yml")
    autostart.disable()
    assert not autostart.is_enabled("cfg.yml")


def test_run_autoqb_error_propagates(tmp_path):
    """AutoQbError 致命错误穿透主循环(不落入"主循环异常"继续跑)"""
    from auto_qb.infra.errors import AutoQbError

    mgr = _make_ready_manager(tmp_path)
    mgr.config.main_tick = 0.02

    def boom(dry_run, force=False):
        raise AutoQbError("qB 字段不兼容")

    mgr._tick = boom
    with pytest.raises(AutoQbError):
        mgr.run(dry_run=True)


def test_connect_failure_throttles_logging(tmp_path):
    """connect 的 APIConnectionError 节流: 首次失败记 ERROR, 断开期间重试静默(不刷屏)

    用假服务 abort 模式(收到请求即断开)确定地产生连接错误: 比指向"死端口"快得多
    (后者在部分环境是超时等待, 库内超时重试曾拖慢全量测试约 1 分钟而被暂时 skip)。
    """
    with FakeQbServer(abort=True) as srv:
        cfg = FakeConfig()
        cfg.state_file = str(tmp_path / "state.json")
        cfg.qbittorrent = QbittorrentConfig(host="127.0.0.1", port=srv.port, username="u", password="p")
        mgr = make_manager(cfg=cfg)

        records = []

        class Grab(logging.Handler):
            def emit(self, record):
                records.append(record.getMessage())

        grab = Grab()
        grab.setLevel(logging.ERROR)
        qbm_logger = logging.getLogger("auto_qb.core.qbmanager")
        qbm_logger.addHandler(grab)
        try:
            assert mgr.connect() is False
            first = len(records)
            assert first >= 1, "首次连接失败应记 ERROR"
            mgr.connect()
            mgr.connect()
            assert len(records) == first, "断开期间重试不应重复 ERROR(节流)"
        finally:
            qbm_logger.removeHandler(grab)


def test_run_join_timeout_warns(tmp_path, monkeypatch):
    """TrayUi.run 退出编排: join 预算 10s, 超时仍未退打 WARNING 明示状态未落盘, 退出不抛

    (issue 26-09-21-1347) TrayUi 依赖 GUI 栈(__init__ 即 _build_window 加载 customtkinter/
    pystray), 测试环境无法正常实例化 —— object.__new__ 跳过 __init__, 用假 root/ipc 只驱动
    run() 的退出编排; monkeypatch Thread.join 记录预算并模拟"超时返回但线程仍存活"(不真等 10s)。
    """
    ui = TrayUi.__new__(TrayUi)
    mgr = make_manager(str(tmp_path / "state.json"))
    release = threading.Event()

    def stuck_run(dry_run, stop_event, pause_event):
        release.wait(timeout=30)  # 模拟长 qB 调用/大库 tick: 10s 预算内不退出

    mgr.run = stuck_run
    ui.manager = mgr
    ui.dry_run = True
    ui.stop_event = threading.Event()
    ui.pause_event = threading.Event()
    ui.log_handler = UiLogHandler()
    ipc_calls = []

    class FakeIpc:
        def start(self):
            ipc_calls.append("start")

        def stop(self):
            ipc_calls.append("stop")

    class FakeRoot:
        def after(self, ms, fn):
            pass

        def mainloop(self):
            pass

    ui.ipc = FakeIpc()
    ui._icon = None
    ui.root = FakeRoot()

    joins = []

    def fake_join(self, timeout=None):
        joins.append(timeout)  # 不等待: 模拟超时返回(线程仍 alive)

    monkeypatch.setattr(threading.Thread, "join", fake_join)
    # WARNING 断言用直挂 handler(同文件 test_connect_failure_throttles_logging 先例):
    # caplog 依赖 propagate 到 root, 而运行期 root/auto_qb 的 handler 状态受同 worker 先跑的
    # setup_logging 类测试残留影响 —— 直挂 originating logger 与 propagate 链路解耦, 判定确定。
    records = []

    class Grab(logging.Handler):
        def emit(self, record):
            records.append(record.getMessage())

    grab = Grab()
    grab.setLevel(logging.WARNING)
    tray_logger = logging.getLogger("auto_qb.tray.app")
    saved_level = tray_logger.level
    tray_logger.setLevel(logging.INFO)
    tray_logger.addHandler(grab)
    # issue 26-10-31-1030 起 run() 会换装 SIGTERM handler(进程全局态) —— 进出恢复, 不污染同 worker 后续用例
    saved_sigterm = signal.getsignal(signal.SIGTERM)
    try:
        rc = ui.run()
    finally:
        tray_logger.removeHandler(grab)
        tray_logger.setLevel(saved_level)
        signal.signal(signal.SIGTERM, saved_sigterm)
    assert rc == 0, "超时路径不应抛异常, 退出码 0"
    assert joins == [10], "join 预算应为 10s"
    assert ui._manager_thread.is_alive(), "模拟超时: join 返回后线程应仍存活"
    assert any("状态未落盘" in m for m in records), "超时应记 WARNING 明示本次状态未落盘"
    assert ipc_calls == ["start", "stop"], "放弃等待后仍应清理 IPC"
    monkeypatch.undo()
    release.set()
    ui._manager_thread.join(timeout=5)  # 收尾: 放掉被挂起的假主循环, 不留悬挂线程


def _winreg_or_stub(monkeypatch):
    """取 winreg: Windows 上真模块; POSIX 上注入替身模块(被测代码的 `import winreg` 命中 sys.modules)。

    替身只提供被测分支引用到的常量 —— CreateKeyEx / OpenKey 由各用例自己覆盖。
    见 kb.pit show patching-windows-linux-ci-linux-ci-4 3(平台专属模块导入用 `setitem(sys.modules, …)` 处置)。
    """
    try:
        import winreg
        return winreg
    except ImportError:
        stub = types.ModuleType("winreg")
        stub.HKEY_CURRENT_USER = 0
        stub.KEY_SET_VALUE = 1
        stub.REG_SZ = 1
        # 占位实现: 真 winreg 的这些入口本就存在, 用例要 `setattr` 覆盖它们 —— 缺了会撞
        # monkeypatch 的"属性必须已存在"检查(AttributeError), 而本 stub 只用来补平台缺口
        stub.CreateKeyEx = lambda *a, **kw: None
        stub.OpenKey = lambda *a, **kw: None
        stub.DeleteValue = lambda *a, **kw: None
        monkeypatch.setitem(sys.modules, "winreg", stub)
        return stub


def test_autostart_error_paths(monkeypatch):
    """自启注册/注销失败语义: OSError 转 AutoQbError; 未注册注销幂等

    三段各用独立 `monkeypatch.context()` —— 旧写法靠 `monkeypatch.undo()` 清场, 会把平台 patch
    与 winreg 替身一并撤掉, 后续段落就没法在 POSIX 上跑(见 testing/file-conventions.md
    「平台相关测试必须以 monkeypatch 固定平台」)。
    """
    from auto_qb.infra.autostart import AutoQbError, disable, enable

    def reg_boom(*a, **kw):
        raise OSError(5, "拒绝访问")

    # 1) Win32: CreateKeyEx 抛 OSError -> AutoQbError
    with monkeypatch.context() as m:
        m.setattr(sys, "platform", "win32")
        m.setattr(_winreg_or_stub(m), "CreateKeyEx", reg_boom)
        with pytest.raises(AutoQbError, match="注册失败"):
            enable("config.yml")
    # 2) Win32: 未注册(OpenKey 抛 FileNotFoundError) -> 注销幂等返回
    with monkeypatch.context() as m:
        m.setattr(sys, "platform", "win32")
        m.setattr(_winreg_or_stub(m), "OpenKey", lambda *a, **kw: (_ for _ in ()).throw(FileNotFoundError(2, "未注册")))
        disable()  # 不抛
    # 3) darwin: plist unlink 失败 -> AutoQbError(Win32 分支的 DeleteValue 失败被内层
    # 「未注册幂等」吞掉, 外层转换只保护非 Win32 的文件系统操作)
    with monkeypatch.context() as m:
        m.setattr(sys, "platform", "darwin")
        m.setattr(
            autostart, "MACOS_PLIST",
            SimpleNamespace(unlink=lambda *a, **kw: (_ for _ in ()).throw(PermissionError(5, "拒绝")))
        )
        with pytest.raises(AutoQbError, match="注销失败"):
            disable()
