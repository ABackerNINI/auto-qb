"""hygiene-tool: clone-local 白名单自动清理与同卷只读 tool-cache 硬链去重 (步骤 2 机制层)。

用法:
    python hygiene_tool.py [--root PATH] [--dry-run] [--upgrade] [--verbose]

默认作用于当前 clone 工作树; 白名单清理默认执行 (无需 --apply)。
--dry-run 只作手动排查档, 不写任何文件; --upgrade 显式走「更新缓存 -> 重建链接 -> 校验哈希」。
--apply 显式触发全量并入事务 (disk_dedup.py: 保底 -> 只增 fetch -> 预取 -> alternates -> repack -> fsck)。
state_file = <clone>/.git/auto-qb-maintenance-state.json, 临时文件 + 原子替换写入, 冲突不推进档位。
"""
from __future__ import annotations

import argparse
import datetime as _dt
import importlib.util
import sys
from dataclasses import dataclass, field
from pathlib import Path

_SPEC = importlib.util.spec_from_file_location("autobq_bank_common", Path(__file__).with_name("bank_common.py"))
common = importlib.util.module_from_spec(_SPEC)
sys.modules[_SPEC.name] = common  # dataclasses + postponed annotations 需模块已登记
_SPEC.loader.exec_module(common)


@dataclass
class HygieneResult:
    ok: bool = True
    dry_run: bool = False
    light_throttled: bool = False
    state_written: bool = False
    state_lock_conflict: bool = False
    bank: common.BankInfo | None = None
    alternates_rel: str = ""
    cleanup: common.CleanupResult = field(default_factory=common.CleanupResult)
    tools: common.ToolCacheResult = field(default_factory=common.ToolCacheResult)
    warnings: list[str] = field(default_factory=list)


