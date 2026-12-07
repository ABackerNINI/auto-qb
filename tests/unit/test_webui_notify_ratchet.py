"""AST 棘轮: 未走 notify() 的 logger WARNING+ 直呼调用点只减不增(计划 26-12-07-2105 S5)。

打标出口 infra.logging.notify 把 title/detail/domain 显式挂到 record 上; 绕过它的
logger.warning(...) 调用点会退回「出口猜文案」的老路。本守阵计这些点并按冻结基线
递减, 不要求一次改完。扫描集空 / 基线不可读直接判红, 防「没扫到 = 绿」的空转。

## 测试计划

- test_direct_warning_calls_within_baseline: 真树实测四级与 total 均不超过基线, 基线未上调且结构完整
- test_scan_counts_only_direct_logger_calls: 合成源红验: 只数 logger/log/logging 四级直呼, 不数 notify 与 parser.error
- test_empty_scan_or_unreadable_baseline_fails: 空扫描集 / 缺文件 / 结构不全一律判红
"""
import ast
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "src" / "auto_qb"
BASELINE = Path(__file__).resolve().parent / "fixtures" / "notify_ratchet_baseline.json"
LEVELS = ("warning", "error", "exception", "critical")
RECEIVERS = {"logger", "log", "logging"}
INITIAL_CEILING = 299  # 采样时点数; 上调基线文件也不得越过这条初始上限


def _scan(root: Path) -> dict[str, int]:
    files = sorted(root.rglob("*.py"))
    assert files, f"扫描集为空: {root} 下无 .py, 棘轮空转判红"
    counts: dict[str, int] = {}
    for path in files:
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)):
                continue
            if node.func.attr not in LEVELS:
                continue
            if ast.unparse(node.func.value) not in RECEIVERS:
                continue
            counts[node.func.attr] = counts.get(node.func.attr, 0) + 1
    assert counts, f"扫描集 {len(files)} 个文件但零调用点,  scanners 退化或树被搬空"
    return counts


def _load_baseline() -> dict:
    assert BASELINE.is_file(), f"基线文件缺失: {BASELINE}"
    data = json.loads(BASELINE.read_text(encoding="utf-8"))
    assert isinstance(data, dict) and isinstance(data.get("_meta"), dict), "基线缺 _meta"
    assert isinstance(data.get("total"), int) and data["total"] > 0, "基线 total 不可读"
    assert isinstance(data.get("by_level"), dict) and set(data["by_level"]) == set(LEVELS), "基线 by_level 结构漂移"
    assert isinstance(data.get("files_scanned"), int) and data["files_scanned"] > 0, "基线文件数不可读"
    return data


def test_direct_warning_calls_within_baseline():
    base = _load_baseline()
    assert base["total"] <= INITIAL_CEILING, "基线被上调(只许下调)"
    actual = _scan(SRC)
    total = sum(actual.values())
    assert all(
        actual.get(level, 0) <= base["by_level"][level] for level in LEVELS
    ), f"某级直呼调用点超过基线(迁移后请同步下调 baseline JSON): {actual} vs {base['by_level']}"
    assert total <= base["total"], f"未走 notify() 的直呼调用点增长: {total} > {base['total']}"


def test_scan_counts_only_direct_logger_calls(tmp_path):
    src = tmp_path / "probe.py"
    src.write_text(
        'logger.warning("w")\nlogger.error("e")\nlogger.exception("x")\nlogger.critical("c")\n'
        'log.warning("l")\nlogging.warning("m")\nparser.error("p")\n'
        'notify(logger, 30, "t", "d")\n',
        encoding="utf-8",
    )
    counts = _scan(tmp_path)
    assert counts == {"warning": 3, "error": 1, "exception": 1, "critical": 1}, counts


def test_empty_scan_or_unreadable_baseline_fails(tmp_path, monkeypatch):
    empty = tmp_path / "empty"
    empty.mkdir()
    with pytest.raises(AssertionError):
        _scan(empty)
    monkeypatch.setattr(sys.modules[__name__], "BASELINE", tmp_path / "missing.json")
    with pytest.raises(AssertionError):
        _load_baseline()
    bad = tmp_path / "bad.json"
    bad.write_text("{}", encoding="utf-8")
    monkeypatch.setattr(sys.modules[__name__], "BASELINE", bad)
    with pytest.raises(AssertionError):
        _load_baseline()
