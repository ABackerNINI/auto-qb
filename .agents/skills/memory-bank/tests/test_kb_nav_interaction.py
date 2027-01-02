"""test_kb_nav_interaction 测试计划: kb.nav 导航页守阵 (计划 memory-bank/plans/26-10-04-0952-plan-kb-nav-page.html §06)。

守什么: nav 数据层 / 服务层 / 页面壳的三条红线 --
1. **数据形状稳定**: collect_nav() 输出 {stamp, items, topics, counts} 是壳的三视图与未来视图
   共同的数据契约, 字段一漂移前端全线静默空白; stamp 必须取数据自带的 doc-updated 最大值,
   一旦混进当前时钟, 静态导出件与多 clone 合并都会出现"假新"戳 (纪律同 gen_doc_map)。
2. **静态映射防穿越**: 「打开原文」路由 resolve 后必须严格落在 memory-bank/ 内 —— ../ 与
   %2e%2e / ..%2f / 反斜杠等变体一律 403/404, 绝不能把仓库根之外 (config.yml / auto-qb-data/)
   的文件吐给浏览器。
3. **页面壳自足**: 三视图容器与切换控件在位 (壳被误改丢了视图等于丢了用户拍板的三选三)、
   dark 口径 (conventions/webui.md)、零外链资源 (本地工具不得依赖网络)。
3'. **台账可读性**: 状态列钉在形态右侧、标题左侧 (2026-10-04 用户定调); 状态筛选不得被 30s
   轮询重播种 (同日用户报「状态筛选器每隔一会儿自动重置」, 根因见 kb.pit show poll-reseed-filter-2026-10-04-kb-nav)。
3''. **筛选器持久化**: 筛选 / 选择类状态 (台账四组 + 排序 + 双搜索 + 卡片三组 + 展开态) 落
   localStorage, 刷新后不丢 (2026-10-05 用户报「每次刷新重置」); 装载点全壳唯一且在 boot, derive()
   绝不读写 —— 否则 30s 轮询会把用户改的筛选洗掉 (与 pin 同源)。还原须对 schema 校验 (见
   kb.pit show ui-location-persist-e2b53aebab), 且已知状态先并入 statusSeeded 台账, 否则刷新后首轮
   derive() 会把用户取消过的已知状态又加回来 (与 3' 同一根因)。
3'''''. **列标题行可分辨**: 台账列头 (时间戳 / 形态 / 状态 / 标题 …) 底色必须与数据行**和**工具栏
   两面都拉开可测的明度差 (2026-10-05 用户报「kb.nav 标题栏颜色与其余部分难区分」, 澄清后
   = 这一行列头)。列头曾与数据行共用 --bg ⇒ 逐通道差 0。
3''''. **顶栏保持原样**: 顶栏底色必须**留在 `--paper`** —— 用户 2026-10-05 明确撤销了顶栏配色改动
   (排查途中把"标题栏"误认成顶栏、改了一版, 澄清后按范围守恒撤销)。顶栏与侧栏 / 工具栏确实
   逐通道差 0 (同款缺陷), 但用户知情后选择不动, 所以本条**反着守** (改了就是越界, 停下来问)。
   修法口径仍留在 kb.pit show layout-css-fit-content-min-width-100-min-width-0 同名条。
3'''. **状态色可读**: 状态徽章底色 + 文字色必须一眼可分 (2026-10-05 用户报「open/done 状态底色相近」)。
   两个坑: 1. `.chip{color:var(--dim)}` 与 `.chip.st-*` 同特异性且写在更靠后, 会把状态文字色整个盖掉
   (改前实测五个状态 chip 文字全是 --dim 灰); 2. cyan / green 两个令牌亮度几乎相同, 同透明度时底色
   实测 #16272b vs #1b2624 肉眼不可分 —— 光换色相没用, 必须靠**明度 (alpha)** 拉开。

另守一条**单点不回归**: nav_data 只许在 collect() 条目上做加法 enrich, 不许改
gen_doc_map.collect() 本体的键集合 —— 它是闸门/守阵消费单点 (计划 §01 拍板: 消费方零变动)。

数据一律用 tests 内桩 memory-bank 目录 (tmp_path 现造), 不依赖真实库的数量; 服务测试起在
127.0.0.1 随机端口 (tests/sidefx.py 放行回环), 不产生网络外呼; 全部进程内起线程, 不起子进程 ——
拉取端点用**桩 git 运行器** (monkeypatch nav_server._git) 测分类与编排, 同样不起子进程。

## 测试计划

- test_esc_retreat_chain_single_point: 全壳唯一 document-level Escape 链 (escRetreat 退四档齐) + gq/cq per-input 清词恰两处
- test_esc_ime_guard: 链首 IME 守卫 (isComposing || keyCode === 229) 排在退档之前
- test_esc_closes_overlay_first: 遮罩退档 (hideError) 在链里排先于 ctxMenu/drawer 档 + CSS z 序同视觉层叠
- test_esc_closes_drawer: drawer 档判据 open 类 (可见性) 且清 S.sel + closeDrawer 同步, 后于 ctxMenu 档
- test_gsearch_clear_button: 全局搜索清词按钮在位 (内联 SVG / [hidden] 兜底 / syncGclear 单点同步 / 清词还焦点), placeholder 无 (Esc 清空)
- test_slash_focuses_search: "/" 快捷键聚焦搜索框 (slashFocus 命名函数 / 输入态与 IME 不劫 / 挡默认行为), 注册点不混 Esc 关键词
- test_search_matches_file_name_and_relative_path: 全局搜索按 basename / mb 内相对路径 / memory-bank/ 仓库根相对路径都能命中 (2026-11-03 用户复现); 原 title/topic/issue-summary 行为不变 + 大小写/反斜杠归一 + 三处过滤共用 navSearchText 单点 (正文不入索引)
- test_search_excluded_matches_hint_computed: 搜索被排除匹配项提示的计算口径 (task 26-11-06, grilling 拍板): 部分即命中 + 去重总数锚定/按原因分计可跨组重复 + 隐藏独占桶 + 维度按活动视图 (台账三维/卡片墙两维/控制台只显隐藏) + 空词与无排除不提示 (node 回放真实 JS)
- test_search_excluded_hint_ui_wiring: 提示行 UI 接线单点: #ghint 在 .gsearch 内 [hidden] 兜底 + CSS 悬浮省略不设 display + renderGhint 挂满三视图 render + wire 点击委托勾回走 saveFilters+重渲染链 + 文案锚点 (另匹配/另有 N 项隐藏/title 分计口径)
- test_multiselect_renders_in_both_zones: 主表与置顶专区渲染都挂 msel (双区同亮) + CSS tr.msel 与 sel.msel 组合样式在位
- test_ctx_menu_batch_upgrade: 右键批量升级单点 ctxTargets (集合>1 且行∈选区) + openCtx 冻结 links 快照 + 批量文案带 N + 分发走批量链
- test_batch_actions_idempotent: 批量 pin/hide 幂等 (every 动态方向 / 过滤已达态 / 落盘链不绕开) + 批量隐藏剪出选区
- test_multiselect_chrome_and_escapes: 顶栏已选N chip ([hidden] 兜底/点击清空) + Esc 退栈末档清多选 (序在 drawer 后 sel 前) + setView 清空 + Ctrl+A 台账非输入态全选
- test_batch_copy_paths_and_open_links: copyText 双链路降级 + 批量复制每行一个按可见序 + 打开 >5 confirm 走 MB 路由
- test_pin_zone_collapse_toggle: 置顶区标题**整行**即折叠按钮 (原生 button 占满整行 / aria-expanded + aria-controls / 折叠箭头方向 / 图钉实心图标在「置顶 · PINNED」前) 切换主体可见性并持久化 (node 回放真实 JS)
- test_pin_row_click_opens_drawer_via_shared_path: 置顶区条目单击与主表共用同一 openRowDetail 单点 (同 renderDrawer / 同 sel 高亮), 不再单开原文
- test_working_zone_collapse_toggle: 工作专区标题**整行**即折叠按钮 (原生 button 占满整行 / aria-expanded + aria-controls / 折叠箭头) 切换主体可见性并持久化 (mb-nav-working-collapsed), 折叠不重建 innerHTML 保焦点 (node 回放真实 JS)
- test_zone_head_whole_row_click_reaches_toggle: 置顶 / 处理中标题行整行可点 (点内层任意元素经 closest('.pzhead'|'.wzhead') 命中切换并早退, 不动选区抽屉) + 行点击仍走 openRowDetail (node 回放真实点击委托体)
- test_ctx_menu_working_batch: 右键「加入/移出正在处理」data-act=working + 冻结 links 快照 + 批量文案带 N + toggleWorkingBatch 幂等 + saveWorking 落盘 + 移出按钮早退不误开抽屉 (node 回放真实 JS)
- test_ctx_working_add_copies_paths: 右键「加入正在处理」顺带复制仓库路径 —— 仅加入方向复制 (全达态「移出」不复制), 复用 copyPaths 快照全量, 其他动作零副作用 (node 回放真实分发体)
- test_copy_path_toast: 复制仓库路径给非模态 toast 反馈 —— 成功/剪贴板拒绝双态真实文案, 低层 copyText 返 Promise<boolean> 不谎报, 连发清旧 timer + 2s 自动收 (node 回放真实三函数体)
- test_do_pull_three_states_distinct: 拉取成功三态按 kind 切不同短文案 (up-to-date/fast-forward/ahead-only) + 3000ms 复位 + 连点清旧 timer, 失败仍 showError (node 回放真实 doPull)
- test_rel_model_merge_dedup_and_badges: 关联合并 relModel 一件一行 (互认 / 我声明 / 声明我 / 同专题 徽标=fwd∧rev 合互认章), 角色层→形态序→stamp 排序, ext/dead 各态 (计划 26-12-18-2043 D1/D8)
- test_rel_model_same_topic_cap_and_expand: 同专题只留 tier=3 组前 14 条 + 「还有 n 件·展开」, S.relSame 切展开/收起 (D9)
- test_steps_block_track_states_and_escape: stepsBlock 步骤轨 (进度条 1/3 + done/blocked/open 节点 + evidence 60 字截断可展开 + 暂定/暂停徽标 + 流水条数 + 证据转义), 看 plan 绑定档案 / 看 task 自身 双向 (D3/D10)
- test_steps_block_empty_and_legacy_md: 0 步 → 「未定义步骤」不画进度条; .md 旧档无 task-steps 字段不渲染步骤区 (D10/D14)
- test_rel_expand_state_survives_rerender: 展开态落会话态 S (S.relEv / S.relSame), 二次渲染 (模拟轮询重挂) 展开仍在 (D11)
- test_rel_toggle_click_toggles_session_state: 展开开关单点 relToggleClick —— data-actsame 翻 S.relSame / data-evk+data-ev=1 增删 S.relEv / 普通行与 data-ev!=1 一律返 false (评审 F3)
- test_ref_lines_console_merged_states_and_empty: 控制台 refLines / reflineHTML 同口径 (关联 N 段头 + 互认一行 + dead is-dead 无 href + 同专题 14 封顶 + 空态 关联 0/无关联) (评审 F4/F8)
- test_rel_model_sort_form_then_stamp: 排序第二 / 第三键 形态序 (issue→plan→report→task) + 层内 stamp 倒序 (评审 F5)
- test_evidence_truncation_boundary_60_61: evidence 截断边界 60 字不截 / 61 字折…且折叠态藏第 61 字 / 展开露全文 (评审 F6)
- test_rel_rows_repo_and_basename_states: 五行态的 repo (不可点+仓库根角标+title) / basename (可点+归档回退角标) 两分支, 抽屉与控制台同口径 (评审 F7)
- test_steps_one_step_and_same_topic_cap_edge: 1 步档案 0/1 与 1/1; 恰 14 条同专题不出 relmore, 15 条才出「同专题还有 1 件」 (评审 F8)
- test_hold_truncation_expand_and_escape: 超长 hold 折…可展开 (S.relEv 键 link::hold) + 全文 + 收起 + esc 转义 (评审 F9)
"""

from __future__ import annotations

import http.client

import json

import re

import shutil

import subprocess

import sys

import threading

from pathlib import Path

import pytest

if str(Path(__file__).resolve().parent) not in sys.path:
    sys.path.insert(0, str(Path(__file__).resolve().parent))

from kb_nav_support import (  # noqa: E402  (skill/tests 同目录自足副本)
    SHELL,
    _rule,
    _shell_css,
    _shell_fn,
)

# node 探针的捕获口径(坑档 kb.pit show console-encoding-python-utf-8-text-true-locale + kb.pit show ci-only-guard-nt-posix):
# GitHub windows-latest 是 cp1252 而 node 写 UTF-8, text=True 让 locale 猜会把解码异常抛在
# subprocess._readerthread 里(proc.stdout 变 None); errors=strict 遇到混入码页字节的 stderr
# 同样让读线程退出、子进程卡在写管道上直到超时。显式 UTF-8 + replace + 60s(与其余 node 电池同口径)。
NODE_PROBE_TIMEOUT = 60


def test_esc_retreat_chain_single_point() -> None:
    """Esc 管制单点 (计划 §05): 全壳只许**一处** document-level Escape 链 (escRetreat), 且它退
    四档齐 (overlay / ctxMenu / drawer / sel) —— 既有两处 per-input 清词 (gq/cq) 之外, 别在别处
    再写一份 document-level Esc 监听 (两处链即触发序竞乱, 26-10-06 同根: 退栈 order 靠注册序)。"""
    text = SHELL.read_text(encoding="utf-8")
    doc_listeners = re.findall(r'document\.addEventListener\("keydown"[^)]*\)', text)
    esc_doc = [s for s in doc_listeners if "Escape" in s or "escRetreat" in s]
    assert len(esc_doc) == 1, f"document-level Escape 监听不止一处: {esc_doc}"
    assert "escRetreat" in text, "缺退栈链函数 escRetreat (单点链是口径)"
    chain = re.search(r"const escRetreat = \(e\) => \{(.*?)\n  \};", text, re.S)
    assert chain, "escRetreat 链不见了? 结构搬家要同步本守阵"
    body = chain.group(1)
    for tier in ("hideError()", "closeCtx()", "closeDrawer()", 'querySelectorAll("tr.sel")'):
        assert tier in body, f"退栈链缺档: {tier}"
    per_input = re.findall(r'\$\("(?:gq|cq)"\)\.addEventListener\("keydown"', text)
    assert len(per_input) == 2, "gq/cq per-input 清词 pair 必须恰两处 (拍板 P3 keep)"


def test_esc_ime_guard() -> None:
    """IME 组合期不劫 (拍板 P4, nav 搜索框中文输入 real): 链首须 IME 守卫 —— 中文输入组合期
    Esc 属于输入法 (取消候选), 不退浮层 / 清词 (webui lifecycle.js 同款口径)."""
    text = SHELL.read_text(encoding="utf-8")
    chain = re.search(r"const escRetreat = \(e\) => \{(.*?)\n  \};", text, re.S)
    assert chain, "escRetreat 链不见了? 同步本守阵"
    body = chain.group(1)
    assert "e.isComposing" in body and "keyCode === 229" in body, "链缺 IME 守卫 (isComposing || keyCode === 229)"
    guard_at = body.index("isComposing")
    assert guard_at < body.index("hideError()"), "IME 守卫必须排在退档之前 (组合期即不劫, 直接放行)"


