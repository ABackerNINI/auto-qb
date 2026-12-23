# git.bank-init / git.hygiene-tool 深读 (计划 26-12-23-2004)

## 人工两项与机制单点

人工 1 (每卷一次): `commands run git.bank-init -- --root <VOL>:/.../.shared`
人工 2 (每 clone 一次): `git config --local backup.bankPath "<本机中立备份裸库路径>"`

其余动作全部由 clone-local 自动维护档完成。不写全局 `~/.gitconfig`、不建计划任务、不引入指针文件或环境变量、不遍历其它 clone 跑 git 命令。

## bank-init (步骤 1)

- 中立根名固定为 `.shared`, 必须不在任何 clone 工作树内、不与 `backup.bankPath` 重合、不是 git 工作树。
- 在 `<root>` 下建 `auto-qb.git` (`git clone --mirror https://gitee.com/ABacker/auto-qb.git`)、`tool-cache/` 与 `DO-NOT-DELETE.md` (禁删说明模板, 纳入身份守卫)。
- 裸库落盘 `gc.pruneExpire=never`、`autobq.bank=true`、`autobq.bankId=<不可变 UUID>`、`remote.origin.url=https://gitee.com/ABacker/auto-qb.git`。`bankId` 只校验非空 UUID 格式, 不与 HEAD 比对。
- 重复执行零副作用: 已通过全部身份守卫且同级目录/说明齐全即 no-op; 已有裸库但不合规时 `[STOP]` 拒绝覆盖或改写。
- 绝不执行 `git gc --prune` / `git repack -ad` / `git prune`。

## 发现协议与身份守卫 (D17)

从当前 clone 目录起逐级向上至本卷卷根, 直接查 `<dir>/.shared/auto-qb.git`, 只接受首个通过全部守卫的裸库:

1. 路径严格符合 `<dir>/.shared/auto-qb.git`;
2. 不在当前 clone 工作树内;
3. 不与 `backup.bankPath` 重合;
4. 同卷 (Windows 盘符 / POSIX st_dev);
5. `git --git-dir=<bank> rev-parse --is-bare-repository` 为真;
6. `gc.pruneExpire=never` 且 `autobq.bank=true`;
7. `remote.origin.url` 指向 Gitee 主线;
8. `autobq.bankId` 为非空 UUID (不与 HEAD 比对);
9. 同级 `DO-NOT-DELETE.md` 存在且含禁删标记。

全部失败 -> 按 D20 独立工作并 `[WARN]`, 不写 alternates、不做硬链; clone 仍是完整独立仓库。树外 clone 不会自动并入, 不提供环境变量或指针文件覆盖通道。整个 `.shared/` (裸库 + tool-cache + DO-NOT-DELETE.md) 为单一备份/恢复单元, 恢复须回到原约定路径并复核 bankId。

## alternates 相对路径

`<bank>/objects` 相对 `<clone>/.git/objects` 换算为 POSIX 相对路径, 大小写与斜杠规范化回算解析后必须等于 `<bank>/objects`, 跨卷或不等即拒绝写入并告警。逃生: 删除本 clone 的 alternates 并 `git repack -a` 或 `git clone --dissociate`。

## state_file (D18/D21)

位置 `<clone>/.git/auto-qb-maintenance-state.json`, 随 clone 独立、天然 gitignored、不污染工作树。写入走同目录临时文件 + `os.replace` 原子替换, 由同机文件互斥锁 (Windows msvcrt / POSIX flock) 保护; 锁冲突或动作失败不推进对应档位状态, 文件损坏按「未命中」幂等重算。

必备扁平点号键:

| 键 | 含义 |
|---|---|
| `light.last_run` | 轻量档上次成功时间 (24h 节流) |
| `medium.last_fingerprint` | 中量档指纹 (随 sync 去重) |
| `heavy.last_run` | 重型档上次成功时间 (7 天或重复对象 >= 64 MiB 先到者) |
| `heavy.dup_bytes_snapshot` | 重复对象体积快照 (字节) |
| `alternates.onboarded` | alternates 已就绪标记 |
| `alerts.count` | 累计告警数 |

## 白名单清理 (D9)

自动执行, 无需 `--apply`; `--dry-run` 降为手动排查档。

