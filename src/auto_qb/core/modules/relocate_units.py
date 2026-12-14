"""relocate_units: 别名单元与迁移闸门的纯决策层(plan 26-10-18-1604 §3.2/§3.4/§3.6, 实施期 P2)

本文件是 P2「别名单元 + 闸门(只读)」的**纯函数单点**: 不触盘、不读 qB、不写 state ——
所有事实由调用方(relocate_mod)收集后经 GroupFacts/AddFacts 传入, 本文件只做判定。

两个入口:
- `plan(save_path, files, ...)`: 别名形态分流纯函数(§3.2 五行表)。按**组内文件数** F 分流:
  F < threshold ⇒ 逐文件链接; F >= threshold 且内容根是独立子目录且恰好只含本组文件
  ⇒ 目录别名(需显式确认); 平铺/目录不专属 ⇒ 逐文件链接; F > hard_max 且不能用目录
  别名 ⇒ 拒绝。**长路径能力校正先于阈值生效**(§3.2「能力校正」/T6): 文件级符号链接
  路径 >= link_path_limit(Windows 260)建不出来时, 若内容根是目录且其路径 <260 且
  目录专属 ⇒ 改为提议目录别名, 否则拒绝 —— 绝不静默降级成「不建链接」。
- `evaluate_group(facts)` / `evaluate_add(facts)`: 闸门判定(§3.1 拒绝行 + §3.6 影响面),
  产出与 WEB 回执同形的 item dict(cls 三分流 ok/confirm/blocked + reasons + notes)。

单成员组(只有 1 个种子引用这些文件)不需要别名: qB 直接搬完 save_path 就是 T,
没有第二个种子还指着 S —— 阈值与链接能力对单成员组一律不参与判定(§3.2「阈值只对
多成员组生效」), plan(multi_member=False) 直接给 direct。

相位机与 job 登记(§3.5): RelocateJob 是 state.json 里 relocate.jobs.<job_id> 的
**值对象镜像**(P3 执行体落账, P6 guardian 对账消费); 本文件只定义终态判定与
「挡不挡这次迁移」的谓词, 不建不删 job。
"""
import os
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import Any, Callable, Collection, Iterable, Mapping, Optional, Sequence, Tuple

# 判定面归一单点的 no-fold 分支取 infra.utils.path_normalize(core -> infra 正向依赖;
# infra 不回依 core, 无环)。path_normalize 本体仍是斜杠归一的单一实现, 本文件不复制。
from ...infra import utils

# ---------------------------------------------------------------- 公共名单(S5-2 接口守卫)

# __all__ = 本文件对外公共 API 的显式名单单点: 族外(qbapi/webui)只准消费名单内公开名,
# 下划线名一律不进(跨界私有引用由 tests/test_relocate_interface_guard.py P2 判红)。
# 本文件是 relocate 家族的纯决策层, 顶层非下划线名即公共面, 按区段全量收录(宁可全勿缺:
# 漏名不会红但会失真); __all__ 只影响 `import *`, 常规 from-import 不受限。
__all__ = [
    # 别名形态与预检分流
    "FORM_DIRECT",
    "FORM_FILE_LINKS",
    "FORM_DIR_ALIAS",
    "FORM_REJECT",
    "CLS_OK",
    "CLS_CONFIRM",
    "CLS_BLOCKED",
    "PROBE_GATE_PROBING_KEY",
    # 闸门 id(稳定字符串, 前端/测试按 id 消费)
    "GATE_GONE",
    "GATE_DISABLED",
    "GATE_UNFINISHED",
    "GATE_ALIAS_BUSY",
    "GATE_INCOMPLETE",
    "GATE_MOVING",
    "GATE_TARGET_CONFLICT",
    "GATE_TARGET_UNKNOWN",
    "GATE_TARGET_TYPE",
    "GATE_QB_TEMP",
    "GATE_SPACE",
    "GATE_SAME_FS",
    "GATE_PLATFORM",
    "GATE_HARDLINK",
    "GATE_THIRD_PARTY_LINK",
    "GATE_FORM",
    "GATE_CANCEL_ALIAS_LEFT",
    "GATE_AUTO_TMM",
    "GATE_BACKEND",
    "GATE_BT_BACKUP",
    "GATE_NESTED",
    "GATE_SOURCE_MISSING",
    "GATE_SOURCE_UNKNOWN",
    "GATE_ANCHOR_COLLISION",
    # 相位机与账面版本/保留策略
    "PHASE_MOVING",
    "PHASE_WATCHING",
    "PHASE_MOVED",
    "PHASE_ARMED",
    "PHASE_REWRITTEN",
    "PHASE_DONE",
    "PHASE_FAILED",
    "PHASE_CANCELLED",
    "PHASE_SUPERSEDED",
    "DONE_HISTORY_KEEP",
    "RESUME_RETRY_MAX",
    "TERMINAL_PHASES",
    "FINALIZE_WINDOW_PHASES",
    "PENDING_TAG_PHASES",
    "LEGACY_PHASE_MAP",
    # 展示状态派生
    "DISPLAY_MOVING",
    "DISPLAY_PENDING_FINALIZE",
    "DISPLAY_DONE",
    "DISPLAY_FAILED",
    "DISPLAY_CANCELLED",
    "DISPLAY_SUPERSEDED",
    "DISPLAY_FOREIGN",
    "MOVING_PHASES",
    "PENDING_PHASES",
    "display_state_of_phase",
    # 外部旧路径种子(计划 26-11-20-0434; kind 词表单点 —— 侦测面与 WebUI 投影层共用)
    "FOREIGN_KIND_A",
    "FOREIGN_KIND_B",
    "FOREIGN_KIND_MISMATCH",
    # 状态/探测判定谓词
    "is_complete_state",
    "TAG_PROBE",
    "is_probe_torrent",
    # 旧路径闸门建链锚与成员视图(计划 26-12-04-0004)
    "linked_job_of",
    "known_member_hashes_of",
    "link_position_of",
    # 路径纯函数与到位判定
    "at_dst",
    "all_at_dst",
    "never_started_of",
    "deferred_entries_of",
    "deferred_hashes_of",
    "layout_of",
    # 别名单元计划与组闸门判定
    "RelocateUnitPlan",
    "plan",
    "InheritedAlias",
    "inherited_entries_of",
    "RelocateJob",
    "GroupFacts",
    "nested_target_on",
    "evaluate_group",
    "evaluate_group_unit",
    "AddFacts",
    "evaluate_add",
    # 同卷证明
    "same_volume_proof",
    # job 落账与恢复(P3/P6)
    "job_id_for",
    "job_to_dict",
    "job_from_dict",
    "RelocateSnapshot",
    "job_rank",
    "content_root_of",
    "foreign_gate_passes",  # 外部候选门内容根预筛(计划 26-11-21-1600 B1)
    "foreign_same_group_of",  # foreign B1 同组识别独立权威(issue 26-12-14-2023, 第6踩根治)
    "resolve_physical",
    # 停滞判据与执行期恢复
    "STALL_OK",
    "STALL_WARN",
    "STALL_FAILED",
    "stall_verdict",
    "RECOVER_POLL",
    "RECOVER_RESUME",
    "RECOVER_STALLED",
    "recover_exec_phase",
    # 收尾窗对账表
    "ACT_WAIT",
    "ACT_REBUILD",
    "ACT_VERIFY",
    "ACT_ENSURE_DAEMON",
    "ACT_FAIL_TERMINAL",
    "ACT_FAIL_SUSPECT",
    "ACT_FAIL_STALE",
    "REBUILD_MAX_ATTEMPTS",
    "REBUILD_BACKOFF",
    "DAEMON_RESPAWN_BACKOFF",
    "DAEMON_HEARTBEAT_MAX_AGE",
    "ensure_daemon_action",
    "reconcile",
    "rebuild_exhausted_hint",  # rebuild_exhausted 人读提示分流(issue 26-12-05-0530)
    # 核验与删链门(S4 后半)
    "REASON_VERIFY_FAILED",
    "REASON_CHAIN_DEPS",
    "REASON_FINALIZED",
    "REASON_MEMBERS_GONE",
    "ABSENCE_SHRINK_ROUNDS",
    "absence_shrink",
    "under_alias_root",
    "file_alias_intersects",
    "alias_roots_of",
    "relocating_hashes_of",
    "resuming_hashes_of",
    "chain_gate_hits",
    # 组内身份/删链门依赖权威(计划 26-12-12-2211): 四个判定面消费同一结构化裁决
    "alias_dependency_of",
    "TEXT_ADD_ALIAS_KEEP",
]

# ---------------------------------------------------------------- 常量

# 别名形态(与 alias_fs 的链接形态字符串并列使用; 进 state/界面, 不随代码改名)
FORM_DIRECT = "direct"  # 单成员组: qB 自己搬, 不建任何链接
FORM_FILE_LINKS = "file_links"  # 逐文件链接(同卷硬链接 / 跨卷 symlink)
FORM_DIR_ALIAS = "dir_alias"  # 目录别名(Windows junction / 目录 symlink)
FORM_REJECT = "reject"  # 拒绝(不迁移, 零副作用)

# 预检三分流(与跳检预检同类; confirm = 需用户在确认框显式点头才执行)
CLS_OK = "ok"
CLS_CONFIRM = "confirm"
CLS_BLOCKED = "blocked"

# 「探测中」gate 回执的机器判别键(S2 异步化, 计划 26-11-10-2350 §03 落点段): 探测闸
# 未命中分支的回执 item 带 item[PROBE_GATE_PROBING_KEY] is True, cls 仍是 blocked(与
# evaluate_group blocked item 同形, 走 blocked 通道: 本轮不建账不 setLocation)。消费面:
# T3 verdict 重放按它识别「探测又入队」、T4 web 两段回执按它出受理段; 与闸内其余 blocked
# (缓存 failed / env=True 失败 / qb_conf 缺失, 均无此键)机器可区分。
PROBE_GATE_PROBING_KEY = "probing"

# 闸门 id(稳定字符串: 测试与前端按它断言, 改文案不改 id)。执行侧一次性回执 gate
# (param/unavailable/pause_failed/dry_run/cost 等内联字面量)历来字面量属基线豁免, 不收进本块。
GATE_GONE = "gone"  # 种子已不在客户端
GATE_DISABLED = "disabled"  # relocate.enabled=false(纵深防御, 路由层已 403)
GATE_UNFINISHED = "unfinished"  # 已有未收尾迁移碰本组(§3.6 第 14 行 / S10; D15 收窄后只拦前段相位)
GATE_ALIAS_BUSY = "alias_busy"  # S5 搬前预检加项: 前任别名重建可行性(句柄占用)探测未过, 整体拒绝(D20)
GATE_INCOMPLETE = "incomplete"  # 组内存在未完成成员(progress < 1)
GATE_MOVING = "moving"  # 成员正处于 qB 搬迁态(state 含 moving)
GATE_TARGET_CONFLICT = "target_conflict"  # 目标已存在同名内容(qB 会走全量校验)
GATE_TARGET_UNKNOWN = "target_unknown"  # 目标路径存在性不可判定(容器映射 miss)
GATE_TARGET_TYPE = "target_type"  # 目标路径已存在但不是目录(qB 无法在其下创建内容, R2 #3)
GATE_QB_TEMP = "qb_temp"  # 本组文件处于 .!qB 未落定态(外组/无主 .!qB 降 notes: qB 逐文件搬运碰不到, plan 26-11-02-0134)
GATE_SPACE = "space"  # 目标卷剩余不足 / 不可判定
GATE_SAME_FS = "same_fs"  # 确定性不共享(路径级证据判负, P3; 未证明不再硬拦 —— 执行链强探测兜底)
GATE_PLATFORM = "platform"  # §3.3 能力矩阵不支持(跨 OS 容器 / 无链接能力)
GATE_HARDLINK = "hardlink"  # 组文件是第三方硬链接(st_nlink > 1, D11 拒迁)
GATE_THIRD_PARTY_LINK = "third_party_link"  # 组文件是第三方文件级链接(D11 拒迁)
GATE_FORM = "form"  # 形态分流本身的拒绝/需确认(plan() 产出)
GATE_CANCEL_ALIAS_LEFT = "cancel_alias_left"  # 撤销中止: 残留别名未删净不清账(清账即失管; exec 侧一次性回执, R1#25 口径; D6 后无搬回危险)
# fastresume 收尾链(计划 26-11-05-0808 S1)五闸(§3.1 预检行; 嵌套/三态继承 0546 机制判定):
GATE_AUTO_TMM = "auto_tmm"  # 组内有 AutoTMM 成员(fastresume 无 qBt-savePath 键, N8 实测, 改写不生效)
GATE_BACKEND = "backend"  # qB fastresume 存储后端非 Legacy(部署矩阵 E 格: SQLite 无 fastresume 文件, D2/D4 fail-fast 禁用)
GATE_BT_BACKUP = "bt_backup"  # BT_backup 路径未配置/不可达不可写(部署矩阵 D 格)
GATE_NESTED = "nested"  # 嵌套目标: 形态分治 R1-R5(计划 26-11-07-1300)—— DIR_ALIAS 内容根互嵌硬拦 / 在途 job 作用域与目标拦 / 嵌旧声明源 confirm / FILE_LINKS 深嵌 note
GATE_SOURCE_MISSING = "source_missing"  # 源侧三态之缺失: 声明文件原名与 .!qB 孪生都不在(0546 机制1/E2.2 零搬移假成功)
GATE_SOURCE_UNKNOWN = "source_unknown"  # 源侧三态之不可判定: exists 探测判不了(容器映射 miss, 保守拒同 target_unknown 口径)
GATE_ANCHOR_COLLISION = "anchor_collision"  # 搬迁锚点与目标位置同路径(执行侧一次性回执): 按它建账会让别名链接到它自己(issue 26-12-05-0530)

# job 相位机(计划 26-11-05-0808 S4 相位模型重定义; 主干单向推进, 旁支 terminal):
# 前段(搬迁+建链)三相位保留 —— 新链流程结构不变(setLocation 搬迁 -> 目标校验 -> 建别名
# -> 武装), 武装后进入收尾窗 {armed, rewritten}: armed = 别名在位、成员经别名做种、
# journal 改写账 pending(等 qB 下线窗口); rewritten = 回收 daemon 已把全体成员 fastresume
# 双键改写落盘(journal 相位翻 rewritten), 等 qB 重启加载新路径后由主循环核验+删链推进。
# 旧收尾窗三相位 removing/removed/finalizing(删别名 -> missingFiles -> ACT_FINALIZE 归位)
# 整链退役(0420 证伪); 旧账里的这三个值由 job_from_dict 前向映射到 armed(非终态不丢现场)。
PHASE_MOVING = "moving"
PHASE_WATCHING = "watching"  # moving 的长耗时变体: 仍在搬, 只降频提示, 不判失败
PHASE_MOVED = "moved"
PHASE_ARMED = "armed"
# 与 relocate_journal.PHASE_REWRITTEN 同值配对(协议 owner 在 journal 侧, daemon 写;
# 本侧是相位机判定用镜像 —— 不互相 import, 避免 core/modules <-> infra 反向依赖)
PHASE_REWRITTEN = "rewritten"
PHASE_DONE = "done"
PHASE_FAILED = "failed"
PHASE_CANCELLED = "cancelled"
# 只读历史态(单活任务模型 D4/D5, 计划 26-11-15-2340 §03.2): 同组续迁发起瞬间旧任务收官
# 为 superseded —— 不可再推进(相位机不派发)、不可撤销(终态守卫)、无单独删除入口,
# 其未完成的别名工作整体移交新任务(plan.inherited); 记录随新任务存在而保留, 随新任务
# 整链消亡。journal 侧同值入 STOP_PHASES(daemon 即时退休, 前任 spec 不再驱动改写)。
PHASE_SUPERSEDED = "superseded"
# 单活任务模型旧账迁移的幂等识别(计划 26-12-13-2231, model_version 退役):
# 迁移器不再靠私有版本标记, 改靠 plan.superseded_from 在场识别 legacy 账 —— 转换后该字段
# 被摘除(_migrate_convert), 重跑即零动作, 数据驱动幂等。版本变更统一走 state.schema_version。
# 成功记录滚动保留条数(D3 拍板 + Q11 修正, 计划 26-11-15-2340 §03.4): done 终态账自动
# 滚动保留最近 20 条, 更老的经整链清理基元消亡; failed/cancelled 永不自动清(Q11: 批量
# 搬迁不得冲掉失败账), superseded 随接管任务整链消亡不经本计数。常量非配置键(保留策略
# 是产品决策不是用户调参面, 与 REBUILD_MAX_ATTEMPTS 同形态)。
DONE_HISTORY_KEEP = 20
# 恢复确认账的补发上界(issue 26-11-14-1744): 机制侧消费在 relocate_lifecycle(退避补发/
# 穷尽挂账), webui 展示面借同一常数区分「恢复确认中 / 不再补发」。原为 lifecycle 私有名
# _RESUME_RETRY_MAX(S5-2 跨界私有清除): 展示面 import 下划线名属跨层私有引用, 迁 units
# 公开名 —— 机制与展示同源一份, 改值只在这里(非配置键, 与 REBUILD_MAX_ATTEMPTS 同形态)。
RESUME_RETRY_MAX = 3
TERMINAL_PHASES = frozenset({PHASE_DONE, PHASE_FAILED, PHASE_CANCELLED, PHASE_SUPERSEDED})
# 收尾窗口(D16 变更承重): armed/rewritten 期间数据已在新位置、成员经别名做种 —— 此窗口内
# 往旧根添加非本组种子, 其 save_path 记在旧根, 会成为删链门(等值 OR 前缀)的永久依赖,
# 别名将永不删; evaluate_add 的 confirm 是唯一预防面(§3.6 第 8 行 / D16)。
FINALIZE_WINDOW_PHASES = frozenset({PHASE_ARMED, PHASE_REWRITTEN})
# qB 待收尾标签镜像窗口(计划 26-11-04-1042 P3): 收尾窗全程算「待收尾」, 标签在 armed 时
# 加上、进入终态时摘除; 标签只写不读, 迁移状态判定仍只认 state。(与 FINALIZE_WINDOW_PHASES
# 同集: 收尾窗相位机重定义后标签窗口自动跟随, 保留独立名字以维持镜像语义的可读性。)
PENDING_TAG_PHASES = frozenset(FINALIZE_WINDOW_PHASES)

