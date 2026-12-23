# git.bank-init / git.hygiene-tool 深读 (计划 26-12-23-2004)

## 人工两项与机制单点

人工 1 (每卷一次): `commands run git.bank-init -- --root <VOL>:/.../.shared`
人工 2 (每 clone 一次): `git config --local backup.bankPath "<本机中立备份裸库路径>"`

其余动作全部由 clone-local 自动维护档完成。本阶段只交付机制层与守阵测试, 不在本机真实执行 bank-init / 清理 / 硬链; 不写全局 `~/.gitconfig`、不建计划任务、不引入指针文件或环境变量、不遍历其它 clone 跑 git 命令。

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

## 参数

| 命令 | 参数 | 作用 |
|---|---|---|
| `git.bank-init` | `--root PATH` | 显式中立根 (必填, 目录名 `.shared`) |
| `git.bank-init` | `--source-url URL` | 初次镜像来源; `remote.origin.url` 恒为 Gitee 主线 |
| `git.hygiene-tool` | `--root PATH` | clone 根 (默认当前工作树) |
| `git.hygiene-tool` | `--dry-run` | 手动排查档, 不写任何文件 |
| `git.hygiene-tool` | `--upgrade` | 显式升级工具缓存 |
| 两者 | `--help` / `--safety` | 冒烟闸门探针, 不执行真动作 |
