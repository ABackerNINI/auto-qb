"""review 包配置守阵与脚本行为测试 —— 闸门 test.pkg.scoped 要求改包必带自测(fail-closed)。

包内没有任何 test_*.py 时 pytest 收集为空 -> 退出码 5 -> 闸门 FAIL(同 dev/doc/env/kb/real 先例)。
本文件不碰真实仓库工作区: pack/check 全部跑在 pytest tmp_path 的临时 git 仓库里。

!运行边界: 本包测试会起真子进程(跑 review_pack.py + 临时仓库里的 git), 属测试期必需品。
  它只归 test.pkg / test.pkg.scoped 收(`pytest .commands/review`, 不加载 tests/conftest.py)。
  **不要**把它与 `tests/` 塞进同一条 pytest 命令 —— tests/conftest.py 的会话级 sidefx_recorder
  一旦加载, 会把这里的 git 子进程记成越界 POPEN, 整卷红(那是执行方式错, 不是代码缺陷)。

## 测试计划
- ConfigTomlTest      config.toml 可解析 + [pack].name == "review" + 十一 task(review.pack/check/trace + review.lane 单族 + review.findings 四子命令 + review.dispatch 两子命令 + review.finalize 一子命令)必备键 + 非族 run 指向对应包内脚本(trace/verify 系裸 python, findings 系 review_handoff.py 含子命令 token, dispatch 系 review_dispatch.py 含子命令 token) + 带 <args>; review.lane 单族 family=true/tier=2/script=review_lane.py/timeout=300 + doc 指针 lane.md 七节 when/note 与七步钉子逐字同源
- LaneManifestTest    提交在库的 manifest.json 结构守阵: coverage.ok=true + 批次 id 唯一且前缀==route + routes 映射一致 + 文件跨批不重 + 批内不重 + 全部路径在分层范围内(src 代码文件/scripts py, 无 vendor/test_*) + registry 键齐
- LaneScriptTest      review_lane.py 无参 rc=2(无参无动作) + --help rc=0
- LaneConfigTest      lane.toml 数据外置守阵(S7): 本仓真实配置可加载(路线/批次数钉值+depth 词表+批次前缀+路径形态仓库相对) + 指纹与在库 manifest 同源(矩阵搬家零漂移钉, 改矩阵须显式重生成 manifest) + 分层范围行为(伪树上 src/scripts 收、vendor/tests/根散件排除) + 引导性报错守阵表(rc=2 含指路文案): 缺文件/缺矩阵/TODO 占位/坏 depth + 坏 TOML/缺节/缺必填字段/scope 形态/矩阵形态(路线缺 id、id 重复、路线无批、批次前缀、批次 id 重复、exact/globs 全空或类型错) + 路径形态(lane_dir 绝对或含 ../././/尾斜杠等非常规段原串逐段拒/snapshot_root 含 / 或绝对)
- LaneTipTest         _require_tip 三分支直驱(临时真仓, 本地 bare 仓当远端, 零网络): 无远端 note+本地 HEAD(D18) / remote 可解析但 ls-remote 失败 rc=1 / 远端无该分支 ref rc=1 / HEAD!=远端 tip rc=1 / 同步态放行且无 note
- LaneManifestGuardTest cmd_manifest 守卫直驱(临时真仓, 无远端 D18): 有路线认领状态即拒重生成(rc=1, 不写 manifest) / 分层范围内漏配文件即拒并列清单(rc=1, 列出漏配文件, 不写 manifest)
- LaneStateTest       状态机直驱单测(签名带 cfg): batch 转换与原子写(无 .tmp 残留)/坏批次 id 拒/重复勾选拒/done 批次未齐拒/产出缺失拒/合法终态/done 需进行中态/schema 校验(status 枚举/批次条目/缺文件)/require_clean lane 边界(lane 内未跟踪与修改放行/lane 外拒/lane 内改名到 lane 外拒)
- LaneSmokeRouteGuardTest route 白名单格式校验(issue 26-11-17-2339; 2026-11-18 追加修复扩到全部
  route 子命令): 合法 id(字母/数字开头结尾, 中间字母/数字/-/_)放行/穿越段·路径分隔符·非法字符·
  空串拒 rc=2/校验先于一切 IO(坏 root 上也报 route 非法; claim/start/verify/batch/done/smoke 全覆盖)/
  合法 id 过守卫后流程继续(走到仓库体检才停)
- PackTest            敏感 fixture: 基线/HEAD 后缀; 敏感面 -> 分面档; 文件清单精确行(rename 拆删增两行与实算同口径: 旧路径带 [已删除]、新路径单独一行; 改名对提示行含两侧路径与相似度码, 不动实算行数); 红线命中行含"出现即停"; 警告清单; 敏感面按元素归因(新增行/已跟踪路径标记/未跟踪内容/未跟踪路径/+++ 头归因, 且无幻影键); 评审规模=闸门逐笔实算口径(15 行金值 + 多笔提交逐笔和≠树差 7/6 + 记账类/生成物排除面不计行不入清单 + 二进制 0 行 + --base≠锚点可见警告 + repo excludesFile 不改写未跟踪集合, 2026-11-11 统计口径对齐闸门); 尾斜杠目录规则; +++ 头不算内容; 空文件 0 行; 默认 root; 大 diff 用独立无敏感仓库证明分面来自行数
- BenignPackTest      无敏感内容的小 diff -> 全能档(纯行数路径); 红线/警告清单仍命中
- CleanPackTest      干净树 -> 评审规模 0 行(闸门实算口径)且全能; 缺/坏闸门配置 -> 可见降级 + 红线预警"无"; 坏 --base / 非 git --root / 非仓库 cwd -> rc=2; 提交后 HEAD!=base 无后缀且已提交改动仍在范围内; 裸跑(缺省)自动现算锚点并回显(2026-11-19)+ 零提交仓库裸跑 rc=2
- SnapshotTest        修复循环增量快照(review_snapshot, 计划 26-11-29-0135): 首轮无上轮快照 -> 自查通道不适用 + 缓存记录结构(anchor/tree 40hex/increment None/first_round) + 快照树不含 .review-cache/(ls-tree 负例); 第二轮现算修复增量 1 行 -> 允许自查; 缓存自身不计入评审规模(.review-cache/ 排除面) + .gitignore 排除层(缓存不进规模/未跟踪面, git status 无缓存条目; 中性被忽略路径 ignored-dir/x.py 不计行不入清单, 钉 git --exclude-standard); 增量 40 行 -> 关闭(超 30 行) + 阈值边界(30 行允许/31 行关闭); 批级敏感面(password 行)-> 关闭并点名文件; 批级红线(config.yml)-> 关闭; 累计口径防洗(blocker 钉面: 40 行判关闭后重跑仍 40、补 1 行 -> 41 仍关闭); 无改动重跑 -> 增量 0 允许; 缓存损坏 -> fail-closed 且本批基线永久失效到换锚点(连续重跑仍关闭, 换锚点回首轮: 首轮/不适用 + first_round=True/baseline_invalid=False); 捕获失败条目不毒化链(基线取首条有效树) + 基线树对象失效 -> 增量真实不可判定(不可用/关闭); 换锚点 -> 首轮; 记账类/生成物(gen_all --list 清单面)补写不产生增量
- CheckTest           PASS(rc=0); 幻觉引文/超窗/缺字段/坏枚举/过短引文/非字符串字段/缺文件 REFUTE(rc=1); 窗口边界与 --window; stdin; 根外与穿越 REFUTE; 快照 root(无 .git)放行; 非 UTF-8 兜底; 行注入单行化; 非 JSON/非数组/非 UTF-8 输入 rc=2; 空数组 rc=0; 元素非对象 rc=1
- BatchBaseHashTest   基哈希(batch_base_hash, 共享模块 review_content): 同树确定且 12hex; 金值锁规范化格式(固定 fixture 硬编码 12hex, 改钉子必红须显式换金值); 记账类/生成物变更(含未跟踪)不动哈希; 可评已跟踪/未跟踪变更动哈希; 工作树 CRLF 行尾噪音不动哈希(--ignore-cr-at-eol 两侧压掉); 未跟踪文件序无关(按 path 排序); repo 配置逐颗覆写(diff.context/前缀/颜色/算法/orderFile/excludesFile/quotepath/diff.external...)哈希不漂(env 掐 system+global + -c 逐键压 repo 的回归); 工作树改名按删+增展开(name-only 两条路径/无 rename 段); pathspec 逐字精确(f[1].txt 不 glob 误匹配、分块不重复); pack 输出「基哈希:」行与共享实现同值; generated_paths 优先 gen_all --list 清单(反斜杠归一)
- TraceDecideTest     评审留痕纯判定: 实算恒 0 静默; 可评 >0 无 trailer 拦(50 行下限退役 D9, 各量级一律); Review-Skip 恒红(豁免退役 D8, 理由长短不再重要); trailer 行数不符/缺字段(含缺检缺基)/缺行数拦; >400 行只认 派发 ≥ 2(分面降级信息字段); `· 基` 必填+12hex 形状+与重算基哈希比对(不一致红含「重跑 pack 取新基复评」出路, D6); `· 轮` 缺省 1、出现须整数 ≥1(D7), 与 `· 派发` 同现且值合法放行(形状组合); 判定矩阵 11 例(计划 26-11-07-0441 §04: 分面无派发红/派发 2 过/派发 1 红含骨架/缺检红/P>T 红/P<修+入池 红含口径/弃条目不计下界红/自洽数过/全干净 0-0 过/骨架直贴红/无分面超限过); 触安全敏感面无 trailer 拦(含 0 行)/有有效 trailer 放行; Review 优先于 Skip; 正文畸形 Review 段小批也拦(下限豁免已退役); 记账类(含 legacy-review4/、real-baselines/)/生成物不计入; 0 行批 x trailer(26-11-08-1701 方案 A: 无 trailer 静默保留/带 trailer 走全链 —— 缺字段红/基不一致红含出路/基一致过); `· 自查 <N> 行` 机检(计划 26-11-29-0135 D2/D8): 声明==pack 现算放行/阈值边界 30 过 31 红/触安全敏感面红/触红线红/blocker 修复红/无缓存 fail-closed 红/形状不对红/声明≠实算(多报少报)红/首轮红/缓存损坏红/基线失效红/增量 None 红/字段缺省不影响旧判定/自查字段不污染批行数采集(只写自查 120 不得顶替 `<N> 行`, 有真行数时按真行数判); 2026-11-29 评审补: 记录 base_hash≠闸门现算红/增量 bool·float·字符串等非整数类型红且不抛 TypeError/漏 `·` 形状红(含采集面剔除)/范围描述含「自查」不误红/离行自查不参与机检也不判红/blocker 优先于无记录与损坏/0-0 边界放行/与 `· 轮`·`· 齐平` 共存放行且无 [warn]/缓存读取守卫(小缓存放行、超 8 MiB 拦截)
- TraceGateTest       端到端(临时仓库真跑脚本): 复跑标记短路先于消息/基比对(带 trailer 错基也 rc=0)且用后即删; 无 trailer 待评审 rc=3(10 行小批/60 行/连坐侧支批, >0 即评, D9; 2026-11-19 鸡生蛋收口: 行首标记同分支输出, 预跑降级 commit 照拦); 敏感面无评审主张 rc=3 待评审; 仅记账类恒 0 静默; trailer 行数相符+基一致 rc=0 / 行数不符 rc=1; 敏感面批(路径标记词)带 trailer 且基一致放行(端到端); 缺基红 / 基不一致(评审后又改一行)红含重跑出路(D6); Review-Skip 新提交红(D8); 历史 Skip 锚点识别回归(Skip 提交照旧推进锚点, 其后无 trailer 提交连坐滚进, 不追溯); 锚点推进(漏评提交被下一批连坐); 评过的提交推进锚点; 冷启动只算工作树; unborn HEAD(零提交仓库)容忍 rev-parse 失败跳过 rc=0(评审一轮 major 回归); 合并拓扑两例(0903: 侧支带 trailer 不污染/无 trailer 连坐); 提交后复跑不重对行数且 HEAD 回退打「未给消息文件, 实算 N 行」提示(0441 落点 4); 齐平字段弱校验(计划 26-11-07-0201 落点 3): 缺字段/合法 8hex 静默 rc0, 格式异常打 [warn] 一行但 rc0; 0 行二进制批 x 基比对(26-11-08-1701 方案 A: tracked 替换带 trailer 旧基红/新基过, untracked 新增带 trailer 同, 纯记账带 trailer 合法过); `· 自查 <N> 行` 端到端(计划 26-11-29-0135 D2/D8: 两轮 pack 取「允许」增量 → trailer 声明实算 rc=0 且静默; 删 .review-cache → 无缓存 fail-closed rc=1; 锚点过滤负例: A 落 pack 记录 → 带 Review: 的提交把锚点推进到 B → 新批 `· 自查` 报「无 pack 快照记录」且不复用 A 的记录; pack 批级敏感面(password 行)落入缓存 → 闸门真读 → trailer 带 `· 自查` 判红落在敏感面; 损坏缓存 → 闸门经 corrupt_record() 判「损坏」)
- HandoffFindingsTest findings 台账内核(review_handoff, 计划 26-11-29-0639 B1): 首次建账(anchor/base_hash 取自 snapshot 末条 + runs r1 + F1..Fn + verdict 带 at + 不伪造 verify) / dispatch 空壳台账初始化(0 字节 / {} / 只有 findings=[] 均补缺省键后照常收件) / 同轮 (run, file, quote) 键命中合并(取高 severity、claims 并列、line 取较小者，含同引文异 line +-3 漂移) / 跨轮同 (file, quote) 各成一条(新条目入当前 run, dup_of 旧 id, 两条都进 counts, 不复用旧行号) / 活轮重报不并入已 void 旧轮(void 条目排除, 活轮条目计入) / 异引文各自保留 / REFUTE 默认 rc=0 且 stdout 有 REFUTE、--strict rc=1 / 无 post 时 counts 拒出 rc=1 / 任一非 void 轮缺 post 也拒出 / verify.post 为 unverified 放行、anomaly 拒出 / 唯一 run 被 void 时 counts rc=1 且 stderr 含「没有有效的 review/rereview run」不出全 0 / void 轮 ingest 与 brief 均 rc=2(不得收件/不得写入) / 锚点歧义 rc=2(snapshot 缺失/空记录/不可解析/末条 anchor 非法/--batch 前缀多匹配) / --batch 12 位 hex 拼错 rc=2「批键不存在」且不新建目录、批目录已存在时放行 / --batch 前缀零匹配 rc=2「未匹配任何批目录」 / 空数组收件合法 / void 轮不进计数 / 检P 与 检T 可不等且 修+入池 <= P / 轮 只数非 void 的 review+rereview(verify 与作废重派不计) / 分面两连 ingest 落同一轮(runs 只有 r1 / 轮=1 / 合计条数正确) / 默认收件落 runs 编号最大的当前轮且不新建、不覆盖既有 run 字段 / --file 指向 r2 时落 r2 且 brief 落当前轮 / 台账损坏三例(非 JSON / findings 非列表 / runs 项非对象)rc=2 且台账字节不被改写 / disp 正常回写与未知 id rc=2 与非法枚举 rc=2 与 --note 落盘 / brief 三形态各生成一次并断言含台账清单路径、派遣单路径(control/dispatch.md)、增量 diff 取法、回报格式(落当前轮; verify/rereview 带 pre 首行纪律且离线 unverified 放行, fix 带复评另开新 run 纪律) / brief 三形态按 disposition 分化(fix 只含 fix / verify 含 fix+未裁决不含 drop / rereview 含全部)且带「修法:」 / 收件字段枚举校验 rc=2 / --file 显式收件 + 同件重放不重复计数; counts 缺台账 rc=2 / 用法错误(无参/缺 --set/坏 --for/--window 越界)rc=2 且给下一步 / 新批裁剪(21 个批目录按 mtime 裁到 20, 最旧被删, 本批恒保留; rc=2 路径不裁剪)
- ReviewDispatchTest 派遣单生成(review_dispatch, 计划 26-11-29-0639 B2): 两面目录建好(control/ + r<N>/inbox/) / 三份基线落盘(manifest 存在性集合+逐文件 sha256、status 路径+逐脏文件 blob 指纹 R/B 标记、cache 全树快照且排除本批 control/·本 run inbox/·本 run brief-*.md) / `CONTROL-MANIFEST <a12>/r<N> <64hex>` 行格式且哈希==manifest 全表内容 / 单内三钉 BASE/TIP/CONTROL 与 base_hash/head 逐行、分支态三态(含 origin 不可达时 PROBE offline + TIP -)、零发现必须交 []、inbox 绝对路径、裸 python 自检行(整条命令行含脚本绝对路径且无 uv run) / 新开 run 不复用旧轮(闭合上一轮后第二次 dispatch 建 r2, r1 inbox 原样) / 开新轮前置校验(issue 26-12-05-0528): 最新轮「非 void 且无 post」拒开 rc=2 且失败行点名轮次·post 态并给两条出路(等交件走 post→ingest / 先 verify post 闭合它)、零副作用(台账字节与 runs 不变、不建 r2) / post=pass、post=unverified、已 void 三种闭合态放行开新轮 / post=anomaly 拒开(与 counts 闸同口径) / anomaly 且 void 未落时 verify post 补落 void(rc=1, 文案「已作废该轮」)后 dispatch 可开 r2 / kind 写入(review/rereview) / 预置 20 个旧批目录后裁剪到 20(最旧删、本批恒保留、被裁目录的 ledger 不再被任何命令解析) / 用法与契约错误 rc=2 且零副作用(不留批目录、不改台账) / verify 的用法与环境错误 rc=2 四例(未 dispatch 跑 pre/post、缺 --phase、非法 --control-manifest)均带下一步
- ReviewDispatchPreTest verify pre(临时真仓 + 本地 bare 当远端, 零网络): 远端未推进 PASS 且 verify.pre=pass / 落后远端 STOP / offline「无法核实」rc=0 且文案为「离线不算态翻转」不见「分支态翻转」并记 unverified / 派遣 offline -> 现在 remote 只打 note 不判翻转 / 本地态 ref 不存在 PASS / 态翻转(派遣 local -> 现在 remote) STOP / HEAD≠单上 head STOP / base_hash≠单上值 STOP; HEAD 与 base_hash 两个 STOP 用例断言 verify 仍为空、void 为 false; 需重派的三例(派遣 offline 后转 remote / 本地态 / 态翻转)先 void 上一轮再开新轮(开新轮前置)
- ReviewDispatchPostTest verify post: 未传 --control-manifest STOP 且不写 void / 首轮新台账 post PASS(幂等不自红) / inbox 预置 findings-*.json 与 pre-*.txt 不影响 PASS / 真实时序先 pre 再 post: rc=0、verify.pre 保留、verify.post 写入, 再跑第二次仍 PASS(归一剥 verify.* 的逻辑回归) / 同时改 dispatch.md 与 manifest.txt 必红 / 条件2 三例(外部锚与 manifest 不动: control 塞 extra.txt / 删 status.txt / 手改 ledger.runs.r1.faces)均判红并写 void / 可评面新路径判红并列路径 / 既有可评脏文件指纹变判红 / 既有可评脏文件被还原或删除(条件3 反向)判红并列路径 / 预置 21 个有内容旧批后 dispatch(裁剪先于 cache 基线)再 post 仍 PASS(blocker 回归) / 改 snapshot.json 与往旧批目录写文件必红 / 仅记账面变化放行但打印 / HEAD 变判红 / base_hash 变判红(条件1) / 复评轮(r1 PASS 后 kind=rereview 开 r2 且 r1 inbox 不复用、brief-rereview 在 post 前落 run 根仍 PASS) / 态翻转 anomaly 落 verify.post 且同时写 void(rc=1) / 判红原子写 void(无 .tmp 残留) / 开工自检证据只认首行 PASS(pre-<face>.txt 首行 STOP / 空 / 读不出 按无效作废; 首行 无法核实 = 按 unverified 放行且 counts 能出数) / 缺 pre-<face>.txt = 该轮作废(void) 后 STOP 且文案含「作废」/ 判红优先于缺 pre 证据闸(越界+缺 pre 同时出现仍打印越界路径) / 作废后 dispatch 开新轮, 新轮 post PASS 且 counts 排除 void 老轮能出五值 / 本 run 根下 brief-*.md 在 post 前存在仍 PASS / 远端正常推进只打印不判红
- CrossBatchIntegrationTest B1×B2 端到端接缝(不手捏 runs/verify): 真 dispatch --faces 正确性 -> pre 首行 PASS -> verify post(外部锚) -> inbox 写两条引用真实源码行的 findings -> review_handoff ingest -> 断言 runs.r1 的 kind/faces/verify.post 原样保留、findings 带 verdict -> counts 输出真实条数(检 2/2 / 轮 1); 负向: ingest 后手改 verify.post=anomaly -> counts rc=1(证明 counts 真读 B2 写的状态)
"""

from __future__ import annotations

import argparse
import contextlib
import fnmatch
import io
import hashlib
import json
import re
import os
import shutil
import subprocess
import sys
import tempfile
import tomllib
import unittest
import importlib.util
from pathlib import Path

PKG = Path(__file__).resolve().parents[1]  # .commands/review/scripts/ -> .commands/review/
ROOT = PKG.parents[1]  # -> 仓库根
SCRIPT = Path(__file__).with_name("review_pack.py")
LANE_SCRIPT = Path(__file__).with_name("review_lane.py")
HANDOFF_SCRIPT = Path(__file__).with_name("review_handoff.py")
DISPATCH_SCRIPT = Path(__file__).with_name("review_dispatch.py")

APP_V1 = "line one\nline two\nline three\n"
# 基哈希测试 fixture: 14 行含一个空行(第 3 行), 供 config 漂移测试构造对 context / interHunkContext /
# suppressBlankEmpty 敏感的两处分离改动(第 1 与第 11 行: U3 下两块 hunk, interHunk=3 合一)。
HASH_APP_V1 = "l1\nl2\n\nl4\nl5\nl6\nl7\nl8\nl9\nl10\nl11\nl12\nl13\nl14\n"

#: 七步说明钉子: 合并前七条 review.lane.<子命令> 的 when/note 逐字迁入 lane.md。
LANE_STEPS = ("manifest", "claim", "start", "verify", "batch", "done", "smoke")
LANE_WHEN = {
    "manifest": "存量评审 R4（计划 26-11-05-2335）：S0 生成/重生成 manifest（批次矩阵+底册切片+覆盖守卫）",
    "claim": "存量评审 R4：路线会话认领路线（claim -> ship.commit -> start）",
    "start": "存量评审 R4：认领入库后导出冻结快照（repo 外，不切分支不动 HEAD）并打印三件套",
    "verify": "存量评审 R4：每批 reviewer 派遣前与交回后的开工自检/收尾复核（三件套第 3 条）",
    "batch": "存量评审 R4：单批评审完成（引文校验过后）勾选进度",
    "done": "存量评审 R4：路线全部批次完成后翻终态",
    "smoke": "存量评审 R4：S0 验收/环境变更后重验 —— 全环真冒烟（含重复认领与批次未齐两个负例断言）",
}
LANE_NOTE = {
    "manifest":
        "机器事实源生成器（D14/D17）：freeze 钉定=生成时点基线分支 tip（有远端 ls-remote 现查核验，未 sync 即拒；无远端稳态取本地 HEAD 免核验 D18；任何路线认领后拒绝重生成——冻结基线一经引用不可移动）+ 批次矩阵数据单点在包根 lane.toml（S7 外置：矩阵缺失/TODO 占位=引导性报错 D13），在冻结树临时解包上盘点（互斥+全覆盖守卫，重叠/漏配 rc=1 列清单）。产出 memory-bank/reports/attachments/legacy-review4/manifest.json。--dry-run 只演算",
    "claim":
        "--route R1..R5 --owner <标识> 必填。freeze 取 manifest 钉值（生成时点核验的基线分支 tip，D17），校验为其 HEAD 祖先 + 本地 HEAD==远端 tip（ls-remote 现查，未 sync 即拒；无远端稳态免核验 D18）+ 树净 + 基线分支。写 route-<R>.json（认领单点，重复认领拒）。认领后尽快 ship.commit 入库(防跨 clone 重复认领), 再 start",
    "start":
        "--route 必填；--fresh 重建快照；--snapshot 覆盖默认 <repo>/../auto-qb-review4-snap/<repo名>。git archive <freeze> 导出 + .snapshot-hash 标记；快照存在且标记吻合则复用（幂等）。打印存量适配三件套与首批文件。--dry-run 在临时目录真实解包后删除（验证 archive 链路不落盘）",
    "verify":
        "--route 必填。复核：快照在盘且标记==钉值 / 基线分支 / freeze 仍为祖先 / 树净（仅 lane 目录内允许落盘）。通过即打印下一批的文件清单+底册切片+三件套（可直接粘贴进派遣提示）",
    "batch":
        "--route --id <批次> 必填，--findings N 记该批通过 review.check 的发现数。进度单点在 route JSON（D10/D14）。批次未过 review.check 不得勾选",
    "done":
        "--route 必填。校验：无 pending 批次（完成判据=批次全覆盖无断号）+ route-<R>-findings.json 与 route-<R>-notes.md 在盘且 findings 是合法 JSON。翻 done 后 ship.commit 入库，S6 聚合会话接手",
    "smoke":
        "真实跑 claim/负例/start/verify/done 负例/逐批勾选/done 全环，结束删除 route JSON、findings、小结、快照目录（树恢复干净）。需树净；有远端时需网络（ls-remote），无远端稳态免网络（D18）",
}


def _load_cfg() -> dict:
    return tomllib.loads((PKG / "config.toml").read_text(encoding="utf-8"))


def _lane_doc_sections() -> dict[str, dict[str, str]]:
    """解析 lane.md 的七个 `## <子命令>` 小节, 取「何时用 / 注意」原文。"""
    text = (PKG / "references/lane.md").read_text(encoding="utf-8")
    sections: dict[str, dict[str, str]] = {}
    current: str | None = None
    for line in text.splitlines():
        heading = re.match(r"^##\s+(\S+)\s*$", line)
        if heading:
            current = heading.group(1)
            sections[current] = {}
            continue
        if current is None:
            continue
        field = re.match(r"^-\s*(何时用|注意)：(.*)$", line)
        if field:
            sections[current][field.group(1)] = field.group(2)
    return sections


def _run_script(*args: str, cwd: Path | None = None, input: str | None = None) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(SCRIPT), *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        cwd=cwd,
        input=input,
    )


def _run_handoff(*args: str, cwd: Path | None = None) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(HANDOFF_SCRIPT), *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        cwd=cwd,
    )


def _make_repo(tmp: Path, *, with_gate: bool = True, dirty: bool = True, sensitive: bool = True) -> str:
    """临时 git 仓库, 返回基线 commit hash。

    with_gate=False 不拷闸门配置(测读不到时的降级); dirty=False 不产生改动(测干净树);
    sensitive=False 不放凭据类内容(测「仅行数」的全能档)。
    敏感模式: app.py 新增 password 行; 重命名 a b/old name.py -> new name.py 且新增 TOKEN_R 行
    (旧路径在目录 a b/ 下、新路径含空格, 测 +++ 头归因不被 " b/" 截断也不带尾随 TAB); extra.py 删除; 未跟踪 new_mod.py / state.json /
    config.yml(红线) / 想法.md(警告清单)。
    """
    def git(*args: str) -> str:
        proc = subprocess.run(
            ["git", *args], cwd=tmp, capture_output=True, text=True, encoding="utf-8", errors="replace"
        )
        assert proc.returncode == 0, f"git {args}: {proc.stderr}"
        return proc.stdout.strip()

    git("init")
    git("config", "user.email", "t@example.test")
    git("config", "user.name", "t")
    (tmp / "app.py").write_text(APP_V1, encoding="utf-8")
    if sensitive:
        (tmp / "auth_store.py").write_text("AUTH_MODE = 'off'\n", encoding="utf-8")
    sub = tmp / "a b"
    sub.mkdir()
    # 两行共有内容保证 git 把改动识别为 rename(相似度 > 50%)
    (sub / "old name.py").write_text("old content\nshared\n", encoding="utf-8")
    (tmp / "extra.py").write_text("extra one\nextra two\n", encoding="utf-8")
    if with_gate:
        gate_dir = tmp / ".commands" / "my-commit-flow"
        gate_dir.mkdir(parents=True)
        shutil.copy(ROOT / ".commands" / "my-commit-flow" / ".my-commit-flow.toml", gate_dir / ".my-commit-flow.toml")
    git("add", "-A")
    git("commit", "-m", "base")
    base = git("rev-parse", "HEAD")
    if not dirty:
        return base
    rename_added = "TOKEN_R = 'y'\n" if sensitive else "EXTRA_R = 'y'\n"
    (sub / "old name.py").write_text("old content\nshared\n" + rename_added, encoding="utf-8")
    git("mv", "a b/old name.py", "new name.py")
    git("rm", "extra.py")
    if sensitive:
        (tmp / "app.py").write_text(APP_V1 + "password = 'hunter2'\nline five\n", encoding="utf-8")
        (tmp / "auth_store.py").write_text("AUTH_MODE = 'on'\n", encoding="utf-8")
        (tmp / "new_mod.py").write_text("TOKEN = 'x'\n", encoding="utf-8")
        (tmp / "state.json").write_text("{}", encoding="utf-8")
    else:
        (tmp / "app.py").write_text(APP_V1 + "line four\nline five\n", encoding="utf-8")
        (tmp / "new_mod.py").write_text("X = 1\n", encoding="utf-8")
    (tmp / "config.yml").write_text("qb: {}\n", encoding="utf-8")
    (tmp / "想法.md").write_text("note\n", encoding="utf-8")
    return base


def _line_of(stdout: str, prefix: str) -> str:
    return next(l for l in stdout.splitlines() if l.startswith(prefix))


class ConfigTomlTest(unittest.TestCase):
    def setUp(self):
        self.cfg = _load_cfg()

    def test_pack_meta(self):
        self.assertEqual(self.cfg["pack"]["name"], "review")
        self.assertTrue(self.cfg["pack"]["confirmed"])

    def test_tasks_have_required_keys(self):
        self.assertEqual(
            set(self.cfg["tasks"]), {
                "review.pack",
                "review.check",
                "review.trace",
                "review.lane",
                "review.findings.ingest",
                "review.findings.disp",
                "review.findings.brief",
                "review.findings.counts",
                "review.dispatch",
                "review.dispatch.verify",
                "review.finalize",
            }
        )
        for tid, task in self.cfg["tasks"].items():
            if tid == "review.lane":
                for key in ("family", "tier", "script", "timeout", "when", "doc"):
                    self.assertIn(key, task, f"{tid} 缺 {key}")
                continue
            for key in ("run", "timeout", "when", "note"):
                self.assertIn(key, task, f"{tid} 缺 {key}")
            run_cmd = task["run"][0]
            if tid == "review.trace":
                # 提交闸门上的命令: 纯 stdlib, 必须用裸 python(uv/console-script 有 trampoline 坏掉的先例)
                self.assertIn("check_review_trace.py", run_cmd, f"{tid} 应指向 check_review_trace.py: {run_cmd}")
                self.assertTrue(run_cmd.startswith("python "), f"{tid} 应用裸 python: {run_cmd}")
            elif tid.startswith("review.dispatch") or tid == "review.finalize":
                self.assertIn("review_dispatch.py", run_cmd, f"{tid} 应指向 review_dispatch.py: {run_cmd}")
                seg = "verify" if tid.endswith(".verify") else ("finalize" if tid == "review.finalize" else "dispatch")
                self.assertIn(seg, run_cmd.split(), f"{tid} 的 run 应含子命令 {seg}: {run_cmd}")
                if seg in ("verify", "finalize"):
                    # 与 review.trace 同例: 派遣单上写着禁 uv, verify 必须裸 python 直调
                    self.assertTrue(run_cmd.startswith("python "), f"{tid} 应用裸 python: {run_cmd}")
                else:
                    self.assertTrue(run_cmd.startswith("uv run python "), f"{tid} 可走 uv: {run_cmd}")
            elif tid.startswith("review.findings."):
                self.assertIn("review_handoff.py", run_cmd, f"{tid} 应指向 review_handoff.py: {run_cmd}")
                seg = tid.rsplit(".", 1)[-1]
                self.assertIn(seg, run_cmd.split(), f"{tid} 的 run 应含子命令 {seg}: {run_cmd}")
            else:
                self.assertIn("review_pack.py", run_cmd, f"{tid} 应指向 review_pack.py: {run_cmd}")
            self.assertIn("<args>", run_cmd)  # 引擎要求占位符才接参

    def test_lane_family_shape(self):
        # 七条并列任务收成一条族命令: 删/改名/退族/错超时都要红。
        spec = self.cfg["tasks"]["review.lane"]
        self.assertIs(spec.get("family"), True, "review.lane 必须 family=true(子命令写在 -- 之后第一位)")
        self.assertEqual(spec.get("tier"), 2, "review.lane 保持二级")
        self.assertEqual(spec.get("script"), "review_lane.py", "族命令脚本必须指向 review_lane.py")
        self.assertEqual(spec.get("timeout"), 300, "族 timeout 必须钉七步最坏值 300")
        self.assertIn("子命令写在 -- 之后第一位", spec["when"], "when 必须点明子命令写法")

    def test_lane_doc_pointer_and_sections_verbatim(self):
        # 深读指针不只是"文件在": lane.md 七节的「何时用/注意」必须与迁移前的七步说明逐字同源。
        spec = self.cfg["tasks"]["review.lane"]
        self.assertEqual(spec.get("doc"), "references/lane.md")
        self.assertTrue((PKG / spec["doc"]).is_file(), "doc 指针指向的 lane.md 不存在")
        doc = _lane_doc_sections()
        self.assertEqual(set(doc), set(LANE_STEPS), "lane.md 的 ## 小节必须与七步一一对应")
        for name in LANE_STEPS:
            self.assertEqual(set(doc[name]), {"何时用", "注意"}, f"{name} 小节缺「何时用/注意」")
            self.assertEqual(doc[name]["何时用"], LANE_WHEN[name], f"{name} 的「何时用」与迁移前原文不同源")
            self.assertEqual(doc[name]["注意"], LANE_NOTE[name], f"{name} 的「注意」与迁移前原文不同源")


