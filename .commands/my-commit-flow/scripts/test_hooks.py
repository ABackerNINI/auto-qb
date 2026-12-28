"""同步钩子声明化守阵(计划 26-12-28-0236 2b / F-17 / R-6)。

用真 git 临时仓 + 合成包配置(不碰本仓真实状态), 覆盖行为级判据:
  1. 没配钩子的空项目里 my-commit-flow.sync 正常(缺省无钩子);
  2. 钩子脚本被本次同步改动 → 跳过并打印跳过提示, 不执行旧脚本(F-17 指纹守卫);
  3. 钩子返回非零 / 超时 → 同步出红结论行且钩子输出可见(不吞, F-17 / F16 守卫);
  4. _hook_when / _expand_hook_cmd 表驱动与 <python> 三处同口径转义(F6 / F16)。

## 测试计划
- test_sync_without_hooks_is_clean               空项目无 [[hooks]]: 单行「已同步 <hash>」, rc=0
- test_hook_script_changed_by_sync_is_skipped    钩子脚本被本次同步改动: 不执行并打印跳过提示
- test_hook_failure_prints_red_line_and_output   钩子非零: 红结论行 + 输出可见, rc=1
- test_hook_when_table                           _hook_when 表驱动: always / git_config / path_exists / 未知
- test_expand_hook_cmd_table                     _expand_hook_cmd 表驱动: 五类占位符 / shlex 失败 /
                                                 <python> 按宿主 shell 转义(Windows 双引号 / POSIX shlex.quote)
- test_quote_python_three_way_parity             F-15 / F6: 闸门展开器与同步钩子 _quote_python 同口径
                                                 (Windows 双引号 / POSIX shlex.quote / 含双引号即拒 /
                                                  空格+元字符仅一层引号, 与 _config._quote 防重引号一致)
- test_post_non_silent_hook_failure_prints_red_line  post 阶段非 silent 钩子非零: 同步出红结论行且输出可见
- test_post_non_silent_hook_timeout_prints_red_line  post 阶段非 silent 钩子超时: 同步出红结论行不吞异常
- test_hook_cfg_fallback_to_own_package             F24: 无 pack 环境变量 / 无配置目录 / 空 hooks 配置均回落本包 4 条
                                                    [[hooks]], 显式含 hooks 时不回落
"""

from __future__ import annotations

import shlex
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

import sync as sync_mod  # noqa: E402
from _pipeline import run_capture  # noqa: E402

PY = sys.executable.replace("\\", "/")


def _git(cwd: Path, *args: str) -> str:
    proc = run_capture(["git", *args], cwd=cwd)
    assert proc.returncode == 0, f"git {' '.join(args)} 失败: {proc.stderr}"
    return proc.stdout.strip()


def _seed(tmp_path: Path, monkeypatch, config_body: str) -> SimpleNamespace:
    """bare 远端 + 工作仓 a(已推送 base); 合成包配置写在 tmp_path/pack 下。"""
    origin = tmp_path / "origin.git"
    _git(tmp_path, "init", "--bare", "-b", "develop", origin.name)
    a = tmp_path / "a"
    _git(tmp_path, "init", "-b", "develop", "a")
    _git(a, "config", "user.email", "t@t")
    _git(a, "config", "user.name", "t")
    (a / "base.txt").write_text("base\n", encoding="utf-8")
    _git(a, "add", "-A")
    _git(a, "commit", "-m", "base")
    _git(a, "remote", "add", "origin", str(origin))
    _git(a, "push", "-u", "origin", "develop")
    pack = tmp_path / "pack"
    pack.mkdir()
    (pack / ".my-commit-flow.toml").write_text(
        'confirmed = true\nred_lines = ["*config.yml*"]\n' + config_body,
        encoding="utf-8",
    )
    monkeypatch.setenv("COMMAND_FLOW_PACK_DIR", str(pack))
    monkeypatch.chdir(a)
    return SimpleNamespace(tmp=tmp_path, origin=origin, a=a, pack=pack)


def _push_remote_change(env: SimpleNamespace, name: str, content: str, msg: str) -> None:
    b = env.tmp / "b"
    if not b.exists():
        _git(env.tmp, "clone", "-b", "develop", env.origin.name, "b")
        _git(b, "config", "user.email", "t@t")
        _git(b, "config", "user.name", "t")
    target = b / name
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(content, encoding="utf-8")
    _git(b, "add", "-A")
    _git(b, "commit", "-m", msg)
    _git(b, "push", "origin", "develop")


def test_sync_without_hooks_is_clean(tmp_path: Path, monkeypatch, capsys) -> None:
    """缺省无钩子: 空项目里 sync 照常齐平返回, 输出契约逐字单行。"""
    _seed(tmp_path, monkeypatch, "")
    assert sync_mod.main([]) == 0
    out = capsys.readouterr().out
    assert out.startswith("已同步 ") and out.count("\n") == 1


