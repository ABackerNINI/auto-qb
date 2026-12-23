"""disk-dedup: alternates 并入事务与分档自动维护 (计划 26-12-23-2004 步骤 3-4, D19-D22)。

clone-local 机制层, 由 hygiene_tool.py --apply 显式触发全量并入, 由 my-commit-flow.sync
以 --from-sync --stage pre|post 静默挂载; 不注册独立命令 id (commands 先并后新)。

固定顺序 (D19): bank 只增 fetch -> 本地 bank 预取 -> clone sync -> 本 clone repack -a -d -l。
并入事务 (D10/D15/D16): _silent_backup() 成功保底后才写相对 alternates, 再
repack -a -d -l -> fsck --connectivity-only -> git count-objects -vH 验活; repack 成功前
失败才回滚本工具写入的那一行 alternates (保留既有条目), repack 成功后失败必须保留
alternates 防缺对象损坏, 均告警且不推进 alternates.onboarded。
分档节流 (D21): 轻量 24h / 中量按 bank 指纹 / 重型 7d 或重复对象 >= 64 MiB; 失败不推进档位。

路径全部由参数推导, 不含任何本机绝对路径; 无环境变量 / 指针文件 / 全局配置通道。
"""
from __future__ import annotations

import argparse
import datetime as _dt
import hashlib
import importlib.util
import sys
from dataclasses import dataclass, field
from pathlib import Path

_SPEC = importlib.util.spec_from_file_location("autobq_bank_common", Path(__file__).with_name("bank_common.py"))
common = importlib.util.module_from_spec(_SPEC)
sys.modules[_SPEC.name] = common  # dataclasses + postponed annotations 需模块已登记
_SPEC.loader.exec_module(common)

_HYG_SPEC = importlib.util.spec_from_file_location("autobq_hygiene_for_dedup", Path(__file__).with_name("hygiene_tool.py"))
hygiene = importlib.util.module_from_spec(_HYG_SPEC)
sys.modules[_HYG_SPEC.name] = hygiene
_HYG_SPEC.loader.exec_module(hygiene)

DEFAULT_GIT_TIMEOUT = 600
BACKUP_SCRIPT_NAME = "backup.py"


@dataclass
class DedupResult:
    ok: bool = True
    stage: str = ""
    bank: common.BankInfo | None = None
    bank_fetch_status: str = ""
    prefetched: bool = False
    onboarded: bool = False
    alternates_rel: str = ""
    repacked: bool = False
    fsck_ok: bool = False
    light_error: bool = False
    state_written: bool = False
    state_lock_conflict: bool = False
    heavy_ran: bool = False
    before: dict[str, int] = field(default_factory=dict)
    after: dict[str, int] = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)


def _warn_into(res: DedupResult, warn):
    def _w(msg: str) -> None:
        res.warnings.append(msg)
        warn(msg)
    return _w


def _alert_count(messages: list[str]) -> int:
    """只累计真实告警 ([WARN]/[STOP]); verbose 明细 ([disk-dedup] ...) 不进 alerts.count。"""
    return sum(1 for msg in messages if msg.startswith(("[WARN]", "[STOP]")))


def _persist_alerts(state_file: Path, state: dict, res: DedupResult) -> None:
    """在 state_lock 临界区内累加告警数并写回; 不推进任何分档状态键。"""
    state["alerts.count"] = common.safe_alerts_count(state) + _alert_count(res.warnings)
    common.write_state(state_file, state)
    res.state_written = True


def count_objects(root: Path | str, cmd_runner=common.git_cmd) -> dict[str, int]:
    """读 `git count-objects -vH`; 失败返回空字典 (验活不可用, 绝不臆造指标)。"""
    rc, out, _err = cmd_runner("-C", str(root), "count-objects", "-vH")
    if rc != 0 or not out:
        return {}
    return common.parse_count_objects(out)


