"""Pure validation kernel for structured pitfall entries (plan 26-12-04-0912 section 3.5).

No git, no subprocess, no writes, no repository globals: callers feed parsed data and
the later `kb.pit check` command wraps these functions. Schema single point is
`.agents/skills/memory-bank/references/pitfall-store.md`; all messages here are ASCII.

Layers:
  L1 check_entry        - single file, 7 criteria (plus slug/status shape)
  L2 check_cross        - cross entry, 3 criteria, O(N) key scan
  L3 check_tree         - whole tree, 4 criteria (incl. forbidden attachments/*.md pointers)
  check_all             - orchestration + the two counters (Stats)
"""
from __future__ import annotations

import re
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable, Mapping, Sequence

import yaml

_SCRIPT_DIR = Path(__file__).resolve().parent
if str(_SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPT_DIR))

import _common  # noqa: E402

# --------------------------------------------------------------------------- schema constants

# 类目枚举单一读者 = _common.load_pitfall_classes() (配置落点 <skill>/config/project.toml [pitfalls])
CLASSES = _common.PITFALL_CLASSES
REQUIRED_FIELDS = ("id", "class", "title", "triggers", "tags", "trigger", "diagnose", "fix", "status")
OPTIONAL_FIELDS = ("guard", "no_guard_reason", "recurrence_log", "notes")
STATUSES = ("open", "solved")
FIX_MAX_CHARS = 2000
TRIGGERS_MIN = 3
TAGS_MIN = 1
# Axis vocabulary is the Chinese closed set defined in references/pitfall-store.md (section 3).
TAG_AXES = ("栈", "平台", "现象", "工具")
TAG_REQUIRED_KEYS = ("name", "axis", "desc")

SLUG_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
# L3 (14): the 2026-12-04 migration deleted every pitfall attachments/ directory;
# entries must use valid in-repo pointers instead of dead attachments/*.md links.
ATTACHMENT_POINTER_RE = re.compile(r"attachments/[^)\]\(\[\s\"'\\`<>|]+\.md")

# --------------------------------------------------------------------------- data carriers


@dataclass
class Stats:
    """The two counters from section 3.5.

    validated_count == number of ACMR entries checked (0 for a delete-only batch).
    keys_read_count == N == number of entries actually present after the change.
    """

    validated_count: int = 0
    keys_read_count: int = 0


@dataclass
class Report:
    problems: list[str] = field(default_factory=list)
    stats: Stats = field(default_factory=Stats)

    @property
    def ok(self) -> bool:
        return not self.problems


@dataclass(frozen=True)
class KeyEntry:
    """Only the four scanned key fields (`id / class / triggers / tags`)."""

    id: str
    class_name: str
    triggers: tuple[str, ...]
    tags: tuple[str, ...]
    path: str = ""


@dataclass(frozen=True)
class LoadedEntry:
    """A parsed entry file plus the path-derived facts L1 compares against."""

    path: str
    stem: str
    class_dir: str
    data: dict

    def key(self) -> KeyEntry:
        data = self.data
        return KeyEntry(
            id=str(data.get("id", "")),
            class_name=str(data.get("class", "")),
            triggers=tuple(data.get("triggers", ()) or ()),
            tags=tuple(data.get("tags", ()) or ()),
            path=self.path,
        )


# --------------------------------------------------------------------------- parsing (pure)


def parse_entry_text(text: str,
                     *,
                     path: str = "",
                     stem: str = "",
                     class_dir: str = "") -> tuple[LoadedEntry | None, list[str]]:
    """Parse one yaml entry text. Returns (entry, problems); never touches the filesystem."""
    try:
        data = yaml.safe_load(text)
    except yaml.YAMLError as exc:
        return None, [f"{path}: invalid YAML: {exc}"]
    if not isinstance(data, dict):
        return None, [f"{path}: entry must be a mapping"]
    return LoadedEntry(path=path, stem=stem or str(data.get("id", "")), class_dir=class_dir, data=data), []


def parse_tag_vocab(text: str) -> tuple[dict[str, dict], list[str]]:
    """Parse `_tags.yaml`: mapping name -> {axis, desc}; report malformed entries."""
    problems: list[str] = []
    try:
        data = yaml.safe_load(text)
    except yaml.YAMLError as exc:
        return {}, [f"invalid _tags.yaml: {exc}"]
    if not isinstance(data, dict) or not isinstance(data.get("tags"), list):
        return {}, ["_tags.yaml must be a mapping with a `tags` list"]
    vocab: dict[str, dict] = {}
    for raw in data["tags"]:
        if not isinstance(raw, dict):
            problems.append("_tags.yaml entry must be a mapping")
            continue
        missing = [key for key in TAG_REQUIRED_KEYS if not isinstance(raw.get(key), str) or not raw[key].strip()]
        if missing:
            problems.append(f"_tags.yaml entry {raw.get('name', '?')!r} missing/empty: {', '.join(missing)}")
            continue
        name = raw["name"].strip()
        if name in vocab:
            problems.append(f"_tags.yaml duplicate tag: {name}")
            continue
        if raw["axis"].strip() not in TAG_AXES:
            problems.append(f"_tags.yaml tag {name} axis must be one of {', '.join(TAG_AXES)}")
        vocab[name] = raw
    return vocab, problems


