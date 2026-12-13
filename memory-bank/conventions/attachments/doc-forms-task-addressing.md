## task 寻址

> 从 [doc-forms.md](../doc-forms.md)「task 寻址」整段外迁 (2026-12-13 cap 清零); 以下正文逐字保留, 不压文案。

`<address>` 按制品定位 task，不按 topic 合并身份；顺序固定：
1. task key 或 YAML 路径；
2. issue slug 或 .html 路径；
3. plan topic 或 .html 路径；
4. 旧 topic 仅唯一别名。
多份命中=歧义: rc=1 列候选(key/绑定 issue/status/下一步)，零写入。
显式绑定只认 task 的 plan 与 `issues[]`；级联/认链/wrap 沿此边。
doc-topic、位置参数、`--topic` 只做视图，不产生共享或认领。
共享只由显式动作建立: plan `--issues` 收编 issue, issue/plan `--task-key` 指定伴随 task, task `--from-issue` 认领历史 issue。

- 剩余人工步骤的量化口径 (判断 / 条件 / **机械 0**) 与输出契约: 计划 §05。
