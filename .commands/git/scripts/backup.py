"""git.backup: 危险 git 操作前的本地独有状态捕获 + 推中立内容寻址裸库 (计划 26-12-14-2136)。

行为:
- 读目标 clone 的 ``git config --local --get backup.bankPath``; 未配置 -> fail-fast 给落点推荐,
  非零退出, 绝不建库、绝不改配置、绝不静默落库。
- 已配置 -> 全量枚举本地独有价值 (分支/标签/HEAD ref + reflog 未进远端提交 + 已跟踪改动 +
  未跟踪文件), 全部挂到 ``refs/backup/<clone-id>/<stamp>-<fp>/`` 保持可达, 推到裸库。
- 成功零输出; ``--verbose`` 出明细。内容指纹与库中已有备份相同则 no-op (重复执行无副作用)。
- 推送成功后按 clone 命名空间做保留: 每个 clone 只留最近 3 份快照 (快照段 <stamp>-<fp>,
  stamp 定宽到毫秒, 字典序即时间序), 更旧快照的全部 leaf ref 从裸库删除; 删除失败即 [STOP]
  不静默降级; 绝不碰其它 clone 命名空间 (--keep N 可调, 默认 3; N<=0 清空该 clone 全部快照)。
- 对象回收仅显式 opt-in: 传 --reclaim 才对裸库跑 ``git gc --prune=7.days``; 指纹命中或
  空捕获时同样执行回收; 默认绝不自动 prune。
- 推送后单次 ``git cat-file --batch-check`` 校验本次新增对象可读, 缺失则 [STOP] 非零退出
  (只看存在/可读, 检不出内容 hash 被篡改); 传 --verify 才逐新增对象读回原始字节重算 SHA-1
  与期望 sha 比对 (只校验本次新增对象, 不读其它 clone 的既有对象) 并用本次新增 ref 造 bundle
  做 ``git bundle verify`` 可达性深检; 绝不做全库 fsck。

设计底线: 不碰跨 clone 写禁令 (中立库不得在任何 clone 工作目录内); 不做路径决策 (只枚举推荐);
不改工作区/index; 幂等; 失败停手不静默降级; 自检开销不随库总量线性增长; 默认不动共享库对象。

本机事实: git 2.56.1 的 ``stash create`` 不支持 ``-u``, 故未跟踪文件另走
``hash-object -w`` + 临时 index ``write-tree`` + ``commit-tree``, 全程不碰真实工作区/index。
"""
from __future__ import annotations

import argparse
import hashlib
import os
import re
import shutil
import stat
import socket
import subprocess
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

# 捕获提交用固定时间 -> 同内容得到同一 commit SHA, 指纹本身只读计算, 支撑幂等。
FIXED_GIT_DATE = "1970-01-01T00:00:00+0000"
REF_ROOT = "refs/backup"
FP_LEN = 10
_SAFE = re.compile(r"[^A-Za-z0-9._-]+")


# ---------------------------------------------------------------- git 薄封装
def _git(repo, *args, env_extra=None, check=True, stdin=None):
    """运行 ``git -C <repo> ...``; check=True 时非零抛带 stderr 的 RuntimeError。"""
    env = os.environ.copy()
    env["GIT_TERMINAL_PROMPT"] = "0"
    # 只读枚举阶段禁止 git 顺手刷新 index 的 stat 缓存 (git diff/status 默认会写 index);
    # 本命令不得改动真实 index。update-index/write-tree 等拿的是必需锁, 不受影响。
    env["GIT_OPTIONAL_LOCKS"] = "0"
    if env_extra:
        env.update(env_extra)
    proc = subprocess.run(
        ["git", "-C", str(repo), *[str(a) for a in args]],
        input=stdin,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        env=env,
    )
    if check and proc.returncode != 0:
        msg = (proc.stderr or proc.stdout).decode("utf-8", "replace").strip()
        raise RuntimeError(f"[STOP] git {' '.join(str(a) for a in args)} 失败: {msg}")
    return proc


