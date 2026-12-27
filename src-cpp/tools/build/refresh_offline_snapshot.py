#!/usr/bin/env python3
"""Rebuild the Windows prebuilt dependency archive with simdjson, byte-for-byte reproducibly.

Plan cpp-acceptance-perf batch 2 (D14/D16). vcpkg cannot resolve the manifest offline
(the registry snapshot stores ``git-tree`` version entries, filesystem registries need
``path``), so the controlled snapshot gets its simdjson tree the direct way:

  1. read the pinned simdjson version from src-cpp/vcpkg.json (single manifest source);
  2. unpack ``downloads/simdjson-simdjson-v<ver>.tar.gz`` and prove it is the very archive
     the baseline registry port expects (SHA512 in ports/simdjson/portfile.cmake);
  3. build it with the toolchain from ``build/<preset>/env.json`` (cmake/ninja/MSVC injected
     by configure.injected_env, zero manual env), using the same CMake options as the
     vcpkg portfile, plus two determinism-only switches documented at DETERMINISM_OPTIONS;
  4. replicate the portfile post-processing (dll-import macro block, share/<port>/ CMake
     config relocation, pkg-config prefix, share/<port>/copyright);
  5. unpack the existing ``installed-x64-windows-release.tar.gz``, replace the simdjson
     files, repack deterministically (sorted entries, fixed mtime/uid/gid, gzip header
     without a file name or the wall-clock time);
  6. recompute SHA256SUMS over the whole snapshot and fail fast on unlisted files.

Nothing is unpacked before the snapshot on disk has been verified against its own manifest
(step 0, ``verify_existing_snapshot``): the prebuilt and registry archives are the raw
material of the new archive, so they must be exactly what the committed manifest says. The
new manifest may then differ from the old one only in the lines this script owns (see the
comment above ``conclude``); any other difference is drift and is refused in both modes.

Running it twice yields identical bytes (idempotent); files are only rewritten when their
content actually changes. ``--check`` redoes everything in memory and exits non-zero when
the archive or the manifest on disk no longer match what the script produces.

Usage:
  .venv/Scripts/python.exe src-cpp/tools/build/refresh_offline_snapshot.py
  .venv/Scripts/python.exe src-cpp/tools/build/refresh_offline_snapshot.py --check
  .venv/Scripts/python.exe src-cpp/tools/build/refresh_offline_snapshot.py --keep-work

Then re-materialize the machine cache through the official path:
``commands run cpp.doctor -- --offline`` (doctor re-extracts the prebuilt tree whenever the
archive hash changes), followed by ``commands run cpp.verify``.

Windows only: the prebuilt archive is x64-windows. It never touches the per-machine cache
under %LOCALAPPDATA%/auto-qb-cpp and never runs ``vcpkg install``.
"""
from __future__ import annotations

import argparse
import gzip
import hashlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import doctor  # noqa: E402
import configure  # noqa: E402

PORT = "simdjson"
TRIPLET = "x64-windows"
# The license inventory: the one hand-maintained file whose SHA256SUMS line this script
# re-registers (it has to name the port before the run, see require_notice_row).
NOTICES_NAME = "THIRD-PARTY-NOTICES.md"
# Every archive member gets this mtime (2000-01-01T00:00:00Z). Not 0: some tools treat the
# epoch as "invalid time", and FAT/exFAT volumes (a redirected cache dir) cannot store
# dates before 1980, which would make extraction fail on such a target.
FIXED_MTIME = 946684800
EXECUTABLE_SUFFIXES = (".dll", ".exe")

# Same CMake options as the baseline registry port ports/simdjson/portfile.cmake
# (vcpkg_cmake_configure + vcpkg_check_features with all default features on).
PORTFILE_CMAKE_OPTIONS = (
    "-DCMAKE_BUILD_TYPE=Release",
    "-DBUILD_SHARED_LIBS=ON",
    "-DSIMDJSON_DEVELOPER_MODE=OFF",
    "-DSIMDJSON_SANITIZE=OFF",
    "-DSIMDJSON_SANITIZE_THREADS=OFF",
    "-DSIMDJSON_SANITIZE_UNDEFINED=OFF",
    "-DSIMDJSON_DEVELOPMENT_CHECKS=OFF",
    "-DSIMDJSON_VERBOSE_LOGGING=OFF",
    "-DSIMDJSON_EXCEPTIONS=ON",
    "-DSIMDJSON_ENABLE_THREADS=ON",
    "-DSIMDJSON_DISABLE_DEPRECATED_API=OFF",
    "-DSIMDJSON_SKIPUTF8VALIDATION=OFF",
    "-DSIMDJSON_BUILD_TOOLS=OFF",
)
# Determinism only; they do not change the library's interface or code generation.
# - /Brepro on the linker: the PE timestamp becomes a content hash instead of the wall
#   clock. Without it two builds of the same source differ in simdjson.dll.
# - precompiled headers off: with PCH on, link.exe puts the PCH signature symbol
#   (__@@_PchSym_@...@<hash>) into the import library, and that hash changes every build,
#   so simdjson.lib was never reproducible. Measured: without these two switches both
#   binaries differ between builds; with them dll+lib are identical across build dirs and
#   across source dirs.
DETERMINISM_OPTIONS = (
    "-DCMAKE_SHARED_LINKER_FLAGS=/Brepro",
    "-DCMAKE_DISABLE_PRECOMPILE_HEADERS=ON",
)

# Portfile post-processing inputs, same order as vcpkg_install_copyright(FILE_LIST ...).
COPYRIGHT_FILE_LIST = (
    "LICENSE",
    "LICENSE-MIT",
    "include/simdjson/nonstd/string_view.hpp",
    "include/simdjson/internal/instruction_set.h",
)
# Same regex the portfile uses to lift the Zmij notice out of src/to_chars.cpp.
ZMIJ_NOTICE_RE = re.compile(r"/\*![^*]*Zmij:[^*]*Copyright[^*]*\*/")

