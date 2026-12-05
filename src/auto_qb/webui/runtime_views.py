"""WebUIRuntime 拆分: 视图发布 / 增量归约 / 搜索索引与错误原因推进。

move-only 自 runtime.py 切出(计划 26-11-02-2342 §07 R5), 未改语义; 由根 runtime.py 组合进 WebUIRuntime。
"""
from typing import List, Optional

from .runtime_common import _DELTA_VIEWS, _cancel_delta_buckets, _new_delta_buckets


def _new_delta_summary() -> dict:
    """本代字段级做差结果(S4a): 四个 upsert 桶是 {行键: {字段名: 新值}}, 四个 removed 桶是键集。

    组桶内部键为内存元组(与 _delta_pending 同键空间), 发载荷时才换短号; 值只在构建期
    临时持有, 落进时间线的只有字段名集(R1)。
    """
    buckets = ("torrent", "group", "show", "singles")
    return {"upsert": {b: {} for b in buckets}, "removed": {b: set() for b in buckets}, "unrecognized_changed": False}


def _summary_has_net_change(summary: dict) -> bool:
    """S4c 无净变化判据: 四桶 upsert 字段补丁全空 + 四桶 removed 全空 + 未识别列表未变。

    只认字段级做差结果, 不认「曾置脏/曾有重建理由」—— 非展示字段变化换代后重建出的行
    与旧行逐字段相等, 本代零发布(不升版本、不推 ver、不落时间线、不换数组对象)。
    """
    if summary.get("unrecognized_changed"):
        return True
    for bucket in ("torrent", "group", "show", "singles"):
        if summary["upsert"].get(bucket) or summary["removed"].get(bucket):
            return True
    return False


