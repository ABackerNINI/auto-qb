"""跨形态专题视图查询 CLI (只打印, 不写文件) —— 「一件事的全部材料」入口。

> 注记 (2026-11-08 重构 W3): kb.docmap 视图命令已随 26-11-08 重构退役; 本脚本仅作认领链守卫
> (gen_doc_map --check, 挂 kb.check 与提交闸门) 与死引用跳过 (RETIRED_REF_ROOTS)。视图打印
> (无参 / --topic / --all / --forks) 仅存留为只读查询能力, 不再收录为命令。

一行一专题: 列出该专题名下的 issue / 计划 / 报告 / 档案与各自状态。
2026-09-29 起 `_doc-map.md` 物化视图退役 (写热点 + `index-auto` cap 反复触顶, 复盘见
kb.pit show cap-counting-index-auto-cap「生成式跨形态视图」条的收口注记), 改为查询时现算 —— 命名沿用
`gen_*` 前缀与 gen_active_recent.py / gen_baseline_recent.py 对齐, 但**本脚本不写任何文件**。

数据源 (单点在 collect()):
    plans / reports : `<meta name="doc-topic">` + `doc-status` + `doc-added`
    issues          : `<meta name="doc-topic">` + `issue-status`
    tasks           : 存量 `.md` 读 `**Topics:**` + `**Status:**`; 新 `.yaml` 读 schema 单点
                      `topic` / `status` (时间戳取文件名日期)
    认领链          : HTML `<meta name="doc-refs">` + md `**Refs:**` 行 (仓库根相对路径, 逗号分隔);
                      task YAML 读 `plan` + `issues` 字段 (`task_yaml.refs_of` 单点);
                      --check 校验双向闭环, 2026-10-03 起; 单点自 tests/test_docs_forms.py 下沉;
                      P2 基数守卫: 机器区 plan/issue 最多一个 task YAML ref, YAML 的 plan/issues
                      必须与该声明一致 (豁免/存量零 ref 不算错)
    相关引用        : HTML `<meta name="doc-see">` (非认领的相关引用, 仓库根相对, 逗号分隔);
                      collect_see() 独立收集, 不进 collect() 本体键集合 (本体 7 键是闸门/守阵单点);
                      单向声明 + 读时对称闭包; --check 校验目标在库内 / 目标存在 / 非自引用 / 不与本件
                      doc-refs 重叠 (见 check_see_links)

用法 (从仓库根; `<skill-dir>` = 加载 memory-bank skill 时它实际所在的目录):
    python <skill-dir>/scripts/gen_doc_map.py                   默认: 活跃多件专题全行, 完结/单件专题只列名
    python <skill-dir>/scripts/gen_doc_map.py --topic <key>     单专题全行 (出件前先查主键是否已有)
    python <skill-dir>/scripts/gen_doc_map.py --all             全量全行 (等价退役的物化视图, 审计用)
    python <skill-dir>/scripts/gen_doc_map.py --check           主键纪律 + 状态词表 + 认领链双向: 任一违规退码 1 (挂 kb.check 与提交闸门)
    python <skill-dir>/scripts/gen_doc_map.py --forks           近似主键提示 (子串包含), 只提示不判红

轮转口径 (「生成器内轮转完结专题」): 状态 ∈ TERMINAL_STATUSES 为完结。默认视图只给**活跃多件
专题**全行; 全完结专题退成名录, 单件专题永远只列名 (无跨形态材料可对照, 详见各形态 `_index.md`)
—— 视图大小跟着**活工作**走, 不跟历史总量走。未知 / 缺失状态一律按**活跃**算 (宁多展示不漏活口)。
WARN: 不生成任何依赖当前时钟的内容; 判新旧读条目自带的时间戳, 不靠脚本。
"""
from __future__ import annotations

import argparse
import html
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import task_yaml  # noqa: E402  (task YAML 的 schema/认领链读取单点)
from _common import (  # noqa: E402
    DOC_STATUSES,
    ISSUE_FILE_RE,
    TASK_STATUSES,
    TERMINAL_DOC_STATUSES,
    find_root,
    resolve_mb_dir,
    split_refs,
)

FORM_ORDER = ("issue", "plan", "report", "task")
FORM_CN = {"issue": "issue", "plan": "计划", "report": "报告", "task": "档案"}
NO_KEY = "(无主键)"
META_RE = re.compile(r'<meta name="([a-z-]+)" content="([^"]*)">')
TITLE_RE = re.compile(r"<title>(.*?)</title>", re.MULTILINE | re.DOTALL)
TASK_TITLE_RE = re.compile(r"^#\s+(\S+)\s*[—-]\s*(.+?)\s*$", re.MULTILINE)
TASK_TOPICS_RE = re.compile(r"^\*\*Topics:\*\*\s*(.+)$", re.MULTILINE)
TASK_STATUS_RE = re.compile(r"\*\*Status:\*\*\s*(In Progress|Open|Done|Dropped)")
KEBAB_RE = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")
# 26-12-03 D12: Updated 统一到 `YYYY-MM-DD HH:MM` —— 截到分, 否则认领链 stamp 精度回退。
TASK_UPDATED_RE = re.compile(r"\*\*Updated:\*\*\s*(\d{4}-\d{2}-\d{2}(?:\s+\d{2}:\d{2})?)")
STAMP_RE = re.compile(r"^(\d\d-\d\d-\d\d)-(\d{4})-")
HTML_REFS_RE = re.compile(r'<meta name="doc-refs" content="([^"]*)">')
# 相关引用 (非认领): 形态与 doc-refs 对齐, 只认 HTML 三形态的 meta (见 collect_see / check_see_links)。
HTML_SEE_RE = re.compile(r'<meta name="doc-see" content="([^"]*)">')
# `\s*` 会跨行: 空 **Refs:** 行(旧模板默认形态)后随的下一行标题被吞成 ref, 认领链机检误红
# (issue 26-11-06-0415) —— 只吃同行空白 `[^\S\n]`(含 \r, CRLF 不受影响), 空行即视为未声明。
TASK_REFS_RE = re.compile(r"^\*\*Refs:\*\*[^\S\n]*(.+)$", re.MULTILINE)
# refs 多目标的唯一合法分隔符是英文逗号; 这些视觉分隔符常见误用, 命中即进报错提示 (issue 26-10-03-0746)
VISUAL_SEP_RE = re.compile(r"[·、;；|｜]")
NAME_WRAP = 4000  # 名录折行宽度, 只影响换行 —— 零信息损失 (150→400→4000 三轮收口, 见 git 历史; 折行以专题名为原子, 2026-10-18 修名称被撕断)

