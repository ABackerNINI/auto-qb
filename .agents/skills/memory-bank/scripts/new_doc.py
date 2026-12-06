#!/usr/bin/env python3
"""`kb.new` —— 按族注册表新建文档制品 (计划 memory-bank/plans/26-10-17-0527 P1/P3)。

设计轴: **一次逻辑动作 = 一条命令 + 一次填空, 一切派生面零手写** —— 时间戳(timekit 单点)、
文件名(含查重)、头部字段全量、HTML 族 dark CSS、骨架段落 + SLOT 标记、建后重建该族索引,
全部由本命令派生; agent 只剩「替换 SLOT 标记」一次编辑。

族注册表(`_common.FAMILIES`)是命名 / 模板 / 词表 / 索引动作的**单点**: 本命令与
`check_doc_templates`(守卫) import 同一份, 不造第二套规范。

判据与边界 (计划 §03 / §05):
- 目标文件已存在即 rc=1 拒绝 (幂等); 档案族撞名 = 同专题已存在, 提示「追加不新建」并给路径
  (同 clone 按 slug 忽略日期前缀比对 + 跨 clone 查重走配置 `[siblings] tasks_dirs` 显式列表,
  落点 `<skill>/config/project.toml`; 未配置 → 跨 clone 部分跳过并打提示行 (本 clone 照查),
  D13 宽容回落)
- **项目配置 (S1, 计划 26-11-17-0010)**: 领域枚举/兄弟工作区等项目绑定面从代码外置进
  `<skill>/config/project.toml` (单点 `_common.load_project_config`); 配置存在 → 行为与
  旧硬编码版完全一致, 缺失/节空 → 跳过对应校验 + 必打提示行 (禁静默降级, D13)
- `--refs` **D4 反向认领自动补链 (P2 交付)**: 目标件**自动补/并** `doc-refs` meta (HTML) 或
  `**Refs:**` 行 (md) —— 只动元数据行, 合并为英文逗号列表, 幂等; 杀「单向链闸门红」整类问题。
  目标必须存在且在 memory-bank 内 (fail-fast; 生成物 `_` 前缀文件不作目标)
- `slice` 族不由本命令建 (拍板: 切片统一由 `kb.wrap` 收尾处理) —— 传了即拒绝并指路
- **P3 二期族** (计划 §04): pitfall (`--class` 7 类枚举 + `--triggers`, 头部零 SLOT 契约 ——
  触发词是路由判断不可派生, 走参数, 裁定 A7 参数分支) / report (出厂即 Done 终态)。
  **baseline 族已随 S3b 下线**: 切片由提交链 `_slice_auto.py` 从 `.test-reports/last.json` 机械生成
  并随提交暂存, `kb.new baseline` 传了即拒并指路 (无手建逃生口)
  (2026-11-08 重构 W3: progress 族注册已删 —— progress/ 目录全灭 (D9), `kb.new progress` 不再合法)
- **issue 族** (计划 26-11-07-0549 W3, D4 翻案收编 —— new_issue.py 退役): slug 为位置参数,
  `--type`/`--summary` 必填, `--tier` (默认随 `--type` 经 `TIER_BY_TYPE` 推导) / `--module` /
  `--reporter` / `--topic` 可选 (topic 默认 = slug, doc-topic 主键)。模板按档位选
  (`FamilySpec.template_by_tier`), 模板零 SLOT —— 剩余人工 = 按档位填正文 (NEXT_STEP 文案口径
  沿用退役的 new_issue.py)。**不提供 --status**: 出厂恒 Open (spec.default_status), 翻状态走
  kb.status (W4 收编); `--dir`/`--project`/`--at` 等可移植性参数随 new_issue.py 一并退役 (D2)
- **传参统一** (issue 26-11-08-1131, 2026-11-09): 专题主键**位置参数与 --topic 两形态全族等价**,
  跨族套形态不再 rc=1 —— 非 issue 族位置参数 = 专题主键 (同给异值即拒 fail-fast, 同值幂等);
  issue 族位置 slug 为正, 缺位置时 --topic 兼作 slug
- 建后末尾固定输出「剩余人工 N 项(判断 a · 条件 b · **机械 0**)」契约 (§5.4 收录断言)
- **P0 机器区 (计划 26-12-01-2202)**: `kb.new plan` 默认原子建同 topic 的 task YAML
  (`--steps id1,id2` 定义步骤; 同 topic 已存在则按 step id 合并、保留已完成状态),
  `--no-task "理由"` 把显式豁免写进计划 meta `doc-task-waiver` (不静默跳过);
  `kb.new issue` 无条件建带单个 verify 占位步骤的 task YAML (`steps_provisional: true`);
  `kb.new task` 新建档案默认落 `.yaml`, 存量 `.md` 冻结不动, `--legacy-md` 显式走旧模板。
  schema/合并/checksum 的单点在 `task_yaml.py`, 认领链复用 `_common` 的 html_set_refs/md_set_refs,
  时间戳取 `timekit.now()` (不引入第二套词表/时间/链逻辑)。

用法 (从仓库根; `<skill-dir>` = 加载 memory-bank skill 时它实际所在的目录):
    python <skill-dir>/scripts/new_doc.py plan [<topic>] --title ".." [--steps "id1,id2"] [--no-task "理由"] [--refs p1,p2]
    python <skill-dir>/scripts/new_doc.py task [<topic>] --title ".." [--legacy-md]     # 默认 .yaml; --legacy-md 走冻结的 .md 模板
    python <skill-dir>/scripts/new_doc.py issue <slug> --type <8 类之一> --title ".." --summary ".." [--tier light|standard] [--module ".."] [--reporter ".."] [--topic <kebab>] [--refs p1,p2]
    python <skill-dir>/scripts/new_doc.py report [<topic>] --title ".." [--refs p1,p2]
    python <skill-dir>/scripts/new_doc.py pitfall [<slug>] --class <7 类之一> --title ".." --triggers "词, 词, 词" [--guard <node-id>]
    # baseline 族已下线: 基线切片由提交链自动生成, 不手建 (见 memory-bank/testing/baseline.md)
    python <skill-dir>/scripts/new_doc.py --root <dir> --mb-dir <dir> <family> ...   # 覆盖探测
传参统一 (issue 26-11-08-1131): 专题主键**位置参数与 --topic 两形态全族等价**, 跨族套形态不再 rc=1
—— 非 issue 族同给异值即拒 (fail-fast); issue 族位置 slug 为正, 缺位置时 --topic 兼作 slug,
给足位置时 --topic 是 doc-topic 覆盖 (既有合法形态)。
退出码: 0 成功 / 1 拒绝或校验失败 (原因与下一步打在输出里)
"""

