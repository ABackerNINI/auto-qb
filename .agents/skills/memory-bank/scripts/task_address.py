#!/usr/bin/env python3
"""Unified task address resolver (plan 26-12-07-0456, I5 / P2).

One read-only resolver shared by `kb.step` / `kb.state` / `kb.wrap`: an agent may
address a task by its key, a task YAML path, an issue slug/path, a plan topic/path
or the legacy `task.topic` alias. Exact key/path/issue/plan bindings win; the
topic alias is accepted only on a unique hit. Ambiguity is a rc=1 diagnostic that
lists every candidate (key / bound issues / status / next open step) and performs
ZERO writes -- the resolver never writes anything itself.

Import graph: this module imports only `task_yaml` and `_common`. It deliberately
does NOT import `task_state` (which imports `flip_status`) or `flip_status`, so no
cycle can form. `task_state` / `wrap_session` import this module.

`task_yaml.find_for_topic` is left untouched: it remains a topic-only, single-path
helper. All multi-form resolution lives here.
"""

from __future__ import annotations

import sys
from dataclasses import dataclass
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import task_yaml  # noqa: E402  (machine-zone schema, lenient scan + strict read)
from _common import (  # noqa: E402
    ISSUE_FILE_RE, SLUG_RE, html_meta, resolve_doc_path, split_refs,
)

KINDS = ("key", "issue", "plan")
TIER_ORDER = ("key", "issue", "plan", "topic")


@dataclass(frozen=True)
class Candidate:
    """One task that matched an address; enough to print the ambiguity menu."""

    path: Path
    key: str
    topic: str
    issues: tuple[str, ...]
    status: str
    remaining: tuple[str, ...]
    source: str


@dataclass(frozen=True)
class Resolution:
    """Resolver result. `state`: ok / none / ambiguous / error."""

    path: Path | None = None
    data: dict | None = None
    error: str = ""
    candidates: tuple[Candidate, ...] = ()
    source: str = ""
    state: str = "none"


def _looks_like_path(address: str) -> bool:
    return "/" in address or "\\" in address or address.endswith((".yaml", ".html"))


def _issue_slug(ref: str) -> str:
    match = ISSUE_FILE_RE.match(Path(ref).name)
    return match.group("slug") if match else ""


def _candidate(path: Path, data: dict, source: str) -> Candidate:
    issues = tuple(_issue_slug(ref) or ref for ref in data.get("issues", []))
    remaining = tuple(step.get("id", "") for step in data.get("steps", []) if step.get("state") == "open")
    return Candidate(
        path=path,
        key=data.get("key", ""),
        topic=data.get("topic", ""),
        issues=issues,
        status=data.get("status", ""),
        remaining=tuple(step for step in remaining if step),
        source=source,
    )


def format_candidates(address: str, candidates: tuple[Candidate, ...]) -> str:
    """Plan §07 ambiguity menu: key / bound issues / status / next open step, zero writes."""
    lines = [f'"{address}" 命中多份 task, 请用 key 或路径指定 (零写入):']
    for candidate in candidates:
        issues = ",".join(candidate.issues) or "-"
        nxt = candidate.remaining[0] if candidate.remaining else "(无 open 步骤)"
        lines.append(
            f"  key={candidate.key}  issues={issues}  status={candidate.status}  "
            f"next: {nxt}  [{candidate.path.name}]"
        )
    return "\n".join(lines)


def _scan_tasks(mb: Path) -> list[tuple[Path, dict]]:
    """Lenient scan so a duplicate/tampered file still contributes its stored key."""
    tasks = mb / "tasks"
    if not tasks.is_dir():
        return []
    return [
        (path, task_yaml.read_lenient(path)) for path in sorted(tasks.glob("*.yaml")) if not path.name.startswith("_")
    ]


def _docs(mb: Path, subdir: str) -> list[Path]:
    directory = mb / subdir
    if not directory.is_dir():
        return []
    return [path for path in sorted(directory.glob("*.html")) if not path.name.startswith("_")]