# 2026-11-08 重构移除的路径根 (memory-bank 相对; 计划 26-11-08-1625 §01 移除层 + D2「git 历史即冷库」)。
# 历史件(issues/plans/reports/tasks)的 doc-refs/Refs 指向这些根的引用**不修**(D2: 历史件正文零改动),
# 认领链校验按「已知死亡」跳过 —— 不算闸门问题 (计划 §07 R1: kb.nav 对这些 ref 显示 dead 属预期)。
# 兜底不变: 目标字符串仍在 refs 里, 排障用 grep 文件名 + `git log -- <旧路径>`。
RETIRED_REF_ROOTS = (
    # 2026-12-04 坑档结构化: 516 markdown 已由 git rm 删除, 冻结档案的历史 doc-refs 不改,
    # 按「已知死亡」跳过存在性校验; 活体引用已改写为 kb.pit show <id> (不占文件路径语义)。
    "pitfalls/",
    "progress/",
    "activeContext/",
    "checklists/",
    "config-reference/",
    "modules/",
    "rule-system/",
    "systemPatterns/",
    "archive/",
    "productContext.md",
    "techContext.md",
)


def _utf8_stdout() -> None:
    """Windows 控制台可能是 GBK, 打中文/符号会崩 —— CLI 入口统一 UTF-8 兜底。"""
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")


def _stamp_of(name: str) -> str:
    m = STAMP_RE.match(name)
    return f"{m.group(1)}-{m.group(2)}" if m else name


def _task_stamp(name: str, updated: str) -> str:
    """档案时间戳: 文件名日期段优先 (带时分则全取), 否则用 `**Updated:**`, 最后退回空。"""
    m = STAMP_RE.match(name)
    if m:
        return f"{m.group(1)}-{m.group(2)}"
    d = re.match(r"^(\d\d-\d\d-\d\d)-", name)
    return d.group(1) if d else updated


def _refs_of(path: Path) -> list[str]:
    """声明引用 (仓库根相对路径列表): HTML 读 `doc-refs` meta, md 读 `**Refs:**`,
    task YAML 读 `plan` + `issues` (schema 单点 `task_yaml.refs_of`)。"""
    if path.suffix == ".yaml":
        # 只读认领链: 坏 YAML 不得崩栈 (F7) —— 宽松读入照常给出声明的出边供双向校验。
        return task_yaml.refs_of(task_yaml.read_lenient(path))
    text = path.read_text(encoding="utf-8")
    m = HTML_REFS_RE.search(text) if path.suffix == ".html" else TASK_REFS_RE.search(text)
    return split_refs(m.group(1)) if m else []


