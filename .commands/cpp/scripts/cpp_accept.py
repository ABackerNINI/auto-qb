#!/usr/bin/env python3
"""commands run cpp.accept wrapper: src-cpp/tools/acceptance/run.py --env <env.json>."""
from __future__ import annotations

import argparse
import sys

from _common import CPP_DIR, child_env, ensure_env, parser_with_preset, run


def main(argv: list[str] | None = None) -> int:
    parser = parser_with_preset("Run real-machine acceptance recipe using env.json")
    parser.add_argument("remainder", nargs=argparse.REMAINDER)
    args = parser.parse_args(argv)
    env = ensure_env(args)
    env_path = CPP_DIR / "build" / args.preset / "env.json"
    script = CPP_DIR / "tools" / "acceptance" / "run.py"
    if not script.is_file():
        print(f"[FAIL] cpp.accept: 缺少 {script}", file=sys.stderr)
        return 1
    extra = args.remainder[1:] if args.remainder and args.remainder[0] == "--" else args.remainder
    cmd = [sys.executable, str(script), "--env", str(env_path), *extra]
    return run(cmd, cwd=CPP_DIR, env=child_env(env))


if __name__ == "__main__":
    raise SystemExit(main())
