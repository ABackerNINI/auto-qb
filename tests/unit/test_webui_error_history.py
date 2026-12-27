"""WEBUI 错误历史前端静态守阵 (计划 S7 · 前端守阵; 数据层 S1 / boot 合并 S3 / 面板 T2 / 断线源 S6)。

守什么: 前端无 JS 测试框架, 错误历史的收集/展示链路断任何一环都是**静默**的 (toast 照弹但不进历史、
徽标不亮、面板空白、后端条目进不来), 只能靠静态接线断言钉住。断言一律按「接线存在性」(grep/结构),
不锁视觉值 (z-index/偏移走真机走查, 计划 §07 明确守阵不管这类值)。后端环的行为守阵在
tests/test_webui_backend_errlog.py (S2), 本文件只管前端。

## 测试计划

- test_frontend_error_history_hooks_present: ui_feedback.js 的 toast() 与 _finishToast() 两处都接
  _recordErrorToast (emit 即收 + settle upsert 双钩子; 漏一处 = sticky 链或直接链丢历史), 且 toast()
  里的收集调用在 sticky 早退 return 之前 (挪到后面 sticky 条 emit 时就漏收)
- test_frontend_error_history_cap_ring: ERR_HISTORY_CAP 存在且 _recordErrorToast / _mergeBackendErrlog
  两处裁剪都是「超限 pop」环形语义 (改成 shift/filter 或无界增长即红)
- test_frontend_error_history_no_persistence: shared/ 层 localStorage/sessionStorage 写入 (setItem)
  逐文件计数钉死不增 —— 历史语义钉死在会话内存 (刷新即失); 读 (getItem) 不算写不拦
- test_frontend_error_history_entry_wired: statusbar.html 有 .sb-err 入口钮 (toggle errPanelOpen) 与
  未读徽标 (errUnread) 绑定; overlays.html 有 .err-panel 面板 (v-if=errPanelOpen) 与清空钮
  (clearErrorHistory 别名中转); state.js 有 errHistory/errUnread 两个无前缀模板别名 (模板代理不认
  _ 前缀, 没别名 = 徽标与面板直接渲染失败); 并钉住 2026-10-09 改名 —— 面板标题/入口 title/空态
  三处用户可见文案一律「通知」(面板不只装错误, 陈述型通知也进它; 退回「错误历史」即红)
  面板根仍与 .toast-wrap 同级(#app 根层 4 空格缩进), S4a 起日头/标题/明细/相对时间节点替代旧
  .err-row/.err-ts/.err-text 形态
- test_frontend_notice_panel_inbox_structure: A 收件箱结构层(S4a/S4b) —— 面板 role/aria/@click.stop
  与 fixed/z 121 尺寸上限不动; .nt-* 族(chip/搜索/确认/日头/水位/行/标题/明细/展开/相对时间)齐备;
  确认框/水位由 v-if 状态控制显隐(不再 hidden 占位); 模板只调公开别名(下划线方法模板代理不可见),
  ui_feedback.js 五个 nt* 格式化别名齐备; ntGroups 按 day key 用 Map 汇总(同日一组, 首次出现序),
  不再只看末组相邻合并; 两行 clamp 与展开态 CSS 在位
- test_frontend_notice_panel_interaction_wired: S4b 交互五类(筛选/搜索/展开/水位/清空)方法齐备;
  清空取消只收确认框不清数据、仅确认钮清历史; 水位用开面板时 id 快照 + 会话内插入序定位, 不用
  Math.max 裸 seq(toast 与后端两把尺); Esc 关闭面板时焦点归还 button.sb-err; 面板视图态不进任何
  存储写入面; CSS 焦点态与 reduced-motion 归零在位
- test_frontend_error_timeout_detail_wired: 全量枚举 shared/*.js 的 error/timeout toast 与
  _finishToast 调用, 每处都带非空 detail(不复制标题); busy→终态的 _settleRunningToast 也透传 detail
  给 toast() -> _recordErrorToast; 不新增调用点
- test_frontend_notice_push_wired: 陈述型通知 _recordNotice (ui_feedback.js) 的三处接线 —— 写
  _errHistory (与 toast/后端同列, cap 同口径) + 计未读 + **不建任何 DOM 浮层**; columns.js 的
  空存储提示经它入列 (2026-10-09 用户实报: 自绘 fixed 横幅遮挡自动化测试截图, 出口改通知面板)
- test_frontend_error_history_copy_wired: 面板行内复制钮 @click 走 copyText 而非 _copyText (Vue 模板
  下划线方法坑, issue 26-10-03-1412; 模板保留域守阵在 test_web, 本条聚焦面板复制钮的接线指向), 且
  commands.js 的 copyText 包装存在并委托 _copyText (别名不是空壳)
- test_frontend_error_history_boot_merge_wired: lifecycle 含 errlog boot 拉取 (本机免鉴权 + auth.js
  密钥路径两处各调一次 _pullErrlogBoot, boot 全量不计未读) + 60s 对账定时器 (setInterval 60000,
  对账 GET 计未读以覆盖 SSE 断档窗口; 与事件不双计靠 merge 先按 "b"+seq 去重; reseed 重启
  全量显式不计未读) + unmounted 撤定时器 (clearInterval _errPollTimer) 三处接线 (漏一处 = 后端条目进不了面板或热重载堆叠)
- test_frontend_errlog_event_wired: S1-b/S1-c(计划 26-11-27-0530) —— startEvents 注册 errlog 监听
  且事件只交 lifecycle.onErrlogEvent(零额外 GET); 落袋复用 _mergeBackendErrlog 的 "b"+seq 去重与
  未读计数, 载荷无 ts 故补到达时刻; 合并按 seq 有序插入(乱序迟到的低 seq 不爬到新条上)、游标只进不退;
  S1 补充单游标回捞静态接线(行为真跑在 r4 node 电池): created 初始化 _errReconcileAfter /
  onErrlogEvent 间隙侦测记回退游标 / _pullErrlog 的 after 优先用回退游标且仅相等时清空 / reseed 同步清回退游标
- test_frontend_tooltip_yields_to_err_panel: ui_feedback.js 的 place() (show 初显与显示期重定位
  共用的定位单点, 2026-10-07 锚定保活重构) 对已开 .err-panel 做落点相交检测 (命中即 hide 不弹,
  防「tooltip 与弹窗重叠」露半截) + MutationObserver addedNodes 分支在面板挂载时收起现显浮层
  (键盘 Enter 开面板不经过 mousedown) 两处接线
"""