def collect(mb: Path, problems: list[str] | None = None) -> list[dict]:
    """汇总各形态条目; `problems` 若给出, 坏 task YAML 记入其中供 --check 报 rc=1 (F7)。

    只读视图不因手改/损坏的 YAML 崩成 traceback: 宽松读入条目照常参与词表与认领链校验,
    校验错误单独作为问题行输出。写入侧校验仍单点在 task_yaml.read()/document()。
    """
    items: list[dict] = []
    for kind, form in (("plans", "plan"), ("reports", "report")):
        for path in sorted((mb / kind).glob("*.html")):
            text = path.read_text(encoding="utf-8")
            meta = dict(META_RE.findall(text))
            title = TITLE_RE.search(text)
            items.append(
                {
                    "form": form,
                    "topic": meta.get("doc-topic", ""),
                    "status": meta.get("doc-status", ""),
                    # 26-12-03 时间戳统一到分: 这里曾截成 YY-MM-DD, 导致 kb.nav 的 plans/reports
                    # 399 件仍只显示日期; doc-added 本已到分, 原样透传 (旧 09-28 展示口径作废)。
                    "stamp": meta.get("doc-added", "") or _stamp_of(path.name),
                    "title": html.unescape(title.group(1)).strip() if title else path.stem,
                    "link": f"{kind}/{path.name}",
                    "refs": split_refs(meta.get("doc-refs", "")),
                }
            )
    for path in sorted((mb / "issues").glob("*.html")):
        meta = dict(META_RE.findall(path.read_text(encoding="utf-8")))
        items.append(
            {
                "form": "issue",
                "topic": meta.get("doc-topic", ""),
                "status": meta.get("issue-status", ""),
                "stamp": meta.get("issue-stamp", "") or _stamp_of(path.name),
                "title": html.unescape(meta.get("issue-title", path.stem)),
                "link": f"issues/{path.name}",
                "refs": split_refs(meta.get("doc-refs", "")),
            }
        )
    for path in sorted((mb / "tasks").glob("*.md")):
        if path.name.startswith("_"):
            continue
        text = path.read_text(encoding="utf-8")
        topics = TASK_TOPICS_RE.search(text)
        status = TASK_STATUS_RE.search(text)
        updated = TASK_UPDATED_RE.search(text)
        refs = TASK_REFS_RE.search(text)
        title = TASK_TITLE_RE.search(text)
        items.append(
            {
                "form": "task",
                "topic": topics.group(1).strip() if topics else "",
                "status": status.group(1) if status else "",
                "stamp": _task_stamp(path.name,
                                     updated.group(1) if updated else ""),
                "title": title.group(2) if title else path.stem,
                "link": f"tasks/{path.name}",
                "refs": split_refs(refs.group(1)) if refs else [],
            }
        )
    # P0 机器区档案: 与存量 .md 同专题视图, 但数据源是 task YAML 的 schema 单点。
    for path in sorted((mb / "tasks").glob("*.yaml")):
        if path.name.startswith("_"):
            continue
        try:
            data = task_yaml.read(path)
        except ValueError as exc:
            if problems is not None:
                problems.append(f"tasks/{path.name}: task YAML 校验失败: {exc} —— 修好 schema 后重跑 (只读视图按宽松读入, 不写回)")
            data = task_yaml.read_lenient(path)
        items.append(
            {
                "form": "task",
                "topic": data["topic"],
                "key": data["key"],
                "issues": data["issues"],
                "status": data["status"],
                "stamp": _task_stamp(path.name, ""),
                "title": data["topic"],
                "link": f"tasks/{path.name}",
                "refs": task_yaml.refs_of(data),
            }
        )
    return items


def collect_see(mb: Path) -> dict[str, list[str]]:
    """收集 HTML 三形态声明的 `doc-see` (mb 相对 link -> 相关引用列表, 仓库根相对路径)。

    独立于 collect(): collect() 本体键集合是闸门/守阵消费单点 (7 键), 不得增键
    (tests/unit/test_kb_nav_data.py::test_doc_map_collect_keys_unchanged 钉死)。
    声明方只限 plan/report/issue 三族; 未声明或空值的件不进结果。
    """
    out: dict[str, list[str]] = {}
    for kind in ("plans", "reports", "issues"):
        for path in sorted((mb / kind).glob("*.html")):
            m = HTML_SEE_RE.search(path.read_text(encoding="utf-8"))
            refs = split_refs(m.group(1)) if m else []
            if refs:
                out[f"{kind}/{path.name}"] = refs
    return out


def group_by_topic(items: list[dict]) -> dict[str, list[dict]]:
    groups: dict[str, list[dict]] = {}
    for item in items:
        groups.setdefault(item["topic"] or NO_KEY, []).append(item)
    return groups


def is_live(group: list[dict]) -> bool:
    """专题是否活跃: 有任一条目未完结 (未知 / 缺失状态按活跃算, 宁可多展示)。"""
    return any(i["status"] not in TERMINAL_DOC_STATUSES for i in group)


def _issue_slugs(refs: list[str]) -> list[str]:
    """issue 引用路径 → 裸 slug; 不合命名的 ref 跳过 (与 kb.active 同口径)。"""
    slugs = []
    for ref in refs:
        match = ISSUE_FILE_RE.match(Path(ref).name)
        if match:
            slugs.append(match.group("slug"))
    return slugs


def _see_closure(items: list[dict], see_map: dict[str, list[str]], mb_rel: str) -> dict[str, list[tuple[str, str]]]:
    """读时对称闭包: 每条 `doc-see` 边正反两向都登记 (声明方 -> 目标, 目标 -> 声明方)。

    只在渲染层算, 不改 items 本体、不写盘 (D6: 单向声明 + 读时对称闭包)。目标可以是
    memory-bank 内任意件 (task yaml / 坑档 / 切片), 未必在台账 items 里 —— 在册用其 stamp
    作显示文本, 不在册退回目标 link 本身。返回值: mb 相对 link -> [(显示文本, 目标 link)]。
    """
    stamp_by_link = {item["link"]: item["stamp"] for item in items}
    prefix = f"{mb_rel}/"
    edges: dict[str, list[str]] = {}
    for src, sees in see_map.items():
        for ref in sees:
            dst = ref[len(prefix):] if ref.startswith(prefix) else ref
            if dst == src:
                continue  # 自引用由 check_see_links 判红, 渲染层不画
            edges.setdefault(src, []).append(dst)
            edges.setdefault(dst, []).append(src)
    out: dict[str, list[tuple[str, str]]] = {}
    for link, related in edges.items():
        out[link] = [(stamp_by_link.get(r, r), r) for r in sorted(set(related))]
    return out


