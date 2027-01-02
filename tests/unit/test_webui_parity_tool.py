"""test_webui_parity_tool: webui_snapshot_fixtures.py parity 差分引擎与契约门禁离线守阵。

背景(issue 1039): `src-cpp/tools/webui_snapshot_fixtures.py` 的 `--mode parity`
并排采集 Python 产品与 C++ 二进制, 离线结构化差分; 已知契约差异走 allowlist 登记,
`--strict` 不豁免。本文件只覆盖纯内存差分/匹配/路由构造/退出码语义, 不起双端进程;
双端实跑冒烟由 CLI(`--mode parity` 默认/strict)人工或 CTest 外任务执行, 不进本单测面。

issue 26-12-30-1949: `--mode check`(CTest 门禁)另对捕获响应做 B1/B3/B8/B9 跨端
契约形状断言; 本文件对冻结夹具、四类回归样本与 check_mode 接线做离线守阵。

## 测试计划(每个测试函数一条, 后续批次往里追加)
- test_classify_strict_types: bool/number/string/null/array/object 严格分类, bool 不归 number
- test_type_mismatch_flagged: 两端类型不一致记 type; null 与非 null 记 type
- test_object_missing_and_extra_keys: 对象键缺失记 missing-cpp, 多余键记 extra-cpp
- test_null_semantics: 同 null 相等; null 语义单独成类, 不与值比较
- test_array_rows_aligned_by_hash: 种子行按 hash 对齐, 缺行/多行/行内字段差异分别记
- test_array_rows_aligned_by_key_field: 组行/剧集行按 key 对齐, 缺行/多行分别记
- test_array_rows_missing_key_fallback: 行键缺失/非 dict 回退标量集合, 不抛 KeyError、不误记行对齐
- test_array_scalar_order_insensitive: 标量数组顺序无关; 长度差记 array-len
- test_volatile_fields_skipped: version/rid/updated/building/ts/date 等 volatile 字段不参与比对
- test_allowlist_entry_matches: 路由/kind/path(fnmatch)命中记 exempt, 带上 reason/ref/security
- test_allowlist_route_list_match_and_miss: route 列表两端命中/不命中
- test_allowlist_kind_mismatch_rejected: kind 与 finding 不符拒绝豁免
- test_allowlist_path_fnmatch_rel_and_full: 后缀 pattern 经 rel/全路径两路 fnmatch 命中
- test_strict_disables_allowlist: strict 下所有差异都不豁免
- test_allowlist_no_match_stays_red: 未登记差异保持 unexempted
- test_missing_capture_on_one_side: 一侧缺 slug 记 missing-capture
- test_status_mismatch_flagged: 两端状态码不同记 status
- test_parity_route_path_rid_rules: rid=0 全量请求保留; {rid} 填当前 rid; {prev_rid} 填上一代(rid-1, 单代钳 0)
- test_load_allowlist_file: 缺文件回空表; 仓库 allowlist JSON 可解析(空表合法)且条目字段齐备
- test_ctest_registers_parity_strict_gate: CMakeLists 注册 strict parity CTest 条目且保留 check 条目
- test_ci_cpp_skeleton_provisions_parity_python: ci.yml cpp-skeleton 跑 uv sync 并导出 AUTO_QB_PARITY_PYTHON
- test_temp_workdir_retries_transient_lock: 清理首次撞 WinError 32 时按退避重试, 重试成功删净目录
- test_temp_workdir_gives_up_without_raising: 始终被占用时重试耗尽后不抛错、目录留原地并告警
- test_capture_paths_use_retry_cleanup: capture_scenario / capture_python 均走 temp_workdir, 不再裸用 TemporaryDirectory
- test_frozen_fixtures_pass_contract_gate: 34 条 C++ 冻结夹具全部满足 B1/B3/B8/B9 跨端契约形状
- test_contract_gate_catches_b1_status_leak: /api/status 顶层漏出 server/totals 判 B1 红
- test_contract_gate_pins_stats_default_shape: /api/stats 默认只回 {server}, 聚合块(含旧 paused 种子计数)泄漏判 B2 红
- test_contract_gate_catches_b3_search_row_leak: 搜索行漏出种子扩展字段或缺 by 判 B3 红
- test_contract_gate_catches_b8_traffic_projection: traffic 投影树漏 history/键集与类型漂移判红
- test_contract_gate_catches_b9_speed_mode_shape: /api/speed/mode 顶层与限速对形状漂移判红
- test_contract_gate_state_status_and_type_checks: /api/state status 段含 server/totals 且标量类型受检
- test_contract_gate_catches_b5_unmasked_credentials: tracker/comment/created_by 的明文/编码/部分掩码/嵌套凭据按权威脱敏规则判 B5 红且不回显值
- test_contract_gate_handles_invalid_body: 非 JSON/非对象/None 输入与搜索信封键集漂移不抛异常并报违背
- test_speed_mode_nullable_fields_allowed: /api/speed/mode 三读失败整组 null 与曲线目标空口径合法
- test_check_mode_enforces_contract_gate: check_mode 对 B1/B3/B5/B8/B9 实时捕获体回归判红、对干净捕获放行且 B5 不回显凭据
- test_capture_mode_rejects_contract_regression: capture_mode 写盘前拦住契约回归, 不落坏夹具
- test_traffic_snapshot_seed_not_published: 初始种子(disabled/ok/periods=[]/ts=0/date="")判未就绪
- test_traffic_snapshot_stale_published: stale/source_missing 首刊(ts/date 已打)判就绪
- test_traffic_snapshot_ok_published: ok 发布(periods 两行)判就绪
- test_traffic_snapshot_missing_not_published: traffic 段缺失/空对象/ts 或 date 未落库判未就绪
- test_capture_python_waits_for_traffic_snapshot: capture_python 采集前经 helper 等待 traffic 首刊, 带超时常量
"""
import copy
import hashlib
import importlib.util
import inspect
import json
import re
import shutil
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
TOOL = ROOT / "src-cpp" / "tools" / "webui_snapshot_fixtures.py"
ALLOWLIST = ROOT / "src-cpp" / "tools" / "webui_parity_allowlist.json"
FIXTURES = ROOT / "src-cpp" / "tests" / "fixtures" / "webui_snapshots"
CMAKE = ROOT / "src-cpp" / "tests" / "CMakeLists.txt"
CI_YML = ROOT / ".github" / "workflows" / "ci.yml"