def _refs_to_tasks(root: Path, mb: Path, refs, source: str) -> list[tuple[Path, dict, str]]:
    """Issue/plan doc-refs -> task YAMLs. Only in-scope direct tasks/*.yaml qualify."""
    hits: list[tuple[Path, dict, str]] = []
    for ref in refs:
        path = resolve_doc_path(ref, root, mb)
        if path.suffix != ".yaml" or not path.is_file():
            continue
        try:
            rel = path.resolve().relative_to((mb / "tasks").resolve()).as_posix()
        except ValueError:
            continue
        if "/" in rel or rel.startswith("_"):
            continue
        if not any(hit[0].resolve() == path.resolve() for hit in hits):
            hits.append((path, task_yaml.read_lenient(path), source))
    return hits


def _plan_doc_to_tasks(root: Path, mb: Path, plan: Path, source: str) -> list[tuple[Path, dict, str]]:
    """A plan/report document -> the unique task whose `plan` field points at it."""
    return [
        (path, data, source) for path, data in _scan_tasks(mb)
        if data.get("plan") and resolve_doc_path(data["plan"], root, mb).resolve() == plan.resolve()
    ]


def _in_roots(path: Path, root: Path, mb: Path) -> bool:
    """路径是否落在允许根内 (仓库根或 memory-bank; 两者可各自独立指定)。"""
    for base in (root, mb):
        try:
            path.resolve().relative_to(base.resolve())
            return True
        except ValueError:
            continue
    return False


def _path_tier(root: Path, mb: Path, address: str) -> tuple[list[tuple[Path, dict, str]], str]:
    path = resolve_doc_path(address, root, mb)
    if not path.is_file():
        # 允许根内的缺失路径 = 普通未命中 (state=none), 让 resolve_first 能继续试 --archive
        # 等兜底地址; 越界路径仍判 error, 不因兜底放宽安全边界。
        if _in_roots(path, root, mb):
            return [], ""
        return [], f"寻址路径越界: {address!r} 不在允许的仓库根/memory-bank 内 (零写入)"
    try:
        rel = path.resolve().relative_to(mb.resolve()).as_posix()
    except ValueError:
        return [], f"寻址路径越界: {address!r} 不在 memory-bank 内 (零写入)"
    parts = rel.split("/")
    if len(parts) == 2 and parts[0] == "tasks" and parts[1].endswith(".yaml") and not parts[1].startswith("_"):
        return [(path, task_yaml.read_lenient(path), "path")], ""
    if len(parts) == 2 and parts[0] == "issues" and parts[1].endswith(".html"):
        refs = split_refs(html_meta(path.read_text(encoding="utf-8"), "doc-refs") or "")
        return _refs_to_tasks(root, mb, refs, "issue"), ""
    if len(parts) == 2 and parts[0] in ("plans", "reports") and parts[1].endswith(".html"):
        return _plan_doc_to_tasks(root, mb, path, "plan"), ""
    return [], f"寻址路径 {address!r} 不是 tasks/*.yaml | issues/*.html | plans|reports/*.html 直属制品 (零写入)"


def _tier(root: Path, mb: Path, address: str, tier: str) -> tuple[list[tuple[Path, dict, str]], str]:
    """All hits from one precedence tier. `[]` means 'no hit', not 'error'."""
    if tier == "path":
        return _path_tier(root, mb, address)
    if tier == "key":
        return [(p, d, "key") for p, d in _scan_tasks(mb) if d.get("key") == address], ""
    if tier == "topic":
        return [(p, d, "topic") for p, d in _scan_tasks(mb) if d.get("topic") == address], ""
    if tier == "issue":
        if _looks_like_path(address) or not SLUG_RE.match(address):
            return [], ""
        paths = [
            path for path in _docs(mb, "issues")
            if (match := ISSUE_FILE_RE.match(path.name)) and match.group("slug") == address
        ]
        if len(paths) > 1:
            return [], f"issue slug {address!r} 命中多份: {', '.join(p.name for p in paths)} —— 用路径指定 (零写入)"
        if not paths:
            return [], ""
        refs = split_refs(html_meta(paths[0].read_text(encoding="utf-8"), "doc-refs") or "")
        return _refs_to_tasks(root, mb, refs, "issue"), ""
    if tier == "plan":
        if _looks_like_path(address) or not SLUG_RE.match(address):
            return [], ""
        hits: list[tuple[Path, dict, str]] = []
        for subdir in ("plans", "reports"):
            for path in _docs(mb, subdir):
                if html_meta(path.read_text(encoding="utf-8"), "doc-topic") == address:
                    hits.extend(_plan_doc_to_tasks(root, mb, path, "plan"))
        return hits, ""
    return [], f"未知寻址类型 {tier!r}"


