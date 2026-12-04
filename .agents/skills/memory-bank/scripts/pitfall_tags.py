"""U6 tags step helper: closed-vocabulary completeness audit + idempotent plan apply.

Internal script only -- it is deliberately NOT registered as a project command. The
validation kernel stays in `pitfall_store`; this module only (a) measures the three
D13 completeness metrics and (b) applies a pre-audited decision plan to the `tags`
and `triggers` array fields of pitfall entries. `trigger` / `diagnose` / `fix` prose
is never touched.

Usage:
  pitfall_tags.py [--root <repo>] audit
  pitfall_tags.py [--root <repo>] apply --plan <decision-plan.json>

All code and messages here are ASCII; Chinese only in the prose values read from data.
"""
from __future__ import annotations

import argparse
import collections
import io
import json
import sys
from pathlib import Path
from typing import Iterable

from ruamel.yaml import YAML

_SCRIPT_DIR = Path(__file__).resolve().parent
if str(_SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPT_DIR))

import pitfall_store as ps  # noqa: E402  (path bootstrap above)

CLASSES = ps.CLASSES


def _represent_none(representer, data):
    """Keep the corpus' explicit `field: null` spelling on round-trip.

    Stock RoundTripRepresenter emits `field:` for None; that is a byte change
    outside tags/triggers, which F7/F10 forbid when apply rewrites an entry.
    """
    return representer.represent_scalar("tag:yaml.org,2002:null", "null")


def _round_trip_yaml() -> YAML:
    """Round-trip parser/dumper: keeps comments, key order, quote style and
    2-space indented sequences. F2: a plain SafeDumper rewrites the whole file
    and silently drops every YAML comment; this must never happen to _data.
    """
    y = YAML()
    y.preserve_quotes = True
    y.indent(mapping=2, sequence=4, offset=2)
    y.width = 10**9
    y.representer.add_representer(type(None), _represent_none)
    return y


def _load_yaml(text: str):
    return _round_trip_yaml().load(text)


def _dump(data: dict) -> str:
    buf = io.StringIO()
    _round_trip_yaml().dump(data, buf)
    return buf.getvalue()


def _data_dir(root: Path) -> Path:
    return root / "memory-bank" / "pitfalls" / "_data"


