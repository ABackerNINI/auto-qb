"""venv 路径自愈 —— 本地复制 clone 后把串到源 clone 的路径/壳拉回本 clone。

问题(实测 2026-12-17, 2026-12-19 补 console-script 壳): uv + hatchling 的 editable 安装与
console-script 入口都会在 .venv 里写**绝对路径** ——
  Windows: .venv/Lib/site-packages/_editable_impl_auto_qb.pth  第一行 = <clone>/src
            .venv/Lib/site-packages/auto_qb-*.dist-info/direct_url.json  url = file:///<clone>
            .venv/Scripts/*.exe (uv trampoline 二进制) 内嵌 <clone>/.venv/Scripts/python.exe
  POSIX:   .venv/lib/python*/site-packages/ 下同; .venv/bin/* 首行 shebang 写死 <clone>/.venv/bin/python
本地复制目录造 clone 时这些路径不随目录移动, 仍指向源 clone —— 于是 `uv run python` 虽按 cwd
用对了本 clone 的解释器(sys.prefix 是本 clone/.venv), 但:
  - editable pth/direct_url 仍指源 clone → `uv run python` import 到源 clone 的 src;
  - console-script 壳(.venv/Scripts/pytest.exe 等)内嵌源 clone 的 python.exe →
    连 `uv run pytest` 都拉起源 clone 的 python 与 site-packages(sys.prefix 也是源 clone)。
表现为「解释器路径出现另一 clone 的 venv / 代码串到别的 clone」。

修法(两类分开):
  - editable 元数据 stale: 跑一次 `uv sync` 即重写 pth 与 direct_url 到当前 root(隔离实验验证过);
  - console-script 壳 stale: 普通 `uv sync` 不校验/不重建已存在的 trampoline 壳, 必须
    `uv sync --reinstall`(或 --reinstall-package) 才会重写内嵌 python 路径。
本脚本纯标准库 —— venv 坏掉时不能依赖里面有 auto_qb 或任何第三方包。

判据(保守): 只有**明确发现路径/壳内嵌解释器落在本 clone 之外**才动手; 缺 .venv /
缺相关元数据与壳 / 路径本就正确 → 一律判健康、零动作(首次装环境是 env.sync 的职责)。

接口:
  python heal_venv.py [--root PATH] [--check] [--quiet]
  退出码: 0 健康或已修复 · 1 出错(检测/uv sync 失败) · --check 下 3 = 需修复(不改)
  --quiet 静默一切输出(供 my-commit-flow.sync 静默调用时吞掉, 输出契约不受影响)

## 测试计划
- test_healthy_when_pth_inside_root      pth 指向本 clone/src → 健康, 不跑 uv sync
- test_stale_when_pth_points_other_clone pth 指向另一 clone → 需修复; heal 跑 uv sync 后复检健康
- test_stale_direct_url_detected         direct_url.json 指向另一 clone → 也能抓出
- test_trampoline_exe_points_other_clone_detected  exe 内嵌别的 clone python.exe → stale_scripts 抓出
- test_trampoline_exe_inside_root_healthy         exe 内嵌本 clone python.exe → 健康
- test_exe_without_embedded_venv_path_ignored     普通 exe(无内嵌 venv 路径) → 不误报
- test_posix_script_shebang_stale_detected        POSIX shebang 指向别的 clone → 抓出
- test_posix_script_shebang_inside_root_healthy   POSIX shebang 指向本 clone → 健康
- test_heal_trampoline_runs_reinstall_and_verifies 壳 stale 走 uv sync --reinstall 且复检愈合
- test_heal_trampoline_still_stale_returns_1       reinstall 后壳仍 stale → 退出码 1
- test_both_meta_and_trampoline_stale_uses_reinstall 两类同时 stale → 走 --reinstall 一次修两类
- test_check_trampoline_stale_exit_3_no_fix        --check 下壳 stale → 3 且不动文件
- test_missing_venv_is_healthy           无 .venv → 健康, 零动作(幂等/保守)
- test_check_mode_never_fixes            --check 只报状态(3=需修复), 绝不跑 uv sync
- test_posix_site_packages_layout        lib/python*/site-packages 布局同样识别
- test_quiet_emits_nothing               --quiet 两个流都无输出
- test_uv_sync_failure_returns_1         uv sync 非 0 → 退出码 1, 不谎报成功
- test_encoded_and_posix_direct_url      %20 编码路径 / POSIX file URL 解码后正确判定(F1/F8)
- test_non_editable_direct_url_ignored   dir_info.editable 非真 → 不当 stale(F2)
- test_unc_absolute_path_detected        UNC 绝对路径(\\\\server\\share) 被识别(F3)
- test_real_runner_contract             _real_runner 真实现: argv/cwd/timeout 透传 + quiet 静默(F4/F7)
- test_timeout_runner_returns_1          runner 抛 TimeoutExpired → 退出码 1(F9)
- test_check_stale_exit_is_literal_3     check_only stale → 字面退出码 3, 端到端 main 验证(F6)
"""
from __future__ import annotations

