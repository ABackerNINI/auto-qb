#!/usr/bin/env python3
"""Enforce ARCHITECTURE.md module dependency direction by scanning C++ includes.

Every module may include only contracts plus the module allow-list below. app/ and tests/
are composition/test layers and may include any module.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

# Allowed module -> module dependencies (architecture table). `contracts` is the only
# cross-cutting dependency; domain modules may not include each other except via ports.
ALLOWED = {
    "contracts": set(),
    "platform": {"contracts"},
    "config_runtime": {"contracts", "platform"},
    "state_ledger": {"contracts", "platform"},
    "task_scheduler": {"contracts"},
    "qb_client": {"contracts", "platform"},
    "write_actions": {"contracts", "qb_client"},
    "torrent_store": {"contracts"},
    "sync_pipeline": {"contracts", "qb_client", "torrent_store", "task_scheduler"},
    "runtime": {"contracts", "config_runtime", "sync_pipeline", "state_ledger", "platform"},
    "tracker": {"contracts"},
    "maintenance": {"contracts"},
    "ops": {"contracts"},
    "grouping": {"contracts"},
    "rules": {"contracts", "task_scheduler"},
    "hr": {"contracts", "platform"},
    "relocate": {"contracts", "platform", "hr"},
    "traffic_monitor": {"contracts", "platform"},
    "speed_policy": {"contracts"},
    "fuse": {"contracts"},
    "transfer": {"contracts", "platform"},
    "webui": {"contracts"},
    "notify": {"contracts", "platform"},
    "tvshows": {"contracts"},
}

INCLUDE_RE = re.compile(r'^\s*#\s*include\s*[<"]auto_qb/([a-zA-Z0-9_]+)/')

# Only these module directories are allowed to include platform headers directly.
# `contracts` itself must never depend on an implementation header.
def module_of(path: Path, root: Path) -> str | None:
    try:
        rel = path.relative_to(root / "modules")
    except ValueError:
        return None
    return rel.parts[0] if rel.parts else None


def check(root: Path) -> list[str]:
    problems: list[str] = []
    modules_root = root / "modules"
    for path in sorted(modules_root.rglob("*")):
        if path.suffix not in {".h", ".hpp", ".cpp", ".cc", ".cxx"}:
            continue
        owner = module_of(path, root)
        if owner is None or owner not in ALLOWED:
            continue
        try:
            lines = path.read_text(encoding="utf-8").splitlines()
        except UnicodeDecodeError:
            lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
        for lineno, line in enumerate(lines, 1):
            m = INCLUDE_RE.match(line)
            if not m:
                continue
            dep = m.group(1)
            if dep == owner:
                continue
            if dep not in ALLOWED:
                problems.append(f"{path.relative_to(root)}:{lineno}: unknown module '{dep}'")
            elif dep not in ALLOWED[owner]:
                problems.append(
                    f"{path.relative_to(root)}:{lineno}: '{owner}' must not include '{dep}' "
                    f"(allowed: {sorted(ALLOWED[owner])})"
                )
    # Every declared module must have an include/src directory pair.
    for mod in ALLOWED:
        if not (modules_root / mod / "include" / "auto_qb" / mod).is_dir():
            problems.append(f"missing module header dir: modules/{mod}/include/auto_qb/{mod}")
    return problems


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", default=str(Path(__file__).resolve().parents[1]))
    args = parser.parse_args()
    root = Path(args.root).resolve()
    problems = check(root)
    if problems:
        for problem in problems:
            print("[DEP-ERROR]", problem)
        return 1
    print(f"[OK] module dependency direction verified ({len(ALLOWED)} modules)")
    return 0


if __name__ == "__main__":
    sys.exit(main())