import re
from pathlib import Path

from webui_helpers import read_shared

ROOT = Path(__file__).resolve().parents[2]
STATIC = ROOT / "src" / "auto_qb" / "webui" / "static"
SHARED = STATIC / "shared"
TPL = SHARED / "tpl"


def _read(rel: str) -> str:
    return read_shared(rel)


def _fn_body(text: str, signature: str, indent: int = 4) -> str:
    """按方法签名取函数体(到同缩进 `},` 收口); 找不到即断言失败 —— 方法被改名/搬走时守阵要响。
    indent: 收口缩进 —— mixin 方法体在 4 空格, 根组件选项(mounted/unmounted)在 2 空格"""
    m = re.search(r"(?:^|\n)[ \t]*" + re.escape(signature) + r" \{(.*?)\n" + " " * indent + r"\},", text, re.S)
    assert m, f"找不到方法 {signature}(被改名/搬走? 同步本守阵)"
    return m.group(1)


def _js_call_args(text: str, open_pos: int) -> tuple[list[str], int]:
    """从 '(' 后按引号/括号深度切实参(静态守阵够用, 不求值)"""
    args: list[str] = []
    cur: list[str] = []
    quote = None
    esc = False
    depth = 0
    i = open_pos + 1
    while i < len(text):
        c = text[i]
        if quote:
            cur.append(c)
            esc = c == "\\" and not esc
            if c == quote and not esc:
                quote = None
        elif c in ("'", '"', "`"):
            quote = c
            cur.append(c)
        elif c in "([":
            depth += 1
            cur.append(c)
        elif c == "{":
            depth += 1
        elif c == ")" and depth == 0:
            args.append("".join(cur).strip())
            return args, i
        elif c in ")]":
            depth -= 1
            cur.append(c)
        elif c == "}":
            depth -= 1
        elif c == "," and depth == 0:
            args.append("".join(cur).strip())
            cur = []
        else:
            cur.append(c)
        i += 1
    args.append("".join(cur).strip())
    return args, i


def test_frontend_error_history_hooks_present() -> None:
    """S1 双钩子: toast() emit 即收 + _finishToast 终态 upsert, 两处都接 _recordErrorToast"""
    fb = _read("ui_feedback.js")
    record = _fn_body(fb, '_recordErrorToast(id, kind, title, detail = "")')
    assert "this._errHistory" in record, "_recordErrorToast 必须写 _errHistory(收集单点被搬走?)"
    assert "title" in record and "detail" in record, ("_recordErrorToast 缺标题/明细显式契约(退回单条 text = 渲染层又要按标点猜切句)")
    # 收集单点定义存在之后, 两条链各自接线:
    toast = _fn_body(fb, 'toast(title, kind = "info", ms = null, opts = {})')
    at = toast.find("this._recordErrorToast(")
    assert at >= 0, "toast() 缺错误历史收集钩子(直接链 emit 即收断了: error/timeout toast 照弹但不进历史)"
    sticky_at = toast.find("if (opts.sticky) return id;")
    assert 0 <= at < sticky_at, (
        "toast() 的收集钩子必须在 sticky 早退 return 之前(挪到后面 = sticky「等待中」条 emit 时不收, "
        "只能靠 _finishToast 结算, 双钩子退化成单钩子)"
    )
    finish = _fn_body(fb, '_finishToast(id, kind, title, ms = null, detail = "")')
    assert "this._recordErrorToast(" in finish, (
        "_finishToast 缺终态 upsert 钩子(sticky 链丢了历史: busy 不入 ERR_HISTORY_KINDS, "
        "只在结算成 timeout/error 时首次入历史)"
    )


