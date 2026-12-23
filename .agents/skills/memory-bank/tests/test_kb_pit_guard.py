"""test_kb_pit_guard: 坑档结构化守阵分层红验(计划 26-12-04-0912 §04 guard / §3.5)。

14 条判据按 L1(7)/L2(3)/L3(4) 逐条红验; 闸门挂 L1+L2+(11)(12)(14), 本批含 D/R 时额外跑 (13);
test.full = L1+L2+L3 全量。必测用例 R1-R7 与判据号分开编号。git 行为一律由内存替身
伪造(_git / diff --cached / grep), 测试期不启动 git 子进程。

## 测试计划(每个测试函数一条)

- test_l1_1_required_fields_red: (1) 必填字段缺失 -> check_entry 红
- test_l1_2_types_red: (2) 标量字段类型错 -> check_entry 红
- test_l1_3_id_stem_red: (3) id 与文件名 stem 不一致 -> check_entry 红
- test_l1_4_class_dir_red: (4) class 与目录不一致 -> check_entry 红
- test_l1_5_fix_cap_red: (5) fix 超过 2000 字 -> check_entry 红
- test_l1_6_guard_reason_red: (6) guard 与 no_guard_reason 不互斥 -> check_entry 红
- test_l1_7_recurrence_log_red: (7) recurrence_log 元素形态错 -> check_entry 红
- test_l2_8_duplicate_trigger_red: (8) (class, triggers[*]) 撞词 -> check_cross 红
- test_l2_9_closed_tags_red: (9) tags 出闭集 -> check_cross 红
- test_l2_10_duplicate_id_red: (10) id 全库撞号 -> check_cross 红
- test_l3_11_obsolete_md_red: (11) 残留 pitfalls/**/*.md -> check_tree 红
- test_l3_12_attachments_red: (12) 残留 attachments/ -> check_tree 红
- test_l3_13_reference_red: (13) 悬空 kb.pit show <id> 引用 -> check_tree 红
- test_l3_14_attachment_pointer_red: (14) 条目正文残留 attachments/*.md 死链指针 -> check_tree 红, 合法 kb.pit show <id> 指针绿
- test_r1_delete_reference_red_by_gate_and_full: R1 删除仍被引用条目, 闸门与 test.full 两处 (13) 各红一次
- test_r2_rename_old_id_reference_red: R2 伪造 R 状态改 id, 旧 id 引用仍悬空 -> 闸门 (13) 红
- test_r3_tag_only_change_red: R3 只改 _tags.yaml 删掉仍被引用 tag -> L2 (9) 红并指出引用条目
- test_r4_uniqueness_uses_global_keys: R4 未改动条目的 triggers/id 撞词 -> (8)/(10) 红
- test_r5_keys_come_from_staged_tree: R5 键读暂存树: 暂存 T1/工作树 T2, 新条目用 T1 红、用 T2 绿
- test_r6_counter_boundaries_add_and_delete_batches: R6 新增/删除一批都断言键读取 == N, 删除批校验次数 == 0
- test_r7_staged_worktree_pollution: R7 暂存干净工作树冲突绿, 暂存冲突工作树修好红
- test_reference_scan_keeps_test_pointers_and_pins_ref_paths: 其它测试 .py 与 .md 真实悬空 id 仍红, REF_PATHS 钉精确集合 (".",), 本测试源码不含可匹配 REF_RE 的字面量
- test_reference_scan_staged_ignores_fixture_literals: staged=True 分支以本文件自身源码为暂存夹具不产生引用, D 批删条目 rc=0; 普通 docs 悬空仍红
"""
from __future__ import annotations

import io
import re
import subprocess
import sys
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

import yaml

SKILL_SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
if str(SKILL_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SKILL_SCRIPTS))

import pitfall_cmd as pc  # noqa: E402
import pitfall_store as ps  # noqa: E402

