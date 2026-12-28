r"""scripts/_test_lanes.py 整删核心的回归阵(从旧 _tmp_bootstrap 回归阵迁入, 计划 26-12-29-0020)。

覆盖: 只读位重试、安全阀、符号链接/junction 不跟随、目录调包竞态、身份核对、
POSIX fd 相对分支、平台分支选择 —— 原 35 条用例按新单点 scripts/_test_lanes.py 逐一迁回。

## 测试计划
- test_clear_tree_undeletable_entry_does_not_block_rest: 见函数 docstring
- test_clear_tree_skips_unreadable_subtree_and_deletes_rest: 见函数 docstring
- test_clear_tree_rereads_dir_after_clearing_readonly: 见函数 docstring
- test_clear_tree_path_branch_missing_x_clears_readonly_before_recursing: 见函数 docstring
- test_retry_after_readonly_clears_flag_and_retries_func: 见函数 docstring
- test_retry_after_readonly_ignores_other_funcs_and_links: 见函数 docstring
- test_retry_after_readonly_reaches_item_behind_parent_without_x: 见函数 docstring
- test_clear_tree_does_not_follow_links_out_of_tree: 见函数 docstring
- test_clear_tree_does_not_descend_when_dir_swapped_for_link: 见函数 docstring
- test_clear_tree_skips_readonly_clear_when_dir_swapped_after_scandir_error: 见函数 docstring
- test_clear_tree_stops_descending_when_parent_swapped_during_child_unlink: 见函数 docstring
- test_clear_tree_removes_swapped_link_before_rmdir: 见函数 docstring
- test_clear_branch_selection_by_platform: 见函数 docstring
- test_clear_tree_dispatches_to_platform_branch_without_forcing: 见函数 docstring
- test_clear_fd_posix_uses_nofollow_dirfd_calls_and_removes_tree: 见函数 docstring
- test_clear_fd_posix_removes_symlink_entries_without_following: 见函数 docstring
- test_clear_fd_posix_refuses_nofollow_swap_and_removes_link_only: 见函数 docstring
- test_clear_fd_posix_retry_after_readonly_uses_fchmod_and_dirfd: 见函数 docstring
- test_clear_fd_posix_skips_unopenable_subtree_and_deletes_rest: 见函数 docstring
- test_clear_fd_posix_readonly_dir_missing_x_clears_and_removes_tree: 见函数 docstring
- test_clear_fd_posix_child_stat_eacces_clears_parent_and_retries: 见函数 docstring
- test_clear_fd_posix_scandir_error_rereads_after_clearing_readonly: 见函数 docstring
- test_clear_fd_posix_identity_change_between_stat_and_open_skips_without_delete: 见函数 docstring
- test_clear_fd_posix_identity_change_before_rmdir_removes_link_only: 见函数 docstring
- test_clear_fd_posix_retry_and_readonly_helpers_contracts: 见函数 docstring
- test_clear_fd_posix_chmod_at_fallback_branches: 见函数 docstring
- test_clear_fd_posix_identity_inode_reuse_ctime_mismatch_skips: 见函数 docstring
- test_clear_fd_posix_entry_fd_empty_and_unopenable_parent_are_noop: 见函数 docstring
- test_clear_fd_posix_valve_stops_at_deadline: 见函数 docstring
- test_validate_containers_rejects_link_and_foreign_owner: 见函数 docstring
- test_inherited_lane_dir_ok_strict_shape: 见函数 docstring
- test_open_lock_file_rejects_post_open_identity_swap: 见函数 docstring
- test_acquire_non_busy_lock_oserror_rejects_rc3: 见函数 docstring
- test_cmd_for_subprocess_fail_closed_and_usage_errors: 见函数 docstring
- test_inherited_lane_dir_ok_accepts_ci_workdir_scoped_shape: 见函数 docstring
- test_lock_file_and_container_dirs_are_owner_only: 见函数 docstring
"""
from __future__ import annotations

import errno
import os
import shutil
import stat
import subprocess
import sys
from pathlib import Path

import pytest

import _test_lanes as lanes


@pytest.fixture()
def _windows_clear_path(monkeypatch):
    """强制走路径 + lstat 身份核对分支(Windows 分支): 这些用例打桩的是路径形态的 os.scandir / os.unlink,
    在 POSIX 上也要按同一分支验, 与平台无关。POSIX fd 相对分支的守阵另见 _PosixFdSeam 一组用例。"""
    monkeypatch.setattr(lanes, "_use_fd_relative", lambda: False)


def test_clear_tree_undeletable_entry_does_not_block_rest(tmp_path, monkeypatch):
    """树里一个删不掉的条目只跳过它(及其祖先目录), 同树其余条目照删; 返回没删净。

    钉两处: 回调本体在重试仍失败时必须吞掉(否则第一个失败就拦住整棵树的后续条目); 清空遍历确实照删其余。
    """
    root = tmp_path / "tree"
    for rel in ("a_stuck/keep.txt", "b.txt", "c/d.txt", "c/e.txt"):
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text("x", encoding="ascii")
    stuck = root / "a_stuck" / "keep.txt"
    real_unlink = os.unlink

    def flaky_unlink(path, *args, **kwargs):
        # 按 basename 认: 路径分支收到完整路径, POSIX fd 分支收到父目录 fd 下的裸名
        if os.path.basename(os.fspath(path)) == stuck.name:
            raise PermissionError(13, "in use")
        return real_unlink(path, *args, **kwargs)

    monkeypatch.setattr(os, "unlink", flaky_unlink)

    lanes._retry_after_readonly(os.unlink, str(stuck), PermissionError("in use"))  # 重试仍失败: 吞掉, 不抛

    assert lanes._clear_tree(root, lanes._now() + lanes.CLEAR_TIME_LIMIT) is False
    assert stuck.exists() and stuck.parent.is_dir() and root.is_dir(), "删不掉的条目与其祖先目录留着"
    assert not (root / "b.txt").exists() and not (root / "c").exists(), "同树其余条目照删"


def test_clear_tree_skips_unreadable_subtree_and_deletes_rest(tmp_path, monkeypatch, _windows_clear_path):
    """读不进去的子树(如提权会话建的受保护 ACL, 清只读位也读不进去)只跳过它, 同树其余照删(计划 §08.3 第 9 条)。"""
    root = tmp_path / "tree"
    for rel in ("locked/inner.txt", "open/a.txt", "b.txt"):
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text("x", encoding="ascii")
    locked = str(root / "locked")
    real_scandir = os.scandir

    def denied_scandir(path=".", *args, **kwargs):
        if os.fspath(path) == locked:
            raise PermissionError(13, "access denied")
        return real_scandir(path, *args, **kwargs)

    monkeypatch.setattr(os, "scandir", denied_scandir)
    deadline = lanes._now() + lanes.CLEAR_TIME_LIMIT

    lanes._clear_entry(locked, deadline)  # 读不进去的子树: 不抛, 原样留下
    assert lanes._clear_tree(root, deadline) is False
    assert (root / "locked" / "inner.txt").exists() and (root / "locked").is_dir(), "读不进去的子树原样跳过"
    assert not (root / "open").exists() and not (root / "b.txt").exists(), "同树其余照删"


def test_clear_tree_rereads_dir_after_clearing_readonly(tmp_path, monkeypatch, _windows_clear_path):
    """列目录第一次被挡(PermissionError): 清该目录的只读位后重读成功, 子项随后被删。

    与平台无关的打桩验法: 真只读位在 Windows 上不挡列目录, Linux CI 又以 root 跑(权限检查被绕过), 这条分支
    在两边都不会自然走到 —— 只能钉出来, 否则非 root 的 POSIX 开发机上只读子树每轮都被跳过、永久残留。
    """
    root = tmp_path / "tree"
    sub = root / "ro-dir"
    sub.mkdir(parents=True)
    (sub / "inner.txt").write_text("x", encoding="ascii")
    (root / "b.txt").write_text("y", encoding="ascii")
    real_scandir = os.scandir
    denied = {"left": 1}

    def flaky_scandir(path=".", *args, **kwargs):
        if os.fspath(path) == str(sub) and denied["left"] > 0:
            denied["left"] -= 1
            raise PermissionError(13, "access denied")
        return real_scandir(path, *args, **kwargs)

    monkeypatch.setattr(os, "scandir", flaky_scandir)
    cleared: list[str] = []
    real_clear_readonly = lanes._clear_readonly
    monkeypatch.setattr(lanes, "_clear_readonly", lambda p: (cleared.append(os.fspath(p)), real_clear_readonly(p)))

    assert lanes._clear_tree(root, lanes._now() + lanes.CLEAR_TIME_LIMIT) is True

    assert cleared == [str(sub)], "第一次被挡后必须清「该目录」的只读位, 再重读一次"
    assert denied["left"] == 0 and not root.exists(), "重读成功: 子项与整棵树删净"


def test_clear_tree_path_branch_missing_x_clears_readonly_before_recursing(tmp_path, monkeypatch, _windows_clear_path):
    """F2 路径分支: 有 r 无 x 的只读目录(0o400)列目录成功但子项 lstat 会 EACCES —— 递归前先清该目录只读位。
    F33: 清位与递归的先后也钉住(把清位块挪到递归之后, 树照样删净, 只看「清过」抓不住)。"""
    root = tmp_path / "tree"
    sub = root / "sub"
    sub.mkdir(parents=True)
    inner = sub / "inner.txt"
    inner.write_text("i", encoding="ascii")
    real_lstat = lanes._lstat_or_none

    def lstat_no_x(path):
        st = real_lstat(path)
        if st is not None and os.fspath(path) == str(sub):
            return _StatView(st, 0o400)
        return st

    monkeypatch.setattr(lanes, "_lstat_or_none", lstat_no_x)
    events: list[tuple[str, str]] = []  # 清只读位与子项删除共用的先后流水
    real_clear_readonly = lanes._clear_readonly
    real_remove_entry = lanes._remove_entry

    def spy_clear(p):
        events.append(("clear", os.fspath(p)))
        return real_clear_readonly(p)

    def spy_remove(p):
        events.append(("remove", os.fspath(p)))
        return real_remove_entry(p)

    monkeypatch.setattr(lanes, "_clear_readonly", spy_clear)
    monkeypatch.setattr(lanes, "_remove_entry", spy_remove)

    assert lanes._clear_tree(root, lanes._now() + lanes.CLEAR_TIME_LIMIT) is True

    assert ("clear", str(sub)) in events, "缺 S_IXUSR 的目录在递归前先清只读位"
    assert ("remove", str(inner)) in events, "子项经 _remove_entry 删除"
    assert events.index(("clear", str(sub))) < events.index(("remove", str(inner))), \
        f"F33: 清只读位必须早于子项递归删除: {events}"
    assert not root.exists(), "子树照删净"


