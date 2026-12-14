"""WEB UI P1 改案新增行为补测试覆盖 (issue 26-12-03-0235) 测试计划:
静态守阵钉住 S2/S3 三处新行为 —— 关闭钮可访问名、破坏性确认框默认焦点、
recheck 在途反馈; 既有守阵只测旧语义, 这些行为被回退时应当场判红。

## 测试计划(每个测试函数一条)

- test_dialog_shell_close_button_accessible_name: dialog-shell 的 add-dialog-x 关闭钮必须
  自带 aria-label="关闭"(图标钮无可见文字), 且不复活 title 悬浮提示
- test_danger_modal_focus_lands_on_cancel: _openModal 的 danger 分支必须把默认焦点落到
  .modal-actions 里的取消钮(.bt.ghost)并 return, 非 danger 仍落 modalOk(Enter 即确认)
- test_recheck_inflight_toast_settled: recheck 命令必须走 _runningToast 挂在途条, 成功/失败
  两条回执都用 _settleRunningToast 收口到同一句柄, 发送异常走 _finishToast 清条
"""
import os
import re

from webui_helpers import STATIC_ROOT

_SHARED = os.path.join(STATIC_ROOT, "shared")


def _read(name):
    with open(os.path.join(_SHARED, name), encoding="utf-8") as fh:
        return fh.read()


def test_dialog_shell_close_button_accessible_name():
    shell = _read(os.path.join("tpl", "dialog-shell.html"))
    close_btns = [btn for btn in re.findall(r"<button\b[^>]*>", shell) if "add-dialog-x" in btn]
    assert len(close_btns) == 1, "dialog-shell.html 应有且仅有 1 个 add-dialog-x 关闭钮(组件收敛后单点)"
    btn = close_btns[0]
    assert 'aria-label="关闭"' in btn, "dialog-shell 关闭钮缺 aria-label=关闭(纯图标钮无可见文字, 读屏不可达)"
    assert "title=" not in btn, "dialog-shell 关闭钮不得复活 title 悬浮提示(全站走 ui_feedback 自绘提示)"


def test_danger_modal_focus_lands_on_cancel():
    fb = _read("ui_feedback.js")
    start = fb.find("_openModal(cfg) {")
    assert start >= 0, "ui_feedback.js 找不到 _openModal(cfg)(改名或挪走了? 同步本守阵)"
    end = fb.find("_applyExtraBtnGhost() {", start)
    assert end > start, "ui_feedback.js 找不到 _applyExtraBtnGhost 锚点(焦点段边界被改? 同步本守阵)"
    body = fb[start:end]

    ok_ref = body.find("const ok = this.$refs.modalOk;")
    danger = body.find("if (this.modal.danger) {")
    ok_focus = body.find("ok.focus();")
    assert ok_ref >= 0 and danger > ok_ref and ok_focus > danger, \
        "_openModal 必须先取 modalOk, 再走 danger 分支, 最后才是非 danger 的 ok.focus()"
    assert 'ok.parentElement.querySelector(".bt.ghost")' in body, \
        "danger 分支必须从 modal-actions 里定位取消钮(.bt.ghost), 不能只测 modalOk 在场"
    assert "if (cancel) cancel.focus();" in body, \
        "danger 分支必须把默认焦点落到取消钮(避免 Enter 误触发不可逆删除)"
    assert "return;" in body[danger:ok_focus], \
        "danger 分支必须 return, 否则随后 ok.focus() 会把焦点抢回确认钮"


def test_recheck_inflight_toast_settled():
    src = _read("commands_send.js")
    assert "let recheckRun = null;" in src, "recheck 在途句柄必须在 try 外声明(catch 里也要能清条)"

    starts = [ln for ln in src.splitlines() if 'action === "recheck"' in ln and "_runningToast(" in ln]
    assert len(starts) == 1, "recheck 必须且只能在一处挂 _runningToast 在途条"
    line = starts[0]
    assert "recheckRun = this._runningToast(" in line, "recheck 在途条必须挂到 recheckRun 句柄"
    assert "强制重新检查已提交: ${countSuffix}" in line, "recheck 在途条缺计数文案(提交后长耗时需明确反馈)"

    settle_at = src.find("if (recheckRun) {")
    assert settle_at > 0, "recheck 回执缺 _settleRunningToast 收口分支"
    settle_end = src.find("} else if (r.ok)", settle_at)
    assert settle_end > settle_at, "recheck 收口段边界找不到(同步本守阵)"
    settle = src[settle_at:settle_end]
    assert '_settleRunningToast(recheckRun, r.ok ? "ok" : "error",' in settle, \
        "recheck 成功/失败必须结算同一在途句柄, 不能另起一条普通 toast"
    # S1c(§3.7): 失败档改走回执 helper, 手拼的 "${label}失败: ${r.error}" 已删除
    assert "已执行: ${label}${countSuffix}" in settle and ": rc.title, r.ok ? 2500 : 8000" in settle, \
        "recheck 结算缺成功/失败两种文案(S1c 失败档改走回执 helper)"
    assert "window.AQB_RECEIPT._rcFail(label, label, r," in src, \
        "recheck 失败档未走回执 helper(S1c §3.7)"
    assert re.search(r'_finishToast\(recheckRun\.tid, "error", "强制重新检查失败: 命令未能送达", 6000, .+\)', src), \
        "发送异常必须清掉 recheck 在途条, 否则 sticky 条永远挂在屏上"
