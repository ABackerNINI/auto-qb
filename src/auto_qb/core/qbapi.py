"""qBittorrent API 统一Facade(QbApi)

所有业务代码对 qB 的调用统一经由此Facade: 写操作调用客户端后同步更新
TorrentStore 快照字段与缓存(快照一致性, 修复同 tick 内读到过期数据, 如
无种子标签清理读到旧使用数), 读操作尽量走 store 惰性缓存。方法名与
qbittorrentapi 保持一致(duck-type 兼容, 调用写法与测试断言不变);
dry_run 判定仍由调用点负责(facade 不感知); 属性 client 暴露原始客户端
(仅供数据层内部惰性缓存与测试使用)。

store 为必传参数(QbManager 恒持有数据层): "无 store 则透明透传"的可选
形态已移除, 不为测试留专用通道。

设计:
- 写方法: 调用 raw client 后同步 store(tags/category/state/限速/save_path/删除)
- 读方法: 快照内 hash 的 trackers/files 走 store 惰性缓存; 标签/分类列表走 store 缓存
- 透传: 无快照影响的调用(torrents_add/recheck/reannounce/info/piece_hashes/export/login;
  WEB UI 二轮新增的种子写操作 super_seeding/force_start/share_limits/rename/队列/auto_tmm/
  文件优先级/重命名文件(夹)均透传, 由下轮 refresh 校准; tracker 写操作额外失效记录级惰性缓存)
"""
import logging
from typing import Any, Collection, Iterable, List, Optional, Union

from qbittorrentapi import (
    Client,
    SyncMainDataDictionary,
    TorrentFilesList,
    TorrentInfoList,
    TorrentPieceInfoList,
)

from ..infra.utils import mask_tracker_entry
from ..torrents import TorrentStore
from . import curves
from .modules.relocate_units import relocating_hashes_of

logger = logging.getLogger(__name__)

HashType = Union[str, List[str]]


def anchor_mover_hashes(hashes: Collection[str], jobs: Iterable[Any]) -> List[str]:
    """给定待删 hash + 活动 job -> 需追加进删除集合的 mover hash(anchor 语义, 纯函数)

    解决的问题(计划 26-12-13-1527): 收尾窗内 qB 对成员 save_path 的旧别名执行
    deleteFiles 时, 目录 junction 能删到新位置真数据, 但文件 symlink 只删链接、
    hardlink 只减引用计数 —— 新位置那份真数据删不掉。qB 的 mover 经 setLocation
    已落在真实新位置, 对它的 hash 执行一次 deleteFiles 即删到真身。所以本函数不改
    save_path、不拼物理路径、不 unlink 任何文件(D3 明确不做「精确删 dst 树」进取案),
    只挑出「命中本次删除的活动 job 的 mover hash」交给 QbApi.torrents_delete 追加进
    实际下发集合, qB 按其当前 save_path 删真实数据。

    job 命中口径 = 本次删除 hash 与 job 成员面相交, 成员面取 ru.relocating_hashes_of
    单点(hashes ∪ resume_hashes ∪ plan.extra_members), 与删种让路/成员收缩同一份口径;
    非终态 job 才认(active_jobs() 已过滤, 这里再防一手防替身直接塞终态 job)。
    mover 已在本次 hashes 里不重复追加; 多个 job 命中按 jobs 顺序去重。
    ctx/relocate 未挂载或没有命中 job -> 空列表, 调用侧零行为差(fail-open)。
    链式再迁移: 只认**当前活跃 job 的 mover**(其 qB save_path 已是物理落点);
    终态前任 job 的 mover 与 job.dst 都不参与 —— dst 是路径不是 hash, 不裸用。
    """
    hs = set(hashes or ())
    out: List[str] = []
    for job in jobs or ():
        if getattr(job, "is_terminal", False):
            continue
        if not (relocating_hashes_of((job, )) & hs):
            continue
        mover = str(getattr(job, "mover", "") or "")
        if not mover or mover in hs or mover in out:
            continue
        out.append(mover)
    return out


