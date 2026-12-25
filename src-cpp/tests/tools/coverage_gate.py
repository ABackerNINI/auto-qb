#!/usr/bin/env python3
"""GCC/gcov line-coverage collection and W4 module thresholds.

The script deliberately has no third-party dependency.  It parses the textual
``.gcov`` reports emitted by GCC for each ``.gcda`` data file, merges line counts
across object files, and classifies modules using the same boundary language as
``src-cpp/ARCHITECTURE.md``.

Coverage artifacts are written under the CMake build directory and are never
committed.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Iterable

CORE_MODULES = {
    "config_runtime",
    "contracts",
    "hr",
    "qb_client",
    "relocate",
    "rules",
    "runtime",
    "state_ledger",
    "sync_pipeline",
    "torrent_store",
    "write_actions",
}

PERIPHERAL_MODULES = {
    "fuse",
    "grouping",
    "maintenance",
    "notify",
    "ops",
    "platform",
    "speed_policy",
    "task_scheduler",
    "tracker",
    "traffic_monitor",
    "transfer",
    "webui",
}

# C++ test harness and generated version headers are not product code.
EXCLUDED_PATH_PARTS = {
    "tests",
    "vcpkg_installed",
    "_deps",
    "generated",
    "CMakeFiles",
}

GCovLine = tuple[int, int]  # (source line, execution count; -1 means non-code)
GCovFile = dict[int, int]


def parse_gcov_text(text: str) -> GCovFile:
    """Parse gcov line records.

    Records look like ``        4:   12:source``; non-executable lines use
    ``        -:   12:source``.  The source text after the second colon is not
    needed and may itself contain colons.
    """
    lines: GCovFile = {}
    record = re.compile(r"^\s*([^:]+):\s*(\d+):")
    for raw in text.splitlines():
        match = record.match(raw)
        if not match:
            continue
        count_token, line_token = match.group(1).strip(), match.group(2)
        try:
            line_no = int(line_token)
        except ValueError:
            continue
        if count_token == "-":
            count = -1
        elif count_token == "#####":
            count = 0
        else:
            try:
                count = int(count_token)
            except ValueError:
                continue
        if line_no > 0:
            lines[line_no] = count
    return lines


def canonical_source(path: str | Path, source_root: Path) -> str:
    candidate = Path(path)
    try:
        resolved = candidate.resolve()
        root = source_root.resolve()
        return resolved.relative_to(root).as_posix()
    except (OSError, ValueError):
        # gcov can emit paths outside the checkout (system headers, generated
        # files).  Keep the absolute normalized path for diagnostics.
        return candidate.as_posix()


def classify_module(relative_path: str) -> str | None:
    parts = Path(relative_path).parts
    if len(parts) < 2 or parts[0] not in {"modules", "apps"}:
        return None
    if parts[0] == "apps":
        return "apps"
    return parts[1]


def is_excluded(relative_path: str) -> bool:
    parts = set(Path(relative_path).parts)
    return bool(parts & EXCLUDED_PATH_PARTS) or relative_path.endswith(
        (".gcno", ".gcda", ".gcov")
    )


def merge_coverage(
    per_object: Iterable[tuple[str, GCovFile]], source_root: Path
) -> tuple[dict[str, GCovFile], dict[str, str]]:
    merged: dict[str, GCovFile] = defaultdict(dict)
    absolute: dict[str, str] = {}
    for raw_path, lines in per_object:
        rel = canonical_source(raw_path, source_root)
        if is_excluded(rel) or not rel.endswith((".cpp", ".cc", ".cxx", ".hpp", ".h", ".hxx")):
            continue
        absolute[rel] = raw_path
        for line_no, count in lines.items():
            # A line can occur in multiple translation units (headers).  Any
            # execution makes the line covered.  Non-code records do not set a
            # negative execution count in the union.
            previous = merged[rel].get(line_no, -1)
            if count >= 0:
                merged[rel][line_no] = max(previous if previous >= 0 else 0, count)
    return dict(merged), absolute


def collect_gcov(
    build_dir: Path,
    source_root: Path,
    gcov: str = "gcov",
    runner: Callable[..., subprocess.CompletedProcess[str]] | None = None,
) -> tuple[dict[str, GCovFile], dict[str, str], list[str]]:
    if not build_dir.is_dir():
        raise FileNotFoundError(f"build directory does not exist: {build_dir}")
    gcov_data = sorted(build_dir.rglob("*.gcda"))
    if not gcov_data:
        raise FileNotFoundError(
            f"no .gcda files under {build_dir}; build with "
            "-DAUTO_QB_ENABLE_COVERAGE=ON and run ctest first"
        )

    merged: dict[str, GCovFile] = {}
    absolute: dict[str, str] = {}
    collection_errors: list[str] = []
    run = runner or subprocess.run

    for data_file in gcov_data:
        # GCC 11 resolves the paired .gcno by the data-file basename when gcov
        # runs with the object directory as cwd.  The textual reports are
        # transient and are removed immediately after each data file.
        object_dir = data_file.parent
        existing_reports = set(object_dir.glob("*.gcov"))
        try:
            result = run(
                [gcov, "-b", data_file.name],
                cwd=object_dir,
                text=True,
                capture_output=True,
                check=False,
                timeout=120,
            )
        except (OSError, subprocess.SubprocessError) as exc:
            collection_errors.append(f"gcov failed for {data_file}: {exc}")
            continue

        if result.returncode != 0:
            collection_errors.append(
                f"gcov exit {result.returncode} for {data_file}: "
                f"{result.stderr.strip() or result.stdout.strip()}"
            )
            continue

        for report in object_dir.glob("*.gcov"):
            if report in existing_reports:
                continue
            try:
                text = report.read_text(encoding="utf-8", errors="replace")
            except OSError as exc:
                collection_errors.append(f"cannot read {report}: {exc}")
                continue

            file_path: str | None = None
            source_match = re.search(
                r"^\s*[^:]+:\s*0:Source:(.+?)\s*$", text, re.MULTILINE
            )
            if source_match:
                file_path = source_match.group(1).strip()
            else:
                for line in text.splitlines():
                    stripped = line.strip()
                    if stripped.startswith("File '"):
                        end = stripped.find("'", 6)
                        if end > 0:
                            file_path = stripped[6:end]
                            break
            if file_path is not None:
                parsed = parse_gcov_text(text)
                if parsed:
                    rel = canonical_source(file_path, source_root)
                    if not is_excluded(rel) and rel.endswith(
                        (".cpp", ".cc", ".cxx", ".hpp", ".h", ".hxx")
                    ):
                        absolute[rel] = file_path
                        target = merged.setdefault(rel, {})
                        for line_no, count in parsed.items():
                            previous = target.get(line_no, -1)
                            if count >= 0:
                                target[line_no] = max(
                                    previous if previous >= 0 else 0, count
                                )
            report.unlink(missing_ok=True)

    return merged, absolute, collection_errors


def module_report(
    files: dict[str, GCovFile], absolute: dict[str, str]
) -> dict[str, dict]:
    modules: dict[str, dict] = defaultdict(
        lambda: {
            "classification": "peripheral",
            "source_files": 0,
            "covered_lines": 0,
            "total_lines": 0,
            "percent": 0.0,
            "files": {},
        }
    )

    for rel, lines in sorted(files.items()):
        module = classify_module(rel)
        if module is None:
            continue
        if module in CORE_MODULES:
            classification = "core"
        elif module in PERIPHERAL_MODULES or module == "apps":
            classification = "peripheral"
        else:
            # New domain modules must be explicitly classified.  Fail loudly
            # rather than silently treating an unknown core boundary as 80%.
            classification = "unclassified"

        executable = {n: c for n, c in lines.items() if c >= 0}
        covered = sum(1 for count in executable.values() if count > 0)
        total = len(executable)
        if total == 0:
            continue

        item = modules[module]
        item["classification"] = classification
        item["source_files"] += 1
        item["covered_lines"] += covered
        item["total_lines"] += total
        item["files"][rel] = {
            "covered_lines": covered,
            "total_lines": total,
            "percent": round(100.0 * covered / total, 2),
            "uncovered_lines": [
                line_no
                for line_no, count in sorted(executable.items())
                if count == 0
            ],
        }

    for name, item in modules.items():
        if item["total_lines"]:
            item["percent"] = round(
                100.0 * item["covered_lines"] / item["total_lines"], 2
            )
        item["files"] = dict(sorted(item["files"].items()))
    return dict(sorted(modules.items()))


def threshold_summary(
    modules: dict[str, dict], core_threshold: float, peripheral_threshold: float
) -> tuple[dict, list[str]]:
    failures: list[str] = []
    groups: dict[str, dict] = {}
    for classification, threshold in (
        ("core", core_threshold),
        ("peripheral", peripheral_threshold),
    ):
        names = [
            name for name, item in modules.items() if item["classification"] == classification
        ]
        covered = sum(modules[name]["covered_lines"] for name in names)
        total = sum(modules[name]["total_lines"] for name in names)
        ratio = covered / total if total else 0.0
        percent = round(100.0 * ratio, 2)
        passed = total > 0 and ratio >= threshold / 100.0
        groups[classification] = {
            "threshold_percent": threshold,
            "covered_lines": covered,
            "total_lines": total,
            "coverage_ratio": ratio,
            "percent": percent,
            "modules": names,
            "passed": passed,
        }
        if total == 0:
            failures.append(f"{classification}: no instrumented product lines")
        elif not passed:
            failures.append(
                f"{classification} coverage {100.0 * ratio:.6f}% "
                f"(rounded report {percent:.2f}%) < {threshold:.2f}%"
            )

    unclassified = [
        name for name, item in modules.items() if item["classification"] == "unclassified"
    ]
    if unclassified:
        failures.append(
            "unclassified modules (update CORE/PERIPHERAL lists): "
            + ", ".join(unclassified)
        )
    return groups, failures


def render_markdown(report: dict) -> str:
    lines = [
        "# C++ 行覆盖率报告",
        "",
        f"- 生成时间：{report['generated_at']}",
        f"- 总体：{report['overall']['percent']:.2f}% "
        f"({report['overall']['covered_lines']}/"
        f"{report['overall']['total_lines']})",
        f"- 核心阈值：{report['thresholds']['core']:.0f}%；"
        f"外围阈值：{report['thresholds']['peripheral']:.0f}%",
        "",
        "## 分组",
        "",
        "| 分组 | 覆盖率 | 行 | 阈值 | 结果 |",
        "|---|---:|---:|---:|---|",
    ]
    for name in ("core", "peripheral"):
        group = report["groups"][name]
        lines.append(
            f"| {name} | {group['percent']:.2f}% | "
            f"{group['covered_lines']}/{group['total_lines']} | "
            f"{group['threshold_percent']:.0f}% | "
            f"{'PASS' if group['passed'] else 'FAIL'} |"
        )

    lines.extend(["", "## 模块明细", "", "| 模块 | 分类 | 覆盖率 | 行 | 未覆盖行摘要 |", "|---|---|---:|---:|---|"])
    for name, item in report["modules"].items():
        summaries = []
        for path, file_item in item["files"].items():
            missing = file_item["uncovered_lines"]
            if missing:
                short = Path(path).name
                shown = ",".join(map(str, missing[:12]))
                if len(missing) > 12:
                    shown += f"…(+{len(missing) - 12})"
                summaries.append(f"`{short}`:{shown}")
        lines.append(
            f"| {name} | {item['classification']} | {item['percent']:.2f}% | "
            f"{item['covered_lines']}/{item['total_lines']} | "
            f"{'；'.join(summaries) or '—'} |"
        )
    if report.get("collection_failures"):
        lines.extend(["", "## gcov 采集失败", ""])
        lines.extend(f"- {error}" for error in report["collection_failures"][:30])
    if report["warnings"]:
        lines.extend(["", "## gcov 警告", ""])
        lines.extend(f"- {warning}" for warning in report["warnings"][:30])
    return "\n".join(lines) + "\n"


def write_reports(
    report: dict, report_dir: Path
) -> tuple[Path, Path]:
    report_dir.mkdir(parents=True, exist_ok=True)
    json_path = report_dir / "coverage.json"
    md_path = report_dir / "coverage.md"
    json_path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    md_path.write_text(render_markdown(report), encoding="utf-8")
    return json_path, md_path


def build_report(
    modules: dict[str, dict],
    groups: dict[str, dict],
    failures: list[str],
    warnings: list[str],
    core_threshold: float,
    peripheral_threshold: float,
    collection_failures: list[str] | None = None,
    collection_failure_policy: str = "fail",
) -> dict:
    covered = sum(item["covered_lines"] for item in modules.values())
    total = sum(item["total_lines"] for item in modules.values())
    ratio = covered / total if total else 0.0
    return {
        "schema_version": 1,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "thresholds": {
            "core": core_threshold,
            "peripheral": peripheral_threshold,
        },
        "overall": {
            "covered_lines": covered,
            "total_lines": total,
            "coverage_ratio": ratio,
            "percent": round(100.0 * ratio, 2),
        },
        "groups": groups,
        "modules": modules,
        "collection_failure_policy": collection_failure_policy,
        "collection_failures": collection_failures or [],
        "warnings": warnings,
        "failures": failures,
        "passed": not failures,
    }


def evaluate(
    build_dir: Path,
    source_root: Path,
    report_dir: Path,
    core_threshold: float,
    peripheral_threshold: float,
    gcov: str = "gcov",
    runner: Callable[..., subprocess.CompletedProcess[str]] | None = None,
    collection_failure_policy: str = "fail",
) -> tuple[dict, int]:
    warnings: list[str] = []
    collection_failures: list[str] = []
    try:
        files, absolute, collection_errors = collect_gcov(
            build_dir, source_root, gcov, runner
        )
        collection_failures.extend(collection_errors)
    except (OSError, subprocess.SubprocessError) as exc:
        files, absolute = {}, {}
        collection_failures.append(f"coverage collection failed: {exc}")

    if collection_failure_policy == "warn":
        warnings.extend(collection_failures)
    elif collection_failures:
        # Collection is incomplete by default.  A threshold computed from the
        # surviving gcda files must not make the missing data invisible.
        pass

    modules = module_report(files, absolute)
    groups, threshold_failures = threshold_summary(
        modules, core_threshold, peripheral_threshold
    )
    failures = list(threshold_failures)
    if collection_failure_policy == "fail" and collection_failures:
        failures.extend(collection_failures)

    report = build_report(
        modules,
        groups,
        failures,
        warnings,
        core_threshold,
        peripheral_threshold,
        collection_failures,
        collection_failure_policy,
    )
    json_path, md_path = write_reports(report, report_dir)
    print(f"coverage JSON: {json_path}")
    print(f"coverage Markdown: {md_path}")
    for name in ("core", "peripheral"):
        group = report["groups"][name]
        print(
            f"{name}: {group['percent']:.2f}% "
            f"({group['covered_lines']}/{group['total_lines']}), "
            f"threshold {group['threshold_percent']:.0f}%"
        )
    if collection_failures:
        print(
            f"[coverage-gate] collection policy={collection_failure_policy}, "
            f"{len(collection_failures)} error(s)",
            file=sys.stderr,
        )
    for failure in report["failures"]:
        print(f"[coverage-gate] FAIL: {failure}", file=sys.stderr)
    if report["passed"]:
        print("[coverage-gate] PASS")
    return report, 0 if report["passed"] else 1


def threshold_boundary_self_test() -> None:
    peripheral = {
        "apps": {
            "classification": "peripheral",
            "covered_lines": 1,
            "total_lines": 1,
        }
    }
    cases = [
        (8999, 10000, False),
        (17999, 20000, False),  # 89.995% must not pass on rounded 90.00%.
        (18000, 20000, True),
    ]
    for covered, total, expected in cases:
        modules = dict(peripheral)
        modules["rules"] = {
            "classification": "core",
            "covered_lines": covered,
            "total_lines": total,
        }
        groups, failures = threshold_summary(modules, 90.0, 80.0)
        assert groups["core"]["passed"] is expected, (
            covered,
            total,
            groups["core"],
            failures,
        )
        assert abs(groups["core"]["coverage_ratio"] - covered / total) < 1e-15
        assert bool(failures) is not expected


def collection_failure_self_test() -> None:
    def report_for(source: Path, lines: str) -> str:
        return (
            f"File '{source}'\n"
            "        0:    0:Source:"
            f"{source}\n"
            f"{lines}"
        )

    def run_with_one_bad(
        cmd: list[str], cwd: str | None = None, **_kwargs: object
    ) -> subprocess.CompletedProcess[str]:
        data_name = cmd[-1]
        object_dir = Path(cwd or ".")
        if data_name == "bad.gcda":
            return subprocess.CompletedProcess(
                cmd, 1, "", "simulated gcov failure"
            )
        if data_name == "good.gcda":
            source = object_dir.parent / "repo" / "modules" / "rules" / "src" / "x.cpp"
            (object_dir / "x.cpp.gcov").write_text(
                report_for(
                    source,
                    "        1:    1:return 0;\n"
                    "        #####:    2:return 1;\n",
                ),
                encoding="utf-8",
            )
        elif data_name == "app.gcda":
            source = object_dir.parent / "repo" / "apps" / "main.cpp"
            (object_dir / "main.cpp.gcov").write_text(
                report_for(
                    source,
                    "        1:    1:int main() { return 0; }\n",
                ),
                encoding="utf-8",
            )
        return subprocess.CompletedProcess(cmd, 0, "", "")

    with tempfile.TemporaryDirectory() as temp_name:
        root = Path(temp_name)
        source_root = root / "repo"
        build_dir = root / "build"
        report_dir = root / "coverage"
        (source_root / "modules" / "rules" / "src").mkdir(parents=True)
        (source_root / "apps").mkdir(parents=True)
        build_dir.mkdir()
        for name in ("good.gcda", "bad.gcda", "app.gcda"):
            (build_dir / name).write_bytes(b"")

        failed_report, failed_rc = evaluate(
            build_dir,
            source_root,
            report_dir,
            0.0,
            0.0,
            runner=run_with_one_bad,
            collection_failure_policy="fail",
        )
        assert failed_rc == 1
        assert failed_report["passed"] is False
        assert failed_report["collection_failures"]
        assert any("bad.gcda" in item for item in failed_report["failures"])
        assert not failed_report["warnings"]

        warned_dir = root / "coverage-warn"
        warned_report, warned_rc = evaluate(
            build_dir,
            source_root,
            warned_dir,
            0.0,
            0.0,
            runner=run_with_one_bad,
            collection_failure_policy="warn",
        )
        assert warned_rc == 0
        assert warned_report["passed"] is True
        assert warned_report["collection_failures"]
        assert warned_report["warnings"] == warned_report["collection_failures"]

        empty_dir = root / "empty-build"
        empty_dir.mkdir()
        missing_report, missing_rc = evaluate(
            empty_dir,
            source_root,
            root / "coverage-missing",
            0.0,
            0.0,
            collection_failure_policy="fail",
        )
        assert missing_rc == 1
        assert missing_report["passed"] is False
        assert missing_report["collection_failures"]
        assert any("no .gcda" in item for item in missing_report["failures"])


def self_test() -> int:
    threshold_boundary_self_test()
    collection_failure_self_test()
    sample = """File '/repo/src-cpp/modules/rules/src/x.cpp'
        4:    1:int f() {
        0:    2:  return 0;
        -:    3:}
        #####:    4:  return 1;
