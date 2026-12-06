"""test.full 的 --reason 守门包装器(26-11-30 测试提速改造 D5; 26-12-06-0854 §04 S2 加结构化报告)。

用法:
    commands run test.full -- --reason "改了流量聚合, 全量复核"
    python .commands/test/scripts/test_full_reason.py --reason "改了流量聚合, 全量复核"

无 --reason(或空理由)→ rc=1 + 用法, **不跑 pytest**; 有 → 执行原 full 命令
`uv run pytest tests -q`(额外参数原样透传给 pytest)。本包装只做「确认理由」一件事:
不缩样本、不松判据、不加静默重试, 覆盖率闸仍由全量收集面上的 conftest 判定。

## 结构化报告(计划 26-12-06-0854 §04 S2)

pytest 跑完把结构化结果写到 `.test-reports/last.json`(目录不存在就建)。**不捕获 stdout** ——
5 分钟跑动期间必须保持流式输出, 故改用 pytest 自带落盘产物解析: 追加
`--junitxml=.test-reports/junit.xml` 与 `--cov-report=json:.test-reports/coverage.json`,
再从这两个文件提取 passed/skipped/failed/duration_s/coverage_percent/statements/missed。
报告写失败只打一行 `[WARN]`, **不影响 rc**。

自测: .commands/test/scripts/test_test_full_reason.py(纯函数 + main 用替身, 不真跑 pytest)。
"""

from __future__ import annotations

import json
import platform
import subprocess
import sys
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[3]  # .commands/test/scripts/ → 仓库根
PYTEST_CMD = ["uv", "run", "pytest", "tests", "-q"]
REPORTS_DIR = REPO_ROOT / ".test-reports"
USAGE = (
    "用法: commands run test.full -- --reason \"<本次全量复核的理由>\"\n"
    "      python .commands/test/scripts/test_full_reason.py --reason \"<理由>\"\n"
    "test.full 是提交闸门同款全量复核(带覆盖率), 必须写明理由才执行; 迭代期请用 test.quick。"
)


def parse_reason(argv: list[str]) -> tuple[str | None, list[str]]:
    """从 argv 抽出 --reason / --reason=<text>; 其余参数原样返回给 pytest。纯函数。

    缺值 / 空串一律返回 None(由 main 统一按「无理由」拒跑, 不猜默认理由)。
    """
    reason: str | None = None
    rest: list[str] = []
    i = 0
    while i < len(argv):
        arg = argv[i]
        if arg == "--reason":
            # 下一个是另一个旗标(以 - 开头)或缺值 → 视为无理由, 且不吞掉那个旗标。
            if i + 1 < len(argv) and not argv[i + 1].startswith("-"):
                reason = argv[i + 1]
                i += 2
            else:
                i += 1
            continue
        if arg.startswith("--reason="):
            reason = arg.split("=", 1)[1]
            i += 1
            continue
        if arg == "--":  # 引擎 REMAINDER 可能留前导分隔符
            i += 1
            continue
        rest.append(arg)
        i += 1
    return reason, rest


def _report_args(reports_dir: Path) -> list[str]:
    """pytest 自带落盘产物旗标(不靠捕获 stdout)。"""
    return [
        f"--junitxml={reports_dir / 'junit.xml'}",
        f"--cov-report=json:{reports_dir / 'coverage.json'}",
    ]


def _git(args: list[str]) -> str | None:
    """取一条 git 信息(head / branch); 失败返回 None(不抛)。"""
    try:
        out = subprocess.run(["git", *args], cwd=str(REPO_ROOT), capture_output=True, text=True, timeout=15)
    except (OSError, subprocess.SubprocessError):
        return None
    if out.returncode != 0:
        return None
    return (out.stdout or "").strip() or None


