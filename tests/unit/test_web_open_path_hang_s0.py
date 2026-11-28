"""S0.1 看门狗 + S0.2 确定性复现 -> S1.1 修复守阵: Shell 挂死不再占住 open-path 请求线程

## 测试计划(每个测试函数一条)
- test_open_path_enqueue_returns_immediately_under_shell_hang: 把 _win_shell_open 换成
  Event.wait 挂起 -> POST 立即返回 {queued, cmd_id}、GET /api/state 仍响应、daemon 未完成
  不提前写 ok; 放闸后 daemon 完成, 命令线 drain 才写终态(ok + truth)
- test_open_path_endpoint_diag_mode_watchdog_only_at_daemon_entry: 诊断模式下端点不再 arm/
  cancel 看门狗(已迁到 daemon 入口); 启动看门狗保持持有, WEBUI 读端点仍响应
- test_open_path_endpoint_watchdog_default_mode_zero_footprint: 默认模式零增量(无 arm/cancel、
  无 dump 文件、无诊断日志)
- test_open_path_error_terminal_written_by_drain_only: daemon 失败回调只入队不写回执, 主循环
  drain 才写 error 终态(status 只用 ok/error 二值, 不走 warn)
"""
import faulthandler
import logging
import os
import threading
from contextlib import contextmanager
from types import SimpleNamespace

from auto_qb.infra import open_path_diag as _diag
from auto_qb.infra import utils as aq_utils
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


def test_open_path_enqueue_returns_immediately_under_shell_hang(web_env, tmp_path, monkeypatch):
    """S1.1 验收: 故障注入 Shell 挂起后, enqueue 立即返回 cmd_id 且 WEBUI 不停摆。

    旧 S0.2 判据(请求线程被占死、请求无响应)已被本批修复: 请求线程只 enqueue, 真正的 Shell
    链路在主循环投递的 daemon 线程跑。证明链: POST 立即返回 {queued, cmd_id} -> GET /api/state
    仍响应、touch 心跳刷新 -> daemon 未完成时回执不提前 ok -> 放闸后 daemon 完成, 命令线 drain
    才写终态(ok + truth)。用 sidefx.py 的两个 Shell patch 点做确定性注入, Windows 分支替身让
    POSIX 也可复现。
    """
    from clock import wait_until

    from auto_qb.webui.commands import WebCommandsMixin

    mgr, client = web_env
    auth = {_AUTH_HEADER_KEY: f"Bearer {mgr.web.token}"}
    target = tmp_path / "target"
    target.mkdir()
    target_norm = str(target).replace("\\", "/")
    mgr.store.by_hash = {"HA": SimpleNamespace(hash="HA", save_path=str(target), content_path="", root_path="")}
    mgr.store.get = lambda h: mgr.store.by_hash.get(h)

    entered = threading.Event()
    release = threading.Event()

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

    # 轻量 manager 替身挂上真实 handler: 主循环消费时投递 open_path_isolated(daemon)
    host = SimpleNamespace(web=mgr.web)
    handler = WebCommandsMixin._cmd_open_path.__get__(host, WebCommandsMixin)
    monkeypatch.setattr(mgr, "_web_command_handlers", lambda: {"open_path": handler}, raising=False)

    try:
        t0 = mgr.web.last_seen
        response = client.post("/api/open-path", json={"kind": "torrent", "hash": "HA"}, headers=auth)
        assert response.status_code == 200
        body = response.json()
        assert body["queued"] is True and body["cmd_id"], "enqueue 应立即返回 cmd_id"
        cmd_id = body["cmd_id"]
        assert cmd_id not in mgr.web.results, "enqueue 后不得提前写 ok"
        # 心跳刷新(state mtime 继续推进的前提)+ WEBUI 读端点仍响应
        assert mgr.web.last_seen >= t0 and mgr.web.is_active()
        assert client.get("/api/state", headers=auth).status_code == 200

        # 主循环消费: handler 只投递 daemon, 立即返回; Shell 卡在 _hang
        mgr.web.consume_commands()
        assert entered.wait(3.0), "daemon 工作线程应触达 Shell 挂起点"
        assert cmd_id not in mgr.web.results, "Shell 未完成 -> 不得提前写终态"
        assert client.get("/api/state", headers=auth).status_code == 200

        release.set()
        # 跨线程回调只入结果队列; 下一轮主循环 drain 才写终态
        assert wait_until(lambda: not mgr.web.open_path_results.empty(), timeout=3.0)
        mgr.web.consume_commands()
        receipt = mgr.web.results[cmd_id]
        assert receipt["status"] == "ok"
        assert receipt["truth"] == {"opened": target_norm, "select": False}
    finally:
        release.set()  # 无论断言成败都放闸, 防拖死 test.quick -n 8 worker


