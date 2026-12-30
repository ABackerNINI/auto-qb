#!/usr/bin/env python3
"""gtm-cpp 构建入口: VS 发现 -> vcvars64 环境 -> CMake(Ninja) 配置 / 构建 / CTest。

只用本机已有的东西, 不联网、不装任何软件: CMake 与 Ninja 优先取 VS 安装自带的, 没有再退回 PATH。
生成器固定 Ninja, 工具链固定 x64 本机(vcvars64)。Python3_EXECUTABLE 固定传当前解释器,
免得 CMake 在 PATH 上挑到别的 Python(本机 PATH 上的是 msys64 的)。

用法:
  python scripts/build.py                 # 配置 + 构建(release), 产物在 build/release/bin/
  python scripts/build.py --test          # 构建后再跑 CTest
  python scripts/build.py --config relwithdebinfo  # /Zi + /DEBUG(静态 CRT 仍为 /MT), 供 OpenCppCoverage 采集
  python scripts/build.py --config debug  # 调试构建, 产物在 build/debug/bin/
  python scripts/build.py --clean         # 先删掉该配置的构建目录(必须是 CMake 构建目录)

退出码: 0 成功; 1 配置/构建/测试失败或环境不满足; 2 命令行用法错误。
"""
from __future__ import annotations

import argparse
import locale
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path, PureWindowsPath

DEFAULT_ROOT = Path(__file__).resolve().parents[1]
MIN_CMAKE_VERSION = (3, 27)
VS_BUNDLED = Path("Common7/IDE/CommonExtensions/Microsoft/CMake")
VCVARS64 = Path("VC/Auxiliary/Build/vcvars64.bat")
BUILD_TYPES = {"release": "Release", "relwithdebinfo": "RelWithDebInfo", "debug": "Debug"}
CLEAN_ATTEMPTS = 3


class BuildError(Exception):
    """环境不满足或某个步骤失败。"""


def find_vs() -> Path | None:
    """返回 VS 安装根(含 VC/Auxiliary/Build/vcvars64.bat); 找不到返回 None。"""
    def usable(path: Path) -> bool:
        return (path / VCVARS64).is_file()

    # 1) 已经在 VS 开发者命令行里
    env = os.environ.get("VSINSTALLDIR", "").strip().rstrip("\\")
    if env and usable(Path(env)):
        return Path(env)
    # 2) vswhere
    vswhere = (Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)"))
               / "Microsoft Visual Studio" / "Installer" / "vswhere.exe")
    if vswhere.is_file():
        result = subprocess.run(
            [str(vswhere), "-latest", "-products", "*",
             "-requires", "Microsoft.VisualStudio.Component.VC.Tools.x86.x64",
             "-property", "installationPath"],
            capture_output=True, text=True, errors="replace", timeout=120, check=False)
        first = result.stdout.strip().splitlines()[0].strip() if result.stdout.strip() else ""
        if result.returncode == 0 and first and usable(Path(first)):
            return Path(first)
    # 3) 常见安装路径兜底
    for base in (os.environ.get("ProgramFiles"), os.environ.get("ProgramFiles(x86)")):
        if not base:
            continue
        for year in ("2022", "2019"):
            for edition in ("Community", "Professional", "Enterprise", "BuildTools"):
                candidate = Path(base) / "Microsoft Visual Studio" / year / edition
                if usable(candidate):
                    return candidate
    return None


