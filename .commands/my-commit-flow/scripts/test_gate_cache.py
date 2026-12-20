"""_gate_cache.py 守阵 —— 闸门凭据的指纹 / 缓存 / 复用判定。真 git 临时仓库测面 hash,
外部态(版本 / env)统一钉死, git 失败路径用替身验 fail-closed(复用 test_commit.py 的 _git 范式)。

## 测试计划(每个测试函数一条)
- test_first_run_no_cache_reuses_nothing: 空缓存 -> resolve_reuse 返回 False
- test_same_tree_reuses: 真跑绿写凭据后树不变 -> 复用 True, 原因含指纹摘要/真跑时刻
- test_reuse_does_not_refresh_timestamp: 复用后 ran_at 不变(TTL 从真跑算起)
- test_ttl_expiry_forces_rerun: now 推进 >3h -> 不复用
- test_ttl_lower_boundary_still_reuses: now 取 T0+TTL-60 -> 仍复用 True(与过期侧成对钉住边界)
- test_empty_match_sentinel_gate_not_reusable: match 含空串哨兵 -> 指纹 None -> 不复用(F1)
- test_version_env_change_invalidates_old_credential: 绿凭据成立后改 version / CI -> 指纹变化且旧凭据失效
- test_red_result_clears_cache: mark_result(ok=False) 删条目 -> 下次不复用
- test_force_disables_reuse: force=True -> 不复用(--no-gate-reuse)
- test_doc_only_change_keeps_quick_fingerprint: quick match=src/*/tests/*, 仅改 README -> 指纹不变
- test_source_change_changes_quick_fingerprint: 改 src/a.py -> 指纹变化
- test_git_mv_changes_fingerprint: git mv src/a.py src/b.py -> 指纹变化(删+增两面)
- test_new_file_changes_fingerprint: 新增 match 面文件(未跟踪) -> 指纹变化
- test_deleted_file_changes_fingerprint: 删除 match 面文件 -> 指纹变化
- test_gate_config_change_invalidates_all: 改临时仓 .my-commit-flow.toml -> 所有闸门指纹变化
- test_engine_script_change_invalidates_all: 改临时仓 gate.py -> 所有闸门指纹变化
- test_changed_placeholder_gate_not_reusable: run 含 <changed: -> 指纹 None -> 不复用(F2 简化)
- test_corrupt_cache_fails_closed: 缓存 JSON 损坏 -> load_cache 返回 {} -> 不复用
- test_unreadable_input_fails_closed: git 调用失败 -> gate_fingerprint 返回 None -> 不复用
- test_cache_roundtrip: save/load 保持条目结构
- test_reuse_wrapper_mixed_batch: 共享包装混合批次(一复用一真跑) -> 复用不进 failures / ran 只认真跑的 / 逐闸门记账
- test_reuse_wrapper_fail_closed: 共享包装 fail-closed -> resolve_reuse 抛异常或返回 False 时闸门照跑
- test_reuse_wrapper_fingerprint_after_mutation: 凭据指纹在真跑之后才算 -> 会改文件的闸门改完树后,
  记录的是格式化后的树(非跑前旧树), 下次同树才能复用(issue 26-12-21-0427)
"""

from __future__ import annotations

import sys
import tempfile
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

import _gate_cache as cache  # noqa: E402
import _gate_reuse as reuse  # noqa: E402
from _pipeline import run_capture  # noqa: E402

T0 = 1_700_000_000.0
TTL = 3 * 3600
CHANGED = ["src/a.py", "tests/test_x.py"]

# 共享输入占位 + match 面文件, 全部进 base 提交(真 git HEAD 可用)。
_BASE_FILES = {
    "pyproject.toml": "[project]\nname = \"gate-cache-test\"\n",
    "conftest.py": "# conftest placeholder\n",
    "uv.lock": "# uv lock placeholder\n",
    ".my-commit-flow.toml": "[[gates]]\nmatch = [\"src/*\"]\n",
    ".commands/test/config.toml": "[pack]\nname = \"test\"\n",
    ".commands/my-commit-flow/gate.py": "# gate engine placeholder\n",
    "src/a.py": "print('a')\n",
    "tests/test_x.py": "def test_x():\n    pass\n",
    "README.md": "doc line\n",
}


