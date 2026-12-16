"""relocate_reverse: 反向副作用边界(方案一 P1, 批次D)

本模块收敛「撤销 / 回滚 / 删链 / 清账」这一类反向副作用动作, 与 forward(正向)对称:
- 零成本回滚 rollback_links: 建链失败后按 plan 全量链接位重扫, 只删自己建的别名,
  不搬回数据、不下发 setLocation(零数据搬移, 故名「零成本」)。逐字搬自 exec
  _rollback_links, self 依赖(scope_rel / plan_files / native / alias_fs)改参数注入。
- 账守卫删链门 chain_purge: 终态 job + 其 superseded 上游链, 在 resume_pending / I1
  引用保护 / 非移交历史守卫下整链清账(journal + spec + state 条目)。逐字搬自 exec
  purge_terminal_chain, self 依赖(jobs / data_dir / unlink / persist / publish)注入。
- 删单账盘面 unlink_account_files: 先 spec 后 journal, 「已不在」按成功计(幂等)。
  逐字搬自 exec _unlink_account_files 静态方法。
- 逐条删链 remove_links: 非递归、幂等、单条失败只告警继续。逐字搬自 exec _remove_links。
- 成本先行门 cost_confirm_gate: 撤销未确认时只回三段式确认面(零动作), 确认才放行。
  逻辑来自 exec relocate_cancel 的 cost_confirmed 门 + _CANCEL_GUIDE。

高层入口(供 flow 在 P2 编排): rollback / unlink 返回 ReverseReceipt(只记动作事实,
不裁决、不写 state); 协作者显式注入。**与目标签名的差距(如实记)**: 目标是
rollback(receipt) -> Cost / unlink(scope, proofs) -> result, 但本仓不存在独立 Cost 模型,
也不存在「三证明缺一即拒」的删链门(那是 recycle_daemon 的专项能力, 不在 relocate 侧);
故不伪造 Cost / proofs, 改为返回动作事实回执 ReverseReceipt, 按现状提供成本先行判定 +
账守卫删链门 + 零成本回滚核三块, 协作者显式注入, 每块都直接调用本模块搬来的真动作。

依赖方向(硬约束): 本模块只 import 标准库 / infra / model, **不 import relocate_units /
relocate_exec / relocate_judge / relocate_forward**; 与 forward 互不 import(不变量 8)。
exec 顶部再导出下列符号(同一个函数对象), 旧调用路径与 monkeypatch 面零改动;
_remove_links / _rollback_links / _unlink_account_files / purge_terminal_chain 在 exec 内
保留薄方法壳(调用期仍从 self 解析, 实例级 monkeypatch 照常命中)。
"""
import logging
import os
from dataclasses import dataclass
from typing import Any, Callable, Iterable, List, Mapping, Optional, Tuple

from ...infra import alias_fs, relocate_journal
from .relocate_model import FORM_DIR_ALIAS, PHASE_SUPERSEDED, RelocateJob

logger = logging.getLogger("auto_qb.core.modules.relocate_mod")

# 撤销三段式确认文案(逐字搬自 exec _CANCEL_GUIDE, 成本先行门随回执下发)
_CANCEL_GUIDE = {
    "consequence":
        "数据保留在当前位置, 不会搬回: 已搬到目标位置的整份/部分数据原样留在新位置, 源位置不做恢复。",
    "halfway":
        (
            "半途撤销警示: 若撤销时 qB 仍在搬迁途中, 搬迁本身不会被中断, 半搬的数据留在新位置; "
            "撤销不碰成员的下载器路径, 缺件由下载器按成员当前位置自行补下"
            "(未完成路径改写的成员会在源位置回填), 期间该组可能短暂显示缺件/校验中, 属预期现象。"
        ),
    "manual":
        [
            "查看数据当前位置: 迁移浮窗/路径链视图显示该组当前位置, 也可在 qBittorrent 中查看该组种子的保存路径。",
            "缺件处理: 无需人工干预, 下载器按成员当前位置自动补下(位置以 qBittorrent 中该组种子的保存路径为准); "
            "长时间无动作时可在 qBittorrent 中对该组执行「强制重新校验」。",
            "残留链接排查清理: 撤销只删除本任务自己建立的链接; 如源目录仍有可疑残留, 检查其中指向新位置的链接"
            "(符号链接/硬链接), 确认没有其他种子依赖后手动删除。",
            "如需重来: 像首次一样重新发起一次整组迁移即可(会建立新的迁移任务), 无需先清理现场。",
        ],
}

