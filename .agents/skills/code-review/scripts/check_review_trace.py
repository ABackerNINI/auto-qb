"""提交闸门的评审留痕检查 —— 「这一批要不要评、评过没有、声明与实算是否一致」。

挂点: 提交闸门配置的 [[gates]] (路径在 lane.toml [review].gate_config, 无待评改动即静默)。
设计口径单点: code-review SKILL.md「何时评、评什么」/「收轮·留痕」。

## 为什么是"锚点法"而不是"自报 base"
批次范围 = **最近一条带 `Review:` / `Review-Skip:` 的提交 → 当前工作树**。锚点从 git 历史现算,
agent 不用填 hash(填错就是假账), 且天然"连坐": 谁漏评, 那笔提交就滚进下一批, 由下一批被迫覆盖
——「不留免评节点」是这条规则的全部意义。冷启动(历史里一条都没有)时起点退化为 HEAD, 只算工作树。
锚点与计数都**走主线(first-parent)**、批次行数**逐笔累计**(合并提交取对第一父母的差): 合并拓扑下
树差 ≠ 新增提交, 侧分支 trailer 也不遮蔽主线 —— 实现单点已收编进 review_content
(anchor_commit / numstat_batch 的 docstring 与 issue 26-11-08-0903)。

## 判据(顺序即优先级)
1. 批内改动 0 行且未触安全敏感面且消息无 `Review:` trailer(仅记账类/生成物, 及 0 行二进制改动
   —— numstat 对二进制计 0 行) → 通过(静默); 带 trailer 的 0 行批**不短路**, 照走判据 2 全链
   校验(含 `· 基` 比对 —— issue 26-11-08-1701: 二进制改动实算恒 0, 基比对是它唯一的机检面)
2. 提交信息有 `Review:` 行 → 校验(计划 26-11-07-0441): `<N> 行` 必须等于实算(±0); blocker/修/入池 数字齐;
   `检 P/T` 必填且 0 ≤ P ≤ T、P ≥ 修 + 入池 —— 修/入池/检 为**全轮累计**口径(修复循环首轮 + 各修复轮
   累加申报, 计划 26-11-08-1240 D7; T=送检发现数, P=引文逐字通过数; 修/入池 只数过检且未被 REFUTE 的
   发现, 判定式对累计数照旧成立); `· 基 <12hex>` 必填(D6): 值与闸门用 review_content.batch_base_hash
   重算的当前批(锚点→工作树)整批过滤 diff 哈希比对, 不一致 = 评审后有新改动 → 判红, 出路 = 重跑
   review.pack 取新基, 按去向行定去留; `· 轮 <R>` 可缺省(缺省 1 = 修复循环轮数, D7), 出现时必须整数 ≥ 1
   (值本身不设上限: 评审后又改了可评内容逼出的补轮不在本计划处理, 硬上限会造出新的死路);
   实算 > 400 行时必须带 `· 派发 <K>` 且 K ≥ 2(超限不拆批、多派评审者, 计划 26-12-13-1355 D3; `· 分面`
   不是超限通路; 派发 K = 各非 void 轮拓扑派遣数的最大值(void 轮不顶数; 26-12-25-0949 方案 D,
   supersede 1240-F4, 口径详见下方 DISPATCH_RE 注释)); 超限无派发/缺字段
   (含缺检缺基)/行数不符 三类失败行尾附可粘贴整行骨架(行数位填实算, `?` 直贴必再判红)
3. 提交信息有 `Review-Skip:` → 失败(计划 26-11-08-1240 D8: 豁免已退役, 理由长短不再重要) —— 历史
   trailer 在锚点 walk 与侧分支计数里照旧识别(不追溯重判), 新提交没有免评通道
4. 其余 → 失败(计划 26-11-08-1240 D9: 50 行下限退役, 可评行数 >0 即必须有 `Review:` trailer,
   实算恒 0 才静默): 触安全敏感面给敏感面原因(不论行数都要评), 否则给未留痕原因 + 下一步
5. 旁路(不判红): `· 齐平 <8hex>` 字段只查格式(计划 26-11-07-0201 落点 3) —— 缺失不问、真值不验;
   格式异常打一行 `[warn]` 但 rc=0 放行(R4: 弱字段, 与「行数 ±0」的强校验刻意区分); `· 分面` 同为
   信息字段(0441 D8) —— 任何档位都不判红, 也不再放行超限

> 下限(50 行)已随 26-11-08-1240 D9 退役: 「5 行小改正文写一句 Review: 见报告」不再是无 trailer 义务
> 的通路 —— 可评行数 >0 就得写全字段 trailer(小提交与修复增量两条政策缝一并闭合, 2026-11-08 拍板)。

## 自查判据(`· 自查 <N> 行`, 计划 26-11-29-0135 D2/D8; 有效范围按 26-12-13-1355 D6)

`Review:` 行出现 `· 自查 <N> 行` 时, 在判据 2 全链(行数 ±0 / 字段齐 / 检 P/T / 派发 / 轮 / 基)都
通过之后**追加**机检: N 是修复轮自查声称的增量, 必须与 `review.pack` 现算(本批首轮评审快照树 →
当前工作树, 单点 review_snapshot)一致 —— 声明不是判据, pack 记录才是。字段**缺省时完全不影响**
既有判定(老 trailer 向后兼容); 字段出现但形状不对(`· 自查 ?` / `· 自查 30` 缺「行」/ 漏 `·`
分隔符)直接判红, 不许按缺省静默通过。在场判定只认「自查」后紧跟数字 / `?` / 以「行」收尾的字段
尝试(范围描述里的 `自查判据` / `自查通道` 不算在场, 不误红)。`· 自查` 必须写在 `Review:` 同一行;
写到正文其它行不参与机检、也不判红(不是合法声明)。逐条(任一命中即红, 顺序即优先级):

1. `· 轮 R` 写了且 R ≥ 2 → 红: 有过复评轮, **复评后收批不带自查字段**(计划 26-12-13-1355 D6: 修复
   循环封顶两轮, 复评后的发现修完直接收批, `· 自查` 只在首轮后有效)。先于下一条判 —— 首轮修过
   blocker、复评后收批的批, trailer 的 `blocker N` 必然 ≥ 1: 按 blocker 报会把人引去再评一轮, 而
   正路是删掉该字段直接收批。只认 trailer 自己声明的轮数, 不读台账(与信任模型一致);
2. trailer 的 `blocker N` ≥ 1 → 红: 修了 blocker 必须再评一轮, 自查无效(D4);
3. 无缓存记录(缓存文件不存在 / 本批无 pack 记录) → 红(fail-closed, 不猜「疑似首轮」);
4. 缓存不可读/损坏(`corrupt`) / 本批基线失效(`baseline_invalid`) / 首轮(`first_round`) → 红;
5. 记录的 `base_hash` ≠ 闸门现算 `batch_hash` → 红: 该记录描述的不是当前树状态(评审后又有改动),
   pack 记录的增量对不上当前批, 重跑 pack 取新基;
6. 记录里批级红线非空 → 红(触红线的批自查无效); 批级敏感面**不再**否决自查(计划 26-12-13-1355 D6)
   —— 记录里的 `sensitive` 只作信息, 判据 1/4 的「触敏感面必须评」不变;
7. 记录 `increment` 不可判定: None(快照捕获失败 / 上轮快照缺失)或非整数(bool/float/字符串等
   缓存变体) → 红(不猜、不抛 TypeError);
8. `increment > review_snapshot.SELFCHECK_LINE_LIMIT`(100 行, 取单点常量不抄字面量) → 红;
9. 声明 N ≠ 记录 increment → 红(多报少报同罪: 声明必须等于实算)。

全过放行, 通过说明带「自查 N 行」。失败出路: 第 1 条删掉 `· 自查` 字段即可; 其余 = 重跑
`commands run review.pack` 取新基, 按去向行定去留 —— 去向行与这里的口径同引一处判定
(review_content.resolve_after_fix: 首轮后可自查闭合或复评一轮, 复评后直接收批, 又修 blocker 再核一轮;
批现算 >400 行且已有轮派发不足固定表需求时尺寸规则强制补派, 26-12-25-0949)。
另有一条采集面防护: `· 自查 <N> 行` 本身形如 `<N> 行`, 采批行数前先把自查字段从
trailer 剔除(剔除不依赖 `·`, 漏分隔符的 `自查 120 行` 同样剔除) —— 否则「没写批 `<N> 行`、只写了
`自查 120 行`」会被冒名顶替成本批行数声明。

## 信任模型(2026-11-29 评审裁决: 既定设计, 不修)

自查凭据(`increment` / `red` / `base_hash`)取自 clone 本地、gitignored 的
`.review-cache/snapshot.json`, 与 trailer 自报**同权**: 本闸门是**记账闸门**不是质量闸门 —— 验的是
「声明与 pack 现算记录一致」, 不是「记录本身可信」。有意伪造只需本地写盘, 等价于直接改 trailer /
改闸门脚本本身, 不在本闸门防御面内(code-review skill 留痕节)。评审 blocker「缓存可伪造」按此信任模型
关闭(refute); 本轮只补 `base_hash` 漂移比对与 `increment` 类型守卫, 闭合**非伪造态**下的漂移/坏
数据通路。缓存读取侧仅做健壮性守卫(resolve 后仍在仓库根内、≤8 MiB、坏结构判 corrupt), 不防伪。

## rc=3 待评审(2026-11-19, 预跑鸡生蛋收口)

评审批次时序 = gate 预跑 → pack → 评审 → 写 trailer → commit: 预跑时刻评审**必然尚未发生**, trailer
必然不存在 —— 「待评未留痕 / 敏感面未评」在这时是**流程位置**而不是缺陷。此前它以 rc=1 表达, 与真违规
(声明与实算不符 / Review-Skip)不可分, 同一棵树会因消息文件先写(when_message 放行路径失效)而预跑必红,
与消息文件不存在时的略过路径自相矛盾(26-11-18 另一 clone 实证: 预跑唯一红项就是评审留痕本身)。

现以 rc=3 表达「待评审」: **判红且消息里没有任何评审主张**(无 `Review:` 也无 `Review-Skip:`)。机器面
有两份, 同源同分支: 脚本退出码 rc=3(直调面 —— 测试/未来消费方), 与输出行首标记
`评审留痕[待评审]:`(经引擎的消费面 —— run.py 把任务失败统一归一成 rc=1, rc=3 到不了闸门)。
消费方: ship.gate 预跑按行首标记识别, 降级为待办行不拦(其余红项照拦); ship.commit 侧 rc!=0 照拦
(评审未做不许提交), 其余消费方按 rc!=0 处理即安全。判定实现单点在 main() 的 rc 映射(消费
message_text 的同一份文本做结构判定, 不做失败文案字符串匹配)。

## 计数面
- 计入: 代码 + 事实性文档(计划/报告/约定/坑档/README 等)
- 不计入: **记账类**(前缀清单单点在 lane.toml [review].bookkeeping_prefixes, 如 `tasks/` `active-context/` `testing/baselines/` `testing/real-baselines/`
  `testing/test-selection-map.json`(26-12-22-0138 full 轮自动采集生成物), 以及
  `reports/attachments/legacy-review4/` 整目录 —— R4 存量评审的 findings/manifest/路线小结是被评代码
  的产物, 0441 落点 3/D3) 与 **生成物**(`_index*.md` 兜底, 2b/2c 删除生成物清单死管线)
- 判定与实算实现单点在 review_content.py: 排除面(_counted)、锚点(anchor_commit)、
  逐笔行数实算(numstat_batch/untracked_batch)与基哈希(batch_base_hash)与 review.pack 共用同一份
  实现(计划 26-11-08-1240 §03 3.3; 2026-11-11 起 pack 评审规模也走同一实算, 与 trailer `<N> 行`
  恒同源) —— 本脚本只消费, 不复写判据

## 安全敏感面
`red_lines`(读 lane.toml [review].gate_config 指向的提交闸门配置, fnmatch glob) ∪ 安全敏感面扫描: 路径标记词 `credential` `auth`
`token` `secret` `password`(大小写不敏感) + 已跟踪新增行关键词 + 未跟踪代码/配置文件全文, 三路都只对代码
或配置路径生效(计划 26-12-13-1355 D11)。扫描与词表单点在 review_content(sensitive_batch /
SENSITIVE_PATH_MARKERS), 与 review.pack、review.dispatch 是同一个函数 —— 计行路径上 pack 报了敏感面,
这里必然同值。命中即"不论行数必须评"。

退出码: 0 通过(含无需评审) · 1 未过(消息带评审主张但与实算不符 / Review-Skip 等 —— 一行原因 + 下一步)
· 2 用法/环境错误 · 3 待评审(批内有待评内容而消息尚无任何评审主张, 见模块头「rc=3 待评审」节)
"""