def _load_tool():
    cached = sys.modules.get("webui_snapshot_fixtures_parity")
    if cached is not None:
        return cached
    spec = importlib.util.spec_from_file_location("webui_snapshot_fixtures_parity", TOOL)
    m = importlib.util.module_from_spec(spec)
    sys.modules["webui_snapshot_fixtures_parity"] = m
    spec.loader.exec_module(m)
    return m


def _body(json_obj, status=200):
    return {"path": "/api/state", "status": status, "json": json_obj}


def _diff(py_obj, cpp_obj, slug="state_all"):
    tool = _load_tool()
    py = {s: _body(py_obj) for s, _ in tool.ROUTES}
    cpp = {s: _body(cpp_obj) for s, _ in tool.ROUTES}
    return tool.diff_scenario(py, cpp, "scenario")


def _kinds(findings):
    return [f["kind"] for f in findings]


def test_classify_strict_types():
    tool = _load_tool()
    assert tool._classify(True) == "bool"
    assert tool._classify(1) == "number"
    assert tool._classify(1.5) == "number"
    assert tool._classify("x") == "string"
    assert tool._classify(None) == "null"
    assert tool._classify([]) == "array"
    assert tool._classify({}) == "object"


def test_type_mismatch_flagged():
    findings = _diff({"a": 1}, {"a": "1"})
    assert "type" in _kinds(findings)
    findings = _diff({"a": True}, {"a": 1})
    assert "type" in _kinds(findings)
    findings = _diff({"a": None}, {"a": 1})
    assert "type" in _kinds(findings)


def test_object_missing_and_extra_keys():
    findings = _diff({"a": 1, "b": 2}, {"a": 1, "c": 3})
    by_path = {f["path"]: f for f in findings}
    assert any(f["kind"] == "missing-cpp" for f in findings)
    assert any(f["kind"] == "extra-cpp" for f in findings)
    assert by_path["state_all.b"]["kind"] == "missing-cpp"
    assert by_path["state_all.c"]["kind"] == "extra-cpp"


def test_null_semantics():
    assert _diff({"a": None}, {"a": None}) == []
    findings = _diff({"a": None}, {"a": {"x": 1}})
    assert findings[0]["kind"] == "type"
    assert findings[0]["py"] == "null"


def test_array_rows_aligned_by_hash():
    py = {"torrents": [{"hash": "h1", "name": "A"}, {"hash": "h2", "name": "B"}]}
    cpp = {"torrents": [{"hash": "h2", "name": "B"}, {"hash": "h3", "name": "C"}]}
    findings = _diff(py, cpp)
    paths = {f["path"]: f for f in findings}
    assert any(f["kind"] == "array-missing-row" for f in findings)
    assert any(f["kind"] == "array-extra-row" for f in findings)
    # 行内字段差异: h1 仅 py 侧, h3 仅 cpp 侧; h2 名称一致
    assert not any(f["path"].endswith("h2].name") for f in findings)


def test_array_rows_aligned_by_key_field():
    py = {"groups": [{"key": "g1", "name": "A"}, {"key": "g2", "name": "B"}]}
    cpp = {"groups": [{"key": "g2", "name": "B"}, {"key": "g3", "name": "C"}]}
    findings = _diff(py, cpp)
    assert any(f["kind"] == "array-missing-row" and "g1" in f["path"] for f in findings)
    assert any(f["kind"] == "array-extra-row" and "g3" in f["path"] for f in findings)
    # 共同行 g2 名称一致, 不应记行内差异
    assert not any(f["path"].endswith("g2].name") for f in findings)


def test_array_rows_missing_key_fallback():
    # 行内没有可对齐的行键 → 回退标量集合比较, 不抛 KeyError, 也不误记缺行/多行
    py = {"items": [{"name": "a"}, {"name": "b"}]}
    cpp = {"items": [{"name": "a"}, {"name": "c"}]}
    findings = _diff(py, cpp)
    assert not any(f["kind"] in ("array-missing-row", "array-extra-row") for f in findings)


def test_array_scalar_order_insensitive():
    py = {"tags": ["a", "b", "c"]}
    cpp = {"tags": ["c", "a", "b"]}
    assert _diff(py, cpp) == []
    findings = _diff({"tags": ["a", "b"]}, {"tags": ["a", "b", "c"]})
    assert any(f["kind"] == "array-len" for f in findings)


def test_volatile_fields_skipped():
    py = {"version": "1.0", "rid": 111, "updated": True, "building": True, "ts": 123, "date": "2026-12-30", "keep": 1}
    cpp = {
        "version": "<VERSION>",
        "rid": 222,
        "updated": False,
        "building": False,
        "ts": 456,
        "date": "2026-12-31",
        "keep": 1
    }
    assert _diff(py, cpp) == []
    findings = _diff({"keep": 1}, {"keep": 2})
    assert findings and findings[0]["kind"] == "value"


