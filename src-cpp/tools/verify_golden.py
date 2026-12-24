"""Offline integrity/coverage checks for static golden fixtures.

This script intentionally uses only the standard library.  It never starts qB,
opens a qB port, or imports the real-machine runner; CI can run it after copying
the fixture tree into a replay job.
"""

from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path, PurePosixPath

REQUIRED_FILES = [
    "README.md",
    "manifest.json",
    "coverage.json",
    "meta.json",
    "qB/sync_full.json",
    "qB/sync_incremental_add_tags.json",
    "qB/sync_incremental_set_category.json",
    "qB/sync_incremental_pause.json",
    "qB/sync_incremental_resume.json",
    "qB/sync_incremental_delete.json",
    "qB/files_alpha.json",
    "qB/files_beta.json",
    "qB/trackers_alpha.json",
    "qB/trackers_beta.json",
    "qB/torrents_info.json",
    "qB/write_sequence.json",
    "product/api_state_default.json",
    "product/api_status.json",
    "product/api_groups.json",
    "product/command_receipts.json",
    "product/state_01_initial.json",
    "product/state_02_tagged.json",
    "product/state_03_categorized.json",
    "product/state_04_paused.json",
    "product/state_05_resumed.json",
    "product/state_06_deleted.json",
    "state/merged_state.json",
    "state/files/state.json.d/manifest.json",
    "state/files/state.json.d/curve.v2.json",
    "state/files/state.json.d/misc.v2.json",
    "state/files/state.json.d/relocate.v2.json",
    "state/files/state.json.d/rules.v2.json",
    "state/files/state.json.d/torrents.v2.json",
]

HASH_ALPHA = "824d4fa372456f7612990ece9a1dd7366eaf6795"
HASH_BETA = "0c2e7949e11b85bcafed1632a3600ceace31dbc3"
HASH_GAMMA = "a39a2e6e637adc2becf1df11249c278736ec2ed8"

# Ordered write actions recorded through the proxy.  Each entry is the exact
# expected shape/fields in qB/write_sequence.json (query is always empty and
# the qB 200 response body is the empty string in qB 5.2).
EXPECTED_WRITE_SEQUENCE = [
    {
        "method": "POST",
        "path": "/api/v2/torrents/addTags",
        "query": "",
        "form": {"hashes": HASH_ALPHA, "tags": "golden-action"},
        "response_text": "",
    },
    {
        "method": "POST",
        "path": "/api/v2/torrents/setCategory",
        "query": "",
        "form": {"category": "cpp-golden", "hashes": HASH_BETA},
        "response_text": "",
    },
    {
        "method": "POST",
        "path": "/api/v2/torrents/stop",
        "query": "",
        "form": {"hashes": HASH_ALPHA},
        "response_text": "",
    },
    {
        "method": "POST",
        "path": "/api/v2/torrents/start",
        "query": "",
        "form": {"hashes": HASH_ALPHA},
        "response_text": "",
    },
    {
        "method": "POST",
        "path": "/api/v2/torrents/delete",
        "query": "",
        "form": {"deleteFiles": "True", "hashes": HASH_GAMMA},
        "response_text": "",
    },
]
WRITE_ITEM_KEYS = {"method", "path", "query", "form", "response_text"}
REQUIRED_WRITE_PATHS = {item["path"] for item in EXPECTED_WRITE_SEQUENCE}

EXPECTED_RECEIPT_ACTIONS = ["add_tags", "set_category", "pause", "resume", "delete"]
EXPECTED_RECEIPT_STATUS = "ok"

EXPECTED_COVERAGE_ITEMS = [
    "full sync /sync/maindata",
    "incremental sync with rid (addTags)",
    "incremental sync (setCategory)",
    "incremental sync (pause)",
    "incremental sync (resume)",
    "incremental sync (delete + torrents_removed)",
    "torrents/files (single + multi-file)",
    "torrents/trackers",
    "torrents/info",
    "write sequence addTags",
    "write sequence setCategory",
    "write sequence pause (qB 5.2 /torrents/stop)",
    "write sequence resume (qB 5.2 /torrents/start)",
    "write sequence delete",
    "product /api/state full generations",
    "product read-only APIs",
    "product command receipts (queue + terminal)",
    "persisted state (shards/manifest)",
]
COVERAGE_ROW_KEYS = {"item", "files", "method", "qb_path", "present", "note"}
WRITE_COVERAGE_ITEMS = [item for item in EXPECTED_COVERAGE_ITEMS
                        if item.startswith("write sequence ")]
INCREMENTAL_COVERAGE_ITEMS = [item for item in EXPECTED_COVERAGE_ITEMS
                              if item.startswith("incremental sync")]

