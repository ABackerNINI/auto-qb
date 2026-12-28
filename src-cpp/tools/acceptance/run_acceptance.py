#!/usr/bin/env python
"""Real-qB acceptance harness for the native auto-qb binary.

Migrated from the handoff clone's untracked `.vcpkg-work/run_acceptance.py` and
adapted to the cpp.doctor `env.json` contract.  Two measurement assumptions
called out in the handoff report are fixed here:

* full sync count uses `/api/status` integer `torrents`, not the length of an
  arbitrary `/api/state` view;
* qB `/torrents/info?tag=...` returns **bytes**, so the legacy `tag_count`
  helper decodes before counting; the throughput window itself now reads the
  lightweight product `/api/stats` `tag_counts` to avoid qB contention.

Only `qbt_instance.py`'s white-listed qB instances (56589/56590) and
`real.guard` are used.  Product processes exit via `proc.terminate()`;
no shell `taskkill`.  Reports and derived configs/logs go under
`src-cpp/results/acceptance/` (gitignored); `config.yml` and `auto-qb-data/`
at the repository root are never touched.
"""
from __future__ import annotations

import argparse
import ctypes
import json
import os
import secrets
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.parse
import urllib.request
from ctypes import wintypes
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

TOOLS_DIR = Path(__file__).resolve().parents[1]
SRC_CPP_DIR = TOOLS_DIR.parent
REPO_ROOT = SRC_CPP_DIR.parent
sys.path.insert(0, str(TOOLS_DIR))

from cpplib import qbctl  # noqa: E402
from cpplib.bootstrap import prepare_imports  # noqa: E402

prepare_imports()
from lib import app, guard  # noqa: E402
import baseline_5000 as b  # noqa: E402

DEFAULT_REPORT_DIR = SRC_CPP_DIR / "results" / "acceptance"
STATIC_DIR = REPO_ROOT / "src" / "auto_qb" / "webui" / "static"
DEFAULT_PORT = 56590
OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))
REQUIRED_ENV_KEYS = ("os", "preset", "installed_bin", "build_dir", "exe", "snapshot_sha256")

IDLE_THRESHOLDS = {
    "rss_median_mb": ("<=15 MiB", 15, "max"),
    "startup_s": ("<=3 s", 3, "max"),
    "state_p95_ms": ("<=200 ms", 200, "max"),
    "cpu_percent_one_core": ("<=1%", 1, "max"),
}
FULL_THRESHOLDS = {
    "rss_median_mb": ("<=50 MiB", 50, "max"),
    "startup_s": ("<=3 s", 3, "max"),
    "state_p95_ms": ("<=200 ms", 200, "max"),
    "cpu_percent_one_core": ("<=1%", 1, "max"),
}
# D1 dual thresholds: default config (2 s tick, 20 tasks/tick) must stay between
# the same-machine Python baseline (3.58 tasks/s) and the nominal 10 tasks/s
# ceiling; the envelope config (1 s tick, max_tasks_per_tick=500) needs >= 200.
RULES_THRESHOLDS = [
    ("tags_per_s_conservative", ">=200 tasks/s (envelope)", 200, "min"),
]
ENVELOPE_RULES_THRESHOLDS = RULES_THRESHOLDS
DEFAULT_RULES_THRESHOLDS = [
    ("tags_per_s_default", ">=3.58 tasks/s (D1 default floor)", 3.58, "min"),
    ("tags_per_s_default", "<=10 tasks/s (D1 nominal ceiling)", 10, "max"),
]
TICK_DRIFT_THRESHOLDS = [
    ("max_drift_ms", "<=1000 ms (real-machine tick drift)", 1000, "max"),
]
TICK_DRIFT_METRIC_NOTE = (
    "PROXY ONLY, not direct main_tick truth: /api/status exposes search_rev (= qB sync rid), "
    "not per-tick trigger timestamps. Intervals are quantized by the 0.25 s poll and mix "
    "main_tick delay, rule pump occupancy and qB sync round trip; production HTTP exposes no "
    "per-tick timestamps or sub-durations. Use the C++ unit probe tick_drift "
    "(tests/unit/test_tick_drift.cpp) for direct main_tick timing; status_ms / stats_ms and "
    "drift_distribution below are attribution proxies."
)
ACCEPTANCE_GATE_NOTE = (
    "Native C++ acceptance remains BLOCKED. 5000-seed RSS, /api/state p95, "
    "steady CPU and rule throughput thresholds are recorded for comparison only "
    "and are NOT used as a pass/fail gate by this script. See src-cpp/ACCEPTANCE.md."
)


