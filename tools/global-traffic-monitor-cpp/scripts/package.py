#!/usr/bin/env python3
"""打包: release 构建 -> 把两个 exe 拷进 bin/win-x64/ -> 刷新 manifest.json -> 核对。

exe 只在字节变化时才覆盖, manifest 只在内容变化时才重写: 重复执行不留 git 噪音。
入库时 exe、manifest.json 与源码放进同一个提交(D15), 核对脚本(check_binaries.py)负责三者一致。

用法:
  python scripts/package.py                      # 构建 + 刷新 bin/win-x64/
  python scripts/package.py --source-root D --bin-dir X   # 往别处打包(演示/测试)

退出码: 0 成功且核对通过; 1 构建 / 打包失败或核对未通过; 2 用法错误。
"""
from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import build  # noqa: E402
import build_info  # noqa: E402
import check_binaries  # noqa: E402

DEFAULT_ROOT = Path(__file__).resolve().parents[1]


class PackageError(Exception):
    """构建产物与预期不符。"""


def copy_if_changed(src: Path, dst: Path) -> bool:
    """字节相同就不动(保住 mtime)。返回是否真的拷了。拒绝符号链接, 不跟随写穿。"""
    src = Path(src)
    dst = Path(dst)
    if src.is_symlink() or dst.is_symlink():
        raise PackageError(f"拒绝符号链接: {src} -> {dst}")
    data = src.read_bytes()
    try:
        if dst.read_bytes() == data:
            return False
    except OSError:
        pass
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(src, dst)
    return True


def collect_manifest(source_root: Path, bin_dir: Path) -> dict:
    """逐个运行 bin 目录里的 exe 取 --build-info, 汇成 manifest。"""
    source_root = Path(source_root)
    bin_dir = Path(bin_dir)
    shared: dict[str, str] = {}
    files = []
    for exe in check_binaries.PRODUCTS:  # 已按路径排好序
        path = bin_dir / exe
        if path.is_symlink():
            raise PackageError(f"构建产物不允许符号链接: {path}")
        if not path.is_file():
            raise PackageError(f"构建产物不存在: {path}")
        code, output = check_binaries.run_exe(path)
        if code != 0:
            raise PackageError(f"{exe}: --build-info 退出码 {code}")
        info = check_binaries.parse_build_info(output)
        if info["name"] != check_binaries.PRODUCTS[exe]:
            raise PackageError(f"{exe}: 自报 name={info['name']} != {check_binaries.PRODUCTS[exe]}")
        for key in ("version", "fingerprint", "toolchain"):
            if shared.setdefault(key, info[key]) != info[key]:
                raise PackageError(f"{exe}: {key} 与别的 exe 不一致: {info[key]} != {shared[key]}")
        data = path.read_bytes()
        files.append({"path": exe, "product": info["name"],
                      "sha256": check_binaries.sha256_of(path), "size": len(data)})
    current = build_info.fingerprint(source_root)
    version = build_info.read_version(source_root)
    if shared["fingerprint"] != current:
        raise PackageError(f"构建产物的指纹 {shared['fingerprint']} != 当前源码 {current}")
    if shared["version"] != version:
        raise PackageError(f"构建产物的版本 {shared['version']} != version.txt {version}")
    return {
        "schema": check_binaries.SCHEMA,
        "platform": check_binaries.PLATFORM,
        "version": shared["version"],
        "fingerprint": shared["fingerprint"],
        "toolchain": shared["toolchain"],
        "files": files,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="package.py", description="gtm-cpp 打包: 构建 + 刷新 bin/win-x64 + 核对")
    parser.add_argument("--parallel", type=int, default=0, help="构建并行度(默认: CPU 数)")
    parser.add_argument("--clean", action="store_true", help="构建前删掉 release 构建目录")
    parser.add_argument("--source-root", type=Path, default=DEFAULT_ROOT)
    parser.add_argument("--build-dir", type=Path, default=None, help="默认 <源码根>/build/release")
    parser.add_argument("--bin-dir", type=Path, default=None, help="默认 <源码根>/bin/win-x64")
    args = parser.parse_args(argv)
    source_root = args.source_root.resolve()
    bin_dir = args.bin_dir if args.bin_dir is not None else source_root / "bin" / check_binaries.PLATFORM

    try:
        if bin_dir.is_symlink():
            raise PackageError(f"入库目录不允许符号链接: {bin_dir}")
        manifest_path = bin_dir / check_binaries.MANIFEST_NAME
        if manifest_path.is_symlink():
            raise PackageError(f"清单不允许符号链接: {manifest_path}")
        build_args = ["--config", "release", "--source-root", str(source_root)]
        if args.build_dir is not None:
            build_args += ["--build-dir", str(args.build_dir)]
        if args.clean:
            build_args.append("--clean")
        build_dir = build.build(build.parser().parse_args(build_args))
        copied = 0
        for exe in check_binaries.PRODUCTS:
            copied += copy_if_changed(build_dir / "bin" / exe, bin_dir / exe)
        written = check_binaries.write_if_changed(bin_dir / check_binaries.MANIFEST_NAME,
                                                  check_binaries.manifest_text(
                                                      collect_manifest(source_root, bin_dir)).encode("utf-8"))
        print(f"package: copied {copied} exe, manifest {'written' if written else 'unchanged'} -> {bin_dir}",
              flush=True)
    except (build.BuildError, PackageError, check_binaries.CheckError,
            build_info.FingerprintError, OSError, subprocess.SubprocessError) as exc:
        print(f"[error] package: {exc}", file=sys.stderr, flush=True)
        return 1
    return check_binaries.main(["--source-root", str(source_root), "--bin-dir", str(bin_dir)])


if __name__ == "__main__":
    raise SystemExit(main())