DLL_MACRO_BLOCK = (
    b"#ifndef SIMDJSON_USING_WINDOWS_DYNAMIC_LIBRARY\n"
    b"#define SIMDJSON_USING_WINDOWS_DYNAMIC_LIBRARY 1\n"
    b"#endif\n"
)

# vcpkg_cmake_config_fixup: the generated targets file walks up from lib/cmake/<port>
# (one get_filename_component on the file + three on PATH); once relocated to
# share/<port>/ the walk must stop one level earlier (the file + two on PATH).
_IMPORT_PREFIX_HEAD = b'get_filename_component(_IMPORT_PREFIX "${CMAKE_CURRENT_LIST_FILE}" PATH)'
_IMPORT_PREFIX_STEP = b'get_filename_component(_IMPORT_PREFIX "${_IMPORT_PREFIX}" PATH)'
_IMPORT_PREFIX_CHAIN_RE = re.compile(
    re.escape(_IMPORT_PREFIX_HEAD) + rb"((?:\r?\n" + re.escape(_IMPORT_PREFIX_STEP) + rb")*)"
)

# Archive paths (relative to <triplet>/) owned by simdjson. Old leftovers are removed before
# the fresh tree is merged in, so renaming or dropping a file never leaves a stale copy.
OWNED_PATH_PATTERNS = (
    r"bin/simdjson[^/]*\.dll$",
    r"lib/simdjson[^/]*\.lib$",
    r"include/simdjson\.h$",
    r"include/simdjson(/|$)",
    r"lib/cmake/simdjson(/|$)",
    r"lib/pkgconfig/simdjson[^/]*\.pc$",
    r"share/simdjson(/|$)",
)

SNAPSHOT_EXACT_NAMES = frozenset(
    {NOTICES_NAME, "installed-x64-windows-release.tar.gz", "vcpkg-configuration.template.json"}
)
SNAPSHOT_DIR_PREFIXES = ("downloads/", "overlay-ports/")
SNAPSHOT_REGISTRY_RE = re.compile(r"registry-[0-9a-f]{8}\.tar\.gz$")
# Interrupted downloads (*.part), editor backups and dotfiles are never snapshot content.
SNAPSHOT_LEFTOVER_RE = re.compile(r"(\.part|\.tmp|\.bak|~)$|(^|/)\.[^/]+$")
SNAPSHOT_REQUIRED = (
    NOTICES_NAME, "installed-x64-windows-release.tar.gz", "vcpkg-configuration.template.json", "downloads/",
    "overlay-ports/"
)


class RefreshError(RuntimeError):
    """Actionable failure; printed as [FAIL] and exits non-zero."""


# ------------------------------------------------------------------ manifest and provenance


def simdjson_version(manifest: dict) -> str:
    """Pinned simdjson version from the single manifest; dependencies and overrides must agree."""
    if PORT not in manifest.get("dependencies", []):
        raise RefreshError(f"权威 manifest 的 dependencies 不含 {PORT} —— 先改 src-cpp/vcpkg.json")
    versions = [
        str(o.get(k)) for o in manifest.get("overrides", []) if o.get("name") == PORT
        for k in ("version-semver", "version", "version-date", "version-string") if o.get(k)
    ]
    if len(versions) != 1:
        raise RefreshError(f"权威 manifest 必须恰好给 {PORT} 钉一个版本 (overrides), 实际: {versions}")
    return versions[0]


def source_archive_for(offline_dir: Path, version: str) -> Path:
    # vcpkg names GitHub source archives <org>-<repo>-v<tag>; both are "simdjson" here.
    path = offline_dir / "downloads" / f"{PORT}-{PORT}-v{version}.tar.gz"
    if not path.is_file():
        raise RefreshError(f"源码归档缺失: {path} —— 受控快照里没有 {PORT} {version}")
    return path


def read_manifest(manifest_path: Path) -> str:
    """The manifest exactly as stored (no newline translation), or a hard error."""
    if not manifest_path.is_file():
        raise RefreshError(f"离线快照缺少校验清单 {manifest_path}")
    return manifest_path.read_bytes().decode("utf-8")


def parse_sha256sums(text: str) -> dict[str, str]:
    """``rel -> digest`` for a sha256sum-style manifest, with doctor's line rules."""
    registered: dict[str, str] = {}
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        parts = re.split(r"\s+", line, maxsplit=1)
        if len(parts) != 2 or not re.fullmatch(r"[0-9a-fA-F]{64}", parts[0]):
            raise RefreshError(f"SHA256SUMS 存在非法行: {line!r}")
        rel = parts[1].lstrip("*").strip()
        if rel in registered:
            raise RefreshError(f"SHA256SUMS 里重复条目: {rel}")
        registered[rel] = parts[0].lower()
    return registered