def _text(repo, *args, default="", **kw):
    proc = _git(repo, *args, **kw)
    out = proc.stdout.decode("utf-8", "replace").strip()
    return out or default


def _git_bank(bank, *args, check=True, stdin=None):
    """运行 ``git --git-dir=<bank> ...`` 操作裸库; check=True 时非零抛带 stderr 的 RuntimeError。

    与 _git 分开: 库侧 ref 删除/自检显式钉在裸库 gitdir 上, 不依赖 cwd 的仓库发现。
    """
    env = os.environ.copy()
    env["GIT_TERMINAL_PROMPT"] = "0"
    proc = subprocess.run(
        ["git", f"--git-dir={bank}", *[str(a) for a in args]],
        input=stdin,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        env=env,
    )
    if check and proc.returncode != 0:
        msg = (proc.stderr or proc.stdout).decode("utf-8", "replace").strip()
        raise RuntimeError(f"[STOP] git --git-dir={bank} {' '.join(str(a) for a in args)} 失败: {msg}")
    return proc


def safe_component(name):
    """把任意名字收敛为安全 ref 片段 (ASCII, 无空段)。"""
    s = _SAFE.sub("-", str(name)).strip("-.")
    return s or "x"


def ref_component(refname):
    """把来源 ref 全名映射为安全且不碰撞的片段。

    safe_component 把 '/' 折成 '-' 后, feature/foo 与 feature-foo 会收敛到同一名;
    update-ref 后写覆盖前写会静默丢备份。故归一化截断后再追加全名短哈希 —— 每个来源 ref
    唯一映射, 且片段长度仍受 80 字符上限约束。
    """
    stem = safe_component(refname)[:71].rstrip("-.") or "x"
    digest = hashlib.sha1(str(refname).encode("utf-8", "replace")).hexdigest()[:8]
    return f"{stem}-{digest}"


# ---------------------------------------------------------------- 目标 clone / 配置
def resolve_repo(explicit):
    """返回 (git -C 用的路径, 工作树顶层); 排除 bare 库与非仓库。"""
    repo = Path(explicit).resolve() if explicit else Path.cwd().resolve()
    if _git(repo, "rev-parse", "--git-dir", check=False).returncode != 0:
        raise RuntimeError(f"[STOP] 不是 git 仓库: {repo}")
    toplevel = _text(repo, "rev-parse", "--show-toplevel", check=False)
    if not toplevel:
        raise RuntimeError(f"[STOP] 不是工作 clone (bare 或无 worktree): {repo}")
    return repo, Path(toplevel).resolve()


def read_bank(repo):
    """读本 clone 的 local 配置; 未配置返回 None。"""
    proc = _git(repo, "config", "--local", "--get", "backup.bankPath", check=False)
    if proc.returncode != 0:
        return None
    return proc.stdout.decode("utf-8", "replace").strip() or None


def clone_id_of(toplevel):
    """clone-id = 主机名片段 + 仓库名片段 + (主机名|规范化路径) 的短哈希。"""
    host = socket.gethostname()
    norm = os.path.normcase(os.path.realpath(str(toplevel)))
    digest = hashlib.sha1(f"{host}|{norm}".encode("utf-8", "replace")).hexdigest()[:12]
    return f"{safe_component(host)[:24]}-{safe_component(toplevel.name)[:24]}-{digest}"


# ---------------------------------------------------------------- 落点枚举 (只推荐不决策)
def _drive_types():
    """Windows 下取盘符 -> DriveType (3=本地固定, 4=网络); 失败返回空 dict。"""
    if os.name != "nt":
        return {}
    ps = (
        "$ErrorActionPreference='SilentlyContinue'; "
        "Get-CimInstance Win32_LogicalDisk | ForEach-Object { "
        "('{0}|{1}' -f ($_.DeviceID -replace ':'), $_.DriveType) }"
    )
    try:
        proc = subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command", ps],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=30,
        )
    except (OSError, subprocess.SubprocessError):
        return {}
    out = {}
    for line in proc.stdout.decode("utf-8", "replace").splitlines():
        if "|" in line:
            letter, _, dtype = line.strip().partition("|")
            try:
                out[letter.strip().upper()] = int(dtype)
            except ValueError:
                pass
    return out


