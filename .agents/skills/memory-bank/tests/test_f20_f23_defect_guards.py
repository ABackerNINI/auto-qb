"""test_f20_f23_defect_guards 测试计划: 波次 3 单元 D 遗留缺陷守卫 (F-20 / F-23, 计划 26-12-28-0236 §04)。

守什么: 下游移植摩擦报告点名的源版缺陷 wax 3 修复, 每条配合成红绿守卫 --
1. F-20: `kb.baseline` 尾部文案与 SKILL.md「不得手建切片」一致 (切片由提交链自动生成)。
2. F-23 时钟: 生产脚本取时统一走 `timekit.now()` (UTC+8 naive 墙钟), 不再直调 `datetime.now()`。
3. F-23 时间守卫: 全量与增量共用 `_` 前缀目录跳过判据, 收窄不放松也不加深。
4. F-23 v.Nu: jar 钉版 + SHA-256, 校验失败即停, 不跟随 `latest`, 升级走显式改钉; F-4/F-13 下载走带 timeout 的 urlopen 流式限长写入 tmp, 超时/超限/URLError/哈希不符均打红行且不落 jar 不调 java, >1MB 样本 sha256_file 与 hashlib.sha256 一致。
5. F-23 nav 注入: 注入脚本的 JSON 转义 `< > &`; innerHTML 拼接的动态值过 `esc()`。
6. F-13 余项: 本仓 `red_lines` 覆盖 `.commands/host/session.token`。
7. F-23 tooltip 表单名: node 回放加载 esc/showTip/tipEl, 未知 n.form 含 `<img src=x onerror=...>` 时 tipEl().innerHTML 无裸标签而含 `&lt;img`; 合成摘除 esc 即判红。

对应测试: test_f23_vnu_pinned_sha256_fails_closed / test_f23_vnu_download_fail_closed_and_sha256_large_file / test_f23_nav_tooltip_form_escapes_node_replay。

全部为进程内合成用例 (node 回放仅用于验证页面壳与关系图真实 JS 函数), 不碰真实 memory-bank/ 与 git。
"""

from __future__ import annotations

import fnmatch
import hashlib
import json
import re
import shutil
import subprocess
import sys
import tomllib
import urllib.error
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

_HERE = Path(__file__).resolve()
_SCRIPTS = _HERE.parents[1] / "scripts"
_REPO = _HERE.parents[4]
if str(_HERE.parent) not in sys.path:
    sys.path.insert(0, str(_HERE.parent))
if str(_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS))

from kb_nav_support import _shell_fn, _stub_mb  # noqa: E402

NODE_PROBE_TIMEOUT = 60


def _load(name: str):
    return sys.modules.get(name) or __import__(name)


def test_f20_baseline_tail_auto_generated() -> None:
    """F-20: `kb.baseline` 尾部文案改为「切片由提交链自动生成」, 与 SKILL.md 一致。"""
    gb = _load("gen_baseline_recent")
    rows = [{
        "rel": "memory-bank/testing/baselines/26-12-01-0000-sample.md",
        "slug": "sample",
        "when": datetime(2026, 12, 1, 0, 0),
        "summary": "摘要",
    }]
    out = gb.render(rows, 3)
    assert "切片由提交链自动生成" in out, out
    assert "新建切片文件" not in out, "旧文案仍在诱导手建切片"


def test_f23_production_scripts_use_timekit_now(tmp_path: Path, monkeypatch, capsys) -> None:
    """F-23: 生产脚本无 `datetime.now()`, 时钟统一由 `timekit.now()` 派生。"""
    offenders = [
        p.name for p in sorted(_SCRIPTS.glob("*.py")) if p.name != "timekit.py" and
        re.search(r"\bdatetime\.now\s*\(", p.read_text(encoding="utf-8"))
    ]
    assert offenders == [], f"生产脚本仍直调 datetime.now(): {offenders}"

    tk = _load("timekit")
    fixed = datetime(2026, 12, 28, 10, 0)
    monkeypatch.setattr(tk, "now", lambda: fixed)

    nav_data = _load("nav_data")
    seen: list[datetime] = []
    orig_enrich = nav_data._enrich_item
    monkeypatch.setattr(nav_data, "_enrich_item", lambda item, mb, now: (seen.append(now), orig_enrich(item, mb, now))[1])
    nav_data.collect_nav(_stub_mb(tmp_path))
    assert seen and all(m == fixed for m in seen), f"nav_data 未使用 timekit.now(): {seen}"

    ga = _load("gen_active_recent")
    moments: list[datetime] = []
    monkeypatch.setattr(ga, "render_timeline", lambda events, days, moment: (moments.append(moment), "")[1])
    monkeypatch.setattr(sys, "argv", ["gen_active_recent.py", "--root", str(tmp_path), "--mb-dir", str(tmp_path / "memory-bank")])
    assert ga.main() == 0
    assert moments == [fixed], f"gen_active_recent 未使用 timekit.now(): {moments}"
    capsys.readouterr()

    pc = _load("pitfall_cmd")
    assert pc.utc8_today() == fixed.strftime("%Y-%m-%d")
    pf = _load("pitfall_find")
    assert pf.miss_time() == fixed.replace(tzinfo=timezone(timedelta(hours=8))).isoformat(timespec="seconds")