# ---- 展示状态派生(I3 单点, 计划 26-11-15-2340 §03.4「phase 是派生视图」) ----
# phase -> 展示状态词的归并规则**只在本节一份**: 各消费面(webui views_relocate.state_of_phase
# 等)一律调 display_state_of_phase, 不再各自维护归并表(旧 views_relocate 的 MOVING_PHASES/
# PENDING_PHASES 本地副本已收编于此)。词表值随前端消费(decorate.js RELOCATE_STATE_TEXT),
# 改值须同步前端词表。journal 侧的 STOP_PHASES(infra, 不反向 import core)与本文件
# TERMINAL_PHASES 的同值配对由 tests/test_relocate_journal_merge.py 钉扎。
DISPLAY_MOVING = "moving"  # 进行中(moving/watching)
DISPLAY_PENDING_FINALIZE = "pending_finalize"  # 待收尾(moved/armed/rewritten)
DISPLAY_DONE = "done"
DISPLAY_FAILED = "failed"
DISPLAY_CANCELLED = "cancelled"
DISPLAY_SUPERSEDED = "superseded"  # 被接管(只读历史)
# 外部旧路径种子通知态(T5/S5, 计划 26-11-20-0434): **非相位派生** —— display_state_of_phase
# 不产出本值, ForeignMixin 呈现投影(views_relocate.foreign_member)直接置值; 词值随前端消费
# (decorate.js RELOCATE_STATE_TEXT.foreign), 改值须两端同步。
DISPLAY_FOREIGN = "foreign"
# 外部旧路径种子的类别词表(relocate.foreign.notified 账 kind 字段; 侦测面落账与 WebUI 面板
# 分流共用本单点 —— T5 呈现层只取 B/mismatch, A 已被纳入收尾由 job 标注面接管)
FOREIGN_KIND_A = "A"  # 活跃 job 作用域命中(收尾窗内到达; 零破坏纳入收尾)
FOREIGN_KIND_B = "B"  # 终态账旧根命中(收尾完成后到达; 只通知)
FOREIGN_KIND_MISMATCH = "mismatch"  # 清单不一致(D4: 只告警不处置)
# 前段相位/收尾窗相位两个派生中间集(展示归并的输入; 相位机判定面不消费 —— 判窗一律
# 走 FINALIZE_WINDOW_PHASES 单点, 本集只服务「展示状态」这一个派生)。
MOVING_PHASES = frozenset({PHASE_MOVING, PHASE_WATCHING})
PENDING_PHASES = frozenset({PHASE_MOVED, PHASE_ARMED, PHASE_REWRITTEN})


def display_state_of_phase(phase: str) -> str:
    """job 相位 -> 展示状态词(未知/缺相位按 moving: 旧 state 条目补丁口径, 行为与旧
    views_relocate.state_of_phase 逐值一致 —— 含旧账 removing/removed/finalizing 直入
    未知支落 moving 的既有口径; 走 job_from_dict 的账已前向映射, 未知支只接账外杂值)"""
    p = str(phase or PHASE_MOVING)
    if p in MOVING_PHASES:
        return DISPLAY_MOVING
    if p in PENDING_PHASES:
        return DISPLAY_PENDING_FINALIZE
    if p == PHASE_DONE:
        return DISPLAY_DONE
    if p == PHASE_FAILED:
        return DISPLAY_FAILED
    if p == PHASE_CANCELLED:
        return DISPLAY_CANCELLED
    if p == PHASE_SUPERSEDED:
        return DISPLAY_SUPERSEDED
    return DISPLAY_MOVING


# 旧账相位前向映射(S4 迁移口径: 运行中的旧 job 遇新代码按终态/非终态映射):
# removing/removed/finalizing 都是旧链收尾窗非终态 -> 统一映射回 armed —— 别名在的照常
# 对账, 已删的由对账 ACT_REBUILD 重建(重建路径幂等), 改写账 pending 交回收 daemon 接管;
# 终态(done/failed/cancelled)与前段(moving/watching/moved)原样保留。
LEGACY_PHASE_MAP = {
    "removing": PHASE_ARMED,
    "removed": PHASE_ARMED,
    "finalizing": PHASE_ARMED,
}

# ---------------------------------------------------------------- 状态判定纯函数

# 单成员搬迁免暂停的过渡态排除集(计划 26-11-14-1741 §03): 这些 state 即使 is_complete=True
# 也不算完成态(校验/移动/元数据等过渡态)。口径参照 fuse_mod._NON_COMPLETE_STATES, 在 relocate
# 侧独立持有单点 helper, 不跨模块引用他处私有常量。
_TRANSITION_EXCLUDED_STATES = frozenset(
    ("checkingDL", "checkingUP", "checkingResumeData", "moving", "allocating", "metaDL", "forcedMetaDL")
)


def is_complete_state(rec: Any) -> bool:
    """搬迁免暂停的完成态判定(计划 26-11-14-1741 §03)

    口径: ``state_enum.is_complete``(qbittorrentapi: uploading/stalledUP/checkingUP=True;
    downloading/error/missingFiles/moving=False)且原始 state 不在过渡态排除集
    {checkingDL, checkingUP, checkingResumeData, moving, allocating, metaDL, forcedMetaDL}
    —— 排除集口径参照 fuse _NON_COMPLETE_STATES, 在 relocate 侧独立持有, 不跨模块引用私有常量。
    checkingUP 是 is_complete=True 与排除集的唯一分歧态(校验中完整性存疑, 仍走暂停);
    checkingDL 的 is_complete=False 与排除集方向一致。
    """
    state_enum = getattr(rec, "state_enum", None)
    if state_enum is None or not getattr(state_enum, "is_complete", False):
        return False
    state = str(getattr(rec, "state", "") or "")
    return state not in _TRANSITION_EXCLUDED_STATES


# ---------------------------------------------------------------- 探测种子判定(S5-2 跨界清除)

# 探测种子隔离标签(R1: tag 隔离 + 启动扫描兜底都按它)。定义迁自 relocate_probe(S5-2):
# qbapi 的 D16 豁免只经 is_probe_torrent 谓词消费, 不再跨界 import probe 取常量; probe
# 改从本文件取值(relocate_probe 的钉扎测试值不变)。
TAG_PROBE = "aqb-probe"


def is_probe_torrent(rec: Any) -> bool:
    """探测种子判定(qbapi D16 删种拦截的豁免单点): rec.tags_set 含探测标签 TAG_PROBE

    表达式逐字收编自 qbapi._relocate_delete_blocked 原行内判定(收口评审 #5): 探针是
    relocate 自造自删的种子, save_path 可能落在活动别名根下, 拦截会让探测清理的
    deleteFiles 永远失败(探针滞留 qB 每次启动重复告警)—— 按 tag 单判豁免是最小方案
    (TAG_PROBE 是普通用户标签可被伪造, 伪造者本有 qB WebUI 直删通路, 口径全文见
    qbapi docstring)。rec 无 tags_set 属性(旧形态替身)按非探针。
    """
    return TAG_PROBE in (getattr(rec, "tags_set", None) or frozenset())


# ---------------------------------------------------------------- 路径纯函数


def _norm(path: str, fold_case: bool = True) -> str:
    """路径归一**单点**(计划 26-11-15-2340 刀2/I5: 全仓 relocate 判定面的斜杠/大小写归一
    只在本函数一份, 大小写模式为显式参数, 单点外无 normcase/path_normalize 判定散布):

    - fold_case=True(默认, 作用域/谓词口径): 叠加 os.path.normcase 平台折叠(§3.3:
      POSIX 大小写敏感 / Windows 不敏感, 按 os.name 取向, 组键解析后仍需 normcase 兜底)。
      normcase 在 Windows 上的分隔符是反斜杠 —— 归一后再折回正斜杠, 让比较与平台无关
      (POSIX 无影响; 反斜杠作合法文件名字符的 POSIX 边角场景不在此判定域内)。
    - fold_case=False(执行侧等值口径): 仅统一斜杠并压缩冗余斜杠(infra.utils.path_
      normalize 单一实现), 保留大小写与词法形态 —— qB 快照 save_path 与 job.dst 等值
      判定用: 大小写病态形态按原样不等, 落保守分支(_startup_reconcile_one 口径, R4:
      迁移到单点时不放宽)。

    与 group_key_of 的 path_normalize 分层: 那里保持词法形态做组键, 这里是判定面比较口径。
    """
    p = (path or "").replace("\\", "/")
    if not fold_case:
        return utils.path_normalize(p)
    n = os.path.normcase(os.path.normpath(p))
    return n.replace("\\", "/")


def at_dst(save_path: str, dst: str, *, fold_case: bool = False) -> bool:
    """单成员「到位判定」单点(计划 26-11-15-2340 刀2: 6 个到位判定变体并一): save_path
    是否恰等于 dst(等值比较, 归一走 _norm 显式口径)。

    - fold_case=False(默认, 执行侧口径): qB 快照(store 镜像, 即 qB 现值)与 job.dst 等值
      —— _recover/_member_at_dst/_all_at_dst/幂等 skip 同口径, 不折叠(病态形态保守);
    - fold_case=True: 作用域/组级幂等口径(evaluate_group 幂等分支)。

    「store 镜像 vs qB 现值」维度不在本判定 —— store 快照即 qB 现值的镜像, 分野在取数面
    (调用方传 rec.save_path 还是 mover.save_path), 判定本体只有等值比较这一份。
    """
    return _norm(save_path, fold_case) == _norm(dst, fold_case)


def all_at_dst(save_paths: Iterable[str], dst: str, *, fold_case: bool = False) -> bool:
    """全组「到位判定」单点(逐成员 at_dst; 空集通过 —— 与执行侧 _all_at_dst 空转语义一致)"""
    return all(at_dst(sp, dst, fold_case=fold_case) for sp in (save_paths or ()))


def never_started_of(
    progress: Any,
    declared_files: Iterable[str],
    missing_files: Iterable[str],
    unknown_files: Iterable[str] = (),
    qb_temp_files: Iterable[str] = (),
) -> bool:
    """「从未开始下载」纯判定(计划 26-12-01-0425 S1, P1 实测排除 fastresume 判据)

    判据 = progress 恰为 0 **且** 非 unwanted 的声明文件全量在源盘 stat miss —— 原名与
    ``.!qB`` 孪生两条名字都不在(三态收集由 relocate_plan._source_three_states 单点完成,
    本函数不触盘、不读 qB、不读 fastresume)。任一文件在盘 / 处于 .!qB 态 / 不可判定
    ⇒ 不是未开始, 回落到整组迁移既有闸门(E2.2 账面完成但文件全 miss 仍走 GATE_SOURCE_MISSING)。
    空声明文件表按 False 保守处理(读不到文件表不是「未开始」的证据)。
    """
    try:
        p = float(progress)
    except (TypeError, ValueError):
        return False
    if p != 0:
        return False
    declared = {str(n) for n in (declared_files or ()) if str(n or "")}
    if not declared or unknown_files or qb_temp_files:
        return False
    return {str(n) for n in (missing_files or ())} == declared


def deferred_entries_of(plan: Optional[dict]) -> tuple:
    """job.plan[\"deferred\"] 的归一视图(延后执行清单, 计划 26-12-01-0425 S3)

    形状: ({\"hash\": str, \"target\": str, \"src\": str}, ...) —— 坏条目逐条跳过。
    随 job.plan 经 job_to_dict/job_from_dict 走 state.json, 跨轮持久; 不在 job.hashes
    里但仍是本组成员(删链门豁免 F1 与终态补发 F2 都消费本视图)。
    """
    raw = (plan or {}).get("deferred")
    if not isinstance(raw, (list, tuple)):
        return ()
    out = []
    for e in raw:
        if not isinstance(e, dict):
            continue
        h = str(e.get("hash") or "").strip()
        target = str(e.get("target") or "").strip()
        if not h or not target:
            continue
        out.append({"hash": h, "target": target, "src": str(e.get("src") or "")})
    return tuple(out)


def deferred_hashes_of(plan: Optional[dict]) -> frozenset:
    """延后执行成员的 hash 集(删链门成员豁免集合的 union 面, F1)"""
    return frozenset(e["hash"] for e in deferred_entries_of(plan))


def _join(save_path: str, rel: str) -> str:
    """save_path + qB 风格相对路径(正斜杠)拼接(纯字符串, 不触盘)"""
    base = save_path.replace("\\", "/").rstrip("/")
    return f"{base}/{rel.strip('/')}" if rel else base


def _within(scope: str, path: str, *, fold_case: bool = True) -> bool:
    """「path 落在 scope 目录内(含等于)」根内谓词**单点**(计划 26-11-15-2340 刀2: 4 份
    「落点在根内」判定合一 —— units._within/under_alias_root/执行侧 _rel_under 前缀面/
    plan 侧内容根前缀面全部收编于此或经 _rel_under 取尾段); 归一走 _norm 单点,
    前缀以分隔符为界(前缀同串的兄弟目录不误伤)。

    fold_case=True(默认): 作用域/删链门平台折叠口径; False: 执行侧词法口径(不折叠)。
    """
    s, p = _norm(scope, fold_case), _norm(path, fold_case)
    if not s:  # 防御支: _norm 底层 normpath 恒返回 ".", 现实调用不可达; 契约由 _norm 替身直驱用例钉住(issue 26-11-05-0200)
        return False
    return p == s or p.startswith(s + "/")


def _rel_under(path: str, base: str, *, fold_case: bool = True) -> Optional[str]:
    """path 相对 base 的尾段(单点, 双口径; 计划 26-11-15-2340 刀2: units 与执行侧同名
    双实现合一): 相等 -> ""; 不在 base 之下(含空 path/空 base) -> None(执行侧「账不自洽」
    形态沿用 —— 评审 minor-1: 空串输入不得被并入相等支, 否则消费面 rel is None 的账不
    自洽守卫(_repoint_inherited 跳过改指交人)对空 alias_path 失效, 会把链接 retarget 到
    dst 根本身)。

    - fold_case=True(默认): 比对走 _norm 平台折叠口径, 截取按「归一形测长、原形取尾」
      —— 现实输入(precheck-add 的 save_path/name 词法拼接)不含 normpath 可折叠段,
      归一前后长度恒一致, 尾段大小写得以保留; 防御支(折叠发生)返回 ""(调用侧 actual
      退化为根本身, 不伪段)。
    - fold_case=False: 归一形(path_normalize 口径)取尾, 保留大小写 —— 执行侧改指换算
      (_repoint_inherited/_scope_rel)与 plan 侧内容根前缀面用。
    """
    n_p, n_b = _norm(path, fold_case), _norm(base, fold_case)
    if n_p == n_b:
        return ""
    if not n_p or not n_b or not n_p.startswith(n_b + "/"):
        return None
    if not fold_case:
        return n_p[len(n_b) + 1:]
    tail = len(n_p) - len(n_b) - 1
    raw = path.replace("\\", "/").rstrip("/")
    if 0 < tail <= len(raw) and len(raw) == len(n_p):
        return raw[-tail:]
    return ""


def _too_long(path: str, limit: Optional[int]) -> bool:
    """路径长度是否达到链接创建上限(实测: 259 可建, 260 起一律 WinError 1314)"""
    return limit is not None and len(path) >= limit


def layout_of(save_path: str, files: Sequence[str]) -> Tuple[bool, str]:
    """内容布局判定(§3.2) -> (flat, content_root_rel)

    - flat=True:  所有文件直接铺在 save_path 下(NoSubfolder/单文件平铺) —— 内容根就是
                  save_path 本身, **整目录别名一律不提供**(§3.2, D8)。
    - flat=False, rel="":  文件跨多个顶层段(混合布局) —— 无单一专属内容根, 目录别名不可用。
    - flat=False, rel=<段>: 唯一顶层子目录, 内容根 = save_path/<段>(目录别名候选)。
    """
    segs = [str(f).replace("\\", "/").strip("/") for f in files if str(f).strip()]
    if not segs:
        return True, ""
    if all("/" not in s for s in segs):
        return True, ""
    firsts = {s.split("/", 1)[0] for s in segs}
    if len(firsts) == 1:
        return False, next(iter(firsts))
    return False, ""


# ---------------------------------------------------------------- 别名单元计划


@dataclass(frozen=True)
class RelocateUnitPlan:
    """plan() 的产出: 本次迁移的别名单元(形态/链接数/是否需确认/自解释理由)"""

    form: str  # FORM_*(direct/file_links/dir_alias/reject)
    file_count: int
    content_root: str  # 内容根路径(flat 时 = save_path)
    content_root_rel: str  # 内容根相对 save_path 的段(flat/混合 = "")
    flat: bool  # 内容根 = save_path 本身(平铺/NoSubfolder)
    exclusive: bool  # 内容根恰好只含本组文件(目录别名的硬前提)
    needs_confirm: bool  # 目录别名必须显式确认「以后新增也落新位置」
    link_count: int  # 预计链接条数(dir_alias=1; file_links=F; 其余 0)
    link_kind: Optional[str]  # 拟用链接形态(junction/symlink/hardlink; direct/reject=None)
    reason: str  # 自解释文案(为什么是这个形态/为什么拒绝/为什么需确认)


