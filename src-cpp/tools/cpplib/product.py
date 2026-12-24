"""Derived auto-qb product process, graceful stop and RSS sampling.

Config is generated exclusively through ``tests/real/lib/app.py:write_config``
(a derived case directory).  The production ``config.yml`` and
``auto-qb-data/`` are never read or written.  Stop uses an in-process
SIGTERM raised by a watchdog thread in ``graceful_runner.py`` (Windows external
terminate is a hard kill and skips state flush); no taskkill is used.
"""
from __future__ import annotations

import ctypes
import json
import os
import shutil
import subprocess
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

from .bootstrap import REPO_ROOT, prepare_imports

prepare_imports()
from lib import app, instances  # noqa: E402

_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def free_web_port() -> int:
    return app.free_port()


def write_derived_config(
    case_dir: Path,
    *,
    qb_port: int | None = None,
    web_port: int | None = None,
    main_tick: str = "2S",
    sync_interval: str = "2S",
    state_save_interval: str = "30S",
    extra_yaml: str = "",
) -> tuple[Path, int]:
    """Create a derived config via the sanctioned writer, then patch timing.

    ``extra_yaml`` is raw YAML indented at four spaces (top-level ``config:``
    children) appended to the file.  Used for rules/throughput experiments;
    it is still a throwaway file inside the case directory.
    """
    case_dir = Path(case_dir)
    case_dir.mkdir(parents=True, exist_ok=True)
    if qb_port is None:
        qb_port = instances.SECONDARY
    web_port = web_port or free_web_port()
    cfg = app.write_config(case_dir, web_port=web_port, qb_port=qb_port)
    text = cfg.read_text(encoding="utf-8")

    # Set the stock main_tick and inject sync/state intervals right after it.
    lines = text.splitlines()
    out: list[str] = []
    injected = False
    for line in lines:
        stripped = line.strip()
        if stripped.startswith("main_tick:"):
            out.append(f"    main_tick: {main_tick}")
            out.append(f"    sync_interval: {sync_interval}")
            out.append(f"    state_save_interval: {state_save_interval}")
            injected = True
        else:
            out.append(line)
    if not injected:
        raise RuntimeError("derived config did not contain main_tick; cannot patch")
    if extra_yaml.strip():
        out.append(extra_yaml.rstrip("\n"))
    cfg.write_text("\n".join(out) + "\n", encoding="utf-8")

    app.assert_cfg_target(cfg, qb_port=qb_port)
    return cfg, int(web_port)


def write_sentinel_runner(case_dir: Path) -> Path:
    """Copy the maintained watchdog runner into the case directory."""
    case_dir = Path(case_dir)
    runner = case_dir / "graceful_stop_runner.py"
    template = Path(__file__).with_name("graceful_runner.py")
    shutil.copyfile(template, runner)
    return runner


