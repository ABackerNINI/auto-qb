#!/usr/bin/env python3
"""Frozen WebUI snapshot fixtures + Python/C++ parity diff for the WebUI routes.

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

Modes:
  * ``capture`` / ``check``: freeze-route body snapshots for the C++ binary
    (CTest default face; ``check`` is the gate).  ``check`` also enforces the
    cross-backend contract shapes (B1/B3/B8/B9) on the captured responses,
    so a regression cannot pass by re-capturing the frozen fixtures.
  * ``parity``: side-by-side HTTP capture of the Python product and the C++
    binary, then an offline structured diff.  It is NOT part of the CTest
    default face.  Known contract differences are registered in the allowlist
    JSON; findings there are listed as exemptions in the report, while anything
    unlisted exits non-zero.  ``--strict`` ignores the allowlist and reports
    every finding.  Volatile fields (version / rid / rev / ts / date / search
    building timing) are skipped; bool/number/string/null/array/object are
    typed strictly, and null semantics are reported separately.

Usage:
  python src-cpp/tools/webui_snapshot_fixtures.py --mode check \
      --exe src-cpp/build/windows-msvc/auto-qb.exe
  python src-cpp/tools/webui_snapshot_fixtures.py --mode capture \
      --exe src-cpp/build/windows-msvc/auto-qb.exe
  python src-cpp/tools/webui_snapshot_fixtures.py --mode parity \
      --exe src-cpp/build/windows-msvc/auto-qb.exe [--python ...] \
      [--allowlist ...] [--report parity-report.json] [--strict]
"""
from __future__ import annotations

import argparse
import contextlib
import fnmatch
import hashlib
import importlib.util
import json
import os
import secrets
import shutil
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
DEFAULT_ALLOWLIST = REPO_ROOT / "src-cpp" / "tools" / "webui_parity_allowlist.json"
VERSION_PLACEHOLDER = "<VERSION>"

# 纯时序/版本号 volatile 字段: 值不参与两端比对。注意 server/totals 不在此列
# (status 顶层缺这两键是待登记的真实契约差异, 见 allowlist B1)。
VOLATILE_KEYS = {"version", "rid", "updated", "search_rev", "rev", "ts", "date", "etag", "building"}

