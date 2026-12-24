#!/usr/bin/env python
"""Record deterministic golden fixtures for the C++ core rewrite.

Against the white-listed secondary qB test instance (default 56590) this:

  1. resets all real-fake torrents + the dedicated category;
  2. adds a tiny fixed seed set (stable names/content/announce/infohash);
  3. runs the REAL Python product (tests/real derived config) behind a
     recording proxy, and drives five write actions through its HTTP command
     API: addTags, setCategory, pause, resume, delete;
  4. records qB sync full/incremental, torrents/files, torrents/trackers,
     torrents/info; the ordered qB write sequence; product /api/state and
     related read APIs; and the persisted state shards (state.json layout);
  5. normalizes volatile fields/paths/rids and writes a content manifest.

The script is repeatable: run twice with a reset between; normalized fixture
bytes and manifest hashes are stable (see tests/golden/README.md).  It never
touches production config/auto-qb-data or non-whitelisted instances.
"""
from __future__ import annotations

import argparse
import hashlib
import importlib.metadata
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.parse
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))

from cpplib import qbctl  # noqa: E402
from cpplib.bootstrap import REPO_ROOT, SRC_CPP_DIR, prepare_imports  # noqa: E402
from cpplib.normalize import (  # noqa: E402
    PathMasker,
    build_rid_map,
    canonical_json,
    json_dumps,
    normalize,
    renumber_rids,
)
from cpplib.product import ProductHandle, start_product  # noqa: E402
from cpplib.proxy import RecordingProxy  # noqa: E402

prepare_imports()
from lib import guard, instances  # noqa: E402

GOLDEN_TAG = "golden-action"
GOLDEN_CATEGORY = qbctl.GOLDEN_CATEGORY
NORMALIZATION_VERSION = "2"

# Deterministic content sizes (bytes).  Small: the point is field coverage,
# not scale; 5000-seed scale is measured separately by baseline_5000.py.
SEED_SPECS = [
    {
        "key": "alpha",
        "kind": "single",
        "name": "cpp-golden-alpha.bin",
        "size": 4096,
        "salt": "cpp-golden-alpha-v1",
    },
    {
        "key": "beta",
        "kind": "multi",
        "name": "cpp-golden-beta",
        "files": {
            "readme.txt": b"cpp golden beta readme\n" * 64,
            "data/payload.bin": None,  # deterministic pseudo-random at runtime
        },
    },
    {
        "key": "gamma",
        "kind": "single",
        "name": "cpp-golden-gamma.bin",
        "size": 8192,
        "salt": "cpp-golden-gamma-v1",
    },
]


def git_head() -> str:
    try:
        out = subprocess.run(
            ["git", "rev-parse", "HEAD"], cwd=str(REPO_ROOT),
            capture_output=True, text=True, timeout=10, check=False,
        )
        return out.stdout.strip() or "unknown"
    except Exception:  # noqa: BLE001
        return "unknown"


def qb_json(qb, path: str) -> Any:
    raw = qb._call(path)
    return json.loads(raw.decode("utf-8"))


def wait_field(qb, h: str, key: str, expected, timeout: float = 20.0) -> dict:
    def probe():
        t = qb.torrent(h)
        if t and (expected is None or t.get(key) in expected):
            return t
        return None

    return qbctl.wait_until(probe, timeout, f"{h[:8]} {key}={expected}")


def write_file(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)


class GoldenWriter:
    def __init__(self, out: Path, masker: PathMasker):
        self.out = Path(out)
        self.masker = masker
        for sub in ("qB", "product", "state/files"):
            (self.out / sub).mkdir(parents=True, exist_ok=True)

    def json(self, rel: str, raw: Any, *, namespace: str = "qb") -> Path:
        # Each fixture is self-contained: renumber its rids by numeric order
        # within that file (request form strings and response ints alike).
        rid_map = build_rid_map([raw])
        norm = normalize(raw, self.masker)
        norm = renumber_rids(norm, rid_map)
        path = self.out / rel
        write_file(path, canonical_json(norm))
        return path

    def raw_bytes(self, rel: str, data: bytes) -> Path:
        path = self.out / rel
        write_file(path, data)
        return path


