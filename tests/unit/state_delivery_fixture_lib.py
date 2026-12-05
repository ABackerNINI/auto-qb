r"""B0 / S0-fixture: 生产形状夹具的确定性生成器、载荷量具与对照守卫。

设计约束(计划 26-12-05-0050 §04 S0 / §07 隐私红线):

1. 夹具全部由固定 seed 与合成词表生成, 不引用任何真实抓包取值;
   真实抓包只用于标定统计目标(311 种子 / 211 组 / 93 字段 / 行均 2.3 KB /
   组键规范 JSON 中位 2.5 KB 最长 49 KB / 每拍约 10% 行变化)。
2. 合成词表是硬编码 ASCII allowlist; 测试对整份夹具做结构断言, 任何
   非合成来源的字符串都会被拒。测试不能、也不会读取 Z:\ 下的私有目录。
3. 本模块只服务于测试, 不 import src, 不改生产代码。
4. gzip 量具用 mtime=0, 保证同输入同输出, 便于进仓守阵。

所有 KB 按 1024 字节计。改造前数字来自计划 §02 编码试算表:
种子页 delta 74.5 KB / gzip 9.7 KB, 辅种页 287.6 KB / gzip 34.2 KB。
"""
from __future__ import annotations

import base64
import gzip
import hashlib
import json
import random
import re
import statistics
import time
from pathlib import Path
from typing import Any, Dict, Iterable, List, Sequence, Tuple

FIXTURE_PATH = Path(__file__).parent / "fixtures" / "state_delivery_fixture.json"
GENERATOR_VERSION = "s0-v1"
GENERATOR_SEED = 20261205
KB = 1024

# 生产行字段集: 与 views_row.py 的 _member_view/_seed_view 与 views.py 的
# hr_view_fields 共 72 + 21 = 93 个键逐字一致。字段名是 schema, 不是私有取值。
FIELD_NAMES: Tuple[str, ...] = (
    "hash",
    "name",
    "site",
    "state",
    "kind",
    "error_reason",
    "site_alert",
    "site_alert_msg",
    "site_provisional",
    "dlspeed",
    "upspeed",
    "uploaded",
    "size",
    "save_path",
    "relocate",
    "tags",
    "category",
    "progress",
    "seeding_time",
    "ratio",
    "added_on",
    "eta",
    "downloaded",
    "amount_left",
    "last_activity",
    "time_active",
    "completion_on",
    "availability",
    "dl_limit",
    "up_limit",
    "tracker",
    "infohash_v1",
    "infohash_v2",
    "seen_complete",
    "num_seeds",
    "num_leechs",
    "num_complete",
    "num_incomplete",
    "occ_key",
    "total_size",
    "max_ratio",
    "max_seeding_time",
    "max_inactive_seeding_time",
    "trackers_count",
    "seq_dl",
    "f_l_piece_prio",
    "auto_tmm",
    "force_start",
    "super_seeding",
    "priority",
    "private",
    "comment",
    "created_by",
    "creation_date",
    "has_metadata",
    "piece_size",
    "pieces_have",
    "pieces_num",
    "total_wasted",
    "connections_count",
    "connections_limit",
    "reannounce",
    "reannounce_in",
    "has_tracker_error",
    "has_tracker_warning",
    "has_other_announce_error",
    "content_path",
    "download_path",
    "root_path",
    "popularity",
    "downloaded_session",
    "uploaded_session",
    "hr_tag",
    "hr_tag_done",
    "hr_category",
    "hr_category_done",
    "hr_triggered",
    "hr_satisfied",
    "hr_excluded",
    "hr_excluded_by",
    "hr_req_time",
    "hr_req_ratio",
    "hr_state",
    "hr_state_text",
    "hr_reason",
    "hr_safety",
    "hr_safety_text",
    "hr_safety_src",
    "hr_site_lane",
    "hr_site_need",
    "hr_site_remain",
    "hr_site_ratio",
    "hr_site_dl",
)

# 合成词表: 硬编码 allowlist。任何真实标题/路径/站点名/标签/分类都不在其中。
# 全部小写 ASCII, 便于测试对整份夹具做纯 ASCII 与前缀结构断言。
SYNTHETIC_VOCAB: Tuple[str, ...] = (
    "alpha",
    "bravo",
    "charlie",
    "delta",
    "echo",
    "foxtrot",
    "golf",
    "hotel",
    "india",
    "juliet",
    "kilo",
    "lima",
    "mike",
    "november",
    "oscar",
    "papa",
    "quebec",
    "romeo",
    "sierra",
    "tango",
    "uniform",
    "victor",
    "whiskey",
    "xray",
    "yankee",
    "zulu",
)

