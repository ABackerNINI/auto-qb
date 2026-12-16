"""test.pkg.scoped —— 提交闸门的按包收窄执行器(计划 memory-bank/plans/26-11-01-0434 方案 C)。

用法(提交闸门两条 run, 经 commands 引擎调进来):
    run.py run test.pkg.scoped -- <changed:.commands/**>                      → 归并受影响包
    run.py run test.pkg.scoped --full -- <changed:.agents/skills/commands/**> → 引擎改动, 整跑

归并规则: 改动文件按 `.commands/<包>/` 前缀归并出受影响包集合 ——
单包 → 只跑该包(`uv run pytest .commands/<包> -q --no-cov -n 8`);
≥2 包 → 只跑**受影响包并集**(排序去重后的 `.commands/<p1> .commands/<p2> ...` 拼进同一条 pytest,
2026-12-17 用户授权调整 D4: 旧规则「≥2 包保守转调 run.py run test.pkg 整跑」在套件涨到 956 例
(含 117 subtests)、空载 -n8 实测 1072s 后撞 600s 闸门; 改为并集 —— 不 skip/xfail, 受影响包内
用例全跑, 只是不再连带未改动包; 并集墙钟见 .review-cache/pkg-timing2 与提交消息实测);
--full(引擎目录 .agents/skills/commands/ 改动)→ 仍转调 `run.py run test.pkg` 整跑(引擎测试贴着
引擎放, 改引擎永远全跑, 语义不变); 0 包 → 打一行可区分提示后 rc 0(闸门 `<changed:>` 无匹配本应
整条跳过, 这里只兜底 —— issue 26-11-17-2339: 输出必须与「实跑通过」可区分)。

TMPDIR(2026-11-02, 计划 26-11-02-0657): 不再内置 R:/ 前缀(自 2026-11-01 引入起在本机从未生效,
必走 WARN 分支); 由子进程 pytest 的 tests/unit/_tmp_bootstrap.py 自举探测(R→H→系统temp)——
本 wrapper **原样透传环境**, 不设 TMPDIR; 若环境里有外部 TMPDIR, 子进程会 rc=4 拒收(刻意堵死)。
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[3]  # .commands/test/scripts/ → 仓库根
RUN_PY = REPO_ROOT / ".agents" / "skills" / "commands" / "scripts" / "run.py"


def plan(argv: list[str]) -> tuple[bool, list[str]]:
    """argv → (是否整跑, 受影响包名列表[排序去重])。纯函数, 便于单测。"""
    full = "--full" in argv
    pkgs: set[str] = set()
    for a in argv:
        if a in ("--full", "--"):
            continue
        parts = a.replace("\\", "/").split("/")
        if len(parts) >= 2 and parts[0] == ".commands" and parts[1]:
            pkgs.add(parts[1])
    return full, sorted(pkgs)


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    full, pkgs = plan(argv)
    if full:  # 引擎改动: 永远转调 test.pkg 整跑(语义不变)
        if not RUN_PY.is_file():
            print(f"[STOP] 找不到引擎 run.py: {RUN_PY}", file=sys.stderr)
            return 2
        return subprocess.run([sys.executable, str(RUN_PY), "run", "test.pkg"]).returncode
    if not pkgs:
        print("[pkg.scoped] 0 包, 跳过实跑(兜底 rc 0; 闸门 <changed:> 无匹配本应整条跳过)")
        return 0
    targets = [f".commands/{p}" for p in pkgs]  # pkgs 已在 plan() 排序去重
    if len(pkgs) == 1:
        print(f"[pkg.scoped] 受影响包: {pkgs[0]} → 只跑 {targets[0]}")
    else:
        print(f"[pkg.scoped] 受影响包 {len(pkgs)} 个({', '.join(pkgs)}) "
              f"→ 并集跑: {' '.join(targets)}")
    proc = subprocess.run(
        ["uv", "run", "pytest", *targets, "-q", "--no-cov", "-n", "8"],
        cwd=str(REPO_ROOT),
    )
    return proc.returncode


if __name__ == "__main__":
    raise SystemExit(main())
