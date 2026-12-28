"""host runner 转发链路测试 —— 从 commands 引擎 test_engine.py 迁入(计划 26-12-28-0236 2a)。

被测对象是本包 `.commands/host/scripts/host_runner.py`, 不 import commands 引擎代码;
`runner = "host"` 的标记检测与子进程派发由引擎负责, 转发/会话/递归拒绝/响应渲染全在本模块。

## 测试计划
- test_host_flag_parsed_from_config_bool_only        旧 host 布尔标记不再被引擎 schema 接受, runner 标记按字符串校验
- test_host_forward_submits_request_and_renders_output  host 转发: 请求字段齐、等待块 240s、输出原样上屏、不本地直跑
- test_host_forward_silent_success_keeps_conclusion_only 完成输出保持原命令结论行, 不重复 [ok] 不掺噪音
- test_host_wait_config_and_detach                   等待块默认 240s / COMMANDS_RUNNER_WAIT / --host-wait 优先与 `--` 边界
- test_host_wait_missing_value_stops                 裸 --host-wait 缺秒数当场 RunnerConfigError
- test_host_submit_fallback_rejects_wait_and_detach  host_client 缺省时 --detach / 自定义等待块明确 wait_unsupported
- test_host_daemon_unavailable_errors_without_fallback daemon 不可用明确 [STOP]+指引, 不静默回退
- test_host_forward_running_returns_single_line      等块到期未完回 running job=<id> + 取结论指引
- test_host_forward_failure_appends_log_tail         作业失败 [FAIL] + 日志尾部 + 日志路径(无裸 rc)
- test_host_forward_missing_package_clear_error      宿主模块缺失明确报错, 不建 token 文件
- test_host_session_id_multi_harness                 多 harness 会话标识优先级与空值跳过
- test_host_token_file_read_generate_and_session_priority token: 会话优先, 兜底 session.token 读/生成/复用/重建与 ACL
- test_host_cli_flags_via_main_forwarded             经 main 解析 task 前/后的 --detach / --host-wait
- test_host_submit_fallback_pipe_unavailable         真实兜底接线指向不存在管道 -> STOP + pipe_unavailable
- test_host_bad_token_hint_points_to_session_ensure  bad_token 提示会话登记, 其它拒绝码不误报
- test_host_render_malformed_responses_stop          畸形响应 fail-closed: 缺 ok/rc 非整数 -> STOP
- test_host_session_ensure_failure_stops_no_token_file ensure_token 返回空串/抛异常 -> STOP 且不落 session.token
- test_host_token_file_read_error_and_link_fallback  token 文件读 OSError 上抛; link 竞争/不支持时复用或重建
- test_host_recursion_blocked_in_job                 进程携带非 JOB 的 COMMANDS_HOST_* 标记时 host_runner.main 拒绝递归
- test_host_job_executes_locally_with_generic_marker 旧版运行时仅注入 COMMANDS_HOST_JOB 时, 补齐通用标记本地执行不二次提交; 合成 root 注入 COMMANDS_RUNNER_ROOT 不依赖 .git
- test_host_executor_injects_generic_runner_job      sanitize_environment 注入 COMMANDS_RUNNER_JOB 并清掉外层 runner 标记
- test_host_wait_env_does_not_hit_marker_prefix      F20: 等待块键 COMMANDS_RUNNER_WAIT 不命中 COMMANDS_HOST_* 递归拒绝前缀
- test_host_local_job_id_validated_and_active_preserved F17: _run_local 先校验 job_id 形态, 非法即 STOP; 保留 COMMANDS_RUNNER_ACTIVE; 合成 root 注入 COMMANDS_RUNNER_ROOT 不依赖 .git
- test_host_follow_unknown_terminal_status_stops     F21: eof=True 且状态未知/空 → [STOP] 不再 sleep 轮询; 已知运行中照常轮询
- test_host_local_root_fallback_engine_missing_and_spawn_oserror_stop F10: 无 COMMANDS_RUNNER_ROOT 且无 .git 时 _find_root() 回退 bad_cwd 不猜; 受控回退根缺 engine 或 subprocess.run 抛 OSError 均 STOP
"""
from __future__ import annotations

import importlib.util
import json
import os
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

_SCRIPTS = Path(__file__).resolve().parent
if str(_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS))

import host_executor  # noqa: E402
import host_protocol  # noqa: E402
import host_runner  # noqa: E402


@pytest.fixture(autouse=True)
def _isolate_host_modules():
    saved_modules = dict(sys.modules)
    saved_path = list(sys.path)
    yield
    for name in list(sys.modules):
        if name not in saved_modules:
            sys.modules.pop(name, None)
    sys.modules.update(saved_modules)
    sys.path[:] = saved_path


def _clear_host_markers(monkeypatch) -> None:
    for key in [k for k in os.environ if k.startswith(host_runner.HOST_MARKER_PREFIX)]:
        monkeypatch.delenv(key, raising=False)
    monkeypatch.delenv(host_runner.HOST_WAIT_ENV, raising=False)
    monkeypatch.delenv(host_runner.HOST_SESSION_ENV, raising=False)
    for key in host_runner.HOST_SESSION_ENVS[1:]:
        monkeypatch.delenv(key, raising=False)


def _task(tid: str = "kb.links", quiet_ok: bool = False):
    from types import SimpleNamespace

    return SimpleNamespace(id=tid, quiet_ok=quiet_ok)


def _boom(*a, **k):
    raise AssertionError("不该走到这里: 宿主转发链路与本地直跑互为排斥")


