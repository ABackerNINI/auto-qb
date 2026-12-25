#!/usr/bin/env python
"""Diagnostic continuation: full-5000 steady metrics + rule throughput.

Migrated from `.vcpkg-work/measure_phases.py`.  Unlike the handoff script, the
report is always written (even on error), full sync count comes from
`/api/status`, qB tag responses are JSON-decoded, and 5000-seed thresholds are
comparison-only (acceptance remains blocked).

Usage:
  .venv/Scripts/python.exe src-cpp/tools/acceptance/measure_phases.py --env <env.json> [--port 56590]
"""
from __future__ import annotations

import json
from typing import Any

import run_acceptance as a

wait_status_count = a.wait_status_count


def steady_sample(p, base: str, *, seconds: float, polls: int,
                  status_target: int | None = None,
                  status_timeout: float = 180.0, token: str = "") -> dict:
    """Delegate to the unified sampler: RSS/CPU first, then serial state p95."""
    return a.sample(
        p, base, seconds=seconds, p95_samples=polls,
        settle=5.0, status_target=status_target, status_timeout=status_timeout,
        token=token,
    )


def main(argv: list[str] | None = None) -> int:
    parser = a.build_parser()
    parser.prog = "measure_phases"
    parser.description = __doc__
    args = parser.parse_args(argv)
    ctx = a.Context.from_env(a.load_env(args.env), args.port, args.report_dir)
    ctx.report_dir.mkdir(parents=True, exist_ok=True)
    report: dict[str, Any] = {
        "phases": {}, "errors": [],
        "acceptance_gate": {"status": "blocked", "note": a.ACCEPTANCE_GATE_NOTE,
                            "perf_gate_enforced": False},
    }
    try:
        a.prepare_qb(ctx)
        proc, log, startup, base = a.start(ctx, "full", a.app.free_port())
        try:
            stats = steady_sample(proc, base, seconds=12, polls=30,
                                  status_target=5000, status_timeout=180,
                                  token=ctx.web_token)
            stats["startup_s"] = round(startup, 3)
            report["phases"]["full_5000"] = stats
        finally:
            a.stop_proc(proc, log)
        print("FULL", json.dumps(stats, ensure_ascii=False), flush=True)
        report["phases"]["rules_5000"] = a.phase_rules(ctx)
    except Exception as exc:  # noqa: BLE001 - CLI boundary
        report["errors"].append(repr(exc))
        print("ERROR", repr(exc), flush=True)
    finally:
        try:
            report["cleanup"] = a.clear_fakes(ctx)
        except Exception as exc:  # noqa: BLE001
            report["cleanup_error"] = repr(exc)
        if ctx.started_qb:
            try:
                report["qb_shutdown_rc"] = a.qbctl.down(ctx.port)
            except Exception as exc:  # noqa: BLE001
                report["qb_shutdown_error"] = repr(exc)
        out = ctx.report_dir / "report_phases.json"
        out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        print("REPORT", out, flush=True)
    return 0 if not report["errors"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