def test_retry_after_readonly_clears_flag_and_retries_func(tmp_path, monkeypatch):
    """回调本体(传真 os.unlink / os.rmdir): 先清失败项与其父目录的只读位, 再重试; 只读位在重试之前就已清掉。"""
    parent = tmp_path / "sub"
    parent.mkdir()
    ro = parent / "ro.txt"
    ro.write_text("x", encoding="ascii")
    os.chmod(ro, stat.S_IREAD)
    os.chmod(parent, stat.S_IREAD)  # 只读父目录: POSIX 下 0o400 无 w+x, unlink 子项必 EACCES
    calls: list[str] = []
    real_unlink = os.unlink

    def checked_unlink(p, *args, **kwargs):
        calls.append(os.fspath(p))
        assert os.stat(p).st_mode & stat.S_IWRITE, "重试前必须已清失败项只读位"
        assert os.stat(parent).st_mode & stat.S_IWRITE, "重试前必须已清父目录只读位(POSIX 删子项需父目录 w+x)"
        return real_unlink(p, *args, **kwargs)

    monkeypatch.setattr(os, "unlink", checked_unlink)

    lanes._retry_after_readonly(os.unlink, str(ro), PermissionError("denied"))

    assert calls == [str(ro)], "原调用被重试一次"
    assert not ro.exists()

    # rmdir 同理: 删不了子目录时, 重试之前父目录的只读位已清掉
    ro_parent = tmp_path / "ro-parent"
    child = ro_parent / "child"
    child.mkdir(parents=True)
    os.chmod(ro_parent, stat.S_IREAD | stat.S_IXUSR)
    calls.clear()
    real_rmdir = os.rmdir

    def checked_rmdir(p, *args, **kwargs):
        calls.append(os.fspath(p))
        assert os.stat(ro_parent).st_mode & stat.S_IWRITE, "重试前必须已清父目录只读位(POSIX 删子目录需父目录 w+x)"
        return real_rmdir(p, *args, **kwargs)

    monkeypatch.setattr(os, "rmdir", checked_rmdir)

    lanes._retry_after_readonly(os.rmdir, str(child), PermissionError("denied"))

    assert calls == [str(child)] and not child.exists()

    # _clear_readonly 本体对一个 0o400 目录: 清位后同时带 S_IWRITE 与 S_IRWXU(POSIX 删子项要 w+x, 只补 S_IWRITE
    # 的 0o600 仍删不动子文件; Windows 只认只读位, 多送位无影响)
    ro_dir = tmp_path / "ro-dir"
    (ro_dir / "child").mkdir(parents=True)
    os.chmod(ro_dir, 0o400)
    assert not (os.stat(ro_dir).st_mode & stat.S_IWRITE), "前置: 目录确已只读"

    lanes._clear_readonly(str(ro_dir))

    mode = os.stat(ro_dir).st_mode
    assert mode & stat.S_IWRITE and mode & stat.S_IRWXU, "清位后属主 rwx 齐备(oct: %o)" % (mode & 0o777)


def _try_symlink(target: Path, link: Path, *, target_is_directory=False) -> bool:
    """尽力建符号链接并复核(少数重定向层会假成功: 不抛异常但建不出链接); 建不出返回 False 并清掉残留。"""
    try:
        os.symlink(target, link, target_is_directory=target_is_directory)
    except (OSError, NotImplementedError, AttributeError):
        return False
    if os.path.islink(link):
        return True
    if link.is_dir():
        shutil.rmtree(link, ignore_errors=True)
    elif link.exists():
        link.unlink()
    return False


def _symlink_or_skip(target: Path, link: Path) -> None:
    """本进程建不出符号链接时 skip(环境能力缺失不是代码缺陷)。"""
    if not _try_symlink(target, link):
        pytest.skip("本进程建不出符号链接(如 Windows 非特权缺 SeCreateSymbolicLinkPrivilege)")


def test_retry_after_readonly_ignores_other_funcs_and_links(tmp_path):
    """unlink / rmdir 以外的 func 不重试也不清只读; 链接条目不碰(chmod 会顺着链接改到树外文件的权限)。"""
    ro = tmp_path / "ro.txt"
    ro.write_text("x", encoding="ascii")
    os.chmod(ro, stat.S_IREAD)
    calls: list[str] = []
    lanes._retry_after_readonly(calls.append, str(ro), PermissionError("denied"))
    assert calls == [] and ro.exists() and not (os.stat(ro).st_mode & stat.S_IWRITE), "别的 func 不是只读问题: 不动它"

    outside = tmp_path / "outside" / "ro.txt"
    outside.parent.mkdir()
    outside.write_text("keep", encoding="ascii")
    os.chmod(outside, stat.S_IREAD)
    link = tmp_path / "link-to-outside"
    _symlink_or_skip(outside, link)

    lanes._retry_after_readonly(os.unlink, str(link), PermissionError("denied"))

    assert os.path.islink(link), "链接条目不动(不清只读也不删), 交给 _remove_entry 的链接分支"
    assert not (os.stat(outside).st_mode & stat.S_IWRITE), "树外只读文件的 mode 不变"


def test_retry_after_readonly_reaches_item_behind_parent_without_x(tmp_path, monkeypatch):
    """非特权 POSIX 口径(打桩模拟权限检查): 父目录没有 x(搜索位)时, 里面的失败项连 lstat / stat 都是 EACCES。

    root 不受目录权限位约束, Windows 目录的只读位也不挡访问(st_mode 恒带执行位), 真实环境里这两侧都撞不上这条,
    所以用打桩守住: 父目录在被打过清位(chmod)之前算作没有 x, 这期间里面条目的 lstat / stat 一律 EACCES。
    回调要先清父目录(让失败项够得着), 再核链接, 再清失败项自身; 重试之前两处只读位都已清掉, 文件删净。
    没有先清父目录这一步的话, 清失败项自身被 EACCES 挡掉(静默), 重试时它的只读位原样留着。
    """
    parent = tmp_path / "no-x"
    parent.mkdir()
    ro = parent / "ro.txt"
    ro.write_text("x", encoding="ascii")
    os.chmod(ro, stat.S_IREAD)
    os.chmod(parent, stat.S_IREAD)
    parent_key = os.path.normcase(os.fspath(parent))
    prefix = os.path.join(parent_key, "")
    real_stat, real_lstat, real_chmod = os.stat, os.lstat, os.chmod
    opened = {"parent": False}  # 父目录被打过清位之前, 按非特权进程的口径算作没有 x

    def _denied(p) -> bool:
        if not isinstance(p, (str, os.PathLike)):
            return False
        return not opened["parent"] and os.path.normcase(os.fspath(p)).startswith(prefix)

    def enforcing_stat(p, *args, **kwargs):
        if _denied(p):
            raise PermissionError(errno.EACCES, "simulated: parent has no search permission", os.fspath(p))
        return real_stat(p, *args, **kwargs)

    def enforcing_lstat(p, *args, **kwargs):
        if _denied(p):
            raise PermissionError(errno.EACCES, "simulated: parent has no search permission", os.fspath(p))
        return real_lstat(p, *args, **kwargs)

    def tracking_chmod(p, mode, *args, **kwargs):
        result = real_chmod(p, mode, *args, **kwargs)
        if isinstance(p, (str, os.PathLike)) and os.path.normcase(os.fspath(p)) == parent_key:
            opened["parent"] = True
        return result

    monkeypatch.setattr(os, "stat", enforcing_stat)
    monkeypatch.setattr(os, "lstat", enforcing_lstat)
    monkeypatch.setattr(os, "chmod", tracking_chmod)
    calls: list[str] = []
    real_unlink = os.unlink

    def checked_unlink(p, *args, **kwargs):
        calls.append(os.fspath(p))
        assert real_stat(p).st_mode & stat.S_IWRITE, "重试前必须已清失败项只读位"
        assert real_stat(parent).st_mode & stat.S_IWRITE, "重试前必须已清父目录只读位"
        return real_unlink(p, *args, **kwargs)

    monkeypatch.setattr(os, "unlink", checked_unlink)

    lanes._retry_after_readonly(os.unlink, str(ro), PermissionError("denied"))

    assert calls == [str(ro)], "原调用被重试一次"
    assert not ro.exists(), "失败项删净"


def test_clear_tree_does_not_follow_links_out_of_tree(tmp_path):
    """树内符号链接 / 目录符号链接 / junction 指向树外只读文件: 只删链接本身, 树删净, 树外字节与 mode 不变。"""
    outside = tmp_path / "outside"
    outside.mkdir()
    ro = outside / "ro.txt"
    ro.write_text("keep", encoding="ascii")
    os.chmod(ro, stat.S_IREAD)
    tree = tmp_path / "tree"
    (tree / "sub").mkdir(parents=True)
    (tree / "sub" / "f.txt").write_text("x", encoding="ascii")
    (tree / "sub" / "ro.txt").write_text("y", encoding="ascii")
    os.chmod(tree / "sub" / "ro.txt", stat.S_IREAD)
    kinds = []
    if _try_symlink(ro, tree / "sub" / "link-to-outside-file"):
        kinds.append("file-symlink")
    if _try_symlink(outside, tree / "dirlink-to-outside", target_is_directory=True):
        kinds.append("dir-symlink")
    if os.name == "nt":
        junction = tree / "junction-to-outside"
        made = subprocess.run(["cmd", "/c", "mklink", "/J", str(junction), str(outside)], capture_output=True)
        if made.returncode == 0:
            kinds.append("junction")
    assert kinds, "至少要验到一种链接"

    assert lanes._clear_tree(tree, lanes._now() + lanes.CLEAR_TIME_LIMIT) is True

    assert not tree.exists(), "树(含只读文件与链接条目)删净"
    assert ro.read_text(encoding="ascii") == "keep", "树外文件一个字节不碰"
    assert not (os.stat(ro).st_mode & stat.S_IWRITE), "树外只读文件的 mode 不变(chmod 没顺着链接改过去)"
    assert sorted(p.name for p in outside.iterdir()) == ["ro.txt"], "树外目录没被顺着链接清空"


def _swap_dir_for_link(target: Path, victim: Path) -> str | None:
    """把 victim 这个真目录换成指向 target 的链接, 返回链接类型; 本机建不出链接返回 None。"""
    if os.path.lexists(victim):
        shutil.rmtree(victim)
    if os.name == "nt":
        made = subprocess.run(["cmd", "/c", "mklink", "/J", str(victim), str(target)], capture_output=True)
        return "junction" if made.returncode == 0 else None
    try:
        os.symlink(target, victim, target_is_directory=True)
    except (OSError, NotImplementedError):
        return None
    return "dir-symlink"


