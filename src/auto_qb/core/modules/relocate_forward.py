"""relocate_forward: 正向副作用边界(方案一 P1, 批次C)

本模块收敛「往磁盘加东西 / 让 qB 把字节搬到目标」的正向动作：
- setLocation **唯一端口** issue_set_location(): exec 里所有真正下发搬字节的调用
  全部改走这一处，静态扫描可证（forward 内仅此一处字面 torrents_set_location，
  exec 内零直接调用）。不造清单、不裁决 —— 清单可得性归 facts，判据归 judge。
- 建链原语 create_dir_link / create_file_link / link_points_to：逐字搬自 exec
  _build_links 的建链分支，依赖（guard / alias_fs 模块）改参数注入，行为逐字不变。
- 纯 helper native / plan_files / guard_self_link / penetration_ok / live_at_dst /
  verify_member_state / alias_live：逐字搬自 exec 对应方法，self 依赖改参数注入。
- 高层入口 apply(plan, facts, ...) -> EffectReceipt：按 stage 暴露正向动作核，
  供 flow（P2 才落地）编排；只记动作事实，不写 state、不读 qB 判定。

依赖方向（硬约束）：本模块只 import 标准库 / infra / model / facts，
**不 import relocate_units / relocate_exec / relocate_judge / relocate_reverse**；
与 reverse 互不 import（不变量 8）。exec 顶部再导出下列符号（同一个函数对象），
旧调用路径与 monkeypatch 面零改动；反向逻辑（_rollback_links / purge_terminal_chain /
_unlink_account_files / relocate_cancel / _remove_links）一律不进本模块。
"""
import logging
import os
from dataclasses import dataclass
from typing import Any, Callable, List, Mapping, Optional, Sequence, Tuple

from ...infra import alias_fs, file_access, utils
from .relocate_facts import GroupFacts
from .relocate_model import FORM_DIR_ALIAS, RelocateJob

logger = logging.getLogger("auto_qb.core.modules.relocate_mod")

# 每 tick 建链接的条数上限(逐字搬自 relocate_common._LINK_CHUNK, 单步有界口径不变)
_LINK_CHUNK = 200

__all__ = [
    "EffectReceipt",
    "apply",
    "alias_live",
    "create_dir_link",
    "create_file_link",
    "guard_self_link",
    "issue_set_location",
    "link_points_to",
    "live_at_dst",
    "native",
    "penetration_ok",
    "plan_files",
    "verify_member_state",
]

# ---------------------------------------------------------------- 纯路径/账本 helper(逐字搬自 exec)


def native(path: str, rel: str) -> str:
    """save_path + qB 相对路径(正斜杠) -> 本机路径(逐字搬自 relocate_common._native)"""
    parts = [p for p in str(rel).replace("\\", "/").split("/") if p]
    return os.path.join(path, *parts) if parts else path


def plan_files(job: RelocateJob) -> tuple:
    """job 计划里的文件表 [(相对路径, 大小)](逐字搬自 exec _plan_files)"""
    plan = job.plan or {}
    raw = plan.get("files") or []
    return tuple((str(a), int(b)) for a, b in raw)


def guard_self_link(link: str, target: str, norm: Callable[[str], str]) -> None:
    """建链位与目标是同一路径时拒绝发起(逐字搬自 exec _guard_self_link, ru._norm 改 norm 注入)"""
    if norm(link) == norm(target):
        raise RuntimeError(f"链接位与目标同路径, 拒绝自链接: {link} -> {target}")


def penetration_ok(src: str, files: Sequence[Tuple[str, int]], fa: Any, native_of: Callable[[str, str], str]) -> bool:
    """经原路径逐文件 stat 大小一致(逐字搬自 exec _penetration_ok; self 依赖改参数)"""
    for rel, size in files:
        try:
            p = native_of(src, rel)
            if fa.exists(p) is not True or int(fa.getsize(p)) != int(size):
                return False
        except Exception:  # noqa: BLE001
            return False
    return True


