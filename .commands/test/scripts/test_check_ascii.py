"""check_ascii 守阵自测 —— 扫描面收窄纯函数 + 干净文件零 finding(不真跑全库扫描)。

跑法: uv run pytest .commands/test/scripts/test_check_ascii.py -q --no-cov -n 0

## 测试计划
- test_normalize: 反斜杠与 ./ 前缀归一(增量清单的版本差兜底)
- test_eligible_files_excludes_red_line_config: 红线 config.yml 与排除目录不进扫描面
- test_eligible_files_intersects_changed: 只保留 changed ∩ 扫描面, 非扫描面文件被丢弃
- test_eligible_files_full_mode_is_superset: 全库面严格包含增量面(同一 collect_files 口径)
- test_scan_clean_file_has_no_finding: 扫一个干净源文件零 finding(空 FROZEN 下不误报)
- test_scan_detects_new_symbol: 合成禁用字符(chr 构造, 不落盘)→ 新增判红, 证明检查器非空转
- test_main_help_and_safety: --help / --safety 不起扫描, rc=0
- test_declared_scan_surface_is_covered: 规范后缀 ⊆ SCAN_SUFFIXES; 根级候选与 .github/.vscode 真实进入 collect_files
- test_real_exempt_cell_skips_counting: 真实 EXEMPT_CELLS 单元经 _count_text 默认 exempt 路径零 finding(只读一个真实文件)
- test_main_passes_changed_to_scan: main(["src/x.py"]) 把该文件清单透传给 scan(替身捕获, 不真扫全库)
- test_main_no_args_scans_full_repo: main([]) 以 None 调 scan(全库口径接线, 不真扫断言全库干净)
- test_main_returns_one_on_findings: scan 返回 finding 时 main 返回 rc=1 并打印明细
- test_ascii_policy_wording_guard: config.toml 的 test.ascii when/note 为手工周期清理口径(无自动闸门残留), 提交闸门配置未重挂 test.ascii, 且本文件自测不真扫全库
"""

from __future__ import annotations

import ast
import inspect
import re
import tomllib
from pathlib import Path

import check_ascii as w


def test_normalize() -> None:
    assert w._normalize("src\\auto_qb\\x.py") == "src/auto_qb/x.py"
    assert w._normalize("./src/auto_qb/x.py") == "src/auto_qb/x.py"
    assert w._normalize("src/auto_qb/x.py") == "src/auto_qb/x.py"


def test_eligible_files_excludes_red_line_config() -> None:
    full = set(w.eligible_files(None))
    assert "config.yml" not in full, "红线产品配置不纳管"
    assert not any(p.startswith(".agents/ui-skills/delivery-artifact/references") for p in full)
    # 排除的是「审美相关skill」子目录, 不是整个 capability 包 —— 断言对齐 EXCLUDE_DIRS 逐条。
    assert not any(p.startswith(".agents/ui-skills/autoclaw-design-capability/审美相关skill") for p in full)


def test_eligible_files_intersects_changed() -> None:
    changed = ["src/auto_qb/__init__.py", "memory-bank/tasks/x.md", "config.yml", "./tests/unit/conftest.py"]
    got = set(w.eligible_files(changed))
    assert "src/auto_qb/__init__.py" in got
    assert "tests/unit/conftest.py" in got
    assert "memory-bank/tasks/x.md" not in got, "非扫描面文件不得误判"
    assert "config.yml" not in got


def test_eligible_files_full_mode_is_superset() -> None:
    changed = ["src/auto_qb/__init__.py"]
    assert set(w.eligible_files(changed)) <= set(w.eligible_files(None))


def test_scan_clean_file_has_no_finding() -> None:
    actual, findings = w.scan(["src/auto_qb/__init__.py"])
    assert not findings, f"干净源文件不应判红: {findings}"
    assert actual is not None


def test_scan_detects_new_symbol(monkeypatch) -> None:
    # 替身把合成表 A 字符塞进读回内容(不落盘, 不污染仓库); 空 FROZEN 下必须判「新增/超量」。
    monkeypatch.setattr(w, "eligible_files", lambda changed: ["synthetic.py"])
    monkeypatch.setattr(Path, "is_file", lambda self: True)
    monkeypatch.setattr(Path, "read_text", lambda self, **kw: chr(0x2460))
    actual, findings = w.scan(["synthetic.py"])
    assert actual[("synthetic.py", "circled")] == 1
    assert findings and "新增/超量" in findings[0] and "synthetic.py" in findings[0]


def test_main_help_and_safety(monkeypatch, capsys) -> None:
    calls: list = []

    def fake_scan(changed=None):
        calls.append(changed)
        return {}, []

    monkeypatch.setattr(w, "scan", fake_scan)
    assert w.main(["--help"]) == 0
    assert w.main(["--safety"]) == 0
    assert calls == []
    assert "commands run test.ascii" in capsys.readouterr().out


