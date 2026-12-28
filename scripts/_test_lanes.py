r"""测试临时根按 clone 目录 + lane 分流的共享实现(计划 26-12-29-0020 D1/D2/D4/D9/D12)。

stdlib-only, 供 `tests/unit/_tmp_bootstrap.py`、后续 Python 包装器与 Node CLI 共用, 锁逻辑只有一份:

    <base>/<slug>-<hash8>/               # clone 容器, 一眼看出属于哪个 clone
      .locks/<lane>.lock                 # 内核文件锁, 永不删, 不在 lane 目录内
      pytest.main/                       # 默认 pytest / test.one / test.fix ...
      pytest.full/                       # full 运行(含闸门 test.full)
      pytest.gate.<g>-<c>/
      pytest.dbg.<后缀>/
      <父 lane>.nested.<tag>/            # 嵌套 pytest
      cpp.unit/  gtm.unit/  e2e.main/

一 run 一 lane 一把锁: 先非阻塞抢内核锁(拿不到 rc=3) → 整删本 lane 目录 → 重建 → 写
`started.txt` → 设 TMPDIR/TEMP/TMP/COVERAGE_FILE。兄弟死 lane 顺手清: 逐个 try-lock 成功且
`started.txt` 龄(缺失回退目录 mtime, 读不到不删) ≥ STALE_LANE_AGE_SECONDS 才整删, 失败跳过,
不参与本轮成败。锁靠持有进程打开的 fd 维持, 进程崩溃由内核自动释放, 不留属主标记/pid 判活/
改名暂存/残骸清扫。
"""
from __future__ import annotations

import argparse
import atexit
import datetime
import errno
import hashlib
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import time
from pathlib import Path

# ===== 单一配置点: 候选根(全局唯一, 引用者 import 不得复制字面量) =====
# (盘符根, 子路径); 系统 temp 用 None 表示 —— 探测时取 tempfile 默认(tempfile.tempdir
# 已清缓存重算前不可信, 故这里直接读环境变量, 与 gettempdir 同序但只取 TEMP/TMP/默认)。
TMP_ROOT_CANDIDATES = (
    ("R:\\", "Temp"),
    ("H:\\", "Temp"),
    (None, ""),  # 系统 temp 回落
    # ! 别把映射盘共享(Z:\R=宿主机内存盘, VMware HGFS)加进候选 —— 26-11-28 实测撤回: 映射盘被
    #   realpath 解析成 \\vmware-host\... UNC ⇒ 卷语义/搬迁闸门类用例成片假红(全量 187 failed),
    #   且 junction 在共享挂载上不可建(需本地 NTFS 卷)。内存盘共享只喂纯写面(见
    #   tests/real/seed.py::RAM_ROOT_CANDIDATES 与 rm04 的 _ram_root 探针), 实例根必须本地卷。
)
BOOTSTRAP_MARK = "auto-qb-tests"  # 自举值可识别标记(路径段)

STALE_LANE_AGE_SECONDS = 12 * 3600  # 兄弟死 lane 清扫龄闸(D12: 12 小时)
CLEAR_TIME_LIMIT = 60.0  # 整删的安全阀(秒): 超了带着残留继续, 下一轮再清
DEFAULT_LANE = "pytest.main"
AQ_LANE_OPTION = "--aq-lane"
AQ_TEST_LANE_ENV = "AQ_TEST_LANE"
RC_LANE_BUSY = 3  # lane 内核锁被占 / 锁文件打不开
RC_BAD_LANE = 4  # lane 名不合法(与 pytest 命令行用法错误同码)
LANE_PREFIXES = ("pytest", "cpp", "gtm", "e2e")
LOCKS_DIR = ".locks"
STARTED_FILE = "started.txt"

_LANE_RE = re.compile(r"^(pytest|cpp|gtm|e2e)\.[A-Za-z0-9_-]+(?:\.[A-Za-z0-9_-]+)*$")
_LANE_QUIET_RE = re.compile(r"^(?:pytest|cpp|gtm|e2e)\.[A-Za-z0-9_-]+(?:\.[A-Za-z0-9_-]+)*$")
_RESERVED_SEGMENTS = ("old-", "new-")
_SLUG_RE = re.compile(r"[^A-Za-z0-9_-]+")
_STARTED_RE = re.compile(r"^started=(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2})$", re.M)

# 当前进程持有的唯一一把锁(一 run 一 lane 一锁); 进程崩溃时内核自动释放, 正常退出由 atexit 兜底。
_ACTIVE_LOCK: tuple[int, str, str, Path] | None = None
_ACTIVE_LANE: str | None = None

_now = time.monotonic  # 安全阀用的单调钟(测试可替换)
_wall_now = time.time  # 龄闸用的挂钟(与 started.txt / mtime 同基准, 测试可替换)
_sleep = time.sleep  # 退避等待(测试可替换)


# ===================== 路径与命名 =====================


