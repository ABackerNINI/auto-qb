"""release 七步一族的分派脚本 —— 子命令写在第一位, 其后参数原样透传给该步的命令行。

计划单点: memory-bank/plans/26-12-06-2359-plan-dev-commands-surface-slim.html
§03 合并步骤表(release 7 步 / 1800 秒) / §04 第 4 批 / §06 D20(id = release.step)。

为什么要有这个脚本(而不是把命令写进 config.toml 的 run 串): 七步里六步各调一个独立脚本,
一步是 `uv build --wheel`, 没有任何单一脚本能吃下全部参数; 每步的命令行前缀与超时又必须
单点可查。步骤表就是这一点: prefix 逐字对应旧 release.* 的 show 展开(相对仓库根写法),
timeout 逐字对应旧任务块的 timeout。

只读入口::

    uv run python .agents/skills/release/scripts/release_step.py --list-steps

执行形态(参数整体透传)::

    uv run python .agents/skills/release/scripts/release_step.py suggest --json
    uv run python .agents/skills/release/scripts/release_step.py tag --tag v1.2.3

七步的 when / note 原文在本步骤表的 when / note 字段(与 prefix/timeout 相邻), 并逐字承接于
`.agents/skills/release/references/steps.md`, 由 release.step 的 doc 键指过去。改任一步的说明,
两处必须同步。
"""

from __future__ import annotations

import re
import shlex
import subprocess
import sys
import tomllib
from pathlib import Path

_STEP_ARGS_PATH = Path(__file__).resolve().parents[1] / "config" / "project.toml"
_STEP_ARG_VALUE = re.compile(r"^[A-Za-z0-9_./-]+$")


def _load_step_args() -> dict[str, str]:
    """[step_args] 项目仓名/tag 附注前缀唯一真值 (2d: 代码零项目词)。

    值直接拼进 STEPS 的 shell 命令前缀, 必须过合法字符集(仅 [A-Za-z0-9_./-]),
    否则含 shell 元字符的配置值会在 `shell=True` 执行时注入额外命令。插值处再经 shlex.quote。
    """
    with _STEP_ARGS_PATH.open("rb") as fh:
        section = tomllib.load(fh).get("step_args")
    if not isinstance(section, dict):
        raise RuntimeError(f"{_STEP_ARGS_PATH} 缺 [step_args]")
    args = {str(k): str(v) for k, v in section.items()}
    for key, value in args.items():
        if not _STEP_ARG_VALUE.fullmatch(value):
            raise RuntimeError(f"{_STEP_ARGS_PATH} [step_args].{key} 含非法字符: {value!r}"
                               " (仅允许 [A-Za-z0-9_./-])")
    return args


_STEP_ARGS = _load_step_args()

#: 七步步骤表。prefix = 旧 release.* 任务 run 展开后的命令前缀(<args> 之前的逐字原文);
#: timeout = 旧任务块各自的超时(秒); when / note = 旧任务块原文(承接于 references/steps.md)。
#: 改任何一步的 prefix / timeout, 等价于改旧命令契约 —— 包测试会钉住这张表。
STEPS: dict[str, dict] = {
    "suggest":
        {
            "prefix":
                "uv run python .agents/skills/release/scripts/suggest_bump.py --repo .",
            "timeout":
                120,
            "when":
                "发版轮起点：机器按 gitmoji 决策表算提案（相对最近 v<数字> tag 的 delta）",
            "note":
                "<args> 可加 --json / --emit-changelog / --from-ref / --major（major 仅人工拍板放行）；提案≠拍板：agent 可改判但必须留痕（CHANGELOG 注记 + commit body 一句原因）",
        },
    "bump":
        {
            "prefix": "uv run python .agents/skills/release/scripts/apply_bump.py --repo . --kind",
            "timeout": 300,
            "when": "拍板定档后执行（agent 追加 patch|minor|major）",
            "note": "bump-my-version 配置 commit/tag=false（守阵钉死）；只改文件，提交走 ship.commit 闸门",
        },
    "build":
        {
            "prefix": "uv build --wheel",
            "timeout": 300,
            "when": "tag 前或建 Release 页前构建发布件",
            "note": "!不要用全量 `uv build`——它是 sdist→wheel 两段式，wheel 从解压 tarball 构建（无 .git），BUILD_ID 静默缺失",
        },
    "merge":
        {
            "prefix":
                "uv run python .agents/skills/release/scripts/ff_merge.py --repo . --to-branch master --remote",
            "timeout":
                300,
            "when":
                "发版提交推上 gitee develop 之后",
            "note":
                "agent 追加远端名：先 gitee（主线）后 github（发版轮必须成功非静默，SKILL 第 5 步 两跑）；分叉即停手要人（拍板 §09-10）；发布分支与工作分支同 commit，hash 溯源不分叉",
        },
    "ci-gate":
        {
            "prefix":
                f"uv run python .agents/skills/release/scripts/ci_gate.py --gh-repo {shlex.quote(_STEP_ARGS['ci_gh_repo'])}",
            "timeout":
                1800,
            "when":
                "release.step -- merge 之后、release.step -- tag 之前（拍板 §09-12）",
            "note":
                "红 -> 停 tag 前，修复后重走（管线可重入）；无鉴权 API 60 req/h 限额；gh CLI 缺席不阻塞",
        },
    "tag":
        {
            "prefix":
                f"uv run python .agents/skills/release/scripts/tag_release.py --repo . --remotes gitee,github --tag-note-prefix {shlex.quote(_STEP_ARGS['tag_note_prefix'])}",
            "timeout":
                600,
            "when":
                "ci-gate 全绿后（agent 追加 --tag v<major>.<minor>.<patch>）",
            "note":
                "tag 名不带 hash；幂等重入（已存在则校验指向而非重建）；--tag-note-prefix 是项目事实（tag 附注前缀, 计划 26-11-17-0010 S11 批9b 外置）—— 缺了脚本回落通用附注并打 WARN",
        },
    "page":
        {
            "prefix":
                f"uv run python .agents/skills/release/scripts/release_page.py --gitee-repo {shlex.quote(_STEP_ARGS['page_gitee_repo'])} --github-repo {shlex.quote(_STEP_ARGS['page_github_repo'])}",
            "timeout":
                300,
            "when":
                "release.step -- tag 之后（agent 追加 --tag v.. 与 --notes-file <发行说明路径>）",
            "note":
                "gitee token 未配置=降级过渡（WARN 不失败，配好后补建）；github 镜像失败只报告一次",
        },
}