def enumerate_candidates(toplevel):
    """枚举候选落点, 按 (跨盘, 非网络, 非 C, 剩余空间大) 排序; 只做推荐。"""
    clone_drive = str(Path(toplevel).drive).upper().rstrip(":")
    types = _drive_types()
    letters = [c for c in "CDEFGHIJKLMNOPQRSTUVWXYZ" if Path(f"{c}:\\").exists()] if os.name == "nt" else []
    records = []
    for letter in letters:
        root = Path(f"{letter}:\\")
        try:
            free = shutil.disk_usage(str(root)).free / (1024**3)
        except OSError:
            free = 0.0
        dtype = types.get(letter)
        is_network = dtype == 4
        same_disk = letter == clone_drive
        records.append(
            {
                "path": str(root / "git-backup-bank"),
                "drive": letter,
                "free_gb": free,
                "same_disk": same_disk,
                "is_c": letter == "C",
                "is_network": is_network,
                "drive_type": "network" if is_network else ("local" if dtype in (3, None) else f"type-{dtype}"),
            }
        )
    records.sort(key=lambda r: (r["same_disk"], r["is_network"], r["is_c"], -r["free_gb"]))
    return records


def failfast_text(toplevel, candidates, clone_id):
    """未配置时的可操作提示: 给命令模板 + 三键排序规则 + 复杂情形交人。"""
    lines = [
        "[STOP] git.backup 未配置落点: 当前 clone 没有 backup.bankPath。",
        f"  clone: {toplevel}",
        f"  clone-id: {clone_id}",
        "",
        "本命令不会自动建库、不会替你决定路径、也不会改 .git/config。请人工选择后写入:",
        '  git config --local backup.bankPath "<中性裸库路径>"',
        "",
        "推荐枚举 (只排序建议, 不自动决策):",
        "  规则1 跨盘优先: 备份落在与 clone 不同的盘, clone 盘损坏时仍可恢复。",
        "  规则2 SSD 优先: 优先固态盘; 机械/SSD 自动探测未必可用, 请人工确认。",
        "  规则3 非 C 盘优先: 系统盘通常更紧张, 尽量避开。",
        "",
        "候选盘 (按上述三键排序; 剩余空间不足/网络盘/跨盘 clone 等复杂情况请自行判断):",
    ]
    if not candidates:
        lines.append("  (未探测到可枚举盘; 请人工指定一个不在任何 clone 工作目录内的路径)")
    for r in candidates:
        tags = []
        if r["same_disk"]:
            tags.append("与clone同盘")
        if r["is_network"]:
            tags.append("网络盘")
        if r["is_c"]:
            tags.append("C盘")
        tag = ",".join(tags) if tags else "跨盘/非C/本地"
        lines.append(f"  {r['path']}  剩余 {r['free_gb']:.1f}GiB  [{tag}]  ({r['drive_type']})")
    lines += [
        "",
        "写入配置后重跑本命令即可, 例如:",
        '  git config --local backup.bankPath "<跨盘根目录>/git-backup-bank"',
        "",
        "[WARN] 中性裸库不得位于任何 clone 工作目录内 (跨 clone 写禁令)。",
    ]
    return "\n".join(lines)


