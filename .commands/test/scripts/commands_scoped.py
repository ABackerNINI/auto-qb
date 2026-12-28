"""test.commands —— 提交闸门的按改动类型分发执行器(计划 26-12-22-0428 D5/D11/D12/D13, 1d 扩面)。

用法(单条 run, 经 commands 引擎调进来):
    run.py run test.commands -- <changed:.commands/**|.agents/skills/*/*>
    run.py run test.commands -- --all     # CI 全跑面: 各 skill tests/ + 三个自持包

分发规则(plan, 纯函数):
- `.agents/skills/<skill>/...` → skills 集合(排序去重) → 跑该 skill 的 tests/;
  skill 根级文件(`.agents/skills/<file>`)、隐藏目录(`.agents/skills/.config/...`)
  与 `.agents/ui-skills/**` 不命中。`.agents/skills/commands/**` 另置 engine 标志(兼容旧口径)。
  没有 tests/ 目录 → 合法跳过并提示; 有目录但收集为空 → pytest rc=5 原样透传判 FAIL。
- `.commands/<包>/...` → 受影响包集合(排序去重) → 同一条 pytest 跑并集;
- `.commands/` 根级文件(conftest.py / test_conftest_guard.py 等无子目录者)→ root_files 标志
  → 跑全部包 + 全部 skill tests/(等价整跑配方, 消除旧 plan() 把根级文件误读成伪包名的盲点);
- 三者同时命中 → 根级全局已覆盖全部包与 skill, skill tests 与包各起一条 pytest
  (不合并进同一进程: 两棵树的 conftest.py 同名, prepend 导入模式下会互相遮蔽);
- 0 项 → 打一行可区分提示后 rc 0(闸门 `<changed:>` 无匹配本应整条跳过, 这里只兜底 ——
  issue 26-11-17-2339: 输出必须与「实跑通过」可区分)。

skill 测试口径与 `test.workscenarios` 同形(`-q -o addopts= -n 0 --no-cov`), 分发器排除 ws
场景套件(`--ignore=...test_workscenarios.py`, 既有真冒烟清单不增); 包测试维持 `-q --no-cov -n 8`。
fail-closed: pytest 子进程返回码**原样透传**(收集空 rc=5 必须让闸门 FAIL, issue 26-11-01-0921),
不加任何「成功兜底」。临时目录(计划 26-12-29-0020 D11): 本 wrapper 的 pytest 不加载
`tests/conftest.py`, 故经 `scripts/_test_lanes.py` 的 `pytest.main` lane 拿锁/整删/设
TMPDIR/TEMP/TMP(继承含 auto-qb-tests 标记的 lane 时幂等复用, 不加锁); 不回退旧 R:/ 前缀。
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path
from typing import NamedTuple

REPO_ROOT = Path(__file__).resolve().parents[3]  # .commands/test/scripts/ → 仓库根
sys.path.insert(0, str(REPO_ROOT / "scripts"))
import _test_lanes as lanes  # noqa: E402

LANE = "pytest.main"
SKILLS_DIR = ".agents/skills"
ENGINE_DIR = ".agents/skills/commands"
# 三个自持包: CI 全跑面接住离开 tests/ 收集面的包内用例
SELF_CONTAINED_PKGS: tuple[str, ...] = (
    ".commands/host",
    ".commands/my-commit-flow",
    ".commands/skills",
)
# 既有真冒烟: ws 场景套件(真 git + 真子进程), 分发器与 CI 全跑面都不收
WS_SUITE = ".agents/skills/memory-bank/tests/test_workscenarios.py"
WS_IGNORE = "--ignore=" + WS_SUITE
ALL_TARGETS: tuple[str, ...] = (".commands",)  # 根级全局: 全部包(含三个自持包)
PYTEST_BASE = ("uv", "run", "pytest")
PKG_PYTEST_TAIL = ("-q", "--no-cov", "-n", "8")
# 与 test.workscenarios 同口径; -o addopts= 空掉 pyproject 默认 -n 8/覆盖率旗标
SKILL_PYTEST_TAIL = ("-q", "-o", "addopts=", "-n", "0", "--no-cov", WS_IGNORE)
FULL_FLAG = "--all"


class Plan(NamedTuple):
    """plan() 的分发结果: 引擎标志 + 受影响 skill(排序去重) + 包 + 根级全局文件。"""

    engine: bool
    skills: tuple[str, ...]
    pkgs: tuple[str, ...]
    root_files: tuple[str, ...]


def skill_tests_dir(skill: str) -> str:
    return f"{SKILLS_DIR}/{skill}/tests"


def all_skill_targets() -> tuple[str, ...]:
    """现存所有 `<skill>/tests` 目标(排序), 供根级全局与 CI 全跑面使用。"""
    root = REPO_ROOT / SKILLS_DIR
    if not root.is_dir():
        return ()
    return tuple(
        skill_tests_dir(p.name)
        for p in sorted(root.iterdir())
        if p.is_dir() and not p.name.startswith(".") and (p / "tests").is_dir()
    )


def plan(argv: list[str]) -> Plan:
    """argv → Plan(纯函数, 便于单测)。裸旗标(`--` 等)一律过滤, 反斜杠归一为正斜杠。"""
    engine = False
    skills: set[str] = set()
    pkgs: set[str] = set()
    roots: set[str] = set()
    for arg in argv:
        if arg.startswith("-"):  # `--` 分隔符 / 旗标
            continue
        parts = [p for p in arg.replace("\\", "/").split("/") if p]
        if not parts:
            continue
        if parts[:2] == [".agents", "skills"] and len(parts) >= 3 and not parts[2].startswith("."):
            if len(parts) >= 4:  # skill 根级文件不算命中
                skills.add(parts[2])
                if parts[2] == "commands":
                    engine = True
            continue
        if parts[0] != ".commands" or len(parts) < 2:
            continue
        if len(parts) == 2:
            # .commands/<file> 无子目录 → 根级全局文件, 不产生伪包名
            roots.add(parts[1])
        else:
            pkgs.add(parts[1])  # .commands/<包>/... → 受影响包
    return Plan(engine, tuple(sorted(skills)), tuple(sorted(pkgs)), tuple(sorted(roots)))


def resolve_skill_targets(skills: tuple[str, ...]) -> tuple[list[str], list[str]]:
    """skill 名 → (存在的 tests/ 目标, 无 tests/ 而合法跳过的 skill)。"""
    targets: list[str] = []
    skipped: list[str] = []
    for skill in skills:
        if (REPO_ROOT / skill_tests_dir(skill)).is_dir():
            targets.append(skill_tests_dir(skill))
        else:
            skipped.append(skill)
    return targets, skipped


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if FULL_FLAG in argv:
        print("[commands] 全跑面 (排除 ws 场景套件)")
        return _run_split(list(all_skill_targets()), list(SELF_CONTAINED_PKGS))

    p = plan(argv)
    if p.engine or p.skills or p.pkgs or p.root_files:
        skill_targets, skipped = resolve_skill_targets(p.skills)
        for skill in skipped:
            print(f"[commands] skill {skill} 无 tests/ 目录, 合法跳过")
        # 根级全局已覆盖全部包与 skill; 与包/skill 同时命中时合并为两套目标
        if p.root_files:
            skill_targets = list(all_skill_targets())
            pkg_targets = list(ALL_TARGETS)
        else:
            pkg_targets = [f".commands/{pkg}" for pkg in p.pkgs]
        if not skill_targets and not pkg_targets:
            print("[commands] 命中的 skill 均无 tests/ 目录, 合法跳过(兜底 rc 0)")
            return 0
        label = []
        if p.engine:
            label.append("引擎")
        if p.skills:
            label.append(f"skill({','.join(p.skills)})")
        if p.pkgs:
            label.append(f"包({','.join(p.pkgs)})")
        if p.root_files:
            label.append(f"根级全局({','.join(p.root_files)})→全部包与 skill")
        print(f"[commands] 分发 {' + '.join(label)}")
        return _run_split(skill_targets, pkg_targets)
    print("[commands] 0 改动(无引擎/skill/包/根级全局文件), 跳过实跑(兜底 rc 0; 闸门展开无匹配本应整条跳过)")
    return 0


def _pytest_env() -> tuple[dict[str, str], Path | None]:
    """本轮 pytest 子进程 env + 本调用是否持有 lane 锁(需 finally 释放)。

    继承含自举标记的 TMPDIR(xdist worker / 嵌套 pytest)幂等复用, 不重新接管也不加锁;
    否则 acquire(`pytest.main`): 拿内核锁、整删重建本 lane、写 started.txt、设
    TMPDIR/TEMP/TMP/COVERAGE_FILE。
    """
    inherited = os.environ.get("TMPDIR")
    if inherited and lanes.inherited_lane_dir_ok(inherited, LANE):
        return lanes.env_for(inherited), None
    lane_dir = lanes.acquire(LANE)
    return lanes.env_for(lane_dir), lane_dir


def _run_split(skill_targets: list[str], pkg_targets: list[str]) -> int:
    """skill 与 .commands 包分两条 pytest 跑, 各自用对应口径。

    合并成一条会让两棵树的 `conftest.py` 在 pytest 默认 prepend 导入模式下同名冲突
    (`.commands/conftest.py` 遮蔽 skill tests/conftest.py ⇒ ImportError); 分开亦保证
    skill 用 `-o addopts= -n 0 --no-cov`、包用 `-q --no-cov -n 8` 互不污染。
    两条 pytest 共用同一把 `pytest.main` lane env(锁只拿一次, 不在两条之间整删)。
    fail-closed: 任一子进程非 0 即整条闸门失败, rc 透传第一个非 0 值。
    """
    env, owned = _pytest_env()
    first_bad = 0
    try:
        for targets, tail, label in (
            (skill_targets, SKILL_PYTEST_TAIL, "skill tests"),
            (pkg_targets, PKG_PYTEST_TAIL, "包测试"),
        ):
            if not targets:
                continue
            print(f"[commands] {label} → 跑: {' '.join(targets)}")
            proc = subprocess.run(
                [*PYTEST_BASE, *targets, *tail],
                cwd=str(REPO_ROOT),
                env=env,
            )
            if proc.returncode != 0 and first_bad == 0:
                first_bad = proc.returncode
    finally:
        if owned is not None:
            lanes.release()
    return first_bad


if __name__ == "__main__":
    raise SystemExit(main())
