r"""S4 test selector for plan 26-12-17-0154, revamped by 26-12-22-0138 (two-state).

This is the selector consumed by ``test.full`` (full_wrapper.py). It is a
pure-function module plus a CLI and a ``--self-test``. It never runs pytest and
never imports the collector's sqlite path; it only reads the git-tracked mapping
JSON at ``memory-bank/testing/test-selection-map.json`` (schema documented in
``scripts/collect_test_selection_map.py``).

DECISION MODES (two-state, 26-12-22-0138 D1)
--------------------------------------------
- ``full``      : run the whole ``tests`` tree WITH ``--cov-context=test``.
                  The coverage gate judges and the baseline slice is dropped
                  (S5). ``auto_collect`` marks that this round also refreshes
                  the map (fresh write, base_commit advanced to HEAD) after
                  pytest succeeds; the wrapper owns the collector call. The
                  sole exception is ``selection-not-enabled`` (poka-yoke,
                  selection off), which is a plain full with no collection.
                  Former ``collect`` branches (base-invalid / shared-test-infra
                  / stale-collection) and the selection-rate-degraded trigger
                  all land here — no separate collect mode.
- ``selective`` : run ONLY ``decision['selected']`` files, with ``--no-cov``
                  (a narrow collection must not be judged by the full-tree
                  coverage gate), and a loud declaration (D12). Never drops a
                  baseline slice.

POKA-YOKE (D13.4)
-----------------
Selection is OFF unless the caller explicitly opts in, via ``enabled=True`` or
the env var ``AUTO_QB_TEST_SELECTION=1`` or the CLI ``--enable`` flag. Bare
``pytest`` never imports this module, never sets the env var, so it always runs
full exactly as before; ``pyproject`` addopts are untouched. The task wrappers
are the only places that turn selection on. If anything is uncertain (corrupt
map, git failure, unparseable lastfailed), the selector fails CLOSED to a full
run.

D9 CHANGE WINDOW
----------------
The changed-file set is ``git diff --no-renames --name-only <base_commit>``
(base commit -> current WORKTREE, i.e. staged + unstaged + committed-since-base)
plus untracked files via ``git ls-files --others``. It is NOT HEAD~1. All
entries normally share one base_commit, so this is a single diff; if entries
carry different base_commits we conservatively UNION the per-base diffs. The
window grows monotonically as HEAD advances and is reset by periodic collection
(D9 / D3 fallback 4).

D6: a test file's footprint is the UNION of all its per-platform footprints;
intersecting against that union means neither platform's tests are skipped.

D3 FOUR FALLBACKS (26-12-22-0138: all funnel to ``full`` + auto-collect)
-----------------------------------------------------------------------
(1) last-run failed tests must rerun: nodeids in
    ``.pytest_cache/v/cache/lastfailed`` map to test files and are force-selected.
(2) map missing / corrupt / schema mismatch -> fail-closed FULL run.
(3) explicit ``--force`` -> FULL run (bypasses selection).
(4) the CURRENT platform's timestamp older than 7 days -> FULL run + collect;
    missing current-platform data -> force-include that test file (fail-closed,
    no global collect). Each platform's clock is independent (D6 / F3).

D4 SELECTION-RATE DEGENERATION (26-12-22-0138 D4)
--------------------------------------------------
If ``selected / len(universe) > SELECTION_RATE_THRESHOLD`` (0.60), selection
saves too little, so upgrade to ``full`` + auto-collect to reset the window.
The 7-day clock is now a backstop.

Self-test:  .venv/Scripts/python.exe scripts/test_selection.py --self-test
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

SCHEMA_VERSION = 1
DEFAULT_MAP_PATH = "memory-bank/testing/test-selection-map.json"
ENV_ENABLE = "AUTO_QB_TEST_SELECTION"
MAX_AGE_DAYS = 7
# D4 (26-12-22-0138): selection-rate degeneration trigger. If selected/universe
# exceeds this, selection saves too little -> upgrade to full + auto-collect.
SELECTION_RATE_THRESHOLD = 0.60
TS_FORMAT = "%Y-%m-%dT%H:%M:%SZ"
LASTFAILED_REL = ".pytest_cache/v/cache/lastfailed"

# F6: 改动共享测试基础设施/选择机制本身时, 映射无法自证不受影响 -> 全量兜底.
# 规范化 POSIX 相对路径; tests/**/conftest.py 由谓词单独识别.
SHARED_TEST_INFRA_PATHS = frozenset({
    "pyproject.toml",
    ".commands/test/config.toml",
    "scripts/test_selection.py",
    "scripts/collect_test_selection_map.py",
    "scripts/aggregate_test_context_lines.py",
    ".commands/test/scripts/full_wrapper.py",
})
# F4/F5: 足迹采集面(pyproject addopts 的 --cov 面): src/ 同时进覆盖率闸与足迹,
# src-cpp/tools/ 只进足迹(报告 omit 出闸门分母, 见 issue 26-12-30-1607-test-webui-parity-tool-selection-map-missing).
# 这些面下但不在任何 footprint 的文件(静态资源 / 数据文件 / import-only 模块)同样无法
# 自证覆盖范围, 此时不做全量轮, 但强制纳入全部已映射测试 (永不漏跑 D10).
FOOTPRINT_SURFACES = ("src/", "src-cpp/tools/")
UNMAPPED_SRC_REASON = "unmapped-src-fail-closed"


# --------------------------------------------------------------------------- #
# small pure helpers
# --------------------------------------------------------------------------- #
def current_platform() -> str:
    if sys.platform.startswith("win"):
        return "win32"
    if sys.platform.startswith("linux"):
        return "linux"
    return sys.platform


def normalize_path(path: str) -> str:
    """Absolute/relative path -> repo-relative POSIX-style path (best effort)."""
    p = str(path).replace("\\", "/")
    if len(p) >= 2 and p[1] == ":":
        p = p[2:].lstrip("/")
    return p


def hash_test_file(repo_root: str, test_file: str) -> str:
    """sha256 of a test file's bytes; '' when absent (fail-safe)."""
    p = Path(repo_root) / test_file
    if not p.is_file():
        return ""
    return hashlib.sha256(p.read_bytes()).hexdigest()


def parse_ts(value: object) -> datetime | None:
    """Parse an S3 timestamp (...Z) to an aware UTC datetime; None on bad input."""
    if not isinstance(value, str) or not value:
        return None
    try:
        return datetime.strptime(value, TS_FORMAT).replace(tzinfo=timezone.utc)
    except ValueError:
        try:
            dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            return dt.astimezone(timezone.utc)
        except ValueError:
            return None