def _git(cwd: Path, *args: str) -> str:
    # 与 test_commit.py::_git 同款: 走 run_capture 防 Windows 高负载挂死。
    proc = run_capture(["git", *args], cwd=cwd)
    assert proc.returncode == 0, f"git {' '.join(args)} 失败: {proc.stderr}"
    return proc.stdout.strip()


def _write(repo: Path, rel: str, content: str) -> None:
    path = repo / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")


def _commit_all(repo: Path, msg: str) -> None:
    _git(repo, "add", "-A")
    _git(repo, "commit", "-m", msg)


def _git_mv(repo: Path, src: str, dst: str) -> None:
    _git(repo, "mv", src, dst)


def _git_rm(repo: Path, path: str) -> None:
    _git(repo, "rm", path)


def _patch_shared_inputs(monkeypatch) -> None:
    """钉死版本 / env 白名单, 避免宿主环境漂移导致指纹跨用例不稳。"""
    monkeypatch.setattr(cache, "_version_snapshot", lambda: "python=fixed|pytest=fixed")
    monkeypatch.setenv("TMPDIR", tempfile.gettempdir())  # 真目录, 不破坏 tempfile.mkstemp
    monkeypatch.setenv("_COV_MEASURING", "")
    monkeypatch.setenv("CI", "0")


@pytest.fixture()
def gitrepo(tmp_path, monkeypatch):
    """真 git init + user 配置 + base 提交; cwd 钉在仓内, 返回仓根 Path。"""
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "-b", "main")
    _git(repo, "config", "user.email", "t@t")
    _git(repo, "config", "user.name", "t")
    for rel, content in _BASE_FILES.items():
        _write(repo, rel, content)
    _commit_all(repo, "base")
    monkeypatch.chdir(repo)
    _patch_shared_inputs(monkeypatch)
    return repo


def _quick_gate() -> dict:
    return {
        "match": ["src/*", "tests/*"],
        "run": ["uv run pytest -q"],
        "auto": True,  # 与真实闸门一致; 包装函数不复用 manual 闸门(会丢 manual 提示)
        "note": "quick",
    }


def _fp(repo: Path, gate: dict | None = None, changed: list[str] | None = None) -> str | None:
    return cache.gate_fingerprint(repo, gate or _quick_gate(), CHANGED if changed is None else changed)


def test_first_run_no_cache_reuses_nothing(gitrepo):
    reuse, entry, reason = cache.resolve_reuse(gitrepo, _quick_gate(), CHANGED, T0)
    assert reuse is False
    assert entry is None
    assert "无凭据条目" in reason


def test_same_tree_reuses(gitrepo):
    gate = _quick_gate()
    fp = _fp(gitrepo, gate)
    assert fp is not None
    cache.mark_result(gitrepo, gate, fp, True, T0)
    reuse, entry, reason = cache.resolve_reuse(gitrepo, gate, CHANGED, T0 + 60)
    assert reuse is True
    assert entry["fingerprint"] == fp
    assert fp[:8] in reason
    assert "真跑于" in reason


def test_reuse_does_not_refresh_timestamp(gitrepo):
    gate = _quick_gate()
    fp = _fp(gitrepo, gate)
    cache.mark_result(gitrepo, gate, fp, True, T0)
    cache.resolve_reuse(gitrepo, gate, CHANGED, T0 + 60)
    entry = next(iter(cache.load_cache(gitrepo).values()))
    assert entry["ran_at"] == T0


def test_ttl_expiry_forces_rerun(gitrepo):
    gate = _quick_gate()
    fp = _fp(gitrepo, gate)
    cache.mark_result(gitrepo, gate, fp, True, T0)
    reuse, _, reason = cache.resolve_reuse(gitrepo, gate, CHANGED, T0 + TTL + 1)
    assert reuse is False
    assert "过期" in reason