def test_frontend_error_history_cap_ring() -> None:
    """cap 存在 + 两处写入都走「超限 pop」环形语义(防改成无界增长或裁错方向)"""
    fb = _read("ui_feedback.js")
    m = re.search(r"const ERR_HISTORY_CAP = (\d+);", fb)
    assert m and int(m.group(1)) >= 1, "ERR_HISTORY_CAP 常量缺失(环形上限单点被改名/删除)"
    clip = "this._errHistory.length > ERR_HISTORY_CAP) this._errHistory.pop();"
    record = _fn_body(fb, '_recordErrorToast(id, kind, title, detail = "")')
    assert clip in record, "_recordErrorToast 缺超限 pop 裁剪(cap 失守 = 无界增长)"
    assert "this._errHistory.unshift(" in record, "_recordErrorToast 新条目必须 unshift(新在上; 裁剪方向依赖它)"
    life = _read("lifecycle.js")
    merge = _fn_body(life, "_mergeBackendErrlog(items, last, opts = {})")
    assert clip in merge, "_mergeBackendErrlog 缺超限 pop 裁剪(后端合并路径绕开环形上限)"
    # 两处裁剪必须引用同一个常量(口径单点; 各写一个字面量 = 改 cap 只改得到一处)
    assert "ERR_HISTORY_CAP" in record and "ERR_HISTORY_CAP" in merge


# shared/ 层 Web Storage 写入逐文件基线(只数 setItem; getItem 读不算写)。
# 错误历史语义钉死在会话内存 —— 本功能零写入; 任何 shared/ 片段新增一条 setItem(含给错误历史
# 加持久化)都会使计数超基线即红。既有功能加写入属合法演化: 改这里的基线并在行内注明来源。
STORAGE_WRITE_BASELINE = {
    "auth.js": 1,  # autoqb_token
    "config_hub.js": 1,  # hub 视图选择
    "colstyle.js": 1,  # autoqb.colstyle.v1: 列风格五维偏好落盘(setColStyle 写链单点, 计划 26-11-20-0009 S1;
    #     try/catch 隐私模式降级会话内生效, 键面由双清单守阵 test_webui_static_ui_prefs.py 对账)
    "columns.js": 3,  # 列宽/顺序/隐藏
    "drawer.js":
        4,  # drawerHeight / drawerOpen / drawerTab + 合并开关落盘(dtToggleMerge, W4; W7 恢复后选择层落盘随 dtPersistSel 回 drawer_templates.js)
    "drawer_templates.js": 1,  # 模板选择 autoqb.ui.drawerTpl(dtPersistSel, W7 恢复注册表选择层, 计划 26-10-11-2106)
    "menu.js": 1,  # 菜单收合态
    "polling.js":
        1,  # autoqb_version_reload_v1: version-reload 自愈的 reload 时间戳防抖(S3, 计划 26-11-11-0630; sessionStorage 非 localStorage)
    "lifecycle.js": 1,  # autoqb.ui.kbdPersist: 键位常驻开关本机偏好(计划 26-11-14-0041 S5/W2, 关=仅按住反引号)
    "rowlang.js": 1,  # 主表行语言选择(计划 26-10-30-0217 阶段1: data-rowlang 落 localStorage, 刷新后保持)
    "visual_markers_render.js": 1,  # autoqb.ui.vmkRender: 视觉标识多标识呈现档 single(默认)|band(计划 26-12-16-0230 S2/D5=C;
    #     键已在 ui_prefs.js::PREF_KEYS 登记, VMR_PREF.set 单点写, 隐私模式吞异常会话内生效)
    "qb_traffic_chart.js":
        3,  # qbWinGlobal/qbWinShared + qbYAxis{Global,Torrent,Group}(纵轴固定模式, 2026-10-08) + qbFx(动效参数 autoqb.ui.qbFx, R8 plan 26-11-12-1139 §05.5)
    "view.js": 2,  # 视图选择
    "dialogs.js": 2,  # gtm.spike.ack: GTM 虚高告警本机消警键值=gtm_anomaly.ts(计划 26-11-03-1102 S7c/D5, 不写服务端)
    #   + autoqb.ui.caliberHintAck: 状态栏「当前按总量口径」可关闭提示本机标记(计划 26-12-20-2238 D6/D27, 不写服务端)
    "ui_prefs.js": 1,  # 配置备份导入的 ui_prefs 写回(aqbUiPrefsApply, 计划 26-11-14-0624 S3/D3): 只写 PREF_KEYS
    # 内的既有偏好键原文字符串, 键面由双清单守阵(tests/test_webui_static_ui_prefs.py)对账, 零新键
    "delete_flow.js": 1,  # 删除框汇报项锁定偏好(计划 26-12-12-1431 §3.7, _delLockWrite): autoqb.ui.delReannounce
    # 的 on/off 落盘, 键已在 ui_prefs.js::PREF_KEYS 登记; 锁不住(隐私模式)吞异常不影响删除
    "structured_dialog.js":
        1,  # 转移确认「仅本次保留源种子」锁(计划 26-12-13-1656 §3.3; dlgToggleLock/_dlgPrefWrite): autoqb.ui.transferKeepSource 的 on/off 落盘, 键已在 ui_prefs.js::PREF_KEYS 登记, localStorage 不可用时吞异常
}