_ALLOWED_ENUMS = frozenset(
    {
        "downloading",
        "seeding",
        "paused",
        "stalled",
        "queued",
        "checking",
        "unknown",
        "movie",
        "series",
        "syn-tag-a",
        "syn-tag-b",
        "syn-tag-c",
        "syn-cat-a",
        "syn-cat-b",
        "syn-cat-c",
        "hr",
        "verified_non_hr",
        "exempt",
        "danger",
        "failed",
        "safe",
        "warning",
        "none",
        "tag",
        "tag+category",
        "syn-hr-tag",
        "syn-hr-cat",
        "syn-reason",
        "syn-state-text",
        "syn-safety-text",
        "syn-site-lane",
        "",
    }
)

_STRUCTURED_STRING_RE = re.compile(
    r"^(?:[0-9a-f]{32,40}|syn-[a-z0-9-]+|/synthetic/[a-z0-9/_.+-]*|https://synthetic-[a-z0-9.-]+/announce)$"
)

TARGETS = {
    "seed_count": 311,
    "group_count": 211,
    "field_count": 93,
    "row_bytes": 2.3 * KB,
    "key_json_median_bytes": 2.5 * KB,
    "key_json_max_bytes": 49 * KB,
    "change_ratio": 0.10,
    "seed_changed_rows": 32,
    "group_changed_groups": 26,
    "group_changed_seeds": 26,
}

PRE_OVERHAUL_BASELINE = {
    "seed_delta_kb": 74.5,
    "seed_delta_gzip_kb": 9.7,
    "group_delta_kb": 287.6,
    "group_delta_gzip_kb": 34.2,
    "source": "plan 26-12-05-0050 section 02 encoding trial table",
}

# 组键规模分布: 207 个常规组(8..27 个文件, 中位约 17), 4 个离群组制造长尾。
# 这样中位落在 2.5 KB, 最长落在 49 KB 附近, 且前 26 大组的均值接近抓包里
# 被选入 delta 的大组口径。索引与计数全部写死, 不依赖运行时随机。
_OUTLIER_FILE_COUNTS = {7: 120, 53: 180, 128: 260, 199: 350}


def _bias_free_hex(label: str, size: int = 20) -> str:
    """由合成标签派生的 hex, 与任何真实 info hash 无数据来源关系。"""
    return hashlib.blake2b(("synthetic:" + label).encode("ascii"), digest_size=size).hexdigest()


def _tokens(rng: random.Random, n: int) -> List[str]:
    return [rng.choice(SYNTHETIC_VOCAB) for _ in range(n)]


def _title(rng: random.Random) -> str:
    return "-".join(_tokens(rng, 4))


def _file_path(rng: random.Random, index: int, group_index: int) -> str:
    """合成文件路径: 只由 allowlist 词与合成标记拼成, 长度对齐生产长尾。"""
    head = "/".join(_tokens(rng, 5))
    tail = "-".join(_tokens(rng, 3))
    season = 1 + (group_index % 12)
    episode = 1 + (index % 240)
    return (
        f"/synthetic/archive/{head}/{'-'.join(_tokens(rng, 5))}_S{season:02d}E{episode:03d}_"
        f"{tail}_syn-{rng.choice(SYNTHETIC_VOCAB)}_1080p_h264_aac.mkv"
    )


def _group_path(rng: random.Random, group_index: int) -> str:
    return f"/synthetic/library/{'/'.join(_tokens(rng, 3))}/group-{group_index:04d}"