from __future__ import annotations

import argparse
import fnmatch
import os
import re
import subprocess
import sys
from pathlib import Path

# F-13(计划 26-12-28-0236): 同目录共享模块只在导入期间临时进 sys.path, 导入完原地恢复,
# 不把脚本目录永久留在进程 sys.path 里。
_saved_sys_path = list(sys.path)
sys.path.insert(0, str(Path(__file__).resolve().parent))
try:
    # 同目录共享模块: 锚点/可评路径判定/逐笔行数实算/基哈希/敏感面扫描, 与 review_pack 单点同源。
    # SENSITIVE_PATH_MARKERS 是转出不是抄本: 本模块曾手抄一份同值词表(改一处要改两处, 2026-12-13 退役),
    # 扫描本身走 sensitive_batch、这里不再逐词匹配 —— test_review_pkg 钉两面是同一个对象。
    from review_content import (  # noqa: E402
        REVIEW_LINE_RE,
        SENSITIVE_PATH_MARKERS,
        SKIP_LINE_RE,
        TIER_LINE_LIMIT,
        anchor_commit,
        batch_base_hash,
        gate_rules,
        numstat_batch,
        sensitive_batch,
        untracked_batch,
    )
    # 自查通道单点: 阈值常量、缓存路径与末条筛选复用 review_snapshot(pack 的写入方), 闸门不抄口径
    from review_snapshot import (  # noqa: E402
        SELFCHECK_LINE_LIMIT,
        SNAPSHOT_REL,
        _read_entries,
        corrupt_record,
        last_entry,
    )
