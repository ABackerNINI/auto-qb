"""test_workscenarios_entry 测试计划: 场景套件入口与落位守卫 (计划 26-12-07-1946)。

守什么: 场景套件已搬进 memory-bank skill 内自包含, 但「本仓有没有给它登记入口」仍是**项目事实** ——
skill 那边的测试不可能断言宿主项目的 `.commands/test/config.toml`(那正是它刻意解耦掉的东西)。
所以由本文件守两件事: 入口仍注册且指向 skill 内的 `tests/`; 该目录仍在 `pyproject` 的
`testpaths` 之外(否则 `test.quick` / `test.full` / CI 会把它收进默认收集面)。

解耦不变量用 AST 查判据, 不用字符串黑名单(黑名单换个变量名就绕过, 评审 F5/F8/F12/F18):
夹具的拷贝源只允许 `FIXTURES` / `SKILL_ROOT` / 引擎, 任何 `/` 路径表达式从 skill 根向上累计不得超过
1 层(`parents[N]` / `.parent` / `".."` 三种写法一起计入), 且不得自绑 `ROOT` / `REPO` / `HOST` 类仓库根名。

判据的**边界是明说的**: 它守的是「现实回归」—— 有人把宿主路径重新引进夹具; 它不试图证明任意构造
都逃不出去(比如先把路径存进变量再拼接)。那类对抗性构造由 code review 判断兜底, 不在这里堆正则。

## 测试计划

- test_entry_registered_and_points_at_skill_tests: `.commands/test/config.toml` 有 `test.workscenarios`,
  run 指向 `.agents/skills/memory-bank/tests`, 且仍带 `--no-cov` / `-n 0` / `-o addopts=`(窄跑口径), timeout 300
- test_old_root_dir_is_gone: 旧的 `tests_workscenarios/` 目录不得留在盘上(退役 ≠ 没被引用)
- test_skill_tests_bundle_is_complete: 目录内 conftest/test/fixtures 齐; 夹具配置可解析且 tasks_dirs 为空;
  conftest 不出现 `SOURCE_ROOT`; copy2/copytree 源根只允许白名单; 两份文件只允许 `parents[1]` 且不自绑仓库根名
- test_fixture_files_carry_no_host_paths: 每条 task 的 run 用 `<skill-dir:memory-bank>` 占位符,
  两份夹具文本不含本仓绝对路径
- test_skill_tests_dir_outside_default_testpaths: `pyproject` 的 `testpaths` 只有 `tests`, 该目录不在其下
"""

from __future__ import annotations

import ast
import re
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SKILL_TESTS = ROOT / ".agents" / "skills" / "memory-bank" / "tests"
TEST_PACKAGE_CONFIG = ROOT / ".commands" / "test" / "config.toml"

# 夹具允许的拷贝源根: 自带 fixtures / 本 skill / 工位内的引擎拷贝。
# 出现任何别的根(尤其是宿主仓库根)即视为解耦回退。
ALLOWED_COPY_ROOTS = {"FIXTURES", "SKILL_ROOT", "engine"}
# 夹具的路径表达式只允许从 skill 根向上走 1 层(tests/ -> skill 根); 走 2 层就是宿主仓库根。
# 判据按**累计层数**算, 不按单一写法: `parents[1].parents[1]`、`.parent.parent`、`/ ".." / ".."`
# 三种等价写法都计入, 避免「换个写法就绕过」(评审 F12/F18/F19)。
MAX_UPWARD_STEPS = 1
# 仓库根名的词元黑名单: 夹具里自绑 HOST_ROOT / REPO_ROOT / ROOT 之类的名字 = 把宿主仓库根引进作用域。
# 按词元匹配而不是精确名字 —— 精确匹配挡不住 HOST_ROOT 这种同义变体(评审 F23)。
HOST_ROOT_TOKENS = {"ROOT", "HOST", "SOURCE"}
# 唯一允许的「根名」= skill 根本身; 它指向 skill, 不指向宿主仓库。
ALLOWED_ROOT_NAMES = {"SKILL_ROOT"}


