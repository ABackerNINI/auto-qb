"""多 clone 减盘与自动机械维护的共享机制层 (计划 26-12-23-2004 D17-D22)。

纯标准库, 不依赖 tests/conftest.py 或任何其它 .commands 包:
- 固定约定发现协议与裸库身份守卫 (无指针文件 / 无环境变量 / 无全局配置)
- alternates 相对路径换算与大小写/斜杠规范化回算校验
- 同机文件互斥锁 (Windows msvcrt / POSIX fcntl.flock) + 原子替换 state_file
- 白名单自动清理与排除集、活跃 pytest/e2e 进程避让 (禁 taskkill)
- 同卷只读 tool-cache 推导与 NTFS/POSIX 硬链接提升/校验

路径一律由参数推导, 不含任何本机绝对路径。
"""
from __future__ import annotations

import contextlib
import datetime as _dt
import errno
import hashlib
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import threading
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path

GITEE_MAIN_URL = "https://gitee.com/ABacker/auto-qb.git"
SHARED_DIR_NAME = ".shared"
BANK_REPO_NAME = "auto-qb.git"
DO_NOT_DELETE_NAME = "DO-NOT-DELETE.md"
DO_NOT_DELETE_MARK = "DO-NOT-DELETE"
TOOL_CACHE_NAME = "tool-cache"
STATE_FILE_NAME = "auto-qb-maintenance-state.json"
ALTERNATES_REL = Path("objects") / "info" / "alternates"

# 白名单自动清理目录名 (仅这些目录可被删; 含 __pycache__ 下的 .pyc.<pid> 孤儿)
WHITELIST_DIR_NAMES = frozenset({
    "__pycache__",
    ".pytest_cache",
    "playwright-report",
    "test-results",
    "htmlcov",
    ".review-cache",
})
# 显式排除集: 白名单之外的路径一律不可达; 每项是相对 clone 根的 POSIX 路径段前缀
EXCLUDED_REL_PATHS = (
    ".git",
    ".mypy_cache",
    ".venv",
    ".tools",
    "node_modules",
    "auto-qb-data",
    "config.yml",
    ".shared",
    ".test-reports/last.json",
)
OLD_REPORT_DIR = ".test-reports"
OLD_REPORT_KEEP_NAME = "last.json"
OLD_REPORT_MAX_AGE_SECONDS = 7 * 24 * 3600

# 需要硬链去重的工具路径 (相对 clone 根)
TOOL_REL_PATHS = (".tools/vnu.jar", "node_modules")

# state_file 必备键 (扁平点号键, 与 D18/D21 分档节流一一对应)
STATE_REQUIRED_KEYS = (
    "light.last_run",
    "medium.last_fingerprint",
    "heavy.last_run",
    "heavy.dup_bytes_snapshot",
    "alternates.onboarded",
    "alerts.count",
)
# 必备键预期类型: 任一已有键类型不符即按损坏处理, 防止运行期崩溃
_STATE_FIELD_TYPES: dict[str, object] = {
    "light.last_run": str,
    "medium.last_fingerprint": str,
    "heavy.last_run": str,
    "heavy.dup_bytes_snapshot": (int, float),
    "alternates.onboarded": bool,
    "alerts.count": int,
}
LIGHT_THROTTLE_SECONDS = 24 * 3600
HEAVY_THROTTLE_SECONDS = 7 * 24 * 3600
HEAVY_DUP_BYTES_THRESHOLD = 64 * 1024 * 1024

_UUID_RE = re.compile(r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$")
_ACTIVE_PROC_RE = re.compile(r"(pytest|playwright|e2e)", re.IGNORECASE)


def do_not_delete_text(root: Path) -> str:
    """生成 .shared/DO-NOT-DELETE.md 的禁删说明模板 (计划步骤 1 原文, 仅替换中立根路径)。"""
    return (
        "# 禁止删除 / 移动 / 清理本目录 (DO-NOT-DELETE)\n"
        f"路径：{root}\n"
        "本目录是同卷所有 auto-qb clone 的 objects/info/alternates 信任根，\n"
        "内含 auto-qb.git（主线镜像裸库）与 tool-cache/（同卷只读硬链缓存）。\n"
        "【严禁】删除、移动、重命名、整体清理、磁盘清理工具扫描删除；\n"
        "【严禁】对本目录内裸库执行 git gc --prune / git repack -ad / git prune。\n"
        "裸库已设 gc.pruneExpire=never，只增 fetch，永不 prune。\n"
        "【后果】已并入 clone 的本地重复对象已被 repack -a -d -l 清除。\n"
        "本目录一旦丢失，全部借用 clone 立即对象缺失、仓库损坏，\n"
        "sync / ship.commit / 测试全部失效。\n"
        "【要释放空间怎么办】不要删本目录。先备份整个 .shared/，\n"
        "再对单个 clone 执行 git repack -a 或 git clone --dissociate 脱钩。\n"
        "【迁移 / 恢复】整个 .shared/ 作为一个备份单元，\n"
        "必须恢复到原绝对路径并复核 autobq.bankId，否则所有借用 clone 断链。\n"
        "【维护口径】由 bank-init（人工 1）一次生成；日常由各 clone 的\n"
        "my-commit-flow.sync 只读校验与只增 fetch，绝不自动删除本目录。\n"
    )


def is_do_not_delete_ok(path: Path) -> bool:
    """禁删说明存在且含双重禁删标记 (防误删/误连无说明的裸库)。"""
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeError):
        return False
    return "禁止删除" in text and DO_NOT_DELETE_MARK in text


def norm_path(path: Path | str) -> str:
    """大小写与斜杠规范化 (Windows 大小写不敏感, POSIX 敏感); 仅用于路径等价比对。"""
    raw = os.path.normpath(os.path.abspath(str(path)))
    if sys.platform == "win32":
        raw = os.path.normcase(raw)
    return raw.replace("\\", "/")


