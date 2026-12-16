"""非 ASCII 图形符号检查: 判据合成红验 + 规则表一致性 (2026-11-08 grilling 拍板 D1-D6)。

**2026-12-17 用户拍板: 仅保留检查能力, 不自动执行、不强制要求** —— 提交闸门已移除,
由用户定期发起统一清理时经 `commands run test.ascii` 手工扫描; 本文件保留为检查判据的合成红验与守阵。

判据规范单点: memory-bank/conventions/code-style.md「非 ASCII 图形符号约定」表 A/B/C。
D1 把「图形符号」收窄为装饰性 / 状态性象形字符 (表 A), 中文行文里的语义标点 (表 B:
箭头 U+2190-21FF / 章节符与数学符) 明确豁免 —— 此前只给示例 + 「等」兜底, 评审按宽口径
判红与规范相左, issue 26-11-08-0044 长期 Open。D2/D3 定闸门形态与载体。

设计不变量: 存量 309 单元 / 2178 处已于 2026-11-09 经 13 批全部清偿 (2178 处 -> 0), 冻结清单现为空 FROZEN = {}。
闸门形态仍是「冻结清单 + 递减不红」, 从「带病上岗」转为**纯只拦新增**: 机制保留, 未来若确有整批既有符号需登记,
仍走同一入口。key = (文件, 字符类) -> 命中处数:
- 实测 > 冻结 -> 红 (新引入 / 超量); 部分递减 (0 < 实测 < 冻结) 不红;
- 某类清光后**必须同步撤下冻结条目**, 否则回加会被放过 —— 撤下后回加当场红, 递减不可逆;
- 冻结条目目标文件消失即红 (死条目); 排除面三张表每条带理由且目标须真实存在。
三条判据 (新增/超量判红、目标失效判红、已归零须撤下) 继续有效。空清单下真仓对账原由 test_repo_matches_frozen 承重 (任何新表 A 字符 count > 0 即红); 26-11-30 测试提速改造把该真仓
对账迁到 check_ascii 增量/全库脚本 (见 .commands/test/config.toml 的 test.ascii), 本文件只留合成红验。
2026-12-17 起 test.ascii 也不作提交闸门, 仅保留为手工周期清理入口。
与 tests/test_mypy_allowlist_guard.py 同一口径: 摩擦是有意的, 逼每条新豁免留下理由。

排除面: 整目录 (第三方设计骨架 / 参考资源)、整文件 (功能性数据: gitmoji 映射表与断言数据;
逐字镜像与历史快照)、局部 (文件, 字符类) (WebUI 可见文案的关闭图标 U+2715, 延续 0229
先例; 描述 GBK 乱码的 U+FFFD 逐字引文)。文档 .md 与 memory-bank/**.html 按规范放行,
整目录不在扫描面。

检出能力由合成源红验内建: 字符类归属、新增 / 部分递减 / 撤条目后回加 / 归零未撤 /
死条目、局部豁免粒度各有断言, 扫描或对账逻辑退化即红。本守阵与数据模块自身不得含表 A 字面字符
(合成样本一律 chr() 构造), 由 test_guard_sources_have_no_literal_ban_symbols 钉住。

## 测试计划(每个测试函数一条)

- test_count_text_detects_ban_classes_and_spares_semantic_symbols: 合成文本里带圈 / 杂项 / Dingbats / 几何块各计 1, 箭头 / 章节符 / 数学符零命中
- test_count_text_skips_exempt_cells_per_class: 局部豁免 (文件, 类) 整类跳过; 换文件同类与同文件它类照常计数
- test_findings_reject_new_or_increased_symbol: 干净文件新增符号与冻结单元超量都判红
- test_findings_allow_partial_reduction: 实测少于冻结但未归零 -> 零 finding (递减不红)
- test_findings_reject_re_add_after_entry_removed: 清光并撤下冻结条目后回加同一符号 -> 判红 (递减不可逆)
- test_findings_require_removal_of_zeroed_entry: 冻结条目已归零却未撤下 -> 判红并提示撤下
- test_findings_reject_dead_frozen_target: 冻结条目目标文件不存在 -> 判红
- test_exclusions_have_reasons_and_live_targets: 三张排除表每条理由非空、类名合法、目标真实存在
- test_code_style_table_is_single_source: code-style.md 表 A 的码位 token 集合与闸门常量双向相等
- test_guard_sources_have_no_literal_ban_symbols: 守阵与冻结数据模块自身零表 A 字面字符 (防自指)
"""

