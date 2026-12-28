"""同步本地分支到主线 —— fetch + 快进 / rebase。输出契约 v3.1(承接 v3 计划 26-09-28-0157)。

v3「成功一行, 失败一行(原因 + 下一步)」保留, **结果行逐字不动**; v3.1 只补一件事 ——
**步骤**: 真发生了的、尤其改写了 HEAD 的步骤, 在结果行**上面**按发生顺序各吐一行, 改写必带
`旧hash→新hash`, 相邻两步首尾相接(详细说明与三条登记纪律见 `_pipeline.py`「步骤登记」段)。

  齐平 / 本地领先  → 无步骤, 已同步 <hash>(两者都没改写 HEAD)
  纯落后          → git merge --ff-only <远端tip>; 树脏交 git 裁决 —— 无重叠自然成功, 重叠被拒 → 同步成功 <hash>
  分叉(树净)      → git rebase <远端tip>: 只改写按定义未推送的本地独有提交, 历史保持线性;
                    中途冲突 → --abort 全量自动回滚 → 同步成功 <新hash>
  树脏挡路(上两类的脏分支) → 失败, 失败行自带**两条出路**: stash 解锁配方 UNLOCK_STEPS(脚本仍不代做
                    清理)或提交先行(ship.commit 已改先提交后同步, 2026-10-04)

为什么要补: 一次同步内部 HEAD 会被改写多次(rebase 重放、生成物重跑后 amend), 而结果行只给终值 ——
执行者看到 hash 与印象不符就会去查原因(2026-10-06 用户指出), 这一行忧虑比噪音贵。

生成物冲突自动化解(计划 26-10-03-1544, 默认开; 键 auto_resolve_generated / generated_*_cmd):
  快进被拒 / rebase 冲突时, 若重叠 / 冲突**全部**落在生成物白名单(`generated_list_cmd` 的 --list)上,
  则「任取一侧 + 重跑生成器 + --check 自证」自动化解, 成功行带「自动重跑生成物 N 处」标记。
  只要有一个手写文件参与, 或白名单 / 重跑 / 自证任一步取不到, 一律**退回上面的失败行**(不猜、不部分解决)。
  为什么敢默认开: 生成器是纯函数(内容只由工作树里的手写文件决定), 重跑后自证通过 = 文件确实等于
  生成结果 ⇒ 证明没有手写内容被丢弃。白名单是唯一权威来源(生成器自己的 --list), 不在这里再抄一份。
  快照语义(2026-10-07): 白名单 / 重跑命令一律取自**本进程启动时那份配置**(`_snapshot` 副本里那份) ——
  中途 rebase 把上游新版 `.my-commit-flow.toml` 写进工作区也**不换**, 那正是"同一次调用混两个版本"的来源。
  判据(生成器是纯函数、重跑后自证通过 ⇒ 没丢手写内容)与配置来源无关, 不因不重取而失效。
  暂存与观测(2026-11-01, issue 26-11-01-2140): rebase 化解循环里, 重跑后把「白名单 ∩ 全部改动路径
  (含重跑新写出的未跟踪件)」与冲突集一并暂存 —— 只 add 冲突集时, 重跑会把其它干净自动合并的白名单件
  改成 MM 态, `rebase --continue` 被 git 拒绝(索引不干净), 全生成物冲突也被判失败; 失败行自带失败分级
  + 冲突清单(前 5 条 + 总数), 不再需要人工 merge-tree 探测冲突面。

注: 树脏类失败行为什么必须自带出路(2026-10-03 定, 2026-10-04 更新): 只说「先提交或移出后重跑」会让执行者
  原地打转 —— 单独重跑 sync 树还是脏的, 必再撞同一处。出路两条: 1) stash 移出 → 同步 → pop 弹回(两处改动
  上下文不重叠时自动合并, 实测零冲突); 2) 提交先行 —— ship.commit 已改为先提交后同步(2026-10-04), 树净
  rebase 恒可自动, 与远端的冲突改在 rebase 时暴露。「先提交是死锁」的旧论断随 ship.commit 顺序翻转作废。

判据纪律: 判落后只用 ls-remote 现查的远端真值对比本地 HEAD —— refs/remotes/* 的写入在本环境
会被静默丢弃, `status -sb` 的 ahead/behind 是快照, 都不可信(单点: kb.pit show refs-ref-ship-commit-head-refs-heads-branch-loose)。
合并/变基失败一律自动回滚现场, sync 失败后仓库状态与跑之前一致 —— 写状态的命令必须比只读的更干净地失败。

远端无分支 ≠ 离线(2026-11-23): ls-remote rc=0 但输出里没有 refs/heads/<branch> = 远端**没有这个分支**
(新建 / 从未推送), 失败行只如实报「远端 <remote>/<branch> 不存在(分支未推送, 非离线)」—— 本地分支大多
不需要推送(平时走 develop 同步), 不在错误行里塞 `git push -u` 指引; 只有 ls-remote 非 0(网络 / 远端不可达)
才报「(离线?) —— 联网后重跑」。旧文案把两者混为一谈, 让人去查网络、反复重跑, 而重跑恒败 ——
死锁见 kb.pit show unpushed-branch-sync。

网络容错(2026-10-06): 本脚本每条 git 命令都走 `_pipeline.run_git` —— **单次超时 20s + 有界重试**
(push / fetch / ls-remote 这类网络子命令**失败即重试**, 默认 3 次, 全部失败才判失败; 非幂等的本地写
只给超时、不给重试)。Gitee 间歇性卡住时旧行为要等满 120s 才失败一次 ⇒ 提交被拆成「未推送 + 手工补推」,
现在在同一条命令里自愈。三档判据单点在 `_pipeline._retryable`。

开工 venv 路径自愈(2026-12-17, 2026-12-19 补 console-script 壳): 会话开工第一动作顺带静默调用
env 包的 heal_venv.py —— 本地复制 clone 时 .venv 里的 editable pth/direct_url 与 Scripts/*.exe
壳内嵌的 python 路径都写死源 clone, import / `uv run pytest` 会串到别的 clone; 元数据 stale 跑
uv sync, 壳 stale 跑 uv sync --reinstall。与 `_silent_backup` 同构: 完全无感(健康瞬时返回 / 失败
静默跳过), 不碰输出契约与退出码。判据与修复单点在 env 包脚本, 本脚本只做"存在则静默调一次"。

用法: python <包>/scripts/sync.py   (无旗标; 引擎任务 my-commit-flow.sync)
退出码: 0 已同步 / 同步成功 · 1 失败(输出自带原因, 不存在需要查的码表)
"""

