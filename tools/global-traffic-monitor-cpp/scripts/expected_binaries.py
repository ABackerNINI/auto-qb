#!/usr/bin/env python3
"""从本轮构建出的 collector.exe 生成提权前哈希核对用的固定期望值头文件。

expected hash 由构建期确定(与同批 manifest.json 的 sha256 一致), 编译进 orchestrator.exe;
运行时不接受用户目录下待部署 exe 的自算哈希作为信任依据(D30 不做代码签名)。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

TEMPLATE = (
    "// Generated at build time by scripts/expected_binaries.py -- do not edit, do not commit.\n"
    "#pragma once\n"
    'namespace gtm::orch {\n'
    'inline constexpr char kExpectedCollectorSha256[] = "{sha256}";\n'
    "}  // namespace gtm::orch\n"
)


def sha256_file(path: Path) -> str:
    if path.is_symlink() or not path.is_file():
        raise ValueError(f"构建产物不存在或为符号链接: {path}")
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def verify_manifest(manifest: Path, digest: str, exe_name: str, require_same_batch: bool) -> None:
    """核对构建产物哈希与同批入库 manifest.json 一致; 清单本身也不允许符号链接。"""
    if manifest.is_symlink() or not manifest.is_file():
        raise ValueError(f"manifest.json 不存在或为符号链接: {manifest}")
    try:
        data = json.loads(manifest.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError(f"manifest.json 解析失败: {exc}") from exc
    if not isinstance(data, dict):
        raise ValueError("manifest.json 不是 JSON 对象")
    if require_same_batch:
        # 打包前入库清单属于上一批源码, 只在指纹相同(同批)时强制比对。
        import build_info
        from build_info import FingerprintError

        try:
            current = build_info.fingerprint(Path(__file__).resolve().parents[1])
        except (FingerprintError, OSError) as exc:
            raise ValueError(f"源码指纹计算失败: {exc}") from exc
        if data.get("fingerprint") != current:
            return
    for entry in data.get("files", []):
        if isinstance(entry, dict) and entry.get("path") == exe_name:
            recorded = entry.get("sha256")
            if recorded != digest:
                raise ValueError(
                    f"构建产物 sha256 与同批 manifest.json 不一致: {digest} != {recorded}")
            return
    raise ValueError(f"manifest.json 缺少 {exe_name} 条目")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="生成采集服务 exe 的固定期望 SHA-256 头文件")
    parser.add_argument("--exe", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--manifest", type=Path, default=None,
                        help="同批入库 manifest.json(默认自动找源码根下 bin/win-x64/manifest.json)")
    args = parser.parse_args(argv)
    try:
        raw_exe = args.exe
        # 必须在 resolve() 之前拒绝符号链接: resolve 后 is_symlink() 看不到原始链接。
        if raw_exe.is_symlink():
            raise ValueError(f"构建产物不允许符号链接: {raw_exe}")
        digest = sha256_file(raw_exe.resolve())
        raw_output = args.output
        if raw_output.is_symlink():
            raise ValueError(f"生成头文件不允许符号链接: {raw_output}")
        manifest = args.manifest
        if manifest is None:
            default_manifest = Path(__file__).resolve().parents[1] / "bin" / "win-x64" / "manifest.json"
            if default_manifest.is_file() or default_manifest.is_symlink():
                manifest = default_manifest
        if manifest is not None:
            verify_manifest(manifest, digest, raw_exe.resolve().name, require_same_batch=args.manifest is None)
        data = TEMPLATE.replace("{sha256}", digest).encode("utf-8")
        output = raw_output
        try:
            if output.read_bytes() == data:
                return 0
        except OSError:
            pass
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_bytes(data)
    except (ValueError, OSError) as exc:
        print(f"[error] expected_binaries: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