def test_allowlist_entry_matches():
    tool = _load_tool()
    findings = _diff({"tracker": "plain"}, {"tracker": "***"}, slug="state_all")
    entries = [
        {
            "route": "state_all",
            "kind": "value",
            "path": "torrents*.tracker",
            "reason": "SECURITY: 明文 tracker",
            "ref": "issue 1039",
            "security": True,
        }
    ]
    # 直接走引擎: 构造一条带行路径的 finding
    findings = [
        {
            "scenario": "mixed",
            "route": "state_all",
            "path": "state_all.torrents[seed-00].tracker",
            "kind": "value",
            "py": "plain",
            "cpp": "***",
            "detail": "x",
        }
    ]
    tool.apply_allowlist(findings, entries, strict=False)
    assert findings[0]["exempt"] is True
    assert findings[0]["security"] is True
    assert findings[0]["reason"] == "SECURITY: 明文 tracker"
    assert findings[0]["ref"] == "issue 1039"


def test_strict_disables_allowlist():
    tool = _load_tool()
    findings = [
        {
            "scenario": "mixed",
            "route": "stats",
            "path": "stats.active",
            "kind": "extra-cpp",
            "py": None,
            "cpp": 1,
            "detail": "x",
        }
    ]
    entries = [{"route": "stats", "kind": "extra-cpp", "path": "*", "reason": "gap"}]
    tool.apply_allowlist(findings, entries, strict=False)
    assert findings[0]["exempt"] is True
    tool.apply_allowlist(findings, entries, strict=True)
    assert findings[0]["exempt"] is False
    assert findings[0]["reason"] is None


def test_allowlist_no_match_stays_red():
    tool = _load_tool()
    findings = [
        {
            "scenario": "mixed",
            "route": "status",
            "path": "status.server",
            "kind": "extra-cpp",
            "py": None,
            "cpp": None,
            "detail": "x",
        }
    ]
    entries = [{"route": "stats", "kind": "extra-cpp", "path": "*", "reason": "gap"}]
    tool.apply_allowlist(findings, entries, strict=False)
    assert findings[0]["exempt"] is False


def _finding(route: str, path: str, kind: str) -> dict:
    return {"scenario": "mixed", "route": route, "path": path, "kind": kind, "py": None, "cpp": None, "detail": "x"}


def test_allowlist_route_list_match_and_miss():
    tool = _load_tool()
    entry = {
        "route": ["state_all", "state_view_torrent"],
        "kind": "value",
        "path": "torrents*.tracker",
        "reason": "list hit",
        "ref": "issue 1039"
    }
    hit = _finding("state_view_torrent", "state_view_torrent.torrents[h].tracker", "value")
    miss = _finding("stats", "stats.active", "value")
    tool.apply_allowlist([hit, miss], [entry], strict=False)
    assert hit["exempt"] is True
    assert hit["reason"] == "list hit"
    assert hit["ref"] == "issue 1039"
    assert miss["exempt"] is False


def test_allowlist_kind_mismatch_rejected():
    tool = _load_tool()
    entry = {"route": "status", "kind": "extra-cpp", "path": "*", "reason": "gap"}
    finding = _finding("status", "status.server", "missing-cpp")
    tool.apply_allowlist([finding], [entry], strict=False)
    assert finding["exempt"] is False
    assert finding["reason"] is None


def test_allowlist_path_fnmatch_rel_and_full():
    tool = _load_tool()
    # rel 后缀模式: 剥离路由前缀后命中
    rel_entry = {"route": "state_all", "kind": "value", "path": "torrents*.tracker", "reason": "rel"}
    # 全路径模式: 带路由前缀, 只能在完整路径一路 fnmatch 命中
    full_entry = {"route": "state_all", "kind": "value", "path": "state_all.torrents*.comment", "reason": "full"}
    rel_finding = _finding("state_all", "state_all.torrents[h].tracker", "value")
    full_finding = _finding("state_all", "state_all.torrents[h].comment", "value")
    tool.apply_allowlist([rel_finding, full_finding], [rel_entry, full_entry], strict=False)
    assert rel_finding["exempt"] is True
    assert rel_finding["reason"] == "rel"
    assert full_finding["exempt"] is True
    assert full_finding["reason"] == "full"


def test_missing_capture_on_one_side():
    tool = _load_tool()
    py = {s: _body({}) for s, _ in tool.ROUTES}
    cpp = {s: _body({}) for s, _ in tool.ROUTES}
    del py["stats"]
    findings = tool.diff_scenario(py, cpp, "scenario")
    missing = [f for f in findings if f["kind"] == "missing-capture"]
    assert len(missing) == 1
    assert missing[0]["route"] == "stats"


def test_status_mismatch_flagged():
    tool = _load_tool()
    py = {s: _body({}, status=200) for s, _ in tool.ROUTES}
    cpp = {s: _body({}, status=500) for s, _ in tool.ROUTES}
    findings = tool.diff_scenario(py, cpp, "scenario")
    statuses = [f for f in findings if f["kind"] == "status"]
    assert statuses, "两端状态码不同应记 status"
    assert all(f["py"] == 200 and f["cpp"] == 500 for f in statuses)


