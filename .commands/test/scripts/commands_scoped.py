"""test.commands —— 提交闸门的按改动类型分发执行器(计划 26-12-22-0428 D5/D11/D12/D13)。

用法(单条 run, 经 commands 引擎调进来):
    run.py run test.commands -- <changed:.commands/**|.agents/skills/commands/**>
    单占位符 OR 一次喂入包与引擎两棵子树, plan() 按路径前缀分流, main() 合并执行。

分发规则(plan, 纯函数):
- 引擎路径 `.agents/skills/commands/**` → engine 标志 → 跑引擎测试;
- `.commands/<包>/...` → 受影响包集合(排序去重) → 同一条 pytest 跑并集;
- `.commands/` 根级文件(conftest.py / test_conftest_guard.py 等无子目录者)→ root_files 标志
  → 跑全部包(等价旧 test.pkg 整跑配方 `.commands .agents/skills/commands`, 消除旧 plan()
  把根级文件误读成伪包名的盲点);
- 三者同时命中 → 根级全局已覆盖全部包与引擎, 直接跑全套(合并, 不重复起进程);
- 0 项 → 打一行可区分提示后 rc 0(闸门 `<changed:>` 无匹配本应整条跳过, 这里只兜底 ——
  issue 26-11-17-2339: 输出必须与「实跑通过」可区分)。

fail-closed: pytest 子进程返回码**原样透传**(收集空 rc=5 必须让闸门 FAIL, issue 26-11-01-0921),
不加任何「成功兜底」。TMPDIR(2026-11-02, 计划 26-11-02-0657): 本 wrapper 不预设、原样透传环境 ——
由子进程 pytest 的 tests/unit/_tmp_bootstrap.py 自举探测(R→H→系统temp); 不回退旧 R:/ 前缀。
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path
from typing import NamedTuple

REPO_ROOT = Path(__file__).resolve().parents[3]  # .commands/test/scripts/ → 仓库根
ENGINE_DIR = ".agents/skills/commands"
# 根级全局文件改动 → 跑全部包, 配方与旧 test.pkg 整跑一致(配方单点在这里, 不转调已删除的 test.pkg)
ALL_TARGETS: tuple[str, ...] = (".commands", ENGINE_DIR)
PYTEST_BASE = ("uv", "run", "pytest")
PYTEST_TAIL = ("-q", "--no-cov", "-n", "8")


class Plan(NamedTuple):
    """plan() 的分发结果: 引擎标志 + 受影响包(排序去重) + 根级全局文件(排序去重)。"""

    engine: bool
    pkgs: tuple[str, ...]
    root_files: tuple[str, ...]


def plan(argv: list[str]) -> Plan:
    """argv → Plan(纯函数, 便于单测)。裸旗标(`--` 等)一律过滤, 反斜杠归一为正斜杠。"""
    engine = False
    pkgs: set[str] = set()
    roots: set[str] = set()
    for arg in argv:
        if arg.startswith("-"):  # `--` 分隔符 / 旗标
            continue
        parts = [p for p in arg.replace("\\", "/").split("/") if p]
        if not parts:
            continue
        if parts[:3] == [".agents", "skills", "commands"]:
            engine = True
            continue
        if parts[0] != ".commands" or len(parts) < 2:
            continue
        if len(parts) == 2:
            # .commands/<file> 无子目录 → 根级全局文件, 不产生伪包名
            roots.add(parts[1])
        else:
            pkgs.add(parts[1])  # .commands/<包>/... → 受影响包
    return Plan(engine, tuple(sorted(pkgs)), tuple(sorted(roots)))


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    p = plan(argv)
    if p.engine or p.pkgs or p.root_files:
        # 根级全局已覆盖全部包与引擎; 与包/engine 同时命中时合并为这一套, 不重复起进程
        targets = list(ALL_TARGETS) if p.root_files else (
            ([ENGINE_DIR] if p.engine else []) + [f".commands/{pkg}" for pkg in p.pkgs]
        )
        label = []
        if p.engine:
            label.append("引擎")
        if p.pkgs:
            label.append(f"包({','.join(p.pkgs)})")
        if p.root_files:
            label.append(f"根级全局({','.join(p.root_files)})→全部包")
        print(f"[commands] 分发 {' + '.join(label)} → 跑: {' '.join(targets)}")
        proc = subprocess.run(
            [*PYTEST_BASE, *targets, *PYTEST_TAIL],
            cwd=str(REPO_ROOT),
        )
        return proc.returncode  # fail-closed: rc 原样透传, 无成功兜底
    print("[commands] 0 改动(无引擎/包/根级全局文件), 跳过实跑(兜底 rc 0; 闸门展开无匹配本应整条跳过)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
