"""bank-init: 每卷一次在中立根建主线镜像裸库与只读工具缓存 (计划 26-12-23-2004 步骤 1)。

用法:
    python bank_init.py --root <VOL>:/.../.shared [--source-url <URL>] [--verbose]

固定约定: <root>/auto-qb.git + <root>/tool-cache/ + <root>/DO-NOT-DELETE.md。
身份落盘: gc.pruneExpire=never / autobq.bank=true / autobq.bankId=<不可变 UUID>
          / remote.origin.url=https://gitee.com/ABacker/auto-qb.git。
重复执行零副作用; 绝不 prune / repack -ad / 写全局 config / 写指针文件。
"""
from __future__ import annotations

import argparse
import contextlib
import importlib.util
import sys
import uuid
from dataclasses import dataclass
from pathlib import Path

_SPEC = importlib.util.spec_from_file_location("autobq_bank_common", Path(__file__).with_name("bank_common.py"))
common = importlib.util.module_from_spec(_SPEC)
sys.modules[_SPEC.name] = common  # dataclasses + postponed annotations 需模块已登记
_SPEC.loader.exec_module(common)


@dataclass
class InitResult:
    ok: bool
    no_op: bool = False
    bank: Path | None = None
    warnings: list[str] = None  # type: ignore[assignment]

    def __post_init__(self):
        if self.warnings is None:
            self.warnings = []


def init_bank(
    root: Path | str,
    source_url: str = common.GITEE_MAIN_URL,
    warn=print,
    verbose: bool = False,
    git_runner=common.run_git,
    cwd: Path | None = None,
) -> InitResult:
    """在中立根建 / 校验 bank; 重复执行零副作用, 失败不 pretend 成功。"""
    res = InitResult(ok=False)
    try:
        neutral = Path(root).resolve(strict=False)
    except (OSError, ValueError) as exc:
        res.warnings.append(f"[STOP] 无效中立根: {exc}")
        warn(res.warnings[-1])
        return res
    if neutral.name != common.SHARED_DIR_NAME:
        res.warnings.append(f"[STOP] 中立根目录名必须为 {common.SHARED_DIR_NAME} (固定发现约定): {neutral}")
        warn(res.warnings[-1])
        return res

    # 不落在任何当前 clone 工作树内, 也不与 backup.bankPath 重合
    here = Path(cwd or Path.cwd()).resolve(strict=False)
    toplevel = common.run_git("-C", str(here), "rev-parse", "--show-toplevel")
    if toplevel and common.is_within(neutral, toplevel):
        res.warnings.append(f"[STOP] 中立根不得位于当前 clone 工作树内: {neutral}")
        warn(res.warnings[-1])
        return res
    raw_backup = common.read_local_backup_bank_path(toplevel) if toplevel else ""
    backup_path = common.resolve_backup_bank_path(toplevel or here, raw_backup) if raw_backup else None
    if backup_path is not None and (
        common.is_within(neutral, backup_path) or common.is_within(backup_path, neutral)
    ):
        res.warnings.append(f"[STOP] 中立根不得与 backup.bankPath 重合: {neutral}")
        warn(res.warnings[-1])
        return res
    if (neutral / ".git").exists():
        res.warnings.append(f"[STOP] 中立根不得是 git 工作树: {neutral}")
        warn(res.warnings[-1])
        return res

    bank = neutral / common.BANK_REPO_NAME
    tool_cache = neutral / common.TOOL_CACHE_NAME
    doc = neutral / common.DO_NOT_DELETE_NAME
    expected_doc = common.do_not_delete_text(neutral)

    if bank.exists():
        # 幂等: 已通过全部身份守卫 + 同级 tool-cache + 禁删说明齐全 -> 零副作用
        vol = common.volume_key
        info, why = common._check_identity(bank, toplevel or here, raw_backup or None, vol)
        if info is None:
            res.warnings.append(f"[STOP] 已有裸库未通过身份守卫, 拒绝覆盖/改写: {why}")
            warn(res.warnings[-1])
            return res
        if not tool_cache.is_dir() or not common.is_do_not_delete_ok(doc):
            res.warnings.append(f"[STOP] 中立根缺少 tool-cache 或合规禁删说明, 拒绝改写: {neutral}")
            warn(res.warnings[-1])
            return res
        res.ok, res.no_op, res.bank = True, True, bank
        if verbose:
            warn(f"[bank-init] no-op (已就绪): {bank}")
        return res

    try:
        neutral.mkdir(parents=True, exist_ok=True)
        tool_cache.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        res.warnings.append(f"[STOP] 创建中立根失败: {exc}")
        warn(res.warnings[-1])
        return res

    def _fail(msg: str) -> InitResult:
        """失败告警并清除本次新克隆的半成品裸库 (不动已有文件)。"""
        res.warnings.append(msg)
        warn(res.warnings[-1])
        if bank.exists():
            with contextlib.suppress(OSError):
                common._force_rmtree(bank)
        return res

    clone_out = git_runner("clone", "--mirror", source_url, str(bank))
    if not bank.is_dir() or not (bank / "HEAD").is_file():
        return _fail(f"[STOP] git clone --mirror 失败: {clone_out}")

    bank_id = str(uuid.uuid4())
    for key, value in (
        ("gc.pruneExpire", "never"),
        ("autobq.bank", "true"),
        ("autobq.bankId", bank_id),
        ("remote.origin.url", common.GITEE_MAIN_URL),
    ):
        git_runner("--git-dir", str(bank), "config", key, value)
        if common.git_config_get(bank, key) != value:
            return _fail(f"[STOP] 落盘身份配置失败: {key}")

    try:
        doc.write_text(expected_doc, encoding="utf-8", newline="\n")
    except OSError as exc:
        return _fail(f"[STOP] 写入禁删说明失败: {exc}")

    info, why = common._check_identity(bank, toplevel or here, backup_path or None, common.volume_key)
    if info is None:
        return _fail(f"[STOP] 新建裸库未通过身份守卫: {why}")
    res.ok, res.bank = True, bank
    if verbose:
        warn(f"[bank-init] 已建中立根 {neutral} bankId={info.bank_id}")
    return res


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--safety", action="store_true", help="回答「无参跑我是否即真动作」(冒烟安全过滤用)")
    parser.add_argument("--root", help="显式中立根路径 (固定约定目录名 .shared, 不在任何 clone 工作树内)")
    parser.add_argument("--source-url", default=common.GITEE_MAIN_URL, help="初次镜像克隆来源 (remote.origin.url 恒为 Gitee 主线)")
    parser.add_argument("-v", "--verbose", action="store_true", help="打印明细")
    args = parser.parse_args(sys.argv[1:] if argv is None else argv)
    if args.safety:
        # 无参只打印用法, 不建库 -> 冒烟安全过滤可放行 --help
        print("bank_init.py: read-only-default (requires --root)")
        return 0
    if not args.root:
        parser.error("--root 必填: 显式给出本卷中立根路径 (固定约定目录名 .shared)")
    res = init_bank(args.root, source_url=args.source_url, verbose=args.verbose)
    return 0 if res.ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
