#!/usr/bin/env python3
"""Default C++ gate: doctor + configure + build + ctest + golden + dep guard + version smoke.

Does NOT include real-machine performance acceptance (cpp.accept) nor release
packaging (cpp.package); the 5000-seed / webui 501 blockers stay untouched.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import doctor  # noqa: E402
import configure  # noqa: E402

CPP_DIR = doctor.CPP_DIR
ROOT = doctor.ROOT
GOLDEN = CPP_DIR / "tools" / "verify_golden.py"
DEP_GUARD = CPP_DIR / "cmake" / "check_dependencies.py"
PY_INIT = ROOT / "src" / "auto_qb" / "__init__.py"


def run_step(label: str, cmd: list[str], *, cwd: Path, env: dict[str, str] | None = None) -> int:
    print(f"[cpp.verify] >>> {label}: {' '.join(cmd)}", flush=True)
    proc = subprocess.run(cmd, cwd=str(cwd), env=env, check=False)
    if proc.returncode != 0:
        print(f"[FAIL] {label} (rc={proc.returncode})", file=sys.stderr)
        return proc.returncode
    print(f"[OK] {label}", flush=True)
    return 0


def main(argv: list[str] | None = None) -> int:
    doctor.configure_stdio()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--preset", default=doctor.default_preset())
    parser.add_argument("--offline", action="store_true")
    parser.add_argument("--online", action="store_true")
    parser.add_argument("--parallel", type=int, default=2)
    args = parser.parse_args(argv)

    doctor_args = ["--preset", args.preset]
    if args.offline:
        doctor_args.append("--offline")
    if args.online:
        doctor_args.append("--online")

    rc = doctor.main(doctor_args)
    if rc != 0:
        return rc
    rc = configure.main(doctor_args + ["--skip-doctor"])
    if rc != 0:
        return rc

    env_path = CPP_DIR / "build" / args.preset / "env.json"
    env = json.loads(env_path.read_text(encoding="utf-8"))
    child_env = configure.injected_env(env)
    installed_bin = str(env["installed_bin"])
    if installed_bin not in child_env["PATH"].split(os.pathsep):
        child_env["PATH"] = installed_bin + os.pathsep + child_env["PATH"]
    cmake = str(env["cmake"])
    ctest = str(Path(cmake).parent / "ctest.exe" if env["os"] == "windows" else Path(cmake).parent / "ctest")
    if not Path(ctest).is_file():
        ctest = "ctest"

    steps = [
        ("build", [cmake, "--build", "--preset", args.preset, "--parallel", str(args.parallel)], CPP_DIR, child_env),
        ("ctest", [ctest, "--preset", args.preset, "--output-on-failure"], CPP_DIR, child_env),
        ("verify_golden", [sys.executable, str(GOLDEN)], ROOT, child_env),
        ("dependency_guard", [sys.executable, str(DEP_GUARD), "--root", str(CPP_DIR)], ROOT, child_env),
    ]
    for label, cmd, cwd, step_env in steps:
        rc = run_step(label, cmd, cwd=cwd, env=step_env)
        if rc != 0:
            return rc

    exe = Path(str(env["exe"]))
    if not exe.is_file():
        print(f"[FAIL] version_smoke: 找不到可执行文件 {exe}", file=sys.stderr)
        return 1
    match = re.search(r'__version__\s*=\s*"([^"]+)"', PY_INIT.read_text(encoding="utf-8"))
    expected = f"auto-qb {match.group(1) if match else '0.2.0'}"
    print(f"[cpp.verify] >>> version_smoke: {exe} --version", flush=True)
    proc = subprocess.run([str(exe), "--version"], cwd=str(CPP_DIR), env=child_env,
                          capture_output=True, text=True, encoding="utf-8", errors="replace", check=False)
    out = (proc.stdout or "").strip()
    if proc.returncode != 0 or expected not in out:
        print(f"[FAIL] version_smoke: 期望 {expected!r}, 实际 rc={proc.returncode} out={out!r} err={(proc.stderr or '').strip()!r}",
              file=sys.stderr)
        return 1
    print(f"[OK] version_smoke: {out}")
    print(f"[OK] cpp.verify: 全部 7 步通过 (doctor/configure/build/ctest/verify_golden/dependency_guard/version_smoke; "
          f"{env['preset']}, {env['dependency_source']}/{env['registry_source']})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
