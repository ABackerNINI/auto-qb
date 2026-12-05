r"""B0 / S0-fixture 守阵: 确定性生产形状夹具、载荷量具、改造前数字与做差预研。

计划 26-12-05-0050 §04 S0:
- 夹具只由合成词表 + 固定 seed 生成, 真实抓包仅用于标定三项统计目标;
- 三项统计(行均字节、组键规范 JSON 分位、每拍变更行比例)与标定目标相差两成以内;
- 载荷量具同时给紧凑 JSON 与 gzip 字节数;
- 改造前数字(种子页 74.5 KB / 9.7 KB, 辅种页 287.6 KB / 34.2 KB)入守卫;
- 全量重建后逐行做差按 3000 / 5000 档实测, 不硬编码臆测阈值。

隐私: 本测试不读取 Z:\ 或任何私有目录。真实抓包在本机不可用, 入库前的
零命中比对无法执行, 报告为 BLOCKED; 合成词表的 allowlist 与结构断言
提供不引用真实取值的确定性保证。

## 测试计划(每个测试函数一条)

- test_fixture_is_deterministic_and_committed_copy_matches: 固定 seed 可复现, 进仓副本与现算逐字节一致
- test_fixture_shape_and_three_calibrated_statistics: 311/211/93 形状与三项统计(行均、组键分位、变更比例)两成以内
- test_synthetic_vocabulary_self_proof_has_no_private_samples: 词表硬编码 allowlist, 夹具每个字符串都是合成派生
- test_zero_hit_comparison_before_ingest_is_blocked: 入库前零命中比对 BLOCKED skip 守阵
  取值面=标题/路径/站点名/info hash/标签/分类, 私有目录禁读
- test_payload_measure_tool_reports_compact_and_gzip_bytes: 量具给紧凑 JSON 与 mtime=0 gzip 字节数
- test_pre_overhaul_baseline_guard: 改造前种子页与辅种页数字按计划 §02 钉死, 对照报告含夹具实测
- test_diff_cost_prestudy: 全量重建后逐行做差 3000/5000 档 median-of-5 实测, 不硬编码阈值
"""
from __future__ import annotations

import math

import pytest

from state_delivery_fixture_lib import (
    FIELD_NAMES,
    PRE_OVERHAUL_BASELINE,
    SYNTHETIC_VOCAB,
    TARGETS,
    assert_synthetic_only,
    baseline_report,
    build_fixture,
    change_ratio_stats,
    compact_json,
    gzip_bytes,
    gzip_payload,
    key_bytes_stats,
    load_fixture,
    measure_diff_cost,
    measure_payload,
    row_bytes_stats,
)

_EXPECTED_VOCAB = tuple(
    "alpha bravo charlie delta echo foxtrot golf hotel india juliet kilo lima mike november "
    "oscar papa quebec romeo sierra tango uniform victor whiskey xray yankee zulu".split()
)


def _within(actual: float, target: float, tolerance: float = 0.2) -> bool:
    return abs(actual - target) <= tolerance * target


def test_fixture_is_deterministic_and_committed_copy_matches():
    """生成器固定 seed 可复现, 进仓副本与现算逐字节一致。"""
    built = build_fixture()
    loaded = load_fixture()
    assert built == loaded
    assert compact_json(built) == compact_json(loaded)


def test_fixture_shape_and_three_calibrated_statistics():
    """311 种子 / 211 组 / 93 字段, 三项统计与抓包标定目标相差两成以内。"""
    fixture = load_fixture()
    assert len(fixture["seeds"]) == TARGETS["seed_count"]
    assert len(fixture["groups"]) == TARGETS["group_count"]
    assert all(set(row) == set(FIELD_NAMES) and len(row) == TARGETS["field_count"] for row in fixture["seeds"])

    rows = row_bytes_stats(fixture)
    keys = key_bytes_stats(fixture)
    changes = change_ratio_stats(fixture)
    assert _within(rows["mean"], TARGETS["row_bytes"]), rows
    assert _within(keys["median"], TARGETS["key_json_median_bytes"]), keys
    assert _within(keys["max"], TARGETS["key_json_max_bytes"]), keys
    assert _within(changes["seed_page"], TARGETS["change_ratio"]), changes
    assert _within(changes["group_page"], TARGETS["change_ratio"]), changes
    assert _within(changes["mean"], TARGETS["change_ratio"]), changes