# Synthetic `kb.pit show <id>` examples are built by concatenation so this source file
# itself never matches pc.REF_RE (the precondition for REF_PATHS == (".",)).
_REF = "kb.pit " + "show "
GUARD = "tests/unit/test_x.py::test_y"
TAG_TEXT = (
    "tags:\n"
    '  - name: tbd\n    axis: 现象\n    desc: "placeholder tag"\n'
    '  - name: config\n    axis: 工具\n    desc: "config related"\n'
    '  - name: target\n    axis: 工具\n    desc: "target tool"\n'
)
DATA_PREFIX = "memory-bank/pitfalls/_data/"
TAG_PATH = DATA_PREFIX + "_tags.yaml"


def _entry_data(
    entry_id: str,
    class_name: str = "kb",
    triggers: list[str] | None = None,
    tags: list[str] | None = None,
) -> dict:
    return {
        "id": entry_id,
        "class": class_name,
        "title": f"title {entry_id}",
        "triggers": list(triggers or [f"{entry_id}-a", f"{entry_id}-b", f"{entry_id}-c"]),
        "tags": list(tags or ["tbd"]),
        "trigger": f"trigger {entry_id}",
        "diagnose": f"diagnose {entry_id}",
        "fix": f"fix {entry_id}",
        "guard": GUARD,
        "status": "open",
    }


def _entry_text(
    entry_id: str, class_name: str = "kb", triggers: list[str] | None = None, tags: list[str] | None = None
) -> str:
    return yaml.safe_dump(_entry_data(entry_id, class_name, triggers, tags), allow_unicode=True, sort_keys=False)


def _entry_path(entry_id: str, class_name: str = "kb") -> str:
    return f"{DATA_PREFIX}{class_name}/{entry_id}.yaml"


def _loaded(data: dict, *, entry_id: str = "sample-one", class_dir: str = "kb") -> ps.LoadedEntry:
    entry, problems = ps.parse_entry_text(
        yaml.safe_dump(data, allow_unicode=True, sort_keys=False),
        path=_entry_path(entry_id, class_dir),
        stem=entry_id,
        class_dir=class_dir,
    )
    assert entry is not None and problems == [], problems
    return entry


