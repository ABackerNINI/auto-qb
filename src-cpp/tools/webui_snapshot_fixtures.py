#!/usr/bin/env python3
"""Frozen WebUI snapshot fixtures for the 8 GET routes that call state_snapshot().

Plan: memory-bank/plans/26-12-26-0713-plan-cpp-acceptance-perf.html (batch 0).

The script starts the real ``auto-qb`` executable against a deterministic
in-process fake qB server, waits for the first full sync, records the raw
response body (and ETag for ``/api/state``) of:

  * ``/api/state`` for every view (default, group, torrent, show)
  * the 8 GET routes that read ``state_snapshot()``: /api/status, /api/state,
    /api/groups, /api/search, /api/stats, /api/categories, /api/tags,
    /api/speed/mode (routes with query parameters get fixed query samples)

``status.version`` is normalized to ``<VERSION>`` before comparison (it comes
from the Python package version baked in at build time, so a release bump would
otherwise cause false reds) and the ETag is recomputed from the normalized
body (FNV-1a 64-bit over the raw bytes, ``W/"<16 hex>"``).

Usage:
  python src-cpp/tools/webui_snapshot_fixtures.py --mode check \
      --exe src-cpp/build/windows-msvc/auto-qb.exe
  python src-cpp/tools/webui_snapshot_fixtures.py --mode capture \
      --exe src-cpp/build/windows-msvc/auto-qb.exe
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import secrets
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
# Web port allocation goes through the repository single source
# (tests/unit/_test_ports.py: bind + rebind self-check).  A private copy of
# free_port here trips tests/unit/test_free_port.py::test_free_port_single_source.
sys.path.insert(0, str(REPO_ROOT / "tests" / "unit"))
import _test_ports as test_ports  # noqa: E402

DEFAULT_FIXTURES = REPO_ROOT / "src-cpp" / "tests" / "fixtures" / "webui_snapshots"
VERSION_PLACEHOLDER = "<VERSION>"

# /api/state 全量样本用 rid=0（既有测试的全量约定：rid=0 -> updated=true, full=true）。
# 另留一条 rid=<当前> 的未变化样本，钉住 updated=false 的响应形状。
ROUTES = [
    ("status", "/api/status"),
    ("state_all", "/api/state?rid=0"),
    ("state_delta", "/api/state?rid=1&view=torrent"),
    ("state_view_group", "/api/state?rid=0&view=group"),
    ("state_view_torrent", "/api/state?rid=0&view=torrent"),
    ("state_view_show", "/api/state?rid=0&view=show"),
    ("state_unchanged", "/api/state?rid={rid}"),
    ("groups", "/api/groups"),
    ("search_all", "/api/search"),
    ("search_q_seed", "/api/search?q=seed"),
    ("search_q_movie_limit2", "/api/search?q=movie&limit=2"),
    ("search_q_negative", "/api/search?q=-tv"),
    ("stats", "/api/stats"),
    ("categories", "/api/categories"),
    ("tags", "/api/tags"),
    ("tags_exclude_auto", "/api/tags?exclude_auto=1"),
    ("speed_mode", "/api/speed/mode"),
]


def fnv1a_64_hex(data: bytes) -> str:
    h = 0xCBF29CE484222325
    for byte in data:
        h ^= byte
        h = (h * 0x100000001B3) & 0xFFFFFFFFFFFFFFFF
    return f"{h:016x}"


def make_torrent(hash_: str, *, name: str, state: str, category: str = "",
                 tags: str = "", tracker: str = "https://tracker.example/announce",
                 **overrides) -> dict:
    item = {
        "name": name,
        "hash": hash_,
        "infohash_v1": hash_,
        "infohash_v2": "",
        "save_path": "/downloads",
        "content_path": f"/downloads/{hash_}/content.mkv",
        "root_path": f"/downloads/{hash_}",
        "category": category,
        "comment": "",
        "created_by": "qbittorrent/5.2.3",
        "tags": tags,
        "state": state,
        "tracker": tracker,
        "size": 1073741824,
        "total_size": 1073741824,
        "total_wasted": 0,
        "amount_left": 0,
        "downloaded": 1073741824,
        "uploaded": 524288000,
        "dlspeed": 0,
        "dl_limit": -1,
        "up_limit": -1,
        "added_on": 1700000000,
        "completion_on": 1700000100,
        "seeding_time": 3600,
        "seeding_time_limit": -2,
        "eta": 8640000,
        "progress": 1.0,
        "ratio": 0.5,
        "ratio_limit": -2.0,
        "availability": 1.0,
        "priority": 0,
        "num_seeds": 2,
        "num_complete": 5,
        "connections_count": 3,
        "connections_limit": 500,
        "pieces_have": 16,
        "pieces_num": 16,
        "piece_size": 67108864,
        "trackers_count": 1,
        "auto_tmm": False,
        "seq_dl": False,
        "super_seeding": False,
        "force_start": False,
        "private": False,
        "has_metadata": True,
        "has_tracker_error": False,
        "has_tracker_warning": False,
    }
    item.update(overrides)
    return item


def build_scenarios() -> list[dict]:
    mixed_torrents = {
        "seed-00": make_torrent(
            "seed-00",
            name='Seed "00" \\ 中文 — 首个种子',
            state="pausedUP",
            category="Movies",
            tags="tag-a, tag-b",
            tracker="https://alice:secret@tracker.example/announce?passkey=abc&keep=1",
            comment="https://bob:pw@comment.example/x?PASSKEY=comment-secret#frag",
            progress=0.5,
            ratio=1.25,
            downloaded=536870912,
            uploaded=671088640,
            amount_left=536870912,
            completion_on=-1,
            dl_limit=1024,
            up_limit=2048,
        ),
        "seed-01": make_torrent(
            "seed-01", name="Seed 01", state="PAUSED_dl",
            category="Movies", tags="tag-a", ratio=0.0,
            created_by="MAGNET:?xt=urn:btih:abc&custom=FIXTURE-MAGNET-SECRET"
                       "&tr=https%3A%2F%2Ftracker.example%2Fannounce"
                       "%3Fpasskey%3DFIXTURE-TRACKER-SECRET"),
        "seed-02": make_torrent("seed-02", name="Seed 02", state="PausedUp",
                                category="TV", tags=""),
        "seed-03": make_torrent("seed-03", name='Seed 03 "quoted"', state="downloading",
                                category="", tags="tag-c", save_path="/downloads/incoming"),
        "seed-04": make_torrent("seed-04", name="Seed 04", state="uploading",
                                category="TV", tags="tag-b"),
        "seed-05": make_torrent("seed-05", name="Seed 05", state="stalledDL",
                                category="", tags="", tracker="https://tracker2.example/announce"),
    }
    mixed_categories = {
        "Movies": {"savePath": "/downloads/movies"},
        "TV": {"savePath": "/downloads/tv"},
    }
    mixed_tags = ["tag-a", "tag-b", "tag-c"]
    return [
        {
            "name": "empty",
            "torrents": {},
            "categories": {},
            "tags": [],
            "expect": {"torrents": 0, "groups": 0, "paused": False},
        },
        {
            "name": "mixed",
            "torrents": mixed_torrents,
            "categories": mixed_categories,
            "tags": mixed_tags,
            "expect": {"torrents": 6, "groups": 2, "paused": False},
            "delta": {
                "rid": 2,
                "full_update": False,
                "torrents": {
                    "seed-01": {
                        "comment": "https://delta-user:delta-pass@delta.example"
                                   "/announce?passkey=DELTA-SECRET",
                    },
                },
            },
        },
    ]


class FakeQb:
    """Minimal deterministic qB HTTP stub for one scenario payload."""

    def __init__(self, payload: dict, delta: dict | None = None):
        self.payload = payload
        self.delta = delta
        self.delta_sent = False
        self.requests: list[tuple[str, str]] = []
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):  # noqa: D401 - silence access log
                pass

            def _send(self, status: int, body: bytes = b"",
                      content_type: str = "application/json"):
                self.send_response(status)
                if body:
                    self.send_header("Content-Type", content_type)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                if body:
                    self.wfile.write(body)

            def do_POST(self):  # noqa: N802 - BaseHTTPRequestHandler API
                length = int(self.headers.get("Content-Length", "0") or "0")
                raw = self.rfile.read(length).decode("utf-8", "replace")
                outer.requests.append(("POST", self.path))
                if self.path == "/api/v2/auth/login":
                    self._send(204)
                    return
                if self.path == "/api/v2/sync/maindata":
                    params = dict(
                        pair.split("=", 1) for pair in raw.split("&") if "=" in pair
                    )
                    rid = params.get("rid", "0")
                    if rid in ("0", ""):
                        self._send(200, json.dumps(outer.payload, ensure_ascii=False).encode("utf-8"))
                    elif outer.delta is not None and not outer.delta_sent:
                        outer.delta_sent = True
                        self._send(200, json.dumps(outer.delta, ensure_ascii=False).encode("utf-8"))
                    else:
                        self._send(200, json.dumps(
                            {"rid": 2 if outer.delta else 1, "full_update": False}
                        ).encode("utf-8"))
                    return
                self._send(404, b"{}")

            def do_GET(self):  # noqa: N802 - BaseHTTPRequestHandler API
                outer.requests.append(("GET", self.path))
                path = self.path.split("?", 1)[0]
                if path == "/api/v2/app/webapiVersion":
                    self._send(200, b'"2.11.4"')
                    return
                if path == "/api/v2/torrents/info":
                    self._send(200, b"[]")
                    return
                if path == "/api/v2/transfer/info":
                    self._send(200, b'{"dl_info_speed":0,"up_info_speed":0,'
                                    b'"dl_info_data":0,"up_info_data":0}')
                    return
                if path in ("/api/v2/torrents/files", "/api/v2/torrents/trackers"):
                    self._send(200, b"[]")
                    return
                self._send(404, b"{}")

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.port = self.server.server_address[1]
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)

    def __enter__(self):
        self.thread.start()
        return self

    def __exit__(self, *exc):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=5)


def http_get(url: str, timeout: float = 10.0, token: str = ""):
    request = urllib.request.Request(url)
    if token:
        request.add_header("Authorization", "Bearer " + token)
    try:
        with urllib.request.urlopen(request, timeout=timeout) as resp:
            return resp.status, dict(resp.headers.items()), resp.read()
    except Exception:  # noqa: BLE001 - readiness polling
        return None, {}, b""


def config_text(qb_port: int, web_port: int, data_dir: Path, token: str) -> str:
    return f"""config:
    schema_version: 8
    qbittorrent:
        host: 127.0.0.1
        port: {qb_port}
        username: ""
        password: ""
    data_dir: "{data_dir.as_posix()}"
    main_tick: 2S
    sync_interval: 2S
    state_save_interval: 30S
    interval: 60S
    log:
        level: INFO
    grouping:
        enabled: false
    web:
        enabled: true
        host: 127.0.0.1
        port: {web_port}
        token: "{token}"
        skip_local_verify: false
    notify:
        enabled: false