def verify_existing_snapshot(
    offline_dir: Path,
    manifest_path: Path,
    *,
    exempt: frozenset[str] = frozenset(),
    allowed_unlisted: frozenset[str] = frozenset()
) -> int:
    """Verify the snapshot on disk against its own manifest, before anything is unpacked.

    Same rules as doctor.verify_offline_snapshot (line format, path escape, missing file,
    hash), plus one more: every file under the snapshot directory has to be listed, so a
    file dropped into downloads/ cannot ride along into the next manifest. ``exempt`` skips
    named lines (only ever the inventory, see the comment above ``conclude``) and
    ``allowed_unlisted`` names files that may exist without a line yet (the port's own
    source archive, which this run registers after its registry provenance check).
    Returns the number of lines whose hash was verified.
    """
    if not offline_dir.is_dir():
        raise RefreshError(f"离线快照目录不存在: {offline_dir}")
    root = offline_dir.resolve()
    registered = parse_sha256sums(read_manifest(manifest_path))
    checked = 0
    for rel, expected in registered.items():
        if rel in exempt:
            continue
        target = (offline_dir / rel).resolve()
        if root not in target.parents and target != root:
            raise RefreshError(f"离线快照清单路径逃逸: {rel}")
        if not target.is_file():
            raise RefreshError(f"离线快照缺失文件: {rel}")
        actual = doctor.sha256_file(target)
        if actual.lower() != expected:
            raise RefreshError(f"离线快照哈希不符: {rel} (expected {expected}, got {actual})")
        checked += 1
    for rel, _ in snapshot_files(offline_dir):
        if rel not in registered and rel not in allowed_unlisted:
            raise RefreshError(f"离线快照目录里有未登记文件: {rel} —— 拒绝并入新清单; 先人工核查(删除, 或按脚本注释扩展放行集)")
    return checked


def source_registration(registered: dict[str, str], rel: str, actual: str) -> str:
    """``listed`` when the manifest already carries exactly this digest, ``new`` when the file
    has no line yet. A listed digest that differs means the archive was replaced: refused."""
    listed = registered.get(rel)
    if listed is None:
        return "new"
    if listed != actual:
        raise RefreshError(f"{rel} 与 SHA256SUMS 登记值不符 (listed {listed}, actual {actual})")
    return "listed"


def require_pc_version(pc_text: str, version: str) -> None:
    """The packed archive must carry the version the manifest pins, not whatever was built."""
    if not re.search(rf"^Version: {re.escape(version)}\r?$", pc_text, re.MULTILINE):
        raise RefreshError(f"归档内 {PORT}.pc 的 Version 行不是 manifest 钉的 {version}")


def _registry_member(tar: tarfile.TarFile, rel: str) -> bytes:
    # The registry archive is a tar of "."; members are spelled "./ports/...".
    for candidate in (f"./{rel}", rel):
        try:
            info = tar.getmember(candidate)
        except KeyError:
            continue
        if not info.isfile():
            break
        fh = tar.extractfile(info)
        if fh is not None:
            return fh.read()
    raise RefreshError(f"registry 归档里找不到文件 {rel}")


def verify_source_provenance(registry_archive: Path, source_archive: Path, version: str) -> str:
    """The source archive must be exactly what the baseline registry port pins."""
    if not registry_archive.is_file():
        raise RefreshError(f"registry 归档缺失: {registry_archive}")
    data = source_archive.read_bytes()
    sha512 = hashlib.sha512(data).hexdigest()
    with tarfile.open(registry_archive, "r:gz") as tar:
        port_manifest = json.loads(_registry_member(tar, f"ports/{PORT}/vcpkg.json").decode("utf-8"))
        portfile = _registry_member(tar, f"ports/{PORT}/portfile.cmake").decode("utf-8", "replace")
        versions = json.loads(_registry_member(tar, f"versions/s-/{PORT}.json").decode("utf-8"))
    port_version = str(port_manifest.get("version", ""))
    if port_version != version:
        raise RefreshError(f"registry port {PORT} 版本 {port_version!r} 与 manifest 钉的 {version!r} 不一致 —— 拒绝构建")
    expected = re.search(r"SHA512\s+([0-9a-f]{128})", portfile)
    if not expected:
        raise RefreshError(f"ports/{PORT}/portfile.cmake 里没有 SHA512")
    if expected.group(1) != sha512:
        raise RefreshError(
            f"源码归档 {source_archive.name} 的 SHA512 与 registry portfile 不符 "
            f"(port {expected.group(1)[:16]}..., archive {sha512[:16]}...)"
        )
    if not any(str(entry.get("version")) == version for entry in versions.get("versions", [])):
        raise RefreshError(f"registry versions/s-/{PORT}.json 里没有 {version} 条目")
    return sha512


def require_notice_row(notices_path: Path, version: str) -> None:
    """The license inventory must already list simdjson at the pinned version."""
    if not notices_path.is_file():
        raise RefreshError(f"许可清单缺失: {notices_path}")
    text = notices_path.read_text(encoding="utf-8", errors="replace")
    if not re.search(rf"^\|\s*{PORT}\s*\|\s*{re.escape(version)}(?:\s|\(|$)", text, re.MULTILINE):
        raise RefreshError(f"{notices_path.name} 没有 `{PORT} | {version}` 行 —— 先登记许可再重做快照")
    if f"{PORT}.dll" not in text:
        raise RefreshError(f"{notices_path.name} 的运行期 DLL 清单没有提到 {PORT}.dll —— 先补上")


# ------------------------------------------------------------------ toolchain and build


def load_toolchain(preset: str) -> dict:
    """Toolchain for configure.injected_env: the doctor fingerprint, or a fresh probe.

    No ``--check`` here on purpose: while the snapshot is being redone its hashes cannot
    match, so validating the fingerprint would always fail at exactly the wrong moment.
    """
    path = doctor.CPP_DIR / "build" / preset / "env.json"
    if path.is_file():
        env = json.loads(path.read_text(encoding="utf-8"))
        if env.get("os") != "windows":
            raise RefreshError(f"env.json 不是 Windows 指纹: {path}")
        for key in ("cmake", "ninja", "compiler"):
            if not Path(str(env.get(key, ""))).is_file():
                raise RefreshError(f"env.json 的 {key} 路径不存在: {env.get(key)} —— 重跑 cpp.doctor")
        return env
    detected = doctor.detect_windows()
    return {
        "os": "windows",
        "preset": preset,
        "cmake": detected["cmake"],
        "ninja": detected["ninja"],
        "compiler": detected["compiler"],
        "vcpkg_root": str(detected["vcpkg_root"]),
        "manifest_dir": "",
        "binary_cache": "",
        "dependency_source": "online",
        "vcpkg_configuration": "",
        "downloads_dir": "",
        "dev_env": detected["dev_env"],
    }


