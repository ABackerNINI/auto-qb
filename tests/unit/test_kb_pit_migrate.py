"""test_kb_pit_migrate: U7 migrate+refs internal script tests (tmp_path only, no git subprocess).

## 测试计划(每个测试函数一条)

- test_slug_to_id_mapping_single_and_titled: 复算 importer 映射, 单条 id 等于 slug, 多条 id 带标题后缀, 提示命中正确条目
- test_rewrite_only_editable_surface: 旧路径只改可改面; tasks/baselines/real-baselines 冻结面与 _data 证据面逐字不变
- test_compress_fix_keeps_deleted_detail_in_notes: 三条超长 fix 压缩到 1800 内且 notes 留存被删关键段, check_entry 零问题
- test_audit_pointer_unmarked_count: 指针 JSONL 一行合规一行缺 reason, audit 只把缺标记的一行计数
- test_real_pointer_audit_delivery: 真实 164 行指针 JSONL 六列齐全/删153+压11/未标记0, plan(write=True) 在 tmp 落盘同形态 JSONL
- test_plan_dry_run_writes_nothing: plan 默认只读, 不生成报告/JSONL, 不改任何文件字节
- test_apply_is_idempotent_with_fake_remover: apply 用注入的 remover 不启 git 子进程, 第二次 apply 为 no-op 且报告字节不变
- test_real_files_stand_in_skips_gitignored_paths: 真仓替身按 .gitignore 无 glob 规则裁剪, scratch/ 与 kept-dir/ 内文件不入结果, docs/keep.md 保留
- test_unresolved_ledger_matches_plan: tmp 样本逐行核对 JSONL 与 plan().unresolved 五字段, 真仓只读按 plan() 重导并与 JSONL 逐行自洽（当前 45 行）
"""
from __future__ import annotations

import json
import sys
from collections import Counter
from pathlib import Path

import pytest
import yaml

TESTS_DIR = Path(__file__).resolve().parent
ROOT = TESTS_DIR.parent.parent
SKILL_SCRIPTS = ROOT / ".agents" / "skills" / "memory-bank" / "scripts"
if str(SKILL_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SKILL_SCRIPTS))

import pitfall_migrate as pm  # noqa: E402
import pitfall_store as ps  # noqa: E402

HEADER = "# 样例档\n\n摘要: 迁移单测用的合成摘要。\n\n"


def _write(root: Path, rel: str, text: str) -> Path:
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(text.encode("utf-8"))
    return path


def _sample_repo(tmp_path: Path) -> tuple[Path, dict[str, list[str]]]:
    _write(
        tmp_path,
        "memory-bank/pitfalls/testing/sample-single.md",
        HEADER + "### 唯一条目\n- **触发**: 单条命中。\n- **判别**: 单条判别。\n- **处置**: 单条处置。\n",
    )
    _write(
        tmp_path,
        "memory-bank/pitfalls/testing/sample-multi.md",
        HEADER + "### 路径归一化 linux 判据\n- **触发**: 路径归一化命中。\n- **判别**: 多条目判别一。\n- **处置**: 多条目处置一。\n\n" +
        "### tempdir 沙箱缓存\n- **触发**: 沙箱缓存命中。\n- **判别**: 多条目判别二。\n- **处置**: 多条目处置二。\n",
    )
    ids, titles, paths = pm._id_map(tmp_path)
    for entry_ids in ids.values():
        for entry_id in entry_ids:
            _write(
                tmp_path,
                f"memory-bank/pitfalls/_data/testing/{entry_id}.yaml",
                yaml.safe_dump({"id": entry_id}, allow_unicode=True, sort_keys=False),
            )
    return tmp_path, ids


@pytest.fixture(autouse=True)
def _no_git(monkeypatch):
    """Every filesystem enumeration in these tests is injected; no git subprocess is allowed."""
    monkeypatch.setattr(pm, "_list_files", lambda root: [])
    monkeypatch.setattr(pm, "_head_slugs", lambda root, ids: set(ids))


def _files_from(root: Path) -> list[str]:
    return sorted(
        path.relative_to(root).as_posix() for path in root.rglob("*") if path.is_file() and ".git" not in path.parts
    )


def _ignored_paths(root: Path) -> set[str]:
    """解析仓库根 .gitignore, 返回被忽略的仓库相对路径集合(有意不做 glob 展开, 近似 git 语义)。"""
    path = root / ".gitignore"
    if not path.exists():
        return set()
    ignored: set[str] = set()
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if "#" in line:
            line = line.split("#", 1)[0].strip()
            if not line:
                continue
        line = line.strip("/").strip()
        if not line:
            continue
        if any(ch in line for ch in "*?["):
            continue
        ignored.add(line)
    return ignored


