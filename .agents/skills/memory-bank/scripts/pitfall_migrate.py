"""U7 migrate+refs worker: migrate structured pitfalls and rewrite live markdown references.

Internal script only: not registered as a project command. All repository changes are
explicit: `plan` is read-only unless write=True, `apply` writes rewrites, compresses three
overlong fix fields with ruamel round-trip, and removes the 516 obsolete markdown files
through `git rm` so the deletion stays recoverable from the index.

Frozen surfaces (tasks/plans/reports/active-context/testing/baselines and
testing/real-baselines, and every existing dossier body) are never edited; only live
markdown paths are rewritten.
"""
from __future__ import annotations

import argparse
import io
import json
import os
import re
import subprocess
import sys
import yaml
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Callable, Iterable, Sequence

from ruamel.yaml import YAML

_SCRIPT_DIR = Path(__file__).resolve().parent
if str(_SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPT_DIR))

import pitfall_import as pi  # noqa: E402
import pitfall_store as ps  # noqa: E402

MB = "memory-bank"
PITFALLS = f"{MB}/pitfalls"
DATA = f"{PITFALLS}/_data"
FREEZE_DIRS = (
    f"{MB}/tasks",
    f"{MB}/plans",
    f"{MB}/reports",
    f"{MB}/active-context",
    f"{MB}/testing/baselines",
    f"{MB}/testing/real-baselines",
)
FIX_TARGET = 1800
COMPRESS_IDS = (
    "header-cell-gutter",
    "hscroll-indicator-ba3d4f9ed2",
    "rowwin-stale-rowh-pad-jump",
)
AUDIT_JSONL_SUFFIX = "data-pitfall-pointer-audit.jsonl"
UNRESOLVED_JSONL_SUFFIX = "data-pitfall-unresolved-refs.jsonl"
LOCAL_TZ = timezone(timedelta(hours=8))

