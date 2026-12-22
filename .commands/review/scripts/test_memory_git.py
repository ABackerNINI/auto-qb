"""内存 git 引擎(_memory_git)直接单测 —— 计划 26-12-22-0803 §04 engine 步验收。

不用真 git 子进程, 也不用 review 包脚本的间接路径: 在 tmp_path 里手工构造最小 fixture 仓
(loose objects / DIRC index / refs / 工作树), 逐字断言 git_run()/Repo 的 stdout、stderr 与 rc。
覆盖 blob SHA-1 公式、tree/index/write-tree、status XY 与 rename 双记录、rev-list/log 顺序与
格式、diff 各输出形态、ls-remote, 以及 bad revision / 文件缺失 / 无 remote 三类失败码。

## 测试计划(每个测试函数一条)

- test_blob_sha1_formula_and_read_object: blob SHA-1 公式与 write_blob/read_object/hash-object 逐字同值
- test_hash_object_clean_filter_and_missing_file: hash-object 的 autocrlf 归一与文件缺失 rc=1
- test_init_config_and_remote_get_url: init/config/remote add/get-url 写状态与无 remote rc=128
- test_index_dirc_roundtrip_and_build_tree: 手写 DIRC index 往返与 _build_tree/tree_entries/flat_tree 精确 SHA
- test_read_tree_add_write_tree_overlay: GIT_INDEX_FILE 临时 index 的 read-tree/add/write-tree 与 .review-cache 排除
- test_commit_tree_and_parent_chain: commit 写 commit 对象与 tree/parent 链、Repo.commit 解析
- test_rev_parse_forms_and_bad_revision: rev-parse 各旗标与坏 rev rc=128
- test_status_porcelain_xy_matrix: status --porcelain 的 XY 全矩阵(-z 与非 -z)
- test_status_rename_double_record_and_consumer: 改名 -z 双记录/非 -z 箭头格式与生产 _status_entries 消费端解析
- test_status_rename_similarity_and_rm: 相似度改名与 RM 双记录、低于阈值不判 R
- test_status_no_renames_option: status --no-renames 退回 A/D 两条单记录
- test_status_rename_ordering_by_primary_path: 多条改名按新路径排序、双记录紧跟主记录
- test_rev_list_order_count_range_and_first_parent: rev-list 新->旧顺序/--count/-1/range/--first-parent
- test_rev_list_parents_and_bad_revision: rev-list --parents 逐字与坏 rev rc=128
- test_log_formats_and_bad_revision: log 的 %H/%B/%H%x1f%B%x1e/-1 与坏 rev rc=128
- test_diff_name_only_and_no_renames: diff --name-only(-z) 与 rename/--no-renames 形态
- test_diff_numstat_and_ignore_cr: diff --numstat 增删行/二进制与 --ignore-cr-at-eol
- test_diff_unified_headers_and_hunks: unified diff 头部/@@ hunk/-U0/--unified=1 逐字
- test_diff_rename_similarity_headers: unified diff 的 similarity index/rename from/rename to(F5: 逐字钉真 git 百分比)
- test_diff_rename_score_uses_git_diffcore: 行重排场景按 git spanhash/src_copied 公式得 R071, 与 difflib 分歧
- test_diff_literal_pathspec_exact: :(literal) pathspec 精确匹配(F2: sub/app.py 不混入 app.py)
- test_diff_bad_revision_rc128: 两树 diff 坏 rev rc=128
- test_ls_remote_refs_pattern_and_no_remote: ls-remote 精确 ref 行与无 remote rc=128
- test_merge_base_is_ancestor: merge-base --is-ancestor 的 rc=0/rc=1
- test_ls_files_others_and_ls_tree: ls-files --others -z 与 ls-tree -r --name-only/全长格式
- test_install_and_uninstall_intercept_git_only: install/uninstall 只拦 git、放行非 git 命令
"""

from __future__ import annotations

import hashlib
import os
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _memory_git as fg  # noqa: E402


def git(cwd: Path, *args: str, env: dict[str, str] | None = None, **kwargs) -> fg.FakeProc:
    """按生产隔离 env 口径直调引擎; 不 install shim, 保证测的是引擎本体。"""
    e = {"GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_COUNT": "0"}
    if env:
        e.update(env)
    return fg.git_run(["git", *args], {"cwd": str(cwd), "env": e, **kwargs})


