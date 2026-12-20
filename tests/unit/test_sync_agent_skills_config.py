"""test_sync_agent_skills_config 测试计划: sync 脚本配置化守卫 (计划 26-11-17-0010 S9)。

守什么: `scripts/sync_agent_skills.py` 的排除项/挂载目标外置在
`.agents/skills/.config/sync.toml`(点前缀目录防被 skill 遍历误收) 后, 三件事不能破:
本仓 sync 行为零变化(出厂配置 == 脚本内置默认)、配置可增删排除项/链接目标、
回落永不静默(缺失/形态不对必打提示, 坏 TOML fail-fast 不回落, D13/R-7)。

## 测试计划

- test_shipped_config_resolves_to_legacy_defaults: 出厂 sync.toml 解析结果 == 改前硬编码
  EXCLUDED/LINK_TARGETS(本仓行为零变化的机检锚)
- test_config_missing_falls_back_with_hint: 无配置 → 内置默认 + 一行回落提示(禁静默降级)
- test_config_can_add_and_remove_entries: 配置可增删排除项; link_targets 相对路径按仓库根
  解析、绝对路径原样采用
- test_explicit_empty_lists_are_legal: 显式空列表 = 合法配置(不排除/不挂载, 不提示不回落)
- test_malformed_sections_fall_back_with_hint: 值非数组/混型含非 str/节缺失 → 回落默认 + 提示
- test_bad_toml_fails_fast: 坏 TOML → TOMLDecodeError 裸抛(坏配置不是「缺失」)
- test_dot_prefixed_dirs_are_never_skills: `.config/` 等点前缀目录不进 skill 清单(D19 防误收)
- test_is_junction_detects_dangling_link: 悬空 junction 仍识别为链接、目标可读(旧实现 exists() 门把它当无链接, 重建时撞名失败)
- test_normalized_target_strips_windows_long_path_prefix: `\\?\\` 前缀/尾分隔/UNC 归一后与脚本目标可比(正确链接不误重建)
- test_normalized_target_accepts_forward_slash_long_path_prefix: MSYS Python 的 `//?/D:/` 正斜杠形态归一后与 `D:/` 相等(26 个正确链接不再被误判摘除, issue 26-12-21-0427)
- test_create_junction_passes_backslash_paths_to_mklink: Windows 分支把正斜杠路径转成反斜杠再交给 cmd, mklink 不再把 `/` 当开关
- test_main_keeps_old_junction_when_rebuild_fails: mklink 非零返回时旧联接仍在原位、rc 非零、输出报「旧链接保留」, 且无临时名残留
- test_main_restores_old_junction_when_final_rename_fails: 中途换名失败时旧联接从备份名还原回原位、无临时/备份残留(评审 F1 加固)
- test_main_heals_junction_pointing_to_another_clone: 复制 clone 后链接仍指向旧 clone → 自动摘掉重建, 技能内容来自新 clone
- test_main_keeps_junction_pointing_to_current_source: 指向本 clone 的正确链接不重建
- test_main_dry_run_reports_heal_without_changing_link: --dry-run 只报告待重建, 不动现有链接
- test_main_heals_dangling_junction_from_deleted_old_clone: 旧源被删后的悬空占位经 main() 端到端自愈(坑档原始失败态)
- test_main_removes_stale_junction_by_default: 源目录已无对应 skill 的链接默认清理, 无需 --prune, 有效链接不受影响
- test_main_keeps_real_dir_not_in_source: 挂载目录里的同名真实目录不是脚本产物, 一律保留
- test_main_dry_run_keeps_stale_junction: --dry-run 对失效链接只报告, 不实际删除
- test_main_keeps_user_junction_pointing_elsewhere: 用户自建指向别处的 junction 不误删(评审 F1 加固)
"""

from __future__ import annotations

import importlib.util
import ntpath
import os
import shutil
import sys
import tomllib
from pathlib import Path
from types import SimpleNamespace

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
SYNC_SCRIPT = REPO_ROOT / "scripts" / "sync_agent_skills.py"
SHIPPED_CONFIG = REPO_ROOT / ".agents" / "skills" / ".config" / "sync.toml"

