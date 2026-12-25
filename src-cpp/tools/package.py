#!/usr/bin/env python
"""Produce a self-contained deployment archive from a cpp.doctor env.json.

Usage:
  .venv/Scripts/python.exe src-cpp/tools/package.py --env src-cpp/build/windows-msvc/env.json
  .venv/Scripts/python.exe src-cpp/tools/package.py --env <env.json> --out dist/auto-qb.zip
  .venv/Scripts/python.exe src-cpp/tools/package.py --help

The archive contains:
  bin/auto-qb[.exe]        the native executable
  bin/*.dll / lib/*.so*    runtime libraries collected from installed_bin
  static/                  src/auto_qb/webui/static (set AQB_WEB_STATIC_DIR to it)
  THIRD-PARTY-NOTICES.md   copied from the offline snapshot, or explicit placeholder
  VERSION, README.txt

Never writes config.yml or auto-qb-data/. Runtime acceptance is still blocked;
this tool only packages and verifies the artifact itself.
"""
from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
import re
import subprocess
import sys
import tarfile
import tempfile
import zipfile
from datetime import datetime, timezone
from pathlib import Path

VERSION = "0.2.0"
EXPECTED_VERSION = f"auto-qb {VERSION}"
SRC_CPP_DIR = Path(__file__).resolve().parents[1]
REPO_ROOT = SRC_CPP_DIR.parent
STATIC_DIR = REPO_ROOT / "src" / "auto_qb" / "webui" / "static"
NOTICES_SOURCE = SRC_CPP_DIR / "vendor" / "vcpkg-offline" / "THIRD-PARTY-NOTICES.md"

REQUIRED_ENV_KEYS = ("os", "preset", "installed_bin", "build_dir", "exe", "snapshot_sha256")

# msys2 / MinGW toolchain DLLs are build-time tools, never runtime dependencies
# of the MSVC-built or vcpkg-built auto-qb binary.
BUILD_TIME_DLL_PREFIXES = (
    "msys-", "msys2-", "cyg", "libgcc", "libstdc++", "libwinpthread", "libgomp",
    "libatomic", "libquadmath", "libiconv", "libintl", "libisl", "libmpc",
    "libmpfr", "libzstd",
)
FORBIDDEN_MEMBER_PARTS = ("config.yml", "auto-qb-data/")


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def _run_version(exe: Path, *, os_name: str, installed_bin: Path,
                 static_dir: Path, cwd: Path) -> str:
    env = os.environ.copy()
    if os_name == "windows":
        env["PATH"] = str(installed_bin) + os.pathsep + env.get("PATH", "")
    else:
        env["LD_LIBRARY_PATH"] = str(installed_bin) + os.pathsep + env.get("LD_LIBRARY_PATH", "")
    env["AQB_WEB_STATIC_DIR"] = str(static_dir)
    try:
        proc = subprocess.run(
            [str(exe), "--version"],
            cwd=str(cwd),
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=30,
            check=False,
        )
    except OSError as exc:
        raise RuntimeError(f"failed to execute {exe} --version: {exc}") from exc
    output = "\n".join((proc.stdout or "", proc.stderr or "")).strip()
    if proc.returncode != 0 or EXPECTED_VERSION not in output.splitlines():
        raise RuntimeError(
            f"version check failed for {exe}: rc={proc.returncode}, "
            f"expected line {EXPECTED_VERSION!r}, got {output[-2000:]!r}"
        )
    return EXPECTED_VERSION


def load_env(path: str | None) -> dict:
    if path:
        env_path = Path(path).resolve()
    else:
        build_root = SRC_CPP_DIR / "build"
        candidates = sorted(build_root.glob("*/env.json")) if build_root.is_dir() else []
        candidates = [p for p in candidates if p.is_file()]
        if len(candidates) == 1:
            env_path = candidates[0]
        elif not candidates:
            raise RuntimeError(
                f"no env.json under {build_root}; run cpp.doctor or pass --env <path>"
            )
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
    os_name = str(data["os"]).lower()
    if os_name not in ("windows", "linux"):
        raise ValueError(f"unsupported os in env.json: {data['os']!r}")
    if data.get("dependency_source") == "offline" and not data.get("snapshot_sha256"):
        raise ValueError(f"offline env.json missing snapshot_sha256: {env_path}")
    for key in ("installed_bin", "build_dir", "exe"):
        if not Path(data[key]).is_absolute():
            raise ValueError(f"env.json {key} must be an absolute path: {data[key]!r}")
    data["os"] = os_name
    data["config_file"] = str(env_path)
    return data


