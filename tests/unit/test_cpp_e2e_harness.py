"""C++ 后端 e2e harness 接线与夹具纯函数守阵(issue 26-12-30-1039)。

scripts/cpp_ui_harness.py 是 Python 桩(ui_harness.py)的 C++ 对等物: 拉原生 `auto-qb` 二进制 +
FakeQb + 成对归组确定性夹具。本文件不启动真实服务、不依赖网络, 只钉: 夹具数量/唯一 hash/成对归组键/
确定性、config 文本开关、exe/静态目录解析、环境最小化/日志脱敏/收尾序列/就绪轮询分支, 以及 e2e
接线(harness.mjs / mode.mjs / playwright.config.mjs / cpp-run.mjs / package.json)的单点接线不漂移。

加载方式: scripts/ 不是包, 按路径加载(与 test_ui_harness_receipt_modes.py 同款 _load_script;
import 期只插 sys.path + import, 不起服务)。行为化用例经 node 子进程加载 .mjs(本机须有 node;
缺失则 pytest.skip), 不把 harness 模块直接 import 进 pytest 进程。

## 测试计划
- test_payload_count_and_unique_hashes: 夹具种子数 == count, hash 唯一, 聚合速度非零
- test_paired_group_keys_match: 每对 (2k,2k+1) 的 name/save_path/root_path/content_path 相同, 跨对互异
- test_payload_deterministic: 同 count 两次构建逐字相等(无随机/无时序)
- test_expected_groups: 成对归组组数 = ceil(count/2), 含奇数 count
- test_config_text_switches_and_ports: grouping/skip_local_verify=true、一次性 token 落盘、web/qb 端口
- test_sanitized_env_strips_secrets: denylist 剔除 token/password/passphrase/jwt/bearer/session/proxy/key 类, 仅钉 PATH(跨平台, 不依赖 USERNAME)
- test_redact_text: 日志尾脱敏: Authorization/Bearer 凭据、敏感键值与 URL userinfo 替换为 [redacted]
- test_resolve_exe_explicit_env: --exe > E2E_CPP_EXE 覆盖; 缺失报错含 cpp.build
- test_resolve_exe_platform_defaults: nt/posix 两条平台默认路径拼接; 默认路径缺失抛 RuntimeError
- test_static_dir_present: 生产前端 static 目录在位(AQB_WEB_STATIC_DIR 指向它)
- test_wait_ready_true: 首帧达标返回 True
- test_wait_ready_proc_dies_early: 子进程早亡返回 False
- test_wait_ready_non_200_then_ok: 非 200 继续轮询, 次轮达标返回 True
- test_wait_ready_bad_json_then_ok: 坏 JSON 继续轮询, 次轮达标返回 True
- test_wait_ready_timeout: 超时返回 False(monkeypatch 时钟, 不真睡)
- test_main_torrents_non_positive: --torrents<=0 argparse SystemExit(2)
- test_main_exe_missing_returns_2: exe 缺失 return 2
- test_main_static_dir_missing_returns_2: 静态目录缺失 return 2
- test_main_not_ready_returns_1: 就绪超时 return 1(日志尾走脱敏纯函数)
- test_main_finalize_sequence_and_cleanup: finally 先 terminate、超时再 kill, 临时目录清理必达
- test_main_finalize_second_wait_timeout_swallowed: 二次 wait(5) 仍超时被吞, 不中断 finally, 清理回调必达
- test_main_success_stdout_contract: 成功路径 stdout 契约行经 WAIT_STDOUT 同款正则捕获端口, 返回 0
- test_harness_mjs_backend_wiring: BACKEND 单点导出、MODE_CHOICES.BACKEND、cpp 命令切到 cpp_ui_harness.py
- test_mode_mjs_backend_dim: mode.mjs 把 backend 维度接进 ENV_KEYS/CURRENT/DIMS 并导出 BACKEND
- test_assert_modes_valid_via_node: node 子进程行为化: 默认 python 通过; bogus/ cpp+各非默认档/E2E_TORRENTS 非法退出非 0 且点名 env
- test_harness_cmd_via_node: node 取导出 HARNESS_CMD: cpp 档含 cpp_ui_harness.py/--torrents/--port 0; python 默认档 ui_harness.py 口径
- test_playwright_config_via_node: node 子进程行为化: python/shard 档 ignore 命中 cpp-backend; cpp 档 match+grep
- test_cpp_run_wrapper_and_package_script: cpp-run.mjs 置 E2E_BACKEND=cpp 直调 cli.js; package.json 指向包装器
- test_no_custom_free_port_and_default_zero: scripts 不另写 free_port 实现; --port 默认 0
- test_python_default_harness_command_unchanged: python 默认档 HARNESS_CMD 仍是 ui_harness.py 逐字口径
- test_probe_env_injected_by_cpp_harness: cpp 子进程 env 注入 AQB_E2E_PROBE=1 开探针路由
- test_probe_route_gated_off_by_default: 探针路由仅在 AQB_E2E_PROBE=1 门控分支注册, 产品默认不挂
"""
from __future__ import annotations

