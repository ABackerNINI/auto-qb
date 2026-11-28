"""test_gate_timeouts 测试计划: 闸门链 timeout 值级守卫。

守什么: 闸门链 timeout 2026-11-29 经用户授权抬到 1200(ship.commit / ship.gate 600→1200;
test.quick 900→1200, test.full 26-11-02 有 900→1800 同款先例 b8f7e870)。此前 tests/ 与
scripts/ 无任何断言读这些配置 —— 静默回落 1200→900 可全绿过闸(多 clone 并发机载下闸门会
重新开始假红, 见 memory-bank/pitfalls/testing/multi-clone-gate-load.md)。本守卫把
「改动必过守卫」的意图(B1-b test_skill_caps_values_are_locked 先例)铺到闸门链 timeout:
后续每次授权调整随批更新本文件期望值, 调整行为在 diff 里可见。

## 测试计划

- test_gate_chain_timeouts_are_locked: 三处 timeout 与期望 dict 精确相等(调大/调小/删键都红)。

红验: 临时把期望值改错(如 ship.commit 期望 900)或删掉任一 timeout 键 ⇒ 本用例立刻红;
绿验: 期望与两份 config.toml 实值一致。
"""

from __future__ import annotations

import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

# 授权链期望值(2026-11-29 用户授权): 每次调整闸门链 timeout 须随批更新本 dict。
EXPECTED: dict[str, int] = {
    "ship.commit": 1200,
    "ship.gate": 1200,
    "test.quick": 1200,
}

_SOURCES: dict[str, Path] = {
    "ship.commit": ROOT / ".commands/my-commit-flow/ship/config.toml",
    "ship.gate": ROOT / ".commands/my-commit-flow/ship/config.toml",
    "test.quick": ROOT / ".commands/test/config.toml",
}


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
