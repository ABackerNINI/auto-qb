# 测试基线 (口径与警告)

> 摘要: 测试基线数字**一条基线一个切片**存放在 `baselines/`, 最新一条 = 单点事实源, `commands run kb.baseline` 列最近 3 条;
> 本文件只承载记录体例 / 常驻警告 / 耗时与覆盖率口径, **不存任何基线数字**。
> 触发: 基线, 测试数字, passed, skipped, 覆盖率, 耗时, 改了测试, 记基线, 数字对不上

## 口径 (2026-09-26 切片化定案: ①每文件一条基线 ②脚本列最近 3 条 ③不设 _index; 2026-12-06 S3b 起切片由提交链自动生成)

- **提交链自动生成**: 真跑 `test.full` 闸门的那批改动, 闸门全过后由 `commit.py` 调 `_slice_auto`
  从 `.test-reports/last.json` 渲染一条 `baselines/YY-MM-DD-HHMM-auto-<head8>.md` 并随该笔提交暂存 ——
  三行头 `# <数字> —— <事件>` / `> 摘要:` / `> 基线时间: YYYY-MM-DD HH:MM`(排序键),
  正文只记数字 / 耗时 / 覆盖率, 不写「本改动面」。**切片写完不改**(不可变的一次性快照)。
- **闸门复用轮不落切片**: 本轮闸门走指纹复用(未真跑 full)时提交链只打一行
  `[slice] 本轮闸门复用, 未真跑 full, 不落切片`; 未命中 full 闸门时打
  `[slice] 本批未触发 test.full 闸门, 不落切片` —— 两档都不静默。报告缺失/无效则提交直接失败, 无手建逃生口。
- **看基线**: `commands run kb.baseline`(只读查询; 默认最近 3 条, 最新一条恒为当前事实源; 排障 `--all` / `-n N` 看全量)。
- **旧切片自动裁剪, 无 `attachments/` 归档**(2026-12-11, 计划 26-12-11-1024): 真跑 full 写完新切片后机械裁剪 ——
  `baselines/` 顶层只保留时间序最新 N 条(默认 1, 配置键 `baseline_keep_recent`), 本次新切片强制纳入,
  `attachments/` 全清; 非 full / 闸门复用轮零裁剪, 删失败即停手。被删切片的引用按拍板接受死链, 不重写文档。
- **无 `_index.md` 是特性, 也不许补** —— 时间戳文件名即索引, 缓存式索引比没有更危险。
- **其它文档一律引用不手抄** (2026-10-08 方案 C, 已上守卫): README / AGENTS.md /
  tasks/ 档案 / active-context/ 切片 / 计划只写量级与"见 kb.baseline" —— 数字抄一份多一处漂移。
  - **切片正文也只写自己的 TOTAL**: 「相对上基线的逐位对比」(`passed +2 / 语句 ±0 / …`)
    不必手写 —— 要看差值, 把本片与上片两条各读一眼即可 (脚本 `kb.baseline -n 2` 现列)。
    **切片是一份测量快照, 不是一份对照表**。
  - **机检**: `check_wording.py`(判据族 B)扫 `tasks/` + `active-context/` 的裸测试数字,
    存量已冻结 (只拦新增); 挂在 `kb.check` 与提交闸门。改写口径: 正文写「见 kb.baseline」。
- **更早流水**: 2026-09-24 及更早的逐轮条目已一并切片化入 `baselines/`(按 `--all` 查);
  append-only 时代轮转出去的最老段在 [attachments/baseline-history-archive.md](attachments/baseline-history-archive.md)
  (冷库, 仅供深排障)。

## 常驻警告 (看数字前先读)

⚠ 另有包内脚本测试(`.commands/my-commit-flow/scripts/test_pipeline.py` —— 即旧的 `test_preflight.py`,
随 v3 预检下沉改名)—— 它们在 `testpaths(tests/)` **之外**, 走 `commands run test.pkg`,
已挂进提交闸门(`match = [".commands/", ".agents/skills/commands/"]`)。
**具体条数不在这里手抄**(本文件口径: 数字只写 `baselines/` 切片), 看最新一条基线的「包内脚本测试」段。
Linux (WSL 沙箱) 未重测。

> ⚠ **只测一侧就更新会立刻产生漂移** —— 改了基线就把 Windows 与 Linux 两侧**都重测**再落数字。
> 两侧**收集数相同**但 passed 可能不同(Windows 专属用例在 Linux 上 skip), 比较时别拿 passed 直接比。

## 耗时与覆盖率口径 (❗报耗时必须带区间)

- **单次数字没有意义** —— 报耗时必须带区间。每轮的采样快照随该轮切片存档(见 `baselines/` 各条的"耗时"行),
  不必随每次跑更新; 要更新的是"范围 / 中位"这层结论。
- **覆盖率口径**: 语句 / 分支 / partial 分母口径每轮随切片存档; 换默认并行后**分支 partial 比串行多 1**
  (结论不变, 数字不逐轮重采; 样本与判据见 `kb.pit show parallel-run-n-0-my-commit-flow-2026-10-03`)。
- **成因(单点: `kb.pit show perf-measurement-61d292d922`)**: 本机每次文件操作
  曾收一笔**固定开销**, **已由系统层排除项治好** ⇒ 这 3.8× 来自**环境**, 不是代码优化;
  若全量又变慢, 先按操作类型逐项复测。
- **并行**: 已是**默认**(`pyproject [tool.pytest.ini_options]` 的 `addopts = -n 8`, dev 依赖 `pytest-xdist`;
  上调依据见 `kb.pit show parallel-run-n-0-my-commit-flow-2026-10-03`);
  单文件排查用 `-n 0`。

## 缺口净额台账 (M8, 2026-11-05 定稿)

- **记什么**: 每条覆盖率基线切片在「验收数字」段记一行**缺口净额** = 本片缺口单位(miss + partial)
  − 上一条切片的缺口单位(分母同为语句+分支合并总数, 跨轮分母变了要注明)。
- **点名规则**: 净额为**正**且 **>+15 单位**的收尾轮, 必须在切片里**点名新进榜模块与原因**;
  拆分/搬家造成的重分布**注明不计**(代码没变差的进榜不是倒退)。
- **示例**(覆盖率第三轮 p0→p2, 缺口序列 319→217→118→20): 三片净额 **−102 / −99 / −98**,
  全负 ⇒ 无点名; 正数超限的反例以首轮触碰者为准补记。
