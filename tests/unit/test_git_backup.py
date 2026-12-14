"""git.backup 命令守阵: 纯函数语义 + 幂等/只读副作用 (计划 26-12-14-2136 P1)。

覆盖: clone-id 稳定且按路径区分; 指纹只读且随内容变化; fail-fast 文案含三键推荐且无图形符号;
ls-remote 指纹解析只认本 clone 命名空间; 端到端重复执行 no-op 且工作区/index 字节不变。

## 测试计划(每个测试函数一条)

- test_safe_component: 路径片段清洗(斜杠/空格转连字符、保留点、空串回退 x)
- test_ref_component_collision_free: feature/foo 与 feature-foo 的 ref 后缀不收敛且长度受限
- test_clone_id_stable_and_path_sensitive: clone-id 同路径稳定、跨路径区分且尾段为 12 位 hex
- test_fingerprint_readonly_and_content_sensitive: 指纹只读稳定, 随已跟踪/未跟踪/符号链接目标变化
- test_failfast_text_has_rules_and_no_graphic_symbols: fail-fast 文案含三键推荐与 [STOP]/[WARN] 且无图形符号
- test_existing_fingerprints_only_this_clone: 已有指纹只认本 clone 命名空间, 过滤其它 ref
- test_main_failfast_without_config: 无 bankPath 配置时 fail-fast 返回 1 且不静默建库
- test_end_to_end_idempotent_and_readonly: 端到端重复执行 no-op 且 index/工作区字节不变
- test_main_stop_bank_inside_toplevel_from_subdir: 银行落工作树内 -> STOP, 从子目录调用亦拦截
- test_main_stop_bank_exists_nonbare: 落点已存在但非裸库 -> STOP, 原有内容不动
- test_unborn_head_no_exception_stable_and_idempotent: 空仓库(unborn HEAD)指纹稳定且 main 不抛异常、幂等
- test_end_to_end_captures_all_local_state: 分支/标签/reflog/改动/未跟踪各自成 ref, 对象可达且 mode 保真
- test_failfast_text_lists_candidate_disks: fail-fast 文案列出候选盘路径/标签/drive_type/容量
- test_enumerate_candidates_sort_key_deterministic: 候选盘按 (跨盘,非网络,非C,-剩余) 确定性排序
- test_retention_keeps_last_three_and_spares_other_clone: 保留期只清本 clone 最旧快照、留最近 3 份, 其它 clone ref 原样保留
- test_prune_delete_failure_stops: 单个 leaf ref 删除失败 -> prune 抛 [STOP], 不静默吞失败
- test_prune_keep_zero_deletes_all: keep<=0 清掉该 clone 全部快照, 不依赖 [:-keep] 空切片歧义
- test_main_stamp_has_millisecond_precision: stamp 精确到毫秒, 同秒内多备份按时间序, fp 仍是末段
- test_reclaim_is_opt_in: 默认不跑 git gc, 仅 --reclaim 触发且带保守 --prune 宽限期
- test_incremental_selfcheck_detects_missing_object_once: 单次 batch-check 检出缺失对象 -> [STOP] 非零退出
- test_verify_flag_uses_bundle_path: --verify 走 bundle create/verify 深检, 默认不跑 bundle
"""
from __future__ import annotations

import importlib.util
import os
import re
import subprocess
from pathlib import Path
from types import SimpleNamespace

_SCRIPT = Path(__file__).resolve().parents[2] / ".commands" / "git" / "scripts" / "backup.py"
_spec = importlib.util.spec_from_file_location("git_backup_impl", _SCRIPT)
backup = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(backup)


def _git(repo, *args):
    return subprocess.run(
        ["git", "-C", str(repo), *args],
        check=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )


def _init_repo(path):
    path.mkdir(parents=True, exist_ok=True)
    _git(path, "init", "-q")
    _git(path, "config", "user.email", "t@t.t")
    _git(path, "config", "user.name", "tester")
    (path / "a.txt").write_text("base\n", encoding="utf-8")
    _git(path, "add", "a.txt")
    _git(path, "commit", "-qm", "base")
    return path