def test_frontend_error_history_no_persistence() -> None:
    """历史不出会话: shared/ 层 setItem 逐文件计数 == 基线(不增)"""
    from webui_helpers import SHARED_SPLIT_PARTS
    fragments = {f for parts in SHARED_SPLIT_PARTS.values() for f in parts if f != parts[0]}
    counts: dict[str, int] = {}
    for p in sorted(SHARED.glob("*.js")):
        if p.name in fragments:
            continue
        n = len(re.findall(r"(?:localStorage|sessionStorage)\.setItem\(", read_shared(p.name)))
        if n:
            counts[p.name] = n
    assert counts == STORAGE_WRITE_BASELINE, (
        "shared/ 层 Web Storage 写入计数漂移(错误历史零持久化的语义被破坏, 或既有功能加了新写入"
        " —— 后者属合法演化, 更新 STORAGE_WRITE_BASELINE 并行内注明):\n"
        f"  实测: {counts}\n  基线: {STORAGE_WRITE_BASELINE}"
    )


def test_frontend_error_history_entry_wired() -> None:
    """T2 模板接线存在性: 状态栏入口 + 未读徽标 / 面板 + 清空钮 / state.js 无前缀别名"""
    sb = (TPL / "statusbar.html").read_text(encoding="utf-8")
    assert re.search(r'<button class="sb-err"[^>]*@click\.stop="errPanelOpen = !errPanelOpen"',
                     sb), ("statusbar.html 缺错误历史入口钮(.sb-err, toggle errPanelOpen) —— 面板无打开路径")
    assert re.search(r'<span v-if="errUnread > 0" class="sb-err-badge">\{\{ errUnread \}\}</span>',
                     sb), ("statusbar.html 缺未读徽标绑定(errUnread > 0 才显示, 无未读静默 = 保守默认)")
    ov = (TPL / "overlays.html").read_text(encoding="utf-8")
    assert 'v-if="errPanelOpen" class="err-panel"' in ov, "overlays.html 缺错误历史面板(v-if=errPanelOpen)"
    assert re.search(r'^    <div v-if="errPanelOpen" class="err-panel"', ov, re.M
                    ), ("面板不在 #app 根层(与 .toast-wrap 同级 4 空格缩进) —— 挪进 clip-path/transform 容器后 "
                        "fixed 后代会被裁剪或改包含块")
    assert '@click="openNtConfirm()"' in ov, "overlays.html 清空钮未先开二次确认(取消/确认语义被绕过)"
    state = _read("state.js")
    for alias in ("errHistory() {", "errUnread() {", "ntFilter() {", "ntQuery() {", "ntConfirm() {"):
        assert alias in state, f"state.js 缺无前缀模板别名 {alias[:-3]}(模板代理不认 _ 前缀, 没别名 = 面板渲染失败)"
    assert "errPanelOpen(v) {" in state and "this._errUnread = 0;" in state, (
        "state.js 缺 errPanelOpen watcher(开面板清未读) —— 徽标不灭"
    )
    # 改名钉子(2026-10-09): 面板 = 通知(错误 + 陈述型告知), 三处用户可见文案同步
    assert '<span class="err-hd-t">通知</span>' in ov, ("通知面板标题不是「通知」—— 面板不只装错误(陈述型通知也进它), 退回「错误历史」会把告知读成故障")
    assert 'title="通知"' in sb, "状态栏入口 title 不是「通知」(与面板标题同口径, 改名须成对)"
    assert 'class="err-empty">暂无通知<' in ov, "面板空态文案不是「暂无通知」(改名须同步三处可见文案)"


