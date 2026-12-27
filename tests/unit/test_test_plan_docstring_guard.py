"""tests 全量 + 包内自测 + skill 自测守阵:「## 测试计划」docstring 清单与实际 def test_* 逐文件机械对账(issue 26-10-21-0502)

模块 docstring 的「## 测试计划」段与文件内实际 `def test_*` 是同一事实的两份表示, AGENTS.md 硬规则
「新增测试必须同步清单」此前只靠人肉 —— 2026-10-05 清理过一轮(11 文件 21 幽灵), 2026-10-22 认领
复验仍积到 51 文件漂移 / 295 条未列 / 4 文件无清单段 / 6 幽灵(取证基线 cecbe4a9 记 56/约290/7)。
本守阵固化比对: 新增/改名/删除用例不同步清单, 全量测试当场红。

判据(与 2026-10-21 取证脚本同口径):
- 段定位: 模块 docstring 里首个含「测试计划」的 `##` 标题行, 段止于下一个 `##` 标题或 docstring 末尾;
- 列表行: 段内以 `-`/`*`/`+`/`N.` 开头的行才算条目, 散文行提及用例名不算登记(散文引用豁免);
- 缺列: 每个 `def test_*`(含类内方法)的用例名必须出现在至少一个列表行;
- 幽灵: 列表行行首(跳过 `**`/反引号/`[x] ` 装饰)锚定的用例名必须是本文件真实存在的 def;
  行中提及(交叉引用如「归 test_xxx」)不作幽灵判;
- 扫描面: tests/unit/test_*.py、包内自测 .commands/<pack>/scripts/test_*.py 与 skill 自测
  .agents/skills/<skill>/tests/test_*.py。后两面对模块 docstring 已有「## 测试计划」段的文件对账,
  没有该段的不要求有(require_plan=False, 不报缺段) —— 2026-12-19 两份 git.backup 自测从
  tests/unit 迁入包内, 26 条清单随之脱管; 2026-12-28 skill 轨道归位后自测迁入 .agents/skills,
  同理把 skill 面纳入扫描(没有清单段的不要求补段, 已有清单段的缺列/幽灵当场红);
- 豁免名单: EXEMPT_FILES(整文件)/EXEMPT_NAMES(单用例), 每条必须写理由。tests/unit 存量已清零, 保持空表;
  包内自测与 skill 自测在纳入扫描面之前就有的漂移登记在同一张表(键分别为相对 .commands / 相对
  .agents/skills 的 posix 路径), 回填清单后删条目。

检出能力由合成源单测钉住(红验内建): 缺列/幽灵/段边界/装饰/豁免/包内扫描面/skill 扫描面各有断言, 扫描逻辑退化即红。
本文件自身的「## 测试计划」列出下面全部用例 —— 守阵扫描自己也受自己管辖。

## 测试计划(每个测试函数一条)

- test_scan_flags_missing_entry: 新增 def 未登记清单 -> 缺列 finding(合成源红验)
- test_scan_flags_ghost_entry: 行首锚定的条目名没有对应 def -> 幽灵 finding(合成源红验)
- test_scan_accepts_complete_plan_and_prose_mentions: 完整清单零 finding; 散文行提及不算登记也不判幽灵; 列表行行中提及算登记不算幽灵
- test_scan_section_boundary_and_decorations: 段止于下一个「##」标题(段外条目不认); `**`/反引号/[x] 装饰与 N. 序号条目照常锚定
- test_scan_exemptions: EXEMPT_FILES 整文件跳过 + EXEMPT_NAMES 单用例免列 + 包内豁免键带包路径, 不串 tests/unit 同名文件
- test_pkg_scan_only_reconciles_files_with_plan_section: 包内口径: 没有「## 测试计划」段的文件不要求有(不报), 已有该段的缺列/幽灵照常抓; tests/unit 口径不变(合成源红验)
- test_scan_repo_covers_package_tests: scan_repo 把 .commands/<pack>/scripts/test_*.py 纳入扫描面: 漂移文件带包路径被点名, 无段/对齐/非 test_ 文件不报(合成源红验)
- test_scan_repo_covers_skill_tests: scan_repo 把 .agents/skills/<skill>/tests/test_*.py 纳入扫描面: 漂移文件带相对 .agents/skills 的 posix 路径被点名, 无段/对齐/非 test_ 文件不报(合成源红验)
- test_repo_plan_matches_defs: tests/unit/test_*.py + 包内自测 .commands/<pack>/scripts/test_*.py + skill 自测 .agents/skills/<skill>/tests/test_*.py 扫描零漂移(tests/unit 存量 2026-10-22 已回填; 包内与 skill 自测存量漂移登记在 EXEMPT_FILES; 新漂移当场红)
"""