def test_declared_scan_surface_is_covered() -> None:
    """规范「覆盖文件」声明 ⊆ 闸门扫描面; 根级候选与 .github/.vscode 真实进入 collect_files。"""
    from _ascii_symbol_frozen import EXCLUDE_FILES, SCAN_ROOTS, SCAN_SUFFIXES, collect_files

    doc = (w.REPO_ROOT / "memory-bank" / "conventions" / "code-style.md").read_text(encoding="utf-8")
    match = re.search(r"\*\*覆盖文件\*\*[：:]([^\n]+)", doc)
    assert match, "code-style.md 缺覆盖文件声明"
    declared = set(re.findall(r"`\.([\w]+)`", match.group(1)))
    assert len(declared) >= 10, f"覆盖文件声明解析异常: {sorted(declared)}"
    suffixes = {suffix.lstrip(".") for suffix in SCAN_SUFFIXES}
    assert declared <= suffixes, f"规范声明的后缀未纳入闸门: {sorted(declared - suffixes)}"
    candidates = {path.relative_to(w.REPO_ROOT).as_posix() for path in collect_files(w.REPO_ROOT)}
    for path in w.REPO_ROOT.iterdir():
        if path.is_file() and path.suffix.lower() in SCAN_SUFFIXES and path.name not in EXCLUDE_FILES:
            assert path.name in candidates, f"根级文件漏扫: {path.name}"
    for directory in (".github", ".vscode"):
        assert directory in SCAN_ROOTS, f"配置目录 {directory} 不在 SCAN_ROOTS"
        assert any(c.startswith(directory + "/") for c in candidates), f"配置目录 {directory} 未进入扫描面"


def test_real_exempt_cell_skips_counting() -> None:
    """真实局部豁免单元经 scan 的 _count_text 默认 exempt 路径零 finding。

    只读一个真实命中文件(不扫全库); 若该文件已清理不再含豁免字符, 退化为同一真实 key
    的合成文本, 保留对「默认 exempt 生效」的验证, 不制造假绿。
    """
    from _ascii_symbol_frozen import EXEMPT_CELLS, FROZEN
    from test_ascii_symbol_guard import _count_text, _findings

    rel = "src/auto_qb/webui/static/shared/tpl/dialog-shell.html"
    cell = (rel, "dingbats")
    assert cell in EXEMPT_CELLS, "局部豁免样例单元已漂移, 另选一个真实 key"
    probe = chr(0x2715)  # 表 A dingbats 的关闭图标; chr 构造避免本文件自含字面字符
    text = (w.REPO_ROOT / rel).read_text(encoding="utf-8", errors="ignore")
    if probe not in text:
        text = "关闭 " + probe + " 按钮"
    actual = _count_text(rel, text)  # 默认 exempt = 真实 EXEMPT_CELLS
    assert not actual, f"真实豁免单元不应被计数: {actual}"
    assert _findings(dict(actual), FROZEN, lambda _rel: True) == []


def test_main_passes_changed_to_scan(monkeypatch) -> None:
    """替身捕获 scan 入参, 证明 changed 清单经 main 原样透传(不真扫全库)。"""
    seen: list = []

    def fake_scan(changed=None):
        seen.append(changed)
        return {}, []

    monkeypatch.setattr(w, "scan", fake_scan)
    assert w.main(["src/x.py"]) == 0
    assert seen == [["src/x.py"]]


def test_main_no_args_scans_full_repo(monkeypatch) -> None:
    """无参 main([]) 以 None 调 scan(全库口径); 2026-12-17 起 ascii 不作提交闸门,
    本用例只钉接线, 不真扫全库断言 0 命中(存量符号留待手工周期清理 `commands run test.ascii`)。"""
    seen: list = []

    def spy_scan(changed=None):
        seen.append(changed)
        return {}, []

    monkeypatch.setattr(w, "scan", spy_scan)
    assert w.main([]) == 0
    assert seen == [None], "无参 main 必须以 None 调 scan(全库口径)"


def test_main_returns_one_on_findings(monkeypatch, capsys) -> None:
    """scan 返回 finding 时 main 判红 rc=1 并打印明细。"""
    finding = "新增/超量 src/x.py [circled]: 实测 1 > 冻结 0"
    monkeypatch.setattr(w, "scan", lambda changed=None: ({}, [finding]))
    assert w.main(["src/x.py"]) == 1
    assert finding in capsys.readouterr().out


def test_ascii_policy_wording_guard() -> None:
    """口径守卫(issue 26-12-22-2100): config.toml 的 test.ascii when/note 不得再写成自动拦截,
    且本文件自测维持只钉接线、不做真扫全库断言(防闸门被复活重演卡住 ship.commit)。"""
    config = w.REPO_ROOT / ".commands" / "test" / "config.toml"
    task = tomllib.loads(config.read_text(encoding="utf-8"))["tasks"]["test.ascii"]
    text = f"{task['when']}\n{task['note']}"
    for banned in ("提交闸门", "发现新增即拦", "<changed:**/*>"):
        assert banned not in text, f"test.ascii when/note 残留自动闸门口径: {banned}"
    assert "手工" in text and "周期清理" in text, "test.ascii 应明确为手工周期清理入口"

    flow = w.REPO_ROOT / ".commands" / "my-commit-flow" / ".my-commit-flow.toml"
    gates = tomllib.loads(flow.read_text(encoding="utf-8")).get("gates", [])
    revived = [gate for gate in gates if any("test.ascii" in run for run in gate.get("run", []))]
    assert not revived, f"提交闸门重挂 test.ascii: {revived}"

    tree = ast.parse(Path(__file__).read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)):
            continue
        if not (node.func.attr == "scan" and isinstance(node.func.value, ast.Name) and node.func.value.id == "w"):
            continue
        first = node.args[0] if node.args else None
        kw = next((k.value for k in node.keywords if k.arg == "changed"), None)
        target = first if first is not None else kw
        assert target is not None and not (isinstance(target, ast.Constant) and target.value is None), (
            f"第 {node.lineno} 行以全库口径调用 w.scan —— 自测不得真扫全库"
        )
    source = inspect.getsource(test_main_no_args_scans_full_repo)
    assert 'monkeypatch.setattr(w, "scan"' in source, "无参用例必须替身 scan, 只钉接线"
    assert "assert not findings" not in source, "无参用例不得断言全库干净"
