"""S1.1 批次1: open_path_isolated daemon 隔离执行入口 + 硬超时

## 测试计划(每个测试函数一条)
- test_open_path_isolated_hung_shell_times_out_without_blocking_caller: 目录外部 explorer 进入挂起时 on_done 在 shell_timeout 内收到失败回执, 入口立即返回(严格因果序断言: caller_returned 先于回执, 不量挂钟上界; try/finally 放闸 + join)
- test_open_path_isolated_success_truth_shape: 成功路径 truth = {opened: <target>, select: <bool>}, 置前照常调度
- test_open_path_isolated_foreground_four_layers_preserved: 隔离入口的置前仍逐层走 TOPMOST/AttachThreadInput/ALT 解锁/SwitchToThisWindow, 失败静默
- test_open_path_isolated_foreground_deadline_caps_wait_and_retry: 置前等待+重试共用 deadline, 总时长不超 fg_timeout(直接调用与入口接线两侧)
- test_open_path_isolated_watchdog_arm_cancel_on_success_and_exception: daemon 入口 arm, 完成/异常都 cancel 同一 token
- test_open_path_isolated_deadline_stops_fallback_chain: Shell 关键点检查 deadline, 超时后不再起下一段字符串路线(文件 select 分支)
- test_open_path_isolated_explorer_popen_success_and_failure_receipt: 目录 Popen 成功 truth 正常; Popen 抛错 ok=False 且无 Shell/字符串降级
- test_open_path_isolated_deadline_blocks_directory_external_enter: 目录 deadline 过期后不再启动外部 explorer, 也不落字符串兜底
"""
import sys
import threading
import time
from types import SimpleNamespace
from unittest import mock

from auto_qb.infra import utils as aq_utils

_THREAD_NAMES = ("open-path-isolated", "open-path-isolated-timeout", "open-path-foreground")
_JOIN_BUDGET_S = 3.0


def _join_isolated_threads(timeout=_JOIN_BUDGET_S):
    """等本模块起的 daemon 线程自然收尾; 调用方必须已放闸, 不 hand-set TMPDIR。"""
    end = time.monotonic() + timeout
    while True:
        mine = [t for t in threading.enumerate() if t.name in _THREAD_NAMES and t is not threading.current_thread()]
        if not mine or time.monotonic() >= end:
            return
        for t in mine:
            t.join(timeout=0.02)


def _patch_win_target(
    monkeypatch,
    tmp_path,
    *,
    shell_open=None,
    shell_enter=None,
    external_enter=None,
    patch_external=True,
    string_open=None,
    hwnds=None,
    fg_async=None,
):
    """把 Windows Shell 全链路钉成替身, 避免测试期真弹资源管理器。

    `patch_external=False` 留给 Popen 契约用例: 保留真实 `_win_external_enter`, 只替换
    `subprocess.Popen` 本身, 才能验证 explorer 启动参数与失败上抛。
    """
    target = str(tmp_path / "target")
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setattr(aq_utils, "add_long_path_prefix_for_win", lambda p: p)
    monkeypatch.setattr(aq_utils, "is_windows", lambda: True)
    monkeypatch.setattr(aq_utils, "_exists_dir", lambda p: True)
    monkeypatch.setattr(aq_utils, "_exists_file", lambda p: True)
    monkeypatch.setattr(aq_utils, "_win_explorer_hwnds", lambda: set() if hwnds is None else hwnds)
    monkeypatch.setattr(aq_utils, "_win_shell_open", shell_open or (lambda path: True))
    monkeypatch.setattr(aq_utils, "_win_shell_enter", shell_enter or (lambda path: False))
    if patch_external:
        monkeypatch.setattr(aq_utils, "_win_external_enter", external_enter or (lambda path: None))
    monkeypatch.setattr(aq_utils, "_win_string_open", string_open or (lambda *a, **kw: None))
    monkeypatch.setattr(aq_utils, "_win_foreground_explorer_async", fg_async or (lambda *a, **kw: None))
    monkeypatch.delenv("AQB_OPEN_PATH_DIAG", raising=False)
    return target


