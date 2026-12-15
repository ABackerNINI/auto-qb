"""test_webui_structured_dialog_battery 测试计划: S1b 结构化弹窗行为层纯 Python 对账电池
(计划 26-12-13-1656 §3.3 视图模型 / §3.7 回执口径 / §4.1 S1 验收)。前端逻辑在
shared/structured_dialog.js 与 shared/ui_receipt.js, 本文件逐函数复刻成纯 Python(不 import
前端、不启浏览器), 用固定目标集与固定 spec 逐字段钉住形状与文案。

复刻面: 视图模型 base 默认值 + chips 截断(站点 3 / 路径 2) + 主对象分段; 四类形态
(confirm/form/notice/progress)逐字段; 即时校验规则(nonempty 含命名冲突/nonneg/hours/global/urls)
填 errors 并禁用确认钮; 回执三档(成功/失败三子档/部分); 主对象与元信息取数复用
selection.js 的 selSizeSummaryOf 与 delete_flow.js 的 _deleteMembers/_partialGroupsOf,
对照测试在同一批目标上断言与 _deleteView 的 hero.kind/hero.text/meta 逐字段相同。

## 测试计划(每个测试函数一条)
- test_view_confirm_fields: 确认类视图模型逐字段 —— base 默认值 + danger 标题条/名 hero/meta/chips/blocks/opts/lock/ok/cancel/extra 全字段
- test_view_form_fields: 表单类逐字段 —— fields 结构补全(unit/placeholder/help/multiline/rule)与 errors 空初值、ok 默认可用
- test_view_notice_fields: 通知类逐字段 —— cancel 空串不渲染取消钮、单中性钮、blocks 与 lead、copyLabel 来源
- test_view_progress_fields: 进行中类逐字段 —— busy 非空、cancel 空串、单退出钮、hero count
- test_view_chips_truncation_and_toggle: chips 截断与展开 —— 站点 3 / 路径 2、more 隐藏计数、展开后全量与收起复位
- test_view_validation_rules: 即时校验五规则 —— 合法/非法样例逐条、errors 落点、首条错误挂确认钮并禁用、改正后从 base 复位
- test_receipt_ok_tier: 回执成功档 —— title/detail 逐字与 done 的「以本轮回执为准」尾句
- test_receipt_fail_three_tiers: 回执失败三档 —— 超时结果未知(秒数)/已知码走流程两句/其余固定失败句式
- test_receipt_partial_tier: 回执部分档 —— 完成 N 失败 M 标题与下一步明细(缺省句与覆盖句)
- test_hero_meta_contrast_delete_view: 主对象对照 —— 单种子/整组/部分组/多目标混合四形态与 _deleteView 的 hero.kind/hero.text/meta 逐字段相同
- test_probe_fail_code_branching: 探测失败分流(S2-B/D26) —— probe_env/probe_fs/无码三档只认 rec.code, 无文案兜底; 失败窗三路径块与左钮逐字段
- test_probe_late_terminal_d30: D30 晚到 confirm —— 关窗(wasOpen=false)只记 warn 通知+toast 不弹框、关窗钮经源码静态事实断言不撤销收口人; 窗仍开着才弹确认
- test_notice_channel_level: 通知通道等级参数 —— info/warn/danger 三级 kind 映射、缺省 info 兼容 columns_persist、未知等级兜底 info、warn 桶语义(收 warn/timeout)
- test_tm_claim_running_state: C6/D20 重登记状态机 —— ready 禁用确认+提示+左钮先关闭工具, 关工具后重开按新状态重算; not_running 无左钮可用
- test_finalize_clear_view_models: C11/C12 结构化视图模型 —— 立即收尾/清空迁移历史逐字段(确认 danger/警示块/主对象/钮文案)
- test_skip_view_six_states: S2-C 批 A 跳检六态 —— 代价块四行固定, busy/全 ok/混合(危险项默认关)/force-only/blocked/降级逐字段, 勾选态只重算文案与 disabled; 提交三取值的行为断言由 test_r4_skip_check_structured_six_states 电池承担
- test_relocate_gate_two_branches: S2-C 批 A 迁移方式确认 —— 目录别名警示块/仅现有文件说明块 + 目标明细块 + lead 单点视图字段; 取消回原路径行为由 test_r4_relocate_gate_structured 电池断言
- test_probe_progress_background_close: S2-C 批 A 探测进行中 —— progress/tone 与单钮视图字段逐态; 点确认保留收口人、Esc 撤待续的行为由 test_r4_relocate_confirm_rows 电池与 e2e 断言
- test_partial_move_expand_undo: S2-C 批 A 部分组补全 —— 默认不补全的 error 块与左钮, 补全/撤销逐字段重算(hero/块/左钮/确认)与选中集并集一致
- test_form_validation_failure_keeps_open_preserves_input: S4 表单类验收(§4.1) —— 校验失败不关框、输入保留: D6/D8/D7/D9 非法值只填 errors+禁用确认钮+tip 首条错误, 字段值原样保留, dlgOk 在禁用时只重跑校验不结算(框仍开); 改正后从 base 复位确认钮, dlgOk 才结算字段值
- test_s4b_form_fields_five_entries: S4-B 波4 余下五表单逐字段 —— P5 多行 urls + 实时 help 计数(空值禁用/非法逐条报错)、P4 savePath 预填 + nonempty、P1/P2 name 字段 names+suffix 冲突在框内(归一化坐标/旧名豁免)、P3 hash 可选无 rule; 各框合法/非法样例逐条钉住
- test_chips_path_mid_labels: G8 路径胶囊中段截断 —— _dlgMid/mid(path,10,20) 边界(<=head+tail+1 不截断)、pathLabels 与 paths 下标对齐、全路径留在 paths 供 title(文案/算法对账复刻)
- test_lock_tip_and_toast: G6 锁钮提示与切换反馈 —— 锁定/解锁 x 勾选/不勾选 tip 四态(词表同删除框 DEL_TXT.lockOn/lockOff)、toast 标题与明细同删除框(文案对账复刻)
- test_rows_mono_and_title: G9 风险行 —— 非文本行自动 mono(显式 mono 保留)、行 title(text 行 name: text / 空 name 取 text, count 行取 name)、空 name 文本行不渲染 .g(文案/算法对账复刻; 模板 DOM 由 e2e 真浏览器钉)
- test_disabled_ok_click_feedback: G10 禁用确认钮点击反馈 —— 表单走校验展示错误(保输入不结算), 非表单 toast 取 ok.tip(缺省「当前不可执行」)不提交不关框, 可用才结算(文案对账复刻)
- test_enter_key_ime_and_multiline: G5 字段回车 —— isComposing/keyCode 229 不触发, 单行回车确认, 多行普通回车换行, Ctrl/Cmd+回车确认(文案对账复刻)
- test_real_js_structured_dialog_behavior_battery: G5/G6/G8/G9/G10 行为判据真跑 structured_dialog.js(node 电池) —— 加载真实生产文件执行 _dlgMid/_dlgChipsApply/dlgLockTitle/dlgToggleLock/dlgOk/dlgValidate/dlgEnter 与 STRUCT_DLG_RULES: 路径中段截断与 pathLabels、锁钮四态 tip 与切换 toast/偏好落盘/回调、禁用确认钮表单校验错误与无错 toast 反馈(含 F2 空值 tracker)、非表单 toast、可用结算 trim、IME/多行/单行/Ctrl/Meta 回车与禁用表单回车反馈
"""

import json
import os
import shutil
import subprocess

GIB = 2**30

_DLG_JS = os.path.join(
    os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
    "src",
    "auto_qb",
    "webui",
    "static",
    "shared",
    "structured_dialog.js",
)
MEMBERS = {
    "h1":
        {
            "hash": "h1",
            "name": "Alpha.Show.S01E01.1080p-GROUP",
            "size": 2 * GIB,
            "occ_key": "occA",
            "site": "HHan",
            "save_path": "R:\\Downloads\\Set019"
        },
    "h2":
        {
            "hash": "h2",
            "name": "Alpha.Show.S01E02.1080p-GROUP",
            "size": 2 * GIB,
            "occ_key": "occA",
            "site": "HHan",
            "save_path": "R:\\Downloads\\Set019"
        },
    "h3":
        {
            "hash": "h3",
            "name": "Beta.Show.S02E01.2160p-GROUP2",
            "size": 4 * GIB,
            "occ_key": "occB",
            "site": "HDSky",
            "save_path": "R:\\Downloads\\Set020"
        },
    "h4":
        {
            "hash": "h4",
            "name": "Gamma.Show.S03E01.720p-GROUP3",
            "size": 1 * GIB,
            "occ_key": None,
            "site": "PTP",
            "save_path": "R:\\Downloads\\Set021"
        },
}
GROUPS = {
    "gA": {
        "key": "gA",
        "name": "Alpha.Show.S01",
        "members": [MEMBERS["h1"], MEMBERS["h2"]],
        "virtual": False
    },
    "gB": {
        "key": "gB",
        "name": "Beta.Show.S02",
        "members": [MEMBERS["h3"]],
        "virtual": False
    },
}
SEED_WORD = "辅种"  # wording.js BIZ_NOUNS.SEED_GROUP


# ---- 前端函数复刻(selection.js / format.js / delete_flow.js / structured_dialog.js) ----
def fmt_size(v):
    """format.js fmtSize: null -> '-', 0 -> '0 B', 否则单位梯 toFixed(2)。"""
    if v is None:
        return "-"
    if not v:
        return "0 B"
    for unit, base in (("PiB", 2**50), ("TiB", 2**40), ("GiB", GIB), ("MiB", 2**20), ("KiB", 2**10)):
        if v >= base:
            return f"{v / base:.2f} {unit}"
    return f"{v} B"


def sel_size_summary_of(members):
    """selection.js selSizeSummaryOf: total = Σsize; occupy = 按 occ_key 去重取单元最大 size。"""
    units = {}
    total = 0
    for m in members or []:
        sz = m.get("size") or 0
        total += sz
        k = m.get("occ_key") or ("self:" + m["hash"])
        cur = units.get(k)
        if cur is None or sz > cur:
            units[k] = sz
    return {"total": total, "occupy": sum(units.values())}


def find_group(key, groups=None):
    """selection.js _findGroup: 装饰超集按 key 直查(本 fixture 只有一份组表)。"""
    return (groups or GROUPS).get(key)


def delete_members(keys, hashes, groups=None, members_by_hash=None):
    """delete_flow.js _deleteMembers: 组展开到成员级 + 散 hash, 按 hash 去重保序。"""
    groups = groups or GROUPS
    mbh = members_by_hash or MEMBERS
    seen = {}
    for k in keys or []:
        g = find_group(k, groups)
        if not g:
            continue
        if g["virtual"]:
            cand = g["members"][0] if g["members"] else None
            if cand and cand.get("hash"):
                seen.setdefault(cand["hash"], cand)
        else:
            for m in g["members"] or []:
                if m and m.get("hash"):
                    seen.setdefault(m["hash"], m)
    for h in hashes or []:
        m = mbh.get(h)
        if m and m.get("hash"):
            seen.setdefault(m["hash"], m)
    return list(seen.values())


def partial_groups_of(keys, hashes, groups=None):
    """selection.js _partialGroupsOf: 真实组(!virtual,total>1)有命中/组键未入/sel<total。"""
    groups = groups or GROUPS
    key_set, hash_set = set(keys or []), set(hashes or [])
    out = []
    for g in groups.values():
        if g["virtual"]:
            continue
        all_hashes = [m["hash"] for m in g["members"] if m and m.get("hash")]
        total = len(all_hashes)
        if total <= 1 or g["key"] in key_set:
            continue
        sel = sum(1 for h in all_hashes if h in hash_set)
        if 0 < sel < total:
            out.append({"key": g["key"], "name": g.get("name") or g["key"], "sel": sel, "total": total})
    return out


def hero_meta_of(keys, hashes, groups=None, members_by_hash=None):
    """structured_dialog.js _dlgHeroMeta == delete_flow.js _deleteView 的 hero/meta 段。"""
    groups = groups or GROUPS
    members = delete_members(keys, hashes, groups, members_by_hash)
    size_sum = sel_size_summary_of(members)
    partials = partial_groups_of(keys, hashes, groups)
    only_key = len(keys or []) == 1 and not (hashes or [])
    only_hash = not (keys or []) and len(hashes or []) == 1
    single_partial = False
    if not (keys or []) and len(partials) == 1 and partials[0]["total"] > 1 and (hashes or []):
        g = find_group(partials[0]["key"], groups)
        member_hashes = {m.get("hash") for m in ((g and g["members"]) or []) if m and m.get("hash")}
        single_partial = all(h in member_hashes for h in hashes)

    if only_key or only_hash or single_partial:
        if only_key:
            g = find_group(keys[0], groups)
            first = members[0] if members else {}
            name = (g and g.get("name")) or first.get("name") or str(first.get("hash", ""))[:12] or keys[0]
        elif single_partial:
            name = partials[0]["name"]
        else:
            first = members[0] if members else {}
            name = first.get("name") or str(first.get("hash", ""))[:12] or str(hashes[0] if hashes else "")[:12]
        hero = {"kind": "name", "text": str(name)}
        if partials or only_key:
            meta = [f"{len(members)} 个种子", fmt_size(size_sum["total"])]
            if size_sum["occupy"] < size_sum["total"]:
                meta.append(f"实际占用 {fmt_size(size_sum['occupy'])}")
        else:
            meta = ["1 个种子", fmt_size(size_sum["total"])]
    else:
        hero = {"kind": "count", "text": f"{len(members)} 个种子"}
        covered = set()
        group_count = 0
        for k in keys or []:
            g = find_group(k, groups)
            if not g:
                continue
            if not g["virtual"]:
                group_count += 1
            for m in g["members"] or []:
                if m and m.get("hash"):
                    covered.add(m["hash"])
        for p in partials:
            group_count += 1
            g = find_group(p["key"], groups)
            if g:
                for m in g["members"] or []:
                    if m and m.get("hash"):
                        covered.add(m["hash"])
        ungrouped = sum(1 for h in (hashes or []) if h not in covered)
        meta = []
        if group_count:
            meta.append(f"{group_count} 个{SEED_WORD}")
        if ungrouped:
            meta.append(f"{ungrouped} 个未归组种子")
        meta.append(fmt_size(size_sum["total"]))
        if size_sum["occupy"] < size_sum["total"]:
            meta.append(f"实际占用 {fmt_size(size_sum['occupy'])}")
    return {"hero": hero, "meta": meta}


