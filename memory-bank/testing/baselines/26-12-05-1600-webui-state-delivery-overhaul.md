# 7430 passed + 9 skipped —— S7 收口后最终基线

> 摘要: S7 收口（S7a 守阵接缝修复 + 文档回写）后最终基线；G1-G6 逐项目标与实测汇总
> 基线时间: 2026-12-05 16:00

## 验收数字

```
TOTAL                                                32116  32116     0%
7430 passed, 9 skipped, 14 warnings in 246.02s (0:04:06)
```

相对上一条切片（7427 passed / 9 skipped / 1 xfailed）：passed +3、xfailed 归零（S4a/S7a 的 unrecognized 接缝 xfail 已翻转为正式守阵）。测在 S7a 接缝修复 + 文档回写全部落地的树上。Linux 侧未重测。

**Refs:** memory-bank/tasks/26-12-05-0050-webui-state-delivery-overhaul.yaml

## G1-G6 实测汇总

| 目标 | 判据 | 实测 | 结论 |
|---|---|---|---|
| G1 delta 体积 | 种子页 ≤6 KB/gzip ≤2.5 KB；辅种页 ≤12 KB/gzip ≤3 KB | 种子页 3.46/1.44 KB、辅种页 5.79/2.41 KB（见切片 26-12-05-1159）；紧奏体积 ≤ 现状 10% | 达标 |
| G2 身份 | 组行 key ≤34 B；URL 不携带文件列表；state.json 不因大组膨胀 | 组行 key = 32 位小写 hex（32 B），五入口短号 + 反查索引，state 迁移幂等守阵绿（见切片 26-12-05-0955） | 达标 |
| G3 正确性 | 逐拍吃增量 ≡ 每拍全量，三视图覆盖 11 降级源 | 镜子/模糊/11 登记点双守阵全绿；S7a 补 torrent 页 singles 与 show 页 unrecognized 两处接缝后三视图闭合（见切片 26-12-05-1159/1600） | 达标 |
| G4 脏源 | 同一变更行只进一代；空差不升版本不推 ver | S1 排空幂等回放守阵 + S4c 零发布/零→真→零→真交替守阵绿（见切片 26-12-05-0848/1334） | 达标 |
| G5 度量 | 体积守卫钉在真实抓包标定的生产形状夹具 | S0 合成夹具 311 种子/211 组/93 字段、行均 2531 B、组键 JSON 中位 2491/最大 49575 B、变更 10.29%/9.96%，三项统计与抓包口径差 ≤20%（见切片 26-12-05-0818）；真实抓包零命中比对 BLOCKED（私有目录禁读） | 达标（夹具）；抓包比对 BLOCKED |
| G6 全量拍 | 辅种页全量拍 ≤ 现状 35%（现状估算约 2.5 MB，以 S0 实测为准） | S0 夹具分组关闭库形全量拍 1574783→800801 B（gzip 342406→179873，比 0.525）（见切片 26-12-05-1256）；真机真实抓包复测 BLOCKED | 达标（夹具）；真机复测 BLOCKED |

## 本改动面（S7 收口）

- **S7a 守阵接缝修复**：S7 终审 + 独立核实两条跨批缺陷，用户拍板追加——缺陷 A（view=torrent 原不回 singles，未归组种子归组/删除后前端 singles 残留）：VIEW_ARRAYS torrent 连带回 singles hash 引用（明细仍由 torrents 桶承载，不变量 12 保持），polling.js 无条件消费 removed.singles；缺陷 B（delta.unrecognized 前端未消费，show 页滞后可达 300 代）：polling.js 出现时整份替换、缺项保留旧值，mirror xfail 翻转为正式守阵。三视图增量≡全量闭合。
- **文档回写**：architecture/webui.md 与 attachments/webui-interaction-details.md 同步分视图游标、字段级稀疏补丁、full 退役、singles hash、端点 gzip、无净变化不发布；conventions/attachments/webui-interaction.md 补契约；CHANGELOG.md Unreleased 列不兼容变更；issue 26-12-02-1321/1322 标 Superseded（被本计划取代）。
- **评审**：S7a 分面（正确性 + 测试缺口）三轮收敛至零 actionable（修 1 / 检 1/1 / 轮 3）；变异验证两处接缝消费去掉转红、vacuous 断言改真样本后变异转红。终审另核实协议键空间/members 重物化/发布链/压缩网关四接缝无缺陷。
- **未执行项（用户拍板以夹具代替并标 BLOCKED）**：真机验收、真实抓包复测——依赖私有目录 `Z:\R\Download\数据`（隐私红线禁读）与真机环境，由用户自行验收；G1/G5/G6 以 S0 生产形状夹具实测数字代替，G2/G3/G4 以守阵全绿代替。