def test_frontend_notice_panel_inbox_structure() -> None:
    """S4a A 收件箱结构层(只钉接线/形态, 不锁 z-index 等视觉数值 —— 走真机走查)。

    四条不变式不动: 三来源写同一 _errHistory(见 hooks/cap/notice 三用例)、_recordNotice 不建 DOM、
    面板挂 #app 根层、cap 引用单点常量。本用例只守新增的结构/格式化接线。
    """
    ov = (TPL / "overlays.html").read_text(encoding="utf-8")
    assert re.search(r'^    <div v-if="errPanelOpen" class="err-panel"', ov,
                     re.M), ("面板必须留在 #app 根层(与 .toast-wrap 同级 4 空格缩进)")
    assert 'role="dialog" aria-label="通知" @click.stop' in ov, "面板 role/aria/@click.stop 被摘(点面板外关闭链会误收)"
    for cls in (
        "nt-tools",
        "nt-chip",
        "nt-search",
        "nt-q",
        "nt-confirm",
        "nt-confirm-yes",
        "nt-confirm-no",
        "nt-list",
        "nt-day",
        "nt-watermark",
        "nt-row",
        "nt-icon",
        "nt-body",
        "nt-title",
        "nt-src",
        "nt-detail",
        "nt-acts",
        "nt-fold",
        "nt-meta",
        "nt-time",
    ):
        assert f'class="{cls}"' in ov or f'class="{cls} ' in ov, f"面板缺 .{cls} 节点(A 收件箱结构断环)"
    for legacy in ("err-row", "err-ts", "err-text", "err-list", "err-dot", "err-src"):
        assert legacy not in ov, f"旧 .{legacy} 节点回潮(时间分组 / 标题明细形态被退化)"
    assert "ntGroups(ntFiltered(errHistory))" in ov and "ntRelTime(e.ts)" in ov and "ntAbsTime(e.ts)" in ov, (
        "面板未接分组 / 相对时间 / 绝对时间公开方法(分组必须吃筛选后的列表)"
    )
    assert "{{ g.label }}" in ov, "日头未用分组标签(今天 / 昨天 / 日期)"
    assert "新通知 / 更早" in ov and 'v-if="ntIsWatermark(e)" class="nt-watermark"' in ov, (
        "水位线未由状态控制显隐(S4b 已从 hidden 占位转为 id 快照接线)"
    )
    assert 'v-if="ntConfirm" class="nt-confirm"' in ov, "清空确认未由状态控制显隐(取消/确认两条路断环)"
    assert not re.search(r'class="nt-(confirm|watermark|acts)" hidden', ov), "hidden 占位回潮(交互已接线, 不能再静态隐藏)"
    code = re.sub(r"<!--.*?-->", "", ov, flags=re.S)
    assert not re.search(r"\b_[A-Za-z]\w*\s*\(", code), "模板出现下划线方法直调(Vue 模板代理不认)"
    fb = _read("ui_feedback.js")
    for alias in ("ntDayKey(ts)", "ntDayLabel(key)", "ntRelTime(ts)", "ntAbsTime(ts)", "ntGroups(list)"):
        assert alias in fb, f"ui_feedback.js 缺模板别名 {alias}(下划线私有函数未公开)"
    grp = _fn_body(fb, "ntGroups(list)")
    assert ("new Map(" in grp and "byKey.get(key)" in grp and "byKey.set(key," in grp and
            "byKey.values()" in grp), ("ntGroups 须按 day key 用 Map 汇总(同日一组/首次出现序/组内原序) —— 跨源 ts 非单调时相邻合并会拆组")
    assert "groups[groups.length - 1]" not in grp and "g.key !== key" not in grp, (
        "ntGroups 回退到「只看末组」相邻合并 —— 同一本地日拆多组, :key 重复致日头重复/Vue 复用错乱"
    )
    css = _read("console_hub_controls.css")
    assert "width: min(460px," in css and "max-height: min(560px," in css, "面板尺寸上限被改回旧档"
    assert "-webkit-line-clamp: 2" in css and ".nt-row.open .nt-detail" in css, "两行截断 / 展开态样式断环"
    assert all(f".{c}[hidden]" in css for c in ("nt-confirm", "nt-watermark", "nt-acts")
              ), ("hidden 占位缺作者样式压制 —— display:flex 会盖掉 UA [hidden], 占位提前显形")


def test_frontend_notice_push_wired() -> None:
    """陈述型通知 _recordNotice 的接线(colums.js 空存储提示的出口, 2026-10-09 改道)

    该提示原先是运行时插进 body 的 fixed 横幅: 压页面内容 + **每次自动化测试都触发**(测试用全新
    浏览器上下文, 没有"已提示"去重标记) ⇒ 每张截图都被盖一截。出口改通知面板后, 判据 = 1. 进
    _errHistory(与 toast / 后端同列, cap 同单点); 2. 计未读(面板收起时入口徽标提示有话要说);
    3. **不碰 DOM**(再建浮层 = 本坑复发)。
    """
    fb = _read("ui_feedback.js")
    rec = _fn_body(fb, '_recordNotice(title, detail, level = "info")')
    assert "this._errHistory.unshift(" in rec, "_recordNotice 不写 _errHistory(通知进不了面板)"
    assert "ERR_HISTORY_CAP" in rec and "this._errHistory.pop();" in rec, (
        "_recordNotice 缺 cap 裁剪或没引用 ERR_HISTORY_CAP(口径单点; 绕开 = 无界增长)"
    )
    assert "this._errUnread++" in rec, "_recordNotice 不计未读(面板收起时入口无徽标 = 通知静默丢失)"
    assert 'source: "notice"' in rec and "kind," in rec, ("通知条目缺 source/kind 标记(与 toast/backend 两条来源混同)")
    # §3.9 S2-B: 可选 level 三级映射, 缺省 info 保持 columns_persist 零变化
    assert 'level === "warn" ? "warn" : level === "danger" ? "error" : "info"' in rec, (
        "_recordNotice 缺 warn/danger 等级映射(通知面板徽标/过滤无法按等级着色)"
    )
    assert "document.createElement" not in rec and "appendChild" not in rec, (
        "_recordNotice 建了 DOM —— 陈述型通知再走浮层即复发「遮挡截图 / 压住内容」(2026-10-09 实报)"
    )
    col = _read("columns.js")
    assert "this._recordNotice(" in col, "columns.js 空存储提示没走 _recordNotice(出口回退成浮层即复发)"