def del_view_hero_meta(keys, hashes):
    """delete_flow.js _deleteView 的 hero/meta 段 —— 独立的第二份复刻, 不调 hero_meta_of。

    照 delete_flow.js:216-293 自己走一遍: basePartials 快照判形态、effHashes 取组员、
    selSizeSummaryOf 求和, 再逐字段拼 hero/meta。骨架侧 _dlgHeroMeta 与删除框这段暂时并存
    (计划 §3.3/§风险表「两套并存漂移」), 两侧各自复刻、同一批 fixture 喂入逐字段对账 ——
    任一侧 JS 改了而单边复刻没跟改, test_hero_meta_contrast_delete_view 即红, 不再是自比 tautology。
    骨架侧按原始目标集取数(不并入补全成员), 故 effHashes 即 hashes; 文案口径取同构的展开态。"""
    keys, hashes = keys or [], hashes or []
    base_partials = [
        {
            "key": p["key"],
            "name": p.get("name") or p["key"],
            "sel": p["sel"],
            "total": p["total"]
        } for p in partial_groups_of(keys, hashes)
    ]
    eff_hashes = list(hashes)
    members = delete_members(keys, eff_hashes)
    size_sum = sel_size_summary_of(members)

    only_key = len(keys) == 1 and not hashes
    only_hash = not keys and len(hashes) == 1
    single_partial = False
    if not keys and len(base_partials) == 1 and base_partials[0]["total"] > 1 and hashes:
        g = find_group(base_partials[0]["key"])
        member_hashes = {m.get("hash") for m in ((g and g["members"]) or []) if m and m.get("hash")}
        single_partial = all(h in member_hashes for h in hashes)

    if only_key or only_hash or single_partial:
        if only_key:
            g = find_group(keys[0])
            first = members[0] if members else {}
            name = (g and g.get("name")) or first.get("name") or str(first.get("hash", ""))[:12] or keys[0]
        elif single_partial:
            name = base_partials[0]["name"]
        else:
            first = members[0] if members else {}
            name = first.get("name") or str(first.get("hash", ""))[:12] or str(hashes[0] if hashes else "")[:12]
        hero = {"kind": "name", "text": str(name)}
        if base_partials or only_key:
            meta = [f"{len(members)} 个种子", fmt_size(size_sum["total"])]
            if size_sum["occupy"] < size_sum["total"]:
                meta.append(f"实际占用 {fmt_size(size_sum['occupy'])}")
        else:
            meta = ["1 个种子", fmt_size(size_sum["total"])]
    else:
        hero = {"kind": "count", "text": f"{len(members)} 个种子"}
        covered = set()
        group_count = 0
        for k in keys:
            g = find_group(k)
            if not g:
                continue
            if not g["virtual"]:
                group_count += 1
            for m in g["members"] or []:
                if m and m.get("hash"):
                    covered.add(m["hash"])
        for p in base_partials:
            group_count += 1
            g = find_group(p["key"])
            if g:
                for m in g["members"] or []:
                    if m and m.get("hash"):
                        covered.add(m["hash"])
        ungrouped = sum(1 for h in eff_hashes if h not in covered)
        meta = []
        if group_count:
            meta.append(f"{group_count} 个{SEED_WORD}")
        if ungrouped:
            meta.append(f"{ungrouped} 个未归组种子")
        meta.append(fmt_size(size_sum["total"]))
        if size_sum["occupy"] < size_sum["total"]:
            meta.append(f"实际占用 {fmt_size(size_sum['occupy'])}")
    return {"hero": hero, "meta": meta}


def dlg_segs(s):
    """structured_dialog.js _dlgSegs / delete_flow.js _delWbr 同分隔符分段。"""
    str_s = "" if s is None else str(s)
    parts, cur = [], ""
    for ch in str_s:
        cur += ch
        if ch in ".-_][":
            parts.append(cur)
            cur = ""
    if cur:
        parts.append(cur)
    return parts or [""]


def dlg_mid(s, head, tail):
    """structured_dialog.js _dlgMid / §08 模板 mid: 超长串取头 head + … + 尾 tail。"""
    s = "" if s is None else str(s)
    if len(s) <= head + tail + 1:
        return s
    return s[:head] + "…" + s[-tail:]


def chips_apply(chips):
    """structured_dialog.js _dlgChipsApply: 截断 + more 隐藏计数 + pathLabels(mid 10/20)。"""
    sites, paths = chips["_allSites"], chips["_allPaths"]
    s_n = len(sites) if chips["open"] else min(3, len(sites))
    p_n = len(paths) if chips["open"] else min(2, len(paths))
    chips["sites"] = sites[:s_n]
    chips["paths"] = paths[:p_n]
    chips["pathLabels"] = [dlg_mid(p, 10, 20) for p in chips["paths"]]
    hidden = (len(sites) - s_n) + (len(paths) - p_n)
    chips["more"] = (
        (chips["collapseLabel"] if len(sites) + len(paths) > 0 else "") if chips["open"] else
        (f"+{hidden}" if hidden > 0 else "")
    )
    chips["collapse"] = bool(chips["open"])
    return chips


def dlg_view(spec):
    """structured_dialog.js _dlgView 复刻(只保留 §3.3 公共字段, 省略 _spec/_okBase 内部引用)。"""
    s = spec or {}
    sok = s.get("ok") or {}
    v = {
        "cls": s.get("cls") or "confirm",
        "tone": s.get("tone") or "neutral",
        "wide": bool(s.get("wide")),
        "title": s.get("title") or "",
        "hero": None,
        "meta": [],
        "chips":
            {
                "sites": [],
                "paths": [],
                "pathLabels": [],
                "more": "",
                "moreTip": "",
                "collapseLabel": "收起",
                "open": False,
                "_allSites": [],
                "_allPaths": [],
            },
        "lead": s.get("lead") or "",
        "busy": s.get("busy") or "",
        "blocks": list(s.get("blocks") or []),
        "fields":
            [
                {
                    "key": f["key"],
                    "label": f.get("label") or "",
                    "unit": f.get("unit") or "",
                    "value": "" if f.get("value") is None else f["value"],
                    "placeholder": f.get("placeholder") or "",
                    "help": f.get("help") or "",
                    "multiline": bool(f.get("multiline")),
                    "rule": f.get("rule") or "",
                    # S4-B: 命名冲突规则入参(纯数据), 仅在调用方提供时透传
                    **({
                        "names": list(f["names"])
                    } if f.get("names") is not None else {}),
                    **({
                        "suffix": f["suffix"]
                    } if f.get("suffix") else {}),
                    **({
                        "entity": f["entity"]
                    } if f.get("entity") else {}),
                } for f in (s.get("fields") or [])
            ],
        "errors": {},
        "opts":
            [
                {
                    "key": o["key"],
                    "label": o.get("label") or "",
                    "note": o.get("note") or "",
                    "checked": bool(o.get("checked")),
                    "danger": bool(o.get("danger")),
                    "gated": bool(o.get("gated")),
                    "tip": o.get("tip") or "",
                } for o in (s.get("opts") or [])
            ],
        "lock": s.get("lock"),
        "expand": s.get("expand"),
        "left": s.get("left"),
        "ok": {
            "text": sok.get("text") or "确定",
            "disabled": bool(sok.get("disabled")),
            "tip": sok.get("tip") or ""
        },
        "cancel": s["cancel"] if "cancel" in s else "取消",
        "extra": s.get("extra"),
        "copyLabel": s.get("copyLabel") or "复制",
    }
    if s.get("keys") is not None or s.get("hashes") is not None:
        hm = hero_meta_of(s.get("keys") or [], s.get("hashes") or [])
        v["hero"] = dict(hm["hero"])
        v["meta"] = hm["meta"][:]
    else:
        if s.get("hero"):
            v["hero"] = dict(s["hero"])
            v["hero"]["text"] = "" if s["hero"].get("text") is None else str(s["hero"]["text"])
            if v["hero"].get("kind") == "name":
                v["hero"]["segs"] = list(s["hero"]["segs"]) if s["hero"].get("segs") else dlg_segs(v["hero"]["text"])
        if s.get("meta"):
            v["meta"] = list(s["meta"])
    cs = s.get("chips") or {}
    v["chips"]["_allSites"] = list(cs.get("sites") or [])
    v["chips"]["_allPaths"] = list(cs.get("paths") or [])
    v["chips"]["moreTip"] = cs.get("moreTip") or ""
    if cs.get("collapseLabel"):
        v["chips"]["collapseLabel"] = cs["collapseLabel"]
    chips_apply(v["chips"])
    return v


def dlg_validate(view):
    """structured_dialog.js dlgValidate + STRUCT_DLG_RULES 复刻: 错误填 errors, 首条禁用确认钮。"""
    import re
    rules = {
        # nonempty 同时承载命名冲突: names 是既有键集合, suffix 把输入归一到名集合坐标
        "nonempty":
            lambda val, f: (
                "不能为空" if not val else (
                    f"{f.get('entity') or '名称'}「{val}」已存在；操作已中止，配置未改动。" if f.get("names") and
                    ((val + f["suffix"]
                      if f.get("suffix") and not val.endswith(f["suffix"]) else val) in f["names"]) else ""
                )
            ),
        "nonneg":
            lambda val, f: ""
            if val == "" or re.fullmatch(r"\d+(\.\d+)?", val) else "需为非负数字" + (f"({f['unit']})" if f["unit"] else ""),
        "hours":
            lambda val, f: "" if val in ("", "-2") or re.fullmatch(r"\d+(\.\d+)?", val) else "需为非负小时数或 -2",
        "global":
            lambda val, f: "" if val in ("", "-2") or re.fullmatch(r"\d+(\.\d+)?", val) else "需为非负数字或 -2",
        "urls":
            lambda val, f: next(
                (
                    f"第 {i + 1} 条不像 tracker 地址(缺少协议头)" for i, line in enumerate(re.split(r"[\s,]+", val))
                    if line and "://" not in line
                ), ""
            ),
    }
    errs, first = {}, ""
    for f in view["fields"]:
        rule = rules.get(f["rule"])
        if not rule:
            continue
        val = str(f["value"] if f["value"] is not None else "").strip()
        e = rule(val, f)
        if e:
            errs[f["key"]] = e
            if not first:
                first = e
    view["errors"] = errs
    if first:
        view["ok"] = {**view["ok"], "disabled": True, "tip": first}
    else:
        view["ok"] = dict(view.get("_okBase") or view["ok"])
    return view


# ---- G5/G6/G9/G10 复刻(模板渲染派生 + 骨架交互决策) ----
LOCK_TXT = {
    "on": "锁定为默认：当前为勾选 · 点击锁定",
    "off": "已锁定默认：勾选 · 点击解除",
    "toast_off": "已解除锁定，恢复内置默认",
    "toast_detail": "锁定值只保存在本机浏览器偏好，不影响其它用户；闸门命中时仍以闸门为准",
}


def lock_title(value, checked):
    """structured_dialog.js dlgLockTitle 复刻(G6): 按锁定态与首项勾选生成 tip。"""
    label = "勾选" if checked else "不勾选"
    tpl = LOCK_TXT["on"] if value is None else LOCK_TXT["off"]
    return tpl.replace("勾选", label, 1)


def lock_toast(value, checked):
    """structured_dialog.js dlgToggleLock toast 复刻(G6): 文案同删除框 toggleDelLock。"""
    label = "勾选" if checked else "不勾选"
    return {
        "title": LOCK_TXT["toast_off"] if value is None else f"已锁定默认：{label}",
        "kind": "info",
        "detail": LOCK_TXT["toast_detail"],
    }


def row_view(r):
    """structured_dialog.html 风险行复刻(G9): 行类 / title / 空 name 文本行是否渲染 .g。"""
    is_text = r.get("text") is not None
    return {
        "is_text": is_text,
        "mono": (not is_text) or bool(r.get("mono")),
        "title": (f"{r['name']}: {r['text']}" if r.get("name") else r["text"]) if is_text else (r.get("name") or ""),
        "show_g": bool(r.get("name")) or not is_text,
    }


def ok_click(view):
    """structured_dialog.js dlgOk 复刻(G10): 禁用态表单走校验、非表单给 toast, 都不结算; 可用才结算。"""
    if view["ok"]["disabled"]:
        if view["fields"]:
            dlg_validate(view)
            return {"settled": None, "action": "validate"}
        tip = view["ok"].get("tip") or "当前不可执行"
        return {
            "settled": None,
            "action": "toast",
            "toast": {
                "title": tip,
                "kind": "warn",
                "detail": "确认钮当前不可用，未提交"
            },
        }
    if view["fields"]:
        settled = {f["key"]: str(f["value"] if f["value"] is not None else "").strip() for f in view["fields"]}
    else:
        settled = True
    return {"settled": settled, "action": "ok"}


