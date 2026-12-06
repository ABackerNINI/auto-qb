# 评审派遣把全能档面名写成 all, post 判「缺开工自检证据」整轮作废

> 摘要: 评审 r1 轮把全能档面名写成 `all`(pre-all.txt / findings-all.json), post 判「缺开工自检证据」整轮作废; 正确面名看派遣单 `FACES` 行(全能档也是「正确性」); 换轮重派可恢复, 零发现轮也会作废
> 触发: review.dispatch, 面名, FACES, all, 全能档, 正确性, review.dispatch.verify, 开工自检证据, 整轮作废, 零发现轮, 重派, pre-all.txt, findings-all.json

## 本篇只回答

评审轮的面名为什么不能凭直觉填 `all`, 以及填错后整轮作废怎么恢复。

### 面名写 all: verify 认不出开工自检证据

- **触发**: `review.dispatch` 开 r1 轮时把全能档的面名凭直觉写成 `all` —— 证据件落在 `pre-all.txt` / `findings-all.json`, 而派遣单的 `FACES` 行给的是具名面(如「正确性」)。`review.dispatch.verify` 按派遣单面名找 `pre-<面名>.txt`, 找不到即判「缺开工自检证据」, 整轮作废。
- **判别**: post 输出「缺开工自检证据」并使该轮 void, 而实际上 reviewer 的 pre/post 证据文件都在, 只是文件名面名不对 —— 先读派遣单顶部的 `FACES` 行核对, 不要急着怀疑 reviewer 没做开工自检。**关键**: 零发现轮(本可算绿)同样会因面名不符被作废, 不是「没发现就没有证据」。
- **处置**: 不手改台账或证据文件名, 直接换轮重派 —— 按 `FACES` 行逐字取面名(全能档也是「正确性」, 不是 `all`), 重新 `review.dispatch` 开新轮并让 reviewer 重新走 pre/post; 旧 r1 留作废痕迹, 不计入评审数字。恢复路径干净: 评审尚未进入裁决时换轮即可, 无需删批目录。
- **预防**: `review.dispatch` 开轮后第一步就读派遣单的 `FACES` 行, 面名逐字复制进后续 pre/post 与 findings 文件名; 「全能档 = 单面且面名『正确性』」这条不能靠记忆, 派遣单是单点。
- **守阵**: 无(派遣面名是流程纪律面, 机检只在 verify 侧发现作废、不阻止面名填错)。
- **首次记录**: 2026-12-06(流量图合并缝 A2 拍身份断段修复批 r1 轮, 现场 = 换轮重派, r2-r4 正常闭合)。
- **复发**: 0