def _norm(p: str | os.PathLike) -> str:
    """路径归一化(大小写/8.3 短名/\\?\\ 前缀), 与 sidefx._norm_path 同思路。"""
    s = os.path.realpath(os.path.abspath(str(p)))
    if s.startswith("\\\\?\\"):
        s = s[4:]
    return os.path.normcase(s)


def _repo_root() -> Path:
    return Path(__file__).resolve().parent.parent


def _repo_hash(path: str | os.PathLike | None = None) -> str:
    """沿用 _tmp_bootstrap._repo_hash(): sha1(norm(path))[:8]。"""
    return hashlib.sha1(_norm(path if path is not None else _repo_root()).encode()).hexdigest()[:8]


def clone_dir_name(repo_root: str | os.PathLike) -> str:
    """clone 容器目录名 `<slug>-<hash8>`: basename 清洗非 [A-Za-z0-9_-] 为 '-'、截 32; hash8 保唯一。"""
    slug = _SLUG_RE.sub("-", Path(repo_root).name)[:32] or "repo"
    return f"{slug}-{_repo_hash(repo_root)}"


def _is_bootstrap_path(value: str) -> bool:
    """路径**段**等于 BOOTSTRAP_MARK 才算自举值(不做任意子串匹配, 防绕过锁隔离)。"""
    parts = [p for p in _norm(value).replace("\\", "/").split("/") if p]
    return BOOTSTRAP_MARK in parts


def inherited_lane_dir_ok(
    value: str | None, lane: str | None, *, repo_root: str | os.PathLike | None = None
) -> bool:
    """幂等复用前的严格形态闸: 必须是 `<允许 base>/<MARK>/[<本 clone 容器>/]<合法 lane>` 真实目录。

    `lane` 非空时还要求末段恰等于本次显式请求的 lane(防 gate 注入被外层 lane 吞掉);
    `lane` 为 None 表示未显式请求 lane(xdist worker 只继承 TMPDIR), 允许任意合法 lane 名。
    防两类绕过: 任意含标记子串的共享目录(含 `..` 拼接)、以及 lane 名与显式生效值不一致时静默复用。
    """
    if not value or ".." in Path(value).parts:
        return False
    try:
        # realpath 只消解链接与 '..', 不做 normcase(Windows 会小写化, 破坏大小写敏感的 lane 名)
        resolved = os.path.realpath(os.path.abspath(str(value)))
        if resolved.startswith("\\\\?\\"):
            resolved = resolved[4:]
        norm_parts = [p for p in resolved.replace("\\", "/").split("/") if p]
    except OSError:
        return False
    try:
        # 取最末一段标记: 嵌套 pytest 的假 base 可能本身就落在某层 lane 内(路径含两个 auto-qb-tests),
        # 只认最内层 `<MARK>/<clone>/<lane>` 三段形态; 最末标记之后多一段即拒绝。
        mark_i = len(norm_parts) - 1 - norm_parts[::-1].index(BOOTSTRAP_MARK)
    except ValueError:
        return False
    tail = norm_parts[mark_i + 1:]
    if len(tail) == 2:
        clone_name, dir_lane = tail
        if clone_name != clone_dir_name(repo_root if repo_root is not None else _repo_root()):
            return False
    elif len(tail) == 1:
        # Linux CI 预置形态: <workdir>/auto-qb-tests/<lane>(workdir 本身已按 job/clone 隔离)
        dir_lane = tail[0]
    else:
        return False
    if _lane_problem(dir_lane) is not None:
        return False
    if lane is not None and dir_lane != lane:
        return False
    st = _lstat_or_none(value)
    return st is not None and not _is_link_like(st) and stat.S_ISDIR(st.st_mode)


def _reject_unsafe_container(path: Path, label: str) -> None:
    """fail-closed: 容器目录必须是当前用户拥有的真实目录, 拒绝符号链接 / junction / 他属目录。"""
    try:
        st = os.lstat(path)
    except FileNotFoundError:
        return  # 尚不存在, mkdir 之后再核一次
    except OSError as exc:
        raise SystemExit(f"[FATAL] lane 容器{label}无法核验: {path} ({exc})") from None
    if _is_link_like(st) or not stat.S_ISDIR(st.st_mode):
        raise SystemExit(
            f"[FATAL] lane 容器{label}是链接/重解析点或非目录, 拒绝落入: {path}\n"
            f"NEXT: 删除该链接或换干净临时根, 防锁与整删越过 clone 边界。"
        )
    if hasattr(os, "getuid") and st.st_uid != os.getuid():
        raise SystemExit(
            f"[FATAL] lane 容器{label}属主不是当前用户(uid {st.st_uid}): {path}\n"
            f"NEXT: 改用当前用户拥有的临时根, 防跨用户覆盖。"
        )


def _validate_containers(root: Path, clone_root: Path, locks_dir: Path) -> None:
    """从 base 起逐段核验 root / clone_root / locks_dir 均为真实且属主正确的目录。"""
    for path, label in ((root, "根"), (clone_root, "clone 目录"), (locks_dir, "锁目录")):
        _reject_unsafe_container(path, label)