import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
NODE = shutil.which("node")


def _load_script(name: str):
    """scripts/ 不是包, 按路径加载(经 sys.modules 去重; import 期不起服务)。"""
    cached = sys.modules.get(name)
    if cached is not None:
        return cached
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / f"{name}.py")
    m = importlib.util.module_from_spec(spec)
    sys.modules[name] = m
    spec.loader.exec_module(m)
    return m


def _read(rel: str) -> str:
    return (ROOT / rel).read_text(encoding="utf-8")


def _node_eval(js: str, env_extra: dict[str, str]):
    """起 node 子进程跑一段 ESM -e; 清掉宿主残留 E2E_* 保证确定性。node 缺失 skip。"""
    if NODE is None:
        pytest.skip("node 不在 PATH, 跳过行为化 .mjs 加载")
    env = {k: v for k, v in os.environ.items() if not k.startswith("E2E_")}
    env.update(env_extra)
    return subprocess.run(
        [NODE, "--input-type=module", "-e", js],
        cwd=ROOT,
        env=env,
        capture_output=True,
        check=False,
        encoding="utf-8",
        errors="replace"
    )


# ---------------------------------------------------------------- 夹具纯函数


def test_payload_count_and_unique_hashes():
    mod = _load_script("cpp_ui_harness")
    payload = mod.build_synthetic_payload(300)
    torrents = payload["torrents"]
    assert len(torrents) == 300
    hashes = list(torrents)
    assert len(set(hashes)) == 300
    assert payload["categories"], "分类池非空"
    assert payload["tags"], "标签池非空"
    total_dl = sum(row["dlspeed"] for row in torrents.values())
    total_up = sum(row["upspeed"] for row in torrents.values())
    assert total_dl > 0 and total_up > 0, "聚合 totals 速度须非零"


def test_paired_group_keys_match():
    mod = _load_script("cpp_ui_harness")
    payload = mod.build_synthetic_payload(10)
    rows = list(payload["torrents"].values())
    keys = ("name", "save_path", "root_path", "content_path")
    for pair in range(5):
        a, b = rows[2 * pair], rows[2 * pair + 1]
        for key in keys:
            assert a[key] == b[key], f"第 {pair} 对 {key} 应相同(C++ 归组键)"
    # 跨对: 路径/名称必须互异, 否则全部塌成一组
    for pair in range(4):
        assert rows[2 * pair]["name"] != rows[2 * (pair + 1)]["name"]


def test_payload_deterministic():
    mod = _load_script("cpp_ui_harness")
    assert mod.build_synthetic_payload(300) == mod.build_synthetic_payload(300)
    assert mod.build_synthetic_payload(7) == mod.build_synthetic_payload(7)


def test_expected_groups():
    mod = _load_script("cpp_ui_harness")
    assert mod.expected_groups(300) == 150
    assert mod.expected_groups(7) == 4  # 奇数向上取整
    assert mod.expected_groups(1) == 1


def test_config_text_switches_and_ports():
    mod = _load_script("cpp_ui_harness")
    text = mod._config_text(12345, 23456, ROOT / "tmp" / "data", "one-off-token-xyz")
    assert "grouping:" in text and "enabled: true" in text
    assert "skip_local_verify: true" in text
    assert 'token: "one-off-token-xyz"' in text
    assert 'token: ""' not in text  # 一次性 token 非空, 不允许空 token 裸奔
    assert "port: 12345" in text  # qbittorrent 端口 = FakeQb 端口
    assert "port: 23456" in text  # web 端口 = 实绑端口
    assert "notify:" in text and "enabled: false" in text
    assert "schema_version: 8" in text


