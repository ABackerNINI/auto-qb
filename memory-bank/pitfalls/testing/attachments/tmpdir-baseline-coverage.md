# 坑档 tmpdir.md 外迁: 基线临时目录与覆盖率落点

> 摘要: 带覆盖率全量跑时 basetemp / 覆盖率文件的落点四条机制与处置写法，原句照搬自坑档主文件。
> 触发: basetemp, 覆盖率, COVERAGE_FILE, 仓库内, pytest 收尾崩, 回收站助手

### 测试基线的临时目录与覆盖率文件必须落在仓库外, 且 basetemp 目录本身必须**不存在**

- **触发**: 跑带覆盖率的全量。
- **判别**: 四条机制 ——
  · `--basetemp` 指到**仓库内** ⇒ 仓内删除被判越界(**5 failed + 1 error**, 是环境口径差异不是回归)。
  · 默认 basetemp 下收尾批量删 `%TEMP%\pytest-of-*` 会撞删除拦截层 ⇒ **点号全过却打不出汇总行**
    (退出码 1, 像失败)。
  · `COVERAGE_FILE` 留在仓库根 ⇒ coverage 开跑时先擦它, 删除同样被拦 ⇒ **开跑 1 秒即退出**。
  · 复用**已存在**的 basetemp ⇒ pytest 开跑前 `rm_rf` 会拉起回收站助手进程, 被记成越界 `POPEN`。
- **处置**: 写法 `COVERAGE_FILE=H:/Temp/aqb.coverage uv run pytest tests -q --basetemp=H:/Temp/<全新目录>`
  (**须在 `tempfile.gettempdir()` 之下**)。
