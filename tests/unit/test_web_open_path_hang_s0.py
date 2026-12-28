"""S0.1 看门狗 + S0.2 确定性复现 -> S1.1 修复守阵: Shell 挂死不再占住 open-path 请求线程

## 测试计划(每个测试函数一条)
- test_open_path_enqueue_returns_immediately_under_shell_hang: 把目录外部进入 _win_external_enter 换成
  Event.wait 挂起 -> POST 立即返回 {queued, cmd_id}、GET /api/state 仍响应、daemon 未完成
  不提前写 ok; 放闸后 daemon 完成, 命令线 drain 才写终态(ok + truth)
- test_open_path_endpoint_diag_mode_watchdog_only_at_daemon_entry: 诊断模式下端点不再 arm/
  cancel 看门狗(已迁到 daemon 入口); 启动看门狗保持持有, WEBUI 读端点仍响应
- test_open_path_endpoint_watchdog_default_mode_zero_footprint: 默认模式零增量(无 arm/cancel、
  无 dump 文件、无诊断日志)
- test_open_path_error_terminal_written_by_drain_only: daemon 失败回调只入队不写回执, 主循环
  drain 才写 error 终态(status 只用 ok/error 二值, 不走 warn)
- test_diag_cleanup_empty_dump_defensive_paths: 看门狗 dump 清理防御面 —— 空句柄早退 /
  close 抛 OSError 吞掉(不放大)
- test_diag_arm_watchdog_dump_open_failure_is_noop: dump 文件落点创建失败 -> stderr 留痕 +
  返回共享空句柄, 不改 generation / active token
- test_diag_arm_watchdog_faulthandler_failure_cleans_dump: faulthandler arm 失败 -> stderr
  留痕 + 清掉空 dump + 返回共享空句柄(不留真定时器)
- test_diag_cancel_watchdog_valid_token_and_cancel_error: 有效 token 的 cancel 真身 —— 清
  active / 调 cancel / 清 dump; 陈旧 token 早退; cancel 抛异常仍 stderr 留痕并清理 dump
- test_diag_data_dir_default_and_fallbacks: 轻量 data_dir 读取 —— sys.argv 无 yml 时用
  DEFAULT_CONFIG_FILE / YAML 无 config 段回落默认 / 读取异常回落默认
- test_diag_data_dir_reads_yaml_config_from_argv: sys.argv 的 .yml/.yaml 实参扫描 —— 跳过
  不存在文件与非 yml 参数, 命中首个存在文件并取其 config.data_dir
- test_diag_maybe_arm_debug_log_handler_failure_is_swallowed: DEBUG 日志 handler 创建失败
  -> stderr 留痕, 启动看门狗与其它 handler 不受影响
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
    dump 落点重定向到 tmp_path —— 不手设 TMPDIR(lane 自举见 _tmp_bootstrap / _test_lanes)。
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

    旧 S0.2 判据(请求线程被占死、请求无响应)已被本批修复: 请求线程只 enqueue, 真正的打开
    链路在主循环投递的 daemon 线程跑。证明链: POST 立即返回 {queued, cmd_id} -> GET /api/state
    仍响应、touch 心跳刷新 -> daemon 未完成时回执不提前 ok -> 放闸后 daemon 完成, 命令线 drain
    才写终态(ok + truth)。目录进入改为进程外 explorer 后, 用 `_win_external_enter` 做确定性
    注入, Windows 分支替身让 POSIX 也可复现。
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

    # 让 Windows 分支在 Linux/Windows 上同样可达; 目录进入只走外部 explorer, 挂起点随之迁移
    monkeypatch.setattr(aq_utils, "is_windows", lambda: True)
    monkeypatch.setattr(aq_utils, "_exists_dir", lambda p: True)
    monkeypatch.setattr(aq_utils, "_win_explorer_hwnds", lambda: set())
    monkeypatch.setattr(aq_utils, "_win_foreground_explorer_async", lambda *a, **kw: None)
    monkeypatch.setattr(aq_utils, "_win_shell_enter", lambda path: False)
    monkeypatch.setattr(aq_utils, "_win_shell_open", lambda path: False)
    monkeypatch.setattr(aq_utils, "_win_string_open", lambda *a, **kw: None)
    monkeypatch.setattr(aq_utils, "_win_external_enter", _hang)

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
        release.set()  # 无论断言成败都放闸, 防拖死测试 -n 8 worker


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


# ---------- S0.1 helper 自身防御面(覆盖债补测: 不依赖宿主定时器/配置文件) ----------


def test_diag_cleanup_empty_dump_defensive_paths(tmp_path):
    """dump 清理防御面: 空句柄直接早退; close 抛 OSError 时吞掉不放大。"""
    _diag._cleanup_empty_dump(None)  # 早退分支, 不触碰任何属性

    class _BrokenDump:
        closed = False
        name = str(tmp_path / "never.txt")

        def close(self):
            raise OSError("close failed")

    _diag._cleanup_empty_dump(_BrokenDump())


def test_diag_arm_watchdog_dump_open_failure_is_noop(monkeypatch, capsys):
    """dump 落点创建失败: stderr 留痕 + 返回共享空句柄, generation/active 不变。"""
    monkeypatch.setenv("AQB_OPEN_PATH_DIAG", "1")
    monkeypatch.setattr(_diag, "_diag_data_dir", lambda: "dummy")
    monkeypatch.setattr(_diag.os, "makedirs", lambda *a, **kw: (_ for _ in ()).throw(OSError("denied")))

    old_active, old_gen = _diag._ACTIVE_WATCHDOG, _diag._WATCHDOG_GENERATION
    try:
        assert _diag.arm_open_path_watchdog() is _diag._NO_WATCHDOG
        assert "dump file failed" in capsys.readouterr().err
        assert _diag._ACTIVE_WATCHDOG is old_active
        assert _diag._WATCHDOG_GENERATION == old_gen
    finally:
        _diag._ACTIVE_WATCHDOG = old_active
        _diag._WATCHDOG_GENERATION = old_gen


def test_diag_arm_watchdog_faulthandler_failure_cleans_dump(monkeypatch, capsys, tmp_path):
    """faulthandler arm 失败: stderr 留痕 + 删空 dump + 空句柄; spy 保证不留真定时器。"""
    import faulthandler

    monkeypatch.setenv("AQB_OPEN_PATH_DIAG", "1")
    monkeypatch.setattr(_diag, "_diag_data_dir", lambda: str(tmp_path))
    monkeypatch.setattr(
        faulthandler,
        "dump_traceback_later",
        lambda timeout, **kw: (_ for _ in ()).throw(RuntimeError("arm boom")),
    )
    canceled = []
    monkeypatch.setattr(faulthandler, "cancel_dump_traceback_later", lambda: canceled.append(True))

    old_active, old_gen = _diag._ACTIVE_WATCHDOG, _diag._WATCHDOG_GENERATION
    try:
        assert _diag.arm_open_path_watchdog() is _diag._NO_WATCHDOG
        assert "faulthandler arm failed" in capsys.readouterr().err
        assert canceled == [], "arm 失败不应调 cancel"
        assert not list((tmp_path / "logs").glob("open_path_diag_*.txt")), "空 dump 必须被清理"
        assert _diag._ACTIVE_WATCHDOG is old_active
        assert _diag._WATCHDOG_GENERATION == old_gen
    finally:
        _diag._ACTIVE_WATCHDOG = old_active
        _diag._WATCHDOG_GENERATION = old_gen


def test_diag_cancel_watchdog_valid_token_and_cancel_error(monkeypatch, capsys, tmp_path):
    """有效 token 的 cancel 真身: 清 active / 调 faulthandler / 清 dump; 陈旧 token 早退;
    cancel 自身抛异常仍写 stderr 并照常清理 dump。"""
    import faulthandler

    monkeypatch.setenv("AQB_OPEN_PATH_DIAG", "1")
    monkeypatch.setattr(_diag, "_diag_data_dir", lambda: str(tmp_path))
    monkeypatch.setattr(faulthandler, "dump_traceback_later", lambda timeout, **kw: None)
    cancels = []

    def _cancel():
        cancels.append(True)
        if len(cancels) == 2:
            raise RuntimeError("cancel boom")

    monkeypatch.setattr(faulthandler, "cancel_dump_traceback_later", _cancel)

    old_active, old_gen = _diag._ACTIVE_WATCHDOG, _diag._WATCHDOG_GENERATION
    try:
        token = _diag.arm_open_path_watchdog()
        assert token is not _diag._NO_WATCHDOG
        dump_path = token.dump.name
        assert os.path.exists(dump_path)

        _diag.cancel_open_path_watchdog(token)
        assert _diag._ACTIVE_WATCHDOG is None
        assert len(cancels) == 1
        assert not os.path.exists(dump_path), "空 dump 清理保持文件存在 == 栈真落过盘语义"

        _diag.cancel_open_path_watchdog(token)
        assert len(cancels) == 1, "陈旧 token 早退, 不重复 cancel"

        token2 = _diag.arm_open_path_watchdog()
        capsys.readouterr()  # 清掉前段输出
        _diag.cancel_open_path_watchdog(token2)
        assert len(cancels) == 2
        assert "faulthandler cancel failed" in capsys.readouterr().err
        assert not os.path.exists(token2.dump.name), "cancel 异常也照常清理 dump"
    finally:
        _diag._ACTIVE_WATCHDOG = old_active
        _diag._WATCHDOG_GENERATION = old_gen


def test_diag_data_dir_default_and_fallbacks(tmp_path, monkeypatch):
    """轻量 data_dir 读取: argv 无 yml -> 用 DEFAULT_CONFIG_FILE; YAML 无 config 段 /
    读取抛异常 -> 回落 models 默认。"""
    import sys as _sys

    cfg = tmp_path / "config.yml"
    cfg.write_text("config:\n  data_dir: D:/from/default\n", encoding="utf-8")
    monkeypatch.setattr(_diag, "DEFAULT_CONFIG_FILE", str(cfg))
    monkeypatch.setattr(_sys, "argv", ["prog", "--flag"])

    assert _diag._diag_data_dir() == "D:/from/default", "argv 无 yml 时读兜底配置文件"

    cfg.write_text("other: 1\n", encoding="utf-8")
    assert _diag._diag_data_dir() == "auto-qb-data", "无 config 段回落默认"

    import yaml

    def _boom(f):
        raise RuntimeError("yaml boom")

    monkeypatch.setattr(yaml, "safe_load", _boom)
    assert _diag._diag_data_dir() == "auto-qb-data", "读取异常回落默认"


def test_diag_data_dir_reads_yaml_config_from_argv(tmp_path, monkeypatch):
    """argv 只认存在的 .yml/.yaml: 跳过不存在文件与非 yml 参数, 取首个命中文件的 data_dir。"""
    import sys as _sys

    cfg = tmp_path / "custom.yaml"
    cfg.write_text("config:\n  data_dir: D:/from/argv\n", encoding="utf-8")
    monkeypatch.setattr(_diag, "DEFAULT_CONFIG_FILE", str(tmp_path / "missing.yml"))
    monkeypatch.setattr(
        _sys,
        "argv",
        ["prog", "--export-yaml", str(tmp_path / "not-there.yml"), "--verbose",
         str(cfg)],
    )
    assert _diag._diag_data_dir() == "D:/from/argv"


def test_diag_maybe_arm_debug_log_handler_failure_is_swallowed(monkeypatch, capsys, tmp_path):
    """DEBUG 日志 handler 创建失败: stderr 留痕, 启动看门狗与其它 handler 不受影响。"""
    with _diag_probe(tmp_path, monkeypatch, enabled=True) as (_calls, startup_token):

        def _boom(*a, **kw):
            raise OSError("handler boom")

        monkeypatch.setattr(_diag.logging, "FileHandler", _boom)
        capsys.readouterr()
        _diag._maybe_arm_open_path_diag()
        assert "debug log arm failed" in capsys.readouterr().err
        assert _diag._ACTIVE_WATCHDOG is not startup_token, "二次 arm 覆盖 active, 语义不变"