def plan(
    save_path: str,
    files: Sequence[str],
    threshold: int = 8,
    hard_max: int = 2000,
    *,
    multi_member: bool = True,
    content_root_exclusive: Optional[bool] = None,
    file_link_kind: Optional[str] = None,
    file_link_error: str = "",
    dir_link_kind: Optional[str] = None,
    dir_link_error: str = "",
    link_path_limit: Optional[int] = None,
) -> RelocateUnitPlan:
    """别名形态分流纯函数(§3.2 五行表 + 能力校正/T6 + §3.2.1 阈值只对多成员组生效)

    入参里的 kind/error/limit 都是**已探测事实**(alias_fs 能力探测 + 目标卷同卷判定),
    本函数不触盘; 判定顺序(§3.2「能力校正先于阈值生效」):
      1. 单成员组 / 空文件列表先行(direct / reject);
      2. 文件级链接可建性(能力 + 长路径): 不可建 ⇒ 能力校正(目录别名可行则提议, 否则拒绝);
      3. 阈值: F < threshold ⇒ 逐文件链接; F >= threshold 且目录专属且目录别名可建 ⇒ 目录别名;
      4. hard_max: 逐文件链接条数超硬上限且不能用目录别名 ⇒ 拒绝(链接爆炸防护)。
    """
    names = [str(f).replace("\\", "/").strip("/") for f in files if str(f).strip()]
    count = len(names)
    flat, rel = layout_of(save_path, names)
    content_root = _join(save_path, rel) if rel else save_path
    exclusive = bool(content_root_exclusive) and rel != ""

    # 空文件表先于「单成员组直搬」: 读不到文件表时连「搬什么」都不知道, 不能按 direct 放行
    # (单成员组确实不需要别名, 但空表是事实缺失, 不是「不需要」)
    if count == 0:
        return RelocateUnitPlan(FORM_REJECT, 0, content_root, rel, flat, exclusive, False, 0, None, "文件列表为空, 无法判定内容布局")
    if not multi_member:
        return RelocateUnitPlan(
            FORM_DIRECT, count, content_root, rel, flat, exclusive, False, 0, None, "单成员组: qB 直接搬迁, 不需要别名(阈值与链接能力不参与判定)"
        )

    # ---- 2. 文件级链接可建性(能力 + 长路径校正) ----
    file_ok = file_link_kind is not None
    file_reason = file_link_error
    if file_ok and file_link_kind == "symlink" and link_path_limit is not None:
        longest = max(len(_join(save_path, f)) for f in names)
        if longest >= link_path_limit:
            file_ok = False
            file_reason = (
                f"路径过长({longest} 字符 >= {link_path_limit}): Windows 上文件级符号链接建不出来 "
                "(实测 259 可建、260 起一律 WinError 1314, 带 \\\\?\\ 前缀同样失败)"
            )
    # 目录别名可建性(能力 + 内容根路径长度)
    dir_ok = dir_link_kind is not None and exclusive
    dir_reason = dir_link_error
    if dir_ok and _too_long(content_root, link_path_limit):
        dir_ok = False
        dir_reason = (dir_reason + " " if dir_reason else "") + \
            f"内容根路径过长({len(content_root)} 字符 >= {link_path_limit}), 目录别名也建不出来"

    def _dir_alias_proposal(reason: str) -> RelocateUnitPlan:
        return RelocateUnitPlan(
            FORM_DIR_ALIAS, count, content_root, rel, flat, exclusive, True, 1, dir_link_kind,
            reason + " —— 提议目录别名(需确认「该目录以后新增的种子也会落到新位置」; 不确认则拒绝)"
        )

    if not file_ok:
        # 能力校正(先于阈值): 文件级链接建不出来, 目录别名可行才提议
        if dir_ok:
            return _dir_alias_proposal(file_reason or "文件级链接不可建")
        why = [r for r in (file_reason, dir_reason if exclusive else "") if r]
        return RelocateUnitPlan(
            FORM_REJECT, count, content_root, rel, flat, exclusive, False, 0, None,
            "拒绝: " + "; ".join(why) + " —— 既不静默留裸奔状态, 也不猜测; 出路: 换同卷目标 / 缩短路径 / 先迁走同目录其它种子"
        )

    # ---- 3. 阈值分流 ----
    if count < threshold:
        return RelocateUnitPlan(
            FORM_FILE_LINKS, count, content_root, rel, flat, exclusive, False, count, file_link_kind,
            f"文件数 {count} < 阈值 {threshold}: 逐文件链接(对未来种子零影响)"
        )
    if dir_ok:
        return _dir_alias_proposal(f"文件数 {count} >= 阈值 {threshold} 且内容根目录专属")

    # ---- 4. hard_max 防护 ----
    if count > hard_max:
        why = f"文件数 {count} 超过逐文件链接硬上限 {hard_max}"
        if exclusive and dir_link_kind is None:
            why += f", 且目录别名不可用({dir_link_error or '未探测到可用形态'})"
        return RelocateUnitPlan(
            FORM_REJECT, count, content_root, rel, flat, exclusive, False, 0, None,
            f"拒绝: {why} —— 避免链接爆炸; 出路: 换更专属的目标布局 / 提高 hard_max_links"
        )
    return RelocateUnitPlan(
        FORM_FILE_LINKS, count, content_root, rel, flat, exclusive, False, count, file_link_kind,
        f"文件数 {count} >= 阈值 {threshold} 但目录别名不适用"
        f"({'平铺布局, 整目录别名不提供' if flat else '目录不专属(含组外文件/杂项)'}): 逐文件链接"
    )


# ---------------------------------------------------------------- job 登记(§3.5)


@dataclass(frozen=True)
class InheritedAlias:
    """移交条目(单活任务模型 D4, 计划 26-11-15-2340 §03.2): 旧任务收官为只读历史时,
    其未完成的别名工作在新任务账上的持久记录(plan.inherited 条目的归一形态)

    - src/scope/alias_kind: 前任的作用域三件套(继承面消费: scope_hit 组键解析 /
      alias_roots_of 删种拦截 / blocks_relocation 目录 hazard / 删链门依赖扫描);
    - alias_paths: 前任建成的全部链接(统一改指的施工清单 —— 新任务把它们逐条改指
      自己的终位置, 别名始终直指物理数据, I2);
    - dst: 前任终位置(改指收敛前链接的真实指向)—— 添加预检在改指未收敛窗(moving/
      watching/moved)按它建模 actual(评审 should2: 收敛前不得按新终位置谎报);
    - link_kind: 前任 plan 的形态(改指重建缺失链接时的形态回落, 与 retarget_alias 的
      kind 参数同源)。只进继承面判定与执行, 不进新任务的核验集合(hashes 不动)。
    """

    job_id: str
    src: str
    scope: str
    alias_kind: str
    alias_paths: Tuple[str, ...] = ()
    link_kind: str = ""
    dst: str = ""


def inherited_entries_of(plan: Optional[dict]) -> tuple:
    """plan.inherited -> (InheritedAlias, ...) 归一视图(坏形条目逐条跳过, 不炸)"""
    raw = (plan or {}).get("inherited")
    if not isinstance(raw, (list, tuple)):
        return ()
    out = []
    for e in raw:
        if not isinstance(e, dict):
            continue
        out.append(
            InheritedAlias(
                job_id=str(e.get("job_id") or ""),
                src=str(e.get("src") or ""),
                scope=str(e.get("scope") or ""),
                alias_kind=str(e.get("alias_kind") or ""),
                alias_paths=tuple(str(p) for p in (e.get("alias_paths") or ()) if str(p or "").strip()),
                link_kind=str(e.get("link_kind") or ""),
                dst=str(e.get("dst") or ""),
            )
        )
    return tuple(out)


def _file_set_of(files: Any) -> Optional[frozenset]:
    """文件表 -> {(归一名, 大小)} 集合; 不可比返回 None

    接受 Mapping[str, int] 或 (名, 大小) 可迭代(分组侧的 file_map 与预检侧的 facts.files
    两种形态同认)。名一律过 _norm 的平台折叠口径再比: 两侧词法归一本就是同一份实现
    (utils.path_normalize), 折叠只追加大小写不敏感(Windows)与 . / .. 段消解。
    空表、非文件表形态(字符串 / 不可迭代)或任一条目坏形(空名 / 大小不是整数)一律
    None —— 不拿残缺的集合去判恰等(残缺子集恰等会把多声明了文件的账误判成相等)。
    """
    if not files or isinstance(files, (str, bytes)):
        return None
    out = set()
    try:
        for name, size in (files.items() if isinstance(files, Mapping) else files):
            if not isinstance(name, str) or not name.strip():
                return None
            n_size = int(size)
            if n_size != size:
                return None
            out.add((_norm(name), n_size))
    except (AttributeError, TypeError, ValueError, OverflowError):
        return None
    return frozenset(out) or None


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
        return inherited_entries_of(self.plan)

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
        own = _file_set_of((self.plan or {}).get("files"))
        return own is not None and _file_set_of(files) == own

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

        形态判据优先 alias_kind(落账字段, 历史/测试构造的 job 可能没有 plan), plan.form 兜底。
        单活任务模型(D4)追加**继承面**: 本 job 接管的前任作用域(移交条目)同样命中 ——
        前任收官为只读历史后不再入活集, 其旧根上的成员账面(save_path 仍记在旧根)必须
        经活任务的继承条目解析到本 job 的终位置, 组键才不裂(等价于旧模型里前任活着时
        的 scope_hit, 消费方 resolve_physical 无感)。继承条目按形态同款判: 目录条目不
        要求成员, 文件条目按 covers —— 文件表取**本 job** 的 plan.files(前任与本 job
        是同一组, 文件表相同; 不给继承条目加字段)。
        """
        if _norm(save_path) == _norm(self.src):
            kind = self.alias_kind or {"dir_alias": "dir", "file_links": "file"}.get((self.plan or {}).get("form"), "")
            if kind == "dir" and _within(self.scope, landing):
                return True
            if kind == "file" and _norm(landing) == _norm(self.scope) and self.covers(hashes, files):
                return True
        for entry in self.inherited:
            if _norm(save_path) != _norm(entry.src):
                continue
            if entry.alias_kind == "dir" and _within(entry.scope or entry.src, landing):
                return True
            if entry.alias_kind == "file" and _norm(landing) == _norm(entry.scope or entry.src) \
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
        if (self.plan or {}).get("form") == FORM_DIR_ALIAS and _within(self.scope, content_root):
            return True
        for entry in self.inherited:
            if entry.alias_kind == "dir" and _within(entry.scope or entry.src, content_root):
                return True
        return False


# ---------------------------------------------------------------- 建链锚/成员视图/建链位置(计划 26-12-04-0004)


def _job_field(job: Any, name: str, default: Any = None) -> Any:
    """job 字段读取单点: 兼容 RelocateJob 对象与 Mapping(历史账/测试替身同形)"""
    if isinstance(job, Mapping):
        return job.get(name, default)
    return getattr(job, name, default)


def _job_form(job: Any) -> str:
    """job.plan.form 读取单点(plan 为 dict / 带 form 属性的对象 / 缺失均可)"""
    plan = _job_field(job, "plan", None)
    if isinstance(plan, Mapping):
        return str(plan.get("form") or "")
    return str(getattr(plan, "form", "") or "")


def linked_job_of(job: Any) -> bool:
    """这个 job 是否「建过链」(旧路径闸门身份锚, 计划 26-12-04-0004 S1/D1)

    判据取账面事实、**不要求链此刻仍存在**: alias_kind ∈ {file, dir} 或 plan.form 为
    FORM_FILE_LINKS / FORM_DIR_ALIAS。历史账两字段都缺但 alias_paths 非空时按建过链
    兜底; 三者都空 = 从未建链(单成员 direct, 含平铺)返回 False。终态已删链的 job
    仍判 True —— 场景 B 要救的正是这个形态(D1)。兼容 RelocateJob 对象与 Mapping。
    """
    if str(_job_field(job, "alias_kind", "") or "") in ("file", "dir"):
        return True
    if _job_form(job) in (FORM_FILE_LINKS, FORM_DIR_ALIAS):
        return True
    return any(str(p or "").strip() for p in (_job_field(job, "alias_paths", ()) or ()))


def known_member_hashes_of(jobs: Iterable[Any]) -> frozenset:
    """全部 job(含终态)的已知成员 hash 并集(S2): hashes ∪ resume_hashes ∪
    plan.extra_members ∪ plan.deferred —— 已记在账上的成员不再被旧路径面重判成外部种子。
    延后成员取 deferred_hashes_of 单点(extra_members 为 hash 串表, 脏条目跳过)。
    """
    out: set = set()
    for job in jobs or ():
        for key in ("hashes", "resume_hashes"):
            for h in (_job_field(job, key, ()) or ()):
                if str(h or ""):
                    out.add(str(h))
        plan = _job_field(job, "plan", None)
        if not isinstance(plan, Mapping):
            continue
        extras = plan.get("extra_members") or ()
        if isinstance(extras, (list, tuple, set, frozenset)):
            for h in extras:
                hv = h.get("hash") if isinstance(h, Mapping) else h
                if str(hv or ""):
                    out.add(str(hv))
        out.update(deferred_hashes_of(plan))
    return frozenset(out)


def link_position_of(job: Any) -> Tuple[str, str]:
    """目录别名的实际建链位置(S4/D4): (link_path, link_target)

    仅 dir 形态(job.alias_kind == "dir" 或历史账 plan.form = dir_alias)才有实际建链
    位置: 内容根相对 src 的段 rel = _rel_under(scope, src), link_path = src/rel,
    link_target = dst/rel —— 与执行侧 _scope_rel 同一算式。rel 为空/None、非 dir
    形态或关键路径缺失返回 ("", "")(前端据此不渲染该行, direct 两根显示不变)。
    """
    if str(_job_field(job, "alias_kind", "") or "") != "dir" and _job_form(job) != FORM_DIR_ALIAS:
        return "", ""
    src = str(_job_field(job, "src", "") or "")
    dst = str(_job_field(job, "dst", "") or "")
    scope = str(_job_field(job, "scope", "") or "")
    if not src or not dst or not scope:
        return "", ""
    rel = _rel_under(scope, src)
    if not rel:
        return "", ""
    return _join(src, rel), _join(dst, rel)


# ---------------------------------------------------------------- 组闸门判定()


@dataclass(frozen=True)
class GroupFacts:
    """一个组(同内容种子集合)的只读事实包 —— 由 relocate_mod 收集, 本文件只判定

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


def _reason(gate: str, cls: str, text: str) -> dict:
    return {"gate": gate, "cls": cls, "text": text}


def nested_target_on(
    target: str,
    jobs: Sequence["RelocateJob"],
    *,
    form: str,
    src_cr: str,
    dst_cr: str,
    mover_save_path: str,
) -> Tuple[str, str, str]:
    """嵌套目标判定(计划 26-11-07-1300 R1-R5, 形态分治 + 三输出): -> (blocked, confirm, note), 空串 = 无

    在 evaluate_group 的 plan() 分流**之后**调用并消费形态(旧版在形态判定之前跑 = 形态盲,
    文件级/单成员被按目录别名口径硬拦, E1/E4 实测拦空气)。全部判据成分级 _within(以分隔符
    为界: 兄弟目录(待删2)/前缀同串(待删除)/尾斜杠不误伤, 大小写按 _norm 平台口径折叠),
    严格嵌套 = 相等不算(相等 = 幂等, 由 evaluate_group 幂等分支先行返回, 本函数不得吞相等态):
    - R1(blocked, 仅 DIR_ALIAS): 新旧内容根互嵌, 双向对称。正向(新 ⊆ 旧): junction 落点
      会被搬入的新数据占住, 搬移后建链必失败(E5 实测「内容根目录非空」卡死); 反向
      (旧 ⊆ 新): junction 指向自身祖先, 目录列举成环(E6 实测)。锚 src_cr/dst_cr 由调用方
      按 layout_of 同源派生(evaluate_group: content_root 与 _join(target, rel))。
    - R2(blocked, 任意形态, 非终态 job): target ⊆ job.scope(含等于, 保守)。在途 job src
      分支锚点从 job.src 收窄到 job.scope(别名落点/搬移树, relocate_exec 建账既有产物)——
      停旧根兄弟目录的种子不再误拦(E7 实测); 作用域内写入仍会被重定向, hazard 保留。
    - R3(blocked, 维持现状): target ⊆ job.dst 且 target != job.dst(恰等 dst = 两组落同一
      根各放各的内容, 不是嵌套形态); dst 锚过宽记 known-limitation(计划 §03 D2)。
    - R4(confirm, 未被 R1/R2/R3 拦): target 严格 ⊆ mover 声明源 —— 新落点嵌在旧声明源树
      下, 旧根将来整组迁移时这片新数据会被覆盖扫描连带走(D19)。
    - R5(note, 仅 FILE_LINKS): target 严格 ⊆ src_cr —— 别名存续期链接叶与新数据混居,
      带文件删除被 D16 拦(收尾完成后消失)。
    blocked 与 confirm/note 并存时以 blocked 为准(cls 归并由调用方); R4 让位于 blocked,
    R5 独立照常产出(调用方决定是否展示)。
    """
    if not _norm(target):
        return "", "", ""
    blocked = ""
    if form == FORM_DIR_ALIAS and _norm(src_cr) != _norm(dst_cr):
        # R1: 新旧内容根互嵌(严格: 相等不算 —— 相等即幂等形态, 不在此拦)
        if _within(src_cr, dst_cr):
            blocked = (
                f"目标与旧内容根互嵌(正向: 新内容根 {dst_cr} 落于旧内容根 {src_cr} 之下): 目录别名落点会被"
                "搬入的新数据占住, 搬移后建链必失败 —— 请选旧内容根之外的独立目录(计划 26-11-07-1300 R1)"
            )
        elif _within(dst_cr, src_cr):
            blocked = (
                f"目标与旧内容根互嵌(反向: 旧内容根 {src_cr} 落于新内容根 {dst_cr} 之下): 目录别名会指向"
                "自身祖先, 目录列举成环 —— 请选与旧内容根互不嵌套的目标(计划 26-11-07-1300 R1)"
            )
    if not blocked:
        for job in jobs or ():
            if job.is_terminal:
                continue
            scope_eff = job.scope or job.src  # 旧账 scope 缺失回落声明源(与 R7 删链门回落同口径)
            if _within(scope_eff, target):
                blocked = (
                    f"目标位于在途迁移 job {job.job_id} 的别名作用域/搬移树之下({target} ⊆ {scope_eff}): "
                    "数据混入会干扰旧迁移的收尾与删链门 —— 请等旧迁移收尾或换目标(计划 26-11-07-1300 R2)"
                )
                break
            if _norm(target) != _norm(job.dst) and _within(job.dst, target):
                blocked = (
                    f"目标位于在途迁移 job {job.job_id} 的声明目标之下({target} ⊆ {job.dst}): 旧 job 后续收尾"
                    "或再迁移会连带这片目录 —— 请换独立目标(计划 26-11-07-1300 R3)"
                )
                break
    confirm = ""
    if not blocked and _norm(mover_save_path) != _norm(target) and _within(mover_save_path, target):
        confirm = (
            f"新落点仍在旧声明源树下({target} ⊆ {mover_save_path}): 旧根将来整组迁移时这片新数据会被覆盖"
            "扫描连带走(D19) —— 如非有意请换独立目录(计划 26-11-07-1300 R4)"
        )
    note = ""
    if form == FORM_FILE_LINKS and _norm(src_cr) != _norm(target) and _within(src_cr, target):
        note = (f"新落点在旧内容根内({target} ⊆ {src_cr}): 别名存续期链接叶与新数据混居, 带文件删除会被 D16 拦"
                "(收尾完成后消失)(计划 26-11-07-1300 R5)")
    return blocked, confirm, note