def test_esc_closes_overlay_first() -> None:
    """退栈 order = visual z-order (红线照 pitfalls/web-ui): overlay 遮罩 (z-50) 压 ctxMenu (z-40)
    与 drawer (z-30), 遮罩档**必先**收它 —— 否则 Esc 穿过遮罩去关被盖住的看不见层 (26-10-06
    同根实测报障), 且拉取失败全屏锁 (doPull 失败弹 overlay, dismiss 原只 applyData 即 ≤30s 轮)
    不消. 守: 遮罩档在链里且排先于 ctxMenu / drawer 档."""
    text = SHELL.read_text(encoding="utf-8")
    chain = re.search(r"const escRetreat = \(e\) => \{(.*?)\n  \};", text, re.S)
    assert chain, "escRetreat 链不见了? 同步本守阵"
    body = chain.group(1)
    ov_at = body.index('$("overlay")')
    assert 'hideError()' in body, "遮罩退档缺 hideError()"
    assert ov_at < body.index("hideError()") < body.index("closeCtx()"), "遮罩档必须先于 ctxMenu 档"
    assert body.index("hideError()") < body.index("closeDrawer()"), "遮罩档必须先于 drawer 档"
    css = _shell_css()
    z = {}
    for sel in (".overlay", ".ctxmenu", ".drawer"):
        m = re.search(r"z-index:\s*(\d+)", _rule(css, sel))
        assert m, f"{sel} 缺 z-index? 层叠钉死同步本守阵"
        z[sel] = int(m.group(1))
    assert z[".overlay"] > z[".ctxmenu"] > z[".drawer"], (
        f"CSS z 序 (overlay {z['.overlay']} / ctxmenu {z['.ctxmenu']} / drawer {z['.drawer']}) "
        "与退栈档序钉 (遮罩先) 需同视觉层叠 —— 改层叠要同步链"
    )


def test_esc_closes_drawer() -> None:
    """drawer 退档 (缺口实测: 详情抽屉原只 dclose 按钮无 Esc 路径): 链里清 S.sel + closeDrawer
    —— 只收抽屉而不清选择 (或反之) 即下一 renderLedger 会把抽屉又弹 (renderLedger 里 S.sel 即 renderDrawer)."""
    text = SHELL.read_text(encoding="utf-8")
    chain = re.search(r"const escRetreat = \(e\) => \{(.*?)\n  \};", text, re.S)
    assert chain, "escRetreat 链不见了? 同步本守阵"
    body = chain.group(1)
    drawer_branch = re.search(r'if \(drawer\.classList\.contains\("open"\)\) \{([^}]*)\}', body)
    assert drawer_branch, "drawer 退档 (判据 open 类 = 可见性, 不状态位) 不见了"
    branch = drawer_branch.group(1)
    assert "S.sel = null" in branch and "closeDrawer()" in branch, "drawer 档必须清 S.sel 并收抽屉 (两处同步, 否则抽屉又弹)"
    assert body.index("closeCtx()"
                     ) < body.index('drawer.classList.contains("open")'), "drawer 档必须后于 ctxMenu 档 (z-30 < z-40)"


def test_gsearch_clear_button() -> None:
    """全局搜索清词按钮: 有词才显形、点按清词并把焦点还给输入框、内联 SVG 无 emoji (code-style)。
    显隐同步必须走 syncGclear 单点 —— gq 的 input / Esc 清词 / 清词按钮 / boot 回填四处共用,
    各处各写一份即某处漂移出幽灵按钮或按钮失踪。placeholder 不写 "(Esc 清空)" (设计口径:
    Esc 清词不在文档化交互里, 按钮才是明面入口)。"""
    text = SHELL.read_text(encoding="utf-8")
    assert 'id="gclear"' in text, "缺清词按钮 #gclear"
    assert ".gclear[hidden]" in text, ".gclear 缺 [hidden]{display:none} 兜底 (flex display 会盖掉 UA hidden)"
    assert "function syncGclear" in text, "缺显隐同步单点 syncGclear()"
    assert text.count("syncGclear(") >= 5, "gq 四个入口 (input / Esc / 按钮 / boot 回填) 都得过 syncGclear 同步"
    assert "S.q = \"\"" in text and "$(\"gq\").focus()" in text, "清词点击须清 S.q 且焦点还给输入框"
    btn = re.search(r'<button class="gclear"[^>]*>(.*?)</button>', text, re.S)
    assert btn and "<svg" in btn.group(1), "清词按钮须内联 SVG 图形 (禁 emoji / 字符叉)"
    css = _shell_css()
    assert ".gsearch svg" not in css and ".gsearch > svg" in css, (
        "放大镜定位必须钉直接子代 (.gsearch > svg) —— 后代选择器会命中 #gclear 里的 ×, "
        "给它套 absolute 导致 flex 居中失效 (2026-10-31 实测居中漂移)"
    )
    gq = re.search(r'<input id="gq"[^>]*>', text)
    assert gq and "Esc" not in gq.group(0), "gq placeholder 不再写 (Esc 清空) —— 按钮是明面入口 (只涉 gq, cq 不动)"


def test_slash_focuses_search() -> None:
    """"/" 快捷键聚焦全局搜索框: 命名函数 slashFocus + document 级注册恰一处; 输入态不劫
    (closest input/textarea/select —— 在框里打 / 是正常字符), IME 组合期不劫 (keyCode 229 同判),
    加修饰键不劫。命名函数注册是给 Esc 单点守阵让路的口径: 监听调用点里不得出现 Esc 关键词。"""
    text = SHELL.read_text(encoding="utf-8")
    assert "function slashFocus" in text, "缺 slashFocus 处理函数"
    assert 'document.addEventListener("keydown", slashFocus)' in text, "slashFocus 须命名函数注册"
    body = re.search(r"function slashFocus\(e\) \{(.*?)\n  \}", text, re.S)
    assert body, "slashFocus 结构搬家要同步本守阵"
    b = body.group(1)
    assert 'e.key !== "/"' in b, "缺键位判据 /"
    assert "e.isComposing" in b and "keyCode === 229" in b, "缺 IME 组合期守卫 (同 escRetreat 口径)"
    assert 'closest("input, textarea, select")' in b, "输入态不劫 (框内打 / 是正常字符)"
    assert "e.preventDefault()" in b and '$("gq").focus()' in b, "须挡下默认行为并聚焦 #gq"
    listener = re.search(r'document\.addEventListener\("keydown"[^)]*\)', text)
    assert listener, "缺 keydown 注册? 壳被改坏"
    assert "Escape" not in listener.group(0) or "escRetreat" in listener.group(0), (
        "document 级 keydown 首个注册点混入 Esc 关键词 —— Esc 单点守阵 (test_esc_retreat_chain_single_point) 数的就是它"
    )


