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
- `<stamp>` = UTC `YYYYmmdd-HHMMSS`, 可排序 (批次2 保留期按它取最近 3 份)。
- `<fp>` = 全量只读状态指纹 (10 位); 相同状态复用同一 ref, 实现幂等。
- 推库: `git push <bank> <ns>/*:<ns>/*`; 内容寻址天然去重; `git ls-remote <bank>` 即登记表, 不另造 manifest。

## 幂等

每次先只读算 `<fp>`, 与库中同 clone-id 已有备份的 fp 比对: 命中则 no-op (零对象、零 ref、零输出);
未命中才创建对象并推送。捕获提交 (stash / commit-tree) 用固定时间, 保证同内容 SHA 稳定。

## 成功静默

默认零输出 (rc=0); `--verbose` 打印捕获条数、指纹、命名空间。失败/未配置带 `[STOP]` / `[WARN]`
标记, 非零退出, 异常行可被引擎摘要挑出。属过程型命令, 无状态 no-op。

## 不在本批次范围 (批次2)

保留期回收 (每 clone 留 3 份 + 库侧按引用回收)、增量自检 (`bundle verify` / `fsck` 只扫新对象)、
内嵌 `my-commit-flow.sync`、恢复演练测试、文档回写 (AGENTS.md:69 / sync.py:116 / 坑档)。