class QbApi:
    """qB API Facade: 封装客户端调用 + store 快照同步

    ctx 为可选注入(QbManager 装配时传; 缺省 None 保既有测试构造形态): relocate 依赖面
    (带文件删除的 mover 锚点: 活动 job 视图 active_jobs())经它现取 —— 装配时序无关,
    调用时才解析 ctx.relocate(热重载不换 ctx, 模块句柄常在); 未挂载即零行为差。
    """
    def __init__(self, client: Optional[Client], store: TorrentStore, ctx: Any = None) -> None:
        self._client: Optional[Client] = client
        self.store: TorrentStore = store
        self.ctx: Any = ctx

    @property
    def client(self) -> Optional[Client]:
        """原始 qbittorrentapi 客户端(数据层内部惰性缓存/测试使用)"""
        return self._client

    def bind(self, client: Optional[Client], store: TorrentStore) -> None:
        """重新绑定客户端/数据层(QbManager.client setter 调用)"""
        self._client = client
        self.store = store

    @staticmethod
    def _to_list(value: Optional[Union[str, List[str]]]) -> List[str]:
        """单个字符串 -> [str], 其余原样转 list(与 qbittorrentapi 接受单值/列表一致)"""
        if value is None:
            return []
        return [value] if isinstance(value, str) else list(value)

    # ---------- 写操作: 调用 raw 后同步 store ----------

    def torrents_add_tags(
        self,
        tags: Optional[Union[str, List[str]]] = None,
        torrent_hashes: Optional[HashType] = None,
        **kwargs: Any,
    ) -> None:
        self._client.torrents_add_tags(tags=tags, torrent_hashes=torrent_hashes, **kwargs)
        self.store.update_torrent_fields(torrent_hashes, tags_add=self._to_list(tags))
        self.store.invalidate_tags()  # 新增标签定义可能未存在(全局标签列表缓存失效)

    def torrents_remove_tags(
        self,
        tags: Optional[Union[str, List[str]]] = None,
        torrent_hashes: Optional[HashType] = None,
        **kwargs: Any,
    ) -> None:
        self._client.torrents_remove_tags(tags=tags, torrent_hashes=torrent_hashes, **kwargs)
        self.store.update_torrent_fields(torrent_hashes, tags_remove=self._to_list(tags))

    def torrents_delete_tags(self, tags: Optional[Union[str, List[str]]] = None, **kwargs: Any) -> None:
        self._client.torrents_delete_tags(tags=tags, **kwargs)
        self.store.apply_tag_removal(self._to_list(tags))
        self.store.invalidate_tags()

    def torrents_create_category(self, name: Optional[str] = None, **kwargs: Any) -> None:
        self._client.torrents_create_category(name=name, **kwargs)
        self.store.invalidate_categories()

    def torrents_set_category(
        self,
        category: Optional[str] = None,
        torrent_hashes: Optional[HashType] = None,
        **kwargs: Any,
    ) -> None:
        self._client.torrents_set_category(category=category, torrent_hashes=torrent_hashes, **kwargs)
        self.store.update_torrent_fields(torrent_hashes, category=category)

    def torrents_start(self, torrent_hashes: Optional[HashType] = None, **kwargs: Any) -> None:
        self._client.torrents_start(torrent_hashes=torrent_hashes, **kwargs)
        self.store.note_own_write(torrent_hashes)

    def torrents_stop(self, torrent_hashes: Optional[HashType] = None, **kwargs: Any) -> None:
        self._client.torrents_stop(torrent_hashes=torrent_hashes, **kwargs)
        self.store.note_own_write(torrent_hashes)

    def torrents_pause(self, torrent_hashes: Optional[HashType] = None, **kwargs: Any) -> None:
        """暂停(与 torrents_stop 同为暂停轴写操作, 纯透传)

        !不回写快照(A 系 26-10-13-0540 S1: 删除原 _sync_paused_state 合成回写)。state 是
        **唯一**由 qB 同步权威驱动的字段 —— 快照语义收敛为「严格 = 最近一次同步的应用结果」；
        自有停/起与外部变更因此**源无关**: 状态变化只经下一轮真实 delta 被转移检测与状态事件
        看见(不再是「自家动作当场改写、外部变更等同步」的不对称)。

        代价(刻意): 同 tick 内 is_paused 仍为旧值 ⇒ 第二个同类动作可能重发一次请求(qB 侧
        幂等, 无功能错误, 只是重复 HTTP 与日志噪声); 需补回时见计划 §4.4 的可选件 pending_writes。

        登记 own_writes(A 系 26-10-13-0540 S2): 停/起的**意图**要登记, 供 deferral 判据 ——
        校验类决策(跳检闸门/决策链)在快照尚未回流时延迟到下一 tick, 收回 G4/G6 陈旧-放行窗口。
        """
        self._client.torrents_pause(torrent_hashes=torrent_hashes, **kwargs)
        self.store.note_own_write(torrent_hashes)

    def torrents_resume(self, torrent_hashes: Optional[HashType] = None, **kwargs: Any) -> None:
        """恢复(与 torrents_pause 对称, 纯透传; 见 torrents_pause 注)"""
        self._client.torrents_resume(torrent_hashes=torrent_hashes, **kwargs)
        self.store.note_own_write(torrent_hashes)

    def torrents_set_upload_limit(
        self,
        torrent_hashes: Optional[HashType] = None,
        limit: Optional[int] = None,
        **kwargs: Any,
    ) -> None:
        self._client.torrents_set_upload_limit(torrent_hashes=torrent_hashes, limit=limit, **kwargs)
        self.store.update_torrent_fields(torrent_hashes, up_limit=limit)

    def torrents_set_download_limit(
        self,
        torrent_hashes: Optional[HashType] = None,
        limit: Optional[int] = None,
        **kwargs: Any,
    ) -> None:
        self._client.torrents_set_download_limit(torrent_hashes=torrent_hashes, limit=limit, **kwargs)
        self.store.update_torrent_fields(torrent_hashes, dl_limit=limit)

    def torrents_set_location(
        self,
        torrent_hashes: Optional[HashType] = None,
        location: Optional[str] = None,
        **kwargs: Any,
    ) -> None:
        """移动保存路径(**不写快照**, 等 qB 上报)

        save_path 虽是「我们下发的值」, 但它同时是**分组键的输入**(`group_key_of` 的第一个分量),
        而 qB 的搬家是异步的 —— 提前改会让「组归属」在文件还没到位时就变(重归组/误扫描)。搬迁中的
        判定由 relocate 的 relocating 派生查询(`relocating_hashes()`)负责, 两条线不重叠。字段边界见 conventions/code-style.md。
        """
        self._client.torrents_set_location(torrent_hashes=torrent_hashes, location=location, **kwargs)

    def torrents_delete(
        self,
        torrent_hashes: Optional[HashType] = None,
        delete_files: bool = False,
        keep_record: bool = False,
        **kwargs: Any,
    ) -> None:
        """删除种子(普通删除: 调 qB + 立即摘快照记录)

        keep_record=True 是**跳检专用**: 跳检随后会以 skip_checking 重加同一 hash, delete+add
        常落在同一上报间隔内 —— qB 视角里种子从未离开, 增量 diff 只会给变化字段; 此时若本地
        摘了记录, apply_sync 会拿残缺 patch 新建记录(缺 name/save_path 等必填字段)。窗口内记录
        由下一轮上报原地校正, 状态一个字不写(计划 26-10-21-1857 §5)。

        D16 删种拦截已退役(计划 26-12-13-1527 D2): delete_files=True 不再有任何
        relocate 判据拦截, 整批 hash 照常发给 qB; 组外物理独立种子实测不误删(D5),
        0823 部分组「删文件必须全组」硬拒在 WebUI 入口独立生效, 不在本 facade。

        anchor 补删(计划 26-12-13-1527 D1/D3): 带文件删时, 若待删 hash 命中活动
        迁移 job 的成员面, 把该 job 的 mover hash 追加进实际下发集合(仍在快照才追加,
        已在集合不重复)—— mover 的 qB save_path 是真实新位置, 让 qB 对它执行一次
        deleteFiles 即可在 junction/symlink/hardlink 三种别名形态下都删净真数据。
        ctx/relocate 未挂载、无活动 job、无成员交集 -> 零追加, 原 hashes 照发(fail-open);
        delete_files=False 的内部流程(transfer/skip)完全不走本分支; probe 清理虽走
        delete_files=True 也会进本分支, 但探针 hash 不属任何活动 job 成员面故零追加。
        追加后快照同步一并对 mover 摘记录, 不留悬挂。

        边界(0823 已定性「纵深防御缺口, 非行为 bug」, 如实标注、不改 anchor 语义):
        anchor 是自动追加 mover(非 fail-closed「mover∈删除集合」全组核验), 命中成员即
        追加并删该 job 全组新位置数据; 0823 部分组「删文件必须全组」闸门只挂在 bulk
        (rename_fs) 端点, 单发 API 直发(single/route delete, commands_torrents.py:278)
        不经该闸门 —— 调用方若用单发端点只删部分成员, anchor 自动追加 mover 会删该 job
        全组新位置数据。正常 UI 删除走 bulk 端点, 有 0823 闸门; 单发直发绕过是既有边界,
        不在本 facade 修。
        """
        hashes = self._to_list(torrent_hashes)
        effective = torrent_hashes
        if delete_files and hashes:
            appended = False
            for mover in anchor_mover_hashes(hashes, self._anchor_jobs()):
                if self.store.get(mover) is not None:
                    hashes.append(mover)
                    appended = True
            if appended:
                effective = list(hashes)
        self._client.torrents_delete(torrent_hashes=effective, delete_files=delete_files, **kwargs)
        if keep_record:
            return
        for h in hashes:
            self.store.remove_torrent(h)

    def _anchor_jobs(self) -> tuple:
        """现取活动迁移 job(anchor 数据源): 经 ctx.relocate 派生, 装配时序无关

        ctx 未注入(既有测试构造形态)或 ctx.relocate 尚未挂载(装配序裸窗: api 先建、
        relocate 后挂 qbmanager 装配清单; 生产 ctx.relocate 无条件挂载, enabled=false
        也是挂载态, 空集来自 _jobs 空)一律空元组 —— 派生查询缺位 = 无迁移在途,
        删除按原 hashes 照发, 零行为差(fail-open)。替身未带 active_jobs 同口径。
        """
        relocate = getattr(self.ctx, "relocate", None)
        active = getattr(relocate, "active_jobs", None) if relocate is not None else None
        return tuple(active() or ()) if active is not None else ()

    # ---------- 写操作: 无快照变化(下轮 refresh 校准) ----------

    def torrents_add(self, *args: Any, **kwargs: Any) -> Union[str, dict]:
        # 上游 qbittorrent-api 返回 str | TorrentsAddedMetadata(后者为 dict 子类, 未顶层
        # 导出), 这里以诚实宽类型 Union[str, dict] 表达, 不引窄类型耦合。
        return self._client.torrents_add(*args, **kwargs)

    def torrents_recheck(self, torrent_hashes: Optional[HashType] = None, **kwargs: Any) -> None:
        return self._client.torrents_recheck(torrent_hashes=torrent_hashes, **kwargs)

    def torrents_reannounce(self, torrent_hashes: Optional[HashType] = None, **kwargs: Any) -> None:
        return self._client.torrents_reannounce(torrent_hashes=torrent_hashes, **kwargs)

    def torrents_set_super_seeding(
        self, enable: bool = False, torrent_hashes: Optional[HashType] = None, **kwargs: Any
    ) -> None:
        return self._client.torrents_set_super_seeding(enable=enable, torrent_hashes=torrent_hashes, **kwargs)

    def torrents_set_force_start(
        self, enable: bool = False, torrent_hashes: Optional[HashType] = None, **kwargs: Any
    ) -> None:
        return self._client.torrents_set_force_start(enable=enable, torrent_hashes=torrent_hashes, **kwargs)

    def torrents_set_share_limits(
        self,
        ratio_limit: Optional[float] = None,
        seeding_time_limit: Optional[int] = None,
        inactive_seeding_time_limit: Optional[int] = None,
        share_limits_mode: str = "Default",
        share_limit_action: str = "Default",
        torrent_hashes: Optional[HashType] = None,
        **kwargs: Any,
    ) -> None:
        """设置分享限制(qB torrents/setShareLimits 端点, 库内同名方法透传)

        哨兵语义(与 qbittorrent-api 文档一致, 种子快照 ratio_limit 等字段同义):
        - -2 = 使用全局分享限制默认值
        - -1 = 不限制
        - 其余正数 = 限制值(ratio_limit 为比例; seeding_time_limit/inactive_seeding_time_limit 为分钟)
        调用方须保证三个维度均为具体数值(缺失按 -2 补齐)。
        share_limits_mode: Default/MatchAny/MatchAll(库签名 Literal | None); "Default" = 跟随
        qB 全局分享限制模式(即 5.2 旧行为)。qB 5.3 起该端点把 shareLimitsMode 列为必填
        (缺失直接 400), 而库对 None 值键一律不发(requests 对 urlencoded/multipart 的 None
        值键都丢弃) —— 所以缺省用 "Default" 显式发参, 不用 None: 5.2 忽略未知参数, 无副作用。
        share_limit_action: Default/Stop/Remove/RemoveWithContent/EnableSuperSeeding(库签名
        Literal | None); "Default" = 到限后执行 qB 全局默认动作。qB 5.0(Web API 2.10.4)起该端点
        把 shareLimitAction 也列为必填(缺失直接 400, 2026-11-01 qB 5.2.3 真机实测, issue
        26-11-01-2102), 同上理由缺省显式发 "Default": 5.2 无该参数, 忽略未知参数无副作用。
        """
        return self._client.torrents_set_share_limits(
            ratio_limit=ratio_limit,
            seeding_time_limit=seeding_time_limit,
            inactive_seeding_time_limit=inactive_seeding_time_limit,
            share_limits_mode=share_limits_mode,
            share_limit_action=share_limit_action,
            torrent_hashes=torrent_hashes,
            **kwargs,
        )

    def torrents_rename(
        self, torrent_hash: Optional[str] = None, new_torrent_name: Optional[str] = None, **kwargs: Any
    ) -> None:
        """重命名种子(仅改 qB 显示名, 不动磁盘文件名); 快照 name 由下轮 sync 自然更新"""
        return self._client.torrents_rename(torrent_hash=torrent_hash, new_torrent_name=new_torrent_name, **kwargs)

    def torrents_set_auto_management(
        self, enable: bool = False, torrent_hashes: Optional[HashType] = None, **kwargs: Any
    ) -> None:
        return self._client.torrents_set_auto_management(enable=enable, torrent_hashes=torrent_hashes, **kwargs)

    # ---------- 队列调整(单种/批量同形; torrent_hashes 列表即批量) ----------

    def torrents_top_priority(self, torrent_hashes: Optional[HashType] = None, **kwargs: Any) -> None:
        return self._client.torrents_top_priority(torrent_hashes=torrent_hashes, **kwargs)

    def torrents_increase_priority(self, torrent_hashes: Optional[HashType] = None, **kwargs: Any) -> None:
        return self._client.torrents_increase_priority(torrent_hashes=torrent_hashes, **kwargs)

    def torrents_decrease_priority(self, torrent_hashes: Optional[HashType] = None, **kwargs: Any) -> None:
        return self._client.torrents_decrease_priority(torrent_hashes=torrent_hashes, **kwargs)

    def torrents_bottom_priority(self, torrent_hashes: Optional[HashType] = None, **kwargs: Any) -> None:
        return self._client.torrents_bottom_priority(torrent_hashes=torrent_hashes, **kwargs)

    # ---------- tracker/文件内容写操作 ----------

    def _invalidate_torrent_trackers(self, torrent_hash: Optional[str]) -> None:
        """tracker 写操作后失效该种子的 tracker 惰性缓存(同 tick 内后续读取拿到新值); 未知 hash 静默"""
        rec = self.store.get(torrent_hash) if torrent_hash else None
        if rec is not None:
            rec.invalidate_trackers()

    def torrents_add_trackers(
        self,
        torrent_hash: Optional[str] = None,
        urls: Optional[Union[str, List[str]]] = None,
        **kwargs: Any,
    ) -> None:
        self._client.torrents_add_trackers(torrent_hash=torrent_hash, urls=urls, **kwargs)
        self._invalidate_torrent_trackers(torrent_hash)

    def torrents_remove_trackers(
        self,
        torrent_hash: Optional[str] = None,
        urls: Optional[Union[str, List[str]]] = None,
        **kwargs: Any,
    ) -> None:
        self._client.torrents_remove_trackers(torrent_hash=torrent_hash, urls=urls, **kwargs)
        self._invalidate_torrent_trackers(torrent_hash)

    def torrents_file_priority(
        self,
        torrent_hash: Optional[str] = None,
        file_ids: Optional[Union[int, List[int]]] = None,
        priority: Optional[int] = None,
        **kwargs: Any,
    ) -> None:
        return self._client.torrents_file_priority(
            torrent_hash=torrent_hash, file_ids=file_ids, priority=priority, **kwargs
        )

    def torrents_rename_file(
        self,
        torrent_hash: Optional[str] = None,
        old_path: Optional[str] = None,
        new_path: Optional[str] = None,
        **kwargs: Any
    ) -> None:
        """重命名单文件(old_path/new_path 为 Web API v2.7+ 参数形态; qB 4.3.3+ 均支持)"""
        return self._client.torrents_rename_file(
            torrent_hash=torrent_hash, old_path=old_path, new_path=new_path, **kwargs
        )

    def torrents_rename_folder(
        self,
        torrent_hash: Optional[str] = None,
        old_path: Optional[str] = None,
        new_path: Optional[str] = None,
        **kwargs: Any
    ) -> None:
        return self._client.torrents_rename_folder(
            torrent_hash=torrent_hash, old_path=old_path, new_path=new_path, **kwargs
        )

    def torrents_edit_category(
        self, name: Optional[str] = None, save_path: Optional[str] = None, **kwargs: Any
    ) -> None:
        self._client.torrents_edit_category(name=name, save_path=save_path, **kwargs)
        self.store.invalidate_categories()

    def torrents_remove_categories(self, categories: Optional[Union[str, List[str]]] = None, **kwargs: Any) -> None:
        self._client.torrents_remove_categories(categories=categories, **kwargs)
        self.store.invalidate_categories()

    def torrents_create_tags(self, tags: Optional[Union[str, List[str]]] = None, **kwargs: Any) -> None:
        self._client.torrents_create_tags(tags=tags, **kwargs)
        self.store.invalidate_tags()

    # ---------- 读操作: 优先 store 惰性缓存 ----------

    def torrents_info(self, *args: Any, **kwargs: Any) -> TorrentInfoList:
        return self._client.torrents_info(*args, **kwargs)

    def sync_maindata(self, rid: int = 0, **kwargs: Any) -> SyncMainDataDictionary:
        """增量同步端点 /api/v2/sync/maindata: rid=0 取全量快照, 否则只回自该 rid 起的变化

        透传(无快照副作用): 快照更新由 TorrentSync 合并 + store.refresh 完成。
        """
        return self._client.sync_maindata(rid=rid, **kwargs)

    def torrents_piece_hashes(self, torrent_hash: str, **kwargs: Any) -> TorrentPieceInfoList:
        return self._client.torrents_piece_hashes(torrent_hash, **kwargs)

    def torrents_export(self, torrent_hash: str, **kwargs: Any) -> bytes:
        return self._client.torrents_export(torrent_hash, **kwargs)

    def torrents_trackers(self, torrent_hash: Optional[str], **kwargs: Any) -> List[dict]:
        torrent = self.store.get(torrent_hash)
        if torrent is not None:
            return torrent.trackers_info(self._client)
        # store 未命中直连同样过 mask(计划 26-10-07-0055 S1): 两条读路径口径一致, 原文不出 Facade
        return [mask_tracker_entry(t) for t in (self._client.torrents_trackers(torrent_hash, **kwargs) or [])]

    def torrents_trackers_fresh(self, torrent_hash: Optional[str], **kwargs: Any) -> List[dict]:
        """旁路 store 惰性缓存的 tracker 直查(脱敏同口径)

        供低频扫描路径(缺失站点扫描/CLI 导出)用: 记录级缓存只被产品自身 tracker 写操作
        失效, qB 侧(网页/外部)改 tracker 后缓存读到旧值(issue 26-11-04-0228);
        扫描低频, 每种一轮直查代价可接受, 不动主循环/tracker 重绑的缓存读路径。
        """
        return [mask_tracker_entry(t) for t in (self._client.torrents_trackers(torrent_hash, **kwargs) or [])]

    def torrents_files(self, torrent_hash: Optional[str], **kwargs: Any) -> TorrentFilesList:
        torrent = self.store.get(torrent_hash)
        if torrent is not None:
            return torrent.files(self._client)
        return self._client.torrents_files(torrent_hash, **kwargs)

    def torrents_tags(self) -> List[str]:
        """全局标签列表(读 store 缓存, 写操作时已失效重建)"""
        return list(self.store.all_tags())

    def torrents_categories(self) -> dict:
        """全部分类(读 store 缓存, 写操作时已失效重建)"""
        return dict(self.store.all_categories())

    def auth_log_in(self, **kwargs: Any) -> None:
        return self._client.auth_log_in(**kwargs)

    # ---------- 全局速度限制(qB 5.0 transfer 端点; 单位 bytes/s, 0 = 不限速) ----------

    def get_global_speed_limits(self) -> dict:
        """读取 qB 全局上传/下载速度限制; 对外以 KiB/s 返回(<=0 归一为 0 = 不限速)

        qB 5.0(Web API v2.9+ / qbittorrent-api 2026.8.x)中 app/preferences 的旧键
        upload_limit/download_limit 已失效(静默无效), 全局限速走 transfer 端点且单位
        为 bytes/s。读取 bytes/s 经 bytes_to_kib_floor(整除向下)换算为 KiB/s —— 取整
        方向单点见 curves「速度单位换算单点」段。
        """
        return {
            "upload_limit": curves.bytes_to_kib_floor(int(self._client.transfer_upload_limit())),
            "download_limit": curves.bytes_to_kib_floor(int(self._client.transfer_download_limit())),
        }

    def set_global_speed_limits(self, upload_kib: int | None = None, download_kib: int | None = None) -> None:
        """设置 qB 全局上传/下载速度限制(KiB/s); 0 = 不限速

        走 qB 5.0 transfer 端点(transfer_set_upload_limit/download_limit), 单位换算
        经 curves.kib_to_bytes(bytes/s, 0 即不限速; 旧版 app.preferences 的 -1 标记
        不再使用)。仅传非 None 的方向; 调用方先比较当前值, 有变化才调用。
        """
        if upload_kib is not None:
            self._client.transfer_set_upload_limit(limit=curves.kib_to_bytes(upload_kib))
        if download_kib is not None:
            self._client.transfer_set_download_limit(limit=curves.kib_to_bytes(download_kib))

    # ---------- 备用(替代)速度限制与模式切换(qB"乌龟"; ALT-01) ----------

    def get_alt_speed_limits(self) -> dict:
        """读取 qB 备用全局速度限制; 对外以 KiB/s 返回(<=0 归一为 0 = 不限)

        qB 5.0 的端点迁移只动了**主速度**两个键(upload/download_limit -> transfer 端点),
        备用速度 alt_dl_limit/alt_up_limit 仍在 app/preferences, 单位 bytes/s
        (换算同主速度: curves.bytes_to_kib_floor 单点)。
        """
        prefs = self._client.app_preferences() or {}

        return {
            "upload_limit": curves.bytes_to_kib_floor(prefs.get("alt_up_limit")),
            "download_limit": curves.bytes_to_kib_floor(prefs.get("alt_dl_limit")),
        }

    def set_alt_speed_limits(self, upload_kib: int | None = None, download_kib: int | None = None) -> None:
        """设置 qB 备用全局速度限制(KiB/s); 0 = 不限速

        app/setPreferences 是增量语义: 只传需要改的 alt_* 键, 其余偏好不动。
        仅传非 None 的方向; 单位换算与主速度一致(curves.kib_to_bytes 单点)。
        """
        prefs: dict = {}
        if upload_kib is not None:
            prefs["alt_up_limit"] = curves.kib_to_bytes(upload_kib)
        if download_kib is not None:
            prefs["alt_dl_limit"] = curves.kib_to_bytes(download_kib)
        if prefs:
            self._client.app_set_preferences(prefs=prefs)

    def get_speed_limits_mode(self) -> int:
        """当前速度模式: 0 = 主速度 / 1 = 备用速度(transfer/speedLimitsMode)"""
        return int(self._client.transfer_speed_limits_mode())

    def toggle_speed_limits_mode(self) -> None:
        """在主/备速度模式间切换(transfer/toggleSpeedLimitsMode; 切换后状态随主轮询回读)"""
        self._client.transfer_toggle_speed_limits_mode()
