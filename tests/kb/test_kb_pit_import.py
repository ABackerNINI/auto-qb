"""Unit tests for the markdown-to-yaml pitfall importer (plan 26-12-04-0912 importer row).

Samples are small but keep the real legacy shapes: multi-entry `###` files, `##`
trio sections, pure structural sections, long-tail fields, missing trigger words,
and an over-long fix. All filesystem work uses tmp_path; no git subprocess is
started (the sidefx guard only allows node).

## 测试计划

- test_parse_h3_multi_entry_ids_unique: 同一文件两个 ### 条目 -> 两条解析结果，标题取各自 ### 标题，id 全异
- test_h2_trio_section_and_structural_notes: ## 三件套算条目，纯结构节并入 notes，不另起条目
- test_longtail_and_recurrence_go_to_notes: 长尾字段与复发原文收进 notes，recurrence_log 为空
- test_missing_triggers_padded_and_suspicious: 触发词不足 3 个 -> 标题派生补齐并记入 suspicious
- test_overlong_fix_flagged_and_kept: 超 2000 字符 fix 原样保留并打 overlong 标记
- test_char_conservation_and_l1_roundtrip: 同源三字段字符守恒 100%（占位单列），生成 yaml 可被解析内核过 L1
- test_no_guard_reason_when_guard_absent: 无守阵条目 guard=null 且 no_guard_reason 非空
- test_run_import_writes_yaml_and_stats: 真跑写出一条一 yaml，统计与类分布正确，md 不删
- test_dry_run_writes_nothing_and_matches_stats: --dry-run 不写盘且统计与真跑一致
- test_rerun_is_idempotent: 重跑覆盖同批文件，不产生重复条目
- test_l1_rejection_is_counted: L1 红的条目拒写并计入 rejected
- test_run_import_waives_only_overlong_fix: 超长 fix 豁免放行（进 overlong_fix），其它 L1 仍拒；过滤写反即拒
- test_report_path_writes_json_only_when_not_dry_run: report_path 真写 JSON，dry-run + report_path 零写盘（含目录）
- test_import_stats_three_audit_lists: 可疑件 / 超 2000 字件 / 无守阵件三类清单在 stats 层计数准确
- test_conservation_rate_has_discriminating_threshold_and_readback: 94.9% 不达阈值 / 100% 达阈值，读回 YAML 字符数对账
- test_run_import_dedups_triggers_globally: 同类触发词全局先到先得去重，check_cross 零 (class, trigger) 撞词
- test_real_data_tree_has_no_unwaived_l1_or_l2_problems: 真实 _data 逐条 L1 零问题（超长 id 集合 ⊆ 已知 3 条），全库 check_cross 零问题
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

_SCRIPT_DIR = Path(__file__).resolve().parents[2] / ".agents" / "skills" / "memory-bank" / "scripts"
if str(_SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPT_DIR))

import pitfall_import as pi
import pitfall_store as ps

HEADER = "# 样本主题\n\n> 摘要: 一段中文摘要。\n> 触发: 词一, 词二, 词三\n\n"


def _write(tmp_path: Path, rel: str, text: str) -> Path:
    path = tmp_path / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def _sample_repo(tmp_path: Path) -> Path:
    _write(tmp_path, "memory-bank/pitfalls/testing/_data_placeholder", "")
    _write(tmp_path, "memory-bank/pitfalls/_data/_tags.yaml", "tags:\n  - name: tbd\n    axis: 现象\n    desc: 占位\n")
    return tmp_path


# --------------------------------------------------------------------------- parsing boundaries


def test_parse_h3_multi_entry_ids_unique():
    text = HEADER + """### 断言写成恒真
- **触发**: 写断言时。
- **判别**: 断言恒为真。
- **处置**: 改成等值比较。

