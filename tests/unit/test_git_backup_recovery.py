"""git.backup 恢复演练: 从备份库把本地独有状态恢复到临时 clone (计划 26-12-14-2136 batch2b)。

演练走真 git: 建源仓库 -> 配 bankPath -> backup.main() 推中立裸库 -> 新建临时 clone -> 从
backup ref 恢复 HEAD / 分支 / 已跟踪改动 / 未跟踪文件, 断言内容一致; 并断言恢复全程不碰
源仓库的工作区与 index 字节。全部落在 pytest tmp_path, 不碰任何真实 clone。

## 测试计划
- test_restore_head_branch_and_untracked_from_backup: 从 backup ref 恢复 HEAD/分支/未跟踪/已跟踪, 内容一致
- test_restore_leaves_source_worktree_and_index_unchanged: 恢复后源仓库工作区/index 字节未变
"""
from __future__ import annotations

import importlib.util
import os
import subprocess
from pathlib import Path
from types import SimpleNamespace

_SCRIPT = Path(__file__).resolve().parents[2] / ".commands" / "git" / "scripts" / "backup.py"
_spec = importlib.util.spec_from_file_location("git_backup_recovery_impl", _SCRIPT)
backup = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(backup)

# 身份走确定性 env (不依赖全局 git 配置): 后续 commit 也拿得到, 又不额外起 config 子进程。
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
    # 身份由 _git 的确定性 env 注入; 分支名固定避免 init 后额外改分支。
    _git(path, "init", "-q", "-b", branch)
    (path / "a.txt").write_text("base\n", encoding="utf-8")
    _git(path, "add", "a.txt")
    _git(path, "commit", "-qm", "base")
    return path


FEATURE_TEXT = "feature content\n"
TRACKED_TEXT = "tracked changed\n"
UNTRACKED_TEXT = "untracked content\n"


def _backup_and_restore_setup(tmp_path):
    """建源仓库 -> 配 bankPath -> backup.main() -> 新建临时 clone -> 抓本 clone 最新快照的 backup ref。"""
    src = _init_repo(tmp_path / "src")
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

    # 源仓库字节快照(备份 + 恢复后必须逐字节不变)
    index_before = (src / ".git" / "index").read_bytes()
    files_before = {p.name: p.read_bytes() for p in (src / "a.txt", src / "u.txt", src / "feature.txt")}

    bank = tmp_path / "bank.git"
    _git(src, "config", "--local", "backup.bankPath", str(bank))
    assert backup.main(["--repo", str(src)]) == 0, "备份本身必须成功"

    # 全新临时 clone: 只有 seed 提交, 不含源仓库的本地分支 / 未跟踪文件
    clone = tmp_path / "clone"
    clone.mkdir()
    _git(clone, "init", "-q", "-b", "main")
    _git(clone, "commit", "--allow-empty", "-qm", "seed")
    _git(clone, "fetch", str(bank), "+refs/backup/*:refs/backup/*")

    # 取本 clone 命名空间下最新快照段的全部 backup ref -> {ref: sha}
    cid = backup.clone_id_of(src)
    prefix = f"{backup.REF_ROOT}/{cid}/"
    refs = {}
    for line in _text(clone, "for-each-ref", "--format=%(refname) %(objectname)", prefix).splitlines():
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
        clone=clone,
        bank=bank,
        refs=refs,
        ref=ref,
        head_sha=head_sha,
        branch_sha=branch_sha,
        index_before=index_before,
        files_before=files_before,
    )


def _restore(s):
    """从 backup ref 恢复 HEAD/分支/未跟踪/已跟踪到临时 clone。"""
    clone = s.clone
    # HEAD: 备份的 HEAD commit 落成可 checkout 的分支并切过去
    _git(clone, "update-ref", "refs/heads/restored-head", s.ref("HEAD"))
    _git(clone, "checkout", "-q", "restored-head")
    # 分支: heads/<ref_component> 恢复到原分支名
    br_comp = backup.ref_component("refs/heads/feature/restore")
    _git(clone, "update-ref", "refs/heads/feature/restore", s.ref(f"heads/{br_comp}"))
    # 未跟踪文件: 从 untracked commit 的 tree 取出
    _git(clone, "checkout", "-q", s.ref("untracked"), "--", "u.txt")
    # 已跟踪改动: 从 tracked(stash) commit 的 tree 取出
    _git(clone, "checkout", "-q", s.ref("tracked"), "--", "a.txt")


def test_restore_head_branch_and_untracked_from_backup(tmp_path):
    s = _backup_and_restore_setup(tmp_path)
    _restore(s)

    # HEAD 恢复: clone HEAD 指向源 HEAD 的同一个 commit, 树里带本地独有文件
    assert _text(s.clone, "rev-parse", "HEAD") == s.head_sha
    assert (s.clone / "feature.txt").read_text(encoding="utf-8") == FEATURE_TEXT
    # 分支恢复: clone 的同名分支与源一致
    assert _text(s.clone, "rev-parse", "refs/heads/feature/restore") == s.branch_sha
    assert _text(s.src, "rev-parse", "refs/heads/feature/restore") == s.branch_sha
    # 未跟踪 / 已跟踪改动恢复内容一致
    assert (s.clone / "u.txt").read_text(encoding="utf-8") == UNTRACKED_TEXT
    assert (s.clone / "a.txt").read_text(encoding="utf-8") == TRACKED_TEXT


def test_restore_leaves_source_worktree_and_index_unchanged(tmp_path):
    s = _backup_and_restore_setup(tmp_path)
    _restore(s)

    # 恢复演练全程未碰源仓库: index 与工作区文件逐字节不变
    assert (s.src / ".git" / "index").read_bytes() == s.index_before
    for name, before in s.files_before.items():
        assert (s.src / name).read_bytes() == before, f"源仓库 {name} 字节被改动"
