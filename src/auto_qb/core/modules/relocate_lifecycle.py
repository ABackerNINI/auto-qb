"""relocate 生命周期叶: 启动/停止/热重载/job 登记/推进分派(自 relocate_mod move-only 切出)

拆分(R5)只搬位置: 方法体与 relocate_mod.py 原文件逐字一致。
"""
from dataclasses import replace
from typing import TYPE_CHECKING, Any, Optional, Sequence, Tuple

from ...infra import alias_fs
from ..module import AppContext, ApplyResult
from . import relocate_units as ru
from .relocate_model import RelocateJob
from .relocate_common import logger
from .relocate_probe import sweep_probe_residue

if TYPE_CHECKING:
    from ...config import Config

# 标签镜像失败后的重试间隔(秒): qB 失联/超时/版本不支持时只告警, 不阻塞迁移主流程,
# 也不每 tick 撞一次 qB。配置关闭时该常量不参与任何路径。
_TAG_RETRY_SECONDS = 30.0

# 恢复确认(issue 26-11-14-1744 (1)+(2))的重试参数: 退避间隔与 _TAG_RETRY_SECONDS 同值同形态
# (跨拍退避, 绝不在拍内等待); 补发次数另有常数上界 = ru.RESUME_RETRY_MAX(S5-2 迁 units
# 公开名: webui 展示面同源消费, 不留跨层私有 import)—— 有界穷尽后余量挂账(黄金法则 2:
# 保守默认, 不新增配置键)。四个终态出口共用同一预算。
_RESUME_RETRY_SECONDS = 30.0

# 已删成员闭账判据(issue 26-11-15-0345): 恢复账上的成员连续 N 拍不在 store(qB 镜像)
# 才判「真删除」并闭账 —— 快照空窗(1-2 拍)不误闭, _member_stopped「宁挂账勿漏恢复」的
# 保守原意保留, 三态只放宽给连续确认的真删除。仿 ru.RESUME_RETRY_MAX 形态: 常量非配置键
# (零 validate_config/schema 牵连), 调大调小都在这一处。
_DELETED_CONFIRM_TICKS = 3


