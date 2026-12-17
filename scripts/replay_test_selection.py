r"""S2 benefit replay: selection rate over a recent window of first-parent commits.

Consumes the S1 aggregate artifact ``s1_footprint.json`` produced by
``scripts/aggregate_test_context_lines.py`` (test-file -> {src_file_abs -> [lines]}).
The footprint of a test file is the SET of touched src files (line numbers are
unused for file-level selection); those absolute Windows paths are normalized
to repo-relative POSIX paths so they can intersect ``git diff --name-only``.

Replay model (documented simplification, per plan section 3.2/3.3 and S2 brief):
  selected(T) = (footprint(T) & changed_files) or (T in changed_files)
  rate(commit) = len(selected) / len(footprint)
Not modeled: the 7-day clock, the 4 fallbacks, and fail-closed for the 106
unit test files / 40 real test files that carry no S1 footprint. The universe
is the 265 footprint (unit) test files. No arc parsing is reimplemented; this
script only reads the already-aggregated S1 JSON.

Pure functions are unit-testable via --self-test with in-memory fixtures (no
real git, no filesystem footprint needed).
"""
from __future__ import annotations

import argparse
import json
import os
import statistics
import subprocess
import sys
import tempfile
from collections.abc import Iterable
from pathlib import Path

DEFAULT_THRESHOLD = 0.60
WINDOW = 40


def normalize_repo_path(path: str, repo_root: str | None = None) -> str:
    """Absolute or relative path -> repo-relative POSIX path (best effort)."""
    p = path.replace("\\", "/")
    if repo_root:
        rr = repo_root.replace("\\", "/").rstrip("/")
        if p.startswith(rr + "/"):
            p = p[len(rr) + 1:]
        elif p == rr:
            return ""
    # Drop a leftover Windows drive letter ("C:/...") if repo_root was not given.
    if len(p) >= 3 and p[1] == ":" and p[2] == "/":
        p = p[3:]
    return p


def load_footprint(path: str, repo_root: str | None = None) -> dict[str, frozenset[str]]:
    """S1 aggregate JSON -> {test_file: frozenset(repo-relative src files)}."""
    with open(path, encoding="utf-8") as fh:
        raw = json.load(fh)
    return {
        tf: frozenset(normalize_repo_path(src, repo_root) for src in files)
        for tf, files in raw.items()
    }


def normalize_changed(changed: Iterable[str], repo_root: str | None = None) -> set[str]:
    """Normalize a git diff --name-only set to repo-relative POSIX paths."""
    return {normalize_repo_path(c, repo_root) for c in changed}


def select_test_files(footprint: dict[str, frozenset[str]], changed_files: set[str]) -> set[str]:
    """Core replay rule: footprint intersects changed set, or the test file changed."""
    return {
        tf for tf, fp in footprint.items()
        if (fp & changed_files) or tf in changed_files
    }


def selection_rate(footprint: dict[str, frozenset[str]], changed_files: set[str]) -> float:
    if not footprint:
        return 0.0
    return len(select_test_files(footprint, changed_files)) / len(footprint)


def distribution(rates: list[float]) -> dict:
    ordered = sorted(rates)
    return {
        "count": len(ordered),
        "min": ordered[0] if ordered else 0.0,
        "median": statistics.median(ordered) if ordered else 0.0,
        "mean": statistics.fmean(ordered) if ordered else 0.0,
        "max": ordered[-1] if ordered else 0.0,
    }


def verdict(median: float, threshold: float = DEFAULT_THRESHOLD) -> str:
    """Plan gate: median <= 60% -> go; > 60% -> stop and re-evaluate."""
    return "go" if median <= threshold else "stop"


def git_window(repo: str, n: int) -> list[str]:
    """Newest-first list of n first-parent commit hashes ending at HEAD."""
    out = subprocess.run(
        ["git", "rev-list", "--first-parent", f"-{n}", "HEAD"],
        cwd=repo, capture_output=True, text=True, encoding="utf-8", errors="replace", check=True,
    )
    return out.stdout.split()


def git_has_parent(repo: str, commit: str) -> bool:
    """True if the commit has at least one parent (root/shallow boundary -> False)."""
    out = subprocess.run(
        ["git", "rev-list", "--parents", "-n", "1", commit],
        cwd=repo, capture_output=True, text=True, encoding="utf-8", errors="replace", check=True,
    )
    return len(out.stdout.split()) > 1


def git_changed_files(repo: str, commit: str) -> set[str]:
    """First-parent diff for a commit; parentless commits use diff-tree --root.

    --no-renames keeps both old and new paths of a rename visible (default rename
    detection would hide the footprint's old path); core.quotepath=off keeps
    non-ASCII paths literal so they still intersect the footprint.
    """
    if git_has_parent(repo, commit):
        cmd = ["git", "-c", "core.quotepath=off", "diff", "--no-renames",
               "--name-only", f"{commit}^", commit]
    else:
        cmd = ["git", "-c", "core.quotepath=off", "diff-tree", "--root",
               "--no-renames", "--name-only", commit]
    out = subprocess.run(
        cmd, cwd=repo, capture_output=True, text=True, encoding="utf-8", errors="replace", check=True,
    )
    return set(out.stdout.splitlines())