import ast
import re
from pathlib import Path

TESTS_DIR = Path(__file__).resolve().parent
# 包内自测面: .commands/<pack>/scripts/test_*.py (与 tests/unit 分列的第二个测试根)。
COMMANDS_DIR = TESTS_DIR.parent.parent / ".commands"
PKG_TEST_GLOB = "*/scripts/test_*.py"
# skill 自测面: .agents/skills/<skill>/tests/test_*.py (skill 轨道归位后的第三个测试根)。
SKILLS_DIR = TESTS_DIR.parent.parent / ".agents" / "skills"
SKILL_TEST_GLOB = "*/tests/test_*.py"

# 豁免名单: 文件 -> 理由(一句话)。整文件跳过清单比对, 例如用例名运行期动态生成的文件。
# 键: tests/unit 文件用文件名(相对 tests/); 包内自测用相对 .commands 的 posix 路径(如 git/scripts/test_git_pkg.py);
# skill 自测用相对 .agents/skills 的 posix 路径(如 commands/tests/test_engine.py), 分列才不会互相串豁免。
# tests/unit 存量已清零, 这一部分保持空表。下面的包内自测条目是 2026-12-19 把包内自测纳入扫描面那天
# 就已存在的漂移(此前包内自测不在扫描面内): 回填不在那次改动范围内, 显式登记; 回填清单后删除对应条目。
EXEMPT_FILES: dict[str, str] = {
    # 清单按测试类列 (每个 TestCase 一条), 不是逐用例口径
    "dev/scripts/test_dev_pkg.py": "包内存量: 清单按测试类列, 非逐用例口径",
    "env/scripts/test_env_pkg.py": "包内存量: 清单按测试类列, 非逐用例口径",
    "git/scripts/test_git_pkg.py": "包内存量: 清单按测试类列, 非逐用例口径",
    "mutants/scripts/test_mutants.py": "包内存量: 清单按测试类列, 非逐用例口径",
    "my-commit-flow/scripts/test_pipeline.py": "包内存量: 清单按测试类列, 非逐用例口径",
    "my-commit-flow/scripts/test_snapshot.py": "包内存量: 清单按测试类列, 非逐用例口径",
    "real/scripts/test_real_pkg.py": "包内存量: 清单按测试类列, 非逐用例口径",
    # 逐用例清单, 但纳入扫描面之前就有缺列 / 幽灵
    "env/scripts/test_heal_venv.py": "包内存量: 纳入扫描面前已有 3 条用例未列",
    "host/scripts/test_host_install.py": "包内存量: 纳入扫描面前已有 15 条用例未列、2 条幽灵",
    "host/scripts/test_host_queue.py": "包内存量: 纳入扫描面前已有 1 条用例未列",
    "my-commit-flow/scripts/test_commit.py": "包内存量: 纳入扫描面前已有 33 条用例未列、4 条幽灵(前缀通配写法)",
    "test/scripts/test_full_wrapper.py": "包内存量: 纳入扫描面前已有 15 条用例未列",
    # skill 自测: 清单按测试类列 (每个 TestCase 一条), 不是逐用例口径
    "code-review/tests/test_review_pkg.py": "skill 存量: 清单按测试类列, 非逐用例口径",
    "release/tests/test_release_pkg.py": "skill 存量: 清单按测试类列, 非逐用例口径",
}

# 豁免名单: (文件名, 用例名) -> 理由(一句话)。该用例不要求列入清单, 且允许条目指向它而文件内无 def。
EXEMPT_NAMES: dict[tuple[str, str], str] = {}

_LIST_LINE = re.compile(r"^(?:[-*+]|\d+[.)])\s+")
_TEST_NAME = re.compile(r"\btest_[a-z0-9_]+\b")
_ANCHOR = re.compile(r"^(?:\*\*|`|\[[ x]\]\s*)*(test_[a-z0-9_]+)")
_HEADING_MARK = "测试计划"


