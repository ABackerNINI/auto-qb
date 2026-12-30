"""Pytest guard for the tracked test-selection map artifact (review F3).

The map is regenerated periodically; without this test only the manual
``collect_test_selection_map.py --check`` / ``--self-test`` would catch a bad
regeneration before commit. This test keeps the suite red on structural rot.

Scope is STRUCTURAL only. Per-test hash equality is NOT asserted: hash drift is
normal D9 behavior (``--check`` checks hashes; the consumer treats a mismatch as
"run that test"), so a hash assertion would go red on every test-file edit. Nor
do we assert base_commit exists as a git object: fresh clones may have GC'd the
old base, and the selector only needs it when computing a window (owned by
``--check``). Schema: see scripts/collect_test_selection_map.py.

## 测试计划
- test_tracked_test_selection_map_structure: 跟踪映射结构守卫 —— schema/条目数/足迹非空/
  路径存在/时间戳/base+hash 形态均成立; hash 相等与 base 对象存在刻意不查(D9 漂移 / GC
  由 --check 负责)
- test_webui_parity_tool_mapped_to_src_cpp_tool: src-cpp/tools 工具测试进入映射 ——
  test_webui_parity_tool 有条目且足迹含 src-cpp/tools/webui_snapshot_fixtures.py
  (issue 26-12-30-1607-test-webui-parity-tool-selection-map-missing 回归守阵)
"""
from __future__ import annotations

import re
import sys
from datetime import datetime
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]  # tests/unit/ -> repo root
sys.path.insert(0, str(REPO_ROOT / "scripts"))
import collect_test_selection_map as collector  # noqa: E402

# collector.utc_now() hardcodes this layout; there is no named format constant.
TS_FORMAT = "%Y-%m-%dT%H:%M:%SZ"
_EXPECTED_KEYS = {"platform_footprints", "platform_ts", "base_commit", "test_file_hash"}
# 足迹采集面(pyproject addopts 的 --cov 面): src/ 进覆盖率闸+足迹, src-cpp/tools/ 只进足迹.
_FOOTPRINT_PREFIXES = ("src/", "src-cpp/tools/")
_HEX40 = re.compile(r"[0-9a-f]{40}")
_HEX64 = re.compile(r"[0-9a-f]{64}")


def assert_map_structure(data: dict, repo_root: Path) -> None:
    """Assert only the structural invariants of a loaded map (no hash/git I/O)."""
    assert data.get("schema_version") == collector.SCHEMA_VERSION, "bad schema_version"
    entries = data.get("test_files")
    assert isinstance(entries, dict), "test_files must be a dict"
    assert len(entries) >= collector.MIN_MAP_ENTRIES, f"map too small: {len(entries)} entries"

    for tf, entry in entries.items():
        assert isinstance(entry, dict) and set(entry) == _EXPECTED_KEYS, (
            f"{tf}: unexpected entry keys: {sorted(entry) if isinstance(entry, dict) else entry!r}"
        )
        footprints = entry["platform_footprints"]
        stamps = entry["platform_ts"]
        assert isinstance(footprints, dict) and footprints, f"{tf}: empty platform_footprints"
        assert set(footprints) == set(stamps), (f"{tf}: platform mismatch: {sorted(footprints)} vs {sorted(stamps)}")

        for platform, footprint in footprints.items():
            assert isinstance(footprint, list) and footprint, f"{tf}[{platform}]: empty footprint"
            for src in footprint:
                assert isinstance(src, str) and src.startswith(_FOOTPRINT_PREFIXES) and "\\" not in src, (
                    f"{tf}[{platform}]: non-normalized measured path {src!r}"
                )
                assert (repo_root / src).is_file(), f"{tf}[{platform}]: missing on disk: {src}"

        for platform, ts in stamps.items():
            try:
                datetime.strptime(ts, TS_FORMAT)
            except (TypeError, ValueError):
                raise AssertionError(f"{tf}[{platform}]: invalid UTC timestamp {ts!r}")

        assert _HEX40.fullmatch(entry["base_commit"]), (f"{tf}: bad base_commit {entry['base_commit']!r}")
        assert _HEX64.fullmatch(entry["test_file_hash"]), (f"{tf}: bad test_file_hash {entry['test_file_hash']!r}")
        assert (repo_root / tf).is_file(), f"{tf}: test file missing on disk"


def test_tracked_test_selection_map_structure() -> None:
    """The committed map must remain structurally valid after each regeneration."""
    map_path = REPO_ROOT / collector.DEFAULT_MAP_PATH
    data, warning = collector.load_map(str(map_path))
    assert warning is None, f"{collector.DEFAULT_MAP_PATH}: {warning}"
    assert_map_structure(data, REPO_ROOT)


def test_webui_parity_tool_mapped_to_src_cpp_tool() -> None:
    """src-cpp/tools 工具测试必须进入映射并带工具文件足迹, 不再落到 no-footprint 全选.

    issue 26-12-30-1607-test-webui-parity-tool-selection-map-missing: 采集面加 src-cpp/tools
    (报告 omit 出覆盖率闸) 后, test_webui_parity_tool 应按 footprint 定向选择.
    """
    map_path = REPO_ROOT / collector.DEFAULT_MAP_PATH
    data, warning = collector.load_map(str(map_path))
    assert warning is None, f"{collector.DEFAULT_MAP_PATH}: {warning}"
    test_file = "tests/unit/test_webui_parity_tool.py"
    entry = data["test_files"].get(test_file)
    assert entry is not None, f"{test_file} 缺映射条目: 采集面未覆盖 src-cpp/tools 或 map 未重采"
    footprint = set()
    for files in entry["platform_footprints"].values():
        footprint.update(files)
    assert "src-cpp/tools/webui_snapshot_fixtures.py" in footprint, footprint