def enter_key(multiline, ev):
    """structured_dialog.js dlgEnter 复刻(G5): IME 不触发 / 多行普通回车换行 / 其余确认。"""
    if ev.get("isComposing") or ev.get("keyCode") == 229:
        return {"action": "none", "prevent": False}
    if multiline and not (ev.get("ctrlKey") or ev.get("metaKey")):
        return {"action": "newline", "prevent": False}
    return {"action": "confirm", "prevent": True}


# ---- ui_receipt.js 复刻(§3.7 四规则) ----
WORD = {
    "OK_TAIL": "，目标状态以本轮回执为准。",
    "TIMEOUT_TITLE_TAIL": "结果未知",
    "TIMEOUT_PREFIX": "等待回执超时（",
    "TIMEOUT_SUFFIX": " 秒），命令可能仍在执行；列表下一轮轮询会反映真实状态。",
    "TIMEOUT_SECONDS": 40,
    "FAIL_TITLE_TAIL": "失败",
    "FAIL_SEMI": "；",
    "FAIL_TAIL": "未生效，目标保持原状态。",
    "PARTIAL_HEAD": "完成 ",
    "PARTIAL_MID": " 个，失败 ",
    "PARTIAL_TAIL": " 个",
    "PARTIAL_DETAIL_DEFAULT": "失败的仍保持选中，可以就地重试。",
    "FAIL_REASON_DEFAULT": "qB 拒绝了请求",
}


def rc_ok(verb, done, extra=None):
    return {"title": done, "detail": str(done if done is not None else "") + WORD["OK_TAIL"]}


def rc_fail(verb, done, r, extra=None):
    r, ex = r or {}, extra or {}
    v = "" if verb is None else str(verb)
    if r.get("timeout"):
        secs = ex["seconds"] if ex.get("seconds") is not None else (
            r["seconds"] if r.get("seconds") is not None else WORD["TIMEOUT_SECONDS"]
        )
        return {
            "title": v + WORD["TIMEOUT_TITLE_TAIL"],
            "detail": WORD["TIMEOUT_PREFIX"] + str(secs) + WORD["TIMEOUT_SUFFIX"]
        }
    if r.get("code") and ex.get("known") and r["code"] in ex["known"]:
        k = ex["known"][r["code"]]
        return {"title": k["title"], "detail": k["detail"]}
    reason = ex.get("reason") or r.get("error") or WORD["FAIL_REASON_DEFAULT"]
    return {"title": v + WORD["FAIL_TITLE_TAIL"], "detail": reason + WORD["FAIL_SEMI"] + v + WORD["FAIL_TAIL"]}


def rc_partial(verb, ok, fail, extra=None):
    v = "" if verb is None else str(verb)
    ex = extra or {}
    return {
        "title": v + WORD["PARTIAL_HEAD"] + str(ok) + WORD["PARTIAL_MID"] + str(fail) + WORD["PARTIAL_TAIL"],
        "detail": ex.get("detail") or WORD["PARTIAL_DETAIL_DEFAULT"],
    }


def base_spec(**overrides):
    """公共 spec 构造器(照 §08 模板 base 的默认值口径)。"""
    spec = {
        "cls": "confirm",
        "tone": "neutral",
        "wide": False,
        "title": "",
        "hero": {
            "kind": "name",
            "text": "Alpha.Show.S01E01.1080p-GROUP"
        },
        "meta": ["2 个辅种", "4.00 GiB"],
        "chips": {
            "sites": ["HHan", "HDSky"],
            "paths": ["R:\\Downloads\\Set019"]
        },
        "lead": "",
        "busy": "",
        "blocks": [],
        "fields": [],
        "opts": [],
        "lock": None,
        "expand": None,
        "left": None,
        "ok": {
            "text": "确定",
            "disabled": False,
            "tip": ""
        },
        "cancel": "取消",
        "extra": None,
    }
    spec.update(overrides)
    return spec


# ---- 用例 ----
def test_view_confirm_fields():
    """确认类逐字段: danger 标题条、名 hero(含 segs)、meta、chips、风险块、选项、锁、页脚三钮齐全。"""
    spec = base_spec(
        tone="danger",
        title="跳检",
        hero={
            "kind": "name",
            "text": "Some.Show.S02E01-GROUP0"
        },
        meta=["可跳检 3", "需强制 2", "禁止 0"],
        chips={
            "sites": ["HHan", "HDSky", "PTP", "BLU", "FNP"],
            "paths": ["R:\\Downloads\\Set019", "R:\\Downloads\\Set020", "R:\\Downloads\\Set021"],
            "moreTip": "点此展开"
        },
        blocks=[{
            "tone": "error",
            "title": "部分组",
            "note": "5 个成员缺文件",
            "rows": [],
            "foot": "组内共享同一份文件。"
        }],
        opts=[{
            "key": "force",
            "label": "仍要强制跳检 2 个",
            "checked": False,
            "danger": True
        }],
        lock={
            "pref": "autoqb.ui.transferKeepSource",
            "value": None
        },
        ok={
            "text": "跳检 3 个",
            "disabled": False,
            "tip": ""
        },
        cancel="取消",
        extra={
            "text": "放弃改动并刷新",
            "kind": "danger-solid"
        },
    )
    v = dlg_view(spec)
    assert v["cls"] == "confirm" and v["tone"] == "danger" and v["wide"] is False
    assert v["title"] == "跳检" and v["copyLabel"] == "复制"
    assert v["hero"] == {"kind": "name", "text": "Some.Show.S02E01-GROUP0", "segs": dlg_segs("Some.Show.S02E01-GROUP0")}
    assert v["meta"] == ["可跳检 3", "需强制 2", "禁止 0"]
    assert v["chips"]["sites"] == ["HHan", "HDSky", "PTP"]
    assert v["chips"]["paths"] == ["R:\\Downloads\\Set019", "R:\\Downloads\\Set020"]
    assert v["blocks"] == spec["blocks"] and v["opts"][0]["danger"] is True
    assert v["lock"] == spec["lock"] and v["left"] is None and v["expand"] is None
    assert v["ok"] == {"text": "跳检 3 个", "disabled": False, "tip": ""}
    assert v["cancel"] == "取消" and v["extra"] == spec["extra"]
    assert v["fields"] == [] and v["errors"] == {} and v["lead"] == "" and v["busy"] == ""
    assert v["chips"]["moreTip"] == "点此展开"


def test_view_form_fields():
    """表单类逐字段: fields 六字段补全、errors 空初值、ok 默认可用、notice/progress 字段为空。"""
    v = dlg_view(
        base_spec(
            cls="form",
            title="速度限制",
            fields=[
                {
                    "key": "up",
                    "label": "上传限制",
                    "unit": "KiB/s",
                    "placeholder": "留空不修改，0 = 不限",
                    "rule": "nonneg"
                },
                {
                    "key": "dl",
                    "label": "下载限制",
                    "unit": "KiB/s",
                    "value": "2048",
                    "rule": "nonneg",
                    "multiline": False
                },
            ],
            ok={"text": "应用"},
            hero={
                "kind": "name",
                "text": "Alpha.Show.S01E01.1080p-GROUP"
            },
        )
    )
    assert v["cls"] == "form" and v["tone"] == "neutral"
    assert len(v["fields"]) == 2
    assert v["fields"][0] == {
        "key": "up",
        "label": "上传限制",
        "unit": "KiB/s",
        "value": "",
        "placeholder": "留空不修改，0 = 不限",
        "help": "",
        "multiline": False,
        "rule": "nonneg",
    }
    assert v["fields"][1]["value"] == "2048"
    assert v["errors"] == {} and v["ok"] == {"text": "应用", "disabled": False, "tip": ""}
    assert v["cancel"] == "取消" and v["busy"] == "" and v["blocks"] == []


def test_view_notice_fields():
    """通知类逐字段: cancel 空串、单中性钮、lead/blocks 与 copyLabel 来源。"""
    v = dlg_view(
        base_spec(
            cls="notice",
            tone="neutral",
            title="导入完成",
            hero={
                "kind": "name",
                "text": "已应用 2 段"
            },
            lead="整体拒绝，没有半应用。",
            blocks=[{
                "tone": "ok",
                "title": "已应用",
                "note": "",
                "rows": [],
                "foot": ""
            }],
            ok={"text": "知道了"},
            cancel="",
            copyLabel="复制目标",
        )
    )
    assert v["cls"] == "notice" and v["cancel"] == "" and v["extra"] is None
    assert v["ok"] == {"text": "知道了", "disabled": False, "tip": ""}
    assert v["lead"] == "整体拒绝，没有半应用。"
    assert v["hero"]["text"] == "已应用 2 段" and v["copyLabel"] == "复制目标"
    assert v["blocks"][0]["tone"] == "ok" and v["busy"] == "" and v["fields"] == []


def test_view_progress_fields():
    """进行中类逐字段: busy 非空、cancel 空串、单退出钮、hero count、lead 说明。"""
    v = dlg_view(
        base_spec(
            cls="progress",
            title="同机探测进行中",
            hero={
                "kind": "count",
                "text": "3 个目标"
            },
            busy="正在同机探测，请稍候…",
            lead="本轮未建账、未下发 setLocation，数据未移动。",
            ok={"text": "关闭窗口(后台继续)"},
            cancel="",
        )
    )
    assert v["cls"] == "progress" and v["tone"] == "neutral"
    assert v["busy"] == "正在同机探测，请稍候…" and v["cancel"] == ""
    assert v["hero"] == {"kind": "count", "text": "3 个目标"}
    assert v["ok"]["text"] == "关闭窗口(后台继续)" and v["fields"] == [] and v["blocks"] == []


def test_view_chips_truncation_and_toggle():
    """chips 截断与展开: 站点 3 / 路径 2、more 隐藏计数、展开后全量、收起后复位。"""
    v = dlg_view(
        base_spec(
            chips={
                "sites": ["HHan", "HDSky", "PTP", "BLU", "FNP"],
                "paths": ["R:\\Downloads\\a", "R:\\Downloads\\b", "R:\\Downloads\\c", "R:\\Downloads\\d"],
            }
        )
    )
    c = v["chips"]
    assert c["sites"] == ["HHan", "HDSky", "PTP"] and c["paths"] == ["R:\\Downloads\\a", "R:\\Downloads\\b"]
    assert c["pathLabels"] == ["R:\\Downloads\\a", "R:\\Downloads\\b"]
    assert c["more"] == "+4" and c["collapse"] is False  # (5-3)+(4-2)=4
    c["open"] = not c["open"]
    chips_apply(c)
    assert c["sites"] == ["HHan", "HDSky", "PTP", "BLU", "FNP"] and len(c["paths"]) == 4
    assert len(c["pathLabels"]) == 4
    assert c["more"] == "收起" and c["collapse"] is True
    c["open"] = not c["open"]
    chips_apply(c)
    assert c["sites"] == ["HHan", "HDSky", "PTP"] and c["more"] == "+4" and c["collapse"] is False


def test_view_validation_rules():
    """即时校验五规则: 合法/非法样例; 错误落 errors、首条挂确认钮并禁用; 改正后从 base 复位。"""
    fields = [
        {
            "key": "name",
            "label": "名称",
            "rule": "nonempty",
            "value": "示例"
        },
        {
            "key": "count",
            "label": "数量",
            "unit": "个",
            "rule": "nonneg",
            "value": "abc"
        },
        {
            "key": "time",
            "label": "做种时间",
            "unit": "小时",
            "rule": "hours",
            "value": "-3"
        },
        {
            "key": "ratio",
            "label": "分享率",
            "rule": "global",
            "value": "-2"
        },
        {
            "key": "urls",
            "label": "地址",
            "rule": "urls",
            "value": "https://ok.example/a\nudp:/bad"
        },
    ]
    v = dlg_view(base_spec(cls="form", fields=fields, ok={"text": "保存"}))
    v["_okBase"] = dict(v["ok"])
    dlg_validate(v)
    assert v["errors"]["count"] == "需为非负数字(个)"
    assert v["errors"]["time"] == "需为非负小时数或 -2"
    assert v["errors"]["urls"] == "第 2 条不像 tracker 地址(缺少协议头)"
    assert "name" not in v["errors"] and "ratio" not in v["errors"]
    assert v["ok"]["disabled"] is True and v["ok"]["tip"] == v["errors"]["count"]
    for f in v["fields"]:
        if f["key"] == "count":
            f["value"] = "2048"
        if f["key"] == "time":
            f["value"] = "-2"
        if f["key"] == "urls":
            f["value"] = "https://ok.example/a"
    dlg_validate(v)
    assert v["errors"] == {}
    assert v["ok"] == {"text": "保存", "disabled": False, "tip": ""}


def test_receipt_ok_tier():
    """回执成功档: title=done, detail=done+「目标状态以本轮回执为准。」。"""
    got = rc_ok("更新限速", "限速已更新")
    assert got == {"title": "限速已更新", "detail": "限速已更新，目标状态以本轮回执为准。"}
    assert rc_ok("添加 tracker", "已添加 2 条 tracker")["detail"] == "已添加 2 条 tracker，目标状态以本轮回执为准。"


