"""test_review_finalize: 收轮命令 finalize 的编排链守卫(计划 26-11-29-0639 B2 + 26-12-13-1355 第 3 批)。

finalize 把机械动作打包成一次调用(第 3 批扩成收轮命令):
  verify.post -> 没交件检测 -> ingest -> counts -> 全部闭合打印 trailer;
disp 是 agent 判断面, 留在链外。本文件只测编排层, 各原子命令自身行为由既有测试负责。

(1) post 非 0: 整链止步, 后续均未被调用, 打印作废重派(无 trailer)。
(2) 顺序与载荷: post -> missing -> ingest -> counts -> trailer 顺序正确, Namespace 字段落到下游。
(3) 没交件: missing 返回缺面 -> 打印作废重派 + 下一步, ingest/counts/trailer 不调用。
(4) ingest 失败(抛 SystemExit 或返回非 0): counts/trailer 不被调用, 退出码透传。
(5) counts 非 0: 退出码透传, 不打印 trailer。
(6) 幂等: 重跑三次都完整调用五步(finalize 不做状态短路)。
(7) 签名: --control-manifest 可选(D5 缺省读 control/manifest.sha256, 不传仍走完整链)。
(8) ingest 载荷带 window=DEFAULT_WINDOW(引文校验依赖 args.window)。

测试用 importlib 按文件路径加载脚本(非包), monkeypatch 模块内的 cmd_verify /
_finalize_missing / cmd_ingest / cmd_counts / _finalize_trailer, 全程不真跑 git、不写台账。

## 测试计划(每个测试函数一条)

- test_post_nonzero_stops_chain: post 非 0 整链止步, 无 trailer 且打印作废重派
- test_chain_order_and_namespace_payload: post→missing→ingest→counts→trailer 顺序与各 Namespace 载荷逐项断言
- test_missing_findings_voids_and_skips_ingest: 没交件打印作废重派 + 下一步, ingest/counts/trailer 未调用
- test_ingest_failure_stops_before_counts: ingest 抛 SystemExit 与返回非 0 两态均在 counts 前止步
- test_counts_nonzero_propagates: counts 非 0 退出码透传且不打印 trailer
- test_rerun_three_times_calls_all_steps: 连跑三次各完整调用五步, 幂等无状态短路
- test_ingest_payload_carries_default_window: ingest 载荷带 window=DEFAULT_WINDOW(引文校验依赖)
- test_finalize_allows_missing_control_manifest: 不传 --control-manifest 仍走完整五步且 post 的 control_manifest=None(下游读 sidecar)
"""

from __future__ import annotations

import argparse
import importlib.util
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
_SCRIPT = ROOT / ".commands" / "review" / "scripts" / "review_dispatch.py"
_MOD_NAME = "review_dispatch_finalize_test"
_ANCHOR = "a" * 64
TRAILER_HINT = "提示: 上面 Review: 整行即收批 trailer, 逐字写进提交信息; 改过处置后重跑本命令得最终 trailer"
VOID_MARK = "作废重派:"


def _load_dispatch():
    """按路径加载脚本(非包), 经 sys.modules 去重, 与既有测试范式一致。"""
    cached = sys.modules.get(_MOD_NAME)
    if cached is not None:
        return cached
    spec = importlib.util.spec_from_file_location(_MOD_NAME, _SCRIPT)
    module = importlib.util.module_from_spec(spec)
    sys.modules[_MOD_NAME] = module
    spec.loader.exec_module(module)
    return module


def _fake(name, calls, rc=0, exc=None):
    """记录调用并返回 rc 或抛 exc 的下游桩。"""
    def fn(args):
        calls.append((name, args))
        if exc is not None:
            raise exc
        return rc

    return fn


def _wire(monkeypatch, module, calls, post_rc=0, ingest_rc=0, counts_rc=0, ingest_exc=None, missing=None):
    """把下游 cmd / 检测桩全部替换成记录桩(raising=False: 未实现时 setup 不先炸, 红在行为上)。"""
    monkeypatch.setattr(module, "cmd_verify", _fake("post", calls, rc=post_rc), raising=False)
    monkeypatch.setattr(module, "cmd_ingest", _fake("ingest", calls, rc=ingest_rc, exc=ingest_exc), raising=False)
    monkeypatch.setattr(module, "cmd_counts", _fake("counts", calls, rc=counts_rc), raising=False)
    monkeypatch.setattr(module, "_finalize_trailer", _fake("trailer", calls, rc=0), raising=False)
    # _finalize_missing 真实现返回缺面列表(空 = 交齐); 桩默认返回空, 可显式注入缺面。
    monkeypatch.setattr(
        module, "_finalize_missing", lambda args: (calls.append(("missing", args)) or missing or []), raising=False
    )