### 桩太瞬时测不出顺序
- **触发**: 写顺序断言时。
- **判别**: 桩瞬时。
- **处置**: 人为造慢。
"""
    entries = pi.parse_markdown(text, class_name="testing", file_slug="assertions", rel_path="x.md")
    assert len(entries) == 2
    assert [e.title for e in entries] == ["断言写成恒真", "桩太瞬时测不出顺序"]
    assert len({e.id for e in entries}) == 2
    assert all(e.id.startswith("assertions-") for e in entries)
    assert all(len(e.triggers) >= ps.TRIGGERS_MIN for e in entries)


def test_h2_trio_section_and_structural_notes():
    text = HEADER + """## 症状与判据
- **触发**: 遇到解析失败。
- **判别**: 看配置格式。
- **处置**: 从格式反推字段。

## 规程单点
这里只是结构说明，没有三件套字段。
"""
    entries = pi.parse_markdown(text, class_name="backend", file_slug="format-driven", rel_path="x.md")
    assert len(entries) == 1
    assert "规程单点" in entries[0].notes
    assert "结构说明" in entries[0].notes
    assert entries[0].title == "样本主题"


def test_longtail_and_recurrence_go_to_notes():
    text = HEADER + """### 一条带长尾字段的坑
- **触发**: 命中长尾字段。
- **判别**: 看 notes。
- **处置**: 统一收 notes。
- **同族**: 另一个主题。
- **复发**: 0 无复发。
"""
    entries = pi.parse_markdown(text, class_name="kb", file_slug="longtail", rel_path="x.md")
    assert len(entries) == 1
    assert "同族: 另一个主题" in entries[0].notes
    assert "复发: 0 无复发" in entries[0].notes
    assert entries[0].recurrence_log == []


def test_missing_triggers_padded_and_suspicious():
    text = "# 样本主题\n\n> 摘要: 摘要。\n\n### 触发词不足的条目\n- **触发**: 只有一个词\n- **判别**: 判别文本。\n- **处置**: 处置文本。\n"
    entries = pi.parse_markdown(text, class_name="docs", file_slug="few-triggers", rel_path="x.md")
    assert len(entries) == 1
    assert len(entries[0].triggers) >= ps.TRIGGERS_MIN
    assert any("触发词不足" in reason for reason in entries[0].suspicious)


def test_overlong_fix_flagged_and_kept():
    long_fix = "冗长的处置文本。" * 260
    assert len(long_fix) > ps.FIX_MAX_CHARS
    text = HEADER + "### 超长处置\n- **触发**: 长处置。\n- **判别**: 长处置。\n- **处置**: " + long_fix + "\n"
    entries = pi.parse_markdown(text, class_name="ops", file_slug="long-fix", rel_path="x.md")
    assert len(entries) == 1
    assert entries[0].overlong_fix is True
    assert len(entries[0].fix) == len(long_fix)


# --------------------------------------------------------------------------- L1 / conservation


def test_char_conservation_and_l1_roundtrip():
    text = HEADER + """### 字符守恒样本
- **触发**: 命中守恒。
- **判别**: 数三字段字符。
- **处置**: 原样写入 yaml。
"""
    entries = pi.parse_markdown(text, class_name="git", file_slug="conserve", rel_path="x.md")
    entry = entries[0]
    assert entry.orig_tri_chars == entry.matched_tri_chars == entry.yaml_tri_chars
    assert entry.placeholder_added_chars == 0
    assert entry.matched_tri_chars == len(entry.trigger) + len(entry.diagnose) + len(entry.fix)
    loaded, problems = ps.parse_entry_text(
        pi._dump(entry.to_data()), path="git/conserve.yaml", stem=entry.id, class_dir="git"
    )
    assert not problems
    assert not ps.check_entry(loaded)


def test_no_guard_reason_when_guard_absent():
    text = HEADER + """### 没有守阵的条目
- **触发**: 无守阵。
- **判别**: 看理由。
- **处置**: 填 no_guard_reason。
"""
    entries = pi.parse_markdown(text, class_name="web-ui", file_slug="no-guard", rel_path="x.md")
    entry = entries[0]
    assert entry.guard is None
    assert entry.no_guard_reason
    loaded, problems = ps.parse_entry_text(
        pi._dump(entry.to_data()), path="web-ui/no-guard.yaml", stem=entry.id, class_dir="web-ui"
    )
    assert not problems
    assert not ps.check_entry(loaded)


# --------------------------------------------------------------------------- run_import


def test_run_import_writes_yaml_and_stats(tmp_path: Path):
    _sample_repo(tmp_path)
    _write(
        tmp_path, "memory-bank/pitfalls/testing/sample.md", HEADER + """### 第一条