def evaluate_group(facts: GroupFacts) -> dict:
    """组级迁移预检: 闸门全跑 + 形态分流, 产出 WEB 回执同形 item(只读, 零副作用)

    cls 三分流: blocked(硬拒) > confirm(需用户在确认框显式点头: 目录别名/长路径校正
    提议) > ok。reasons 只放未过闸门与需确认项; notes 放告知性事实(不影响 cls)。
    item 的 link_path/link_target = 实际建链位置与链目标(S4/D4, 算式同 _scope_rel):
    目录别名 = src/<内容根段> -> dst/<同段>; 其余形态与幂等支为空串(前端不渲染该行)。
    返回值不含 RelocateUnitPlan 对象(回执按纯数据契约过 WEB/序列化面); 执行链需复用
    plan() 第一算结果消除双算时走 evaluate_group_unit(计划 26-11-15-2340 刀2/A0b)。
    """
    return evaluate_group_unit(facts)[0]


def evaluate_group_unit(facts: GroupFacts) -> Tuple[dict, Optional[RelocateUnitPlan]]:
    """evaluate_group 的 (verdict, unit) 双产出: plan() 第一算的 RelocateUnitPlan 随
    verdict 一并返回, 执行链(_start_job)据此消除同一次 execute 的 plan() 双算(计划
    26-11-15-2340 刀2/A0b)。幂等早退支(全组已在目标位置)在 plan() 之前返回, unit=None
    —— 该支不产出形态, 调用侧的幂等 skip 先于 _start_job, unit 不会被消费(即便被消费,
    _start_job 的 None 回落自算保 direct 幂等路径不回退)。
    """
    reasons: list = []
    notes: list = []
    cls = CLS_OK
    names = [n for n, _s in facts.files]
    needed = sum(s for _n, s in facts.files)
    multi = len(facts.hashes) > 1
    flat, rel = layout_of(facts.save_path, names)
    content_root = _join(facts.save_path, rel) if rel else facts.save_path

    def _block(gate: str, text: str) -> None:
        nonlocal cls
        reasons.append(_reason(gate, CLS_BLOCKED, text))
        cls = CLS_BLOCKED

    def _confirm(gate: str, text: str) -> None:
        nonlocal cls
        reasons.append(_reason(gate, CLS_CONFIRM, text))
        if cls != CLS_BLOCKED:
            cls = CLS_CONFIRM

    # ---- 未收尾拦截(先于一切: §3.6 第 14 行 / S10; D15 收窄: 收尾窗放行, S1a 文案新口径) ----
    # 新口径(计划 26-11-15-2340 §03.2 D4 单活任务模型): 收尾窗(armed/rewritten)的组
    # **可**直接再迁移 —— 旧迁移在发起瞬间收官为只读历史(superseded), 链接工作移交
    # 新迁移统一改指; 仍拦的只有两类: 同组前段相位(moving/watching/moved, 叠加
    # setLocation 互相覆盖)、别组落进目录别名作用域(写入会被整体重定向进旧 job 目标)。
    for job in facts.jobs:
        if not job.blocks_relocation(facts.hashes, content_root):
            continue
        if job.touches(facts.hashes):
            _block(
                GATE_UNFINISHED, f"该组有搬迁在途的迁移(job {job.job_id} 相位 {job.phase}): 叠加的 setLocation 会"
                "互相覆盖、链接套链接让旧迁移失效 —— 等搬迁完成建好别名进入收尾窗(armed/rewritten)后即可直接"
                "再迁移, 旧迁移会立即收官为只读历史(superseded)并把链接工作移交给新迁移统一改指, 无需先撤销"
            )
        else:
            _block(
                GATE_UNFINISHED, f"该组落点位于在途迁移 job {job.job_id} 的目录别名作用域内(相位 {job.phase}): "
                "落入该目录的写入会被别名整体重定向进旧 job 的目标, 别组数据会混进旧迁移 —— 请等旧迁移收尾或换目标"
            )
        break

    # ---- 幂等: 全组已在目标位置(§05 T3; 目标冲突等闸门对同路径无意义, 直接返回) ----
    if at_dst(facts.save_path, facts.target, fold_case=True):
        notes.append("所有成员已在目标位置(幂等): 规则 move_to 语义为 skip, 无需迁移")
        return {
            "hashes": list(facts.hashes),
            "mover": facts.mover,
            "name": facts.name,
            "save_path": facts.save_path,
            "target": facts.target,
            "file_count": len(names),
            "member_count": len(facts.hashes),
            "form": FORM_DIRECT,
            "alias_kind": None,
            "link_count": 0,
            # 幂等分支恒 direct(无别名可建): 实际建链位置为空, 前端据此不渲染该行
            "link_path": "",
            "link_target": "",
            "needs_confirm": False,
            "cls": cls,
            "reasons": reasons,
            "notes": notes,
            "target_free": facts.target_free,
            "same_volume": facts.same_volume,
        }, None

    # ---- AutoTMM 成员闸门(计划 26-11-05-0808 S1, §2.2「AutoTMM 成员」行) ----
    # auto_tmm=true 的成员 fastresume 不落 qBt-savePath 键(N8 实测 55 vs 57 键), 双键改写
    # 对它无从生效 —— 有即整组拒迁; 全组成员手动管理是收尾链的硬前提(部署无关, 组级闸门)。
    if facts.auto_tmm_hashes:
        _block(
            GATE_AUTO_TMM, "成员由 qB 自动管理(AutoTMM: " + ", ".join(h[:8] for h in facts.auto_tmm_hashes[:3]) +
            "): 其 fastresume 无 qBt-savePath 键, 改写收尾不生效 —— 请先在 qB 里改为手动管理或把它移出该组"
        )

    # ---- 源侧三态之缺失/不可判定(0546 机制1; .!qB 孪生态已并入 qb_temp_entries 走上方既有闸) ----
    # 缺失 = 数据已不在这两个名字下(qB 搬迁对 stat 不到的源文件忽略并算成功, storage_utils.cpp:151,
    # E2.2 实证零搬移假成功); 不可判定 = 容器映射 miss, 按 target_unknown 同款保守拒(D2)。
    if facts.source_missing_files:
        names = facts.source_missing_files
        shown = ", ".join(names[:3]) + (f" 等共 {len(names)} 个" if len(names) > 3 else "")
        _block(
            GATE_SOURCE_MISSING, f"源文件缺失({shown}): 声明文件在源盘既不在原名也不在 .!qB 孪生名下 —— "
            "qB 搬迁对读不到的源文件会忽略并算成功, 迁移只会零搬移假成功; 请先核对数据现场(找回或重种)后再迁"
        )
    if facts.source_unknown_files:
        _block(
            GATE_SOURCE_UNKNOWN, "源侧存在性不可判定(" + ", ".join(facts.source_unknown_files[:3]) +
            "): 容器映射未覆盖或探测失败 —— 不可判定一律拒绝(与目标侧 target_unknown 同口径), "
            "请检查 fs.path_map 是否覆盖源位置"
        )

    # ---- 完成度 / qB 搬迁态 ----
    for h, p in zip(facts.hashes, facts.progresses):
        if p is not None and p < 1:
            _block(GATE_INCOMPLETE, f"成员 {h[:8]} 尚未完成(progress={p:.0%}): 免重启迁移只面向已完成的辅种组 "
                   "(未完成成员的进度与统计经不起别名的间接读写)")
            break
    for h, st in zip(facts.hashes, facts.states):
        if st and "moving" in str(st).lower():
            _block(GATE_MOVING, f"成员 {h[:8]} 正处于 qB 搬迁态({st}): 等本次搬迁结束后再发起(排队下发会互相覆盖)")
            break

    # ---- 目标冲突 / .!qB / 空间 ----
    if facts.target_conflicts:
        _block(
            GATE_TARGET_CONFLICT, "目标已存在同名内容(" + ", ".join(facts.target_conflicts[:3]) + "): qB 会走全量校验"
            "(进度清零), 请先清理目标或改迁别处"
        )
    if facts.target_unknown:
        _block(GATE_TARGET_UNKNOWN, "目标路径存在性不可判定(容器映射未覆盖): 不可判定一律拒绝 —— 请检查 fs.path_map 是否覆盖目标位置")
    if facts.target_not_dir:
        _block(GATE_TARGET_TYPE, "目标路径已存在但不是目录: qB 无法在其下创建内容 —— 请改目标或先清理该路径(R2 #3)")
    if facts.qb_temp_entries:
        _block(GATE_QB_TEMP, "本组存在 .!qB 未落定文件(" + ", ".join(facts.qb_temp_entries[:3]) + "): 数据尚未落定, 不能迁")
    if facts.target_free is None and facts.same_volume is not True:
        _block(GATE_SPACE, "目标卷剩余空间不可判定(路径不可读或容器映射未覆盖): 不可判定一律拒绝")
    elif facts.target_free is not None and facts.target_free < needed and facts.same_volume is not True:
        _block(GATE_SPACE, f"目标卷剩余 {facts.target_free} 字节 < 本组数据 {needed} 字节: 空间不足, 拒绝迁移")
    # 同卷(True): rename 不占额外空间, 空间预检不适用(R2 #1) —— 数值仅展示, 见 same_volume note

    # ---- 同机证明(P3 判据重排, 计划 26-11-04-0055 §03.1) + 平台能力 ----
    # 三态: negative(确定性不共享)硬拦 / 未证明(不可判定)转 note 由执行链一次性强探测
    # 兜底 / proved 放行。单成员组维持 note 不拦(独占情形 qB 自搬, 免证明)。
    if facts.same_fs_negative and multi:
        _block(
            GATE_SAME_FS,
            "qB 侧目录证据与本机不符(确定性不共享): 本机建的链接 qB 读不了 —— "
            "请检查 fs.path_map 映射是否覆盖该路径, 或确认 qB 与 auto-qb 确实共享文件系统后配置 relocate.assume_shared",
        )
    elif not facts.same_fs_proved:
        text = ("无法证明 auto-qb 与 qB 看到同一块盘(路径级证据不可判定): "
                "远程 qB 或容器路径错位下, 本机建的链接 qB 读不了")
        if multi:
            notes.append("同机证明未成立 —— 首次执行迁移时将做一次性强探测(失败将拒绝)")
        else:
            notes.append(
                text +
                " —— 独占情形由 qB 自行搬运, 免同卷证明与链接能力; 其余闸门(冲突/空间/未落定/未收尾)照跑(plan 26-11-02-0134 R1 方案B: 原文「目标冲突/空间未预检」与实现不符)"
            )
    if facts.same_fs_note:
        notes.append(facts.same_fs_note)
    if not facts.capability_ok:
        text = facts.capability_reason or "无法建出 qB 能读的链接"
        if multi:
            _block(GATE_PLATFORM, text)
        else:
            notes.append(text + " —— 独占情形不需要别名, 不受影响")

    # ---- 第三方链接与硬链接识别(D11: 文件级与硬链接拒迁; 目录级只识别) ----
    if facts.third_party_link_files:
        _block(
            GATE_THIRD_PARTY_LINK, "组文件是第三方文件级链接(" + ", ".join(facts.third_party_link_files[:3]) + "): qB 搬走的是"
            "链接本身, 数据留在原地, 种子反而指向悬空链接 —— 请先在整理工具侧处理"
        )
    if facts.hardlink_files:
        _block(
            GATE_HARDLINK, "组文件是硬链接(" + ", ".join(facts.hardlink_files[:3]) + "): qB 会复制出一份新数据并让去重失效"
            " —— 请改迁物理本体(执行期可显式强制)"
        )
    if facts.third_party_dir_note:
        notes.append(facts.third_party_dir_note)

    # ---- 形态分流(plan 纯函数; 结果映射到 cls) ----
    unit = plan(
        facts.save_path,
        names,
        facts.threshold,
        facts.hard_max,
        multi_member=multi,
        content_root_exclusive=facts.content_root_exclusive,
        file_link_kind=facts.file_link_kind,
        file_link_error=facts.file_link_error,
        dir_link_kind=facts.dir_link_kind,
        dir_link_error=facts.dir_link_error,
        link_path_limit=facts.link_path_limit,
    )
    if unit.form == FORM_REJECT:
        _block(GATE_FORM, unit.reason)
    elif unit.needs_confirm:
        _confirm(GATE_FORM, unit.reason)

    # ---- 嵌套目标闸门(计划 26-11-07-1300 R1-R5; 形态分治 + 三输出) ----
    # 在 plan() 分流之后跑并消费 unit.form(旧位置 :582 在形态判定之前 = 形态盲, §02):
    # R1 只拦 DIR_ALIAS 的内容根互嵌, DIRECT/FILE_LINKS 的嵌套按 R4 confirm/R5 note 披露;
    # FORM_REJECT 已被 GATE_FORM 拦, 嵌套判据跳过(不再拦空气)。锚点全部取 mover 声明空间
    # 派生物(与组键 resolve_physical 口径一致): src_cr = mover 内容根(上方 layout_of 产物),
    # dst_cr = target + 同源 rel, mover_save_path = mover 声明源; 相等态已由幂等分支先行返回。
    if unit.form != FORM_REJECT:
        nested, nested_confirm, nested_note = nested_target_on(
            facts.target,
            facts.jobs,
            form=unit.form,
            src_cr=content_root,
            dst_cr=_join(facts.target, rel),
            mover_save_path=facts.save_path,
        )
        if nested:
            _block(GATE_NESTED, nested)
        if nested_confirm:
            _confirm(GATE_NESTED, nested_confirm)
        if nested_note:
            notes.append(nested_note)

    # ---- 告知性 notes ----
    if facts.target_free is not None:
        notes.append(f"目标卷剩余 {facts.target_free} 字节; 本组数据 {needed} 字节")
    if facts.same_volume is True:
        notes.append("源与目标同卷: qB 走 rename 不占额外空间, 空间预检不适用(目标卷剩余仅展示, R2 #1)")
    elif facts.same_volume is False:
        notes.append("源与目标跨卷: qB 走复制; 逐文件别名将使用符号链接")
    elif facts.same_volume is None:
        notes.append("源/目标卷关系不可判定: 按跨卷保守处理")
    if facts.misc_entries:
        notes.append("内容根含非种子杂项(只链路本组文件, 不动杂项): " + ", ".join(facts.misc_entries[:5]))
    if facts.external_entries:
        notes.append("内容根含组外种子的文件(目录别名不可用, 只链路本组文件): " + ", ".join(facts.external_entries[:5]))

    # 实际建链位置(S4/D4, 算式同执行侧 _scope_rel): 目录别名 = src/<内容根段> -> dst/<同段>;
    # 其余形态 rel 为空/无别名 -> 两字段空串, 前端据此不渲染该行。
    link_path, link_target = link_position_of(
        {
            "alias_kind": "dir" if unit.form == FORM_DIR_ALIAS else "",
            "src": facts.save_path,
            "dst": facts.target,
            "scope": content_root,
        }
    )
    return {
        "hashes": list(facts.hashes),
        "mover": facts.mover,
        "name": facts.name,
        "save_path": facts.save_path,
        "target": facts.target,
        "file_count": len(names),
        "member_count": len(facts.hashes),  # 整组语义披露(计划 1300 R6b; P3 前端「来源(整组 N 个成员)」消费)
        "form": unit.form,
        "alias_kind": unit.link_kind,
        "link_count": unit.link_count,
        "link_path": link_path,  # 实际建链位置(src/<内容根段>); 空 = 无别名可建
        "link_target": link_target,  # 链目标(dst/<同段>); 空 = 无别名可建
        "needs_confirm": unit.needs_confirm,
        "cls": cls,
        "reasons": reasons,
        "notes": notes,
        "target_free": facts.target_free,
        "same_volume": facts.same_volume,
    }, unit


# ---------------------------------------------------------------- 添加种子预检(§3.6.1)

# 添加预检确认文案的**唯一文案源**(计划 26-12-12-2211 §04 text): 四个皮肤共用
# shared/add_torrent.js 的后端 reason 原文, 不再在各皮肤复制「别名将永不删除」的绝对断言。
TEXT_ADD_ALIAS_KEEP = "依赖清零前旧路径别名不会删除"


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


def _file_link_roots(src: str, alias_paths: Sequence[str]) -> tuple:
    """文件级 job 的成员链接根集合(alias_paths 在 src 下第一段派生; 纯函数)

    每条链接路径取其在 src 之下的第一段 -> 根 = src/<第一段>: 嵌套成员 = 内容根目录
    (同名目录碰撞由该根接住 —— 内容根目录本身不是链接), 平铺成员 = 链接文件自身
    (同名文件碰撞与 (1) 重合)。不在 src 下的条目跳过(账面异常形态不猜); 全部解析不出
    -> 空集, 调用侧按「账面不可得 -> 保守 confirm」处理(宁拦勿漏), 不猜「异名」。
    """
    if not _norm(src):
        return ()
    roots = []
    for ap in alias_paths or ():
        rel = _rel_under(ap, src)
        if not rel:
            continue
        seg = rel.split("/", 1)[0]
        if seg and _join(src, seg) not in roots:
            roots.append(_join(src, seg))
    return tuple(roots)