def test_sanitized_env_strips_secrets(monkeypatch):
    mod = _load_script("cpp_ui_harness")
    monkeypatch.setenv("MY_TOKEN", "abc")
    monkeypatch.setenv("QB_PASSWORD", "secret")
    monkeypatch.setenv("PASSPHRASE", "phrase")
    monkeypatch.setenv("JWT", "ey.x.y")
    monkeypatch.setenv("BEARER_TOKEN", "br")
    monkeypatch.setenv("SESSION_ID", "sid")
    monkeypatch.setenv("HTTP_PROXY", "http://u:pw@proxy:8080")
    monkeypatch.setenv("API_KEY", "k")
    monkeypatch.setenv("PRIVATE_KEY", "pk")
    monkeypatch.setenv("AQB_WEB_STATIC_DIR", "x")
    env = mod._sanitized_env()
    for leaked in (
        "MY_TOKEN", "QB_PASSWORD", "PASSPHRASE", "JWT", "BEARER_TOKEN", "SESSION_ID", "HTTP_PROXY", "API_KEY",
        "PRIVATE_KEY"
    ):
        assert leaked not in env, f"敏感环境变量 {leaked} 不得进入子进程"
    assert env.get("AQB_WEB_STATIC_DIR") == "x"
    # 非敏感的 OS 运行必需项原样保留(denylist 不过滤标准变量); 不钉 USERNAME ——
    # POSIX/Linux 通常只有 USER, 钉 USERNAME 会在 Linux CI 假红。
    assert "PATH" in env
    if "USER" in os.environ:
        assert "USER" in env
    if "HOME" in os.environ:
        assert "HOME" in env


def test_redact_text():
    mod = _load_script("cpp_ui_harness")
    out = mod._redact_text(
        'token: "abc123" password=hunter2 cookie: "c=1" '
        'Authorization: Bearer eyJ.signature-xyz; bare Bearer other-secret '
        'see https://u:p@host/x'
    )
    assert "abc123" not in out
    assert "hunter2" not in out
    assert "u:p@" not in out
    assert "c=1" not in out
    assert "eyJ.signature-xyz" not in out
    assert "other-secret" not in out
    assert "Bearer [redacted]" in out
    assert "[redacted]" in out


# ---------------------------------------------------------------- exe / 静态目录


def test_resolve_exe_explicit_env(monkeypatch, tmp_path):
    mod = _load_script("cpp_ui_harness")
    fake = tmp_path / "auto-qb.exe"
    fake.write_bytes(b"\x00")

    monkeypatch.delenv("E2E_CPP_EXE", raising=False)
    assert mod.resolve_exe(str(fake)) == fake  # --exe 优先
    monkeypatch.setenv("E2E_CPP_EXE", str(fake))
    assert mod.resolve_exe(None) == fake  # env 覆盖平台默认

    monkeypatch.setenv("E2E_CPP_EXE", str(tmp_path / "nope.exe"))
    with pytest.raises(RuntimeError) as exc:
        mod.resolve_exe(None)
    msg = str(exc.value)
    assert "auto-qb" in msg and "cpp.build" in msg, msg


def test_resolve_exe_platform_defaults(monkeypatch, tmp_path):
    mod = _load_script("cpp_ui_harness")
    monkeypatch.delenv("E2E_CPP_EXE", raising=False)

    monkeypatch.setattr(mod, "REPO_ROOT", tmp_path)
    monkeypatch.setattr(mod.os, "name", "nt")
    win = tmp_path / "src-cpp/build/windows-msvc/auto-qb.exe"
    win.parent.mkdir(parents=True)
    win.write_bytes(b"x")
    assert mod.resolve_exe(None) == win

    monkeypatch.setattr(mod.os, "name", "posix")
    lin = tmp_path / "src-cpp/build/linux-release/auto-qb"
    lin.parent.mkdir(parents=True)
    lin.write_bytes(b"x")
    assert mod.resolve_exe(None) == lin

    # 默认路径缺失: 另起一个空 REPO_ROOT, 两条平台分支都抛 RuntimeError 且含 cpp.build
    empty = tmp_path / "empty"
    empty.mkdir()
    monkeypatch.setattr(mod, "REPO_ROOT", empty)
    for plat in ("nt", "posix"):
        monkeypatch.setattr(mod.os, "name", plat)
        with pytest.raises(RuntimeError) as exc:
            mod.resolve_exe(None)
        assert "cpp.build" in str(exc.value), str(exc.value)


