"""Shared helpers for .commands/cpp/scripts wrappers (stdlib only)."""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

SCRIPTS_DIR = Path(__file__).resolve().parent
ROOT = SCRIPTS_DIR.parents[2]
CPP_DIR = ROOT / "src-cpp"
BUILD_TOOLS = CPP_DIR / "tools" / "build"
if str(BUILD_TOOLS) not in sys.path:
    sys.path.insert(0, str(BUILD_TOOLS))

import doctor  # noqa: E402
import configure  # noqa: E402
from cli import parse_with_passthrough  # noqa: E402


def parser_with_preset(description: str) -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=description)
    parser.add_argument("--preset", default=doctor.default_preset())
    parser.add_argument("--offline", action="store_true")
    parser.add_argument("--online", action="store_true")
    return parser


def ensure_env(args: argparse.Namespace, *, diagnose: bool = True) -> dict:
    """Load env.json, running doctor only when it is missing."""
    path = CPP_DIR / "build" / args.preset / "env.json"
    if not path.is_file():
        if not diagnose:
            raise doctor.DoctorError(f"环境指纹不存在: {path} —— 先运行 commands run cpp.doctor")
        doc_args = ["--preset", args.preset]
        if args.offline:
            doc_args.append("--offline")
        if args.online:
            doc_args.append("--online")
        rc = doctor.main(doc_args)
        if rc != 0:
            raise SystemExit(rc)
    return json.loads(path.read_text(encoding="utf-8"))


def child_env(env: dict, *, with_installed_bin: bool = True) -> dict[str, str]:
    child = configure.injected_env(env)
    if with_installed_bin:
        installed = str(env["installed_bin"])
        parts = child.get("PATH", "").split(os.pathsep)
        if installed not in parts:
            child["PATH"] = installed + os.pathsep + child.get("PATH", "")
    return child


def run(cmd: list[str], *, cwd: Path = ROOT, env: dict[str, str] | None = None) -> int:
    print(f"[cpp] $ {' '.join(cmd)}", flush=True)
    return subprocess.run(cmd, cwd=str(cwd), env=env, check=False).returncode


def cmake_and_ctest(env: dict) -> tuple[str, str]:
    cmake = str(env["cmake"])
    ctest_dir = Path(cmake).parent
    ctest = str(ctest_dir / ("ctest.exe" if env["os"] == "windows" else "ctest"))
    if not Path(ctest).is_file():
        ctest = "ctest"
    return cmake, ctest