def collect_runtime_libs(installed_bin: Path, os_name: str) -> list[Path]:
    if not installed_bin.is_dir():
        raise FileNotFoundError(f"installed_bin directory missing: {installed_bin}")
    files = sorted((p for p in installed_bin.iterdir() if p.is_file()), key=lambda p: p.name.lower())
    libs: list[Path] = []
    if os_name == "windows":
        dll_names = {p.name.lower() for p in files if p.suffix.lower() == ".dll"}
        for p in files:
            if p.suffix.lower() != ".dll":
                continue
            low = p.name.lower()
            if low.startswith(BUILD_TIME_DLL_PREFIXES):
                continue
            if "debug" in low or low.endswith(".debug.dll"):
                continue
            stem = p.stem.lower()
            if stem.endswith("d") and (stem[:-1] + ".dll") in dll_names:
                # vcpkg debug flavour (e.g. fmtd.dll next to fmt.dll).
                continue
            libs.append(p)
    else:
        for p in files:
            low = p.name.lower()
            if not low.endswith(".so") and ".so." not in low:
                continue
            if low.endswith((".debug", ".dwo", ".a", ".la")) or "debug" in low:
                continue
            libs.append(p)
    return libs


def _notices_text(runtime_libs: list[Path], notices_source: Path) -> tuple[str, str]:
    if notices_source.is_file():
        return notices_source.read_text(encoding="utf-8", errors="replace"), "copied"
    names = ", ".join(p.name for p in runtime_libs) or "(none)"
    placeholder = (
        "# THIRD-PARTY NOTICES (PLACEHOLDER)\n\n"
        "The controlled offline snapshot did not provide "
        "`src-cpp/vendor/vcpkg-offline/THIRD-PARTY-NOTICES.md` at packaging time.\n"
        "This archive is for internal build/acceptance use ONLY and MUST NOT be\n"
        "published as a release until the third-party license inventory is reviewed\n"
        "and replaces this placeholder.\n\n"
        "Runtime libraries bundled in this archive (licenses pending review):\n"
        f"{names}\n"
    )
    return placeholder, "placeholder"


def _readme_text(env: dict, runtime_libs: list[Path], notices_kind: str) -> str:
    bin_hint = "bin" if env["os"] == "windows" else "lib"
    lib_sample = ", ".join(p.name for p in runtime_libs[:8]) or "(none)"
    path_line = (
        "Runtime DLLs are already placed in `bin` next to auto-qb; adding `bin` to PATH is optional."
        if env["os"] == "windows" else
        "Add the extracted `lib` directory to LD_LIBRARY_PATH if the binary does not embed RUNPATH."
    )
    return (
        f"auto-qb {VERSION} - self-contained deployment package\n"
        "===================================================\n\n"
        f"os           : {env['os']}\n"
        f"preset       : {env['preset']}\n"
        f"exe          : bin/{Path(env['exe']).name}\n"
        f"runtime libs : {bin_hint}/ ({len(runtime_libs)} files: {lib_sample})\n"
        f"notices      : THIRD-PARTY-NOTICES.md ({notices_kind})\n"
        f"snapshot     : {env['snapshot_sha256']}\n"
        f"built        : {datetime.now(timezone.utc).isoformat(timespec='seconds')}\n\n"
        "Quick start\n"
        "-----------\n"
        "1. Extract this archive to a clean directory.\n"
        f"2. {path_line}\n"
        "3. Set AQB_WEB_STATIC_DIR=<extract>/static so the WebUI serves the bundled assets\n"
        "   (the build-time path baked into the exe points to the build machine).\n"
        f"4. Run `auto-qb --version`; expected output: `{EXPECTED_VERSION}`.\n"
        "5. Start with `auto-qb <path/to/config.yml>`; config.yml and auto-qb-data/\n"
        "   are deliberately NOT bundled with this package.\n\n"
        "Status\n"
        "------\n"
        "Native C++ acceptance remains BLOCKED: 5000-seed RSS, /api/state p95,\n"
        "steady CPU and rule throughput do not meet the thresholds recorded in\n"
        "src-cpp/ACCEPTANCE.md. This package is not a release artifact.\n"
    )