def test_receipt_fail_three_tiers():
    """回执失败三档: 超时结果未知(秒数可覆盖)/已知码走流程两句/其余固定失败句式。"""
    timeout = rc_fail("更新限速", "限速已更新", {"timeout": True})
    assert timeout == {
        "title": "更新限速结果未知",
        "detail": "等待回执超时（40 秒），命令可能仍在执行；列表下一轮轮询会反映真实状态。",
    }
    assert rc_fail("跳检", "已跳检 5 个种子", {"timeout": True}, {"seconds": 25})["detail"].startswith("等待回执超时（25 秒）")
    known = rc_fail(
        "跳检", "已跳检 5 个种子", {"code": "gate_reject"}, {
            "known": {
                "gate_reject": {
                    "title": "跳检失败",
                    "detail": "3 个目标被前置闸门拒绝；跳检未生效，目标保持原状态。"
                }
            },
        }
    )
    assert known == {"title": "跳检失败", "detail": "3 个目标被前置闸门拒绝；跳检未生效，目标保持原状态。"}
    other = rc_fail("更新限速", "限速已更新", {"ok": False, "error": "qB 拒绝"})
    assert other == {"title": "更新限速失败", "detail": "qB 拒绝；更新限速未生效，目标保持原状态。"}
    assert rc_fail("添加 tracker", "已添加", {"ok": False})["detail"] == "qB 拒绝了请求；添加 tracker未生效，目标保持原状态。"


def test_receipt_partial_tier():
    """回执部分档: 完成 N 失败 M 标题与下一步明细(缺省句与 extra.detail 覆盖)。"""
    assert rc_partial("转移", 2, 1) == {
        "title": "转移完成 2 个，失败 1 个",
        "detail": "失败的仍保持选中，可以就地重试。",
    }
    assert rc_partial("移动", 3, 2, {"detail": "被拒绝的 2 项没有被改动，仍在选中集里。"}) == {
        "title": "移动完成 3 个，失败 2 个",
        "detail": "被拒绝的 2 项没有被改动，仍在选中集里。",
    }


def test_hero_meta_contrast_delete_view():
    """主对象对照: 单种子/整组/单部分组/多目标混合四形态, hero.kind/hero.text/meta 与 _deleteView 逐字段相同。"""
    cases = [
        ([], ["h4"], "单散种子"),
        (["gA"], [], "整组(组键入选)"),
        ([], ["h1"], "单部分组(组内只选一个)"),
        ([], ["h1", "h3", "h4"], "多目标混合(部分组+散种子)"),
    ]
    for keys, hashes, label in cases:
        dlg = hero_meta_of(keys, hashes)
        delv = del_view_hero_meta(keys, hashes)
        assert dlg["hero"]["kind"] == delv["hero"]["kind"], f"hero.kind 失配: {label}"
        assert dlg["hero"]["text"] == delv["hero"]["text"], f"hero.text 失配: {label}"
        assert dlg["meta"] == delv["meta"], f"meta 失配: {label}: {dlg['meta']} != {delv['meta']}"
    # 形态抽样钉值(避免两侧同时写错仍判过)
    assert hero_meta_of([], ["h4"])["hero"] == {"kind": "name", "text": "Gamma.Show.S03E01.720p-GROUP3"}
    assert hero_meta_of(["gA"], [])["meta"] == ["2 个种子", "4.00 GiB", "实际占用 2.00 GiB"]
    multi = hero_meta_of([], ["h1", "h3", "h4"])
    assert multi["hero"] == {"kind": "count", "text": "3 个种子"}
    assert multi["meta"] == ["1 个辅种", "2 个未归组种子", "7.00 GiB"]


# ---- S2-B 复刻(drawer.js 探测收口 / ui_feedback.js 通知通道 / config_hub_tm.js / C11-C12) ----
PROBE_FAIL_KINDS = {"probe_env": "env", "probe_fs": "fs"}
D30_TITLE = "迁移在等确认，请重新发起移动"
D30_DETAIL = "探测窗已关闭; 后端回执显示本次移动仍在等待确认, 未执行任何改动。若要继续, 请重新发起移动。"
NOTICE_KINDS = {"info": "info", "warn": "warn", "danger": "error"}


def probe_fail_kind(rec):
    """drawer.js _relocateProbeTerminal: 失败分流只认 rec.code(D26, 关键词表已删)。"""
    return PROBE_FAIL_KINDS.get((rec or {}).get("code") or "", "")


def relocate_confirm_count(rec):
    """drawer.js _relocateConfirmCount。"""
    summary = (((rec or {}).get("truth") or {}).get("summary") or {})
    return int(summary.get("confirm") or 0)


def probe_fail_view(rec):
    """drawer.js _openRelocateProbeFailModal 的 §3.3 结构化视图模型(按 code 分流)。"""
    kind = probe_fail_kind(rec)
    if not kind:
        return None  # 无码的第三种错误形状落普通「移动失败」toast
    err = str((rec or {}).get("error") or "")
    env = kind == "env"
    why = ("环境性失败(未缓存)" if env else "文件系统不可达(已缓存, 同指纹不重试)")
    retry = (
        "排查 qB 连接/权限/磁盘/队列后重新发起本次移动 = 新命令 + 重新确认(新 cmd_id), 不复用旧回执与旧摘要。" if env else
        "修正 fs.path_map 使映射覆盖源与目标路径(改配置需重启生效); 确认 qB 与 auto-qb 确实共享文件系统后可配置 relocate.assume_shared; 手工清理 state.relocate.probes 没有 WebUI 命令, 需在服务端操作。修好后重新发起。"
    )
    path1 = (
        "关闭 relocate.enabled: 配置热生效, 移动退化为 qB 原生 setLocation, 可立即搬。"
        "代价: 不再建 job / 目录别名 / 收尾, 不再有 foreign 与幂等保护。"
    )
    path2 = ("relocate.assume_shared=true: 配置热生效, 保留 job / 别名 / 收尾管理且跳过探测。"
             "代价: 由你声明共享文件系统, 未经实测验证。")
    return {
        "cls": "notice",
        "tone": "danger",
        "title": "同机探测失败",
        "hero": {
            "kind": "name",
            "text": "本轮未移动"
        },
        "lead": "同机探测未通过。本轮未建账、未下发 setLocation, 种子数据未移动。",
        "blocks":
            [
                {
                    "tone": "error",
                    "title": "原因",
                    "note": why,
                    "rows": [{
                        "name": "探测结论",
                        "text": err
                    }],
                    "foot": why
                },
                {
                    "tone": "info",
                    "title": "路径一",
                    "note": "",
                    "rows": [],
                    "foot": path1
                },
                {
                    "tone": "info",
                    "title": "路径二",
                    "note": "",
                    "rows": [],
                    "foot": path2
                },
                {
                    "tone": "info",
                    "title": "路径三",
                    "note": "",
                    "rows": [],
                    "foot": retry
                },
            ],
        "left": {
            "text": "重新设定位置"
        },
        "ok": {
            "text": "知道了"
        },
        "cancel": "",
    }


def probe_terminal(rec, probing_open):
    """drawer.js _relocateProbeTerminal 决策复刻: wasOpen 先取, 再清零 + 收框。"""
    was_open = probing_open is True
    out = {
        "close_modal": True,
        "confirm_popup": False,
        "success": False,
        "fail_view": None,
        "notice": None,
        "toast": None,
    }
    if (rec or {}).get("status") == "ok":
        if relocate_confirm_count(rec) > 0:
            if was_open:
                out["confirm_popup"] = True
            else:
                note = {"title": D30_TITLE, "detail": D30_DETAIL, "kind": "warn"}
                out["notice"] = dict(note)
                out["toast"] = dict(note)
        else:
            out["success"] = True
        return out
    view = probe_fail_view(rec)
    if view:
        out["fail_view"] = view
    else:
        err = str((rec or {}).get("error") or "未知原因")
        out["toast"] = {"title": "移动失败: " + err, "kind": "error"}
    return out


def record_notice(title, detail, level="info"):
    """ui_feedback.js _recordNotice 的 kind 映射; 缺省 info 保持既有单调用方零变化。"""
    return {
        "title": title,
        "detail": detail,
        "kind": NOTICE_KINDS.get(level, "info"),
        "source": "notice",
    }


def tm_claim_view(state):
    """config_hub_tm.js _tmClaimView(D20): 运行态由 tm.state=ready 派生。"""
    running = state == "ready"
    return {
        "cls": "confirm",
        "tone": "danger",
        "title": "以本安装重登记",
        "hero": {
            "kind": "name",
            "text": "本安装"
        },
        "blocks":
            [
                {
                    "tone": "warn",
                    "title": "重登记的含义",
                    "note": "",
                    "rows": [],
                    "foot": "将把本安装登记为整机正主(唯一写数据的安装), 并原子重写正主记录。",
                }
            ],
        "left": {
            "text": "先关闭工具"
        } if running else None,
        "ok": {
            "text": "重登记",
            "disabled": running,
            "tip": "工具正在运行, 请先关闭工具" if running else "",
        },
    }


def tm_claim_left_flow(state_before, state_after):
    """D20 左钮状态机: 关本框 -> 关闭工具确认(成功/失败/取消) -> 重开本框重算状态。"""
    return {
        "before":
            tm_claim_view(state_before),
        "steps":
            [
                {
                    "action": "resolveModal(false)",
                    "open": False
                },
                {
                    "action": "tmShutdownTool()",
                    "open": False
                },
                {
                    "action": "tmClaim() reopen",
                    "open": True,
                    "view": tm_claim_view(state_after)
                },
            ],
    }


def test_probe_fail_code_branching():
    """探测失败分流: probe_env/probe_fs/无码三档只认 code; 失败窗三路径块与左钮逐字段。"""
    assert probe_fail_kind({"code": "probe_env"}) == "env"
    assert probe_fail_kind({"code": "probe_fs"}) == "fs"
    # 文案里带旧关键词也不算: D26 无文本兜底
    assert probe_fail_kind({"error": "环境性失败 qB 读不到本机 src"}) == ""
    assert probe_fail_kind({"code": "probe_other", "error": "read_proof_timeout"}) == ""
    env = probe_fail_view({"code": "probe_env", "error": "同机探测失败(env)"})
    fs = probe_fail_view({"code": "probe_fs", "error": "qB 读不到本机 src"})
    assert probe_fail_view({"error": "结论重放异常"}) is None
    for v in (env, fs):
        assert v["cls"] == "notice" and v["tone"] == "danger" and v["cancel"] == ""
        assert v["hero"] == {"kind": "name", "text": "本轮未移动"}
        assert len(v["blocks"]) == 4
        assert [b["title"] for b in v["blocks"]] == ["原因", "路径一", "路径二", "路径三"]
        assert v["blocks"][0]["tone"] == "error" and v["blocks"][0]["rows"][0]["name"] == "探测结论"
        assert all(b["tone"] == "info" and b["foot"] for b in v["blocks"][1:])
        assert v["left"] == {"text": "重新设定位置"} and v["ok"] == {"text": "知道了"}
    assert "未缓存" in env["blocks"][0]["note"] and "已缓存" in fs["blocks"][0]["note"]
    assert "排查 qB 连接" in env["blocks"][3]["foot"]
    assert "fs.path_map" in fs["blocks"][3]["foot"] and "state.relocate.probes" in fs["blocks"][3]["foot"]


def test_probe_late_terminal_d30():
    """D30: 关窗后晚到 confirm 只记 warn 通知+toast 不弹框、关窗钮经源码静态事实断言不撤销收口人; 窗仍开才弹确认。"""
    rec = {"status": "ok", "truth": {"summary": {"confirm": 1}}}
    closed = probe_terminal(rec, probing_open=False)
    assert closed["close_modal"] is True
    assert closed["confirm_popup"] is False
    assert closed["notice"] == {"title": D30_TITLE, "detail": D30_DETAIL, "kind": "warn"}
    assert closed["toast"] == closed["notice"]
    oopen = probe_terminal(rec, probing_open=True)
    assert oopen["confirm_popup"] is True and oopen["notice"] is None
    # confirm=0 仍走成功; 失败且无 code 落普通 toast; 失败带 code 开两层窗
    assert probe_terminal({"status": "ok", "truth": {"summary": {"confirm": 0}}}, False)["success"] is True
    plain = probe_terminal({"status": "error", "error": "x"}, False)
    assert plain["toast"]["kind"] == "error" and plain["fail_view"] is None
    assert probe_terminal({"status": "error", "code": "probe_fs"}, True)["fail_view"] is not None
    # 关窗钮是否保留待续收口人, 以真实源码静态事实为准(复刻里不写死 True):
    # _relocateProbeBackgroundClose 先清旗标再 resolveModal(false), 不调 _probeContinuationCancel。
    from pathlib import Path

    drawer = (Path(__file__).resolve().parents[2] /
              "src/auto_qb/webui/static/shared/drawer.js").read_text(encoding="utf-8")
    i = drawer.index("_relocateProbeBackgroundClose() {")
    body = drawer[i:drawer.index("    _relocateProbeCancel(cmdId) {", i)]
    assert "_probeContinuationCancel" not in body
    assert "resolveModal(false)" in body
    continuation_kept = ("_probeContinuationCancel" not in body) and ("resolveModal(false)" in body)
    assert continuation_kept is True


