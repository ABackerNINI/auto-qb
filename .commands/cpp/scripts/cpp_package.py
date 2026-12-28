#!/usr/bin/env python3
"""commands run cpp.package wrapper: src-cpp/tools/package.py --env <env.json>."""
from __future__ import annotations

import sys
from pathlib import Path

from _common import CPP_DIR, child_env, ensure_env, parse_with_passthrough, parser_with_preset, run


def main(argv: list[str] | None = None) -> int:
    parser = parser_with_preset("Build self-contained deployment zip using env.json")
    args, extra = parse_with_passthrough(parser, argv)
    env = ensure_env(args)
    env_path = CPP_DIR / "build" / args.preset / "env.json"
    script = CPP_DIR / "tools" / "package.py"
    if not script.is_file():
        print(f"[FAIL] cpp.package: 缺少 {script}", file=sys.stderr)
        return 1
    cmd = [sys.executable, str(script), "--env", str(env_path), *extra]
    return run(cmd, cwd=CPP_DIR, env=child_env(env))


if __name__ == "__main__":
    raise SystemExit(main())
