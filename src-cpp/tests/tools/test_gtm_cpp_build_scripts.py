"""Offline tests for the gtm-cpp skeleton scripts under tools/global-traffic-monitor-cpp/scripts.

No VS toolchain, no network: build.py's VS / cmake steps are not exercised here (the real build is
`commands run gtm-cpp.test`); the C++ side is covered by doctest under CTest. Everything here drives the
Python scripts on scratch trees under tmp_path, except the two tests that read the real committed tree.

Run from the repository root with:
    .venv\\Scripts\\python.exe -m pytest src-cpp\\tests\\tools -q -o addopts=

## 测试计划
- Fingerprint: 确定性(两次计算、不同绝对路径、CRLF/LF)、包含与排除规则、list 排序与 POSIX 路径、header 只在变化时落盘
- check_binaries: 注入假 runner 的绿 / 红(源码变了、manifest 被改、exe 自报不符、多余或缺文件)、清单读不了退出 2、
  拒绝符号链接、刚写出的 exe 被短暂占用时有限次重试
- package: copy_if_changed 幂等、manifest 文本稳定、collect_manifest 汇总两个 exe 的自报、main 离线全流程与符号链接拒绝
- coverage_gate: pending 只报不拦、enforced 过 / 不过、缺 .cpp / 坏阈值 / 畸形 hits / 重复 class 都 fail-closed
- build: 构建目录落点守卫、--clean 只删 CMake 构建目录并对短暂占用有限次重试、capture_dev_env / find_tools / build 调用序列替身测试;
  vcvars64 子进程 PATH 规范化(保留顺序/大小写去重/前置 System32 与 Wbem、不改动全局 PATH)、裁剪 PATH 下真实回归 SDK 键
- 入库件: 真实 bin/win-x64 对真实源码的静态核对(任何平台); win32 上再真跑两个 exe
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[3]
TOOL = ROOT / "tools" / "global-traffic-monitor-cpp"
SCRIPTS = TOOL / "scripts"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

import build  # noqa: E402
import build_info  # noqa: E402
import check_binaries  # noqa: E402
import coverage_gate  # noqa: E402
import package  # noqa: E402

HEX64 = "0123456789abcdef" * 4
TOOLCHAIN = "MSVC 19.38.33130"
SDK_KEY_RE = re.compile(r"WindowsSdk|WindowsSDK|UniversalCRTSdk", re.IGNORECASE)


def _write(root: Path, rel: str, text: str) -> Path:
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(text.encode("utf-8"))
    return path


def make_tree(base: Path, name: str = "tool") -> Path:
    """最小源码树: 只放指纹规则会碰到的文件, 外加几个必须被排除的。"""
    root = base / name
    for rel, text in {
        "version.txt": "0.1.0\n",
        "CMakeLists.txt": "# cmake\n",
        "scripts/build.py": "# build\n",
        "scripts/build_info.py": "# build_info\n",
        "scripts/check_binaries.py": "# check\n",
        "src/common/a.cpp": "int a() { return 1; }\n",
        "src/collector/main.cpp": "int main() { return 0; }\n",
        "vendor/lib/LICENSE": "MIT\n",
        "vendor/lib/include/lib.hpp": "#pragma once\n",
        "vendor/README.md": "# readme\n",
        "tests/test_a.cpp": "// test\n",
        "README.md": "# tool readme\n",
    }.items():
        _write(root, rel, text)
    return root


def build_info_text(*, name: str, fingerprint: str, toolchain: str = TOOLCHAIN) -> str:
    return (f"name={name}\r\nversion=0.1.0\r\nfingerprint={fingerprint}\r\ntoolchain={toolchain}\r\n")


def make_bin(root: Path, fingerprint_hex: str) -> tuple[Path, dict[Path, str]]:
    """假 exe + 与之自洽的 manifest; 返回 (bin 目录, 每个 exe 的假 --build-info 输出)。"""
    bin_dir = root / "bin" / "win-x64"
    bin_dir.mkdir(parents=True)
    files = []
    reports: dict[Path, str] = {}
    for exe, product in check_binaries.PRODUCTS.items():
        data = b"MZ-fake-" + exe.encode()
        (bin_dir / exe).write_bytes(data)
        files.append({"path": exe, "product": product, "sha256": hashlib.sha256(data).hexdigest(), "size": len(data)})
        reports[bin_dir / exe] = build_info_text(name=product, fingerprint=fingerprint_hex)
    manifest = {"schema": 1, "platform": "win-x64", "version": "0.1.0", "fingerprint": fingerprint_hex,
                "toolchain": TOOLCHAIN, "files": files}
    (bin_dir / "manifest.json").write_bytes(check_binaries.manifest_text(manifest).encode("utf-8"))
    return bin_dir, reports


def fake_runner(reports: dict[Path, str]):
    def run(path: Path):
        text = reports.get(Path(path))
        return (0, text) if text is not None else (1, "")
    return run


def read_manifest(bin_dir: Path) -> dict:
    return json.loads((bin_dir / "manifest.json").read_text(encoding="utf-8"))


def write_manifest(bin_dir: Path, manifest: dict) -> None:
    (bin_dir / "manifest.json").write_bytes(check_binaries.manifest_text(manifest).encode("utf-8"))


# ---------------------------------------------------------------- fingerprint

def test_fingerprint_is_deterministic_and_independent_of_absolute_location(tmp_path):
    first = make_tree(tmp_path, "a")
    second = make_tree(tmp_path / "much" / "deeper" / "place", "b")
    assert build_info.fingerprint(first) == build_info.fingerprint(second)
    assert build_info.fingerprint(first) == build_info.fingerprint(first)
    assert build_info.fingerprint(TOOL) == build_info.fingerprint(TOOL)
    assert len(build_info.fingerprint(first)) == 64 and build_info.fingerprint(first) == build_info.fingerprint(first).lower()


def test_fingerprint_ignores_crlf_versus_lf(tmp_path):
    lf = make_tree(tmp_path, "lf")
    crlf = make_tree(tmp_path, "crlf")
    _write(crlf, "src/common/a.cpp", "int a() { return 1; }\r\nint b() { return 2; }\r\n")
    _write(lf, "src/common/a.cpp", "int a() { return 1; }\nint b() { return 2; }\n")
    assert build_info.fingerprint(lf) == build_info.fingerprint(crlf)
    # 归一只动 CRLF: 孤立的 CR 是内容的一部分
    _write(lf, "src/common/a.cpp", "int a() { return 1; }\nint b() { return 2; }\r\n\r")
    assert build_info.fingerprint(lf) != build_info.fingerprint(crlf)


@pytest.mark.parametrize("change,changes_fingerprint", [
    (("src/common/a.cpp", "int a() { return 2; }\n"), True),
    (("src/common/new.cpp", "int c() { return 3; }\n"), True),
    (("src/orchestrator/main.cpp", "int wmain() { return 0; }\n"), True),
    (("vendor/lib/include/lib.hpp", "#pragma once\n// changed\n"), True),
    (("vendor/lib/LICENSE", "MIT\r\n"), False),  # 只有行尾不同
    (("scripts/build.py", "# build v2\n"), True),
    (("scripts/build_info.py", "# build_info v2\n"), True),
    (("version.txt", "0.2.0\n"), True),
    (("CMakeLists.txt", "# cmake v2\n"), True),
    (("cmake/toolchain.cmake", "# tc\n"), True),
    (("CMakePresets.json", "{}\n"), True),
    (("vendor/README.md", "# readme v2\n"), False),
    (("tests/test_a.cpp", "// test v2\n"), False),
    (("tests/test_b.cpp", "// new test\n"), False),
    (("scripts/check_binaries.py", "# check v2\n"), False),
    (("scripts/package.py", "# package\n"), False),
    (("scripts/coverage_gate.py", "# gate\n"), False),
    (("README.md", "# readme v2\n"), False),
    ((".gitignore", "/build/\n"), False),
    (("bin/win-x64/global-traffic-monitor-cpp.exe", "MZ\n"), False),
    (("build/release/junk.txt", "junk\n"), False),
    (("coverage-threshold.json", "{}\n"), False),
])
def test_fingerprint_inclusion_rules(tmp_path, change, changes_fingerprint):
    root = make_tree(tmp_path)
    before = build_info.fingerprint(root)
    _write(root, *change)
    after = build_info.fingerprint(root)
    assert (before != after) is changes_fingerprint, change[0]


def test_fingerprint_rejects_symlink_directory(tmp_path):
    root = make_tree(tmp_path)
    target = make_tree(tmp_path, "outside")
    _write(target, "src/common/hidden.cpp", "int hidden() { return 9; }\n")
    link = root / "src" / "common" / "linkdir"
    try:
        link.symlink_to(target / "src" / "common", target_is_directory=True)
    except OSError:
        pytest.skip("当前环境不允许创建目录符号链接")
    with pytest.raises(build_info.FingerprintError, match="符号链接目录"):
        build_info.iter_inputs(root)


def test_fingerprint_rejects_missing_root_and_bad_version(tmp_path):
    with pytest.raises(build_info.FingerprintError):
        build_info.fingerprint(tmp_path / "nope")
    root = make_tree(tmp_path)
    _write(root, "version.txt", '0.1.0"\n')
    with pytest.raises(build_info.FingerprintError):
        build_info.read_version(root)
    _write(root, "version.txt", " 1.2.3 \n")
    assert build_info.read_version(root) == "1.2.3"


def test_list_is_sorted_posix_and_excludes_readme(capsys):
    files = build_info.iter_inputs(TOOL)
    assert files == sorted(files)
    assert all("\\" not in rel for rel in files)
    assert "vendor/README.md" not in files
    assert not any(rel.startswith(("build/", "bin/", "tests/")) for rel in files)
    assert {"version.txt", "CMakeLists.txt", "scripts/build.py", "scripts/build_info.py",
            "vendor/krabsetw/krabs/krabs.hpp"} <= set(files)
    assert build_info.main(["list"]) == 0
    assert capsys.readouterr().out.splitlines() == files
    capsys.readouterr()
    assert build_info.main(["hash"]) == 0
    assert capsys.readouterr().out.strip() == build_info.fingerprint(TOOL)


def test_header_is_written_only_when_content_changes(tmp_path):
    root = make_tree(tmp_path)
    header = tmp_path / "gen" / "build_info_generated.hpp"
    assert build_info.main(["header", "--source-root", str(root), "--output", str(header)]) == 0
    first = header.read_bytes()
    assert b'#define GTM_BUILD_VERSION "0.1.0"' in first
    assert f'#define GTM_BUILD_FINGERPRINT "{build_info.fingerprint(root)}"'.encode() in first
    stamp = header.stat().st_mtime_ns
    os.utime(header, ns=(stamp - 10**9, stamp - 10**9))  # 拉开 mtime, 证明没被重写
    older = header.stat().st_mtime_ns
    assert build_info.main(["header", "--source-root", str(root), "--output", str(header)]) == 0
    assert header.read_bytes() == first and header.stat().st_mtime_ns == older
    _write(root, "version.txt", "0.3.0\n")
    assert build_info.main(["header", "--source-root", str(root), "--output", str(header)]) == 0
    assert b'#define GTM_BUILD_VERSION "0.3.0"' in header.read_bytes()


# ---------------------------------------------------------------- check_binaries

def test_parse_build_info_accepts_contract_and_rejects_malformed():
    info = check_binaries.parse_build_info(build_info_text(name="x", fingerprint=HEX64) + "\n")
    assert info == {"name": "x", "version": "0.1.0", "fingerprint": HEX64, "toolchain": TOOLCHAIN}
    for bad in ("name=x\nversion=1\nfingerprint=f\n",  # 缺 toolchain
                "name=x\nname=y\nversion=1\nfingerprint=f\ntoolchain=t\n",  # 键重复
                "garbage\nname=x\nversion=1\nfingerprint=f\ntoolchain=t\n",  # 没有 =
                "=v\nname=x\nversion=1\nfingerprint=f\ntoolchain=t\n"):  # 键为空
        with pytest.raises(ValueError):
            check_binaries.parse_build_info(bad)


def test_check_is_green_when_everything_agrees(tmp_path, capsys):
    root = make_tree(tmp_path)
    bin_dir, reports = make_bin(root, build_info.fingerprint(root))
    assert check_binaries.check(root, bin_dir, fake_runner(reports)) == []
    assert check_binaries.check(root, bin_dir, None) == []  # 静态核对
    assert check_binaries.main(["--source-root", str(root), "--bin-dir", str(bin_dir)],
                               runner=fake_runner(reports)) == 0
    assert "[ok] win-x64: 2 个 exe" in capsys.readouterr().out


def test_check_goes_red_when_a_source_line_changed_without_rebuilding(tmp_path, capsys):
    root = make_tree(tmp_path)
    bin_dir, reports = make_bin(root, build_info.fingerprint(root))
    _write(root, "src/common/a.cpp", "int a() { return 42; }\n")
    problems = check_binaries.check(root, bin_dir, fake_runner(reports))
    assert len(problems) == 1 and "二进制是旧源码构建的" in problems[0]
    assert check_binaries.main(["--source-root", str(root), "--bin-dir", str(bin_dir)],
                               runner=fake_runner(reports)) == 1
    assert "[FAIL] 入库二进制核对未通过: 1 处不一致" in capsys.readouterr().out


@pytest.mark.parametrize("tamper,needle", [
    (lambda m: m["files"][0].__setitem__("sha256", "f" * 64), "sha256 与 manifest 不符"),
    (lambda m: m["files"][0].__setitem__("size", 1), "大小"),
    (lambda m: m["files"][0].__setitem__("product", "other"), "product"),
    (lambda m: m.__setitem__("toolchain", "MSVC 19.99.99999"), "自报 toolchain"),
    (lambda m: m.__setitem__("version", "9.9.9"), "manifest 版本"),
    (lambda m: m["files"].pop(), "manifest 文件清单"),
])
def test_check_goes_red_when_manifest_is_tampered(tmp_path, tamper, needle):
    root = make_tree(tmp_path)
    bin_dir, reports = make_bin(root, build_info.fingerprint(root))
    manifest = read_manifest(bin_dir)
    tamper(manifest)
    write_manifest(bin_dir, manifest)
    problems = check_binaries.check(root, bin_dir, fake_runner(reports))
    assert problems and any(needle in p for p in problems), problems


def test_check_goes_red_when_exe_bytes_or_report_disagree(tmp_path):
    root = make_tree(tmp_path)
    bin_dir, reports = make_bin(root, build_info.fingerprint(root))
    exe = bin_dir / "global-traffic-monitor-cpp.exe"
    exe.write_bytes(exe.read_bytes() + b"\0")  # 没改 manifest
    reports[exe] = build_info_text(name="global-traffic-monitor-cpp", fingerprint="f" * 64)
    problems = check_binaries.check(root, bin_dir, fake_runner(reports))
    assert any("sha256 与 manifest 不符" in p for p in problems)
    assert any("自报 fingerprint" in p for p in problems)
    # 自报 name 与 product 不符
    reports[exe] = build_info_text(name="renamed", fingerprint=build_info.fingerprint(root))
    assert any("自报 name=renamed" in p for p in check_binaries.check(root, bin_dir, fake_runner(reports)))
    # exe 跑不起来 / 输出看不懂
    assert any("退出码 3" in p for p in check_binaries.check(root, bin_dir, lambda p: (3, "")))
    assert any("看不懂" in p for p in check_binaries.check(root, bin_dir, lambda p: (0, "oops")))


def test_check_goes_red_on_stray_or_missing_files(tmp_path):
    root = make_tree(tmp_path)
    bin_dir, reports = make_bin(root, build_info.fingerprint(root))
    (bin_dir / "extra.exe").write_bytes(b"x")
    problems = check_binaries.check(root, bin_dir, fake_runner(reports))
    assert any("多余或缺失" in p for p in problems)
    (bin_dir / "extra.exe").unlink()
    (bin_dir / "global-traffic-monitor-cpp-collector.exe").unlink()
    problems = check_binaries.check(root, bin_dir, fake_runner(reports))
    assert any("缺文件" in p for p in problems) and any("多余或缺失" in p for p in problems)


@pytest.mark.parametrize("break_manifest", [
    lambda p: p.unlink(),
    lambda p: p.write_text("not json"),
    lambda p: write_manifest(p.parent, {**read_manifest(p.parent), "schema": 2}),
    lambda p: write_manifest(p.parent, {**read_manifest(p.parent), "files": []}),
    lambda p: write_manifest(p.parent, {**read_manifest(p.parent), "files": [{"path": "other.exe"}]}),
])
def test_check_exits_2_when_manifest_is_unreadable(tmp_path, capsys, break_manifest):
    root = make_tree(tmp_path)
    bin_dir, reports = make_bin(root, build_info.fingerprint(root))
    break_manifest(bin_dir / "manifest.json")
    assert check_binaries.main(["--source-root", str(root), "--bin-dir", str(bin_dir)],
                               runner=fake_runner(reports)) == 2
    assert "[error] check_binaries" in capsys.readouterr().err
    assert check_binaries.main(["--source-root", str(root), "--bin-dir", str(tmp_path / "missing")]) == 2


def test_check_rejects_symlink_bin_dir_and_entries(tmp_path, capsys):
    root = make_tree(tmp_path)
    bin_dir, reports = make_bin(root, build_info.fingerprint(root))
    exe = bin_dir / "global-traffic-monitor-cpp.exe"
    outside = _write(tmp_path, "outside.exe", "MZ-evil")
    real_bytes = exe.read_bytes()
    exe.unlink()
    try:
        exe.symlink_to(outside)
    except OSError:
        pytest.skip("当前环境不允许创建符号链接")
    problems = check_binaries.check(root, bin_dir, fake_runner(reports))
    assert any("符号链接不允许" in p for p in problems)
    assert check_binaries.main(["--source-root", str(root), "--bin-dir", str(bin_dir)],
                               runner=fake_runner(reports)) == 1
    capsys.readouterr()
    exe.unlink()
    exe.write_bytes(real_bytes)
    link = tmp_path / "bin-link"
    try:
        link.symlink_to(bin_dir, target_is_directory=True)
    except OSError:
        pytest.skip("当前环境不允许创建目录符号链接")
    assert check_binaries.main(["--source-root", str(root), "--bin-dir", str(link)],
                               runner=fake_runner(reports)) == 2
    assert "符号链接" in capsys.readouterr().err


def test_run_exe_retries_transient_file_locks(monkeypatch):
    """刚写出 / 刚拷贝的 exe 会被杀毒或索引器短暂占用(WinError 32): 有限次重试, 一直被占就照常报错。"""
    calls = []

    def flaky(cmd, **_):
        calls.append(cmd)
        if len(calls) == 1:
            raise PermissionError(32, "another process is using the file")
        return SimpleNamespace(returncode=0, stdout=b"name=x\n")

    def locked(cmd, **_):
        calls.append(cmd)
        raise PermissionError(32, "locked")

    monkeypatch.setattr(check_binaries.time, "sleep", lambda seconds: None)
    monkeypatch.setattr(check_binaries.subprocess, "run", flaky)
    assert check_binaries.run_exe(Path("x.exe")) == (0, "name=x\n") and len(calls) == 2
    calls.clear()
    monkeypatch.setattr(check_binaries.subprocess, "run", locked)
    with pytest.raises(PermissionError):
        check_binaries.run_exe(Path("x.exe"))
    assert len(calls) == check_binaries.EXE_ATTEMPTS


def test_committed_binaries_match_the_source_tree_statically(capsys):
    """真实入库件对真实源码: 任何平台都跑得了(exe 不执行)。"""
    assert check_binaries.main(["--static-only"]) == 0
    assert "[ok] win-x64: 2 个 exe" in capsys.readouterr().out


def test_static_only_never_executes_exe_and_still_detects_tampering(tmp_path, monkeypatch):
    """--static-only 是提交闸门/CI 的「不执行入库 exe」防线: 绿态与红态都不得调 run_exe。"""
    calls = []

    def forbid_exe(path):
        calls.append(path)
        raise AssertionError(f"--static-only 不得执行 exe: {path}")

    monkeypatch.setattr(check_binaries, "run_exe", forbid_exe)
    root = make_tree(tmp_path)
    bin_dir, _ = make_bin(root, build_info.fingerprint(root))
    argv = ["--static-only", "--source-root", str(root), "--bin-dir", str(bin_dir)]
    assert check_binaries.main(argv) == 0
    assert calls == []

    _write(root, "src/common/a.cpp", "int a() { return 42; }\n")
    assert check_binaries.main(argv) == 1
    assert calls == []

    _write(root, "src/common/a.cpp", "int a() { return 1; }\n")
    manifest = read_manifest(bin_dir)
    manifest["files"][0]["sha256"] = "f" * 64
    write_manifest(bin_dir, manifest)
    assert check_binaries.main(argv) == 1
    assert calls == []


@pytest.mark.skipif(sys.platform != "win32", reason="exe 只能在 Windows 上运行")
def test_committed_exes_report_build_info_on_windows():
    for exe, product in check_binaries.PRODUCTS.items():
        code, output = check_binaries.run_exe(TOOL / "bin" / "win-x64" / exe)
        assert code == 0, exe
        assert "\r" not in output, "--build-info 的行尾必须固定为 LF"
        info = check_binaries.parse_build_info(output)
        assert info["name"] == product
        assert info["version"] == build_info.read_version(TOOL)
        assert info["fingerprint"] == build_info.fingerprint(TOOL)
        assert info["toolchain"].startswith("MSVC ")
    assert check_binaries.main([]) == 0


# ---------------------------------------------------------------- package

def test_copy_if_changed_is_idempotent(tmp_path):
    src = _write(tmp_path, "src/a.exe", "one")
    dst = tmp_path / "bin" / "a.exe"
    assert package.copy_if_changed(src, dst) is True
    stamp = dst.stat().st_mtime_ns - 10**9
    os.utime(dst, ns=(stamp, stamp))
    assert package.copy_if_changed(src, dst) is False
    assert dst.stat().st_mtime_ns == stamp
    _write(tmp_path, "src/a.exe", "two")
    assert package.copy_if_changed(src, dst) is True and dst.read_bytes() == b"two"


def test_manifest_text_is_stable_lf_and_round_trips():
    manifest = {"schema": 1, "platform": "win-x64", "version": "0.1.0", "fingerprint": HEX64, "toolchain": TOOLCHAIN,
                "files": [{"path": "b.exe", "product": "b", "sha256": "0" * 64, "size": 2},
                          {"path": "a.exe", "product": "a", "sha256": "1" * 64, "size": 1}]}
    text = check_binaries.manifest_text(manifest)
    assert text == check_binaries.manifest_text(manifest)
    assert "\r" not in text and text.endswith("}\n") and text.count("\n") == 21
    assert json.loads(text) == manifest
    assert list(check_binaries.PRODUCTS) == sorted(check_binaries.PRODUCTS)


def test_collect_manifest_aggregates_both_exe_reports(tmp_path, monkeypatch):
    root = make_tree(tmp_path)
    bin_dir, reports = make_bin(root, build_info.fingerprint(root))
    monkeypatch.setattr(check_binaries, "run_exe", fake_runner(reports))
    manifest = package.collect_manifest(root, bin_dir)
    assert set(manifest) == {"schema", "platform", "version", "fingerprint", "toolchain", "files"}
    assert manifest["fingerprint"] == build_info.fingerprint(root)
    assert [f["path"] for f in manifest["files"]] == list(check_binaries.PRODUCTS)
    assert [f["sha256"] for f in manifest["files"]] == [hashlib.sha256((bin_dir / f).read_bytes()).hexdigest()
                                                        for f in check_binaries.PRODUCTS]
    exe = bin_dir / "global-traffic-monitor-cpp.exe"
    reports[exe] = build_info_text(name="global-traffic-monitor-cpp", fingerprint="e" * 64)
    with pytest.raises(package.PackageError):
        package.collect_manifest(root, bin_dir)
    # 两个 exe 自报一致, 但都不是当前源码的指纹(构建产物是旧的)
    other = bin_dir / "global-traffic-monitor-cpp-collector.exe"
    reports[other] = build_info_text(name="global-traffic-monitor-cpp-collector", fingerprint="e" * 64)
    with pytest.raises(package.PackageError):
        package.collect_manifest(root, bin_dir)
    # 源码改了, 构建产物也跟着变: 重新汇总成功
    _write(root, "src/common/a.cpp", "int a() { return 2; }\n")
    current = build_info.fingerprint(root)
    reports[exe] = build_info_text(name="global-traffic-monitor-cpp", fingerprint=current)
    reports[other] = build_info_text(name="global-traffic-monitor-cpp-collector", fingerprint=current)
    assert package.collect_manifest(root, bin_dir)["fingerprint"] == current


def test_package_main_offline_forwards_args_copies_and_is_idempotent(tmp_path, monkeypatch, capsys):
    root = make_tree(tmp_path)
    current = build_info.fingerprint(root)
    build_dir = tmp_path / "build" / "release"
    (build_dir / "bin").mkdir(parents=True)
    for exe, product in check_binaries.PRODUCTS.items():
        (build_dir / "bin" / exe).write_bytes(b"MZ-built-" + exe.encode())
    bin_dir = tmp_path / "staged" / "win-x64"
    reports = {bin_dir / exe: build_info_text(name=product, fingerprint=current)
               for exe, product in check_binaries.PRODUCTS.items()}
    seen: list[argparse.Namespace] = []

    def fake_build(args):
        seen.append(args)
        return build_dir

    monkeypatch.setattr(build, "build", fake_build)
    monkeypatch.setattr(check_binaries, "run_exe", fake_runner(reports))
    argv = ["--source-root", str(root), "--build-dir", str(build_dir), "--bin-dir", str(bin_dir), "--clean"]
    assert package.main(argv) == 0
    assert "copied 2 exe, manifest written" in capsys.readouterr().out
    assert len(seen) == 1
    assert seen[0].config == "release" and seen[0].clean is True
    assert seen[0].source_root == root.resolve() and seen[0].build_dir == build_dir
    for exe in check_binaries.PRODUCTS:
        assert (bin_dir / exe).read_bytes() == (build_dir / "bin" / exe).read_bytes()
    manifest = read_manifest(bin_dir)
    assert manifest["fingerprint"] == current and manifest["toolchain"] == TOOLCHAIN
    # 重复执行: 字节与 mtime 不变
    manifest_path = bin_dir / check_binaries.MANIFEST_NAME
    stamp = manifest_path.stat().st_mtime_ns - 10**9
    os.utime(manifest_path, ns=(stamp, stamp))
    assert package.main(argv) == 0
    assert "copied 0 exe, manifest unchanged" in capsys.readouterr().out
    assert manifest_path.stat().st_mtime_ns == stamp and read_manifest(bin_dir) == manifest
    # 核对失败: 原样透传 check_binaries.main 的非零退出码与参数
    checked: list[list[str]] = []

    def failing_check(extra=None):
        checked.append(list(extra or []))
        return 7

    monkeypatch.setattr(check_binaries, "main", failing_check)
    assert package.main(argv) == 7
    assert checked == [["--source-root", str(root), "--bin-dir", str(bin_dir)]]


def test_package_refuses_symlink_destination(tmp_path, monkeypatch):
    root = make_tree(tmp_path)
    current = build_info.fingerprint(root)
    build_dir = tmp_path / "build" / "release"
    (build_dir / "bin").mkdir(parents=True)
    for exe, product in check_binaries.PRODUCTS.items():
        (build_dir / "bin" / exe).write_bytes(b"MZ-built-" + exe.encode())
    bin_dir = tmp_path / "staged" / "win-x64"
    bin_dir.mkdir(parents=True)
    outside = _write(tmp_path, "outside.exe", "MZ-evil")
    try:
        (bin_dir / "global-traffic-monitor-cpp.exe").symlink_to(outside)
    except OSError:
        pytest.skip("当前环境不允许创建符号链接")
    monkeypatch.setattr(build, "build", lambda args: build_dir)
    monkeypatch.setattr(check_binaries, "run_exe",
                        fake_runner({bin_dir / exe: build_info_text(name=product, fingerprint=current)
                                     for exe, product in check_binaries.PRODUCTS.items()}))
    assert package.main(["--source-root", str(root), "--build-dir", str(build_dir), "--bin-dir", str(bin_dir)]) == 1
    assert outside.read_bytes() == b"MZ-evil"


# ---------------------------------------------------------------- coverage_gate

def cobertura_xml(lines: dict[str, list[int]]) -> str:
    classes = "".join(
        f'<class name="{Path(name).name}" filename="repo/tools/global-traffic-monitor-cpp/{name}" line-rate="0.5">'
        f"<methods/>{''.join(f'<line number="{n}" hits="{h}"/>' for n, h in hits)}</class>"
        for name, hits in lines.items())
    return ('<?xml version="1.0"?><coverage line-rate="0.5" lines-covered="1" lines-valid="2"><sources/>'
            f"<packages><package>{classes}</package></packages></coverage>")


def make_gate_tree(tmp_path) -> Path:
    root = tmp_path / "tool"
    _write(root, "src/common/a.cpp", "int a() { return 1; }\nint b() { return 0; }\n")
    _write(root, "src/common/b.cpp", "int c() { return 1; }\nint d() { return 0; }\n")
    _write(root, "src/common/gtm/e.hpp", "#pragma once\ninline int e() { return 0; }\n")
    return root


def write_threshold(root: Path, **fields) -> None:
    _write(root, "coverage-threshold.json", json.dumps({"schema": 1, **fields}) + "\n")


def gate(root: Path, xml: str, capsys) -> tuple[int, str]:
    report = _write(root, "coverage.xml", xml)
    code = coverage_gate.main(["--report", str(report), "--source-root", str(root)])
    return code, capsys.readouterr().out


def test_coverage_gate_pending_reports_only(tmp_path, capsys):
    root = make_gate_tree(tmp_path)
    write_threshold(root, status="pending", line_percent=None)
    xml = cobertura_xml({"src/common/a.cpp": [(1, 1), (2, 0)], "src/common/b.cpp": [(1, 1), (2, 1)]})
    code, out = gate(root, xml, capsys)
    assert code == 0 and "line 75.0% (covered 3 / valid 4)" in out and "pending" in out
    xml = cobertura_xml({"src/common/a.cpp": [(1, 1), (2, 0)], "src/common/b.cpp": [(1, 0), (2, 0)]})
    code, out = gate(root, xml, capsys)  # 覆盖率很低也只报不拦
    assert code == 0 and "line 25.0%" in out


def test_coverage_gate_enforced_passes_and_fails(tmp_path, capsys):
    root = make_gate_tree(tmp_path)
    xml = cobertura_xml({"src/common/a.cpp": [(1, 1), (2, 0)], "src/common/b.cpp": [(1, 1), (2, 1)]})
    write_threshold(root, status="enforced", line_percent=75)
    code, out = gate(root, xml, capsys)
    assert code == 0 and out.startswith("[ok]")
    write_threshold(root, status="enforced", line_percent=80)
    code, out = gate(root, xml, capsys)
    assert code == 1 and out.startswith("[FAIL]") and "低于阈值 80.0%" in out
    # 未舍入比率判定: 2/3 = 66.66.. 低于 66.7
    xml = cobertura_xml({"src/common/a.cpp": [(1, 1), (2, 0)], "src/common/b.cpp": [(1, 1)]})
    write_threshold(root, status="enforced", line_percent=66.7)
    code, out = gate(root, xml, capsys)
    assert code == 1 and "line 66.7%" in out
    write_threshold(root, status="enforced", line_percent=66.6)
    assert gate(root, xml, capsys)[0] == 0


@pytest.mark.parametrize("xml,needle", [
    (cobertura_xml({"src/common/a.cpp": [(1, 1)]}), "报告里没有 src/common/b.cpp"),
    (cobertura_xml({"src/common/b.cpp": [(1, 1)]}), "报告里没有 src/common/a.cpp"),
    (cobertura_xml({"src/common/a.cpp": [(1, 1)], "src/common/b.cpp": [(1, 1)],
                    "src/common/gone.cpp": [(1, 1)]}), "不在源码里"),
    (cobertura_xml({"src/other/x.cpp": [(1, 1)]}), "报告里没有 src/common/a.cpp"),
    ("<coverage><packages/></coverage>", "没有有效行"),
])
def test_coverage_gate_fails_closed_on_incomplete_report(tmp_path, capsys, xml, needle):
    root = make_gate_tree(tmp_path)
    write_threshold(root, status="pending", line_percent=None)
    code, out = gate(root, xml, capsys)
    assert code == 1 and needle in out


@pytest.mark.parametrize("fields", [
    {"status": "unknown", "line_percent": 80},
    {"status": "enforced", "line_percent": None},
    {"status": "enforced", "line_percent": "80"},
    {"status": "enforced", "line_percent": 101},
    {"status": "enforced", "line_percent": True},
])
def test_coverage_gate_exits_2_on_bad_threshold_or_report(tmp_path, capsys, fields):
    root = make_gate_tree(tmp_path)
    write_threshold(root, **fields)
    xml = cobertura_xml({"src/common/a.cpp": [(1, 1)], "src/common/b.cpp": [(1, 1)]})
    code, out = gate(root, xml, capsys)
    assert code == 2 and out == ""
    write_threshold(root, status="pending", line_percent=None)
    assert gate(root, "not xml", capsys)[0] == 2
    assert gate(root, "<report/>", capsys)[0] == 2
    missing = coverage_gate.main(["--report", str(tmp_path / "nope.xml"), "--source-root", str(root)])
    assert missing == 2
    # 缺阈值文件
    assert coverage_gate.main(["--report", str(_write(root, "c.xml", cobertura_xml({"src/common/a.cpp": [(1, 1)]}))),
                               "--source-root", str(root), "--threshold", str(tmp_path / "no-threshold.json")]) == 2


def test_coverage_gate_exits_2_on_malformed_hits_and_duplicate_class(tmp_path, capsys):
    root = make_gate_tree(tmp_path)
    write_threshold(root, status="pending", line_percent=None)
    bad_hits = ('<coverage><packages><package>'
                '<class name="a" filename="repo/tools/global-traffic-monitor-cpp/src/common/a.cpp">'
                '<line number="1" hits="abc"/></class>'
                '</package></packages></coverage>')
    report = _write(root, "coverage.xml", bad_hits)
    assert coverage_gate.main(["--report", str(report), "--source-root", str(root)]) == 2
    assert "非法 hits" in capsys.readouterr().err
    dup_class = cobertura_xml({"src/common/a.cpp": [(1, 1)]}).replace(
        "</package></packages>",
        '<class name="a2" filename="repo/tools/global-traffic-monitor-cpp/src/common/a.cpp">'
        '<line number="2" hits="1"/></class></package></packages>')
    assert coverage_gate.main(["--report", str(_write(root, "coverage.xml", dup_class)),
                               "--source-root", str(root)]) == 2
    assert "出现多次" in capsys.readouterr().err


def test_committed_threshold_file_is_the_pending_sentinel():
    threshold = coverage_gate.load_threshold(TOOL / "coverage-threshold.json")
    assert threshold["status"] == "pending" and threshold["line_percent"] is None


# ---------------------------------------------------------------- build (no toolchain)

def test_build_dir_refuses_source_tree_locations(tmp_path):
    root = make_tree(tmp_path)
    assert build.build_dir_for(root, "release", None) == (root / "build" / "release").resolve()
    assert build.build_dir_for(root, "debug", tmp_path / "elsewhere") == (tmp_path / "elsewhere").resolve()
    for bad in (root, tmp_path, root / "src" / "build", root / "vendor" / "x", root / "bin" / "x", root / "tests"):
        with pytest.raises(build.BuildError):
            build.build_dir_for(root, "release", bad)


def test_clean_only_removes_cmake_build_dirs(tmp_path):
    plain = _write(tmp_path, "plain/keep.txt", "x").parent
    with pytest.raises(build.BuildError):
        build.clean(plain)
    assert (plain / "keep.txt").exists()
    build.clean(tmp_path / "missing")  # 不存在: 无事发生
    cmake_dir = _write(tmp_path, "cm/CMakeCache.txt", "").parent
    build.clean(cmake_dir)
    assert not cmake_dir.exists()


def test_clean_retries_transient_file_locks(tmp_path, monkeypatch):
    cmake_dir = _write(tmp_path, "cm2/CMakeCache.txt", "").parent
    real_rmtree = shutil.rmtree
    attempts = []

    def flaky(path, *args, **kwargs):
        attempts.append(path)
        if len(attempts) == 1:
            raise PermissionError(32, "locked")
        return real_rmtree(path, *args, **kwargs)

    monkeypatch.setattr(build.time, "sleep", lambda seconds: None)
    monkeypatch.setattr(build.shutil, "rmtree", flaky)
    build.clean(cmake_dir)
    assert not cmake_dir.exists() and len(attempts) == 2


def test_capture_dev_env_parses_implicit_vars_and_detects_failure(monkeypatch):
    calls = []

    def fake_run(cmd, **kwargs):
        calls.append((cmd, kwargs))
        return SimpleNamespace(stdout=b"=C:=C:\\dir\r\nVCINSTALLDIR=C:\\VS\\VC\\\r\nPATH=C:\\bin\r\n", stderr=b"")

    monkeypatch.setattr(build, "subprocess", SimpleNamespace(run=fake_run))
    env = build.capture_dev_env(Path("C:\\VS\\VC\\Auxiliary\\Build\\vcvars64.bat"))
    assert "=C:" not in env and env["VCINSTALLDIR"] == "C:\\VS\\VC\\" and env["PATH"] == "C:\\bin"
    assert len(calls) == 1 and "vcvars64.bat" in calls[0][0] and calls[0][1]["shell"] is True

    def failing(cmd, **kwargs):
        return SimpleNamespace(stdout=b"PATH=C:\\bin\r\n", stderr=b"bad vcvars")

    monkeypatch.setattr(build, "subprocess", SimpleNamespace(run=failing))
    with pytest.raises(build.BuildError, match="vcvars64 初始化失败"):
        build.capture_dev_env(Path("vcvars64.bat"))


def test_normalize_windows_path_keeps_order_dedupes_and_adds_system_dirs():
    sys_root = r"C:\Windows"
    raw = (r"C:\Program Files\Git\cmd;C:\Users\me\.local\bin;"
           r"C:\WINDOWS\System32;;C:\Program Files\Git\cmd")
    entries = build._normalize_windows_path(raw, sys_root).split(";")
    # 混合大小写的 System32 已满足要求(Windows 查找大小写不敏感); 只前置 Wbem 与系统根,
    # 原条目保持相对顺序与原样拼写。
    assert entries == [
        r"C:\Windows\System32\Wbem",
        sys_root,
        r"C:\Program Files\Git\cmd",
        r"C:\Users\me\.local\bin",
        r"C:\WINDOWS\System32",
    ]
    # 空 PATH 只补系统目录, 顺序固定。
    assert build._normalize_windows_path(";;", sys_root).split(";") == [
        r"C:\Windows\System32", r"C:\Windows\System32\Wbem", sys_root,
    ]


def test_capture_dev_env_passes_normalized_env_without_mutating_global(monkeypatch):
    original_path = r"C:\Program Files\Git\cmd;C:\Users\me\.local\bin"
    monkeypatch.setenv("PATH", original_path)
    seen: dict[str, object] = {}

    def fake_run(cmd, **kwargs):
        seen.update(kwargs)
        return SimpleNamespace(stdout=b"VCINSTALLDIR=C:\\VS\\VC\\\r\nPATH=C:\\bin\r\n", stderr=b"")

    monkeypatch.setattr(build, "subprocess", SimpleNamespace(run=fake_run))
    env = build.capture_dev_env(Path("C:\\VS\\VC\\Auxiliary\\Build\\vcvars64.bat"))
    assert env["VCINSTALLDIR"] == "C:\\VS\\VC\\" and env["PATH"] == "C:\\bin"
    assert seen["shell"] is True and seen["timeout"] == 600 and seen["check"] is False
    if os.name == "nt":
        child_env = seen["env"]
        assert isinstance(child_env, dict)
        sys_root = next((v for k, v in os.environ.items()
                         if k.upper() == "SYSTEMROOT"), r"C:\Windows").rstrip("\\")
        entries = child_env["PATH"].split(";")
        assert entries[:3] == [
            f"{sys_root}\\System32", f"{sys_root}\\System32\\Wbem", sys_root,
        ]
        assert entries[3:] == [r"C:\Program Files\Git\cmd", r"C:\Users\me\.local\bin"]
        # 当前进程 PATH 不动; 子进程 env 是独立副本, 改它不影响全局。
        assert os.environ["PATH"] == original_path
        child_env["PATH"] = "mutated"
        assert os.environ["PATH"] == original_path
    else:
        # 非 Windows: 子进程原样继承父环境。
        assert seen["env"] is None


@pytest.mark.skipif(os.name != "nt", reason="real vcvars64 needs a Windows VS toolchain")
def test_capture_dev_env_stripped_path_still_resolves_sdk(monkeypatch):
    vs = build.find_vs()
    if vs is None:
        pytest.skip("no VS install available")
    # 复现当初漏掉 SDK 目录的裁剪后 agent shell PATH。
    monkeypatch.setenv("PATH", r"C:\Program Files\Git\cmd;C:\Users\me\.local\bin")
    dev_env = build.capture_dev_env(vs / build.VCVARS64)
    sdk_keys = sorted(k for k in dev_env if SDK_KEY_RE.match(k))
    assert len(sdk_keys) >= 8, f"裁剪 PATH 下 SDK 键缺失: {sdk_keys}"
    for key in ("WindowsSdkDir", "WindowsSdkVerBinPath", "WindowsSdkBinPath", "UniversalCRTSdkDir"):
        assert key in dev_env, f"{key} 缺失: {sdk_keys}"



def test_find_tools_rejects_old_cmake(tmp_path, monkeypatch):
    toolbin = tmp_path / "toolbin"
    toolbin.mkdir()
    cmake = _write(toolbin, "cmake.exe", "fake")
    ninja = _write(toolbin, "ninja.exe", "fake")
    env = {"PATH": str(toolbin)}

    def fake_run(cmd, **kwargs):
        assert cmd[0].lower() == str(cmake).lower() and cmd[1:] == ["--version"]
        return SimpleNamespace(stdout="cmake version 3.26.4\n", returncode=0)

    monkeypatch.setattr(build, "subprocess", SimpleNamespace(run=fake_run))
    with pytest.raises(build.BuildError, match="CMake 太旧"):
        build.find_tools(None, env)

    monkeypatch.setattr(build, "subprocess",
                        SimpleNamespace(run=lambda cmd, **kw: SimpleNamespace(stdout="cmake version 3.27.9\n")))
    assert build.find_tools(None, env) == (cmake, ninja)


def test_build_configure_build_ctest_sequence(tmp_path, monkeypatch):
    root = make_tree(tmp_path)
    toolbin = tmp_path / "toolbin"
    toolbin.mkdir()
    cmake = _write(toolbin, "cmake.exe", "fake")
    _write(toolbin, "ninja.exe", "fake")
    ctest = _write(toolbin, "ctest.exe", "fake")
    env = {"PATH": str(toolbin)}
    calls: list[list[str]] = []

    def fake_run(cmd, **kwargs):
        calls.append(list(cmd))
        assert kwargs["env"] == env
        return SimpleNamespace(returncode=0)

    monkeypatch.setattr(build, "find_vs", lambda: None)
    monkeypatch.setattr(build, "build_environment", lambda vs: env)
    monkeypatch.setattr(build, "find_tools", lambda vs, e: (cmake, toolbin / "ninja.exe"))
    monkeypatch.setattr(build, "subprocess", SimpleNamespace(run=fake_run))
    out_dir = tmp_path / "out"
    build.build(build.parser().parse_args(["--source-root", str(root), "--build-dir", str(out_dir),
                                           "--config", "relwithdebinfo", "--parallel", "2", "--test"]))
    assert len(calls) == 3
    configure, compile_cmd, test_cmd = calls
    assert configure[:2] == [str(cmake), "-S"] and str(root) in configure and str(out_dir) in configure
    assert "-G" in configure and "Ninja" in configure
    assert f"-DCMAKE_MAKE_PROGRAM={toolbin / 'ninja.exe'}" in configure
    assert "-DCMAKE_BUILD_TYPE=RelWithDebInfo" in configure
    assert f"-DPython3_EXECUTABLE={sys.executable}" in configure
    assert compile_cmd == [str(cmake), "--build", str(out_dir), "--parallel", "2"]
    assert test_cmd == [str(ctest), "--test-dir", str(out_dir), "--output-on-failure"]

    calls.clear()
    build.build(build.parser().parse_args(["--source-root", str(root), "--build-dir", str(out_dir)]))
    assert len(calls) == 2 and "-DCMAKE_BUILD_TYPE=Release" in calls[0]

    monkeypatch.setattr(build, "subprocess",
                        SimpleNamespace(run=lambda cmd, **kw: SimpleNamespace(returncode=1)))
    with pytest.raises(build.BuildError, match="configure 失败"):
        build.build(build.parser().parse_args(["--source-root", str(root), "--build-dir", str(out_dir)]))


# ---------------------------------------------------------------- drift guards

def test_cmake_and_ci_reference_the_scripts_and_products():
    cmake = (TOOL / "CMakeLists.txt").read_text(encoding="utf-8")
    assert 'scripts/build_info.py" list' in cmake, "指纹输入清单必须取自 build_info.py"
    assert 'scripts/build_info.py" header' in cmake
    assert "MultiThreaded$<$<CONFIG:Debug>:Debug>" in cmake, "静态 CRT 经 CMAKE_MSVC_RUNTIME_LIBRARY 设置"
    for folder, product in (("orchestrator", "global-traffic-monitor-cpp"),
                            ("collector", "global-traffic-monitor-cpp-collector")):
        assert f"add_executable({product} " in cmake, product
        assert product in check_binaries.PRODUCTS.values()
        main_cpp = (TOOL / "src" / folder / "main.cpp").read_text(encoding="utf-8")
        if folder == "orchestrator":
            # 编排层入口走 run_orchestrator_cli; 产品名落在 orchestrator_cli.cpp
            # 的 build-info 输出里, 不再绑定旧的 cli::run 入口形态。
            assert "gtm::orch::run_orchestrator_cli(" in main_cpp, \
                "orchestrator/main.cpp 未走 run_orchestrator_cli 入口"
            cli_cpp = (TOOL / "src" / "orchestrator" / "orchestrator_cli.cpp").read_text(encoding="utf-8")
            assert f'print_build_info(out, info, "{product}")' in cli_cpp, \
                "orchestrator build-info 产品名与目标名不一致"
        else:
            assert f'gtm::collector::run(argc, argv, "{product}")' in main_cpp, \
                f"{folder}/main.cpp 的产品名与目标名不一致"
    assert set(check_binaries.PRODUCTS.values()) == {"global-traffic-monitor-cpp", "global-traffic-monitor-cpp-collector"}
    ci = (ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    job = ci.split("  gtm-cpp:", 1)[1]
    for needle in ("opencppcoverage --version=0.9.9.0", "--source=https://community.chocolatey.org/api/v2/",
                   "--checksum=882ef262705e08abfe4bb700c649fd0868fc9af75969a64f4816a5d6ddd6ec9d",
                   "--checksum-type=sha256",
                   "scripts/build.py --config relwithdebinfo --parallel 2 --test",
                   "scripts/coverage_gate.py --report build/relwithdebinfo/coverage.xml",
                   "scripts/check_binaries.py --static-only"):
        assert needle in job, needle
    assert "relwithdebinfo" in build.BUILD_TYPES and build.BUILD_TYPES["relwithdebinfo"] == "RelWithDebInfo"