__all__ = [
    "CANCEL_GUIDE",
    "ReverseReceipt",
    "chain_purge",
    "cost_confirm_gate",
    "remove_links",
    "rollback",
    "rollback_links",
    "unlink",
    "unlink_account_files",
]

# 对外暴露确认文案(exec 旧 _CANCEL_GUIDE 仍保留, 两者同源同值)
CANCEL_GUIDE = _CANCEL_GUIDE

# ---------------------------------------------------------------- 逐条删链 / 删单账盘面(逐字搬自 exec)


def remove_links(paths: Iterable[str], afs: Any = alias_fs) -> int:
    """逐条删链接(非递归, 幂等); 返回实际删除条数(逐字搬自 exec _remove_links)"""
    n = 0
    for p in list(paths or ()):
        if not p:
            continue
        try:
            if afs.alias_kind_of(p) is not None:
                afs.remove_alias(p)
                n += 1
        except Exception as e:  # noqa: BLE001 - 单条失败继续(幂等重删靠下一次对账)
            logger.warning(f"relocate | 删链接失败({p}): {e}")
    return n


def unlink_account_files(data_dir: str, job_id: str, journal_mod: Any = relocate_journal) -> bool:
    """删单账的盘面(journal + spec; 「已不在」按成功计, 幂等)(逐字搬自 exec _unlink_account_files)

    顺序钉死: 先 spec(journal 还在时 daemon 即便扫到也没有相位投影可读? 反了 ——
    daemon 扫 spec 命中后读 journal, spec 先删 = 发现面先撤, journal 短暂残留无害);
    再 journal。任一 OSError(非 FileNotFoundError)返回 False, 调用方保留账待重试。
    """
    ok = True
    for path in (journal_mod.spec_path(data_dir, job_id), journal_mod.journal_path(data_dir, job_id)):
        try:
            os.remove(path)
        except FileNotFoundError:
            continue
        except OSError as e:
            logger.warning(f"relocate | 整链清理: {path} 删除失败({e})")
            ok = False
    return ok


# ---------------------------------------------------------------- 零成本回滚(逐字搬自 exec _rollback_links)


def rollback_links(
    job: RelocateJob,
    built: Iterable[str],
    *,
    scope_rel_of: Callable[[RelocateJob], str],
    plan_files_of: Callable[[RelocateJob], tuple],
    native_of: Callable[[str, str], str],
    afs: Any = alias_fs
) -> int:
    """建链失败回滚: 按 plan 全量链接清单清理(含崩溃窗口孤儿), 不止已落账条目

    issue 26-11-08-1608: 建链与落账间崩溃窗口会在盘上留下「已建成、账上无」的孤儿
    链接, 旧实现只删 built(账面条目 + 本拍已建/已遇), 本拍没走到位的孤儿清不掉 ——
    此后每轮 ACT_REBUILD 撞 FileExistsError 直至 attempts 耗尽 rebuild_exhausted。
    这里按 plan 文件表(dir_alias 形态 = 目录别名位)重扫全量链接位: 命中链接且
    (本拍账面条目 或 恰指向本 job 目标(alias_points_to, 与建链幂等探测同一单点))
    = 我们建的, 一并删; 指向别处 = 真冲突外来链接, 保守默认不动(黄金法则 2, 不删
    别人的链接, 留给报错路径/人工)。单条失败只告警继续(残余交下一次对账), 返回
    实际删除条数。self 依赖 scope_rel / plan_files / native / alias_fs 改参数注入,
    函数体与 exec 旧实现逐字一致(零数据搬移、无 setLocation)。
    """
    plan = job.plan or {}
    if plan.get("form") == FORM_DIR_ALIAS:
        rels = [scope_rel_of(job)]
    else:
        rels = [rel for rel, _size in plan_files_of(job)]
    built_set = {p for p in (built or ()) if p}
    removed = 0
    seen = set()
    for rel in rels:
        p = native_of(job.src, rel)
        if p in seen:
            continue
        seen.add(p)
        try:
            if afs.alias_kind_of(p) is None:
                continue
            if p not in built_set and not afs.alias_points_to(p, native_of(job.dst, rel)):
                continue  # 指向别处 = 不是本 job 的链接, 不删(保守默认)
            afs.remove_alias(p)
            removed += 1
        except Exception as e:  # noqa: BLE001 - 单条失败继续(残余交下一次对账/重建)
            logger.warning(f"relocate | job {job.job_id}: 回滚删链接失败({p}): {e}")
    # 账面兜底: built 里不在 plan 清单上的条目(plan 不随生命周期变, 理论不出现)也清掉
    # —— 旧实现保证删净 built, 这里不回退该保证。
    for p in built_set - seen:
        try:
            if afs.alias_kind_of(p) is not None:
                afs.remove_alias(p)
                removed += 1
        except Exception as e:  # noqa: BLE001 - 单条失败继续
            logger.warning(f"relocate | job {job.job_id}: 回滚删链接失败({p}): {e}")
    return removed


