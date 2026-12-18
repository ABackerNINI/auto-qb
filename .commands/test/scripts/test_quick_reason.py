"""test.quick 的选择消费端(计划 26-12-17-0154 S4, D11)。

与 test.full 共用 scripts/test_selection.py 选择器: 同一份映射、同一套四条兜底、
同一条响亮声明。选择只在显式 --select 时开启(config.toml 的 test.quick run 行传入);
裸跑本脚本 / 裸 pytest / CI 都无此旗标, 恒全量, 零改动。

与 test.full 的差异(quick 的本分):
- 常态快速跑用 --no-cov(覆盖率闸只对全量收集面设, 窄跑必假红) —— 同旧 run 行;
- D3 兜底 4(7 天未采集)触发 collect 模式时, 本包装临时去掉 --no-cov、加
  --cov-context=test 升级成采集轮, 只放开 QUICK_BASE 的 slow/perf 过滤; 仍显式保留
  pyproject 的 real_machine 隔离(-m "not real_machine")与 -n 8 并行, 绝不用
  -o addopts= 空掉配置(那会把 real_machine 也放进采集面并丢掉并行)。slow/perf 进
  全量采集, real_machine 仍被 deselect; 打印指令提示随后跑
  collect_test_selection_map.py 刷新足迹(本批不自动跑采集器)。

自测: .commands/test/scripts/test_quick_reason.py 的守阵在 test_quick_reason_test.py,
随 test.pkg 跑(纯函数 + main 替身, 不真跑 pytest)。
"""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[3]  # .commands/test/scripts/ -> 仓库根
sys.path.insert(0, str(REPO_ROOT / "scripts"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_selection as sel  # noqa: E402
import test_full_reason as full  # noqa: E402  复用 parse_selection_args / compute_decision

# 旧 test.quick run 行的 pytest 配方, 单点搬到包装器(参数合并在一处, 与 pyproject addopts 无关)。
QUICK_BASE = [
    "-q", "--dist=worksteal", "-n", "8",
    "-m", "not real_machine and not slow and not perf",
]
USAGE = (
    "用法: commands run test.quick [-- --select [--force] [--changed-file <path>] <pytest args>]\n"
    "默认(无 --select)恒全量快跑; --select 才启用映射选择化。"
)


def build_command(decision: dict, rest: list[str]) -> list[str]:
    """按决策拼 pytest 命令: 选择化喂文件清单, 其余喂 tests。"""
    target = sel.target_for(decision)
    mode = decision.get("mode")
    if mode == "collect":
        # F4: widen QUICK_BASE to admit slow/perf contexts into the collection
        # round, but keep real_machine deselected (D4: real isolation unchanged).
        # NEVER wipe pyproject with `-o addopts=`: that drops the real_machine
        # filter and -n 8. Pass them explicitly so the surface is self-documenting
        # and robust; pyproject still supplies --cov=src/--cov-branch, restated
        # here to guarantee a real context-bearing DB for the collector.
        return ["uv", "run", "pytest", *target, "--cov=src", "--cov-branch",
                "--cov-context=test", "-m", "not real_machine", "-n", "8", *rest]
    cov = ["--no-cov"]  # 常态 quick / 选择化: 窄面不判覆盖率闸
    return ["uv", "run", "pytest", *target, *cov, *QUICK_BASE, *rest]


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if "--help" in argv:
        print(USAGE)
        return 0
    opts, rest = full.parse_selection_args(argv)
    selecting = opts["select"] and not opts["no_select"]
    if selecting:
        decision = full.compute_decision(opts)
        sel.print_decision(decision)
    else:
        decision = {
            "mode": "full", "reason": "selection-not-enabled", "selected": [],
            "skipped": [], "skipped_count": 0, "changed": [], "directive": "",
        }
    if decision.get("mode") == "selective" and not decision.get("selected"):
        # F5: an empty selective list must NOT be fed to pytest (which would
        # fall back to testpaths and silently run the whole tests tree). Declare
        # honestly and finish with rc=0 without launching pytest at all.
        print("[test-selection] 选择化清单为空, 无测试需跑, 跳过执行")
        return 0
    cmd = build_command(decision, rest)
    return subprocess.run(cmd, cwd=str(REPO_ROOT)).returncode


if __name__ == "__main__":
    sys.exit(main())