class ViewsMixin:
    def _drain_delta_locked(self, store) -> None:
        """把 store 本轮增量推导成脏行键并入 _delta_pending(**持 view_lock**, 主循环线程)

        映射口径(plan S2/S9b): flat/singles 行键 = hash 直用 -> torrent 桶; 组行键 =
        store.member_to_key -> group 桶(成员字段变化会改组行聚合值); 剧行键 =
        _show_member_keys(S8 剧键映射)-> show 桶。数据源 = S1 属性快照
        (last_added/last_removed) + delta_fields(变化字段集, added 不在其中) +
        group_key_migrations(组键迁移待办: 旧键不在 groups -> removed, 在 -> upsert)。

        组行 removed 键推导: 先查 member_to_key 后消费 removed 清单 —— 查得到: 组仍在 ->
        组行内容变了(upsert), 组已解散 -> 组行消失(removed); 查不到(组键已随
        _leave_group/解散清除) -> 登记 row_key_unresolvable 仅作**全量重建**信号,
        时间线仍记字段级补丁(S4a/D19: full 降级阶梯退役)。

        show 桶推导(plan S9b): 成员离开/成员字段变化都会改剧行聚合值(频次/季级 gaps/
        状态归并全是剧内聚合) -> 该剧键整行重建。removed 成员的**旧**剧键须在映射清理
        **前**捕获(S8 清理在后); added/delta_fields 涉及 hash 的**新**剧键在 S8 映射更新
        **后**现算 —— 两个方向都进 upsert(重建候选), 全删剧转 removed 由局部重聚合
        _build_show_row 回 None 定行止(S8 口径「候选允许过宽, 重聚合按当前库态定行止」)。
        名称解析不出剧键的 hash 不在映射 -> 无剧行, 不推导。

        同一临界区顺带更新剧键等价映射(plan S8): S1 added/delta_fields 涉及的 hash 现算
        新剧键, 键变化记迁移候选 —— 详见 _update_show_member_keys_locked。
        """
        added = store.last_added
        removed = store.last_removed
        delta_fields = store.delta_fields
        # 组键迁移待办(P7): _leave_group/_assign_to_group 登记的旧/新键 —— 组键**更换**
        # (save_path 变化或武装重归组)。S4a 起不再本代 full: 登记只作全量重建信号,
        # 重建后由 _merge_rows 逐字段做差得到旧键 removed + 新键整行补丁, 无孤儿行。
        if store.group_key_migrations:
            self._pending_full_reasons.add("group_key_migration")
            store.group_key_migrations = set()
        # 排空幂等门(S1, plan 26-12-05-0050 §03 line 183 / §04 S1): 只加在由 S1「最近一轮」
        # 快照推导脏行键的那一段 —— group_key_migrations 的读取/消费在上面, 不受门约束。
        # 生产上快照只由 store._apply 换代覆盖(每轮新建 last_added/last_removed/delta_fields
        # 对象); 任务线 flush 无新应用轮时读到的还是上一轮**同一批对象**, 再排一次就会把
        # 上一轮的未变化行并入下一代重发(§02 排空回放实验)。按**对象身份**判定换代而非内容
        # 相等 —— 不同轮可能字段名集相同而值不同, 内容判据会漏排真变化。
        if (
            added is self._drained_snapshot[0] and removed is self._drained_snapshot[1] and
            delta_fields is self._drained_snapshot[2]
        ):
            return
        self._drained_snapshot = (added, removed, delta_fields)
        if not added and not removed and not delta_fields:
            return
        upsert = self._delta_pending["upsert"]
        rem = self._delta_pending["removed"]
        t_up, g_up = upsert["torrent"], upsert["group"]
        t_rm, g_rm = rem["torrent"], rem["group"]
        s_up = upsert["show"]
        member_to_key = store.member_to_key
        groups = store.groups
        show_keys = self._show_member_keys
        unresolvable = False
        for h in added:
            t_up.add(h)
            key = member_to_key.get(h)
            if key is not None:
                g_up.add(key)
        for h in delta_fields:
            t_up.add(h)
            key = member_to_key.get(h)
            if key is not None:
                g_up.add(key)
        for h in removed:
            t_rm.add(h)
            key = member_to_key.get(h)
            if key is not None:
                # 组仍在 -> 行内容变了(upsert); 组已解散 -> 行已消失(removed)
                (g_up if key in groups else g_rm).add(key)
            else:
                unresolvable = True
            # 旧剧键在映射清理前捕获: 成员离开 -> 该剧行内容必然变化(重建候选)
            sk = show_keys.get(h)
            if sk is not None:
                s_up.add(sk)
        if unresolvable:
            self._pending_full_reasons.add("row_key_unresolvable")
        self._update_show_member_keys_locked(store, added, delta_fields, removed)
        # 新剧键现算(S8 映射更新后): added/delta_fields 涉及 hash 的落点剧键
        for h in added:
            sk = show_keys.get(h)
            if sk is not None:
                s_up.add(sk)
        for h in delta_fields:
            sk = show_keys.get(h)
            if sk is not None:
                s_up.add(sk)

    def _update_show_member_keys_locked(self, store, added, delta_fields, removed) -> None:
        """剧键等价映射更新(plan S8, **持 view_lock**): S1 added/delta_fields 涉及的 hash
        现算新剧键并登记; 旧键存在且不同 -> 记「旧剧行 removed + 新剧行 upsert」迁移候选
        (S9 消费的暂存, 本步不进时间线 show 桶); removed 清理映射条目 —— 映射与 store
        状态同步。

        剧键口径 = tvshows.parse_release(rec.name).key, 出处 views._build_shows_view 现算
        点(views.py, 「parsed = tvshows.parse_release(rec.name)」行)—— 口径以现码为准;
        refine_with_files 不改 key(tvshows.py replace 字段集仅 kind/season/ep,
        后增 season_inferred 留痕位), 故文件兑底不影响剧键, 无需复刻索引兑底。局部导入同 views 同款(核心域入口按需取)。

        解析不出剧键的 hash 不登记; 已登记 hash 改名进未识别区 -> 清条目, 候选只记旧键
        一侧(新剧行不存在)。暂存只供 S9 推导脏剧键: 候选允许「过宽」—— 名称可解析但暂居
        未识别区(如季包待文件兑底)的 hash 也按 parse 键登记, 其迁移候选的旧键行可能实际
        未含该成员, S9 重聚合按当前库态定行止; 决不允许「过窄」—— 凡剧键变化的成员迁移必
        产出旧+新两侧候选。同拍增删同 hash 以删除为准(登记在先、清理在后, 与 store.by_hash
        终态一致)。
        """
        from ..core import tvshows  # 局部导入同 views._build_shows_view 同款

        mapping = self._show_member_keys
        staged = self._pending_show_migrations
        by_hash = store.by_hash

        def _register(h: str) -> None:
            rec = by_hash.get(h)  # 已删 hash(同拍增删/删除残值)现算不出键: 走清除分支
            new_key = tvshows.parse_release(rec.name).key if rec is not None else ""
            old_key = mapping.get(h)
            if old_key is not None and new_key != old_key:
                # 成员迁移(正确性边界 1): 旧剧行失去该成员 -> 旧键 removed 候选; 新名解析
                # 出剧键 -> 新剧行获得该成员 -> 新键 upsert 候选
                staged["removed"].add(old_key)
                if new_key:
                    staged["upsert"].add(new_key)
            if new_key:
                mapping[h] = new_key
            else:
                mapping.pop(h, None)

        for h in added:
            _register(h)
        for h in delta_fields:
            _register(h)
        for h in removed:
            mapping.pop(h, None)

    def _backfill_show_member_keys_locked(self, store) -> None:
        """剧键映射重启回填(plan S8, **持 view_lock**): 映射为空时全库现算登记, 全量路径
        调用(「首拍全量时回填」)。

        重启后映射空且客户端本就窗外 full(R10) —— 回填无旧键可比, 纯登记不产生迁移候选。
        非空即跳过: 运行期映射由排空段增量维护, 全库扫描只在重启后首代发生一次(全量路径
        可能因降级源反复走, 幂等)。by_hash 快照迭代同 _build_shows_view 读侧口径(发布可能
        经 Web 线程 ensure_state 触发, 主循环侧 apply 并发改库的窗口内不裸迭代)。
        """
        if self._show_member_keys:
            return
        from ..core import tvshows

        parse = tvshows.parse_release
        for h, rec in tuple(store.by_hash.items()):
            key = parse(rec.name).key
            if key:
                self._show_member_keys[h] = key

    def _merge_pending_error_hashes_locked(self) -> None:
        """错误原因预取的行级脏并入累积器(**持 view_lock**, plan S2 补)

        refresh_tracker_health 改写 tracker_error_msg / tracker_health_msg 的受影响 hash 进
        torrent 桶; 组键经 member_to_key 一并进 group 桶(与 store 增量推导同口径)。
        P-02 二期(hash 引用式)后组行不再内嵌成员 error_reason / site_alert, 该组键映射
        退化为保守冗余的整行 upsert —— 口径保留不动(成员明细随 torrent 桶行回传, 组行
        内容不变亦无害; 收紧与否属 C2 条件面)。S6 起调用点在 _publish_locked 的分叉判定前(键集须在
        构建**前**定型) —— 分叉判定需要完整键集, fold 落代段不再重跑。
        """
        error_hashes = self._pending_error_hashes
        if not error_hashes:
            return
        member_to_key = self._host.store.member_to_key
        error_upsert = self._delta_pending["upsert"]
        for h in error_hashes:
            error_upsert["torrent"].add(h)
            key = member_to_key.get(h)
            if key is not None:
                error_upsert["group"].add(key)
        error_hashes.clear()

    def _merge_pending_show_migrations_locked(self) -> None:
        """剧键迁移候选并入累积器(plan S8/S9b, **持 view_lock**)

        S8 暂存的迁移候选在键集定型段并入 show 桶(与 _merge_pending_error_hashes_locked
        同款生命周期: 并入后清空, 调用点在 _publish_locked 的分叉判定前 —— 分叉判定需要
        完整键集)。并入目标两侧统一为 **upsert**(重建候选): 暂存口径「候选允许过宽,
        重聚合按当前库态定行止」—— 旧剧键行可能仍有其余成员(须重建为减员后的内容),
        全删剧由局部重聚合 _build_show_row 回 None 转 removed; 由此「决不允许过窄」
        (凡剧键变化的成员迁移必被重算)由两侧候选都参与重建保证。
        """
        staged = self._pending_show_migrations
        if not staged["upsert"] and not staged["removed"]:
            return
        show_up = self._delta_pending["upsert"]["show"]
        show_up |= staged["upsert"]
        show_up |= staged["removed"]
        staged["upsert"].clear()
        staged["removed"].clear()

    def _fold_delta_pending_locked(self, summary: dict) -> None:
        """把本代构建期逐字段做差的结果落进时间线并清空累积器(**持 view_lock**)

        S4a/D2: summary 的 upsert 桶为 {行键: {字段名: 新值}} (组桶内部键为元组), removed
        桶为键集; 只把**字段名集**写进时间线, 值留在当前已发布行里回放(R1)。full 恒 False
        —— 全量降级阶梯退役(D19), 首个/窗外/未来 rid 才由 ensure_state 回全量(D17)。
        """
        entry = {
            "ver": self.group_view_ver,
            "full": False,
            "upsert":
                {
                    bucket: {
                        k: set(fields)
                        for k, fields in values.items()
                    }
                    for bucket, values in summary["upsert"].items()
                },
            "removed": {
                bucket: set(keys)
                for bucket, keys in summary["removed"].items()
            },
            "unrecognized_changed": bool(summary.get("unrecognized_changed")),
        }
        self._pending_full_reasons.clear()  # 全量重建信号随落代消费(不再产生 full 代)
        self._delta_pending = _new_delta_buckets()
        self._delta_timeline.append(entry)

    def flush_views(self, force: bool = False, site_provisional: bool = False) -> None:
        """消费视图脏标记并在 Web 活跃时惰性重建(同步线 / 任务线各自调用一次)

        每拍次序(plan 26-10-07-0414 S2): 1.先排空 store 增量为脏行键并入 `_delta_pending`
        —— **先于**"已取走"门控, 门控跳拍的键集累积进下一代不丢(R4); 2.消费 view_changed
        置脏(keyed 判定须联合 `rounds_applied` 前进, 防「最近一轮」快照残值误判, 见下);
        3.HR 判定新鲜度波次置脏; 4.门控通过才 `rebuild_views()`。落代在 `_publish_locked`:
        跨拍累积折叠进 `_delta_timeline` —— **只存键不存值**, 行内容回放时从当前已发布视图
        现取(R1); 四视图 + 版本号在同一 `view_lock` 临界区内发布(「四视图同轮发布」硬约束,
        模块 docstring), 主循环与 Web 线程的 ensure_* 兜底都只经这一条发布路径 —— 单一写
        线程假设不破, 也不引入第二把锁(R12)。

        `force=True` 表示"本轮有命令改了种子状态", 必须**绕过**下面的"已取走"门控 ——
        用户操作后真值要在几十毫秒内进快照, 不能因为上一版还没被取走就跳过。

        `site_provisional=True` 仅启动首轮提前发布基础代为 True(plan 26-11-23-1339 S1),
        透传到 `_publish_locked` 置本代标记; Web 线程 ensure_* 兜底发布不传 = False, 防串味。
        """
        # beat 活信号(plan 26-12-06-0531 S1/D3): 每拍入口先广播当前版本号, 证明主循环
        # 生产端还活着 —— 与 SSE 生成器线程发的 `: keepalive` 注释帧分工不同: keepalive
        # 在主循环卡死时照发(且是注释帧、JS 看不到), 不能当活证据; 前端据此判推送新鲜度。
        self.notify("beat", {"ver": self.group_view_ver})
        host = self._host
        # 增量排空(plan S2): 每拍(无论门控是否放行)先把 store 本轮增量推导成脏行键并入
        # _delta_pending —— 门控跳拍的键集累积进下一代不丢(R4)。排空段持 view_lock: 落代
        # 折叠在 _publish_locked(可能经 Web 线程 ensure_state 触发)的同一临界区, 同锁才无
        # 并发折叠/累积竞态(R12, 不引入新锁)。last_added/last_removed 只读不排空(下轮
        # _apply 覆盖, S1「最近一轮」语义), 同拍两次 flush 重复并入同键集 —— 集合语义幂等。
        rounds_now = host.store.rounds_applied
        with self.view_lock:
            self._drain_delta_locked(host.store)
        # 本拍 store 是否提供行级键: last_added/last_removed/delta_fields 是「最近一轮」快照
        # (不排空、下轮 _apply 覆盖), 无新应用轮时是残值, 不得当作本拍键源 —— 故须同时要求
        # 本拍确有新的 _apply 轮(rounds_applied 前进)。命令自写(update_torrent_fields)/
        # reset_runtime/标签定义删除这类纯命令源不跑 _apply, 只置 view_changed。
        keyed = rounds_now != self._drained_sync_rounds and bool(
            host.store.last_added or host.store.last_removed or host.store.delta_fields
        )
        self._drained_sync_rounds = rounds_now
        # store 的视图变化标记是 consume 语义(读后复位), 两条线各取一次即可完整覆盖。
        # 组键迁移待办(P7): 排空段已把它转成 full 理由(见 _drain_delta_locked), 但纯重键轮
        # 可能不伴随 view_changed(无视图字段变化) —— 理由在就必须触发一次重建, 否则孤儿行
        # 要等到下一次任意变更轮才被 full 清掉(静库下可无限期滞留)。
        if host.store.consume_view_changed() or self._pending_full_reasons:
            if keyed:
                self.mark_dirty()
            else:
                # R11: 视图须重建但行键不可推导的纯命令源 -> 本代标 full(保守正确优先)。
                # 否则落代为「空键集且 full=False」, 增量归约回空 delta, delta 客户端漏变更
                # (S3 观察缺口; S5 镜子 test_unkeyed_command_source_yields_full 钉住)。
                # store 驱动的常规轮不受影响: _apply 置 view_changed 必伴随三者之一的键。
                self.mark_dirty(full=True, reason="unkeyed_command_source")
        # HR 判定新鲜度: revision 与重建基线不等即置脏(基线在 _publish_locked 随重建前移,
        # 故只在 revision 真变的那一拍置一次, 无循环置脏 —— 收口靠基线前移, 发布侧**没有**
        # 内容指纹去重, 每次重建必增版本号必推 ver; 旧注释「按内容指纹去重」系与
        # hr/worker.py 的事件推送去重张冠李戴, 报告 26-10-07-0054 §06 指出, S10 修正)。
        # HR 派生字段无法归约为行级脏 -> 兼登记 full 降级理由(R11)。
        hr = getattr(host, "hr", None)
        if hr is not None and self._hr_rev_at_build != hr.revision:
            self.mark_dirty(full=True, reason="hr_revision")
        # 临时态结算(plan 26-11-23-1339 缺口修复): 已发布代仍是 site_provisional 临时态
        # (提前发布的基础代), 而本拍不是提前发布(site_provisional=False)时, 必须补一次
        # full 重建把行翻 False 并按真 conf 重算告警 —— 否则纯未配库/无 group_key_migrations
        # 时无 view_changed 无迁移, 临时态与空告警滞留, no_site_conf 永不出现。
        # 用行字段作判据(不新增共享状态); mark_dirty(full=True) 的 reason 留到本次
        # rebuild 的 _publish_locked fold 段消费, 本代标 full 清累积键; 翻 False 后判据自灭,
        # 幂等不每拍多发。
        if not site_provisional and any(r.get("site_provisional") for r in self.flat_view):
            self.mark_dirty(full=True, reason="provisional_completion")
        web_active = self.is_active()
        # 「上一版有没有人取走」门控(P-03 S10 裁决: 保留, 全口径见 pending_ver 字段声明):
        # 服务端节拍与客户端节拍各自独立定档, 大库下服务端生产的中间版本可能无人消费。
        # 让"生产"等一等"消费" —— 增量下跳拍的成本已降为一次键集追加(R4), 保留无害。
        # 消费动态实测口径(issue 26-09-19-2122): SSE 主路径上客户端每版必拉(ver 推送后
        # 去抖即取), 欠账恒即刻清 —— 门控在主路径上等效失效, 重建次数由消费率决定;
        # 保护对象只剩轮询兜底路径(SSE 断线/不支持时退回定档轮询, 节拍错配动态原样回归)。
        # 历史提交的「省 50%」是主循环单列口径, 总重建次数并未下降。
        unconsumed = self.pending_ver is not None
        if self.group_view_dirty and web_active and (force or not unconsumed):
            self.rebuild_views(site_provisional=site_provisional)

    def advance_error_reasons(self) -> None:
        """任务线: tracker 健康取数(错误原因 + 站点健康, 仅 Web 活跃时发 tracker 请求)"""
        if self.is_active():
            self._host.refresh_tracker_health()

    def advance_search_index(self) -> None:
        """任务线末尾: 搜索索引限流推进(仅 Web 活跃时), 关闭网页后不发多余的文件 API"""
        if self.search_index_dirty and self.is_active():
            self._host.build_search_index()

    # ------------------------------------------------------------------ 视图发布 / 读取

    def rebuild_views(self, site_provisional: bool = False) -> None:
        """重建全部视图快照并自增版本号 —— **唯一**的重建入口(主循环侧)"""
        with self.view_lock:
            self._publish_locked(site_provisional=site_provisional)

    def _publish_locked(self, site_provisional: bool = False) -> None:
        """重建四视图并发布 —— **调用方必须持有 view_lock**

        与 rebuild_views 分离, 使"判脏 → 重建 → 读取"能在**同一个临界区**内一次完成
        (见 ensure_view); 若拆成"加锁重建 / 释放 / 再加锁读", 中间仍可能被另一线程插入
        一次重建, 读到的四份视图依旧不属于同一轮。

        S6/S9b 分叉(plan 26-10-07-0414): 本代无 full 降级理由且有净键可归约 -> 局部重聚合
        (_publish_partial_locked, 未脏行对象引用原样保留; S9b 起 show 视图按脏剧键整行
        重建); full 理由/HR 波次/无键 -> 走原全量路径(四视图整体重建, 行为与 S6 之前逐字段
        一致)。应急回退(不 revert): 分叉判定恒为假(把下面的 if 条件整个换成 False)即回
        纯全量 —— 单行改动。

        发布口径(S10 回写, 与实现一致): 时间线只在本方法末尾落代(_fold_delta_pending_locked)
        —— 条目**只存脏行键不存值**(R1), 归约回放时行内容从当前已发布视图现取; 局部重聚合
        分支同样在本临界区内把四份数组**整体一次性替换**(「四视图同轮发布」硬约束不破,
        模块 docstring), 发布唯一入口就是本方法(主循环 / Web 线程 ensure_* 兜底共用同一把
        view_lock) —— 单一写线程假设不破, 无第二把锁(R12)。

        S4c(plan 26-12-05-0050 §04 / D9): 两条构建路径只回报差分与新数组, 数组提交统一在
        本方法; 局部路径差分全空且无增删时早退 —— 不升版本、不推 ver、不落时间线、旧数组
        对象原样保留, 置脏/累积键照常消费清空, HR 基线前移(不脏死)。full 理由代照常落代。
        """
        host = self._host
        # 本代站点临时态标记(plan 26-11-23-1339 S1): 临界区内写到宿主, 供构建期
        # (_member_view 单点, 全量/局部两路径)读取 —— 单写线程 + view_lock 内读写,
        # 不引入新锁/全局开关。Web 线程 ensure_* 兜底发布不传 = False, 不串味。
        host._site_provisional_generation = site_provisional
        # ---- 本代键集定型(原属 _fold_delta_pending_locked 的前置段前移到构建前, S6) ----
        # 错误原因暂存并入: 分叉判定需要完整键集, 该源比 store 增量键集(排空在 flush_views
        # 开头)更及时, 并入点仍在 view_lock 临界区内(R12 不变)。
        self._merge_pending_error_hashes_locked()
        # 剧键迁移候选并入(plan S9b): S8 暂存的旧/新剧键统一作重建候选, 生命周期同上
        self._merge_pending_show_migrations_locked()
        # 交叉键集基线检查前移: 直接从 store 现算(与构建期 note_cross_keys 同源同值),
        # 增删即登记全量重建(旧 R11 理由只决定重建范围, 不再产生 full 代)。
        cross_keys = host._cross_keys_snapshot()
        if self._cross_keys_prev is not None and cross_keys != self._cross_keys_prev:
            self._pending_full_reasons.add("cross_group")
        self.note_cross_keys(cross_keys)  # 局部路径不经 _build_group_view, 基线在此统一前移
        # R5 交叉抵消前移: 分叉判据是抵消后的净键集(fold 落代段重跑一遍, 幂等)
        _cancel_delta_buckets(self._delta_pending)
        upsert = self._delta_pending["upsert"]
        removed = self._delta_pending["removed"]
        # 未识别折叠面变化(old R11): 仍登记为**全量重建**信号(无键源只能靠全量做差发现),
        # 但本代时间线不再是 full: D22 把整份未识别列表随增量带上。
        if upsert["torrent"] or removed["torrent"]:
            from ..core import tvshows as _tvshows

            _store = host.store
            index = self.search_index or {}
            old_unrec = set(self.shows_view["unrecognized"])
            unrec_changed = False
            for h in upsert["torrent"]:
                rec = _store.by_hash.get(h)
                if rec is None:
                    continue
                _, parsed, _ = host._parse_show_member(rec, (index.get(h) or {}).get("files"))
                if (parsed.kind == _tvshows.KIND_UNKNOWN or not parsed.key) != (h in old_unrec):
                    unrec_changed = True
                    break
            if not unrec_changed:
                unrec_changed = any(h in old_unrec for h in removed["torrent"])
            if unrec_changed:
                self._pending_full_reasons.add("show_unrecognized")
        # HR 波次判定(flush_views 同款): ensure_state 触发的发布不经 flush 的判定点,
        # 局部重聚合只刷新脏行的 HR 派生字段, 波次未捕获会让未脏行的 HR 字段永久陈旧。
        hr = getattr(host, "hr", None)
        hr_wave = hr is not None and hr.revision != self._hr_rev_at_build
        if hr_wave:
            self._pending_full_reasons.add("hr_revision")
        has_keys = bool(
            upsert["torrent"] or upsert["group"] or upsert["show"] or removed["torrent"] or removed["group"] or
            removed["show"]
        )
        partial = not self._pending_full_reasons and not hr_wave and has_keys
        old_unrecognized = list(self.shows_view["unrecognized"])
        if partial:
            summary, new_views = self._publish_partial_locked(upsert, removed, cross_keys)
        else:
            summary, new_views = self._publish_full_diff_locked()
        summary["unrecognized_changed"] = new_views["shows"]["unrecognized"] != old_unrecognized
        # S4c(plan 26-12-05-0050 §04 / D9): 重建后差分全空且无增删 -> 零发布 —— 不升版本、
        # 不推 ver、不落时间线代、不替换四视图数组。两构建函数只回差分与新数组, 不在这里
        # 之前赋值, 故无需「先替换再回退」。置脏与累积键按本轮消费清空; 重建理由在 partial
        # 分支必为空, 仍一并 clear 保不变量; HR 基线按正常发布同口径前移, 防波次脏死。
        # pending_ver 刻意不写: 上一版未取走仍保持门控, 已取走则保持 None。
        # 只在局部路径早退: full 理由(无键命令源/HR 波次/重键/未识别折叠等)意味着本代仍需
        # 一次全量重建来消费理由并前移基线, 不因空差分跳过(否则理由滞留 -> 脏死)。
        if partial and not _summary_has_net_change(summary):
            # 反查索引由 store.groups 现算, 与视图差分无关(组态可能已变而组行未变), 照常刷新
            self._refresh_group_short_index_locked(host.store)
            self.group_view_dirty = False
            self._pending_full_reasons.clear()
            self._delta_pending = _new_delta_buckets()
            if hr is None:
                self._hr_rev_at_build = None
            elif not partial or hr.revision == self._hr_rev_at_build:
                self._hr_rev_at_build = hr.revision
            return
        # 提交四视图: 同一临界区整体一次性替换四份数组(「四视图同轮发布」硬约束不破,
        # 模块 docstring); 提交点从两条构建路径上收到本方法一处, 不增第二把锁(R12)。
        self.group_view = new_views["group"]
        self.singles_view = new_views["singles"]
        self.flat_view = new_views["flat"]
        self.shows_view = new_views["shows"]
        # 发布时建行索引: 归约 O(1) 取行, 不随请求数放大(S4a)
        self._rebuild_row_index_locked()
        # 组级入口反查索引与本代视图同一临界区、同源 store.groups 现算(S2)
        self._refresh_group_short_index_locked(host.store)
        self.group_view_ver += 1
        self.group_view_dirty = False
        # 记下"这一版还没被任何 /api/state 请求取走" —— 主循环据此不再生产下一版(节拍对齐;
        # P-03 S10 裁决: 门控保留, 全口径见 pending_ver 字段声明处)
        self.pending_ver = self.group_view_ver
        # 字段级时间线落代: 每次发布恰一条, full 恒 False(降级阶梯退役 D19)
        self._fold_delta_pending_locked(summary)
        # 事件驱动(P2): 新版本**主动推**信号(只推版本号, 绝不推数据 —— 3000 种子一轮
        # 全量要 63ms 序列化+网络+解析, 频繁推会把主线程打满)。前端据此触发一次 refresh。
        self.notify("ver", {"ver": self.group_view_ver})
        # 重建完成记 HR 判定新鲜度基线: 经 manager 现取 + 判空 —— 无 HR 运行时(测试桩/
        # 未装配)记 None, 比对端同样跳过, 不得在重建路径抛 AttributeError。
        # 全量路径基线恒前移(revision 已随全量重建落地, 不前移会让 flush 的波次判定
        # 每拍置脏 -> 无限 full 循环); 局部重聚合路径基线**只在 revision 仍等于旧基线时**
        # 前移(值不变即无操作): 若构建期间波次又动了(跨线程登记竞态), 保留旧基线让下一拍
        # flush 的波次判定补一次 full —— 否则基线前移会吞掉波次, 未脏行的 HR 字段永久陈旧。
        if hr is None:
            self._hr_rev_at_build = None
        elif not partial or hr.revision == self._hr_rev_at_build:
            self._hr_rev_at_build = hr.revision

    def _rebuild_row_index_locked(self) -> None:
        """四桶行键 -> 当前已发布行对象, 每次发布重建; 归约按代回放时 O(1) 取值。"""
        self._row_index = {
            "torrents": {
                r["hash"]: r
                for r in self.flat_view
            },
            "singles": {
                r["hash"]: r
                for r in self.singles_view
            },
            "groups": {
                r["key"]: r
                for r in self.group_view
            },
            "shows": {
                r["key"]: r
                for r in self.shows_view["list"]
            },
        }

    def _publish_full_diff_locked(self) -> dict:
        """全量重建 + 逐行做差(S4a): 未脏行引用原样保留, 每个变化字段进 summary。

        局部重聚合与全量重建共用 _merge_rows 单点 —— 差别只在 rebuilt 的键集范围:
        这里 rebuilt 是四视图全量重建结果, 因此无行键的变更源(config_reload / HR /
        重键 / 未识别折叠 / 搬迁等)也一定能被差分捕获(D19)。
        """
        host = self._host
        store = host.store
        from ..infra import utils as _utils

        old_flat, old_singles = self.flat_view, self.singles_view
        old_groups, old_shows = self.group_view, self.shows_view
        # 短号 -> 内存组键: 当前组态为主, 上一代索引兜住「本代刚解散的组」的 removed 换算
        short_to_key = {_utils.group_key_fingerprint(k): k for k in tuple(store.groups)}
        prev_index = dict(self._group_short_index or {})

        new_flat = host._build_flat_view()
        new_singles = host._build_singles_view()
        new_groups = host._build_group_view()
        new_shows = host._build_shows_view()
        self._backfill_show_member_keys_locked(store)
        self.speed_totals = host._build_speed_totals()

        summary = _new_delta_summary()
        rebuilt_flat = {r["hash"]: r for r in new_flat}
        rebuilt_singles = {r["hash"]: r for r in new_singles}
        rebuilt_groups = {r["key"]: r for r in new_groups}
        rebuilt_shows = {r["key"]: r for r in new_shows["list"]}
        rm_flat = {r["hash"] for r in old_flat} - set(rebuilt_flat)
        rm_singles = {r["hash"] for r in old_singles} - set(rebuilt_singles)
        rm_group_short = {r["key"] for r in old_groups} - set(rebuilt_groups)
        rm_show = {r["key"] for r in old_shows["list"]} - set(rebuilt_shows)

        flat_view = self._merge_rows(old_flat, "hash", rebuilt_flat, rm_flat, patches=summary["upsert"]["torrent"])
        singles_view = self._merge_rows(
            old_singles, "hash", rebuilt_singles, rm_singles, patches=summary["upsert"]["singles"]
        )
        group_view = self._merge_rows(
            old_groups, "key", rebuilt_groups, rm_group_short, patches=summary["upsert"]["group"]
        )
        shows_list = self._merge_rows(
            old_shows["list"], "key", rebuilt_shows, rm_show, patches=summary["upsert"]["show"]
        )
        shows_view = {"list": shows_list, "unrecognized": new_shows["unrecognized"]}
        # 组桶内部键换回元组(时间线与 _delta_pending 同键空间); 已解散的组用上一代索引兜
        key_of = lambda short: short_to_key.get(short) or prev_index.get(short, short)
        summary["upsert"]["group"] = {key_of(k): patch for k, patch in summary["upsert"]["group"].items()}
        summary["removed"].update(
            {
                "torrent": rm_flat,
                "singles": rm_singles,
                "group": {key_of(k)
                          for k in rm_group_short},
                "show": rm_show,
            }
        )
        # S4c: 数组不在此处发布 —— 交给 _publish_locked 在差分后统一提交, 无净变化即早退。
        return summary, {
            "flat": flat_view,
            "singles": singles_view,
            "group": group_view,
            "shows": shows_view,
        }

    def _refresh_group_short_index_locked(self, store) -> None:
        """短号 -> 内存组键元组反查索引; 每次发布在 view_lock 内由 store.groups 键现算

        五处组级入口共用本索引: 短号只走边界换算, 查不到一律 404(分组已变更需刷新),
        不接受任意路径或旧编码串。整体替换 dict, Web 线程只读旧引用即可。
        """
        from ..infra import utils as _utils

        self._group_short_index = {_utils.group_key_fingerprint(k): k for k in tuple(store.groups)}

    def refresh_group_short_index(self) -> None:
        """显式全量重建索引(测试桩/初始化用; 生产由 _publish_locked 每次发布调用)

        !解析路径**不得**调本方法(F1): 它是 O(groups) 且持 view_lock 的全量重建,
        只能由发布代或测试显式驱动, 不能由未知短号触发。
        """
        with self.view_lock:
            self._refresh_group_short_index_locked(self._host.store)

    def resolve_group_key(self, short: str):
        """短号反查元组; 索引随发布代构建, miss 直接 None, 命中再核对当前 store.groups

        F1(认证后 DoS 根修): 旧实现 miss 即持 view_lock 全量遍历 store.groups 重建索引,
        /api/torrents/bulk keys[] 塞大量合法格式但不存在的短号 -> O(keys x groups) 并争
        发布锁。索引改由组态变更驱动(仅 _publish_locked 每次发布重建一次); 这里只读一次
        dict 取键, miss 立即返回 None 交 group_key_param 报 404 —— 单次解析 O(1), 不持锁、
        不重建, 无负缓存需求(无全表开销可缓存)。

        F2(陈旧命中): 组重键/解散且本拍未发布时索引可能仍指向旧元组; 命中后按当前
        store.groups 做成员判定(原子 dict membership, Web 线程只读), 失效同样返回 None
        -> 404, 不让入口 200 入队、执行期才报组不存在。
        """
        key = self._group_short_index.get(short)
        if key is None or key not in self._host.store.groups:
            return None
        return key

    @staticmethod
    def _merge_rows(old_view: List[dict],
                    key_field: str,
                    rebuilt: dict,
                    removed: set,
                    patches: dict = None) -> List[dict]:
        """四视图共用的合并 + 逐字段做差单点(S4a/D2): 新旧行逐字段比对, 变化字段进 patches。

        契约:
        - removed 键的行直接从视图剔除(与全量构建不产已删行/空组行/已删剧行对齐);
        - rebuilt 命中且逐字段相等 -> **沿用旧对象**(引用稳定, 前端 WeakMap 记忆化不抖);
          有字段变化才换新对象, 并把 {key_field: 键, 字段名: 新值} 记进 patches;
        - 新增行 -> 整行补丁(全字段), 追加在尾部(前端排序不依赖数组顺序);
        - patches=None 时只做合并(兼容旧直调守阵), 不付做差成本。

        补丁语义「出现即赋值」(D4): 旧行有而新行没有的字段记 None(赋值 null, 不删除键)。
        key_field 与 rebuilt/removed/patches 必须同一键空间(组段传短号, 调用方随后换算)。
        """
        out: List[dict] = []
        for old in old_view:
            k = old[key_field]
            if k in removed:
                continue
            new = rebuilt.pop(k, None)
            if new is None:
                out.append(old)
                continue
            if new == old:
                out.append(old)
                continue
            out.append(new)
            if patches is not None:
                patch = {}
                for field, value in new.items():
                    if field != key_field and old.get(field) != value:
                        patch[field] = value
                for field in old:
                    if field != key_field and field not in new:
                        patch[field] = None
                patches[k] = patch
        for k, new in rebuilt.items():  # 残余 = 新增行
            out.append(new)
            if patches is not None:
                patches[k] = {field: value for field, value in new.items() if field != key_field}
        return out

    def _publish_partial_locked(self, upsert: dict, removed: dict, cross_keys: set) -> dict:
        """局部重聚合(plan S6/S9b): 仅对本代 upsert/removed 行键重跑构建 —— **调用方必须持有 view_lock**

        不变量(plan S6/S9b 核心):
        - 未脏行**对象引用原样保留**(同一 dict), 脏行必然新对象 —— 引用稳定只对未脏行承诺,
          前端 S7 按行对象身份的 WeakMap 记忆化依赖这一点;
        - 「四视图同轮发布」硬约束(模块 docstring)不破: 数组仍整体一次性替换, 行对象按
          未脏/脏区别复用/新建, 不在调用点分批建;
        - 四段(groups/singles/flat/shows)的合并骨架同一单点 `_merge_rows` —— 行对象复用/
          替换/剔除/追加的口径只此一份, 改合并语义(如 removed 处理)不再四处同步;
        - 组行 members 为 **hash 引用数组**随组行整行重建(P-02 二期 hash 引用式口径, 计划
          26-11-11-0630 §03; 成员明细由 torrent 桶平铺行承载, VIEW_ARRAYS 两视图连带
          torrents 供前端 memberByHash 索引还原); singles/flat 脏行按 hash 逐行
          重建(便宜); removed 键直接从视图剔除(与全量构建不产已删行/空组行对齐); 组行
          重建为空且旧行在视图 -> 组键转 removed 剔除(S6 补, 与 show 分支同口径), 旧行本
          不在视图则仅撤候选不产噪音;
        - show 行(S9b): 脏剧键经 _show_member_keys 反查成员集 -> 逐成员 _parse_show_member
          重解析 -> _build_show_row 重调出**整行** upsert(R8; 剧名频次/季级 gaps/集行状态
          归并全随整行重算, 正确性边界 2-4 落位); 重算成员为空(全删/迁移旧键清空)-> 行
          消失转 removed(对齐 _build_group_row 空组口径);
        - 脏行重算必须与全量重跑该行逐字段一致(S6/S9b 单测钉住; S5 镜子兜整体等价)。
        """
        host = self._host
        store = host.store
        from ..infra import utils as _utils

        summary = _new_delta_summary()
        enc_to_key = {_utils.group_key_fingerprint(k): k for k in upsert["group"]}

        # ---- groups: 脏组键整行重建(members=hash 引用数组随行, P-02 二期), 未脏组行复用, removed 组键剔除 ----
        rebuilt: dict = {}
        old_group_keys = {r["key"] for r in self.group_view}
        for k in list(upsert["group"]):  # 快照迭代: 重建为空的行止转换写回原集合(fold 读同一对象)
            members = store.groups.get(k) or ()
            # 单步 get(issue 26-11-07-0536): 「in 判定 + 下标取值」两步之间主循环可并发
            # pop/remove_torrent 或 _apply 换代回绑 by_hash(均不持 view_lock), 两步形态
            # KeyError 使请求 500 —— 单步取值后判 None, 与本函数 singles/flat/shows 段同款
            recs = [rec for rec in (store.by_hash.get(h) for h in members) if rec is not None]
            row = host._build_group_row(k, recs, cross_keys)
            enc = _utils.group_key_fingerprint(k)
            if row is not None:
                rebuilt[enc] = row
            elif enc in old_group_keys:
                # 重建为空且旧行在视图(组条目未清理且成员全灭的桩态等)-> 旧行消失: 键转
                # removed 剔除, 与全量构建「不产空组行」产物对齐(show 分支同款口径, S6 补)。
                # !R5 抵消发生在 _publish_locked 键集定型段(本函数之前), fold 落代段对不
                # 交集幂等重跑 —— 此处 upsert -> removed 的挪动不会被回抵消。
                upsert["group"].discard(k)
                removed["group"].add(k)
            # else: 旧行本不在视图 -> 键**原样保留**在 upsert(S2 排空契约: 组键推导结果
            # 逐字进时间线, 桩态下首代即此形态); 行不存在由归约的缺行防御性 full 兜住,
            # 客户端不可能持有该行(行退出视图必有 removed 记录), 无残留面。
        enc_rm = {_utils.group_key_fingerprint(k) for k in removed["group"]}  # 含上面转入的键
        # 合并骨架 + 逐字段做差走四段共用单点(见 _merge_rows): 未变组行同一 dict 原样保留
        group_patches: dict = {}
        group_view = self._merge_rows(self.group_view, "key", rebuilt, enc_rm, patches=group_patches)
        summary["upsert"]["group"] = {enc_to_key.get(k, k): patch for k, patch in group_patches.items()}
        summary["removed"]["group"] = set(removed["group"])

        # ---- singles: torrent 桶脏行中未归组的按 hash 逐行重建(_member_view 口径) ----
        # 归组判定与 _build_singles_view 同款(groups 值并集, 不用 member_to_key —— 与
        # 全量构建的分类口径严格一致)
        grouped = set()
        for members in tuple(store.groups.values()):
            grouped.update(members)
        new_singles: dict = {}
        for h in upsert["torrent"]:
            if h not in grouped:
                rec = store.by_hash.get(h)
                if rec is not None:
                    new_singles[h] = host._member_view(rec)
        # 合并骨架 + 逐字段做差走四段共用单点(见 _merge_rows): 新落地 singles 追加在尾部
        singles_patches: dict = {}
        singles_view = self._merge_rows(
            self.singles_view, "hash", new_singles, removed["torrent"], patches=singles_patches
        )
        summary["upsert"]["singles"] = singles_patches
        old_singles_hashes = {r["hash"] for r in self.singles_view}
        summary["removed"]["singles"] = set(removed["torrent"]) & old_singles_hashes

        # ---- flat: torrent 桶脏行按 hash 逐行重建(_seed_view 口径) ----
        new_flat: dict = {}
        for h in upsert["torrent"]:
            rec = store.by_hash.get(h)
            if rec is not None:
                new_flat[h] = host._seed_view(rec)
        # 合并骨架 + 逐字段做差走四段共用单点(见 _merge_rows): 新增种子行追加在尾部
        flat_patches: dict = {}
        flat_view = self._merge_rows(self.flat_view, "hash", new_flat, removed["torrent"], patches=flat_patches)
        summary["upsert"]["torrent"] = flat_patches
        summary["removed"]["torrent"] = set(removed["torrent"])

        # ---- shows: 脏剧键整行重建(plan S9b), 未脏剧行复用, 全删剧转 removed 剔除 ----
        show_up = upsert["show"]
        show_rm = removed["show"]
        new_shows: dict = {}
        old_show_keys = {r["key"] for r in self.shows_view["list"]}
        if show_up:
            from ..core import tvshows

            index = self.search_index or {}
            by_hash = store.by_hash
            # 成员集反查(plan S9: 脏剧键经 _show_member_keys 取该剧成员 hash 集): 单次扫描
            # 只收脏剧键的成员 —— 映射规模 = 名称可解析的种子数, dict 扫描远廉于全库
            # parse_release(S9 的收益点)。映射口径比全量分类「宽一档」(S8: 名称可解析但
            # 暂居未识别区/待兑底的 hash 也登记) -> 成员逐个过 _parse_show_member 重分类,
            # 现分类未识别的(KIND_UNKNOWN, 如电影)剔除出剧行 —— 与全量分类产物对齐。
            want = set(show_up)
            members_by_key: dict = {}
            for h, k in self._show_member_keys.items():
                if k in want and h in by_hash:
                    members_by_key.setdefault(k, []).append(h)
            parse_member = host._parse_show_member
            build_row = host._build_show_row
            pending: List[str] = []
            for k in list(show_up):  # 快照迭代: 行止转换要写回原集合(fold 读同一对象)
                members = []
                for h in members_by_key.get(k) or ():
                    rec = by_hash.get(h)
                    if rec is None:  # 映射残值防御(理论不可达: 映射随删除清理)
                        continue
                    rec, parsed, is_pending = parse_member(rec, (index.get(h) or {}).get("files"))
                    if is_pending:
                        pending.append(h)  # 可兑底而索引未覆盖(全量同款: 未识别形态也计)
                    if parsed.kind == tvshows.KIND_UNKNOWN or not parsed.key:
                        continue  # 未识别折叠区不进剧行(全量分类同口径, 折叠面由检测器兜)
                    members.append((rec, parsed))
                row = build_row(k, members)
                if row is not None:
                    new_shows[k] = row
                elif k in old_show_keys:
                    # 剧已无(可分类)成员(全删/迁移旧键清空): 行消失 -> 转 removed
                    # (对齐 _build_group_row 空组口径; 改动进本代时间线条目)
                    show_up.discard(k)
                    show_rm.add(k)
                else:
                    # 从未有过剧行(纯未识别键等): 仅撤重建候选, 不产生 removed 噪音。
                    # !与 group 分支的「键保留 upsert」不同(S2 排空契约钉住): 剧键推导
                    # 源自 S8 过宽映射, 幻影键是常态形态(未识别种子每次抖动都推导出键),
                    # 留在 upsert 会令 show 视图归约频繁缺行防御 full —— 撤下才保增量率。
                    show_up.discard(k)
            # 文件兑底接线(与 _build_shows_view 同款): 脏成员中可被兑底而索引未覆盖 -> 登记
            # pending 并按需投递构建命令。False 归位转换刻意不在局部路径判定: 非脏成员的
            # pending 状态此处不可见, 误归位会丢「索引建成 -> 整季重解析」的重建触发
            # (归位拍由索引推进的 _trigger_shows_rebuild_if_pending 或下一个全量代兜住)
            pending = [h for h in pending if h not in index]
            if pending:
                self.mark_shows_pending(True)
                if self.search_index_dirty or self.search_index is None:
                    self.post_command("build_search_index")
        # 合并骨架 + 逐字段做差走四段共用单点(见 _merge_rows): 新剧行追加在尾部
        show_patches: dict = {}
        shows_list = self._merge_rows(self.shows_view["list"], "key", new_shows, show_rm, patches=show_patches)
        summary["upsert"]["show"] = show_patches
        summary["removed"]["show"] = set(show_rm)
        # 未识别折叠面原样保留: 折叠面变化登记为全量重建信号, 由 _publish_locked 比较前后
        # 列表后写进本代 unrecognized_changed, 增量载荷随 delta.unrecognized 整份带回(D22)
        shows_view = {"list": shows_list, "unrecognized": self.shows_view["unrecognized"]}

        # ---- 数组整体一次性替换的唯一提交点在 _publish_locked(硬约束); speed_totals 无行键可归约, 仍现算 ----
        self.speed_totals = host._build_speed_totals()
        # S4c: 数组不在此处发布 —— 交给 _publish_locked 在差分后统一提交, 无净变化即早退。
        return summary, {
            "flat": flat_view,
            "singles": singles_view,
            "group": group_view,
            "shows": shows_view,
        }

    def ensure_view(self) -> List[dict]:
        """WEB 线程调用: 确保分组视图最新——过期则立即重建(Web 请求触发), 否则返回当前引用

        与主循环惰性组装配合; 全程持锁保证"判脏 → 重建 → 读取"不被另一线程的重建插入。
        """
        with self.view_lock:
            if self.group_view_dirty:
                self._publish_locked()
            # 本请求观察到了当前版本 ⇒ 已被消费, 允许主循环生产下一版 —— 与 ensure_state
            # 同款「消费即清」(issue 26-09-19-2122 顺带小修): 此前只打 /api/groups 的客户端
            # 不清账, 欠账恒挂, 门控会把主循环侧重建全部推给请求路径。前端 UI 只走
            # /api/state 所以不卡, 影响面限只取 /api/groups 的外部脚本。
            self.pending_ver = None
            return self.group_view

    def ensure_state(self, rid: Optional[int], view: Optional[str] = None) -> dict:
        """WEB 线程调用: 带版本号的状态载荷(S4a 单形状, 无协商参数)

        full 标志恒在: rid==ver 回 {rid, updated:false, full:false}(零数组); 归约命中回
        full:false + delta/removed; 首次/窗外/未来 rid/未知视图回 full:true + 按视图裁剪
        的完整行对象（singles 例外：S4b/D10 只回 hash 引用数组）。D17: 协商参数 delta=1
        退役, 历史「无 full 键」形状删除。
        """
        from .views import VIEW_ARRAYS

        with self.view_lock:
            if self.group_view_dirty:
                self._publish_locked()
            ver = self.group_view_ver
            # 本请求观察到了 ver ⇒ 这一版已被消费, 允许主循环生产下一版(节拍对齐的另一半)
            self.pending_ver = None
            updated = rid != ver
            state: dict = {"rid": ver, "updated": updated, "full": False}
            if not updated:
                return state
            if view in _DELTA_VIEWS:
                reduced = self._reduce_delta(rid, view)
                if not reduced["full"]:
                    state.update(reduced)
                    return state
            # 全量分支: 首拍 / 游标滑出窗口 / 未来 rid / 无视图上下文
            state["full"] = True
            arrays = {
                "groups": self.group_view,
                # S4b/D10: 只在此边界把内部完整行视图降成 hash 引用; 行索引/归约/差分
                # 仍吃 self.singles_view 的完整行对象, 不改任何内部计算。
                "singles": [r["hash"] for r in self.singles_view],
                "shows": self.shows_view,
                "torrents": self.flat_view,
            }
            keys = VIEW_ARRAYS.get(view) if view else None
            for k in keys or arrays:
                state[k] = arrays[k]
        return state

    def _reduce_delta(self, rid: int, view: str) -> dict:
        """按代顺序回放时间线取净效应(D20), 从发布行索引现取补丁值(R1)

        1. rid 缺省/0 / rid>ver / 时间线空 / rid 滑出窗口 -> 全量;
        2. 每代 upsert 累积字段名并撤销该键的移除标记, removed 记移除并清掉该键待发字段 ——
           «先删后增»得新增整行, «先增后删»得移除, 不再有防御性 full;
        3. 未识别列表有任一代变化 -> 整份随 delta.unrecognized 带上(D22);
        4. 补丁行 = {行键 + 累积字段名对应的当前值}, 字段缺失按 null 赋值(D4);
           singles 桶例外(S4b/D10), 只回 hash 引用数组, 明细由 torrents 桶承载。
        """
        ver = self.group_view_ver
        if not rid or rid > ver:
            return {"full": True}
        timeline = self._delta_timeline
        if not timeline or rid < timeline[0]["ver"]:
            return {"full": True}
        buckets = ("torrent", "group", "show", "singles")
        fields: dict = {b: {} for b in buckets}
        removed: dict = {b: set() for b in buckets}
        unrecognized_changed = False
        for entry in (e for e in timeline if e["ver"] > rid):
            for b in buckets:
                for k, names in entry["upsert"].get(b, {}).items():
                    removed[b].discard(k)
                    fields[b].setdefault(k, set()).update(names)
                for k in entry["removed"].get(b, ()):
                    removed[b].add(k)
                    fields[b].pop(k, None)
            unrecognized_changed = unrecognized_changed or bool(entry.get("unrecognized_changed"))
        from ..infra import utils as _utils
        from .views import VIEW_ARRAYS

        def patch_rows(array: str, source: str, key_of=lambda k: k) -> list:
            idx = self._row_index[array]
            key_field = "key" if array in ("groups", "shows") else "hash"
            rows = []
            for k, names in fields[source].items():
                external = key_of(k)
                row = idx.get(external)
                if row is None:
                    # 净效应: 该键已不在当前视图 -> 按移除发出, 不因竞态退化全量(D20)
                    removed[source].add(k)
                    continue
                patch = {key_field: external}
                for name in names:
                    if name != key_field:
                        patch[name] = row.get(name)  # 旧字段下线 -> null 赋值(D4)
                rows.append(patch)
            return rows

        keys = VIEW_ARRAYS.get(view) or ()
        delta: dict = {}
        removed_out: dict = {}
        # S7a: torrent 视图的 keys 现含 singles —— 归组/删除代照常落 removed.singles,
        # 新增/变更未归组种子落 delta.singles(hash 引用), 前端据此剔除陈旧派生行。
        if "torrents" in keys:
            delta["torrents"] = patch_rows("torrents", "torrent")
            removed_out["torrents"] = sorted(removed["torrent"])
        if "groups" in keys:
            fingerprint = _utils.group_key_fingerprint
            delta["groups"] = patch_rows("groups", "group", fingerprint)
            removed_out["groups"] = sorted(fingerprint(k) for k in removed["group"])
        if "singles" in keys:
            # S4b/D10: 字段级细节已由 delta.torrents 承载; singles 桶只回本代触及的
            # hash 引用数组（新增/字段变更同源）, 净效应已移除的键转 removed.singles。
            # 仍复用 patch_rows 的缺行防御口径, 只是边界载荷不再带行对象。
            singles_hashes = []
            for h in fields["singles"]:
                if h in self._row_index["singles"]:
                    singles_hashes.append(h)
                else:
                    removed["singles"].add(h)
            delta["singles"] = sorted(singles_hashes)
            removed_out["singles"] = sorted(removed["singles"])
        if "shows" in keys:
            delta["shows"] = patch_rows("shows", "show")
            removed_out["shows"] = sorted(removed["show"])
            if unrecognized_changed:
                delta["unrecognized"] = list(self.shows_view["unrecognized"])
        return {"rid": ver, "full": False, "delta": delta, "removed": removed_out}

    def mark_shows_pending(self, pending: bool) -> None:
        """追剧视图文件兑底标记: 索引推进后由构建器据此置脏重建

        True->False 归位拍登记全量重建信号(旧 R11 理由): 集行此前按名称解析展示,
        文件兑底后剧/季/集结构可能整体重组 -> 全量重建后逐字段做差, 本代仍增量。
        """
        was = self.shows_pending
        self.shows_pending = pending
        if was and not pending:
            self._pending_full_reasons.add("shows_pending")