def _plan_section(doc: str) -> list[str]:
    """取模块 docstring 里「## 测试计划」段的行(到下一个 `##` 标题或 docstring 末尾), 无该段返回空表。"""
    lines = doc.splitlines()
    start = None
    for i, line in enumerate(lines):
        stripped = line.strip()
        if stripped.startswith("##") and _HEADING_MARK in stripped:
            start = i
            break
    if start is None:
        return []
    body = lines[start + 1:]
    for j, line in enumerate(body):
        stripped = line.strip()
        # 边界只认同级标题「## 」(带空格): 「### 」小节是段内结构, 不得截断 —— 截断了会把
        # 小节后的条目整段算成缺列(26-10-22 回填首跑即误伤 hr 族 16 文件, 靠此口径修正)
        if stripped.startswith("## ") and _HEADING_MARK not in stripped:
            return body[:j]
    return body


def _listed_and_anchored(section: list[str]) -> tuple[set[str], set[str]]:
    """段内列表行 -> (登记名集合, 行首锚定名集合)。行中提及算登记; 只有行首锚定参与幽灵判定。"""
    listed: set[str] = set()
    anchored: set[str] = set()
    for line in section:
        stripped = line.strip()
        m = _LIST_LINE.match(stripped)
        if not m:
            continue
        body = stripped[m.end():]
        listed.update(_TEST_NAME.findall(body))
        a = _ANCHOR.match(body)
        if a:
            anchored.add(a.group(1))
    return listed, anchored


def scan_file(path: Path, require_plan: bool = True, label: str | None = None) -> list[str]:
    """对单个测试文件做清单对账, 返回人读 finding 列表(空 = 无漂移)。

    require_plan=True (tests/unit 口径): 缺「## 测试计划」段本身即 finding。
    require_plan=False (包内自测 / skill 自测口径): 没有该段的文件不要求有(不报), 已有该段的照常对账。
    label 是 finding 与豁免名单里用的文件名, 缺省取文件名; 包内自测传相对 .commands 的路径,
    skill 自测传相对 .agents/skills 的路径, 以免与 tests/unit 的同名文件串豁免。
    """
    rel = label or path.name
    if rel in EXEMPT_FILES:
        return []
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    defs = {
        node.name
        for node in ast.walk(tree)
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name.startswith("test_")
    }
    if not defs:
        return []
    doc = ast.get_docstring(tree)
    section = _plan_section(doc) if doc else []
    if not section:
        if not require_plan:
            return []
        return [f"{rel}: 模块 docstring 缺「## 测试计划」段, {len(defs)} 条用例无对账清单"]
    listed, anchored = _listed_and_anchored(section)
    exempt = {name for file, name in EXEMPT_NAMES if file == rel}
    missing = sorted(defs - listed - exempt)
    ghosts = sorted(anchored - defs - exempt)
    findings = []
    if missing:
        findings.append(f"{rel}: {len(missing)} 条用例未列「## 测试计划」清单: {', '.join(missing)}")
    if ghosts:
        findings.append(f"{rel}: 幽灵条目(行首锚定但文件内无此 def): {', '.join(ghosts)}")
    return findings


def _pkg_test_files(commands_dir: Path | None = None) -> list[Path]:
    """包内自测文件: <commands_dir>/<pack>/scripts/test_*.py。"""
    return sorted((commands_dir or COMMANDS_DIR).glob(PKG_TEST_GLOB))


def _pkg_label(path: Path, commands_dir: Path | None = None) -> str:
    """包内自测在 finding / 豁免名单里的文件名: 相对 .commands 的 posix 路径 (如 git/scripts/test_git_backup.py)。"""
    return path.relative_to(commands_dir or COMMANDS_DIR).as_posix()


def _skill_test_files(skills_dir: Path | None = None) -> list[Path]:
    """skill 自测文件: <skills_dir>/<skill>/tests/test_*.py。"""
    return sorted((skills_dir or SKILLS_DIR).glob(SKILL_TEST_GLOB))


def _skill_label(path: Path, skills_dir: Path | None = None) -> str:
    """skill 自测在 finding / 豁免名单里的文件名: 相对 .agents/skills 的 posix 路径 (如 commands/tests/test_engine.py)。"""
    return path.relative_to(skills_dir or SKILLS_DIR).as_posix()