def test_open_path_endpoint_diag_mode_watchdog_only_at_daemon_entry(web_env, tmp_path, monkeypatch):
    """S1.1 判据: 诊断模式下端点不再 arm/cancel 看门狗 —— 已迁到 daemon 入口(S1.0 守阵覆盖)。

    启动早期看门狗仍持有(arm 一次), 端点 POST 只 enqueue: arm/cancel 计数不变、启动 dump
    占位仍在且仍被当前持有; daemon 入口自己的 arm/cancel 由 test_utils_open_path_isolated
    逐条钉死, 本守阵只证明端点这一侧不再重复 arm、也不误 cancel 启动看门狗。
    """
    _, client, auth = _prepare_one_torrent(web_env, tmp_path)

    with _diag_probe(tmp_path, monkeypatch, enabled=True) as (calls, startup_token):
        response = client.post("/api/open-path", json={"kind": "torrent", "hash": "HA"}, headers=auth)

        assert response.status_code == 200
        assert response.json()["queued"] is True and response.json()["cmd_id"]
        # 端点零 arm/cancel: 只有启动早期那一次 arm, 且仍被当前持有
        assert len(calls["arm"]) == 1 and calls["arm"][0][0] == 15, "端点不应再 arm 看门狗"
        assert calls["cancel"] == [], "端点不应 cancel 看门狗(未 arm 自然未 cancel)"
        assert _diag._ACTIVE_WATCHDOG is startup_token, "启动看门狗应仍被持有, 未被端点替换"
        assert len(calls["dump_names"]) == 1
        assert os.path.exists(calls["dump_names"][0]), "启动看门狗的 dump 句柄应仍被持住"
        logs = list((tmp_path / "logs").glob("open_path_diag_*.log"))
        assert logs, "诊断模式应落 DEBUG 日志"
        assert "WEB 打开目标文件夹" in logs[0].read_text(encoding="utf-8"), "入口 INFO 日志应落盘"


def test_open_path_endpoint_watchdog_default_mode_zero_footprint(web_env, tmp_path, monkeypatch):
    """默认模式零增量: 端点只 enqueue, 不 arm/cancel、无 dump、无诊断日志。"""
    _, client, auth = _prepare_one_torrent(web_env, tmp_path)

    with _diag_probe(tmp_path, monkeypatch, enabled=False) as (calls, startup_token):
        response = client.post("/api/open-path", json={"kind": "torrent", "hash": "HA"}, headers=auth)

        assert response.status_code == 200
        assert response.json()["queued"] is True and response.json()["cmd_id"]
        assert client.get("/api/state", headers=auth).status_code == 200
        assert calls["arm"] == [] and calls["cancel"] == [], "端点不应触碰 faulthandler"
        assert startup_token in (None, _diag._NO_WATCHDOG), "默认模式无启动 arm"
        log_dir = tmp_path / "logs"
        assert not log_dir.exists() or not list(log_dir.iterdir()), "默认模式零 dump/零诊断日志增量"


def test_open_path_error_terminal_written_by_drain_only(web_env, tmp_path, monkeypatch):
    """S1.1 判据: daemon 失败回调只入队不写回执, 主循环 drain 才写 error 终态。

    status 只用 ok/error 二值 —— 超时/系统失败不走 warn。回调从"daemon 线程"触发, 绝不
    直接 set_result; 回执里不带 truth(失败无可打开目标)。
    """
    from auto_qb.webui import commands as commands_mod
    from auto_qb.webui.commands import WebCommandsMixin

    mgr, client = web_env
    auth = {_AUTH_HEADER_KEY: f"Bearer {mgr.web.token}"}
    target = tmp_path / "target"
    target.mkdir()
    target_norm = str(target).replace("\\", "/")
    mgr.store.by_hash = {"HA": SimpleNamespace(hash="HA", save_path=str(target), content_path="", root_path="")}
    mgr.store.get = lambda h: mgr.store.by_hash.get(h)

    captured = {}

    def _fake_isolated(path, select=False, *, on_done=None, **kw):
        captured["on_done"] = on_done
        captured["args"] = (path, select)

    monkeypatch.setattr(commands_mod, "open_path_isolated", _fake_isolated)
    host = SimpleNamespace(web=mgr.web)
    handler = WebCommandsMixin._cmd_open_path.__get__(host, WebCommandsMixin)
    monkeypatch.setattr(mgr, "_web_command_handlers", lambda: {"open_path": handler}, raising=False)

    r = client.post("/api/open-path", json={"kind": "torrent", "hash": "HA"}, headers=auth)
    assert r.status_code == 200
    cmd_id = r.json()["cmd_id"]
    assert cmd_id not in mgr.web.results, "enqueue 后不得提前写终态"

    # 主循环消费: handler 只投递(on_done 尚未触发) -> 无终态
    mgr.web.consume_commands()
    assert captured["args"] == (target_norm, False)
    assert cmd_id not in mgr.web.results
    # 模拟 daemon 失败回调(跨线程): 只入结果队列, 不直接 set_result
    captured["on_done"]({"ok": False, "error": "打开目标文件夹超时: Shell 段超过 8 秒"})
    assert cmd_id not in mgr.web.results, "回调不得直接写回执"
    # 下一轮主循环 drain -> error 终态
    mgr.web.consume_commands()
    receipt = mgr.web.results[cmd_id]
    assert receipt["status"] == "error" and receipt["status"] != "warn"
    assert receipt["error"] == "打开目标文件夹超时: Shell 段超过 8 秒"
    assert "truth" not in receipt