#: 别名给包测试/调用方取表用, 与 STEPS 同一对象(不复制, 免两张表漂移)。
STEP_TABLE = STEPS
STEP_NAMES = tuple(STEPS)
USAGE = ("用法: uv run python .agents/skills/release/scripts/release_step.py <子命令> [args...]"
         " | 只读入口: 同上 --list-steps")


def repo_root() -> Path:
    """从脚本目录向上找 .git —— 子进程 cwd 必须是仓库根(旧 config 的路径都是相对根)。"""
    here = Path(__file__).resolve()
    for p in (here, *here.parents):
        if (p / ".git").exists():
            return p
    raise RuntimeError("找不到仓库根(从脚本目录向上没有 .git)")


def list_steps() -> None:
    """只读入口: 逐行打印七步的展开命令与每步超时, 供与旧 id 的 commands show 逐字比对。"""
    print("release.step 七步展开命令(只读; 每行 = <子命令> | timeout=<秒> | <展开命令>)")
    for name, spec in STEPS.items():
        print(f"{name} | timeout={spec['timeout']} | {spec['prefix']}")


def _kill_tree(pid: int) -> None:
    """整树杀 —— 与 commands 引擎 `_shell` 的 `_kill_tree`(run.py:277)同款处置。

    ! `subprocess.run(timeout=)` 到点只杀直接子进程(uv), 孙进程(git push / gh)会成孤儿
      继续跑: 报超时后 merge/tag 的 push 仍可能完成, 造成状态分叉。这里只对本次 Popen
      拿到的明确 pid 做定点整树杀, 不碰当前进程或祖先。
    """
    try:
        subprocess.run(["taskkill", "/F", "/T", "/PID", str(pid)], capture_output=True, timeout=15)
    except (OSError, subprocess.SubprocessError):
        pass


def run_step(step: str, args: list[str]) -> int:
    """按步骤表拼命令行并跑; 每步用自己的 timeout, 子命令之后的参数原样透传。"""
    spec = STEPS[step]
    argv = shlex.split(spec["prefix"]) + list(args)
    timeout = spec["timeout"]
    print(f"[release.step {step}] + {' '.join(argv)}")
    try:
        # ! 不用 subprocess.run(timeout=): 到点只杀直接子进程, 孙进程成孤儿(见 _kill_tree)。
        #   Popen 拿 pid -> 到点整树杀 + 收尸, 再按既有口径打 FAIL 返回 1(不静默吞掉)。
        proc = subprocess.Popen(argv, cwd=repo_root())
    except OSError as exc:
        print(f"[FAIL] release.step {step} 无法启动: {exc}")
        return 1
    try:
        proc.wait(timeout=timeout)
    except subprocess.TimeoutExpired:
        _kill_tree(proc.pid)
        try:
            proc.wait(timeout=5)  # 收尸: 树杀掉了 wait 才会立刻返回
        except subprocess.TimeoutExpired:
            pass
        print(f"[FAIL] release.step {step} 超时({timeout}s)")
        return 1
    if proc.returncode != 0:
        print(f"[FAIL] release.step {step} (rc={proc.returncode})")
    return proc.returncode


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv and argv[0] in ("-h", "--help"):
        print(__doc__)
        print(USAGE)
        return 0
    if "--list-steps" in argv or (argv and argv[0] == "list"):
        list_steps()
        return 0
    if not argv:
        print("[FAIL] 缺子命令; 可用步骤: " + ", ".join(STEP_NAMES), file=sys.stderr)
        print(USAGE, file=sys.stderr)
        return 2
    step, *rest = argv
    if step not in STEPS:
        print(f"[FAIL] 未知步骤: {step}; 可用步骤: {', '.join(STEP_NAMES)}", file=sys.stderr)
        print(USAGE, file=sys.stderr)
        return 2
    return run_step(step, rest)


if __name__ == "__main__":
    raise SystemExit(main())