finally:
    sys.path[:] = _saved_sys_path

# 建议上限(行): 超限不拆批(计划 26-12-13-1355 D3), 须 `· 派发 <K>` 且 K ≥ 2(计划 26-11-07-0441 D1);
# 阈值单点在 review_content(pack 分档固定表同引), 本模块不抄字面量。
CEILING = TIER_LINE_LIMIT

LINES_RE = re.compile(r"(\d+)\s*行")
COUNT_FIELDS = (
    ("blocker", re.compile(r"blocker\s*(\d+)")), ("修", re.compile(r"修\s*(\d+)")), ("入池", re.compile(r"入池\s*(\d+)"))
)
# 修/入池为全轮累计口径(计划 26-11-08-1240 D7): 修复循环首轮 + 各修复轮的修复/入池数累加后申报,
# 判定式(P ≥ 修 + 入池)对累计数照旧成立 —— 本处正则只管取数, 不区分轮次。
# 检 P/T(0441 落点 2): T = 送检发现数, P = 引文逐字通过数(review.check 判过的条目), 同为全轮累计。
# 值正则取斜杠形式; `·` 锚定的在场正则只用来区分「缺字段」与「写了但形状不对」(直贴骨架的
# `检 ?/?` 不许静默通过)。
CHECK_RE = re.compile(r"检\s*(\d+)\s*/\s*(\d+)")
CHECK_PRESENT_RE = re.compile(r"·\s*检")
# 派发 K(0441 落点 1): 值正则锚定 `·` 前缀(D10: 防正文散文「派发 2 个子代理」过采), 缺省 1;
# 在场正则同锚 —— 直贴骨架的 `派发 ?` 落「形状不对」判红, 不会按缺省静默通过。
# 派发 K = 各非 void 轮拓扑派遣数的最大值(26-12-25-0949 方案 D, 取代 1240-F4 的「首轮不计修复轮」):
# 旧口径在「开轮时 ≤400 行合法派 1 面、之后批涨过 400」的批上无合法出口 —— 生成器冻结 r1 恒写 1,
# 闸门按提交时行数要 ≥2, 两次实证只能手改 trailer 绕过(issue 26-12-25-0949 证据四)。改取最大值后
# 口径是「对最终批派够」: 开轮固定表照旧机械定面, 首轮 override 留痕台账 r1, 涨过 400 的欠账由去向
# 判定的尺寸规则强制补派轮顶上(review_content.resolve_after_fix); 补派是真实成本, 防 Goodhart 不弱
# 反强。修复轮深度仍由 `· 轮 R` 与累计 检 P/T 反映。
DISPATCH_RE = re.compile(r"·\s*派发\s*(\d+)")
DISPATCH_PRESENT_RE = re.compile(r"·\s*派发")
# 轮 R(计划 26-11-08-1240 D7): 修复循环轮数, 缺省 1; 出现时必须整数 ≥ 1 —— 形状校验同 派发 风格,
# 直贴骨架的 `轮 ?` / 非数字不许静默通过。值本身不设上限(评审后又改了可评内容逼出的补轮不在本计划
# 处理范围, 硬上限会造出新的死路); ≥ 2 只用来否决 `· 自查`(计划 26-12-13-1355 D6, 见 _selfcheck_fail)。
ROUND_RE = re.compile(r"·\s*轮\s*(\d+)")
ROUND_PRESENT_RE = re.compile(r"·\s*轮")
# 基 hash(计划 26-11-08-1240 D6): 整批过滤 diff 哈希(review_content.batch_base_hash 输出的 12 位
# 小写 hex), 必填; 值与闸门重算的当前批哈希比对, 不一致判红(评审后有新改动 → 重跑 pack 取新基复评)。
BASE_RE = re.compile(r"·\s*基\s+([0-9a-f]{12})(?![0-9a-f])")
BASE_PRESENT_RE = re.compile(r"·\s*基")

# commit.py 在**合流复跑**那一次之前写下的标记(内容 = 当时的目标 sha, 只作凭据不作判据);
# 本脚本读到即跳过, 并顺手消费掉(一次性)。见 main() 里为什么不能用环境变量。
POST_MARKER = ".git/review_trace_post"

# 待评审行的机器标记(契约单点 = 本模块头「rc=3 待评审」节)。引擎 run.py 把任务失败统一归一成
# rc=1, rc=3 到不了闸门 —— 经引擎的消费方(ship.gate 预跑)按行首标记识别; 直调面按 rc=3 识别。
# gate.py 持同值字面量, 由 test_gate 的跨包钉面防漂移。
PENDING_TRACE_PREFIX = "评审留痕[待评审]:"