def ok(proc: fg.FakeProc) -> fg.FakeProc:
    assert proc.returncode == 0, (proc.args, proc.stderr)
    return proc


def make_repo(tmp_path: Path, files: dict[str, bytes], name: str = "repo") -> Path:
    """手工 fixture 仓: init + 写工作树文件 + 引擎 add/commit。"""
    root = tmp_path / name
    root.mkdir(parents=True)
    ok(git(root, "init"))
    for rel, data in files.items():
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data)
    ok(git(root, "add", "-A"))
    ok(git(root, "commit", "-m", "init"))
    return root


def head_sha(root: Path) -> str:
    return ok(git(root, "rev-parse", "HEAD")).stdout.decode("ascii").strip()


# --------------------------------------------------------------------------- blob / 对象库


def test_blob_sha1_formula_and_read_object(tmp_path):
    root = make_repo(tmp_path, {"a.txt": b"hello\n"})
    repo = fg.Repo(root)
    data = b"hello\n"
    expected = hashlib.sha1(b"blob " + str(len(data)).encode("ascii") + b"\0" + data).hexdigest()
    assert repo.blob_sha(data) == expected
    assert ok(git(root, "hash-object", "--", "a.txt")).stdout == (expected + "\n").encode()
    sha = repo.write_blob(b"brand new\n")
    assert sha == repo.blob_sha(b"brand new\n")
    assert repo.has_object(sha)
    assert repo.read_object(sha) == ("blob", b"brand new\n")
    assert repo.blob_content(sha) == b"brand new\n"
    # 重复写同一内容幂等
    assert repo.write_blob(b"brand new\n") == sha


def test_hash_object_clean_filter_and_missing_file(tmp_path):
    root = make_repo(tmp_path, {"crlf.txt": b"a\r\nb\r\n"})
    assert ok(git(root, "hash-object", "--", "crlf.txt", env={"GIT_CONFIG_NOSYSTEM": ""})).stdout == (
        fg.Repo(root).blob_sha(b"a\nb\n") + "\n"
    ).encode()  # 非隔离 env: autocrlf=input 把 CRLF 归一
    repo = fg.Repo(root)
    repo.isolated_env = True
    assert repo.clean(b"a\r\nb\r\n") == b"a\r\nb\r\n"
    p = git(root, "hash-object", "--", "nope.txt")
    assert p.returncode == 1 and p.stderr == b"fatal: cannot open\n"


def test_init_config_and_remote_get_url(tmp_path):
    root = tmp_path / "repo"
    root.mkdir()
    ok(git(root, "init"))
    assert (root / ".git" / "HEAD").read_text() == "ref: refs/heads/master\n"
    ok(git(root, "config", "user.email", "t@example.test"))
    ok(git(root, "remote", "add", "origin", str(tmp_path / "bare")))
    assert ok(git(root, "remote", "get-url", "origin")).stdout == (str(tmp_path / "bare") + "\n").encode()
    p = git(root, "remote", "get-url", "missing")
    assert p.returncode == 128 and p.stderr == b"fatal: No such remote 'missing'\n"
    ok(git(root, "config", "--unset", "user.email"))
    assert "user.email" not in (root / ".git" / "config").read_text()


# --------------------------------------------------------------------------- tree / index / write-tree


def test_index_dirc_roundtrip_and_build_tree(tmp_path):
    root = make_repo(tmp_path, {"a.txt": b"one\n"})
    repo = fg.Repo(root)
    sha1 = repo.write_blob(b"one\n")
    sha2 = repo.write_blob(b"two\n")
    entries = {"a.txt": ("100644", sha1), "sub/longfilename10.txt": ("100644", sha2)}
    alt_index = tmp_path / "alt.index"
    repo.write_index(entries, alt_index)
    assert repo.index_entries(alt_index) == entries
    tree_sha = fg._build_tree(repo, entries)
    assert repo.read_object(tree_sha)[0] == "tree"
    assert repo.tree_entries(tree_sha) == [
        ("100644", "a.txt", sha1),
        ("40000", "sub", fg._build_tree(repo, {"longfilename10.txt": ("100644", sha2)})),
    ]
    assert repo.flat_tree(tree_sha) == entries