def test_hook_script_changed_by_sync_is_skipped(tmp_path: Path, monkeypatch, capsys) -> None:
    """F-17: 钩子脚本被本次同步(fetch + 快进)改写 → 旧脚本不执行, 打印跳过提示。"""
    hook_v1 = (
        "import sys\n"
        "from pathlib import Path\n"
        "Path(sys.argv[1]).write_text('ran', encoding='utf-8')\n"
    )
    hook_v2 = hook_v1 + "# changed by upstream\n"
    env = _seed(
        tmp_path,
        monkeypatch,
        '[[hooks]]\n'
        'stage = "post"\n'
        'when = "always"\n'
        'note = "post_probe"\n'
        'script = "hooks/post_probe.py"\n'
        f'command = "{PY} <script> <root>/ran.marker"\n'
        'timeout = 60\n',
    )
    hook = env.a / "hooks" / "post_probe.py"
    hook.parent.mkdir(parents=True, exist_ok=True)
    hook.write_text(hook_v1, encoding="utf-8")
    _git(env.a, "add", "-A")
    _git(env.a, "commit", "-m", "add hook")
    _git(env.a, "push", "origin", "develop")
    _push_remote_change(env, "hooks/post_probe.py", hook_v2, "update hook upstream")

    ok, line = sync_mod.run_sync()
    out = capsys.readouterr().out
    assert ok and line.startswith("同步成功 "), line
    assert "跳过" in out and "post_probe" in out and "脚本被本次同步改动" in out, out
    assert not (env.a / "ran.marker").exists(), "旧版钩子脚本不得执行"


def test_hook_failure_prints_red_line_and_output(tmp_path: Path, monkeypatch, capsys) -> None:
    """F-17: 钩子非零退出 → 同步出红结论行, 钩子输出可见(不吞), rc=1。"""
    probe = tmp_path / "fail_probe.py"
    probe.write_text(
        "import sys\n"
        "print('HOOK-FAIL-STDOUT')\n"
        "print('HOOK-FAIL-STDERR', file=sys.stderr)\n"
        "raise SystemExit(3)\n",
        encoding="utf-8",
    )
    _seed(
        tmp_path,
        monkeypatch,
        '[[hooks]]\n'
        'stage = "pre"\n'
        'when = "always"\n'
        'note = "failing_probe"\n'
        f'command = "{PY} {probe.as_posix()}"\n'
        'timeout = 60\n',
    )
    assert sync_mod.main([]) == 1
    out = capsys.readouterr().out
    assert "同步失败" in out and "failing_probe" in out, out
    assert "HOOK-FAIL-STDOUT" in out, "失败钩子输出不得被吞"


def test_hook_when_table(tmp_path, monkeypatch):
    """F16: _hook_when 表驱动 —— always / git_config / path_exists / 未知条件。"""
    monkeypatch.setattr(sync_mod, "git", lambda *a, **k: "true\n" if a[-1] == "backup.bankPath" else "")
    (tmp_path / "marker.txt").write_text("ok", encoding="utf-8")
    cases = [
        ({}, True),
        ({"when": "always"}, True),
        ({"when": ""}, True),
        ({"when": "git_config:backup.bankPath"}, True),
        ({"when": "git_config:missing.key"}, False),
        ({"when": "path_exists:marker.txt"}, True),
        ({"when": "path_exists:absent.txt"}, False),
        ({"when": "bogus:condition"}, False),
    ]
    for hook, expected in cases:
        assert sync_mod._hook_when(hook, str(tmp_path)) is expected, hook


def test_expand_hook_cmd_table(tmp_path, monkeypatch):
    """F6/F16: _expand_hook_cmd 五类占位符 / shlex 失败 / <python> 按宿主 shell 转义。"""
    root = str(tmp_path).replace("\\", "/")
    monkeypatch.setattr(sync_mod, "find_skill_dir", lambda name, base: tmp_path / "skills" / name)
    cases = [
        ("<python> -c ok", "", None, [PY, "-c", "ok"]),
        ("<root>/x.py", "", None, [f"{root}/x.py"]),
        ("<script> <root>", "hooks/p.py", None, [f"{root}/hooks/p.py", root]),
        ("<skill-dir:demo>/p.py", "", None, [f"{(tmp_path / 'skills' / 'demo').as_posix()}/p.py"]),
        ("<python> <script> <backup-ok>", "hooks/p.py", True, [PY, f"{root}/hooks/p.py", "--backup-ok"]),
        ("<python> <script>", "hooks/p.py", None, [PY, f"{root}/hooks/p.py"]),
        ('<python> "unterminated', "", None, []),
    ]
    for cmd, script, backup_ok, expected in cases:
        assert sync_mod._expand_hook_cmd(cmd, root, script, backup_ok) == expected, cmd

    weird = "/opt/my py;echo pwned/$bin/python.exe"
    monkeypatch.setattr(sync_mod.sys, "executable", weird.replace("/", "\\") if sync_mod.os.name == "nt" else weird)
    want = f'"{weird}"' if sync_mod.os.name == "nt" else shlex.quote(weird)
    assert sync_mod._quote_python(weird) == want
    assert sync_mod._expand_hook_cmd("<python> -c ok", root) == [weird, "-c", "ok"]
    monkeypatch.setattr(sync_mod.sys, "executable", '/opt/p"y/python.exe')
    assert sync_mod._expand_hook_cmd("<python> -c ok", root) == []