def test_ttl_lower_boundary_still_reuses(gitrepo):
    # 下边界与过期侧成对: TTL 被改小或比较符写成 >= 时, 这条会红。
    gate = _quick_gate()
    fp = _fp(gitrepo, gate)
    cache.mark_result(gitrepo, gate, fp, True, T0)
    reuse, _, reason = cache.resolve_reuse(gitrepo, gate, CHANGED, T0 + TTL - 60)
    assert reuse is True
    assert "闸门复用" in reason


def test_red_result_clears_cache(gitrepo):
    gate = _quick_gate()
    fp = _fp(gitrepo, gate)
    cache.mark_result(gitrepo, gate, fp, True, T0)
    assert cache.load_cache(gitrepo)
    cache.mark_result(gitrepo, gate, fp, False, T0 + 10)
    assert cache.load_cache(gitrepo) == {}
    reuse, _, _ = cache.resolve_reuse(gitrepo, gate, CHANGED, T0 + 20)
    assert reuse is False


def test_force_disables_reuse(gitrepo):
    gate = _quick_gate()
    fp = _fp(gitrepo, gate)
    cache.mark_result(gitrepo, gate, fp, True, T0)
    reuse, entry, reason = cache.resolve_reuse(gitrepo, gate, CHANGED, T0 + 10, force=True)
    assert reuse is False
    assert entry is None
    assert "--no-gate-reuse" in reason


def test_doc_only_change_keeps_quick_fingerprint(gitrepo):
    before = _fp(gitrepo)
    _write(gitrepo, "README.md", "doc line\nappend only\n")
    _commit_all(gitrepo, "docs")
    after = _fp(gitrepo, changed=["README.md"])
    assert after == before


def test_source_change_changes_quick_fingerprint(gitrepo):
    before = _fp(gitrepo)
    _write(gitrepo, "src/a.py", "print('a changed')\n")
    _commit_all(gitrepo, "src")
    assert _fp(gitrepo) != before


def test_git_mv_changes_fingerprint(gitrepo):
    before = _fp(gitrepo)
    _git_mv(gitrepo, "src/a.py", "src/b.py")
    assert _fp(gitrepo) != before


def test_new_file_changes_fingerprint(gitrepo):
    before = _fp(gitrepo)
    _write(gitrepo, "src/new.py", "print('new')\n")  # 未跟踪, 走 ls-files --others
    assert _fp(gitrepo) != before


def test_deleted_file_changes_fingerprint(gitrepo):
    before = _fp(gitrepo)
    _git_rm(gitrepo, "src/a.py")
    assert _fp(gitrepo) != before


def test_version_env_change_invalidates_old_credential(gitrepo, monkeypatch):
    # F3: version / env 是共享输入。fixture 把它们钉成常量, 这里中途改值,
    # 断言指纹变化且旧绿凭据不再复用 —— 从 blob 删 version=/env= 必被此用例抓到。
    gate = _quick_gate()
    fp = _fp(gitrepo, gate)
    cache.mark_result(gitrepo, gate, fp, True, T0)
    assert cache.resolve_reuse(gitrepo, gate, CHANGED, T0 + 60)[0] is True

    monkeypatch.setattr(cache, "_version_snapshot", lambda: "python=changed|pytest=changed")
    assert _fp(gitrepo, gate) != fp
    reuse, _entry, reason = cache.resolve_reuse(gitrepo, gate, CHANGED, T0 + 60)
    assert reuse is False and "指纹不同" in reason

    # env 半边: 版本复原, 只改 CI, 旧凭据同样失效。
    monkeypatch.setattr(cache, "_version_snapshot", lambda: "python=fixed|pytest=fixed")
    monkeypatch.setenv("CI", "1")
    assert _fp(gitrepo, gate) != fp
    reuse2, _entry2, reason2 = cache.resolve_reuse(gitrepo, gate, CHANGED, T0 + 60)
    assert reuse2 is False and "指纹不同" in reason2


def test_gate_config_change_invalidates_all(gitrepo):
    before = _fp(gitrepo)
    _write(gitrepo, ".my-commit-flow.toml", "[[gates]]\nmatch = [\"src/**\"]\n")
    assert _fp(gitrepo) != before


