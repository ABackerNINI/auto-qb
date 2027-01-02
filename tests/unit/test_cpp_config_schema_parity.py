"""test_cpp_config_schema_parity 测试计划: C++ 内嵌 schema 声明表与 Python schema_payload() 同源守卫

## 测试计划(每个测试函数一条)
- test_committed_header_matches_python_payload: 已提交的 config_schema_data.hpp 与当前
  Python schema_payload() 重渲染结果逐字节一致; 等价于 gen_config_schema.py --check,
  防 Python schema 改了而 C++ 生成头未重生(陈旧守卫双保险之一)。
- test_header_payload_keeps_declared_sections: 载荷顶层分区/groups 顺序/站点字段/规则字段/
  插件计数与 Python schema_payload() 一致(结构兜底, 防生成头解析或序列化错位)。
- test_check_mode_reports_stale_and_fresh: 把生成器输出路径重定向到临时文件, 钉住
  check_header()/main(--check) 在新旧一致时返回 0/不抛, 内容陈旧时返回 1/抛 SystemExit(1)。
"""
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
GEN_TOOL = REPO_ROOT / "src-cpp" / "tools" / "gen_config_schema.py"
HEADER = REPO_ROOT / "src-cpp" / "modules" / "webui" / "src" / "config_schema_data.hpp"

_spec = importlib.util.spec_from_file_location("gen_config_schema", GEN_TOOL)
_gen = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_gen)


def test_committed_header_matches_python_payload() -> None:
    expected = _gen.render_header(_gen.build_payload())
    committed = HEADER.read_text(encoding="utf-8")
    assert committed == expected, (
        "config_schema_data.hpp 陈旧: 重跑 .venv/Scripts/python.exe "
        "src-cpp/tools/gen_config_schema.py"
    )


def test_header_payload_keeps_declared_sections() -> None:
    payload = _gen.build_payload()

    assert [group["key"] for group in payload["groups"]] == [
        "basic",
        "trackers",
        "maintenance",
        "traffic_limit",
        "rules",
        "hr_check",
    ]
    assert len(payload["tracker_fields"]) == 9
    assert len(payload["rule_fields"]) == 8
    assert len(payload["plugins"]["condition"]) == 13
    assert len(payload["plugins"]["action"]) == 12
    assert set(payload["constants"]) == {
        "log_levels",
        "notify_levels",
        "notify_channels",
        "execute_once",
        "on_error_policies",
        "on_error_defaults",
        "triggers",
        "checking_basic",
        "checking_modes",
        "hr_modes",
        "state_attrs",
        "deleted_allowed_actions",
        "visual_marker_sources",
        "visual_marker_effects",
        "visual_marker_color_slots",
        "visual_marker_icons",
        "visual_marker_slot_icons",
        "visual_marker_presets",
        "hr_check_site_presets",
    }


def test_check_mode_reports_stale_and_fresh(tmp_path, monkeypatch) -> None:
    fresh_text = _gen.render_header(_gen.build_payload())
    fresh = tmp_path / "fresh.hpp"
    fresh.write_text(fresh_text, encoding="utf-8")
    monkeypatch.setattr(_gen, "OUT", fresh)
    monkeypatch.setattr(sys, "argv", ["gen_config_schema.py", "--check"])

    assert _gen.check_header() == 0
    with pytest.raises(SystemExit) as fresh_exc:
        _gen.main()  # fresh: --check exits cleanly with code 0
    assert fresh_exc.value.code == 0

    # Stale content: same line count, one mutated line -> first-diff branch.
    stale = tmp_path / "stale.hpp"
    stale.write_text(fresh_text.replace('"basic"', '"stale"', 1), encoding="utf-8")
    monkeypatch.setattr(_gen, "OUT", stale)
    assert _gen.check_header() == 1
    with pytest.raises(SystemExit) as exc:
        _gen.main()
    assert exc.value.code == 1

    # Truncated prefix -> the "prefix" branch must also report stale.
    truncated = tmp_path / "truncated.hpp"
    truncated.write_text("\n".join(fresh_text.splitlines()[:-3]), encoding="utf-8")
    monkeypatch.setattr(_gen, "OUT", truncated)
    assert _gen.check_header() == 1