def test_read_tree_add_write_tree_overlay(tmp_path):
    root = make_repo(tmp_path, {"keep.py": b"one\n"})
    repo = fg.Repo(root)
    idx_file = str(tmp_path / "overlay.index")
    env = {"GIT_INDEX_FILE": idx_file}
    assert ok(git(root, "read-tree", "HEAD", env=env)).returncode == 0
    (root / "added.py").write_bytes(b"two\n")
    (root / ".review-cache").mkdir()
    (root / ".review-cache" / "junk.py").write_bytes(b"junk\n")
    ok(git(root, "add", "-A", env=env))
    tree_sha = ok(git(root, "write-tree", env=env)).stdout.decode().strip()
    expected = {"keep.py": ("100644", repo.blob_sha(b"one\n")), "added.py": ("100644", repo.blob_sha(b"two\n"))}
    assert repo.flat_tree(tree_sha) == expected
    assert fg._build_tree(repo, expected) == tree_sha


def test_commit_tree_and_parent_chain(tmp_path):
    root = make_repo(tmp_path, {"f.txt": b"v1\n"})
    repo = fg.Repo(root)
    c1 = head_sha(root)
    assert repo.commit(c1)["parents"] == []
    assert repo.commit(c1)["body"] == "init\n"
    assert repo.commit(c1)["tree"] == fg._build_tree(repo, {"f.txt": ("100644", repo.blob_sha(b"v1\n"))})
    (root / "f.txt").write_bytes(b"v2\n")
    ok(git(root, "add", "-A"))
    ok(git(root, "commit", "-m", "second"))
    c2 = head_sha(root)
    assert repo.commit(c2)["parents"] == [c1]
    assert repo.commit(c2)["body"] == "second\n"


def test_rev_parse_forms_and_bad_revision(tmp_path):
    root = make_repo(tmp_path, {"f.txt": b"v1\n"})
    sha = head_sha(root)
    assert ok(git(root, "rev-parse", "HEAD")).stdout == (sha + "\n").encode()
    assert ok(git(root, "rev-parse", "--abbrev-ref", "HEAD")).stdout == b"master\n"
    assert ok(git(root, "rev-parse", "--is-inside-work-tree")).stdout == b"true\n"
    assert ok(git(root, "rev-parse", "--show-toplevel")).stdout == (str(root.resolve()) + "\n").encode()
    p = git(root, "rev-parse", "--verify", "no-such-rev")
    assert p.returncode == 128 and b"unknown revision" in p.stderr


# --------------------------------------------------------------------------- status --porcelain


def test_status_porcelain_xy_matrix(tmp_path):
    root = make_repo(tmp_path, {"clean.txt": b"v1\n", "mod.txt": b"v1\n", "del.txt": b"v1\n"})
    assert git(root, "status", "--porcelain").stdout == b""
    assert git(root, "status", "--porcelain", "-z").stdout == b""
    (root / "new.txt").write_bytes(b"new\n")
    (root / "mod.txt").write_bytes(b"v2\n")
    (root / "del.txt").unlink()
    # 按路径排序: 工作树删除 ' D', 已跟踪修改 ' M', 未跟踪 ??
    assert git(root, "status", "--porcelain").stdout == b" D del.txt\n M mod.txt\n?? new.txt\n"
    assert git(root, "status", "--porcelain", "-z").stdout == (
        b" D del.txt\0 M mod.txt\0?? new.txt\0"
    )
    ok(git(root, "add", "-A"))
    # 暂存后: A / M / D 均在 X 列, 按路径排序
    assert git(root, "status", "--porcelain", "-z").stdout == (
        b"D  del.txt\0M  mod.txt\0A  new.txt\0"
    )


def test_status_rename_double_record_and_consumer(tmp_path):
    root = make_repo(tmp_path, {"old.txt": b"a\nb\nc\nd\ne\nf\ng\nh\n"})
    (root / "old.txt").rename(root / "new.txt")
    ok(git(root, "add", "-A"))
    # F1: -z 输出逐字两条记录, 第一记录 XY+空格+新路径, 第二记录仅旧路径
    assert git(root, "status", "--porcelain", "-z").stdout == b"R  new.txt\0old.txt\0"
    assert git(root, "status", "--porcelain").stdout == b"R  old.txt -> new.txt\n"
    # 生产消费端 review_dispatch._status_entries 的 i += 2 分支须真被走到, 只留目标路径
    import review_dispatch as rd

    fg.install()
    try:
        assert rd._status_entries(root) == [("R ", "new.txt")]
    finally:
        fg.uninstall()


