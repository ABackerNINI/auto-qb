"""test_webui_structured_dialog_battery 测试计划: S1b 结构化弹窗行为层纯 Python 对账电池
(计划 26-12-13-1656 §3.3 视图模型 / §3.7 回执口径 / §4.1 S1 验收)。前端逻辑在
shared/structured_dialog.js 与 shared/ui_receipt.js, 本文件逐函数复刻成纯 Python(不 import
前端、不启浏览器), 用固定目标集与固定 spec 逐字段钉住形状与文案。

复刻面: 视图模型 base 默认值 + chips 截断(站点 3 / 路径 2) + 主对象分段; 四类形态
(confirm/form/notice/progress)逐字段; 即时校验五规则(nonempty/nonneg/hours/global/urls)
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
"""

GIB = 2**30

# ---- 固定目标集(fixture 内联, 纯内存, 不依赖后端/文件) ----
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


def chips_apply(chips):
    """structured_dialog.js _dlgChipsApply: 截断 + more 隐藏计数, 展开用全量。"""
    sites, paths = chips["_allSites"], chips["_allPaths"]
    s_n = len(sites) if chips["open"] else min(3, len(sites))
    p_n = len(paths) if chips["open"] else min(2, len(paths))
    chips["sites"] = sites[:s_n]
    chips["paths"] = paths[:p_n]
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
        "nonempty":
            lambda val, f: "" if val else "不能为空",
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
    assert c["more"] == "+4" and c["collapse"] is False  # (5-3)+(4-2)=4
    c["open"] = not c["open"]
    chips_apply(c)
    assert c["sites"] == ["HHan", "HDSky", "PTP", "BLU", "FNP"] and len(c["paths"]) == 4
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