def _inherited_add_confirm(facts: "AddFacts", job, entry: "InheritedAlias", base: dict) -> Optional[dict]:
    """移交面的添加预检 confirm(单活任务模型 D4): 落点命中接管的前任别名作用域/链接位

    前任收官为历史后, 其旧根上的写入重定向面(D16 confirm 是唯一预防面)由活任务的
    继承条目承接 —— 判据与主循环的形态感知分流同形, 锚从 job.src/scope 换到条目的
    src/scope, actual 按**改指收敛与否**分流(评审 should2/minor-4: 收敛前不得按新终
    位置谎报真实落点; 收敛判据 = 执行侧持久标记 plan.handover_done, 非相位近似):
    - 目录条目: 恰等条目 src(等值面)或 landing 落在条目 anchor(重定向面)内 => confirm。
      标记在(改指已完成): actual 按接管 job 的终位置建模; 标记缺席(改指未发生/未收敛,
      移交别名仍指前任终位置 entry.dst): actual 按前任终位置建模, 文案注明「改指未收敛,
      完成后统一指向 job.dst」;
    - 文件条目: 落点在条目 src 下且撞链接路径/成员链接根 => confirm(保守面: 移交条目
      不复算「异名放行」的精判 —— 宁拦勿漏, 账面异常形态统一保守); alias_paths 缺失
      = 账面不可得 => 保守 confirm。
    无命中 => None(调用方继续扫其余面)。
    """
    landing = base["requested_path"]
    if entry.alias_kind == "dir":
        anchor = entry.scope or entry.src
        hit_redirect = under_alias_root(landing, (anchor, )) is not None
        if _norm(facts.save_path) != _norm(entry.src) and not hit_redirect:
            return None
        notes = [f"目标卷剩余 {facts.target_free} 字节" if facts.target_free is not None else "目标卷剩余不可判定"]
        # 改指收敛判据 = 执行侧落盘的持久标记 plan.handover_done(评审 minor-4): 改指在
        # moved 相位内完成, 相位词表表达不了「已收敛」—— 相位近似在「收敛后仍 moved」的
        # 窗口会把 actual 按前任终位置谎报; 标记缺席(旧账/未跑到)一律按未收敛保守建模。
        if (job.plan or {}).get("handover_done"):
            actual = _join(_join(job.dst, _rel_under(anchor, entry.src)), _rel_under(landing, anchor))
            text = (
                f"该目录的迁移已由新任务接管收尾(job {job.job_id} 相位 {job.phase}, 数据将迁到 {job.dst}, "
                f"前任别名已移交并统一改指): 新种子将经别名落到 {actual}, 但账面会记在旧路径 —— "
                "成为删链门的依赖 —— 请等收尾完成后再添加, 或确认接受依赖后继续"
            )
        else:
            # 改指未收敛(未跑到 handover 或收敛标记缺失): 移交别名仍指前任终位置 ——
            # actual 按 entry.dst 建模(条目缺 dst 的旧账 = 建模锚不可得, actual 置空不谎报)
            actual = _join(_join(entry.dst, _rel_under(anchor, entry.src)), _rel_under(landing, anchor)) \
                if entry.dst else None
            text = (
                f"该目录的迁移已由新任务接管(job {job.job_id} 相位 {job.phase}, 移交改指尚未收敛): "
                f"新种子暂经前任别名落到 {actual or '(以现场别名为准)'}"
                f", 改指完成后将统一指向 {job.dst} —— 账面会记在旧路径成为删链门的依赖 —— "
                "请等收尾完成后再添加, 或确认接受依赖后继续"
            )
        return {
            **base,
            "cls": CLS_CONFIRM,
            "actual_path": actual,
            "volume_free": facts.target_free,
            "reasons": [_reason("finalize_window", CLS_CONFIRM, text)],
            "notes": notes,
        }
    if entry.alias_kind == "file":
        if under_alias_root(facts.save_path, (entry.src, )) is None:
            return None
        if not entry.alias_paths:
            text = (
                f"该目录的迁移已由新任务接管收尾(job {job.job_id} 相位 {job.phase}, 前任别名已移交): "
                "移交链接账面不可得, 保守起见请等收尾完成后再添加, 或确认接受依赖后继续"
            )
            return {**base, "cls": CLS_CONFIRM, "reasons": [_reason("finalize_window", CLS_CONFIRM, text)], "notes": []}
        if any(_norm(landing) == _norm(ap) for ap in entry.alias_paths) or \
                under_alias_root(landing, _file_link_roots(entry.src, entry.alias_paths)) is not None:
            text = (
                f"该目录的迁移已由新任务接管收尾(job {job.job_id} 相位 {job.phase}, 前任别名已移交并统一改指): "
                f"落点 {landing} 与移交别名链接/其内容根重叠 —— 写入可能与链接交叉, 账面也会记在旧路径成为"
                "删链门的依赖 —— 请等收尾完成后再添加, 或确认接受依赖后继续"
            )
            return {**base, "cls": CLS_CONFIRM, "reasons": [_reason("finalize_window", CLS_CONFIRM, text)], "notes": []}
        return None
    return None


def evaluate_add(facts: AddFacts) -> dict:
    """往别名作用域添加种子的三分流(ok=无影响 / confirm=弹「请求路径→实际落点→卷剩余」二次确认)

    落点 = save_path/内容根(种子名)。判定顺序(§3.6 行号; D16 收尾窗重定义到 {armed,
    rewritten} 且**变更承重**; 收尾窗分支形态感知, 计划 26-11-13-0448 R1):
    1. 收尾窗口(armed/rewritten: 数据已在新位置、成员经别名做种), 按别名形态分流:
       - 目录别名: 判据来源唯一权威 alias_dependency_of(计划 26-12-12-2211)—— landing
         落在 anchor(job.scope or job.src, = junction 所在内容根)内 = 真重定向面 ⇒ confirm,
         actual = dst 侧 scope 镜像 + rel-to-scope, 文案「经别名落到」; 同保存根兄弟种子
         (内容根不在 anchor 内)落原盘真实目录、不经别名 ⇒ depends=False 静默放行, actual
         恒空(不再误报「别名将永不删除」、不再串到迁移组镜像根); 清单不可得时保守 confirm
         走账面/依赖语义、不展示镜像根;
       - 文件级别名: 旧根是真实目录, 别名只是成员内容里的逐文件链接 —— 落点按名字判定:
         (1) 撞链接路径(同名文件, §3.6 场景 2/3)confirm; (2) 撞成员链接根(alias_paths 在
         src 下第一段派生; 同名目录碰撞在此接住)confirm(保守); (3) 其余(异名, 含
         save_path 恰等 src 的等值面)静默放行(场景 1: 数据落原盘真实目录, 不经别名、
         不依赖别名) —— 残余同名碰撞由删链门交集判据按文件清单精判依赖(R2, 计划
         26-11-13-0448 §03 R2; 等值面临时守卫已随 R2 落地翻转闭合放行)。磁力/URL/
         NoSubfolder 布局不可判定不作第四分支 —— 残余碰撞由执行侧背网兜住(跨组交叉检测 =
         场景 3 处置; 同名共享 = 删链门交集判依赖)。账面不可得(alias_paths 空/解析不出根)
         ⇒ 保守 confirm 不猜「异名」(宁拦勿漏); 落点是账外链接(第三方/他组)交分支 4 拦;
       - direct(无别名): 判据维持旧面(恰等 src)不变;
    2. 目录别名作用域命中(前段相位 moved): 一切落点被重定向到 T ⇒ confirm(展示实际落点
       与目标卷剩余);
    3. 逐文件链接: 只有落点**本身就是链接**(同名)才 confirm(写入将覆盖 T 侧数据);
       异名落原盘真实目录, 无影响 ⇒ ok;
    4. 落点是链接但无 job 登记(第三方): confirm 警示;
    5. 其余 ok。
    """
    landing = _join(facts.save_path, facts.name)
    base = {
        "save_path": facts.save_path,
        "name": facts.name,
        "requested_path": landing,
        "actual_path": None,
        "volume_free": None,
    }

    # ---- 1. 收尾窗口(armed/rewritten; D16 变更承重; 形态感知分流, 计划 26-11-13-0448 R1) ----
    # 旧判据「save_path == job.src 一律 confirm」不分形态, 把文件级 job 的组外异名添加
    # 误拦成「删链门永久依赖」(数据本落原盘真实目录, 1604 §3.6 场景 1)。分流以形态为
    # 第一维: 目录级判据双面真值 = 恰等 src(删链门等值面)或 landing 落在 anchor(scope
    # or src, junction 所在内容根 = 真重定向面); 重定向面 actual 按真实落点算(dst 侧
    # scope 镜像 + rel-to-anchor), 等值面展示账面建模镜像根且文案分流(不经别名); 文件级
    # 按落点名字判定: (1)(2) confirm / (3) 异名放行(含 save_path 恰等 src 的等值面 ——
    # R2 交集判据落地(计划 26-11-13-0448 §03 R2)后删链门按文件清单精判依赖,
    # 等值面临时守卫已翻转闭合)。
    # (3) 的 ok 不即刻返回: 先扫完其余 job 的 confirm 面(宁拦勿漏), 全部无交叉才静默放行。
    finalize_ok = False  # 有文件级 job 认领本次落点且判定「异名无交叉」(§3.6 场景 1)
    link_pending = False  # 落点是链接但不在任一认领 job 账上(第三方/他组): 不可判「异名」
    direct_notes: list = []  # 0711(a) D10 告知面: direct 形态收尾窗落点在旧根面(等值/前缀)的告知性注记
    for job in facts.jobs:
        if job.is_terminal:
            continue
        if job.phase not in FINALIZE_WINDOW_PHASES:
            continue
        if job.alias_kind == "dir":
            # 双面真值(评审轮 1 勘误, 计划 26-11-13-0448): junction 实际建在内容根 src+scope_rel
            # (relocate_exec._build_links / _scope_rel 单点), 只有 landing 落在其内的写入才被重定向
            # —— 该面取 anchor = job.scope or job.src(删链门 _chain_gate_deps 同款锚); 恰等 src 是
            # 删链门等值面的账面依赖(D16 契约, confirm 照旧承重)。src 下 scope 外兄弟/前缀同串
            # 目录: 写入落真实目录不经重定向、删链门也不计依赖 —— 不拦(原前缀扩面在该形态误拦,
            # 文案「经别名落到 actual」「删链门永久依赖」双双失实)。
            # 判据来源收敛到权威 alias_dependency_of(D4, 计划 26-12-12-2211): 添加对话框
            # 已知落点名(name = 候选内容根首段), 传 (name,) 作为清单可得事实 —— 兄弟名与
            # job.scope 不同段即判 dir_sibling(depends=False, 不再 confirm、actual 为空);
            # 落进 anchor 的真重定向面仍 confirm 且 actual 按权威的真实映射展示。
            verdict = alias_dependency_of(job, facts.save_path, facts.name, (facts.name, ))
            if not verdict["depends"]:
                continue
            actual = verdict["actual_path"]
            if verdict["reason_code"] == DEP_DIR_REDIRECT:
                text = (
                    f"该目录的迁移待收尾(job {job.job_id} 相位 {job.phase}, 数据已迁到 {job.dst}): "
                    f"新种子将经别名落到 {actual}, 但账面会记在旧路径 —— 成为删链门的永久依赖"
                    f"({TEXT_ADD_ALIAS_KEEP}) —— 请等 qB 重启收尾完成后再添加, 或确认接受依赖后继续"
                )
            else:
                text = (
                    f"该目录的迁移待收尾(job {job.job_id} 相位 {job.phase}, 数据已迁到 {job.dst}): "
                    f"新种子账面将记在旧根 {job.src} —— 成为删链门等值面依赖({TEXT_ADD_ALIAS_KEEP})"
                    " —— 请等 qB 重启收尾完成后再添加, 或确认接受依赖后继续"
                )
            return {
                **base,
                "cls": CLS_CONFIRM,
                "actual_path": actual,
                "volume_free": facts.target_free,
                "reasons": [_reason("finalize_window", CLS_CONFIRM, text)],
                "notes": [f"目标卷剩余 {facts.target_free} 字节" if facts.target_free is not None else "目标卷剩余不可判定"],
            }
        if job.alias_kind == "file":
            if under_alias_root(facts.save_path, (job.src, )) is None:
                continue  # 落点不在旧根面(祖先/平行路径): 不进收尾窗分支, 与旧判据行为一致
            alias_paths = job.alias_paths or ()
            roots = _file_link_roots(job.src, alias_paths)
            if not alias_paths or not roots:
                # 账面不可得(armed 落账必非空, 这里是账异常/防御面): 保守 confirm, 不猜「异名」
                return {
                    **base,
                    "cls": CLS_CONFIRM,
                    "reasons":
                        [
                            _reason(
                                "finalize_window", CLS_CONFIRM,
                                f"该目录的迁移待收尾(job {job.job_id} 相位 {job.phase}, 数据已迁到 {job.dst}, "
                                "成员经别名做种): 现在添加的种子账面会记在旧路径, 成为删链门的永久依赖"
                                f"({TEXT_ADD_ALIAS_KEEP}) —— 请等 qB 重启收尾完成后再添加, 或确认接受依赖后继续"
                            )
                        ],
                    "notes": [],
                }
            if any(_norm(landing) == _norm(ap) for ap in alias_paths):
                # (1) 落点撞链接路径(同名文件, §3.6 场景 2/3): 同内容 = 经链接共享、真依赖;
                #   不同内容 = 写入将覆盖链接目标数据
                return {
                    **base,
                    "cls": CLS_CONFIRM,
                    "reasons":
                        [
                            _reason(
                                "finalize_window", CLS_CONFIRM,
                                f"该目录的迁移待收尾(job {job.job_id} 相位 {job.phase}, 数据已迁到 {job.dst}, "
                                f"成员经别名做种): 落点 {landing} 与成员别名链接同名 —— 同内容辅种会经链接"
                                "共享同一份物理数据(账面成为删链门依赖, 收尾完成前别名不会删除); 不同内容则"
                                "写入将覆盖链接目标(已迁到新位置)的数据 —— 请等 qB 重启收尾完成后再添加,"
                                " 或确认接受依赖后继续"
                            )
                        ],
                    "notes": [],
                }
            if under_alias_root(landing, roots) is not None:
                # (2) 落点撞成员链接根(保守): 同名目录碰撞在此接住(内容根目录不是链接),
                #   深层落点顶进内容根面同样拦 —— 账面也会记在旧根成为删链门前缀依赖
                return {
                    **base,
                    "cls": CLS_CONFIRM,
                    "reasons":
                        [
                            _reason(
                                "finalize_window", CLS_CONFIRM,
                                f"该目录的迁移待收尾(job {job.job_id} 相位 {job.phase}, 数据已迁到 {job.dst}, "
                                f"成员经别名做种): 落点 {landing} 与成员别名的内容根重叠 —— 写入可能与别名"
                                "链接交叉(同名目录/深层落点), 账面也会记在旧路径成为删链门的永久依赖"
                                " —— 请等 qB 重启收尾完成后再添加, 或确认接受依赖后继续"
                            )
                        ],
                    "notes": [],
                }
            if facts.landing_is_link:
                # 落点是链接但不在本 job 账上(第三方/他组): 不可判「异名」, 交分支 4 拦
                link_pending = True
                continue
            finalize_ok = True  # (3) 异名候选(§3.6 场景 1, 含 save_path 恰等 src 的等值面:
            # R2 交集判据落地后删链门按文件清单精判依赖, 等值面不再是账面依赖面) —— 继续扫其余 job 的 confirm 面
            continue
        # 其余形态(direct, 无别名): 0711 修法(b)+(a)(计划 26-11-15-2340 刀2, issue
        # 26-11-13-0711 §06)。(b) 落地后 direct 的删链门自有面短路(无别名即无链可删,
        # deps 判据对 direct 无意义 —— 执行侧 _chain_gate_deps 同步), 旧「恰等 src ->
        # confirm」文案「账面成为删链门永久依赖(别名将永不删除)」的前提随之消失:
        # direct 无重定向、无 D16 登记面(alias_roots_of 滤 alias_kind 空), 数据落原盘
        # 真实目录, 构不成任何依赖 —— 维持 confirm 是假托辞的纯摩擦, 按「以代码事实定」
        # 退出 confirm。(a) 告知面(D10)降为 notes: 落点在旧根面(等值或前缀,
        # under_alias_root 单点)时给一条说明性注记, 不弹窗(告知的事实不构成 hazard)。
        # 放行不即刻返回: 先扫完其余 job 的 confirm 面(宁拦勿漏, 与 (3) 同构)。
        if under_alias_root(facts.save_path, (job.src, )) is not None:
            direct_notes.append(
                f"落点在待收尾迁移(job {job.job_id} 相位 {job.phase})的旧根 {job.src} 之下"
                "(direct 形态, 无别名): 数据将落原盘真实目录, 不构成删链门依赖 —— 如非有意"
                "请等收尾完成后再添加"
            )
    # ---- 1b. 移交面(单活任务模型 D4): 接管前任作用域的活任务, 其继承条目同样是
    # confirm 面 —— 放在 (3) 异名放行之前(宁拦勿漏: 异名放行只对自有面成立)。
    base_add = {
        "save_path": facts.save_path,
        "name": facts.name,
        "requested_path": landing,
        "actual_path": None,
        "volume_free": None,
    }
    for job in facts.jobs:
        if job.is_terminal:
            continue
        for entry in job.inherited:
            hit = _inherited_add_confirm(facts, job, entry, base_add)
            if hit is not None:
                return hit

    if finalize_ok and not link_pending:
        # (3) 异名静默放行(§3.6 场景 1): 数据落原盘真实目录, 不经别名、不依赖别名
        return {**base, "cls": CLS_OK, "reasons": [], "notes": direct_notes}

    # ---- 2/3. 别名作用域 ----
    # !这里用「落点是否落在作用域目录内」的本地判定, **不用** job.scope_hit: scope_hit 是
    # 组键解析语义(平铺 job 只认 landing == scope, 见 scope_covers_dir), 而添加预检问的是
    # 「这次写入会不会被别名带走」—— 文件级别名下, 落点(具体文件路径)在内容根内且同名
    # 是链接即命中(gate 3 的 landing_is_link 才是真闸门, 本判定只决定提示口径)。
    for job in facts.jobs:
        if job.is_terminal:
            continue
        if _norm(facts.save_path) != _norm(job.src) or not _within(job.scope, landing):
            continue
        if job.alias_kind == "dir":
            # 尾段取自 _rel_under 单点(刀2: 裸 startswith 前缀切片收编; fold_case=False
            # 保持本支原词法口径 —— landing 由 _join 词法拼接, 归一形尾段与原形一致)
            sp = facts.save_path.replace("\\", "/").rstrip("/")
            rel = _rel_under(landing, sp, fold_case=False) or ""
            actual = _join(job.dst, rel)
            return {
                **base,
                "cls": CLS_CONFIRM,
                "actual_path": actual,
                "volume_free": facts.target_free,
                "reasons":
                    [
                        _reason(
                            "alias_scope", CLS_CONFIRM, f"该目录已迁移到 {job.dst}(目录别名): 新种子将落到 {actual} 而非请求路径 —— "
                            "如这是有意的请确认继续; 取消则不改动落点"
                        )
                    ],
                "notes": [f"目标卷剩余 {facts.target_free} 字节" if facts.target_free is not None else "目标卷剩余不可判定"],
            }
        if facts.landing_is_link:
            return {
                **base,
                "cls": CLS_CONFIRM,
                "actual_path": facts.landing_link_target,
                "volume_free": facts.target_free,
                "reasons":
                    [
                        _reason(
                            "alias_file", CLS_CONFIRM, "该路径当前是迁移别名链接: 写入将直接覆盖已迁到新位置的数据"
                            "(同名不同内容会损坏原组数据) —— 确认是同内容辅种再继续"
                        )
                    ],
                "notes": [],
            }
        # 异名落原盘真实目录: 无影响(§3.6 第 1 行); 0711(a) direct 告知注记并入
        return {**base, "cls": CLS_OK, "reasons": [], "notes": ["落在原盘真实目录, 与别名作用域无交叉"] + direct_notes}

    # ---- 4. 落点本身是链接(无 job 登记: 第三方链接) ----
    if facts.landing_is_link:
        return {
            **base,
            "cls": CLS_CONFIRM,
            "actual_path": facts.landing_link_target,
            "volume_free": facts.target_free,
            "reasons":
                [
                    _reason(
                        "alias_path", CLS_CONFIRM,
                        f"该路径当前是一条链接({facts.landing_link_kind} -> {facts.landing_link_target}): "
                        "添加将写入链接目标而非请求路径"
                    )
                ],
            "notes": [],
        }
    return {**base, "cls": CLS_OK, "reasons": [], "notes": direct_notes}