def live_at_dst(client: Any, records: List[Any], target: str, at_dst: Callable[..., bool]) -> bool:
    """qB 现场 save_path 已在目标(逐字搬自 exec _live_at_dst; ru.at_dst 改 at_dst 注入)"""
    try:
        infos = client.torrents_info(torrent_hashes=[r.hash for r in records]) or []
    except Exception:  # noqa: BLE001 - 现场读失败不猜到位, 回落 store 快照判定
        return False
    if not infos:
        return False
    paths: dict = {}
    for info in infos:
        h = getattr(info, "hash", None) if not isinstance(info, dict) else info.get("hash")
        sp = getattr(info, "save_path", None) if not isinstance(info, dict) else info.get("save_path")
        if h:
            paths[str(h)] = str(sp or "")
    if not paths:
        return False
    return all(at_dst(paths.get(r.hash, ""), target, fold_case=False) for r in records)


def verify_member_state(rec: Any) -> str:
    """核验未过成员状态描述(逐字搬自 exec _verify_member_state; 查表移出, rec 注入)"""
    if rec is None:
        return "已不在客户端"
    return f"save_path 仍在 {getattr(rec, 'save_path', '') or '(空)'}"


def alias_live(path: str) -> bool:
    """单条别名存活判定(逐字搬自 exec _alias_live, 静态方法体原样)"""
    if alias_fs.alias_kind_of(path) is not None:
        return True
    try:
        os.lstat(utils.add_long_path_prefix_for_win(path))
    except OSError:
        return False
    return True


# ---------------------------------------------------------------- 建链原语(逐字搬自 exec _build_links 分支)


def link_points_to(link: str, target: str, afs: Any = alias_fs) -> bool:
    """别名位已指向目标(幂等跳过探测, 逐字搬自 exec _build_links 的 alias_kind_of/points_to 合取)"""
    return afs.alias_kind_of(link) is not None and afs.alias_points_to(link, target)


def create_dir_link(link: str, target: str, kind: Optional[str], afs: Any, guard: Callable[[str, str], None]) -> None:
    """目录别名建链动作(逐字搬自 exec _build_links 目录支的 create 段; guard 注入)"""
    guard(link, target)  # 自链接拒绝必须先于真目录占位支
    if os.path.isdir(link) and not os.path.islink(link):
        if os.listdir(link):
            raise RuntimeError(f"内容根目录非空({link}), 目录别名建不出来")
        os.rmdir(link)  # qB 搬走文件后留下的空目录
    afs.create_dir_alias(link, target, kind)


def create_file_link(link: str, target: str, kind: Optional[str], afs: Any, guard: Callable[[str, str], None]) -> None:
    """逐文件链接建链动作(逐字搬自 exec _build_links 文件支的 create 段; guard 注入)"""
    guard(link, target)
    os.makedirs(os.path.dirname(link), exist_ok=True)
    afs.create_file_alias(link, target, kind)


# ---------------------------------------------------------------- setLocation 唯一端口


def issue_set_location(client: Any, hashes: Sequence[str], location: str) -> None:
    """qB 搬字节的**唯一端口**：全域所有 setLocation 下发都经此一点。

    exec 内原四处字面 client.torrents_set_location 全部改调本函数，参数逐字透传
    （torrent_hashes / location 关键字形不变），零行为变化。本函数只下发，不落账、
    不裁决、不造清单；dry-run / 幂等 / 失败回执仍由调用方按原路径处理。
    """
    client.torrents_set_location(torrent_hashes=hashes, location=location)


# ---------------------------------------------------------------- 正向边界高层入口


@dataclass(frozen=True)
class EffectReceipt:
    """正向副作用回执(本边界出口)：只记动作事实，不裁决、不写 state。

    字段按「做了什么」取，不臆造 verdict / reason_code（判据归 judge）：
    stage = move/link/penetrate；issued + hashes + location = setLocation 端口事实；
    links_created / links_skipped = 建链动作事实；penetrated = 穿透确认结果。
    """

    stage: str
    issued: bool = False
    hashes: Tuple[str, ...] = ()
    location: str = ""
    links_created: Tuple[str, ...] = ()
    links_skipped: Tuple[str, ...] = ()
    penetrated: Optional[bool] = None