def test_f23_timekit_full_and_incremental_underscore_skip_match(tmp_path: Path) -> None:
    """F-23: 全量与增量对 `_` 前缀目录/文件的跳过判据一致 (共用同一函数)。"""
    tk = _load("timekit")
    mb = tmp_path / "memory-bank"
    draft = mb / "pitfalls" / "kb" / "_draft"
    nested = mb / "pitfalls" / "kb" / "nested-notes"
    draft.mkdir(parents=True)
    nested.mkdir(parents=True)
    for folder in (draft, nested):
        (folder / "26-10-05-old.md").write_text("# t\n> 摘要: x\n> 触发: y\n", encoding="utf-8")

    full = "\n".join(tk.collect_violations(tmp_path, mb))
    inc = "\n".join(
        tk.collect_violations(
            tmp_path,
            mb,
            [
                "memory-bank/pitfalls/kb/_draft/26-10-05-old.md",
                "memory-bank/pitfalls/kb/nested-notes/26-10-05-old.md",
            ],
        )
    )
    assert "nested-notes/26-10-05-old.md" in full and "nested-notes/26-10-05-old.md" in inc, (full, inc)
    assert "_draft/26-10-05-old.md" not in full and "_draft/26-10-05-old.md" not in inc, (full, inc)


def test_f23_vnu_pinned_sha256_fails_closed(tmp_path: Path, monkeypatch) -> None:
    """F-23: vnu.jar 钉版 + SHA-256; 校验失败即停, 不跑 java, 不跟随滚动升级。"""
    ch = _load("check_html")
    assert ch.VNU_VERSION and re.fullmatch(r"[0-9a-f]{64}", ch.VNU_SHA256)
    assert ch.VNU_URL == "https://github.com/validator/validator/releases/download/latest/vnu.jar", (
        "上游仅提供 latest 滚动发布, 按版本构造 URL 会 404; 钉版由 SHA-256 保证"
    )
    real_jar = _REPO / ".tools" / "vnu.jar"
    if real_jar.is_file():
        assert ch.sha256_file(real_jar) == ch.VNU_SHA256, "本仓 vnu.jar 与钉版 SHA-256 不符"

    root = tmp_path / "repo"
    jar = root / ".tools" / "vnu.jar"
    jar.parent.mkdir(parents=True)
    jar.write_bytes(b"pinned-payload")
    monkeypatch.setattr(ch, "VNU_SHA256", hashlib.sha256(b"pinned-payload").hexdigest())
    assert ch.ensure_vnu_jar(root) == jar

    jar.write_bytes(b"tampered-payload")
    assert ch.ensure_vnu_jar(root) is None, "哈希不符必须即停"
    html = tmp_path / "a.html"
    html.write_text("<!DOCTYPE html><html><head><title>t</title></head><body></body></html>", encoding="utf-8")
    monkeypatch.setattr(ch.subprocess, "run", lambda *a, **kw: (_ for _ in ()).throw(AssertionError("校验失败不得调用 java")))
    assert ch.run_vnu([html], root, True, "java") == 1

    jar.unlink()
    monkeypatch.setattr(ch.urllib.request, "urlopen", lambda url, timeout=None: _FakeResponse(b"wrong-download"))
    assert ch.ensure_vnu_jar(root) is None, "下载件哈希不符必须即停且不落盘"
    assert not jar.exists()


class _FakeResponse:
    """模拟 urlopen 的上下文管理器, 按 read(size) 分片吐字节。"""

    def __init__(self, chunks):
        self._chunks = iter([chunks] if isinstance(chunks, (bytes, bytearray)) else chunks)
        self._rest = b""

    def __enter__(self):
        return self

    def __exit__(self, *_exc):
        return False

    def read(self, size=-1):
        while not self._rest:
            self._rest = next(self._chunks, b"")
            if not self._rest:
                return b""
        if size is None or size < 0:
            out, self._rest = self._rest, b""
        else:
            out, self._rest = self._rest[:size], self._rest[size:]
        return out


