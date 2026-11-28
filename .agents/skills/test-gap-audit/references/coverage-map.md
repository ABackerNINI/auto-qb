# coverage_map.py Usage

When to read this: you are running the bundled coverage matcher during a test gap audit and need its flags, matching behavior, or the manual fallback.

## Invocation

- The script lives at `scripts/coverage_map.py` inside this skill's own directory, which varies by host. Use `python` if `python3` is not on PATH.
- `python <skill-dir>/scripts/coverage_map.py` -- text summary of the current repository.
- `--top N` -- rows per section (default 25; `--top 40` shows more unmatched files).
- `--format json` -- machine-readable output, to filter the results yourself.
- `--repo ../other` -- map a different repository (default `.`).
- `--no-git-root` -- treat `--repo` literally instead of expanding to the enclosing git repository root.

The script is read-only, standard library only, writes nothing, and runs no tests.

## What it does

Detects the test framework and naming convention, then matches every source file against the tests by name, mirrored path, and what the test files actually import, and returns the unmatched files ranked with risk keywords plus test files that have cases but almost no assertions.

The SKILL.md carries the reporting rule for heuristic matches: treat an unmatched file as a lead, and confirm before reporting it as `P0` or `P1`.

## Manual fallback

If the script is unavailable, compare production/source areas against test directories and test naming conventions manually to find untested or weakly tested portions of the repo.