def build_seeds(qb, data_root: Path) -> list[dict]:
    """Create deterministic torrents on disk and add them (real-fake tag)."""
    data_root.mkdir(parents=True, exist_ok=True)
    seeds: list[dict] = []
    for spec in SEED_SPECS:
        if spec["kind"] == "single":
            data_path = qbctl.write_single_file(
                data_root, spec["name"], spec["size"], spec["salt"]
            )
            raw, ih = qbctl.build_single_torrent(data_path, spec["name"])
            save_path = str(data_root)
        else:
            files: dict[str, bytes] = {}
            for rel, payload in spec["files"].items():
                if payload is None:
                    # Deterministic pseudo-random payload via the shared helper.
                    from lib import torrent

                    payload = torrent.payload(
                        8192 if rel.endswith(".bin") else 2048,
                        seed=spec["name"].encode(),
                    )
                files[rel] = payload
            raw, ih = qbctl.build_multi_file_torrent(
                data_root, spec["name"], files
            )
            save_path = str(data_root)
        qbctl.add_fake(
            qb, raw, ih, save_path,
            tags=guard.REAL_FAKE_TAG, category="", paused=False,
        )
        # qB 5.2 may add a no-announce (or dead-announce) torrent as stopped.
        cur = qb.torrent(ih)
        if cur and str(cur.get("state", "")).startswith("stopped"):
            qb.resume(ih)
        qbctl.wait_hash_present(qb, ih)
        seeds.append({
            "key": spec["key"], "name": spec["name"], "hash": ih,
            "save_path": save_path, "size": spec.get("size"),
            "announce": qbctl.DEAD_ANNOUNCE,
        })
    return seeds


def _format_sync_entry(e: dict) -> dict:
    # The proxy-local monotonically increasing ``seq`` is a capture artifact:
    # it depends on the number of polling requests between actions and is not
    # part of the qB protocol.  Array order plus qB ``rid`` carries ordering.
    return {
        "request": {
            "method": e["method"], "path": e["path"], "query": e["query"],
            "form": e.get("form"),
        },
        "response": json.loads(e["response_text"]),
    }


def wait_qb_settled(qb, timeout: float = 30.0) -> None:
    """Wait for qB recheck/queue transient states and progress to settle.

    The deterministic seeds have their data on disk, so after the initial
    check they reach a terminal stalled/seeding state.  Without this wait the
    first full sync and product snapshot can vary between ``checkingDL`` /
    ``seeding`` and the piece counters.  Countdown/announce timestamps are
    masked separately in normalization.
    """
    transient_prefixes = ("checking", "allocating", "moving", "verifying")
    deadline = time.monotonic() + timeout
    last_sig: tuple | None = None
    stable_rounds = 0
    while time.monotonic() < deadline:
        torrents = qb.torrents() or []
        sig = tuple(sorted(
            (str(t.get("hash", "")), str(t.get("state", "")),
             t.get("progress"), t.get("pieces_have"), t.get("priority"))
            for t in torrents
        ))
        busy = any(
            str(t.get("state", "")).lower().startswith(transient_prefixes)
            for t in torrents
        )
        if not busy and sig == last_sig:
            stable_rounds += 1
            if stable_rounds >= 2:
                return
        else:
            stable_rounds = 0
        last_sig = sig
        time.sleep(0.5)
    # Timeout is non-fatal: masked runtime counters keep the fixture stable
    # even if a long-lived transient state remains.