def _segments(group: list[dict], see_closure: dict[str, list[tuple[str, str]]] | None = None) -> str:
    group = sorted(group, key=lambda i: FORM_ORDER.index(i["form"]))
    parts = []
    for item in group:
        seg = f"{FORM_CN[item['form']]} [{item['stamp']}]({item['link']}) {item['status']}".rstrip()
        # 机器区档案按 key 认领, 显示绑定 issue slug; doc-topic 只决定分组, 不决定身份。
        # key 可能来自手改 YAML 的原值: 与 kb.active 同口径折空白, 不让 \t/\n 渗进展示行。
        key = " ".join(str(item.get("key") or "").split())
        if item["form"] == "task" and item["link"].endswith(".yaml") and key:
            seg += f" key={key} issues={','.join(_issue_slugs(item.get('issues') or []))}"
        # 相关边 (读时闭包, 双向): 每行末追加 see 段, 与认领 (refs) 视觉分开。
        related = see_closure.get(item["link"]) if see_closure else None
        if related:
            seg += " see " + ", ".join(f"[{text}]({link})" for text, link in related)
        parts.append(seg)
    return " ".join(parts)


def _topic_sort(groups: dict[str, list[dict]]) -> list[str]:
    return sorted(groups, key=lambda t: (-len(groups[t]), t))


def _name_list(names: list[str]) -> list[str]:
    """名录折行: 以整个专题名为原子单位打包, 含空格的复合键不得从中间拆断。

    旧实现先整串 join 再按 NAME_WRAP 字节位 rfind 折行: 边界恰好落在键内空格时,
    键被撕成两行 (如 "topic-alpha," / "topic-beta") —— `topic in live_text` 判定与
    --topic 跳转同时失效, 且随名录长度增长随机触发 (2026-10-18 新增单件专题名后复现,
    修法 = 折行只发生在名与名之间, 单名超宽独占一行也不拆)。
    """
    out = []
    line = ""
    for name in names:
        candidate = f"{line} {name}" if line else name
        if line and len(candidate) > NAME_WRAP:
            out.append(f"- {line}")
            line = name
        else:
            line = candidate
    if line:
        out.append(f"- {line}")
    return out


def render_live(items: list[dict], see_closure: dict[str, list[tuple[str, str]]] | None = None) -> str:
    """默认视图: **活跃多件专题全行** + 已完结多件专题与单件专题只列名 (轮转)。

    只列名的口径沿旧物化版: 单件专题没有跨形态材料可对照, 详细行在各自形态的 `_index.md`;
    全完结专题退成名录 —— 默认输出大小跟着**活工作**走, 不跟历史总量走。
    """
    groups = group_by_topic(items)
    live_multi = {t: g for t, g in groups.items() if len(g) > 1 and is_live(g)}
    done_multi = sorted(t for t, g in groups.items() if len(g) > 1 and not is_live(g))
    single = sorted(t for t, g in groups.items() if len(g) == 1)
    out = [
        "# 跨形态专题视图 (查询时现算)",
        "",
        "> 本脚本 [--topic <key> | --all | --check | --forks]; 完结 (Done/Dropped/Superseded) 与单件专题只列名,",
        "> 全行见 --topic / --all; 协议见 [doc-forms.md](conventions/doc-forms.md)。",
        "",
        f"## 活跃专题 ({len(live_multi)})",
        "",
    ]
    out += [
        f"- **{t}** — {_segments(g, see_closure)}"
        for t, g in sorted(live_multi.items(), key=lambda kv: (-len(kv[1]), kv[0]))
    ]
    for title, names in ((f"已完结专题 ({len(done_multi)})", done_multi), (f"单件专题 ({len(single)})", single)):
        out += ["", f"## {title}"]
        if names:
            out += [""] + _name_list(names)
    return "\n".join(out) + "\n"


def render_all(items: list[dict], see_closure: dict[str, list[tuple[str, str]]] | None = None) -> str:
    """全量视图: 等价退役的 `_doc-map.md` 渲染 (多件专题全行 + 单件专题名录)。"""
    groups = group_by_topic(items)
    multi = {t: g for t, g in groups.items() if len(g) > 1}
    single = sorted(t for t, g in groups.items() if len(g) == 1)
    out = [
        "# 文档形态总览 (按专题, 全量)",
        "",
        "> 本脚本 --all —— 等价退役的 `_doc-map.md`; 协议见 [doc-forms.md](conventions/doc-forms.md)。",
        "",
        f"## 跨形态专题 (≥2 件) · {len(multi)}",
        "",
    ]
    out += [
        f"- **{t}** — {_segments(g, see_closure)}"
        for t, g in sorted(multi.items(), key=lambda kv: (-len(kv[1]), kv[0]))
    ]
    out += ["", f"## 单件专题 ({len(single)})"]
    if single:
        out += [""] + _name_list(single)
    return "\n".join(out) + "\n"


def render_topic(items: list[dict], key: str, see_closure: dict[str, list[tuple[str, str]]] | None = None) -> int:
    groups = group_by_topic(items)
    if key not in groups:
        sys.stderr.write(f"无此专题: {key}\n现有专题 ({len(groups)} 个, 按件数降序):\n")
        for t in _topic_sort(groups):
            sys.stderr.write(f"  {t} ({len(groups[t])})\n")
        return 1
    group = groups[key]
    print(f"{key} ({len(group)} 件, {'活跃' if is_live(group) else '已完结'})")
    print(f"  {_segments(group, see_closure)}")
    return 0


def check_topics(items: list[dict]) -> int:
    """主键纪律: 缺 `doc-topic` / `**Topics:**` 的文档会从专题视图里静默漏掉 —— 列出即退码 1。"""
    orphans = [i for i in items if not i["topic"]]
    if orphans:
        sys.stderr.write("下列文档缺跨形态主键 (doc-topic / **Topics:**), 会从专题视图里静默漏掉:\n")
        for i in orphans:
            sys.stderr.write(f"  {i['form']}: {i['link']}\n")
        sys.stderr.write("补 meta / **Topics:** 行后重跑本命令\n")
        return 1
    groups = group_by_topic(items)
    print(f"主键纪律 OK: {len(items)} 份文档 / {len(groups)} 个专题, 无缺主键")
    return 0