def test_parity_route_path_rid_rules():
    tool = _load_tool()
    # 全量请求 rid=0 保持 0, 不被当前 rid 替换
    assert tool.parity_route_path("/api/state?rid=0", 999) == "/api/state?rid=0"
    # 增量路由 {prev_rid} 落到上一代 (当前 rid-1), 两端都回窗内 delta/removed
    assert tool.parity_route_path("/api/state?rid={prev_rid}&view=torrent", 999) == \
        "/api/state?rid=998&view=torrent"
    # {rid} 占位按当前 rid 替换 (未变化样本)
    assert tool.parity_route_path("/api/state?rid={rid}", 999) == "/api/state?rid=999"
    # 只有一代时上一代钳到 0, 两侧都回全量
    assert tool.parity_route_path("/api/state?rid={prev_rid}&view=torrent", 1) == \
        "/api/state?rid=0&view=torrent"
    # {rid} 填成 1 时不会被误改成上一代 (空场景未变化样本)
    assert tool.parity_route_path("/api/state?rid={rid}", 1) == "/api/state?rid=1"


def test_load_allowlist_file():
    tool = _load_tool()
    missing = tool.load_allowlist(ROOT / "src-cpp" / "tools" / "does-not-exist.json")
    assert missing == []
    entries = tool.load_allowlist(ALLOWLIST)
    for entry in entries:
        assert entry.get("route"), entry
        assert entry.get("kind"), entry
        assert entry.get("path"), entry
        assert entry.get("reason"), entry
        assert entry.get("ref"), entry
    # B5 脱敏差异已修(issue 26-12-30-1606), allowlist 不应再留 security 豁免或 B5 条目
    security = [e for e in entries if e.get("security")]
    assert not security, "B5 已修, 不应再豁免任何 security 差异"
    b5 = [e for e in entries if e.get("id") == "B5"]
    assert not b5, "B5 已修, 不应再登记 B5 差异"
    b5_paths = {"torrents*.tracker", "torrents*.comment", "torrents*.created_by", "results*.tracker"}
    assert not (b5_paths & {e.get("path") for e in entries}), "B5 路径不得去标记重登记"


def test_temp_workdir_retries_transient_lock(monkeypatch):
    # Windows 上产品进程退出后日志句柄短暂未释放: 首次 rmtree 撞 WinError 32,
    # 重试后应删净目录而不是让对照在写报告前中断(issue 26-12-31-0649)。
    tool = _load_tool()
    real_rmtree = shutil.rmtree
    calls = []

    def flaky_rmtree(path):
        calls.append(path)
        if len(calls) < 3:
            raise PermissionError(13, "另一个程序正在使用此文件", str(path))
        real_rmtree(path)

    monkeypatch.setattr(tool.shutil, "rmtree", flaky_rmtree)
    monkeypatch.setattr(tool.time, "sleep", lambda _s: None)
    with tool.temp_workdir("aqb-test-") as work:
        log = work / "data" / "logs" / "auto-qb.log"
        log.parent.mkdir(parents=True)
        log.write_text("x", encoding="utf-8")
        created = work
    assert len(calls) == 3
    assert not created.exists()


def test_temp_workdir_gives_up_without_raising(monkeypatch, capsys):
    tool = _load_tool()
    calls = []

    def always_locked(path):
        calls.append(path)
        raise PermissionError(13, "另一个程序正在使用此文件", str(path))

    monkeypatch.setattr(tool.shutil, "rmtree", always_locked)
    monkeypatch.setattr(tool.time, "sleep", lambda _s: None)
    with tool.temp_workdir("aqb-test-") as work:
        created = work
    assert len(calls) == tool.TEMP_CLEANUP_ATTEMPTS
    assert created.exists(), "重试耗尽后目录应留原地而不是被伪删"
    assert "left in place" in capsys.readouterr().err
    monkeypatch.undo()
    shutil.rmtree(created, ignore_errors=True)


def test_capture_paths_use_retry_cleanup():
    tool = _load_tool()
    src = TOOL.read_text(encoding="utf-8")
    assert "TemporaryDirectory" not in src, "临时目录清理应统一走 temp_workdir 重试路径"
    for fn in (tool.capture_scenario, tool.capture_python):
        assert "temp_workdir(" in inspect.getsource(fn)


def _frozen(scenario: str, slug: str) -> dict:
    return json.loads((FIXTURES / scenario / f"{slug}.body").read_text(encoding="utf-8"))


def test_frozen_fixtures_pass_contract_gate():
    tool = _load_tool()
    manifest = json.loads((FIXTURES / "manifest.json").read_text(encoding="utf-8"))
    expected = {(sc["name"], slug) for sc in tool.build_scenarios() for slug, _ in tool.ROUTES}
    actual = set()
    for entry in manifest["captures"]:
        body = (FIXTURES / entry["file"]).read_bytes()
        assert tool.check_contract(entry["slug"], body) == [], entry
        actual.add((entry["scenario"], entry["slug"]))
    # 钉住 34 条全量夹具面, 防止缩面后契约门禁假绿
    assert len(manifest["captures"]) == len(expected) == 34
    assert actual == expected


@pytest.mark.parametrize("leaked", [["server"], ["totals"], ["server", "totals"]])
def test_contract_gate_catches_b1_status_leak(leaked):
    tool = _load_tool()
    body = _frozen("mixed", "status")
    for key in leaked:
        body[key] = {"connection_status": "connected"} if key == "server" else {"dlspeed": 0}
    violations = tool.check_contract("status", body)
    assert any(v.startswith("B1:") for v in violations), violations


