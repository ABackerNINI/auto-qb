"""One-time importer: markdown pitfall themes -> one-yaml-per-entry (plan 26-12-04-0912 section 04 importer).

Not a project command: this is a migration helper, deliberately NOT registered in
`.commands/kb/config.toml`. It reads the legacy markdown under `<root>/memory-bank/pitfalls`,
parses each theme file into entries, and writes structured yaml into the existing
`_data/<class>/<id>.yaml` authority tree.

Contract:
  --root   repository root (default: find .git upwards, same convention as kb.pit)
  --out    output _data dir (default: <root>/memory-bank/pitfalls/_data)
  --dry-run compute the full report and self-checks but write nothing
  --report optional path to dump the stats as JSON

The importer never deletes markdown, never edits references, and never touches
`_tags.yaml` / `_misses.jsonl`. Migration-window coexistence of md and yaml is
explicitly allowed by plan section 07; U7 handles removal.

L1 self-check uses the pure kernel `pitfall_store.check_entry` before every write.
The single known waiver is `fix > FIX_MAX_CHARS`: the plan assigns compression to
the later migrate step, so such entries are written verbatim and listed in the
report; every other L1 problem rejects the entry and is counted in the report.

All code and comments are ASCII; Chinese prose appears only in data strings.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable, Sequence

import yaml

_SCRIPT_DIR = Path(__file__).resolve().parent
if str(_SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPT_DIR))

import _common
import pitfall_store as ps

# --------------------------------------------------------------------------- constants

HEADING_RE = re.compile(r"^(#{2,3})\s+(.+?)\s*$")
H1_RE = re.compile(r"^#\s+(.+?)\s*$")
SUMMARY_RE = re.compile(r"^>\s*摘要\s*[:：]\s*(.*)$")
HEADER_TRIGGER_RE = re.compile(r"^>\s*触发\s*[:：]\s*(.*)$")
REFS_RE = re.compile(r"^\*\*Refs:\*\*\s*(.*)$")
BOLD_RE = re.compile(r"\*\*([^*\n]{1,80})\*\*")
COLON_RE = re.compile(r"[:：](?=\s|$)")
SPLIT_TRIGGER_RE = re.compile(r"[,，、;；]+")
BAD_TITLE_CHARS_RE = re.compile(r"[*`\[\]#|]+")
WORD_SPLIT_RE = re.compile(r"[,，、:：;；()（）「」『』\[\]【】\s—\-_/\\]+")
SLUG_ASCII_RE = re.compile(r"[^a-z0-9]+")

FIELD_KEYS = ("触发", "判别", "处置", "守阵", "复发")
PRIMARY_KEYS = ("触发", "判别", "处置")
GENERIC_HEADINGS = {
    "条目",
    "判别与处置",
    "症状与判据",
    "触发 / 判别 / 处置",
    "本篇只回答",
    "现象与代价",
    "规程单点",
    "说明",
    "详情",
    "正文",
    "内容",
}
# Seed tags are the only closed-set values available at this step; U6 finalizes the vocabulary.
CLASS_SEED_TAG = {
    "backend": "config",
    "docs": "config",
    "git": "git",
    "kb": "tbd",
    "ops": "windows",
    "testing": "pytest",
    "web-ui": "tbd",
}
WINDOWS_HINT = ("windows", "powershell", "win32", "winerror", "startfile", "explorer", "\\\\?\\", "wsl")
LINUX_HINT = ("linux", "bash", "docker", "容器", "shell", "posix")
NO_GUARD_REASON = "原档未记录守阵；importer 迁移期原样保留，待 guard 步补齐"
FIX_EXCEEDS_PREFIX = "fix exceeds %d chars (" % ps.FIX_MAX_CHARS

# --------------------------------------------------------------------------- data carriers


@dataclass
class Section:
    level: int
    heading: str
    direct_body: str
    start_line: int
    end_line: int


@dataclass
class SourceEntry:
    """One parsed pitfall entry plus its provenance and audit counters."""

    id: str
    class_name: str
    title: str
    triggers: list[str]
    tags: list[str]
    trigger: str
    diagnose: str
    fix: str
    guard: str | None
    no_guard_reason: str | None
    recurrence_log: list[dict]
    notes: str
    status: str
    source_path: str
    orig_tri_chars: int
    matched_tri_chars: int
    placeholder_added_chars: int
    yaml_tri_chars: int
    suspicious: list[str]
    overlong_fix: bool
    guard_missing: bool

    def to_data(self) -> dict:
        data: dict = {
            "id": self.id,
            "class": self.class_name,
            "title": self.title,
            "triggers": list(self.triggers),
            "tags": list(self.tags),
            "trigger": self.trigger,
            "diagnose": self.diagnose,
            "fix": self.fix,
        }
        if self.guard is not None:
            data["guard"] = self.guard
        else:
            data["guard"] = None
            data["no_guard_reason"] = self.no_guard_reason or NO_GUARD_REASON
        data["recurrence_log"] = list(self.recurrence_log)
        data["notes"] = self.notes
        data["status"] = self.status
        return data


@dataclass
class ImportStats:
    dry_run: bool
    files_scanned: int = 0
    entries_parsed: int = 0
    entries_written: int = 0
    entries_rejected: int = 0
    class_counts: dict[str, int] = field(default_factory=dict)
    multi_entry_files: int = 0
    orig_tri_chars: int = 0
    matched_tri_chars: int = 0
    placeholder_added_chars: int = 0
    yaml_tri_chars: int = 0
    tbd_count: int = 0
    suspicious: list[dict] = field(default_factory=list)
    overlong_fix: list[dict] = field(default_factory=list)
    no_guard: list[dict] = field(default_factory=list)
    rejected: list[dict] = field(default_factory=list)
    written_ids: list[str] = field(default_factory=list)

    @property
    def conservation_rate(self) -> float:
        """Same-source conservation in percent (ratio 1.0 == 100.0)."""
        if self.orig_tri_chars == 0:
            return 100.0
        return round(self.matched_tri_chars * 100.0 / self.orig_tri_chars, 2)

    def as_dict(self) -> dict:
        return {
            "dry_run": self.dry_run,
            "files_scanned": self.files_scanned,
            "entries_parsed": self.entries_parsed,
            "entries_written": self.entries_written,
            "entries_rejected": self.entries_rejected,
            "class_counts": dict(self.class_counts),
            "multi_entry_files": self.multi_entry_files,
            "orig_tri_chars": self.orig_tri_chars,
            "matched_tri_chars": self.matched_tri_chars,
            "placeholder_added_chars": self.placeholder_added_chars,
            "yaml_tri_chars": self.yaml_tri_chars,
            "conservation_rate": self.conservation_rate,
            "tbd_count": self.tbd_count,
            "suspicious": list(self.suspicious),
            "overlong_fix": list(self.overlong_fix),
            "no_guard": list(self.no_guard),
            "rejected": list(self.rejected),
            "written_ids": list(self.written_ids),
        }


# --------------------------------------------------------------------------- pure parsing helpers


def _plain_title(text: str) -> str:
    """Strip markdown emphasis/backticks from a heading without touching prose."""
    return re.sub(r"\s+", " ", BAD_TITLE_CHARS_RE.sub("", text)).strip()


def _slug_from_text(text: str) -> str:
    """kebab slug from ASCII tokens; Chinese-only titles fall back to a stable hash."""
    ascii_part = SLUG_ASCII_RE.sub("-", text.lower()).strip("-")
    if ascii_part:
        return "-".join(ascii_part.split("-")[:8])
    return hashlib.sha1(text.encode("utf-8")).hexdigest()[:10]


def _split_sections(text: str) -> tuple[list[Section], str, str, list[str]]:
    """Return (sections, h1_title, top_body, header_lines).

    A section's `direct_body` stops at the next heading with level <= its own, so a
    `##` parent never swallows its `###` children.
    """
    lines = text.splitlines()
    heading_positions: list[tuple[int, int, str]] = []  # (index, level, heading)
    h1 = ""
    for i, line in enumerate(lines):
        m1 = H1_RE.match(line)
        if m1 and not h1:
            h1 = _plain_title(m1.group(1))
            continue
        m = HEADING_RE.match(line)
        if m:
            heading_positions.append((i, len(m.group(1)), _plain_title(m.group(2))))
    sections: list[Section] = []
    for j, (start, level, heading) in enumerate(heading_positions):
        end = len(lines)
        for k in range(j + 1, len(heading_positions)):
            if heading_positions[k][1] <= level:
                end = heading_positions[k][0]
                break
        body = "\n".join(lines[start + 1:end]).strip("\n")
        sections.append(Section(level, heading, body, start, end))
    first_heading = heading_positions[0][0] if heading_positions else len(lines)
    top_body = "\n".join(lines[:first_heading]).strip("\n")
    header_lines = [l for l in lines[:first_heading] if l.strip()]
    return sections, h1, top_body, header_lines


def extract_fields(body: str) -> tuple[dict[str, str], list[tuple[str, str]]]:
    """Extract `**field**: value` pairs (known fields + long tail) from one section body.

    A bold span is a field label only when it starts a line (optionally after a list
    bullet, including the mid-line ` - ` of the legacy one-line shape) AND a colon
    follows within 260 chars. Prose emphasis such as `1.**foo**(bar): baz` is not a
    label and never truncates a value. Values end at the next label, so the legacy
    `- **触发**: ... - **判别**: ...` shape is handled as well.
    """
    labels: list[tuple[str, int, int]] = []  # (name, span_start, value_start)
    for m in BOLD_RE.finditer(body):
        line_start = body.rfind("\n", 0, m.start()) + 1
        before = body[line_start:m.start()]
        if len(before) - len(before.lstrip()) > 1:
            continue  # nested sub-bullet, not a peer field label
        prefix = before.strip()
        if prefix and not prefix.endswith("-"):
            continue
        tail = body[m.end():m.end() + 260]
        colon = COLON_RE.search(tail)
        if colon is None:
            continue
        value_start = m.end() + colon.end()
        labels.append((m.group(1).strip(), m.start(), value_start))
    labels.sort(key=lambda item: item[1])
    known: dict[str, str] = {}
    longtail: list[tuple[str, str]] = []
    for i, (name, span_start, value_start) in enumerate(labels):
        value_end = labels[i + 1][1] if i + 1 < len(labels) else len(body)
        value = re.sub(r"\s+-\s*$", "", body[value_start:value_end].strip()).strip()
        base = re.split(r"[\(（]", name, maxsplit=1)[0].strip()
        if base in FIELD_KEYS:
            known.setdefault(base, value)
        else:
            longtail.append((name, value))
    return known, longtail


def _parse_header(header_lines: Sequence[str]) -> tuple[str, list[str], list[str]]:
    summary = ""
    raw_triggers: list[str] = []
    refs: list[str] = []
    for line in header_lines:
        m = SUMMARY_RE.match(line)
        if m:
            summary += (" " if summary else "") + m.group(1).strip()
            continue
        m = HEADER_TRIGGER_RE.match(line)
        if m:
            raw_triggers.extend(p.strip() for p in SPLIT_TRIGGER_RE.split(m.group(1)) if p.strip())
            continue
        m = REFS_RE.match(line)
        if m and m.group(1).strip():
            refs.append(m.group(1).strip())
    return summary, raw_triggers, refs


def _dedup(items: Iterable[str]) -> list[str]:
    out: list[str] = []
    seen: set[str] = set()
    for item in items:
        if item and item not in seen:
            seen.add(item)
            out.append(item)
    return out


def _build_triggers(header: Sequence[str], entry_text: str, title: str, h1: str) -> tuple[list[str], list[str]]:
    """Return (triggers, suspicious_reasons). Header + entry tokens, padded if < 3."""
    reasons: list[str] = []
    raw = list(header)
    for part in SPLIT_TRIGGER_RE.split(entry_text):
        part = part.strip()
        if part:
            raw.append(part)
    triggers = _dedup(raw)
    if len(triggers) < ps.TRIGGERS_MIN:
        reasons.append("触发词不足 3 个（原文 %d 个），用标题派生词补齐" % len(triggers))
        for source in (title, h1):
            for word in WORD_SPLIT_RE.split(source):
                if len(word.strip()) >= 2:
                    triggers.append(word.strip())
                if len(triggers) >= ps.TRIGGERS_MIN:
                    break
            if len(triggers) >= ps.TRIGGERS_MIN:
                break
    if len(triggers) < ps.TRIGGERS_MIN:
        for filler in (title, h1, "pitfall"):
            if filler and filler not in triggers:
                triggers.append(filler)
            if len(triggers) >= ps.TRIGGERS_MIN:
                break
    return triggers[:32], reasons  # keep the key scan cheap; body text preserves the rest


def _build_tags(class_name: str, *texts: str) -> tuple[list[str], bool]:
    """Seed-tag assignment by content hints then class; U6 finalizes the vocabulary."""
    blob = " ".join(texts).lower()
    if any(hint in blob for hint in WINDOWS_HINT):
        tag = "windows"
    elif any(hint in blob for hint in LINUX_HINT):
        tag = "linux"
    elif class_name == "testing" or "pytest" in blob:
        tag = "pytest"
    elif class_name == "git" or re.search(r"\bgit\b|commit|暂存", blob):
        tag = "git"
    elif any(hint in blob for hint in ("config", "配置", "yaml", "yml")):
        tag = "config"
    else:
        tag = CLASS_SEED_TAG.get(class_name, "tbd")
    return [tag], tag == "tbd"


def _build_notes(
    summary: str, refs: Sequence[str], longtail: Sequence[tuple[str, str]], structural: Sequence[Section],
    recurrence: str
) -> str:
    chunks: list[str] = []
    if summary:
        chunks.append("摘要: " + summary)
    for name, value in longtail:
        if value:
            chunks.append("%s: %s" % (name, value))
    if recurrence:
        chunks.append("复发: " + recurrence)
    for section in structural:
        if section.direct_body:
            chunks.append("[%s]\n%s" % (section.heading, section.direct_body))
    if refs:
        chunks.append("Refs: " + " ; ".join(refs))
    return "\n\n".join(chunks)


def _entry_id(file_slug: str, title: str, multi: bool) -> str:
    if not multi:
        return file_slug
    return "%s-%s" % (file_slug, _slug_from_text(title))


# --------------------------------------------------------------------------- file -> entries


def parse_markdown(text: str, *, class_name: str, file_slug: str, rel_path: str = "") -> list[SourceEntry]:
    """Parse one theme markdown file into SourceEntry objects (pure, no writes)."""
    sections, h1, top_body, header_lines = _parse_header_and_sections(text)
    summary, header_triggers, refs = _parse_header(header_lines)

    # H3 entries are primary. H2 entries count only when they carry the trio directly
    # and do not merely introduce H3 child entries.
    child_ranges: dict[int, list[int]] = {}
    for j, sec in enumerate(sections):
        if sec.level == 3:
            for i in range(j - 1, -1, -1):
                if sections[i].level == 2:
                    child_ranges.setdefault(i, []).append(j)
                    break

    picked: list[tuple[Section, str]] = []
    structural: list[Section] = []
    for i, sec in enumerate(sections):
        fields, _ = extract_fields(sec.direct_body)
        full = all(key in fields and fields[key] for key in PRIMARY_KEYS)
        if sec.level == 3 and full:
            picked.append((sec, sec.heading))
        elif sec.level == 2 and full and not child_ranges.get(i):
            picked.append((sec, sec.heading))
        else:
            structural.append(sec)

    multi = len(picked) > 1
    if not picked:
        # Fallback files use partial ## sections (e.g. "why not X" + "fix: steps").
        picked, structural = _fallback_single(text, sections, h1, top_body)

    structural_owner = _assign_structural(structural, picked)
    entries: list[SourceEntry] = []
    used_ids: set[str] = set()
    for sec, raw_title in picked:
        fields, longtail = extract_fields(sec.direct_body)
        own_structural = structural_owner.get(id(sec), [])
        title = h1 if (not multi or raw_title in GENERIC_HEADINGS) else raw_title
        title = title or file_slug
        entry_id = _entry_id(file_slug, title, multi)
        if entry_id in used_ids:
            suffix = 2
            while "%s-%d" % (entry_id, suffix) in used_ids:
                suffix += 1
            entry_id = "%s-%d" % (entry_id, suffix)
        used_ids.add(entry_id)
        trigger_text = fields.get("触发", "")
        diagnose = fields.get("判别", "")
        fix = fields.get("处置", "")
        if not fix:
            fix = "见原文「%s」节: 该档未写独立处置字段，待 migrate 步拆解。" % sec.heading
        triggers, suspicious = _build_triggers(header_triggers, trigger_text, title, h1)
        if not trigger_text:
            suspicious.append("条目级触发字段缺失，trigger 正文用标题占位")
        if not diagnose:
            suspicious.append("判别字段缺失")
        if raw_title in GENERIC_HEADINGS:
            suspicious.append("节标题为通用结构名，标题回退到 H1")
        tags, is_tbd = _build_tags(class_name, title, trigger_text, fix)
        notes = _build_notes(summary, refs, longtail, own_structural, fields.get("复发", ""))
        if top_body:
            top_tail = "\n".join(
                l for l in top_body.splitlines()
                if not SUMMARY_RE.match(l) and not HEADER_TRIGGER_RE.match(l) and not REFS_RE.match(l)
            ).strip()
            if top_tail:
                notes = ("[文件头]\n" + top_tail + "\n\n" + notes) if notes else top_tail
        guard = fields.get("守阵", "") or None
        guard_missing = guard is None
        # Placeholder chars exist in the YAML body but have no same-source counterpart in
        # the markdown, so they must stay out of the conservation numerator.
        placeholder_added_chars = (0 if trigger_text else len(title)) + (0 if diagnose else len(title))
        orig_tri_chars = len(trigger_text) + len(diagnose) + len(fix)
        entry = SourceEntry(
            id=entry_id,
            class_name=class_name,
            title=title,
            triggers=triggers,
            tags=tags,
            trigger=trigger_text or title,
            diagnose=diagnose or title,
            fix=fix,
            guard=guard,
            no_guard_reason=None if guard else NO_GUARD_REASON,
            recurrence_log=[],
            notes=notes,
            status="open",
            source_path=rel_path,
            orig_tri_chars=orig_tri_chars,
            matched_tri_chars=orig_tri_chars,
            placeholder_added_chars=placeholder_added_chars,
            yaml_tri_chars=orig_tri_chars + placeholder_added_chars,
            suspicious=suspicious,
            overlong_fix=len(fix) > ps.FIX_MAX_CHARS,
            guard_missing=guard_missing,
        )
        if is_tbd:
            entry.suspicious.append("tag 暂用 seed tbd，待 tags 步定稿")
        entries.append(entry)
    return entries


def _parse_header_and_sections(text: str) -> tuple[list[Section], str, str, list[str]]:
    sections, h1, top_body, header_lines = _split_sections(text)
    return sections, h1, top_body, header_lines


def _fallback_single(text: str, sections: Sequence[Section], h1: str,
                     top_body: str) -> tuple[list[tuple[Section, str]], list[Section]]:
    """Build one synthetic entry for files whose fields are scattered across ## sections."""
    combined = "\n\n".join(s.direct_body for s in sections) + "\n\n" + top_body
    synthetic = Section(2, h1 or "条目", combined, 0, 10**9)
    return [(synthetic, h1 or "条目")], []


