"""test_kb_pit_cmd: kb.pit 五命令的单元测试 (计划 26-12-04-0912 section 3.2 / section 04 cmd 行)。

## 测试计划(每个测试函数一条)

- test_pit_recur_appends_log_and_preserves_fields: recur 追加 {date, why}, 长度与 UTC+8 日期正确, 其它字段逐项不变, 缺 id 非零退出
- test_pit_tag_add_enforces_closed_vocab: tag-add 带 axis+desc 落词表, 重名与词表外 axis 拒
- test_pit_tag_rm_refuses_referenced_tag: tag-rm 红验 —— 造一条引用该 tag 的条目, 删 tag 必须非零退出并打印引用清单; 撤掉引用后转绿
- test_pit_show_prints_full_entry: show 打印单条全文 (触发/判别/处置/守阵/复发/notes), 缺 id 非零退出
- test_pit_check_staged_counters_add_and_delete: check --staged 两个计数器, ADD 与 DELETE 两个边界都断言键读取次数 == N (改动后的树条目数)
- test_pit_check_staged_uses_index_not_worktree: section 3.5 反向用例 —— 暂存干净而工作树冲突必须绿, 暂存冲突而工作树已修必须红
- test_pit_check_all_reads_worktree_and_runs_l3: check --all 从真实工作树读条目(校验次数==条目数), 且 L3 旧 md 必须判红
- test_kb_pit_is_registered: kb.pit 已收录进 .commands/kb (收录协议; 不接线 = 没人跑)
- test_kb_pit_find_routes_are_registered: kb.find/kb.pit 注册与接线(kb.find run/timeout=120); AGENTS/README/kb-structure 出现的 kb.* 路由 id 全部对账 config.toml
- test_kb_memory_bank_scripts_use_uv_run_python: kb/doc 两包所有脚本命令必须走 uv run python(裸 python 不保证项目 venv, 从项目外 cwd 启动会缺 yaml)
- test_commands_skill_guides_project_root: commands SKILL.md 只教项目根跑(wrapper 从 cwd 找项目), wrapper.md 把 cwd 跑偏降级为诊断

git 子进程一律用内存索引替身 (sidefx 守卫只允许 node, 真起 git 会越界)。替身覆盖命令实际调用的四类
git 入口: rev-parse / ls-files / show :blob / diff --cached / grep --cached, 且只返回暂存侧内容。
"""
from __future__ import annotations

import io
import re
import subprocess
import sys
import tomllib
from contextlib import redirect_stderr, redirect_stdout
from datetime import datetime, timedelta, timezone
from pathlib import Path

import yaml

TESTS_DIR = Path(__file__).resolve().parent
ROOT = TESTS_DIR.parent.parent
SKILL_SCRIPTS = ROOT / ".agents" / "skills" / "memory-bank" / "scripts"
if str(SKILL_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SKILL_SCRIPTS))

import pitfall_cmd as pc  # noqa: E402
import pitfall_store as ps  # noqa: E402

GUARD = "tests/unit/test_x.py::test_y"
PY_REF_RE = re.compile(r"kb\.pit\s+show\s+[a-z0-9][a-z0-9-]*")
# `kb.pit show` / `kb.find --classes` 等子命令形态统一归一到 config.toml 的 task id。
ROUTE_DOCS = (
    Path("AGENTS.md"),
    Path("memory-bank/README.md"),
    Path(".agents/skills/memory-bank/references/kb-structure.md"),
)
TASK_ID_RE = re.compile(r"\b(kb\.[a-z][a-z0-9]*(?:-[a-z0-9]+)*)\b")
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
    class_name: str,
    triggers: list[str],
    tags: list[str],
    *,
    guard: str | None = GUARD,
    reason: str | None = None,
) -> dict:
    data = {
        "id": entry_id,
        "class": class_name,
        "title": f"title {entry_id}",
        "triggers": list(triggers),
        "tags": list(tags),
        "trigger": f"trigger {entry_id}",
        "diagnose": f"diagnose {entry_id}",
        "fix": f"fix {entry_id}",
        "guard": guard,
        "status": "open",
    }
    if reason is not None:
        data["no_guard_reason"] = reason
    return data


def _entry_text(entry_id: str, class_name: str, triggers: list[str], tags: list[str]) -> str:
    return yaml.safe_dump(_entry_data(entry_id, class_name, triggers, tags), allow_unicode=True, sort_keys=False)


def _entry_path(entry_id: str, class_name: str = "kb") -> str:
    return f"{DATA_PREFIX}{class_name}/{entry_id}.yaml"