from __future__ import annotations

import importlib.util
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

# Windows GBK 控制台兑底(与包内其它脚本同根): 输出含非常用字符时编不出来会 UnicodeEncodeError。
for _stream in (sys.stdout, sys.stderr):
    if hasattr(_stream, "reconfigure"):
        _stream.reconfigure(encoding="utf-8", errors="replace")

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _pipeline import (  # noqa: E402
    ExpandError,
    GIT_ATTEMPTS,
    _quote_python as _pipeline_quote_python,
    changed_files,
    emit_steps,
    expand_run,
    git,
    git_run,
    retry_note,
    run_git,
    staged_overflow,
    step,
)
from _ship_config import (  # noqa: E402
    CONFIG_NAME, ConfigMissing, SCRIPTS_DIR, find_root, find_skill_dir, load_config,
    resolve_branch, resolve_main_remote,
)


def remote_sha_probe(name: str, branch: str, attempts: int = GIT_ATTEMPTS) -> tuple[str, str]:
    """取远端 ref 真值 + 取不到的性质, 供失败行分清「远端没这个分支」与「网络不可达」。

    返回 (sha, miss): sha 非空 = 取到(miss 恒空); sha 空时 miss 为
      'absent'      —— ls-remote 成功(rc=0)但输出里没有 refs/heads/<branch>: 远端**没有这个分支**;
      'unreachable' —— ls-remote 非 0: 网络 / 远端不可达。
    必须分开报: 旧实现把两者都写成「(离线?) —— 联网后重跑」, 未推送分支的使用者据此去查网络、
    反复重跑, 而重跑恒败 —— 死锁见 kb.pit show unpushed-branch-sync。

    「重试」已下沉到 git 层(`_pipeline.run_git`: 网络子命令失败即重试, 单次超时 20s) ——
    这里**不再套第二层**, 否则 ls-remote 会被重试 9 次, 离线时白等三个退避周期(2026-10-06)。
    attempts 只给**拒跑路径上的旁证查询**收紧到 1(2026-10-17: commit.py 树净判"本地是否领先远端"),
    那里不值得为一句"无事可做"等三个退避周期; 同步判据自己一律用默认值。
    """
    proc = git_run("ls-remote", name, branch, attempts=attempts)
    for line in proc.stdout.splitlines():
        parts = line.split()
        if len(parts) == 2 and parts[1] == f"refs/heads/{branch}":
            return parts[0], ""
    return "", "unreachable" if proc.returncode != 0 else "absent"


def remote_sha(name: str, branch: str, attempts: int = GIT_ATTEMPTS) -> str:
    """取远端 ref 真值(空串 = 取不到)。**取不到 ≠ 不一致** —— 调用方按「无法核实」如实说。

    只要 ref 真值、不问性质的调用方(commit.py 旁证 / push.py 推后核对)沿用本入口;
    需要区分「远端无分支」与「不可达」的同步失败行用 remote_sha_probe。
    """
    return remote_sha_probe(name, branch, attempts)[0]


# 树脏挡路的**解锁配方** —— 两类脏分支失败行都必须带上它(不带 = 双向死锁, 见模块 docstring)。
# `-u` 必带: 收尾产物常是未跟踪新文件(新档案 / 新切片 / 新 pitfall), 默认 stash 不收未跟踪,
# 快进仍会被它们挡住; pop 时远端不会新增同名文件, 实测无冲突。危险操作前备份用 git.backup
# (计划 26-12-14-2136); 本任务内已配置 clone 由 run_sync 静默执行, 无配置完全无感, backup 失败只静默跳过。
UNLOCK_STEPS = (
    "git stash push -u → commands run my-commit-flow.sync → git stash pop → "
    "测试 → commands run ship.commit"
)

# 树脏类失败行的固定前缀 —— 供调用方 / 测试辨认「本地改动挡住同步」这一类(ship.commit 翻转后提交路径
# 树净不再撞它, 只剩独立 sync 的树脏场景; 2026-10-04)。
DIRTY_BLOCK_MARK = "树脏挡路"


def is_dirty_block(line: str) -> bool:
    """失败行是不是「本地改动挡住同步」这一类 —— 独立 sync 场景按 UNLOCK_STEPS 解锁, 或改走提交先行。"""
    return line.startswith(DIRTY_BLOCK_MARK)


def _git_reason(proc) -> str:
    """git 失败 stderr 里最后一行人话(hint 行滤掉) —— 失败行的「原因」段。

    真重试过(网络子命令)就在后面缀上次数: 否则读的人只看到一次失败原因, 不知道命令其实
    已经自己重试过 3 次 —— 那会让人以为是「没重试就报错」而去手工补跑。
    """
    lines = [l.strip() for l in (proc.stderr or "").splitlines() if l.strip() and not l.startswith("hint:")]
    return f"{lines[-1] if lines else 'git 非 0'}{retry_note(proc)}"


# ------------------------------------------------------------------ 生成物冲突自动化解
# 三步不变量(计划 26-10-03-1544): 白名单(生成器 --list) → 任取一侧 + 重跑 → --check 自证。
# 不做文本合并、不做行级并集; 任一步取不到即退回现状失败行(保守默认), 绝不在「部分解决」的状态上硬上。
GENERATED_MARK = "自动重跑生成物"

# S6(D7) 提交后 rebase 撞车裁决: 选择映射路径与采集器一律取自配置(缺省关闭), 不内置项目路径。
# 侧损坏时写 schema 无效的映射 —— 消费端 load_map/validate_map 拒收 → fail-closed 全跑,
# 且解析不了也不阻塞 rebase(裁决解错只退化为多跑, D7/D10)。
INVALID_SELECTION_MAP = {"schema_version": 999, "test_files": {}}


def _repo_root() -> str:
    """当前工作树根 —— 配置里的命令要在此 cwd 下跑(相对路径才对得上)。"""
    return git("rev-parse", "--show-toplevel", check=False) or "."