# Core Windows system directories vcvars64.bat (and its reg/where probes) rely on.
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
    """Environment for the vcvars64 child process.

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


def capture_dev_env(vcvars: Path) -> dict[str, str]:
    """跑 `call vcvars64.bat && set`, 把整套环境变量原样取回来。

    不能加 -no_logo: vcvars64.bat(VS 17.8)不认这个开关, 会静默退出、什么都不初始化。
    """
    command = f'call "{vcvars}" >nul && set'
    env = _dev_env_subprocess_env()
    result = subprocess.run(command, shell=True, capture_output=True, timeout=600,
                            check=False, env=env)
    text = result.stdout.decode(locale.getpreferredencoding(False), errors="replace")
    env: dict[str, str] = {}
    for line in text.splitlines():
        if line.startswith("="):  # 形如 =C:=C:\dir 的隐式变量
            continue
        key, sep, value = line.partition("=")
        if sep and key:
            env[key] = value
    if "VCINSTALLDIR" not in env:
        stderr = result.stderr.decode(locale.getpreferredencoding(False), errors="replace").strip()
        raise BuildError(f"vcvars64 初始化失败: {vcvars}\n{stderr}")
    return env


def build_environment(vs: Path | None) -> dict[str, str]:
    """CMake/Ninja/cl 运行所需的环境。已经在 VS 开发者环境里就原样用。"""
    if os.environ.get("VCINSTALLDIR"):
        return dict(os.environ)
    if vs is None:
        raise BuildError("找不到 Visual Studio 2022(需要带 C++ 工具组件的安装; 它自带 CMake 3.27+ 与 Ninja)。")
    return capture_dev_env(vs / VCVARS64)


def _find_tool(vs: Path | None, bundled: Path, name: str, env: dict[str, str]) -> Path:
    if vs is not None:
        candidate = vs / VS_BUNDLED / bundled
        if candidate.is_file():
            return candidate
    found = shutil.which(name, path=env.get("PATH"))
    if found:
        return Path(found)
    raise BuildError(f"找不到 {name}: VS 安装里没有自带的, PATH 上也没有。")


def find_tools(vs: Path | None, env: dict[str, str]) -> tuple[Path, Path]:
    """返回 (cmake, ninja)。VS 自带的优先, 其次是(开发者环境的)PATH。"""
    cmake = _find_tool(vs, Path("CMake/bin/cmake.exe"), "cmake", env)
    ninja = _find_tool(vs, Path("Ninja/ninja.exe"), "ninja", env)
    version = subprocess.run([str(cmake), "--version"], capture_output=True, text=True,
                             errors="replace", timeout=120, check=False).stdout
    match = re.search(r"cmake version (\d+)\.(\d+)", version)
    found_version = (int(match.group(1)), int(match.group(2))) if match else (0, 0)
    if found_version < MIN_CMAKE_VERSION:
        raise BuildError(f"CMake 太旧: {cmake} 报 {version.strip()[:40]}, "
                         f"需要 >= {'.'.join(map(str, MIN_CMAKE_VERSION))}")
    return cmake, ninja


def run(step: str, cmd: list[str], env: dict[str, str], cwd: Path | None = None) -> None:
    print(f"[{step}] $ {' '.join(cmd)}", flush=True)
    code = subprocess.run(cmd, env=env, cwd=str(cwd) if cwd else None, check=False).returncode
    if code != 0:
        raise BuildError(f"{step} 失败(退出码 {code})")


def build_dir_for(root: Path, config: str, explicit: Path | None) -> Path:
    build_dir = (explicit if explicit is not None else root / "build" / config).resolve()
    root = root.resolve()
    if build_dir == root or build_dir in root.parents:
        raise BuildError(f"构建目录不能是源码根本身或它的上级: {build_dir}")
    for part in ("src", "vendor", "bin", "scripts", "tests", "cmake"):
        if (root / part) in build_dir.parents or build_dir == root / part:
            raise BuildError(f"构建目录不能落在 {part}/ 里: {build_dir}")
    return build_dir


def clean(build_dir: Path) -> None:
    """只删 CMake 构建目录(以 CMakeCache.txt 为凭), 其它目录不碰。

    Windows 上刚写出的 exe 可能正被杀毒/索引器短暂占用, 删除会报 PermissionError; 有限次重试后再失败才报错。
    """
    if not build_dir.exists():
        return
    if not (build_dir / "CMakeCache.txt").is_file():
        raise BuildError(f"拒绝删除: {build_dir} 不是 CMake 构建目录(没有 CMakeCache.txt)")
    for attempt in range(1, CLEAN_ATTEMPTS + 1):
        if not build_dir.exists():  # 上一次重试已经删光
            break
        try:
            shutil.rmtree(build_dir)
            break
        except OSError as exc:
            if attempt == CLEAN_ATTEMPTS:
                raise BuildError(f"删除构建目录失败({attempt} 次): {build_dir}: {exc}") from exc
            print(f"[clean] {build_dir} 被占用, {attempt}/{CLEAN_ATTEMPTS} 次失败, 重试", flush=True)
            time.sleep(1.0)
    print(f"[clean] removed {build_dir}", flush=True)


def build(args: argparse.Namespace) -> Path:
    """配置 + 构建, 返回构建目录。"""
    root: Path = args.source_root.resolve()
    if not (root / "CMakeLists.txt").is_file():
        raise BuildError(f"不是 gtm-cpp 源码根(没有 CMakeLists.txt): {root}")
    build_dir = build_dir_for(root, args.config, args.build_dir)
    if args.clean:
        clean(build_dir)

    started = time.perf_counter()
    vs = find_vs()
    env = build_environment(vs)
    cmake, ninja = find_tools(vs, env)
    parallel = args.parallel if args.parallel and args.parallel > 0 else (os.cpu_count() or 2)
    print(f"gtm-cpp: config={args.config} build_dir={build_dir} parallel={parallel}", flush=True)
    print(f"gtm-cpp: cmake={cmake} ninja={ninja}", flush=True)

    run("configure", [
        str(cmake), "-S", str(root), "-B", str(build_dir), "-G", "Ninja",
        f"-DCMAKE_MAKE_PROGRAM={ninja}",
        f"-DCMAKE_BUILD_TYPE={BUILD_TYPES[args.config]}",
        f"-DPython3_EXECUTABLE={sys.executable}",
    ], env)
    run("build", [str(cmake), "--build", str(build_dir), "--parallel", str(parallel)], env)
    if args.test:
        ctest = cmake.with_name("ctest.exe" if os.name == "nt" else "ctest")
        if not ctest.is_file():
            raise BuildError(f"找不到 ctest(应与 cmake 同目录): {ctest}")
        run("test", [str(ctest), "--test-dir", str(build_dir), "--output-on-failure"], env)
    print(f"gtm-cpp: ok ({args.config}, {time.perf_counter() - started:.1f}s) -> {build_dir / 'bin'}",
          flush=True)
    return build_dir


def parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="build.py", description="gtm-cpp 构建: 配置 + 构建 (+CTest)")
    p.add_argument("--config", choices=sorted(BUILD_TYPES), default="release")
    p.add_argument("--parallel", type=int, default=0, help="并行度(默认: CPU 数)")
    p.add_argument("--test", action="store_true", help="构建后跑 CTest")
    p.add_argument("--clean", action="store_true", help="先删掉该配置的构建目录")
    p.add_argument("--source-root", type=Path, default=DEFAULT_ROOT)
    p.add_argument("--build-dir", type=Path, default=None, help="默认 <源码根>/build/<config>")
    return p


def main(argv: list[str] | None = None) -> int:
    args = parser().parse_args(argv)
    try:
        build(args)
    except (BuildError, OSError, subprocess.SubprocessError) as exc:
        print(f"[error] build: {exc}", file=sys.stderr, flush=True)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