def test_status_rename_similarity_and_rm(tmp_path):
    root = make_repo(tmp_path, {"old.txt": b"a\nb\nc\nd\ne\nf\ng\nh\ni\nj\n"})
    (root / "old.txt").rename(root / "new.txt")
    ok(git(root, "add", "-A"))
    (root / "new.txt").write_bytes(b"a\nb\nc\nd\ne\nf\ng\nh\ni\nJ\n")  # 90% 相似, 未暂存修改
    assert git(root, "status", "--porcelain", "-z").stdout == b"RM new.txt\0old.txt\0"
    assert git(root, "status", "--porcelain").stdout == b"RM old.txt -> new.txt\n"
    # 内容完全不同(<50% 相似)不配成 R, 暂存后回退为 A + D
    (root / "new.txt").write_bytes(b"zzz\n")
    ok(git(root, "add", "-A"))
    assert git(root, "status", "--porcelain", "-z").stdout == b"A  new.txt\0D  old.txt\0"


def test_status_no_renames_option(tmp_path):
    root = make_repo(tmp_path, {"old.txt": b"a\nb\nc\nd\ne\nf\ng\nh\n"})
    (root / "old.txt").rename(root / "new.txt")
    ok(git(root, "add", "-A"))
    assert git(root, "status", "--porcelain", "-z", "--no-renames").stdout == b"A  new.txt\0D  old.txt\0"
    assert git(root, "status", "--porcelain", "--no-renames").stdout == b"A  new.txt\nD  old.txt\n"


def test_status_rename_ordering_by_primary_path(tmp_path):
    root = make_repo(tmp_path, {"b.txt": b"a\nb\nc\nd\ne\nf\ng\nh\n1\n"})
    (root / "b.txt").rename(root / "z.txt")
    (root / "c_new.txt").write_bytes(b"new\n")
    ok(git(root, "add", "-A"))
    # 按主路径(c_new.txt < z.txt)排序, 改名旧路径紧跟自己的主记录
    assert git(root, "status", "--porcelain", "-z").stdout == (
        b"A  c_new.txt\0R  z.txt\0b.txt\0"
    )
    assert git(root, "status", "--porcelain").stdout == b"A  c_new.txt\nR  b.txt -> z.txt\n"


# --------------------------------------------------------------------------- rev-list / log


def test_rev_list_order_count_range_and_first_parent(tmp_path):
    root = make_repo(tmp_path, {"f.txt": b"v1\n"})
    c1 = head_sha(root)
    (root / "f.txt").write_bytes(b"v2\n")
    ok(git(root, "add", "-A"))
    ok(git(root, "commit", "-m", "c2"))
    c2 = head_sha(root)
    (root / "f.txt").write_bytes(b"v3\n")
    ok(git(root, "add", "-A"))
    ok(git(root, "commit", "-m", "c3"))
    c3 = head_sha(root)
    assert ok(git(root, "rev-list", "HEAD")).stdout == f"{c3}\n{c2}\n{c1}\n".encode()
    assert ok(git(root, "rev-list", "--count", "HEAD")).stdout == b"3\n"
    assert ok(git(root, "rev-list", "-1", "HEAD")).stdout == (c3 + "\n").encode()
    assert ok(git(root, "rev-list", f"{c1}..{c3}")).stdout == f"{c3}\n{c2}\n".encode()
    assert ok(git(root, "rev-list", "--first-parent", "HEAD")).stdout == f"{c3}\n{c2}\n{c1}\n".encode()


def test_rev_list_parents_and_bad_revision(tmp_path):
    root = make_repo(tmp_path, {"f.txt": b"v1\n"})
    c1 = head_sha(root)
    (root / "f.txt").write_bytes(b"v2\n")
    ok(git(root, "add", "-A"))
    ok(git(root, "commit", "-m", "c2"))
    c2 = head_sha(root)
    assert ok(git(root, "rev-list", "--parents", "-1", "HEAD")).stdout == f"{c2} {c1}\n".encode()
    p = git(root, "rev-list", "--parents", "bad-rev")
    assert p.returncode == 128 and p.stderr == b"fatal: bad revision\n"