def check_topic_key_shape(items: list[dict]) -> int:
    """主键形态纪律: 专题键只能是**单个** kebab (`^[a-z0-9]+(-[a-z0-9]+)*$`), 逗号复合键判红。

    存量档案按 `**Refs:**` 的逗号习惯在 `**Topics:**` 行写多专题时, `TASK_TOPICS_RE` 整串捕获为
    单一复合键 —— `--topic <单专题名>` 检索不到、跨形态视图按复合键分组、名录出现异形键
    (issue 26-10-18-0858; 坑档 kb.pit show doc-topics-comma-composite)。2026-10-18 用户拍板
    **维持单主键口径**(不拆键): doc-forms 明令 Topics/doc-topic 单 kebab, 多对多关系走 `**Refs:**`
    双向链; 存量 8 份同轮回归。本机检把该口径沉到提交闸门 (与认领链 2026-10-03、状态词表 2026-10-16
    同款路径: 校验只活在 pytest 时, 纯文档轮会漏)。tasks 的 `**Topics:**` 与四形态 `doc-topic`
    同一正则; 缺主键 (空值) 归 check_topics 管, 本函数只判**形态**。
    """
    bad = [
        f"{i['form']}: {i['link']} → topic={i['topic']!r}"
        for i in items if i["topic"] and not KEBAB_RE.fullmatch(i["topic"])
    ]
    if bad:
        sys.stderr.write(
            "专题主键只能是单个 kebab(英文小写+数字+连字符) —— 逗号写多专题会被整串当成单一复合键, "
            "单专题名检索不到(见 memory-bank/conventions/doc-forms.md「主键形态」与 "
            "kb.pit show doc-topics-comma-composite); 多对多关系用 **Refs:** 双向链表达:\n"
        )
        for b in bad:
            sys.stderr.write(f"  {b}\n")
        return 1
    print("主键形态 OK: 全部专题键为单 kebab")
    return 0


def check_status_vocabulary(items: list[dict]) -> int:
    """状态词表校验: `doc-status` / `issue-status` 不在 5 词表 (`_common.DOC_STATUSES`) 即退码 1。

    2026-10-16 自 kb.pit show doc-status-meta 的教训**下沉到提交闸门**: 机检若只活在 pytest,
    纯文档轮 (`test.quick` 闸门 match 只盯 `src/` `tests/`) 会一路绿灯入库 (与 2026-10-03 认领链
    下沉同款)。tasks 的 `**Status:**` 是**另一张 4 词表**, 不在此校验范围; 空值 (缺 meta) 由别的
    守卫管, 跳过。(原索引静默漏收之害随 2026-11-08 重构索引退役而消失, 本校验仍在: 词表纪律
    与 nav 数据源仍依赖单点 5 词表。)
    """
    bad = [
        f"{i['form']}: {i['link']} → status={i['status']!r}"
        for i in items if i["form"] in ("plan", "report", "issue") and i["status"] and i["status"] not in DOC_STATUSES
    ]
    # task YAML 用档案 4 词表 (`_common.TASK_STATUSES`), 与 HTML 5 词表互不套用。
    bad_task = [
        f"task: {i['link']} -> status={i['status']!r}" for i in items
        if i["form"] == "task" and i["link"].endswith(".yaml") and i["status"] and i["status"] not in TASK_STATUSES
    ]
    if bad or bad_task:
        if bad:
            sys.stderr.write(
                f"doc-status / issue-status 不在 5 词表 ({' / '.join(DOC_STATUSES)}) 内; "
                "单点 _common.DOC_STATUSES (见 kb.pit show doc-status-meta):\n"
            )
            for b in bad:
                sys.stderr.write(f"  {b}\n")
        if bad_task:
            sys.stderr.write(
                f"task YAML status 不在 4 词表 ({' / '.join(TASK_STATUSES)}) 内; "
                "档案词表单点 _common.TASK_STATUSES:\n"
            )
            for b in bad_task:
                sys.stderr.write(f"  {b}\n")
        return 1
    print("状态词表 OK: doc-status / issue-status 在 5 词表内, task YAML 在 4 词表内")
    return 0


HTML_DOCREFS_ANCHOR = '<meta name="doc-refs"'
HTML_DOCSEE_ANCHOR = '<meta name="doc-see"'
MD_REFS_LINE_RE = re.compile(r"^\*\*Refs:\*\*", re.MULTILINE)