def _load_entries(data_dir: Path) -> dict[str, tuple[Path, dict]]:
    """Return {id: (path, parsed mapping)}; skip nothing, surface problems via audit."""
    entries: dict[str, tuple[Path, dict]] = {}
    for class_name in CLASSES:
        class_dir = data_dir / class_name
        if not class_dir.is_dir():
            continue
        for path in sorted(class_dir.glob("*.yaml")):
            data = _load_yaml(path.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                entries[path.stem] = (path, data)
    return entries


def _load_vocab(data_dir: Path) -> dict[str, dict]:
    path = data_dir / "_tags.yaml"
    if not path.is_file():
        return {}
    vocab, _problems = ps.parse_tag_vocab(path.read_text(encoding="utf-8"))
    return vocab


def audit(data_dir: str | Path) -> dict:
    """Measure the three D13 metrics over the working-tree data directory.

    Returns a plain dict with both the three headline counters and a few supporting
    lists/counters so the report and tests can assert more than the totals:
      untagged      -- entries with no effective (in-vocabulary) tag; `tbd` counts
                       as untagged once it is removed from the vocabulary.
      orphan_tags   -- vocabulary tags referenced by zero entries.
      collisions    -- distinct (class, trigger) keys owned by more than one entry.
      out_of_vocab  -- total tag references pointing outside the vocabulary.
    """
    data_dir = Path(data_dir)
    vocab = _load_vocab(data_dir)
    entries = _load_entries(data_dir)

    untagged: list[str] = []
    out_of_vocab = 0
    referenced: set[str] = set()
    key_owner: dict[tuple[str, str], set[str]] = collections.defaultdict(set)
    for entry_id, (_path, data) in entries.items():
        class_name = str(data.get("class", ""))
        tags = [t for t in (data.get("tags") or ()) if isinstance(t, str) and t.strip()]
        effective = []
        for tag in tags:
            if tag in vocab:
                effective.append(tag)
                referenced.add(tag)
            else:
                out_of_vocab += 1
        if not effective:
            untagged.append(entry_id)
        for trigger in data.get("triggers") or ():
            if isinstance(trigger, str) and trigger.strip():
                key_owner[(class_name, trigger)].add(entry_id)

    collisions = [
        (cls, trigger, sorted(owners)) for (cls, trigger), owners in sorted(key_owner.items()) if len(owners) > 1
    ]
    orphan_tags = sorted(set(vocab) - referenced)
    return {
        "untagged": len(untagged),
        "orphan_tags": len(orphan_tags),
        "collisions": len(collisions),
        "entries": len(entries),
        "vocab_size": len(vocab),
        "out_of_vocab": out_of_vocab,
        "untagged_ids": sorted(untagged),
        "orphan_tag_names": orphan_tags,
        "collision_keys": collisions,
    }


def apply_plan(data_dir: str | Path, plan: dict) -> dict:
    """Apply a decision plan to entry `tags` / `triggers` arrays; idempotent.

    Only two array fields are ever assigned. Every other key (including the `trigger`
    prose body, `diagnose`, `fix`, `notes`, `guard`, `status`) is round-tripped as-is.
    Running the same plan twice leaves byte-identical YAML: a drop whose word is
    already absent across the whole corpus is an idempotent no-op.
    """
    data_dir = Path(data_dir)
    entries = _load_entries(data_dir)
    entry_tags = plan.get("entry_tags", {})
    drops = plan.get("trigger_drops", {})
    adds = plan.get("trigger_adds", {})

    # F1/F5: distinguish a wrong-holder drop from an idempotent replay. If the
    # word is absent from the target but still held elsewhere, the decision row
    # was hung on the wrong entry (the '10' / ctx-menu-branch-parity bug) -> fail
    # loud. If no entry holds it any more, the drop already happened -> no-op.
    held_by: dict[str, set[str]] = collections.defaultdict(set)
    for entry_id, (_path, _data) in entries.items():
        for word in _data.get("triggers") or ():
            if isinstance(word, str) and word.strip():
                held_by[word].add(entry_id)

    effective_drops: dict[str, set[str]] = {}
    for entry_id, words in drops.items():
        if entry_id not in entries:
            raise ValueError(f"apply: unknown entry id {entry_id!r}")
        current = list(entries[entry_id][1].get("triggers") or ())
        effective: set[str] = set()
        for word in words:
            if word in current:
                effective.add(word)
                continue
            other_holders = held_by.get(word, set()) - {entry_id}
            if other_holders:
                holders = ", ".join(sorted(other_holders))
                raise ValueError(
                    f"apply: drop word {word!r} hung on wrong holder {entry_id!r} "
                    f"(held by {holders}) -- refusing"
                )
        effective_drops[entry_id] = effective

    changed: list[str] = []
    for entry_id in sorted(set(entry_tags) | set(drops) | set(adds)):
        if entry_id not in entries:
            raise ValueError(f"apply: unknown entry id {entry_id!r}")
        path, data = entries[entry_id]
        before = dict(data)

        if entry_id in entry_tags:
            wanted = list(entry_tags[entry_id])
            if data.get("tags") != wanted:
                data["tags"] = wanted

        if entry_id in drops or entry_id in adds:
            # Only words actually held by this entry need to be removed/checked;
            # replayed drops were filtered out by the pre-condition above.
            drop_set = effective_drops.get(entry_id, set())
            add_list = list(adds.get(entry_id, ()))
            triggers = [t for t in (data.get("triggers") or ()) if t not in drop_set]
            seen = set(triggers)
            for new_word in add_list:
                if new_word in seen:
                    continue
                triggers.append(new_word)
                seen.add(new_word)
            if data.get("triggers") != triggers:
                data["triggers"] = triggers

            # F1 post-condition: every drop actually executed must be gone from
            # the target's triggers after apply, else the plan did not take effect.
            after = list(data.get("triggers") or ())
            for word in drop_set:
                if word in after:
                    raise ValueError(f"apply: drop word {word!r} still present in {entry_id!r} after apply")

        # Defensive: assert nothing outside the two array fields was mutated.
        for key in before:
            if key not in ("tags", "triggers") and before[key] != data.get(key):
                raise ValueError(f"apply: entry {entry_id} field {key!r} would change -- refusing")
        if before.get("tags") == data.get("tags") and before.get("triggers") == data.get("triggers"):
            continue
        # newline="\n" keeps LF endings on Windows (the repository stores LF).
        path.write_text(_dump(data), encoding="utf-8", newline="\n")
        changed.append(entry_id)
    return {"changed_files": len(changed), "changed_ids": changed}


def _cmd_audit(args: argparse.Namespace) -> int:
    root = Path(args.root).resolve() if args.root else Path.cwd()
    result = audit(_data_dir(root))
    print(
        json.dumps(
            {
                "untagged": result["untagged"],
                "orphan_tags": result["orphan_tags"],
                "collisions": result["collisions"],
                "entries": result["entries"],
                "vocab_size": result["vocab_size"],
                "out_of_vocab": result["out_of_vocab"],
            },
            ensure_ascii=False,
            sort_keys=True
        )
    )
    if args.json:
        Path(args.json).write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    return 0 if (result["untagged"] == 0 and result["orphan_tags"] == 0 and result["collisions"] == 0) else 1


def _cmd_apply(args: argparse.Namespace) -> int:
    root = Path(args.root).resolve() if args.root else Path.cwd()
    plan = json.loads(Path(args.plan).read_text(encoding="utf-8"))
    result = apply_plan(_data_dir(root), plan)
    print("apply: changed_files=%d" % result["changed_files"])
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="pitfall_tags", description=__doc__)
    parser.add_argument("--root", help="repository root (default: current directory)")
    sub = parser.add_subparsers(dest="command", required=True)

    audit_parser = sub.add_parser("audit", help="report D13 completeness metrics")
    audit_parser.add_argument("--json", help="optional path for the full audit result")

    apply_parser = sub.add_parser("apply", help="apply an audited decision plan")
    apply_parser.add_argument("--plan", required=True, help="decision plan JSON path")
    return parser


def main(argv: Iterable[str] | None = None) -> int:
    args = build_parser().parse_args(list(argv) if argv is not None else None)
    return _cmd_audit(args) if args.command == "audit" else _cmd_apply(args)


if __name__ == "__main__":
    sys.exit(main())