def test_frontend_error_history_copy_wired() -> None:
    """面板行内复制钮走 copyText(模板安全别名), 不直调 _copyText; 包装非空壳"""
    ov = (TPL / "overlays.html").read_text(encoding="utf-8")
    assert re.search(r'<button type="button" class="err-copy" @click="copyText\(e\.title',
                     ov), ("err-copy 复制钮未走 copyText(下划线方法模板调不到, issue 26-10-03-1412 —— 改了即整行复制失效)")
    ov_code = re.sub(r"<!--.*?-->", "", ov, flags=re.S)  # 剥掉 HTML 注释(注释里点名 _copyText 是禁令本身)
    assert "_copyText" not in ov_code, "overlays.html 出现 _copyText 直调(Vue 模板保留域, 渲染即 ReferenceError)"
    cmd = _read("commands.js")
    wrapper = _fn_body(cmd, "copyText(text, label)")
    assert "this._copyText(text, label)" in wrapper, "commands.js 的 copyText 必须委托 _copyText(别名空壳 = 复制静默无效)"


def test_frontend_error_history_boot_merge_wired() -> None:
    """S3 三处接线: boot 拉取(两条启动路径) + 60s 补拉定时器 + unmounted 撤定时器"""
    life = _read("lifecycle.js")
    mounted = _fn_body(life, "async mounted()", indent=2)  # 根组件选项 2 空格
    assert "this._pullErrlogBoot();" in mounted, "lifecycle mounted 缺 boot 全量拉取(本机免鉴权路径后端条目进不了面板)"
    auth = _read("auth.js")
    assert "this._pullErrlogBoot();" in auth, "auth.js bootstrap 成功路径缺 boot 全量拉取(密钥路径后端条目进不了面板)"
    boot = _fn_body(life, "async _pullErrlogBoot()")
    assert "this._pullErrlog(false)" in boot, "boot 全量必须不计未读(false; 开页即见, 计未读 = 开页就挂红色徽标)"
    assert "const ERR_POLL_INTERVAL_MS = 60000;" in life, "60s 补拉节拍常量缺失(被改名/改值后守阵同步)"
    poll = _fn_body(life, "_startErrPoll()")
    assert "setInterval(() => this._pullErrlog(true), ERR_POLL_INTERVAL_MS);" in poll, (
        "缺 60s 对账定时器(true: 补回 SSE 断档期错误要亮未读徽标; 去重先行不双计)"
    )
    assert "if (this._errPollTimer) return;" in poll, "补拉定时器必须幂等(双启动路径/重入不叠定时器)"
    unmounted = _fn_body(life, "unmounted()", indent=2)
    assert "clearInterval(this._errPollTimer);" in unmounted, "unmounted 缺撤补拉定时器(热重载句柄堆叠, 补拉越跑越密)"


def test_frontend_errlog_event_wired() -> None:
    """S1-b/S1-c: errlog 事件接线存在性(行为真跑在 r4 node 电池, 本条钉链路不断)"""
    sse = _fn_body(_read("polling.js"), "async startEvents()")
    assert 'es.addEventListener("errlog",' in sse, "startEvents 缺 errlog 监听(错误最坏仍等 60s)"
    assert "this.onErrlogEvent(JSON.parse(" in sse, "errlog 事件未交 lifecycle 落袋单点"
    assert "/api/errlog" not in sse, "事件路径额外发 GET(S1-b 明禁: 即到即落袋, GET 只作对账)"

    life = _read("lifecycle.js")
    handler = _fn_body(life, "onErrlogEvent(payload)")
    assert "this._mergeBackendErrlog(" in handler and "countUnread: true" in handler, (
        "事件落袋未复用 _mergeBackendErrlog 的去重/未读逻辑(面板关闭期错误静默丢失)"
    )
    assert "Date.now()" in handler, ("append_err 只推 {seq,level,title,detail,src}(无 ts), 落袋必须补到达时刻, 否则时钟落在 1970")
    merge = _fn_body(life, "_mergeBackendErrlog(items, last, opts = {})")
    assert '"b" + it.seq' in merge, "去重键 \"b\"+seq 被改坏(重拉/重复事件会重复计未读)"
    assert "splice(" in merge and "old.seq < it.seq" in merge, ("缺按 seq 降序插入(出锁广播乱序时迟到的低 seq 会爬到新条上面)")
    assert "last > (this._errLogCursor || 0)" in merge, "游标 max 只进不退被改坏(迟到低 seq 事件会把游标倒退)"
    # S1 补充(单游标回捞): 静态接线存在性(行为真跑在 test_webui_static_r4_poll_auth_lifecycle 电池)
    created = _fn_body(life, "created()", indent=2)
    assert "this._errReconcileAfter = null;" in created, "created 缺对账回退游标初值(undefined 会让 ?? 误判)"
    assert "it.seq > cursor + 1" in handler, "onErrlogEvent 缺间隙侦测(seq 跳跃 = 有事件被 notify 丢弃)"
    assert "this._errReconcileAfter = Math.min(" in handler, "间隙侦测未记回退游标(缺口永久滞留)"
    pull = _fn_body(life, "async _pullErrlog(countUnread)")
    assert "this._errReconcileAfter != null ? this._errReconcileAfter : (this._errLogCursor || 0)" in pull, (
        "60s GET 的 after 未优先用回退游标(游标推过后低 seq 条目捞不回)"
    )
    assert "this._errReconcileAfter === after" in pull, ("回捞成功缺条件清空(GET 在途新事件重新标记的缺口会被误清)")
    assert "this._errReconcileAfter = null;" in pull, "reseed 路径缺回退游标归置(旧代 seq 污染重拉)"
    assert "_errlogReseed(last, this._errLogCursor || 0)" in pull, ("后端重启 seq 归零的重拉判定被摘掉")
    assert "{ countUnread: false }" in pull, ("reseed 重启全量必须显式不计未读(整环旧条目不把徽标刷爆)")