from __future__ import annotations

import argparse
import html
import re
import sys
import tomllib
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import task_yaml  # noqa: E402  (机器区 task schema/合并/checksum 单点)
import timekit  # noqa: E402  (时间单点: UTC+8 naive 墙钟, 与 kb.time 同源)
from _common import (  # noqa: E402
    FAMILIES,
    PITFALL_CLASSES,
    PROJECT_CONFIG,
    SKILL_DIR,
    SLUG_RE,
    SLOT_RE,
    TASK_YAML_FILE_RE,
    TIER_BY_TYPE,
    TIERS,
    TYPES,
    config_domains,
    config_sibling_names,
    find_root,
    html_meta,
    html_set_refs,
    load_project_config,
    match_domain,
    md_field,
    md_set_refs,
    rebuild_index,
    rel_posix,
    resolve_doc_path,
    resolve_mb_dir,
    set_html_meta,
    split_refs,
)

# 档案名 26-12-03 起统一到分: 查重必须吃掉整个 `YY-MM-DD-HHMM-` 段, 否则去前缀后得到
# `0423-slug`, D9 的按 slug 查重静默失效 (计划 §03 A)。兼容残留 date-only 名, 两种精度都按
# slug 比对 ("忽略日期时间"), 不因精度差异漏掉同专题档案。
TASK_DATE_PREFIX_RE = re.compile(r"^\d{2}-\d{2}-\d{2}(?:-\d{4})?-")


def _fail(msg: str) -> int:
    sys.stderr.write(f"[STOP] {msg}\n")
    return 1


def _warn(msg: str) -> None:
    """配置缺失的回落提示 (D13: 必打, 禁静默降级) —— 走 stderr, 不混进 stdout 契约输出。"""
    sys.stderr.write(f"[KB-CONFIG] {msg}\n")


def _utf8_stdout() -> None:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")


def _html_escape(text: str) -> str:
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def _yaml_quote(text: str) -> str:
    """Quote a plain scalar for the pitfall yaml skeleton (ASCII-safe escaping)."""
    return '"' + text.replace("\\", "\\\\").replace('"', '\\"') + '"'


def _pitfall_trigger_lines(raw: str) -> str:
    """`--triggers` -> yaml list lines; pad to 3 so the skeleton is L1-shaped.

    Real triggers are route decisions and must be filled in by the author; the padding only
    makes the skeleton satisfy `triggers >= 3`. Cross-entry uniqueness (L2) still forces a
    real replacement before commit.
    """
    words = [w.strip() for w in raw.split(",") if w.strip()]
    while len(words) < 3:
        words.append(f"TODO-trigger-{len(words) + 1}")
    return "\n".join(f"  - {_yaml_quote(word)}" for word in words)


def _sibling_tasks_dirs(root: Path, names: tuple[str, ...]) -> list[Path]:
    """跨 clone 的 tasks/ 目录 (配置 `[siblings] tasks_dirs` 显式列表; 只读 ls; 排除自己)。

    每项相对本仓库根的 parent 目录解析 (与旧 glob 同锚点), 取其 `memory-bank/tasks/`;
    目录不存在的项跳过 (与旧行为一致)。空列表 = 单 clone → 空表。
    """
    out: list[Path] = []
    for name in names:
        sib = root.parent / name
        if sib.resolve() == root.resolve():
            continue
        tasks = sib / "memory-bank" / "tasks"
        if tasks.is_dir():
            out.append(tasks)
    return out


def _check_duplicate(topic: str, mb: Path, root: Path, sibling_tasks_dirs: list[Path]) -> str | None:
    """档案族查重: 本 clone + 跨 clone 按 slug(忽略日期时间前缀)比对 (.md 与 .yaml 双格式)。

    存量 .md 冻结但仍是同一专题的档案; 新 YAML 不得为它造第二个机器源。
    """
    hits: list[str] = []
    for tasks_dir in [mb / "tasks", *sibling_tasks_dirs]:
        for suffix in ("*.md", "*.yaml"):
            for path in sorted(tasks_dir.glob(suffix)):
                if path.name.startswith("_"):
                    continue
                if TASK_DATE_PREFIX_RE.sub("", path.stem) == topic:
                    hits.append(path.as_posix())
    if hits:
        where = hits[0]
        more = f" 等 {len(hits)} 处" if len(hits) > 1 else ""
        return (f"同专题档案已存在: {where}{more} —— 追加不新建; "
                "续作请直接编辑该档案 (收尾的进度日志行由 kb.wrap 追加)")
    return None


def _legacy_task_for_topic(mb: Path, topic: str) -> Path | None:
    """同 topic 的存量 .md 档案 (冻结、机器不可读) —— 伴随 YAML 不得为它造第二个机器源 (F3)。

    与 `_check_duplicate` 同款 slug 比对 (去日期时间前缀), 但只读本 clone 的 tasks/: 跨 clone 的
    兄弟档案不构成障碍 (它们的 YAML/ md 由各自 clone 负责), 这里只守「本库同题双源」。
    """
    tasks = mb / "tasks"
    if not tasks.is_dir():
        return None
    for path in sorted(tasks.glob("*.md")):
        if path.name.startswith("_"):
            continue
        if TASK_DATE_PREFIX_RE.sub("", path.stem) == topic:
            return path
    return None