def _write_yaml(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(yaml.safe_dump(data, allow_unicode=True, sort_keys=False), encoding="utf-8")


def _mb(base: Path) -> Path:
    mb = base / "memory-bank"
    data_dir = mb / "pitfalls" / "_data"
    data_dir.mkdir(parents=True, exist_ok=True)
    for class_name in ps.CLASSES:
        (data_dir / class_name).mkdir(exist_ok=True)
    (data_dir / "_misses.jsonl").write_text("", encoding="utf-8")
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
    """In-memory HEAD/index/worktree model; only the git surface kb.pit check uses."""
    def __init__(self) -> None:
        self.head: dict[str, str] = {}
        self.staged: dict[str, str] = {}
        self.worktree: dict[str, str] = {}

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
        lines: list[str] = []
        for rel in sorted(source):
            for lineno, line in enumerate(source[rel].splitlines(), 1):
                if PY_REF_RE.search(line):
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


# --------------------------------------------------------------------------- recur


def test_pit_recur_appends_log_and_preserves_fields(tmp_path: Path) -> None:
    mb = _mb(tmp_path)
    path = mb / "pitfalls" / "_data" / "kb" / "entry-one.yaml"
    data = _entry_data("entry-one", "kb", ["a1", "a2", "a3"], ["tbd"])
    data["notes"] = "keep this note"
    _write_yaml(path, data)

    rc, out, err = _call("--root", str(tmp_path), "recur", "entry-one", "--why", "missed the trigger")
    assert rc == 0, err
    got = yaml.safe_load(path.read_text(encoding="utf-8"))
    assert len(got["recurrence_log"]) == 1, "首次 recur 后长度必须为 1"
    expected_date = pc.utc8_today()
    assert expected_date == datetime.now(timezone(timedelta(hours=8))).replace(tzinfo=None).strftime("%Y-%m-%d")
    assert got["recurrence_log"][0] == {"date": expected_date, "why": "missed the trigger"}
    for key, value in data.items():
        assert got[key] == value, f"recur 不得改动字段 {key}"

    rc, out, err = _call("--root", str(tmp_path), "recur", "entry-one", "--why", "again")
    assert rc == 0, err
    assert len(yaml.safe_load(path.read_text(encoding="utf-8"))["recurrence_log"]) == 2

    rc, out, err = _call("--root", str(tmp_path), "recur", "no-such-entry", "--why", "x")
    assert rc != 0 and "entry not found" in err


# --------------------------------------------------------------------------- tag vocabulary


def test_pit_tag_add_enforces_closed_vocab(tmp_path: Path) -> None:
    mb = _mb(tmp_path)
    vocab_path = mb / "pitfalls" / "_data" / "_tags.yaml"

    rc, out, err = _call("--root", str(tmp_path), "tag-add", "my-tool", "--axis", "工具", "--desc", "my tool desc")
    assert rc == 0, err
    vocab, problems = ps.parse_tag_vocab(vocab_path.read_text(encoding="utf-8"))
    assert problems == []
    assert vocab["my-tool"]["axis"] == "工具" and vocab["my-tool"]["desc"] == "my tool desc"
    assert "tbd" in vocab and "config" in vocab, "新增 tag 不得丢既有词条"

    rc, out, err = _call("--root", str(tmp_path), "tag-add", "my-tool", "--axis", "工具", "--desc", "duplicate")
    assert rc != 0 and "already exists" in err
    rc, out, err = _call(
        "--root", str(tmp_path), "tag-add", "bad-axis", "--axis", "层", "--desc", "outside the closed set"
    )
    assert rc != 0 and "axis must be one of" in err


def test_pit_tag_rm_refuses_referenced_tag(tmp_path: Path) -> None:
    mb = _mb(tmp_path)
    data_dir = mb / "pitfalls" / "_data"
    entry_path = data_dir / "kb" / "uses-target.yaml"
    vocab_path = data_dir / "_tags.yaml"
    _write_yaml(entry_path, _entry_data("uses-target", "kb", ["u1", "u2", "u3"], ["target"]))

    rc, out, err = _call("--root", str(tmp_path), "tag-rm", "target")
    assert rc != 0, "仍被引用的 tag 必须拒删"
    assert "uses-target" in err, f"拒删时必须打印引用清单: {err}"
    vocab, _ = ps.parse_tag_vocab(vocab_path.read_text(encoding="utf-8"))
    assert "target" in vocab, "拒删后词表必须逐字节不变"

    data = yaml.safe_load(entry_path.read_text(encoding="utf-8"))
    data["tags"] = ["tbd"]
    _write_yaml(entry_path, data)
    rc, out, err = _call("--root", str(tmp_path), "tag-rm", "target")
    assert rc == 0, err
    vocab, _ = ps.parse_tag_vocab(vocab_path.read_text(encoding="utf-8"))
    assert "target" not in vocab and "tbd" in vocab


# --------------------------------------------------------------------------- show


def test_pit_show_prints_full_entry(tmp_path: Path) -> None:
    mb = _mb(tmp_path)
    data = _entry_data("show-me", "git", ["s1", "s2", "s3"], ["tbd"])
    data["recurrence_log"] = [{"date": "2026-12-01", "why": "reason"}]
    data["notes"] = "a note for show"
    _write_yaml(mb / "pitfalls" / "_data" / "git" / "show-me.yaml", data)

    rc, out, err = _call("--root", str(tmp_path), "show", "show-me")
    assert rc == 0, err
    for token in ("trigger:", "diagnose:", "fix:", "guard:", "recurrence_log:", "2026-12-01", "a note for show"):
        assert token in out, f"show 输出缺 {token}: {out}"

    rc, out, err = _call("--root", str(tmp_path), "show", "missing-entry")
    assert rc != 0 and "entry not found" in err


# --------------------------------------------------------------------------- check --staged


def test_pit_check_staged_counters_add_and_delete(tmp_path: Path, monkeypatch) -> None:
    base = _entry_text("base", "kb", ["a1", "a2", "a3"], ["tbd"])
    fake = _FakeGit()
    # Committed state: vocabulary + base entry. Staged state: one entry added.
    fake.head = {TAG_PATH: TAG_TEXT, _entry_path("base"): base}
    fake.staged = dict(fake.head)
    fake.staged[_entry_path("added")] = _entry_text("added", "kb", ["b1", "b2", "b3"], ["tbd"])
    fake.worktree = dict(fake.staged)
    fake.install(monkeypatch)

    rc, out, err = _call("--root", str(tmp_path), "check", "--staged")
    assert rc == 0, f"ADD 后暂存树必须绿: {err}"
    assert _counter(out, "校验次数") == 1
    assert _counter(out, "键读取次数") == 2, "键读取次数 == 改动后的暂存树条目数 N"

    # DELETE boundary: pure D batch, N becomes 1; validated = 0.
    fake.head = dict(fake.staged)
    del fake.staged[_entry_path("added")]
    fake.worktree = dict(fake.staged)
    rc, out, err = _call("--root", str(tmp_path), "check", "--staged")
    assert rc == 0, f"DELETE 后暂存树必须绿: {err}"
    assert _counter(out, "校验次数") == 0, "纯 D 批次校验次数为 0, 由 13 兜底"
    assert _counter(out, "键读取次数") == 1, "删除批也断言 == N (改动后的值)"


def test_pit_check_staged_uses_index_not_worktree(tmp_path: Path, monkeypatch) -> None:
    clean = _entry_text("victim", "kb", ["y1", "y2", "y3"], ["tbd"])
    colliding = _entry_text("victim", "kb", ["x1", "y2", "y3"], ["tbd"])
    anchor = _entry_text("anchor", "kb", ["x1", "x2", "x3"], ["tbd"])
    fake = _FakeGit()
    fake.head = {TAG_PATH: TAG_TEXT, _entry_path("anchor"): anchor, _entry_path("victim"): clean}
    fake.staged = dict(fake.head)
    fake.worktree = dict(fake.head)
    fake.install(monkeypatch)

    # Staged clean, working tree collides: --staged must stay green.
    fake.worktree[_entry_path("victim")] = colliding
    rc, out, err = _call("--root", str(tmp_path), "check", "--staged")
    assert rc == 0, f"暂存干净时工作树冲突不得影响 --staged: {err}"

    # Staged collides, working tree fixed: --staged must go red.
    fake.staged[_entry_path("victim")] = colliding
    fake.worktree[_entry_path("victim")] = clean
    rc, out, err = _call("--root", str(tmp_path), "check", "--staged")
    assert rc != 0, "暂存冲突时工作树已修也必须红"
    assert "duplicate (class, trigger)" in err, f"红因必须指向暂存里的撞词: {err}"


def test_kb_pit_is_registered() -> None:
    config = (ROOT / ".commands" / "kb" / "config.toml").read_text(encoding="utf-8")
    assert '[tasks."kb.pit"]' in config, "kb.pit 必须收录进 .commands/kb"
    assert "pitfall_cmd.py" in config


def test_kb_pit_find_routes_are_registered() -> None:
    config_text = (ROOT / ".commands" / "kb" / "config.toml").read_text(encoding="utf-8")
    assert '[tasks."kb.find"]' in config_text, "kb.find 必须收录进 .commands/kb"
    assert '[tasks."kb.pit"]' in config_text, "kb.pit 必须收录进 .commands/kb"
    tasks = tomllib.loads(config_text)["tasks"]
    find_task = tasks["kb.find"]
    assert find_task["run"] == ["uv run python <skill-dir:memory-bank>/scripts/pitfall_find.py <args>"]
    assert find_task["timeout"] == 120

    route_ids: set[str] = set()
    for rel in ROUTE_DOCS:
        text = (ROOT / rel).read_text(encoding="utf-8")
        ids = set(TASK_ID_RE.findall(text))
        route_ids.update(ids)
        missing = sorted(ids - tasks.keys())
        assert not missing, f"{rel} 提到的路由 task 未注册: {missing}"
    assert {"kb.find", "kb.pit"} <= route_ids, "README/AGENTS/kb-structure 必须保留坑档路由 id"


def test_kb_memory_bank_scripts_use_uv_run_python() -> None:
    """kb/doc 两包所有指向脚本的命令必须走 `uv run python`。

    裸 python 从 PATH 解析, 不保证项目 venv —— 从项目外 cwd 用全路径 run.py 启动引擎时,
    子进程继承不到 venv, `import yaml` 直接 ModuleNotFoundError (2026-12-11 实测 kb.active /
    kb.gate / doc.caps 都因此红)。引擎子进程 cwd 已是项目根, `uv run python` 会从项目 pyproject 套上 venv。
    """
    for pack, marker in (("kb", "<skill-dir:memory-bank>/scripts/"), ("doc", "scripts/")):
        config_text = (ROOT / ".commands" / pack / "config.toml").read_text(encoding="utf-8")
        tasks = tomllib.loads(config_text)["tasks"]
        script_cmds = [cmd for task in tasks.values() for cmd in task.get("run", []) if marker in cmd]
        assert script_cmds, f"{pack} 包应有指向脚本的命令"
        bare = [cmd for cmd in script_cmds if not cmd.lstrip().startswith("uv run python")]
        assert not bare, f"{pack} 包禁止裸 python 脚本命令, 会丢项目 venv 缺 yaml: %s" % bare


def test_commands_skill_guides_project_root() -> None:
    """commands SKILL.md 是 AI 跑命令的第一入口, 主引导只能教正道: 先 cd 到项目根, 再 commands run。

    wrapper 从 cwd 向上找 .commands, 设计前提就是"人在项目里"; 项目外写法只是异常诊断, 不得进主引导
    (进主引导等于给非正道开绿灯, 2026-12-11 实测踩过)。细则放 references/wrapper.md(SKILL.md 3000 字符硬限)。
    """
    skill = (ROOT / ".agents" / "skills" / "commands" / "SKILL.md").read_text(encoding="utf-8")
    wrapper = (ROOT / ".agents" / "skills" / "commands" / "references" / "wrapper.md").read_text(encoding="utf-8")
    assert "命令只在项目根跑" in skill, "SKILL.md 主引导必须钉死项目根跑"
    assert "先 cd 过去" in skill, "SKILL.md 缺先 cd 到项目根的动作"
    assert "cwd 不在根见 wrapper.md" in skill, "SKILL.md 缺 cwd 跑偏的下钻指针"
    assert "uv run --project" not in skill, "项目外写法不得进主引导, 只能在 wrapper.md 作诊断"
    assert "没装时展开" not in skill, "记法节不得留裸 python 展开 run.py 的旧入口(丢 venv)"
    assert "真实入口" not in skill, "记法节不得留真实入口句(与入口节重复)"
    assert "没装按上节装一次" not in skill, "记法节不得留装 wrapper 的处置(入口节已完整覆盖)"
    assert "cwd 不在项目根" in wrapper, "wrapper.md 缺 cwd 跑偏诊断节"
    assert "正道只有一条" in wrapper, "wrapper.md 必须把 cd 到项目根标为正道"
    assert "裸 `python`" in wrapper, "wrapper.md 缺裸 python 丢 venv 的判据"


# --------------------------------------------------------------------------- check --all


def test_pit_check_all_reads_worktree_and_runs_l3(tmp_path: Path, monkeypatch) -> None:
    mb = _mb(tmp_path)
    _write_yaml(
        mb / "pitfalls" / "_data" / "kb" / "allone.yaml",
        _entry_data("allone", "kb", ["a1", "a2", "a3"], ["tbd"]),
    )
    fake = _FakeGit()
    fake.install(monkeypatch)

    rc, out, err = _call("--root", str(tmp_path), "check", "--all")
    assert rc == 0, f"clean worktree entry must pass: {err}"
    assert _counter(out, "校验次数") == 1, "--all uses changed=all_entries"
    assert _counter(out, "键读取次数") == 1

    (mb / "pitfalls" / "legacy.md").write_text("old pitfall note", encoding="utf-8")
    rc, out, err = _call("--root", str(tmp_path), "check", "--all")
    assert rc != 0 and "obsolete markdown pitfall entry still present" in err, f"L3 must run: {err}"