def scan_repo(commands_dir: Path | None = None, skills_dir: Path | None = None) -> list[str]:
    """全仓扫描: tests/unit/test_*.py (与 pytest 默认收集面 test_*.py 同口径)
    + 包内自测 .commands/<pack>/scripts/test_*.py + skill 自测 .agents/skills/<skill>/tests/test_*.py。

    commands_dir / skills_dir 供合成源红验指到假目录, 缺省扫真实 .commands / .agents/skills。
    """
    findings: list[str] = []
    for path in sorted(TESTS_DIR.glob("test_*.py")):
        findings.extend(scan_file(path))
    for path in _pkg_test_files(commands_dir):
        findings.extend(scan_file(path, require_plan=False, label=_pkg_label(path, commands_dir)))
    for path in _skill_test_files(skills_dir):
        findings.extend(scan_file(path, require_plan=False, label=_skill_label(path, skills_dir)))
    return findings


# ---- 合成源红验样本(不是本文件用例, 守阵不扫描它们的内容) ----

SRC_MISSING = '''"""demo

## 测试计划

- test_a: 已登记条目
"""

def test_a():
    pass


def test_b():
    pass
'''

SRC_GHOST = '''"""demo

## 测试计划

- test_gone: 改名/删除后未清的条目
- test_a: 在
"""

def test_a():
    pass
'''

SRC_PROSE = '''"""demo

## 测试计划

说明段提及 test_a 不算登记(散文行), 也不因散文提及判幽灵。

- test_b: 真条目
"""

def test_a():
    pass


def test_b():
    pass
'''

SRC_COMPLETE = '''"""demo

## 测试计划(每个测试函数一条)

- **test_a**: 加粗装饰条目
- `test_b`: 反引号装饰条目
- [x] test_c: 勾选装饰条目
- 2. test_d: 序号条目
- test_a, test_e: 一行两名都算登记; 顺带提 test_zzz(文件内不存在, 行中提及不作幽灵判)
"""

def test_a():
    pass


def test_b():
    pass


def test_c():
    pass


def test_d():
    pass


def test_e():
    pass
'''

SRC_BOUNDARY = '''"""demo

## 测试计划

- test_a: 段内条目

## 附注

- test_b: 段外条目, 不认
"""

def test_a():
    pass


def test_b():
    pass
'''

SRC_NO_PLAN = '''"""demo

包内自测, 没有「## 测试计划」段。
"""

def test_a():
    pass
'''


def _write_and_scan(tmp_path: Path, source: str, **kw) -> list[str]:
    target = tmp_path / "demo.py"
    target.write_text(source, encoding="utf-8")
    return scan_file(target, **kw)


def _write_pkg_tree(tmp_path: Path, files: dict[str, str]) -> Path:
    """在 tmp 下造假 .commands 布局 (files = 相对 .commands 的路径 -> 源码), 返回假 .commands 根。"""
    commands_dir = tmp_path / ".commands"
    for rel, source in files.items():
        target = commands_dir / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(source, encoding="utf-8")
    return commands_dir


def test_scan_flags_missing_entry(tmp_path):
    findings = _write_and_scan(tmp_path, SRC_MISSING)
    assert len(findings) == 1 and "test_b" in findings[0] and "未列" in findings[0], findings


def test_scan_flags_ghost_entry(tmp_path):
    findings = _write_and_scan(tmp_path, SRC_GHOST)
    assert len(findings) == 1 and "test_gone" in findings[0] and "幽灵" in findings[0], findings


def test_scan_accepts_complete_plan_and_prose_mentions(tmp_path):
    assert _write_and_scan(tmp_path, SRC_COMPLETE) == []
    prose = _write_and_scan(tmp_path, SRC_PROSE)
    assert len(prose) == 1 and "test_a" in prose[0] and "未列" in prose[0], prose


def test_scan_section_boundary_and_decorations(tmp_path):
    boundary = _write_and_scan(tmp_path, SRC_BOUNDARY)
    assert len(boundary) == 1 and "test_b" in boundary[0], boundary
    assert _write_and_scan(tmp_path, SRC_COMPLETE) == []


def test_scan_exemptions(tmp_path, monkeypatch):
    monkeypatch.setitem(EXEMPT_NAMES, ("demo.py", "test_b"), "条目级豁免: 理由")
    assert _write_and_scan(tmp_path, SRC_MISSING) == []
    monkeypatch.setitem(EXEMPT_FILES, "demo.py", "文件级豁免: 理由")
    monkeypatch.delitem(EXEMPT_NAMES, ("demo.py", "test_b"))
    assert _write_and_scan(tmp_path, SRC_MISSING) == []
    # 包内豁免键是包相对路径: 只放行带该 label 的包内文件, 不串 tests/unit 的同名文件
    monkeypatch.delitem(EXEMPT_FILES, "demo.py")
    monkeypatch.setitem(EXEMPT_FILES, "git/scripts/test_drifting.py", "包内文件级豁免: 理由")
    exempt = _write_and_scan(tmp_path, SRC_MISSING, require_plan=False, label="git/scripts/test_drifting.py")
    assert exempt == []
    same_name = _write_and_scan(tmp_path, SRC_MISSING)  # 缺省 label = 文件名, 不带包路径
    assert len(same_name) == 1 and "test_b" in same_name[0], same_name