def wait_product_traffic_settled(handle, masker: PathMasker,
                                 timeout: float = 20.0) -> dict | None:
    """Wait for the lazy traffic monitor block to finish initializing.

    The first /api/status after boot can contain a half-built ``traffic``
    object (missing period/source keys); compare the *normalized* block across
    two polls so structural initialization race is removed.
    """
    deadline = time.monotonic() + timeout
    last: str | None = None
    stable = 0
    payload: dict | None = None
    while time.monotonic() < deadline:
        try:
            _, payload, _ = handle.api("/api/status", timeout=10)
            body = payload if isinstance(payload, dict) else {}
            # /api/status carries the traffic block at the root; older product
            # shapes nested it under status.traffic.  Normalize it inside a
            # synthetic "traffic" path so the same counter rules apply.
            traffic = body.get("traffic")
            if traffic is None:
                traffic = (body.get("status") or {}).get("traffic")
            sig = canonical_json(
                normalize({"traffic": traffic}, masker)
            ).decode("utf-8", "replace")
        except Exception:  # noqa: BLE001
            sig = ""
        if sig == last:
            stable += 1
            if stable >= 2:
                return payload
        else:
            stable = 0
        last = sig
        time.sleep(0.5)
    return payload


def find_incremental(proxy: RecordingProxy, since_seq: int, pred,
                     timeout: float = 4.0) -> dict | None:
    """Pick the changed sync response following an action.

    qB omits ``full_update`` on ordinary incremental responses (it is only
    ``true`` for full snapshots), so a response is incremental when it is not
    explicitly full and carries changed torrents/removed hashes.  The action
    predicate scores highest; otherwise the largest change set is returned.
    """
    deadline = time.monotonic() + timeout
    best: tuple[int, dict] | None = None
    while time.monotonic() < deadline:
        for e in proxy.entries():
            if e["seq"] < since_seq or \
                    e["path"].split("?", 1)[0] != "/api/v2/sync/maindata":
                continue
            try:
                data = json.loads(e["response_text"])
            except (ValueError, TypeError):
                continue
            if data.get("full_update") is True:
                continue
            changed = data.get("torrents") or {}
            removed = data.get("torrents_removed") or []
            if not changed and not removed:
                continue
            score = len(changed) + len(removed)
            matched = bool(pred and pred(data))
            if matched:
                score += 10_000
            if best is None or score > best[0]:
                best = (score, e)
            if matched:
                out = _format_sync_entry(e)
                out["selection"] = "action-predicate"
                return out
        if best is not None:
            break
        time.sleep(0.25)
    if best is None:
        return None
    _, e = best
    out = _format_sync_entry(e)
    out["selection"] = "largest-change-set"
    out["note"] = "action predicate did not match; selected largest delta"
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="golden_capture")
    ap.add_argument("--port", type=int, default=None,
                   help="whitelisted qB port (default secondary 56590)")
    ap.add_argument("--out", type=Path, default=SRC_CPP_DIR / "tests" / "golden")
    ap.add_argument("--work", type=Path, default=None,
                    help="scratch root for qB data + product data (default temp)")
    ap.add_argument("--web-port", type=int, default=39210)
    ap.add_argument("--proxy-port", type=int, default=39211)
    ap.add_argument("--no-reset", action="store_true",
                    help="do not reset real-fake torrents/category before capture")
    ap.add_argument("--keep-work", action="store_true")
    ap.add_argument("--keep-qb", action="store_true",
                    help="leave the captured fake torrents in qB after success")
    ap.add_argument("--no-end-reset", action="store_true",
                    help="alias of --keep-qb")
    args = ap.parse_args(argv)

    port = args.port or instances.SECONDARY
    work = args.work or Path(tempfile.gettempdir()) / "cpp-golden"
    qb_data = work / "qb-data"
    case_dir = work / "case"
    out: Path = args.out
    out.mkdir(parents=True, exist_ok=True)

    # Clean generated subdirs but preserve the hand-written README.
    for sub in ("qB", "product", "state"):
        shutil.rmtree(out / sub, ignore_errors=True)
    for fname in ("coverage.json", "manifest.json", "meta.json"):
        (out / fname).unlink(missing_ok=True)

    masker = PathMasker({
        str(work): "<WORK>",
        str(qb_data): "<QB_DATA>",
        str(case_dir / "data"): "<DATA_DIR>",
        str(REPO_ROOT): "<REPO>",
    })
    # Ephemeral local ports (exact decimal word boundary) are normalized too.
    for p, ph in ((args.web_port, "<WEB_PORT>"), (args.proxy_port, "<QB_PROXY_PORT>")):
        masker.patterns.append((
            re.compile(rf"(?<!\d){p}(?!\d)"), ph,
        ))

    qb = qbctl.qb_for(port)
    handle: ProductHandle | None = None
    proxy: RecordingProxy | None = None
    success = False
    try:
        # ---- environment / reset ----
        if qbctl.listening(port) is None:
            print(f"[..] starting qB {port}")
            rc = qbctl.up(port)
            if rc != 0:
                return rc
        info = qbctl.status(port)
        if not info.online:
            raise RuntimeError(f"qB {port} not online: {info.connection}")
        if info.exe:
            install_root = str(Path(info.exe).parent)
            escaped = re.escape(install_root).replace(r"\\", r"[\\/]")
            masker.patterns.append(
                (re.compile(escaped, re.IGNORECASE), "<QB_INSTALL_DIR>")
            )
        if not args.no_reset:
            reset = qbctl.reset_fakes(
                port, delete_files=True, category=GOLDEN_CATEGORY, yes=True
            )
            print(f"[reset] removed {len(reset['deleted_torrents'])} fakes")

        # qB deleteFiles removes managed data; also drop empty leftovers and
        # any prior product data/state so each run starts from a clean case.
        shutil.rmtree(qb_data, ignore_errors=True)
        shutil.rmtree(case_dir, ignore_errors=True)
        qb_data.mkdir(parents=True, exist_ok=True)
        case_dir.mkdir(parents=True, exist_ok=True)

        # ---- deterministic seeds ----
        seeds = build_seeds(qb, qb_data)
        by_key = {s["key"]: s for s in seeds}
        print(f"[seeds] {len(seeds)} deterministic torrents:")
        for s in seeds:
            print(f"  {s['key']:6} {s['hash']} {s['name']}")

        # qB rejects setCategory for a category that does not exist; create the
        # dedicated one up front (reset removes it on every run).
        qbctl.create_category(qb, GOLDEN_CATEGORY)

        # ---- recording proxy + real Python product ----
        proxy = RecordingProxy(port, args.proxy_port).start()
        handle = start_product(
            case_dir,
            qb_port=args.proxy_port,
            web_port=args.web_port,
            main_tick="2S",
            sync_interval="2S",
            state_save_interval="30S",
        )
        print(f"[product] web on {handle.base_url} (pid={handle.proc.real_pid()})")
        web_ready = handle.wait_web(timeout=40)
        if not web_ready:
            print("[warn] product Web UI ready line not observed; "
                  "/api/state polling remains authoritative")
        handle.wait_state(timeout=60)
        handle.wait_torrents(3, timeout=90)

        # Deterministic initial snapshot: qB must finish rechecking and the
        # product's lazy traffic block must finish initializing; then allow
        # one 2s sync tick so /api/state reflects the settled qB states.
        wait_qb_settled(qb)
        wait_product_traffic_settled(handle, masker)
        time.sleep(2.2)

        writer = GoldenWriter(out, masker)
        _, initial_state, _ = handle.api("/api/state?rid=-1", timeout=20)
        writer.json("product/state_01_initial.json", initial_state,
                    namespace="product")
        full_sync = qb_json(qb, "/sync/maindata?rid=0")
        writer.json("qB/sync_full.json", full_sync)
        writer.json("qB/torrents_info.json", qb.torrents())

        receipts: list[dict[str, Any]] = []

        def do_action(label: str, path: str, body: dict, *,
                      qb_pred=None, incr_pred=None, state_file: str | None = None,
                      wait_qb: bool = True):
            before = len(proxy.entries())
            status, enqueue, _ = handle.api(path, method="POST", body=body)
            if status != 200 or not enqueue.get("cmd_id"):
                raise RuntimeError(f"{label}: enqueue failed {status} {enqueue}")
            receipt = handle.wait_command(enqueue["cmd_id"])
            receipts.append({
                "action": label, "http_path": path, "request": body,
                "enqueue": enqueue, "receipt": receipt,
            })
            if receipt.get("status") != "ok":
                raise RuntimeError(
                    f"{label}: terminal receipt status={receipt.get('status')!r} "
                    f"error={receipt.get('error')!r}"
                )
            # Wait for the qB-side effect.
            if wait_qb and qb_pred is not None:
                try:
                    qbctl.wait_until(qb_pred, 20, f"{label} qB effect")
                except Exception as exc:  # noqa: BLE001
                    receipts[-1]["qb_wait_error"] = str(exc)
                    raise RuntimeError(
                        f"{label}: qB effect not confirmed: {exc}"
                    ) from exc
            time.sleep(2.2)  # one product sync tick + store publish
            if state_file:
                _, state_payload, _ = handle.api(
                    "/api/state?rid=-1", timeout=15)
                writer.json(state_file, state_payload, namespace="product")
            incr = None
            if incr_pred is not None:
                incr = find_incremental(proxy, before, incr_pred)
                if incr is None:
                    # Fallback: latest sync exchange (may be a full update).
                    syncs = proxy.sync_responses()
                    if syncs:
                        e = syncs[-1]
                        incr = {"request": {
                            "method": e["method"], "path": e["path"],
                            "query": e["query"], "form": e.get("form"),
                        },
                            "response": json.loads(e["response_text"]),
                            "note": "no matching incremental delta; captured latest sync"}
            return receipt, incr

        h_a, h_b, h_g = (by_key[k]["hash"] for k in ("alpha", "beta", "gamma"))

        # 1) addTags
        _, inc = do_action(
            "add_tags", "/api/torrents/bulk",
            {"hashes": [h_a], "action": "add_tags", "tags": [GOLDEN_TAG]},
            qb_pred=lambda: GOLDEN_TAG in {
                x.strip() for x in (qb.torrent(h_a) or {}).get("tags", "").split(",")
            },
            incr_pred=lambda d: (
                h_a in (d.get("torrents") or {})
                and GOLDEN_TAG in json.dumps(d["torrents"][h_a])
            ),
            state_file="product/state_02_tagged.json",
        )
        if inc:
            writer.json("qB/sync_incremental_add_tags.json", inc, namespace="qb")

        # 2) setCategory
        _, inc = do_action(
            "set_category", "/api/torrents/bulk",
            {"hashes": [h_b], "action": "set_category",
             "category": GOLDEN_CATEGORY},
            qb_pred=lambda: (qb.torrent(h_b) or {}).get("category") == GOLDEN_CATEGORY,
            incr_pred=lambda d: (
                h_b in (d.get("torrents") or {})
                and GOLDEN_CATEGORY in json.dumps(d["torrents"][h_b])
            ),
            state_file="product/state_03_categorized.json",
        )
        if inc:
            writer.json("qB/sync_incremental_set_category.json", inc, namespace="qb")

        # 3) pause (alpha is active/stalled after resume)
        _, inc = do_action(
            "pause", f"/api/torrents/{h_a}/pause", {},
            qb_pred=lambda: str((qb.torrent(h_a) or {}).get("state", "")).startswith(
                ("paused", "stopped")),
            incr_pred=lambda d: h_a in (d.get("torrents") or {}) and (
                "paused" in json.dumps(d["torrents"][h_a])
                or "stopped" in json.dumps(d["torrents"][h_a])),
            state_file="product/state_04_paused.json",
        )
        if inc:
            writer.json("qB/sync_incremental_pause.json", inc, namespace="qb")

        # 4) resume
        _, inc = do_action(
            "resume", f"/api/torrents/{h_a}/resume", {},
            qb_pred=lambda: not str((qb.torrent(h_a) or {}).get("state", "")).startswith(
                ("paused", "stopped")),
            incr_pred=lambda d: h_a in (d.get("torrents") or {}) and (
                "stalled" in json.dumps(d["torrents"][h_a])
                or "downloading" in json.dumps(d["torrents"][h_a])
                or "uploading" in json.dumps(d["torrents"][h_a])),
            state_file="product/state_05_resumed.json",
        )
        if inc:
            writer.json("qB/sync_incremental_resume.json", inc, namespace="qb")

        # files + trackers for alpha (single) and beta (multi-file)
        for key, h in (("alpha", h_a), ("beta", h_b)):
            writer.json(f"qB/files_{key}.json",
                        qb_json(qb, f"/torrents/files?hash={h}"))
            writer.json(f"qB/trackers_{key}.json",
                        qb_json(qb, f"/torrents/trackers?hash={h}"))

        # 5) delete gamma with files
        _, inc = do_action(
            "delete", f"/api/torrents/{h_g}/delete", {"delete_files": True},
            qb_pred=lambda: qb.torrent(h_g) is None,
            incr_pred=lambda d: h_g in (d.get("torrents_removed") or []),
            state_file="product/state_06_deleted.json",
        )
        if inc:
            writer.json("qB/sync_incremental_delete.json", inc, namespace="qb")

        writer.json("product/command_receipts.json", receipts, namespace="product")
        failed_actions = [
            r["action"] for r in receipts
            if (r.get("receipt") or {}).get("status") != "ok"
            or r.get("qb_wait_error")
        ]
        if failed_actions:
            raise RuntimeError(f"write actions failed: {failed_actions}")

        # Related read-only product APIs.
        for name, path in (
            ("api_status", "/api/status"),
            ("api_groups", "/api/groups"),
            ("api_state_default", "/api/state"),
        ):
            try:
                status, payload, _ = handle.api(path, timeout=15)
                writer.json(f"product/{name}.json",
                            {"http_status": status, "body": payload},
                            namespace="product")
            except Exception as exc:  # noqa: BLE001
                writer.json(f"product/{name}.json",
                            {"error": repr(exc)}, namespace="product")

        # Curated qB-side mutation sequence.  The raw proxy log also contains
        # polled sync/files/trackers requests whose count and global seq vary
        # with scheduling; those are represented by the selected sync fixtures
        # and dedicated files/trackers captures.  The five command mutations are
        # a deterministic ordered list (array position is the sequence).
        target_suffixes = (
            "/torrents/addTags", "/torrents/setCategory", "/torrents/stop",
            "/torrents/pause", "/torrents/start", "/torrents/resume",
            "/torrents/delete",
        )

        def is_target(path: str) -> bool:
            p = path.split("?", 1)[0]
            return any(p.endswith(suf) for suf in target_suffixes)

        target_writes: list[dict[str, Any]] = []
        for e in proxy.entries():
            if e["method"] not in ("POST", "PUT", "DELETE"):
                continue
            if not is_target(e["path"]):
                continue
            item = {
                "method": e["method"],
                "path": e["path"],
                "query": e.get("query", ""),
                "form": e.get("form"),
            }
            try:
                item["response_json"] = json.loads(e["response_text"])
            except (ValueError, TypeError):
                item["response_text"] = e["response_text"]
            target_writes.append(item)
        writer.json("qB/write_sequence.json", target_writes, namespace="qb")

        # ---- graceful product stop -> persisted state ----
        rc = handle.graceful_stop(timeout=60)
        print(f"[product] exited rc={rc}")
        time.sleep(1.0)

        state_root = case_dir / "data"
        # Keep the logical current state: legacy single-file state.json (if
        # any), the shard manifest and only the shard files its manifest
        # references.  Historical *.v1.json / *.bak migration artifacts are
        # volatile and redundant; they are documented in the README.
        referenced_shard_names: set[str] = set()
        manifest_path = state_root / "state.json.d" / "manifest.json"
        if manifest_path.is_file():
            try:
                manifest_raw = json.loads(manifest_path.read_text(encoding="utf-8"))
                referenced_shard_names.add("manifest.json")
                for shard in (manifest_raw.get("shards") or {}).values():
                    if isinstance(shard, dict) and shard.get("file"):
                        referenced_shard_names.add(str(shard["file"]))
            except (ValueError, OSError):
                pass

        state_files: list[str] = []
        for path in sorted(state_root.rglob("*")) if state_root.exists() else []:
            if not path.is_file():
                continue
            rel = path.relative_to(state_root)
            rel_posix = rel.as_posix()
            name = rel.name
            in_shard_dir = rel_posix.startswith("state.json.d/")
            keep = (
                name == "state.json"
                or name.startswith("state.lock")
                or (in_shard_dir and name in referenced_shard_names)
            )
            if not keep:
                continue
            dest = out / "state" / "files" / rel
            dest.parent.mkdir(parents=True, exist_ok=True)
            raw = path.read_bytes()
            try:
                obj = json.loads(raw.decode("utf-8"))
                rid_map = build_rid_map([obj])
                norm = renumber_rids(normalize(obj, masker), rid_map)
                write_file(dest, canonical_json(norm))
            except (ValueError, UnicodeDecodeError):
                write_file(dest, raw)
            state_files.append(f"state/files/{rel_posix}")

        # Logical merged view (sharded store -> one dict), same reader the
        # real-machine state tests use.
        try:
            from lib.state import read_state

            merged = read_state(case_dir, strict=False)
            if merged is not None:
                rid_map = build_rid_map([merged])
                merged = renumber_rids(normalize(merged, masker), rid_map)
                writer.json("state/merged_state.json", merged, namespace="product")
        except Exception as exc:  # noqa: BLE001
            writer.json("state/merged_state_error.json",
                        {"error": repr(exc)}, namespace="product")

        # ---- metadata + coverage ----
        version = qb.version()
        try:
            webapi = qb_json(qb, "/app/webapiVersion")
        except Exception:  # noqa: BLE001
            webapi = None
        try:
            from auto_qb import __version__ as py_version
        except Exception:  # noqa: BLE001
            py_version = None

        meta = {
            "normalization_version": NORMALIZATION_VERSION,
            "generated_by": "src-cpp/tools/golden_capture.py",
            "git_head": git_head(),
            "python": platform.python_version(),
            "platform": platform.platform(),
            "qb": {
                "port": port, "version": version, "webapi_version": webapi,
                "connection": info.connection,
                "exe": info.exe,
            },
            "product": {"version": py_version, "web_ready": bool(web_ready)},
            "category": GOLDEN_CATEGORY,
            "tag": guard.REAL_FAKE_TAG,
            "action_tag": GOLDEN_TAG,
            "announce": qbctl.DEAD_ANNOUNCE,
            "seeds": seeds,
            "state_files": state_files,
            # Ephemeral local ports are normalized to placeholders (the qB
            # whitelist port above is fixed and recorded separately).
            "web_port": "<WEB_PORT>",
            "proxy_port": "<QB_PROXY_PORT>",
        }
        writer.json("meta.json", meta, namespace="qb")

        coverage = build_coverage(seeds, target_writes, state_files)
        writer.json("coverage.json", coverage, namespace="qb")

        success = True
        write_manifest(out)
        print(f"[done] fixtures written to {out}")
        return 0
    finally:
        if handle is not None and handle.proc.alive():
            try:
                handle.graceful_stop(timeout=20)
            except Exception:  # noqa: BLE001
                pass
        if proxy is not None:
            proxy.stop()
        # End-of-run qB cleanup (after state capture).
        if success and not (args.keep_qb or args.no_end_reset):
            try:
                qbctl.reset_fakes(
                    port, delete_files=True, category=GOLDEN_CATEGORY, yes=True
                )
                print("[cleanup] qB fake torrents + category removed")
            except Exception as exc:  # noqa: BLE001
                print(f"[warn] end reset failed: {exc}")
        if success and not args.keep_work:
            shutil.rmtree(work, ignore_errors=True)
        elif not success:
            print(f"[debug] scratch work kept at {work}")