class LaneManifestTest(unittest.TestCase):
    """提交在库的 manifest.json 结构守阵(数据不变式, 不碰工作树/不依赖树漂移)。"""
    @classmethod
    def setUpClass(cls):
        cls.manifest = json.loads(
            (ROOT / "memory-bank" / "reports" / "attachments" / "legacy-review4" /
             "manifest.json").read_text(encoding="utf-8")
        )

    def test_coverage_ok(self):
        self.assertTrue(self.manifest["coverage"]["ok"], "manifest 覆盖守卫未通过, claim 会被拒")

    def test_batches_shape(self):
        batches = self.manifest["batches"]
        self.assertEqual(len(batches), 34)
        ids = [b["id"] for b in batches]
        self.assertEqual(len(ids), len(set(ids)), "批次 id 重复")
        for b in batches:
            self.assertEqual(b["id"].split("-")[0], b["route"], f"{b['id']} 前缀与 route 不一致")
            self.assertGreater(len(b["files"]), 0, f"{b['id']} 无文件")
            self.assertIn(b["depth"], ("full", "contract", "mechanism", "scan"))
            for key in ("r2_ids", "r2_index", "issues"):
                self.assertIn(key, b["registry"], f"{b['id']} registry 缺 {key}")

    def test_routes_mapping(self):
        for route, ids in self.manifest["routes"].items():
            self.assertEqual(route, ids[0].split("-")[0], f"{route} 映射里混入别的路线批次")
        mapped = [i for ids in self.manifest["routes"].values() for i in ids]
        self.assertEqual(sorted(mapped), sorted(b["id"] for b in self.manifest["batches"]))

    def test_files_disjoint_and_in_scope(self):
        seen: set[str] = set()
        for b in self.manifest["batches"]:
            for f in b["files"]:
                p = f["path"]
                self.assertNotIn(p, seen, f"{p} 同时出现在多个批次(重叠守卫失效)")
                seen.add(p)
                self.assertTrue(p.startswith("src/") or p.startswith("scripts/"), f"{p} 越出分层范围")
                self.assertNotIn("vendor/", p, f"{p} vendor 第三方库不应进范围")
                self.assertFalse(fnmatch.fnmatchcase(p.rsplit("/", 1)[-1], "test_*.py"), p)


class LaneScriptTest(unittest.TestCase):
    """review_lane.py 的无参安全面: 无参必须 rc=2 纯用法错误(无参无动作)。"""
    def test_no_args_is_usage_error(self):
        proc = subprocess.run(
            [sys.executable, str(Path(__file__).with_name("review_lane.py"))],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        self.assertEqual(proc.returncode, 2, "无参应退出 2(argparse 用法错误), 不得执行任何真动作")
        self.assertEqual(proc.stdout, "", "无参不得有 stdout 输出")

    def test_help_ok(self):
        proc = subprocess.run(
            [sys.executable, str(Path(__file__).with_name("review_lane.py")), "--help"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        self.assertEqual(proc.returncode, 0)
        self.assertIn("smoke", proc.stdout + proc.stderr)


class LaneConfigTest(unittest.TestCase):
    """lane.toml 数据外置守阵(S7, 计划 26-11-17-0010): 真实配置可加载 + 与在库 manifest 同源 + 引导性报错。

    R-3 对账锚: 指纹/批次数钉值 == 在库 manifest.json(旧硬编码 BATCH_DEFS 生成的在库事实),
    矩阵搬家零漂移; 谁改矩阵导致钉值红, 谁显式重生成 manifest 并同步本钉。
    """
    @classmethod
    def setUpClass(cls):
        spec = importlib.util.spec_from_file_location("review_lane_cfg_test", LANE_SCRIPT)
        cls.lane = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cls.lane)
        cls.cfg = cls.lane._load_lane_config(need_matrix=True)

    # 引导报错守阵用的最小合法矩阵模板(改字段构造各失败形态)
    MATRIX_TOML = (
        '[lane]\ncampaign = "t"\nfreeze_branch = "main"\nsnapshot_root = "snap"\n'
        'lane_dir = "mb/lane"\nplan_file = "p.html"\nr2_report = "r.html"\nissues_dir = "i"\n'
        '[lane.scope]\ninclude = ["src/*.py"]\nexclude = []\n'
        '[[route]]\nid = "R1"\n  [[route.batch]]\n  id = "R1-1"\n  desc = "d"\n'
        '  depth = "full"\n  globs = ["src/*.py"]\n'
    )

    def _expect_guided(self, content, *fragments):
        """引导性报错断言: rc=2(_die 用法/环境错误档)且 stderr 文案含指路片段, 不是裸栈。

        content = lane.toml 全文(str) 或写入回调(callable(path))。
        """
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        path = Path(tmp.name) / "lane.toml"
        if callable(content):
            content(path)
        else:
            path.write_text(content, encoding="utf-8")
        err = io.StringIO()
        with self.assertRaises(SystemExit) as cm, contextlib.redirect_stderr(err):
            self.lane._load_lane_config(path=path, need_matrix=True)
        self.assertEqual(cm.exception.code, 2)
        for frag in fragments:
            self.assertIn(frag, err.getvalue(), f"引导文案缺指路片段: {frag!r}")

    def test_real_config_matrix_shape(self):
        routes = [r["id"] for r in self.cfg["routes"]]
        self.assertEqual(routes, ["R1", "R2", "R3", "R4", "R5"])
        counts = {r["id"]: len(r["batches"]) for r in self.cfg["routes"]}
        self.assertEqual(counts, {"R1": 7, "R2": 6, "R3": 6, "R4": 4, "R5": 11})
        self.assertEqual(len(self.cfg["batch_defs"]), 34)
        for b in self.cfg["batch_defs"]:
            self.assertIn(b["depth"], self.lane.DEPTH_ENUM, b["id"])
            self.assertTrue(b["id"].startswith(b["route"] + "-"), b["id"])
            self.assertTrue(b["exact"] or b["globs"], f"{b['id']} exact/globs 全空")
            self.assertTrue(b["title"] and "TODO" not in b["title"], b["id"])
        self.assertEqual(self.cfg["freeze_branch"], "develop")
        self.assertTrue(self.cfg["scope_include"])
        self.assertTrue(self.cfg["scope_exclude"])

    def test_fingerprint_matches_committed_manifest(self):
        manifest = json.loads(
            (ROOT / "memory-bank" / "reports" / "attachments" / "legacy-review4" /
             "manifest.json").read_text(encoding="utf-8")
        )
        fp = self.lane._defs_fingerprint(self.cfg["batch_defs"])
        self.assertEqual(
            fp, manifest["fingerprint"]["defs"], "lane.toml 矩阵与在库 manifest 漂移(R-3 锚) —— 改矩阵须显式重生成 manifest 并同步本钉"
        )
        self.assertEqual(len(self.cfg["batch_defs"]), manifest["fingerprint"]["batches"])

    def test_scope_excludes_vendor_and_outside(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        tree = Path(tmp.name)
        for rel in (
            "src/a.py", "src/deep/x.js", "scripts/sim_x.py", "src/auto_qb/webui/static/shared/vendor/vue.min.js",
            "tests/test_x.py", "README.md"
        ):
            p = tree / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text("x\n", encoding="utf-8")
        scoped = self.lane._scoped_files(tree, self.cfg)
        self.assertEqual(scoped, ["scripts/sim_x.py", "src/a.py", "src/deep/x.js"], "vendor/tests/根散件必须被分层范围排除")

    def test_missing_config_file_guided(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self._expect_guided(lambda p: None, "lane 配置缺失", "lane.toml", "头注")

    def test_missing_matrix_guided(self):
        self._expect_guided(self.MATRIX_TOML.split("[[route]]")[0], "批次矩阵缺失", "[[route]]", "头注")

    def test_todo_placeholder_and_bad_depth_guided(self):
        self._expect_guided(
            lambda p: p.write_text(self.MATRIX_TOML.replace('desc = "d"', 'desc = "TODO: 填我"'), encoding="utf-8"),
            "TODO 占位",
            "R1-1",
            "desc",
        )
        self._expect_guided(
            lambda p: p.write_text(self.MATRIX_TOML.replace('depth = "full"', 'depth = "deep"'), encoding="utf-8"),
            "depth 非法",
            "deep",
            "R1-1",
        )

    def test_guided_loader_branches(self):
        """_load_lane_config 各 _die 分支代表性钉样(D13): rc=2 + 指路片段, 不裸栈。"""
        second_route = (
            '[[route]]\nid = "R2"\n  [[route.batch]]\n  id = "R2-1"\n  desc = "d2"\n'
            '  depth = "full"\n  globs = ["scripts/*.py"]\n'
        )
        cases = [
            ("坏 TOML", "[lane\n", ("解析失败", "TOML 语法自检")),
            ("缺 [lane] 节", "[settings]\nx = 1\n", ("缺 [lane] 节", )),
            ("缺必填字段", self.MATRIX_TOML.replace('issues_dir = "i"\n', ""), ("[lane].issues_dir", )),
            ("缺 [lane.scope] 节", self.MATRIX_TOML.split("[lane.scope]")[0], ("缺 [lane.scope]", )),
            (
                "include 类型错",
                self.MATRIX_TOML.replace('include = ["src/*.py"]', 'include = "src/*.py"'),
                ("[lane.scope].include", "非空字符串列表"),
            ),
            ("include 空", self.MATRIX_TOML.replace('include = ["src/*.py"]', "include = []"), ("include 为空", )),
            ("路线缺 id", self.MATRIX_TOML + "[[route]]\n", ("[[route]] 缺非空 id", )),
            (
                "路线 id 重复", self.MATRIX_TOML + second_route.replace('"R2"', '"R1"').replace('"R2-1"', '"R1-9"'),
                ("路线 id 重复", )
            ),
            ("路线无批", self.MATRIX_TOML + '[[route]]\nid = "R2"\n', ("没有任何 [[route.batch]]", "R2")),
            (
                "批次前缀错",
                self.MATRIX_TOML.replace('id = "R1-1"', 'id = "X9-1"'),
                ("不以路线前缀 R1-", "X9-1"),
            ),
            (
                "批次 id 重复",
                self.MATRIX_TOML +
                '  [[route.batch]]\n  id = "R1-1"\n  desc = "d2"\n  depth = "full"\n  globs = ["x"]\n',
                ("批次 id 重复", "R1-1"),
            ),
            ("exact/globs 全空", self.MATRIX_TOML.replace('  globs = ["src/*.py"]\n', ""), ("exact/globs 全空", )),
            (
                "globs 类型错",
                self.MATRIX_TOML.replace('globs = ["src/*.py"]', 'globs = "src/*.py"'),
                ("globs 必须是非空字符串列表", ),
            ),
        ]
        for name, text, frags in cases:
            with self.subTest(case=name):
                self._expect_guided(text, *frags)

    def test_path_form_guided(self):
        """lane_dir/snapshot_root 路径形态校验(写出仓库外或 lane 前缀比对对不齐 = 配置错误, D13 引导报错)。"""
        cases = [
            ("lane_dir 绝对路径", 'lane_dir = "mb/lane"', 'lane_dir = "/tmp/lane"', ("[lane].lane_dir", "仓库相对路径")),
            ("lane_dir 含 ..", 'lane_dir = "mb/lane"', 'lane_dir = "a/../lane"', ("[lane].lane_dir", "..")),
            ("lane_dir 含 . 段", 'lane_dir = "mb/lane"', 'lane_dir = "mb/./lane"', ("[lane].lane_dir", "仓库相对路径")),
            ("lane_dir 双斜杠", 'lane_dir = "mb/lane"', 'lane_dir = "mb//lane"', ("[lane].lane_dir", "仓库相对路径")),
            ("lane_dir 尾斜杠", 'lane_dir = "mb/lane"', 'lane_dir = "mb/lane/"', ("[lane].lane_dir", "仓库相对路径")),
            # TOML 字面串(literal string, 不转义)才装得下裸反斜杠; basic string "mb\lane" 会先死在 TOML 转义
            ("lane_dir 反斜杠", 'lane_dir = "mb/lane"', "lane_dir = 'mb\\\\lane'", ("[lane].lane_dir", "posix")),
            (
                "snapshot_root 含 /",
                'snapshot_root = "snap"',
                'snapshot_root = "a/b"',
                ("[lane].snapshot_root", "单段目录名"),
            ),
            (
                "snapshot_root 绝对",
                'snapshot_root = "snap"',
                'snapshot_root = "/tmp/snap"',
                ("[lane].snapshot_root", "单段目录名"),
            ),
        ]
        for name, old, new, frags in cases:
            with self.subTest(case=name):
                self._expect_guided(self.MATRIX_TOML.replace(old, new), *frags)

    def test_is_repo_relative_segment_forms(self):
        """_is_repo_relative 原串逐段判正反例: '.'/'..' 空段/绝对/尾斜杠/反斜杠全拒, 常规相对串放行。"""
        for bad in ("/abs/lane", "a/../b", "mb/./lane", "mb//lane", "mb/lane/", ".", "..", "./mb", "mb\\lane"):
            self.assertFalse(self.lane._is_repo_relative(bad), bad)
        for good in ("mb/lane", "mb/lane/routes", "auto-qb-review4-snap"):
            self.assertTrue(self.lane._is_repo_relative(good), good)

    def test_real_config_paths_are_repo_relative(self):
        """本仓真实配置的路径字段必须过同款形态校验(守阵与加载面同源)。"""
        self.assertTrue(self.lane._is_repo_relative(self.cfg["lane_dir"]))
        self.assertTrue(self.lane._is_repo_relative(self.cfg["snapshot_root"]))
        self.assertNotIn("/", self.cfg["snapshot_root"])


class LaneTipTest(unittest.TestCase):
    """_require_tip 三分支直驱单测(临时真仓; 远端用本地 bare 仓路径, 零网络):
    无远端 note+本地 HEAD(D18) / remote 可解析但 ls-remote 失败 rc=1 / 远端无该分支 ref rc=1 /
    HEAD != 远端 tip rc=1 / 同步态放行。
    """
    @classmethod
    def setUpClass(cls):
        spec = importlib.util.spec_from_file_location("review_lane_tip_test", LANE_SCRIPT)
        cls.lane = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cls.lane)

    def _git(self, cwd, *args):
        proc = subprocess.run(["git", *args], cwd=str(cwd), capture_output=True, text=True)
        self.assertEqual(proc.returncode, 0, f"git {' '.join(args)} 失败: {proc.stderr}")
        return proc

    def _make_repo(self, root: Path) -> str:
        root.mkdir(parents=True)
        self._git(root, "init", "-q")
        self._git(root, "config", "user.email", "t@example.test")
        self._git(root, "config", "user.name", "t")
        (root / "f.txt").write_text("v1\n", encoding="utf-8")
        self._git(root, "add", "-A")
        self._git(root, "commit", "-q", "-m", "v1")
        return self._git(root, "rev-parse", "--abbrev-ref", "HEAD").stdout.strip()

    def _expect_tip(self, root: Path, cfg: dict, remote: str):
        out, err = io.StringIO(), io.StringIO()
        with self.assertRaises(SystemExit) as cm, contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            self.lane._require_tip(root, cfg, remote)
        return cm.exception.code, err.getvalue()

    def test_no_remote_uses_local_head_with_note(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name) / "repo"
        branch = self._make_repo(root)
        cfg = {"freeze_branch": branch}
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            got = self.lane._require_tip(root, cfg, "origin")
        self.assertEqual(got, branch, "无远端稳态(D18): 返回本地分支, 不抛")
        self.assertIn("[note] 未配置远端 origin", out.getvalue())
        self.assertIn("无远端稳态", out.getvalue())

    def test_unreachable_remote_fails(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name) / "repo"
        branch = self._make_repo(root)
        missing = Path(tmp.name) / "no-such-remote"
        self._git(root, "remote", "add", "origin", str(missing))  # get-url 可解析, ls-remote 必败
        code, err = self._expect_tip(root, {"freeze_branch": branch}, "origin")
        self.assertEqual(code, 1)
        self.assertIn("ls-remote", err)
        self.assertIn("my-commit-flow.sync", err)

    def test_remote_without_branch_ref_fails(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name) / "repo"
        branch = self._make_repo(root)
        bare = Path(tmp.name) / "empty.git"
        self._git(root, "init", "-q", "--bare", str(bare))  # 空裸仓: ls-remote 成功但没有任何 ref
        self._git(root, "remote", "add", "origin", str(bare))
        code, err = self._expect_tip(root, {"freeze_branch": branch}, "origin")
        self.assertEqual(code, 1)
        self.assertIn(f"没有 refs/heads/{branch}", err)

    def test_head_differs_from_remote_tip_fails_and_synced_passes(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name) / "repo"
        branch = self._make_repo(root)
        bare = Path(tmp.name) / "upstream.git"
        self._git(root, "clone", "-q", "--bare", str(root), str(bare))
        self._git(root, "remote", "add", "origin", str(bare))
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(self.lane._require_tip(root, {"freeze_branch": branch}, "origin"), branch)
        self.assertEqual(out.getvalue(), "", "同步态(HEAD==tip)放行且不打 note")
        (root / "f.txt").write_text("v2\n", encoding="utf-8")  # 领先远端一笔
        self._git(root, "add", "-A")
        self._git(root, "commit", "-q", "-m", "v2")
        code, err = self._expect_tip(root, {"freeze_branch": branch}, "origin")
        self.assertEqual(code, 1)
        self.assertIn("!=", err)
        self.assertIn("my-commit-flow.sync", err)


class LaneManifestGuardTest(unittest.TestCase):
    """cmd_manifest 两条守卫直驱单测(临时真仓, 无远端走 D18 本地 freeze):
    有路线认领状态即拒重生成(rc=1) / 分层范围内漏配文件即拒并列清单(rc=1)。
    """
    @classmethod
    def setUpClass(cls):
        spec = importlib.util.spec_from_file_location("review_lane_manifest_guard", LANE_SCRIPT)
        cls.lane = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cls.lane)

    def _make_repo(self, root: Path, files: dict) -> str:
        root.mkdir(parents=True)

        def git(*args):
            proc = subprocess.run(["git", *args], cwd=str(root), capture_output=True, text=True)
            self.assertEqual(proc.returncode, 0, f"git {' '.join(args)} 失败: {proc.stderr}")
            return proc

        for cmd in (("init", "-q"), ("config", "user.email", "t@example.test"), ("config", "user.name", "t")):
            git(*cmd)
        for rel, content in files.items():
            p = root / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(content, encoding="utf-8")
        for cmd in (("add", "-A"), ("commit", "-q", "-m", "base")):
            git(*cmd)
        return git("rev-parse", "--abbrev-ref", "HEAD").stdout.strip()

    def _write_lane_toml(self, root: Path, branch: str, globs: str) -> None:
        # LANE_CONFIG 是脚本相对解析(包随 clone 走); 测试仓是独立 root, 把模块单点改指测试配置
        cfg_path = root / ".commands" / "review" / "lane.toml"
        cfg_path.parent.mkdir(parents=True)
        cfg_path.write_text(
            f'[lane]\ncampaign = "t"\nfreeze_branch = "{branch}"\nsnapshot_root = "snap"\n'
            f'lane_dir = "mb/lane"\nplan_file = "plan.html"\nr2_report = "r2.html"\nissues_dir = "mb/issues"\n'
            f'[lane.scope]\ninclude = ["src/*.py"]\nexclude = []\n'
            f'[[route]]\nid = "R1"\n  [[route.batch]]\n  id = "R1-1"\n  desc = "src"\n'
            f'  depth = "full"\n  globs = [{globs}]\n',
            encoding="utf-8"
        )
        old = self.lane.LANE_CONFIG
        self.lane.LANE_CONFIG = cfg_path
        self.addCleanup(setattr, self.lane, "LANE_CONFIG", old)

    def _run_manifest(self, root: Path):
        out, err = io.StringIO(), io.StringIO()
        with self.assertRaises(SystemExit) as cm, contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            self.lane.cmd_manifest(argparse.Namespace(root=str(root), remote="origin", dry_run=False))
        return cm.exception.code, out.getvalue(), err.getvalue()

    def test_claimed_route_blocks_manifest_regeneration(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name) / "repo"
        branch = self._make_repo(root, {"src/a.py": "x\n", "plan.html": "p\n"})
        self._write_lane_toml(root, branch, '"src/*.py"')
        (root / "mb" / "lane").mkdir(parents=True)
        (root / "mb" / "lane" / "route-R1.json").write_text("{}", encoding="utf-8")  # 认领状态单点在盘
        code, out, err = self._run_manifest(root)
        self.assertEqual(code, 1)
        self.assertIn("已有路线认领状态", err)
        self.assertIn("冻结基线一经引用不可移动", err)
        self.assertFalse((root / "mb" / "lane" / "manifest.json").exists(), "拒重生成时不得写 manifest")

    def test_unassigned_file_fails_with_listing(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name) / "repo"
        branch = self._make_repo(root, {"src/a.py": "x\n", "src/b.py": "y\n", "plan.html": "p\n"})
        self._write_lane_toml(root, branch, '"src/a.py"')  # b.py 落在矩阵外
        code, out, err = self._run_manifest(root)
        self.assertEqual(code, 1)
        self.assertIn("范围内未分配文件", out)
        self.assertIn("src/b.py", out)
        self.assertIn("[note] 批次矩阵在", out)
        self.assertFalse((root / "mb" / "lane" / "manifest.json").exists(), "守卫失败时不得写 manifest")


class LaneStateTest(unittest.TestCase):
    """review_lane 状态机单测: 临时目录直驱 cmd_batch/cmd_done/_load_route(不依赖 git 网络面)。

    claim/start/verify 需真仓+远端(ls-remote/sync), 归 smoke 全环管; 这里把 route JSON 的
    状态转换与守卫语义(非法跳转/产出缺失/schema 校验/原子写)钉进守阵。
    """
    @classmethod
    def setUpClass(cls):
        spec = importlib.util.spec_from_file_location("review_lane_under_test", LANE_SCRIPT)
        cls.lane = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cls.lane)

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        (self.root / ".git").mkdir()  # _resolve_root 只验 .git 存在
        self.lane_dir = self.root / "memory-bank" / "reports" / "attachments" / "legacy-review4"
        self.lane_dir.mkdir(parents=True)
        self.cfg = {"lane_dir": self.lane_dir.relative_to(self.root).as_posix()}  # 状态机单测只消费 lane_dir
        self._write_route(
            {
                "route":
                    "R9",
                "owner":
                    "t",
                "claimed_at":
                    "26-11-06-0000",
                "freeze":
                    "f" * 40,
                "snapshot":
                    str(self.root / "snap"),
                "status":
                    "in-progress",
                "batches":
                    [
                        {
                            "id": "R9-1",
                            "title": "批1",
                            "status": "pending",
                            "done_at": None,
                            "findings": 0
                        },
                        {
                            "id": "R9-2",
                            "title": "批2",
                            "status": "pending",
                            "done_at": None,
                            "findings": 0
                        },
                    ],
            }
        )

    def _write_route(self, data):
        (self.lane_dir / "route-R9.json").write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")

    def _read_route(self):
        return json.loads((self.lane_dir / "route-R9.json").read_text(encoding="utf-8"))

    def _ns(self, **kw):
        base = {"root": str(self.root), "route": "R9"}
        base.update(kw)
        return argparse.Namespace(**base)

    def _expect_rc(self, fn, *args, code=1):
        with self.assertRaises(SystemExit) as cm:
            fn(*args)
        self.assertEqual(cm.exception.code, code)

    def test_batch_transitions_and_atomic_write(self):
        self.lane.cmd_batch(self._ns(id="R9-1", findings=3))
        data = self._read_route()
        self.assertEqual(data["batches"][0]["status"], "done")
        self.assertEqual(data["batches"][0]["findings"], 3)
        self.assertEqual(data["batches"][1]["status"], "pending")
        self.assertFalse(list(self.lane_dir.glob("*.tmp")), "原子写不应残留临时文件")

    def test_batch_rejects_bad_id_and_double_done(self):
        self._expect_rc(self.lane.cmd_batch, self._ns(id="R9-X", findings=0))
        self.lane.cmd_batch(self._ns(id="R9-1", findings=0))
        self._expect_rc(self.lane.cmd_batch, self._ns(id="R9-1", findings=0))

    def test_done_blocked_until_all_batches_and_outputs(self):
        self._expect_rc(self.lane.cmd_done, self._ns())  # 批次未齐
        for b in ("R9-1", "R9-2"):
            self.lane.cmd_batch(self._ns(id=b, findings=0))
        self._expect_rc(self.lane.cmd_done, self._ns())  # findings/notes 缺失
        (self.lane_dir / "route-R9-findings.json").write_text("[]", encoding="utf-8")
        (self.lane_dir / "route-R9-notes.md").write_text("# t\n", encoding="utf-8")
        self.lane.cmd_done(self._ns())
        self.assertEqual(self._read_route()["status"], "done")

    def test_load_route_schema_guards(self):
        good = self._read_route()
        self._write_route(dict(good, status="weird"))
        self._expect_rc(self.lane._load_route, self.root, self.cfg, "R9")
        self._write_route(dict(good, batches=[{"id": "R9-1", "status": "half"}]))
        self._expect_rc(self.lane._load_route, self.root, self.cfg, "R9")
        (self.lane_dir / "route-R9.json").unlink()
        self._expect_rc(self.lane._load_route, self.root, self.cfg, "R9")

    def test_done_requires_in_progress(self):
        self._write_route(dict(self._read_route(), status="claimed"))
        self._expect_rc(self.lane.cmd_done, self._ns())

    def test_require_clean_allow_lane(self):
        """allow_lane 放行 lane 内未跟踪/修改; lane 外拒; 「lane 内 -> lane 外」重命名拒(评审实证绕过面)。

        前置: lane 目录先提交 .keep 哨兵 —— 未跟踪目录在 porcelain 会折叠成「?? memory-bank/」,
        真实 clone 里 lane 内有已跟踪的 manifest.json 故不折叠, 测试环境须同构。
        """
        subprocess.run(["git", "init", "-q"], cwd=self.root, check=True)
        subprocess.run(["git", "config", "user.email", "t@example.test"], cwd=self.root, check=True)
        subprocess.run(["git", "config", "user.name", "t"], cwd=self.root, check=True)
        (self.root / "base.txt").write_text("base\n", encoding="utf-8")
        subprocess.run(["git", "add", "base.txt"], cwd=self.root, check=True)
        subprocess.run(["git", "commit", "-q", "-m", "base"], cwd=self.root, check=True)
        rf = self.root / "memory-bank" / "reports" / "attachments" / "legacy-review4"
        rf.mkdir(parents=True, exist_ok=True)
        (rf / ".keep").write_text("\n", encoding="utf-8")
        subprocess.run(["git", "add", ".keep"], cwd=str(rf), check=True)
        subprocess.run(["git", "commit", "-q", "-m", "lane keep"], cwd=self.root, check=True)
        # 仅 lane 内未跟踪: 放行
        (rf / "route-R9.json").write_text("{}", encoding="utf-8")
        self.lane._require_clean(self.root, self.cfg, allow_lane=True)
        # lane 外未跟踪: 拒
        (self.root / "outside.txt").write_text("x\n", encoding="utf-8")
        self._expect_rc(self.lane._require_clean, self.root, self.cfg, True)
        (self.root / "outside.txt").unlink()
        # 已提交的 lane 文件 rename 到 lane 外: 拒(porcelain「old -> new」两侧都必须在 lane 内)
        subprocess.run(["git", "add", "route-R9.json"], cwd=str(rf), check=True)
        subprocess.run(["git", "commit", "-q", "-m", "route"], cwd=self.root, check=True)
        subprocess.run(["git", "mv", str(rf / "route-R9.json"), "moved.txt"], cwd=self.root, check=True)
        self._expect_rc(self.lane._require_clean, self.root, self.cfg, True)

    def test_script_exists(self):
        self.assertTrue(SCRIPT.is_file())


class LaneSmokeRouteGuardTest(unittest.TestCase):
    """route 白名单格式校验(issue 26-11-17-2339 拍板方案): 穿越段/路径分隔符/非法
    字符/空串一律拒(rc=2), lane.toml [[route]] id 同域形态放行; 校验发生在一切 IO 之前,
    2026-11-18 追加修复起挂全部消费 --route 的子命令(claim/start/verify/batch/done/smoke)。
    """
    @classmethod
    def setUpClass(cls):
        spec = importlib.util.spec_from_file_location("review_lane_smoke_guard_test", LANE_SCRIPT)
        cls.lane = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cls.lane)

    def test_valid_route_ids_pass(self):
        for rid in ("R1", "R2", "R9", "a", "R1-1", "route_1", "x-Y_2"):
            self.lane._require_route_id(rid)  # 不抛即放行

    def test_invalid_route_forms_rejected(self):
        cases = ["", "..", "../x", "a/b", "a\\b", ".", ".git", "-x", "R1-", "R1;", "x y", "R1\t", "a:b", "R1."]
        for route in cases:
            err = io.StringIO()
            with self.assertRaises(SystemExit) as cm, contextlib.redirect_stderr(err):
                self.lane._require_route_id(route)
            self.assertEqual(cm.exception.code, 2, route)
            self.assertIn("--route 非法", err.getvalue(), route)

    def test_smoke_validates_route_before_any_io(self):
        # 坏 route 在 _resolve_root/_load_lane_config 之前拒: 不存在的 root 也必须报 route 非法, 不是别的错
        err = io.StringIO()
        ns = argparse.Namespace(route="../evil", remote="origin", root="Z:/no-such-repo-here", dry_run=False)
        with self.assertRaises(SystemExit) as cm, contextlib.redirect_stderr(err):
            self.lane.cmd_smoke(ns)
        self.assertEqual(cm.exception.code, 2)
        self.assertIn("--route 非法", err.getvalue())

    def test_all_route_subcommands_validate_before_any_io(self):
        # 2026-11-18 追加修复: 校验从 smoke 扩到全部消费 --route 的子命令 —— 坏 root 上也必须先报 route 非法
        for cmd_name in ("cmd_claim", "cmd_start", "cmd_verify", "cmd_batch", "cmd_done"):
            cmd = getattr(self.lane, cmd_name)
            err = io.StringIO()
            ns = argparse.Namespace(route="../evil", root="Z:/no-such-repo-here")
            with self.assertRaises(SystemExit) as cm, contextlib.redirect_stderr(err):
                cmd(ns)
            self.assertEqual(cm.exception.code, 2, cmd_name)
            self.assertIn("--route 非法", err.getvalue(), cmd_name)

    def test_valid_route_id_passes_guard_and_reaches_repo_check(self):
        # lane.toml 实际 route id(R1-R5)同域形态放行: 校验过后流程继续, 走到 git 仓库体检才停
        with tempfile.TemporaryDirectory() as empty:
            err = io.StringIO()
            ns = argparse.Namespace(route="R1", root=empty)
            with self.assertRaises(SystemExit) as cm, contextlib.redirect_stderr(err):
                self.lane.cmd_claim(ns)
            self.assertNotIn("--route 非法", err.getvalue())