def _mkdir_owner_only(path: Path) -> None:
    """逐层建目录, 每层 POSIX 0700(Path.mkdir(parents=True) 的中间层会退回 umask 0755), 并防链接竞态。"""
    try:
        os.mkdir(path, 0o700 if os.name != "nt" else 0o777)
    except FileExistsError:
        pass
    except OSError as exc:
        raise SystemExit(f"[FATAL] lane 容器目录无法创建: {path} ({exc})") from None
    _reject_unsafe_container(path, "目录")


def _system_temp() -> str:
    """系统 temp 根(不依赖 tempfile.tempdir 缓存): 跳过带自举标记的 TMP/TEMP/TMPDIR。"""
    for var in ("TMP", "TEMP"):
        v = os.environ.get(var)
        if v and not _is_bootstrap_path(v):
            return v
    cand = tempfile.gettempdir()
    if cand and not _is_bootstrap_path(cand):
        return cand
    v = os.environ.get("TMPDIR")
    if v and not _is_bootstrap_path(v):
        return v
    if os.name == "nt":
        local = os.environ.get("LOCALAPPDATA") or (
            os.path.join(os.environ["USERPROFILE"], "AppData", "Local") if os.environ.get("USERPROFILE") else ""
        )
        if local and not _is_bootstrap_path(local):
            return os.path.join(local, "Temp")
        sys_temp = os.path.join(os.environ.get("SystemRoot", "C:\\"), "Temp")
        if not _is_bootstrap_path(sys_temp):
            return sys_temp
    else:
        for cand in ("/tmp", "/var/tmp"):
            if not _is_bootstrap_path(cand):
                return cand
    for var in ("USERPROFILE", "HOME"):
        v = os.environ.get(var)
        if v and not _is_bootstrap_path(v):
            return v
    return os.path.join(os.environ.get("SystemRoot", "C:\\"), "Temp") if os.name == "nt" else "/tmp"


def _writable(root: Path) -> bool:
    try:
        root.mkdir(parents=True, exist_ok=True)
        probe = root / f".probe-{os.getpid()}-{os.urandom(4).hex()}"
        if os.path.lexists(probe):
            return False  # Windows 没有 O_NOFOLLOW: 名字已被预置(含链接)就不开, 按不可写
        fd = os.open(probe, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0), 0o600)
        try:
            os.write(fd, b"x")
        finally:
            os.close(fd)
        os.unlink(probe)
        return True
    except OSError:
        return False


def _pick_root() -> Path:
    """按 TMP_ROOT_CANDIDATES 顺序探测, 首个可写者胜; 系统 temp 保底必可达。"""
    errors: list[str] = []
    for drive, sub in TMP_ROOT_CANDIDATES:
        if drive is None:
            base = Path(_system_temp()) / BOOTSTRAP_MARK
        else:
            base = Path(drive) / sub / BOOTSTRAP_MARK
        if drive is not None and not Path(drive).exists():
            continue
        if _writable(base):
            return base
        errors.append(f"{base} 不可写")
    raise SystemExit(
        f"[FATAL] 临时根探测失败: 所有候选不可写 ({'; '.join(errors)})\n"
        f"候选顺序见 scripts/_test_lanes.py::TMP_ROOT_CANDIDATES(R→H→系统temp, 单一配置点)。"
    )


# ===================== lane 名校验 =====================


def _lane_problem(name: str) -> str | None:
    """不合法的 lane 名返回原因, 合法返回 None(无副作用, 供清扫等静默判定复用)。"""
    if not isinstance(name, str) or not name:
        return "空值"
    if "/" in name or "\\" in name or ":" in name or ".." in name:
        return "含路径分隔符、盘符或 '..'"
    if name.startswith(".") or name.endswith("."):
        return "不得以 '.' 开头或结尾"
    if _LANE_QUIET_RE.fullmatch(name) is None:
        return "只认 <pytest|cpp|gtm|e2e>.<段>[.<段>...], 段仅含 [A-Za-z0-9_-]"
    reserved = [seg for seg in name.split(".") if seg.lower().startswith(_RESERVED_SEGMENTS)]
    if reserved:
        return f"段不得以 old- / new- 开头(大小写都算): {reserved}"
    return None


def _is_lane_dir_name(name: str) -> bool:
    return _lane_problem(name) is None


def validate_lane(name: str) -> str:
    """校验 lane 名: 合法返回原值; 非法打印明确原因并拒绝启动(rc=4, 与 pytest 用法错误同码)。"""
    problem = _lane_problem(name)
    if problem is not None:
        print(
            f"[FATAL] lane 名不合法, 拒绝启动: {name!r}\n原因: {problem}\n"
            f"NEXT: 用 --aq-lane=<pytest|cpp|gtm|e2e>.<段>[.<段>...](如 {DEFAULT_LANE} / "
            f"pytest.dbg.one / pytest.main.nested.single), 或设 {AQ_TEST_LANE_ENV}。",
            file=sys.stderr,
        )
        raise SystemExit(RC_BAD_LANE) from None
    return name