def _is_ignored(rel: str, ignored: set[str]) -> bool:
    """判断仓库相对路径是否命中忽略集合(自身或任一祖先目录规则)。"""
    if rel in ignored:
        return True
    parts = rel.split("/")
    for index in range(1, len(parts)):
        if "/".join(parts[:index]) in ignored:
            return True
    return False


def _real_files_without_git(root: Path) -> list[str]:
    """近似 git ls-files 的只读替身: 跳过 SKIP_PARTS 与 .gitignore 里无 glob 的路径规则, 不启 git 子进程。"""
    skip_dirs = set(pm.SKIP_PARTS) | {".review-cache", ".codebuddy"}
    skip_files = {"tests/unit/test_kb_pit_migrate.py"}
    ignored = _ignored_paths(root)
    files: list[str] = []
    for base, dirs, names in pm.os.walk(root):
        dirs[:] = [
            d for d in dirs
            if d not in skip_dirs and not _is_ignored((Path(base) / d).relative_to(root).as_posix(), ignored)
        ]
        for name in names:
            rel = (Path(base) / name).relative_to(root).as_posix()
            if rel in skip_dirs or rel in skip_files or _is_ignored(rel, ignored):
                continue
            files.append(rel)
    return sorted(files)


def test_slug_to_id_mapping_single_and_titled(tmp_path: Path):
    _root, ids = _sample_repo(tmp_path)
    assert ids["memory-bank/pitfalls/testing/sample-single"] == ["sample-single"]
    multi = ids["memory-bank/pitfalls/testing/sample-multi"]
    assert len(multi) == 2
    assert all(entry_id.startswith("sample-multi-") for entry_id in multi)
    assert multi[0] != multi[1]
    _id_map, titles, _paths = pm._id_map(tmp_path)
    picked, mode, _reason = pm._score_id("testing/sample-multi", "见「路径归一化」条", multi, titles)
    assert picked == multi[0]
    assert mode == "hint"


def test_rewrite_only_editable_surface(tmp_path: Path, monkeypatch):
    root, ids = _sample_repo(tmp_path)
    live = _write(
        root,
        ".agents/skills/demo/references/live.md",
        "详见 `pitfalls/testing/sample-single.md` 与 `pitfalls/testing/sample-multi.md`。\n",
    )
    frozen = _write(
        root,
        "memory-bank/tasks/26-12-04-0912-demo.md",
        "冻结: `pitfalls/testing/sample-single.md` 一个字不改。\n",
    )
    baseline = _write(
        root,
        "memory-bank/testing/baselines/demo.md",
        "基线: `pitfalls/testing/sample-single.md` 冻结。\n",
    )
    real_baselines = [
        _write(
            root,
            "memory-bank/testing/real-baselines/demo-RM04.md",
            "真机基线: `pitfalls/testing/sample-single.md` 冻结。\n",
        ),
        _write(
            root,
            "memory-bank/testing/real-baselines/demo-RM11.md",
            "真机基线: `pitfalls/testing/sample-multi.md` 冻结。\n",
        ),
    ]
    data = root / "memory-bank/pitfalls/_data/testing/sample-single.yaml"
    data_before = data.read_bytes()
    frozen_files = [frozen, baseline, *real_baselines]
    frozen_before = {path: path.read_bytes() for path in frozen_files}
    frozen_rel = {path.relative_to(root).as_posix() for path in frozen_files}
    monkeypatch.setattr(pm, "_list_files", lambda r: _files_from(r))
    result = pm.plan(root)
    rewritten = {r.path for r in result.rewrites}
    assert rewritten
    assert not rewritten & frozen_rel
    assert result.frozen_residual.get("memory-bank/tasks", 0) == 1
    assert result.frozen_residual.get("memory-bank/testing", 0) == 3
    changed = pm._rewrite_files(root, result)
    assert changed == 1
    assert "kb.pit show sample-single" in live.read_text(encoding="utf-8")
    assert "kb.pit show sample-multi-" in live.read_text(encoding="utf-8")
    for path, before in frozen_before.items():
        assert path.read_bytes() == before
    assert data.read_bytes() == data_before