# ---------------------------------------------------------------- 同卷证明(§2.4)


def same_volume_proof(qb_free: Optional[int], local_free: Optional[int]) -> bool:
    """§2.4 同卷证明: qB 上报的 free_space_on_disk 与本机源卷剩余**同量级**才算同盘

    任一侧读不到(未同步/容器) ⇒ False(不可判定 ⇒ 按不同盘处理, 保守)。证据口径来自
    §2.4 真机实测(两侧完全相等), 但作为**闸门**必须带写盘抖动容差: qB 上报与本机读取
    之间隔着一个同步周期, 期间任何写盘都会让剩余空间漂移 —— 完全相等做判据必然间歇性
    误拒(实测并行写盘下漂移即可触发)。容差 = max(2% 相对, 1GiB 绝对): 真不同盘的剩余
    空间通常差数量级, 不会落进容差带。
    """
    if qb_free is None or local_free is None:
        return False
    tolerance = max(1 << 30, int(local_free * 0.02))
    return abs(qb_free - local_free) <= tolerance


# ---------------------------------------------------------------- job 落账与恢复(P3/P6)


def job_id_for(mover: str, dst: str, src: str = "") -> str:
    """job_id = (mover, src, dst) 的稳定摘要 —— 同组同目标重复发起落同一条(幂等)

    不做时间戳: 同一组迁到同一目标的第二次发起应在「未收尾拦截」闸门被挡(S10),
    而不是靠 id 不同绕过; 同一 job 的重复 execute 命中同一条, 不产生第二份账。
    """
    import hashlib

    raw = f"{mover}|{src}|{dst}"
    return "jr-" + hashlib.sha1(raw.encode("utf-8")).hexdigest()[:12]


def job_to_dict(job: RelocateJob) -> dict:
    """job -> state.json 落账形态(纯数据: 元组转 list, 供 JSON 序列化)"""
    return {
        "job_id": job.job_id,
        "hashes": list(job.hashes),
        "mover": job.mover,
        "src": job.src,
        "dst": job.dst,
        "scope": job.scope,
        "alias_kind": job.alias_kind,
        "alias_paths": list(job.alias_paths),
        "phase": job.phase,
        "reason": job.reason,
        "created_at": job.created_at,
        "armed_at": job.armed_at,
        "updated_at": job.updated_at,
        "resume_hashes": list(job.resume_hashes),
        "resume_pending": list(job.resume_pending),
        "resume_retries": int(job.resume_retries),
        "attempts": job.attempts,
        "last_error": job.last_error,
        "plan": job.plan,
        "move_issued": job.move_issued,
        "tag_on": job.tag_on,
        "origin": job.origin,
        "absent_counts": [[str(h), int(n)] for h, n in (job.absent_counts or ())],
    }


def job_from_dict(d: Any) -> Optional[RelocateJob]:
    """state.json 条目 -> RelocateJob; 形状不符/缺 job_id 返回 None(坏条目跳过, 不炸)"""
    if not isinstance(d, dict) or not d.get("job_id"):
        return None
    try:
        return RelocateJob(
            job_id=str(d["job_id"]),
            hashes=tuple(d.get("hashes") or ()),
            mover=str(d.get("mover") or ""),
            src=str(d.get("src") or ""),
            dst=str(d.get("dst") or ""),
            scope=str(d.get("scope") or ""),
            alias_kind=str(d.get("alias_kind") or ""),
            alias_paths=tuple(d.get("alias_paths") or ()),
            # 旧账相位前向映射(S4 迁移口径): removing/removed/finalizing -> armed(非终态
            # 不丢现场); 终态与新相位原样。未知值原样透传(旧 reader 不炸原则: 非终态且
            # 不在任何相位分支里 = 推进分派静默跳过, 不炸不误判终态)。
            phase=LEGACY_PHASE_MAP.get(str(d.get("phase") or ""), str(d.get("phase") or PHASE_MOVING)),
            reason=str(d.get("reason") or ""),
            created_at=float(d.get("created_at") or 0.0),
            armed_at=float(d.get("armed_at") or 0.0),
            updated_at=float(d.get("updated_at") or 0.0),
            resume_hashes=tuple(d.get("resume_hashes") or ()),
            # 恢复确认账(旧账缺失 = 空账); 坏形条目由外层 except (TypeError, ValueError)
            # 兜成整条跳过, 与 attempts/updated_at 等既有标量同一容错口径
            resume_pending=tuple(str(h) for h in (d.get("resume_pending") or ())),
            resume_retries=int(d.get("resume_retries") or 0),
            attempts=int(d.get("attempts") or 0),
            last_error=str(d.get("last_error") or ""),
            plan=d.get("plan") if isinstance(d.get("plan"), dict) else None,
            move_issued=bool(d.get("move_issued")),
            tag_on=bool(d.get("tag_on")),
            origin=str(d.get("origin") or "unknown"),
            # R4 缺席计数账(旧账缺失 = 空账); 坏形条目逐条跳过, 不炸
            absent_counts=_absent_counts_from(d.get("absent_counts")),
        )
    except (TypeError, ValueError):
        return None


def _absent_counts_from(raw: Any) -> Tuple[Tuple[str, int], ...]:
    """state.json 的 absent_counts 条目 -> tuple-of-pairs(R4); 非法条目逐条跳过"""
    if not isinstance(raw, (list, tuple)):
        return ()
    out: list = []
    for item in raw:
        if not isinstance(item, (list, tuple)) or len(item) != 2:
            continue
        h, n = item
        if not isinstance(h, str) or not h or isinstance(n, bool) or not isinstance(n, int) or n < 0:
            continue
        out.append((h, n))
    return tuple(out)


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


def job_rank(job: Mapping) -> tuple:
    """同一 hash 多 job 时的选取序: 非终态优先, 再按 updated_at 新→旧, 最后 job_id 稳定兜底"""
    terminal = str(job.get("phase") or PHASE_MOVING) in TERMINAL_PHASES
    return (not terminal, float(job.get("updated_at") or 0.0), str(job.get("job_id") or ""))


def content_root_of(save_path: str, files: Sequence[str]) -> str:
    """内容根路径(目录别名的作用域; 平铺/混合 = save_path 本身)"""
    _flat, rel = layout_of(save_path, files)
    return _join(save_path, rel) if rel else save_path


# reason_code 词表(foreign 同组识别三态; 机器码, 进测试断言与 docstring; 不进 state/界面文案)
FSG_SAME_ROOT_NAME = "same_root_and_name"  # 内容根等值且文件名相交: 同组, 放行 D4
FSG_SIBLING_ROOT = "sibling_root"  # 候选内容根 != job.scope: 异内容根兄弟, 静默丢弃
FSG_SIBLING_FLAT = "sibling_flat"  # 同内容根(含平铺退化)但文件名无交集: 异内容兄弟, 丢弃
FSG_UNAVAILABLE = "unavailable"  # 清单/scope/plan 不可得: 保守放行 D4(不静默吞真命中)


def foreign_same_group_of(
    save_path: str,
    files: Sequence[str],
    scope: str,
    plan_files: Sequence[Any],
) -> dict:
    """foreign B1 内容根预筛的**独立同组识别权威**(issue 26-12-14-2023, 坑档第 6 踩根治)

    判的是「这颗旧路径候选种子是否属于命中 job 的迁移组」，与删链门依赖权威
    ``alias_dependency_of`` 是**两个不同语义**: 后者是安全决策(清单不可得保守计依赖,
    漏拦=误删数据), 前者是识别决策(按内容根 + 文件名精判, 保守=误告警噪音)。2211 把
    foreign 门收编去消费后者, 在 job 收官清空 alias_paths(relocate_exec.py done 写点)后
    退化成 files_unavailable → depends=True → B1 对全部兄弟种子放穿 → D4 mismatch 洪泛
    (15/26-12 两次 + 12-14 第 6 踩)。本函数把识别判据收成自己的单点, **只消费稳定账面**
    (scope + plan.files, 收官不清), 不看 job 相位、不依赖 alias_paths。

    输入 -> 输出 ``{same_group: Optional[bool], form: str, reason_code: str}``:
    - same_group=True:  同组(内容根等值且文件名相交) -> 放行进 D4 精确清单比对;
    - same_group=False: 异内容根兄弟 / 同根但文件名无交集 -> 静默丢弃(不入 notified 不告警);
    - same_group=None:  不可判定(files / scope 空, 或内容根等值但 plan 文件名空) -> 保守
      放行 D4(延续既有 D2 口径: 不把事实缺失误判成「内容根不符」, 真命中下个时机扫重试)。

    判据分层(plan_files 元素兼容 ``(name, size)`` 二元组与裸字符串, 与文件清单同形):
    1. 不可判定: save_path / scope / files 空任一 -> None(保守)。**plan 空不在此挡** ——
       内容根不等的目录兄弟不需要 plan 即可判(口径 2), 提前 None 会误放行这类兄弟。
    2. 内容根维度: ``content_root_of(save_path, files)`` 与 scope 归一恰等才继续;
       不等(目录形态兄弟, 内容根在子段) -> False(sibling_root)。
    3. 文件名维度(覆盖平铺退化 scope==src 时内容根恒等的情形): plan 文件名空 -> None
       (保守); 非空时候选相对路径集与 plan 文件名集**按 basename 求交** —— 命中
       (same_root_and_name) -> True; 无交集(sibling_flat) -> False。用 basename 而非整条
       相对路径: qB 平铺形态 files 不带 info 根前缀, plan.files 也存原名(见 _plan_files),
       且 NoSubfolder 剥根两形态一致; 归一走 _norm(fold_case=False) 词法口径(与 D4 清单
       比对的 fold_case=False 同口径, 严格同名才算交集, 避免大小写折叠把不同文件误并)。
       不相交判定必须清单可得 — 空表已在口径 1/3 挡成 None。

    纯函数: 不触盘、不读 qB、不写 state, 与 alias_dependency_of 并列互不消费。
    """
    n_sp = _norm(save_path, fold_case=False)
    n_scope = _norm(scope, fold_case=False)
    names = [str(f) for f in (files or ()) if str(f or "").strip()]
    plan_names = []
    for item in (plan_files or ()):
        if isinstance(item, (list, tuple)):
            if item:
                plan_names.append(str(item[0]))
        elif str(item or "").strip():
            plan_names.append(str(item))
    # 口径 1: save_path / scope / 候选清单空 = 内容根不可判定 -> 保守放行。注意 plan 空
    # **不在此挡** —— 内容根不等的目录兄弟不需要 plan 就能判(口径 2), 提前 return None
    # 会把这类兄弟误放行(旧 dir 兄弟守阵依赖此路)。
    if not n_sp or not n_scope or not names:
        return {"same_group": None, "form": "file", "reason_code": FSG_UNAVAILABLE}
    if _norm(content_root_of(save_path, names), fold_case=False) != n_scope:
        return {"same_group": False, "form": "dir", "reason_code": FSG_SIBLING_ROOT}
    # 口径 3: 内容根等值(含平铺退化 scope==src)—— 此时才需要 plan 文件名区分同组兄弟;
    # plan 文件名不可得 = 不可判定 -> 保守放行(不把事实缺失当异内容兄弟)。
    if not plan_names:
        return {"same_group": None, "form": "file", "reason_code": FSG_UNAVAILABLE}
    cand = {_norm(n.replace("\\", "/").rsplit("/", 1)[-1], fold_case=False) for n in names}
    want = {_norm(n.replace("\\", "/").rsplit("/", 1)[-1], fold_case=False) for n in plan_names}
    if cand & want:
        return {"same_group": True, "form": "file", "reason_code": FSG_SAME_ROOT_NAME}
    return {"same_group": False, "form": "file", "reason_code": FSG_SIBLING_FLAT}


def foreign_gate_passes(
    save_path: str,
    files: Sequence[str],
    scope: str,
    job: Any = None,
) -> bool:
    """外部候选门内容根预筛(计划 26-11-21-1600 B1): 候选内容根与命中 job 的 scope 同根才放行

    外部旧路径种子侦测面的判定门收窄(pitfall: save-path-equality-sibling-trap)—— qB 的
    save_path 是下载保存根目录, 内容根在其下一层, 同一根下全部种子都过「save_path 归一恰等
    旧根」纯路径门。本判定经 content_root_of 现算候选内容根, 与命中 job 的 scope(建账
    content_root_of 产物 = 该组内容根, exec 侧落账单点)归一恰等才放行进 D4 文件清单比对;
    不等 -> False(调用方静默丢弃候选: 不入 notified 不呈现, D2/D6 —— 预筛只丢通知/纳入
    候选, 丢错下个时机扫重试, 保守向)。

    全形态语义:
    - files 空(文件表拉取失败/事实缺失)= 内容根不可判定 -> True 保守回落 D4(不把事实
      缺失误判成「内容根不符」; D4 对空表同样按 None 口径出队待时机重扫);
    - 平铺/混合退化形态: content_root_of 回落 save_path 本身, 与退化 scope(scope=save_path,
      平铺/混合组的建账形)恒等值 -> 恒过回落 D4(现行为不变; D2 拍板接受残留: 平铺/混合组
      scope 下兄弟种子仍交 D4 文件清单比对兜底); 目录候选 x 目录 scope 不同段(或平铺候选
      x 目录 scope)不等值 -> False(兄弟目录种子丢弃面, issue 26-11-21-1500);
    - scope 空(账面畸形/不可靠)与 save_path 空(调用方预门已挡的退化形, classify 口径):
      不可判定 -> True 保守放行;
    - 大小写: job=None 的旧纯内容根形态按平台折叠(_norm 默认口径, 与 scope_hit 作用域判定
      一致: Windows 不敏感 / POSIX 敏感); 有 job 走 foreign_same_group_of 时按词法严格口径
      (fold_case=False, 与 D4 清单比对同口径 —— 严格同名才算同组文件, 避免大小写折叠把不同
      文件误并); 斜杠/反斜杠形态归一平台无关。
    """
    if not save_path or not files or not scope:
        return True  # 不可判定形态(空文件表/scope 不可靠/save_path 退化): 保守放行回落 D4
    if job is None:
        return _norm(content_root_of(save_path, files)) == _norm(scope)
    # 判据归属(issue 26-12-14-2023, 坑档第 6 踩根治): foreign B1 同组识别走**独立权威**
    # foreign_same_group_of, 不再消费删链门的依赖权威 alias_dependency_of —— 后者空
    # alias_paths(done job 收官清空)时保守 depends=True, 把异内容兄弟全放进 D4 误告警。
    # 新权威只消费稳定账面(scope + plan.files): 内容根等值 + 文件名交集; 清单不可得
    # 保守放行(None)延用既有口径。plan.files 从 job.plan 读(dict/对象两形态兼容)。
    plan = _job_field(job, "plan", None)
    if isinstance(plan, Mapping):
        plan_files = plan.get("files") or ()
    else:
        plan_files = getattr(plan, "files", ()) or ()
    verdict = foreign_same_group_of(save_path, files, scope, plan_files)
    same = verdict["same_group"]
    return True if same is None else bool(same)


def resolve_physical(
    save_path: str,
    content_root: str,
    jobs: Sequence[RelocateJob],
    *,
    hashes: Sequence[str],
    files: Optional[Any] = None
) -> str:
    """三层物理位置解析之**第 1 层**: 自有 job 作用域登记表(零 syscall, §3.4)

    逐文件链接不改变目录 realpath, 故组键必须靠登记表才能把「还指着 S 的成员」与
    「已被 qB 搬到 T 的 mover」并成同一组 —— 解析命中返回 dst, 未命中原样返回
    (与今天逐字节一致, 开关关/无 job 时零行为差)。

    hashes / files = 被解析种子的成员 hash(必填)与声明文件表(可选, 透传 scope_hit):
    逐文件链接形态只解析本 job 的成员或声明文件恰是 plan 文件的种子, 同文件夹的
    别组原样返回; 目录别名形态不要求成员。
    """
    for job in jobs:
        if job.is_terminal:
            continue
        if job.scope_hit(save_path, content_root, hashes=hashes, files=files):
            return job.dst
    return save_path


# (S4 退役注记) 旧链的 finalize_scope_candidate/finalize_members「动态收尾集合」随
# ACT_FINALIZE 归位链整体退役(0420 证伪): 新链收尾 = qB 重启后全员 save_path 等值核验
# + 删链门依赖扫描(核验+删链推进单点在 relocate_exec._step_verify, S4 后半落地),
# 不再需要「把落进作用域的新成员一并 setLocation」的账面恢复链。

# ---------------------------------------------------------------- 停滞判据与执行期恢复(P3)

STALL_OK = "ok"  # 正常搬运中
STALL_WARN = "warn"  # 超过 move_warn_after 仍在搬: 只提示, 不判失败
STALL_FAILED = "stalled"  # 停滞: dst 不增长且 qB 不在 moving 超过 move_stall_timeout


