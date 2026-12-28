"""C++ 单测临时目录隔离守阵(issue 26-12-27-0959)。

C++ 单测不得自行调用 std::filesystem::temp_directory_path() 拼固定路径:
同机多克隆并行跑 ctest 时会互删状态。所有临时目录统一走
src-cpp/tests/test_framework.hpp 的 make_temp_dir / ScopedTempDir,
后者把进程号、进程内单调序列、时钟与随机数混进目录名。

## 测试计划
- test_cpp_unit_temp_dir_single_source: src-cpp/tests 下仅 test_framework.hpp 允许调用 temp_directory_path
- test_temp_dir_helper_cross_process_uniqueness: 唯一助手须含 pid/序列/时钟/随机成分且 RAII 清理, 防止退化成固定名
- test_scan_catches_fixed_temp_dir_regression: 合成源红验 —— 用例直接拼 temp_directory_path 即被点名, 框架路径豁免
- test_cpp_and_gtm_temp_dir_helpers_honor_lane_env: 两侧 C++ 助手均取 temp_directory_path(),
  且 cpp.test/gtm-cpp.test 经 _test_lanes.py exec 注入 TMPDIR/TEMP/TMP 到各自 lane
"""
from __future__ import annotations

import re
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
CPP_TESTS = REPO / "src-cpp" / "tests"
FRAMEWORK = CPP_TESTS / "test_framework.hpp"
_TEMP_DIR_CALL = re.compile(r"temp_directory_path\s*\(")


def scan_cpp_temp_dirs(root: Path = CPP_TESTS, allowed: Path = FRAMEWORK) -> list[str]:
    """返回 root 下绕过框架助手、直接取系统临时目录的 C++ 源码路径。"""
    allowed_resolved = allowed.resolve()
    offenders: list[str] = []
    for path in sorted(root.rglob("*")):
        if path.suffix not in (".cpp", ".hpp"):
            continue
        if path.resolve() == allowed_resolved:
            continue
        if _TEMP_DIR_CALL.search(path.read_text(encoding="utf-8", errors="ignore")):
            offenders.append(str(path))
    return offenders


def test_cpp_unit_temp_dir_single_source():
    assert FRAMEWORK.is_file(), f"missing temp dir helper: {FRAMEWORK}"
    offenders = scan_cpp_temp_dirs()
    assert not offenders, (
        "C++ 单测不得直接调用 temp_directory_path() 拼固定目录, "
        "请改用 auto_qb::test::make_temp_dir / ScopedTempDir: " + ", ".join(offenders)
    )


def test_temp_dir_helper_cross_process_uniqueness():
    src = FRAMEWORK.read_text(encoding="utf-8")
    for token in (
        "current_process_id", "sequence", "steady_clock", "random_device", "create_directory", "0700",
        "class ScopedTempDir", "TempDirRegistry", "remove_all"
    ):
        assert token in src, f"test_framework.hpp missing {token!r}; temp dirs may collide across processes"


def test_scan_catches_fixed_temp_dir_regression(tmp_path):
    bad = tmp_path / "test_fixed.cpp"
    bad.write_text(
        '#include <filesystem>\n'
        'auto p = std::filesystem::temp_directory_path() / "auto_qb_fixed";\n',
        encoding="utf-8",
    )
    good = tmp_path / "test_isolated.cpp"
    good.write_text('auto p = auto_qb::test::make_temp_dir("auto_qb_isolated");\n', encoding="utf-8")
    allowed = tmp_path / "test_framework.hpp"
    allowed.write_text('auto p = std::filesystem::temp_directory_path() / name;\n', encoding="utf-8")
    assert scan_cpp_temp_dirs(tmp_path, allowed) == [str(bad)]


def test_cpp_and_gtm_temp_dir_helpers_honor_lane_env():
    """C++ temp_directory_path() 认 TMP/TEMP/TMPDIR; 两入口须把它们指向本仓 lane, 不落系统 temp。"""
    import sys

    sys.path.insert(0, str(REPO / "scripts"))
    import _test_lanes as lanes

    gtm_helper = REPO / "tools" / "global-traffic-monitor-cpp" / "tests" / "test_3a_support.hpp"
    assert "std::filesystem::temp_directory_path()" in FRAMEWORK.read_text(encoding="utf-8")
    assert "std::filesystem::temp_directory_path()" in gtm_helper.read_text(encoding="utf-8")

    lane_dir = REPO / "scripts" / "noop"  # 仅构造 env, 不建目录
    env = lanes.env_for(lane_dir)
    for key in ("TMPDIR", "TEMP", "TMP"):
        assert env[key] == str(lane_dir), key

    cpp_wrapper = (REPO / ".commands" / "cpp" / "scripts" / "cpp_test.py").read_text(encoding="utf-8")
    gtm_wrapper = (REPO / ".commands" / "gtm-cpp" / "scripts" / "gtm_build.py").read_text(encoding="utf-8")
    assert "scripts/_test_lanes.py" in cpp_wrapper and "exec --lane cpp.unit --" in cpp_wrapper
    assert "scripts/_test_lanes.py" in gtm_wrapper and "exec --lane gtm.unit --" in gtm_wrapper