def _row_value(field: str, rng: random.Random, index: int) -> Any:
    """按字段语义生成合成值: 字符串长度分布刻意贴近生产行, 以钉住行均 2.3 KB。"""
    if field == "hash":
        return _bias_free_hex(f"seed-{index}")
    if field in ("infohash_v1", "infohash_v2"):
        return _bias_free_hex(f"{field}-{index}")
    if field == "occ_key":
        return _bias_free_hex(f"occ-{index % 211}", 16)
    if field == "name":
        return f"syn-{'-'.join(_tokens(rng, 3))}-{index:04d}"
    if field == "site":
        return f"syn-site-{rng.choice(SYNTHETIC_VOCAB)}"
    if field in ("state", "kind"):
        return rng.choice(["downloading", "seeding", "paused", "stalled", "queued", "checking", "unknown"])
    if field == "error_reason":
        return f"syn-reason-{'-'.join(_tokens(rng, 3))}" if rng.random() < 0.3 else ""
    if field == "site_alert":
        return rng.choice(["", "", "", "no_site_conf", "tracker_error"])
    if field == "site_alert_msg":
        return f"syn-alert-{'-'.join(_tokens(rng, 3))}" if rng.random() < 0.2 else ""
    if field == "site_provisional":
        return rng.random() < 0.1
    if field in ("tags", ):
        return sorted({f"syn-tag-{t}" for t in _tokens(rng, rng.randint(1, 2))})
    if field == "category":
        return rng.choice(["syn-cat-a", "syn-cat-b", "syn-cat-c", ""])
    if field == "relocate":
        return None if rng.random() < 0.7 else {"syn-job": f"syn-{index:04d}"}
    if field in ("save_path", "content_path", "download_path", "root_path"):
        return f"/synthetic/{field}/{rng.choice(SYNTHETIC_VOCAB)}_{index:04d}"
    if field == "tracker":
        return f"https://synthetic-{rng.choice(SYNTHETIC_VOCAB)}.invalid/announce"
    if field == "comment":
        return f"syn-comment-{'-'.join(_tokens(rng, 4))}"
    if field == "created_by":
        return f"syn-client-{rng.choice(SYNTHETIC_VOCAB)}"
    if field in ("hr_tag_done", "hr_category_done", "hr_safety_src"):
        return "syn-hr-done"
    if field == "pieces_have":
        raw = base64.b64encode(bytes(rng.randrange(256) for _ in range(50))).decode("ascii")
        return "syn-b64-" + raw
    if field in (
        "hr_tag", "hr_tag_done", "hr_category", "hr_category_done", "hr_reason", "hr_state_text", "hr_safety_text",
        "hr_site_lane"
    ):
        return rng.choice(
            ["syn-hr-tag", "syn-hr-cat", "syn-reason", "syn-state-text", "syn-safety-text", "syn-site-lane", ""]
        )
    if field in ("hr_excluded_by", ):
        return rng.choice(["", "tag", "category", "tag+category"])
    if field in ("hr_state", "hr_safety"):
        return rng.choice(["hr", "verified_non_hr", "unknown", "exempt", "danger", "failed", "safe", "warning", "none"])
    if field in (
        "private", "has_metadata", "seq_dl", "f_l_piece_prio", "auto_tmm", "force_start", "super_seeding",
        "hr_triggered", "hr_satisfied", "hr_excluded", "has_tracker_error", "has_tracker_warning",
        "has_other_announce_error", "seen_complete", "site_provisional"
    ):
        return rng.random() < 0.5
    if field in ("progress", "ratio", "availability", "max_ratio", "popularity", "hr_site_ratio"):
        return round(rng.random(), 4)
    if field == "hr_site_ratio":
        return round(rng.random() * 5, 3)
    if field in (
        "dlspeed", "upspeed", "uploaded", "size", "downloaded", "amount_left", "time_active", "completion_on",
        "seen_complete", "total_size", "added_on", "last_activity", "eta", "seeding_time", "max_seeding_time",
        "max_inactive_seeding_time", "piece_size", "pieces_num", "total_wasted", "connections_count",
        "connections_limit", "reannounce_in", "hr_req_time", "hr_site_need", "hr_site_remain", "hr_site_dl",
        "downloaded_session", "uploaded_session", "num_seeds", "num_leechs", "num_complete", "num_incomplete",
        "trackers_count"
    ):
        return rng.randrange(0, 1 << 24)
    if field == "hr_req_ratio":
        return rng.choice([0, 1, 2])
    if field in ("dl_limit", "up_limit", "connections_limit", "priority"):
        return rng.randrange(0, 1 << 20)
    return f"syn-{field}-{index:04d}"


def _build_seed_rows(rng: random.Random) -> List[dict]:
    rows: List[dict] = []
    for i in range(TARGETS["seed_count"]):
        row = {field: _row_value(field, rng, i) for field in FIELD_NAMES}
        assert set(row) == set(FIELD_NAMES) and len(row) == TARGETS["field_count"]
        rows.append(row)
    return rows


def canonical_key_json(key: Sequence[Any]) -> str:
    """与计划 §03 定版口径一致: json.dumps(list(key), ensure_ascii=False)。"""
    return json.dumps(list(key), ensure_ascii=False)


def encoded_group_key(key: Sequence[Any]) -> str:
    """当前生产形状组行 key: base64url(canonical JSON)。只用于载荷量测。"""
    return base64.urlsafe_b64encode(canonical_key_json(key).encode("utf-8")).decode("ascii")