# --------------------------------------------------------------------------- L1: single file, 7 criteria


def check_entry(entry: LoadedEntry) -> list[str]:
    """L1 (7 criteria). Returns raw problem strings; empty list means pass."""
    data = entry.data
    path = entry.path
    where = f"{path}: " if path else ""
    problems: list[str] = []

    # (1) required fields present and non-empty; triggers >= 3, tags >= 1.
    for name in REQUIRED_FIELDS:
        if name not in data:
            problems.append(f"{where}missing required field {name}")
    triggers = data.get("triggers")
    if not isinstance(triggers, list) or not all(isinstance(t, str) and t.strip() for t in triggers):
        problems.append(f"{where}triggers must be a list of non-empty strings")
    elif len(triggers) < TRIGGERS_MIN:
        problems.append(f"{where}triggers must have at least {TRIGGERS_MIN} elements")
    tags = data.get("tags")
    if not isinstance(tags, list) or not all(isinstance(t, str) and t.strip() for t in tags):
        problems.append(f"{where}tags must be a list of non-empty strings")
    elif len(tags) < TAGS_MIN:
        problems.append(f"{where}tags must have at least {TAGS_MIN} element")

    # (2) types and vocabulary of scalar fields.
    for name in ("id", "class", "title", "trigger", "diagnose", "fix", "status"):
        value = data.get(name)
        if name in data and (not isinstance(value, str) or not value.strip()):
            problems.append(f"{where}{name} must be a non-empty string")
    if isinstance(data.get("id"), str) and not SLUG_RE.match(data["id"]):
        problems.append(f"{where}id must be a kebab slug")
    if "status" in data and data["status"] not in STATUSES:
        problems.append(f"{where}status must be one of {', '.join(STATUSES)}")
    if "notes" in data and not isinstance(data["notes"], str):
        problems.append(f"{where}notes must be a string")
    guard = data.get("guard")
    if guard is not None and (not isinstance(guard, str) or not guard.strip()):
        problems.append(f"{where}guard must be a non-empty string or null")

    # (3) id equals filename stem.
    if "id" in data and data["id"] != entry.stem:
        problems.append(f"{where}id {data['id']!r} does not match filename stem {entry.stem!r}")

    # (4) class equals directory name and is in the 7-class enum.
    if "class" in data and data["class"] != entry.class_dir:
        problems.append(f"{where}class {data['class']!r} does not match directory {entry.class_dir!r}")
    if "class" in data and data["class"] not in CLASSES:
        problems.append(f"{where}class must be one of {', '.join(CLASSES)}")

    # (5) fix length (single-hop return body cap).
    fix = data.get("fix")
    if isinstance(fix, str) and len(fix) > FIX_MAX_CHARS:
        problems.append(f"{where}fix exceeds {FIX_MAX_CHARS} chars ({len(fix)})")

    # (6) guard / no_guard_reason are mutually exclusive and exhaustive.
    guard_ok = isinstance(guard, str) and bool(guard.strip())
    reason = data.get("no_guard_reason")
    reason_ok = isinstance(reason, str) and bool(reason.strip())
    if guard_ok and reason_ok:
        problems.append(f"{where}guard and no_guard_reason are mutually exclusive")
    if not guard_ok and not reason_ok:
        problems.append(f"{where}no_guard_reason is required when guard is null")

    # (7) recurrence_log element shape.
    log = data.get("recurrence_log")
    if log is not None:
        if not isinstance(log, list):
            problems.append(f"{where}recurrence_log must be a list")
        else:
            for index, item in enumerate(log):
                if not isinstance(item, dict):
                    problems.append(f"{where}recurrence_log[{index}] must be a mapping")
                    continue
                if set(item) != {"date", "why"}:
                    problems.append(f"{where}recurrence_log[{index}] must have exactly date and why")
                if not isinstance(item.get("date"), str) or not DATE_RE.match(item["date"]):
                    problems.append(f"{where}recurrence_log[{index}].date must be YYYY-MM-DD")
                if not isinstance(item.get("why"), str) or not item["why"].strip():
                    problems.append(f"{where}recurrence_log[{index}].why must be a non-empty string")

    # Unknown fields are not rejected (notes is the long-tail catch-all); schema drift is
    # a documentation concern, not a structural failure.
    return problems


