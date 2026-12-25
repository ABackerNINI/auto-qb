"""Unit tests for the src-cpp baseline/golden tooling (offline, no qB/network).

Run from the repository root with:
    .venv\\Scripts\\python.exe -m pytest src-cpp\\tests\\tools -q -o addopts=
"""
from __future__ import annotations

import ast
import http.client
import json
import os
import shutil
import socket
import sys
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

SRC_CPP = Path(__file__).resolve().parents[2]
TOOLS = SRC_CPP / "tools"
GOLDEN = SRC_CPP / "tests" / "golden"
if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))

import baseline_5000  # noqa: E402
import golden_diff  # noqa: E402
import qbt_instance  # noqa: E402
import verify_golden  # noqa: E402
from cpplib import normalize, product, proxy, qbctl  # noqa: E402


# ---------------------------------------------------------------------------
# normalize: credentials, sockets, tracker messages, traffic counters
# ---------------------------------------------------------------------------

def test_credentials_dropped_and_urls_redacted():
    data = {
        "password": "p",
        "passwd": "p",
        "access_token": "a",
        "refresh_token": "r",
        "client_secret": "s",
        "api_key": "k",
        "db_password": "x",
        "oauth_token": "y",
        "user": "u",
    }
    out = normalize.normalize(data)
    for key in ("password", "passwd", "access_token", "refresh_token",
                "client_secret", "api_key", "db_password", "oauth_token"):
        assert key not in out
    assert out["user"] == "u"

    url = "http://alice:s3cret@tracker.example/announce?passkey=abc123&x=1"
    masked = normalize.redact_credentials(url)
    assert masked == "http://<redacted>@tracker.example/announce?passkey=<redacted>&x=1"
    assert "s3cret" not in masked and "abc123" not in masked

    encoded = "magnet:?xt=urn:btih:x&tr=http%3A%2F%2Fh%2F%3Fpasskey%3Dabc"
    assert "abc" not in normalize.redact_credentials(encoded)

    # Compound/plural credential parameter names reuse the same key rules as
    # object keys, both plain and inside percent-encoded tracker URLs.
    for param in ("client_secret", "secret_key", "access_tokens"):
        masked = normalize.redact_credentials(f"http://h/announce?{param}=leak&x=1")
        assert masked == f"http://h/announce?{param}=<redacted>&x=1"
        assert "leak" not in masked
        nested = f"magnet:?xt=urn:btih:x&tr=http%3A%2F%2Fh%2F%3F{param}%3Dleak"
        assert "leak" not in normalize.redact_credentials(nested)

    out = normalize.normalize({"url": url})
    assert "s3cret" not in json.dumps(out) and "abc123" not in json.dumps(out)


def test_redact_form_masks_login_fields():
    form = normalize.redact_form({
        "username": "admin", "password": "s3cret", "remember": "true",
    })
    assert form["username"] == "admin"
    assert form["password"] == "<redacted>"
    assert "s3cret" not in json.dumps(form)


@pytest.mark.parametrize("name", [
    "[fe80::3055:e622:2d9e:6e24%13]:32719",
    "[::1]:53412",
    "127.0.0.1:8080",
    "localhost:8080",
])
def test_socket_name_masked(name):
    assert normalize.normalize({"name": name})["name"] == "<peer-endpoint>"


@pytest.mark.parametrize("name", [
    "cpp-golden-alpha.bin",
    "cpp-golden-beta",
    "readme.txt",
    "my_seed-file",
])
def test_torrent_file_names_preserved(name):
    assert normalize.normalize({"name": name})["name"] == name


@pytest.mark.parametrize("data, expected_msg", [
    ({"url": "http://x", "tier": 0, "msg": "boom"}, "<tracker-message>"),
    ({"url": "http://x", "tier": 0, "msg": ""}, ""),
    ({"url": "http://x", "tier": 0}, None),
    ({"msg": "ordinary business text"}, "ordinary business text"),
])
def test_tracker_message_masking(data, expected_msg):
    out = normalize.normalize(data)
    if expected_msg is None:
        assert "msg" not in out
    else:
        assert out["msg"] == expected_msg