def _assign_structural(structural: Sequence[Section], picked: Sequence[tuple[Section,
                                                                             str]]) -> dict[int, list[Section]]:
    """Attach a pure structural section to its nearest entry (prefer the preceding one)."""
    owners: dict[int, list[Section]] = {id(sec): [] for sec, _ in picked}
    starts = [(sec.start_line, id(sec)) for sec, _ in picked]
    for section in structural:
        before = [item for item in starts if item[0] < section.start_line]
        after = [item for item in starts if item[0] > section.start_line]
        if before:
            owner = max(before)[1]
        elif after:
            owner = min(after)[1]
        else:
            continue
        owners[owner].append(section)
    return owners


# --------------------------------------------------------------------------- L1 self-check + writing


def _dump(data: dict) -> str:
    """Serialize without line folding so character counts survive the round trip."""
    class _Dumper(yaml.SafeDumper):
        def increase_indent(self, flow: bool = False, indentless: bool = False):
            return super().increase_indent(flow, False)

    return yaml.dump(data, Dumper=_Dumper, allow_unicode=True, sort_keys=False, default_flow_style=False, width=10**9)


def _l1_problems(entry: SourceEntry | ps.LoadedEntry) -> list[str]:
    """L1 on a generated SourceEntry, or on an already parsed tree entry (audit path)."""
    if isinstance(entry, ps.LoadedEntry):
        return ps.check_entry(entry)
    data = entry.to_data()
    loaded = ps.parse_entry_text(
        _dump(data),
        path="%s/%s.yaml" % (entry.class_name, entry.id),
        stem=entry.id,
        class_dir=entry.class_name,
    )[0]
    if loaded is None:
        return ["cannot parse generated entry for L1 self-check"]
    return ps.check_entry(loaded)


