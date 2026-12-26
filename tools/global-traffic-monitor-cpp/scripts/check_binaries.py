#!/usr/bin/env python3
"""核对入库二进制(bin/win-x64/)与当前源码是否一致。

红了的三种情形:
  - manifest.json 与文件本身对不上(sha256 / 大小 / 目录里有多余或缺落的文件);
  - exe 自报的 name / version / fingerprint / toolchain 与 manifest 对不上;
  - manifest 里的指纹与当前源码指纹对不上: 二进制是旧源码构建的, 该重新打包。

用法:
  python scripts/check_binaries.py                          # 核对入库的 bin/win-x64/
  python scripts/check_binaries.py --source-root D --bin-dir B   # 核对别处的一份副本
  python scripts/check_binaries.py --static-only            # 不运行 exe, 只核对清单与字节

退出码: 0 一致; 1 不一致; 2 用法错误或清单读不了。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
import sys
import time
from pathlib import Path
from typing import Callable

sys.path.insert(0, str(Path(__file__).resolve().parent))

import build_info  # noqa: E402

DEFAULT_ROOT = Path(__file__).resolve().parents[1]
MANIFEST_NAME = "manifest.json"
PLATFORM = "win-x64"
SCHEMA = 1
# 入库文件 -> 对外产品名(= --build-info 第一行 name= 的值)。与 CMakeLists.txt 的可执行目标同名。
# 按路径排好序: manifest 的 files 照这个顺序写, 重复打包 diff 稳定。
PRODUCTS: dict[str, str] = {
    "global-traffic-monitor-cpp-collector.exe": "global-traffic-monitor-cpp-collector",
    "global-traffic-monitor-cpp.exe": "global-traffic-monitor-cpp",
}
BUILD_INFO_KEYS = ("name", "version", "fingerprint", "toolchain")
EXE_TIMEOUT_SECONDS = 60
EXE_ATTEMPTS = 3

Runner = Callable[[Path], "tuple[int, str]"]


class CheckError(Exception):
    """清单结构不对或用法错误(属于 exit 2)。"""


def sha256_of(path: Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def parse_build_info(text: str) -> dict[str, str]:
    """--build-info 的输出: 每行 key=value, 键不重复, 没有别的行。"""
    info: dict[str, str] = {}
    for raw in text.splitlines():
        line = raw.rstrip("\r")
        if not line:
            continue
        key, sep, value = line.partition("=")
        if not sep or not key or key in info:
            raise ValueError(f"看不懂的 build-info 行: {raw!r}")
        info[key] = value
    missing = [k for k in BUILD_INFO_KEYS if k not in info]
    if missing:
        raise ValueError(f"build-info 缺键: {missing}")
    return info


def run_exe(path: Path) -> tuple[int, str]:
    """跑 `<exe> --build-info`。刚写出或刚拷贝的 exe 可能被杀毒 / 索引器短暂占用(WinError 32), 有限次重试。"""
    for attempt in range(1, EXE_ATTEMPTS + 1):
        try:
            result = subprocess.run([str(path), "--build-info"], capture_output=True, timeout=EXE_TIMEOUT_SECONDS,
                                    stdin=subprocess.DEVNULL, check=False)
            break
        except OSError:
            if attempt == EXE_ATTEMPTS:
                raise
            time.sleep(0.5)
    return result.returncode, result.stdout.decode("utf-8", errors="replace")


def manifest_text(manifest: dict) -> str:
    return json.dumps(manifest, indent=2, ensure_ascii=True) + "\n"


def write_if_changed(path: Path, data: bytes) -> bool:
    path = Path(path)
    if path.is_symlink():
        raise CheckError(f"拒绝写入符号链接: {path}")
    try:
        if path.read_bytes() == data:
            return False
    except OSError:
        pass
    path.write_bytes(data)
    return True


def load_manifest(bin_dir: Path) -> dict:
    path = Path(bin_dir) / MANIFEST_NAME
    try:
        manifest = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise CheckError(f"读不了清单 {path}: {exc}") from exc
    if not isinstance(manifest, dict) or manifest.get("schema") != SCHEMA:
        raise CheckError(f"{path}: schema 必须是 {SCHEMA}")
    if manifest.get("platform") != PLATFORM:
        raise CheckError(f"{path}: platform 必须是 {PLATFORM}")
    for key in ("version", "fingerprint", "toolchain"):
        if not isinstance(manifest.get(key), str) or not manifest[key]:
            raise CheckError(f"{path}: 缺 {key}")
    files = manifest.get("files")
    if not isinstance(files, list) or not files:
        raise CheckError(f"{path}: files 不能为空")
    for entry in files:
        if not isinstance(entry, dict) or not isinstance(entry.get("path"), str) or entry["path"] not in PRODUCTS:
            raise CheckError(f"{path}: 文件条目不合法: {entry!r}")
        for key in ("sha256", "size", "product"):
            if key not in entry:
                raise CheckError(f"{path}: {entry['path']} 缺 {key}")
    return manifest


def check(source_root: Path, bin_dir: Path, runner: Runner | None = None) -> list[str]:
    """返回不一致清单(空 = 通过)。runner 为 None 时只做静态核对。"""
    source_root = Path(source_root)
    bin_dir = Path(bin_dir)
    problems: list[str] = []
    if bin_dir.is_symlink():
        return [f"二进制目录不允许符号链接: {bin_dir}"]
    entries = sorted(bin_dir.iterdir()) if bin_dir.is_dir() else []
    for item in entries:
        if item.is_symlink():
            problems.append(f"符号链接不允许: {item}")
    manifest = load_manifest(bin_dir)
    current = build_info.fingerprint(source_root)
    version = build_info.read_version(source_root)

    if manifest["fingerprint"] != current:
        problems.append(f"manifest 指纹 {manifest['fingerprint']} != 当前源码 {current}: "
                        "二进制是旧源码构建的, 重新打包(commands run gtm-cpp.package)")
    if manifest["version"] != version:
        problems.append(f"manifest 版本 {manifest['version']} != version.txt {version}")

    expected = list(PRODUCTS)  # 已排序; 清单顺序也要一致, 重复打包的 diff 才稳定
    listed = [entry["path"] for entry in manifest["files"]]
    if listed != expected:
        problems.append(f"manifest 文件清单 {listed} != 应有的 {expected}")

    for entry in manifest["files"]:
        path = bin_dir / entry["path"]
        if path.is_symlink():
            problems.append(f"符号链接不允许: {path}")
            continue
        if not path.is_file():
            problems.append(f"缺文件: {path}")
            continue
        data = path.read_bytes()
        if len(data) != entry.get("size"):
            problems.append(f"{entry['path']}: 大小 {len(data)} != manifest {entry.get('size')}")
        if sha256_of(path) != entry.get("sha256"):
            problems.append(f"{entry['path']}: sha256 与 manifest 不符")
        if entry.get("product") != PRODUCTS.get(entry["path"]):
            problems.append(f"{entry['path']}: product {entry.get('product')!r} != {PRODUCTS.get(entry['path'])!r}")
        if runner is None:
            continue
        code, output = runner(path)
        if code != 0:
            problems.append(f"{entry['path']}: --build-info 退出码 {code}")
            continue
        try:
            info = parse_build_info(output)
        except ValueError as exc:
            problems.append(f"{entry['path']}: {exc}")
            continue
        if info["name"] != entry.get("product"):
            problems.append(f"{entry['path']}: 自报 name={info['name']} != manifest {entry.get('product')}")
        for key in ("version", "fingerprint", "toolchain"):
            if info[key] != manifest[key]:
                problems.append(f"{entry['path']}: 自报 {key}={info[key]} != manifest {manifest[key]}")

    present = sorted(p.name for p in entries)
    if present != sorted(expected + [MANIFEST_NAME]):
        problems.append(f"目录内容 {present} != 应有的 {sorted(expected + [MANIFEST_NAME])}(有多余或缺失的文件)")
    return problems


def main(argv: list[str] | None = None, *, runner: Runner | None = None) -> int:
    parser = argparse.ArgumentParser(prog="check_binaries.py", description="核对入库二进制与源码")
    parser.add_argument("--source-root", type=Path, default=DEFAULT_ROOT)
    parser.add_argument("--bin-dir", type=Path, default=None, help="默认 <源码根>/bin/win-x64")
    parser.add_argument("--static-only", action="store_true", help="不运行 exe, 只核对清单与字节")
    args = parser.parse_args(argv)
    bin_dir = args.bin_dir if args.bin_dir is not None else args.source_root / "bin" / PLATFORM

    try:
        if bin_dir.is_symlink():
            raise CheckError(f"二进制目录不允许符号链接: {bin_dir}")
        if not bin_dir.is_dir():
            raise CheckError(f"二进制目录不存在: {bin_dir}")
        # runner 只给测试注入用: 传了就无视 --static-only。
        active = runner if runner is not None else (None if args.static_only else run_exe)
        problems = check(args.source_root, bin_dir, active)
    except (CheckError, build_info.FingerprintError, OSError, subprocess.SubprocessError) as exc:
        print(f"[error] check_binaries: {exc}", file=sys.stderr)
        return 2
    if problems:
        for problem in problems:
            print(f"[FAIL] {problem}")
        print(f"[FAIL] 入库二进制核对未通过: {len(problems)} 处不一致 ({bin_dir})")
        return 1
    manifest = load_manifest(bin_dir)
    print(f"[ok] {bin_dir.name}: {len(manifest['files'])} 个 exe 与源码指纹 {manifest['fingerprint']} 一致 "
          f"(version {manifest['version']}, {manifest['toolchain']})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