def _build_groups(rng: random.Random) -> List[dict]:
    groups: List[dict] = []
    for i in range(TARGETS["group_count"]):
        n_files = _OUTLIER_FILE_COUNTS.get(i, 8 + ((i * 7) % 20))
        path = _group_path(rng, i)
        key = (path, tuple(_file_path(rng, j, i) for j in range(n_files)))
        members = [_bias_free_hex(f"seed-{j}") for j in range(i, TARGETS["seed_count"], TARGETS["group_count"])]
        groups.append(
            {
                "key": [key[0], list(key[1])],
                "name": f"syn-{_title(rng)}",
                "count": len(members),
                "size": rng.randrange(1 << 30, 1 << 34),
                "total_size": rng.randrange(1 << 34, 1 << 38),
                "uploaded": rng.randrange(0, 1 << 42),
                "added_on": rng.randrange(1_600_000_000, 1_800_000_000),
                "members": members,
            }
        )
    return groups


def _pick_changes(rng: random.Random, total: int, count: int) -> List[int]:
    return sorted(rng.sample(range(total), count))


def build_fixture() -> dict:
    """确定性构建整份夹具; 同一 seed 与版本下每次调用产出逐字节相同对象。"""
    rng = random.Random(GENERATOR_SEED)
    seeds = _build_seed_rows(rng)
    groups = _build_groups(rng)
    seed_rng = random.Random(GENERATOR_SEED + 1)
    group_rng = random.Random(GENERATOR_SEED + 2)
    ticks: List[dict] = []
    for _ in range(12):
        seed_idx = _pick_changes(seed_rng, len(seeds), TARGETS["seed_changed_rows"])
        group_idx = _pick_changes(group_rng, len(groups), TARGETS["group_changed_groups"])
        paired_seed_idx = _pick_changes(group_rng, len(seeds), TARGETS["group_changed_seeds"])
        ticks.append(
            {
                "seed_page": {
                    "changed_seed_indices": seed_idx
                },
                "group_page": {
                    "changed_group_indices": group_idx,
                    "changed_seed_indices": paired_seed_idx,
                },
            }
        )
    return {
        "_meta":
            {
                "generator_version": GENERATOR_VERSION,
                "generator_seed": GENERATOR_SEED,
                "vocab": list(SYNTHETIC_VOCAB),
                "policy": "synthetic vocabulary only; no capture values; capture used for shape calibration only",
                "kb_unit": KB,
            },
        "seeds": seeds,
        "groups": groups,
        "ticks": ticks,
    }


def load_fixture() -> dict:
    return json.loads(FIXTURE_PATH.read_text(encoding="utf-8"))


def write_fixture() -> Path:
    payload = json.dumps(build_fixture(), ensure_ascii=False, separators=(",", ":"), indent=None)
    FIXTURE_PATH.write_text(payload + "\n", encoding="utf-8", newline="\n")
    return FIXTURE_PATH


def compact_json(obj: Any) -> bytes:
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":")).encode("utf-8")


def gzip_payload(data: bytes) -> bytes:
    """mtime=0 使 gzip 输出可复现; 同输入恒同字节序列。"""
    return gzip.compress(data, compresslevel=9, mtime=0)


def gzip_bytes(data: bytes) -> int:
    """gzip 载荷字节数; 口径由 gzip_payload 钉死。"""
    return len(gzip_payload(data))


def measure_payload(obj: Any) -> Dict[str, int]:
    """载荷量具: 返回紧凑 JSON 字节数与 gzip 字节数。"""
    data = compact_json(obj)
    return {"compact_bytes": len(data), "gzip_bytes": gzip_bytes(data)}


def seed_delta_payload(fixture: dict, tick_index: int = 0) -> List[dict]:
    """改造前种子页同规模 delta: 32 个整行重发。"""
    idx = fixture["ticks"][tick_index]["seed_page"]["changed_seed_indices"]
    return [fixture["seeds"][i] for i in idx]


def group_delta_payload(fixture: dict, tick_index: int = 0) -> List[dict]:
    """改造前辅种页同规模 delta: 26 个组行(带长 key) + 26 个种子行。"""
    tick = fixture["ticks"][tick_index]["group_page"]
    out: List[dict] = []
    for i in tick["changed_group_indices"]:
        group = fixture["groups"][i]
        out.append({**{k: v for k, v in group.items() if k != "key"}, "key": encoded_group_key(group["key"])})
    out.extend(fixture["seeds"][i] for i in tick["changed_seed_indices"])
    return out