class LifecycleMixin:
    def start(self, ctx: AppContext, dry_run: bool) -> None:
        """记录上下文与初始配置; enabled 时探测一次链接能力 + 恢复 job 账(开关关时零副作用, R15)"""
        self._ctx = ctx if ctx is not None else self._ctx
        self._dry = bool(dry_run)
        self._conf = ctx.config.relocate
        if getattr(self._conf, "enabled", False):
            alias_fs.get_capability(refresh=True)
            self._load_jobs()
            # E1 探测崩溃残留扫描(计划 26-11-04-0055 P2-6): add 之后 delete 之前被杀会在用户
            # qB 留探测种子+文件, 启动时按 tag 清理(R2); dry-run 不动手(真写, 与相位机同口径)
            swept = 0 if self._dry_run() else sweep_probe_residue(ctx)
            # pending 探测意图启动恢复(拍板 D7 重启自动续跑 + 超龄清扫兜底, 计划 26-11-10-2350
            # T3): 与残留扫描同挂点, 热启用分支(apply)同款对称; dry-run 在方法内自闸不动手
            self._probe_pending_recover()
            swept_note = f", 启动扫描清理探测残留 {swept} 条" if swept else ""
            # 启动日志只计非终态(issue 26-11-10-0327): _load_jobs 整箱恢复含终态 job, 照抄全量
            # 会让「在途」文案长期部署几乎必然虚高(生产实测报 2 条实际在途 0); 计数走
            # active_jobs() 单点(与未收尾拦截/作用域解析同口径), failed 账的启动处置由对账
            # 日志「启动对账 N 笔: 重入 M / 保留 K」单独留痕, 终态历史在 jobs_view 可见。
            inflight = len(self.active_jobs())
            logger.info(f"relocate | 启动: 整组迁移已启用(恢复在途 job {inflight} 条), 已完成本机链接能力探测{swept_note}")
        else:
            logger.debug("relocate | 启动: 未启用(enabled=false), 不探测不建链不恢复 job")

    def stop(self) -> None:
        """优雅退出: job 账已在每次推进时落 state(周期落盘由 state 服务兜底), 此处只补一次

        补写只在本会话接管过 job 账(_load_jobs 恢复过 / register_job/_set_job 动过)时做:
        _persist 是整段重写(内存表覆盖 state 的 relocate.jobs), 而 enabled=false 启动且未
        热启用时内存 _jobs 为空 —— 无条件补写会把 state 里的历史在途 job 整段清空, 紧随
        stop_all 的 ctx.state.flush_all() 落盘后清账即永久失账(别名链接无人收口、未收尾拦截失明)。
        跳过补写 = state 维持上次会话的账, 下次启用时由 _load_jobs 正常恢复。

        回收 daemon 是独立进程, 不随 auto-qb 消亡(D10 收敛公理: 它要在 auto-qb 不在时
        也能捕窗改写) —— 故 stop() 不碰 daemon(退位走 pid 抢占自检自杀, 绝不 taskkill),
        也不删别名(qB 可能还在跑, 删链接会造假种)。

        停机摘要(issue 26-11-15-0345-feat): 两个失败计数器在此一行对账, 全 0 也打(D12) ——
        逐次失败已有 WARNING, 缺的是终身总量入口; 绝对计数不建 attempts 分母(D13),
        不进 state_file/webui(D6)。挂在接管闸之前: 未接管 job 账的会话同样落一行,
        本会话迁移面是否健康靠这一行即可对账, 不设第二挂点。
        """
        logger.info(f"relocate | 停机: tag_failures={self._tag_failures} resume_failures={self._resume_failures}")
        if not self._jobs_loaded:
            logger.debug("relocate | stop: 本会话未接管 job 账, 跳过补写(state 既有账原样保留)")
            return None
        try:
            self._persist()
        except Exception:  # noqa: BLE001 - 退出路径不抛: state 落盘失败不影响进程退出
            logger.debug("relocate | stop: state 补写跳过(上下文不可用)")
        return None

    def apply(self, old: "Config", new: "Config") -> ApplyResult:
        """段相等短路; 段变化 = 换对象即生效(enabled 开时重探链接能力)

        认领 relocate 单段即全覆盖(bt_backup 已收编为 relocate.bt_backup 段内标量, 计划
        26-11-11-0259 S1): 预检部署闸经 bt_backup_path_of 现读 ctx.config(L0, 无缓存),
        段变化换对象即生效 —— 这里只做「变化可感知」的回执, 不换缓存。
        热启用(enabled 假 -> 真)与 start() 的启用分支同口径: 补一次 _load_jobs +
        sweep_probe_residue(非 dry-run 才动手) ——
        以 disabled 启动后热启用的会话, state 里的历史在途 job(崩溃/停用期残留)不恢复
        就永久休眠(on_task_line 只推内存账), 让路/拦截派生查询也无账可派生, 未收尾拦截
        对这批成员失明。仅在「假 -> 真」跳变时灌: 持续启用下的段变化不重灌(重灌会重置
        在途 job 的运行期账 _rt, 无谓回到恢复判据)。
        """
        relocate_changed = getattr(old, "relocate", None) != getattr(new, "relocate", None)
        if not relocate_changed:
            return ApplyResult(self.name)
        was_enabled = bool(getattr(getattr(old, "relocate", None), "enabled", False))
        self._conf = getattr(new, "relocate", None)
        enabled = bool(getattr(self._conf, "enabled", False))
        restored = 0
        swept = 0
        if enabled:
            alias_fs.get_capability(refresh=True)
            if not was_enabled:
                try:
                    restored = self._load_jobs()
                except RuntimeError as e:
                    # S1b 旧账迁移 fail-fast(D8/R1, 覆盖备份失败形态 minor-R2-2): RuntimeError =
                    # 磁盘与内存 jobs_box 均已回滚迁移前快照 —— 但热启用经由 WEB 命令队列执行,
                    # 异常被 runtime_commands 逐命令捕获吞掉后主循环照常 drain, maybe_flush 到期
                    # 无条件 save 会把内存半迁移态覆盖回滚后的盘面。此处捕获转「拒绝本次热重载」
                    # 回执: 其一置模块级被拒标志(_live_conf 据此把全部执行入口按禁用收口 ——
                    # 内核在调 apply 前已换 ctx.config, 回执无人回滚, R2-1); 其二配置缓存回退
                    # 旧段(保持禁用现场, _jobs_loaded 未开, stop() 不补写)。用户重启进程重试
                    # 或人工核处备份; 绝不带半迁移态继续主循环。
                    self._hot_enable_rejected = True
                    self._conf = getattr(old, "relocate", None)
                    return ApplyResult(
                        self.name,
                        "rejected",
                        f"relocate 热启用失败(旧账迁移已回滚): {e} —— 本次热重载被拒绝, "
                        "执行入口已按禁用收口, 请重启进程重试或人工核处迁移备份",
                    )
                # E1 探测崩溃残留扫描(与 start() 启用分支同口径, issue 26-11-08-1608-…hot-enable):
                # disabled 启动的会话, 前次强探测中崩溃留下的探测种子+文件要等下次进程重启
                # 才被扫走 —— 热启用即扫, 两分支口径对称。取参走 self._ctx(与 _load_jobs/
                # 能力重探同款现读路径, apply 无 ctx 形参); dry-run 不动手(真写, 与 start 同判)。
                swept = 0 if self._dry_run() else sweep_probe_residue(self._ctx)
                # pending 探测意图启动恢复(与 start() 启用分支同款对称, D7/T3): 热启用接管
                # 会话后队首意图重 kick 探测, verdict 到达后走消费链自动续跑
                self._probe_pending_recover()
        detail = "relocate 段已更新(生效配置已缓存" + (", 已重探链接能力" if enabled else ", 未启用不重探")
        if restored:
            # 不写「在途」: _load_jobs 整箱恢复, 计数含终态 job(终态永久留账), 长期部署热启用几乎必然多报
            detail += f", 恢复 job {restored} 条"
        if swept:
            detail += f", 启动扫描清理探测残留 {swept} 条"
        return ApplyResult(self.name, "reloaded", detail + ")")

    # ---------- job 登记(P3 执行体的账; P2 只读消费) ----------

    def register_job(self, job: RelocateJob) -> None:
        """登记/更新一个在途迁移(job_id 同键覆盖; P3 相位推进时逐次调用)"""
        self._jobs[job.job_id] = job
        self._jobs_loaded = True  # 本会话动过账(stop() 补写闸的依据, 见 RelocateModule.__init__ 注)
        self._publish_snapshot()

    def active_jobs(self) -> tuple:
        """非终态 job 视图(未收尾拦截与别名作用域判定的数据源)"""
        return tuple(j for j in self._jobs.values() if not j.is_terminal)

    def jobs_view(self) -> list:
        """全部 job 的界面视图(终态一并列出: 失败现场要可见 —— §3.5.1「保留现场交人处理」)"""
        return [ru.job_to_dict(j) for j in self._jobs.values()]

    def jobs_snapshot(self) -> ru.RelocateSnapshot:
        """WebUI 消费的只读 job 快照(主循环发布; 调用方不得遍历/改写)"""
        return self._snapshot

    def get_job(self, job_id: str) -> Optional[RelocateJob]:
        return self._jobs.get(job_id)

    # ---------- 跨模块派生查询(S5 接口显式化, 计划 26-11-15-2340 刀3) ----------

    def relocating_hashes(self) -> frozenset:
        """在途整组迁移的成员并集(缺文件扫描/跳检闸门/删种文案成员面的让路数据源)

        派生即最新: ru.relocating_hashes_of(self.active_jobs()) 现算, 无登记可滞后 ——
        历史 = store.relocating_hashes 整表重算 + 7 处挂点(随 S5 退役)。返回 frozenset
        副本防消费方误改; 每次调用代价 O(job 数), 让路面(fuse/grouping 每 tick 一次)与
        闸门面(跳检/删种按笔调用, 批量跳检一拍可多次)的频度下都可接受。
        """
        return ru.relocating_hashes_of(self.active_jobs())

    def resuming_hashes(self) -> frozenset:
        """恢复确认账窗口的成员并集(fuse 让路口径, issue 26-11-15-0441)

        账窗口口径(非 job 窗口): 扫全部 job 含终态挂账 —— ru.resuming_hashes_of(
        self._jobs.values()) 现算, 派生即最新。返回 frozenset 副本防消费方误改。
        """
        return ru.resuming_hashes_of(self._jobs.values())

    def alias_roots(self) -> tuple:
        """活动别名根集(删种拦截 D16 的数据源): (src, job_id, alias_kind, alias_paths) 四元组序列

        派生即最新: ru.alias_roots_of(self.active_jobs()) 现算(含移交条目的继承根)。
        返回 tuple 副本防消费方误改。
        """
        return ru.alias_roots_of(self.active_jobs())

    # ---------- 物理位置解析(§3.4 第 1 层; P4 组判定消费) ----------

    def resolve_physical(
        self, save_path: str, content_root: str = "", *, hashes: Sequence[str], files: Optional[Any] = None
    ) -> str:
        """组判定用的物理目录解析: 命中活跃 job 作用域 ⇒ dst, 否则原样(开关关 = 逐字节现状)

        hashes = 被解析种子的成员 hash(必填, 调用方显式表态); files = 它的声明文件表
        (可选, None = 未知)。逐文件链接形态只解析本 job 的 hash 成员或声明文件恰是
        plan 文件的种子, 目录别名形态不要求成员; 空元组 = 已知它不是任何 job 的 hash 成员。
        """
        if not save_path:
            return save_path
        try:
            return ru.resolve_physical(
                save_path, content_root or save_path, self.active_jobs(), hashes=hashes, files=files
            )
        except Exception:  # noqa: BLE001 - 解析失败退回原路径: 组判定绝不因迁移功能而崩
            return save_path

    def _mark_issued(self, job: RelocateJob) -> RelocateJob:
        """落账「已向 qB 下发过 setLocation」(重启恢复判据 _recover 消费; 幂等)

        与 _persist 的先后是**账先落、指令后发**(§3.5.1): 本方法在 setLocation 返回之后才调,
        故账上出现这一位 ⇔ qB 确实收到过搬迁。缺了它, 重启后「从未下发」与「下发了没动静」
        在 qB 侧同形, 只能靠猜。
        """
        return job if job.move_issued else self._set_job(replace(job, move_issued=True))

    def _resume_members(self, job: RelocateJob) -> None:
        """恢复本 job 发起时被暂停的成员(幂等: 无暂停成员即 no-op)+ 失败有界重试/恢复确认

        _start_job 为按住搬迁窗口先暂停组内运行中成员并记进 resume_hashes; 此后任何出口
        要么「迁移成了」(武装/单成员收口/撤销成功)要么「没成」—— 后者不恢复的话, 整组
        成员会永久停在暂停态而日志一字不提(做种静默中断, 用户只能靠猜)。故恢复与置相位
        一样是收口的必做项, 不是可选的美化。

        单发即弃已退役(issue 26-11-14-1744): 下发后即开「恢复确认账」(_note_resume_state
        挂 resume_pending + _resume_next_try 起退避), 每拍 _reconcile_resume_pending 对照
        store 快照核对成员回到非 stopped 态, 未回去的按退避补发(有界, 穷尽挂账告警)。
        API 异常同样开账(退避补发), 只多一笔计数告警; 下发成功 ≠ 成员已回运行态,
        两者都要等快照回流核对 —— 语义对齐 §06 (2)「快照回流后核对」。绝不改迁移相位与
        终态判定(与标签镜像同纪律), job 照常走自己的出口。
        """
        if not job.resume_hashes:
            return
        try:
            self._ctx.api.torrents_resume(torrent_hashes=list(job.resume_hashes))
        except Exception as e:  # noqa: BLE001 - 恢复失败只记: 数据面未动, 用户可手动恢复
            self._resume_failures += 1
            retries_used = self._resume_retries_of(job)
            if retries_used >= ru.RESUME_RETRY_MAX:
                # 预算已穷尽(生产可达: armed 期穷尽后同 job 再走 _fail 双开账链): 文案如实写
                # 「不再补发」, 不许承诺一次不会发生的退避补发(评审 26-11-14-1744 nit#5)
                logger.warning(
                    f"relocate | job {job.job_id}: 恢复成员运行态失败({e}) —— "
                    f"{len(job.resume_hashes)} 个成员仍被暂停, 补发预算已穷尽"
                    f"({retries_used}/{ru.RESUME_RETRY_MAX}), 不再补发, 需手动恢复: {', '.join(job.resume_hashes)}"
                )
            else:
                logger.warning(
                    f"relocate | job {job.job_id}: 恢复成员运行态失败({e}) —— "
                    f"{len(job.resume_hashes)} 个成员仍被暂停, 将按退避补发(至多 {ru.RESUME_RETRY_MAX} 次): "
                    f"{', '.join(job.resume_hashes)}"
                )
        else:
            logger.info(f"relocate | job {job.job_id}: 已下发恢复 {len(job.resume_hashes)} 个成员(待快照回流确认)")
        # 确认账开账(成功/失败都开): 账面挂 pending(随 state 走, 重启续上), 退避点起核对;
        # 上一次未闭合的余量并入本次名单(同一生命周期 pending ⊆ resume_hashes, 并集即全量)
        # 出口重开账 = 新开确认回合: 穷尽告警去重有意重新武装(每开账回合一笔, nit#6)
        self._resume_exhausted_warned.discard(job.job_id)
        self._resume_next_try[job.job_id] = self._clock.monotonic() + _RESUME_RETRY_SECONDS
        self._note_resume_state(job.job_id, tuple(job.resume_hashes), self._resume_retries_of(job))

    def _resume_retries_of(self, job: RelocateJob) -> int:
        """账面现值的已耗补发次数(开账不清零: 跨出口共享同一份有界预算)"""
        cur = self._jobs.get(job.job_id)
        return cur.resume_retries if cur is not None else job.resume_retries

    def _note_resume_state(self, job_id: str, pending: Tuple[str, ...], retries: int) -> None:
        """恢复确认账落账单点(仿 _note_tag_state: 只改 resume 两位, 不重走 _set_job)

        不走 _set_job 的原因与 _note_tag_state 相同: 终态 job 的挂账/清账不该触发标签镜像
        重入, 也不该反复后移 updated_at; 内容无变化时不写(对账每拍都进来, 不设变化门会
        每 tick 落盘刷屏)。落盘 + 换代快照, 账随 state 持久(重启后确认循环照常续上)。
        与 _note_tag_state 曾有的差异(落账后直呼 _sync_resuming 刷新让路登记)已随 S5
        派生化退役: resuming 让路面 = resuming_hashes() 派生查询, 账面换代即最新,
        「挂账点必须补齐重算否则滞后一拍」的约束(issue 26-11-15-0441)结构性消失。
        """
        cur = self._jobs.get(job_id)
        if cur is None:
            return
        pending = tuple(pending)
        retries = int(retries)
        if cur.resume_pending == pending and cur.resume_retries == retries:
            return
        self._jobs[job_id] = replace(cur, resume_pending=pending, resume_retries=retries)
        self._persist()
        self._publish_snapshot()

    def _member_stopped(self, h: str) -> bool:
        """成员当前是否停着(store 为 qB 镜像; 对照 qB 真实态判定, 不靠内存标记单点)

        不在客户端(已删除)也按停着算 —— 保守不闭合其账: 快照空窗误判「已删除」会把
        该成员的恢复账悄悄关掉(宁挂账勿漏恢复), 已删成员的补发是 qB 侧无害 no-op。
        「确认真删除」是第三态, 判据单点在 _reconcile_resume_pending: 不在 store 的
        成员连续 _DELETED_CONFIRM_TICKS 拍缺失才闭账(issue 26-11-15-0345) —— 未达
        N 拍的空窗仍走本判定的「停着」面, 二态口径对空窗的保守原意不变, 三态只放宽
        给连续确认的真删除。
        """
        store = getattr(self._ctx, "store", None) if self._ctx is not None else None
        rec = getattr(store, "by_hash", {}).get(h) if store is not None else None
        if rec is None:
            return True
        return bool(getattr(getattr(rec, "state_enum", None), "is_stopped", True))

    def _resume_reissue(self, job: RelocateJob, stopped: Tuple[str, ...]) -> None:
        """补发一次恢复(只发仍停着的成员; torrents_resume 对运行中成员是 qB 侧 no-op, 幂等)

        无论 API 成败都消耗一次补发预算(预算按尝试计, 不按结果计 —— API 收了但成员
        起不来的形态同样要有界); 穷尽(retries 达上界)后不再补发, 余量留账 + 计数告警。
        退避窗重置后本拍收口, 下一次推进由 reconcile 跨拍进行(黄金法则 5, 绝不拍内等待)。
        """
        jid = job.job_id
        retries = int(job.resume_retries) + 1
        exhausted = retries >= ru.RESUME_RETRY_MAX
        now = self._clock.monotonic()
        try:
            self._ctx.api.torrents_resume(torrent_hashes=list(stopped))
        except Exception as e:  # noqa: BLE001 - 补发失败退避重试(有界), 绝不影响迁移状态
            self._resume_failures += 1
            if exhausted:
                logger.warning(
                    f"relocate | job {jid}: 补发恢复失败({e})且补发预算已穷尽({retries}/{ru.RESUME_RETRY_MAX}) —— "
                    f"{len(stopped)} 个成员仍被暂停, 余量已记账, 需手动恢复: {', '.join(stopped)}"
                )
            else:
                logger.warning(
                    f"relocate | job {jid}: 补发恢复失败({e}) —— {_RESUME_RETRY_SECONDS:.0f}s 后重试"
                    f"(第 {retries}/{ru.RESUME_RETRY_MAX} 次): {', '.join(stopped)}"
                )
        else:
            if exhausted:
                logger.info(f"relocate | job {jid}: 补发恢复已下发({retries}/{ru.RESUME_RETRY_MAX}), 待快照回流确认")
            else:
                logger.info(
                    f"relocate | job {jid}: 恢复确认未过({len(stopped)} 个成员仍停着), 已补发"
                    f"(第 {retries}/{ru.RESUME_RETRY_MAX} 次), 待快照回流确认: {', '.join(stopped)}"
                )
        self._resume_next_try[jid] = now + _RESUME_RETRY_SECONDS
        self._note_resume_state(jid, stopped, retries)

    def _reconcile_resume_pending(self) -> None:
        """每拍核对恢复确认账(issue 26-11-14-1744 (2)): 快照回流后核对成员回到非 stopped 态

        扫全部账上 resume_pending 非空的 job(终态与否都扫 —— 四个终态出口的确认语义
        不漏口, 与 _reconcile_pending_tags「终态也扫 tag_on=True」同形态):
        - 全员回到运行态: 确认闭合清账(对照 qB 实况自愈, 含用户手动恢复的情形);
        - 连续 _DELETED_CONFIRM_TICKS 拍不在 store(issue 26-11-15-0345): 判真删除并
          闭账(_close_deleted_members, 双面同删) —— 未达 N 拍的快照空窗不误闭,
          仍按「停着」走既有面;
        - 仍有停着的且退避点已到: 预算未穷尽则补发一次(_resume_reissue, 有界);
        - 预算已穷尽: 不再补发, 只把账面余量收敛到 qB 实况(可能已部分自愈), 穷尽
          告警每开账回合一笔(出口重开账有意重新武装 —— 防新回合的穷尽被旧去重吞掉;
          重启后同样重挂一笔, 挂账事实不重复刷屏)。
        """
        if self._dry_run():  # 与 on_task_line 同闸(调用点已挡, 直调面也稳)
            return
        api = getattr(self._ctx, "api", None) if self._ctx is not None else None
        if api is None:
            return
        store = getattr(self._ctx, "store", None) if self._ctx is not None else None
        now = self._clock.monotonic()
        for job in list(self._jobs.values()):
            pending = job.resume_pending
            if not pending:
                continue
            stopped = []
            deleted = []
            for h in pending:
                rec = getattr(store, "by_hash", {}).get(h) if store is not None else None
                if rec is None:
                    # 不在 store: 记连续缺失拍数, 达 _DELETED_CONFIRM_TICKS 判真删除;
                    # 未达 N 仍按「停着」走既有面(快照空窗不误闭, 保守原意见 _member_stopped)
                    streak = self._deleted_streak.get((job.job_id, h), 0) + 1
                    if streak >= _DELETED_CONFIRM_TICKS:
                        deleted.append(h)
                    else:
                        self._deleted_streak[(job.job_id, h)] = streak
                        stopped.append(h)
                    continue
                self._deleted_streak.pop((job.job_id, h), None)  # 重现在 store: 空窗结束, 缺失计数作废
                if self._member_stopped(h):
                    stopped.append(h)
            stopped = tuple(stopped)
            deleted = tuple(deleted)
            if deleted:
                # 确认真删除的成员先闭账(双面同删), 余量按更新后的账继续走既有分支
                job = self._close_deleted_members(job, tuple(deleted))
                pending = job.resume_pending
            if not stopped:
                self._note_resume_state(job.job_id, (), job.resume_retries)
                self._resume_next_try.pop(job.job_id, None)
                self._resume_exhausted_warned.discard(job.job_id)
                logger.info(f"relocate | job {job.job_id}: 恢复确认闭合({len(pending)} 个成员已回到运行态)")
                continue
            if now < self._resume_next_try.get(job.job_id, 0.0):
                continue  # 退避窗内(含快照回流窗): 等下一拍, 绝不在拍内等待/重发
            if job.resume_retries >= ru.RESUME_RETRY_MAX:
                # 穷尽后的常驻面: 只收敛账面(变化门在 _note_resume_state), 不再消耗 qB 写
                if stopped != tuple(pending):
                    self._note_resume_state(job.job_id, tuple(stopped), job.resume_retries)
                if job.job_id not in self._resume_exhausted_warned:
                    self._resume_exhausted_warned.add(job.job_id)
                    self._resume_failures += 1
                    logger.warning(
                        f"relocate | job {job.job_id}: 恢复确认穷尽({job.resume_retries}/{ru.RESUME_RETRY_MAX} 次补发后"
                        f"仍有 {len(stopped)} 个成员停着) —— 不再补发, 余量已记账, 需手动恢复: {', '.join(stopped)}"
                    )
                continue
            self._resume_reissue(job, stopped)

    def _close_deleted_members(self, job: RelocateJob, deleted: Tuple[str, ...]) -> RelocateJob:
        """已删成员闭账单点(issue 26-11-15-0345): 从 resume_hashes 与 resume_pending 双面同删

        只删确认已删的成员(deleted ⊆ pending ⊆ resume_hashes, 双面同删即保持子集不变式);
        resume_hashes 中非 pending 的成员不动(无账可闭, 不扩面)。幂等: 闭账后成员已不在
        账上, 重复拍零副作用(黄金法则 1); 全程主循环单线程内(黄金法则 5)。webui 呈现走
        静默移除(D10) —— job 零新增字段, 只留一行闭账日志; 收尾链与 _note_resume_state
        同款(落盘 + 换代快照)。
        """
        jid = job.job_id
        if not deleted or not tuple(h for h in job.resume_pending if h in deleted):
            return job
        kept = tuple(h for h in job.resume_hashes if h not in deleted)
        kept_pending = tuple(h for h in job.resume_pending if h not in deleted)
        self._jobs[jid] = replace(job, resume_hashes=kept, resume_pending=kept_pending)
        for h in deleted:
            self._deleted_streak.pop((jid, h), None)
        logger.info(f"relocate | job {jid}: 成员已删除, 恢复账闭账: {len(deleted)} 个({', '.join(deleted)})")
        self._persist()
        self._publish_snapshot()
        return self._jobs.get(jid, job)

    def _fail(self, job: RelocateJob, reason: str, last_error: str = "") -> RelocateJob:
        """失败收口单点: 置 FAILED + 消费 resume_hashes(把发起时暂停的成员放回去)

        失败 = 「这次迁移没成」: 被暂停的成员必须回到运行态(见 _resume_members 的为什么);
        数据面一律保留现场 —— 不搬回、不删链接, 交人处理(§3.5.1)。相位机所有失败出口
        一律走这里, 免得漏一个就留一批静默暂停的种子。
        """
        failed = self._set_job(replace(job, phase=ru.PHASE_FAILED, reason=reason, last_error=last_error))
        self._resume_members(failed)
        return failed

    # ---------- qB 待收尾标签镜像(P3 可选, 只写不读) ----------

    def _tag_name(self) -> str:
        """生效的待收尾标签名(空 = 配置关闭; 只读配置, 绝不读 qB 标签反推状态)"""
        conf = self._live_conf()
        if conf is None:
            return ""
        return str(getattr(conf, "pending_tag", "") or "").strip()

    def _tag_goal(self, job: RelocateJob) -> Optional[str]:
        """标签镜像目标: 待收尾窗口 = add, 终态 = remove(**仅曾 add 过**), 其余相位不动

        从未 armed 的 failed/cancelled job 账上 tag_on=False —— 不发 remove: 那既没清到
        东西, 又是一次多余 qB 写(轻则噪声, 重则打爆 qB 请求上限)。
        """
        if job.is_terminal:
            return "remove" if job.tag_on else None
        if job.phase in ru.PENDING_TAG_PHASES:
            return "add"
        return None

    def _sync_pending_tag(self, job: RelocateJob) -> None:
        """把单个 job 的标签镜像推到 qB(幂等; 失败降级只记日志/计数, 不影响迁移主流程)

        只在「目标态变化」时发请求(armed 一次 add, 终态对曾 add 的 job 一次 remove), 平时靠
        _reconcile_pending_tags 补写 —— 非终态的缺失在重启/断连恢复后自然补上; 终态摘除
        失败按账上 tag_on 退避重试(仅针对曾 add 的 job, 跨重启同样成立)。
        失败不记 applied, 按 _TAG_RETRY_SECONDS 退避重试; 标签被用户手动删掉时
        本函数不会重加(不读标签), WebUI/state 结论完全不受影响。
        """
        tag = self._tag_name()
        if not tag or self._dry_run():
            return
        want = self._tag_goal(job)
        if want is None or not job.hashes:
            return
        if self._tag_applied.get(job.job_id) == want:
            return
        now = self._clock.monotonic()  # 标签重试退避: 单调钟(D8; 宿主 RelocateModule 注入)
        if now < self._tag_next_try.get(job.job_id, 0.0):
            return
        api = getattr(self._ctx, "api", None)
        try:
            if want == "add":
                api.torrents_add_tags(tags=tag, torrent_hashes=list(job.hashes))
            else:
                api.torrents_remove_tags(tags=tag, torrent_hashes=list(job.hashes))
        except Exception as e:  # noqa: BLE001 - 镜像失败绝不改迁移相位/收尾判定
            self._tag_next_try[job.job_id] = now + _TAG_RETRY_SECONDS
            self._tag_failures += 1
            action = "加" if want == "add" else "摘"
            logger.warning(
                f"relocate | job {job.job_id}: {action}待收尾标签 {tag!r} 失败({e}) —— "
                f"仅镜像失败, 迁移状态与收尾判定不受影响(稍后重试)"
            )
            return
        self._tag_applied[job.job_id] = want
        self._tag_next_try.pop(job.job_id, None)
        self._note_tag_state(job, want == "add")

    def _note_tag_state(self, job: RelocateJob, added: bool) -> None:
        """把「标签已镜像到 qB」的事实落 state(曾 add 才 remove 的唯一依据; 不读 qB 标签)

        只改 tag_on 一位, 不重走 _set_job —— 后者会在同一 job 上再次触发镜像(递归),
        也会把相位推进的 updated_at 反复后移。落盘 + 换代快照, Web 侧 job 视图随之带上该位。
        """
        cur = self._jobs.get(job.job_id)
        if cur is None or cur.tag_on == added:
            return
        self._jobs[job.job_id] = replace(cur, tag_on=added)
        self._persist()
        self._publish_snapshot()

    def _reconcile_pending_tags(self) -> None:
        """每 tick 补写标签镜像: 非终态 job + 账上曾 add 的终态 job

        终态 job 会永久留在账上, 若全扫会批量发 remove —— 那是无意义写放大。故只扫两类:
        非终态 job; **tag_on=True**(确实加过、尚未摘成功)的终态 job —— 不补扫一次 qB
        抖动就会让标签永久残留。从未 add 的终态 job(tag_on=False)一律跳过: 它本来就没有
        标签可摘, 历史 job 也不会被写。摘除成功即把 tag_on 落成 False, 跨重启也不会再写。
        """
        if not self._tag_name() or self._dry_run():
            return
        for job in self._jobs.values():
            if job.is_terminal and not job.tag_on:
                continue
            self._sync_pending_tag(job)

    # ---------- 任务线: 每 tick 推进一步(P3 状态机) ----------

    def on_task_line(self, force: bool = False) -> None:
        """任务线 hook: 逐非终态 job 推进一步(单步零阻塞, 黄金法则 5 单一写线程)

        未启用时零动作(保守默认); 每步只做「一个可观测推进」(一次采样 / 一批链接 /
        一次 setLocation), 绝不在一个 tick 里跑完整个迁移 —— 大种子搬运要跨很多 tick,
        卡住主循环会让整库同步停滞。

        dry_run 时同样零动作: 相位机每一步都是真写(setLocation / 建删链接 / 拉 guardian /
        恢复运行态), 而 relocate_execute 那道闸只挡了「新建 job」这一条路 —— start() 从
        state 恢复的非终态 job 不经任何入口闸(崩溃/重启窗口即常态), 闸门必须落在这里,
        否则 --dry-run 启动会照着昨天的账真写。启动对账(_startup_reconcile_tick, 消费点
        在本函数体内)同受此闸: 重入是真写相位, 干跑 flag 在手也不判。与 ops_mod.on_micro_line 同款。

        外部旧路径种子侦测面(ForeignMixin._foreign_on_task_line, 计划 26-11-20-0434 T2)
        在本 hook 首位调用、在 enabled 早退**之前** —— 门激活观测(启动首轮/foreign_torrent
        翻转的信号面)必须覆盖 enabled=false 拍, 否则「关->开」翻转漏观测; 闸门/dry-run/
        ctx 自查在侦测面入口内完成(见其 docstring)。
        """
        conf = self._live_conf()
        self._foreign_on_task_line(conf)
        if conf is None or not getattr(conf, "enabled", False):
            return
        if self._dry_run():
            logger.debug("relocate | dry-run: 相位机不推进(含 state 恢复的在途 job —— 不真写)")
            return
        if self._ctx is None or self._ctx.store is None:
            return
        # verdict 消费(拍板 D9, 计划 26-11-10-2350 §03 落点段/T3): 先消费结果队列再步进
        # lifecycle —— 每 tick 至多一条(空队列 O(1) 跳过, 单步预算面), 消费四步(probe_put
        # -> 重放队首 -> 清条目 -> 释放槽+kick 下一条)与防自环在 _consume_probe_verdict 单点
        self._consume_probe_verdict()
        for job in self.active_jobs():
            try:
                self._advance(job)
            except Exception as e:  # noqa: BLE001 - 单 job 异常不得拖垮任务线(其它 job 照常推进)
                logger.exception(f"relocate | job {job.job_id} 推进异常: {e}")
                self._fail(job, "internal_error", str(e))
        # 启动对账(计划 26-11-10-0721 §03.4): 首轮 qB 连接成功的 tick 对 failed 账按物理
        # 现状重推相位一次 —— 与 rt["recover"](_recover 消费)同窗(on_task_line tick),
        # qB 未连上时 flag 保持留待首连; 消费即清, 运行期不重判。挂在活跃推进之后: 本拍
        # 常规推进不受影响, 重入的 job 从下一拍进 _advance 既有链。
        self._startup_reconcile_tick()
        # qB 标签镜像补写(可选功能): 重启/断连期间错过 armed 的 job 在恢复后补上标签
        self._reconcile_pending_tags()
        # 恢复确认账核对(issue 26-11-14-1744 (2)): 快照回流后核对 resume 成员回运行态,
        # 未回去的按退避补发(有界) —— 终态 job 也在扫, 四出口确认语义不漏口
        self._reconcile_resume_pending()
        # 未开始种子延后清单续跑(计划 26-12-01-0425 S3): 成功终态账上残留的 deferred
        # 跨轮补发原生 setLocation; 失败/撤销/接管账不扫(不制造部分成功部分失败)
        self._recover_deferred()

    def _advance(self, job: RelocateJob) -> None:
        """按相位分派一步(S4 相位模型: 前段 moving/watching/moved + 收尾窗 armed/rewritten)"""
        rt = self._rt.setdefault(job.job_id, {})
        phase = job.phase
        if phase in (ru.PHASE_MOVING, ru.PHASE_WATCHING):
            self._step_move(job, rt)
        elif phase == ru.PHASE_MOVED:
            self._step_moved(job, rt)
        elif phase in ru.FINALIZE_WINDOW_PHASES:
            self._step_reconcile(job, rt)

    def _dry_run(self) -> bool:
        """干跑标志(start 期透传; 直接构造模块时取上下文的 dry_run, 缺省 False)"""
        if self._dry:
            return True
        return bool(getattr(self._ctx, "dry_run", False))

    def _live_conf(self) -> Optional[Any]:
        """预检面现取生效配置(ctx 单一真相; _conf 缓存只供 P3 相位机, 预检不消费旧值)

        热启用被拒标志在位时按禁用收口(R2-1): 内核 apply_new_config 在调 apply 之前已换
        ctx.config 对象(qbmanager L0 换段), rejected 回执无人回滚 ctx.config —— 不闸则
        on_task_line 相位机/relocate_execute/预检仍按 enabled=True 放行: 在途 legacy 账未
        恢复(未收尾拦截/fuse 让路失明), 用户再发起迁移会 _set_job 置 _jobs_loaded,
        stop() 时 _persist 整段重写清掉 legacy 账。清位 = 下次成功 _load_jobs 或重启。
        """
        conf = getattr(self._ctx.config, "relocate", None) if self._ctx is not None else self._conf
        if self._hot_enable_rejected and conf is not None:
            try:
                conf = replace(conf, enabled=False)
            except TypeError:  # 非 dataclass 替身: 按 None 闸(入口全部 unavailable/blocked)
                conf = None
        return conf
