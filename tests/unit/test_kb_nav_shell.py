"""test_kb_nav_shell 测试计划: kb.nav 导航页守阵 (计划 memory-bank/plans/26-10-04-0952-plan-kb-nav-page.html §06)。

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

- test_shell_has_three_views_and_switcher: 壳含三视图容器 (v-ledger / v-console / v-cards) 与 data-view 切换控件
- test_shell_is_dark: 壳含 color-scheme: dark
- test_shell_no_external_resources: 壳无 http(s) 外链 src/href 资源引用 (属性锚定, 注释/文案不受影响)
- test_ledger_status_column_between_form_and_title: 台账列序 # 时间戳 形态 状态 类型 标题 专题 链 (表头与共用行模板 ledgerCells 同步)
- test_status_badge_colors_distinguishable: 状态徽章文字色写在 .chip.st-* 上 (不被同特异性的 .chip --dim 盖掉) + Open/Done 底色 alpha 必须不同 (同亮度令牌只能靠明度拉开) + 控制台 .rs 与台账同口径 + 出局态无底
- test_topbar_surface_is_left_at_paper: 顶栏底色必须留在 --paper (2026-10-05 用户撤销了顶栏配色改动; 改了即越界, 先问用户)
- test_ledger_thead_surface_distinguishable: 列标题行底色不得借回 --bg / --paper / --paper-2 + 与数据行 (--bg) 和工具栏 (--paper) 两面最大通道差均 >= 24 + 表头文字对比度 >= 4.5:1 + 置顶专区表头与主表表头同一枚令牌 + 专区表头与置顶行**合成色**最大通道差 >= 24
- test_status_filter_not_reseeded_every_poll: derive() 对状态候选只自动入选一次 (statusSeeded 闸门在前), 30s 轮询不得盖回用户取消的选择
- test_shell_has_filter_persistence: 筛选器持久化骨架 (FILTERS_KEY + 存/读/还原三函数 + boot 装载一次 + 输入框/下拉回填初值)
- test_filter_state_not_reseeded_on_poll: derive() 不得读写筛选器持久化 (与 pin 同源: 轮询不得洗掉用户筛选)
- test_restore_filters_seeds_known_statuses: 还原筛选器时已知状态 (KNOWN_ST) 先并入 statusSeeded 台账 (否则刷新后首轮 derive 把取消的已知状态加回)
- test_filter_mutations_persist: 各筛选入口 (台账四组 / 排序 / 双搜索 / 卡片三组) 均落盘, 少一处即该筛选刷新后仍旧重置
- test_ledger_sort_has_updated_default: 排序新增「更新时间」档且为默认 (updated option 置顶 / S.sort 出厂默认 updated / SORT_KEYS 含 updated+stamp / cmp 有 updated 比较器 / ledgerCells cellStamp 跟随排序档; 2026-11-10 用户要求)
- test_shell_has_pin_zone_and_ctxmenu: 置顶骨架在位 (#pinZone / #ctxMenu / PINS_KEY / contextmenu 监听)
- test_pin_state_not_reseeded_by_derive: derive() 不碰 pins; S.pins = loadPins() 全壳唯一 (轮询不得洗掉 pin)
- test_pinned_rendered_in_both_zones: 同一份 pin 状态被专区渲染 (pinZoneItems) 与共用行模板 (isPinned) 双处消费
- test_pin_zone_reuses_ledger_columns: 置顶专区与主表**同栏** —— 列定义单点 (全壳仅一处表头) + 克隆主表 thead + 共用 ledgerCells
- test_pin_icon_is_inline_svg_no_emoji: 图钉为内联 SVG (无外链图标库), 且壳内无 emoji 图钉字符 (code-style)
- test_shell_has_hidden_zone_and_toggle: 隐藏骨架在位 (HIDDEN_KEY / #hidZone / #hidBtn / boot 装载一次 / 右键「隐藏条目」入口 / 全部恢复 / 开关切 S.showHidden)
- test_hidden_state_not_reseeded_by_derive: derive() 对隐藏状态只读不写; S.hidden = loadHidden() 全壳唯一
- test_hidden_items_excluded_from_views: 隐藏条目从主表筛选 (aFiltered)、分组 (derive)、统计带 (renderConsole) 与置顶专区 (pinZoneItems) 退场, 只进隐藏区 (hiddenZoneItems)
- test_hidden_zone_reuses_ledger_columns_and_inline_svg: 隐藏区克隆主表 thead + 复用 ledgerCells (hidMark); 恢复按钮为内联 SVG
- test_log_filters_polling: 精简 log —— /api/data 轮询与壳加载成功不上屏; 错误与静态映射请求留痕
- test_shell_has_pull_button: 壳含拉取按钮 + POST /api/pull + CSRF 自定义头 + 静态/file 模式隐藏; doPull 成功刷新 / 失败提示
- test_shell_has_graph_component: 抽屉关系图挂载点 #dGraph + 全屏层 #gStage/#gsHost + 组件本地引用 + renderDrawer 调用挂载 + Esc 链最高档先收全屏层
- test_graph_state_survives_poll_remount: 图档位 (scope/steps/showFrag) 提到壳侧 S.graph, 挂载回填 + onState 回存 + applyData 重挂全屏层 (轮询不得洗掉用户选的档位)
- test_graph_component_is_dependency_free: nav_graph.js 零依赖 (无 import/require/fetch、无 http(s) 资源、只暴露 window.MBGraph)
- test_shell_has_multiselect_state_and_gestures: 多选会话态 (S.multi/multiAnchor 不进持久化 / derive 不碰) + 主表与置顶区 Ctrl/Shift 手势排在改 S.sel 之前 + 普通单击不清多选
- test_shell_has_working_zone_and_inline_svg: 正在处理区骨架 (#workZone 位于 pinZone 与主表之间 / WORKING_KEY+WORKING_COLLAPSE_KEY / 闪电 WORKING_SVG 内联 SVG 非 emoji 非外链 / 标题「处理中 · WORKING (n)」/ 克隆主表 thead + 复用 ledgerCells)
- test_working_state_not_reseeded_by_derive: working 装载点全壳唯一且只在 boot (loadWorking/loadWorkingCollapsed 各一次), derive() 只调 pruneTerminalWorking 不 loadWorking / 不新增成员 (30s 轮询不重播种黄金法则)
- test_terminal_working_pruned_strictly: pruneTerminalWorking 仅对 Done/Dropped/Superseded 三词严格删除并落盘, 无状态 (NO_ST) 与其他状态不删, 以 link 为键, 状态改回不回区 (node 回放真实 JS)
- test_pin_and_working_zones_independent: pin 与 working 两份状态独立 (同件可同时在两区, 取消一处不影响另一处; node 回放真实 JS)
- test_hidden_items_excluded_from_working_zone: 隐藏件被 workingZoneItems() 与主表 wip 标识双重挡掉 (隐藏 = 从所有内容视图退场)
- test_working_text_color_whole_row: 主表 wip 行走文字色通道 (整行文字 --amber), 不占 sel/msel 的左条 + 底色通道, 选中后工作态仍可见; 语义 chip / 图钉按钮不染; 无 --warn
- test_plan_template_hooks_present: §08 三向模板静态钩子在位 (data-tpl a/b/c 页签 + tplDrawer 容器 + data-ctx 当前件 + data-act/data-ev 点击钩子), 模板改断先红 (计划 26-12-18-2043)
- test_merged_relation_and_steps_single_point: 单点口径守阵 —— renderDrawer/refLines 都调 relModel, stepsDrawerHTML/stepsConsoleHTML 都调 stepsBlock (评审 F2/F4)
- test_rel_toggle_delegation_wires_both_views_with_scroll_keep: #dBody/#sbody 各挂一 relToggleClick 委托, 顺序 先读 scrollTop → 重渲染 → 回填 (评审 F3)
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

from kb_nav_support import (
    ISSUE_HTML,
    PLAN_HTML,
    ROOT,
    SHELL,
    TASK_MD,
    _get,
    _rule,
    _shell_css,
    _shell_fn,
    _stub_mb,
    nav_port,
    nav_server,
)

# node 探针超时 (同 test_kb_nav_interaction.py 口径): UTF-8 + replace + 60s, 防子进程卡在写管道。
NODE_PROBE_TIMEOUT = 60


def _hex_token(css: str, name: str) -> tuple[int, int, int]:
    m = re.search(re.escape(name) + r"\s*:\s*#([0-9a-fA-F]{6})", css)
    assert m, f"令牌 {name} 不见了 (或不再是 6 位 hex, 本守阵只认 hex)"
    h = m.group(1)
    return (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16))


def _bg_token(body: str) -> str:
    m = re.search(r"background:\s*var\((--[a-z0-9-]+)\)", body)
    assert m, f"background 不是显式令牌 (解析不了就守不住): {body!r}"
    return m.group(1)


def _color_token(body: str) -> str:
    m = re.search(r"[^-]color:\s*var\((--[a-z0-9-]+)\)", body)
    assert m, f"没写 color 令牌 (解析不了就守不住): {body!r}"
    return m.group(1)


def _max_channel_diff(a: tuple[int, int, int], b: tuple[int, int, int]) -> int:
    return max(abs(a[i] - b[i]) for i in range(3))


def _rel_lum(c: tuple[int, int, int]) -> float:
    def f(v: int) -> float:
        v /= 255
        return v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055)**2.4

    r, g, b = (f(x) for x in c)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def _contrast(a: tuple[int, int, int], b: tuple[int, int, int]) -> float:
    la, lb = _rel_lum(a), _rel_lum(b)
    hi, lo = max(la, lb), min(la, lb)
    return (hi + 0.05) / (lo + 0.05)


def test_shell_has_three_views_and_switcher() -> None:
    text = SHELL.read_text(encoding="utf-8")
    for view in ("ledger", "console", "cards"):
        assert f'id="v-{view}"' in text, f"缺视图容器 v-{view} (三视图并存是用户拍板, 丢一个即回归)"
        assert f'data-view="{view}"' in text, f"缺 {view} 的切换控件"
    assert text.count('class="view') >= 3, "三视图容器应各自独立成 section (切换零重建)"


def test_shell_is_dark() -> None:
    assert "color-scheme: dark" in SHELL.read_text(encoding="utf-8"), "壳必须 dark 口径 (conventions/webui.md)"


def test_shell_no_external_resources() -> None:
    """本地工具不得依赖网络: 锚定**资源属性** (src/href = http...) 判定, 注释与文案里提到 URL 不算。"""
    text = SHELL.read_text(encoding="utf-8")
    external = re.findall(r"""(?:\ssrc|\shref)\s*=\s*["']https?://[^"']*""", text)
    assert not external, f"壳里出现外链资源引用 (本地工具禁止网络依赖): {external[:5]}"


def test_ledger_status_column_between_form_and_title() -> None:
    """台账列序 (用户 2026-10-04 定调): 状态挨着形态、在标题左侧 —— 塞到专题右边要横向拖
    才能看见, 等于没有。表头与**共用行模板** ledgerCells 必须同步改: 只改一头会让整行数据
    错位一列 (主表与置顶专区共用 ledgerCells, 栏序单点即在此)。"""
    text = SHELL.read_text(encoding="utf-8")

    head = re.search(r"<thead><tr>(.*?)</tr></thead>", text, re.S)
    assert head, "台账表头不见了? 表格结构搬家要同步本守阵"
    cols = [c.strip() for c in re.findall(r"<th[^>]*>([^<]*)</th>", head.group(1))]
    assert cols[:3] == ["#", "时间戳", "形态"], f"前三列变了: {cols}"
    assert cols.index("状态") == cols.index("形态") + 1, f"状态列必须在形态右侧: {cols}"
    assert cols.index("状态") < cols.index("标题"), f"状态列必须在标题左侧: {cols}"

    body = re.search(r'<tbody id="aRows">', text)
    assert body, "台账行容器不见了"
    row = re.search(r"function ledgerCells\(.*?\) \{(.*?)\n\}", text, re.S)
    assert row, "行模板 (ledgerCells) 不见了? 渲染方式变了要同步本守阵"
    cells = re.findall(r'<td class="([a-z-]+)"', row.group(1))
    assert cells == ["idx", "stamp", "formc", "statc", "typec", "title-cell", "topic", "refs"], f"行模板列序漂移: {cells}"


def test_status_badge_colors_distinguishable() -> None:
    """状态徽章 (台账 .chip.st-* / 控制台 .rs.st-*) 的底色与文字色必须一眼可分 ——
    2026-10-05 用户报「open/done 状态底色相近, 需要优化」。两条红线:

    1. **文字色必须落在 `.chip.st-*` 上**: 它与 `.chip { color: var(--dim) }` 同特异性 (0,1,0),
       而后者在壳里写得更靠后 —— 只靠 `.st-*` 那条会被盖掉 (改前实测五个状态 chip 文字全成
       --dim 灰, 状态色白给, 与 kb.pit show layout-css-fit-content-min-width-100-min-width-0「例外色别靠书写顺序赢」同源)。
    2. **Open 与 Done 的底色不能同透明度**: cyan / green 两个令牌亮度几乎相同, 同样 12% 时实测
       底色 #16272b vs #1b2624, 肉眼不可分 —— 只换色相没用, 必须靠明度 (alpha) 拉开;
       方向固定: Open (待关注) 比 Done (已收口) 实, Done 比出局态 (无底) 实。
    """
    css = _shell_css()

    def rule(sel: str) -> str:
        return _rule(css, sel)

    def alpha(body: str) -> float | None:
        m = re.search(r"background:\s*rgba\(\s*[\d.]+\s*,\s*[\d.]+\s*,\s*[\d.]+\s*,\s*([\d.]+)\s*\)", body)
        return float(m.group(1)) if m else None

    for st in ("Open", "InProgress", "Done"):
        body = rule(f".chip.st-{st}")
        assert "color:" in body, (f".chip.st-{st} 没写 color —— 会被同特异性的 .chip{{color:var(--dim)}} 盖掉, 状态色白给")
        assert alpha(body) is not None, f".chip.st-{st} 的底色不是显式 rgba: {body!r}"

    a_open, a_done = alpha(rule(".chip.st-Open")), alpha(rule(".chip.st-Done"))
    assert a_open != a_done, (
        f"Open / Done 底色用了同一个透明度 ({a_open}) —— cyan 与 green 令牌亮度几乎相同, "
        "暗底上只换色相分不出来, 必须靠明度 (alpha) 拉开"
    )
    assert a_open > a_done, f"Open (待关注) 应比 Done (已收口) 更实: {a_open} vs {a_done}"

    # 出局态一律无底, 靠文字色区分; 也保证 Done 的"有底"有对照物
    for sel in (".chip.st-Dropped", ".rs.st-Dropped"):
        assert "background: transparent" in rule(sel), f"{sel} 应为无底 (出局态)"

    # 控制台状态条与台账 chip 同一套口径: 只定底, 透明度逐档对齐 (文字色由 .st-* 给)
    for st in ("Open", "InProgress", "Done"):
        assert alpha(rule(f".rs.st-{st}")) == alpha(rule(f".chip.st-{st}")
                                                   ), (f"控制台 .rs.st-{st} 与台账 .chip.st-{st} 底色透明度不一致 —— 两视图状态口径必须同一套")


def test_topbar_surface_is_left_at_paper() -> None:
    """顶栏底色必须**留在 `--paper`** —— 这是用户 2026-10-05 拍板的现状, 不是待修项。

    来龙去脉: 用户当轮报的「标题栏颜色与其余部分难区分」经澄清指的是**台账列标题行** (见下一条),
    排查途中我先误认成顶栏并改了一版 (底色换专用令牌 + 下缘 cyan 缝), 澄清后用户明确要求撤销。
    撤销 ≠ 缺陷消失 —— 实测事实是: 顶栏与台账左侧栏 / 工具栏逐通道差 **0** (三处共用 `--paper`),
    与表格区 `--bg` 只差 **7**, 按判据 (<20 即"分不出") 两条都不合格。用户知情后仍选择保持原样
    (范围守恒), 所以本条**反着守**: 顶栏底色一旦不再是 `--paper`, 就说明有人又"顺手"改了,
    先停下来问用户, 别自己决定。真要修时的口径见 kb.pit show layout-css-fit-content-min-width-100-min-width-0 同名条。
    """
    body = _rule(_shell_css(), ".topbar")
    assert _bg_token(body) == "--paper", (
        f"顶栏底色不再是 --paper ({_bg_token(body)}) —— 2026-10-05 用户明确要求撤销顶栏配色改动、"
        "保持与侧栏 / 工具栏同色的现状。要改先问用户 (口径见 kb.pit show layout-css-fit-content-min-width-100-min-width-0)"
    )


def test_ledger_thead_surface_distinguishable() -> None:
    """台账**列标题行** (时间戳 / 形态 / 状态 / 标题 …) 的底色必须与相邻两面都拉开可测的明度差
    —— 2026-10-05 用户报「kb.nav 标题栏颜色与其余部分难区分」(经澄清 = 这一行列头, 不是顶栏)。

    改前实测 (headless 截元素图取众数填充色): 列头 #0e1114 与数据行**逐通道差 0** (两处都是
    --bg), 与紧挨其上的 .toolbar (--paper) 只差 7 —— 按判据 (<20 即"分不出") 两条都不合格,
    列头读不出"这是一行表头", 只剩一条 hairline。

    四条红线:
    1. 底色不许再用 --bg / --paper / --paper-2 —— --bg 是数据行本身, --paper-2 与数据行只差 16;
    2. 与数据行 (--bg) 最大通道差 >= 24;
    3. 与工具栏 (--paper) 最大通道差 >= 24 —— 只满足第 2 条的话列头会看着像工具栏的延伸
       (--paper-3 正是这种: 与数据行 26 过线, 与工具栏只有 19 ⇒ "几乎一样但不是");
    4. 表头文字在表头底色上的对比度 >= 4.5:1 —— 底色一抬, 原 --faint 就从 4.09:1 掉到 2.97:1;
    5. 置顶专区表头 (克隆主表 thead 的那张) 必须与主表表头**同一枚令牌** —— 两个同款表头长得
       不一样, 比两个都不明显更糟;
    6. 置顶专区表头还必须与**置顶行**拉开 >= 24 —— 置顶行是"淡 cyan 叠在专区底上"的**合成色**
       (`rgba(86,200,215,.05)` over `.pinzone` 的 `--paper-2`), 不是令牌, 所以本守阵**真算一遍**
       合成结果再比。这是本页最难的一对: 专区底 (--paper-2) 与置顶行只差 9, 表头能用的明度空间
       被两头挤住 —— 2026-10-05 首次修完只有 14, 把 --chrome 从 #232e3b 抬到 #2b3947 才到 26。
    """
    css = _shell_css()

    body = _rule(css, "#v-ledger thead th")
    tok = _bg_token(body)
    assert tok not in ("--bg", "--paper", "--paper-2"), (f"列标题行又借回 {tok} 了 —— 它离数据行 / 工具栏太近, 借了就读不出是表头")

    c = _hex_token(css, tok)
    for other in ("--bg", "--paper"):
        c_other = _hex_token(css, other)
        d = _max_channel_diff(c, c_other)
        assert d >= 24, (f"列标题行底色 {tok}{c} 与 {other}{c_other} 的最大通道差只有 {d} (<24)")

    # 文字色必须跟着底色一起抬 (10px 大字距标签, 4.5:1 是 WCAG AA 正文下限)
    col_tok = _color_token(body)
    ratio = _contrast(_hex_token(css, col_tok), c)
    assert ratio >= 4.5, (f"列标题行文字 ({col_tok}) 在表头底色 {tok} 上对比度只有 {ratio:.2f}:1 (<4.5) —— "
                          "底色抬起来后原来的 --faint 就看不见了")

    # 置顶专区表头 = 主表表头同一枚令牌 (专区表头是克隆主表 thead 来的, 两处必须长得一样)
    pin_tok = _bg_token(_rule(css, "#v-ledger .pinzone thead th"))
    assert pin_tok == tok, (f"置顶专区表头底色 ({pin_tok}) 与主表表头 ({tok}) 不一致 —— 两个同款表头长得不一样"
                            "比两个都不明显更糟")

    # 专区表头 vs **置顶行**: 置顶行是合成色 (淡 cyan 叠在专区底上), 必须真算合成再比
    pz_bg = _hex_token(css, _bg_token(_rule(css, ".pinzone")))
    m = re.search(
        r"background:\s*rgba\(\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)\s*,\s*([\d.]+)\s*\)",
        _rule(css, "#v-ledger tbody tr.pin-row"),
    )
    assert m, "置顶行底色不再是显式 rgba? 合成色算不出来, 同步本守阵"
    a = float(m.group(4))
    pin_row = tuple(round(a * int(m.group(i)) + (1 - a) * pz_bg[i - 1]) for i in (1, 2, 3))
    d_pin = _max_channel_diff(c, pin_row)  # type: ignore[arg-type]
    assert d_pin >= 24, (
        f"置顶专区表头底色 {tok}{c} 与置顶行合成色 {pin_row} 的最大通道差只有 {d_pin} (<24) —— "
        "表头压不住置顶行的淡 cyan 底, 行滚到它下面就读不出表头还在"
    )


def test_status_filter_not_reseeded_every_poll() -> None:
    """状态候选值不定长, derive() 每轮数据都得扫一遍补新值 —— 但**只许自动入选一次**:
    每 30s 轮询都把数据里存在的状态 add 回 S.aStatuses / S.cStatuses, 用户刚取消的状态
    就被盖回来, 表现是「状态筛选器隔一会儿自己重置」(2026-10-04 用户报; 形态 / issue 类型
    是定长常量数组、不进这条派生逻辑, 所以只有状态中招)。"""
    text = SHELL.read_text(encoding="utf-8")
    block = re.search(r"function derive\(\) \{(.*?)\n\}", text, re.S)
    assert block, "derive() 不见了? 数据派生逻辑搬家要同步本守阵"
    body = block.group(1)

    guard = "if (statusSeeded.has(s)) continue;"
    assert guard in body, "缺少 statusSeeded 闸门: 状态会被每轮轮询无条件 add 回选中集合"
    assert "S.aStatuses.add(s)" in body and "S.cStatuses.add(s)" in body, "自动入选逻辑不见了"
    assert body.index(guard) < body.index("S.aStatuses.add(s)"), "闸门必须排在自动入选之前"
    assert body.count("statusSeeded.add(s)") == 1, "入选记账只能落一处, 多处会让闸门失效"


def test_shell_has_filter_persistence() -> None:
    """筛选器必须落 localStorage (2026-10-05 用户报「每次刷新重置」): 存储键 + 存/读/还原三函数
    齐备, boot() 调 restoreFilters() 装载一次, 且把受控控件 (搜索框 / 排序下拉) 回填初值 ——
    状态还原了但控件还显示默认值, 用户会当成"没生效"。"""
    text = SHELL.read_text(encoding="utf-8")
    assert 'const FILTERS_KEY = "mb-nav-filters"' in text, "缺筛选器存储键常量"
    for fn in ("function saveFilters()", "function loadFilters()", "function restoreFilters()"):
        assert fn in text, f"缺筛选器持久化函数: {fn}"
    boot = re.search(r"function boot\(\) \{(.*?)\n\}", text, re.S)
    assert boot, "boot() 不见了? 装载逻辑搬家要同步本守阵"
    body = boot.group(1)
    assert "restoreFilters();" in body, "boot() 必须装载一次筛选器状态 (否则刷新回默认)"
    assert '$("gq").value = S.q' in body and '$("sort").value = S.sort' in body, "boot() 必须回填受控控件初值"


def test_filter_state_not_reseeded_on_poll() -> None:
    """与 pin 同源 (坑 kb.pit show poll-reseed-filter-2026-10-04-kb-nav): derive() 每 30s 跑一次, 绝不能读回
    localStorage / 重播筛选器默认 / 回写持久化 —— 否则轮询会把用户刚改的筛选洗掉。"""
    text = SHELL.read_text(encoding="utf-8")
    block = re.search(r"function derive\(\) \{(.*?)\n\}", text, re.S)
    assert block, "derive() 不见了? 数据派生逻辑搬家要同步本守阵"
    body = block.group(1)
    for forbidden in ("loadFilters", "restoreFilters", "saveFilters"):
        assert forbidden not in body, f"derive() 里出现 {forbidden}: 30s 轮询会与用户筛选打架"


def test_restore_filters_seeds_known_statuses() -> None:
    """还原筛选器时, 已知状态 (KNOWN_ST) 必须先计入 statusSeeded 台账 —— 否则首轮 derive()
    会把用户取消过的已知状态又 add 回来, 「刷新即重置」的根因就藏在这里 (与 3' 同源)。"""
    text = SHELL.read_text(encoding="utf-8")
    block = re.search(r"function restoreFilters\(\) \{(.*?)\n\}", text, re.S)
    assert block, "restoreFilters() 不见了? 持久化还原逻辑搬家要同步本守阵"
    body = block.group(1)
    assert "statusSeeded" in body and "KNOWN_ST" in body, "还原时必须把 KNOWN_ST 并入 statusSeeded 台账"


def test_filter_mutations_persist() -> None:
    """每个改筛选的入口都要落盘: 少一处 = 该筛选器刷新后仍旧重置 (用户报的就是这个)。
    台账四组筛选 (形态/状态/类型/关联) 是核心, 排序 / 双搜索 / 卡片三组一并守。"""
    text = SHELL.read_text(encoding="utf-8")
    for set_name in ("aForms", "aStatuses", "aTypes"):
        assert re.search(r"toggleSet\(S\." + set_name + r", v\); saveFilters\(\);", text), \
            f"台账 {set_name} 筛选落盘缺失"
    assert "S.aChain = !S.aChain; saveFilters();" in text, "台账「关联」筛选落盘缺失"
    assert text.count("saveFilters();") >= 12, \
        f"筛选落盘点偏少 (期望 >=12): {text.count('saveFilters();')}"


def test_ledger_sort_has_updated_default() -> None:
    """排序档 (2026-11-10 用户要求): 台账必须有「更新时间」档且为默认 —— option 置顶、
    S.sort 出厂默认 updated、SORT_KEYS 含 updated (否则 localStorage 里的 updated 存档会被
    还原校验拒掉)、cmp 表有 updated 比较器。只加 option 不改默认 = 「默认更新时间」落空;
    旧值 stamp 必须仍在 SORT_KEYS 与 option 里 (老用户已存偏好不得失效)。"""
    text = SHELL.read_text(encoding="utf-8")
    sel = re.search(r'<select id="sort">(.*?)</select>', text, re.S)
    assert sel, "排序下拉不见了? 控件搬家要同步本守阵"
    at_updated = sel.group(1).find('value="updated"')
    at_stamp = sel.group(1).find('value="stamp"')
    assert at_updated >= 0 and at_stamp >= 0, "缺 updated / stamp 档 (旧值 stamp 必须保留, 老用户存档兼容)"
    assert at_updated < at_stamp, "updated (更新时间) 必须是第一档"
    keys = re.search(r"const SORT_KEYS = \[(.*?)\]", text, re.S)
    assert keys and '"updated"' in keys.group(1) and '"stamp"' in keys.group(1), \
        "SORT_KEYS 必须同时含 updated 与 stamp (还原校验按它放行 localStorage 存档)"
    assert 'sort: "updated"' in text, "S.sort 出厂默认必须是 updated (用户要求默认更新时间)"
    cmp = re.search(r"const cmp = \{(.*?)\}\[S\.sort\]", text, re.S)
    assert cmp and "updated:" in cmp.group(1), "cmp 表必须有 updated 比较器"
    assert 'S.sort === "updated" ? (i["doc-updated"] || i.stamp) : i.stamp' in text, \
        "ledgerCells 的 cellStamp 必须跟随排序档 (更新时间序下时间戳列显 doc-updated, 否则列与排序对不上)"


def test_shell_has_pin_zone_and_ctxmenu() -> None:
    """置顶 (pin) 交互骨架: 专区容器 / 右键浮层 / 存储键 / contextmenu 监听 —— 缺任一即回归。"""
    text = SHELL.read_text(encoding="utf-8")
    assert 'id="pinZone"' in text, "缺置顶专区容器 #pinZone"
    assert 'id="ctxMenu"' in text, "缺右键菜单浮层 #ctxMenu"
    assert "PINS_KEY" in text, "缺 pin 存储键常量 (localStorage 落点)"
    assert "contextmenu" in text, "缺右键监听 (pin 的主入口之一)"


def test_pin_state_not_reseeded_by_derive() -> None:
    """pin 与「状态筛选器自动重置」同源风险: derive() 每 30s 跑一次, 绝不能碰 S.pins
    (坑档案 kb.pit show poll-reseed-filter-2026-10-04-kb-nav)。装载点必须全壳唯一, 且只在 boot() 发生。"""
    text = SHELL.read_text(encoding="utf-8")
    block = re.search(r"function derive\(\) \{(.*?)\n\}", text, re.S)
    assert block, "derive() 不见了? 数据派生逻辑搬家要同步本守阵"
    assert "pins" not in block.group(1), "derive() 里出现 pins: 30s 轮询会把用户 pin 洗掉"
    assert text.count("S.pins = loadPins()") == 1, "pin 装载点必须全壳唯一 (只在 boot 装载一次)"


def test_pinned_rendered_in_both_zones() -> None:
    """需求 3「pin 后同时显示在专区和非专区」: 同一份 pin 状态必须被两处消费 —— 专区渲染
    (pinZoneItems) 与**共用行模板** ledgerCells (isPinned)。只改一处 = 悄悄退化成单边显示。"""
    text = SHELL.read_text(encoding="utf-8")
    row = re.search(r"function ledgerCells\(.*?\) \{(.*?)\n\}", text, re.S)
    assert row, "行模板 (ledgerCells) 不见了? 渲染方式变了要同步本守阵"
    assert "isPinned(" in row.group(1), "行模板必须按 isPinned 渲染图钉 (非专区那一路)"

    zone = re.search(r"function renderPinZone\(\) \{(.*?)\n\}", text, re.S)
    assert zone, "renderPinZone() 不见了"
    assert "pinZoneItems(" in zone.group(1), "专区必须消费同一份 pin 状态 (双向显示)"


def test_pin_zone_reuses_ledger_columns() -> None:
    """置顶专区 = 与主表**同栏**的详细列表 (2026-10-05 用户定调: 同主区域, 只置顶展示 + 强调)。
    栏对齐靠「列定义单点」结构性保证, 而非各写一份再对表: 全壳只许有一处表头 (主表), 专区在
    renderPinZone 里**克隆主表 thead**, 行单元格两处共用 ledgerCells。任一处另写一份列定义,
    两张表就会各按自身内容算宽而逐栏错位 (这正是本次要修的问题形态)。"""
    text = SHELL.read_text(encoding="utf-8")

    # 列定义单点: 全壳只有主表一处 <thead><tr> (专区克隆它, 不另写)
    assert text.count("<thead><tr>") == 1, "置顶专区另写了一份列定义 (表头不止一处), 两表会逐栏错位"

    # 行单元格共用: 主表模板与专区都调 ledgerCells
    main_row = re.search(r"list\.map\(\(i, n\) => `(.*?)`\)\.join", text, re.S)
    assert main_row and "ledgerCells(i, n)" in main_row.group(1), "主表行必须走共用 ledgerCells"

    zone = re.search(r"function renderPinZone\(\) \{(.*?)\n\}", text, re.S)
    assert zone, "renderPinZone() 不见了"
    body = zone.group(1)
    assert "ledgerCells(" in body, "置顶专区行必须复用 ledgerCells (同栏), 不能另写一套 <td>"
    assert "ledgerwrap thead" in body, "置顶专区必须克隆主表 thead (列宽同源), 而非另写一份列头"


def test_pin_icon_is_inline_svg_no_emoji() -> None:
    """图钉为内联 SVG (守 test_shell_no_external_resources: 无外链图标库); 且按 code-style
    口径, 代码/资源里禁止 emoji 图形符号。"""
    text = SHELL.read_text(encoding="utf-8")
    m = re.search(r"const PIN_SVG = '(.*?)';", text, re.S)
    assert m and "<svg" in m.group(1), "图钉必须是内联 SVG (PIN_SVG 常量)"
    for ch in ("\U0001F4CC", "\U0001F4CD"):  # 图钉 / 圆图钉 emoji
        assert ch not in text, f"壳里出现 emoji 图钉字符 (code-style 禁图形符号): {ch!r}"


def test_shell_has_hidden_zone_and_toggle() -> None:
    """隐藏 (hide) 交互骨架: 存储键 / 专区容器 / 工具栏开关 / 右键入口 / 恢复入口 / boot 装载一次
    —— 缺任一即回归。需求口径 (2026-10-06): 可选隐藏条目、专门隐藏区、点按钮才能查看、可移除、
    持久化落 localStorage。"""
    text = SHELL.read_text(encoding="utf-8")
    assert 'const HIDDEN_KEY = "mb-nav-hidden"' in text, "缺隐藏存储键常量 (localStorage 落点)"
    assert 'id="hidZone"' in text, "缺隐藏区容器 #hidZone"
    assert 'id="hidBtn"' in text, "缺工具栏隐藏区开关 #hidBtn"
    assert "data-restore-all" in text, "缺「全部恢复」入口"
    assert "isHidden(" in text and "toggleHide(" in text and "saveHidden(" in text, "缺隐藏判定 / 切换 / 落盘函数"

    boot = re.search(r"function boot\(\) \{(.*?)\n\}", text, re.S)
    assert boot and "S.hidden = loadHidden();" in boot.group(1), "boot() 必须装载一次隐藏状态 (否则刷新即丢)"

    ctx = re.search(r"function openCtx\(.*?\{(.*?)\n\}", text, re.S)
    assert ctx and 'data-act="hide"' in ctx.group(1), "右键菜单缺「隐藏条目」入口 (隐藏的主入口)"

    wire = re.search(r'\$\("hidBtn"\)\.addEventListener\("click"(.*?)\);', text, re.S)
    assert wire and "S.showHidden" in wire.group(1), "隐藏区开关必须切换 S.showHidden (点按钮才能查看)"


def test_hidden_state_not_reseeded_by_derive() -> None:
    """与 pin 同源 (坑 kb.pit show poll-reseed-filter-2026-10-04-kb-nav): derive() 每 30s 跑一次, 对隐藏状态
    只许**读** (isHidden 挡视图), 绝不许写 (saveHidden / 重播 loadHidden) —— 否则轮询会洗掉用户隐藏。
    装载点必须全壳唯一, 且只在 boot() 发生。"""
    text = SHELL.read_text(encoding="utf-8")
    block = re.search(r"function derive\(\) \{(.*?)\n\}", text, re.S)
    assert block, "derive() 不见了? 数据派生逻辑搬家要同步本守阵"
    body = block.group(1)
    for forbidden in ("saveHidden", "loadHidden", "S.hidden =", "S.showHidden"):
        assert forbidden not in body, f"derive() 里出现 {forbidden}: 30s 轮询会与用户隐藏打架"
    assert text.count("S.hidden = loadHidden()") == 1, "隐藏装载点必须全壳唯一 (只在 boot 装载一次)"


def test_hidden_items_excluded_from_views() -> None:
    """「隐藏」= 从所有内容视图退场, 只进隐藏区: 主表筛选 (aFiltered) / 数据分组 (derive,
    → 控制台频道与卡片墙) / 统计带 (renderConsole, DATA.counts 是服务端全量必须现算) /
    置顶专区 (pinZoneItems) 四处都要挡 —— 少挡一处 = 条目「藏了还在」。"""
    text = SHELL.read_text(encoding="utf-8")

    af = re.search(r"function aFiltered\(\) \{(.*?)\n\}", text, re.S)
    assert af and "!isHidden(i.link)" in af.group(1), "主表筛选未挡隐藏条目"

    dv = re.search(r"function derive\(\) \{(.*?)\n\}", text, re.S)
    assert dv and "isHidden(" in dv.group(1), "derive 分组未挡隐藏条目 (控制台 / 卡片墙会漏)"

    rc = re.search(r"function renderConsole\(\) \{(.*?)\n\}", text, re.S)
    assert rc and "isHidden(" in rc.group(1), "统计带未挡隐藏条目 (DATA.counts 是全量, 必须按可见条目现算)"

    pz = re.search(r"function pinZoneItems\(\) \{(.*?)\n\}", text, re.S)
    assert pz and "isHidden(" in pz.group(1), "置顶专区未挡隐藏条目 (隐藏中不该再出现在专区)"

    hz = re.search(r"function hiddenZoneItems\(\) \{(.*?)\n\}", text, re.S)
    assert hz and "byLink" in hz.group(1), "隐藏区渲染必须消费同一份隐藏状态"


def test_hidden_zone_reuses_ledger_columns_and_inline_svg() -> None:
    """隐藏区 = 置顶专区同构: 克隆主表 thead + 复用 ledgerCells (hidMark 路径), 不另写列定义
    (否则两表逐栏错位, 同 test_pin_zone_reuses_ledger_columns); 恢复按钮为内联 SVG (无外链图标库)。"""
    text = SHELL.read_text(encoding="utf-8")

    assert text.count("<thead><tr>") == 1, "隐藏区另写了一份列定义 (表头不止一处), 两表会逐栏错位"
    zone = re.search(r"function renderHiddenZone\(\) \{(.*?)\n\}", text, re.S)
    assert zone, "renderHiddenZone() 不见了"
    body = zone.group(1)
    assert "ledgerwrap thead" in body, "隐藏区必须克隆主表 thead (列宽同源), 而非另写一份列头"
    assert "ledgerCells(" in body and "hid-row" in body, "隐藏区行必须复用 ledgerCells (同栏)"

    m = re.search(r"const UNHIDE_SVG = '(.*?)';", text, re.S)
    assert m and "<svg" in m.group(1), "恢复按钮必须是内联 SVG (UNHIDE_SVG 常量)"
    for ch in ("\U0001F504", "\u27F2", "\u21B6"):  # 循环箭头 / 逆时针箭头类图形字符
        assert ch not in text, f"壳里出现图形字符充当恢复按钮 (code-style 禁图形符号): {ch!r}"


def test_shell_has_multiselect_state_and_gestures() -> None:
    """多选状态与手势 (计划 26-10-31-0143): S.multi/multiAnchor 纯会话态 (不进筛选器持久化,
    derive() 不碰 —— 同 pin 坑型, 30s 轮询不得洗掉选区); 主表与置顶专区两处 click 委托都要有
    Ctrl/Shift 分支, 且排在普通单击打开抽屉 **之前**; 普通单击只落锚点不动 S.multi (拍板 D3)。
    Shift 手势须挡原生文字选中 (2026-10-31 验收反馈): mousedown 期挡默认行为 (click 挡已晚)
    + click 分支内 preventDefault 双保险, 普通点击不挡 (标题照常可选中复制)。"""
    text = SHELL.read_text(encoding="utf-8")
    state = re.search(r"const S = \{(.*?)\n\};", text, re.S)
    assert state and "multi: []" in state.group(1) and "multiAnchor: null" in state.group(1), (
        "S 缺 multi/multiAnchor 会话态字段"
    )
    persist = re.search(r"function saveFilters\(\) \{(.*?)\n\}", text, re.S)
    assert persist and "multi" not in persist.group(1), "multi 混进筛选器持久化 = 刷新复活 + 违背会话态口径"
    derive = re.search(r"function derive\(\) \{(.*?)\n\}", text, re.S)
    assert derive and "multi" not in derive.group(1), "derive() 碰 multi = 30s 轮询把选区洗掉 (同 pin 坑)"

    main = re.search(r'\$\("aRows"\)\.addEventListener\("click", e => \{(.*?)\n  \}\);', text, re.S)
    assert main, "主表 click 委托不见了? 结构搬家要同步本守阵"
    m = main.group(1)
    assert "toggleMulti(tr.dataset.link)" in m and "shiftMulti(tr.dataset.link)" in m, "主表缺 Ctrl/Shift 多选手势"
    assert "toggleMulti(" in m and m.index("toggleMulti(") < m.index("openRowDetail("), (
        "多选手势必须排在普通单击打开抽屉之前 (Ctrl/Shift 早退, 不开抽屉; 普通单击走共用 openRowDetail)"
    )
    assert "S.multiAnchor = tr.dataset.link;" in m, "普通单击须落锚点 (auto-qb 键鼠衔接口径)"
    assert "S.multi = " not in m and "clearMulti" not in m, "普通单击不得清多选 (拍板 D3: 容易误触)"

    zone = re.search(r'\$\("pinZone"\)\.addEventListener\("click", e => \{(.*?)\n  \}\);', text, re.S)
    assert zone, "置顶专区 click 委托不见了"
    z = zone.group(1)
    assert "toggleMulti(row.dataset.link)" in z and "shiftMulti(row.dataset.link)" in z, (
        "置顶专区缺 Ctrl/Shift 多选手势 (拍板 D2: 置顶区纳入)"
    )

    guard = re.search(r'for \(const id of \["aRows", "pinZone"\]\) \{(.*?)\n  \}', text, re.S)
    assert guard and "e.shiftKey" in guard.group(1) and "e.preventDefault()" in guard.group(1), (
        "缺 mousedown 期 shift 守卫 (浏览器在 mousedown 就扩展原生选区, click 挡已晚 —— 2026-10-31 验收反馈)"
    )
    assert 'if (e.shiftKey) { e.preventDefault(); shiftMulti(tr.dataset.link); return; }' in m, (
        "主表 shift 分支缺 preventDefault (双保险)"
    )
    assert 'if (e.shiftKey) { e.preventDefault(); shiftMulti(row.dataset.link); return; }' in z, (
        "置顶区 shift 分支缺 preventDefault (双保险)"
    )


def test_log_filters_polling(nav_port: int, capsys) -> None:
    """精简 log (26-10-04 用户定调: log 数量不需要多): /api/data 是 30s 轮询、/ 是壳加载 ——
    成功时不上屏; 错误与其余请求 (如静态映射) 留痕, 常驻期间 stderr 可读。"""
    _get(nav_port, "/")
    _get(nav_port, "/api/data")
    _get(nav_port, "/memory-bank/tasks/26-10-01-0000-t1.md")
    _get(nav_port, "/nope")
    err = capsys.readouterr().err
    assert "GET /api/data" not in err, "/api/data 轮询成功必须被过滤, 否则常驻 log 被刷屏"
    assert "GET / HTTP/1.1" not in err, "壳加载成功不必留痕"
    assert "404" in err and "GET /nope" in err, "错误请求要留痕"
    assert "GET /memory-bank/tasks/26-10-01-0000-t1.md" in err, "静态映射请求要留痕"


def test_shell_has_pull_button() -> None:
    """拉取按钮: 顶栏控件 + POST /api/pull + CSRF 自定义头; 静态 / file 模式隐藏 (无服务端可拉);
    doPull 成功刷新数据、失败走提示浮层; 三态成功按 kind 切短文案 + 3000ms 复位 + nowrap/min-width 不换行不抖动 ——
    少任一处即功能缺失或退化 (26-11-26 三态可区分)。"""
    text = SHELL.read_text(encoding="utf-8")
    assert 'id="pullBtn"' in text, "缺拉取按钮 #pullBtn"
    assert '"/api/pull"' in text, "按钮必须请求 /api/pull"
    assert "PULL_HEADER" in text and '"X-Nav-Action"' in text, "缺 CSRF 自定义头常量"
    assert '$("pullBtn").hidden = true' in text, "静态 / file 模式必须隐藏拉取按钮"

    block = re.search(r"async function doPull\(\) \{(.*?)\n\}", text, re.S)
    assert block, "doPull() 不见了? 拉取交互搬家要同步本守阵"
    body = block.group(1)
    assert 'method: "POST"' in body, "拉取必须用 POST (GET 会被跨站 <img> 直接触发)"
    assert "refresh(" in body, "同步成功后必须刷新数据"
    assert "showError(" in body, "同步失败必须提示 (仅快进失败要让人看见原因)"
    # 26-11-26 D1/D7/D8/D12/D13: 三态可区分 + 不换行不抖动
    assert 'const PULL_OK_LABEL' in text, "缺三态文案映射表"
    for kind, label in (("up-to-date", "已是最新"), ("fast-forward", "已更新"), ("ahead-only", "本地领先")):
        assert '"%s": "%s"' % (kind, label) in text, "缺 %s → %s 映射" % (kind, label)
    assert "PULL_OK_LABEL[d.kind]" in body, "doPull 未按响应 kind 切文案 (三态仍不可区分)"
    assert "PULL_RESET_MS = 3000" in text and "PULL_RESET_MS" in body, "成功态时长非 3000ms"
    assert "btn._pullTimer" in body and "clearTimeout" in body, "连点未清旧 timer (复位会覆盖新反馈)"
    css = re.search(r"<style>(.*?)</style>", text, re.S).group(1)
    assert "white-space: nowrap" in css and ".pullbtn" in css, "按钮缺 nowrap (文案会换行)"
    assert "#pullLabel" in css and "min-width: 4em" in css, "标签缺 min-width (三态切换宽度跳变)"


def test_shell_has_graph_component() -> None:
    """抽屉关系图 (2026-11-07): 挂载点 / 全屏层 / 本地引用 / 挂载接线 / Esc 档位 —— 缺一处即退化。

    用户原话: 台账里只能看到认领链, 却"无法跳转查看这些文档的关联, 只能自己查找"。修法两层:
    1. 认领链改四态解析 (数据层), 2. 关系图给一条不离开页面的下钻路径 (这里守)。
    """
    text = SHELL.read_text(encoding="utf-8")
    assert 'id="dGraph"' in text, "抽屉缺关系图挂载点 #dGraph"
    assert 'id="gStage"' in text and 'id="gsHost"' in text, "缺全屏关系图层 (抽屉 420px 放不下全库泳道)"
    assert '<script src="nav_graph.js"></script>' in text, "缺组件引用 (本地相对路径; 外链会被 test_shell_no_external_resources 拦)"
    assert "MBGraph.mount" in text, "没调组件挂载单点"

    drawer = _shell_fn(text, "renderDrawer")
    assert "mountDrawerGraph(" in drawer, "renderDrawer 没挂图: 抽屉里那块永远是空的"
    assert text.index("closeGraphStage(); return;"
                     ) < text.index("hideError(); return;"), ("Esc 链里全屏层必须排在遮罩之前 (z-70 是全壳最高档, 否则 Esc 先收遮罩、图还盖在上面)")


def test_graph_component_is_dependency_free() -> None:
    """组件必须零依赖零请求 (守 test_shell_no_external_resources 的同一件事, 只是扩大到拆分后的文件):
    壳的静态导出件要 file:// 单文件可用, 引任何图形库 / 发任何请求都会同时破掉离线与守卫。"""
    js = (SHELL.parent / "nav_graph.js").read_text(encoding="utf-8")
    assert "window.MBGraph" in js, "组件没暴露挂载单点 window.MBGraph"
    for bad in ("http://", "https://"):
        assert bad not in js, f"组件里出现网络地址: {bad}"
    for bad in ("import ", "require(", "fetch(", "XMLHttpRequest"):
        assert bad not in js, f"组件必须零依赖零请求: 出现 {bad}"


def test_graph_state_survives_poll_remount() -> None:
    """抽屉每 30s 轮询都会重挂组件 (renderLedger → renderDrawer), 档位若只活在组件闭包里必然
    被洗回「局部 + 1 跳」—— 与 kb.pit show poll-reseed-filter-2026-10-04-kb-nav 同族坑, 而且肉眼极难发现
    (切一下档位, 半分钟后自己回去了)。守三处接缝: S.graph 落点 / 挂载时回填 / onState 回存。"""
    text = SHELL.read_text(encoding="utf-8")
    start = text.index("const S = {")
    body = text[start:text.index(chr(10) + "};", start)]
    assert "graph: { scope: " in body, "S 缺关系图档位落点 (轮询会洗掉用户选的档位)"
    for frag in ("scope", "steps", "showFrag"):
        assert frag in body, f"S.graph 缺字段: {frag}"

    mount = _shell_fn(text, "mountDrawerGraph")
    for frag in ("scope: S.graph.scope", "steps: S.graph.steps", "showFrag: S.graph.showFrag", "onState:"):
        assert frag in mount, f"抽屉挂载没回填 / 回存档位: {frag}"
    assert "S.graph.showFrag = st.showFrag" in mount, "showFrag 没回存 (碎片链开关会被轮询复位)"

    apply_ = _shell_fn(text, "applyData")
    assert "stageGraph.getState()" in apply_, "轮询后没重挂全屏层 (看到的还是上一轮快照)"
    assert "byLink.has(" in apply_, "重挂前没判焦点件还在不在 (被外部删掉会直接抛)"


# --------------------------------------------------------------------------- 正在处理区 (骨架 / 装载 / 终态剪除)
# 计划 memory-bank/plans/26-11-22-1742 (D1-D11); 与置顶区同构, 但成员手动加入 + 终态自动退出。
# 本文件守「结构与数据不变量」; 交互 (折叠 / 右键批量 / 移出按钮) 在 test_kb_nav_interaction.py。


def test_shell_has_working_zone_and_inline_svg() -> None:
    """正在处理区骨架 (计划 S1/D8/D11): #workZone 容器夹在置顶区与主表之间 (专区在置顶正下方);
    双存储键 WORKING_KEY / WORKING_COLLAPSE_KEY; 闪电为内联 SVG 常量 (非 emoji / 非外链图标库,
    守 test_shell_no_external_resources); 标题「处理中 · WORKING (n)」; 专区克隆主表 thead + 复用
    ledgerCells (同栏, 同 test_pin_zone_reuses_ledger_columns)。缺任一即回归。"""
    text = SHELL.read_text(encoding="utf-8")

    # 位置: pinZone < workZone < 主表 (.ledgerwrap) —— 专区在置顶正下方、主表之前
    at_pin = text.index('id="pinZone"')
    at_work = text.index('id="workZone"')
    at_ledger = text.index('class="ledgerwrap"')
    assert at_pin < at_work < at_ledger, "工作专区必须夹在置顶区与主表之间 (置顶正下方 / 主表之前)"

    # 存储键: 平行键, 不复用 mb-nav-pins
    assert 'const WORKING_KEY = "mb-nav-working"' in text, "缺工作集存储键 WORKING_KEY"
    assert 'const WORKING_COLLAPSE_KEY = "mb-nav-working-collapsed"' in text, "缺工作区折叠态存储键"
    assert 'const PINS_KEY = "mb-nav-pins"' in text, "pin 存储键不可被复用/改名——两份状态须独立"

    # 闪电: 内联 SVG 常量, 非 emoji / 非外链
    m = re.search(r"const WORKING_SVG = '(.*?)';", text, re.S)
    assert m and "<svg" in m.group(1) and "<path" in m.group(1), "闪电必须是内联 SVG (WORKING_SVG 常量)"
    assert "http" not in m.group(1), "闪电 SVG 不得含外链资源"
    for ch in ("\u26a1", "\U0001F4A1", "\U0001F525"):  # 闪电 / 灯泡 / 火 emoji
        assert ch not in text, f"壳里出现 emoji 闪电/图标 (code-style 禁图形符号): {ch!r}"

    # 标题 + 专区渲染
    assert "处理中 · WORKING <b>(" in text, "工作专区标题必须是「处理中 · WORKING (n)」"
    zone = re.search(r"function renderWorkingZone\(\) \{(.*?)\n\}", text, re.S)
    assert zone, "renderWorkingZone() 不见了? 渲染逻辑搬家要同步本守阵"
    z = zone.group(1)
    assert "ledgerwrap thead" in z, "工作专区必须克隆主表 thead (列宽同源), 而非另写列头"
    assert "ledgerCells(" in z, "工作专区行必须复用 ledgerCells (同栏)"
    assert "workingZoneItems(" in z, "专区必须消费同一份 working 状态"


def test_working_state_not_reseeded_by_derive() -> None:
    """working 与「状态筛选器自动重置 / pin 被洗」同源风险 (坑 kb.pit show poll-reseed-filter-2026-10-04-kb-nav):
    derive() 每 30s 跑一次, 绝不能 loadWorking / 重播默认值 / 新增成员 —— 否则用户主动加入的件
    被轮询洗掉, 或已被终态剪除的件被重新播种回来。装载点必须全壳唯一且只在 boot, derive() 末尾
    只调 pruneTerminalWorking() (只删不增)。"""
    text = SHELL.read_text(encoding="utf-8")

    # 装载点全壳唯一, 且都在 boot
    assert text.count("S.working = loadWorking()") == 1, "working 装载点必须全壳唯一 (只在 boot)"
    assert text.count("S.workingCollapsed = loadWorkingCollapsed()") == 1, "工作折叠态装载点必须全壳唯一"
    boot = re.search(r"function boot\(\) \{(.*?)\n\}", text, re.S)
    assert boot, "boot() 不见了? 装载逻辑搬家要同步本守阵"
    b = boot.group(1)
    assert "S.working = loadWorking();" in b and "S.workingCollapsed = loadWorkingCollapsed();" in b, (
        "boot() 必须装载 working 与折叠态各一次"
    )
    assert b.count("pruneTerminalWorking()") == 1, "boot() 装载后必须立刻剪一次终态 (S3/D4)"

    # derive() 只调 prune, 绝不装载 / 不新增成员
    dv = re.search(r"function derive\(\) \{(.*?)\n\}", text, re.S)
    assert dv, "derive() 不见了? 数据派生逻辑搬家要同步本守阵"
    d = dv.group(1)
    assert "pruneTerminalWorking()" in d, "derive() 末尾必须调 pruneTerminalWorking (终态退出)"
    # 剥注释再检: derive() 里有句注释写着「绝不 loadWorking」, 不做字面量会误报 (注释不是代码)
    code = re.sub(r"/\*.*?\*/", "", d, flags=re.S)
    code = re.sub(r"//[^\n]*", "", code)
    for forbidden in ("loadWorking", "loadWorkingCollapsed", "S.working =", "S.working.push", "S.working.unshift"):
        assert forbidden not in code, f"derive() 里出现 {forbidden}: 30s 轮询会洗掉/重播种用户工作集 (黄金法则)"


def test_terminal_working_pruned_strictly(tmp_path) -> None:
    """终态自动退出 (计划 S3 / 拍板 D2/D3/D4, 风险 §07): pruneTerminalWorking 只对 item.status
    严格等于 Done / Dropped / Superseded 三者的工作成员删除并落盘; 无状态 (NO_ST='(无状态)')
    与其它状态 (Open/In Progress) 不删; 以 link 为键 (与加入时同一编码); 状态改回不回区 (只删不增,
    不再重新入选) —— 这一条靠「剪除后再改状态、再剪一次仍不回区」回放实测。node 回放真实函数体。"""
    text = SHELL.read_text(encoding="utf-8")

    # 源码钉: 三词严格 + stOf + 只删 (filter) + 落盘 + 剪出选区
    assert 'const terminal = ["Done", "Dropped", "Superseded"]' in text, "终态词表必须是三词严格命中"
    fn = re.search(r"function pruneTerminalWorking\(\) \{(.*?)\n\}", text, re.S)
    assert fn, "pruneTerminalWorking() 不见了"
    body = fn.group(1)
    assert "stOf(it)" in body and "terminal.includes" in body, "须按 item.status (stOf) 严格命中终态词表"
    assert "S.working = S.working.filter" in body and "saveWorking()" in body, "删除须落盘 (永久移除, 非显示层过滤)"
    assert "S.multi = S.multi.filter" in body, "终态剪除须同步把件剪出多选 (与批量隐藏同款边界)"
    assert "NO_ST" in text, "缺无状态哨兵 (无状态不删的判据来源)"

    node = shutil.which("node")
    if not node:
        pytest.skip("node 不在 PATH (与仓库其余 JS 守阵同口径)")
    save_src = next((ln for ln in text.splitlines() if ln.startswith("function saveWorking()")), None)
    assert save_src, "saveWorking 单行定义不见了? 同步本守阵"
    store = {}
    probe = tmp_path / "prune_working_probe.js"
    probe.write_text(
        "const NO_ST = '(无状态)';\n"
        "const stOf = i => i.status || NO_ST;\n"
        "const items = {\n"
        "  'done.md': { link:'done.md', status:'Done' },\n"
        "  'drop.md': { link:'drop.md', status:'Dropped' },\n"
        "  'sup.md': { link:'sup.md', status:'Superseded' },\n"
        "  'open.md': { link:'open.md', status:'Open' },\n"
        "  'prog.md': { link:'prog.md', status:'In Progress' },\n"
        "  'nost.md': { link:'nost.md' },\n"
        "};\n"
        "const byLink = new Map(Object.entries(items));\n"
        "const store = " + json.dumps(store) + ";\n"
        "const localStorage = { getItem: k => (k in store ? store[k] : null), "
        "setItem: (k, v) => { store[k] = String(v); } };\n"
        "const S = { working:['done.md','drop.md','sup.md','open.md','prog.md','nost.md'],\n"
        "  multi:['done.md','open.md'] };\n"
        "function syncMultiChip() {}\n"
        "function saveWorking() { localStorage.setItem('mb-nav-working', JSON.stringify(S.working)); }\n"
        "function pruneTerminalWorking() {" + body + "\n}\n"
        "const snap = () => S.working.join(',') + '|' + S.multi.join(',') + '|' + "
        "(store['mb-nav-working'] || '');\n"
        "pruneTerminalWorking();\n"
        "console.log('after=' + snap());\n"
        "/* 状态改回不回区 (D2): 把已剪除的 done.md 改回 Open, 再剪一次仍不得重新入选 */\n"
        "byLink.get('done.md').status = 'Open';\n"
        "pruneTerminalWorking();\n"
        "console.log('reopen=' + snap());\n",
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
    want = 'open.md,prog.md,nost.md|open.md|["open.md","prog.md","nost.md"]'
    assert got.get("after") == want, f"终态三词须全删, 其他状态/无状态保留, 且落盘+剪选区: {got}"
    assert got.get("reopen") == want, f"状态改回不回区 (D2 永久移除, derive 不重播种): {got}"


def test_pin_and_working_zones_independent(tmp_path) -> None:
    """双区独立 (拍板 D9): pin 与 working 是两份独立状态 —— 同一件可同时在两区, 取消一处不影响
    另一处。源码钉两套装载/判定/切换/落盘函数各司其职; node 回放真实 togglePin / toggleWorking
    验证「同件双区 → 取消工作 → 仍在置顶 → 取消置顶」全程互不干扰。"""
    text = SHELL.read_text(encoding="utf-8")

    # 源码钉: 两份状态 / 两套判定 / 两套切换 / 两套落盘, 互不复用
    for frag in (
        "pins: [],", "working: [],", "const isPinned =", "const isWorking =", "function togglePin(",
        "function toggleWorking(", "function savePins()", "function saveWorking()"
    ):
        assert frag in text, f"双区独立结构缺件: {frag}"
    toggle_pin = re.search(r"function togglePin\(link\) \{(.*?)\n\}", text, re.S)
    toggle_work = re.search(r"function toggleWorking\(link\) \{(.*?)\n\}", text, re.S)
    assert toggle_pin and toggle_work, "togglePin / toggleWorking 不见了"
    assert "S.pins" in toggle_pin.group(1) and "S.pins" not in toggle_work.group(1), "toggleWorking 不得碰 pins"
    assert "S.working" in toggle_work.group(1) and "S.working" not in toggle_pin.group(1), "togglePin 不得碰 working"

    node = shutil.which("node")
    if not node:
        pytest.skip("node 不在 PATH (与仓库其余 JS 守阵同口径)")
    probe = tmp_path / "dual_zone_probe.js"
    probe.write_text(
        "const S = { pins: [], working: [] };\n"
        "const saved = [];\n"
        "function savePins() { saved.push('pins:' + S.pins.join(',')); }\n"
        "function saveWorking() { saved.push('working:' + S.working.join(',')); }\n"
        "function renderLedger() {}\n"
        "function togglePin(link) {" + toggle_pin.group(1) + "\n}\n"
        "function toggleWorking(link) {" + toggle_work.group(1) + "\n}\n"
        "togglePin('x.md'); toggleWorking('x.md');\n"
        "console.log('both=' + (S.pins.includes('x.md') && S.working.includes('x.md')));\n"
        "toggleWorking('x.md');\n"
        "console.log('afterUnwork=' + S.pins.includes('x.md') + ',' + S.working.includes('x.md'));\n"
        "togglePin('x.md');\n"
        "console.log('afterUnpin=' + S.pins.includes('x.md') + ',' + S.working.includes('x.md'));\n",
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
    assert got.get("both") == "true", f"同件须可同时在两区: {got}"
    assert got.get("afterUnwork") == "true,false", f"取消工作不得影响置顶: {got}"
    assert got.get("afterUnpin") == "false,false", f"取消置顶后工作已不在, 两区互不干扰: {got}"


def test_hidden_items_excluded_from_working_zone() -> None:
    """「隐藏」= 从所有内容视图退场: 加入工作区后又隐藏的件, 既要从工作专区 (workingZoneItems)
    退场, 也要被主表 wip 标识挡掉 (同 test_hidden_items_excluded_from_views 扩面) —— 少挡一处
    = 隐藏件仍以 amber 文字染色形式「藏在明处」。恢复隐藏后 working 关系原样回来 (只挡显示, 不删数据)。"""
    text = SHELL.read_text(encoding="utf-8")
    wz = re.search(r"function workingZoneItems\(\) \{(.*?)\n\}", text, re.S)
    assert wz and "isHidden(" in wz.group(1), "workingZoneItems() 未挡隐藏条目"
    ledger = re.search(r"function renderLedger\(\) \{(.*?)\n\}", text, re.S)
    assert ledger and "isWorking(i.link) && !isHidden(i.link)" in ledger.group(1), ("主表 wip 标识未挡隐藏条目 (隐藏件仍挂工作染色)")


def test_working_text_color_whole_row() -> None:
    """主表 wip 行标识走**文字颜色**通道 (2026-11-29 实测反馈改版: 原左侧 amber 色条与 sel/msel
    左条同通道相撞 —— 同特异性靠源序让位, 交互态一挂工作态整个消失)。整行文字 (序号 / 时间戳 /
    标题 / 摘要 / 专题 / 链) 染 --amber, sel/msel 只占左条 + 底色, 通道不相交故不再需要源序
    让位; 形态 / 状态 / 类型 chip 保留语义色, 图钉按钮保留交互色; 刻意不加背景 tint (会被
    sel/msel 底色盖掉)。壳内没有 --warn (别编)。"""
    css = _shell_css()
    for sel in (
        "#v-ledger tbody tr.wip td.idx",
        "#v-ledger tbody tr.wip td.stamp",
        "#v-ledger tbody tr.wip .title-cell b",
        "#v-ledger tbody tr.wip .title-cell .sm",
        "#v-ledger tbody tr.wip td.topic code",
        "#v-ledger tbody tr.wip .chain",
    ):
        assert sel in css, f"wip 行文字染色缺选择器: {sel}"
    wip_rule = re.search(r"#v-ledger tbody tr\.wip[^{}]*\{[^}]*\}", css)
    assert wip_rule and "color: var(--amber)" in wip_rule.group(0), "wip 文字色须走暖橙 --amber 令牌"
    assert "--warn" not in css, "壳内没有 --warn 令牌 (别编), 工作文字色用 --amber"
    assert "box-shadow: inset 2px 0 0 var(--amber)" not in css, ("wip 左色条已废 (与 sel/msel 同通道相撞), 改文字色通道后别写回")
    assert "box-shadow: inset 2px 0 0 var(--cyan)" in css, "sel 左条保留 (交互态继续独占左条 + 底色通道)"
    assert "box-shadow: inset 2px 0 0 var(--msel-bar)" in css, "msel 左条保留"
    assert not re.search(r"#v-ledger tbody tr\.wip[^{]*\.(?:chip|fbadge|pinbtn)[^{]*\{",
                         css), ("语义 chip 与图钉按钮不染 amber (状态列整列靠色相区分)")


def test_plan_template_hooks_present() -> None:
    """§08 内嵌三向模板的静态钩子 (计划 26-12-18-2043 s3-guards / 评审 F5): 三页签、当前件切换、
    抽屉容器与 data-act / data-ev 钩子在位 —— 改模板断掉钩子时这里先红 (check_html / vnu 只验结构,
    看不出交互钩子失灵)。只读文本, 不起浏览器。"""
    plans = sorted((ROOT / "memory-bank" / "plans").glob("*-plan-nav-task-archive-fusion.html"))
    assert len(plans) == 1, f"计划 26-12-18-2043 不见了或撞名: {plans}"
    text = plans[0].read_text(encoding="utf-8")
    for hook in ('data-tpl="a"', 'data-tpl="b"', 'data-tpl="c"'):
        assert hook in text, f"模板页签钩子缺 {hook}"
    assert 'id="tplDrawer"' in text and 'id="tplSide"' in text, "模板抽屉 / 侧栏容器缺失"
    assert 'data-ctx="plan"' in text and 'data-ctx="task"' in text, "当前件切换钩子缺失"
    assert 'data-act="inline"' in text and 'data-act="sel"' in text, "模板行内 / 高亮点击钩子缺失"
    assert 'data-ev="1"' in text, "模板步骤证据展开钩子缺失"


def _click_listener_body(text: str, anchor: str, needle: str) -> str:
    """从 anchor 逐个出现点花括号配平抽出 addEventListener("click", e => { ... }) 体, 取含 needle 的那个。"""
    hits = []
    start = 0
    while True:
        at = text.find(anchor, start)
        if at < 0:
            break
        open_at = text.index("{", at)
        depth = 0
        for pos in range(open_at, len(text)):
            if text[pos] == "{":
                depth += 1
            elif text[pos] == "}":
                depth -= 1
                if depth == 0:
                    hits.append(text[open_at:pos + 1])
                    break
        start = at + 1
    got = [h for h in hits if needle in h]
    assert len(got) == 1, f"{anchor} 里含 {needle} 的委托应恰 1 条: {len(got)} / 共 {len(hits)} 条"
    return got[0]


def test_merged_relation_and_steps_single_point() -> None:
    """单点口径 (计划 §07 风险表 / D11, 评审 F2 + F4): 抽屉 renderDrawer 与控制台 refLines 都调 relModel(),
    抽屉 stepsDrawerHTML 与控制台 stepsConsoleHTML 都调 stepsBlock() —— 任一处另写第二套即红。"""
    text = SHELL.read_text(encoding="utf-8")
    assert "relModel(" in _shell_fn(text, "renderDrawer"), "抽屉没走 relModel (另起炉灶)"
    assert "relModel(" in _shell_fn(text, "refLines"), "控制台没走 relModel (两套口径了)"
    assert "stepsDrawerHTML(" in _shell_fn(text, "renderDrawer"), "抽屉步骤区没挂 stepsDrawerHTML"
    assert "stepsConsoleHTML(" in _shell_fn(text, "renderScope"), "控制台步骤区没挂 stepsConsoleHTML"
    assert "stepsBlock(" in _shell_fn(text, "stepsDrawerHTML"), "stepsDrawerHTML 没走 stepsBlock"
    assert "stepsBlock(" in _shell_fn(text, "stepsConsoleHTML"), "stepsConsoleHTML 没走 stepsBlock"


def test_rel_toggle_delegation_wires_both_views_with_scroll_keep() -> None:
    """展开手势的接线 (D11, 评审 F3): 抽屉 #dBody 与控制台 #sbody 各挂一条 relToggleClick 委托,
    顺序 = 先读 scrollTop → 重渲染 → 回填 (展开 / 收起重挂不跳回顶)。"""
    text = SHELL.read_text(encoding="utf-8")
    for anchor, rerender in (
        ('$("dBody").addEventListener("click"', "renderDrawer(S.sel)"),
        ('$("sbody").addEventListener("click"', "renderScope()")
    ):
        body = _click_listener_body(text, anchor, "relToggleClick(e)")
        assert rerender in body, f"{anchor} 的展开委托缺重渲染 {rerender}"
        assert "scrollTop = top" in body, f"{anchor} 重渲染后没回填 scrollTop (展开即跳回顶)"
        assert body.index("scrollTop") < body.index(rerender) < body.index("scrollTop = top"), (
            f"{anchor} 顺序应是 先读 scrollTop → 重渲染 → 回填 scrollTop"
        )
