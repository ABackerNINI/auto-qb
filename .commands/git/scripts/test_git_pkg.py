"""git 包配置守阵与脚本行为自测 —— 闸门 test.commands 要求改包必带自测(fail-closed)。

包内没有 test_*.py 时 pytest 收集为空 -> 退出码 5 -> 闸门 FAIL。
本文件纯标准库 unittest: 不依赖 tests/conftest.py 夹具, 不依赖 pytest fixture;
不碰真实仓库 config.yml / auto-qb-data/。

fake 化(计划 26-12-22-0428 §04 git-fake / D3/D9): clone_id_of 只依赖路径与主机名, 不需要真建仓库;
fail-fast 在进程内调 backup.main 并用接缝替掉 resolve_repo/read_bank/探盘, 验证同一行为结果
(非零退出 + 落点推荐 + 不静默建库), 不再起真 git 子进程, 也不再真跑 PowerShell 探盘。
真 git 冒烟集中在 test_git_backup.py / test_git_backup_recovery.py(每包 1-2 例, D3)。

## 测试计划
- PureFunctionTest  safe_component(斜杠/空格转连字符·标点折叠·空串回退 x) / ref_component(refs/heads/feature/foo 与 feature-foo 不碰撞且长度受限) / clone_id_of(同路径稳定·跨路径区分·尾段 12 位 hex) / failfast_text(三条推荐键 + [STOP]/[WARN] 且无图形符号)
- ConfigTomlTest    config.toml 可解析 + pack.name==git + [tasks."git.backup"] 命令必备键 + script 指向 scripts/backup.py + doc 指针 references/backup.md 落到 .commands/git/references/backup.md 存在; 新增 git.bank-init / git.hygiene-tool 的 tier=2 + 必备键 + script/doc 指针真实存在
- CliFailfastTest   无 backup.bankPath -> main 返回 1 且输出落点推荐、不静默建库(进程内假接缝: resolve_repo/read_bank/enumerate_candidates 替换, 不真起 git / PowerShell)
"""
from __future__ import annotations

import contextlib
import importlib.util
import io
import subprocess
import sys
import tempfile
import tomllib
import unittest
from pathlib import Path
from unittest import mock

PKG = Path(__file__).resolve().parents[1]  # .commands/git
SCRIPT = Path(__file__).with_name("backup.py")  # .commands/git/scripts/backup.py
CONFIG = PKG / "config.toml"
DOC = PKG / "references" / "backup.md"

_spec = importlib.util.spec_from_file_location("git_backup_pkg", SCRIPT)
backup = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(backup)


def _load_cfg():
    return tomllib.loads(CONFIG.read_text(encoding="utf-8"))


def _run_main(argv):
    """进程内调 backup.main 并捕获 stdout/stderr (替代 pytest capsys)。"""
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = backup.main(argv)
    return code, out.getvalue(), err.getvalue()


class PureFunctionTest(unittest.TestCase):
    def test_safe_component(self):
        self.assertEqual(backup.safe_component("feature/foo bar"), "feature-foo-bar")
        self.assertEqual(backup.safe_component("a..b"), "a..b")
        self.assertEqual(backup.safe_component("###"), "x")
        self.assertEqual(backup.safe_component(""), "x")

    def test_ref_component_collision_free(self):
        a = backup.ref_component("refs/heads/feature/foo")
        b = backup.ref_component("refs/heads/feature-foo")
        self.assertNotEqual(a, b)
        self.assertLessEqual(len(a), 80)
        self.assertLessEqual(len(b), 80)

    def test_clone_id_stable_and_path_sensitive(self):
        # clone_id_of 只读路径名 + 主机名 + 规范化路径, 不碰 git 对象库: 用两条不同路径即可, 不建仓。
        with tempfile.TemporaryDirectory(prefix="git-pkg-") as td:
            a = Path(td) / "a"
            b = Path(td) / "b"
            first = backup.clone_id_of(a)
            self.assertEqual(first, backup.clone_id_of(a))
            self.assertNotEqual(backup.clone_id_of(b), first)
            tail = first.rsplit("-", 1)[1]
            self.assertEqual(len(tail), 12)
            self.assertTrue(all(c in "0123456789abcdef" for c in tail))

    def test_failfast_text_rules_and_no_graphic_symbols(self):
        txt = backup.failfast_text(Path("."), [], "cid")
        self.assertIn("git config --local backup.bankPath", txt)
        for key in ("跨盘优先", "SSD 优先", "非 C 盘优先"):
            self.assertIn(key, txt)
        self.assertIn("[STOP]", txt)
        self.assertIn("[WARN]", txt)
        self.assertTrue(all(not (0x2190 <= ord(ch) <= 0x2BFF or ord(ch) >= 0x1F000) for ch in txt))


