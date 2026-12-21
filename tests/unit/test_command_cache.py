"""命令层凭据缓存守阵(scripts/command_cache.py)。

真 git 临时仓库测声明面指纹, 版本 / env 统一钉死; 覆盖身份隔离、复用 / 过期 / 红清 /
force、树变化(改 / 删 / 新增 / 改名)、声明面外的改动不换指纹、损坏缓存 fail-closed。

## 测试计划
- test_first_run_no_credential: 空缓存 -> resolve 不复用
- test_same_tree_reuses_and_reason_auditable: 真跑绿后同树复用, 原因含指纹摘要 / 真跑时刻
- test_reuse_does_not_refresh_timestamp: 复用不刷新 ran_at(TTL 从真跑算起)
- test_ttl_expiry_forces_rerun: 超过 TTL -> 不复用
- test_red_result_clears_credential: 跑红清本命令条目 -> 下次不复用
- test_force_skips_reuse: force=True -> 不复用
- test_command_id_isolated: 两条命令身份互串不到凭据
- test_source_change_changes_fingerprint: 声明面内改文件 -> 指纹变化
- test_new_and_deleted_file_change_fingerprint: 新增 / 删除声明面文件都换指纹
- test_outside_surface_change_keeps_fingerprint: 声明面外改动不换指纹
- test_extra_change_invalidates_old_credential: extra 变化 -> 旧凭据失效
- test_version_env_change_invalidates_old_credential: 版本 / env 变化 -> 旧凭据失效
- test_corrupt_cache_fails_closed: 缓存损坏 -> 当空, 不复用
- test_git_failure_fails_closed: git 不可用 -> 指纹 None -> 不复用
- test_mark_green_requires_matching_post_run_tree: 跑后树与判定时不同 -> 不写绿凭据
- test_cache_roundtrip: save/load 保持条目结构
- test_force_env_literal_pinned_across_packages: 调度层只透传同名旗标字面量
- test_my_commit_flow_has_no_cache_logic: my-commit-flow 包内不再残留集中缓存引用
"""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT / "scripts"))
import command_cache as cache  # noqa: E402

T0 = 1_700_000_000.0
SURFACE = ("src/*", "tests/*")
COMMAND = "test.full"
_BASE_FILES = {
    "pyproject.toml": "[project]\nname = \"cc-test\"\n",
    "src/a.py": "print('a')\n",
    "tests/test_a.py": "def test_a():\n    pass\n",
    "README.md": "doc\n",
}


def _git(cwd: Path, *args: str) -> str:
    proc = subprocess.run(
        ["git", *args],
        cwd=str(cwd),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=30,
    )
    assert proc.returncode == 0, f"git {' '.join(args)} 失败: {proc.stderr}"
    return proc.stdout.strip()


def _write(repo: Path, rel: str, content: str) -> None:
    path = repo / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")


@pytest.fixture()
def gitrepo(tmp_path, monkeypatch):
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "-b", "main")
    _git(repo, "config", "user.email", "t@t")
    _git(repo, "config", "user.name", "t")
    for rel, content in _BASE_FILES.items():
        _write(repo, rel, content)
    _git(repo, "add", "-A")
    _git(repo, "commit", "-m", "base")
    monkeypatch.setattr(cache, "_version_snapshot", lambda: "python=fixed|pytest=fixed")
    monkeypatch.setenv("TMPDIR", str(tmp_path))
    monkeypatch.setenv("_COV_MEASURING", "")
    monkeypatch.setenv("CI", "0")
    return repo


def _fp(repo: Path, *, command: str = COMMAND, extra: dict | None = None) -> str | None:
    return cache.fingerprint(repo, command_id=command, surface=SURFACE, extra=extra)


def _green(
    repo: Path, *, command: str = COMMAND, fp: str | None = None, extra: dict | None = None, now: float = T0
) -> str:
    fp = _fp(repo, command=command, extra=extra) if fp is None else fp
    assert fp is not None
    cache.mark(repo, command_id=command, fp=fp, ok=True, expected_fp=fp, now=now)
    return fp


def test_first_run_no_credential(gitrepo):
    ok, reason = cache.resolve(gitrepo, command_id=COMMAND, fp=_fp(gitrepo), now=T0)
    assert ok is False and "无凭据条目" in reason


def test_same_tree_reuses_and_reason_auditable(gitrepo):
    fp = _green(gitrepo)
    ok, reason = cache.resolve(gitrepo, command_id=COMMAND, fp=_fp(gitrepo), now=T0 + 60)
    assert ok is True
    assert fp[:8] in reason and "真跑于" in reason and COMMAND in reason


def test_reuse_does_not_refresh_timestamp(gitrepo):
    _green(gitrepo)
    before = cache.load_cache(gitrepo)[cache._key(COMMAND)]["ran_at"]
    cache.resolve(gitrepo, command_id=COMMAND, fp=_fp(gitrepo), now=T0 + 60)
    after = cache.load_cache(gitrepo)[cache._key(COMMAND)]["ran_at"]
    assert before == after == T0