def _render(spec, values: dict[str, str], template: str | None = None) -> str:
    """渲染模板 (`templates/<template 或 spec.template>`, @@KEY@@ 占位符)。

    `template` 显式指定 > `spec.template` —— issue 族按档位选模板用
    (`spec.template_by_tier`, W3; 其余族不传即走注册表单值)。
    """
    text = (SKILL_DIR / "templates" / (template or spec.template)).read_text(encoding="utf-8")
    for key, value in values.items():
        text = text.replace(f"@@{key}@@", value)
    return text


def _resolve_refs(raw: str, root: Path, mb: Path) -> tuple[list[str], list[Path]] | str:
    """`--refs` 解析 (D4): 目标必须存在、在 memory-bank 内、不是生成物 (`_` 前缀)。

    返回 (规范化仓库根相对 refs, 目标路径); 失败返回错误消息字符串 (调用方 rc=1)。
    接受绝对 / 仓库根相对 / mb 相对三形态 (docmap 输出 mb 相对, 照抄最自然)。
    """
    refs: list[str] = []
    targets: list[Path] = []
    for raw_ref in split_refs(raw):
        if raw_ref.startswith("kb.pit show "):
            continue  # 坑档结构化后 doc-refs 可写命令语义; 它不是文件路径, 不参与认领链
        path = resolve_doc_path(raw_ref, root, mb)
        if not path.is_file():
            return f"refs 目标不存在: {raw_ref} (三形态都不命中) —— 先建好目标件再建本件"
        try:
            path.resolve().relative_to(mb.resolve())
        except ValueError:
            return f"refs 目标不在 memory-bank 下: {raw_ref} —— 认领链只串库内件"
        if path.name.startswith("_"):
            return f"refs 目标不能是生成物 (`_` 前缀的索引/about): {raw_ref}"
        if path.suffix == ".yaml":
            return (
                f"refs 目标不能是 task YAML: {raw_ref} —— 伴随 task 由 kb.new 自动双向声明, "
                "或用 task 的 plan/issues 字段; --refs 只串 HTML / 冻结 .md"
            )
        rel = rel_posix(path, root)
        if rel not in refs:
            refs.append(rel)
            targets.append(path)
    return refs, targets


def _chain_refs(rendered: str, refs: list[str], ext: str) -> str:
    """本件自己的正向声明: HTML 写 `doc-refs` meta, md 写 `**Refs:**` 行 (只动元数据行)。

    yaml 条目不存手写引用 (schema 单点 references/pitfall-store.md): 不往 yaml 里塞 md 语法行。
    """
    if ext == ".yaml":
        return rendered
    set_refs = html_set_refs if ext == ".html" else md_set_refs
    for rel in refs:
        rendered = set_refs(rendered, rel)
    return rendered


def _reverse_chain(targets: list[Path], self_rel: str, root: Path) -> list[str]:
    """D4 反向补链: 在目标件补/并对本件的反向声明 (只动元数据行, 幂等)。

    返回每份目标的处置说明 (新插入 / 已合并 / 已声明幂等)。I/O 失败抛给调用方 —— 本件已建,
    链断了必须让人知道 (gen_doc_map --check 会红), 处置: 手工补那一条反向行。
    """
    lines: list[str] = []
    for target in targets:
        text = target.read_text(encoding="utf-8")
        is_html = target.suffix == ".html"
        new_text = html_set_refs(text, self_rel) if is_html else md_set_refs(text, self_rel)
        if new_text == text:
            how = "已声明 (幂等)"
        else:
            value = html_meta(new_text, "doc-refs") if is_html else md_field(new_text, "Refs")
            total = len(split_refs(value or ""))
            how = f"反向声明已并入 (共 {total} 条)" if total > 1 else "新插入反向声明"
            target.write_text(new_text, encoding="utf-8", newline="\n")
        lines.append(f"{rel_posix(target, root)} ({how})")
    return lines


# --------------------------------------------------------------------------- P0 机器区 task 伴随件
# schema/合并/checksum 在 task_yaml 单点; 这里只负责 CLI 参数与认领链的接线。


def _parse_step_ids(raw: str) -> list[str]:
    """`--steps "id1,id2"` -> kebab id 列表 (空串 = 不定义步骤; 非法/重复当场拒)。"""
    ids = [part.strip() for part in (raw or "").split(",") if part.strip()]
    bad = [step_id for step_id in ids if not SLUG_RE.match(step_id)]
    if bad:
        raise ValueError(f"--steps 只接受英文小写短横线 step id: {', '.join(bad)}")
    seen: set[str] = set()
    unique: list[str] = []
    for step_id in ids:
        if step_id not in seen:
            seen.add(step_id)
            unique.append(step_id)
    return unique


def _find_docs_by_topic(mb: Path, subdir: str, topic: str, meta_name: str) -> list[Path]:
    """按 doc-topic 主键找同专题 HTML (plans/issues); 生成物 `_` 前缀不算。"""
    directory = mb / subdir
    if not directory.is_dir() or not topic:
        return []
    found: list[Path] = []
    for path in sorted(directory.glob("*.html")):
        if path.name.startswith("_"):
            continue
        if html_meta(path.read_text(encoding="utf-8"), meta_name) == topic:
            found.append(path)
    return found


def _preflight_task_path(mb: Path, topic: str, moment, plan: str = "") -> tuple[Path, bool]:
    """只读预检 (F1/F3/F12): 定下伴随 task 的落点与「是否新建」, 不写任何文件。

    返回 (path, exists); 同 topic 的存量 .md 档案存在时抛 ValueError —— 拒绝为冻结档案
    再造一个机器源, 由调用方在渲染/落主件之前 fail-fast。已存在的 YAML 在此被读一遍,
    手改坏档与主件重绑定都同样在主件落盘之前拦住, 不留「主件已建、伴随件写不进」的半状态。
    """
    existing = task_yaml.find_for_topic(mb, topic)
    if existing is not None:
        # find_for_topic 已逐份 read() 校验 (坏 YAML 在此抛 ValueError), 这里再读一次取 plan 绑定。
        bound = task_yaml.read(existing)["plan"]
        if plan and bound and bound != plan:
            raise ValueError(
                f"同专题 task 已绑定另一个计划: {bound} (现要绑定 {plan}) —— "
                "一个 topic 只允许一份带 task 的计划; 换 topic, 或对本件用 --no-task 显式豁免"
            )
        return existing, True
    legacy = _legacy_task_for_topic(mb, topic)
    if legacy is not None:
        raise ValueError(
            f"同专题已有存量 .md 档案: {legacy.name} (冻结、机器不可读) —— "
            "伴随 task YAML 不得为它造第二个机器源; 用 --no-task 显式豁免, 或先迁移该档案"
        )
    return mb / "tasks" / f"{moment.strftime(timekit.STAMP_FMT)}-{topic}.yaml", False


