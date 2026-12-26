#!/usr/bin/env python3
"""src/common 的行覆盖率门: 读 OpenCppCoverage 导出的 cobertura XML, 算行覆盖率, 按阈值判定。

阈值文件 coverage-threshold.json:
  {"schema": 1, "status": "pending", "line_percent": null}        只报不拦(首轮实测后定阈值, P1)
  {"schema": 1, "status": "enforced", "line_percent": 80.0}       低于阈值退出码 1
  其它 status / 缺字段 / 非法数值                                  退出码 2(fail-closed)

覆盖率 = 覆盖行数 / 有效行数, 只统计源码根 src/common/ 下报出来的文件。每个 .cpp 都必须在报告里出现,
缺一个就判红(fail-closed); 报告里对不上磁盘文件的条目同样判红。
判定用未舍入的比率, 展示保留一位小数。

用法:
  python scripts/coverage_gate.py --report build/release/coverage.xml [--source-root D] [--threshold F]

退出码: 0 通过(或 pending 只报); 1 低于阈值或报告不完整; 2 用法错误 / 报告或阈值文件不合法。
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

DEFAULT_ROOT = Path(__file__).resolve().parents[1]
MEASURED_DIR = Path("src/common")
SOURCE_EXTENSIONS = (".cpp", ".hpp", ".h", ".c", ".inl")
REQUIRED_EXTENSIONS = (".cpp", ".c")  # 必须在报告里出现的文件
SCHEMA = 1
STATUS_PENDING = "pending"
STATUS_ENFORCED = "enforced"


class GateError(Exception):
    """用法错误 / 文件不合法(fail-closed, exit 2)。"""


def normalise(path: str) -> str:
    """Windows 路径不分大小写、分隔符两种写法; cobertura 里的 filename 没有盘符。"""
    return path.replace("\\", "/").lower()


def parse_report(xml_text: str) -> dict[str, tuple[int, int]]:
    """返回 {归一化 filename: (覆盖行数, 有效行数)}。"""
    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError as exc:
        raise GateError(f"coverage XML 解析失败: {exc}") from exc
    if root.tag != "coverage":
        raise GateError(f"coverage XML 根元素是 {root.tag!r}, 应为 coverage")
    files: dict[str, tuple[int, int]] = {}
    for class_el in root.iter("class"):
        filename = class_el.get("filename")
        if not filename:
            continue
        covered = valid = 0
        for line_el in class_el.iter("line"):
            number = line_el.get("number")
            if number is None:
                continue
            raw_hits = line_el.get("hits", "0") or 0
            try:
                hits = int(raw_hits)
            except ValueError as exc:
                raise GateError(f"{filename}: 非法 hits={raw_hits!r}") from exc
            valid += 1
            covered += hits > 0
        key = normalise(filename)
        if key in files:
            raise GateError(f"报告里同一个文件出现多次: {filename}")
        files[key] = (covered, valid)
    return files


def measured_files(source_root: Path) -> list[str]:
    """src/common 下参与统计的源码文件(相对源码根的 POSIX 路径, 小写归一前的原样)。"""
    base = Path(source_root) / MEASURED_DIR
    if not base.is_dir():
        raise GateError(f"统计目录不存在: {base}")
    found = []
    for path in sorted(base.rglob("*")):
        if path.is_file() and path.suffix.lower() in SOURCE_EXTENSIONS:
            found.append(path.relative_to(source_root).as_posix())
    return found


def _matches(name: str, key: str) -> bool:
    """报告里的 filename 没有盘符, 只能按「等于或以 /key 结尾」匹配。"""
    return name == key or name.endswith("/" + key)


def evaluate(xml_text: str, source_root: Path) -> tuple[float, int, int, list[str]]:
    """返回 (覆盖率百分比, 覆盖行, 有效行, 问题描述清单)。"""
    root_key = normalise(MEASURED_DIR.as_posix()) + "/"
    report = parse_report(xml_text)
    files = measured_files(source_root)
    covered = valid = 0
    problems: list[str] = []
    for rel in files:
        key = normalise(rel)
        hits = [value for name, value in report.items() if _matches(name, key)]
        if len(hits) > 1:
            problems.append(f"报告里匹配到多个 {rel}: {hits}")
            continue
        if not hits:
            if Path(rel).suffix.lower() in REQUIRED_EXTENSIONS:
                problems.append(f"报告里没有 {rel}(src/common 的 .cpp 必须全部出现在覆盖率报告里)")
            continue
        covered += hits[0][0]
        valid += hits[0][1]
    # 报告里属于 src/common 却对不上磁盘文件的条目也要报(比如被删掉的文件被旧报告带着)
    for name in report:
        in_scope = name.startswith(root_key) or ("/" + root_key) in name
        if in_scope and not any(_matches(name, normalise(rel)) for rel in files):
            problems.append(f"报告里的文件不在源码里: {name}")
    if valid == 0:
        problems.append("统计范围内没有有效行")
    percent = 100.0 * covered / valid if valid else 0.0
    return percent, covered, valid, problems


def load_threshold(path: Path) -> dict:
    path = Path(path)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise GateError(f"读不了阈值文件 {path}: {exc}") from exc
    if not isinstance(data, dict) or data.get("schema") != SCHEMA:
        raise GateError(f"{path}: schema 必须是 {SCHEMA}")
    status = data.get("status")
    if status == STATUS_PENDING:
        return data
    if status == STATUS_ENFORCED:
        value = data.get("line_percent")
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not 0 <= value <= 100:
            raise GateError(f"{path}: status={status} 时 line_percent 必须是 0..100 的数值")
        return data
    raise GateError(f"{path}: status 只认 {STATUS_PENDING!r} / {STATUS_ENFORCED!r}, 现为 {status!r}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="coverage_gate.py", description="src/common 行覆盖率门")
    parser.add_argument("--report", type=Path, required=True, help="OpenCppCoverage 导出的 cobertura XML")
    parser.add_argument("--source-root", type=Path, default=DEFAULT_ROOT)
    parser.add_argument("--threshold", type=Path, default=None, help="默认 <源码根>/coverage-threshold.json")
    args = parser.parse_args(argv)
    threshold_path = args.threshold if args.threshold is not None else args.source_root / "coverage-threshold.json"

    try:
        threshold = load_threshold(threshold_path)
        try:
            xml_text = args.report.read_text(encoding="utf-8")
        except OSError as exc:
            raise GateError(f"读不了覆盖率报告 {args.report}: {exc}") from exc
        percent, covered, valid, problems = evaluate(xml_text, args.source_root)
    except GateError as exc:
        print(f"[error] coverage_gate: {exc}", file=sys.stderr)
        return 2

    label = f"coverage: {MEASURED_DIR.as_posix()} line {percent:.1f}% (covered {covered} / valid {valid})"
    status = threshold["status"]
    if problems:
        for problem in problems:
            print(f"[FAIL] {problem}")
        print(f"[FAIL] {label} -- 报告不完整")
        return 1
    if status == STATUS_PENDING:
        print(f"{label} -- 阈值待定({threshold_path.name} status=pending): 只报不拦")
        return 0
    limit = float(threshold["line_percent"])
    if percent < limit:
        print(f"[FAIL] {label} -- 低于阈值 {limit:.1f}%")
        return 1
    print(f"[ok] {label} -- 阈值 {limit:.1f}%")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
