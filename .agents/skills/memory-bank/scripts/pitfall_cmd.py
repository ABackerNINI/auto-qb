"""kb.pit command surface: recur / tag-add / tag-rm / show / check (plan 26-12-04-0912 section 3.2).

Thin wrappers around the pure validation kernel (`pitfall_store`) plus git index reads.
The `check --staged` data source is the staged snapshot only (index blobs via `git show
:<path>` and `git grep --cached`), never the working tree and never `_index.db` (D24).
Date for `recur` uses the kb.time convention: naive UTC+8 wall clock, never context date.
All code and comments here are ASCII except ordinary Chinese prose; no graphic symbols.
"""
from __future__ import annotations

import argparse
import re
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import yaml

_SCRIPT_DIR = Path(__file__).resolve().parent
if str(_SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPT_DIR))

import _common
import pitfall_store as ps

TZ_OFFSET = timedelta(hours=8)
REF_RE = re.compile(r"kb\.pit\s+show\s+([a-z0-9][a-z0-9-]*)")
REF_GREP_RE = r"kb\.pit[[:space:]]+show[[:space:]]+[a-z0-9][a-z0-9-]*"
# Two guard-test sources assert on synthetic `kb.pit show <id>` literals;
# neither carries real pointers. Other test sources stay in scope for (13).
REF_PATHS = (
    ".",
    ":(exclude)tests/kb/test_kb_pit_migrate.py",
    ":(exclude)tests/unit/test_kb_pit_migrate.py",  # 旧路径兼容历史
    ":(exclude)tests/unit/test_kb_pit_guard.py",
)
ENTRY_TAIL_RE = re.compile(r"([^/]+)/([^/]+)\.yaml$")


class _IndentedDumper(yaml.SafeDumper):
    """Keep the 2-space indented sequence style of the kb.new pitfall skeleton."""
    def increase_indent(self, flow: bool = False, indentless: bool = False):
        return super().increase_indent(flow, False)


def _dump(data: dict) -> str:
    return yaml.dump(data, Dumper=_IndentedDumper, allow_unicode=True, sort_keys=False, default_flow_style=False)


def utc8_today() -> str:
    """Date from the kb.time convention: naive UTC+8 wall clock (YYYY-MM-DD)."""
    return datetime.now(timezone(TZ_OFFSET)).replace(tzinfo=None).strftime("%Y-%m-%d")


def _fail(message: str) -> int:
    print(message, file=sys.stderr)
    return 1


def _resolve(args: argparse.Namespace) -> tuple[Path, Path]:
    root = Path(args.root).resolve() if args.root else _common.find_root()
    return root, _common.resolve_mb_dir(root, args.mb_dir)


def _data_dir(mb: Path) -> Path:
    return mb / "pitfalls" / "_data"


def _find_entry(data_dir: Path, entry_id: str) -> Path | None:
    if not ps.SLUG_RE.match(entry_id):
        return None
    for class_name in ps.CLASSES:
        candidate = data_dir / class_name / f"{entry_id}.yaml"
        if candidate.is_file():
            return candidate
    return None


def _parse(path: Path, text: str, *, stem: str = "", class_dir: str = "") -> tuple[ps.LoadedEntry | None, list[str]]:
    return ps.parse_entry_text(
        text,
        path=path.as_posix(),
        stem=stem or path.stem,
        class_dir=class_dir or path.parent.name,
    )


# --------------------------------------------------------------------------- recur


def cmd_recur(args: argparse.Namespace) -> int:
    root, mb = _resolve(args)
    data_dir = _data_dir(mb)
    path = _find_entry(data_dir, args.id)
    if path is None:
        return _fail(f"recur: entry not found or bad id: {args.id}")
    why = args.why.strip()
    if not why:
        return _fail("recur: --why must be a non-empty string")

    entry, problems = _parse(path, path.read_text(encoding="utf-8"))
    if entry is None or problems:
        return _fail(f"recur: cannot parse {path.as_posix()}: {'; '.join(problems)}")
    log = entry.data.get("recurrence_log", [])
    if log is None:
        log = []
    if not isinstance(log, list):
        return _fail(f"recur: recurrence_log must be a list in {path.as_posix()}")
    date = utc8_today()
    log.append({"date": date, "why": why})
    entry.data["recurrence_log"] = log
    path.write_text(_dump(entry.data), encoding="utf-8")
    print(f"recur {args.id}: count={len(log)} date={date}")
    return 0