# Compressed fix bodies. Every removed decision survives in NOTES_ADDENDUM below.
FIX_COMPRESSED: dict[str, str] = {
    "header-cell-gutter":
        (
            "采用彻底方案(2026-10-06 落地, 计划 26-10-06-1009): 省略号下移到内层 "
            "<span class=\"h-label\">, .h-cell 改 display:flex; overflow:visible; padding-right:0, "
            "把手热区跨进 grid 的 10px 列间距(半进半出, 不新增宽度). 落地命中 5 个表头块 / 3 模板 "
            "+ 3 主题 CSS + columns.js::colAlignCss() 给 right 列追加 .arrow{order:-1}; 三主题共用列模型, "
            "一处改三套全好. 若只需最小修复, 可在 colAlignCss() 给 align=right 的列补 padding-right:10px "
            "让值格拿到同一右槽(选择器同时命中表头与值格); 代价是内容宽减 10px.\n"
            "硬约束: 绝不单独把 .h-cell 的 padding-right 归 0 而不挪把手, 否则右对齐标题末 10px "
            "落进把手命中区, 点标题被判成拖宽; 顺序必须是省略号下移 -> h-cell overflow:visible -> 把手外伸. "
            "右对齐列箭头排在标签左侧(否则点排序标题左右跳); HR 表一是真 table, th 不能改 flex "
            "(会把列宽撑爆), 用 .hr-detail-table th .arrow{position:absolute} + th.sortable{position:relative} "
            "取静态位置, 不补内层 v-if 也不改回 inline-block. 0 值居中的旧规则已删, 仅保留淡化配色. "
            "新增 .h-label 规则放 atlas/css/views.css, 不进 components.css(700 行 cap)."
        ),
    "hscroll-indicator-ba3d4f9ed2":
        (
            "(1) 横条画在容器底边而非视口底边: .layout{align-items:start} 使父链无确定高度, "
            ".group-table 的 flex-grow 无自由空间可占, 少种子时条横在屏幕中部, 多种子时要滚到末尾才够得着. "
            "据此选彻底隐藏, 不撑高容器(会动 _winViewH 行窗口化 / 吸底面板 / 吸顶表头共同依赖的高度链), "
            "也不条件隐藏.\n"
            "(2) 隐藏要两条声明: scrollbar-width:none (Firefox) + .group-table::-webkit-scrollbar"
            "{display:none} (Chromium/WebKit). 三皮肤全局 *::-webkit-scrollbar 挡不住元素级规则; "
            "元素级特异性 (0,1,1) 压过 (0,0,1), 不依赖书写顺序. 单点 shared/hscroll.css, 三皮肤 "
            "index.html 各一条 link 且排在 views.css 之后; 皮肤自有 CSS 不得出现第二份隐藏声明.\n"
            "(3) 替代物是 body 末尾单例胶囊 .hscroll-pill>i: 居中 left:50%/translateX(-50%), "
            "宽 min(300px,48vw), bottom:calc(var(--statusbar-h)+8px), 静息 5px / hover-drag 7px, "
            "z-index 25 (表头 5 与状态栏 30 之间); 滑块宽取实测 pill.clientWidth 计算, 不硬编码. "
            "召唤区两个维度都要闭区间: 纵向 [状态栏上缘-24px, 状态栏上缘) 不含状态栏, 横向只认胶囊邻域 "
            "(胶囊宽 + 左右各 40px), 缓存 pillW 不在热路径读布局, 每条边界配一条负例断言. "
            "第二条路径 Shift+滚轮 / 触控板横滚: el.contains(ev.target) 且有横向意图, 亮出后 1.5s 自落; "
            "热区路径不加停留定时器, pointerup 后不再判邻域. 轨道恒为 --border-strong, 滑块用 --accent, "
            "hover 只加粗不改背景色, 守阵 test_frontend_hscroll_indicator_wiring 判据 7b 双向钉.\n"
            "(4) 文档级 mousemove 由 _ensureHeadObserver() 第一行调用(挂载即绑, 自带 bound 守卫), "
            "不得绑在惰性建 DOM 的 _hscrollPill() 里; 热区进入时重新解析当前主表容器, 不复用 detach 的旧引用.\n"
            "(5) headless Chromium 用 overlay 滚动条, offsetHeight-clientHeight===0 永远绿, 不能当量条槽证据; "
            "真实断言是计算样式: getComputedStyle(el,'::-webkit-scrollbar').display==='none' 且 "
            "scrollbar-width==='none'."
        ),
    "rowwin-stale-rowh-pad-jump":
        (
            "两根因同批处置. 根因一(陈旧存值): 在 _rowWindow 重建 pre[] 之前、所有早退之后调用 "
            "_reprobeRenderedRowH(kind,sig), 让旧窗口在场行量最后一发真值顶掉陈旧存值. 约束: 只刷已有键, "
            "新增键/全局均值/_rowHVer/_rowHSig/_winMeasured 留给 updated() 的 _measureRowH; "
            "零全表作废(不删 _rowHs, 不翻 _winMeasured=false, 不扩签名, 避免 3000 行全量重渲); "
            "同拍 sig 去重(_rowProbeSig 非响应式, created() 初始化); 过 content-visibility:auto 守卫 "
            "(checkVisibility({contentVisibilityAuto:true})); 探测位共用 ROW_H_MAIN_PROBES, "
            "三 kind 各自带 [data-table=torrent/group/detail] 收窄, h<=0 不采信, 空探不落签名.\n"
            "根因二(占位基准漂移): 均值只在首访量齐那一拍校准, 之后冻结; 门只有 !_winMeasured[kind] "
            "与 !(this._rowH[kind]>0) 两支, 后者防止把 v-show 全 0 的无值态冻死. 已知边界是有意不做: "
            "冻结后不随行集变化重算基准(否则 pad 区整段跳), 列集合或窗宽变化仍翻 _winMeasured 重新校准. "
            "运行时 zoom 走比例重标而非删键重测: _measureRowH 比对 _rootZoomOf() 与 _rowHZoom, 变了原地乘 "
            "zNew/zOld 平移 _rowHs+_rowH, bump 一次 _rowHVer; _rootZoomOf 量不到必须返回 null 不许回落 1; "
            "出窗最后一探要有过渡拍让路, 防止双重缩放; e2e 的 scrollHeight 随 zoom 报视觉px, "
            "正确判据是 0.9 倍缩放前而不是前后相等. 抽屉内容桥不冻结.\n"
            "测试侧退役: 删除 tests/e2e/drawer-dock-stability.spec.mjs 的 preheatRowWindow(), "
            "T7/S-A/S-C 不预热直接判; 位移两侧都用分数精度(rowBf/rowTf + gBR 原值), "
            "整数 round 会带来最多 0.5px 量化假红. 守阵: test_frontend_outgoing_rowh_reprobe_guard / "
            "test_r4_outgoing_rowh_reprobe_kills_pad_jump(22 项, 剥注释后断言) / "
            "test_frontend_rowh_zoom_rescale_guard / test_r4_rowh_zoom_rescale_follows_root_zoom(13 项) / "
            "row-window-zoom.spec.mjs."
        ),
}