def test_clear_tree_does_not_descend_when_dir_swapped_for_link(tmp_path, monkeypatch, _windows_clear_path):
    """判完是真目录、去列目录的途中它被换成指向树外的链接: 清单作废, 只摘链接本身, 树外一个字节不动。

    树外文件与被换走的目录里的文件同名 —— 顺着清单走下去删到的正是它, 所以这条能抓住「列完不核身份」。
    """
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "decoy.txt").write_text("outside", encoding="ascii")
    tree = tmp_path / "tree"
    victim = tree / "victim"
    victim.mkdir(parents=True)
    (victim / "decoy.txt").write_text("inside", encoding="ascii")
    (tree / "b.txt").write_text("b", encoding="ascii")
    real_scandir = os.scandir
    link = {}
    swapping = {"now": False}

    def scandir_then_swap(path=".", *args, **kwargs):
        if swapping["now"] or os.fspath(path) != str(victim):
            return real_scandir(path, *args, **kwargs)  # 调包动作自己要用的 scandir 不拦

        it = real_scandir(path, *args, **kwargs)

        class _ListThenSwap:
            def __enter__(self):
                it.__enter__()
                return self

            def __exit__(self, *exc):
                it.__exit__(*exc)
                swapping["now"] = True
                try:
                    link["kind"] = _swap_dir_for_link(outside, victim)  # 清单到手之后、递归之前: 调包
                finally:
                    swapping["now"] = False
                return False

            def __iter__(self):
                return iter(it)

        return _ListThenSwap()

    monkeypatch.setattr(os, "scandir", scandir_then_swap)

    assert lanes._clear_tree(tree, lanes._now() + lanes.CLEAR_TIME_LIMIT) is True

    if link.get("kind") is None:
        pytest.skip("本机建不出指向目录的链接, 验不到调包分支")
    assert (outside / "decoy.txt").read_text(encoding="ascii") == "outside", "树外同名文件一个字节不动"
    assert sorted(p.name for p in outside.iterdir()) == ["decoy.txt"], "树外目录没被顺着链接清空"
    assert not tree.exists() and not victim.exists(), f"只摘了链接本身({link['kind']}), 整棵树删净"


def test_clear_tree_skips_readonly_clear_when_dir_swapped_after_scandir_error(
    tmp_path, monkeypatch, _windows_clear_path
):
    """首次列目录抛 PermissionError 时目录已被换成指向树外只读目标的链接: 先核身份, 不清只读位(否则 chmod 顺着
    链接改到树外), 只摘链接本身。"""
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "decoy.txt").write_text("outside", encoding="ascii")
    os.chmod(outside, stat.S_IREAD | stat.S_IXUSR)  # 树外只读目录: 顺着链接 chmod 会改到它
    tree = tmp_path / "tree"
    victim = tree / "victim"
    victim.mkdir(parents=True)
    (victim / "inner.txt").write_text("inside", encoding="ascii")
    real_scandir = os.scandir
    link = {}
    swapping = {"now": False}

    def scandir_swap_then_deny(path=".", *args, **kwargs):
        if swapping["now"] or os.fspath(path) != str(victim):
            return real_scandir(path, *args, **kwargs)
        swapping["now"] = True
        try:
            link["kind"] = _swap_dir_for_link(outside, victim)
        finally:
            swapping["now"] = False
        raise PermissionError(13, "access denied")

    cleared: list[str] = []
    real_clear_readonly = lanes._clear_readonly

    def spy_clear_readonly(p):
        cleared.append(os.fspath(p))
        real_clear_readonly(p)

    monkeypatch.setattr(os, "scandir", scandir_swap_then_deny)
    monkeypatch.setattr(lanes, "_clear_readonly", spy_clear_readonly)

    assert lanes._clear_tree(tree, lanes._now() + lanes.CLEAR_TIME_LIMIT) is True

    if link.get("kind") is None:
        pytest.skip("本机建不出指向目录的链接, 验不到调包分支")
    assert cleared == [], "已换成链接就不许清只读位(chmod 会顺着链接改到树外)"
    assert os.stat(outside).st_mode & stat.S_IWRITE == 0, "树外目录的只读位不变"
    assert (outside / "decoy.txt").read_text(encoding="ascii") == "outside", "树外文件一个字节不动"
    assert not tree.exists() and not victim.exists(), f"只摘了链接本身({link['kind']}), 整棵树删净"


def test_clear_tree_stops_descending_when_parent_swapped_during_child_unlink(
    tmp_path, monkeypatch, _windows_clear_path
):
    """清子项的途中(删完第一个子项之后)父目录被换成指向树外的链接: 下一个子项之前重核父目录身份, 停止下钻、只摘
    链接本身 —— 否则沿链接会把树外同名文件当普通文件删掉。"""
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "b.txt").write_text("outside", encoding="ascii")
    tree = tmp_path / "tree"
    victim = tree / "victim"
    victim.mkdir(parents=True)
    (victim / "a.txt").write_text("a", encoding="ascii")
    (victim / "b.txt").write_text("b", encoding="ascii")
    real_unlink = os.unlink
    link = {}
    guard = {"now": False}

    def unlink_then_swap(path, *args, **kwargs):
        # 删掉 victim 里第一个子项之后就把 victim 换成指向树外的链接(下一个子项之前必须重核父目录身份)
        if not guard["now"] and not link and os.path.dirname(os.fspath(path)) == str(victim):
            res = real_unlink(path, *args, **kwargs)
            guard["now"] = True
            try:
                link["kind"] = _swap_dir_for_link(outside, victim)
            finally:
                guard["now"] = False
            return res
        return real_unlink(path, *args, **kwargs)

    monkeypatch.setattr(os, "unlink", unlink_then_swap)

    assert lanes._clear_tree(tree, lanes._now() + lanes.CLEAR_TIME_LIMIT) is True

    if link.get("kind") is None:
        pytest.skip("本机建不出指向目录的链接, 验不到调包分支")
    assert (outside / "b.txt").read_text(encoding="ascii") == "outside", "树外同名文件不许被沿链接删掉"
    assert sorted(p.name for p in outside.iterdir()) == ["b.txt"], "树外目录没被顺着链接清空"
    assert not tree.exists() and not victim.exists(), f"只摘了链接本身({link['kind']}), 整棵树删净"


def test_clear_tree_removes_swapped_link_before_rmdir(tmp_path, monkeypatch, _windows_clear_path):
    """清完唯一子项、rmdir 之前父目录被换成指向树外只读文件的链接: 核身份认出链接, 只摘链接本身, 不 rmdir 树外。"""
    outside = tmp_path / "outside"
    outside.mkdir()
    ro = outside / "ro.txt"
    ro.write_text("outside", encoding="ascii")
    os.chmod(ro, stat.S_IREAD)
    tree = tmp_path / "tree"
    victim = tree / "victim"
    victim.mkdir(parents=True)
    (victim / "only.txt").write_text("only", encoding="ascii")
    real_unlink = os.unlink
    link = {}
    guard = {"now": False}

    def unlink_then_swap(path, *args, **kwargs):
        if not guard["now"] and os.fspath(path) == str(victim / "only.txt"):
            res = real_unlink(path, *args, **kwargs)
            guard["now"] = True
            try:
                shutil.rmtree(victim)  # 空目录, 腾出名字
                if _try_symlink(ro, victim):
                    link["kind"] = "file-symlink"
                else:
                    link["kind"] = _swap_dir_for_link(outside, victim)
            finally:
                guard["now"] = False
            return res
        return real_unlink(path, *args, **kwargs)

    monkeypatch.setattr(os, "unlink", unlink_then_swap)

    assert lanes._clear_tree(tree, lanes._now() + lanes.CLEAR_TIME_LIMIT) is True

    if link.get("kind") is None:
        pytest.skip("本机建不出指向目标的链接, 验不到调包分支")
    assert ro.read_text(encoding="ascii") == "outside", "树外只读文件一个字节不动"
    assert os.stat(ro).st_mode & stat.S_IWRITE == 0, "树外只读文件 mode 不变"
    assert not tree.exists() and not victim.exists(), f"只摘了链接本身({link['kind']}), 整棵树删净"


# ---- POSIX fd 相对遍历(计划 26-12-19-0719 s8 F6 残余): Windows 上用假 fd 接缝验调用形态与链接拒入 ----
# 假 fd 映射到 tmp_path 下的真实目录; 只拦带 _FakeFd 的 dir_fd/fd 与 root 下的 os.open, 其余原样交回真实 os 函数。


class _StatView:
    """stat_result 的代理视图: 默认只换 st_mode 的权限位, 其余属性(含 st_reparse_tag)原样透传; ctime_ns / ino 给了就换
    st_ctime_ns / st_ino(模拟 inode 号被复用、只有 ctime 不同的那个重建目录, 或换 ino 的调包)。

    不用 os.stat_result 元组重建: Windows 上那样会丢 st_reparse_tag(变 None), 与 lstat 的 0 对不上。
    """
    __slots__ = ("_st", "st_mode", "st_ctime_ns", "st_ino")

    def __init__(
        self, st: os.stat_result, mode: int | None = None, *, ctime_ns: int | None = None, ino: int | None = None
    ):
        self._st = st
        self.st_mode = st.st_mode if mode is None else (st.st_mode & ~0o777) | mode
        self.st_ctime_ns = st.st_ctime_ns if ctime_ns is None else ctime_ns
        self.st_ino = st.st_ino if ino is None else ino

    def __getattr__(self, name):
        return getattr(self._st, name)


def _stat_with_mode(st: os.stat_result, mode: int):
    """复制 stat_result 只换权限位(保 ino/dev/类型位/reparse tag 不变): 模拟 0o400 目录缺 S_IXUSR。"""
    return _StatView(st, mode)


class _FakeFd:
    __slots__ = ("path", "closed", "snapshot")

    def __init__(self, path: Path, snapshot: os.stat_result):
        self.path = path
        self.closed = False
        self.snapshot = snapshot  # 打开那一刻的身份快照(fstat 取它, 不按路径重解析)