def test_contract_gate_pins_stats_default_shape():
    """B2: /api/stats 默认只回 {server}; C++ 聚合块(含旧 paused 种子计数)不得泄漏。"""
    tool = _load_tool()
    body = _frozen("mixed", "stats")
    assert tool.check_contract("stats", body) == []
    # 旧版 C++ 聚合块泄漏(含 paused 为种子计数)必须被拦, 且给出显式 B2 提示。
    leaked = dict(body, paused=1, torrents=2)
    violations = tool.check_contract("stats", leaked)
    assert any("B2: stats.paused must not leak" in v for v in violations), violations
    assert any("key set mismatch" in v for v in violations), violations
    assert any("server: expected object or null" in v for v in tool.check_contract("stats", {"server": []}))
    assert tool.check_contract("stats", {"server": None}) == []
    assert tool.check_contract("stats", {"server": {"connection_status": "connected"}}) == []


def test_contract_gate_catches_b3_search_row_leak():
    tool = _load_tool()
    body = _frozen("mixed", "search_q_seed")
    body["results"][0]["comment"] = "leaked"
    body["results"][0]["created_by"] = "leaked"
    violations = tool.check_contract("search_q_seed", body)
    assert any(v.startswith("B3:") and "comment" in v and "created_by" in v for v in violations)
    del body["results"][0]["by"]
    assert any("key set mismatch" in v for v in tool.check_contract("search_q_seed", body))


# B8: traffic 投影树 mutation -> 契约违背信息片段
_B8_MUTATIONS = [
    ("history_leak", lambda b: b["traffic"].update({"history": []}), "history"),
    ("missing_core", lambda b: b["traffic"].pop("periods"), "missing=['periods']"),
    ("extra_key", lambda b: b["traffic"].update({"unexpected": 1}), "extra=['unexpected']"),
    ("non_object", lambda b: b.update({"traffic": []}), "traffic: expected object"),
    ("ts_type", lambda b: b["traffic"].update({"ts": "0"}), ".ts: expected number"),
    ("date_type", lambda b: b["traffic"].update({"date": 0}), ".date: expected string"),
    ("source_keys", lambda b: b["traffic"]["source"].update({"extra": 1}), ".source: key set mismatch"),
    (
        "source_reasons_type", lambda b: b["traffic"]["source"].update({"reasons": {}}),
        ".source.reasons: expected array"
    ),
    (
        "source_reason_keys", lambda b: b["traffic"]["source"]["reasons"][0].update({"extra": 1}),
        ".source.reasons[0]: key set mismatch"
    ),
    ("periods_type", lambda b: b["traffic"].update({"periods": {}}), ".periods: expected array"),
    ("period_keys", lambda b: b["traffic"]["periods"][0].update({"extra": 1}), ".periods[0]: key set mismatch"),
    ("period_up_type", lambda b: b["traffic"]["periods"][0].update({"up": True}), ".periods[0].up: expected number"),
    (
        "period_down_type", lambda b: b["traffic"]["periods"][0].update({"down": "0"}),
        ".periods[0].down: expected number"
    ),
    ("limit_keys", lambda b: b["traffic"]["limit"].update({"extra": 1}), ".limit: key set mismatch"),
    (
        "limit_target_keys", lambda b: b["traffic"]["limit"]["target"].update({"extra": 1}),
        ".limit.target: key set mismatch"
    ),
    (
        "limit_target_value", lambda b: b["traffic"]["limit"]["target"].update({"up": "100"}),
        ".limit.target.up: expected number or null"
    ),
    (
        "limit_target_down_value", lambda b: b["traffic"]["limit"]["target"].update({"down": []}),
        ".limit.target.down: expected number or null"
    ),
    (
        "limit_actual_keys", lambda b: b["traffic"]["limit"]["actual"].update({"extra": 1}),
        ".limit.actual: key set mismatch"
    ),
    (
        "limit_actual_value", lambda b: b["traffic"]["limit"]["actual"].update({"down": "50"}),
        ".limit.actual.down: expected number or null"
    ),
    ("limit_reasons_type", lambda b: b["traffic"]["limit"].update({"reasons": {}}), ".limit.reasons: expected array"),
    (
        "limit_reason_keys", lambda b: b["traffic"]["limit"]["reasons"].append({"extra": 1}),
        ".limit.reasons[0]: key set mismatch"
    ),
    (
        "limit_reason_text_type",
        lambda b: b["traffic"]["limit"]["reasons"].append({
            "dir": "",
            "code": "cap",
            "text": 1
        }), ".limit.reasons[0].text: expected string"
    ),
    ("limit_state_type", lambda b: b["traffic"]["limit"].update({"state": 1}), ".limit.state: expected string"),
    ("caliber_type", lambda b: b["traffic"].update({"caliber": "x"}), ".caliber: expected object or null"),
    ("caliber_series", lambda b: b["traffic"].update({"caliber": {
        "series": [1]
    }}), ".caliber: series must not appear"),
    ("gtm_anomaly_type", lambda b: b["traffic"].update({"gtm_anomaly": 1}), ".gtm_anomaly: expected object or null"),
]


@pytest.mark.parametrize("name,mutate,expected", _B8_MUTATIONS, ids=[x[0] for x in _B8_MUTATIONS])
def test_contract_gate_catches_b8_traffic_projection(name, mutate, expected):
    tool = _load_tool()
    body = _frozen("mixed", "status")
    mutate(body)
    violations = tool.check_contract("status", body)
    assert any(expected in v for v in violations), (name, violations)