# 齐平字段(计划 26-11-07-0201 落点 3, D6): trailer 末尾可选的 `· 齐平 <8hex>`(评审时点的远端 tip
# 前 8 位, 与评审记录交叉可验)。弱校验(R4): 不强制存在、不验 hash 真值 —— 只查格式, 异常打一行
# [warn] 但 rc=0 放行, 绝不因它判红; 与「行数 ±0」的强校验刻意区分。
FLUSH_PRESENT_RE = re.compile(r"·\s*齐平")
FLUSH_RE = re.compile(r"·\s*齐平\s+([0-9a-f]{8})(?![0-9a-f])")

# 自查字段(计划 26-11-29-0135 D2/D8): `· 自查 <N> 行`, N = 修复轮声称的自查增量。值正则 + 在场正则
# 同 检/派发 风格 —— 出现但形状不对(骨架直贴 `自查 ?` / 漏「行」/ 漏 `·`)判红, 不按缺省静默通过。
SELFCHECK_RE = re.compile(r"·\s*自查\s*(\d+)\s*行")
# 在场判定收窄(2026-11-29 复评): 只认「自查」后紧跟数字 / `?` / 以「行」收尾的字段尝试。
# 只认 `· 自查` 会漏掉漏分隔符的形态(`自查 120 行` 还会被 LINES_RE 当成批行数); 无条件认
# 「自查」则会把范围描述(`Review: 自查通道修复 · …`)拉进机检误判形状红。`自查判据`/`自查通道`
# 不在场, `自查 12 行`(漏 `·`)与中文数字变体 `自查 三十 行` 仍在场, 由 _selfcheck_fail 首个分支判红。
SELFCHECK_PRESENT_RE = re.compile(r"自查\s*(?:\d|\?|行|[^\s·]+\s*行)")
# 采集面防护: 采批 `<N> 行` 之前把自查字段整段剔除 —— `· 自查 30 行` 自身也匹配 LINES_RE, 不剔除
# 则「没写批行数、只写了自查」会被冒名顶替成本批行数声明。剔除不依赖 `·`: 漏分隔符的
# `自查 120 行` 同样要被剔除, 否则会以批行数身份漏过形状校验。
SELFCHECK_FIELD_RE = re.compile(r"自查\s*\d+\s*行")

# 复评后修复行数(计划 26-12-13-1355 D14): trailer 的信息字段, 不判红。它的值形如 `<N> 行`,
# 采批 `<N> 行` 前必须与自查字段一并整段剔除, 否则「只写了复评后修 N 行」会被冒名顶替成批行数。
REREVIEW_FIX_RE = re.compile(r"·\s*复评后修\s*(\d+)\s*行")
REREVIEW_FIX_FIELD_RE = re.compile(r"复评后修\s*\d+\s*行")
# 落后笔数(计划 26-12-13-1355 D8): trailer 的信息字段, 由打印 trailer 的命令现算, 不判红;
# 本地态/离线时写「不可核实」。齐平字段(弱校验)已由 trailer 生成器停用, 本正则只识别不拦。
BEHIND_RE = re.compile(r"·\s*落后\s*(?:\d+|不可核实)")

# 自查失败的统一出路(计划 26-11-29-0135 D8; 去留口径按 26-12-13-1355 D6): 声明与 pack 现算对不上时重取
# 新基, 去留由 pack 去向行给(首轮后可自查闭合或复评一轮, 复评后直接收批) —— 不再写死「重派复评」。
# 与 pack 去向行(review_snapshot.selfcheck_line, 判定同引 review_content.resolve_after_fix)同口径:
# 改口径两处一起改。
SELFCHECK_NEXT_STEPS = "出路: 重跑 commands run review.pack 取新基, 按去向行定去留"

# 缓存读取上限(2026-11-29 评审): 闸门只读 clone 本地缓存, 但该目录可被 junction/符号链接指向
# 仓库外或塞入超大文件 —— 读前 resolve 并确认仍在仓库根内, 再按大小设上限; 越界/超限按 corrupt
# 走既有红行, 不把提交闸门卡在读入/解析上。只改闸门读侧, 不动 review_snapshot 的写入面。
SNAPSHOT_MAX_BYTES = 8 * 1024 * 1024


def _git(root: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["git", *args], cwd=str(root), capture_output=True, text=True, encoding="utf-8", errors="replace"
    )


def find_root(explicit: str | None) -> Path:
    if explicit:
        return Path(explicit).resolve()
    proc = subprocess.run(["git", "rev-parse", "--show-toplevel"], capture_output=True, text=True, encoding="utf-8")
    if proc.returncode != 0:
        raise SystemExit(2)  # 不在 git 仓库: 闸门不适用, 不冒充通过
    return Path(proc.stdout.strip()).resolve()


def red_lines(root: Path) -> list[str]:
    """红线清单与提交闸门同源; 路径读 lane.toml [review].gate_config, 读不到返回空(不猜)。"""
    return gate_rules(root, quiet=True)[0]


def sensitive_hit(root: Path,
                  base: str,
                  tracked: list[str],
                  untracked: list[str],
                  reds: list[str],
                  note=None) -> list[str]:
    """批的敏感面命中路径 = 红线命中 ∪ 安全敏感面命中(排序去重)。

    reds 条目是 fnmatch glob(2026-11-17 S4 起, 与提交闸门 _pipeline.hit 同口径: 大小写敏感, `*` 跨 `/`)。
    安全敏感面走 review_content.sensitive_batch 单点(路径词大小写不敏感 + 已跟踪只看新增行 + 未跟踪
    代码/配置看全文, 只对代码或配置路径生效) —— 计行路径上与 review.pack 报的是同一份结果。
    note: 敏感面扫描截断/不可读的提示行回调(None = 静默; 2026-12-13 评审交回 minor: 生产面由 main
    传 print, 让「扫不出」不静默等于不敏感, 单测直调不传即保持旧静默行为)。
    """
    hits = {f for f in tracked + untracked if any(fnmatch.fnmatchcase(f, r) for r in reds)}
    # F-16: reds 同步传给 sensitive_batch 做红线路径短路, 命中 red_lines 的路径直接判敏感不再逐行扫
    hits.update(rel for rel, _lineno in sensitive_batch(root, tracked, untracked, base, note=note, red_lines=reds))
    return sorted(hits)