class _FakeUser32:
    """置前四层的调用台账; 前台锁恒拒绝, 逼出 ALT 解锁与硬切兜底。"""
    def __init__(self):
        self.fg = 7  # 假前台是别的窗口, 且 SetForegroundWindow 恒被拒
        self.calls = []

    def IsWindow(self, h):
        return True

    def IsIconic(self, h):
        return False

    def IsWindowVisible(self, h):
        return True

    def ShowWindow(self, h, cmd):
        self.calls.append(("ShowWindow", h, cmd))

    def SetWindowPos(self, h, insert, x, y, w, hh, flags):
        self.calls.append(("SetWindowPos", insert, flags))

    def GetForegroundWindow(self):
        return self.fg

    def GetWindowThreadProcessId(self, h, _lp):
        return 100

    def AttachThreadInput(self, a, b, on):
        self.calls.append(("AttachThreadInput", a, b, on))
        return True

    def SetForegroundWindow(self, h):
        self.calls.append(("SetForegroundWindow", h))

    def keybd_event(self, vk, scan, flags, extra):
        self.calls.append(("keybd_event", vk, flags))

    def SwitchToThisWindow(self, h, alt):
        self.calls.append(("SwitchToThisWindow", h, alt))

    def BringWindowToTop(self, h):
        self.calls.append(("BringWindowToTop", h))


def test_open_path_isolated_hung_shell_times_out_without_blocking_caller(monkeypatch, tmp_path):
    """目录外部 explorer 进入挂死时 on_done 必须在 shell_timeout 内报失败, 入口立即返回。"""
    entered = threading.Event()
    release = threading.Event()
    done = threading.Event()
    caller_returned = threading.Event()
    results = []
    order_ok = []

    def _hang(path):
        entered.set()
        release.wait(_JOIN_BUDGET_S)  # 兜底自放闸, 防拖死 worker
        return False

    def _on_done(result):
        results.append(result)
        order_ok.append(caller_returned.is_set())
        done.set()

    target = _patch_win_target(
        monkeypatch,
        tmp_path,
        external_enter=_hang,
    )
    try:
        # 「入口立即返回」按严格因果序判定: 回执发生时调用线程必须已返回, 不量挂钟上界。
        # Windows CI 8-worker 下两次 Thread.start() 的内核握手实测可到 0.17s, 属合法调度放大
        # 而非入口阻塞(见 kb.pit show timing-tolerance / busy-release-takeover-racy-assert-2a734f6e9b)。
        # 若入口 join 工作线程或同步跑 _run, 挂起点 release 要 3s 才放闸, 超时回执先于返回 -> order_ok 为 False。
        # shell_timeout 0.5s 给握手留足余量(>=0.5s), 避免下调后被 0.17s 握手反噬。
        aq_utils.open_path_isolated(target, shell_timeout=0.5, fg_timeout=0.1, on_done=_on_done)
        caller_returned.set()
        assert entered.wait(1.0), "未触达挂起点(测试装配失败)"
        assert done.wait(0.9), "shell_timeout 内必须回调 on_done"
        assert all(order_ok), "入口必须立即返回, 不阻塞调用线程"
        assert len(results) == 1, "回调至多一次"
        assert results[0]["ok"] is False and "超时" in results[0]["error"], results
    finally:
        release.set()
        _join_isolated_threads()

    assert not results[0]["ok"], "放闸后也不该补发成功回执(once 语义)"