# --------------------------------------------------------------------------- L2: cross entry, 3 criteria


def key_of(data: Mapping, *, path: str = "") -> KeyEntry:
    """Read exactly the four scanned key fields; never parse prose."""
    return KeyEntry(
        id=str(data.get("id", "")),
        class_name=str(data.get("class", "")),
        triggers=tuple(data.get("triggers", ()) or ()),
        tags=tuple(data.get("tags", ()) or ()),
        path=path,
    )


def check_cross(entries: Sequence[KeyEntry], tag_names: Iterable[str]) -> list[str]:
    """L2 (3 criteria): (class,trigger) uniqueness, closed tags, global id uniqueness."""
    problems: list[str] = []
    vocab = set(tag_names)

    seen_triggers: dict[tuple[str, str], str] = {}
    seen_ids: dict[str, str] = {}
    for entry in entries:
        where = f"{entry.path}: " if entry.path else ""
        for trigger in entry.triggers:
            key = (entry.class_name, trigger)
            owner = seen_triggers.get(key)
            if owner is not None:
                problems.append(
                    f"{where}duplicate (class, trigger) {entry.class_name!r}/{trigger!r} "
                    f"also in {owner or 'another entry'}"
                )
            else:
                seen_triggers[key] = entry.path
        owner_id = seen_ids.get(entry.id)
        if owner_id is not None:
            problems.append(f"{where}duplicate id {entry.id!r} also in {owner_id or 'another entry'}")
        else:
            seen_ids[entry.id] = entry.path
        for tag in entry.tags:
            if tag not in vocab:
                problems.append(f"{where}tag {tag!r} is not in the closed vocabulary")
    return problems


# --------------------------------------------------------------------------- L3: full tree, 4 criteria


def _iter_strings(value: object, prefix: str = "") -> Iterable[tuple[str, str]]:
    """Yield (field path, text) for every string leaf of a parsed entry."""
    if isinstance(value, str):
        yield prefix, value
    elif isinstance(value, dict):
        for key, item in value.items():
            yield from _iter_strings(item, f"{prefix}.{key}" if prefix else str(key))
    elif isinstance(value, list):
        for index, item in enumerate(value):
            yield from _iter_strings(item, f"{prefix}[{index}]")


def check_attachment_pointers(entries: Sequence[LoadedEntry]) -> list[str]:
    """L3 (14): no structured entry may point to an obsolete attachments/*.md file."""
    problems: list[str] = []
    for entry in entries:
        where = f"{entry.path}: " if entry.path else ""
        for field, text in _iter_strings(entry.data):
            for match in ATTACHMENT_POINTER_RE.finditer(text):
                problems.append(f"{where}{field} references obsolete attachments pointer {match.group(0)!r}")
    return problems


def check_tree(
    md_paths: Sequence[str],
    attachment_paths: Sequence[str],
    references: Sequence[tuple[str, str]],
    existing_ids: Iterable[str],
    entries: Sequence[LoadedEntry] = (),
) -> list[str]:
    """L3 (4 criteria): zero md, zero attachments, reference integrity, zero attachment pointers."""
    problems: list[str] = []
    for path in md_paths:
        problems.append(f"{path}: obsolete markdown pitfall entry still present")
    for path in attachment_paths:
        problems.append(f"{path}: obsolete attachments/ directory still present")
    ids = set(existing_ids)
    for source, ref_id in references:
        if ref_id not in ids:
            problems.append(f"{source}: kb.pit show {ref_id} cannot resolve to an existing entry")
    problems.extend(check_attachment_pointers(entries))
    return problems


# --------------------------------------------------------------------------- orchestration


def check_all(
    changed: Sequence[LoadedEntry],
    all_entries: Sequence[LoadedEntry],
    tag_names: Iterable[str],
    *,
    md_paths: Sequence[str] = (),
    attachment_paths: Sequence[str] = (),
    references: Sequence[tuple[str, str]] = (),
    run_l3: bool = False,
) -> Report:
    """Run L1 on changed entries, L2 on all key fields, optionally L3; fill both counters.

    An empty `_data` tree is valid: no problems and both counters are 0.
    """
    problems: list[str] = []
    for entry in changed:
        problems.extend(check_entry(entry))
    problems.extend(check_cross([entry.key() for entry in all_entries], tag_names))
    if run_l3:
        problems.extend(
            check_tree(
                md_paths,
                attachment_paths,
                references,
                [e.data.get("id", "") for e in all_entries],
                entries=all_entries,
            )
        )
    return Report(
        problems=problems,
        stats=Stats(validated_count=len(changed), keys_read_count=len(all_entries)),
    )
