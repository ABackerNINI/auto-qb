# howto — 知识库结构 / 索引 / 脚本

> [SKILL.md](../SKILL.md) 只留**每次会话都要用的**(会话两端 + 立档); 结构改造的细节在这里,
> **要拆文档 / 改目录 / 动脚本 / 查索引时才读**。

## 超标文档怎么拆: 五步配方

1. **量**: 按 `##`/`###` 切段统计字符数, 对照 SKILL.md 的 cap 表定目标文件数; 同时统计引用处数(决定存根的必要性)。
2. **建**: 建 `<文档>/` 目录; 每个主题文件头部写三行头; **原句照搬, 不重写内容** —— 只做三件事:
   按动作补 `触发`、长叙事压成一句「为什么」、散落的实测数字与守阵名收进字段。
3. **生成**: 生成物已全部退役 —— 26-11-08 撤掉四族索引, 26-12-04 坑档 md / 附件 / `_index` 同批删除;
   坑档只有 `_data/<7类>/<id>.yaml`, 检索走 `kb.find`(FTS5 `_index.db` 不入库), 详见 [pitfall-lifecycle.md](pitfall-lifecycle.md)。
   不留墓碑/存根 —— git 历史即冷库, 旧引用靠 `grep` + `git log -- <旧路径>` 兜底。
4. **接线**: 更新路由(`memory-bank/README.md` 细路由 + `AGENTS.md` 粗路由)、改活文档互引、改 skill/DoD 里的路径。
   **历史文档(计划 HTML / issue 报告 / 任务档案正文)一行不改**(死链不修, 同上兜底)。
5. **守恒核对**: 迁移前的条目/段落清单(`md5` + 字节)与迁移后逐条比对, **missing 必须为 0**; 守卫与闸门转绿。

## 主题文件的三行头元数据(生成器的数据源)

```
# <标题>                                  ← 索引行用它
> 摘要: 一句话说清「这文件治什么病」        ← 索引行用它
> 触发: 推送, 同步, ref 核对               ← 动作词, 供 grep 与路由
```

三行头只留给尚存的叙述型主题文件与 `<文档>/_about.md`(目录级元数据: 标题 / 一句话 / 触发条件);
坑档条目已不走这套 —— 一条一 yaml, 字段与词表单点在 [pitfall-store.md](pitfall-store.md), 新增条目不需跑生成器。

## cap 与流水轮转

cap 的机器单点是 `_common.CAP_POLICY`, 人读镜像在 [SKILL.md](../SKILL.md) 的 cap 表(守卫钉住两者一致)——
**别在别处抄第三张表**。下限建议 1.5 KB **只 WARN**: 主题文件过小会让「读三个文件」取代「读一节」, 反而更贵。

**触顶处置 = 固定动作, 禁止压文案 (2026-11-05 用户重定调)**: 任何文件超 cap, 目标**刚好 ≤ cap**,
只做「外迁 `attachments/` → 删除死段 → 合并邻近件」; 压文案会丢事实且每次触顶都返工。
**append-only 流水触顶 = 轮转, 不是删**: `*-history.md` 这类 `log` 文件超 cap 时, 从**最老一端**
切到 ≤ cap, 外迁**同目录** `attachments/` 并原位留一行指针 ——
❌ 只搬"最老的一条"是错的: 条目大小不受控, 下次追加会立刻再触顶(2026-09-23 实测 `testing/baseline-history.md`
触顶时只剩 170 字符余量; 该文件已删, 只作史证)。`check_kb_structure.py` 报这条时会把目标字符数直接打出来;
搬运按原换行风格切分**原样**写回, 不手抄。
**当前无活体轮转目标**: 规则仍留在 `CAP_POLICY` 的 `log` 角色里, 但库内 4 份 `*-history.md`
全在 `tasks/` 与 `testing/` 的冻结档案/附件里, 不参与轮转; 活体超 cap 债务由 `doc.caps` 现算。

## 脚本(统一落在本 skill 的 `scripts/`; 文档里一律写 `<skill-dir>/scripts/…`)