class PackTest(unittest.TestCase):
    """敏感 fixture: 敏感面命中 -> 分面档; 红线/警告/重命名/删除全在输出里。"""
    def setUp(self):
        self._tmpdir = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmpdir.name)
        self.base = _make_repo(self.tmp)
        self.proc = _run_script("pack", "--base", self.base, "--root", str(self.tmp))

    def tearDown(self):
        self._tmpdir.cleanup()

    def test_reports_baseline_head_suffix(self):
        self.assertEqual(self.proc.returncode, 0, self.proc.stderr)
        self.assertIn(f"基线: {self.base}", self.proc.stdout)
        self.assertIn("== 基线", self.proc.stdout)  # 只有未提交改动时的后缀

    def test_sensitive_diff_tiers_faceted(self):
        self.assertIn("分面", self.proc.stdout)  # 小 diff 但触安全敏感面 -> 仍分面(D14 两判据)

    def test_lists_changed_renamed_deleted_untracked(self):
        listing = self.proc.stdout.split("文件清单:", 1)[1]
        lines = [l.strip() for l in listing.splitlines() if l.strip()]
        self.assertIn("app.py", lines)
        self.assertIn("new name.py", lines)  # 新路径单独一行(name-status --no-renames, 与实算同口径)
        self.assertIn("a b/old name.py [已删除]", lines)  # 旧路径以删除行出现, 删+增双计规模可对账
        self.assertIn("extra.py [已删除]", lines)  # 删除标记与文件同一行
        deleted_line = _line_of(self.proc.stdout, "删除文件")
        self.assertIn("a b/old name.py", deleted_line)  # rename 旧路径进删除专用行(本批声明面的另一半)
        self.assertIn("extra.py", deleted_line)
        self.assertTrue(any(l.startswith("new_mod.py [未跟踪") for l in lines))

    def test_rename_pair_hint_lists_both_sides(self):
        # 改名对提示行(仅提示面): 把被实算拆成删+增的移动对亮出来供对账; 相似度码随内容增量非 R100
        hint = _line_of(self.proc.stdout, "改名对(")
        self.assertIn("a b/old name.py", hint)
        self.assertIn("new name.py", hint)
        self.assertRegex(hint, r"R\d{3}")
        self.assertIn("仅提示", hint)  # 提示面措辞在场, 不会被误读成实算口径
        self.assertIn("评审规模: 15 行", _line_of(self.proc.stdout, "评审规模:"))  # 提示不动实算行数

    def test_flags_redline_with_hit_detail(self):
        red_line = _line_of(self.proc.stdout, "红线预警:")
        self.assertIn("config.yml (命中 *config.yml*)", red_line)  # 命中细节, 不是空洞标签(条目= glob 原文)
        self.assertIn("出现即停", red_line)

    def test_flags_warn_list(self):
        self.assertIn("警告清单:", self.proc.stdout)
        self.assertIn("想法.md", _line_of(self.proc.stdout, "警告清单:"))

    def test_sensitive_surface_attributed_to_files(self):
        sensitive_line = _line_of(self.proc.stdout, "安全敏感面:")
        items = [p.lstrip(" ") for p in sensitive_line.split(":", 1)[1].split("; ") if p]  # 只去前导空格: 尾随 TAB 必须暴露
        self.assertNotIn("\t", sensitive_line)  # 含空格路径的 +++ 头 TAB 不能漏进归因键
        self.assertIn("app.py", items)  # 已跟踪: 新增行 password 关键词
        self.assertIn("auth_store.py", items)  # 已跟踪: 路径标记词 auth
        self.assertIn("new_mod.py", items)  # 未跟踪: 行内 token
        self.assertIn("state.json", items)  # 未跟踪: 路径标记词正命中
        self.assertIn("new name.py", items)  # 重命名后新路径(含空格): 新增行 token(+++ 头归因)
        self.assertNotIn("old name.py b/new name.py", sensitive_line)  # split 误实现的幻影键

    def test_huge_diff_tiers_faceted_by_line_count(self):
        # 独立仓库且无敏感面: 分面只能来自 400 行判据(沿用敏感 fixture 会让本用例恒真)
        other = self.tmp / "big_repo"
        other.mkdir()
        base = _make_repo(other, sensitive=False)
        (other / "big.py").write_text("\n".join(f"line {i}" for i in range(500)) + "\n", encoding="utf-8")
        proc = _run_script("pack", "--base", base, "--root", str(other))
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("分档: 分面", proc.stdout)
        self.assertIn("安全敏感面: 无", proc.stdout)  # 分面来自行数, 不是敏感面

    def test_scale_is_gate_basis_not_tree_diff(self):
        # 评审规模 = 闸门实算口径(逐笔+未跟踪, review_content 单点, 2026-11-11 统计口径对齐):
        # fixture 批 = app +2 / rename 删2增3 / extra 删2 / auth ±1 → 已跟踪 11 行 + 未跟踪 4 文件
        # 各 1 行 = 15; 旧 pack 的树差 shortstat 只会报 +4/-3(7 行, rename 检出只计内容增量),
        # 两套口径分叉会让按 pack 数写的
        # trailer `<N> 行` 被闸门判红 —— 现在 pack 只报实算口径这一个数, 树差行不再存在
        self.assertIn("评审规模: 15 行(闸门实算口径", _line_of(self.proc.stdout, "评审规模:"))
        self.assertNotIn("diff 统计", self.proc.stdout)

    def test_scale_counts_per_commit_not_tree_diff(self):
        # 逐笔口径 vs 树差的反向面: c1 加 5 行, c2 改写其中 1 行; 逐笔 = 5+2 = 7, 树差只有
        # +5/-1 = 6 —— trailer 行数按闸门逐笔实算, pack 必须报同一个 7
        other = self.tmp / "multi_repo"
        other.mkdir()

        def git(*a: str) -> None:
            subprocess.run(["git", *a], cwd=other, check=True, capture_output=True)

        git("init")
        git("config", "user.email", "t@example.test")
        git("config", "user.name", "t")
        (other / "app.py").write_text("a\n", encoding="utf-8")
        git("add", "-A")
        git("commit", "-m", "base")
        (other / "app.py").write_text("a\nb\nc\nd\ne\nf\n", encoding="utf-8")
        git("add", "-A")
        git("commit", "-m", "c1")  # +5
        (other / "app.py").write_text("a\nB\nc\nd\ne\nf\n", encoding="utf-8")
        git("add", "-A")
        git("commit", "-m", "c2")  # +1/-1
        base = subprocess.run(
            ["git", "rev-parse", "HEAD~2"], cwd=other, capture_output=True, text=True, encoding="utf-8"
        ).stdout.strip()
        proc = _run_script("pack", "--base", base, "--root", str(other))
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("评审规模: 7 行(闸门实算口径", _line_of(proc.stdout, "评审规模:"))

    def test_scale_excludes_bookkeeping_and_generated(self):
        # 记账类/生成物不计行不入清单: 收尾批必含记账改动, 旧 pack 用未过滤统计, 按 pack 数写
        # trailer 必被闸门判红(2026-11-10 实测 pack 9 行 vs 闸门实算 1 行)
        (self.tmp / "memory-bank" / "tasks").mkdir(parents=True)
        (self.tmp / "memory-bank" / "tasks" / "t.md").write_text("l1\nl2\nl3\n", encoding="utf-8")
        (self.tmp / "memory-bank" / "active-context").mkdir(parents=True)
        (self.tmp / "memory-bank" / "active-context" / "s.md").write_text("a\nb\n", encoding="utf-8")
        (self.tmp / "memory-bank" / "pitfalls").mkdir(parents=True)
        (self.tmp / "memory-bank" / "pitfalls" / "_index.md").write_text("x\ny\nz\nw\n", encoding="utf-8")
        proc = _run_script("pack", "--base", self.base, "--root", str(self.tmp))
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("评审规模: 15 行(闸门实算口径", _line_of(proc.stdout, "评审规模:"))  # 与无记账批一致
        self.assertIn("排除面: 3 个", _line_of(proc.stdout, "排除面:"))
        listing = proc.stdout.split("文件清单:", 1)[1]
        self.assertNotIn("tasks/t.md", listing)
        self.assertNotIn("active-context/s.md", listing)

    def test_binary_changes_count_zero_lines(self):
        # 二进制按 0 行计(旧 pack _count_lines 按换行数计, 60k 行 blob 被报 60009 行推上分面档);
        # 未跟踪/已跟踪二进制都进清单(敏感面判定仍可达)但不计行
        other = self.tmp / "bin_repo"
        other.mkdir()

        def git(*a: str) -> None:
            subprocess.run(["git", *a], cwd=other, check=True, capture_output=True)

        git("init")
        git("config", "user.email", "t@example.test")
        git("config", "user.name", "t")
        (other / "app.py").write_text("a\n", encoding="utf-8")
        git("add", "-A")
        git("commit", "-m", "base")
        base = subprocess.run(
            ["git", "rev-parse", "HEAD"], cwd=other, capture_output=True, text=True, encoding="utf-8"
        ).stdout.strip()
        (other / "tracked.bin").write_bytes(b"\x00" + b"abc\n" * 100)
        git("add", "-A")
        git("commit", "-m", "bin")
        (other / "fresh.bin").write_bytes(b"\x00" + b"x\n" * 200)
        proc = _run_script("pack", "--base", base, "--root", str(other))
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("评审规模: 0 行(闸门实算口径", _line_of(proc.stdout, "评审规模:"))
        self.assertIn("全能", proc.stdout)
        self.assertTrue(any(l.strip().startswith("tracked.bin") for l in proc.stdout.splitlines()))
        self.assertIn("fresh.bin [未跟踪 +0 行]", proc.stdout)

    def test_repo_excludesfile_does_not_hide_untracked(self):
        # excludesFile 钉值回归(评审一轮 nit/minor): repo config 的额外忽略清单不得改写未跟踪集合
        # —— 与哈希面 _untracked_reviewable 同口径, 实算面与展示面同钉; 被忽略的可评未跟踪文件
        # 仍计行仍入清单, 否则 reviewer 窗口看不到 pack 计了行的文件
        other = self.tmp / "excl_repo"
        other.mkdir()

        def git(*a: str) -> None:
            subprocess.run(["git", *a], cwd=other, check=True, capture_output=True)

        git("init")
        git("config", "user.email", "t@example.test")
        git("config", "user.name", "t")
        (other / "myignore").write_text("hidden_mod.py\n", encoding="utf-8")
        git("config", "core.excludesFile", str(other / "myignore"))
        (other / "app.py").write_text("a\n", encoding="utf-8")
        git("add", "-A")
        git("commit", "-m", "base")
        base = subprocess.run(
            ["git", "rev-parse", "HEAD"], cwd=other, capture_output=True, text=True, encoding="utf-8"
        ).stdout.strip()
        (other / "hidden_mod.py").write_text("code = 1\n", encoding="utf-8")
        proc = _run_script("pack", "--base", base, "--root", str(other))
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("评审规模: 1 行(闸门实算口径", _line_of(proc.stdout, "评审规模:"))
        self.assertIn("hidden_mod.py [未跟踪 +1 行]", proc.stdout)

    def test_pack_warns_when_base_differs_from_anchor(self):
        # pack 行数与闸门同源的前提是 --base == 闸门锚点; 不一致打可见警告(pack 提示面, rc=0)
        other = self.tmp / "anchor_repo"
        other.mkdir()

        def git(*a: str) -> None:
            subprocess.run(["git", *a], cwd=other, check=True, capture_output=True)

        git("init")
        git("config", "user.email", "t@example.test")
        git("config", "user.name", "t")
        (other / "app.py").write_text("a\n", encoding="utf-8")
        git("add", "-A")
        git("commit", "-m", "base")
        (other / "app.py").write_text("a\nb\n", encoding="utf-8")
        git("add", "-A")
        git("commit", "-m", "c1\n\nReview: 冷启动批 · 1 行 · blocker 0 · 修 0 · 入池 0 · 检 0/0 · 基 000000000000")
        proc = _run_script("pack", "--base", "HEAD~1", "--root", str(other))
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("[warn] --base", proc.stdout)
        self.assertIn("闸门锚点", proc.stdout)

    def test_directory_rule_matches_nested_path(self):
        d = self.tmp / "auto-qb-data"
        d.mkdir()
        (d / "state.json").write_text("{}", encoding="utf-8")
        proc = _run_script("pack", "--base", self.base, "--root", str(self.tmp))
        self.assertIn("auto-qb-data/state.json (命中 *auto-qb-data/*)", proc.stdout)  # glob 目录规则(2026-11-17 S4)

    def test_pplus_header_not_treated_as_sensitive_content(self):
        # 文件名含 api_key 但不在路径标记词内、内容普通; 必须 git add 才进 +++ 头(否则用例恒真)
        (self.tmp / "api_key_notes.py").write_text("notes only\n", encoding="utf-8")
        subprocess.run(["git", "add", "api_key_notes.py"], cwd=self.tmp, check=True, capture_output=True)
        proc = _run_script("pack", "--base", self.base, "--root", str(self.tmp))
        self.assertIn("api_key_notes.py", proc.stdout)  # 确实经过 +++ 头进了变更面
        self.assertNotIn("api_key_notes.py", _line_of(proc.stdout, "安全敏感面:"))

    def test_empty_untracked_file_counts_zero_lines(self):
        (self.tmp / "empty.txt").write_text("", encoding="utf-8")
        proc = _run_script("pack", "--base", self.base, "--root", str(self.tmp))
        self.assertIn("empty.txt [未跟踪 +0 行]", proc.stdout)

    def test_default_root_from_cwd(self):
        proc = _run_script("pack", "--base", self.base, cwd=self.tmp)  # 不带 --root
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn(f"基线: {self.base}", proc.stdout)


class BenignPackTest(unittest.TestCase):
    """无敏感内容的小 diff -> 全能档(纯行数路径); 红线/警告清单仍工作。"""
    def setUp(self):
        self._tmpdir = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmpdir.name)
        self.base = _make_repo(self.tmp, sensitive=False)
        self.proc = _run_script("pack", "--base", self.base, "--root", str(self.tmp))

    def tearDown(self):
        self._tmpdir.cleanup()

    def test_small_benign_diff_tiers_single_agent(self):
        self.assertEqual(self.proc.returncode, 0, self.proc.stderr)
        self.assertIn("全能", self.proc.stdout)

    def test_redline_and_warn_still_hit(self):
        # 红线条目已是 glob 口径(2026-11-17 S4): 预警面照实显示命中的条目原文
        self.assertIn("config.yml (命中 *config.yml*)", _line_of(self.proc.stdout, "红线预警:"))
        self.assertIn("想法.md", _line_of(self.proc.stdout, "警告清单:"))


class CleanPackTest(unittest.TestCase):
    def setUp(self):
        self._tmpdir = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmpdir.name)

    def tearDown(self):
        self._tmpdir.cleanup()

    def test_clean_tree_reports_zero_diff(self):
        base = _make_repo(self.tmp, dirty=False)
        proc = _run_script("pack", "--base", base, "--root", str(self.tmp))
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("评审规模: 0 行(闸门实算口径", proc.stdout)
        self.assertIn("全能", proc.stdout)

    def test_missing_gate_config_degrades_visibly(self):
        base = _make_repo(self.tmp, with_gate=False, dirty=False)
        proc = _run_script("pack", "--base", base, "--root", str(self.tmp))
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("读不到", proc.stdout)  # 可见警告, 不静默
        self.assertIn("红线预警: 无", proc.stdout)

    def test_bad_base_rev_is_rc2(self):
        _make_repo(self.tmp, dirty=False)
        proc = _run_script("pack", "--base", "deadbeefdeadbeef", "--root", str(self.tmp))
        self.assertEqual(proc.returncode, 2)

    def test_non_repo_root_is_rc2(self):
        _make_repo(self.tmp, dirty=False)
        plain = self.tmp / "plain"
        plain.mkdir()
        proc = _run_script("pack", "--base", "HEAD", "--root", str(plain))
        self.assertEqual(proc.returncode, 2)

    def test_non_repo_cwd_is_rc2(self):
        plain = self.tmp / "plain_cwd"
        plain.mkdir()
        self.assertEqual(_run_script("pack", "--base", "HEAD", cwd=plain).returncode, 2)

    def test_bad_toml_gate_config_degrades_visibly(self):
        base = _make_repo(self.tmp, dirty=False)
        gate = self.tmp / ".commands" / "my-commit-flow" / ".my-commit-flow.toml"
        gate.write_text("red_lines = [unclosed\n", encoding="utf-8")
        proc = _run_script("pack", "--base", base, "--root", str(self.tmp))
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("解析失败", proc.stdout)  # 坏 TOML 也要可见降级
        self.assertIn("红线预警: 无", proc.stdout)

    def test_pack_after_commit_has_no_suffix(self):
        base = _make_repo(self.tmp, sensitive=False)
        for args in (("add", "-A"), ("commit", "-m", "wip")):
            subprocess.run(["git", *args], cwd=self.tmp, capture_output=True, text=True, check=True)
        proc = _run_script("pack", "--base", base, "--root", str(self.tmp))
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertNotIn("== 基线", proc.stdout)  # HEAD != base 时后缀消失
        self.assertIn("new_mod.py", proc.stdout)  # 已提交改动仍在 diff 范围内

    def test_pack_without_base_auto_derives_anchor(self):
        """--base 缺省 = 自动现算闸门锚点并回显(2026-11-19: 与 review.trace 锚点法同哲学)。"""
        _make_repo(self.tmp, dirty=False)
        proc = _run_script("pack", "--root", str(self.tmp))
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("批次锚点(自动现算)", proc.stdout)
        self.assertIn("评审规模: 0 行(闸门实算口径", proc.stdout)  # 干净树 + 锚点==HEAD → 0 行

    def test_pack_without_base_on_unborn_repo_is_rc2(self):
        """零提交仓库裸跑: 锚点探不出 rev(anchor_commit 容忍空串) —— rc=2 用法错, 不猜。"""
        subprocess.run(["git", "init"], cwd=self.tmp, capture_output=True, text=True, check=True)
        proc = _run_script("pack", "--root", str(self.tmp))
        self.assertEqual(proc.returncode, 2)
        self.assertIn("还没有任何提交", proc.stdout)


class CheckTest(unittest.TestCase):
    def setUp(self):
        self._tmpdir = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmpdir.name)
        _make_repo(self.tmp)  # app.py = 3 行 + "password = 'hunter2'"(第 4 行) + "line five"(第 5 行)

    def tearDown(self):
        self._tmpdir.cleanup()

    def _write_findings(self, findings) -> Path:
        fpath = self.tmp / "findings.json"
        fpath.write_text(json.dumps(findings, ensure_ascii=False), encoding="utf-8")
        return fpath

    def _check(self, findings) -> subprocess.CompletedProcess:
        return _run_script("check", "--findings", str(self._write_findings(findings)), "--root", str(self.tmp))

    @staticmethod
    def _finding(**over) -> dict:
        base = {
            "file": "app.py",
            "line": 4,
            "quote": "password = 'hunter2'",
            "severity": "major",
            "claim": "硬编码口令",
            "relevance": "相关",
            "fix": "改配置引用",
        }
        base.update(over)
        return base

    def test_valid_finding_passes_rc0(self):
        proc = self._check([self._finding()])
        self.assertEqual(proc.returncode, 0, proc.stdout)
        self.assertIn("[PASS]", proc.stdout)
        self.assertIn("通过 1 / 弃 0", proc.stdout)

    def test_fabricated_quote_refuted_rc1(self):
        proc = self._check([self._finding(line=1, quote="no such line exists here")])
        self.assertEqual(proc.returncode, 1)
        self.assertIn("引文不在文件中", proc.stdout)

    def test_window_boundary_drift3_passes_drift4_refutes(self):
        proc = self._check(
            [
                self._finding(line=4, quote="line one", severity="minor"),  # 实际行 1, drift=3 == window
                self._finding(line=5, quote="line two", severity="minor"),  # 实际行 2, drift=3 == window
                self._finding(line=6, quote="line three", severity="minor"),  # 实际行 3, drift=3 == window
                self._finding(line=5, quote="line one", severity="minor"),  # 实际行 1, drift=4 > window
            ]
        )
        self.assertEqual(proc.returncode, 1)
        self.assertEqual(proc.stdout.count("[PASS]"), 3)
        self.assertIn("行号偏移 4", proc.stdout)

    def test_window_parameter_tightens(self):
        fpath = self._write_findings(
            [
                self._finding(line=2, quote="password = 'hunter2'", severity="minor"),  # 实际行 4, drift=2
            ]
        )
        tight = _run_script("check", "--findings", str(fpath), "--root", str(self.tmp), "--window", "1")
        self.assertEqual(tight.returncode, 1)
        self.assertIn("行号偏移 2", tight.stdout)
        loose = _run_script("check", "--findings", str(fpath), "--root", str(self.tmp), "--window", "2")
        self.assertEqual(loose.returncode, 0)

    def test_stdin_findings_utf8(self):
        payload = json.dumps([self._finding()], ensure_ascii=False)
        proc = _run_script("check", "--findings", "-", "--root", str(self.tmp), input=payload)
        self.assertEqual(proc.returncode, 0, proc.stdout)
        self.assertIn("[PASS]", proc.stdout)

    def test_snapshot_root_without_git_accepted(self):
        """--root 指向 git archive 快照(无 .git)放行(issue 26-11-06-0711): check 只按 root/file
        读文件逐字比对, 与 git 无关; pack 对同一目录仍拒收(两命令区分, 见 CleanPackTest.test_non_repo_root_is_rc2)。"""
        snap = self.tmp / "snap_no_git"
        snap.mkdir()
        (snap / "mod.py").write_text("alpha line\nbeta line\n", encoding="utf-8")
        fpath = self.tmp / "snap_findings.json"
        fpath.write_text(
            json.dumps([self._finding(file="mod.py", line=2, quote="beta line")], ensure_ascii=False),
            encoding="utf-8",
        )
        proc = _run_script("check", "--findings", str(fpath), "--root", str(snap))
        self.assertEqual(proc.returncode, 0, proc.stdout)
        self.assertIn("[PASS]", proc.stdout)
        self.assertIn("通过 1 / 弃 0", proc.stdout)

    def test_root_escape_and_absolute_path_refuted(self):
        outside = self.tmp.parent / "outside_review_test.txt"
        outside.write_text("secret token line\n", encoding="utf-8")
        try:
            proc = self._check(
                [
                    self._finding(file="../outside_review_test.txt", quote="secret token line"),
                    self._finding(file=str(outside), quote="secret token line"),
                ]
            )
        finally:
            outside.unlink(missing_ok=True)
        self.assertEqual(proc.returncode, 1)
        self.assertEqual(proc.stdout.count("越出仓库根"), 2)

    def test_non_utf8_file_falls_back_to_bytes(self):
        gbk = self.tmp / "gbk_src.py"
        gbk.write_bytes("ascii anchor\n中文注释\n".encode("gbk"))
        proc = self._check([self._finding(file="gbk_src.py", line=1, quote="ascii anchor")])
        self.assertEqual(proc.returncode, 0, proc.stdout)
        self.assertIn("非 UTF-8", proc.stdout)

    def test_newline_in_fields_cannot_forge_output_lines(self):
        forged = "app.py\n[PASS] #999 forged.py:1 [blocker] 实际行 1"
        proc = self._check([self._finding(file=forged)])
        self.assertEqual(proc.returncode, 1)
        self.assertIn("文件不存在", proc.stdout)
        # 净化后注入文本被压进 REFUTE 原因单行内; 要防的是伪造独立发现行 —— 无任何行以 [PASS] 开头
        self.assertFalse(any(l.startswith("[PASS]") for l in proc.stdout.splitlines()), proc.stdout)

    def test_bad_fields_and_enums_refuted(self):
        cases = [
            self._finding(quote=""),  # 过短引文
            self._finding(severity="mega"),  # severity 非法
            self._finding(relevance="随便"),  # relevance 非法
            {
                k: v
                for k, v in self._finding().items() if k != "fix"
            },  # 缺字段
            self._finding(line="4"),  # line 非 int
            self._finding(line=0),  # line < 1
            self._finding(file=""),  # file 空串
            self._finding(quote=123),  # quote 非字符串
        ]
        proc = self._check(cases)
        self.assertEqual(proc.returncode, 1)
        self.assertEqual(proc.stdout.count("[REFUTE]"), len(cases))

    def test_missing_file_refuted(self):
        proc = self._check([self._finding(file="ghost.py")])
        self.assertIn("文件不存在", proc.stdout)

    def test_malformed_input_rc2_and_edge_rc(self):
        bad = self.tmp / "bad.json"
        bad.write_text("{not json", encoding="utf-8")
        self.assertEqual(_run_script("check", "--findings", str(bad), "--root", str(self.tmp)).returncode, 2)
        missing = _run_script("check", "--findings", str(self.tmp / "nope.json"), "--root", str(self.tmp))
        self.assertEqual(missing.returncode, 2)
        nonutf8 = self.tmp / "bad_utf8.json"
        nonutf8.write_bytes(b'["\xff\xfe"]')  # 非 UTF-8 字节序列
        self.assertEqual(_run_script("check", "--findings", str(nonutf8), "--root", str(self.tmp)).returncode, 2)
        (self.tmp / "obj.json").write_text('{"a": 1}', encoding="utf-8")  # 顶层非数组
        self.assertEqual(
            _run_script("check", "--findings", str(self.tmp / "obj.json"), "--root", str(self.tmp)).returncode, 2
        )
        self.assertEqual(self._check([]).returncode, 0)  # 空数组 -> 全通过
        proc = self._check(["not a dict"])  # 元素非对象 -> REFUTE rc=1
        self.assertEqual(proc.returncode, 1)
        self.assertIn("不是 JSON 对象", proc.stdout)


CONTENT_SCRIPT = Path(__file__).with_name("review_content.py")


def _load_content():
    spec = importlib.util.spec_from_file_location("review_content_under_test", CONTENT_SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class BatchBaseHashTest(unittest.TestCase):
    """基哈希(batch_base_hash): 确定性与过滤一致(计划 26-11-08-1240 §03 3.3)。

    「可评路径」判定与提交闸门(check_review_trace)共用 review_content 同一份实现 —— 抽模块的
    目的正是让"记账类/生成物不计行"与"记账类/生成物不影响哈希"不分叉。这里在真临时仓库钉住:
    同一树重复调用同值(含 repo 配置逐颗覆写在场, 抗漂移回归) / 单处可评差异必异值 / 改名按
    删+增展开 / pathspec 逐字精确不重复计入。
    """
    def setUp(self):
        self._tmpdir = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmpdir.cleanup)
        self.tmp = Path(self._tmpdir.name)
        self.mod = _load_content()
        self.base = self._init_repo()

    def _git(self, *args: str) -> str:
        proc = subprocess.run(
            ["git", *args], cwd=self.tmp, capture_output=True, text=True, encoding="utf-8", errors="replace"
        )
        assert proc.returncode == 0, f"git {args}: {proc.stderr}"
        return proc.stdout.strip()

    def _init_repo(self) -> str:
        """基线仓库: app.py 多行可评(HASH_APP_V1); 笔记.py 可评(非 ASCII 路径, 钉 quotepath 面);
        tasks/note.md 记账类; pitfalls/_index.md 落 _index 兜底规则(生成物)。
        ! 可评文件一律 write_bytes 写 LF —— write_text 会按平台翻译成 CRLF, 与 blob(入库归一 LF)
        只差行尾, 正好用来测 --ignore-cr-at-eol(见 test_crlf_only_worktree_noise_does_not_move_hash)。"""
        self._git("init")
        self._git("config", "user.email", "t@example.test")
        self._git("config", "user.name", "t")
        (self.tmp / "app.py").write_bytes(HASH_APP_V1.encode("utf-8"))
        (self.tmp / "笔记.py").write_bytes("第一行\n".encode("utf-8"))
        tasks = self.tmp / "memory-bank" / "tasks"
        tasks.mkdir(parents=True)
        (tasks / "note.md").write_text("记账初版\n", encoding="utf-8")
        pitfalls = self.tmp / "memory-bank" / "pitfalls"
        pitfalls.mkdir()
        (pitfalls / "_index.md").write_text("# 索引\n", encoding="utf-8")
        self._git("add", "-A")
        self._git("commit", "-m", "base")
        return self._git("rev-parse", "HEAD")

    def _hash(self) -> str:
        return self.mod.batch_base_hash(self.tmp, self.base)

    def test_deterministic_and_12_hex(self):
        self.assertEqual(self._hash(), self._hash())
        self.assertRegex(self._hash(), r"^[0-9a-f]{12}$")

    def test_golden_value_pins_normalization_format(self):
        """金值锚定(评审 T2 二轮 minor): 闸门/review.pack/本测试共用 batch_base_hash, 无独立金值时
        规范化格式一变, 三处同步漂移仍全绿, 历史「已申报的 基」全部误红且无处定位 —— 固定 fixture
        (已跟踪改动 + 非 ASCII 路径改动 + 未跟踪可评文件, 全部 write_bytes 写 LF)硬编码期望 12hex。
        金值锁规范化格式: 改任何一颗规范化钉子/整形旗标本用例必红, 须显式换金值才能过。
        """
        (self.tmp / "app.py").write_bytes(b"L1\nl2\n\nl4\n")  # 已跟踪改动(基线是 HASH_APP_V1)
        (self.tmp / "笔记.py").write_bytes("第一行\n改一行\n".encode("utf-8"))  # 非 ASCII 路径进 diff
        (self.tmp / "fresh_mod.py").write_bytes(b"U = 1\n")  # 未跟踪可评
        self.assertEqual(self._hash(), "acddd04d541d")

    def test_bookkeeping_and_generated_changes_do_not_move_hash(self):
        h0 = self._hash()
        note = self.tmp / "memory-bank" / "tasks" / "note.md"
        note.write_text(note.read_text(encoding="utf-8") + "补写记账\n", encoding="utf-8")  # 已跟踪记账类
        index = self.tmp / "memory-bank" / "pitfalls" / "_index.md"
        index.write_text("# 索引\n重排\n", encoding="utf-8")  # 已跟踪生成物(_index 兜底规则)
        (self.tmp / "memory-bank" / "tasks" / "fresh.md").write_text("新记账\n", encoding="utf-8")  # 未跟踪记账类
        self.assertEqual(self._hash(), h0)

    def test_reviewable_tracked_change_moves_hash(self):
        h0 = self._hash()
        (self.tmp / "app.py").write_text("A = 1\nA = 2\n", encoding="utf-8")
        self.assertNotEqual(self._hash(), h0)

    def test_new_untracked_reviewable_file_moves_hash(self):
        h0 = self._hash()
        (self.tmp / "new_mod.py").write_text("B = 1\n", encoding="utf-8")
        h1 = self._hash()
        self.assertNotEqual(h1, h0)
        (self.tmp / "another.py").write_text("C = 1\n", encoding="utf-8")
        self.assertNotEqual(self._hash(), h1)

    def test_untracked_order_does_not_matter(self):
        """两个未跟踪文件创建顺序相反, 哈希必须相同(规范文本按 path 排序, 不依赖目录序)。"""
        (self.tmp / "b_mod.py").write_text("B = 1\n", encoding="utf-8")
        (self.tmp / "a_mod.py").write_text("A = 1\n", encoding="utf-8")
        h_b_first = self._hash()
        (self.tmp / "a_mod.py").unlink()
        (self.tmp / "b_mod.py").unlink()
        (self.tmp / "a_mod.py").write_text("A = 1\n", encoding="utf-8")
        (self.tmp / "b_mod.py").write_text("B = 1\n", encoding="utf-8")
        self.assertEqual(self._hash(), h_b_first)

    def test_rename_diff_expands_to_delete_plus_add(self):
        """工作树改名必须按「删+增」展开进基哈希(--no-renames 口径, 评审二轮 minor)。

        改名与删+增展开的等价树是同一对 tree 对象 —— 纯哈希相等分不出两种表述, 钉的是文本形态
        本身: name-only 列旧+新两个路径(不是只列新路径), diff 文本含旧路径整段删除与新路径整段
        新增、不出现 rename 段。将来丢 --no-renames(name-only 或 diff 任一处)本用例变红。
        """
        h0 = self._hash()
        self._git("mv", "app.py", "renamed_app.py")
        self.assertNotEqual(self._hash(), h0)  # 改名动了可评内容, 哈希必动
        paths = self.mod._reviewable_tracked_paths(self.tmp, self.base, set())
        self.assertEqual(paths, [b"app.py", b"renamed_app.py"])  # 删+增两条路径
        text = self.mod._tracked_diff(self.tmp, self.base, paths)
        self.assertIn(b"-l1\n", text)  # 旧路径整段删除(不是 rename 配对的精简 hunk)
        self.assertIn(b"+l1\n", text)  # 新路径整段新增(同内容搬运)
        self.assertNotIn(b"rename from", text)
        self.assertNotIn(b"similarity index", text)

    def test_crlf_only_worktree_noise_does_not_move_hash(self):
        """工作树与 blob 只差行尾 CR 不算可评改动(评审二轮 major 的衍生面)。

        env 隔离把 core.autocrlf 掐成默认(不归一), CRLF 工作树对 LF blob 会被误报成整文件改动
        —— --ignore-cr-at-eol 在检测与 hunk 两侧压掉: 工作树 CRLF<->LF 互转, 哈希都必须不动。
        """
        h_crlf = self._hash()  # setUp 基线里 笔记.py 的 blob 是 LF
        (self.tmp / "笔记.py").write_bytes("第一行\r\n".encode("utf-8"))  # 工作树转 CRLF: 纯行尾噪音
        self.assertEqual(self._hash(), h_crlf)
        (self.tmp / "笔记.py").write_bytes("第一行\n".encode("utf-8"))  # 转回 LF: 同样不算改动
        self.assertEqual(self._hash(), h_crlf)
        (self.tmp / "笔记.py").write_bytes("第一行\n真内容变了\n".encode("utf-8"))  # 真内容变更照常动哈希
        self.assertNotEqual(self._hash(), h_crlf)

    def test_pathspec_literal_no_glob_duplication(self):
        """pathspec 逐字精确(评审二轮 nit): 文件名里的 [ ] * 不作通配符 —— f[1].txt 只匹配字面名,
        f1.txt 的 diff 段不因 glob 误匹配跨块重复计入(强制小预算分块后, 无 :(literal) 时
        f[1].txt 所在块会把 f1.txt 的段再吐一遍)。"""
        (self.tmp / "f[1].txt").write_bytes(b"bracket\n")
        (self.tmp / "f1.txt").write_bytes(b"plain\n")
        self._git("add", "-A")
        self._git("commit", "-m", "two files")
        base2 = self._git("rev-parse", "HEAD")
        (self.tmp / "f[1].txt").write_bytes(b"bracket changed\n")
        (self.tmp / "f1.txt").write_bytes(b"plain changed\n")
        paths = self.mod._reviewable_tracked_paths(self.tmp, base2, set())
        self.assertEqual(sorted(paths), [b"f1.txt", b"f[1].txt"])
        budget = self.mod.PATHSPEC_CHAR_BUDGET
        self.mod.PATHSPEC_CHAR_BUDGET = 20  # 强制分块: 两个 pathspec 各占一块(glob 重复才可能跨块发生)
        try:
            text = self.mod._tracked_diff(self.tmp, base2, paths)
        finally:
            self.mod.PATHSPEC_CHAR_BUDGET = budget
        self.assertEqual(text.count(b"diff --git"), 2, "glob 误匹配会把同一文件的 diff 段重复计入")
        self.assertIn(b"+bracket changed\n", text)
        self.assertIn(b"+plain changed\n", text)

    def test_hash_stable_under_config_overrides(self):
        """抗配置漂移回归(评审二轮 major): repo 配置(.git/config)逐颗覆写, 基哈希必须不变。

        env 层掐断 system/global, -c 逐键压过 repo —— 漏一颗钉子这里就红。fixture 让每颗钉子
        「漏了就真的会漂」: 两处分离改动(context/interHunk 敏感) + 空行上下文(suppressBlankEmpty
        敏感) + 非 ASCII 路径(quotepath 敏感) + 未跟踪可评文件(excludesFile 敏感) + 排序文件
        (orderFile 敏感) + 属性文件与大文件阈值(attributesFile/bigFileThreshold 敏感)。
        algorithm/indentHeuristic/renames 靠旗标钉本身, 当前无独立回归用例可证其敏感性
        (改名用例整文件删增对算法选择不敏感, 哈希断言用例不覆盖分档)。
        """
        (self.tmp / "app.py").write_bytes("L1\nl2\n\nl4\nl5\nl6\nl7\nl8\nl9\nl10\nL11\nl12\nl13\nl14\n".encode("utf-8"))
        (self.tmp / "笔记.py").write_bytes("第一行\n改过\n".encode("utf-8"))
        (self.tmp / "extra_mod.py").write_bytes(b"U = 1\n")  # 未跟踪可评
        order_path = self.tmp / "diff-order.txt"
        order_path.write_bytes("笔记.py\napp.py\n".encode("utf-8"))  # 逆序: 若被应用会重排 diff 段
        ignore_path = self.tmp / "extra-ignore.txt"
        ignore_path.write_bytes(b"*.py\n")  # 若被应用会隐藏未跟踪 .py
        attr_path = self.tmp / "diff-attr.txt"
        attr_path.write_bytes(b"*.py -diff\n")  # 若被应用会把 app.py 的 hunk 段压成 Binary files 行
        h_stable = self._hash()
        for key, value in (
            ("diff.context", "1"),
            ("diff.mnemonicPrefix", "true"),
            ("diff.srcPrefix", "X/"),
            ("diff.dstPrefix", "Y/"),
            ("color.ui", "always"),
            ("diff.algorithm", "histogram"),
            ("diff.indentHeuristic", "false"),
            ("diff.noprefix", "true"),
            ("diff.interHunkContext", "3"),
            ("diff.suppressBlankEmpty", "true"),
            ("diff.renames", "true"),
            ("diff.orderFile", order_path.as_posix()),
            ("core.quotepath", "true"),
            ("core.excludesFile", ignore_path.as_posix()),
            ("core.attributesFile", attr_path.as_posix()),
            ("core.bigFileThreshold", "1"),
            ("diff.external", "echo hijacked"),
        ):
            self._git("config", key, value)
            try:
                self.assertEqual(self._hash(), h_stable, f"repo 配置 {key}={value} 漂移了基哈希(漏钉子)")
            finally:
                self._git("config", "--unset", key)

    def test_pack_prints_hash_from_shared_impl(self):
        """pack 的「基哈希:」行必须与共享实现同值(输出行不做第二套计算)。"""
        (self.tmp / "app.py").write_text("A = 1\nA = 2\n", encoding="utf-8")
        proc = _run_script("pack", "--base", self.base, "--root", str(self.tmp))
        self.assertEqual(proc.returncode, 0, proc.stderr)
        line = _line_of(proc.stdout, "基哈希: ")
        self.assertRegex(line, r"^基哈希: [0-9a-f]{12}$")
        self.assertEqual(line, f"基哈希: {self._hash()}")

    def test_generated_paths_prefers_gen_all_listing(self):
        """gen_all.py --list 在盘时用它的权威清单, 并把反斜杠归一成 /。"""
        script_dir = self.tmp / ".agents" / "skills" / "memory-bank" / "scripts"
        script_dir.mkdir(parents=True)
        (script_dir / "gen_all.py"
        ).write_text("print('memory-bank/reports/_index.md')\nprint('auto-qb-data\\\\state.json')\n", encoding="utf-8")
        self.assertEqual(
            self.mod.generated_paths(self.tmp), {"memory-bank/reports/_index.md", "auto-qb-data/state.json"}
        )