def volume_key(path: Path | str, _stat_fn=os.stat) -> str:
    """本卷标识: Windows 用盘符, POSIX 用最近存在祖先的 st_dev。"""
    cur = Path(os.path.abspath(str(path)))
    while True:
        try:
            st = _stat_fn(cur)
        except OSError:
            if cur.parent == cur:
                return "unknown"
            cur = cur.parent
            continue
        if sys.platform == "win32":
            drive, _ = os.path.splitdrive(str(cur))
            return drive.upper() or "NO_DRIVE"
        return f"dev:{st.st_dev}"


def is_within(child: Path | str, parent: Path | str) -> bool:
    """child 是否位于 parent 之内或等于 parent (规范化大小写/斜杠后判定)。"""
    c, p = norm_path(child), norm_path(parent)
    return c == p or c.startswith(p.rstrip("/") + "/")


def ancestors_to_volume_root(start: Path) -> list[Path]:
    """从 start 逐级向上到本卷卷根 (含两端), 跨卷即止。"""
    cur = Path(os.path.abspath(str(start)))
    vol = volume_key(cur)
    out: list[Path] = []
    while True:
        out.append(cur)
        if volume_key(cur) != vol:
            break
        parent = cur.parent
        if parent == cur:
            break
        cur = parent
    return out


def run_git(*args: str, cwd: Path | None = None, timeout: int = 60) -> str:
    """统一 git 子进程入口: 输出按 UTF-8/replace 解, 非零返回空串 (由调用方告警)。"""
    try:
        proc = subprocess.run(
            ["git", *[str(a) for a in args]],
            cwd=str(cwd) if cwd is not None else None,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=timeout,
        )
    except (OSError, subprocess.TimeoutExpired):
        return ""
    if proc.returncode != 0:
        return ""
    return proc.stdout.decode("utf-8", "replace").strip()


def git_config_get(git_dir: Path, key: str) -> str:
    return run_git("--git-dir", str(git_dir), "config", "--get", key)


def canonical_remote_url(url: str) -> str:
    """URL 规范化: 去空白/尾斜杠, 大小写不敏感比对 (主机与路径均不区分大小写以容忍 Windows 差异)。"""
    return url.strip().rstrip("/").lower()


def is_valid_uuid(value: str) -> bool:
    return bool(_UUID_RE.match(value.strip())) and str(uuid.UUID(value.strip())) == value.strip().lower()


def _read_git_toplevel(path: Path) -> Path | None:
    out = run_git("-C", str(path), "rev-parse", "--show-toplevel")
    return Path(out) if out else None


def read_local_backup_bank_path(clone_dir: Path) -> str:
    """只读当前 clone 的 local backup.bankPath (身份守卫用它排除 backup-bank)。"""
    return run_git("-C", str(clone_dir), "config", "--local", "--get", "backup.bankPath")


def resolve_backup_bank_path(clone_dir: Path | str, raw: str) -> Path:
    """规范化 backup.bankPath: expanduser + 相对路径按 clone 根解析 + resolve 消解符号链接。

    身份守卫 (D15) 与重型档 --reclaim 隔离守卫共用, 防止 ~ / 符号链接绕过与 objects-bank
    的重合判定。
    """
    p = Path(str(raw).strip()).expanduser()
    if not p.is_absolute():
        p = Path(clone_dir) / p
    return p.resolve()


@dataclass(frozen=True)
class BankInfo:
    """通过全部身份守卫的中立裸库信息。"""

    bank_dir: Path
    shared_dir: Path
    objects_dir: Path
    tool_cache_dir: Path
    bank_id: str


@dataclass(frozen=True)
class DiscoveryResult:
    bank: BankInfo | None
    rejections: tuple[str, ...] = ()


def _check_identity(
    bank: Path,
    clone_dir: Path,
    backup_bank_path: str | None,
    volume_of,
) -> tuple[BankInfo | None, str]:
    """逐项身份守卫; 返回 (BankInfo, '') 或 (None, 拒绝原因)。"""
    bank = Path(bank).resolve()
    shared = bank.parent
    # 1) 路径严格符合固定约定 <dir>/.shared/auto-qb.git
    if shared.name != SHARED_DIR_NAME or bank.name != BANK_REPO_NAME or not bank.is_dir():
        return None, f"路径不符合固定约定: {bank}"
    # 2) 不在当前 clone 工作树内
    if is_within(bank, clone_dir):
        return None, f"裸库位于当前 clone 工作树内: {bank}"
    # 3) 不与 backup.bankPath 重合 (规范化 ~ / 相对路径 / 符号链接后比对, 不依赖进程 cwd)
    backup = resolve_backup_bank_path(clone_dir, backup_bank_path) if backup_bank_path else None
    if backup is not None and (is_within(bank, backup) or is_within(backup, bank)):
        return None, f"裸库与 backup.bankPath 重合: {bank}"
    # 4) 同卷
    if volume_of(bank) != volume_of(clone_dir):
        return None, f"裸库跨卷: {bank}"
    # 5) 裸库
    if run_git("--git-dir", str(bank), "rev-parse", "--is-bare-repository") != "true":
        return None, f"不是裸库: {bank}"
    # 6) 永不 prune
    if git_config_get(bank, "gc.pruneExpire") != "never":
        return None, f"gc.pruneExpire 非 never: {bank}"
    # 7) 身份标记
    if git_config_get(bank, "autobq.bank") != "true":
        return None, f"autobq.bank 非 true: {bank}"
    # 8) 远端指向 Gitee 主线
    origin = git_config_get(bank, "remote.origin.url")
    if canonical_remote_url(origin) != canonical_remote_url(GITEE_MAIN_URL):
        return None, f"remote.origin.url 非 Gitee 主线: {bank}"
    # 9) 不可变 UUID, 不与 HEAD 比对
    bank_id = git_config_get(bank, "autobq.bankId").strip()
    if not is_valid_uuid(bank_id):
        return None, f"autobq.bankId 非有效 UUID: {bank}"
    # 10) 同级禁删说明存在且含禁删标记
    if not is_do_not_delete_ok(shared / DO_NOT_DELETE_NAME):
        return None, f"DO-NOT-DELETE.md 缺失或标记不符: {shared / DO_NOT_DELETE_NAME}"
    return BankInfo(
        bank_dir=bank,
        shared_dir=shared,
        objects_dir=bank / "objects",
        tool_cache_dir=shared / TOOL_CACHE_NAME,
        bank_id=bank_id.lower(),
    ), ""


