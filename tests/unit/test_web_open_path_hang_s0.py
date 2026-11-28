"""S0.1 看门狗 + S0.2 确定性复现: Shell 挂死占住 open-path 请求线程, WEBUI 请求无响应

## 测试计划(每个测试函数一条)
- test_open_path_request_thread_blocked_by_shell_hang: 把 _win_shell_open 换成 Event.wait 挂起,
  独立线程 POST /api/open-path -> 触达挂起点后线程仍被占死、请求无响应; finally 放闸并 join
- test_open_path_endpoint_watchdog_arms_and_cancels_in_diag_mode: 诊断模式下端点请求 arm
  15s 看门狗、正常完成 cancel(启动看门狗不被误 cancel、陈旧 token 无效), DEBUG 日志落盘
- test_open_path_endpoint_watchdog_default_mode_zero_footprint: 默认模式零增量(无 arm/cancel、
  无 dump 文件、无诊断日志)
"""
import faulthandler
import logging
import os
import threading
from contextlib import contextmanager
from types import SimpleNamespace

from auto_qb.infra import open_path_diag as _diag
from auto_qb.infra import utils as aq_utils
from auto_qb.webui.server import common as _web_common
from web_hr_support import _AUTH_HEADER_KEY

# 兜底自放闸秒数: 正常路径由 finally 立即 set, 不会真等这么久(防 worker 被拖死)
_HANG_FALLBACK_S = 8.0

# S0.1 helper 已下沉 infra/open_path_diag.py(供 daemon 入口复用), 测试一律 patch 该单点;
# _DIAG_LOG_NAMES 与源码同口径(测试退出时逐个还原, 防跨用例串味)。
_DIAG_LOG_NAMES = _diag.DIAG_LOG_NAMES


@contextmanager
def _diag_probe(tmp_path, monkeypatch, enabled):
    """装配诊断开关 + faulthandler spy, 退出时还原日志/看门狗全局态。

    spy 刻意不调用真实 faulthandler: 只验 arm/cancel 契约, 不在测试进程里留下 15s 真定时器。
    dump 落点重定向到 tmp_path —— 不手设 TMPDIR(自举守卫见 _tmp_bootstrap)。
    """
    root = logging.getLogger("auto_qb")
    old_handlers = tuple(root.handlers)
    old_levels = tuple((logging.getLogger(n), logging.getLogger(n).level) for n in _DIAG_LOG_NAMES)
    monkeypatch.setattr(_diag, "_ACTIVE_WATCHDOG", None)
    monkeypatch.setattr(_diag, "_WATCHDOG_GENERATION", 0)
    monkeypatch.setattr(_diag, "_STARTUP_WATCHDOG_TOKEN", None)
    monkeypatch.setattr(_diag, "_diag_data_dir", lambda: str(tmp_path))

    calls = {"arm": [], "cancel": [], "dump_names": []}

    def _arm(timeout, **kw):
        calls["arm"].append((timeout, kw))
        f = kw.get("file")
        if f is not None:
            calls["dump_names"].append(f.name)

    def _cancel():
        calls["cancel"].append(True)

    monkeypatch.setattr(faulthandler, "dump_traceback_later", _arm)
    monkeypatch.setattr(faulthandler, "cancel_dump_traceback_later", _cancel)
    if enabled:
        monkeypatch.setenv("AQB_OPEN_PATH_DIAG", "1")
    else:
        monkeypatch.delenv("AQB_OPEN_PATH_DIAG", raising=False)

    _diag._maybe_arm_open_path_diag()  # 启动早期 arm(诊断关闭时 no-op) + DEBUG 日志 handler
    startup_token = _diag._STARTUP_WATCHDOG_TOKEN
    try:
        yield calls, startup_token
    finally:
        for tok in (_diag._ACTIVE_WATCHDOG, startup_token):
            if tok is not None and tok is not _diag._NO_WATCHDOG:
                _diag._cleanup_empty_dump(tok.dump)
        _diag._ACTIVE_WATCHDOG = None
        _diag._WATCHDOG_GENERATION = 0
        _diag._STARTUP_WATCHDOG_TOKEN = None
        for logger_obj, level in old_levels:
            logger_obj.setLevel(level)
        for h in tuple(root.handlers):
            if h not in old_handlers:
                root.removeHandler(h)
                h.close()


def _prepare_one_torrent(web_env, tmp_path):
    """装配 POST /api/open-path 所需的最小 store 状态(目标为已存在目录)。"""
    mgr, client = web_env
    auth = {_AUTH_HEADER_KEY: f"Bearer {mgr.web.token}"}
    target = tmp_path / "target"
    target.mkdir()
    mgr.store.by_hash = {"HA": SimpleNamespace(hash="HA", save_path=str(target), content_path="", root_path="")}
    mgr.store.get = lambda h: mgr.store.by_hash.get(h)
    return mgr, client, auth


