#!/usr/bin/env python
"""Unified real-qB acceptance entry for the native auto-qb executable.

Usage:
  .venv/Scripts/python.exe src-cpp/tools/acceptance/run.py --env src-cpp/build/windows-msvc/env.json --seeds 10
  .venv/Scripts/python.exe src-cpp/tools/acceptance/run.py --env <env.json> --seeds 5000 --port 56590

Contract:
  * Uses only `qbt_instance.py` / `real.guard` white-listed qB instances
    (56589/56590); product subprocesses exit via `proc.terminate()`.
  * Writes measured numbers and threshold comparisons to
    `src-cpp/results/acceptance/report_<seeds>.json` (gitignored).
  * NEVER gates exit status on 5000-seed RSS / /api/state p95 / CPU / rule
    throughput; acceptance remains BLOCKED as recorded in src-cpp/ACCEPTANCE.md.
  * Cleans up self-created fake seeds and stops any product process; if this
    run started the qB instance, it is shut down gracefully via qbctl.down().
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from datetime import datetime, timezone
from typing import Any

import run_acceptance as a
import measure_phases  # noqa: F401 - registered diagnostic module
import measure_rules  # noqa: F401 - registered diagnostic module


def version_preflight(ctx: a.Context) -> str:
    env = os.environ.copy()
    if os.name == "nt":
        env["PATH"] = str(ctx.dll_dir) + os.pathsep + env.get("PATH", "")
    else:
        env["LD_LIBRARY_PATH"] = str(ctx.dll_dir) + os.pathsep + env.get("LD_LIBRARY_PATH", "")
    if a.STATIC_DIR.is_dir():
        env["AQB_WEB_STATIC_DIR"] = str(a.STATIC_DIR)
    proc = subprocess.run(
        [str(ctx.exe), "--version"],
        cwd=str(ctx.work_dir if ctx.work_dir.is_dir() else a.SRC_CPP_DIR),
        env=env, capture_output=True, text=True, encoding="utf-8",
        errors="replace", timeout=30, check=False,
    )
    output = "\n".join((proc.stdout or "", proc.stderr or "")).strip()
    if proc.returncode != 0 or "auto-qb 0.2.0" not in output.splitlines():
        raise RuntimeError(f"--version preflight failed: rc={proc.returncode}, output={output[-2000:]!r}")
    return "auto-qb 0.2.0"


def _limit_rows(limits) -> list[tuple[str, str, float, str]]:
    if isinstance(limits, dict):
        return [(metric, spec[0], spec[1], spec[2]) for metric, spec in limits.items()]
    return list(limits)


def compare(phase: str, stats: dict | None, limits) -> list[dict]:
    rows = []
    for metric, label, bound, direction in _limit_rows(limits):
        value = stats.get(metric) if isinstance(stats, dict) else None
        if value is None:
            status = "NOT_MEASURED"
        elif direction == "max":
            status = "PASS" if value <= bound else "FAIL"
        else:
            status = "PASS" if value >= bound else "FAIL"
        rows.append({
            "phase": phase,
            "metric": metric,
            "threshold": label,
            "measured": value,
            "status": status,
        })
    return rows


def build_thresholds(report: dict, seeds: int) -> list[dict]:
    phases = report.get("phases", {})
    rows = compare("idle_10", phases.get("idle_10"), a.IDLE_THRESHOLDS)
    if seeds == 5000:
        rows += compare("full_5000", phases.get("full_5000"), a.FULL_THRESHOLDS)
        rows += compare("rules_5000", phases.get("rules_5000"),
                        a.ENVELOPE_RULES_THRESHOLDS)
        default_phase = phases.get("rules_default_5000") or {}
        rows += compare("rules_default_5000", default_phase,
                        a.DEFAULT_RULES_THRESHOLDS)
        rows += compare("tick_drift", default_phase.get("tick_drift"),
                        a.TICK_DRIFT_THRESHOLDS)
    return rows


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="acceptance.run",
        description="Real-qB acceptance measurement (10 or 5000 seeds) for native auto-qb.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("--env", help="cpp.doctor env.json (default: auto-detect under src-cpp/build/*/env.json)")
    parser.add_argument("--seeds", type=int, choices=(10, 5000), required=True,
                        help="seed workload: 10 (idle smoke) or 5000 (full + rules)")
    parser.add_argument("--port", type=int, choices=list(a.guard.WHITELIST_PORTS),
                        default=a.DEFAULT_PORT, help="white-listed test qB port (default: %(default)s)")
    parser.add_argument("--report-dir", help="report directory (default: src-cpp/results/acceptance)")
    args = parser.parse_args(argv)

    env = a.load_env(args.env)
    ctx = a.Context.from_env(env, args.port, args.report_dir)
    ctx.report_dir.mkdir(parents=True, exist_ok=True)
    report: dict[str, Any] = {
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "seeds": args.seeds,
        "env": {
            "config_file": str(env.get("config_file", "")),
            "os": env["os"],
            "preset": env["preset"],
            "exe": str(ctx.exe),
            "installed_bin": str(ctx.dll_dir),
            "snapshot_sha256": env["snapshot_sha256"],
            "dependency_source": env.get("dependency_source"),
        },
        "port": ctx.port,
        "version_preflight": None,
        "phases": {},
        "thresholds": [],
        "errors": [],
        "acceptance_gate": {
            "status": "blocked",
            "perf_gate_enforced": False,
            "note": a.ACCEPTANCE_GATE_NOTE,
        },
    }
    try:
        report["version_preflight"] = version_preflight(ctx)
        a.prepare_qb(ctx)
        report["phases"]["idle_10"] = a.phase_idle(ctx)
        if args.seeds == 5000:
            report["phases"]["full_5000"] = a.phase_full(ctx)
            report["phases"]["rules_5000"] = a.phase_rules(ctx)
            report["phases"]["rules_default_5000"] = a.phase_rules_default(ctx)
        report["tick_drift"] = (
            report["phases"].get("rules_default_5000", {}).get("tick_drift", {})
        )
    except Exception as exc:  # noqa: BLE001 - CLI boundary
        report["errors"].append(repr(exc))
        print("ERROR", repr(exc), flush=True)
    finally:
        try:
            report["cleanup"] = a.clear_fakes(ctx)
        except Exception as exc:  # noqa: BLE001 - report honestly
            report["cleanup_error"] = repr(exc)
        if ctx.started_qb:
            try:
                report["qb_shutdown_rc"] = a.qbctl.down(ctx.port)
            except Exception as exc:  # noqa: BLE001
                report["qb_shutdown_error"] = repr(exc)
        report["thresholds"] = build_thresholds(report, args.seeds)
        for row in report["thresholds"]:
            print(f"[{row['status']:>12}] {row['phase']}.{row['metric']} "
                  f"= {row['measured']} (threshold {row['threshold']})", flush=True)
        print("[BLOCKED] acceptance remains blocked; 5000-seed/throughput thresholds "
              "are not a pass/fail gate for this run.", flush=True)
        out = ctx.report_dir / f"report_{args.seeds}.json"
        out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        print("REPORT", out, flush=True)
    return 0 if not report["errors"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