import argparse
import glob
import json
import os
import re
import subprocess
import sys
import urllib.parse
import urllib.request
from pathlib import Path

DEFAULT_TIMEOUT = 600  # uv sync 最坏情况(冷缓存首次装); 健康路径根本不触发
STALE_EXIT = 3

# uv trampoline 把创建时 venv 的 python.exe 绝对路径以裸字节写进 exe(与 tests 守阵同口径)。
_TRAMPOLINE_WIN = re.compile(
    r"[A-Za-z]:\\[^\x00-\x1f\x22\x3c\x3e]*?\.venv\\Scripts\\python\.exe", re.IGNORECASE
)
# POSIX console script 首行 shebang: #!/<clone>/.venv/bin/python(允许 python3 / python3.13 形态)。
_TRAMPOLINE_POSIX = re.compile(r"^#!\s*(\S+?/\.venv/bin/python[0-9.]*)\s*$")


def default_root() -> Path:
    """本脚本在 <root>/.commands/env/scripts/heal_venv.py —— parents[3] 即仓库根。"""
    return Path(__file__).resolve().parents[3]


def _norm(path) -> str:
    """路径归一: 统一分隔符 + (Windows)大小写, 供跨盘符/斜杠形态比较。"""
    sep = os.sep
    return os.path.normcase(os.path.normpath(str(path).replace("/", sep).replace("\\", sep)))


def _within(path: str, root: Path) -> bool:
    """path 是否落在 root 之内(含 root 本身)。跨盘符 commonpath 抛 ValueError → 不在内。"""
    try:
        return os.path.commonpath([_norm(path), _norm(root)]) == _norm(root)
    except ValueError:
        return False


def _is_absolute(text: str) -> bool:
    """认 Windows 盘符绝对路径、UNC(//server/share 或 \\\\server\\share) 与 POSIX 绝对路径。"""
    return (bool(re.match(r"^[A-Za-z]:[\\/]", text)) or text.startswith("/") or text.startswith("\\\\"))


def site_packages_dirs(root: Path) -> list[Path]:
    """Windows(Lib/site-packages) 与 POSIX(lib/python*/site-packages) 两种布局都扫。"""
    found: list[Path] = []
    for pattern in (
        "Lib/site-packages",
        "lib/python*/site-packages",
        "lib/site-packages",
    ):
        found.extend(Path(p) for p in glob.glob(str(root / ".venv" / pattern)))
    return [p for p in found if p.is_dir()]


def _file_url_to_path(url: str) -> str | None:
    """file:///<clone> → <clone> 路径串; 非 file URL 返回 None。

    uv 把空格/非 ASCII 编成 %20/%XX, 必须先 unquote 才等于真实 root,
    否则含空格/中文的 clone 恒判 stale(F1/major)。
    """
    m = re.match(r"^file:///(.+)$", url)
    if not m:
        return None
    raw = urllib.parse.unquote(m.group(1))
    if re.match(r"^[A-Za-z]:", raw):  # Windows: C:/...
        return raw
    if raw.startswith("\\\\"):  # UNC: //server/share (unquote 后是 \\\\server...)
        return raw
    return "/" + raw.lstrip("/")  # POSIX: /home/...


def stale_paths(root: Path) -> list[str]:
    """返回所有落在 root 之外的 editable 绝对路径(去重)。空列表 = 健康。"""
    stale: list[str] = []
    for sp in site_packages_dirs(root):
        for pth in sorted(sp.glob("*editable*.pth")):
            try:
                lines = pth.read_text(encoding="utf-8", errors="replace").splitlines()
            except OSError:
                continue
            for line in lines:
                line = line.strip()
                if line and _is_absolute(line) and not _within(line, root) and line not in stale:
                    stale.append(line)
        for du in sorted(sp.glob("*.dist-info/direct_url.json")):
            try:
                data = json.loads(du.read_text(encoding="utf-8", errors="replace"))
            except (OSError, ValueError, AttributeError):
                continue
            if not isinstance(data, dict):
                continue
            # 只认 editable 安装(F2): 普通 file:// 本地依赖/wheel 不是本机制的产物,
            # 误判会反复触发 uv sync。fixture 写了 editable:true 但旧代码没读。
            info = data.get("dir_info")
            if not (isinstance(info, dict) and info.get("editable") is True):
                continue
            url = data.get("url", "")
            path = _file_url_to_path(url) if isinstance(url, str) else None
            if path and _is_absolute(path) and not _within(path, root) and path not in stale:
                stale.append(path)
    return stale