def test_log_formats_and_bad_revision(tmp_path):
    root = make_repo(tmp_path, {"f.txt": b"v1\n"})
    c1 = head_sha(root)
    (root / "f.txt").write_bytes(b"v2\n")
    ok(git(root, "add", "-A"))
    ok(git(root, "commit", "-m", "second message\n"))
    c2 = head_sha(root)
    assert ok(git(root, "log", "--format=%H", "HEAD")).stdout == f"{c2}\n{c1}\n".encode()
    assert ok(git(root, "log", "--format=%B", "-1", "HEAD")).stdout == b"second message\n\n"
    assert ok(git(root, "log", "--format=%H%x1f%B%x1e", "-1", "HEAD")).stdout == (
        c2 + "\x1fsecond message\n\x1e\n"
    ).encode()
    p = git(root, "log", "no-such-rev")
    assert p.returncode == 128 and p.stderr == b"fatal: bad revision\n"


# --------------------------------------------------------------------------- diff


def test_diff_name_only_and_no_renames(tmp_path):
    root = make_repo(tmp_path, {"old.txt": b"a\nb\nc\nd\ne\nf\ng\nh\n"})
    c1 = head_sha(root)
    (root / "old.txt").rename(root / "new.txt")
    ok(git(root, "add", "-A"))
    ok(git(root, "commit", "-m", "rename"))
    c2 = head_sha(root)
    assert ok(git(root, "diff", "--name-only", c1, c2)).stdout == b"new.txt\nold.txt\n"
    assert ok(git(root, "diff", "--name-only", "-z", "--no-renames", c1, c2)).stdout == (
        b"new.txt\0old.txt\0"
    )
    assert ok(git(root, "diff", "--name-status", c1, c2)).stdout == b"R100\told.txt\tnew.txt\n"
    assert ok(git(root, "diff", "--name-status", "--no-renames", c1, c2)).stdout == (
        b"A\tnew.txt\nD\told.txt\n"
    )


def test_diff_numstat_and_ignore_cr(tmp_path):
    root = make_repo(tmp_path, {"a.txt": b"one\ntwo\n", "bin.dat": b"\0\x01\x02"})
    c1 = head_sha(root)
    (root / "a.txt").write_bytes(b"one\nTWO\nthree\n")
    (root / "bin.dat").write_bytes(b"\0\x01\x02\x03")
    assert ok(git(root, "diff", "--numstat", c1)).stdout == b"2\t1\ta.txt\n-\t-\tbin.dat\n"
    # CRLF 噪音在 --ignore-cr-at-eol 下不算改动
    root2 = make_repo(tmp_path, {"crlf.txt": b"one\ntwo\n"}, name="crlf")
    c = head_sha(root2)
    (root2 / "crlf.txt").write_bytes(b"one\r\ntwo\r\n")
    assert ok(git(root2, "diff", "--numstat", c)).stdout == b"2\t2\tcrlf.txt\n"
    assert ok(git(root2, "diff", "--numstat", "--ignore-cr-at-eol", c)).stdout == b""


def test_diff_unified_headers_and_hunks(tmp_path):
    root = make_repo(tmp_path, {"a.txt": b"one\ntwo\nthree\nfour\n"})
    c1 = head_sha(root)
    (root / "a.txt").write_bytes(b"one\nTWO\nthree\nfour\nfive\n")
    out = ok(git(root, "diff", c1)).stdout
    assert out.startswith(b"diff --git a/a.txt b/a.txt\nindex ")
    assert b"--- a/a.txt\n+++ b/a.txt\n" in out
    assert b"@@ -1,4 +1,5 @@\n one\n-two\n+TWO\n three\n four\n+five\n" in out
    assert ok(git(root, "diff", "-U0", c1)).stdout == (
        b"diff --git a/a.txt b/a.txt\nindex "
        + fg.Repo(root).blob_sha(b"one\ntwo\nthree\nfour\n")[:7].encode()
        + b".."
        + fg.Repo(root).blob_sha(b"one\nTWO\nthree\nfour\nfive\n")[:7].encode()
        + b" 100644\n--- a/a.txt\n+++ b/a.txt\n"
        + b"@@ -2 +2 @@ one\n-two\n+TWO\n@@ -4,0 +5 @@ four\n+five\n"
    )
    assert ok(git(root, "diff", "--unified=1", c1)).stdout == (
        b"diff --git a/a.txt b/a.txt\nindex f384549..02b5054 100644\n"
        b"--- a/a.txt\n+++ b/a.txt\n"
        b"@@ -1,4 +1,5 @@\n one\n-two\n+TWO\n three\n four\n+five\n"
    )


