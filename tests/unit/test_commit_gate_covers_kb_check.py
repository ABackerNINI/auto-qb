"""提交闸门覆盖面薄守卫(计划 26-12-28-0236 1d 步 ⑧/⑪, 归项目基建守卫)。

1d 之前 `test_commit_gate_covers_kb_check` 逐条比对 `kb.check` 的 `<脚本> --check` 与
`.my-commit-flow.toml` 的脚本行 —— 两份清单各自演化即漂移, 且对经 task id 挂载的守卫不可见。
1d 起 memory-bank/ 与 .agents/skills/memory-bank/** 的闸门只引用命令引擎的 task id
(kb.check / kb.docmap / kb.anchor), 覆盖面单点在 memory-bank skill 的 commands.toml;
本守卫只钉「只引用 task id + 三条 task id 已挂载 + match 同时覆盖项目库与 skill 库」,
不再抄第二份校验清单。

## 测试计划

- test_commit_gate_covers_kb_check: 命中 memory-bank/* 或 .agents/skills/memory-bank/* 的闸门只引用 task id, 且三条 kb 守卫 task id 齐备
- test_commit_gate_kb_skill_match_surface: 知识库闸门 match 同时覆盖项目库与 skill 库, test.commands 闸门 match/占位符覆盖 skill 子目录而非根级文件
- test_commit_gate_kb_run_accepts_python_placeholder: 知识库闸门 run 行接受 2e 的 <python> 解释器占位符, 仍拒绝直调脚本与异构 run
"""

from __future__ import annotations

import re
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
GATE_CFG = ROOT / ".commands/my-commit-flow/.my-commit-flow.toml"
KB_COMMANDS = ROOT / ".agents/skills/memory-bank/commands.toml"
# 经命令引擎挂 task id 的 run 行; 解释器允许 2e 的 <python> 占位符, 参数部分只允许 `-- ...`, 不允许再抄脚本路径
_TASK_RUN = re.compile(
    r"^(?:python|<python>) <skill-dir:commands>/scripts/run\.py run ([a-z0-9][a-z0-9._-]*)(?: -- .*)?$"
)
KB_MATCHES = frozenset({"memory-bank/*", ".agents/skills/memory-bank/*"})
KB_TASK_IDS = ("kb.check", "kb.docmap", "kb.anchor")


def _gates() -> list[dict]:
    with GATE_CFG.open("rb") as fh:
        return tomllib.load(fh).get("gates", [])


def test_commit_gate_covers_kb_check() -> None:
    """闸门对 memory-bank/ 与 .agents/skills/memory-bank/** 只引用 task id。"""
    gates = _gates()
    kb_gates = [g for g in gates if KB_MATCHES & set(g.get("match", []))]
    assert kb_gates, "找不到覆盖 memory-bank/ 与 .agents/skills/memory-bank/* 的闸门"

    runs: list[str] = []
    ids: set[str] = set()
    for g in kb_gates:
        for run in g.get("run", []):
            runs.append(run)
            m = _TASK_RUN.match(run)
            assert m is not None, (f"知识库闸门只允许经命令引擎挂 task id, 发现直调/异构 run: {run!r}")
            ids.add(m.group(1))
        assert "<skill-dir:memory-bank>/scripts/" not in " ".join(g.get("run", [])), ("知识库闸门不得再抄 memory-bank 脚本路径")

    with KB_COMMANDS.open("rb") as fh:
        defined = set(tomllib.load(fh).get("tasks", {}))
    for tid in KB_TASK_IDS:
        assert tid in ids, f"知识库闸门漏挂 task id {tid}: 实得 {sorted(ids)}"
        assert tid in defined, f"memory-bank/commands.toml 未定义 task id {tid}"

    # 覆盖面单点确认: 三条守卫都在 kb 注册表的同一处声明, 闸门不持有副本
    assert runs, "知识库闸门 run 清单为空"


def test_commit_gate_kb_skill_match_surface() -> None:
    """知识库闸门 match 覆盖项目库与 skill 库; test.commands 覆盖 skill 子目录。"""
    gates = _gates()
    kb_gate = [g for g in gates if KB_MATCHES <= set(g.get("match", []))]
    assert len(kb_gate) == 1, f"应恰有一条同时覆盖 memory-bank/* 与 .agents/skills/memory-bank/* 的闸门, 实得 {len(kb_gate)}"

    cmd_gates = [g for g in gates if any("test.commands" in r for r in g.get("run", []))]
    assert len(cmd_gates) == 1, "test.commands 闸门应只有一条"
    gate = cmd_gates[0]
    assert ".agents/skills/*/*" in gate.get("match", []), "test.commands match 未扩到 skill 子目录"
    assert "<changed:.commands/**|.agents/skills/*/*>" in " ".join(gate.get("run",
                                                                            [])), ("test.commands OR 占位符未扩到 skill 子目录")


def test_commit_gate_kb_run_accepts_python_placeholder() -> None:
    """2e 的 <python> 占位符与旧 python 字面量等价, 直调脚本/异构 run 一律拒收。"""
    assert _TASK_RUN.match("<python> <skill-dir:commands>/scripts/run.py run kb.check").group(1) == "kb.check"
    assert _TASK_RUN.match("python <skill-dir:commands>/scripts/run.py run kb.check -- --quiet").group(1) == "kb.check"
    for bad in (
        "<python> <skill-dir:memory-bank>/scripts/check_kb_structure.py --check",
        "python <skill-dir:commands>/scripts/run.py run kb.check && echo hack",
        "<python> <skill-dir:commands>/scripts/run.py run-kb.check",
    ):
        assert _TASK_RUN.match(bad) is None, f"异构/直调 run 应被拒: {bad!r}"