# 改前硬编码值 (2026-11-17 S9 收编进 sync.toml 之前) —— 行为零变化的对照锚。
LEGACY_EXCLUDED = {"autoclaw-design-capability"}
LEGACY_TARGETS = [REPO_ROOT / ".codebuddy" / "skills"]


def _load_module():
    spec = importlib.util.spec_from_file_location("sync_agent_skills", SYNC_SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture()
def sync(tmp_path, monkeypatch):
    """隔离态: SYNC_CONFIG/REPO_ROOT 指到 tmp_path, 不碰真实仓库文件。"""
    module = _load_module()
    monkeypatch.setattr(module, "SYNC_CONFIG", tmp_path / "sync.toml")
    monkeypatch.setattr(module, "REPO_ROOT", tmp_path)
    return module


def _write(path: Path, body: str) -> None:
    path.write_text(body, encoding="utf-8")


def test_shipped_config_resolves_to_legacy_defaults():
    """出厂 sync.toml 的解析结果必须与改前硬编码值逐项相等(行为零变化锚)。"""
    module = _load_module()
    excluded, targets, hints = module.resolve_sync_config()
    assert not hints  # 出厂配置齐备, 不该有任何回落提示
    assert excluded == LEGACY_EXCLUDED
    assert targets == LEGACY_TARGETS
    # 点前缀防误收的另一半: 出厂配置就住在 .config/ 下, 文件必须真实存在(防被挪走后静默回落)
    assert SHIPPED_CONFIG.is_file()


def test_config_missing_falls_back_with_hint(sync):
    assert not sync.SYNC_CONFIG.exists()
    excluded, targets, hints = sync.resolve_sync_config()
    assert excluded == set(sync.DEFAULT_EXCLUDED)
    assert targets == [sync.REPO_ROOT / p for p in sync.DEFAULT_LINK_TARGETS]
    assert len(hints) == 1 and "回落内置默认" in hints[0]


def test_config_can_add_and_remove_entries(sync):
    _write(
        sync.SYNC_CONFIG, '\n[exclude]\nnames = ["code-review", "autoclaw-design-capability"]\n\n'
        '[link_targets]\npaths = [".zcode/skills", "/abs/nowhere/skills"]\n'
    )
    excluded, targets, hints = sync.resolve_sync_config()
    assert not hints
    assert excluded == {"code-review", "autoclaw-design-capability"}  # 增删后按配置生效
    assert targets == [sync.REPO_ROOT / ".zcode" / "skills", Path("/abs/nowhere/skills")]


def test_explicit_empty_lists_are_legal(sync):
    _write(sync.SYNC_CONFIG, "[exclude]\nnames = []\n\n[link_targets]\npaths = []\n")
    excluded, targets, hints = sync.resolve_sync_config()
    assert excluded == set() and targets == [] and not hints  # 合法配置, 不回落不提示


@pytest.mark.parametrize(
    "body",
    [
        '[exclude]\nnames = "oops"\n',  # 值非数组
        '[exclude]\nnames = ["x", 2]\n',  # 混型含非 str
        "[exclude]\nwrong_key = []\n",  # 键缺失
        "[other]\nnames = []\n",  # 节缺失
        "[link_targets]\npaths = [1]\n[exclude]\n",  # link_targets 面混型, exclude 节缺失
    ]
)
def test_malformed_sections_fall_back_with_hint(sync, body):
    _write(sync.SYNC_CONFIG, body)
    excluded, targets, hints = sync.resolve_sync_config()
    assert excluded == set(sync.DEFAULT_EXCLUDED)
    assert targets == [sync.REPO_ROOT / p for p in sync.DEFAULT_LINK_TARGETS]
    assert hints and all("回落" in h for h in hints)


def test_bad_toml_fails_fast(sync):
    _write(sync.SYNC_CONFIG, "[exclude\nnames = [bad")
    with pytest.raises(tomllib.TOMLDecodeError):
        sync.resolve_sync_config()


def test_dot_prefixed_dirs_are_never_skills():
    """`.config/` 等点前缀目录不进 skill 清单 —— 防配置面被当成 skill 遍历/链接 (D19)。"""
    module = _load_module()
    names = module.list_source_skills(set())
    assert names and all(not name.startswith(".") for name in names)
    assert ".config" not in names


@pytest.fixture()
def sync_clone(tmp_path, monkeypatch):
    """隔离的伪 clone: 一个 skill + 挂载目录 + sync.toml, 模块全局全指过去。"""
    module = _load_module()
    clone = tmp_path / "clone"
    skills = clone / ".agents" / "skills"
    source = skills / "demo"
    source.mkdir(parents=True)
    (source / "SKILL.md").write_text("NEW", encoding="utf-8")
    config_dir = skills / ".config"
    config_dir.mkdir(parents=True)
    config = config_dir / "sync.toml"
    config.write_text(
        '[exclude]\nnames = []\n\n[link_targets]\npaths = [".codebuddy/skills"]\n',
        encoding="utf-8",
    )
    root = clone / ".codebuddy" / "skills"
    root.mkdir(parents=True)
    monkeypatch.setattr(module, "REPO_ROOT", clone)
    monkeypatch.setattr(module, "SKILL_SOURCE", skills)
    monkeypatch.setattr(module, "SYNC_CONFIG", config)
    return module, clone, source, root, root / "demo"


def _other_source(tmp_path) -> Path:
    """模拟复制前那个 clone 的 skill 源目录 (内容标记 OLD, 用于验证自愈前后差异)。"""
    other = tmp_path / "other_clone" / ".agents" / "skills" / "demo"
    other.mkdir(parents=True)
    (other / "SKILL.md").write_text("OLD", encoding="utf-8")
    return other


def test_is_junction_detects_dangling_link(tmp_path):
    """目标被删后 junction 悬空: exists() 为 False, 但仍是链接且目标可读。"""
    module = _load_module()
    source = tmp_path / "src"
    source.mkdir()
    (source / "SKILL.md").write_text("x", encoding="utf-8")
    link = tmp_path / "link"
    assert module.create_junction(link, source)
    assert module.is_junction(link)
    assert module.junction_matches(link, source)
    shutil.rmtree(source)
    assert not source.exists()
    assert not link.exists()  # 悬空: 旧实现在此把 link 当「没有链接」
    assert module.is_junction(link)
    assert module.junction_target(link) is not None
    # 路径比较不受目标是否存在影响 —— 指向「当前源路径」的悬空链接仍算匹配;
    # 该情形由源目录消失后的 stale 分支(--prune)处理, 不是本测试的失败点。
    assert module.junction_matches(link, source)


def test_normalized_target_strips_windows_long_path_prefix():
    """`\\?\\` 前缀 / 尾分隔 / UNC 归一后须与脚本算出的目标可比。"""
    module = _load_module()
    raw = "\\\\?\\C:\\Repo\\.agents\\skills\\demo\\"
    plain = "C:\\Repo\\.agents\\skills\\demo"
    assert module._normalized_target(raw) == ntpath.normcase(ntpath.normpath(plain))
    unc = "\\\\?\\UNC\\host\\share\\skills\\"
    assert module._normalized_target(unc) == ntpath.normcase(ntpath.normpath("\\\\host\\share\\skills"))


def test_normalized_target_accepts_forward_slash_long_path_prefix():
    """MSYS Python 的 `//?/D:/...` 与 `D:/...` 必须归一到同一目标 (含 UNC 形态)。"""
    module = _load_module()
    raw = "//?/D:/Repo/.agents/skills/demo/"
    plain = "D:/Repo/.agents/skills/demo"
    expected = ntpath.normcase(ntpath.normpath(plain))
    assert module._normalized_target(raw) == expected
    assert module._normalized_target(plain) == expected
    # 正斜杠 UNC 与反斜杠 UNC 走同一条还原路径, 不能一个剥前缀一个不剥。
    assert module._normalized_target("//?/UNC/host/share/skills/"
                                    ) == module._normalized_target("\\\\?\\UNC\\host\\share\\skills")


def test_create_junction_passes_backslash_paths_to_mklink(monkeypatch):
    """Windows 分支把正斜杠路径转成反斜杠再交给 cmd, `/x` 不再被当成开关。"""
    module = _load_module()
    captured = []

    class _FakePath:
        """只提供 create_junction 真正用到的 parent.mkdir / str, 不碰真实文件系统。"""
        def __init__(self, text: str):
            self.text = text
            self.parent = self

        def mkdir(self, **_kwargs):
            pass

        def __str__(self):
            return self.text

    monkeypatch.setattr(module, "sys", SimpleNamespace(platform="win32", stderr=sys.stderr))
    monkeypatch.setattr(
        module,
        "_run",
        lambda cmd: (captured.append(cmd), SimpleNamespace(returncode=0, stderr="", stdout=""))[1],
    )
    assert module.create_junction(_FakePath("D:/tmp/link"), _FakePath("D:/tmp/target"))
    assert captured == [["cmd", "/c", "mklink", "/J", "D:\\tmp\\link", "D:\\tmp\\target"]]


def test_main_keeps_old_junction_when_rebuild_fails(sync_clone, tmp_path, monkeypatch, capsys):
    """mklink 非零返回时旧联接留在原位、rc 非零、输出报错, 不留临时名 (issue 26-12-21-0427)。"""
    module, _clone, _source, root, link = sync_clone
    other = _other_source(tmp_path)
    assert module.create_junction(link, other)
    monkeypatch.setattr(module, "create_junction", lambda *_args, **_kwargs: False)
    monkeypatch.setattr(sys, "argv", ["sync_agent_skills.py"])
    assert module.main() == 1
    out = capsys.readouterr().out
    assert "重建失败, 旧链接保留" in out
    assert module.is_junction(link) and module.junction_matches(link, other)
    assert (link / "SKILL.md").read_text(encoding="utf-8") == "OLD"
    assert not [p for p in root.iterdir() if p.name.startswith(module.TEMP_LINK_PREFIX)]


def test_main_restores_old_junction_when_final_rename_fails(sync_clone, tmp_path, monkeypatch, capsys):
    """tmp→正式名换名失败时, 旧联接必须从备份名还原回原位 (评审 F1 加固)。"""
    module, _clone, _source, root, link = sync_clone
    other = _other_source(tmp_path)
    assert module.create_junction(link, other)
    real_rename = os.rename

    def _failing_rename(src, dst, *args, **kwargs):
        name = os.path.basename(str(src))
        if name.startswith(module.TEMP_LINK_PREFIX) and "-new-" in name:
            raise OSError("模拟 tmp -> link 换名失败")
        return real_rename(src, dst, *args, **kwargs)

    monkeypatch.setattr(module.os, "rename", _failing_rename)
    monkeypatch.setattr(sys, "argv", ["sync_agent_skills.py"])
    assert module.main() == 1
    assert "重建失败, 旧链接保留" in capsys.readouterr().out
    assert module.is_junction(link) and module.junction_matches(link, other)
    assert (link / "SKILL.md").read_text(encoding="utf-8") == "OLD"
    assert not [p for p in root.iterdir() if p.name.startswith(module.TEMP_LINK_PREFIX)]


def test_main_heals_junction_pointing_to_another_clone(sync_clone, tmp_path, monkeypatch, capsys):
    """复制 clone 后链接仍指向旧 clone: 自动摘掉重建, 技能内容来自新 clone。"""
    module, _clone, source, _root, link = sync_clone
    assert module.create_junction(link, _other_source(tmp_path))
    assert (link / "SKILL.md").read_text(encoding="utf-8") == "OLD"
    monkeypatch.setattr(sys, "argv", ["sync_agent_skills.py"])
    assert module.main() == 0
    assert "已重建" in capsys.readouterr().out
    assert module.junction_matches(link, source)
    assert (link / "SKILL.md").read_text(encoding="utf-8") == "NEW"


def test_main_keeps_junction_pointing_to_current_source(sync_clone, monkeypatch, capsys):
    """指向本 clone 的正确链接不重建 (归一消除 `\\?\\` 前缀造成的假失效)。"""
    module, _clone, source, _root, link = sync_clone
    assert module.create_junction(link, source)
    monkeypatch.setattr(sys, "argv", ["sync_agent_skills.py"])
    assert module.main() == 0
    out = capsys.readouterr().out
    assert "链接已存在" in out and "已重建" not in out
    assert module.junction_matches(link, source)


def test_main_dry_run_reports_heal_without_changing_link(sync_clone, tmp_path, monkeypatch, capsys):
    """--dry-run 只报「待重建」, 不动现有链接。"""
    module, _clone, source, _root, link = sync_clone
    other = _other_source(tmp_path)
    assert module.create_junction(link, other)
    monkeypatch.setattr(sys, "argv", ["sync_agent_skills.py", "--dry-run"])
    assert module.main() == 0
    assert "待重建" in capsys.readouterr().out
    assert module.junction_matches(link, other)
    assert not module.junction_matches(link, source)


def test_main_heals_dangling_junction_from_deleted_old_clone(sync_clone, tmp_path, monkeypatch, capsys):
    """坑档原始失败态: 旧源被删后链接悬空占位, main() 端到端摘掉重建到当前源。"""
    module, _clone, source, _root, link = sync_clone
    other = _other_source(tmp_path)
    assert module.create_junction(link, other)
    assert module.is_junction(link)  # 建出来先是有效链接
    shutil.rmtree(tmp_path / "other_clone")  # 删掉整个旧 clone -> link 悬空但目录项仍占位
    assert not link.exists() and module.is_junction(link)
    monkeypatch.setattr(sys, "argv", ["sync_agent_skills.py"])
    assert module.main() == 0
    assert "已重建" in capsys.readouterr().out
    assert module.junction_matches(link, source)
    assert (link / "SKILL.md").read_text(encoding="utf-8") == "NEW"


def test_main_removes_stale_junction_by_default(sync_clone, monkeypatch, capsys):
    """源目录已无对应 skill 的链接默认清理(无需 --prune), 与源目录保持同步。"""
    module, clone, source, root, link = sync_clone
    assert module.create_junction(link, source)  # demo 是当前源里的有效链接
    # ghost 的源已被删除: 链接仍指向 <SKILL_SOURCE>/ghost —— 本脚本产物的判据。
    ghost = root / "ghost"
    assert module.create_junction(ghost, clone / ".agents" / "skills" / "ghost")
    assert module.is_junction(ghost) and not ghost.exists()  # 悬空占位
    monkeypatch.setattr(sys, "argv", ["sync_agent_skills.py"])
    assert module.main() == 0
    out = capsys.readouterr().out
    assert "源目录已无" in out and "已清理" in out
    assert not os.path.lexists(ghost)  # 链接本身消失
    assert module.is_junction(link) and (link / "SKILL.md").read_text(encoding="utf-8") == "NEW"


def test_main_keeps_real_dir_not_in_source(sync_clone, monkeypatch):
    """挂载目录里的真实目录不是脚本产物, 即使源目录无同名 skill 也保留。"""
    module, _clone, _source, root, _link = sync_clone
    manual = root / "manual-notes"
    manual.mkdir()
    (manual / "keep.txt").write_text("keep", encoding="utf-8")
    monkeypatch.setattr(sys, "argv", ["sync_agent_skills.py"])
    assert module.main() == 0
    assert manual.is_dir() and (manual / "keep.txt").read_text(encoding="utf-8") == "keep"


def test_main_keeps_user_junction_pointing_elsewhere(sync_clone, tmp_path, monkeypatch, capsys):
    """用户自建、指向别处的同名 junction 不是本脚本产物, 一律保留。"""
    module, _clone, _source, root, _link = sync_clone
    user_src = tmp_path / "user_dir"
    user_src.mkdir()
    user_link = root / "user-link"
    assert module.create_junction(user_link, user_src)
    monkeypatch.setattr(sys, "argv", ["sync_agent_skills.py"])
    assert module.main() == 0
    assert "用户链接" in capsys.readouterr().out
    assert module.is_junction(user_link) and module.junction_matches(user_link, user_src)


def test_main_dry_run_keeps_stale_junction(sync_clone, monkeypatch, capsys):
    """--dry-run 对失效链接只报告, 不实际删除。"""
    module, clone, _source, root, _link = sync_clone
    ghost = root / "ghost"
    assert module.create_junction(ghost, clone / ".agents" / "skills" / "ghost")
    monkeypatch.setattr(sys, "argv", ["sync_agent_skills.py", "--dry-run"])
    assert module.main() == 0
    assert "待清理" in capsys.readouterr().out
    assert module.is_junction(ghost)