def check_duplicate_declarations(mb: Path) -> list[str]:
    """重复声明检测 (复发 8 根因的机检, 2026-10-31): 解析器 (search / dict(findall))

    只读第一个声明, 多余行静默塌缩 —— 「翻状态时另插一行 doc-refs meta, 模板空值赢过新插行」
    就是这样静默失效的。HTML 多行 `doc-refs` / `doc-see` meta / md 多行 `**Refs:**` 都判红
    (doc-see 与 doc-refs 同口径); 病根在声明方: 原位改值 (kb.ref / set_html_meta / md_set_refs
    都只动已有声明行), 删多余行。
    """
    problems: list[str] = []
    for path in sorted(mb.rglob("*.html")):
        text = path.read_text(encoding="utf-8")
        n = text.count(HTML_DOCREFS_ANCHOR)
        if n > 1:
            problems.append(
                f"{path.relative_to(mb.parent).as_posix()}: {n} 行 doc-refs meta —— 解析器只读第一条"
                "(空值/旧值赢过新插行, 复发 8 形态); 病根在声明方: 原位改值, 删多余行"
            )
        n_see = text.count(HTML_DOCSEE_ANCHOR)
        if n_see > 1:
            problems.append(
                f"{path.relative_to(mb.parent).as_posix()}: {n_see} 行 doc-see meta —— 解析器只读第一条"
                "(空值/旧值赢过新插行, 复发 8 形态); 病根在声明方: 原位改值, 删多余行"
            )
    for path in sorted(mb.rglob("*.md")):
        n = len(MD_REFS_LINE_RE.findall(path.read_text(encoding="utf-8")))
        if n > 1:
            problems.append(
                f"{path.relative_to(mb.parent).as_posix()}: {n} 行 **Refs:** —— 解析器只读第一行;"
                "段内引用改正文提及, 声明只留头部一行"
            )
    return problems


def _is_retired_ref(ref: str, mb_rel: str) -> bool:
    """ref 指向 2026-11-08 重构移除的路径根 → 已知死亡 (判据见 RETIRED_REF_ROOTS)。"""
    rel = ref[len(mb_rel) + 1:] if ref.startswith(f"{mb_rel}/") else ref
    return rel.startswith(RETIRED_REF_ROOTS)


def check_claim_chain(items: list[dict], root: Path, mb: Path) -> list[str]:
    """认领链双向校验: 声明了 `doc-refs` / `**Refs:**` 的件, 目标必须存在且反向声明本件。

    2026-10-03 自 tests/test_docs_forms.py::test_claim_chain_is_bidirectional 下沉 (单点在本脚本,
    pytest 同函数复验) —— 机检只活在 pytest 时, 纯文档轮 (test.quick 闸门 match 只盯 src/tests)
    的单向链一路绿灯入库 (657366c3, 见 issues/26-10-03-0521), 卡死其它 clone 的 test.quick;
    下沉后提交闸门 (memory-bank/ → 本脚本 --check) 全轮次覆盖。声明方 = 四形态全量
    (pytest 旧实现漏扫 issue 声明方, 一并补齐)。只校验**声明过引用**的件, 未声明天然豁免。
    """
    problems: list[str] = []
    checked = 0
    mb_rel = mb.relative_to(root).as_posix()
    for item in items:
        refs = item["refs"]
        if not refs:
            continue
        checked += 1
        self_rel = f"{mb_rel}/{item['link']}"
        for ref in refs:
            if ref.startswith("kb.pit show "):
                continue  # 命令语义引用: 结构化条目的 id, 不是文件路径
            target = root / ref
            if not target.exists():
                # 归档回退 (2026-10-31 R3 体积轮, 计划 26-10-31-0534): baselines 老切片外迁进
                # testing/baselines/attachments/ 后, 声明方的 doc-refs/Refs 仍写原顶层路径
                # (冻结 HTML 与 tasks 档案按存根策略不改写), 存在性按归档位置解析 ——
                # 纪律不放松: 目标仍必须真实存在, 反向声明照常校验。
                if ref.startswith(f"{mb_rel}/testing/baselines/"):
                    archived = root / f"{mb_rel}/testing/baselines/attachments" / ref.rsplit("/", 1)[1]
                    if archived.is_file():
                        target = archived
            if not target.exists() and _is_retired_ref(ref, mb_rel):
                # 2026-11-08 重构: 目标在已退役根下 —— 历史件不修(D2), 按「已知死亡」跳过 (见 RETIRED_REF_ROOTS)。
                continue
            if not target.exists() and ref.startswith(f"{mb_rel}/testing/baselines/"):
                # 2026-12-11 基线切片自动裁剪(计划 26-12-11-1024 D8): 顶层只留最新 N + attachments
                # 全清后, 历史件 doc-refs/Refs 仍写被删切片的顶层路径 —— 归档回退上面也落空。
                # 冻结的历史正文不改写(Q6), 按「已知死亡」跳过存在性; 反向声明对现存目标照常校验。
                continue
            if not target.exists():
                hint = ""
                if VISUAL_SEP_RE.search(ref):
                    hint = " (ref 内含视觉分隔符 —— 多目标须英文逗号分隔, 整串被当成了单一路径)"
                problems.append(f"{self_rel}: 引用的目标不存在 → {ref}{hint}")
            elif self_rel not in _refs_of(target):
                problems.append(f"{self_rel} → {ref}: 目标未反向声明本件 (认领链单向)")
    if not checked:
        problems.append("没有任何件声明引用 —— 认领链守阵失去校验对象")
    return problems