def test_compress_fix_keeps_deleted_detail_in_notes(tmp_path: Path):
    root = tmp_path
    for entry_id in pm.COMPRESS_IDS:
        _write(
            root,
            f"memory-bank/pitfalls/_data/web-ui/{entry_id}.yaml",
            yaml.safe_dump(
                {
                    "id": entry_id,
                    "class": "web-ui",
                    "title": "compress fixture",
                    "triggers": ["one", "two", "three"],
                    "tags": ["webui"],
                    "trigger": "trigger",
                    "diagnose": "diagnose",
                    "fix": "x" * 2200 + " 关键决策与禁用项",
                    "guard": "guard fixture",
                    "recurrence_log": [],
                    "notes": "original notes",
                    "status": "open",
                },
                allow_unicode=True,
                sort_keys=False,
            ),
        )
    result = pm._compress_fixes(root)
    assert len(result) == 3
    for item in result:
        assert item["before"] > 2000
        assert item["after"] <= pm.FIX_TARGET
    for entry_id in pm.COMPRESS_IDS:
        path = root / f"memory-bank/pitfalls/_data/web-ui/{entry_id}.yaml"
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
        assert len(data["fix"]) <= 1800
        assert "[migrate 压缩留存]" in data["notes"]
        assert "关键决策" not in data["fix"]
        phrases = {
            "header-cell-gutter": ("盒模型差", "paddingRight", "热区仍跨边界"),
            "hscroll-indicator-ba3d4f9ed2": ("2.78~3.79:1", "1.21~1.74:1", "状态栏"),
            "rowwin-stale-rowh-pad-jump": ("69.609", "65.781", "假红"),
        }[entry_id]
        for phrase in phrases:
            assert phrase in data["notes"]
        loaded, problems = ps.parse_entry_text(
            path.read_text(encoding="utf-8"), path=path.as_posix(), stem=entry_id, class_dir="web-ui"
        )
        assert not problems
        assert not ps.check_entry(loaded)


def test_audit_pointer_unmarked_count(tmp_path: Path, monkeypatch):
    root = tmp_path
    report = root / "memory-bank/reports" / pm.AUDIT_JSONL_SUFFIX
    report.parent.mkdir(parents=True)
    rows = [
        {
            "path": "a.md",
            "line": 1,
            "pointer": "attachments/a.md",
            "entry_id": "a",
            "disposition": "删",
            "reason": "纯指针"
        },
        {
            "path": "b.md",
            "line": 2,
            "pointer": "attachments/b.md",
            "entry_id": "b",
            "disposition": "压"
        },
    ]
    report.write_text("\n".join(json.dumps(row, ensure_ascii=False) for row in rows) + "\n", encoding="utf-8")
    monkeypatch.setattr(pm, "_list_files", lambda r: [report.relative_to(root).as_posix()])
    stats = pm.audit(root)
    assert stats["pointer_rows"] == 2
    assert stats["pointer_unmarked"] == 1
    assert stats["md"] == 0
    assert stats["attachment_dirs"] == 0


def test_real_pointer_audit_delivery(tmp_path: Path, monkeypatch):
    ledger = ROOT / "memory-bank" / "reports" / pm.AUDIT_JSONL_SUFFIX
    rows = [json.loads(line) for line in ledger.read_text(encoding="utf-8").splitlines() if line.strip()]
    fields = {"path", "line", "pointer", "entry_id", "disposition", "reason"}
    assert len(rows) == 164
    assert all(set(row) == fields for row in rows)
    assert Counter(row["disposition"] for row in rows) == {"删": 153, "压": 11}
    unmarked = sum(1 for row in rows if row["disposition"] not in ("删", "压", "保留") or not row["reason"])
    assert unmarked == 0

    # plan(write=True) 的落盘路径只在 tmp 验证; 五个字段与真实审计同源, 不写真仓。
    _write(
        tmp_path,
        "memory-bank/pitfalls/testing/pointer-demo.md",
        HEADER + "### 指针条目\n- **触发**: 指向附件。\n- **判别**: 单条。\n- **处置**: 保留附件。\n\n- [证据](attachments/demo.md)\n",
    )
    root, _ids = _sample_repo(tmp_path)
    monkeypatch.setattr(pm, "_list_files", lambda r: _files_from(r))
    result = pm.plan(root, write=True)
    out = root / "memory-bank" / "reports" / pm.AUDIT_JSONL_SUFFIX
    assert out.is_file()
    generated = [json.loads(line) for line in out.read_text(encoding="utf-8").splitlines() if line.strip()]
    assert len(generated) == len(result.pointers) == 1
    assert all(set(row) == fields for row in generated)
    assert generated[0]["pointer"] == "attachments/demo.md"
    assert generated[0]["disposition"] == "删"


