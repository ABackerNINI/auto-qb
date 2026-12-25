#!/usr/bin/env python
"""Diagnostic: rule throughput on existing 5000 test seeds with clean tags/data.

Migrated from `.vcpkg-work/measure_rules.py`.  Fixes the qB tag response
decoding assumption (`qb._call` returns bytes) and never treats the 200
tasks/s threshold as a pass/fail gate: acceptance remains blocked.

Usage:
  .venv/Scripts/python.exe src-cpp/tools/acceptance/measure_rules.py --env <env.json> [--port 56590]
"""
from __future__ import annotations

import json
from typing import Any

import run_acceptance as a

tag_count = a.tag_count


def measure_rules_phase(ctx: a.Context) -> dict:
    return a.phase_rules(ctx)


def main(argv: list[str] | None = None) -> int:
    parser = a.build_parser()
    parser.prog = "measure_rules"
    parser.description = __doc__
    args = parser.parse_args(argv)
    ctx = a.Context.from_env(a.load_env(args.env), args.port, args.report_dir)
    ctx.report_dir.mkdir(parents=True, exist_ok=True)
    report: dict[str, Any] = {
        "errors": [],
        "acceptance_gate": {"status": "blocked", "note": a.ACCEPTANCE_GATE_NOTE,
                            "perf_gate_enforced": False},
    }
    try:
        a.prepare_qb(ctx)
        report.update(a.phase_rules(ctx))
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
        out = ctx.report_dir / "report_rules.json"
        out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        print("REPORT", out, flush=True)
    return 0 if not report["errors"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