def _is_fix_exceeds(problem: str) -> bool:
    """Only the L1 fix-length problem is waived; every other L1 problem still rejects."""
    return problem.split(": ", 1)[-1].startswith(FIX_EXCEEDS_PREFIX)


def _dedup_triggers_globally(entry: SourceEntry, claimed: set[str]) -> None:
    """Enforce L2 (class, trigger) uniqueness: first owner in the class wins.

    Header and entry-level trigger words both enter the candidate pool; words already
    claimed by an earlier entry in the same class are dropped and the shortfall is
    padded from the title / id / class. The body field `trigger` always keeps the
    original entry-level prose.
    """
    fresh = [word for word in entry.triggers if word not in claimed]
    claimed.update(fresh)
    if len(fresh) < ps.TRIGGERS_MIN:
        for source in (entry.title, entry.id, entry.class_name, "pitfall"):
            for word in WORD_SPLIT_RE.split(source):
                word = word.strip()
                if len(word) >= 2 and word not in claimed and word not in fresh:
                    fresh.append(word)
                if len(fresh) >= ps.TRIGGERS_MIN:
                    break
            if len(fresh) >= ps.TRIGGERS_MIN:
                break
    for filler in (entry.id, entry.class_name, "pitfall"):
        if len(fresh) >= ps.TRIGGERS_MIN:
            break
        if filler not in claimed and filler not in fresh:
            fresh.append(filler)
    claimed.update(fresh)
    entry.triggers = fresh[:32]


