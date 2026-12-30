#!/usr/bin/env python3
"""Cross-platform toolchain bootstrap and environment fingerprint for auto-qb C++.

Zero manual environment variables: Windows discovers Visual Studio via vswhere and
captures VsDevCmd.bat -arch=x64 -host_arch=x64 -no_logo; Linux probes g++-13/g++/
clang++ plus cmake/ninja/vcpkg. The result is written to
``src-cpp/build/<preset>/env.json`` (UTF-8 JSON) and consumed by configure.py,
verify.py, cpp.package and cpp.accept.

Only Python 3 standard library is used.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import urllib.request
from pathlib import Path, PureWindowsPath

BUILD_TOOLS_DIR = Path(__file__).resolve().parent
CPP_DIR = BUILD_TOOLS_DIR.parents[1]
ROOT = CPP_DIR.parent
VCPKG_JSON = CPP_DIR / "vcpkg.json"
OFFLINE_DIR = CPP_DIR / "vendor" / "vcpkg-offline"
VCPKG_CONFIGURATION_TEMPLATE = OFFLINE_DIR / "vcpkg-configuration.template.json"
REGISTRY_ARCHIVE = OFFLINE_DIR / "registry-989f0631.tar.gz"
PREBUILT_ARCHIVE = OFFLINE_DIR / "installed-x64-windows-release.tar.gz"
SNAPSHOT_MANIFEST = OFFLINE_DIR / "SHA256SUMS"
EXPECTED_BASELINE = "989f06315183e19eab89fec6727d81442cc5a413"
# vcpkg 仓库根没有 vcpkg.json；用同 baseline commit 的 README.md 做连通性探针，
# 否则 404 会让在线优先误判为不可达并静默降级离线。
BASELINE_URL = f"https://raw.githubusercontent.com/microsoft/vcpkg/{EXPECTED_BASELINE}/README.md"

REQUIRED_KEYS = (
    "os", "preset", "cmake", "ninja", "vcpkg_root", "toolchain_file",
    "compiler", "vcpkg_version", "baseline", "dependency_source",
    "registry_source", "installed_bin", "build_dir", "exe", "snapshot_sha256",
)

# Environment keys worth capturing from VsDevCmd.bat (machine-readable fingerprint).
_DEV_ENV_KEYS = re.compile(
    r"^(PATH|INCLUDE|LIB|LIBPATH|CC|CXX|Platform|DevEnvDir|VSCMD_.*|VSINSTALLDIR|"
    r"VCINSTALLDIR|VCTools.*|WindowsSdk.*|WindowsSDK.*|FrameworkDir.*|UniversalCRTSdkDir)$",
    re.IGNORECASE,
)


class DoctorError(RuntimeError):
    """Actionable failure; printed as [FAIL] and exits non-zero."""


def configure_stdio() -> None:
    """Avoid UnicodeEncodeError on Windows CI consoles defaulting to cp1252."""
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8", errors="replace")
            except (OSError, ValueError):
                pass


def run_text(cmd: list[str] | str, *, shell: bool = False, env: dict[str, str] | None = None,
             timeout: int = 60, encoding: str | None = None) -> tuple[int, str]:
    enc = encoding or ("mbcs" if os.name == "nt" else "utf-8")
    try:
        proc = subprocess.run(
            cmd, shell=shell, env=env, capture_output=True, timeout=timeout,
            encoding=enc, errors="replace", check=False,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        return 1, str(exc)
    return proc.returncode, (proc.stdout or "") + (proc.stderr or "")


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def read_baseline() -> str:
    try:
        data = json.loads(VCPKG_JSON.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise DoctorError(f"无法读取权威 manifest {VCPKG_JSON}: {exc}") from exc
    baseline = str(data.get("builtin-baseline", ""))
    if baseline != EXPECTED_BASELINE:
        raise DoctorError(
            f"vcpkg.json builtin-baseline={baseline!r} 与计划锁定值 {EXPECTED_BASELINE!r} 不一致"
            " —— 拒绝漂移，请回主会话确认"
        )
    return baseline


def shared_cache_root() -> Path:
    """Per-machine shared cache (never per-clone), per plan §01 D4."""
    override = os.environ.get("AUTO_QB_CPP_CACHE")
    if override:
        return Path(override).expanduser().resolve()
    if os.name == "nt":
        base = os.environ.get("LOCALAPPDATA") or os.environ.get("USERPROFILE") or str(Path.home())
        return Path(base) / "auto-qb-cpp" / "cache"
    return Path(os.environ.get("XDG_CACHE_HOME") or (Path.home() / ".cache")) / "auto-qb-cpp"


def network_available() -> bool:
    """Online means the pinned baseline is reachable on GitHub, not merely TCP 443."""
    try:
        req = urllib.request.Request(BASELINE_URL, method="HEAD")
        with urllib.request.urlopen(req, timeout=3) as resp:
            return 200 <= resp.status < 400
    except Exception:
        return False


def detect_offline_snapshot(strict: bool = False) -> tuple[str, str] | None:
    """Return (manifest_path, sha256) when the controlled offline snapshot is usable."""
    if not OFFLINE_DIR.is_dir():
        return None
    if not SNAPSHOT_MANIFEST.is_file():
        msg = f"离线快照目录存在但缺少校验清单 {SNAPSHOT_MANIFEST} —— 哈希不符/缺失即 fail-fast，不静默降级"
        if strict:
            raise DoctorError(msg)
        print(f"[WARN] {msg}（自动选择暂不采用离线快照）")
        return None
    verify_offline_snapshot()
    return str(SNAPSHOT_MANIFEST), sha256_file(SNAPSHOT_MANIFEST)


def verify_offline_snapshot() -> None:
    """Check every entry in SHA256SUMS against the files on disk."""
    raw = SNAPSHOT_MANIFEST.read_text(encoding="utf-8", errors="replace")
    checked = 0
    for line in raw.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        parts = re.split(r"\s+", line, maxsplit=1)
        if len(parts) != 2 or not re.fullmatch(r"[0-9a-fA-F]{64}", parts[0]):
            raise DoctorError(f"{SNAPSHOT_MANIFEST} 存在非法行: {line!r}")
        rel = parts[1].lstrip("*").strip()
        target = (OFFLINE_DIR / rel).resolve()
        if OFFLINE_DIR.resolve() not in target.parents and target != OFFLINE_DIR.resolve():
            raise DoctorError(f"离线快照清单路径逃逸: {rel}")
        if not target.is_file():
            raise DoctorError(f"离线快照缺失文件: {rel}")
        actual = sha256_file(target)
        if actual.lower() != parts[0].lower():
            raise DoctorError(f"离线快照哈希不符: {rel} (expected {parts[0]}, got {actual})")
        checked += 1
    if checked == 0:
        raise DoctorError(f"{SNAPSHOT_MANIFEST} 没有任何校验条目")
    print(f"[OK] 离线快照 SHA256 校验通过 ({checked} 项)")


# ------------------------------------------------------------------ Windows


def _vswhere_install() -> Path:
    candidates: list[Path] = []
    for var in ("ProgramFiles(x86)", "ProgramFiles"):
        base = os.environ.get(var)
        if base:
            candidates.append(Path(base) / "Microsoft Visual Studio" / "Installer" / "vswhere.exe")
    candidates.append(Path(r"C:\Program Files (x86)\Microsoft Visual Studio\Installer\vswhere.exe"))
    for exe in candidates:
        if not exe.is_file():
            continue
        rc, out = run_text([
            str(exe), "-latest", "-products", "*",
            "-requires", "Microsoft.VisualStudio.Component.VC.Tools.x86.x64",
            "-property", "installationPath",
        ])
        if rc == 0:
            for line in out.splitlines():
                path = Path(line.strip())
                if path.is_dir():
                    return path
    raise DoctorError("vswhere 未找到含 VC x64 工具集的 Visual Studio 安装")


# Core Windows system directories VsDevCmd.bat (and its reg/where probes) rely on.
# A stripped-down agent shell PATH may drop System32; the child env below re-adds
# them without mutating the current process environment.
_WINDOWS_SYSTEM_SUBDIRS = ("System32", r"System32\Wbem")


def _normalize_windows_path(path: str, system_root: str) -> str:
    """Build a child PATH from the current one.

    Original entries keep their relative order and are kept verbatim; duplicates
    are dropped case-insensitively (Windows lookup is case-insensitive). Missing
    core system directories are prepended so system tools resolve even when the
    host shell PATH was stripped.
    """
    seen: set[str] = set()
    entries: list[str] = []
    for entry in path.split(";"):
        entry = entry.strip()
        if not entry:
            continue
        key = entry.rstrip("\\").lower()
        if key in seen:
            continue
        seen.add(key)
        entries.append(entry)
    system_root = system_root.rstrip("\\") or r"C:\Windows"
    # PureWindowsPath keeps backslash separators on POSIX CI hosts (Path would
    # produce forward slashes, breaking the Windows PATH being normalized).
    required = [str(PureWindowsPath(system_root) / sub)
                for sub in _WINDOWS_SYSTEM_SUBDIRS] + [system_root]
    missing = [d for d in required if d.rstrip("\\").lower() not in seen]
    return ";".join(missing + entries)


def _dev_env_subprocess_env() -> dict[str, str] | None:
    """Environment for the VsDevCmd child process.

    Returns a copied, PATH-normalized env on Windows; None on other platforms so
    the child inherits the parent environment unchanged. os.environ is never
    mutated.
    """
    if os.name != "nt":
        return None
    env = os.environ.copy()
    root_key = next((key for key in env if key.upper() == "SYSTEMROOT"), None)
    system_root = env[root_key] if root_key else r"C:\Windows"
    path_key = next((key for key in env if key.upper() == "PATH"), None)
    current_path = env.pop(path_key) if path_key else ""
    env["PATH"] = _normalize_windows_path(current_path, system_root)
    return env


def capture_dev_env(vs_install: Path) -> dict[str, str]:
    devcmd = vs_install / "Common7" / "Tools" / "VsDevCmd.bat"
    if not devcmd.is_file():
        raise DoctorError(f"找不到 {devcmd}")
    cmdline = f'call "{devcmd}" -arch=x64 -host_arch=x64 -no_logo && set'
    env = _dev_env_subprocess_env()
    rc, out = run_text(cmdline, shell=True, timeout=90, env=env)
    if rc != 0:
        raise DoctorError(f"加载 VsDevCmd.bat 失败 (rc={rc}): {out.strip()[-500:]}")
    delta: dict[str, str] = {}
    for line in out.splitlines():
        if not line or line.startswith("=") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        # Windows `set` 输出的键大小写随环境而异（本机 PATH，GitHub runner Path）；
        # 统一大写后再存，避免 "PATH" in delta 与 find_cl 因大小写失配误判。
        key = key.strip().upper()
        if _DEV_ENV_KEYS.match(key):
            delta[key] = value
    if "PATH" not in delta:
        raise DoctorError("VsDevCmd.bat 输出中未解析到 PATH")
    return delta


def find_cl(dev_env: dict[str, str], vs_install: Path) -> str:
    for entry in dev_env.get("PATH", "").split(";"):
        cand = Path(entry) / "cl.exe"
        if cand.is_file():
            return str(cand)
    msvc_root = vs_install / "VC" / "Tools" / "MSVC"
    if msvc_root.is_dir():
        for cand in sorted(msvc_root.glob("*/bin/Hostx64/x64/cl.exe"), reverse=True):
            return str(cand)
    raise DoctorError("VsDevCmd 环境中找不到 cl.exe (x64)")


def find_vs_tool(exe_rel: str, vs_install: Path) -> str:
    cand = vs_install / exe_rel
    if cand.is_file():
        return str(cand)
    # Fallback: search Common7/IDE/CommonExtensions/Microsoft/CMake/
    for found in (vs_install / "Common7" / "IDE" / "CommonExtensions" / "Microsoft" / "CMake").rglob(Path(exe_rel).name):
        if found.is_file():
            return str(found)
    raise DoctorError(f"VS 安装中找不到 {exe_rel}")


def detect_windows() -> dict[str, object]:
    vs_install = _vswhere_install()
    dev_env = capture_dev_env(vs_install)
    cmake = find_vs_tool("Common7/IDE/CommonExtensions/Microsoft/CMake/CMake/bin/cmake.exe", vs_install)
    ninja = find_vs_tool("Common7/IDE/CommonExtensions/Microsoft/CMake/Ninja/ninja.exe", vs_install)
    compiler = find_cl(dev_env, vs_install)
    # CI 在 bootstrap 步骤把固定在 baseline 的 VCPKG_ROOT 导出到 $GITHUB_ENV；
    # 优先尊重显式 VCPKG_ROOT，只有在未设置时才回落 VS 自带 vcpkg。
    env_root = os.environ.get("VCPKG_ROOT", "").strip()
    vcpkg_root = Path(env_root) if env_root else vs_install / "VC" / "vcpkg"
    if not (vcpkg_root / "vcpkg.exe").is_file():
        raise DoctorError(f"vcpkg 不存在: {vcpkg_root}")
    return {
        "vs_install": str(vs_install),
        "cmake": cmake,
        "ninja": ninja,
        "compiler": compiler,
        "vcpkg_root": str(vcpkg_root),
        "dev_env": dev_env,
    }


# ------------------------------------------------------------------ Linux


def detect_linux() -> dict[str, object]:
    cxx_env = os.environ.get("CXX")
    compilers = [cxx_env] if cxx_env else ["g++-13", "g++", "clang++-18", "clang++"]
    compiler = next((shutil.which(c) for c in compilers if c and shutil.which(c)), None)
    if not compiler:
        raise DoctorError("找不到 C++ 编译器 (g++-13 / g++ / clang++)")
    cc_env = os.environ.get("CC")
    cc = shutil.which(cc_env) if cc_env else None
    if not cc:
        cc = shutil.which("gcc-13") or shutil.which("gcc") or shutil.which("clang")
    cmake = shutil.which("cmake")
    ninja = shutil.which("ninja") or shutil.which("ninja-build")
    if not cmake or not ninja:
        raise DoctorError(f"缺少 cmake 或 ninja: cmake={cmake} ninja={ninja}")

    vcpkg_root: Path | None = None
    for cand in (
        os.environ.get("VCPKG_ROOT"),
        os.environ.get("RUNNER_TEMP") and str(Path(os.environ["RUNNER_TEMP"]) / "vcpkg"),
        "/opt/vcpkg",
        str(Path.home() / "vcpkg"),
    ):
        if cand and (Path(cand) / "scripts" / "buildsystems" / "vcpkg.cmake").is_file():
            vcpkg_root = Path(cand).resolve()
            break
    if vcpkg_root is None:
        exe = shutil.which("vcpkg")
        if exe:
            cand = Path(exe).resolve().parent.parent
            if (cand / "scripts" / "buildsystems" / "vcpkg.cmake").is_file():
                vcpkg_root = cand
    if vcpkg_root is None:
        raise DoctorError("找不到 vcpkg (VCPKG_ROOT / $RUNNER_TEMP/vcpkg / /opt/vcpkg / PATH)")
    return {
        "cmake": str(Path(cmake).resolve()),
        "ninja": str(Path(ninja).resolve()),
        "compiler": str(Path(compiler).resolve()),
        "cc": str(Path(cc).resolve()) if cc else "",
        "vcpkg_root": str(vcpkg_root),
        "dev_env": {},
    }


def vcpkg_version(vcpkg_root: Path) -> str:
    exe = vcpkg_root / ("vcpkg.exe" if os.name == "nt" else "vcpkg")
    if not exe.is_file():
        raise DoctorError(f"找不到 vcpkg 可执行文件: {exe}")
    env = os.environ.copy()
    env["VCPKG_ROOT"] = str(vcpkg_root)
    rc, out = run_text([str(exe), "version"], env=env, timeout=30, encoding="utf-8")
    if rc != 0:
        raise DoctorError(f"vcpkg version 失败: {out.strip()[-300:]}")
    first = out.strip().splitlines()[0] if out.strip() else ""
    match = re.search(r"version\s+(\S+)", first)
    return match.group(1) if match else first.strip()


def create_online_manifest_dir(cache: Path, source_manifest: Path) -> Path:
    """Copy ONLY vcpkg.json to a shared dir so adjacent vcpkg-configuration.json is bypassed.

    Single manifest source is preserved byte-for-byte; only the lookup directory
    changes so online uses the pinned GitHub builtin registry.
    """
    target = cache / "manifest-online"
    target.mkdir(parents=True, exist_ok=True)
    dest = target / "vcpkg.json"
    content = source_manifest.read_bytes()
    if not dest.is_file() or dest.read_bytes() != content:
        dest.write_bytes(content)
    stale = target / "vcpkg-configuration.json"
    if stale.exists():
        stale.unlink()
    return target


_EXTRACT_STAMP = ".aqb-extract-verified.json"
_EXTRACT_MANIFEST = ".aqb-extract-manifest.sha256"


def _dir_signature(root: Path) -> list[int]:
    """Cheap metadata signature; any added/removed/resized/mtime-changed file alters it."""
    count = total_size = max_mtime = 0
    for p in root.rglob("*"):
        if p.is_file() and p.name not in (_EXTRACT_STAMP, _EXTRACT_MANIFEST):
            st = p.stat()
            count += 1
            total_size += st.st_size
            max_mtime = max(max_mtime, st.st_mtime_ns)
    return [count, total_size, max_mtime]


def _write_extract_manifest(root: Path) -> str:
    lines = []
    for p in sorted(root.rglob("*"), key=lambda x: x.as_posix()):
        if p.is_file() and p.name not in (_EXTRACT_STAMP, _EXTRACT_MANIFEST):
            lines.append(f"{sha256_file(p)}  {p.relative_to(root).as_posix()}")
    manifest = root / _EXTRACT_MANIFEST
    manifest.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    return sha256_file(manifest)


def _write_extract_stamp(root: Path, archive_hash: str, manifest_hash: str) -> None:
    stamp = root / _EXTRACT_STAMP
    stamp.write_text(json.dumps({
        "archive_sha256": archive_hash,
        "manifest_sha256": manifest_hash,
        "signature": _dir_signature(root),
    }, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")


def _verify_extract_manifest(root: Path, expected_digest: str) -> bool:
    """Verify every extracted file's SHA256 and that no extra file was injected."""
    manifest = root / _EXTRACT_MANIFEST
    if not expected_digest or not manifest.is_file() or sha256_file(manifest) != expected_digest:
        return False
    root_resolved = root.resolve()
    expected_rels: set[str] = set()
    for line in manifest.read_text(encoding="utf-8").splitlines():
        if not line:
            continue
        digest, rel = line.split("  ", 1)
        expected_rels.add(rel)
        target = (root / rel).resolve()
        if root_resolved not in target.parents or not target.is_file() or sha256_file(target) != digest:
            return False
    actual_rels = {
        p.relative_to(root).as_posix()
        for p in root.rglob("*")
        if p.is_file() and p.name not in (_EXTRACT_STAMP, _EXTRACT_MANIFEST)
    }
    return actual_rels == expected_rels