- **触发**: 写第一条。
- **判别**: 判别一。
- **处置**: 处置一。
- **守阵**: tests/unit/test_a.py::test_a

### 第二条
- **触发**: 写第二条。
- **判别**: 判别二。
- **处置**: 处置二。
"""
    )
    stats = pi.run_import(tmp_path, tmp_path / "memory-bank/pitfalls/_data")
    assert stats.entries_written == 2
    assert stats.class_counts == {"testing": 2}
    assert stats.multi_entry_files == 1
    assert (tmp_path / "memory-bank/pitfalls/testing/sample.md").is_file()
    written = sorted((tmp_path / "memory-bank/pitfalls/_data/testing").glob("*.yaml"))
    assert len(written) == 2
    assert all(p.stem in stats.written_ids for p in written)


def test_dry_run_writes_nothing_and_matches_stats(tmp_path: Path):
    _sample_repo(tmp_path)
    src = HEADER + """### 唯一条目
- **触发**: 命中。
- **判别**: 判别。
- **处置**: 处置。
"""
    _write(tmp_path, "memory-bank/pitfalls/kb/dry.md", src)
    out = tmp_path / "memory-bank/pitfalls/_data"
    dry = pi.run_import(tmp_path, out, dry_run=True)
    assert not list((out / "kb").glob("*.yaml"))
    real = pi.run_import(tmp_path, out)
    assert dry.as_dict() == {**real.as_dict(), "dry_run": True}
    assert len(list((out / "kb").glob("*.yaml"))) == 1


def test_rerun_is_idempotent(tmp_path: Path):
    _sample_repo(tmp_path)
    _write(
        tmp_path, "memory-bank/pitfalls/docs/idem.md", HEADER + """### 幂等条目
- **触发**: 重跑。
- **判别**: 覆盖。
- **处置**: 不重复。
"""
    )
    out = tmp_path / "memory-bank/pitfalls/_data"
    first = pi.run_import(tmp_path, out)
    blobs = {p.name: p.read_text(encoding="utf-8") for p in (out / "docs").glob("*.yaml")}
    second = pi.run_import(tmp_path, out)
    assert first.entries_written == second.entries_written == 1
    assert {p.name: p.read_text(encoding="utf-8") for p in (out / "docs").glob("*.yaml")} == blobs
    assert len(second.written_ids) == len(set(second.written_ids))


def test_l1_rejection_is_counted(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    _sample_repo(tmp_path)
    _write(
        tmp_path, "memory-bank/pitfalls/ops/reject.md", HEADER + """### 被拒条目
