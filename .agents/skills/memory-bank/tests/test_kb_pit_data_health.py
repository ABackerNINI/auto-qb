"""test_kb_pit_data_health: 真仓 memory-bank/pitfalls/_data 全量 L1/L2 健康守卫 (R-01, 报告 26-12-24-0313 §02.2)。

原寄生在 tests/unit/ 的 test_real_data_tree_has_no_unwaived_l1_or_l2_problems,
改造迁出后只依赖 pitfall_store 内核 (ps.parse_entry_text / ps.check_entry / ps.check_cross /
ps.CLASSES / ps.parse_tag_vocab), 不依赖已退役的 pitfall_import, 去掉 importer 私有函数与过期 3 条超长名单。
遍历真库 7 类目录全部 yaml, 逐条 parse + check_entry 零问题, 词表解析零问题, check_cross 零问题。
只读真仓 _data; 1d 起 D8/D9 项目侧只读守阵退役, 写不写真仓由「单拷进空目录自带测试全绿」判据兜住。

## 测试计划(每个测试函数一条)

- test_real_data_tree_passes_entry_and_cross_checks: 遍历真库 7 类全部 yaml 逐条 ps.check_entry 零问题, 词表解析零问题, ps.check_cross 零问题且 keys 非空
"""
from __future__ import annotations

import sys
from pathlib import Path

from kb_test_support import ROOT, SKILL_SCRIPTS
if str(SKILL_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SKILL_SCRIPTS))

import pitfall_store as ps  # noqa: E402


def test_real_data_tree_passes_entry_and_cross_checks():
    root = ROOT
    data_dir = root / "memory-bank" / "pitfalls" / "_data"
    assert data_dir.is_dir()
    vocab, problems = ps.parse_tag_vocab((data_dir / "_tags.yaml").read_text(encoding="utf-8"))
    assert problems == []
    keys: list[ps.KeyEntry] = []
    for class_name in ps.CLASSES:
        for path in sorted((data_dir / class_name).glob("*.yaml")):
            loaded = ps.parse_entry_text(
                path.read_text(encoding="utf-8"),
                path=path.relative_to(root).as_posix(),
                stem=path.stem,
                class_dir=class_name,
            )[0]
            assert loaded is not None, path
            entry_problems = ps.check_entry(loaded)
            assert not entry_problems, (path.as_posix(), entry_problems)
            keys.append(loaded.key())
    assert keys
    cross = ps.check_cross(keys, vocab)
    assert not cross, cross[:5]
