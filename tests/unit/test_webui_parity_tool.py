"""test_webui_parity_tool: webui_snapshot_fixtures.py parity 差分引擎离线守阵。

背景(issue 1039): `src-cpp/tools/webui_snapshot_fixtures.py` 的 `--mode parity`
并排采集 Python 产品与 C++ 二进制, 离线结构化差分; 已知契约差异走 allowlist 登记,
`--strict` 不豁免。本文件只覆盖纯内存差分/匹配/路由构造/退出码语义, 不起双端进程;
双端实跑冒烟由 CLI(`--mode parity` 默认/strict)人工或 CTest 外任务执行, 不进本单测面。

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
- test_parity_route_path_rid_rules: rid=0 全量请求保留; rid=1 与 {rid} 占位按当前 rid 替换
- test_load_allowlist_file: 缺文件回空表; 仓库 allowlist JSON 可解析且条目字段齐备
- test_temp_workdir_retries_transient_lock: 清理首次撞 WinError 32 时按退避重试, 重试成功删净目录
- test_temp_workdir_gives_up_without_raising: 始终被占用时重试耗尽后不抛错、目录留原地并告警
- test_capture_paths_use_retry_cleanup: capture_scenario / capture_python 均走 temp_workdir, 不再裸用 TemporaryDirectory
"""
import importlib.util
import inspect
import json
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TOOL = ROOT / "src-cpp" / "tools" / "webui_snapshot_fixtures.py"
ALLOWLIST = ROOT / "src-cpp" / "tools" / "webui_parity_allowlist.json"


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
    # 增量路由 rid=1 与 {rid} 占位按当前 rid 替换
    assert tool.parity_route_path("/api/state?rid=1&view=torrent", 999) == \
        "/api/state?rid=999&view=torrent"
    assert tool.parity_route_path("/api/state?rid={rid}", 999) == "/api/state?rid=999"


def test_load_allowlist_file():
    tool = _load_tool()
    missing = tool.load_allowlist(ROOT / "src-cpp" / "tools" / "does-not-exist.json")
    assert missing == []
    entries = tool.load_allowlist(ALLOWLIST)
    assert entries, "仓库 allowlist 不应为空"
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