def _ls_remote(bank):
    proc = subprocess.run(
        ["git", "ls-remote", str(bank)],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    return proc.stdout.decode("utf-8", "replace")


def _cat_file_ok(bank, sha):
    """对象是否真在裸库对象库里 (git cat-file -e)。"""
    return subprocess.run(
        ["git", "-C", str(bank), "cat-file", "-e", sha],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    ).returncode == 0


def test_safe_component():
    assert backup.safe_component("feature/foo bar") == "feature-foo-bar"
    assert backup.safe_component("a..b") == "a..b"
    assert backup.safe_component("###") == "x"
    assert backup.safe_component("") == "x"


def test_ref_component_collision_free():
    """F11: feature/foo 与 feature-foo 不能收敛到同一 backup ref 后缀 (F3 短哈希去重守阵)。"""
    a = backup.ref_component("refs/heads/feature/foo")
    b = backup.ref_component("refs/heads/feature-foo")
    assert a != b
    assert len(a) <= 80 and len(b) <= 80


def test_clone_id_stable_and_path_sensitive(tmp_path):
    a = _init_repo(tmp_path / "a")
    b = _init_repo(tmp_path / "b")
    first = backup.clone_id_of(a)
    assert first == backup.clone_id_of(a)
    assert backup.clone_id_of(b) != first
    tail = first.rsplit("-", 1)[1]
    assert len(tail) == 12
    assert all(c in "0123456789abcdef" for c in tail)


def test_fingerprint_readonly_and_content_sensitive(tmp_path):
    repo = _init_repo(tmp_path / "r")
    fp1 = backup.compute_fingerprint(repo)
    assert backup.compute_fingerprint(repo) == fp1  # 重复只读不漂移
    (repo / "u.txt").write_text("untracked\n", encoding="utf-8")
    fp2 = backup.compute_fingerprint(repo)
    assert fp2 != fp1  # 未跟踪文件变化改变指纹
    (repo / "a.txt").write_text("changed\n", encoding="utf-8")
    assert backup.compute_fingerprint(repo) != fp2  # 已跟踪改动改变指纹
    # F9: 符号链接按目标串入指纹 —— 目标不同但指向内容相同也要区分, 断链不得被整体跳过
    (repo / "u2.txt").write_text("untracked\n", encoding="utf-8")  # 与 u.txt 内容相同
    link = repo / "link"
    link.symlink_to("u.txt")
    fp_link_u = backup.compute_fingerprint(repo)
    link.unlink()
    link.symlink_to("u2.txt")
    assert backup.compute_fingerprint(repo) != fp_link_u, "链接目标变化必须改变指纹"
    link.unlink()
    fp_no_link = backup.compute_fingerprint(repo)
    link.symlink_to("missing.txt")  # 断链
    assert backup.compute_fingerprint(repo) != fp_no_link, "断链链接也必须入指纹"


def test_failfast_text_has_rules_and_no_graphic_symbols(tmp_path, monkeypatch):
    repo = _init_repo(tmp_path / "r")
    monkeypatch.setattr(backup, "_drive_types", lambda: {})
    txt = backup.failfast_text(repo, [], backup.clone_id_of(repo))
    assert "git config --local backup.bankPath" in txt
    assert "跨盘优先" in txt and "SSD 优先" in txt and "非 C 盘优先" in txt
    assert "[STOP]" in txt and "[WARN]" in txt
    # 中文/ASCII 之外不得出现箭头/制表符/dingbat/emoji 等图形符号
    assert all(not (0x2190 <= ord(ch) <= 0x2BFF or ord(ch) >= 0x1F000) for ch in txt)


def test_existing_fingerprints_only_this_clone(monkeypatch, tmp_path):
    repo = _init_repo(tmp_path / "r")
    cid = backup.clone_id_of(repo)
    lines = [
        f"a\trefs/backup/{cid}/20260101-000000-aaaaaaaaaa/HEAD",
        f"b\trefs/backup/{cid}/20260102-000000-bbbbbbbbbb/untracked",
        "c\trefs/heads/main",
        "d\trefs/backup/other-clone/20260101-000000-cccccccccc/HEAD",
    ]

    class _Proc:
        returncode = 0
        stdout = ("\n".join(lines) + "\n").encode("utf-8")

    monkeypatch.setattr(backup, "_git", lambda *a, **k: _Proc())
    assert backup.existing_fingerprints(repo, "BANK", cid) == {"aaaaaaaaaa", "bbbbbbbbbb"}


def test_main_failfast_without_config(tmp_path, monkeypatch, capsys):
    repo = _init_repo(tmp_path / "r")
    monkeypatch.setattr(backup, "_drive_types", lambda: {})
    assert backup.main(["--repo", str(repo)]) == 1
    out = capsys.readouterr().out
    assert "backup.bankPath" in out and "跨盘优先" in out
    assert not (tmp_path / "bank.git").exists()  # 绝不静默建库


def test_end_to_end_idempotent_and_readonly(tmp_path):
    repo = _init_repo(tmp_path / "r")
    (repo / "u.txt").write_text("untracked\n", encoding="utf-8")
    bank = tmp_path / "bank.git"
    _git(repo, "config", "--local", "backup.bankPath", str(bank))
    index_before = (repo / ".git" / "index").read_bytes()
    file_before = (repo / "u.txt").read_bytes()

    assert backup.main(["--repo", str(repo)]) == 0
    refs1 = _ls_remote(bank)
    assert "refs/backup/" in refs1
    assert (repo / ".git" / "index").read_bytes() == index_before  # 不碰真实 index
    assert (repo / "u.txt").read_bytes() == file_before  # 不碰工作区

    assert backup.main(["--repo", str(repo)]) == 0  # 重复执行 no-op
    assert _ls_remote(bank) == refs1  # 不新增 ref


# ---------------------------------------------------------------- F4/F5 STOP 分支
def test_main_stop_bank_inside_toplevel_from_subdir(tmp_path, capsys):
    """银行落点在工作树内 -> STOP; 从子目录调用也拦得住 (F1: 用 toplevel 而非 git -C 路径判定)。"""
    repo = _init_repo(tmp_path / "r")
    sub = repo / "subdir"
    sub.mkdir()
    bank = repo / "bank-inside.git"  # 在 toplevel 内, 但在 subdir 外 —— 旧实现用 repo 会漏拦
    _git(repo, "config", "--local", "backup.bankPath", str(bank))

    assert backup.main(["--repo", str(sub)]) == 1
    err = capsys.readouterr().err
    assert "[STOP]" in err and "工作目录内" in err
    assert not bank.exists(), "被拦则绝不建库"


def test_main_stop_bank_exists_nonbare(tmp_path, capsys):
    """落点已存在但不是 bare 库 -> STOP, 原有内容不动 (普通目录与非 bare 仓库各一)。"""
    repo = _init_repo(tmp_path / "r")

    bank = tmp_path / "bank-notbare"
    bank.mkdir()
    marker = bank / "keep.txt"
    marker.write_text("untouched\n", encoding="utf-8")
    _git(repo, "config", "--local", "backup.bankPath", str(bank))
    assert backup.main(["--repo", str(repo)]) == 1
    assert "[STOP]" in capsys.readouterr().err
    assert marker.read_text(encoding="utf-8") == "untouched\n"
    assert not (bank / "HEAD").exists(), "不得把普通目录 init 成裸库"

    bank2 = tmp_path / "bank-repo"
    bank2.mkdir()
    _git(bank2, "init", "-q")  # 有 .git 但是非 bare
    _git(repo, "config", "--local", "backup.bankPath", str(bank2))
    assert backup.main(["--repo", str(repo)]) == 1
    assert "[STOP]" in capsys.readouterr().err
    assert (bank2 / ".git").is_dir(), "非 bare 仓库不得被改动"


# ---------------------------------------------------------------- F6 unborn HEAD
def test_unborn_head_no_exception_stable_and_idempotent(tmp_path):
    """仅 git init 无 commit 的空仓库: compute_fingerprint / main 不抛异常, 指纹稳定, 幂等。"""
    repo = tmp_path / "empty"
    repo.mkdir()
    _git(repo, "init", "-q")
    _git(repo, "config", "user.email", "t@t.t")
    _git(repo, "config", "user.name", "tester")

    fp1 = backup.compute_fingerprint(repo)
    assert backup.compute_fingerprint(repo) == fp1  # 只读指纹稳定

    bank = tmp_path / "bank.git"
    _git(repo, "config", "--local", "backup.bankPath", str(bank))
    assert backup.main(["--repo", str(repo)]) == 0  # 空 unborn 不当作失败
    refs1 = _ls_remote(bank)
    assert backup.main(["--repo", str(repo)]) == 0  # 幂等
    assert _ls_remote(bank) == refs1


# ---------------------------------------------------------------- F7 端到端强断言
def test_end_to_end_captures_all_local_state(tmp_path):
    """分支/标签/reflog 未推提交 + 已跟踪改动 + 未跟踪文件各自成 ref, 且对象可达。"""
    repo = _init_repo(tmp_path / "r")
    # 本地分支 + 未推提交
    _git(repo, "checkout", "-q", "-b", "feature/foo")
    (repo / "b.txt").write_text("feature\n", encoding="utf-8")
    _git(repo, "add", "b.txt")
    _git(repo, "commit", "-qm", "feature commit")
    # 标签
    _git(repo, "tag", "v1.0")
    # reflog-only 未推提交: 提交后 reset, 该提交只留在 reflog 里
    (repo / "c.txt").write_text("reflog\n", encoding="utf-8")
    _git(repo, "add", "c.txt")
    _git(repo, "commit", "-qm", "reflog commit")
    _git(repo, "reset", "--hard", "-q", "HEAD~1")
    # 已跟踪改动 + 未跟踪文件 (含可执行文件与符号链接, F10 验 mode 保真)
    (repo / "a.txt").write_text("changed\n", encoding="utf-8")
    (repo / "u.txt").write_text("untracked\n", encoding="utf-8")
    exe = repo / "run.bat"  # Windows CRT 对 .bat 报执行位; POSIX 下由 chmod 置执行位
    exe.write_text("@echo off\n", encoding="utf-8")
    os.chmod(exe, 0o755)
    (repo / "link-to-u").symlink_to("u.txt")

    bank = tmp_path / "bank.git"
    _git(repo, "config", "--local", "backup.bankPath", str(bank))
    index_before = (repo / ".git" / "index").read_bytes()
    u_before = (repo / "u.txt").read_bytes()

    assert backup.main(["--repo", str(repo)]) == 0
    refs = _ls_remote(bank)
    prefix = f"refs/backup/{backup.clone_id_of(repo)}/"
    pairs = [(ln.split("\t", 1)[0].strip(), ln.split("\t", 1)[1].strip()) for ln in refs.splitlines() if prefix in ln]
    mine = [ref for _, ref in pairs]
    assert len(mine) >= 5, f"每类本地状态都要有独立 ref: {refs}"
    assert any("/heads/" in r for r in mine), "缺分支 ref (heads/)"
    assert any("/tags/" in r for r in mine), "缺标签 ref (tags/)"
    assert any("/reflog/" in r for r in mine), "缺 reflog 未推提交 ref"
    assert any(r.endswith("/tracked") for r in mine), "缺已跟踪改动 ref (tracked)"
    assert any(r.endswith("/untracked") for r in mine), "缺未跟踪文件 ref (untracked)"
    # 对象可达: 每个 ref 指向的对象必须真在裸库对象库里
    assert all(_cat_file_ok(bank, sha) for sha, _ in pairs), "有 ref 指向的对象不可达"
    # F10: 未跟踪 ref 指向的 tree 里, 可执行文件 100755 / 符号链接 120000 必须保真
    untracked_ref = next(r for r in mine if r.endswith("/untracked"))
    tree_out = _git(bank, "ls-tree", untracked_ref).stdout.decode("utf-8", "replace")
    modes = {line.partition("\t")[2]: line.split()[0] for line in tree_out.splitlines() if "\t" in line}
    assert modes.get("run.bat") == "100755", f"可执行文件执行位丢失: {tree_out}"
    assert modes.get("link-to-u") == "120000", f"符号链接被当作普通文件: {tree_out}"

    # 只读 + 幂等
    assert (repo / ".git" / "index").read_bytes() == index_before
    assert (repo / "u.txt").read_bytes() == u_before
    assert backup.main(["--repo", str(repo)]) == 0
    assert _ls_remote(bank) == refs


# ---------------------------------------------------------------- F8 fail-fast 候选盘
def test_failfast_text_lists_candidate_disks(tmp_path):
    """多条候选 (同盘/网络盘/C盘/跨盘组合): 路径、标签、drive_type 都要出现在文案里。"""
    cands = [
        {
            "path": "D:\\git-backup-bank",
            "drive": "D",
            "free_gb": 500.0,
            "same_disk": False,
            "is_network": False,
            "is_c": False,
            "drive_type": "local"
        },
        {
            "path": "C:\\git-backup-bank",
            "drive": "C",
            "free_gb": 120.0,
            "same_disk": True,
            "is_network": False,
            "is_c": True,
            "drive_type": "local"
        },
        {
            "path": "Z:\\git-backup-bank",
            "drive": "Z",
            "free_gb": 900.0,
            "same_disk": False,
            "is_network": True,
            "is_c": False,
            "drive_type": "network"
        },
    ]
    txt = backup.failfast_text(tmp_path, cands, backup.clone_id_of(tmp_path))
    for c in cands:
        assert c["path"] in txt
    assert "与clone同盘" in txt and "网络盘" in txt and "C盘" in txt
    assert "跨盘/非C/本地" in txt, "无标签候选给出默认标签"
    assert "local" in txt and "network" in txt, "drive_type 必须回显"
    assert "500.0GiB" in txt and "120.0GiB" in txt and "900.0GiB" in txt
    assert all(not (0x2190 <= ord(ch) <= 0x2BFF or ord(ch) >= 0x1F000) for ch in txt)


def test_enumerate_candidates_sort_key_deterministic(monkeypatch, tmp_path):
    """候选按 (跨盘, 非网络, 非C, -剩余) 字典序确定性排列。"""
    monkeypatch.setattr(backup, "_drive_types", lambda: {"C": 3, "D": 3, "E": 4})
    frees = {"C": 50.0, "D": 200.0, "E": 900.0}
    monkeypatch.setattr(
        backup.shutil, "disk_usage",
        lambda root: SimpleNamespace(free=frees.get(str(root)[:1].upper(), 0.0) * (1024**3))
    )
    cands = backup.enumerate_candidates(tmp_path)
    assert cands, "至少探测到一个候选盘"
    keys = [(r["same_disk"], r["is_network"], r["is_c"], -r["free_gb"]) for r in cands]
    assert keys == sorted(keys), f"候选须按 (跨盘, 非网络, 非C, -剩余) 确定性排列: {keys}"


# ---------------------------------------------------------------- 批次2a: 保留 / 回收 / 增量自检
def test_retention_keeps_last_three_and_spares_other_clone(tmp_path):
    """4 份快照 -> 只清本 clone 最旧那份、留最近 3 份; 前缀相邻 clone 的 ref 原样保留。"""
    repo = _init_repo(tmp_path / "r")
    sha = _git(repo, "rev-parse", "HEAD").stdout.decode("ascii", "replace").strip()
    bank = tmp_path / "bank.git"
    subprocess.run(["git", "init", "--bare", "-q", str(bank)], check=True)

    cid, other = "myclone", "myclone2"  # 互为前缀的相邻 clone-id
    mine = []
    for stamp in ("20260101-000000", "20260102-000000", "20260103-000000", "20260104-000000"):
        ref = f"{backup.REF_ROOT}/{cid}/{stamp}-aaaaaaaaaa/HEAD"
        _git(repo, "update-ref", ref, sha)
        mine.append(ref)
    # 与本 clone 同名快照段, 但落在前缀相邻的 myclone2 命名空间
    foreign = f"{backup.REF_ROOT}/{other}/20260101-000000-aaaaaaaaaa/HEAD"
    _git(repo, "update-ref", foreign, sha)
    _git(repo, "push", str(bank), "+refs/backup/*:refs/backup/*")

    deleted = backup.prune_old_snapshots(bank, cid, keep=3)
    assert mine[0] in deleted, "最旧快照应被删除"
    assert foreign not in deleted, "前缀相邻 clone 的同名快照段不得被 prune 删除"
    remaining = backup.list_bank_refs(bank, cid)
    assert mine[0] not in remaining, "最旧快照的 leaf ref 必须从裸库删除"
    assert all(r in remaining for r in mine[1:]), "最近 3 份快照须全部保留"
    allrefs = subprocess.run(
        ["git", f"--git-dir={bank}", "for-each-ref", "--format=%(refname)"],
        check=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    ).stdout.decode("utf-8", "replace").splitlines()
    assert foreign in allrefs, "前缀相邻 clone 的 ref 必须原样保留"
    assert foreign not in remaining, "list_bank_refs 不得串到前缀相邻 clone 命名空间"


def test_prune_delete_failure_stops(monkeypatch, tmp_path):
    """单个 leaf ref 删除失败 -> 抛 [STOP], 不静默吞掉 (F1)。"""
    repo = _init_repo(tmp_path / "r")
    sha = _git(repo, "rev-parse", "HEAD").stdout.decode("ascii", "replace").strip()
    bank = tmp_path / "bank.git"
    subprocess.run(["git", "init", "--bare", "-q", str(bank)], check=True)
    cid = "myclone"
    for stamp in ("20260101-000000", "20260102-000000", "20260103-000000", "20260104-000000"):
        _git(repo, "update-ref", f"{backup.REF_ROOT}/{cid}/{stamp}-aaaaaaaaaa/HEAD", sha)
    _git(repo, "push", str(bank), "+refs/backup/*:refs/backup/*")

    real = backup._git_bank

    def spy(bank_arg, *args, **kwargs):
        if args and args[0] == "update-ref" and "-d" in args:
            raise RuntimeError("[STOP] git update-ref -d 失败: simulated delete failure")
        return real(bank_arg, *args, **kwargs)

    monkeypatch.setattr(backup, "_git_bank", spy)
    raised = None
    try:
        backup.prune_old_snapshots(bank, cid, keep=3)
    except RuntimeError as exc:
        raised = exc
    assert raised is not None, "删除失败必须抛 [STOP], 不得静默跳过"
    assert "[STOP]" in str(raised)


def test_prune_keep_zero_deletes_all(tmp_path):
    """keep<=0 -> 清掉该 clone 全部快照, 不依赖 [:-keep] 的空切片歧义 (F2)。"""
    repo = _init_repo(tmp_path / "r")
    sha = _git(repo, "rev-parse", "HEAD").stdout.decode("ascii", "replace").strip()
    bank = tmp_path / "bank.git"
    subprocess.run(["git", "init", "--bare", "-q", str(bank)], check=True)
    cid = "myclone"
    for stamp in ("20260101-000000", "20260102-000000", "20260103-000000", "20260104-000000"):
        _git(repo, "update-ref", f"{backup.REF_ROOT}/{cid}/{stamp}-aaaaaaaaaa/HEAD", sha)
    _git(repo, "push", str(bank), "+refs/backup/*:refs/backup/*")

    deleted = backup.prune_old_snapshots(bank, cid, keep=0)
    assert len(deleted) == 4, f"keep=0 应清掉全部 4 份: {deleted}"
    assert backup.list_bank_refs(bank, cid) == [], "keep=0 后本 clone 不应残留任何 ref"


def test_main_stamp_has_millisecond_precision(tmp_path, capsys):
    """快照 stamp 精确到毫秒, 同一秒内不同指纹按时间序而非 fp 字典序排序 (F3)。"""
    repo = _init_repo(tmp_path / "r")
    bank = tmp_path / "bank.git"
    _git(repo, "config", "--local", "backup.bankPath", str(bank))
    assert backup.main(["--repo", str(repo), "--verbose"]) == 0
    out = capsys.readouterr().out
    ns_line = next(l for l in out.splitlines() if "命名空间" in l)
    ns = ns_line.split()[-1]  # refs/backup/<cid>/<stamp>-<fp>
    segment = ns.rsplit("/", 1)[1]
    stamp, fp = segment.rsplit("-", 1)  # fp 仍是最后一段
    assert re.fullmatch(r"[0-9a-f]{10}", fp), f"fp 须仍为末段 10 位 hex: {segment}"
    assert re.fullmatch(r"\d{8}-\d{6}-\d{3}", stamp), f"stamp 须定宽到毫秒: {stamp}"


def test_reclaim_is_opt_in(monkeypatch, tmp_path):
    """默认不跑 git gc; 仅 --reclaim 触发一次, 且带保守 --prune 宽限期。"""
    repo = _init_repo(tmp_path / "r")
    bank = tmp_path / "bank.git"
    _git(repo, "config", "--local", "backup.bankPath", str(bank))

    real = backup._git_bank
    calls = []

    def spy(bank_arg, *args, **kwargs):
        calls.append(tuple(str(a) for a in args))
        return real(bank_arg, *args, **kwargs)

    monkeypatch.setattr(backup, "_git_bank", spy)

    assert backup.main(["--repo", str(repo)]) == 0
    assert not [c for c in calls if c and c[0] == "gc"], "默认绝不自动 prune 共享库"

    calls.clear()
    (repo / "u.txt").write_text("next\n", encoding="utf-8")
    assert backup.main(["--repo", str(repo), "--reclaim"]) == 0
    gc = [c for c in calls if c and c[0] == "gc"]
    assert len(gc) == 1, f"--reclaim 应恰好触发一次 gc: {gc}"
    assert any(str(a).startswith("--prune=") for a in gc[0]), f"gc 须带保守 --prune 宽限期: {gc}"


def test_incremental_selfcheck_detects_missing_object_once(monkeypatch, tmp_path, capsys):
    """单次 batch-check 检出本次新增对象缺失 -> [STOP] 非零退出, 且 batch-check 只调用一次。"""
    repo = _init_repo(tmp_path / "r")
    bank = tmp_path / "bank.git"
    _git(repo, "config", "--local", "backup.bankPath", str(bank))

    real = backup._git_bank
    batch_calls = []

    class _Proc:
        returncode = 0
        stderr = b""

        def __init__(self, out):
            self.stdout = out

    def spy(bank_arg, *args, **kwargs):
        if args and args[0] == "cat-file" and "--batch-check" in args:
            batch_calls.append(args)
            payload = kwargs.get("stdin") or b""
            out = b"".join(ln + b" missing\n" for ln in payload.splitlines() if ln)
            return _Proc(out)
        return real(bank_arg, *args, **kwargs)

    monkeypatch.setattr(backup, "_git_bank", spy)

    assert backup.main(["--repo", str(repo)]) == 1
    err = capsys.readouterr().err
    assert "[STOP]" in err and "缺失" in err
    assert len(batch_calls) == 1, "增量自检只能调用一次 batch-check (开销不随库总量增长)"


def test_verify_flag_uses_bundle_path(monkeypatch, tmp_path):
    """--verify 走 bundle create + bundle verify 深检; 默认轻量自检不跑 bundle。"""
    repo = _init_repo(tmp_path / "r")
    bank = tmp_path / "bank.git"
    _git(repo, "config", "--local", "backup.bankPath", str(bank))

    real = backup._git_bank
    bundle_calls = []

    def spy(bank_arg, *args, **kwargs):
        if args and args[0] == "bundle":
            bundle_calls.append(tuple(str(a) for a in args))
        return real(bank_arg, *args, **kwargs)

    monkeypatch.setattr(backup, "_git_bank", spy)

    assert backup.main(["--repo", str(repo), "--verify"]) == 0
    assert any("create" in c for c in bundle_calls), f"--verify 应造 bundle: {bundle_calls}"
    assert any("verify" in c for c in bundle_calls), f"--verify 应验 bundle: {bundle_calls}"

    bundle_calls.clear()
    (repo / "u.txt").write_text("next\n", encoding="utf-8")
    assert backup.main(["--repo", str(repo)]) == 0
    assert not bundle_calls, "默认轻量自检不跑 bundle 深检"
