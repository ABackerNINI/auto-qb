"""git.backup 裸库内容核验: 直读备份库 ref/对象验证本地独有状态可还原 (计划 26-12-19-0719 D6/D7)。

D7 推翻 26-12-14-2136 batch2b 的「建第二仓 clone/fetch 做真恢复演练」判据: 不再 clone/fetch
建第二仓; 备份库里的 refs/backup/<clone-id>/<stamp>-<fp>/ 各 ref 与对象本身就装着
HEAD / 分支 / 已跟踪改动 / 未跟踪文件, 直接 git --git-dir=<bank> rev-parse / cat-file 比对
字节即可验明可还原。备份与断言全程不碰源仓库工作区与 index 字节; 全部落在 tempfile 临时目录。

fake 化(计划 26-12-22-0428 §04 git-fake / D3/D9): 本文件保留 1 例真 git 冒烟 —— 真 init/config/
add/commit + backup.main 真跑 + 直读裸库对象字节(产物验证类, 沿用 D7 模式); 原第二例与其
setup/断言几乎重复, 已把「源仓库 index/工作区逐字节不变」断言并入该例, 不另起真 git。
git 包另一例真冒烟在 test_git_backup.py::test_end_to_end_captures_all_local_state。

## 测试计划(每个测试方法一条)

- test_bank_refs_and_objects_reconstruct_all_local_state: 裸库 refs/backup/<clone-id>/<stamp>-<fp>/ 的 ref 与对象直接 cat-file/rev-parse 能还原 HEAD commit/分支 ref/已跟踪改动/未跟踪文件字节, 对象均可达; 备份 + 断言全程源仓库工作区文件与 index 逐字节不变 (不 clone/fetch)
"""
from __future__ import annotations

import contextlib
import importlib.util
import io
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

_SCRIPT = Path(__file__).with_name("backup.py")  # .commands/git/scripts/backup.py
_spec = importlib.util.spec_from_file_location("git_backup_recovery_impl", _SCRIPT)
backup = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(backup)

# 身份走确定性 env (不依赖全局 git 配置): 本文件 _git 起的 git 子进程直接拿到这份身份。
# backup.py 内部起的 git 子进程 (stash create / commit-tree) 拿不到这份 env, 由 _init_repo 写进
# 仓库本地配置的 user.name / user.email 兜住。
_GIT_IDENTITY_ENV = {
    "GIT_AUTHOR_NAME": "tester",
    "GIT_AUTHOR_EMAIL": "t@t.t",
    "GIT_COMMITTER_NAME": "tester",
    "GIT_COMMITTER_EMAIL": "t@t.t",
}


def _git(repo, *args, check=True):
    env = os.environ.copy()
    env.update(_GIT_IDENTITY_ENV)
    proc = subprocess.run(
        ["git", "-C", str(repo), *[str(a) for a in args]],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        env=env,
    )
    if check and proc.returncode != 0:
        msg = proc.stderr.decode("utf-8", "replace").strip()
        raise AssertionError(f"git {' '.join(str(a) for a in args)} 失败: {msg}")
    return proc


def _text(repo, *args):
    return _git(repo, *args).stdout.decode("utf-8", "replace").strip()


def _init_repo(path, branch="main"):
    path.mkdir(parents=True, exist_ok=True)
    # 分支名固定避免 init 后额外改分支。
    _git(path, "init", "-q", "-b", branch)
    # 身份写进仓库本地配置: backup.py 内部起的 git 子进程 (stash create / commit-tree) 由
    # backup._git 起进程, 不带 _GIT_IDENTITY_ENV, 只能从仓库本地配置拿到确定身份; 不写的话
    # 备份提交的身份就落到宿主全局 git 配置, 随跑机变化, 无全局身份时 commit-tree 直接 [STOP]。
    _git(path, "config", "user.name", "tester")
    _git(path, "config", "user.email", "t@t.t")
    # 签名同样只认仓库本地配置: 宿主全局 commit.gpgsign / tag.gpgSign 为 true 时, 临时仓没有签名密钥,
    # 提交与打标签直接 fatal(2026-12-19 实测), 测试结果不能随宿主配置变。
    _git(path, "config", "commit.gpgsign", "false")
    _git(path, "config", "tag.gpgsign", "false")
    (path / "a.txt").write_text("base\n", encoding="utf-8")
    _git(path, "add", "a.txt")
    _git(path, "commit", "-qm", "base")
    return path