def _check_member_path(rel: str) -> None:
    norm = rel.replace("\\", "/")
    if norm.startswith("/") or ".." in norm.split("/"):
        raise ValueError(f"unsafe archive member path: {rel}")
    for part in FORBIDDEN_MEMBER_PARTS:
        if part in norm:
            raise ValueError(f"refusing to bundle forbidden path: {rel}")


def build_entries(env: dict, runtime_libs: list[Path]) -> dict[str, tuple[Path | bytes, bool]]:
    """Return {archive_rel_path: (source_path | bytes, is_executable)}."""
    if not STATIC_DIR.is_dir():
        raise FileNotFoundError(f"static frontend directory missing: {STATIC_DIR}")
    exe = Path(env["exe"])
    if not exe.is_file():
        raise FileNotFoundError(f"exe from env.json is not a file: {exe}")
    lib_dir = "bin" if env["os"] == "windows" else "lib"
    entries: dict[str, tuple[Path | bytes, bool]] = {}
    entries[f"bin/{exe.name}"] = (exe, env["os"] != "windows")
    for lib in runtime_libs:
        entries[f"{lib_dir}/{lib.name}"] = (lib, False)
    for p in sorted(STATIC_DIR.rglob("*")):
        if not p.is_file() or "__pycache__" in p.parts or p.suffix == ".pyc":
            continue
        entries[f"static/{p.relative_to(STATIC_DIR).as_posix()}"] = (p, False)
    notices, notices_kind = _notices_text(runtime_libs, NOTICES_SOURCE)
    entries["THIRD-PARTY-NOTICES.md"] = (notices.encode("utf-8"), False)
    entries["VERSION"] = (f"{EXPECTED_VERSION}\n".encode("utf-8"), False)
    entries["README.txt"] = (_readme_text(env, runtime_libs, notices_kind).encode("utf-8"), False)
    for rel in entries:
        _check_member_path(rel)
    return entries


def _payload(value: Path | bytes) -> bytes:
    return value if isinstance(value, bytes) else value.read_bytes()