def check_see_links(items: list[dict], root: Path, mb: Path) -> list[str]:
    """相关引用 (`doc-see`) 校验: 目标在库内 / 存在 / 非自我引用 / 不与本件 `doc-refs` 重叠。

    只对声明过 `doc-see` 的 HTML 三形态件生效 (plan/report/issue), 未声明天然豁免 ——
    存量 1700+ 文档里零 doc-see 时本函数恒空, 不改既有判据。单向声明: 不校验反向
    (反向边是读时闭包算出来的, 不是写出来的, 见 `_see_closure`)。目标须落在 memory-bank 内
    (与「相关引用」目标范围一致, 域外目标在视图里会渲染成错误相对链接); 存在性复用认领链
    的两支豁免 (`_is_retired_ref` 已知死亡根 / `testing/baselines/` 归档回退与裁剪跳过),
    但 pitfalls/ 是 doc-see 支持的**活**目标族, 不按死亡根豁免 (指向不存在坑档照常判红)。
    """
    problems: list[str] = []
    mb_rel = mb.relative_to(root).as_posix()
    see_map = collect_see(mb)
    for item in items:
        sees = see_map.get(item["link"])
        if not sees:
            continue
        self_rel = f"{mb_rel}/{item['link']}"
        refs = item["refs"]
        for see in sees:
            if not see.startswith(f"{mb_rel}/"):
                problems.append(f"{self_rel}: doc-see 目标须在 memory-bank 内 → {see} (见「相关引用」目标范围)")
                continue
            if see == self_rel:
                problems.append(f"{self_rel}: doc-see 指向自己 (自我引用)")
                continue
            if see in refs:
                problems.append(f"{self_rel}: doc-see 与 doc-refs 重叠 → {see} (相关与认领互斥, 二选一)")
                continue
            target = root / see
            if not target.exists() and see.startswith(f"{mb_rel}/testing/baselines/"):
                # 归档回退 (口径同 check_claim_chain): baselines 老切片外迁进 attachments 后仍写顶层路径。
                archived = root / f"{mb_rel}/testing/baselines/attachments" / see.rsplit("/", 1)[1]
                if archived.is_file():
                    target = archived
            if (not target.exists() and _is_retired_ref(see, mb_rel) and not see.startswith(f"{mb_rel}/pitfalls/")):
                continue  # 已知死亡根 (2026-11-08 重构移除); pitfalls/ 是活目标族, 不豁免
            if not target.exists() and see.startswith(f"{mb_rel}/testing/baselines/"):
                continue  # 基线切片自动裁剪 (2026-12-11 D8), 按「已知死亡」跳过
            if not target.exists():
                hint = ""
                if VISUAL_SEP_RE.search(see):
                    hint = " (doc-see 内含视觉分隔符 —— 多目标须英文逗号分隔, 整串被当成了单一路径)"
                problems.append(f"{self_rel}: doc-see 目标不存在 → {see}{hint}")
    return problems


def _mb_rel(ref: str, mb_rel: str) -> str:
    """仓库根相对 ref → memory-bank 相对 (P0 的 task YAML 声明都是仓库根相对)。"""
    prefix = f"{mb_rel}/"
    return ref[len(prefix):] if ref.startswith(prefix) else ref


def _task_yaml_ref(ref: str, mb_rel: str) -> str | None:
    """只认 `tasks/` 直属的 `.yaml` (机器区 task); 存量 `.md` 与库外 yaml 不算基数对象。"""
    rel = _mb_rel(ref, mb_rel)
    if not rel.startswith("tasks/") or not rel.endswith(".yaml"):
        return None
    name = rel[len("tasks/"):]
    if "/" in name or name.startswith("_") or not name:
        return None
    return rel


def check_task_cardinality(items: list[dict], root: Path, mb: Path) -> list[str]:
    """机器区认领链基数 (P2, 计划 26-12-01-2202 I2): 一个 plan/issue 最多声明一个 task YAML。

    双向一致性同守: plan/issue 的 doc-refs 指向的 task YAML, 其 `plan` / `issues[]` 必须回指该件;
    反过来 task YAML 声明的 plan/issue 也只能声明这一份 task。零声明不算错——显式豁免
    (`doc-task-waiver`) 的计划与声明存量 `.md` 档案的历史件照常放行, 存量语料不因此变红。
    """
    mb_rel = mb.relative_to(root).as_posix()
    problems: list[str] = []
    declarations: dict[str, str] = {}  # HTML mb-relative link → task YAML mb-relative link
    html_forms: dict[str, str] = {}
    for item in items:
        if item["form"] not in ("plan", "issue"):
            continue
        link = item["link"]
        html_forms[link] = item["form"]
        yaml_refs = [ref for ref in item["refs"] if _task_yaml_ref(ref, mb_rel)]
        if len(yaml_refs) > 1:
            problems.append(
                f"{mb_rel}/{link}: 声明了 {len(yaml_refs)} 个 task YAML ref ({', '.join(yaml_refs)}) —— "
                f"一个 {item['form']} 最多声明一个 task YAML (显式绑定按 task key; 同 doc-topic 可有多份独立 task, 不按题合并)"
            )
        if yaml_refs:
            # 即使基数已红, 仍登记首个声明: 避免再报一条「未声明本 task」的假矛盾。
            declarations[link] = _task_yaml_ref(yaml_refs[0], mb_rel) or ""

    cache: dict[str, dict] = {}

    def task_doc(rel: str) -> dict:
        if rel not in cache:
            cache[rel] = task_yaml.read_lenient(mb / rel)
        return cache[rel]

    for item in items:
        if item["form"] != "task" or not item["link"].endswith(".yaml"):
            continue
        task_rel = item["link"]
        data = task_doc(task_rel)
        declared: list[tuple[str, str]] = []
        if data["plan"]:
            declared.append(("plan", data["plan"]))
        declared.extend(("issues[]", ref) for ref in data["issues"])
        for field, ref in declared:
            ref_rel = _mb_rel(ref, mb_rel)
            if ref_rel not in html_forms:
                continue  # 目标缺失由 check_claim_chain 报, 这里不重复记账
            declared_task = declarations.get(ref_rel)
            if declared_task is None:
                problems.append(
                    f"{mb_rel}/{task_rel}: task YAML {field} 声明 {mb_rel}/{ref_rel}, 但该件未声明本 task —— "
                    "机器区与 plan/issue 的 task 声明不一致"
                )
            elif declared_task != task_rel:
                problems.append(
                    f"{mb_rel}/{task_rel}: task YAML {field} 声明 {mb_rel}/{ref_rel}, 但该件声明的是 {declared_task} —— "
                    f"一个 {html_forms[ref_rel]} 最多一个 task YAML (基数冲突)"
                )

    for html_rel, task_rel in declarations.items():
        if not task_rel:
            continue
        data = task_doc(task_rel)
        back_refs = [_mb_rel(ref, mb_rel) for ref in [data["plan"], *data["issues"]] if ref]
        if html_rel not in back_refs:
            problems.append(
                f"{mb_rel}/{html_rel}: 声明 task YAML {task_rel}, 但它的 plan/issues[] 未回指本件 —— "
                "机器区与 plan/issue 的 task 声明不一致"
            )
    return problems