class _PosixFdSeam:
    """在 Windows 上模拟 POSIX 的 fd 相对遍历: 记录每次调用的形态, 并可按需注入失败 / 换链接 / 换目录。"""
    def __init__(self, monkeypatch, root: Path):
        self.root = root.resolve()
        self.calls: list[tuple] = []
        self.fds: list[_FakeFd] = []
        self.fail_log: list[tuple[str, str, int]] = []
        self._fail: dict[tuple[str, str], list] = {}
        self.swap_on_open: dict[str, Path] = {}
        self.replace_dir_on_open: dict[str, Path] = {}  # open 前换成另一个目录(身份变化, open 仍成功)
        self.swap_before_rmdir: dict[str, Path] = {}  # 列完子项后的那次 stat 前换成链接
        self.mode_override: dict[str, int] = {}  # 目录权限位覆盖(模拟缺 S_IXUSR 的只读目录)
        self.chmod_nofollow_ok = False  # True 时假 chmod 接受 follow_symlinks=False; 默认抛 ValueError(仿 Linux)
        self.ctime_shift_on_open: dict[str, int] = {}  # 打开后 fstat 的 ctime 偏移(模拟 inode 号复用的重建目录)
        self._scandir_done: set[str] = set()
        self._rmdir_swapped: set[str] = set()
        self.on_call = None
        self._swapping = False  # 换链接/换目录动作本身(rmtree / symlink / stat)直通真实 os, 不被自己的桩记录
        real = {
            n: getattr(os, n, None)
            for n in ("open", "stat", "lstat", "unlink", "rmdir", "scandir", "fstat", "fchmod", "chmod", "close")
        }
        self._real = real

        def rel_of(full: Path) -> str | None:
            # 不 resolve(会顺着符号链接解析到树外): 只做 abspath + 归一; 不在 root 下返回 None
            norm = Path(os.path.normcase(os.path.abspath(str(full))))
            root_norm = Path(os.path.normcase(str(self.root)))
            try:
                return norm.relative_to(root_norm).as_posix()
            except ValueError:
                return None

        def record(kind, *args):
            self.calls.append((kind, *args))
            if self.on_call is not None:
                self.on_call(kind, args[0] if args else "")

        def maybe_fail(op: str, rel: str) -> None:
            rec = self._fail.get((op, rel))
            if rec and rec[1] > 0:
                rec[1] -= 1
                self.fail_log.append((op, rel, rec[0]))
                raise OSError(rec[0], f"injected {op} failure: {rel}")

        def stat_view(full: Path, rel: str, *, follow_symlinks: bool = False) -> os.stat_result:
            st = real["lstat"](full) if not follow_symlinks else real["stat"](full)
            if rel in self.mode_override:
                st = _stat_with_mode(st, self.mode_override[rel])
            return st

        def snapshot_of(full: Path, rel: str) -> os.stat_result:
            # 打开那一刻的身份快照(fstat 取它, 不按路径重解析); 按需只偏移 ctime, ino / dev / 类型位照旧
            st = stat_view(full, rel)
            shift = self.ctime_shift_on_open.get(rel)
            return st if not shift else _StatView(st, ctime_ns=st.st_ctime_ns + shift)

        def fake_open(path, flags, mode=0o777, *, dir_fd=None):
            if self._swapping:
                return real["open"](path, flags, mode, dir_fd=dir_fd)
            if isinstance(dir_fd, _FakeFd):
                full = dir_fd.path / path
                rel = rel_of(full)
                record("open", rel, flags, True, full.is_dir())
                if rel in self.swap_on_open:
                    target = self.swap_on_open.pop(rel)
                    self._swapping = True
                    try:
                        if full.is_dir():
                            shutil.rmtree(full)
                        elif full.exists() or full.is_symlink():
                            full.unlink()
                        if not _try_symlink(target, full, target_is_directory=True):
                            raise AssertionError("本机建不出符号链接, 无法模拟换链接")
                    finally:
                        self._swapping = False
                    raise OSError(errno.ELOOP, "Too many levels of symbolic links")
                if rel in self.replace_dir_on_open:
                    target = self.replace_dir_on_open.pop(rel)
                    self._swapping = True
                    try:
                        # 先把新目录拷到旁边(此时旧目录还在, 新 inode 必然不同于旧 inode), 再换名顶上:
                        # 不能先 rmtree 再 copytree 同名 —— 文件系统可能立即复用刚释放的 inode, 身份核对就抓不到
                        fresh = full.with_name(full.name + ".replacement")
                        shutil.copytree(target, fresh)
                        if full.is_dir():
                            shutil.rmtree(full)
                        elif full.exists() or full.is_symlink():
                            full.unlink()
                        os.rename(fresh, full)
                    finally:
                        self._swapping = False
                maybe_fail("open", rel)
                if flags & lanes._POSIX_O_NOFOLLOW and full.is_symlink():
                    raise OSError(errno.ELOOP, "Too many levels of symbolic links")
                if flags & lanes._POSIX_O_DIRECTORY and not full.is_dir():
                    raise NotADirectoryError(errno.ENOTDIR, "not a directory")
                fd = _FakeFd(full, snapshot_of(full, rel))
                self.fds.append(fd)
                return fd
            full = Path(path)
            rel = rel_of(full)
            if rel is None:
                return real["open"](path, flags, mode)
            record("open-root", rel, flags, False)
            if flags & lanes._POSIX_O_NOFOLLOW and full.is_symlink():
                raise OSError(errno.ELOOP, "Too many levels of symbolic links")
            if not full.exists():
                raise FileNotFoundError(errno.ENOENT, "no such file or directory", path)
            if flags & lanes._POSIX_O_DIRECTORY and not full.is_dir():
                raise NotADirectoryError(errno.ENOTDIR, "not a directory")
            fd = _FakeFd(full, snapshot_of(full, rel))
            self.fds.append(fd)
            return fd

        def fake_stat(path, *, dir_fd=None, follow_symlinks=True):
            if isinstance(dir_fd, _FakeFd):
                full = dir_fd.path / path
                rel = rel_of(full)
                record("stat", rel, follow_symlinks)
                maybe_fail("stat", rel)
                if rel in self.swap_before_rmdir and rel in self._scandir_done and rel not in self._rmdir_swapped:
                    target = self.swap_before_rmdir.pop(rel)
                    self._rmdir_swapped.add(rel)
                    self._swapping = True
                    try:
                        if full.is_dir():
                            shutil.rmtree(full)
                        elif full.exists() or full.is_symlink():
                            full.unlink()
                        if not _try_symlink(target, full, target_is_directory=True):
                            raise AssertionError("本机建不出符号链接, 无法模拟换链接")
                    finally:
                        self._swapping = False
                return stat_view(full, rel, follow_symlinks=follow_symlinks)
            return real["stat"](path) if follow_symlinks else real["lstat"](path)

        def fake_unlink(path, *, dir_fd=None):
            if self._swapping:
                return real["unlink"](path, dir_fd=dir_fd)
            if isinstance(dir_fd, _FakeFd):
                full = dir_fd.path / path
                rel = rel_of(full)
                record("unlink", rel, True, os.fspath(path))
                maybe_fail("unlink", rel)
                return real["unlink"](full)
            return real["unlink"](path)

        def fake_rmdir(path, *, dir_fd=None):
            if self._swapping:
                return real["rmdir"](path, dir_fd=dir_fd)
            if isinstance(dir_fd, _FakeFd):
                full = dir_fd.path / path
                rel = rel_of(full)
                record("rmdir", rel, True, os.fspath(path))
                maybe_fail("rmdir", rel)
                return real["rmdir"](full)
            return real["rmdir"](path)

        def fake_scandir(path="."):
            if self._swapping:
                return real["scandir"](path)
            if isinstance(path, _FakeFd):
                rel = rel_of(path.path)
                record("scandir", rel, True)
                maybe_fail("scandir", rel)
                self._scandir_done.add(rel)
                return real["scandir"](path.path)
            record("scandir-path", str(path), False)
            return real["scandir"](path)

        def fake_fstat(fd):
            if isinstance(fd, _FakeFd):
                record("fstat", rel_of(fd.path), True)
                return fd.snapshot
            return real["fstat"](fd)

        def fake_fchmod(fd, mode):
            if isinstance(fd, _FakeFd):
                rel = rel_of(fd.path)
                record("fchmod", rel, mode)
                if rel in self.mode_override:
                    self.mode_override.pop(rel)  # 真 chmod 改了实际 mode, 后续 stat 看到新值
                fd.snapshot = _stat_with_mode(fd.snapshot, mode)
                return real["chmod"](fd.path, mode)  # 假 fd 落到路径 chmod; 不依赖 os.fchmod 存在(F1)
            fn = real.get("fchmod")
            if fn is None:
                raise AttributeError("fchmod")
            return fn(fd, mode)

        def fake_chmod(path, mode, *, dir_fd=None, follow_symlinks=True):
            if isinstance(dir_fd, _FakeFd):
                full = dir_fd.path / path
                if follow_symlinks is False:
                    record("chmod-nofollow-attempt", rel_of(full), mode)
                    maybe_fail("chmod-nofollow", rel_of(full))
                    if not self.chmod_nofollow_ok:
                        # 与真 Linux 一致: dir_fd 与 follow_symlinks=False 不可同用
                        raise ValueError("chmod: cannot use dir_fd and follow_symlinks together")
                    return real["chmod"](full, mode)
                record("chmod", rel_of(full), mode, follow_symlinks)
                return real["chmod"](full, mode)
            return real["chmod"](path, mode)

        def fake_close(fd):
            if isinstance(fd, _FakeFd):
                fd.closed = True
                record("close", rel_of(fd.path))
                return None
            return real["close"](fd)

        monkeypatch.setattr(os, "open", fake_open)
        monkeypatch.setattr(os, "stat", fake_stat)
        monkeypatch.setattr(os, "unlink", fake_unlink)
        monkeypatch.setattr(os, "rmdir", fake_rmdir)
        monkeypatch.setattr(os, "scandir", fake_scandir)
        monkeypatch.setattr(os, "fstat", fake_fstat)
        monkeypatch.setattr(os, "fchmod", fake_fchmod, raising=False)
        monkeypatch.setattr(os, "chmod", fake_chmod)
        # 假 chmod 能力表: 让 _chmod_at 的能力检查认得这个替身(真 POSIX 上 Windows 下都不会走到这里)
        monkeypatch.setattr(os, "supports_follow_symlinks", set(os.supports_follow_symlinks) | {fake_chmod})
        monkeypatch.setattr(os, "close", fake_close)

    def fail(self, op: str, rel: str, errno_: int, times: int = 1) -> None:
        self._fail[(op, rel)] = [errno_, times]


def test_clear_branch_selection_by_platform():
    """清空遍历分支选择: POSIX 走 fd 相对遍历, Windows 走路径 + lstat 身份核对(单一接缝)。"""
    assert lanes._use_fd_relative() is (os.name != "nt")


def test_clear_tree_dispatches_to_platform_branch_without_forcing(tmp_path, monkeypatch):
    """F19 端到端分支选择(不 monkeypatch _use_fd_relative): 按平台真的走到对应分支 —— POSIX 走 _clear_entry_fd,
    Windows 走路径 + lstat 核对(_lstat_or_none); 接缝被写死成 False/True 都能被这条抓住。"""
    tree = tmp_path / "tree"
    (tree / "sub").mkdir(parents=True)
    (tree / "sub" / "a.txt").write_text("a", encoding="ascii")
    fd_calls: list[str] = []
    win_calls: list[str] = []
    real_fd = lanes._clear_entry_fd
    real_lstat = lanes._lstat_or_none

    def spy_fd(path, deadline):
        fd_calls.append(path)
        return real_fd(path, deadline)

    def spy_lstat(path):
        win_calls.append(path)
        return real_lstat(path)

    monkeypatch.setattr(lanes, "_clear_entry_fd", spy_fd)
    monkeypatch.setattr(lanes, "_lstat_or_none", spy_lstat)

    assert lanes._clear_tree(tree, lanes._now() + lanes.CLEAR_TIME_LIMIT) is True

    if os.name == "nt":
        assert win_calls and not fd_calls, "Windows 必须走路径分支(_lstat_or_none), 不走 fd 相对分支"
    else:
        assert fd_calls and not win_calls, "POSIX 必须走 fd 相对分支(_clear_entry_fd), 不走路径分支"
    assert not tree.exists()


