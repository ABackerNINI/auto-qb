# 7107 passed, 23 skipped —— 流量图合并缝收口 B3-B5 全量基线

> 摘要: WEBUI 流量图合并缝收口 B3/B4a/B4b/B5 四批落地后 test.full 全量基线
> 基线时间: 2026-11-30 02:54
**Refs:** memory-bank/tasks/26-11-26-0129-webui-traffic-seam-hardening.md

## 验收数字

- `TOTAL: 31850 statements, 31850 missed, 0%` —— src 覆盖率总量行(本切片实测)
- 汇总行: `7107 passed, 23 skipped, 1 warning in 103.51s (0:01:43)`
- 环境: Linux 本机; `test.full` 经项目 task id 运行, 未手工设置 `TMPDIR`
- 侧别: **仅 Linux 本机一侧**。Windows 侧未测(本会话环境无 Windows), Linux testbed 侧的 pytest 面也未在这棵树上跑。`baseline.md` 常驻警告要求更新基线时两侧都重测, 本切片不满足该条, 读数字时按单侧快照对待, 不要拿它与另一侧的切片直接比 passed
- 范围: 分支 feat/traffic-seam-hardening-r2 @ 0b71cdd1(B3 8e4f05b5 / B4a df6dfc31 / B4b 333e171d / B5 0b71cdd1 四批落地, 测量时工作树净)

## 本改动面

- B3 收口(8e4f05b5): S3 拍门与拆步评审发现全修闭合(A 组守卫单点 `_qbCatchArm` + 上轮遗留 6 条), gate 电池 12 场景 86 检查点
- B4a(df6dfc31): S4-F5-1 stride 迟滞(新 k 连续 2 次对账一致才切换), `traffic_group_assembly.py`/`traffic_group_cache.py` + 守阵三面
- B4b(333e171d): S4-F5-2/3/4 前端点修(纵轴收敛帧过渡/换列重基直落真值/修剪线显示锚), `qb_traffic_chart.js` + 守阵 G13/G14/A7c
- B5(0b71cdd1): S5 收编(S4-4 组帧槽位基准 + S4-5 fx 空转消除 + 8 条嫌疑终态回写计划 + 崩溃窗口口径三处闭环), 守阵 4 新增 + kernel S12c-f