# ---------------------------------------------------------------- 指纹 (只读)
def unpushed_reflog(repo):
    """reflog 中未进远端 (不可从 refs/remotes 到达) 的提交 SHA, 去重且排除 backup ref 自身。"""
    proc = _git(repo, "reflog", "show", "--all", "--format=%H%x09%gd", check=False)
    shas = []
    seen = set()
    if proc.returncode == 0:
        for line in proc.stdout.decode("utf-8", "replace").splitlines():
            sha, _, selector = line.partition("\t")
            sha = sha.strip()
            if not sha or sha in seen or "refs/backup/" in selector:
                continue
            seen.add(sha)
            shas.append(sha)
    if not shas:
        return []
    tips = _text(repo, "for-each-ref", "refs/remotes", "--format=%(objectname)", check=False).split()
    if not tips:
        return shas
    reach = _git(repo, "rev-list", *shas, "--not", *tips, check=False)
    if reach.returncode != 0:
        return shas
    out = []
    for sha in reach.stdout.decode("utf-8", "replace").split():
        if sha not in out:
            out.append(sha)
    return out


def tracked_digest(repo):
    """已跟踪改动 (暂存+未暂存, 相对 HEAD) 的二进制摘要; 只读, 不落对象。"""
    proc = _git(repo, "diff", "--binary", "HEAD", check=False)
    if proc.returncode != 0:
        proc = _git(repo, "diff", "--binary", check=False)  # unborn HEAD
    return hashlib.sha1(proc.stdout).hexdigest()


def _untracked_blob(repo, rel, write=False):
    """按类型/mode 计算未跟踪文件的 blob, 返回 (mode, blob_sha); 失败返回 None。

    与 capture 共用同一套 mode 感知计算: 符号链接用 os.readlink 取目标串并 hash 该串
    (120000, 断链也能算), 普通文件按执行位取 100755/100644。write=True 时把 blob 写入
    对象库 (capture 造 tree 用), 否则只读 (指纹用, 不落对象、不改工作区/index)。
    """
    p = Path(repo) / rel
    lst = os.lstat(p)
    args = ["hash-object"] + (["-w"] if write else [])
    if stat.S_ISLNK(lst.st_mode):
        mode = "120000"
        proc = _git(repo, *args, "--stdin", stdin=os.fsencode(os.readlink(p)), check=False)
    else:
        mode = "100755" if lst.st_mode & (stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH) else "100644"
        proc = _git(repo, *args, "--", rel, check=False)
    if proc.returncode != 0:
        return None
    return mode, proc.stdout.decode("ascii", "replace").strip()


def untracked_blobs(repo, write=False):
    """未跟踪文件 -> [(相对路径, mode, blob SHA)]; write=False 只读不落对象。"""
    proc = _git(repo, "ls-files", "--others", "--exclude-standard", "-z", check=False)
    records = []
    for raw in proc.stdout.split(b"\0"):
        if not raw:
            continue
        rel = raw.decode("utf-8", "surrogateescape")
        try:
            item = _untracked_blob(repo, rel, write=write)
        except OSError:
            continue  # 枚举与 lstat 之间文件消失
        if item is not None:
            records.append((rel, *item))
    return records


def compute_fingerprint(repo):
    """全量本地状态的内容指纹 (只读, 无副作用)。"""
    parts = []
    refs_out = _text(repo, "for-each-ref", "refs/heads", "refs/tags", "--format=%(refname) %(objectname)", check=False)
    parts += [f"ref {line}" for line in refs_out.splitlines() if line.strip()]
    parts.append(f"head {_text(repo, 'rev-parse', '--verify', 'HEAD', check=False)}")
    for sha in unpushed_reflog(repo):
        parts.append(f"reflog {sha}")
    parts.append(f"tracked {tracked_digest(repo)}")
    for rel, mode, blob in untracked_blobs(repo):
        parts.append(f"untracked {rel} {mode} {blob}")
    return hashlib.sha1("\n".join(sorted(parts)).encode("utf-8", "replace")).hexdigest()[:FP_LEN]


def existing_fingerprints(repo, bank, clone_id):
    """库中本 clone 已有备份的指纹集合; 库不存在/不可达时返回空集。"""
    prefix = f"{REF_ROOT}/{clone_id}/"
    proc = _git(repo, "ls-remote", str(bank), check=False)
    fps = set()
    if proc.returncode != 0:
        return fps
    for line in proc.stdout.decode("utf-8", "replace").splitlines():
        _, sep, ref = line.partition("\t")
        if not sep or not ref.startswith(prefix):
            continue
        segment = ref[len(prefix):].split("/")[0]
        if "-" in segment:
            fps.add(segment.rsplit("-", 1)[1])
    return fps


