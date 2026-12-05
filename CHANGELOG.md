# Changelog

本文件记录所有可感知变更; 条目格式遵 [Keep a Changelog](https://keepachangelog.com/zh-CN/1.1.0/), 分类映射自提交 gitmoji(✨→Added / 🐛→Fixed / ⚡️→Changed)。

> **版本号语义**: 当前处于 0.x 阶段(Development Status :: Beta)—— 0.x 表示「不稳定但可用」: **minor** = 功能批次, 破坏性变更也走 minor 并在条目中加粗警示; **patch** = 修复; **1.0.0** 起按标准 SemVer 承诺兼容性(判据见 memory-bank/plans/26-09-22-2318 §04)。

## [Unreleased]

### Changed

- **不兼容变更**: 组行 `key` 与 `occ_key` 线上取值改为 32 位短指纹; `state.json` 的 `transitional_missing_skips` 一并迁移到短号, 五入口只收短号(格式错 400、查不到 404)。
- **不兼容变更**: `delta=1` 协商退役, 响应 `full` 标志恒在; 旧标签版靠 version-reload 自愈, 不做双形状兼容。
- **不兼容变更**: 增量由整行 upsert 改字段级稀疏补丁(「出现即赋值」, 含 null), `singles` 改 hash 引用数组、明细从 `torrents` 物化。
- **不兼容变更**: 游标按视图分格保存(40→300 代窗口), 切视图带目标视图游标, 滑出窗口才回全量。
- `/api/state` 端点内按 `Accept-Encoding` 做 gzip(体不小于 1 KB, 带 `Vary`); 不挂全局中间件, 不碰 SSE。

## [0.2.0] - 2026-09-25

首个版本基线; 此前为开发期, 历史见 git log(基线 tag `v0.2.0` → `ce92ca2c`)。

[unreleased]: https://gitee.com/ABacker/auto-qb/compare/v0.2.0...develop
[0.2.0]: https://gitee.com/ABacker/auto-qb/compare/v0.1.0...v0.2.0