from __future__ import annotations

import re
import sys
from collections import Counter
from collections.abc import Callable
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
TESTS_DIR = Path(__file__).resolve().parent
if str(TESTS_DIR) not in sys.path:
    sys.path.insert(0, str(TESTS_DIR))

from _ascii_symbol_frozen import (  # noqa: E402
    BAN_CLASSES, EXCLUDE_DIRS, EXCLUDE_FILES, EXEMPT_CELLS,
)

CODE_STYLE = REPO_ROOT / "memory-bank" / "conventions" / "code-style.md"
GUARD_SOURCES = (Path(__file__).name, "_ascii_symbol_frozen.py")
Cell = tuple[str, str]

# ---- 扫描 -------------------------------------------------------------------------------------------


def _count_text(rel: str, text: str, exempt: dict[Cell, str] | None = None) -> Counter[Cell]:
    """按表 A 逐字符归类计数; 局部豁免单元 (文件, 类) 整类跳过。"""
    skip = EXEMPT_CELLS if exempt is None else exempt
    out: Counter[Cell] = Counter()
    for ch in text:
        cp = ord(ch)
        for name, ranges in BAN_CLASSES.items():
            if any(a <= cp <= b for a, b in ranges):
                if (rel, name) not in skip:
                    out[(rel, name)] += 1
                break
    return out


def _findings(actual: dict[Cell, int], frozen: dict[Cell, int], exists: Callable[[str], bool]) -> list[str]:
    """三类 finding: 新增/超量、目标失效、已归零未撤下。递减 (仍非零) 不产生 finding。"""
    findings: list[str] = []
    for (path, name), count in sorted(actual.items()):
        allowed = frozen.get((path, name), 0)
        if count > allowed:
            findings.append(f"新增/超量 {path} [{name}]: 实测 {count} > 冻结 {allowed}")
    for (path, name), allowed in sorted(frozen.items()):
        if not exists(path):
            findings.append(f"冻结条目目标已失效: {path} [{name}]")
        elif actual.get((path, name), 0) == 0:
            findings.append(f"冻结条目已归零须撤下(否则回加会被放过): {path} [{name}] 冻结 {allowed}")
    return findings


def _synthetic_exists(_rel: str) -> bool:
    """合成样本路径不落盘, 一律视为存在 —— 让每条红验只聚焦被测的那一条判据。"""
    return True


# ---- 合成源红验 -------------------------------------------------------------------------------------


def test_count_text_detects_ban_classes_and_spares_semantic_symbols() -> None:
    text = (
        "注释 " + chr(0x2460) + " 警告 " + chr(0x26A0) + " 关闭 " + chr(0x2715) + " 流程 " + chr(0x2192) + " 推导 " +
        chr(0x21D2) + " 章节 " + chr(0x00A7) + " 不等 " + chr(0x2260) + " 几何 " + chr(0x25A0)
    )
    got = _count_text("synthetic.py", text)
    assert got == Counter(
        {
            ("synthetic.py", "circled"): 1,
            ("synthetic.py", "misc_symbol"): 1,
            ("synthetic.py", "dingbats"): 1,
            ("synthetic.py", "geometric"): 1,
        }
    )


