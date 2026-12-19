"""git 包配置守阵与脚本行为自测 —— 闸门 test.pkg.scoped 要求改包必带自测(fail-closed)。

包内没有 test_*.py 时 pytest 收集为空 -> 退出码 5 -> 闸门 FAIL。
本文件纯标准库 unittest: 不依赖 tests/conftest.py 夹具, 不依赖 pytest fixture;
只在 tempfile 临时 git 仓库里起子进程, 不碰真实仓库 config.yml / auto-qb-data/。

## 测试计划
- PureFunctionTest  safe_component(斜杠/空格转连字符·标点折叠·空串回退 x) / ref_component(refs/heads/feature/foo 与 feature-foo 不碰撞且长度受限) / clone_id_of(同路径稳定·跨路径区分·尾段 12 位 hex) / failfast_text(三条推荐键 + [STOP]/[WARN] 且无图形符号)
- ConfigTomlTest    config.toml 可解析 + pack.name==git + [tasks."git.backup"] 命令必备键 + script 指向 scripts/backup.py + doc 指针 references/backup.md 落到 .commands/git/references/backup.md 存在
- CliFailfastTest   临时 git 仓库无 backup.bankPath -> CLI 非零退出且输出给落点推荐、不静默建库(探盘 PowerShell 有 30s 内建超时, 测试外窗放宽到 60s 防高负载假红)
"""
from __future__ import annotations

import importlib.util
import subprocess
import sys
import tempfile
import tomllib
import unittest
from pathlib import Path

PKG = Path(__file__).resolve().parents[1]  # .commands/git
SCRIPT = Path(__file__).with_name("backup.py")  # .commands/git/scripts/backup.py
CONFIG = PKG / "config.toml"
DOC = PKG / "references" / "backup.md"
# 未配置落点时 backup.py 会跑 _drive_types() 探盘, PowerShell Get-CimInstance 自带 30s
# 超时; 提交闸门并发满载时 25s 外窗会先到, 造成 fail-fast 用例假红。外窗放宽到 60s,
# 仍严格断言「非零退出 + 推荐文案」, 不吞掉脚本自身超时。
FAILFAST_TIMEOUT_SECONDS = 60.0

_spec = importlib.util.spec_from_file_location("git_backup_pkg", SCRIPT)
backup = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(backup)


def _load_cfg():
    return tomllib.loads(CONFIG.read_text(encoding="utf-8"))


def _init_repo(path):
    path.mkdir(parents=True, exist_ok=True)

    def git(*args):
        return subprocess.run(
            ["git", "-C", str(path), *args],
            check=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )

    git("init", "-q")
    git("config", "user.email", "t@t.t")
    git("config", "user.name", "tester")
    (path / "a.txt").write_text("base\n", encoding="utf-8")
    git("add", "a.txt")
    git("commit", "-qm", "base")
    return path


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
        with tempfile.TemporaryDirectory(prefix="git-pkg-") as td:
            a = _init_repo(Path(td) / "a")
            b = _init_repo(Path(td) / "b")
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


class CliFailfastTest(unittest.TestCase):
    def test_no_config_exits_nonzero_with_recommendation(self):
        with tempfile.TemporaryDirectory(prefix="git-pkg-") as td:
            repo = _init_repo(Path(td) / "r")
            proc = subprocess.run(
                [sys.executable, str(SCRIPT), "--repo", str(repo)],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                timeout=FAILFAST_TIMEOUT_SECONDS,
            )
            out = proc.stdout.decode("utf-8", "replace")
            err = proc.stderr.decode("utf-8", "replace")
            self.assertNotEqual(proc.returncode, 0)
            self.assertIn("backup.bankPath", out + err)
            self.assertIn("跨盘优先", out + err)


if __name__ == "__main__":
    unittest.main(verbosity=2)
