"""relocate_facts: 事实采集单点(方案一地基(1), 批次 A)

本模块收敛两类只读事实:
- 事实包 dataclass: GroupFacts / AddFacts(从 relocate_units 原地搬移, units 顶部再导出,
  保持**同一个类对象**)。
- 清单可得性的显式表达 + 统一采集入口 collect_files(): 给定来源(job 账 / qB 现场文件表 /
  文件表回调), 产出 ManifestFact(files=真实名字元组 or None)。**清单不可得时显式 files=None**,
  调用侧不得再伪造 (name,) 单元素清单 —— 那会把「事实缺失」伪装成「清单可得」。

本批次只**提供**入口 API, 不切换三面调用(exec 删链门 / units 添加预检 / units 链门候选
各自造清单处) —— 切换留到后续 parallel/cutover 批次, 本批次零行为变化。
"""
from dataclasses import dataclass
from typing import Any, Mapping, Optional, Tuple

from .relocate_model import RelocateJob

# ---------------------------------------------------------------- 事实包(从 units 搬移)


@dataclass(frozen=True)
class GroupFacts:
    """一个组(同内容种子集合)的只读事实包 —— 由 relocate_mod 收集, 判定层只判定

    字段口径:
    - files: (相对路径, 大小) 元组(qB files API 口径, 正斜杠); 组内共享同一份物理
      文件, needed = 文件大小总和(一份拷贝)。
    - progresses/states: 与 hashes 同序的成员事实。
    - content_root_exclusive: 内容根恰好只含本组文件(目录别名的硬前提, §3.2); None =
      不可判定(目录不存在/读不了) —— 按不专属处理(保守)。
    - misc_entries/external_entries/qb_temp_entries: 内容根 listing 的归属分类
      (杂项 = 不属于任何种子, 含无主 .!qB 残留; 组外 = 属于别的种子, 含其未完成 .!qB
      —— 两者只进 notes: qB 逐文件搬运碰不到它们; qb_temp = 本组文件处于 .!qB
      未落定态, 唯一硬拦面, plan 26-11-02-0134)。
    - target_conflicts: 目标侧已存在的同名路径(任一命中 qB 就走 need_full_check)。
    - same_volume: 源/目标是否同卷(None = 不可判定, 按跨卷保守处理)。
    - target_free: 目标卷剩余字节(None = 不可判定 ⇒ space 闸门拒绝)。
    - same_fs_proved: 同机证明成立(P3 判据: assume_shared 直通 / E1 机器级缓存 passed /
      路径级证据 src 侧 D 级 positive; B′/visibility_only 弱证据正/负都不一锤定音, 降
      note 后照走执行链一次性强探测 —— 计划 26-11-04-0055 §03.1 + issue 26-11-07-0527
      R1#35; free-space 代理已退役为提示)。
    - same_fs_negative: 确定性不共享(路径级证据 **src 侧 D 级**判负)—— 未证明不再硬拦
      多成员组(P3 闸门重排, 执行链一次性强探测兜底), D 级判负仍然硬拦; B′ 级判负是
      弱证据, 降 note 交执行链强探测定夺, 不进本位(R1#35 同款逻辑)。
    - same_fs_note: 同机判定的告知性 note(assume_shared 越权/E1 凭据放行/判负详情/
      不可判定原因), evaluate_group 原样入 notes。
    - file_link_kind/dir_link_kind: alias_fs 能力探测 + 同卷判定后的可用形态(None = 不可用)。
    - jobs: 活跃 job 视图(模块侧给非终态; 这里仍自查终态)。
    - link_path_limit: 链接路径长度上限(Windows 260 / POSIX None)。
    """

    hashes: Tuple[str, ...]
    mover: str
    name: str
    save_path: str
    target: str
    files: Tuple[Tuple[str, int], ...]
    progresses: Tuple[float, ...] = ()
    states: Tuple[str, ...] = ()
    content_root_exclusive: Optional[bool] = None
    misc_entries: Tuple[str, ...] = ()
    external_entries: Tuple[str, ...] = ()
    qb_temp_entries: Tuple[str, ...] = ()
    target_conflicts: Tuple[str, ...] = ()
    target_unknown: bool = False
    target_not_dir: bool = False
    same_volume: Optional[bool] = None
    target_free: Optional[int] = None
    same_fs_proved: bool = False
    same_fs_negative: bool = False  # P3: src 侧 D 级判负(确定性不共享)—— 优先于 proved 的硬拦面; B′ 判负不入本位
    same_fs_note: str = ""  # P3: 同机判定告知性 note(assume_shared 越权/E1 凭据/判负详情), 原样入 notes
    capability_ok: bool = True
    capability_reason: str = ""
    file_link_kind: Optional[str] = None
    file_link_error: str = ""
    dir_link_kind: Optional[str] = None
    dir_link_error: str = ""
    jobs: Tuple[RelocateJob, ...] = ()
    link_path_limit: Optional[int] = None
    threshold: int = 8
    hard_max: int = 2000
    third_party_link_files: Tuple[str, ...] = ()
    hardlink_files: Tuple[str, ...] = ()
    third_party_dir_note: str = ""
    # 组内 AutoTMM 成员 hash(计划 26-11-05-0808 S1): auto_tmm=true 的成员 fastresume 无
    # qBt-savePath 键(N8 实测), 改写收尾对它不生效 => 有即整组拒迁(evaluate_group 闸门)
    auto_tmm_hashes: Tuple[str, ...] = ()
    # 源侧三态检查(0808 S1 继承 0546 机制1, 逐声明文件、深层天然覆盖): 只收「缺失」与
    # 「不可判定」两态; .!qB 孪生态并入 qb_temp_entries(复用既有 GATE_QB_TEMP, 不另造闸)
    source_missing_files: Tuple[str, ...] = ()  # 原名与 .!qB 孪生都不在(数据藏走 -> 零搬移假成功, E2.2)
    source_unknown_files: Tuple[str, ...] = ()  # exists 不可判定(容器映射 miss, D2 按 target_unknown 同款保守拒)
    # 从未开始下载的成员 hash(计划 26-12-01-0425 S1): progress==0 且该成员全量声明文件
    # 原名与 .!qB 孪生都 stat miss; 由 _group_facts 逐成员收集, 执行侧据此摘组。
    never_started_hashes: Tuple[str, ...] = ()