# Files deliberately excluded from manifest hashing (metadata, not fixtures
# of captured traffic): README is hand-written, the top-level manifest cannot
# hash itself, and the state shard manifest is the product's runtime shard
# index captured alongside the state directory.
INTENTIONALLY_UNHASHED = {
    "README.md",
    "manifest.json",
    "state/files/state.json.d/manifest.json",
}


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def safe_fixture_path(root: Path, rel: str) -> Path:
    """Resolve a manifest/coverage relative path strictly inside ``root``.

    Rejects absolute paths, drive-qualified paths, any ``..`` segment, and
    symlink/lexical escapes outside the golden root.
    """
    if not isinstance(rel, str) or not rel:
        raise ValueError("empty fixture path")
    posix = PurePosixPath(rel.replace("\\", "/"))
    if posix.is_absolute():
        raise ValueError(f"absolute path not allowed: {rel}")
    path_obj = Path(rel)
    if path_obj.is_absolute() or getattr(path_obj, "drive", ""):
        raise ValueError(f"drive-qualified path not allowed: {rel}")
    if any(part == ".." for part in posix.parts):
        raise ValueError(f"parent traversal not allowed: {rel}")
    root_resolved = root.resolve()
    target = (root / rel).resolve()
    if target == root_resolved or not target.is_relative_to(root_resolved):
        raise ValueError(f"path escapes golden root: {rel}")
    return target