def test_engine_script_change_invalidates_all(gitrepo):
    before = _fp(gitrepo)
    _write(gitrepo, ".commands/my-commit-flow/gate.py", "# gate engine changed\n")
    assert _fp(gitrepo) != before


def test_changed_placeholder_gate_not_reusable(gitrepo):
    gate = {
        "match": ["**/*"],
        "run": ["python run.py run test.ascii -- <changed:**/*>"],
        "note": "ascii",
    }
    assert cache.gate_fingerprint(gitrepo, gate, CHANGED) is None
    reuse, entry, reason = cache.resolve_reuse(gitrepo, gate, CHANGED, T0)
    assert reuse is False
    assert entry is None
    assert "不可判定" in reason


def test_empty_match_sentinel_gate_not_reusable(gitrepo):
    # F1: match 含空串哨兵的闸门按设计每次提交都命中, 结果依赖 git 历史/远端,
    # 指纹必须不可判定 —— 否则 HEAD 前进后仍复用旧绿凭据, 静默跳过本该真跑的评审留痕。
    gate = {"match": [""], "run": ["python run.py run review.trace"], "note": "review-trace"}
    assert cache.gate_fingerprint(gitrepo, gate, CHANGED) is None
    reuse, entry, reason = cache.resolve_reuse(gitrepo, gate, CHANGED, T0)
    assert reuse is False
    assert entry is None
    assert "不可判定" in reason


def test_corrupt_cache_fails_closed(gitrepo):
    gate = _quick_gate()
    fp = _fp(gitrepo, gate)
    cache.mark_result(gitrepo, gate, fp, True, T0)
    _write(gitrepo, ".git/gate-reuse-cache.json", "{not valid json")
    assert cache.load_cache(gitrepo) == {}
    reuse, _, _ = cache.resolve_reuse(gitrepo, gate, CHANGED, T0 + 10)
    assert reuse is False


def test_unreadable_input_fails_closed(gitrepo, monkeypatch):
    def _broken_git(*args, **kwargs):
        return None

    monkeypatch.setattr(cache, "_git_capture", _broken_git)
    assert cache.gate_fingerprint(gitrepo, _quick_gate(), CHANGED) is None
    reuse, entry, reason = cache.resolve_reuse(gitrepo, _quick_gate(), CHANGED, T0)
    assert reuse is False
    assert entry is None
    assert "不可判定" in reason


def test_cache_roundtrip(gitrepo):
    gate_a = _quick_gate()
    gate_b = {
        "match": ["src/*"],
        "run": ["uv run pytest tests/unit -q"],
        "note": "other",
    }
    entry_a = {"fingerprint": "a" * 64, "ran_at": T0, "result": "green"}
    entry_b = {"fingerprint": "b" * 64, "ran_at": T0 + 1, "result": "green"}
    saved = {
        cache._gate_key(gate_a): entry_a,
        cache._gate_key(gate_b): entry_b,
    }
    cache.save_cache(gitrepo, saved)
    assert cache.load_cache(gitrepo) == saved


class _RunnerSpy:
    """run_gates 替身: 记下真正送进引擎的闸门与 ctx, 返回预置结果。"""

    def __init__(self, failures=(), manual=(), ran=0):
        self.failures = list(failures)
        self.manual = list(manual)
        self.ran = ran
        self.calls: list[tuple[list, dict]] = []

    def __call__(self, hits, ctx):
        self.calls.append((list(hits), dict(ctx)))
        return list(self.failures), list(self.manual), self.ran