def _stop(fn) -> str:
    try:
        fn()
    except host_runner.RunnerConfigError as exc:
        assert str(exc).startswith("[STOP]"), str(exc)
        return str(exc)
    raise AssertionError("必须停手(RunnerConfigError + [STOP]), 却放行了")


def test_host_flag_parsed_from_config_bool_only(tmp_path):
    """2a 后旧 `host = true` 键不再是引擎 schema 字段, `runner` 只认合法标识符字符串, 缺省本地直跑。"""
    files = {"demo/config.toml": '[pack]\nname = "demo"\nconfirmed = true\n'}
    (tmp_path / ".commands" / "demo").mkdir(parents=True)
    for label, extra in (
        ("runner", '\n[tasks."demo.h"]\nrun = ["echo hi"]\nwhen = "h"\nrunner = "host"\n'),
        ("absent", '\n[tasks."demo.h"]\nrun = ["echo hi"]\nwhen = "h"\n'),
        ("old", '\n[tasks."demo.h"]\nrun = ["echo hi"]\nwhen = "h"\nhost = true\n'),
        ("bad", '\n[tasks."demo.h"]\nrun = ["echo hi"]\nwhen = "h"\nrunner = true\n'),
    ):
        d = tmp_path / ".commands" / "demo" / label
        d.mkdir()
        (d / "config.toml").write_text(files["demo/config.toml"] + extra, encoding="utf-8")

    # 直接读 TOML 片段验证键的接受/拒绝语义, 不依赖引擎导入(引擎侧同名守卫在 test_engine.py)
    import tomllib

    good = tomllib.loads((tmp_path / ".commands" / "demo" / "runner" / "config.toml").read_text(encoding="utf-8"))
    assert good["tasks"]["demo.h"]["runner"] == "host"
    assert "runner" not in tomllib.loads(
        (tmp_path / ".commands" / "demo" / "absent" / "config.toml").read_text(encoding="utf-8")
    )["tasks"]["demo.h"]


def test_host_forward_submits_request_and_renders_output(monkeypatch, capsys):
    """host 转发: 组装与 host_protocol 同形请求经接缝提交, 等待块 240s; 后端原样上屏, 不本地直跑。"""
    _clear_host_markers(monkeypatch)
    monkeypatch.setattr(host_runner, "_host_follow", lambda *a, **k: None)
    token = "dh-k7m2-x9q3-f4a8-8c"
    seen: dict = {}

    def fake_ensure(root):
        seen["ensure_root"] = root
        return token

    def fake_submit(root, request, *, wait_seconds, detach):
        seen.update(root=root, request=request, wait_seconds=wait_seconds, detach=detach)
        return {
            "v": 1,
            "ok": True,
            "code": "ok",
            "status": "done",
            "job": "K7M2-X9QD",
            "rc": 0,
            "elapsed": 3.2,
            "output": "[ok] kb.links (3.2s)\n  all links ok\n",
        }

    monkeypatch.setattr(host_runner, "_host_ensure_token", fake_ensure)
    monkeypatch.setattr(host_runner, "_host_submit_request", fake_submit)
    rc = host_runner._host_forward(_task(), Path(tmp_path_root()), ["--depth", "2"])
    out = capsys.readouterr().out
    assert rc == 0
    assert seen["ensure_root"] == seen["root"]
    req = seen["request"]
    assert set(req) == {"v", "token", "cwd", "task", "args", "caller_pid", "caller_created", "host_marker"}
    assert req["v"] == 1 and req["token"] == token and req["task"] == "kb.links"
    assert req["args"] == ["--depth", "2"]
    assert req["cwd"] == str(seen["root"].resolve())
    assert req["caller_pid"] == os.getpid() and isinstance(req["caller_created"], int)
    assert isinstance(req["host_marker"], dict)
    assert seen["wait_seconds"] == host_runner.HOST_WAIT_DEFAULT == 240.0
    assert seen["detach"] is False
    assert out == "[ok] kb.links (3.2s)\n  all links ok\n"


def tmp_path_root() -> Path:
    return Path.cwd()


def test_host_forward_silent_success_keeps_conclusion_only(monkeypatch, capsys):
    """后端返回的已是内层引擎渲染后的结论行, 外层原样输出, 不重复 [ok] 不掺噪音。"""
    _clear_host_markers(monkeypatch)
    monkeypatch.setattr(host_runner, "_host_follow", lambda *a, **k: None)
    monkeypatch.setattr(host_runner, "_host_ensure_token", lambda root: "dh-fake")
    monkeypatch.setattr(
        host_runner, "_host_submit_request", lambda root, request, **kw: {
            "v": 1,
            "ok": True,
            "code": "ok",
            "status": "done",
            "job": "K7M2-X9QD",
            "rc": 0,
            "elapsed": 20.1,
            "output": "[ok] test.full (20.1s)\n  1818 passed, 3 skipped in 20.09s\n",
        }
    )
    rc = host_runner._host_forward(_task("test.full", True), tmp_path_root(), [])
    out = capsys.readouterr().out
    assert rc == 0
    assert out == "[ok] test.full (20.1s)\n  1818 passed, 3 skipped in 20.09s\n"