# --------------------------------------------------------------------------- tag vocabulary


def _write_tags(path: Path, vocab: dict[str, dict]) -> None:
    """Rewrite `_tags.yaml`, keeping the header comment block above the `tags:` line."""
    lines = path.read_text(encoding="utf-8").splitlines(keepends=True)
    marker = next((i for i, line in enumerate(lines) if re.match(r"^tags\s*:", line)), None)
    header = "".join(lines[:marker + 1]) if marker is not None else "tags:\n"
    dumped = _dump({"tags": list(vocab.values())})
    path.write_text(header + dumped.split("\n", 1)[1], encoding="utf-8")


def cmd_tag_add(args: argparse.Namespace) -> int:
    root, mb = _resolve(args)
    path = _data_dir(mb) / "_tags.yaml"
    if not path.is_file():
        return _fail(f"tag-add: missing vocabulary file: {path.as_posix()}")
    vocab, problems = ps.parse_tag_vocab(path.read_text(encoding="utf-8"))
    if problems:
        return _fail(f"tag-add: invalid vocabulary: {'; '.join(problems)}")
    name = args.tag.strip()
    if not ps.SLUG_RE.match(name):
        return _fail(f"tag-add: tag name must be a kebab slug: {args.tag!r}")
    if name in vocab:
        return _fail(f"tag-add: tag already exists: {name}")
    if args.axis not in ps.TAG_AXES:
        return _fail(f"tag-add: axis must be one of {' / '.join(ps.TAG_AXES)}: {args.axis!r}")
    desc = args.desc.strip()
    if not desc:
        return _fail("tag-add: --desc must be a non-empty string")
    vocab[name] = {"name": name, "axis": args.axis, "desc": desc}
    _write_tags(path, vocab)
    print(f"tag-add {name} [{args.axis}] ok")
    return 0


def cmd_tag_rm(args: argparse.Namespace) -> int:
    root, mb = _resolve(args)
    data_dir = _data_dir(mb)
    path = data_dir / "_tags.yaml"
    if not path.is_file():
        return _fail(f"tag-rm: missing vocabulary file: {path.as_posix()}")
    vocab, problems = ps.parse_tag_vocab(path.read_text(encoding="utf-8"))
    if problems:
        return _fail(f"tag-rm: invalid vocabulary: {'; '.join(problems)}")
    name = args.tag.strip()
    if name not in vocab:
        return _fail(f"tag-rm: tag not found: {name}")

    references: list[str] = []
    for class_name in ps.CLASSES:
        for entry_path in sorted((data_dir / class_name).glob("*.yaml")):
            entry, parse_problems = _parse(entry_path, entry_path.read_text(encoding="utf-8"))
            if entry is None or parse_problems:
                return _fail(f"tag-rm: cannot parse {entry_path.as_posix()}: {'; '.join(parse_problems)}")
            if name in (entry.data.get("tags") or ()):
                references.append(f"{class_name}/{entry_path.stem}")
    if references:
        print(f"tag-rm: tag {name} is still referenced by {len(references)} entry(ies):", file=sys.stderr)
        for ref in references:
            print(f"  {ref}", file=sys.stderr)
        return 1

    del vocab[name]
    _write_tags(path, vocab)
    print(f"tag-rm {name} ok")
    return 0


# --------------------------------------------------------------------------- show


def cmd_show(args: argparse.Namespace) -> int:
    root, mb = _resolve(args)
    path = _find_entry(_data_dir(mb), args.id)
    if path is None:
        return _fail(f"show: entry not found or bad id: {args.id}")
    print(path.read_text(encoding="utf-8"), end="")
    return 0


# --------------------------------------------------------------------------- check