def test_search_matches_file_name_and_relative_path(tmp_path) -> None:
    """2026-11-03 用户复现: 在 #gq 输入 memory-bank/reports/<file> 无匹配 —— 原匹配串只拼
    title/topic/issue-summary, link 未入索引, 故 basename 与路径都不可搜。本守阵钉三件事:
    1. basename / mb 内相对路径 / 仓库根相对路径 (memory-bank/<link>) 三种形态命中该文件;
    2. 原有 title / topic / issue-summary 命中行为不变 (加路径只是加法); 3. 大小写与反斜杠归一;
    4. 台账 / 卡片墙 / 控制台频道三处过滤共用 navSearchText 单点, 不得各拼一份 haystack。
    索引只含上述四类字段, 正文不入 (体积口径)。JS 单点用 node 回放 (与仓库其余 JS 守阵同口径)。"""
    text = SHELL.read_text(encoding="utf-8")
    idx_body = re.search(r"function navSearchText\(i\) \{([^}]*)\n\}", text, re.S)
    qry_body = re.search(r"function navSearchQuery\(q\) \{([^}]*)\n\}", text, re.S)
    assert idx_body and qry_body, "搜索索引单点 navSearchText / navSearchQuery 不见了? 改版要同步本守阵"
    assert "i.link" in idx_body.group(1) and 'memory-bank/" + link' in idx_body.group(1), (
        "索引必须含 link (basename 随之可搜) 与 memory-bank/<link> 仓库根相对形态"
    )
    assert text.count('i.title + " " + (i.topic') == 1, ("haystack 拼接必须只存在于 navSearchText 单点 (计数应=1), 否则过滤点各自漂移")

    af = re.search(r"function aFiltered\(\) \{(.*?)\n\}", text, re.S)
    cv = re.search(r"function cVisibleItems\(key\) \{(.*?)\n\}", text, re.S)
    ch = re.search(r"function renderChannels\(\) \{(.*?)\n\}", text, re.S)
    assert af and "navSearchText(i)" in af.group(1) and "navSearchQuery(S.q)" in af.group(1), "台账过滤未走搜索单点"
    assert cv and "navSearchText(i)" in cv.group(1) and "navSearchQuery(S.q)" in cv.group(1), "卡片墙过滤未走搜索单点"
    assert ch and "navSearchText(i)" in ch.group(1), "控制台频道过滤未消费同一索引 (路径搜索在该视图仍空白)"

    node = shutil.which("node")
    if not node:
        pytest.skip("node 不在 PATH (与仓库其余 JS 守阵同口径)")
    item = {
        "title": "规则引擎重设计报告",
        "topic": "rule-engine-redesign",
        "issue-summary": "关键词 alpha-beta",
        "link": "reports/26-11-01-0057-report-rule-engine-redesign.html",
    }
    queries = {
        "basename": "26-11-01-0057-report-rule-engine-redesign.html",
        "mb_rel": "reports/26-11-01-0057-report-rule-engine-redesign.html",
        "repo_rel": "memory-bank/reports/26-11-01-0057-report-rule-engine-redesign.html",
        "upper": "MEMORY-BANK/REPORTS/26-11-01-0057-REPORT-RULE-ENGINE-REDESIGN.HTML",
        "backslash": "memory-bank\\reports\\26-11-01-0057-report-rule-engine-redesign.html",
        "title": "规则引擎重设计",
        "topic": "rule-engine-redesign",
        "summary": "alpha-beta",
        "miss": "zzz-no-such-file",
    }
    probe = tmp_path / "search_probe.js"
    probe.write_text(
        "function navSearchText(i) {" + idx_body.group(1) + "\n}\n" + "function navSearchQuery(q) {" +
        qry_body.group(1) + "\n}\n" + "const item = " + json.dumps(item, ensure_ascii=False) + ";\n" + "const qs = " +
        json.dumps(queries, ensure_ascii=False) + ";\n" + "for (const [k, q] of Object.entries(qs)) "
        "console.log(k + '=' + (navSearchText(item).includes(navSearchQuery(q)) ? '1' : '0'));\n",
        encoding="utf-8",
    )
    out = subprocess.run(
        [node, str(probe)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=NODE_PROBE_TIMEOUT
    )
    assert out.returncode == 0, out.stderr
    got = dict(line.split("=", 1) for line in out.stdout.strip().splitlines())
    for key in ("basename", "mb_rel", "repo_rel", "upper", "backslash", "title", "topic", "summary"):
        assert got.get(key) == "1", f"{key} 未命中 ({queries[key]}): {got}"
    assert got.get("miss") == "0", "无关词不应命中"


def test_search_excluded_matches_hint_computed(tmp_path) -> None:
    """搜索被排除匹配项提示的计算口径 (task 26-11-06-memory-bank-kb-nav-search-ghint, grilling
    两轮拍板)。真实痛点: issues/26-09-30-0052-feat-hr-login-counter-attest 状态 Dropped,
    取消勾选后按完整名搜索 0 结果且无任何提示 —— 勾选过滤在搜索之前 AND, 匹配项被静默吞掉。
    钉: 1. 部分 slug (stamp / slug 片段) 与完整名同样命中 (索引本就含 basename, 缺的是可见性);
    2. 总数 = 去重非隐藏被排除匹配数, 括号按原因分计、同件可跨组重复 (Q3b+w1); 3. 隐藏件独占一桶,
    不进原因组与总数 (Q10a: 点组名唤不回隐藏件); 4. 维度按活动视图: 台账三维 / 卡片墙两维 /
    控制台只显隐藏 (Q8a, 频道搜索不做形态/状态过滤); 5. 空词或无排除无隐藏 → null 不提示。
    场景数据按真实 26-09-30-0052 三兄弟 (2 Dropped + 1 Open) 仿造。node 回放真实 JS。"""
    text = SHELL.read_text(encoding="utf-8")
    dims = _shell_fn(text, "ghintExclDims")
    data = _shell_fn(text, "ghintData")
    idx = _shell_fn(text, "navSearchText")
    qry = _shell_fn(text, "navSearchQuery")
    node = shutil.which("node")
    if not node:
        pytest.skip("node 不在 PATH (与仓库其余 JS 守阵同口径)")
    probe = tmp_path / "ghint_probe.js"
    probe.write_text(
        "const FORM_ORD = ['issue','plan','report','task'];\n"
        "const FORM_CN = { issue:'问题', plan:'计划', report:'报告', task:'档案' };\n"
        "const KNOWN_ST = ['Open','In Progress','Done','Dropped','Superseded'];\n"
        "const TYPES = ['bug','perf','docs','test','refactor','feat','chore','question'];\n"
        "const NO_ST = '(无状态)';\n"
        "let statusList = KNOWN_ST.slice();\n"
        "const S = { view:'ledger', q:'', aForms:new Set(FORM_ORD), aStatuses:new Set(KNOWN_ST),\n"
        "  aTypes:new Set(TYPES), cForms:new Set(FORM_ORD), cStatuses:new Set(KNOWN_ST), hidden:[] };\n"
        "const stOf = i => i.status || NO_ST;\n"
        "const isHidden = link => S.hidden.includes(link);\n"
        "let DATA = { items: [] };\n"
        "function navSearchText(i) {" + idx + "\n}\n"
        "function navSearchQuery(q) {" + qry + "\n}\n"
        "function ghintExclDims(i) {" + dims + "\n}\n"
        "function ghintData() {" + data + "\n}\n"
        "DATA.items = [\n"
        "  { title:'HR 计数 looks_like_login 补计数文本佐证', topic:'backend-partial-hr-verify',\n"
        "    'issue-summary':'s1', link:'issues/26-09-30-0052-feat-hr-login-counter-attest.html',\n"
        "    form:'issue', status:'Dropped', 'issue-type':'feat' },\n"
        "  { title:'HR 计数 上限徽章总数轴互证', topic:'backend-partial-hr-verify',\n"
        "    'issue-summary':'s2', link:'issues/26-09-30-0052-feat-hr-badge-total-crosscheck.html',\n"
        "    form:'issue', status:'Dropped', 'issue-type':'perf' },\n"
        "  { title:'HR 计数 末页追翻省略', topic:'backend-partial-hr-verify',\n"
        "    'issue-summary':'s3', link:'issues/26-09-30-0052-perf-hr-lastpage-fetch-skip.html',\n"
        "    form:'issue', status:'Open', 'issue-type':'perf' },\n"
        "  { title:'Z 与搜索词无关的隐藏件', topic:'zzz-unrelated',\n"
        "    'issue-summary':'s4', link:'tasks/26-10-01-0000-unrelated.md',\n"
        "    form:'task', status:'Open' },\n"
        "];\n"
        "/* 常驻隐藏件: 不匹配任何场景搜索词 —— isHidden 判定若被挪到搜索过滤之前 (退化成全量\n"
        "   隐藏数), 各场景 h 会虚增, 本探针即红 (拍板 Q10b: 隐藏计数=搜索相关非全量) */\n"
        "S.hidden = ['tasks/26-10-01-0000-unrelated.md'];\n"
        "const liveOf = () => false; /* 开关边界场景用: 全部专题视为非活跃 */\n"
        "const run = tag => {\n"
        "  const d = ghintData();\n"
        "  console.log(tag + '=' + JSON.stringify(d ? { t:d.total, h:d.hidden,\n"
        "    g:d.groups.map(x => x.dim + ':' + x.val + ':' + x.n) } : null));\n"
        "};\n"
        "S.view = 'ledger';\n"
        "S.aStatuses = new Set(['Open','In Progress','Done','Superseded']);\n"
        "S.q = '26-09-30-0052-feat-hr-login-counter-attest'; run('full_dropped');\n"
        "S.q = '26-09-30-0052'; run('partial_stamp');\n"
        "S.q = 'feat-hr-login-counter'; run('partial_slug');\n"
        "S.hidden = ['issues/26-09-30-0052-feat-hr-login-counter-attest.html', 'tasks/26-10-01-0000-unrelated.md'];\n"
        "S.q = '26-09-30-0052'; run('hidden_exclusive');\n"
        "S.aForms = new Set(['plan','report','task']);\n"
        "run('overlap');\n"
        "S.view = 'cards';\n"
        "S.cStatuses = new Set(['Open','In Progress','Done','Superseded']); S.cForms = new Set(FORM_ORD);\n"
        "S.q = '26-09-30-0052'; run('cards_dims');\n"
        "S.view = 'console';\n"
        "run('console_hidden_only');\n"
        "S.hidden = [];\n"
        "run('console_no_excl_no_hid');\n"
        "S.q = ''; run('empty_q');\n"
        "S.view = 'ledger';\n"
        "S.aStatuses = new Set(KNOWN_ST); S.aForms = new Set(FORM_ORD);\n"
        "S.aTypes = new Set(TYPES.filter(t => t !== 'feat'));\n"
        "S.q = 'feat-hr-login-counter'; run('type_dim');\n"
        "/* 开关边界 (拍板 Q6-3): live/chain/cLive 造成的排除不进提示 —— ghintData 不消费开关;\n"
        "   若有人给 ghintExclDims 加 live 维, 本场景 (唯一匹配件仅被活跃性挡住) 会给出 total=1 而红 */\n"
        "S.aStatuses = new Set(KNOWN_ST); S.aForms = new Set(FORM_ORD); S.aTypes = new Set(TYPES);\n"
        "S.aLive = true;\n"
        "S.q = 'perf-hr-lastpage-fetch-skip'; run('switch_live_excluded');\n",
        encoding="utf-8",
    )
    out = subprocess.run(
        [node, str(probe)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=NODE_PROBE_TIMEOUT
    )
    assert out.returncode == 0, out.stderr
    got = dict(line.split("=", 1) for line in out.stdout.strip().splitlines())
    expected = {
        "full_dropped": {
            "t": 1,
            "h": 0,
            "g": ["status:Dropped:1"]
        },
        "partial_stamp": {
            "t": 2,
            "h": 0,
            "g": ["status:Dropped:2"]
        },
        "partial_slug": {
            "t": 1,
            "h": 0,
            "g": ["status:Dropped:1"]
        },
        "hidden_exclusive": {
            "t": 1,
            "h": 1,
            "g": ["status:Dropped:1"]
        },
        "overlap": {
            "t": 2,
            "h": 1,
            "g": ["form:issue:2", "status:Dropped:1"]
        },
        "cards_dims": {
            "t": 1,
            "h": 1,
            "g": ["status:Dropped:1"]
        },
        "console_hidden_only": {
            "t": 0,
            "h": 1,
            "g": []
        },
        "console_no_excl_no_hid": None,
        "empty_q": None,
        "type_dim": {
            "t": 1,
            "h": 0,
            "g": ["type:feat:1"]
        },
        "switch_live_excluded": None,
    }
    for tag, want in expected.items():
        assert got.get(tag) == json.dumps(want, ensure_ascii=False,
                                          separators=(",", ":")), (f"{tag} 口径漂移: 期望 {want}, 实得 {got.get(tag)}")


def test_search_excluded_hint_ui_wiring() -> None:
    """提示行的 UI 接线单点 (task 26-11-06-memory-bank-kb-nav-search-ghint):
    1. #ghint 落在 .gsearch 内、视图切换器之前 (搜索框正下方, 不进视图容器), [hidden] 兜底,
      CSS 悬浮 (absolute) + 单行省略 (ellipsis), 且 .ghint 不得设 display (会盖掉 [hidden]
      的 UA 兜底, 同 #gclear 口径); 2. renderGhint 挂满三个视图 render 末尾 —— 过滤切换不经
      renderCurrent (buildFilterRows onToggle 直呼视图 render), 少挂一处 = 该视图切换过滤后
      提示不刷新; 3. wire() 点击委托 = 勾上对应值并走各视图 saveFilters+重渲染既有链 (拍板
      Q4a), 五个勾选集都要接; 4. 计算口径结构: 搜索空即 null、隐藏独占 (isHidden 判定先于维度
      归组)、维度按活动视图; 5. 文案锚点 (拍板 Q9 w1): 总数锚定 + 按原因分计 + 「N项隐藏」+
      title 注明分计口径。"""
    text = SHELL.read_text(encoding="utf-8")
    css = _shell_css()
    at_gsearch = text.index('<div class="gsearch">')
    at_ghint = text.index('<div class="ghint" id="ghint" hidden></div>')
    at_seg = text.index('<div class="seg"')
    assert at_gsearch < at_ghint < at_seg, "#ghint 必须在搜索框内、视图切换器之前 (搜索框正下方)"
    rule = _rule(css, ".ghint")
    assert "position: absolute" in rule and "text-overflow: ellipsis" in rule, "提示行要悬浮于搜索框下方 + 单行省略"
    assert "display" not in rule, ".ghint 不得设 display (盖掉 [hidden] UA 兜底, 同 #gclear 口径)"
    gtag = _rule(css, ".ghint .gtag")
    assert "cursor: pointer" in gtag, "组名可点 (拍板 Q4a)"
    for fn in ("renderLedger", "renderConsole", "renderCards"):
        assert "renderGhint()" in _shell_fn(text, fn), f"{fn} 末尾缺 renderGhint 挂载 (该视图过滤切换后提示不刷新)"
    wire = _shell_fn(text, "wire")
    assert '$("ghint").addEventListener("click"' in wire, "缺提示行点击委托"
    # 断言只看 ghint 委托片 (从注册点起、到本块闭合止): 基线 wire() 其余处理器本就含
    # saveFilters()/renderLedger()/renderCards(), 整函数断言恒真 (review R2-1)
    at_hint = wire.index('$("ghint").addEventListener("click"')
    ghint_wire = wire[at_hint:wire.index("\n  });", at_hint)]
    assert 'closest(".gtag")' in ghint_wire and "dataset.gdim" in ghint_wire and "dataset.gval" in ghint_wire, (
        "委托按组维值分发"
    )
    assert 'S.view === "ledger"' in ghint_wire and 'S.view === "cards"' in ghint_wire, ("视图分支名钉死 (写错分支 = 勾回无声失效)")
    for add in (
        "S.aStatuses.add(val)", "S.aForms.add(val)", "S.aTypes.add(val)", "S.cStatuses.add(val)", "S.cForms.add(val)"
    ):
        assert add in ghint_wire, f"缺 {add} (dim→集合映射钉死, 勾回必须落到对应视图的勾选集)"
    assert "saveFilters()" in ghint_wire and "renderLedger()" in ghint_wire and "renderCards()" in ghint_wire, (
        "勾回走既有 toggle 链 (落盘+重渲染)"
    )
    data = _shell_fn(text, "ghintData")
    assert "if (!S.q) return null" in data, "搜索为空永不提示 (拍板 Q6-2)"
    assert data.index("isHidden(i.link)") < data.index("ghintExclDims(i)"), "隐藏独占桶: isHidden 判定须先于维度归组 (拍板 Q10a)"
    dims = _shell_fn(text, "ghintExclDims")
    assert 'S.view === "ledger"' in dims and 'S.view === "cards"' in dims and "return []" in dims, (
        "维度按活动视图: 台账三维 / 卡片墙两维 / 控制台只显隐藏 (拍板 Q8a)"
    )
    assert "另匹配 <b>" in text and "</b> 项 (" in text, "文案锚点: 另匹配 N 项 (…)"
    assert "项隐藏</span>" in text, "文案锚点: 另有 N 项隐藏 (独占桶)"
    assert "按排除原因分计, 同件可跨组重复" in text, "行 title 须注明分计口径 (拍板 Q3b 措辞)"


def test_multiselect_renders_in_both_zones() -> None:
    """多选渲染 (拍板 D13 双区同亮): 状态在 S.multi, 渲染时按 link 重挂 msel —— 主表与置顶专区
    两处都要挂, 只挂一处 = 置顶件选中后在另一处看不见。CSS 侧 msel 与 sel 两态选择器都要在,
    且 msel 左条走**专用靛蓝族** --msel-bar (2026-10-31 验收反馈: 首版 cyan 降透明度与单击预览
    tr.sel 只差明度, 实测混淆 —— 照 auto-qb views.css R10-07 同款坑, 色相分家)。"""
    text = SHELL.read_text(encoding="utf-8")
    ledger = re.search(r"function renderLedger\(\) \{(.*?)\n\}", text, re.S)
    assert ledger and "multiSet()" in ledger.group(1) and "msel" in ledger.group(1), "主表渲染缺 msel 挂类"
    zone = re.search(r"function renderPinZone\(\) \{(.*?)\n\}", text, re.S)
    assert zone and "msel" in zone.group(1), "置顶专区渲染缺 msel 挂类 (双区同亮)"
    css = _shell_css()
    assert "#v-ledger tbody tr.msel" in css, "缺多选行高亮样式 tr.msel"
    assert "#v-ledger tbody tr.sel.msel" in css, "缺 sel+msel 并存组合样式 (拍板 D3: 单击开抽屉不清多选, 两态会同框)"
    msel_rule = re.search(r"#v-ledger tbody tr\.msel \{[^}]*\}", css)
    assert msel_rule and "var(--msel-bar)" in msel_rule.group(0), "msel 左条未走专用靛蓝族 (色相分家)"
    assert "rgba(86,200,215" not in msel_rule.group(0), "msel 回用 cyan 族 = 与单击预览只差明度 (验收反馈的混淆根因)"


def test_ctx_menu_batch_upgrade() -> None:
    """右键菜单批量升级 (拍板 D4/D12, auto-qb menu.js CTX-03 口径): 目标解析单点 ctxTargets
    (行 ∈ 选区且集合 > 1 → 整集合快照, 否则单条); openCtx 冻结 links 快照 (dataset.links),
    批量态四项文案带灰色 N (class="n"), 菜单点击按快照走批量分发链。"""
    text = SHELL.read_text(encoding="utf-8")
    assert "function ctxTargets(link)" in text, "缺右键目标解析单点 ctxTargets"
    tgt = re.search(r"function ctxTargets\(link\) \{(.*?)\n\}", text, re.S)
    assert tgt and "S.multi.length > 1" in tgt.group(1) and "S.multi.includes(link)" in tgt.group(1), (
        "ctxTargets 判据必须是「集合 > 1 且行 ∈ 选区」(集合恰等于该行自身仍是单目标菜单)"
    )
    ctx = re.search(r"function openCtx\(.*?\{(.*?)\n\}", text, re.S)
    assert ctx, "openCtx 不见了"
    c = ctx.group(1)
    assert "ctxTargets(link)" in c, "openCtx 必须经 ctxTargets 解析目标 (口径单点)"
    assert 'm.dataset.links = JSON.stringify(links);' in c, "菜单须冻结 links 快照 (存活期选区漂移不影响本次动作)"
    assert 'links.length > 1 ?' in c and 'class="n"' in c, "批量态文案缺灰色 N 后缀 (拍板 D12)"
    for act in ('data-act="pin"', 'data-act="hide"', 'data-act="open"', 'data-act="copy"'):
        assert act in c, f"批量升级后缺菜单项 {act}"
    menu = re.search(r'\$\("ctxMenu"\)\.addEventListener\("click", e => \{(.*?)\n  \}\);', text, re.S)
    assert menu, "菜单点击分发不见了"
    d = menu.group(1)
    for call in ("togglePinBatch(links)", "toggleHideBatch(links)", "openLinks(links)", "copyPaths(links)"):
        assert call in d, f"菜单分发缺批量动作 {call}"
    assert "JSON.parse" in d, "分发须消费冻结快照 (dataset.links), 不得回读实时选区"


def test_batch_actions_idempotent() -> None:
    """批量 pin/hide 幂等 (拍板 D6 / 黄金法则 1): 动态单项文案来自 every(isPinned/isHidden),
    动作对已达态成员零副作用; 批量隐藏后须把隐掉的 link 剪出选区 (隐藏件从所有内容视图退场,
     留在选区里 = 下一次批量菜单悄悄含不可见行); 落盘链 savePins/saveHidden 不得绕开。"""
    text = SHELL.read_text(encoding="utf-8")
    pin = re.search(r"function togglePinBatch\(links\) \{(.*?)\n\}", text, re.S)
    assert pin, "缺 togglePinBatch"
    p = pin.group(1)
    assert "links.every(isPinned)" in p, "批量 pin 缺动态方向判据 (全已置顶 -> 批量取消)"
    assert "savePins()" in p, "批量 pin 绕开了 savePins 落盘链"
    assert "isPinned(l)" in p, "批量 pin 须过滤已达态成员 (幂等)"
    hide = re.search(r"function toggleHideBatch\(links\) \{(.*?)\n\}", text, re.S)
    assert hide, "缺 toggleHideBatch"
    h = hide.group(1)
    assert "links.every(isHidden)" in h, "批量 hide 缺动态方向判据"
    assert "saveHidden()" in h, "批量 hide 绕开了 saveHidden 落盘链"
    assert "S.multi = S.multi.filter" in h, "批量隐藏后未把隐藏件剪出选区 (拍板 D5 边界情形)"


def test_multiselect_chrome_and_escapes() -> None:
    """多选辅助件 (拍板 D5/D9/D10/D11): 顶栏「已选 N」chip ([hidden] 兜底必写, 点击清空);
    Esc 退栈链末档清多选 (排在 drawer 之后、遗留 tr.sel 之前); 切视图清空 (setView);
    Ctrl+A = 台账视图 + 非输入态全选主表可见行 (preventDefault + IME 守卫, 监听不混 Esc 关键词)。"""
    text = SHELL.read_text(encoding="utf-8")
    assert 'id="mselChip"' in text, "缺顶栏多选计数 chip"
    css = _shell_css()
    assert ".mselchip[hidden] { display: none; }" in css, "chip 缺 [hidden] 兜底 (display 会盖掉 UA hidden)"
    assert "function syncMultiChip" in text, "缺 chip 单点同步函数"
    assert '$("mselChip").addEventListener("click", clearMulti)' in text, "chip 点击未接清空"
    assert "function clearMulti" in text, "缺清空多选单点"

    chain = re.search(r"const escRetreat = \(e\) => \{(.*?)\n  \};", text, re.S)
    assert chain and "clearMulti()" in chain.group(1), "Esc 退栈链缺多选档 (拍板 D9)"
    b = chain.group(1)
    assert b.index('drawer.classList.contains("open")') < b.index("clearMulti()"
                                                                 ) < b.index('querySelectorAll("tr.sel")'), (
                                                                     "多选档必须排在 drawer 之后、遗留 tr.sel 之前 (退栈序 = 视觉 z 序)"
                                                                 )
    setview = re.search(r"function setView\(v\) \{(.*?)\n\}", text, re.S)
    assert setview and "S.multi = []" in setview.group(1), "切视图未清空多选 (拍板 D5: 别处残留看不见的选区)"

    assert "function selectAllVisible" in text, "缺 Ctrl+A 全选处理"
    sel = re.search(r"function selectAllVisible\(e\) \{(.*?)\n  \}", text, re.S)
    s = sel.group(1)
    assert 'e.key !== "a"' in s, "缺键位判据 a/A"
    assert 'closest("input, textarea, select")' in s, "输入态不劫 (框内 Ctrl+A 是全选文本)"
    assert 'S.view !== "ledger"' in s, "须限台账视图 (控制台/卡片墙留浏览器默认)"
    assert "e.preventDefault()" in s and "S.multi = aFiltered().map(i => i.link);" in s, ("全选须挡默认行为且以主表可见行为准 (拍板 D11)")
    assert "e.isComposing" in s and "keyCode === 229" in s, "缺 IME 组合期守卫 (同 escRetreat 口径)"
    assert 'document.addEventListener("keydown", selectAllVisible)' in text, "selectAllVisible 须命名函数注册"


def test_batch_copy_paths_and_open_links() -> None:
    """批量复制与打开 (拍板 D7/D8/D14): 复制走双链路降级低层 copyText (clipboard 优先,
    execCommand 兜底); 批量每行一个 memory-bank/<link>, 顺序 = 主表可见序 + 不可见选中行
    按全量序追加; 打开 >5 先 confirm, 取消则不动; 被弹窗拦截 (open 返回 null) 走 showError
    提醒引导允许弹窗 —— 2026-10-31 验收反馈: 静默失效用户无从知晓。"""
    text = SHELL.read_text(encoding="utf-8")
    assert "function copyText(" in text and "navigator.clipboard" in text and "execCommand" in text, (
        "缺剪贴板双链路低层 copyText"
    )
    cp = re.search(r"function copyPaths\(links\) \{(.*?)\n\}", text, re.S)
    assert cp, "缺 copyPaths"
    c = cp.group(1)
    assert 'links.length === 1' in c and '"memory-bank/" + links[0]' in c, "单条须直出 memory-bank/<link>"
    assert "aFiltered()" in c, "批量复制顺序必须以主表可见序为基准 (拍板 D8)"
    assert '.join("\\n")' in c, "批量复制须每行一个 (join 换行)"
    ol = re.search(r"function openLinks\(links\) \{(.*?)\n\}", text, re.S)
    assert ol, "缺 openLinks"
    o = ol.group(1)
    assert "links.length > 5" in o and "confirm(" in o, "批量打开 >5 缺二次确认 (拍板 D7/D14)"
    assert "window.open(MB + l" in o, "打开须走 MB 前缀路由 (file:// 与 http 双模式)"
    assert "if (!window.open(" in o and "blocked" in o, "缺弹窗拦截检测 (open 返回 null 须记账)"
    assert "showError(" in o and "Esc" in o, "拦截须走 showError 提醒引导允许弹窗 (静默失效 = 2026-10-31 验收反馈)"


# --------------------------------------------------------------------------- 置顶区交互 (折叠 / 单击)


def test_pin_zone_collapse_toggle(tmp_path) -> None:
    """2026-11-03 用户要求 + 2027-01-02 改: 置顶区标题**整行**即折叠按钮 (原生 <button> 占满整行,
    不再只认小箭头; 箭头/图钉/标题/计数/右侧提示点哪都切换) —— 收起后标题行与展开入口仍可见
    (箭头方向随 .collapsed 旋转), 且折叠只动置顶区**主体**, 不重渲染整表 (重建 innerHTML 会把
    键盘焦点从按钮丢回 body)。状态按仓库既有做法落 localStorage (同 PINS_KEY 口径, try/catch
    兜底; boot 唯一装载点, derive 不碰 —— 否则 30s 轮询会把用户收起的区又展开)。
    按钮为原生 <button>: 可聚焦, 回车 / 空格原生触发 click, 无障碍态走 aria-expanded + aria-controls。
    JS 用 node 回放真实函数体 (applyPinCollapse / togglePinCollapsed / savePinCollapsed)。"""
    text = SHELL.read_text(encoding="utf-8")
    assert 'const PIN_COLLAPSE_KEY = "mb-nav-pin-collapsed"' in text, "缺折叠态存储键常量"
    assert "pinCollapsed: false" in text, "S 缺 pinCollapsed 会话 / 持久状态字段"
    assert "function loadPinCollapsed" in text and "function savePinCollapsed" in text, "缺折叠态存 / 读函数"
    assert "function applyPinCollapse" in text and "function togglePinCollapsed" in text, "缺折叠应用 / 切换单点"

    btn = re.search(r'<button class="pzhead" id="pzToggle".*?>', text, re.S)
    assert btn, "置顶区标题行整行必须是折叠按钮 #pzToggle (.pzhead)"
    markup = btn.group(0)
    assert 'type="button"' in markup, "折叠控件必须是原生 button (可聚焦, 回车 / 空格可触发)"
    assert 'aria-expanded="' in markup and 'aria-controls="pzBody"' in markup, "缺无障碍展开态 / 受控区属性"
    assert "aria-label=" in markup, "整行按钮缺无障碍名称"
    css = _shell_css()
    assert ".pinzone.collapsed .pzhead .pzchev svg" in css, "收起态缺箭头方向变化 (状态须可见)"
    assert ".pzhead:focus-visible" in css, "整行按钮缺键盘焦点可见样式"
    assert re.search(r"\.pzhead\s*\{[^}]*cursor:\s*pointer", css, re.S), "整行按钮缺手型光标 (可点提示)"
    assert re.search(r"\.pzhead:hover\s*\{", css), "整行按钮缺悬停反馈"
    pzmark_rule = re.search(r"\.pzhead \.pzmark svg \{[^}]*\}", css, re.S)
    assert pzmark_rule and "fill: currentColor" in pzmark_rule.group(0), "置顶标题图钉缺实心样式 (对齐闪电)"

    zone = re.search(r"function renderPinZone\(\) \{(.*?)\n\}", text, re.S)
    assert zone and "applyPinCollapse()" in zone.group(1), "渲染末尾必须应用折叠态 (轮询重画后仍收起)"
    assert 'id="pzBody"' in zone.group(1), "置顶区主体缺受控容器 #pzBody (aria-controls 目标)"
    head = re.search(r'<button class="pzhead" id="pzToggle".*?</button>', zone.group(1), re.S)
    assert head, "标题行按钮必须包住整行内容 (箭头 / 图钉 / 标题 / 计数 / 右侧提示)"
    h = head.group(0)
    assert h.count("<button") == 1, "标题行内不得嵌套第二个 button (整行即唯一开关)"
    for part in ('<span class="pzchev">', "CHEV_SVG", '<span class="pzmark"', "PIN_SVG", "置顶 · PINNED <b>(", '<span class="pzhint">'):
        assert part in h, f"标题行按钮内缺 {part} (整行可点 + 置顶图标对齐)"
    assert h.index("PIN_SVG") < h.index("置顶 · PINNED"), "图钉图标须在「置顶 · PINNED」之前 (对齐处理中闪电)"
    click = re.search(r'\$\("pinZone"\)\.addEventListener\("click", e => \{(.*?)\n  \}\);', text, re.S)
    assert click and "togglePinCollapsed()" in click.group(1), "折叠切换未接切换单点"
    assert 'closest(".pzhead")' in click.group(1), "标题行整行点击未接切换 (委托仍只认旧小箭头)"

    boot = re.search(r"function boot\(\) \{(.*?)\n\}", text, re.S)
    assert boot and boot.group(1).count("S.pinCollapsed = loadPinCollapsed()") == 1, (
        "折叠态装载点必须全壳唯一 (只在 boot 装载一次, 否则刷新即丢)"
    )
    derive = re.search(r"function derive\(\) \{(.*?)\n\}", text, re.S)
    assert derive and "pinCollapsed" not in derive.group(1), "derive() 碰折叠态 = 30s 轮询把收起洗掉"

    node = shutil.which("node")
    if not node:
        pytest.skip("node 不在 PATH (与仓库其余 JS 守阵同口径)")
    apply_body = re.search(r"function applyPinCollapse\(\) \{(.*?)\n\}", text, re.S)
    toggle_body = re.search(r"function togglePinCollapsed\(\) \{(.*?)\n\}", text, re.S)
    save_src = next((ln for ln in text.splitlines() if ln.startswith("function savePinCollapsed()")), None)
    assert apply_body and toggle_body and save_src, "折叠函数结构搬家要同步本守阵"
    key = re.search(r'const PIN_COLLAPSE_KEY = "(.*?)";', text).group(1)
    probe = tmp_path / "pin_collapse_probe.js"
    probe.write_text(
        "const PIN_COLLAPSE_KEY = " + json.dumps(key) + ";\n"
        "const store = {};\n"
        "const localStorage = { getItem: k => (k in store ? store[k] : null), setItem: (k, v) => { store[k] = String(v); } };\n"
        "const S = { pinCollapsed: false };\n"
        "const cls = new Set();\n"
        "const zone = { hidden: false, classList: { toggle: (n, on) => { if (on) cls.add(n); else cls.delete(n); }, "
        "contains: n => cls.has(n) } };\n"
        "const btn = { attrs: {}, setAttribute(k, v) { this.attrs[k] = String(v); } };\n"
        "const bodyEl = { hidden: false };\n"
        "const els = { pinZone: zone, pzToggle: btn, pzBody: bodyEl };\n"
        "function $(id) { return els[id]; }\n"
        "function applyPinCollapse() {" + apply_body.group(1) + "\n}\n" + save_src + "\n"
        "function togglePinCollapsed() {" + toggle_body.group(1) + "\n}\n"
        "const snap = () => [zone.classList.contains('collapsed'), btn.attrs['aria-expanded'], bodyEl.hidden, "
        "String(store[PIN_COLLAPSE_KEY])].join(',');\n"
        "applyPinCollapse();\n"
        "console.log('init=' + snap());\n"
        "togglePinCollapsed();\n"
        "console.log('after1=' + snap());\n"
        "togglePinCollapsed();\n"
        "console.log('after2=' + snap());\n",
        encoding="utf-8",
    )
    out = subprocess.run(
        [node, str(probe)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=NODE_PROBE_TIMEOUT
    )
    assert out.returncode == 0, out.stderr
    got = dict(line.split("=", 1) for line in out.stdout.strip().splitlines())
    assert got.get("init") == "false,true,false,undefined", f"初始应为展开态: {got}"
    assert got.get("after1") == "true,false,true,1", f"首次点击应收起且落盘: {got}"
    assert got.get("after2") == "false,true,false,0", f"再次点击应展开且落盘: {got}"


def test_pin_row_click_opens_drawer_via_shared_path(tmp_path) -> None:
    """2026-11-03 用户要求: 置顶区条目单击与主区对齐 —— 打开右侧抽屉, 且**复用**同一套详情渲染 /
    打开逻辑 (openRowDetail -> renderDrawer), 不再各写一份。node 回放真实 openRowDetail 函数体,
    断言同一 link 在双区都挂 sel, 且抽屉渲染函数被同一个入参调用。"""
    text = SHELL.read_text(encoding="utf-8")
    shared = re.search(r"function openRowDetail\(link\) \{(.*?)\n\}", text, re.S)
    assert shared, "缺明细打开单点 openRowDetail (主表与置顶区必须共用)"
    body = shared.group(1)
    assert "S.sel = link" in body and "renderDrawer(link)" in body, "单点必须改 S.sel 并调 renderDrawer"
    assert body.count("renderDrawer(") == 1, "抽屉渲染只许调用一次 (不另写第二套打开逻辑)"

    main = re.search(r'\$\("aRows"\)\.addEventListener\("click", e => \{(.*?)\n  \}\);', text, re.S)
    zone = re.search(r'\$\("pinZone"\)\.addEventListener\("click", e => \{(.*?)\n  \}\);', text, re.S)
    assert main and "openRowDetail(tr.dataset.link)" in main.group(1), "主表单击未走共用单点"
    assert zone and "openRowDetail(row.dataset.link)" in zone.group(1), "置顶区单击未走共用单点"
    assert "window.open(MB + row.dataset.link" not in zone.group(1), "置顶区仍残留旧的「单击直开原文」路径"

    node = shutil.which("node")
    if not node:
        pytest.skip("node 不在 PATH (与仓库其余 JS 守阵同口径)")
    probe = tmp_path / "pin_row_probe.js"
    probe.write_text(
        "const mkRow = link => { const s = new Set(); return { dataset: { link }, classList: { "
        "add: n => s.add(n), remove: n => s.delete(n), contains: n => s.has(n) } }; };\n"
        "const rows = ['a.md', 'b.md'].map(mkRow);\n"
        "rows[0].classList.add('sel');\n"
        "const document = { querySelectorAll: sel => sel.includes('tr.sel') "
        "? rows.filter(r => r.classList.contains('sel')) : rows.slice() };\n"
        "const drawer = [];\n"
        "function renderDrawer(link) { drawer.push(link); }\n"
        "const S = { sel: null };\n"
        "function openRowDetail(link) {" + body + "\n}\n"
        "openRowDetail('b.md');\n"
        "console.log('sel=' + S.sel);\n"
        "console.log('drawer=' + drawer.join(','));\n"
        "console.log('a=' + rows[0].classList.contains('sel'));\n"
        "console.log('b=' + rows[1].classList.contains('sel'));\n",
        encoding="utf-8",
    )
    out = subprocess.run(
        [node, str(probe)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=NODE_PROBE_TIMEOUT
    )
    assert out.returncode == 0, out.stderr
    got = dict(line.split("=", 1) for line in out.stdout.strip().splitlines())
    assert got.get("sel") == "b.md", f"S.sel 未指向被点条目: {got}"
    assert got.get("drawer") == "b.md", f"抽屉未走 renderDrawer 同一条路径: {got}"
    assert got.get("a") == "false" and got.get("b") == "true", f"双区 sel 高亮未同步: {got}"


# --------------------------------------------------------------------------- 正在处理区交互 (折叠 / 右键批量)
# 计划 memory-bank/plans/26-11-22-1742 S2/D7/D8; 交互口径照置顶区 + 批量口径照 pin/hide。
# 骨架 / 装载 / 终态剪除的结构守阵在 test_kb_nav_shell.py。


def test_working_zone_collapse_toggle(tmp_path) -> None:
    """工作专区折叠 (计划 D8, 2027-01-02 改): 照置顶区 applyPinCollapse 模式另写 applyWorkCollapse
    —— 只切 collapsed 类 / aria-expanded / [hidden], **不整表重渲染** (重建 innerHTML 会把键盘焦点
    从按钮丢回 body)。标题**整行**即折叠按钮 (原生 <button> 占满整行, 箭头/闪电/标题/计数/提示点哪
    都切换)。状态落 WORKING_COLLAPSE_KEY, boot 唯一装载点, derive 不碰 (否则 30s 轮询把收起
    的区又展开)。按钮为原生 <button> + aria-controls=wzBody, 回车/空格原生触发。node 回放真实
    函数体 (applyWorkCollapse / toggleWorkingCollapsed / saveWorkingCollapsed)。"""
    text = SHELL.read_text(encoding="utf-8")
    assert 'const WORKING_COLLAPSE_KEY = "mb-nav-working-collapsed"' in text, "缺工作折叠态存储键常量"
    assert "workingCollapsed: false" in text, "S 缺 workingCollapsed 状态字段"
    assert "function loadWorkingCollapsed" in text and "function saveWorkingCollapsed" in text, "缺折叠态存/读函数"
    assert "function applyWorkCollapse" in text and "function toggleWorkingCollapsed" in text, "缺折叠应用/切换单点"

    btn = re.search(r'<button class="wzhead" id="wzToggle".*?>', text, re.S)
    assert btn, "工作专区标题行整行必须是折叠按钮 #wzToggle (.wzhead)"
    markup = btn.group(0)
    assert 'type="button"' in markup, "折叠控件必须是原生 button (可聚焦, 回车/空格可触发)"
    assert 'aria-expanded="' in markup and 'aria-controls="wzBody"' in markup, "缺无障碍展开态/受控区属性"
    assert "aria-label=" in markup, "整行按钮缺无障碍名称"
    css = _shell_css()
    assert ".workzone.collapsed .wzhead .wzchev svg" in css, "收起态缺箭头方向变化 (状态须可见)"
    assert ".wzhead:focus-visible" in css, "整行按钮缺键盘焦点可见样式"
    assert re.search(r"\.wzhead\s*\{[^}]*cursor:\s*pointer", css, re.S), "整行按钮缺手型光标 (可点提示)"
    assert re.search(r"\.wzhead:hover\s*\{", css), "整行按钮缺悬停反馈"

    zone = re.search(r"function renderWorkingZone\(\) \{(.*?)\n\}", text, re.S)
    assert zone and "applyWorkCollapse()" in zone.group(1), "渲染末尾必须应用折叠态 (轮询重画后仍收起)"
    assert 'id="wzBody"' in zone.group(1), "工作专区主体缺受控容器 #wzBody (aria-controls 目标)"
    head = re.search(r'<button class="wzhead" id="wzToggle".*?</button>', zone.group(1), re.S)
    assert head, "标题行按钮必须包住整行内容 (箭头 / 闪电 / 标题 / 计数 / 右侧提示)"
    h = head.group(0)
    assert h.count("<button") == 1, "标题行内不得嵌套第二个 button (整行即唯一开关)"
    for part in ('<span class="wzchev">', "CHEV_SVG", '<span class="wzmark"', "WORKING_SVG", "处理中 · WORKING <b>(", '<span class="wzhint">'):
        assert part in h, f"标题行按钮内缺 {part} (整行可点 + 闪电图标在位)"
    assert h.index("WORKING_SVG") < h.index("处理中 · WORKING"), "闪电图标须在「处理中 · WORKING」之前"
    click = re.search(r'\$\("workZone"\)\.addEventListener\("click", e => \{(.*?)\n  \}\);', text, re.S)
    assert click and "toggleWorkingCollapsed()" in click.group(1), "折叠切换未接切换单点"
    assert 'closest(".wzhead")' in click.group(1), "标题行整行点击未接切换 (委托仍只认旧小箭头)"

    boot = re.search(r"function boot\(\) \{(.*?)\n\}", text, re.S)
    assert boot and boot.group(1).count("S.workingCollapsed = loadWorkingCollapsed()") == 1, (
        "折叠态装载点必须全壳唯一 (只在 boot 装载一次)"
    )
    derive = re.search(r"function derive\(\) \{(.*?)\n\}", text, re.S)
    assert derive and "workingCollapsed" not in derive.group(1), "derive() 碰折叠态 = 30s 轮询把收起洗掉"

    node = shutil.which("node")
    if not node:
        pytest.skip("node 不在 PATH (与仓库其余 JS 守阵同口径)")
    apply_body = re.search(r"function applyWorkCollapse\(\) \{(.*?)\n\}", text, re.S)
    toggle_body = re.search(r"function toggleWorkingCollapsed\(\) \{(.*?)\n\}", text, re.S)
    save_src = next((ln for ln in text.splitlines() if ln.startswith("function saveWorkingCollapsed()")), None)
    assert apply_body and toggle_body and save_src, "折叠函数结构搬家要同步本守阵"
    key = re.search(r'const WORKING_COLLAPSE_KEY = "(.*?)";', text).group(1)
    probe = tmp_path / "work_collapse_probe.js"
    probe.write_text(
        "const WORKING_COLLAPSE_KEY = " + json.dumps(key) + ";\n"
        "const store = {};\n"
        "const localStorage = { getItem: k => (k in store ? store[k] : null), setItem: (k, v) => { store[k] = String(v); } };\n"
        "const S = { workingCollapsed: false };\n"
        "const cls = new Set();\n"
        "const zone = { hidden: false, classList: { toggle: (n, on) => { if (on) cls.add(n); else cls.delete(n); }, "
        "contains: n => cls.has(n) } };\n"
        "const btn = { attrs: {}, setAttribute(k, v) { this.attrs[k] = String(v); } };\n"
        "const bodyEl = { hidden: false };\n"
        "const els = { workZone: zone, wzToggle: btn, wzBody: bodyEl };\n"
        "function $(id) { return els[id]; }\n"
        "function applyWorkCollapse() {" + apply_body.group(1) + "\n}\n" + save_src + "\n"
        "function toggleWorkingCollapsed() {" + toggle_body.group(1) + "\n}\n"
        "const snap = () => [zone.classList.contains('collapsed'), btn.attrs['aria-expanded'], bodyEl.hidden, "
        "String(store[WORKING_COLLAPSE_KEY])].join(',');\n"
        "applyWorkCollapse();\n"
        "console.log('init=' + snap());\n"
        "toggleWorkingCollapsed();\n"
        "console.log('after1=' + snap());\n"
        "toggleWorkingCollapsed();\n"
        "console.log('after2=' + snap());\n",
        encoding="utf-8",
    )
    out = subprocess.run(
        [node, str(probe)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=NODE_PROBE_TIMEOUT,
    )
    assert out.returncode == 0, out.stderr
    got = dict(line.split("=", 1) for line in out.stdout.strip().splitlines())
    assert got.get("init") == "false,true,false,undefined", f"初始应为展开态: {got}"
    assert got.get("after1") == "true,false,true,1", f"首次点击应收起且落盘: {got}"
    assert got.get("after2") == "false,true,false,0", f"再次点击应展开且落盘: {got}"


def test_zone_head_whole_row_click_reaches_toggle(tmp_path) -> None:
    """置顶 / 处理中标题行整行可点 (2027-01-02 用户要求: 不再只能点小箭头)。node 回放真实点击委托体:
    内层任意元素 (箭头 / 图钉 / 闪电 / 标题 / 计数 / 右侧提示) 的 closest 命中 .pzhead / .wzhead →
    只调 toggle*Collapsed 并早退 (不动选区 / 抽屉); 点在数据行上仍走 openRowDetail 不开折叠。
    同时守两区标题图标对齐: 置顶 .pzmark (PIN_SVG) 与处理中 .wzmark (WORKING_SVG) 同构在位。"""
    text = SHELL.read_text(encoding="utf-8")
    css = _shell_css()
    assert ".pzhead .pzmark" in css and ".wzhead .wzmark" in css, "置顶 / 处理中标题图标须同构在位"
    for needle in ('<span class="pzmark" title="已置顶">', '<span class="wzmark" title="正在处理">'):
        assert needle in text, f"标题图标 span 缺失: {needle}"
    assert '<span class="pzchev">' in text and '<span class="wzchev">' in text, "箭头装饰 span 缺失"
    assert "pztoggle" not in text and "wztoggle" not in text, "旧小箭头按钮类名残留 (整行已改原生 button)"
    assert "wzchev" in text and "pzchev" in text

    node = shutil.which("node")
    if not node:
        pytest.skip("node 不在 PATH (与仓库其余 JS 守阵同口径)")
    pin_body = re.search(r'\$\("pinZone"\)\.addEventListener\("click", e => \{(.*?)\n  \}\);', text, re.S)
    work_body = re.search(r'\$\("workZone"\)\.addEventListener\("click", e => \{(.*?)\n  \}\);', text, re.S)
    assert pin_body and work_body, "点击委托结构搬家要同步本守阵"
    probe = tmp_path / "zone_head_click_probe.js"
    probe.write_text(
        "const calls = { pin: 0, work: 0, open: 0, pinBtn: 0, multi: 0 };\n"
        "const S = {};\n"
        "let pinClick = null, workClick = null;\n"
        "function $(id) { return { addEventListener: (t, fn) => { if (t !== 'click') return; "
        "if (id === 'pinZone') pinClick = fn; if (id === 'workZone') workClick = fn; } }; }\n"
        "function togglePinCollapsed() { calls.pin++; }\n"
        "function toggleWorkingCollapsed() { calls.work++; }\n"
        "function togglePin() { calls.pinBtn++; }\n"
        "function toggleWorking() { calls.pinBtn++; }\n"
        "function toggleMulti() { calls.multi++; }\n"
        "function shiftMulti() { calls.multi++; }\n"
        "function openRowDetail() { calls.open++; }\n"
        '$("pinZone").addEventListener("click", e => {' + pin_body.group(1) + "\n});\n"
        '$("workZone").addEventListener("click", e => {' + work_body.group(1) + "\n});\n"
        "const inHead = sel => ({ closest: s => (s === sel ? { tagName: 'BUTTON' } : null) });\n"
        "const ev = target => ({ target, ctrlKey: false, metaKey: false, shiftKey: false, preventDefault() {} });\n"
        "const snap = () => [calls.pin, calls.work, calls.open, calls.pinBtn, calls.multi].join(',');\n"
        "pinClick(ev(inHead('.pzhead')));\n"
        "workClick(ev(inHead('.wzhead')));\n"
        "console.log('afterHead=' + snap());\n"
        "const row = { dataset: { link: 'a.md' } };\n"
        "pinClick(ev({ closest: s => (s === 'tr.pin-row' ? row : null) }));\n"
        "workClick(ev({ closest: s => (s === 'tr.wip-row' ? row : null) }));\n"
        "console.log('afterRow=' + snap());\n"
        "console.log('anchor=' + S.multiAnchor);\n",
        encoding="utf-8",
    )
    out = subprocess.run(
        [node, str(probe)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=NODE_PROBE_TIMEOUT,
    )
    assert out.returncode == 0, out.stderr
    got = dict(line.split("=", 1) for line in out.stdout.strip().splitlines())
    assert got.get("afterHead") == "1,1,0,0,0", f"点标题行应只切换折叠并早退, 不得开抽屉 / 动选区: {got}"
    assert got.get("afterRow") == "1,1,2,0,0", f"点数据行仍应走 openRowDetail: {got}"
    assert got.get("anchor") == "a.md", f"行单击锚点未更新: {got}"


def test_ctx_menu_working_batch(tmp_path) -> None:
    """右键批量 working (计划 D7): 菜单加 data-act="working" (动态文案 allWorking 反向), 复用
    ctxTargets 冻结快照 + 灰色 N, 分发走 toggleWorkingBatch(links); 批量函数与 pin/hide 同款
    —— every(isWorking) 动态方向 + 过滤已达态成员 + saveWorking 落盘 (幂等)。移出按钮 (# 栏
    .wzremove) 点击早退, 不误开抽屉 (S2 验收判据); 其图标为内联 SVG UNWORK_SVG。node 回放
    真实 toggleWorkingBatch 验证幂等 / 批量移出 / 混合加入。"""
    text = SHELL.read_text(encoding="utf-8")
    ctx = re.search(r"function openCtx\(.*?\{(.*?)\n\}", text, re.S)
    assert ctx and 'data-act="working"' in ctx.group(1), "右键菜单缺「加入/移出正在处理」入口"
    assert "links.every(isWorking)" in ctx.group(1), "working 动态文案须来自 every(isWorking) (全达态反向)"
    assert 'm.dataset.links = JSON.stringify(links);' in ctx.group(1), "working 须复用冻结 links 快照"

    menu = re.search(r'\$\("ctxMenu"\)\.addEventListener\("click", e => \{(.*?)\n  \}\);', text, re.S)
    assert menu and "toggleWorkingBatch(links)" in menu.group(1), "菜单分发缺批量 working 动作"

    fn = re.search(r"function toggleWorkingBatch\(links\) \{(.*?)\n\}", text, re.S)
    assert fn, "缺 toggleWorkingBatch"
    body = fn.group(1)
    assert "links.every(isWorking)" in body, "批量 working 缺动态方向判据 (全已在处理 -> 批量移出)"
    assert "saveWorking()" in body, "批量 working 绕开了 saveWorking 落盘链"
    assert "!isWorking(l)" in body, "批量加入须过滤已达态成员 (幂等)"

    # 移出按钮点击早退, 不冒泡开抽屉; 图标内联 SVG
    click = re.search(r'\$\("workZone"\)\.addEventListener\("click", e => \{(.*?)\n  \}\);', text, re.S)
    assert click, "工作专区 click 委托不见了"
    c = click.group(1)
    assert 'e.target.closest(".wzremove")' in c and "toggleWorking(ub.dataset.unwork); return;" in c, (
        "移出按钮须早退 (toggleWorking + return), 不误开抽屉"
    )
    assert c.index(".wzremove") < c.index("openRowDetail("), "移出分支必须排在普通单击打开抽屉之前"
    assert re.search(r"const UNWORK_SVG = '(.*?)';", text, re.S), "移出按钮须内联 SVG (UNWORK_SVG 常量)"

    node = shutil.which("node")
    if not node:
        pytest.skip("node 不在 PATH (与仓库其余 JS 守阵同口径)")
    save_src = next((ln for ln in text.splitlines() if ln.startswith("function saveWorking()")), None)
    assert save_src, "saveWorking 单行定义不见了? 同步本守阵"
    probe = tmp_path / "working_batch_probe.js"
    probe.write_text(
        "const store = {};\n"
        "const localStorage = { getItem: k => (k in store ? store[k] : null), "
        "setItem: (k, v) => { store[k] = String(v); } };\n"
        "const S = { working: [] };\n"
        "const isWorking = link => S.working.includes(link);\n"
        "function saveWorking() { localStorage.setItem('mb-nav-working', JSON.stringify(S.working)); }\n"
        "function renderLedger() {}\n"
        "function toggleWorkingBatch(links) {" + body + "\n}\n"
        "const snap = () => S.working.join(',');\n"
        "toggleWorkingBatch(['a.md','b.md']);\n"
        "console.log('add=' + snap());\n"
        "toggleWorkingBatch(['a.md','b.md']); /* 全达态 -> 批量移出 */\n"
        "console.log('remove=' + snap());\n"
        "toggleWorkingBatch(['b.md']); /* 先加入一个 */\n"
        "toggleWorkingBatch(['b.md','c.md']); /* 混合: 已达态 b.md 被过滤, 只加入 c.md */\n"
        "console.log('mixed=' + snap());\n"
        "toggleWorkingBatch(['c.md','b.md']); /* 再全达态 -> 批量移出 */\n"
        "console.log('remove2=' + snap());\n",
        encoding="utf-8",
    )
    out = subprocess.run(
        [node, str(probe)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=NODE_PROBE_TIMEOUT,
    )
    assert out.returncode == 0, out.stderr
    got = dict(line.split("=", 1) for line in out.stdout.strip().splitlines())
    assert got.get("add") == "a.md,b.md", f"批量加入保持 links 序 (逆序 unshift): {got}"
    assert got.get("remove") == "", f"全达态再触发 -> 批量移出: {got}"
    assert got.get("mixed") == "c.md,b.md", f"混合加入过滤已达态、只加未达态且保持序 (幂等): {got}"
    assert got.get("remove2") == "", f"再次全达态 -> 批量移出: {got}"


def test_ctx_working_add_copies_paths(tmp_path) -> None:
    """右键「加入正在处理」顺带复制仓库路径 (用户 2026-11-29 要求): 方向判据与 openCtx 的
    动态文案同源 (links.every(isWorking) = 全达态「移出」), 只在加入方向复制 —— 移出不复制,
    其他动作零副作用。复制复用 copyPaths 单点 (冻结 links 快照全量, 与独立复制项同形态),
    先加入再复制; node 回放真实 ctxMenu click 分发体。"""
    text = SHELL.read_text(encoding="utf-8")
    menu = re.search(r'\$\("ctxMenu"\)\.addEventListener\("click", e => \{(.*?)\n  \}\);', text, re.S)
    assert menu, "右键菜单分发不见了"
    d = menu.group(1)
    work_at = d.index('it.dataset.act === "working"')
    work_branch = d[work_at:d.index('else if (it.dataset.act === "hide"', work_at)]
    assert "const adding = !links.every(isWorking)" in work_branch, ("方向判据须与 openCtx 动态文案同源 (全达态即移出, 不复制)")
    assert "copyPaths(links)" in work_branch, "缺顺带复制调用 (右键加入正在处理不改剪贴板)"
    assert work_branch.index("toggleWorkingBatch(links)") < work_branch.index("copyPaths(links)"), ("先加入正在处理再复制, 顺序钉死")
    assert "if (adding) copyPaths(links)" in work_branch, "复制必须限定在加入方向 (移出不复制)"
    assert "copyPaths(links)" not in d[:work_at], "pin 等其他动作不得顺带触发复制"

    node = shutil.which("node")
    if not node:
        pytest.skip("node 不在 PATH (与仓库其余 JS 守阵同口径)")
    probe = tmp_path / "working_copy_probe.js"
    probe.write_text(
        "const calls = [];\n"
        "const S = { working: [] };\n"
        "const isWorking = link => S.working.includes(link);\n"
        "const ctxMenu = { dataset: { links: '[]' } };\n"
        "const els = { ctxMenu };\n"
        "function $(id) { return els[id]; }\n"
        "function closeCtx() { calls.push('close'); }\n"
        "function togglePinBatch(links) { calls.push('pin:' + links.join(',')); }\n"
        "function toggleHideBatch(links) { calls.push('hide:' + links.join(',')); }\n"
        "function openLinks(links) { calls.push('open:' + links.join(',')); }\n"
        "function copyPaths(links) { calls.push('copy:' + links.join(',')); }\n"
        "function toggleWorkingBatch(links) {\n"
        "  calls.push('work:' + links.join(','));\n"
        "  if (links.every(isWorking)) S.working = S.working.filter(l => !links.includes(l));\n"
        "  else for (const l of links) if (!isWorking(l)) S.working.push(l);\n"
        "}\n"
        "const handler = e => {" + d + "\n};\n"
        "const run = (tag, working, links) => {\n"
        "  calls.length = 0; S.working = working.slice();\n"
        "  ctxMenu.dataset.links = JSON.stringify(links);\n"
        "  handler({ target: { closest: sel => sel === '.ctxitem' ? { dataset: { act: tag } } : null } });\n"
        "  console.log(tag + '/' + working.join('+') + '=' + calls.join('|'));\n"
        "};\n"
        "run('working', [], ['a.md','b.md']);\n"
        "run('working', ['a.md','b.md'], ['a.md','b.md']);\n"
        "run('working', ['a.md'], ['a.md','b.md']);\n"
        "run('pin', [], ['a.md']);\n",
        encoding="utf-8",
    )
    out = subprocess.run(
        [node, str(probe)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=NODE_PROBE_TIMEOUT,
    )
    assert out.returncode == 0, out.stderr
    got = dict(line.split("=", 1) for line in out.stdout.strip().splitlines())
    assert got.get("working/") == "work:a.md,b.md|copy:a.md,b.md|close", f"加入方向须顺带复制: {got}"
    assert got.get("working/a.md+b.md") == "work:a.md,b.md|close", f"移出方向不得复制: {got}"
    assert got.get("working/a.md") == "work:a.md,b.md|copy:a.md,b.md|close", (f"混合态菜单是加入: 复制整份快照, 不筛掉已达态成员: {got}")
    assert got.get("pin/") == "pin:a.md|close", f"其他动作零副作用: {got}"


def test_copy_path_toast(tmp_path) -> None:
    """复制反馈 toast (用户 2026-11-29): 右键加入正在处理 / 独立「复制仓库路径」两条入口都走
    copyPaths 单点, 成功给「已复制 N 条仓库路径」, 剪贴板拒绝给失败提示 —— 低层 copyText 返
    Promise<boolean>, 不再静默却谎报成功; 连发先清旧 timer, 2s 自动收; node 回放真实函数体。"""
    text = SHELL.read_text(encoding="utf-8")
    elem = re.search(r'<div class="toast" id="toast"[^>]*>', text)
    assert elem, "壳里缺 #toast 反馈节点"
    assert 'role="status"' in elem.group(0) and 'aria-live="polite"' in elem.group(0), "读屏播报属性缺失"
    assert "hidden" in elem.group(0), "toast 出厂须隐藏"
    css = _shell_css()
    assert ".toast[hidden] { display: none; }" in css, "缺 [hidden] 兜底 (display 会盖 UA 隐藏)"
    toast_rule = re.search(r"\.toast\s*\{([^}]*)\}", css)
    assert toast_rule and "pointer-events: none" in toast_rule.group(1), "toast 不得吃点击"
    z = {
        ".ctxmenu": int(re.search(r"z-index:\s*(\d+)", _rule(css, ".ctxmenu")).group(1)),
        ".toast": int(re.search(r"z-index:\s*(\d+)", toast_rule.group(1)).group(1)),
        ".overlay": int(re.search(r"z-index:\s*(\d+)", _rule(css, ".overlay")).group(1)),
    }
    assert z[".ctxmenu"] < z[".toast"] < z[".overlay"], f"toast 须压右键菜单且让错误遮罩盖住: {z}"
    ms = re.search(r"const TOAST_MS = (\d+);", text)
    assert ms and int(ms.group(1)) > 0, "缺 toast 自动收时长常量"
    ct = _shell_fn(text, "copyText")
    assert "return navigator.clipboard.writeText(text).then" in ct and "return Promise.resolve(" in ct, (
        "copyText 须双链路都返 Promise<boolean> (否则 toast 无从判真成功)"
    )
    assert "document.execCommand" in ct, "execCommand 降级链路被摘了"
    st = _shell_fn(text, "showToast")
    assert "clearTimeout(t._timer)" in st and "setTimeout(" in st and "TOAST_MS" in st, "连发清旧 timer / 自动收缺一"
    cp = _shell_fn(text, "copyPaths")
    assert "copyText(text).then(" in cp and "showToast(" in cp, "复制结果未接 toast"
    assert '"已复制 " + links.length + " 条仓库路径"' in cp and "复制失败" in cp, "成功/失败文案锚点漂移"
    dispatch = re.search(r'\$\("ctxMenu"\)\.addEventListener\("click", e => \{(.*?)\n  \}\);', text, re.S)
    assert dispatch and dispatch.group(1).count("copyPaths(links)") == 2, (
        "两条入口 (加入正在处理 / 独立复制项) 都必须走 copyPaths 单点才有反馈"
    )

    node = shutil.which("node")
    if not node:
        pytest.skip("node 不在 PATH (与仓库其余 JS 守阵同口径)")
    probe = tmp_path / "copy_toast_probe.js"
    probe.write_text(
        "const logs = [];\n"
        "const timers = [];\n"
        "let seq = 0;\n"
        "function setTimeout(fn, ms) { const id = ++seq; timers.push({ id, fn, ms }); logs.push('set:' + ms); return id; }\n"
        "function clearTimeout(id) { logs.push('clear:' + id); const i = timers.findIndex(t => t.id === id); "
        "if (i >= 0) timers.splice(i, 1); }\n"
        "function fire() { const t = timers.shift(); if (t) t.fn(); }\n"
        "const cls = new Set();\n"
        "const toast = { textContent: '', hidden: true, _timer: null, classList: {\n"
        "  toggle: (n, on) => { if (on) cls.add(n); else cls.delete(n); },\n"
        "  remove: n => cls.delete(n), contains: n => cls.has(n) } };\n"
        "const els = { toast };\n"
        "function $(id) { return els[id]; }\n"
        "let clipMode = 'ok';\n"
        "let clipText = '';\n"
        "let clipboard = null;\n"
        "const navigator = { get clipboard() { return clipboard; } };\n"
        "const ta = { value: '', select() {} };\n"
        "const document = { createElement: () => ta, body: { appendChild() {}, removeChild() {} }, "
        "execCommand: () => clipMode === 'exec-ok' };\n"
        "const DATA = { items: [{ link: 'a.md' }, { link: 'b.md' }, { link: 'c.md' }] };\n"
        "function aFiltered() { return DATA.items.map(i => ({ link: i.link })); }\n"
        "function copyText(text) {" + _shell_fn(text, "copyText") + "\n}\n"
        "const TOAST_MS = " + ms.group(1) + ";\n"
        "function showToast(msg, isErr) {" + _shell_fn(text, "showToast") + "\n}\n"
        "function copyPaths(links) {" + _shell_fn(text, "copyPaths") + "\n}\n"
        "const flush = async () => { for (let i = 0; i < 6; i++) await Promise.resolve(); };\n"
        "(async () => {\n"
        "  clipboard = { writeText: t => { clipText = t; return clipMode === 'ok' "
        "? Promise.resolve() : Promise.reject(new Error('denied')); } };\n"
        "  copyPaths(['a.md']); await flush();\n"
        "  console.log('single=' + [toast.hidden, toast.textContent, cls.has('err'), clipText].join('|'));\n"
        "  copyPaths(['b.md', 'a.md']); await flush();\n"
        "  console.log('batch=' + [toast.hidden, toast.textContent, cls.has('err'), JSON.stringify(clipText)].join('|'));\n"
        "  clipMode = 'fail';\n"
        "  copyPaths(['c.md']); await flush();\n"
        "  console.log('fail=' + [toast.hidden, toast.textContent, cls.has('err')].join('|'));\n"
        "  clipMode = 'ok';\n"
        "  copyPaths(['a.md']); await flush();\n"
        "  copyPaths(['b.md']); await flush();\n"
        "  console.log('repeat=' + [logs.filter(x => x.startsWith('clear:')).length, timers.length, "
        "toast.textContent].join('|'));\n"
        "  fire();\n"
        "  console.log('expire=' + [toast.hidden, JSON.stringify(toast.textContent), cls.has('err')].join('|'));\n"
        "  clipboard = null; clipMode = 'exec-ok';\n"
        "  copyPaths(['a.md']); await flush();\n"
        "  console.log('exec=' + [toast.textContent, cls.has('err')].join('|'));\n"
        "})();\n",
        encoding="utf-8",
    )
    out = subprocess.run(
        [node, str(probe)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=NODE_PROBE_TIMEOUT,
    )
    assert out.returncode == 0, out.stderr
    got = dict(line.split("=", 1) for line in out.stdout.strip().splitlines())
    assert got.get("single") == "false|已复制 1 条仓库路径|false|memory-bank/a.md", f"单条成功: {got}"
    assert got.get("batch"
                  ) == ("false|已复制 2 条仓库路径|false|\"memory-bank/a.md\\nmemory-bank/b.md\""), f"批量按可见序 + 每行一个: {got}"
    assert got.get("fail") == "false|复制失败, 请检查剪贴板权限|true", f"拒绝不得谎报成功: {got}"
    assert got.get("repeat") == "4|1|已复制 1 条仓库路径", f"连发须清旧 timer: {got}"
    assert got.get("expire") == "true|\"\"|false", f"2s 后须收干净: {got}"
    assert got.get("exec") == "已复制 1 条仓库路径|false", f"execCommand 降级也须给成功反馈: {got}"


# --------------------------------------------------------------------------- 拉取三态反馈 (26-11-26)


def test_do_pull_three_states_distinct(tmp_path) -> None:
    """2026-11-26 用户报「拉取按钮无法区分无更新与更新成功」。后端回 {ok, message, kind},
    doPull 按 kind 切三态短文案 (已是最新 / 已更新 / 本地领先), 3000ms 后复位; 连点先清旧 timer
    免得旧复位覆盖新反馈。失败态仍 showError overlay。node 回放真实 doPull 函数体 + PULL_OK_LABEL。"""
    text = SHELL.read_text(encoding="utf-8")
    pull_block = re.search(r"async function doPull\(\) \{(.*?)\n\}", text, re.S)
    assert pull_block, "doPull() 不见了? 拉取交互搬家要同步本守阵"
    assert "const PULL_OK_LABEL" in text and "const PULL_RESET_MS = 3000" in text, "缺文案映射 / 时长常量"

    node = shutil.which("node")
    if not node:
        pytest.skip("node 不在 PATH (与仓库其余 JS 守阵同口径)")

    label_src = re.search(r"const PULL_OK_LABEL = (\{[^;]*\});", text).group(1)
    probe = tmp_path / "pull_states_probe.js"
    probe.write_text(
        "const PULL_OK_LABEL = " + label_src + ";\n"
        "const PULL_RESET_MS = 3000;\n"
        "const PULL_HEADER = 'X-Nav-Action';\n"
        "let nextReply = null;\n"
        "const errors = [];\n"
        "const timers = {};\n"
        "let timerSeq = 0;\n"
        "function esc(s) { return String(s); }\n"
        "function showError(title, msg, hint) { errors.push(title + ':' + msg); }\n"
        "async function refresh(silent) {}\n"
        "const labelEl = { textContent: '拉取' };\n"
        "const cls = new Set();\n"
        "const btn = { disabled: false, classList: { add: n => cls.add(n), remove: n => cls.delete(n) } };\n"
        "const els = { pullBtn: btn, pullLabel: labelEl };\n"
        "function $(id) { return els[id]; }\n"
        "function setTimeout(fn, ms) { const id = ++timerSeq; timers[id] = { fn, ms }; return id; }\n"
        "function clearTimeout(id) { delete timers[id]; }\n"
        "globalThis.fetch = async (url, opts) => ({ status: 200, json: async () => nextReply });\n"
        "async function doPull() {" + pull_block.group(1) + "\n}\n"
        "const results = [];\n"
        "for (const kind of ['up-to-date', 'fast-forward', 'ahead-only']) {\n"
        "  nextReply = { ok: true, message: '后端原文', kind };\n"
        "  labelEl.textContent = '拉取'; cls.clear(); for (const k of Object.keys(timers)) delete timers[k];\n"
        "  await doPull();\n"
        "  results.push(kind + '=' + labelEl.textContent + '/' + cls.has('ok') + '/' + Object.values(timers)[0].ms);\n"
        "}\n"
        "nextReply = { ok: false, message: '本地已分叉', kind: 'error' };\n"
        "labelEl.textContent = '拉取'; cls.clear(); for (const k of Object.keys(timers)) delete timers[k];\n"
        "await doPull();\n"
        "results.push('error=' + labelEl.textContent + '/' + cls.has('err') + '/' + errors.length);\n"
        "/* 连点: 第一次成功的 timer 未到期就再拉一次, 旧 timer 必须被清, 新 timer 保留且文案是新态 */\n"
        "for (const k of Object.keys(timers)) delete timers[k];\n"
        "nextReply = { ok: true, message: '后端原文', kind: 'up-to-date' };\n"
        "await doPull();\n"
        "const oldTimerId = btn._pullTimer;\n"
        "nextReply = { ok: true, message: '后端原文', kind: 'ahead-only' };\n"
        "await doPull();\n"
        "results.push('rapid=' + labelEl.textContent + '/' + (timers[oldTimerId] === undefined) + '/' + "
        "Object.values(timers).length + '/' + Object.values(timers)[0].ms);\n"
        "console.log(results.join('|'));\n",
        encoding="utf-8",
    )
    out = subprocess.run(
        [node, str(probe)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=NODE_PROBE_TIMEOUT,
    )
    assert out.returncode == 0, out.stderr
    got = out.stdout.strip()
    assert "up-to-date=已是最新/true/3000" in got, f"无更新态文案/时长不符: {got}"
    assert "fast-forward=已更新/true/3000" in got, f"真更新态文案/时长不符: {got}"
    assert "ahead-only=本地领先/true/3000" in got, f"本地领先态文案/时长不符: {got}"
    assert "error=拉取/true/1" in got, f"失败态应回落标签+红色+showError: {got}"
    assert "rapid=本地领先/true/1/3000" in got, f"连点应清旧 timer 且新态文案/时长保留: {got}"


# ---- 关联合并 / 步骤轨 (计划 26-12-18-2043 s3-guards) node 回放辅助 ----
_REL_PROBE_FNS = (
    "relModel",
    "relTier",
    "relRoles",
    "relBadgeHTML",
    "relOrd",
    "relStamp",
    "relSplit",
    "relRowHTML",
    "relListHTML",
    "reflineHTML",
    "refLines",
    "stNorm",
    "boundTask",
    "stepsLabel",
    "evLine",
    "stepNodeHTML",
    "stepsBlock",
    "stepsDrawerHTML",
    "stepsConsoleHTML",
    "relToggleClick",
)


def _js_src(text: str, name: str) -> str:
    """按花括号配平抽取壳内 `function <name>(` 的完整源码 (含签名, 嵌套体安全) —— 同 _shell_fn 口径。"""
    start = text.index("function " + name + "(")
    open_at = text.index("{", start)
    depth = 0
    for pos in range(open_at, len(text)):
        if text[pos] == "{":
            depth += 1
        elif text[pos] == "}":
            depth -= 1
            if depth == 0:
                return text[start:pos + 1]
    raise AssertionError(f"function {name} 未闭合? 改版要同步本守阵")


def _rel_probe_prefix() -> str:
    """壳内关联合并 / 步骤轨实现 + 最小依赖桩 (esc / stOf / refKey / S / DATA / byLink) 拼成 JS 前缀。"""
    text = SHELL.read_text(encoding="utf-8")
    consts = text[text.index("const REL_ROLE_CN"):text.index("const EV_CUT = 60;") + len("const EV_CUT = 60;")]
    funcs = "\n\n".join(_js_src(text, n) for n in _REL_PROBE_FNS)
    return (
        'const NO_KEY = "(无主键)";\n'
        'const MB = "/memory-bank/";\n'
        'const FORM_CN = { issue: "问题", plan: "计划", report: "报告", task: "档案" };\n'
        'function esc(s) { return String(s == null ? "" : s).replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;"); }\n'
        'function stOf(i) { return i.status || "(无状态)"; }\n'
        'function refKey(r) { return String(r).replace(/^memory-bank\\//, ""); }\n'
        'let DATA = null, byLink = new Map();\n'
        'const S = { relSame: false, relEv: new Set() };\n'
    ) + consts + "\n\n" + funcs + "\n"


_REL_PROBE_DATA = r"""
const A = {
  form: "plan", link: "plans/a.html", title: "A plan", topic: "t1", status: "Open", stamp: "26-10-01-1000",
  targets: [
    { t: "tasks/a.yaml", st: "ok", raw: "memory-bank/tasks/a.yaml" },
    { t: "reports/missing.html", st: "dead", raw: "memory-bank/reports/missing.html" }
  ],
  refs: ["memory-bank/tasks/a.yaml", "memory-bank/reports/missing.html"]
};
const B = {
  form: "task", link: "tasks/a.yaml", title: "t1", key: "t1", topic: "t1", status: "In Progress", stamp: "26-10-01-1000",
  targets: [{ t: "plans/a.html", st: "ok", raw: "memory-bank/plans/a.html" }],
  refs: ["memory-bank/plans/a.html"],
  "task-steps": [
    { id: "s1", state: "done", updated: "2026-10-02 10:00", evidence: "E".repeat(70) },
    { id: "s2", state: "blocked", updated: "2026-10-03 11:30", evidence: "阻塞原因 <b>x</b>" },
    { id: "s3", state: "open", updated: "", evidence: "" }
  ],
  "task-hold": "等上游",
  "task-provisional": true,
  "task-events": 2
};
const MDTASK = {
  form: "task", link: "tasks/old.md", title: "old", topic: "t9", status: "Open", stamp: "26-09-01-1000",
  targets: [], refs: []
};
const ZERO = {
  form: "task", link: "tasks/z.yaml", title: "z", key: "z", topic: "t9", status: "Open", stamp: "26-09-01-1000",
  targets: [], refs: [], "task-steps": [], "task-hold": "", "task-provisional": false, "task-events": 0
};
const items = [A, B, MDTASK, ZERO];
for (let n = 1; n <= 20; n++) {
  items.push({ form: "issue", link: "issues/s" + n + ".html", title: "same " + n, topic: "t1", status: "Done",
    stamp: "26-09-" + String(10 + n) + "-1000", targets: [], refs: [] });
}
DATA = { items: items, ext: { "testing/probe-ext.md": ["plans/a.html"] } };
byLink = new Map(DATA.items.map(i => [i.link, i]));
"""


def _node_rel_probe(tmp_path, body: str):
    node = shutil.which("node")
    if not node:
        pytest.skip("node 不在 PATH (与仓库其余 JS 守阵同口径)")
    probe = tmp_path / "rel_probe.js"
    probe.write_text(_rel_probe_prefix() + _REL_PROBE_DATA + "\n" + body + "\n", encoding="utf-8")
    out = subprocess.run(
        [node, str(probe)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=NODE_PROBE_TIMEOUT,
    )
    assert out.returncode == 0, out.stderr
    return [ln for ln in out.stdout.strip().splitlines() if ln]


def test_rel_model_merge_dedup_and_badges(tmp_path) -> None:
    """关联合并 (计划 26-12-18-2043 D1/D8): 一件一行 + 全量角色章, fwd∧rev 合成「互认」, 排序
    角色层→形态序→stamp 倒序; ext/dead 仍各态一件一行; 同一互认件不再出现 3 次。"""
    body = r"""
const rows = relModel(A);
console.log("N=" + rows.length);
console.log("KEYS=" + rows.map(r => r.key).join("|"));
console.log("TIERS=" + rows.map(r => r.tier).join(","));
console.log("R0=" + relRoles(rows[0]).join("+"));
console.log("R1=" + relRoles(rows[1]).join("+"));
console.log("R2=" + relRoles(rows[2]).join("+"));
console.log("R3=" + relRoles(rows[3]).join("+"));
const html = relListHTML(rows);
console.log("ONCE=" + (html.split("tasks/a.yaml").length - 1));
console.log("MUTUALB=" + (html.split("rb-mutual").length - 1));
console.log("DEAD_HAS_LINK=" + (html.includes('href="/memory-bank/reports/missing.html"') ? 1 : 0));
console.log("EXT_HAS_LINK=" + (html.includes('href="/memory-bank/testing/probe-ext.md"') ? 1 : 0));
console.log("FD_WITH_SAME=" + relRoles(rows[0]).includes("same"));
"""
    got = dict(ln.split("=", 1) for ln in _node_rel_probe(tmp_path, body))
    assert got["N"] == "23", f"并集应 23 件 (B + dead + ext + 20 同专题): {got}"
    assert got["KEYS"].split("|")[0] == "tasks/a.yaml", "角色层第一: 互认件应排最前"
    assert got["KEYS"].split("|")[1] == "reports/missing.html", "第二层: 我声明 (dead) 紧随互认"
    assert got["KEYS"].split("|")[2] == "testing/probe-ext.md", "第三层: 声明我 (ext 反查)"
    assert got["TIERS"].split(",")[:3] == ["0", "1", "2"] and set(got["TIERS"].split(",")[3:]
                                                                 ) == {"3"}, (f"分层漂移: {got['TIERS']}")
    assert got["R0"] == "mutual+same", f"互认+同专题应合成 互认 ph + same: {got['R0']}"
    assert got["R1"] == "fwd" and got["R2"] == "rev" and got["R3"] == "same"
    assert got["ONCE"] == "1", f"互认件必须只出 1 行 (原 3 段重复): {got['ONCE']}"
    assert got["MUTUALB"] == "1", "互认章只打 1 枚"
    assert got["DEAD_HAS_LINK"] == "0", "dead 态不可点 (不得给 href)"
    assert got["EXT_HAS_LINK"] == "1", "ext 库外件可点"


def test_rel_model_same_topic_cap_and_expand(tmp_path) -> None:
    """同专题上限 (D9): 只对 tier=3 的纯同专题件封顶 14, 按钮给「同专题还有 n 件 · 展开」;
    S.relSame 一开即全展开 + 「收起同专题」。"""
    body = r"""
const rows = relModel(A);
const h1 = relListHTML(rows);
console.log("CAP=" + (h1.split('class="rel t-same"').length - 1));
console.log("MORE=" + (h1.includes("同专题还有 6 件 · 展开") ? 1 : 0));
console.log("CLAIMS=" + (h1.split('class="rel t-mutual"').length - 1));
S.relSame = true;
const h2 = relListHTML(rows);
console.log("EXP=" + (h2.split('class="rel t-same"').length - 1));
console.log("COLLAPSE=" + (h2.includes("收起同专题") ? 1 : 0));
"""
    got = dict(ln.split("=", 1) for ln in _node_rel_probe(tmp_path, body))
    assert got["CAP"] == "14", f"同专题上限应为 14: {got['CAP']}"
    assert got["MORE"] == "1", "缺「同专题还有 6 件 · 展开」按钮"
    assert got["CLAIMS"] == "1", "互认件不设限 (不应被 14 条上限截掉)"
    assert got["EXP"] == "20", "S.relSame=true 应全量展开 20 条"
    assert got["COLLAPSE"] == "1", "展开后按钮文案应为「收起同专题」"


def test_steps_block_track_states_and_escape(tmp_path) -> None:
    """步骤轨 (计划 26-12-18-2043 §3.3 / P1 丙, D3/D10): 进度条 + done/blocked/open 节点 +
    evidence 60 字截断可展开 + 暂定/暂停徽标 + 流水条数; evidence 必须 esc; 双向绑定标签。"""
    body = r"""
const h = stepsBlock(B);
console.log("PROG=" + (h.includes("步骤 <b>1</b>/3") ? 1 : 0));
console.log("CNT=" + (h.includes("done 1 · blocked 1 · open 1") ? 1 : 0));
console.log("NODES=" + (h.split('class="stnode ').length - 1));
console.log("BLOCKED_DOT=" + (h.includes("stnode st-blocked") ? 1 : 0));
console.log("PROV=" + (h.includes("stag sd-prov") ? 1 : 0));
console.log("HOLD=" + (h.includes("stag sd-hold") ? 1 : 0));
console.log("ESCAPED=" + (h.includes("阻塞原因 &lt;b&gt;x&lt;/b&gt;") ? 1 : 0));
console.log("RAW_LT=" + (h.includes("阻塞原因 <b>") ? 1 : 0));
console.log("TRUNC=" + (h.includes("…") && h.includes("展开") ? 1 : 0));
console.log("FLOW=" + (h.includes("流水 2 条") ? 1 : 0));
console.log("DRAWER_BOUND=" + (stepsDrawerHTML(A).includes("步骤轨 · 任务档案 t1（由 doc-refs 绑定）") ? 1 : 0));
console.log("DRAWER_SELF=" + (stepsDrawerHTML(B).includes("步骤轨 · 本件档案 t1") ? 1 : 0));
console.log("CONSOLE=" + (stepsConsoleHTML(A).includes("步骤轨 · 任务档案 t1（由 doc-refs 绑定）") ? 1 : 0));
"""
    got = dict(ln.split("=", 1) for ln in _node_rel_probe(tmp_path, body))
    assert got["PROG"] == "1", "进度行「步骤 1/3」缺失"
    assert got["CNT"] == "1", "计数行漂移"
    assert got["NODES"] == "3" and got["BLOCKED_DOT"] == "1", "步骤节点 3 枚 + blocked 高亮缺失"
    assert got["PROV"] == "1" and got["HOLD"] == "1", "暂定 / 暂停 徽标缺失"
    assert got["ESCAPED"] == "1" and got["RAW_LT"] == "0", "evidence 未转义 (XSS 口子)"
    assert got["TRUNC"] == "1", "长 evidence 未截断 / 无展开提示"
    assert got["FLOW"] == "1", "流水条数行缺失"
    assert got["DRAWER_BOUND"] == "1" and got["DRAWER_SELF"] == "1" and got["CONSOLE"] == "1", (
        "看 plan 绑定档案 / 看 task 自身 (抽屉 + 控制台) 标签漂移"
    )


def test_steps_block_empty_and_legacy_md(tmp_path) -> None:
    """空态与旧档 (D10/D14): 0 步 → 「未定义步骤」不画进度条; `.md` 旧档无 task-steps 字段
    → stepsBlock 返空串, boundTask 不认 (不渲染步骤区); YAML 自身 boundTask 认自己。"""
    body = r"""
const h0 = stepsBlock(ZERO);
console.log("EMPTY=" + (h0.includes("未定义步骤") ? 1 : 0));
console.log("NOSPROG=" + (h0.includes("sprog") ? 0 : 1));
console.log("MD_EMPTY=" + (stepsBlock(MDTASK) === "" ? 1 : 0));
console.log("MD_DRAWER=" + (stepsDrawerHTML(MDTASK) === "" ? 1 : 0));
console.log("MD_CONSOLE=" + (stepsConsoleHTML(MDTASK) === "" ? 1 : 0));
console.log("YAML_SELF=" + (boundTask(B) === B ? 1 : 0));
console.log("PLAN_BOUND=" + (boundTask(A) === B ? 1 : 0));
"""
    got = dict(ln.split("=", 1) for ln in _node_rel_probe(tmp_path, body))
    assert got["EMPTY"] == "1", "0 步缺「未定义步骤」"
    assert got["NOSPROG"] == "1", "0 步不该画进度条"
    assert got["MD_EMPTY"] == "1" and got["MD_DRAWER"] == "1" and got["MD_CONSOLE"] == "1", (
        "`.md` 旧档无 task-steps 字段, 不得渲染步骤区 (D14)"
    )
    assert got["YAML_SELF"] == "1" and got["PLAN_BOUND"] == "1", "boundTask 双向绑定漂移"


def test_rel_expand_state_survives_rerender(tmp_path) -> None:
    """展开态落会话态 S (D11): S.relEv 记 evidence 展开键 (link::stepId), S.relSame 记同专题展开;
    二次渲染 (模拟 30s 轮询重挂) 展开仍在, 不落 localStorage。"""
    body = r"""
S.relEv.add("tasks/a.yaml::s1");
const e1 = stepsBlock(B), e2 = stepsBlock(B);
console.log("EV_OPEN=" + (e1.includes("收起") && e1.includes("E".repeat(70)) ? 1 : 0));
console.log("EV_STAY=" + (e2.includes("收起") && e2.includes("E".repeat(70)) ? 1 : 0));
S.relEv.clear();
console.log("EV_CLOSED=" + (stepsBlock(B).includes("收起") ? 0 : 1));
S.relSame = true;
const s1 = relListHTML(relModel(A)), s2 = relListHTML(relModel(A));
console.log("SAME_STAY=" + ((s1.split('class="rel t-same"').length - 1) === 20 &&
  (s2.split('class="rel t-same"').length - 1) === 20 && s2.includes("收起同专题") ? 1 : 0));
"""
    got = dict(ln.split("=", 1) for ln in _node_rel_probe(tmp_path, body))
    assert got["EV_OPEN"] == "1", "S.relEv 展开后未见全文/收起"
    assert got["EV_STAY"] == "1", "二次渲染 (重挂) 后 evidence 展开态丢了"
    assert got["EV_CLOSED"] == "1", "清掉 relEv 后仍显示展开"
    assert got["SAME_STAY"] == "1", "二次渲染后同专题展开态丢了"


def test_rel_toggle_click_toggles_session_state(tmp_path) -> None:
    """展开开关单点 (D11, 评审 F3): 点 [data-actsame] 翻转 S.relSame; 点 [data-evk] 且 data-ev="1"
    增删 S.relEv; 普通行 / 无 closest / data-ev 非 1 的节点一律返 false (不吞掉行点击)。"""
    body = r"""
const mk = hit => ({ closest: sel => hit[sel] || null });
const sameT = mk({"[data-actsame]": {}});
console.log("SAME_ON=" + (relToggleClick({ target: sameT }) === true && S.relSame === true ? 1 : 0));
console.log("SAME_OFF=" + (relToggleClick({ target: sameT }) === true && S.relSame === false ? 1 : 0));
const evEl = { getAttribute: k => (k === "data-ev" ? "1" : "tasks/a.yaml::s1") };
const evT = mk({"[data-evk]": evEl});
console.log("EV_ON=" + (relToggleClick({ target: evT }) === true && S.relEv.has("tasks/a.yaml::s1") ? 1 : 0));
console.log("EV_OFF=" + (relToggleClick({ target: evT }) === true && S.relEv.has("tasks/a.yaml::s1") === false ? 1 : 0));
const evNo = mk({"[data-evk]": { getAttribute: k => (k === "data-ev" ? "0" : "tasks/a.yaml::s1") }});
console.log("EV_PLAIN=" + (relToggleClick({ target: evNo }) === false && !S.relEv.has("tasks/a.yaml::s1") ? 1 : 0));
console.log("ROW=" + (relToggleClick({ target: mk({}) }) === false ? 1 : 0));
console.log("NOCLOSEST=" + (relToggleClick({ target: {} }) === false ? 1 : 0));
"""
    got = dict(ln.split("=", 1) for ln in _node_rel_probe(tmp_path, body))
    assert got["SAME_ON"] == "1" and got["SAME_OFF"] == "1", "同专题展开按钮未翻转 S.relSame"
    assert got["EV_ON"] == "1" and got["EV_OFF"] == "1", "evidence 展开未增删 S.relEv"
    assert got["EV_PLAIN"] == "1", "data-ev 不是 1 的节点不得消费点击"
    assert got["ROW"] == "1" and got["NOCLOSEST"] == "1", "普通行 / 无 closest 的点击必须放行 (返 false)"


def test_ref_lines_console_merged_states_and_empty(tmp_path) -> None:
    """控制台 refLines / reflineHTML 与抽屉同口径 (D11, 评审 F4 + F8): 「关联 N」段头 + 互认只出一行 +
    dead 行 is-dead 且无 href + 同专题 14 条封顶 + 按钮; 无任何关联 → 「关联 0 / 无关联」。"""
    body = r"""
const zz = { form: "issue", link: "issues/zz.html", title: "zz", topic: "t-zz", status: "Open",
  stamp: "26-10-02-1000", targets: [], refs: [] };
DATA.items.push(zz); byLink.set(zz.link, zz);
const h = refLines(A);
console.log("HEAD=" + (h.includes("关联 23") ? 1 : 0));
console.log("MUTUAL=" + (h.includes('class="refline t-mutual"') ? 1 : 0));
console.log("ONCE=" + (h.split("tasks/a.yaml").length - 1));
console.log("DEAD=" + (h.includes("refline t-fwd is-dead") &&
  !h.includes('href="/memory-bank/reports/missing.html"') ? 1 : 0));
console.log("CAP=" + (h.split('class="refline t-same"').length - 1));
console.log("MORE=" + (h.includes("同专题还有 6 件 · 展开") ? 1 : 0));
const e = refLines(zz);
console.log("EMPTY_HEAD=" + (e.includes("关联 0") ? 1 : 0));
console.log("EMPTY_BODY=" + (e.includes("无关联") ? 1 : 0));
console.log("EMPTY_ROWS=" + relModel(zz).length);
"""
    got = dict(ln.split("=", 1) for ln in _node_rel_probe(tmp_path, body))
    assert got["HEAD"] == "1", "控制台缺「关联 N」段头计数"
    assert got["MUTUAL"] == "1" and got["ONCE"] == "1", "控制台互认件必须只出 1 行 + 互认章"
    assert got["DEAD"] == "1", "控制台 dead 行须 is-dead 且不给 href"
    assert got["CAP"] == "14" and got["MORE"] == "1", "控制台同专题须同样 14 条封顶 + 展开按钮"
    assert got["EMPTY_ROWS"] == "0" and got["EMPTY_HEAD"] == "1" and got["EMPTY_BODY"] == "1", ("无关联空态应出「关联 0」+「无关联」")


def test_rel_model_sort_form_then_stamp(tmp_path) -> None:
    """排序第二 / 第三键 (D8, 评审 F5): 同角色层内先形态序 (issue→plan→report→task), 再 stamp 倒序 ——
    共用探针同层全是 issue, 这两键写错或反向都照绿。"""
    body = r"""
const P = { form: "plan", link: "plans/p.html", title: "p", topic: "tp", status: "Open", stamp: "26-10-01-1000",
  targets: [{ t: "reports/r1.html", st: "ok", raw: "memory-bank/reports/r1.html" },
            { t: "tasks/t1.yaml", st: "ok", raw: "memory-bank/tasks/t1.yaml" }], refs: [] };
const R1 = { form: "report", link: "reports/r1.html", title: "r1", topic: "tr1", status: "Open",
  stamp: "26-10-01-1000", targets: [], refs: [] };
const T1 = { form: "task", link: "tasks/t1.yaml", title: "t1", topic: "tt1", status: "Open",
  stamp: "26-10-01-1000", targets: [], refs: [] };
const I1 = { form: "issue", link: "issues/i1.html", title: "i1", topic: "ti1", status: "Open",
  stamp: "26-09-01-1000", targets: [{ t: "plans/p.html", st: "ok", raw: "memory-bank/plans/p.html" }], refs: [] };
const I2 = { form: "issue", link: "issues/i2.html", title: "i2", topic: "ti2", status: "Open",
  stamp: "26-11-01-1000", targets: [{ t: "plans/p.html", st: "ok", raw: "memory-bank/plans/p.html" }], refs: [] };
const R2 = { form: "report", link: "reports/r2.html", title: "r2", topic: "tr2", status: "Open",
  stamp: "26-12-01-1000", targets: [{ t: "plans/p.html", st: "ok", raw: "memory-bank/plans/p.html" }], refs: [] };
DATA = { items: [P, R1, T1, I1, I2, R2], ext: {} };
byLink = new Map(DATA.items.map(i => [i.link, i]));
console.log("ORD=" + relModel(P).map(r => r.key).join("|"));
"""
    got = dict(ln.split("=", 1) for ln in _node_rel_probe(tmp_path, body))
    assert got["ORD"].split("|") == [
        "reports/r1.html", "tasks/t1.yaml", "issues/i2.html", "issues/i1.html", "reports/r2.html"
    ], f"排序第二 / 第三键 (形态序 + stamp 倒序) 漂移: {got['ORD']}"


def test_evidence_truncation_boundary_60_61(tmp_path) -> None:
    """evidence 截断边界 (计划 §3.3 EV_CUT=60, 评审 F6): 60 字不截; 61 字折「…」+「展开」且折叠态
    藏住第 61 字; 展开态才露全文 +「收起」。"""
    body = r"""
const mk = ev => Object.assign({}, B, {"task-steps": [{ id: "x", state: "done", updated: "", evidence: ev }]});
const h60 = stepsBlock(mk("A".repeat(60)));
const h61 = stepsBlock(mk("A".repeat(60) + "ZZZ9"));
console.log("C60_NOTRUNC=" + (h60.includes("A".repeat(60) + "…") || h60.includes("evmore") ? 0 : 1));
console.log("C60_FULL=" + (h60.includes("A".repeat(60)) ? 1 : 0));
console.log("C61_TRUNC=" + (h61.includes("A".repeat(60) + "…") && h61.includes('class="evmore"') ? 1 : 0));
console.log("C61_HIDDEN=" + (h61.includes("ZZZ9") ? 0 : 1));
S.relEv.add("tasks/a.yaml::x");
const h61o = stepsBlock(mk("A".repeat(60) + "ZZZ9"));
console.log("C61_OPEN=" + (h61o.includes("A".repeat(60) + "ZZZ9") && h61o.includes("收起") ? 1 : 0));
"""
    got = dict(ln.split("=", 1) for ln in _node_rel_probe(tmp_path, body))
    assert got["C60_NOTRUNC"] == "1" and got["C60_FULL"] == "1", "60 字不应截断 (边界含端点)"
    assert got["C61_TRUNC"] == "1", "61 字应折出「…」+「展开」"
    assert got["C61_HIDDEN"] == "1", "折叠态不得露出超过 60 字的尾巴"
    assert got["C61_OPEN"] == "1", "展开后应露全文 +「收起」"


def test_rel_rows_repo_and_basename_states(tmp_path) -> None:
    """五行态里的 repo / basename 两支 (评审 F7): repo 行不可点 + 「仓库根」角标 + title;
    basename 行可点 + 「归档回退」角标; 抽屉 (relRowHTML) 与控制台 (reflineHTML) 同口径。"""
    body = r"""
const X = { form: "plan", link: "plans/x.html", title: "x", topic: "tx", status: "Open", stamp: "26-10-01-1000",
  targets: [{ t: "src/app/x.py", st: "repo", raw: "src/app/x.py" },
            { t: "testing/x.md", st: "basename", raw: "memory-bank/testing/x.md" }], refs: [] };
DATA = { items: [X], ext: {} };
byLink = new Map([["plans/x.html", X]]);
const h = relListHTML(relModel(X));
console.log("REPO_DIV=" + (h.includes('<div class="rel t-fwd"') ? 1 : 0));
console.log("REPO_TITLE=" + (h.includes('title="文件在仓库根下, 导航页不代理原文"') ? 1 : 0));
console.log("REPO_NOLINK=" + (h.includes("/memory-bank/src/app/x.py") ? 0 : 1));
console.log("REPO_BADGE=" + (h.includes('<span class="chip">仓库根</span>') ? 1 : 0));
console.log("BASE_LINK=" + (h.includes('href="/memory-bank/testing/x.md"') ? 1 : 0));
console.log("BASE_BADGE=" + (h.includes('<span class="chip">归档回退</span>') ? 1 : 0));
const hc = refLines(X);
console.log("CREPO=" + (hc.includes('class="refline t-fwd is-dead"') &&
  hc.includes('title="文件在仓库根下, 导航页不代理原文"') ? 1 : 0));
console.log("CBASE=" + (hc.includes('href="/memory-bank/testing/x.md"') ? 1 : 0));
"""
    got = dict(ln.split("=", 1) for ln in _node_rel_probe(tmp_path, body))
    assert got["REPO_DIV"] == "1" and got["REPO_NOLINK"] == "1", "repo 态不得给 href (导航页静态路由不代理)"
    assert got["REPO_TITLE"] == "1" and got["REPO_BADGE"] == "1", "repo 行缺「仓库根」角标 / title"
    assert got["BASE_LINK"] == "1" and got["BASE_BADGE"] == "1", "basename 行应可点 + 「归档回退」角标"
    assert got["CREPO"] == "1" and got["CBASE"] == "1", "控制台 reflineHTML 的 repo / basename 口径漂移"


def test_steps_one_step_and_same_topic_cap_edge(tmp_path) -> None:
    """边界态 (D9/D10, 评审 F8): 1 步档案照常出「步骤 0/1」(未完成) 与 1/1 (done);
    恰 14 条同专题不出展开按钮, 第 15 条才出「同专题还有 1 件 · 展开」。"""
    body = r"""
const ONE = { form: "task", link: "tasks/o.yaml", title: "o", topic: "to", status: "Open", stamp: "26-10-01-1000",
  targets: [], refs: [], "task-steps": [{ id: "s1", state: "open", updated: "", evidence: "" }],
  "task-hold": "", "task-provisional": false, "task-events": 0 };
const ONE_DONE = Object.assign({}, ONE, {"task-steps": [{ id: "s1", state: "done", updated: "", evidence: "" }]});
console.log("STEP01=" + (stepsBlock(ONE).includes("步骤 <b>0</b>/1") ? 1 : 0));
console.log("STEP11=" + (stepsBlock(ONE_DONE).includes("步骤 <b>1</b>/1") ? 1 : 0));
const C = { form: "plan", link: "plans/c.html", title: "c", topic: "tcap", status: "Open", stamp: "26-10-01-1000",
  targets: [], refs: [] };
const cap = [C];
for (let n = 1; n <= 14; n++) {
  cap.push({ form: "issue", link: "issues/c" + n + ".html", title: "c" + n, topic: "tcap", status: "Done",
    stamp: "26-09-" + String(10 + n) + "-1000", targets: [], refs: [] });
}
DATA = { items: cap, ext: {} }; byLink = new Map(cap.map(i => [i.link, i]));
const h14 = relListHTML(relModel(C));
console.log("CAP14_ROWS=" + (h14.split('class="rel t-same"').length - 1));
console.log("CAP14_NOMORE=" + (h14.includes("relmore") ? 0 : 1));
cap.push({ form: "issue", link: "issues/c15.html", title: "c15", topic: "tcap", status: "Done",
  stamp: "26-09-30-1000", targets: [], refs: [] });
DATA.items = cap; byLink = new Map(cap.map(i => [i.link, i]));
console.log("CAP15_MORE=" + (relListHTML(relModel(C)).includes("同专题还有 1 件 · 展开") ? 1 : 0));
"""
    got = dict(ln.split("=", 1) for ln in _node_rel_probe(tmp_path, body))
    assert got["STEP01"] == "1" and got["STEP11"] == "1", "1 步档案进度行应照常出 (0/1 与 1/1)"
    assert got["CAP14_ROWS"] == "14" and got["CAP14_NOMORE"] == "1", "恰 14 条同专题不得出展开按钮"
    assert got["CAP15_MORE"] == "1", "第 15 条同专题应出「同专题还有 1 件 · 展开」"


def test_hold_truncation_expand_and_escape(tmp_path) -> None:
    """hold 一行可展开 (计划 §3.3, 评审 F9): >60 字 hold 折「…」+「展开」; S.relEv 键 link::hold 展开后
    露全文 +「收起」; hold 文本同样走 esc (含 < > 不裸露)。"""
    body = r"""
const HOLD = "H".repeat(60) + "<b>ZZ</b>";
const H = Object.assign({}, B, {"task-hold": HOLD});
const h1 = stepsBlock(H);
console.log("H_CLOSED=" + (h1.includes("H".repeat(60) + "…") && h1.includes('class="evmore">展开<') ? 1 : 0));
console.log("H_HIDDEN=" + (h1.includes("ZZ") ? 0 : 1));
console.log("H_KEY=" + (h1.includes('data-evk="tasks/a.yaml::hold"') ? 1 : 0));
S.relEv.add("tasks/a.yaml::hold");
const h2 = stepsBlock(H);
console.log("H_OPEN=" + (h2.includes("H".repeat(60)) && h2.includes("收起") ? 1 : 0));
console.log("H_ESC=" + (h2.includes("&lt;b&gt;ZZ&lt;/b&gt;") && !h2.includes("<b>ZZ</b>") ? 1 : 0));
"""
    got = dict(ln.split("=", 1) for ln in _node_rel_probe(tmp_path, body))
    assert got["H_CLOSED"] == "1" and got["H_KEY"] == "1", "超长 hold 应折「…」+「展开」且可点键为 link::hold"
    assert got["H_HIDDEN"] == "1", "折叠态不得露出超过 60 字的尾巴"
    assert got["H_OPEN"] == "1", "S.relEv 记 link::hold 后应露全文 +「收起」"
    assert got["H_ESC"] == "1", "hold 文本未走 esc (XSS 口子)"
