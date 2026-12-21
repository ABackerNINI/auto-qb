"""test_gate_timeouts 测试计划: 闸门链 timeout 值级守卫。

守什么: 闸门链 timeout 经用户授权抬档后(ship.commit / ship.gate 1800[2026-12-17 授权, 由 1200 再抬];
test.quick 1200; test.full 1800, 26-12-06 闸门改跑带覆盖率 full 时由 900 抬到 1800), 静默回落会让闸门假红。
此前 tests/ 与 scripts/ 无任何断言读这些配置 —— 静默回落 1200→900 可全绿过闸(多 clone 并发机载下闸门会
重新开始假红, 见 kb.pit show multi-clone-gate-load)。本守卫把
「改动必过守卫」的意图(B1-b test_skill_caps_values_are_locked 先例)铺到闸门链 timeout:
后续每次授权调整随批更新本文件期望值, 调整行为在 diff 里可见。

2026-12-17 授权: ship.commit / ship.gate 1200→1800 —— 包/引擎闸门当时(test.pkg / test.pkg.scoped, 26-12-22 合并为 test.commands)各自抬到 1800
(套件 154→956 例, 空载 -n8 整跑 1072s), ship 照搬全部 auto 闸门, 必须与闸门上限同档, 否则嵌套闸门先被截。

## 测试计划

- test_gate_chain_timeouts_are_locked: 四处 task timeout 与期望 dict 精确相等(调大/调小/删键都红)。
- test_commit_gate_timeout_is_locked: 提交闸门(跑 test.full 的那条 [[gates]])自身 timeout 锁 1800
  (计划 26-12-06-0854 S2: 闸门改跑带覆盖率 full, 900 会腰斩成假红)。

红验: 临时把期望值改错(如 ship.commit 期望 900)或删掉任一 timeout 键 ⇒ 本用例立刻红;
绿验: 期望与两份 config.toml 实值一致。
"""

from __future__ import annotations

import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

# 授权链期望值(2026-11-29 首次授权; 2026-12-17 ship.commit/ship.gate 1200→1800):
# 每次调整闸门链 timeout 须随批更新本 dict。
EXPECTED: dict[str, int] = {
    "ship.commit": 1800,
    "ship.gate": 1800,
    "test.quick": 1200,
    "test.full": 1800,
}

_SOURCES: dict[str, Path] = {
    "ship.commit": ROOT / ".commands/my-commit-flow/ship/config.toml",
    "ship.gate": ROOT / ".commands/my-commit-flow/ship/config.toml",
    "test.quick": ROOT / ".commands/test/config.toml",
    "test.full": ROOT / ".commands/test/config.toml",
}

# 提交闸门自身 timeout(计划 26-12-06-0854 §04 S2: 闸门改跑带覆盖率的 full, 900→1800)。
# 闸门条目在 .my-commit-flow.toml 的 [[gates]] 数组里, 不是 tasks 表, 故单独断言。
GATE_CONFIG = ROOT / ".commands/my-commit-flow/.my-commit-flow.toml"
GATE_TIMEOUT_EXPECTED = 1800


def test_gate_chain_timeouts_are_locked() -> None:
    actual: dict[str, int] = {}
    for tid, path in _SOURCES.items():
        with path.open("rb") as fh:
            data = tomllib.load(fh)
        timeout = data["tasks"][tid].get("timeout")
        assert isinstance(timeout, int) and timeout > 0, (
            f"{tid}: {path.relative_to(ROOT)} 缺合法 timeout 键(现值 {timeout!r}) —— "
            f"静默回落到引擎默认会让多 clone 机载下闸门假红复发; 授权调整须随批更新 test_gate_timeouts.EXPECTED"
        )
        actual[tid] = timeout
    assert actual == EXPECTED, (
        f"闸门链 timeout 与授权期望漂移:\n  期望: {EXPECTED}\n  实际: {actual}\n"
        f"调整 timeout 必须有用户授权并随批更新本用例期望值"
    )


def test_commit_gate_timeout_is_locked() -> None:
    """提交闸门那条(跑 test.full 的)自身 timeout 必须锁在 1800。

    只锁 task 表不够: 闸门条目的 timeout 独立于 test.full 的 timeout, 静默回落 900 会把
    带覆盖率的全量腰斩成假红(多 clone 并发实测 600s+)。
    """
    with GATE_CONFIG.open("rb") as fh:
        data = tomllib.load(fh)
    gates = [g for g in data.get("gates", []) if any("test.full" in str(c) for c in g.get("run", []))]
    assert len(gates) == 1, f"应恰有一条跑 test.full 的提交闸门, 实际 {len(gates)} 条"
    timeout = gates[0].get("timeout")
    assert timeout == GATE_TIMEOUT_EXPECTED, (
        f"提交闸门 timeout 漂移: 期望 {GATE_TIMEOUT_EXPECTED}, 实际 {timeout!r} —— "
        f"带覆盖率的 full 空载 324s、多 clone 并发 600s+, 900 会腰斩成假红"
    )
