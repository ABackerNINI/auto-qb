"""POSIX 元字符守卫的 Windows 等价覆盖 -- 引擎 check_command 与闸门 _unquoted_meta 双判据红绿对账。

计划 26-12-28-0236 波次 3 评审遗留: `$ ; ( )` 反引号等 POSIX 专属元字符在
`_config.check_command`(引擎) 与 `_pipeline._unquoted_meta`(闸门) 两处, 旧用例在 Windows
上靠 pytest.skip 退出覆盖。两处判据只由 `os.name != "nt"` 切换, 不调用真实 POSIX shell,
故在 Windows 实机把 `os.name` 等价切换后即可逐字符表驱动做红绿双验, 并对两处口径逐条对账;
若宿主仍有 `sh`(Windows Git Bash), 另跑真实 shell 的 argv 原样到达子用例。

## 测试计划
- test_posix_guard_criterion_table_parity       逐字符判据表: $ ; ( ) ` 六形态在两处守卫红绿同口径(Windows 不 skip)
- test_posix_guard_red_green_stripped_criterion 红绿双验: 摘除 POSIX 判据的对照守卫放行全部红例, 两处真守卫判红
- test_posix_guard_quote_forms_and_three_part   单/双引号、shlex.quote 三段式、双引号包单引号串 STOP 与 nt/posix 判据切换
- test_posix_guard_python_placeholder_vs_argv_literal  <python> 配置占位符按宿主 shell 引用, argv 字面量不展开不 STOP
- test_posix_guard_real_sh_when_available       Windows 可调用 sh 时补实机子用例: shlex.quote 串 argv 原样到达
"""

from __future__ import annotations

import importlib.util
import json
import os
import shlex
import shutil
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import _config as C  # noqa: E402

_HERE = Path(__file__).resolve()
_REPO_ROOT = _HERE.parents[4]
_POSIX_META = ("$", ";", "(", ")", "`")