def test_clear_fd_posix_uses_nofollow_dirfd_calls_and_removes_tree(tmp_path, monkeypatch):
    """POSIX 分支调用形态: 目录一律 O_RDONLY|O_DIRECTORY|O_NOFOLLOW 打开, stat 带 dir_fd 与 follow_symlinks=False,
    unlink/rmdir 全部 dir_fd 相对(收到裸名不是路径), 只读条目按 fd fchmod 清位, fd 全部关闭。"""
    tree = tmp_path / "tree"
    (tree / "sub" / "deep").mkdir(parents=True)
    (tree / "a.txt").write_text("a", encoding="ascii")
    (tree / "sub" / "b.txt").write_text("b", encoding="ascii")
    (tree / "sub" / "deep" / "c.txt").write_text("c", encoding="ascii")
    ro = tree / "sub" / "ro.txt"
    ro.write_text("r", encoding="ascii")
    os.chmod(ro, stat.S_IREAD)
    seam = _PosixFdSeam(monkeypatch, tmp_path)
    # 只读文件在 root 下 unlink 直接成功, 清只读位分支不会自然走到: 注入一次 EACCES 逼出重试清位路径
    seam.fail("unlink", "tree/sub/ro.txt", errno.EACCES, times=1)
    monkeypatch.setattr(lanes, "_use_fd_relative", lambda: True)

    assert lanes._clear_tree(tree, lanes._now() + lanes.CLEAR_TIME_LIMIT) is True
    assert not tree.exists()

    opens = [c for c in seam.calls if c[0] == "open"]
    assert opens, "至少打开过子目录"
    for _kind, rel, flags, has_dir_fd, is_dir in opens:
        assert has_dir_fd is True, f"子目录打开必须 dir_fd 相对: {rel}"
        assert flags & lanes._POSIX_O_NOFOLLOW, f"打开必须带 O_NOFOLLOW: {rel}"
        if is_dir:
            assert flags & lanes._POSIX_O_DIRECTORY, f"目录打开必须带 O_DIRECTORY: {rel}"
    root_opens = [c for c in seam.calls if c[0] == "open-root"]
    assert len(root_opens) == 1 and root_opens[0][1] == ".", "根父目录 fd 只按路径开一次"
    assert root_opens[0][2] & lanes._POSIX_O_DIRECTORY and root_opens[0][2] & lanes._POSIX_O_NOFOLLOW, \
        "父目录打开也带 O_NOFOLLOW(F5)"
    for kind, rel, has_dir_fd, raw in [c for c in seam.calls if c[0] in ("unlink", "rmdir")]:
        assert has_dir_fd is True, f"{kind} 必须 dir_fd 相对: {rel}"
        assert "/" not in raw and "\\" not in raw, f"{kind} 收到的是裸名不是路径: {raw}"
    stats = [c for c in seam.calls if c[0] == "stat"]
    assert stats and all(c[2] is False for c in stats), "stat 一律 follow_symlinks=False"
    assert any(c[0] == "fchmod" and c[1].endswith("ro.txt") for c in seam.calls), "只读条目按 fd 清只读位"
    assert not any(c[0] == "chmod" for c in seam.calls), "fd 分支不退回路径 chmod"
    # F18: fstat / scandir / close 调用形态
    fstats = [c for c in seam.calls if c[0] == "fstat"]
    assert fstats and all(c[2] is True for c in fstats), "fstat 按 fd 取身份(F18)"
    scandirs = [c for c in seam.calls if c[0] in ("scandir", "scandir-path")]
    assert scandirs and all(c[2] is True for c in scandirs), "scandir 只收 fd, 不收路径串(F18)"
    assert not any(c[0] == "scandir-path" for c in seam.calls)
    assert seam.fds and all(fd.closed for fd in seam.fds), "所有假 fd 都已关闭"
    closed_names = [c[1] for c in seam.calls if c[0] == "close"]
    assert len(closed_names) == len(seam.fds), "每个 fd 都有对应 close(F18)"
    # F3: 非目录条目打开带 O_NONBLOCK(FIFO 不阻塞)
    for _kind, rel, flags, has_dir_fd, is_dir in opens:
        if not is_dir:
            assert flags & lanes._POSIX_O_NONBLOCK, f"非目录打开必须带 O_NONBLOCK: {rel}"


def test_clear_fd_posix_removes_symlink_entries_without_following(tmp_path, monkeypatch):
    """POSIX 分支: 树内符号链接 / 目录符号链接只按 dir_fd unlink 链接本身, 不打开、不列目录、不清只读, 树外不动。"""
    outside = tmp_path / "outside"
    outside.mkdir()
    ro = outside / "ro.txt"
    ro.write_text("keep", encoding="ascii")
    os.chmod(ro, stat.S_IREAD)
    tree = tmp_path / "tree"
    (tree / "sub").mkdir(parents=True)
    (tree / "sub" / "f.txt").write_text("x", encoding="ascii")
    link_file = tree / "sub" / "link-file"
    link_dir = tree / "dirlink"
    _symlink_or_skip(ro, link_file)
    if not _try_symlink(outside, link_dir, target_is_directory=True):
        pytest.skip("本机建不出目录符号链接, 验不到链接拒入")
    seam = _PosixFdSeam(monkeypatch, tmp_path)
    monkeypatch.setattr(lanes, "_use_fd_relative", lambda: True)

    assert lanes._clear_tree(tree, lanes._now() + lanes.CLEAR_TIME_LIMIT) is True

    assert not tree.exists(), "树(含链接条目)删净"
    assert ro.read_text(encoding="ascii") == "keep" and not (os.stat(ro).st_mode & stat.S_IWRITE), "树外只读文件不动"
    assert sorted(p.name for p in outside.iterdir()) == ["ro.txt"], "树外目录没被顺着链接清空"
    assert not any(c[0] == "open" and c[1] in ("tree/sub/link-file", "tree/dirlink") for c in seam.calls), "链接不走打开"
    assert not any(c[0] == "scandir" and c[1] == "tree/dirlink" for c in seam.calls), "目录链接不许列目录"
    assert any(c[0] == "unlink" and c[1] == "tree/sub/link-file" for c in seam.calls)
    assert any(c[0] == "unlink" and c[1] == "tree/dirlink" for c in seam.calls)
    assert not any(c[0] == "fchmod" and "link" in c[1] for c in seam.calls), "链接不清只读"


def test_clear_fd_posix_refuses_nofollow_swap_and_removes_link_only(tmp_path, monkeypatch):
    """POSIX 分支: stat 判真目录后、O_NOFOLLOW 打开前名字被换成指向树外的链接 -> 打开拒入, 退回 stat 认出链接,
    只摘链接本身, 不下钻、不删树外文件。"""
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "decoy.txt").write_text("outside", encoding="ascii")
    tree = tmp_path / "tree"
    victim = tree / "victim"
    victim.mkdir(parents=True)
    (victim / "decoy.txt").write_text("inside", encoding="ascii")
    (tree / "b.txt").write_text("b", encoding="ascii")
    probe = tmp_path / "probe-link"
    if not _try_symlink(outside, probe, target_is_directory=True):
        pytest.skip("本机建不出目录符号链接, 验不到 O_NOFOLLOW 拒入")
    probe.unlink()
    seam = _PosixFdSeam(monkeypatch, tmp_path)
    seam.swap_on_open["tree/victim"] = outside
    monkeypatch.setattr(lanes, "_use_fd_relative", lambda: True)

    assert lanes._clear_tree(tree, lanes._now() + lanes.CLEAR_TIME_LIMIT) is True

    assert (outside / "decoy.txt").read_text(encoding="ascii") == "outside", "树外同名文件一个字节不动"
    assert sorted(p.name for p in outside.iterdir()) == ["decoy.txt"], "树外目录没被顺着链接清空"
    assert not tree.exists() and not victim.exists(), "只摘了链接本身, 整棵树删净"
    victim_opens = [c for c in seam.calls if c[0] == "open" and c[1] == "tree/victim"]
    assert victim_opens and victim_opens[0][2] & lanes._POSIX_O_NOFOLLOW, "打开 victim 必带 O_NOFOLLOW"
    assert not any(c[0] == "scandir" and c[1] == "tree/victim" for c in seam.calls), "拒入后不许列目录"
    assert not any(c[0] in ("unlink", "rmdir") and "decoy" in c[1] for c in seam.calls), "树外文件不许被删"
    assert any(c[0] == "unlink" and c[1] == "tree/victim" for c in seam.calls), "链接本身被 dir_fd unlink 摘掉"
    assert all(fd.closed for fd in seam.fds), "所有假 fd 都已关闭"


def test_clear_fd_posix_retry_after_readonly_uses_fchmod_and_dirfd(tmp_path, monkeypatch):
    """POSIX 分支删除失败重试: 第一次 unlink 失败(EACCES)后按 fd 清条目与父目录只读位, 再按 dir_fd 重试成功;
    全程不走路径 chmod。"""
    tree = tmp_path / "tree"
    tree.mkdir()
    ro = tree / "ro.txt"
    ro.write_text("r", encoding="ascii")
    os.chmod(ro, stat.S_IREAD)
    seam = _PosixFdSeam(monkeypatch, tmp_path)
    seam.fail("unlink", "tree/ro.txt", errno.EACCES, times=1)
    monkeypatch.setattr(lanes, "_use_fd_relative", lambda: True)

    assert lanes._clear_tree(tree, lanes._now() + lanes.CLEAR_TIME_LIMIT) is True

    assert not tree.exists()
    unlinks = [c for c in seam.calls if c[0] == "unlink" and c[1] == "tree/ro.txt"]
    assert len(unlinks) == 2 and all(c[2] is True for c in unlinks), "失败后按 dir_fd 重试一次"
    fchmods = [c for c in seam.calls if c[0] == "fchmod"]
    assert any(c[1] == "tree/ro.txt" for c in fchmods), "失败项按 fd 清只读位"
    assert any(c[1] == "tree" for c in fchmods), "父目录也按 fd 清只读位"
    assert not any(c[0] == "chmod" for c in seam.calls), "fd 分支不退回路径 chmod"
    assert all(fd.closed for fd in seam.fds)