class RssSampler:
    """Poll WorkingSetSize / PeakWorkingSetSize of the real interpreter PID.

    The venv ``python.exe`` is a small launcher; the real code runs in the PID
    recorded in ``state.lock.meta.json`` (app.AppProc.real_pid).  Until that
    file exists we sample the launcher PID, which is a negligible lower bound.
    """

    class _Counters(ctypes.Structure):
        _fields_ = [
            ("cb", ctypes.c_ulong),
            ("PageFaultCount", ctypes.c_ulong),
            ("PeakWorkingSetSize", ctypes.c_size_t),
            ("WorkingSetSize", ctypes.c_size_t),
            ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
            ("QuotaPagedPoolUsage", ctypes.c_size_t),
            ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
            ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
            ("PagefileUsage", ctypes.c_size_t),
            ("PeakPagefileUsage", ctypes.c_size_t),
        ]

    def __init__(self, proc: app.AppProc, interval: float = 0.2):
        self.proc = proc
        self.interval = interval
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self.samples: list[dict[str, float]] = []
        self.peak_ws = 0
        self._real_pid: int | None = None

    def _pid(self) -> int:
        try:
            pid = self.proc.real_pid()
            if pid:
                self._real_pid = pid
                return pid
        except Exception:  # noqa: BLE001
            pass
        return self._real_pid or self.proc.pid

    def _read(self) -> tuple[int, int] | None:
        pid = self._pid()
        kernel32 = ctypes.windll.kernel32
        psapi = ctypes.windll.psapi
        handle = kernel32.OpenProcess(0x1000, False, pid)  # QUERY_INFORMATION
        if not handle:
            return None
        try:
            counters = self._Counters()
            counters.cb = ctypes.sizeof(self._Counters)
            if psapi.GetProcessMemoryInfo(
                handle, ctypes.byref(counters), counters.cb
            ):
                return counters.WorkingSetSize, counters.PeakWorkingSetSize
        finally:
            kernel32.CloseHandle(handle)
        return None

    def _loop(self) -> None:
        while not self._stop.is_set():
            pair = self._read()
            if pair:
                ws, peak = pair
                self.samples.append({
                    "t": time.monotonic(), "rss": ws, "peak": peak,
                })
                self.peak_ws = max(self.peak_ws, peak)
            self._stop.wait(self.interval)

    def start(self) -> "RssSampler":
        self._thread = threading.Thread(target=self._loop, daemon=True)
        self._thread.start()
        return self

    def stop(self) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=2)

    def resident_stats(self, *, last_seconds: float = 10.0) -> dict[str, Any]:
        if not self.samples:
            return {"samples": 0}
        last_t = self.samples[-1]["t"]
        window = [s["rss"] for s in self.samples if last_t - s["t"] <= last_seconds]
        ws = sorted(window or [self.samples[-1]["rss"]])
        median = ws[len(ws) // 2]
        return {
            "samples": len(self.samples),
            "window_seconds": last_seconds,
            "rss_median_bytes": median,
            "rss_last_bytes": self.samples[-1]["rss"],
            "rss_min_bytes": min(s["rss"] for s in self.samples),
            "rss_max_bytes": max(s["rss"] for s in self.samples),
            "peak_working_set_bytes": self.peak_ws
            or max(s["peak"] for s in self.samples),
        }


class ProductHandle:
    def __init__(self, case_dir: Path, cfg: Path, web_port: int,
                 proc: app.AppProc, t0_mono: float, log_fh=None):
        self.case_dir = Path(case_dir)
        self.cfg = Path(cfg)
        self.web_port = web_port
        self.proc = proc
        self.t0_mono = t0_mono
        self.log_fh = log_fh
        self.rss = RssSampler(proc).start()
        self.stop_flag = self.case_dir / "stop.flag"

    @property
    def base_url(self) -> str:
        return f"http://127.0.0.1:{self.web_port}"

    def wait_web(self, timeout: float = 45.0) -> bool:
        """Wait for the product log's Web UI ready line.

        ``lib.app.AppProc.wait_web(timeout)`` is the maintained implementation.
        If it is unavailable the wait is reported as not ready (never as a
        silent success); callers still poll ``/api/state`` as the authority.
        """
        fn = getattr(self.proc, "wait_web", None)
        if fn is None:
            return False
        try:
            return bool(fn(timeout=timeout))
        except Exception:  # noqa: BLE001 - /api/state polling is authoritative
            return False

    def api(self, path: str, *, method: str = "GET", body: Any = None,
            timeout: float = 20.0) -> tuple[int, Any, float]:
        url = self.base_url + path
        data = None
        headers = {}
        if body is not None:
            data = json.dumps(body).encode("utf-8")
            headers["Content-Type"] = "application/json"
        req = urllib.request.Request(
            url, data=data, method=method, headers=headers
        )
        started = time.perf_counter()
        try:
            with _OPENER.open(req, timeout=timeout) as resp:
                raw = resp.read()
                status = resp.status
        except urllib.error.HTTPError as e:
            raw = e.read()
            status = e.code
        elapsed = time.perf_counter() - started
        try:
            parsed = json.loads(raw.decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            parsed = raw.decode("utf-8", "replace")
        return status, parsed, elapsed

    def wait_state(self, timeout: float = 60.0, interval: float = 0.15,
                   path: str = "/api/state?rid=-1") -> dict[str, Any]:
        deadline = time.monotonic() + timeout
        first = None
        last_err = None
        while time.monotonic() < deadline:
            try:
                status, payload, _ = self.api(path, timeout=5.0)
                if status == 200 and isinstance(payload, dict):
                    if first is None:
                        first = {
                            "offset_s": round(time.monotonic() - self.t0_mono, 3),
                            "payload": payload,
                        }
                    return {"first": first, "payload": payload}
            except Exception as exc:  # noqa: BLE001
                last_err = repr(exc)
            time.sleep(interval)
        tail = self.log_tail(3000)
        raise TimeoutError(
            f"product /api/state never became ready (alive={self.proc.alive()}, "
            f"last_err={last_err})\n--- log tail ---\n{tail}"
        )

    def wait_torrents(self, count: int, timeout: float = 120.0,
                      interval: float = 0.5) -> dict:
        deadline = time.monotonic() + timeout
        last = None
        while time.monotonic() < deadline:
            try:
                status, payload, _ = self.api(
                    "/api/state?view=torrent&rid=-1", timeout=10.0
                )
                if status == 200 and isinstance(payload, dict):
                    torrents = payload.get("torrents") or []
                    last = len(torrents)
                    if last >= count:
                        return {
                            "count": last,
                            "elapsed_s": round(time.monotonic() - self.t0_mono, 3),
                            "rid": payload.get("rid"),
                        }
            except Exception:  # noqa: BLE001
                pass
            time.sleep(interval)
        raise TimeoutError(f"only {last}/{count} torrents in product store")

    def wait_command(self, cmd_id: str, timeout: float = 30.0) -> dict:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            st, receipt, _ = self.api(f"/api/cmd/{cmd_id}", timeout=10.0)
            if st == 200 and isinstance(receipt, dict) and \
                    receipt.get("status") != "pending":
                return receipt
            time.sleep(0.25)
        raise TimeoutError(f"command {cmd_id} did not finish within {timeout}s")

    def command(self, path: str, body: dict, *, timeout: float = 20.0,
                cmd_timeout: float = 30.0) -> dict:
        status, resp, _ = self.api(path, method="POST", body=body, timeout=timeout)
        if status != 200 or not isinstance(resp, dict) or not resp.get("cmd_id"):
            raise RuntimeError(f"command enqueue failed {path}: {status} {resp}")
        return self.wait_command(resp["cmd_id"], timeout=cmd_timeout)

    def graceful_stop(self, timeout: float = 60.0) -> int:
        """Signal the in-process SIGTERM watchdog and wait for state flush."""
        self.stop_flag.write_text("stop", encoding="utf-8")
        try:
            rc = self.proc.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            self.rss.stop()
            raise RuntimeError(
                "product did not exit within graceful timeout; "
                "no force-kill attempted per process-safety red line"
            )
        self.rss.stop()
        if self.log_fh is not None:
            try:
                self.log_fh.close()
            except OSError:
                pass
        return rc

    def log_tail(self, chars: int = 4000) -> str:
        try:
            return app.read_log(self.case_dir)[-chars:]
        except OSError:
            return ""


def start_product(
    case_dir: Path,
    *,
    qb_port: int,
    web_port: int | None = None,
    main_tick: str = "2S",
    sync_interval: str = "2S",
    state_save_interval: str = "30S",
    extra_yaml: str = "",
    graceful_timeout_s: float = 3600.0,
) -> ProductHandle:
    """Derive config, launch the product and return a handle (no wait yet)."""
    case_dir = Path(case_dir)
    web_port = web_port or free_web_port()
    cfg, web_port = write_derived_config(
        case_dir,
        qb_port=qb_port,
        web_port=web_port,
        main_tick=main_tick,
        sync_interval=sync_interval,
        state_save_interval=state_save_interval,
        extra_yaml=extra_yaml,
    )
    write_sentinel_runner(case_dir)
    # A stop flag left over from an earlier run in the same case directory
    # would make the graceful-stop watchdog fire immediately on startup.
    (case_dir / "stop.flag").unlink(missing_ok=True)

    t0 = time.monotonic()
    log_path = app.log_path(case_dir)
    log_path.parent.mkdir(parents=True, exist_ok=True)
    log_fh = open(log_path, "w+b")
    cmd = [
        app.PY,
        str(case_dir / "graceful_stop_runner.py"),
        str(cfg),
        str(graceful_timeout_s),
    ]
    popen = subprocess.Popen(
        cmd,
        cwd=str(REPO_ROOT),
        stdout=log_fh,
        stderr=subprocess.STDOUT,
        env={
            **os.environ,
            "PYTHONIOENCODING": "utf-8",
            "PYTHONUNBUFFERED": "1",
        },
    )
    proc = app.AppProc(popen, case_dir, cfg)
    return ProductHandle(case_dir, cfg, web_port, proc, t0, log_fh=log_fh)
