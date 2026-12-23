"""doc-refs 认领链机械化守阵 (issue 26-10-31-2226-feat-kb-docrefs-bidirectional-automation)。

守什么: 认领链双向声明从「人记两处」变成「机器保证」之后的三个不变量 ——
1. 写入器对**空值占位行**(模板自带)必须原位并值, 绝不另插一行 (复发 8 的 md/HTML 两版形态);
2. gen_doc_map --check 必须把「多行 doc-refs meta / 多行 **Refs:**」判红 (复发 8 根因此前无机检,
   解析器 search()/dict(findall()) 对重复行静默塌缩);
3. kb.ref(set_doc_refs)必须 fail-fast: 目标未落盘整笔拒写 (复发 6「先回填后落盘」悬空窗口)、
   plans/reports 不作目标 (复发 5 收敛法)、声明方/目标已有重复声明行拒写。

检查器与命令实现: memory-bank skill 的 `scripts/_common.py`(md_set_refs/html_set_refs) /
`scripts/gen_doc_map.py`(check_duplicate_declarations) / `scripts/set_doc_refs.py`, 进程内 import
—— 本项目测试禁止起子进程。

## 测试计划

- test_md_set_refs_fills_empty_placeholder_in_place: 空 `**Refs:**` 占位行原位并值, 全文仅一行声明
- test_md_set_refs_merges_into_existing: 已有声明行并值不丢旧值, 仍仅一行
- test_html_set_refs_fills_empty_meta_in_place: 空 doc-refs meta 原位并值, 全文仅一处 meta
- test_doc_map_flags_duplicate_declarations: 多行声明判红(HTML doc-refs / doc-see + md), 干净目录无报
- test_set_doc_refs_claims_bidirectionally: 双向补链 + 幂等重跑无改动 + 声明各仅一处
- test_set_doc_refs_refuses_missing_target: 目标未落盘整笔拒写(复发 6), 声明方零改动
- test_set_doc_refs_refuses_frozen_targets: plans/ 与 reports/ 目标均拒绝 (复发 5 收敛法), 两侧逐字节不变
- test_set_doc_refs_refuses_task_yaml_target: --add 目标为 task YAML 拒写 (不把 **Refs:** 写进机器档案), 两侧逐字节不变
- test_set_doc_refs_refuses_task_yaml_declarer: --add 声明方为 task YAML 拒写, 两侧逐字节不变
- test_set_doc_refs_refuses_duplicate_declaration: 声明方已有重复 meta 拒写 (复发 8)
- test_set_doc_refs_see_is_one_way: --see 只写声明方 doc-see, 不补目标反向声明 (D6)
- test_set_doc_refs_see_allows_frozen_targets: --see 目标可指 plans/reports (不受 FROZEN_REF_DIRS 限制)
- test_set_doc_refs_see_allows_task_yaml_target: --see 目标可指 task YAML (报告 doc-see), 目标逐字节不变且仍可解析, 幂等
- test_set_doc_refs_see_refuses_missing_target: --see 目标未落盘整笔拒写零改动 (复发 6)
- test_set_doc_refs_see_refuses_refs_overlap: --see 与本件 doc-refs 重叠拒写 (相关与认领互斥)
- test_set_doc_refs_see_is_idempotent: --see 重跑幂等无改动
- test_set_doc_refs_see_refuses_add_and_see: --add 与 --see 双给 rc=1 零改动 (不静默取其一)
- test_set_doc_refs_see_refuses_md_declarer: md 声明方 rc=1 零改动 (声明方限 HTML 三形态, D8)
- test_set_doc_refs_see_refuses_outside_mb_and_self: 库外目标 / 自我引用两条预检各 rc=1 零改动
- test_set_doc_refs_see_refuses_duplicate_doc_see: 声明方两行 doc-see meta 拒写 (复发 8), 逐字未动
- test_set_doc_refs_see_merges_multiple_targets: --see a,b 逗号分隔两目标并入单一 meta 且顺序稳定
- test_set_doc_refs_see_refuses_no_reverse: --see 与 --no-reverse 同给 rc=1 零改动 (互斥纪律)
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
SKILL_SCRIPTS = ROOT / ".agents" / "skills" / "memory-bank" / "scripts"
sys.path.insert(0, str(SKILL_SCRIPTS))

from _common import html_set_refs, md_set_refs  # noqa: E402
from gen_doc_map import check_duplicate_declarations  # noqa: E402
import set_doc_refs as sdr  # noqa: E402

ISSUE_HTML = """<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="UTF-8">
<meta name="issue-status" content="Open">
<meta name="doc-topic" content="t">
<meta name="doc-refs" content="">
<meta name="doc-updated" content="26-10-31-2340">
</head>
<body></body>
</html>
"""

PLAN_SEE_HTML = """<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="UTF-8">
<meta name="doc-type" content="plan">
<meta name="doc-topic" content="t">
<meta name="doc-status" content="Open">
<meta name="doc-added" content="26-12-13-1000">
<meta name="doc-updated" content="26-12-13-1000">
<meta name="doc-refs" content="{refs}">
<meta name="doc-see" content="{see}">
<title>stub plan</title>
</head>
<body></body>
</html>
"""

TASK_MD = """# 26-10-31-demo — demo

