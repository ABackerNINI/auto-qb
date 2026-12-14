# git.backup 深读 (计划 26-12-14-2136)

## 做什么

危险 git 操作 (rebase / merge / reset --hard / 带改动的 stash / gc --prune / 历史改写 / 跨 clone 写)
前, 用一条命令把当前 clone 的**本地独有价值**捕获成 git 对象, 挂到 backup ref 保持可达, 推到
中立内容寻址裸库。已提交历史交给远端 (Gitee develop), 本地只留独有价值; 相同内容跨 clone 只存一份。

## 配置 (每 clone 一次, 写 local)

```bash
git config --local backup.bankPath "<中性裸库路径>"
```

- 写在 `.git/config`, 抗 `git clean -fdx` / `reset --hard`, 按 clone 隔离。
- 未配置: 命令给可操作提示 (三键排序推荐 + 命令模板) 后非零退出, **不建库、不改配置、不静默落库**。
- 中立裸库不得位于任何 clone 工作目录内 (跨 clone 写禁令)。命令只校验当前 clone 这一处。
- 落点枚举按 "跨盘 > 同盘 / 非网络 > 网络 / 非 C > C" 排序; 剩余空间、网络盘、跨盘 clone 等
  复杂情况只给信息, 交人判断。机器不做路径决策。

## 捕获内容 (全量枚举, 不留判断)

| 来源 | 命令 | backup ref 后缀 |
|---|---|---|
| 本地分支 / 标签 | `git for-each-ref refs/heads refs/tags` | `heads/<名>` / `tags/<名>` |
| HEAD | `git rev-parse --verify HEAD` | `HEAD` |
| reflog 未进远端提交 | `git reflog show --all` + `rev-list --not refs/remotes` | `reflog/NNNN` |
| 已跟踪改动 | `git stash create` (固定提交时间) | `tracked` |
| 未跟踪文件 | `git hash-object -w` + 临时 index `write-tree` + `commit-tree` | `untracked` |

本机 git 2.56.1 的 `stash create` 不支持 `-u`, 故未跟踪文件另走 `hash-object -w` / `commit-tree`;
全程不碰真实工作区与 index。所有捕获对象都通过 `git update-ref` 挂到 backup ref, 防止 gc/prune 回收。

## 命名空间与推库

```
refs/backup/<clone-id>/<stamp>-<fp>/...
```

- `<clone-id>` = 主机名片段 + 仓库名片段 + (主机名|规范化仓库路径) 的 12 位短哈希, 稳定可读。
- `<stamp>` = UTC `YYYYmmdd-HHMMSS-mmm` (精确到毫秒), 定宽可排序; 同一秒内不同指纹也有时间序,
  保留期按它取最近 3 份 (见下)。`<fp>` 仍是最后一段, `rsplit("-", 1)` 解析不受影响。
- `<fp>` = 全量只读状态指纹 (10 位); 相同状态复用同一 ref, 实现幂等。
- 推库: `git push <bank> <ns>/*:<ns>/*`; 内容寻址天然去重; `git ls-remote <bank>` 即登记表, 不另造 manifest。

## 幂等

每次先只读算 `<fp>`, 与库中同 clone-id 已有备份的 fp 比对: 命中则 no-op (零对象、零 ref、零输出);
未命中才创建对象并推送。捕获提交 (stash / commit-tree) 用固定时间, 保证同内容 SHA 稳定。

## 成功静默

默认零输出 (rc=0); `--verbose` 打印捕获条数、指纹、命名空间。失败/未配置带 `[STOP]` / `[WARN]`
标记, 非零退出, 异常行可被引擎摘要挑出。属过程型命令, 无状态 no-op。

## 保留与回收 (批次2a)

推送成功后, 只对**本 clone 命名空间** `refs/backup/<clone-id>/` 做保留, 绝不碰其它 clone:

- 按快照段 `<stamp>-<fp>` 分组 (stamp 定宽到毫秒, 字典序即时间序), 最近 3 份保留, 更旧快照的全部
  leaf ref 用 `git --git-dir=<bank> update-ref -d` 从裸库删除。裸库不存在/不可达时跳过, 不报错;
  任何 leaf ref 删除失败即抛 `[STOP]` 非零退出, 不静默吞失败。
- `--keep N` 可调整保留份数, 默认 3; `N<=0` 不留任何快照, 清掉该 clone 全部快照。
- 对象回收是**显式 opt-in**: 只有传 `--reclaim` 才对裸库跑 `git gc --prune=7.days`
  (保守宽限期, 近期对象与仍被 ref 引用的对象不会被回收); 默认绝不自动 prune 共享库。
- 不新增任何配置键, `backup.bankPath` 仍是唯一配置面。

## 增量自检 (批次2a)

- 默认: 推送后用**一次** `git cat-file --batch-check` 把本次新增 ref 指向的对象一次性喂入校验,
  在裸库读取; 对象**缺失**报 `[STOP]` 并非零退出。batch-check 只看对象存在/可读, 检不出内容 hash
  被篡改。
- `--verify` 可选深检 (两件, 都在推送成功之后、prune 之前):
  - 逐新增对象内容校验: 把每个本次新增 sha 喂给 `git cat-file --batch` 读回原始字节, 按 git
    对象格式 `"<type> <size>\0" + content` 重算 SHA-1 并与期望 sha 比对 (这是 batch-check
    做不到的)。只校验本次新增对象, 不读其它 clone 的既有对象; 任一 sha 重算不符 -> `[STOP]`
    非零退出。
  - 在临时目录用本次新增 ref 造 bundle 并 `git bundle verify` 验可达性。
- 即便传了 `--verify`, 也**绝不**跑全库 `git fsck` —— 自检开销只随本次新增对象数/大小增长,
  不随库总量增长, 也不碰其它 clone 的既有对象; 默认 (不传 `--verify`) 只做轻量 batch-check,
  不做逐对象重算。

## 参数

| 参数 | 默认 | 作用 |
|---|---|---|
| `--repo PATH` | 当前 git 仓库 | 指定目标 clone |
| `-v/--verbose` | 关 | 打印捕获条数/指纹/命名空间 |
| `--keep N` | 3 | 每 clone 保留最近 N 份快照; N<=0 清空该 clone 全部快照 |
| `--reclaim` | 关 | 仅本次对裸库跑 `git gc --prune=7.days` 回收对象 |
| `--verify` | 关 | 追加逐新增对象重算 SHA-1 校验 + bundle verify 深检 |

## 后续范围

内嵌 `my-commit-flow.sync`、恢复演练测试、文档回写 (AGENTS.md:69 / sync.py:116 / 坑档) 不在本批次。