def _cache_is_verified(archive: Path, root: Path, *, refresh_stamp: bool = False) -> bool:
    """Verify extracted cache against the archive hash and full per-file SHA256 manifest."""
    if not archive.is_file() or not root.is_dir():
        return False
    stamp = root / _EXTRACT_STAMP
    if not stamp.is_file():
        return False
    try:
        data = json.loads(stamp.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    archive_hash = sha256_file(archive)
    if data.get("archive_sha256") != archive_hash:
        return False
    manifest_hash = str(data.get("manifest_sha256", ""))
    if not _verify_extract_manifest(root, manifest_hash):
        return False
    if refresh_stamp and data.get("signature") != _dir_signature(root):
        _write_extract_stamp(root, archive_hash, manifest_hash)
    return True


def _verified_extract(archive: Path, root: Path, extract_parent: Path, *,
                      force: bool = False) -> None:
    """Atomically (re-)extract an archive into a restricted per-machine cache."""
    import tarfile

    archive_hash = sha256_file(archive)
    if not force and _cache_is_verified(archive, root, refresh_stamp=True):
        return
    if root.exists():
        shutil.rmtree(root)
    root.mkdir(parents=True, exist_ok=True, mode=0o700)
    extract_parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    with tarfile.open(archive, "r:gz") as tar:
        tar.extractall(extract_parent, filter="data")
    manifest_hash = _write_extract_manifest(root)
    _write_extract_stamp(root, archive_hash, manifest_hash)
    if os.name != "nt":
        os.chmod(root, 0o700)


def create_offline_manifest_dir(cache: Path, source_manifest: Path) -> Path:
    """Materialize the offline registry config in per-machine shared cache.

    The repository stores registry metadata as a single tarball (no thousands of
    expanded portfiles in git), and vcpkg.json stays byte-for-byte identical to
    the single manifest source.
    """
    target = cache / "manifest-offline"
    target.mkdir(parents=True, exist_ok=True, mode=0o700)
    manifest_dest = target / "vcpkg.json"
    manifest_content = source_manifest.read_bytes()
    if not manifest_dest.is_file() or manifest_dest.read_bytes() != manifest_content:
        manifest_dest.write_bytes(manifest_content)

    registry_cache = cache / "registry-989f0631"
    need_extract = not (registry_cache / "versions" / "baseline.json").is_file()
    if need_extract and registry_cache.exists():
        shutil.rmtree(registry_cache)
    if need_extract or not _cache_is_verified(REGISTRY_ARCHIVE, registry_cache):
        if not REGISTRY_ARCHIVE.is_file():
            raise DoctorError(f"离线 registry 归档缺失: {REGISTRY_ARCHIVE}")
        _verified_extract(REGISTRY_ARCHIVE, registry_cache, registry_cache, force=need_extract)

    template = VCPKG_CONFIGURATION_TEMPLATE.read_text(encoding="utf-8")
    rendered = (template
                .replace("<REGISTRY_CACHE>", registry_cache.as_posix())
                .replace("<OVERLAY_PORTS>", (OFFLINE_DIR / "overlay-ports").as_posix()))
    config_dest = target / "vcpkg-configuration.json"
    if not config_dest.is_file() or config_dest.read_text(encoding="utf-8") != rendered:
        config_dest.write_text(rendered, encoding="utf-8", newline="\n")
    return target


def materialize_prebuilt(cache: Path, triplet: str) -> Path:
    """Extract the verified prebuilt dependency archive once into per-machine cache."""
    prefix = cache / "prebuilt" / triplet
    extract_parent = cache / "prebuilt"
    marker = prefix / "bin" / ("spdlog.dll" if triplet == "x64-windows" else "libspdlog.so")
    need_extract = not marker.is_file()
    if need_extract and prefix.exists():
        shutil.rmtree(prefix)
    if need_extract or not _cache_is_verified(PREBUILT_ARCHIVE, prefix):
        if not PREBUILT_ARCHIVE.is_file():
            raise DoctorError(f"离线预编译依赖归档缺失: {PREBUILT_ARCHIVE}")
        _verified_extract(PREBUILT_ARCHIVE, prefix, extract_parent, force=need_extract)
    return prefix


# ------------------------------------------------------------------ main


def default_preset() -> str:
    return "windows-msvc" if os.name == "nt" else "linux-release"


def validate_preset(preset: str) -> str:
    """Reject path traversal and presets absent from CMakePresets.json."""
    if not preset or preset in (".", "..") or "/" in preset or "\\" in preset or ".." in preset:
        raise DoctorError(f"非法 preset: {preset!r}")
    presets_file = CPP_DIR / "CMakePresets.json"
    try:
        names = {str(p["name"]) for p in
                 json.loads(presets_file.read_text(encoding="utf-8")).get("configurePresets", [])}
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise DoctorError(f"无法读取 CMakePresets.json: {exc}") from exc
    if preset not in names:
        raise DoctorError(f"未知 preset: {preset!r} (允许: {', '.join(sorted(names))})")
    return preset


def validate_triplet(triplet: str) -> str:
    if not re.fullmatch(r"[A-Za-z0-9_-]+", triplet):
        raise DoctorError(f"非法 triplet: {triplet!r}")
    return triplet


def triplet_for(preset: str) -> str:
    if preset.startswith("windows"):
        return "x64-windows"
    return "x64-linux"


def build_env(args: argparse.Namespace) -> dict[str, object]:
    baseline = read_baseline()
    os_name = "windows" if os.name == "nt" else "linux"
    preset = validate_preset(args.preset or default_preset())
    triplet = validate_triplet(args.triplet or triplet_for(preset))
    detected = detect_windows() if os_name == "windows" else detect_linux()
    vcpkg_root = Path(str(detected["vcpkg_root"]))
    toolchain_file = vcpkg_root / "scripts" / "buildsystems" / "vcpkg.cmake"
    if not toolchain_file.is_file():
        raise DoctorError(f"vcpkg toolchain 文件不存在: {toolchain_file}")
    version = vcpkg_version(vcpkg_root)

    if args.online and args.offline:
        raise DoctorError("--offline 与 --online 互斥")
    snapshot = None if args.online else detect_offline_snapshot(strict=args.offline)
    if args.online:
        dependency_source = "online"
    elif args.offline:
        if snapshot is None:
            raise DoctorError("指定 --offline 但受控离线快照不存在或校验失败")
        dependency_source = "offline"
    else:
        if network_available():
            dependency_source = "online"
        elif snapshot is not None:
            dependency_source = "offline"
        else:
            raise DoctorError("GitHub baseline 不可达且受控离线快照缺失/未就绪 —— 无法继续")

    cache = shared_cache_root()
    # vcpkg 要求 VCPKG_DEFAULT_BINARY_CACHE 指向已存在的目录，在线 manifest install
    # 首次在干净机器上运行时不会有任何离线解压步骤替我们建好它。
    binary_cache = cache / "vcpkg-binary-cache"
    binary_cache.mkdir(parents=True, exist_ok=True)
    build_root = (CPP_DIR / "build").resolve()
    build_dir = (build_root / preset).resolve()
    if build_root not in build_dir.parents:
        raise DoctorError(f"构建目录越出 src-cpp/build 边界: {build_dir}")
    # Linux vcpkg  installs shared libraries into <triplet>/lib and does not create bin/.
    installed_bin = (build_dir / "vcpkg_installed" / triplet /
                     ("lib" if os_name == "linux" else "bin"))
    prebuilt_deps = (dependency_source == "offline" and os_name == "windows"
                     and triplet == "x64-windows" and PREBUILT_ARCHIVE.is_file())
    if prebuilt_deps:
        prebuilt_prefix = materialize_prebuilt(cache, triplet)
        installed_bin = prebuilt_prefix / "bin"
    else:
        prebuilt_prefix = None
    exe = build_dir / ("auto-qb.exe" if os_name == "windows" else "auto-qb")
    env_path = build_dir / "env.json"

    if dependency_source == "offline":
        registry_source = "local-snapshot"
        snapshot_sha256 = snapshot[1] if snapshot else ""
        manifest_dir = create_offline_manifest_dir(cache, VCPKG_JSON)
        vcpkg_configuration = manifest_dir / "vcpkg-configuration.json"
        downloads_dir = OFFLINE_DIR / "downloads"
    else:
        registry_source = "github"
        snapshot_sha256 = ""
        manifest_dir = create_online_manifest_dir(cache, VCPKG_JSON)
        vcpkg_configuration = None
        downloads_dir = None

    return {
        "os": os_name,
        "preset": preset,
        "triplet": triplet,
        "cmake": str(detected["cmake"]),
        "ninja": str(detected["ninja"]),
        "vcpkg_root": str(vcpkg_root),
        "toolchain_file": str(toolchain_file),
        "compiler": str(detected["compiler"]),
        "cc": str(detected.get("cc", "")),
        "vcpkg_version": version,
        "baseline": baseline,
        "dependency_source": dependency_source,
        "registry_source": registry_source,
        "installed_bin": str(installed_bin),
        "prebuilt_deps": prebuilt_deps,
        "prebuilt_prefix": str(prebuilt_prefix) if prebuilt_prefix else "",
        "build_dir": str(build_dir),
        "exe": str(exe),
        "snapshot_sha256": snapshot_sha256,
        "snapshot_manifest": snapshot[0] if snapshot else "",
        "manifest_dir": str(manifest_dir),
        "vcpkg_configuration": str(vcpkg_configuration) if vcpkg_configuration else "",
        "downloads_dir": str(downloads_dir) if downloads_dir and downloads_dir.is_dir() else "",
        "binary_cache": str(binary_cache),
        "config_file": str(env_path),
        "dev_env": detected["dev_env"],
    }


def print_summary(env: dict[str, object]) -> None:
    print(f"[cpp.doctor] os={env['os']} preset={env['preset']} triplet={env['triplet']}")
    print(f"  cmake       : {env['cmake']}")
    print(f"  ninja       : {env['ninja']}")
    print(f"  compiler    : {env['compiler']}")
    print(f"  vcpkg root  : {env['vcpkg_root']} ({env['vcpkg_version']})")
    print(f"  toolchain   : {env['toolchain_file']}")
    print(f"  baseline    : {env['baseline']}")
    print(f"  deps        : {env['dependency_source']} / registry={env['registry_source']}")
    print(f"  snapshot    : {env['snapshot_sha256'] or '(online)'}")
    print(f"  build_dir   : {env['build_dir']}")
    print(f"  installed_bin: {env['installed_bin']}")
    if env.get("prebuilt_deps"):
        print(f"  prebuilt    : true ({env['prebuilt_prefix']})")
    print(f"  exe         : {env['exe']}")
    print(f"  env.json    : {env['config_file']}")


def check_env(preset: str) -> int:
    try:
        validate_preset(preset)
    except DoctorError as exc:
        print(f"[FAIL] 环境指纹校验失败: {exc}")
        return 1
    path = (CPP_DIR / "build" / preset / "env.json").resolve()
    if not path.is_file():
        print(f"[FAIL] 环境指纹不存在: {path} —— 先运行 cpp.doctor")
        return 1
    try:
        env = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        print(f"[FAIL] 环境指纹无法解析: {path}: {exc}")
        return 1
    missing = [k for k in REQUIRED_KEYS if k not in env]
    if missing:
        print(f"[FAIL] 环境指纹缺少契约键: {', '.join(missing)}")
        return 1
    problems: list[str] = []
    if env["baseline"] != EXPECTED_BASELINE:
        problems.append(f"baseline 漂移: {env['baseline']}")
    if env["dependency_source"] not in ("online", "offline") or env["registry_source"] not in ("github", "local-snapshot"):
        problems.append("dependency_source / registry_source 取值非法")
    if (env["dependency_source"] == "offline") != (env["registry_source"] == "local-snapshot"):
        problems.append("dependency_source 与 registry_source 不一致")
    for key in ("cmake", "ninja", "vcpkg_root", "toolchain_file", "compiler"):
        if not Path(str(env[key])).exists():
            problems.append(f"{key} 路径不存在: {env[key]}")
    if env["dependency_source"] == "offline":
        try:
            verify_offline_snapshot()
        except DoctorError as exc:
            problems.append(str(exc))
        if not env.get("snapshot_sha256"):
            problems.append("离线模式缺少 snapshot_sha256")
        elif env.get("snapshot_manifest") and Path(str(env["snapshot_manifest"])).is_file():
            actual = sha256_file(Path(str(env["snapshot_manifest"])))
            if actual != env["snapshot_sha256"]:
                problems.append(f"离线快照清单哈希不符: {actual} != {env['snapshot_sha256']}")
        if not env.get("vcpkg_configuration") or not Path(str(env["vcpkg_configuration"])).is_file():
            problems.append("离线模式缺少生成的 vcpkg-configuration.json")
        if env.get("prebuilt_deps"):
            prefix = Path(str(env.get("prebuilt_prefix", "")))
            marker = prefix / "bin" / "spdlog.dll"
            if not marker.is_file():
                problems.append(f"预编译依赖树不完整（缺少 {marker}）")
            elif PREBUILT_ARCHIVE.is_file() and not _cache_is_verified(PREBUILT_ARCHIVE, prefix):
                problems.append(f"预编译依赖缓存与归档校验不符: {prefix}（请重跑 cpp.doctor 重新解压）")
            if not Path(str(env["installed_bin"])).is_dir():
                problems.append(f"预编译依赖 DLL 目录不存在: {env['installed_bin']}")
    if problems:
        print(f"[FAIL] 环境指纹校验失败 ({path}):")
        for problem in problems:
            print(f" - {problem}")
        return 1
    print(f"[OK] 环境指纹有效: {path} ({env['os']}/{env['preset']}, {env['dependency_source']}, {env['vcpkg_version']})")
    return 0


def main(argv: list[str] | None = None) -> int:
    configure_stdio()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--preset", default=default_preset(), help="CMake preset name (default: OS-specific)")
    parser.add_argument("--triplet", default="", help="vcpkg triplet (default: x64-windows / x64-linux)")
    parser.add_argument("--offline", action="store_true", help="Force controlled offline snapshot")
    parser.add_argument("--online", action="store_true", help="Force pinned GitHub registry")
    parser.add_argument("--check", action="store_true", help="Only validate existing env.json, do not write")
    args = parser.parse_args(argv)
    try:
        if args.check:
            return check_env(args.preset)
        env = build_env(args)
        target = Path(str(env["config_file"]))
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(env, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print_summary(env)
        return 0
    except DoctorError as exc:
        print(f"[FAIL] cpp.doctor: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