def _tail(log_path: Path, lines: int = 40) -> str:
    if not log_path.is_file():
        return ""
    raw = log_path.read_bytes()[-16000:]
    # MSVC diagnostics are GBK (cp936) on a Chinese-locale machine; VSLANG=1033 does not help.
    text = raw.decode("cp936", errors="replace")
    return "\n".join(text.splitlines()[-lines:])


def _run(cmd: list[str], *, cwd: Path, env: dict[str, str], log_path: Path, label: str) -> None:
    print(f"[refresh] $ {' '.join(cmd)}", flush=True)
    with open(log_path, "ab") as log:
        log.write(f"\n$ {' '.join(cmd)}\n".encode("utf-8"))
        log.flush()
        proc = subprocess.run(cmd, cwd=str(cwd), env=env, stdout=log, stderr=log, check=False)
    if proc.returncode != 0:
        raise RefreshError(f"{label} 失败 (rc={proc.returncode}); 日志 {log_path}\n{_tail(log_path)}")


def extract_archive(archive: Path, dest: Path) -> None:
    dest.mkdir(parents=True, exist_ok=True)
    with tarfile.open(archive, "r:gz") as tar:
        tar.extractall(dest, filter="data")


def unpack_source(archive: Path, dest: Path) -> Path:
    """Unpack the source archive and return its single top-level directory."""
    extract_archive(archive, dest)
    tops = [p for p in dest.iterdir() if p.is_dir()]
    if len(tops) != 1 or any(p.is_file() for p in dest.iterdir()):
        raise RefreshError(f"源码归档 {archive.name} 的顶层目录不唯一: {[p.name for p in dest.iterdir()]}")
    return tops[0]


def build_and_install(
    env: dict, source_dir: Path, build_dir: Path, stage_prefix: Path, log_path: Path, parallel: int
) -> None:
    child = configure.injected_env(env)
    cmake, ninja = str(env["cmake"]), str(env["ninja"])
    common = [f"-DCMAKE_MAKE_PROGRAM={ninja}", *DETERMINISM_OPTIONS]
    if log_path.exists():
        log_path.unlink()
    _run(
        [cmake, "-S",
         str(source_dir), "-B",
         str(build_dir), "-G", "Ninja", *PORTFILE_CMAKE_OPTIONS, *common],
        cwd=source_dir,
        env=child,
        log_path=log_path,
        label="cmake configure"
    )
    _run(
        [cmake, "--build", str(build_dir), "--target", PORT, "--parallel",
         str(parallel)],
        cwd=source_dir,
        env=child,
        log_path=log_path,
        label="cmake build"
    )
    _run(
        [cmake, "--install", str(build_dir), "--prefix",
         str(stage_prefix)],
        cwd=source_dir,
        env=child,
        log_path=log_path,
        label="cmake install"
    )
    for rel in (
        f"bin/{PORT}.dll", f"lib/{PORT}.lib", "include/simdjson.h", f"lib/cmake/{PORT}/{PORT}-config.cmake",
        f"lib/pkgconfig/{PORT}.pc"
    ):
        if not (stage_prefix / rel).is_file():
            raise RefreshError(f"安装树缺少 {rel} —— simdjson 的 CMake 安装布局变了，需核对后处理")


# ------------------------------------------------------------------ portfile post-processing


def prepend_dll_macro(header: bytes) -> bytes:
    """vcpkg: on Windows with dynamic linkage the amalgamated header starts with the
    dll-import switch, so non-CMake consumers get the same declaration the exported target
    carries (INTERFACE SIMDJSON_USING_WINDOWS_DYNAMIC_LIBRARY=1)."""
    if header.startswith(DLL_MACRO_BLOCK):
        return header
    return DLL_MACRO_BLOCK + header


def rewrite_import_prefix_chain(data: bytes) -> tuple[bytes, int]:
    """vcpkg_cmake_config_fixup: shorten the _IMPORT_PREFIX walk from lib/cmake/<port>
    (file + 3x PATH) to share/<port>/ (file + 2x PATH), keeping the file's own newline style."""
    count = 0

    def _replace(match: re.Match[bytes]) -> bytes:
        nonlocal count
        count += 1
        chain = match.group(1)
        newline = b"\r\n" if chain.startswith(b"\r\n") else b"\n"
        return _IMPORT_PREFIX_HEAD + newline + _IMPORT_PREFIX_STEP + newline + _IMPORT_PREFIX_STEP

    return _IMPORT_PREFIX_CHAIN_RE.sub(_replace, data), count