def test_tracker_endpoint_message_masked():
    payload = [{
        "url": "http://127.0.0.1:1/announce", "tier": 0, "msg": "boom",
        "endpoints": [
            {"name": "[fe80::1%13]:1", "msg": "refused"},
            {"name": "127.0.0.1:2", "msg": ""},
        ],
    }]
    out = normalize.normalize(payload)
    assert out[0]["msg"] == "<tracker-message>"
    assert out[0]["endpoints"][0]["msg"] == "<tracker-message>"
    assert out[0]["endpoints"][1]["msg"] == ""
    assert out[0]["endpoints"][0]["name"] == "<peer-endpoint>"


def test_root_and_status_traffic_counters_removed():
    root = {
        "traffic": {
            "downloaded": 5,
            "uploaded": 1,
            "limit": {"actual": {"down": None, "up": None}},
            "periods": [{"down": 0, "up": 2, "label": "today"}],
            "state": "stale",
        }
    }
    out = normalize.normalize(root)
    traffic = out["traffic"]
    assert "downloaded" not in traffic and "uploaded" not in traffic
    assert traffic["limit"]["actual"] == {}
    assert traffic["periods"] == [{"label": "today"}]
    assert traffic["state"] == "stale"

    status = {"status": {"traffic": {"down": 5, "up": None, "state": "ok"}}}
    assert normalize.normalize(status) == {"status": {"traffic": {"state": "ok"}}}
    assert normalize.normalize({"down": 5, "up": 7}) == {"down": 5, "up": 7}


# ---------------------------------------------------------------------------
# verify_golden: path guard, write sequence, coverage, receipts, states
# ---------------------------------------------------------------------------

@pytest.fixture
def golden_copy(tmp_path):
    dst = tmp_path / "golden"
    shutil.copytree(GOLDEN, dst)
    return dst


def test_committed_golden_is_clean():
    errors, stats = verify_golden.verify(GOLDEN)
    assert errors == []
    assert stats == {"files": 33, "hashed": 30, "exempt": 3}
    assert "state/files/state.json.d/manifest.json" in verify_golden.INTENTIONALLY_UNHASHED


@pytest.mark.parametrize("bad", [
    "../outside.json", "product/../../outside.json",
    "/etc/passwd",
    pytest.param("C:/Windows/win.ini", marks=pytest.mark.skipif(
        os.name != "nt", reason="Windows drive prefix only escapes on Windows")),
    "product/state_01_initial.json/../../x",
])
def test_safe_fixture_path_rejects_escapes(tmp_path, bad):
    with pytest.raises(ValueError):
        verify_golden.safe_fixture_path(tmp_path, bad)


def test_tampered_manifest_path_rejected(golden_copy):
    manifest_path = golden_copy / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["files"][0]["path"] = "../escape.json"
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    errors, _ = verify_golden.verify(golden_copy)
    assert any("unsafe manifest path" in e for e in errors)


def test_write_sequence_is_strict_and_ordered(golden_copy):
    for index, expected in enumerate(verify_golden.EXPECTED_WRITE_SEQUENCE):
        assert expected["method"] == "POST"
        assert expected["path"].startswith("/api/v2/torrents/")
    writes = json.loads((golden_copy / "qB" / "write_sequence.json").read_text(encoding="utf-8"))
    assert len(writes) == 5
    assert [w["path"] for w in writes] == [w["path"] for w in verify_golden.EXPECTED_WRITE_SEQUENCE]
    assert writes[4]["form"]["deleteFiles"] == "True"

    writes[4]["form"].pop("deleteFiles")
    (golden_copy / "qB" / "write_sequence.json").write_text(json.dumps(writes), encoding="utf-8")
    errors, _ = verify_golden.verify(golden_copy)
    assert any("form=" in e for e in errors)


@pytest.mark.parametrize("mutation", ["swap", "extra", "non_dict", "extra_key", "missing_response"])
def test_write_sequence_tamper_rejected(golden_copy, mutation):
    path = golden_copy / "qB" / "write_sequence.json"
    writes = json.loads(path.read_text(encoding="utf-8"))
    if mutation == "swap":
        writes[0], writes[1] = writes[1], writes[0]
    elif mutation == "extra":
        writes.append(dict(writes[0]))
    elif mutation == "non_dict":
        writes.append("not-an-object")
    elif mutation == "extra_key":
        writes[0]["unexpected"] = 1
    else:
        writes[0].pop("response_text")
    path.write_text(json.dumps(writes), encoding="utf-8")
    errors, _ = verify_golden.verify(golden_copy)
    assert errors