def test_open_path_isolated_success_truth_shape(monkeypatch, tmp_path):
    """成功回执 truth = {opened, select}; 置前照常调度且带 deadline。"""
    done = threading.Event()
    results = []
    fg_calls = []

    def _on_done(result):
        results.append(result)
        done.set()

    def _fg(before, target, deadline):
        fg_calls.append((before, target, deadline))

    target = _patch_win_target(
        monkeypatch,
        tmp_path,
        shell_open=lambda path: True,
        fg_async=_fg,
    )
    aq_utils.open_path_isolated(target, select=True, shell_timeout=1.0, fg_timeout=0.5, on_done=_on_done)
    try:
        assert done.wait(1.0), "成功路径未回调"
        assert results == [{"ok": True, "truth": {"opened": target, "select": True}}], results
        assert len(fg_calls) == 1 and isinstance(fg_calls[0][2], float), fg_calls
        assert fg_calls[0][2] > time.monotonic(), "置前 deadline 应是未来时刻"
    finally:
        _join_isolated_threads()


def test_open_path_isolated_foreground_four_layers_preserved(monkeypatch, tmp_path):
    """置前四层逐层保留: TOPMOST 开关 / AttachThreadInput 借权限 / 裸 ALT 解锁 / SwitchToThisWindow。"""
    u32 = _FakeUser32()
    seq = iter([set(), {42}])  # 快照空 -> 本次新窗口 42

    monkeypatch.setattr(aq_utils, "_win_user32", lambda: u32)
    monkeypatch.setattr(aq_utils, "_win_kernel32", lambda: SimpleNamespace(GetCurrentThreadId=lambda: 999))
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setattr(aq_utils, "add_long_path_prefix_for_win", lambda p: p)
    monkeypatch.setattr(aq_utils, "is_windows", lambda: True)
    monkeypatch.setattr(aq_utils, "_exists_dir", lambda p: True)
    monkeypatch.setattr(aq_utils, "_exists_file", lambda p: True)
    monkeypatch.setattr(aq_utils, "_win_explorer_hwnds", lambda: next(seq, {42}))
    monkeypatch.setattr(aq_utils, "_win_shell_enter", lambda path: False)
    monkeypatch.setattr(aq_utils, "_win_shell_open", lambda path: True)
    monkeypatch.setattr(aq_utils, "_win_external_enter", lambda path: None)
    monkeypatch.setattr(aq_utils, "_win_string_open", lambda *a, **kw: None)
    monkeypatch.setattr(aq_utils, "_EXPLORER_FG_RETRY", 1)
    monkeypatch.delenv("AQB_OPEN_PATH_DIAG", raising=False)
    last = threading.Event()
    orig_btt = u32.BringWindowToTop

    def _btt(h):
        orig_btt(h)
        last.set()

    u32.BringWindowToTop = _btt

    done = threading.Event()
    aq_utils.open_path_isolated(
        str(tmp_path / "target"),
        shell_timeout=1.0,
        fg_timeout=0.5,
        on_done=lambda result: done.set(),
    )
    try:
        assert done.wait(1.0), "成功路径未回调"
        assert last.wait(1.0), "置前线程未走完四层"
        names = [c[0] for c in u32.calls]
        assert names.count("SetWindowPos") == 2, "TOPMOST 挂一下立刻摘"
        assert ("AttachThreadInput", 999, 100, True) in u32.calls
        assert ("AttachThreadInput", 999, 100, False) in u32.calls, "借权限后必须拆开"
        assert names.count("keybd_event") == 2, "裸 ALT 按下-抬起成对"
        assert ("SwitchToThisWindow", 42, True) in u32.calls, "硬切兜底不能被吞"
        assert ("BringWindowToTop", 42) in u32.calls
    finally:
        _join_isolated_threads()


