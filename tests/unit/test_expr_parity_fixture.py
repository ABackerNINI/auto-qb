"""C++ / Python 规则表达式对拍夹具的 Python 侧守阵。

夹具 src-cpp/tests/fixtures/expr_parity/cases.json 由两侧共用：
本测试用真实 TorrentRecord 的 HR 判据 + Python compile_expr / validate / evaluate
逐条求值并与 expected 对拍；C++ test_rules 用 contracts::expr + RuleEngine 对拍。
任一侧语义漂移（含排除表短路）都会让其中一侧失败。

## 测试计划(每个测试函数一条)
- test_fixture_cases_match_python_expr_engine: 夹具所有表达式在 Python 语义下与 expected 一致
"""
from __future__ import annotations

import dataclasses
import json
from pathlib import Path
from types import SimpleNamespace

from auto_qb.config.models import HRRule, TrackerConfig
from auto_qb.rules.expr import compile_expr, evaluate, validate
from auto_qb.torrents.record import TorrentRecord

_FIXTURE = (Path(__file__).resolve().parents[2] / "src-cpp" / "tests" / "fixtures" / "expr_parity" / "cases.json")
_RECORD_FIELDS = frozenset(f.name for f in dataclasses.fields(TorrentRecord))


def _make_torrent(raw: dict, tracker_conf: TrackerConfig) -> TorrentRecord:
    return TorrentRecord(**{k: v for k, v in raw.items() if k in _RECORD_FIELDS}, tracker_conf=tracker_conf)


def test_fixture_cases_match_python_expr_engine():
    data = json.loads(_FIXTURE.read_text(encoding="utf-8"))
    hr_raw = data["tracker"]["hr"]
    hr = HRRule(
        required_seeding_time=hr_raw["required_seeding_time"],
        required_share_ratio=hr_raw["required_share_ratio"],
        condition=tuple(hr_raw["condition"]),
        exclude_tags=list(hr_raw.get("exclude_tags", [])),
        exclude_categories=list(hr_raw.get("exclude_categories", [])),
    )
    tracker_conf = TrackerConfig(
        name=data["tracker"]["name"],
        domains=data["tracker"]["domains"],
        groups=data["tracker"]["groups"],
        hr=hr,
    )
    torrent = _make_torrent(data["torrent"], tracker_conf)
    ctx = SimpleNamespace(
        torrent=torrent,
        config=SimpleNamespace(trackers=[tracker_conf]),
        manager=SimpleNamespace(store=SimpleNamespace(by_hash={torrent.hash: torrent})),
        client=None,
    )
    assert data["cases"], "对拍夹具不能为空"
    for case in data["cases"]:
        text = case["expr"]
        compiled = compile_expr(text)
        validate(compiled.root)
        actual = evaluate(compiled.root, ctx)
        assert actual is case["expected"], f"expr={text!r}: 期望 {case['expected']}, 得到 {actual}"

    excluded = _make_torrent(data["excluded_torrent"], tracker_conf)
    excluded_ctx = SimpleNamespace(
        torrent=excluded,
        config=ctx.config,
        manager=SimpleNamespace(store=SimpleNamespace(by_hash={excluded.hash: excluded})),
        client=None,
    )
    assert data.get("excluded_cases"), "排除表对拍用例不能为空"
    for case in data["excluded_cases"]:
        text = case["expr"]
        compiled = compile_expr(text)
        validate(compiled.root)
        actual = evaluate(compiled.root, excluded_ctx)
        assert actual is case["expected"], f"excluded expr={text!r}: 期望 {case['expected']}, 得到 {actual}"
