#!/usr/bin/env python
"""Real-qB 5000-torrent Python baseline for the cpp-core rewrite.

This is a manual scale measurement, not a CI test.  It creates deterministic
metadata-only (``--no-data``) torrents on the whitelisted test qB instance,
drives the REAL Python product through its derived ``tests/real`` config, and
records:

* RSS resident/peak for 10 and 5000 torrents;
* time to first interactive ``/api/state`` and end-to-end first full ingest;
* direct qB ``/sync/maindata`` latency/size;
* full-state ``/api/state?rid=-1`` client latency percentiles;
* interval-rule task throughput over a bounded warmup/measurement window;
* qB sync and rule-write request cadence from a lightweight local recorder;
* environment fingerprint and raw JSON samples.

Only ``real-fake`` torrents and the managed RAM-disk save root are deleted at
the end.  Product processes stop via the in-process SIGTERM watchdog; no taskkill
or external process kill is used.  Production config and ``auto-qb-data/`` are
never touched.
"""
from __future__ import annotations

import argparse
import ctypes
import hashlib
import json
import os
import platform
import re
import shutil
import statistics
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent))

from cpplib import qbctl  # noqa: E402
from cpplib.bootstrap import REPO_ROOT, SRC_CPP_DIR, prepare_imports  # noqa: E402
from cpplib.product import (  # noqa: E402
    ProductHandle,
    RssSampler,
    start_product,
)
from cpplib.proxy import RecordingProxy  # noqa: E402

prepare_imports()
from lib import app, guard, instances, net, torrent  # noqa: E402

RESULTS_DIR = SRC_CPP_DIR / "results" / "baseline-5000"
REPORT_PATH = SRC_CPP_DIR / "BASELINE-5000.md"
RULE_TAG = "cpp-baseline-rule"
RULESET = "baseline_rules"
RULE_NAME = "baseline_all"
# qB test instances bind their tracker socket to the LAN interface; the
# loopback dead-port announce is known to fail with WSAEADDRNOTAVAIL.  Use the
# same host as tests/real/rm03_rules (the target is still this machine).
ANNOUNCE_HOST = net.local_host()
ANNOUNCE_URL = f"http://{ANNOUNCE_HOST}:1/announce"
SEED_SIZE = 256 * 1024  # one 256 KiB piece; metadata only, no payload files


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def git_head() -> str:
    try:
        out = subprocess.run(
            ["git", "rev-parse", "HEAD"], cwd=str(REPO_ROOT),
            capture_output=True, text=True, timeout=10, check=False,
        )
        return out.stdout.strip() or "unknown"
    except Exception:  # noqa: BLE001
        return "unknown"


def percentile(values: list[float], pct: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    # Nearest-rank percentile (ceil(p/100*n)-1), matching simple client-side
    # measurement rather than numpy interpolation.
    rank = max(1, min(len(ordered), int((pct / 100.0) * len(ordered) + 0.999999)))
    return ordered[rank - 1]


def parse_seconds(value: Any, default: float) -> float:
    if isinstance(value, (int, float)):
        return float(value)
    text = str(value or "").strip().upper()
    if text.endswith("S"):
        try:
            return float(text[:-1])
        except ValueError:
            pass
    try:
        return float(text)
    except ValueError:
        return default


def latency_summary(samples_ms: list[float]) -> dict[str, Any]:
    if not samples_ms:
        return {"samples": 0}
    return {
        "samples": len(samples_ms),
        "min_ms": round(min(samples_ms), 3),
        "p50_ms": round(percentile(samples_ms, 50), 3),
        "p95_ms": round(percentile(samples_ms, 95), 3),
        "p99_ms": round(percentile(samples_ms, 99), 3),
        "max_ms": round(max(samples_ms), 3),
        "mean_ms": round(statistics.fmean(samples_ms), 3),
    }


def cadence(entries: list[dict[str, Any]], path_suffix: str,
            *, gap_threshold_s: float | None = None) -> dict[str, Any]:
    times = [
        float(e["t_offset_s"]) for e in entries
        if e["path"].split("?", 1)[0].endswith(path_suffix)
    ]
    diffs = [b - a for a, b in zip(times, times[1:])]
    out: dict[str, Any] = {
        "requests": len(times),
        "first_t_s": round(times[0], 3) if times else None,
        "last_t_s": round(times[-1], 3) if times else None,
    }
    if diffs:
        out.update({
            "interval_min_s": round(min(diffs), 3),
            "interval_median_s": round(statistics.median(diffs), 3),
            "interval_p95_s": round(percentile(diffs, 95), 3),
            "interval_max_s": round(max(diffs), 3),
            "interval_mean_s": round(statistics.fmean(diffs), 3),
        })
    if gap_threshold_s is not None and times:
        batches: list[list[float]] = [[times[0]]]
        for t in times[1:]:
            if t - batches[-1][-1] > gap_threshold_s:
                batches.append([t])
            else:
                batches[-1].append(t)
        starts = [b[0] for b in batches]
        gaps = [b - a for a, b in zip(starts, starts[1:])]
        out["batches"] = len(batches)
        out["batch_sizes"] = [len(b) for b in batches]
        if gaps:
            out["batch_gap_median_s"] = round(statistics.median(gaps), 3)
            out["batch_gap_max_s"] = round(max(gaps), 3)
    return out


def tracker_call_count(entries: list[dict[str, Any]]) -> int:
    """Number of per-torrent /torrents/trackers detail calls in the proxy log."""
    return sum(
        e["path"].split("?", 1)[0] == "/api/v2/torrents/trackers"
        for e in entries
    )


def wait_tracker_fanout(
    proxy: RecordingProxy, target: int, *, timeout: float = 420.0,
) -> dict[str, Any]:
    """Wait for the first product full-round tracker enrichment to finish.

    For paused metadata-only torrents qB's sync payload does not expose a usable
    tracker URL; the real product lazily calls ``/torrents/trackers`` once per
    torrent while matching tracker domains and creating interval-rule tasks.
    The first main-loop round cannot proceed to rule execution until this fan-out
    finishes, so it is measured separately from steady-state API latency.
    """
    started = time.monotonic()
    last = 0
    while time.monotonic() - started < timeout:
        last = tracker_call_count(proxy.entries())
        if last >= target:
            return {
                "calls": last,
                "target": target,
                "elapsed_s": round(time.monotonic() - started, 3),
                "timed_out": False,
            }
        time.sleep(1.0)
    return {
        "calls": last,
        "target": target,
        "elapsed_s": round(time.monotonic() - started, 3),
        "timed_out": True,
    }


def memory_info() -> dict[str, int]:
    class MEMORYSTATUSEX(ctypes.Structure):
        _fields_ = [
            ("dwLength", ctypes.c_ulong),
            ("dwMemoryLoad", ctypes.c_ulong),
            ("ullTotalPhys", ctypes.c_ulonglong),
            ("ullAvailPhys", ctypes.c_ulonglong),
            ("ullTotalPageFile", ctypes.c_ulonglong),
            ("ullAvailPageFile", ctypes.c_ulonglong),
            ("ullTotalVirtual", ctypes.c_ulonglong),
            ("ullAvailVirtual", ctypes.c_ulonglong),
            ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
        ]

    stat = MEMORYSTATUSEX()
    stat.dwLength = ctypes.sizeof(stat)
    ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(stat))
    return {
        "total_physical_bytes": stat.ullTotalPhys,
        "available_physical_bytes": stat.ullAvailPhys,
        "memory_load_percent": stat.dwMemoryLoad,
    }


