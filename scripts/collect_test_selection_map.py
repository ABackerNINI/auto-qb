r"""S3 mapping collector for test selection (plan 26-12-17-0154).

Reads the combined coverage DB (the coverage sqlite produced by a
``pytest --cov-context=test`` run) from the coverage INSTANCE ROOT, aggregates
per-test-file FOOTPRINT = the set of touched src files, and writes a
git-tracked mapping JSON.

COLLECTION COMMAND (this repo, Windows)::

    # 1) produce the combined coverage DB with contexts; do NOT set COVERAGE_FILE:
    uv run python -m pytest tests -q -n 8 --cov-context=test
    # 2) locate the instance root (e.g. R:\Temp\auto-qb-tests on this machine):
    .venv/Scripts/python.exe -c "import sys;sys.path.insert(0,'tests/unit');import _tmp_bootstrap as b;print(b._pick_root())"
    # 3) collect the map for THIS platform and merge into the tracked JSON:
    .venv/Scripts/python.exe scripts/collect_test_selection_map.py --instance-root <root> --repo .
    #    (or point at the exact merged DB: --db <root>/<repo-hash>-*/cov)
    #    self-test (pure, no sqlite / no pytest):
    .venv/Scripts/python.exe scripts/collect_test_selection_map.py --self-test

INSTANCE ROOT: tests/unit/_tmp_bootstrap.py::_pick_root() computes it; the
merged DB lives at <instance-root>/<repo-hash>-*/cov. On this clone the prefix
is 9a9f891a. --instance-root discovers the largest 'cov' there (the full
merged DB dominates the tiny nested-spawn DBs); --db targets an exact file.

DISCIPLINE - DO NOT SET COVERAGE_FILE: the bootstrap retargets coverage data to
the instance root; setting COVERAGE_FILE rebinds master/combining_cov back to it
and the merged product keeps only import-level coverage (spike notes / S1
evidence). This script NEVER writes the COVERAGE_FILE environment variable; it
only opens the cov sqlite read-only via the reused load_db().

TRACKED MAP PATH (D5): memory-bank/testing/test-selection-map.json (git-tracked;
this step writes it, does not commit).

FAIL-CLOSED: a corrupt/schema-mismatched tracked map warns in load_map() and
collect_map() REFUSES to overwrite it (SystemExit), preserving other platforms'
footprints (D6) and the fail-closed signal; --force rebuilds; --check validates.

SCHEMA (plan section 3.2)::

    {
      "schema_version": 1,
      "test_files": {
        "tests/unit/test_x.py": {
          "platform_footprints": {"win32": ["src/a.py", ...]},
          "platform_ts": {"win32": "2026-12-17T..Z"},
          "base_commit": "<git HEAD at collection>",
          "test_file_hash": "<sha256 of the test file bytes>"
        }
      }
    }

D6: footprints are per-platform (union at consumption) and each platform has
its own independent collection timestamp. merge_maps() realizes the section
3.4 collision-merge rules and is standalone for S6 reuse.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from aggregate_test_context_lines import aggregate_by_test_file, load_db  # noqa: E402

SCHEMA_VERSION = 1
DEFAULT_MAP_PATH = "memory-bank/testing/test-selection-map.json"
# S1 collected 265 test files; a floor well below that catches a stale/emptied
# tracked map without being brittle to small future prunes.
MIN_MAP_ENTRIES = 200


def current_platform() -> str:
    """win32 / linux platform tag (D6); unknown platforms fall back to sys.platform."""
    if sys.platform.startswith("win"):
        return "win32"
    if sys.platform.startswith("linux"):
        return "linux"
    return sys.platform


def utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def git_head(repo_root: str) -> str:
    out = subprocess.run(
        ["git", "rev-parse", "HEAD"], cwd=repo_root,
        capture_output=True, text=True, encoding="utf-8", errors="replace", check=True,
    )
    return out.stdout.strip()


def _git_success(cmd: list[str], repo_root: str) -> bool:
    """True only when git exits 0; any error (bad object / non-repo) is False."""
    try:
        out = subprocess.run(cmd, cwd=repo_root, capture_output=True, text=True,
                             encoding="utf-8", errors="replace")
        return out.returncode == 0
    except Exception:  # noqa: BLE001 - absent/broken git => invalid base (fail closed)
        return False


def base_commit_valid(base: str, repo_root: str) -> bool:
    """F1: base only needs to exist as a commit object locally.

    Rebase is normal (D7/D9/D10): after a normal rebase the old base object
    usually survives in the object DB while no longer being an ancestor of
    HEAD, and ``git diff <base> --`` still yields a conservative superset
    window (never misses). Only a genuinely missing object (never existed /
    GC'd after history rewrite) is invalid -> fail-closed collect.
    """
    return _git_success(["git", "cat-file", "-e", base + "^{commit}"], repo_root)


def _git_out(repo: str, *args: str) -> str:
    out = subprocess.run(["git", "-C", repo, *args], capture_output=True, text=True,
                         encoding="utf-8", errors="replace")
    if out.returncode != 0:
        raise RuntimeError("git " + " ".join(args) + ": " + out.stderr)
    return out.stdout.strip()


def _git_in(repo: str, data: bytes, *args: str) -> str:
    out = subprocess.run(["git", "-C", repo, *args], input=data, capture_output=True,
                         encoding="utf-8", errors="replace")
    if out.returncode != 0:
        raise RuntimeError("git " + " ".join(args) + ": " + out.stderr)
    return out.stdout.strip()


def normalize_src_path(path: str, repo_root: str) -> str:
    """Absolute/relative coverage file path -> repo-relative POSIX path."""
    p = path.replace("\\", "/")
    rr = repo_root.replace("\\", "/").rstrip("/")
    if rr and p.lower().startswith(rr.lower() + "/"):
        p = p[len(rr) + 1:]
    if len(p) >= 2 and p[1] == ":":
        p = p[2:].lstrip("/")
    return p


def hash_test_file(repo_root: str, test_file: str) -> str:
    """sha256 of the test file's bytes; '' when the file is absent (fail-safe)."""
    p = Path(repo_root) / test_file
    if not p.is_file():
        return ""
    return hashlib.sha256(p.read_bytes()).hexdigest()


def _entry_span(entry: dict) -> tuple[str, str]:
    """(oldest-ts, newest-ts) across platforms for an entry; '' when absent."""
    values = [v for v in (entry.get("platform_ts") or {}).values() if isinstance(v, str)]
    if not values:
        return "", ""
    return min(values), max(values)


def _clone_entry(e: dict) -> dict:
    return {
        "platform_footprints": {
            p: list(v) for p, v in (e.get("platform_footprints") or {}).items()
        },
        "platform_ts": dict(e.get("platform_ts") or {}),
        "base_commit": e.get("base_commit", ""),
        "test_file_hash": e.get("test_file_hash", ""),
    }


def _merge_entry(o: dict, n: dict) -> dict:
    """Merge two entries for the same test file per plan section 3.4."""
    ofp = o.get("platform_footprints") or {}
    nfp = n.get("platform_footprints") or {}
    footprints: dict[str, list[str]] = {}
    for plat in set(ofp) | set(nfp):
        footprints[plat] = sorted(set(ofp.get(plat) or []) | set(nfp.get(plat) or []))

    ots = o.get("platform_ts") or {}
    nts = n.get("platform_ts") or {}
    stamps: dict[str, str] = {}
    for plat in set(ots) | set(nts):
        a, b = ots.get(plat, ""), nts.get(plat, "")
        stamps[plat] = b if b > a else a

    # base_commit = older-collected entry (proxy for the older commit; tie ->
    # lexicographically smaller hash). Larger window is the conservative side.
    o_old, _ = _entry_span(o)
    n_old, _ = _entry_span(n)
    o_key = (o_old, o.get("base_commit", ""))
    n_key = (n_old, n.get("base_commit", ""))
    base = o.get("base_commit", "") if o_key <= n_key else n.get("base_commit", "")

    # hash conflict -> newer-collected entry's hash; consumer hash check is the
    # real fail-safe, so either choice is safe (plan section 3.4).
    oh, nh = o.get("test_file_hash", ""), n.get("test_file_hash", "")
    _, o_new = _entry_span(o)
    _, n_new = _entry_span(n)
    digest = oh if oh == nh else (nh if n_new >= o_new else oh)

    return {
        "platform_footprints": footprints,
        "platform_ts": stamps,
        "base_commit": base,
        "test_file_hash": digest,
    }


def merge_maps(old: dict, new: dict) -> dict:
    """Standalone collision-merge (plan section 3.4); does not mutate inputs.

    - entry only on one side -> take it as-is;
    - both sides -> union footprints per platform, ts = max per platform,
      base_commit = older entry, hash conflict = newer entry's hash.
    Malformed/unknown fields are tolerated; the S6 schema guard owns validity.
    """
    result: dict = {"schema_version": SCHEMA_VERSION, "test_files": {}}
    old_entries = (old or {}).get("test_files") or {}
    new_entries = (new or {}).get("test_files") or {}
    for tf in sorted(set(old_entries) | set(new_entries)):
        o, n = old_entries.get(tf), new_entries.get(tf)
        if o is None:
            result["test_files"][tf] = _clone_entry(n)
        elif n is None:
            result["test_files"][tf] = _clone_entry(o)
        else:
            result["test_files"][tf] = _merge_entry(o, n)
    return result


def build_platform_map(agg: dict, platform: str, ts: str, base_commit: str,
                       repo_root: str) -> dict:
    """aggregate_by_test_file output -> a single-platform mapping JSON."""
    entries: dict[str, dict] = {}
    for tf, files in agg.items():
        footprint = sorted({normalize_src_path(src, repo_root) for src in files})
        entries[tf] = {
            "platform_footprints": {platform: footprint},
            "platform_ts": {platform: ts},
            "base_commit": base_commit,
            "test_file_hash": hash_test_file(repo_root, tf),
        }
    return {"schema_version": SCHEMA_VERSION, "test_files": entries}


def load_map(path: str) -> tuple[dict, str | None]:
    """Read the tracked map; corrupt/schema-mismatched files are discarded conservatively."""
    p = Path(path)
    if not p.is_file():
        return {"schema_version": SCHEMA_VERSION, "test_files": {}}, "map file not found"
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
        if (not isinstance(data, dict)
                or data.get("schema_version") != SCHEMA_VERSION
                or not isinstance(data.get("test_files"), dict)):
            raise ValueError("schema mismatch")
        return data, None
    except Exception as exc:  # noqa: BLE001 - fail-closed: treat as empty map
        return {"schema_version": SCHEMA_VERSION, "test_files": {}}, str(exc)


def discover_cov(instance_root: str) -> str:
    """Find the merged 'cov' under the instance root (largest file wins)."""
    root = Path(instance_root)
    cands = [p for p in root.glob("*/cov") if p.is_file()]
    if not cands:
        cands = [p for p in root.rglob("cov") if p.is_file()]
    if not cands:
        raise SystemExit("no 'cov' found under instance root: " + str(root))
    return str(max(cands, key=lambda p: p.stat().st_size))


def collect_map(db_path: str, repo_root: str, map_path: str, platform: str | None = None,
                ts: str | None = None, base_commit: str | None = None, force: bool = False) -> tuple[dict, dict]:
    """Read cov read-only, merge into the tracked map (never clobber a corrupt one)."""
    repo_root = str(Path(repo_root).resolve())
    platform = platform or current_platform()
    ts = ts or utc_now()
    base_commit = base_commit or git_head(repo_root)
    _, ctx_lines = load_db(db_path)  # read-only; never sets COVERAGE_FILE
    agg = aggregate_by_test_file(ctx_lines)
    new = build_platform_map(agg, platform, ts, base_commit, repo_root)
    old, warning = load_map(map_path)
    if warning and not force and Path(map_path).is_file():
        raise SystemExit("refusing to overwrite corrupt map " + str(map_path)
                         + ": " + str(warning) + " (pass --force to rebuild)")
    merged = merge_maps(old, new)
    stats = {
        "db": str(Path(db_path).resolve()),
        "platform": platform,
        "platform_ts": ts,
        "base_commit": base_commit,
        "test_files": len(agg),
        "src_files": len({src for files in agg.values() for src in files}),
        "map": str(Path(map_path).resolve()),
        "old_map_warning": warning,
    }
    return merged, stats


def validate_map(path: str, repo_root: str | None = None, *, check_hashes: bool = True,
                 check_bases: bool | None = None) -> int:
    """Validate the committed map artifact in place; return its entry count.

    ``check_hashes=False`` skips per-test hash drift (left to sel.decide's
    hash-invalidation selection; the consumer guard path). ``check_bases``
    defaults to ``check_hashes``: ``--check`` (check_hashes=True) validates
    base_commit exists as a commit object in this repo (ancestry is NOT
    required: rebase is normal, D7/D9/D10), while the consumer guard
    (check_hashes=False) skips ALL base git I/O — base validity is owned by
    sel.decide's invalid_base_commits pre-check, so a stale base cannot flag
    ``map-invalid`` here and preempt its ``collect/base-invalid`` self-healing
    decision. An explicit check_bases overrides the default (self-test uses
    this to prove both modes regardless of the default).
    """
    if check_bases is None:
        check_bases = check_hashes
    data, warning = load_map(path)
    if warning or not Path(path).is_file():
        raise SystemExit("map missing or invalid: " + str(warning))
    if data.get("schema_version") != SCHEMA_VERSION: raise SystemExit("bad schema_version")
    need = {"platform_footprints", "platform_ts", "base_commit", "test_file_hash"}
    hexd = set("0123456789abcdef")
    root = str(Path(repo_root).resolve()) if repo_root else str(Path(".").resolve())
    mismatches = []
    bad_bases: list[tuple[str, str]] = []
    base_cache: dict[str, bool] = {}
    for tf, e in data["test_files"].items():
        ok = (isinstance(e, dict) and set(e) == need
              and isinstance(e["platform_footprints"], dict) and isinstance(e["platform_ts"], dict)
              and isinstance(e["base_commit"], str) and isinstance(e["test_file_hash"], str)
              and len(e["test_file_hash"]) == 64 and set(e["test_file_hash"]) <= hexd)
        if not ok:
            raise SystemExit("bad entry: " + str(tf))
        if check_hashes and hash_test_file(root, tf) != e["test_file_hash"]:
            mismatches.append(str(tf))
        if check_bases:
            base = e["base_commit"]
            if base not in base_cache:
                base_cache[base] = base_commit_valid(base, root)
            if not base_cache[base]:
                bad_bases.append((str(tf), base))
    if mismatches:
        raise SystemExit("map hash mismatch (stale/emptied test file): "
                         + ", ".join(mismatches[:20])
                         + (" ..." if len(mismatches) > 20 else ""))
    if bad_bases:
        raise SystemExit("map base_commit missing from this repo: "
                         + ", ".join(tf + "->" + base for tf, base in bad_bases[:20])
                         + (" ..." if len(bad_bases) > 20 else ""))
    count = len(data["test_files"])
    if count < MIN_MAP_ENTRIES:
        raise SystemExit("map has too few entries: " + str(count)
                         + " < " + str(MIN_MAP_ENTRIES))
    return count


def self_test() -> None:
    """Pure-function fixtures: schema, merge, hash, no-COVERAGE_FILE discipline."""
    # 1) hash detection (content hash of test file bytes; missing -> empty).
    fd, tpath = tempfile.mkstemp(prefix="s3_hash_", dir=tempfile.gettempdir())
    os.close(fd)
    try:
        Path(tpath).write_bytes(b"alpha")
        h1 = hash_test_file(str(Path(tpath).parent), Path(tpath).name)
        assert h1 == hashlib.sha256(b"alpha").hexdigest()
        Path(tpath).write_bytes(b"beta")
        assert hash_test_file(str(Path(tpath).parent), Path(tpath).name) != h1
    finally:
        Path(tpath).unlink(missing_ok=True)
    assert hash_test_file(tempfile.gettempdir(), "__s3_no_such_file__.py") == ""

    # 2) schema shape from a synthetic aggregate (no real coverage run).
    agg = {
        "tests/unit/test_a.py": {"C:/repo/src/a.py": [1, 2]},
        "tests/unit/test_b.py": {"C:/repo/src/b.py": [3]},
    }
    built = build_platform_map(agg, "win32", "2026-12-17T00:00:00Z", "aaa111", "C:/repo")
    assert built["schema_version"] == SCHEMA_VERSION
    e = built["test_files"]["tests/unit/test_a.py"]
    assert set(e) == {"platform_footprints", "platform_ts", "base_commit", "test_file_hash"}
    assert e["platform_footprints"]["win32"] == ["src/a.py"]
    assert e["platform_ts"]["win32"] == "2026-12-17T00:00:00Z"
    assert normalize_src_path(r"C:\repo\src\a.py", "C:/repo") == "src/a.py"
    assert normalize_src_path("D:/repo/src/a.py", "C:/repo") == "repo/src/a.py"
    assert normalize_src_path("src/a.py", "C:/repo") == "src/a.py"

    # 3) merge: union / ts-max / base-older / hash-conflict / other platform kept.
    def mk(fp: dict, ts: dict, base: str, digest: str) -> dict:
        return {"platform_footprints": fp, "platform_ts": ts,
                "base_commit": base, "test_file_hash": digest}

    old_map = {"schema_version": SCHEMA_VERSION, "test_files": {
        "tests/unit/test_a.py": mk({"win32": ["src/a.py", "src/b.py"]},
                                   {"win32": "2026-01-01T00:00:00Z"}, "old1", "h1"),
        "tests/unit/test_only_old.py": mk({"linux": ["src/z.py"]},
                                          {"linux": "2026-01-01T00:00:00Z"}, "old2", "h2"),
    }}
    new_map = {"schema_version": SCHEMA_VERSION, "test_files": {
        "tests/unit/test_a.py": mk({"win32": ["src/b.py", "src/c.py"]},
                                   {"win32": "2026-02-01T00:00:00Z"}, "new1", "h3"),
    }}
    merged = merge_maps(old_map, new_map)
    a = merged["test_files"]["tests/unit/test_a.py"]
    assert a["platform_footprints"]["win32"] == ["src/a.py", "src/b.py", "src/c.py"]
    assert a["platform_ts"]["win32"] == "2026-02-01T00:00:00Z"
    assert a["base_commit"] == "old1"           # older collection -> older base
    assert a["test_file_hash"] == "h3"          # conflict -> newer entry's hash
    assert merged["test_files"]["tests/unit/test_only_old.py"]["platform_footprints"] \
        == {"linux": ["src/z.py"]}              # other platform preserved
    # equal hash stays equal; inputs not mutated.
    eq = merge_maps(
        {"test_files": {"t.py": mk({"win32": ["x"]}, {"win32": "2026-01-01T00:00:00Z"}, "o", "same")}},
        {"test_files": {"t.py": mk({"win32": ["y"]}, {"win32": "2026-02-01T00:00:00Z"}, "n", "same")}},
    )
    assert eq["test_files"]["t.py"]["test_file_hash"] == "same"
    assert old_map["test_files"]["tests/unit/test_a.py"]["platform_footprints"]["win32"] \
        == ["src/a.py", "src/b.py"]

    # 3b) D6 core: one test file, win32 on one side + linux on the other.
    def one(tf, fp, ts, base="o", digest="h"):
        return {"test_files": {tf: mk(fp, ts, base, digest)}}
    c = merge_maps(one("t.py", {"win32": ["w"]}, {"win32": "2026-01-01T00:00:00Z"}),
                   one("t.py", {"linux": ["l"]}, {"linux": "2026-02-01T00:00:00Z"})) \
        ["test_files"]["t.py"]
    assert c["platform_footprints"] == {"win32": ["w"], "linux": ["l"]}
    assert c["platform_ts"] == {"win32": "2026-01-01T00:00:00Z", "linux": "2026-02-01T00:00:00Z"}
    # 3c) symmetric branches: old ts / old-hash-later / newer base / tie-break.
    r = merge_maps(one("r.py", {"win32": ["a"]}, {"win32": "2026-03-01T00:00:00Z"}, "bo", "d1"),
                   one("r.py", {"win32": ["b"]}, {"win32": "2026-01-01T00:00:00Z"}, "bn", "d2")) \
        ["test_files"]["r.py"]
    assert r["platform_ts"]["win32"] == "2026-03-01T00:00:00Z"  # old ts wins
    assert r["test_file_hash"] == "d1"                          # old hash (old later)
    e = lambda fp, ts, b: one("e.py", fp, ts, b)
    for ots, nts in (("2026-02-01T00:00:00Z", "2026-01-01T00:00:00Z"),
                     ("2026-01-01T00:00:00Z", "2026-01-01T00:00:00Z")):
        assert merge_maps(e({}, {"win32": ots}, "zzz"), e({}, {"win32": nts}, "aaa")) \
            ["test_files"]["e.py"]["base_commit"] == "aaa"
    # 3d) load_map fail-closed negatives -> empty map + warning; merge safe.
    td = tempfile.mkdtemp(prefix="s3_mapneg_", dir=tempfile.gettempdir())
    try:
        mp = Path(td) / "m.json"
        for text in (json.dumps({"schema_version": 2, "test_files": {}}), "{not json",
                     json.dumps({"schema_version": SCHEMA_VERSION, "test_files": []})):
            mp.write_text(text)
            m, w = load_map(str(mp))
            assert not m["test_files"] and w and merge_maps(m, new_map)["test_files"] == new_map["test_files"]
        m, w = load_map(str(Path(td) / "missing.json"))
        assert not m["test_files"] and w
    finally:
        for p in Path(td).glob("*"):
            p.unlink()
        Path(td).rmdir()
    # 4) no-COVERAGE_FILE discipline: reading cov leaves env untouched, and the
    #    source contains no assignment to that env key.
    fd2, dbpath = tempfile.mkstemp(prefix="s3_cov_", suffix=".sqlite",
                                   dir=tempfile.gettempdir())
    os.close(fd2)
    try:
        cx = sqlite3.connect(dbpath)
        cx.execute("CREATE TABLE context (id INTEGER PRIMARY KEY, context TEXT)")
        cx.execute("CREATE TABLE file (id INTEGER PRIMARY KEY, path TEXT)")
        cx.execute("CREATE TABLE arc (context_id INTEGER, file_id INTEGER, "
                   "fromno INTEGER, tono INTEGER)")
        cx.execute("INSERT INTO context VALUES (1, 't.py::test_a|run')")
        cx.execute("INSERT INTO file VALUES (1, 'C:/repo/src/a.py')")
        cx.execute("INSERT INTO arc VALUES (1, 1, 0, 7)")
        cx.commit()
        cx.close()
        before = dict(os.environ)
        _, ctx_lines = load_db(dbpath)
        assert dict(os.environ) == before, "load_db must not change the environment"
        assert ctx_lines == {"t.py::test_a|run": {"C:/repo/src/a.py": {7}}}
        mpath = str(Path(dbpath).with_name("s3_map_e2e.json"))
        collect_map(dbpath, tempfile.gettempdir(), mpath, platform="win32", ts="2026-01-01T00:00:00Z", base_commit="deadbeef")
        assert "COVERAGE_FILE" not in os.environ
        Path(mpath).unlink(missing_ok=True)
    finally:
        Path(dbpath).unlink(missing_ok=True)

    k, q, s = "COVERAGE_FILE", chr(34), chr(39)
    needles = [
        "os" + ".environ[" + q + k + q + "]", "os" + ".environ[" + s + k + s + "]",
        "environ[" + q + k + q + "]", "environ[" + s + k + s + "]", "os" + ".putenv",
        "setdefault(" + q + k + q, k + "]" + "=" + q,
        k + "']" + "=" + q, k + q + ":" + q, "env" + "={" + q, "env" + "={" + s,
    ]
    def guard(src: str) -> None:
        for needle in needles:
            assert needle not in src, "collector must not write COVERAGE_FILE: " + needle
    guard(Path(__file__).read_text(encoding="utf-8"))
    bad = "x = os" + ".environ[" + q + k + q + "] = " + s + "y" + s
    flagged = False
    try: guard(bad)
    except AssertionError: flagged = True
    assert flagged, "guard missed an injected COVERAGE_FILE write"

    # 5) discovery picks the largest merged cov, not a tiny nested DB.
    d = tempfile.mkdtemp(prefix="s3_root_", dir=tempfile.gettempdir())
    try:
        sub = Path(d) / "9a9f891a- test"
        sub.mkdir()
        (sub / "cov").write_bytes(b"x" * 10)
        big = Path(d) / "9a9f891a-full"
        big.mkdir()
        (big / "cov").write_bytes(b"x" * 1000)
        assert discover_cov(d) == str(big / "cov")
        deep = Path(d) / "deep_root/a/b"; deep.mkdir(parents=True)
        (deep / "cov").write_bytes(b"nested")
        assert discover_cov(str(Path(d) / "deep_root")) == str(deep / "cov")
        empty = Path(d) / "empty_root"; empty.mkdir()
        try:
            discover_cov(str(empty))
            raise AssertionError("empty root must exit")
        except SystemExit:
            pass
    finally:
        for p in Path(d).rglob("cov"):
            p.unlink()
        for p in sorted(Path(d).rglob("*"), reverse=True):
            if p.is_dir():
                p.rmdir()
        Path(d).rmdir()

    # 6) real-artifact drift: validate the tracked map against current test
    #    files. check_bases=False here: the tracked base is re-collected on the
    #    target HEAD at final verification; base validity is covered in (7).
    validate_map(DEFAULT_MAP_PATH, check_bases=False)

    # 7) F1: base_commit only needs to exist as a commit object in this repo
    #    when check_bases=True (explicit, independent of the None->check_hashes
    #    default). Rebase is normal (D7/D9/D10): an orphan commit object that is
    #    no longer an ancestor of HEAD is still ACCEPTED (git diff still yields
    #    a conservative superset window); only a missing object is rejected.
    #    check_bases=False skips ALL base git I/O (consumer guard: base
    #    validity is owned by sel.decide's invalid_base_commits).
    bdir = tempfile.mkdtemp(prefix="s3_base_", dir=tempfile.gettempdir())
    try:
        repo = str(Path(bdir))
        _git_out(repo, "init", "-q")
        _git_out(repo, "config", "user.email", "s3@test.local")
        _git_out(repo, "config", "user.name", "s3")
        (Path(repo) / "seed.txt").write_text("seed", encoding="utf-8")
        _git_out(repo, "add", "seed.txt")
        _git_out(repo, "commit", "-q", "-m", "base")
        real_base = _git_out(repo, "rev-parse", "HEAD")
        (Path(repo) / "seed.txt").write_text("seed2", encoding="utf-8")
        _git_out(repo, "commit", "-q", "-am", "second")
        # orphan: a real commit object that is NOT an ancestor of HEAD (the
        # post-rebase shape: object survives, ancestry does not).
        empty_tree = _git_in(repo, b"", "hash-object", "-t", "tree", "-w", "--stdin")
        orphan = _git_out(repo, "commit-tree", empty_tree, "-m", "orphan")
        mp = Path(bdir) / "base_map.json"

        def write_map(base: str) -> None:
            entries = {}
            for i in range(MIN_MAP_ENTRIES):
                tf = "tests/unit/test_%d.py" % i
                body = "body %d" % i
                p = Path(repo) / tf
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_text(body, encoding="utf-8")
                entries[tf] = {
                    "platform_footprints": {}, "platform_ts": {},
                    "base_commit": base,
                    "test_file_hash": hashlib.sha256(body.encode()).hexdigest(),
                }
            mp.write_text(json.dumps({"schema_version": SCHEMA_VERSION,
                                      "test_files": entries}), encoding="utf-8")

        # valid base accepted with base checking explicitly on and off.
        write_map(real_base)
        assert validate_map(str(mp), repo, check_bases=True) == MIN_MAP_ENTRIES
        assert validate_map(str(mp), repo, check_bases=False) == MIN_MAP_ENTRIES
        # orphan (exists, non-ancestor) is ACCEPTED with check_bases=True in
        # both hash modes: normal rebase keeps the object and git diff still
        # yields a conservative superset window (D7/D9/D10).
        for check_hashes in (True, False):
            write_map(orphan)
            assert validate_map(str(mp), repo, check_hashes=check_hashes,
                                check_bases=True) == MIN_MAP_ENTRIES, \
                "orphan base (object exists, non-ancestor) must be accepted"
        # never-exists base MUST be rejected with check_bases=True in both hash
        # modes (explicit, so base validation is proven regardless of the default).
        for check_hashes in (True, False):
            write_map("deadbeef" * 5)
            try:
                validate_map(str(mp), repo, check_hashes=check_hashes, check_bases=True)
                raise AssertionError("never-exists base must be rejected")
            except SystemExit as exc:
                assert "base_commit" in str(exc), "never-exists: " + str(exc)
        # check_bases=False skips all base git I/O: a missing base is accepted
        # (hashes still match), since decide() owns base/hash validity here.
        write_map("deadbeef" * 5)
        assert validate_map(str(mp), repo, check_bases=False) == MIN_MAP_ENTRIES
    finally:
        shutil.rmtree(bdir, ignore_errors=True)

    print("[ok] self-test passed")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--db", help="exact merged cov sqlite path")
    ap.add_argument("--instance-root", help="coverage instance root; discover <root>/*/cov")
    ap.add_argument("--repo", default=".", help="git repo root (default: cwd)")
    ap.add_argument("--map", default=DEFAULT_MAP_PATH, help="tracked mapping JSON to merge into / write")
    ap.add_argument("--platform", help="override platform tag (default: sys.platform)")
    ap.add_argument("--base-commit", help="override base commit (default: git HEAD)")
    ap.add_argument("--out", help="write result here (default: --map path)")
    ap.add_argument("--force", action="store_true", help="rebuild even if the tracked map is corrupt")
    ap.add_argument("--check", action="store_true", help="validate the tracked map without regenerating")
    ap.add_argument("--self-test", action="store_true", help="run pure-function self-test and exit")
    args = ap.parse_args(argv)

    if args.self_test:
        self_test()
        return 0
    if args.check:
        print("[ok] map valid: " + str(validate_map(args.map, args.repo)) + " entries")
        return 0
    if not args.db and not args.instance_root:
        ap.error("--db or --instance-root required unless --self-test")

    db = args.db or discover_cov(args.instance_root)
    merged, stats = collect_map(db, args.repo, args.map, args.platform,
                                None, args.base_commit, args.force)
    out = args.out or args.map
    target = Path(out)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(merged, indent=2, ensure_ascii=False) + "\n",
                      encoding="utf-8")
    stats["written"] = str(target.resolve())
    print(json.dumps(stats, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