def test_coverage_schema_tamper_rejected(golden_copy):
    cov_path = golden_copy / "coverage.json"
    coverage = json.loads(cov_path.read_text(encoding="utf-8"))
    assert len(coverage) == 18
    coverage[9]["present"] = "true"
    coverage[1]["files"] = ["qB/no_such_*.json"]
    cov_path.write_text(json.dumps(coverage), encoding="utf-8")
    errors, _ = verify_golden.verify(golden_copy)
    assert any("present" in e for e in errors)
    assert any("matched no fixture" in e for e in errors)


def test_coverage_missing_group_and_bad_selection_rejected(golden_copy):
    cov_path = golden_copy / "coverage.json"
    coverage = json.loads(cov_path.read_text(encoding="utf-8"))
    cov_path.write_text(json.dumps(coverage[:-1]), encoding="utf-8")
    inc_path = golden_copy / "qB" / "sync_incremental_pause.json"
    inc = json.loads(inc_path.read_text(encoding="utf-8"))
    inc["selection"] = "largest-change-set"
    inc_path.write_text(json.dumps(inc), encoding="utf-8")
    errors, _ = verify_golden.verify(golden_copy)
    assert any("coverage.json items" in e for e in errors)
    assert any("selection=" in e for e in errors)


def test_receipts_non_ok_and_wait_error_rejected(golden_copy):
    path = golden_copy / "product" / "command_receipts.json"
    receipts = json.loads(path.read_text(encoding="utf-8"))
    receipts[2]["receipt"]["status"] = "error"
    receipts[3]["qb_wait_error"] = "timeout"
    path.write_text(json.dumps(receipts), encoding="utf-8")
    errors, _ = verify_golden.verify(golden_copy)
    assert any("terminal status" in e for e in errors)
    assert any("qb_wait_error" in e for e in errors)


def test_state_generation_evolution_assertions(golden_copy):
    path = golden_copy / "product" / "state_04_paused.json"
    state = json.loads(path.read_text(encoding="utf-8"))
    for torrent in state["torrents"]:
        if torrent["hash"] == verify_golden.HASH_ALPHA:
            torrent["state"] = "stalledUP"
    path.write_text(json.dumps(state), encoding="utf-8")
    (golden_copy / "product" / "state_06_deleted.json").unlink()
    errors, _ = verify_golden.verify(golden_copy)
    assert any("state_04_paused" in e for e in errors)
    assert any("missing required fixture: product/state_06_deleted.json" in e for e in errors)


# ---------------------------------------------------------------------------
# qbctl: purge guard, online flag, wait_until retry semantics
# ---------------------------------------------------------------------------

def test_purge_root_guard(tmp_path):
    inside = tmp_path / "scratch" / "case"
    assert qbctl.validate_purge_root(inside, [tmp_path]) == inside.resolve()
    for bad in (
        tmp_path,
        Path.cwd().anchor,
        Path("relative/purge"),
        tmp_path / ".." / "outside",
    ):
        with pytest.raises(ValueError):
            qbctl.validate_purge_root(bad, [tmp_path])


