"""文档形态守卫 (2026-09-24 随 plans/reports 入库 W4 落地; 协议见 memory-bank/conventions/doc-forms.md)。

守什么: 四形态协议里最贵的失败模式是「制品的登记与实体脱钩」—— 索引不是生成物、meta 缺失、
状态词漂移、dark 口径靠人眼、认领链只活在散文里。这些都是纯静态判定, 用测试守住成本极低。

范围: `memory-bank/plans/` 与 `memory-bank/reports/` 的 HTML 制品 + 四形态主键 (`doc-topic` / `**Topics:**`)
的覆盖与认领链 (2026-11-08 重构 W3: plans/reports 的 `_index.md` 退役, 索引类守阵随之删除)。

## 测试计划

- test_plans_reports_have_no_md: `plans/` 与 `reports/` 里除 `_index.md` 外没有 `.md` (制品一律单文件 HTML); 点名存档特例白名单 `ARCHIVE_MD_EXCEPTIONS` 例外且特例文件必须真实在场 (2026-11-17 用户拍板, 保真优先保 .md)
- test_artifacts_meta_complete: 每份计划/报告的 `doc-*` meta 齐且 `doc-type` 与所在目录一致
- test_body_meta_mirror_consistency: 正文 `.meta` 镜像行与 head doc-* 一致; doc-status 允许 head 状态词+括注, 未含镜像块的件豁免 (issue 26-12-15-0143, 2026-12-16 定口径)
- test_status_vocabulary: `doc-status` ∈ 5 词表 (`Open` / `In Progress` / `Done` / `Dropped` / `Superseded`)
- test_reports_are_done: report 出厂即 `Done`, 停在 `Open`/`In Progress` 判红 (退役走 `Dropped`/`Superseded`); 手写头部把 report 写成 `In Progress` 的漏翻在此判红 (2026-12-12)
- test_doc_map_flags_unknown_status: `gen_doc_map.check_status_vocabulary` 表外值退码 1 / 合法值与空值放行
- test_status_vocabulary_is_single_point: 生成器与守卫引用同一份 `_common.DOC_STATUSES` (不手抄副本)
- test_new_artifact_naming: `doc-added ≥ 26-09-24` 的新件必须带 type token (`YY-MM-DD-HHMM-<type>-<topic>.html`)
- test_artifacts_are_dark: 每份计划/报告都含 `color-scheme: dark` (dark 口径从人眼变机检)
- test_doc_topics_complete: 四形态任一文档缺 `doc-topic` / `**Topics:**` 即红 (旧覆盖测试的补漏版)
- test_doc_map_live_rotation: 全完结专题在默认视图只留名 (轮转), `--all` 仍全量
- test_doc_map_name_list_never_splits_keys: 名录折行以专题名为原子, 含空格的复合键不被撕断 (2026-10-18)
- test_doc_map_flags_composite_topic_key: 逗号复合键 / 非 kebab 主键判红, 单 kebab 与空值放行; 真实语料零违例 (issue 26-10-18-0858 拍板2)
- test_issue_topics_present: 每条 issue 都有 `doc-topic` (否则会从专题视图里静默漏掉)
- test_claim_chain_is_bidirectional: 声明了 `doc-refs` / `**Refs:**` 的件, 目标必须存在且反向声明
- test_claim_chain_missing_target_hints_separator: ref 含视觉分隔符报「目标不存在」时, 报错自带英文逗号分隔提示 (issue 26-10-03-0746)
- test_empty_refs_line_is_not_a_ref: 空 `**Refs:**` 行视为未声明不吞下一行 (issue 26-11-06-0415), 带值行含 CRLF 正常取值; 模板不再输出空 Refs 行
- test_doc_map_task_binding_slugs_boundaries: docmap task 段 `_issue_slugs` 两边界, 多 issue 逗号分隔一字不丢、零 issue 留空值不猜身份 (26-12-10)
- test_doc_see_forward_edge_visible: doc-see 正向 (A see B) 机检全绿, 读时闭包在视图画出 A->B 与 B->A 两条边 (单向声明不要求 B 反向声明)
- test_doc_see_missing_target_flagged: doc-see 目标不存在判红
- test_doc_see_self_reference_flagged: doc-see 指向自己判红
- test_doc_see_overlaps_doc_refs_flagged: doc-see 与本件 doc-refs 重叠判红 (相关与认领互斥)
- test_doc_see_out_of_mb_target_flagged: doc-see 指向 memory-bank 外的件判红 (与「目标范围」一致)
- test_doc_see_missing_pitfall_flagged: 指向不存在的坑档判红 (pitfalls/ 是活目标族, 不按死亡根豁免)
- test_doc_see_duplicate_meta_flagged: 多行 doc-see meta 判红 (与多行 doc-refs 同口径)
- test_doc_see_real_mb_backfills_clean: 真实 memory-bank 的 check_see_links 全绿, 两对首例回填在册 (纳入回归)

(2026-11-08 重构 W3: 原 CLOSED_KEEP 出口 2 条守阵与 plans/reports 索引退役同批删除 —— 无生成物可守。)
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
MB = ROOT / "memory-bank"
PLANS = MB / "plans"
REPORTS = MB / "reports"
ISSUES = MB / "issues"
SKILL_SCRIPTS = ROOT / ".agents" / "skills" / "memory-bank" / "scripts"

# 5 词表单点在 skill 的 `_common.DOC_STATUSES` (生成器与守卫同源, 不手抄) —— 见 kb.pit show doc-status-meta
if str(SKILL_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SKILL_SCRIPTS))
import _common  # noqa: E402
from _common import DOC_STATUSES as STATUSES  # noqa: E402

META_RE = re.compile(r'<meta name="(doc-[a-z]+)" content="([^"]*)">')
# 正文 .meta 镜像块 (2026-12-16 定口径, issue 26-12-15-0143): 模板在正文封面把 doc-* 双写成
# `<b>doc-*</b> 值` 镜像行, 容器两种形态 `<div class="meta">` / `<p class="meta">`。
BODY_META_BLOCK_RE = re.compile(r'<(?:div|p) class="meta">(.*?)</(?:div|p)>', re.S)
BODY_MIRROR_RE = re.compile(r'<b>(doc-[a-z]+)</b>\s*([^<]*)')
# 命名协议从 2026-09-24 起对新件生效; 存量 51 份豁免 (改名引用面远超收益 —— 见计划 §03)
NAMING_FROM = "26-09-24"
NEW_NAME_RE = re.compile(r"^\d{2}-\d{2}-\d{2}-\d{4}-(?:plan|report)-[a-z0-9]+(?:-[a-z0-9]+)*\.html$")

KIND_DIRS = {"plan": PLANS, "report": REPORTS}

# 存档特例白名单 (2026-11-17 用户拍板): 经用户显式授权原样拷入的外仓档案, 保真优先保 .md
# (件头「收编注记」声明特例; 不扩到目录级, 新特例须逐件点名 —— 白名单单点在这里)。
# 26-11-17-0010-report-skill-portability.md 的特例已随本仓收编件转 HTML 壳批(820bda57, 两路线
# 合流取 HTML 侧)清出 —— 白名单暂空, 机制保留, 新特例逐件点名。
ARCHIVE_MD_EXCEPTIONS: set[str] = set()


def _artifacts() -> list[Path]:
    out: list[Path] = []
    for directory in (PLANS, REPORTS):
        out.extend(sorted(p for p in directory.glob("*.html")))
    return out


def _meta(path: Path) -> dict[str, str]:
    return dict(META_RE.findall(path.read_text(encoding="utf-8")))


def test_plans_reports_have_no_md() -> None:
    """`plans/` 与 `reports/` 是 HTML 制品目录 —— 白名单外出现 `.md` 即违规 (2026-09-15 存量违规已随 W1 清掉)。

    白名单是逐件点名的存档特例(件头「收编注记」声明特例), 且特例文件必须真实在场 ——
    特例被删/挪走时先同步清理白名单, 不留死条目。
    """
    strays = [
        p.relative_to(ROOT).as_posix() for directory in (PLANS, REPORTS) for p in sorted(directory.glob("*.md"))
        if p.name != "_index.md" and p.relative_to(ROOT).as_posix() not in ARCHIVE_MD_EXCEPTIONS
    ]
    assert not strays, "制品目录里出现 .md (计划/报告一律单文件 HTML):\n  " + "\n  ".join(strays)
    stale = sorted(name for name in ARCHIVE_MD_EXCEPTIONS if not (ROOT / name).is_file())
    assert not stale, f"白名单特例文件已不在场 (请同步清理白名单):\n  " + "\n  ".join(stale)


def test_artifacts_meta_complete() -> None:
    """`doc-*` meta 齐 (type / topic / status / added / updated) 且 `doc-type` 与目录一致。"""
    problems = []
    for path in _artifacts():
        meta = _meta(path)
        expected = "plan" if path.parent == PLANS else "report"
        for key in ("doc-type", "doc-topic", "doc-status", "doc-added", "doc-updated"):
            if not meta.get(key):
                problems.append(f"{path.name}: 缺 {key}")
        if meta.get("doc-type") and meta["doc-type"] != expected:
            problems.append(f"{path.name}: doc-type={meta['doc-type']} 与目录不符 (应为 {expected})")
    assert not problems, "制品 meta 不完整:\n  " + "\n  ".join(problems)


def test_body_meta_mirror_consistency() -> None:
    """正文 `.meta` 镜像行与 head doc-* 一致 (issue 26-12-15-0143, 2026-12-16 定口径)。

    模板在正文封面把 doc-added / doc-updated / doc-status 人工双写成 `<b>doc-*</b> 值` 镜像行,
    `kb.bump` 只抬 head 时正文会停在旧值 (存量 12 份已随本守卫清理)。口径: 只对含镜像块的件
    生效 (存量无块件豁免); 镜像了的 doc-* 键与 head 逐字一致, 唯 `doc-status` 允许以 head
    状态词开头后接括注 (如 `Done(P1/P2 已实施验收)`) —— 版本史细节活在正文, 不进镜像。
    守卫活在 pytest (提交闸门 `gen_doc_map --check` 不查镜像), 纯文档轮靠收尾 test.full 兜底。
    """
    problems = []
    for path in _artifacts():
        text = path.read_text(encoding="utf-8")
        head = dict(META_RE.findall(text))
        for block in BODY_META_BLOCK_RE.findall(text):
            for key, raw in BODY_MIRROR_RE.findall(block):
                value = raw.strip().rstrip("·").strip()
                hval = head.get(key, "")
                if not hval:
                    problems.append(f"{path.name}: 正文镜像 {key}={value!r} 但 head 缺该 meta")
                elif key == "doc-status":
                    if value != hval and not re.match(re.escape(hval) + r"\s*\(", value):
                        problems.append(f"{path.name}: 正文镜像 {key}={value!r} 不以 head 状态词 {hval!r} 开头")
                elif value != hval:
                    problems.append(f"{path.name}: 正文镜像 {key}={value!r} != head {hval!r}")
    assert not problems, "正文 .meta 镜像与 head 漂移 (口径见 memory-bank/conventions/attachments/doc-forms-body-meta-mirror.md):\n  " + "\n  ".join(
        problems
    )


def test_status_vocabulary() -> None:
    """状态词只允许 5 词表 —— 双轨词 (Pending / Completed / Fixed / WontFix / Duplicate) 一律非法。"""
    bad = []
    for path in _artifacts():
        status = _meta(path).get("doc-status", "")
        if status not in STATUSES:
            bad.append(f"{path.name}: doc-status={status!r}")
    assert not bad, f"状态词不在 5 词表 {STATUSES} 内:\n  " + "\n  ".join(bad)


def test_reports_are_done() -> None:
    """report 出厂即 `Done` (`doc-forms.md` 状态词节): 停在 `Open`/`In Progress` 判红, 退役只走 `Dropped`/`Superseded`。"""
    bad = []
    for path in sorted(REPORTS.glob("*.html")):
        status = _meta(path).get("doc-status")
        if status is None:
            bad.append(f"{path.name}: 缺 doc-status meta")
        elif status not in ("Done", "Dropped", "Superseded"):
            bad.append(f"{path.name}: doc-status={status!r}")
    assert not bad, "report 不得停在 Open/In Progress (出厂即 Done, 退役只走 Dropped/Superseded):\n  " + "\n  ".join(bad)


def test_new_artifact_naming() -> None:
    """2026-09-24 起的新件必须 `YY-MM-DD-HHMM-<type>-<topic>.html`; 存量按 `doc-added` 豁免。"""
    bad = []
    for path in _artifacts():
        added = _meta(path).get("doc-added", "")
        if added >= NAMING_FROM and not NEW_NAME_RE.match(path.name):
            bad.append(f"{path.name}: doc-added={added} 属新件, 命名须带 type token")
    assert not bad, "新件命名不合协议:\n  " + "\n  ".join(bad)


def test_artifacts_are_dark() -> None:
    """dark 口径 (`conventions/webui.md`) 从「靠人眼」变机检 —— 每份制品都要有 `color-scheme: dark`。"""
    bad = [path.name for path in _artifacts() if "color-scheme: dark" not in path.read_text(encoding="utf-8")]
    assert not bad, "下列制品缺 `color-scheme: dark`(dark 主题违规):\n  " + "\n  ".join(bad)


def _load_generator(name: str):
    """在进程内加载 skill 生成器 —— 本项目测试禁止起子进程 (`tests/sidefx.py` 会记账)。"""
    if str(SKILL_SCRIPTS) not in sys.path:
        sys.path.insert(0, str(SKILL_SCRIPTS))
    return __import__(name)


def test_doc_topics_complete() -> None:
    """主键纪律 (2026-09-29 随 `_doc-map.md` 物化退役重写): 四形态任一文档缺 doc-topic / **Topics:** 即红。

    旧「覆盖 100%」实现把声明过的 topic 集合对物化文本做 `t not in text` 判断, 空主键因
    `"" in text` 恒真被静默放过; 现在直接列出缺主键的文档。
    """
    gen = _load_generator("gen_doc_map")
    orphans = [f"{i['form']}: {i['link']}" for i in gen.collect(MB) if not i["topic"]]
    assert not orphans, "下列文档缺跨形态主键 (doc-topic / **Topics:**):\n  " + "\n  ".join(orphans)


def test_doc_map_live_rotation() -> None:
    """轮转口径: 活跃**多件**专题默认视图给全行; 全完结专题与单件专题只列名; `--all` 仍全量。"""
    gen = _load_generator("gen_doc_map")
    items = gen.collect(MB)
    live_text, all_text = gen.render_live(items), gen.render_all(items)
    for topic, group in gen.group_by_topic(items).items():
        has_line = f"- **{topic}**" in live_text
        if len(group) > 1 and gen.is_live(group):
            assert has_line, f"{topic} 有未完结件, 默认视图丢了全行"
        else:
            assert not has_line, f"{topic} 是单件或已完结, 默认视图不应有全行 (轮转失效)"
            assert topic in live_text, f"{topic} 连名录里都没有 (覆盖断裂)"
        assert topic in all_text, f"{topic} 未出现在 --all 全量视图"

    # B5b: task 段显式带 key 与绑定 issue slug (doc-topic 只管分组, 与 key 互不决定)。
    yaml_tasks = [
        item for item in items
        if item["form"] == "task" and item["link"].endswith(".yaml") and item.get("key") and item.get("issues")
    ]
    assert yaml_tasks, "机器区 task 未进 docmap 读面"
    sample = yaml_tasks[0]
    seg = gen._segments([sample])
    assert f"key={sample['key']}" in seg, f"task 段缺 key: {seg}"
    slugs = [m.group("slug") for ref in sample["issues"] if (m := _common.ISSUE_FILE_RE.match(Path(ref).name))]
    assert slugs, "样本 task 必须绑定至少一条合规 issue"
    assert f"issues={','.join(slugs)}" in seg, f"issue slug 未进 task 段: {seg}"


def test_doc_map_task_binding_slugs_boundaries() -> None:
    """`_issue_slugs` 两个边界: 多 issue 逗号分隔一字不丢, 零 issue 留空值 (不猜身份)。"""
    gen = _load_generator("gen_doc_map")
    base = {"form": "task", "topic": "t", "status": "Open", "stamp": "26-12-10-0000", "title": "t"}

    multi = {
        **base,
        "link":
            "tasks/multi.yaml",
        "key":
            "multi",
        "issues":
            [
                "memory-bank/issues/26-12-10-0001-bug-slug1.html",
                "memory-bank/issues/26-12-10-0002-bug-slug2.html",
            ],
    }
    multi_seg = gen._segments([multi])
    assert "key=multi issues=slug1,slug2" in multi_seg, f"多 issue 必须逗号分隔: {multi_seg}"

    zero = {**base, "link": "tasks/zero.yaml", "key": "zero", "issues": []}
    zero_seg = gen._segments([zero])
    assert zero_seg.endswith("key=zero issues="), f"零 issue 必须留空值: {zero_seg}"


def test_doc_map_name_list_never_splits_keys() -> None:
    """名录折行以专题名为原子: 含空格的复合键拼到折行边界也不得从中间撕断 (2026-10-18)。

    旧按字节位 rfind 折行会把 "topic-alpha, topic-beta" 撕成两行, 使 `topic in live_text`
    判定与 --topic 跳转失效; 触发条件是名录长度 (任何新增单件专题名都可能推动边界)。
    """
    gen = _load_generator("gen_doc_map")
    filler = "a" * (gen.NAME_WRAP - 5)  # 占位到边界前, 迫使折行落在复合键上
    lines = gen._name_list([filler, "topic-alpha, topic-beta", "tail"])
    text = "\n".join(lines)
    assert "topic-alpha, topic-beta" in text
    assert len(lines) >= 2  # 确实发生了折行, 不是没折


def test_doc_map_flags_composite_topic_key() -> None:
    """主键形态纪律 (2026-10-18, issue 26-10-18-0858 拍板2): 逗号复合键 / 非 kebab 判红, 单 kebab 与空值放行。

    拍板2(维持单主键口径, 生成器不拆键)后, 机检单点下沉到 gen_doc_map.check_topic_key_shape ——
    与认领链 (2026-10-03)、状态词表 (2026-10-16) 同款路径: 校验只活在 pytest 时, 纯文档轮
    (test.quick 闸门 match 只盯 src/tests) 会漏。tasks 的 `**Topics:**` 与四形态 `doc-topic`
    同一正则; 空值 (缺主键) 归 check_topics 管, 本函数只判形态。存量 8 份已于同轮回归单主键,
    真实语料必须零违例。
    """
    gen = _load_generator("gen_doc_map")
    base = {"form": "task", "topic": "t", "status": "Done", "stamp": "26-10-18-1010", "title": "t"}
    bad = {**base, "link": "tasks/x.md", "topic": "webui-detail-panel-redesign, webui-drawer-templates"}
    assert gen.check_topic_key_shape([bad]) == 1, "逗号复合键必须判红"
    ok = {**base, "link": "tasks/y.md", "topic": "webui-detail-table-rebuild"}
    empty = {**base, "link": "tasks/z.md", "topic": ""}
    assert gen.check_topic_key_shape([ok, empty]) == 0, "单 kebab 与空值(归 check_topics)应放行"
    real = [
        f"{i['form']}: {i['link']} → {i['topic']!r}"
        for i in gen.collect(MB) if i["topic"] and not gen.KEBAB_RE.fullmatch(i["topic"])
    ]
    assert not real, "真实语料仍有非 kebab 主键:\n  " + "\n  ".join(real)


def test_issue_topics_present() -> None:
    """issue 缺 `doc-topic` 会从专题视图里静默漏掉 —— 与 plans/reports/tasks 同一条主键纪律。"""
    missing = [p.name for p in sorted(ISSUES.glob("*.html")) if not _meta(p).get("doc-topic")]
    assert not missing, "下列 issue 缺 doc-topic:\n  " + "\n  ".join(missing)


def test_claim_chain_is_bidirectional() -> None:
    """认领链 (issue ↔ 档案 ↔ 计划) 双向可查: 声明了引用就必须被反向声明, 缺链即红。

    2026-10-03 机检单点下沉到 gen_doc_map.check_claim_chain —— 此前校验只活在 pytest, 纯文档轮
    (test.quick 闸门 match 只盯 src/tests) 的单向链一路绿灯入库 (657366c3, 见
    issues/26-10-03-0521); 下沉后提交闸门 (gen_doc_map --check) 全轮次覆盖, 本测试与其同源复验。
    声明方 = 四形态全量 (旧实现漏扫 issue 声明方); 只校验**声明过引用**的件, 未声明天然豁免。
    """
    gen = _load_generator("gen_doc_map")
    problems = gen.check_claim_chain(gen.collect(MB), ROOT, MB)
    assert not problems, "认领链不闭环:\n  " + "\n  ".join(problems)


def test_claim_chain_missing_target_hints_separator() -> None:
    """ref 含视觉分隔符时报错必须自带「英文逗号分隔」提示 —— 解析只认逗号, 但报错要自解释 (issue 26-10-03-0746)。"""
    gen = _load_generator("gen_doc_map")
    base = {"form": "issue", "topic": "t", "status": "Open", "stamp": "26-10-03-0746", "title": "t"}
    sep_item = {**base, "link": "issues/x.html", "refs": ["memory-bank/plans/a.html · memory-bank/plans/b.html"]}
    problems = gen.check_claim_chain([sep_item], ROOT, MB)
    assert len(problems) == 1, f"视觉分隔符 case 应恰好报一条: {problems}"
    assert "视觉分隔符" in problems[0] and "英文逗号" in problems[0], problems[0]
    plain_item = {**base, "link": "issues/x.html", "refs": ["memory-bank/plans/no-such-file.html"]}
    problems = gen.check_claim_chain([plain_item], ROOT, MB)
    assert len(problems) == 1, f"普通断链 case 应恰好报一条: {problems}"
    assert "视觉分隔符" not in problems[0], problems[0]


def test_empty_refs_line_is_not_a_ref(tmp_path: Path) -> None:
    """空 `**Refs:**` 行视为未声明 —— TASK_REFS_RE 的 `\\s*` 曾跨行把下一行标题吞成 ref,
    `test_claim_chain_is_bidirectional` 对 kb.new 旧模板形态(自带空 Refs 行)的新档案误红
    (issue 26-11-06-0415)。修法: 正则只吃同行空白; 模板不再输出空 Refs 行 (与存量惯例一致)。
    """
    gen = _load_generator("gen_doc_map")
    empty = tmp_path / "empty.md"
    empty.write_text("**Topics:** t\n**Refs:**\n\n## 原始请求\n", encoding="utf-8")
    assert gen._refs_of(empty) == [], "空 Refs 行必须视为未声明, 不得吞下一行标题"
    filled = tmp_path / "filled.md"
    filled.write_text("**Topics:** t\n**Refs:** memory-bank/tasks/x.md\r\n\r\n## 原始请求\r\n", encoding="utf-8")
    assert gen._refs_of(filled) == ["memory-bank/tasks/x.md"], "带值行正常取值 (CRLF 亦然)"
    for name in ("task.md", "baseline.md", "slice.md", "pitfall.md"):
        tpl = (ROOT / ".agents" / "skills" / "memory-bank" / "templates" / name).read_text(encoding="utf-8")
        assert not re.search(
            r"^\*\*Refs:\*\*\s*$", tpl, re.MULTILINE
        ), f"{name} 不得再输出空 **Refs:** 行 (issue 26-11-06-0415)"


def test_doc_map_flags_unknown_status() -> None:
    """提交闸门侧的词表校验 (B 补强): 表外值退码 1, 合法值与空值放行。"""
    gen = _load_generator("gen_doc_map")
    ok = {"form": "plan", "status": "Open", "link": "plans/a.html", "topic": "t"}
    blank = {"form": "plan", "status": "", "link": "plans/a.html", "topic": "t"}
    draft = {"form": "plan", "status": "Draft", "link": "plans/a.html", "topic": "t"}
    fixed = {"form": "issue", "status": "Fixed", "link": "issues/b.html", "topic": "t"}
    assert gen.check_status_vocabulary([ok]) == 0
    assert gen.check_status_vocabulary([blank]) == 0
    assert gen.check_status_vocabulary([draft]) == 1
    assert gen.check_status_vocabulary([fixed]) == 1


def test_status_vocabulary_is_single_point() -> None:
    """5 词表只有 `_common.DOC_STATUSES` 一处 —— 生成器与守卫 import 同一对象, 不手抄副本。"""
    assert _load_generator("gen_doc_map").DOC_STATUSES is _common.DOC_STATUSES
    assert STATUSES is _common.DOC_STATUSES


def _see_stub(tmp_path: Path) -> tuple[Path, Path]:
    """最小 memory-bank: plan a / issue b / task t.md, 且 b <-> t.md 是闭合认领链。

    给 `check_claim_chain` 留一个校验对象 (空库 fail-closed 判红), 让 `--check` 能整体跑绿;
    doc-see 用例只在 plan a 上按需加声明。
    """
    root = tmp_path
    mb = root / "memory-bank"
    for sub in ("plans", "reports", "issues", "tasks"):
        (mb / sub).mkdir(parents=True, exist_ok=True)
    (mb / "issues" / "b.html").write_text(
        "<!DOCTYPE html>\n<html lang=\"zh-CN\"><head><meta charset=\"UTF-8\">\n"
        "<meta name=\"issue-slug\" content=\"b\">\n"
        "<meta name=\"issue-stamp\" content=\"26-12-13-1100\">\n"
        "<meta name=\"issue-type\" content=\"bug\">\n"
        "<meta name=\"doc-topic\" content=\"t\">\n"
        "<meta name=\"issue-status\" content=\"Open\">\n"
        "<meta name=\"doc-refs\" content=\"memory-bank/tasks/t.md\">\n"
        "<meta name=\"doc-see\" content=\"\">\n"
        "<title>stub issue b</title></head><body></body></html>\n",
        encoding="utf-8",
    )
    (mb / "tasks" / "t.md").write_text(
        "# t — stub\n\n**Status:** In Progress\n**Topics:** t\n**Refs:** memory-bank/issues/b.html\n",
        encoding="utf-8",
    )
    return root, mb


def _plan_html(refs: str = "", see: str = "") -> str:
    return (
        "<!DOCTYPE html>\n<html lang=\"zh-CN\"><head><meta charset=\"UTF-8\">\n"
        "<meta name=\"doc-type\" content=\"plan\">\n"
        "<meta name=\"doc-topic\" content=\"t\">\n"
        "<meta name=\"doc-status\" content=\"Open\">\n"
        "<meta name=\"doc-added\" content=\"26-12-13-1000\">\n"
        "<meta name=\"doc-updated\" content=\"26-12-13-1000\">\n"
        f"<meta name=\"doc-refs\" content=\"{refs}\">\n"
        f"<meta name=\"doc-see\" content=\"{see}\">\n"
        "<title>stub plan a</title></head><body></body></html>\n"
    )


def test_doc_see_forward_edge_visible(tmp_path: Path) -> None:
    """正向: A 写 doc-see B, 机检全绿 (等价 --check); 读时闭包在视图里画出 A->B 与 B->A (单向声明, 不要求 B 反向声明)。"""
    gen = _load_generator("gen_doc_map")
    root, mb = _see_stub(tmp_path)
    (mb / "plans" / "a.html").write_text(_plan_html(see="memory-bank/issues/b.html"), encoding="utf-8")
    items = gen.collect(mb)
    # 等价 `--check` 的几条判据 (gen_doc_map.main 只读 sys.argv, 进程内直调 check 函数, 同既有守卫做法)
    assert gen.check_see_links(items, root, mb) == [], "合法 doc-see 不得判红"
    assert gen.check_claim_chain(items, root, mb) == [], "桩认领链必须闭合"
    assert gen.check_task_cardinality(items, root, mb) == [], "桩无多 task 声明"
    assert gen.check_duplicate_declarations(mb) == [], "无多行声明"
    # 读时对称闭包: A 行出现 see 段指向 B; B 行也出现反向 see 段指向 A
    closure = gen._see_closure(items, gen.collect_see(mb), "memory-bank")
    text = gen.render_all(items, closure)
    assert "see [26-12-13-1100](issues/b.html)" in text, f"plan a 行缺 see 段指向 B: {text}"
    assert "see [26-12-13-1000](plans/a.html)" in text, f"issue b 行缺反向 see 段指向 A: {text}"


def test_doc_see_missing_target_flagged(tmp_path: Path) -> None:
    """目标不存在: doc-see 指向不存在的件判红。"""
    gen = _load_generator("gen_doc_map")
    root, mb = _see_stub(tmp_path)
    (mb / "plans" / "a.html").write_text(_plan_html(see="memory-bank/issues/nope.html"), encoding="utf-8")
    problems = gen.check_see_links(gen.collect(mb), root, mb)
    assert len(problems) == 1 and "目标不存在" in problems[0], problems


def test_doc_see_self_reference_flagged(tmp_path: Path) -> None:
    """自我引用: doc-see 指向本件判红。"""
    gen = _load_generator("gen_doc_map")
    root, mb = _see_stub(tmp_path)
    (mb / "plans" / "a.html").write_text(_plan_html(see="memory-bank/plans/a.html"), encoding="utf-8")
    problems = gen.check_see_links(gen.collect(mb), root, mb)
    assert len(problems) == 1 and "自我引用" in problems[0], problems


def test_doc_see_overlaps_doc_refs_flagged(tmp_path: Path) -> None:
    """与认领互斥: 同一对件既写 doc-see 又进本件 doc-refs 判红。"""
    gen = _load_generator("gen_doc_map")
    root, mb = _see_stub(tmp_path)
    (mb / "plans" / "a.html"
    ).write_text(_plan_html(refs="memory-bank/issues/b.html", see="memory-bank/issues/b.html"), encoding="utf-8")
    problems = gen.check_see_links(gen.collect(mb), root, mb)
    assert len(problems) == 1 and "重叠" in problems[0], problems


def test_doc_see_out_of_mb_target_flagged(tmp_path: Path) -> None:
    """目标须在 memory-bank 内: doc-see 指向库外件判红 (即使该件真实存在, 与「相关引用」目标范围一致)。"""
    gen = _load_generator("gen_doc_map")
    root, mb = _see_stub(tmp_path)
    (root / "config.yml").write_text("redline: true\n", encoding="utf-8")
    (mb / "plans" / "a.html").write_text(_plan_html(see="config.yml"), encoding="utf-8")
    problems = gen.check_see_links(gen.collect(mb), root, mb)
    assert len(problems) == 1 and "memory-bank 内" in problems[0], problems


def test_doc_see_missing_pitfall_flagged(tmp_path: Path) -> None:
    """坑档是活目标族: 指向不存在的坑档 doc-see 判红, 不得被 pitfalls/ 死亡根豁免吞掉。"""
    gen = _load_generator("gen_doc_map")
    root, mb = _see_stub(tmp_path)
    (mb / "pitfalls" / "_data" / "testing").mkdir(parents=True, exist_ok=True)
    (mb / "plans" /
     "a.html").write_text(_plan_html(see="memory-bank/pitfalls/_data/testing/nope.yaml"), encoding="utf-8")
    problems = gen.check_see_links(gen.collect(mb), root, mb)
    assert len(problems) == 1 and "目标不存在" in problems[0], problems


def test_doc_see_duplicate_meta_flagged(tmp_path: Path) -> None:
    """多行 doc-see meta 判红 (与多行 doc-refs 同口径, 复发 8 形态)。"""
    gen = _load_generator("gen_doc_map")
    root, mb = _see_stub(tmp_path)
    html = _plan_html().replace(
        '<meta name="doc-see" content="">',
        '<meta name="doc-see" content="">\n<meta name="doc-see" content="memory-bank/issues/b.html">',
    )
    (mb / "plans" / "a.html").write_text(html, encoding="utf-8")
    problems = gen.check_duplicate_declarations(mb)
    assert any("doc-see" in p and "plans/a.html" in p for p in problems), problems


def test_doc_see_real_mb_backfills_clean() -> None:
    """真实 memory-bank 的 doc-see 纳入回归: check_see_links 对全库必须空, 且两对首例仍在册。

    与认领链的 test_claim_chain_is_bidirectional 同口径 —— 首例回填若写错路径/与目标重叠,
    全库 check_see_links 即红; 若 doc-see 行被整条删除, 下方在册断言即红 (空声明会假绿)。
    """
    gen = _load_generator("gen_doc_map")
    problems = gen.check_see_links(gen.collect(MB), ROOT, MB)
    assert not problems, "真实库相关引用不闭环:\n  " + "\n  ".join(problems)
    see_map = gen.collect_see(MB)
    assert "memory-bank/issues/26-12-12-1456-refactor-webui-receipt-text-branch.html" in see_map.get(
        "plans/26-12-12-1431-plan-webui-delete-dialog-rework.html", []
    )
    assert "memory-bank/issues/26-12-13-1836-docs-kb-see-backfill.html" in see_map.get(
        "plans/26-12-13-1836-plan-kb-see-form.html", []
    )