class PMC(ctypes.Structure):
    _fields_ = [
        ("cb", wintypes.DWORD), ("PageFaultCount", wintypes.DWORD),
        ("PeakWorkingSetSize", ctypes.c_size_t), ("WorkingSetSize", ctypes.c_size_t),
        ("QuotaPeakPagedPoolUsage", ctypes.c_size_t), ("QuotaPagedPoolUsage", ctypes.c_size_t),
        ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t), ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
        ("PagefileUsage", ctypes.c_size_t), ("PeakPagefileUsage", ctypes.c_size_t),
    ]


@dataclass
class Context:
    env: dict
    port: int
    report_dir: Path
    work_dir: Path
    save_root: Path
    exe: Path
    dll_dir: Path
    qb: Any
    started_qb: bool = False
    web_token: str = ""
    errors: list[str] = field(default_factory=list)

    @classmethod
    def from_env(cls, env: dict, port: int = DEFAULT_PORT,
                 report_dir: str | Path | None = None) -> "Context":
        # 路径边界先于 guard.WHITELIST_PORTS 校验：纯路径约束不需要物理 qB 环境，
        # 否则 CI 上没有真实 qB EXE 时 env_registry.active() 会先抛 RuntimeError。
        out_dir = Path(report_dir).resolve() if report_dir else DEFAULT_REPORT_DIR
        default_root = DEFAULT_REPORT_DIR.resolve()
        if default_root not in out_dir.parents and out_dir != default_root:
            raise ValueError(f"report_dir must stay under {default_root}: {out_dir}")
        if port not in guard.WHITELIST_PORTS:
            raise ValueError(f"port {port} outside real.guard whitelist {guard.WHITELIST_PORTS}")
        exe = Path(env["exe"]).resolve()
        dll_dir = Path(env["installed_bin"]).resolve()
        if not exe.is_file():
            raise FileNotFoundError(f"exe from env.json is not a file: {exe}")
        if not dll_dir.is_dir():
            raise FileNotFoundError(f"installed_bin from env.json is not a directory: {dll_dir}")
        work_dir = out_dir / "work"
        # 每轮独立种子目录，避免误清同机其它轮次或共享临时目录中的文件。
        save_root = Path(tempfile.mkdtemp(prefix="cpp-acceptance-seeds-")).resolve()
        return cls(
            env=env, port=port, report_dir=out_dir, work_dir=work_dir,
            save_root=save_root, exe=exe, dll_dir=dll_dir,
            qb=qbctl.qb_for(port),
        )


