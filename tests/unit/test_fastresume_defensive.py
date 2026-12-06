"""test_fastresume_defensive 测试计划: fastresume 路径解析/往返自校验防御弧定向补测(覆盖债
top-up, issue 26-12-06-0925-test-coverage-debt-99-26)。全纯字符串/字典判定, 无文件与系统副作用。

## 测试计划(每个测试函数一条)
- test_split_absolute_rejects_short_unc: UNC 头少于两段(share 不可少)判无法解析, 空串同样拒绝
- test_relative_form_rejects_empty: 相对形态判定对空串返回 False, 普通相对路径返回 True
- test_resolve_relative_rejects_non_absolute_base_and_skips_dot: base 非绝对 -> 无法解析返回空串;
  相对键的 "." 段跳过, 产物按 base 根分隔符风味归一化
- test_assert_roundtrip_rejects_unequal_dict_fallthrough: 往返后键集一致且逐键相等但整体不等
  (dict 子类自定义 __eq__) -> 穷尽比对后仍拒收, 错误文案落在终态兜底弧
"""
import pytest

import auto_qb.core.fastresume as fastresume_mod


def test_split_absolute_rejects_short_unc():
    assert fastresume_mod._split_absolute("\\\\host") is None
    assert fastresume_mod._split_absolute("") is None


def test_relative_form_rejects_empty():
    assert fastresume_mod._relative_form("") is False
    assert fastresume_mod._relative_form("rel/path") is True


def test_resolve_relative_rejects_non_absolute_base_and_skips_dot():
    assert fastresume_mod._resolve_relative("sub", "relative/base") == ""
    assert fastresume_mod._resolve_relative("a/./b", "D:/base") == "D:\\base\\a\\b"


def test_assert_roundtrip_rejects_unequal_dict_fallthrough(monkeypatch):
    class _UnequalDict(dict):
        def __eq__(self, _other):
            return False

    val = {b"a": b"1", b"b": b"2"}
    monkeypatch.setattr(fastresume_mod, "bdecode", lambda payload: (_UnequalDict(val), len(payload)))

    with pytest.raises(fastresume_mod.FastresumeError, match="拒绝落盘"):
        fastresume_mod._assert_roundtrip(val, b"x")