def fix_pkgconfig(text: str) -> str:
    """vcpkg_fixup_pkgconfig for the release + dynamic case: LF newlines, a relocatable
    prefix, and quoting of -I/-L/-l tokens that start with a ${var} expansion."""
    text = "\n" + text.replace("\r\n", "\n") + "\n"
    text = text.replace("${pc_sysrootdir}", "")
    text, removed = re.subn(r"\n[\t ]*prefix[\t ]*=[^\n]*", "", "prefix=${pcfiledir}/../.." + text)
    if removed != 1:
        raise RefreshError(f"simdjson.pc 的 prefix 行应恰好 1 行, 实际匹配 {removed} 行")

    def _fix_libs(match: re.Match[str]) -> str:
        items = match.group(1).split()
        whole = f" {match.group(1)} "
        quoted = []
        for item in items:
            if re.search(r'[.$]| ', item) and '"' not in item:
                quoted.append(f'"{item}"')
            elif f' "{item}" ' in whole:
                quoted.append(f'"{item}"')
            else:
                quoted.append(item)
        return "\nLibs: " + " ".join(quoted)

    text = re.sub(r"\nLibs: *([^\n]*)", _fix_libs, text)
    text = re.sub(r"([ =])(-[LIl]\$\{[^}]*\}[^ ;\n\t]*)", r'\1"\2"', text)
    # One "key: value" / "key=value" per line; a glued field means the rewrite went wrong.
    bad = [line for line in text.splitlines() if line and not re.match(r"^[A-Za-z_][\w.\[\]]*\s*[=:]", line)]
    if bad:
        raise RefreshError(f"simdjson.pc 修正后出现非法行: {bad[:2]}")
    return text


def build_copyright(source_dir: Path) -> bytes:
    """vcpkg_install_copyright: the Zmij notice as comment, then each file with its name."""
    to_chars = (source_dir / "src" / "to_chars.cpp").read_bytes().decode("utf-8", "replace")
    match = ZMIJ_NOTICE_RE.search(to_chars)
    if not match:
        raise RefreshError("Could not find the Zmij notice in src/to_chars.cpp")
    out = bytearray(match.group(0).encode("utf-8") + b"\n\n")
    for rel in COPYRIGHT_FILE_LIST:
        path = source_dir / rel
        if not path.is_file():
            raise RefreshError(f"vcpkg_install_copyright 的文件不存在: {rel}")
        out += f"{path.name}:\n\n".encode("utf-8") + path.read_bytes() + b"\n\n"
    return bytes(out)


def apply_portfile_postprocess(stage_prefix: Path, source_dir: Path) -> set[str]:
    """Replicate ports/simdjson/portfile.cmake after vcpkg_cmake_install.

    Relocation decision (b): lib/cmake/simdjson/* moves to share/simdjson/. CMake finds a
    package config in either place, but share/<port>/ is what vcpkg_cmake_config_fixup
    produces, hence what the online vcpkg manifest path (CI, Linux/macOS) installs and
    what every other port in this archive already uses; keeping both paths identical means
    the offline and online trees expose the same layout.
    """
    for rel in ("include/simdjson.h", f"lib/pkgconfig/{PORT}.pc"):
        if not (stage_prefix / rel).is_file():
            raise RefreshError(f"安装树缺少 {rel}")
    header = stage_prefix / "include" / "simdjson.h"
    header.write_bytes(prepend_dll_macro(header.read_bytes()))

    config_src = stage_prefix / "lib" / "cmake" / PORT
    config_dst = stage_prefix / "share" / PORT
    if not config_src.is_dir():
        raise RefreshError(f"安装树缺少 {config_src}")
    config_dst.mkdir(parents=True, exist_ok=True)
    written: set[str] = set()
    chain_fixes = 0
    for path in sorted(config_src.iterdir()):
        if not path.is_file():
            raise RefreshError(f"lib/cmake/{PORT} 下出现非文件条目: {path.name}")
        target = config_dst / path.name
        data = path.read_bytes()
        if path.suffix == ".cmake":
            data, fixes = rewrite_import_prefix_chain(data)
            chain_fixes += fixes
        target.write_bytes(data)
        path.unlink()
        written.add(f"share/{PORT}/{path.name}")
    if chain_fixes != 1:
        raise RefreshError(f"应恰好修正 1 处 _IMPORT_PREFIX 链, 实际 {chain_fixes} 处")
    config_src.rmdir()
    (stage_prefix / "lib" / "cmake").rmdir()

    pc = stage_prefix / "lib" / "pkgconfig" / f"{PORT}.pc"
    # CRLF like every other *.pc in this archive: vcpkg_fixup_pkgconfig normalises to LF
    # and CMake's file(WRITE) puts the line endings back on Windows.
    pc.write_bytes(fix_pkgconfig(pc.read_bytes().decode("utf-8")).replace("\n", "\r\n").encode("utf-8"))

    copyright_file = config_dst / "copyright"
    # LF, byte-for-byte from the source tree, like every other share/*/copyright here.
    copyright_file.write_bytes(build_copyright(source_dir))
    written.add(f"share/{PORT}/copyright")

    # vcpkg rewrites absolute install prefixes to ${_IMPORT_PREFIX}; nothing may be left.
    for needle in (str(stage_prefix).encode("utf-8"), stage_prefix.as_posix().encode("utf-8")):
        for path in sorted(stage_prefix.rglob("*")):
            if path.is_file() and path.suffix in (".cmake", ".pc", ".h") and needle in path.read_bytes():
                raise RefreshError(f"安装树残留绝对安装前缀: {path.relative_to(stage_prefix)}")
    return written


# ------------------------------------------------------------------ merge, pack, manifest


def _is_owned(rel: str) -> bool:
    return any(re.search(pattern, rel) for pattern in OWNED_PATH_PATTERNS)


def merge_stage_into_tree(tree_root: Path, stage_prefix: Path) -> list[str]:
    """Replace every simdjson file in the unpacked archive tree with the fresh install."""
    for path in sorted(tree_root.rglob("*"), reverse=True):
        rel = path.relative_to(tree_root).as_posix()
        if _is_owned(rel):
            if path.is_dir():
                shutil.rmtree(path)
            else:
                path.unlink()
    added: list[str] = []
    for path in sorted(stage_prefix.rglob("*")):
        rel = path.relative_to(stage_prefix).as_posix()
        target = tree_root / path.relative_to(stage_prefix)
        if path.is_dir():
            target.mkdir(parents=True, exist_ok=True)
            continue
        if not _is_owned(rel):
            raise RefreshError(f"安装树出现了未登记的 simdjson 路径: {rel} —— 先把它加进 OWNED_PATH_PATTERNS")
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(path, target)
        added.append(rel)
    return added


