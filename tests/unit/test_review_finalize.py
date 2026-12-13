"""test_review_finalize: finalize 原子命令的编排链守卫(计划 B2+B3)。

finalize 把三个机械动作按序打包成一次调用: verify.post -> ingest -> counts;
disp 是 agent 判断面, 留在链外。本文件只测编排层, 三个原子命令各自行为由既有测试负责。

(1) post 非 0: 整链止步, ingest/counts 均未被调用, 不打印提示行。
(2) 顺序与载荷: post -> ingest -> counts 调用顺序正确, Namespace 字段落到下游。
(3) ingest 失败(抛 SystemExit 或返回非 0): counts 不被调用, 退出码透传。
(4) counts 非 0: 退出码透传, 不打印提示行。
(5) 幂等: 重跑三次都完整调用三步(finalize 不做状态短路, post PASS 由 verify 自身保证)。
(6) 签名: --control-manifest 可选(D5 缺省读 control/manifest.sha256, 不传仍走完整链)。
(7) ingest 载荷带 window=DEFAULT_WINDOW(引文校验依赖 args.window, 手工 Namespace 不得漏字段)。

测试用 importlib 按文件路径加载脚本(非包), monkeypatch 模块内的 cmd_verify /
cmd_ingest / cmd_counts, 全程不真跑 git、不写台账。

## 测试计划(每个测试函数一条)

- test_post_nonzero_stops_chain: post 非 0 整链止步, ingest/counts 未调用且无提示行
- test_chain_order_and_namespace_payload: post→ingest→counts 顺序与各 Namespace 载荷逐项断言
- test_ingest_failure_stops_before_counts: ingest 抛 SystemExit 与返回非 0 两态均在 counts 前止步
- test_counts_nonzero_propagates: counts 非 0 退出码透传且不打印提示行
- test_rerun_three_times_calls_all_steps: 连跑三次各完整调用三步, 幂等无状态短路
- test_ingest_payload_carries_default_window: ingest 载荷带 window=DEFAULT_WINDOW(引文校验依赖)
- test_finalize_allows_missing_control_manifest: 不传 --control-manifest 仍走完整三步且 post 的 control_manifest=None(下游读 sidecar)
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
HINT = "提示: 以上计数按入账初值处置, 改过处置后重跑 review.findings.counts 取最终五值写 trailer"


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


def _wire(monkeypatch, module, calls, post_rc=0, ingest_rc=0, counts_rc=0, ingest_exc=None):
    """把三个下游 cmd 全部替换成记录桩(raising=False: 未实现时 setup 不先炸, 红在行为上)。"""
    monkeypatch.setattr(module, "cmd_verify", _fake("post", calls, rc=post_rc), raising=False)
    monkeypatch.setattr(module, "cmd_ingest", _fake("ingest", calls, rc=ingest_rc, exc=ingest_exc), raising=False)
    monkeypatch.setattr(module, "cmd_counts", _fake("counts", calls, rc=counts_rc), raising=False)


def _argv(*extra):
    return ["finalize", "--control-manifest", _ANCHOR, *extra]


def test_post_nonzero_stops_chain(monkeypatch, capsys):
    """(1) post 非 0: 整链止步, ingest/counts 未被调用, 无提示行。"""
    m = _load_dispatch()
    calls = []
    _wire(monkeypatch, m, calls, post_rc=1)
    assert m.main(_argv()) == 1
    assert [name for name, _ in calls] == ["post"]
    assert HINT not in capsys.readouterr().out


def test_chain_order_and_namespace_payload(monkeypatch, capsys):
    """(2) post -> ingest -> counts 顺序正确, 三个 Namespace 字段落到下游。"""
    m = _load_dispatch()
    calls = []
    _wire(monkeypatch, m, calls)
    assert m.main(_argv("--batch", "abc123", "--root", "D:/repo")) == 0
    assert [name for name, _ in calls] == ["post", "ingest", "counts"]
    post_args, ingest_args, counts_args = (args for _, args in calls)
    assert post_args.phase == "post"
    assert post_args.control_manifest == _ANCHOR
    assert post_args.batch == "abc123"
    assert post_args.root == "D:/repo"
    assert ingest_args.batch == "abc123" and ingest_args.root == "D:/repo"
    assert ingest_args.file is None
    assert counts_args.batch == "abc123" and counts_args.root == "D:/repo"
    assert HINT in capsys.readouterr().out


def test_ingest_failure_stops_before_counts(monkeypatch):
    """(3) ingest 抛 SystemExit 或返回非 0: counts 不被调用, 退出码透传。"""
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
        assert [name for name, _ in calls] == ["post", "ingest"]


def test_counts_nonzero_propagates(monkeypatch, capsys):
    """(4) counts 非 0: 退出码透传, 无提示行。"""
    m = _load_dispatch()
    calls = []
    _wire(monkeypatch, m, calls, counts_rc=7)
    assert m.main(_argv()) == 7
    assert [name for name, _ in calls] == ["post", "ingest", "counts"]
    assert HINT not in capsys.readouterr().out


def test_rerun_three_times_calls_all_steps(monkeypatch, capsys):
    """(5) 幂等: 重跑三次都完整调用三步, 每次成功各打印一次提示行。"""
    m = _load_dispatch()
    calls = []
    _wire(monkeypatch, m, calls)
    for _ in range(3):
        assert m.main(_argv()) == 0
    assert [name for name, _ in calls] == ["post", "ingest", "counts"] * 3
    assert capsys.readouterr().out.count(HINT) == 3


def test_ingest_payload_carries_default_window(monkeypatch):
    """(7) ingest 载荷带 window=DEFAULT_WINDOW: cmd_ingest 引文校验依赖 args.window。"""
    m = _load_dispatch()
    calls = []
    _wire(monkeypatch, m, calls)
    assert m.main(_argv()) == 0
    ingest_args = next(args for name, args in calls if name == "ingest")
    assert ingest_args.window == m.DEFAULT_WINDOW


def test_finalize_allows_missing_control_manifest(monkeypatch, capsys):
    """(6) 签名: --control-manifest 可选(D5 缺省读 sidecar), 不传仍走完整三步, post 收到 None。"""
    m = _load_dispatch()
    calls = []
    _wire(monkeypatch, m, calls)
    assert m.main(["finalize"]) == 0
    assert [name for name, _ in calls] == ["post", "ingest", "counts"]
    post_args = next(args for name, args in calls if name == "post")
    assert post_args.control_manifest is None
