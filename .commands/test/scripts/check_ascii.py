"""非 ASCII 图形符号检查(表 A)的增量 / 全库执行器(26-11-30 测试提速改造)。

2026-12-17 用户拍板: 仅保留检查能力, 不自动执行、不强制要求; 本脚本是手工周期清理入口,
不随提交自动运行。判据单点不复制: 常量与扫描面在 tests/unit/_ascii_symbol_frozen.py, 计数与 finding 逻辑复用
tests/unit/test_ascii_symbol_guard.py 的 _count_text / _findings。本脚本只把「扫哪些文件」从
全库换成给定文件清单 —— 不改阈值、不缩样本、不松判据、不加静默重试。

用法:
    commands run test.ascii -- <文件...>   # 只扫给定文件(可选增量)
    commands run test.ascii                # 无参即全库扫描(手工周期清理入口)

无参 = 全库模式(只读); 发现新增表 A 符号 → 打印明细并 rc=1; 干净 → rc=0。
"""

from __future__ import annotations

import sys
from collections import Counter
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[3]  # .commands/test/scripts/ → 仓库根
TESTS_UNIT = REPO_ROOT / "tests" / "unit"
if str(TESTS_UNIT) not in sys.path:
    sys.path.insert(0, str(TESTS_UNIT))

from _ascii_symbol_frozen import (  # noqa: E402
    EXCLUDE_DIRS, EXCLUDE_FILES, FROZEN, collect_files,
)
from test_ascii_symbol_guard import Cell, _count_text, _findings  # noqa: E402

USAGE = (
    "用法: commands run test.ascii -- <文件...>   (只扫给定文件, 可选增量)\n"
    "      commands run test.ascii              (无参即全库扫描, 手工周期清理入口)\n"
    "发现表 A 禁用符号的新增 / 超量即 rc=1; 确需豁免走 _ascii_symbol_frozen.py 三张排除表并写明理由。"
)


def _normalize(rel: str) -> str:
    rel = rel.replace("\\", "/")
    return rel[2:] if rel.startswith("./") else rel


def eligible_files(changed: list[str] | None) -> list[str]:
    """扫描面 = collect_files 口径 ∩ changed(增量时) − 排除面; 纯函数, 便于自测。

    collect_files 覆 SCAN_ROOTS + 根级候选文件(按 SCAN_SUFFIXES 收), 与全库对账同一份口径;
    增量只在此面上取 changed 交集, 避免把 docs/memory-bank 等不在扫描面的文件误判。
    """
    surface = {p.relative_to(REPO_ROOT).as_posix() for p in collect_files(REPO_ROOT)}
    if changed is not None:
        surface &= {_normalize(p) for p in changed}
    return sorted(
        rel for rel in surface if not any(rel.startswith(d) for d in EXCLUDE_DIRS) and rel not in EXCLUDE_FILES
    )


def scan(changed: list[str] | None = None) -> tuple[Counter, list[str]]:
    """扫指定文件(None = 全库), 返回 (按 (文件,类) 计数, findings)。"""
    actual: Counter[Cell] = Counter()
    for rel in eligible_files(changed):
        path = REPO_ROOT / rel
        if not path.is_file():  # 删除文件 / 分片里的旧路径: 跳过
            continue
        actual.update(_count_text(rel, path.read_text(encoding="utf-8", errors="ignore")))
    findings = _findings(dict(actual), FROZEN, lambda rel: (REPO_ROOT / rel).exists())
    return actual, findings


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if "--safety" in argv:
        print("action-without-args: 无参=全库扫描(只读, 手工周期清理入口, 但仍属真动作, 冒烟跳过)")
        return 0
    if "--help" in argv or "-h" in argv:
        print(USAGE)
        return 0

    incremental = bool(argv)
    actual, findings = scan(argv if incremental else None)
    mode = "增量" if incremental else "全库"
    if findings:
        print(f"[check_ascii] {mode}扫描判红: {len(findings)} 条新增/超量")
        for line in findings:
            print(f"  {line}")
        print("NEXT: 移除表 A 禁用符号; 确需豁免在 _ascii_symbol_frozen.py 三张排除表登记理由")
        return 1
    print(f"[check_ascii] {mode}扫描通过: {len(actual)} 个 (文件,类) 命中, 0 条新增")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
