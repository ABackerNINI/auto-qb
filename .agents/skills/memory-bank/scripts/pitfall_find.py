"""kb.find command surface: one query, one answer (plan 26-12-04-0912 section 3.3 / section 04 find row).

Wraps the U4 index API (`pitfall_index`) and the authoritative YAML tree; it never writes an
entry and never runs git. Class is mandatory: a class-scoped query that finds nothing is
retried over the whole library and the fallback is printed, so a wrong class never looks like
an empty library. A single hit prints the full entry; multiple hits print the id/class/title/
recurrence/guard list only, so the agent does not pay for N bodies it cannot use.

An empty final result appends one JSONL line (query / class / UTC+8 time) to `_misses.jsonl`:
that log is the only driver for vocabulary completeness. The db is a gitignored derivative
built by U4; this module only opens/reuses it through `ensure_index`.

Public API (used by tests and by other in-process callers):
    CLASS_SCOPES
    class_overview(stats: dict) -> str
    resolve_misses_path(root, misses_path=None) -> Path
    execute_find(root, query, *, class_name, tags=(), guard_none=False, recur_min=0,
                 conn=None, misses_path=None) -> FindResult
    FindResult.render() -> str
    log_miss(path, query, class_name, *, time_text=None) -> dict
    main(argv=None) -> int

Miss-log location (plan 26-12-19-0719 D9): `resolve_misses_path` is the single resolution point
(explicit `misses_path` argument, then `AQ_PITFALL_MISSES`, then `data_dir_of(root)/MISSES_NAME`).
Blank override sources are ignored, so the default CLI behaviour is unchanged.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Sequence

_SCRIPT_DIR = Path(__file__).resolve().parent
if str(_SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPT_DIR))

import _common  # noqa: E402
import pitfall_index as pi  # noqa: E402
import pitfall_store as ps  # noqa: E402

TZ_OFFSET = timedelta(hours=8)
MISSES_NAME = "_misses.jsonl"
# Env override for the miss-log location; empty/unset keeps the default in-tree path.
# Same prefix as the index db override (`pitfall_index.DB_ENV_VAR`).
MISSES_ENV_VAR = "AQ_PITFALL_MISSES"

# One-line scope per class, mirroring pitfalls/_about.md "七个类 (按动作选)". It is kept here
# because `kb.find --classes` is meant to replace the _about.md hop; the class enum itself is
# still the single point in pitfall_store.CLASSES.
CLASS_SCOPES: dict[str, str] = {
    "backend": "改 qB 交互 / 数据层 / 主循环 / 规则 / 平台相关代码",
    "docs": "文档与代码不一致 / 看到未完成标记",
    "git": "要跑 git 命令 / 落后主线 / 提交推送 / 改名后查引用",
    "kb": "改知识库 / 立档 / 会话协议 / 请求边界",
    "ops": "碰生产文件 / 运行时数据 / 环境与磁盘",
    "testing": "写测试 / 跑全量 / 冒烟 / 仿真 / 断言与红验",
    "web-ui": "改前端模板 / CSS / 列设置 / 视图回传 / 刷新节奏",
}


def class_overview(stats: dict) -> str:
    """Render the 7 classes with counts and a one-line scope; total is derived from stats."""
    classes = stats["classes"]
    lines = [f"kb.find: 7 类，条目合计 {stats['total']}:"]
    for name in ps.CLASSES:
        lines.append(f"  {name:<8} {classes.get(name, 0):>4}  {CLASS_SCOPES.get(name, '')}")
    return "\n".join(lines)


def miss_time(*, now: datetime | None = None) -> str:
    """UTC+8 wall clock in ISO form, independent of the machine timezone."""
    moment = now or datetime.now(timezone(TZ_OFFSET))
    return moment.astimezone(timezone(TZ_OFFSET)).isoformat(timespec="seconds")


def resolve_misses_path(root: Path, misses_path: Path | str | None = None) -> Path:
    """Single resolution point for the miss log: explicit argument, then env, then the default.

    Precedence: `misses_path` argument > `AQ_PITFALL_MISSES` (when non-blank) >
    `data_dir_of(root)/MISSES_NAME`. Blank strings count as unset. Base for both override
    sources is `pitfall_index.resolve_override`: `~` expanded, absolute as-is, relative
    against `root` (not the process CWD).
    """
    if misses_path is not None and str(misses_path).strip():
        return pi.resolve_override(root, str(misses_path))
    env = os.environ.get(MISSES_ENV_VAR, "")
    if env.strip():
        return pi.resolve_override(root, env)
    return pi.data_dir_of(root) / MISSES_NAME


def log_miss(path: Path, query: str, class_name: str | None, *, time_text: str | None = None) -> dict:
    """Append exactly one miss line; never overwrite earlier records. Returns the record."""
    record = {"query": query, "class": class_name or "", "time": time_text or miss_time()}
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(record, ensure_ascii=False) + "\n")
    return record


@dataclass(frozen=True)
class FindResult:
    """One retrieval outcome, ready to render. `single_text` is the authoritative raw YAML."""

    hits: list = field(default_factory=list)
    fallback: bool = False
    query: str = ""
    class_name: str | None = None
    miss_logged: bool = False
    single_text: str = ""
    # Only set when the miss log was relocated (D9 override in effect), so the rendered line
    # shows where the record really went; the default `data_dir/_misses.jsonl` stays implicit.
    miss_path: Path | None = None

    def render(self) -> str:
        """One hit -> full text; many hits -> list only; zero -> explicit miss message."""
        lines: list[str] = []
        if self.fallback:
            lines.append(f"提示: 类 {self.class_name} 命中 0，已自动回退全库检索")
        if not self.hits:
            note = "已记入 _misses.jsonl" if self.miss_logged else "未记入 _misses.jsonl"
            if self.miss_path is not None:
                note = f"已记入 {self.miss_path} (外置生效)"
            lines.append(f"kb.find: 0 命中 — 词 {self.query!r} / 类 {self.class_name} {note}")
            return "\n".join(lines)
        if len(self.hits) == 1:
            hit = self.hits[0]
            lines.append(f"kb.find: 1 命中 — {hit.id} [{hit.class_name}] {hit.title}")
            lines.append(self.single_text.rstrip("\n"))
            return "\n".join(lines)
        lines.append(f"kb.find: {len(self.hits)} 命中（仅列表，不返回正文）:")
        for hit in self.hits:
            guard = "有" if hit.has_guard else "无"
            lines.append(f"  {hit.id}  {hit.class_name}  {hit.title}  复发={hit.recurrence}  守阵={guard}")
        return "\n".join(lines)


def execute_find(
    root: Path,
    query: str,
    *,
    class_name: str,
    tags: Sequence[str] = (),
    guard_none: bool = False,
    recur_min: int = 0,
    conn=None,
    misses_path: Path | str | None = None,
) -> FindResult:
    """Search with class fallback; log a miss when the whole library is empty too."""
    root = Path(root).resolve()
    own_conn = conn is None
    if own_conn:
        conn = pi.ensure_index(root)
    try:
        hits = pi.search(conn, query, class_name=class_name, tags=tags, guard_none=guard_none, recur_min=recur_min)
        fallback = False
        if not hits:
            fallback = True
            hits = pi.search(conn, query, tags=tags, guard_none=guard_none, recur_min=recur_min)
        single_text = ""
        if len(hits) == 1:
            hit = hits[0]
            entry = pi.data_dir_of(root) / hit.class_name / f"{hit.id}.yaml"
            if entry.is_file():
                single_text = entry.read_text(encoding="utf-8")
        miss_logged = False
        miss_path: Path | None = None
        if not hits:
            target = resolve_misses_path(root, misses_path)
            log_miss(target, query, class_name)
            miss_logged = True
            if target != pi.data_dir_of(root) / MISSES_NAME:
                miss_path = target
        return FindResult(
            hits=hits,
            fallback=fallback,
            query=query,
            class_name=class_name,
            miss_logged=miss_logged,
            miss_path=miss_path,
            single_text=single_text,
        )
    finally:
        if own_conn:
            conn.close()


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="kb.find", description="Single-hop pitfall retrieval")
    parser.add_argument("--safety", action="store_true", help="answer the gate smoke probe without touching files")
    parser.add_argument("--root", help="repository root (default: find .git upwards)")
    parser.add_argument("--classes", action="store_true", help="print 7 classes with counts and scopes")
    parser.add_argument("class_name", nargs="?", help="one of the 7 classes (mandatory for a query)")
    parser.add_argument("query", nargs="?", help="the phenomenon sentence to look up")
    parser.add_argument("--tag", action="append", default=[], help="only hits carrying this tag (repeatable)")
    parser.add_argument("--guard", choices=("none", ), help="only hits without a guard")
    parser.add_argument("--recur-min", type=int, default=0, help="minimum recurrence count (default 0)")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    # Gate smoke probe: answer from a constant before any filesystem access (same
    # contract as pitfall_index.py). A no-arg call never builds an index either.
    if args.safety:
        print(f"{Path(__file__).name}: read-only-default")
        return 0
    # Validate before opening the index: a bad invocation must not build a db as a side effect.
    if args.classes:
        if args.class_name or args.query or args.tag or args.guard or args.recur_min:
            print("kb.find: --classes takes no query or filter", file=sys.stderr)
            return 1
    else:
        if not args.class_name or not args.query:
            print("kb.find: usage: kb.find <class> \"<phenomenon>\" (or --classes)", file=sys.stderr)
            return 1
        if args.class_name not in ps.CLASSES:
            print("kb.find: class must be one of " + " / ".join(ps.CLASSES) + f": {args.class_name}", file=sys.stderr)
            return 1
        if args.recur_min < 0:
            print("kb.find: --recur-min must be >= 0", file=sys.stderr)
            return 1
    root = Path(args.root).resolve() if args.root else _common.find_root()
    # Placement overrides are user input: a drive-relative value raises ValueError inside
    # resolve_override, so report it like the other validation branches (one line, rc=1) instead
    # of letting it escape as a traceback. --classes only reads the index, so it validates only
    # the db override; the miss-log override is checked on the query path before any write.
    try:
        pi.resolve_db_path(root)
        if not args.classes:
            resolve_misses_path(root)
    except ValueError as exc:
        print(f"kb.find: {exc}", file=sys.stderr)
        return 1
    conn = pi.ensure_index(root)
    try:
        if args.classes:
            stats = pi.build_stats(conn)
            print(class_overview(stats))
            if Path(stats["db_path"]).resolve() != (pi.data_dir_of(root) / pi.INDEX_NAME).resolve():
                print(f"索引: {stats['db_path']} (外置生效)")
            return 0
        result = execute_find(
            root,
            args.query,
            class_name=args.class_name,
            tags=args.tag,
            guard_none=args.guard == "none",
            recur_min=args.recur_min,
            conn=conn,
        )
        print(result.render())
        return 0
    finally:
        conn.close()


if __name__ == "__main__":
    sys.exit(main())