def row_bytes_stats(fixture: dict) -> Dict[str, float]:
    sizes = [len(compact_json(row)) for row in fixture["seeds"]]
    return {"count": len(sizes), "mean": statistics.mean(sizes), "min": min(sizes), "max": max(sizes)}


def key_bytes_stats(fixture: dict) -> Dict[str, float]:
    sizes = sorted(len(canonical_key_json(g["key"]).encode("utf-8")) for g in fixture["groups"])
    mid = len(sizes) // 2
    median = float(sizes[mid]) if len(sizes) % 2 else (sizes[mid - 1] + sizes[mid]) / 2
    return {"count": len(sizes), "median": median, "max": float(sizes[-1]), "min": float(sizes[0])}


def change_ratio_stats(fixture: dict) -> Dict[str, float]:
    ratios = []
    for tick in fixture["ticks"]:
        seed_ratio = len(tick["seed_page"]["changed_seed_indices"]) / len(fixture["seeds"])
        group_page = tick["group_page"]
        page_ratio = (len(group_page["changed_group_indices"]) +
                      len(group_page["changed_seed_indices"])) / (len(fixture["groups"]) + len(fixture["seeds"]))
        ratios.extend([seed_ratio, page_ratio])
    return {"seed_page": ratios[0], "group_page": ratios[1], "mean": statistics.mean(ratios)}


def _iter_strings(obj: Any) -> Iterable[str]:
    if isinstance(obj, str):
        yield obj
    elif isinstance(obj, dict):
        for key, value in obj.items():
            yield from _iter_strings(key)
            yield from _iter_strings(value)
    elif isinstance(obj, (list, tuple)):
        for value in obj:
            yield from _iter_strings(value)


def assert_synthetic_only(fixture: dict) -> None:
    """结构性隐私守卫: 夹具里每个字符串都必须出自合成 allowlist 或其确定性派生。"""
    allowed_prefixes = ("syn-", "/synthetic/", "https://synthetic-", "generator_", "s0-v1", "synthetic")
    for text in _iter_strings(fixture):
        assert text.isascii(), "fixture contains non-ASCII text"
        if text in _ALLOWED_ENUMS or text in SYNTHETIC_VOCAB:
            continue
        if text.startswith(allowed_prefixes):
            continue
        if _STRUCTURED_STRING_RE.match(text):
            continue
        if re.match(r"^[a-z_][a-z0-9_]*$", text) and len(text) <= 40:
            continue
        raise AssertionError(f"unexpected non-synthetic string in fixture: {text[:80]}")


def _diff_rows(old: List[dict], new: List[dict]) -> int:
    """全量重建后的逐行做差: 返回变化字段总数, 口径对齐 _merge_rows 的逐字段比较。"""
    changed = 0
    for a, b in zip(old, new):
        for field in a:
            if a[field] != b[field]:
                changed += 1
    return changed


def _median_ms(fn, repeats: int) -> float:
    samples: List[float] = []
    for _ in range(repeats):
        start = time.perf_counter()
        fn()
        samples.append((time.perf_counter() - start) * 1000)
    return statistics.median(samples)


def measure_diff_cost(n: int, repeats: int = 5, change_ratio: float = 0.10) -> Dict[str, float]:
    """可复现的做差预研量具: 构造 n 行, 改动约 10% 行, 全量重建后逐字段做差。

    返回 median_ms(median-of-5) 与 per_row_us, 不在代码里硬编码耗时阈值;
    重跑方式见 test_state_delivery_fixture.py::test_diff_cost_prestudy。
    """
    rng = random.Random(GENERATOR_SEED + n)
    old = [{field: _row_value(field, rng, i) for field in FIELD_NAMES} for i in range(n)]
    changed_idx = set(rng.sample(range(n), max(1, int(n * change_ratio))))
    new = [dict(row) for row in old]
    for i in changed_idx:
        new[i]["uploaded"] = -1
    total = 0

    def run() -> None:
        nonlocal total
        total = _diff_rows(old, new)

    elapsed = _median_ms(run, repeats)
    return {"n": n, "median_ms": elapsed, "per_row_us": elapsed * 1000 / n, "changed_fields": total}


def baseline_report(fixture: dict) -> Dict[str, Any]:
    """对照报告: 钉住改造前数字, 同时给出夹具在当前整行形状下的同规模实测。"""
    return {
        "baseline": dict(PRE_OVERHAUL_BASELINE),
        "fixture_current_shape":
            {
                "seed_delta": measure_payload(seed_delta_payload(fixture)),
                "group_delta": measure_payload(group_delta_payload(fixture)),
            },
    }