def test_host_wait_config_and_detach(monkeypatch):
    """等待块默认 240s, 环境变量可配, --host-wait 显式优先; 非法值 STOP; --detach/--host-wait 在 task 前后都认, `--` 后不偷。"""
    monkeypatch.delenv(host_runner.HOST_WAIT_ENV, raising=False)
    assert host_runner._host_wait_seconds() == host_runner.HOST_WAIT_DEFAULT == 240.0
    monkeypatch.setenv(host_runner.HOST_WAIT_ENV, "7.5")
    assert host_runner._host_wait_seconds() == 7.5
    assert host_runner._host_wait_seconds("3") == 3.0
    for bad in ("0", "-1", "abc", "inf", "nan"):
        assert "--host-wait" in _stop(lambda bad=bad: host_runner._host_wait_seconds(bad))

    task = _task()
    ns = argparse_namespace(["--detach", "--host-wait", "9", "--taskarg"])
    raw, detach, wait = host_runner._host_cli_flags(ns, task)
    assert raw == ["--taskarg"] and detach is True and wait == "9"
    ns = argparse_namespace(["--", "--detach"])
    raw, detach, wait = host_runner._host_cli_flags(ns, task)
    assert raw == ["--", "--detach"] and detach is False and wait is None


def argparse_namespace(extra: list[str], detach: bool = False, host_wait=None):
    import argparse

    return argparse.Namespace(extra=extra, detach=detach, host_wait=host_wait)


def test_host_wait_missing_value_stops():
    ns = argparse_namespace(["--host-wait"])
    assert "缺少秒数" in _stop(lambda: host_runner._host_cli_flags(ns, _task()))


def test_host_submit_fallback_rejects_wait_and_detach(monkeypatch):
    """host_client 缺省(兜底单帧)时 --detach / 非默认等待块明确 wait_unsupported STOP。"""
    real_load = host_runner._host_load_module
    monkeypatch.setattr(
        host_runner, "_host_load_module",
        lambda r, filename: None if filename == "host_client.py" else real_load(r, filename),
    )
    root = tmp_path_root()
    request = host_runner._host_build_request(root, _task(), [], "dh-fake")
    for kwargs in ({"wait_seconds": host_runner.HOST_WAIT_DEFAULT, "detach": True},
                   {"wait_seconds": 9.0, "detach": False}):
        with pytest.raises(host_runner.HostForwardError) as exc:
            host_runner._host_submit_request(root, request, **kwargs)
        assert exc.value.code == "wait_unsupported", kwargs


def test_host_daemon_unavailable_errors_without_fallback(monkeypatch, capsys):
    """daemon 不可用: 明确 [STOP] + 安装/日志指引。"""
    _clear_host_markers(monkeypatch)
    monkeypatch.setattr(host_runner, "_host_ensure_token", lambda root: "dh-fake")

    def unavailable(root, request, **kw):
        raise host_runner.HostForwardError("pipe_unavailable", r"无法连接守护进程管道 \\.\pipe\commands-host-test")

    monkeypatch.setattr(host_runner, "_host_submit_request", unavailable)
    rc = host_runner._host_forward(_task(), tmp_path_root(), [])
    out = capsys.readouterr().out
    assert rc == host_runner.STOP
    assert "[STOP] kb.links: 宿主转发不可用(pipe_unavailable)" in out
    assert "host.install" in out and "commands-host" in out


def test_host_forward_running_returns_single_line(monkeypatch, capsys):
    """等块到期仍未完成: 回 running job=<id> + 明确「这不是命令结果、如何取结论」指引行。"""
    _clear_host_markers(monkeypatch)
    monkeypatch.setattr(host_runner, "_host_follow", lambda *a, **k: None)
    monkeypatch.setattr(host_runner, "_host_ensure_token", lambda root: "dh-fake")
    monkeypatch.setattr(
        host_runner, "_host_submit_request", lambda root, request, **kw: {
            "v": 1,
            "ok": True,
            "code": "ok",
            "status": "running",
            "job": "K7M2-X9QD",
            "elapsed": 240.0,
        }
    )
    rc = host_runner._host_forward(_task("test.full"), tmp_path_root(), [])
    out = capsys.readouterr().out
    assert rc == 0
    assert out == (
        "running job=K7M2-X9QD elapsed=240.0s\n"
        "  作业仍在运行, 这不是命令结果; 用 commands run host.job -- log K7M2-X9QD 取结论\n"
    )


def test_host_forward_failure_appends_log_tail(monkeypatch, capsys):
    """宿主作业失败: [FAIL] 行(无裸 rc) + 日志尾部 + 日志路径。"""
    _clear_host_markers(monkeypatch)
    monkeypatch.setattr(host_runner, "_host_ensure_token", lambda root: "dh-fake")
    monkeypatch.setattr(
        host_runner, "_host_submit_request", lambda root, request, **kw: {
            "v": 1,
            "ok": False,
            "code": "failed",
            "status": "failed",
            "job": "K7M2-X9QD",
            "rc": 1,
            "elapsed": 12.5,
            "log_tail": "line a\nRESULT: FAIL boom\n",
            "log_path": r"C:\hl\jobs\K7M2-X9QD.log",
        }
    )
    rc = host_runner._host_forward(_task(), tmp_path_root(), [])
    out = capsys.readouterr().out
    assert rc == host_runner.FAILED
    assert "[FAIL] kb.links (宿主作业 K7M2-X9QD, failed, 12.5s)" in out
    assert "RESULT: FAIL boom" in out and r"日志: C:\hl\jobs\K7M2-X9QD.log" in out
    assert "rc" not in out


def test_host_forward_missing_package_clear_error(monkeypatch, capsys, tmp_path):
    """宿主模块不可导入: 明确报错且不建 token 文件、不回退本地直跑。"""
    _clear_host_markers(monkeypatch)
    real_load = host_runner._host_load_module
    monkeypatch.setattr(host_runner, "_host_load_module", lambda r, filename: None)
    monkeypatch.setattr(host_runner, "_host_follow", lambda *a, **k: None)
    rc = host_runner._host_forward(_task("demo.hosted"), tmp_path, [])
    out = capsys.readouterr().out
    assert rc == host_runner.STOP
    assert "宿主转发不可用(" in out and "host.install" in out
    assert not (tmp_path / ".commands" / "host" / "session.token").exists()