def disk_info(paths: list[Path]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for p in paths:
        root = Path(p).anchor or str(p)
        try:
            usage = shutil.disk_usage(root)
            out[str(root)] = {
                "total_bytes": usage.total,
                "free_bytes": usage.free,
            }
        except OSError:
            out[str(root)] = None
    return out


def add_seed_batch(qb, start: int, count: int, save_root: Path,
                   label: str) -> dict[str, Any]:
    """Add metadata-only deterministic torrents with the real-fake tag."""
    save_root.mkdir(parents=True, exist_ok=True)
    started = time.perf_counter()
    first_hash = last_hash = None
    for i in range(start, start + count):
        name = f"cpp-baseline-{i:05d}.bin"
        salt = f"cpp-baseline-v1-{i:05d}"
        raw, ih = torrent.build_stream(
            name, SEED_SIZE, "random", salt,
            ANNOUNCE_URL, torrent.PIECE_LEN,
        )
        qbctl.add_fake(
            qb, raw, ih, str(save_root),
            tags=guard.REAL_FAKE_TAG, category=None, paused=True,
        )
        if first_hash is None:
            first_hash = ih
        last_hash = ih
    elapsed = time.perf_counter() - started
    return {
        "label": label,
        "start_index": start,
        "added": count,
        "elapsed_s": round(elapsed, 3),
        "per_seed_ms": round(1000.0 * elapsed / max(1, count), 2),
        "first_hash": first_hash,
        "last_hash": last_hash,
        "seed_size_bytes": SEED_SIZE,
        "data_written": False,
    }


def wait_qb_ready(port: int, *, timeout: float = 90.0):
    """Wait for qB WebAPI and the guard's BT-socket readiness check."""
    deadline = time.monotonic() + timeout
    last = None
    while time.monotonic() < deadline:
        info = qbctl.status(port)
        last = info
        if info.online and info.version:
            return info
        time.sleep(1.0)
    return last


def wait_exact_count(qb, target: int, timeout: float) -> dict[str, Any]:
    started = time.perf_counter()
    last = 0
    while time.perf_counter() - started < timeout:
        last = len(qb.torrents())
        if last >= target:
            return {"count": last, "elapsed_s": round(time.perf_counter() - started, 3)}
        time.sleep(0.5)
    raise TimeoutError(f"qB torrent count {last} != {target} after {timeout}s")


def direct_full_sync(qb) -> dict[str, Any]:
    started = time.perf_counter()
    raw = qb._call("/sync/maindata?rid=0")
    elapsed = time.perf_counter() - started
    try:
        data = json.loads(raw.decode("utf-8", "replace"))
        torrent_count = len(data.get("torrents") or {})
    except (ValueError, UnicodeDecodeError):
        torrent_count = None
    return {
        "elapsed_s": round(elapsed, 3),
        "response_bytes": len(raw),
        "torrents_in_payload": torrent_count,
    }


def timed_state_request(handle: ProductHandle, path: str) -> tuple[int, float, int]:
    url = handle.base_url + path
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    started = time.perf_counter()
    try:
        with opener.open(url, timeout=60) as resp:
            raw = resp.read()
            status = resp.status
    except urllib.error.HTTPError as exc:
        raw = exc.read()
        status = exc.code
    elapsed = time.perf_counter() - started
    return status, elapsed, len(raw)


def sample_state_p95(handle: ProductHandle, samples: int) -> dict[str, Any]:
    latencies: list[float] = []
    bytes_: list[int] = []
    statuses: list[int] = []
    # One warm-up request is discarded so connection/serialization warm-up
    # does not dominate the steady-state percentile.
    for i in range(samples + 1):
        status, elapsed, size = timed_state_request(
            handle, "/api/state?rid=-1"
        )
        statuses.append(status)
        bytes_.append(size)
        if i > 0 and status == 200:
            latencies.append(elapsed * 1000.0)
        time.sleep(0.2)
    summary = latency_summary(latencies)
    summary["response_bytes_median"] = statistics.median(bytes_[1:]) if len(bytes_) > 1 else None
    summary["http_statuses"] = sorted(set(statuses))
    return summary


def tagged_count(qb, tag: str) -> int:
    path = f"/torrents/info?tag={urllib.parse.quote(tag)}"
    raw = qb._call(path)
    data = json.loads(raw.decode("utf-8", "replace"))
    return len(data) if isinstance(data, list) else 0


def rule_yaml(max_tasks_per_tick: int) -> str:
    # Four-space indentation because these are children of the top-level
    # `config:` mapping in the derived YAML.  Domain matches the local LAN
    # address used by the fixed dead announce URL.
    return f"""
    max_tasks_per_tick: {max_tasks_per_tick}
    trackers:
      baseline:
        domains: ["{ANNOUNCE_HOST}"]
        rules: ["@{RULESET}"]
    {RULESET}:
      {RULE_NAME}:
        trigger: interval
        conditions:
          - size: ">=1KiB"
        actions:
          - add_tags: ["{RULE_TAG}"]
"""


def wait_rule_loaded(case_dir: Path, timeout: float = 60.0) -> str:
    deadline = time.monotonic() + timeout
    last = ""
    while time.monotonic() < deadline:
        text = app.read_log(case_dir)
        if f"规则[{RULESET}.{RULE_NAME}]" in text or "加载规则 1 条" in text:
            return text
        if "Traceback" in text or "配置校验失败" in text or "ValueError" in text:
            raise RuntimeError("product rule startup failed:\n" + text[-6000:])
        last = text[-1500:]
        time.sleep(0.5)
    raise TimeoutError(f"rule did not load; tail:\n{last}")


def measure_rule_throughput(
    handle: ProductHandle, qb, *, warmup: int, target_additional: int,
    duration_s: float, warmup_timeout_s: float = 420.0,
    initial_fanout_s: float | None = None,
    main_tick_s: float = 2.0,
    max_tasks_per_tick: int = 20,
) -> dict[str, Any]:
    wait_rule_loaded(handle.case_dir)
    # The first interval tick is blocked until tracker-domain enrichment and
    # torrent-level task creation finish.  Poll until a small warm-up batch is
    # visible, then measure a bounded completion window.
    deadline = time.monotonic() + warmup_timeout_s
    count = 0
    while time.monotonic() < deadline:
        count = tagged_count(qb, RULE_TAG)
        if count >= warmup:
            break
        time.sleep(0.5)
    if count < warmup:
        return {
            "status": "warmup_timeout",
            "tagged_before_window": count,
            "warmup_timeout_s": warmup_timeout_s,
            "initial_tracker_fanout_s": initial_fanout_s,
            "note": (
                "No rule action reached qB within the allowed initial "
                "tracker-enrichment/task-creation window; inspect copied "
                "product.log and state summary"
            ),
        }

    if target_additional <= 0:
        return {
            "status": "no_remaining_target",
            "warmup_tagged": count,
            "tagged_at_end": count,
            "completed_tags_in_window": 0,
            "window_s": 0.0,
            "completed_actions_per_s": None,
            "configured_max_tasks_per_tick": max_tasks_per_tick,
            "configured_main_tick_s": main_tick_s,
            "initial_tracker_fanout_s": initial_fanout_s,
            "note": (
                "seed count is at/below the warm-up threshold, so there is no "
                "remaining incremental workload for a throughput window; "
                "success is evidenced by qB tags, product logs and state history"
            ),
        }

    t0 = time.perf_counter()
    c0 = count
    last_count = count
    while time.perf_counter() - t0 < duration_s:
        last_count = tagged_count(qb, RULE_TAG)
        if last_count - c0 >= target_additional:
            break
        time.sleep(0.5)
    elapsed = time.perf_counter() - t0
    added = last_count - c0
    return {
        "status": "ok" if added > 0 else "no_progress",
        "warmup_tagged": c0,
        "tagged_at_end": last_count,
        "completed_tags_in_window": added,
        "window_s": round(elapsed, 3),
        "completed_actions_per_s": round(added / elapsed, 3) if elapsed > 0 else None,
        "definition": (
            "distinct qB torrents carrying the rule tag at both window "
            "endpoints; one add_tags action/torrent in this rule"
        ),
        "configured_max_tasks_per_tick": max_tasks_per_tick,
        "configured_main_tick_s": main_tick_s,
        "nominal_rate_per_s": (
            round(max_tasks_per_tick / main_tick_s, 3)
            if main_tick_s > 0 else None
        ),
        "initial_tracker_fanout_s": initial_fanout_s,
        "note": (
            "wall-clock window includes 0.5s external tag polling and qB write "
            "RTT; this is completed-action throughput, not enqueue rate"
        ),
    }


def count_rule_success_logs(case_dir: Path) -> dict[str, Any]:
    text = app.read_log(case_dir)
    pattern = (
        rf"规则\[{re.escape(RULESET)}\.{re.escape(RULE_NAME)}\].*?"
        r"动作\[add_tags\] 成功"
    )
    matches = re.findall(pattern, text)
    return {
        "success_log_lines": len(matches),
        "rule_errors": text.count("规则执行异常"),
        "tracebacks": text.count("Traceback"),
    }


def persist_state_artifacts(case_dir: Path, artifact_dir: Path) -> dict[str, Any] | None:
    """Summarize legacy state.json or schema5 state.json.d shards.

    The real product currently materializes a shard directory.  The large
    torrent shard is copied only below the size cap; manifest and rules shard
    are always retained because they prove rule execution history.
    """
    data_dir = case_dir / "data"
    legacy = data_dir / "state.json"
    shard_dir = data_dir / "state.json.d"
    artifact_dir.mkdir(parents=True, exist_ok=True)

    if legacy.is_file():
        raw = legacy.read_bytes()
        summary: dict[str, Any] = {
            "kind": "legacy_file",
            "path": str(legacy),
            "bytes": len(raw),
            "sha256": hashlib.sha256(raw).hexdigest(),
        }
        try:
            data = json.loads(raw.decode("utf-8"))
            if isinstance(data, dict):
                summary.update({
                    "exec_history_count": len(data.get("exec_history") or {}),
                    "rule_traces_count": len(data.get("rule_traces") or {}),
                    "top_level_keys": sorted(data.keys()),
                })
        except Exception as exc:  # noqa: BLE001
            summary["parse_error"] = repr(exc)
        (artifact_dir / "state.summary.json").write_text(
            json.dumps(summary, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        if len(raw) <= 5 * 1024 * 1024:
            shutil.copy2(legacy, artifact_dir / "state.json")
        return summary

    if not shard_dir.is_dir():
        return None

    files = sorted(p for p in shard_dir.rglob("*") if p.is_file())
    total_bytes = sum(p.stat().st_size for p in files)

    active_files: set[str] = set()
    manifest_path = shard_dir / "manifest.json"
    if manifest_path.is_file():
        try:
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            for entry in (manifest.get("shards") or {}).values():
                if isinstance(entry, dict) and entry.get("file"):
                    active_files.add(str(entry["file"]))
        except Exception:  # noqa: BLE001
            active_files = set()
    active_bytes = sum(
        p.stat().st_size
        for p in files
        if p.name in active_files or p.relative_to(shard_dir).as_posix() in active_files
    )

    shards: dict[str, Any] = {}
    exec_count = 0
    trace_count = 0
    top_keys: set[str] = set()
    for path in files:
        rel = path.relative_to(shard_dir).as_posix()
        is_active = rel in active_files or path.name in active_files
        info = {
            "bytes": path.stat().st_size,
            "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
            "active_manifest_file": is_active,
        }
        # exec_history/rule_traces are logical state keys in the current rules
        # shard.  Old v1 snapshots and *.bak are retained as evidence but are
        # not counted again as current execution history.
        if path.suffix.lower() == ".json" and is_active:
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
                if isinstance(data, dict):
                    top_keys.update(data.keys())
                    exec_count += len(data.get("exec_history") or {})
                    trace_count += len(data.get("rule_traces") or {})
                    info["top_level_keys"] = sorted(data.keys())
            except Exception as exc:  # noqa: BLE001
                info["parse_error"] = repr(exc)
        shards[rel] = info

    summary = {
        "kind": "schema5_shard_directory",
        "path": str(shard_dir),
        "file_count": len(files),
        "total_bytes_including_backups": total_bytes,
        "active_shard_bytes": active_bytes,
        "active_shard_files": sorted(active_files),
        "bytes": active_bytes,
        "sha256": hashlib.sha256(
            "".join(
                f"{rel}:{info['sha256']}" for rel, info in sorted(shards.items())
            ).encode("utf-8")
        ).hexdigest(),
        "exec_history_count": exec_count,
        "rule_traces_count": trace_count,
        "top_level_keys": sorted(top_keys),
        "shards": shards,
    }
    (artifact_dir / "state.summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )

    # Small rule/manifest evidence is always copied.  The torrent snapshot can
    # be tens of MiB at 5000 seeds; copy the whole shard tree only under cap.
    for required in ("manifest.json", "rules.v2.json"):
        src = shard_dir / required
        if src.is_file():
            shutil.copy2(src, artifact_dir / f"state-{required}")
    if total_bytes <= 10 * 1024 * 1024:
        shutil.copytree(
            shard_dir, artifact_dir / "state.json.d", dirs_exist_ok=True
        )
    return summary


def run_product_phase(
    name: str,
    work: Path,
    *,
    qb_port: int,
    count: int,
    rule: bool,
    proxy: RecordingProxy | None,
    settle_s: float = 12.0,
    p95_samples: int = 30,
    ingest_timeout: float = 420.0,
    rule_warmup_timeout_s: float = 420.0,
    rule_measurement_s: float = 35.0,
) -> dict[str, Any]:
    case_dir = work / name
    if case_dir.exists():
        shutil.rmtree(case_dir, ignore_errors=True)
    case_dir.mkdir(parents=True, exist_ok=True)

    qb_target = proxy.port if proxy is not None else qb_port
    started = time.perf_counter()
    handle: ProductHandle | None = None
    phase: dict[str, Any] = {
        "phase": name,
        "qb_target_port": qb_target,
        "case_dir": str(case_dir),
        "rule_enabled": rule,
    }
    try:
        extra = rule_yaml(20) if rule else ""
        handle = start_product(
            case_dir,
            qb_port=qb_target,
            web_port=None,
            main_tick="2S",
            sync_interval="2S",
            state_save_interval="30S",
            extra_yaml=extra,
        )
        phase["web_port"] = handle.web_port

        try:
            raw_config = yaml.safe_load(handle.cfg.read_text(encoding="utf-8")) or {}
            config = raw_config.get("config") or {}
            phase["effective_config"] = {
                key: config.get(key)
                for key in (
                    "main_tick", "sync_interval", "state_save_interval",
                    "max_tasks_per_tick", "trackers",
                    RULESET,
                )
            }
        except Exception as exc:  # noqa: BLE001
            phase["effective_config_error"] = repr(exc)

        web_started = time.perf_counter()
        web_ready = handle.wait_web(timeout=60)
        phase["web_ready"] = web_ready
        phase["web_log_ready_s"] = round(time.perf_counter() - web_started, 3)

        state = handle.wait_state(timeout=90)
        phase["first_api_state_s"] = state["first"]["offset_s"]
        phase["first_api_state_elapsed_wall_s"] = round(
            time.perf_counter() - started, 3
        )

        ingest = handle.wait_torrents(count, timeout=ingest_timeout)
        phase["ingest"] = ingest

        # The first qB full sync only makes the torrent list visible.  Tracker
        # domain enrichment and initial torrent-level rule task creation are
        # part of the same first product refresh; wait for that fan-out before
        # steady-state RSS/API sampling.
        if proxy is not None and count > 1:
            fanout = wait_tracker_fanout(
                proxy, count, timeout=min(420.0, 30.0 + count * 0.12)
            )
            phase["tracker_fanout"] = fanout
        else:
            phase["tracker_fanout"] = {
                "calls": None, "target": count, "elapsed_s": None,
                "timed_out": None, "reason": "no recording proxy",
            }

        # Let incremental syncs and qB write propagation settle.
        time.sleep(settle_s)
        phase["rss"] = handle.rss.resident_stats(last_seconds=10.0)

        if not rule:
            phase["api_state_p95"] = sample_state_p95(handle, p95_samples)
        else:
            qb = qbctl.qb_for(qb_port)
            warmup = min(20, count)
            target_additional = min(200, max(0, count - warmup))
            phase["rule_throughput"] = measure_rule_throughput(
                handle, qb, warmup=warmup,
                target_additional=target_additional,
                duration_s=rule_measurement_s,
                warmup_timeout_s=rule_warmup_timeout_s,
                initial_fanout_s=(phase.get("tracker_fanout") or {}).get("elapsed_s"),
                main_tick_s=parse_seconds(
                    (phase.get("effective_config") or {}).get("main_tick"), 2.0
                ),
                max_tasks_per_tick=int(
                    (phase.get("effective_config") or {}).get("max_tasks_per_tick")
                    or 20
                ),
            )
            phase["rule_log_counts"] = count_rule_success_logs(case_dir)

        phase["product_version"] = None
        try:
            from auto_qb import __version__ as pv  # noqa: PLC0415

            phase["product_version"] = pv
        except Exception:  # noqa: BLE001
            pass

        rc = handle.graceful_stop(timeout=90)
        phase["exit_code"] = rc
        phase["stopped_cleanly"] = rc == 0
        phase["elapsed_total_s"] = round(time.perf_counter() - started, 3)
        return phase
    except Exception as exc:  # noqa: BLE001
        phase["error"] = repr(exc)
        if handle is not None:
            phase["log_tail"] = handle.log_tail(8000)
            try:
                handle.graceful_stop(timeout=30)
            except Exception:  # noqa: BLE001
                pass
        raise
    finally:
        try:
            artifact_dir = RESULTS_DIR / name
            artifact_dir.mkdir(parents=True, exist_ok=True)
            if handle is not None:
                shutil.copy2(handle.cfg, artifact_dir / "derived-config.yml")
                product_log = app.log_path(case_dir)
                if product_log.is_file():
                    shutil.copy2(product_log, artifact_dir / "product.log")

            state_summary = persist_state_artifacts(case_dir, artifact_dir)
            if state_summary is not None:
                phase["state_persistence"] = state_summary
        except Exception as exc:  # noqa: BLE001
            phase["artifact_error"] = repr(exc)

        if proxy is not None:
            # Entries are copied before proxy.stop(); caller summarizes.
            phase["_proxy_entries"] = proxy.entries()


def build_markdown(report: dict[str, Any]) -> str:
    env = report["environment"]
    idle = report["phases"].get("idle", {})
    full = report["phases"].get("full", {})
    rule_phase = report["phases"].get("rule", {})
    qb_full = report.get("qb_direct_full_sync")
    cad = report.get("sync_cadence") or {}
    writes = report.get("rule_write_cadence") or {}
    thr = rule_phase.get("rule_throughput", {})
    p95 = full.get("api_state_p95", {})

    def mb(value: int | None) -> str:
        return f"{value / 1024 / 1024:.1f} MiB" if isinstance(value, int) else "n/a"

    def na(value: Any) -> str:
        return "n/a" if value is None else str(value)

    def fanout_text(phase: dict[str, Any]) -> str:
        fanout = phase.get("tracker_fanout") or {}
        if fanout.get("calls") is None:
            return "未采集（该阶段未启用记录代理）"
        return f"{na(fanout.get('elapsed_s'))} s / {na(fanout.get('calls'))} 次"

    rule_cfg = rule_phase.get("effective_config") or {}
    main_tick_s = parse_seconds(
        rule_cfg.get("main_tick") or env["config"]["main_tick_s"], 2.0
    )
    max_tasks = rule_cfg.get("max_tasks_per_tick")
    if max_tasks is None:
        max_tasks = env["config"]["max_tasks_per_tick"]
    nominal_rate = (
        round(float(max_tasks) / main_tick_s, 2) if main_tick_s > 0 else None
    )
    rule_logs = rule_phase.get("rule_log_counts", {})
    rule_log_path = RESULTS_DIR / "rule" / "product.log"
    final_log_success = None
    if rule_log_path.is_file():
        final_log_success = rule_log_path.read_text(encoding="utf-8", errors="replace").count(
            "动作[add_tags] 成功"
        )
    write_span_s = None
    write_span_rate = None
    if writes.get("requests") and writes.get("first_t_s") is not None and writes.get("last_t_s") is not None:
        write_span_s = round(writes["last_t_s"] - writes["first_t_s"], 3)
        if write_span_s > 0:
            write_span_rate = round(writes["requests"] / write_span_s, 3)
    rule_lines = [
        "### 规则任务吞吐",
        "",
        f"规则 `{RULESET}.{RULE_NAME}` 条件为 `size>=1KiB`，动作为 "
        f"`add_tags:{RULE_TAG}`；实际配置 `main_tick={na(rule_cfg.get('main_tick'))}`、"
        f"`max_tasks_per_tick={na(max_tasks)}`，按每 tick 上限换算的标称速率 "
        f"{na(nominal_rate)} tasks/s（不是实测完成速率）。",
        "",
    ]
    rule_state = rule_phase.get("state_persistence") or {}
    if cad.get("requests", 0) >= 2:
        sync_observation = (
            f"轻量代理记录 qB `sync/maindata` 请求 {cad.get('requests')} 次，"
            f"间隔中位数 {cad.get('interval_median_s')} s、p95 "
            f"{cad.get('interval_p95_s')} s、最大 {cad.get('interval_max_s')} s"
            f"（实际 `sync_interval={na(rule_cfg.get('sync_interval') or env['config']['sync_interval_s'])}`）。"
        )
    else:
        sync_observation = (
            f"轻量代理在满载阶段仅记录到 {cad.get('requests', 0)} 个完整 "
            "`sync/maindata` 响应，无法计算请求间隔；配置值 "
            f"`sync_interval={na(rule_cfg.get('sync_interval') or env['config']['sync_interval_s'])}` "
            "不能代替实测节拍。首轮 tracker 补全、qB 长轮询或产品主循环阻塞都可能"
            "使后续请求在采样窗口结束前未完成；现有轻量代理没有单独记录请求开始时间，"
            "因此未进一步归因。"
        )
    if thr.get("status") == "warmup_timeout":
        rule_lines += [
            f"- **未测得稳态吞吐**：warm-up 超时；窗口前标签数 "
            f"{thr.get('tagged_before_window')}，超时 {thr.get('warmup_timeout_s')} s。",
            f"- 首轮 tracker 补全耗时：{thr.get('initial_tracker_fanout_s')} s"
            "（若为 null，说明该阶段没有 recording proxy）。",
            f"- 产品日志 `动作[add_tags] 成功` 行数："
            f"{rule_logs.get('success_log_lines')}；"
            f"规则异常 {rule_logs.get('rule_errors')}、"
            f"Traceback {rule_logs.get('tracebacks')}。",
            "- 已保留该阶段 `derived-config.yml`、`product.log` 与 "
            "`state.summary.json` 到结果目录，可判断是 tracker 补全、规则绑定、"
            "条件未命中还是写动作失败。",
            "",
        ]
    elif thr.get("status") == "no_remaining_target":
        rule_lines += [
            "- 样本种子数不超过 warm-up 阈值，没有剩余增量可供吞吐窗口测量；"
            "因此窗口速率为 `n/a`，不能把 0 当作 5000 种子稳态吞吐。",
            f"- warm-up 后标签数为 {na(thr.get('warmup_tagged'))}；"
            f"产品日志成功行 {rule_logs.get('success_log_lines')}，"
            f"state 规则历史 {rule_state.get('exec_history_count')} / "
            f"trace {rule_state.get('rule_traces_count')}。",
            "",
        ]
    else:
        rule_lines += [
            f"- 测量窗口：{na(thr.get('window_s'))} s；窗口内新增打标种子 "
            f"{na(thr.get('completed_tags_in_window'))}；实测完成速率 **"
            f"{na(thr.get('completed_actions_per_s'))} tasks/s**。",
            f"- warm-up 起点标签数 {na(thr.get('warmup_tagged'))}，"
            f"窗口结束标签数 {na(thr.get('tagged_at_end'))}；"
            f"首轮 tracker 补全耗时 {na(thr.get('initial_tracker_fanout_s'))} s"
            "（不计入吞吐窗口）。",
            f"- 测量窗口结束时产品日志正则匹配 `动作[add_tags] 成功` "
            f"{rule_logs.get('success_log_lines')} 行；规则异常 "
            f"{rule_logs.get('rule_errors')}、Traceback "
            f"{rule_logs.get('tracebacks')}。",
            f"- 优雅退出后复制的完整 `rule/product.log` 简单子串计数为 "
            f"{final_log_success}；代理最终记录 {writes.get('requests')} 个 "
            f"addTags、state 中 `exec_history={rule_state.get('exec_history_count')}`。"
            "各计数时点不同，停止阶段可能仍有最后动作/状态写入；因此窗口速率以"
            " qB 标签差为准，总动作量同时保留日志、代理与 state 三个口径。",
            f"- 代理记录 addTags 请求 {na(writes.get('requests'))} 次、"
            f"写批次 {na(writes.get('batches'))} 个；批间隔中位数 "
            f"{na(writes.get('batch_gap_median_s'))} s、最大 "
            f"{na(writes.get('batch_gap_max_s'))} s（批次按 >1 s 间隔切分）。"
            f"按首末请求墙钟跨度 {write_span_s} s 折算约 "
            f"{write_span_rate} actions/s，包含启动等待、批次间隔和尾段，"
            "不是测量窗口内的稳态速率。",
        ]
    if rule_state:
        rule_lines += [
            f"- 规则阶段退出后 state 为 schema5 分片目录：活动片 "
            f"{rule_state.get('active_shard_bytes')} B、"
            f"{rule_state.get('file_count')} 个文件（含备份/旧版），"
            f"`exec_history={rule_state.get('exec_history_count')}`、"
            f"`rule_traces={rule_state.get('rule_traces_count')}`；"
            "`manifest.json` 与 `rules.v2.json` 已复制到该阶段结果目录。",
        ]
    rule_lines.append("")

    lines = [
        "# Python 版 5000 合成种子真机基线",
        "",
        f"生成时间（UTC）：{report['generated_at']}",
        "",
        "本报告由 `src-cpp/tools/baseline_5000.py` 在白名单测试 qB "
        f"`{env['qb']['port']}`（{env['qb']['version']}）与真实 Python 产品 "
        f"`{env['product_version']}` 上采集。种子为 **metadata-only / no-data** "
        f"的 `real-fake` 合成种子（单文件 {SEED_SIZE // 1024} KiB，本机 LAN 地址的"
        "死 tracker 端口），"
        "未写入约 1.25 GB 载荷；因此本结果反映控制面、状态存储、API 序列化与规则"
        "调度，不代表真实 BT 下载/上传吞吐或磁盘写入带宽。",
        "",
        "历史 `memory-bank/testing/sim-5000.md` 是独立 HTTP 仿真服务端的口径参考"
        "（如首轮 14.4 s、约 10.6 tasks/s），**不是本次真机数字**；下表均为本次"
        "真实 qB + Python 产品实测。",
        "",
        "## 1. 关键结果",
        "",
        "| 指标 | 10 种子空闲档 | 5000 种子满载档 |",
        "| --- | ---: | ---: |",
        f"| RSS 常驻中位数（末 10 s 窗口） | {mb(idle.get('rss', {}).get('rss_median_bytes'))} | {mb(full.get('rss', {}).get('rss_median_bytes'))} |",
        f"| RSS 采样峰值（全进程） | {mb(idle.get('rss', {}).get('peak_working_set_bytes'))} | {mb(full.get('rss', {}).get('peak_working_set_bytes'))} |",
        f"| 首次 `/api/state` 200（相对产品启动） | {idle.get('first_api_state_s')} s | {full.get('first_api_state_s')} s |",
        f"| 产品 store 首轮灌齐种子数（首份视图） | {idle.get('ingest', {}).get('elapsed_s')} s（{idle.get('ingest', {}).get('count')}） | {full.get('ingest', {}).get('elapsed_s')} s（{full.get('ingest', {}).get('count')}） |",
        f"| 首轮 tracker 详情补全（代理计数） | {fanout_text(idle)} | {fanout_text(full)} |",
        f"| 优雅退出后 state 活动片字节 / 规则历史 | "
        f"{idle.get('state_persistence', {}).get('active_shard_bytes')} / "
        f"{idle.get('state_persistence', {}).get('exec_history_count')} | "
        f"{full.get('state_persistence', {}).get('active_shard_bytes')} / "
        f"{full.get('state_persistence', {}).get('exec_history_count')} |",
        "",
        f"直接 qB 全量 `sync/maindata?rid=0`：{qb_full.get('elapsed_s') if qb_full else 'n/a'} s，"
        f"响应 {qb_full.get('response_bytes') if qb_full else 'n/a'} 字节，"
        f"解析种子 {qb_full.get('torrents_in_payload') if qb_full else 'n/a'}。",
        "",
        "### `/api/state?rid=-1` 全量延迟（满载稳态）",
        "",
        f"样本数 {p95.get('samples')}（另丢弃 1 次预热）；响应体中位数约 "
        f"{p95.get('response_bytes_median')} 字节。",
        "",
        "| min | p50 | p95 | p99 | max | mean |",
        "| ---: | ---: | ---: | ---: | ---: | ---: |",
        f"| {p95.get('min_ms')} ms | {p95.get('p50_ms')} ms | "
        f"{p95.get('p95_ms')} ms | {p95.get('p99_ms')} ms | "
        f"{p95.get('max_ms')} ms | {p95.get('mean_ms')} ms |",
        "",
    ]
    lines.extend(rule_lines)
    lines += [
        "### 同步/节拍观测",
        "",
        sync_observation,
        "",
        "产品未在 `/api/status` 暴露主循环内部 tick 耗时或漂移计数器，因此这里"
        "报告的是外部可观测的 qB 同步请求节拍与规则写批次节拍；不能把它等同于"
        "内部 `main_tick` 调度漂移。规则吞吐的批次间隔可作为主循环节拍的间接证据。",
        "",
        "## 2. 测量方法与样本口径",
        "",
        "- 种子：5000 个，单文件 256 KiB，`build_stream` 生成的元数据种子，"
        "`real-fake` 标签、本机 LAN 地址死 announce 端口、保存到内存盘 R: 的"
        "独立目录；不写载荷。",
        "- RSS：每 0.2 s 用 `psapi.GetProcessMemoryInfo` 读取真实 Python 子进程"
        "（PID 取自 `state.lock.meta.json`）；常驻值取停止前最后 10 s 样本中位数，"
        "峰值取整个产品生命周期的 `PeakWorkingSetSize`。采样间隔可能漏掉极短尖峰。",
        "- 启动：产品进程 `Popen` 后首次 HTTP 200 且 JSON 可解析的 "
        "`/api/state?rid=-1` 相对耗时；Web 日志就绪时间另列。",
        "- 首轮灌入（首份视图）：`/api/state?view=torrent` 中种子数首次达到"
        "目标的耗时；该视图在首轮 qB 全量同步后提前发布，**不包含**后续逐种子"
        "tracker 详情补全。",
        "- Tracker 补全：通过轻量代理统计 `/torrents/trackers` 调用数达到种子数"
        "的墙钟耗时；真实产品在这一首轮刷新中同步完成 tracker 域名匹配、规则任务"
        "创建等阶段，因此规则 warm-up 也可能等待该补全。",
        "- 全量 state 延迟：tracker 补全完成后再等待约 8 s，顺序发起 "
        f"{p95.get('samples')} 次请求（另 1 次预热丢弃），客户端 `perf_counter`；"
        "不并发，避免把 HTTP 并发排队混入单请求延迟。",
        "- 规则吞吐：先等待 tracker 补全及最多 420 s 的 warm-up（20 个标签），"
        "再以 qB `/torrents/info?tag=...` 的标签计数差作为完成动作数；测量窗口"
        "目标为新增 200 个或最长 35 s。它是完成速率，不是命令入队速率。"
        "若 warm-up 超时，报告不会把零标签解释为稳态吞吐，而会保留阶段日志。",
        "- state 落盘：产品优雅退出后汇总 `data/state.json` 或当前版本的 "
        "`data/state.json.d/` 分片目录，记录活动片字节数、全部文件字节数、"
        "SHA256、`exec_history` 与 `rule_traces` 条目数；备份和旧版本片单独列示，"
        "但不重复计入当前规则历史。规则阶段的 `manifest.json` 与 "
        "`rules.v2.json` 始终复制；整片目录超过 10 MiB 时不复制原始 torrent 片。",
        "- 所有时间均为墙钟；机器为 Windows 11、回环 qB，未做网络或磁盘载荷压测。",
        "",
        "## 3. 环境指纹",
        "",
        "```json",
        json.dumps(env, ensure_ascii=False, indent=2),
        "```",
        "",
        "## 4. 原始数据与复跑",
        "",
        f"- 结构化结果：`{RESULTS_DIR.relative_to(SRC_CPP_DIR)}/report.json`"
        "（本 Markdown 由同一脚本生成）。",
        f"- 逐阶段/采样明细：`{RESULTS_DIR.relative_to(SRC_CPP_DIR)}/<phase>/`"
        "（派生配置、产品日志、state 摘要）与同级 `*_proxy_entries.json`。",
        "- 复跑：",
        "",
        "```powershell",
        ".venv\\Scripts\\python.exe src-cpp\\tools\\baseline_5000.py",
        "```",
        "",
        "默认开始前清理 `real-fake` 种子与 R: 自建目录，结束后再次清理并优雅关闭"
        "测试 qB；可用 `--keep-qb`、`--keep-work`、`--no-cleanup` 保留现场。",
        "",
    ]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="baseline_5000")
    ap.add_argument("--count", type=int, default=5000)
    ap.add_argument("--idle-count", type=int, default=10)
    ap.add_argument("--port", type=int, default=instances.SECONDARY)
    ap.add_argument("--save-root", type=Path,
                    default=Path("R:/qbt-fake/cpp-baseline"))
    ap.add_argument("--work", type=Path,
                    default=Path(os.environ.get("TEMP", "/tmp")) / "cpp-baseline")
    ap.add_argument("--keep-qb", action="store_true")
    ap.add_argument("--keep-work", action="store_true")
    ap.add_argument("--no-cleanup", action="store_true")
    ap.add_argument("--rule-warmup-timeout-s", type=float, default=420.0)
    ap.add_argument("--rule-measurement-s", type=float, default=35.0)
    ap.add_argument(
        "--markdown-from", type=Path, default=None,
        help="regenerate BASELINE-5000.md from an existing report.json without qB",
    )
    args = ap.parse_args(argv)

    if args.markdown_from is not None:
        report_data = json.loads(args.markdown_from.read_text(encoding="utf-8"))
        REPORT_PATH.write_text(
            build_markdown(report_data), encoding="utf-8"
        )
        print(f"[done] {REPORT_PATH}")
        return 0

    if args.idle_count > args.count:
        ap.error("--idle-count must be <= --count")

    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    args.work.mkdir(parents=True, exist_ok=True)
    started_at = now_iso()
    qb = qbctl.qb_for(args.port)
    if qbctl.listening(args.port) is None:
        print(f"[..] starting qB {args.port}")
        rc = qbctl.up(args.port)
        if rc != 0:
            raise SystemExit(f"real.up failed rc={rc}")
    info = wait_qb_ready(args.port, timeout=90.0)
    if not info.online:
        raise RuntimeError(f"qB {args.port} offline after readiness wait: {info.connection}")

    cleanup_done = False
    proxy_full: RecordingProxy | None = None
    proxy_rule: RecordingProxy | None = None
    report: dict[str, Any] = {
        "generated_at": started_at,
        "completed_at": None,
        "script": "src-cpp/tools/baseline_5000.py",
        "git_head": git_head(),
        "environment": {
            "python": platform.python_version(),
            "platform": platform.platform(),
            "cpu_identifier": os.environ.get("PROCESSOR_IDENTIFIER"),
            "cpu_logical_count": os.cpu_count(),
            **memory_info(),
            "disks": disk_info([Path("C:/"), args.save_root]),
            "qb": {
                "port": args.port,
                "version": info.version,
                "exe": info.exe,
                "connection": info.connection,
            },
            "product_version": None,
            "config": {
                "main_tick_s": 2.0,
                "sync_interval_s": 2.0,
                "state_save_interval_s": 30.0,
                "max_tasks_per_tick": 20,
            },
            "seed": {
                "count": args.count,
                "idle_count": args.idle_count,
                "size_bytes_each": SEED_SIZE,
                "no_data": True,
                "save_root": str(args.save_root),
                "announce": ANNOUNCE_URL,
                "tag": guard.REAL_FAKE_TAG,
                "rule_tag": RULE_TAG,
            },
        },
        "seed_phases": [],
        "qb_direct_full_sync": None,
        "phases": {},
        "sync_cadence": None,
        "rule_write_cadence": None,
        "cleanup": None,
        "errors": [],
    }

    try:
        print("[reset] removing prior real-fake seeds and managed save root")
        qbctl.reset_fakes(
            args.port, delete_files=True, category=None,
            purge_roots=[args.save_root], yes=True, remove_timeout=300.0,
        )

        print(f"[seeds] adding idle set {args.idle_count}")
        idle_seed = add_seed_batch(
            qb, 0, args.idle_count, args.save_root, "idle"
        )
        report["seed_phases"].append(idle_seed)
        wait_exact_count(qb, args.idle_count, 180)

        print("[phase] idle product (10 seeds)")
        idle = run_product_phase(
            "idle", args.work, qb_port=args.port, count=args.idle_count,
            rule=False, proxy=None, settle_s=8.0, p95_samples=20,
            ingest_timeout=180,
        )
        report["phases"]["idle"] = idle
        report["environment"]["product_version"] = idle.get("product_version")

        print(f"[seeds] adding remaining {args.count - args.idle_count}")
        full_seed = add_seed_batch(
            qb, args.idle_count, args.count - args.idle_count,
            args.save_root, "full",
        )
        report["seed_phases"].append(full_seed)
        wait_exact_count(qb, args.count, 300)
        report["qb_direct_full_sync"] = direct_full_sync(qb)

        proxy_port = app.free_port()
        proxy_full = RecordingProxy(
            args.port, proxy_port, store_bodies=False
        ).start()
        print(f"[phase] full product (5000) via proxy {proxy_port}")
        full = run_product_phase(
            "full", args.work, qb_port=args.port, count=args.count,
            rule=False, proxy=proxy_full, settle_s=8.0, p95_samples=30,
            ingest_timeout=420,
        )
        report["phases"]["full"] = full
        full_entries = full.pop("_proxy_entries", [])
        report["sync_cadence"] = cadence(
            full_entries, "/sync/maindata",
        )
        # Keep the raw lightweight entries for audit (no response bodies).
        (RESULTS_DIR / "full_proxy_entries.json").write_text(
            json.dumps(full_entries, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

        proxy_full.stop()
        proxy_full = None

        proxy_port = app.free_port()
        proxy_rule = RecordingProxy(
            args.port, proxy_port, store_bodies=False
        ).start()
        print("[phase] rule throughput product")
        rule_phase = run_product_phase(
            "rule", args.work, qb_port=args.port, count=args.count,
            rule=True, proxy=proxy_rule, settle_s=2.0, p95_samples=0,
            ingest_timeout=420,
            rule_warmup_timeout_s=args.rule_warmup_timeout_s,
            rule_measurement_s=args.rule_measurement_s,
        )
        report["phases"]["rule"] = rule_phase
        rule_entries = rule_phase.pop("_proxy_entries", [])
        report["rule_write_cadence"] = cadence(
            rule_entries, "/torrents/addTags", gap_threshold_s=1.0,
        )
        (RESULTS_DIR / "rule_proxy_entries.json").write_text(
            json.dumps(rule_entries, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        proxy_rule.stop()
        proxy_rule = None

    except Exception as exc:  # noqa: BLE001
        report["errors"].append(repr(exc))
        print(f"[error] {exc}", file=sys.stderr)
        raise
    finally:
        for proxy in (proxy_full, proxy_rule):
            if proxy is not None:
                try:
                    proxy.stop()
                except Exception:  # noqa: BLE001
                    pass

        if not args.no_cleanup:
            print("[cleanup] deleting real-fake seeds and managed data")
            try:
                cleanup = qbctl.reset_fakes(
                    args.port, delete_files=True, category=None,
                    purge_roots=[args.save_root], yes=True,
                    remove_timeout=300.0,
                )
                report["cleanup"] = {
                    "deleted": len(cleanup["deleted_torrents"]),
                    "purged_roots": cleanup["purged_roots"],
                }
                cleanup_done = True
            except Exception as exc:  # noqa: BLE001
                report["cleanup"] = {"error": repr(exc)}
                print(f"[cleanup-error] {exc}", file=sys.stderr)

            if not args.keep_work:
                shutil.rmtree(args.work, ignore_errors=True)

            if not args.keep_qb:
                print("[cleanup] graceful qB shutdown")
                try:
                    qbctl.down(args.port)
                except Exception as exc:  # noqa: BLE001
                    report.setdefault("errors", []).append(
                        f"qb down failed: {exc!r}"
                    )
        else:
            print("[cleanup] skipped by --no-cleanup")

        report["completed_at"] = now_iso()
        report_path = RESULTS_DIR / "report.json"
        report_path.write_text(
            json.dumps(report, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        try:
            markdown = build_markdown(report)
            REPORT_PATH.write_text(markdown, encoding="utf-8")
            print(f"[done] {REPORT_PATH}")
        except Exception as exc:  # noqa: BLE001
            report["markdown_error"] = repr(exc)
            report_path.write_text(
                json.dumps(report, ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8",
            )
            print(f"[markdown-error] {exc}", file=sys.stderr)
        print(f"[done] {report_path}")
    return 1 if report.get("errors") else 0


if __name__ == "__main__":
    raise SystemExit(main())