# ---------------------------------------------------------------- 账守卫删链门(逐字搬自 exec purge_terminal_chain)


def chain_purge(
    jobs: Mapping[str, RelocateJob], job_id: str, *, data_dir: str, unlink: Callable[[str, str], bool],
    persist: Callable[[], None], publish: Callable[[], None]
) -> List[str]:
    """终态 job + 其整条上游链的清理基元(D5: 整链一个清理单元, 随新任务整链消亡)

    单活模型的清理关系: 新任务账上 plan.inherited 的 job_id 即链上游 —— 清理一个终态
    job 时, 递归沿 inherited 上溯, 全部 superseded 前任一并带走(账 + journal + spec
    三面同删; **先 spec 后 journal**: spec 是 daemon 的发现面(扫 *.spec.json), 先撤
    发现面再撤相位投影, 任一中间态都不会让 daemon 把无主账当活账改写)。

    守卫(黄金法则 2, 保守默认):
    - 头部必须存在且已是终态(在途账无清理入口, D5);
    - 头部带恢复确认挂账(resume_pending 非空)缓行 —— 挂账是「需手动恢复」的常驻提示态,
      整链删除会把挂账/resuming 登记/前端余量行一起静默带走(评审 major-2); 挂账闭合
      后可再清;
    - 上游只带走 PHASE_SUPERSEDED 前任 —— done/failed/cancelled 记录不属「随新任务
      整链消亡」的移交历史, 保留(分级保留/清空历史是 S3 面);
    - I1 引用保护(比任务口径「活任务引用不可清」更保守): 任一候选仍被**保留账**
      (不在本次候选集内的任何账, 活或终)的 plan.inherited 引用则该候选及其上游一并
      缓行 —— 终态账的移交条目同为有效引用, 强删会让引用方悬空失主; 引用它的账若
      随后被清理, 下一次调用自然补清。

    返回实际清除的 job_id 清单(含头部; 空清单 = 头部不存在/在途/被守卫缓行)。self 依赖
    jobs / data_dir / unlink / persist / publish 改参数注入, 函数体与 exec 旧实现逐字一致。
    """
    head = jobs.get(job_id)
    if head is None or not head.is_terminal:
        return []
    if head.resume_pending:
        # 挂账缓行(评审 major-2): 恢复确认账非空 = 「需手动恢复」的常驻提示态
        # (穷尽后余量挂账, resuming 派生让路查询与前端余量行都消费它)—— 整链删除
        # 会把挂账/让路面/前端余量行一起静默带走, 与 Q11「批量搬迁不得冲掉失败账」同一
        # 精神; 挂账闭合(_reconcile_resume_pending 确认/闭账)后再清自然放行。
        logger.info(f"relocate | 整链清理: job {job_id} 仍带恢复确认挂账({len(head.resume_pending)} 个成员"
                    "待恢复), 缓行不清 —— 挂账闭合后可再清")
        return []
    # 沿 inherited 上溯收集候选(头部 + 全部可达的 superseded 前任; 坏形条目跳过)
    candidates = {job_id: head}
    frontier = [head]
    while frontier:
        cur = frontier.pop()
        for entry in cur.inherited:
            uid = entry.job_id
            if not uid or uid in candidates:
                continue
            up = jobs.get(uid)
            if up is None or up.phase != PHASE_SUPERSEDED:
                continue  # 非移交历史(不存在/已是其它终态): 不属整链消亡面, 保留
            candidates[uid] = up
            frontier.append(up)
    # I1 引用保护: 被保留账引用的候选缓行; 被缓行候选自己引用的候选一并缓行(至不动点)
    # —— 缓行的账还活着, 其移交条目不能指向已删记录(悬空引用); 引用被缓行候选的候选
    # 不受牵连(它整条记录被删, 引用随记录一起消失, 不悬空)。
    blocked = set()
    for other_id, other in jobs.items():
        if other_id in candidates:
            continue
        for entry in other.inherited:
            if entry.job_id in candidates:
                blocked.add(entry.job_id)
    changed = True
    while changed:
        changed = False
        for cid, cjob in candidates.items():
            if cid not in blocked:
                continue
            for entry in cjob.inherited:
                if entry.job_id in candidates and entry.job_id not in blocked:
                    blocked.add(entry.job_id)
                    changed = True
    purged = []
    for cid, cjob in candidates.items():
        if cid in blocked:
            logger.info(f"relocate | 整链清理: job {cid} 仍被保留账引用(I1 保护), 本次缓行")
            continue
        # 证据契约(clear_journal 同款): 删除前留痕 phase/ts, 结果行删后另记
        logger.info(
            f"relocate | 整链清理: job {cid}(phase={cjob.phase}, updated_at={cjob.updated_at}) "
            "即将随链清除(账 + journal + spec)"
        )
        if not unlink(data_dir, cid):
            logger.warning(f"relocate | 整链清理: job {cid} 盘面删除失败(journal/spec), 账保留待重试")
            continue
        jobs.pop(cid, None)
        purged.append(cid)
        logger.info(f"relocate | 整链清理: job {cid} 已随链清除")
    if purged:
        persist()
        publish()
    return purged