def test_diff_rename_similarity_headers(tmp_path):
    root = make_repo(tmp_path, {"old.txt": b"a\nb\nc\nd\ne\nf\ng\nh\ni\n"})
    c1 = head_sha(root)
    (root / "old.txt").rename(root / "new.txt")
    ok(git(root, "add", "-A"))
    ok(git(root, "commit", "-m", "rename"))
    c2 = head_sha(root)
    assert ok(git(root, "diff", c1, c2)).stdout == (
        b"diff --git a/old.txt b/new.txt\nsimilarity index 100%\nrename from old.txt\nrename to new.txt\n"
    )
    (root / "new.txt").write_bytes(b"a\nb\nc\nd\ne\nf\ng\nh\ni\nJ\n")
    out = ok(git(root, "diff", c1)).stdout
    # 真 git 对该对内容输出 similarity index 90%(spanhash/字节公式, 非 difflib 行比值的 95%)
    assert b"similarity index 90%\nrename from old.txt\nrename to new.txt\n" in out
    assert b"--- a/old.txt\n+++ b/new.txt\n" in out
    assert b" i\n+J\n" in out


def test_diff_rename_score_uses_git_diffcore(tmp_path):
    """F5: 行重排 + 个别新增时真 git 判 R071; 旧 difflib 行比值仅 21% 会漏判。"""
    src = (
        b"line18 xxxx\nline03 xxxxxxxxxxxxxxxxxxxxxx\nline07 xxxxxxxxxxxxxxxxxxx\n"
        b"line20 xxxx\nline23 xxx\nline01 xxxxxx\nline12 xxxxxxxxxxxxxxxxxx\n"
        b"line19 xxxxxxxxx\nline21 xxxxxxxxxxxxxxxxxxx\nline00 xxxxxxxxxxxx\n"
        b"line08 xxxxx\nline02 xxxxxxxxxxxxxx\nline04 xxx\n"
        b"line06 xxxxxxxxxxxxxxxxxxxxxxxxxxxx\nline17 xxxxxxxxxxxxxxx\nline13 xxxxxxxx\n"
    )
    dst = (
        b"line00 xxxxxxxxxxxx\nline21 xxxxxxxxxxxxxxxxxxx\n"
        b"line06 xxxxxxxxxxxxxxxxxxxxxxxxxxxx\nline08 xxxxx\nline07 xxxxxxxxxxxxxxxxxxx\n"
        b"line03 xxxxxxxxxxxxxxxxxxxxxx\nline13 xxxxxxxx\nline20 xxxx\n"
        b"line03 xxxxxxxxxxxxxxxxxxxxxx\nline17 xxxxxxxxxxxxxxx\n"
        b"line22 xxxxxxxxxxxxxxx\nline02 xxxxxxxxxxxxxx\n"
    )
    assert fg._rename_score(src, dst) == 71
    assert fg._rename_score(src, src) == 100
    assert fg._rename_score(b"a\n", b"totally different\n") == 0
    root = make_repo(tmp_path, {"old.txt": src})
    c1 = head_sha(root)
    (root / "old.txt").unlink()
    (root / "new.txt").write_bytes(dst)
    ok(git(root, "add", "-A"))
    ok(git(root, "commit", "-m", "rename"))
    c2 = head_sha(root)
    assert ok(git(root, "diff", "--name-status", c1, c2)).stdout == b"R071\told.txt\tnew.txt\n"
    assert b"similarity index 71%\nrename from old.txt\nrename to new.txt\n" in ok(git(root, "diff", c1, c2)).stdout
    # status 同名 rename 也走同一评分公式
    root2 = make_repo(tmp_path, {"old.txt": src}, name="status_repo")
    (root2 / "old.txt").rename(root2 / "new.txt")
    (root2 / "new.txt").write_bytes(dst)
    ok(git(root2, "add", "-A"))
    assert ok(git(root2, "status", "--porcelain", "-z")).stdout == b"R  new.txt\0old.txt\0"