# B9: /api/speed/mode mutation -> 契约违背信息片段
_B9_MUTATIONS = [
    ("missing_core", lambda b: b.pop("current"), "missing=['current']"),
    ("extra_key", lambda b: b.update({"extra": 1}), "extra=['extra']"),
    ("curve_enabled_type", lambda b: b.update({"curve_enabled": "true"}), "curve_enabled: expected bool"),
    ("alt_on_type", lambda b: b.update({"alt_on": 1}), "alt_on: expected bool or null"),
    ("curve_target_keys", lambda b: b["curve_target"].update({"extra": 1}), "curve_target: key set mismatch"),
    (
        "curve_target_value", lambda b: b["curve_target"].update({"upload_kib": "100"}),
        "curve_target.upload_kib: expected number or null"
    ),
    (
        "curve_target_download_value", lambda b: b["curve_target"].update({"download_kib": {}}),
        "curve_target.download_kib: expected number or null"
    ),
    ("current_keys", lambda b: b["current"].update({"extra": 1}), "current: key set mismatch"),
    ("current_value", lambda b: b["current"].update({"upload_limit": True}), "current.upload_limit: expected number"),
    (
        "current_download_value", lambda b: b["current"].update({"download_limit": "40"}),
        "current.download_limit: expected number"
    ),
    ("alt_current_type", lambda b: b.update({"alt_current": 0}), "alt_current: expected object"),
    ("alt_current_keys", lambda b: b["alt_current"].update({"extra": 1}), "alt_current: key set mismatch"),
    (
        "alt_current_download_value", lambda b: b["alt_current"].update({"download_limit": False}),
        "alt_current.download_limit: expected number"
    ),
]


@pytest.mark.parametrize("name,mutate,expected", _B9_MUTATIONS, ids=[x[0] for x in _B9_MUTATIONS])
def test_contract_gate_catches_b9_speed_mode_shape(name, mutate, expected):
    tool = _load_tool()
    body = _frozen("mixed", "speed_mode")
    mutate(body)
    violations = tool.check_contract("speed_mode", body)
    assert any(expected in v for v in violations), (name, violations)


def test_contract_gate_state_status_and_type_checks():
    tool = _load_tool()
    body = _frozen("mixed", "state_all")
    # 正常 /api/state status 段含 server/totals, 与 /api/status 轻量视图相反
    assert tool.check_contract("state_all", body) == []
    status = body["status"]
    status["paused"] = 1
    status["connected"] = 1
    status["version"] = 2
    status["torrents"] = "7"
    status["groups"] = None
    status["search_rev"] = "2"
    status["server"] = "not-an-object"
    status["totals"]["dlspeed"] = "0"
    status["totals"]["upspeed"] = False
    violations = tool.check_contract("state_all", body)
    for expected in (
        "paused: expected bool",
        "connected: expected bool",
        "version: expected string",
        "torrents: expected number",
        "groups: expected number",
        "search_rev: expected number",
        "server: expected object or null",
        "totals.dlspeed: expected number",
        "totals.upspeed: expected number",
    ):
        assert any(expected in v for v in violations), (expected, violations)
    del status["totals"]
    assert any("missing=['totals']" in v for v in tool.check_contract("state_all", body))


_B5_LEAKS = [
    (
        "state_userinfo",
        "state_all",
        "state_all.torrents[0].tracker",
        "alice:secret",
        lambda b: b["torrents"][0].update({"tracker": "https://alice:secret@tracker.example/announce?passkey=***"}),
    ),
    (
        "state_passkey",
        "state_all",
        "state_all.torrents[0].comment",
        "LEAKSECRET",
        lambda b: b["torrents"][0].update({"comment": "https://host.example/page?passkey=LEAKSECRET"}),
    ),
    (
        "state_created_by_encoded",
        "state_all",
        "state_all.torrents[0].created_by",
        "LEAKSECRET",
        lambda b: b["torrents"][0].update({"created_by": "https://host.example/?passkey%3DLEAKSECRET"}),
    ),
    (
        "state_singles_userinfo",
        "state_all",
        "state_all.singles[0].comment",
        "u:p@host",
        lambda b: b.update({"singles": [{
            "comment": "https://u:p@host/x?PASSKEY=leak"
        }]}),
    ),
    (
        "state_delta_comment",
        "state_delta",
        "state_delta.delta.torrents[0].comment",
        "LEAKSECRET",
        lambda b: b["delta"]["torrents"][0].update({"comment": "https://host.example/?passkey=LEAKSECRET"}),
    ),
    (
        "state_partial_mask",
        "state_all",
        "state_all.torrents[0].tracker",
        "***LEAK",
        lambda b: b["torrents"][0].update({"tracker": "https://***LEAK@tracker.example/announce?passkey=***"}),
    ),
    (
        "state_nested_url",
        "state_all",
        "state_all.torrents[0].comment",
        "alice:secret",
        lambda b: b["torrents"][0].update({"comment": "https://***@safe.example/?u=https://alice:secret@evil.example"}),
    ),
    (
        "state_encoded_userinfo",
        "state_all",
        "state_all.torrents[0].tracker",
        "alice%3Asecret%40",
        lambda b: b["torrents"][0].update({"tracker": "https://alice%3Asecret%40tracker.example/announce?passkey=***"}),
    ),
    (
        "state_auth_query",
        "state_all",
        "state_all.torrents[0].comment",
        "LEAKSECRET",
        lambda b: b["torrents"][0].update({"comment": "https://host.example/?apikey=LEAKSECRET"}),
    ),
    (
        "search_tracker_userinfo",
        "search_q_seed",
        "search_q_seed.results[0].tracker",
        "alice:secret",
        lambda b: b["results"][0].update({"tracker": "https://alice:secret@tracker.example/announce?passkey=***"}),
    ),
    (
        "search_tracker_passkey",
        "search_q_seed",
        "search_q_seed.results[0].tracker",
        "LEAKSECRET",
        lambda b: b["results"][0].update({"tracker": "https://tracker.example/announce?passkey=LEAKSECRET"}),
    ),
]