def discover_bank(
    clone_dir: Path | str,
    backup_bank_path: str | None = None,
    volume_of=volume_key,
    git_toplevel=None,
) -> DiscoveryResult:
    """从当前 clone 目录逐级向上至本卷卷根, 只接受首个通过全部身份守卫的裸库。"""
    clone = Path(os.path.abspath(str(clone_dir)))
    if backup_bank_path is None:  # 未显式注入时自动只读当前 clone 的 local 配置
        backup_bank_path = read_local_backup_bank_path(clone)
    toplevel = _read_git_toplevel(clone) if git_toplevel is None else git_toplevel
    rejections: list[str] = []
    for directory in ancestors_to_volume_root(clone):
        bank = directory / SHARED_DIR_NAME / BANK_REPO_NAME
        if not bank.is_dir():
            continue
        # 位置有效性按当前 clone 工作树判定 (而非 cwd 中间层)
        info, why = _check_identity(bank, toplevel or clone, backup_bank_path, volume_of)
        if info is not None:
            return DiscoveryResult(info, tuple(rejections))
        rejections.append(why)
    return DiscoveryResult(None, tuple(rejections))


def alternates_relative(clone_objects: Path | str, bank_objects: Path | str, volume_of=volume_key) -> str | None:
    """换算 <bank>/objects 相对本 clone .git/objects 的路径; 规范化回算不等即拒绝。"""
    src = Path(os.path.abspath(str(clone_objects)))
    dst = Path(os.path.abspath(str(bank_objects)))
    if volume_of(src) != volume_of(dst):
        return None
    rel = os.path.relpath(dst, src).replace("\\", "/")
    return rel if verify_alternates_roundtrip(src, dst, rel) else None


def verify_alternates_roundtrip(
    clone_objects: Path | str,
    bank_objects: Path | str,
    rel_text: str,
) -> bool:
    """回算 <clone_objects>/<rel_text> 必须等于 <bank_objects> (大小写/斜杠规范化后)。"""
    if not rel_text or not rel_text.strip():
        return False
    src = Path(os.path.abspath(str(clone_objects)))
    resolved = Path(os.path.abspath(str(src / rel_text.strip())))
    return norm_path(resolved) == norm_path(bank_objects)


def read_alternates(clone_objects: Path | str) -> list[str]:
    p = Path(clone_objects) / "info" / "alternates"
    try:
        return [line.strip() for line in p.read_text(encoding="utf-8").splitlines() if line.strip()]
    except (OSError, UnicodeError):
        return []


def write_alternates(
    clone_objects: Path | str,
    bank_objects: Path | str,
    volume_of=volume_key,
) -> tuple[bool, str]:
    """写入相对 alternates (幂等); 回算不等 / 跨卷 / 写失败均拒绝并给出原因。"""
    src = Path(os.path.abspath(str(clone_objects)))
    rel = alternates_relative(src, bank_objects, volume_of)
    if rel is None:
        return False, f"alternates 相对路径回算校验失败或跨卷: {bank_objects}"
    if not verify_alternates_roundtrip(src, bank_objects, rel):
        return False, f"alternates 回算不等: {rel}"
    info_file = src / "info" / "alternates"
    # 保留原有条目, 仅去重合追加 rel; 绝不静默覆盖已有 alternates
    existing = read_alternates(src)
    lines = existing if rel in existing else [*existing, rel]
    payload = "\n".join(lines) + "\n"
    try:
        if info_file.is_file() and info_file.read_text(encoding="utf-8") == payload:
            return True, rel
    except (OSError, UnicodeError):
        pass
    try:
        info_file.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(prefix=".alternates-", dir=str(info_file.parent))
        try:
            with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fh:
                fh.write(payload)
            os.replace(tmp, info_file)
        except BaseException:
            with contextlib.suppress(OSError):
                os.unlink(tmp)
            raise
    except OSError as exc:
        return False, f"写入 alternates 失败: {exc}"
    return True, rel


# ------------------------------------------------------------------ 同机文件互斥锁


class LockError(RuntimeError):
    """同机文件锁冲突或超时。"""


class FileLock:
    """跨进程排他锁 + 同进程线程互斥; Windows msvcrt / POSIX fcntl.flock (非阻塞退避重试)。"""

    def __init__(self, path: Path | str, timeout: float = 0.5, retry_interval: float = 0.01):
        self.path = Path(path)
        self.timeout = max(0.0, float(timeout))
        self.retry_interval = max(0.001, float(retry_interval))
        self._mutex = threading.RLock()
        self._fd: int | None = None

    def acquire(self) -> None:
        self._mutex.acquire()
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            fd = os.open(str(self.path), os.O_CREAT | os.O_RDWR, 0o600)
            try:
                deadline = time.monotonic() + self.timeout
                if sys.platform == "win32":
                    import msvcrt

                    while True:
                        os.lseek(fd, 0, os.SEEK_SET)
                        try:
                            msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
                            break
                        except OSError:
                            if time.monotonic() >= deadline:
                                raise LockError(f"文件锁冲突/超时: {self.path}") from None
                            time.sleep(self.retry_interval)
                    os.lseek(fd, 0, os.SEEK_SET)
                    if os.fstat(fd).st_size == 0:
                        os.write(fd, b"\0")
                else:
                    import fcntl

                    while True:
                        try:
                            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                            break
                        except OSError as exc:
                            if exc.errno not in (errno.EAGAIN, errno.EACCES, errno.EWOULDBLOCK):
                                raise
                            if time.monotonic() >= deadline:
                                raise LockError(f"文件锁冲突/超时: {self.path}") from None
                            time.sleep(self.retry_interval)
            except BaseException:
                os.close(fd)
                raise
            self._fd = fd
        except BaseException:
            self._mutex.release()
            raise

    def release(self) -> None:
        fd, self._fd = self._fd, None
        try:
            if fd is not None:
                if sys.platform == "win32":
                    import msvcrt

                    os.lseek(fd, 0, os.SEEK_SET)
                    with contextlib.suppress(OSError):
                        msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
                else:
                    import fcntl

                    with contextlib.suppress(OSError):
                        fcntl.flock(fd, fcntl.LOCK_UN)
        finally:
            if fd is not None:
                with contextlib.suppress(OSError):
                    os.close(fd)
            self._mutex.release()

    def __enter__(self) -> FileLock:
        self.acquire()
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self.release()