def stall_verdict(
    sample_grew: bool, qb_moving: bool, elapsed: float, warn_after: float, stall_timeout: float, stalled_for: float
) -> str:
    """停滞判据(D12/D13): 不做墙钟超时 —— 长耗时只提示, 只有「停滞」才判失败

    - qB 在 moving ⇒ 永远不判失败(几十 GB~TB 级搬运可能远超预期, 等得久不是失败理由);
      超过 warn_after ⇒ warn(转 watching, 界面显示「已超预期时间」)。
    - 不在 moving 且 dst 体积不增长 ⇒ 累计 stalled_for; 超过 stall_timeout ⇒ stalled。
    """
    if qb_moving:
        return STALL_WARN if elapsed >= warn_after else STALL_OK
    if sample_grew:
        return STALL_WARN if elapsed >= warn_after else STALL_OK
    if stalled_for >= stall_timeout:
        return STALL_FAILED
    return STALL_WARN if elapsed >= warn_after else STALL_OK


RECOVER_POLL = "poll"  # qB 仍在搬(moving): 继续轮询, 不重新下发
RECOVER_RESUME = "resume"  # save_path 已到 dst: 补做 moved 之后的步骤
RECOVER_STALLED = "failed_stalled"  # 已不在 moving 且 dst 无数据/部分数据: 失败, 现场保留


def recover_exec_phase(qb_moving: bool, save_path_at_dst: bool, dst_has_data: bool) -> str:
    """执行期崩溃恢复(phase ∈ {moving, moved}, guardian 尚未武装, journal 可能不存在)

    只按 qB 现场判(§3.5): moving ⇒ 继续轮询(不重发 setLocation, 会排队/覆盖);
    save_path==dst ⇒ 补做后续; 否则按停滞失败(现场保留, 不搬回)。
    """
    if qb_moving:
        return RECOVER_POLL
    if save_path_at_dst or dst_has_data:
        return RECOVER_RESUME
    return RECOVER_STALLED


# ---------------------------------------------------------------- 对账表(S4 新链, 计划 26-11-05-0808 §3.2「对账与生命周期」行)
# 旧表 9 动作(S4 退役注记):
# - ACT_RESPAWN/ACT_REDELETE -> ACT_ENSURE_DAEMON 合并替代(回收 daemon 重拉, per-job
#   pid 锁/心跳/RESPAWN_BACKOFF 退避一并退役, D12);
# - ACT_REVERT_INTENT -> 随「先删别名再归位」意图链退役(新链无删别名意图相位);
# - ACT_FINALIZE -> 随 missingFiles 预期输入/setLocation 归位链退役(0420 证伪);
# - ACT_DONE_EXTERNAL -> 并入核验+删链推进(ACT_VERIFY: 全员 save_path==dst 就是核验
#   通过的充分证据, 后续删链在 _step_verify 单点);
# - ACT_FAILED_TIMEOUT -> 退役(D10 收敛公理: journal 悬挂是良性态, 反馈面提示「重启 qB
#   即完成」, 不判 failed —— 失败态必须收敛到「别名在/成员可读/journal 待重放」);
# - ACT_FAILED_GONE -> 退役(种子被删的现场处置并入 S4 后半核验面的依赖扫描口径,
#   悬挂态单项良性, 不再在判据层抢判 failed)。

ACT_WAIT = "wait"  # 等(armed 做种中 / qB 不在等下线窗口 / pending 由 daemon 处理)
ACT_REBUILD = "rebuild_links"  # 别名丢失 + qB 在 ⇒ 从 job 账重建别名回 armed(rebuild-from-journal 判据侧)
ACT_VERIFY = "verify_chain"  # 全员 save_path 已在目标位置 ⇒ 核验+删链推进(体在 relocate_exec._step_verify)
ACT_ENSURE_DAEMON = "ensure_daemon"  # pending 非空且回收 daemon 死/心跳过期 ⇒ 重拉 recycle_daemon
# journal failed 相位的三个处置(issue 26-11-07-0527 #3: 收尾校验失败写下的 journal 相位
# failed 原先无任何消费者, daemon 重拉后整包覆盖失败证据, job 永不收敛 failed 终态):
ACT_FAIL_TERMINAL = "fail_terminal"  # 证据可信(有 reason 且 ts 不早于本生命周期)⇒ 转 job failed 终态
ACT_FAIL_SUSPECT = "fail_suspect"  # 证据形态可疑(reason/ts 缺失坏形)⇒ 保守搁置: WARNING 留人工, 不转终态
# 陈旧残留(ts 早于本生命周期锚点 = 同 job_id 再迁移的上一世账)⇒ 执行体清账
# (relocate_journal.clear_journal)后按无账现场重评常规表 —— failed 入 STOP_PHASES 后
# daemon 对该 job_id 退休, 残留账不清则新生命周期的改写/重放被永久堵死(死锁在 armed)
ACT_FAIL_STALE = "fail_stale"

# 重试退避与上限(防无界重试): 建链必失败的环境(权限不足 / 未开 Windows 开发者模式且
# allow_uac 关 —— 预检文案自己点名的常见环境)里, 「别名丢失 → 对账 REBUILD → 置 MOVED
# 重建 → 再失败」会每 1-2 个 tick 一轮 create-fail-delete 且永不终态(WARNING 刷屏)。
# 这类失败不是抖动, 靠退避拉开间隔 + 达到上限转 failed 留现场才能收敛。
# 取常量而非配置键: 这是执行体的内部节拍, 不是用户该调的策略面 —— 重试次数由
# job.attempts 记账(落 state, 重启不丢)。
REBUILD_MAX_ATTEMPTS = 3  # 重建别名的重试上限(超出 ⇒ failed 留现场交人)
REBUILD_BACKOFF = 300.0  # 秒; 两次重建之间的最小间隔
DAEMON_RESPAWN_BACKOFF = 60.0  # 秒; 回收 daemon 两次重拉之间的最小间隔(ACT_ENSURE_DAEMON 节流;
# 旧 RESPAWN_BACKOFF 随 per-job guardian 退役, 本常量承接其「防 Popen 每 tick 空拉」职责)

#: 回收 daemon 心跳过期线(daemon 侧节拍常量在 tools/recycle_daemon.py HEARTBEAT_MAX_AGE,
#: 两处同值是「daemon 写侧节拍 / 对账读侧判线」的配对 —— 不互相 import, 避免 core→tools 依赖)。
DAEMON_HEARTBEAT_MAX_AGE = 60.0

# rebuild_exhausted 人读文案的 last_error 判别标记(issue 26-12-05-0530): 生产实测建链撞
# WinError 183(自链接)也被旧文案说成「通常是权限不足」, 把人引去查权限。错误码带右中括号
# 精确匹配, 免得 WinError 5 吞掉 WinError 50/53 这类同前缀的别的码。
_SELF_LINK_MARK = "拒绝自链接"  # 执行侧 _build_links 的自链接拒绝文案
_EXISTS_MARKS = ("[WinError 183]", "File exists", "已存在")
_DENIED_MARKS = ("[WinError 5]", "Permission denied", "拒绝访问")


def rebuild_exhausted_hint(last_error: str) -> str:
    """rebuild_exhausted 的人读提示: 按最后一次建链错误(last_error)分流(纯函数)

    - 自链接拒绝: 链接位与目标是同一路径 —— 不是权限问题;
    - 已存在类(WinError 183 / File exists): 链接位上已有同名内容 —— 不是权限问题;
    - 拒绝访问类(WinError 5 / Permission denied): 权限不足;
    - 其余: 通用说法(未开开发者模式且 allow_uac 关等建链必失败环境, 文案不猜具体原因)。
    """
    text = str(last_error or "")
    if _SELF_LINK_MARK in text:
        return "链接位与目标是同一路径(源位置被解析成了目标位置, 多为作用域登记异常), 不是权限问题"
    if any(mark in text for mark in _EXISTS_MARKS):
        return "链接位上已有同名内容(多为源/目标位置解析异常或目标残留), 不是权限问题"
    if any(mark in text for mark in _DENIED_MARKS):
        return "通常是权限不足(建链被系统拒绝访问), 修好后重新发起即可"
    return "通常是权限不足, 修好后重新发起即可"


def ensure_daemon_action(*, pending: int, daemon_stale: bool) -> str:
    """新链对账判据(纯函数)

    - pending 集空 ⇒ wait: 没有待改写成员, daemon 自会宽限退出, 对账不拉
      (拉了也只会空转一个宽限周期, 纯浪费);
    - daemon 健康在位(pid 活且心跳未过期)⇒ wait: 至多一个 watcher(D12), 重复拉起
      会被 pid 抢占退位, 无意义抖动;
    - 两者同时成立(pending 非空 + daemon 死/心跳过期)⇒ ensure_daemon: 重拉
      recycle_daemon(subprocess, 执行体侧处置, 绝不 taskkill)。
    """
    if pending <= 0 or not daemon_stale:
        return ACT_WAIT
    return ACT_ENSURE_DAEMON


def reconcile(
    job: RelocateJob,
    *,
    alias_present: bool = True,
    qb_up: bool = True,
    all_at_dst: bool = False,
    journal_phase: str = "",
    journal_reason: str = "",
    journal_ts: Optional[float] = None
) -> str:
    """收尾窗(armed/rewritten)对账表: (别名在?, qB 在?, 全员已到目标?) -> 处置动作(纯函数)

    新链判据只认**证据**而非意图相位 —— 收尾窗没有「先删别名再归位」的意图账, 三个
    输入把现场分干净:
    - journal 相位 failed(issue 26-11-07-0527 #3): 收尾校验失败的证据账, 处置优先于
      三输入现场推进 —— 证据可信 ⇒ ACT_FAIL_TERMINAL(消费转 failed 终态); 形态可疑 ⇒
      ACT_FAIL_SUSPECT(保守搁置留人工); 陈旧残留 ⇒ ACT_FAIL_STALE(执行体清账后按
      无账现场重评三输入 —— 本表不再回落, 重拉判据的恢复在执行体清账之后);
    - 全员已在目标位置(改写生效/qB 重启加载完成或外部归位)⇒ ACT_VERIFY: 核验+删链
      推进(全员逐成员等值核验、删链门依赖扫描与删别名在 _step_verify 单点);
    - 别名丢失而 qB 在线 ⇒ ACT_REBUILD: 从 job 账(alias_paths/plan)重建别名回 armed
      (journal 条目重建别名 = rebuild-from-journal 的判据面; qB 不在时不重建 —— 下线
      窗口是 daemon 的改写现场, 重建动作等 qB 回来);
    - 其余(armed 做种中 / qB 不在)⇒ ACT_WAIT。pending 集与 daemon 存活的对账不进本表
      —— ACT_ENSURE_DAEMON 判据独立(ensure_daemon_action), 由执行体每拍顺带判。
    """
    if journal_phase == PHASE_FAILED:
        # 失败证据三态(消费/搁置/陈旧清账)处置优先于现场推进; 陈旧清账与恢复重拉在执行体
        return _journal_failed_action(job, reason=journal_reason, ts=journal_ts)
    if all_at_dst and qb_up:
        return ACT_VERIFY
    if not alias_present and qb_up:
        return ACT_REBUILD
    return ACT_WAIT


def _journal_failed_action(job: RelocateJob, *, reason: str, ts: Optional[float]) -> str:
    """journal failed 相位的消费判定(纯函数; reconcile 的 failed 分支单点)

    判定次序: **陈旧优先于可疑** —— ts 可解析且早于锚点 = 上一生命周期的残留账
    (job_id 由 mover/src/dst 摘要而来, 同组同目标再迁移复用同 id), 证据形态再残缺也
    只属于上一世, 清账让位新生命周期(否则同 id 再迁移死锁在 armed), 不落入可疑搁置。

    - ACT_FAIL_STALE: ts 可解析且早于本生命周期锚点 —— 锚点取 armed_at(arm 之后收尾链
      才可能写下失败), 缺则退 created_at; 执行体清账(clear_journal)后按无账现场重评;
    - ACT_FAIL_SUSPECT: reason 缺失/空 或 ts 缺失/坏形, 或锚点缺失(两账皆 0 = 既无法
      证明新鲜也无从证伪陈旧)—— 宁可保守: 不转终态留人工, 绝不把可疑证据误判成终态;
    - ACT_FAIL_TERMINAL: reason 非空且 ts 不早于锚点 —— 本生命周期内写下的失败证据,
      执行体据此转 failed 终态并把证据原文保留进 reason/last_error。
    """
    anchor = job.armed_at if job.armed_at > 0 else job.created_at
    ts_f: Optional[float] = None
    if ts is not None:
        try:
            ts_f = float(ts)
        except (TypeError, ValueError):
            ts_f = None
    if ts_f is not None and anchor > 0 and ts_f < anchor:
        return ACT_FAIL_STALE
    if not str(reason or "").strip() or ts_f is None or anchor <= 0:
        return ACT_FAIL_SUSPECT
    return ACT_FAIL_TERMINAL


# ---------------------------------------------------------------- 核验与删链门(S4 后半)

# 非终态 job 的 reason 码(收尾窗推进/悬挂语义; job_to_dict/job_from_dict 原样透传,
# WebUI 反馈面 finalize_face 按 reason 分流提示):
REASON_VERIFY_FAILED = "verify_failed"  # 核验未过: 成员 save_path 未到目标(journal 悬挂, 良性态)
REASON_CHAIN_DEPS = "chain_deps"  # 删链门依赖未清: 仍有种子 save_path 位于旧根(等值或前缀)
REASON_FINALIZED = "finalized"  # 收尾完成(核验通过 + 删链门依赖清零, 已在线删别名)
REASON_MEMBERS_GONE = "members_gone"  # 成员已删除, 组账收缩(R4 收缩事件注记; 计划 26-11-13-0448 §03 R4)

# 成员收缩钉值(R4, 计划 26-11-13-0448 §03 R4, D5): 连续缺席拍数达到即从 job.hashes 收缩。
# 取常量而非配置键: 执行体内部节拍(与 REBUILD_MAX_ATTEMPTS 同理), 非用户策略面。钉 3 的
# 依据: 缺席证据(增量轮 torrents_removed / 本程序自删待报集)在删除后**第一拍**即得
# (报告 26-11-13-0617 E5 实证: qB 5.2.3 删种即删 BT_backup fastresume, 仅账面 0.03s /
# 连文件 0.02s 内消失 —— 账面消失先于一切判定), N=3 拍(默认节拍 sync 1.5s / main_tick 2s
# 下约 4-6s)足够骑过单轮同步抖动与「删除当拍恰逢判定窗错过」, 又不把「删种 -> 收缩」
# 拖长到用户可感; 全部删光后空集核验 -> 删链门 -> 收尾自然走通。
ABSENCE_SHRINK_ROUNDS = 3


def absence_shrink(
    hashes: Sequence[str],
    present: Collection[str],
    counts: Mapping[str, int],
    *,
    removals: Collection[str] = (),
    gate: bool = True,
    threshold: int = ABSENCE_SHRINK_ROUNDS,
) -> Tuple[Tuple[str, ...], Tuple[Tuple[str, int], ...], Tuple[str, ...]]:
    """收尾窗成员收缩判据(R4, 计划 26-11-13-0448 §03 R4, D5; 纯函数单点)

    补 0808 重定义对账表时丢失的「种子已不存在」收敛行(1604 §3.5 原行): 成员从 qB 消失
    后 all_at_dst 恒 False -> job 恒 ACT_WAIT 悬挂; 本判据按「连续 N 拍权威缺席」把该成员
    从 job.hashes 收缩, 让剩余成员(或空集)的核验/删链门/收尾链自然走通。

    逐成员规则(表驱动):
    - 在快照(present) -> 计数复位(从账里摘除 —— 成员回归的正证据, 无条件生效);
    - 缺席且本轮有权威删除证据(removals 命中) -> 计数 +1(确认起点);
    - 缺席且计数已 >0(此前已确认过删除, 删除后不再重复上报) -> 计数 +1(确认延续);
    - 缺席且无证据且计数 0(「静默缺席」) -> **不计数**(暂停): 快照基线不全的形态
      (qB 重启加载窗成员未加载完 / 全量轮基线重建)与此同形 —— 宁慢勿误删(黄金法则 2),
      绝不把「还没加载」当成「已删除」;
    - 计数达 threshold -> 收缩(移出 hashes, 计数账随之摘除)。
    gate=False(qB 离线 / 快照陈旧 / 全量轮) -> 整拍跳过: **既不计数也不复位**(§07
    「收缩误判」对策行)。

    返回 (保留 hashes 原序, 新计数账 tuple-of-pairs, 本拍收缩的 hashes)。
    """
    threshold = max(1, int(threshold))
    if not gate:
        return tuple(hashes), tuple(sorted((str(h), int(c)) for h, c in dict(counts or {}).items())), ()
    present_set = set(present or ())
    removal_set = set(removals or ())
    new_counts: dict = dict(counts or {})
    kept: list = []
    shrunk: list = []
    for h in hashes:
        h = str(h)
        if not h:
            continue
        if h in present_set:
            new_counts.pop(h, None)  # 成员回归: 计数复位(跨轮持久语义的复位面)
            kept.append(h)
            continue
        n = int(new_counts.get(h, 0) or 0)
        if h in removal_set or n > 0:
            n += 1
        if n >= threshold:
            shrunk.append(h)
            new_counts.pop(h, None)
        elif n > 0:
            new_counts[h] = n
            kept.append(h)
        else:
            kept.append(h)  # 静默缺席未确认: 不落 0 账(无计数语义, 等价缺席)
    return tuple(kept), tuple(sorted(new_counts.items())), tuple(shrunk)


def under_alias_root(path: str, roots: Iterable[str]) -> Optional[str]:
    """path 是否落在任一根**之上**(等值)或**之内**(前缀); 命中返回该根的归一形, 未命中 None

    删链门与删种拦截**共用的判据单点**(计划 26-11-05-0808 §2.3 N5 教训): 纯前缀判据
    (p.startswith(root + "/"))会漏拦 save_path **恰等于**根的形态(N5 实测: 门外共享者
    的 save_path 与组根同值) —— 必须等值 OR 前缀双判据。判定本体收编于 _within 单点
    (计划 26-11-15-2340 刀2), 本函数是多根遍历的命中根回显面。
    """
    if not _norm(path):
        return None
    for root in roots or ():
        if _within(root, path):
            return _norm(root)
    return None