def resolve_address(root: Path, mb: Path, address: str, *, kind: str = "") -> Resolution:
    """Resolve one address to one task.

    `kind` restricts the non-path tiers to `key` / `issue` / `plan` for
    explicit CLI flags; a path always goes through the path tier first. Precedence
    (auto): path > exact key > issue slug/refs > plan topic/refs > topic alias.
    A live (non-Dropped) hit outranks a Dropped hit from an earlier tier, so an
    issue adopted by a plan stays addressable by its original slug after its
    placeholder task has retired.
    """
    addr = str(address or "").strip()
    if not addr:
        return Resolution(error="寻址不能为空 —— 给 task key/path、issue slug/path、plan topic/path 或旧 topic", state="error")
    if kind and kind not in KINDS:
        return Resolution(error=f"未知寻址类型 {kind!r} (只认 {' / '.join(KINDS)})", state="error")

    orders = (["path"] if _looks_like_path(addr) else []) + ([kind] if kind else list(TIER_ORDER))
    groups: list[tuple[str, list[tuple[Path, dict, str]]]] = []
    for tier in orders:
        hits, err = _tier(root, mb, addr, tier)
        if err:
            return Resolution(error=err, state="error")
        groups.append((tier, hits))

    chosen: tuple[str, list[tuple[Path, dict, str]]] | None = None
    for prefer_live in (True, False):
        for tier, hits in groups:
            subset = [hit for hit in hits if hit[1].get("status") != "Dropped"] if prefer_live else list(hits)
            if subset:
                chosen = (tier, subset)
                break
        if chosen:
            break
    if chosen is None:
        return Resolution(
            error=f"找不到寻址 {addr!r} 对应的 task —— 先 `commands run kb.new -- plan|issue|task ...` 建件, 或给出 key/路径",
            state="none",
        )

    tier, hits = chosen
    unique: dict[Path, tuple[Path, dict, str]] = {}
    for path, data, source in hits:
        unique.setdefault(path.resolve(), (path, data, source))
    merged = list(unique.values())
    if len(merged) > 1:
        candidates = tuple(_candidate(path, data, tier) for path, data, _ in merged)
        return Resolution(
            error=format_candidates(addr, candidates), candidates=candidates, source=tier, state="ambiguous"
        )

    path, _, _ = merged[0]
    try:
        data = task_yaml.read(path)  # strict read here: hand-edited files never reach a writer
    except ValueError as exc:
        return Resolution(error=f"task YAML 校验失败(手改/篡改拒绝写入): {exc}", state="error")
    return Resolution(path=path, data=data, candidates=(_candidate(path, data, tier), ), source=tier, state="ok")


def resolve_first(root: Path, mb: Path, addresses, *, kind: str = "") -> Resolution:
    """Try addresses in order (e.g. --topic then --archive); ambiguity is fatal."""
    misses: list[str] = []
    for address in addresses:
        result = resolve_address(root, mb, address, kind=kind)
        if result.state == "none":
            misses.append(result.error)
            continue
        return result
    return Resolution(error=" ; ".join(misses) or "找不到寻址 (零写入)", state="none")


if __name__ == "__main__":
    raise SystemExit("task_address is a library; use commands run kb.step / kb.state / kb.wrap")