def test_static_dir_present():
    mod = _load_script("cpp_ui_harness")
    assert mod.STATIC_DIR.is_dir(), f"前端静态目录缺失: {mod.STATIC_DIR}"
    assert (mod.STATIC_DIR / "prism").is_dir()


# ---------------------------------------------------------------- 就绪轮询 _wait_ready


class _AliveProc:
    """假子进程: poll() 恒存活。"""
    def poll(self):
        return None


def test_wait_ready_true(monkeypatch):
    mod = _load_script("cpp_ui_harness")
    good = (200, "", '{"search_rev":1,"torrents":300,"groups":150,"paused":false}')
    monkeypatch.setattr(mod.fixtures, "http_get", lambda _u, timeout=3: good)
    monkeypatch.setattr(mod.time, "sleep", lambda *_: None)
    assert mod._wait_ready("http://x", 300, 150, _AliveProc()) is True


def test_wait_ready_proc_dies_early(monkeypatch):
    mod = _load_script("cpp_ui_harness")

    class DeadProc:
        def poll(self):
            return 1

    monkeypatch.setattr(mod.fixtures, "http_get", lambda _u, timeout=3: (500, "", ""))
    monkeypatch.setattr(mod.time, "sleep", lambda *_: None)
    assert mod._wait_ready("http://x", 300, 150, DeadProc()) is False


def test_wait_ready_non_200_then_ok(monkeypatch):
    mod = _load_script("cpp_ui_harness")
    seq = [(500, "", "{}"), (200, "", '{"search_rev":1,"torrents":300,"groups":150,"paused":false}')]
    monkeypatch.setattr(mod.fixtures, "http_get", lambda _u, timeout=3: seq.pop(0))
    monkeypatch.setattr(mod.time, "sleep", lambda *_: None)
    assert mod._wait_ready("http://x", 300, 150, _AliveProc()) is True


def test_wait_ready_bad_json_then_ok(monkeypatch):
    mod = _load_script("cpp_ui_harness")
    seq = [(200, "", "not-json"), (200, "", '{"search_rev":1,"torrents":300,"groups":150,"paused":false}')]
    monkeypatch.setattr(mod.fixtures, "http_get", lambda _u, timeout=3: seq.pop(0))
    monkeypatch.setattr(mod.time, "sleep", lambda *_: None)
    assert mod._wait_ready("http://x", 300, 150, _AliveProc()) is True


def test_wait_ready_timeout(monkeypatch):
    mod = _load_script("cpp_ui_harness")
    monkeypatch.setattr(mod.fixtures, "http_get", lambda _u, timeout=3: (500, "", ""))
    monkeypatch.setattr(mod.time, "sleep", lambda *_: None)
    ticks = {"n": 0}

    def monotonic():
        ticks["n"] += 1
        return 0 if ticks["n"] == 1 else 9999.0

    monkeypatch.setattr(mod.time, "monotonic", monotonic)
    assert mod._wait_ready("http://x", 300, 150, _AliveProc()) is False


# ---------------------------------------------------------------- main() 失败/收尾


class _FakeQB:
    """假 FakeQb 上下文管理器: 占一个端口, 不启服务。"""

    port = 4321

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False


class _FakeProc:
    """假子进程: 记录 terminate/kill/wait 调用序列; 可让 wait(15)/wait(5) 分别超时。"""
    def __init__(
        self,
        events: list[str],
        first_wait_timeout: bool = False,
        second_wait_timeout: bool = False,
    ):
        self.events = events
        self.returncode = 0
        self._first_wait_timeout = first_wait_timeout
        self._second_wait_timeout = second_wait_timeout

    def poll(self):
        return None

    def terminate(self):
        self.events.append("terminate")

    def kill(self):
        self.events.append("kill")

    def wait(self, timeout=None):
        self.events.append(f"wait:{timeout}")
        if self._first_wait_timeout and self.events[-1] == "wait:15":
            raise subprocess.TimeoutExpired("exe", timeout=15)
        if self._second_wait_timeout and self.events[-1] == "wait:5":
            raise subprocess.TimeoutExpired("exe", timeout=5)
        return 0


