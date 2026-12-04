# 7360 passed + 7 skipped —— 坑档结构化 U3-U10 收口基线

> 摘要: 坑档结构化改造全量收口（YAML 数据层 / 命令面 / FTS5 索引 / kb.find / tag 闭集 / 迁移引用 / 守阵判据）
> 基线时间: 2026-12-05 02:16

## 验收数字

```
TOTAL                                                31973  31973     0%
7360 passed, 7 skipped, 14 warnings in 304.25s (0:05:04)
```

**Refs:** memory-bank/tasks/26-12-04-0912-pitfall-structure.yaml

## 本改动面

- 数据层: 846 条一条一 YAML（七类目录），516 个旧 md 与 attachments 归零；53 tag 闭集，untagged/orphan/撞词均为 0；3 条超长 fix 压缩、删段搬 notes。
- 命令面: kb.pit 五命令 + kb.find 单跳检索；FTS5 索引中文二元组与 ASCII 词干/OSA 兜底；490 处可改面引用改写，46 处不可映射逐条登记。
- 守阵: L1 7 / L2 3 / L3 3 判据与 R1–R7 红验；引用扫描只排除两份守阵测试源码的合成字面量，其它测试 .py 与 .md/.html/.toml/.yaml 的真实指针仍在 (13) 范围。
- 评审: 正确性 + 测试缺口双面四轮收敛至零 actionable（检 4/4，修 4，入池 0）；kb.check / doc.caps / ship.gate 全绿，存量文档债务不新增。