def test_open_path_request_thread_blocked_by_shell_hang(web_env, tmp_path, monkeypatch):
    """S0.2 验收: 故障注入 Shell 挂起后, open-path 请求线程被占死且 WEBUI 请求无响应。

    用 sidefx.py:339-361 的两个 Shell patch 点(_win_shell_open / _win_shell_enter)做确定性注入;
    is_windows / _exists_dir / _win_explorer_hwnds 等替身让 Windows 分支在 POSIX 也可复现。
    !这里刻意**不**断言「GET /api/state 仍响应」——那是 S1.1 修复后的判据, 不是 S0.2 判据。
    """
    mgr, client = web_env
    auth = {_AUTH_HEADER_KEY: f"Bearer {mgr.web.token}"}
    target = tmp_path / "target"
    target.mkdir()
    mgr.store.by_hash = {"HA": SimpleNamespace(hash="HA", save_path=str(target), content_path="", root_path="")}
    mgr.store.get = lambda h: mgr.store.by_hash.get(h)

    entered = threading.Event()
    release = threading.Event()
    outcome = {}

    def _hang(path, *a, **kw):
        entered.set()
        release.wait(_HANG_FALLBACK_S)
        return False

    # 让 Windows 分支在 Linux/Windows 上同样可达; _win_string_open 也替换掉, 放闸后不弹窗
    monkeypatch.setattr(aq_utils, "is_windows", lambda: True)
    monkeypatch.setattr(aq_utils, "_exists_dir", lambda p: True)
    monkeypatch.setattr(aq_utils, "_win_explorer_hwnds", lambda: set())
    monkeypatch.setattr(aq_utils, "_win_foreground_explorer_async", lambda *a, **kw: None)
    monkeypatch.setattr(aq_utils, "_win_shell_enter", lambda path: False)
    monkeypatch.setattr(aq_utils, "_win_string_open", lambda *a, **kw: None)
    monkeypatch.setattr(aq_utils, "_win_shell_open", _hang)

    def _post():
        try:
            outcome["response"] = client.post("/api/open-path", json={"kind": "torrent", "hash": "HA"}, headers=auth)
        except BaseException as exc:  # 线程体自吞异常, 主线程靠 outcome 取证
            outcome["error"] = repr(exc)

    thread = threading.Thread(target=_post, name="s0-open-path-request", daemon=True)
    thread.start()
    try:
        assert entered.wait(3.0), "请求未触达 _win_shell_open 挂起点(测试装配失败)"
        thread.join(timeout=0.5)
        assert thread.is_alive(), "Shell 挂起期间请求线程不应返回"
        assert "response" not in outcome and "error" not in outcome, "Shell 挂起期间 WEBUI 请求不该有响应"
    finally:
        release.set()  # 无论断言成败都放闸, 防拖死 test.quick -n 8 worker
        thread.join(timeout=_HANG_FALLBACK_S + 2.0)

    assert not thread.is_alive(), "放闸后请求线程应结束"
    assert "error" not in outcome, outcome.get("error")
    assert outcome["response"].status_code == 200


def test_open_path_endpoint_watchdog_arms_and_cancels_in_diag_mode(web_env, tmp_path, monkeypatch):
    """S0.1 判据: 诊断模式下点击那一刻 arm 15s 看门狗、正常完成 cancel, 栈/日志双落盘。

    启动早期看门狗仍在(arm 两次), 端点 cancel 只作用于自己的那次 —— 启动 dump 占位文件
    仍在、端点 dump 占位文件已清; 陈旧 token 也不触发额外 cancel。
    """
    _, client, auth = _prepare_one_torrent(web_env, tmp_path)
    monkeypatch.setattr(_web_common, "open_path", lambda *a, **kw: None)  # 不真弹资源管理器

    with _diag_probe(tmp_path, monkeypatch, enabled=True) as (calls, startup_token):
        response = client.post("/api/open-path", json={"kind": "torrent", "hash": "HA"}, headers=auth)

        assert response.status_code == 200
        assert len(calls["arm"]) == 2, "启动早期 arm + 端点 arm 各一次"
        assert [timeout for timeout, _ in calls["arm"]] == [15, 15]
        assert len(calls["cancel"]) == 1, "只有端点正常完成时 cancel"
        assert _diag._ACTIVE_WATCHDOG is None, "端点 cancel 清掉自己那次 arm"

        # 端点 cancel 不误伤启动看门狗: 启动 dump 占位仍在, 端点 dump 占位已清
        assert len(calls["dump_names"]) == 2
        assert os.path.exists(calls["dump_names"][0]), "启动看门狗的 dump 句柄应仍被持住"
        assert not os.path.exists(calls["dump_names"][1]), "端点 dump 空占位应在 cancel 时清理"

        # 陈旧 token 不触发额外 cancel(也不会打断更新的一次 arm)
        _diag.cancel_open_path_watchdog(startup_token)
        assert len(calls["cancel"]) == 1, "陈旧 token 应被 generation 守卫忽略"

        logs = list((tmp_path / "logs").glob("open_path_diag_*.log"))
        assert logs, "诊断模式应落 DEBUG 日志"
        assert "WEB 打开目标文件夹" in logs[0].read_text(encoding="utf-8"), "最后一步日志应落盘"


def test_open_path_endpoint_watchdog_default_mode_zero_footprint(web_env, tmp_path, monkeypatch):
    """默认模式零增量: 不 arm/cancel、无 dump、无诊断日志(开关关闭时零副作用)。"""
    _, client, auth = _prepare_one_torrent(web_env, tmp_path)
    monkeypatch.setattr(_web_common, "open_path", lambda *a, **kw: None)

    with _diag_probe(tmp_path, monkeypatch, enabled=False) as (calls, startup_token):
        response = client.post("/api/open-path", json={"kind": "torrent", "hash": "HA"}, headers=auth)

        assert response.status_code == 200
        assert calls["arm"] == [] and calls["cancel"] == [], "默认模式不应触碰 faulthandler"
        assert startup_token in (None, _diag._NO_WATCHDOG), "默认模式无启动 arm"
        log_dir = tmp_path / "logs"
        assert not log_dir.exists() or not list(log_dir.iterdir()), "默认模式零 dump/零诊断日志增量"
