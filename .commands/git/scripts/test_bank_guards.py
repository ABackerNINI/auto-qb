"""机制层守阵补齐 (计划 26-12-23-2004 步骤 6): 零硬编码本机路径与不变量 8。

纯标准库 unittest + 静态形态断言与 TemporaryDirectory 夹具;
不碰真实仓库 / 不联网 / 不遍历其它 clone / 不调用 taskkill。

## 测试计划
- HardcodedLocalPathGuardTest   通用形态扫描 .commands/git/scripts/ 与 sync.py; 红验自证; 守阵自身不含具体本机路径字面量
- MechanismInvariantGuardTest   禁环境变量/指针/全局 config/worktree/taskkill; 发现忽略环境变量覆盖; sibling clone 零触碰

逐用例清单 (与 def test_* 逐条对账):
- test_discovery_ignores_env_overrides: 发现协议忽略环境变量覆盖通道
- test_guard_uses_generic_patterns_not_concrete_literals: 守阵自身仅用通用形态并红验自证
- test_hygiene_never_touches_sibling_clone: 自动维护档零触碰 sibling clone
- test_mechanism_source_forbids_env_pointer_global_and_worktree: 源码禁环境变量/指针/全局 config/worktree
- test_no_hardcoded_local_paths_in_scripts: 通用形态扫描机制层与 sync.py 无本机路径字面量
"""
from __future__ import annotations

import importlib.util
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

_SCRIPTS = Path(__file__).resolve().parent
_REPO_ROOT = _SCRIPTS.parents[2]
_SYNC_SCRIPT = _REPO_ROOT / ".commands" / "my-commit-flow" / "scripts" / "sync.py"

sys.path.insert(0, str(_SCRIPTS))
import test_bank_common as fx  # noqa: E402

_SPEC = importlib.util.spec_from_file_location("autobq_bank_guards_common", _SCRIPTS / "bank_common.py")
common = importlib.util.module_from_spec(_SPEC)
sys.modules[_SPEC.name] = common
_SPEC.loader.exec_module(common)

_HYG_SPEC = importlib.util.spec_from_file_location("autobq_bank_guards_hygiene", _SCRIPTS / "hygiene_tool.py")
hygiene = importlib.util.module_from_spec(_HYG_SPEC)
sys.modules[_HYG_SPEC.name] = hygiene
_HYG_SPEC.loader.exec_module(hygiene)

# 通用形态: 盘符 + 用户目录 / 工作区根, 或 POSIX 家目录后带具体账号段。
# 故意只写目录类别与占位形态, 不写任何具体本机路径字面量。
_LOCAL_PATH_PATTERNS = (
    re.compile(r"[A-Za-z]:[\\/]{1,2}Users[\\/]", re.IGNORECASE),
    re.compile(r"[A-Za-z]:[\\/]{1,2}Projects[\\/]", re.IGNORECASE),
    re.compile(r"/(?:home|Users)/[A-Za-z0-9._-]+[\\/]"),
)
# 机制代码 (非测试夹具) 不得把备份裸库盘符写死在字面量中。
_DRIVE_BOUND_BACKUP_RE = re.compile(r"[A-Za-z]:[\\/]{1,2}git-backup-bank", re.IGNORECASE)
_ACCOUNT_SPECIFIC_RE = re.compile(
    r"[A-Za-z]:[\\/]{1,2}Users[\\/][A-Za-z0-9._-]+[\\/]",
    re.IGNORECASE,
)
_MECHANISM_NAMES = (
    "bank_common.py", "bank_init.py", "disk_dedup.py",
    "hygiene_tool.py", "backup.py", "sync.py",
)
_BANNED_SOURCE_PATTERNS = (
    (re.compile(r"\bos\.getenv\b|\bos\.environ\s*(?:\.get|\[)"), "禁环境变量覆盖通道"),
    (re.compile(r"--global\b"), "禁全局 git config"),
    (re.compile(r"\bworktree\s+add\b"), "禁 worktree"),
    (re.compile(r"[\"']taskkill(?:\.exe)?[\"']"), "禁 taskkill"),
    (
        re.compile(r"\b(?:AUTOBQ_BANK|AUTOBQ_SHARED|AUTOBQ_ROOT|GIT_ALTERNATE_OBJECT_DIRECTORIES)\b"),
        "禁指针/环境变量通道",
    ),
)


def _scan_files() -> list[Path]:
    files = sorted(_SCRIPTS.glob("*.py"))
    files.append(_SYNC_SCRIPT)
    return files


def _mechanism_files() -> list[Path]:
    return [p for p in _scan_files() if p.name in _MECHANISM_NAMES]


def _git(repo: Path, *args: str) -> None:
    subprocess.run(["git", "-C", str(repo), *args], stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=True)