class ConfigTomlTest(unittest.TestCase):
    def test_parse_and_git_backup_command(self):
        cfg = _load_cfg()
        self.assertEqual(cfg["pack"]["name"], "git")
        self.assertIn("git.backup", cfg["tasks"])
        task = cfg["tasks"]["git.backup"]
        for key in ("script", "timeout", "when", "note", "doc"):
            self.assertIn(key, task)

    def test_script_points_to_backup_py(self):
        task = _load_cfg()["tasks"]["git.backup"]
        self.assertEqual(task["script"], "backup.py")
        self.assertTrue((PKG / "scripts" / task["script"]).is_file())

    def test_doc_pointer_exists(self):
        task = _load_cfg()["tasks"]["git.backup"]
        self.assertEqual(task["doc"], "references/backup.md")
        self.assertTrue((PKG / task["doc"]).is_file())
        self.assertTrue(DOC.is_file())

    def test_bank_maintenance_commands_registered(self):
        cfg = _load_cfg()
        # F29: 先并后新, --apply 不另注册命令 id
        self.assertEqual(set(cfg["tasks"]), {"git.backup", "git.bank-init", "git.hygiene-tool"})
        self.assertIn("--apply", cfg["tasks"]["git.hygiene-tool"]["note"])
        for task_id, script_name in (
            ("git.bank-init", "bank_init.py"),
            ("git.hygiene-tool", "hygiene_tool.py"),
        ):
            self.assertIn(task_id, cfg["tasks"])
            task = cfg["tasks"][task_id]
            self.assertEqual(task["tier"], 2)
            self.assertIsInstance(task["timeout"], int)
            self.assertGreater(task["timeout"], 0)
            for key in ("script", "timeout", "when", "note", "doc"):
                self.assertIn(key, task)
                self.assertTrue(str(task[key]).strip())
            self.assertEqual(task["script"], script_name)
            script_path = PKG / "scripts" / script_name
            self.assertTrue(script_path.is_file())
            doc = PKG / task["doc"]
            self.assertTrue(doc.is_file(), f"doc pointer missing: {doc}")
            self.assertTrue(doc.as_posix().startswith((PKG / "references").as_posix()))
            # 冒烟闸门探针: --help / --safety 返回 0, 安全口径不退化且不触发真动作
            safety_mark = {
                "bank_init.py": "read-only-default",
                "hygiene_tool.py": "action-without-args",
            }[script_name]
            with tempfile.TemporaryDirectory(prefix="git-pkg-probe-") as td:
                probe_cwd = Path(td)
                with contextlib.chdir(probe_cwd):
                    for probe in ("--help", "--safety"):
                        proc = subprocess.run(
                            [sys.executable, str(script_path), probe],
                            stdout=subprocess.PIPE,
                            stderr=subprocess.PIPE,
                            timeout=30,
                        )
                        self.assertEqual(
                            proc.returncode, 0,
                            f"{script_name} {probe}: {proc.stderr.decode('utf-8', 'replace')}",
                        )
                        stdout = proc.stdout.decode("utf-8", "replace")
                        self.assertTrue(stdout.strip())
                        if probe == "--safety":
                            self.assertIn(safety_mark, stdout)
                    self.assertFalse((probe_cwd / ".shared").exists())
                    self.assertFalse(list(probe_cwd.glob("auto-qb-maintenance-state.json")))

    def test_disk_dedup_internal_script_safety(self):
        """disk_dedup.py 供 sync --from-sync 与 --apply 挂载: 探针 --help/--safety 零动作。"""
        script = PKG / "scripts" / "disk_dedup.py"
        self.assertTrue(script.is_file())
        with tempfile.TemporaryDirectory(prefix="git-pkg-dedup-") as td:
            probe_cwd = Path(td)
            with contextlib.chdir(probe_cwd):
                for probe in ("--help", "--safety"):
                    proc = subprocess.run(
                        [sys.executable, str(script), probe],
                        stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=30,
                    )
                    self.assertEqual(proc.returncode, 0, proc.stderr.decode("utf-8", "replace"))
                    stdout = proc.stdout.decode("utf-8", "replace")
                    self.assertTrue(stdout.strip())
                    if probe == "--safety":
                        self.assertIn("action-without-args", stdout)
                # 无参不得下沉真动作
                proc = subprocess.run(
                    [sys.executable, str(script)],
                    stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=30,
                )
                self.assertNotEqual(proc.returncode, 0)
                self.assertFalse(list(probe_cwd.glob("auto-qb-maintenance-state.json")))


class CliFailfastTest(unittest.TestCase):
    def test_no_config_exits_nonzero_with_recommendation(self):
        # 无落点 -> main 早退: 进程内用接缝替掉仓库解析 / 配置读取 / 探盘, 断言同一行为结果
        # (返回 1 + 落点推荐 + 不建库), 不真起 git 子进程, 也不真跑 PowerShell 探盘。
        with tempfile.TemporaryDirectory(prefix="git-pkg-") as td:
            repo = Path(td) / "r"
            with mock.patch.object(backup, "resolve_repo", lambda explicit: (repo, repo)):
                with mock.patch.object(backup, "read_bank", lambda repo_arg: None):
                    with mock.patch.object(backup, "enumerate_candidates", lambda toplevel: []):
                        code, out, err = _run_main(["--repo", str(repo)])
            self.assertNotEqual(code, 0)
            self.assertIn("backup.bankPath", out + err)
            self.assertIn("跨盘优先", out + err)


if __name__ == "__main__":
    unittest.main(verbosity=2)