def _write_yaml(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(yaml.safe_dump(data, allow_unicode=True, sort_keys=False), encoding="utf-8")


def _mb(base: Path) -> Path:
    mb = base / "memory-bank"
    data_dir = mb / "pitfalls" / "_data"
    data_dir.mkdir(parents=True, exist_ok=True)
    for class_name in ps.CLASSES:
        (data_dir / class_name).mkdir(exist_ok=True)
    (data_dir / "_tags.yaml").write_text(TAG_TEXT, encoding="utf-8")
    return mb


def _call(*argv: str) -> tuple[int, str, str]:
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        rc = pc.main(list(argv))
    return rc, out.getvalue(), err.getvalue()


def _counter(out: str, label: str) -> int:
    match = re.search(rf"{label}:\s*(\d+)", out)
    assert match is not None, f"输出缺计数器 {label}: {out}"
    return int(match.group(1))


class _FakeGit:
    """In-memory HEAD/index/worktree model for the git surface kb.pit check touches."""
    def __init__(self) -> None:
        self.head: dict[str, str] = {}
        self.staged: dict[str, str] = {}
        self.worktree: dict[str, str] = {}
        self.diff_lines: list[str] | None = None

    @staticmethod
    def _result(stdout: str = "", rc: int = 0) -> subprocess.CompletedProcess[str]:
        return subprocess.CompletedProcess(args=[], returncode=rc, stdout=stdout, stderr="")

    def git(self, _root: Path, *args: str) -> subprocess.CompletedProcess[str]:
        if args[:2] == ("rev-parse", "--is-inside-work-tree"):
            return self._result("true\n")
        if args == ("ls-files", "-z"):
            return self._result("\0".join(self.staged) + ("\0" if self.staged else ""))
        if args and args[0] == "show" and len(args) == 2 and args[1].startswith(":"):
            rel = args[1][1:]
            return self._result(self.staged[rel]) if rel in self.staged else self._result("", 1)
        if args[:2] == ("diff", "--cached"):
            if self.diff_lines is not None:
                return self._result("\n".join(self.diff_lines) + ("\n" if self.diff_lines else ""))
            lines: list[str] = []
            for rel in sorted(set(self.head) | set(self.staged)):
                if rel not in self.head:
                    lines.append(f"A\t{rel}")
                elif rel not in self.staged:
                    lines.append(f"D\t{rel}")
                elif self.head[rel] != self.staged[rel]:
                    lines.append(f"M\t{rel}")
            return self._result("\n".join(lines) + ("\n" if lines else ""))
        raise AssertionError(f"unexpected git call: {args}")

    def grep(self, argv: list[str]) -> subprocess.CompletedProcess[str]:
        source = self.staged if "--cached" in argv else self.worktree
        prefix = ":(exclude)"
        excluded = {arg[len(prefix):] for arg in argv if arg.startswith(prefix)}
        lines: list[str] = []
        for rel in sorted(source):
            if rel in excluded:
                continue
            for lineno, line in enumerate(source[rel].splitlines(), 1):
                if pc.REF_RE.search(line):
                    lines.append(f"{rel}:{lineno}:{line}")
        return self._result("\n".join(lines) + ("\n" if lines else ""), 0 if lines else 1)

    def install(self, monkeypatch) -> None:
        monkeypatch.setattr(pc, "_git", self.git)
        real_run = subprocess.run

        def fake_run(argv, *a, **kw):
            if isinstance(argv, list) and len(argv) >= 4 and argv[0] == "git" and argv[3] == "grep":
                return self.grep(argv)
            return real_run(argv, *a, **kw)

        monkeypatch.setattr(pc.subprocess, "run", fake_run)


def _fake_repo(monkeypatch, *, entries: dict[str, str], refs: str = "") -> _FakeGit:
    fake = _FakeGit()
    fake.head = {TAG_PATH: TAG_TEXT, **entries}
    if refs:
        fake.head["docs/ref.md"] = refs
    fake.staged = dict(fake.head)
    fake.worktree = dict(fake.head)
    fake.install(monkeypatch)
    return fake


# --------------------------------------------------------------------------- L1 (1)-(7)


def test_l1_1_required_fields_red() -> None:
    data = _entry_data("sample-one")
    del data["title"]
    problems = ps.check_entry(_loaded(data))
    assert any("missing required field title" in p for p in problems), problems


def test_l1_2_types_red() -> None:
    data = _entry_data("sample-one")
    data["title"] = 123
    problems = ps.check_entry(_loaded(data))
    assert any("title must be a non-empty string" in p for p in problems), problems


def test_l1_3_id_stem_red() -> None:
    data = _entry_data("sample-other")
    problems = ps.check_entry(_loaded(data, entry_id="sample-one"))
    assert any("does not match filename stem 'sample-one'" in p for p in problems), problems


def test_l1_4_class_dir_red() -> None:
    problems = ps.check_entry(_loaded(_entry_data("sample-one", "git"), class_dir="kb"))
    assert any("does not match directory 'kb'" in p for p in problems), problems


def test_l1_5_fix_cap_red() -> None:
    data = _entry_data("sample-one")
    data["fix"] = "x" * (ps.FIX_MAX_CHARS + 1)
    problems = ps.check_entry(_loaded(data))
    assert any("fix exceeds 2000 chars" in p for p in problems), problems


def test_l1_6_guard_reason_red() -> None:
    data = _entry_data("sample-one")
    data["no_guard_reason"] = "both present"
    problems = ps.check_entry(_loaded(data))
    assert any("mutually exclusive" in p for p in problems), problems


def test_l1_7_recurrence_log_red() -> None:
    data = _entry_data("sample-one")
    data["recurrence_log"] = [{"date": "2026/12/01", "why": "bad date"}]
    problems = ps.check_entry(_loaded(data))
    assert any("recurrence_log[0].date must be YYYY-MM-DD" in p for p in problems), problems


# --------------------------------------------------------------------------- L2 (8)-(10)


def test_l2_8_duplicate_trigger_red() -> None:
    first = ps.KeyEntry("one", "kb", ("T1", "T2", "T3"), ("tbd", ), _entry_path("one"))
    second = ps.KeyEntry("two", "kb", ("T1", "U2", "U3"), ("tbd", ), _entry_path("two"))
    problems = ps.check_cross([first, second], ["tbd"])
    assert any("duplicate (class, trigger) 'kb'/'T1'" in p for p in problems), problems


def test_l2_9_closed_tags_red() -> None:
    entry = ps.KeyEntry("one", "kb", ("T1", "T2", "T3"), ("ghost-tag", ), _entry_path("one"))
    problems = ps.check_cross([entry], ["tbd"])
    assert any("tag 'ghost-tag' is not in the closed vocabulary" in p for p in problems), problems


def test_l2_10_duplicate_id_red() -> None:
    first = ps.KeyEntry("same", "kb", ("T1", "T2", "T3"), ("tbd", ), _entry_path("same", "kb"))
    second = ps.KeyEntry("same", "git", ("U1", "U2", "U3"), ("tbd", ), _entry_path("same", "git"))
    problems = ps.check_cross([first, second], ["tbd"])
    assert any("duplicate id 'same'" in p for p in problems), problems


# --------------------------------------------------------------------------- L3 (11)-(14)


def test_l3_11_obsolete_md_red() -> None:
    legacy_md = "memory-bank/pitfalls/" + "legacy" + ".md"
    problems = ps.check_tree([legacy_md], [], [], [])
    assert any("obsolete markdown pitfall entry still present" in p for p in problems), problems


def test_l3_12_attachments_red() -> None:
    problems = ps.check_tree([], ["memory-bank/pitfalls/attachments"], [], [])
    assert any("obsolete attachments/ directory still present" in p for p in problems), problems


def test_l3_13_reference_red() -> None:
    problems = ps.check_tree([], [], [("docs/ref.md", "gone-id")], ["alive-id"])
    assert any(f"{_REF}gone-id cannot resolve" in p for p in problems), problems


def test_l3_14_attachment_pointer_red() -> None:
    data = _entry_data("pointer")
    data["fix"] = "详见 [attachments/old-details.md](attachments/old-details.md)"
    entry, problems = ps.parse_entry_text(yaml.safe_dump(data, allow_unicode=True), path=_entry_path("pointer"))
    assert entry is not None and not problems, problems
    red = ps.check_tree([], [], [], [], [entry])
    assert any("obsolete attachments pointer 'attachments/old-details.md'" in p for p in red), red
    data["fix"] = f"同源条目见 `{_REF}alive-id`"
    clean, problems = ps.parse_entry_text(yaml.safe_dump(data, allow_unicode=True), path=_entry_path("pointer"))
    assert clean is not None and not problems, problems
    assert ps.check_tree([], [], [], ["pointer", "alive-id"], [clean]) == []


# --------------------------------------------------------------------------- R1-R7


def test_r1_delete_reference_red_by_gate_and_full(tmp_path: Path, monkeypatch) -> None:
    victim = _entry_text("victim")
    refs = f"see {_REF}victim\n"
    fake = _fake_repo(monkeypatch, entries={_entry_path("victim"): victim}, refs=refs)

    # Gate: D in the staged batch triggers (13) and catches the dangling reference.
    del fake.staged[_entry_path("victim")]
    fake.worktree = dict(fake.staged)
    rc, out, err = _call("--root", str(tmp_path), "check", "--staged")
    assert rc != 0 and f"{_REF}victim cannot resolve" in err, f"闸门 D 批必须红: {err}"

    # test.full: full L1+L2+L3 runs (13) against the working tree after deletion.
    mb = _mb(tmp_path)
    (mb / "pitfalls" / "_data" / "kb" / "victim.yaml").write_text(victim, encoding="utf-8")
    (mb / "pitfalls" / "_data" / "kb" / "victim.yaml").unlink()
    (tmp_path / "docs").mkdir(exist_ok=True)
    (tmp_path / "docs" / "ref.md").write_text(refs, encoding="utf-8")
    fake.worktree = {"docs/ref.md": refs}
    rc, out, err = _call("--root", str(tmp_path), "check", "--all")
    assert rc != 0 and f"{_REF}victim cannot resolve" in err, f"test.full 全量 (13) 必须红: {err}"


def test_r2_rename_old_id_reference_red(tmp_path: Path, monkeypatch) -> None:
    old_path, new_path = _entry_path("old-id"), _entry_path("new-id", "git")
    fake = _fake_repo(
        monkeypatch,
        entries={old_path: _entry_text("old-id")},
        refs=f"mechanism: {_REF}old-id\n",
    )
    del fake.staged[old_path]
    fake.staged[new_path] = _entry_text("new-id", "git")
    fake.diff_lines = [f"R\t{old_path}\t{new_path}"]
    fake.worktree = dict(fake.staged)

    rc, out, err = _call("--root", str(tmp_path), "check", "--staged")
    assert rc != 0 and f"{_REF}old-id cannot resolve" in err, f"R 状态必须触发 (13): {err}"


def test_r3_tag_only_change_red(tmp_path: Path, monkeypatch) -> None:
    fake = _fake_repo(monkeypatch, entries={_entry_path("uses-target"): _entry_text("uses-target", tags=["target"])})
    fake.staged[TAG_PATH] = TAG_TEXT.replace('  - name: target\n    axis: 工具\n    desc: "target tool"\n', "")
    fake.worktree = dict(fake.staged)

    rc, out, err = _call("--root", str(tmp_path), "check", "--staged")
    assert rc != 0 and "tag 'target' is not in the closed vocabulary" in err, err
    assert "uses-target" in err, f"(9) 必须指出引用条目: {err}"
    assert _counter(out, "校验次数") == 0, "改动集无条目, L1 校验次数为 0"


def test_r4_uniqueness_uses_global_keys(tmp_path: Path, monkeypatch) -> None:
    anchor = _entry_text("anchor", triggers=["A1", "A2", "A3"])
    fake = _fake_repo(monkeypatch, entries={_entry_path("anchor"): anchor})

    fake.staged[_entry_path("new-one")] = _entry_text("new-one", triggers=["A1", "B2", "B3"])
    fake.worktree = dict(fake.staged)
    rc, out, err = _call("--root", str(tmp_path), "check", "--staged")
    assert rc != 0 and "duplicate (class, trigger) 'kb'/'A1'" in err, err
    assert _counter(out, "键读取次数") == 2

    fake.staged = dict(fake.head)
    fake.staged[_entry_path("anchor", "git")] = _entry_text("anchor", "git", triggers=["C1", "C2", "C3"])
    fake.worktree = dict(fake.staged)
    rc, out, err = _call("--root", str(tmp_path), "check", "--staged")
    assert rc != 0 and "duplicate id 'anchor'" in err, err
    assert _counter(out, "键读取次数") == 2


def test_r5_keys_come_from_staged_tree(tmp_path: Path, monkeypatch) -> None:
    staged_base = _entry_text("base", triggers=["T1", "Tbase2", "Tbase3"])
    worktree_base = _entry_text("base", triggers=["T2", "Tbase2", "Tbase3"])
    fake = _fake_repo(monkeypatch, entries={_entry_path("base"): staged_base})
    fake.worktree[_entry_path("base")] = worktree_base

    fake.staged[_entry_path("new")] = _entry_text("new", triggers=["T1", "N2", "N3"])
    rc, out, err = _call("--root", str(tmp_path), "check", "--staged")
    assert rc != 0 and "duplicate (class, trigger) 'kb'/'T1'" in err, f"键必须取暂存树 T1: {err}"

    fake.staged = dict(fake.head)
    fake.staged[_entry_path("new")] = _entry_text("new", triggers=["T2", "N2", "N3"])
    rc, out, err = _call("--root", str(tmp_path), "check", "--staged")
    assert rc == 0, f"工作树 T2 不得污染暂存键扫描: {err}"


def test_r6_counter_boundaries_add_and_delete_batches(tmp_path: Path, monkeypatch) -> None:
    fake = _fake_repo(monkeypatch, entries={_entry_path("base"): _entry_text("base")})

    added = {f"add-{i}": _entry_text(f"add-{i}") for i in range(3)}
    fake.staged.update({_entry_path(key): text for key, text in added.items()})
    fake.worktree = dict(fake.staged)
    rc, out, err = _call("--root", str(tmp_path), "check", "--staged")
    assert rc == 0, err
    assert _counter(out, "校验次数") == 3
    assert _counter(out, "键读取次数") == 4, "N = 改动后暂存树条目数 4"

    fake.head = dict(fake.staged)
    for key in ("add-1", "add-2"):
        del fake.staged[_entry_path(key)]
    fake.worktree = dict(fake.staged)
    rc, out, err = _call("--root", str(tmp_path), "check", "--staged")
    assert rc == 0, err
    assert _counter(out, "校验次数") == 0, "纯删除批校验次数为 0"
    assert _counter(out, "键读取次数") == 2, "N = 改动后暂存树条目数 2"


def test_r7_staged_worktree_pollution(tmp_path: Path, monkeypatch) -> None:
    clean = _entry_text("victim", triggers=["Y1", "Y2", "Y3"])
    colliding = _entry_text("victim", triggers=["X1", "Y2", "Y3"])
    fake = _fake_repo(
        monkeypatch,
        entries={
            _entry_path("anchor"): _entry_text("anchor", triggers=["X1", "X2", "X3"]),
            _entry_path("victim"): clean,
        },
    )

    fake.worktree[_entry_path("victim")] = colliding
    rc, out, err = _call("--root", str(tmp_path), "check", "--staged")
    assert rc == 0, f"暂存干净而工作树冲突必须绿: {err}"

    fake.staged[_entry_path("victim")] = colliding
    fake.worktree[_entry_path("victim")] = clean
    rc, out, err = _call("--root", str(tmp_path), "check", "--staged")
    assert rc != 0 and "duplicate (class, trigger) 'kb'/'X1'" in err, err


# --------------------------------------------------------------------------- reference scope


def test_reference_scan_keeps_test_pointers_and_pins_ref_paths(tmp_path: Path, monkeypatch) -> None:
    assert pc.REF_PATHS == (".",), f"REF_PATHS 应收敛到全仓 (无路径豁免), 实得 {pc.REF_PATHS}"
    assert pc.REF_RE.search(Path(__file__).read_text(encoding="utf-8")) is None, (
        "本测试源码不得含可匹配 REF_RE 的连续字面量 —— 这是 REF_PATHS 收敛到 (\".\",) 的前提"
    )
    fake = _FakeGit()
    fake.worktree = {
        "tests/unit/test_fake.py": f"#: {_REF}never-exists\n",
    }
    fake.install(monkeypatch)

    refs = pc._references(tmp_path, staged=False)
    assert refs == [("tests/unit/test_fake.py:1", "never-exists")], f"真实测试源码引用不得被排除: {refs}"
    problems = ps.check_tree([], [], refs, ["alive-id"])
    assert any(f"{_REF}never-exists cannot resolve" in p for p in problems), problems

    fake.worktree["docs/ref.md"] = f"{_REF}ghost-doc\n"
    refs = pc._references(tmp_path, staged=False)
    assert refs == [("docs/ref.md:1", "ghost-doc"), ("tests/unit/test_fake.py:1", "never-exists")], refs
    problems = ps.check_tree([], [], refs, ["alive-id"])
    assert any(f"{_REF}ghost-doc cannot resolve" in p for p in problems), problems


def test_reference_scan_staged_ignores_fixture_literals(tmp_path: Path, monkeypatch) -> None:
    victim = _entry_path("victim")
    fake = _fake_repo(monkeypatch, entries={victim: _entry_text("victim")})
    own_source = Path(__file__).read_text(encoding="utf-8")
    fake.staged["skill/tests/" + Path(__file__).name] = own_source
    fake.worktree = dict(fake.staged)
    del fake.staged[victim]

    assert pc._references(tmp_path, staged=True) == [], "本文件自身源码不产生悬空引用"
    rc, out, err = _call("--root", str(tmp_path), "check", "--staged")
    assert rc == 0, f"D 批仅测试源码不得拦: {err}"

    fake.staged["docs/ref.md"] = f"{_REF}victim\n"
    rc, out, err = _call("--root", str(tmp_path), "check", "--staged")
    assert rc != 0 and f"{_REF}victim cannot resolve" in err, err