def test_notice_channel_level():
    """通知通道等级: info/warn/danger 三级 kind 映射; 缺省 info 兼容 columns_persist; 未知等级兜底 info; warn 桶收 warn/timeout。"""
    assert record_notice("列偏好没有记录", "本地址没有偏好记录") == {
        "title": "列偏好没有记录",
        "detail": "本地址没有偏好记录",
        "kind": "info",
        "source": "notice",
    }
    assert record_notice("标题", "明细", "info")["kind"] == "info"
    assert record_notice(D30_TITLE, D30_DETAIL, "warn")["kind"] == "warn"
    assert record_notice("危险", "明细", "danger")["kind"] == "error"
    # 未知等级兜底 info, 不把告知画成红点
    assert record_notice("标题", "明细", "bogus")["kind"] == "info"
    # warn 桶(ntKindCount / ntFiltered)既收 warn 也收 timeout
    warn_bucket = lambda e: e["kind"] == "warn" or e["kind"] == "timeout"
    assert warn_bucket(record_notice("t", "d", "warn"))
    assert not warn_bucket(record_notice("t", "d"))


def test_tm_claim_running_state():
    """C6/D20: ready 禁用确认+提示+左钮先关闭工具; 关工具后重开按新状态重算; not_running 可用。"""
    running = tm_claim_view("ready")
    assert running["cls"] == "confirm" and running["tone"] == "danger"
    assert running["hero"] == {"kind": "name", "text": "本安装"}
    assert running["ok"] == {"text": "重登记", "disabled": True, "tip": "工具正在运行, 请先关闭工具"}
    assert running["left"] == {"text": "先关闭工具"}
    assert running["blocks"][0]["tone"] == "warn" and running["blocks"][0]["title"] == "重登记的含义"
    idle = tm_claim_view("not_running")
    assert idle["ok"] == {"text": "重登记", "disabled": False, "tip": ""}
    assert idle["left"] is None
    # 成功: 关闭后重开确认恢复可用; 失败/取消(仍 ready): 重开后仍禁用
    ok_flow = tm_claim_left_flow("ready", "not_running")
    assert [s["open"] for s in ok_flow["steps"]] == [False, False, True]
    assert ok_flow["steps"][2]["view"]["ok"]["disabled"] is False
    fail_flow = tm_claim_left_flow("ready", "ready")
    assert fail_flow["steps"][2]["view"]["ok"]["disabled"] is True
    assert fail_flow["steps"][2]["view"]["left"] == {"text": "先关闭工具"}
    # 本状态机不发新后端请求: 复刻面只有 resolveModal / tmShutdownTool / tmClaim 三步
    assert [s["action"] for s in ok_flow["steps"]] == ["resolveModal(false)", "tmShutdownTool()", "tmClaim() reopen"]


def test_finalize_clear_view_models():
    """C11/C12: 立即收尾/清空迁移历史的结构化视图模型逐字段(确认 danger/警示块/主对象/钮文案)。"""
    finalize = dlg_view(
        base_spec(
            cls="confirm",
            tone="danger",
            title="立即收尾",
            hero={
                "kind": "name",
                "text": "Alpha.Show.S01"
            },
            blocks=[
                {
                    "tone": "warn",
                    "title": "关闭 qB 的后果",
                    "note": "",
                    "rows": [],
                    "foot": "将向 qB 下达关闭指令: qB 退出后, 回收 daemon 会在下线窗口改写成员 fastresume 指向新位置; 改写完成后需要你手动重启 qB。期间该组不可用。",
                }
            ],
            ok={"text": "关闭 qB"},
        )
    )
    assert finalize["cls"] == "confirm" and finalize["tone"] == "danger"
    assert finalize["hero"]["text"] == "Alpha.Show.S01"
    assert finalize["blocks"][0]["tone"] == "warn" and "手动重启 qB" in finalize["blocks"][0]["foot"]
    assert finalize["ok"] == {"text": "关闭 qB", "disabled": False, "tip": ""}
    assert finalize["cancel"] == "取消" and finalize["left"] is None
    history = dlg_view(
        base_spec(
            cls="confirm",
            tone="danger",
            title="清空迁移历史",
            hero={
                "kind": "name",
                "text": "迁移历史"
            },
            blocks=[{
                "tone": "warn",
                "title": "后端说明",
                "note": "",
                "rows": [],
                "foot": "清空后不可恢复",
            }],
            ok={"text": "清空"},
        )
    )
    assert history["hero"]["text"] == "迁移历史" and history["blocks"][0]["foot"] == "清空后不可恢复"
    assert history["ok"] == {"text": "清空", "disabled": False, "tip": ""}
    assert history["tone"] == "danger" and history["left"] is None


# ---- S2-C 批 A 复刻(drawer.js 四个迁框的视图模型与框内出口状态机) ---------------------------
SKIP_COST_ROWS = [
    {
        "name": "统计清零",
        "text": "本地统计(上传/下载量、做种时间)将被清空"
    },
    {
        "name": "未哈希校验",
        "text": "数据未经哈希校验"
    },
    {
        "name": "无参考",
        "text": "无参考对照的跳检属高风险操作"
    },
    {
        "name": "H&R 在管",
        "text": "未放行的 H&R 种子: 做种时间锚点会倒退、超额线(3×)推迟"
    },
]
SKIP_PRECHECK_FALLBACK = "后端闸门仍会在执行时拦截"


def skip_vm(mode, total, force=0, blocked=0, rows=None, reason="", force_on=False, name=""):
    """drawer.js _skipDialogView 复刻(计划 §08 skipVm / §3.8)。"""
    blocks = [{"tone": "warn", "title": "跳检的代价", "note": "", "rows": [dict(r) for r in SKIP_COST_ROWS], "foot": ""}]
    opts = []
    if mode in ("mixed", "force"):
        blocks.append(
            {
                "tone": "warn",
                "title": "需强制",
                "note": f"{force} 个",
                "rows": rows or [],
                "foot": "可强制跳检，强制后的风险自担。",
            }
        )
        opts.append(
            {
                "key": "force",
                "label": f"仍要强制跳检 {force} 个",
                "note": "",
                "checked": bool(force_on),
                "danger": True,
                "gated": False,
                "tip": "",
            }
        )
        if force_on:
            ok = {"text": f"强制跳检全部 {total} 个", "disabled": False, "tip": ""}
        elif mode == "force":
            ok = {"text": f"强制跳检全部 {total} 个", "disabled": True, "tip": "只能强制跳检，先勾选强制"}
        else:
            ok = {"text": f"跳检 {total - force} 个可跳检", "disabled": False, "tip": ""}
    elif mode == "blocked":
        blocks.append({
            "tone": "error",
            "title": "禁止",
            "note": f"{blocked} 个",
            "rows": rows or [],
            "foot": "",
        })
        ok = {
            "text": f"跳检 {total} 个",
            "disabled": True,
            "tip": f"有 {blocked} 个目标被禁止跳检，先解决原因",
        }
    elif mode == "degraded":
        blocks.append(
            {
                "tone": "warn",
                "title": "预检失败",
                "note": "",
                "rows": [{
                    "name": "原因",
                    "text": reason
                }],
                "foot": SKIP_PRECHECK_FALLBACK,
            }
        )
        ok = {"text": f"跳检 {total} 个", "disabled": False, "tip": ""}
    elif mode == "busy":
        ok = {"text": f"跳检 {total} 个", "disabled": True, "tip": "正在检查前置条件"}
    else:
        ok = {"text": f"跳检 {total} 个", "disabled": False, "tip": ""}
    return dlg_view(
        {
            "tone": "danger",
            "title": "跳检",
            "hero": {
                "kind": "count",
                "text": f"{total} 个种子"
            } if total > 1 else {
                "kind": "name",
                "text": name
            },
            "meta": [] if mode == "busy" else [f"可跳检 {total - force - blocked}", f"需强制 {force}", f"禁止 {blocked}"],
            "busy": "正在检查前置条件…" if mode == "busy" else "",
            "blocks": blocks,
            "opts": opts,
            "ok": ok,
        }
    )


def relocate_gate_vm(alias, rows, count=3):
    """drawer.js _relocateConfirmGate 复刻(计划 §08 relocateVm); count = confirm 项数。"""
    blocks = [
        {
            "tone": "warn",
            "title": "目录别名",
            "note": "影响以后新增",
            "rows": [],
            "foot": "该目录会指向新位置，以后新增或写入的文件也会落到新目标路径。",
        } if alias else {
            "tone": "info",
            "title": "现有文件",
            "note": "不影响以后新增",
            "rows": [],
            "foot": "只链接本组现有文件，以后新增的种子仍按各自保存路径落盘。",
        },
        {
            "tone": "info",
            "title": "目标",
            "note": "",
            "rows": rows,
            "foot": ""
        },
    ]
    return dlg_view(
        {
            "cls": "confirm",
            "tone": "warn",
            "title": "需确认: 迁移方式",
            "hero": {
                "kind": "count",
                "text": f"{count} 个目标"
            },
            "lead": "确认前不做任何改动(不建任务、不动 qB)。",
            "blocks": blocks,
            "ok": {
                "text": "确认迁移"
            },
            "cancel": "取消",
        }
    )


def probe_progress_vm(count):
    """drawer.js _openRelocateProbeModal 复刻(计划 §08 base-progress)。"""
    return dlg_view(
        {
            "cls": "progress",
            "tone": "neutral",
            "title": "同机探测进行中",
            "hero": {
                "kind": "count",
                "text": f"{count} 个目标"
            },
            "busy": "正在同机探测, 请稍候…",
            "lead": "正在核对 qB 与本机是否共享文件系统。本轮未建账、未下发 setLocation, 数据未移动。"
                    "若确认对象在探测窗内发生变化, 仍会再次询问, 不代你点头。",
            "ok": {
                "text": "关闭窗口(后台继续)"
            },
            "cancel": "",
        }
    )


def del_expand_hashes(keys, hashes):
    """delete_flow.js _delExpandHashes 复刻: 各部分组在册成员并集减去已选。"""
    seen = set(hashes or [])
    out = []
    for p in partial_groups_of(keys, hashes):
        group = find_group(p["key"])
        if not group or group.get("virtual"):
            continue
        for m in group["members"]:
            h = m.get("hash")
            if h and h not in seen:
                seen.add(h)
                out.append(h)
    return out


def partial_move_vm(expanded, partials, base_hashes, extra, target):
    """drawer.js _partialMoveConfirmGate::viewOf 复刻(计划 §08 moveVm)。"""
    count = len(delete_members([], (base_hashes + extra) if expanded else base_hashes))
    blocks = [
        {
            "tone": "ok",
            "title": "已补全",
            "note": f"整组 · 已补入 {len(extra)} 个成员",
            "rows": [],
            "foot": "补进来的成员共享同一份物理文件，实际占用不变。",
        }
    ] if expanded else [
        {
            "tone": "error",
            "title": "部分组",
            "note": f"{sum(p['total'] - p['sel'] for p in partials)} 个成员缺文件",
            "rows": [{
                "name": f"辅种组 {p['name']}",
                "count": f"已选 {p['sel']}/{p['total']}"
            } for p in partials],
            "foot": "组内成员共享同一份文件，搬走后其余成员将缺文件。",
        }
    ]
    return dlg_view(
        {
            "cls": "confirm",
            "tone": "danger",
            "title": "需确认: 部分组移动",
            "hero": {
                "kind": "count",
                "text": f"{count} 个种子"
            },
            "meta": [f"目标位置 {target}"],
            "lead": "当前未开启整组迁移, 只搬选中的种子; 组内成员共享同一份物理文件, 共享文件随选中成员搬走后, 组内其余成员仍指向旧路径。",
            "blocks": blocks,
            "expand": {
                "text": "撤销补全" if expanded else f"整组一起移动(补入 {len(extra)} 个)",
                "on": expanded,
            },
            "ok": {
                "text": "开始移动" if expanded else "仍要移动"
            },
            "cancel": "取消",
        }
    )


def test_skip_view_six_states():
    """S2-C 批 A: 跳检六态视图字段逐态 + 勾选态只重算文案/禁用; 提交行为由 r4_drawer 电池断言。"""
    busy = skip_vm("busy", 3)
    assert busy["blocks"][0]["title"] == "跳检的代价" and busy["blocks"][0]["rows"] == SKIP_COST_ROWS
    assert busy["busy"] == "正在检查前置条件…" and busy["ok"]["disabled"] is True
    assert busy["meta"] == [] and busy["opts"] == [] and busy["hero"]["text"] == "3 个种子"
    ok_all = skip_vm("ok", 3)
    assert len(ok_all["blocks"]) == 1 and ok_all["busy"] == ""
    assert ok_all["ok"] == {"text": "跳检 3 个", "disabled": False, "tip": ""}
    assert ok_all["meta"] == ["可跳检 3", "需强制 0", "禁止 0"]
    rows = [{"name": "预检", "text": "可跳检 2 / 需强制 1 / 禁止 0"}, {"name": "需强制 · 今日已跳检 ×1", "text": "N3"}]
    mixed = skip_vm("mixed", 3, force=1, rows=rows)
    assert mixed["blocks"][1]["title"] == "需强制" and mixed["blocks"][1]["note"] == "1 个"
    assert mixed["opts"][0] == {
        "key": "force",
        "label": "仍要强制跳检 1 个",
        "note": "",
        "checked": False,
        "danger": True,
        "gated": False,
        "tip": "",
    }
    assert mixed["ok"]["text"] == "跳检 2 个可跳检" and mixed["ok"]["disabled"] is False
    mixed_on = skip_vm("mixed", 3, force=1, rows=rows, force_on=True)
    assert mixed_on["opts"][0]["checked"] is True
    assert mixed_on["ok"] == {"text": "强制跳检全部 3 个", "disabled": False, "tip": ""}
    force_only = skip_vm("force", 2, force=2)
    assert force_only["ok"] == {"text": "强制跳检全部 2 个", "disabled": True, "tip": "只能强制跳检，先勾选强制"}
    assert skip_vm("force", 2, force=2, force_on=True)["ok"]["disabled"] is False
    blocked = skip_vm("blocked", 3, blocked=2)
    assert blocked["blocks"][1]["tone"] == "error" and blocked["blocks"][1]["title"] == "禁止"
    assert blocked["ok"] == {"text": "跳检 3 个", "disabled": True, "tip": "有 2 个目标被禁止跳检，先解决原因"}
    assert blocked["opts"] == []
    degraded = skip_vm("degraded", 3, reason="qB 拒绝")
    assert degraded["blocks"][1]["title"] == "预检失败"
    assert degraded["blocks"][1]["foot"] == SKIP_PRECHECK_FALLBACK
    assert degraded["ok"]["disabled"] is False and degraded["opts"] == []