def state_path_for(git_dir: Path | str) -> Path:
    return Path(git_dir) / STATE_FILE_NAME


def state_lock_for(git_dir: Path | str, timeout: float = 0.5) -> FileLock:
    return FileLock(state_path_for(git_dir).with_suffix(".json.lock"), timeout=timeout)


def default_state() -> dict:
    return {
        "light.last_run": "",
        "medium.last_fingerprint": "",
        "heavy.last_run": "",
        "heavy.dup_bytes_snapshot": 0,
        "alternates.onboarded": False,
        "alerts.count": 0,
    }


def _state_field_ok(key: str, value) -> bool:
    """校验 state_file 必备键的值类型; 未知键不限制。"""
    expected = _STATE_FIELD_TYPES.get(key)
    if expected is None:
        return True
    if expected is bool:
        return isinstance(value, bool)
    if isinstance(value, bool) or not isinstance(value, expected):
        return False
    return key != "alerts.count" or value >= 0


def load_state(path: Path | str) -> tuple[dict, bool]:
    """读 state_file; 缺失/损坏/非 dict/必备键类型不符一律按「未命中」返回 (默认状态, True=损坏)。"""
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError):
        return default_state(), True
    if not isinstance(data, dict):
        return default_state(), True
    merged = default_state()
    for key, value in data.items():
        if not isinstance(key, str):
            continue
        if not _state_field_ok(key, value):
            return default_state(), True
        merged[key] = value
    return merged, False


def safe_alerts_count(state: dict) -> int:
    """安全读取 alerts.count; 损坏值回退为 0, 绝不抛 TypeError/ValueError。"""
    try:
        value = int(state.get("alerts.count", 0) or 0)
        return max(0, value)
    except (TypeError, ValueError):
        return 0