全集以目录为准(`ls <skill-dir>/scripts/`); 下表按角色列全当前 31 个 `.py` 与 2 个非 py 导航资产(旧表只列 8 个, 已漂移):

| 角色 | 脚本 | 干什么 |
|---|---|---|
| 共用内核 | `_common.py` | `find_root()` / `CAP_POLICY` / `FAMILIES` / `PITFALL_CLASSES` / 三行头读取 —— 各脚本共用, 守卫也 import 它 |
| 索引生成 | `gen_kb_index.py` / `gen_all.py` | 目录 → `_index.md` 的生成器与**生成物集合单点**; 26-11-08 四族索引退役、26-12-04 坑档 `_index` 删除后**产出集合为空**, 保留供 `--check` 自证零生成物 |
| 视图生成 | `gen_active_recent.py` / `gen_baseline_recent.py` | 会话滚动状态 / 最新基线切片, 只打印不写盘; `--check` 挂 `kb.check` |
| 导航 | `nav_data.py` / `nav_server.py` / `nav_graph.js` / `nav_page.html` | `kb.nav` 本地导航页的取数 / 服务 / 前端资产, 服务模式零落盘 |
| 结构守卫 | `check_kb_structure.py` / `check_doc_templates.py` / `check_html.py` / `check_status_drift.py` / `check_mutation_anchor.py` / `check_wording.py` / `check_doc_links.py` / `timekit.py` / `gen_doc_map.py` | cap 与元数据 / 新建件模板 / HTML 闭合 / 状态漂移 / 常驻锚 / 回写措辞 / 相对链接 / 三层日期 / 认领链主键校验; 链接坏链只能机检(2026-10-06 从根 `scripts/` 迁入 `check_doc_links.py`) |
| 机器区 | `new_doc.py` / `task_yaml.py` / `task_state.py` / `wrap_session.py` / `bump_doc.py` / `flip_status.py` / `set_doc_refs.py` | 建件 / schema 与 checksum / `kb.step`+级联 / `kb.wrap` 记账 / 抬版号 / 翻状态 / 认领链回填 |
| 提交闸门 | `check_commit_gate.py` | P5 只读提交闸门: 改动必须有 task 机器 YAML / 存量 .md 档案与本次记账事件; `check` 判红绿、`inventory` 出存量只读清单, 复用 `kb.state --check --require-wrap` 检查面 |
| 坑档命令 | `pitfall_store.py` / `pitfall_cmd.py` / `pitfall_find.py` / `pitfall_index.py` | 校验内核 / `kb.pit` 五命令 / `kb.find` 单跳检索 / FTS5 建库(`_index.db` 不入库) |
| 一次性脚本 | `pitfall_import.py` / `pitfall_migrate.py` / `pitfall_tags.py` | 存量导入 / 删除与审计 / 词表与撞词审计 —— 直接跑, **不注册 `kb.*`**(命令面见 [pitfall-lifecycle.md](pitfall-lifecycle.md)) |

**「索引目录」是自发现的**: 含 `_about.md` 的目录即纳入 —— 26-11-08 四族 `_index` 退役、26-12-04 坑档 `_index` 删除后生成物集合为空; 检索 = `kb.find`(坑档) / README 路由 / `kb.nav`(人) / grep 兜底。
生成器都有 `--check`(只比对, 闸门用); 守卫**在进程内 import 检查器**(本项目测试禁止起子进程, `tests/sidefx.py` 会记账越界)。

## active-context 会话切片的四条约定

多 clone 并行下「每个收尾 DoD 都必写的单文件」是最热的冲突源 —— 最热的写点还集中在文件头同一段。
切片把它从「每会话重写头部同一段」变成「新增/更新自己的文件」, 不同文件在三方合并里结构性无冲突:

- **文件名** `YY-MM-DD-HHMM-<slug>.md`: 前缀**定宽**才能保证字典序 == 时间序(`26-9-3-34` 立刻乱序)。
  ⚠ 与 tasks/ 档案「不带时分、同天同专题必撞同路径」的故意设计**意图相反** —— 那边靠撞名暴露重复,
  这边靠带时分避撞名 —— 所以两者必须分目录, 别混。
- **不带 clone 标记**: 同分钟同名 add/add 概率极低, 撞了改 slug 重来即可。「我上次做到哪」靠 **slug 复用**检索,
  这给出的是**专题维度的时间线**, 比 clone 维度分区信息价值更高。
- **读法**: 跑 `gen_active_recent.py` / `commands run kb.active` —— **默认 4000 unicode 字符硬上限**
  (解码后 `len()`, 含页脚, 从最旧行丢起至少留 1 行; 每个来源文件只出一行, 排序键仍是「最后活动」,
  推进中的记录必在最近侧; 无 `--all` / `-n N` 逃生口, 要看步骤细节直接读档案);
  目录规模靠**归档**控制, 不靠 N。
- **不产出任何缓存文件**(没有 `_recent.md`): 缓存会过期, 一个看着可读、实际是上次运行快照的文件
  比「没跑脚本」更危险; 时间戳文件名自带时间与主题, `ls` 本身就是索引。

## 检索纪律: kb.active(最近) → kb.find(现象句) → README 路由

```
commands run kb.active     最近会话滚动状态(在办专题切片)
→ commands run kb.find <类> "<现象句>"   坑档单跳检索(--classes 看七类; 命中一条返回全文)
→ memory-bank/README.md   细路由表, 按任务选目录/文档
```

三步的预算纪律在根 `AGENTS.md` 与库内 README 取齐; 坑档细节走 `kb.find` / `kb.pit show <id>`, 不再先扫文件索引。

## 扩类 / 扩目录: 必须同时改三处

新增一个类或目录, 要同步改: ①枚举(`_common.PITFALL_CLASSES`, 仅类范畴) ②`memory-bank/README.md` 细路由
③该目录的 `_about.md`(坑档七类已无 `_about.md`, 改为同步 `_data/_tags.yaml` 词表)。少一处守卫就红。

## 回写件为何禁「待提交」断言(自指推导)

回写件随主提交一并暂存, 而提交 hash 由 tree + parent + 时间戳共同决定: 把「待提交」写进文件就改变了
tree, 从而改变它自己断言所对应的 hash —— 自指不可能(提交前说"待提交"是对的, 一旦写进被提交的 tree,
提交完成那刻它就成了错的)。缩短为「随本专题入库」这类**时不变措辞**则提交前后都成立。
「收尾回扫提交后再改回来」的兜底已由审计 `reports/26-09-27-1547` 实证失败 —— 所以判定句必须一次写对,
不留「提交后修正」的退路。带日期前缀的流水条目自带时点、不会过期, 是同一条规则下的合法例外。

## 结构相关的反模式(本仓库已踩过)

- ❌ 全量倒序输出切片清单 → 90+ 条撞壳 30KB 内联上限(2026-10-02 实测); 默认按 4000 字符硬上限取最近 K 行, 不留 `--all` 逃生口。
- ❌ 生成 `_recent.md` 之类的摘要缓存 → 会过期; 看着可读的旧快照比「没跑脚本」更危险。脚本直接打印。
- ❌ 往切片文件名里塞 clone 标记 → 把「专题维度的时间线」降级成「clone 维度的分区」; 撞名改 slug 即可。
- ❌ 在 active-context 里维护长青内容(定案口径 / 下一步候选 / 待走查) → 那些在别处都有事实源, 这里是副本, 双份必然漂移。
- ❌ 把维护规则只放在 `applyTo: 'memory-bank/**'` 的 instruction 里 → 编辑 `src/` 时该规则不在上下文, **决策点与生效点错位**。
- ❌ 手写坑档 md 视图 / 手改已删的坑档 `_index.md` → 坑档权威只有 `_data/<类>/<id>.yaml`, 检索走 `kb.find`; 格式漂移由守阵盯, 不靠生成物或手工合并。