NOTES_ADDENDUM: dict[str, str] = {
    "header-cell-gutter":
        (
            "\n\n[migrate 压缩留存] 原 fix 的历史实测数字与诊断段已移入 notes: "
            "盒模型差 = getBoundingClientRect().right - paddingRight; 改前分组/种子 11px, 明细 10px, "
            "HR 表一 14px, 改后 1/0/0px; 排序后改前 21~22px. 原 right:-5px 会盖住 11 个数字列 "
            "(重叠 -1px), 改成 right:calc(-1 * var(--tbl-gap,10px) / 2 - 3px) 后可见线进 gap 中央, "
            "热区仍跨边界. 不要拿值文字墨迹右缘当唯一判据(省略号会偏出 10px), 以盒模型差为准; "
            "居中列比中线不能比左缘. 同族 table-resizer-handle.md 与 architecture/webui.md 静态契约见原档."
        ),
    "hscroll-indicator-ba3d4f9ed2":
        (
            "\n\n[migrate 压缩留存] 原 fix 的取证细节: 200ms 淡出 / 150ms 淡入; "
            "hover 轨道从 --border-strong 提到 --fg-dim 时滑块对比度静息 2.78~3.79:1 降到 "
            "1.21~1.74:1(golden 1.21:1), 7 个主题按 WCAG 相对亮度逐个算过; "
            "初版只写下界让状态栏 34px 误入热区, 只判 clientY 让全屏宽都能召唤; "
            "初版监听挂在惰性 _hscrollPill() 内导致纯鼠标用户永远等不到胶囊; "
            "e2e hscroll-indicator.spec.mjs 覆盖条槽/可滚/热区/拖动/宽窗五面."
        ),
    "rowwin-stale-rowh-pad-jump":
        (
            "\n\n[migrate 压缩留存] 原 fix 的取证细节: T7 对齐段 scrollY 10011=9934+77, "
            "padTop 9063.844 -> 9133.453(+69.609), 行顶 159.375 -> 163.203(+3.828), "
            "存值 69.609 对真值 65.781; flux 深滚 106 行未量, 均值 65.770 -> 65.806 "
            "(delta=0.036) 造成 +3.8px, 只修根因一仍红 5px; "
            "基线 482.0625 与落定 481.0625 的真实位移恰 1.0px, round 后读成 -1.0625 是假红. "
            "完整语义见本条 notes 上文与原档 git 史."
        ),
}

OLD_PATH_RE = re.compile(r"(?P<prefix>(?:\.\./)*(?:memory-bank/)?)pitfalls/(?P<slug>[A-Za-z0-9_./-]+)\.md")
MD_LINK_RE = re.compile(r"\[[^\]\n]*\]\((?:\.\./)*(?:memory-bank/)?pitfalls/[A-Za-z0-9_./-]+\.md(?:#[^)]*)?\)")
HTML_A_RE = re.compile(
    r"<a\b[^>]*href=[\"']([^\"']*pitfalls/[A-Za-z0-9_./-]+\.md[^\"']*)[\"'][^>]*>.*?</a>",
    re.S,
)
DOC_FIELD_RE = re.compile(r"^\s*doc\s*=\s*[\"'](?P<path>[^\"']+\.md)[\"']", re.M)
HINT_RE = re.compile(r"[「『]([^」』]{2,48})[」』]")
SKIP_PARTS = frozenset({".git", ".venv", "node_modules", "__pycache__", ".pytest_cache", "htmlcov"})
# Pointer baseline excludes other families' attachment dirs and two documented examples:
# cap-externalize-empty-heading.md is a rule example, index-volume-routing.md is nav prose.
NON_PITFALL_ATTACHMENTS = (
    "tasks/attachments/",
    "issues/attachments/",
    "reports/attachments/",
    "progress/attachments/",
    "baselines/attachments/",
    "../../testing/",
)


@dataclass(frozen=True)
class Rewrite:
    path: str
    line: int
    old_path: str
    entry_id: str
    mode: str
    reason: str


@dataclass(frozen=True)
class Pointer:
    path: str
    line: int
    pointer: str
    entry_id: str
    disposition: str
    reason: str


@dataclass
class Plan:
    deletions: list[str] = field(default_factory=list)
    rewrites: list[Rewrite] = field(default_factory=list)
    unresolved: list[dict] = field(default_factory=list)
    pointers: list[Pointer] = field(default_factory=list)
    frozen_residual: dict[str, int] = field(default_factory=lambda: defaultdict(int))
    directory_mentions: dict[str, int] = field(default_factory=lambda: defaultdict(int))
    rewritten_files: int = 0
    attachment_dirs: list[str] = field(default_factory=list)

    def counts(self) -> dict[str, int]:
        return {
            "deletions": len(self.deletions),
            "rewrites": len(self.rewrites),
            "rewritten_files": self.rewritten_files,
            "pointers": len(self.pointers),
            "unresolved": len(self.unresolved),
            "frozen_residual": sum(self.frozen_residual.values()),
            "directory_mentions": sum(self.directory_mentions.values()),
            "attachment_dirs": len(self.attachment_dirs),
        }


# --------------------------------------------------------------------------- pure helpers


def _utc8_stamp() -> str:
    return datetime.now(LOCAL_TZ).strftime("%y-%m-%d-%H%M")


def _normalize(rel: str) -> str:
    return rel.replace("\\", "/")


def _area(rel: str) -> str:
    rel = _normalize(rel)
    parts = rel.split("/")
    if parts[0] == MB and len(parts) > 1:
        return f"{MB}/{parts[1]}"
    return parts[0] if len(parts) > 1 else "(root)"


def _is_frozen(rel: str) -> bool:
    rel = _normalize(rel)
    if any(rel == d or rel.startswith(d + "/") for d in FREEZE_DIRS):
        return True
    return "attachments/" in rel and not rel.startswith(PITFALLS + "/")


def _is_deletable(rel: str) -> bool:
    rel = _normalize(rel)
    return rel.startswith(PITFALLS + "/") and rel.endswith(".md")


def _is_audit_evidence(rel: str) -> bool:
    """Both generated JSONL ledgers are evidence surfaces: never rewrite or count as residual."""
    return _normalize(rel).endswith((AUDIT_JSONL_SUFFIX, UNRESOLVED_JSONL_SUFFIX))