def write_state(path: Path | str, state: dict) -> None:
    """临时文件 + 原子替换写入 (调用方须持 FileLock)。"""
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".state-", suffix=".tmp", dir=str(p.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fh:
            json.dump(state, fh, ensure_ascii=True, sort_keys=True, indent=2)
            fh.write("\n")
        os.replace(tmp, p)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(tmp)
        raise


def utc_now() -> _dt.datetime:
    return _dt.datetime.now(_dt.timezone.utc)


def iso_utc(now: _dt.datetime) -> str:
    return now.astimezone(_dt.timezone.utc).isoformat(timespec="seconds")


def parse_iso_utc(value: str) -> _dt.datetime | None:
    try:
        return _dt.datetime.fromisoformat(value)
    except (TypeError, ValueError):
        return None


def light_throttled(state: dict, now: _dt.datetime) -> bool:
    last = parse_iso_utc(state.get("light.last_run", ""))
    return last is not None and 0 <= (now - last).total_seconds() < LIGHT_THROTTLE_SECONDS


def heavy_throttled(state: dict, now: _dt.datetime) -> bool:
    last = parse_iso_utc(state.get("heavy.last_run", ""))
    if last is None or (now - last).total_seconds() >= HEAVY_THROTTLE_SECONDS:
        return False
    try:
        dup_bytes = int(state.get("heavy.dup_bytes_snapshot", 0) or 0)
    except (TypeError, ValueError):
        dup_bytes = 0
    return dup_bytes < HEAVY_DUP_BYTES_THRESHOLD


# ------------------------------------------------------------------ 白名单清理


@dataclass
class CleanupResult:
    removed_dirs: list[str] = field(default_factory=list)
    removed_files: list[str] = field(default_factory=list)
    bytes_freed: int = 0
    skipped_processes: tuple[str, ...] = ()
    warnings: list[str] = field(default_factory=list)


def active_test_processes() -> tuple[str, ...]:
    """检测活跃 pytest/e2e/playwright 进程 (只读, 绝不 taskkill); 检测失败按「活跃」fail-closed。"""
    try:
        if sys.platform == "win32":
            # tasklist 只返回镜像名; pytest/e2e 常以 python.exe / node.exe 运行, 必须读 CommandLine
            ps_script = (
                "[Console]::OutputEncoding = [System.Text.Encoding]::UTF8; "
                "Get-CimInstance -ClassName Win32_Process | "
                "ForEach-Object { '{0} {1}' -f $_.Name, $_.CommandLine }"
            )
            proc = subprocess.run(
                ["powershell", "-NoProfile", "-NonInteractive", "-Command", ps_script],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                timeout=15,
            )
            if proc.returncode != 0:
                return ("unknown",)
            names = [
                line.strip()
                for line in proc.stdout.decode("utf-8", "replace").splitlines()
                if line.strip()
            ]
        else:
            proc = subprocess.run(
                ["ps", "-eo", "pid=,args="],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                timeout=15,
            )
            if proc.returncode != 0:
                return ("unknown",)
            names = []
            for line in proc.stdout.decode("utf-8", "replace").splitlines():
                parts = line.strip().split(None, 1)
                if parts and parts[0] != str(os.getpid()):
                    names.append(parts[1] if len(parts) > 1 else "")
    except (OSError, subprocess.TimeoutExpired):
        return ("unknown",)
    found = []
    for line in names:
        if not line.strip():
            continue
        if _ACTIVE_PROC_RE.search(line):
            found.append(line.strip()[:160])
    return tuple(found)


def _is_excluded(rel_posix: str) -> bool:
    return any(
        rel_posix == item or rel_posix.startswith(item + "/")
        for item in EXCLUDED_REL_PATHS
    )


def _dir_size(path: Path) -> int:
    total = 0
    for root, dirs, files in os.walk(path):
        for name in files:
            try:
                total += (Path(root) / name).stat().st_size
            except OSError:
                pass
    return total


def _force_rmtree(path: Path) -> None:
    """删只读目录树: 先补写位再删 (Windows 只读属性会拦普通 rmtree)。"""
    for root, _dirs, files in os.walk(path):
        for name in files:
            p = Path(root) / name
            with contextlib.suppress(OSError):
                os.chmod(p, p.stat().st_mode | stat.S_IWUSR)
        for name in _dirs:
            p = Path(root) / name
            with contextlib.suppress(OSError):
                os.chmod(p, p.stat().st_mode | stat.S_IWUSR)
    with contextlib.suppress(OSError):
        os.chmod(path, path.stat().st_mode | stat.S_IWUSR)
    shutil.rmtree(path)


def cleanup_whitelist(
    root: Path | str,
    dry_run: bool = False,
    now: _dt.datetime | None = None,
    active_process_check=active_test_processes,
) -> CleanupResult:
    """按白名单自动清理; 排除集 / 活跃进程避让 / 逐目录失败跳过, 绝不 taskkill。"""
    base = Path(os.path.abspath(str(root)))
    result = CleanupResult()
    procs = active_process_check() if active_process_check is not None else ()
    if procs:
        result.skipped_processes = tuple(procs)
        result.warnings.append(f"[WARN] 活跃 pytest/e2e 进程存在 ({len(procs)}), 跳过白名单清理")
        return result
    now_ts = (now or utc_now()).timestamp()
    cutoff = now_ts - OLD_REPORT_MAX_AGE_SECONDS

    def _remove_dir(path: Path, rel: str) -> None:
        if dry_run:
            result.removed_dirs.append(rel)
            return
        try:
            result.bytes_freed += _dir_size(path)
            _force_rmtree(path)
            result.removed_dirs.append(rel)
        except OSError as exc:
            result.warnings.append(f"[WARN] 清理目录跳过 {rel}: {exc}")

    def _remove_file(path: Path, rel: str) -> None:
        if dry_run:
            result.removed_files.append(rel)
            return
        try:
            result.bytes_freed += path.stat().st_size
            path.unlink()
            result.removed_files.append(rel)
        except OSError as exc:
            result.warnings.append(f"[WARN] 清理文件跳过 {rel}: {exc}")

    def _walk(cur: Path, rel_prefix: str) -> None:
        try:
            entries = sorted(os.scandir(cur), key=lambda e: e.name)
        except OSError as exc:
            result.warnings.append(f"[WARN] 扫描目录跳过 {rel_prefix or '.'}: {exc}")
            return
        for entry in entries:
            rel = f"{rel_prefix}/{entry.name}" if rel_prefix else entry.name
            if _is_excluded(rel):
                continue
            try:
                is_dir = entry.is_dir(follow_symlinks=False)
            except OSError:
                continue
            if not is_dir:
                continue
            if entry.name in WHITELIST_DIR_NAMES:
                _remove_dir(Path(entry.path), rel)
                continue
            if rel == OLD_REPORT_DIR:
                try:
                    children = sorted(os.scandir(entry.path), key=lambda e: e.name)
                except OSError as exc:
                    result.warnings.append(f"[WARN] 扫描 {rel} 跳过: {exc}")
                    continue
                for child in children:
                    if child.name == OLD_REPORT_KEEP_NAME:
                        continue
                    child_rel = f"{rel}/{child.name}"
                    if _is_excluded(child_rel):
                        continue
                    try:
                        if child.is_dir(follow_symlinks=False):
                            if (now_ts - child.stat(follow_symlinks=False).st_mtime) > OLD_REPORT_MAX_AGE_SECONDS:
                                _remove_dir(Path(child.path), child_rel)
                        elif (now_ts - child.stat(follow_symlinks=False).st_mtime) > OLD_REPORT_MAX_AGE_SECONDS:
                            _remove_file(Path(child.path), child_rel)
                    except OSError as exc:
                        result.warnings.append(f"[WARN] 清理旧报告跳过 {child_rel}: {exc}")
                continue
            _walk(Path(entry.path), rel)

    _walk(base, "")
    return result


# ------------------------------------------------------------------ 工具硬链缓存


@dataclass
class ToolCacheResult:
    linked: list[str] = field(default_factory=list)
    promoted: list[str] = field(default_factory=list)
    unchanged: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    ok: bool = True


class _CacheHashMismatch(RuntimeError):
    """提升后源与缓存哈希不一致 (需清理本次缓存与链接)。"""


def _iter_tree_entries(path: Path) -> list[Path]:
    """列出缓存条目自身及其下所有子目录与文件 (不跟随符号链接)。"""
    entries = [path]
    if path.is_dir():
        for root, dirs, files in os.walk(path, followlinks=False):
            entries.extend(Path(root) / name for name in dirs)
            entries.extend(Path(root) / name for name in files)
    return entries


def _set_readonly(path: Path) -> None:
    """把缓存条目及其全树设为只读 (POSIX 去写位 / Windows 只读属性); 失败抛 OSError。"""
    for entry in _iter_tree_entries(path):
        os.chmod(entry, entry.stat().st_mode & ~stat.S_IWUSR & ~stat.S_IWGRP & ~stat.S_IWOTH)


def _set_writable(path: Path) -> None:
    """升级前恢复缓存条目全树写权限 (含 Windows 只读属性)。"""
    for entry in _iter_tree_entries(path):
        os.chmod(entry, entry.stat().st_mode | stat.S_IWUSR)


def _is_readonly_tree(path: Path) -> bool:
    """递归校验缓存条目及其全部子文件/子目录均无写权限位。"""
    for entry in _iter_tree_entries(path):
        if entry.stat().st_mode & (stat.S_IWUSR | stat.S_IWGRP | stat.S_IWOTH):
            return False
    return True


def _hash_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def hash_tree(path: Path) -> str:
    """文件内容 + 相对路径 + 目录结构的内容哈希 (单文件则直接返回文件哈希)。"""
    h = hashlib.sha256()
    if path.is_file():
        return _hash_file(path)
    for root, dirs, files in os.walk(path, followlinks=False):
        dirs.sort()
        root_p = Path(root)
        rel_dir = root_p.relative_to(path).as_posix()
        h.update(f"D:{rel_dir}\n".encode("utf-8"))
        for name in sorted(files):
            p = root_p / name
            h.update(f"F:{(root_p / name).relative_to(path).as_posix()}:".encode("utf-8"))
            h.update(_hash_file(p).encode("ascii"))
            h.update(b"\n")
    return h.hexdigest()


def _same_inode(a: Path, b: Path) -> bool:
    try:
        sa, sb = a.stat(), b.stat()
    except OSError:
        return False
    return sa.st_dev == sb.st_dev and sa.st_ino == sb.st_ino


def _same_tree_inodes(src: Path, cached: Path) -> bool:
    """目录工具判重: 文件集合一致且每个文件与缓存条目同 inode (Windows 目录本身不可硬链)。"""
    if src.is_file() or cached.is_file():
        return _same_inode(src, cached)
    left = {p.relative_to(src).as_posix(): p for p in src.rglob("*") if p.is_file()}
    right = {p.relative_to(cached).as_posix(): p for p in cached.rglob("*") if p.is_file()}
    if left.keys() != right.keys():
        return False
    return all(_same_inode(left[rel], right[rel]) for rel in left)


def _copy_to_cache(src: Path, cached: Path) -> None:
    cached.parent.mkdir(parents=True, exist_ok=True)
    tmp = cached.parent / (".tmp-" + cached.name + "-" + uuid.uuid4().hex[:8])
    try:
        if src.is_dir():
            shutil.copytree(src, tmp, symlinks=True)
        else:
            shutil.copy2(src, tmp)
        if cached.exists():
            if cached.is_dir():
                _force_rmtree(cached)
            else:
                with contextlib.suppress(OSError):
                    os.chmod(cached, cached.stat().st_mode | stat.S_IWUSR)
                cached.unlink()
        os.replace(tmp, cached)
    except BaseException:
        if tmp.exists():
            if tmp.is_dir():
                with contextlib.suppress(OSError):
                    _force_rmtree(tmp)
            else:
                with contextlib.suppress(OSError):
                    tmp.unlink()
        raise


def _link_from_cache(cached: Path, dst: Path) -> None:
    """用缓存条目重建 dst 的硬链接 (文件/目录树), 失败不破坏 dst。

    Windows 对目录 chmod 仅置只读属性, 无法阻止目录内新建/删除; 故每次建链前
    都递归复核缓存全树只读位与本轮哈希, 违反即拒绝链接 (fail-closed)。
    """
    if not _is_readonly_tree(cached):
        raise OSError(f"缓存非只读, 拒绝链接: {cached}")
    dst.parent.mkdir(parents=True, exist_ok=True)
    tmp = dst.parent / (".tmp-link-" + dst.name + "-" + uuid.uuid4().hex[:8])
    backup = dst.parent / (".bak-" + dst.name + "-" + uuid.uuid4().hex[:8])
    try:
        if cached.is_dir():
            tmp.mkdir(parents=False)
            for root, dirs, files in os.walk(cached, followlinks=False):
                rel = Path(root).relative_to(cached)
                target_dir = tmp / rel
                for name in dirs:
                    (target_dir / name).mkdir(exist_ok=True)
                for name in files:
                    os.link(Path(root) / name, target_dir / name)
            if dst.exists():
                os.replace(dst, backup)
            os.replace(tmp, dst)
            if backup.exists():
                _force_rmtree(backup)
        else:
            os.link(cached, tmp)
            os.replace(tmp, dst)
    except BaseException:
        if tmp.exists():
            if tmp.is_dir():
                with contextlib.suppress(OSError):
                    _force_rmtree(tmp)
            else:
                with contextlib.suppress(OSError):
                    tmp.unlink()
        if backup.exists():
            try:
                if dst.exists():
                    if dst.is_dir():
                        _force_rmtree(dst)
                    else:
                        dst.unlink()
                os.replace(backup, dst)
            except OSError:
                pass  # 保留 backup 供人工排查, 绝不静默吞掉原目录
        raise


def promote_or_link_tools(
    root: Path | str,
    tool_cache: Path,
    lock_timeout: float = 0.5,
    upgrade: bool = False,
) -> ToolCacheResult:
    """由命中裸库同级推导的只读缓存提升/硬链; 无缓存路径不动, 哈希不符拒绝链接。"""
    res = ToolCacheResult()
    base = Path(os.path.abspath(str(root)))
    lock = FileLock(tool_cache.parent / ".tool-cache.lock", timeout=lock_timeout)
    try:
        lock.acquire()
    except (LockError, OSError) as exc:
        res.ok = False
        res.warnings.append(f"[WARN] 工具缓存锁冲突, 跳过硬链且不推进 state_file: {exc}")
        return res
    try:
        tool_cache.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        lock.release()
        res.ok = False
        res.warnings.append(f"[WARN] 工具缓存只读冲突, 跳过硬链且不推进 state_file: {exc}")
        return res
    try:
        for rel in TOOL_REL_PATHS:
            src = base / rel
            if not src.exists():
                continue
            cached = tool_cache / rel
            if not cached.exists():
                try:
                    _copy_to_cache(src, cached)
                    _set_readonly(cached)
                    _link_from_cache(cached, src)
                    if hash_tree(src) != hash_tree(cached):
                        raise _CacheHashMismatch(rel)
                    res.promoted.append(rel)
                except _CacheHashMismatch:
                    res.ok = False
                    res.warnings.append(f"[WARN] 工具缓存首次提升哈希不符 {rel}, 清理本次缓存与链接")
                    for p in (cached, src):
                        with contextlib.suppress(OSError):
                            _set_writable(p)
                            if p.is_dir():
                                _force_rmtree(p)
                            else:
                                p.unlink()
                except OSError as exc:
                    res.ok = False
                    res.warnings.append(f"[WARN] 工具缓存首次提升失败 {rel}: {exc}")
                continue
            if upgrade:
                try:
                    _set_writable(cached)
                    _copy_to_cache(src, cached)
                    _set_readonly(cached)
                    _link_from_cache(cached, src)
                    if hash_tree(src) != hash_tree(cached):
                        raise OSError("升级后哈希校验不符")
                    res.promoted.append(rel)
                except OSError as exc:
                    res.ok = False
                    res.warnings.append(f"[WARN] 工具缓存升级失败 {rel}: {exc}")
                continue
            # 常规路径: 缓存全树只读且哈希必须匹配; 任一子项可写 / 哈希不符即拒绝链接并告警
            try:
                if not _is_readonly_tree(cached):
                    res.ok = False
                    res.warnings.append(f"[WARN] 工具缓存非只读 {rel}, 拒绝链接并告警")
                    continue
            except OSError as exc:
                res.ok = False
                res.warnings.append(f"[WARN] 工具缓存只读保护失败 {rel}: {exc}")
                continue
            if hash_tree(src) != hash_tree(cached):
                res.ok = False
                res.warnings.append(f"[WARN] 工具缓存哈希不符 {rel}, 拒绝链接")
                continue
            if _same_tree_inodes(src, cached):
                res.unchanged.append(rel)
                continue
            try:
                _link_from_cache(cached, src)
                res.linked.append(rel)
            except OSError as exc:
                res.ok = False
                res.warnings.append(f"[WARN] 建立硬链失败 {rel}: {exc}")
    finally:
        lock.release()
    return res


# ------------------------------------------------------------------ 只增 bank fetch 与本地 bank 预取 (D19/D22)

BANK_FETCH_REFSPEC = "+refs/heads/*:refs/heads/*"
LOCAL_PREFETCH_REF = "refs/remotes/objects-bank/develop"
LOCAL_PREFETCH_REFSPEC = "+refs/heads/develop:" + LOCAL_PREFETCH_REF
BANK_FETCH_LOCK_NAME = ".autobq-bank-fetch.lock"
HEAVY_LOCK_NAME = ".autobq-heavy.lock"

_HUMAN_SIZE_RE = re.compile(r"^([0-9]+(?:\.[0-9]+)?)\s*(bytes?|b|kib|kb|mib|mb|gib|gb|tib|tb)?$", re.IGNORECASE)
_SIZE_UNITS = {
    "b": 1, "byte": 1, "bytes": 1,
    "kib": 1024, "kb": 1024,
    "mib": 1024 ** 2, "mb": 1024 ** 2,
    "gib": 1024 ** 3, "gb": 1024 ** 3,
    "tib": 1024 ** 4, "tb": 1024 ** 4,
}


def git_cmd(*args: str, cwd: Path | None = None, timeout: int = 60) -> tuple[int, str, str]:
    """统一 git 子进程入口(保留 rc 与 stderr); 异常按非零 rc 返回, 由调用方告警。"""
    try:
        proc = subprocess.run(
            ["git", *[str(a) for a in args]],
            cwd=str(cwd) if cwd is not None else None,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=timeout,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        return 1, "", str(exc)
    return (
        proc.returncode,
        proc.stdout.decode("utf-8", "replace").strip(),
        proc.stderr.decode("utf-8", "replace").strip(),
    )


def parse_human_bytes(text: str) -> int:
    """解析 `git count-objects -vH` 的体积字段 (如 '107.20 MiB' / '182' / '0 bytes'); 不可解析给 0。"""
    m = _HUMAN_SIZE_RE.match(str(text).strip())
    if not m:
        return 0
    try:
        value = float(m.group(1))
    except ValueError:
        return 0
    unit = (m.group(2) or "kib").lower()
    return int(value * _SIZE_UNITS.get(unit, 1024))


def parse_count_objects(text: str) -> dict[str, int]:
    """解析 `git count-objects -vH` 输出为规范化整数字典; size* 字段统一折算字节。

    真实 git 不输出 duplicates/size-duplicate, 且 `alternate:` 行是对象库路径而非体积:
    跳过 alternate* 行, 缺少重复对象字段时以本地对象总字节 (size + size-pack) 作为
    `size_duplicate` 代理, 使 64 MiB 重型阈值在真实运行中不会恒为 0。
    """
    out: dict[str, int] = {
        "count": 0, "size": 0, "in_pack": 0, "packs": 0, "size_pack": 0,
        "prune_packable": 0, "garbage": 0, "size_garbage": 0,
        "duplicates": 0, "in_loose": 0,
    }
    for line in str(text or "").splitlines():
        if ":" not in line:
            continue
        key, raw = line.split(":", 1)
        key = key.strip().lower().replace("-", "_").replace(" ", "_")
        raw = raw.strip()
        if not key or key.startswith("alternate"):
            continue  # alternate 行是路径, 不是体积
        if key.startswith("size"):
            out[key] = parse_human_bytes(raw)
        else:
            try:
                out[key] = int(raw.split()[0])
            except (TypeError, ValueError):
                continue
    out["in_loose"] = out["count"]
    if "size_duplicates" in out:
        out["size_duplicate"] = out["size_duplicates"]
    elif "size_duplicate" not in out:
        out["size_duplicate"] = out["size"] + out["size_pack"]
    return out


def bank_remote_refs(bank_dir: Path | str, cmd_runner=git_cmd) -> dict[str, str]:
    """`ls-remote origin` 取中立库远端真值 {ref: sha}; 不可达返回空字典。"""
    rc, out, _err = cmd_runner("--git-dir", str(bank_dir), "ls-remote", "origin")
    if rc != 0:
        return {}
    refs: dict[str, str] = {}
    for line in out.splitlines():
        parts = line.split()
        if len(parts) == 2:
            refs[parts[1]] = parts[0]
    return refs


def bank_local_heads(bank_dir: Path | str, cmd_runner=git_cmd) -> dict[str, str]:
    """取中立库本地 refs/heads 真值 {ref: sha}。"""
    rc, out, _err = cmd_runner(
        "--git-dir", str(bank_dir), "for-each-ref", "--format=%(objectname) %(refname)", "refs/heads"
    )
    if rc != 0:
        return {}
    refs: dict[str, str] = {}
    for line in out.splitlines():
        parts = line.split()
        if len(parts) == 2:
            refs[parts[1]] = parts[0]
    return refs


def bank_fetch_incremental(
    bank_dir: Path | str,
    *,
    lock_timeout: float = 0.5,
    cmd_runner=git_cmd,
    warn=print,
) -> tuple[bool, str]:
    """中立库只增 fetch: 先 ls-remote 对比 + 同机文件互斥锁, 落后才 fetch +refs/heads/*:refs/heads/*。

    永不 prune / 永不 repack -ad / 不删本 clone 分支、快照或本地提交;
    失败静默告警, 返回 (False, status) 供调用方降级, 绝不阻断 clone sync。
    """
    bank = Path(bank_dir)
    remote = bank_remote_refs(bank, cmd_runner)
    if not remote:
        msg = "[WARN] 中立库 origin 不可达, 跳过只增 fetch (clone 独立工作)"
        warn(msg)
        return False, "unreachable"
    local = bank_local_heads(bank, cmd_runner)
    needed = {ref: sha for ref, sha in remote.items() if ref.startswith("refs/heads/") and local.get(ref) != sha}
    if not needed:
        return True, "up-to-date"
    lock = FileLock(bank / BANK_FETCH_LOCK_NAME, timeout=lock_timeout)
    try:
        with lock:
            # 持锁再比一次, 避免多 clone 并发重复 fetch
            remote2 = bank_remote_refs(bank, cmd_runner)
            if not remote2:
                warn("[WARN] 中立库锁内 ls-remote 失败, 跳过只增 fetch")
                return False, "unreachable"
            local2 = bank_local_heads(bank, cmd_runner)
            needed2 = {
                ref: sha for ref, sha in remote2.items()
                if ref.startswith("refs/heads/") and local2.get(ref) != sha
            }
            if not needed2:
                return True, "up-to-date"
            rc, _out, err = cmd_runner("--git-dir", str(bank), "fetch", "origin", BANK_FETCH_REFSPEC)
            if rc != 0:
                warn(f"[WARN] 中立库只增 fetch 失败, 跳过且不阻断 clone sync: {err[:200]}")
                return False, "fetch-failed"
            return True, "fetched"
    except (LockError, OSError) as exc:
        warn(f"[WARN] 中立库 fetch 锁冲突, 跳过本轮只增 fetch: {exc}")
        return False, "locked"


def prefetch_from_bank(
    clone_dir: Path | str,
    bank_dir: Path | str,
    *,
    cmd_runner=git_cmd,
    warn=print,
) -> bool:
    """D22 本地预取: 从中立库仅取主线单分支到专用 ref, 供 clone sync 扩展 have 集合(零网络)。

    不干扰 sync.py 判落后(其只用 ls-remote 真值对比 HEAD, 不读 refs/remotes/*)。
    """
    rc, _out, err = cmd_runner(
        "-C", str(clone_dir), "fetch", str(bank_dir), LOCAL_PREFETCH_REFSPEC
    )
    if rc != 0:
        warn(f"[WARN] 本地 bank 预取失败, 退回普通网络 fetch: {err[:200]}")
        return False
    return True


def restore_alternates(
    clone_objects: Path | str,
    before_lines: list[str],
    expected_added_rel: str,
) -> bool:
    """事务回滚: 仅删除本工具追加的那一行, 保留既有条目; 期间被他人改动则拒绝覆盖。"""
    src = Path(clone_objects)
    info_file = src / "info" / "alternates"
    current = read_alternates(src)
    expected = [*before_lines, expected_added_rel]
    if current != expected:
        return False
    payload = ("\n".join(before_lines) + "\n") if before_lines else ""
    try:
        if not before_lines:
            info_file.unlink()
            return True
        fd, tmp = tempfile.mkstemp(prefix=".alternates-", dir=str(info_file.parent))
        try:
            with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fh:
                fh.write(payload)
            os.replace(tmp, info_file)
        except BaseException:
            with contextlib.suppress(OSError):
                os.unlink(tmp)
            raise
        return True
    except OSError:
        return False


def heavy_due(state: dict, now: _dt.datetime, current_dup_bytes: int = 0) -> bool:
    """D21 重型档判定: 距上次成功 >= 7 天 或 当前重复对象 >= 64 MiB 先到者触发。"""
    last = parse_iso_utc(state.get("heavy.last_run", ""))
    if last is None or (now - last).total_seconds() >= HEAVY_THROTTLE_SECONDS:
        return True
    try:
        dup = int(current_dup_bytes or 0)
    except (TypeError, ValueError):
        dup = 0
    return dup >= HEAVY_DUP_BYTES_THRESHOLD


def medium_fingerprint_changed(state: dict, fingerprint: str) -> bool:
    """D21 中量档随 sync 执行, 靠 bank 指纹 no-op 去重 (不适用时间节流)。"""
    return bool(fingerprint) and state.get("medium.last_fingerprint") != fingerprint