TRACE_SCRIPT = Path(__file__).with_name("check_review_trace.py")


class SnapshotTest(unittest.TestCase):
    """修复循环增量快照(review_snapshot.py, 计划 26-11-29-0135)。

    fixture 用 with_gate=False(无红线清单)隔离增量判据 —— 默认 fixture 的 config.yml 是红线,
    会让「自查通道: 允许」路径永远不可达; 红线否决单独一例。
    钉面: 首轮无上轮快照 -> 不适用; 修复增量按首轮评审树累计(单调, 补小行洗不白大修);
    超 30 行/批级敏感面 -> 关闭; 缓存损坏 fail-closed 且本批基线永久失效到换锚点; 换锚点回首轮;
    缓存不计入评审内容。
    """
    def setUp(self):
        self._tmpdir = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmpdir.name)
        self.base = _make_repo(self.tmp, with_gate=False, sensitive=False)

    def tearDown(self):
        self._tmpdir.cleanup()

    def _pack(self) -> str:
        proc = _run_script("pack", "--base", self.base, "--root", str(self.tmp))
        self.assertEqual(proc.returncode, 0, proc.stderr)
        return proc.stdout

    def _snapshot(self) -> dict:
        path = self.tmp / ".review-cache" / "snapshot.json"
        self.assertTrue(path.exists(), "pack 未落增量快照缓存")
        return json.loads(path.read_text(encoding="utf-8"))

    def test_first_pack_has_no_increment(self):
        line = _line_of(self._pack(), "增量:")
        self.assertIn("首轮", line)
        self.assertIn("自查通道: 不适用", line)
        entries = self._snapshot()["entries"]
        self.assertEqual(len(entries), 1)
        self.assertEqual(entries[0]["anchor"], self.base)
        self.assertIsNone(entries[0]["increment"])
        self.assertTrue(entries[0]["first_round"])
        self.assertRegex(entries[0]["tree"], r"^[0-9a-f]{40}$")

    def test_snapshot_tree_excludes_review_cache_dir(self):
        """快照树不得含 .review-cache/(机件目录): 取缓存已落盘那一轮的树跑 ls-tree 验负例 ——
        否则缓存自身随内容漂移会污染基线比较。"""
        self._pack()
        self._pack()  # 第二轮时缓存文件确已在工作树里, 负例才有意义
        tree = self._snapshot()["entries"][1]["tree"]
        self.assertTrue((self.tmp / ".review-cache" / "snapshot.json").exists())
        proc = subprocess.run(
            ["git", "ls-tree", "-r", "--name-only", tree],
            cwd=self.tmp,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        paths = proc.stdout.splitlines()
        self.assertIn("app.py", paths)  # 树非空, 空树上的「无前缀」是假绿
        self.assertEqual([p for p in paths if p.startswith(".review-cache/")], [])

    def test_second_pack_computes_fix_increment(self):
        first = self._pack()
        self.assertIn("评审规模: 12 行", _line_of(first, "评审规模:"))  # 无敏感 fixture 金值(敏感版是 15)
        # 修复轮: app.py 追加 1 行(未跟踪文件不变) -> 增量 1 行, 自查通道允许
        (self.tmp / "app.py").write_text(APP_V1 + "line four\nline five\nextra six\n", encoding="utf-8")
        out = self._pack()
        line = _line_of(out, "增量:")
        self.assertIn("增量: 1 行", line)
        self.assertIn("自查通道: 允许", line)
        entries = self._snapshot()["entries"]
        self.assertIsNone(entries[0]["increment"])  # 首轮无增量
        self.assertEqual(entries[1]["increment"], 1)
        self.assertEqual(entries[1]["sensitive"], [])
        self.assertFalse(entries[1]["first_round"])
        # 快照缓存自身不计入评审内容(.review-cache/ 在排除面): 12 + 1, 不是 12 + 缓存行数
        self.assertIn("评审规模: 13 行", _line_of(out, "评审规模:"))

    def test_over_limit_disables_selfcheck(self):
        self._pack()
        extra = "".join(f"extra line {i}\n" for i in range(40))
        (self.tmp / "app.py").write_text(APP_V1 + "line four\nline five\n" + extra, encoding="utf-8")
        line = _line_of(self._pack(), "增量:")
        self.assertIn("增量: 40 行", line)
        self.assertIn("自查通道: 关闭", line)
        self.assertIn("超 30 行", line)

    def test_threshold_boundary_allows_30_blocks_31(self):
        """阈值边界(D2「≤30 允许」): 恰好 30 行放行, 31 行关闭 —— 边界差一行不能模糊。"""
        self._pack()
        head = APP_V1 + "line four\nline five\n"
        (self.tmp / "app.py").write_text(head + "".join(f"fix line {i}\n" for i in range(30)), encoding="utf-8")
        line = _line_of(self._pack(), "增量:")
        self.assertIn("增量: 30 行", line)
        self.assertIn("自查通道: 允许", line)
        (self.tmp / "app.py").write_text(head + "".join(f"fix line {i}\n" for i in range(31)), encoding="utf-8")
        line = _line_of(self._pack(), "增量:")
        self.assertIn("增量: 31 行", line)
        self.assertIn("自查通道: 关闭", line)
        self.assertIn("超 30 行", line)

    def test_sensitive_batch_disables_selfcheck(self):
        """批级敏感面(本批新增 password 行)一票否决自查通道 —— 增量再小也关闭(计划 D8)。"""
        self._pack()
        (self.tmp / "app.py").write_text(APP_V1 + "line four\nline five\npassword = 'x'\n", encoding="utf-8")
        line = _line_of(self._pack(), "增量:")
        self.assertIn("自查通道: 关闭", line)
        self.assertIn("本批触安全敏感面", line)
        self.assertIn("app.py", line)

    def test_repeated_pack_does_not_reset_baseline(self):
        """评审 blocker 钉面: 增量按「首轮评审树」累计 —— 已判关闭的大额修复再跑 pack 仍是 40 行,
        补 1 行再跑仍是 41 行累计(洗不成「增量 1 -> 允许」)。"""
        self._pack()
        extra = "".join(f"extra line {i}\n" for i in range(40))
        (self.tmp / "app.py").write_text(APP_V1 + "line four\nline five\n" + extra, encoding="utf-8")
        first = _line_of(self._pack(), "增量:")
        self.assertIn("增量: 40 行", first)
        self.assertIn("关闭", first)
        second = _line_of(self._pack(), "增量:")
        self.assertIn("增量: 40 行", second)  # 累计基线不变, 不是 0
        self.assertIn("关闭", second)
        (self.tmp / "app.py").write_text(APP_V1 + "line four\nline five\n" + extra + "one more\n", encoding="utf-8")
        third = _line_of(self._pack(), "增量:")
        self.assertIn("增量: 41 行", third)  # 单调累计, 补 1 行不会把大修洗小
        self.assertIn("关闭", third)

    def test_repeated_pack_without_changes_reports_zero_increment(self):
        """首次 pack 之后树未变: 增量 0(累计口径), 不是「首轮」—— 0 行自查是诚实的空闭合。"""
        self._pack()
        out = self._pack()
        line = _line_of(out, "增量:")
        self.assertIn("增量: 0 行", line)
        self.assertIn("允许", line)

    def test_corrupt_cache_fails_closed(self):
        """缓存损坏 ≠ 首批: 不得退化成「不适用」; 损坏重建也不得把当前树立成基线(否则写坏缓存
        -> 重跑 -> 增量 0 允许, 与洗基线同型) —— 本批自查通道保持关闭, 直到换锚点。"""
        self._pack()
        (self.tmp / ".review-cache" / "snapshot.json").write_text("{broken", encoding="utf-8")
        line = _line_of(self._pack(), "增量:")
        self.assertIn("缓存损坏", line)
        self.assertIn("关闭", line)
        again = _line_of(self._pack(), "增量:")
        self.assertNotIn("缓存损坏", again)  # 损坏标志不粘滞(记录层面)
        self.assertIn("不可用", again)  # 但基线未被重建 -> 仍关闭, 洗不成 0
        self.assertIn("关闭", again)
        third = _line_of(self._pack(), "增量:")
        self.assertIn("不可用", third)  # 健康重建也不重新立基线: 本批失效到换锚点
        self.assertIn("关闭", third)

        # 换锚点(新批次)后腐蚀历史不再牵连: 新批次自身按首轮处理, 不继承失效基线
        def git(*args: str) -> str:
            proc = subprocess.run(
                ["git", *args], cwd=self.tmp, capture_output=True, text=True, encoding="utf-8", errors="replace"
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            return proc.stdout.strip()

        (self.tmp / "app.py").write_text(APP_V1 + "line four\nline five\nA = 1\n", encoding="utf-8")
        # commit -a 只带已跟踪改动: 未跟踪的 .review-cache/ 不进提交(新批次基线仍由 pack 首轮现拍)
        git("commit", "-a", "-m", "batch two\n\nReview: x · 1 行 · blocker 0 · 修 0 · 入池 0 · 检 0/0 · 基 deadbeefcafe")
        new_anchor = git("rev-parse", "HEAD")
        self.assertNotEqual(new_anchor, self.base)
        (self.tmp / "app.py").write_text(APP_V1 + "line four\nline five\nA = 1\nB = 2\n", encoding="utf-8")
        proc = _run_script("pack", "--root", str(self.tmp))  # 缺省自动锚点 = 新 trailer 提交
        self.assertEqual(proc.returncode, 0, proc.stderr)
        new_line = _line_of(proc.stdout, "增量:")
        self.assertIn("首轮", new_line)
        self.assertIn("不适用", new_line)
        entry = next(e for e in self._snapshot()["entries"] if e.get("anchor") == new_anchor)
        self.assertTrue(entry["first_round"])
        self.assertFalse(entry["baseline_invalid"])

    def test_new_anchor_starts_first_round(self):
        """换锚点(新批次)后没有上轮快照 -> 首轮: 自查通道不适用。"""
        self._pack()

        def git(*args: str) -> None:
            subprocess.run(["git", *args], cwd=self.tmp, check=True, capture_output=True)

        (self.tmp / "app.py").write_text(APP_V1 + "line four\nline five\nA = 1\n", encoding="utf-8")
        git("add", "-A")
        git("commit", "-m", "batch one\n\nReview: x · 1 行 · blocker 0 · 修 0 · 入池 0 · 检 0/0 · 基 deadbeefcafe")
        (self.tmp / "app.py").write_text(APP_V1 + "line four\nline five\nA = 1\nB = 2\n", encoding="utf-8")
        proc = _run_script("pack", "--root", str(self.tmp))  # 缺省自动锚点 = 带 trailer 的新提交
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("首轮", _line_of(proc.stdout, "增量:"))

    def test_red_line_batch_disables_selfcheck(self):
        """批级红线(默认 fixture 的 config.yml)一票否决自查通道 —— 与敏感面同权(修复轮才判)。"""
        other = self.tmp / "red_repo"
        other.mkdir()
        base = _make_repo(other, sensitive=False)  # with_gate=True: 红线清单在场
        first = _run_script("pack", "--base", base, "--root", str(other))
        self.assertEqual(first.returncode, 0, first.stderr)
        self.assertIn("不适用", _line_of(first.stdout, "增量:"))  # 首轮无自查可言
        (other / "app.py").write_text(APP_V1 + "line four\nline five\nA = 1\n", encoding="utf-8")
        proc = _run_script("pack", "--base", base, "--root", str(other))
        self.assertEqual(proc.returncode, 0, proc.stderr)
        line = _line_of(proc.stdout, "增量:")
        self.assertIn("自查通道: 关闭", line)
        self.assertIn("本批触红线", line)
        self.assertIn("config.yml", line)

    def test_failed_capture_entry_does_not_poison_chain(self):
        """中间轮快照捕获失败(tree=null)不得毒化增量链: 基线取首条有效树, 同树增量为 0。"""
        self._pack()
        data = self._snapshot()
        data["entries"].append(
            {
                "anchor": self.base,
                "base_hash": "poison",
                "tree": None,
                "increment": None,
                "first_round": False,
                "corrupt": False,
                "sensitive": [],
                "red": [],
            }
        )
        (self.tmp / ".review-cache" / "snapshot.json").write_text(json.dumps(data), encoding="utf-8")
        out = self._pack()  # 树未变 -> 基线仍取首条有效树, 增量 0
        self.assertIn("增量: 0 行", _line_of(out, "增量:"))

    def test_broken_baseline_tree_makes_increment_unavailable(self):
        """真实不可判定(非手工 tree=None): 基线树指向不存在的对象 -> git diff 失败 -> 增量 None,
        走「快照捕获失败或上轮快照缺失」分支并关闭自查(不让损坏基线洗成增量 0 -> 允许)。"""
        self._pack()
        data = self._snapshot()
        data["entries"][0]["tree"] = "0" * 40  # 全 0 对象必不存在: numstat 直接 fatal
        (self.tmp / ".review-cache" / "snapshot.json").write_text(json.dumps(data), encoding="utf-8")
        out = self._pack()
        line = _line_of(out, "增量:")
        self.assertIn("不可用", line)
        self.assertIn("快照捕获失败或上轮快照缺失", line)  # 钉住 diff 失败分支, 不是 corrupt/baseline_invalid
        self.assertIn("自查通道: 关闭", line)
        self.assertNotIn("缓存损坏", line)
        entry = self._snapshot()["entries"][-1]
        self.assertIsNone(entry["increment"])
        self.assertFalse(entry["corrupt"])
        self.assertFalse(entry["baseline_invalid"])

    def test_increment_ignores_bookkeeping_and_generated(self):
        """记账类/生成物在修复轮的补写不产生增量(与闸门行数同源过滤), 自查通道不受噪声影响。"""
        self._pack()
        tasks = self.tmp / "memory-bank" / "tasks"
        tasks.mkdir(parents=True)
        (tasks / "t.md").write_text("l1\nl2\nl3\nl4\nl5\n", encoding="utf-8")
        line = _line_of(self._pack(), "增量:")
        self.assertIn("增量: 0 行", line)
        self.assertIn("自查通道: 允许", line)

    def test_increment_ignores_generated_paths_from_gen_list(self):
        """生成物清单面(generated_paths = gen_all.py --list)在修复轮补写不产生增量。

        该名不以 `_index` 开头, 只能靠 gen 集合命中 —— 覆盖 `path in gen` 分支(`_is_generated` 的
        `_index` 兜底规则不参与); fixture 无该脚本时 generated_paths 为空集, 这里现场落一个。
        """
        gen_dir = self.tmp / ".agents" / "skills" / "memory-bank" / "scripts"
        gen_dir.mkdir(parents=True)
        (gen_dir / "gen_all.py").write_text('print("memory-bank/reports/summary.md")\n', encoding="utf-8")
        self._pack()  # 生成脚本本身进首轮快照树, 之后不再动
        report = self.tmp / "memory-bank" / "reports" / "summary.md"
        report.parent.mkdir(parents=True)
        report.write_text("r1\nr2\nr3\nr4\nr5\n", encoding="utf-8")
        line = _line_of(self._pack(), "增量:")
        self.assertIn("增量: 0 行", line)
        self.assertIn("自查通道: 允许", line)

    def test_gitignore_layer_keeps_cache_out_of_review_surface(self):
        """`.gitignore` 排除层(git 的 `--exclude-standard`): 缓存既不进评审规模/未跟踪面,
        `git status --porcelain` 也不见缓存条目(无 .gitignore 的 clone 由代码兜住, 这层同样须成立)。

        `.review-cache/` 另有两层代码兜底(BOOKKEEPING_PREFIXES + SNAPSHOT_CACHE_PREFIX), 单看它
        这层不可观测 —— 故另落**代码不做特殊处理**的中性被忽略路径 `ignored-dir/x.py` 钉住 git 忽略
        本身: 它进不了规模/清单只能归因于 git, `--exclude-standard` 缺失时规模数字当场 +7 行。
        """
        (self.tmp / ".gitignore").write_text("/.review-cache/\n/ignored-dir/\n", encoding="utf-8")
        before = _line_of(self._pack(), "评审规模:")  # 被忽略文件落盘前的口径基准
        self.assertTrue((self.tmp / ".review-cache" / "snapshot.json").exists())
        ignored_dir = self.tmp / "ignored-dir"
        ignored_dir.mkdir()
        (ignored_dir / "x.py").write_text("".join(f"x{i}\n" for i in range(7)), encoding="utf-8")
        out = self._pack()
        # 中性被忽略文件: 7 行不入评审规模(数字须与落盘前一字不差), 也不进文件清单/未跟踪面
        self.assertEqual(before, _line_of(out, "评审规模:"))
        self.assertNotIn("ignored-dir", out)
        check = subprocess.run(
            ["git", "check-ignore", "ignored-dir/x.py"],
            cwd=self.tmp,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        self.assertEqual(check.returncode, 0, check.stdout + check.stderr)  # 辅证: git 确实忽略它
        self.assertIn("ignored-dir/x.py", check.stdout)
        # 缓存自身: 三层排除的并集仍须成立(规模不变 + 输出/status 无缓存条目)
        self.assertEqual(before, _line_of(out, "评审规模:"))
        self.assertNotIn(".review-cache", out)
        status = subprocess.run(
            ["git", "status", "--porcelain"],
            cwd=self.tmp,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        self.assertEqual(status.returncode, 0, status.stderr)
        self.assertNotIn(".review-cache", status.stdout)
        self.assertIn("增量: 0 行", _line_of(out, "增量:"))
        self.assertIn("自查通道: 允许", _line_of(out, "增量:"))


def _load_trace():
    spec = importlib.util.spec_from_file_location("check_review_trace", TRACE_SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _run_trace(root: Path, msg_file: Path | None = None) -> subprocess.CompletedProcess:
    args = [sys.executable, str(TRACE_SCRIPT), "--root", str(root)]
    if msg_file is not None:
        args += ["--message-file", str(msg_file)]
    # !剥掉消息文件 env(POST_MARKER 同款陷阱的 env 变量版): 闸门在 commit.py 里跑 pytest 时
    # 子进程会继承 COMMIT_FLOW_MSG_FILE, 嵌套的 trace 探针误读真实提交消息 → 「按 HEAD 判」
    # 提示与消息来源断言全歪(2026-11-08 pkg.scoped 实测)。探针的消息来源必须只由参数决定。
    env = {k: v for k, v in os.environ.items() if k != "COMMIT_FLOW_MSG_FILE"}
    return subprocess.run(args, capture_output=True, text=True, encoding="utf-8", errors="replace", env=env)


class TraceDecideTest(unittest.TestCase):
    """评审留痕的纯判定面 —— 判据顺序即优先级(见 check_review_trace 模块头)。

    计划 26-11-08-1240 D8/D9 后的口径: 50 行下限退役(可评行数 >0 一律要 trailer)、Review-Skip 恒红、
    trailer 增 `· 基 <12hex>`(必填)与 `· 轮 R`(缺省 1)。base_hash 直调不传 = 跳过基哈希比对(生产面
    main 恒在有 trailer 时传入; 比对逻辑本身由本类 mismatch/match 两例 + TraceGateTest 端到端钉住)。
    """
    @classmethod
    def setUpClass(cls):
        cls.mod = _load_trace()

    def _decide(self, count: int, msg: str, sensitive=(), base_hash: str | None = None, selfcheck: dict | None = None):
        return self.mod.decide(count, list(sensitive), msg, base_hash=base_hash, selfcheck=selfcheck)

    def test_no_pending_change_passes(self):
        self.assertTrue(self._decide(0, "")[0])

    def test_reviewable_lines_without_trailer_fail_at_any_size(self):
        """D9: 50 行下限退役 —— 可评行数 >0 即须 trailer, 1 行/12 行/49 行/50 行/800 行一律拦。"""
        for count in (1, 12, 49, 50, 800):
            ok, why = self._decide(count, "改了点东西\n")
            self.assertFalse(ok, f"{count} 行无 trailer 应判红")
            self.assertIn("未留痕", why)

    def test_trailer_matching_lines_passes(self):
        ok, _ = self._decide(120, "Review: S3 增量 · 120 行 · blocker 0 · 修 3 · 入池 1 · 检 4/4 · 基 a1b2c3d4e5f6\n")
        self.assertTrue(ok)

    def test_trailer_line_mismatch_fails(self):
        ok, why = self._decide(120, "Review: S3 · 100 行 · blocker 0 · 修 3 · 入池 1 · 基 a1b2c3d4e5f6\n")
        self.assertFalse(ok)
        self.assertIn("≠ 实算 120 行", why)

    def test_trailer_missing_fields_fails(self):
        ok, why = self._decide(120, "Review: S3 · 120 行 · blocker 0\n")
        self.assertFalse(ok)
        self.assertIn("缺字段", why)

    def test_trailer_without_line_count_fails(self):
        ok, why = self._decide(120, "Review: S3 · blocker 0 · 修 3 · 入池 1 · 基 a1b2c3d4e5f6\n")
        self.assertFalse(ok)
        self.assertIn("缺 `<N> 行`", why)

    def test_oversize_needs_split_or_facet(self):
        """>400 行只认 `· 派发 ≥ 2`(计划 26-11-07-0441 D1); `· 分面` 降级为信息字段, 不再放行超限(D8)。"""
        base = "Review: S3 · 800 行 · blocker 0 · 修 3 · 入池 0 · 检 3/3 · 基 a1b2c3d4e5f6"
        ok, why = self._decide(800, base)
        self.assertFalse(ok)
        self.assertIn("拆批", why)
        self.assertIn("派发 ≥ 2", why)  # 失败行给出可操作判据
        self.assertIn("检 ?/?", why)  # 尾附可粘贴整行骨架
        self.assertFalse(self._decide(800, base + " · 分面")[0])  # 带分面无派发仍判红
        self.assertTrue(self._decide(800, base + " · 派发 2")[0])  # 派发 ≥ 2 放行
        self.assertTrue(self._decide(800, base + " · 派发 2 · 分面 · 齐平 a7fb3db7")[0])  # 信息字段并存不碍解析

    # ---- 判定矩阵(计划 26-11-07-0441 §04, 编号照抄; trailer 均含必填的 `· 基`) ----

    def test_matrix01_oversize_facet_without_dispatch_red(self):
        """(1) 带 `· 分面` 无 `· 派发`、带 检 3/3, count=800 → 红(D1: 分面不再是超限通路)。"""
        ok, why = self._decide(800, "Review: S3 · 800 行 · blocker 0 · 修 3 · 入池 0 · 检 3/3 · 基 a1b2c3d4e5f6 · 分面\n")
        self.assertFalse(ok)
        self.assertIn("派发 ≥ 2", why)

    def test_matrix02_oversize_dispatch2_without_facet_passes(self):
        """(2) 带 `· 派发 2` 无 `· 分面`、带 检 3/3, count=800 → 过。"""
        ok, _ = self._decide(800, "Review: S3 · 800 行 · blocker 0 · 修 3 · 入池 0 · 检 3/3 · 基 a1b2c3d4e5f6 · 派发 2\n")
        self.assertTrue(ok)

    def test_matrix03_oversize_dispatch1_red_with_skeleton(self):
        """(3) `派发 1`(或两者皆无), count=800 → 红, 失败行含「派发 ≥ 2」与可粘贴骨架。"""
        ok, why = self._decide(800, "Review: S3 · 800 行 · blocker 0 · 修 3 · 入池 0 · 检 3/3 · 基 a1b2c3d4e5f6 · 派发 1\n")
        self.assertFalse(ok)
        self.assertIn("派发 ≥ 2", why)
        self.assertIn("检 ?/?", why)  # 可粘贴骨架在失败行尾
        self.assertIn("派发 ?", why)
        ok, why = self._decide(800, "Review: S3 · 800 行 · blocker 0 · 修 3 · 入池 0 · 检 3/3 · 基 a1b2c3d4e5f6\n")  # 两者皆无
        self.assertFalse(ok)
        self.assertIn("派发 ≥ 2", why)

    def test_matrix04_missing_check_red_under_ceiling(self):
        """(4) count=120 无 `检` → 红(≤400 也要报校验)。"""
        ok, why = self._decide(120, "Review: S3 · 120 行 · blocker 0 · 修 3 · 入池 1 · 基 a1b2c3d4e5f6\n")
        self.assertFalse(ok)
        self.assertIn("缺字段", why)
        self.assertIn("检", why)

    def test_matrix05_check_p_gt_t_red(self):
        """(5) `检 3/2` → 红(P > T)。"""
        ok, why = self._decide(120, "Review: S3 · 120 行 · blocker 0 · 修 0 · 入池 0 · 检 3/2 · 基 a1b2c3d4e5f6\n")
        self.assertFalse(ok)
        self.assertIn("检 3/2", why)
        self.assertIn("T(送检数)", why)

    def test_matrix06_check_p_below_fix_pool_red(self):
        """(6) 修 5 · 入池 2 · 检 6/6 → 红(P < 修+入池)。"""
        ok, why = self._decide(120, "Review: S3 · 120 行 · blocker 0 · 修 5 · 入池 2 · 检 6/6 · 基 a1b2c3d4e5f6\n")
        self.assertFalse(ok)
        self.assertIn("6 < 修 5 + 入池 2 = 7", why)

    def test_matrix07_refuted_entries_dont_count_red(self):
        """(7) 修 5 · 入池 2 · 检 6/12(6 过 6 弃) → 红, 弃掉的条目不计入下界。"""
        ok, why = self._decide(120, "Review: S3 · 120 行 · blocker 0 · 修 5 · 入池 2 · 检 6/12 · 基 a1b2c3d4e5f6\n")
        self.assertFalse(ok)
        self.assertIn("不进这两个数", why)  # 失败行讲清口径: 修/入池 只数过检且未被 REFUTE 的发现

    def test_matrix08_consistent_numbers_with_dispatch_passes(self):
        """(8) 修 5 · 入池 2 · 检 8/9 · 派发 2, count=120 → 过。"""
        ok, _ = self._decide(120, "Review: S3 · 120 行 · blocker 1 · 修 5 · 入池 2 · 检 8/9 · 基 a1b2c3d4e5f6 · 派发 2\n")
        self.assertTrue(ok)

    def test_matrix09_all_clean_batch_passes(self):
        """(9) 检 0/0 · 修 0 · 入池 0(全干净批) → 过(D6: 0≤P≤T 且 0≥0+0)。"""
        ok, _ = self._decide(120, "Review: S3 · 120 行 · blocker 0 · 修 0 · 入池 0 · 检 0/0 · 基 a1b2c3d4e5f6\n")
        self.assertTrue(ok)

    def test_matrix10_skeleton_paste_red(self):
        """(10) 骨架直贴(`?` 未替换) → 红 —— 每个 `?` 位都不匹配数字/hash 形状, 失败方向安全。"""
        ok, why = self._decide(120, "Review: <范围> · 120 行 · blocker ? · 修 ? · 入池 ? · 检 ?/? · 基 ? · 派发 ?\n")
        self.assertFalse(ok)
        self.assertIn("缺字段", why)
        half = "Review: S3 · 120 行 · blocker 0 · 修 0 · 入池 0 · 检 ?/? · 基 a1b2c3d4e5f6 · 派发 2\n"
        ok, why = self._decide(120, half)  # 只留 `检 ?/?`: 形状校验拦住
        self.assertFalse(ok)
        self.assertIn("检(形状不对", why)
        half = "Review: S3 · 120 行 · blocker 0 · 修 0 · 入池 0 · 检 0/0 · 基 a1b2c3d4e5f6 · 派发 ?\n"
        ok, why = self._decide(120, half)  # 只留 `派发 ?`: 形状校验拦住
        self.assertFalse(ok)
        self.assertIn("派发", why)
        self.assertIn("形状不对", why)
        half = "Review: S3 · 120 行 · blocker 0 · 修 0 · 入池 0 · 检 0/0 · 基 ? · 派发 2\n"
        ok, why = self._decide(120, half)  # 只留 `基 ?`: 形状校验拦住
        self.assertFalse(ok)
        self.assertIn("基(形状不对", why)

    def test_matrix11_oversize_dispatch_without_facet_word_passes(self):
        """(11) 检 2/2 · 派发 2(无分面字样), count=800 → 过(无分面字样的正常超限批)。"""
        ok, _ = self._decide(800, "Review: S3 · 800 行 · blocker 0 · 修 1 · 入池 1 · 检 2/2 · 基 a1b2c3d4e5f6 · 派发 2\n")
        self.assertTrue(ok)

    def test_prose_review_mention_on_small_batch_now_blocks(self):
        """D9: 下限豁免退役 —— 正文里随手一句「Review: 见报告」被当 trailer 校验, 缺行数声明照拦。"""
        ok, why = self._decide(5, "动机: 小改\n\nReview: 见报告\n")
        self.assertFalse(ok)
        self.assertIn("缺 `<N> 行`", why)

    def test_review_skip_retired_always_red(self):
        """D8: 新提交写 Review-Skip 一律判红, 理由长短不再看(历史 trailer 只在锚点 walk 识别)。"""
        ok, why = self._decide(120, "Review-Skip: 改\n")
        self.assertFalse(ok)
        self.assertIn("豁免已退役", why)
        ok, why = self._decide(120, "Review-Skip: 只改了一处文档措辞, 无行为变化, 风险为零, 无需评审\n")
        self.assertFalse(ok)  # 理由再充分也红
        self.assertIn("豁免已退役", why)
        self.assertIn("Review:", why)  # 失败行给出路: 写 Review: 走正常评审

    def test_sensitive_small_change_still_needs_review(self):
        ok, why = self._decide(12, "", sensitive=["src/auto_qb/auth_token.py"])
        self.assertFalse(ok)
        self.assertIn("安全敏感面", why)

    def test_zero_lines_with_sensitive_still_blocks(self):
        """敏感面命中不论行数都要评: 0 行(如二进制敏感文件)也不能静默放行。"""
        ok, why = self._decide(0, "", sensitive=["auto-qb-data/state.json"])
        self.assertFalse(ok)
        self.assertIn("安全敏感面", why)

    def test_sensitive_with_valid_trailer_passes(self):
        """敏感面强制的是「必须评」而非「必红」: 有效 trailer = 已评, 放行(下限退役后旧短路随之失效)。"""
        ok, _ = self._decide(
            12,
            "Review: auth · 12 行 · blocker 0 · 修 0 · 入池 0 · 检 0/0 · 基 a1b2c3d4e5f6\n",
            sensitive=["src/auto_qb/auth_token.py"],
        )
        self.assertTrue(ok)

    # ---- 0 行批 x trailer(issue 26-11-08-1701, 方案 A: 短路仅对无 trailer 批生效) ----

    def test_zero_lines_without_trailer_still_silent(self):
        """0 行纯二进制/记账批无 trailer → 静默放行(既有行为保留, 方案 A 有意不通剿这条通路)。"""
        ok, why = self._decide(0, "纯二进制替换, 忘了也有意不写 trailer\n")
        self.assertTrue(ok)
        self.assertIn("0 行", why)

    def test_zero_lines_with_trailer_walks_full_chain(self):
        """0 行批带 `Review:` trailer → 不短路, 照走全链: 缺字段红 / 基不一致红 / 齐全+基一致过。"""
        ok, why = self._decide(0, "Review: 二进制批 · 0 行 · blocker 0 · 修 0\n")
        self.assertFalse(ok)
        self.assertIn("缺字段", why)
        ok, why = self._decide(
            0,
            "Review: 二进制批 · 0 行 · blocker 0 · 修 0 · 入池 0 · 检 0/0 · 基 a1b2c3d4e5f6\n",
            base_hash="0123abcd4567",
        )
        self.assertFalse(ok)
        self.assertIn("重跑", why)
        self.assertIn("复评", why)
        ok, _ = self._decide(
            0,
            "Review: 二进制批 · 0 行 · blocker 0 · 修 0 · 入池 0 · 检 0/0 · 基 a1b2c3d4e5f6\n",
            base_hash="a1b2c3d4e5f6",
        )
        self.assertTrue(ok)

    def test_review_wins_over_skip(self):
        msg = "Review: S3 · 120 行 · blocker 0 · 修 1 · 入池 0 · 检 1/1 · 基 a1b2c3d4e5f6\nReview-Skip: 随便写写\n"
        self.assertTrue(self._decide(120, msg)[0])  # 有真 trailer 时按 trailer 校验, 不被 skip 短路

    # ---- `· 基 <hash>` 机检(计划 26-11-08-1240 D6) ----

    def test_missing_base_field_red(self):
        """`· 基` 必填: 缺了判红(其余字段齐全也不放行)。"""
        ok, why = self._decide(120, "Review: S3 · 120 行 · blocker 0 · 修 0 · 入池 0 · 检 0/0\n")
        self.assertFalse(ok)
        self.assertIn("缺字段", why)
        self.assertIn("基", why)

    def test_base_hash_shape_red(self):
        """`· 基` 值必须 12 位小写 hex: 非 hex / 不足 / 超长(负向 lookahead)都落形状红。"""
        for bad in ("基 xyz", "基 a1b2c3d4e5f", "基 a1b2c3d4e5f60", "基 A1B2C3D4E5F6"):
            ok, why = self._decide(120, f"Review: S3 · 120 行 · blocker 0 · 修 0 · 入池 0 · 检 0/0 · {bad}\n")
            self.assertFalse(ok, bad)
            self.assertIn("基(形状不对", why)

    def test_base_hash_mismatch_red_with_rerun_hint(self):
        """申报的 基 与闸门重算值不一致 → 红, 失败行给出路(重跑 pack 取新基 + 补一轮复评)。"""
        ok, why = self._decide(
            120,
            "Review: S3 · 120 行 · blocker 0 · 修 0 · 入池 0 · 检 0/0 · 基 a1b2c3d4e5f6\n",
            base_hash="0123abcd4567",
        )
        self.assertFalse(ok)
        self.assertIn("a1b2c3d4e5f6", why)
        self.assertIn("0123abcd4567", why)
        self.assertIn("重跑", why)
        self.assertIn("复评", why)

    def test_base_hash_match_passes(self):
        """申报的 基 与闸门重算值一致 → 放行(比对走 main 传入的重算值, 这里同源注入)。"""
        ok, _ = self._decide(
            120,
            "Review: S3 · 120 行 · blocker 0 · 修 0 · 入池 0 · 检 0/0 · 基 a1b2c3d4e5f6\n",
            base_hash="a1b2c3d4e5f6",
        )
        self.assertTrue(ok)

    # ---- `· 轮 R` 字段(计划 26-11-08-1240 D7) ----

    def test_round_field_optional_defaults_and_shape(self):
        """`· 轮` 可缺省(缺省 1); 出现时必须整数 ≥ 1 —— 轮 0 / 非数字 / 骨架 `轮 ?` 都判红。"""
        base = "Review: S3 · 120 行 · blocker 0 · 修 0 · 入池 0 · 检 0/0 · 基 a1b2c3d4e5f6"
        self.assertTrue(self._decide(120, base)[0])  # 缺省 = 1
        self.assertTrue(self._decide(120, base + " · 轮 1\n")[0])
        self.assertTrue(self._decide(120, base + " · 轮 3\n")[0])  # 修复轮数, 与派发无关
        ok, why = self._decide(120, base + " · 轮 0\n")
        self.assertFalse(ok)
        self.assertIn("轮", why)
        for bad in ("轮 x", "轮 ?"):
            ok, why = self._decide(120, base + f" · {bad}\n")
            self.assertFalse(ok, bad)
            self.assertIn("形状不对", why)

    def test_round_and_dispatch_coexist_passes(self):
        """`· 轮` 与 `· 派发` 同现且值均合法 -> 放行(形状组合: 轮=修复轮数与派发=首轮派遣正交, D7/F4)。"""
        ok, _ = self._decide(800, "Review: S3 · 800 行 · blocker 0 · 修 1 · 入池 1 · 检 2/2 · 基 a1b2c3d4e5f6 · 派发 2 · 轮 2\n")
        self.assertTrue(ok)

    # ---- `· 自查 <N> 行` 机检(计划 26-11-29-0135 D2/D8) ----
    # record = review_snapshot 本批末条快照(pack 现算事实); 直调 decide 注入, 顺序与模块头「自查判据」同。

    SC_BASE = "Review: S3 · 120 行 · blocker 0 · 修 1 · 入池 0 · 检 1/1 · 基 a1b2c3d4e5f6"

    def _rec(self, **kw) -> dict:
        rec = {
            "anchor": "a" * 40,
            "base_hash": "a1b2c3d4e5f6",
            "tree": "b" * 40,
            "increment": 12,
            "first_round": False,
            "corrupt": False,
            "baseline_invalid": False,
            "sensitive": [],
            "red": [],
        }
        rec.update(kw)
        return rec

    def test_selfcheck_all_green_passes(self):
        """声明 == pack 现算增量且批未触面、无 blocker → 放行, 通过说明带「自查 N 行」。"""
        ok, why = self._decide(120, self.SC_BASE + " · 自查 12 行\n", selfcheck=self._rec())
        self.assertTrue(ok, why)
        self.assertIn("自查 12 行", why)

    def test_selfcheck_limit_boundary(self):
        """阈值边界取 review_snapshot.SELFCHECK_LINE_LIMIT(30): 30 行允许, 31 行判红并给出路。"""
        ok, _ = self._decide(120, self.SC_BASE + " · 自查 30 行\n", selfcheck=self._rec(increment=30))
        self.assertTrue(ok)
        ok, why = self._decide(120, self.SC_BASE + " · 自查 31 行\n", selfcheck=self._rec(increment=31))
        self.assertFalse(ok)
        self.assertIn("30 行", why)
        self.assertIn("重派复评", why)

    def test_selfcheck_sensitive_batch_red(self):
        """批级敏感面非空 → 自查无效(与 pack 判定行同源: 触面批必须重派复评)。"""
        ok, why = self._decide(
            120,
            self.SC_BASE + " · 自查 3 行\n",
            selfcheck=self._rec(increment=3, sensitive=["src/auth_token.py"]),
        )
        self.assertFalse(ok)
        self.assertIn("安全敏感面", why)
        self.assertIn("src/auth_token.py", why)
        self.assertIn("重跑 commands run review.pack", why)

    def test_selfcheck_red_line_batch_red(self):
        """批级红线非空 → 自查无效(一票否决)。"""
        ok, why = self._decide(120, self.SC_BASE + " · 自查 3 行\n", selfcheck=self._rec(increment=3, red=["config.yml"]))
        self.assertFalse(ok)
        self.assertIn("红线", why)
        self.assertIn("config.yml", why)

    def test_selfcheck_blocker_fix_red(self):
        """trailer 的 blocker ≥ 1 → 自查无效(blocker 修复必须复评, D4), 即使增量很小。"""
        msg = "Review: S3 · 120 行 · blocker 1 · 修 1 · 入池 0 · 检 1/1 · 基 a1b2c3d4e5f6 · 自查 12 行\n"
        ok, why = self._decide(120, msg, selfcheck=self._rec())
        self.assertFalse(ok)
        self.assertIn("blocker", why)
        self.assertIn("重派复评", why)

    def test_selfcheck_without_cache_red(self):
        """selfcheck=None(缓存缺失/不可读/本批无 pack 记录) → fail-closed 判红, 不猜增量。"""
        ok, why = self._decide(120, self.SC_BASE + " · 自查 12 行\n")
        self.assertFalse(ok)
        self.assertIn("fail-closed", why)
        self.assertIn("重跑 commands run review.pack", why)

    def test_selfcheck_malformed_shape_red(self):
        """字段在场但形状不对(`自查 ?` / 漏「行」) → 判红, 不按缺省静默通过。"""
        for bad in ("自查 ?", "自查 30", "自查 三十 行"):
            ok, why = self._decide(120, self.SC_BASE + f" · {bad}\n", selfcheck=self._rec())
            self.assertFalse(ok, bad)
            self.assertIn("形状不对", why)

    def test_selfcheck_declared_mismatch_red(self):
        """声明 N ≠ pack 现算增量 → 判红(多报少报同罪, 两个方向都钉)。"""
        ok, why = self._decide(120, self.SC_BASE + " · 自查 20 行\n", selfcheck=self._rec(increment=12))
        self.assertFalse(ok)
        self.assertIn("≠ pack 现算增量 12 行", why)
        ok, why = self._decide(120, self.SC_BASE + " · 自查 5 行\n", selfcheck=self._rec(increment=12))
        self.assertFalse(ok)
        self.assertIn("≠ pack 现算增量 12 行", why)

    def test_selfcheck_first_round_red(self):
        """本批无首轮评审快照(first_round) → 自查不适用, 判红。"""
        ok, why = self._decide(120, self.SC_BASE + " · 自查 12 行\n", selfcheck=self._rec(first_round=True))
        self.assertFalse(ok)
        self.assertIn("首轮", why)

    def test_selfcheck_corrupt_cache_red(self):
        """缓存损坏 → 判红(不把「读不出」当成「没记录所以放行」)。"""
        ok, why = self._decide(120, self.SC_BASE + " · 自查 12 行\n", selfcheck=self._rec(corrupt=True))
        self.assertFalse(ok)
        self.assertIn("损坏", why)

    def test_selfcheck_baseline_invalid_red(self):
        """本批基线永久失效(baseline_invalid) → 判红(重跑 pack 不恢复, 只能复评)。"""
        ok, why = self._decide(120, self.SC_BASE + " · 自查 12 行\n", selfcheck=self._rec(baseline_invalid=True))
        self.assertFalse(ok)
        self.assertIn("基线", why)

    def test_selfcheck_increment_none_red(self):
        """增量不可判定(increment=None) → 判红。"""
        ok, why = self._decide(120, self.SC_BASE + " · 自查 12 行\n", selfcheck=self._rec(increment=None))
        self.assertFalse(ok)
        self.assertIn("增量不可判定", why)

    def test_selfcheck_absent_keeps_legacy_verdict(self):
        """字段缺省 → 完全不参与判定(老 trailer 向后兼容), 即使 record 是坏的也不影响。"""
        ok, why = self._decide(120, self.SC_BASE + "\n", selfcheck=self._rec(corrupt=True))
        self.assertTrue(ok, why)
        self.assertNotIn("自查", why)

    def test_selfcheck_field_does_not_pollute_line_count(self):
        """采集面防护: `· 自查 120 行` 不得冒名顶替批 `<N> 行` 声明, 也不得改写真行数比对。

        没有这条防护时 LINES_RE(re.search 取首个 `<N> 行`)会把 `自查 120 行` 当成批声明: 第一例
        (没写批行数、只写自查 120, 实算 120)会被放行成假绿; 第三例(实算 100)失败文案会报成 120。
        """
        no_decl = "Review: S3 · blocker 0 · 修 0 · 入池 0 · 检 0/0 · 基 a1b2c3d4e5f6 · 自查 120 行\n"
        ok, why = self._decide(120, no_decl, selfcheck=self._rec(increment=120))
        self.assertFalse(ok)
        self.assertIn("缺 `<N> 行`", why)
        # 真行数在场: 取的是 120(不是自查的 12), 声明与实算都按真行数判
        ok, why = self._decide(100, self.SC_BASE + " · 自查 12 行\n", selfcheck=self._rec())
        self.assertFalse(ok)
        self.assertIn("声明 120 行 ≠ 实算 100 行", why)
        ok, _ = self._decide(120, self.SC_BASE + " · 自查 12 行\n", selfcheck=self._rec())
        self.assertTrue(ok)

    # ---- 2026-11-29 评审补: base_hash 漂移 / 类型守卫 / 在场收窄 / 离行不判红 / 优先级 / 共存 / 缓存守卫 ----

    def test_selfcheck_record_base_hash_mismatch_red(self):
        """记录 base_hash ≠ 闸门现算 batch_hash: 记录描述的不是当前树(评审后又有改动) → 判红。

        判据落在 decide/_selfcheck_fail 内, 直调即钉; 文案须含「记录对应的树不是当前批」与重跑出路。
        """
        ok, why = self._decide(
            120,
            self.SC_BASE + " · 自查 12 行\n",
            base_hash="a1b2c3d4e5f6",
            selfcheck=self._rec(base_hash="ffffffffffff"),
        )
        self.assertFalse(ok)
        self.assertIn("记录对应的树不是当前批", why)
        self.assertIn("重跑 commands run review.pack", why)
        # 记录基哈希与闸门一致时照常放行(正面: 比对不是无条件拒绝)
        ok, why = self._decide(120, self.SC_BASE + " · 自查 12 行\n", base_hash="a1b2c3d4e5f6", selfcheck=self._rec())
        self.assertTrue(ok, why)

    def test_selfcheck_increment_non_int_type_red_without_crash(self):
        """increment 类型守卫: bool(True 是 int 子类)/float/字符串 → 增量不可判定红, 不抛 TypeError。"""
        for bad in (True, False, "5", 1.5, {"n": 12}):
            ok, why = self._decide(120, self.SC_BASE + " · 自查 12 行\n", selfcheck=self._rec(increment=bad))
            self.assertFalse(ok, f"{bad!r} 应判红")
            self.assertIn("增量不可判定", why)
            self.assertIn("重跑 commands run review.pack", why)

    def test_selfcheck_missing_dot_shape_red(self):
        """漏 `·` 分隔符的 `自查 12 行` → 形状红(在场判定放宽到行内含 `自查`)。"""
        ok, why = self._decide(120, self.SC_BASE + " 自查 12 行\n", selfcheck=self._rec())
        self.assertFalse(ok)
        self.assertIn("形状不对", why)
        # 采集面同口径: 只有 `自查 120 行`(无批 `<N> 行`)时它被剔除, 不得冒名顶替批行数
        no_decl = "Review: S3 · blocker 0 · 修 0 · 入池 0 · 检 0/0 · 基 a1b2c3d4e5f6 自查 120 行\n"
        ok, why = self._decide(120, no_decl, selfcheck=self._rec(increment=120))
        self.assertFalse(ok)
        self.assertIn("缺 `<N> 行`", why)

    def test_selfcheck_scope_word_not_misread(self):
        """范围描述里的「自查」不是字段: `自查判据` / `自查通道修复` 不拉进机检, 不误判形状红。

        传 corrupt 记录: 若在场判定过宽(只要行内含 `自查`), 会进 _selfcheck_fail 判红 —— 本用例
        即锁住收窄后的在场正则(自查后须紧跟数字/`?`/以「行」收尾)。
        """
        for body in (
            "Review: 自查判据 · 120 行 · blocker 0 · 修 1 · 入池 0 · 检 1/1 · 基 a1b2c3d4e5f6\n",
            "Review: 自查通道修复 · 120 行 · blocker 0 · 修 1 · 入池 0 · 检 1/1 · 基 a1b2c3d4e5f6\n",
        ):
            ok, why = self._decide(120, body, selfcheck=self._rec(corrupt=True))
            self.assertTrue(ok, why)
            self.assertNotIn("自查", why)  # 通过说明不带自查, 证明未进自查通道

    def test_selfcheck_offline_line_ignored(self):
        """写到 Review 行之外的 `· 自查 12 行` 不参与机检、也不判红(不是合法声明, 机检无收益)。"""
        ok, why = self._decide(120, self.SC_BASE + "\n· 自查 12 行\n", selfcheck=self._rec(corrupt=True))
        self.assertTrue(ok, why)

    def test_selfcheck_blocker_priority_over_missing_or_corrupt_record(self):
        """blocker 判据先于记录检查: blocker 1 + 无记录 / corrupt 记录, 文案都必须落在 blocker。"""
        msg = "Review: S3 · 120 行 · blocker 1 · 修 1 · 入池 0 · 检 1/1 · 基 a1b2c3d4e5f6 · 自查 12 行\n"
        for rec in (None, self._rec(corrupt=True)):
            ok, why = self._decide(120, msg, selfcheck=rec)
            self.assertFalse(ok)
            self.assertIn("blocker", why)
            self.assertNotIn("无 pack 快照记录", why)
            self.assertNotIn("损坏", why)

    def test_selfcheck_zero_increment_passes(self):
        """0/0 边界: 声明 0 行且 pack 现算增量 0 → 放行(不是「假字段」)。"""
        ok, why = self._decide(120, self.SC_BASE + " · 自查 0 行\n", selfcheck=self._rec(increment=0))
        self.assertTrue(ok, why)
        self.assertIn("自查 0 行", why)

    def test_selfcheck_coexists_with_round_and_flush(self):
        """共存形态: `· 轮 2 · 自查 12 行 · 齐平 abcdef12` 与自查在 `· 轮` 之前, 均放行且无 [warn]。"""
        for msg in (
            self.SC_BASE + " · 轮 2 · 自查 12 行 · 齐平 abcdef12\n",
            self.SC_BASE + " · 自查 12 行 · 轮 2\n",
        ):
            ok, why = self._decide(120, msg, selfcheck=self._rec())
            self.assertTrue(ok, why)
            self.assertIsNone(self.mod.flush_field_warn(msg))

    def test_snapshot_guard_small_cache_ok(self):
        """缓存守卫正面: 仓库内正常小缓存 → 不拦截(False), 允许后续正常解析。"""
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            cache = root / ".review-cache"
            cache.mkdir()
            (cache / "snapshot.json").write_text('{"entries": []}', encoding="utf-8")
            self.assertFalse(self.mod._snapshot_unsafe(root))
            # 文件不存在是「无记录」不是「损坏」: 守卫同样放行
            self.assertFalse(self.mod._snapshot_unsafe(root / "absent"))

    def test_snapshot_guard_oversize_blocks(self):
        """缓存守卫负面: 同路径写成 > 8 MiB(字面量, 不跟常量走) → True; 把上限改大即会红。"""
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            cache = root / ".review-cache"
            cache.mkdir()
            with open(cache / "snapshot.json", "wb") as fh:
                fh.truncate(8 * 1024 * 1024 + 1)  # 8 MiB 上限的字面量钉面: 常量改大时本用例必须红
            self.assertTrue(self.mod._snapshot_unsafe(root))

    def test_generated_and_bookkeeping_are_not_counted(self):
        self.assertFalse(self._counted("memory-bank/pitfalls/_index.md", set()))
        self.assertFalse(self._counted("memory-bank/tasks/26-11-06-x.md", set()))
        self.assertFalse(self._counted("memory-bank/active-context/26-11-06-0000-x.md", set()))
        self.assertFalse(self._counted("memory-bank/testing/baselines/26-11-06-0000-x.md", set()))
        self.assertFalse(self._counted("memory-bank/testing/real-baselines/26-11-21-0446-real-rm11-sliceA.md", set()))
        self.assertFalse(self._counted("memory-bank/reports/attachments/legacy-review4/route-R1.json", set()))
        self.assertFalse(self._counted("memory-bank/reports/attachments/legacy-review4/route-R1-notes.md", set()))
        self.assertTrue(self._counted("memory-bank/reports/attachments/26-10-31-2346-fx-research-notes.md", set()))
        self.assertTrue(self._counted("memory-bank/conventions/collaboration.md", set()))
        self.assertTrue(self._counted("src/auto_qb/core/rules.py", set()))

    def _counted(self, path: str, gen: set[str]) -> bool:
        # 排除面判定已收编 review_content 单点(2026-11-11), 闸门不再转出 _counted —— 直接测共享实现
        return _load_content()._counted(path, gen)


class TraceGateTest(unittest.TestCase):
    """端到端: 临时仓库里真跑脚本 —— 验锚点推进(漏评的提交滚进下一批)与退出码。

    带 `Review:` trailer 的消息文件统一申报与闸门同源现算的 `· 基`(review_content.batch_base_hash,
    锚点=trace.anchor_commit): 一致才放行 —— 计划 26-11-08-1240 D6; 申报行数按 _append 的实算写。
    """
    @classmethod
    def setUpClass(cls):
        cls.trace = _load_trace()
        cls.content = _load_content()

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="trace_gate_"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self._git("init")
        self._git("config", "user.email", "t@example.test")
        self._git("config", "user.name", "t")
        (self.tmp / "app.py").write_text("A = 1\n", encoding="utf-8")
        self._commit("base")

    def _git(self, *args: str) -> str:
        proc = subprocess.run(["git", *args], cwd=self.tmp, capture_output=True, text=True, encoding="utf-8")
        assert proc.returncode == 0, f"git {args}: {proc.stderr}"
        return proc.stdout.strip()

    def _batch_hash(self) -> str:
        """当前批(锚点→工作树)的基哈希 —— 与闸门同源实现现算(D6: 申报值必须来自它)。"""
        return self.content.batch_base_hash(self.tmp, self.trace.anchor_commit(self.tmp))

    def _commit(self, msg: str) -> None:
        self._git("add", "-A")
        self._git("commit", "-m", msg)

    def _msg(self, text: str) -> Path:
        """消息文件放 `.git/` 下 —— 与真实约定路径同款(git 不把 .git 内容算进改动清单)。"""
        path = self.tmp / ".git" / "MSG.txt"
        path.write_text(text, encoding="utf-8")
        return path

    def _append(self, lines: int) -> None:
        """增量追加(不是重写): 重写会让"本批"变成删+增, 把行数算成两倍。"""
        path = self.tmp / "app.py"
        start = getattr(self, "_n", 0)
        add = "".join(f"X{start + i} = {i}\n" for i in range(lines))
        path.write_text(path.read_text(encoding="utf-8") + add, encoding="utf-8")
        self._n = start + lines

    def test_small_batch_without_trailer_blocks(self):
        """D9: 50 行下限退役 —— 10 行的小改没有 trailer 也拦(可评行数 >0 一律要评)。

        rc=3 待评审(2026-11-19): 预跑降级不拦, commit 照拦 —— 无评审主张 ≠ 真违规(rc=1)。
        """
        self._append(10)
        proc = _run_trace(self.tmp, self._msg("小改\n"))
        self.assertEqual(proc.returncode, 3, proc.stdout)
        self.assertIn("未留痕", proc.stdout)

    def test_zero_reviewable_lines_bookkeeping_only_is_silent(self):
        """实算恒 0(仅记账类) → 静默通过(D9 后仅剩的静默面)。"""
        tasks = self.tmp / "memory-bank" / "tasks"
        tasks.mkdir(parents=True)
        (tasks / "note.md").write_text("记账\n", encoding="utf-8")
        proc = _run_trace(self.tmp, self._msg("记账\n"))
        self.assertEqual(proc.returncode, 0, proc.stdout)
        self.assertEqual(proc.stdout.strip(), "")  # v3 契约: 通过即静默

    def test_above_floor_without_trailer_blocks(self):
        self._append(60)
        proc = _run_trace(self.tmp, self._msg("改了一堆\n"))
        self.assertEqual(proc.returncode, 3)  # rc=3 待评审(2026-11-19): 无评审主张 ≠ 真违规
        self.assertIn("未留痕", proc.stdout)

    def test_trailer_with_matching_count_passes(self):
        """行数相符 + `· 基` 与闸门重算一致 → rc=0(D6 一致放行的端到端面)。"""
        self._append(60)
        msg = f"改\n\nReview: 本批 · 60 行 · blocker 0 · 修 0 · 入池 0 · 检 0/0 · 基 {self._batch_hash()}\n"
        proc = _run_trace(self.tmp, self._msg(msg))
        self.assertEqual(proc.returncode, 0, proc.stdout)

    def test_trailer_with_wrong_count_blocks(self):
        self._append(60)
        msg = f"改\n\nReview: 本批 · 30 行 · blocker 0 · 修 0 · 入池 0 · 检 0/0 · 基 {self._batch_hash()}\n"
        proc = _run_trace(self.tmp, self._msg(msg))
        self.assertEqual(proc.returncode, 1)
        self.assertIn("≠ 实算", proc.stdout)

    def test_missing_base_hash_blocks(self):
        """D6: `· 基` 必填 —— 其余字段齐全但缺基, 判红。"""
        self._append(60)
        proc = _run_trace(self.tmp, self._msg("改\n\nReview: 本批 · 60 行 · blocker 0 · 修 0 · 入池 0 · 检 0/0\n"))
        self.assertEqual(proc.returncode, 1, proc.stdout)
        self.assertIn("基", proc.stdout)

    def test_base_hash_mismatch_blocks_with_rerun_hint(self):
        """D6: 评审后工作树又改一行 → 申报的 基 已过期, 闸门重算必不一致 → 判红并给出路。"""
        self._append(60)
        stale = self._batch_hash()
        path = self.tmp / "app.py"
        path.write_text(path.read_text(encoding="utf-8") + "EXTRA = 1\n", encoding="utf-8")  # 评审后又有新改动
        msg = f"改\n\nReview: 本批 · 61 行 · blocker 0 · 修 0 · 入池 0 · 检 0/0 · 基 {stale}\n"
        proc = _run_trace(self.tmp, self._msg(msg))
        self.assertEqual(proc.returncode, 1, proc.stdout)
        self.assertIn(stale, proc.stdout)
        self.assertIn("重跑", proc.stdout)
        self.assertIn("复评", proc.stdout)

    def test_sensitive_batch_with_trailer_and_matching_base_passes(self):
        """敏感面 x 基比对(端到端): 敏感路径在场 + trailer 齐全 + 基与闸门同源现算一致 -> 放行。

        敏感面强制的是「必须评」而非「必红」(decide 纯判定面已有); 这里补闸门真跑面: 敏感检测来自
        numstat/untracked 的文件路径标记词, 基由 main 用 review_content 现算(含未跟踪可评文件)传入
        decide 比对 —— 敏感面批若被跳过基比对或哈希算错, 本用例红。
        """
        (self.tmp / "auth_mod.py").write_text("A = 1\n" * 5, encoding="utf-8")
        msg = f"改\n\nReview: auth · 5 行 · blocker 0 · 修 0 · 入池 0 · 检 0/0 · 基 {self._batch_hash()}\n"
        proc = _run_trace(self.tmp, self._msg(msg))
        self.assertEqual(proc.returncode, 0, proc.stdout)

    def test_review_skip_on_new_commit_blocks(self):
        """D8: 新提交写 Review-Skip → 判红, 理由再充分也不放行(豁免已退役)。"""
        self._append(10)
        proc = _run_trace(self.tmp, self._msg("小改\n\nReview-Skip: 仅措辞微调, 无行为变化, 风险为零\n"))
        self.assertEqual(proc.returncode, 1, proc.stdout)
        self.assertIn("豁免已退役", proc.stdout)

    def test_sensitive_batch_without_claim_is_pending_rc3(self):
        """敏感面 + 无评审主张 → rc=3 待评审(2026-11-19)。

        敏感面强制的是「必须评」而非「必红」; 预跑时刻评审必然尚未发生 —— 与「写了主张但
        不符」(rc=1)分开表达, 分类判据 = 消息里有无任何评审主张, 不做失败文案字符串匹配。
        行首标记同分支输出: 经引擎的消费面(run.py 归一化 rc)按标记识别, gate 预跑靠它降级。
        """
        (self.tmp / "auth_mod.py").write_text("A = 1\n" * 5, encoding="utf-8")
        proc = _run_trace(self.tmp, self._msg("改了鉴权\n"))
        self.assertEqual(proc.returncode, 3, proc.stdout)
        self.assertIn("安全敏感面", proc.stdout)
        self.assertIn("评审留痕[待评审]:", proc.stdout)

    def test_historical_skip_still_anchors_without_retroaction(self):
        """D8 回归: 历史 Review-Skip 提交在锚点 walk 照旧识别(不追溯重判) —— 它之后的无 trailer
        提交照常连坐滚进下一批(5+10=15 行); 申报实算 15 行 + 同源 基 → 放行。若锚点没识别 Skip,
        批会只算工作树 10 行, 行数与哈希都对不上。"""
        self._append(30)
        self._commit("老豁免批\n\nReview-Skip: 历史豁免, 退役前入库\n")
        skip_sha = self._git("rev-parse", "HEAD")
        self._append(5)
        self._commit("无 trailer 的中间提交\n")
        self._append(10)
        self.assertEqual(self.trace.anchor_commit(self.tmp), skip_sha)  # Skip 照旧推进锚点
        msg = f"新批\n\nReview: 新批 · 15 行 · blocker 0 · 修 0 · 入池 0 · 检 0/0 · 基 {self._batch_hash()}\n"
        proc = _run_trace(self.tmp, self._msg(msg))
        self.assertEqual(proc.returncode, 0, proc.stdout)

    def test_anchor_advances_so_skipped_commits_roll_forward(self):
        self._append(30)
        self._commit("第一批\n\nReview: 第一批 · 30 行 · blocker 0 · 修 0 · 入池 0\n")
        self._append(20)
        self._commit("漏评的一笔\n")  # 20 行, 没写 trailer: 锚点停在第一批
        self._append(40)
        proc = _run_trace(self.tmp, self._msg("第三笔\n"))
        self.assertEqual(proc.returncode, 3)  # 无评审主张 → 待评审(2026-11-19); 连坐计数断言在下一行
        self.assertIn("60 行", proc.stdout)  # 20 + 40: 漏评的那笔被下一批连坐

    def test_unborn_head_repo_skips_gracefully(self):
        """unborn HEAD(新仓库零提交): rev-parse HEAD 失败按空串容忍 -> 「无批可言」rc=0。

        评审一轮 major(2026-11-11): 收编搬移时 HEAD 探测曾被 _git_text 的 fail-fast 变成 rc=2 崩溃,
        main 的「仓库还没有任何提交」跳过分支成死代码 —— 旧闸门 _git 不查 rc 的容忍语义必须保住。
        """
        r = self.tmp / "unborn_repo"
        r.mkdir()
        subprocess.run(["git", "init"], cwd=r, check=True, capture_output=True)
        proc = _run_trace(r)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("无批可言", proc.stdout)

    def test_cold_start_counts_worktree_only(self):
        """冷启动(历史里一条 Review: 都没有)时锚点退化为 HEAD —— 只算工作树, 不追溯全历史。

        这是有意接受的边界: 追溯全历史会让"第一次提交"要求评审整棵仓库。落地后第一笔带 trailer
        的提交即建立锚点, 此后一律按锚点滚进。申报 20 行 + 同源 基: 若批被错误算成 50(把上一笔
        已提交的 30 行追溯进来), 行数与哈希都会对不上判红。
        """
        self._append(30)
        self._commit("冷启动前的一笔\n")
        self._append(20)
        msg = f"冷启动后的一笔\n\nReview: 冷启动批 · 20 行 · blocker 0 · 修 0 · 入池 0 · 检 0/0 · 基 {self._batch_hash()}\n"
        proc = _run_trace(self.tmp, self._msg(msg))
        self.assertEqual(proc.returncode, 0, proc.stdout)  # 只算 20 行, 未把前一笔 30 行算进来

    def test_reviewed_commit_moves_the_anchor(self):
        self._append(60)
        self._commit("第一批\n\nReview: 第一批 · 60 行 · blocker 0 · 修 0 · 入池 0\n")
        self._append(5)  # 新一批只有 5 行 —— 锚点已前进, 不该被上一批的行数拖累
        msg = f"小补\n\nReview: 小补 · 5 行 · blocker 0 · 修 0 · 入池 0 · 检 0/0 · 基 {self._batch_hash()}\n"
        proc = _run_trace(self.tmp, self._msg(msg))
        self.assertEqual(proc.returncode, 0, proc.stdout)

    def test_merge_with_stale_branch_tip_does_not_pollute_the_batch(self):
        """合并拓扑(issue 26-11-08-0903): 侧分支 tip 带 trailer 且基线旧时, 锚点不遮蔽主线、
        树差不把分支已评内容算进本批 —— 逐笔计数只算主线新增 + 工作树。

        复刻事故形态: 锚点 b3(60 行已评) → 侧分支从 b3 切出、tip 带自己的 trailer、改**独立文件**
        (干净合并, 与 26-11-08 实证的事故同形态) → 主线继续推进(已评 c4) → 合并分支 → 工作树 20 行
        新批。平铺锚点/树差算法下锚点取到主线 c4(比 c5 新), 树差把分支 c5 的 30 行整支重复计入
        (实算 50, 消息无 Review 判红); 修复后实算 = 20(工作树; 干净合并的 remerge-diff = 0),
        申报 20 行 + 同源 基(锚点=c4)放行 —— 若行数被算成 110, 声明与哈希都会对不上。
        """
        self._append(60)
        self._commit("b3\n\nReview: b3 · 60 行 · blocker 0 · 修 0 · 入池 0\n")
        self._git("checkout", "-b", "side")
        (self.tmp / "side.py").write_text("S = 1\n" * 30, encoding="utf-8")
        self._commit("c5(侧分支)\n\nReview: 侧分支 · 30 行 · blocker 0 · 修 0 · 入池 0\n")
        self._git("checkout", "master")
        self._append(60)
        self._commit("c4(主线)\n\nReview: 主线 · 60 行 · blocker 0 · 修 0 · 入池 0\n")
        self._git("merge", "--no-edit", "-q", "side")  # 分支侧内容已随 c5 trailer 评过(独立文件, 干净合并)
        self._append(20)  # 本批: 只有工作树 20 行
        msg = f"新批\n\nReview: 新批 · 20 行 · blocker 0 · 修 0 · 入池 0 · 检 0/0 · 基 {self._batch_hash()}\n"
        proc = _run_trace(self.tmp, self._msg(msg))
        self.assertEqual(proc.returncode, 0, proc.stdout)
        self.assertNotIn("110", proc.stdout)

    def test_untrailered_side_commit_rolled_into_next_batch(self):
        """连坐对侧分支同样成立(评审二轮 major): 无 trailer 的侧分支提交被干净合并后,
        其内容必须按自身 diff 计入下一批 —— 不允许「主线+remerge」口径把它整类漏计(假绿)。

        与上一条同拓扑, 唯一差异: 侧分支 c5 不写 trailer。修复后实算 = 30(侧支自身 diff)
        + 20(工作树) = 50 ≥ 下限, 无 trailer 判红(rc=3 待评审: 预跑不拦, commit 照拦)。
        """
        self._append(60)
        self._commit("b3\n\nReview: b3 · 60 行 · blocker 0 · 修 0 · 入池 0\n")
        self._git("checkout", "-b", "side")
        (self.tmp / "side.py").write_text("S = 1\n" * 30, encoding="utf-8")
        self._commit("漏评的侧分支提交\n")
        self._git("checkout", "master")
        self._append(60)
        self._commit("c4(主线)\n\nReview: 主线 · 60 行 · blocker 0 · 修 0 · 入池 0\n")
        self._git("merge", "--no-edit", "-q", "side")
        self._append(20)
        proc = _run_trace(self.tmp, self._msg("新批\n"))
        self.assertEqual(proc.returncode, 3, proc.stdout)  # 无评审主张 → 待评审(2026-11-19)
        self.assertIn("50 行", proc.stdout)

    def test_post_marker_skips_recheck_and_is_consumed(self):
        """合流复跑(commit.py 写的 `.git/review_trace_post`)不再对行数, 且标记用后即删。

        ! 这个标记**不能走环境变量**: 闸门里会跑 pytest, 子进程继承 env, 会把"跑闸门脚本并断言它
        判红"的自测全部变成 0(2026-11-06 提交复跑轮真实撞到, 三条自测齐红)。
        """
        self._append(200)
        marker = self.tmp / ".git" / "review_trace_post"
        marker.write_text("deadbeef", encoding="utf-8")
        proc = _run_trace(self.tmp)
        self.assertEqual(proc.returncode, 0, proc.stdout)
        self.assertFalse(marker.exists(), "标记应被消费掉, 否则下一次提交会静默跳过检查")

    def test_post_marker_short_circuits_before_base_check(self):
        """复跑短路先于基比对(D6 语义确认): 标记在场时直接 rc=0 —— 即使消息带 `Review:` trailer 且
        `· 基` 故意给错, 也走不到 decide 的基哈希比对(合流复跑那次验的是合并后的树, 行数与基都已对过,
        再算只会把 rebase 进来的远端提交算成本批假红)。标记照旧一次性消费。"""
        self._append(60)
        marker = self.tmp / ".git" / "review_trace_post"
        marker.write_text("deadbeef", encoding="utf-8")
        msg = "改\n\nReview: 本批 · 60 行 · blocker 0 · 修 0 · 入池 0 · 检 0/0 · 基 000000000000\n"
        proc = _run_trace(self.tmp, self._msg(msg))
        self.assertEqual(proc.returncode, 0, proc.stdout)
        self.assertFalse(marker.exists(), "标记应被消费掉, 否则下一次提交会静默跳过检查")

    def test_post_commit_rerun_does_not_recheck(self):
        self._append(60)
        self._commit("第一批\n\nReview: 第一批 · 60 行 · blocker 0 · 修 0 · 入池 0\n")
        proc = _run_trace(self.tmp)  # 无 --message-file → 退到 HEAD 消息 = 提交后复跑
        self.assertEqual(proc.returncode, 0, proc.stdout)
        # 落点 4(0441): HEAD 回退不再静默 —— 亮出实算行数(已提交 → 锚点==HEAD → 实算 0), 判定不变
        self.assertIn("未给消息文件", proc.stdout)
        self.assertIn("实算 0 行", proc.stdout)

    # ---- 0 行二进制批 x 基比对(issue 26-11-08-1701, 方案 A): 带 trailer 的 0 行批不走短路 ----

    def test_tracked_binary_replacement_with_trailer_base_mismatch_blocks(self):
        """tracked 二进制原位替换: numstat 计 0 行, 但批带 trailer 时不短路 —— 替换必改 blob,
        diff 文本的 `index <旧>..<新>` 行随之变, 基哈希动 → 评审时点的旧基判红并给出路; 新基放行。"""
        (self.tmp / "img.png").write_bytes(b"PNG\x00old-bytes")
        self._commit("加 tracked 二进制\n")
        stale = self._batch_hash()
        (self.tmp / "img.png").write_bytes(b"PNG\x00REPLACED-bytes")
        fresh = self._batch_hash()
        self.assertNotEqual(fresh, stale)  # 前置自证: 二进制替换确实动了基哈希(index blob 行)
        msg = f"换图\n\nReview: 换图 · 0 行 · blocker 0 · 修 0 · 入池 0 · 检 0/0 · 基 {stale}\n"
        proc = _run_trace(self.tmp, self._msg(msg))
        self.assertEqual(proc.returncode, 1, proc.stdout)
        self.assertIn(stale, proc.stdout)
        self.assertIn("重跑", proc.stdout)
        self.assertIn("复评", proc.stdout)
        msg = f"换图\n\nReview: 换图 · 0 行 · blocker 0 · 修 0 · 入池 0 · 检 0/0 · 基 {fresh}\n"
        proc = _run_trace(self.tmp, self._msg(msg))
        self.assertEqual(proc.returncode, 0, proc.stdout)

    def test_untracked_binary_with_trailer_caught_by_base(self):
        """untracked 二进制(闸门按 0 行计、基哈希按原文字节入)带 trailer: 评审时点基 → 加文件后判红; 新基放行。"""
        stale = self._batch_hash()
        (self.tmp / "fresh.bin").write_bytes(b"\x00\x01binary payload")
        msg = f"加包\n\nReview: 加包 · 0 行 · blocker 0 · 修 0 · 入池 0 · 检 0/0 · 基 {stale}\n"
        proc = _run_trace(self.tmp, self._msg(msg))
        self.assertEqual(proc.returncode, 1, proc.stdout)
        self.assertIn(stale, proc.stdout)
        msg = f"加包\n\nReview: 加包 · 0 行 · blocker 0 · 修 0 · 入池 0 · 检 0/0 · 基 {self._batch_hash()}\n"
        proc = _run_trace(self.tmp, self._msg(msg))
        self.assertEqual(proc.returncode, 0, proc.stdout)

    def test_zero_line_bookkeeping_with_trailer_passes(self):
        """0 行批带 trailer 的合法场景不误红(方案 A 已知代价面的正面): 纯记账类改动实算 0 且不入
        基哈希 → 申报 `0 行` + pack 时点的基与提交时点重算一致 → 放行。"""
        base_hash = self._batch_hash()
        tasks = self.tmp / "memory-bank" / "tasks"
        tasks.mkdir(parents=True)
        (tasks / "note.md").write_text("记账\n", encoding="utf-8")
        self.assertEqual(self._batch_hash(), base_hash)  # 记账不入哈希, 两时点一致
        msg = f"记账\n\nReview: 记账批 · 0 行 · blocker 0 · 修 0 · 入池 0 · 检 0/0 · 基 {base_hash}\n"
        proc = _run_trace(self.tmp, self._msg(msg))
        self.assertEqual(proc.returncode, 0, proc.stdout)

    # ---- `· 自查 <N> 行` 端到端(计划 26-11-29-0135 D2/D8): 闸门读 pack 写下的快照现算事实 ----

    def test_selfcheck_trailer_accepted_with_pack_increment(self):
        """两轮 pack(首轮立基线 → 追加 5 行)取到「允许」后, trailer 写 `· 自查 5 行` → rc=0。

        端到端钉住 main 的读缓存面与 decide 的自查判据同源: 若 main 不读快照(selfcheck 恒 None)
        或 anchor 取错(读不到本批记录), 这条合法自查会被 fail-closed 判红; 若声明与实算脱钩,
        改口径(如拿本轮 pack 的增量冒充)也会红。
        """
        self._append(10)
        first = _run_script("pack", "--root", str(self.tmp))
        self.assertEqual(first.returncode, 0, first.stderr)
        self._append(5)
        second = _run_script("pack", "--root", str(self.tmp))
        self.assertEqual(second.returncode, 0, second.stderr)
        self.assertIn("自查通道: 允许", _line_of(second.stdout, "增量:"))
        msg = (f"修\n\nReview: 本批 · 15 行 · blocker 0 · 修 1 · 入池 0 · 检 1/1 · "
               f"基 {self._batch_hash()} · 自查 5 行\n")
        proc = _run_trace(self.tmp, self._msg(msg))
        self.assertEqual(proc.returncode, 0, proc.stdout)
        self.assertEqual(proc.stdout.strip(), "")  # 通过仍静默(v3 契约不变)

    def test_selfcheck_sensitive_batch_from_pack_blocks(self):
        """pack 真写批级敏感面 → 闸门真读同一份缓存 → `· 自查` 判红(敏感面整链, 不只 increment)。

        与上一例同结构: 两轮 pack 取「关闭」, trailer 声明增量与 pack 现算一致 —— 此时唯一红因
        必须是记录里的批级敏感面, 而不是增量/形状/无记录。
        """
        self._append(9)
        path = self.tmp / "app.py"
        path.write_text(path.read_text(encoding="utf-8") + 'SECRET_TOKEN = "x"\n', encoding="utf-8")
        first = _run_script("pack", "--root", str(self.tmp))
        self.assertEqual(first.returncode, 0, first.stderr)
        self.assertIn("安全敏感面: app.py", first.stdout)  # 前置自证: pack 真把敏感面算出来了
        self._append(5)
        second = _run_script("pack", "--root", str(self.tmp))
        self.assertEqual(second.returncode, 0, second.stderr)
        self.assertIn("自查通道: 关闭", _line_of(second.stdout, "增量:"))
        msg = (f"修\n\nReview: 本批 · 15 行 · blocker 0 · 修 1 · 入池 0 · 检 1/1 · "
               f"基 {self._batch_hash()} · 自查 5 行\n")
        proc = _run_trace(self.tmp, self._msg(msg))
        self.assertEqual(proc.returncode, 1, proc.stdout)
        self.assertIn("安全敏感面", proc.stdout)
        self.assertIn("app.py", proc.stdout)

    def test_selfcheck_without_cache_blocks(self):
        """删掉 .review-cache 后同一份 `· 自查 5 行` trailer → rc=1(fail-closed, 不猜增量)。"""
        self._append(10)
        self.assertEqual(_run_script("pack", "--root", str(self.tmp)).returncode, 0)
        self._append(5)
        self.assertEqual(_run_script("pack", "--root", str(self.tmp)).returncode, 0)
        shutil.rmtree(self.tmp / ".review-cache")
        msg = (f"修\n\nReview: 本批 · 15 行 · blocker 0 · 修 1 · 入池 0 · 检 1/1 · "
               f"基 {self._batch_hash()} · 自查 5 行\n")
        proc = _run_trace(self.tmp, self._msg(msg))
        self.assertEqual(proc.returncode, 1, proc.stdout)
        self.assertIn("fail-closed", proc.stdout)
        self.assertIn("review.pack", proc.stdout)

    def test_selfcheck_corrupt_cache_blocks(self):
        """缓存损坏 → 闸门经 corrupt_record() 判「损坏」(与无记录/增量不可判定分开); 构造器漂移即红。"""
        cache = self.tmp / ".review-cache"
        cache.mkdir()
        (cache / "snapshot.json").write_text("{not-json", encoding="utf-8")
        self._append(5)
        msg = (f"修\n\nReview: 本批 · 5 行 · blocker 0 · 修 1 · 入池 0 · 检 1/1 · "
               f"基 {self._batch_hash()} · 自查 5 行\n")
        proc = _run_trace(self.tmp, self._msg(msg))
        self.assertEqual(proc.returncode, 1, proc.stdout)
        self.assertIn("快照缓存损坏", proc.stdout)

    def test_selfcheck_stale_anchor_record_not_reused(self):
        """锚点过滤负例(2026-11-29 评审 major): 记录落在锚点 A, 带 `Review:` 的提交把锚点推进到 B。

        新批 `· 自查` 必须按 B 找记录 —— A 的记录不得被当成当前批事实(否则重取 entries[-1] 而
        last_entry 失效时本用例仍绿)。断言文案是「无 pack 快照记录」, 且不是 A 记录的「首轮」红。
        """
        self.assertEqual(_run_script("pack", "--root", str(self.tmp)).returncode, 0)  # A 落首轮记录
        self._append(1)
        self._commit("推进锚点\n\nReview: 推进 · 1 行 · blocker 0 · 修 0 · 入池 0 · 检 0/0 · 基 0123456789ab\n")
        self._append(5)
        msg = (f"修\n\nReview: 本批 · 5 行 · blocker 0 · 修 1 · 入池 0 · 检 1/1 · "
               f"基 {self._batch_hash()} · 自查 5 行\n")
        proc = _run_trace(self.tmp, self._msg(msg))
        self.assertEqual(proc.returncode, 1, proc.stdout)
        self.assertIn("无 pack 快照记录", proc.stdout)
        self.assertNotIn("首轮", proc.stdout)  # 不是误用 A 的记录(那会报「只有首轮快照」)

    # ---- 齐平字段弱校验(计划 26-11-07-0201 落点 3): 不强制存在、不验真值, 只查格式; 异常仅 [warn] 不判红

    def test_trailer_without_flush_field_passes_silently(self):
        """缺齐平字段 → 完全静默通过(rc=0 无输出), 现行为不变。"""
        self._append(60)
        msg = f"改\n\nReview: 本批 · 60 行 · blocker 0 · 修 0 · 入池 0 · 检 0/0 · 基 {self._batch_hash()}\n"
        proc = _run_trace(self.tmp, self._msg(msg))
        self.assertEqual(proc.returncode, 0, proc.stdout)
        self.assertEqual(proc.stdout.strip(), "")

    def test_trailer_flush_field_valid_passes_silently(self):
        """`· 齐平 <8hex>` 格式合法 → 静默通过(rc=0 无输出); 与 `· 分面`/`· 派发` 并存时行数/字段解析不被后缀破坏。"""
        self._append(60)
        msg = f"改\n\nReview: 本批 · 60 行 · blocker 0 · 修 0 · 入池 0 · 检 0/0 · 基 {self._batch_hash()} · 齐平 a7fb3db7\n"
        proc = _run_trace(self.tmp, self._msg(msg))
        self.assertEqual(proc.returncode, 0, proc.stdout)
        self.assertEqual(proc.stdout.strip(), "")
        self._append(350)  # 凑到 410 行: 超上限必须 派发 ≥ 2(0441 D1) —— 分面/齐平作为信息字段同现不碍解析
        big = (
            f"改\n\nReview: 本批 · 410 行 · blocker 0 · 修 0 · 入池 0 · 检 0/0 · 基 {self._batch_hash()}"
            " · 派发 2 · 分面 · 齐平 0123abcd\n"
        )
        proc = _run_trace(self.tmp, self._msg(big))
        self.assertEqual(proc.returncode, 0, proc.stdout)
        self.assertEqual(proc.stdout.strip(), "")

    def test_trailer_flush_field_invalid_warns_but_passes(self):
        """格式异常(非 8 位 hex) → 打一行 [warn] 但 rc=0 放行; 绝不因齐平字段判红。"""
        self._append(60)
        msg = f"改\n\nReview: 本批 · 60 行 · blocker 0 · 修 0 · 入池 0 · 检 0/0 · 基 {self._batch_hash()} · 齐平 xyz\n"
        proc = _run_trace(self.tmp, self._msg(msg))
        self.assertEqual(proc.returncode, 0, proc.stdout)
        self.assertIn("[warn]", proc.stdout)
        self.assertIn("8位", proc.stdout)
        self.assertNotIn("评审留痕: ", proc.stdout)  # 判红失败行的形状, 不该出现
        # 另一形态: 出现了字段但 hash 缺失/超长, 同样只 warn
        msg = f"改\n\nReview: 本批 · 60 行 · blocker 0 · 修 0 · 入池 0 · 检 0/0 · 基 {self._batch_hash()} · 齐平 a7fb3db71\n"
        proc = _run_trace(self.tmp, self._msg(msg))
        self.assertEqual(proc.returncode, 0, proc.stdout)
        self.assertIn("[warn]", proc.stdout)


class HandoffFindingsTest(unittest.TestCase):
    """findings 台账内核(计划 26-11-29-0639 B1): 批键派生 / 合并去重 / 引文校验 / 裁决 / 计数。"""

    ANCHOR = "0123456789abcdef0123456789abcdef01234567"
    A12 = ANCHOR[:12]

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.app = self.root / "src" / "app.py"
        self.app.parent.mkdir(parents=True)
        self.app.write_text(
            "line one\nline two\nline three\nline four\nline five\nline six\nline seven\nline eight\n",
            encoding="utf-8",
        )
        self.batch = self.root / ".review-cache" / "findings" / self.A12
        self.ledger_path = self.batch / "control" / "ledger.json"
        self._write_snapshot(self.ANCHOR)

    def tearDown(self):
        self._tmp.cleanup()

    # ---- fixture helpers

    def _write_snapshot(self, anchor: str) -> None:
        path = self.root / ".review-cache" / "snapshot.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            json.dumps({"entries": [{
                "anchor": anchor,
                "base_hash": "abc123abc123"
            }]}, ensure_ascii=False),
            encoding="utf-8",
        )

    def _write_inbox(self, run: int, face: str, findings: list) -> Path:
        inbox = self.batch / f"r{run}" / "inbox"
        inbox.mkdir(parents=True, exist_ok=True)
        path = inbox / f"findings-{face}.json"
        path.write_text(json.dumps(findings, ensure_ascii=False), encoding="utf-8")
        return path

    def _finding(
        self,
        quote: str = "line two",
        line: int = 2,
        severity: str = "major",
        claim: str = "问题一句话",
        relevance: str = "相关",
        fix: str = "修法一句话"
    ) -> dict:
        return {
            "file": "src/app.py",
            "line": line,
            "quote": quote,
            "severity": severity,
            "claim": claim,
            "relevance": relevance,
            "fix": fix,
        }

    def _handoff(self, *args: str) -> subprocess.CompletedProcess:
        return _run_handoff(*args, "--root", str(self.root))

    def _ledger(self) -> dict:
        return json.loads(self.ledger_path.read_text(encoding="utf-8"))

    def _write_ledger(self, ledger: dict) -> None:
        self.ledger_path.parent.mkdir(parents=True, exist_ok=True)
        self.ledger_path.write_text(json.dumps(ledger, ensure_ascii=False, indent=1), encoding="utf-8")

    def _set_post(self, run: str, state: str) -> None:
        ledger = self._ledger()
        ledger["runs"].setdefault(run, {"kind": "review", "faces": [], "void": False})
        ledger["runs"][run]["verify"] = {"post": state}
        self._write_ledger(ledger)

    # ---- ingest

    def test_first_ingest_creates_ledger_and_assigns_ids(self):
        self._write_inbox(1, "正确性", [self._finding()])
        proc = self._handoff("ingest")
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIn("[PASS] F1 src/app.py:2 [major]", proc.stdout)
        self.assertIn("汇总:", proc.stdout)

        ledger = self._ledger()
        self.assertEqual(ledger["anchor"], self.ANCHOR)
        self.assertEqual(ledger["base_hash"], "abc123abc123")
        run = ledger["runs"]["r1"]
        self.assertEqual(run["kind"], "review")
        self.assertEqual(run["faces"], ["正确性"])
        self.assertFalse(run["void"])
        self.assertNotIn("verify", run, "ingest 不得伪造 verify 字段(B2 才写)")

        finding = ledger["findings"][0]
        self.assertEqual(finding["id"], "F1")
        self.assertEqual(finding["run"], "r1")
        self.assertEqual(finding["merged"], 1)
        self.assertEqual(finding["claims"], ["问题一句话"])
        self.assertEqual(finding["verdict"]["state"], "pass")
        self.assertTrue(finding["verdict"]["at"])
        self.assertNotIn("disposition", finding)

    def test_ingest_initializes_dispatch_shell_ledger(self):
        # B2 dispatch 契约: 先建空台账(0 字节 / {} / 只写 findings=[])纳入 manifest,
        # 初始化由首个 ingest 完成; 空壳不是损坏。
        for content in ("", "{}", '{"findings": []}'):
            with self.subTest(content=content):
                shutil.rmtree(self.batch, ignore_errors=True)
                self.ledger_path.parent.mkdir(parents=True, exist_ok=True)
                self.ledger_path.write_text(content, encoding="utf-8")
                self._write_inbox(1, "正确性", [self._finding()])
                proc = self._handoff("ingest")
                self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
                ledger = self._ledger()
                self.assertEqual(ledger["anchor"], self.ANCHOR)
                self.assertEqual(ledger["base_hash"], "abc123abc123")
                self.assertIn("r1", ledger["runs"])
                self.assertEqual(len(ledger["findings"]), 1)

    def test_face_merge_keeps_higher_severity_and_parallel_claims(self):
        # 同引文异 line(2 vs 5, 实际行 2 -> 漂移 3, 仍在 +-3 窗口)也必须合并成一条
        self._write_inbox(1, "正确性", [self._finding(line=2, severity="minor", claim="A 视角")])
        self._write_inbox(1, "安全", [self._finding(line=5, severity="blocker", claim="B 视角")])
        proc = self._handoff("ingest")
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertEqual(proc.stdout.count("[PASS]"), 1, proc.stdout)

        findings = self._ledger()["findings"]
        self.assertEqual(len(findings), 1)
        merged = findings[0]
        self.assertEqual(merged["merged"], 2)
        self.assertEqual(merged["severity"], "blocker")
        self.assertCountEqual(merged["claims"], ["A 视角", "B 视角"])
        self.assertEqual(merged["line"], 2)
        self.assertEqual(merged["verdict"]["state"], "pass")

    def test_distinct_quotes_are_kept_apart(self):
        self._write_inbox(1, "正确性", [self._finding(), self._finding(quote="line six", line=6)])
        proc = self._handoff("ingest")
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        findings = self._ledger()["findings"]
        self.assertEqual([f["id"] for f in findings], ["F1", "F2"])
        self.assertEqual(len({f["quote"] for f in findings}), 2)

    def test_refute_is_recorded_and_counted(self):
        bad = self._finding(quote="no such quote in app", claim="幻觉引文")
        self._write_inbox(1, "正确性", [self._finding(), bad])
        default = self._handoff("ingest")
        self.assertEqual(default.returncode, 0, default.stdout + default.stderr)
        self.assertIn("[REFUTE] F2", default.stdout)

        strict = self._handoff("ingest", "--strict")
        self.assertEqual(strict.returncode, 1, strict.stdout + strict.stderr)
        ledger = self._ledger()
        self.assertEqual([f["verdict"]["state"] for f in ledger["findings"]], ["pass", "refute"])

        self._set_post("r1", "pass")
        counted = self._handoff("counts")
        self.assertEqual(counted.returncode, 0, counted.stderr)
        # 检T 含 REFUTE, 检P 只数 pass: 两值可不等(P < T)
        self.assertEqual(counted.stdout.strip(), "修 0 / 入池 0 / 检 1/2 / 轮 1")

    def test_empty_array_is_legal(self):
        self._write_inbox(1, "正确性", [])
        proc = self._handoff("ingest")
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIn("收件 0 条", proc.stdout)
        self.assertEqual(self._ledger()["findings"], [])
        self.assertIn("r1", self._ledger()["runs"])

    def test_ingest_refuses_void_current_run(self):
        self._write_ledger(
            {
                "anchor": self.ANCHOR,
                "base_hash": "",
                "runs": {
                    "r1": {
                        "kind": "review",
                        "faces": [],
                        "void": True
                    }
                },
                "findings": [],
            }
        )
        before = self.ledger_path.read_bytes()
        proc = self._handoff("ingest")
        self.assertEqual(proc.returncode, 2, proc.stdout + proc.stderr)
        self.assertIn("本轮已作废, 不得再收件", proc.stderr)
        self.assertIn("先跑 review.dispatch 开新轮", proc.stderr)
        self.assertEqual(self.ledger_path.read_bytes(), before, "拒绝路径不得改写台账")

    def test_rejects_bad_fields_and_enums(self):
        bad_enum = self._finding()
        bad_enum["severity"] = "critical"
        cases = [
            ([bad_enum], "severity 非法"),
            ({
                "file": "src/app.py"
            }, "必须是 JSON 数组"),
            (["not-an-object"], "不是 JSON 对象"),
            ([{
                "file": "src/app.py"
            }], "缺字段"),
        ]
        for payload, fragment in cases:
            with self.subTest(fragment=fragment):
                self._write_inbox(1, "正确性", payload)
                proc = self._handoff("ingest")
                self.assertEqual(proc.returncode, 2, proc.stdout + proc.stderr)
                self.assertIn(fragment, proc.stderr)
                self.assertIn("下一步:", proc.stderr)
                self.assertFalse(self.ledger_path.exists(), "契约错误不得写半条台账")

    def test_explicit_file_ingest(self):
        incoming = self.root / "incoming.json"
        incoming.write_text(json.dumps([self._finding()], ensure_ascii=False), encoding="utf-8")
        proc = self._handoff("ingest", "--file", str(incoming))
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        ledger = self._ledger()
        self.assertIn("r1", ledger["runs"])
        self.assertEqual(ledger["findings"][0]["face"], "incoming")

    def test_new_batch_prunes_to_20_and_keeps_itself(self):
        findings_root = self.root / ".review-cache" / "findings"
        findings_root.mkdir(parents=True, exist_ok=True)
        for i in range(20):
            stale = findings_root / f"old{i:02d}0000000"
            stale.mkdir()
            os.utime(stale, (1_000_000 + i, 1_000_000 + i))
        self._write_inbox(1, "正确性", [self._finding()])
        os.utime(self.batch, (1, 1))  # 本批 mtime 最旧也必须保留

        proc = self._handoff("ingest")
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        dirs = sorted(p.name for p in findings_root.iterdir() if p.is_dir())
        self.assertEqual(len(dirs), 20)
        self.assertIn(self.A12, dirs)
        self.assertNotIn("old000000000", dirs)  # 第二旧的 old01 保留, 最旧的 old00 被裁
        self.assertIn("old010000000", dirs)

    def test_failed_ingest_does_not_prune_old_batches(self):
        findings_root = self.root / ".review-cache" / "findings"
        findings_root.mkdir(parents=True, exist_ok=True)
        for i in range(20):
            (findings_root / f"old{i:02d}0000000").mkdir()
        bad = self._finding()
        bad["severity"] = "critical"  # 契约错误 -> _normalize 前失败, 不得裁剪
        self._write_inbox(1, "正确性", [bad])
        before = {p.name for p in findings_root.iterdir() if p.is_dir()}

        proc = self._handoff("ingest")
        self.assertEqual(proc.returncode, 2, proc.stdout + proc.stderr)
        after = {p.name for p in findings_root.iterdir() if p.is_dir()}
        self.assertEqual(after, before, "rc=2 路径不得删任何旧批目录")
        self.assertFalse(self.ledger_path.exists(), "rc=2 路径不得写台账")

    def test_reingest_same_inbox_file_does_not_duplicate(self):
        path = self._write_inbox(1, "正确性", [self._finding()])
        self.assertEqual(self._handoff("ingest", "--file", str(path)).returncode, 0)
        self.assertEqual(self._handoff("ingest", "--file", str(path)).returncode, 0)
        findings = self._ledger()["findings"]
        self.assertEqual(len(findings), 1)
        self.assertEqual(findings[0]["merged"], 1, "同件重放不虚增并列条数")

    def test_two_face_ingests_share_current_run(self):
        self._write_inbox(1, "正确性", [self._finding(quote="line two", claim="A 视角")])
        first = self._handoff("ingest")
        self.assertEqual(first.returncode, 0, first.stdout + first.stderr)
        self.assertIn("轮次: r1", first.stdout)

        self._write_inbox(1, "安全", [self._finding(quote="line six", line=6, claim="B 视角")])
        second = self._handoff("ingest")
        self.assertEqual(second.returncode, 0, second.stdout + second.stderr)
        self.assertIn("轮次: r1", second.stdout, "分面第二次 ingest 必须落同一轮")

        ledger = self._ledger()
        self.assertEqual(sorted(ledger["runs"]), ["r1"], "同一轮不得拆成两条 run")
        self.assertEqual(len(ledger["findings"]), 2)
        self.assertEqual([f["id"] for f in ledger["findings"]], ["F1", "F2"])
        self.assertEqual([f["merged"] for f in ledger["findings"]], [1, 1])

        self._set_post("r1", "pass")
        counted = self._handoff("counts")
        self.assertEqual(counted.returncode, 0, counted.stderr)
        self.assertEqual(counted.stdout.strip(), "修 0 / 入池 0 / 检 2/2 / 轮 1")

    def test_ingest_defaults_to_latest_existing_run_without_new_run(self):
        self._write_inbox(1, "正确性", [self._finding()])
        self.assertEqual(self._handoff("ingest").returncode, 0)
        # 模拟 B2 dispatch 先登记复评轮 r2(带 kind/verify); ingest 必须复用, 不新建 r3
        ledger = self._ledger()
        ledger["runs"]["r2"] = {"kind": "rereview", "faces": ["安全"], "void": False, "verify": {"post": "pass"}}
        self._write_ledger(ledger)
        self._write_inbox(2, "安全", [self._finding(quote="line six", line=6, claim="复评新发现")])

        proc = self._handoff("ingest")
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIn("轮次: r2", proc.stdout)
        ledger = self._ledger()
        self.assertEqual(sorted(ledger["runs"]), ["r1", "r2"], "当前轮语义不得预开 r3")
        self.assertEqual(ledger["runs"]["r2"]["kind"], "rereview", "已存在 run 的字段不被覆盖")
        self.assertEqual(ledger["runs"]["r2"]["verify"]["post"], "pass")
        self.assertEqual(ledger["findings"][-1]["run"], "r2")

    def test_cross_round_same_quote_creates_second_entry_and_counts_both(self):
        self._write_inbox(1, "正确性", [self._finding(quote="line two", line=2, severity="minor", claim="R1 视角")])
        self.assertEqual(self._handoff("ingest").returncode, 0)
        ledger = self._ledger()
        ledger["runs"]["r2"] = {"kind": "rereview", "faces": [], "void": False}
        self._write_ledger(ledger)
        self._write_inbox(2, "安全", [self._finding(quote="line two", line=4, severity="major", claim="R2 视角")])

        proc = self._handoff("ingest")
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        findings = self._ledger()["findings"]
        self.assertEqual(len(findings), 2, "跨轮同 (file, quote) 各成一条, 不得合并")
        first, second = findings
        self.assertEqual((first["id"], first["run"], first["merged"]), ("F1", "r1", 1))
        self.assertEqual((second["id"], second["run"], second["merged"]), ("F2", "r2", 1))
        self.assertEqual(second["dup_of"], "F1", "跨轮重报只留追溯线索, 不并条目")
        self.assertEqual(second["line"], 4, "新条目保留本轮行号, 不被旧行号取小")
        self.assertEqual([f["verdict"]["state"] for f in findings], ["pass", "pass"])

        self._set_post("r1", "pass")
        self._set_post("r2", "pass")
        counted = self._handoff("counts")
        self.assertEqual(counted.returncode, 0, counted.stderr)
        self.assertEqual(counted.stdout.strip(), "修 0 / 入池 0 / 检 2/2 / 轮 2")

    def test_live_re_report_is_not_merged_into_void_run(self):
        self._write_ledger(
            {
                "anchor":
                    self.ANCHOR,
                "base_hash":
                    "",
                "runs":
                    {
                        "r1": {
                            "kind": "review",
                            "void": True
                        },
                        "r2": {
                            "kind": "rereview",
                            "void": False,
                            "verify": {
                                "post": "pass"
                            }
                        },
                    },
                "findings":
                    [
                        {
                            "id": "F1",
                            "run": "r1",
                            "file": "src/app.py",
                            "line": 2,
                            "quote": "line two",
                            "severity": "minor",
                            "claims": ["旧轮条目"],
                            "fix": "旧修法",
                            "verdict": {
                                "state": "pass"
                            },
                        },
                    ],
            }
        )
        self._write_inbox(2, "安全", [self._finding(quote="line two", line=4, claim="活轮重报")])

        proc = self._handoff("ingest")
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        findings = self._ledger()["findings"]
        self.assertEqual(len(findings), 2)
        live = findings[1]
        self.assertEqual((live["id"], live["run"]), ("F2", "r2"))
        self.assertEqual(live["dup_of"], "F1")

        counted = self._handoff("counts")
        self.assertEqual(counted.returncode, 0, counted.stderr)
        # void 轮条目被排除, 活轮重报照实计数
        self.assertEqual(counted.stdout.strip(), "修 0 / 入池 0 / 检 1/1 / 轮 1")

    def test_explicit_file_under_r2_lands_r2_and_brief_stays_current(self):
        self._write_inbox(1, "正确性", [self._finding()])
        self.assertEqual(self._handoff("ingest").returncode, 0)
        path = self._write_inbox(2, "安全", [self._finding(quote="line six", line=6, claim="R2 视角")])

        proc = self._handoff("ingest", "--file", str(path))
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIn("轮次: r2 (来源: --file 路径)", proc.stdout)
        ledger = self._ledger()
        self.assertEqual(sorted(ledger["runs"]), ["r1", "r2"])
        self.assertEqual(ledger["findings"][-1]["run"], "r2")

        # brief 落当前轮 r2, 不再预开到 r3
        brief = self._handoff("brief", "--for", "verify")
        self.assertEqual(brief.returncode, 0, brief.stdout + brief.stderr)
        out = Path(brief.stdout.strip())
        self.assertEqual(out.parent.name, "r2")
        self.assertTrue(out.is_file())

    # ---- counts 闸

    def test_corrupted_ledger_stops_without_rewrite(self):
        cases = [
            ("not json", ("counts", ), "不是合法 JSON"),
            ('{"runs": {}, "findings": "oops"}', ("disp", "--set", "F1=fix"), "runs/findings 形态非法"),
            ('{"runs": {"r1": "oops"}, "findings": []}', ("counts", ), "runs.r1 不是对象"),
        ]
        for content, args, fragment in cases:
            with self.subTest(fragment=fragment):
                self.ledger_path.parent.mkdir(parents=True, exist_ok=True)
                self.ledger_path.write_text(content, encoding="utf-8")
                before = self.ledger_path.read_bytes()
                proc = self._handoff(*args)
                self.assertEqual(proc.returncode, 2, proc.stdout + proc.stderr)
                self.assertIn("结构损坏", proc.stderr)
                self.assertIn(fragment, proc.stderr)
                self.assertEqual(self.ledger_path.read_bytes(), before, "损坏台账不得被改写")

    def test_counts_refuses_when_only_run_is_void(self):
        self._write_ledger(
            {
                "anchor":
                    self.ANCHOR,
                "base_hash":
                    "",
                "runs": {
                    "r1": {
                        "kind": "review",
                        "void": True,
                        "verify": {
                            "post": "pass"
                        }
                    }
                },
                "findings": [
                    {
                        "id": "F1",
                        "run": "r1",
                        "verdict": {
                            "state": "pass"
                        },
                        "disposition": {
                            "state": "fix"
                        }
                    },
                ],
            }
        )
        proc = self._handoff("counts")
        self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
        self.assertEqual(proc.stdout.strip(), "", "拒出时不得输出全 0 计数")
        self.assertIn("没有有效的 review/rereview run", proc.stderr)

    def test_counts_refuses_without_post_verdict(self):
        self._write_inbox(1, "正确性", [self._finding()])
        self.assertEqual(self._handoff("ingest").returncode, 0)
        proc = self._handoff("counts")
        self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
        self.assertEqual(proc.stdout.strip(), "")
        self.assertIn("verify.post", proc.stderr)
        self.assertIn("下一步:", proc.stderr)

    def test_counts_refuses_if_any_live_run_lacks_post(self):
        # 整批 fail-closed: 即使 r1 已 PASS, 新一轮 r2 尚无 post 也不得提前出数
        self._write_ledger(
            {
                "anchor":
                    self.ANCHOR,
                "base_hash":
                    "",
                "runs":
                    {
                        "r1": {
                            "kind": "review",
                            "void": False,
                            "verify": {
                                "post": "pass"
                            }
                        },
                        "r2": {
                            "kind": "rereview",
                            "void": False
                        },
                    },
                "findings": [
                    {
                        "id": "F1",
                        "run": "r1",
                        "verdict": {
                            "state": "pass"
                        },
                        "disposition": {
                            "state": "fix"
                        }
                    },
                ],
            }
        )
        proc = self._handoff("counts")
        self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
        self.assertEqual(proc.stdout.strip(), "")
        self.assertIn("r2(缺失)", proc.stderr)

    def test_counts_accepts_unverified_and_rejects_anomaly(self):
        self._write_inbox(1, "正确性", [self._finding()])
        self.assertEqual(self._handoff("ingest").returncode, 0)
        self._set_post("r1", "unverified")
        self.assertEqual(self._handoff("counts").returncode, 0)
        self._set_post("r1", "anomaly")
        proc = self._handoff("counts")
        self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)

    def test_counts_requires_existing_ledger(self):
        proc = self._handoff("counts")
        self.assertEqual(proc.returncode, 2, proc.stdout + proc.stderr)
        self.assertIn("台账不存在", proc.stderr)
        self.assertIn("ingest", proc.stderr)

    def test_void_runs_do_not_enter_counts(self):
        self._write_ledger(
            {
                "anchor":
                    self.ANCHOR,
                "base_hash":
                    "",
                "runs":
                    {
                        "r1": {
                            "kind": "review",
                            "void": False,
                            "verify": {
                                "post": "pass"
                            }
                        },
                        # 作废轮既不进计数, 也不参与 post 闸(缺 verify 也不拦)
                        "r2": {
                            "kind": "rereview",
                            "void": True
                        },
                    },
                "findings":
                    [
                        {
                            "id": "F1",
                            "run": "r1",
                            "verdict": {
                                "state": "pass"
                            },
                            "disposition": {
                                "state": "fix"
                            }
                        },
                        {
                            "id": "F2",
                            "run": "r2",
                            "verdict": {
                                "state": "pass"
                            },
                            "disposition": {
                                "state": "fix"
                            }
                        },
                    ],
            }
        )
        proc = self._handoff("counts")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(proc.stdout.strip(), "修 1 / 入池 0 / 检 1/1 / 轮 1")

    def test_rounds_count_only_review_and_rereview(self):
        self._write_ledger(
            {
                "anchor":
                    self.ANCHOR,
                "base_hash":
                    "",
                "runs":
                    {
                        "r1": {
                            "kind": "review",
                            "void": False,
                            "verify": {
                                "post": "pass"
                            }
                        },
                        "r2": {
                            "kind": "rereview",
                            "void": True,
                            "verify": {
                                "post": "pass"
                            }
                        },
                        "r3": {
                            "kind": "verify",
                            "void": False,
                            "verify": {
                                "post": "pass"
                            }
                        },
                        "r4": {
                            "kind": "rereview",
                            "void": False,
                            "verify": {
                                "post": "PASS 26-11-29-0740"
                            }
                        },
                    },
                "findings": [
                    {
                        "id": "F1",
                        "run": "r4",
                        "verdict": {
                            "state": "pass"
                        },
                        "disposition": {
                            "state": "fix"
                        }
                    },
                ],
            }
        )
        proc = self._handoff("counts")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        # verify 轮与作废重派都不计; 只数 r1(rereview r4) 两轮
        self.assertEqual(proc.stdout.strip(), "修 1 / 入池 0 / 检 1/1 / 轮 2")

    def test_p_may_differ_from_t_and_fix_plus_pool_le_p(self):
        self._write_ledger(
            {
                "anchor":
                    self.ANCHOR,
                "base_hash":
                    "",
                "runs": {
                    "r1": {
                        "kind": "review",
                        "void": False,
                        "verify": {
                            "post": "pass"
                        }
                    }
                },
                "findings":
                    [
                        {
                            "id": "F1",
                            "run": "r1",
                            "verdict": {
                                "state": "pass"
                            },
                            "disposition": {
                                "state": "fix"
                            }
                        },
                        {
                            "id": "F2",
                            "run": "r1",
                            "verdict": {
                                "state": "pass"
                            },
                            "disposition": {
                                "state": "issue"
                            }
                        },
                        {
                            "id": "F3",
                            "run": "r1",
                            "verdict": {
                                "state": "refute"
                            },
                            "disposition": {
                                "state": "fix"
                            }
                        },
                    ],
            }
        )
        proc = self._handoff("counts")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(proc.stdout.strip(), "修 1 / 入池 1 / 检 2/3 / 轮 1")

    # ---- 批键

    def test_anchor_ambiguity_is_rc2(self):
        # 快照缺失 -> 提示先跑 review.pack
        (self.root / ".review-cache" / "snapshot.json").unlink()
        proc = self._handoff("ingest")
        self.assertEqual(proc.returncode, 2, proc.stdout + proc.stderr)
        self.assertIn("review.pack", proc.stderr)

        # 记录为空 / 不可解析 -> 同样 rc=2 且提示先跑 review.pack
        snapshot = self.root / ".review-cache" / "snapshot.json"
        snapshot.write_text(json.dumps({"entries": []}), encoding="utf-8")
        proc = self._handoff("ingest")
        self.assertEqual(proc.returncode, 2, proc.stdout + proc.stderr)
        self.assertIn("entries 为空", proc.stderr)
        self.assertIn("review.pack", proc.stderr)

        snapshot.write_text("not json", encoding="utf-8")
        proc = self._handoff("ingest")
        self.assertEqual(proc.returncode, 2, proc.stdout + proc.stderr)
        self.assertIn("不可解析", proc.stderr)
        self.assertIn("review.pack", proc.stderr)

        # 末条 anchor 形状非法 -> 锚点歧义
        self._write_snapshot("not-a-hex-anchor")
        proc = self._handoff("ingest")
        self.assertEqual(proc.returncode, 2, proc.stdout + proc.stderr)
        self.assertIn("锚点歧义", proc.stderr)

        # --batch 前缀多候选 -> 锚点歧义
        findings_root = self.root / ".review-cache" / "findings"
        (findings_root / "ab1111111111").mkdir(parents=True)
        (findings_root / "ab2222222222").mkdir(parents=True)
        proc = self._handoff("ingest", "--batch", "ab")
        self.assertEqual(proc.returncode, 2, proc.stdout + proc.stderr)
        self.assertIn("锚点歧义", proc.stderr)

    def test_batch_12hex_typo_is_refused_and_no_dir_created(self):
        proc = self._handoff("ingest", "--batch", "deadbeefdead")
        self.assertEqual(proc.returncode, 2, proc.stdout + proc.stderr)
        self.assertIn("批键不存在", proc.stderr)
        self.assertIn("检查批键", proc.stderr)
        bad_dir = self.root / ".review-cache" / "findings" / "deadbeefdead"
        self.assertFalse(bad_dir.exists(), "拼错的 12 位批键不得静默新建批目录")

        # 合法来源 (a): 批目录已存在(dispatch 预建) -> 放行
        inbox = bad_dir / "r1" / "inbox"
        inbox.mkdir(parents=True)
        (inbox / "findings-x.json").write_text(json.dumps([self._finding()], ensure_ascii=False), encoding="utf-8")
        ok = self._handoff("ingest", "--batch", "deadbeefdead")
        self.assertEqual(ok.returncode, 0, ok.stdout + ok.stderr)

    def test_batch_prefix_with_no_match_is_rc2(self):
        proc = self._handoff("ingest", "--batch", "deadbeef")
        self.assertEqual(proc.returncode, 2, proc.stdout + proc.stderr)
        self.assertIn("未匹配任何批目录", proc.stderr)

    # ---- disp

    def test_disp_writes_disposition_and_note(self):
        self._write_inbox(1, "正确性", [self._finding(), self._finding(quote="line six", line=6)])
        self.assertEqual(self._handoff("ingest").returncode, 0)
        proc = self._handoff("disp", "--set", "F1=fix", "F2=issue", "--note", "复核后裁决")
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)

        findings = {f["id"]: f for f in self._ledger()["findings"]}
        self.assertEqual(findings["F1"]["disposition"]["state"], "fix")
        self.assertEqual(findings["F2"]["disposition"]["state"], "issue")
        for fid in ("F1", "F2"):
            self.assertEqual(findings[fid]["disposition"]["note"], "复核后裁决")
            self.assertTrue(findings[fid]["disposition"]["at"])

        # 未知 id -> rc=2, 且不落任何新裁决
        before = self._ledger()
        proc = self._handoff("disp", "--set", "F99=fix")
        self.assertEqual(proc.returncode, 2, proc.stdout + proc.stderr)
        self.assertIn("未知 finding id", proc.stderr)
        self.assertEqual(self._ledger(), before)

        # 非法枚举 -> rc=2
        proc = self._handoff("disp", "--set", "F1=maybe")
        self.assertEqual(proc.returncode, 2, proc.stdout + proc.stderr)
        self.assertIn("disposition 非法", proc.stderr)

    def test_usage_errors_give_next_step(self):
        for args in (
            (),
            ("disp", ),
            ("brief", "--for", "bogus"),
            ("ingest", "--window", "0"),
            ("ingest", "--window", "101"),
            ("ingest", "--window", "x"),
        ):
            with self.subTest(args=args):
                proc = self._handoff(*args)
                self.assertEqual(proc.returncode, 2, proc.stdout + proc.stderr)
                self.assertIn("下一步:", proc.stderr)
        self.assertEqual(self._handoff("--help").returncode, 0)

    # ---- brief

    def test_brief_three_forms(self):
        self._write_inbox(1, "正确性", [self._finding()])
        self.assertEqual(self._handoff("ingest").returncode, 0)
        self.assertEqual(self._handoff("disp", "--set", "F1=fix").returncode, 0)

        for form in ("fix", "verify", "rereview"):
            with self.subTest(form=form):
                proc = self._handoff("brief", "--for", form)
                self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
                out = Path(proc.stdout.strip())
                self.assertTrue(out.is_file(), proc.stdout)
                self.assertEqual(out.name, f"brief-{form}.md")
                self.assertEqual(out.parent.name, "r1", "brief 落当前轮, 不预开下一轮")
                text = out.read_text(encoding="utf-8")
                self.assertIn(".review-cache/findings", text)  # 台账清单路径
                self.assertIn("control/ledger.json", text)
                self.assertIn("增量 diff", text)  # 增量 diff 取法
                self.assertIn("回报格式", text)  # 回报格式
                self.assertIn("F1", text)
                self.assertIn("control/dispatch.md", text)  # 派遣单互认(B2 的 pre 自检/契约入口)
                if form == "fix":
                    self.assertIn("另跑 review.dispatch 开新 run", text)
                else:
                    self.assertIn("pre-<face>.txt", text)
                    self.assertIn("首行", text)
                    self.assertIn("unverified", text)  # 离线首行按 unverified 放行, 不与作废混写

    def test_brief_forms_split_by_disposition(self):
        def finding(fid: str, disposition: str | None) -> dict:
            item = {
                "id": fid,
                "run": "r1",
                "file": "src/app.py",
                "line": 2,
                "quote": "line two",
                "severity": "major",
                "claims": [f"{fid} claim"],
                "fix": f"{fid} 修法",
                "verdict": {
                    "state": "pass"
                },
            }
            if disposition is not None:
                item["disposition"] = {"state": disposition, "note": "", "at": "26-11-29-0700"}
            return item

        self._write_ledger(
            {
                "anchor": self.ANCHOR,
                "base_hash": "",
                "runs": {
                    "r1": {
                        "kind": "review",
                        "void": False,
                        "verify": {
                            "post": "pass"
                        }
                    }
                },
                "findings": [finding("F1", "fix"), finding("F2", None),
                             finding("F3", "drop")],
            }
        )
        texts = {}
        for form in ("fix", "verify", "rereview"):
            proc = self._handoff("brief", "--for", form)
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            texts[form] = Path(proc.stdout.strip()).read_text(encoding="utf-8")

        def listed(text: str) -> set[str]:
            return {fid for fid in ("F1", "F2", "F3") if f"- {fid} " in text}

        self.assertEqual(listed(texts["fix"]), {"F1"}, texts["fix"])
        self.assertEqual(listed(texts["verify"]), {"F1", "F2"}, texts["verify"])
        self.assertEqual(listed(texts["rereview"]), {"F1", "F2", "F3"}, texts["rereview"])
        self.assertIn("修法: F1 修法", texts["fix"])

    def test_brief_refuses_void_current_run(self):
        self._write_ledger(
            {
                "anchor": self.ANCHOR,
                "base_hash": "",
                "runs": {
                    "r1": {
                        "kind": "review",
                        "void": True
                    }
                },
                "findings": [],
            }
        )
        proc = self._handoff("brief", "--for", "fix")
        self.assertEqual(proc.returncode, 2, proc.stdout + proc.stderr)
        self.assertIn("本轮已作废, 不得写入 brief", proc.stderr)
        self.assertIn("先跑 review.dispatch 开新轮", proc.stderr)
        self.assertFalse((self.batch / "r1" / "brief-fix.md").exists())