def bank_fingerprint(bank: common.BankInfo, cmd_runner=common.git_cmd) -> str:
    """中量档去重指纹: 中立库不可变 UUID + 本地 refs/heads 内容指纹 (D21)。"""
    heads = common.bank_local_heads(bank.bank_dir, cmd_runner)
    digest = hashlib.sha256(
        "\n".join(f"{ref}={sha}" for ref, sha in sorted(heads.items())).encode("utf-8")
    ).hexdigest()[:16]
    return f"{bank.bank_id[:8]}:{digest}"


def _git_dir(root: Path) -> Path | None:
    git_dir = root / ".git"
    if git_dir.is_dir() and (git_dir / "objects").is_dir():
        return git_dir
    return None


def _acquire_state_lock(git_dir: Path, lock_timeout: float, res: DedupResult, warn):
    lock = common.state_lock_for(git_dir, timeout=lock_timeout)
    try:
        lock.acquire()
    except (common.LockError, OSError) as exc:
        res.state_lock_conflict = True
        msg = f"[WARN] state_file 锁冲突, 跳过本档且不推进状态: {exc}"
        res.warnings.append(msg)
        warn(msg)
        return None
    return lock


def onboard_transaction(
    root: Path | str,
    bank: common.BankInfo,
    *,
    backup_ok: bool,
    state: dict,
    now: _dt.datetime | None = None,
    cmd_runner=common.git_cmd,
    warn=print,
    timeout: int = DEFAULT_GIT_TIMEOUT,
) -> tuple[bool, str, dict[str, int]]:
    """保底成功后才写相对 alternates, 然后 repack -a -d -l -> fsck -> count-objects 验活。

    返回 (ok, alternates_rel, metrics_after); 失败回滚本工具追加的那一行, 不推进
    state['alternates.onboarded'], 且绝不覆盖既有 alternates 条目。已并入则 no-op。
    """
    base = Path(root).resolve(strict=False)
    git_dir = base / ".git"
    clone_objects = git_dir / "objects"
    rel = common.alternates_relative(clone_objects, bank.objects_dir)
    if rel is None:
        warn("[WARN] alternates 相对路径回算失败或跨卷, 拒绝并入")
        return False, "", {}
    before_lines = common.read_alternates(clone_objects)
    already = rel in before_lines
    if already and state.get("alternates.onboarded"):
        return True, rel, count_objects(base, cmd_runner)  # 幂等 no-op

    if not backup_ok:
        warn("[WARN] 保底备份未成功, 拒绝写 alternates 与就地迁移 (保留本地完整对象)")
        return False, "", {}

    ok, rel_or_why = common.write_alternates(clone_objects, bank.objects_dir)
    if not ok:
        warn(f"[WARN] {rel_or_why}, 拒绝就地迁移")
        return False, "", {}
    added = not already
    repack_done = False
    try:
        # repack 前先验活: 确认 bank 能补齐全部可达对象, 此步失败可安全回滚 alternates
        rc, _out, err = cmd_runner("-C", str(base), "fsck", "--connectivity-only", timeout=timeout)
        if rc != 0:
            raise RuntimeError(f"并入前 fsck --connectivity-only 失败: {err[:200]}")
        rc, _out, err = cmd_runner("-C", str(base), "repack", "-a", "-d", "-l", timeout=timeout)
        if rc != 0:
            raise RuntimeError(f"repack -a -d -l 失败: {err[:200]}")
        repack_done = True
        rc, _out, err = cmd_runner("-C", str(base), "fsck", "--connectivity-only", timeout=timeout)
        if rc != 0:
            raise RuntimeError(f"repack 后 fsck --connectivity-only 失败: {err[:200]}")
        metrics = count_objects(base, cmd_runner)
        if not metrics:
            raise RuntimeError("git count-objects -vH 验活失败 (无有效输出)")
    except (OSError, RuntimeError) as exc:
        # repack -a -d -l 成功后本地重复副本已丢弃: 绝不能再删 alternates (会使 clone 缺对象损坏)
        if added and not repack_done:
            if common.restore_alternates(clone_objects, before_lines, rel_or_why):
                warn(f"[WARN] {exc}; 已回滚本工具写入的 alternates, 不推进 onboarded")
            else:
                warn(f"[WARN] {exc}; alternates 回滚失败 (并发改动?), 请人工核查 {clone_objects / 'info' / 'alternates'}")
        elif repack_done:
            warn(f"[WARN] {exc}; repack 已丢弃本地重复副本, 保留 alternates 防损坏, 不推进 onboarded")
        else:
            warn(f"[WARN] {exc}; 未推进 alternates.onboarded")
        return False, "", {}

    state["alternates.onboarded"] = True
    return True, rel_or_why, metrics