def _ensure_task_yaml(
    mb: Path,
    topic: str,
    moment,
    *,
    path: Path,
    exists: bool,
    plan: str = "",
    issues=(),
    steps=(),
    steps_provisional: bool = False,
) -> Path:
    """在预检过的落点上写/并伴随 task; 已存在则按 step id 合并, 绝不覆盖已完成状态 (F1)。

    只在主件落盘之后调用 —— 解析/校验已在 `_preflight_task_path` 提前做过, 此处只写。
    """
    if exists:
        merged = task_yaml.merge(
            task_yaml.read(path),
            plan=plan,
            issues=issues,
            steps=steps,
            steps_provisional=steps_provisional,
        )
    else:
        merged = task_yaml.new_document(
            topic,
            plan=plan,
            issues=issues,
            steps=steps,
            steps_provisional=steps_provisional,
            moment=moment,
        )
    task_yaml.write(path, merged)
    return path


def _rebuild_index(spec, root: Path, mb: Path) -> list[Path]:
    """建后重建**该族受影响的那份索引** —— 单点 `_common.rebuild_index` (kb.status / kb.bump 共用)。"""
    return rebuild_index(root, mb, spec.index_script)


# issue 族的「下一步」文案 (W3 收编; 文案口径沿用退役的 new_issue.py 的 NEXT_STEP, 一字未改)
ISSUE_NEXT_STEP = {
    "light": "下一步: 填「现象一句话 / 位置(grep 锚点)」, 建议可留待定 —— 预算 ≤ 2 分钟, 然后回到主线。",
    "standard": "下一步: 填「现象 / 证据 / 影响面 / 定位锚点」; 根因与建议修法默认待查 —— 预算 ≤ 10 分钟, 然后回到主线。",
}


def _print_remaining(
    family: str, slots: list[str], tier: str = "", machine_only: bool = False, task_waived: bool = False
) -> None:
    """§5.4 输出契约: 三分类清单 + 「机械 0」收录断言。"""
    if machine_only:
        print("剩余人工 0 项(判断 0 · 条件 0 · 机械 0)")
        return
    slot_text = " / ".join(slots) if slots else "(无)"
    if family == "plan":
        # P0: 伴随 task 默认原子建, 旧的「立档阈值命中 → 手工 kb.new task」条件已消失;
        # 只有显式豁免时仍留一条人工复核理由的条件项。
        if task_waived:
            print("剩余人工 2 项(判断 1 · 条件 1 · 机械 0)")
            print(f"【判断】SLOT: {slot_text} (一次编辑填完)")
            print("【条件】已写 doc-task-waiver: 豁免理由需人工复核")
        else:
            print("剩余人工 1 项(判断 1 · 条件 0 · 机械 0)")
            print(f"【判断】SLOT: {slot_text} (一次编辑填完)")
    elif family == "task":
        print("剩余人工 1 项(判断 1 · 条件 0 · 机械 0)")
        print(f"【判断】SLOT: {slot_text} (一次编辑填完; Summary 已由 --title 预填, 可精修)")
    elif family == "issue":
        # 模板零 SLOT (W2 单栏版式沿用): 剩余人工 = 按档位填正文 —— new_issue.py 的 NEXT_STEP 口径。
        # 计数按实际 slots 派生 (评审 RB2): 「按档位填正文」恒 1 项 + 模板每格 SLOT 另计 ——
        # 现模板零 SLOT → 判断 1, 输出不变; 未来模板掺占位时计数上浮, 不静默少报。
        judged = len(slots) + 1
        print(f"剩余人工 {judged} 项(判断 {judged} · 条件 0 · 机械 0)")
        print(f"【判断】按档位填正文 (模板零 SLOT): {ISSUE_NEXT_STEP[tier]}")
    else:  # P3 二期族: pitfall / report / baseline (计划 §04, §5.3 口径)
        hints = {
            "pitfall":
                "结构化条目 yaml: 填 trigger/diagnose/fix 与真实 triggers/tags; "
                "--guard 缺省时 no_guard_reason 留空, kb.pit check 会报红直到写明原因; "
                "schema 单点 .agents/skills/memory-bank/references/pitfall-store.md",
            "report": "报告出厂即 Done (快照完成即终态); 改版直接编辑正文 —— "
                      "kb.bump 对无变更记录段的件 fail-fast 指路",
            "baseline": "baseline 族已下线: 基线切片由提交链自动生成 (见 testing/baseline.md), 不再手建 --total",
        }
        print("剩余人工 1 项(判断 1 · 条件 0 · 机械 0)")
        print(f"【判断】SLOT: {slot_text} (一次编辑填完)")
        print(f"【可选】{hints[family]}")