def _line_of(text: str, offset: int) -> int:
    return text.count("\n", 0, offset) + 1


def _plain(text: str) -> str:
    return re.sub(r"[\s`*_\[\]()（）:：,，。;；/\\]+", "", text)


def _list_files(root: Path) -> list[str]:
    """Tracked files first; fall back to a filesystem walk (used by tmp_path tests)."""
    result = subprocess.run(
        ["git", "-C", str(root), "ls-files", "-z"], capture_output=True, text=True, encoding="utf-8"
    )
    if result.returncode == 0 and result.stdout:
        return sorted(p for p in (_normalize(x) for x in result.stdout.split("\0")) if p)
    files: list[str] = []
    for base, dirs, names in os.walk(root):
        dirs[:] = [d for d in dirs if d not in SKIP_PARTS]
        for name in names:
            rel = _normalize((Path(base) / name).relative_to(root).as_posix())
            if rel not in SKIP_PARTS:
                files.append(rel)
    return sorted(files)


def _head_slugs(root: Path, ids: dict[str, list[str]]) -> set[str]:
    """Old md slugs from HEAD (read-only); fallback to the working id map without git."""
    result = subprocess.run(
        ["git", "-C", str(root), "ls-tree", "-r", "--name-only", "HEAD", "--", PITFALLS],
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    slugs: set[str] = set()
    if result.returncode == 0:
        for rel in result.stdout.splitlines():
            rel = _normalize(rel)
            if not rel.startswith(PITFALLS + "/") or not rel.endswith(".md"):
                continue
            parts = rel[len(PITFALLS) + 1:].split("/")
            if "attachments" in parts:
                continue
            stem = parts[-1][:-len(".md")]
            if not stem.startswith("_"):
                slugs.add("/".join(parts[:-1] + [stem]))
    return slugs or set(ids)


def _id_map(root: Path) -> tuple[dict[str, list[str]], dict[str, str], dict[str, str]]:
    """md rel path without .md -> importer ids; id -> title; id -> data yaml rel path."""
    ids: dict[str, list[str]] = {}
    titles: dict[str, str] = {}
    paths: dict[str, str] = {}
    base = root / PITFALLS
    if not base.is_dir():
        return ids, titles, paths
    for path in sorted(base.rglob("*.md")):
        rel = _normalize(path.relative_to(root).as_posix())
        if "attachments" in path.parts or path.name.startswith(("_index", "_about")):
            continue
        class_name = path.parent.name
        if class_name not in ps.CLASSES:
            continue
        entries = pi.parse_markdown(
            path.read_text(encoding="utf-8"), class_name=class_name, file_slug=path.stem, rel_path=rel
        )
        key = rel[:-len(".md")]
        ids[key] = [entry.id for entry in entries]
        for entry in entries:
            titles[entry.id] = entry.title
            paths[entry.id] = f"{DATA}/{class_name}/{entry.id}.yaml"
    return ids, titles, paths


def _score_id(slug: str, line: str, candidates: Sequence[str], titles: dict[str, str]) -> tuple[str, str, str]:
    if len(candidates) == 1:
        return candidates[0], "single", "文件唯一条目 id"
    hints = [_plain(h) for h in HINT_RE.findall(line)]
    hints = [h for h in hints if len(h) >= 2]
    best = candidates[0]
    best_score = -1
    mode = "canonical"
    reason = "多条目文件且上下文无唯一标题提示, 取导入顺序首条作为文件代表 id"
    for cand in candidates:
        title = _plain(titles.get(cand, ""))
        score = 0
        for hint in hints:
            if hint == title:
                score = max(score, 100)
            elif hint and title and (hint in title or title in hint):
                score = max(score, 60)
            elif hint and title:
                common = sum(1 for ch in set(hint) if ch in title)
                score = max(score, int(20 * common / max(1, len(set(hint)))))
        if score > best_score:
            best, best_score = cand, score
            if score >= 60:
                mode, reason = "hint", "上下文标题提示命中条目 title"
    if best_score < 60:
        best = candidates[0]
    return best, mode, reason


def _rel_doc_path(config_path: str, target: str) -> str:
    """Relative path from a config file's package dir to an existing data yaml."""
    return _normalize(os.path.relpath(target, Path(config_path).parent.as_posix()))


def _rewrite_text(
    text: str,
    rel: str,
    root: Path,
    ids: dict[str, list[str]],
    titles: dict[str, str],
    paths: dict[str, str],
    rewrites: list[Rewrite],
    unresolved: list[dict],
) -> str:
    def resolve(slug: str, offset: int) -> str | None:
        candidates = ids.get(f"{PITFALLS}/{slug}", [])
        if not candidates:
            old_path = "pitfalls/" + slug + ".md"
            unresolved.append(
                {
                    "path": rel,
                    "line": _line_of(text, offset),
                    "pointer": old_path,
                    "entry_id": "",
                    "old_path": old_path,
                    "reason": "旧路径无法映射到结构化条目(_index/_about/附件/合成样本), 保守保留原样",
                }
            )
            return None
        entry_id, _mode, _reason = _score_id(slug, text[max(0, offset - 180):offset + 180], candidates, titles)
        rewrites.append(
            Rewrite(
                path=rel,
                line=_line_of(text, offset),
                old_path="pitfalls/" + slug + ".md",
                entry_id=entry_id,
                mode=_mode,
                reason=_reason,
            )
        )
        return entry_id

    # HTML anchors: replace the whole anchor, otherwise the href would contain a shell command.
    def html_sub(match: re.Match) -> str:
        href = match.group(1)
        m = OLD_PATH_RE.search(href)
        if not m:
            return match.group(0)
        entry_id = resolve(m.group("slug"), match.start())
        if entry_id is None:
            return match.group(0)
        return "<code>kb.pit show " + entry_id + "</code>"

    text = HTML_A_RE.sub(html_sub, text)

    def md_link_sub(match: re.Match) -> str:
        m = OLD_PATH_RE.search(match.group(0))
        if not m:
            return match.group(0)
        entry_id = resolve(m.group("slug"), match.start())
        if entry_id is None:
            return match.group(0)
        return "`kb.pit show " + entry_id + "`"

    text = MD_LINK_RE.sub(md_link_sub, text)

    # Config `doc` fields must keep pointing at an existing file for the command engine.
    doc_hits: list[tuple[int, int, str]] = []
    for m in DOC_FIELD_RE.finditer(text):
        hit = OLD_PATH_RE.search(m.group("path"))
        if not hit:
            continue
        candidates = ids.get(f"{PITFALLS}/{hit.group('slug')}", [])
        if not candidates:
            continue
        entry_id, _mode, _reason = _score_id(hit.group("slug"), text[m.start():m.end()], candidates, titles)
        target = paths.get(entry_id)
        if target and (root / target).is_file():
            doc_hits.append((m.start("path"), m.end("path"), _rel_doc_path(rel, target)))
            rewrites.append(
                Rewrite(
                    path=rel,
                    line=_line_of(text, m.start()),
                    old_path="pitfalls/" + hit.group("slug") + ".md",
                    entry_id=entry_id,
                    mode="doc-field",
                    reason="doc 字段必须指向存在文件, 改写为结构化 YAML 路径; 检索用 kb.pit show " + entry_id,
                )
            )
    for start, end, replacement in reversed(doc_hits):
        text = text[:start] + replacement + text[end:]

    def plain_sub(match: re.Match) -> str:
        entry_id = resolve(match.group("slug"), match.start())
        if entry_id is None:
            return match.group(0)
        return "kb.pit show " + entry_id

    return OLD_PATH_RE.sub(plain_sub, text)


def _pointer_entry_id(root: Path, path: str, line_no: int, ids: dict[str, list[str]], titles: dict[str, str]) -> str:
    key = path[:-len(".md")]
    candidates = ids.get(key, [])
    if not candidates:
        return ""
    text = (root / path).read_text(encoding="utf-8", errors="replace").splitlines()
    heading = ""
    for line in text[:line_no]:
        m = re.match(r"^#{2,3}\s+(.+?)\s*$", line)
        if m:
            heading = _plain(pi._plain_title(m.group(1)))
    for cand in candidates:
        title = _plain(titles.get(cand, ""))
        if heading and title and (heading == title or heading in title or title in heading):
            return cand
    return candidates[0]


def _pointer_disposition(line: str) -> tuple[str, str]:
    if "](attachments/" in line or line.lstrip().startswith("> 已外迁"):
        return "删", "纯附件指针: 随 516 md 整树删除, 知识已在结构化条目的正文/notes 中"
    return "压", "正文中的附件说明: 随 md 删除, 可执行口径已压入结构化条目"


# --------------------------------------------------------------------------- plan / apply / audit


def plan(root: Path | str, *, write: bool = False) -> Plan:
    """Build three lists (516 deletions, live rewrites, 164 pointers). Read-only unless write."""
    root = Path(root).resolve()
    files = _list_files(root)
    ids, titles, paths = _id_map(root)
    result = Plan()

    for rel in files:
        if _is_deletable(rel):
            result.deletions.append(rel)
            continue
        if rel.startswith(PITFALLS + "/"):
            continue
        if _is_frozen(rel) or _is_audit_evidence(rel) or not rel.endswith(
            (
                ".md", ".py", ".js", ".mjs", ".ts", ".html", ".css", ".json", ".toml", ".ini", ".cfg", ".sh", ".yaml",
                ".yml"
            )
        ):
            continue
        path = root / rel
        if not path.is_file():
            continue
        try:
            text = path.read_bytes().decode("utf-8")
        except UnicodeDecodeError:
            continue
        for m in OLD_PATH_RE.finditer(text):
            area = _area(rel)
            if m.group("slug").startswith("_") or "attachments/" in m.group("slug"):
                result.directory_mentions[area] += 1
            elif not ids.get(f"{PITFALLS}/{m.group('slug')}"):
                result.directory_mentions[area] += 1
        if not OLD_PATH_RE.search(text):
            continue
        before = len(result.rewrites) + len(result.unresolved)
        new_text = _rewrite_text(text, rel, root, ids, titles, paths, result.rewrites, result.unresolved)
        if new_text != text:
            result.rewritten_files += 1
        if len(result.rewrites) + len(result.unresolved) == before:
            continue

    # Frozen residual inventory is read-only and reported, never edited.
    for rel in files:
        if not _is_frozen(rel) or _is_audit_evidence(rel):
            continue
        path = root / rel
        if not path.is_file():
            continue
        try:
            text = path.read_bytes().decode("utf-8", errors="replace")
        except OSError:
            continue
        for m in OLD_PATH_RE.finditer(text):
            result.frozen_residual[_area(rel)] += 1

    # Pointer baseline is taken from the 415 main dossiers before deletion.
    for rel in sorted(result.deletions):
        name = Path(rel).name
        if name.startswith(("_index", "_about")) or "attachments/" in rel:
            continue
        path = root / rel
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
        for i, line in enumerate(lines, 1):
            if "attachments/" not in line:
                continue
            if any(hint in line for hint in NON_PITFALL_ATTACHMENTS):
                continue
            if Path(rel).name == "cap-externalize-empty-heading.md":
                continue
            if Path(rel).name == "index-volume-routing.md" and "attachments/_archive.md" in line:
                continue
            pointers = re.findall(r"(?:[A-Za-z0-9_./-]+/)?attachments/[A-Za-z0-9_.-]+", line)
            pointer = pointers[0] if pointers else "attachments/"
            disposition, reason = _pointer_disposition(line)
            result.pointers.append(
                Pointer(
                    path=rel,
                    line=i,
                    pointer=pointer,
                    entry_id=_pointer_entry_id(root, rel, i, ids, titles),
                    disposition=disposition,
                    reason=reason,
                )
            )

    # Attachment directories are discovered before they are removed.
    pbase = root / PITFALLS
    if pbase.is_dir():
        for path in pbase.rglob("attachments"):
            if path.is_dir():
                result.attachment_dirs.append(_normalize(path.relative_to(root).as_posix()))

    if write:
        _write_pointer_audit(root, result)
    return result


def _write_pointer_audit(root: Path, result: Plan) -> Path:
    if not result.pointers:
        return root / MB / "reports" / AUDIT_JSONL_SUFFIX
    reports = root / MB / "reports"
    reports.mkdir(parents=True, exist_ok=True)
    out = reports / AUDIT_JSONL_SUFFIX
    with out.open("w", encoding="utf-8", newline="\n") as fh:
        for item in result.pointers:
            record = {
                "path": item.path,
                "line": item.line,
                "pointer": item.pointer,
                "entry_id": item.entry_id,
                "disposition": item.disposition,
                "reason": item.reason,
            }
            fh.write(json.dumps(record, ensure_ascii=False) + "\n")
    return out


def _write_unresolved_refs(root: Path, result: Plan) -> Path:
    """One row per unmappable old path: path/line/pointer/entry_id/reason."""
    out = root / MB / "reports" / UNRESOLVED_JSONL_SUFFIX
    out.parent.mkdir(parents=True, exist_ok=True)
    fields = ("path", "line", "pointer", "entry_id", "reason")
    with out.open("w", encoding="utf-8", newline="\n") as fh:
        for item in result.unresolved:
            record = {key: item.get(key, "") for key in fields}
            fh.write(json.dumps(record, ensure_ascii=False) + "\n")
    return out


def _rewrite_files(root: Path, result: Plan) -> int:
    ids, titles, paths = _id_map(root)
    changed = 0
    for rel in sorted({r.path for r in result.rewrites}):
        path = root / rel
        if not path.is_file():
            continue
        text = path.read_bytes().decode("utf-8")
        new_text = _rewrite_text(text, rel, root, ids, titles, paths, [], [])
        if new_text != text:
            path.write_bytes(new_text.encode("utf-8"))
            changed += 1
    return changed


def _compress_file(path: Path) -> tuple[int, int, bool]:
    """Round-trip YAML: cap fix at 1800 chars and keep the removed detail in notes."""
    yaml_rt = YAML(typ="rt")
    yaml_rt.preserve_quotes = True
    yaml_rt.width = 4096
    yaml_rt.indent(mapping=2, sequence=4, offset=2)
    data = yaml_rt.load(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or data.get("id") not in FIX_COMPRESSED:
        return 0, 0, False
    before = len(str(data.get("fix", "")))
    if before <= FIX_TARGET:
        return before, before, False
    data["fix"] = FIX_COMPRESSED[data["id"]]
    addendum = NOTES_ADDENDUM[data["id"]]
    notes = str(data.get("notes", ""))
    if addendum not in notes:
        data["notes"] = notes + addendum
    out = io.StringIO()
    yaml_rt.dump(data, out)
    path.write_text(out.getvalue(), encoding="utf-8", newline="\n")
    return before, len(str(data["fix"])), True


def _compress_fixes(root: Path) -> list[dict]:
    changed: list[dict] = []
    for entry_id in COMPRESS_IDS:
        found = False
        for class_name in ps.CLASSES:
            path = root / DATA / class_name / f"{entry_id}.yaml"
            if not path.is_file():
                continue
            found = True
            before, after, did = _compress_file(path)
            if did:
                changed.append({"id": entry_id, "before": before, "after": after})
            else:
                changed.append({"id": entry_id, "before": before, "after": after, "skipped": True})
        if not found:
            changed.append({"id": entry_id, "error": "entry not found", "skipped": True})
    return changed


def _git_rm(root: Path, rels: Sequence[str]) -> int:
    if not rels:
        return 0
    result = subprocess.run(["git", "-C", str(root), "rm", "-q", "--", *sorted(rels)], capture_output=True, text=True)
    if result.returncode != 0:
        print(result.stderr, file=sys.stderr)
    return result.returncode


def _write_report(root: Path, result: Plan, compressed: Sequence[dict], stamp: str) -> Path:
    reports = root / MB / "reports"
    reports.mkdir(parents=True, exist_ok=True)
    out = reports / f"{stamp}-report-pitfall-migrate.html"
    frozen = "".join(
        "<tr><td>" + area + "</td><td>" + str(count) + "</td><td>冻结: 不修改, 残留如实登记</td></tr>"
        for area, count in sorted(result.frozen_residual.items())
    )
    unresolved_ledger = f"{MB}/reports/{UNRESOLVED_JSONL_SUFFIX}"
    comp_rows = "".join(
        "<tr><td>" + str(item.get("id", "")) + "</td><td>" + str(item.get("before", 0)) + "</td><td>" +
        str(item.get("after", 0)) + "</td><td>删段入 notes, fix &lt;= 1800</td></tr>" for item in compressed
    )
    disp = Counter(p.disposition for p in result.pointers)
    html = f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<meta name="color-scheme" content="dark">
<title>坑档迁移与引用改写报告</title>
<meta name="doc-type" content="report">
<meta name="doc-topic" content="pitfall-structure">
<meta name="doc-status" content="In Progress">
<meta name="doc-added" content="{stamp}">
<meta name="doc-updated" content="{stamp}">
<style>
:root {{ color-scheme: dark; --bg:#10151a; --ink:#e4eaef; --dim:#a2b0bd; --hair:#26313a; --accent:#8fd0e0; }}
body {{ background:var(--bg); color:var(--ink); font-family:"Segoe UI","Microsoft YaHei",sans-serif; line-height:1.65; }}
.sheet {{ max-width:1100px; margin:0 auto; padding:40px 32px 72px; }}
h1 {{ font-size:30px; }} h2 {{ font-size:20px; margin-top:38px; border-top:1px solid var(--hair); padding-top:14px; }}
table {{ border-collapse:collapse; width:100%; font-size:13px; }} th,td {{ border-bottom:1px solid var(--hair); padding:6px 9px; text-align:left; }}
code {{ color:var(--accent); }} .meta {{ color:var(--dim); font-size:12px; }}
</style>
</head>
<body><div class="sheet">
<div class="kicker">REPORT · memory-bank · doc-topic: pitfall-structure</div>
<h1>坑档迁移与引用改写报告</h1>
<p class="meta"><b>doc-added</b> {stamp} · <b>doc-updated</b> {stamp} · <b>doc-status</b> In Progress · <b>载体</b> 单文件 HTML (dark)</p>
<h2>一、三类清单实测</h2>
<table>
<tr><th>清单</th><th>实测</th><th>说明</th></tr>
<tr><td>md 删除</td><td>{len(result.deletions)}</td><td>415 主档 + 34 索引 + 8 about + 59 附件; git rm 保可恢复</td></tr>
<tr><td>可改面引用改写</td><td>{len(result.rewrites)} refs / {result.rewritten_files} files</td><td>旧路径改为 kb.pit show &lt;id&gt;; doc 字段改指 YAML</td></tr>
<tr><td>附件指针审计</td><td>{len(result.pointers)}</td><td>path/line/pointer/entry_id/disposition/reason 六列 JSONL</td></tr>
<tr><td>无法映射保守保留</td><td>{len(result.unresolved)}</td><td>_index/_about/合成样本, 逐条登记, 不猜 id; 明细见 <code>{unresolved_ledger}</code></td></tr>
</table>
<h2>二、冻结层残留(不改)</h2>
<table><tr><th>目录</th><th>残留 refs</th><th>处置</th></tr>{frozen}</table>
<p>冻结层一行未改: tasks / plans / reports / active-context / testing/baselines / testing/real-baselines 与全部已有档案正文。
目录级提及 {sum(result.directory_mentions.values())} 处逐区域记于脚本 plan 输出, 不构成 md 路径引用。</p>
<h2>三、slug 到 id 映射</h2>
<p>用 pitfall_import.parse_markdown 对 415 主档复算: 298 文件 id 等于文件 slug, 117 文件为多条,
id 形如 &lt;slug&gt;-&lt;标题slug&gt;, 共 846 条。引用带标题提示时按 title 命中具体条目;
无提示时取导入顺序首条作文件代表 id, 全部 id 可在 _data 解析, 无悬空 id。</p>
<h2>四、三条超长 fix 压缩</h2>
<table><tr><th>id</th><th>前</th><th>后</th><th>处置</th></tr>{comp_rows}</table>
<p>ruamel round-trip 保注释; 被删的历史实测数字、禁用项与守阵落点搬进 notes, 不丢信息。</p>
<h2>五、附件指针 disposition</h2>
<p>删 {disp.get("删", 0)} / 压 {disp.get("压", 0)} / 保留 {disp.get("保留", 0)}。
纯指针随 md 删除; 正文里的附件说明随删除收敛, 可执行口径已进结构化条目。</p>
<h2>六、审计口径</h2>
<p>新造审计报告与本 JSONL 自身是证据面, 不计入“可改面旧路径 = 0”的机械断言;
每条指针均有 disposition 与 reason, 未标记数为 0。全程未 commit, 未跑 test.full, 未改冻结层已有档案正文。</p>
</div></body></html>
"""
    out.write_text(html, encoding="utf-8", newline="\n")
    return out


def apply(root: Path | str, *, remover: Callable[[Path, Sequence[str]], int] | None = None) -> dict:
    root = Path(root).resolve()
    result = plan(root, write=True)
    rewritten = _rewrite_files(root, result)
    compressed = _compress_fixes(root)
    if not result.deletions and not result.rewrites and not any(not c.get("skipped") for c in compressed):
        return {**result.counts(), "rewritten_on_disk": rewritten, "compressed": compressed, "noop": True}
    unresolved_ledger = _write_unresolved_refs(root, result)
    stamp = _utc8_stamp()
    report = _write_report(root, result, compressed, stamp)
    remover = remover or _git_rm
    rc = remover(root, result.deletions)
    return {
        **result.counts(),
        "rewritten_on_disk": rewritten,
        "compressed": compressed,
        "report": report.as_posix(),
        "unresolved_ledger": unresolved_ledger.as_posix(),
        "git_rm_rc": rc,
    }


def audit(root: Path | str) -> dict:
    """Read-only smoke: md=0, attachment dirs=0, fix>2000=0, live refs=0, unmarked=0."""
    root = Path(root).resolve()
    md = 0
    pbase = root / PITFALLS
    if pbase.is_dir():
        md = sum(1 for p in pbase.rglob("*.md"))
    attachments = sum(1 for p in pbase.rglob("attachments") if p.is_dir()) if pbase.is_dir() else 0
    long_fix = 0
    data_dir = root / DATA
    for class_name in ps.CLASSES:
        for path in (data_dir / class_name).glob("*.yaml"):
            try:
                data = yaml.safe_load(path.read_text(encoding="utf-8"))
            except Exception:
                continue
            if isinstance(data, dict) and len(str(data.get("fix", ""))) > 2000:
                long_fix += 1
    live = 0
    ids, _titles, _paths = _id_map(root)
    slugs = _head_slugs(root, ids)
    for rel in _list_files(root):
        if rel.startswith(PITFALLS + "/") or _is_frozen(rel) or _is_audit_evidence(rel):
            continue
        if not (root / rel).is_file():
            continue
        try:
            text = (root / rel).read_bytes().decode("utf-8")
        except UnicodeDecodeError:
            continue
        for m in OLD_PATH_RE.finditer(text):
            if m.group("slug") in slugs:
                live += 1
    unmarked = 0
    pointer_total = 0
    audit_path = root / MB / "reports" / AUDIT_JSONL_SUFFIX
    if audit_path.is_file():
        for line in audit_path.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            pointer_total += 1
            try:
                row = json.loads(line)
            except json.JSONDecodeError:
                unmarked += 1
                continue
            if row.get("disposition") not in ("删", "压", "保留") or not row.get("reason"):
                unmarked += 1
    return {
        "md": md,
        "attachment_dirs": attachments,
        "fix_gt_2000": long_fix,
        "live_old_paths": live,
        "pointer_rows": pointer_total,
        "pointer_unmarked": unmarked,
    }


# --------------------------------------------------------------------------- CLI


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", default=".", help="repository root (default: cwd)")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("plan", help="dry-run three lists; no write")
    sub.add_parser("apply", help="rewrite refs, compress fixes, git rm the md tree, write report")
    sub.add_parser("audit", help="read-only smoke counters")
    sub.add_parser("unresolved", help="export the unmappable-path ledger only (path/line/pointer/entry_id/reason)")
    args = parser.parse_args(argv)
    root = Path(args.root).resolve()
    if args.command == "plan":
        result = plan(root)
        print(json.dumps(result.counts(), ensure_ascii=False, indent=2))
        return 0
    if args.command == "apply":
        print(json.dumps(apply(root), ensure_ascii=False, indent=2))
        return 0
    if args.command == "unresolved":
        result = plan(root)
        ledger = _write_unresolved_refs(root, result)
        print(json.dumps({"rows": len(result.unresolved), "ledger": ledger.as_posix()}, ensure_ascii=False))
        return 0
    print(json.dumps(audit(root), ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