def _bank_git(bank, *args, check=True):
    """只读裸库: git --git-dir=<bank> <args>; 不 clone/fetch, 不开任何工作区。"""
    proc = subprocess.run(
        ["git", f"--git-dir={bank}", *[str(a) for a in args]],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    if check and proc.returncode != 0:
        msg = proc.stderr.decode("utf-8", "replace").strip()
        raise AssertionError(f"git --git-dir={bank} {' '.join(str(a) for a in args)} 失败: {msg}")
    return proc


def _bank_text(bank, *args):
    return _bank_git(bank, *args).stdout.decode("utf-8", "replace").strip()


def _bank_cat_bytes(bank, spec):
    """直接 cat-file 裸库对象取原始内容字节 (spec 形如 <sha>:<path>)。"""
    return _bank_git(bank, "cat-file", "-p", spec).stdout


FEATURE_TEXT = "feature content\n"
TRACKED_TEXT = "tracked changed\n"
UNTRACKED_TEXT = "untracked content\n"


def _backup_setup(tmp):
    """建源仓库 -> 配 bankPath -> backup.main() 推裸库 -> 直读裸库 refs 抓本 clone 最新快照段。"""
    src = _init_repo(tmp / "src")
    # 本地独有分支 + 未推提交
    _git(src, "checkout", "-q", "-b", "feature/restore")
    (src / "feature.txt").write_text(FEATURE_TEXT, encoding="utf-8")
    _git(src, "add", "feature.txt")
    _git(src, "commit", "-qm", "feature commit")
    head_sha = _text(src, "rev-parse", "HEAD")
    branch_sha = _text(src, "rev-parse", "refs/heads/feature/restore")
    # 已跟踪改动 + 未跟踪文件
    (src / "a.txt").write_text(TRACKED_TEXT, encoding="utf-8")
    (src / "u.txt").write_text(UNTRACKED_TEXT, encoding="utf-8")

    # 源仓库字节快照 (备份 + 断言全程必须逐字节不变)
    index_before = (src / ".git" / "index").read_bytes()
    files_before = {p.name: p.read_bytes() for p in (src / "a.txt", src / "u.txt", src / "feature.txt")}

    bank = tmp / "bank.git"
    _git(src, "config", "--local", "backup.bankPath", str(bank))
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        rc = backup.main(["--repo", str(src)])
    assert rc == 0, f"备份本身必须成功: {err.getvalue()}"

    # 直读裸库: 取本 clone 命名空间下最新快照段的全部 backup ref -> {ref: sha} (无 clone/fetch)
    cid = backup.clone_id_of(src)
    prefix = f"{backup.REF_ROOT}/{cid}/"
    refs = {}
    for line in _bank_text(bank, "for-each-ref", "--format=%(refname) %(objectname)", prefix).splitlines():
        if " " in line:
            ref, sha = line.split(" ", 1)
            refs[ref] = sha
    segments = {r[len(prefix):].split("/", 1)[0] for r in refs}
    assert segments, f"裸库里应有本 clone 的 backup ref: {refs}"
    seg = sorted(segments)[-1]  # stamp 定宽到毫秒, 字典序即时间序 -> 末段最新
    ns = f"{prefix}{seg}"

    def ref(suffix):
        key = f"{ns}/{suffix}"
        assert key in refs, f"缺 backup ref: {key} (现有 {sorted(refs)})"
        return refs[key]

    return SimpleNamespace(
        src=src,
        bank=bank,
        ns=ns,
        refs=refs,
        ref=ref,
        head_sha=head_sha,
        branch_sha=branch_sha,
        index_before=index_before,
        files_before=files_before,
    )


def _assert_bank_reconstructs(s):
    """直读裸库 ref/对象核对 HEAD/分支/已跟踪改动/未跟踪文件可还原 (无 clone/fetch/checkout)。"""
    bank = s.bank
    # HEAD: backup ref 指向源 HEAD 同一 commit, 从裸库 cat-file 出该 commit 树里的本地独有文件字节
    head_sha = s.ref("HEAD")
    assert head_sha == s.head_sha, f"HEAD ref 须指向源 HEAD: {head_sha} vs {s.head_sha}"
    assert _bank_text(bank, "cat-file", "-t", head_sha) == "commit", "HEAD ref 须指向 commit 对象"
    assert _bank_cat_bytes(bank, f"{head_sha}:feature.txt") == FEATURE_TEXT.encode("utf-8"), (
        f"裸库还原不出 feature.txt 内容: {head_sha}"
    )
    # 分支: heads/<ref_component> 还原源分支名, 与源分支同一 commit
    br_comp = backup.ref_component("refs/heads/feature/restore")
    br_ref = f"{s.ns}/heads/{br_comp}"
    br_sha = s.ref(f"heads/{br_comp}")
    assert br_sha == s.branch_sha, f"分支 ref 须指向源分支 commit: {br_sha} vs {s.branch_sha}"
    assert _bank_text(bank, "rev-parse", br_ref) == s.branch_sha, f"裸库 rev-parse 分支 ref 不符: {br_ref}"
    assert _bank_cat_bytes(bank, f"{br_sha}:feature.txt") == FEATURE_TEXT.encode("utf-8")
    # 已跟踪改动: tracked (stash) commit 的树里 a.txt 就是改动后的字节
    tracked_sha = s.ref("tracked")
    assert _bank_text(bank, "cat-file", "-t", tracked_sha) == "commit", "tracked ref 须指向 commit 对象"
    assert _bank_cat_bytes(bank, f"{tracked_sha}:a.txt") == TRACKED_TEXT.encode("utf-8"), (
        f"裸库还原不出已跟踪改动后 a.txt: {tracked_sha}"
    )
    # 未跟踪文件: untracked commit 的树里 u.txt 就是该文件字节
    untracked_sha = s.ref("untracked")
    assert _bank_text(bank, "cat-file", "-t", untracked_sha) == "commit", "untracked ref 须指向 commit 对象"
    assert _bank_cat_bytes(bank, f"{untracked_sha}:u.txt") == UNTRACKED_TEXT.encode("utf-8"), (
        f"裸库还原不出未跟踪文件 u.txt: {untracked_sha}"
    )
    # 四个 ref 指向的对象都真在裸库对象库里 (cat-file -e 逐个可达)
    for sha in (head_sha, br_sha, tracked_sha, untracked_sha):
        assert _bank_git(bank, "cat-file", "-e", sha, check=False).returncode == 0, f"裸库缺对象: {sha}"


class BareBankContentTest(unittest.TestCase):
    def test_bank_refs_and_objects_reconstruct_all_local_state(self):
        """裸库 ref + 对象直接可读: HEAD/分支/已跟踪改动/未跟踪文件内容字节都对 (不建第二仓); 源仓库逐字节不变。"""
        with tempfile.TemporaryDirectory(prefix="git-backup-bank-") as td:
            s = _backup_setup(Path(td))
            _assert_bank_reconstructs(s)
            # 备份 + 全部裸库断言全程不碰源仓库: index 与工作区文件逐字节不变
            self.assertEqual((s.src / ".git" / "index").read_bytes(), s.index_before, "源仓库 index 字节被改动")
            for name, before in s.files_before.items():
                self.assertEqual((s.src / name).read_bytes(), before, f"源仓库 {name} 字节被改动")


if __name__ == "__main__":
    unittest.main(verbosity=2)
