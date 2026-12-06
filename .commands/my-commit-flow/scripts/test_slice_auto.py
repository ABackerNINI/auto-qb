"""S3a 守阵 —— `_slice_auto.py` 的机械切片生成 (计划 26-12-06-0854 §04 S3)。

跑法: uv run pytest .commands/my-commit-flow/scripts/test_slice_auto.py -q --no-cov -n 0

只用 pytest tmp_path, 无网络 / 无子进程 / 不改真仓库 —— 模板从真模板复制进私有根,
所有落盘断言都限定在用例自己的 tmp_path 内 (-n 并行安全)。
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

import _slice_auto as sa  # noqa: E402

REAL_TEMPLATE = Path(__file__).resolve().parents[3] / ".agents/skills/memory-bank/templates/baseline.md"
PLACEHOLDERS = ("TOTAL", "TITLE", "SUMMARY", "TIME", "NUMBERS")

HEAD = "a1b2c3d4e5f60718293a4b5c6d7e8f9012345678"
BRANCH = "feat/test-gate-coverage-slice"
REASON = "S3a 切片机械生成守阵"


def _seed_root(tmp_path: Path) -> Path:
    """私有根: 只放一份真模板, 落盘目标由被测代码自己建。"""
    template_dir = tmp_path / ".agents" / "skills" / "memory-bank" / "templates"
    template_dir.mkdir(parents=True, exist_ok=True)
    (template_dir / "baseline.md").write_text(REAL_TEMPLATE.read_text(encoding="utf-8"), encoding="utf-8")
    return tmp_path


def _report(**overrides) -> dict:
    report = {
        "ts": "2026-12-06T10:31:00+08:00",
        "head": HEAD,
        "branch": BRANCH,
        "platform": "test-platform",
        "reason": REASON,
        "rc": 0,
        "passed": 4321,
        "skipped": 7,
        "failed": 0,
        "duration_s": 321.45,
        "coverage_percent": 99.26,
        "statements": 21803,
        "missed": 179,
    }
    report.update(overrides)
    return report


def test_render_valid(tmp_path: Path) -> None:
    rel, content = sa.render(_report(), root=_seed_root(tmp_path))

    assert re.fullmatch(r"memory-bank/testing/baselines/\d{2}-\d{2}-\d{2}-\d{4}-auto-[0-9a-f]{8}\.md", rel), rel
    assert rel.endswith(f"-auto-{HEAD[:8]}.md")

    lines = content.splitlines()
    assert lines[0] == f"# 4321 passed + 7 skipped —— {REASON}"
    assert lines[2] == f"> 摘要: 提交链自动生成 · {REASON}"
    assert lines[3] == "> 基线时间: 2026-12-06 10:31"  # 用报告 ts 的墙上时间, 非 UTC 换算

    assert f'commands run test.full -- --reason "{REASON}"' in content
    assert "提交闸门同款" in content
    assert "4321 passed, 7 skipped in 321.45s" in content
    assert "failed=0" in content
    assert "99.26%" in content and "statements" in content and "missed" in content
    assert HEAD in content and BRANCH in content
    assert "本改动面" not in content and "@@" not in content


def test_render_stamp_injection(tmp_path: Path) -> None:
    report = _report()
    rel, content = sa.render(report, root=_seed_root(tmp_path), stamp="99-01-02-0304")
    assert rel.startswith("memory-bank/testing/baselines/99-01-02-0304-auto-")
    assert "> 基线时间: 2026-12-06 10:31" in content  # 非 datetime 戳不改可见时间

    rel, content = sa.render(report, root=_seed_root(tmp_path), stamp="2027-02-03T04:05:00")
    assert rel.startswith("memory-bank/testing/baselines/27-02-03-0405-auto-")
    assert "> 基线时间: 2027-02-03 04:05" in content  # datetime 兼容串同时改可见时间


@pytest.mark.parametrize(
    "mutate",
    [
        pytest.param(lambda r: r.update(rc=1), id="rc=1"),
        pytest.param(lambda r: r.update(failed=1), id="failed=1"),
        pytest.param(lambda r: r.update(coverage_percent=0), id="coverage=0"),
        pytest.param(lambda r: r.pop("statements"), id="missing-statements"),
        pytest.param(lambda r: r.pop("ts"), id="missing-ts"),
        pytest.param(lambda r: r.update(head="abc123"), id="short-head"),
        # F2: 可选数值字段坏了也必须是 SliceError(不是裸 ValueError 逃出 commit.py 的出口)
        pytest.param(lambda r: r.update(skipped="many"), id="skipped=many"),
        pytest.param(lambda r: r.update(skipped=[]), id="skipped=list"),
        pytest.param(lambda r: r.update(missed=-1), id="missed=-1"),
        pytest.param(lambda r: r.update(duration_s="x"), id="duration=x"),
    ],
)
def test_render_invalid_reports_raise(tmp_path: Path, mutate) -> None:
    report = _report()
    mutate(report)
    with pytest.raises(sa.SliceError) as exc:
        sa.render(report, root=_seed_root(tmp_path))
    assert not isinstance(exc.value, ValueError)  # F2: 数值坏字段不得裸 ValueError 逃出
    assert "\n" not in str(exc.value)


def test_write_creates_once_and_refuses_overwrite(tmp_path: Path) -> None:
    root = _seed_root(tmp_path)
    report = _report()

    rel = sa.write(report, root=root)
    target = root / rel
    assert target.is_file()
    before = target.read_text(encoding="utf-8")

    with pytest.raises(sa.SliceError):
        sa.write(report, root=root)
    assert target.read_text(encoding="utf-8") == before  # 切片不可变


def test_auto_attach_no_full_gate_does_not_touch_report(tmp_path: Path) -> None:
    root = _seed_root(tmp_path)
    reports = root / ".test-reports"
    reports.mkdir()
    (reports / "last.json").write_text("{broken", encoding="utf-8")  # 读了就会炸

    rel, status = sa.auto_attach(root=root, full_gate_hit=False, full_gate_reuse_lines=[])

    assert rel is None
    assert status == "[slice] 本批未触发 test.full 闸门, 不落切片"
    assert not (root / "memory-bank" / "testing" / "baselines").exists()


def test_auto_attach_full_gate_reuse_does_not_touch_report(tmp_path: Path) -> None:
    root = _seed_root(tmp_path)
    reports = root / ".test-reports"
    reports.mkdir()
    (reports / "last.json").write_text("{broken", encoding="utf-8")

    rel, status = sa.auto_attach(root=root, full_gate_hit=True, full_gate_reuse_lines=["  - 闸门复用「test.full」: 凭据有效"])

    assert rel is None
    assert status == "[slice] 本轮闸门复用, 未真跑 full, 不落切片"
    assert not (root / "memory-bank" / "testing" / "baselines").exists()


def test_auto_attach_valid_writes_slice(tmp_path: Path) -> None:
    root = _seed_root(tmp_path)
    reports = root / ".test-reports"
    reports.mkdir()
    (reports / "last.json").write_text(json.dumps(_report(), ensure_ascii=False), encoding="utf-8")

    rel, status = sa.auto_attach(root=root, full_gate_hit=True, full_gate_reuse_lines=[])

    assert rel is not None and (root / rel).is_file()
    assert status == f"[slice] 已自动生成 {rel}"
    assert "本改动面" not in (root / rel).read_text(encoding="utf-8")


def test_auto_attach_missing_or_bad_report_raises(tmp_path: Path) -> None:
    root = _seed_root(tmp_path)
    with pytest.raises(sa.SliceError) as exc:
        sa.auto_attach(root=root, full_gate_hit=True, full_gate_reuse_lines=[])
    assert "last.json" in str(exc.value)

    reports = root / ".test-reports"
    reports.mkdir()
    (reports / "last.json").write_text("{broken", encoding="utf-8")
    with pytest.raises(sa.SliceError):
        sa.auto_attach(root=root, full_gate_hit=True, full_gate_reuse_lines=[])


def test_template_shape() -> None:
    text = REAL_TEMPLATE.read_text(encoding="utf-8")
    assert "本改动面" not in text
    assert "SLOT" not in text
    for key in PLACEHOLDERS:
        assert f"@@{key}@@" in text
    assert text.splitlines()[0] == "# @@TOTAL@@ —— @@TITLE@@"