def git_subject(repo: str, commit: str) -> str:
    out = subprocess.run(
        ["git", "show", "-s", "--format=%s", commit],
        cwd=repo, capture_output=True, text=True, encoding="utf-8", errors="replace", check=True,
    )
    return out.stdout.strip()


def find_footprint(explicit: str | None) -> str:
    if explicit:
        return explicit
    for cand in (
        os.path.join(tempfile.gettempdir(), "s1_footprint.json"),
        "/tmp/s1_footprint.json",
    ):
        if os.path.exists(cand):
            return cand
    raise SystemExit(
        "--footprint required; s1_footprint.json not found in temp dir "
        "(regenerate via the S1 aggregation command in the S1 evidence)"
    )


def run_replay(footprint_path: str, repo: str, n: int, threshold: float) -> dict:
    repo_root = os.path.abspath(repo)
    fp = load_footprint(footprint_path, repo_root=repo_root)
    commits = git_window(repo, n)
    per_commit = []
    rates: list[float] = []
    for c in commits:
        changed = normalize_changed(git_changed_files(repo, c), repo_root=repo_root)
        selected = select_test_files(fp, changed)
        rate = selection_rate(fp, changed)
        rates.append(rate)
        per_commit.append({
            "commit": c,
            "subject": git_subject(repo, c),
            "changed_files": len(changed),
            "selected": len(selected),
            "total": len(fp),
            "rate": round(rate, 6),
        })
    dist = distribution(rates)
    return {
        "repo": repo,
        "footprint": os.path.abspath(footprint_path),
        "footprint_test_files": len(fp),
        "range": {
            "newest": commits[0] if commits else "",
            "oldest": commits[-1] if commits else "",
            "count": len(commits),
        },
        "threshold": threshold,
        "verdict": verdict(dist["median"], threshold),
        "distribution": dist,
        "MEDIAN": round(dist["median"], 6),
        "commits": per_commit,
    }


def self_test() -> None:
    footprint: dict[str, frozenset[str]] = {
        "tests/unit/test_a.py": frozenset({"src/a.py", "src/b.py"}),
        "tests/unit/test_b.py": frozenset({"src/b.py", "src/c.py"}),
        "tests/unit/test_c.py": frozenset({"src/z.py"}),
    }
    assert select_test_files(footprint, {"src/a.py"}) == {"tests/unit/test_a.py"}
    assert abs(selection_rate(footprint, {"src/a.py"}) - 1 / 3) < 1e-9
    assert select_test_files(footprint, {"src/b.py"}) == {
        "tests/unit/test_a.py", "tests/unit/test_b.py"}
    assert abs(selection_rate(footprint, {"src/b.py"}) - 2 / 3) < 1e-9
    assert select_test_files(footprint, {"tests/unit/test_c.py"}) == {
        "tests/unit/test_c.py"}
    assert select_test_files(footprint, {"README.md"}) == set()
    assert select_test_files(footprint, {"src/a.py", "tests/unit/test_b.py"}) == {
        "tests/unit/test_a.py", "tests/unit/test_b.py"}
    assert normalize_repo_path("C:\\repo\\src\\a.py", "C:\\repo") == "src/a.py"
    assert normalize_repo_path("src\\a.py") == "src/a.py"
    dist = distribution([1 / 3, 2 / 3, 1 / 3, 0.0, 2 / 3])
    assert dist["count"] == 5 and abs(dist["median"] - 1 / 3) < 1e-9
    assert abs(dist["min"]) < 1e-9 and abs(dist["max"] - 2 / 3) < 1e-9
    assert verdict(0.60) == "go"
    assert verdict(0.60 - 1e-9) == "go"
    assert verdict(0.60 + 1e-9) == "stop"
    assert verdict(dist["median"]) == "go"
    print("[ok] self-test passed")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--footprint", help="S1 aggregate JSON (default: auto-detect in temp dir)")
    ap.add_argument("--repo", default=".", help="git repo root (default: cwd)")
    ap.add_argument("--commits", type=int, default=WINDOW, help="first-parent window size")
    ap.add_argument("--threshold", type=float, default=DEFAULT_THRESHOLD)
    ap.add_argument("--self-test", action="store_true", help="run pure-function self-test and exit")
    ap.add_argument("--out", help="write JSON report here (default: stdout only)")
    args = ap.parse_args(argv)

    if args.self_test:
        self_test()
        return 0

    fp_path = find_footprint(args.footprint)
    report = run_replay(fp_path, args.repo, args.commits, args.threshold)
    blob = json.dumps(report, ensure_ascii=False, indent=2)
    print(blob)
    if args.out:
        Path(args.out).write_text(blob + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