def _run_light(
    root: Path,
    *,
    now: _dt.datetime | None,
    active_process_check,
    lock_timeout: float,
    warn,
) -> bool:
    """轻量档 (24h): 白名单清理 + 工具硬链 + alternates 只读校验; 不写 alternates。"""
    res = hygiene.run_hygiene(
        root,
        now=now,
        active_process_check=active_process_check,
        lock_timeout=lock_timeout,
        warn=warn,
    )
    return bool(res.ok)


def run_pre_sync(
    root: Path | str,
    *,
    now: _dt.datetime | None = None,
    backup_ok: bool | None = None,
    force: bool = False,
    run_light: bool = True,
    active_process_check=common.active_test_processes,
    lock_timeout: float = 0.5,
    cmd_runner=common.git_cmd,
    warn=print,
    verbose: bool = False,
) -> DedupResult:
    """D19 固定顺序的前半: 轻量档 -> bank 只增 fetch -> 本地 bank 预取 -> 保底后并入事务。

    `backup_ok` 由 sync.py 的 `_silent_backup()` 传入; None/False 一律拒绝写 alternates。
    """
    res = DedupResult(stage="pre")
    w = _warn_into(res, warn)
    base = Path(root).resolve(strict=False)
    git_dir = _git_dir(base)
    if git_dir is None:
        w(f"[STOP] 不是独立 clone (.git 缺失): {base}")
        res.ok = False
        return res
    now_dt = now or common.utc_now()
    state_file = common.state_path_for(git_dir)

    if run_light:
        light_warnings: list[str] = []
        ok_light = _run_light(
            base, now=now_dt, active_process_check=active_process_check,
            lock_timeout=lock_timeout, warn=light_warnings.append,
        )
        if not ok_light:
            res.light_error = True
            for line in light_warnings:
                if line.startswith("[WARN]"):
                    w(line)

    lock = _acquire_state_lock(git_dir, lock_timeout, res, w)
    if lock is None:
        res.ok = False
        return res
    try:
        state, _corrupt = common.load_state(state_file)
        discovery = common.discover_bank(base, backup_bank_path=common.read_local_backup_bank_path(base))
        bank = discovery.bank
        res.bank = bank
        onboarded = bool(state.get("alternates.onboarded"))
        if bank is None:
            if onboarded:
                w("[WARN] 已并入 clone 未发现合规中立库, 停止自动维护并告警 (D16); 不自动拆 alternates")
                res.ok = False
            else:
                w("[WARN] 未发现合规中立库, 独立工作并跳过 alternates 与预取 (D20)")
            _persist_alerts(state_file, state, res)
            return res

        fp_before = bank_fingerprint(bank, cmd_runner)
        if force or common.medium_fingerprint_changed(state, fp_before):
            _fetched, status = common.bank_fetch_incremental(
                bank.bank_dir, lock_timeout=lock_timeout, cmd_runner=cmd_runner, warn=w
            )
            res.bank_fetch_status = status
            if status in ("unreachable", "fetch-failed", "locked"):
                if onboarded:
                    w("[WARN] 已并入 clone 的中立库不可用, 停止自动维护并告警 (D16)")
                    res.ok = False
                else:
                    w("[WARN] 中立库只增 fetch 未成功, 跳过本地预取与 alternates (D20)")
                _persist_alerts(state_file, state, res)
                return res
            # F19: bank 已最新(up-to-date)时同样要做本地预取; fetch 之后重算指纹再写回
            fp_after = bank_fingerprint(bank, cmd_runner)
            res.prefetched = common.prefetch_from_bank(base, bank.bank_dir, cmd_runner=cmd_runner, warn=w)
            # D21: 失败不推进档位; 预取失败须保留旧指纹以便下轮重试
            if res.prefetched:
                state["medium.last_fingerprint"] = fp_after
            elif verbose:
                w("[disk-dedup] 本地 bank 预取失败, 保留旧指纹以便下轮重试")
        elif verbose:
            w("[disk-dedup] 中量档指纹命中, no-op")

        if not onboarded:
            ok_onboard, rel, metrics = onboard_transaction(
                base, bank, backup_ok=(backup_ok is True), state=state,
                now=now_dt, cmd_runner=cmd_runner, warn=w, timeout=DEFAULT_GIT_TIMEOUT,
            )
            if ok_onboard:
                res.onboarded = True
                res.alternates_rel = rel
                if metrics:
                    res.after = metrics
                    state["heavy.dup_bytes_snapshot"] = metrics.get("size_duplicate", 0)
                    # 并入事务已经跑过 repack -a -d -l + fsck, 记重型档时间避免同轮重复重型动作
                    state["heavy.last_run"] = common.iso_utc(now_dt)
        elif verbose:
            w("[disk-dedup] alternates 已并入, no-op")

        _persist_alerts(state_file, state, res)
        return res
    finally:
        lock.release()