def test_reuse_wrapper_mixed_batch(gitrepo):
    """一复用一真跑: 复用条目不进 failures / ran 只认真跑的 / 红凭据被清、绿凭据保留。"""
    gate_a = _quick_gate()  # match src/* + tests/*
    gate_b = {"match": ["README.md"], "run": ["echo b"], "auto": True, "note": "doc"}  # match 文档面
    changed = CHANGED  # 两闸门都命中各自面
    fp_a = _fp(gitrepo, gate_a)
    assert fp_a is not None
    stamp = time.time()  # 包装函数用真实 now 判 TTL, 凭据必须按同一时基写入
    cache.mark_result(gitrepo, gate_a, fp_a, True, stamp)

    fail_b = ("doc", "echo b", 1, 0.3, "boom-b")
    spy = _RunnerSpy(failures=[fail_b], ran=1)
    failures, manual, ran, reuse_lines = reuse.run_gates_with_reuse(
        [gate_a, gate_b],
        {"root": gitrepo, "changed": changed},
        force=False,
        runner=spy,
    )

    assert [g["note"] for g in spy.calls[0][0]] == ["doc"]  # 只有 gate_b 真跑
    assert spy.calls[0][1]["changed"] == changed
    assert failures == [fail_b] and manual == [] and ran == 1  # 复用不进 failures, ran 只认真跑的
    assert len(reuse_lines) == 1 and "quick" in reuse_lines[0] and fp_a[:8] in reuse_lines[0]
    stored = cache.load_cache(gitrepo)
    assert stored[cache._gate_key(gate_a)]["ran_at"] == stamp  # 复用不刷新时间戳
    assert cache._gate_key(gate_b) not in stored  # 真跑红 → 清凭据


def test_reuse_wrapper_fail_closed(gitrepo, monkeypatch):
    """resolve_reuse 异常 / 返回 False → 闸门真跑, 绝不因缓存异常跳过闸门。"""
    gate = _quick_gate()
    ctx = {"root": gitrepo, "changed": CHANGED}
    fp = _fp(gitrepo, gate)
    assert fp is not None

    def _raise(*args, **kwargs):
        raise RuntimeError("cache exploded")

    monkeypatch.setattr(cache, "resolve_reuse", _raise)
    spy = _RunnerSpy(ran=1)
    failures, _manual, ran, reuse_lines = reuse.run_gates_with_reuse(
        [gate], ctx, force=False, runner=spy
    )
    assert failures == [] and ran == 1 and reuse_lines == []
    assert spy.calls and [g["note"] for g in spy.calls[0][0]] == ["quick"]

    monkeypatch.setattr(cache, "resolve_reuse", lambda *a, **k: (False, None, "判定为假"))
    spy2 = _RunnerSpy(ran=1)
    failures2, _manual2, ran2, reuse_lines2 = reuse.run_gates_with_reuse(
        [gate], ctx, force=False, runner=spy2
    )
    assert failures2 == [] and ran2 == 1 and reuse_lines2 == []
    assert spy2.calls and [g["note"] for g in spy2.calls[0][0]] == ["quick"]


def test_reuse_wrapper_fingerprint_after_mutation(gitrepo, monkeypatch):
    """issue 26-12-21-0427: 凭据指纹必须在真跑之后算 —— 会改文件的闸门改完树后, 记下的凭据
    对应格式化后的树; 若沿用跑前指纹, 下次同树也复用不了, test.full 白跑约 190 秒。
    这里用 runner 替身模拟「dev.fmt 在池里改了 src/a.py」, 验凭据落的是改后树。"""
    gate = _quick_gate()

    class _MutatingRunner:
        def __init__(self):
            self.calls = 0

        def __call__(self, hits, ctx):
            self.calls += 1
            _write(gitrepo, "src/a.py", "print('a formatted')\n")  # 模拟格式化改写工作区
            return [], [], len(hits)

    stamp = time.time()
    monkeypatch.setattr(reuse.time, "time", lambda: stamp)  # 包装函数内部取同一时基
    failures, _manual, ran, reuse_lines = reuse.run_gates_with_reuse(
        [gate], {"root": gitrepo, "changed": CHANGED}, force=False, runner=_MutatingRunner()
    )
    assert failures == [] and ran == 1 and reuse_lines == []

    stored = cache.load_cache(gitrepo)
    entry = stored[cache._gate_key(gate)]
    post_fp = _fp(gitrepo, gate)  # 改后树的指纹
    assert entry["fingerprint"] == post_fp  # 记的是格式化后的树
    assert entry["ran_at"] == stamp  # 时基一致性不变

    # 下次提交: 树没再变(已是格式化后) -> 应能复用; 旧实现记跑前指纹则这里判假。
    hit, _, reason = cache.resolve_reuse(gitrepo, gate, CHANGED, stamp + 60)
    assert hit is True and "闸门复用" in reason