def _task() -> dict:
    with TEST_PACKAGE_CONFIG.open("rb") as fh:
        data = tomllib.load(fh)
    return data["tasks"]["test.workscenarios"]


def _root_name(node: ast.AST) -> str | None:
    """取表达式的根名字: `FIXTURES / "x"` -> FIXTURES, `engine.parent` -> engine。"""
    while True:
        if isinstance(node, ast.Name):
            return node.id
        if isinstance(node, ast.BinOp):
            node = node.left
        elif isinstance(node, ast.Attribute):
            node = node.value
        elif isinstance(node, ast.Call):
            node = node.func
        else:
            return None


def _copy_source_roots(source: str) -> set[str]:
    roots: set[str] = set()
    for node in ast.walk(ast.parse(source)):
        if (
            isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and
            node.func.attr in {"copy2", "copytree"} and node.args
        ):
            root = _root_name(node.args[0])
            if root is not None:
                roots.add(root)
    return roots


def _assigned_names(source: str) -> list[str]:
    """模块级与函数级的赋值目标名(含 `a = b = ...` 与解包)。"""
    names: list[str] = []
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Assign):
            targets = node.targets
        elif isinstance(node, ast.AnnAssign):
            targets = [node.target]
        else:
            continue
        for target in targets:
            for leaf in ast.walk(target):
                if isinstance(leaf, ast.Name):
                    names.append(leaf.id)
    return names


def _upward_steps(expr: ast.AST) -> int:
    """一个路径表达式从 skill 根向上走了几层: parents[N] 记 N, .parent 与 ".." 各记 1。"""
    steps = 0
    for node in ast.walk(expr):
        if isinstance(node, ast.Subscript) and isinstance(node.value, ast.Attribute) and node.value.attr == "parents":
            index = node.slice
            if isinstance(index, ast.Constant) and isinstance(index.value, int):
                steps += index.value
        elif isinstance(node, ast.Attribute) and node.attr == "parent":
            steps += 1
        elif isinstance(node, ast.Constant) and node.value == "..":
            steps += 1
    return steps


def _path_upward_steps(source: str) -> list[int]:
    """每个「用 `/` 拼出来的路径」的向上层数; 嵌套的 BinOp 只取最外层, 免得重复计数。"""
    tree = ast.parse(source)
    parents: dict[ast.AST, ast.AST] = {}
    for node in ast.walk(tree):
        for child in ast.iter_child_nodes(node):
            parents[child] = node
    steps: list[int] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Div):
            outer = parents.get(node)
            if isinstance(outer, ast.BinOp) and isinstance(outer.op, ast.Div) and node is outer.left:
                continue
            steps.append(_upward_steps(node))
    return steps


def test_entry_registered_and_points_at_skill_tests() -> None:
    task = _task()
    run = " ".join(task["run"])
    assert ".agents/skills/memory-bank/tests" in run, (f"test.workscenarios 的 run 应指向 skill 内的自包含测试目录, 实际: {run}")
    assert "tests_workscenarios" not in run, "旧根目录已退役, run 不得再指向它"
    # 窄跑口径: 去掉这三项会继承 pyproject 的 -n 8 与覆盖率 addopts, 而本入口不进默认套件,
    # 该回归只能等人工跑才暴露。
    for flag in ("--no-cov", "-n 0", "-o addopts="):
        assert flag in run, f"run 丢了窄跑参数 {flag!r}, 实际: {run}"
    assert task.get("timeout") == 300, f"timeout 应为 300, 实际 {task.get('timeout')!r}"


def test_old_root_dir_is_gone() -> None:
    assert not (ROOT / "tests_workscenarios").exists(), ("旧根目录 tests_workscenarios/ 仍在盘上 —— 它不进任何收集面, 留着就是无声的僵尸套件")


