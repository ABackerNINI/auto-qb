"""S0.2 确定性复现: Shell 挂死占住 open-path 请求线程, WEBUI 请求无响应

## 测试计划(每个测试函数一条)
- test_open_path_request_thread_blocked_by_shell_hang: 把 _win_shell_open 换成 Event.wait 挂起,
  独立线程 POST /api/open-path -> 触达挂起点后线程仍被占死、请求无响应; finally 放闸并 join
"""
import threading
from types import SimpleNamespace

from auto_qb.infra import utils as aq_utils
from web_hr_support import _AUTH_HEADER_KEY

# 兜底自放闸秒数: 正常路径由 finally 立即 set, 不会真等这么久(防 worker 被拖死)
_HANG_FALLBACK_S = 8.0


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