"""
    parsed = parse_gcov_text(sample)
    assert parsed == {1: 4, 2: 0, 3: -1, 4: 0}, parsed
    assert classify_module("modules/rules/src/x.cpp") == "rules"
    assert classify_module("apps/auto_qb/main.cpp") == "apps"
    assert classify_module("tests/unit/x.cpp") is None

    files = {
        "modules/rules/src/x.cpp": {1: 1, 2: 0},
        "modules/platform/src/y.cpp": {1: 1},
    }
    modules = module_report(files, {})
    assert modules["rules"]["total_lines"] == 2
    assert modules["rules"]["percent"] == 50.0
    assert modules["platform"]["classification"] == "peripheral"

    groups, failures = threshold_summary(modules, 90, 80)
    assert groups["core"]["passed"] is False
    assert any("core coverage 50.000000%" in x for x in failures)

    report = build_report(modules, groups, failures, [], 90, 80)
    markdown = render_markdown(report)
    assert "rules" in markdown and "FAIL" in markdown
    print("[coverage-gate] self-test PASS")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--build-dir", type=Path, default=Path("build"))
    parser.add_argument("--source-root", type=Path, default=Path("."))
    parser.add_argument("--report-dir", type=Path, default=None)
    parser.add_argument("--core-threshold", type=float, default=90.0)
    parser.add_argument("--peripheral-threshold", type=float, default=80.0)
    parser.add_argument("--gcov", default=os.environ.get("GCOV", shutil.which("gcov") or "gcov"))
    parser.add_argument(
        "--gcov-failure-policy",
        choices=("fail", "warn"),
        default=os.environ.get("GCOV_FAILURE_POLICY", "fail"),
        help="fail (default): gcov collection errors fail the gate; "
        "warn: retain legacy warning-only behavior for explicit diagnostics",
    )
    parser.add_argument("--self-test", action="store_true")
    args = parser.parse_args(argv)

    if args.self_test:
        return self_test()

    report_dir = args.report_dir or (args.build_dir / "coverage")
    return evaluate(
        args.build_dir.resolve(),
        args.source_root.resolve(),
        report_dir.resolve(),
        args.core_threshold,
        args.peripheral_threshold,
        args.gcov,
        collection_failure_policy=args.gcov_failure_policy,
    )[1]


if __name__ == "__main__":
    raise SystemExit(main())