def load_env(path: str | None = None) -> dict:
    if path:
        env_path = Path(path).resolve()
    else:
        build_root = SRC_CPP_DIR / "build"
        candidates = sorted(build_root.glob("*/env.json")) if build_root.is_dir() else []
        if len(candidates) == 1:
            env_path = candidates[0]
        elif not candidates:
            raise RuntimeError(f"no env.json under {build_root}; run cpp.doctor or pass --env <path>")
        else:
            raise RuntimeError(
                "multiple env.json found: " + ", ".join(str(p) for p in candidates) +
                "; pass --env <path>"
            )
    if not env_path.is_file():
        raise FileNotFoundError(f"env.json not found: {env_path}")
    data = json.loads(env_path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError(f"env.json must be a JSON object: {env_path}")
    missing = [k for k in REQUIRED_ENV_KEYS if k not in data]
    if missing:
        raise ValueError(f"env.json missing required keys {missing}: {env_path}")
    if data.get("dependency_source") == "offline" and not data.get("snapshot_sha256"):
        raise ValueError(f"offline env.json missing snapshot_sha256: {env_path}")
    for key in ("installed_bin", "build_dir", "exe"):
        if not Path(data[key]).is_absolute():
            raise ValueError(f"env.json {key} must be an absolute path: {data[key]!r}")
    data["os"] = str(data["os"]).lower()
    data["config_file"] = str(env_path)
    return data


def http_json(url: str, timeout: float = 10.0, token: str = "") -> Any:
    req = urllib.request.Request(url)
    if token:
        req.add_header("Authorization", f"Bearer {token}")
    with OPENER.open(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8", "replace"))


def http_json_timed(url: str, timeout: float = 10.0, token: str = "") -> tuple[Any, float]:
    """Return (json, round_trip_ms) so probes can attribute their own overhead."""
    t0 = time.perf_counter()
    data = http_json(url, timeout=timeout, token=token)
    return data, (time.perf_counter() - t0) * 1000.0


def wait_status_count(base: str, target: int, timeout: float = 300.0,
                      token: str = "") -> tuple[int, float]:
    """Authoritative full torrent count from /api/status (integer `torrents`)."""
    t0 = time.perf_counter()
    last = 0
    while time.perf_counter() - t0 < timeout:
        try:
            j = http_json(base + "/api/status", timeout=5, token=token)
            last = int(j.get("torrents", 0))
            if last >= target:
                return last, time.perf_counter() - t0
        except Exception:  # noqa: BLE001 - transient startup / sync
            pass
        time.sleep(0.2)
    return last, time.perf_counter() - t0


def tag_count(qb, tag: str = b.RULE_TAG) -> int | None:
    """Count qB torrents carrying `tag`; returns None on transient errors.

    qb._call returns bytes (JSON text).  The handoff script forgot to decode it,
    so its tag count stayed at 0; this helper decodes bytes/str explicitly.
    """
    try:
        raw = qb._call(f"/torrents/info?tag={urllib.parse.quote(tag)}")
        data = json.loads(raw.decode("utf-8", "replace")) if isinstance(raw, bytes) else (
            json.loads(raw) if isinstance(raw, str) else raw
        )
        return len(data) if isinstance(data, list) else 0
    except Exception:  # noqa: BLE001 - polled counter, caller tolerates transient failure
        return None


def rule_tag_count(base: str, token: str = "", tag: str = b.RULE_TAG) -> tuple[int | None, float | None]:
    """Lightweight tagged-torrent count from the product /api/stats endpoint.

    /api/stats reports `tag_counts` from the product's in-memory typed rows and
    returns a small JSON object; unlike qB /torrents/info?tag= it never transfers
    the full 5000 torrent list or contends on the same qB instance under test.
    Returns (count, round_trip_ms), or (None, None) on transient errors.
    """
    try:
        j, ms = http_json_timed(base + "/api/stats", timeout=5, token=token)
        counts = j.get("tag_counts", {}) if isinstance(j, dict) else {}
        value = counts.get(tag, 0) if isinstance(counts, dict) else 0
        return int(value), ms
    except Exception:  # noqa: BLE001 - polled counter, caller tolerates transient failure
        return None, None


def _dist(values: list[float]) -> dict:
    """Small distribution summary used by drift/probe diagnostics."""
    if not values:
        return {"count": 0}
    s = sorted(values)

    def pct(q: float) -> float:
        idx = min(len(s) - 1, max(0, int(q * len(s) + 0.999999) - 1))
        return round(s[idx], 2)

    return {
        "count": len(s),
        "min": round(s[0], 2),
        "p50": pct(0.50),
        "p90": pct(0.90),
        "p95": pct(0.95),
        "max": round(s[-1], 2),
    }


def memory(pid: int) -> tuple[int, int]:
    """Return (current RSS bytes, peak RSS bytes)."""
    if os.name == "nt":
        h = ctypes.windll.kernel32.OpenProcess(0x0400 | 0x1000, False, pid)
        try:
            p = PMC()
            p.cb = ctypes.sizeof(p)
            ok = ctypes.windll.psapi.GetProcessMemoryInfo(h, ctypes.byref(p), p.cb)
        finally:
            ctypes.windll.kernel32.CloseHandle(h)
        if not ok:
            raise OSError("GetProcessMemoryInfo failed")
        return int(p.WorkingSetSize), int(p.PeakWorkingSetSize)
    status = Path(f"/proc/{pid}/status").read_text(encoding="utf-8")
    cur = peak = 0
    for line in status.splitlines():
        if line.startswith("VmRSS:"):
            cur = int(line.split()[1]) * 1024
        elif line.startswith("VmHWM:"):
            peak = int(line.split()[1]) * 1024
    return cur, max(peak, cur)


def cpu_seconds(pid: int) -> float:
    if os.name == "nt":
        h = ctypes.windll.kernel32.OpenProcess(0x0400, False, pid)
        try:
            c, e, k, u = (wintypes.FILETIME() for _ in range(4))
            ok = ctypes.windll.kernel32.GetProcessTimes(
                h, ctypes.byref(c), ctypes.byref(e), ctypes.byref(k), ctypes.byref(u)
            )
        finally:
            ctypes.windll.kernel32.CloseHandle(h)
        if not ok:
            raise OSError("GetProcessTimes failed")

        def ft(f):
            return ((f.dwHighDateTime << 32) | f.dwLowDateTime) / 10_000_000.0

        return ft(k) + ft(u)
    ticks = os.sysconf("SC_CLK_TCK")
    parts = Path(f"/proc/{pid}/stat").read_text(encoding="utf-8").rsplit(")", 1)[1].split()
    return (int(parts[11]) + int(parts[12])) / float(ticks)


def write_cfg(ctx: Context, case: Path, web_port: int, *, rules: bool,
              token: str = "", default_rules: bool = False) -> Path:
    data = (case / "data").as_posix()
    if default_rules:
        extra = b.rule_yaml(20)
    else:
        extra = b.rule_yaml(500) if rules else ""
    # D1: envelope rules run at 1 s tick; the default-config tier keeps the
    # frozen default 2 s tick / 2 s sync interval.
    use_rules_tick = rules
    auth_yaml = (f"        token: \"{token}\"\n        skip_local_verify: false"
                 if token else "        skip_local_verify: true")
    text = f'''config:
    schema_version: 8
    qbittorrent:
        host: 127.0.0.1
        port: {ctx.port}
        username: ""
        password: ""
    data_dir: "{data}"
    main_tick: {('1S' if use_rules_tick else '2S')}
    sync_interval: {('1S' if use_rules_tick else '2S')}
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
{auth_yaml}
    notify:
        enabled: false
{extra}'''
    cfg = case / "config.yml"
    cfg.write_text(text, encoding="utf-8")
    return cfg


def start(ctx: Context, phase: str, web_port: int, *, rules: bool = False,
          default_rules: bool = False):
    case = ctx.work_dir / phase
    case.mkdir(parents=True, exist_ok=True)
    ctx.web_token = secrets.token_urlsafe(24)
    cfg = write_cfg(ctx, case, web_port, rules=rules, token=ctx.web_token,
                    default_rules=default_rules)
    log = (case / "product.log").open("w+b")
    env = os.environ.copy()
    if os.name == "nt":
        env["PATH"] = str(ctx.dll_dir) + os.pathsep + env.get("PATH", "")
    else:
        env["LD_LIBRARY_PATH"] = str(ctx.dll_dir) + os.pathsep + env.get("LD_LIBRARY_PATH", "")
    if STATIC_DIR.is_dir():
        env["AQB_WEB_STATIC_DIR"] = str(STATIC_DIR)
    t0 = time.perf_counter()
    proc = subprocess.Popen(
        [str(ctx.exe), str(cfg)],
        cwd=str(case),
        stdout=log,
        stderr=subprocess.STDOUT,
        env=env,
    )
    base = f"http://127.0.0.1:{web_port}"
    deadline = time.monotonic() + 60
    startup = None
    last_err = ""
    while time.monotonic() < deadline:
        if proc.poll() is not None:
            log.close()
            raise RuntimeError(
                f"product exited rc={proc.returncode}\n" +
                (case / "product.log").read_text(errors="replace")[-4000:]
            )
        try:
            j = http_json(base + "/api/state?rid=-1", timeout=3, token=ctx.web_token)
            if isinstance(j, dict):
                startup = time.perf_counter() - t0
                break
        except Exception as exc:  # noqa: BLE001 - startup polling
            last_err = repr(exc)
        time.sleep(0.05)
    if startup is None:
        log.close()
        raise RuntimeError(
            f"product not ready: {last_err}\n" +
            (case / "product.log").read_text(errors="replace")[-4000:]
        )
    return proc, log, startup, base


def stop_proc(proc: subprocess.Popen, log) -> None:
    """Graceful terminate via Python API; never shell taskkill."""
    try:
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait(timeout=5)
                print("[warn] product did not exit on terminate(); killed residual child",
                      file=sys.stderr)
    finally:
        try:
            log.close()
        except OSError:
            pass


def sample(proc: subprocess.Popen, base: str, *, seconds: float, p95_samples: int,
           settle: float = 3.0, status_target: int | None = None,
           status_timeout: float = 180.0, token: str = "") -> dict:
    """Sample RSS/CPU before serial /api/state p95 polling (handoff 口径)."""
    sync_count = None
    sync_elapsed = None
    if status_target is not None:
        sync_count, sync_elapsed = wait_status_count(base, status_target, status_timeout,
                                                    token=token)
        time.sleep(5)
    else:
        time.sleep(settle)
    ws: list[int] = []
    peak = 0
    c0 = cpu_seconds(proc.pid)
    t0 = time.perf_counter()
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        w, pk = memory(proc.pid)
        ws.append(w)
        peak = max(peak, pk)
        time.sleep(0.2)
    c1 = cpu_seconds(proc.pid)
    dt = time.perf_counter() - t0
    ws.sort()
    median = ws[len(ws) // 2] if ws else 0
    rss_before_poll, _ = memory(proc.pid)
    lats: list[float] = []
    for _ in range(p95_samples + 1):
        s = time.perf_counter()
        http_json(base + "/api/state?rid=-1", timeout=20, token=token)
        lats.append((time.perf_counter() - s) * 1000)
    lats = lats[1:]
    lats.sort()
    p95 = lats[max(0, min(len(lats) - 1, int(0.95 * len(lats) + 0.999999) - 1))]
    rss_after_poll, peak2 = memory(proc.pid)
    result = {
        "rss_median_mb": round(median / 1048576, 2),
        "rss_peak_mb": round(max(peak, peak2) / 1048576, 2),
        "rss_before_poll_mb": round(rss_before_poll / 1048576, 2),
        "rss_after_poll_mb": round(rss_after_poll / 1048576, 2),
        "cpu_percent_one_core": round(100.0 * (c1 - c0) / dt, 2),
        "state_p95_ms": round(p95, 2),
        "state_p50_ms": round(lats[len(lats) // 2], 2) if lats else None,
        "samples": len(ws),
        "polls": p95_samples,
    }
    if sync_count is not None:
        result.update({
            "sync_count": sync_count,
            "sync_after_start_s": round(sync_elapsed, 3) if sync_elapsed is not None else None,
        })
    return result


def prepare_qb(ctx: Context) -> None:
    """Ensure the white-listed qB instance is up and satisfies real.guard."""
    info = qbctl.status(ctx.port)
    if not info.online:
        print(f"[..] {ctx.port} not online; starting via qbt_instance real.up", flush=True)
        rc = qbctl.up(ctx.port)
        if rc != 0:
            raise RuntimeError(f"qbctl.up({ctx.port}) returned {rc}")
        ctx.started_qb = True
        b.wait_qb_ready(ctx.port, timeout=90)
    guard.check_port(ctx.port)
    guard.check_online(ctx.qb)


def clear_fakes(ctx: Context) -> dict:
    return qbctl.reset_fakes(
        ctx.port, delete_files=True, category=None,
        purge_roots=[ctx.save_root], yes=True, remove_timeout=300.0,
    )


def phase_idle(ctx: Context) -> dict:
    clear_fakes(ctx)
    b.add_seed_batch(ctx.qb, 0, 10, ctx.save_root, "idle")
    b.wait_exact_count(ctx.qb, 10, 180)
    proc = log = None
    try:
        proc, log, startup, base = start(ctx, "idle", app.free_port())
        n, ingest = wait_status_count(base, 10, 60, token=ctx.web_token)
        stats = sample(proc, base, seconds=10, p95_samples=20, token=ctx.web_token)
        stats.update({"startup_s": round(startup, 3), "view_ingest_s": round(ingest, 3),
                      "view_count": n})
    finally:
        if proc is not None:
            stop_proc(proc, log)
    print("IDLE", json.dumps(stats, ensure_ascii=False), flush=True)
    return stats


def phase_full(ctx: Context) -> dict:
    """Full 5000-seed steady metrics; assumes 10 idle seeds are already loaded."""
    b.add_seed_batch(ctx.qb, 10, 4990, ctx.save_root, "full")
    b.wait_exact_count(ctx.qb, 5000, 300)
    proc = log = None
    try:
        proc, log, startup, base = start(ctx, "full", app.free_port())
        stats = sample(proc, base, seconds=12, p95_samples=30,
                       settle=5, status_target=5000, status_timeout=420,
                       token=ctx.web_token)
        stats["startup_s"] = round(startup, 3)
    finally:
        if proc is not None:
            stop_proc(proc, log)
    print("FULL", json.dumps(stats, ensure_ascii=False), flush=True)
    return stats


def measure_tick_drift(base: str, token: str, *, period_s: float, duration_s: float,
                       poll_interval: float = 0.25) -> dict:
    """Real-machine tick drift PROXY: poll /api/status search_rev transitions.

    See TICK_DRIFT_METRIC_NOTE: search_rev is state_revision() = qB sync rid,
    not a main_tick counter.  Each sample records its monotonic timestamp, wall
    timestamp, rid/torrent/paused/groups counters, /api/status round trip, and
    /api/stats rule-tag count + round trip so a failure can be attributed to
    main_tick delay, rule pump occupancy or qB sync round trip.  This window
    runs after the throughput measurement so polling cost cannot pollute
    tags_per_s_*.  Intervals=0 -> max_drift_ms=None (NOT_MEASURED, as before).
    """
    changes: list[float] = []
    samples: list[dict] = []
    status_ms_list: list[float] = []
    stats_ms_list: list[float] = []
    last_rid = None
    last_change = None
    t0 = time.perf_counter()
    t_end = t0 + duration_s
    while time.perf_counter() < t_end:
        sample_t0 = time.perf_counter()
        wall_ts = time.time()
        try:
            j, status_ms = http_json_timed(base + "/api/status", timeout=5, token=token)
            rid = j.get("search_rev") if isinstance(j, dict) else None
            torrents = j.get("torrents") if isinstance(j, dict) else None
            paused = j.get("paused") if isinstance(j, dict) else None
            groups = j.get("groups") if isinstance(j, dict) else None
        except Exception:  # noqa: BLE001 - transient poll failure, retry
            rid = status_ms = torrents = paused = groups = None
        now = time.perf_counter()
        if status_ms is not None:
            status_ms_list.append(round(status_ms, 2))
        interval_ms = None
        drift_ms = None
        if rid is not None and rid != last_rid:
            if last_change is not None:
                interval_ms = (now - last_change) * 1000.0
                changes.append(interval_ms)
                drift_ms = abs(interval_ms - period_s * 1000.0)
            last_rid = rid
            last_change = now
        # Rule-count proxy from the product (no qB contention).
        rule_count, stats_ms = rule_tag_count(base, token)
        if stats_ms is not None:
            stats_ms_list.append(round(stats_ms, 2))
        samples.append({
            "t_s": round(now - t0, 3),
            "wall_ts": round(wall_ts, 3),
            "search_rev": rid,
            "torrents": torrents,
            "paused": paused,
            "groups": groups,
            "status_ms": round(status_ms, 2) if status_ms is not None else None,
            "rule_tag_count": rule_count,
            "stats_ms": round(stats_ms, 2) if stats_ms is not None else None,
            "interval_ms": round(interval_ms, 2) if interval_ms is not None else None,
            "drift_ms": round(drift_ms, 2) if drift_ms is not None else None,
        })
        time.sleep(max(0.0, poll_interval - (time.perf_counter() - sample_t0)))
    intervals_ms = [round(c, 2) for c in changes]
    expected_ms = period_s * 1000.0
    drifts = [abs(i - expected_ms) for i in intervals_ms]
    rule_counts = [s["rule_tag_count"] for s in samples if s["rule_tag_count"] is not None]
    return {
        "period_ms": expected_ms,
        "intervals": len(intervals_ms),
        "max_drift_ms": round(max(drifts), 2) if drifts else None,
        "median_drift_ms": round(sorted(drifts)[len(drifts) // 2], 2) if drifts else None,
        "tail_intervals_ms": intervals_ms[-10:],
        "metric_type": "proxy",
        "metric_note": TICK_DRIFT_METRIC_NOTE,
        "poll_interval_s": poll_interval,
        "drift_distribution": _dist(drifts),
        "status_ms_distribution": _dist(status_ms_list),
        "stats_ms_distribution": _dist(stats_ms_list),
        "rule_proxy": {
            "tag": b.RULE_TAG,
            "first": rule_counts[0] if rule_counts else None,
            "last": rule_counts[-1] if rule_counts else None,
            "delta": (rule_counts[-1] - rule_counts[0]) if len(rule_counts) >= 2 else None,
        },
        "samples": samples,
    }


def _measure_rules_phase(ctx: Context, phase: str, *, default_rules: bool,
                         drift_seconds: float = 0.0) -> dict:
    """Rule throughput on the existing 5000 seeds, with clean rule tag/data."""
    try:
        ctx.qb._call(
            "/torrents/removeTags",
            urllib.parse.urlencode({"hashes": "all", "tags": b.RULE_TAG}).encode(),
            "application/x-www-form-urlencoded",
        )
    except Exception as exc:  # noqa: BLE001 - tag may be absent on a fresh instance
        print(f"[..] removeTags skipped: {exc}", file=sys.stderr)
    time.sleep(1)
    proc = log = None
    drift: dict = {}
    try:
        proc, log, startup, base = start(ctx, phase, app.free_port(),
                                         rules=not default_rules,
                                         default_rules=default_rules)
        t_start = time.perf_counter()
        sync_count, sync_elapsed = wait_status_count(base, 5000, 180, token=ctx.web_token)
        timeline: list[list[float]] = []
        sample_diag: list[dict] = []
        probe_ms: list[float] = []
        sample_gaps_ms: list[float] = []
        first_nonzero = None
        last = 0
        last_t = None
        last_sample_t = None
        cpu0 = cpu_seconds(proc.pid)
        prev_cpu = cpu0
        prev_sample_t = t_start
        deadline = time.perf_counter() + 60
        while time.perf_counter() < deadline:
            sample_t0 = time.perf_counter()
            # Lightweight product-side count: no qB /torrents/info full-list pull.
            c, stats_ms = rule_tag_count(base, ctx.web_token)
            now = time.perf_counter()
            cur_cpu = cpu_seconds(proc.pid)
            if c is not None:
                timeline.append([round(now - t_start, 3), c])
                if stats_ms is not None:
                    probe_ms.append(round(stats_ms, 2))
                gap_ms = (now - last_sample_t) * 1000.0 if last_sample_t is not None else None
                if gap_ms is not None:
                    sample_gaps_ms.append(round(gap_ms, 2))
                last_sample_t = now
                sample_diag.append({
                    "t_s": round(now - t_start, 3),
                    "wall_ts": round(time.time(), 3),
                    "rule_tag_count": c,
                    "delta_tags": c - last,
                    "stats_ms": round(stats_ms, 2) if stats_ms is not None else None,
                    "gap_ms": round(gap_ms, 2) if gap_ms is not None else None,
                    "cpu_percent_one_core": round(100.0 * (cur_cpu - prev_cpu) /
                                                  max(1e-6, now - prev_sample_t), 2),
                })
                prev_cpu = cur_cpu
                prev_sample_t = now
                if c > 0 and first_nonzero is None:
                    first_nonzero = now
                if c != last:
                    last = c
                    last_t = now
                if c >= 5000:
                    break
            time.sleep(max(0.0, 0.2 - (time.perf_counter() - sample_t0)))
        t_end = time.perf_counter()
        cpu1 = cpu_seconds(proc.pid)
        active_window = (last_t - first_nonzero) if (
            first_nonzero and last_t and last_t > first_nonzero
        ) else None
        stats = {
            "startup_s": round(startup, 3),
            "sync_count": sync_count,
            "sync_after_start_s": round(sync_elapsed, 3) if sync_elapsed is not None else None,
            "tag_final": last,
            "since_start_s": round(t_end - t_start, 3),
            "tags_per_s_conservative": round(last / (t_end - t_start), 2) if last else 0,
            "active_window_s": round(active_window, 3) if active_window else None,
            "tags_per_s_active": round(last / active_window, 2) if active_window else None,
            "first_tag_s": round(first_nonzero - t_start, 3) if first_nonzero else None,
            "last_tag_s": round(last_t - t_start, 3) if last_t else None,
            "timeline_tail": timeline[-10:],
            "profile": "default" if default_rules else "envelope",
            "probe_source": "product /api/stats tag_counts (no qB full-list poll)",
            "probe_disturbance": {
                "stats_ms_distribution": _dist(probe_ms),
                "sample_gap_ms_distribution": _dist(sample_gaps_ms),
                "window_cpu_percent_one_core": round(100.0 * (cpu1 - cpu0) /
                                                     max(1e-6, t_end - t_start), 2),
            },
            "sample_diag_tail": sample_diag[-10:],
        }
        if default_rules:
            stats["tags_per_s_default"] = stats["tags_per_s_conservative"]
        if drift_seconds > 0:
            # Measured after the throughput window: polling /api/status and
            # /api/stats carries its own CPU/HTTP cost, so keep it out of
            # tags_per_s_*; the diagnostic fields quantify that disturbance.
            drift = measure_tick_drift(
                base, ctx.web_token,
                period_s=(2.0 if default_rules else 1.0),
                duration_s=drift_seconds,
            )
    finally:
        if proc is not None:
            stop_proc(proc, log)
    if drift:
        stats["tick_drift"] = drift
    print("RULES" if not default_rules else "RULES_DEFAULT",
          json.dumps(stats, ensure_ascii=False), flush=True)
    return stats


def phase_rules(ctx: Context) -> dict:
    """Envelope-config rule throughput (1 s tick, max_tasks_per_tick=500)."""
    return _measure_rules_phase(ctx, "rules", default_rules=False)


def phase_rules_default(ctx: Context) -> dict:
    """D1 default-config rule throughput (2 s tick, 20 tasks/tick) + tick drift."""
    return _measure_rules_phase(ctx, "rules_default", default_rules=True,
                                drift_seconds=20.0)


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="run_acceptance",
        description="Real-qB acceptance measurement for the native auto-qb binary.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    p.add_argument("--env", help="cpp.doctor env.json (default: auto-detect under src-cpp/build/*/env.json)")
    p.add_argument("--port", type=int, choices=list(guard.WHITELIST_PORTS), default=DEFAULT_PORT,
                   help="white-listed test qB port (default: %(default)s)")
    p.add_argument("--report-dir", help="report output directory (default: src-cpp/results/acceptance)")
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    ctx = Context.from_env(load_env(args.env), args.port, args.report_dir)
    ctx.report_dir.mkdir(parents=True, exist_ok=True)
    report: dict[str, Any] = {
        "env": str(ctx.env.get("config_file", "")),
        "exe": str(ctx.exe),
        "port": ctx.port,
        "phases": {},
        "errors": [],
        "acceptance_gate": {"status": "blocked", "note": ACCEPTANCE_GATE_NOTE,
                            "perf_gate_enforced": False},
    }
    try:
        prepare_qb(ctx)
        report["phases"]["idle_10"] = phase_idle(ctx)
        report["phases"]["full_5000"] = phase_full(ctx)
        report["phases"]["rules_5000"] = phase_rules(ctx)
    except Exception as exc:  # noqa: BLE001 - CLI boundary
        report["errors"].append(repr(exc))
        print("ERROR", repr(exc), flush=True)
    finally:
        try:
            report["cleanup"] = clear_fakes(ctx)
        except Exception as exc:  # noqa: BLE001 - report cleanup failure honestly
            report["cleanup_error"] = repr(exc)
        if ctx.started_qb:
            try:
                report["qb_shutdown_rc"] = qbctl.down(ctx.port)
            except Exception as exc:  # noqa: BLE001
                report["qb_shutdown_error"] = repr(exc)
        out = ctx.report_dir / "report.json"
        out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        print("REPORT", out, flush=True)
    return 0 if not report["errors"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