def test_frontend_notice_panel_interaction_wired() -> None:
    """S4b 五类交互静态接线: 筛选/搜索/展开/水位/清空 + 键盘可达 + 零持久化"""
    ov = (TPL / "overlays.html").read_text(encoding="utf-8")
    fb, state = _read("ui_feedback.js"), _read("state.js")
    life, css = _read("lifecycle.js"), _read("console_hub_controls.css")
    for f in ("_ntFilter", "_ntQuery", "_ntOpen", "_ntConfirm", "_ntWatermarkIds"):
        assert f + ":" in state, f"state.js 缺视图字段 {f}(会话内, 禁止持久化)"
    watcher = state[state.find("errPanelOpen(v)"):state.find("colStyle: {")]
    assert "new Set(this._errHistory.map((e) => e.id))" in watcher, "开面板未按 id 快照水位(两把 seq 不可比)"
    assert "this._ntWatermarkIds = null;" in watcher, "关面板未清快照(再开应重新记)"
    for sig in (
        "setNtFilter(kind)", "setNtQuery(q)", "ntFiltered(list)", "ntKindCount(kind)", "toggleNtFold(id)",
        "openNtConfirm()", "confirmNtClear()", "ntIsWatermark(e)", "ntIsOpen(id)"
    ):
        assert sig in fb, f"ui_feedback.js 缺模板可调用方法 {sig}"
    filtered = _fn_body(fb, "ntFiltered(list)")
    assert all(f in filtered for f in ("e.title", "e.detail", "e.src")), "搜索口径必须是标题/明细/src"
    assert "this._errHistory" in _fn_body(fb, "ntKindCount(kind)"), "chip 计数须基于全量历史"
    cancel = fb[fb.find("cancelNtConfirm()"):fb.find("confirmNtClear()")]
    assert "_clearErrorHistory" not in cancel and "_errHistory" not in cancel, "取消清空也清了数据(应零写)"
    assert "this._clearErrorHistory()" in _fn_body(fb, "confirmNtClear()"), "只有确认钮才清历史"
    wm = _fn_body(fb, "ntIsWatermark(e)")
    assert "_ntWatermarkIds" in wm and "ids.has(e.id)" in wm and "findIndex" in wm, "水位线须按 id 快照+插入序"
    assert "Math.max" not in wm, "水位线用裸 seq —— toast 与后端两把尺不可比"
    for needle in (
        '@click="openNtConfirm()"', '@click="confirmNtClear()"', '@click="cancelNtConfirm()"',
        '@click="setNtFilter(\'error\')"', '@input="setNtQuery($event.target.value)"', '@click="toggleNtFold(e.id)"'
    ):
        assert needle in ov, f"面板模板缺接线 {needle}"
    assert len(re.findall(r'class="nt-chip"', ov)) == 4, "chip 必须四项"
    # 四个 chip 必须各自渲染 ntKindCount(同类 key)的计数 —— 模板漏渲染时切 chip 后可见行数
    # 无法与计数对齐(计划 D11/S4 验收); 只钉接线, 不锁视觉排版。
    for kind in ("all", "error", "warn", "info"):
        chip_lines = [ln for ln in ov.splitlines() if f"setNtFilter('{kind}')" in ln]
        assert chip_lines and all(f"ntKindCount('{kind}')" in ln
                                  for ln in chip_lines), (f"{kind} chip 未渲染 ntKindCount('{kind}') 计数")
        assert all('class="nt-count"' in ln for ln in chip_lines), f"{kind} chip 计数节点缺 .nt-count"
    assert all(
        f'type="button" class="{c}"' in ov
        for c in ("nt-confirm-yes", "nt-confirm-no", "nt-fold", "err-copy", "err-clear")
    ), "交互钮必须原生 button"
    assert 'class="nt-q" type="search"' in ov, "搜索框必须原生 input"
    esc = life[life.find("else if (this.errPanelOpen)"):life.find("else if (this.relPop.open)")]
    assert 'querySelector("button.sb-err")' in esc and "sbErr.focus()" in esc, "Esc 关面板未归还入口焦点"
    # lifecycle.js 的 kbdPersist setItem 是既有基线, 由 no_persistence 用例逐文件钉死
    assert all(
        not re.search(r"(?:localStorage|sessionStorage)\.setItem\(", _read(r)) for r in ("state.js", "ui_feedback.js")
    ), "面板视图态不得进 Web Storage"
    assert "@media (prefers-reduced-motion: reduce)" in css and ".err-panel *" in css, "缺 reduced-motion 归零"
    assert ".nt-chip:focus-visible" in css and ".nt-search:focus-within" in css, "面板键盘焦点态缺失"