def is_stale_ts(value: object, now: datetime | None = None) -> bool:
    """True when a platform ts is missing/unparseable or older than 7 days.

    Missing/unparseable is treated as stale on purpose: it upgrades to a
    collection round (always safe), never to a silent skip.
    """
    now = now or datetime.now(timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    ts = parse_ts(value)
    if ts is None:
        return True
    return (now - ts) > timedelta(days=MAX_AGE_DAYS)


def union_footprint(entry: dict) -> set[str]:
    """D6: union of every platform's footprint for one test-file entry."""
    out: set[str] = set()
    footprints = entry.get("platform_footprints") if isinstance(entry, dict) else None
    if isinstance(footprints, dict):
        for files in footprints.values():
            if isinstance(files, (list, tuple, set)):
                out.update(normalize_path(f) for f in files)
    return out


def is_shared_test_infra(path: str) -> bool:
    """F6: tests/ 下任意 conftest.py 或显式清单中的选择机制文件."""
    p = normalize_path(path)
    if p.startswith("tests/") and p.rsplit("/", 1)[-1] == "conftest.py":
        return True
    return p in SHARED_TEST_INFRA_PATHS


# --------------------------------------------------------------------------- #
# map + lastfailed loading (fail-closed)
# --------------------------------------------------------------------------- #
def validate_entries(map_data: dict) -> list[str]:
    """F2: every entry must be a complete dict; return malformed file keys.

    A partly-corrupt map (e.g. a null entry, or a non-dict platform_ts) must
    never be half-selected: such an entry is invisible to _select_from_window
    yet counted as 'known', so it is silently skipped (under-run, D10). Any
    malformed entry forces a fail-closed FULL run (D3 fallback 2).
    """
    entries = map_data.get("test_files") if isinstance(map_data, dict) else None
    if not isinstance(entries, dict):
        return []
    bad: list[str] = []
    for tf, entry in entries.items():
        ok = (
            isinstance(entry, dict)
            and isinstance(entry.get("platform_footprints"), dict)
            and isinstance(entry.get("platform_ts"), dict)
            and isinstance(entry.get("base_commit"), str)
            and isinstance(entry.get("test_file_hash"), str)
        )
        if not ok:
            bad.append(str(tf))
    return sorted(bad)


def load_map(path: str) -> tuple[dict, str | None]:
    """Read the tracked map; corrupt/schema/entry-mismatch -> empty map + warning."""
    p = Path(path)
    if not p.is_file():
        return {"schema_version": SCHEMA_VERSION, "test_files": {}}, "map file not found"
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
        if (not isinstance(data, dict)
                or data.get("schema_version") != SCHEMA_VERSION
                or not isinstance(data.get("test_files"), dict)):
            raise ValueError("schema mismatch")
        bad = validate_entries(data)
        if bad:
            return ({"schema_version": SCHEMA_VERSION, "test_files": {}},
                    "invalid map entries: " + ", ".join(bad[:5]))
        return data, None
    except Exception as exc:  # noqa: BLE001 - fail-closed
        return {"schema_version": SCHEMA_VERSION, "test_files": {}}, str(exc)


def load_lastfailed_test_files(path: str) -> set[str] | None:
    """Nodeids in lastfailed -> test-file paths; None means CORRUPT (fail-closed).

    A missing file means "no recorded failures" -> empty set. A present but
    unparseable file returns None so decide() fails closed to a full run.
    """
    p = Path(path)
    if not p.is_file():
        return set()
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return None
    if not isinstance(data, dict):
        return None
    out: set[str] = set()
    for nodeid in data:
        if not isinstance(nodeid, str):
            continue
        head = nodeid.split("::", 1)[0].strip()
        if head:
            out.add(normalize_path(head))
    return out


def base_commits_of(map_data: dict) -> list[str]:
    """Distinct non-empty base_commits across entries, sorted (D9 union)."""
    entries = (map_data or {}).get("test_files") or {}
    bases = {
        e.get("base_commit")
        for e in entries.values()
        if isinstance(e, dict) and isinstance(e.get("base_commit"), str) and e.get("base_commit")
    }
    if not bases:
        raise RuntimeError("map has no usable base_commit")
    return sorted(bases)


# --------------------------------------------------------------------------- #
# D9 change window: base_commit -> current worktree
# --------------------------------------------------------------------------- #
def _git_lines(cmd: list[str], repo_root: str) -> list[str]:
    out = subprocess.run(cmd, cwd=repo_root, capture_output=True, text=True,
                         encoding="utf-8", errors="replace")
    if out.returncode != 0:
        raise RuntimeError(" ".join(cmd) + " -> " + (out.stderr or "rc=" + str(out.returncode)))
    return out.stdout.splitlines()


def git_changed_files(repo_root: str, base_commits: list[str]) -> set[str]:
    """Union of diffs from each base commit to the CURRENT worktree (D9).

    Includes staged/unstaged/committed-since-base changes plus untracked files.
    ``--no-renames`` keeps both old and new paths visible; core.quotepath=off
    keeps non-ASCII paths literal so they still intersect the footprint.
    """
    changed: set[str] = set()
    for base in base_commits:
        lines = _git_lines(
            ["git", "-c", "core.quotepath=off", "diff", "--no-renames",
             "--name-only", base, "--"], repo_root,
        )
        changed.update(normalize_path(line) for line in lines if line)
    untracked = _git_lines(
        ["git", "-c", "core.quotepath=off", "ls-files", "--others",
         "--exclude-standard"], repo_root,
    )
    changed.update(normalize_path(line) for line in untracked if line)
    return changed


def _git_ok(cmd: list[str], repo_root: str) -> bool:
    """True only when git exits 0; any error (bad object / non-repo) is False."""
    try:
        out = subprocess.run(cmd, cwd=repo_root, capture_output=True, text=True,
                             encoding="utf-8", errors="replace")
        return out.returncode == 0
    except Exception:  # noqa: BLE001 - absent/broken git => invalid base (fail closed)
        return False


def invalid_base_commits(repo_root: str, bases: list[str]) -> list[str]:
    """F1: bases whose commit object is missing from this repo.

    Rebase is normal (D7/D9/D10): after a normal rebase the old base object
    usually survives in the object DB while no longer being an ancestor of
    HEAD, and ``git diff <base> --`` still yields a conservative superset
    window (never misses). Only a genuinely missing object (never existed /
    GC'd after history rewrite) cannot form a D9 window, so decide() fails
    closed toward a COLLECTION round (never a silent skip, never a selective
    decision).
    """
    return [
        base for base in bases
        if not _git_ok(["git", "cat-file", "-e", base + "^{commit}"], repo_root)
    ]


def collect_universe(repo_root: str) -> set[str]:
    """All pytest test files under tests/ (repo-relative POSIX), for fail-closed."""
    tests_dir = Path(repo_root) / "tests"
    if not tests_dir.is_dir():
        return set()
    return {
        normalize_path(p.relative_to(repo_root).as_posix())
        for p in tests_dir.rglob("test_*.py")
    }


# --------------------------------------------------------------------------- #
# the decision
# --------------------------------------------------------------------------- #
def full_with(reason: str, changed: set[str] | None = None, **extra) -> dict:
    """Build a fail-closed FULL decision (26-12-22-0138: full ⊇ collect).

    All full rounds carry ``--cov-context=test`` and set ``auto_collect=True``
    so the wrapper refreshes the map after pytest succeeds — except the
    poka-yoke ``selection-not-enabled`` round, which is a plain full with no
    collection. No directive is emitted: collection is automatic, not manual.
    """
    d = {
        "mode": "full",
        "enabled": False,
        "force": reason == "force",
        "reason": reason,
        "selected": [],
        "skipped": [],
        "skipped_count": 0,
        "changed": sorted(changed or []),
        "directive": "",
        # D2: full ⊇ collect; the wrapper runs the collector when True.
        "auto_collect": reason != "selection-not-enabled",
        # F9: assertable flag. True only on a selective round, which must
        # never produce/land a baseline slice (it is not authoritative).
        "drop_baseline_slice": False,
    }
    d.update(extra)
    return d


def _select_from_window(map_data: dict, repo_root: str, changed: set[str],
                        *, lastfailed_path: str | None,
                        universe: list[str] | set[str] | None,
                        force_select: set[str] | None = None,
                        force_all_reason: str | None = None) -> dict:
    lf = load_lastfailed_test_files(lastfailed_path) if lastfailed_path else set()
    if lf is None:
        return full_with("lastfailed-corrupt", changed)
    # F3/D6: entries with no data for the CURRENT platform are force-included
    # per-file (fail-closed) rather than dragging the whole run into a collect
    # round. Normalize once so callers may pass raw map keys.
    force_select = {normalize_path(t) for t in (force_select or set())}
    entries = map_data["test_files"]
    selected: list[str] = []
    skipped: list[str] = []
    missing: list[str] = []
    unmapped: list[str] = []
    reasons: dict[str, list[str]] = {}
    for tf in sorted(entries):
        entry = entries[tf]
        if not isinstance(entry, dict):
            continue
        tf_norm = normalize_path(tf)
        why: list[str] = []
        # F4/F5: 映射无法证明某个 src 改动的覆盖范围时, 所有已映射测试一律纳入.
        if force_all_reason:
            why.append(force_all_reason)
        if union_footprint(entry) & changed:
            why.append("footprint")
        if tf_norm in changed:
            why.append("self-changed")
        cur = hash_test_file(repo_root, tf)
        if not cur:
            missing.append(tf)  # deleted from disk: nothing to run
            continue
        if cur != entry.get("test_file_hash", ""):
            why.append("hash-mismatch")
        if tf_norm in lf:
            why.append("last-failed")
        if tf_norm in force_select:
            why.append("missing-current-platform-ts")
        if why:
            selected.append(tf)
            reasons[tf] = why
        else:
            skipped.append(tf)
    # Fail-closed: a test file with no footprint in the map cannot be proven
    # unaffected, so include it (D10 / S2 note about uncovered files).
    if universe is not None:
        # F2: 'known' must be built ONLY from valid entries, otherwise a
        # malformed entry's test file is neither selected nor fail-closed.
        known = {
            normalize_path(t) for t, e in entries.items() if isinstance(e, dict)
        } | set(selected)
        for tf in sorted(universe):
            tf_norm = normalize_path(tf)
            if tf_norm not in known and tf_norm not in missing:
                selected.append(tf)
                unmapped.append(tf)
                reasons[tf] = ["no-footprint-fail-closed"]
    return {
        "mode": "selective",
        "enabled": True,
        "force": False,
        "reason": "footprint-window",
        "force_all_reason": force_all_reason,
        "selected": selected,
        "skipped": skipped,
        "skipped_count": len(skipped),
        "total_mapped": len(entries),
        "changed": sorted(changed),
        "last_failed": sorted(lf),
        "unmapped_included": unmapped,
        "missing": missing,
        "reasons": reasons,
        "directive": "",
        # F9: selective round never lands a baseline slice.
        "drop_baseline_slice": True,
    }


def decide(
    map_data: dict,
    repo_root: str,
    *,
    enabled: bool | None = None,
    force: bool = False,
    now: datetime | None = None,
    platform: str | None = None,
    changed_override: list[str] | set[str] | None = None,
    lastfailed_path: str | None = None,
    universe: list[str] | set[str] | None = None,
    map_warning: str | None = None,
    rate_threshold: float = SELECTION_RATE_THRESHOLD,
) -> dict:
    """Compute the selection decision. Pure w.r.t. injected inputs; git I/O is
    performed only when ``changed_override`` is None. Always fails closed on
    uncertainty. ``platform`` overrides ``current_platform()`` for deterministic
    trials (e.g. simulating a win32-only map on linux).
    """
    if enabled is None:
        enabled = os.environ.get(ENV_ENABLE) == "1"

    # Poka-yoke + fallbacks 2/3 fail closed to a FULL run.
    if not enabled:
        return full_with("selection-not-enabled")
    if force:
        return full_with("force")
    if map_warning:
        return full_with("map-invalid", warning=map_warning)
    if (not isinstance(map_data, dict)
            or map_data.get("schema_version") != SCHEMA_VERSION
            or not isinstance(map_data.get("test_files"), dict)):
        return full_with("map-schema-mismatch")
    if not map_data["test_files"]:
        return full_with("map-empty")

    # F2: reject any malformed entry up front. A partly-corrupt map must never
    # be half-selected: a non-dict entry is silently skipped by the selector
    # yet counted as 'known', so its test file is neither run nor fail-closed.
    bad_entries = validate_entries(map_data)
    if bad_entries:
        return full_with(
            "map-invalid",
            warning="invalid map entries: " + ", ".join(bad_entries[:5]),
        )

    # D9 window (override only used by deterministic trials / self-test).
    if changed_override is not None:
        changed = {normalize_path(c) for c in changed_override}
    else:
        # F1: a base whose commit object is missing from this repo cannot form
        # a diff window. Pre-check BEFORE git_changed_files so the specific
        # invalid-base case upgrades to a COLLECTION round with a directive
        # instead of being pinned in full/git-diff-failed forever. A surviving
        # non-ancestor base (post-rebase) is fine: the diff still yields a
        # conservative superset window. Any other git error still falls through
        # to full_with('git-diff-failed').
        try:
            bases = base_commits_of(map_data)
            invalid = invalid_base_commits(repo_root, bases)
        except Exception as exc:  # noqa: BLE001 - fail closed
            return full_with("git-diff-failed", error=str(exc))
        if invalid:
            # D1 (26-12-22-0138): full ⊇ collect; auto-collect refreshes the map
            # with a valid base after pytest succeeds. No manual directive.
            return full_with("base-invalid", base_invalid=invalid)
        try:
            changed = git_changed_files(repo_root, bases)
        except Exception as exc:  # noqa: BLE001 - fail closed
            return full_with("git-diff-failed", error=str(exc))

    # F6: 共享测试基础设施/选择机制本身变了, 映射无法自证不受影响.
    # 26-12-22-0138 D1: full ⊇ collect, 走 full + auto_collect, 跑完自动重采并前移
    # base, 不再静默钉死也不再需要人工指令. 放在平台过期检查之前: 无条件走采集.
    if any(is_shared_test_infra(p) for p in changed):
        return full_with("shared-test-infra", changed)

    # F4/F5: 足迹采集面(src/ 与 src-cpp/tools/)下但不在任何 entry footprint 里的改动
    # (静态资源 / 数据文件 / 仅 import 时执行的模块), 映射证明不了哪些测试覆盖它 ->
    # 不做全量轮, 但强制纳入全部映射测试; 已知足迹路径仍走原有的选择性子集, 不扩大范围.
    known_src: set[str] = set()
    for entry in map_data["test_files"].values():
        known_src.update(union_footprint(entry))
    force_all_reason = (
        UNMAPPED_SRC_REASON
        if any(p.startswith(FOOTPRINT_SURFACES) and p not in known_src for p in changed)
        else None
    )

    # D3 fallback 4 + F3/D6: ONLY the CURRENT platform's clock governs
    # freshness; another platform's ts must never couple this platform into a
    # collect round (each platform collects independently, 互不代跑).
    #   - current-platform ts expired/unparseable -> collect round (D3 intact);
    #   - NO current-platform data at all -> do NOT globally upgrade; instead
    #     force-include that test file in the selective result (fail-closed:
    #     run it, never skip it).
    # Footprints of ALL platforms are still unioned downstream (D6).
    cur_platform = platform or current_platform()
    stale: list[str] = []
    force_select: set[str] = set()
    now = now or datetime.now(timezone.utc)
    for tf, entry in map_data["test_files"].items():
        pts = entry.get("platform_ts")
        if not isinstance(pts, dict):  # defensive; validate_entries already guards
            continue
        if cur_platform not in pts:
            force_select.add(tf)
            continue
        if is_stale_ts(pts.get(cur_platform), now):
            stale.append(cur_platform + ":<current-platform>")
    if stale:
        # 26-12-22-0138 D1: full ⊇ collect; 7-day clock is now a backstop to
        # the selection-rate degeneration trigger, both land in full+auto_collect.
        return full_with("stale-collection", changed, stale=sorted(set(stale)))

    decision = _select_from_window(
        map_data, repo_root, changed,
        lastfailed_path=lastfailed_path, universe=universe,
        force_select=force_select, force_all_reason=force_all_reason,
    )
    # D4 (26-12-22-0138): selection-rate degeneration trigger. If the selective
    # subset is too large to save meaningful time, upgrade to full + auto-collect
    # so the window resets on the next round. Requires a universe to measure.
    if universe is not None and decision["mode"] == "selective":
        denom = len({normalize_path(t) for t in universe})
        if denom:
            rate = len(decision["selected"]) / denom
            if rate > rate_threshold:
                return full_with("selection-rate-degraded", changed,
                                 selected_rate=round(rate, 4))
    return decision


# --------------------------------------------------------------------------- #
# D12 loud declaration + pytest target/flags derived from the decision
# --------------------------------------------------------------------------- #
def loud_line(decision: dict) -> str:
    """One-line declaration of round semantics (printed by both wrappers)."""
    mode = decision.get("mode")
    if mode == "selective":
        # F9: the "no baseline slice on a selective round" behavior is an
        # assertable decision flag, not just a printed slogan.
        no_slice = decision.get("drop_baseline_slice", True)
        tail = ", 不落切片、不当基线" if no_slice else ""
        return (
            "[test-selection] 选择化子集跑(跳过 "
            + str(decision.get("skipped_count", 0))
            + " 文件)" + tail
        )
    if mode == "full":
        if not decision.get("auto_collect"):
            return "[test-selection] 全量轮(跳过选择, 不采集): " + str(decision.get("reason", ""))
        return (
            "[test-selection] 全量采集轮(全量+contexts, 判覆盖率闸并落基线切片): "
            + str(decision.get("reason", "")) + " [自动采集并前移 base]"
        )
    return ""


def print_decision(decision: dict) -> None:
    """Print the loud line, a short summary, and any collection directive."""
    print(loud_line(decision))
    print(
        "[test-selection] mode={mode} reason={reason} changed={nchanged} "
        "selected={nsel} skipped={nskip}".format(
            mode=decision.get("mode"),
            reason=decision.get("reason"),
            nchanged=len(decision.get("changed", [])),
            nsel=len(decision.get("selected", [])),
            nskip=decision.get("skipped_count", 0),
        )
    )
    directive = decision.get("directive")
    if directive:
        print(directive)


def pytest_args_for(decision: dict) -> list[str]:
    """Extra pytest flags implied by the decision (callers append as needed)."""
    if decision.get("mode") == "selective":
        # Narrow collection would falsely trip the full-tree coverage gate.
        return ["--no-cov"]
    if decision.get("mode") == "full" and decision.get("auto_collect", False):
        # full ⊇ collect: every auto-collect full round emits contexts so the
        # collector can refresh footprints after pytest succeeds. The sole
        # exception is selection-not-enabled (poka-yoke plain full).
        return ["--cov-context=test"]
    return []


def target_for(decision: dict) -> list[str]:
    """pytest positional target: selective -> file list, else full ``tests``."""
    if decision.get("mode") == "selective":
        return list(decision.get("selected", []))
    return ["tests"]


# --------------------------------------------------------------------------- #
# --self-test : 7 named required checks + extra fail-closed checks
# --------------------------------------------------------------------------- #
# F5: checks live behind a registry. self_test() asserts EXACTLY 7 required
# checks are registered, so deleting any one of them turns the gate red.
TEST_NOW = datetime(2026, 12, 17, 12, 0, tzinfo=timezone.utc)
TEST_PLATFORM = "win32"  # deterministic: entries below carry win32 ts
FRESH_TS = "2026-12-17T00:00:00Z"


def _git(repo: str, *args: str) -> str:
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


def _mk_entry(fp: dict, ts: dict, base: str, digest: str) -> dict:
    return {
        "platform_footprints": fp,
        "platform_ts": ts,
        "base_commit": base,
        "test_file_hash": digest,
    }


def _check_window() -> None:
    # (1) D9 window: base -> worktree, NOT HEAD~1.
    gdir = tempfile.mkdtemp(prefix="s4_window_", dir=tempfile.gettempdir())
    try:
        repo = str(Path(gdir))
        _git(repo, "init", "-q")
        _git(repo, "config", "user.email", "s4@test.local")
        _git(repo, "config", "user.name", "s4")
        (Path(repo) / "x.txt").write_text("base", encoding="utf-8")
        _git(repo, "add", "x.txt")
        _git(repo, "commit", "-q", "-m", "base")
        base = _git(repo, "rev-parse", "HEAD")
        (Path(repo) / "y.txt").write_text("y", encoding="utf-8")
        _git(repo, "add", "y.txt")
        _git(repo, "commit", "-q", "-m", "commit y")
        head_only = git_changed_files(repo, [_git(repo, "rev-parse", "HEAD~1")])
        # uncommitted modification + untracked file = current worktree state
        (Path(repo) / "x.txt").write_text("base2", encoding="utf-8")
        (Path(repo) / "z.txt").write_text("z", encoding="utf-8")
        window = git_changed_files(repo, [base])
        assert head_only == {"y.txt"}, "HEAD~1 window must be exactly the last commit"
        assert {"x.txt", "y.txt", "z.txt"} <= window, (
            "base->worktree window must include committed, unstaged and untracked: " + str(window)
        )
        assert window != head_only, "window must NOT be HEAD~1-only"
    finally:
        shutil.rmtree(gdir, ignore_errors=True)


def _check_union() -> None:
    # (2) D6 platform union: a linux-only change must still select the test.
    udir = tempfile.mkdtemp(prefix="s4_union_", dir=tempfile.gettempdir())
    try:
        utf = "tests/unit/test_dual.py"
        up = Path(udir) / utf
        up.parent.mkdir(parents=True)
        up.write_text("dual", encoding="utf-8")
        udigest = hashlib.sha256(b"dual").hexdigest()
        dual = _mk_entry(
            {"win32": ["src/w.py"], "linux": ["src/l.py"]},
            {"win32": FRESH_TS, "linux": FRESH_TS},
            "base", udigest,
        )
        assert union_footprint(dual) == {"src/w.py", "src/l.py"}
        m = {"schema_version": SCHEMA_VERSION, "test_files": {utf: dual}}
        d = decide(m, udir, enabled=True, now=TEST_NOW, platform=TEST_PLATFORM,
                   changed_override=["src/l.py"])
        assert utf in d["selected"], "linux-only change must select via union"
        assert d["mode"] == "selective"
        d2 = decide(m, udir, enabled=True, now=TEST_NOW, platform=TEST_PLATFORM,
                    changed_override=["README.md"])
        assert d2["skipped"] == [utf], "unrelated change must skip"
    finally:
        shutil.rmtree(udir, ignore_errors=True)


def _check_hash() -> None:
    # (3) hash invalidation must run (negative: matching hash is skipped).
    hdir = tempfile.mkdtemp(prefix="s4_hash_", dir=tempfile.gettempdir())
    try:
        tf = "tests/unit/test_hash.py"
        p = Path(hdir) / tf
        p.parent.mkdir(parents=True)
        p.write_text("original", encoding="utf-8")
        good = hashlib.sha256(b"original").hexdigest()
        he = _mk_entry({"win32": ["src/a.py"]}, {"win32": FRESH_TS}, "base", good)
        hm = {"schema_version": SCHEMA_VERSION, "test_files": {tf: he}}
        same = decide(hm, hdir, enabled=True, now=TEST_NOW, platform=TEST_PLATFORM,
                      changed_override=[])
        assert same["skipped"] == [tf], "matching hash with no changed file must skip"
        p.write_text("edited", encoding="utf-8")
        diff = decide(hm, hdir, enabled=True, now=TEST_NOW, platform=TEST_PLATFORM,
                      changed_override=[])
        assert tf in diff["selected"], "changed test-file hash must force a rerun"
        assert "hash-mismatch" in diff["reasons"][tf]
    finally:
        shutil.rmtree(hdir, ignore_errors=True)


def _check_force() -> None:
    # (4) --force -> full (negative: same inputs without force are selective).
    fe = _mk_entry({"win32": []}, {"win32": FRESH_TS}, "base", "x")
    fm = {"schema_version": SCHEMA_VERSION, "test_files": {"tests/unit/test_f.py": fe}}
    forced = decide(fm, tempfile.gettempdir(), enabled=True, force=True, now=TEST_NOW,
                    platform=TEST_PLATFORM, changed_override=[])
    assert forced["mode"] == "full" and forced["force"] is True, "--force must bypass selection"
    not_forced = decide(fm, tempfile.gettempdir(), enabled=True, now=TEST_NOW,
                        platform=TEST_PLATFORM, changed_override=[])
    assert not_forced["mode"] == "selective", "without --force selection must engage"


def _check_lastfailed() -> None:
    # (5) fallback 1: last-failed test must rerun (negative: without it -> skip).
    ldir = tempfile.mkdtemp(prefix="s4_lastf_", dir=tempfile.gettempdir())
    try:
        tf = "tests/unit/test_lf.py"
        p = Path(ldir) / tf
        p.parent.mkdir(parents=True)
        p.write_text("body", encoding="utf-8")
        digest = hashlib.sha256(b"body").hexdigest()
        le = _mk_entry({"win32": ["src/untouched.py"]}, {"win32": FRESH_TS}, "base", digest)
        lm = {"schema_version": SCHEMA_VERSION, "test_files": {tf: le}}
        lf_path = Path(ldir) / "lastfailed.json"
        lf_path.write_text(json.dumps({tf + "::test_a": True}), encoding="utf-8")
        with_fail = decide(lm, ldir, enabled=True, now=TEST_NOW, platform=TEST_PLATFORM,
                           changed_override=[], lastfailed_path=str(lf_path))
        assert tf in with_fail["selected"], "last-failed test must rerun with untouched footprint"
        assert "last-failed" in with_fail["reasons"][tf]
        without_fail = decide(lm, ldir, enabled=True, now=TEST_NOW, platform=TEST_PLATFORM,
                              changed_override=[])
        assert without_fail["skipped"] == [tf], "same test must skip when it did not fail"
    finally:
        shutil.rmtree(ldir, ignore_errors=True)


def _check_stale() -> None:
    # (6) fallback 4: 7-day stale -> full + auto_collect (negative: fresh -> selective).
    old = "2026-12-09T00:00:00Z"  # 8 days before TEST_NOW
    se = _mk_entry({"win32": []}, {"win32": old}, "base", "x")
    sm = {"schema_version": SCHEMA_VERSION, "test_files": {"tests/unit/test_s.py": se}}
    stale = decide(sm, tempfile.gettempdir(), enabled=True, now=TEST_NOW,
                   platform=TEST_PLATFORM, changed_override=[])
    assert stale["mode"] == "full" and stale["reason"] == "stale-collection", stale
    assert stale["auto_collect"] is True and not stale["directive"], stale
    assert "--cov-context=test" in pytest_args_for(stale), stale
    fresh = decide({"schema_version": SCHEMA_VERSION, "test_files": {"t": _mk_entry(
        {"win32": []}, {"win32": "2026-12-16T23:59:59Z"}, "base", "x")}},
        tempfile.gettempdir(), enabled=True, now=TEST_NOW, platform=TEST_PLATFORM,
        changed_override=[])
    assert fresh["mode"] == "selective", "fresh timestamps must not upgrade to full"


def _check_decl() -> None:
    # (7) D12 loud-declaration assertion (negative: full round has no such line).
    sel = {"mode": "selective", "skipped_count": 3, "reason": "footprint-window",
           "changed": [], "selected": [], "drop_baseline_slice": True}
    line = loud_line(sel)
    assert "选择化子集跑" in line and "跳过 3 文件" in line
    assert "不落切片" in line and "不当基线" in line
    assert "--no-cov" in pytest_args_for(sel), "selective round must disable coverage gate"
    # F9: the flag is assertable, not just a slogan.
    assert sel["drop_baseline_slice"] is True
    assert full_with("force")["drop_baseline_slice"] is False
    full_line = loud_line({"mode": "full", "reason": "force", "auto_collect": True})
    assert "选择化子集跑" not in full_line, "full round must not emit selective declaration"
    assert "自动采集" in full_line, "auto-collect full must declare collection"
    assert "--no-cov" not in pytest_args_for({"mode": "full", "auto_collect": True})
    assert "--cov-context=test" in pytest_args_for({"mode": "full", "auto_collect": True})
    assert pytest_args_for({"mode": "full", "reason": "selection-not-enabled",
                            "auto_collect": False}) == [], "poka-yoke plain full must not collect"
    plain_line = loud_line({"mode": "full", "reason": "selection-not-enabled",
                            "auto_collect": False})
    assert "不采集" in plain_line and "全量+contexts" not in plain_line, plain_line
    # 三处缺省口径一致: full 决策缺 auto_collect 键时按 False(不采集)处理。
    assert pytest_args_for({"mode": "full", "reason": "selection-not-enabled"}) == []
    assert "不采集" in loud_line({"mode": "full", "reason": "selection-not-enabled"})


def _check_current_platform_gate() -> None:
    # F3/D6: a win32-only map evaluated as linux has NO linux footprint data;
    # per plan direction it is force-included per file (fail-closed run), NOT a
    # global collect round. An unparseable CURRENT-platform ts still collects.
    gdir = tempfile.mkdtemp(prefix="s4_curplat_", dir=tempfile.gettempdir())
    try:
        tf = "tests/unit/test_g.py"
        p = Path(gdir) / tf
        p.parent.mkdir(parents=True)
        p.write_text("body", encoding="utf-8")
        digest = hashlib.sha256(b"body").hexdigest()
        entry = _mk_entry({"win32": ["src/w.py"]}, {"win32": FRESH_TS}, "base", digest)
        m = {"schema_version": SCHEMA_VERSION, "test_files": {tf: entry}}
        d = decide(m, gdir, enabled=True, now=TEST_NOW, platform="linux", changed_override=[])
        assert d["mode"] == "selective", "missing current-platform ts must not force global collect"
        assert tf in d["selected"], "missing current-platform ts must fail-closed include the file"
        assert "missing-current-platform-ts" in d["reasons"][tf]
        bad = _mk_entry({"win32": []}, {"linux": "not-a-timestamp"}, "base", digest)
        m2 = {"schema_version": SCHEMA_VERSION, "test_files": {tf: bad}}
        d2 = decide(m2, gdir, enabled=True, now=TEST_NOW, platform="linux", changed_override=[])
        assert d2["mode"] == "full" and d2["reason"] == "stale-collection", \
            "unparseable current-platform ts must fail closed to full + auto_collect"
        assert d2["auto_collect"] is True
    finally:
        shutil.rmtree(gdir, ignore_errors=True)


def _check_universe_fail_closed() -> None:
    # F6: universe= path (used in production) force-includes unmapped tests.
    udir = tempfile.mkdtemp(prefix="s4_universe_", dir=tempfile.gettempdir())
    try:
        mapped = "tests/unit/test_mapped.py"
        unmapped = "tests/unit/test_unmapped.py"
        (Path(udir) / mapped).parent.mkdir(parents=True)
        (Path(udir) / mapped).write_text("mapped", encoding="utf-8")
        (Path(udir) / unmapped).write_text("unmapped", encoding="utf-8")
        digest = hashlib.sha256(b"mapped").hexdigest()
        # mapped test is selected via its footprint (src/hit.py changed), so
        # the universe loop must NOT add it a second time.
        entry = _mk_entry({"win32": ["src/hit.py"]}, {"win32": FRESH_TS}, "base", digest)
        m = {"schema_version": SCHEMA_VERSION, "test_files": {mapped: entry}}
        # rate_threshold=1.01 isolates the universe fail-closed behavior from
        # the D4 degeneration trigger (2/2 selected would otherwise upgrade to full).
        d = decide(m, udir, enabled=True, now=TEST_NOW, platform=TEST_PLATFORM,
                   changed_override=["src/hit.py"], universe=[mapped, unmapped],
                   rate_threshold=1.01)
        assert unmapped in d["selected"], "unmapped test in universe must be force-included"
        assert "no-footprint-fail-closed" in d["reasons"][unmapped]
        assert d["selected"].count(mapped) == 1, "mapped test must not be duplicated"
        assert mapped not in d["unmapped_included"], "mapped test is not 'unmapped'"
        d2 = decide(m, udir, enabled=True, now=TEST_NOW, platform=TEST_PLATFORM,
                    changed_override=["src/hit.py"])
        assert unmapped not in d2["selected"], "without universe unmapped test is not selected"
        assert d["drop_baseline_slice"] is True
    finally:
        shutil.rmtree(udir, ignore_errors=True)


def _check_shared_infra_and_unmapped_src() -> None:
    # F4/F5/F6: 共享测试基础设施改动 -> full + auto_collect(全量+contexts+自动采集); src/ 下无 footprint 的改动 ->
    # 选择性但强制纳入全部映射测试; 已知 src 路径仍只跑原有子集 (防过度扩大).
    fdir = tempfile.mkdtemp(prefix="s4_f456_", dir=tempfile.gettempdir())
    try:
        tf1 = "tests/unit/test_a.py"
        tf2 = "tests/unit/test_b.py"
        for tf in (tf1, tf2):
            p = Path(fdir) / tf
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(tf, encoding="utf-8")
        en1 = _mk_entry({"win32": ["src/known.py"]}, {"win32": FRESH_TS}, "base",
                        hashlib.sha256(tf1.encode()).hexdigest())
        en2 = _mk_entry({"win32": ["src/other.py", "src-cpp/tools/tool.py"]}, {"win32": FRESH_TS}, "base",
                        hashlib.sha256(tf2.encode()).hexdigest())
        m = {"schema_version": SCHEMA_VERSION, "test_files": {tf1: en1, tf2: en2}}

        def run(path: str) -> dict:
            return decide(m, fdir, enabled=True, now=TEST_NOW, platform=TEST_PLATFORM,
                          changed_override=[path])

        # (a) shared infra / selection machinery -> full/shared-test-infra + auto_collect.
        # 26-12-22-0138 D1/D2: full ⊇ collect; auto-collect refreshes & advances base
        # after pytest succeeds, no manual directive, pin is releasable automatically.
        for path in sorted(SHARED_TEST_INFRA_PATHS) + [
            "tests/conftest.py", "tests/unit/conftest.py", "tests/real/conftest.py",
        ]:
            d = run(path)
            assert d["mode"] == "full" and d["reason"] == "shared-test-infra", (path, d)
            assert d["selected"] == [] and d["changed"] == [path], (path, d)
            assert d["auto_collect"] is True and not d["directive"], (path, d)
            assert "--cov-context=test" in pytest_args_for(d), (path, d)

        # (b) unmapped src / src-cpp/tools (incl. static asset / data file / import-only
        # module) -> selective, all mapped selected, skipped==0, reason recorded per entry.
        for path in ("src/auto_qb/config/schema/fields.py", "src/new_mod.py",
                     "src/auto_qb/webui/static/app.js",
                     "src-cpp/tools/webui_parity_allowlist.json"):
            d = run(path)
            assert d["mode"] == "selective", (path, d)
            assert d["force_all_reason"] == UNMAPPED_SRC_REASON, (path, d)
            assert d["skipped_count"] == 0 and d["skipped"] == [], (path, d)
            assert sorted(d["selected"]) == sorted([tf1, tf2]), (path, d)
            for tf in (tf1, tf2):
                assert UNMAPPED_SRC_REASON in d["reasons"][tf], (path, d)

        # (c) known footprint (src/ and src-cpp/tools/) -> unchanged selective subset
        # (no over-broad force).
        d = run("src/known.py")
        assert d["mode"] == "selective" and d["force_all_reason"] is None, d
        assert d["selected"] == [tf1] and d["skipped"] == [tf2], d
        assert d["reasons"][tf1] == ["footprint"], d
        d = run("src-cpp/tools/tool.py")
        assert d["mode"] == "selective" and d["force_all_reason"] is None, d
        assert d["selected"] == [tf2] and d["skipped"] == [tf1], d
        assert d["reasons"][tf2] == ["footprint"], d

        # (d) non-src unrelated change -> no forcing at all.
        d = run("README.md")
        assert d["selected"] == [] and d["skipped_count"] == 2, d
    finally:
        shutil.rmtree(fdir, ignore_errors=True)


def _check_fail_closed_table() -> None:
    # F10: table-driven fail-closed guards.
    good = _mk_entry({"win32": []}, {"win32": FRESH_TS}, "base", "x")
    good_map = {"schema_version": SCHEMA_VERSION, "test_files": {"t": good}}
    lfdir = tempfile.mkdtemp(prefix="s4_badlf_", dir=tempfile.gettempdir())
    try:
        lf_path = Path(lfdir) / "lastfailed.json"
        lf_path.write_text("{not json", encoding="utf-8")
        bad_ts = _mk_entry({"win32": []}, [], "base", "x")  # platform_ts not a dict
        bad_map = {"schema_version": SCHEMA_VERSION, "test_files": {"t": bad_ts}}
        cases = [
            ("malformed-lastfailed", good_map, {"lastfailed_path": str(lf_path)},
             "full", "lastfailed-corrupt"),
            ("map-warning", good_map, {"map_warning": "map file not found"},
             "full", "map-invalid"),
            ("platform_ts-not-dict", bad_map, {}, "full", "map-invalid"),
            ("partial-platform_ts", good_map, {"platform": "linux"},
             "selective", "footprint-window"),  # F3: no global collect; per-file fail-closed
        ]
        for label, m, extra, want_mode, want_reason in cases:
            kw = {"platform": TEST_PLATFORM}
            kw.update(extra)
            d = decide(m, tempfile.gettempdir(), enabled=True, now=TEST_NOW,
                       changed_override=[], **kw)
            assert d["mode"] == want_mode, label + " mode: " + str(d)
            assert d["reason"] == want_reason, label + " reason: " + str(d)
    finally:
        shutil.rmtree(lfdir, ignore_errors=True)


def _check_base_commits_union() -> None:
    # F10: differing base_commits must UNION, not pick one (D9).
    e1 = _mk_entry({}, {"win32": FRESH_TS}, "aaa", "x")
    e2 = _mk_entry({}, {"win32": FRESH_TS}, "bbb", "x")
    m = {"schema_version": SCHEMA_VERSION, "test_files": {"a": e1, "b": e2}}
    assert base_commits_of(m) == ["aaa", "bbb"]


def _check_invalid_base() -> None:
    # F1: only a base_commit whose object is missing from this repo must fail
    # closed toward a COLLECTION round with a directive — never
    # full/git-diff-failed. A surviving non-ancestor object (normal rebase,
    # D7/D9/D10) still computes the window as usual.
    gdir = tempfile.mkdtemp(prefix="s4_base_", dir=tempfile.gettempdir())
    try:
        repo = str(Path(gdir))
        _git(repo, "init", "-q")
        _git(repo, "config", "user.email", "s4@test.local")
        _git(repo, "config", "user.name", "s4")
        (Path(repo) / "seed.txt").write_text("seed", encoding="utf-8")
        tf = "tests/unit/test_base.py"
        p = Path(repo) / tf
        p.parent.mkdir(parents=True)
        p.write_text("body", encoding="utf-8")
        digest = hashlib.sha256(b"body").hexdigest()
        (Path(repo) / "src").mkdir()
        (Path(repo) / "src" / "a.py").write_text("a", encoding="utf-8")
        _git(repo, "add", "seed.txt", tf, "src/a.py")
        _git(repo, "commit", "-q", "-m", "base")
        real_base = _git(repo, "rev-parse", "HEAD")
        base_tree = _git(repo, "rev-parse", "HEAD^{tree}")
        # second commit touches ONLY src/a.py, so the test file itself is never
        # in the window (self-changed must not be what selects it).
        (Path(repo) / "src" / "a.py").write_text("a2", encoding="utf-8")
        _git(repo, "commit", "-q", "-am", "second")
        # orphan: a real commit object (tree == base tree) that is NOT an
        # ancestor of HEAD — the post-rebase shape: object survives, ancestry
        # does not.
        orphan = _git(repo, "commit-tree", base_tree, "-m", "orphan")

        def decide_with_base(base: str) -> dict:
            e = _mk_entry({"win32": ["src/a.py"]}, {"win32": FRESH_TS}, base, digest)
            m = {"schema_version": SCHEMA_VERSION, "test_files": {tf: e}}
            # No changed_override -> real git window path where the pre-check runs.
            return decide(m, repo, enabled=True, now=TEST_NOW, platform=TEST_PLATFORM)

        # (a) never-exists base (random 40-hex sha) -> fail closed to full + auto_collect.
        d1 = decide_with_base("deadbeef" * 5)
        assert d1["mode"] == "full" and d1["reason"] == "base-invalid", str(d1)
        assert d1["auto_collect"] is True and not d1["directive"], d1
        assert "--cov-context=test" in pytest_args_for(d1), d1
        assert not d1["selected"], "invalid base must never yield a selective decision"
        # (b) rebase 常态: 对象还在就照常算窗口(多跑方向), 不升级采集轮.
        #     The orphan object exists locally though it is not an ancestor of
        #     HEAD; git diff orphan->worktree widens the window and still
        #     selects the test whose footprint (src/a.py) intersects it.
        d2 = decide_with_base(orphan)
        assert d2["mode"] == "selective", str(d2)
        assert d2["reason"] == "footprint-window", str(d2)
        assert "src/a.py" in d2["changed"], d2["changed"]
        assert d2["reasons"].get(tf) == ["footprint"], d2["reasons"].get(tf)
        assert tf in d2["selected"], "intersecting test must still be selected"
        # (c) valid ancestor base -> window is computed, selection proceeds.
        d3 = decide_with_base(real_base)
        assert d3["mode"] == "selective", str(d3)
    finally:
        shutil.rmtree(gdir, ignore_errors=True)


def _check_cross_platform_stale() -> None:
    # F3/D6: only the CURRENT platform's ts governs freshness; other platforms'
    # ts must not couple this platform into a collect round (互不代跑).
    cdir = tempfile.mkdtemp(prefix="s4_xplat_", dir=tempfile.gettempdir())
    try:
        tf = "tests/unit/test_xplat.py"
        p = Path(cdir) / tf
        p.parent.mkdir(parents=True)
        p.write_text("body", encoding="utf-8")
        digest = hashlib.sha256(b"body").hexdigest()
        old = "2026-12-09T00:00:00Z"  # 8 days before TEST_NOW

        def mk(fp: dict, ts: dict) -> dict:
            return {"schema_version": SCHEMA_VERSION,
                    "test_files": {tf: _mk_entry(fp, ts, "base", digest)}}

        def run(m: dict, plat: str) -> dict:
            return decide(m, cdir, enabled=True, now=TEST_NOW,
                          platform=plat, changed_override=[])

        # (i) win32-only FRESH entry evaluated on linux -> include the file,
        # never a global collect (missing current-platform data).
        d1 = run(mk({"win32": ["src/w.py"]}, {"win32": FRESH_TS}), "linux")
        assert d1["mode"] == "selective", "win32-only fresh entry must not collect on linux"
        assert tf in d1["selected"], "missing current-platform data must fail-closed include the file"
        assert "missing-current-platform-ts" in d1["reasons"][tf]
        # (ii) both platforms fresh -> selective on either platform.
        both = mk({"win32": ["src/w.py"], "linux": ["src/l.py"]},
                  {"win32": FRESH_TS, "linux": FRESH_TS})
        for plat in ("win32", "linux"):
            assert run(both, plat)["mode"] == "selective", plat + " fresh ts must not collect"
        # (ii-b) OTHER platform expired but CURRENT fresh -> still selective.
        other_old = mk({"win32": ["src/w.py"], "linux": ["src/l.py"]},
                       {"win32": old, "linux": FRESH_TS})
        assert run(other_old, "linux")["mode"] == "selective", \
            "another platform's expired ts must not couple linux into collect"
        # (iii) CURRENT platform ts expired -> full + auto_collect (D3 fallback intact).
        cur_old = mk({"win32": ["src/w.py"], "linux": ["src/l.py"]},
                     {"win32": FRESH_TS, "linux": old})
        d3 = run(cur_old, "linux")
        assert d3["mode"] == "full" and d3["reason"] == "stale-collection", \
            "expired current-platform ts must still upgrade to full + auto_collect"
        assert d3["auto_collect"] is True
    finally:
        shutil.rmtree(cdir, ignore_errors=True)


def _check_selection_rate_degraded() -> None:
    # D4 (26-12-22-0138): selected/universe > threshold -> full + auto_collect;
    # below threshold stays selective (negative). Requires universe.
    rdir = tempfile.mkdtemp(prefix="s4_rate_", dir=tempfile.gettempdir())
    try:
        hit = "tests/unit/test_hit.py"
        idle = "tests/unit/test_idle.py"
        for tf in (hit, idle):
            p = Path(rdir) / tf
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(tf, encoding="utf-8")
        he = _mk_entry({"win32": ["src/hit.py"]}, {"win32": FRESH_TS}, "base",
                       hashlib.sha256(hit.encode()).hexdigest())
        ie = _mk_entry({"win32": ["src/other.py"]}, {"win32": FRESH_TS}, "base",
                       hashlib.sha256(idle.encode()).hexdigest())
        m = {"schema_version": SCHEMA_VERSION, "test_files": {hit: he, idle: ie}}
        universe = [hit, idle]
        # 1/2 selected = 0.5: below 0.60 -> selective.
        low = decide(m, rdir, enabled=True, now=TEST_NOW, platform=TEST_PLATFORM,
                     changed_override=["src/hit.py"], universe=universe,
                     rate_threshold=0.60)
        assert low["mode"] == "selective", low
        # 1/2 selected = 0.5 > 0.40 -> full + auto_collect.
        high = decide(m, rdir, enabled=True, now=TEST_NOW, platform=TEST_PLATFORM,
                      changed_override=["src/hit.py"], universe=universe,
                      rate_threshold=0.40)
        assert high["mode"] == "full" and high["reason"] == "selection-rate-degraded", high
        assert high["auto_collect"] is True and high["selected_rate"] == 0.5, high
        assert "--cov-context=test" in pytest_args_for(high)
        # no universe -> no degeneration trigger (selective unchanged).
        no_uni = decide(m, rdir, enabled=True, now=TEST_NOW, platform=TEST_PLATFORM,
                        changed_override=["src/hit.py"], rate_threshold=0.40)
        assert no_uni["mode"] == "selective", no_uni
    finally:
        shutil.rmtree(rdir, ignore_errors=True)


def _check_bonus() -> None:
    # fail-closed on schema mismatch / disabled env (poka-yoke).
    corrupt = decide({"schema_version": 999, "test_files": {}}, tempfile.gettempdir(),
                     enabled=True)
    assert corrupt["mode"] == "full", "schema mismatch must fail closed to full"
    os.environ.pop(ENV_ENABLE, None)
    se = _mk_entry({"win32": []}, {"win32": FRESH_TS}, "base", "x")
    sm = {"schema_version": SCHEMA_VERSION, "test_files": {"t": se}}
    disabled = decide(sm, tempfile.gettempdir(), changed_override=[])
    assert disabled["mode"] == "full", "unset env gate must default to full (poka-yoke)"


REQUIRED_CHECKS = [
    ("D9 window", _check_window),
    ("D6 platform union", _check_union),
    ("hash invalidation", _check_hash),
    ("force bypass", _check_force),
    ("lastfailed rerun", _check_lastfailed),
    ("7-day stale", _check_stale),
    ("D12 loud declaration", _check_decl),
]
EXTRA_CHECKS = [
    ("shared-infra / unmapped-src fail-closed (F4/F5/F6)",
     _check_shared_infra_and_unmapped_src),
    ("current-platform gate (F1)", _check_current_platform_gate),
    ("universe fail-closed (F6)", _check_universe_fail_closed),
    ("fail-closed table (F10)", _check_fail_closed_table),
    ("base_commits union (F10)", _check_base_commits_union),
    ("invalid base fail-closed (F1)", _check_invalid_base),
    ("cross-platform stale (F3)", _check_cross_platform_stale),
    ("selection-rate degraded (D4)", _check_selection_rate_degraded),
]


def self_test() -> None:
    assert len(REQUIRED_CHECKS) == 7, (
        "exactly 7 required selector checks must be registered (F5)"
    )
    for _name, check in REQUIRED_CHECKS + EXTRA_CHECKS:
        check()
    _check_bonus()
    print("[ok] self-test passed (7 required + fail-closed/poka-yoke + F1/F3/F4/F5/F6/F10/D4 extras)")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--repo", default=".", help="git repo root (default: cwd)")
    ap.add_argument("--map", default=DEFAULT_MAP_PATH, help="tracked mapping JSON")
    ap.add_argument("--enable", action="store_true",
                    help="explicit gate: enable selection (env " + ENV_ENABLE + "=1 also works)")
    ap.add_argument("--force", action="store_true", help="fail-closed full run; bypass selection")
    ap.add_argument("--changed-file", action="append", default=[],
                    help="override changed set (for trials); repeatable")
    ap.add_argument("--lastfailed", default=None,
                    help="lastfailed JSON (default: <repo>/" + LASTFAILED_REL + ")")
    ap.add_argument("--now", default=None, help="ISO timestamp for deterministic 7-day check")
    ap.add_argument("--json", action="store_true", help="emit decision as JSON")
    ap.add_argument("--self-test", action="store_true", help="run pure-function self-test and exit")
    args = ap.parse_args(argv)

    if args.self_test:
        self_test()
        return 0

    repo_root = str(Path(args.repo).resolve())
    enabled = args.enable or os.environ.get(ENV_ENABLE) == "1"
    map_data, warning = load_map(str(Path(repo_root) / args.map))
    lastfailed = args.lastfailed or str(Path(repo_root) / LASTFAILED_REL)
    now = parse_ts(args.now) if args.now else None
    decision = decide(
        map_data, repo_root, enabled=enabled, force=args.force, now=now,
        changed_override=(args.changed_file or None),
        lastfailed_path=lastfailed, map_warning=warning,
    )
    if args.json:
        print(json.dumps(decision, ensure_ascii=False, indent=2))
    else:
        print_decision(decision)
    return 0


if __name__ == "__main__":
    sys.exit(main())