def _patch_main_deps(
    mod,
    monkeypatch,
    tmp_path,
    *,
    wait_ready: bool,
    static_dir: Path | None = None,
    events: list[str] | None = None,
    first_wait_timeout: bool = False,
    second_wait_timeout: bool = False,
    web_port: int = 0,
):
    """把 main() 拉到的外部依赖全部桩化; 返回 (fake_proc_factory, cleanup_record)。"""
    monkeypatch.setattr(mod.test_ports, "free_port", lambda: web_port)
    monkeypatch.setattr(mod, "resolve_exe", lambda _exe=None: tmp_path / "auto-qb.exe")
    if static_dir is None:
        static_dir = tmp_path / "static"
        static_dir.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(mod, "STATIC_DIR", static_dir)
    monkeypatch.setattr(mod.fixtures, "FakeQb", lambda _payload: _FakeQB())
    monkeypatch.setattr(mod, "_wait_ready", lambda *_a, **_k: wait_ready)

    proc_events = events if events is not None else []
    record: dict[str, Path] = {}

    def popen(_argv, **_kw):
        return _FakeProc(
            proc_events,
            first_wait_timeout=first_wait_timeout,
            second_wait_timeout=second_wait_timeout,
        )

    monkeypatch.setattr(mod.subprocess, "Popen", popen)
    monkeypatch.setattr(mod.fixtures, "_remove_tree_with_retry", lambda work: record.setdefault("work", Path(work)))
    return proc_events, record


def test_main_torrents_non_positive(monkeypatch):
    mod = _load_script("cpp_ui_harness")
    with pytest.raises(SystemExit) as exc:
        mod.main(["--torrents", "0"])
    assert exc.value.code == 2


def test_main_exe_missing_returns_2(monkeypatch, tmp_path):
    mod = _load_script("cpp_ui_harness")

    def _raise_missing(_exe=None):
        raise RuntimeError("missing, NEXT: cpp.build")

    monkeypatch.setattr(mod, "resolve_exe", _raise_missing)
    assert mod.main(["--torrents", "300", "--port", "0"]) == 2


def test_main_static_dir_missing_returns_2(monkeypatch, tmp_path):
    mod = _load_script("cpp_ui_harness")
    _patch_main_deps(mod, monkeypatch, tmp_path, wait_ready=True, static_dir=tmp_path / "nope-static")
    assert mod.main(["--torrents", "300", "--port", "0"]) == 2


def test_main_not_ready_returns_1(monkeypatch, tmp_path):
    mod = _load_script("cpp_ui_harness")
    _patch_main_deps(mod, monkeypatch, tmp_path, wait_ready=False)
    assert mod.main(["--torrents", "300", "--port", "0"]) == 1


def test_main_finalize_sequence_and_cleanup(monkeypatch, tmp_path):
    mod = _load_script("cpp_ui_harness")
    events: list[str] = []
    _events, record = _patch_main_deps(
        mod, monkeypatch, tmp_path, wait_ready=True, events=events, first_wait_timeout=True
    )
    rc = mod.main(["--torrents", "300", "--port", "0"])
    assert rc == 0
    # 先阻塞 wait(None) 等子进程, 收尾再 terminate -> wait(15) 超时 -> kill -> wait(5);
    # 第二次 wait 超时也被吞, 清理必达。
    assert events == ["wait:None", "terminate", "wait:15", "kill", "wait:5"], events
    # 临时目录清理回调必达, 入参为本轮 mkdtemp 工作目录
    assert "work" in record
    assert record["work"].name.startswith("aqb-cpp-e2e-")


def test_main_finalize_second_wait_timeout_swallowed(monkeypatch, tmp_path):
    """第二次 wait(5) 仍超时: TimeoutExpired 被吞, 不中断 finally, 清理回调仍必达。"""
    mod = _load_script("cpp_ui_harness")
    events: list[str] = []
    _events, record = _patch_main_deps(
        mod,
        monkeypatch,
        tmp_path,
        wait_ready=True,
        events=events,
        first_wait_timeout=True,
        second_wait_timeout=True,
    )
    rc = mod.main(["--torrents", "300", "--port", "0"])
    # 二次回收仍挂死也不得把异常抛到 main 之外; 收尾序列与清理照旧。
    assert rc == 0
    assert events == ["wait:None", "terminate", "wait:15", "kill", "wait:5"], events
    assert "work" in record
    assert record["work"].name.startswith("aqb-cpp-e2e-")