- 白名单: `**/__pycache__` (含 `.pyc.<pid>` 孤儿)、`.pytest_cache`、`playwright-report`、`test-results`、`htmlcov`、`.review-cache`, 以及 `.test-reports/` 中除 `last.json` 外超过 7 天的旧报告。
- 显式排除: `.test-reports/last.json`、`.mypy_cache`、`.venv`、`.tools`、`node_modules`、`auto-qb-data/`、`config.yml`、`.git/`。
- 活跃 pytest/e2e 进程只读检测避让, 跳过并告警不中断; 禁 `taskkill`。

## 工具硬链缓存 (D4)

缓存路径由命中裸库的同级 `<bank>/../tool-cache/` 推导, 无裸库则跳过、不硬编码路径。首个执行的 clone 将 `.tools/vnu.jar` / `node_modules` 提升为只读缓存, 其余 clone 哈希校验后建 NTFS/POSIX 硬链接; 缓存只读、哈希不符或只读冲突拒绝链接并告警。显式 `--upgrade` 走「更新缓存 -> 重建链接 -> 校验哈希」, 首次提升与升级纳入同机文件互斥锁/退避重试, 冲突告警且不推进 state_file。绝不碰 `.venv`。

## 只增 fetch、本地预取与并入事务 (D19/D22)

- 固定顺序: **bank 只增 fetch -> 本地 bank 预取 -> clone 从 Gitee sync -> 本 clone `repack -a -d -l`**。
- bank 只增 fetch: 先 `ls-remote origin` 与本地 `refs/heads` 对比, 持同机文件互斥锁 `<bank>/.autobq-bank-fetch.lock` 后再 `git --git-dir=<bank> fetch origin +refs/heads/*:refs/heads/*`; 永不 prune、永不 `repack -ad`, 失败静默告警且不阻断 clone sync。
- 本地预取: `git -C <clone> fetch <bank> +refs/heads/develop:refs/remotes/objects-bank/develop` (本地磁盘、零网络), 扩展 sync 的 have 集合; `sync.py` 判落后只用 `ls-remote` 对比 HEAD、不读 `refs/remotes/*`, 故不干扰同步。
- 并入事务: `_silent_backup()` 成功保底后才写相对 alternates, 然后 `repack -a -d -l` -> `fsck --connectivity-only` -> `git count-objects -vH` 验活; 成功才写 `alternates.onboarded`; `repack` 成功前的失败仅删除本工具追加的 alternates 行 (保留既有条目) 并告警, `repack` 成功后失败必须保留 alternates 防缺对象损坏、不得手工回滚, 均不推进档位。幂等, 已并入则 no-op。
- 降级 (D16/D20): 未发现合规裸库或 bank 不可达时, 迁移前跳过 alternates 与硬链、保留本地完整对象并独立工作; 已并入后 bank 不可达则告警并停止自动维护, 不自动拆 alternates。

## 分档节流与 sync 挂载 (D21)

脚本 `disk_dedup.py` 为 clone-local 机制层, 由 `my-commit-flow.sync` 直接以 `--from-sync --stage pre|post` 静默挂载 (捕获 stdout/stderr、超时与异常静默跳过, 不改 v3.1 输出契约与退出码, 不进 `ship.commit`); 显式全量并入走先并后新: `commands run git.hygiene-tool -- --apply`。

| 档位 | 触发与节流 | 动作 |
|---|---|---|
| 轻量 | 24h | 白名单清理 + 工具硬链 + alternates 只读校验 |
| 中量 | 随每次 sync, 按 bank 指纹 no-op | bank 只增 fetch + 本地 bank 预取; 保底后首次并入事务 |
| 重型 | 7 天或 `duplicate_objects_bytes >= 64 MiB` 先到者 (git 未输出重复对象统计时按 `size + size-pack` 本地对象字节代理) | 本 clone `repack -a -d -l` + `fsck --connectivity-only` + `count-objects -vH`, 再持 `HEAVY_LOCK` 对本地 `backup.bankPath` 调 `backup.py --reclaim` (仅隔离 backup-bank, 不作用于 objects-bank; 任一子步失败 `[WARN]` + 累计 `alerts.count` 且不推进 `heavy.last_run`) |

## 换机 / 换卷沿用 (D13/D16)