def pack_archive(tree_root: Path) -> bytes:
    """Deterministic tar.gz: sorted entries, fixed mtime/uid/gid, gzip header without a name
    or the current time. Same tree in, same bytes out."""
    if not tree_root.is_dir():
        raise RefreshError(f"归档根目录不存在: {tree_root}")
    # Entries are spelled "<tree_root.name>/<rel>" so the archive keeps its "x64-windows/"
    # root; the root entry sorts first because every other name extends it.
    members = [(tree_root.name, tree_root)]
    for path in sorted(tree_root.rglob("*"), key=lambda p: p.relative_to(tree_root).as_posix()):
        members.append((f"{tree_root.name}/{path.relative_to(tree_root).as_posix()}", path))
    buf = io.BytesIO()
    with gzip.GzipFile(filename="", mode="wb", fileobj=buf, compresslevel=9, mtime=FIXED_MTIME) as gz:
        with tarfile.open(fileobj=gz, mode="w", format=tarfile.GNU_FORMAT) as tar:
            for name, path in members:
                info = tarfile.TarInfo(name)
                info.mtime = FIXED_MTIME
                info.uid = info.gid = 0
                info.uname = info.gname = ""
                if path.is_symlink():
                    raise RefreshError(f"归档树里不允许符号链接: {name}")
                if path.is_dir():
                    info.type, info.mode = tarfile.DIRTYPE, 0o755
                    tar.addfile(info)
                elif path.is_file():
                    data = path.read_bytes()
                    info.type, info.size = tarfile.REGTYPE, len(data)
                    info.mode = 0o755 if path.suffix.lower() in EXECUTABLE_SUFFIXES else 0o644
                    tar.addfile(info, io.BytesIO(data))
                else:
                    raise RefreshError(f"归档树里出现非常规文件: {name}")
    return buf.getvalue()


def inspect_archive(data: bytes) -> dict:
    """Facts about a packed archive, for self-checks and tests."""
    with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as tar:
        members = tar.getmembers()
        files = {}
        for member in members:
            if member.isfile():
                fh = tar.extractfile(member)
                if fh is not None:
                    files[member.name] = fh.read()
        return {
            "entries": len(members),
            "names": [m.name for m in members],
            "sorted": [m.name for m in members] == sorted(m.name for m in members),
            "mtimes": sorted({m.mtime
                              for m in members}),
            "owners": sorted({(m.uid, m.gid, m.uname, m.gname)
                              for m in members}),
            "safe_paths": all(not m.name.startswith(("/", "\\")) and ".." not in m.name.split("/") for m in members),
            "files": files,
        }


def snapshot_files(offline_dir: Path) -> list[tuple[str, Path]]:
    """Every file the manifest covers; leftovers, unlisted files and missing ones are hard errors."""
    if not offline_dir.is_dir():
        raise RefreshError(f"离线快照目录不存在: {offline_dir}")
    found: list[tuple[str, Path]] = []
    unknown: list[str] = []
    leftovers: list[str] = []
    for path in offline_dir.rglob("*"):
        if not path.is_file():
            continue
        rel = path.relative_to(offline_dir).as_posix()
        if path == doctor.SNAPSHOT_MANIFEST or (path.parent == offline_dir and path.name == "SHA256SUMS"):
            continue  # the manifest never lists itself
        if SNAPSHOT_LEFTOVER_RE.search(rel):
            leftovers.append(rel)  # *.part from an interrupted vcpkg download, editor backups, dotfiles
            continue
        known = (
            rel in SNAPSHOT_EXACT_NAMES or rel.startswith(SNAPSHOT_DIR_PREFIXES) or SNAPSHOT_REGISTRY_RE.fullmatch(rel)
        )
        if known:
            found.append((rel, path))
        else:
            unknown.append(rel)
    if leftovers or unknown:
        raise RefreshError("离线快照目录里有不该入库的文件, 拒绝收录 —— 先人工清理: " + ", ".join(sorted(leftovers + unknown)))
    names = {rel for rel, _ in found}
    missing = [
        req for req in SNAPSHOT_REQUIRED
        if (req.endswith("/") and not any(n.startswith(req)
                                          for n in names)) or (not req.endswith("/") and req not in names)
    ]
    if missing:
        raise RefreshError(f"离线快照缺少必备条目: {', '.join(missing)}")
    if not any(SNAPSHOT_REGISTRY_RE.fullmatch(rel) for rel, _ in found):
        raise RefreshError("离线快照缺少 registry 归档")
    # Sort on the relative path string: PureWindowsPath ordering is case-insensitive while
    # PurePosixPath ordering is not, and the manifest must read the same everywhere.
    found.sort(key=lambda item: item[0])
    return found


def render_sha256sums(offline_dir: Path, overrides: dict[str, bytes] | None = None) -> str:
    """Full recomputation of SHA256SUMS (``<64hex>  <rel>``, LF, sorted by path)."""
    overrides = overrides or {}
    lines = []
    for rel, path in snapshot_files(offline_dir):
        data = overrides[rel] if rel in overrides else path.read_bytes()
        lines.append(f"{hashlib.sha256(data).hexdigest()}  {rel}\n")
    return "".join(lines)


def _write_if_changed(path: Path, data: bytes) -> bool:
    if path.is_file() and path.read_bytes() == data:
        return False
    path.write_bytes(data)
    return True