def test_f23_vnu_download_fail_closed_and_sha256_large_file(tmp_path: Path, monkeypatch, capsys) -> None:
    """F-4/F-13: urlopen 超时/超限/URLError 均不落 jar 不调 java; >1MB sha256_file 与 hashlib 一致。"""
    ch = _load("check_html")
    root = tmp_path / "repo"
    jar = root / ".tools" / "vnu.jar"
    jar.parent.mkdir(parents=True)
    seen: list[tuple[str, object]] = []

    def _fake_urlopen(url, timeout=None):
        seen.append((url, timeout))
        raise urllib.error.URLError("network down")

    monkeypatch.setattr(ch.urllib.request, "urlopen", _fake_urlopen)
    monkeypatch.setattr(
        ch.subprocess, "run", lambda *a, **kw: (_ for _ in ()).throw(AssertionError("下载失败不得调用 java"))
    )
    assert ch.ensure_vnu_jar(root) is None
    assert seen == [(ch.VNU_URL, ch.VNU_DOWNLOAD_TIMEOUT)]
    assert not jar.exists()
    assert not list(jar.parent.glob("vnu-*.jar")), "临时文件应清理"
    assert "[红]" in capsys.readouterr().out

    monkeypatch.setattr(
        ch.urllib.request, "urlopen", lambda url, timeout=None: (_ for _ in ()).throw(TimeoutError("timed out"))
    )
    assert ch.ensure_vnu_jar(root) is None
    assert not jar.exists()
    assert "下载失败" in capsys.readouterr().out

    over = ch.VNU_DOWNLOAD_MAX_BYTES + 1
    monkeypatch.setattr(
        ch.urllib.request,
        "urlopen",
        lambda url, timeout=None: _FakeResponse([b"x" * (1024 * 1024) for _ in range(over // (1024 * 1024) + 1)]),
    )
    assert ch.ensure_vnu_jar(root) is None
    assert not jar.exists()
    assert not list(jar.parent.glob("vnu-*.jar")), "超限时临时文件应清理"
    assert "超限" in capsys.readouterr().out

    big = tmp_path / "big.bin"
    payload = bytes(range(256)) * 8204 + b"tail"  # > 2 MiB, 跨多个 1 MiB 读块
    assert len(payload) > 1024 * 1024
    big.write_bytes(payload)
    assert ch.sha256_file(big) == hashlib.sha256(payload).hexdigest()


def test_f23_nav_json_escapes_html_specials(tmp_path: Path, monkeypatch) -> None:
    """F-23: nav 注入脚本的 JSON 转义 `< > &`, 防 `</script>` 逃逸。"""
    ns = _load("nav_server")
    bad = {"title": "</script><script>alert(1)</script>&<img src=x>"}
    payload = ns.safe_json(bad)
    assert "<" not in payload and ">" not in payload and "&" not in payload, payload
    assert "\\u003c" in payload and "\\u003e" in payload and "\\u0026" in payload, payload
    assert json.loads(payload) == bad

    stub = _stub_mb(tmp_path)
    monkeypatch.setattr(
        ns.nav_data,
        "collect_nav",
        lambda mb: {"stamp": "26-12-01-0000", "items": [bad], "topics": [], "counts": {}, "ext": {}},
    )
    shell = tmp_path / "shell.html"
    shell.write_text("<!DOCTYPE html><html><body><script>const DATA = __DATA__;</script></body></html>", encoding="utf-8")
    out_dir = tmp_path / "out"
    assert ns.gen_static(stub, shell, out_dir) == 0
    text = (out_dir / "nav_page.html").read_text(encoding="utf-8")
    assert "<script>alert(1)</script>" not in text and "\\u003c/script\\u003e" in text, text

    class _FakeHandler:
        def _send_bytes(self, code: int, body: bytes, ctype: str) -> None:
            self.body = body

    fake = _FakeHandler()
    fake.mb = stub
    ns.NavHandler._send_json(fake, 200, bad)
    assert b"<" not in fake.body and json.loads(fake.body.decode("utf-8")) == bad
    ns.NavHandler._send_api(fake)
    assert b"<" not in fake.body and json.loads(fake.body.decode("utf-8"))["items"] == [bad]


def test_f23_nav_innerhtml_uses_esc(tmp_path: Path) -> None:
    """F-23: nav 页面壳 buildFilterRows 的动态值经 esc() (node 回放真实函数体)。"""
    page = (_SCRIPTS / "nav_page.html").read_text(encoding="utf-8")
    assert "esc(label)" in page and "esc(ct)" in page, "buildFilterRows 动态标签必须过 esc()"

    node = shutil.which("node")
    if not node:
        pytest.skip("node 不在 PATH (与仓库其余 JS 守阵同口径)")
    probe = tmp_path / "probe.js"
    probe.write_text(
        "function esc(s) {" + _shell_fn(page, "esc") + "}\n"
        "function buildFilterRows(groupId, entries, sw, isActive, onToggle) {" +
        _shell_fn(page, "buildFilterRows") + "}\n"
        "let captured = '';\n"
        "const $ = id => ({ appendChild(row) { captured = row.innerHTML; } });\n"
        "const mkDiv = () => ({ _t: '', _h: undefined, "
        "set textContent(v) { this._t = String(v); }, "
        "set innerHTML(v) { this._h = String(v); }, "
        "get innerHTML() { return this._h !== undefined ? this._h : "
        "this._t.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;'); } });\n"
        "global.document = { createElement: mkDiv, getElementById: $ };\n"
        "buildFilterRows('fg', [['v', '<img src=x onerror=alert(1)>', '<b>&</b>']], false, () => false, () => {});\n"
        "console.log(captured);\n",
        encoding="utf-8",
    )
    out = subprocess.run(
        [node, str(probe)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=NODE_PROBE_TIMEOUT,
    )
    assert out.returncode == 0, out.stderr
    assert "<img" not in out.stdout and "<b>&</b>" not in out.stdout, out.stdout
    assert "&lt;img" in out.stdout and "&lt;b&gt;&amp;&lt;/b&gt;" in out.stdout, out.stdout


def test_f23_nav_tooltip_form_escapes_node_replay(tmp_path: Path) -> None:
    """F-23: tooltip 表单名未知值经 esc(); node 回放真实 showTip/tipEl, 摘除 esc 即红。"""
    graph = (_SCRIPTS / "nav_graph.js").read_text(encoding="utf-8")
    form_cn = re.search(r"var FORM_CN = \{[^}]*\};", graph)
    assert form_cn, "FORM_CN 声明不见了? 改版要同步本守阵"
    show_tip = _shell_fn(graph, "showTip")
    form_expr = "FORM_CN[n.form] || n.form"
    assert show_tip.count(form_expr) == 1, "showTip 表单名表达式变了? 改版要同步本守阵"
    at = show_tip.index(form_expr)
    esc_at = show_tip.rfind("esc(", 0, at)
    if 0 <= at - esc_at <= 20:
        unescaped = show_tip[:esc_at] + "(" + show_tip[esc_at + 4:]  # 摘掉 esc 名, 保留括号分组
    else:
        unescaped = show_tip[:at] + "(" + form_expr + ")" + show_tip[at + len(form_expr):]

    node = shutil.which("node")
    if not node:
        pytest.skip("node 不在 PATH (与仓库其余 JS 守阵同口径)")

    def _probe(body: str, name: str) -> Path:
        src = "\n".join([
            form_cn.group(0),
            "function esc(s) {" + _shell_fn(graph, "esc") + "}",
            "function trunc(s, n) {" + _shell_fn(graph, "trunc") + "}",
            "function tipEl() {" + _shell_fn(graph, "tipEl") + "}",
            "function showTip(ev, n) {" + body + "}",
            "var tip = { style: {}, innerHTML: '' };",
            "global.document = { getElementById: function(id) { return id === 'mgTip' ? tip : null; }, "
            "createElement: function() { return { style: {} }; }, body: { appendChild: function() {} } };",
            "global.window = { innerWidth: 1200, innerHeight: 800 };",
            "showTip({clientX: 10, clientY: 10}, {title: 't', link: 'x', "
            "form: '<img src=x onerror=alert(1)>', status: '', topic: '', deg: 0});",
            "console.log(tip.innerHTML);",
        ])
        p = tmp_path / name
        p.write_text(src, encoding="utf-8")
        return p

    def _run(p: Path) -> str:
        out = subprocess.run(
            [node, str(p)],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=NODE_PROBE_TIMEOUT,
        )
        assert out.returncode == 0, out.stderr
        return out.stdout

    green = _run(_probe(show_tip, "probe_tip_green.js"))
    assert "<img" not in green and "&lt;img" in green, green
    # 红绿双验: 摘除表单名的 esc() 后, 同一断言必须判红 (守卫不是恒绿)
    red = _run(_probe(unescaped, "probe_tip_red.js"))
    assert "<img src=x onerror=alert(1)>" in red and "&lt;img" not in red, red


def test_f23_red_lines_covers_session_token() -> None:
    """F-13 余项: 本仓 red_lines 覆盖 `.commands/host/session.token`。

    项目层守卫: 单拷空目录只带本单元与 commands 引擎时无 my-commit-flow 包, 合法跳过
    (计划 4a 单元独立性 / 验收六条①), 项目实例里仍照常执行。
    """
    gate_cfg = _REPO / ".commands" / "my-commit-flow" / ".my-commit-flow.toml"
    if not gate_cfg.is_file():
        pytest.skip("项目层 red_lines 守卫: 单拷空目录无 my-commit-flow 包")
    data = tomllib.loads(gate_cfg.read_text(encoding="utf-8"))
    red = data["red_lines"]
    assert ".commands/host/session.token" in red, red
    assert "*config.yml*" in red and "*auto-qb-data/*" in red, red
    assert fnmatch.fnmatchcase(".commands/host/session.token", ".commands/host/session.token")
