"""WEBUI 通知面板显式四字段契约的跨层守阵(计划 26-12-07-2105 S5)。

S1-S4 已分别钉住后端环/前端收集/面板交互; 本文件只把「产生点打标 -> 环条目 ->
SSE 事件 -> /api/errlog -> 前端 _errHistory 映射」这条链上的 title/detail/src
钉成同一个契约, 并守「未打标不按标点切句」与「视图态零持久化」。

## 测试计划

- test_tagged_record_reads_title_detail_attrs: notify() 打标记录可读 aq_title/aq_detail, 经 handler 入环原样透传
- test_untagged_fallback_keeps_detail_verbatim: 未打标标题兜底来源模块名, 明细保留原文不按标点切句(行为+静态)
- test_append_err_is_keyword_only: append_err 四参数全是关键字签名, 无 msg 形参
- test_ring_sse_and_errlog_share_contract: 环条目/SSE 载荷/errlog 响应同带 title/detail/src 且无 msg
- test_frontend_err_history_mapping_matches_four_fields: 前端 _errHistory 三来源映射与模板搜索/渲染逐字对齐
- test_panel_view_state_has_no_storage_write: 筛选/搜索/展开/确认/水位五态不进 Web Storage
"""
import inspect
import logging
import re
from pathlib import Path
from types import SimpleNamespace

from auto_qb.infra.logging import DETAIL_ATTR, TITLE_ATTR, notify, record_detail, record_title
from auto_qb.webui.runtime import WebErrLogHandler, WebUIRuntime
from helpers import capture_logs
from webui_helpers import read_shared

ROOT = Path(__file__).resolve().parents[2]


def _record_via_notify(name, title, detail, domain=""):
    """走显式出口产生一条真 LogRecord, 不经全局 logger 挂环(不污染其它用例)"""
    lg = logging.getLogger(name)
    with capture_logs(name) as cap:
        notify(lg, logging.WARNING, title, detail, domain=domain)
    return cap.records[0]


def _emit(rt, record):
    WebErrLogHandler(rt).emit(record)


def test_tagged_record_reads_title_detail_attrs():
    rec = _record_via_notify("auto_qb.contract.probe", "同步失败", "明细: 第一句。第二句?", domain="site")
    assert getattr(rec, TITLE_ATTR) == "同步失败"
    assert getattr(rec, DETAIL_ATTR) == "明细: 第一句。第二句?"
    assert (record_title(rec), record_detail(rec)) == ("同步失败", "明细: 第一句。第二句?")
    rt = WebUIRuntime(SimpleNamespace())
    _emit(rt, rec)
    item = rt.err_log_ring[-1]
    assert (item["title"], item["detail"], item["src"]) == ("同步失败", "明细: 第一句。第二句?", "site")


def test_untagged_fallback_keeps_detail_verbatim():
    rec = _record_via_notify("auto_qb.contract.plain", "标题不写这句: 第一句。第二句? 末句!", "")
    # notify 本身是打标出口: 这里模拟漏打标的产生点, 只留 msg 原文给出口兜底
    rec = logging.LogRecord("auto_qb.contract.plain", logging.WARNING, __file__, 1, rec.msg, None, None)
    rt = WebUIRuntime(SimpleNamespace())
    _emit(rt, rec)
    item = rt.err_log_ring[-1]
    assert item["title"] == item["src"] == "plain"
    assert item["detail"] == "标题不写这句: 第一句。第二句? 末句!"
    split_rx = re.compile(r"\bsplit\(\s*(?:['\"][^'\"]*[。！？!?；;，]|/\[)")
    for src in (
        inspect.getsource(WebUIRuntime.append_err),
        read_shared("ui_feedback.js"),
        read_shared("lifecycle.js"),
    ):
        assert not split_rx.search(src), "渲染/出口按标点切句, 显式契约退化"
        assert "re.split" not in src


def test_append_err_is_keyword_only():
    sig = inspect.signature(WebUIRuntime.append_err)
    assert sig.parameters and all(
        p.kind is inspect.Parameter.KEYWORD_ONLY for name, p in sig.parameters.items() if name != "self"
    )
    assert set(sig.parameters) == {"self", "title", "detail", "src", "level"}
    assert "msg" not in sig.parameters


def test_ring_sse_and_errlog_share_contract():
    from fastapi.testclient import TestClient

    from auto_qb.webui import create_app

    rt = WebUIRuntime(SimpleNamespace())
    q = rt.subscribe()
    _emit(rt, _record_via_notify("auto_qb.contract.api", "短标题", "动作为 X。原因在 Y。", domain="site"))
    ring_item = rt.err_log_ring[-1]
    payload = q.get_nowait()["payload"]
    assert set(ring_item) == {"seq", "ts", "level", "title", "detail", "src"}
    assert "msg" not in ring_item and "msg" not in payload

    mgr = SimpleNamespace(
        config=SimpleNamespace(
            web=SimpleNamespace(enabled=True, host="127.0.0.1", port=8080, token="", skip_local_verify=False)
        )
    )
    mgr.web = rt
    rt.token = "notice-contract-token"
    body = TestClient(create_app(mgr)).get("/api/errlog", headers={
        "Authorization": "Bearer notice-contract-token"
    }).json()
    item = body["items"][0]
    for field in ("title", "detail", "src"):
        assert ring_item[field] == payload[field] == item[field] == {
            "title": "短标题",
            "detail": "动作为 X。原因在 Y。",
            "src": "site"
        }[field]


def test_frontend_err_history_mapping_matches_four_fields():
    fb, life = read_shared("ui_feedback.js"), read_shared("lifecycle.js")
    ov = (ROOT / "src/auto_qb/webui/static/shared/tpl/overlays.html").read_text(encoding="utf-8")
    # 三来源写同一列: toast / notice / backend 都落 title/detail/src, 不落单条 text
    assert 'title, detail, src: "", source: "toast"' in fb
    assert 'title, detail, src: "", source: "notice"' in fb
    merge = life[life.find("_mergeBackendErrlog(items, last, opts = {})"):life.find("onErrlogEvent(payload)")]
    assert all(f in merge for f in ('title: it.title,', 'detail: it.detail || "",', 'src: it.src || "",'))
    assert "msg:" not in merge
    assert "[e.title, e.detail, e.src]" in fb, "搜索口径与四字段契约不一致"
    assert "{{ e.title }}" in ov and "{{ e.detail }}" in ov, "模板未逐字渲染 title/detail"


def test_panel_view_state_has_no_storage_write():
    # 口径限制: 浏览器无读 state_file 字节的端点; 会话隔离只能靠请求体拦截(e2e)+
    # 这里的静态断言(无 Web Storage 写面), 不能声称已扫描磁盘上的 state_file。
    fields = ("_ntFilter", "_ntQuery", "_ntOpen", "_ntConfirm", "_ntWatermarkIds")
    for rel in ("state.js", "ui_feedback.js", "lifecycle.js"):
        src = read_shared(rel)
        for field in fields:
            assert field in src or rel == "lifecycle.js", f"{rel} 缺会话态字段 {field}"
            assert not re.search(
                r"(?:localStorage|sessionStorage)\.setItem\([^)]*" + field, src
            ), f"{rel} 把面板视图态 {field} 写进了 Web Storage"