- **触发**: 红验。
- **判别**: 人造 L1 红。
- **处置**: 不计入写入。
"""
    )
    original = pi._l1_problems

    def fake(entry: pi.SourceEntry) -> list[str]:
        return ["synthetic L1 failure"] if entry.id == "reject" else original(entry)

    monkeypatch.setattr(pi, "_l1_problems", fake)
    stats = pi.run_import(tmp_path, tmp_path / "memory-bank/pitfalls/_data")
    assert stats.entries_written == 0
    assert stats.entries_rejected == 1
    assert stats.rejected[0]["id"] == "reject"


def test_run_import_waives_only_overlong_fix(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    _sample_repo(tmp_path)
    long_fix = "冗长的处置文本。" * 260
    assert len(long_fix) > ps.FIX_MAX_CHARS
    _write(
        tmp_path,
        "memory-bank/pitfalls/ops/long-fix.md",
        HEADER + "### 超长处置\n- **触发**: 长处置。\n- **判别**: 长处置。\n- **处置**: " + long_fix + "\n",
    )
    _write(
        tmp_path,
        "memory-bank/pitfalls/ops/other-l1.md",
        HEADER + "### 其它 L1 红\n- **触发**: 红验。\n- **判别**: 人造问题。\n- **处置**: 拒绝写入。\n",
    )
    original = pi._l1_problems

    def fake(entry: pi.SourceEntry) -> list[str]:
        problems = original(entry)
        if entry.id == "other-l1":
            problems.append("ops/other-l1.yaml: status must be one of open, solved")
        return problems

    monkeypatch.setattr(pi, "_l1_problems", fake)
    out = tmp_path / "memory-bank/pitfalls/_data"
    stats = pi.run_import(tmp_path, out)
    assert stats.entries_written == 1 and stats.entries_rejected == 1
    assert stats.rejected[0]["id"] == "other-l1"
    assert [r["id"] for r in stats.overlong_fix] == ["long-fix"]
    written = out / "ops" / "long-fix.yaml"
    assert written.is_file() and long_fix in written.read_text(encoding="utf-8")

    # 把过滤条件写反（模拟）：超长 fix 不再豁免，必须被拒且原因就是 fix exceeds。
    monkeypatch.setattr(pi, "_is_fix_exceeds", lambda problem: False)
    reversed_stats = pi.run_import(tmp_path, tmp_path / "no-write", dry_run=True)
    assert reversed_stats.entries_written == 0 and reversed_stats.overlong_fix == []
    long_rejects = [r for r in reversed_stats.rejected if r["id"] == "long-fix"]
    assert len(long_rejects) == 1 and "fix exceeds" in long_rejects[0]["reason"]


def test_report_path_writes_json_only_when_not_dry_run(tmp_path: Path):
    _sample_repo(tmp_path)
    _write(
        tmp_path,
        "memory-bank/pitfalls/kb/report.md",
        HEADER + "### 报告样本\n- **触发**: 写报告。\n- **判别**: 统计。\n- **处置**: JSON。\n",
    )
    out = tmp_path / "memory-bank/pitfalls/_data"
    report = tmp_path / "reports" / "stats.json"
    stats = pi.run_import(tmp_path, out, report_path=report)
    assert report.is_file()
    assert json.loads(report.read_text(encoding="utf-8")) == stats.as_dict()

    dry_report = tmp_path / "dry-reports" / "stats.json"
    dry = pi.run_import(tmp_path, out, dry_run=True, report_path=dry_report)
    assert not dry_report.exists() and not dry_report.parent.exists()
    assert dry.dry_run is True and dry.entries_written == 1


def test_import_stats_three_audit_lists(tmp_path: Path):
    _sample_repo(tmp_path)
    _write(
        tmp_path,
        "memory-bank/pitfalls/ops/susp.md",
        HEADER + "## 症状与判据\n- **判别**: 缺触发字段，用标题占位。\n- **处置**: 记为可疑件。\n",
    )
    _write(
        tmp_path,
        "memory-bank/pitfalls/ops/audit.md",
        HEADER + """### long-entry
- **触发**: 长处置。
- **判别**: 长处置。
- **处置**: """ + "处置占位文本。" * 300 + """
- **守阵**: tests/unit/test_long.py::test_long