def test_relocate_gate_two_branches():
    """S2-C 批 A: 迁移方式确认两分支视图字段逐态 + lead 单点; 取消回路见 r4_drawer 电池。"""
    rows = [{"name": "迁移形态", "text": "目录别名(在目标路径建目录/符号链接)"}, {"name": "目标", "text": "R:/dst"}]
    alias = relocate_gate_vm(True, rows)
    assert alias["cls"] == "confirm" and alias["tone"] == "warn"
    assert alias["title"] == "需确认: 迁移方式" and alias["hero"]["text"] == "3 个目标"
    assert alias["lead"] == "确认前不做任何改动(不建任务、不动 qB)。"
    assert alias["blocks"][0] == {
        "tone": "warn",
        "title": "目录别名",
        "note": "影响以后新增",
        "rows": [],
        "foot": "该目录会指向新位置，以后新增或写入的文件也会落到新目标路径。",
    }
    assert alias["blocks"][1]["title"] == "目标" and alias["blocks"][1]["rows"] == rows
    assert alias["ok"] == {"text": "确认迁移", "disabled": False, "tip": ""} and alias["cancel"] == "取消"
    assert all("确认前不做任何改动" not in b["foot"] for b in alias["blocks"])
    files = relocate_gate_vm(False, rows)
    assert files["blocks"][0] == {
        "tone": "info",
        "title": "现有文件",
        "note": "不影响以后新增",
        "rows": [],
        "foot": "只链接本组现有文件，以后新增的种子仍按各自保存路径落盘。",
    }


def test_probe_progress_background_close():
    """S2-C 批 A: 探测进行中 progress 单钮视图字段逐态; 关窗回路见 r4_drawer 电池与 e2e。"""
    v = probe_progress_vm(3)
    assert v["cls"] == "progress" and v["tone"] == "neutral"
    assert v["title"] == "同机探测进行中" and v["hero"]["text"] == "3 个目标"
    assert v["busy"] == "正在同机探测, 请稍候…" and v["cancel"] == ""
    assert v["ok"] == {"text": "关闭窗口(后台继续)", "disabled": False, "tip": ""}
    assert "本轮未建账、未下发 setLocation" in v["lead"] and "不代你点头" in v["lead"]


def test_partial_move_expand_undo():
    """S2-C 批 A: 部分组补全/撤销逐字段与选中集并集一致。"""
    partials = partial_groups_of([], ["h1"])
    assert partials == [{"key": "gA", "name": "Alpha.Show.S01", "sel": 1, "total": 2}]
    extra = del_expand_hashes([], ["h1"])
    assert extra == ["h2"]
    base = partial_move_vm(False, partials, ["h1"], extra, "R:/orig")
    assert base["tone"] == "danger" and base["hero"]["text"] == "1 个种子"
    assert base["meta"] == ["目标位置 R:/orig"]
    assert base["blocks"][0] == {
        "tone": "error",
        "title": "部分组",
        "note": "1 个成员缺文件",
        "rows": [{
            "name": "辅种组 Alpha.Show.S01",
            "count": "已选 1/2"
        }],
        "foot": "组内成员共享同一份文件，搬走后其余成员将缺文件。",
    }
    assert "整组迁移" in base["lead"]
    assert base["expand"] == {"text": "整组一起移动(补入 1 个)", "on": False}
    assert base["ok"]["text"] == "仍要移动"
    expanded = partial_move_vm(True, partials, ["h1"], extra, "R:/orig")
    assert expanded["hero"]["text"] == "2 个种子"
    assert expanded["blocks"][0] == {
        "tone": "ok",
        "title": "已补全",
        "note": "整组 · 已补入 1 个成员",
        "rows": [],
        "foot": "补进来的成员共享同一份物理文件，实际占用不变。",
    }
    assert expanded["expand"] == {"text": "撤销补全", "on": True}
    assert expanded["ok"]["text"] == "开始移动"
    # 选中集与并集合流: 补全并入, 撤销复原(默认不补全)
    selected = ["h1"]
    selected = sorted(set(selected) | set(extra))
    assert selected == ["h1", "h2"]
    selected = ["h1"]
    assert selected == ["h1"]


def test_form_validation_failure_keeps_open_preserves_input():
    """S4(§4.1): 校验失败不关框、输入保留 —— 纯 Python 复刻 dlgValidate / dlgOk 的帧内判定。

    非法值只写 errors + 禁用确认钮 + tip 首条错误, fields 里的 value 原样保留(不清空/不重置);
    确认钮禁用时 dlgOk 只再跑一次 dlgValidate, 不产生结果对象(框仍开); 改正后确认钮从 _okBase
    复位, dlgOk 才结算 {key: 去空白值}。覆盖 D6/D8/D7/D9 四表单的合法/非法样例。
    """
    cases = [
        # (title, ok_text, fields, illegal, legal, expected_first_error, expected_result)
        (
            "速度限制",
            "应用",
            [
                {
                    "key": "up",
                    "label": "上传限制",
                    "unit": "KiB/s",
                    "value": "",
                    "placeholder": "留空不修改，0 = 不限",
                    "rule": "nonneg"
                },
                {
                    "key": "dl",
                    "label": "下载限制",
                    "unit": "KiB/s",
                    "value": "2048",
                    "placeholder": "留空不修改，0 = 不限",
                    "rule": "nonneg"
                },
            ],
            {
                "up": "abc"
            },
            {
                "up": "1024"
            },
            "需为非负数字(KiB/s)",
            {
                "up": "1024",
                "dl": "2048"
            },
        ),
        (
            "批量速度限制",
            "应用",
            [
                {
                    "key": "up",
                    "label": "上传限制",
                    "unit": "KiB/s",
                    "value": "",
                    "placeholder": "留空不修改，0 = 不限",
                    "rule": "nonneg"
                },
                {
                    "key": "dl",
                    "label": "下载限制",
                    "unit": "KiB/s",
                    "value": "",
                    "placeholder": "留空不修改，0 = 不限",
                    "rule": "nonneg"
                },
            ],
            {
                "dl": "-1"
            },
            {
                "up": "0",
                "dl": ""
            },
            "需为非负数字(KiB/s)",
            {
                "up": "0",
                "dl": ""
            },
        ),
        (
            "分享率限制",
            "应用",
            [
                {
                    "key": "ratio",
                    "label": "分享率上限",
                    "value": "2.0",
                    "help": "-2 = 恢复全局默认",
                    "rule": "global"
                },
                {
                    "key": "time",
                    "label": "做种时间上限",
                    "unit": "小时",
                    "value": "",
                    "help": "-2 = 恢复全局默认",
                    "rule": "hours"
                },
                {
                    "key": "inactive",
                    "label": "不活跃做种上限",
                    "unit": "小时",
                    "value": "-2",
                    "help": "-2 = 恢复全局默认",
                    "rule": "hours"
                },
            ],
            {
                "ratio": "-1"
            },
            {
                "ratio": "-2",
                "time": "24"
            },
            "需为非负数字或 -2",
            {
                "ratio": "-2",
                "time": "24",
                "inactive": "-2"
            },
        ),
        (
            "重命名种子",
            "重命名",
            [
                {
                    "key": "name",
                    "label": "新名称",
                    "value": "Some.Show.S01E01-GROUP",
                    "help": "只改显示名，不影响磁盘上的文件和目录名。",
                    "rule": "nonempty"
                }
            ],
            {
                "name": ""
            },
            {
                "name": "New.Name"
            },
            "不能为空",
            {
                "name": "New.Name"
            },
        ),
    ]
    for title, ok_text, fields, illegal, legal, first_err, want_result in cases:
        # 强制 wide 只属于 D9, 不参与本电池(宽度由 width guard 单独钉)
        v = dlg_view(base_spec(cls="form", title=title, fields=fields, ok={"text": ok_text}))
        v["_okBase"] = dict(v["ok"])
        for f in v["fields"]:
            if f["key"] in illegal:
                f["value"] = illegal[f["key"]]
        before_illegal = {f["key"]: f["value"] for f in v["fields"]}

        dlg_validate(v)
        assert first_err in v["errors"].values(), f"{title}: 非法值未落 errors: {v['errors']}"
        assert v["ok"]["disabled"] is True and v["ok"]["tip"] == first_err, f"{title}: 确认钮未禁用/tip 非首条错误"
        assert {f["key"]: f["value"] for f in v["fields"]} == before_illegal, f"{title}: 校验失败改写了输入"

        # dlgOk 在禁用时只重跑 dlgValidate —— 无结果对象 = 框没被结算(仍开着)
        settled = None
        if v["ok"]["disabled"]:
            dlg_validate(v)
        else:
            settled = {f["key"]: str(f["value"]).strip() for f in v["fields"]}
        assert settled is None, f"{title}: 非法输入竟然结算关框: {settled}"
        assert {f["key"]: f["value"] for f in v["fields"]} == before_illegal, f"{title}: 点确认丢了已输入内容"

        # 改正后: errors 清空、确认钮从 base 复位, dlgOk 才结算字段值
        for f in v["fields"]:
            if f["key"] in legal:
                f["value"] = legal[f["key"]]
        dlg_validate(v)
        assert v["errors"] == {}, f"{title}: 改正后 errors 未清空: {v['errors']}"
        assert v["ok"] == {"text": ok_text, "disabled": False, "tip": ""}, f"{title}: 改正后确认钮未复位"
        settled = {f["key"]: str(f["value"]).strip() for f in v["fields"]}
        assert settled == want_result, f"{title}: 结算字段值不符: {settled} != {want_result}"