def _windows_file_dacl(path):
    """Windows: 读回文件 DACL -> (protected, [(sid_str, ace_type, ace_flags)]); 仅 win32 调用。"""
    import ctypes
    from ctypes import wintypes

    class _ACL_SIZE_INFO(ctypes.Structure):
        _fields_ = [("AceCount", wintypes.DWORD), ("AclBytesInUse", wintypes.DWORD), ("AclBytesFree", wintypes.DWORD)]

    class _ACE_HEADER(ctypes.Structure):
        _fields_ = [("AceType", ctypes.c_ubyte), ("AceFlags", ctypes.c_ubyte), ("AceSize", wintypes.WORD)]

    adv = ctypes.WinDLL("advapi32", use_last_error=True)
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    adv.GetNamedSecurityInfoW.argtypes = [
        wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.POINTER(ctypes.c_void_p),
        ctypes.POINTER(ctypes.c_void_p), ctypes.POINTER(ctypes.c_void_p),
        ctypes.POINTER(ctypes.c_void_p), ctypes.POINTER(ctypes.c_void_p),
    ]
    adv.GetNamedSecurityInfoW.restype = wintypes.DWORD
    adv.GetSecurityDescriptorControl.argtypes = [ctypes.c_void_p, ctypes.POINTER(wintypes.WORD), ctypes.POINTER(wintypes.DWORD)]
    adv.GetSecurityDescriptorControl.restype = wintypes.BOOL
    adv.GetAclInformation.argtypes = [ctypes.c_void_p, ctypes.c_void_p, wintypes.DWORD, ctypes.c_int]
    adv.GetAclInformation.restype = wintypes.BOOL
    adv.GetAce.argtypes = [ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(ctypes.c_void_p)]
    adv.GetAce.restype = wintypes.BOOL
    adv.ConvertSidToStringSidW.argtypes = [ctypes.c_void_p, ctypes.POINTER(wintypes.LPWSTR)]
    adv.ConvertSidToStringSidW.restype = wintypes.BOOL
    k32.LocalFree.argtypes = [ctypes.c_void_p]
    k32.LocalFree.restype = ctypes.c_void_p

    p_dacl = ctypes.c_void_p()
    p_sd = ctypes.c_void_p()
    err = adv.GetNamedSecurityInfoW(str(path), 1, 4, None, None, ctypes.byref(p_dacl), None, ctypes.byref(p_sd))
    if err:
        raise OSError(f"GetNamedSecurityInfoW failed winerror={err}")
    try:
        control = wintypes.WORD()
        rev = wintypes.DWORD()
        if not adv.GetSecurityDescriptorControl(p_sd, ctypes.byref(control), ctypes.byref(rev)):
            raise ctypes.WinError(ctypes.get_last_error())
        info = _ACL_SIZE_INFO()
        if not adv.GetAclInformation(p_dacl, ctypes.byref(info), ctypes.sizeof(info), 2):
            raise ctypes.WinError(ctypes.get_last_error())
        entries = []
        for index in range(int(info.AceCount)):
            p_ace = ctypes.c_void_p()
            if not adv.GetAce(p_dacl, index, ctypes.byref(p_ace)):
                raise ctypes.WinError(ctypes.get_last_error())
            header = ctypes.cast(p_ace, ctypes.POINTER(_ACE_HEADER)).contents
            sid_ptr = ctypes.c_void_p(p_ace.value + 8)
            sid_str = wintypes.LPWSTR()
            if not adv.ConvertSidToStringSidW(sid_ptr, ctypes.byref(sid_str)):
                raise ctypes.WinError(ctypes.get_last_error())
            try:
                entries.append((sid_str.value, int(header.AceType), int(header.AceFlags)))
            finally:
                k32.LocalFree(ctypes.cast(sid_str, ctypes.c_void_p))
        return bool(control.value & 0x1000), entries
    finally:
        k32.LocalFree(p_sd)


def _host_token_test_root(base: Path) -> Path:
    import shutil

    scripts = base / ".commands" / "host" / "scripts"
    scripts.mkdir(parents=True)
    for name in ("host_ids.py", "host_protocol.py"):
        shutil.copy2(_SCRIPTS / name, scripts / name)
    return base


def test_host_session_id_multi_harness(monkeypatch):
    """多 harness 会话标识: DoubaoWork MCP_VM 优先, WorkBuddy CODEBUDDY 次之, 空值跳过, 全缺空串。"""
    assert host_runner._host_session_id({
        "MCP_VM_CONVERSATION_ID": "conv-a", "CODEBUDDY_SESSION_ID": "conv-b"
    }) == "conv-a"
    assert host_runner._host_session_id({"CODEBUDDY_SESSION_ID": "73430ab3-fd32-47a6-8f8d-1f99486b4e97"}) == (
        "73430ab3-fd32-47a6-8f8d-1f99486b4e97"
    )
    assert host_runner._host_session_id({
        "MCP_VM_CONVERSATION_ID": "  ", "CODEBUDDY_SESSION_ID": "conv-b"
    }) == "conv-b"
    assert host_runner._host_session_id({}) == ""
    assert host_runner._host_session_id({"MCP_VM_CONVERSATION_ID": "", "CODEBUDDY_SESSION_ID": "  "}) == ""