**Status:** In Progress
**Added:** 2026-10-31 00:17
**Updated:** 2026-10-31 00:17
**Summary:** demo
**Topics:** demo
**Refs:**

## 原始请求
"""

TASK_YAML = """key: demo
topic: demo
plan: ''
issues: []
status: Open
steps_provisional: true
steps: []
events: []
hold: ''
checksum: deadbeef
"""


def _mb(tmp_path: Path) -> tuple[Path, Path]:
    root = tmp_path
    mb = root / "memory-bank"
    for sub in ("issues", "tasks", "plans", "reports"):
        (mb / sub).mkdir(parents=True, exist_ok=True)
    return root, mb


def test_md_set_refs_fills_empty_placeholder_in_place() -> None:
    out = md_set_refs(TASK_MD, "memory-bank/issues/x.html")
    lines = [ln for ln in out.splitlines() if ln.startswith("**Refs:**")]
    assert len(lines) == 1, f"声明必须只有一行, 实得 {len(lines)}"
    assert lines[0] == "**Refs:** memory-bank/issues/x.html"
    assert md_set_refs(out, "memory-bank/issues/x.html") == out  # 幂等


def test_md_set_refs_merges_into_existing() -> None:
    text = TASK_MD.replace("**Refs:**\n", "**Refs:** memory-bank/issues/a.html\n")
    out = md_set_refs(text, "memory-bank/issues/b.html")
    lines = [ln for ln in out.splitlines() if ln.startswith("**Refs:**")]
    assert len(lines) == 1
    assert "memory-bank/issues/a.html" in lines[0] and "memory-bank/issues/b.html" in lines[0]


def test_html_set_refs_fills_empty_meta_in_place() -> None:
    out = html_set_refs(ISSUE_HTML, "memory-bank/tasks/x.md")
    metas = [ln for ln in out.splitlines() if '<meta name="doc-refs"' in ln]
    assert len(metas) == 1, f"meta 必须只有一处, 实得 {len(metas)}"
    assert 'content="memory-bank/tasks/x.md"' in metas[0]
    assert html_set_refs(out, "memory-bank/tasks/x.md") == out  # 幂等


def test_doc_map_flags_duplicate_declarations(tmp_path: Path) -> None:
    root, mb = _mb(tmp_path)
    assert check_duplicate_declarations(mb) == []  # 干净目录
    (mb / "issues" / "bad.html").write_text(
        ISSUE_HTML.replace(
            '<meta name="doc-refs" content="">',
            '<meta name="doc-refs" content="">\n<meta name="doc-refs" content="memory-bank/tasks/x.md">'
        ).replace(
            "</head>",
            '<meta name="doc-see" content="">\n<meta name="doc-see" content="memory-bank/plans/p.html">\n</head>'
        ),
        encoding="utf-8"
    )
    (mb / "tasks" / "bad.md").write_text(TASK_MD + "**Refs:** memory-bank/issues/bad.html\n", encoding="utf-8")
    problems = check_duplicate_declarations(mb)
    assert len(problems) == 3, problems  # doc-refs 多行 + doc-see 多行 + md **Refs:** 多行
    joined = "\n".join(problems)
    assert "issues/bad.html" in joined and "tasks/bad.md" in joined
    assert "doc-see" in joined  # doc-see 与 doc-refs 同口径判红
    assert "复发 8" in joined  # 报错必须指向病根形态, 不只报条数


def test_set_doc_refs_claims_bidirectionally(tmp_path: Path, capsys) -> None:
    root, mb = _mb(tmp_path)
    issue = mb / "issues" / "i.html"
    task = mb / "tasks" / "t.md"
    issue.write_text(ISSUE_HTML, encoding="utf-8")
    task.write_text(TASK_MD, encoding="utf-8")
    rc = sdr.main(["--root", str(root), str(issue), "--add", "memory-bank/tasks/t.md"])
    assert rc == 0
    issue_text = issue.read_text(encoding="utf-8")
    task_text = task.read_text(encoding="utf-8")
    assert 'content="memory-bank/tasks/t.md"' in issue_text
    assert "**Refs:** memory-bank/issues/i.html" in task_text
    assert len([ln for ln in issue_text.splitlines() if '<meta name="doc-refs"' in ln]) == 1
    assert len([ln for ln in task_text.splitlines() if ln.startswith("**Refs:**")]) == 1
    capsys.readouterr()
    rc2 = sdr.main(["--root", str(root), str(issue), "--add", "memory-bank/tasks/t.md"])
    assert rc2 == 0  # 幂等重跑
    assert "幂等, 无改动" in capsys.readouterr().out


def test_set_doc_refs_refuses_missing_target(tmp_path: Path) -> None:
    root, mb = _mb(tmp_path)
    issue = mb / "issues" / "i.html"
    issue.write_text(ISSUE_HTML, encoding="utf-8")
    before = issue.read_text(encoding="utf-8")
    rc = sdr.main(["--root", str(root), str(issue), "--add", "memory-bank/tasks/not-yet.md"])
    assert rc == 1
    assert issue.read_text(encoding="utf-8") == before, "拒写时声明方必须零改动 (复发 6 拦截)"


@pytest.mark.parametrize(("subdir", "name"), [("plans", "p.html"), ("reports", "r.html")])
def test_set_doc_refs_refuses_frozen_targets(tmp_path: Path, subdir: str, name: str) -> None:
    root, mb = _mb(tmp_path)
    issue = mb / "issues" / "i.html"
    target = mb / subdir / name
    issue.write_text(ISSUE_HTML, encoding="utf-8")
    target.write_text(PLAN_SEE_HTML.format(refs="", see=""), encoding="utf-8")
    issue_before = issue.read_text(encoding="utf-8")
    target_before = target.read_text(encoding="utf-8")
    rc = sdr.main(["--root", str(root), str(issue), "--add", f"memory-bank/{subdir}/{name}"])
    assert rc == 1
    assert issue.read_text(encoding="utf-8") == issue_before, "拒写时声明方必须逐字节不变"
    assert target.read_text(encoding="utf-8") == target_before, "拒写时目标必须逐字节不变"


def test_set_doc_refs_refuses_task_yaml_target(tmp_path: Path, capsys) -> None:
    """--add 目标为 task YAML: 拒写, 不把 md **Refs:** 行写进机器档案 (issue 26-12-20-2028)。"""
    root, mb = _mb(tmp_path)
    report = mb / "reports" / "r.html"
    task = mb / "tasks" / "26-12-11-1652-docs-x.yaml"
    report.write_text(PLAN_SEE_HTML.format(refs="", see=""), encoding="utf-8")
    task.write_text(TASK_YAML, encoding="utf-8")
    report_before = report.read_text(encoding="utf-8")
    task_before = task.read_text(encoding="utf-8")
    rc = sdr.main(["--root", str(root), str(report), "--add", "memory-bank/tasks/26-12-11-1652-docs-x.yaml"])
    assert rc == 1
    assert "refs 目标不能是 task YAML" in capsys.readouterr().err
    assert report.read_text(encoding="utf-8") == report_before, "拒写时声明方必须逐字节不变"
    assert task.read_text(encoding="utf-8") == task_before, "拒写时 task YAML 必须逐字节不变"
    assert yaml.safe_load(task.read_text(encoding="utf-8"))["key"] == "demo"


def test_set_doc_refs_refuses_task_yaml_declarer(tmp_path: Path, capsys) -> None:
    """--add 声明方为 task YAML: 拒写, 不往机器档案里塞 md **Refs:** 行。"""
    root, mb = _mb(tmp_path)
    task = mb / "tasks" / "26-12-11-1652-docs-x.yaml"
    issue = mb / "issues" / "i.html"
    task.write_text(TASK_YAML, encoding="utf-8")
    issue.write_text(ISSUE_HTML, encoding="utf-8")
    task_before = task.read_text(encoding="utf-8")
    issue_before = issue.read_text(encoding="utf-8")
    rc = sdr.main(["--root", str(root), str(task), "--add", "memory-bank/issues/i.html"])
    assert rc == 1
    assert "声明方不能是 task YAML" in capsys.readouterr().err
    assert task.read_text(encoding="utf-8") == task_before, "拒写时声明方必须逐字节不变"
    assert issue.read_text(encoding="utf-8") == issue_before, "拒写时目标必须逐字节不变"
    assert yaml.safe_load(task.read_text(encoding="utf-8"))["key"] == "demo"


def test_set_doc_refs_refuses_duplicate_declaration(tmp_path: Path) -> None:
    root, mb = _mb(tmp_path)
    issue = mb / "issues" / "bad.html"
    task = mb / "tasks" / "t.md"
    issue.write_text(
        ISSUE_HTML.replace(
            '<meta name="doc-refs" content="">',
            '<meta name="doc-refs" content="">\n<meta name="doc-refs" content="memory-bank/tasks/t.md">'
        ),
        encoding="utf-8"
    )
    task.write_text(TASK_MD, encoding="utf-8")
    before = issue.read_text(encoding="utf-8")
    rc = sdr.main(["--root", str(root), str(issue), "--add", "memory-bank/tasks/t.md"])
    assert rc == 1
    assert issue.read_text(encoding="utf-8") == before


def test_set_doc_refs_see_is_one_way(tmp_path: Path) -> None:
    """--see 只写声明方 doc-see, 绝不补目标反向声明 (D6: 相关是事实, 单向)。"""
    root, mb = _mb(tmp_path)
    src = mb / "plans" / "a.html"
    dst = mb / "issues" / "b.html"
    src.write_text(PLAN_SEE_HTML.format(refs="", see=""), encoding="utf-8")
    dst.write_text(ISSUE_HTML, encoding="utf-8")
    before = dst.read_text(encoding="utf-8")
    rc = sdr.main(["--root", str(root), str(src), "--see", "memory-bank/issues/b.html"])
    assert rc == 0
    assert 'content="memory-bank/issues/b.html"' in src.read_text(encoding="utf-8")
    assert dst.read_text(encoding="utf-8") == before, "目标件不得被反向写入"


def test_set_doc_refs_see_allows_frozen_targets(tmp_path: Path) -> None:
    """--see 目标可指 plans/reports (不受 FROZEN_REF_DIRS 限制), 且同样不碰目标。"""
    root, mb = _mb(tmp_path)
    src = mb / "issues" / "a.html"
    tgt = mb / "plans" / "p.html"
    src.write_text(ISSUE_HTML, encoding="utf-8")
    tgt.write_text(PLAN_SEE_HTML.format(refs="", see=""), encoding="utf-8")
    before = tgt.read_text(encoding="utf-8")
    rc = sdr.main(["--root", str(root), str(src), "--see", "memory-bank/plans/p.html"])
    assert rc == 0
    assert 'content="memory-bank/plans/p.html"' in src.read_text(encoding="utf-8")
    assert tgt.read_text(encoding="utf-8") == before


def test_set_doc_refs_see_allows_task_yaml_target(tmp_path: Path, capsys) -> None:
    """--see 目标可指 task YAML (报告 doc-see 挂 task 档案): 成功, 目标逐字节不变且仍可解析, 重跑幂等。"""
    root, mb = _mb(tmp_path)
    report = mb / "reports" / "r.html"
    task = mb / "tasks" / "26-12-11-1652-docs-x.yaml"
    report.write_text(PLAN_SEE_HTML.format(refs="", see=""), encoding="utf-8")
    task.write_text(TASK_YAML, encoding="utf-8")
    task_before = task.read_text(encoding="utf-8")
    argv = ["--root", str(root), str(report), "--see", "memory-bank/tasks/26-12-11-1652-docs-x.yaml"]
    rc = sdr.main(argv)
    assert rc == 0
    report_after = report.read_text(encoding="utf-8")
    see_lines = [ln for ln in report_after.splitlines() if '<meta name="doc-see"' in ln]
    assert len(see_lines) == 1, f"doc-see 必须只有一行: {see_lines}"
    assert "memory-bank/tasks/26-12-11-1652-docs-x.yaml" in see_lines[0]
    assert task.read_text(encoding="utf-8") == task_before, "单向相关引用不得改目标件"
    assert yaml.safe_load(task.read_text(encoding="utf-8"))["key"] == "demo"
    capsys.readouterr()
    assert sdr.main(argv) == 0
    assert report.read_text(encoding="utf-8") == report_after
    assert "幂等, 无改动" in capsys.readouterr().out


def test_set_doc_refs_see_refuses_missing_target(tmp_path: Path) -> None:
    """--see 目标未落盘: 整笔拒写, 声明方零改动 (复发 6 同款 fail-fast)。"""
    root, mb = _mb(tmp_path)
    src = mb / "plans" / "a.html"
    src.write_text(PLAN_SEE_HTML.format(refs="", see=""), encoding="utf-8")
    before = src.read_text(encoding="utf-8")
    rc = sdr.main(["--root", str(root), str(src), "--see", "memory-bank/issues/nope.html"])
    assert rc == 1
    assert src.read_text(encoding="utf-8") == before


def test_set_doc_refs_see_refuses_refs_overlap(tmp_path: Path) -> None:
    """--see 与本件 doc-refs 重叠: 拒写 (相关与认领互斥)。"""
    root, mb = _mb(tmp_path)
    src = mb / "plans" / "a.html"
    dst = mb / "issues" / "b.html"
    src.write_text(PLAN_SEE_HTML.format(refs="memory-bank/issues/b.html", see=""), encoding="utf-8")
    dst.write_text(ISSUE_HTML, encoding="utf-8")
    before = src.read_text(encoding="utf-8")
    rc = sdr.main(["--root", str(root), str(src), "--see", "memory-bank/issues/b.html"])
    assert rc == 1
    assert src.read_text(encoding="utf-8") == before


def test_set_doc_refs_see_is_idempotent(tmp_path: Path, capsys) -> None:
    """--see 重跑幂等: 第二次零改动, 且 meta 仍只有一处声明。"""
    root, mb = _mb(tmp_path)
    src = mb / "plans" / "a.html"
    dst = mb / "issues" / "b.html"
    src.write_text(PLAN_SEE_HTML.format(refs="", see=""), encoding="utf-8")
    dst.write_text(ISSUE_HTML, encoding="utf-8")
    argv = ["--root", str(root), str(src), "--see", "memory-bank/issues/b.html"]
    assert sdr.main(argv) == 0
    first = src.read_text(encoding="utf-8")
    capsys.readouterr()
    assert sdr.main(argv) == 0
    assert src.read_text(encoding="utf-8") == first
    assert "幂等, 无改动" in capsys.readouterr().out
    assert len([ln for ln in first.splitlines() if '<meta name="doc-see"' in ln]) == 1


def test_set_doc_refs_see_refuses_add_and_see(tmp_path: Path, capsys) -> None:
    """--add 与 --see 双给: rc=1 且声明方零改动 (两模式互斥, 不静默取其一)。"""
    root, mb = _mb(tmp_path)
    src = mb / "plans" / "a.html"
    dst = mb / "issues" / "b.html"
    src.write_text(PLAN_SEE_HTML.format(refs="", see=""), encoding="utf-8")
    dst.write_text(ISSUE_HTML, encoding="utf-8")
    before = src.read_text(encoding="utf-8")
    rc = sdr.main(
        [
            "--root",
            str(root),
            str(src),
            "--add",
            "memory-bank/issues/b.html",
            "--see",
            "memory-bank/issues/b.html",
        ]
    )
    assert rc == 1
    assert "互斥" in capsys.readouterr().err
    assert src.read_text(encoding="utf-8") == before, "双给时必须零改动 (两模式都未走写盘)"


def test_set_doc_refs_see_refuses_md_declarer(tmp_path: Path, capsys) -> None:
    """--see 声明方限 HTML 三形态 (D8): md 声明方 rc=1 零改动 (写进 md 会永久隐形于 collect_see)。"""
    root, mb = _mb(tmp_path)
    src = mb / "tasks" / "t.md"
    dst = mb / "issues" / "b.html"
    src.write_text(TASK_MD, encoding="utf-8")
    dst.write_text(ISSUE_HTML, encoding="utf-8")
    before = src.read_text(encoding="utf-8")
    rc = sdr.main(["--root", str(root), str(src), "--see", "memory-bank/issues/b.html"])
    assert rc == 1
    assert "HTML 三形态" in capsys.readouterr().err
    assert src.read_text(encoding="utf-8") == before


def test_set_doc_refs_see_refuses_outside_mb_and_self(tmp_path: Path, capsys) -> None:
    """--see 另两条预检: 库外目标 (仓内库外) / 自我引用, 均 rc=1 零改动 (writer 早失败)。"""
    root, mb = _mb(tmp_path)
    src = mb / "plans" / "a.html"
    src.write_text(PLAN_SEE_HTML.format(refs="", see=""), encoding="utf-8")
    (root / "AGENTS.md").write_text("# AGENTS\n", encoding="utf-8")
    before = src.read_text(encoding="utf-8")

    rc = sdr.main(["--root", str(root), str(src), "--see", "AGENTS.md"])
    assert rc == 1
    assert "不在 memory-bank 内" in capsys.readouterr().err
    assert src.read_text(encoding="utf-8") == before

    rc = sdr.main(["--root", str(root), str(src), "--see", "memory-bank/plans/a.html"])
    assert rc == 1
    assert "自我引用" in capsys.readouterr().err
    assert src.read_text(encoding="utf-8") == before


def test_set_doc_refs_see_refuses_duplicate_doc_see(tmp_path: Path, capsys) -> None:
    """声明方已有两行 doc-see meta: 拒写 (复发 8), 声明方逐字未动。

    与 --add 的 test_set_doc_refs_refuses_duplicate_declaration 对称 —— _run_see 的 self_dups 守卫
    被删时会在首条空 meta 上并值后假成功, 本用例拦截。
    """
    root, mb = _mb(tmp_path)
    src = mb / "plans" / "a.html"
    dst = mb / "issues" / "b.html"
    html = PLAN_SEE_HTML.format(refs="", see="").replace(
        '<meta name="doc-see" content="">',
        '<meta name="doc-see" content="">\n<meta name="doc-see" content="memory-bank/issues/b.html">',
    )
    src.write_text(html, encoding="utf-8")
    dst.write_text(ISSUE_HTML, encoding="utf-8")
    before = src.read_text(encoding="utf-8")
    rc = sdr.main(["--root", str(root), str(src), "--see", "memory-bank/issues/b.html"])
    assert rc == 1
    assert "doc-see" in capsys.readouterr().err
    assert src.read_text(encoding="utf-8") == before, "重复声明拒写时声明方必须逐字未动"


def test_set_doc_refs_see_merges_multiple_targets(tmp_path: Path) -> None:
    """--see a,b 逗号分隔多目标: split_refs + html_set_see 逐目标并入单一 meta, 顺序稳定。"""
    root, mb = _mb(tmp_path)
    src = mb / "plans" / "a.html"
    b = mb / "issues" / "b.html"
    c = mb / "issues" / "c.html"
    src.write_text(PLAN_SEE_HTML.format(refs="", see=""), encoding="utf-8")
    b.write_text(ISSUE_HTML, encoding="utf-8")
    c.write_text(ISSUE_HTML, encoding="utf-8")
    b_before, c_before = b.read_text(encoding="utf-8"), c.read_text(encoding="utf-8")
    rc = sdr.main([
        "--root",
        str(root),
        str(src),
        "--see",
        "memory-bank/issues/b.html,memory-bank/issues/c.html",
    ])
    assert rc == 0
    see_lines = [ln for ln in src.read_text(encoding="utf-8").splitlines() if '<meta name="doc-see"' in ln]
    assert len(see_lines) == 1, f"多目标必须并进同一行 doc-see: {see_lines}"
    assert see_lines[0].index("issues/b.html") < see_lines[0].index("issues/c.html"), "顺序须稳定"
    assert 'content="memory-bank/issues/b.html, memory-bank/issues/c.html"' in see_lines[0]
    assert b.read_text(encoding="utf-8") == b_before and c.read_text(encoding="utf-8") == c_before, "单向不碰目标"


def test_set_doc_refs_see_refuses_no_reverse(tmp_path: Path, capsys) -> None:
    """--see + --no-reverse: rc=1 零改动 (--no-reverse 仅 --add 有意义, --see 本就单向)。"""
    root, mb = _mb(tmp_path)
    src = mb / "plans" / "a.html"
    dst = mb / "issues" / "b.html"
    src.write_text(PLAN_SEE_HTML.format(refs="", see=""), encoding="utf-8")
    dst.write_text(ISSUE_HTML, encoding="utf-8")
    before = src.read_text(encoding="utf-8")
    rc = sdr.main(["--root", str(root), str(src), "--see", "memory-bank/issues/b.html", "--no-reverse"])
    assert rc == 1
    assert "no-reverse" in capsys.readouterr().err
    assert src.read_text(encoding="utf-8") == before