# 与 tests/e2e/harness.mjs 的 WAIT_STDOUT 逐字同口径的端口捕获正则(守阵对拍, 不引用 .mjs)。
_WAIT_STDOUT_RE = re.compile(r"\[harness\] http://127\.0\.0\.1:(?P<port>\d+)/")


def test_main_success_stdout_contract(monkeypatch, tmp_path, capsys):
    """成功路径 stdout 契约行: 能被 WAIT_STDOUT 同款正则捕获出端口, 命令正常返回 0。"""
    mod = _load_script("cpp_ui_harness")
    web_port = 59999
    _events, record = _patch_main_deps(
        mod,
        monkeypatch,
        tmp_path,
        wait_ready=True,
        web_port=web_port,
    )
    rc = mod.main(["--torrents", "300", "--port", "0"])
    assert rc == 0
    captured = capsys.readouterr()
    match = _WAIT_STDOUT_RE.search(captured.out)
    assert match, f"stdout 未出现 WAIT_STDOUT 契约行:\n{captured.out}"
    assert match.group("port") == str(web_port)
    assert f"[harness] http://127.0.0.1:{web_port}/" in captured.out
    assert "work" in record  # 成功路径同样走 finally 清理


# ---------------------------------------------------------------- e2e 接线静态守阵


def test_harness_mjs_backend_wiring():
    text = _read("tests/e2e/harness.mjs")
    assert "export const BACKEND = process.env.E2E_BACKEND || 'python'" in text
    assert "BACKEND: ['python', 'cpp']" in text
    assert "scripts/cpp_ui_harness.py" in text
    # cpp 档不相容校验: Python 桩专用档非默认值须 fail fast
    assert "BACKEND === 'cpp'" in text
    assert "C++ 后端不支持 Python 桩专用模式档" in text
    # 桩命令按后端切换
    assert "CPP_HARNESS_CMD" in text and "PY_HARNESS_CMD" in text


def test_mode_mjs_backend_dim():
    text = _read("tests/e2e/lib/mode.mjs")
    assert "BACKEND" in text
    assert "backend: 'E2E_BACKEND'" in text
    assert "backend: BACKEND" in text
    assert "'backend'" in text
    # 七元组维度表首位是 backend
    assert "const DIMS = ['backend'," in text


def test_assert_modes_valid_via_node():
    cases = [
        ({}, 0, None),
        ({
            "E2E_BACKEND": "bogus"
        }, 1, "E2E_BACKEND"),
        ({
            "E2E_BACKEND": "cpp",
            "E2E_CMD_RESULT": "error"
        }, 1, "E2E_CMD_RESULT"),
        ({
            "E2E_BACKEND": "cpp",
            "E2E_SKIP_CHECK": "off"
        }, 1, "E2E_SKIP_CHECK"),
        ({
            "E2E_BACKEND": "cpp",
            "E2E_BOOT_FIRST": "on"
        }, 1, "E2E_BOOT_FIRST"),
        ({
            "E2E_BACKEND": "cpp",
            "E2E_SKIP_PRECHECK": "forbidden"
        }, 1, "E2E_SKIP_PRECHECK"),
        ({
            "E2E_BACKEND": "cpp",
            "E2E_HR_SCENE": "empty"
        }, 1, "E2E_HR_SCENE"),
        ({
            "E2E_TORRENTS": "abc"
        }, 1, "E2E_TORRENTS"),
        ({
            "E2E_TORRENTS": "0"
        }, 1, "E2E_TORRENTS"),
    ]
    for env_extra, expect_rc, label in cases:
        proc = _node_eval("await import('./tests/e2e/harness.mjs');", env_extra)
        if expect_rc == 0:
            assert proc.returncode == 0, f"{env_extra}\n{proc.stderr}"
        else:
            assert proc.returncode != 0, f"{env_extra} 应退出非 0"
            assert label in proc.stderr, f"{env_extra} 报错须点名 {label}:\n{proc.stderr}"