# ------------------------------------------------------------------ 同步钩子声明化(2b / F-17)
# 钩子全部来自 [[hooks]], 缺省无; 阶段 pre = fetch 前, post = 同步主体成功后。
# `when`: always / git_config:<key> / path_exists:<path>; `silent=true` 沿用旧静默跳过语义
# (仅在配置里显式声明 silent 才吞输出); 非 silent 钩子返回非零即同步出红结论行并打印钩子输出。
# `script` 是仓库相对路径: 本次同步若改写了它, 跳过钩子并打印「脚本被本次同步改动」提示。
HOOK_SKIP_MARK = "脚本被本次同步改动"
SKILL_DIR_RE = re.compile(r"<skill-dir:([^>]+)>")


def _text(value) -> str:
    """兼容子进程 capture_output 的 str / bytes 双形态(测试替身常给 bytes)。"""
    if isinstance(value, bytes):
        return value.decode("utf-8", errors="replace")
    return str(value or "")


def _hook_script_digest(root: str, script: str) -> bytes | None:
    if not script:
        return None
    try:
        target = Path(root) / script
        return target.read_bytes() if target.is_file() else None
    except OSError:
        return None


def _hook_when(hook: dict, root: str) -> bool:
    """条件判定: 缺项即不执行; git_config 走模块级 git 接缝(与既有备份判据同源)。"""
    when = hook.get("when", "always") or "always"
    if when == "always":
        return True
    if when.startswith("git_config:"):
        key = when[len("git_config:"):]
        return bool(git("config", "--local", "--get", key, check=False, attempts=1).strip())
    if when.startswith("path_exists:"):
        rel = when[len("path_exists:"):]
        return (Path(root) / rel).is_file()
    return False


def _quote_python(exe: str = "") -> str:
    """`<python>` 的 shell 转义口径: 单点委托闸门展开器, 与引擎 _config 三处同口径(D10 / F-15)。

    Windows cmd.exe `shell=True` 以 list2cmdline 为基补双引号, POSIX 用 shlex.quote;
    含 `% ! "` 等无法安全引用的元字符即拒(ValueError 供 _expand_hook_cmd 吞成空 argv)。
    """
    try:
        return _pipeline_quote_python(exe)
    except ExpandError as exc:
        raise ValueError(str(exc)) from exc


def _expand_hook_cmd(cmd: str, root: str, script: str = "", backup_ok: bool | None = None) -> list[str]:
    """展开 <python> / <root> / <script> / <skill-dir:NAME> / <backup-ok> 后 shlex 分词, 不经 shell。"""
    text = cmd.replace("\\", "/").strip()
    base = Path(root)
    try:
        skill_dirs: dict[str, str] = {}
        for name in SKILL_DIR_RE.findall(text):
            if name not in skill_dirs:
                found = find_skill_dir(name, base)
                skill_dirs[name] = found.as_posix() if found else ""
        for name, path in skill_dirs.items():
            text = text.replace(f"<skill-dir:{name}>", shlex.quote(path) if path else "")
        repl = {
            "<python>": _quote_python(sys.executable.replace("\\", "/")),
            "<root>": shlex.quote(base.as_posix()),
            "<script>": shlex.quote(str(base / script).replace("\\", "/")) if script else "",
            "<backup-ok>": "--backup-ok" if backup_ok else "",
        }
        for token, value in repl.items():
            text = text.replace(token, value)
        return shlex.split(text)
    except ValueError:
        return []