def test_clear_fd_posix_skips_unopenable_subtree_and_deletes_rest(tmp_path, monkeypatch):
    """POSIX 分支: 打不开的子树(受保护 ACL)清只读位重试一次仍打不开就跳过它, 同树其余照删, 返回没删净。"""
    tree = tmp_path / "tree"
    (tree / "locked").mkdir(parents=True)
    (tree / "locked" / "inner.txt").write_text("i", encoding="ascii")
    (tree / "open").mkdir()
    (tree / "open" / "a.txt").write_text("a", encoding="ascii")
    (tree / "b.txt").write_text("b", encoding="ascii")
    seam = _PosixFdSeam(monkeypatch, tmp_path)
    seam.fail("open", "tree/locked", errno.EACCES, times=999)
    monkeypatch.setattr(lanes, "_use_fd_relative", lambda: True)

    assert lanes._clear_tree(tree, lanes._now() + lanes.CLEAR_TIME_LIMIT) is False

    assert (tree / "locked" / "inner.txt").exists(), "打不开的子树原样跳过"
    assert not (tree / "open").exists() and not (tree / "b.txt").exists(), "同树其余照删"
    locked_opens = [c for c in seam.calls if c[0] == "open" and c[1] == "tree/locked"]
    assert len(locked_opens) == 2, "F17: 第一次失败 -> 清只读位 -> 恰重试一次"
    assert all(c[2] & lanes._POSIX_O_NOFOLLOW for c in locked_opens)
    # F17: 钉两次 open 的失败原因(EACCES)与清位调用在第二次 open 之前
    assert [e for op, _rel, e in seam.fail_log if op == "open"] == [errno.EACCES, errno.EACCES]
    open_idx = [i for i, c in enumerate(seam.calls) if c[0] == "open" and c[1] == "tree/locked"]
    clear_idx = [i for i, c in enumerate(seam.calls) if c[0] in ("fchmod", "chmod") and c[1] == "tree/locked"]
    assert clear_idx and open_idx[0] < clear_idx[0] < open_idx[1], \
        f"F17: 清只读位必须发生在两次 open 之间: open={open_idx} clear={clear_idx}"
    assert all(fd.closed for fd in seam.fds)


def test_clear_fd_posix_readonly_dir_missing_x_clears_and_removes_tree(tmp_path, monkeypatch):
    """F2: 只读目录(0o400 有 r 无 x)打开成功后 fst 缺 S_IXUSR: 先按 fd 清只读位再列目录/删子项, 整棵删净。"""
    tree = tmp_path / "tree"
    sub = tree / "sub"
    sub.mkdir(parents=True)
    (sub / "inner.txt").write_text("i", encoding="ascii")
    seam = _PosixFdSeam(monkeypatch, tmp_path)
    seam.mode_override["tree/sub"] = 0o400  # 模拟 0o400 目录: 有 r 无 x
    monkeypatch.setattr(lanes, "_use_fd_relative", lambda: True)

    assert lanes._clear_tree(tree, lanes._now() + lanes.CLEAR_TIME_LIMIT) is True

    assert not tree.exists(), "缺 x 的只读目录也要整棵删净"
    fchmods = [c for c in seam.calls if c[0] == "fchmod" and c[1] == "tree/sub"]
    assert fchmods, "F2: 缺 S_IXUSR 时先 _clear_readonly_fd(dfd)"
    first_clear = next(i for i, c in enumerate(seam.calls) if c[0] == "fchmod" and c[1] == "tree/sub")
    first_scandir = next(i for i, c in enumerate(seam.calls) if c[0] == "scandir" and c[1] == "tree/sub")
    assert first_clear < first_scandir, "F2: 清只读位在列目录之前"
    assert all(fd.closed for fd in seam.fds)


def test_clear_fd_posix_child_stat_eacces_clears_parent_and_retries(tmp_path, monkeypatch):
    """F2: 子项 stat 遇 EACCES(父目录缺 x) -> 清父目录只读位再重试 stat, 子树照删净。"""
    tree = tmp_path / "tree"
    (tree / "sub").mkdir(parents=True)
    (tree / "sub" / "inner.txt").write_text("i", encoding="ascii")
    seam = _PosixFdSeam(monkeypatch, tmp_path)
    seam.fail("stat", "tree/sub/inner.txt", errno.EACCES, times=1)
    monkeypatch.setattr(lanes, "_use_fd_relative", lambda: True)

    assert lanes._clear_tree(tree, lanes._now() + lanes.CLEAR_TIME_LIMIT) is True

    assert not tree.exists(), "EACCES 后清父目录只读位重试, 子树照删净"
    assert any(c[0] == "fchmod" and c[1] == "tree/sub" for c in seam.calls), "父目录按 fd 清只读位"
    assert any(c[0] == "stat" and c[1] == "tree/sub/inner.txt" for c in seam.calls)
    assert all(fd.closed for fd in seam.fds)


def test_clear_fd_posix_scandir_error_rereads_after_clearing_readonly(tmp_path, monkeypatch):
    """F16: scandir(dfd) 抛 EACCES -> 清 dfd 与父目录只读位后重读成功, 子树删净。"""
    tree = tmp_path / "tree"
    (tree / "sub").mkdir(parents=True)
    (tree / "sub" / "inner.txt").write_text("i", encoding="ascii")
    seam = _PosixFdSeam(monkeypatch, tmp_path)
    seam.fail("scandir", "tree/sub", errno.EACCES, times=1)
    monkeypatch.setattr(lanes, "_use_fd_relative", lambda: True)

    assert lanes._clear_tree(tree, lanes._now() + lanes.CLEAR_TIME_LIMIT) is True

    assert not tree.exists()
    scandirs = [c for c in seam.calls if c[0] == "scandir" and c[1] == "tree/sub"]
    assert len(scandirs) == 2, "列目录失败后重读一次"
    assert any(c[0] == "fchmod" and c[1] == "tree/sub" for c in seam.calls)
    assert all(fd.closed for fd in seam.fds)


def test_clear_fd_posix_identity_change_between_stat_and_open_skips_without_delete(tmp_path, monkeypatch):
    """F13: stat 判真目录后、open 前名字被换成另一个目录(新 inode, 不是链接): open 成功但 fstat 身份对不上 ->
    不进、不删(不列目录、不 unlink 子项、不 rmdir)。"""
    tree = tmp_path / "tree"
    victim = tree / "victim"
    victim.mkdir(parents=True)
    (victim / "inner.txt").write_text("inside", encoding="ascii")
    (tree / "b.txt").write_text("b", encoding="ascii")
    decoy = tmp_path / "decoy"
    decoy.mkdir()
    (decoy / "secret.txt").write_text("secret", encoding="ascii")
    seam = _PosixFdSeam(monkeypatch, tmp_path)
    seam.replace_dir_on_open["tree/victim"] = decoy
    monkeypatch.setattr(lanes, "_use_fd_relative", lambda: True)

    assert lanes._clear_tree(tree, lanes._now() + lanes.CLEAR_TIME_LIMIT) is False

    assert (tree / "b.txt").exists() is False, "同树其余照删"
    assert (victim / "secret.txt").exists(), "身份变化后换成的新目录原样保留(没被删、没被列)"
    assert (decoy / "secret.txt").exists(), "被拷贝的 decoy 目录也没被碰"
    assert not any(c[0] == "scandir" and c[1] == "tree/victim" for c in seam.calls), "身份不符不进、不列目录"
    assert not any(c[0] == "unlink" and c[1].endswith("secret.txt") for c in seam.calls)
    assert not any(c[0] == "rmdir" and c[1] == "tree/victim" for c in seam.calls)
    assert any(c[0] == "fstat" for c in seam.calls)
    assert all(fd.closed for fd in seam.fds)


def test_clear_fd_posix_identity_change_before_rmdir_removes_link_only(tmp_path, monkeypatch):
    """F14: 清完子项后、rmdir 前名字被换成指向树外目录的链接: 再核身份发现不是同一目录 -> 只摘链接本身,
    不 rmdir 树外目录、不动树外内容。"""
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "keep.txt").write_text("keep", encoding="ascii")
    tree = tmp_path / "tree"
    victim = tree / "victim"
    victim.mkdir(parents=True)
    (victim / "only.txt").write_text("only", encoding="ascii")
    probe = tmp_path / "probe-link"
    if not _try_symlink(outside, probe, target_is_directory=True):
        pytest.skip("本机建不出目录符号链接, 验不到 rmdir 前换链接")
    probe.unlink()
    seam = _PosixFdSeam(monkeypatch, tmp_path)
    seam.swap_before_rmdir["tree/victim"] = outside
    monkeypatch.setattr(lanes, "_use_fd_relative", lambda: True)

    assert lanes._clear_tree(tree, lanes._now() + lanes.CLEAR_TIME_LIMIT) is True

    assert (outside / "keep.txt").read_text(encoding="ascii") == "keep", "树外目录内容不动"
    assert sorted(p.name for p in outside.iterdir()) == ["keep.txt"]
    assert not tree.exists() and not victim.exists(), "只摘了链接本身, 整棵树删净"
    assert not any(c[0] == "rmdir" and c[1] == "tree/victim" for c in seam.calls), "身份变了不 rmdir"
    assert any(c[0] == "unlink" and c[1] == "tree/victim" for c in seam.calls), "链接本身被 dir_fd unlink 摘掉"
    assert all(fd.closed for fd in seam.fds)