def _argv(*extra):
    return ["finalize", "--control-manifest", _ANCHOR, *extra]


def test_post_nonzero_stops_chain(monkeypatch, capsys):
    """(1) post 非 0: 整链止步, 无 trailer, 打印作废重派。"""
    m = _load_dispatch()
    calls = []
    _wire(monkeypatch, m, calls, post_rc=1)
    assert m.main(_argv()) == 1
    assert [name for name, _ in calls] == ["post"]
    out = capsys.readouterr().out
    assert VOID_MARK in out
    assert TRAILER_HINT not in out


def test_chain_order_and_namespace_payload(monkeypatch, capsys):
    """(2) post -> missing -> ingest -> counts -> trailer 顺序正确, 三个 Namespace 字段落到下游。"""
    m = _load_dispatch()
    calls = []
    _wire(monkeypatch, m, calls)
    assert m.main(_argv("--batch", "abc123", "--root", "D:/repo")) == 0
    assert [name for name, _ in calls] == ["post", "missing", "ingest", "counts", "trailer"]
    by = {name: args for name, args in calls}
    assert by["post"].phase == "post"
    assert by["post"].control_manifest == _ANCHOR
    assert by["post"].batch == "abc123" and by["post"].root == "D:/repo"
    assert by["ingest"].batch == "abc123" and by["ingest"].root == "D:/repo"
    assert by["ingest"].file is None
    assert by["counts"].batch == "abc123" and by["counts"].root == "D:/repo"
    assert TRAILER_HINT in capsys.readouterr().out


def test_missing_findings_voids_and_skips_ingest(monkeypatch, capsys):
    """(3) 没交件: 打印作废重派 + 下一步, ingest/counts/trailer 未调用。"""
    m = _load_dispatch()
    calls = []
    _wire(monkeypatch, m, calls, missing=["安全"])
    assert m.main(_argv()) == 1
    assert [name for name, _ in calls] == ["post", "missing"]
    out = capsys.readouterr().out
    assert VOID_MARK in out and "findings-安全.json" in out
    assert "下一步:" in out and TRAILER_HINT not in out


def test_ingest_failure_stops_before_counts(monkeypatch):
    """(4) ingest 抛 SystemExit 或返回非 0: counts/trailer 不被调用, 退出码透传。"""
    m = _load_dispatch()
    for exc, rc in ((SystemExit(2), 0), (None, 2)):
        calls = []
        _wire(monkeypatch, m, calls, ingest_rc=rc, ingest_exc=exc)
        if exc is not None:
            with pytest.raises(SystemExit) as caught:
                m.main(_argv())
            assert caught.value.code == 2
        else:
            assert m.main(_argv()) == 2
        assert [name for name, _ in calls] == ["post", "missing", "ingest"]


def test_counts_nonzero_propagates(monkeypatch, capsys):
    """(5) counts 非 0: 退出码透传, 无 trailer。"""
    m = _load_dispatch()
    calls = []
    _wire(monkeypatch, m, calls, counts_rc=7)
    assert m.main(_argv()) == 7
    assert [name for name, _ in calls] == ["post", "missing", "ingest", "counts"]
    assert TRAILER_HINT not in capsys.readouterr().out


def test_rerun_three_times_calls_all_steps(monkeypatch, capsys):
    """(6) 幂等: 重跑三次都完整调用五步, 每次成功各打印一次提示行。"""
    m = _load_dispatch()
    calls = []
    _wire(monkeypatch, m, calls)
    for _ in range(3):
        assert m.main(_argv()) == 0
    assert [name for name, _ in calls] == ["post", "missing", "ingest", "counts", "trailer"] * 3
    assert capsys.readouterr().out.count(TRAILER_HINT) == 3


def test_ingest_payload_carries_default_window(monkeypatch):
    """(8) ingest 载荷带 window=DEFAULT_WINDOW: cmd_ingest 引文校验依赖 args.window。"""
    m = _load_dispatch()
    calls = []
    _wire(monkeypatch, m, calls)
    assert m.main(_argv()) == 0
    ingest_args = next(args for name, args in calls if name == "ingest")
    assert ingest_args.window == m.DEFAULT_WINDOW


def test_finalize_allows_missing_control_manifest(monkeypatch, capsys):
    """(7) 签名: --control-manifest 可选(D5 缺省读 sidecar), 不传仍走完整五步, post 收到 None。"""
    m = _load_dispatch()
    calls = []
    _wire(monkeypatch, m, calls)
    assert m.main(["finalize"]) == 0
    assert [name for name, _ in calls] == ["post", "missing", "ingest", "counts", "trailer"]
    post_args = next(args for name, args in calls if name == "post")
    assert post_args.control_manifest is None
