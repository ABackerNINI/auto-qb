# docs_drift.py Usage

When to read this: you are running the bundled docs drift checker during a docs sync audit and need what it checks, its flags, or its caveats.

## Invocation

- The script lives at `scripts/docs_drift.py` inside this skill's own directory, which varies by host. Use `python` if `python3` is not on PATH.
- `python <skill-dir>/scripts/docs_drift.py --top 30` -- text summary of drift findings (`--top N` caps findings shown, default 30).
- `--format json` -- machine-readable output, to filter the results yourself.
- `--check-paths` -- also check backticked paths against the filesystem. Off by default: on real repos most such references are ambiguous (a path a doc tells you to create, or one an archived report described at the time), and the noise buries the unambiguous findings. Markdown links are always checked.
- `--repo <path>` -- audit a different directory (default `.`); `--no-git-root` treats `--repo` literally instead of expanding to the enclosing git repository root.

The script is read-only, standard library only, and writes nothing. Its core checks target claims with a definite answer: documented `npm run` scripts and `make` targets against the ones that exist, relative Markdown links against the filesystem, and environment variable names in both directions between docs and code. It also emits staleness findings (a doc's last commit vs. the code it describes) and always checks fenced-block `./scripts/...` command paths; only backticked paths need `--check-paths`.

## Caveats

- It flags a documented setting that is read only inside a module nothing imports -- config that reads as working but cannot take effect. Confirm the module really is unreachable before reporting it: the check uses name matching and cannot see dynamic imports.
- Reporting rules live in SKILL.md: treat output as leads, not findings, and never let the script's name matching stand in for your own confirmation.

## Manual fallback

If the script is unavailable, compare documented commands, relative links, and environment variable names against the code manually, area by area.