@pytest.mark.parametrize("name,slug,label,secret,mutate", _B5_LEAKS, ids=[x[0] for x in _B5_LEAKS])
def test_contract_gate_catches_b5_unmasked_credentials(name, slug, label, secret, mutate):
    tool = _load_tool()
    body = _frozen("mixed", slug)
    mutate(body)
    violations = tool.check_contract(slug, body)
    expected = f"B5: {label} contains unmasked credentials"
    assert expected in violations, (name, violations)
    assert all(secret not in v for v in violations), (name, violations)


def test_speed_mode_nullable_fields_allowed():
    tool = _load_tool()
    body = _frozen("mixed", "speed_mode")
    body.update(
        {
            "alt_on": None,
            "current": None,
            "alt_current": None,
            "curve_target": {
                "upload_kib": None,
                "download_kib": None
            }
        }
    )
    assert tool.check_contract("speed_mode", body) == []


def test_contract_gate_handles_invalid_body():
    tool = _load_tool()
    assert any("invalid JSON" in v for v in tool.check_contract("status", b"not-json"))
    assert any("expected JSON object" in v for v in tool.check_contract("status", b"[]"))
    assert any("expected JSON object" in v for v in tool.check_contract("status", None))
    assert any("expected JSON object" in v for v in tool.check_contract("status", []))
    # 搜索信封类型错误与数值 rev
    search = _frozen("mixed", "search_q_seed")
    search["building"] = "false"
    search["negative_only"] = 0
    search["rev"] = "2"
    violations = tool.check_contract("search_q_seed", search)
    assert any("building: expected bool" in v for v in violations)
    assert any("negative_only: expected bool" in v for v in violations)
    assert any("rev: expected number" in v for v in violations)
    search = _frozen("mixed", "search_q_seed")
    search["results"] = {}
    assert any("results: expected array" in v for v in tool.check_contract("search_q_seed", search))
    for mutate, expected in (
        (lambda b: b.pop("building"), "missing=['building']"),
        (lambda b: b.pop("rev"), "missing=['rev']"),
        (lambda b: b.update({"extra": 1}), "extra=['extra']"),
    ):
        search = _frozen("mixed", "search_q_seed")
        mutate(search)
        violations = tool.check_contract("search_q_seed", search)
        assert any(v.startswith("B3:") and expected in v for v in violations), (expected, violations)


def _live_contract_regressions():
    def b1(body):
        body["server"] = {"connection_status": "connected"}
        return "B1:"

    def b3(body):
        body["results"][0]["comment"] = "leaked"
        return "B3:"

    def b8(body):
        body["traffic"]["history"] = []
        return "history"

    def b5(body):
        body["torrents"][0]["tracker"] = "https://alice:SECRETLEAK@tracker.example/announce?passkey=***"
        return "B5: state_all.torrents[0].tracker contains unmasked credentials"

    def b9(body):
        body["curve_enabled"] = "yes"
        return "curve_enabled: expected bool"

    return [
        ("B1", "status", b1),
        ("B3", "search_q_seed", b3),
        ("B5", "state_all", b5),
        ("B8", "status", b8),
        ("B9", "speed_mode", b9),
    ]