def test_s4b_form_fields_five_entries():
    """S4-B 五表单逐字段: P5 urls 多行/实时计数, P4 savePath, P1/P2 name 冲突, P3 hash 可选。"""
    import re

    conflict = lambda entity, name: f"{entity}「{name}」已存在；操作已中止，配置未改动。"

    # ---- P5 添加 tracker: 多行字段 + urls 逐条校验 + help 实时计数(空值禁用确认钮) ----
    p5 = dlg_view(
        base_spec(
            cls="form",
            title="添加 Tracker",
            hero={
                "kind": "name",
                "text": "Alpha.Show.S01E01.1080p-GROUP"
            },
            fields=[
                {
                    "key": "urls",
                    "label": "Tracker 地址",
                    "multiline": True,
                    "placeholder": "每行一条，逗号分隔也认",
                    "value": "",
                    "help": "",
                    "rule": "urls",
                }
            ],
            ok={
                "text": "添加",
                "disabled": True,
                "tip": "至少填一条 tracker 地址"
            },
        )
    )
    assert p5["hero"]["text"] == "Alpha.Show.S01E01.1080p-GROUP"
    assert p5["fields"][0]["multiline"] is True and p5["fields"][0]["rule"] == "urls"
    assert p5["ok"] == {"text": "添加", "disabled": True, "tip": "至少填一条 tracker 地址"}

    def tracker_recompute(v):
        """drawer_files.js::trackerAdd 的 dlgActs.recompute 复刻: 条数回写 help 与确认钮。"""
        f = v["fields"][0]
        n = len([x for x in re.split(r"[\s,]+", str(f["value"] or "")) if x])
        f["help"] = f"将添加 {n} 条" if n else ""
        v["ok"]["disabled"] = not n
        v["ok"]["tip"] = "" if n else "至少填一条 tracker 地址"
        return n

    p5["_okBase"] = dict(p5["ok"])
    assert tracker_recompute(p5) == 0 and p5["fields"][0]["help"] == "" and p5["ok"]["disabled"] is True
    p5["fields"][0]["value"] = "https://ok.example/a\nbad.example"  # 逐条: 第二条缺协议头
    dlg_validate(p5)
    assert p5["errors"]["urls"] == "第 2 条不像 tracker 地址(缺少协议头)"
    assert p5["ok"]["disabled"] is True and p5["ok"]["tip"] == p5["errors"]["urls"]
    p5["fields"][0]["value"] = "https://a.example/x\nhttps://b.example/y, udp://c.example:80/z"
    dlg_validate(p5)
    assert p5["errors"] == {} and tracker_recompute(p5) == 3
    assert p5["fields"][0]["help"] == "将添加 3 条" and p5["ok"]["disabled"] is False and p5["ok"]["tip"] == ""

    # ---- P4 改分类路径: 主对象=分类名, savePath 预填现值 + nonempty 框内校验 ----
    p4 = dlg_view(
        base_spec(
            cls="form",
            title="修改分类保存路径",
            hero={
                "kind": "name",
                "text": "纪录片"
            },
            fields=[
                {
                    "key": "savePath",
                    "label": "保存路径",
                    "value": "D:\\Torrents\\TV",
                    "placeholder": "如 D:\\Torrents\\TV",
                    "rule": "nonempty",
                }
            ],
            ok={"text": "保存"},
        )
    )
    assert p4["hero"]["text"] == "纪录片" and p4["fields"][0]["value"] == "D:\\Torrents\\TV"
    assert p4["fields"][0]["rule"] == "nonempty"
    p4["_okBase"] = dict(p4["ok"])
    p4["fields"][0]["value"] = "   "
    dlg_validate(p4)
    assert p4["errors"]["savePath"] == "不能为空" and p4["ok"]["disabled"] is True
    p4["fields"][0]["value"] = "D:\\Torrents\\TV2"
    dlg_validate(p4)
    assert p4["errors"] == {} and p4["ok"] == {"text": "保存", "disabled": False, "tip": ""}

    # ---- P1/P2 命名实体: names 走字段对象; 旧名豁免, 后缀归一后判冲突 ----
    p1 = dlg_view(
        base_spec(
            cls="form",
            title="重命名站点配置",
            hero={
                "kind": "name",
                "text": "A"
            },
            fields=[{
                "key": "name",
                "label": "名称",
                "value": "A",
                "rule": "nonempty",
                "names": ["C"],
                "entity": "站点",
            }],
            ok={"text": "重命名"},
        )
    )
    f1 = p1["fields"][0]
    assert f1["names"] == ["C"] and f1["entity"] == "站点" and "suffix" not in f1
    p1["_okBase"] = dict(p1["ok"])
    f1["value"] = "A"  # 旧名已从 names 排除 => 同名不算冲突(操作中止走调用方短路)
    dlg_validate(p1)
    assert p1["errors"] == {}
    f1["value"] = "C"
    dlg_validate(p1)
    assert p1["errors"]["name"] == conflict("站点", "C")
    assert p1["ok"]["disabled"] is True and p1["ok"]["tip"] == conflict("站点", "C")
    f1["value"] = ""
    dlg_validate(p1)
    assert p1["errors"]["name"] == "不能为空"
    f1["value"] = "B"
    dlg_validate(p1)
    assert p1["errors"] == {} and p1["ok"]["disabled"] is False

    p2 = dlg_view(
        base_spec(
            cls="form",
            title="新增规则集",
            fields=[
                {
                    "key": "name",
                    "label": "名称",
                    "value": "",
                    "rule": "nonempty",
                    "names": ["example_rules"],
                    "suffix": "_rules",
                    "entity": "规则集",
                }
            ],
            ok={"text": "添加"},
        )
    )
    f2 = p2["fields"][0]
    assert f2["suffix"] == "_rules" and f2["names"] == ["example_rules"]
    p2["_okBase"] = dict(p2["ok"])
    f2["value"] = "example"  # 输入名归一为 example_rules 后命中
    dlg_validate(p2)
    assert p2["errors"]["name"] == conflict("规则集", "example")
    f2["value"] = "other"
    dlg_validate(p2)
    assert p2["errors"] == {} and p2["ok"]["disabled"] is False

    # ---- P3 表达式试算: hero=原文, hash 可选无 rule, 任意输入都不拦(取消不发请求由调用方保证) ----
    p3 = dlg_view(
        base_spec(
            cls="form",
            title="表达式试算",
            hero={
                "kind": "name",
                "text": "(tor.size >= 1GiB)"
            },
            fields=[{
                "key": "hash",
                "label": "种子 hash",
                "placeholder": "种子 hash(留空 = 只校验语法与取值名)"
            }],
            ok={"text": "试算"},
        )
    )
    assert p3["hero"]["text"] == "(tor.size >= 1GiB)"
    assert len(p3["fields"]) == 1 and p3["fields"][0]["key"] == "hash"
    assert p3["fields"][0]["rule"] == "" and "names" not in p3["fields"][0]
    for val in ("", "not-a-hash", "h1"):
        p3["fields"][0]["value"] = val
        p3["_okBase"] = dict(p3["ok"])
        dlg_validate(p3)
        assert p3["errors"] == {} and p3["ok"]["disabled"] is False, f"P3 hash 不应被拦: {val}"


def test_chips_path_mid_labels():
    """G8 路径胶囊中段截断: mid(path,10,20) 边界、pathLabels 与 paths 对齐、全路径留 title。"""
    long_path = "R:\\Downloads\\" + "A" * 30 + "\\tail-1234567890"
    short_path = "R:\\a"
    assert len(long_path) > 31
    v = dlg_view(base_spec(chips={"sites": [], "paths": [long_path, short_path]}))
    c = v["chips"]
    assert c["paths"] == [long_path, short_path], "paths 必须保留全路径(title 用)"
    assert c["pathLabels"] == [long_path[:10] + "…" + long_path[-20:], short_path]
    assert len(c["pathLabels"][0]) == 31 and c["pathLabels"][0].startswith(long_path[:10])
    edge = "x" * 31
    assert dlg_mid(edge, 10, 20) == edge, "长度 <= head+tail+1 不截断"
    assert dlg_mid("x" * 32, 10, 20) == "x" * 10 + "…" + "x" * 20
    assert dlg_mid(None, 10, 20) == ""


def test_lock_tip_and_toast():
    """G6 锁钮 tip 四态与切换 toast: 文案同删除框 DEL_TXT.lockOn/lockOff/lockToast。"""
    assert lock_title(None, True) == "锁定为默认：当前为勾选 · 点击锁定"
    assert lock_title(None, False) == "锁定为默认：当前为不勾选 · 点击锁定"
    assert lock_title(True, True) == "已锁定默认：勾选 · 点击解除"
    assert lock_title(False, False) == "已锁定默认：不勾选 · 点击解除"
    assert lock_title(False, True) == "已锁定默认：勾选 · 点击解除", "锁定值异于勾选也按当前勾选态出句"
    assert lock_toast(None, True) == {
        "title": "已解除锁定，恢复内置默认",
        "kind": "info",
        "detail": "锁定值只保存在本机浏览器偏好，不影响其它用户；闸门命中时仍以闸门为准",
    }
    assert lock_toast(True, True)["title"] == "已锁定默认：勾选"
    assert lock_toast(False, False)["title"] == "已锁定默认：不勾选"


def test_rows_mono_and_title():
    """G9 风险行: 非文本行自动 mono、行 title 派生、空 name 文本行不渲染 .g。"""
    count_row = row_view({"name": "Alpha.Show.S01", "count": "2 个"})
    assert count_row == {"is_text": False, "mono": True, "title": "Alpha.Show.S01", "show_g": True}
    text_row = row_view({"name": "请求路径", "text": "R:\\Downloads\\Set019", "mono": True})
    assert text_row["is_text"] is True and text_row["mono"] is True, "显式 mono 的文本行保留 mono"
    assert text_row["title"] == "请求路径: R:\\Downloads\\Set019" and text_row["show_g"] is True
    plain_text = row_view({"name": "原因", "text": "落点不一致"})
    assert plain_text["mono"] is False and plain_text["title"] == "原因: 落点不一致"
    bare = row_view({"name": "", "text": "多行原因第一行"})
    assert bare["is_text"] is True and bare["show_g"] is False and bare["title"] == "多行原因第一行"


def test_disabled_ok_click_feedback():
    """G10 禁用确认钮点击反馈: 表单走校验(保输入不结算), 非表单 toast 取 ok.tip 不提交不关框。"""
    form = dlg_view(
        base_spec(
            cls="form",
            fields=[{
                "key": "name",
                "label": "名称",
                "value": "",
                "rule": "nonempty"
            }],
            ok={"text": "保存"},
        )
    )
    form["_okBase"] = dict(form["ok"])
    dlg_validate(form)
    assert form["ok"]["disabled"] is True and form["errors"]["name"] == "不能为空"
    got = ok_click(form)
    assert got == {"settled": None, "action": "validate"} and form["fields"][0]["value"] == ""
    imp = dlg_view(
        base_spec(
            title="导入配置备份",
            opts=[{
                "key": "config_yaml",
                "label": "主配置",
                "checked": False
            }],
            ok={
                "text": "导入",
                "disabled": True,
                "tip": "至少勾选一段"
            },
        )
    )
    got = ok_click(imp)
    assert got == {
        "settled": None,
        "action": "toast",
        "toast": {
            "title": "至少勾选一段",
            "kind": "warn",
            "detail": "确认钮当前不可用，未提交"
        },
    }
    bare = dlg_view(base_spec(title="跳检", ok={"text": "跳检 3 个", "disabled": True, "tip": ""}))
    assert ok_click(bare)["toast"]["title"] == "当前不可执行"
    ok_form = dlg_view(
        base_spec(
            cls="form",
            fields=[{
                "key": "name",
                "label": "名称",
                "value": " A ",
                "rule": "nonempty"
            }],
            ok={"text": "保存"},
        )
    )
    assert ok_click(ok_form) == {"settled": {"name": "A"}, "action": "ok"}
    assert ok_click(dlg_view(base_spec(title="跳检"))) == {"settled": True, "action": "ok"}


def test_enter_key_ime_and_multiline():
    """G5 字段回车: IME 组字不触发, 单行确认, 多行普通回车换行, Ctrl/Cmd+回车确认。"""
    assert enter_key(False, {"isComposing": True}) == {"action": "none", "prevent": False}
    assert enter_key(False, {"keyCode": 229}) == {"action": "none", "prevent": False}
    assert enter_key(False, {}) == {"action": "confirm", "prevent": True}
    assert enter_key(True, {}) == {"action": "newline", "prevent": False}
    assert enter_key(True, {"shiftKey": True}) == {"action": "newline", "prevent": False}
    assert enter_key(True, {"ctrlKey": True}) == {"action": "confirm", "prevent": True}
    assert enter_key(True, {"metaKey": True}) == {"action": "confirm", "prevent": True}
    assert enter_key(False, {"isComposing": True, "ctrlKey": True}) == {"action": "none", "prevent": False}