def test_diff_literal_pathspec_exact(tmp_path):
    root = make_repo(tmp_path, {"app.py": b"one\n", "sub/app.py": b"sub\n", "f[1].txt": b"x\n", "f1.txt": b"y\n"})
    c1 = head_sha(root)
    for p in ("app.py", "sub/app.py", "f[1].txt", "f1.txt"):
        (root / p).write_bytes(b"changed\n")
    # F2: 后缀宽松匹配 would have pulled sub/app.py in; literal 必须逐字精确
    assert ok(git(root, "diff", "--name-only", c1, "--", ":(literal)app.py")).stdout == b"app.py\n"
    assert ok(git(root, "diff", "--name-only", c1, "--", ":(literal)f[1].txt")).stdout == b"f[1].txt\n"
    assert ok(git(root, "diff", "--name-only", c1, "--", ":(literal)sub/app.py")).stdout == b"sub/app.py\n"
    assert b"a/sub/app.py" not in ok(git(root, "diff", c1, "--", ":(literal)app.py")).stdout


def test_diff_bad_revision_rc128(tmp_path):
    root = make_repo(tmp_path, {"a.txt": b"v1\n"})
    p = git(root, "diff", "no-such-rev", "HEAD")
    assert p.returncode == 128 and p.stderr == b"fatal: bad revision\n"


# --------------------------------------------------------------------------- ls-remote / 其它只读命令


def test_ls_remote_refs_pattern_and_no_remote(tmp_path):
    bare = tmp_path / "remote.git"
    bare.mkdir()
    ok(git(bare, "init", "--bare"))
    root = make_repo(tmp_path, {"a.txt": b"v1\n"}, name="local")
    ok(git(root, "remote", "add", "origin", str(bare)))
    ok(git(root, "push", "origin", "HEAD:refs/heads/main"))
    sha = head_sha(root)
    assert ok(git(root, "ls-remote", "origin", "refs/heads/main")).stdout == (
        f"{sha}\trefs/heads/main\n"
    ).encode()
    assert ok(git(root, "ls-remote", "origin", "refs/tags/v1")).stdout == b""
    p = git(root, "ls-remote", "no-such-remote")
    assert p.returncode == 128 and p.stderr == b"fatal: 'no-such-remote' does not appear to be a git repository\n"


def test_merge_base_is_ancestor(tmp_path):
    root = make_repo(tmp_path, {"f.txt": b"v1\n"})
    c1 = head_sha(root)
    (root / "f.txt").write_bytes(b"v2\n")
    ok(git(root, "add", "-A"))
    ok(git(root, "commit", "-m", "c2"))
    c2 = head_sha(root)
    assert git(root, "merge-base", "--is-ancestor", c1, c2).returncode == 0
    assert git(root, "merge-base", "--is-ancestor", c2, c1).returncode == 1


def test_ls_files_others_and_ls_tree(tmp_path):
    root = make_repo(tmp_path, {"a.txt": b"v1\n", "sub/b.txt": b"v2\n"})
    (root / "untracked.txt").write_bytes(b"u\n")
    assert ok(git(root, "ls-files", "--others", "-z")).stdout == b"untracked.txt\0"
    assert ok(git(root, "ls-tree", "-r", "--name-only", "HEAD")).stdout == b"a.txt\nsub/b.txt\n"
    tree = ok(git(root, "ls-tree", "-r", "HEAD")).stdout.decode()
    assert "100644 blob " + fg.Repo(root).blob_sha(b"v1\n") + "\ta.txt\n" in tree


def test_install_and_uninstall_intercept_git_only(tmp_path):
    root = make_repo(tmp_path, {"a.txt": b"v1\n"})
    fg.install()
    try:
        p = subprocess.run(["git", "rev-parse", "HEAD"], cwd=str(root), capture_output=True)
        assert isinstance(p, fg.FakeProc) and p.stdout == (head_sha(root) + "\n").encode()
        p2 = subprocess.run([sys.executable, "-c", "print('real')"], capture_output=True)
        assert not isinstance(p2, fg.FakeProc) and p2.stdout.strip() == b"real"
    finally:
        fg.uninstall()
    assert subprocess.run is not None

    class _Sentinel:
        pass

    sentinel = _Sentinel()
    before = subprocess.run
    subprocess.run = sentinel  # type: ignore[assignment]
    fg.install()
    fg.uninstall()
    assert subprocess.run is sentinel
    subprocess.run = before