def test_open_path_isolated_foreground_deadline_caps_wait_and_retry(monkeypatch, tmp_path):
    """置前等待+重试共用 deadline: 直接调用不越过预算, 隔离入口把 deadline 接到置前线程。"""
    monkeypatch.setattr(aq_utils, "_EXPLORER_FG_POLL", 0.01)
    monkeypatch.setattr(aq_utils, "_EXPLORER_FG_RETRY_GAP", 0.5)  # 无 deadline 时 4 次要 5s
    monkeypatch.setattr(aq_utils, "_EXPLORER_FG_RETRY", 4)
    monkeypatch.setattr(aq_utils, "_win_wait_explorer", lambda before, target, deadline=None: 42)
    monkeypatch.setattr(aq_utils, "_win_force_foreground", lambda hwnd: False)

    deadline = time.monotonic() + 0.08
    t0 = time.monotonic()
    assert aq_utils._win_foreground_new_explorer(set(), "dir", deadline) is False
    assert time.monotonic() - t0 < 0.25, "等待+重试必须受 deadline 总预算约束"

    seen = []
    target = _patch_win_target(
        monkeypatch,
        tmp_path,
        shell_open=lambda path: True,
        fg_async=lambda before, tgt, deadline: seen.append(deadline),
    )
    done = threading.Event()
    aq_utils.open_path_isolated(target, shell_timeout=1.0, fg_timeout=0.3, on_done=lambda r: done.set())
    try:
        assert done.wait(1.0)
        assert len(seen) == 1 and isinstance(seen[0], float), "隔离入口必须把 fg deadline 传下去"
    finally:
        _join_isolated_threads()


def test_open_path_isolated_watchdog_arm_cancel_on_success_and_exception(monkeypatch, tmp_path):
    """daemon 入口 arm 看门狗, 完成/异常都 cancel 同一 token(异步段能落栈)。"""
    token = object()
    armed = []
    canceled = []
    monkeypatch.setattr(aq_utils, "arm_open_path_watchdog", lambda: (armed.append(True), token)[1])
    monkeypatch.setattr(aq_utils, "cancel_open_path_watchdog", lambda tok: canceled.append(tok))

    target = _patch_win_target(monkeypatch, tmp_path, shell_open=lambda path: True)
    done = threading.Event()
    aq_utils.open_path_isolated(target, shell_timeout=1.0, on_done=lambda r: done.set())
    assert done.wait(1.0)
    _join_isolated_threads()
    assert armed == [True] and canceled == [token], "成功路径 arm/cancel 配对"

    def _boom(path):
        raise RuntimeError("shell boom")

    target = _patch_win_target(monkeypatch, tmp_path, external_enter=_boom)
    done = threading.Event()
    results = []
    aq_utils.open_path_isolated(
        target,
        shell_timeout=1.0,
        on_done=lambda r: (results.append(r), done.set()),
    )
    try:
        assert done.wait(1.0)
        assert results[0]["ok"] is False and "shell boom" in results[0]["error"], results
        assert canceled == [token, token], "异常路径也必须 cancel"
    finally:
        _join_isolated_threads()


def test_open_path_isolated_deadline_stops_fallback_chain(monkeypatch, tmp_path, fake_clock):
    """Shell 关键点检查 deadline: 超时后不再起下一段字符串路线, 线程自然结束。

    假钟事件驱动: 确认 Shell 段卡住后把假钟推过 deadline 再放闸, 关键点检查必然判定
    超时。原先用真实 10ms 时钟 + timeout guard 放闸, t_step 比 deadline 晚采样, Shell
    桩可能在 0.009s 返回(早于 deadline)导致字符串兜底误起 —— 间歇红(issue 26-12-21-1856)。
    """
    monkeypatch.setattr(aq_utils, "SYSTEM_CLOCK", fake_clock)
    entered = threading.Event()
    release = threading.Event()
    string_calls = []

    def _slow_false(path):
        entered.set()
        release.wait(_JOIN_BUDGET_S)
        return False

    target = _patch_win_target(
        monkeypatch,
        tmp_path,
        shell_open=_slow_false,
        shell_enter=lambda p: False,
        string_open=lambda *a, **kw: string_calls.append(a),
    )
    # 目录分支已无字符串兜底; 本用例保留对文件 select 分支兜底链的 deadline 守阵。
    monkeypatch.setattr(aq_utils, "_exists_dir", lambda p: False)
    done = threading.Event()
    results = []
    aq_utils.open_path_isolated(
        target,
        select=True,
        shell_timeout=0.01,
        on_done=lambda r: (results.append(r), done.set()),
    )
    try:
        assert entered.wait(0.5), "未触达 Shell 段(测试装配失败)"
        # 事件驱动保证假钟越过 deadline, 与真实墙钟/调度抖动彻底解耦。
        fake_clock.advance(0.02)
        assert done.wait(0.5) and results[0]["ok"] is False, results
    finally:
        release.set()
        _join_isolated_threads()
    assert not string_calls, "deadline 已过, 不该再起字符串路线"