# ===================== 删除遍历(只读健壮性 + 防链接调包) =====================


class _ValveTripped(Exception):
    """安全阀到点: 解开清空递归, 带着残留继续(只在 _clear_tree 内部收口, 不外抛)。"""


def _clear_readonly(path: str | os.PathLike) -> None:
    """清只读属性(stat.S_IWRITE) + 属主 rwx(S_IRWXU): Windows 只读位与 POSIX 目录 w+x 都要补。"""
    try:
        os.chmod(path, os.stat(path).st_mode | stat.S_IWRITE | stat.S_IRWXU)
    except OSError:
        pass


def _lstat_or_none(path: str) -> os.stat_result | None:
    try:
        return os.lstat(path)
    except OSError:
        return None


def _lstat_result(path: str) -> tuple[os.stat_result | None, OSError | None]:
    """lstat 并把「不存在 / 不是目录」与「读不动」分开: 返回 (st, None) 或 (None, 原始 OSError)。"""
    try:
        return os.lstat(path), None
    except OSError as exc:
        return None, exc


def _is_link_like(st: os.stat_result) -> bool:
    """符号链接 / junction / 其它重解析点: 只摘链接本身, 不下钻(chmod 也不许顺着链接改到树外)。"""
    return stat.S_ISLNK(st.st_mode) or bool(getattr(st, "st_reparse_tag", 0))


def _entry_identity(st: os.stat_result) -> tuple:
    return (st.st_ino, st.st_dev, getattr(st, "st_reparse_tag", 0), stat.S_IFMT(st.st_mode))


def _ctime_trusted_across_open() -> bool:
    """lstat 与 fstat 的 ctime 能不能跨一次 open 比对: 只有 POSIX 能(issue 26-12-22-2100)。"""
    return os.name != "nt"


def _same_entry(a: os.stat_result, b: os.stat_result, *, with_ctime: bool) -> bool:
    if _entry_identity(a) != _entry_identity(b):
        return False
    return not with_ctime or a.st_ctime_ns == b.st_ctime_ns


def _swapped_or_gone(path: str, before: os.stat_result) -> bool:
    now = _lstat_or_none(path)
    return now is None or _entry_identity(now) != _entry_identity(before)


def _retry_after_readonly(func, path, _exc) -> None:
    """删除失败回调(onexc): 先清失败项与其父目录的只读位, 再用原调用重试一次; 链接不碰。"""
    if func not in (os.unlink, os.rmdir):
        return
    parent = os.path.dirname(os.fspath(path))
    st = _lstat_or_none(path)
    if st is None and parent:
        _clear_readonly(parent)
        st = _lstat_or_none(path)
    if st is not None and _is_link_like(st):
        return
    _clear_readonly(path)
    if parent:
        _clear_readonly(parent)
    try:
        func(path)
    except OSError:
        pass


def _remove_entry(path: str) -> None:
    """删一个非目录项或链接本身: 链接只删链接; 普通文件只读的清位重试。"""
    st = _lstat_or_none(path)
    if st is not None and _is_link_like(st):
        for op in (os.unlink, os.rmdir):  # Windows 目录型链接个别形态要 rmdir 才删得掉
            try:
                op(path)
                return
            except OSError:
                continue
        return
    try:
        os.unlink(path)
    except OSError as exc:
        _retry_after_readonly(os.unlink, path, exc)


def _list_children(path: str, before: os.stat_result) -> tuple[list[str] | None, bool]:
    """列出一个真目录的子项, 返回 (子项清单, 进门后是否被调包或挪走)。"""
    try:
        with os.scandir(path) as it:
            children = [entry.path for entry in it]
    except OSError:
        if _swapped_or_gone(path, before):
            return None, True
        _clear_readonly(path)
        try:
            with os.scandir(path) as it:
                children = [entry.path for entry in it]
        except OSError:
            return None, False
    if _swapped_or_gone(path, before):
        return None, True
    if not (before.st_mode & stat.S_IXUSR):
        _clear_readonly(path)
    return children, False


def _use_fd_relative() -> bool:
    """清空遍历分支选择(单一接缝, 测试可强制): POSIX 走 fd 相对, Windows 走路径 + lstat 身份核对。"""
    return os.name != "nt"


_POSIX_O_DIRECTORY = getattr(os, "O_DIRECTORY", 0o200000)
_POSIX_O_NOFOLLOW = getattr(os, "O_NOFOLLOW", 0o400000)
_POSIX_O_NONBLOCK = getattr(os, "O_NONBLOCK", 0o4000)


def _close_fd(fd: int) -> None:
    try:
        os.close(fd)
    except OSError:
        pass


def _clear_readonly_fd(fd: int) -> None:
    try:
        os.fchmod(fd, os.fstat(fd).st_mode | stat.S_IWRITE | stat.S_IRWXU)
    except OSError:
        pass