def message_text(root: Path, explicit: str | None) -> tuple[str, str]:
    """提交信息: 显式参数 → 环境变量(commit.py 注入) → 约定文件 → HEAD 消息。

    返回 (文本, 来源), 来源取值 "file" / "default" / "HEAD" —— 来源为 HEAD 时 main() 会打一行
    「未给消息文件, 按 HEAD 判, 实算 N 行」(0441 落点 4): 手工预览没给文件不再静默假装, 上一笔是
    Skip 时按 HEAD 判会直接报 ok, 至少把实算行数亮出来; 判定语义不变, 仍按 HEAD 的 trailer 判。

    闸门在一次提交里会跑两次: 提交前读消息文件; 提交后(合流复跑)文件已消费, 那时 HEAD 就是本次提交
    —— 退到 HEAD 消息正好命中同一份文本。**复跑不靠这个函数区分**(显式 --message-file 的文件不会被
    消费, 按"文件在不在"判会误判), 改由 commit.py 写 POST_MARKER 文件标记且 main() 在调用本函数之前
    就消费它 —— 走到 HEAD 来源的只剩"手工预览没给文件"一种情形。
    """
    for cand in (explicit, os.environ.get("COMMIT_FLOW_MSG_FILE")):
        if cand and Path(cand).exists():
            return Path(cand).read_text(encoding="utf-8", errors="replace"), "file"
    default = root / ".git" / "COMMIT_MSG_AI.txt"
    if default.exists():
        return default.read_text(encoding="utf-8", errors="replace"), "default"
    proc = _git(root, "log", "-1", "--format=%B")
    return (proc.stdout if proc.returncode == 0 else ""), "HEAD"


def _skeleton(count: int) -> str:
    """失败行尾附的可粘贴整行骨架(计划 26-11-07-0441 落点 4/D4)。

    行数位直接填实算值, 其余位是 `?` —— `?` 不是数字/hash, 直接粘贴会被 decide() 的形状校验再判红
    (blocker/修/入池/检 走原正则, 检/派发/基 另有形状校验), 失败方向安全。
    """
    return (f"可粘贴整行(把 ? 逐一换成实数/hash): Review: <范围> · {count} 行 · blocker ? · 修 ? · "
            "入池 ? · 检 ?/? · 基 ? · 派发 ?")


def _snapshot_unsafe(root: Path) -> bool:
    """缓存读取守卫(2026-11-29 评审): resolve 后须仍在仓库根内, 且大小 ≤ SNAPSHOT_MAX_BYTES。

    命中返回 True(调用方按 corrupt 走既有红行); 文件不存在返回 False —— 那是「本批无 pack 记录」,
    交给 _read_entries/last_entry 的缺省语义, 不冒充损坏。不做内容解析, 不动 review_snapshot 的
    写入面。OSError 一律按不安全(fail-closed), 不把提交闸门卡在读入/解析上。
    """
    path = root / SNAPSHOT_REL
    try:
        if not path.exists():
            return False
        resolved = path.resolve()
        root_resolved = root.resolve()
        if resolved != root_resolved and root_resolved not in resolved.parents:
            return True
        return resolved.stat().st_size > SNAPSHOT_MAX_BYTES
    except OSError:
        return True


def _selfcheck_fail(
    line: str, blocker: int, record: dict | None, base_hash: str | None = None, rounds: int = 1
) -> str | None:
    """`· 自查 <N> 行` 的机检(计划 26-11-29-0135 D2/D8; 有效范围 26-12-13-1355 D6) —— 返回失败原因或 None(通过)。

    只在原有判据全过之后调用。record 来自 review_snapshot 的本批末条快照(pack 现算事实), None =
    无缓存记录; 缓存文件层面损坏时 main 传一个带 corrupt 标志的包装。base_hash = 闸门重算的当前批
    哈希(与 trailer `· 基` 比对用的是同一个值), 记录里的 `base_hash` 必须与它一致, 否则该记录描述的
    不是当前树状态(评审后又有改动) —— fail-closed 判红。rounds = trailer 的 `· 轮 R`(缺省 1, 形状已由
    decide 校验过)。顺序即优先级(模块头「自查判据」节): 形状 → 复评后 → blocker → 无记录 → 损坏/失效/
    首轮 → 记录基哈希 → 红线 → 增量不可判定(含类型守卫) → 超阈值 → 声明≠实算。任何一条都不存在
    「猜一个放行」的分支: 判不了就红。
    """
    field = SELFCHECK_RE.search(line)
    if field is None:
        return ("`· 自查` 字段形状不对(应为 `· 自查 <N> 行`, N 为数字) —— " + SELFCHECK_NEXT_STEPS)
    declared = int(field.group(1))
    if rounds >= 2:
        # 有过复评轮: 复评后的发现修完直接收批, trailer 不带自查字段(D6)。先于 blocker 判 —— 首轮修过
        # blocker 的批到这里 blocker N 必然 ≥ 1, 按 blocker 报会把人引去再评一轮, 而正路是删掉该字段。
        return (
            f"已有复评轮(`· 轮 {rounds}` ≥ 2): 复评后收批不带自查字段, `· 自查 {declared} 行` 无效 —— "
            "删掉 `· 自查` 字段再提交(复评后的去向只看有没有再修 blocker, 不看修复行数)"
        )
    if blocker >= 1:
        return (f"本批有 blocker 修复({blocker} 条), `· 自查` 无效 —— 修了 blocker 必须再评一轮, 不能自查; " + SELFCHECK_NEXT_STEPS)
    if record is None:
        return ("`· 自查` 无 pack 快照记录(缓存不存在/不可读, 或本批没有 pack 记录) —— "
                "fail-closed 判红, 不猜增量; " + SELFCHECK_NEXT_STEPS)
    if record.get("corrupt"):
        return ("快照缓存损坏, `· 自查` 无法机检 —— fail-closed 判红; " + SELFCHECK_NEXT_STEPS)
    if record.get("baseline_invalid"):
        return ("本批增量基线已失效(缓存曾损坏, 换锚点前不重建), `· 自查` 无效 —— " + SELFCHECK_NEXT_STEPS)
    if record.get("first_round"):
        return ("本批只有首轮快照(修复后无增量可核对), 自查通道不适用 —— " + SELFCHECK_NEXT_STEPS)
    if base_hash is not None and record.get("base_hash") != base_hash:
        # 记录里的基哈希 ≠ 闸门现算的当前批哈希 = 该记录描述的不是当前树(评审后又有改动) ——
        # 它的 increment 不可用于核对当前 trailer; fail-closed, 出路是重跑 pack。
        return ("记录对应的树不是当前批(评审后有新改动), `· 自查` 无效 —— " + SELFCHECK_NEXT_STEPS)
    red = record.get("red") or []
    # 批级敏感面不再否决自查(计划 26-12-13-1355 D6): 记录里的 sensitive 只作信息, 与 pack 去向行同口径。
    if red:
        return (f"触红线: {'、'.join(red[:3])} —— 该批 `· 自查` 无效, 须复评一轮; " + SELFCHECK_NEXT_STEPS)
    increment = record.get("increment")
    if increment is None:
        return ("增量不可判定(pack 快照捕获失败或上轮快照缺失), `· 自查` 无法核对 —— " + SELFCHECK_NEXT_STEPS)
    # 类型守卫(2026-11-29 评审): bool 是 int 子类(True > 阈值 为 False 且 1 != True 为 False), 字符串
    # 比较会抛 TypeError 直穿顶层 —— 非「整数且非 bool」一律按增量不可判定走既有红行, 不崩栈。
    if not isinstance(increment, int) or isinstance(increment, bool):
        return (f"增量不可判定(pack 记录增量类型非法: {type(increment).__name__}), `· 自查` 无法核对 —— " + SELFCHECK_NEXT_STEPS)
    if increment > SELFCHECK_LINE_LIMIT:
        return (f"pack 现算增量 {increment} 行 > 自查阈值 {SELFCHECK_LINE_LIMIT} 行 —— "
                "超线不得自查; " + SELFCHECK_NEXT_STEPS)
    if declared != increment:
        return (f"`· 自查 {declared} 行` ≠ pack 现算增量 {increment} 行 —— 声明必须等于实算"
                "(多报少报同罪); " + SELFCHECK_NEXT_STEPS)
    return None