def test_synthetic_vocabulary_self_proof_has_no_private_samples():
    """词表是硬编码 ASCII allowlist, 夹具每个字符串都出自合成来源或其确定性派生。"""
    assert SYNTHETIC_VOCAB == _EXPECTED_VOCAB
    assert all(word.isascii() and word.islower() and word.isalpha() for word in SYNTHETIC_VOCAB)
    assert len(set(SYNTHETIC_VOCAB)) == len(SYNTHETIC_VOCAB)
    fixture = load_fixture()
    assert fixture["_meta"]["vocab"] == list(SYNTHETIC_VOCAB)
    assert_synthetic_only(fixture)


@pytest.mark.skip(reason=("BLOCKED: 真实抓包在私有目录, 隐私红线禁读; "
                          "入库前零命中比对取值面=标题/路径/站点名/info hash/标签/分类; "
                          "S0 验收判据待解禁后补实"), )
def test_zero_hit_comparison_before_ingest_is_blocked():
    """S0 入库前零命中比对守阵: 私有目录禁读, 以 skip 固化 BLOCKED 状态与取值面。"""
    pytest.fail("BLOCKED 判据未执行; 禁止把占位测试当已覆盖")


def test_payload_measure_tool_reports_compact_and_gzip_bytes():
    """量具口径钉死: 紧凑 JSON 无空白, gzip 用 mtime=0 保证同输入同输出。"""
    obj = {"name": "syn-" + "x" * 120, "n": 7}
    data = compact_json(obj)
    assert data == b'{"name":"syn-' + b"x" * 120 + b'","n":7}'
    measured = measure_payload(obj)
    assert measured["compact_bytes"] == len(data)
    assert measured["gzip_bytes"] == gzip_bytes(data)
    assert gzip_payload(data)[4:8] == bytes(4)
    assert measured["gzip_bytes"] < measured["compact_bytes"]


def test_pre_overhaul_baseline_guard():
    """改造前数字按计划 §02 编码试算表钉死, 对照报告同时给出夹具同规模实测。"""
    assert PRE_OVERHAUL_BASELINE["seed_delta_kb"] == 74.5
    assert PRE_OVERHAUL_BASELINE["seed_delta_gzip_kb"] == 9.7
    assert PRE_OVERHAUL_BASELINE["group_delta_kb"] == 287.6
    assert PRE_OVERHAUL_BASELINE["group_delta_gzip_kb"] == 34.2
    report = baseline_report(load_fixture())
    assert report["baseline"] == PRE_OVERHAUL_BASELINE
    for page in ("seed_delta", "group_delta"):
        sizes = report["fixture_current_shape"][page]
        assert sizes["compact_bytes"] > 0 and sizes["gzip_bytes"] > 0
        assert sizes["gzip_bytes"] < sizes["compact_bytes"]


def test_diff_cost_prestudy(capsys):
    """全量重建后逐行做差: 3000 / 5000 档 median-of-5 实测, 不设臆测阈值。

    计法(可复现):
    - 每档用 seed = GENERATOR_SEED + n 构 n 行 93 字段合成行;
    - 确定性选中约 10% 行, 只改 uploaded 一个字段;
    - 逐字段比较新旧行, 计时包住整段比较, median-of-5 抗单次毛刺;
    - 输出 median_ms 与 per_row_us, 用 -rP 从 PASSES 段抓 [state-diff-prestudy] 行;
    - 阈值不在代码里硬编码: 本步只留实测口径, 是否设门槛由 S4a 用实测分布拍板。
    """
    results = [measure_diff_cost(3000), measure_diff_cost(5000)]
    for result, n in zip(results, (3000, 5000)):
        assert result["n"] == n
        assert math.isfinite(result["median_ms"]) and result["median_ms"] > 0
        assert math.isfinite(result["per_row_us"]) and result["per_row_us"] > 0
        assert result["changed_fields"] == int(n * 0.10)
    capsys.readouterr()
    for result in results:
        print(
            f"[state-diff-prestudy] n={result['n']} median-of-5={result['median_ms']:.3f}ms "
            f"per_row={result['per_row_us']:.3f}us changed_fields={result['changed_fields']}"
        )