def _chmod_at(pfd: int, name: str, mode: int, st: os.stat_result | None = None) -> None:
    """dir_fd 相对清只读位: 平台支持 follow_symlinks=False 时带它, 不支持时 stat 核身份后回退。"""
    if os.chmod in os.supports_follow_symlinks:
        try:
            os.chmod(name, mode, dir_fd=pfd, follow_symlinks=False)
            return
        except ValueError:
            pass
        except OSError:
            return
    try:
        now_st = os.stat(name, dir_fd=pfd, follow_symlinks=False)
    except OSError:
        return
    if _is_link_like(now_st):
        return
    if st is not None and _entry_identity(now_st) != _entry_identity(st):
        return
    try:
        os.chmod(name, mode, dir_fd=pfd)
    except OSError:
        pass


def _clear_readonly_at(pfd: int, name: str, st: os.stat_result, *, try_open: bool = True) -> None:
    """按 dir_fd 相对清一个条目的只读位: O_NOFOLLOW 打开后 fchmod, 打不开退回 _chmod_at。"""
    if _is_link_like(st):
        return
    if try_open:
        flags = os.O_RDONLY | _POSIX_O_NOFOLLOW
        flags |= _POSIX_O_DIRECTORY if stat.S_ISDIR(st.st_mode) else _POSIX_O_NONBLOCK
        try:
            fd = os.open(name, flags, dir_fd=pfd)
        except OSError:
            pass
        else:
            try:
                _clear_readonly_fd(fd)
            finally:
                _close_fd(fd)
            return
    _chmod_at(pfd, name, st.st_mode | stat.S_IWRITE | stat.S_IRWXU, st)


def _retry_after_readonly_at(func, pfd: int, name: str, _exc) -> None:
    """fd 相对版删除失败重试: 先清失败项与父目录只读位, 再按 dir_fd 重试一次。"""
    if func not in (os.unlink, os.rmdir):
        return
    try:
        st = os.stat(name, dir_fd=pfd, follow_symlinks=False)
    except OSError:
        return
    if _is_link_like(st):
        return
    _clear_readonly_at(pfd, name, st)
    _clear_readonly_fd(pfd)
    try:
        func(name, dir_fd=pfd)
    except OSError:
        pass


def _remove_entry_at(pfd: int, name: str, st: os.stat_result) -> None:
    if _is_link_like(st):
        try:
            os.unlink(name, dir_fd=pfd)
        except OSError:
            pass
        return
    try:
        os.unlink(name, dir_fd=pfd)
    except OSError as exc:
        _retry_after_readonly_at(os.unlink, pfd, name, exc)


def _open_dir_at(pfd: int, name: str) -> int | None:
    try:
        return os.open(name, os.O_RDONLY | _POSIX_O_DIRECTORY | _POSIX_O_NOFOLLOW, dir_fd=pfd)
    except OSError:
        return None


def _clear_name_at(pfd: int, name: str, deadline: float) -> None:
    """fd 相对递归删父目录 fd 下的一个名字; 只读条目清位重试, 删不掉只跳过。"""
    if _now() > deadline:
        raise _ValveTripped
    try:
        st = os.stat(name, dir_fd=pfd, follow_symlinks=False)
    except PermissionError:
        _clear_readonly_fd(pfd)
        try:
            st = os.stat(name, dir_fd=pfd, follow_symlinks=False)
        except OSError:
            return
    except OSError:
        return
    if _is_link_like(st) or not stat.S_ISDIR(st.st_mode):
        _remove_entry_at(pfd, name, st)
        return
    dfd = _open_dir_at(pfd, name)
    chmodded = False
    if dfd is None:
        try:
            now_st = os.stat(name, dir_fd=pfd, follow_symlinks=False)
        except OSError:
            return
        if _is_link_like(now_st) or not stat.S_ISDIR(now_st.st_mode):
            _remove_entry_at(pfd, name, now_st)
            return
        _clear_readonly_at(pfd, name, now_st, try_open=False)
        _clear_readonly_fd(pfd)
        dfd = _open_dir_at(pfd, name)
        if dfd is None:
            return
        chmodded = True
    try:
        try:
            fst = os.fstat(dfd)
        except OSError:
            return
        if not _same_entry(fst, st, with_ctime=not chmodded):
            return
        if not (fst.st_mode & stat.S_IXUSR):
            _clear_readonly_fd(dfd)
            _clear_readonly_fd(pfd)
            try:
                fst = os.fstat(dfd)
            except OSError:
                return
        try:
            with os.scandir(dfd) as it:
                children = [entry.name for entry in it]
        except OSError:
            _clear_readonly_fd(dfd)
            _clear_readonly_fd(pfd)
            try:
                with os.scandir(dfd) as it:
                    children = [entry.name for entry in it]
            except OSError:
                return
        for child in children:
            if _now() > deadline:
                raise _ValveTripped
            _clear_name_at(dfd, child, deadline)
        try:
            now_st = os.stat(name, dir_fd=pfd, follow_symlinks=False)
        except OSError:
            return
        if _entry_identity(now_st) != _entry_identity(fst):
            if _is_link_like(now_st):
                _remove_entry_at(pfd, name, now_st)
            return
        try:
            os.rmdir(name, dir_fd=pfd)
        except OSError as exc:
            _retry_after_readonly_at(os.rmdir, pfd, name, exc)
    finally:
        _close_fd(dfd)


