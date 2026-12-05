# review.dispatch 重开拓扑会留僵尸轮, verify 只认最新轮

> 摘要: review.dispatch 重开拓扑会留僵尸轮, verify 只认最新轮, counts fail-closed 拒出
> 触发: 派遣单开出后想改拓扑(如补 --faces 多面)而重跑 review.dispatch —— 新轮建立, 旧轮留非 void 且无 verify.post

## 本篇只回答

为什么重跑 `review.dispatch` 会把 counts 卡死, 以及怎么干净恢复。

### 僵尸轮: 旧轮非 void 无 post, counts 永久拒出

- **触发**: `review.dispatch` 第一次开出 r1(如缺省单面)后发现批次 >400 行需要双面, 重跑 `--faces` —— 引擎「绝不复用旧轮」开 r2, 台账里 r1 留 `void:false, verify:{}`; 而 control/dispatch.md 是同一路径, r2 派遣单已覆盖 r1 的 manifest 实体。
- **判别**: `review.findings.counts` 报「本批非 void 轮的 verify.post 不是 pass|unverified: r1(缺失), 拒出计数」; `review.dispatch.verify` 的 `_latest_run` 按 run 号取**最大号**(不看 void), 永远够不到 r1 —— 旧轮无法经任何工具路径作废。
- **处置**: 评审尚未开始(无 findings/pre/post 证据)时, 删整批 `.review-cache/findings/<锚点>/` 目录(clone 本地 gitignored 临时态, 台账/manifest 全部可再生)后重跑 pack + dispatch 从零建账; **不要手改 ledger.json** —— 它在 control/ manifest 哈希保护内, 手改会让下一轮 post 判「控制面与外部锚不符」整轮作废。评审已开始则没有干净恢复路径, 只能人工裁决。
- **预防**: 派遣前先看 pack 的「评审规模 → 分档」行定拓扑 —— 显示「分面」(>400 行, 或 ≤400 行但命中安全敏感面)就 `--faces 正确性,测试缺口` 双面, dispatch 一次到位。**pack 与 dispatch 不要串在同一条命令里**: 串起来就没了「读分档行」这一步, 见下方复发记录。`--control-manifest` 只收 64 位小写 hex(逐字复制 CONTROL-MANIFEST 行末 sha256, 不带 `<锚点>/rN` 前缀)。
- **守阵**: 无(脚本内部拓扑判定; 本坑为流程纪律坑)。
- **首次记录**: 2026-11-30(流量图合并缝 B3 批), 现场实修 = 删批目录重开。
- **复发: 1**(2026-12-06, 流量图合并缝 B6-4a 批)—— 踩坑者就是本篇作者。pack 已打出「分档: 分面」且安全敏感面命中, 仍按缺省单面跑 `review.dispatch`, 开出 r1 才想起要双面。没命中原因(读了没照做): 处置步骤记得, 预防那句没进动作序列 —— pack 与 dispatch 串在同一条命令里连续执行, 中间没有停下来看分档。现场实修仍是删批目录重开(评审未开始, 无证据件)。