def main(argv: list[str] | None = None) -> int:
    _utf8_stdout()
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument(
        "family",
        choices=sorted(FAMILIES),
        help="文档族 (plan / task / issue / pitfall / report; baseline 已下线, slice 走 kb.wrap)",
    )
    parser.add_argument(
        "slug",
        nargs="?",
        default="",
        help="主键位置参数 (全族接受, 与 --topic 两形态等价, issue 26-11-08-1131): "
        "issue 族 = slug (文件名第三段兼 doc-topic 默认主键, 例: webui-cols-drift); "
        "其余族 = 专题主键 —— 同给异值即拒 (fail-fast)",
    )
    parser.add_argument("--title", required=True, help="制品标题 (档案族的 Summary 预填, 裁定 A1)")
    parser.add_argument(
        "--topic",
        default="",
        help="专题主键 (与位置参数两形态等价): plan/report=kebab; task=<领域>-<专题>; 其余族=<slug>; "
        "issue 族可选 (doc-topic 覆盖, 默认 = slug; 缺位置参数时兼作 slug)",
    )
    parser.add_argument(
        "--type",
        default="",
        help=f"issue 族问题类型 (必填; 8 类枚举单点 _common.TYPES: {' / '.join(TYPES)}; 进文件名第二段与 meta)",
    )
    parser.add_argument(
        "--summary",
        default="",
        help="issue 族一句话简述 (必填; 进 issues 索引行)",
    )
    parser.add_argument(
        "--tier",
        default=None,
        choices=TIERS,
        help="issue 族档位 (默认由 --type 经 TIER_BY_TYPE 推导; 显式指定可覆盖, 如 test 失败用例用 standard)",
    )
    parser.add_argument(
        "--module",
        default="未分类",
        help="issue 族涉及模块/领域 (默认「未分类」)",
    )
    parser.add_argument(
        "--reporter",
        default="未署名",
        help="issue 族发现者 (worktree / agent / 会话; 默认「未署名」)",
    )
    parser.add_argument(
        "--refs",
        default="",
        help="引用目标 (英文逗号分隔; 绝对/仓库根相对/mb 相对三形态) —— D4 自动双向补链: "
        "本件写 doc-refs / **Refs:**, 目标件反向声明本件 (只动元数据行, 幂等)"
    )
    parser.add_argument(
        "--steps",
        default="",
        help="plan 族专用: 逗号分隔的 step id (如 'scan,implement,verify'), 原子写进伴随 task YAML; "
        "同 topic 已存在则按 id 合并, 保留已完成步骤、追加新步骤",
    )
    parser.add_argument(
        "--no-task",
        default=None,
        help="plan 族专用: 显式豁免伴随 task, 必须给理由; 理由写进计划 meta doc-task-waiver, "
        "不静默跳过 (与 --steps 互斥; 缺省 None 与显式空串两态分明, 空理由 fail-fast)",
    )
    parser.add_argument(
        "--legacy-md",
        action="store_true",
        help="task 族专用: 显式走冻结的 .md 模板 (存量档案兼容/回归夹具); "
        "默认新建 .yaml 机器区档案",
    )
    parser.add_argument(
        "--class",
        dest="doc_class",
        default="",
        help=f"坑档类 (7 类枚举之一, 单点 _common.PITFALL_CLASSES: {' / '.join(PITFALL_CLASSES)}; 仅 pitfall 族)",
    )
    parser.add_argument(
        "--triggers",
        default="",
        help="触发词 (英文逗号分隔) —— 坑档 yaml 的 triggers 数组: 路由判断不可派生, 走参数 "
        "(裁定 A7 参数分支); 不足 3 个时骨架补 TODO 占位; 仅 pitfall 族",
    )
    parser.add_argument(
        "--guard",
        default="",
        help="坑档守阵 (测试 node id 或路径) —— 仅 pitfall 族: 给出则骨架写非空 guard 且缺省 "
        "no_guard_reason (过 L1); 不给则写 guard: null + 空 no_guard_reason (L1 必报红, 逼填原因)",
    )
    parser.add_argument(
        "--total",
        default="",
        help='已退役: baseline 族随 S3b 下线 —— 切片由提交链从 .test-reports/last.json 自动生成, 不再手建 --total',
    )
    parser.add_argument("--root", help="仓库根 (默认向上找 .git)")
    parser.add_argument("--mb-dir", help="memory-bank 目录 (默认 <root>/memory-bank)")
    args = parser.parse_args(argv)

    family = args.family
    spec = FAMILIES[family]

    # S3b: 手建基线路径整体下线 —— 族仍留在注册表里只为认得它并给出指路,
    # 放在所有族参数校验之前, 所以 --total 不再是必填 (给了也同样拒)。
    if family == "baseline":
        return _fail(
            "baseline 族已下线: 基线切片由提交链从 .test-reports/last.json 自动生成 "
            "(见 memory-bank/testing/baseline.md); 不再手建 --total"
        )

    # --- P0 机器区参数门禁 (fail-fast: 之后假定标志不冲突)
    if args.steps and family != "plan":
        return _fail("--steps 仅 plan 族可用 (issue 的占位步骤固定为 verify, task 无计划步骤)")
    # F5: None = 未给; "" / 空白 = 显式给出但理由为空 —— 两态分明, 空串不得静默当成「未豁免」。
    if args.no_task is not None and family != "plan":
        return _fail("--no-task 仅 plan 族可用 (issue 无条件建伴随 task, 不提供豁免)")
    if args.no_task is not None and args.steps:
        return _fail('--no-task 与 --steps 互斥: 要么显式豁免并写理由, 要么定义步骤建伴随 task')
    if args.legacy_md and family != "task":
        return _fail("--legacy-md 仅 task 族可用 (存量档案兼容路径)")
    yaml_task = family == "task" and not args.legacy_md
    if yaml_task and args.refs:
        return _fail("--refs 不适用于 .yaml task 档案: 机器区用 plan/issues 字段表达认领链 "
                     "(或显式 --legacy-md 走旧 md 的 **Refs:** 行)")
    if args.guard and family != "pitfall":
        return _fail("--guard 仅 pitfall 族可用 (坑档条目字段)")
    if family == "pitfall" and args.refs:
        return _fail("--refs 不适用于 pitfall 族: 结构化条目不存手写引用, "
                     "外部引用改写为 kb.pit show <id> 由 refs 步统一处理")

    if family == "slice":
        return _fail(
            "slice 族不由 kb.new 建 (拍板: 切片统一由 kb.wrap 收尾处理) —— "
            '用 commands run kb.wrap --topic <slug> --did ".." (不存在则按模板建, 存在则抬最后活动)'
        )

    root = Path(args.root).resolve() if args.root else find_root()
    mb = resolve_mb_dir(root, args.mb_dir)

    # --- 项目配置 (S1 配置化): 领域枚举/跨 clone 查重范围读 `<skill>/config/project.toml`;
    # 文件缺失 → {} (宽容回落: 各校验点跳过并必打提示, D13); 解析失败 → fail-fast
    try:
        config = load_project_config()
    except tomllib.TOMLDecodeError as exc:
        return _fail(f"skill 项目配置解析失败 ({PROJECT_CONFIG}): {exc} —— 修好该文件或移走后重跑")
    domains = config_domains(config)
    sibling_names = config_sibling_names(config)

    # --- 取时 (timekit 单点) 与命名校验 (fail-fast: 之后假定命名合法)
    moment = timekit.now()
    tier = ""  # 档位选模板族 (issue) 的推导档位; 其余族空串
    if family == "issue":
        # W3 (计划 26-11-07-0549): issue 族参数校验 —— slug 位置参数 + --type/--summary 必填
        # 传参统一 (issue 26-11-08-1131): 位置缺省时 --topic 兼作 slug (文件名第三段 = doc-topic,
        # 与默认主键口径一致); 位置给足时 --topic 仍是 doc-topic 覆盖 (既有合法形态, 守阵钉住)
        if not args.slug and args.topic:
            args.slug = args.topic
        if not args.slug:
            return _fail(
                "issue 族必须带 <slug> (位置参数; 缺位置时也可用 --topic 兼作) "
                "(小写英文短横线, 例: webui-cols-drift) —— 文件名第三段兼 doc-topic 默认主键"
            )
        if not SLUG_RE.match(args.slug):
            return _fail(f"slug 不合规: {args.slug!r} (要求小写英文短横线, 例 webui-cols-drift)")
        if args.topic and not SLUG_RE.match(args.topic):
            return _fail(f"--topic 必须是 kebab (小写英文数字 + 短横线): {args.topic!r}")
        if not args.type:
            return _fail(f"issue 族必须带 --type (8 类枚举单点 _common.TYPES: {' / '.join(TYPES)})")
        if args.type not in spec.type_enum:
            return _fail(
                f"--type 必须是 8 类之一 ({' / '.join(TYPES)}): 现为 {args.type!r} —— "
                "扩类型先改 _common.TYPES (命名正则/索引校验/文件名中段全部跟着走)"
            )
        if not args.summary:
            return _fail("issue 族必须带 --summary (一句话简述, 进 issues 索引行)")
        # .get 而非 []: 扩 TYPES 未同步 TIER_BY_TYPE 时走 _fail (守阵: 注册表测试的
        # set(TYPES) <= set(TIER_BY_TYPE)), 不裸 KeyError —— 增删类型只改 TYPES 一处的
        # 单点声明要求映射表跟着走, 缺了这里宁可当场指路
        tier = args.tier or TIER_BY_TYPE.get(args.type, "")
        if not tier:
            return _fail(
                f"类型 {args.type!r} 在 TIER_BY_TYPE 无默认档位 —— 扩 TYPES 时须同步补 TIER_BY_TYPE "
                "(否则档位推不出, 模板选不了; 修完重跑本命令)"
            )
    else:
        # 传参统一 (issue 26-11-08-1131): 专题主键位置参数与 --topic 两形态等价 (跨族套形态不再 rc=1)
        # —— 同给异值即拒 (fail-fast: 主键不可歧义), 同值幂等放行
        if args.slug and args.topic and args.slug != args.topic:
            return _fail(
                f"{family} 族位置参数与 --topic 同时给出且值不同, 专题主键不可歧义: "
                f"{args.slug!r} vs {args.topic!r} —— 二选一 (两形态等价)"
            )
        args.topic = args.topic or args.slug
        if not args.topic:
            return _fail(f"{family} 族必须带专题主键 (位置参数或 --topic 均可)")
        if not SLUG_RE.match(args.topic):
            return _fail(f"专题主键必须是 kebab (小写英文数字 + 短横线): {args.topic!r}")

    # --- P3 二期族参数校验 (fail-fast, 之后假定输入合法)
    if family == "pitfall":
        if not args.doc_class:
            return _fail(f"pitfall 族必须带 --class (坑档目录第二段; 7 类枚举单点: {' / '.join(PITFALL_CLASSES)})")
        if args.doc_class not in PITFALL_CLASSES:
            return _fail(
                f"--class 必须是 7 类之一 ({' / '.join(PITFALL_CLASSES)}): 现为 {args.doc_class!r} —— "
                "扩类先改 _common.PITFALL_CLASSES (三处同步: 常量/目录/README 细路由)"
            )
        if not args.triggers:
            return _fail(
                "pitfall 族必须带 --triggers (触发词是路由判断不可派生, 走参数 —— 裁定 A7 参数分支; "
                "头部区零 SLOT 契约: 三行头的 `> 触发:` 行由命令填, 不留 SLOT)"
            )

    template_name: str | None = None  # 分级族 (issue) 按档位选出的模板名; 其余族走 spec.template

    if family == "plan":
        filename = f"{moment.strftime('%y-%m-%d-%H%M')}-plan-{args.topic}.html"
        values = {
            "TITLE": _html_escape(args.title),
            "TOPIC": _html_escape(args.topic),
            "STAMP": moment.strftime("%y-%m-%d-%H%M"),
        }
    elif family == "task":
        # 领域段 = 最长前缀匹配 (`_common.match_domain` 单点): 枚举含短横线项
        # (`memory-bank`), 首段切分会让它永远不可达 (P1 缺陷, P2 补)。
        # 枚举来自配置 [domains] (S1); 未配置/为空/形态不对 → 跳过校验并必打提示 (宽容回落, D13)
        if not domains:
            _warn(
                "未配置领域枚举 (<skill>/config/project.toml [domains] values 缺失、为空或形态不对) "
                "—— 跳过领域校验; 配置后恢复 (领域枚举改动只改配置, 不触代码)"
            )
        elif match_domain(args.topic, domains) is None:
            return _fail(
                f"专题主键首段必须是领域枚举之一 ({', '.join(domains)}): "
                f"现为 {args.topic.split('-', 1)[0]!r} (位置参数或 --topic 传入均可)"
            )
        # P0: 新建档案默认落 .yaml 机器区; --legacy-md 显式走冻结的 .md 模板。
        filename = f"{moment.strftime(timekit.STAMP_FMT)}-{args.topic}.{'yaml' if yaml_task else 'md'}"
        values = {
            "STEM": Path(filename).stem,
            "TITLE": args.title,
            "DATE": moment.strftime(timekit.TIME_FMT),  # `**Added:**` / `**Updated:**` 到分 (D12)
            "TOPIC": args.topic,
        }
    elif family == "issue":
        # W3 建件收编: 模板按档位选 (spec.template_by_tier), 零 SLOT; 出厂恒 Open (spec.default_status)。
        # doc-topic 主键默认 = slug (一题一专题); 多条 issue 共用一专题时显式 --topic 覆盖。
        # 不设 --project (D2 可移植性参数随 new_issue.py 退役): 模板占位恒替换为空串。
        stamp = moment.strftime(timekit.STAMP_FMT)
        filename = f"{stamp}-{args.type}-{args.slug}{spec.ext}"
        raw = {
            "SLUG": args.slug,
            "STAMP": stamp,
            "DATE": moment.strftime(timekit.TIME_FMT),
            "TITLE": args.title,
            "SUMMARY": args.summary,
            "MODULE": args.module,
            "STATUS": spec.default_status,
            "REPORTER": args.reporter,
            "TYPE": args.type,
            "TIER": tier,
            "TOPIC": args.topic or args.slug,
            "PROJECT": "",
        }
        # 统一转义 (quote=True, 沿用 new_issue.py 口径): meta 的 content 不被引号截断
        values = {key: html.escape(value, quote=True) for key, value in raw.items()}
        template_name = spec.template_by_tier[tier]
    elif family == "pitfall":
        # 计划 26-12-04-0912: 一条一 yaml, 骨架直接落 `_data/<class>/<id>.yaml` (D5)。
        # 头部零 SLOT 契约由 yaml 模板接手: 机器字段 (id/class/title/triggers/guard) 全派生,
        # guard 缺省时特意留空 no_guard_reason —— 这是 L1 (6) 该报红的必填判断, 不是漏填。
        filename = f"{args.topic}.yaml"
        guard = args.guard.strip()
        values = {
            "ID": args.topic,
            "CLASS": args.doc_class,
            "TITLE": _yaml_quote(args.title),
            "TRIGGERS": _pitfall_trigger_lines(args.triggers),
            "GUARD": _yaml_quote(guard) if guard else "null",
            "NO_GUARD_REASON": "" if guard else 'no_guard_reason: ""',
        }
    elif family == "report":
        filename = f"{moment.strftime('%y-%m-%d-%H%M')}-report-{args.topic}.html"
        values = {
            "TITLE": _html_escape(args.title),
            "TOPIC": _html_escape(args.topic),
            "STAMP": moment.strftime("%y-%m-%d-%H%M"),
        }
    elif family == "baseline":
        filename = f"{moment.strftime('%y-%m-%d-%H%M')}-{args.topic}.md"
        values = {
            "TOTAL": args.total,
            "TITLE": args.title,
            "TIME": moment.strftime("%Y-%m-%d %H:%M"),  # `> 基线时间:` 排序键 (回退用文件名前缀)
        }
    else:  # pragma: no cover - FAMILIES 增族时同步这里 (progress 族已随 2026-11-08 重构删除)
        return _fail(f"未知族: {family}")

    # --- 派生不变量守卫: 拼出的文件名必须合族命名正则 (单点 `_common` 与 check_doc_templates
    # 同源)。SLUG_RE/领域枚举是主闸, 这里防的是「建件端正则与守卫端正则各自演化」的失配 ——
    # 建件时就红, 不等建完进了检查面才发现建出来的件守卫自拒。
    name_re = TASK_YAML_FILE_RE if yaml_task else spec.naming_re
    if not name_re.match(filename):
        return _fail(f"派生文件名不合 {family} 族命名正则 ({name_re.pattern}): {filename}")

    # --- 目标路径 (坑档带 `--class` 第二段子目录; 其余族单段)
    if family == "pitfall":
        target = mb / spec.dir / args.doc_class / filename
    else:
        target = mb / spec.dir / filename
    if target.exists():
        return _fail(f"目标文件已存在: {rel_posix(target, root)} —— 幂等拒绝; 改版请直接编辑该文件")

    if family == "task":
        # 跨 clone 查重范围来自配置 [siblings] (S1); 未配置/形态不对 → 跳过**跨 clone 部分**
        # 并必打提示 (宽容回落, D13) —— 本 clone 查重不随回落丢失, 照查;
        # 显式空列表 = 单 clone, 静默不查跨 clone (合法配置)
        sibling_dirs: list[Path] = []
        if sibling_names is None:
            _warn(
                "未配置跨 clone 查重范围 (<skill>/config/project.toml [siblings] tasks_dirs 缺失或形态不对) "
                "—— 跳过跨 clone 查重 (本 clone 照查); 配置后恢复"
            )
        else:
            sibling_dirs = _sibling_tasks_dirs(root, sibling_names)
        dup = _check_duplicate(args.topic, mb, root, sibling_dirs)
        if dup:
            return _fail(dup)

    # --- P0 伴随 task YAML: plan/issue 默认原子建或并; plan 可用 --no-task 显式豁免
    # F1: 这里只做**只读预检** (定落点 / 验旧档 / 查 .md 双源), 真写在主件落盘且 refs 校验通过之后 ——
    # 任何前置拒绝都不留下孤儿或被改写的 task YAML。
    forward_refs: list[str] = []  # 新件 doc-refs 的机器区补充 (task / 同专题 plan|issue)
    reverse_targets: list[Path] = []  # 需反向声明本件的同专题旧件
    waiver_reason = ""
    task_path: Path | None = None
    task_exists = False
    task_rel = ""
    link_plan = ""
    link_issues: list[str] = []
    step_ids: list[str] = []
    topic_docs: list[Path] = []
    companion_topic = ""

    if family in ("plan", "issue"):
        self_rel = rel_posix(target, root)
        if family == "plan":
            if args.no_task is not None:
                waiver_reason = args.no_task.strip()
                if not waiver_reason:
                    return _fail("--no-task 必须给出非空理由; 显式豁免不写空值 (不静默跳过)")
            try:
                step_ids = _parse_step_ids(args.steps)
            except ValueError as exc:
                return _fail(str(exc))
            topic_docs = _find_docs_by_topic(mb, "issues", args.topic, "doc-topic")
            topic_rels = [rel_posix(p, root) for p in topic_docs]
            link_plan = self_rel
            link_issues = topic_rels
            companion_topic = args.topic
        else:
            step_ids = ["verify"]  # issue 出生即建 task: 单个占位步骤
            companion_topic = args.topic or args.slug
            topic_docs = _find_docs_by_topic(mb, "plans", companion_topic, "doc-topic")
            topic_rels = [rel_posix(p, root) for p in topic_docs]
            link_plan = topic_rels[0] if topic_rels else ""
            link_issues = [self_rel]
        forward_refs.extend(topic_rels)
        reverse_targets.extend(topic_docs)
        if not waiver_reason:
            try:
                task_path, task_exists = _preflight_task_path(mb, companion_topic, moment, plan=link_plan)
            except ValueError as exc:
                return _fail(f"伴随 task YAML 预检失败: {exc}")
            task_rel = rel_posix(task_path, root)
            forward_refs.insert(0, task_rel)

    # --- D4 反向认领: 先解析 refs (fail-fast, 不落半文件), 本件正向声明写进渲染结果
    ref_targets: list[Path] = []
    refs: list[str] = []
    if args.refs:
        resolved = _resolve_refs(args.refs, root, mb)
        if isinstance(resolved, str):
            return _fail(resolved)
        refs, ref_targets = resolved
    for ref in forward_refs:
        if ref and ref not in refs:
            refs.append(ref)

    if yaml_task:
        # 机器区档案零 SLOT: schema 单点在 task_yaml.write, 不走模板渲染。
        try:
            task_yaml.write(
                target,
                task_yaml.new_document(args.topic, moment=moment),
            )
        except (OSError, ValueError) as exc:
            return _fail(f"task YAML 落盘失败: {exc}")
        print(f"已建 {rel_posix(target, root)} (机器区 schema; SLOT 0)")
        slots = []
    else:
        # --- 渲染后一次落盘 (渲染失败即停, 不落半文件)
        try:
            rendered = _render(spec, values, template_name)
        except OSError as exc:
            return _fail(f"读模板失败: {exc}")
        if waiver_reason:
            rendered = set_html_meta(rendered, "doc-task-waiver", html.escape(waiver_reason, quote=True))
        if refs:
            rendered = _chain_refs(rendered, refs, spec.ext)

        slots = [s.strip() for s in SLOT_RE.findall(rendered)]
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(rendered, encoding="utf-8", newline="\n")

        if family == "issue":
            print(f"已建 {rel_posix(target, root)} (模板零 SLOT; 正文 TODO 按档位填写)")
        else:
            print(f"已建 {rel_posix(target, root)} ({len(slots)} 处 SLOT 待填)")
        if waiver_reason:
            print(f"已写入显式豁免 doc-task-waiver: {waiver_reason} (未建伴随 task)")

        # --- D4 反向补链: 目标件补/并对本件的反向声明 (只动元数据行, 幂等)
        chain_targets: list[Path] = []
        for path in [*ref_targets, *reverse_targets]:
            if path not in chain_targets:
                chain_targets.append(path)
        if chain_targets:
            chained = _reverse_chain(chain_targets, rel_posix(target, root), root)
            for line in chained:
                print(f"已双向补链 {line}")

    # --- P0 伴随 task 落盘 (F1: 主件已写、refs 已校验通过才到这里)
    if task_path is not None:
        try:
            _ensure_task_yaml(
                mb,
                companion_topic,
                moment,
                path=task_path,
                exists=task_exists,
                plan=link_plan,
                issues=link_issues,
                steps=task_yaml.make_steps(step_ids, moment),
                steps_provisional=(family == "issue"),
            )
        except (OSError, ValueError) as exc:
            return _fail(f"伴随 task YAML 写入失败: {exc}")
        print(f"已建/已并 {rel_posix(task_path, root)} (伴随 task YAML)")

        # F2/F4: task 的 plan 字段声明了某个同专题计划 → 该计划必须反向声明 task,
        # 否则 check_claim_chain 判「认领链单向」。waived / 存量计划同走这条补链。
        # 只对 link_plan 那一份补: 给其余命中计划补链会造出「计划声明 task、task 未声明它」
        # 的新单向边, 反而把闸门判红。
        if family == "issue" and link_plan:
            plan_targets = [p for p in topic_docs if rel_posix(p, root) == link_plan]
            if plan_targets:
                try:
                    chained = _reverse_chain(plan_targets, task_rel, root)
                except OSError as exc:
                    return _fail(f"伴随 task 反向补链失败: {exc}")
                for line in chained:
                    print(f"已双向补链 {line}")

    # --- 建后重建该族索引 (2026-11-08 重构 W3: 仅 pitfall 族仍有索引面 = gen_kb_index;
    #     plan/task/issue/report/baseline 的 index_script 已让位为空串 → 空表, 不再重建)
    try:
        rebuilt = _rebuild_index(spec, root, mb)
    except ValueError as exc:
        # 防御: 生成器对库内异常数据抛 ValueError —— 文件已建, 失败不能断在静默
        sys.stderr.write(f"[STOP] 文件已建, 但索引重建失败: {exc}\n"
                         "处置后运行 commands run kb.index 重建索引\n")
        return 1
    if rebuilt:
        print("已重建索引: " + ", ".join(rel_posix(p, root) for p in rebuilt))

    print()
    _print_remaining(family, slots, tier, machine_only=yaml_task, task_waived=bool(waiver_reason))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
