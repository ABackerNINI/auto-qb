#!/usr/bin/env python3
"""gtm-cpp 源码指纹: 指纹输入集合的唯一权威定义。

指纹回答的问题是「这个 exe 由哪些输入构建而来」。任何会让 exe 字节变化的输入变了, 指纹必须变;
反过来不要求(改了一个只在某些配置下才起作用的文件, 指纹也会变, 这是安全的方向)。

算法(与构建目录、绝对路径、检出行尾都无关):
  1. 按下面 INCLUDE / EXCLUDE 取输入文件, 路径一律是相对源码根的 POSIX 路径, 按码点序排序;
  2. 每个文件的内容把 CRLF 归一成 LF, 记作 data;
  3. 把下列记录依次喂进同一个 SHA-256: path(UTF-8) + b"\\0" + len(data) 的十进制 + b"\\0" + data;
  4. 摘要的 64 位小写十六进制就是指纹。

子命令:
  list    打印输入文件清单(每行一个)。CMakeLists.txt 在配置阶段调它取 DEPENDS -- 集合只在本文件定义。
  hash    打印当前指纹。
  header  生成 build_info 头文件(version + fingerprint); 内容没变就不落盘, 免得触发无谓重编译。
"""
from __future__ import annotations

import argparse
import hashlib
import os
import re
import sys
from pathlib import Path

DEFAULT_ROOT = Path(__file__).resolve().parents[1]

# 写法只有两种: "<目录>/**" 递归整棵子树; 其余是精确的文件路径。
INCLUDE: tuple[str, ...] = (
    "src/**",
    "vendor/**",
    "cmake/**",
    "CMakeLists.txt",
    "CMakePresets.json",
    "scripts/build.py",
    "scripts/build_info.py",
    "version.txt",
)
# 不决定 exe 字节的文件: vendor/README.md 是手工维护的说明。
EXCLUDE: tuple[str, ...] = ("vendor/README.md",)
# 源码根下不进入的顶层目录(构建产物与入库二进制都不是输入)。
SKIP_TOP_DIRS = frozenset({"build", "bin", ".git"})
SKIP_DIRS = frozenset({"__pycache__"})

_VERSION_RE = re.compile(r"[0-9]+(?:\.[0-9]+){2}(?:[-+][0-9A-Za-z.+-]+)*\Z")

HEADER_NAME = "build_info_generated.hpp"
HEADER_TEMPLATE = (
    "// Generated at build time by scripts/build_info.py -- do not edit, do not commit.\n"
    "#pragma once\n"
    '#define GTM_BUILD_VERSION "{version}"\n'
    '#define GTM_BUILD_FINGERPRINT "{fingerprint}"\n'
)


class FingerprintError(Exception):
    """指纹算不出来(源码根不对、版本号不合法、输入里有符号链接等)。"""


def _match(pattern: str, rel: str) -> bool:
    if pattern.endswith("/**"):
        return rel.startswith(pattern[:-2])
    return rel == pattern


def is_input(rel: str) -> bool:
    """rel 是 POSIX 相对路径。"""
    if any(_match(p, rel) for p in EXCLUDE):
        return False
    return any(_match(p, rel) for p in INCLUDE)


def iter_inputs(root: Path) -> list[str]:
    """返回排序后的输入文件清单(按码点序排好的 POSIX 相对路径)。"""
    root = Path(root)
    if not root.is_dir():
        raise FingerprintError(f"源码根不是目录: {root}")
    found: list[str] = []
    for dirpath, dirnames, filenames in os.walk(root):
        here = Path(dirpath)
        kept = []
        for d in sorted(dirnames):
            if d in SKIP_DIRS or (here == root and d in SKIP_TOP_DIRS):
                continue
            if (here / d).is_symlink():
                raise FingerprintError(f"指纹输入里出现符号链接目录: {here / d}")
            kept.append(d)
        dirnames[:] = kept
        for name in sorted(filenames):
            full = here / name
            rel = full.relative_to(root).as_posix()
            if not is_input(rel):
                continue
            if full.is_symlink():
                raise FingerprintError(f"指纹输入里出现符号链接: {full}")
            found.append(rel)
    return sorted(found)


def normalise(data: bytes) -> bytes:
    return data.replace(b"\r\n", b"\n")


def fingerprint(root: Path, files: list[str] | None = None) -> str:
    root = Path(root)
    digest = hashlib.sha256()
    for rel in iter_inputs(root) if files is None else files:
        data = normalise((root / Path(rel)).read_bytes())
        digest.update(rel.encode("utf-8"))
        digest.update(b"\0")
        digest.update(str(len(data)).encode("ascii"))
        digest.update(b"\0")
        digest.update(data)
    return digest.hexdigest()


def read_version(root: Path) -> str:
    path = Path(root) / "version.txt"
    try:
        text = path.read_text(encoding="utf-8").strip()
    except OSError as exc:
        raise FingerprintError(f"读不到版本文件 {path}: {exc}") from exc
    if not _VERSION_RE.fullmatch(text):
        raise FingerprintError(f"版本号不合法({path}): {text!r}, 应形如 0.1.0")
    return text


def header_text(version: str, fingerprint_hex: str) -> str:
    return HEADER_TEMPLATE.format(version=version, fingerprint=fingerprint_hex)


def write_if_changed(path: Path, data: bytes) -> bool:
    """内容相同就不写(保住 mtime, 下游不重编译)。返回是否真的落盘。"""
    path = Path(path)
    try:
        if path.read_bytes() == data:
            return False
    except OSError:
        pass
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return True


def _add_source_root(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--source-root", type=Path, default=DEFAULT_ROOT,
                        help="源码根(默认: 本文件所在的上一级目录)")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="build_info.py", description="gtm-cpp 源码指纹")
    sub = parser.add_subparsers(dest="command", required=True)
    for name in ("list", "hash"):
        p = sub.add_parser(name)
        _add_source_root(p)
    p_header = sub.add_parser("header")
    _add_source_root(p_header)
    p_header.add_argument("--output", type=Path, required=True, help="要生成的头文件路径")
    args = parser.parse_args(argv)

    try:
        if args.command == "list":
            for rel in iter_inputs(args.source_root):
                print(rel)
        elif args.command == "hash":
            print(fingerprint(args.source_root))
        else:
            written = write_if_changed(
                args.output,
                header_text(read_version(args.source_root), fingerprint(args.source_root)).encode("utf-8"))
            print(f"build_info: {'generated' if written else 'unchanged'} {args.output}")
    except (FingerprintError, OSError) as exc:
        print(f"[error] build_info: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