def find_forks(groups: dict[str, list[dict]]) -> list[str]:
    """近似主键 (子串包含, 如 webui-hr-popup 与 -t1/t2/t3): 疑似分叉, 只提示不判红。"""
    names = [t for t in groups if t != NO_KEY]
    return sorted(f"{a} ⊂ {b} (疑似分叉: 短键并入长键或改名)" for a in names for b in names if a != b and a in b)


def main() -> int:
    _utf8_stdout()
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--topic", help="只看一个专题的全行 (未知键退码 1 并列出现有键)")
    parser.add_argument("--all", action="store_true", help="全量全行 (等价退役的 _doc-map.md)")
    parser.add_argument(
        "--check",
        action="store_true",
        help="主键纪律 + 认领链双向 + 机器区基数 + 相关引用: 缺 doc-topic/Topics、单向链、一个 plan/issue 多个 task YAML 或 doc-see 违规即退码 1 (闸门/守卫用)"
    )
    parser.add_argument("--forks", action="store_true", help="近似主键提示 (stderr), 只提示不判红")
    parser.add_argument("--root", help="仓库根 (默认向上找 .git)")
    parser.add_argument("--mb-dir", help="memory-bank 目录 (默认 <root>/memory-bank)")
    args = parser.parse_args()

    root = Path(args.root).resolve() if args.root else find_root()
    mb = resolve_mb_dir(root, args.mb_dir)
    collect_problems: list[str] = []
    items = collect(mb, collect_problems)

    if args.forks:
        found = find_forks(group_by_topic(items))
        for f in found:
            sys.stderr.write(f"[fork] {f}\n")
        if not found:
            sys.stderr.write("[fork] 无近似主键\n")

    if args.check:
        rc = check_topics(items)
        if collect_problems:
            sys.stderr.write("task YAML 校验失败 (只读视图按宽松读入, 闸门判红):\n")
            for p in collect_problems:
                sys.stderr.write(f"  {p}\n")
            rc = 1
        if check_topic_key_shape(items):
            rc = 1
        if check_status_vocabulary(items):
            rc = 1
        problems = check_claim_chain(items, root, mb)
        if problems:
            sys.stderr.write(
                "认领链不闭环 (声明 doc-refs / **Refs:** 的件, 目标必须存在且反向声明; refs 多目标一律"
                "英文逗号分隔; 协议见 memory-bank/conventions/doc-forms.md「认领链」):\n"
            )
            for p in problems:
                sys.stderr.write(f"  {p}\n")
            rc = 1
        else:
            print("认领链 OK: 声明引用的件全部双向闭环")
        cardinality = check_task_cardinality(items, root, mb)
        if cardinality:
            sys.stderr.write(
                "机器区认领链基数不闭环 (一个 plan/issue 最多一个 task YAML, 且 YAML 的 plan/issues[] 必须与声明一致; "
                "豁免件与零 task ref 的存量件放行):\n"
            )
            for p in cardinality:
                sys.stderr.write(f"  {p}\n")
            rc = 1
        elif rc == 0:
            print("机器区基数 OK: 每个 plan/issue 最多一个 task YAML, YAML plan/issues[] 一致")
        dups = check_duplicate_declarations(mb)
        if dups:
            sys.stderr.write("重复声明 (解析器只读第一个声明, 多余行静默塌缩 —— 复发 8 形态):\n")
            for p in dups:
                sys.stderr.write(f"  {p}\n")
            rc = 1
        elif rc == 0:
            print("重复声明 OK: 无多行 doc-refs / doc-see meta / 多行 **Refs:**")
        sees = check_see_links(items, root, mb)
        if sees:
            sys.stderr.write(
                "相关引用不合法 (声明 doc-see 的件: 目标在库内且存在、不得自引用、不得与本件 doc-refs 重叠; "
                "协议见 memory-bank/conventions/doc-forms.md「相关引用」):\n"
            )
            for p in sees:
                sys.stderr.write(f"  {p}\n")
            rc = 1
        elif rc == 0:
            print("相关引用 OK: doc-see 目标在库内且存在, 无自引用, 未与 doc-refs 重叠")
        return rc
    try:
        see_closure = _see_closure(items, collect_see(mb), mb.relative_to(root).as_posix())
    except ValueError:
        # --mb-dir 指到 root 外: 不算相关边闭包, 渲染照常 (不因越界 mb 崩栈; 闭包只是附加展示)。
        see_closure = None
    if args.topic:
        return render_topic(items, args.topic, see_closure)
    if args.all:
        print(render_all(items, see_closure))
        return 0
    print(render_live(items, see_closure))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