# /api/state 全量样本用 rid=0（既有测试的全量约定：rid=0 -> updated=true, full=true）。
# 另留一条 rid=<当前> 的未变化样本，钉住 updated=false 的响应形状。
ROUTES = [
    ("status", "/api/status"),
    ("state_all", "/api/state?rid=0"),
    ("state_delta", "/api/state?rid={prev_rid}&view=torrent"),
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


def make_torrent(
    hash_: str,
    *,
    name: str,
    state: str,
    category: str = "",
    tags: str = "",
    tracker: str = "https://tracker.example/announce",
    **overrides
) -> dict:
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
        "upspeed": 0,
        "completed": 1073741824,
        "f_l_piece_prio": False,
        "inactive_seeding_time_limit": -1,
        "share_limit_action": -1,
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
        "seed-00":
            make_torrent(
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
        "seed-01":
            make_torrent(
                "seed-01",
                name="Seed 01",
                state="PAUSED_dl",
                category="Movies",
                tags="tag-a",
                ratio=0.0,
                created_by="MAGNET:?xt=urn:btih:abc&custom=FIXTURE-MAGNET-SECRET"
                "&tr=https%3A%2F%2Ftracker.example%2Fannounce"
                "%3Fpasskey%3DFIXTURE-TRACKER-SECRET"
            ),
        "seed-02":
            make_torrent("seed-02", name="Seed 02", state="PausedUp", category="TV", tags=""),
        "seed-03":
            make_torrent(
                "seed-03",
                name='Seed 03 "quoted"',
                state="downloading",
                category="",
                tags="tag-c",
                save_path="/downloads/incoming"
            ),
        "seed-04":
            make_torrent("seed-04", name="Seed 04", state="uploading", category="TV", tags="tag-b"),
        "seed-05":
            make_torrent(
                "seed-05",
                name="Seed 05",
                state="stalledDL",
                category="",
                tags="",
                tracker="https://tracker2.example/announce"
            ),
        # Issue 26-12-31-0446: multiple literal '@' in authority + percent-encoded
        # userinfo, so the parity capture pins both redaction branches.
        "seed-06":
            make_torrent(
                "seed-06",
                name="Seed 06",
                state="uploading",
                category="TV",
                tags="",
                tracker="https://user:p@ssword@tracker.example/announce?passkey=abc&keep=1",
                comment="https://u%3Ap%40comment.example/x?PASSKEY=comment-secret#frag",
            ),
    }
    mixed_categories = {
        "Movies": {
            "savePath": "/downloads/movies"
        },
        "TV": {
            "savePath": "/downloads/tv"
        },
    }
    mixed_tags = ["tag-a", "tag-b", "tag-c"]
    return [
        {
            "name": "empty",
            "torrents": {},
            "categories": {},
            "tags": [],
            "expect": {
                "torrents": 0,
                "groups": 0,
                "paused": False
            },
        },
        {
            "name": "mixed",
            "torrents": mixed_torrents,
            "categories": mixed_categories,
            "tags": mixed_tags,
            "expect": {
                "torrents": 7,
                "groups": 0,
                "paused": False
            },
            "delta":
                {
                    "rid": 2,
                    "full_update": False,
                    "torrents":
                        {
                            "seed-01":
                                {
                                    "comment":
                                        "https://delta-user:delta-pass@delta.example"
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

            def _send(self, status: int, body: bytes = b"", content_type: str = "application/json"):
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
                path = self.path.split("?", 1)[0]
                if path == "/api/v2/auth/login":
                    self._send(204)
                    return
                if path == "/api/v2/sync/maindata":
                    params = dict(pair.split("=", 1) for pair in raw.split("&") if "=" in pair)
                    rid = params.get("rid", "0")
                    if rid in ("0", ""):
                        self._send(200, json.dumps(outer.payload, ensure_ascii=False).encode("utf-8"))
                    elif outer.delta is not None and not outer.delta_sent:
                        outer.delta_sent = True
                        self._send(200, json.dumps(outer.delta, ensure_ascii=False).encode("utf-8"))
                    else:
                        self._send(
                            200,
                            json.dumps({
                                "rid": 2 if outer.delta else 1,
                                "full_update": False
                            }).encode("utf-8")
                        )
                    return
                # qbittorrent-api 按种子拉取文件/种子表(POST 形态); 两端共用同一份空表。
                if path in ("/api/v2/torrents/files", "/api/v2/torrents/trackers"):
                    self._send(200, b"[]")
                    return
                self._send(404, b"{}")

            def do_GET(self):  # noqa: N802 - BaseHTTPRequestHandler API
                outer.requests.append(("GET", self.path))
                path = self.path.split("?", 1)[0]
                # 裸文本版本号(不带内嵌引号): qbittorrent-api 走 packaging.version
                # 解析, 带引号的 JSON 字面量会 InvalidVersion 抛 500。
                if path == "/api/v2/app/webapiVersion":
                    self._send(200, b"2.11.4", "text/plain")
                    return
                if path == "/api/v2/app/version":
                    self._send(200, b"5.0.3", "text/plain")
                    return
                if path == "/api/v2/torrents/info":
                    self._send(200, b"[]")
                    return
                if path == "/api/v2/torrents/categories":
                    self._send(200, json.dumps(outer.payload.get("categories", {})).encode("utf-8"))
                    return
                if path == "/api/v2/torrents/tags":
                    self._send(200, json.dumps(outer.payload.get("tags", [])).encode("utf-8"))
                    return
                if path == "/api/v2/transfer/info":
                    self._send(200, b'{"dl_info_speed":0,"up_info_speed":0,'
                               b'"dl_info_data":0,"up_info_data":0}')
                    return
                if path in ("/api/v2/transfer/uploadLimit", "/api/v2/transfer/downloadLimit"):
                    # -1 = unlimited (qB 口径); 0 会被两端各自归一化成不同的"已限速"形状。
                    self._send(200, b"-1", "text/plain")
                    return
                if path == "/api/v2/transfer/speedLimitsMode":
                    self._send(200, b"0", "text/plain")
                    return
                if path == "/api/v2/app/preferences":
                    self._send(200, b"{}")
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


# After terminate() + wait() on Windows, handles on the product's own log
# (data/logs/auto-qb.log) and filesystem/AV filters can linger briefly, so an
# immediate rmtree raises PermissionError [WinError 32] and aborts the run
# before the parity report is written (issue 26-12-31-0649).  Cleanup retries
# with a short linear backoff; if the directory is still locked after the last
# attempt it is left in place with a warning instead of raising, so a
# successful capture is never lost to cleanup.
TEMP_CLEANUP_ATTEMPTS = 8
TEMP_CLEANUP_BACKOFF = 0.1  # seconds, multiplied by attempt number


def _remove_tree_with_retry(path: Path) -> bool:
    for attempt in range(TEMP_CLEANUP_ATTEMPTS):
        try:
            shutil.rmtree(path)
            return True
        except FileNotFoundError:
            return True
        except OSError as exc:
            if attempt + 1 >= TEMP_CLEANUP_ATTEMPTS:
                print(
                    f"[warn] temp dir cleanup failed, left in place: {path} ({exc})",
                    file=sys.stderr,
                )
                return False
            time.sleep(TEMP_CLEANUP_BACKOFF * (attempt + 1))
    return False


@contextlib.contextmanager
def temp_workdir(prefix: str):
    """Create a temporary work dir and remove it with Windows-safe retries."""
    path = Path(tempfile.mkdtemp(prefix=prefix))
    try:
        yield path
    finally:
        _remove_tree_with_retry(path)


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
    with FakeQb(payload, scenario.get("delta")) as qb, temp_workdir("aqb-fix-") as work:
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
                    if (
                        data.get("search_rev", 0) >= 1 and data.get("torrents") == expect["torrents"] and
                        data.get("groups") == expect["groups"] and data.get("paused") == expect["paused"]
                    ):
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
                    if (data.get("updated") is True and data.get("rid") == scenario["delta"]["rid"]):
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
                path = parity_route_path(path, current_rid)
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


# ---------------------------------------------------------------------------
# Parity mode: Python product vs C++ binary, side-by-side HTTP capture + diff.
# ---------------------------------------------------------------------------


def resolve_python_cmd(explicit: str | None) -> list[str]:
    """Resolve the Python interpreter used to launch the Python product.

    Order: explicit ``--python`` path -> running interpreter -> repo ``.venv``
    copy.  Returns an argv list (a single executable path); shell wrappers are
    intentionally not supported here.
    """
    venv_dir = Path(".venv") / ("Scripts" if os.name == "nt" else "bin")
    venv_name = "python.exe" if os.name == "nt" else "python"
    candidates: list[str] = []
    if explicit:
        candidates.append(explicit)
    candidates.append(sys.executable)
    venv_py = REPO_ROOT / venv_dir / venv_name
    if venv_py.is_file():
        candidates.append(str(venv_py))
    for cand in candidates:
        if cand and Path(cand).is_file():
            return [cand]
    return [sys.executable]


def parity_route_path(path: str, rid) -> str:
    """Render rid-bearing routes against this backend's current revision.

    Both backends expose an integer revision counter, so the renderer is shared
    by the C++ capture and the Python capture to keep the two sides on the same
    rid cursor:

    - ``{rid}`` placeholders (unchanged sample) are filled with the current rid.
    - The ``{prev_rid}`` placeholder in the delta route is rendered against the
      previous generation (``rid - 1``), so both backends replay the last patch
      and return a windowed ``delta``/``removed`` body for shape comparison.
      When the scenario has only one generation, ``rid - 1`` clamps to ``0``,
      which is a full fetch on both sides.
    - Routes that hardcode ``rid=0`` stay ``0`` (a full-fetch request):
      substituting that one would make the backend see a matching rid and return
      a zero-array unchanged payload.
    """
    prev_rid = max(0, int(rid) - 1)
    return path.format(rid=rid, prev_rid=prev_rid)


def _safe_json(body: bytes):
    try:
        return json.loads(body)
    except Exception:  # noqa: BLE001 - non-JSON bodies stay verbatim
        return None


#: traffic 快照首次发布等待上限(秒)。新注册全局任务 next_run=now, 首轮主循环即跑
#: (taskqueue 入队口径), 这里只留冷启动调度余量; 超时给明确报错, 不静默落到种子态。
TRAFFIC_SNAPSHOT_TIMEOUT = 20.0


def traffic_snapshot_published(traffic: object) -> bool:
    """`/api/status` 的 traffic 段是否已过初始种子、完成首次快照发布。

    初始种子(webui/runtime.py)是 state=disabled / source.state=ok / periods=[] /
    ts=0.0 / date=""; traffic_snapshot 模块首次 refresh 经 `_publish` 一定打非零 ts、
    填 date(stale / ok / off 分支都走同一点, 段值不同不影响判据)。就绪标记取 ts/date:
    不能用 source.state(种子与 ok 发布都是 ok), 也不能用 periods(off 分支清空)。
    """
    if not isinstance(traffic, dict):
        return False
    ts = traffic.get("ts")
    if isinstance(ts, bool) or not isinstance(ts, (int, float)) or ts == 0:
        return False
    return bool(traffic.get("date"))


def capture_python(scenario: dict, python_cmd: list[str], timeout: float = 60.0) -> dict[str, dict]:
    """Run the Python product once for one scenario and capture all route bodies."""
    payload = {
        "rid": 1,
        "full_update": True,
        "torrents": scenario["torrents"],
        "categories": scenario["categories"],
        "tags": scenario["tags"],
    }
    expect = scenario["expect"]
    captured: dict[str, dict] = {}
    with FakeQb(payload, scenario.get("delta")) as qb, \
            temp_workdir("aqb-par-") as work:
        web_port = test_ports.free_port()
        token = secrets.token_urlsafe(24)
        cfg = work / "config.yml"
        cfg.write_text(config_text(qb.port, web_port, work / "data", token), encoding="utf-8")
        log_path = work / "product.log"
        log_file = log_path.open("wb")
        env = os.environ.copy()
        src = REPO_ROOT / "src"
        if src.is_dir():
            env["PYTHONPATH"] = str(src) + os.pathsep + env.get("PYTHONPATH", "")
        env["PYTHONIOENCODING"] = "utf-8"
        proc = subprocess.Popen(
            python_cmd + ["-m", "auto_qb", str(cfg)],
            cwd=str(work),
            stdout=log_file,
            stderr=subprocess.STDOUT,
            env=env,
        )
        base = f"http://127.0.0.1:{web_port}"
        try:
            deadline = time.monotonic() + timeout
            ready = False
            while time.monotonic() < deadline:
                if proc.poll() is not None:
                    break
                status, _, body = http_get(base + "/api/status", timeout=3, token=token)
                if status == 200:
                    try:
                        data = json.loads(body)
                    except Exception:  # noqa: BLE001 - readiness polling
                        data = {}
                    if (
                        data.get("search_rev", 0) >= 1 and data.get("torrents") == expect["torrents"] and
                        data.get("groups") == expect["groups"] and data.get("paused") == expect["paused"]
                    ):
                        ready = True
                        break
                time.sleep(0.05)
            if not ready:
                log_file.close()
                tail = log_path.read_text(encoding="utf-8", errors="replace")[-3000:]
                raise RuntimeError(
                    f"python scenario {scenario['name']} not ready: {tail}\n"
                    f"qb requests: {qb.requests}"
                )
            # Wait for the traffic snapshot's first publication before capturing
            # any route. The Python side starts from the initial seed
            # (disabled/ok/periods=[]) and the traffic_snapshot task's first
            # refresh publishes the steady-state view; the C++ side projects a
            # stale/source_missing fallback in that startup window, so an early
            # capture compares two different boot states (issue 26-12-31-0647).
            traffic_deadline = time.monotonic() + TRAFFIC_SNAPSHOT_TIMEOUT
            traffic_ready = False
            last_traffic: object = None
            while time.monotonic() < traffic_deadline:
                if proc.poll() is not None:
                    break
                _, _, body = http_get(base + "/api/status", timeout=3, token=token)
                data = _safe_json(body) or {}
                last_traffic = data.get("traffic")
                if traffic_snapshot_published(last_traffic):
                    traffic_ready = True
                    break
                time.sleep(0.05)
            if not traffic_ready:
                log_file.close()
                tail = log_path.read_text(encoding="utf-8", errors="replace")[-3000:]
                raise RuntimeError(
                    f"python scenario {scenario['name']} traffic snapshot not "
                    f"published: traffic={last_traffic!r}\n{tail}"
                )
            if scenario.get("delta"):
                # Wait until the second maindata patch is visible in the full view.
                # 响应边界脱敏(issue 26-12-30-1606 / parity B5)后 comment 明文不再
                # 出现在 /api/state 中: 直接等待 C++ 侧同口径掩码值, 既确认增量已落盘
                # 又守住掩码正确性, 不依赖 rid 推进时机(Python rid 为毫秒时间戳)。
                want = "https://***@delta.example/announce?passkey=***"
                delta_deadline = time.monotonic() + 30
                delta_ready = False
                last_comment = ""
                while time.monotonic() < delta_deadline:
                    _, _, body = http_get(base + "/api/state?rid=0", timeout=5, token=token)
                    try:
                        data = json.loads(body)
                    except Exception:  # noqa: BLE001 - readiness polling
                        data = {}
                    torrents = data.get("torrents") or []
                    for row in torrents:
                        if isinstance(row, dict) and row.get("hash") == "seed-01":
                            last_comment = row.get("comment") or ""
                            if last_comment == want:
                                delta_ready = True
                                break
                    if delta_ready:
                        break
                    time.sleep(0.05)
                if not delta_ready:
                    raise RuntimeError(
                        f"python scenario {scenario['name']} delta not ready: "
                        f"comment={last_comment!r} want={want!r}"
                    )
            _, _, all_body = http_get(base + "/api/state?rid=0", timeout=20, token=token)
            current_rid = json.loads(all_body).get("rid", 1)
            for slug, path in ROUTES:
                path = parity_route_path(path, current_rid)
                status, _, body = http_get(base + path, timeout=20, token=token)
                if status is None:
                    raise RuntimeError(f"{scenario['name']} {path} python request failed")
                normalized = normalize_body(body)
                captured[slug] = {
                    "path": path,
                    "status": status,
                    "body": normalized,
                    "json": _safe_json(normalized),
                }
            captured["__qb_requests__"] = {"requests": list(qb.requests)}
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


def _classify(value) -> str:
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "bool"
    if isinstance(value, (int, float)):
        return "number"
    if isinstance(value, str):
        return "string"
    if isinstance(value, list):
        return "array"
    if isinstance(value, dict):
        return "object"
    return "?"


def _diff_value(route: str, path: str, a, b, findings: list[dict]) -> None:
    ta, tb = _classify(a), _classify(b)
    if ta != tb:
        findings.append(
            {
                "route": route,
                "path": path,
                "kind": "type",
                "py": ta,
                "cpp": tb,
                "detail": f"py={ta} cpp={tb}"
            }
        )
        return
    if ta == "null":
        return
    if ta == "object":
        _diff_object(route, path, a, b, findings)
    elif ta == "array":
        _diff_array(route, path, a, b, findings)
    else:
        if a != b:
            findings.append(
                {
                    "route": route,
                    "path": path,
                    "kind": "value",
                    "py": a,
                    "cpp": b,
                    "detail": f"py={a!r} cpp={b!r}"
                }
            )


def _diff_object(route: str, path: str, a: dict, b: dict, findings: list[dict]) -> None:
    ka, kb = set(a), set(b)
    for key in sorted(ka - kb):
        child = f"{path}.{key}" if path else key
        findings.append(
            {
                "route": route,
                "path": child,
                "kind": "missing-cpp",
                "py": _classify(a[key]),
                "cpp": None,
                "detail": f"py={_classify(a[key])} cpp=<absent>"
            }
        )
    for key in sorted(kb - ka):
        child = f"{path}.{key}" if path else key
        findings.append(
            {
                "route": route,
                "path": child,
                "kind": "extra-cpp",
                "py": None,
                "cpp": _classify(b[key]),
                "detail": f"py=<absent> cpp={_classify(b[key])}"
            }
        )
    for key in sorted(ka & kb):
        if key in VOLATILE_KEYS:
            continue
        child = f"{path}.{key}" if path else key
        _diff_value(route, child, a[key], b[key], findings)


def _detect_row_key(a: list, b: list) -> str | None:
    """Detect a shared row-key field (``hash`` then ``key``) for dict rows.

    Both sides must be non-empty lists of dicts; the chosen key must exist in
    every row on both sides, hold a non-bool scalar (str/int), and its value
    type must agree across the two sides.  Anything weaker (a row missing the
    key, non-dict rows, or mismatched key value types) falls back to scalar
    set comparison rather than risking a KeyError or misaligned row pairing.
    """
    if not a or not b:
        return None
    if not (all(isinstance(x, dict) for x in a) and all(isinstance(x, dict) for x in b)):
        return None

    def _scalar(row: dict, key: str) -> bool:
        value = row.get(key)
        return isinstance(value, (str, int)) and not isinstance(value, bool)

    for key in ("hash", "key"):
        if not (all(_scalar(x, key) for x in a) and all(_scalar(y, key) for y in b)):
            continue
        ta, tb = _classify(a[0][key]), _classify(b[0][key])
        if ta == tb and all(_classify(x[key]) == ta for x in a) \
                and all(_classify(y[key]) == tb for y in b):
            return key
    return None


def _diff_array(route: str, path: str, a: list, b: list, findings: list[dict]) -> None:
    row_key = _detect_row_key(a, b)
    if row_key is not None:
        ai = {x[row_key]: x for x in a}
        bi = {y[row_key]: y for y in b}
        for h in sorted(set(ai) - set(bi)):
            findings.append(
                {
                    "route": route,
                    "path": f"{path}[{h}]",
                    "kind": "array-missing-row",
                    "py": "object",
                    "cpp": None,
                    "detail": f"row {row_key}={h} only on py side"
                }
            )
        for h in sorted(set(bi) - set(ai)):
            findings.append(
                {
                    "route": route,
                    "path": f"{path}[{h}]",
                    "kind": "array-extra-row",
                    "py": None,
                    "cpp": "object",
                    "detail": f"row {row_key}={h} only on cpp side"
                }
            )
        for h in sorted(set(ai) & set(bi)):
            _diff_object(route, f"{path}[{h}]", ai[h], bi[h], findings)
        return
    # Scalar arrays (tags / id lists): order-insensitive; contents compared as sets.
    if len(a) != len(b):
        findings.append(
            {
                "route": route,
                "path": path,
                "kind": "array-len",
                "py": len(a),
                "cpp": len(b),
                "detail": f"py={len(a)} cpp={len(b)}"
            }
        )
    sa, sb = sorted(a, key=repr), sorted(b, key=repr)
    for i, (x, y) in enumerate(zip(sa, sb)):
        _diff_value(route, f"{path}[{i}]", x, y, findings)


def diff_scenario(route_bodies_py: dict[str, dict], route_bodies_cpp: dict[str, dict], scenario: str) -> list[dict]:
    """Structured diff of one scenario's captured route bodies."""
    findings: list[dict] = []
    for slug, _path in ROUTES:
        pi, ci = route_bodies_py.get(slug), route_bodies_cpp.get(slug)
        if pi is None or ci is None:
            findings.append(
                {
                    "route": slug,
                    "path": "-",
                    "kind": "missing-capture",
                    "py": bool(pi),
                    "cpp": bool(ci),
                    "detail": f"py captured={pi is not None} cpp captured={ci is not None}"
                }
            )
            continue
        if pi["status"] != ci["status"]:
            findings.append(
                {
                    "route": slug,
                    "path": "-",
                    "kind": "status",
                    "py": pi["status"],
                    "cpp": ci["status"],
                    "detail": f"py={pi['status']} cpp={ci['status']}"
                }
            )
        _diff_value(slug, slug, pi.get("json"), ci.get("json"), findings)
    for finding in findings:
        finding["scenario"] = scenario
    return findings


def load_allowlist(path: Path) -> list[dict]:
    """Load the known-difference registry.  A missing file yields an empty list."""
    if not path.is_file():
        return []
    data = json.loads(path.read_text(encoding="utf-8"))
    entries = data.get("entries", []) if isinstance(data, dict) else []
    return [dict(entry) for entry in entries]


def _entry_matches(entry: dict, route: str, path: str, kind: str) -> bool:
    routes = entry.get("route")
    if routes:
        allowed = routes if isinstance(routes, list) else [routes]
        if route not in allowed:
            return False
    if entry.get("kind") and entry["kind"] != kind:
        return False
    pattern = entry.get("path")
    if pattern:
        # Findings carry the route slug as a leading path segment; match the
        # remainder, falling back to the full path so registry suffixes work
        # whether or not the route segment was already stripped.
        rel = path[len(route) + 1:] if path.startswith(route + ".") else path
        if not (fnmatch.fnmatch(rel, pattern) or fnmatch.fnmatch(path, pattern)):
            return False
    return True


def apply_allowlist(findings: list[dict], entries: list[dict], strict: bool) -> list[dict]:
    """Tag each finding as exempt or not; ``strict`` disables the allowlist."""
    for finding in findings:
        finding["exempt"] = False
        finding["reason"] = None
        finding["security"] = False
        if strict:
            continue
        for entry in entries:
            if _entry_matches(entry, finding["route"], finding["path"], finding["kind"]):
                finding["exempt"] = True
                finding["reason"] = entry.get("reason")
                finding["security"] = bool(entry.get("security", False))
                finding["ref"] = entry.get("ref")
                break
    return findings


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


# ---------------------------------------------------------------------------
# Cross-backend WebUI contract gate (CTest `--mode check` + pytest):
# issue 26-12-30-1949-test-webui-parity-gate-not-in-ci.  Live `--mode parity
# --strict` still reports startup-timing and known data-gap differences, so CI
# pins the repaired contract shapes directly instead of requiring a stable
# dual-backend diff.  Authorities (Python product is the contract source):
#   B1: src/auto_qb/webui/server/routes/state.py::_status_payload / api_state
#   B3: src/auto_qb/webui/views_row.py::_member_view + views_search.py:53
#   B8: src/auto_qb/webui/runtime.py::traffic_view +
#       runtime_common.py::public_traffic_view +
#       src-cpp/apps/auto_qb/app.cpp::project_traffic_view
#   B9: src/auto_qb/webui/server/routes/torrent_detail.py::api_speed_mode
# ---------------------------------------------------------------------------

STATUS_KEYS = frozenset({
    "connected",
    "paused",
    "torrents",
    "groups",
    "version",
    "traffic",
    "search_rev",
})
STATE_STATUS_KEYS = STATUS_KEYS | frozenset({"server", "totals"})
SPEED_TOTALS_KEYS = frozenset({"dlspeed", "upspeed"})
STATS_KEYS = frozenset({"server"})
SEARCH_ENVELOPE_KEYS = frozenset({"building", "negative_only", "results", "rev"})
# _member_view() 61 keys + "by"; the seed extension segment must not leak in.
SEARCH_RESULT_KEYS = frozenset(
    {
        "added_on",
        "amount_left",
        "availability",
        "by",
        "category",
        "completion_on",
        "dl_limit",
        "dlspeed",
        "downloaded",
        "error_reason",
        "eta",
        "hash",
        "hr_category",
        "hr_category_done",
        "hr_excluded",
        "hr_excluded_by",
        "hr_reason",
        "hr_req_ratio",
        "hr_req_time",
        "hr_safety",
        "hr_safety_src",
        "hr_safety_text",
        "hr_satisfied",
        "hr_site_dl",
        "hr_site_lane",
        "hr_site_need",
        "hr_site_ratio",
        "hr_site_remain",
        "hr_state",
        "hr_state_text",
        "hr_tag",
        "hr_tag_done",
        "hr_triggered",
        "infohash_v1",
        "infohash_v2",
        "kind",
        "last_activity",
        "name",
        "num_complete",
        "num_incomplete",
        "num_leechs",
        "num_seeds",
        "occ_key",
        "progress",
        "ratio",
        "relocate",
        "save_path",
        "seeding_time",
        "seen_complete",
        "site",
        "site_alert",
        "site_alert_msg",
        "site_provisional",
        "size",
        "state",
        "tags",
        "time_active",
        "tracker",
        "up_limit",
        "uploaded",
        "upspeed",
    }
)
SEARCH_SEED_EXTENSION_KEYS = frozenset(
    {
        "comment",
        "created_by",
        "total_size",
        "content_path",
        "download_path",
        "root_path",
        "magnet_uri",
        "url",
    }
)
# Core traffic projection tree; gtm_anomaly/caliber are optional because the
# Python product publishes gtm_anomaly only via publish_anomaly (explicit null
# on publish_off, absent otherwise) and caliber is null on stale/off while an
# object once source data is published.  C++ matches the Python optional key
# shape on the stale/normal branches (gtm_anomaly omitted, caliber null; caliber
# remains the registered data gap in ACCEPTANCE §3.2).
TRAFFIC_KEYS = frozenset({"state", "ts", "date", "source", "periods", "limit"})
TRAFFIC_OPTIONAL_KEYS = frozenset({"gtm_anomaly", "caliber"})
TRAFFIC_SOURCE_KEYS = frozenset({"state", "reasons"})
TRAFFIC_REASON_KEYS = frozenset({"dir", "code", "text"})
TRAFFIC_PERIOD_KEYS = frozenset({"period", "label", "up", "down"})
TRAFFIC_LIMIT_KEYS = frozenset({"target", "actual", "reasons", "state"})
TRAFFIC_LIMIT_SIDE_KEYS = frozenset({"up", "down"})
SPEED_MODE_KEYS = frozenset({
    "curve_enabled",
    "curve_target",
    "current",
    "alt_on",
    "alt_current",
})
LIMIT_PAIR_KEYS = frozenset({"upload_limit", "download_limit"})
CURVE_TARGET_KEYS = frozenset({"upload_kib", "download_kib"})
REDACTED_CREDENTIAL_KEYS = frozenset({"tracker", "comment", "created_by"})
_REDACTION_ORACLE = None
STATE_VIEW_SLUGS = frozenset(
    {
        "state_all",
        "state_view_group",
        "state_view_torrent",
        "state_view_show",
        "state_delta",
        "state_unchanged",
    }
)
SEARCH_SLUGS = frozenset({
    "search_all",
    "search_q_seed",
    "search_q_movie_limit2",
    "search_q_negative",
})


def _is_number(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _keys_match(label: str, obj, expected: frozenset[str], errors: list[str]) -> bool:
    if not isinstance(obj, dict):
        errors.append(f"{label}: expected object, got {_classify(obj)}")
        return False
    got = set(obj)
    if got != expected:
        errors.append(
            f"{label}: key set mismatch (missing={sorted(expected - got)}, "
            f"extra={sorted(got - expected)})"
        )
        return False
    return True


def _check_traffic_contract(traffic, label: str, errors: list[str]) -> None:
    if not isinstance(traffic, dict):
        errors.append(f"{label}: expected object, got {_classify(traffic)}")
        return
    got = set(traffic)
    missing = sorted(TRAFFIC_KEYS - got)
    extra = sorted(got - TRAFFIC_KEYS - TRAFFIC_OPTIONAL_KEYS)
    if missing or extra:
        errors.append(f"{label}: key set mismatch (missing={missing}, extra={extra})")
        return
    if not _is_number(traffic["ts"]):
        errors.append(f"{label}.ts: expected number")
    if not isinstance(traffic["date"], str):
        errors.append(f"{label}.date: expected string")
    source = traffic["source"]
    if _keys_match(f"{label}.source", source, TRAFFIC_SOURCE_KEYS, errors):
        if not isinstance(source["reasons"], list):
            errors.append(f"{label}.source.reasons: expected array")
        else:
            for idx, reason in enumerate(source["reasons"]):
                _keys_match(f"{label}.source.reasons[{idx}]", reason, TRAFFIC_REASON_KEYS, errors)
    periods = traffic["periods"]
    if not isinstance(periods, list):
        errors.append(f"{label}.periods: expected array")
    else:
        for idx, period in enumerate(periods):
            if _keys_match(f"{label}.periods[{idx}]", period, TRAFFIC_PERIOD_KEYS, errors):
                for key in ("up", "down"):
                    if not _is_number(period[key]):
                        errors.append(f"{label}.periods[{idx}].{key}: expected number")
    limit = traffic["limit"]
    if _keys_match(f"{label}.limit", limit, TRAFFIC_LIMIT_KEYS, errors):
        for side in ("target", "actual"):
            pair = limit[side]
            if _keys_match(f"{label}.limit.{side}", pair, TRAFFIC_LIMIT_SIDE_KEYS, errors):
                for key in ("up", "down"):
                    value = pair[key]
                    if value is not None and not _is_number(value):
                        errors.append(f"{label}.limit.{side}.{key}: expected number or null")
        if not isinstance(limit["reasons"], list):
            errors.append(f"{label}.limit.reasons: expected array")
        else:
            for idx, reason in enumerate(limit["reasons"]):
                if _keys_match(f"{label}.limit.reasons[{idx}]", reason, TRAFFIC_REASON_KEYS, errors):
                    for key in ("dir", "code", "text"):
                        if not isinstance(reason[key], str):
                            errors.append(f"{label}.limit.reasons[{idx}].{key}: expected string")
        if not isinstance(limit["state"], str):
            errors.append(f"{label}.limit.state: expected string")
    for key in ("gtm_anomaly", "caliber"):
        value = traffic.get(key)
        if value is not None and not isinstance(value, dict):
            errors.append(f"{label}.{key}: expected object or null")
    caliber = traffic.get("caliber")
    if isinstance(caliber, dict) and "series" in caliber:
        errors.append(f"{label}.caliber: series must not appear in poll payload")


def _check_status_contract(status, label: str, errors: list[str]) -> None:
    if not _keys_match(label, status, STATUS_KEYS, errors):
        if isinstance(status, dict) and ("server" in status or "totals" in status):
            errors.append(f"B1: {label} must not carry state-only server/totals")
        return
    if not isinstance(status["paused"], bool):
        errors.append(f"{label}.paused: expected bool")
    if not isinstance(status["connected"], bool):
        errors.append(f"{label}.connected: expected bool")
    if not isinstance(status["version"], str):
        errors.append(f"{label}.version: expected string")
    for key in ("torrents", "groups", "search_rev"):
        if not _is_number(status[key]):
            errors.append(f"{label}.{key}: expected number")
    _check_traffic_contract(status["traffic"], f"{label}.traffic", errors)


def _redaction_oracle():
    """Load the authoritative redaction rules shared by Python and C++ headers.

    src/auto_qb/webui/redaction.py mirrors C++ state_redaction.hpp and
    url_credential_redaction.hpp; reusing it as the B5 oracle avoids a second,
    weaker regex implementation in the fixture gate.
    """
    global _REDACTION_ORACLE
    if _REDACTION_ORACLE is None:
        path = REPO_ROOT / "src" / "auto_qb" / "webui" / "redaction.py"
        spec = importlib.util.spec_from_file_location("_webui_redaction_oracle", path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        _REDACTION_ORACLE = module
    return _REDACTION_ORACLE


def _check_redaction(value, field: str, label: str, errors: list[str], member_fn) -> None:
    """B5: tracker/comment/created_by must not expose raw credentials.

    Only the field label is reported; the offending value is never echoed so a
    leak cannot be copied into CI logs via the gate output.
    """
    if not isinstance(value, str) or not value:
        return
    if member_fn(field, value) != value:
        errors.append(f"B5: {label} contains unmasked credentials")


def _walk_redacted_strings(node, label: str, errors: list[str], member_fn) -> None:
    """Recursively check credential-bearing fields, including delta/groups/shows."""
    if isinstance(node, dict):
        for key, value in node.items():
            child = f"{label}.{key}"
            if key in REDACTED_CREDENTIAL_KEYS:
                _check_redaction(value, key, child, errors, member_fn)
            else:
                _walk_redacted_strings(value, child, errors, member_fn)
    elif isinstance(node, list):
        for idx, value in enumerate(node):
            _walk_redacted_strings(value, f"{label}[{idx}]", errors, member_fn)


def _check_state_status_contract(state, label: str, errors: list[str]) -> None:
    status = state.get("status")
    if not _keys_match(f"{label}.status", status, STATE_STATUS_KEYS, errors):
        return
    _check_status_contract(
        {
            key: value
            for key, value in status.items() if key not in ("server", "totals")
        },
        f"{label}.status",
        errors,
    )
    server = status["server"]
    if server is not None and not isinstance(server, dict):
        errors.append(f"{label}.status.server: expected object or null")
    totals = status["totals"]
    if _keys_match(f"{label}.status.totals", totals, SPEED_TOTALS_KEYS, errors):
        for key in ("dlspeed", "upspeed"):
            if not _is_number(totals[key]):
                errors.append(f"{label}.status.totals.{key}: expected number")
    _walk_redacted_strings(state, label, errors, _redaction_oracle().mask_state_member)


def _check_search_contract(obj, label: str, errors: list[str]) -> None:
    before = len(errors)
    if not _keys_match(label, obj, SEARCH_ENVELOPE_KEYS, errors):
        for idx in range(before, len(errors)):
            errors[idx] = f"B3: {errors[idx]}"
        return
    for key in ("building", "negative_only"):
        if not isinstance(obj[key], bool):
            errors.append(f"{label}.{key}: expected bool")
    if not _is_number(obj["rev"]):
        errors.append(f"{label}.rev: expected number")
    results = obj["results"]
    if not isinstance(results, list):
        errors.append(f"{label}.results: expected array")
        return
    for idx, row in enumerate(results):
        row_label = f"{label}.results[{idx}]"
        if not _keys_match(row_label, row, SEARCH_RESULT_KEYS, errors):
            leaked = (sorted(SEARCH_SEED_EXTENSION_KEYS & set(row)) if isinstance(row, dict) else [])
            if leaked:
                errors.append(f"B3: {row_label} seed extension fields leaked: {leaked}")
        if isinstance(row, dict):
            _check_redaction(
                row.get("tracker"), "tracker", f"{row_label}.tracker", errors,
                _redaction_oracle().mask_search_member
            )


def _check_stats_contract(obj, errors: list[str]) -> None:
    """B2: /api/stats 默认形状只回 {"server": server_state|null} (state.py api_stats).

    C++ 聚合块需 ?detail=1 才输出; 其中 `paused` 与 Python 契约同义(全局暂停开关
    布尔, 见 /api/status), 暂停种子计数改名 `paused_torrents`, 不得在默认响应里出现。
    """
    label = "stats"
    if not _keys_match(label, obj, STATS_KEYS, errors):
        if isinstance(obj, dict) and "paused" in obj:
            errors.append(f"B2: {label}.paused must not leak into default /api/stats")
        return
    server = obj["server"]
    if server is not None and not isinstance(server, dict):
        errors.append(f"{label}.server: expected object or null")


def _check_speed_mode_contract(obj, errors: list[str]) -> None:
    label = "speed_mode"
    if not _keys_match(label, obj, SPEED_MODE_KEYS, errors):
        return
    if not isinstance(obj["curve_enabled"], bool):
        errors.append(f"{label}.curve_enabled: expected bool")
    if obj["alt_on"] is not None and not isinstance(obj["alt_on"], bool):
        errors.append(f"{label}.alt_on: expected bool or null")
    target = obj["curve_target"]
    if target is not None and _keys_match(f"{label}.curve_target", target, CURVE_TARGET_KEYS, errors):
        for key in ("upload_kib", "download_kib"):
            if target[key] is not None and not _is_number(target[key]):
                errors.append(f"{label}.curve_target.{key}: expected number or null")
    for key in ("current", "alt_current"):
        pair = obj[key]
        if pair is not None and _keys_match(f"{label}.{key}", pair, LIMIT_PAIR_KEYS, errors):
            for field in ("upload_limit", "download_limit"):
                if not _is_number(pair[field]):
                    errors.append(f"{label}.{key}.{field}: expected number")


def check_contract(slug: str, body: bytes | dict | None) -> list[str]:
    """Return cross-backend contract violations for one captured route body."""
    if isinstance(body, (bytes, bytearray)):
        try:
            obj = json.loads(body)
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            return [f"{slug}: invalid JSON body: {exc}"]
    else:
        obj = body
    if not isinstance(obj, dict):
        return [f"{slug}: expected JSON object, got {_classify(obj)}"]
    errors: list[str] = []
    if slug == "status":
        _check_status_contract(obj, slug, errors)
    elif slug in STATE_VIEW_SLUGS:
        _check_state_status_contract(obj, slug, errors)
    elif slug in SEARCH_SLUGS:
        _check_search_contract(obj, slug, errors)
    elif slug == "stats":
        _check_stats_contract(obj, errors)
    elif slug == "speed_mode":
        _check_speed_mode_contract(obj, errors)
    return errors


def capture_mode(exe: Path, fixtures_dir: Path) -> int:
    results = run_all(exe)
    # Reject contract regressions before writing a new frozen fixture set, so a
    # capture run cannot silently bless a broken C++ response.
    for scenario, routes in results.items():
        for slug, item in routes.items():
            violations = check_contract(slug, item["body"])
            for violation in violations:
                print(f"[FAIL] capture {scenario}/{slug} contract {violation}", file=sys.stderr)
            if violations:
                return 1
    manifest = {"format": 1, "version_placeholder": VERSION_PLACEHOLDER, "captures": []}
    for scenario, routes in results.items():
        scenario_dir = fixtures_dir / scenario
        scenario_dir.mkdir(parents=True, exist_ok=True)
        for slug, item in routes.items():
            rel = f"{scenario}/{slug}.body"
            (fixtures_dir / rel).write_bytes(item["body"])
            manifest["captures"].append(
                {
                    "scenario": scenario,
                    "slug": slug,
                    "path": item["path"],
                    "status": item["status"],
                    "etag": item["etag"],
                    "file": rel,
                    "sha256": hashlib.sha256(item["body"]).hexdigest(),
                }
            )
    (fixtures_dir /
     "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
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
        for violation in check_contract(slug, item["body"]):
            failures += 1
            print(f"[FAIL] {scenario}/{slug} contract {violation}", file=sys.stderr)
        frozen = (fixtures_dir / entry["file"]).read_bytes()
        digest = hashlib.sha256(frozen).hexdigest()
        if digest != entry.get("sha256"):
            failures += 1
            print(
                f"[FAIL] {scenario}/{slug} frozen file sha256 {digest} != manifest {entry.get('sha256')}",
                file=sys.stderr
            )
        if frozen != item["body"]:
            failures += 1
            pos = next(
                (i for i, (a, b) in enumerate(zip(frozen, item["body"])) if a != b),
                min(len(frozen), len(item["body"])),
            )
            print(
                f"[FAIL] {scenario}/{slug} body differs at byte {pos} "
                f"(frozen {len(frozen)} B, now {len(item['body'])} B)",
                file=sys.stderr
            )
            # Never echo raw body fragments: a B5 regression could put plaintext
            # credentials into CI logs.  Report digests instead.
            print(f"  frozen sha256: {hashlib.sha256(frozen).hexdigest()}", file=sys.stderr)
            print(f"  now    sha256: {hashlib.sha256(item['body']).hexdigest()}", file=sys.stderr)
        if entry.get("etag") != item["etag"]:
            failures += 1
            print(f"[FAIL] {scenario}/{slug} etag {entry.get('etag')} != {item['etag']}", file=sys.stderr)
        if entry.get("status") != item["status"]:
            failures += 1
            print(f"[FAIL] {scenario}/{slug} status {entry.get('status')} != {item['status']}", file=sys.stderr)
    if checked == 0:
        failures += 1
        print("[FAIL] webui_snapshot_fixtures: no captures checked", file=sys.stderr)
    print(f"webui_snapshot_fixtures: checked {checked} captures, {failures} failure(s)")
    return 0 if failures == 0 else 1


def parity_mode(exe: Path, python_cmd: list[str], allowlist_path: Path, report_path: Path | None, strict: bool) -> int:
    scenarios = build_scenarios()
    all_findings: list[dict] = []
    captures: dict[str, dict] = {}
    try:
        for scenario in scenarios:
            cpp = capture_scenario(exe, scenario)
            for item in cpp.values():
                if isinstance(item, dict) and "json" not in item:
                    item["json"] = _safe_json(item["body"])
            py = capture_python(scenario, python_cmd)
            captures[scenario["name"]] = {"cpp": cpp, "py": py}
            all_findings.extend(diff_scenario(py, cpp, scenario["name"]))
    except RuntimeError as exc:
        print(f"[FAIL] parity capture failed: {exc}", file=sys.stderr)
        return 2

    entries = load_allowlist(allowlist_path)
    apply_allowlist(all_findings, entries, strict)
    red = [f for f in all_findings if not f["exempt"]]
    exempt = [f for f in all_findings if f["exempt"]]
    security = [f for f in exempt if f["security"]]

    print(
        f"parity: {len(all_findings)} finding(s), {len(red)} unexempted, "
        f"{len(exempt)} allowlist-exempt ({len(security)} security follow-up)"
    )
    if exempt:
        print("--- allowlist exemptions ---")
        for f in exempt:
            tag = " [SECURITY]" if f["security"] else ""
            print(
                f"  {f['scenario']}/{f['route']} {f['path']} {f['kind']}{tag} "
                f"({f.get('reason') or '-'}, ref={f.get('ref') or '-'})"
            )
    if red:
        print("--- unexempted differences ---")
        for f in red:
            print(f"  {f['scenario']}/{f['route']} {f['path']} {f['kind']}: {f['detail']}")

    report = {
        "strict": strict,
        "allowlist": str(allowlist_path),
        "summary":
            {
                "total": len(all_findings),
                "unexempted": len(red),
                "exempt": len(exempt),
                "security": len(security)
            },
        "findings": all_findings,
    }
    if report_path is not None:
        report_path.parent.mkdir(parents=True, exist_ok=True)
        report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    if red:
        print(f"parity: {len(red)} unexempted difference(s) reported red", file=sys.stderr)
        return 1
    print("parity: all differences covered by allowlist")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--exe", required=True, help="path to the built auto-qb executable")
    parser.add_argument("--mode", choices=("capture", "check", "parity"), default="check")
    parser.add_argument("--fixtures-dir", default=str(DEFAULT_FIXTURES))
    parser.add_argument(
        "--python", help="Python interpreter for the product side "
        "(default: sys.executable, then repo .venv)"
    )
    parser.add_argument("--allowlist", default=str(DEFAULT_ALLOWLIST), help="known-difference registry JSON")
    parser.add_argument("--report", help="write the parity diff report JSON here")
    parser.add_argument("--strict", action="store_true", help="do not exempt anything via the allowlist")
    args = parser.parse_args(argv)
    exe = Path(args.exe).resolve()
    if not exe.is_file():
        print(f"[FAIL] executable not found: {exe}", file=sys.stderr)
        return 1
    fixtures_dir = Path(args.fixtures_dir).resolve()
    if args.mode == "capture":
        return capture_mode(exe, fixtures_dir)
    if args.mode == "parity":
        python_cmd = resolve_python_cmd(args.python)
        if not Path(python_cmd[0]).is_file():
            print(f"[FAIL] python interpreter not found: {python_cmd[0]}", file=sys.stderr)
            return 2
        allowlist_path = Path(args.allowlist).resolve()
        report_path = Path(args.report).resolve() if args.report else None
        return parity_mode(exe, python_cmd, allowlist_path, report_path, args.strict)
    return check_mode(exe, fixtures_dir)


if __name__ == "__main__":
    raise SystemExit(main())
