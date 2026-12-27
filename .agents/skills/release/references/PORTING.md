# PORTING — release(自制: 机械化发版管线)

轨道移植 runbook 单点: [memory-bank/references/PORTING.md](../../memory-bank/references/PORTING.md) —— 双场景详版/配置落点/回落语义一律以它为准, 本件不复制, 只声明本 skill 的依赖面(照实核实)。

| 依赖面 | 内容 |
|---|---|
| 数据件 | 项目侧口径单点 `<KB>/plans/26-09-22-2318-version-management-plan.html`(版本语义/major 判据/分支模型 —— 通用性契约, SKILL.md 只留流程) |
| 配置键 | skill 脚本零项目事实(参数化设计); 项目事实全在 `.agents/skills/release/commands.toml`(远端名/gh repo/gitee+github 仓/发布分支/解释器/**tag 附注前缀** `release.step -- tag` 展开命令 `--tag-note-prefix`, 计划 26-11-17-0010 S11 批9b 外置 —— 缺省脚本回落通用附注 `release <tag>` 并打 WARN, 非静默) —— **移植改动面 = bump 配置 + commands 包 config + 口径文档**(本件拍板) |
| 可选守卫 | 无 |
| 其它 | 运行依赖: commands 引擎 + release 包 + my-commit-flow(ship) + `GITEE_TOKEN` 环境变量(未配 = 降级过渡 WARN 不失败)+ `gh` CLI + 测试门 task id(本项目实例: `test.full`/`dev.e2e`/`test.linux`) |

- **新项目绿地**: 拷 skill + release 包 → config.toml 填项目仓与远端 → 口径沿用冻结计划 26-09-22-2318 → 先走一次 patch 级冒烟发版。
- **开发中途存量(重点)**: 分支模型按项目现状填(发布分支/工作分支), 远端只一个就删镜像步; token 未配先按降级口径跑通主线 —— 八步流水与判断点以 SKILL.md 为准, 口径单点 = 冻结计划 26-09-22-2318。

## SKILL.md 外迁细节(调用方不必读, 排障/移植时才查)

以下是从 SKILL.md 瘦身外迁的实现细节、取舍理由与实施实证; 判定句本身仍自包含在 SKILL.md, 这里只留"为什么"。

- **wheel 构建为何必须走 `commands run release.step -- build`**(内部即 `uv build` 加 `--wheel` 限定): 全量 `uv build` 是 sdist→wheel 两段式, wheel 从解压 tarball 构建(无 .git), BUILD_ID 会被钩子静默跳过 —— 发布件溯源断裂。
- **步骤 ⑤ github 跑为何是发版轮唯一非静默推送**: CI 门依赖它(check-runs 读 github), 镜像口径见冻结计划; 失败即停不重试。
- **步骤 ⑧ 发布件落点**: 发布件停在 `dist/` 由用户取用, 附件上传未实现(API 面待核); gitee token 未配时口径 = tag+CHANGELOG 即发布, WARN 不失败。
- **幂等重入(黄金法则 1)的具体重入点**: tag 已存在校验指向、Release 页已存在按重入、merge 远端已同点按重入; CI 门重跑只是再轮询。每步独立 rc, 修复后从停手的那一步继续。
- **CHANGELOG 草稿无 tag 区间的处理**: 由 `release.step -- suggest --emit-changelog` 生成、agent 精修; 历史无 tag 区间用提交哈希区间。
- **版本号的兼容性语义**: 版本是兼容性契约不是进度条, 补发大积压仍按 delta 算号, 积压量由 CHANGELOG 承载; major 判据在冻结计划 26-09-22-2318。
- **触发词 "发版" 的来源**: 与「提交/入库/推上去」同列显式触发清单, 说一次 agent 全程跑完不再回问。