@dataclass(frozen=True)
class AddFacts:
    """precheck-add 的只读事实包: 添加对话框提交前的落点预检(§3.6 第 1/3/8/15 行)"""

    save_path: str
    name: str
    jobs: Tuple[RelocateJob, ...] = ()
    landing_is_link: bool = False
    landing_link_kind: Optional[str] = None
    landing_link_target: Optional[str] = None
    target_free: Optional[int] = None


# ---------------------------------------------------------------- 清单可得性 + 统一采集入口


@dataclass(frozen=True)
class ManifestFact:
    """清单可得性的显式事实: files = 真实名字元组(可得) or None(不可得)。

    None 是**一等事实**而非待填空值 —— 消费侧(删除链门依赖判定)按「不可得 => 保守」处理,
    禁止把 None 偷偷替换成 (name,) 单元素(那会把事实缺失伪装成清单可得, 误导精判放行)。
    """

    files: Optional[Tuple[str, ...]] = None

    @property
    def available(self) -> bool:
        return self.files is not None


_MISSING = object()


def _names_of(raw: Any) -> Optional[Tuple[str, ...]]:
    """原始清单 -> 名字元组; 不可得/坏形/裸名 -> None。

    接受三种来源形态: Mapping(qB 现场 file_map)、可迭代名字、可迭代 (名字, 大小) 二元组
    (job 账 plan.files)。**裸字符串不是清单** —— 返回 None, 绝不伪造 (name,)。
    """
    if raw is None or isinstance(raw, (str, bytes)):
        return None
    if isinstance(raw, Mapping):
        raw = raw.keys()
    try:
        out = []
        for item in raw:
            name = item[0] if isinstance(item, (list, tuple)) else item
            name = str(name or "").strip()
            if name:
                out.append(name)
    except (TypeError, ValueError):
        return None
    return tuple(out) or None


def collect_files(
    *,
    table: object = _MISSING,
    files_of: object = _MISSING,
    save_path: str = "",
    job: object = _MISSING,
) -> ManifestFact:
    """三面清单合成的**统一采集入口**(本批次只提供, 不切换调用)。

    - ``table=``: qB 现场文件表(Mapping 或名字序列) —— 对应 exec 删链门 ``_file_map``;
      ``table=None`` 表示现场取数失败 => files=None。
    - ``files_of=``: 文件表回调 ``files_of(save_path)`` —— 对应 units 链门候选 ``files_of``;
      回调缺席(None) => files=None。
    - ``job=``: job 账(取 plan.files) —— 账缺/坏形 => files=None。

    任一来源都只产出真实清单或 None; **不接受裸 name**, 故无法伪造 (name,)。无任何来源
    参数时显式返回 None(不可得)。
    """
    if table is not _MISSING:
        return ManifestFact(_names_of(table))
    if files_of is not _MISSING:
        if files_of is None:
            return ManifestFact(None)
        return ManifestFact(_names_of(files_of(save_path)))
    if job is not _MISSING:
        plan = getattr(job, "plan", None)
        raw = plan.get("files") if isinstance(plan, Mapping) else getattr(plan, "files", None)
        return ManifestFact(_names_of(raw))
    return ManifestFact(None)
