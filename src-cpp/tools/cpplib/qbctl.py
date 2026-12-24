"""White-listed test qB control and deterministic fake-seed construction.

Only the two registered ports (env 2: 56589/56590) and torrents carrying the
single ``real-fake`` tag are ever mutated.  Process start/stop reuse the
existing ``tests/real/runner.py`` implementation (explorer launch and the
graceful ``app/shutdown`` WebAPI path); no external process kill is possible
from these helpers.
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import sys
import tempfile
import time
import urllib.parse
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Iterable

from .bootstrap import REPO_ROOT, prepare_imports

prepare_imports()

from lib import env_registry, guard, instances, torrent  # noqa: E402
from lib.bencode import encode  # noqa: E402
from lib.qb import Qb  # noqa: E402

REAL_FAKE_TAG = guard.REAL_FAKE_TAG
# Dedicated global category created by golden capture.  Reset deletes only
# this category (never categories that belong to the existing harness).
GOLDEN_CATEGORY = "cpp-golden"
# Dead announce port: connection refused, zero DNS / zero external traffic,
# same convention as tests/real/tools/seed_bulk_boot.py.
DEAD_ANNOUNCE = "http://127.0.0.1:1/announce"


@dataclass
class InstanceInfo:
    env_id: str
    machine: str
    port: int
    exe: str
    online: bool
    pid: int | None
    image: str | None
    version: str | None
    connection: str | None
    total: int
    fake: int


def active_env() -> dict:
    return env_registry.active()


def default_port() -> int:
    """Secondary instance is the empty draft library used by app.py."""
    return instances.SECONDARY


def qb_for(port: int) -> Qb:
    if port not in guard.WHITELIST_PORTS:
        raise RuntimeError(f"port {port} not whitelisted: {guard.WHITELIST_PORTS}")
    return Qb(port)


def listening(port: int) -> int | None:
    return guard.listening_pid(port)


def _runner():
    """Import tests/real/runner.py as a module (its file name has no package)."""
    import importlib.util

    spec = importlib.util.spec_from_file_location(
        "real_runner", str(REPO_ROOT / "tests" / "real" / "runner.py")
    )
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


def up(port: int) -> int:
    """Idempotent start through the real runner (explorer.exe). Returns rc."""
    runner = _runner()
    ns = argparse_namespace(port)
    return runner.cmd_up(ns)


def down(port: int) -> int:
    """Graceful WebAPI shutdown through the real runner. Returns rc."""
    if listening(port) is None:
        return 0
    runner = _runner()
    return runner.cmd_down(argparse_namespace(port))


def argparse_namespace(port: int):
    import argparse

    return argparse.Namespace(port=str(port), dry_run=False)


def status(port: int) -> InstanceInfo:
    env = active_env()
    pid = guard.listening_pid(port)
    image = guard.image_path(pid) if pid is not None else None
    version = connection = None
    total = fake = 0
    online = False
    if pid is not None and image and image.startswith(env["image_prefix"]):
        qb = qb_for(port)
        try:
            version = qb.version()
            connection = guard.check_online(qb)
            total = len(qb.torrents())
            fake = len(guard.fakes(qb))
            online = True
        except Exception as exc:  # noqa: BLE001 - status must report, not crash
            connection = f"error: {exc}"
    return InstanceInfo(
        env_id=next(k for k, v in env_registry.ENVIRONMENTS.items() if v is env),
        machine=env["machine"],
        port=port,
        exe=env["exe"][port],
        online=online,
        pid=pid,
        image=image,
        version=version,
        connection=connection,
        total=total,
        fake=fake,
    )


def wait_torrent_removed(qb: Qb, hashes: Iterable[str], timeout: float = 30.0) -> None:
    wanted = {h.lower() for h in hashes}
    deadline = time.time() + timeout
    while time.time() < deadline:
        present = {t["hash"].lower() for t in qb.torrents()} & wanted
        if not present:
            return
        time.sleep(0.4)
    still = sorted(wanted & {t["hash"].lower() for t in qb.torrents()})
    raise TimeoutError(f"torrents still present after delete wait: {still}")


def managed_purge_prefixes() -> list[Path]:
    """Parent directories under which destructive purge is permitted.

    Only tool-managed scratch locations qualify: the system temp dir and the
    ``<drive>:/qbt-fake`` RAM/scratch roots used by baseline_5000.  Callers
    (tests) may pass an explicit prefix list to reset_fakes.
    """
    prefixes = [Path(tempfile.gettempdir()).resolve(strict=False)]
    if os.name == "nt":
        for letter in "ABCDEFGHIJKLMNOPQRSTUVWXYZ":
            prefixes.append(Path(f"{letter}:/qbt-fake").resolve(strict=False))
    return prefixes


def validate_purge_root(raw: Path,
                        allowed_prefixes: Iterable[Path] | None = None) -> Path:
    """Resolve and strictly validate a purge root before recursive deletion.

    Rejects relative paths, filesystem/drive roots, symlinks (including
    symlinked ancestors), and any path not strictly inside a managed scratch
    prefix.  Returns the resolved path; raises ``ValueError`` otherwise.
    """
    candidate = Path(raw)
    if not candidate.is_absolute():
        raise ValueError(f"purge root must be absolute: {raw}")
    if candidate.is_symlink():
        raise ValueError(f"refusing to purge symlink: {candidate}")
    for parent in candidate.parents:
        if parent == parent.parent:
            break
        if parent.is_symlink():
            raise ValueError(f"refusing to purge through symlinked parent: {parent}")
    resolved = candidate.resolve(strict=False)
    if resolved.parent == resolved:
        raise ValueError(f"refusing to purge filesystem root: {resolved}")
    prefixes = [
        Path(p).resolve(strict=False)
        for p in (allowed_prefixes if allowed_prefixes is not None
                  else managed_purge_prefixes())
    ]
    if not any(resolved != p and resolved.is_relative_to(p) for p in prefixes):
        raise ValueError(
            f"purge root outside managed scratch prefixes: {resolved}"
        )
    return resolved


def reset_fakes(
    port: int,
    *,
    delete_files: bool = True,
    category: str | None = GOLDEN_CATEGORY,
    purge_roots: Iterable[Path] = (),
    allowed_purge_prefixes: Iterable[Path] | None = None,
    yes: bool = False,
    remove_timeout: float = 180.0,
) -> dict:
    """Delete every ``real-fake`` torrent (and its data), then our category.

    Non-fake torrents are never touched.  ``purge_roots`` are managed scratch
    directories owned by this tool; only files under them are removed after
    qB deletion (empty directories left by qB, plus regenerated source data).
    """
    if not yes:
        raise RuntimeError("reset is destructive; pass yes=True (CLI: --yes)")
    # Whitelist + image verification before any API call.
    rep = guard.check_port(port)
    qb = qb_for(port)
    guard.check_online(qb)

    fakes = guard.fakes(qb)
    hashes = [t["hash"] for t in fakes]
    removed = []
    if hashes:
        # One batched delete is fine for a dedicated instance and keeps order.
        qb.delete("|".join(hashes), delete_files=delete_files)
        wait_torrent_removed(qb, hashes, timeout=remove_timeout)
        removed = [{"hash": h, "name": next((t["name"] for t in fakes if t["hash"] == h), "")}
                   for h in hashes]

    category_deleted = False
    if category:
        category_deleted = delete_category(qb, category)

    purged: list[str] = []
    for raw_root in purge_roots:
        root = validate_purge_root(Path(raw_root), allowed_purge_prefixes)
        if not root.exists():
            continue
        if root.is_symlink() or not root.is_dir():
            raise ValueError(f"purge root is not a regular directory: {root}")
        # Re-validate identity and allowlist immediately before deletion.
        if validate_purge_root(root, allowed_purge_prefixes) != root:
            raise ValueError(f"purge root changed during validation: {root}")
        shutil.rmtree(root, ignore_errors=False)
        purged.append(str(root))

    return {
        "port": port,
        "pid": rep["pid"],
        "deleted_torrents": removed,
        "category_deleted": category_deleted,
        "purged_roots": purged,
    }


def _category_names(qb: Qb) -> set[str]:
    raw = qb._call("/torrents/categories")
    try:
        data = json.loads(raw.decode("utf-8", "replace"))
        if isinstance(data, dict):
            return {str(k) for k in data}
    except (ValueError, UnicodeDecodeError):
        pass
    # Fallback: comma-separated / raw text containment is only used when the
    # endpoint shape is unexpected; callers still tolerate a 404 on delete.
    return set()


def create_category(qb: Qb, category: str, save_path: str = "") -> bool:
    """Create a qB category if absent (qB does not auto-create on setCategory).

    Returns True when an API create call was issued.
    """
    if category in _category_names(qb):
        return False
    body = urllib.parse.urlencode({
        "category": category,
        "savePath": save_path,
    }).encode()
    qb._call("/torrents/createCategory", body,
             "application/x-www-form-urlencoded")
    return True


def delete_category(qb: Qb, category: str) -> bool:
    """Delete a qB category if it exists. Returns True when an API call ran.

    qB can auto-remove a category once its last torrent is deleted, so a racing
    or already-gone delete returns 404 ("category does not exist"); treat that
    as idempotent success.
    """
    if category not in _category_names(qb):
        return False
    body = urllib.parse.urlencode({"categories": category}).encode()
    try:
        qb._call("/torrents/deleteCategories", body,
                 "application/x-www-form-urlencoded")
    except Exception as exc:  # noqa: BLE001
        text = str(exc)
        if "404" in text or "不存在" in text or "not found" in text.lower():
            return False
        raise
    return True


def add_fake(
    qb: Qb,
    torrent_bytes: bytes,
    infohash: str,
    save_path: str,
    *,
    tags: str = REAL_FAKE_TAG,
    category: str | None = None,
    paused: bool = True,
) -> None:
    """Idempotent add: remove a stale same-hash entry first (409 handling)."""
    existing = qb.torrent(infohash)
    if existing:
        qb.delete(infohash, delete_files=False)
        wait_torrent_removed(qb, [infohash])
    qb.add_torrent(
        torrent_bytes,
        savepath=save_path,
        paused=paused,
        tags=tags,
        category=category or "",
        infohash_hint=infohash,
    )


def write_single_file(root: Path, name: str, size: int, salt: str) -> Path:
    """Deterministic payload (same (name,size,salt) -> same bytes/hash)."""
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    torrent.write_file(str(path), size, "random", salt)
    return path


def build_single_torrent(data_path: Path, name: str, *, announce: str = DEAD_ANNOUNCE,
                        piece_len: int = torrent.PIECE_LEN) -> tuple[bytes, str]:
    return torrent.build_from_path(str(data_path), name, announce, piece_len)


def build_multi_file_torrent(
    root: Path,
    dir_name: str,
    files: dict[str, bytes],
    *,
    announce: str = DEAD_ANNOUNCE,
    piece_len: int = torrent.PIECE_LEN,
) -> tuple[bytes, str]:
    """Build a multi-file torrent (BitTorrent file list).

    ``files`` maps relative path (POSIX separators) to deterministic bytes.
    Piece hashes are computed over the concatenation of files in sorted path
    order, exactly as libtorrent expects.  The on-disk layout is also written
    so qB can complete the torrent (save_path points at ``root``).
    """
    base = root / dir_name
    base.mkdir(parents=True, exist_ok=True)
    ordered = sorted(files.items())
    pieces = bytearray()
    buf = bytearray()
    for rel, payload in ordered:
        target = base / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(payload)
        buf.extend(payload)
        while len(buf) >= piece_len:
            pieces.extend(hashlib.sha1(bytes(buf[:piece_len])).digest())
            del buf[:piece_len]
    if buf:
        pieces.extend(hashlib.sha1(bytes(buf)).digest())

    info = {
        "name": dir_name,
        "piece length": piece_len,
        "pieces": bytes(pieces),
        "private": 1,
        "files": [
            {"length": len(payload), "path": [*rel.split("/")]}
            for rel, payload in ordered
        ],
    }
    infohash = hashlib.sha1(encode(info)).hexdigest()
    meta = {"info": info, "comment": torrent.COMMENT}
    if announce:
        meta["announce"] = announce
    return encode(meta), infohash


def wait_hash_present(qb: Qb, infohash: str, timeout: float = 60.0,
                      settle_states: set[str] | None = None) -> dict:
    deadline = time.time() + timeout
    last: dict = {}
    while time.time() < deadline:
        last = qb.torrent(infohash) or {}
        state = last.get("state", "")
        if last and (settle_states is None or state in settle_states
                     or state.startswith("stopped") or state.startswith("paused")):
            # Give qB a beat to persist file list/state after add.
            time.sleep(0.4)
            return last
        time.sleep(0.4)
    return last


def wait_until(fn: Callable[[], bool], timeout: float, desc: str,
               interval: float = 0.4, *,
               clock: Callable[[], float] = time.monotonic,
               sleep: Callable[[float], None] = time.sleep):
    """Poll ``fn`` until it returns a truthy value or the timeout expires.

    Transient exceptions (qB 5xx, reset connection, proxy not ready yet) are
    recorded and retried rather than treated as success.  Only the final
    timeout raises ``TimeoutError``; the last exception or falsy value is
    included in the message.
    """
    deadline = clock() + timeout
    last = None
    last_exc: Exception | None = None
    while clock() < deadline:
        try:
            result = fn()
        except Exception as exc:  # noqa: BLE001 - retry transient failures
            last_exc = exc
            last = None
        else:
            last_exc = None
            last = result
            if result:
                return result
        sleep(interval)
    detail = repr(last_exc) if last_exc is not None else repr(last)
    raise TimeoutError(f"timeout waiting for {desc}; last={detail}")