def run_post_sync(
    root: Path | str,
    *,
    now: _dt.datetime | None = None,
    force: bool = False,
    lock_timeout: float = 0.5,
    cmd_runner=common.git_cmd,
    warn=print,
    verbose: bool = False,
) -> DedupResult:
    """D19 固定顺序的收尾 + D21 重型档: 本 clone repack -a -d -l -> fsck -> count-objects。"""
    res = DedupResult(stage="post")
    w = _warn_into(res, warn)
    base = Path(root).resolve(strict=False)
    git_dir = _git_dir(base)
    if git_dir is None:
        w(f"[STOP] 不是独立 clone (.git 缺失): {base}")
        res.ok = False
        return res
    now_dt = now or common.utc_now()
    state_file = common.state_path_for(git_dir)
    lock = _acquire_state_lock(git_dir, lock_timeout, res, w)
    if lock is None:
        res.ok = False
        return res
    try:
        state, _corrupt = common.load_state(state_file)
        bank = common.discover_bank(base, backup_bank_path=common.read_local_backup_bank_path(base)).bank
        if state.get("alternates.onboarded") and bank is None:
            w("[WARN] 已并入 clone 未发现合规中立库, 停止自动维护并告警 (D16); 不自动拆 alternates")
            res.ok = False
            _persist_alerts(state_file, state, res)
            return res
        before = count_objects(base, cmd_runner)
        res.before = before
        if not force and not common.heavy_due(state, now_dt, before.get("size_duplicate", 0)):
            if verbose:
                w("[disk-dedup] 重型档未到阈值 (7d / 64 MiB), no-op")
            return res
        heavy_lock = common.FileLock(git_dir / common.HEAVY_LOCK_NAME, timeout=lock_timeout)
        try:
            with heavy_lock:
                rc, _out, err = cmd_runner("-C", str(base), "repack", "-a", "-d", "-l", timeout=DEFAULT_GIT_TIMEOUT)
                if rc != 0:
                    w(f"[WARN] 重型档 repack -a -d -l 失败, 不推进 heavy.last_run: {err[:200]}")
                    res.ok = False
                    _persist_alerts(state_file, state, res)
                    return res
                res.repacked = True
                rc, _out, err = cmd_runner("-C", str(base), "fsck", "--connectivity-only", timeout=DEFAULT_GIT_TIMEOUT)
                if rc != 0:
                    w(f"[WARN] 重型档 fsck --connectivity-only 失败, 不推进 heavy.last_run: {err[:200]}")
                    res.ok = False
                    _persist_alerts(state_file, state, res)
                    return res
                res.fsck_ok = True
                after = count_objects(base, cmd_runner)
                if not after:
                    w("[WARN] 重型档 count-objects -vH 验活失败, 不推进 heavy.last_run")
                    res.ok = False
                    _persist_alerts(state_file, state, res)
                    return res
                res.after = after
                res.heavy_ran = True
                state["heavy.last_run"] = common.iso_utc(now_dt)
                state["heavy.dup_bytes_snapshot"] = after.get("size_duplicate", 0)
                _persist_alerts(state_file, state, res)
                return res
        except (common.LockError, OSError) as exc:
            w(f"[WARN] 重型档锁冲突, 跳过本轮且不推进状态: {exc}")
            res.ok = False
            _persist_alerts(state_file, state, res)
            return res
    finally:
        lock.release()