def build_coverage(seeds: list[dict], writes: list[dict],
                   state_files: list[str]) -> list[dict]:
    """Machine-readable mapping from acceptance items to fixture files."""
    h = {s["key"]: s["hash"] for s in seeds}
    write_paths = sorted({
        w["path"].split("?", 1)[0].removeprefix("/api/v2") for w in writes
    })
    rows = [
        {"item": "full sync /sync/maindata",
         "files": ["qB/sync_full.json"], "method": "GET",
         "qb_path": "/sync/maindata?rid=0"},
        {"item": "incremental sync with rid (addTags)",
         "files": ["qB/sync_incremental_add_tags.json"]},
        {"item": "incremental sync (setCategory)",
         "files": ["qB/sync_incremental_set_category.json"]},
        {"item": "incremental sync (pause)",
         "files": ["qB/sync_incremental_pause.json"]},
        {"item": "incremental sync (resume)",
         "files": ["qB/sync_incremental_resume.json"]},
        {"item": "incremental sync (delete + torrents_removed)",
         "files": ["qB/sync_incremental_delete.json"]},
        {"item": "torrents/files (single + multi-file)",
         "files": ["qB/files_alpha.json", "qB/files_beta.json"],
         "qb_path": "/torrents/files"},
        {"item": "torrents/trackers",
         "files": ["qB/trackers_alpha.json", "qB/trackers_beta.json"],
         "qb_path": "/torrents/trackers"},
        {"item": "torrents/info", "files": ["qB/torrents_info.json"],
         "qb_path": "/torrents/info"},
        {"item": "write sequence addTags",
         "files": ["qB/write_sequence.json"],
         "qb_path": "/torrents/addTags", "present": "/torrents/addTags" in write_paths},
        {"item": "write sequence setCategory",
         "files": ["qB/write_sequence.json"],
         "qb_path": "/torrents/setCategory",
         "present": "/torrents/setCategory" in write_paths},
        {"item": "write sequence pause (qB 5.2 /torrents/stop)",
         "files": ["qB/write_sequence.json"],
         "qb_path": "/torrents/stop",
         "present": any(p in ("/torrents/stop", "/torrents/pause") for p in write_paths)},
        {"item": "write sequence resume (qB 5.2 /torrents/start)",
         "files": ["qB/write_sequence.json"],
         "qb_path": "/torrents/start",
         "present": any(p in ("/torrents/start", "/torrents/resume") for p in write_paths)},
        {"item": "write sequence delete",
         "files": ["qB/write_sequence.json"],
         "qb_path": "/torrents/delete",
         "present": "/torrents/delete" in write_paths},
        {"item": "product /api/state full generations",
         "files": [f"product/state_{i:02d}_*.json" for i in range(1, 7)]},
        {"item": "product read-only APIs",
         "files": ["product/api_status.json", "product/api_groups.json",
                   "product/api_state_default.json"]},
        {"item": "product command receipts (queue + terminal)",
         "files": ["product/command_receipts.json"]},
        {"item": "persisted state (shards/manifest)",
         "files": state_files + ["state/merged_state.json"],
         "note": "state.json sharded layout after kernel refactor; legacy "
                 "state.json is captured if present"},
    ]
    return rows


def write_manifest(out: Path) -> None:
    files = []
    for path in sorted(out.rglob("*")):
        if not path.is_file() or path.name == "manifest.json" or path.name == "README.md":
            continue
        rel = path.relative_to(out).as_posix()
        files.append({
            "path": rel,
            "size_bytes": path.stat().st_size,
            "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
        })
    manifest = {
        "normalization_version": NORMALIZATION_VERSION,
        "file_count": len(files),
        "files": files,
    }
    (out / "manifest.json").write_text(
        json_dumps(manifest) + "\n", encoding="utf-8"
    )


if __name__ == "__main__":
    raise SystemExit(main())