def test_harness_cmd_via_node():
    """行为化取导出的 HARNESS_CMD: cpp 档钉 --torrents/--port 0; python 默认档逐字 ui_harness.py 口径。"""
    js = (
        "const m = await import('./tests/e2e/harness.mjs');"
        "console.log(JSON.stringify({cmd: m.HARNESS_CMD, torrents: m.TORRENTS}));"
    )
    cpp = json.loads(_node_eval(js, {"E2E_BACKEND": "cpp"}).stdout)
    assert "scripts/cpp_ui_harness.py" in cpp["cmd"]
    assert f"--torrents {cpp['torrents']}" in cpp["cmd"]
    assert "--port 0" in cpp["cmd"]
    assert "scripts/ui_harness.py" not in cpp["cmd"]

    py = json.loads(_node_eval(js, {}).stdout)
    assert "scripts/ui_harness.py" in py["cmd"]
    assert f"--torrents {py['torrents']}" in py["cmd"]
    assert "--port 0" in py["cmd"]
    assert "scripts/cpp_ui_harness.py" not in py["cmd"]


def test_playwright_config_via_node():
    js = (
        "const c = (await import('./playwright.config.mjs')).default;"
        "console.log(JSON.stringify({ignore: c.testIgnore ?? null, match: c.testMatch ?? null,"
        " grep: c.grep ? String(c.grep) : null}));"
    )
    cpp = json.loads(_node_eval(js, {"E2E_BACKEND": "cpp"}).stdout)
    assert cpp["match"] == [
        "**/views.spec.mjs",
        "**/cpp-backend.spec.mjs",
        "**/traffic-fx-panel.spec.mjs",
        "**/traffic-source-switch.spec.mjs",
    ]
    assert cpp["grep"] == "/@fast|@cpp/"
    assert cpp["ignore"] is None

    py = json.loads(_node_eval(js, {}).stdout)
    assert py["match"] is None and py["grep"] is None
    assert py["ignore"] and "**/cpp-backend.spec.mjs" in py["ignore"]

    shard = json.loads(_node_eval(js, {"E2E_SHARD_TOTAL": "1"}).stdout)
    assert shard["ignore"] and "**/cpp-backend.spec.mjs" in shard["ignore"]
    assert "**/perf.spec.mjs" in shard["ignore"]  # shard 既有量具清单未被冲掉


def test_cpp_run_wrapper_and_package_script():
    wrapper = _read("tests/e2e/cpp-run.mjs")
    assert "E2E_BACKEND: 'cpp'" in wrapper
    assert "playwright/cli.js" in wrapper
    assert "process.exit(2)" in wrapper  # CLI 缺席明确报错

    pkg = json.loads(_read("package.json"))
    assert pkg["scripts"]["test:e2e:cpp"] == "node tests/e2e/cpp-run.mjs"


def test_no_custom_free_port_and_default_zero():
    text = _read("scripts/cpp_ui_harness.py")
    needle = "def free" + "_port("
    assert needle not in text, "scripts/ 不得另写取号实现, 复用 tests/unit/_test_ports.py"
    assert "test_ports.free_port()" in text
    assert '"--port"' in text and "default=0" in text


def test_python_default_harness_command_unchanged():
    text = _read("tests/e2e/harness.mjs")
    # python 默认档命令仍是旧 ui_harness.py 逐字口径(回退保护: 接线改动不得动默认行为)
    assert "'uv run python scripts/ui_harness.py'" in text
    assert "--port 0" in text
    assert "cmd-result" in text and "skip-precheck" in text


def test_probe_env_injected_by_cpp_harness():
    text = _read("scripts/cpp_ui_harness.py")
    assert 'env["AQB_E2E_PROBE"] = "1"' in text


def test_probe_route_gated_off_by_default():
    source = _read("src-cpp/modules/webui/src/module.cpp")
    # 门控读取点: probe_enabled() 读 getenv AQB_E2E_PROBE, 非 "1" 即关。
    assert 'std::getenv("AQB_E2E_PROBE")' in source
    lines = source.splitlines()
    gate_line = next(i for i, ln in enumerate(lines) if "if (probe_enabled())" in ln)
    route_line = next(i for i, ln in enumerate(lines) if 'add_api_route("POST", "/__harness__/traffic_stream"' in ln)
    # 路由注册处在 probe_enabled() 分支内, 产品默认不挂探针路径。
    assert gate_line < route_line