def test_plan_dry_run_writes_nothing(tmp_path: Path, monkeypatch):
    root, _ids = _sample_repo(tmp_path)
    _write(root, "AGENTS.md", "旧引用 `pitfalls/testing/sample-single.md`。\n")
    _write(root, "memory-bank/pitfalls/testing/demo.md#notes", "attachments/demo.md\n")
    before = {path: path.read_bytes() for path in root.rglob("*") if path.is_file()}
    monkeypatch.setattr(pm, "_list_files", lambda r: _files_from(r))
    plan = pm.plan(root)
    assert plan.rewrites
    after = {path: path.read_bytes() for path in root.rglob("*") if path.is_file()}
    assert after == before
    assert not (root / "memory-bank/reports" / pm.AUDIT_JSONL_SUFFIX).exists()
    assert not list((root / "memory-bank/reports").glob("*report-pitfall-migrate.html"))


def test_apply_is_idempotent_with_fake_remover(tmp_path: Path, monkeypatch):
    root, _ids = _sample_repo(tmp_path)
    _write(root, "AGENTS.md", "旧引用 `pitfalls/testing/sample-single.md`。\n")
    _write(
        root,
        "memory-bank/pitfalls/_data/web-ui/header-cell-gutter.yaml",
        yaml.safe_dump(
            {
                "id": "header-cell-gutter",
                "class": "web-ui",
                "title": "fixture",
                "triggers": ["one", "two", "three"],
                "tags": ["webui"],
                "trigger": "trigger",
                "diagnose": "diagnose",
                "fix": "y" * 2200,
                "guard": "guard",
                "recurrence_log": [],
                "notes": "notes",
                "status": "open",
            },
            allow_unicode=True,
            sort_keys=False,
        ),
    )
    removed: list[str] = []

    def fake_remover(r: Path, rels: list[str]) -> int:
        for rel in rels:
            removed.append(rel)
            (r / rel).unlink()
        return 0

    monkeypatch.setattr(pm, "_list_files", lambda r: _files_from(r))
    before = pm.plan(root)
    assert "AGENTS.md" in {r.path for r in before.rewrites}
    first = pm.apply(root, remover=fake_remover)
    assert first["git_rm_rc"] == 0
    assert "kb.pit show sample-single" in (root / "AGENTS.md").read_text(encoding="utf-8")
    report = Path(first["report"])
    report_bytes = report.read_bytes()
    second = pm.apply(root, remover=fake_remover)
    assert second.get("noop") is True
    assert second["deletions"] == 0
    assert len(removed) == first["deletions"]
    assert report.read_bytes() == report_bytes


def test_real_files_stand_in_skips_gitignored_paths(tmp_path: Path):
    """真仓替身按 .gitignore 无 glob 规则裁剪目录, scratch/ 与 kept-dir/ 内文件不入结果。"""
    (tmp_path / ".gitignore").write_text("scratch/\n# 注释行\n*.tmp\nkept-dir/\n", encoding="utf-8")
    _write(tmp_path, "scratch/note.md", "x\n")
    _write(tmp_path, "kept-dir/x.md", "x\n")
    _write(tmp_path, "docs/keep.md", "x\n")
    result = _real_files_without_git(tmp_path)
    assert "scratch/note.md" not in result
    assert "kept-dir/x.md" not in result
    assert "docs/keep.md" in result


def test_unresolved_ledger_matches_plan(tmp_path: Path, monkeypatch):
    root, _ids = _sample_repo(tmp_path)
    _write(
        root,
        "AGENTS.md",
        "old ref `pitfalls/testing/sample-ghost.md` and `pitfalls/testing/_index.md`.\n",
    )
    monkeypatch.setattr(pm, "_list_files", lambda r: _files_from(r))
    result = pm.plan(root)
    assert len(result.unresolved) == 2
    ledger = pm._write_unresolved_refs(root, result)
    fields = ("path", "line", "pointer", "entry_id", "reason")
    rows = [json.loads(line) for line in ledger.read_text(encoding="utf-8").splitlines() if line.strip()]
    assert all(tuple(row) == fields for row in rows)
    assert rows == [{key: item.get(key, "") for key in fields} for item in result.unresolved]
    assert {(row["path"], row["line"], row["pointer"])
            for row in rows} == {
                ("AGENTS.md", 1, "pitfalls/testing/sample-ghost.md"),
                ("AGENTS.md", 1, "pitfalls/testing/_index.md"),
            }

    # Real root: recompute from plan and compare the shipped ledger, without writing or spawning git.
    monkeypatch.setattr(pm, "_list_files", lambda r: _real_files_without_git(Path(r)))
    real = pm.plan(ROOT)
    real_ledger = ROOT / "memory-bank" / "reports" / pm.UNRESOLVED_JSONL_SUFFIX
    real_rows = [json.loads(line) for line in real_ledger.read_text(encoding="utf-8").splitlines() if line.strip()]
    assert len(real_rows) == len(real.unresolved)
    assert real_rows == [{key: item.get(key, "") for key in fields} for item in real.unresolved]
