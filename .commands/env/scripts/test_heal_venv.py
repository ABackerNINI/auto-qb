"""heal_venv.py 单测 —— 纯标准库的 venv 路径/壳自愈(本地复制 clone 场景)。

全部用临时目录造 .venv 骨架(不碰本 clone 真 venv), uv sync 用注入 runner 替身,
既验证「检测准确率」也验证「修复动作与幂等」, 且不真跑 uv / 不联网。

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
- test_missing_venv_is_healthy           无 .venv → 健康, 零动作
- test_check_mode_never_fixes            --check 只报状态(3=需修复), 绝不跑 uv sync
- test_posix_site_packages_layout        lib/python*/site-packages 布局同样识别
- test_quiet_emits_nothing               --quiet 两个流都无输出
- test_uv_sync_failure_returns_1         uv sync 非 0 → 退出码 1, 不谎报成功
- test_still_stale_after_sync_returns_1  uv sync 成功但路径未变 → 退出码 1(自证未过)
- test_cli_main_dispatch                 main() 参数解析: --root/--check/--quiet 到达 heal
- test_encoded_direct_url_decoded        direct_url 的 %20/%XX 编码路径解码后判 stale(F1/major)
- test_non_editable_direct_url_ignored   dir_info.editable 非真 → 不纳入 stale(F2)
- test_unc_absolute_path_detected        UNC(\\\\server\\share\\src) 被识别为绝对路径(F3)
- test_posix_direct_url_detected         file:///home/other/src 的 POSIX 分支判 stale(F8)
- test_real_runner_contract             monkeypatch subprocess.run 钉 argv/cwd/timeout + quiet 静默(F4/F7)
- test_timeout_runner_returns_1          runner 抛 TimeoutExpired → 退出码 1 且 quiet 无输出(F9)
- test_cross_drive_stale                 root 在 C:、pth 指向 D: → ValueError 分支判 stale 不抛(F10)
- test_check_stale_exit_is_literal_3     --check stale 端到端 main 断言字面 3 且文件未改(F6)
- test_default_runner_closure_passes_quiet  不注入 runner 走 heal→闭包→_real_runner 全链路; fake rc=3+stderr 使 quiet 断言非恒真, 钉 argv/cwd/timeout/quiet(r2-N2/F11)
"""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import heal_venv as h  # noqa: E402


def _make_root(base: Path, name: str, *, pth=None, du_url=None, layout="win", du_editable=True) -> Path:
    """造一个假 clone root + .venv 骨架; pth/du_url 为 None 表示不写该文件。"""
    root = base / name
    sub = "Lib/site-packages" if layout == "win" else "lib/python3.13/site-packages"
    sp = root / ".venv" / sub
    sp.mkdir(parents=True, exist_ok=True)
    if pth is not None:
        (sp / "_editable_impl_auto_qb.pth").write_text(pth + "\n", encoding="utf-8")
    if du_url is not None:
        di = sp / "auto_qb-0.2.0.dist-info"
        di.mkdir(exist_ok=True)
        (di / "direct_url.json"
        ).write_text(json.dumps({
            "url": du_url,
            "dir_info": {
                "editable": du_editable
            }
        }), encoding="utf-8")
    return root


def _sp(root: Path, layout="win") -> Path:
    sub = "Lib/site-packages" if layout == "win" else "lib/python3.13/site-packages"
    return root / ".venv" / sub


def _add_exe(root: Path, name: str, embedded: str | None) -> Path:
    """造一个假 uv trampoline exe: 可选在二进制里内嵌裸 python 路径(同真 uv 形态)。"""
    scripts = root / ".venv" / "Scripts"
    scripts.mkdir(parents=True, exist_ok=True)
    path = scripts / name
    payload = b"MZfake"
    if embedded is not None:
        payload += b"__main__.py#!" + embedded.encode("latin-1") + b"\x00PK"
    path.write_bytes(payload)
    return path


def _add_posix_script(root: Path, name: str, shebang: str | None) -> Path:
    """造一个假 POSIX console script: 首行 shebang 可写死另一个 venv 的 python 路径。"""
    bindir = root / ".venv" / "bin"
    bindir.mkdir(parents=True, exist_ok=True)
    path = bindir / name
    text = f"#!{shebang}\nprint('x')\n" if shebang else "print('no shebang')\n"
    path.write_text(text, encoding="utf-8")
    return path


class DetectionTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.base = Path(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()

    def test_healthy_when_pth_inside_root(self):
        root = _make_root(self.base, "ok", pth=str(self.base / "ok" / "src"))
        self.assertEqual(h.stale_paths(root), [])

    def test_stale_when_pth_points_other_clone(self):
        root = _make_root(self.base, "copy", pth="C:/Projects/zcode/auto-qb-zc-c1/src")
        stale = h.stale_paths(root)
        self.assertEqual(len(stale), 1)
        self.assertIn("auto-qb-zc-c1", stale[0])

    def test_stale_direct_url_detected(self):
        root = _make_root(
            self.base,
            "du",
            pth=str(self.base / "du" / "src"),
            du_url="file:///C:/Projects/zcode/auto-qb-zc-c1",
        )
        stale = h.stale_paths(root)
        self.assertEqual(len(stale), 1)
        self.assertIn("auto-qb-zc-c1", stale[0])

    def test_missing_venv_is_healthy(self):
        self.assertEqual(h.stale_paths(self.base / "none"), [])

    def test_posix_site_packages_layout(self):
        root = _make_root(self.base, "posix", pth="/home/other/src", layout="posix")
        self.assertEqual(len(h.stale_paths(root)), 1)

    def test_posix_healthy_inside_root(self):
        root = _make_root(self.base, "posix-ok", pth=str(self.base / "posix-ok" / "src"), layout="posix")
        self.assertEqual(h.stale_paths(root), [])

    def test_encoded_direct_url_decoded(self):
        # F1: 含空格的 clone 路径在 direct_url 里是 %20 编码, 解码后应判 stale。
        root = _make_root(
            self.base,
            "enc",
            pth=str(self.base / "enc" / "src"),
            du_url="file:///C:/Projects/zcode/auto-qb-zc%20c1",
        )
        stale = h.stale_paths(root)
        self.assertEqual(len(stale), 1)
        self.assertIn("auto-qb-zc c1", stale[0])  # 解码后带空格
        self.assertNotIn("%20", stale[0])

    def test_non_editable_direct_url_ignored(self):
        # F2: 本地普通 file:// 依赖(dir_info.editable=false)不是本机制产物, 不纳入 stale。
        root = _make_root(
            self.base,
            "noneditable",
            pth=str(self.base / "noneditable" / "src"),
            du_url="file:///C:/Projects/zcode/auto-qb-zc-c1",
            du_editable=False,
        )
        self.assertEqual(h.stale_paths(root), [])

    def test_unc_absolute_path_detected(self):
        # F3: UNC 绝对路径 \\\\server\\share\\src 必须被识别并判 stale。
        root = _make_root(self.base, "unc", pth="\\\\server\\share\\other\\src")
        stale = h.stale_paths(root)
        self.assertEqual(len(stale), 1)
        self.assertIn("server", stale[0])

    def test_posix_direct_url_detected(self):
        # F8: _file_url_to_path 的 POSIX 分支 file:///home/other/src 判 stale。
        root = _make_root(
            self.base,
            "duposix",
            pth=str(self.base / "duposix" / "src"),
            du_url="file:///home/other/src",
        )
        stale = h.stale_paths(root)
        self.assertEqual(len(stale), 1)
        self.assertEqual(stale[0], "/home/other/src")

    def test_cross_drive_stale(self):
        # F10: root 在 C:、pth 指向 D: → commonpath ValueError 分支判 stale 不抛。
        root = _make_root(self.base, "crossdrive", pth="D:/some/other/src")
        stale = h.stale_paths(root)
        self.assertEqual(len(stale), 1)
        self.assertIn("D:", stale[0])

    def test_trampoline_exe_points_other_clone_detected(self):
        root = _make_root(self.base, "exe", pth=str(self.base / "exe" / "src"))
        _add_exe(root, "pytest.exe", "C:\\Projects\\zcode\\auto-qb-zc-c1\\.venv\\Scripts\\python.exe")
        stale = h.stale_scripts(root)
        self.assertEqual(len(stale), 1)
        self.assertIn("pytest.exe", stale[0])
        self.assertIn("auto-qb-zc-c1", stale[0])
        self.assertEqual(h.stale_paths(root), [])  # 元数据本就健康, 只有壳 stale

    def test_trampoline_exe_inside_root_healthy(self):
        root = _make_root(self.base, "exe-ok", pth=str(self.base / "exe-ok" / "src"))
        _add_exe(root, "pytest.exe", str(root / ".venv" / "Scripts" / "python.exe"))
        self.assertEqual(h.stale_scripts(root), [])

    def test_exe_without_embedded_venv_path_ignored(self):
        root = _make_root(self.base, "exe-plain", pth=str(self.base / "exe-plain" / "src"))
        _add_exe(root, "tool.exe", None)
        self.assertEqual(h.stale_scripts(root), [])

    def test_posix_script_shebang_stale_detected(self):
        root = _make_root(self.base, "posix-exe", pth=str(self.base / "posix-exe" / "src"))
        _add_posix_script(root, "pytest", "/home/other/.venv/bin/python")
        stale = h.stale_scripts(root)
        self.assertEqual(len(stale), 1)
        self.assertIn("pytest", stale[0])
        self.assertIn("/home/other", stale[0])

    def test_posix_script_shebang_inside_root_healthy(self):
        root = _make_root(self.base, "posix-exe-ok", pth=str(self.base / "posix-exe-ok" / "src"))
        own = str(root / ".venv" / "bin" / "python").replace("\\", "/")
        _add_posix_script(root, "pytest", own)
        self.assertEqual(h.stale_scripts(root), [])


class HealTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.base = Path(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()

    def _stale_root(self, name="copy"):
        return _make_root(self.base, name, pth="C:/Projects/zcode/auto-qb-zc-c1/src")

    def _rewrite_to_self(self, root):
        def runner(argv, cwd, timeout):
            self.assertEqual(argv, ["uv", "sync"])
            self.assertEqual(cwd, str(root.resolve()))
            (_sp(root) / "_editable_impl_auto_qb.pth").write_text(str(root / "src") + "\n", encoding="utf-8")
            return 0

        return runner

    def test_stale_when_pth_points_other_clone_heals(self):
        root = self._stale_root()
        calls = []

        def runner(argv, cwd, timeout):
            calls.append((tuple(argv), cwd))
            (_sp(root) / "_editable_impl_auto_qb.pth").write_text(str(root / "src") + "\n", encoding="utf-8")
            return 0

        self.assertEqual(h.heal(root, runner=runner, quiet=True), 0)
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0][0], ("uv", "sync"))
        self.assertEqual(h.stale_paths(root), [])

    def _tramp_root(self, name="exe-copy"):
        root = _make_root(self.base, name, pth=str(self.base / name / "src"))
        _add_exe(root, "pytest.exe", "C:\\Projects\\zcode\\auto-qb-zc-c1\\.venv\\Scripts\\python.exe")
        return root

    def test_heal_trampoline_runs_reinstall_and_verifies(self):
        root = self._tramp_root()
        calls = []

        def runner(argv, cwd, timeout):
            calls.append(tuple(argv))
            _add_exe(root, "pytest.exe", str(root / ".venv" / "Scripts" / "python.exe"))
            return 0

        self.assertEqual(h.heal(root, runner=runner, quiet=True), 0)
        self.assertEqual(calls, [("uv", "sync", "--reinstall")])
        self.assertEqual(h.stale_scripts(root), [])

    def test_heal_trampoline_still_stale_returns_1(self):
        root = self._tramp_root()
        self.assertEqual(h.heal(root, runner=lambda *a: 0, quiet=True), 1)

    def test_both_meta_and_trampoline_stale_uses_reinstall(self):
        root = _make_root(self.base, "both", pth="C:/Projects/zcode/auto-qb-zc-c1/src")
        _add_exe(root, "pytest.exe", "C:\\Projects\\zcode\\auto-qb-zc-c1\\.venv\\Scripts\\python.exe")
        calls = []

        def runner(argv, cwd, timeout):
            calls.append(tuple(argv))
            (_sp(root) / "_editable_impl_auto_qb.pth").write_text(str(root / "src") + "\n", encoding="utf-8")
            _add_exe(root, "pytest.exe", str(root / ".venv" / "Scripts" / "python.exe"))
            return 0

        self.assertEqual(h.heal(root, runner=runner, quiet=True), 0)
        self.assertEqual(calls, [("uv", "sync", "--reinstall")])

    def test_check_trampoline_stale_exit_3_no_fix(self):
        root = self._tramp_root()

        def forbidden(*a, **k):
            self.fail("--check 绝不能跑 uv sync")

        self.assertEqual(h.heal(root, runner=forbidden, check_only=True, quiet=True), 3)
        self.assertEqual(len(h.stale_scripts(root)), 1)  # 壳原样未改

    def test_check_mode_never_fixes(self):
        root = self._stale_root()

        def forbidden(*a, **k):
            self.fail("--check 绝不能跑 uv sync")

        self.assertEqual(h.heal(root, runner=forbidden, check_only=True, quiet=True), 3)
        # 文件原样未改
        self.assertIn("auto-qb-zc-c1", (_sp(root) / "_editable_impl_auto_qb.pth").read_text(encoding="utf-8"))

    def test_healthy_is_noop(self):
        root = _make_root(self.base, "ok", pth=str(self.base / "ok" / "src"))

        def forbidden(*a, **k):
            self.fail("健康时绝不能跑 uv sync")

        self.assertEqual(h.heal(root, runner=forbidden, quiet=True), 0)

    def test_uv_sync_failure_returns_1(self):
        root = self._stale_root()
        self.assertEqual(h.heal(root, runner=lambda *a: 5, quiet=True), 1)

    def test_still_stale_after_sync_returns_1(self):
        root = self._stale_root()
        self.assertEqual(h.heal(root, runner=lambda *a: 0, quiet=True), 1)  # rc 0 但没改路径

    def test_quiet_emits_nothing(self, ):
        import io
        import contextlib
        out, err = io.StringIO(), io.StringIO()
        root = self._stale_root()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            h.heal(root, runner=self._rewrite_to_self(root), quiet=True)
        self.assertEqual(out.getvalue(), "")
        self.assertEqual(err.getvalue(), "")

    def test_timeout_runner_returns_1(self):
        # F9: runner 抛 TimeoutExpired → 退出码 1, quiet 下无输出。
        import io
        import contextlib
        import subprocess
        root = self._stale_root()

        def timeout_runner(*a, **k):
            raise subprocess.TimeoutExpired(["uv", "sync"], 900)

        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            rc = h.heal(root, runner=timeout_runner, quiet=True)
        self.assertEqual(rc, 1)
        self.assertEqual(out.getvalue(), "")
        self.assertEqual(err.getvalue(), "")

    def test_real_runner_contract(self):
        # F4/F7: _real_runner 真实现钉 argv/cwd/timeout 透传 + 非零时 quiet 静默。
        import io
        import contextlib
        import subprocess
        from types import SimpleNamespace
        root = self._stale_root()
        calls = []

        def fake_run(argv, **kw):
            calls.append((argv, kw))
            return SimpleNamespace(returncode=3, stderr="boom-line-1\nboom-line-LAST\n", stdout="")

        orig = h.subprocess.run
        h.subprocess.run = fake_run
        try:
            # 非 quiet: 非零退出透出 stderr 末行
            out, err = io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                rc = h._real_runner(["uv", "sync"], str(root), 900, quiet=False)
            self.assertEqual(rc, 3)
            self.assertIn("boom-line-LAST", err.getvalue())
            self.assertNotIn("boom-line-1\n", err.getvalue())
            argv, kw = calls[-1]
            self.assertEqual(argv, ["uv", "sync"])
            self.assertEqual(kw["cwd"], str(root))
            self.assertEqual(kw["timeout"], 900)
            # quiet: 非零退出也完全静默
            out2, err2 = io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(out2), contextlib.redirect_stderr(err2):
                h._real_runner(["uv", "sync"], str(root), 900, quiet=True)
            self.assertEqual(err2.getvalue(), "")
        finally:
            h.subprocess.run = orig

    def test_default_runner_closure_passes_quiet(self):
        # r2-N2: 不注入 runner, 走 heal→默认闭包→_real_runner 全链路, 钉 quiet 透传。
        import io
        import contextlib
        import subprocess
        from types import SimpleNamespace
        root = self._stale_root()
        calls = []

        def fake_run(argv, **kw):
            calls.append((argv, kw))
            # F11: 必须返回非 0 + stderr 末行 —— quiet 只在 rc!=0 分支生效,
            # 否则 err 恒空, 闭包漏传 quiet 也抓不到(恒真断言)。
            return SimpleNamespace(returncode=3, stderr="uv-sync-fail-LAST\n", stdout="")

        orig = h.subprocess.run
        h.subprocess.run = fake_run
        try:
            out, err = io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                rc = h.heal(root, quiet=True)  # 不注入 runner, 走默认闭包 -> _real_runner
            self.assertEqual(rc, 1)  # uv sync rc3 -> heal 报失败 1
            self.assertEqual(err.getvalue(), "")  # 闭包若漏传 quiet, 末行会漏出 -> 真红
            self.assertEqual(len(calls), 1)
            self.assertEqual(calls[0][0], ["uv", "sync"])
            self.assertEqual(calls[0][1]["cwd"], str(root.resolve()))
            self.assertEqual(calls[0][1]["timeout"], h.DEFAULT_TIMEOUT)
        finally:
            h.subprocess.run = orig


class MainTest(unittest.TestCase):
    def test_cli_main_dispatch(self):
        import io
        import contextlib
        # 健康 root + --check → 0
        with tempfile.TemporaryDirectory() as d:
            base = Path(d)
            root = _make_root(base, "ok", pth=str(base / "ok" / "src"))
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                rc = h.main(["--root", str(root), "--check", "--quiet"])
            self.assertEqual(rc, 0)
            self.assertEqual(out.getvalue(), "")

    def test_check_stale_exit_is_literal_3(self):
        # F6: main() 端到端 --check 在 stale root 上返回字面 3, 且文件未改。
        import io
        import contextlib
        with tempfile.TemporaryDirectory() as d:
            base = Path(d)
            root = _make_root(base, "stalecheck", pth="C:/other-clone/src")
            with contextlib.redirect_stdout(io.StringIO()):
                rc = h.main(["--root", str(root), "--check"])
            self.assertEqual(rc, 3)
            self.assertIn("other-clone", (_sp(root) / "_editable_impl_auto_qb.pth").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