def _digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sums_diff_violations(
    old_sums: str, new_sums: str, *, allowed_changed: frozenset[str], allowed_added: frozenset[str]
) -> list[str]:
    """Lines that differ between the old and the new manifest although this script may not
    touch them: a removed line, an added line outside ``allowed_added``, or a changed digest
    outside ``allowed_changed``. Empty means the new manifest is within the script's remit."""
    old, new = parse_sha256sums(old_sums), parse_sha256sums(new_sums)
    problems = [f"缺失条目: {rel}" for rel in sorted(old.keys() - new.keys())]
    problems += [f"新增条目: {rel}" for rel in sorted(new.keys() - old.keys()) if rel not in allowed_added]
    problems += [
        f"哈希变化: {rel} ({old[rel][:12]} -> {new[rel][:12]})"
        for rel in sorted(old.keys() & new.keys()) if old[rel] != new[rel] and rel not in allowed_changed
    ]
    return problems


@dataclass
class SnapshotPlan:
    """What one run produced plus everything the write-back decision needs.

    Building a plan never modifies the snapshot files, so ``--check`` is simply "build the
    plan, decide, do not write".
    """

    offline_dir: Path
    archive_path: Path
    manifest_path: Path
    archive_bytes: bytes
    new_sums: str
    old_archive: bytes
    old_sums: str
    entries: int
    built: dict[str, str]
    config_files: int
    allowed_added: frozenset[str]


def build_snapshot(args: argparse.Namespace) -> SnapshotPlan:
    """Steps 1-5 of the module docstring. Everything happens in memory or under the temp work
    dir; nothing under the snapshot directory is written here."""
    if os.name != "nt":
        raise RefreshError("预编译归档只覆盖 Windows x64: 本脚本必须在 Windows 上运行")
    preset = args.preset
    offline_dir = doctor.OFFLINE_DIR
    archive_path = doctor.PREBUILT_ARCHIVE
    manifest_path = doctor.SNAPSHOT_MANIFEST
    notices_path = offline_dir / NOTICES_NAME
    # Exclusive per-run work dir: a mkdtemp-derived unique name reclaimed on
    # cleanup (see finally), so concurrent runs, leftover dirs or a swapped
    # symlink can no longer share a fixed TEMP path.  --keep-work keeps it on
    # disk for debugging: delete=False detaches the auto-cleanup finalizer.
    work_dir = tempfile.TemporaryDirectory(prefix="aqb-refresh-", delete=not args.keep_work)
    work = Path(work_dir.name)

    manifest = json.loads(doctor.VCPKG_JSON.read_text(encoding="utf-8"))
    version = simdjson_version(manifest)
    source_archive = source_archive_for(offline_dir, version)
    source_rel = f"downloads/{source_archive.name}"

    # Step 0: the snapshot on disk must match its own manifest before any of it is unpacked.
    # The prebuilt archive and the registry archive read below are the raw material of the new
    # archive, so a corrupted or swapped copy has to stop the run here, not be re-registered.
    old_sums = read_manifest(manifest_path)
    registered = parse_sha256sums(old_sums)
    verify_existing_snapshot(
        offline_dir, manifest_path, exempt=frozenset({NOTICES_NAME}), allowed_unlisted=frozenset({source_rel})
    )
    if not archive_path.is_file():
        raise RefreshError(f"预编译依赖归档缺失: {archive_path}")
    require_notice_row(notices_path, version)
    notices_digest = _digest(notices_path.read_bytes())
    if registered.get(NOTICES_NAME) != notices_digest:
        print(
            f"[refresh] {NOTICES_NAME} 与清单登记值不同 (登记 {str(registered.get(NOTICES_NAME))[:16]}, "
            f"实际 {notices_digest[:16]}): 许可清单是手工维护的输入, 按现内容重新登记"
        )
    source_sha256 = _digest(source_archive.read_bytes())
    registration = source_registration(registered, source_rel, source_sha256)
    sha512 = verify_source_provenance(doctor.REGISTRY_ARCHIVE, source_archive, version)
    if registration == "new":
        print(f"[refresh] {source_rel} 尚未登记: registry portfile 的 SHA512 核验通过, 本次登记")
    print(
        f"[refresh] {PORT} {version}: 源码归档 sha256={source_sha256[:16]}... "
        f"sha512={sha512[:16]}... (与 registry portfile 一致)"
    )

    env = load_toolchain(preset)
    print(f"[refresh] 工具链: cmake={env['cmake']}\n[refresh]           ninja={env['ninja']}")
    log_path = work / "build.log"
    try:
        source_dir = unpack_source(source_archive, work / "src")
        stage_prefix = work / "stage" / TRIPLET
        build_and_install(env, source_dir, work / "build", stage_prefix, log_path, args.parallel)
        written = apply_portfile_postprocess(stage_prefix, source_dir)

        tree_root = work / "tree" / TRIPLET
        extract_archive(archive_path, work / "tree")
        if not tree_root.is_dir():
            raise RefreshError(f"预编译归档根目录应为 {TRIPLET}/")
        added = merge_stage_into_tree(tree_root, stage_prefix)
        archive_bytes = pack_archive(tree_root)
    finally:
        if not args.keep_work:
            work_dir.cleanup()

    facts = inspect_archive(archive_bytes)
    if not facts["sorted"] or not facts["safe_paths"] or facts["mtimes"] != [FIXED_MTIME]:
        raise RefreshError(f"重打归档未满足确定性约束: {facts['sorted']}, {facts['safe_paths']}, {facts['mtimes']}")
    require_pc_version(facts["files"][f"{TRIPLET}/lib/pkgconfig/{PORT}.pc"].decode("utf-8"), version)
    return SnapshotPlan(
        offline_dir=offline_dir,
        archive_path=archive_path,
        manifest_path=manifest_path,
        archive_bytes=archive_bytes,
        new_sums=render_sha256sums(offline_dir, {archive_path.name: archive_bytes}),
        old_archive=archive_path.read_bytes(),
        old_sums=old_sums,
        entries=facts["entries"],
        built={name: _digest(facts["files"][f"{TRIPLET}/{name}"])
               for name in added},
        config_files=len(written),
        allowed_added=frozenset({source_rel}) if registration == "new" else frozenset(),
    )


