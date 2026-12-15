"""relocate_model: 迁移域的账本 + 词表 + alias_kind<->form 唯一映射(方案一地基(1), 批次 A)

本模块收敛**纯定义**(不触盘、不读 qB、不写 state):
- 账本值对象: RelocateJob / RelocateSnapshot(从 relocate_units 原地搬移, units 顶部再导出,
  保持**同一个类对象** —— isinstance / 构造 / monkeypatch 全部不破)。
- 词表: FORM_* 形态词与 PHASE_* 相位词(含 TERMINAL_PHASES / FINALIZE_WINDOW_PHASES /
  PENDING_TAG_PHASES 派生集)。
- 正反映射单点: to_alias_kind(form) / to_form(alias_kind) —— 取值与历史逐字一致(Q4: state
  格式与 alias_kind 词表取值一律不动)。原四处手写字面量字典已改为调用本单点。

依赖方向: 本模块位于最底层, 不 import relocate_units / relocate_facts。RelocateJob 方法
运行期需要的纯 helper(_norm/_within/_file_set_of/inherited_entries_of)经 _units() 延迟绑定
回 relocate_units —— 既避免与 units 的再导出形成导入环, 又保留 ru.<helper> 替身在单测里
可 monkeypatch 的既有语义(零行为变化)。
"""
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import Any, Iterable, Mapping, Optional, Sequence, Tuple

# ---------------------------------------------------------------- 词表: 别名形态(FORM_*)

# 别名形态(与 alias_fs 的链接形态字符串并列使用; 进 state/界面, 不随代码改名)
FORM_DIRECT = "direct"  # 单成员组: qB 自己搬, 不建任何链接
FORM_FILE_LINKS = "file_links"  # 逐文件链接(同卷硬链接 / 跨卷 symlink)
FORM_DIR_ALIAS = "dir_alias"  # 目录别名(Windows junction / 目录 symlink)
FORM_REJECT = "reject"  # 拒绝(不迁移, 零副作用)

# ---------------------------------------------------------------- 词表: 相位(PHASE_*)

PHASE_MOVING = "moving"
PHASE_WATCHING = "watching"  # moving 的长耗时变体: 仍在搬, 只降频提示, 不判失败
PHASE_MOVED = "moved"
PHASE_ARMED = "armed"
PHASE_REWRITTEN = "rewritten"
PHASE_DONE = "done"
PHASE_FAILED = "failed"
PHASE_CANCELLED = "cancelled"
PHASE_SUPERSEDED = "superseded"
TERMINAL_PHASES = frozenset({PHASE_DONE, PHASE_FAILED, PHASE_CANCELLED, PHASE_SUPERSEDED})
FINALIZE_WINDOW_PHASES = frozenset({PHASE_ARMED, PHASE_REWRITTEN})
PENDING_TAG_PHASES = frozenset(FINALIZE_WINDOW_PHASES)

# ---------------------------------------------------------------- alias_kind<->form 唯一映射

# 两张真值表是本域**唯一**的 form<->alias_kind 定义(旧四处字面量字典统一收敛至此)。
# 取值逐字保留历史: form 侧 dir_alias/file_links, alias_kind 侧 dir/file; 其它/空值按原口径
# —— form -> ""(无别名), alias_kind -> FORM_DIRECT(direct 无别名)。
_ALIAS_KIND_OF_FORM = {"dir_alias": "dir", "file_links": "file"}
_FORM_OF_ALIAS_KIND = {"file": FORM_FILE_LINKS, "dir": FORM_DIR_ALIAS}


def to_alias_kind(form: Optional[str]) -> str:
    """plan.form -> alias_kind 内部名(file/dir); 未知或 None -> ""(direct 无别名)。

    语义逐字等于历史字面量 ``{"dir_alias": "dir", "file_links": "file"}.get(form, "")``。
    """
    return _ALIAS_KIND_OF_FORM.get(form, "")


def to_form(alias_kind: Optional[str]) -> str:
    """alias_kind 内部名 -> plan.form(file_links/dir_alias); 空/未知 -> FORM_DIRECT。

    仅服务 plan.form 缺失的旧账反查兜底(plan 建账恒存 form, replace 保留)。语义逐字等于
    历史字面量 ``{"file": FORM_FILE_LINKS, "dir": FORM_DIR_ALIAS}.get(alias_kind or "",
    FORM_DIRECT)``。
    """
    return _FORM_OF_ALIAS_KIND.get(alias_kind or "", FORM_DIRECT)


def _units():
    """延迟绑定 relocate_units 模块(运行期取属性, 保留替身可 monkeypatch 语义)。"""
    from . import relocate_units as _u

    return _u


# ---------------------------------------------------------------- 账本: RelocateJob