def test_clear_fd_posix_retry_and_readonly_helpers_contracts(tmp_path, monkeypatch):
    """F15/F32/F35: 直接调 _retry_after_readonly_at / _clear_readonly_at 的契约: 非 unlink/rmdir func 不调 fchmod;
    失败项 stat 失败直接返回(不 fchmod / chmod, 也不盲试 unlink); 链接条目返回且树外 mode 不变; open 失败时走
    _chmod_at 的 dir_fd chmod(优先 follow_symlinks=False, 不可同用则退回 dir_fd 相对 chmod), 链接不 chmod。
    本进程建不出符号链接时只跳过链接两段, 其余契约照跑(F35)。"""
    tree = tmp_path / "tree"
    tree.mkdir()
    f = tree / "f.txt"
    f.write_text("x", encoding="ascii")
    os.chmod(f, stat.S_IREAD)
    outside = tmp_path / "outside"
    outside.mkdir()
    target = outside / "ro.txt"
    target.write_text("keep", encoding="ascii")
    os.chmod(target, stat.S_IREAD)
    link = tree / "link-to-outside"
    has_link = _try_symlink(target, link)
    seam = _PosixFdSeam(monkeypatch, tmp_path)
    pfd = os.open(tree, os.O_RDONLY | lanes._POSIX_O_DIRECTORY)
    try:
        # 1) func 不是 unlink/rmdir: 直接返回, 不调 fchmod / chmod / unlink
        before = len(seam.calls)
        lanes._retry_after_readonly_at(len, pfd, "f.txt", PermissionError("denied"))
        assert [c for c in seam.calls[before:] if c[0] in ("fchmod", "chmod", "unlink")] == []

        # 2) F32: 失败项 stat 失败(EACCES) -> 直接返回: 只 stat 了这一次, 不 fchmod / chmod, 不盲试 unlink
        before = len(seam.calls)
        seam.fail("stat", "tree/f.txt", errno.EACCES, times=1)
        lanes._retry_after_readonly_at(os.unlink, pfd, "f.txt", PermissionError("denied"))
        assert [c for c in seam.calls[before:] if c[0] == "stat"] == [("stat", "tree/f.txt", False)]
        assert [c for c in seam.calls[before:] if c[0] in ("fchmod", "chmod", "chmod-nofollow-attempt", "unlink", "open")] == [], \
            "拿不到身份就不动它"
        assert f.exists(), "条目原样保留"

        # 3) 链接条目: 返回, 不清只读, 树外 mode 不变
        if has_link:
            before = len(seam.calls)
            lanes._retry_after_readonly_at(os.unlink, pfd, "link-to-outside", PermissionError("denied"))
            assert [c for c in seam.calls[before:] if c[0] in ("fchmod", "chmod")] == [], "链接不清只读"
            assert not (os.stat(target).st_mode & stat.S_IWRITE), "树外只读文件 mode 不变"
            assert os.path.islink(link)

        # 4) _clear_readonly_at: open 失败(注入 EACCES) -> 退回 _chmod_at(先试 follow_symlinks=False, 不可同用
        #    再 dir_fd 相对 chmod)
        before = len(seam.calls)
        seam.fail("open", "tree/f.txt", errno.EACCES, times=99)
        st = os.stat(f, dir_fd=pfd, follow_symlinks=False)
        lanes._clear_readonly_at(pfd, "f.txt", st)
        assert [c for c in seam.calls[before:] if c[0] == "chmod-nofollow-attempt"], \
            "F4: 平台能力表允许时先试 follow_symlinks=False"
        chmods = [c for c in seam.calls[before:] if c[0] == "chmod"]
        assert chmods and chmods[0][1] == "tree/f.txt", "open 打不开时走 _chmod_at 的 dir_fd chmod"
        assert os.stat(f).st_mode & stat.S_IWRITE, "清位生效"

        # 5) 链接条目直接给 _clear_readonly_at: 立即返回, 不 chmod 不 fchmod 不 open
        if has_link:
            before = len(seam.calls)
            st_link = os.stat(link, dir_fd=pfd, follow_symlinks=False)
            lanes._clear_readonly_at(pfd, "link-to-outside", st_link)
            assert [c for c in seam.calls[before:] if c[0] in ("fchmod", "chmod", "open")] == []
    finally:
        os.close(pfd)


def test_clear_fd_posix_chmod_at_fallback_branches(tmp_path, monkeypatch):
    """F34/F23: _chmod_at 的分支契约 —— 能力表允许且 nofollow chmod 成功: 早退不落退路; nofollow chmod 抛 OSError:
    直接返回不落退路; 能力表不含 chmod: 直走 stat + dir_fd chmod; 退路 stat 之前条目被换成指向树外的链接 / 换成别的
    文件(身份对不上调用方的 st): 不 chmod, 树外与换上来的文件 mode 都不变。建不出符号链接时只跳过换链接一段。"""
    tree = tmp_path / "tree"
    tree.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    target = outside / "ro.txt"
    target.write_text("keep", encoding="ascii")
    os.chmod(target, stat.S_IREAD)
    f = tree / "f.txt"
    f.write_text("x", encoding="ascii")
    os.chmod(f, stat.S_IREAD)
    has_link = _try_symlink(outside, tmp_path / "probe-link")
    if has_link:
        (tmp_path / "probe-link").unlink()
    seam = _PosixFdSeam(monkeypatch, tmp_path)
    pfd = os.open(tree, os.O_RDONLY | lanes._POSIX_O_DIRECTORY)
    mode = stat.S_IREAD | stat.S_IWRITE | stat.S_IRWXU

    def kinds(since: int) -> list[str]:
        return [
            c[0] for c in seam.calls[since:] if c[0] in ("chmod", "chmod-nofollow-attempt", "stat", "open", "fchmod")
        ]

    def readonly_again() -> None:
        os.chmod(f, stat.S_IREAD)

    def st_now():
        return os.stat(f, dir_fd=pfd, follow_symlinks=False)

    real_unlink = seam._real["unlink"]
    try:
        # 1) 能力表允许且 nofollow chmod 成功: 早退, 不再 stat、不落 dir_fd 相对 chmod
        seam.chmod_nofollow_ok = True
        before = len(seam.calls)
        lanes._chmod_at(pfd, "f.txt", mode)
        assert kinds(before) == ["chmod-nofollow-attempt"], f"nofollow chmod 成功即早退: {seam.calls[before:]}"
        assert os.stat(f).st_mode & stat.S_IWRITE, "清位生效"
        readonly_again()

        # 2) nofollow chmod 抛 OSError: 直接返回, 不落退路(stat / chmod 都不许有), 条目 mode 不变
        seam.fail("chmod-nofollow", "tree/f.txt", errno.EACCES)
        before = len(seam.calls)
        lanes._chmod_at(pfd, "f.txt", mode)
        assert kinds(before) == ["chmod-nofollow-attempt"], f"nofollow chmod 失败不落退路: {seam.calls[before:]}"
        assert not (os.stat(f).st_mode & stat.S_IWRITE), "mode 没被改"
        seam.chmod_nofollow_ok = False  # 回到仿 Linux 的形态: nofollow chmod 抛 ValueError, 落到退路

        # 3) 能力表不含 chmod(真 Linux 的形态): 直走 stat + dir_fd 相对 chmod, 没有 nofollow 尝试
        monkeypatch.setattr(os, "supports_follow_symlinks", set())
        st = st_now()
        before = len(seam.calls)
        lanes._chmod_at(pfd, "f.txt", mode, st)
        assert kinds(before) == ["stat", "chmod"], f"能力表不含 chmod: stat 后直接 dir_fd chmod: {seam.calls[before:]}"
        assert os.stat(f).st_mode & stat.S_IWRITE, "清位生效"
        readonly_again()
        monkeypatch.setattr(os, "supports_follow_symlinks", {os.chmod})  # 恢复假 chmod 的能力表

        # 4) 退路 stat 之前条目被换成指向树外只读文件的链接: 退路 stat 认出链接, 不 chmod, 树外 mode 不变
        if has_link:

            def swap_to_link(op: str, rel: str) -> None:
                if op == "chmod-nofollow-attempt" and rel == "tree/f.txt":
                    os.chmod(f, stat.S_IWRITE)
                    real_unlink(str(f))
                    assert _try_symlink(target, f), "本机建不出符号链接, 无法模拟换链接"

            st = st_now()
            seam.on_call = swap_to_link
            before = len(seam.calls)
            lanes._chmod_at(pfd, "f.txt", mode, st)
            seam.on_call = None
            assert kinds(before) == ["chmod-nofollow-attempt", "stat"], f"退路认出链接就不 chmod: {seam.calls[before:]}"
            assert os.path.islink(f) and not (os.stat(target).st_mode & stat.S_IWRITE), "树外只读文件 mode 不变"
            real_unlink(str(f))

        # 5) F23: 退路 stat 之前条目被换成别的文件(ino 对不上调用方判定时的 st): 放弃 chmod, 换上来的只读文件 mode 不变
        if not f.exists():
            f.write_text("old", encoding="ascii")
            os.chmod(f, stat.S_IREAD)
        fresh = tree / "f.txt.replacement"  # 新文件先建在旁边(此时旧的还在, inode 必然不同), 再顶到原名上
        fresh.write_text("new", encoding="ascii")
        os.chmod(fresh, stat.S_IREAD)

        def swap_to_other_file(op: str, rel: str) -> None:
            if op == "chmod-nofollow-attempt" and rel == "tree/f.txt":
                os.chmod(f, stat.S_IWRITE)
                real_unlink(str(f))
                os.rename(fresh, f)

        st = st_now()
        seam.on_call = swap_to_other_file
        before = len(seam.calls)
        lanes._chmod_at(pfd, "f.txt", mode, st)
        seam.on_call = None
        assert kinds(before) == ["chmod-nofollow-attempt", "stat"], \
            f"F23: 眼前的条目不是判定时的那一个, 不 chmod: {seam.calls[before:]}"
        assert f.read_text(encoding="ascii") == "new" and not (os.stat(f).st_mode & stat.S_IWRITE), "换上来的文件原样不动"
    finally:
        os.close(pfd)


def test_clear_fd_posix_identity_inode_reuse_ctime_mismatch_skips(tmp_path, monkeypatch):
    """F27: stat 与 open 之间目录被删后原地重建、inode 号被复用(ino / dev / 类型位全对得上, 只有 ctime 不同)-> 仍判
    身份变化: 不列目录、不删子项、不 rmdir; 打开失败清只读位后重试打开的那条路(自己刚改过它的权限位, ctime 必变)不比
    ctime, 照常删净。"""
    tree = tmp_path / "tree"
    (tree / "victim" / "inner.txt").parent.mkdir(parents=True)
    (tree / "victim" / "inner.txt").write_text("inside", encoding="ascii")
    (tree / "locked" / "deep").mkdir(parents=True)
    (tree / "locked" / "deep" / "a.txt").write_text("a", encoding="ascii")
    seam = _PosixFdSeam(monkeypatch, tmp_path)
    seam.ctime_shift_on_open["tree/victim"] = 10**9
    seam.ctime_shift_on_open["tree/locked"] = 10**9
    seam.fail("open", "tree/locked", errno.EACCES, times=1)  # 第一次打不开 -> 清只读位 -> 重试打开成功
    monkeypatch.setattr(lanes, "_use_fd_relative", lambda: True)

    assert lanes._clear_tree(tree, lanes._now() + lanes.CLEAR_TIME_LIMIT) is False

    assert (tree / "victim" / "inner.txt").exists(), "inode 号复用的重建目录: 不进不删"
    assert not any(c[0] == "scandir" and c[1] == "tree/victim" for c in seam.calls), "身份对不上不列目录"
    assert not any(c[0] in ("unlink", "rmdir") and c[1] == "tree/victim" for c in seam.calls)
    assert not (tree / "locked").exists(), "重试打开的路径自己改过权限位, ctime 必变: 这条路不比 ctime, 照常删净"
    assert any(c[0] == "fchmod" and c[1] == "tree" for c in seam.calls), "重试前清过父目录只读位"
    assert all(fd.closed for fd in seam.fds)