def _gate_module(monkeypatch):
    """只读加载闸门 _pipeline.py, 用完还原 sys.path 与临时导入的模块, 不碰任何生产文件。

    单拷环境若没有闸门包, 返回 None —— 引擎侧判据照常逐字符红绿, 不因跨包缺件报错。
    """
    path = _REPO_ROOT / ".commands" / "my-commit-flow" / "scripts" / "_pipeline.py"
    if not path.is_file():
        return None
    before = set(sys.modules)
    monkeypatch.setattr(sys, "path", list(sys.path))
    spec = importlib.util.spec_from_file_location("_gate_posix_guard_probe", path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    try:
        spec.loader.exec_module(mod)
    finally:
        for name in set(sys.modules) - before:
            sys.modules.pop(name, None)
    return mod


def _cases():
    """逐字符判据表: (标签, 命令串, 期望的首个未引用元字符或 None)。"""
    for ch in _POSIX_META:
        payload = "a" + ch + "b"
        quoted = shlex.quote(payload)
        yield (f"{ch}/bare", f"python p.py a{ch}b", ch)
        yield (f"{ch}/single", f"python p.py '{payload}'", None)
        yield (f'{ch}/double', f'python p.py "a{ch}b"', ch if ch in "$`" else None)
        yield (f"{ch}/backslash", f"python p.py a\\{ch}b", None)
        yield (f"{ch}/shlex_quote", f"python p.py {quoted}", None)
        yield (f"{ch}/wrapped", f'python p.py "{quoted}"', "'")
    three = shlex.quote("a'b c.py")
    assert three == "'a'\"'\"'b c.py'"
    yield ("three_part/pass", f"python p.py {three}", None)
    yield ("three_part/wrapped", f'python p.py "{three}"', "'")


def _stripped_guard(cmd: str) -> str | None:
    """摘除 POSIX 判据后的对照守卫: 只留公共未引用元字符与双引号配对, 用于红绿双验。"""
    meta = set('&|^%!"<>\r\n')
    quote = ""
    i = 0
    while i < len(cmd):
        ch = cmd[i]
        if quote:
            if ch == quote:
                quote = ""
        elif ch == '"':
            quote = ch
        elif ch in meta:
            return ch
        i += 1
    return quote or None


def _set_host(monkeypatch, gate, host: str) -> None:
    """同步切换引擎与闸门(若存在)的宿主判据。"""
    monkeypatch.setattr(C, "os", SimpleNamespace(name=host))
    if gate is not None:
        monkeypatch.setattr(gate, "os", SimpleNamespace(name=host))


def _assert_guard(cfg, gate, cmd: str, want: str | None, label: str = "") -> None:
    """两处真守卫逐条对账: want=None 放行, 否则同报首个未引用元字符。"""
    if want is None:
        assert cfg.check_command(cmd) == cmd, label
        if gate is not None:
            assert gate._unquoted_meta(cmd) is None, label
    else:
        with pytest.raises(cfg.ConfigError, match="未引用的元字符") as exc:
            cfg.check_command(cmd)
        assert repr(want) in str(exc.value), (label, str(exc.value))
        if gate is not None:
            assert gate._unquoted_meta(cmd) == want, label


def test_posix_guard_criterion_table_parity(monkeypatch):
    """逐字符判据表: $ ; ( ) ` 六形态在引擎与闸门两处红绿同口径(Windows 不 skip)。"""
    gate = _gate_module(monkeypatch)
    _set_host(monkeypatch, gate, "posix")
    red = green = 0
    for label, cmd, want in _cases():
        _assert_guard(C, gate, cmd, want, label)
        if want is None:
            green += 1
        else:
            red += 1
    assert (green, red) == (19, 13)


def test_posix_guard_red_green_stripped_criterion(monkeypatch):
    """红绿双验: 13 条红例、19 条绿例过两处真守卫; 摘除 POSIX 判据后红例一律被对照守卫放行。"""
    gate = _gate_module(monkeypatch)
    _set_host(monkeypatch, gate, "posix")
    red_cases: list[str] = []
    green_cases: list[str] = []
    for label, cmd, want in _cases():
        assert _stripped_guard(cmd) is None, f"对照守卫不应拦截 {label}"
        _assert_guard(C, gate, cmd, want, label)
        (green_cases if want is None else red_cases).append(label)
    assert (len(green_cases), len(red_cases)) == (19, 13)


def test_posix_guard_quote_forms_and_three_part(monkeypatch):
    """单/双引号、shlex.quote 三段式、外层双引号包单引号串 STOP, 以及 nt/posix 判据切换对照。"""
    gate = _gate_module(monkeypatch)
    mixed = "python p.py a$b;c(d)`e`"
    _set_host(monkeypatch, gate, "nt")
    _assert_guard(C, gate, mixed, None, "nt/posix_metas_not_in_meta")

    _set_host(monkeypatch, gate, "posix")
    three = shlex.quote("a'b c.py")
    _assert_guard(C, gate, f"python p.py {three}", None, "three_part/pass")
    _assert_guard(C, gate, f'python p.py "{three}"', "'", "three_part/wrapped")
    _assert_guard(C, gate, 'python p.py "a;b (c)"', None, "double/posix_literal_metas")
    _assert_guard(C, gate, 'python p.py "a$b"', "$", "double/dollar_stop")
    _assert_guard(C, gate, "python p.py 'a$b `id` ; ( )'", None, "single/all_metas")
    if gate is not None:
        assert gate._unquoted_meta('python p.py "a b') == '"'
    with pytest.raises(C.ConfigError, match="引号未闭合"):
        C.check_command('python p.py "a b')


def test_posix_guard_python_placeholder_vs_argv_literal(tmp_path, monkeypatch):
    """<python> 配置占位符按宿主 shell 引用; argv 里字面 <python> 只当参数, 不展开也不触发残留 STOP。"""
    gate = _gate_module(monkeypatch)
    weird = "/opt/my py;echo pwned/$bin/python.exe"
    monkeypatch.setattr(C.sys, "executable", weird)
    pack = tmp_path / ".commands" / "demo"
    pack.mkdir(parents=True)
    (pack / "config.toml").write_text(
        '[pack]\nname = "demo"\nconfirmed = true\n'
        '\n[tasks."demo.step"]\nrun = ["<python> <args>"]\nwhen = "w"\n',
        encoding="utf-8",
    )
    tree = C.load_tree(tmp_path)
    task = tree.tasks["demo.step"]

    for host in ("nt", "posix"):
        _set_host(monkeypatch, gate, host)
        quoted_py = C._quote_python()
        assert quoted_py == (f'"{weird}"' if host == "nt" else shlex.quote(weird))
        cmds = C.task_commands(task, tree.root, ["<python>", "a;b"])
        assert len(cmds) == 1
        cmd = cmds[0]
        assert cmd.startswith(quoted_py + " "), (host, cmd)
        assert cmd.count("<python>") == 1
        assert cmd.endswith(" " + C._quote("<python>") + " " + C._quote("a;b"))
        if gate is not None:
            assert gate._unquoted_meta(cmd) is None


def _find_sh() -> str | None:
    """先查 PATH, Windows 宿主作业 PATH 精简时再探 Git Bash 默认安装位。"""
    found = shutil.which("sh")
    if found:
        return found
    if os.name == "nt":
        for base in (os.environ.get("ProgramFiles", ""), r"C:\Program Files"):
            if not base:
                continue
            cand = Path(base) / "Git" / "usr" / "bin" / "sh.exe"
            if cand.is_file():
                return str(cand)
    return None


_SH_BIN = _find_sh()


@pytest.mark.skipif(_SH_BIN is None, reason="宿主无 sh 可执行文件; 等价判据表已全量红绿")
def test_posix_guard_real_sh_when_available(tmp_path, monkeypatch):
    """Windows 上有 sh(Git Bash)时补实机: shlex.quote 串经 sh -c argv 原样到达; 裸元字符两处判红。"""
    gate = _gate_module(monkeypatch)
    _set_host(monkeypatch, gate, "posix")
    probe = tmp_path / "argv_probe.py"
    probe.write_text(
        "import json, sys\n"
        "from pathlib import Path\n"
        "Path(sys.argv[1]).write_text(json.dumps(sys.argv[2:]), encoding='utf-8')\n",
        encoding="utf-8",
    )
    out = tmp_path / "argv.json"
    for ch in _POSIX_META:
        payload = "a" + ch + "b"
        cmd = " ".join(shlex.quote(x) for x in (sys.executable, str(probe), str(out), payload))
        _assert_guard(C, gate, cmd, None, f"real_sh/{ch}/quoted")
        proc = subprocess.run([_SH_BIN, "-c", cmd], capture_output=True, text=True)
        assert proc.returncode == 0, (cmd, proc.stderr)
        assert json.loads(out.read_text(encoding="utf-8")) == [payload]
        out.unlink()
        bad = f"python p.py a{ch}b"
        _assert_guard(C, gate, bad, ch, f"real_sh/{ch}/bare")
