"""S3a 守阵 —— `_slice_auto.py` 的机械切片生成 (计划 26-12-06-0854 §04 S3)。

跑法: uv run pytest .commands/my-commit-flow/scripts/test_slice_auto.py -q --no-cov -n 0

只用 pytest tmp_path, 无网络 / 无子进程 / 不改真仓库, 真模板在位时读真 baseline.md,
仅单拷环境回退本文件内嵌的合成夹具; 所有落盘断言都限定在用例自己的 tmp_path 内 (-n 并行安全)。

## 测试计划(每个测试函数一条)
- test_render_valid / test_render_stamp_injection / test_render_invalid_reports_raise: 渲染面(含坏报告 SliceError)
- test_write_creates_once_and_refuses_overwrite: 落盘一次且拒覆盖(切片不可变)
- test_auto_attach_no_full_gate_does_not_touch_report / test_auto_attach_full_gate_reuse_does_not_touch_report
                                          两档跳过不读报告(复用信号来自命令报告 reused=True)
- test_auto_attach_selective_round_does_not_touch_report: S5/D12 选择化轮(drop_baseline_slice=True)
                                          第三档跳过: 不落切片、不读报告、返回空 path 让 prune 也跳过
- test_auto_attach_valid_writes_slice: 真跑 full / 采集轮落切片(默认 flag=False, 含旧报告口径)
- test_auto_attach_missing_or_bad_report_raises: 报告缺失/坏 JSON 停手
- test_template_shape: 模板占位符/无「本改动面」(本仓读真模板; 单拷环境回退内嵌等价合成夹具)
- test_prune_keeps_latest_n: 顶层按定宽前缀只留最新 N, 非切片名不动
- test_prune_clears_both_dirs_to_single_new_slice: 双目录裁剪到 1 条新切片 + attachments 全清
- test_prune_force_keeps_new_slice_even_when_sort_would_drop: 新切片强制纳入(R2, 排序不作用于它)
- test_prune_repeat_call_has_no_second_deletion: 重复调用无二次删除(幂等)
- test_prune_delete_error_raises_slice_error: 删除抛错按 SliceError 停手, 一行原因
- test_prune_rejects_bad_keep_recent: keep_recent 拒 0/负数/bool/字符串/浮点/None
- test_coverage_optional_allows_zero_statements: F-07 覆盖率字段可选时 statements=0 的报告通过切片校验
- test_coverage_required_rejects_zero_statements: F-07 覆盖率字段必填时 statements=0 被拒
- test_coverage_label_configurable: F-07 覆盖率口径标签可配置, 渲染行不再写死 statements
- test_prune_prints_victims_before_delete: F-08 裁剪前先打印将删清单, 再物理删除
- test_baseline_dir_confined_to_root: F19 baseline_dir 绝对路径/.. 穿越/非法字符在 render/write/prune 均抛 SliceError, 合法相对路径放行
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
# 合成夹具: 与真模板逐字等价, 供单拷环境(只带 commands 引擎 + 本包)自持渲染与形状断言。
SYNTHETIC_TEMPLATE = (
    "# @@TOTAL@@ —— @@TITLE@@\n"
    "\n"
    "> 摘要: @@SUMMARY@@\n"
    "> 基线时间: @@TIME@@\n"
    "\n"
    "## 验收数字\n"
    "\n"
    "@@NUMBERS@@\n"
)
PLACEHOLDERS = ("TOTAL", "TITLE", "SUMMARY", "TIME", "NUMBERS")

# 2b 去项目化: 本模块的路径/覆盖率口径由外置配置注入, 守阵统一用本仓原值回填。
REL_DIR = "memory-bank/testing/baselines"
DEFAULT_CFG = {
    "baseline_dir": REL_DIR,
    "baseline_template": ".agents/skills/memory-bank/templates/baseline.md",
    "report_rel": ".test-reports/last.json",
    "full_gate_task": "test.full",
    "coverage_required": True,
    "coverage_label": "statements",
}
sa.CFG = DEFAULT_CFG

HEAD = "a1b2c3d4e5f60718293a4b5c6d7e8f9012345678"
BRANCH = "feat/test-gate-coverage-slice"
REASON = "S3a 切片机械生成守阵"


def _seed_root(tmp_path: Path) -> Path:
    """私有根: REAL_TEMPLATE 在位时读真模板, 仅单拷环境回退等价合成夹具。"""
    template_dir = tmp_path / ".agents" / "skills" / "memory-bank" / "templates"
    template_dir.mkdir(parents=True, exist_ok=True)
    text = REAL_TEMPLATE.read_text(encoding="utf-8") if REAL_TEMPLATE.is_file() else SYNTHETIC_TEMPLATE
    (template_dir / "baseline.md").write_text(text, encoding="utf-8")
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

    assert f'commands run test.full` (提交闸门同款; reason={REASON})' in content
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

    rel, status = sa.auto_attach(root=root, full_gate_hit=False)

    assert rel is None
    assert status == "[slice] 本批未触发 test.full 闸门, 不落切片"
    assert not (root / "memory-bank" / "testing" / "baselines").exists()


def test_auto_attach_full_gate_reuse_does_not_touch_report(tmp_path: Path) -> None:
    root = _seed_root(tmp_path)
    reports = root / ".test-reports"
    reports.mkdir()
    (reports / "last.json").write_text("{broken", encoding="utf-8")

    rel, status = sa.auto_attach(root=root, full_gate_hit=True, full_gate_reused=True)

    assert rel is None
    assert status == "[slice] 本轮命令层复用, 未真跑 full, 不落切片"
    assert not (root / "memory-bank" / "testing" / "baselines").exists()


def test_auto_attach_selective_round_does_not_touch_report(tmp_path: Path) -> None:
    """S5/D12: 选择化轮不当基线 —— 跳过 attach 且不读报告, 返回空 path 连带 prune 也跳过。"""
    root = _seed_root(tmp_path)
    reports = root / ".test-reports"
    reports.mkdir()
    (reports / "last.json").write_text("{broken", encoding="utf-8")  # 读了就会炸

    rel, status = sa.auto_attach(
        root=root, full_gate_hit=True, drop_baseline_slice=True
    )

    assert rel is None
    assert status == "[slice] 选择化轮(不当基线), 不落切片"
    assert not (root / "memory-bank" / "testing" / "baselines").exists()


def test_auto_attach_valid_writes_slice(tmp_path: Path) -> None:
    root = _seed_root(tmp_path)
    reports = root / ".test-reports"
    reports.mkdir()
    (reports / "last.json").write_text(json.dumps(_report(), ensure_ascii=False), encoding="utf-8")

    rel, status = sa.auto_attach(root=root, full_gate_hit=True)

    assert rel is not None and (root / rel).is_file()
    assert status == f"[slice] 已自动生成 {rel}"
    assert "本改动面" not in (root / rel).read_text(encoding="utf-8")


def test_auto_attach_missing_or_bad_report_raises(tmp_path: Path) -> None:
    root = _seed_root(tmp_path)
    with pytest.raises(sa.SliceError) as exc:
        sa.auto_attach(root=root, full_gate_hit=True)
    assert "last.json" in str(exc.value)

    reports = root / ".test-reports"
    reports.mkdir()
    (reports / "last.json").write_text("{broken", encoding="utf-8")
    with pytest.raises(sa.SliceError):
        sa.auto_attach(root=root, full_gate_hit=True)


def test_template_shape() -> None:
    text = REAL_TEMPLATE.read_text(encoding="utf-8") if REAL_TEMPLATE.is_file() else SYNTHETIC_TEMPLATE
    assert "本改动面" not in text
    assert "SLOT" not in text
    for key in PLACEHOLDERS:
        assert f"@@{key}@@" in text
    assert text.splitlines()[0] == "# @@TOTAL@@ —— @@TITLE@@"


# ---------------------------------------------------------------- 自动裁剪(S1, 计划 26-12-11-1024)


def _seed_baselines(root: Path, tops: list[str], attached: list[str] | None = None) -> Path:
    """私有 baselines 根: 顶层放切片名文件 + attachments/ 放归档文件。"""
    base = root / REL_DIR
    base.mkdir(parents=True, exist_ok=True)
    for name in tops:
        (base / name).write_text(f"# {name}\n", encoding="utf-8")
    if attached:
        adir = base / "attachments"
        adir.mkdir(parents=True, exist_ok=True)
        for name in attached:
            (adir / name).write_text(f"# {name}\n", encoding="utf-8")
    return base


def _names(directory: Path) -> list[str]:
    return sorted(p.name for p in directory.iterdir() if p.is_file())


def test_prune_keeps_latest_n(tmp_path: Path) -> None:
    base = _seed_baselines(
        tmp_path,
        ["26-12-08-0900-auto-aaaaaaaa.md", "26-12-09-1000-auto-bbbbbbbb.md",
         "26-12-10-1100-auto-cccccccc.md", "26-12-11-1200-auto-dddddddd.md",
         "notes.md"],  # 非切片名不动
    )
    new_slice = f"{REL_DIR}/26-12-11-1200-auto-dddddddd.md"
    deleted, log = sa.prune_slices(tmp_path, 2, new_slice=new_slice)

    assert _names(base) == [
        "26-12-10-1100-auto-cccccccc.md", "26-12-11-1200-auto-dddddddd.md", "notes.md"
    ]
    assert deleted == [
        f"{REL_DIR}/26-12-08-0900-auto-aaaaaaaa.md",
        f"{REL_DIR}/26-12-09-1000-auto-bbbbbbbb.md",
    ]
    assert log == "[prune] 删除 2 条旧切片(顶层 2 / 归档 0), 保留最新 2 条"


def test_prune_clears_both_dirs_to_single_new_slice(tmp_path: Path) -> None:
    base = _seed_baselines(
        tmp_path,
        ["26-12-09-1000-auto-bbbbbbbb.md", "26-12-11-1200-auto-dddddddd.md"],
        ["old-a.md", "old-b.md", "old-c.md"],
    )
    new_slice = f"{REL_DIR}/26-12-11-1200-auto-dddddddd.md"
    deleted, log = sa.prune_slices(tmp_path, 1, new_slice=new_slice)

    assert _names(base) == ["26-12-11-1200-auto-dddddddd.md"]
    assert _names(base / "attachments") == []
    assert len(deleted) == 4
    assert log == "[prune] 删除 4 条旧切片(顶层 1 / 归档 3), 保留最新 1 条"


def test_prune_force_keeps_new_slice_even_when_sort_would_drop(tmp_path: Path) -> None:
    # backdated 新切片: 文件名前缀比旧的还旧, 纯排序会把它删掉 —— 强制纳入保留集(R2)
    base = _seed_baselines(
        tmp_path,
        ["26-12-01-0100-auto-11111111.md", "26-12-02-0200-auto-22222222.md"],
    )
    new_slice = f"{REL_DIR}/26-12-01-0100-auto-11111111.md"
    deleted, log = sa.prune_slices(tmp_path, 1, new_slice=new_slice)

    assert _names(base) == [
        "26-12-01-0100-auto-11111111.md", "26-12-02-0200-auto-22222222.md"
    ]
    assert deleted == []
    assert log == "[prune] 删除 0 条旧切片(顶层 0 / 归档 0), 保留最新 2 条"


def test_prune_repeat_call_has_no_second_deletion(tmp_path: Path) -> None:
    base = _seed_baselines(
        tmp_path,
        ["26-12-08-0900-auto-aaaaaaaa.md", "26-12-11-1200-auto-dddddddd.md"],
        ["old-a.md"],
    )
    new_slice = f"{REL_DIR}/26-12-11-1200-auto-dddddddd.md"
    first, first_log = sa.prune_slices(tmp_path, 1, new_slice=new_slice)
    assert len(first) == 2
    assert "删除 2 条" in first_log

    second, second_log = sa.prune_slices(tmp_path, 1, new_slice=new_slice)
    assert second == []
    assert second_log == "[prune] 删除 0 条旧切片(顶层 0 / 归档 0), 保留最新 1 条"
    assert _names(base) == ["26-12-11-1200-auto-dddddddd.md"]


def test_prune_delete_error_raises_slice_error(tmp_path: Path, monkeypatch) -> None:
    _seed_baselines(
        tmp_path,
        ["26-12-09-1000-auto-bbbbbbbb.md", "26-12-11-1200-auto-dddddddd.md"],
        ["old-a.md"],
    )
    real_unlink = Path.unlink

    def _locked_unlink(path: Path) -> None:
        if path.name == "old-a.md":
            raise OSError("占锁: 模拟 Windows 文件被占用")
        return real_unlink(path)

    monkeypatch.setattr(Path, "unlink", _locked_unlink)
    new_slice = f"{REL_DIR}/26-12-11-1200-auto-dddddddd.md"
    with pytest.raises(sa.SliceError) as exc:
        sa.prune_slices(tmp_path, 1, new_slice=new_slice)
    assert "删除旧切片失败" in str(exc.value) and "old-a.md" in str(exc.value)
    assert "\n" not in str(exc.value)
    monkeypatch.undo()


@pytest.mark.parametrize(
    "bad",
    [
        pytest.param(0, id="zero-deletes-new-slice"),
        pytest.param(-1, id="negative"),
        pytest.param(True, id="bool-is-int-subclass"),
        pytest.param("2", id="string"),
        pytest.param(1.5, id="float"),
        pytest.param(None, id="none"),
    ],
)
def test_prune_rejects_bad_keep_recent(tmp_path: Path, bad) -> None:
    base = _seed_baselines(tmp_path, ["26-12-11-1200-auto-dddddddd.md"])
    new_slice = f"{REL_DIR}/26-12-11-1200-auto-dddddddd.md"
    with pytest.raises(sa.SliceError) as exc:
        sa.prune_slices(tmp_path, bad, new_slice=new_slice)
    assert "keep_recent" in str(exc.value)
    assert "\n" not in str(exc.value)
    assert _names(base) == ["26-12-11-1200-auto-dddddddd.md"]  # 校验失败前不删任何东西


# ---------------------------------------------------------------- F-07 / F-08 行为级红绿
INSTANCE_CFG = DEFAULT_CFG


def test_coverage_optional_allows_zero_statements(tmp_path: Path) -> None:
    """F-07: coverage_required=false 时 statements=0 的报告必须通过切片校验。"""
    cfg = dict(INSTANCE_CFG, coverage_required=False)
    report = _report(statements=0, coverage_percent=0)
    rel, content = sa.render(report, root=_seed_root(tmp_path), cfg=cfg)
    assert rel.endswith(".md") and "statements `0`" in content


def test_coverage_required_rejects_zero_statements(tmp_path: Path) -> None:
    """F-07: coverage_required=true 时 statements=0 被拒(本仓回原值, 行为不变)。"""
    with pytest.raises(sa.SliceError) as exc:
        sa.render(_report(statements=0), root=_seed_root(tmp_path), cfg=INSTANCE_CFG)
    assert "statements" in str(exc.value)


def test_coverage_label_configurable(tmp_path: Path) -> None:
    """F-07: 覆盖率口径标签走配置键, 不再写死 statements。"""
    cfg = dict(INSTANCE_CFG, coverage_label="lines")
    _rel, content = sa.render(_report(), root=_seed_root(tmp_path), cfg=cfg)
    assert "(lines `21803`, missed `179`)" in content


def test_prune_prints_victims_before_delete(tmp_path: Path, capsys, monkeypatch) -> None:
    """F-08: 合成仓造出超出保留数的切片, 断言裁剪前先打印将删清单再删除。"""
    base = _seed_baselines(
        tmp_path,
        ["26-12-01-0100-auto-11111111.md", "26-12-02-0200-auto-22222222.md",
         "26-12-03-0300-auto-33333333.md"],
    )
    victim = "26-12-01-0100-auto-11111111.md"
    seen = {}
    real_unlink = Path.unlink

    def _spy_unlink(path: Path) -> None:
        if path.name == victim:
            seen["out"] = capsys.readouterr().out
            seen["existed"] = path.exists()
        return real_unlink(path)

    monkeypatch.setattr(Path, "unlink", _spy_unlink)
    new_slice = f"{REL_DIR}/26-12-03-0300-auto-33333333.md"
    deleted, _log = sa.prune_slices(tmp_path, 1, cfg=INSTANCE_CFG, new_slice=new_slice)

    assert f"{REL_DIR}/{victim}" in deleted
    assert "将删清单" in seen["out"] and victim in seen["out"], seen.get("out")
    assert seen["existed"] is True, "打印将删清单时目标必须还在盘上"
    assert not (base / victim).exists()


def test_baseline_dir_confined_to_root(tmp_path: Path) -> None:
    """F19: 外置 baseline_dir 绝对路径/.. 穿越/非法字符在 render/write/prune 均拒, 不落盘到仓库外。"""
    root = _seed_root(tmp_path)
    outside = tmp_path / "outside"
    outside.mkdir()
    bad_dirs = [
        str(outside),
        "../outside",
        f"{REL_DIR}/../../../outside",
        "C:/outside",
        "memory-bank/testing/baselines;bad",
        "memory-bank/testing/baselines$",
        ".",
    ]
    for bad in bad_dirs:
        cfg = dict(INSTANCE_CFG, baseline_dir=bad)
        for call in (lambda: sa.render(_report(), root=root, cfg=cfg),
                     lambda: sa.write(_report(), root=root, cfg=cfg),
                     lambda: sa.prune_slices(root, 1, cfg=cfg)):
            with pytest.raises(sa.SliceError):
                call()
        assert not list(outside.iterdir()), bad
    assert sa._confined_dir(root, REL_DIR) == (root / REL_DIR).resolve()