def decide(count: int,
           sensitive: list[str],
           message: str,
           base_hash: str | None = None,
           selfcheck: dict | None = None) -> tuple[bool, str]:
    """纯判定: (是否通过, 失败原因/通过说明)。顺序即优先级, 见模块头「判据」。

    全轮累计口径(计划 26-11-08-1240 D7): trailer 里的 修/入池/检 P/T 申报的是**本批修复循环所有
    轮次的累计数**(首轮 + 各修复轮), 判定式不变 —— 下界 P ≥ 修 + 入池 与 0 ≤ P ≤ T 对累计数照旧
    成立; `· 派发 K` 是各非 void 轮拓扑派遣数的最大值(26-12-25-0949 方案 D, supersede 1240-F4,
    详见下方 DISPATCH_RE 口径注释); `· 轮 R`
    = 修复循环轮数, 缺省 1, 值不设上限(R ≥ 2 只用来否决 `· 自查`: 复评后收批不带自查字段, D6)。
    base_hash: 闸门按同一套过滤实现(review_content.batch_base_hash)重算的当前批(锚点→工作树)基
    哈希; 消息带 `Review:` trailer 时 main 恒传入, trailer 的 `· 基` 与它比对, 不一致判红(D6: 评审
    后有新改动)。None = 不比对(消息无 trailer 的调用面; 单测直调 decide 时不传即跳过比对, 生产
    面不存在 —— batch_base_hash 算不了会直接 SystemExit(2), 不会静默变 None)。
    selfcheck: `· 自查 <N> 行` 的机检输入(review_snapshot 本批末条记录; None = 无缓存记录)。仅在
    消息里真的写了自查字段时才被使用(未写 = 老 trailer, 判定完全不变); 生产面由 main 在消息含
    「自查」时读缓存传入, 单测直调可注入任意记录。记录里的 `base_hash` 与传入的 base_hash 比对
    (不一致 = 记录不是当前树的, 判红; base_hash=None 时跳过, 单测面兼顾旧调用习惯)。
    50 行下限已退役(D9): 可评行数 >0 即须 trailer, 实算恒 0(纯记账类/生成物, 及 0 行二进制改动
    —— numstat 对二进制计 0)且消息无 `Review:` trailer 才静默; 带 trailer 的 0 行批不短路, 照走
    全链校验, `· 基` 比对可达(issue 26-11-08-1701: 二进制改动的实算恒 0, 基比对是它唯一的机检面)。
    """
    # 0 行静默短路仅对无 trailer 的批生效(issue 26-11-08-1701, 方案 A): 二进制改动经 numstat 实算
    # 恒 0, 带 `Review:` trailer 的批若在此短路, D6 基比对对它们不可达 —— 评审后替换/新增二进制
    # 可评文件会静默放行。带 trailer 的 0 行批照走下方全链校验(含 `· 基` 与闸门重算哈希比对)。
    if count == 0 and not sensitive and not REVIEW_LINE_RE.search(message):
        return True, "可评 0 行(记账类/生成物或纯二进制)改动"

    review = REVIEW_LINE_RE.search(message)
    if review:
        line = review.group(1)
        # 采批行数用剔除自查字段后的副本(模块头「自查判据」末段): `· 自查 30 行` 也匹配 LINES_RE,
        # 不剔除的话「没写批 `<N> 行`、只写了自查」会被当成批声明放行(采集污染), 其余字段仍读原行。
        batch_line = REREVIEW_FIX_FIELD_RE.sub("", SELFCHECK_FIELD_RE.sub("", line))
        if count > CEILING:
            # 超限判据只认派发(0441 D1): `· 分面` 降级为信息字段(D8), 不再是合法通路 —— 原「分面」条件已删。
            dispatch = DISPATCH_RE.search(line)
            if not dispatch or int(dispatch.group(1)) < 2:
                return False, (
                    f"本批实算 {count} 行 > 建议上限 {CEILING} —— 超限不拆批, 多派评审者: trailer 记 "
                    "`· 派发 <K>`(要求 派发 ≥ 2; `· 分面` 只是信息字段) —— " + _skeleton(count)
                )
        declared = LINES_RE.search(batch_line)
        if not declared:
            return False, (
                f"`Review:` 行缺 `<N> 行` 声明(实算 {count} 行) —— 按 code-review skill 留痕节的 trailer 格式补齐"
                " —— " + _skeleton(count)
            )
        if int(declared.group(1)) != count:
            return False, (
                f"`Review:` 声明 {declared.group(1)} 行 ≠ 实算 {count} 行 —— "
                "数字必须是提交那一刻实测的, 改对再提交 —— " + _skeleton(count)
            )
        fixed: dict[str, int] = {}
        missing = []
        for name, rx in COUNT_FIELDS:
            m = rx.search(line)
            if m:
                fixed[name] = int(m.group(1))
            else:
                missing.append(name)
        check = CHECK_RE.search(line)
        if check is None:
            # 检是必填(0441 落点 2): 缺了判红; 写了但不是合法斜杠数字形状(直贴骨架的 `检 ?/?`)同样判红,
            # 在场正则只用来把措辞说准 —— 两个方向都是红, 不存在静默通过。
            missing.append("检(形状不对, 应为 `检 P/T`)" if CHECK_PRESENT_RE.search(line) else "检")
        declared_base = BASE_RE.search(line)
        if declared_base is None:
            # 基是必填(26-11-08-1240 D6): 缺了判红; 写了但不是 12 位小写 hex(直贴骨架的 `基 ?`)同样判红。
            missing.append("基(形状不对, 应为 `· 基 <12位hash>`)" if BASE_PRESENT_RE.search(line) else "基")
        if missing:
            return False, (
                f"`Review:` 行缺字段: {'/'.join(missing)} —— 按 skill 留痕节的 trailer 格式补齐; "
                "检 P/T: T=送检发现数, P=引文逐字通过数(全轮累计); `· 基 <hash>` = review.pack 输出的"
                "基哈希 —— " + _skeleton(count)
            )
        passed, total = int(check.group(1)), int(check.group(2))
        if passed > total:
            return False, (f"`检 {passed}/{total}`: P(过检数) > T(送检数) —— 通过的条目不可能多于送检的, "
                           "数字写反了 —— " + _skeleton(count))
        lower = fixed["修"] + fixed["入池"]
        if passed < lower:
            return False, (
                f"`检 {passed}/{total}`: P(过检数) {passed} < 修 {fixed['修']} + 入池 {fixed['入池']}"
                f" = {lower} —— 修/入池 只数过检且未被 REFUTE 的发现(自发顺手修、被 REFUTE 弃掉的"
                "条目不进这两个数), 口径对不上就改数 —— " + _skeleton(count)
            )
        if DISPATCH_PRESENT_RE.search(line) and not DISPATCH_RE.search(line):
            # ≤ CEILING 不校验派发数值, 但写了 `派发` 字样就必须是数字形状 —— 否则直贴骨架的 `派发 ?`
            # 会按缺省静默通过(0441 落点 4)。> CEILING 时上面已保证派发合法且 ≥ 2, 走不到这里。
            return False, ("`派发` 字段形状不对(应为 `· 派发 <K>`, K 为数字) —— 骨架里的 `?` 要换成实数 —— " + _skeleton(count))
        round_field = ROUND_RE.search(line)
        if ROUND_PRESENT_RE.search(line) and (round_field is None or int(round_field.group(1)) < 1):
            # 轮 R(26-11-08-1240 D7): 缺省 1, 写了就必须是整数 ≥ 1 —— 直贴骨架的 `轮 ?` 不许静默通过。
            return False, ("`轮` 字段形状不对(应为 `· 轮 <R>`, R 为整数 ≥ 1, 缺省 1) —— " + _skeleton(count))
        rounds = int(round_field.group(1)) if round_field else 1  # 缺省 1; 值本身不设上限
        if base_hash is not None and declared_base.group(1) != base_hash:
            # 基哈希比对(26-11-08-1240 D6): 闸门重算的当前批哈希与申报不一致 = 评审后工作树又有新改动
            # —— 去留按 pack 去向行定(26-12-13-1355 D6), 不许拿旧基蒙混过关。
            return False, (
                f"`· 基 {declared_base.group(1)}` ≠ 闸门重算的整批过滤 diff 哈希 {base_hash} —— "
                "评审后有新改动 —— 重跑 commands run review.pack 取新基, 按去向行定去留"
            )
        if SELFCHECK_PRESENT_RE.search(line):
            # 自查机检(计划 26-11-29-0135 D2/D8; 有效范围 26-12-13-1355 D6): 原有判据全过之后才判 —— 声明
            # 与 pack 现算的修复增量必须一致, 且失败行一律给出路。字段缺省不进这里(老 trailer 判定不变)。
            # 在场判定已收窄(见常量注释): 有字段尝试但非合法字段 → _selfcheck_fail 首分支给形状红。
            verdict = _selfcheck_fail(line, fixed["blocker"], selfcheck, base_hash, rounds)
            if verdict is not None:
                return False, verdict
            return True, f"已评审 {count} 行(自查 {int(SELFCHECK_RE.search(line).group(1))} 行)"
        return True, f"已评审 {count} 行"

    skip = SKIP_LINE_RE.search(message)
    if skip:
        # Review-Skip 已退役(26-11-08-1240 D8): 理由长短不再看, 一律判红 —— 历史 trailer 只在锚点
        # walk / 侧分支计数里照旧识别(anchor_commit / numstat_batch), 不追溯重判。
        return False, "Review-Skip: 豁免已退役 —— 没有免评通道, 写 `Review:` 走正常评审(code-review skill)"

    if sensitive:
        return False, (f"触碰安全敏感面: {'、'.join(sensitive[:3])} —— 不论行数都要评"
                       "(code-review skill 何时评节)")

    return False, (
        f"本批累计 {count} 行待评未留痕 —— 先跑 code-review skill(批次 base = 最近一条 `Review:` 提交), "
        "再在提交信息里写 `Review: <范围> · <N> 行 · blocker N · 修 N · 入池 N · 检 P/T · 基 <hash>`"
        "(检 P/T 全轮累计: T=送检发现数, P=引文逐字通过数; 基 = review.pack 输出的基哈希; "
        "超 400 行须 `· 派发 2` 起; 50 行下限已退役, 可评行数 >0 一律要评)"
    )