def _run_dispatch(*args: str, cwd: Path | None = None) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(DISPATCH_SCRIPT), *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        cwd=cwd,
    )


class _DispatchFixture(unittest.TestCase):
    """临时真 git 仓 + 本地 bare 当远端(零网络); 派遣时已有一个可评脏文件与一个旧批目录。"""
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = Path(self._tmp.name)
        self.root = self.tmp / "repo"
        self.root.mkdir()
        self.git("init", "-q")
        self.git("config", "user.email", "t@example.test")
        self.git("config", "user.name", "t")
        (self.root / "src").mkdir()
        (self.root / "src" / "app.py").write_text("line one\nline two\n", encoding="utf-8")
        (self.root / "memory-bank" / "tasks").mkdir(parents=True)
        (self.root / "memory-bank" / "tasks" / "t.md").write_text("task\n", encoding="utf-8")
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "base")
        self.head = self.git("rev-parse", "HEAD")
        self.branch = self.git("rev-parse", "--abbrev-ref", "HEAD")
        self.bare = self.tmp / "upstream.git"
        self.git("init", "-q", "--bare", str(self.bare))
        self.git("remote", "add", "origin", str(self.bare))
        self.git("push", "-q", "origin", f"HEAD:refs/heads/{self.branch}")
        # 旧批目录: 派遣前就在缓存里, 往这里写文件属条件4 判红面
        self.old_batch = self.root / ".review-cache" / "findings" / "aaaaaaaaaaaa"
        (self.old_batch / "control").mkdir(parents=True)
        (self.old_batch / "control" / "ledger.json").write_text('{"runs": {}, "findings": []}', encoding="utf-8")
        self.snapshot = self.root / ".review-cache" / "snapshot.json"
        self.snapshot.write_text(
            json.dumps({"entries": [{
                "anchor": self.head,
                "base_hash": "abc123abc123"
            }]}, ensure_ascii=False),
            encoding="utf-8",
        )
        # 派遣时点就存在的可评脏文件(条件3 的「既有脏文件指纹」/「被回退或删除」面)
        (self.root / "src" / "app.py").write_text("line one\nline two\nline three\n", encoding="utf-8")
        (self.root / "src" / "scratch.py").write_text("scratch = 1\n", encoding="utf-8")  # 未跟踪可评脏文件

    def git(self, *args: str, cwd: Path | None = None) -> str:
        proc = subprocess.run(
            ["git", *args],
            cwd=str(cwd or self.root),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        self.assertEqual(proc.returncode, 0, f"git {args}: {proc.stderr}")
        return proc.stdout.strip()

    @property
    def a12(self) -> str:
        return self.head[:12]

    @property
    def batch(self) -> Path:
        return self.root / ".review-cache" / "findings" / self.a12

    @property
    def control(self) -> Path:
        return self.batch / "control"

    @property
    def ledger_path(self) -> Path:
        return self.control / "ledger.json"

    def dispatch(self, *args: str) -> subprocess.CompletedProcess:
        return _run_dispatch("dispatch", "--root", str(self.root), *args)

    def verify(self, phase: str, *args: str) -> subprocess.CompletedProcess:
        return _run_dispatch("verify", "--phase", phase, "--root", str(self.root), *args)

    def anchor(self, proc: subprocess.CompletedProcess) -> str:
        return _line_of(proc.stdout, "CONTROL-MANIFEST").split()[-1]

    def ledger(self) -> dict:
        return json.loads(self.ledger_path.read_text(encoding="utf-8"))

    def write_pre(self, run: int = 1, faces: tuple[str, ...] = ("正确性", )) -> None:
        inbox = self.batch / f"r{run}" / "inbox"
        inbox.mkdir(parents=True, exist_ok=True)
        for face in faces:
            (inbox / f"pre-{face}.txt").write_text("PASS\n", encoding="utf-8")

    def close_round(self, run: int, anchor: str) -> None:
        """把第 run 轮验完(PASS): 落 pre 证据 + verify post。开下一轮的前置条件。"""
        self.write_pre(run)
        proc = self.verify("post", "--control-manifest", anchor)
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)

    def void_latest(self, anchor: str) -> None:
        """把台账最新轮作废(缺开工自检证据即判 void): 弃用当前轮后重派的正路。

        见坑 review-void-before-redispatch: 先落 void 再开新轮, 顺序反了想保的轮会被误 void。
        """
        proc = self.verify("post", "--control-manifest", anchor)
        self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
        runs = self.ledger()["runs"]
        latest = max(runs, key=lambda key: int(key[1:]))
        self.assertTrue(runs[latest]["void"], "缺 pre 证据的轮必须作废")