def _check_write_sequence(root: Path, errors: list[str]) -> None:
    write_path = root / "qB" / "write_sequence.json"
    if not write_path.is_file():
        return
    try:
        writes = json.loads(write_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        errors.append(f"write_sequence.json invalid: {exc}")
        return
    if not isinstance(writes, list):
        errors.append("write_sequence.json must be a list")
        return
    if len(writes) != len(EXPECTED_WRITE_SEQUENCE):
        errors.append(
            f"write sequence must contain exactly {len(EXPECTED_WRITE_SEQUENCE)} "
            f"actions, got {len(writes)}"
        )
    for idx, (item, expected) in enumerate(zip(writes, EXPECTED_WRITE_SEQUENCE)):
        if not isinstance(item, dict):
            errors.append(f"write sequence item {idx} is not an object: {item!r}")
            continue
        extra = sorted(set(item) - WRITE_ITEM_KEYS)
        missing = sorted(WRITE_ITEM_KEYS - set(item))
        if extra or missing:
            errors.append(
                f"write sequence item {idx} keys mismatch: missing={missing} "
                f"extra={extra}"
            )
        for key in ("method", "path", "query", "form", "response_text"):
            if key in item and item[key] != expected[key]:
                errors.append(
                    f"write sequence item {idx} {key}={item[key]!r}, "
                    f"expected {expected[key]!r}"
                )
        if "response_text" not in item and "response_json" not in item:
            errors.append(f"write sequence item {idx} missing response semantics")


def _check_command_receipts(root: Path, errors: list[str]) -> None:
    receipts_path = root / "product" / "command_receipts.json"
    if not receipts_path.is_file():
        return
    try:
        receipts = json.loads(receipts_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        errors.append(f"command_receipts.json invalid: {exc}")
        return
    if not isinstance(receipts, list):
        errors.append("command_receipts.json must be a list")
        return
    actions = [r.get("action") if isinstance(r, dict) else None for r in receipts]
    if actions != EXPECTED_RECEIPT_ACTIONS:
        errors.append(
            f"command receipts actions {actions!r} != expected "
            f"{EXPECTED_RECEIPT_ACTIONS!r}"
        )
    for idx, receipt in enumerate(receipts):
        if not isinstance(receipt, dict):
            errors.append(f"command receipt {idx} is not an object")
            continue
        if "qb_wait_error" in receipt:
            errors.append(
                f"command receipt {idx} recorded qb_wait_error: "
                f"{receipt['qb_wait_error']!r}"
            )
        terminal = receipt.get("receipt")
        if not isinstance(terminal, dict):
            errors.append(f"command receipt {idx} missing terminal receipt object")
            continue
        if terminal.get("status") != EXPECTED_RECEIPT_STATUS:
            errors.append(
                f"command receipt {idx} terminal status={terminal.get('status')!r}, "
                f"expected {EXPECTED_RECEIPT_STATUS!r}"
            )
        if terminal.get("error") != "":
            errors.append(
                f"command receipt {idx} terminal error={terminal.get('error')!r}, "
                "expected empty string"
            )
        enqueue = receipt.get("enqueue")
        if not isinstance(enqueue, dict) or enqueue.get("queued") is not True:
            errors.append(f"command receipt {idx} enqueue.queued is not True")


def _check_coverage(root: Path, errors: list[str]) -> None:
    coverage_path = root / "coverage.json"
    if not coverage_path.is_file():
        return
    try:
        coverage = json.loads(coverage_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        errors.append(f"coverage.json invalid: {exc}")
        return
    if not isinstance(coverage, list):
        errors.append("coverage.json must be a list")
        return
    items = [row.get("item") if isinstance(row, dict) else None for row in coverage]
    if items != EXPECTED_COVERAGE_ITEMS:
        errors.append(
            "coverage.json items do not match the expected ordered coverage "
            f"matrix (got {len(coverage)} rows)"
        )
    writes_present: list[str] = []
    incrementals: list[str] = []
    for idx, row in enumerate(coverage):
        if not isinstance(row, dict):
            errors.append(f"coverage row {idx} is not an object")
            continue
        unknown = sorted(set(row) - COVERAGE_ROW_KEYS)
        if unknown:
            errors.append(f"coverage row {idx} has unknown keys: {unknown}")
        item = row.get("item")
        if not isinstance(item, str) or not item.strip():
            errors.append(f"coverage row {idx} item must be a non-empty string")
        files = row.get("files")
        if (not isinstance(files, list) or not files
                or not all(isinstance(f, str) and f.strip() for f in files)):
            errors.append(f"coverage row {idx} files must be a non-empty string list")
            files = []
        for pattern in files:
            try:
                guarded = safe_fixture_path(root, pattern.replace("*", "x"))
            except ValueError as exc:
                errors.append(f"coverage row {idx} unsafe file pattern {pattern!r}: {exc}")
                continue
            del guarded
            matched = [p for p in root.glob(pattern) if p.is_file()]
            if not matched:
                errors.append(
                    f"coverage row {idx} file pattern matched no fixture: {pattern!r}"
                )
        for opt, typ in (("method", str), ("qb_path", str), ("note", str)):
            if opt in row and not isinstance(row[opt], typ):
                errors.append(f"coverage row {idx} {opt} must be {typ.__name__}")
        if "present" in row and not isinstance(row["present"], bool):
            errors.append(f"coverage row {idx} present must be a bool")
        if isinstance(item, str):
            if item in WRITE_COVERAGE_ITEMS:
                writes_present.append(item)
                if row.get("present") is not True:
                    errors.append(f"write coverage row {item!r} present is not True")
                qb_path = row.get("qb_path")
                if isinstance(qb_path, str) and f"/api/v2{qb_path}" not in REQUIRED_WRITE_PATHS:
                    errors.append(f"write coverage row {item!r} unexpected qb_path {qb_path!r}")
            elif item in INCREMENTAL_COVERAGE_ITEMS:
                incrementals.append(item)
                if files:
                    try:
                        data = json.loads(
                            (root / files[0]).read_text(encoding="utf-8")
                        )
                    except (OSError, json.JSONDecodeError) as exc:
                        errors.append(f"incremental fixture {files[0]} invalid: {exc}")
                    else:
                        if data.get("selection") != "action-predicate":
                            errors.append(
                                f"incremental fixture {files[0]} selection="
                                f"{data.get('selection')!r}, expected 'action-predicate'"
                            )
    if writes_present != WRITE_COVERAGE_ITEMS:
        errors.append(
            f"write coverage rows {writes_present!r} != expected {WRITE_COVERAGE_ITEMS!r}"
        )
    if incrementals != INCREMENTAL_COVERAGE_ITEMS:
        errors.append(
            f"incremental coverage rows {incrementals!r} != expected "
            f"{INCREMENTAL_COVERAGE_ITEMS!r}"
        )


def _torrent_map(state: object, label: str, errors: list[str]) -> dict[str, dict]:
    if not isinstance(state, dict) or not isinstance(state.get("torrents"), list):
        errors.append(f"{label}: missing torrents list")
        return {}
    out: dict[str, dict] = {}
    for torrent in state["torrents"]:
        if isinstance(torrent, dict) and isinstance(torrent.get("hash"), str):
            out[torrent["hash"]] = torrent
    return out


def _check_state_generations(root: Path, errors: list[str]) -> None:
    names = [f"state_0{i}_{suffix}.json" for i, suffix in enumerate(
        ("initial", "tagged", "categorized", "paused", "resumed", "deleted"), start=1
    )]
    paths = [root / "product" / name for name in names]
    if not all(p.is_file() for p in paths):
        return
    try:
        states = [json.loads(p.read_text(encoding="utf-8")) for p in paths]
    except json.JSONDecodeError as exc:
        errors.append(f"product state generation invalid JSON: {exc}")
        return
    maps = [_torrent_map(state, name, errors) for state, name in zip(states, names)]
    if any(not m for m in maps):
        return
    s1, s2, s3, s4, s5, s6 = maps
    if set(s1) != {HASH_ALPHA, HASH_BETA, HASH_GAMMA}:
        errors.append(f"state_01_initial torrents {sorted(s1)} != expected three seeds")
    if "golden-action" in (s1.get(HASH_ALPHA) or {}).get("tags", []):
        errors.append("state_01_initial alpha unexpectedly already tagged golden-action")
    if "golden-action" not in (s2.get(HASH_ALPHA) or {}).get("tags", []):
        errors.append("state_02_tagged alpha missing golden-action tag")
    if (s1.get(HASH_BETA) or {}).get("category") != "":
        errors.append("state_01_initial beta category should be empty")
    if (s3.get(HASH_BETA) or {}).get("category") != "cpp-golden":
        errors.append("state_03_categorized beta missing cpp-golden category")
    paused_state = str((s4.get(HASH_ALPHA) or {}).get("state", ""))
    if not paused_state.startswith(("stopped", "paused")):
        errors.append(f"state_04_paused alpha state={paused_state!r} not stopped/paused")
    resumed_state = str((s5.get(HASH_ALPHA) or {}).get("state", ""))
    if resumed_state.startswith(("stopped", "paused")) or not resumed_state:
        errors.append(f"state_05_resumed alpha state={resumed_state!r} not resumed")
    if HASH_GAMMA in s6:
        errors.append("state_06_deleted still contains gamma")
    if set(s6) != {HASH_ALPHA, HASH_BETA}:
        errors.append(f"state_06_deleted torrents {sorted(s6)} != expected alpha+beta")


def verify(root: Path) -> tuple[list[str], dict[str, int]]:
    """Run all offline checks; return (errors, stats)."""
    errors: list[str] = []
    stats = {"files": 0, "hashed": 0, "exempt": len(INTENTIONALLY_UNHASHED)}
    if not root.is_dir():
        return [f"golden directory not found: {root}"], stats
    root_resolved = root.resolve()
    actual_files = {
        p.relative_to(root).as_posix()
        for p in root.rglob("*")
        if p.is_file()
    }
    stats["files"] = len(actual_files)

    for rel in REQUIRED_FILES:
        try:
            target = safe_fixture_path(root, rel)
        except ValueError as exc:
            errors.append(f"required fixture path invalid {rel!r}: {exc}")
            continue
        if not target.is_file():
            errors.append(f"missing required fixture: {rel}")

    manifest_path = root / "manifest.json"
    manifest: dict = {}
    if manifest_path.is_file():
        try:
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            errors.append(f"manifest.json is not valid JSON: {exc}")

        entries = manifest.get("files")
        if not isinstance(entries, list):
            errors.append("manifest.files must be a list")
        else:
            stats["hashed"] = len(entries)
            seen: set[str] = set()
            for entry in entries:
                rel = entry.get("path") if isinstance(entry, dict) else None
                if not isinstance(rel, str) or not rel or rel in seen:
                    errors.append(f"invalid or duplicate manifest entry: {entry!r}")
                    continue
                try:
                    path = safe_fixture_path(root, rel)
                except ValueError as exc:
                    errors.append(f"unsafe manifest path {rel!r}: {exc}")
                    continue
                seen.add(rel)
                if not path.is_file():
                    errors.append(f"manifest entry missing file: {rel}")
                    continue
                if path.resolve() != (root_resolved / rel).resolve():
                    errors.append(f"manifest entry escapes golden root: {rel}")
                    continue
                actual_hash = sha256_file(path)
                if actual_hash != entry.get("sha256"):
                    errors.append(f"sha256 mismatch: {rel}")
                if path.stat().st_size != entry.get("size_bytes"):
                    errors.append(f"size mismatch: {rel}")

            unhashed = actual_files - seen - INTENTIONALLY_UNHASHED
            if unhashed:
                errors.append(
                    "files absent from manifest and not in the explicit "
                    f"metadata allowlist: {sorted(unhashed)}"
                )
            declared_count = manifest.get("file_count")
            if declared_count != len(entries):
                errors.append(
                    f"manifest.file_count={declared_count}, "
                    f"actual hashed entries={len(entries)}"
                )

    # Every JSON artifact must parse.  This catches accidental truncation even
    # when a path is not part of the stable manifest.
    for path in root.rglob("*.json"):
        try:
            json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            errors.append(f"unparseable JSON {path.relative_to(root)}: {exc}")

    _check_write_sequence(root, errors)
    _check_command_receipts(root, errors)
    _check_coverage(root, errors)
    _check_state_generations(root, errors)
    return errors, stats


def main(argv: list[str]) -> int:
    root = Path(argv[1]) if len(argv) > 1 else Path(__file__).resolve().parents[1] / "tests" / "golden"
    errors, stats = verify(root)
    if errors:
        print(f"[FAIL] {root}", file=sys.stderr)
        for error in errors:
            print(f" - {error}", file=sys.stderr)
        return 1
    print(
        f"[OK] {root}: files={stats['files']} hashed={stats['hashed']} "
        f"exempt={stats['exempt']}, required coverage, write sequence, "
        "receipts and state generations verified"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))