# ---------------------------------------------------------------- 裸库
def ensure_bank(repo, toplevel, bank_raw):
    """校验/创建 bare 库; 仅在已配置时调用, 绝不自动选路径。

     containment 自检必须用工作树顶层 (toplevel) 而非 git -C 的 repo 路径: 从子目录调用时,
     落在工作树其它位置的 bank 相对子目录并不 "在内", 但 git clean/reset 会清掉它 —— 用
     repo 判定会漏拦这种跨 clone 写。相对 bank_raw 同样按 toplevel 解析, 不依赖进程 cwd。
    """
    # 相对 backup.bankPath 按 --repo 的 toplevel 解析, 与 disk_dedup.resolve_backup_bank_path
    # 的隔离守卫基准一致; 不依赖子进程 cwd (F4)。
    bank_path = Path(str(bank_raw).strip()).expanduser()
    bank = (bank_path if bank_path.is_absolute() else Path(toplevel) / bank_path).resolve()
    try:
        bank.relative_to(toplevel)
    except ValueError:
        pass
    else:
        raise RuntimeError(f"[STOP] backup.bankPath 位于当前 clone 工作目录内: {bank} (跨 clone 写禁令)")
    if bank.exists():
        probe = _git(bank, "rev-parse", "--is-bare-repository", check=False)
        if probe.returncode != 0 or probe.stdout.decode("utf-8", "replace").strip() != "true":
            raise RuntimeError(f"[STOP] backup.bankPath 已存在但不是 bare git 库: {bank}")
        return bank
    try:
        bank.parent.mkdir(parents=True, exist_ok=True)
        subprocess.run(
            ["git", "init", "--bare", "-q", str(bank)],
            cwd=str(bank.parent),
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            check=True,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise RuntimeError(f"[STOP] 无法创建 bare 库 {bank}: {exc}") from exc
    return bank


# ---------------------------------------------------------------- 保留与回收 (批次2a)
def list_bank_refs(bank, clone_id):
    """列出裸库本 clone 命名空间下所有 ref; 库不存在/不可达时返回空表 (不炸)。"""
    prefix = f"{REF_ROOT}/{clone_id}/"
    proc = _git_bank(bank, "for-each-ref", "--format=%(refname)", prefix, check=False)
    if proc.returncode != 0:
        return []
    return [r for r in proc.stdout.decode("utf-8", "replace").splitlines() if r.startswith(prefix)]


def _snapshot_segments(refs, clone_id):
    """ref 集合按快照段 <stamp>-<fp> 分组; 只认本 clone 命名空间。"""
    prefix = f"{REF_ROOT}/{clone_id}/"
    groups = {}
    for ref in refs:
        if not ref.startswith(prefix):
            continue
        segment = ref[len(prefix):].split("/", 1)[0]
        if segment:
            groups.setdefault(segment, []).append(ref)
    return groups


def prune_old_snapshots(bank, clone_id, keep=3):
    """每 clone 只留最近 keep 份快照 (段字典序即时间序), 更旧快照的 leaf ref 从裸库删除。

    只在 refs/backup/<clone_id>/ 命名空间内删除, 其它 clone 的 ref 原样保留。
    库不存在/不可达 -> 无 ref 可删, 返回空表。keep<=0 -> 不留, 清掉该 clone 全部快照。
    返回成功删除的 ref 列表; 任何 leaf ref 删除失败即抛 [STOP], 不静默吞失败。
    """
    groups = _snapshot_segments(list_bank_refs(bank, clone_id), clone_id)
    if len(groups) <= keep:
        return []
    # 不依赖 [:-keep]: -0 == 0 会得到空切片, 负数反向切片也反直觉。
    # keep<=0 清掉全部; 否则留最近 keep 份, 切掉最旧的 (stamp 定宽到毫秒, 字典序即时间序)。
    doomed = sorted(groups) if keep <= 0 else sorted(groups)[:-keep]
    deleted = []
    for segment in doomed:
        for ref in groups[segment]:
            _git_bank(bank, "update-ref", "-d", ref, check=True)  # 删除失败即 [STOP], 不静默降级
            deleted.append(ref)
    return deleted


def reclaim_bank(bank, prune_days=7):
    """显式 opt-in 的对象回收: git gc --prune=<保守宽限期>。默认绝不自动调用。"""
    proc = _git_bank(bank, "gc", f"--prune={prune_days}.days", check=False)
    if proc.returncode != 0:
        msg = (proc.stderr or proc.stdout).decode("utf-8", "replace").strip()
        raise RuntimeError(f"[STOP] 对象回收 git gc 失败: {msg}")
    return True


# ---------------------------------------------------------------- 增量自检 (批次2a)
def verify_new_refs(bank, created):
    """单次 git cat-file --batch-check 校验本次新增 ref 指向的对象在裸库可读。

    不跑全库 git fsck —— 自检开销不得随库总量线性增长。对象缺失/损坏抛 [STOP] RuntimeError。
    """
    if not created:
        return []
    shas = [sha for _, sha in created]
    payload = ("\n".join(shas) + "\n").encode("ascii", "replace")
    # 唯一的 batch-check 调用: 一次喂入全部本次新增对象。
    proc = _git_bank(bank, "cat-file", "--batch-check", stdin=payload, check=False)
    if proc.returncode != 0:
        msg = (proc.stderr or proc.stdout).decode("utf-8", "replace").strip()
        raise RuntimeError(f"[STOP] 增量自检 git cat-file --batch-check 失败: {msg}")
    lines = proc.stdout.decode("utf-8", "replace").splitlines()
    bad = []
    for sha, line in zip(shas, lines):
        parts = line.split()
        if len(parts) < 3 or "missing" in parts or "ambiguous" in parts:
            bad.append(f"{sha}: {line}")
    if bad:
        raise RuntimeError(f"[STOP] 增量自检发现对象缺失: {'; '.join(bad)}")
    return lines


def verify_objects_integrity(bank, created):
    """--verify 深检: 逐对象读回原始内容重算 SHA-1, 只校验本次新增对象。

    batch-check 只检存在/可读, 检不出内容 hash 被篡改; 本函数把每个本次新增 sha 喂给
    ``git cat-file --batch`` 读回原始字节, 按 git 对象格式 ``"<type> <size>\\0" + content``
    重算 SHA-1 并与期望 sha 比对。开销只与本次新增对象数/大小有关, 不随库总量增长,
    也不读其它 clone 的既有对象。任一 sha 重算不符 -> [STOP]。
    """
    if not created:
        return ""
    shas = [sha for _, sha in created]
    payload = ("\n".join(shas) + "\n").encode("ascii", "replace")
    proc = _git_bank(bank, "cat-file", "--batch", stdin=payload, check=False)
    if proc.returncode != 0:
        msg = (proc.stderr or proc.stdout).decode("utf-8", "replace").strip()
        raise RuntimeError(f"[STOP] 增量自检 git cat-file --batch 失败: {msg}")
    data = proc.stdout
    pos = 0
    bad = []
    for sha in shas:
        nl = data.find(b"\n", pos)
        if nl < 0:
            bad.append(f"{sha}: batch 输出缺 header")
            break
        fields = data[pos:nl].decode("ascii", "replace").split()
        pos = nl + 1
        if len(fields) < 3 or fields[1] == "missing":
            bad.append(f"{sha}: {' '.join(fields) or 'no output'}")
            continue
        typ, size_s = fields[1], fields[2]
        try:
            size = int(size_s)
        except ValueError:
            bad.append(f"{sha}: 非法 size {size_s}")
            continue
        if size < 0 or pos + size > len(data):
            bad.append(f"{sha}: 内容长度异常 {size}")
            break
        content = data[pos:pos + size]
        pos += size + 1  # 跳过内容后紧跟的换行
        store = f"{typ} {size}\0".encode("ascii") + content
        if hashlib.sha1(store).hexdigest() != sha:
            bad.append(f"{sha}: 原始内容重算 SHA-1 不符")
    if bad:
        raise RuntimeError(f"[STOP] 增量自检逐对象重算 SHA-1 不符: {'; '.join(bad)}")
    return f"verified {len(shas)} objects"


def verify_bundle(bank, created):
    """--verify: 临时目录用本次新增 ref 造 bundle 并 git bundle verify 做可达性深检。"""
    if not created:
        return
    refs = [ref for ref, _ in created]
    with tempfile.TemporaryDirectory(prefix="git-backup-verify-") as td:
        bundle = Path(td) / "backup.bundle"
        _git_bank(bank, "bundle", "create", str(bundle), *refs)
        proc = _git_bank(bank, "bundle", "verify", str(bundle), check=False)
        if proc.returncode != 0:
            msg = (proc.stderr or proc.stdout).decode("utf-8", "replace").strip()
            raise RuntimeError(f"[STOP] bundle verify 失败: {msg}")


# ---------------------------------------------------------------- 捕获 + 推送
def capture(repo, clone_id, stamp, fp):
    """把全量本地独有状态落到 backup ref, 返回 (命名空间, [(ref, sha), ...])。"""
    ns = f"{REF_ROOT}/{clone_id}/{stamp}-{fp}"
    created = []

    def put(suffix, sha):
        ref = f"{ns}/{suffix}"
        _git(repo, "update-ref", ref, sha)
        created.append((ref, sha))

    ref_out = _text(repo, "for-each-ref", "refs/heads", "refs/tags", "--format=%(refname) %(objectname)", check=False)
    for line in ref_out.splitlines():
        if " " not in line:
            continue
        refname, sha = line.split(" ", 1)
        kind = "heads" if refname.startswith("refs/heads/") else "tags"
        short = ref_component(refname)
        put(f"{kind}/{short}", sha)

    head = _text(repo, "rev-parse", "--verify", "HEAD", check=False)
    if head:
        put("HEAD", head)

    for i, sha in enumerate(unpushed_reflog(repo)):
        put(f"reflog/{i:04d}", sha)

    # 已跟踪改动: stash create 会顺手刷新真实 index 的 stat 缓存 —— 给它一份 index 副本,
    # 真实工作区/index 字节不变; 固定提交时间保证同内容 SHA 稳定。
    fixed = {"GIT_AUTHOR_DATE": FIXED_GIT_DATE, "GIT_COMMITTER_DATE": FIXED_GIT_DATE}
    with tempfile.TemporaryDirectory(prefix="git-backup-") as td:
        td_path = Path(td)
        idx_rel = _text(repo, "rev-parse", "--git-path", "index", check=False) or ".git/index"
        real_index = Path(idx_rel) if os.path.isabs(idx_rel) else repo / idx_rel
        stash_index = td_path / "stash-index"
        if real_index.is_file():
            shutil.copy2(real_index, stash_index)
        st = _git(
            repo,
            "stash",
            "create",
            "git.backup tracked",
            env_extra={
                **fixed, "GIT_INDEX_FILE": str(stash_index)
            },
            check=False,
        )
        stash_sha = st.stdout.decode("ascii", "replace").strip()
        if st.returncode == 0 and stash_sha:
            put("tracked", stash_sha)

        # 未跟踪文件: 写 blob + 临时 index 造 tree + commit-tree; 不碰真实 index/工作区。
        # 与指纹共用 _untracked_blob 的 mode 感知计算, write=True 让 blob 落对象库供 write-tree 用。
        files = untracked_blobs(repo, write=True)
        if files:
            idx_env = {"GIT_INDEX_FILE": str(td_path / "untracked-index")}
            _git(repo, "read-tree", "--empty", env_extra=idx_env)
            for rel, mode, blob in files:
                _git(repo, "update-index", "--add", "--cacheinfo", f"{mode},{blob},{rel}", env_extra=idx_env)
            tree = _text(repo, "write-tree", env_extra=idx_env)
            commit = _text(repo, "commit-tree", tree, "-m", "git.backup untracked", env_extra=fixed)
            put("untracked", commit)
    return ns, created


def push(repo, bank, ns):
    """把命名空间下所有 backup ref 推到中立裸库。"""
    refspec = f"{ns}/*:{ns}/*"
    proc = _git(repo, "push", str(bank), refspec, check=False)
    if proc.returncode != 0:
        msg = (proc.stderr or proc.stdout).decode("utf-8", "replace").strip()
        raise RuntimeError(f"[STOP] 推送 backup ref 失败: {msg}")


# ---------------------------------------------------------------- 入口
def main(argv=None):
    ap = argparse.ArgumentParser(description="危险 git 操作前备份本地独有状态到中立去重裸库")
    ap.add_argument("--repo", help="目标 clone 路径 (默认当前 git 仓库)")
    ap.add_argument("-v", "--verbose", action="store_true", help="打印捕获/推送明细")
    ap.add_argument("--keep", type=int, default=3, help="每 clone 保留最近 N 份快照 (默认 3)")
    ap.add_argument("--reclaim", action="store_true", help="显式回收: 对裸库跑 git gc --prune=7.days (默认绝不自动 prune)")
    ap.add_argument("--verify", action="store_true", help="深检: 逐新增对象重算 SHA-1 + bundle verify (默认仅轻量 batch-check)")
    args = ap.parse_args(argv)
    try:
        repo, toplevel = resolve_repo(args.repo)
        clone_id = clone_id_of(toplevel)
        bank_raw = read_bank(repo)
        if not bank_raw:
            print(failfast_text(toplevel, enumerate_candidates(toplevel), clone_id))
            return 1

        bank = ensure_bank(repo, toplevel, bank_raw)
        fp = compute_fingerprint(repo)
        if fp in existing_fingerprints(repo, bank, clone_id):
            # 指纹命中只跳过捕获/推送, 不跳过显式 --reclaim: sync 已推当前指纹,
            # 重型档到期时若因此 no-op, backup-bank 将永不回收 (D21)。
            if args.reclaim:
                reclaim_bank(bank)
            if args.verbose:
                print(f"git.backup: no-op, 指纹 {fp} 已在库中")
            return 0

        # stamp 定宽到毫秒: 同一秒内不同指纹也有单调递增的时间序, --keep 不会按 fp 字典序删新留旧。
        stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S-%f")[:19]
        ns, created = capture(repo, clone_id, stamp, fp)
        # 空 unborn 仓库无任何可捕获对象 -> 无 ref 可推; git push 空 refspec 会非零退出,
        # 这里视为成功 no-op (指纹仍已算, 幂等语义不变)。
        if created:
            push(repo, bank, ns)
            verify_new_refs(bank, created)  # 单次 batch-check 检缺失 -> [STOP]
            if args.verify:
                verify_objects_integrity(bank, created)  # 逐新增对象重算 SHA-1, 检内容损坏 -> [STOP]
                verify_bundle(bank, created)  # 可选 bundle 可达性深检
            prune_old_snapshots(bank, clone_id, keep=args.keep)  # 只清本 clone 旧快照
        if args.reclaim:
            reclaim_bank(bank)  # 显式 opt-in 才回收共享库 (指纹命中/空捕获同样执行)
        if args.verbose:
            print(f"git.backup: 推送 {len(created)} 个 ref 到 {bank}")
            print(f"git.backup: 命名空间 {ns}")
        return 0
    except RuntimeError as exc:
        print(str(exc), file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
