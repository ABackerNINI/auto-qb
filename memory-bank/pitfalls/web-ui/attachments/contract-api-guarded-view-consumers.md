# 前后端数据契约 · 视图裁剪守阵覆盖的子项原文(外迁)

> 摘要: `pitfalls/web-ui/contract-api.md` 中被 P1 参数化契约守阵(全视图 × 全常驻消费者对照全量载荷基线 + 静态禁裸读)覆盖的五条子项整节原文; 主档留指针, 本件为完整原文存档。
> 触发: 同主档 `pitfalls/web-ui/contract-api.md` 的触发词(完整列表见主档头部)。

> 本文件是**外迁存档**: 以下五节原文一字未改搬来(仅相对链接下移一层 —— 本文件在 `pitfalls/web-ui/attachments/`); 处置行指向的 `contract-api-details.md` 与本件同目录, 详细步骤与实测证据仍在该文件。

### 追剧视图 `members` 是**双形态**(后端 hash 数组 / 前端成员对象)

- **触发**: 把成员写进 URL / 命令载荷 / `memberByHash` 查找(前端由 `decoratedShows` 把 hash 数组装饰成成员对象)。
- **判别**: 不归一就字符串化成 `[object Object]` ⇒ 后端 404「种子不存在」(不报错, 只有一条 toast)。
  ⇒ **"同一动作单种子正常、聚合行失败"基本就是这个形状**。
- **处置**: 详细步骤与实测证据见 [contract-api-details.md](contract-api-details.md)

### P1-1 按视图回传: 前端赋值必须"**键不存在则保留原引用**"

- **触发**: 改 `/api/state` 的视图分片 / 前端赋值。
- **判别**: 写成无条件赋值 ⇒ 每次轮询把其它两个视图**抹成空**。
- **处置**: 详细步骤与实测证据见 [contract-api-details.md](contract-api-details.md)

### 每条视图的数组集必须覆盖"该视图渲染所需的**全部**数据源"

- **触发**: 改 `VIEW_ARRAYS`。
- **判别**: 追剧页的 `shows[].members` 只是 hash, 前端要靠 `memberByHash`(groups + singles 拼)还原成员 ⇒
  只回 shows 会让整页**永久空白且不自愈**(lastRid 已记住, 之后每轮都是"版本未变不回传")。
- **处置**: 详细步骤与实测证据见 [contract-api-details.md](contract-api-details.md)

### 跨视图的派生聚合(状态分布 / chip / 状态条)必须按 `viewMode` **自取数**

- **触发**: 写跨视图呈现的派生值(2026-09-21, issue 26-09-21-0247)。
- **判别**: 后端按视图裁剪(`VIEW_ARRAYS` 的设计本意), 旧版 `distSegments` 只数 `this.groups[].members[].kind` ⇒
  两种场景 chips **全空**: ①localStorage 持久化 `autoqb.ui.view=torrents` 后首进种子页(`groups=[]` 首轮即空);
  ②在种子页停得久(轮询只刷 torrents, groups 永远空或冻结旧值)。
  表现「做种10 错误1」整行消失 —— 用户只会觉得"统计没了", 排查方向跑偏。
- **处置**: 详细步骤与实测证据见 [contract-api-details.md](contract-api-details.md)

### ⚠️ 跨视图的常驻消费者**不能**依赖按视图裁剪的阵列 (同类**已第四次**)

- **触发**: 增删 `VIEW_ARRAYS` 键 / 新增常显 UI 元素(2026-09-21)。
- **判别**: 四次同一形状 —— ①**状态栏速度**对 `groups` 求和(issue 26-09-20-1646)②**追剧页成员索引**(BUG-8)
  ③**筛选器选项**(标签/分类/站点/路径 + H&R)一律遍历 `groups` ⇒ 种子页四个弹层恒空、只剩"暂无数据"
  (H&R 是固定两档, 表现为 0/0, **更隐蔽**)④**添加种子三候选「最近使用」排序**(2026-10-09)直读
  `state.torrents` ⇒ 默认辅种页曾因 `VIEW_ARRAYS["group"]` 只回 groups + singles 拿到**空表**, 排序
  **静默退化**成纯字母序(不报错、不白屏, 只是"排序没生效"); 现行 group/show 两键已连带 torrents, 由参数化守阵钉住。
- **处置**: 详细步骤与实测证据见 [contract-api-details.md](contract-api-details.md)