跨机器分发的只是脚本与规程 (随 Gitee develop 入库), 不共享对象库、不共享盘、不携带任何绝对路径配置:

- 新机器或新卷: 每个有 clone 的卷只做一次人工 1 (`git.bank-init`), 由人显式决定本卷中立根; 单卷机器即每机一次。同卷其它 clone 与后续新建 clone 全部靠发现协议自动并入, 不再重复人工。
- 每份 clone 只做一次人工 2 (`backup.bankPath` 指向该机隔离的 backup-bank), 之后由 clone-local 自动维护档接管。
- 不跨机、不跨卷共用 bank: 每机每卷的 bank 与 backup-bank 独立, 相对 alternates 只在本卷内有效, 跨卷或跨机复制裸库均不自动生效。
- 无 bank 或 bank 未通过身份守卫 (D20): 自动档跳过 alternates 借链与 tool-cache 硬链 (未并入时只跑 clone-local 白名单清理与备份保底), 输出 `[WARN]` 且保留完整独立仓库; 重型档阈值到达时整档跳过 `repack -a -d -l` (含 `repack -l`) 与 `--reclaim`, 只累计告警且不推进 `heavy.last_run`; 日后 bank 就绪时下一次 sync 自动并入, 无需重克隆。
- bank 在并入后不可达 (D16): 输出 `[WARN]` 并停止自动维护, **绝不自动拆 alternates** (本地重复对象已由 `repack -a -d -l` 清除, 拆链会直接造成对象缺失)。处置二选一: 从备份恢复整个 `.shared/` 到原约定路径并复核 `autobq.bankId` 与 `DO-NOT-DELETE.md`, 或显式脱钩重建 (`git clone --dissociate` / 删除本 clone alternates 后 `git repack -a`)。
- 告警定位: 自动档告警统一带 `[WARN]` / `[STOP]` 前缀, 计数落在各 clone 自身 `<clone>/.git/auto-qb-maintenance-state.json` 的 `alerts.count`; 维护档挂在 `my-commit-flow.sync` 下静默运行, 排查时在单 clone cwd 内用 `git.hygiene-tool -- --dry-run --verbose` (不写文件且打印明细) 复现, 不遍历其它 clone; 单独 `--verbose` 会真实执行清理并写 state_file, 排查须配合 `--dry-run` 才零写入。

## 本机路径零硬编码

- 机制层不含任何本机绝对路径字面量 (盘符 + 用户目录 / 工作区根 / POSIX 家目录): 中立根由发现协议逐级查 `<dir>/.shared/auto-qb.git` 得到, tool-cache 由命中裸库同级推导, alternates 由 `<bank>/objects` 相对 `<clone>/.git/objects` 换算并回算校验, backup-bank 由各 clone 的 local `backup.bankPath` 读取。
- 不设指针文件、不设环境变量、不写全局 `~/.gitconfig`; fail-fast 推荐落点由本机盘符枚举动态生成, 文案里的配置示例只给占位符, 不写死具体盘符或本机目录。
- 守阵 `.commands/git/scripts/test_bank_guards.py` 用通用形态断言扫描 `.commands/git/scripts/` 与 `.commands/my-commit-flow/scripts/sync.py`, 新增本机路径字面量即判红。

## 参数

| 命令 | 参数 | 作用 |
|---|---|---|
| `git.bank-init` | `--root PATH` | 显式中立根 (必填, 目录名 `.shared`) |
| `git.bank-init` | `--source-url URL` | 初次镜像来源; `remote.origin.url` 恒为 Gitee 主线 |
| `git.hygiene-tool` | `--root PATH` | clone 根 (默认当前工作树) |
| `git.hygiene-tool` | `--dry-run` | 手动排查档, 不写任何文件 |
| `git.hygiene-tool` | `-v` / `--verbose` | 打印明细; 单独使用会真实执行清理并写 state_file, 排查须配合 `--dry-run` 才零写入 |
| `git.hygiene-tool` | `--upgrade` | 显式升级工具缓存 |
| `git.hygiene-tool` | `--apply` | 显式全量并入事务 (保底 + 只增 fetch + 预取 + alternates + repack + fsck) |
| 两者 | `--help` / `--safety` | 冒烟闸门探针, 不执行真动作 |