def _clear_entry_fd(path: str, deadline: float) -> None:
    parent, name = os.path.split(path)
    if not name:
        return
    try:
        pfd = os.open(parent or ".", os.O_RDONLY | _POSIX_O_DIRECTORY | _POSIX_O_NOFOLLOW)
    except OSError:
        return
    try:
        _clear_name_at(pfd, name, deadline)
    finally:
        _close_fd(pfd)


def _clear_entry(path: str, deadline: float) -> None:
    if _use_fd_relative():
        if _now() > deadline:
            raise _ValveTripped
        _clear_entry_fd(path, deadline)
        return
    if _now() > deadline:
        raise _ValveTripped
    before = _lstat_or_none(path)
    if before is None:
        return
    if _is_link_like(before) or not stat.S_ISDIR(before.st_mode):
        _remove_entry(path)
        return
    children, swapped = _list_children(path, before)
    if children is None:
        if swapped:
            _remove_entry(path)
        return
    for child in children:
        if _swapped_or_gone(path, before):
            _remove_entry(path)
            return
        _clear_entry(child, deadline)
    if _swapped_or_gone(path, before):
        _remove_entry(path)
        return
    try:
        os.rmdir(path)
    except OSError as exc:
        _retry_after_readonly(os.rmdir, path, exc)


def _clear_tree(path: str | os.PathLike, deadline: float) -> bool:
    """整棵删一个条目(只读文件/目录清位重试, 链接不下钻), 返回是否删净。不抛异常: 清残留不许打断运行。"""
    try:
        _clear_entry(os.fspath(path), deadline)
    except (_ValveTripped, OSError):
        pass
    return not os.path.lexists(path)


# ===================== 内核文件锁 =====================


def _lock_backend() -> str:
    """Windows 用 msvcrt 字节区间锁, 其余用 fcntl.flock(单一接缝, 测试可强制走 POSIX 分支)。"""
    return "msvcrt" if os.name == "nt" else "flock"


def _open_lock_file(path: Path) -> tuple[int | None, OSError | None]:
    """打开(不存在就建)锁文件; 拒绝链接与打开途中调包, 锁文件恒 0 字节。"""
    flags = os.O_RDWR | os.O_CREAT | (getattr(os, "O_BINARY", 0) if os.name == "nt" else 0)
    if os.name != "nt":
        flags |= getattr(os, "O_NOFOLLOW", 0)
    before = _lstat_or_none(os.fspath(path))
    if before is not None and _is_link_like(before):
        return None, OSError(errno.ELOOP, "lock file is a link", os.fspath(path))
    try:
        fd = os.open(path, flags, 0o600)
    except OSError as exc:
        return None, exc
    try:
        fst = os.fstat(fd)
    except OSError as exc:
        _close_fd(fd)
        return None, exc
    # 打开后无条件重 lstat(不复用 before): 拦住 open 前把锁文件调包成树外链接/junction 的竞态
    after = _lstat_or_none(os.fspath(path))
    if after is None or _is_link_like(after) or not _same_entry(after, fst, with_ctime=_ctime_trusted_across_open()):
        _close_fd(fd)
        return None, OSError(errno.ELOOP, "lock file changed while opening", os.fspath(path))
    if before is not None and _entry_identity(before) != _entry_identity(after):
        _close_fd(fd)
        return None, OSError(errno.ELOOP, "lock file changed before opening", os.fspath(path))
    try:
        os.fchmod(fd, 0o600)  # 既收紧本进程新建的锁文件, 也收紧历史 0644 残留(防同机他户 flock 占位)
    except OSError:
        pass
    return fd, None


def _try_lock_fd(fd: int, backend: str) -> bool:
    """非阻塞抢锁: 抢到 True, 被占 False; 其它 OSError 上抛(按打不开拒绝, 不误判成被占)。"""
    if backend == "msvcrt":
        import msvcrt
        os.lseek(fd, 0, os.SEEK_SET)
        try:
            msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
        except OSError as exc:
            if exc.errno in (13, 11):
                return False
            raise
        return True
    import fcntl
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        return False
    return True


def _unlock_fd(fd: int, backend: str) -> None:
    if backend == "msvcrt":
        import msvcrt
        try:
            os.lseek(fd, 0, os.SEEK_SET)
            msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
        except OSError:
            pass
        return
    import fcntl
    try:
        fcntl.flock(fd, fcntl.LOCK_UN)
    except OSError:
        pass


def _free_lock(fd: int, backend: str) -> None:
    _unlock_fd(fd, backend)
    _close_fd(fd)