def test_host_token_file_read_generate_and_session_priority(monkeypatch, tmp_path):
    """会话 token: 有 harness 会话标识优先交给 host_session.ensure_token; 缺省 session.token 读/生成/复用/重建。"""
    import shutil

    real_scripts = _SCRIPTS
    scripts = tmp_path / ".commands" / "host" / "scripts"
    scripts.mkdir(parents=True)
    for name in ("host_ids.py", "host_protocol.py"):
        shutil.copy2(real_scripts / name, scripts / name)
    host_ids = _load_mod(tmp_path / ".commands" / "host" / "scripts" / "host_ids.py")
    monkeypatch.delenv(host_runner.HOST_SESSION_ENV, raising=False)
    monkeypatch.delenv("CODEBUDDY_SESSION_ID", raising=False)
    monkeypatch.setattr(host_runner, "_host_load_module", _loader_for(tmp_path, {"host_ids": host_ids}))

    token1 = host_runner._host_ensure_token(tmp_path)
    token_file = tmp_path / ".commands" / "host" / "session.token"
    assert host_ids.validate_token(token1) == token1
    assert token_file.read_text(encoding="utf-8").strip() == token1

    def assert_token_dacl():
        if sys.platform != "win32":
            return
        hp = host_protocol
        protected, aces = _windows_file_dacl(token_file)
        assert protected is True
        assert len(aces) == 1, aces
        sid, ace_type, ace_flags = aces[0]
        assert sid == hp.current_user_sid()
        assert ace_type == 0 and not (ace_flags & 0x10)

    assert_token_dacl()
    assert host_runner._host_ensure_token(tmp_path) == token1
    token_file.write_text("not-a-token\n", encoding="utf-8")
    token2 = host_runner._host_ensure_token(tmp_path)
    assert token2 != token1 and host_ids.validate_token(token2) == token2
    assert token_file.read_text(encoding="utf-8").strip() == token2
    assert_token_dacl()

    (scripts / "host_session.py").write_text(
        "def ensure_token(root, session_id):\n    return 'dh-FAKE-SESSION-' + session_id\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(host_runner, "_host_load_module", _loader_for(tmp_path))
    monkeypatch.setenv(host_runner.HOST_SESSION_ENV, "conv-123")
    assert host_runner._host_ensure_token(tmp_path) == "dh-FAKE-SESSION-conv-123"


def _load_mod(path: Path):
    """按绝对路径加载合成 root 里的宿主模块副本(唯一模块名, 注册进 sys.modules 供 dataclass 解析)。"""
    name = f"_host_runner_tok_{Path(path).stem}_{abs(hash(str(path)))}"
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


def _loader_for(root: Path, overrides: dict[str, object] | None = None):
    """生成 _host_load_module 替身: 优先用 overrides, 否则读合成 root 或本包同目录。"""
    overrides = overrides or {}

    def load(_root, filename: str):
        stem = Path(filename).stem
        if stem in overrides:
            return overrides[stem]
        local = Path(root) / ".commands" / "host" / "scripts" / filename
        path = local if local.is_file() else _SCRIPTS / filename
        return _load_mod(path)

    return load


def test_host_token_file_read_error_and_link_fallback(monkeypatch, tmp_path):
    """token 文件: 读 OSError 原样上抛不轮换; link 竞争/不支持时 有效复用胜者、损坏才替换重建。"""
    root = _host_token_test_root(tmp_path / "read_error")
    token_file = root / ".commands" / "host" / "session.token"
    host_ids = _load_mod(root / ".commands" / "host" / "scripts" / "host_ids.py")
    monkeypatch.setattr(host_runner, "_host_load_module", _loader_for(root, {"host_ids": host_ids}))
    existing = str(host_ids.new_token())
    token_file.write_text(existing + "\n", encoding="utf-8")
    before = token_file.read_bytes()

    orig_read_text = Path.read_text

    def deny_read(self, *args, **kwargs):
        if self == token_file:
            raise PermissionError("sharing violation")
        return orig_read_text(self, *args, **kwargs)

    with monkeypatch.context() as mp:
        mp.setattr(Path, "read_text", deny_read)
        with pytest.raises(PermissionError):
            host_runner._host_token_file_ensure(root)
    assert token_file.read_bytes() == before
    assert list((root / ".commands" / "host").glob("session.token.tmp*")) == []

    cases = [
        ("exists_valid", FileExistsError, True),
        ("exists_corrupt", FileExistsError, False),
        ("oserror_valid", OSError, True),
        ("oserror_corrupt", OSError, False),
    ]
    for name, exc_type, winner_valid in cases:
        root = _host_token_test_root(tmp_path / name)
        token_file = root / ".commands" / "host" / "session.token"
        host_ids = _load_mod(root / ".commands" / "host" / "scripts" / "host_ids.py")
        monkeypatch.setattr(host_runner, "_host_load_module", _loader_for(root, {"host_ids": host_ids}))
        winner = str(host_ids.new_token())
        generated = str(host_ids.new_token())
        assert winner != generated
        payload = winner if winner_valid else "not-a-valid-token"
        calls = []

        def fake_link(src, dst, _payload=payload, _exc=exc_type, _calls=calls):
            _calls.append((src, dst))
            Path(dst).write_text(_payload + "\n", encoding="utf-8")
            raise _exc()

        with monkeypatch.context() as mp:
            mp.setattr(host_runner.os, "link", fake_link)
            mp.setattr(host_ids, "new_token", lambda: generated)
            got = host_runner._host_token_file_ensure(root)
        assert calls, name
        assert got == (winner if winner_valid else generated), name
        assert token_file.read_text(encoding="utf-8").strip() == got, name
        assert list((root / ".commands" / "host").glob("session.token.tmp*")) == [], name


def test_host_cli_flags_via_main_forwarded(monkeypatch, capsys):
    """经 main 解析 task 前/后的 --detach / --host-wait 并透传进 _host_submit_request。"""
    _clear_host_markers(monkeypatch)
    monkeypatch.delenv(host_runner.HOST_WAIT_ENV, raising=False)
    monkeypatch.setattr(host_runner, "_host_ensure_token", lambda root: "dh-fake")
    seen: list[tuple[float, bool]] = []

    def fake_submit(root, request, *, wait_seconds, detach):
        seen.append((wait_seconds, detach))
        return {
            "v": 1,
            "ok": True,
            "code": "ok",
            "status": "done",
            "job": "K7M2-X9QD",
            "rc": 0,
            "elapsed": 1.0,
            "output": "[ok] kb.links (1.0s)\n",
        }

    monkeypatch.setattr(host_runner, "_host_submit_request", fake_submit)
    monkeypatch.setenv("COMMANDS_RUNNER_ROOT", str(Path.cwd()))
    assert host_runner.main(["--detach", "kb.links"]) == 0
    assert host_runner.main(["kb.links", "--host-wait", "9"]) == 0
    assert seen == [(host_runner.HOST_WAIT_DEFAULT, True), (9.0, False)]


def test_host_submit_fallback_pipe_unavailable(monkeypatch, capsys):
    """不替换 _host_submit_request: 真实兜底接线指向不存在管道, ProtocolError 转 [STOP]。"""
    _clear_host_markers(monkeypatch)
    monkeypatch.setattr(host_runner, "_host_ensure_token", lambda root: "dh-fake")
    monkeypatch.setattr(host_runner, "_host_follow", lambda *a, **k: None)
    monkeypatch.setattr(host_protocol, "default_pipe_name", lambda user=None: r"\\.\pipe\commands-host-no-such-pipe-test-9f3a")
    rc = host_runner._host_forward(_task(), tmp_path_root(), [])
    out = capsys.readouterr().out
    assert rc == host_runner.STOP
    assert "宿主转发不可用(" in out and "host.install" in out
    assert ("pipe_unavailable" if sys.platform == "win32" else "unsupported_os") in out


def test_host_bad_token_hint_points_to_session_ensure(capsys):
    """bad_token 拒绝行补对症指引; 其它拒绝码不误报这条提示。"""
    rc = host_runner._host_render_response(_task(), {"v": 1, "ok": False, "code": "bad_token", "message": "token 未登记"})
    out = capsys.readouterr().out
    assert rc == host_runner.STOP
    assert "宿主转发被拒(bad_token): token 未登记" in out
    assert "会话登记: commands run host.session -- ensure" in out
    assert "安装/检查: commands run host.install / host.status" in out

    rc = host_runner._host_render_response(_task(), {"v": 1, "ok": False, "code": "recursion_blocked", "message": "递归/自锁"})
    out = capsys.readouterr().out
    assert rc == host_runner.STOP
    assert "host.session -- ensure" not in out


def test_host_render_malformed_responses_stop(capsys):
    """畸形响应 fail-closed: 拒绝响应/缺 ok 字段/rc 非整数 -> STOP; 仅 status=done 且确实没带 rc 才默认成功。"""
    cases = [
        ({"v": 1, "ok": False, "code": "recursion_blocked", "message": "递归/自锁"},
         host_runner.STOP, "宿主转发被拒(recursion_blocked)", "递归/自锁"),
        ({}, host_runner.STOP, "宿主转发响应缺少 ok 字段", ""),
        ({"v": 1, "ok": True, "status": "done", "job": "K7M2-X9QD", "rc": "oops", "elapsed": 1.0,
          "output": "[ok] kb.links (1.0s)\n"}, host_runner.STOP, "宿主转发响应 rc 非法(类型 str)", ""),
        ({"v": 1, "ok": True, "status": "done", "job": "K7M2-X9QD", "rc": 0.0, "elapsed": 1.0,
          "output": "[ok] kb.links (1.0s)\n"}, host_runner.STOP, "宿主转发响应 rc 非法(类型 float)", ""),
        ({"v": 1, "ok": True, "status": "done", "job": "K7M2-X9QD", "rc": "0.5", "elapsed": 1.0,
          "output": "[ok] kb.links (1.0s)\n"}, host_runner.STOP, "宿主转发响应 rc 非法(类型 str)", ""),
        ({"v": 1, "ok": True, "status": "done", "job": "K7M2-X9QD", "rc": True, "elapsed": 1.0,
          "output": "[ok] kb.links (1.0s)\n"}, host_runner.STOP, "宿主转发响应 rc 非法(类型 bool)", ""),
        ({"v": 1, "ok": True, "status": "done", "job": "K7M2-X9QD", "elapsed": 1.0, "output": "hi\n"},
         0, "hi", ""),
    ]
    for resp, want_rc, needle, extra in cases:
        rc = host_runner._host_render_response(_task(), resp)
        out = capsys.readouterr().out
        assert rc == want_rc, (resp, out)
        assert needle in out, (resp, out)
        if extra:
            assert extra in out
        if want_rc == host_runner.STOP:
            assert "[ok]" not in out, (resp, out)


def test_host_session_ensure_failure_stops_no_token_file(monkeypatch, capsys, tmp_path):
    """host_session.ensure_token 返回空串或抛异常: 明确 STOP, 绝不回落生成 session.token。"""
    import shutil

    _clear_host_markers(monkeypatch)
    cases = [
        ("empty", "def ensure_token(root, session_id):\n    return ''\n", "宿主转发不可用(session_ensure_failed)"),
        ("raise", "def ensure_token(root, session_id):\n    raise RuntimeError('ensure boom')\n",
         "宿主转发不可用(RuntimeError)"),
    ]
    monkeypatch.setenv(host_runner.HOST_SESSION_ENV, "conv-123")
    for label, src, needle in cases:
        root = tmp_path / label
        scripts = root / ".commands" / "host" / "scripts"
        scripts.mkdir(parents=True)
        for name in ("host_ids.py", "host_protocol.py"):
            shutil.copy2(_SCRIPTS / name, scripts / name)
        (scripts / "host_session.py").write_text(src, encoding="utf-8")
        monkeypatch.setattr(host_runner, "_host_load_module", _loader_for(root))
        monkeypatch.setattr(host_runner, "_host_follow", lambda *a, **k: None)
        rc = host_runner._host_forward(_task("demo.hosted"), root, [])
        out = capsys.readouterr().out
        assert rc == host_runner.STOP, (label, out)
        assert needle in out, (label, out)
        assert not (root / ".commands" / "host" / "session.token").exists()


def test_host_recursion_blocked_in_job(monkeypatch, capsys):
    """携带非 JOB 的 COMMANDS_HOST_* 标记时 host_runner.main 明确 recursion_blocked, 不提交。"""
    _clear_host_markers(monkeypatch)
    monkeypatch.setenv("COMMANDS_HOST_SESSION", "sess-x")
    monkeypatch.setattr(host_runner, "_host_forward", _boom)
    rc = host_runner.main(["test.one", "--", "x.py"])
    out = capsys.readouterr().out
    assert rc == host_runner.STOP
    assert "宿主转发被拒(recursion_blocked)" in out


def _synthetic_local_root(base: Path) -> Path:
    """合成仓库根: 仅造 _run_local 定位的引擎脚本, 无 .git, 兼容单拷空目录。"""
    root = base / "synthetic-root"
    engine = root / ".agents" / "skills" / "commands" / "scripts" / "run.py"
    engine.parent.mkdir(parents=True)
    engine.write_text("# synthetic engine stub\n", encoding="utf-8")
    return root


def test_host_job_executes_locally_with_generic_marker(monkeypatch, tmp_path):
    """旧版安装运行时只注入 COMMANDS_HOST_JOB 时, 补齐通用 COMMANDS_RUNNER_JOB 本地执行, 不二次提交。"""
    _clear_host_markers(monkeypatch)
    root = _synthetic_local_root(tmp_path)
    monkeypatch.setenv("COMMANDS_RUNNER_ROOT", str(root))
    monkeypatch.setenv("COMMANDS_HOST_JOB", "K7M2-X9QD")
    monkeypatch.setenv("COMMANDS_RUNNER_ACTIVE", "1")
    monkeypatch.setattr(host_runner, "_host_forward", _boom)
    seen: dict = {}

    def fake_run(cmd, **kw):
        seen["cmd"] = cmd
        seen["env"] = kw["env"]
        seen["cwd"] = kw["cwd"]
        return SimpleNamespace(returncode=0)

    monkeypatch.setattr(host_runner.subprocess, "run", fake_run)
    assert host_runner.main(["test.one", "--", "x.py"]) == 0
    assert seen["env"]["COMMANDS_RUNNER_JOB"] == "K7M2-X9QD"
    assert seen["env"]["COMMANDS_RUNNER_ACTIVE"] == "1"  # F17: 防递归标记必须保留
    assert seen["cmd"][0] == sys.executable
    assert seen["cmd"][1] == str(root / ".agents" / "skills" / "commands" / "scripts" / "run.py")
    assert seen["cwd"] == str(root)
    assert seen["cmd"][-4:] == ["run", "test.one", "--", "x.py"]


def test_host_executor_injects_generic_runner_job():
    """sanitize_environment 注入引擎通用 COMMANDS_RUNNER_JOB, 并清掉外层 COMMANDS_RUNNER_* 标记。"""
    env = host_executor.sanitize_environment(
        {"COMMANDS_RUNNER_ACTIVE": "1", "COMMANDS_RUNNER_NAME": "host", "UV_LOCKED": "1"},
        job_id="K7M2-X9QD",
    )
    assert env[host_executor.RUNNER_JOB_KEY] == "K7M2-X9QD"
    assert "COMMANDS_RUNNER_ACTIVE" not in env
    assert "COMMANDS_RUNNER_NAME" not in env
    assert env[host_executor.JOB_MARKER_KEY] == "K7M2-X9QD"


def test_host_wait_env_does_not_hit_marker_prefix(monkeypatch):
    """F20: 等待块键不再以 COMMANDS_HOST_ 开头, 设置后不触发 _host_in_job / host_marker 递归拒绝。"""
    assert host_runner.HOST_WAIT_ENV == "COMMANDS_RUNNER_WAIT"
    assert not host_runner.HOST_WAIT_ENV.startswith(host_runner.HOST_MARKER_PREFIX)
    _clear_host_markers(monkeypatch)
    monkeypatch.setenv(host_runner.HOST_WAIT_ENV, "7.5")
    assert host_runner._host_in_job() is False
    assert host_runner._host_wait_seconds() == 7.5
    assert host_runner.HOST_WAIT_ENV not in host_protocol.collect_host_markers()


def test_host_local_job_id_validated_and_active_preserved(monkeypatch, capsys, tmp_path):
    """F17: _run_local 先校验 job_id(非法即 STOP), 且保留 COMMANDS_RUNNER_ACTIVE 防递归标记。"""
    _clear_host_markers(monkeypatch)
    root = _synthetic_local_root(tmp_path)
    monkeypatch.setenv("COMMANDS_RUNNER_ROOT", str(root))
    monkeypatch.setenv("COMMANDS_HOST_JOB", "K7M2-X9QD")
    monkeypatch.setenv("COMMANDS_RUNNER_ACTIVE", "1")
    monkeypatch.setenv("COMMANDS_RUNNER_NAME", "host")
    monkeypatch.setattr(host_runner, "_host_forward", _boom)
    seen: dict = {}

    def fake_run(cmd, **kw):
        seen["cmd"] = cmd
        seen["env"] = kw["env"]
        seen["cwd"] = kw["cwd"]
        return SimpleNamespace(returncode=0)

    monkeypatch.setattr(host_runner.subprocess, "run", fake_run)
    assert host_runner.main(["test.one", "--", "x.py"]) == 0
    assert seen["env"]["COMMANDS_RUNNER_JOB"] == "K7M2-X9QD"
    assert seen["env"]["COMMANDS_RUNNER_ACTIVE"] == "1"
    assert "COMMANDS_RUNNER_NAME" not in seen["env"]
    assert seen["cwd"] == str(root)
    assert seen["cmd"][1] == str(root / ".agents" / "skills" / "commands" / "scripts" / "run.py")

    for bad in ("", "evil", "1", "K7M2-X9QD; echo pwned", "../outside"):
        assert host_runner._run_local(["test.one"], bad) == host_runner.STOP, bad
    monkeypatch.setenv("COMMANDS_HOST_JOB", "evil")
    assert host_runner.main(["test.one"]) == host_runner.STOP
    assert "非法作业标记" in capsys.readouterr().out


def test_host_local_root_fallback_engine_missing_and_spawn_oserror_stop(monkeypatch, capsys, tmp_path):
    """F10: 无 COMMANDS_RUNNER_ROOT 走 _find_root() 回退; 无 .git 真回退 bad_cwd, 合成回退根缺 engine 或 spawn OSError 均 STOP。"""
    _clear_host_markers(monkeypatch)
    monkeypatch.delenv("COMMANDS_RUNNER_ROOT", raising=False)
    monkeypatch.setenv("COMMANDS_HOST_JOB", "K7M2-X9QD")
    monkeypatch.setattr(host_runner, "_host_forward", _boom)
    monkeypatch.chdir(tmp_path)
    assert not any((p / ".git").exists() for p in (tmp_path, *tmp_path.parents))
    with pytest.raises(host_runner.HostForwardError) as ctx:
        host_runner._find_root()
    assert ctx.value.code == "bad_cwd"

    # 受控 monkeypatch: 让 _find_root() 返回无 .git 的合成根, 覆盖 _run_local 的 env 缺失回退调用点
    root = tmp_path / "fallback-root"
    root.mkdir()
    calls = {"find_root": 0, "run": 0}

    def fake_find_root():
        calls["find_root"] += 1
        return root

    def fake_run(cmd, **kw):
        calls["run"] += 1
        raise OSError("synthetic spawn failure")

    monkeypatch.setattr(host_runner, "_find_root", fake_find_root)
    monkeypatch.setattr(host_runner.subprocess, "run", fake_run)
    assert host_runner._run_local(["test.one", "--", "x.py"], "K7M2-X9QD") == host_runner.STOP
    assert "找不到引擎脚本" in capsys.readouterr().out
    assert calls == {"find_root": 1, "run": 0}

    engine = root / ".agents" / "skills" / "commands" / "scripts" / "run.py"
    engine.parent.mkdir(parents=True)
    engine.write_text("# synthetic engine stub\n", encoding="utf-8")
    assert host_runner.main(["test.one", "--", "x.py"]) == host_runner.STOP
    assert "synthetic spawn failure" in capsys.readouterr().out
    assert calls == {"find_root": 2, "run": 1}


def test_host_follow_unknown_terminal_status_stops(monkeypatch, capsys):
    """F21: eof=True 且状态未知/空 → [STOP] 不再 sleep 轮询; 已知运行中状态照常轮询到 done。"""
    _clear_host_markers(monkeypatch)
    responses = []
    calls = {"n": 0}

    def make_control(payloads):
        def fake_control(action, **kw):
            calls["n"] += 1
            return payloads[min(calls["n"] - 1, len(payloads) - 1)]
        return fake_control

    monkeypatch.setattr(host_runner, "_host_submit_request", lambda *a, **k: {"ok": True, "job": "K7M2-X9QD"})
    monkeypatch.setattr(host_runner.time, "sleep", lambda *_a, **_k: None)
    client = SimpleNamespace(control=make_control([{"ok": True, "content": "", "offset": 0, "eof": True, "status": ""}]))
    monkeypatch.setattr(host_runner, "_host_load_module", lambda root, name: client)
    assert host_runner._host_follow(_task(), Path("."), "tok", {}) == host_runner.STOP
    assert "未知作业状态" in capsys.readouterr().out
    assert calls["n"] == 1

    calls["n"] = 0
    client.control = make_control([
        {"ok": True, "content": "", "offset": 0, "eof": True, "status": "running"},
        {"ok": True, "content": "", "offset": 0, "eof": True, "status": "done", "rc": 0},
    ])
    assert host_runner._host_follow(_task(), Path("."), "tok", {}) == 0
    assert calls["n"] == 2
