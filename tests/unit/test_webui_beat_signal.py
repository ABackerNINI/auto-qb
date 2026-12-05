"""test_webui_beat_signal 测试计划: beat 活信号后端入口(plan 26-12-06-0531 S1/D3)

## 测试计划

- test_flush_views_emits_one_beat_with_current_ver: 调一次 flush_views ⇒ 订阅队列恰一条 beat, ver 等于当前版本
- test_flush_views_without_subscriber_is_noop: 无订阅者时 notify 内部空转, 零异常
"""

from types import SimpleNamespace

from auto_qb.webui.runtime import WebUIRuntime

from webui_helpers import make_store


def _runtime() -> WebUIRuntime:
    """最小宿主: 只有 store(flush_views 不触 Web 活跃门, 不重建视图)"""
    return WebUIRuntime(SimpleNamespace(store=make_store()))


def test_flush_views_emits_one_beat_with_current_ver():
    """每拍入口恰推一条 beat, payload 只带当前 group_view_ver, 不多推"""
    rt = _runtime()
    q = rt.subscribe()
    ver = rt.group_view_ver
    rt.flush_views()
    ev = q.get_nowait()
    assert q.empty(), "一次 flush_views 只推一条 beat"
    assert set(ev) == {"type", "payload", "ts"}
    assert ev["type"] == "beat"
    assert ev["payload"] == {"ver": ver}, "beat 带当前版本号(静默期同版本, 前端据此去重)"


def test_flush_views_without_subscriber_is_noop():
    """无订阅者: notify 内部空转(订阅表为空), 不抛异常也不留计数异常"""
    rt = _runtime()
    assert rt.subscriber_count() == 0
    rt.flush_views()
    assert rt.subscriber_count() == 0