def _reject_lock_busy(path: Path, lane: str) -> None:
    print(
        f"[FATAL] lane 被占(非阻塞拒绝): {lane}\n锁文件 {path}\n"
        f"另一个 run 正持有该 lane 的内核锁, 不无锁推进。\n"
        f"NEXT: 等它结束; 要并行跑, 用另一个 lane 名(例如 {AQ_LANE_OPTION}=pytest.dbg.<后缀>)。",
        file=sys.stderr,
    )
    raise SystemExit(RC_LANE_BUSY) from None


def _reject_lock_unopenable(path: Path, err: OSError | None) -> None:
    print(
        f"[FATAL] lane 锁文件打不开: {path}" + (f"({err})" if err else "") + "\n"
        f"NEXT: 锁文件路径被占住(同名目录 / 链接)或权限不足, 由人处置后重试。",
        file=sys.stderr,
    )
    raise SystemExit(RC_LANE_BUSY) from None


def _try_lock_quiet(locks_dir: Path, lane: str) -> tuple[int, str, Path] | None:
    """扫死 lane 用: 非阻塞 try-lock, 拿不到或打不开静默返回 None(不参与本轮成败)。"""
    path = locks_dir / f"{lane}.lock"
    backend = _lock_backend()
    fd, _err = _open_lock_file(path)
    if fd is None:
        return None
    try:
        if not _try_lock_fd(fd, backend):
            _close_fd(fd)
            return None
    except OSError:
        _close_fd(fd)
        return None
    return fd, backend, path


def _acquire_lock(locks_dir: Path, lane: str) -> tuple[int, str, Path]:
    """拿 `.locks/<lane>.lock`: 拿不到 rc=3 打印原因; 锁文件永不删、不放在 lane 目录内。"""
    path = locks_dir / f"{lane}.lock"
    backend = _lock_backend()
    fd, err = _open_lock_file(path)
    if fd is None:
        _reject_lock_unopenable(path, err)
    try:
        got = _try_lock_fd(fd, backend)
    except OSError as exc:
        _close_fd(fd)
        _reject_lock_unopenable(path, exc)
    if not got:
        _close_fd(fd)
        _reject_lock_busy(path, lane)
    return fd, backend, path


def release() -> None:
    """释放本进程持有的 lane 锁(幂等); 另有 atexit 兜底, 进程崩溃时内核自动释放。"""
    global _ACTIVE_LOCK
    if _ACTIVE_LOCK is None:
        return
    fd, backend, _lane, _path = _ACTIVE_LOCK
    _ACTIVE_LOCK = None
    _free_lock(fd, backend)


# ===================== started.txt 与死 lane 清扫 =====================


def _git_branch(repo_root: Path) -> str:
    """读 .git/HEAD 取分支名(不拉子进程), 取不到写 unknown。"""
    try:
        head = (repo_root / ".git" / "HEAD").read_text(encoding="utf-8", errors="replace").strip()
    except OSError:
        return "unknown"
    if head.startswith("ref: refs/heads/"):
        return head[len("ref: refs/heads/"):]
    return "(detached)"


def _write_started(lane_dir: Path, lane: str, repo_root: Path) -> None:
    (lane_dir / STARTED_FILE).write_text(
        f"started={time.strftime('%Y-%m-%d %H:%M:%S')}\n"
        f"repo={_norm(repo_root)}\n"
        f"branch={_git_branch(repo_root)}\n"
        f"lane={lane}\n",
        encoding="utf-8",
    )


def _lane_started_epoch(lane_dir: Path) -> float | None:
    """取 lane 启动时间(epoch 秒): started.txt 的 started= 行; 缺失回退目录 mtime; 读不到/解析不了返回 None(不删)。"""
    mark = lane_dir / STARTED_FILE
    st, err = _lstat_result(os.fspath(mark))
    if st is not None:
        if _is_link_like(st) or not stat.S_ISREG(st.st_mode):
            return None
        try:
            text = mark.read_text(encoding="utf-8")
        except OSError:
            return None
        m = _STARTED_RE.search(text)
        if m is None:
            return None
        try:
            return datetime.datetime.strptime(m.group(1), "%Y-%m-%d %H:%M:%S").timestamp()
        except ValueError:
            return None
    if err is not None and err.errno not in (errno.ENOENT, errno.ENOTDIR):
        return None
    try:
        return lane_dir.stat().st_mtime
    except OSError:
        return None