def write_zip(archive: Path, entries: dict[str, tuple[Path | bytes, bool]]) -> None:
    archive.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(archive, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        for rel, (source, is_exec) in sorted(entries.items()):
            info = zipfile.ZipInfo(rel, date_time=(1980, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = (0o100755 if is_exec else 0o100644) << 16
            zf.writestr(info, _payload(source))


def write_targz(archive: Path, entries: dict[str, tuple[Path | bytes, bool]]) -> None:
    archive.parent.mkdir(parents=True, exist_ok=True)
    with tarfile.open(archive, "w:gz", compresslevel=6) as tf:
        for rel, (source, is_exec) in sorted(entries.items()):
            data = _payload(source)
            info = tarfile.TarInfo(rel)
            info.size = len(data)
            info.mode = 0o755 if is_exec else 0o644
            info.mtime = 0
            info.uid = info.gid = 0
            info.uname = info.gname = ""
            tf.addfile(info, io.BytesIO(data))


def verify_archive(archive: Path, entries: dict[str, tuple[Path | bytes, bool]],
                   os_name: str, exe_name: str, *, extract_smoke: bool) -> dict:
    expected = set(entries)
    if archive.suffix.lower() == ".zip":
        with zipfile.ZipFile(archive, "r") as zf:
            bad = zf.testzip()
            if bad is not None:
                raise RuntimeError(f"corrupt zip member: {bad}")
            names = set(zf.namelist())
            if names != expected:
                raise RuntimeError(
                    f"zip member mismatch: missing={sorted(expected - names)}, "
                    f"extra={sorted(names - expected)}"
                )
            for name in names:
                _check_member_path(name)
                zf.read(name)  # full CRC decode
    else:
        with tarfile.open(archive, "r:gz") as tf:
            members = tf.getmembers()
            names = {m.name for m in members}
            if names != expected:
                raise RuntimeError(
                    f"tar.gz member mismatch: missing={sorted(expected - names)}, "
                    f"extra={sorted(names - expected)}"
                )
            for m in members:
                _check_member_path(m.name)
                if m.isfile():
                    fobj = tf.extractfile(m)
                    assert fobj is not None
                    fobj.read()  # full gzip CRC decode
    for required in ("VERSION", "README.txt", "THIRD-PARTY-NOTICES.md"):
        if required not in expected:
            raise RuntimeError(f"missing required archive member: {required}")

    smoke = None
    if extract_smoke:
        with tempfile.TemporaryDirectory(prefix="aqb-pkg-smoke-") as tmp:
            root = Path(tmp)
            if archive.suffix.lower() == ".zip":
                with zipfile.ZipFile(archive, "r") as zf:
                    zf.extractall(root)
            else:
                with tarfile.open(archive, "r:gz") as tf:
                    tf.extractall(root, filter="data")
            exe = root / "bin" / exe_name
            lib_dir = root / ("bin" if os_name == "windows" else "lib")
            smoke = _run_version(exe, os_name=os_name, installed_bin=lib_dir,
                                 static_dir=root / "static", cwd=root)
    return {"members": len(expected), "crc_check": "ok", "extract_version_smoke": smoke}


def _check_https_gate(env: dict, *, allow_insecure_http: bool) -> None:
    """Fail fast when packaging an online HTTP-only build (no TLS verification)."""
    cache_file = Path(env["build_dir"]) / "CMakeCache.txt"
    https_off = False
    if cache_file.is_file():
        text = cache_file.read_text(encoding="utf-8", errors="replace")
        https_off = bool(re.search(
            r"^AUTO_QB_HTTPS_ENABLED:[^=]*=(?:OFF|0|FALSE)\s*$", text, re.MULTILINE))
    if not https_off or allow_insecure_http:
        return
    if env.get("dependency_source") == "offline":
        print("[warn] HTTP-only offline package (internal build/acceptance use only); "
              "pass --allow-insecure-http to silence this warning", file=sys.stderr)
        return
    raise ValueError(
        "HTTP-only online build cannot be packaged: enable the https feature "
        "(OpenSSL) or pass --allow-insecure-http explicitly"
    )


def package(env: dict, out: str | None, *, extract_smoke: bool = True,
            allow_insecure_http: bool = False) -> dict:
    installed_bin = Path(env["installed_bin"])
    exe = Path(env["exe"])
    _check_https_gate(env, allow_insecure_http=allow_insecure_http)
    # Pre-flight: verify the built exe before creating the archive.
    version = _run_version(exe, os_name=env["os"], installed_bin=installed_bin,
                           static_dir=STATIC_DIR, cwd=SRC_CPP_DIR)
    runtime_libs = collect_runtime_libs(installed_bin, env["os"])
    entries = build_entries(env, runtime_libs)
    notices_kind = "placeholder" if NOTICES_SOURCE.is_file() is False else "copied"

    if out:
        target = Path(out).resolve()
        low = target.name.lower()
        if low.endswith((".zip", ".tar.gz", ".tgz")):
            archive = target
        else:
            ext = ".zip" if env["os"] == "windows" else ".tar.gz"
            archive = target / f"auto-qb-{VERSION}-{env['os']}-{env['preset']}{ext}"
    else:
        dist = Path(env["build_dir"]).resolve() / "dist"
        ext = ".zip" if env["os"] == "windows" else ".tar.gz"
        archive = dist / f"auto-qb-{VERSION}-{env['os']}-{env['preset']}{ext}"
    if archive.exists():
        archive.unlink()

    # Archive format follows the explicit extension, never the build host OS.
    if archive.suffix.lower() == ".zip":
        write_zip(archive, entries)
    else:
        write_targz(archive, entries)
    verification = verify_archive(archive, entries, env["os"], exe.name,
                                  extract_smoke=extract_smoke)
    return {
        "archive": str(archive),
        "sha256": _sha256_file(archive),
        "bytes": archive.stat().st_size,
        "os": env["os"],
        "preset": env["preset"],
        "exe": str(exe),
        "version_check": version,
        "runtime_libs": [p.name for p in runtime_libs],
        "notices": notices_kind,
        "verification": verification,
        "acceptance_status": "blocked",
    }


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="package",
        description="Build a self-contained auto-qb deployment archive from env.json.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    p.add_argument("--env", help="path to cpp.doctor env.json (default: auto-detect under src-cpp/build/*/env.json)")
    p.add_argument("--out", help="output archive path or output directory")
    p.add_argument("--no-extract-smoke", action="store_true",
                   help="skip extracting the archive and re-running --version")
    p.add_argument("--allow-insecure-http", action="store_true",
                   help="explicitly allow packaging an HTTP-only build without OpenSSL")
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        env = load_env(args.env)
        result = package(env, args.out, extract_smoke=not args.no_extract_smoke,
                         allow_insecure_http=args.allow_insecure_http)
    except Exception as exc:  # noqa: BLE001 - CLI boundary
        print(f"[FAIL] {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