@pytest.mark.parametrize(
    "name,slug,mutate", _live_contract_regressions(), ids=[x[0] for x in _live_contract_regressions()]
)
def test_check_mode_enforces_contract_gate(monkeypatch, tmp_path, capsys, name, slug, mutate):
    tool = _load_tool()
    fixtures = tmp_path / "fixtures"
    shutil.copytree(FIXTURES, fixtures)
    manifest = json.loads((fixtures / "manifest.json").read_text(encoding="utf-8"))
    frozen_body = _frozen("mixed", slug)
    broken_body = copy.deepcopy(frozen_body)
    tag = mutate(broken_body)
    clean = json.dumps(frozen_body, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    broken = json.dumps(broken_body, ensure_ascii=False, separators=(",", ":")).encode("utf-8")

    def run_case(live_payload: bytes):
        captured = {}
        for entry in manifest["captures"]:
            live = (
                live_payload if (entry["scenario"] == "mixed" and entry["slug"] == slug) else
                (fixtures / entry["file"]).read_bytes()
            )
            captured.setdefault(entry["scenario"], {})[entry["slug"]] = {
                "path": entry["path"],
                "status": entry["status"],
                "etag": entry["etag"],
                "body": live,
            }
        # 冻结文件保持干净: 契约报错只能来自 run_all 返回的实时捕获体
        monkeypatch.setattr(tool, "run_all", lambda _exe: captured)
        return tool.check_mode(TOOL, fixtures)

    capsys.readouterr()
    assert run_case(clean) == 0
    assert run_case(broken) == 1
    err = capsys.readouterr().err
    assert "contract " in err and tag in err, (name, err)
    if name == "B5":
        assert "SECRETLEAK" not in err, "契约门禁与差异输出不得把明文凭据回显到 CI 日志"


def test_capture_mode_rejects_contract_regression(monkeypatch, tmp_path, capsys):
    tool = _load_tool()
    clean = {
        sc["name"]:
            {
                slug:
                    {
                        "path": "/api/x",
                        "status": 200,
                        "etag": None,
                        "body": (FIXTURES / sc["name"] / f"{slug}.body").read_bytes(),
                    }
                for slug, _ in tool.ROUTES
            }
        for sc in tool.build_scenarios()
    }
    broken = copy.deepcopy(clean)
    body = _frozen("mixed", "status")
    body["server"] = {"connection_status": "connected"}
    broken["mixed"]["status"]["body"] = json.dumps(body, ensure_ascii=False).encode("utf-8")
    monkeypatch.setattr(tool, "run_all", lambda _exe: broken)
    target = tmp_path / "fixtures"
    assert tool.capture_mode(TOOL, target) == 1
    assert "capture mixed/status contract B1:" in capsys.readouterr().err
    assert not target.exists(), "契约回归不得落盘为冻结夹具"


# ---- traffic 快照首刊就绪判定(issue 26-12-31-0647) ----


def _seed_traffic() -> dict:
    """webui/runtime.py 的初始种子: disabled / ok / periods=[] / ts=0 / date 空。"""
    return {
        "state": "disabled",
        "ts": 0.0,
        "date": "",
        "source": {
            "state": "ok",
            "reasons": []
        },
        "periods": [],
        "history": [],
        "limit":
            {
                "target": {
                    "up": None,
                    "down": None
                },
                "actual": {
                    "up": None,
                    "down": None
                },
                "reasons": [],
                "state": "disabled",
            },
    }


def _stale_traffic() -> dict:
    """首刊 stale/source_missing: 无 traffic_source 配置时的稳态回退口径。"""
    return {
        "state": "stale",
        "ts": 1735689600.0,
        "date": "2026-12-31",
        "source": {
            "state": "stale",
            "reasons": [{
                "dir": "",
                "code": "source_missing",
                "text": "流量来源未配置"
            }],
        },
        "periods":
            [
                {
                    "period": "day",
                    "label": "今日",
                    "up": 0,
                    "down": 0
                },
                {
                    "period": "month",
                    "label": "本月",
                    "up": 0,
                    "down": 0
                },
            ],
        "limit":
            {
                "target": {
                    "up": None,
                    "down": None
                },
                "actual": {
                    "up": None,
                    "down": None
                },
                "reasons": [],
                "state": "disabled",
            },
    }


def _ok_traffic() -> dict:
    """首刊 ok: 读到 dat 行, periods 两行带累计值。"""
    view = _stale_traffic()
    view["state"] = "ok"
    view["source"] = {"state": "ok", "reasons": []}
    view["periods"] = [
        {
            "period": "day",
            "label": "今日",
            "up": 11,
            "down": 22
        },
        {
            "period": "month",
            "label": "本月",
            "up": 111,
            "down": 222
        },
    ]
    return view


def test_traffic_snapshot_seed_not_published():
    tool = _load_tool()
    assert tool.traffic_snapshot_published(_seed_traffic()) is False


def test_traffic_snapshot_stale_published():
    tool = _load_tool()
    assert tool.traffic_snapshot_published(_stale_traffic()) is True


def test_traffic_snapshot_ok_published():
    tool = _load_tool()
    assert tool.traffic_snapshot_published(_ok_traffic()) is True


def test_traffic_snapshot_missing_not_published():
    tool = _load_tool()
    # 段缺失 / 非对象 / 空对象 / ts 或 date 未落库, 一律未就绪
    assert tool.traffic_snapshot_published(None) is False
    assert tool.traffic_snapshot_published({}) is False
    seeded = _seed_traffic()
    assert tool.traffic_snapshot_published({"ts": 1735689600.0, "date": ""}) is False
    assert tool.traffic_snapshot_published({"ts": 0, "date": "2026-12-31"}) is False
    # ts 是 bool / 字符串等异常形状, 不得误判就绪
    assert tool.traffic_snapshot_published({"ts": True, "date": "2026-12-31"}) is False
    assert tool.traffic_snapshot_published({"ts": "1735689600", "date": "2026-12-31"}) is False


def test_capture_python_waits_for_traffic_snapshot():
    tool = _load_tool()
    py_src = inspect.getsource(tool.capture_python)
    assert "traffic_snapshot_published" in py_src, "采集前应经就绪判定等待 traffic 首刊"
    assert "TRAFFIC_SNAPSHOT_TIMEOUT" in py_src, "等待必须带明确超时上限"
    assert tool.TRAFFIC_SNAPSHOT_TIMEOUT > 0


# ---- parity 门禁接线守阵(issue 26-12-30-1949): CTest + CI 纯文本断言, 不起双端 ----


def test_ctest_registers_parity_strict_gate():
    """CMake 必须注册 webui_parity_strict 双端 strict 条目, 既有 check 条目保留。"""
    text = CMAKE.read_text(encoding="utf-8")
    assert "webui_parity_strict" in text, "缺 webui_parity_strict CTest 条目"
    assert "--mode parity --strict" in text
    assert "$<TARGET_FILE:auto-qb>" in text
    assert "--python" in text
    assert "TIMEOUT 300" in text
    # 既有冻结夹具 check 条目不得被新条目挤掉
    assert "webui_snapshot_fixtures" in text
    assert "--mode check" in text


def _cpp_skeleton_block(ci: str) -> str:
    match = re.search(r"^  cpp-skeleton:\n(?P<body>.*?)(?=^  [A-Za-z]|\Z)", ci, re.MULTILINE | re.DOTALL)
    assert match, "ci.yml 未找到 cpp-skeleton job"
    return match.group("body")


def test_ci_cpp_skeleton_provisions_parity_python():
    """cpp-skeleton 必须 uv sync 出根 .venv, 并把 parity 解释器指到该 .venv。"""
    block = _cpp_skeleton_block(CI_YML.read_text(encoding="utf-8"))
    assert "uv sync" in block, "cpp-skeleton 应先 uv sync 出根 .venv"
    assert "AUTO_QB_PARITY_PYTHON" in block, "应把 parity 解释器写进 GITHUB_ENV"
    assert ".venv/Scripts/python.exe" in block, "Windows parity 解释器路径"
    assert ".venv/bin/python" in block, "POSIX parity 解释器路径"