def _git(root: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", "-C", str(root), *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )


def _staged_blob(root: Path, rel: str) -> str | None:
    result = _git(root, "show", ":" + rel)
    return result.stdout if result.returncode == 0 else None


def _entry_rel(mb_rel: str, rel: str) -> tuple[str, str] | None:
    prefix = f"{mb_rel}/pitfalls/_data/"
    if not rel.startswith(prefix):
        return None
    match = ENTRY_TAIL_RE.fullmatch(rel[len(prefix):])
    if match is None:
        return None
    class_name, stem = match.groups()
    return (class_name, stem) if class_name in ps.CLASSES else None


def _tree_rel(mb_rel: str, rel: str) -> tuple[str, str]:
    """Return (markdown path, attachment dir) for one repo-relative path; empty strings = none."""
    prefix = f"{mb_rel}/pitfalls/"
    if not rel.startswith(prefix):
        return "", ""
    parts = rel[len(prefix):].split("/")
    if "attachments" in parts:
        index = parts.index("attachments")
        return "", prefix + "/".join(parts[:index + 1])
    return (rel, "") if rel.endswith(".md") else ("", "")


def _references(root: Path, *, staged: bool) -> list[tuple[str, str]]:
    argv = ["git", "-C", str(root), "grep"]
    if staged:
        argv.append("--cached")
    argv += ["-n", "-E", REF_GREP_RE, "--", *REF_PATHS]
    result = subprocess.run(argv, capture_output=True, text=True, encoding="utf-8", errors="replace")
    refs: list[tuple[str, str]] = []
    for line in result.stdout.splitlines():
        parts = line.split(":", 2)
        if len(parts) < 3:
            continue
        source = f"{parts[0]}:{parts[1]}"
        for match in REF_RE.finditer(parts[2]):
            refs.append((source, match.group(1)))
    return refs


def _staged_changes(root: Path, mb_rel: str) -> tuple[set[str], bool]:
    # No --diff-filter=ACMR: D is deliberately included here so a delete-only batch can
    # still trigger L3 (13); the changed set below keeps only A/C/M/R, matching the gate.
    result = _git(root, "diff", "--cached", "--name-status", "-M")
    changed: set[str] = set()
    has_delete_or_rename = False
    for line in result.stdout.splitlines():
        parts = line.split("\t")
        if len(parts) < 2:
            continue
        status = parts[0].upper()
        path = parts[-1]
        if status[0] in ("D", "R"):
            has_delete_or_rename = True
        if status[0] in ("A", "C", "M", "R") and _entry_rel(mb_rel, path) is not None:
            changed.add(path)
    return changed, has_delete_or_rename


def _emit(report: ps.Report, extra_problems: list[str] | None = None) -> int:
    problems = list(extra_problems or ()) + report.problems
    print(f"kb.pit check: {'OK' if not problems else 'FAIL'}")
    print(f"校验次数: {report.stats.validated_count}")
    print(f"键读取次数: {report.stats.keys_read_count}")
    for problem in problems:
        print(problem, file=sys.stderr)
    return 0 if not problems else 1


def _check_staged(root: Path, mb_rel: str) -> int:
    listed = _git(root, "ls-files", "-z").stdout.split("\0")
    entry_paths: list[str] = []
    md_paths: list[str] = []
    attachments: set[str] = set()
    for rel in listed:
        if not rel:
            continue
        entry = _entry_rel(mb_rel, rel)
        if entry is not None:
            entry_paths.append(rel)
            continue
        md_path, attachment_dir = _tree_rel(mb_rel, rel)
        if md_path:
            md_paths.append(md_path)
        if attachment_dir:
            attachments.add(attachment_dir)
    attachment_paths = sorted(attachments)

    extra: list[str] = []
    all_entries: list[ps.LoadedEntry] = []
    for rel in entry_paths:
        text = _staged_blob(root, rel)
        if text is None:
            extra.append(f"{rel}: cannot read staged blob")
            continue
        class_name, stem = _entry_rel(mb_rel, rel)
        entry, problems = _parse(Path(rel), text, stem=stem, class_dir=class_name)
        if entry is None or problems:
            extra.extend(problems or [f"{rel}: cannot parse staged entry"])
            continue
        all_entries.append(entry)

    tag_rel = f"{mb_rel}/pitfalls/_data/_tags.yaml"
    tag_text = _staged_blob(root, tag_rel) or ""
    vocab, vocab_problems = ps.parse_tag_vocab(tag_text)
    extra.extend(vocab_problems)

    changed_paths, has_delete_or_rename = _staged_changes(root, mb_rel)
    changed = [entry for entry in all_entries if entry.path in changed_paths]
    # (11) and (12) are tree globs and always run; (13) only on a D or R batch.
    refs = _references(root, staged=True) if has_delete_or_rename else ()
    report = ps.check_all(
        changed,
        all_entries,
        vocab,
        md_paths=md_paths,
        attachment_paths=attachment_paths,
        references=refs,
        run_l3=True,
    )
    return _emit(report, extra)


def _check_all(root: Path, mb: Path, mb_rel: str) -> int:
    data_dir = _data_dir(mb)
    extra: list[str] = []
    all_entries: list[ps.LoadedEntry] = []
    for class_name in ps.CLASSES:
        for path in sorted((data_dir / class_name).glob("*.yaml")):
            entry, problems = _parse(path, path.read_text(encoding="utf-8"))
            if entry is None or problems:
                extra.extend(problems or [f"{path.as_posix()}: cannot parse entry"])
                continue
            all_entries.append(entry)

    tag_path = data_dir / "_tags.yaml"
    tag_text = tag_path.read_text(encoding="utf-8") if tag_path.is_file() else ""
    vocab, vocab_problems = ps.parse_tag_vocab(tag_text)
    extra.extend(vocab_problems)

    pitfalls_dir = mb / "pitfalls"
    md_paths: list[str] = []
    attachments: set[str] = set()
    if pitfalls_dir.is_dir():
        for path in pitfalls_dir.rglob("*"):
            parts = path.relative_to(pitfalls_dir).parts
            if "attachments" in parts:
                index = parts.index("attachments")
                attachments.add((pitfalls_dir / Path(*parts[:index + 1])).as_posix())
            elif path.is_file() and path.suffix == ".md":
                md_paths.append(path.as_posix())
    attachment_paths = sorted(attachments)
    report = ps.check_all(
        all_entries,
        all_entries,
        vocab,
        md_paths=md_paths,
        attachment_paths=attachment_paths,
        references=_references(root, staged=False),
        run_l3=True,
    )
    return _emit(report, extra)


def cmd_check(args: argparse.Namespace) -> int:
    root, mb = _resolve(args)
    if _git(root, "rev-parse", "--is-inside-work-tree").returncode != 0:
        return _fail(f"check: not a git work tree: {root}")
    try:
        mb_rel = mb.relative_to(root).as_posix()
    except ValueError:
        mb_rel = "memory-bank"
    return _check_all(root, mb, mb_rel) if args.all else _check_staged(root, mb_rel)


# --------------------------------------------------------------------------- entry point


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="kb.pit", description="Structured pitfall commands")
    parser.add_argument("--root", help="repository root (default: find .git upwards)")
    parser.add_argument("--mb-dir", help="memory-bank dir (default: <root>/memory-bank)")
    sub = parser.add_subparsers(dest="command", required=True)

    recur = sub.add_parser("recur", help="append {date, why} to recurrence_log")
    recur.add_argument("id")
    recur.add_argument("--why", required=True)

    add = sub.add_parser("tag-add", help="add a closed-vocabulary tag")
    add.add_argument("tag")
    add.add_argument("--axis", required=True, help="one of: " + " / ".join(ps.TAG_AXES))
    add.add_argument("--desc", required=True)

    remove = sub.add_parser("tag-rm", help="remove a tag; refuse if still referenced")
    remove.add_argument("tag")

    show = sub.add_parser("show", help="print one full entry")
    show.add_argument("id")

    check = sub.add_parser("check", help="structural self-check (staged by default)")
    mode = check.add_mutually_exclusive_group()
    mode.add_argument("--staged", action="store_true", help="incremental gate on the staged snapshot")
    mode.add_argument("--all", action="store_true", help="full L1+L2+L3 on the working tree")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    return {
        "recur": cmd_recur,
        "tag-add": cmd_tag_add,
        "tag-rm": cmd_tag_rm,
        "show": cmd_show,
        "check": cmd_check,
    }[args.command](args)


if __name__ == "__main__":
    sys.exit(main())
