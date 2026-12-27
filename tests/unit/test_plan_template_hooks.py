"""test_plan_template_hooks 测试计划: 真仓计划模板静态钩子守阵 (计划 26-12-18-2043 s3-guards)。

本用例读真仓 memory-bank/plans/ 下的计划模板件 (宿主仓库守阵桶测试, 不随 memory-bank
skill 的 tests/ 迁走 —— skill 侧自足面不读宿主仓库根)。

## 测试计划

- test_plan_template_hooks_present: §08 三向模板静态钩子在位 (data-tpl a/b/c 页签 + tplDrawer 容器 + data-ctx 当前件 + data-act/data-ev 点击钩子), 模板改断先红 (计划 26-12-18-2043 s3-guards)
"""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def test_plan_template_hooks_present() -> None:
    """§08 内嵌三向模板的静态钩子 (计划 26-12-18-2043 s3-guards / 评审 F5): 三页签、当前件切换、
    抽屉容器与 data-act / data-ev 钩子在位 —— 改模板断掉钩子时这里先红 (check_html / vnu 只验结构,
    看不出交互钩子失灵)。只读文本, 不起浏览器。"""
    plans = sorted((ROOT / "memory-bank" / "plans").glob("*-plan-nav-task-archive-fusion.html"))
    assert len(plans) == 1, f"计划 26-12-18-2043 不见了或撞名: {plans}"
    text = plans[0].read_text(encoding="utf-8")
    for hook in ('data-tpl="a"', 'data-tpl="b"', 'data-tpl="c"'):
        assert hook in text, f"模板页签钩子缺 {hook}"
    assert 'id="tplDrawer"' in text and 'id="tplSide"' in text, "模板抽屉 / 侧栏容器缺失"
    assert 'data-ctx="plan"' in text and 'data-ctx="task"' in text, "当前件切换钩子缺失"
    assert 'data-act="inline"' in text and 'data-act="sel"' in text, "模板行内 / 高亮点击钩子缺失"
    assert 'data-ev="1"' in text, "模板步骤证据展开钩子缺失"
