#!/usr/bin/env python
"""Byte-compare two normalized golden capture directories.

Usage: python golden_diff.py <dir_a> <dir_b>

Exits 0 only when the relative file sets and every file's bytes match.  The
manifest.json is compared too (it is a content hash manifest of the other
files).  This is the repeatability gate for golden_capture.py.
"""
from __future__ import annotations

import hashlib
import sys
from pathlib import Path


def snapshot(root: Path) -> dict[str, bytes]:
    out: dict[str, bytes] = {}
    for p in sorted(root.rglob("*")):
        # README.md is hand-written provenance and is excluded from manifest.json;
        # comparing a canonical tree (with README) against a fresh capture output
        # must ignore it just like the manifest does.
        if p.is_file() and p.name != "README.md":
            out[p.relative_to(root).as_posix()] = p.read_bytes()
    return out


def main(argv: list[str]) -> int:
    if len(argv) != 3:
        print(__doc__)
        return 2
    a = snapshot(Path(argv[1]))
    b = snapshot(Path(argv[2]))
    only_a = sorted(set(a) - set(b))
    only_b = sorted(set(b) - set(a))
    changed = sorted(k for k in set(a) & set(b) if a[k] != b[k])

    print(f"files A={len(a)} B={len(b)}")
    if only_a:
        print("only in A:", *only_a, sep="\n  ")
    if only_b:
        print("only in B:", *only_b, sep="\n  ")
    if changed:
        print("changed bytes:")
        for k in changed:
            ha = hashlib.sha256(a[k]).hexdigest()[:12]
            hb = hashlib.sha256(b[k]).hexdigest()[:12]
            print(f"  {k}  {ha} != {hb}")
    if not (only_a or only_b or changed):
        print("IDENTICAL: all normalized fixtures and manifests match byte-for-byte")
        return 0
    print(f"DIFFER: {len(changed)} changed, {len(only_a)} only-A, {len(only_b)} only-B")
    return 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