### guarded-entry
- **触发**: 守阵齐。
- **判别**: 无占位。
- **处置**: 正常写入。
- **守阵**: tests/unit/test_ok.py::test_ok
""",
    )
    stats = pi.run_import(tmp_path, tmp_path / "memory-bank/pitfalls/_data")
    assert stats.entries_written == 3
    assert [r["id"] for r in stats.suspicious] == ["susp"]
    assert [r["id"] for r in stats.overlong_fix] == ["audit-long-entry"]
    assert stats.overlong_fix[0]["chars"] > ps.FIX_MAX_CHARS
    assert [r["id"] for r in stats.no_guard] == ["susp"]


def test_conservation_rate_has_discriminating_threshold_and_readback(tmp_path: Path):
    synthetic = pi.ImportStats(dry_run=True, orig_tri_chars=1000, matched_tri_chars=949)
    assert synthetic.conservation_rate == 94.9 and synthetic.conservation_rate < 95.0
    synthetic.matched_tri_chars = 1000
    assert synthetic.conservation_rate == 100.0 and synthetic.conservation_rate >= 95.0
    synthetic.orig_tri_chars = 0
    assert synthetic.conservation_rate == 100.0

    _sample_repo(tmp_path)
    _write(
        tmp_path,
        "memory-bank/pitfalls/docs/readback.md",
        HEADER + "### 读回守恒\n- **触发**: 命中守恒。\n- **判别**: 数三字段字符。\n- **处置**: 原样写入 yaml。\n",
    )
    out = tmp_path / "memory-bank/pitfalls/_data"
    stats = pi.run_import(tmp_path, out)
    assert stats.placeholder_added_chars == 0
    assert stats.matched_tri_chars == stats.orig_tri_chars == stats.yaml_tri_chars
    path = out / "docs" / "readback.yaml"
    loaded = ps.parse_entry_text(
        path.read_text(encoding="utf-8"), path=path.as_posix(), stem=path.stem, class_dir="docs"
    )[0]
    readback = len(loaded.data["trigger"]) + len(loaded.data["diagnose"]) + len(loaded.data["fix"])
    assert readback == stats.yaml_tri_chars == stats.matched_tri_chars


def test_run_import_dedups_triggers_globally(tmp_path: Path):
    _sample_repo(tmp_path)
    _write(
        tmp_path, "memory-bank/pitfalls/git/shared-triggers.md", HEADER + """### 第一条
- **触发**: 共用词甲, 共用词乙。
- **判别**: 判别一。
- **处置**: 处置一。

### 第二条
- **触发**: 共用词甲, 共用词乙。
- **判别**: 判别二。
- **处置**: 处置二。
"""
    )
    out = tmp_path / "memory-bank/pitfalls/_data"
    pi.run_import(tmp_path, out)
    keys: list[ps.KeyEntry] = []
    for path in sorted((out / "git").glob("*.yaml")):
        loaded = ps.parse_entry_text(
            path.read_text(encoding="utf-8"), path=path.as_posix(), stem=path.stem, class_dir="git"
        )[0]
        keys.append(loaded.key())
    assert not ps.check_cross(keys, ["tbd", "git"])
    assert all(len(key.triggers) >= ps.TRIGGERS_MIN for key in keys)


def test_real_data_tree_has_no_unwaived_l1_or_l2_problems():
    root = Path(__file__).resolve().parents[2]
    data_dir = root / "memory-bank" / "pitfalls" / "_data"
    assert data_dir.is_dir()
    vocab, problems = ps.parse_tag_vocab((data_dir / "_tags.yaml").read_text(encoding="utf-8"))
    assert problems == []
    known_overlong = {
        "header-cell-gutter",
        "hscroll-indicator-ba3d4f9ed2",
        "rowwin-stale-rowh-pad-jump",
    }
    keys: list[ps.KeyEntry] = []
    actual_overlong: set[str] = set()
    for class_name in ps.CLASSES:
        for path in sorted((data_dir / class_name).glob("*.yaml")):
            loaded = ps.parse_entry_text(
                path.read_text(encoding="utf-8"),
                path=path.relative_to(root).as_posix(),
                stem=path.stem,
                class_dir=class_name,
            )[0]
            assert loaded is not None, path
            entry_problems = pi._l1_problems(loaded)
            unwaived = [p for p in entry_problems if not pi._is_fix_exceeds(p)]
            assert not unwaived, (path.as_posix(), unwaived)
            if any(pi._is_fix_exceeds(p) for p in entry_problems):
                actual_overlong.add(loaded.data["id"])
            keys.append(loaded.key())
    assert keys
    # U7 压缩后这 3 条可能不再超长，故用子集而非恒等。
    assert actual_overlong <= known_overlong, "意外超长 fix: %s" % sorted(actual_overlong - known_overlong)
    cross = ps.check_cross(keys, vocab)
    assert not cross, cross[:5]