def file_alias_intersects(save_path: str, files: Sequence[str], alias_paths: Sequence[str]) -> Optional[bool]:
    """「候选种子文件清单 x job.alias_paths 交集」判据(R2 删链门 / R3 删种拦截共用谓词,
    计划 26-11-13-0448 §03 R2/R3, D4; 单点纯函数)

    文件级别名形态下, 组外种子是否真依赖/真穿链接, 由「它的文件清单落点是否撞 job 落账的
    链接路径集」精判: 相交 = True(成员身份面 / 同名跨种共享, E3 实证必判依赖), 不相交 =
    False(组外异名的数据落原盘真实目录, 不经别名 —— 两单误拦的修正面), 清单不可得 =
    None(调用侧**保守计依赖/拦**, 宁拦勿漏 —— §01 设计底线, 绝不猜「不相交」)。

    输入口径:
    - save_path: 候选种子 qB 账面 save_path(缺失/空 = 不可判 -> None);
    - files: 该种子 files API 相对路径清单(qB 风格正斜杠)。E7a/E7b 实证(报告
      26-11-13-0617): FILE_LINKS 成员与 NoSubfolder 剥根形态的 files API 名单都与磁盘
      逐项一致, 平铺形态**不带 info 根前缀** —— 本谓词直接 _join(save_path, rel) 绝对化,
      无需剥根校正; 空清单 = 取数失败形态 -> None;
    - alias_paths: job 落账的绝对链接路径集(armed 落账必非空; 空/条目全空串 = 账面异常
      -> None)。
    归一走 _norm 单点(斜杠统一 + normcase 平台折叠)后求交。纯函数不触盘、不读 qB;
    取数在调用侧(relocate_exec 走 PlanMixin._file_map 缓存单点 / qbapi 走
    TorrentRecord.files 同一惰性缓存)。!判空一律按原文(空串): _norm("") 底层 normpath
    恒返回 "." 恒真值(issue 26-11-05-0200 同款防御支), save_path 与 alias_paths 条目都
    不能拿 _norm 真值当判据(评审轮 1 修 3: 条目死过滤会让全空账混进 links 返回 False
    豁免, 违背保守契约)。
    """
    if not files or not str(save_path or "").strip():
        return None
    links = {_norm(ap) for ap in alias_paths or () if str(ap or "").strip()}
    if not links:
        return None  # 账面异常(armed 落账必非空, 空条目混入同口径): 保守, 不猜「不相交」
    for rel in files:
        if _norm(_join(save_path, str(rel))) in links:
            return True
    return False


# ---------------------------------------------------------------- 组内身份/依赖权威(计划 26-12-12-2211)

# reason_code 词表单点(机器码, 进测试断言与文案分流; 不进 state/界面文案)。
DEP_DIRECT_NO_ALIAS = "direct_no_alias"  # 直搬: 无别名即无依赖, 恒不拦
DEP_DIR_REDIRECT = "dir_redirect"  # landing 落在目录别名锚内: 真重定向, actual 有效
DEP_DIR_SCOPE_FILE = "dir_scope_file"  # 等值/兄弟面: 文件清单有文件落 scope 内 -> 真依赖
DEP_DIR_SIBLING = "dir_sibling"  # 等值面兄弟种子: 清单可得且全在 scope 外 -> 无依赖
DEP_DIR_UNRELATED = "dir_unrelated"  # 旧根外且不经别名: 无依赖
DEP_FILE_INTERSECT = "file_alias_intersect"  # 文件级: 文件清单撞 alias_paths -> 真依赖
DEP_FILE_NO_INTERSECT = "file_no_intersect"  # 文件级: 清单可得且不相交 -> 无依赖
DEP_FILES_UNAVAILABLE = "files_unavailable"  # 清单不可得: 保守计依赖(宁拦勿漏)
DEP_NO_JOB = "no_job"  # 无可判定 job: 无别名信息 -> 保守计依赖


def alias_dependency_of(
    job: Any,
    save_path: str,
    name: str,
    files: Optional[Sequence[str]] = None,
) -> dict:
    """组内身份/删链门依赖的**唯一权威**(计划 26-12-12-2211, D4): 四个判定面消费同一裁决

    输入(job 账面 + 候选落点事实) -> 输出结构化裁决 dict:
    ``{depends: bool, form: str, actual_path: Optional[str], reason_code: str}``。
    纯函数: 不触盘、不读 qB、不写 state。form ∈ {"dir", "file", "direct"}(与
    job.alias_kind 词表一致; 历史账用 plan.form 兜底); reason_code 取上方 DEP_* 单点。

    判据分层(收口的是**判据来源**, 不是合并四个面):

    1. form=direct(无别名): 恒 ``depends=False`` —— 无链可删, 无重定向; 清单不可得也
       不放宽成依赖(旧口径 direct 收尾自锁已随 0711 修法 b 退役)。
    2. form=dir(目录别名): ``anchor = job.scope or job.src``(别名真实落点)。
       - ``landing = _join(save_path, name)`` 落在 anchor 内(含等于)= **真重定向面**:
         depends=True, ``actual_path = dst 侧 scope 镜像 + rel-to-anchor``;
       - 等值/兄弟面(landing 在 anchor 外且 save_path 归一恰等 job.src): 兄弟种子
         的内容根不同, 数据落原盘不经别名 —— 清单可得且无文件落 anchor 内 =>
         depends=False(本坑第 4 踩的修正面); 任一文件落 anchor 内 => 真依赖;
         **清单不可得(None/空表)仍保守 depends=True**(宁拦勿漏);
       - 旧根外且不经别名: depends=False。
       ``actual_path`` 只在真重定向面非空 —— 落原盘的等值/兄弟面 **不显示迁移组镜像根**
       (今日 bug: 把同根兄弟种子的落点显示成另一组种子名的内容根)。
    3. form=file(逐文件链接): 走 ``file_alias_intersects`` 单点(文件清单 x alias_paths):
       相交 True / 不相交 False / 清单不可得 None => 保守 True。无目录重定向,
       ``actual_path`` 恒 None(链接目标由展示面独立取, 不冒充目录镜像根)。
    4. job 缺失/不可判定 => 保守 depends=True(宁拦勿漏), form="direct", reason=no_job。

    真值表覆盖: 布局(job.scope == job.src 平铺退化 / scope=src/<段> 嵌套) x 形态
    (dir/file/direct) x 落点关系(等值/前缀内/兄弟/无关) x 清单可得/不可得; 见
    tests/unit/test_relocate_alias_dependency.py。
    """
    if job is None:
        return {
            "depends": True,
            "form": "direct",
            "actual_path": None,
            "reason_code": DEP_NO_JOB,
        }
    kind = str(_job_field(job, "alias_kind", "") or "")
    if not kind:
        kind = {"dir_alias": "dir", "file_links": "file"}.get(_job_form(job), "")
    if not kind and any(str(p or "").strip() for p in (_job_field(job, "alias_paths", ()) or ())):
        # 历史账 alias_kind/plan.form 双缺但 alias_paths 非空 = 建过逐文件链(linked_job_of
        # 同款兜底), 按 file 形态保守判, 不因字段缺失静默降级成 direct 放行。
        kind = "file"
    form = kind if kind in ("dir", "file") else "direct"
    verdict = {"depends": False, "form": form, "actual_path": None, "reason_code": DEP_DIRECT_NO_ALIAS}
    if form == "direct":
        return verdict

    src = str(_job_field(job, "src", "") or "")
    dst = str(_job_field(job, "dst", "") or "")
    anchor = str(_job_field(job, "scope", "") or "") or src
    landing = _join(save_path, name)
    has_files = bool(files) and any(str(f or "").strip() for f in files)

    if form == "dir":
        if _within(anchor, landing):
            tail = _rel_under(landing, anchor) or ""
            root_rel = _rel_under(anchor, src) or ""
            verdict.update(
                {
                    "depends": True,
                    "actual_path": _join(_join(dst, root_rel), tail),
                    "reason_code": DEP_DIR_REDIRECT,
                }
            )
            return verdict
        if _norm(save_path) != _norm(src):
            verdict["reason_code"] = DEP_DIR_UNRELATED
            return verdict
        # 等值面: 只有内容根证据能证明「不经别名」才放行; 清单不可得保守计依赖。
        if not has_files:
            verdict.update({"depends": True, "reason_code": DEP_FILES_UNAVAILABLE})
            return verdict
        if any(_within(anchor, _join(save_path, str(rel))) for rel in files):
            verdict.update({"depends": True, "reason_code": DEP_DIR_SCOPE_FILE})
        else:
            verdict["reason_code"] = DEP_DIR_SIBLING
        return verdict

    # form == file: 逐文件链接无目录重定向, 只按文件清单交集判定。
    hit = file_alias_intersects(save_path, files, _job_field(job, "alias_paths", ()) or ())
    if hit is True:
        verdict.update({"depends": True, "reason_code": DEP_FILE_INTERSECT})
    elif hit is None:
        verdict.update({"depends": True, "reason_code": DEP_FILES_UNAVAILABLE})
    else:
        verdict["reason_code"] = DEP_FILE_NO_INTERSECT
    return verdict


def alias_roots_of(jobs: Iterable[RelocateJob]) -> tuple:
    """活动别名根集(删种拦截 D16 的数据源; 纯函数): [(src, job_id, alias_kind, alias_paths), ...]

    只有**确实建过别名**的非终态 job 才拦: alias_kind 非空(direct 单成员组无别名不拦)
    且 alias_paths 非空(账上有链接记录 —— moving 相位别名尚未建, 不拦; 链接随 moved
    建成后进入拦截, 直到终态退出非终态过滤)。
    R3(计划 26-11-13-0448 §03 R3): 条目随带 alias_kind/alias_paths —— 拦截侧文件级 job
    的 verdict 换「文件清单 x alias_paths 交集」谓词(file_alias_intersects)按形态精判,
    目录级维持全量拦; 四元组在本单点一次产出, 登记与判据不造第二份口径。
    单活任务模型(D4)追加**继承面**: 前任收官为历史后不再入活集, 其移交别名(仍挂在
    旧根, 由活任务统一改指)的删种拦截登记由活任务承接 —— 每条继承条目按自己的旧根
    单独产出一项(逐根判, 同 src 多条目也逐项产出, 消费侧逐条遍历天然支持同 job 多根)。
    """
    out = []
    for job in jobs or ():
        if job.is_terminal:
            continue
        if job.alias_kind and job.alias_paths:
            out.append((job.src, job.job_id, job.alias_kind, job.alias_paths))
        for entry in job.inherited:
            if entry.alias_kind and entry.alias_paths:
                out.append((entry.src, job.job_id, entry.alias_kind, entry.alias_paths))
    return tuple(out)


def relocating_hashes_of(jobs: Iterable[RelocateJob]) -> frozenset:
    """在途整组迁移的成员并集(纯函数): 非终态 job 的 hashes ∪ resume_hashes ∪ plan.extra_members

    让路面(缺文件扫描 / 跳检闸门 / D16 删种文案分型的成员面)的数据源, 生命周期语义 =
    **job 窗口**(非终态即在册, 与 resuming_hashes_of 的账窗口刻意不同):
    - resume_hashes 一并入册: 发起时被按住的成员同在搬迁窗内, 让路保护连续;
    - plan.extra_members(S1a 单活任务模型 D4)一并入册: 前任收官移交的成员由接管 job
      承接让路保护, 与旧模型里前任活着时的登记连续性等价。
    纯派生纪律(计划 26-11-15-2340 S5): 事实由调用方传入(调用侧给 active_jobs() 视图),
    本函数不触盘不读 qB 不写 state; 派生即最新 —— 历史 = RelocateModule._sync_relocating
    整表重算 + 7 处挂点(挂点漏一处登记就滞后一拍, 坑类见 pitfalls/backend/
    derived-registry-sync-points.md), 派生化后无挂点可漏。循环体逐字搬自原 _sync_relocating。
    """
    reg: set = set()
    for job in jobs or ():
        reg.update(job.hashes)
        reg.update(job.resume_hashes)
        reg.update(str(h) for h in ((job.plan or {}).get("extra_members") or ()) if str(h))
    return frozenset(reg)


def resuming_hashes_of(jobs: Iterable[RelocateJob]) -> frozenset:
    """恢复确认账窗口的成员并集(纯函数): resume_pending 非空 job 的挂账成员(fuse 让路口径)

    生命周期语义 = **账窗口, 非 job 窗口**(与 relocating_hashes_of 的 job 级并集刻意不同):
    - 开账(_resume_members 四出口经 _note_resume_state 挂账)即在册 —— 挂账期的回声拉流
      不作保险丝的异常证据; 账闭合(确认回运行态)即出册, armed 恢复运行期的真实拉流恢复
      计连击; 穷尽仍停者继续在册(triggered 分支不补暂停的口径保持)。
    - 扫**全部 job**(终态与否, 调用侧给 _jobs.values() 全量): reconcile 对账口径就是终态
      也扫, 终态挂账 job(armed 期穷尽后同 job 终态仍挂账)的让路窗口不能漏。
    纯派生纪律同 relocating_hashes_of; 历史写入面 = _sync_resuming 整表重算(重算挂点:
    _note_resume_state 落账 + _sync_relocating 漏斗尾), 派生化后无挂点可漏。循环体逐字
    搬自原 _sync_resuming。
    """
    reg: set = set()
    for job in jobs or ():
        if job.resume_pending:
            reg.update(job.resume_pending)
    return frozenset(reg)


def chain_gate_hits(
    save_paths: Iterable[str],
    root: str,
    equal_root: str = "",
    *,
    files_of: Optional[Callable[[str], Sequence[str]]] = None,
    job: Any = None,
) -> tuple:
    """删链门/D16 删种拦截**共用候选面**(纯函数): 作用域根上/内的 save_path 集合 + 恰等
    旧根的并列等值面(N5 双判据, 判据单点 under_alias_root)+ 祖先方向候选格
    (issue 26-11-13-0535)。D16 消费(qbapi._relocate_delete_blocked)以 [sp] 单点调用 +
    equal_root=登记根 形态复用本单点, 候选面口径不造第二份。

    save_paths = qB 全量种子的 save_path(不限于本组 —— 门外共享者/落进作用域的组外种子
    都算依赖, §07 风险表「pending 期组外种子落旧根」行); root = 别名作用域(job.scope,
    计划 26-11-07-1300 R7 重锚: 旧锚 job.src 会把停进旧根兄弟目录的组外种子与嵌套放行形态
    下成员搬后的 save_path=dst 全数顶进依赖集 —— 收尾自锁/假依赖, T1a/E2+E7 实测)。
    equal_root = 旧声明根(job.src)的**仅等值**并列面(R7 评审修复): dir_alias 收尾窗内经
    别名落进作用域的组外种子, 账面 save_path 恰等 job.src(内容根=scope, evaluate_add D16
    分支同款建模并承诺其为删链门永久依赖)—— 只按 scope 前缀判会漏计, 别名被误删后该种子
    断粮且失去 D16 保护。仅并等值不并前缀: job.src 的前缀面正是 R2/E7 要摘掉的假依赖
    (旧根兄弟目录)。本组成员的豁免在调用侧按 hash 过滤(relocate_exec._chain_gate_deps)
    —— 豁免是成员身份语义不是路径语义, 路径层排除会误伤恰同路径的组外种子。
    R2 形态感知(计划 26-11-13-0448 §03 R2): 本函数是**候选面**(scope 前缀 + src 等值面
    预过滤, 便宜)—— 文件级 job(alias_kind="file")的最终 verdict 由消费侧(_chain_gate_deps)
    按「文件清单 x alias_paths 交集」谓词(file_alias_intersects)精判(祖先格命中同样过该
    精判 —— 复用既有谓词, 不造新口径); 目录级等值面命中(sp 归一恰等旧根)由消费侧补
    per-file scope 落点精判(F1, 计划 26-11-22-1714 §03 —— 同根兄弟假依赖豁免面; 删链门
    判定侧 D16 消费(qbapi)自带 R3 交集豁免, 等值面在其冗余, 不做本精判), 其余命中维持
    命中即依赖(祖先格命中 = 内容根恰覆盖旧根, 数据落 junction 树, 真依赖; 嵌套 scope
    形态下按覆盖面偏保守, 宁拦勿漏)。
    0535 祖先方向候选格: 组外种子 save_path 为 equal_root(旧根)的**严格祖先**且其内容根
    恰覆盖旧根(content_root_of(save_path, files) == equal_root)—— 该形态两头(前缀/等值)
    都不命中(生产布局 R:\\Download\\PTing 直接挂下载根下真实可达), 修复前误清零导致
    收尾删别名断粮。files_of = save_path -> 该种子文件相对路径清单 的取数回调(调用侧
    _file_map 缓存单点; 只对严格祖先形态的 save_path 调用, 开销有界; None = 不启用该格,
    旧调用面零行为差)。清单不可得(空表/取数失败) = 内容根不可判 -> 该格不命中(候选面
    不猜; 精判面的「宁拦勿漏」契约在消费侧 file_alias_intersects)。
    返回命中的 save_path 原值元组(保持输入侧大小写/斜杠原样, 供文案展示)。
    """
    out = []
    eq = _norm(equal_root)
    for sp in save_paths or ():
        if not sp:
            continue
        if under_alias_root(sp, (root, )) is not None:
            out.append(sp)
            continue
        if eq and _norm(sp) == eq:
            # 判据来源收敛(计划 26-12-12-2211): 等值面是**候选**, 不再裸按 save_path 等值
            # 当组内结论 —— 传 job 时先问权威(清单可得则兄弟种子被滤掉, 清单不可得保守
            # 保留)。job=None(qbapi D16 单点/旧调用面)维持几何并列面, 零行为差。
            if job is None or alias_dependency_of(
                job, sp, "",
                list(files_of(sp) or ()) if files_of is not None else None
            )["depends"]:
                out.append(sp)
            continue
        # 0535 祖先方向候选格: save_path 为旧根严格祖先且内容根恰覆盖旧根
        if files_of is not None and eq:
            n_sp = _norm(sp)
            if eq.startswith(n_sp + "/"):
                cr = content_root_of(sp, list(files_of(sp) or ()))
                if cr and _norm(cr) == eq:
                    out.append(sp)
    return tuple(out)
