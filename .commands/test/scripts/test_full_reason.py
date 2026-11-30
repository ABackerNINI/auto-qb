"""test.full 的 --reason 守门包装器(26-11-30 测试提速改造 D5)。

用法:
    commands run test.full -- --reason "改了流量聚合, 全量复核"
    python .commands/test/scripts/test_full_reason.py --reason "改了流量聚合, 全量复核"

无 --reason(或空理由)→ rc=1 + 用法, **不跑 pytest**; 有 → 执行原 full 命令
`uv run pytest tests -q`(额外参数原样透传给 pytest)。本包装只做「确认理由」一件事:
不缩样本、不松判据、不加静默重试, 覆盖率闸仍由全量收集面上的 conftest 判定。

自测: .commands/test/scripts/test_test_full_reason.py(纯函数 + main 用替身, 不真跑 pytest)。
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[3]  # .commands/test/scripts/ → 仓库根
PYTEST_CMD = ["uv", "run", "pytest", "tests", "-q"]
USAGE = (
    "用法: commands run test.full -- --reason \"<本次全量复核的理由>\"\n"
    "      python .commands/test/scripts/test_full_reason.py --reason \"<理由>\"\n"
    "test.full 是低频显式全量兜底(重测试已移出 quick), 必须写明理由才执行。"
)


def parse_reason(argv: list[str]) -> tuple[str | None, list[str]]:
    """从 argv 抽出 --reason / --reason=<text>; 其余参数原样返回给 pytest。纯函数。

    缺值 / 空串一律返回 None(由 main 统一按「无理由」拒跑, 不猜默认理由)。
    """
    reason: str | None = None
    rest: list[str] = []
    i = 0
    while i < len(argv):
        arg = argv[i]
        if arg == "--reason":
            # 下一个是另一个旗标(以 - 开头)或缺值 → 视为无理由, 且不吞掉那个旗标。
            if i + 1 < len(argv) and not argv[i + 1].startswith("-"):
                reason = argv[i + 1]
                i += 2
            else:
                i += 1
            continue
        if arg.startswith("--reason="):
            reason = arg.split("=", 1)[1]
            i += 1
            continue
        if arg == "--":  # 引擎 REMAINDER 可能留前导分隔符
            i += 1
            continue
        rest.append(arg)
        i += 1
    return reason, rest


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if "--safety" in argv:
        # 冒烟探针: 无参只打印用法并 rc=1, 不执行 pytest —— 不是「无参即真动作」的脚本。
        print("safe: 无 --reason 仅打印用法并返回 1, 不执行 pytest")
        return 0
    if "--help" in argv or "-h" in argv:
        print(USAGE)
        return 0

    reason, rest = parse_reason(argv)
    if not reason or not reason.strip():
        print(USAGE, file=sys.stderr)
        print("[STOP] test.full 拒绝执行: 缺少 --reason <说明>", file=sys.stderr)
        return 1

    print(f"[test.full] reason: {reason.strip()}")
    return subprocess.run([*PYTEST_CMD, *rest], cwd=str(REPO_ROOT)).returncode


if __name__ == "__main__":
    raise SystemExit(main())