# Lines this script may change in SHA256SUMS, and why (review r1, F1). Everything else is
# drift and is refused in both modes, so a corrupted prebuilt archive or a stray file under
# downloads/ can no longer be merged and re-registered quietly.
#   - installed-x64-windows-release.tar.gz : the script's own output.
#   - THIRD-PARTY-NOTICES.md : the one hand-maintained input. Its simdjson row has to exist
#     before the run (require_notice_row), so "edit the inventory, rerun, let the script
#     re-register the hash" IS the documented flow. Demanding a self-consistent manifest for
#     this file would make that flow impossible (the inventory is edited first by design).
#     Whether the inventory is complete is a review concern (git diff), not a hash concern.
# At most one line may be ADDED: downloads/<this port's source archive> when it was not
# listed yet. Its bytes are proven by the baseline registry port (SHA512 in
# ports/<port>/portfile.cmake, and the registry archive itself was verified against the
# manifest first), which is a stronger guarantee than a SHA256SUMS line.
# Scope, so that the next dependency is not a trap: adding a port means its source archive
# under downloads/ (registered by the rule above), its row in the inventory (re-registered)
# and code here - this script builds simdjson only, so PORTFILE_CMAKE_OPTIONS and
# OWNED_PATH_PATTERNS have to grow, and the new port's own source archive joins
# allowed_added. Any other new line (a second archive, a patch file, an overlay port) is
# refused BY NAME until the code is extended; SHA256SUMS is never hand-edited.
def conclude(plan: SnapshotPlan, *, check: bool, write: Callable[[Path, bytes], bool] | None = None) -> int:
    """Compare the plan with what is on disk, then report (``--check``) or write it back.

    Never writes in ``--check`` mode, and never writes when the manifest differs in lines
    this script may not touch. In that case ``--check`` deliberately does not suggest a rerun:
    the snapshot has drifted and a rerun could only launder it.
    """
    write = write or _write_if_changed
    violations = sums_diff_violations(
        plan.old_sums,
        plan.new_sums,
        allowed_changed=frozenset({plan.archive_path.name, NOTICES_NAME}),
        allowed_added=plan.allowed_added,
    )
    same_archive, same_sums = plan.archive_bytes == plan.old_archive, plan.new_sums == plan.old_sums
    print(
        f"[refresh] 并入 {len(plan.built)} 个文件: " +
        ", ".join(f"{name} ({digest[:12]})" for name, digest in plan.built.items())
    )
    print(
        f"[refresh] 归档 {plan.archive_path.name}: {plan.entries} 条目, sha256 {_digest(plan.archive_bytes)} "
        f"(原 {_digest(plan.old_archive)}); CMake 配置位于 share/{PORT}/ ({plan.config_files} 个文件)"
    )
    print(f"[refresh] SHA256SUMS: {plan.new_sums.count(chr(10))} 项")
    if violations:
        print(
            "[FAIL] 拒绝写回: 新清单与现有清单的差异超出本脚本可改的范围 (见 conclude 上方注释), "
            "快照已漂移, 需人工核查:",
            file=sys.stderr,
        )
        for violation in violations:
            print(f"  - {violation}", file=sys.stderr)
        return 1
    if check:
        if same_archive and same_sums:
            print("[OK] --check: 归档与 SHA256SUMS 均可由本脚本逐字节复现")
            return 0
        print(
            f"[FAIL] --check: 归档{'一致' if same_archive else '不一致'}、"
            f"SHA256SUMS{'一致' if same_sums else '不一致'} —— 重跑本脚本(不带 --check)写回",
            file=sys.stderr,
        )
        return 1

    changed_archive = write(plan.archive_path, plan.archive_bytes)
    changed_sums = write(plan.manifest_path, plan.new_sums.encode("utf-8"))
    checked = verify_existing_snapshot(plan.offline_dir, plan.manifest_path)
    print(f"[OK] 离线快照 SHA256 校验通过 ({checked} 项)")
    print(
        f"[OK] 离线快照已重做: 归档{'已写入' if changed_archive else '无变化'}、"
        f"清单{'已重写' if changed_sums else '无变化'} ({plan.offline_dir})"
    )
    print("下一步: commands run cpp.doctor -- --offline (按新归档哈希重新物化 prebuilt 缓存), 再 commands run cpp.verify")
    return 0


def main(argv: list[str] | None = None, *, build: Callable[[argparse.Namespace], SnapshotPlan] | None = None) -> int:
    """``build`` is injectable so tests can hand ``conclude`` a canned plan (F13)."""
    doctor.configure_stdio()
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--preset", default=doctor.default_preset())
    parser.add_argument("--parallel", type=int, default=2)
    parser.add_argument(
        "--check", action="store_true", help="redo everything in memory and fail when archive/manifest on disk differ"
    )
    parser.add_argument("--keep-work", action="store_true", help="keep the temp work dir for debugging")
    args = parser.parse_args(argv)
    if args.parallel < 1:
        parser.error("--parallel must be >= 1")
    try:
        doctor.validate_preset(args.preset)
        plan = (build or build_snapshot)(args)
        return conclude(plan, check=args.check)
    except (RefreshError, doctor.DoctorError) as exc:
        print(f"[FAIL] refresh_offline_snapshot: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