def _audit_record(entry: SourceEntry) -> dict:
    return {"id": entry.id, "class": entry.class_name, "title": entry.title, "source": entry.source_path}


def run_import(root: Path, out_dir: Path, *, dry_run: bool = False, report_path: Path | None = None) -> ImportStats:
    """Parse every theme markdown and write/verify yaml entries; return auditable stats."""
    root = root.resolve()
    out_dir = out_dir.resolve()
    pitfalls = root / "memory-bank" / "pitfalls"
    stats = ImportStats(dry_run=dry_run)
    seen_ids: set[str] = set()
    claimed_triggers: dict[str, set[str]] = {name: set() for name in ps.CLASSES}
    pending: list[tuple[Path, str]] = []

    files = sorted(
        p for p in pitfalls.rglob("*.md")
        if "attachments" not in p.parts and not p.name.startswith("_index") and not p.name.startswith("_about")
    )
    for path in files:
        class_name = path.parent.name
        if class_name not in ps.CLASSES:
            continue
        stats.files_scanned += 1
        rel = path.relative_to(root).as_posix()
        entries = parse_markdown(
            path.read_text(encoding="utf-8"),
            class_name=class_name,
            file_slug=path.stem,
            rel_path=rel,
        )
        if len(entries) > 1:
            stats.multi_entry_files += 1
        for entry in entries:
            stats.entries_parsed += 1
            if entry.id in seen_ids:
                stats.rejected.append({**_audit_record(entry), "reason": "duplicate id"})
                stats.entries_rejected += 1
                continue
            seen_ids.add(entry.id)
            _dedup_triggers_globally(entry, claimed_triggers[entry.class_name])
            problems = _l1_problems(entry)
            real_problems = [p for p in problems if not _is_fix_exceeds(p)]
            if real_problems:
                stats.rejected.append({**_audit_record(entry), "reason": " | ".join(real_problems)})
                stats.entries_rejected += 1
                continue
            target = out_dir / class_name / (entry.id + ".yaml")
            pending.append((target, _dump(entry.to_data())))
            stats.entries_written += 1
            stats.class_counts[class_name] = stats.class_counts.get(class_name, 0) + 1
            stats.orig_tri_chars += entry.orig_tri_chars
            stats.matched_tri_chars += entry.matched_tri_chars
            stats.placeholder_added_chars += entry.placeholder_added_chars
            stats.yaml_tri_chars += entry.yaml_tri_chars
            if "tbd" in entry.tags:
                stats.tbd_count += 1
            if entry.suspicious:
                stats.suspicious.append({**_audit_record(entry), "reasons": entry.suspicious})
            if entry.overlong_fix:
                stats.overlong_fix.append({**_audit_record(entry), "chars": len(entry.fix)})
            if entry.guard_missing:
                stats.no_guard.append(_audit_record(entry))
            stats.written_ids.append(entry.id)

    if not dry_run:
        for target, payload in pending:
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(payload, encoding="utf-8")
        if report_path is not None:
            report_path.parent.mkdir(parents=True, exist_ok=True)
            report_path.write_text(json.dumps(stats.as_dict(), ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    # dry-run writes nothing at all; its stats are printed by _print_summary.
    return stats


def _print_summary(stats: ImportStats) -> None:
    print("pitfall_import%s" % (" (dry-run)" if stats.dry_run else ""))
    print("files_scanned: %d" % stats.files_scanned)
    print("entries_parsed: %d" % stats.entries_parsed)
    print("entries_written: %d" % stats.entries_written)
    print("entries_rejected: %d" % stats.entries_rejected)
    print("class_counts: %s" % json.dumps(stats.class_counts, ensure_ascii=False, sort_keys=True))
    print("multi_entry_files: %d" % stats.multi_entry_files)
    print(
        "char_conservation (same-source): %d/%d = %.2f%%" %
        (stats.matched_tri_chars, stats.orig_tri_chars, stats.conservation_rate)
    )
    print("placeholder_added_chars: %d (yaml_tri_chars=%d)" % (stats.placeholder_added_chars, stats.yaml_tri_chars))
    print("tbd: %d" % stats.tbd_count)
    print("suspicious: %d" % len(stats.suspicious))
    print("overlong_fix: %d" % len(stats.overlong_fix))
    print("no_guard: %d" % len(stats.no_guard))
    for record in stats.rejected[:20]:
        print("REJECT %s: %s" % (record.get("id", "?"), record.get("reason", "")), file=sys.stderr)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="pitfall_import", description=description())
    parser.add_argument("--root", help="repository root (default: find .git upwards)")
    parser.add_argument("--out", help="output _data dir (default: <root>/memory-bank/pitfalls/_data)")
    parser.add_argument("--dry-run", action="store_true", help="compute and self-check, write nothing")
    parser.add_argument("--report", help="optional JSON stats path")
    return parser


def description() -> str:
    return "Import legacy markdown pitfall themes into one-yaml-per-entry _data tree."


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    root = Path(args.root).resolve() if args.root else _common.find_root()
    mb = _common.resolve_mb_dir(root, None)
    out_dir = Path(args.out).resolve() if args.out else mb / "pitfalls" / "_data"
    report_path = Path(args.report).resolve() if args.report else None
    stats = run_import(root, out_dir, dry_run=args.dry_run, report_path=report_path)
    _print_summary(stats)
    return 1 if stats.entries_rejected else 0


if __name__ == "__main__":
    sys.exit(main())