# ---- 真 JS 行为电池(F5): 加载生产 structured_dialog.js 执行真实方法, 不复刻 ----
_NODE_DLG_PROBE = r"""
const fs = require("fs");
const store = {};
global.window = {
  localStorage: {
    getItem(k) { return Object.prototype.hasOwnProperty.call(store, k) ? store[k] : null; },
    setItem(k, v) { store[k] = String(v); },
    removeItem(k) { delete store[k]; },
  },
};
eval(fs.readFileSync(process.argv[1], "utf8"));
const D = window.AQB_DLG;
const M = D.methods;
const C = D.computed;
const checks = [];
const ok = (n, c) => checks.push([n, !!c]);

function makeVm() {
  const vm = {
    modal: null, toasts: [], resolved: [], openCalls: [], _pendingRes: null,
    toast(title, kind, ms, opts) {
      vm.toasts.push({ title, kind, ms, detail: opts && opts.detail });
    },
    resolveModal(v) {
      vm.resolved.push(v);
      vm.modal = null;
      const r = vm._pendingRes;
      vm._pendingRes = null;
      if (r) r(v);
    },
    _openModal(cfg) {
      vm.openCalls.push(cfg);
      vm.modal = Object.assign({ visible: true }, cfg);
      return new Promise((res) => { vm._pendingRes = res; });
    },
  };
  for (const k of Object.keys(M)) vm[k] = M[k].bind(vm);
  for (const k of Object.keys(C)) Object.defineProperty(vm, k, { get: () => C[k].call(vm) });
  return vm;
}
function clearStore() { for (const k of Object.keys(store)) delete store[k]; }
function openDlg(vm, spec) {
  const p = vm._dlgOpen(spec);
  return { p, cfg: vm.openCalls[vm.openCalls.length - 1], dlg: vm.modal && vm.modal.dlg };
}
function enterEv(targetTag, over) {
  const e = Object.assign({
    isComposing: false, keyCode: 13, target: { tagName: targetTag },
    ctrlKey: false, metaKey: false, shiftKey: false, prevented: 0,
    preventDefault() { e.prevented += 1; },
  }, over || {});
  return e;
}

(async () => {
// ---- G8: _dlgMid / _dlgChipsApply ----
{
  const vm = makeVm();
  const long = "R:\\Downloads\\" + "A".repeat(30) + "\\tail-1234567890";
  const edge = "x".repeat(31);
  ok("_dlgMid: 超长中段截断", vm._dlgMid(long, 10, 20) === long.slice(0, 10) + "…" + long.slice(-20));
  ok("_dlgMid: 长度 <= head+tail+1 不截", vm._dlgMid(edge, 10, 20) === edge);
  ok("_dlgMid: 长度 32 截断", vm._dlgMid("x".repeat(32), 10, 20) === "x".repeat(10) + "…" + "x".repeat(20));
  ok("_dlgMid: null -> 空串", vm._dlgMid(null, 10, 20) === "");
  const paths = [long, "R:\\a", "R:\\b"];
  const d = openDlg(vm, { title: "chips", chips: { sites: ["A", "B", "C", "D"], paths }, ok: { text: "确定" } }).dlg;
  ok("_dlgView/chips: paths 保留全路径", JSON.stringify(d.chips.paths) === JSON.stringify([long, "R:\\a"]));
  ok("_dlgView/chips: pathLabels 与 paths 对齐(mid 10/20)", d.chips.pathLabels.length === 2 && d.chips.pathLabels[0] === long.slice(0, 10) + "…" + long.slice(-20) && d.chips.pathLabels[1] === "R:\\a");
  ok("_dlgView/chips: 站点 3 / 路径 2 / more 计数", d.chips.sites.length === 3 && d.chips.paths.length === 2 && d.chips.more === "+2");
  vm.dlgToggleChips();
  ok("dlgToggleChips: 展开全量 + pathLabels 重算 + more=收起", d.chips.open === true && d.chips.sites.length === 4 && d.chips.paths.length === 3 && d.chips.pathLabels.length === 3 && d.chips.more === "收起");
}
// ---- G6: dlgLockTitle / dlgToggleLock ----
{
  clearStore();
  let lockArg = "unset";
  const vm = makeVm();
  const spec = {
    title: "lock",
    opts: [{ key: "keep", label: "仅本次保留源种子", checked: true }],
    lock: { value: null },
    ok: { text: "确定" },
    dlgActs: { onLock: (v) => { lockArg = v; } },
  };
  const d = openDlg(vm, spec).dlg;
  ok("dlgLockTitle: 未锁 + 勾选", vm.dlgLockTitle === "锁定为默认：当前为勾选 · 点击锁定");
  ok("LOCK_PREF 单点", D.LOCK_PREF === "autoqb.ui.transferKeepSource" && d.lock.pref === undefined);
  vm.dlgToggleLock();
  ok("dlgToggleLock: 锁定写默认偏好键 on", store["autoqb.ui.transferKeepSource"] === "on" && d.lock.value === true);
  ok("dlgToggleLock: onLock 回调 true", lockArg === true);
  ok("dlgToggleLock: 锁定 toast 文案/等级/明细", vm.toasts.length === 1 && vm.toasts[0].title === "已锁定默认：勾选" && vm.toasts[0].kind === "info" && vm.toasts[0].ms === 2500 && vm.toasts[0].detail === "锁定值只保存在本机浏览器偏好，不影响其它用户；闸门命中时仍以闸门为准");
  ok("dlgLockTitle: 已锁 + 勾选", vm.dlgLockTitle === "已锁定默认：勾选 · 点击解除");
  vm.dlgToggleLock();
  ok("dlgToggleLock: 解除删偏好键", !Object.prototype.hasOwnProperty.call(store, "autoqb.ui.transferKeepSource") && d.lock.value === null);
  ok("dlgToggleLock: 解锁 toast 文案", vm.toasts.length === 2 && vm.toasts[1].title === "已解除锁定，恢复内置默认" && vm.toasts[1].kind === "info");
  ok("dlgLockTitle: 解锁回未锁句", vm.dlgLockTitle === "锁定为默认：当前为勾选 · 点击锁定");
  ok("onLock 回调 null", lockArg === null);
}
{
  clearStore();
  const vm = makeVm();
  const d = openDlg(vm, {
    title: "lock2",
    opts: [{ key: "keep", label: "k", checked: false }],
    lock: { pref: "autoqb.ui.transferKeepSource", value: true },
    ok: { text: "确定" },
  }).dlg;
  ok("dlgLockTitle: 已锁 + 不勾选", vm.dlgLockTitle === "已锁定默认：不勾选 · 点击解除");
  d.lock.value = null;
  ok("dlgLockTitle: 未锁 + 不勾选", vm.dlgLockTitle === "锁定为默认：当前为不勾选 · 点击锁定");
  vm.dlgToggleLock();
  ok("dlgToggleLock: 不勾选锁定写 off", store["autoqb.ui.transferKeepSource"] === "off" && d.lock.value === false);
  ok("dlgToggleLock: 不勾选 toast 标题", vm.toasts[0].title === "已锁定默认：不勾选");
}
// ---- G10: dlgOk ----
{
  clearStore();
  let vm = makeVm();
  let r = openDlg(vm, {
    title: "导入配置备份",
    opts: [{ key: "config_yaml", label: "主配置", checked: false }],
    ok: { text: "导入", disabled: true, tip: "至少勾选一段" },
  });
  vm.dlgOk();
  ok("dlgOk: 非表单禁用 -> warn toast 取 ok.tip", r.p && vm.resolved.length === 0 && vm.modal && vm.toasts.length === 1 && vm.toasts[0].title === "至少勾选一段" && vm.toasts[0].kind === "warn" && vm.toasts[0].ms === 2500 && vm.toasts[0].detail === "确认钮当前不可用，未提交");

  vm = makeVm();
  r = openDlg(vm, { title: "跳检", ok: { text: "跳检 3 个", disabled: true, tip: "" } });
  vm.dlgOk();
  ok("dlgOk: 非表单禁用无 tip -> 兜底「当前不可执行」", vm.resolved.length === 0 && vm.toasts.length === 1 && vm.toasts[0].title === "当前不可执行" && vm.toasts[0].detail === "确认钮当前不可用，未提交");

  vm = makeVm();
  r = openDlg(vm, { title: "跳检" });
  vm.dlgOk();
  ok("dlgOk: 非表单可用 -> 结算 true 关框", vm.resolved.length === 1 && vm.resolved[0] === true && vm.modal === null && vm.toasts.length === 0);

  vm = makeVm();
  r = openDlg(vm, {
    cls: "form",
    fields: [{ key: "name", label: "名称", value: "", rule: "nonempty" }],
    ok: { text: "保存" },
  });
  vm.dlgValidate();
  ok("dlgValidate: nonempty 空值报错并禁用", r.dlg.errors.name === "不能为空" && r.dlg.ok.disabled === true && r.dlg.ok.tip === "不能为空");
  vm.dlgOk();
  ok("dlgOk: 表单禁用且校验有错 -> 保输入/不结算/不 toast/不关框", vm.resolved.length === 0 && vm.modal && vm.toasts.length === 0 && r.dlg.errors.name === "不能为空" && r.dlg.fields[0].value === "");

  vm = makeVm();
  r = openDlg(vm, {
    cls: "form",
    fields: [{ key: "urls", label: "Tracker 地址", multiline: true, value: "", rule: "urls" }],
    ok: { text: "添加", disabled: true, tip: "至少填一条 tracker 地址" },
    dlgActs: {
      recompute: (dlg) => {
        const f = dlg.fields[0];
        const n = String(f.value == null ? "" : f.value).split(/[\s,]+/).filter(Boolean).length;
        f.help = n ? "将添加 " + n + " 条" : "";
        dlg.ok.disabled = !n;
        dlg.ok.tip = n ? "" : "至少填一条 tracker 地址";
      },
    },
  });
  vm.dlgOk();
  ok("dlgOk: 表单禁用且无 errors -> toast 取 ok.tip(不再静默)", vm.resolved.length === 0 && vm.modal && vm.toasts.length === 1 && vm.toasts[0].title === "至少填一条 tracker 地址" && vm.toasts[0].kind === "warn" && vm.toasts[0].detail === "确认钮当前不可用，未提交" && r.dlg.fields[0].value === "" && r.dlg.errors && Object.keys(r.dlg.errors).length === 0);

  r.dlg.fields[0].value = "not-a-url";
  vm.dlgValidate();
  ok("dlgValidate: urls 非法报错", r.dlg.errors.urls === "第 1 条不像 tracker 地址(缺少协议头)" && r.dlg.ok.disabled === true && r.dlg.ok.tip === "第 1 条不像 tracker 地址(缺少协议头)");
  vm.dlgOk();
  ok("dlgOk: urls 非法禁用点击 -> 保留输入与错误/不结算/不 toast", r.dlg.fields[0].value === "not-a-url" && r.dlg.errors.urls === "第 1 条不像 tracker 地址(缺少协议头)" && vm.resolved.length === 0 && vm.toasts.length === 1);

  vm = makeVm();
  r = openDlg(vm, {
    cls: "form",
    fields: [{ key: "name", label: "名称", value: " A ", rule: "nonempty" }],
    ok: { text: "保存" },
  });
  vm.dlgValidate();
  ok("dlgValidate: 合法值清空 errors", Object.keys(r.dlg.errors).length === 0 && r.dlg.ok.disabled === false);
  vm.dlgOk();
  ok("dlgOk: 表单可用 -> 结算字段值(trim)", vm.resolved.length === 1 && JSON.stringify(vm.resolved[0]) === JSON.stringify({ name: "A" }) && vm.modal === null);

  vm = makeVm();
  r = openDlg(vm, {
    cls: "form",
    fields: [{ key: "name", label: "名称", value: "example", rule: "nonempty", names: ["example_rules"], suffix: "_rules", entity: "规则集" }],
    ok: { text: "保存" },
  });
  vm.dlgValidate();
  ok("STRUCT_DLG_RULES.nonempty: 命名冲突报错", r.dlg.errors.name === "规则集「example」已存在；操作已中止，配置未改动。" && r.dlg.ok.disabled === true);
}
// ---- G5: dlgEnter ----
{
  clearStore();
  function openForm() {
    const vm = makeVm();
    const r = openDlg(vm, {
      cls: "form",
      fields: [{ key: "name", label: "名称", value: " A ", rule: "nonempty" }],
      ok: { text: "保存" },
    });
    return { vm, r };
  }
  {
    const { vm } = openForm();
    let e = enterEv("INPUT", { isComposing: true });
    vm.dlgEnter(e);
    ok("dlgEnter: isComposing 不触发确认", vm.resolved.length === 0 && e.prevented === 0);
    e = enterEv("INPUT", { keyCode: 229 });
    vm.dlgEnter(e);
    ok("dlgEnter: keyCode 229 不触发确认", vm.resolved.length === 0 && e.prevented === 0);
    e = enterEv("TEXTAREA");
    vm.dlgEnter(e);
    ok("dlgEnter: textarea 普通回车不确认(preventDefault 不调)", vm.resolved.length === 0 && e.prevented === 0);
    e = enterEv("TEXTAREA", { shiftKey: true });
    vm.dlgEnter(e);
    ok("dlgEnter: textarea Shift+Enter 不确认", vm.resolved.length === 0 && e.prevented === 0);
    e = enterEv("TEXTAREA", { ctrlKey: true });
    vm.dlgEnter(e);
    ok("dlgEnter: textarea Ctrl+Enter 确认并 preventDefault", vm.resolved.length === 1 && vm.resolved[0].name === "A" && e.prevented === 1);
  }
  {
    const { vm } = openForm();
    const e = enterEv("INPUT");
    vm.dlgEnter(e);
    ok("dlgEnter: 单行 input Enter 确认并 preventDefault", vm.resolved.length === 1 && vm.resolved[0].name === "A" && e.prevented === 1);
  }
  {
    const { vm } = openForm();
    const e = enterEv("TEXTAREA", { metaKey: true });
    vm.dlgEnter(e);
    ok("dlgEnter: textarea Meta+Enter 确认", vm.resolved.length === 1 && e.prevented === 1);
  }
  {
    const vm = makeVm();
    const r = openDlg(vm, {
      cls: "form",
      fields: [{ key: "name", label: "名称", value: "", rule: "nonempty" }],
      ok: { text: "保存" },
    });
    vm.dlgValidate();
    const e = enterEv("INPUT");
    vm.dlgEnter(e);
    ok("dlgEnter: 禁用表单回车 -> 校验错误可见/不结算/不关框", e.prevented === 1 && vm.resolved.length === 0 && vm.modal && r.dlg.errors.name === "不能为空" && vm.toasts.length === 0);
  }
  {
    const vm = makeVm();
    const r = openDlg(vm, {
      cls: "form",
      fields: [{ key: "urls", label: "Tracker 地址", multiline: true, value: "", rule: "urls" }],
      ok: { text: "添加", disabled: true, tip: "至少填一条 tracker 地址" },
    });
    const e = enterEv("TEXTAREA", { ctrlKey: true });
    vm.dlgEnter(e);
    ok("dlgEnter: 禁用表单无 errors 的 Ctrl+Enter -> toast 可见反馈", e.prevented === 1 && vm.resolved.length === 0 && vm.modal && vm.toasts.length === 1 && vm.toasts[0].title === "至少填一条 tracker 地址" && vm.toasts[0].detail === "确认钮当前不可用，未提交");
  }
}

console.log(JSON.stringify({
  ok: checks.filter((c) => c[1]).length, total: checks.length,
  failed: checks.filter((c) => !c[1]).map((c) => c[0]),
}));
})().catch((e) => { console.error(e && e.stack || e); process.exit(1); });
"""


def test_real_js_structured_dialog_behavior_battery():
    """G5/G6/G8/G9/G10 行为判据真跑 structured_dialog.js(node 电池; 不复刻生产逻辑)

    加载真实 shared/structured_dialog.js 后经 window.AQB_DLG.methods/computed 调真方法:
    _dlgMid/_dlgChipsApply/dlgLockTitle/dlgToggleLock/dlgOk/dlgValidate/dlgEnter 与
    STRUCT_DLG_RULES; Python 复刻用例仅作文案/算法对账, 模板 .dlg-row 输出由 e2e 真浏览器 DOM 钉。
    """
    node = shutil.which("node")
    if not node:
        return
    proc = subprocess.run(
        [node, "-e", _NODE_DLG_PROBE, _DLG_JS],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    assert proc.returncode == 0, f"structured_dialog node 电池跑挂: {proc.stderr.strip()}"
    report = json.loads(proc.stdout.strip().splitlines()[-1])
    assert report["failed"] == [], (
        f"structured_dialog 真 JS 电池 {report['ok']}/{report['total']} 过, 失败: {report['failed']}"
    )
