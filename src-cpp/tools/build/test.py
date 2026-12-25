#!/usr/bin/env python3
"""Run full CTest suite for the discovered C++ preset with injected PATH."""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import doctor  # noqa: E402
import configure  # noqa: E402

CPP_DIR = doctor.CPP_DIR


def main(argv: list[str] | None = None) -> int:
    doctor.configure_stdio()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--preset", default=doctor.default_preset())
    parser.add_argument("remainder", nargs=argparse.REMAINDER)
    args = parser.parse_args(argv)
    rc = doctor.main(["--preset", args.preset, "--check"])
    if rc != 0:
        return rc
    env = json.loads((CPP_DIR / "build" / args.preset / "env.json").read_text(encoding="utf-8"))
    ctest_dir = Path(str(env["cmake"])).parent
    ctest = str(ctest_dir / ("ctest.exe" if env["os"] == "windows" else "ctest"))
    if not Path(ctest).is_file():
        ctest = "ctest"
    extra = args.remainder[1:] if args.remainder and args.remainder[0] == "--" else args.remainder
    cmd = [ctest, "--preset", args.preset, "--output-on-failure", *extra]
    child = configure.injected_env(env)
    installed = str(env["installed_bin"])
    if installed not in child["PATH"].split(os.pathsep):
        child["PATH"] = installed + os.pathsep + child["PATH"]
    print(f"[cpp.test] $ {' '.join(cmd)}", flush=True)
    return subprocess.run(cmd, cwd=str(CPP_DIR), env=child, check=False).returncode


if __name__ == "__main__":
    raise SystemExit(main())