def test_ttl_expiry_forces_rerun(gitrepo):
    _green(gitrepo)
    ok, reason = cache.resolve(gitrepo, command_id=COMMAND, fp=_fp(gitrepo), now=T0 + cache.TTL_SECONDS + 1)
    assert ok is False and "过期" in reason


def test_red_result_clears_credential(gitrepo):
    fp = _green(gitrepo)
    cache.mark(gitrepo, command_id=COMMAND, fp=fp, ok=False, expected_fp=fp, now=T0 + 10)
    assert cache._key(COMMAND) not in cache.load_cache(gitrepo)
    ok, _reason = cache.resolve(gitrepo, command_id=COMMAND, fp=_fp(gitrepo), now=T0 + 20)
    assert ok is False


def test_force_skips_reuse(gitrepo):
    _green(gitrepo)
    ok, reason = cache.resolve(gitrepo, command_id=COMMAND, fp=_fp(gitrepo), force=True, now=T0 + 60)
    assert ok is False and "强制真跑" in reason


def test_command_id_isolated(gitrepo):
    _green(gitrepo, command=COMMAND)
    ok, _reason = cache.resolve(gitrepo, command_id="test.one", fp=_fp(gitrepo, command="test.one"), now=T0 + 60)
    assert ok is False


def test_source_change_changes_fingerprint(gitrepo):
    before = _fp(gitrepo)
    _write(gitrepo, "src/a.py", "print('changed')\n")
    assert _fp(gitrepo) != before


def test_new_and_deleted_file_change_fingerprint(gitrepo):
    before = _fp(gitrepo)
    _write(gitrepo, "src/new.py", "print('new')\n")
    after_new = _fp(gitrepo)
    assert after_new != before
    (gitrepo / "src" / "new.py").unlink()
    assert _fp(gitrepo) == before
    (gitrepo / "src" / "a.py").unlink()
    assert _fp(gitrepo) != before


def test_outside_surface_change_keeps_fingerprint(gitrepo):
    before = _fp(gitrepo)
    _write(gitrepo, "README.md", "changed doc\n")
    assert _fp(gitrepo) == before


def test_extra_change_invalidates_old_credential(gitrepo):
    fp = _green(gitrepo, extra={"algo": "v1"})
    changed = _fp(gitrepo, extra={"algo": "v2"})
    assert changed != fp
    ok, _reason = cache.resolve(gitrepo, command_id=COMMAND, fp=changed, now=T0 + 60)
    assert ok is False


def test_version_env_change_invalidates_old_credential(gitrepo, monkeypatch):
    fp = _green(gitrepo)
    monkeypatch.setattr(cache, "_version_snapshot", lambda: "python=other|pytest=other")
    changed = _fp(gitrepo)
    assert changed != fp
    ok, _reason = cache.resolve(gitrepo, command_id=COMMAND, fp=changed, now=T0 + 60)
    assert ok is False


def test_corrupt_cache_fails_closed(gitrepo):
    fp = _green(gitrepo)
    path = gitrepo / cache.CACHE_REL
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("{ not json", encoding="utf-8")
    assert cache.load_cache(gitrepo) == {}
    ok, _reason = cache.resolve(gitrepo, command_id=COMMAND, fp=fp, now=T0 + 60)
    assert ok is False


def test_git_failure_fails_closed(gitrepo, monkeypatch):
    monkeypatch.setattr(cache, "_git_capture", lambda *_a, **_k: None)
    assert _fp(gitrepo) is None
    ok, reason = cache.resolve(gitrepo, command_id=COMMAND, fp=None, now=T0)
    assert ok is False and "不可判定" in reason


def test_mark_green_requires_matching_post_run_tree(gitrepo):
    expected = _fp(gitrepo)
    _write(gitrepo, "src/a.py", "print('mutated during run')\n")
    after = _fp(gitrepo)
    cache.mark(gitrepo, command_id=COMMAND, fp=after, ok=True, expected_fp=expected, now=T0)
    assert cache._key(COMMAND) not in cache.load_cache(gitrepo)


def test_cache_roundtrip(gitrepo):
    fp = _fp(gitrepo)
    cache.save_cache(gitrepo, {cache._key(COMMAND): {"fingerprint": fp, "ran_at": T0, "result": "green"}})
    entry = cache.load_cache(gitrepo)[cache._key(COMMAND)]
    assert entry == {"fingerprint": fp, "ran_at": T0, "result": "green"}


def test_force_env_literal_pinned_across_packages():
    my = REPO_ROOT / ".commands" / "my-commit-flow" / "scripts"
    for name in ("gate.py", "commit.py"):
        text = (my / name).read_text(encoding="utf-8")
        assert f'FORCE_ENV = "{cache.FORCE_ENV}"' in text, name


def test_my_commit_flow_has_no_cache_logic():
    my = REPO_ROOT / ".commands" / "my-commit-flow" / "scripts"
    for path in sorted(my.glob("*.py")):
        if path.name.startswith("test_"):
            continue
        text = path.read_text(encoding="utf-8")
        for needle in (
            "import _gate_cache", "import _gate_reuse", "from _gate_reuse", "run_gates_with_reuse", "gate_fingerprint"
        ):
            assert needle not in text, f"{path.name} 仍含集中缓存引用: {needle}"