def _parse_junit(path: Path) -> tuple[int | None, int | None, int | None, float | None]:
    """从 junit.xml 提 (passed, skipped, failed, duration_s); 文件缺失/坏格式返回全 None。

    failed = failures + errors(用例失败与收集/执行错误都算「没通过」)。
    """
    try:
        root = ET.parse(path).getroot()
    except (OSError, ET.ParseError):
        return None, None, None, None
    suites = root.findall("testsuite") if root.tag == "testsuites" else [root]
    tests = failures = errors = skipped = 0
    duration = 0.0
    for s in suites:
        tests += int(s.get("tests", 0) or 0)
        failures += int(s.get("failures", 0) or 0)
        errors += int(s.get("errors", 0) or 0)
        skipped += int(s.get("skipped", 0) or 0)
        duration += float(s.get("time", 0) or 0)
    passed = tests - failures - errors - skipped
    return passed, skipped, failures + errors, round(duration, 3)


def _parse_coverage(path: Path) -> tuple[float | None, int | None, int | None]:
    """从 coverage.json 提 (percent, statements, missed); 文件缺失/坏格式返回全 None。"""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None, None, None
    totals = data.get("totals", {})
    percent = totals.get("percent_covered")
    return (
        round(percent, 2) if isinstance(percent, (int, float)) else None,
        totals.get("num_statements"),
        totals.get("missing_lines"),
    )


def _write_report(reason: str, rc: int) -> None:
    """把结构化结果落到 .test-reports/last.json(目录不存在就建)。"""
    REPORTS_DIR.mkdir(parents=True, exist_ok=True)
    passed, skipped, failed, duration_s = _parse_junit(REPORTS_DIR / "junit.xml")
    coverage_percent, statements, missed = _parse_coverage(REPORTS_DIR / "coverage.json")
    report = {
        "ts": datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds"),
        "head": _git(["rev-parse", "HEAD"]),
        "branch": _git(["rev-parse", "--abbrev-ref", "HEAD"]),
        "platform": platform.platform(),
        "reason": reason,
        "rc": rc,
        "passed": passed,
        "skipped": skipped,
        "failed": failed,
        "duration_s": duration_s,
        "coverage_percent": coverage_percent,
        "statements": statements,
        "missed": missed,
    }
    (REPORTS_DIR / "last.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")


def _clean_stale(reports_dir: Path) -> None:
    """跑前删上一轮落盘产物。

    pytest 没写出新文件时(用法错 rc=4 / 中途中断 / rest 里带了 --no-cov), 残留的 junit.xml 与
    coverage.json 会被 _parse_* 当成本轮结果; 而 _write_report 自身失败时, 旧 last.json 也会冒充
    本轮报告 —— 三者都要清, 缺失即跳过。
    """
    for name in ("junit.xml", "coverage.json", "last.json"):
        try:
            (reports_dir / name).unlink()
        except FileNotFoundError:
            pass
        except OSError as exc:  # 被外部进程占用等: 清产物只是防御步骤, 不能拦跑
            print(f"[WARN] 清理上一轮 {name} 失败(继续跑): {exc}", file=sys.stderr)


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if "--safety" in argv:
        # 冒烟探针: 无参只打印用法并 rc=1, 不执行 pytest —— 不是「无参即真动作」的脚本。
        print("safe: 无 --reason 仅打印用法并返回 1, 不执行 pytest")
        return 0
    if "--help" in argv or "-h" in argv:
        print(USAGE)
        return 0

    reason, rest = parse_reason(argv)
    if not reason or not reason.strip():
        print(USAGE, file=sys.stderr)
        print("[STOP] test.full 拒绝执行: 缺少 --reason <说明>", file=sys.stderr)
        return 1

    reason = reason.strip()
    print(f"[test.full] reason: {reason}")
    REPORTS_DIR.mkdir(parents=True, exist_ok=True)
    _clean_stale(REPORTS_DIR)
    cmd = [*PYTEST_CMD, *_report_args(REPORTS_DIR), *rest]
    # ! 不捕获 stdout/stderr —— 5 分钟跑动期间保持流式输出; 结果从 junit/cov 落盘产物解析。
    rc = subprocess.run(cmd, cwd=str(REPO_ROOT)).returncode
    try:
        _write_report(reason, rc)
    except Exception as exc:  # noqa: BLE001 - 报告是副产物, 写失败不得影响 rc
        print(f"[WARN] 写 .test-reports/last.json 失败: {exc}", file=sys.stderr)
    return rc


if __name__ == "__main__":
    raise SystemExit(main())