def test_skill_tests_bundle_is_complete() -> None:
    for name in ("conftest.py", "test_workscenarios.py", "fixtures/kb-package.toml", "fixtures/project.toml"):
        assert (SKILL_TESTS / name).is_file(), f"自包含套件缺 {name} —— skill 搬走后这套测试就跑不起来"

    with (SKILL_TESTS / "fixtures" / "project.toml").open("rb") as fh:
        project = tomllib.load(fh)
    assert project["siblings"]["tasks_dirs"] == [], "夹具必须单 clone(空列表), 否则会扫到宿主项目的真实目录"

    with (SKILL_TESTS / "fixtures" / "kb-package.toml").open("rb") as fh:
        package = tomllib.load(fh)
    assert set(package["tasks"]) == {"kb.new", "kb.step", "kb.state", "kb.wrap", "kb.active",
                                     "kb.gate"}, ("夹具包应恰好覆盖场景用到的六条 task")

    conftest_source = (SKILL_TESTS / "conftest.py").read_text(encoding="utf-8")
    assert "SOURCE_ROOT" not in conftest_source, "解耦后的夹具不得再出现宿主仓库根符号 SOURCE_ROOT"
    roots = _copy_source_roots(conftest_source)
    assert roots, "没解析到任何 copy 源 —— AST 判据失效, 检查 conftest 是否改了拷贝写法"
    assert roots <= ALLOWED_COPY_ROOTS, (
        f"夹具的拷贝源出现了允许面之外的根 {sorted(roots - ALLOWED_COPY_ROOTS)} —— "
        f"只允许 {sorted(ALLOWED_COPY_ROOTS)}, 否则解耦会静默回退"
    )

    # 宿主锚点: 任何路径表达式向上累计不得超过 1 层; 自绑 ROOT 之类的名字等于把仓库根引进作用域。
    for name in ("conftest.py", "test_workscenarios.py"):
        source = (SKILL_TESTS / name).read_text(encoding="utf-8")
        steps = _path_upward_steps(source)
        assert steps, f"{name} 没解析到任何 `/` 路径表达式 —— AST 判据失效, 检查写法是否变了"
        too_deep = [n for n in steps if n > MAX_UPWARD_STEPS]
        assert not too_deep, (f"{name} 有路径表达式向上走了 {too_deep} 层(上限 {MAX_UPWARD_STEPS}) —— "
                              f"走 2 层就是宿主仓库根, 解耦会静默回退")
        bound = [
            name_ for name_ in _assigned_names(source)
            if set(name_.upper().split("_")) & HOST_ROOT_TOKENS and name_ not in ALLOWED_ROOT_NAMES
        ]
        assert not bound, f"{name} 自绑了仓库根名 {bound} —— 解耦会被绕过"


def test_fixture_files_carry_no_host_paths() -> None:
    with (SKILL_TESTS / "fixtures" / "kb-package.toml").open("rb") as fh:
        package = tomllib.load(fh)
    for task_id, task in package["tasks"].items():
        run = " ".join(task["run"])
        assert "<skill-dir:memory-bank>" in run, f"{task_id} 必须走占位符, 写死路径搬走后即失效: {run}"
        assert str(ROOT) not in run, f"{task_id} 的 run 不得含本仓绝对路径: {run}"

    host = {str(ROOT), str(ROOT).replace("\\", "/")}
    for name in ("fixtures/kb-package.toml", "fixtures/project.toml"):
        text = (SKILL_TESTS / name).read_text(encoding="utf-8")
        leaked = [h for h in host if h in text]
        assert not leaked, f"{name} 里出现了宿主仓库绝对路径 {leaked}, 搬走后即失效"


def test_skill_tests_dir_outside_default_testpaths() -> None:
    with (ROOT / "pyproject.toml").open("rb") as fh:
        testpaths = tomllib.load(fh)["tool"]["pytest"]["ini_options"]["testpaths"]
    assert testpaths == ["tests"], f"默认收集面应为 ['tests'], 实际 {testpaths!r}"
    collected = ROOT / "tests"
    assert not SKILL_TESTS.is_relative_to(collected), "场景套件必须落在默认 testpaths 之外"