def _plan_fields(plan: Any, facts: GroupFacts) -> tuple:
    """把 plan(dict 或带同名属性的账)与 facts 归一成 (form, src, dst, kind, files, scope_rel)。"""
    p: Mapping = plan if isinstance(plan, Mapping) else {}
    get = lambda key, default=None: p.get(key, getattr(plan, key, default))  # noqa: E731
    form = str(get("form") or "")
    src = str(get("src") or facts.save_path or "")
    dst = str(get("dst") or facts.target or "")
    kind = get("link_kind")
    raw = get("files") or ()
    files = tuple((str(a), int(b)) for a, b in raw)
    scope_rel = str(get("scope_rel") or "")
    return form, src, dst, kind, files, scope_rel


def apply(
    plan: Any,
    facts: GroupFacts,
    *,
    client: Any,
    stage: str = "move",
    alias_fs_mod: Any = alias_fs,
    fa: Any = None,
    norm: Optional[Callable[[str], str]] = None,
    dry_run: bool = False,
    link_pos: int = 0,
    hashes: Optional[Sequence[str]] = None
) -> EffectReceipt:
    """正向边界单一入口：按 stage 执行一次正向动作核，返回动作事实回执。

    与目标形态 apply(plan, facts) -> EffectReceipt 的差距（如实记）：本仓 exec 的正向
    动作强依赖实例状态和跨 tick 编排（相位机/落账/回滚），P2 之前没有可独立复用的
    flow；故此处按 stage 暴露正向动作核，client / alias_fs_mod / fa / norm
    等协作者显式注入。**不是空壳**：每个 stage 都直接调用本模块搬来的真动作（唯一
    端口 issue_set_location / 建链原语 / 穿透确认），可被单测逐字段对拍。不造清单、
    不裁决 —— files 来自调用方 plan，是否到位由调用方（flow/judge）决定。

    stage:
    - "move": 经唯一端口下发 setLocation（facts.mover 单成员，与 exec _start_job 同口径）；
      dry_run 时 issued=False；是否已到位由调用方判定，apply 不裁决。
    - "link": 按 plan.files 顺序建一批链接（上限 _LINK_CHUNK，逐字同 exec 建链顺序）。
    - "penetrate": 经原路径确认目标侧文件齐全。
    """
    form, src, dst, kind, files, scope_rel = _plan_fields(plan, facts)
    if stage == "move":
        hs = tuple(hashes if hashes is not None else ([facts.mover] if getattr(facts, "mover", "") else ()))
        if not hs or dry_run:
            return EffectReceipt(stage=stage, hashes=hs, location=dst)
        issue_set_location(client, list(hs), dst)  # list 形与 exec 四处调用逐字一致
        return EffectReceipt(stage=stage, issued=True, hashes=hs, location=dst)
    if stage == "link":
        created: List[str] = []
        skipped: List[str] = []
        guard = lambda l, t: guard_self_link(l, t, norm or utils.path_normalize)  # noqa: E731
        if form == FORM_DIR_ALIAS:
            link = native(src, scope_rel)
            target = native(dst, scope_rel)
            if link_points_to(link, target, alias_fs_mod):
                skipped.append(link)
            else:
                create_dir_link(link, target, kind, alias_fs_mod, guard)
                created.append(link)
        else:
            pos = int(link_pos or 0)
            for rel, _size in files[pos:pos + _LINK_CHUNK]:
                link = native(src, rel)
                target = native(dst, rel)
                if link_points_to(link, target, alias_fs_mod):
                    skipped.append(link)
                    continue
                create_file_link(link, target, kind, alias_fs_mod, guard)
                created.append(link)
        return EffectReceipt(stage=stage, links_created=tuple(created), links_skipped=tuple(skipped))
    if stage == "penetrate":
        _fa = fa if fa is not None else file_access.get_file_access()
        ok = penetration_ok(src, files, _fa, native)
        return EffectReceipt(stage=stage, penetrated=ok)
    raise ValueError(f"未知 forward stage: {stage}")