def flush_field_warn(message: str) -> str | None:
    """齐平字段的弱校验(计划 26-11-07-0201 落点 3) —— 返回 warn 文案或 None(静默)。

    与 decide() 分开成纯函数: 齐平不参与判红(R4), warn 是 v3「全过即静默」的唯一让步, 只在字段被
    写坏时出现。判定面: `Review:` 行里出现 `· 齐平` 才查; 带合法 8 位小写 hex → None; 出现了但格式
    不符(缺 hash / 非 8 位 / 大写 / 缺空格)→ 一行 warn。范围文本里撞到「齐平」二字但前面不是 · 的
    不算字段, 不误报。
    """
    for body in REVIEW_LINE_RE.findall(message):
        if not FLUSH_PRESENT_RE.search(body):
            continue
        if FLUSH_RE.search(body):
            continue
        return ("[warn] `Review:` 行齐平字段格式异常 —— 应为 `· 齐平 <8位hex>`"
                "(远端 tip 前 8 位; 弱校验仅提示不拦提交)")
    return None


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--root", default=None, help="仓库根(缺省由 git 探测)")
    parser.add_argument("--message-file", default=None, help="提交信息文件(缺省: env → .git/COMMIT_MSG_AI.txt → HEAD)")
    args = parser.parse_args(argv)

    root = find_root(args.root)
    # 合流复跑(commit.py 步骤 6b)跳过: 那次验的是"合并后的树", 消息已落库、行数已对过, 再算一遍
    # 只会把 rebase 进来的远端提交算成本批 → 假红。
    # ! **用文件标记, 不用环境变量**: 闸门里会跑 pytest, 子进程继承 env —— 实测 `COMMIT_FLOW_GATE_PHASE`
    #   传下去后, 包测试里"跑闸门脚本并断言它判红"的用例全部拿到 0, 3 条自测在复跑轮齐红(2026-11-06)。
    #   标记由 commit.py 在复跑前写下、跑完 finally 删; 这里读到即消费(一次性), 残留最多漏检一次。
    marker = root / POST_MARKER
    if marker.exists():
        marker.unlink(missing_ok=True)
        return 0

    msg, msg_source = message_text(root, args.message_file)

    base = anchor_commit(root)
    if not base:
        print("评审留痕检查: 仓库还没有任何提交 —— 无批可言, 跳过")
        return 0

    tracked_lines, tracked_files = numstat_batch(root, base)
    untracked_lines, untracked_files, _ = untracked_batch(root)
    count = tracked_lines + untracked_lines
    # 敏感面 = 红线 ∪ 安全敏感面扫描(与 review.pack 同一个函数, D11): 0 行批触敏感面不静默, 失败行点名路径
    # 扫描截断/不可读的提示行透到输出(2026-12-13 评审交回 minor): 扫不出时不静默等于不敏感。
    sensitive = sensitive_hit(root, base, tracked_files, untracked_files, red_lines(root), note=print)

    if msg_source == "HEAD":
        # 无消息文件可读、退到 HEAD 消息(0441 落点 4): 手工预览不再静默假装 —— 上一笔是 Skip 时按 HEAD
        # 判会直接报 ok, 至少把实算行数亮出来; 判定不变(仍按 HEAD 的 trailer 判), 复跑轮在更早处已被拦。
        print(f"未给消息文件, 按 HEAD 判, 实算 {count} 行")
        if count == 0 and not sensitive:
            # HEAD 消息的 0 行批保持静默(issue 26-11-08-1701 复评轮补): HEAD 上的 trailer 描述的是
            # **已入库的上一批**, 锚点已推进到它、本批实算恒 0 —— 拿「声明行数/基 ≠ 实算 0」去校验
            # 历史 trailer 是假红。真正的提交面消息恒来自 file/default(commit.py 经 env 递入),
            # 带 trailer 的 0 行批在提交面照走全链校验, 本让步不开旁路。
            return 0
    # 基哈希机检(计划 26-11-08-1240 D6): 消息带 `Review:` trailer 时, 用与 review.pack 同源的过滤实现
    # 重算当前批(锚点→工作树)哈希, 供 decide 与 trailer 的 `· 基` 比对; 无 trailer 的调用面不算(省一次
    # git diff) —— 无 trailer 的 0 行静默短路与 Skip/未留痕分支用不到它; 0 行带 trailer 的批仍要
    # 算(issue 26-11-08-1701: 此类批不走短路, 基比对必须可达)。
    batch_hash = batch_base_hash(root, base) if REVIEW_LINE_RE.search(msg) else None
    # 自查机检(计划 26-11-29-0135 D8): 只在消息真写了「自查」时才读缓存(老 trailer 零成本、零行为变化)。
    # 读取先过健壮性守卫(resolve 在仓库根内 + 8 MiB 上限, 2026-11-29 评审), 越界/超限按 corrupt 判红;
    # 非损坏分支直接调 review_snapshot.last_entry(本批末条口径单点, 不自行复写筛选)。
    selfcheck = None
    if "自查" in msg:
        if _snapshot_unsafe(root):
            selfcheck = corrupt_record()
        else:
            _, corrupt = _read_entries(root)
            selfcheck = corrupt_record() if corrupt else last_entry(root, base)
    ok, why = decide(count, sensitive, msg, base_hash=batch_hash, selfcheck=selfcheck)
    warn = flush_field_warn(msg)
    if warn:
        # 弱校验的让步输出(计划 26-11-07-0201 落点 3): 不改判定, 只提醒字段写坏了 —— 判定仍由 decide 独立给
        print(warn)
    if ok:
        # v3 契约: 全过即静默(仅记账/生成物这类"本来就没批"的情形也静默; warn 与「未给消息文件」提示是仅有的两处让步)
        return 0
    # rc=3 + 行首标记(模块头「rc=3 待评审」节): 判红且消息里没有任何评审主张(无 `Review:` 也无
    # `Review-Skip:`)= 评审尚未发生的流程位置, 与真违规(写了主张但与实算不符 / Skip)分开表达。
    # 结构判定用与 decide 同一份 message 文本, 不做失败文案字符串匹配(文案改动不会破坏分类)。
    claimed = bool(REVIEW_LINE_RE.search(msg) or SKIP_LINE_RE.search(msg))
    if claimed:
        print(f"评审留痕: {why}")
        return 1
    print(f"{PENDING_TRACE_PREFIX} {why}")
    return 3


if __name__ == "__main__":
    raise SystemExit(main())