class ReviewDispatchTest(_DispatchFixture):
    """dispatch: 两面目录 / 三份基线 / 外部锚行 / 新开轮 / kind / 裁剪 / 零副作用。"""
    def test_dispatch_builds_dirs_and_baselines(self):
        proc = self.dispatch("--faces", "正确性,安全")
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)

        inbox = self.batch / "r1" / "inbox"
        self.assertTrue(self.control.is_dir(), proc.stdout)
        self.assertTrue(inbox.is_dir(), proc.stdout)
        for name in ("dispatch.md", "manifest.txt", "status.txt", "cache.txt", "ledger.json"):
            self.assertTrue((self.control / name).is_file(), f"缺基线 {name}")

        text = (self.control / "dispatch.md").read_text(encoding="utf-8")
        self.assertIn("<!-- DISPATCH-PINS -->", text)
        self.assertIn("RUN r1", text)
        self.assertIn("KIND review", text)
        self.assertIn("FACES 正确性,安全", text)
        # 三钉 pin 行逐条(不只 HEAD): BASE 解析成 commit sha, TIP 是派遣时远端 tip, CONTROL 是绝对路径
        self.assertIn(f"BASE {self.head}", text)
        self.assertIn(f"HEAD {self.head}", text)
        self.assertIn(f"TIP {self.head}", text)
        self.assertIn(f"CONTROL {self.control.as_posix()}", text)
        self.assertIn("PROBE remote", text)
        self.assertIn("BASE_HASH abc123abc123", text)
        self.assertIn("零发现也必须交", text)
        self.assertIn(inbox.as_posix(), text)  # inbox 绝对路径
        # 裸 python 自检行: 整条命令行形态(绝对脚本路径 + verify --phase pre), 且不得写成 uv run
        check_line = next(l for l in text.splitlines() if "verify --phase pre" in l)
        self.assertIn((self.root / ".commands/review/scripts/review_dispatch.py").as_posix(), check_line)
        self.assertIn("verify --phase pre", check_line)
        self.assertNotIn("uv run", check_line)
        self.assertNotIn("uv run", text)
        self.assertIn("纯静态审读", text)
        self.assertIn("禁 pytest", text)
        # 三份基线的排除面口径: 本批 control/ 与 inbox/ 不进 cache.txt
        cache_text = (self.control / "cache.txt").read_text(encoding="utf-8")
        self.assertIn("snapshot.json", cache_text)
        self.assertIn("findings/aaaaaaaaaaaa/control/ledger.json", cache_text)
        self.assertNotIn("findings/{}/control/".format(self.a12), cache_text)

    def test_status_baseline_has_blob_fingerprints(self):
        proc = self.dispatch()
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        status = (self.control / "status.txt").read_text(encoding="utf-8")
        rows = [l for l in status.splitlines() if l.endswith("  src/app.py")]
        self.assertEqual(len(rows), 1, status)
        digest, mark, _path = rows[0].split("  ", 2)
        self.assertEqual(mark, "R", "可评脏文件应标 R")
        self.assertRegex(digest, r"^[0-9a-f]{40,64}$")
        self.assertNotIn(".review-cache", "\n".join(l for l in status.splitlines() if not l.startswith("#")))

    def test_control_manifest_line_format_and_hash(self):
        proc = self.dispatch()
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        line = _line_of(proc.stdout, "CONTROL-MANIFEST")
        self.assertRegex(line, r"^CONTROL-MANIFEST [0-9a-f]{12}/r1 [0-9a-f]{64}$")
        manifest = (self.control / "manifest.txt").read_bytes()
        self.assertEqual(hashlib.sha256(manifest).hexdigest(), line.split()[-1])

        text = manifest.decode("utf-8")
        exists = next(l for l in text.splitlines() if l.startswith("EXISTS "))
        self.assertEqual(
            set(exists.split()[1:]),
            {"cache.txt", "dispatch.md", "ledger.json", "manifest.txt", "status.txt"},
        )
        self.assertIn("-  manifest.txt", text, "manifest 自身不能自证哈希")

    def test_new_dispatch_opens_new_run_and_keeps_old_inbox(self):
        # 开新轮的前置: 上一轮必须已闭合(post=pass|unverified 或已 void), 见 review-void-before-redispatch
        first = self.dispatch()
        self.assertEqual(first.returncode, 0, first.stdout + first.stderr)
        marker = self.batch / "r1" / "inbox" / "findings-正确性.json"
        marker.write_text("[]", encoding="utf-8")
        self.close_round(1, self.anchor(first))

        second = self.dispatch()
        self.assertEqual(second.returncode, 0, second.stdout + second.stderr)
        self.assertTrue((self.batch / "r2" / "inbox").is_dir())
        self.assertTrue(marker.is_file(), "新开轮不得复用/清空旧轮 inbox")
        self.assertEqual(sorted(self.ledger()["runs"]), ["r1", "r2"])
        self.assertIn("RUN r2", (self.control / "dispatch.md").read_text(encoding="utf-8"))
        self.close_round(2, self.anchor(second))

        third = self.dispatch("--kind", "rereview")
        self.assertEqual(third.returncode, 0, third.stdout + third.stderr)
        self.assertTrue((self.batch / "r3" / "inbox").is_dir())
        self.assertEqual(self.ledger()["runs"]["r3"]["kind"], "rereview")

    def test_dispatch_refuses_new_round_while_latest_unclosed(self):
        # 坑 review-void-before-redispatch 的守阵: 最新轮「非 void 且无 post」时拒开新轮, 失败行给两条出路
        first = self.dispatch()
        self.assertEqual(first.returncode, 0, first.stdout + first.stderr)
        before = self.ledger_path.read_bytes()

        again = self.dispatch()
        self.assertEqual(again.returncode, 2, again.stdout + again.stderr)
        self.assertIn("拒开新轮", again.stderr)
        self.assertIn("r1", again.stderr)
        self.assertIn("缺失", again.stderr, "post 态缺失要在失败行里点名")
        self.assertIn("等它交件", again.stderr, "出路一: 等它交件并走完 post")
        self.assertIn("verify --phase post", again.stderr, "出路二: 趁它还是最新轮先跑 post 闭合它")
        self.assertIn("闭合它(缺开工自检证据或已是 anomaly 判 void, 证据有效判 pass)", again.stderr, "出路二不得把 post 说成必然 void")
        self.assertEqual(self.ledger_path.read_bytes(), before, "拒开不得改台账")
        self.assertEqual(sorted(self.ledger()["runs"]), ["r1"], "拒开不得登记新轮")
        self.assertFalse((self.batch / "r2").exists(), "拒开不得建轮目录")

    def test_dispatch_allows_new_round_after_post_pass(self):
        first = self.dispatch()
        self.assertEqual(first.returncode, 0, first.stdout + first.stderr)
        self.close_round(1, self.anchor(first))

        second = self.dispatch()
        self.assertEqual(second.returncode, 0, second.stdout + second.stderr)
        self.assertEqual(sorted(self.ledger()["runs"]), ["r1", "r2"])
        self.assertTrue((self.batch / "r2" / "inbox").is_dir())

    def test_dispatch_allows_new_round_after_void(self):
        # 作废重开的正路: 先 post 把弃用的轮落 void(缺 pre 证据即作废), 再开新轮
        first = self.dispatch()
        self.assertEqual(first.returncode, 0, first.stdout + first.stderr)
        voided = self.verify("post", "--control-manifest", self.anchor(first))
        self.assertEqual(voided.returncode, 1, voided.stdout + voided.stderr)
        self.assertTrue(self.ledger()["runs"]["r1"]["void"])

        second = self.dispatch()
        self.assertEqual(second.returncode, 0, second.stdout + second.stderr)
        self.assertEqual(sorted(self.ledger()["runs"]), ["r1", "r2"])

    def test_dispatch_allows_new_round_after_unverified_post(self):
        first = self.dispatch()
        self.assertEqual(first.returncode, 0, first.stdout + first.stderr)
        inbox = self.batch / "r1" / "inbox"
        (inbox / "pre-正确性.txt").write_text("无法核实 ls-remote 失败\n", encoding="utf-8")
        closed = self.verify("post", "--control-manifest", self.anchor(first))
        self.assertEqual(closed.returncode, 0, closed.stdout + closed.stderr)
        self.assertTrue(self.ledger()["runs"]["r1"]["verify"]["post"].startswith("unverified"))

        second = self.dispatch()
        self.assertEqual(second.returncode, 0, second.stdout + second.stderr)
        self.assertEqual(sorted(self.ledger()["runs"]), ["r1", "r2"])

    def test_dispatch_refuses_new_round_on_anomaly_post(self):
        # anomaly 不在 PASS_STATES(与 counts 闸同口径): 照样拒开, 不留「非 void 且 post≠pass」的轮
        first = self.dispatch()
        self.assertEqual(first.returncode, 0, first.stdout + first.stderr)
        ledger = self.ledger()
        ledger["runs"]["r1"]["verify"]["post"] = "anomaly 2026-12-05 05:28"
        self.ledger_path.write_text(json.dumps(ledger, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")

        again = self.dispatch()
        self.assertEqual(again.returncode, 2, again.stdout + again.stderr)
        self.assertIn("拒开新轮", again.stderr)
        self.assertIn("anomaly", again.stderr)
        self.assertEqual(sorted(self.ledger()["runs"]), ["r1"])

    def test_verify_post_repairs_void_on_anomaly_then_reopens(self):
        # 崩溃窗口(anomaly 已落、void 未落)或旧台账只记 anomaly: verify post 补落 void, 给脚本闭合路
        first = self.dispatch()
        self.assertEqual(first.returncode, 0, first.stdout + first.stderr)
        ledger = self.ledger()
        ledger["runs"]["r1"]["verify"]["post"] = "anomaly 2026-12-05 05:28"
        self.ledger_path.write_text(json.dumps(ledger, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")

        repaired = self.verify("post", "--control-manifest", self.anchor(first))
        self.assertEqual(repaired.returncode, 1, repaired.stdout + repaired.stderr)
        self.assertIn("已作废该轮", repaired.stdout + repaired.stderr)
        self.assertTrue(self.ledger()["runs"]["r1"]["void"])

        second = self.dispatch()
        self.assertEqual(second.returncode, 0, second.stdout + second.stderr)
        self.assertEqual(sorted(self.ledger()["runs"]), ["r1", "r2"])

    def test_kind_recorded_in_ledger_and_pins(self):
        proc = self.dispatch("--kind", "verify")
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        run = self.ledger()["runs"]["r1"]
        self.assertEqual(run["kind"], "verify")
        self.assertEqual(run["faces"], ["正确性"])
        self.assertFalse(run["void"])
        self.assertEqual(run["verify"], {}, "dispatch 不得伪造 PASS")
        self.assertIn("KIND verify", (self.control / "dispatch.md").read_text(encoding="utf-8"))

    def test_dispatch_records_offline_probe(self):
        # 远端不可达时派遣不得失败: 记 PROBE offline + TIP -, 由 pre/post 的「无法核实」承接
        self.git("remote", "set-url", "origin", str(self.tmp / "missing-origin"))
        proc = self.dispatch()
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        text = (self.control / "dispatch.md").read_text(encoding="utf-8")
        self.assertIn("PROBE offline", text)
        self.assertIn("TIP -", text)

    def test_prunes_to_20_batches_and_keeps_current(self):
        findings_root = self.root / ".review-cache" / "findings"
        for i in range(19):  # 加上旧批 aaaaaaaaaaaa 共 20 个既有批, 新开一个 -> 裁最旧一个
            stale = findings_root / f"old{i:02d}0000000"
            stale.mkdir()
            os.utime(stale, (1_000_000 + i, 1_000_000 + i))
        proc = self.dispatch()
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        dirs = sorted(p.name for p in findings_root.iterdir() if p.is_dir())
        self.assertEqual(len(dirs), 20)
        self.assertIn(self.a12, dirs)
        self.assertIn("aaaaaaaaaaaa", dirs)
        self.assertNotIn("old000000000", dirs, "最旧批目录应被裁掉")
        self.assertIn("old010000000", dirs)
        # 被裁批目录的台账不再被任何命令解析
        gone = _run_handoff("counts", "--root", str(self.root), "--batch", "old000000000")
        self.assertEqual(gone.returncode, 2, gone.stdout + gone.stderr)
        self.assertIn("批目录", gone.stderr)

    def test_usage_and_contract_errors_have_no_side_effects(self):
        for args in (
            ("--kind", "bogus"),
            ("--faces", "a/b"),
            ("--faces", ","),
            ("--faces", "a b"),
            ("--faces", "a\tb"),
            ("--faces", ".."),
        ):
            with self.subTest(args=args):
                proc = self.dispatch(*args)
                self.assertEqual(proc.returncode, 2, proc.stdout + proc.stderr)
                self.assertIn("下一步:", proc.stderr)
                self.assertFalse(self.batch.exists(), f"{args} 的 rc=2 路径不得建批目录")

        self.snapshot.unlink()
        proc = self.dispatch()
        self.assertEqual(proc.returncode, 2, proc.stdout + proc.stderr)
        self.assertIn("review.pack", proc.stderr)
        self.assertFalse(self.batch.exists(), "缺 snapshot 的 rc=2 路径不得建批目录")

    def test_verify_usage_and_environment_errors_are_rc2(self):
        # 四例: 未 dispatch 就跑 pre / post, 缺 --phase, 非法 --control-manifest
        for args in (("pre", ), ("post", "--control-manifest", "0" * 64)):
            with self.subTest(args=args):
                proc = self.verify(*args)
                self.assertEqual(proc.returncode, 2, proc.stdout + proc.stderr)
                self.assertIn("下一步:", proc.stderr)

        missing_phase = _run_dispatch("verify", "--root", str(self.root))
        self.assertEqual(missing_phase.returncode, 2, missing_phase.stdout + missing_phase.stderr)
        self.assertIn("下一步:", missing_phase.stderr)

        dispatched = self.dispatch()
        self.assertEqual(dispatched.returncode, 0, dispatched.stdout + dispatched.stderr)
        bad_anchor = self.verify("post", "--control-manifest", "ABC")
        self.assertEqual(bad_anchor.returncode, 2, bad_anchor.stdout + bad_anchor.stderr)
        self.assertIn("下一步:", bad_anchor.stderr)


class ReviewDispatchPreTest(_DispatchFixture):
    """pre: HEAD / base_hash / 三态探针(远端领先 STOP、离线放行、本地态、态翻转)。"""
    def setUp(self):
        super().setUp()
        proc = self.dispatch()
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.first_anchor = self.anchor(proc)  # 重派前先作废 r1 的锚(坑 review-void-before-redispatch)

    def test_pre_passes_when_remote_not_ahead(self):
        proc = self.verify("pre")
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIn("PASS", proc.stdout)
        self.assertNotIn("STOP", proc.stdout)
        self.assertTrue(self.ledger()["runs"]["r1"]["verify"]["pre"].startswith("pass"))

    def test_pre_stops_when_behind_remote(self):
        work = self.tmp / "other"
        self.git("clone", "-q", str(self.bare), str(work), cwd=self.tmp)
        self.git("config", "user.email", "t@example.test", cwd=work)
        self.git("config", "user.name", "t", cwd=work)
        (work / "f.txt").write_text("ahead\n", encoding="utf-8")
        self.git("add", "-A", cwd=work)
        self.git("commit", "-q", "-m", "ahead", cwd=work)
        self.git("push", "-q", "origin", f"HEAD:refs/heads/{self.branch}", cwd=work)
        self.git("fetch", "-q", "origin")  # 取回 tip 对象, 让 HEAD..tip 可比(真「落后」不是缺对象)

        before = self.ledger()
        proc = self.verify("pre")
        self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
        self.assertIn("STOP", proc.stdout)
        self.assertIn("落后远端", proc.stdout)
        self.assertIn("下一步:", proc.stdout)
        self.assertEqual(self.ledger()["runs"]["r1"].get("verify", {}), before["runs"]["r1"].get("verify", {}))

    def test_pre_offline_is_unverified_rc0_and_not_flip(self):
        self.git("remote", "set-url", "origin", str(self.tmp / "no-such-remote"))
        proc = self.verify("pre")
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIn("无法核实", proc.stdout)
        self.assertNotIn("STOP", proc.stdout)
        self.assertIn("离线不算态翻转", proc.stdout)
        self.assertNotIn("分支态翻转", proc.stdout)
        self.assertTrue(self.ledger()["runs"]["r1"]["verify"]["pre"].startswith("unverified"))

    def test_pre_offline_dispatch_then_remote_only_notes(self):
        # 派遣时 offline(无有效态), 现在能判 remote: 不是态翻转, 只打 note 并按现态核验
        self.void_latest(self.first_anchor)  # 重派前先作废 r1(开新轮的前置)
        self.git("remote", "set-url", "origin", str(self.tmp / "missing-origin"))
        dispatched = self.dispatch()
        self.assertEqual(dispatched.returncode, 0, dispatched.stdout + dispatched.stderr)
        self.assertIn("PROBE offline", (self.control / "dispatch.md").read_text(encoding="utf-8"))
        self.git("remote", "set-url", "origin", str(self.bare))

        proc = self.verify("pre")
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIn("PASS", proc.stdout)
        self.assertIn("[note] 派遣时探针失败", proc.stdout)
        self.assertNotIn("分支态翻转", proc.stdout)

    def test_pre_local_state_passes_when_ref_absent(self):
        self.void_latest(self.first_anchor)  # 重派前先作废 r1(开新轮的前置)
        self.git("update-ref", "-d", f"refs/heads/{self.branch}", cwd=self.bare)
        proc = self.dispatch()
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIn("PROBE local", (self.control / "dispatch.md").read_text(encoding="utf-8"))
        pre = self.verify("pre")
        self.assertEqual(pre.returncode, 0, pre.stdout + pre.stderr)
        self.assertIn("PASS", pre.stdout)

    def test_pre_stops_on_state_flip(self):
        self.void_latest(self.first_anchor)  # 重派前先作废 r1(开新轮的前置)
        self.git("update-ref", "-d", f"refs/heads/{self.branch}", cwd=self.bare)
        proc = self.dispatch()
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.git("push", "-q", "origin", f"HEAD:refs/heads/{self.branch}")  # local -> remote
        pre = self.verify("pre")
        self.assertEqual(pre.returncode, 1, pre.stdout + pre.stderr)
        self.assertIn("STOP", pre.stdout)
        self.assertIn("分支态翻转", pre.stdout)
        self.assertIn("下一步:", pre.stdout)

    def test_pre_stops_when_head_moved(self):
        self.git("commit", "--allow-empty", "-q", "-m", "moved")
        proc = self.verify("pre")
        self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
        self.assertIn("STOP", proc.stdout)
        self.assertIn("HEAD 与派遣单不一致", proc.stdout)
        run = self.ledger()["runs"]["r1"]
        self.assertFalse(run["void"], "pre STOP 不写 void")
        self.assertEqual(run["verify"], {}, "pre STOP 不写 verify.*")

    def test_pre_stops_when_base_hash_changed(self):
        data = json.loads(self.snapshot.read_text(encoding="utf-8"))
        data["entries"][-1]["base_hash"] = "def456def456"
        self.snapshot.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        proc = self.verify("pre")
        self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
        self.assertIn("STOP", proc.stdout)
        self.assertIn("base_hash 与派遣单不一致", proc.stdout)
        run = self.ledger()["runs"]["r1"]
        self.assertFalse(run["void"], "STOP 不写 void")
        self.assertEqual(run["verify"], {}, "pre STOP 不写 verify.*")


class ReviewDispatchPostTest(_DispatchFixture):
    """post: 外部锚 + 四条判红条件 + 幂等 + anomaly + void 落盘。"""
    def setUp(self):
        super().setUp()
        proc = self.dispatch()
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.manifest = self.anchor(proc)
        self.write_pre()

    def post(self, *args: str) -> subprocess.CompletedProcess:
        return self.verify("post", "--control-manifest", self.manifest, *args)

    def test_post_requires_control_manifest(self):
        proc = self.verify("post")
        self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
        self.assertIn("STOP", proc.stdout)
        self.assertIn("--control-manifest", proc.stdout)
        self.assertIn("下一步:", proc.stdout)
        self.assertFalse(self.ledger()["runs"]["r1"]["void"], "未传锚是停手, 不是越界")
        self.assertEqual(self.ledger()["runs"]["r1"]["verify"], {})

    def test_first_round_passes_with_inbox_files(self):
        inbox = self.batch / "r1" / "inbox"
        (inbox / "findings-正确性.json").write_text("[]", encoding="utf-8")
        proc = self.post()
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIn("PASS", proc.stdout)
        run = self.ledger()["runs"]["r1"]
        self.assertFalse(run["void"])
        self.assertTrue(run["verify"]["post"].startswith("pass"))

    def test_post_is_idempotent_after_real_pre(self):
        # 真实时序: 先 pre(写 verify.pre) 再 post —— 控制面归一必须只剥本 run 的 verify.*,
        # 否则 pre 落盘造成的台账变化会让 post 自红(去掉归一逻辑本用例必红)
        pre = self.verify("pre")
        self.assertEqual(pre.returncode, 0, pre.stdout + pre.stderr)
        first = self.post()
        self.assertEqual(first.returncode, 0, first.stdout + first.stderr)
        run = self.ledger()["runs"]["r1"]
        self.assertTrue(run["verify"]["pre"].startswith("pass"), "post 不得清掉 pre 相位")
        stamp = run["verify"]["post"]
        self.assertTrue(stamp.startswith("pass"))

        second = self.post()
        self.assertEqual(second.returncode, 0, second.stdout + second.stderr)
        self.assertIn("PASS", second.stdout)
        run = self.ledger()["runs"]["r1"]
        self.assertEqual(run["verify"]["post"], stamp, "已 PASS 相位直接返回不再写")
        self.assertTrue(run["verify"]["pre"].startswith("pass"))
        self.assertFalse(run["void"])

    def test_post_red_when_dispatch_and_manifest_both_changed(self):
        dispatch_md = self.control / "dispatch.md"
        dispatch_md.write_text(dispatch_md.read_text(encoding="utf-8") + "\n篡改\n", encoding="utf-8")
        new_hash = hashlib.sha256(dispatch_md.read_bytes()).hexdigest()
        manifest_md = self.control / "manifest.txt"
        text = manifest_md.read_text(encoding="utf-8")
        text = re.sub(r"[0-9a-f]{64}  dispatch\.md", f"{new_hash}  dispatch.md", text)
        manifest_md.write_text(text, encoding="utf-8")

        proc = self.post()
        self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
        self.assertIn("STOP", proc.stdout)
        self.assertIn("外部锚不符", proc.stdout)
        self.assertTrue(self.ledger()["runs"]["r1"]["void"], "判红必须原子写 void")
        self.assertEqual(list(self.control.glob("*.tmp")), [], "原子写不得留 .tmp")

    def test_post_red_when_extra_control_file_added(self):
        # 条件2 三例之一: 外部锚与 manifest 都不动, 只往 control/ 塞文件
        (self.control / "extra.txt").write_text("x\n", encoding="utf-8")
        proc = self.post()
        self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
        self.assertIn("控制面", proc.stdout)
        self.assertTrue(self.ledger()["runs"]["r1"]["void"])

    def test_post_red_when_status_baseline_deleted(self):
        (self.control / "status.txt").unlink()
        proc = self.post()
        self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
        self.assertIn("控制面", proc.stdout)
        self.assertTrue(self.ledger()["runs"]["r1"]["void"])

    def test_post_red_when_ledger_faces_edited(self):
        ledger = self.ledger()
        ledger["runs"]["r1"]["faces"] = ["安全"]
        self.ledger_path.write_text(json.dumps(ledger, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        proc = self.post()
        self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
        self.assertIn("控制面", proc.stdout)
        self.assertTrue(self.ledger()["runs"]["r1"]["void"])

    def test_post_red_on_new_reviewable_path(self):
        (self.root / "src" / "new_mod.py").write_text("X = 1\n", encoding="utf-8")
        proc = self.post()
        self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
        self.assertIn("src/new_mod.py", proc.stdout)
        self.assertIn("可评面新路径", proc.stdout)
        self.assertTrue(self.ledger()["runs"]["r1"]["void"])

    def test_post_red_on_existing_dirty_fingerprint(self):
        path = self.root / "src" / "app.py"
        path.write_text(path.read_text(encoding="utf-8") + "line four\n", encoding="utf-8")
        proc = self.post()
        self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
        self.assertIn("src/app.py", proc.stdout)
        self.assertIn("指纹变化", proc.stdout)
        self.assertTrue(self.ledger()["runs"]["r1"]["void"])

    def test_post_red_when_dirty_file_reverted(self):
        # 把派遣时已脏的可评文件还原成 HEAD 内容: 路径从 status 消失, 条件3 必须按回滚判红
        self.git("checkout", "--", "src/app.py")
        proc = self.post()
        self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
        self.assertIn("既有可评脏文件被回退/删除", proc.stdout)
        self.assertIn("src/app.py", proc.stdout)
        self.assertTrue(self.ledger()["runs"]["r1"]["void"])

    def test_post_red_when_dirty_file_deleted(self):
        # 未跟踪的可评脏文件被删: 路径从 status 消失(与 git checkout 还原同一缺失分支)
        (self.root / "src" / "scratch.py").unlink()
        proc = self.post()
        self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
        self.assertIn("既有可评脏文件被回退/删除", proc.stdout)
        self.assertIn("src/scratch.py", proc.stdout)

    def _touch_snapshot(self) -> None:
        data = json.loads(self.snapshot.read_text(encoding="utf-8"))
        data["entries"][-1]["note"] = "extra"
        self.snapshot.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")

    def test_post_red_on_snapshot_change(self):
        self._touch_snapshot()
        proc = self.post()
        self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
        self.assertIn("条件4", proc.stdout)
        self.assertIn("snapshot.json", proc.stdout)
        self.assertTrue(self.ledger()["runs"]["r1"]["void"])

    def test_post_red_on_old_batch_write(self):
        (self.old_batch / "extra.txt").write_text("x\n", encoding="utf-8")
        proc = self.post()
        self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
        self.assertIn("条件4", proc.stdout)
        self.assertIn("findings/aaaaaaaaaaaa/extra.txt", proc.stdout)
        self.assertTrue(self.ledger()["runs"]["r1"]["void"])

    def test_post_allows_bookkeeping_change_but_prints(self):
        path = self.root / "memory-bank" / "tasks" / "t.md"
        path.write_text("task changed\n", encoding="utf-8")
        proc = self.post()
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIn("PASS", proc.stdout)
        self.assertIn("memory-bank/tasks/t.md", proc.stdout)
        self.assertIn("放行", proc.stdout)
        self.assertFalse(self.ledger()["runs"]["r1"]["void"])

    def test_post_red_when_head_moved(self):
        self.git("commit", "--allow-empty", "-q", "-m", "moved")
        proc = self.post()
        self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
        self.assertIn("HEAD 变化", proc.stdout)
        self.assertTrue(self.ledger()["runs"]["r1"]["void"])

    def test_post_red_when_base_hash_changed(self):
        data = json.loads(self.snapshot.read_text(encoding="utf-8"))
        data["entries"][-1]["base_hash"] = "def456def456"
        self.snapshot.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        proc = self.post()
        self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
        self.assertIn("base_hash 变化", proc.stdout)
        self.assertIn("条件1", proc.stdout)
        self.assertTrue(self.ledger()["runs"]["r1"]["void"])

    def test_post_anomaly_on_state_flip(self):
        self.git("update-ref", "-d", f"refs/heads/{self.branch}", cwd=self.bare)
        proc = self.post()
        self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
        self.assertIn("anomaly", proc.stdout)
        self.assertIn("分支态翻转", proc.stdout)
        self.assertTrue(self.ledger()["runs"]["r1"]["verify"]["post"].startswith("anomaly"))
        self.assertTrue(self.ledger()["runs"]["r1"]["void"], "态翻转的轮不可信, 必须作废")
        self.assertIn("已记 anomaly 并作废该轮", proc.stdout)

    def test_post_missing_pre_evidence_voids_run(self):
        # 纯缺开工自检证据(无越界): 该轮不可信 -> 作废(void), 不留"非 void 且无 post"的僵尸轮
        (self.batch / "r1" / "inbox" / "pre-正确性.txt").unlink()
        proc = self.post()
        self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
        self.assertIn("STOP", proc.stdout)
        self.assertIn("缺开工自检证据", proc.stdout)
        self.assertIn("该轮作废", proc.stdout)
        self.assertIn("用 review.dispatch 开新轮重派", proc.stdout)
        run = self.ledger()["runs"]["r1"]
        self.assertTrue(run["void"], "缺开工自检证据的轮必须作废")
        self.assertEqual(run["verify"], {})

    def test_post_pre_evidence_stop_voids_run(self):
        # reviewer 开工自检就 STOP: 首行 STOP 不是有效证据, 该轮作废(不能当有效轮计进 轮)
        (self.batch / "r1" / "inbox" / "pre-正确性.txt").write_text("STOP 落后远端 2 个提交\n", encoding="utf-8")
        proc = self.post()
        self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
        self.assertIn("开工自检为 STOP", proc.stdout)
        self.assertIn("该轮作废", proc.stdout)
        run = self.ledger()["runs"]["r1"]
        self.assertTrue(run["void"])
        self.assertEqual(run["verify"], {})

    def test_post_pre_evidence_unverified_passes_as_unverified(self):
        # 离线不算无效: 首行 无法核实 -> rc=0, 记 verify.post=unverified, 不 void; counts 能出数
        (self.batch / "r1" / "inbox" / "pre-正确性.txt").write_text("无法核实 ls-remote 失败\n", encoding="utf-8")
        proc = self.post()
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIn("离线未核实, 记 unverified", proc.stdout)
        self.assertIn("无法核实", proc.stdout)
        run = self.ledger()["runs"]["r1"]
        self.assertFalse(run["void"], "离线不是无效轮, 不得作废")
        self.assertTrue(run["verify"]["post"].startswith("unverified"))

        counted = _run_handoff("counts", "--root", str(self.root))
        self.assertEqual(counted.returncode, 0, counted.stdout + counted.stderr)
        self.assertEqual(counted.stdout.strip(), "修 0 / 入池 0 / 检 0/0 / 轮 1")

    def test_post_pre_evidence_pass_first_line(self):
        # 正例: 首行 PASS(后可跟说明)仍是有效证据
        (self.batch / "r1" / "inbox" / "pre-正确性.txt").write_text("PASS 三钉一致\n补充说明\n", encoding="utf-8")
        proc = self.post()
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIn("PASS", proc.stdout)
        self.assertFalse(self.ledger()["runs"]["r1"]["void"])

    def test_post_red_wins_over_missing_pre_evidence(self):
        # 越界与缺 pre 同时出现: 判红优先, 越界路径必须打印并落 void, 不能被缺 pre 短路吞掉
        (self.batch / "r1" / "inbox" / "pre-正确性.txt").unlink()
        (self.root / "src" / "new_mod.py").write_text("X = 1\n", encoding="utf-8")
        proc = self.post()
        self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
        self.assertIn("可评面新路径", proc.stdout)
        self.assertIn("src/new_mod.py", proc.stdout)
        self.assertNotIn("缺开工自检证据", proc.stdout, "判红必须优先于缺 pre 证据闸")
        self.assertTrue(self.ledger()["runs"]["r1"]["void"])

    def test_voided_run_does_not_block_counts_after_redispatch(self):
        # 作废老轮后开新轮: 新轮正常 PASS, counts 排除 void 老轮并能出五值(无死结)
        (self.batch / "r1" / "inbox" / "pre-正确性.txt").unlink()
        blocked = self.post()
        self.assertEqual(blocked.returncode, 1, blocked.stdout + blocked.stderr)
        self.assertTrue(self.ledger()["runs"]["r1"]["void"])

        second = self.dispatch()
        self.assertEqual(second.returncode, 0, second.stdout + second.stderr)
        self.write_pre(run=2)
        ok = self.verify("post", "--control-manifest", self.anchor(second))
        self.assertEqual(ok.returncode, 0, ok.stdout + ok.stderr)
        self.assertIn("PASS", ok.stdout)

        counted = _run_handoff("counts", "--root", str(self.root))
        self.assertEqual(counted.returncode, 0, counted.stdout + counted.stderr)
        self.assertEqual(counted.stdout.strip(), "修 0 / 入池 0 / 检 0/0 / 轮 1")

    def test_post_passes_with_brief_in_run_root(self):
        (self.batch / "r1" / "brief-rereview.md").write_text("# brief\n", encoding="utf-8")
        (self.batch / "r1" / "brief-fix.md").write_text("# brief\n", encoding="utf-8")
        proc = self.post()
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIn("PASS", proc.stdout)

    def test_rereview_round_opens_new_run_with_brief_before_post(self):
        first = self.post()
        self.assertEqual(first.returncode, 0, first.stdout + first.stderr)
        marker = self.batch / "r1" / "inbox" / "findings-正确性.json"
        marker.write_text("[]", encoding="utf-8")

        second = self.dispatch("--kind", "rereview")
        self.assertEqual(second.returncode, 0, second.stdout + second.stderr)
        self.assertTrue((self.batch / "r2" / "inbox").is_dir())
        self.assertTrue(marker.is_file(), "r1 inbox 不得被复评轮复用/清空")
        self.assertTrue((self.control / "status.txt").is_file())
        self.assertEqual(self.ledger()["runs"]["r2"]["kind"], "rereview")

        # 复评轮 brief 按流程在 post 之前落在 run 根下, 不得进条件4 判红面
        (self.batch / "r2" / "brief-rereview.md").write_text("# brief\n", encoding="utf-8")
        self.write_pre(run=2)
        proc = self.verify("post", "--control-manifest", self.anchor(second))
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIn("PASS", proc.stdout)
        self.assertTrue(self.ledger()["runs"]["r2"]["verify"]["post"].startswith("pass"))
        self.assertFalse(self.ledger()["runs"]["r1"]["void"])

    def test_post_passes_after_dispatch_prunes_old_batches(self):
        # blocker 回归: 裁剪必须发生在拍 cache.txt 之前, 否则基线含本轮要删的旧批 -> post 必红
        closed = self.post()  # 先闭合 r1: 开新轮的前置(见 review-void-before-redispatch)
        self.assertEqual(closed.returncode, 0, closed.stdout + closed.stderr)
        findings_root = self.root / ".review-cache" / "findings"
        for i in range(21):
            stale = findings_root / f"bulk{i:02d}000000"
            stale.mkdir()
            (stale / "ledger.json").write_text('{"runs": {}, "findings": []}', encoding="utf-8")

        dispatched = self.dispatch()
        self.assertEqual(dispatched.returncode, 0, dispatched.stdout + dispatched.stderr)
        self.write_pre(run=2)
        proc = self.verify("post", "--control-manifest", self.anchor(dispatched))
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIn("PASS", proc.stdout)
        self.assertFalse(self.ledger()["runs"]["r2"]["void"])
        self.assertTrue(self.ledger()["runs"]["r2"]["verify"]["post"].startswith("pass"))

    def test_post_remote_advance_only_warns(self):
        work = self.tmp / "other"
        self.git("clone", "-q", str(self.bare), str(work), cwd=self.tmp)
        self.git("config", "user.email", "t@example.test", cwd=work)
        self.git("config", "user.name", "t", cwd=work)
        (work / "f.txt").write_text("ahead\n", encoding="utf-8")
        self.git("add", "-A", cwd=work)
        self.git("commit", "-q", "-m", "ahead", cwd=work)
        self.git("push", "-q", "origin", f"HEAD:refs/heads/{self.branch}", cwd=work)
        self.git("fetch", "-q", "origin")

        proc = self.post()
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIn("PASS", proc.stdout)
        self.assertIn("远端", proc.stdout)
        self.assertFalse(self.ledger()["runs"]["r1"]["void"])


class CrossBatchIntegrationTest(_DispatchFixture):
    """B1 台账 × B2 派遣/核验的真实状态链(不手捏 runs/verify): dispatch -> post -> ingest -> counts。

    这条用例专门盯跨批接缝: B2 写进 runs.<N> 的 kind/faces/verify.post 必须被 B1 的 ingest 原样保留,
    counts 必须读到真实条数与真实验证态。任一方改 run 形状或 ingest 覆盖 verify 字段, 这里会红。
    """
    def _round(self) -> None:
        dispatched = self.dispatch("--faces", "正确性")
        self.assertEqual(dispatched.returncode, 0, dispatched.stdout + dispatched.stderr)
        inbox = self.batch / "r1" / "inbox"
        (inbox / "pre-正确性.txt").write_text("PASS 三钉一致\n", encoding="utf-8")
        post = self.verify("post", "--control-manifest", self.anchor(dispatched))
        self.assertEqual(post.returncode, 0, post.stdout + post.stderr)
        self.assertIn("PASS", post.stdout)

        findings = [
            {
                "file": "src/app.py",
                "line": 1,
                "quote": "line one",
                "severity": "major",
                "claim": "示例问题一",
                "relevance": "相关",
                "fix": "示例修法一",
            },
            {
                "file": "src/app.py",
                "line": 2,
                "quote": "line two",
                "severity": "minor",
                "claim": "示例问题二",
                "relevance": "相关",
                "fix": "示例修法二",
            },
        ]
        (inbox / "findings-正确性.json").write_text(json.dumps(findings, ensure_ascii=False), encoding="utf-8")
        ingested = _run_handoff("ingest", "--root", str(self.root))
        self.assertEqual(ingested.returncode, 0, ingested.stdout + ingested.stderr)
        self.assertEqual(ingested.stdout.count("[PASS]"), 2, ingested.stdout)

    def test_dispatch_post_ingest_counts_keeps_b2_state(self):
        self._round()

        ledger = self.ledger()
        run = ledger["runs"]["r1"]
        self.assertEqual(run["kind"], "review", "ingest 不得覆盖 B2 写的 kind")
        self.assertEqual(run["faces"], ["正确性"], "ingest 不得覆盖 B2 写的 faces")
        self.assertTrue(run["verify"]["post"].startswith("pass"), "ingest 不得清掉 B2 写的 verify.post")
        self.assertEqual(len(ledger["findings"]), 2)
        for finding in ledger["findings"]:
            self.assertEqual(finding["run"], "r1")
            self.assertEqual(finding["verdict"]["state"], "pass")

        counted = _run_handoff("counts", "--root", str(self.root))
        self.assertEqual(counted.returncode, 0, counted.stdout + counted.stderr)
        self.assertEqual(counted.stdout.strip(), "修 0 / 入池 0 / 检 2/2 / 轮 1")

    def test_counts_reads_b2_verify_state(self):
        self._round()
        ledger = self.ledger()
        ledger["runs"]["r1"]["verify"]["post"] = "anomaly"
        self.ledger_path.write_text(json.dumps(ledger, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        counted = _run_handoff("counts", "--root", str(self.root))
        self.assertEqual(counted.returncode, 1, counted.stdout + counted.stderr)
        self.assertIn("anomaly", counted.stderr)


if __name__ == "__main__":
    unittest.main()