def test_open_path_isolated_explorer_popen_success_and_failure_receipt(monkeypatch, tmp_path):
    """目录 Popen 成功 -> truth; Popen 抛错 -> ok=False, 不降级到任何进程内路线。"""
    calls = {"shell": [], "string": [], "enter": []}
    target = _patch_win_target(
        monkeypatch,
        tmp_path,
        patch_external=False,
        shell_open=lambda path: calls["shell"].append(path),
        shell_enter=lambda path: calls["enter"].append(path),
        string_open=lambda *a, **kw: calls["string"].append(a),
    )

    done = threading.Event()
    results = []
    with mock.patch.object(aq_utils.subprocess, "Popen") as popen:
        aq_utils.open_path_isolated(target, shell_timeout=1.0, on_done=lambda r: (results.append(r), done.set()))
        try:
            assert done.wait(1.0), "Popen 成功路径未回调"
            assert results == [{"ok": True, "truth": {"opened": target, "select": False}}], results
            popen.assert_called_once_with(["explorer.exe", target])
            assert popen.return_value.wait.call_count == 0, "不等待子进程"
        finally:
            _join_isolated_threads()
    assert calls == {"shell": [], "string": [], "enter": []}, "目录分支不得触达进程内 Shell/字符串兜底"

    done = threading.Event()
    results = []
    with mock.patch.object(aq_utils.subprocess, "Popen", side_effect=OSError("explorer boom")):
        aq_utils.open_path_isolated(target, shell_timeout=1.0, on_done=lambda r: (results.append(r), done.set()))
        try:
            assert done.wait(1.0), "Popen 失败路径未回调"
            assert len(results) == 1 and results[0]["ok"] is False, results
            assert "explorer boom" in results[0]["error"], results
        finally:
            _join_isolated_threads()
    assert calls["string"] == [] and calls["shell"] == [] and calls["enter"] == [], "Popen 失败不降级"


def test_open_path_isolated_deadline_blocks_directory_external_enter(monkeypatch, tmp_path):
    """目录 deadline 过期后不再启动外部 explorer, 也不落字符串兜底/无谓置前。"""
    release = threading.Event()
    entered = threading.Event()
    string_calls = []
    fg_calls = []

    def _hanging_enter(path):
        entered.set()
        release.wait(_JOIN_BUDGET_S)
        return None

    target = _patch_win_target(
        monkeypatch,
        tmp_path,
        external_enter=_hanging_enter,
        string_open=lambda *a, **kw: string_calls.append(a),
        fg_async=lambda *a, **kw: fg_calls.append(a),
    )
    done = threading.Event()
    results = []
    aq_utils.open_path_isolated(target, shell_timeout=0.15, on_done=lambda r: (results.append(r), done.set()))
    try:
        assert entered.wait(1.0), "未触达外部进入点(测试装配失败)"
        assert done.wait(0.5), "超时未回调"
        assert results[0]["ok"] is False and "超时" in results[0]["error"], results
    finally:
        release.set()
        _join_isolated_threads()
    assert not string_calls, "deadline 已过, 不该再起字符串路线"
    assert not fg_calls, "超时未开成不做无谓置前"
