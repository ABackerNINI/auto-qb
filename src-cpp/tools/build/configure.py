#!/usr/bin/env python3
"""Run cpp.doctor then `cmake --preset <preset>` with the discovered toolchain.

Users never set VCPKG_ROOT / PATH / CC / CXX by hand: every required variable is
injected from src-cpp/build/<preset>/env.json produced by doctor.py.
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import doctor  # noqa: E402

CPP_DIR = doctor.CPP_DIR


def injected_env(env: dict[str, object]) -> dict[str, str]:
    child = os.environ.copy()
    dev_env = env.get("dev_env") or {}
    if env["os"] == "windows":
        for key, value in dev_env.items():
            if key.upper() == "PATH":
                continue
            child[key] = str(value)
        path_parts = [str(value) for key, value in dev_env.items() if key.upper() == "PATH"]
        for candidate in (env.get("cmake"), env.get("ninja")):
            if candidate:
                folder = str(Path(str(candidate)).parent)
                if folder not in path_parts:
                    path_parts.insert(0, folder)
        child["PATH"] = os.pathsep.join(path_parts)
    else:
        if env.get("cc"):
            child["CC"] = str(env["cc"])
        if env.get("compiler"):
            child["CXX"] = str(env["compiler"])
        for name in ("cmake", "ninja"):
            folder = str(Path(str(env[name])).parent)
            cur = child.get("PATH", "")
            if folder not in cur.split(os.pathsep):
                child["PATH"] = folder + os.pathsep + cur if cur else folder

    child["VCPKG_ROOT"] = str(env["vcpkg_root"])
    child["VCPKG_MANIFEST_DIR"] = str(env["manifest_dir"])
    child["VCPKG_DEFAULT_BINARY_CACHE"] = str(env["binary_cache"])
    # 子进程 Python 脚本同样可能打印中文路径/异常；避免继承宿主 cp1252 控制台编码。
    child["PYTHONIOENCODING"] = "utf-8"
    # 离线分支禁止 vcpkg 再去 GitHub 下载 cmake/7z 等工具：直接使用 doctor
    # 探测到的 VS CMake 4.3.1 + Ninja。在线分支(CI)仍由 vcpkg 自行管理工具。
    if env["dependency_source"] == "offline":
        child["VCPKG_FORCE_SYSTEM_BINARIES"] = "1"
        if env.get("downloads_dir"):
            child["VCPKG_DOWNLOADS"] = str(env["downloads_dir"])
        if not env.get("vcpkg_configuration"):
            raise doctor.DoctorError(
                "离线模式缺少生成的 vcpkg-configuration.json —— 拒绝退回未钉版本的 registry"
            )
    else:
        child.pop("VCPKG_DOWNLOADS", None)
    return child


def cleanup_stale_parts(env: dict[str, object], started_at: float) -> None:
    """Remove only *.part files created by this failed configure run in the offline downloads dir."""
    downloads = env.get("downloads_dir")
    if not downloads:
        return
    root = Path(str(downloads))
    if not root.is_dir():
        return
    for part in root.glob("*.part"):
        try:
            if part.stat().st_mtime >= started_at - 1:
                part.unlink()
                print(f"[cpp.configure] 清理本次失败下载残留: {part.name}")
        except OSError:
            pass


def cmake_configure(env: dict[str, object], extra: list[str]) -> int:
    cmd = [str(env["cmake"]), "--preset", str(env["preset"]),
           f"-DCMAKE_MAKE_PROGRAM={env['ninja']}"]
    if env["os"] == "windows":
        # 让 CMake 把运行期 DLL 拷到主程序与每个测试 exe 旁边，免手工 PATH 与系统弹窗。
        cmd += [f"-DAUTO_QB_RUNTIME_DLL_DIR={env['installed_bin']}"]
    if env["os"] == "windows" and env.get("prebuilt_deps"):
        # 离线 Windows 无 vcpkg 工具归档：关闭 manifest 模式，直接命中预编译依赖树。
        cmd += ["-DVCPKG_MANIFEST_MODE=OFF", f"-DCMAKE_PREFIX_PATH={env['prebuilt_prefix']}"]
        cmd += ["-U", "CMAKE_TOOLCHAIN_FILE"]
        cache = Path(str(env["build_dir"])) / "CMakeCache.txt"
        if cache.is_file() and "Z_VCPKG_CHECK_MANIFEST_MODE:INTERNAL=ON" in cache.read_text(
                encoding="utf-8", errors="replace"):
            cmd += ["-U", "Z_VCPKG_CHECK_MANIFEST_MODE"]
    else:
        # 从离线预编译切回在线时，清掉缓存里的 VCPKG_MANIFEST_MODE=OFF，并显式
        # 给定 FILEPATH 类型的 toolchain（preset 的 UNINITIALIZED 缓存项不会被 CMake 重新加载）。
        cmd += [f"-DCMAKE_TOOLCHAIN_FILE={env['toolchain_file']}",
                "-U", "VCPKG_MANIFEST_MODE", "-U", "CMAKE_PREFIX_PATH"]
    cmd += extra
    print(f"[cpp.configure] $ {' '.join(cmd)}", flush=True)
    print(f"[cpp.configure] VCPKG_ROOT={env['vcpkg_root']} manifest_dir={env['manifest_dir']}", flush=True)
    print(f"[cpp.configure] deps={env['dependency_source']} registry={env['registry_source']}", flush=True)
    proc = subprocess.run(cmd, cwd=str(CPP_DIR), env=injected_env(env), check=False)
    if proc.returncode != 0:
        print(f"[FAIL] cmake --preset {env['preset']} 失败 (rc={proc.returncode})", file=sys.stderr)
    return proc.returncode


def main(argv: list[str] | None = None) -> int:
    doctor.configure_stdio()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--preset", default=doctor.default_preset())
    parser.add_argument("--offline", action="store_true")
    parser.add_argument("--online", action="store_true")
    parser.add_argument("--skip-doctor", action="store_true", help="Reuse an already-validated env.json")
    parser.add_argument("--cmake-arg", action="append", default=[], help="Extra cmake argument (repeatable)")
    parser.add_argument("remainder", nargs=argparse.REMAINDER, help="Extra cmake args after --")
    args = parser.parse_args(argv)
    extra = list(args.cmake_arg)
    if args.remainder:
        if args.remainder[0] == "--":
            extra += args.remainder[1:]
        else:
            extra += args.remainder

    doctor_args = ["--preset", args.preset]
    if args.offline:
        doctor_args.append("--offline")
    if args.online:
        doctor_args.append("--online")
    if args.skip_doctor:
        rc = doctor.main(["--preset", args.preset, "--check"])
    else:
        rc = doctor.main(doctor_args)
    if rc != 0:
        return rc
    env = json.loads(Path(str(doctor.CPP_DIR / "build" / args.preset / "env.json")).read_text(encoding="utf-8"))
    started = time.time()
    try:
        rc = cmake_configure(env, extra)
    finally:
        cleanup_stale_parts(env, started)
    if rc != 0 and env["dependency_source"] == "online" and not args.online:
        if (doctor.detect_offline_snapshot() is not None
                and doctor.VCPKG_CONFIGURATION_TEMPLATE.is_file()
                and doctor.REGISTRY_ARCHIVE.is_file()):
            print("[WARN] 在线依赖解析失败，回退到受控离线快照（同一 baseline）", flush=True)
            rc = doctor.main(["--preset", args.preset, "--offline"])
            if rc != 0:
                return rc
            env = json.loads(Path(str(doctor.CPP_DIR / "build" / args.preset / "env.json")).read_text(encoding="utf-8"))
            started = time.time()
            try:
                rc = cmake_configure(env, extra)
            finally:
                cleanup_stale_parts(env, started)
    return rc


if __name__ == "__main__":
    raise SystemExit(main())