"""


def capture_scenario(exe: Path, scenario: dict) -> dict[str, dict]:
    """Run the binary once for one scenario and capture all route bodies."""
    payload = {
        "rid": 1,
        "full_update": True,
        "torrents": scenario["torrents"],
        "categories": scenario["categories"],
        "tags": scenario["tags"],
    }
    expect = scenario["expect"]
    captured: dict[str, dict] = {}
    with FakeQb(payload, scenario.get("delta")) as qb, tempfile.TemporaryDirectory(prefix="aqb-fix-") as tmp:
        work = Path(tmp)
        web_port = test_ports.free_port()
        token = secrets.token_urlsafe(24)
        cfg = work / "config.yml"
        cfg.write_text(config_text(qb.port, web_port, work / "data", token), encoding="utf-8")
        log_path = work / "product.log"
        log_file = log_path.open("wb")
        env = os.environ.copy()
        env["PATH"] = str(exe.parent) + os.pathsep + env.get("PATH", "")
        env["AQB_WEB_STATIC_DIR"] = str(work / "no-static")
        proc = subprocess.Popen(
            [str(exe), str(cfg)],
            cwd=str(work),
            stdout=log_file,
            stderr=subprocess.STDOUT,
            env=env,
        )
        base = f"http://127.0.0.1:{web_port}"
        try:
            deadline = time.monotonic() + 60
            ready = False
            while time.monotonic() < deadline:
                if proc.poll() is not None:
                    break
                status, _, body = http_get(base + "/api/status", timeout=3, token=token)
                if status == 200:
                    try:
                        data = json.loads(body)
                    except Exception:  # noqa: BLE001
                        data = {}
                    if (data.get("search_rev", 0) >= 1
                            and data.get("torrents") == expect["torrents"]
                            and data.get("groups") == expect["groups"]
                            and data.get("paused") == expect["paused"]):
                        ready = True
                        break
                time.sleep(0.05)
            if not ready:
                log_file.close()
                tail = log_path.read_text(encoding="utf-8", errors="replace")[-3000:]
                raise RuntimeError(f"scenario {scenario['name']} not ready: {tail}")
            if scenario.get("delta"):
                # The second maindata sync delivers a credential-bearing patch;
                # wait until /api/state?rid=1 exposes it before capturing.
                delta_deadline = time.monotonic() + 30
                delta_ready = False
                while time.monotonic() < delta_deadline:
                    _, _, body = http_get(base + "/api/state?rid=1", timeout=5, token=token)
                    try:
                        data = json.loads(body)
                    except Exception:  # noqa: BLE001 - readiness polling
                        data = {}
                    if (data.get("updated") is True
                            and data.get("rid") == scenario["delta"]["rid"]):
                        delta_ready = True
                        break
                    time.sleep(0.05)
                if not delta_ready:
                    log_file.close()
                    tail = log_path.read_text(encoding="utf-8", errors="replace")[-3000:]
                    raise RuntimeError(f"scenario {scenario['name']} delta not ready: {tail}")
            _, _, all_body = http_get(base + "/api/state?rid=0", timeout=20, token=token)
            current_rid = json.loads(all_body).get("rid", 1)
            for slug, path in ROUTES:
                path = path.format(rid=current_rid)
                status, headers, body = http_get(base + path, timeout=20, token=token)
                if status is None:
                    raise RuntimeError(f"{scenario['name']} {path} request failed")
                header_map = {k.lower(): v for k, v in headers.items()}
                raw_etag = header_map.get("etag")
                normalized = normalize_body(body)
                if raw_etag is not None:
                    expected_raw = 'W/"' + fnv1a_64_hex(body) + '"'
                    if raw_etag != expected_raw:
                        raise RuntimeError(
                            f"{scenario['name']} {path} raw ETag mismatch: "
                            f"{raw_etag} != {expected_raw}"
                        )
                etag = None
                if raw_etag is not None:
                    etag = 'W/"' + fnv1a_64_hex(normalized) + '"'
                captured[slug] = {
                    "path": path,
                    "status": status,
                    "etag": etag,
                    "body": normalized,
                }
        finally:
            if proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=15)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait(timeout=5)
            log_file.close()
    return captured


def normalize_body(raw: bytes) -> bytes:
    """Replace the baked package version with a placeholder (textual replace)."""
    text = raw.decode("utf-8")
    try:
        obj = json.loads(text)
    except Exception:  # noqa: BLE001 - non-JSON bodies are compared verbatim
        return raw
    version_value = None
    if isinstance(obj, dict):
        status = obj.get("status")
        if isinstance(status, dict) and isinstance(status.get("version"), str):
            version_value = status["version"]
        elif isinstance(obj.get("version"), str):
            version_value = obj["version"]
    if version_value is None:
        return raw
    token = '"version":' + json.dumps(version_value, ensure_ascii=False)
    replacement = '"version":"' + VERSION_PLACEHOLDER + '"'
    if text.count(token) != 1:
        raise RuntimeError(f"unexpected version token count for {version_value!r}")
    return text.replace(token, replacement, 1).encode("utf-8")


def run_all(exe: Path) -> dict[str, dict[str, dict]]:
    return {sc["name"]: capture_scenario(exe, sc) for sc in build_scenarios()}


def capture_mode(exe: Path, fixtures_dir: Path) -> int:
    results = run_all(exe)
    manifest = {"format": 1, "version_placeholder": VERSION_PLACEHOLDER, "captures": []}
    for scenario, routes in results.items():
        scenario_dir = fixtures_dir / scenario
        scenario_dir.mkdir(parents=True, exist_ok=True)
        for slug, item in routes.items():
            rel = f"{scenario}/{slug}.body"
            (fixtures_dir / rel).write_bytes(item["body"])
            manifest["captures"].append({
                "scenario": scenario,
                "slug": slug,
                "path": item["path"],
                "status": item["status"],
                "etag": item["etag"],
                "file": rel,
                "sha256": hashlib.sha256(item["body"]).hexdigest(),
            })
    (fixtures_dir / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"captured {len(manifest['captures'])} route bodies into {fixtures_dir}")
    return 0


def check_mode(exe: Path, fixtures_dir: Path) -> int:
    manifest_path = fixtures_dir / "manifest.json"
    if not manifest_path.is_file():
        print(f"[FAIL] missing fixture manifest: {manifest_path}", file=sys.stderr)
        return 1
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    expected = {}
    for entry in manifest.get("captures", []):
        expected[(entry["scenario"], entry["slug"])] = entry
    results = run_all(exe)
    expected_keys = {(sc["name"], slug) for sc in build_scenarios() for slug, _ in ROUTES}
    failures = 0
    checked = 0
    missing_from_manifest = expected_keys - set(expected)
    extra_in_manifest = set(expected) - expected_keys
    for scenario, slug in sorted(missing_from_manifest):
        print(f"[FAIL] {scenario}/{slug}: missing from fixture manifest", file=sys.stderr)
        failures += 1
    for scenario, slug in sorted(extra_in_manifest):
        print(f"[FAIL] {scenario}/{slug}: manifest entry not in ROUTES/scenarios", file=sys.stderr)
        failures += 1
    for (scenario, slug), entry in expected.items():
        item = results.get(scenario, {}).get(slug)
        if item is None:
            print(f"[FAIL] {scenario}/{slug}: not captured", file=sys.stderr)
            failures += 1
            continue
        checked += 1
        frozen = (fixtures_dir / entry["file"]).read_bytes()
        digest = hashlib.sha256(frozen).hexdigest()
        if digest != entry.get("sha256"):
            failures += 1
            print(f"[FAIL] {scenario}/{slug} frozen file sha256 {digest} != manifest {entry.get('sha256')}",
                  file=sys.stderr)
        if frozen != item["body"]:
            failures += 1
            pos = next(
                (i for i, (a, b) in enumerate(zip(frozen, item["body"])) if a != b),
                min(len(frozen), len(item["body"])),
            )
            print(f"[FAIL] {scenario}/{slug} body differs at byte {pos} "
                  f"(frozen {len(frozen)} B, now {len(item['body'])} B)", file=sys.stderr)
            print(f"  frozen: {frozen[max(0, pos - 40):pos + 60]!r}", file=sys.stderr)
            print(f"  now   : {item['body'][max(0, pos - 40):pos + 60]!r}", file=sys.stderr)
        if entry.get("etag") != item["etag"]:
            failures += 1
            print(f"[FAIL] {scenario}/{slug} etag {entry.get('etag')} != {item['etag']}",
                  file=sys.stderr)
        if entry.get("status") != item["status"]:
            failures += 1
            print(f"[FAIL] {scenario}/{slug} status {entry.get('status')} != {item['status']}",
                  file=sys.stderr)
    if checked == 0:
        failures += 1
        print("[FAIL] webui_snapshot_fixtures: no captures checked", file=sys.stderr)
    print(f"webui_snapshot_fixtures: checked {checked} captures, {failures} failure(s)")
    return 0 if failures == 0 else 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--exe", required=True, help="path to the built auto-qb executable")
    parser.add_argument("--mode", choices=("capture", "check"), default="check")
    parser.add_argument("--fixtures-dir", default=str(DEFAULT_FIXTURES))
    args = parser.parse_args(argv)
    exe = Path(args.exe).resolve()
    if not exe.is_file():
        print(f"[FAIL] executable not found: {exe}", file=sys.stderr)
        return 1
    fixtures_dir = Path(args.fixtures_dir).resolve()
    if args.mode == "capture":
        return capture_mode(exe, fixtures_dir)
    return check_mode(exe, fixtures_dir)


if __name__ == "__main__":
    raise SystemExit(main())