def run_hygiene(
    root: Path | str,
    dry_run: bool = False,
    now: _dt.datetime | None = None,
    active_process_check=common.active_test_processes,
    lock_timeout: float = 0.5,
    upgrade: bool = False,
    warn=print,
    verbose: bool = False,
) -> HygieneResult:
    """执行当前 clone 的轻量档: 白名单清理 + 发现守卫 + alternates 校验 + 工具硬链缓存。"""
    res = HygieneResult(dry_run=dry_run)
    base = Path(root).resolve(strict=False)
    git_dir = base / ".git"
    if not git_dir.is_dir() or not (git_dir / "objects").is_dir():
        res.warnings.append(f"[STOP] 不是独立 clone (.git 目录缺失): {base}")
        warn(res.warnings[-1])
        res.ok = False
        return res

    now_dt = now or common.utc_now()
    state_file = common.state_path_for(git_dir)
    if dry_run:
        state_lock = None
    else:
        state_lock = common.state_lock_for(git_dir, timeout=lock_timeout)
        try:
            state_lock.acquire()
        except (common.LockError, OSError) as exc:
            res.state_lock_conflict = True
            res.ok = False
            res.warnings.append(f"[WARN] state_file 锁冲突, 跳过本档且不推进状态: {exc}")
            warn(res.warnings[-1])
            return res

    try:
        # 读-改-写整体在 state_lock 临界区内, 避免并发读取旧档并丢失 alerts.count
        state, corrupt = common.load_state(state_file)
        if corrupt and verbose:
            res.warnings.append(f"[WARN] state_file 损坏, 按未命中幂等重算: {state_file}")
            warn(res.warnings[-1])
        throttled = common.light_throttled(state, now_dt)
        res.light_throttled = throttled
        if not throttled:
            res.cleanup = common.cleanup_whitelist(
                base, dry_run=dry_run, now=now_dt, active_process_check=active_process_check
            )
            res.warnings.extend(res.cleanup.warnings)
            for line in res.cleanup.warnings:
                warn(line)
            if res.cleanup.skipped_processes:
                # 活跃进程避让: 告警不中断, 不推进 light.last_run
                state["alerts.count"] = common.safe_alerts_count(state) + len(res.warnings)
                if not dry_run and state_lock is not None:
                    common.write_state(state_file, state)
                    res.state_written = True
                return res
        elif verbose:
            # 节流提示属于 verbose 明细, 不计入 alerts.count
            warn("[hygiene-tool] light 档 24h 内命中节流, 跳过清理与硬链哈希检查")

        discovery = common.discover_bank(base, backup_bank_path=common.read_local_backup_bank_path(base))
        bank = discovery.bank
        res.bank = bank
        if bank is None:
            msg = "[WARN] 未发现通过全部身份守卫的中立裸库, 独立工作并跳过 alternates 与硬链"
            if verbose and discovery.rejections:
                msg += " (" + "; ".join(discovery.rejections[:3]) + ")"
            res.warnings.append(msg)
            warn(msg)
        else:
            # 轻量档只做 alternates 只读校验; 写 alternates 与 repack/fsck 事务归 disk_dedup
            expected_rel = common.alternates_relative(git_dir / "objects", bank.objects_dir)
            if expected_rel and expected_rel in common.read_alternates(git_dir / "objects"):
                res.alternates_rel = expected_rel
            if (upgrade or not throttled) and not dry_run:
                # 显式 --upgrade 绕过 24h 节流, 但不推进 light.last_run 以外的节流状态
                res.tools = common.promote_or_link_tools(
                    base, bank.tool_cache_dir, lock_timeout=lock_timeout, upgrade=upgrade
                )
                res.warnings.extend(res.tools.warnings)
                for line in res.tools.warnings:
                    warn(line)
                if not res.tools.ok:
                    # 缓存锁冲突/哈希不符/只读冲突: 告警并报失败, 不推进 state_file
                    res.ok = False
                    return res

        state["alerts.count"] = common.safe_alerts_count(state) + len(res.warnings)
        if not throttled and not dry_run:
            state["light.last_run"] = common.iso_utc(now_dt)
        # 节流 no-op 且无真实告警需计数时不重写 state_file; 显式升级不推进档位状态
        should_write_state = (
            not dry_run
            and state_lock is not None
            and not (throttled and upgrade)
            and not (throttled and not res.warnings)
        )
        if should_write_state:
            common.write_state(state_file, state)
            res.state_written = True
        return res
    finally:
        if state_lock is not None:
            state_lock.release()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--safety", action="store_true", help="回答「无参跑我是否即真动作」(冒烟安全过滤用)")
    parser.add_argument("--root", help="clone 根目录 (默认当前工作树)")
    parser.add_argument("--dry-run", action="store_true", help="手动排查档: 只报告, 不写任何文件")
    parser.add_argument("--upgrade", action="store_true", help="显式升级工具缓存: 更新缓存 -> 重建链接 -> 校验哈希")
    parser.add_argument("--apply", action="store_true", help="显式全量并入 (保底 -> 只增 fetch -> 预取 -> alternates -> repack -> fsck)")
    parser.add_argument("-v", "--verbose", action="store_true", help="打印明细")
    args = parser.parse_args(sys.argv[1:] if argv is None else argv)
    if args.safety:
        print("hygiene_tool.py: action-without-args")
        return 0
    if args.apply:
        if args.dry_run:
            # --apply 会真写 alternates/repack/state, 与 --dry-run「不写任何文件」互斥
            print("[STOP] --apply 与 --dry-run 互斥, 拒绝执行任何写动作", file=sys.stderr)
            return 1
        # 先并后新: 全量并入挂在本命令的 --apply 子动作上, 不另注册命令 id
        spec = importlib.util.spec_from_file_location("autobq_disk_dedup", Path(__file__).with_name("disk_dedup.py"))
        dedup = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = dedup
        spec.loader.exec_module(dedup)
        return dedup.main(["--apply"] + (["--root", args.root] if args.root else []) +
                          (["-v"] if args.verbose else []))
    root = args.root
    if root is None:
        root = common.run_git("rev-parse", "--show-toplevel")
        if not root:
            print("[STOP] 当前目录不是 git 工作树, 请用 --root 显式指定 clone")
            return 1
    res = run_hygiene(
        root,
        dry_run=args.dry_run,
        upgrade=args.upgrade,
        active_process_check=common.active_test_processes,  # CLI 直跑用真实进程检测; 测试注入假接缝
        verbose=args.verbose,
    )
    if args.verbose:
        print(
            f"[hygiene-tool] cleaned_dirs={len(res.cleanup.removed_dirs)} "
            f"cleaned_files={len(res.cleanup.removed_files)} "
            f"tools_linked={len(res.tools.linked)} tools_promoted={len(res.tools.promoted)} "
            f"bank={'yes' if res.bank else 'no'} throttled={res.light_throttled}"
        )
    return 0 if res.ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