def _sweep_stale_lanes(clone_root: Path, own_lane: str, now: float | None = None) -> None:
    """顺手清兄弟死 lane: 逐个 try-lock(非阻塞、失败跳过), 成功且龄 ≥ 12h 才整删; 不参与本轮成败。"""
    locks_dir = clone_root / LOCKS_DIR
    try:
        entries = sorted(clone_root.iterdir(), key=lambda p: p.name)
    except OSError:
        return
    now = _wall_now() if now is None else now
    for entry in entries:
        if entry.name in (LOCKS_DIR, own_lane) or not _is_lane_dir_name(entry.name):
            continue
        st = _lstat_or_none(os.fspath(entry))
        if st is None or _is_link_like(st) or not stat.S_ISDIR(st.st_mode):
            continue
        got = _try_lock_quiet(locks_dir, entry.name)
        if got is None:
            continue
        fd, backend, _path = got
        try:
            started = _lane_started_epoch(entry)
            if started is None or (now - started) < STALE_LANE_AGE_SECONDS:
                continue
            _clear_tree(entry, _now() + CLEAR_TIME_LIMIT)
        except OSError:
            pass
        finally:
            _free_lock(fd, backend)


# ===================== 对外 API =====================


def acquire(lane: str, *, base: str | os.PathLike | None = None) -> Path:
    """拿 lane 内核锁 → 整删并重建本 lane 目录 → 写 started.txt → 顺手扫死 lane → 返回 lane 目录。

    `base` 为候选根探测出的 `<base>/auto-qb-tests`(省略时调 `_pick_root()`); 先拿锁、后删建。
    本 lane 无条件整删; 兄弟 lane 只在 try-lock 成功且龄满 12h 时整删, 绝不碰活 lane。
    """
    global _ACTIVE_LOCK, _ACTIVE_LANE
    lane = validate_lane(lane)
    root = Path(base) if base is not None else _pick_root()
    clone_root = root / clone_dir_name(_repo_root())
    locks_dir = clone_root / LOCKS_DIR
    _validate_containers(root, clone_root, locks_dir)
    for container in (root, clone_root, locks_dir):
        _mkdir_owner_only(container)
    _validate_containers(root, clone_root, locks_dir)
    fd, backend, lock_path = _acquire_lock(locks_dir, lane)
    _ACTIVE_LOCK = (fd, backend, lane, lock_path)
    atexit.register(release)
    lane_dir = clone_root / lane
    try:
        _clear_tree(lane_dir, _now() + CLEAR_TIME_LIMIT)
        _mkdir_owner_only(lane_dir)
        _write_started(lane_dir, lane, _repo_root())
        _sweep_stale_lanes(clone_root, lane)
    except BaseException:
        release()
        raise
    _ACTIVE_LANE = lane
    return lane_dir


def env_for(lane_dir: str | os.PathLike) -> dict[str, str]:
    """返回子进程 env 副本: TMPDIR/TEMP/TMP 指向 lane 目录, COVERAGE_FILE 指向 lane 内 cov。"""
    path = str(lane_dir)
    env = dict(os.environ)
    env["TMPDIR"] = path
    env["TEMP"] = path
    env["TMP"] = path
    env["COVERAGE_FILE"] = str(Path(lane_dir) / "cov")
    return env


def _cmd_for_subprocess(cmd: list[str]) -> list[str]:
    """Windows .CMD/.BAT 垫片(npx/npm 等)CreateProcess 不认: 交给 cmd /c, 原命令与参数不改写。

    `cmd /c` 会触发 cmd.exe 第二次解析: 与 commands 引擎 `_config._quote` 同口径 fail-closed,
    拒绝 `% ! "` 与换行及 `&|<>()^` 等元字符, 防第一层剥引号后在第二层执行附加命令或展开变量。
    """
    if os.name != "nt" or not cmd:
        return cmd
    found = shutil.which(cmd[0]) or cmd[0]
    if Path(found).suffix.lower() not in (".cmd", ".bat"):
        return cmd
    unsafe = ('%', '!', '"', '\r', '\n', '&', '|', '<', '>', '(', ')', '^')
    for arg in cmd:
        if any(ch in arg for ch in unsafe):
            raise ValueError(f"[FATAL] cmd.exe 垫片参数含无法安全二次解析的字符: {arg!r}")
    return ["cmd", "/c", *cmd]


def _cli_exec(argv: list[str]) -> int:
    """`python scripts/_test_lanes.py exec --lane <lane> -- <cmd...>`: acquire → env → 子进程 → release → 透传 rc。"""
    if "--" in argv:
        i = argv.index("--")
        opt_args, cmd = argv[:i], argv[i + 1:]
    else:
        opt_args, cmd = argv, []
    parser = argparse.ArgumentParser(prog="python scripts/_test_lanes.py exec")
    parser.add_argument("--lane", required=True, help=f"lane 名(如 {DEFAULT_LANE})")
    ns = parser.parse_args(opt_args)
    if not cmd:
        parser.error("`--` 之后必须给出要执行的命令")
    lane_dir = acquire(ns.lane)
    try:
        return subprocess.call(_cmd_for_subprocess(cmd), env=env_for(lane_dir))
    finally:
        release()


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if not args or args[0] != "exec":
        print("[FATAL] 用法: python scripts/_test_lanes.py exec --lane <lane> -- <cmd...>", file=sys.stderr)
        return 2
    return _cli_exec(args[1:])


if __name__ == "__main__":
    raise SystemExit(main())