def test_count_text_skips_exempt_cells_per_class() -> None:
    """局部豁免按 (文件, 类) 粒度整类跳过: 换文件同类、同文件它类都必须照常计数。"""
    exempt = {("synthetic.py", "dingbats"): "合成豁免: 验证 (文件, 类) 粒度的整类跳过分支"}
    text = chr(0x2728) + chr(0x2460)
    assert _count_text("synthetic.py", text, exempt) == Counter({("synthetic.py", "circled"): 1})
    assert _count_text("other.py", text, exempt) == Counter({("other.py", "dingbats"): 1, ("other.py", "circled"): 1})


def test_findings_reject_new_or_increased_symbol() -> None:
    new = _findings({("clean.py", "circled"): 1}, {}, _synthetic_exists)
    assert len(new) == 1 and "新增/超量" in new[0] and "clean.py" in new[0]
    grown = _findings({("a.py", "circled"): 4}, {("a.py", "circled"): 3}, _synthetic_exists)
    assert len(grown) == 1 and "新增/超量" in grown[0]


def test_findings_allow_partial_reduction() -> None:
    assert _findings({("a.py", "circled"): 2}, {("a.py", "circled"): 5}, _synthetic_exists) == []


def test_findings_reject_re_add_after_entry_removed() -> None:
    frozen = {("a.py", "circled"): 3, ("b.py", "circled"): 2}
    withdrawn = {key: value for key, value in frozen.items() if key[0] != "a.py"}
    actual = {("b.py", "circled"): 2}
    assert _findings(actual, withdrawn, _synthetic_exists) == []
    back = dict(actual)
    back[("a.py", "circled")] = 1
    findings = _findings(back, withdrawn, _synthetic_exists)
    assert any("新增/超量" in line and "a.py" in line for line in findings)


def test_findings_require_removal_of_zeroed_entry() -> None:
    findings = _findings({}, {("a.py", "circled"): 3}, _synthetic_exists)
    assert len(findings) == 1 and "须撤下" in findings[0]


def test_findings_reject_dead_frozen_target() -> None:
    findings = _findings({}, {("gone.py", "circled"): 3}, lambda _rel: False)
    assert len(findings) == 1 and "失效" in findings[0]


# ---- 真仓对账 ---------------------------------------------------------------------------------------


def test_exclusions_have_reasons_and_live_targets() -> None:
    for directory, reason in EXCLUDE_DIRS.items():
        assert reason.strip(), f"整目录豁免缺理由: {directory}"
        assert (REPO_ROOT / directory).is_dir(), f"整目录豁免目标已失效: {directory}"
    for path, reason in EXCLUDE_FILES.items():
        assert reason.strip(), f"整文件豁免缺理由: {path}"
        assert (REPO_ROOT / path).is_file(), f"整文件豁免目标已失效: {path}"
    for (path, name), reason in EXEMPT_CELLS.items():
        assert reason.strip(), f"局部豁免缺理由: {path} [{name}]"
        assert name in BAN_CLASSES, f"局部豁免类名越界: {name}"
        assert (REPO_ROOT / path).is_file(), f"局部豁免目标已失效: {path}"


def test_code_style_table_is_single_source() -> None:
    def token(low: int, high: int) -> str:
        return f"U+{low:04X}" if low == high else f"U+{low:04X}-{high:04X}"

    from_guard = {token(low, high) for ranges in BAN_CLASSES.values() for low, high in ranges}
    text = CODE_STYLE.read_text(encoding="utf-8")
    section = text.split("**表 A")[1].split("**表 B")[0]
    from_doc = set(re.findall(r"U\+[0-9A-F]{4,6}(?:-[0-9A-F]{4,6})?", section))
    assert from_guard == from_doc, (
        f"规范表 A 与闸门常量漂移: 规范独有 {sorted(from_doc - from_guard)}, "
        f"闸门独有 {sorted(from_guard - from_doc)}"
    )


def test_guard_sources_have_no_literal_ban_symbols() -> None:
    for name in GUARD_SOURCES:
        text = (TESTS_DIR / name).read_text(encoding="utf-8")
        assert not _count_text("tests/" + name, text), f"守阵源码自含表 A 字面字符: {name}"