def test_pkg_scan_only_reconciles_files_with_plan_section(tmp_path):
    # 包内口径: 没有「## 测试计划」段的文件不要求有 -> 零 finding (纳入扫描面不得为此新红)
    assert _write_and_scan(tmp_path, SRC_NO_PLAN, require_plan=False) == []
    # 同一口径下已有该段的文件照常对账: 缺列 / 幽灵都抓
    missing = _write_and_scan(tmp_path, SRC_MISSING, require_plan=False)
    assert len(missing) == 1 and "test_b" in missing[0] and "未列" in missing[0], missing
    ghost = _write_and_scan(tmp_path, SRC_GHOST, require_plan=False)
    assert len(ghost) == 1 and "test_gone" in ghost[0] and "幽灵" in ghost[0], ghost
    # tests/unit 口径不变: 没有该段仍然报缺段
    unit = _write_and_scan(tmp_path, SRC_NO_PLAN)
    assert len(unit) == 1 and "缺「## 测试计划」段" in unit[0], unit


def test_scan_repo_covers_package_tests(tmp_path):
    commands_dir = _write_pkg_tree(
        tmp_path,
        {
            "git/scripts/test_drifting.py": SRC_MISSING,  # 有段, 缺列
            "review/scripts/test_ghost.py": SRC_GHOST,  # 有段, 幽灵
            "host/scripts/test_clean.py": SRC_COMPLETE,  # 有段, 对齐
            "kb/scripts/test_no_plan.py": SRC_NO_PLAN,  # 没有段: 不要求有
            "git/scripts/helper.py": SRC_MISSING,  # 不叫 test_*.py: 不在收集面
        },
    )
    findings = [f for f in scan_repo(commands_dir) if "/scripts/" in f.split(":", 1)[0]]
    assert findings == [
        "git/scripts/test_drifting.py: 1 条用例未列「## 测试计划」清单: test_b",
        "review/scripts/test_ghost.py: 幽灵条目(行首锚定但文件内无此 def): test_gone",
    ], findings


def _write_skill_tree(tmp_path: Path, files: dict[str, str]) -> Path:
    """在 tmp 下造假 .agents/skills 布局 (files = 相对 .agents/skills 的路径 -> 源码), 返回假 skills 根。"""
    skills_dir = tmp_path / ".agents" / "skills"
    for rel, source in files.items():
        target = skills_dir / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(source, encoding="utf-8")
    return skills_dir


def test_scan_repo_covers_skill_tests(tmp_path):
    skills_dir = _write_skill_tree(
        tmp_path,
        {
            "commands/tests/test_drifting.py": SRC_MISSING,  # 有段, 缺列
            "memory-bank/tests/test_ghost.py": SRC_GHOST,  # 有段, 幽灵
            "commands/tests/test_clean.py": SRC_COMPLETE,  # 有段, 对齐
            "memory-bank/tests/test_no_plan.py": SRC_NO_PLAN,  # 没有段: 不要求有
            "commands/tests/helper.py": SRC_MISSING,  # 不叫 test_*.py: 不在收集面
        },
    )
    findings = [f for f in scan_repo(skills_dir=skills_dir) if "/tests/" in f.split(":", 1)[0]]
    assert findings == [
        "commands/tests/test_drifting.py: 1 条用例未列「## 测试计划」清单: test_b",
        "memory-bank/tests/test_ghost.py: 幽灵条目(行首锚定但文件内无此 def): test_gone",
    ], findings


def test_repo_plan_matches_defs():
    findings = scan_repo()
    assert not findings, (
        "「## 测试计划」清单与实际用例漂移 —— 新增/改名/删除用例后请同步该文件头部清单"
        "(每条用例一行 `- test_用例名: 一句话`; 删除/改名用例时清掉或改名对应条目):\n" + "\n".join(findings)
    )