def test_purge_root_rejects_symlink(tmp_path):
    real = tmp_path / "real"
    real.mkdir()
    link = tmp_path / "link"
    try:
        link.symlink_to(real, target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip("symlinks unavailable on this host")
    with pytest.raises(ValueError):
        qbctl.validate_purge_root(link / "child", [tmp_path])


def test_status_online_false_when_torrents_fails(monkeypatch):
    class FakeQb:
        def version(self):
            return "5.2.3"

        def torrents(self):
            raise RuntimeError("boom")

    env = {"image_prefix": "qb", "machine": "m", "exe": {56590: "C:/qb.exe"}}
    monkeypatch.setattr(qbctl, "active_env", lambda: env)
    monkeypatch.setattr(qbctl.env_registry, "ENVIRONMENTS", {"e2": env})
    monkeypatch.setattr(qbctl.guard, "listening_pid", lambda port: 42)
    monkeypatch.setattr(qbctl.guard, "image_path", lambda pid: "qb/qbittorrent.exe")
    monkeypatch.setattr(qbctl.guard, "check_online", lambda qb: "ok")
    monkeypatch.setattr(qbctl, "qb_for", lambda port: FakeQb())
    info = qbctl.status(56590)
    assert info.online is False
    assert info.connection.startswith("error:")


class FakeClock:
    def __init__(self):
        self.t = 0.0
        self.sleeps: list[float] = []

    def now(self) -> float:
        return self.t

    def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.t += seconds


def test_wait_until_retries_transient_exceptions():
    clock = FakeClock()
    calls = {"n": 0}

    def fn():
        calls["n"] += 1
        if calls["n"] <= 2:
            raise ConnectionResetError("reset")
        return True

    result = qbctl.wait_until(fn, 2.0, "effect", interval=0.5,
                              clock=clock.now, sleep=clock.sleep)
    assert result is True
    assert calls["n"] == 3
    assert len(clock.sleeps) == 2


def test_wait_until_persistent_exception_times_out():
    clock = FakeClock()

    def fn():
        raise RuntimeError("still failing")

    with pytest.raises(TimeoutError, match="still failing"):
        qbctl.wait_until(fn, 1.0, "effect", interval=0.5,
                         clock=clock.now, sleep=clock.sleep)
    assert clock.t >= 1.0


def test_wait_until_false_predicate_times_out():
    clock = FakeClock()
    with pytest.raises(TimeoutError):
        qbctl.wait_until(lambda: False, 0.8, "effect", interval=0.5,
                         clock=clock.now, sleep=clock.sleep)
    assert clock.t >= 0.8


# ---------------------------------------------------------------------------
# proxy: upstream failure path and form redaction
# ---------------------------------------------------------------------------

def _closed_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def test_proxy_upstream_failure_returns_599_and_redacts_form():
    p = proxy.RecordingProxy(_closed_port(), 0).start()
    try:
        port = p._server.server_address[1]
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
        body = b"username=admin&password=s3cret"
        conn.request("POST", "/api/v2/auth/login", body=body, headers={
            "Content-Type": "application/x-www-form-urlencoded",
            "Content-Length": str(len(body)),
        })
        resp = conn.getresponse()
        resp_body = resp.read()
        conn.close()
        assert resp.status == 599
        assert resp_body
        entries = p.entries()
        assert len(entries) == 1
        assert entries[0]["status"] == 599
        assert entries[0]["form"]["password"] == "<redacted>"
        assert entries[0]["form"]["username"] == "admin"
        assert "s3cret" not in json.dumps(entries)
    finally:
        p.stop()


# ---------------------------------------------------------------------------
# product: stale stop flag and wait_web
# ---------------------------------------------------------------------------

def test_start_product_removes_stale_stop_flag(tmp_path, monkeypatch):
    case_dir = tmp_path / "case"
    case_dir.mkdir()
    (case_dir / "stop.flag").write_text("stale", encoding="utf-8")
    cfg = case_dir / "config.yml"
    cfg.write_text("config: {}\n", encoding="utf-8")

    monkeypatch.setattr(product, "write_derived_config",
                        lambda case_dir, **kw: (cfg, 39210))
    monkeypatch.setattr(product, "write_sentinel_runner",
                        lambda case_dir: case_dir / "graceful_stop_runner.py")

    class FakePopen:
        pid = 123456

        def poll(self):
            return None

    monkeypatch.setattr(product.subprocess, "Popen", lambda *a, **k: FakePopen())

    class FakeProc:
        def __init__(self, popen, case, cfg):
            self.pid = popen.pid

        def real_pid(self):
            return self.pid

    monkeypatch.setattr(product.app, "AppProc", FakeProc)

    class FakeSampler:
        def __init__(self, proc, interval=0.2):
            self.samples = []
            self.peak_ws = 0

        def start(self):
            return self

        def stop(self):
            pass

    monkeypatch.setattr(product, "RssSampler", FakeSampler)
    handle = product.start_product(case_dir, qb_port=56590, web_port=39210)
    try:
        assert not (case_dir / "stop.flag").exists()
    finally:
        if handle.log_fh:
            handle.log_fh.close()


def test_wait_web_uses_proc_method_and_never_fakes_success():
    class Proc:
        def __init__(self, result):
            self.result = result
            self.timeout = None

        def wait_web(self, timeout=0):
            self.timeout = timeout
            return self.result

    handle = object.__new__(product.ProductHandle)
    handle.proc = Proc(True)
    assert handle.wait_web(timeout=7.0) is True
    assert handle.proc.timeout == 7.0
    handle.proc = Proc(False)
    assert handle.wait_web(timeout=3.0) is False
    handle.proc = SimpleNamespace()
    assert handle.wait_web() is False


# ---------------------------------------------------------------------------
# golden_diff / qbt_instance
# ---------------------------------------------------------------------------

def test_golden_diff_ignores_readme(tmp_path):
    a = tmp_path / "a"
    b = tmp_path / "b"
    for d in (a, b):
        (d / "sub").mkdir(parents=True)
        (d / "sub" / "x.json").write_text("{}\n", encoding="utf-8")
    (a / "README.md").write_text("hand-written\n", encoding="utf-8")
    assert golden_diff.main(["golden_diff.py", str(a), str(b)]) == 0
    (b / "sub" / "x.json").write_text("{\"changed\": true}\n", encoding="utf-8")
    assert golden_diff.main(["golden_diff.py", str(a), str(b)]) == 1


def test_qbt_instance_docstring_uses_top_level_port(monkeypatch):
    # 解析器只依赖白名单端口，不要求物理 qB EXE 在盘上（CI/Linux 无真机环境）。
    # guard.__getattr__ 会把派生常量回填进模块 globals，须一并交给 monkeypatch 还原。
    fake_env = {
        "primary": 56589, "secondary": 56590,
        "image_prefix": "C:\\Programs\\qBittorrent-testing", "exe": {}, "bt_listen": {},
    }
    guard = qbt_instance.guard
    monkeypatch.setattr(guard, "_ENV_CACHE", {"env": fake_env})
    for attr, value in (
        ("_ENV", fake_env),
        ("WHITELIST_PORTS", (56589, 56590)),
        ("IMAGE_PREFIXES", (fake_env["image_prefix"],)),
        ("EXE", {}),
        ("BT_LISTEN_PORTS", frozenset()),
    ):
        monkeypatch.setattr(guard, attr, value, raising=False)
    doc = qbt_instance.__doc__ or ""
    assert "--port 56590 up" in doc
    assert "up --port" not in doc
    args = qbt_instance.build_parser().parse_args(["--port", "56590", "up"])
    assert args.port == 56590 and args.cmd == "up"


# ---------------------------------------------------------------------------
# baseline_5000: throughput branches and pure statistics
# ---------------------------------------------------------------------------

class FakeHandle:
    def __init__(self, case_dir: Path):
        self.case_dir = case_dir


class FakeQb:
    def __init__(self, values: list[int]):
        self.values = list(values)
        self.calls = 0

    def _call(self, path: str) -> bytes:
        idx = min(self.calls, len(self.values) - 1)
        value = self.values[idx]
        self.calls += 1
        return json.dumps([{"hash": str(i)} for i in range(value)]).encode("utf-8")


@pytest.fixture
def rule_case(tmp_path):
    case_dir = tmp_path / "case"
    log = case_dir / "data" / "logs" / "auto-qb.log"
    log.parent.mkdir(parents=True)
    log.write_text("加载规则 1 条\n", encoding="utf-8")
    return FakeHandle(case_dir)


def test_measure_rule_throughput_no_remaining_target(rule_case):
    qb = FakeQb([21, 21])
    result = baseline_5000.measure_rule_throughput(
        rule_case, qb, warmup=20, target_additional=0, duration_s=1.0,
    )
    assert result["status"] == "no_remaining_target"
    assert result["warmup_tagged"] == 21
    assert result["tagged_at_end"] == 21


def test_measure_rule_throughput_warmup_timeout(rule_case):
    qb = FakeQb([0])
    result = baseline_5000.measure_rule_throughput(
        rule_case, qb, warmup=5, target_additional=5, duration_s=1.0,
        warmup_timeout_s=0.01,
    )
    assert result["status"] == "warmup_timeout"
    assert result["tagged_before_window"] == 0


def test_measure_rule_throughput_no_progress(rule_case, monkeypatch):
    monkeypatch.setattr(baseline_5000.time, "sleep", lambda s: None)
    qb = FakeQb([5])
    result = baseline_5000.measure_rule_throughput(
        rule_case, qb, warmup=5, target_additional=5, duration_s=0.05,
    )
    assert result["status"] == "no_progress"
    assert result["completed_tags_in_window"] == 0


def test_measure_rule_throughput_ok(rule_case, monkeypatch):
    monkeypatch.setattr(baseline_5000.time, "sleep", lambda s: None)
    qb = FakeQb([5, 7])
    result = baseline_5000.measure_rule_throughput(
        rule_case, qb, warmup=5, target_additional=2, duration_s=1.0,
    )
    assert result["status"] == "ok"
    assert result["warmup_tagged"] == 5
    assert result["tagged_at_end"] == 7
    assert result["completed_tags_in_window"] == 2


def test_percentile_and_parse_seconds_edges():
    assert baseline_5000.percentile([], 50) is None
    assert baseline_5000.percentile([5.0], 95) == 5.0
    assert baseline_5000.percentile([1, 2, 3, 4], 50) == 2
    assert baseline_5000.parse_seconds("30S", 1.0) == 30.0
    assert baseline_5000.parse_seconds("2s", 1.0) == 2.0
    assert baseline_5000.parse_seconds(2.5, 1.0) == 2.5
    assert baseline_5000.parse_seconds("bad", 9.0) == 9.0
    assert baseline_5000.parse_seconds(None, 9.0) == 9.0


def test_latency_summary_and_cadence_edges():
    assert baseline_5000.latency_summary([]) == {"samples": 0}
    one = baseline_5000.latency_summary([10.0])
    assert one["samples"] == 1 and one["p95_ms"] == 10.0
    empty = baseline_5000.cadence([], "/sync/maindata")
    assert empty["requests"] == 0 and empty["first_t_s"] is None
    single = baseline_5000.cadence(
        [{"path": "/api/v2/sync/maindata", "t_offset_s": 1.0}], "/sync/maindata",
        gap_threshold_s=1.0,
    )
    assert single["requests"] == 1 and "interval_min_s" not in single
    multi = baseline_5000.cadence(
        [
            {"path": "/api/v2/sync/maindata", "t_offset_s": 0.0},
            {"path": "/api/v2/sync/maindata", "t_offset_s": 2.0},
            {"path": "/api/v2/sync/maindata", "t_offset_s": 2.5},
            {"path": "/api/v2/sync/maindata", "t_offset_s": 10.0},
        ],
        "/sync/maindata", gap_threshold_s=1.0,
    )
    assert multi["requests"] == 4
    assert multi["batches"] == 3
    assert multi["batch_sizes"] == [1, 2, 1]


def test_sample_state_p95_counts_non_200(monkeypatch):
    statuses = iter([200, 500, 200, 200, 200])
    elapsed = iter([0.01, 0.02, 0.03, 0.04, 0.05])
    sizes = iter([10, 20, 30, 40, 50])

    def fake_request(handle, path):
        return next(statuses), next(elapsed), next(sizes)

    monkeypatch.setattr(baseline_5000, "timed_state_request", fake_request)
    monkeypatch.setattr(baseline_5000.time, "sleep", lambda s: None)
    summary = baseline_5000.sample_state_p95(SimpleNamespace(), samples=4)
    assert summary["samples"] == 3
    assert summary["http_statuses"] == [200, 500]
    assert summary["response_bytes_median"] == 35


def test_baseline_main_finally_has_no_return():
    tree = ast.parse(Path(baseline_5000.__file__).read_text(encoding="utf-8"))
    main_fn = next(
        n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "main"
    )
    for node in ast.walk(main_fn):
        if isinstance(node, ast.Try) and node.finalbody:
            for stmt in node.finalbody:
                assert not any(isinstance(x, ast.Return) for x in ast.walk(stmt))