def run_backup_guarantee(root: Path | str, *, cmd_runner=common.git_cmd) -> bool:
    """显式并入的保底: 要求已配置 backup.bankPath 且 backup.py rc=0, 绝不静默建库。"""
    base = Path(root).resolve(strict=False)
    git_dir = _git_dir(base)
    if git_dir is None:
        return False
    rc, out, _err = cmd_runner("-C", str(base), "config", "--local", "--get", "backup.bankPath")
    if rc != 0 or not out:
        return False
    backup_script = base / ".commands" / "git" / "scripts" / BACKUP_SCRIPT_NAME
    if not backup_script.is_file():
        return False
    try:
        import subprocess
        proc = subprocess.run(
            [sys.executable, str(backup_script), "--repo", str(base)],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=600,
        )
        return proc.returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--safety", action="store_true", help="回答「无参跑我是否即真动作」(冒烟安全过滤用)")
    parser.add_argument("--root", help="clone 根目录 (默认当前工作树)")
    parser.add_argument("--apply", action="store_true", help="显式全量并入: 保底 -> 只增 fetch -> 预取 -> alternates -> repack -> fsck")
    parser.add_argument("--from-sync", action="store_true", help="my-commit-flow.sync 静默挂载入口")
    parser.add_argument("--stage", choices=("pre", "post"), default="pre", help="--from-sync 的阶段")
    parser.add_argument("--backup-ok", action="store_true", help="本轮 _silent_backup() 已成功保底 (仅 pre 阶段有意义)")
    parser.add_argument("-v", "--verbose", action="store_true", help="打印明细")
    args = parser.parse_args(sys.argv[1:] if argv is None else argv)
    if args.safety:
        print("disk_dedup.py: action-without-args")
        return 0
    root = args.root
    if root is None:
        root = common.run_git("rev-parse", "--show-toplevel")
        if not root:
            print("[STOP] 当前目录不是 git 工作树, 请用 --root 显式指定 clone")
            return 1
    messages: list[str] = []
    if args.apply:
        if not run_backup_guarantee(root, cmd_runner=common.git_cmd):
            messages.append("[WARN] 保底备份未成功 (未配置 backup.bankPath 或 backup.py 失败), 拒绝并入")
            for line in messages:
                print(line, file=sys.stderr)
            return 1
        pre = run_pre_sync(root, backup_ok=True, force=True, cmd_runner=common.git_cmd,
                           warn=messages.append, verbose=args.verbose)
        post = run_post_sync(root, force=False, cmd_runner=common.git_cmd,
                             warn=messages.append, verbose=args.verbose)
        ok = pre.ok and post.ok
    elif args.from_sync:
        if args.stage == "pre":
            ok = run_pre_sync(
                root, backup_ok=(True if args.backup_ok else None), cmd_runner=common.git_cmd,
                warn=messages.append, verbose=args.verbose,
            ).ok
        else:
            ok = run_post_sync(root, cmd_runner=common.git_cmd,
                               warn=messages.append, verbose=args.verbose).ok
    else:
        parser.error("请显式给出 --apply 或 --from-sync (无参不执行真动作)")
        return 2
    if args.verbose:
        for line in messages:
            print(line, file=sys.stderr)
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