def test_quote_python_three_way_parity(monkeypatch):
    """F-15: 闸门展开器 _pipeline._quote_python 与同步钩子 sync._quote_python 同口径。"""
    import subprocess
    from _pipeline import _quote_python as pipe_quote
    import _pipeline as pipeline_mod

    cases = [
        "/opt/bin/python.exe",
        "/opt/my py;echo pwned/$bin/python.exe",
        # F6: 空格+元字符已被 list2cmdline 加引号, 不得再补第二层双引号
        "/opt/my py&echo/bin/python.exe",
    ]
    for exe in cases:
        for host in ("nt", "posix"):
            monkeypatch.setattr(pipeline_mod.os, "name", host)
            monkeypatch.setattr(sync_mod.os, "name", host)
            if host == "posix":
                want = shlex.quote(exe)
            else:
                want = subprocess.list2cmdline([exe])
                if not (want.startswith('"') and want.endswith('"')) and any(ch in want for ch in "&|<>^"):
                    want = f'"{want}"'
            assert pipe_quote(exe) == want
            assert sync_mod._quote_python(exe) == want
    for fn in (pipe_quote, sync_mod._quote_python):
        for bad in ('/opt/p"y/python.exe', "/opt/p%y/python.exe", "/opt/p!y/python.exe"):
            with pytest.raises((ValueError, RuntimeError)):
                fn(bad)


def test_post_non_silent_hook_failure_prints_red_line(tmp_path, monkeypatch, capsys):
    """F16: post 阶段非 silent 钩子返回非零 → 同步出红结论行且钩子输出可见(端到端)。"""
    probe = tmp_path / "post_fail.py"
    probe.write_text("print('POST-FAIL-STDOUT')\nraise SystemExit(4)\n", encoding="utf-8")
    _seed(
        tmp_path,
        monkeypatch,
        '[[hooks]]\n'
        'stage = "post"\n'
        'when = "always"\n'
        'note = "post_failing"\n'
        f'command = "{PY} {probe.as_posix()}"\n'
        'timeout = 60\n',
    )
    assert sync_mod.main([]) == 1
    out = capsys.readouterr().out
    assert "同步失败" in out and "post_failing" in out and "POST-FAIL-STDOUT" in out and "返回 4" in out, out


def test_post_non_silent_hook_timeout_prints_red_line(tmp_path, monkeypatch, capsys):
    """F16: post 阶段非 silent 钩子超时 → 同步出红结论行, 不吞 TimeoutExpired(端到端)。"""
    probe = tmp_path / "post_sleep.py"
    probe.write_text("import time\ntime.sleep(3)\n", encoding="utf-8")
    _seed(
        tmp_path,
        monkeypatch,
        '[[hooks]]\n'
        'stage = "post"\n'
        'when = "always"\n'
        'note = "post_timeout"\n'
        f'command = "{PY} {probe.as_posix()}"\n'
        'timeout = 1\n',
    )
    assert sync_mod.main([]) == 1
    out = capsys.readouterr().out
    assert "同步失败" in out and "post_timeout" in out and "TimeoutExpired" in out, out


def test_hook_cfg_fallback_to_own_package(monkeypatch, tmp_path):
    """F24: _hook_cfg 兼容回落 —— 无 pack env / 无配置文件 / 空 hooks 均回落本包 4 条, 含 hooks 不回落。"""
    own = sync_mod.load_config(explicit=str(sync_mod.SCRIPTS_DIR.parent / sync_mod.CONFIG_NAME))[0]
    assert len(own["hooks"]) == 4

    monkeypatch.delenv("COMMAND_FLOW_PACK_DIR", raising=False)
    assert len(sync_mod._hook_cfg()["hooks"]) == 4

    monkeypatch.setenv("COMMAND_FLOW_PACK_DIR", str(tmp_path / "missing_pack"))
    assert len(sync_mod._hook_cfg()["hooks"]) == 4

    empty_pack = tmp_path / "empty_pack"
    empty_pack.mkdir()
    (empty_pack / sync_mod.CONFIG_NAME).write_text('confirmed = true\nred_lines = ["a"]\n', encoding="utf-8")
    monkeypatch.setenv("COMMAND_FLOW_PACK_DIR", str(empty_pack))
    assert len(sync_mod._hook_cfg()["hooks"]) == 4

    explicit = tmp_path / "explicit_pack"
    explicit.mkdir()
    (explicit / sync_mod.CONFIG_NAME).write_text(
        'confirmed = true\nred_lines = ["a"]\n[[hooks]]\nstage = "pre"\ncommand = "python -c ok"\n',
        encoding="utf-8",
    )
    monkeypatch.setenv("COMMAND_FLOW_PACK_DIR", str(explicit))
    hooks = sync_mod._hook_cfg()["hooks"]
    assert len(hooks) == 1 and hooks[0]["stage"] == "pre"
