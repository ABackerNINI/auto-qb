"""git.backup 包内自测: 纯函数语义 + 幂等/只读副作用 + 调用策略接缝 (计划 26-12-19-0719 D6/D7)。

从 tests/unit 迁入 .commands/git 包内自测 (D6): 纯标准库 unittest, 不依赖 tests/conftest.py 夹具,
不依赖 pytest fixture; 不碰真实仓库工作区/配置。被测对象 = 同目录 backup.py; 改 .commands/git/** 时
由 test.commands 收集本文件。

fake 化(计划 26-12-22-0428 §04 git-fake / D3/D9, r1 评审 F6 补回一例): 34 例里只有 2 例真起
git 冒烟(test_end_to_end_captures_all_local_state —— 全量本地状态捕获 + 对象闭包 + mode 保真;
test_two_clones_same_content_object_stored_once —— 两 clone 推同一裸库的 count-objects 前后 +
cat-file -t, 验证"内容寻址只存一份"这一结果), 其余原真 git 用例按用途改成假接缝: 纯函数
(路径/文案)不建仓, 指纹用只读假 _git(hash-object 走真实 SHA-1 公式), 保留期用内存 ref 表假 _git_bank 跑真 prune,
完整性用篡改 loose 对象字节喂真 verify_*, 幂等/调用策略用 _stub_backup_pipeline。每条替换
都有对应行为结果断言, 分支用 subTest 保住, 不搞 1:1 数量对齐。

覆盖: clone-id 稳定且按路径区分; 指纹只读且随内容变化; fail-fast 文案含三键推荐且无图形符号;
ls-remote 指纹解析只认本 clone 命名空间; 端到端重复执行 no-op 且工作区/index 字节不变。

## 测试计划(每个测试方法一条)

- test_safe_component: 路径片段清洗(斜杠/空格转连字符、保留点、空串回退 x)
- test_ref_component_collision_free: feature/foo 与 feature-foo 的 ref 后缀不收敛且长度受限
- test_clone_id_stable_and_path_sensitive: clone-id 同路径稳定、跨路径区分且尾段为 12 位 hex
- test_fingerprint_readonly_and_content_sensitive: 指纹只读稳定, 随已跟踪/未跟踪/符号链接目标变化
- test_failfast_text_has_rules_and_no_graphic_symbols: fail-fast 文案含三键推荐与 [STOP]/[WARN] 且无图形符号
- test_existing_fingerprints_only_this_clone: 已有指纹只认本 clone 命名空间, 过滤其它 ref
- test_existing_fingerprints_unreachable_bank_returns_empty: ls-remote 非零(库不可达)-> 空集不抛, 假 _Proc 与真不存在路径两种形态
- test_main_failfast_without_config: 无 bankPath 配置时 fail-fast 返回 1 且不静默建库
- test_end_to_end_idempotent_and_readonly: 端到端重复执行 no-op 且 index/工作区字节不变
- test_main_stop_bank_inside_toplevel_from_subdir: 银行落工作树内 -> STOP, 从子目录调用亦拦截
- test_main_expands_tilde_bank_path_from_subdir_with_reclaim: ~ 形态 backup.bankPath 展开后 ensure_bank 与 --reclaim 的 gc 落在同一裸库 (F9)
- test_main_resolves_relative_bank_path_against_toplevel: 相对 backup.bankPath 按 toplevel 解析而非 subdir/cwd, ensure_bank 与 --reclaim 目标一致 (F3/F4)
- test_main_stop_bank_exists_nonbare: 落点已存在但非裸库 -> STOP, 原有内容不动
- test_unborn_head_no_exception_stable_and_idempotent: 空仓库(unborn HEAD)指纹稳定且 main 不抛异常、幂等
- test_end_to_end_captures_all_local_state: 分支/标签/reflog/改动/未跟踪各自成 ref, 每个 ref 的 commit/tree/blob 闭包均在裸库(含 tags 与 reflog 未推提交)且 mode 保真
- test_failfast_text_lists_candidate_disks: fail-fast 文案列出候选盘路径/标签/drive_type/容量
- test_enumerate_candidates_sort_key_deterministic: 候选盘按 (跨盘,非网络,非C,-剩余) 确定性排序
- test_retention_keeps_last_three_and_spares_other_clone: 保留期只清本 clone 最旧快照、留最近 3 份, 其它 clone ref 原样保留
- test_prune_delete_failure_stops: 单个 leaf ref 删除失败 -> prune 抛 [STOP], 不静默吞失败
- test_prune_keep_zero_deletes_all: keep<=0 清掉该 clone 全部快照, 不依赖 [:-keep] 空切片歧义
- test_list_bank_refs_unreachable_bank_returns_empty: 库路径不存在或 for-each-ref 非零(不可达)-> 空表不炸
- test_prune_old_snapshots_unreachable_bank_returns_empty: 库不可达 -> 无 ref 可删返回空表, 且不跑 update-ref
- test_main_stamp_has_millisecond_precision: stamp 精确到毫秒, 同秒内多备份按时间序, fp 仍是末段(调用策略假接缝, 不真起 git)
- test_keep_flag_forwarded_to_prune: --keep N 透传到 prune_old_snapshots(keep=N), 不带时默认 3(调用策略假接缝)
- test_reclaim_is_opt_in: 默认不跑 git gc, 仅 --reclaim 触发且 --prune 取值形态完整(调用策略假接缝; 真 gc 不属本用例)
- test_reclaim_runs_on_fingerprint_hit: 指纹命中时 --reclaim 仍真跑一次 gc, 默认仍不跑(F1/D21)
- test_reclaim_runs_on_empty_capture: 空捕获 created=() 时 --reclaim 仍跑一次 gc, 默认不跑(F2)
- test_reclaim_gc_failure_stops: git gc 非零 -> reclaim_bank 抛 [STOP], main --reclaim 退 1 不静默吞失败(调用策略假接缝)
- test_reclaim_gc_failure_stops_on_fingerprint_hit: 指纹命中 + --reclaim 的 gc 非零 -> main 退 1 且输出 [STOP] (F10)
- test_incremental_selfcheck_detects_missing_object_once: 单次 batch-check 检出缺失对象 -> [STOP] 非零退出(调用策略假接缝; 真对象缺失由端到端用例覆盖)
- test_verify_flag_uses_bundle_path: --verify 走 bundle create/verify 深检且落点一致, 默认不跑 bundle(调用策略假接缝; 内容 hash 真检另有专项)
- test_verify_bundle_failure_stops: bundle verify 非零 -> verify_bundle 抛 [STOP], main --verify 退 1, 默认仍不跑 bundle(调用策略假接缝)
- test_verify_integrity_detects_corrupted_object: 逐对象重算 SHA-1 检出 batch-check 漏掉的内容 hash 损坏 (篡改 blob) -> [STOP] 真 git 对象
- test_integrity_only_on_verify_and_scoped_to_created: 默认不跑逐对象重算, --verify 才跑且只喂 created 的 sha (非全库扫描; 调用策略假接缝)
- test_integrity_stops_on_missing_batch_header: batch 输出缺 header -> [STOP] 并停止, 其后对象不再检查(畸形 stdout 喂假接缝)
- test_integrity_continues_past_missing_object: header 报 missing 或字段不足 -> 记坏后继续, 其后对象照常检查且中间正常对象不误报
- test_integrity_continues_past_illegal_size: header 的 size 非整数 -> 记坏后继续, 其后对象照常检查
- test_integrity_stops_on_content_length_mismatch: 内容长度与 header 声明不符(含负数)-> [STOP] 并停止, 其后对象不再检查
- test_two_clones_same_content_object_stored_once: 两不同 clone 推相同内容, 命名空间独立且 untracked 对象 SHA 相同、只存一份
"""
from __future__ import annotations

import contextlib
import hashlib
import importlib.util
import io
import os
import subprocess
import tempfile
import unittest
import zlib
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

_SCRIPT = Path(__file__).with_name("backup.py")  # .commands/git/scripts/backup.py
_spec = importlib.util.spec_from_file_location("git_backup_impl", _SCRIPT)
backup = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(backup)

# 身份走确定性 env (不依赖全局 git 配置): 本文件 _git 起的 git 子进程直接拿到这份身份。
# backup.py 内部起的 git 子进程 (stash create / commit-tree) 拿不到这份 env, 由 _init_repo 写进
# 仓库本地配置的 user.name / user.email 兜住。
_GIT_IDENTITY_ENV = {
    "GIT_AUTHOR_NAME": "tester",
    "GIT_AUTHOR_EMAIL": "t@t.t",
    "GIT_COMMITTER_NAME": "tester",
    "GIT_COMMITTER_EMAIL": "t@t.t",
}


def _git(repo, *args):
    env = os.environ.copy()
    env.update(_GIT_IDENTITY_ENV)
    return subprocess.run(
        ["git", "-C", str(repo), *args],
        check=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        env=env,
    )