def stale_scripts(root: Path) -> list[str]:
    """返回内嵌解释器指向本 clone 之外的 console-script 壳(去重)。空列表 = 健康。

    Windows: `.venv/Scripts/*.exe` 是 uv trampoline 二进制, 内嵌创建时 venv 的绝对 python.exe;
    POSIX:   `.venv/bin/*` 的首行 shebang 写死 venv/bin/python 绝对路径。
    判据保守: 壳里没写本机制路径(普通 exe / 非 console script)或内嵌就是本 clone → 不报。
    """
    stale: list[str] = []
    win_python = _norm(root / ".venv" / "Scripts" / "python.exe")
    for raw_exe in sorted(glob.glob(str(root / ".venv" / "Scripts" / "*.exe"))):
        exe = Path(raw_exe)
        try:
            blob = exe.read_bytes().decode("latin-1")
        except OSError:
            continue
        for target in _TRAMPOLINE_WIN.findall(blob):
            if _norm(target) != win_python:
                item = f"{exe.name} -> {target}"
                if item not in stale:
                    stale.append(item)
    posix_python = _norm(root / ".venv" / "bin" / "python")
    for raw_script in sorted(glob.glob(str(root / ".venv" / "bin" / "*"))):
        script = Path(raw_script)
        try:
            if script.is_symlink() or not script.is_file():
                continue
            with script.open("rb") as fh:
                head = fh.read(4096).decode("utf-8", errors="replace").splitlines()
        except OSError:
            continue
        if not head:
            continue
        m = _TRAMPOLINE_POSIX.match(head[0])
        if not m:
            continue
        target = m.group(1)
        tn = _norm(target)
        same_dir = os.path.dirname(tn) == os.path.dirname(posix_python)
        if not (same_dir and os.path.basename(tn).startswith("python")):
            item = f"{script.name} -> {target}"
            if item not in stale:
                stale.append(item)
    return stale


def heal(
    root: Path,
    *,
    runner=None,
    timeout: int = DEFAULT_TIMEOUT,
    quiet: bool = False,
    check_only: bool = False,
) -> int:
    """检测 + (非 check 模式)按需修复。返回退出码; runner 可注入供测试替身。

    runner 签名: runner(argv: list[str], cwd: str, timeout: int) -> int (子进程 returncode)。
    """
    root = Path(root).resolve()
    meta_stale = stale_paths(root)
    script_stale = stale_scripts(root)
    stale = meta_stale + script_stale
    if not stale:
        if not quiet:
            print("venv 路径正常, 无需修复")
        return 0
    if check_only:
        if not quiet:
            print("需修复: venv 路径/壳内嵌解释器指向本 clone 之外 → " + ", ".join(stale))
        return STALE_EXIT
    # 两类修复不同: 普通 uv sync 只重写 editable 元数据, 不重建已存在的 trampoline 壳;
    # 壳 stale 必须 --reinstall(uv 校验包完整性时不管旧 exe 里写死的 python 路径)。
    argv = ["uv", "sync", "--reinstall"] if script_stale else ["uv", "sync"]
    if not quiet:
        reason = "console-script 壳内嵌解释器" if script_stale else "editable 路径"
        print(f"检测到 {reason} 串到本 clone 之外, 执行 {' '.join(argv)} 修复: " + ", ".join(stale))
    # 注入 runner 保持三参数签名; 真 runner 用 lambda 闭包带上 quiet(F4)。
    run = runner or (lambda a, c, t: _real_runner(a, c, t, quiet))
    try:
        rc = run(argv, str(root), timeout)
    except (OSError, subprocess.TimeoutExpired) as exc:
        if not quiet:
            print(f"[STOP] {' '.join(argv)} 修复失败: {exc}", file=sys.stderr)
        return 1
    if rc != 0:
        if not quiet:
            print(f"[STOP] {' '.join(argv)} 非 0 退出({rc}), 路径未修复", file=sys.stderr)
        return 1
    remaining = stale_paths(root) + stale_scripts(root)
    if remaining:
        if not quiet:
            print("[STOP] 自愈后仍指向本 clone 之外: " + ", ".join(remaining), file=sys.stderr)
        return 1
    if not quiet:
        print("已自愈: venv 路径/壳内嵌解释器现已指向本 clone")
    return 0


def _real_runner(argv: list[str], cwd: str, timeout: int, quiet: bool = False) -> int:
    proc = subprocess.run(
        argv,
        cwd=cwd,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        timeout=timeout,
        encoding="utf-8",
        errors="replace",
    )
    if proc.returncode != 0 and not quiet:
        # 把失败原因透出(stderr), 供手动排障; quiet 下完全静默(F4)。
        # sync 静默调用时本就被 PIPE 吞, 但独立 --quiet 调用也必须无输出。
        tail = (proc.stderr or proc.stdout or "").strip().splitlines()
        if tail:
            print("uv sync: " + tail[-1], file=sys.stderr)
    return proc.returncode


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", default=None, help="仓库根(默认从脚本位置推)")
    parser.add_argument("--check", action="store_true", help="只检测: 0 健康 / 3 需修复; 不改任何东西")
    parser.add_argument("--quiet", action="store_true", help="静默输出(供 sync 调用)")
    args = parser.parse_args(sys.argv[1:] if argv is None else argv)
    root = Path(args.root).resolve() if args.root else default_root()
    return heal(root, check_only=args.check, quiet=args.quiet)


if __name__ == "__main__":
    raise SystemExit(main())
