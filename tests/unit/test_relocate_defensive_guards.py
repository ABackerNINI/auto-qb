"""relocate 门面/候选池防御分支补测(阶段二覆盖率收口)。

守什么: 阶段二调用面迁移后, 覆盖率闸门暴露出 relocate 三处防御分支未被执行 —— 旧路径
归一后为空的两个早退、候选池迭代异常空转的终止、门面 __getattr__ 的 dunder 拒绝、回执
ids 迭代抛 TypeError 的兜底。这些分支平时不可达(正常路径归一从不返回空、dict 迭代不会
与 len 矛盾), 但正是「坏形输入不炸、不死循环」的防线: 用受控替身把防御条件真实造出来,
断言返回形状与不抛, 而非靠空壳调用凑行号。

## 测试计划(每个测试函数一条)
- test_foreign_classify_empty_norm_returns_none: save_path 归一后为空 -> 候选判定早退 None, 不查活跃 job
- test_foreign_resolve_old_root_empty_norm_returns_none: 旧根归一后为空 -> 闭包行走早退 None, 不读边集
- test_foreign_enqueue_terminates_on_empty_iteration: 候选池 len>上限但迭代为空时入队循环终止, 不进死循环
- test_relocate_facade_dunder_getattr_rejected: 门面 __getattr__ 对 dunder 名直接抛 AttributeError
- test_probe_receipt_ids_as_list_iteration_typeerror: 回执 ids 容器迭代抛 TypeError 时按空列表兜底
"""
import types

import pytest

from auto_qb.core.modules import relocate_foreign as rf
from auto_qb.core.modules import relocate_units as ru
from auto_qb.core.modules.relocate_mod import RelocateModule


def test_foreign_classify_empty_norm_returns_none(monkeypatch):
    mixin = rf.ForeignMixin()
    rec = types.SimpleNamespace(save_path="/some/root", hash="h")
    monkeypatch.setattr(ru, "_norm", lambda _p: "")

    # 归一为空即不可判定: 必须早退, 且不得触发 active_jobs(用缺失属性反证)
    assert mixin._foreign_classify(rec) is None


def test_foreign_resolve_old_root_empty_norm_returns_none(monkeypatch):
    mixin = rf.ForeignMixin()
    monkeypatch.setattr(ru, "_norm", lambda _p: "")

    # 旧根归一为空 -> 无边可走, 且不得调用 _foreign_closure_edges(缺失属性反证)
    assert mixin._foreign_resolve_old_root("/some/root") is None


class _EmptyIterDict(dict):
    """len 报超限但迭代为空的坏形容器: 专门制造候选池防御分支。"""
    def __len__(self):
        return 1001  # > _FOREIGN_PENDING_MAX

    def __iter__(self):
        return iter(())


def test_foreign_enqueue_terminates_on_empty_iteration():
    mixin = rf.ForeignMixin()
    mixin._foreign_pending = _EmptyIterDict()

    # 入池后 while 命中超限, 但 next(iter(pending), None) 为空 -> break 而不是死循环
    assert mixin._foreign_enqueue("h" * 40) == 1
    assert mixin._foreign_pending["h" * 40] is None


def test_relocate_facade_dunder_getattr_rejected():
    mod = RelocateModule()
    with pytest.raises(AttributeError):
        getattr(mod, "__does_not_exist__")


class _TypeErrorIterList(list):
    def __iter__(self):
        raise TypeError("bad container")


def test_probe_receipt_ids_as_list_iteration_typeerror():
    assert RelocateModule._probe_receipt_ids_as_list(_TypeErrorIterList()) == []