# ---------------------------------------------------------------- 成本先行门(来自 exec relocate_cancel)


def cost_confirm_gate(cost_confirmed: bool, guide: Mapping[str, Any] = None) -> Optional[dict]:
    """成本先行门: 未确认时只回三段式确认面(零动作), 已确认返回 None 放行。

    逐字沿用 exec relocate_cancel 的 cost_confirmed 门: 未确认回执 cls=confirm /
    reasons[0].gate=cost / text=guide.consequence / guide=三段文案, 不删链接不落账;
    已确认返回 None(调用方继续真删链动作)。guide 缺省取本模块 _CANCEL_GUIDE。
    """
    guide = guide if guide is not None else _CANCEL_GUIDE
    if not cost_confirmed:
        return {
            "cls": "confirm",
            "reasons": [{
                "gate": "cost",
                "text": guide["consequence"]
            }],
            "guide": guide,
        }
    return None


# ---------------------------------------------------------------- 反向边界高层入口


@dataclass(frozen=True)
class ReverseReceipt:
    """反向动作回执(本边界出口): 只记动作事实, 不裁决、不写 state。

    action = rollback/unlink; links_removed = 零成本回滚实际删链条数;
    purged = 账守卫删链门实际清除的 job_id; confirmed = 成本门是否已放行。
    """
    action: str
    links_removed: int = 0
    purged: Tuple[str, ...] = ()
    confirmed: bool = False


def rollback(
    job: RelocateJob,
    built: Iterable[str],
    *,
    scope_rel_of: Callable[[RelocateJob], str],
    plan_files_of: Callable[[RelocateJob], tuple],
    native_of: Callable[[str, str], str],
    afs: Any = alias_fs
) -> ReverseReceipt:
    """零成本回滚高层入口(目标 rollback(receipt) -> Cost 的贴近实现)。

    差距: 无独立 Cost 模型, 返回动作事实回执 ReverseReceipt; 输入拆成 job + built,
    scope_rel/plan_files/native/alias_fs 协作者显式注入(本仓回滚强依赖实例状态与 plan)。
    零数据搬移、零 setLocation —— 只删自己建的别名, 成本即 links_removed。
    """
    removed = rollback_links(
        job, built, scope_rel_of=scope_rel_of, plan_files_of=plan_files_of, native_of=native_of, afs=afs
    )
    return ReverseReceipt(action="rollback", links_removed=removed)


def unlink(
    jobs: Mapping[str, RelocateJob],
    job_id: str,
    *,
    data_dir: str,
    unlink_files: Callable[[str, str], bool] = None,
    persist: Callable[[], None],
    publish: Callable[[], None]
) -> ReverseReceipt:
    """账守卫删链门高层入口(目标 unlink(scope, proofs) -> result 的贴近实现)。

    差距: relocate 侧无「三证明缺一即拒」门(那是 recycle_daemon 专项能力, 不在本边界),
    故不伪造 proofs 参数; 守卫用代码现实中的账守卫(resume_pending / 非移交历史 / I1 引用
    保护)。jobs / data_dir / persist / publish 协作者显式注入, unlink_files 缺省为删单账
    盘面 unlink_account_files。result 以 ReverseReceipt.purged 承载。
    """
    do_unlink = unlink_files if unlink_files is not None else unlink_account_files
    purged = chain_purge(jobs, job_id, data_dir=data_dir, unlink=do_unlink, persist=persist, publish=publish)
    return ReverseReceipt(action="unlink", purged=tuple(purged))