def test_frontend_error_timeout_detail_wired() -> None:
    """S3b: 所有 error/timeout 提示必须带具体明细, 不复制标题 / 不留空串"""
    call_re = re.compile(r"\b(?:this\.)?(toast|_finishToast|_settleRunningToast)\s*\(")
    idx = {"toast": 3, "_finishToast": 4, "_settleRunningToast": 5}
    seen = 0
    for p in sorted(SHARED.glob("*.js")):
        text = p.read_text(encoding="utf-8")
        for m in call_re.finditer(text):
            line = text[text.rfind("\n", 0, m.start()) + 1:text.find("\n", m.start())]
            if line.strip().startswith(("*", "//")):
                continue  # 注释里的示例不算调用点
            args, _ = _js_call_args(text, m.end() - 1)
            kind = args[1].strip() if len(args) > 1 else ""
            hit = kind in ('"error"', "'error'", '"timeout"', "'timeout'")
            hit = hit or (
                m.group(1) == "_settleRunningToast" and
                any(k in kind for k in ("error", "timeout", "errN", "toastKind"))
            )
            if not hit:
                continue
            seen += 1
            d = args[idx[m.group(1)]].strip() if len(args) > idx[m.group(1)] else ""
            assert len(d) > 4 and d not in ('""', "''"), f"{p.name}:{m.group(1)} 缺 detail"
            assert d != args[0].strip(), f"{p.name} 的 detail 复制了标题"
    assert seen >= 50, f"枚举到的 error/timeout 调用点只有 {seen} 处(守阵覆盖退化?)"
    settle = _fn_body(
        _read("commands.js"), 'async _settleRunningToast(ref, kind, text, ms = null, minShow = 900, detail)'
    )
    assert "this.toast(text, kind, ms, { detail })" in settle, "busy→终态未透传 detail 给 toast()"
    finish = _fn_body(_read("ui_feedback.js"), '_finishToast(id, kind, title, ms = null, detail = "")')
    assert "this._recordErrorToast(id, kind, title, detail)" in finish, "_finishToast 未把 detail 写入历史"


def test_frontend_tooltip_yields_to_err_panel() -> None:
    """tooltip 让位于错误历史面板的两处接线(26-10-07 用户报「错误历史 tooltip 与弹窗重叠」):
    面板(z 121)开在状态栏右段正上方, tooltip(z 90)落点与它相交时弹了只会被压住露半截 ——
    place() 相交即 hide 不弹(show 初显与显示期重定位共用该单点); 键盘 Enter 开面板不经过
    mousedown, 面板挂载时再由观察器收起
    现显浮层。接线存在性断言, 不锁几何值(z-index/落点走真机走查口径)。"""
    fb = _read("ui_feedback.js")
    # show() 内的相交检测: 必须在定位算完后判交, 命中走 hide() 收起(不是挪锚点/抬高 z 盖回去)
    # place() = show 初显与显示期重定位(watch/tick)共用的定位单点(2026-10-07 锚定保活重构),
    # 相交检测随定位逻辑一并收进单点 —— 初显与重定位两条路径的避让口径天然一致
    show = fb[fb.find("function place(anchor)"):fb.find("function enter(")]
    assert 'querySelector(".err-panel")' in show, "place() 缺错误历史面板重叠检测(面板开着时 tooltip 弹进面板区域只露半截)"
    assert "hide(); return;" in show, "tooltip 与已开面板相交时必须 hide() 收起(宁可不弹口径, 同锚点脱离分支)"
    # 观察器挂载分支: addedNodes 出现 .err-panel(自身或子树)即 hide —— 键盘开面板路径的浮层滞留
    obs = fb[fb.find("new MutationObserver"):fb.find(".observe(document")]
    assert 'n.classList.contains("err-panel") || n.querySelector(".err-panel")' in obs, (
        "观察器缺面板挂载收起分支(键盘 Enter 开面板不经 mousedown, 现显浮层滞留面板底下)"
    )
    assert "hide()" in obs, "面板挂载分支必须调 hide() 收起现显浮层"


if __name__ == "__main__":
    raise SystemExit(__import__("pytest").main([__file__, "-q"]))