class HardcodedLocalPathGuardTest(unittest.TestCase):
    def test_no_hardcoded_local_paths_in_scripts(self):
        hits: list[str] = []
        for path in _scan_files():
            is_mechanism = path.name in _MECHANISM_NAMES
            for lineno, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
                bad = any(pat.search(line) for pat in _LOCAL_PATH_PATTERNS)
                if not bad and is_mechanism:
                    bad = bool(_DRIVE_BOUND_BACKUP_RE.search(line))
                if bad:
                    hits.append(f"{path.name}:{lineno}: {line.strip()[:100]}")
        self.assertEqual(hits, [], "机制层与测试不得含硬编码本机路径字面量:\n" + "\n".join(hits))

    def test_guard_uses_generic_patterns_not_concrete_literals(self):
        own = Path(__file__).read_text(encoding="utf-8")
        self.assertIsNone(_ACCOUNT_SPECIFIC_RE.search(own), "守阵自身不得写死具体本机路径字面量")
        self.assertIsNone(_DRIVE_BOUND_BACKUP_RE.search(own), "守阵自身不得写死具体本机备份盘符路径")
        # 红验自证: 通用形态必须能抓到伪造的本机路径字面量
        fake = "X:" + os.sep + "Users" + os.sep + "someone" + os.sep + "repo"
        self.assertTrue(any(p.search(fake) for p in _LOCAL_PATH_PATTERNS))
        self.assertIsNotNone(_DRIVE_BOUND_BACKUP_RE.search("Y:" + os.sep + "git-backup-bank"))


class MechanismInvariantGuardTest(unittest.TestCase):
    def test_mechanism_source_forbids_env_pointer_global_and_worktree(self):
        hits: list[str] = []
        for path in _mechanism_files():
            for lineno, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
                for pat, why in _BANNED_SOURCE_PATTERNS:
                    if pat.search(line):
                        hits.append(f"{path.name}:{lineno}: {why}: {line.strip()[:100]}")
        self.assertEqual(hits, [], "\n".join(hits))

    def test_discovery_ignores_env_overrides(self):
        with tempfile.TemporaryDirectory(prefix="autobq-guards-") as td:
            root = Path(td)
            origin = fx.make_origin(root)
            work = root / "work" / "tool"
            clone = fx.make_clone(work, origin)
            fx.make_bank(root / "work" / common.SHARED_DIR_NAME, origin)
            decoy = root / "decoy.git"
            decoy.mkdir()
            env_keys = ("AUTOBQ_BANK_PATH", "AUTOBQ_SHARED_ROOT", "GIT_ALTERNATE_OBJECT_DIRECTORIES")
            with mock.patch.dict(os.environ, {k: str(decoy) for k in env_keys}, clear=False):
                res = common.discover_bank(clone)
            self.assertIsNotNone(res.bank)
            assert res.bank is not None
            self.assertEqual(res.bank.bank_dir, root / "work" / common.SHARED_DIR_NAME / common.BANK_REPO_NAME)
            self.assertEqual(_git_status(clone), "")

    def test_hygiene_never_touches_sibling_clone(self):
        with tempfile.TemporaryDirectory(prefix="autobq-guards-") as td:
            root = Path(td)
            origin = fx.make_origin(root)
            work = root / "work" / "tool"
            clone_a = fx.make_clone(work, origin, "clone-a")
            fx.make_bank(root / "work" / common.SHARED_DIR_NAME, origin)
            clone_b = work / "clone-b"
            _git(work, "clone", str(origin), str(clone_b))
            (clone_a / "__pycache__").mkdir(exist_ok=True)
            (clone_a / "__pycache__" / "a.pyc.123").write_bytes(b"orphan")
            (clone_a / ".tools").mkdir(exist_ok=True)
            (clone_a / ".tools" / "vnu.jar").write_bytes(b"vnu-v1")
            (clone_b / "__pycache__").mkdir(exist_ok=True)
            (clone_b / "__pycache__" / "b.pyc.999").write_bytes(b"orphan-b")
            b_alt = clone_b / ".git" / "objects" / "info" / "alternates"
            b_state = clone_b / ".git" / "auto-qb-maintenance-state.json"
            before = b_alt.read_bytes() if b_alt.exists() else None
            status_before = _git_status(clone_b)

            res = hygiene.run_hygiene(clone_a, active_process_check=lambda: (), lock_timeout=0.05)
            self.assertTrue(res.ok)

            self.assertEqual(b_alt.read_bytes() if b_alt.exists() else None, before)
            self.assertFalse(b_state.exists())
            self.assertTrue((clone_b / "__pycache__" / "b.pyc.999").is_file())
            self.assertEqual(_git_status(clone_b), status_before)


def _git_status(repo: Path) -> str:
    proc = subprocess.run(
        ["git", "-C", str(repo), "status", "--porcelain"],
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=True,
    )
    return proc.stdout.decode("utf-8", "replace").strip()


if __name__ == "__main__":
    unittest.main()