@dataclass(frozen=True)
class RelocateJob:
    """一个在途迁移的登记值对象(state.json relocate.jobs.<job_id> 的镜像; P3 落账)

    两本账(§3.5): state 只由主循环线程写(auto-qb), guardian 只写自己的 journal ——
    本类只是判定侧读的那一份。字段口径与相位机同 §3.5; alias_kind: "file" | "dir" | ""
    (direct 无别名); scope 是**内容根目录**(作用域按「save_path == src 且内容根落在
    scope 内」判定, 不按 hash 列表 —— D7: 别名是作用域不是快照)。
    """

    job_id: str
    hashes: Tuple[str, ...]
    mover: str
    src: str
    dst: str
    scope: str
    alias_kind: str = ""
    alias_paths: Tuple[str, ...] = ()
    phase: str = PHASE_MOVING
    reason: str = ""
    # 设置位置发起时间(job 登记时刻; 与 setLocation 下发同一动作窗口, 供 WebUI「设置时间」展示)。
    # 旧 state 条目缺该字段 = 0.0(无处可考, 前端显示 "—", 不拿 updated_at 冒充)。
    created_at: float = 0.0
    armed_at: float = 0.0
    updated_at: float = 0.0
    resume_hashes: Tuple[str, ...] = ()
    # 恢复确认账(issue 26-11-14-1744 (1)+(2), 仿 tag_on 的账面挂法): resume_hashes 成员
    # 发起恢复后**仍未确认回到运行态**的余量(hash 集)与已消耗的补发次数。非空 = 恢复
    # 确认未闭合(每拍 _reconcile_resume_pending 对照 store 快照核对, 未回去的按退避补发,
    # 有界至穷尽); 穷尽后余量留存账上 = 「待恢复余量」挂账(面板展示接线在下一批)。
    # 跨轮持久(黄金法则 3): 随 job_to_dict/job_from_dict 走 state.json, 重启续跑不丢。
    # 旧 state 条目缺该字段 = 空账(历史 job 不进确认循环, 行为不变)。
    resume_pending: Tuple[str, ...] = ()
    resume_retries: int = 0
    attempts: int = 0
    last_error: str = ""
    # 执行计划快照(P3 落账, 供重启后继续执行与 P6 收尾): {form, link_kind, scope,
    # files: [[相对路径, 大小], ...]}。不进纯判定, 只作恢复用事实。
    plan: Optional[dict] = None
    # 是否已向 qB 下发过 setLocation(P3 落账, 供重启恢复判据消费): 账先落 state、指令后发
    # (§3.5.1), 两步之间崩溃时这一位仍是 False —— 「qB 从未收到搬迁」在 qB 侧与「下发了
    # 但没动静」不可分辨, 只有账上这一位能把两者分开, 重启据此补发一次而非静默等停滞超时。
    move_issued: bool = False
    # 待收尾标签镜像账(plan 26-11-04-1042 P3 收窄): 仅本 job **成功 add 过**标签后为 True。
    # 终态摘除只对曾 add 的 job 发 remove —— 从未 armed 的 failed/cancelled 不发多余 qB 写。
    # 旧 state 条目缺该位 = False(未加过); 不读 qB 标签反推, 账即事实源。
    tag_on: bool = False
    # 发起入口(web / rule / cli; 旧 state 条目缺失时回落 "unknown") —— 只作展示归属,
    # 不参与任何闸门判定。写入端在 relocate_execute(origin=...); web/rule 调用方各自传值,
    # cli 为保留值(当前树无 CLI 入口, 仅保证跨端落账口径一致)。
    origin: str = "unknown"
    # 成员收缩缺席计数账(R4, 计划 26-11-13-0448 §03 R4, D5): hash -> 连续缺席拍数。
    # 跨轮持久(黄金法则 3): 随 _set_job 走 job 记录落 state.json, 重启不清零 —— 否则
    # 重启落在「已确认删除, N 拍未满」的窗口会把计数清零, 收缩要多等一整轮 N 拍(宁慢,
    # 但账不能无端丢)。成员回归即复位(从账摘除); 收缩后条目随之摘除。
    absent_counts: Tuple[Tuple[str, int], ...] = ()

    @property
    def is_terminal(self) -> bool:
        return self.phase in TERMINAL_PHASES

    @property
    def inherited(self) -> tuple:
        """移交条目视图(单活任务模型 D4): plan.inherited 的归一形态(InheritedAlias 元组)

        旧任务收官为只读历史时, 其未完成的别名工作记录在新任务的 plan.inherited 上
        (随 state.json 持久, 重启可重建 —— 移交时旧 job.alias_paths 与 plan.files 冻结在
        条目里, 断点形态可由此反推, 无需独立进度账; 改指幂等由 retarget_alias 的
        skipped 面兜底)。空元组 = 无移交(常规首迁, 零行为差)。
        """
        return _units().inherited_entries_of(self.plan)

    @property
    def scope_covers_dir(self) -> bool:
        """作用域是否**覆盖整个目录**(目录别名形态才是)

        逐文件链接/直搬的 scope 只是 save_path(平铺内容根)或组自己的内容根 —— 别名只挂在
        组内文件上, **不会**把落进同目录的别组读写重定向到 T, 故作用域覆盖语义不成立。
        P7 真机实测(s3 步): 平铺逐文件链接组3 的 scope = 整个 save_path, 旧实现让
        scope_hit 把同目录别组(A/B)的组键解析到 T —— job 结束后 _buckets 用 S 键查不到,
        退化为「仅本次选中成员」→ 单成员 direct 误判(数据被搬走却不建链接, 组裂);
        finalize_members 同样会把同目录别组一并 setLocation 到 T。两处都靠本谓词收窄。
        """
        return (self.plan or {}).get("form") == FORM_DIR_ALIAS

    def touches(self, hashes: Sequence[str]) -> bool:
        """本组(这些 hash)是否被该 job 碰过(成员交集)"""
        return bool(set(self.hashes) & set(hashes))

    def covers_members(self, hashes: Iterable[str]) -> bool:
        """这些 hash 里是否有本 job 的成员(成员集单点: hashes ∪ plan.extra_members)

        extra_members 是收官时并入的前任成员(hash 串表, 脏条目跳过): 其账面仍在旧根,
        要靠本 job 的继承条目解析, 判成员时同样要认。hash 账不含 resume_hashes 与
        plan.deferred(它们不在 hash 账上); 延后成员若声明文件恰是本 job 的 plan 文件,
        由 covers_files 按文件表认领。
        """
        members = set(self.hashes)
        extras = (self.plan or {}).get("extra_members") or ()
        if isinstance(extras, (list, tuple, set, frozenset)):
            for h in extras:
                hv = h.get("hash") if isinstance(h, Mapping) else h
                if str(hv or ""):
                    members.add(str(hv))
        return bool(members & set(hashes))

    def covers_files(self, files: Any) -> bool:
        """这份文件表是否恰是本 job 的 plan 文件(集合恰等才 True)

        作用域登记表表达的是物理位置: 文件级链接只挂在 plan 文件上, 一颗种子的声明文件
        恰是这组文件, 它的数据就物理在 dst, 与它何时加入、是否在 hash 账上无关(别名窗内
        新增的同内容辅种因此照旧并组); 同 save_path、同内容根但文件不同的别组不属于本 job。
        plan.files 为空或坏形 -> False(无从按文件表判, 只剩 hash 账)。
        """
        own = _units()._file_set_of((self.plan or {}).get("files"))
        return own is not None and _units()._file_set_of(files) == own

    def covers(self, hashes: Sequence[str], files: Optional[Any] = None) -> bool:
        """这些 hash 或这份文件表是否属于本 job(作用域成员判据单点)

        files=None 表示调用方不知道文件表(如添加预检), 此时只看 hash。
        """
        return self.covers_members(hashes) or (files is not None and self.covers_files(files))

    def scope_hit(self, save_path: str, landing: str, *, hashes: Sequence[str], files: Optional[Any] = None) -> bool:
        """落点是否命中该 job 的作用域(src 匹配且 landing 落在 scope 内)

        hashes = 被解析种子的成员 hash(必填, 调用方显式表态; 空元组 = 已知不是任何 job
        的 hash 成员)。files = 它的声明文件表(可选; None = 未知, 只看 hash)。

        目录别名: 落在 scope 目录内(含等于)即命中 —— 整条链接重定向整目录, 谁落进去都
        被重定向, **不要求成员**。
        逐文件链接: 只认 landing **恰等于** scope(平铺组的内容根就是 save_path,
        它自己的成员才该并组), 子目录里的别组不命中; 且**必须属于本 job** —— hash 成员
        或 声明文件恰是本 job 的 plan 文件(covers; 作用域登记表表达的是物理位置, 见
        covers_files)。同 save_path、同内容根不等于本组成员: 同子文件夹里文件不同的
        别的辅种组不会被重定向。生产实测(issue 26-12-05-0530): 同文件夹多个辅种组
        批量迁移, 后发组的源位置被先发 job 的作用域解析成它的 dst。
        直搬(direct): **恒不命中** —— 没有建任何别名, 作用域不覆盖任何落点(P7 真机:
        组2 的直搬 job scope = 恶女目录, 旧逻辑把同目录的组1 也解析到 T, 组键漂移后
        _buckets 查不到组, 误判单成员直搬)。

        形态判据优先 alias_kind(落账字段, 历史/测试构造的 job 可能没有 plan), plan.form 兜底
        (经 to_alias_kind 单点)。单活任务模型(D4)追加**继承面**: 本 job 接管的前任作用域
        (移交条目)同样命中 —— 前任收官为只读历史后不再入活集, 其旧根上的成员账面(save_path
        仍记在旧根)必须经活任务的继承条目解析到本 job 的终位置, 组键才不裂(等价于旧模型里
        前任活着时的 scope_hit, 消费方 resolve_physical 无感)。继承条目按形态同款判: 目录
        条目不要求成员, 文件条目按 covers —— 文件表取**本 job** 的 plan.files(前任与本 job
        是同一组, 文件表相同; 不给继承条目加字段)。
        """
        _u = _units()
        if _u._norm(save_path) == _u._norm(self.src):
            kind = self.alias_kind or to_alias_kind((self.plan or {}).get("form"))
            if kind == "dir" and _u._within(self.scope, landing):
                return True
            if kind == "file" and _u._norm(landing) == _u._norm(self.scope) and self.covers(hashes, files):
                return True
        for entry in self.inherited:
            if _u._norm(save_path) != _u._norm(entry.src):
                continue
            if entry.alias_kind == "dir" and _u._within(entry.scope or entry.src, landing):
                return True
            if entry.alias_kind == "file" and _u._norm(landing) == _u._norm(entry.scope or entry.src) \
                    and self.covers(hashes, files):
                return True
        return False

    def blocks_relocation(self, hashes: Sequence[str], content_root: str) -> bool:
        """本 job 是否挡住对(这些 hash 组成的)组的再次迁移(§3.6 第 14 行 / S10; D15 收窄)

        D15 放行集 = 收尾窗 {armed, rewritten}: 同组再迁不再一刀切拦截(S5 未收尾再迁移的
        supersede 支线按此放行; 本期 S4 前半先收窄闸门, supersede 重定向本体在 S5 落地)。
        前段相位(moving/watching/moved)仍拦: 搬迁/建链在途时叠加第二次 setLocation 会互相
        覆盖, 链接套链接让旧 job 失效。

        作用域覆盖分支**只对目录别名成立**, 且对全部非终态相位(含 armed/rewritten)保留:
        目录别名是一条挂在内容根的 junction/symlink, 落入该目录的写入会被整体重定向到
        job 的目标 —— 别名建链在新链仍是第 3 步, dir_alias 形态字段就是别名形态记录, armed/
        rewritten 期间别名在位, 别组此刻再迁, 数据会穿链接搬进旧 job 的目标、混进旧 job 的
        删链门依赖集(P7 真机 S14b 实测依据不变)。逐文件链接只挂在组内文件上、不改变目录
        形态, 无重定向 hazard, 故不适用本分支; direct 单成员组同理(无别名即无链接可套)。
        单活任务模型(D4)追加**继承面**: 接管的目录别名(前任的 junction, 移交后仍挂在
        旧根)同样是整目录重定向 —— 别组此刻再迁进该作用域, 数据会穿继承别名混进本 job
        的目标与删链门依赖集, 与自有目录别名同款 hazard, 同款拦截。
        """
        if self.is_terminal:
            return False
        if self.touches(hashes):
            return self.phase not in FINALIZE_WINDOW_PHASES
        if (self.plan or {}).get("form") == FORM_DIR_ALIAS and _units()._within(self.scope, content_root):
            return True
        for entry in self.inherited:
            if entry.alias_kind == "dir" and _units()._within(entry.scope or entry.src, content_root):
                return True
        return False


# ---------------------------------------------------------------- 账本: RelocateSnapshot


@dataclass(frozen=True)
class RelocateSnapshot:
    """主循环发布的 job **只读快照**(WebUI 构建期消费, plan 26-11-04-1042 P0-1)

    - `jobs`: 全部 job 的只读视图(元组, 元素为 MappingProxyType 包住的 job dict)
    - `by_hash`: hash -> 该 hash 的**最佳 job**(非终态优先, 同态取 updated_at 最新)
    - `generation`: 每次内容变化 +1, 供 Web 侧判断快照是否换代

    Web 线程只读 `by_hash` 做 O(1) 成员判定; 不再遍历 `_jobs`, 也不再在构建期
    调 jobs_view()。发布动作只发生在主循环的 job 变更路径(register/_set/_start/_load)。
    """

    generation: int = 0
    jobs: Tuple[Mapping, ...] = ()
    by_hash: Mapping[str, Mapping] = field(default_factory=lambda: MappingProxyType({}))

    def job_for(self, torrent_hash: str) -> Optional[Mapping]:
        return self.by_hash.get(torrent_hash)