def test_clear_fd_posix_entry_fd_empty_and_unopenable_parent_are_noop(tmp_path, monkeypatch):
    """F21 nit: _clear_entry_fd 对空名 / 父目录打不开静默返回; _clear_name_at 对不存在名字返回不抛。"""
    lanes._clear_entry_fd("", lanes._now() + lanes.CLEAR_TIME_LIMIT)
    lanes._clear_entry_fd(str(tmp_path / "missing-parent" / "x"), lanes._now() + lanes.CLEAR_TIME_LIMIT)
    tree = tmp_path / "tree"
    tree.mkdir()
    seam = _PosixFdSeam(monkeypatch, tmp_path)
    pfd = os.open(tree, os.O_RDONLY | lanes._POSIX_O_DIRECTORY)
    try:
        lanes._clear_name_at(pfd, "no-such-name", lanes._now() + lanes.CLEAR_TIME_LIMIT)
    finally:
        os.close(pfd)
    assert seam.calls and all(c[0] in ("open-root", "stat", "close") for c in seam.calls), "只 stat 了一次就返回"
    assert [c for c in seam.calls if c[0] == "stat"] == [("stat", "tree/no-such-name", False)]


def test_clear_fd_posix_valve_stops_at_deadline(tmp_path, monkeypatch):
    """POSIX 分支安全阀: 到点立即停手(_ValveTripped 解开递归), 恰删一个文件, 残留留下, fd 全部关闭。"""
    tree = tmp_path / "tree"
    tree.mkdir()
    for i in range(4):
        (tree / f"f{i}.txt").write_text("x", encoding="ascii")
    seam = _PosixFdSeam(monkeypatch, tmp_path)
    clock = {"t": 0.0}
    monkeypatch.setattr(lanes, "_now", lambda: clock["t"])
    monkeypatch.setattr(lanes, "_use_fd_relative", lambda: True)

    def tick(op, rel):
        if op == "unlink":
            clock["t"] = lanes.CLEAR_TIME_LIMIT + 1.0

    seam.on_call = tick
    deadline = lanes._now() + lanes.CLEAR_TIME_LIMIT

    assert lanes._clear_tree(tree, deadline) is False

    deleted = [f"f{i}.txt" for i in range(4) if not (tree / f"f{i}.txt").exists()]
    assert len(deleted) == 1, f"到点即停: 恰好删一个文件, 实删 {deleted}"
    assert tree.is_dir(), "残留留在树上"
    assert all(fd.closed for fd in seam.fds), "安全阀解开递归时 fd 也必须关闭"


def test_validate_containers_rejects_link_and_foreign_owner(tmp_path, monkeypatch):
    """S2: root/clone_root/locks_dir 预置 junction/符号链接时 fail-closed, 不把锁与整删落到树外。"""
    base = tmp_path / lanes.BOOTSTRAP_MARK
    base.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "keep.txt").write_text("keep", encoding="ascii")
    repo = tmp_path / "fake-clone"
    monkeypatch.setattr(lanes, "_repo_root", lambda: repo)
    clone = base / lanes.clone_dir_name(repo)
    if os.name == "nt":
        made = subprocess.run(["cmd", "/c", "mklink", "/J", str(clone), str(outside)], capture_output=True)
        assert made.returncode == 0, made.stderr
    else:
        clone.symlink_to(outside, target_is_directory=True)

    with pytest.raises(SystemExit) as caught:
        lanes.acquire("pytest.main", base=base)
    assert "[FATAL] lane 容器clone 目录是链接/重解析点" in str(caught.value)
    assert (outside / "keep.txt").read_text(encoding="ascii") == "keep"
    assert not (outside / lanes.STARTED_FILE).exists(), "整删/写入未越界到链接目标"
    assert not (clone / lanes.LOCKS_DIR).exists(), "锁目录未落到树外"

    if hasattr(os, "getuid"):
        owned = base / "owned"
        owned.mkdir()
        monkeypatch.setattr(os, "getuid", lambda: -1)
        with pytest.raises(SystemExit) as foreign:
            lanes._reject_unsafe_container(owned, "测试目录")
        assert "属主不是当前用户" in str(foreign.value)


def test_inherited_lane_dir_ok_strict_shape(tmp_path, monkeypatch):
    """S3: 幂等复用只认 `<base>/<MARK>/<本 clone 容器>/<生效 lane>` 真实目录, 拒绝任意带标记路径。"""
    repo = tmp_path / "auto-qb-wbai-c1"
    monkeypatch.setattr(lanes, "_repo_root", lambda: repo)
    clone = tmp_path / lanes.BOOTSTRAP_MARK / lanes.clone_dir_name(repo)
    lane = clone / "pytest.main"
    lane.mkdir(parents=True)
    assert lanes.inherited_lane_dir_ok(str(lane), "pytest.main")
    assert not lanes.inherited_lane_dir_ok(str(lane), "pytest.gate.1-0"), "lane 不一致禁止静默复用"
    assert not lanes.inherited_lane_dir_ok(
        str(tmp_path / "auto-qb-tests-shared" / "pytest.main"), "pytest.main"
    ), "仅含标记子串不许复用"
    assert not lanes.inherited_lane_dir_ok(str(lane) + "/../pytest.main", "pytest.main"), "含 '..' 拒绝"
    assert not lanes.inherited_lane_dir_ok(
        str(clone.parent / "wrong-clone" / "pytest.main"), "pytest.main"
    ), "clone 容器不符拒绝"
    plain = clone / "pytest.file"
    plain.write_text("x", encoding="ascii")
    assert not lanes.inherited_lane_dir_ok(str(plain), "pytest.file"), "非目录拒绝"


def test_open_lock_file_rejects_post_open_identity_swap(tmp_path, monkeypatch):
    """S4: os.open 后 lstat 与 fstat 身份不一致即关 fd 拒绝(拦 open 途中把锁文件调包成链接)。"""
    path = tmp_path / "pytest.main.lock"
    path.write_bytes(b"")
    real = os.lstat(path)
    calls = {"n": 0}

    def swapped_once(_p):
        calls["n"] += 1
        if calls["n"] == 1:
            return real
        return type(
            "FakeStat",
            (),
            {
                "st_ino": real.st_ino + 1,
                "st_dev": real.st_dev,
                "st_reparse_tag": 0,
                "st_mode": real.st_mode,
                "st_ctime_ns": real.st_ctime_ns,
            },
        )()

    monkeypatch.setattr(lanes, "_lstat_or_none", swapped_once)
    fd, err = lanes._open_lock_file(path)
    assert fd is None and err is not None and err.errno == errno.ELOOP
    assert calls["n"] == 2, "打开前与打开后各 lstat 一次"


def test_acquire_non_busy_lock_oserror_rejects_rc3(tmp_path, monkeypatch, capsys):
    """T2: flock/msvcrt 非 busy OSError 归类为「锁文件打不开」rc=3, 不误判成被占或继续无锁推进。"""
    locks_dir = tmp_path / lanes.LOCKS_DIR
    locks_dir.mkdir()
    real = tmp_path / "real.lock"
    fd = os.open(real, os.O_RDWR | os.O_CREAT, 0o644)
    monkeypatch.setattr(lanes, "_open_lock_file", lambda _path: (fd, None))

    def deny(_fd, _backend):
        raise OSError(errno.EACCES, "permission denied")

    monkeypatch.setattr(lanes, "_try_lock_fd", deny)
    with pytest.raises(SystemExit) as caught:
        lanes._acquire_lock(locks_dir, "pytest.main")
    assert caught.value.code == lanes.RC_LANE_BUSY
    assert "permission denied" in capsys.readouterr().err


def test_cmd_for_subprocess_fail_closed_and_usage_errors(monkeypatch, capsys):
    """T3/S1: .cmd/.bat 垫片第二层 cmd 解析 fail-closed 拒绝元字符; main/_cli_exec 用法错误 rc=2。"""
    from types import SimpleNamespace

    monkeypatch.setattr(lanes, "os", SimpleNamespace(name="nt"))
    monkeypatch.setattr(lanes.shutil, "which", lambda _cmd: "C:\\Tools\\npx.cmd")
    assert lanes._cmd_for_subprocess(["npx", "playwright", "test"]) == ["cmd", "/c", "npx", "playwright", "test"]
    for bad in ("foo&calc", "foo%TEMP%", 'a"b', "a|b", "a<b", "a>b", "a(calc)", "a\r\nb", "a^b"):
        with pytest.raises(ValueError, match="无法安全二次解析"):
            lanes._cmd_for_subprocess(["npx", "playwright", "test", bad])
    monkeypatch.setattr(lanes.shutil, "which", lambda _cmd: "C:\\Tools\\node.exe")
    assert lanes._cmd_for_subprocess(["node", "a&b"]) == ["node", "a&b"]
    monkeypatch.setattr(lanes, "os", SimpleNamespace(name="posix"))
    assert lanes._cmd_for_subprocess(["npx", "a&b"]) == ["npx", "a&b"]

    assert lanes.main([]) == 2
    assert lanes.main(["unknown-subcmd"]) == 2
    assert "[FATAL] 用法" in capsys.readouterr().err
    with pytest.raises(SystemExit) as caught:
        lanes._cli_exec(["--lane", "pytest.main", "--"])
    assert caught.value.code == 2
    assert "`--` 之后必须给出要执行的命令" in capsys.readouterr().err


def test_inherited_lane_dir_ok_accepts_ci_workdir_scoped_shape(tmp_path, monkeypatch):
    """评审 r2 F16: Linux CI 预置 `<workdir>/auto-qb-tests/<lane>`(workdir 已按 job 隔离)也必须幂等复用,
    不回落到容器系统 temp /tmp/auto-qb-tests 导致临时文件逃出 workdir sweep。"""
    work = tmp_path / "aqb-work"
    ci_lane = work / lanes.BOOTSTRAP_MARK / "pytest.main"
    ci_lane.mkdir(parents=True)
    assert lanes.inherited_lane_dir_ok(str(ci_lane), "pytest.main")
    assert lanes.inherited_lane_dir_ok(str(ci_lane), None)
    assert not lanes.inherited_lane_dir_ok(str(ci_lane), "pytest.gate.1-0")
    assert not lanes.inherited_lane_dir_ok(str(work / "auto-qb-tests"), "pytest.main")
    assert not lanes.inherited_lane_dir_ok(str(work / "auto-qb-tests" / "pytest.main" / "extra"), "pytest.main")


def test_lock_file_and_container_dirs_are_owner_only(tmp_path, monkeypatch):
    """评审 r2 F14: 锁文件 0600、容器目录新建 0700, 与 _validate_containers 的属主隔离一致。"""
    base = tmp_path / lanes.BOOTSTRAP_MARK
    monkeypatch.setattr(lanes, "_repo_root", lambda: tmp_path / "fake-clone")
    root = lanes.acquire("pytest.main", base=base)
    lock = root.parent / lanes.LOCKS_DIR / "pytest.main.lock"
    assert lock.is_file()
    if os.name != "nt":
        assert stat.S_IMODE(lock.stat().st_mode) == 0o600, "锁文件须仅属主可读写(防他户 flock 占位)"
        for d in (base, root.parent, root.parent / lanes.LOCKS_DIR, root):
            assert stat.S_IMODE(d.stat().st_mode) == 0o700, f"容器目录 {d} 须仅属主可进出"
    lanes.release()