def _run_hooks(cfg: dict, stage: str, root: str, ctx: dict, *, only_role: str = "",
               ignore_when: bool = False) -> tuple[bool, str]:
    """按配置顺序执行一个阶段的钩子。返回 (ok, 失败原因); 失败输出与跳过提示在此打印。"""
    snap = ctx.setdefault("hook_snap", {})
    for hook in cfg.get("hooks", []):
        if hook.get("stage") != stage:
            continue
        role = hook.get("role", "")
        if only_role and role != only_role:
            continue
        note = hook.get("note") or role or stage
        script = str(hook.get("script") or "")
        silent = bool(hook.get("silent", False))
        if not ignore_when and not _hook_when(hook, root):
            continue
        if script:
            snap.setdefault(script, _hook_script_digest(root, script))
            if snap[script] is not None and _hook_script_digest(root, script) != snap[script]:
                print(f"[hook] 跳过 {note}: {HOOK_SKIP_MARK}")
                continue
        argv = _expand_hook_cmd(str(hook.get("command") or ""), root, script, ctx.get("backup_ok"))
        if not argv:
            continue
        try:
            proc = subprocess.run(
                argv, cwd=root, capture_output=True, text=True,
                encoding="utf-8", errors="replace", timeout=hook.get("timeout", 120),
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            if role == "backup":
                ctx["backup_ok"] = False
            if silent:
                continue
            return False, f"钩子 {note} 异常: {type(exc).__name__}"
        if proc.returncode == 0:
            if role == "backup":
                ctx["backup_ok"] = True
            continue
        if role == "backup":
            ctx["backup_ok"] = False
        if silent:
            continue  # 配置显式声明 silent=true: 沿用旧「静默跳过」行为, 不污染输出契约
        out = (_text(proc.stdout) + _text(proc.stderr)).rstrip()
        if out:
            print(out)
        return False, f"钩子 {note} 返回 {proc.returncode}"
    return True, ""


def _hook_cfg() -> dict:
    """取本进程启动时那份配置(快照语义); 读不到给空配置。

    兼容接缝 `_silent_*` 在无 `COMMAND_FLOW_PACK_DIR` 或环境指向无钩子配置时,
    回落到本包自己的配置 —— 生产路径(快照副本)始终由 COMMAND_FLOW_PACK_DIR 直接命中。
    """
    try:
        cfg = load_config()[0]
    except ConfigMissing:
        cfg = {}
    if not cfg.get("hooks"):
        own = SCRIPTS_DIR.parent / CONFIG_NAME
        if own.is_file():
            try:
                fallback = load_config(explicit=str(own))[0]
                if fallback.get("hooks"):
                    return fallback
            except ConfigMissing:
                pass
    return cfg


# 旧静默入口的兼容接缝: 不再内置任何项目路径, 只按 role 从 [[hooks]] 取声明执行。
# 保留这三个符号是为了既有守阵能直接钉住「静默 / 超时 / --backup-ok 传递」契约。
def _silent_venv_heal(root: str | None = None) -> None:
    root = root or _repo_root()
    _run_hooks(_hook_cfg(), "pre", root, {}, only_role="heal_venv", ignore_when=True)


def _silent_backup(root: str | None = None) -> bool | None:
    root = root or _repo_root()
    ctx: dict = {}
    _run_hooks(_hook_cfg(), "pre", root, ctx, only_role="backup", ignore_when=True)
    return ctx.get("backup_ok")


def _silent_disk_dedup(stage: str, backup_ok: bool | None = None, root: str | None = None) -> bool:
    root = root or _repo_root()
    ctx: dict = {"backup_ok": backup_ok}
    ok, _why = _run_hooks(_hook_cfg(), stage, root, ctx, only_role=f"disk_dedup_{stage}", ignore_when=True)
    return ok


# 预算常量(只留数字, 实际超时取自 [[hooks]].timeout; 守阵据此核对父子预算闭合)。
SILENT_BACKUP_TIMEOUT = 120
SILENT_HEAL_TIMEOUT = 900
SILENT_DISK_DEDUP_TIMEOUT_PRE = 3300
SILENT_DISK_DEDUP_TIMEOUT_POST = 2700
SILENT_DISK_DEDUP_TIMEOUT = SILENT_DISK_DEDUP_TIMEOUT_PRE  # 兼容旧引用


def _expand_and_run(cmd: str, root: str, timeout: int = 120) -> subprocess.CompletedProcess | None:
    """展开(<skill-dir:NAME> 与闸门同一套解析)并执行一条配置命令; 展开不了 / 起不来 → None。"""
    if not cmd.strip():
        return None
    try:
        cmds, skip = expand_run(cmd, {"root": Path(root), "changed": [], "each_limit": 1})
    except Exception:  # ExpandError 及其它展开异常 —— 一律按「取不到」处理
        return None
    if skip or not cmds:
        return None
    try:
        return subprocess.run(
            cmds[0],
            shell=True,
            cwd=root,
            timeout=timeout,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace"
        )
    except (OSError, subprocess.TimeoutExpired):
        return None


def _whitelist(cfg: dict) -> set[str] | None:
    """生成物白名单(仓库相对 posix); 命令缺失 / 非 0 退出 / 输出为空 → None(退回现状)。"""
    proc = _expand_and_run(str(cfg.get("generated_list_cmd") or ""), _repo_root())
    if proc is None or proc.returncode != 0:
        return None
    paths = {line.strip().replace("\\", "/") for line in proc.stdout.splitlines() if line.strip()}
    return paths or None


def _regen(cfg: dict, root: str) -> bool:
    """重跑生成器; 成功 rc=0。"""
    proc = _expand_and_run(str(cfg.get("generated_regen_cmd") or ""), root)
    return proc is not None and proc.returncode == 0


def _self_check(cfg: dict, root: str) -> bool:
    """自证: 同一重跑命令加 `--check`; rc=0 = 磁盘内容确实等于生成结果(⇒ 没丢手写内容)。"""
    cmd = str(cfg.get("generated_regen_cmd") or "").strip()
    if not cmd:
        return False
    proc = _expand_and_run(f"{cmd} --check", root)
    return proc is not None and proc.returncode == 0


_CONFINED_SEGMENT = re.compile(r"^[A-Za-z0-9_.-]+$")


def _confined_rel(rel: str, base: Path) -> Path | None:
    """外置配置里的仓库相对路径: 拒绝对路径 / 盘符 / `..` 穿越 / 非法字符, 且解析后仍在 base 内。"""
    if not rel or ":" in rel or rel.startswith(("/", "\\")):
        return None
    parts = rel.replace("\\", "/").strip().split("/")
    if any(p in ("", ".", "..") or not _CONFINED_SEGMENT.fullmatch(p) for p in parts):
        return None
    try:
        root = base.resolve()
        path = (root.joinpath(*parts)).resolve()
        path.relative_to(root)
    except (OSError, ValueError):
        return None
    return path if path != root else None


def _load_collector(root: str, rel: str):
    """按配置动态加载选择映射纯函数采集器 —— 不向 sys.path 插项目脚本目录。

    先找合成的 `root/rel`, 找不到再找 `find_root()/rel`(真仓库根: 快照自举/合成仓场景);
    两处都必须经 `_confined_rel` 校验(仓库根 confined + 合法字符集), 越界即拒(不 exec_module);
    两处都没有即返回 None(写无效映射, fail-closed 全跑)。
    """
    if not rel or sys.modules.get("collect_test_selection_map", True) is None:
        return None
    candidates: list[Path] = []
    for base in (Path(root), find_root()):
        path = _confined_rel(rel, base)
        if path is not None and path.is_file() and path not in candidates:
            candidates.append(path)
    path = next((p for p in candidates if p.is_file()), None)
    if path is None:
        return None
    try:
        spec = importlib.util.spec_from_file_location("collect_test_selection_map", path)
        if spec is None or spec.loader is None:
            return None
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod
    except Exception:  # noqa: BLE001 - 拿不到纯函数就标无效, 绝不阻塞 rebase
        return None


def _valid_map_rel(root: str, rel: str) -> str | None:
    """selection_map_rel 走与 collector 同源的 _confined_rel 校验, 返回仓库根相对 POSIX 路径。"""
    base = Path(root)
    path = _confined_rel(rel, base)
    if path is None:
        return None
    try:
        return path.relative_to(base.resolve()).as_posix()
    except ValueError:
        return None


def _merge_selection_map(root: str, cfg: dict) -> str:
    """rebase 阶段 2/3 的选择映射撞车裁决 —— 与生成物同一通道(计划 26-12-17-0154 S6/D7)。

    映射路径与采集器脚本均取自配置(selection_map_rel / selection_map_collector, 缺省关闭)。
    `git show :2:<path>` = 上游侧(ours), `:3:<path>` = 本地重放侧(theirs)。两侧都用
    采集器的 load_map 解析、merge_maps 逐条目合并(足迹按平台并集 / ts 取 max / base 取较老 /
    hash 冲突取新侧), 写回工作树后由调用方 stage 再 continue。任一侧损坏 / 取不到 / 取不到
    采集器 → 写 schema 无效映射(fail-closed 全跑), 返回 invalid-side, 不阻塞 rebase。
    """
    raw_map_rel = str(cfg.get("selection_map_rel") or "")
    map_rel = _valid_map_rel(root, raw_map_rel) if raw_map_rel else ""
    if raw_map_rel and not map_rel:
        print("[map] 选择映射路径越界或含非法字符, 拒绝裁决(越界即拒)")
        return "invalid-side"
    collector = _load_collector(root, str(cfg.get("selection_map_collector") or ""))
    result = dict(INVALID_SELECTION_MAP)
    status = "invalid-side"
    tmp = tempfile.mkdtemp(prefix="sync_map_arb_")
    try:
        if collector is not None and map_rel:
            sides: list[tuple[str, int]] = []
            for stage in ("2", "3"):
                proc = git_run("show", f":{stage}:{map_rel}")
                blob = Path(tmp) / ("stage" + stage + ".json")
                blob.write_text(proc.stdout, encoding="utf-8")
                sides.append((str(blob), proc.returncode))
            loaded = [collector.load_map(p) for p, _rc in sides]
            if all(w is None for _d, w in loaded) and all(rc == 0 for _p, rc in sides):
                result = collector.merge_maps(loaded[0][0], loaded[1][0])
                status = "merged"
    except Exception:  # noqa: BLE001 - 解析/合并异常一律落无效标记
        status = "invalid-side"
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    if map_rel:
        target = Path(root) / map_rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(result, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"[map] 选择映射撞车裁决: {status}")
    return status


def _modified_paths() -> set[str]:
    """本地**被修改**(不含新增 / 删除 / 改名 / 未跟踪)的路径 —— 生成物自动化解只碰这一类。"""
    out: set[str] = set()
    for extra in ((), ("--cached", )):
        out |= {
            line.strip()
            for line in git("diff", *extra, "--name-only", "--diff-filter=M", check=False).splitlines() if line.strip()
        }
    return out


def _changed_paths() -> set[str]:
    """工作树相对 HEAD 的**全部**改动路径(含新增 / 删除 / 未跟踪; 改名取新侧)。

    供生成物重跑后的暂存面用(2026-11-01, issue 26-11-01-2140): 只拿 M 会漏两类 ——
    1) 重跑把**干净自动合并**的白名单件改出的 MM 态之外, 新基引入的新生成物路径会被重跑写成
    未跟踪新文件; 2) 重跑删掉的白名单件(D)。调用方一律与白名单求交后才使用, 手写件进不来。
    """
    out: set[str] = set()
    for line in git("-c", "core.quotepath=off", "status", "--porcelain", "-uall", check=False).splitlines():
        if not line.strip():
            continue
        path = line[3:].strip() if len(line) > 3 else ""
        if " -> " in path:
            path = path.split(" -> ")[-1].strip()
        if path:
            out.add(path)
    return out


def _unmerged_paths() -> set[str]:
    """当前未合并(冲突)路径 —— rebase 停下时的冲突面。"""
    return {
        line.strip()
        for line in git("diff", "--name-only", "--diff-filter=U", check=False).splitlines() if line.strip()
    }


# 失败行里的路径清单上限(前 N 条 + 总数) —— 清单是给人判断「是不是全生成物」的, 不是全量转储。
DETAIL_CAP = 5


def _cap_paths(paths) -> str:
    """路径清单的人话形态: 前 DETAIL_CAP 条, 超出则「等 N 处」。"""
    ordered = sorted(paths)
    shown = ", ".join(ordered[:DETAIL_CAP])
    return f"{shown} 等 {len(ordered)} 处" if len(ordered) > DETAIL_CAP else shown


def _remote_changed(rsha: str) -> set[str]:
    """远端 tip 相对本地 HEAD 改动过的路径。"""
    return {line.strip() for line in git("diff", "--name-only", "HEAD", rsha, check=False).splitlines() if line.strip()}


def _in_head(path: str) -> bool:
    """路径在 HEAD 里存在 —— 自动化解只处理「被修改」的已跟踪文件, 删除 / 改名 / 未跟踪一律不猜。"""
    return git_run("cat-file", "-e", f"HEAD:{path}").returncode == 0


def _snapshot_dirty() -> dict[str, bytes | None]:
    """记录全部已跟踪脏文件的字节(None = 已删除), 供失败回滚; 未跟踪文件不在内(不受影响)。"""
    snap: dict[str, bytes | None] = {}
    for line in git("-c", "core.quotepath=off", "status", "--porcelain", "-uall").splitlines():
        if not line.strip():
            continue
        xy = line[:2]
        path = line[3:].strip() if len(line) > 3 else ""
        if " -> " in path:
            path = path.split(" -> ")[-1].strip()
        if not path or xy[0] == "?" or xy[1] == "?":
            continue
        target = Path(path)
        snap[path] = target.read_bytes() if target.exists() else None
    return snap


def _restore(head: str, snap: dict[str, bytes | None]) -> None:
    """回滚到跑之前: HEAD 回到旧值, 已跟踪脏文件字节原样写回(未跟踪文件不受影响)。"""
    git("reset", "--hard", head, check=False)
    for path, data in snap.items():
        target = Path(path)
        try:
            if data is None:
                if target.exists():
                    target.unlink()
            else:
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(data)
        except OSError:
            pass


def _resolve_behind_overlap(rsha: str, cfg: dict, head: str) -> int | None:
    """落后 + 本地脏与远端改动重叠: 重叠全在生成物白名单 → 丢弃本地那份 + 快进 + 重跑。

    成功返回重跑的处数; 任一前提不成立或中途失败 → 回滚并返回 None(调用方退回现状失败行)。
    """
    whitelist = _whitelist(cfg)
    if not whitelist:
        return None
    overlap = _remote_changed(rsha) & _modified_paths()
    if not overlap or not overlap <= whitelist:
        return None
    if any(not _in_head(p) for p in overlap):
        return None  # 本地删除 / 改名 / 未跟踪 —— 异常状态, 不猜意图
    root = _repo_root()
    if not _self_check(cfg, root):
        return None  # 预检: 生成器健康且当前生成物自洽 —— 不成立就不动任何东西
    snap = _snapshot_dirty()
    for path in sorted(overlap):
        if git_run("checkout", "HEAD", "--", path).returncode != 0:
            _restore(head, snap)
            return None
    if git_run("merge", "--ff-only", rsha).returncode != 0:
        _restore(head, snap)
        return None
    # 树已换成上游版本; 生成物白名单 / 重跑命令仍取自**本进程启动时那份配置**(快照语义) —— 中途 rebase
    # 换掉上游配置也不换规则, 那正是"同一次调用混两个版本"的来源。判据(重跑后自证通过 ⇒ 没丢手写内容)
    # 与配置来源无关, 不因不重取而失效。
    if not _regen(cfg, root) or not _self_check(cfg, root):
        _restore(head, snap)
        return None
    return len(overlap)


def _git_run_editor(*args: str) -> subprocess.CompletedProcess:
    """带 GIT_EDITOR=true 的 git 调用 —— `rebase --continue` 不带它会在编辑器上挂住。

    同样走 `run_git`(单次超时 20s): 裸 `subprocess.run` 在 Windows 上会无限挂住(根因见
    `_pipeline.run_capture` 的注释)。`rebase` 属**非幂等**子命令 ⇒ 只给超时、不重试 ——
    超时被杀时 rebase 可能已经落地, 再来一次会把 "no rebase in progress" 当成失败。
    """
    return run_git(["git", *args], env={**os.environ, "GIT_EDITOR": "true"})


def _resolve_rebase(rsha: str, cfg: dict, ahead: int, head: str) -> tuple[bool, int, int, str, str, str]:
    """分叉 rebase 的**有界冲突循环**。返回 (ok, 生成物重跑处数, 选择映射裁决处数, rebase 刚落地的
    hash, amend 后的 hash, 失败原因); 末位空串 = 收尾没 amend / 成功; ok=False 时末位是人话原因
    (失败分级 + 冲突清单), 供失败行携带 —— 旧失败行不带冲突清单(issue 26-11-01-2140): 全生成物冲突
    被误判成手写件冲突, 识别冲突面这一步卡住。失败时已 --abort / 回滚, 状态与跑之前一致。

    后三个返回值是给调用方写步骤行用的 —— 本函数**不登记步骤**: 两行痕迹必须按发生顺序
    (先「rebase 重放」再「重跑后 amend」)排在结果行上面, 而 rebase 那一行只有拿到本函数的返回值
    才拼得出来。谁登记谁就会把顺序写反(amend 先于 rebase 记录 ⇒ 打印出的链子是倒的), 所以
    干脆把「怎么排」交给唯一知道全局顺序的调用方。

    单次 rebase 一旦停下就取冲突集: 全在生成物白名单 → 取一侧 + 重跑 + 自证 + 暂存 + continue;
    选择映射撞车走 _merge_selection_map 逐条目裁决(与生成物同管线但不算生成物重跑, 不依赖白名单 /
    生成器); 出现任何手写冲突 / 白名单取不到 / 超限 → abort。循环上限 = 本地独有提交数 + 1(防死循环)。
    **暂存面(2026-11-01, issue 26-11-01-2140)**: 重跑会把**其它干净自动合并**的白名单件改出未暂存
    修改(MM 态), 新基引入新生成物路径时还会写出未跟踪新文件 —— 只 add 冲突集的话 `rebase --continue`
    被 git 拒绝(索引不干净, 单点: kb.pit show rebase-continue-needs-clean-index)。
    这里把「白名单 ∩ 全部改动路径」与冲突集一并暂存: add 面与改动面对齐; 交集已过滤, 手写件进不来。
    收尾白名单 / 重跑 / 自证只在本次真的处理过生成物冲突时执行(纯映射撞车不依赖生成器)。

    白名单 / 重跑命令取自**本进程启动时那份配置**(快照语义): 中途 rebase 换了上游配置也不换规则 ——
    那正是"同一次调用混两个版本"的来源; 判据(重跑后自证)与配置来源无关。
    """
    root = _repo_root()
    limit = ahead + 1
    resolved = 0
    map_resolved = 0
    generated_involved = False
    proc = git_run("rebase", rsha)
    if proc.returncode == 0:
        return True, 0, 0, git("rev-parse", "HEAD", check=False), "", ""  # 无冲突 —— 与现状逐字一致, 不做任何重跑
    steps_done = 0
    while proc.returncode != 0 and steps_done < limit:
        steps_done += 1
        conflicts = _unmerged_paths()
        if not conflicts:
            git("rebase", "--abort", check=False)
            return False, 0, 0, "", "", f"rebase 停下但没有未合并路径({_git_reason(proc)})"
        # 白名单取自**本进程启动时那份配置**(快照语义): 中途 rebase 换了上游配置也不换规则。
        # 选择映射撞车与生成物同管线, 但不受白名单约束(它不是生成物, 由纯函数逐条目裁决)。
        whitelist = _whitelist(cfg) or set()
        raw_map_rel = str(cfg.get("selection_map_rel") or "")
        map_rel = _valid_map_rel(root, raw_map_rel) if raw_map_rel else ""
        map_hit = bool(map_rel) and map_rel in conflicts
        others = conflicts - ({map_rel} if map_hit else set())
        if map_hit:
            _merge_selection_map(root, cfg)  # 损坏侧写无效标记 → 消费端 fail-closed, 不阻塞 rebase
            map_resolved += 1
        if others:
            generated_involved = True
            if not whitelist:
                git("rebase", "--abort", check=False)
                return False, 0, 0, "", "", "生成物白名单取不到(generated_list_cmd --list 失败)"
            if not others <= whitelist:
                git("rebase", "--abort", check=False)
                return False, 0, 0, "", "", f"冲突含非生成物: {_cap_paths(others - whitelist)}"
            for path in sorted(others):
                git_run("checkout", "--ours", "--", path)  # rebase 里 --ours = 上游侧; 马上被重写
            if not _regen(cfg, root):
                git("rebase", "--abort", check=False)
                return False, 0, 0, "", "", f"生成器重跑失败(冲突 {len(others)} 处全在生成物: {_cap_paths(others)})"
            if not _self_check(cfg, root):
                git("rebase", "--abort", check=False)
                return False, 0, 0, "", "", f"自证未过(--check 非 0; 冲突 {len(others)} 处: {_cap_paths(others)})"
            resolved += len(others)
        to_stage = (others | (_changed_paths() & whitelist))  # add 面与改动面对齐(见上「暂存面」)
        if map_hit:
            to_stage.add(map_rel)  # 裁决结果随本次 rebase 落库
        git_run("add", "--", *sorted(to_stage))
        proc = _git_run_editor("rebase", "--continue")
    if proc.returncode != 0:
        git("rebase", "--abort", check=False)
        return False, 0, 0, "", "", f"rebase {limit} 轮未收敛, 最后一次: {_git_reason(proc)}"
    landed = git("rev-parse", "HEAD", check=False)  # rebase 刚落地的 tip; 之后还可能被 amend 挪走
    amended = ""
    if generated_involved:
        whitelist = _whitelist(cfg)
        if not whitelist:
            git("reset", "--hard", head, check=False)
            return False, 0, 0, "", "", "收尾白名单取不到(generated_list_cmd --list 失败)"
        # 收尾再自证: 多提交重放时, 中间那次重跑基于「部分重放」的树 → tip 上可能仍是中间态。
        if not _regen(cfg, root):
            git("reset", "--hard", head, check=False)
            return False, 0, 0, "", "", "收尾生成器重跑失败"
        dirty = _changed_paths() & whitelist  # 含重跑新写出的未跟踪生成物(旧 _modified_paths 只看 M, 会漏)
        if dirty:
            git_run("add", "--", *sorted(dirty))
            if git_run("commit", "--amend", "--no-edit").returncode != 0:
                git("reset", "--hard", head, check=False)
                return False, 0, 0, "", "", "生成物重跑结果 amend 失败"
            resolved += len(dirty)
            amended = git("rev-parse", "HEAD", check=False)
        if not _self_check(cfg, root):
            git("reset", "--hard", head, check=False)
            return False, 0, 0, "", "", "收尾自证未过(--check 非 0)"
    return True, resolved, map_resolved, landed, amended, ""


def _step_rebase(steps: list[str] | None, behind: int, ahead: int, head: str, new: str) -> None:
    """分叉 rebase 的步骤行 —— 这一步是 hash 变化的头号疑惑源: 本地提交内容没变, 但重放到远端
    tip 上必然重写 hash, 不写明就会有人去查「我的提交哪去了」。"""
    step(steps, f"同步: 远端领先 {behind} 笔 · 本地领先 {ahead} 笔(分叉) → "
         f"rebase 重放本地 {ahead} 笔 {head[:8]}→{new[:8]}")


def run_sync(steps: list[str] | None = None) -> tuple[bool, str]:
    """入口: 先做 sync 主体, 仅在同步成功后的 post 阶段跑 [[hooks]] 声明的收尾钩子。"""
    ctx: dict = {}  # 本进程一份配置 + 钩子脚本指纹快照, 中途不重取(快照语义)
    try:
        ctx["cfg"], _src = load_config()
    except ConfigMissing:
        ctx["cfg"] = {}
    ok, line = _run_sync_core(steps, root_holder=ctx)
    if ok:
        ok2, why = _run_hooks(ctx["cfg"], "post", ctx["root"] if "root" in ctx else _repo_root(), ctx)
        if not ok2:
            return False, why
    return ok, line


def _run_sync_core(
    steps: list[str] | None = None,
    *,
    root_holder: dict | None = None,
) -> tuple[bool, str]:
    """核心动作。返回 (ok, line): 成功时 line 是完整结果行(已同步/同步成功 <hash>);
    失败时 line 是「同步失败」的**后缀** —— 冲突场景以「需解决冲突 本地<x> 远端<y> …」开头,
    main 拼上「同步失败」后正好是约定模板「同步失败需解决冲突 本地<x> 远端<y> <步骤>」。
    缺配置等停止类问题 line 以「[STOP]」开头, main 原样打印。

    `steps` 是 v3.1 的步骤登记簿(见 `_pipeline.step` 的三条纪律): 由入口持有并打印,
    传 None = 不要痕迹(现状行为)。改写 HEAD 的每一步都在这里登记 `旧hash→新hash`。
    """
    ctx = root_holder if root_holder is not None else {}
    if "cfg" in ctx:
        cfg = ctx["cfg"]
    else:
        try:
            cfg, _src = load_config()
        except ConfigMissing as exc:
            return False, str(exc)
        ctx["cfg"] = cfg
    if not git("rev-parse", "--is-inside-work-tree", check=False):
        return False, "不在 git 工作树里 —— 核对 cwd"
    branch = resolve_branch(cfg)
    main, _url = resolve_main_remote(cfg)
    staged, unstaged = changed_files()
    overflow = staged_overflow(staged, cfg["staged_panic"])
    if overflow:
        return False, overflow
    if not main:
        return False, f"找不到主线远端 —— git remote -v 核对后改 {CONFIG_NAME} 的 main_candidates"

    root = _repo_root()  # 溢出拒跑之后才取真实工作树根 (快照自举后不能用 __file__)
    ctx["root"] = root
    # 同步前先记下所有声明钩子脚本的指纹(F-17): 本次 fetch/快进/rebase 改写过脚本即跳过。
    snap = ctx.setdefault("hook_snap", {})
    for hook in cfg.get("hooks", []):
        script = str(hook.get("script") or "")
        if script:
            snap.setdefault(script, _hook_script_digest(root, script))
    ok, why = _run_hooks(cfg, "pre", root, ctx)
    if not ok:
        return False, why
    git("fetch", main, branch, check=False)  # 只为把远端 tip 的对象拉进对象库; 判据不读 refs/remotes
    rsha, miss = remote_sha_probe(main, branch)
    if not rsha:
        if miss == "absent":
            # ls-remote 通了、远端却没有同名分支 —— 不是离线, 重跑也不会出现该分支。
            # 只报事实: 本地分支大多不需要推送(平时走 develop 同步), 不塞 push -u 指引。
            return False, f"远端 {main}/{branch} 不存在(分支未推送, 非离线)"
        return False, f"拿不到远端 {main}/{branch} (离线?) —— 联网后重跑"
    head = git("rev-parse", "HEAD", check=False)
    if not head:
        return False, "本地没有任何提交 (空仓库)"
    if head == rsha:
        return True, f"已同步 {head[:8]}"

    raw = git("rev-list", "--left-right", "--count", f"{rsha}...HEAD", check=False)
    try:
        behind, ahead = (int(x) for x in raw.split())
    except ValueError:
        return False, "本地没有远端 tip 的对象 (fetch 未落稳?) —— 重跑"
    if behind == 0:
        # 本地领先(未推送) —— 推送即快进, 同步无事可做。**不登记步骤**: 登记纪律第 2 条只认
        # 改写了 HEAD 的步骤, 这里一个都没改写; 「跑了但什么都没做」本身就是噪音。
        return True, f"已同步 {head[:8]}"

    if ahead == 0:  # 纯落后 → 快进; 树脏与否交 git 裁决(无重叠自然成功)
        proc = git_run("merge", "--ff-only", rsha)
        if proc.returncode == 0:
            step(
                steps, f"同步: 远端领先 {behind} 笔 → 快进 {head[:8]}→{git('rev-parse', 'HEAD')[:8]}" +
                (" · 本地未提交改动原样保留" if (staged or unstaged) else "")
            )
            return True, f"同步成功 {git('rev-parse', 'HEAD')[:8]}"
        if cfg.get("auto_resolve_generated", True):  # 重叠全在生成物上 → 自动化解
            count = _resolve_behind_overlap(rsha, cfg, head)
            if count is not None:
                new = git("rev-parse", "HEAD")[:8]
                step(steps, f"同步: 远端领先 {behind} 笔 · 重叠 {count} 处全在生成物 → "
                     f"丢弃本地那份后快进 {head[:8]}→{new}")
                return True, f"同步成功 {new} {GENERATED_MARK} {count} 处"
        reason = ("本地改动与远端新提交重叠" if "would be overwritten" in (proc.stderr or "") else _git_reason(proc))
        return False, (
            f"{DIRTY_BLOCK_MARK} 本地{head[:8]} 远端{rsha[:8]} —— {reason}; 出路二选一: "
            f"不提交先同步 {UNLOCK_STEPS}; 或工作已完成待入库 → commands run ship.commit"
            f"(提交先行, 与远端的冲突改在 rebase 时暴露)"
        )

    # 分叉 → rebase 保持线性(D1); 树脏不做 —— rebase 会拒绝, 与其让 git 报生码不如自己说人话
    if staged or unstaged:
        return False, (
            f"{DIRTY_BLOCK_MARK} 本地{head[:8]} 远端{rsha[:8]} —— 已分叉且工作区脏, rebase 需干净工作区; "
            f"出路二选一: 不提交先同步 {UNLOCK_STEPS}; 或工作已完成待入库 → commands run ship.commit"
            f"(提交先行, 树净 rebase 恒可自动)"
        )

    def conflict_line(why: str = "") -> str:
        """冲突失败行(前缀为约定模板, 被 commit.py 透传与测试钉住); why 非空时补失败分级 + 冲突清单
        (2026-11-01, issue 26-11-01-2140: 旧失败行不带路径, 全生成物冲突被误判成手写件冲突)。"""
        detail = f"({why})" if why else ""
        return (f"需解决冲突 本地{head[:8]} 远端{rsha[:8]} —— rebase 已自动回滚{detail}, "
                "手动合流(解冲突)后重跑")

    if cfg.get("auto_resolve_generated", True):  # 冲突全在生成物/选择映射上 → 有界循环自动化解
        ok, count, map_count, landed, amended, why = _resolve_rebase(rsha, cfg, ahead, head)
        if ok:
            tail = f" {GENERATED_MARK} {count} 处" if count else ""
            if map_count:
                tail += f" 选择映射裁决 {map_count} 处"
            # 两行痕迹按发生顺序登记: 先 rebase 重放, 再收尾重跑导致的 amend —— 顺序反了链子就倒了
            _step_rebase(steps, behind, ahead, head, landed)
            if amended:
                step(steps, f"同步: 生成物自动重跑后 amend {landed[:8]}→{amended[:8]}")
            return True, f"同步成功 {git('rev-parse', 'HEAD')[:8]}{tail}"
        return False, conflict_line(why)
    proc = git_run("rebase", rsha)
    if proc.returncode != 0:
        conflicts = _unmerged_paths()
        git("rebase", "--abort", check=False)  # 全量自动回滚: 失败后仓库与跑之前一致
        why = f"冲突 {len(conflicts)} 处: {_cap_paths(conflicts)}" if conflicts else _git_reason(proc)
        return False, conflict_line(why)
    _step_rebase(steps, behind, ahead, head, git("rev-parse", "HEAD"))
    return True, f"同步成功 {git('rev-parse', 'HEAD')[:8]}"


def main(argv: list[str] | None = None) -> int:
    import argparse

    # ! 参数入口的判据(2026-10-03 定性, 修 `argv or []`):
    #   `argv is None`  = **CLI 直跑** —— 必须吃真实 sys.argv, 否则 `--help` / `--safety` /
    #                    任何陌生参数都被当"无参", 直接下沉到 run_sync() 真跑一次同步
    #                    (冒烟闸门就在跑 `sync.py --help`; push.py 同款更危险, 会真推)。
    #   显式空表([])     = 测试里裸调的动作入口 —— 语义不变(不吃 pytest 自己的 sys.argv)。
    # 两种调用方各有明确入口, 不再靠 `or []` 把二者混成一个。
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--safety", action="store_true", help="回答「无参跑我是否即真动作」(冒烟安全过滤用)")
    args = parser.parse_args(sys.argv[1:] if argv is None else argv)
    if args.safety:  # 冒烟安全过滤的探针: 只答常量, 不碰 git
        print("sync.py: action-without-args")
        return 0
    steps: list[str] = []  # 步骤登记簿由入口持有(见 _pipeline 的「步骤登记」段纪律)
    ok, line = run_sync(steps)
    if ok:
        emit_steps(steps)
        print(line)
        return 0
    if line.startswith("[STOP]"):
        emit_steps(steps)
        print(line)
    else:
        # 冲突场景 line 以「需解决冲突 本地<x> 远端<y> …」开头 —— 无缝拼接后正好是
        # 约定模板「同步失败需解决冲突 本地<x> 远端<y> <步骤>」; 其余失败用冒号分隔。
        # 失败行前的步骤行照旧吐: 失败虽已自动回滚, 但结果行里的 hash 指的是回滚后的 HEAD,
        # 把「期间 tip 到过哪」摆出来, 才不会让人怀疑回滚漏了东西。
        sep = "" if line.startswith("需解决") else ": "
        emit_steps(steps)
        print(f"同步失败{sep}{line}")
    return 1


if __name__ == "__main__":
    from _snapshot import maybe_respawn  # noqa: E402  (快照自举: 一次调用 = 一个版本)

    _rc = maybe_respawn(__file__)  # 未在快照里 → 复制整包到仓库之外并重入
    if _rc is not None:
        raise SystemExit(_rc)  # 已由子进程(副本)接管
    raise SystemExit(main())