def _init_repo(path):
    path.mkdir(parents=True, exist_ok=True)
    # 分支名固定避免 init 后额外改分支。
    _git(path, "init", "-q", "-b", "main")
    # 身份写进仓库本地配置: backup.py 内部起的 git 子进程 (stash create / commit-tree) 由
    # backup._git 起进程, 不带 _GIT_IDENTITY_ENV, 只能从仓库本地配置拿到确定身份; 不写的话
    # 备份提交的身份就落到宿主全局 git 配置, 随跑机变化, 无全局身份时 commit-tree 直接 [STOP]。
    _git(path, "config", "user.name", "tester")
    _git(path, "config", "user.email", "t@t.t")
    # 签名同样只认仓库本地配置: 宿主全局 commit.gpgsign / tag.gpgSign 为 true 时, 临时仓没有签名密钥,
    # 提交与打标签直接 fatal(2026-12-19 实测), 测试结果不能随宿主配置变。
    _git(path, "config", "commit.gpgsign", "false")
    _git(path, "config", "tag.gpgsign", "false")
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


def _cat_file_ok(bank, shas):
    """对象是否真在裸库对象库里 (单次 cat-file --batch-check; shas 可单个或列表, 省子进程)。"""
    if isinstance(shas, (str, bytes)):
        shas = [shas]
    payload = b"".join(str(s).encode("ascii") + b"\n" for s in shas)
    proc = subprocess.run(
        ["git", f"--git-dir={bank}", "cat-file", "--batch-check"],
        input=payload,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    if proc.returncode != 0:
        return False
    lines = proc.stdout.splitlines()
    return len(lines) == len(shas) and all(len(line.split()) >= 3 for line in lines)


def _closure_missing(repo, bank, shas):
    """<shas> 的可达闭包 (commit/tree/blob) 中不在裸库对象库里的 batch-check 行; 空表 = 闭包完整。

    shas 可单个或列表: 一次 git rev-list --objects 取清单 + 一次 cat-file --batch-check 逐个验,
    避免"每 ref 两次 git"在高密度子进程下拖慢墙钟。tags/ 与 reflog/ 的 ref 要能真还原, 必须连
    它的 tree 与 blob 都在裸库; 裸库缺对象时它自己的 rev-list 行为随 git 版本而异, 不能当清单用。
    """
    if isinstance(shas, (str, bytes)):
        shas = [shas]
    listing = subprocess.run(
        ["git", "-C", str(repo), "rev-list", "--objects", *[str(s) for s in shas]],
        check=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    ).stdout
    objs = [line.split(b" ", 1)[0] for line in listing.splitlines() if line]
    proc = subprocess.run(
        ["git", f"--git-dir={bank}", "cat-file", "--batch-check"],
        input=b"".join(s + b"\n" for s in objs),
        check=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    bad = []
    for line in proc.stdout.splitlines():
        parts = line.split()
        if len(parts) < 3 or b"missing" in parts or b"ambiguous" in parts:
            bad.append(line)
    return bad


def _run_main(argv):
    """调用 backup.main 并捕获 stdout/stderr (替代 pytest capsys, 不依赖夹具)。"""
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = backup.main(argv)
    return code, out.getvalue(), err.getvalue()


class _FakeProc:
    """假 git 子进程返回体: 供调用策略用例只观察接缝参数, 不真起 git。"""
    def __init__(self, stdout=b"", returncode=0, stderr=b""):
        self.stdout = stdout
        if isinstance(self.stdout, str):
            self.stdout = self.stdout.encode("utf-8", "replace")
        self.returncode = returncode
        self.stderr = stderr


def _blob_sha(data):
    """与 git 一致的 loose blob SHA-1: sha1(b"blob <len>\\0" + data)。"""
    return hashlib.sha1(b"blob " + str(len(data)).encode("ascii") + b"\0" + data).hexdigest()


def _fs_git(repo, *, head_sha="HEADSHA", refs=b"refs/heads/main HEADSHA\n"):
    """只读假 _git: 按真实 temp 文件状态应答 compute_fingerprint / untracked_blobs 用到的子命令。

    只覆盖指纹计算实际走的那几条 (for-each-ref / rev-parse / reflog / diff / ls-files /
    hash-object), 不造通用 git 状态机 —— hash-object 走真实 SHA-1 公式, 未跟踪清单从真实
    文件系统枚举, 所以"内容变化 -> 指纹变化"仍是真行为结果(D3/D9)。符号链接目标串由
    backup._untracked_blob 的 os.readlink 真读取, 断链同样入指纹。
    """
    def fake_git(repo_arg, *args, check=True, stdin=None, **kwargs):
        cmd = args[0] if args else ""
        if cmd == "for-each-ref":
            return _FakeProc(stdout=b"" if "refs/remotes" in args else refs)
        if cmd == "rev-parse":
            return _FakeProc(stdout=(head_sha + "\n").encode("ascii"))
        if cmd == "reflog":
            return _FakeProc()  # 无 reflog 未推提交 -> unpushed_reflog 早退
        if cmd == "diff":
            a = Path(repo_arg) / "a.txt"  # 已跟踪改动随 a.txt 真字节变化
            return _FakeProc(stdout=b"diff " + (a.read_bytes() if a.is_file() else b""))
        if cmd == "ls-files":
            root = Path(repo_arg)
            names = sorted(p.name for p in root.iterdir() if p.name != "a.txt")
            return _FakeProc(stdout=b"\0".join(n.encode("utf-8", "surrogateescape") for n in names) + (b"\0" if names else b""))
        if cmd == "hash-object":
            data = stdin if stdin is not None else (Path(repo_arg) / args[-1]).read_bytes()
            return _FakeProc(stdout=(_blob_sha(data) + "\n").encode("ascii"))
        raise AssertionError(f"假 _git 收到未登记命令: {args}")
    return fake_git


def _refstore_git_bank(refs=()):
    """假 _git_bank: 只对 for-each-ref / update-ref -d 应答, 内存维护 ref 集合。

    保留期用例的真行为(按快照段分组、字典序删最旧、只删本 clone、删除失败 [STOP])全走
    backup 真实现; 只把裸库读写换成内存表, 不起 git 子进程。
    """
    state = {"refs": set(refs)}

    def fake(bank_arg, *args, check=True, stdin=None, **kwargs):
        if args and args[0] == "for-each-ref":
            return _FakeProc(stdout="".join(f"{r}\n" for r in sorted(state["refs"])))
        if args and args[0] == "update-ref" and "-d" in args:
            state["refs"].discard(args[-1])
            return _FakeProc()
        raise AssertionError(f"假 _git_bank 收到未登记命令: {args}")
    return fake, state


_FAKE_BLOB_SHA = hashlib.sha1(b"blob 3\0abc").hexdigest()
_FAKE_CREATED = (("refs/backup/fake-clone/stamp-fakefp/fake-ref", _FAKE_BLOB_SHA), )

# 畸形 batch 输出用例的三个占位 sha (假接缝, 不真起 git): 只有 _FAKE_BLOB_SHA 配 "blob 3\nabc" 是合法记录。
_SHA_A = "a" * 40
_SHA_B = "b" * 40
_SHA_C = "c" * 40


@contextlib.contextmanager
def _stub_backup_pipeline(
    td, *, created=_FAKE_CREATED, keep_selfcheck=False, keep_integrity=False, keep_bundle=False,
    keep_log=None, existing=(), capture_log=None,
):
    """把 main 的重型 git 阶段换成假对象; 只保留被测接缝的真实现为。

    真 git 行为由端到端 / 完整性 / 裸库内容用例覆盖; 调用策略用例
    (gc 是否 opt-in、batch-check 次数、bundle 路径、stamp 精度)不需要真起几十个 git 进程。
    keep_log 传入列表时, 记录 prune_old_snapshots 假接缝每次收到的 keep (验 --keep 透传)。
    existing 传入指纹集合时, 第二次跑 main 走 no-op; capture_log 记录每次 capture 的 fp,
    用来断言"重复执行不再捕获"(幂等行为结果)。
    """
    repo = Path(td) / "repo"
    bank = Path(td) / "bank.git"

    def fake_capture(repo_arg, clone_id, stamp, fp):
        if capture_log is not None:
            capture_log.append(fp)
        return f"{backup.REF_ROOT}/{clone_id}/{stamp}-{fp}", created

    def fake_prune(bank_arg, cid, keep=3):
        if keep_log is not None:
            keep_log.append(keep)
        return []

    patches = [
        mock.patch.object(backup, "resolve_repo", lambda explicit: (repo, repo)),
        mock.patch.object(backup, "read_bank", lambda repo_arg: str(bank)),
        mock.patch.object(backup, "ensure_bank", lambda repo_arg, toplevel, raw: Path(raw)),
        mock.patch.object(backup, "compute_fingerprint", lambda repo_arg: "abcdef0123"),
        mock.patch.object(backup, "existing_fingerprints", lambda repo_arg, bank_arg, clone_id: set(existing)),
        mock.patch.object(backup, "capture", fake_capture),
        mock.patch.object(backup, "push", lambda repo_arg, bank_arg, ns: None),
        mock.patch.object(backup, "prune_old_snapshots", fake_prune),
    ]
    if not keep_selfcheck:
        patches.append(mock.patch.object(backup, "verify_new_refs", lambda bank_arg, created_arg: []))
    if not keep_integrity:
        patches.append(mock.patch.object(backup, "verify_objects_integrity", lambda bank_arg, created_arg: "ok"))
    if not keep_bundle:
        patches.append(mock.patch.object(backup, "verify_bundle", lambda bank_arg, created_arg: None))
    with contextlib.ExitStack() as stack:
        for patch in patches:
            stack.enter_context(patch)
        yield repo, bank, created


class PureFunctionTest(unittest.TestCase):
    def test_safe_component(self):
        self.assertEqual(backup.safe_component("feature/foo bar"), "feature-foo-bar")
        self.assertEqual(backup.safe_component("a..b"), "a..b")
        self.assertEqual(backup.safe_component("###"), "x")
        self.assertEqual(backup.safe_component(""), "x")

    def test_ref_component_collision_free(self):
        """F11: feature/foo 与 feature-foo 不能收敛到同一 backup ref 后缀 (F3 短哈希去重守阵)。"""
        a = backup.ref_component("refs/heads/feature/foo")
        b = backup.ref_component("refs/heads/feature-foo")
        self.assertNotEqual(a, b)
        self.assertLessEqual(len(a), 80)
        self.assertLessEqual(len(b), 80)

    def test_clone_id_stable_and_path_sensitive(self):
        # clone_id_of 只读路径 + 主机名, 不碰 git 对象库: 两条不同路径即可, 不建仓。
        with tempfile.TemporaryDirectory(prefix="git-backup-") as td:
            a = Path(td) / "a"
            b = Path(td) / "b"
            first = backup.clone_id_of(a)
            self.assertEqual(first, backup.clone_id_of(a))
            self.assertNotEqual(backup.clone_id_of(b), first)
            tail = first.rsplit("-", 1)[1]
            self.assertEqual(len(tail), 12)
            self.assertTrue(all(c in "0123456789abcdef" for c in tail))

    def test_fingerprint_readonly_and_content_sensitive(self):
        # 只读假 _git 按真实 temp 文件应答 git 枚举/hash-object; 真 compute_fingerprint 逻辑不变,
        # "内容变化 -> 指纹变化"仍是行为结果, 只是不再起 git 子进程(D3/D9)。
        with tempfile.TemporaryDirectory(prefix="git-backup-") as td:
            repo = Path(td) / "r"
            repo.mkdir()
            (repo / "a.txt").write_text("base\n", encoding="utf-8")
            with mock.patch.object(backup, "_git", _fs_git(repo)):
                fp1 = backup.compute_fingerprint(repo)
                self.assertEqual(backup.compute_fingerprint(repo), fp1)  # 重复只读不漂移
                (repo / "u.txt").write_text("untracked\n", encoding="utf-8")
                fp2 = backup.compute_fingerprint(repo)
                self.assertNotEqual(fp2, fp1)  # 未跟踪文件变化改变指纹
                (repo / "a.txt").write_text("changed\n", encoding="utf-8")
                self.assertNotEqual(backup.compute_fingerprint(repo), fp2)  # 已跟踪改动改变指纹
                # F9: 符号链接按目标串入指纹 —— 目标不同但指向内容相同也要区分, 断链不得被整体跳过
                (repo / "u2.txt").write_text("untracked\n", encoding="utf-8")  # 与 u.txt 内容相同
                link = repo / "link"
                link.symlink_to("u.txt")
                fp_link_u = backup.compute_fingerprint(repo)
                link.unlink()
                link.symlink_to("u2.txt")
                self.assertNotEqual(backup.compute_fingerprint(repo), fp_link_u, "链接目标变化必须改变指纹")
                link.unlink()
                fp_no_link = backup.compute_fingerprint(repo)
                link.symlink_to("missing.txt")  # 断链
                self.assertNotEqual(backup.compute_fingerprint(repo), fp_no_link, "断链链接也必须入指纹")

    def test_failfast_text_has_rules_and_no_graphic_symbols(self):
        with tempfile.TemporaryDirectory(prefix="git-backup-") as td:
            repo = Path(td) / "r"  # failfast_text / clone_id_of 都不需要真仓库
            with mock.patch.object(backup, "_drive_types", lambda: {}):
                txt = backup.failfast_text(repo, [], backup.clone_id_of(repo))
            self.assertIn("git config --local backup.bankPath", txt)
            for key in ("跨盘优先", "SSD 优先", "非 C 盘优先"):
                self.assertIn(key, txt)
            self.assertIn("[STOP]", txt)
            self.assertIn("[WARN]", txt)
            # 中文/ASCII 之外不得出现箭头/制表符/dingbat/emoji 等图形符号
            self.assertTrue(all(not (0x2190 <= ord(ch) <= 0x2BFF or ord(ch) >= 0x1F000) for ch in txt))

    def test_failfast_text_lists_candidate_disks(self):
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
        with tempfile.TemporaryDirectory(prefix="git-backup-") as td:
            txt = backup.failfast_text(Path(td), cands, backup.clone_id_of(Path(td)))
        for c in cands:
            self.assertIn(c["path"], txt)
        self.assertIn("与clone同盘", txt)
        self.assertIn("网络盘", txt)
        self.assertIn("C盘", txt)
        self.assertIn("跨盘/非C/本地", txt, "无标签候选给出默认标签")
        self.assertIn("local", txt, "drive_type 必须回显")
        self.assertIn("network", txt, "drive_type 必须回显")
        for size in ("500.0GiB", "120.0GiB", "900.0GiB"):
            self.assertIn(size, txt)
        self.assertTrue(all(not (0x2190 <= ord(ch) <= 0x2BFF or ord(ch) >= 0x1F000) for ch in txt))

    @unittest.skipUnless(os.name == "nt", "候选盘枚举按盘符探测, 仅 Windows 可测 (源实现 posix 返回空表)")
    def test_enumerate_candidates_sort_key_deterministic(self):
        """候选按 (跨盘, 非网络, 非C, -剩余) 字典序确定性排列。"""
        frees = {"C": 50.0, "D": 200.0, "E": 900.0}
        with tempfile.TemporaryDirectory(prefix="git-backup-") as td:
            with mock.patch.object(backup, "_drive_types", lambda: {"C": 3, "D": 3, "E": 4}):
                with mock.patch.object(
                    backup.shutil,
                    "disk_usage",
                    lambda root: SimpleNamespace(free=frees.get(str(root)[:1].upper(), 0.0) * (1024**3)),
                ):
                    cands = backup.enumerate_candidates(Path(td))
        self.assertTrue(cands, "至少探测到一个候选盘")
        keys = [(r["same_disk"], r["is_network"], r["is_c"], -r["free_gb"]) for r in cands]
        self.assertEqual(keys, sorted(keys), f"候选须按 (跨盘, 非网络, 非C, -剩余) 确定性排列: {keys}")

    def test_existing_fingerprints_only_this_clone(self):
        with tempfile.TemporaryDirectory(prefix="git-backup-") as td:
            repo = Path(td) / "r"  # 只验 ls-remote 指纹解析, 不建仓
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

            with mock.patch.object(backup, "_git", lambda *a, **k: _Proc()):
                fps = backup.existing_fingerprints(repo, "BANK", cid)
        self.assertEqual(fps, {"aaaaaaaaaa", "bbbbbbbbbb"})

    def test_existing_fingerprints_unreachable_bank_returns_empty(self):
        """ls-remote 非零 (库不可达) -> 空集且不抛: 两种不可达形态用 subTest 都覆盖(D9)。"""
        with tempfile.TemporaryDirectory(prefix="git-backup-") as td:
            repo = Path(td) / "r"  # 只验降级分支, 不建仓
            cid = backup.clone_id_of(repo)
            cases = {
                "unreachable": _FakeProc(returncode=1, stderr=b"fatal: unreachable"),
                "missing-path": _FakeProc(returncode=128, stderr=b"fatal: repository does not exist"),
            }
            for form, proc in cases.items():
                with self.subTest(form=form):
                    with mock.patch.object(backup, "_git", lambda *a, **k: proc):
                        self.assertEqual(
                            backup.existing_fingerprints(repo, Path(td) / "no-such-bank.git", cid), set()
                        )


class MainCliTest(unittest.TestCase):
    def test_main_failfast_without_config(self):
        # 无落点早退: 接缝替掉仓库解析 / 配置读取 / 探盘, 真 main 分支不变(D3)。
        with tempfile.TemporaryDirectory(prefix="git-backup-") as td:
            tmp = Path(td)
            repo = tmp / "r"
            with mock.patch.object(backup, "resolve_repo", lambda explicit: (repo, repo)):
                with mock.patch.object(backup, "read_bank", lambda repo_arg: None):
                    with mock.patch.object(backup, "enumerate_candidates", lambda toplevel: []):
                        code, out, err = _run_main(["--repo", str(repo)])
            self.assertEqual(code, 1)
            self.assertIn("backup.bankPath", out)
            self.assertIn("跨盘优先", out)
            self.assertFalse((tmp / "bank.git").exists(), "绝不静默建库")

    def test_main_stop_bank_inside_toplevel_from_subdir(self):
        """银行落点在工作树内 -> STOP; 从子目录调用也拦得住 (F1: 用 toplevel 而非 git -C 路径判定)。

        ensure_bank 的 containment 自检是纯 Path 判定, 不碰 git: 接缝只替仓库解析与配置读取,
        真 ensure_bank 照跑, 守住"子目录调用也拦"的行为结果。
        """
        with tempfile.TemporaryDirectory(prefix="git-backup-") as td:
            repo = Path(td) / "r"
            sub = repo / "subdir"
            sub.mkdir(parents=True)
            bank = repo / "bank-inside.git"  # 在 toplevel 内, 但在 subdir 外 —— 旧实现用 repo 会漏拦
            with mock.patch.object(backup, "resolve_repo", lambda explicit: (sub, repo)):
                with mock.patch.object(backup, "read_bank", lambda repo_arg: str(bank)):
                    code, out, err = _run_main(["--repo", str(sub)])
            self.assertEqual(code, 1)
            self.assertIn("[STOP]", err)
            self.assertIn("工作目录内", err)
            self.assertFalse(bank.exists(), "被拦则绝不建库")

    def test_main_expands_tilde_bank_path_from_subdir_with_reclaim(self):
        """F9: ~ 形态 backup.bankPath 展开后 ensure_bank 与 --reclaim 的 gc 落在同一裸库, 与 cwd 无关。"""
        with tempfile.TemporaryDirectory(prefix="git-backup-") as td:
            tmp = Path(td)
            repo = _init_repo(tmp / "repo")
            sub = repo / "subdir"
            sub.mkdir()
            other = tmp / "elsewhere"
            other.mkdir()
            home = tmp / "fakehome"
            home.mkdir()
            bank = home / "isolated-backup.git"
            subprocess.run(["git", "init", "--bare", "-q", str(bank)], check=True,
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            _git(repo, "config", "--local", "backup.bankPath", "~/isolated-backup.git")
            calls = []

            def spy(bank_arg, *args, **kwargs):
                calls.append((str(bank_arg), tuple(str(a) for a in args)))
                return _FakeProc()

            cwd_before = Path.cwd()
            try:
                os.chdir(other)
                with mock.patch.dict(os.environ, {"HOME": str(home), "USERPROFILE": str(home)}):
                    self.assertEqual(backup.ensure_bank(sub, repo, "~/isolated-backup.git"), bank)
                    self.assertEqual(Path("~/isolated-backup.git").expanduser().resolve(), bank)
                    with mock.patch.object(backup, "_git_bank", spy):
                        code, _out, err = _run_main(["--repo", str(sub), "--reclaim"])
            finally:
                os.chdir(cwd_before)
        self.assertEqual(code, 0, err)
        self.assertTrue(all(c[0] == str(bank) for c in calls), calls)
        gc = [c for c in calls if c[1] and c[1][0] == "gc"]
        self.assertEqual(len(gc), 1, calls)
        self.assertEqual(gc[0][1], ("gc", "--prune=7.days"))

    def test_main_resolves_relative_bank_path_against_toplevel(self):
        """F4: 相对 backup.bankPath 按 --repo 的 toplevel 解析, 与进程 cwd 无关 (守卫与 gc 目标一致)。"""
        with tempfile.TemporaryDirectory(prefix="git-backup-") as td:
            tmp = Path(td)
            repo = tmp / "r"
            sub = repo / "subdir"
            sub.mkdir(parents=True)
            other = tmp / "nested" / "other"
            other.mkdir(parents=True)
            bank = tmp / "backup-bank.git"
            subprocess.run(["git", "init", "--bare", "-q", str(bank)], check=True,
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            cwd_before = Path.cwd()
            bank_calls = []
            try:
                os.chdir(other)
                self.assertEqual(backup.ensure_bank(sub, repo, "../backup-bank.git"), bank)
                with mock.patch.object(backup, "resolve_repo", lambda explicit: (sub, repo)):
                    with mock.patch.object(backup, "read_bank", lambda repo_arg: "../backup-bank.git"):
                        with mock.patch.object(backup, "compute_fingerprint", lambda repo_arg: "fp1"):
                            with mock.patch.object(backup, "existing_fingerprints", lambda *a: {"fp1"}):
                                with mock.patch.object(
                                    backup, "_git_bank",
                                    lambda bank_arg, *args, **kw: (
                                        bank_calls.append((str(bank_arg), args)), _FakeProc()
                                    )[1],
                                ):
                                    code, _out, err = _run_main(["--repo", str(sub), "--reclaim"])
            finally:
                os.chdir(cwd_before)
            self.assertEqual(code, 0, err)
            self.assertEqual(len(bank_calls), 1, bank_calls)
            self.assertEqual(bank_calls[0][0], str(bank))
            self.assertEqual(bank_calls[0][1][0], "gc")

    def test_main_stop_bank_exists_nonbare(self):
        """落点已存在但不是 bare 库 -> STOP, 原有内容不动 (普通目录与非 bare 仓库各一)。

        ensure_bank 的 bare 判定靠一条 rev-parse --is-bare-repository: 假 _git 按真实目录形态
        应答(无 .git -> 128; 有 .git -> false), 真 ensure_bank 的 STOP 分支照跑。
        """
        def fake_git(repo_arg, *args, **kwargs):
            if (Path(repo_arg) / ".git").is_dir():
                return _FakeProc(stdout=b"false\n")  # 有 .git 但是非 bare
            return _FakeProc(returncode=128, stderr=b"fatal: not a git repository")

        with tempfile.TemporaryDirectory(prefix="git-backup-") as td:
            tmp = Path(td)
            repo = tmp / "r"
            with mock.patch.object(backup, "resolve_repo", lambda explicit: (repo, repo)):
                with mock.patch.object(backup, "_git", fake_git):
                    bank = tmp / "bank-notbare"
                    bank.mkdir()
                    marker = bank / "keep.txt"
                    marker.write_text("untouched\n", encoding="utf-8")
                    with mock.patch.object(backup, "read_bank", lambda repo_arg: str(bank)):
                        code, out, err = _run_main(["--repo", str(repo)])
                    self.assertEqual(code, 1)
                    self.assertIn("[STOP]", err)
                    self.assertEqual(marker.read_text(encoding="utf-8"), "untouched\n")
                    self.assertFalse((bank / "HEAD").exists(), "不得把普通目录 init 成裸库")

                    bank2 = tmp / "bank-repo"
                    (bank2 / ".git").mkdir(parents=True)  # 有 .git 但是非 bare, 不真 git init
                    with mock.patch.object(backup, "read_bank", lambda repo_arg: str(bank2)):
                        code, out, err = _run_main(["--repo", str(repo)])
                    self.assertEqual(code, 1)
                    self.assertIn("[STOP]", err)
                    self.assertTrue((bank2 / ".git").is_dir(), "非 bare 仓库不得被改动")

    def test_unborn_head_no_exception_stable_and_idempotent(self):
        """unborn HEAD(无 commit): 指纹只读稳定、main 不抛异常、同指纹第二次 no-op。

        空仓的只读枚举恒为空(re真 unborn 的 rev-parse HEAD 非零): 假 _git 直接应答空表, 真
        compute_fingerprint 照跑; main 侧用假接缝令 created 为空, 验证"空仓不当失败 + 幂等"。
        """
        def unborn_git(repo_arg, *args, **kwargs):
            if args and args[0] == "rev-parse":
                return _FakeProc(returncode=128, stderr=b"fatal: ambiguous argument 'HEAD'")
            return _FakeProc()

        with tempfile.TemporaryDirectory(prefix="git-backup-") as td:
            tmp = Path(td)
            repo = tmp / "empty"
            repo.mkdir()
            with mock.patch.object(backup, "_git", unborn_git):
                fp1 = backup.compute_fingerprint(repo)
                self.assertEqual(backup.compute_fingerprint(repo), fp1)  # 只读指纹稳定

            capture_log = []
            with _stub_backup_pipeline(td, created=(), capture_log=capture_log) as (stub_repo, _bank, _created):
                code, out, err = _run_main(["--repo", str(stub_repo)])
                self.assertEqual(code, 0, "空 unborn 不当作失败")
                # 同指纹再跑: 库中已有该 fp -> no-op, 不再次捕获 / 建 ref
                with mock.patch.object(backup, "existing_fingerprints", lambda *a, **k: {"abcdef0123"}):
                    code, out, err = _run_main(["--repo", str(stub_repo)])
                self.assertEqual(code, 0, "幂等")
            self.assertEqual(len(capture_log), 1, "同指纹第二次不再捕获")


class EndToEndTest(unittest.TestCase):
    def test_end_to_end_idempotent_and_readonly(self):
        # 幂等 + 只读: 真 main 分支走假接缝, 断言"同指纹第二次不再捕获/建 ref"与文件字节不变。
        # 全量对象捕获与对象可达性由保留的真 git 冒烟 test_end_to_end_captures_all_local_state 覆盖。
        with tempfile.TemporaryDirectory(prefix="git-backup-") as td:
            tmp = Path(td)
            repo = tmp / "repo"
            repo.mkdir()
            (repo / "a.txt").write_text("base\n", encoding="utf-8")
            u = repo / "u.txt"
            u.write_text("untracked\n", encoding="utf-8")
            idx = repo / ".git" / "index"
            idx.parent.mkdir()
            idx.write_bytes(b"fake-index-bytes")
            index_before = idx.read_bytes()
            file_before = u.read_bytes()

            capture_log = []
            with _stub_backup_pipeline(td, capture_log=capture_log) as (stub_repo, _bank, created):
                code, out, err = _run_main(["--repo", str(stub_repo)])
                self.assertEqual(code, 0)
                self.assertTrue(any(r.startswith("refs/backup/") for r, _ in created))
                self.assertEqual(idx.read_bytes(), index_before, "不碰真实 index")
                self.assertEqual(u.read_bytes(), file_before, "不碰工作区")
                # 同指纹再跑: 库里已有该 fp -> no-op, 不再捕获 / 不新增 ref
                with mock.patch.object(backup, "existing_fingerprints", lambda *a, **k: {"abcdef0123"}):
                    code, out, err = _run_main(["--repo", str(stub_repo)])
                self.assertEqual(code, 0, "重复执行 no-op")
            self.assertEqual(len(capture_log), 1, "重复执行不新增 ref (只捕获一次)")

    def test_end_to_end_captures_all_local_state(self):
        """分支/标签/reflog 未推提交 + 已跟踪改动 + 未跟踪文件各自成 ref, 且对象可达。"""
        with tempfile.TemporaryDirectory(prefix="git-backup-") as td:
            tmp = Path(td)
            repo = _init_repo(tmp / "r")
            # 本地分支 + 未推提交
            _git(repo, "checkout", "-q", "-b", "feature/foo")
            (repo / "b.txt").write_text("feature\n", encoding="utf-8")
            _git(repo, "add", "b.txt")
            _git(repo, "commit", "-qm", "feature commit")
            feature_blob = _git(repo, "rev-parse", "HEAD:b.txt").stdout.decode("ascii", "replace").strip()
            # 标签
            _git(repo, "tag", "v1.0")
            # reflog-only 未推提交: 提交后 reset, 该提交只留在 reflog 里
            (repo / "c.txt").write_text("reflog\n", encoding="utf-8")
            _git(repo, "add", "c.txt")
            _git(repo, "commit", "-qm", "reflog commit")
            reflog_commit = _git(repo, "rev-parse", "HEAD").stdout.decode("ascii", "replace").strip()
            reflog_blob = _git(repo, "rev-parse", "HEAD:c.txt").stdout.decode("ascii", "replace").strip()
            _git(repo, "reset", "--hard", "-q", "HEAD~1")
            # 已跟踪改动 + 未跟踪文件 (含可执行文件与符号链接, F10 验 mode 保真)
            (repo / "a.txt").write_text("changed\n", encoding="utf-8")
            (repo / "u.txt").write_text("untracked\n", encoding="utf-8")
            exe = repo / "run.bat"  # Windows CRT 对 .bat 报执行位; POSIX 下由 chmod 置执行位
            exe.write_text("@echo off\n", encoding="utf-8")
            os.chmod(exe, 0o755)
            (repo / "link-to-u").symlink_to("u.txt")

            bank = tmp / "bank.git"
            _git(repo, "config", "--local", "backup.bankPath", str(bank))
            index_before = (repo / ".git" / "index").read_bytes()
            u_before = (repo / "u.txt").read_bytes()

            code, out, err = _run_main(["--repo", str(repo)])
            self.assertEqual(code, 0)
            refs = _ls_remote(bank)
            prefix = f"refs/backup/{backup.clone_id_of(repo)}/"
            pairs = [(ln.split("\t", 1)[0].strip(), ln.split("\t", 1)[1].strip()) for ln in refs.splitlines() if prefix in ln]
            mine = [ref for _, ref in pairs]
            self.assertGreaterEqual(len(mine), 5, f"每类本地状态都要有独立 ref: {refs}")
            self.assertTrue(any("/heads/" in r for r in mine), "缺分支 ref (heads/)")
            self.assertTrue(any("/tags/" in r for r in mine), "缺标签 ref (tags/)")
            self.assertTrue(any("/reflog/" in r for r in mine), "缺 reflog 未推提交 ref")
            self.assertTrue(any(r.endswith("/tracked") for r in mine), "缺已跟踪改动 ref (tracked)")
            self.assertTrue(any(r.endswith("/untracked") for r in mine), "缺未跟踪文件 ref (untracked)")
            # 对象可达: 每个 ref 指向的对象本身必须真在裸库对象库里 (一次 batch-check 验完)
            all_shas = [sha for sha, _ in pairs]
            self.assertTrue(_cat_file_ok(bank, all_shas), f"有 ref 指向的对象不可达: {refs}")
            # 闭包: 所有 commit 的 tree/blob 也必须全在裸库 (tags/ 与 reflog/ 的 ref 同样验到这层)
            self.assertEqual(_closure_missing(repo, bank, all_shas), [], "ref 的 tree/blob 闭包在裸库不全")
            # tags 与 reflog 的 ref 要能沿 commit -> tree -> blob 真解析到文件, 且 blob 与源仓库一致
            tag_ref = next(ref for _, ref in pairs if "/tags/" in ref)
            self.assertEqual(
                _git(bank, "rev-parse", f"{tag_ref}:b.txt").stdout.decode("ascii", "replace").strip(),
                feature_blob,
                f"tags ref 在裸库解析不到 feature 提交的 b.txt blob: {tag_ref}",
            )
            reflog_refs = [ref for sha, ref in pairs if sha == reflog_commit]
            self.assertTrue(reflog_refs, f"reflog 未推提交必须有 ref 指向它: {pairs}")
            self.assertEqual(
                _git(bank, "rev-parse", f"{reflog_refs[0]}:c.txt").stdout.decode("ascii", "replace").strip(),
                reflog_blob,
                f"reflog ref 在裸库解析不到未推提交的 c.txt blob: {reflog_refs[0]}",
            )
            # F10: 未跟踪 ref 指向的 tree 里, 可执行文件 100755 / 符号链接 120000 必须保真
            untracked_ref = next(r for r in mine if r.endswith("/untracked"))
            tree_out = _git(bank, "ls-tree", untracked_ref).stdout.decode("utf-8", "replace")
            modes = {line.partition("\t")[2]: line.split()[0] for line in tree_out.splitlines() if "\t" in line}
            self.assertEqual(modes.get("run.bat"), "100755", f"可执行文件执行位丢失: {tree_out}")
            self.assertEqual(modes.get("link-to-u"), "120000", f"符号链接被当作普通文件: {tree_out}")

            # 只读 + 幂等
            self.assertEqual((repo / ".git" / "index").read_bytes(), index_before)
            self.assertEqual((repo / "u.txt").read_bytes(), u_before)
            code, out, err = _run_main(["--repo", str(repo)])
            self.assertEqual(code, 0)
            self.assertEqual(_ls_remote(bank), refs)

    def test_verify_integrity_detects_corrupted_object(self):
        """batch-check 只看存在/可读检不出内容 hash 被篡改; 逐对象重算 SHA-1 能检出并抛 [STOP]。

        产物验证类(D3/D9): 直接在磁盘上按 git loose 对象格式写一份"头对内容错"的篡改对象,
        假 _git_bank 把它解出成 batch / batch-check 两种 stdout 喂给真 verify_* 逻辑, 不建裸库。
        """
        with tempfile.TemporaryDirectory(prefix="git-backup-") as td:
            bank = Path(td) / "bank.git"
            original = b"corrupt-me\n"  # 恰好 11 字节
            blob = _blob_sha(original)
            ref = "refs/backup/corrupt-test/data"
            # 篡改: 合法 zlib + 正确 "blob 11" 头但内容已变 -> hash 不匹配
            raw = b"blob 11\0tampered!!\n"
            obj = bank / "objects" / blob[:2] / blob[2:]
            obj.parent.mkdir(parents=True)
            obj.write_bytes(zlib.compress(raw))
            header, content = zlib.decompress(obj.read_bytes()).split(b"\0", 1)
            check_line = f"{blob} {header.decode('ascii')}\n".encode("ascii")  # batch-check 只看头/大小
            batch_out = check_line + content + b"\n"

            def fake_bank(bank_arg, *args, check=True, stdin=None, **kwargs):
                if "--batch-check" in args:
                    return _FakeProc(stdout=check_line)
                if "--batch" in args:
                    return _FakeProc(stdout=batch_out)
                raise AssertionError(f"假 _git_bank 收到未登记命令: {args}")

            with mock.patch.object(backup, "_git_bank", fake_bank):
                self.assertTrue(backup.verify_new_refs(bank, [(ref, blob)]), "batch-check 看不出内容已损坏")
                with self.assertRaises(RuntimeError) as ctx:
                    backup.verify_objects_integrity(bank, [(ref, blob)])
            self.assertIn("[STOP]", str(ctx.exception))
            self.assertIn("SHA-1", str(ctx.exception))

    def test_two_clones_same_content_object_stored_once(self):
        """两不同 clone 推完全相同内容: 命名空间独立, untracked 对象 SHA 相同且库中只存一份。

        评审 r1 F6 恢复真 git 冒烟: 内容寻址去重是**推入裸库后的对象库结果**, 不是 SHA 计算前提。
        假 _git 的"同内容 -> 同 SHA"只验了前提, 必须由 count-objects before/after + cat-file -t
        钉住"第二 clone 未新增对象副本、对象真落库"这一被测行为结果。
        """
        fixed = {"GIT_AUTHOR_DATE": backup.FIXED_GIT_DATE, "GIT_COMMITTER_DATE": backup.FIXED_GIT_DATE}

        def g(path, *args):
            env = os.environ.copy()
            env.update(_GIT_IDENTITY_ENV)
            env.update(fixed)  # 固定提交时间 -> 两源仓 base commit SHA 一致
            return subprocess.run(
                ["git", "-C", str(path), *args],
                check=True,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                env=env,
            )

        def make_source(path):
            path.mkdir(parents=True, exist_ok=True)
            g(path, "init", "-q", "-b", "main")
            g(path, "config", "user.name", "tester")
            g(path, "config", "user.email", "t@t.t")
            g(path, "config", "commit.gpgsign", "false")
            g(path, "config", "tag.gpgsign", "false")
            (path / "a.txt").write_text("base\n", encoding="utf-8")
            g(path, "add", "a.txt")
            g(path, "commit", "-qm", "base")
            (path / "a.txt").write_text("changed\n", encoding="utf-8")
            (path / "u.txt").write_text("same-untracked\n", encoding="utf-8")
            return path

        with tempfile.TemporaryDirectory(prefix="git-backup-") as td:
            tmp = Path(td)
            bank = tmp / "bank.git"
            c1, c2 = make_source(tmp / "clone-one"), make_source(tmp / "clone-two")
            self.assertNotEqual(backup.clone_id_of(c1), backup.clone_id_of(c2), "不同路径须得不同 clone-id")
            g(c1, "config", "--local", "backup.bankPath", str(bank))
            g(c2, "config", "--local", "backup.bankPath", str(bank))
            subprocess.run(["git", "init", "--bare", "-q", str(bank)], check=True)

            def object_count():
                out = subprocess.run(
                    ["git", f"--git-dir={bank}", "count-objects", "-v"],
                    check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                ).stdout.decode("ascii", "replace")
                vals = {}
                for line in out.splitlines():
                    key, sep, val = line.partition(":")
                    if sep:
                        vals[key.strip()] = val.strip()
                return int(vals.get("count", 0)) + int(vals.get("in-pack", 0))

            code, _, _ = _run_main(["--repo", str(c1)])
            self.assertEqual(code, 0)
            before = object_count()
            code, _, _ = _run_main(["--repo", str(c2)])
            self.assertEqual(code, 0)
            after = object_count()

            refs = _ls_remote(bank)
            ns1 = f"refs/backup/{backup.clone_id_of(c1)}/"
            ns2 = f"refs/backup/{backup.clone_id_of(c2)}/"

            def untracked_sha(ns):
                for line in refs.splitlines():
                    sha, _, ref = line.partition("\t")
                    ref = ref.strip()
                    if ref.startswith(ns) and ref.endswith("/untracked"):
                        return sha.strip()
                return None

            u1, u2 = untracked_sha(ns1), untracked_sha(ns2)
            self.assertTrue(u1 and u2, f"两 clone 命名空间都须在库中(互不覆盖): {refs}")
            self.assertEqual(u1, u2, f"相同内容的 untracked 对象须同一 SHA: {u1} vs {u2}")
            typ = subprocess.run(
                ["git", f"--git-dir={bank}", "cat-file", "-t", u1],
                stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            )
            self.assertEqual(typ.returncode, 0)
            self.assertEqual(typ.stdout.decode("ascii", "replace").strip(), "commit")
            self.assertEqual(after, before, f"第二 clone 推相同内容不得新增对象副本: {before} -> {after}")


class RetentionTest(unittest.TestCase):
    def test_retention_keeps_last_three_and_spares_other_clone(self):
        """4 份快照 -> 只清本 clone 最旧那份、留最近 3 份; 前缀相邻 clone 的 ref 原样保留。

        内存 ref 表假 _git_bank 只替裸库读写; 真 list_bank_refs / prune_old_snapshots 的分组、
        字典序删最旧、命名空间隔离全照跑(D3/D9)。
        """
        cid, other = "myclone", "myclone2"  # 互为前缀的相邻 clone-id
        mine = [f"{backup.REF_ROOT}/{cid}/{stamp}-aaaaaaaaaa/HEAD" for stamp in
                ("20260101-000000", "20260102-000000", "20260103-000000", "20260104-000000")]
        foreign = f"{backup.REF_ROOT}/{other}/20260101-000000-aaaaaaaaaa/HEAD"
        fake, state = _refstore_git_bank(mine + [foreign])
        with mock.patch.object(backup, "_git_bank", fake):
            deleted = backup.prune_old_snapshots("BANK", cid, keep=3)
            self.assertIn(mine[0], deleted, "最旧快照应被删除")
            self.assertNotIn(foreign, deleted, "前缀相邻 clone 的同名快照段不得被 prune 删除")
            remaining = backup.list_bank_refs("BANK", cid)
            self.assertNotIn(mine[0], remaining, "最旧快照的 leaf ref 必须从裸库删除")
            self.assertTrue(all(r in remaining for r in mine[1:]), "最近 3 份快照须全部保留")
            self.assertIn(foreign, state["refs"], "前缀相邻 clone 的 ref 必须原样保留")
            self.assertNotIn(foreign, remaining, "list_bank_refs 不得串到前缀相邻 clone 命名空间")

    def test_prune_delete_failure_stops(self):
        """单个 leaf ref 删除失败 -> 抛 [STOP], 不静默吞掉 (F1)。"""
        cid = "myclone"
        refs = [f"{backup.REF_ROOT}/{cid}/{stamp}-aaaaaaaaaa/HEAD" for stamp in
                ("20260101-000000", "20260102-000000", "20260103-000000", "20260104-000000")]
        fake, _state = _refstore_git_bank(refs)

        def spy(bank_arg, *args, **kwargs):
            if args and args[0] == "update-ref" and "-d" in args:
                raise RuntimeError("[STOP] git update-ref -d 失败: simulated delete failure")
            return fake(bank_arg, *args, **kwargs)

        with mock.patch.object(backup, "_git_bank", spy):
            with self.assertRaises(RuntimeError) as ctx:
                backup.prune_old_snapshots("BANK", cid, keep=3)
        self.assertIn("[STOP]", str(ctx.exception), "删除失败必须抛 [STOP], 不得静默跳过")

    def test_prune_keep_zero_deletes_all(self):
        """keep<=0 -> 清掉该 clone 全部快照, 不依赖 [:-keep] 的空切片歧义 (F2)。"""
        cid = "myclone"
        refs = [f"{backup.REF_ROOT}/{cid}/{stamp}-aaaaaaaaaa/HEAD" for stamp in
                ("20260101-000000", "20260102-000000", "20260103-000000", "20260104-000000")]
        fake, state = _refstore_git_bank(refs)
        with mock.patch.object(backup, "_git_bank", fake):
            deleted = backup.prune_old_snapshots("BANK", cid, keep=0)
            self.assertEqual(len(deleted), 4, f"keep=0 应清掉全部 4 份: {deleted}")
            self.assertEqual(backup.list_bank_refs("BANK", cid), [], "keep=0 后本 clone 不应残留任何 ref")
        self.assertEqual(state["refs"], set(), "keep=0 后内存裸库不应残留任何 ref")

    def test_list_bank_refs_unreachable_bank_returns_empty(self):
        """库路径不存在 / 存在但不是 git 库 / for-each-ref 非零 -> 空表, 不炸(三种形态 subTest)。"""
        with tempfile.TemporaryDirectory(prefix="git-backup-") as td:
            plain = Path(td) / "plain-dir"
            plain.mkdir()
            unreachable = lambda *a, **k: _FakeProc(returncode=128, stderr=b"fatal: not a git repository")
            with mock.patch.object(backup, "_git_bank", unreachable):
                for bank in (Path(td) / "no-such-bank.git", plain, "BANK"):
                    with self.subTest(bank=str(bank)):
                        self.assertEqual(backup.list_bank_refs(bank, "myclone"), [])

    def test_prune_old_snapshots_unreachable_bank_returns_empty(self):
        """库不可达 -> 无 ref 可删, 返回空表, 且不尝试任何 update-ref。"""
        missing_bank = Path("no-such-bank.git")
        calls = []

        def spy(bank_arg, *args, **kwargs):
            calls.append(tuple(str(a) for a in args))
            return _FakeProc(returncode=128, stderr=b"fatal: not a git repository")

        with mock.patch.object(backup, "_git_bank", spy):
            self.assertEqual(backup.prune_old_snapshots(missing_bank, "myclone", keep=1), [])
            calls.clear()
            self.assertEqual(backup.prune_old_snapshots(missing_bank, "myclone", keep=0), [])
        self.assertEqual([c for c in calls if c and c[0] == "update-ref"], [], "库不可达时不得尝试删 ref")


class PipelinePolicyTest(unittest.TestCase):
    def test_main_stamp_has_millisecond_precision(self):
        """快照 stamp 精确到毫秒, 同一秒内不同指纹按时间序而非 fp 字典序排序 (F3)。

        判据是 main 生成并回显的命名空间段; capture/push/自检全是 heavy git 阶段, 用假接缝替掉。
        """
        with tempfile.TemporaryDirectory(prefix="git-backup-") as td:
            with _stub_backup_pipeline(td) as (repo, _bank, _created):
                code, out, err = _run_main(["--repo", str(repo), "--verbose"])
                self.assertEqual(code, 0)
                ns_line = next(l for l in out.splitlines() if "命名空间" in l)
                ns = ns_line.split()[-1]  # refs/backup/<cid>/<stamp>-<fp>
                segment = ns.rsplit("/", 1)[1]
                stamp, fp = segment.rsplit("-", 1)  # fp 仍是最后一段
                self.assertRegex(fp, r"^[0-9a-f]{10}$", f"fp 须仍为末段 10 位 hex: {segment}")
                self.assertRegex(stamp, r"^\d{8}-\d{6}-\d{3}$", f"stamp 须定宽到毫秒: {stamp}")

    def test_keep_flag_forwarded_to_prune(self):
        """--keep N 必须透传到 prune_old_snapshots(keep=N), 不带时默认 3; main 漏传或写死都会红。"""
        keep_log = []
        with tempfile.TemporaryDirectory(prefix="git-backup-") as td:
            with _stub_backup_pipeline(td, keep_log=keep_log) as (repo, _bank, _created):
                code, out, err = _run_main(["--repo", str(repo), "--keep", "1"])
                self.assertEqual(code, 0, err)
                self.assertEqual(keep_log, [1], "--keep 1 须原样透传为 keep=1")

                keep_log.clear()
                code, out, err = _run_main(["--repo", str(repo)])
                self.assertEqual(code, 0, err)
                self.assertEqual(keep_log, [3], "不带 --keep 时默认 keep=3")

    def test_reclaim_is_opt_in(self):
        """默认不跑 git gc; 仅 --reclaim 触发一次, 且带保守 --prune 宽限期。

        只观察 main 是否把 gc 派到裸库接缝; 同时钉住 --prune 的完整取值形态, 让非法宽限期
        在假接缝下也会被抓到。 heaviest 的 capture/push/自检用假接缝替掉。
        """
        calls = []

        def spy(bank_arg, *args, **kwargs):
            calls.append(tuple(str(a) for a in args))
            return _FakeProc()

        with tempfile.TemporaryDirectory(prefix="git-backup-") as td:
            with _stub_backup_pipeline(td) as (repo, _bank, _created):
                with mock.patch.object(backup, "_git_bank", spy):
                    code, out, err = _run_main(["--repo", str(repo)])
                    self.assertEqual(code, 0)
                    self.assertFalse([c for c in calls if c and c[0] == "gc"], "默认绝不自动 prune 共享库")

                    calls.clear()
                    code, out, err = _run_main(["--repo", str(repo), "--reclaim"])
                    self.assertEqual(code, 0)
                    gc = [c for c in calls if c and c[0] == "gc"]
                    self.assertEqual(len(gc), 1, f"--reclaim 应恰好触发一次 gc: {gc}")
                    prune = [str(a) for a in gc[0] if str(a).startswith("--prune=")]
                    self.assertEqual(len(prune), 1, f"gc 须带保守 --prune 宽限期: {gc}")
                    self.assertRegex(prune[0], r"^--prune=\d+\.days$", f"gc 须带保守 --prune 宽限期: {gc}")

    def test_reclaim_runs_on_fingerprint_hit(self):
        """F1/D21: sync 已推当前指纹而命中 no-op 时, 显式 --reclaim 仍须真跑一次 gc。"""
        calls = []

        def spy(bank_arg, *args, **kwargs):
            calls.append(tuple(str(a) for a in args))
            return _FakeProc()

        with tempfile.TemporaryDirectory(prefix="git-backup-") as td:
            with _stub_backup_pipeline(td, existing={"abcdef0123"}) as (repo, _bank, _created):
                with mock.patch.object(backup, "_git_bank", spy):
                    code, out, err = _run_main(["--repo", str(repo)])
                    self.assertEqual(code, 0, err)
                    self.assertFalse([c for c in calls if c and c[0] == "gc"], "默认绝不自动 prune")

                    calls.clear()
                    code, out, err = _run_main(["--repo", str(repo), "--reclaim"])
                    self.assertEqual(code, 0, err)
                    gc = [c for c in calls if c and c[0] == "gc"]
                    self.assertEqual(len(gc), 1, f"指纹命中时 --reclaim 仍须触发一次 gc: {gc}")
                    self.assertTrue(any(str(a).startswith("--prune=") for a in gc[0]), gc)

    def test_reclaim_runs_on_empty_capture(self):
        """F2: 空捕获(created=())带 --reclaim 仍须恰好一次 gc --prune=..., 不带为零次。"""
        calls = []

        def spy(bank_arg, *args, **kwargs):
            calls.append(tuple(str(a) for a in args))
            return _FakeProc()

        with tempfile.TemporaryDirectory(prefix="git-backup-") as td:
            with _stub_backup_pipeline(td, created=()) as (repo, _bank, _created):
                with mock.patch.object(backup, "_git_bank", spy):
                    code, _out, err = _run_main(["--repo", str(repo)])
                    self.assertEqual(code, 0, err)
                    self.assertFalse([c for c in calls if c and c[0] == "gc"])
                    calls.clear()
                    code, _out, err = _run_main(["--repo", str(repo), "--reclaim"])
                    self.assertEqual(code, 0, err)
                    gc = [c for c in calls if c and c[0] == "gc"]
                    self.assertEqual(len(gc), 1, gc)
                    self.assertTrue(any(str(a).startswith("--prune=") for a in gc[0]), gc)

    def test_reclaim_gc_failure_stops(self):
        """git gc 非零 -> reclaim_bank 抛 [STOP]; main --reclaim 退 1, 不静默吞 gc 失败。

        照 test_prune_delete_failure_stops 的写法: reclaim_bank 真跑, 只把裸库接缝 _git_bank 对 gc 的
        返回换成非零; capture/push/自检等重型阶段仍走假接缝。
        """
        def spy(bank_arg, *args, **kwargs):
            if args and args[0] == "gc":
                return _FakeProc(returncode=1, stderr=b"gc: simulated gc failure")
            return _FakeProc()

        with tempfile.TemporaryDirectory(prefix="git-backup-") as td:
            with _stub_backup_pipeline(td) as (repo, bank, _created):
                with mock.patch.object(backup, "_git_bank", spy):
                    with self.assertRaises(RuntimeError) as ctx:
                        backup.reclaim_bank(bank)
                    self.assertIn("[STOP]", str(ctx.exception), "gc 失败必须抛 [STOP], 不得静默吞掉")
                    self.assertIn("simulated gc failure", str(ctx.exception), "须带上 git 的 stderr")

                    code, out, err = _run_main(["--repo", str(repo), "--reclaim"])
        self.assertEqual(code, 1)
        self.assertIn("[STOP]", err)

    def test_reclaim_gc_failure_stops_on_fingerprint_hit(self):
        """F10: 指纹命中分支 --reclaim 的 gc 非零时 main 返回 1 并输出 [STOP], 不吞回收失败。"""
        calls = []

        def spy(bank_arg, *args, **kwargs):
            calls.append(tuple(str(a) for a in args))
            if args and args[0] == "gc":
                return _FakeProc(returncode=1, stderr=b"gc: simulated gc failure on fingerprint hit")
            return _FakeProc()

        with tempfile.TemporaryDirectory(prefix="git-backup-") as td:
            with _stub_backup_pipeline(td, existing={"abcdef0123"}) as (repo, _bank, _created):
                with mock.patch.object(backup, "_git_bank", spy):
                    code, _out, err = _run_main(["--repo", str(repo), "--reclaim"])
        self.assertEqual(code, 1)
        self.assertIn("[STOP]", err)
        self.assertIn("simulated gc failure on fingerprint hit", err)
        gc = [c for c in calls if c and c[0] == "gc"]
        self.assertEqual(len(gc), 1, calls)

    def test_incremental_selfcheck_detects_missing_object_once(self):
        """单次 batch-check 检出本次新增对象缺失 -> [STOP] 非零退出, 且 batch-check 只调用一次。

        真 batch-check 的"缺失"判定由 verify_integrity 专项以真对象覆盖; 这里只钉 main 的
        自检接线与调用次数, 用假接缝替掉 capture/push 等重型 git 阶段。
        """
        batch_calls = []

        def spy(bank_arg, *args, **kwargs):
            if args and args[0] == "cat-file" and "--batch-check" in args:
                batch_calls.append(args)
                payload = kwargs.get("stdin") or b""
                out = b"".join(ln + b" missing\n" for ln in payload.splitlines() if ln)
                return _FakeProc(out)
            return _FakeProc()

        with tempfile.TemporaryDirectory(prefix="git-backup-") as td:
            with _stub_backup_pipeline(td, keep_selfcheck=True) as (repo, _bank, _created):
                with mock.patch.object(backup, "_git_bank", spy):
                    code, out, err = _run_main(["--repo", str(repo)])
        self.assertEqual(code, 1)
        self.assertIn("[STOP]", err)
        self.assertIn("缺失", err)
        self.assertEqual(len(batch_calls), 1, "增量自检只能调用一次 batch-check (开销不随库总量增长)")

    def test_verify_flag_uses_bundle_path(self):
        """--verify 走 bundle create + bundle verify 深检; 默认轻量自检不跑 bundle。

        只钉 bundle 调用路径与 create/verify 子命令、bundle 文件落点; 逐对象 SHA-1 重算的真检测由
        verify_integrity 专项覆盖。
        """
        bundle_calls = []

        def spy(bank_arg, *args, **kwargs):
            if args and args[0] == "bundle":
                bundle_calls.append(tuple(str(a) for a in args))
            return _FakeProc()

        with tempfile.TemporaryDirectory(prefix="git-backup-") as td:
            with _stub_backup_pipeline(td, keep_bundle=True) as (repo, _bank, _created):
                with mock.patch.object(backup, "_git_bank", spy):
                    code, out, err = _run_main(["--repo", str(repo), "--verify"])
                    self.assertEqual(code, 0)
                    creates = [c for c in bundle_calls if len(c) > 1 and c[1] == "create"]
                    verifies = [c for c in bundle_calls if len(c) > 1 and c[1] == "verify"]
                    self.assertEqual(len(creates), 1, f"--verify 应恰好造一次 bundle: {bundle_calls}")
                    self.assertEqual(len(verifies), 1, f"--verify 应恰好验一次 bundle: {bundle_calls}")
                    self.assertTrue(creates[0][2].endswith(".bundle"), f"bundle 落点须是 .bundle 文件: {bundle_calls}")
                    self.assertEqual(verifies[0][2], creates[0][2], f"bundle 落点须一致: {bundle_calls}")

                    bundle_calls.clear()
                    code, out, err = _run_main(["--repo", str(repo)])
                    self.assertEqual(code, 0)
                    self.assertFalse(bundle_calls, "默认轻量自检不跑 bundle 深检")

    def test_verify_bundle_failure_stops(self):
        """bundle verify 非零 -> verify_bundle 抛 [STOP]; main --verify 退 1; 默认(无 --verify)仍不跑 bundle。"""
        bundle_calls = []

        def spy(bank_arg, *args, **kwargs):
            if args and args[0] == "bundle":
                bundle_calls.append(tuple(str(a) for a in args))
                if len(args) > 1 and args[1] == "verify":
                    return _FakeProc(returncode=1, stderr=b"error: simulated bundle verify failure")
            return _FakeProc()

        with tempfile.TemporaryDirectory(prefix="git-backup-") as td:
            with _stub_backup_pipeline(td, keep_bundle=True) as (repo, bank, created):
                with mock.patch.object(backup, "_git_bank", spy):
                    with self.assertRaises(RuntimeError) as ctx:
                        backup.verify_bundle(bank, created)
                    self.assertIn("[STOP]", str(ctx.exception), "bundle verify 失败必须抛 [STOP]")
                    self.assertIn("simulated bundle verify failure", str(ctx.exception), "须带上 git 的 stderr")

                    code, out, err = _run_main(["--repo", str(repo), "--verify"])
                    self.assertEqual(code, 1)
                    self.assertIn("[STOP]", err)

                    bundle_calls.clear()
                    code, out, err = _run_main(["--repo", str(repo)])
                    self.assertEqual(code, 0, err)
                    self.assertFalse(bundle_calls, "默认轻量自检不跑 bundle 深检")

    def test_integrity_only_on_verify_and_scoped_to_created(self):
        """默认 (无 --verify) 不跑逐对象重算; --verify 才跑且只喂 created 的 sha, 不做全库扫描。

        内容 hash 真检测由 verify_integrity 专项(真篡改 blob)覆盖; 这里把 capture/push 换成
        假接缝, 让 verify_objects_integrity 真跑在假 _git_bank 上, 只钉调用面的不变量。
        """
        integrity_calls = []
        fsck_calls = []

        def spy(bank_arg, *args, **kwargs):
            if args and args[0] == "fsck":
                fsck_calls.append(tuple(str(a) for a in args))
            if args and args[0] == "cat-file" and "--batch" in args and "--batch-check" not in args:
                integrity_calls.append(kwargs.get("stdin") or b"")
                payload = b"".join(f"{sha} blob 3\nabc\n".encode("ascii") for sha in integrity_calls[-1].decode().split())
                return _FakeProc(payload)
            return _FakeProc()

        with tempfile.TemporaryDirectory(prefix="git-backup-") as td:
            with _stub_backup_pipeline(td, keep_integrity=True) as (repo, _bank, created):
                with mock.patch.object(backup, "_git_bank", spy):
                    # 默认轻量自检: 既不逐对象重算, 也不跑 fsck
                    code, out, err = _run_main(["--repo", str(repo)])
                    self.assertEqual(code, 0)
                    self.assertFalse(integrity_calls, "默认轻量自检绝不逐对象重算")
                    self.assertFalse(fsck_calls, "默认轻量自检绝不跑 fsck")

                    # --verify: 假接缝使 created 集合恰等于本次新增对象, 断言只喂这些 sha。
                    integrity_calls.clear()
                    code, out, err = _run_main(["--repo", str(repo), "--verify"])
                    self.assertEqual(code, 0)
                    self.assertEqual(len(integrity_calls), 1, f"--verify 应恰好跑一次逐对象重算: {integrity_calls}")
                    fed = {line.decode("ascii", "replace") for line in integrity_calls[0].splitlines() if line}
                    created_shas = {sha for _, sha in created}
                    self.assertEqual(fed, created_shas, f"只应校验本次新增对象的 sha: fed={fed} created={created_shas}")
                    self.assertFalse(fsck_calls, "逐对象重算不得退化为全库 fsck")

    def _integrity_outcome(self, created, stdout):
        """在假 _git_bank (cat-file --batch 恒回 stdout) 下跑 verify_objects_integrity, 返回异常文案; 不抛则返回 None。"""
        with mock.patch.object(backup, "_git_bank", lambda *a, **k: _FakeProc(stdout)):
            try:
                backup.verify_objects_integrity("BANK", created)
            except RuntimeError as exc:
                return str(exc)
        return None

    def test_integrity_stops_on_missing_batch_header(self):
        """batch 输出在某个对象处连 header 行都没有 (含输出整体为空) -> [STOP] 并停止: 其后对象不再检查。"""
        created = [("r/a", _FAKE_BLOB_SHA), ("r/b", _SHA_B), ("r/c", _SHA_C)]
        whole = f"{_FAKE_BLOB_SHA} blob 3\nabc\n".encode("ascii")  # 一条完整记录
        # (stdout, 在哪个对象处断掉, 其后不该再被检查的对象)
        for stdout, cut_at, never_seen in ((b"", _FAKE_BLOB_SHA, _SHA_B), (whole, _SHA_B, _SHA_C)):
            with self.subTest(stdout=stdout):
                msg = self._integrity_outcome(created, stdout)
                self.assertIsNotNone(msg, "缺 header 必须抛 RuntimeError")
                self.assertIn("[STOP]", msg)
                self.assertIn(f"{cut_at}: batch 输出缺 header", msg)
                self.assertNotIn(never_seen, msg, "缺 header 即停止, 其后对象不再检查")

    def test_integrity_continues_past_missing_object(self):
        """header 报 missing (或字段不足) -> 记坏后继续: 其后对象照常检查, 中间的正常对象不误报。"""
        created = [("r/a", _SHA_A), ("r/ok", _FAKE_BLOB_SHA), ("r/c", _SHA_C)]
        ok = f"{_FAKE_BLOB_SHA} blob 3\nabc\n".encode("ascii")
        forms = {
            "missing": f"{_SHA_A} missing\n".encode("ascii") + ok + f"{_SHA_C} missing\n".encode("ascii"),
            "short-fields": b"\n" + ok + b"\n",  # 空行: header 字段不足
        }
        for form, stdout in forms.items():
            with self.subTest(form=form):
                msg = self._integrity_outcome(created, stdout)
                self.assertIsNotNone(msg, "missing / 字段不足必须抛 RuntimeError")
                self.assertIn("[STOP]", msg)
                self.assertIn(f"{_SHA_A}:", msg)
                self.assertIn(f"{_SHA_C}:", msg, "记坏后须继续检查到其后的对象")
                self.assertNotIn(_FAKE_BLOB_SHA, msg, "夹在中间的正常对象不得被误报")

    def test_integrity_continues_past_illegal_size(self):
        """header 的 size 不是整数 -> 记坏后继续: 其后对象照常检查, 中间的正常对象不误报。"""
        created = [("r/a", _SHA_A), ("r/ok", _FAKE_BLOB_SHA), ("r/c", _SHA_C)]
        stdout = (
            f"{_SHA_A} blob not-a-number\n".encode("ascii")
            + f"{_FAKE_BLOB_SHA} blob 3\nabc\n".encode("ascii")
            + f"{_SHA_C} missing\n".encode("ascii")
        )
        msg = self._integrity_outcome(created, stdout)
        self.assertIsNotNone(msg, "非法 size 必须抛 RuntimeError")
        self.assertIn("[STOP]", msg)
        self.assertIn(f"{_SHA_A}: 非法 size not-a-number", msg)
        self.assertIn(f"{_SHA_C}:", msg, "记坏后须继续检查到其后的对象")
        self.assertNotIn(_FAKE_BLOB_SHA, msg, "夹在中间的正常对象不得被误报")

    def test_integrity_stops_on_content_length_mismatch(self):
        """内容比 header 声明的 size 短 (或 size 为负) -> [STOP] 并停止: 其后对象不再检查。"""
        created = [("r/a", _SHA_A), ("r/c", _SHA_C)]
        forms = {
            "truncated": (f"{_SHA_A} blob 100\nabc".encode("ascii"), "内容长度异常 100"),
            "negative": (f"{_SHA_A} blob -1\nabc\n".encode("ascii"), "内容长度异常 -1"),
        }
        for form, (stdout, detail) in forms.items():
            with self.subTest(form=form):
                msg = self._integrity_outcome(created, stdout)
                self.assertIsNotNone(msg, "内容长度异常必须抛 RuntimeError")
                self.assertIn("[STOP]", msg)
                self.assertIn(f"{_SHA_A}: {detail}", msg)
                self.assertNotIn(_SHA_C, msg, "长度异常即停止, 其后对象不再检查")


if __name__ == "__main__":
    unittest.main(verbosity=2)
