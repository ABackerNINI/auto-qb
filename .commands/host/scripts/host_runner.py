"""host runner 入口: 引擎按 `runner = "host"` 标记以子进程调用本脚本, stdio/argv/返回码透传。

转发逻辑从 commands 引擎 run.py 迁入(计划 26-12-28-0236 2a), 引擎不再 import 包代码或改 sys.path。
本脚本所在目录即 `.commands/host/scripts`, 同目录模块可直接裸 import。

环境变量契约(引擎 -> 本入口):
  COMMANDS_RUNNER_NAME   本次派发的 runner 名("host")
  COMMANDS_RUNNER_ROOT   仓库根
  COMMANDS_RUNNER_ACTIVE 防递归标记: 本入口进程树内不得再次派发 runner 任务
  COMMANDS_RUNNER_JOB    本入口在作业内调用 `commands run` 时注入, 引擎据以本地直跑
"""
from __future__ import annotations

import argparse
import importlib
import math
import os
import re
import subprocess
import sys
import time
from pathlib import Path
from types import SimpleNamespace

STOP = 1
FAILED = 1
HOST_MARKER_PREFIX = "COMMANDS_HOST_"  # 与 host_protocol.HOST_MARKER_PREFIX 同值
HOST_SESSION_ENV = "MCP_VM_CONVERSATION_ID"  # DoubaoWork harness vendor 约定; 与 host_session.SESSION_ID_ENVS 首选同值
HOST_SESSION_ENVS = ("MCP_VM_CONVERSATION_ID", "CODEBUDDY_SESSION_ID")  # 按优先级取第一个非空; WorkBuddy 注入后者
# 等待时间块秒数(可配), 显式传参 > 本环境变量 > 默认 240; 刻意不以 COMMANDS_HOST_ 开头,
# 否则会命中 host_marker / _host_in_job / host_queue 的 COMMANDS_HOST_* 递归拒绝前缀(F20)。
HOST_WAIT_ENV = "COMMANDS_RUNNER_WAIT"
HOST_WAIT_DEFAULT = 240.0
HOST_FOLLOW_POLL_SECONDS = 0.5
HOST_FAIL_TAIL_LINES = 40
HOST_LOG_HINT = r"%LOCALAPPDATA%\commands-host\logs"
HOST_SESSION_HINT = "commands run host.session -- ensure"
_HOST_TOKEN_REL = Path(".commands") / "host" / "session.token"
_HOST_RUNNING_STATUSES = {"running", "queued", "pending", "accepted"}
_HOST_FAILED_STATUSES = {"failed", "timed_out", "interrupted", "cancelled", "canceled", "error"}
# 与引擎 run.py _RUNNER_JOB_VALUE 同形: 作业内本地执行只允许合法 job 标记, 否则 STOP 防递归(F17)。
_RUNNER_JOB_VALUE = re.compile(r"^(?:ci-local|[0-9A-Za-z]{4}-[0-9A-Za-z]{4})$")
_RUNNER_ACTIVE_ENV = "COMMANDS_RUNNER_ACTIVE"


class RunnerConfigError(RuntimeError):
    """配置/参数非法(与引擎 ConfigError 同语义, 不依赖引擎模块)。"""


class HostForwardError(RuntimeError):
    """宿主转发链路上的明确失败(code 为机器可读短码)。"""
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


def _host_in_job(environ=None) -> bool:
    """当前进程是否已在 daemon 作业内: 环境里只要出现任一 COMMANDS_HOST_* 即算(第一层防递归)。"""
    env = os.environ if environ is None else environ
    return any(str(key).startswith(HOST_MARKER_PREFIX) for key in env)


def _host_session_id(environ=None) -> str:
    """当前 harness 会话标识: 按 HOST_SESSION_ENVS 优先级取第一个非空值; 全缺失返回空串。

    DoubaoWork harness 注入 MCP_VM_CONVERSATION_ID(vendor 约定), WorkBuddy 注入 CODEBUDDY_SESSION_ID, 语义相同;
    同时存在以 DoubaoWork 为首选(既有行为), 与 host_session.current_session_id 同口径。
    """
    env = os.environ if environ is None else environ
    for key in HOST_SESSION_ENVS:
        value = str(env.get(key, "") or "").strip()
        if value:
            return value
    return ""


def _host_load_module(root: Path, filename: str):
    """加载同目录宿主模块(裸 import 与 sys.modules 同源, 便于测试打桩)。"""
    return importlib.import_module(Path(filename).stem)


def _host_restrict_token_file(root: Path, path: Path) -> None:
    """把 token 文件权限收紧到仅当前用户: 非 Windows chmod 0600; Windows 设保护性 DACL(仅当前用户 SID)。
    收紧失败直接抛错(不静默按弱权限继续)。"""
    if sys.platform != "win32":
        os.chmod(path, 0o600)
        return
    host_protocol = _host_load_module(root, "host_protocol.py")
    if host_protocol is None:
        raise HostForwardError(
            "host_package_missing",
            f"缺少宿主转发包脚本: {Path(__file__).resolve().parent / 'host_protocol.py'}",
        )
    sid = host_protocol.current_user_sid()
    import ctypes
    from ctypes import wintypes

    adv = ctypes.WinDLL("advapi32", use_last_error=True)
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    adv.ConvertStringSecurityDescriptorToSecurityDescriptorW.argtypes = [
        wintypes.LPCWSTR,
        wintypes.DWORD,
        ctypes.POINTER(wintypes.LPVOID),
        ctypes.POINTER(wintypes.DWORD),
    ]
    adv.ConvertStringSecurityDescriptorToSecurityDescriptorW.restype = wintypes.BOOL
    adv.SetFileSecurityW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.LPVOID]
    adv.SetFileSecurityW.restype = wintypes.BOOL
    k32.LocalFree.argtypes = [wintypes.LPVOID]
    k32.LocalFree.restype = wintypes.LPVOID
    sddl = f"D:P(A;;FA;;;{sid})"  # 保护性 DACL: 仅当前用户完全控制
    psd = wintypes.LPVOID()
    if not adv.ConvertStringSecurityDescriptorToSecurityDescriptorW(sddl, 1, ctypes.byref(psd), None):
        raise OSError(f"构建 token 文件安全描述符失败: {ctypes.WinError(ctypes.get_last_error())}")
    try:
        if not adv.SetFileSecurityW(str(path), 0x4, psd):  # DACL_SECURITY_INFORMATION
            raise OSError(f"收紧 token 文件 ACL 失败: {ctypes.WinError(ctypes.get_last_error())}")
    finally:
        k32.LocalFree(psd)


def _host_token_file_ensure(root: Path) -> str:
    """兜底 token 文件: 读 <root>/.commands/host/session.token, 缺失/校验失效则生成并独占落盘。"""
    path = Path(root) / _HOST_TOKEN_REL
    host_ids = _host_load_module(root, "host_ids.py")
    if host_ids is None:
        raise HostForwardError(
            "host_package_missing",
            f"缺少宿主转发包脚本: {Path(__file__).resolve().parent / 'host_ids.py'}",
        )

    def read_valid() -> str:
        # OSError 原样上抛(瞬时共享冲突/权限抖动不能当成损坏去轮换有效 token); 只有校验失败才重建。
        raw = path.read_text(encoding="utf-8").strip()
        return str(host_ids.validate_token(raw))

    if path.exists():
        try:
            return read_valid()
        except ValueError:
            pass  # 内容损坏/失效: 才落到重建
    path.parent.mkdir(parents=True, exist_ok=True)
    token = str(host_ids.new_token())
    tmp = path.with_name(f"{path.name}.tmp.{os.getpid()}.{time.time_ns()}")
    fd = -1
    try:
        # 先独占建空文件 -> 立即收紧 ACL/0600 -> 最后才写明文: 创建到收紧之间不留可读凭据
        flags = os.O_CREAT | os.O_EXCL | os.O_WRONLY | getattr(os, "O_BINARY", 0)
        fd = os.open(tmp, flags, 0o600)
        _host_restrict_token_file(root, tmp)
        data = memoryview((token + "\n").encode("utf-8"))
        while data:
            written = os.write(fd, data)
            if not written:
                raise OSError("写入 token 文件未推进")
            data = data[written:]
        os.close(fd)
        fd = -1
        try:
            os.link(tmp, path)  # 原子独占创建: 其它并发者先建出文件则抛 FileExistsError, 绝不覆盖
            return token
        except FileExistsError:
            try:
                return read_valid()  # 采用并发胜者的 token(已存在则重读校验)
            except ValueError:
                os.replace(tmp, path)  # 原文件确实损坏: 才替换重建
                return token
        except OSError:
            # 个别文件系统不支持硬链接: 已存在则重读校验(损坏才替换), 仍缺失才落盘
            if path.exists():
                try:
                    return read_valid()
                except ValueError:
                    pass
            os.replace(tmp, path)
            return token
    finally:
        if fd >= 0:
            try:
                os.close(fd)
            except OSError:
                pass
        try:
            if tmp.exists():
                tmp.unlink()
        except OSError:
            pass


def _host_ensure_token(root: Path) -> str:
    """解析当前会话 token(读取/生成)。

    主路径: 有 harness 会话标识(HOST_SESSION_ENVS 候选, DoubaoWork MCP_VM / WorkBuddy CODEBUDDY)
    时先交给 host_session.ensure_token(S3 衔接点: daemon 幂等映射会话 -> token); 模块未交付退回 token 文件。
    兜底: 无会话标识 -> <root>/.commands/host/session.token(不存在/失效时生成并原子独占写)。
    """
    session_id = _host_session_id()
    if session_id:
        session_mod = _host_load_module(root, "host_session.py")
        ensure = getattr(session_mod, "ensure_token", None) if session_mod is not None else None
        if callable(ensure):
            token = ensure(Path(root), session_id)
            if not isinstance(token, str) or not token.strip():
                # 异常文案只报类型/长度, 绝不插值 token 原值(凭据不落 stdout/会话记录)
                kind = type(token).__name__
                length = len(token) if isinstance(token, str) else 0
                raise HostForwardError(
                    "session_ensure_failed",
                    f"host_session.ensure_token 返回非法 token(类型 {kind}, 长度 {length})",
                )
            return token.strip()
    return _host_token_file_ensure(root)


def _host_process_created() -> int:
    """当前进程创建时间(Windows FILETIME ticks, 16*100ns 精度); 取不到回 0(协议允许)。"""
    try:
        if sys.platform == "win32":
            import ctypes
            from ctypes import wintypes

            class _FILETIME(ctypes.Structure):
                _fields_ = [("dwLowDateTime", wintypes.DWORD), ("dwHighDateTime", wintypes.DWORD)]

            k32 = ctypes.WinDLL("kernel32", use_last_error=True)
            k32.GetCurrentProcess.restype = wintypes.HANDLE
            k32.GetProcessTimes.argtypes = [
                wintypes.HANDLE,
                ctypes.POINTER(_FILETIME),
                ctypes.POINTER(_FILETIME),
                ctypes.POINTER(_FILETIME),
                ctypes.POINTER(_FILETIME),
            ]
            k32.GetProcessTimes.restype = wintypes.BOOL
            times = [_FILETIME() for _ in range(4)]
            if k32.GetProcessTimes(k32.GetCurrentProcess(), *[ctypes.byref(x) for x in times]):
                return (int(times[0].dwHighDateTime) << 32) | int(times[0].dwLowDateTime)
    except Exception:
        pass
    return 0


def _host_build_request(root: Path, task: SimpleNamespace, extra: list[str], token: str) -> dict:
    """组装与 host_protocol.HostRequest 完全同形的请求 dict(字段由 host_protocol 校验)。"""
    host_protocol = _host_load_module(root, "host_protocol.py")
    if host_protocol is None:
        raise HostForwardError(
            "host_package_missing",
            f"缺少宿主转发包脚本: {Path(__file__).resolve().parent / 'host_protocol.py'}",
        )
    request = host_protocol.HostRequest(
        token=token,
        cwd=str(Path(root).resolve()),
        task=task.id,
        args=tuple(extra),
        caller_pid=os.getpid(),
        caller_created=_host_process_created(),
        host_marker=host_protocol.collect_host_markers(),
    )
    return request.to_dict()


def _host_submit_request(root: Path, request: dict, *, wait_seconds: float, detach: bool) -> dict:
    """提交请求帧并取回一帧响应(S2 接缝; S3/S4 的 host_client.submit 存在时优先)。"""
    client = _host_load_module(root, "host_client.py")
    submit = getattr(client, "submit", None) if client is not None else None
    if callable(submit):
        resp = submit(request, wait_seconds=wait_seconds, detach=detach)
        if not isinstance(resp, dict):
            raise HostForwardError("bad_response", f"host_client.submit 返回非对象: {type(resp).__name__}")
        return resp
    host_protocol = _host_load_module(root, "host_protocol.py")
    if host_protocol is None:
        raise HostForwardError(
            "host_package_missing",
            f"缺少宿主转发包脚本: {Path(__file__).resolve().parent / 'host_protocol.py'}",
        )
    if detach or wait_seconds != HOST_WAIT_DEFAULT:
        # 兜底单帧往返承载不了等待块/--detach: 用户显式要求了就必须明说暂不支持, 不能静默丢选项。
        raise HostForwardError(
            "wait_unsupported",
            f"host_client 尚未交付, 兜底单帧提交不支持 --detach / 自定义等待块(仅默认 {int(HOST_WAIT_DEFAULT)}s)",
        )
    return host_protocol.pipe_roundtrip(host_protocol.default_pipe_name(), request)


def _host_wait_seconds(override=None) -> float:
    """等待时间块优先级: 显式 --host-wait > 环境变量 COMMANDS_RUNNER_WAIT > 默认 240s; 非正/非法 STOP。"""
    raw = override
    source = "参数 --host-wait"
    if raw is None:
        env_val = os.environ.get(HOST_WAIT_ENV)
        if env_val is not None and str(env_val).strip() != "":
            raw, source = env_val, f"环境变量 {HOST_WAIT_ENV}"
        else:
            return HOST_WAIT_DEFAULT
    try:
        value = float(raw)
    except (TypeError, ValueError):
        raise RunnerConfigError(f"[STOP] {source} 非法: {raw!r}(需要正数秒)")
    if not math.isfinite(value) or value <= 0:
        raise RunnerConfigError(f"[STOP] {source} 非法: {raw!r}(需要正数秒)")
    return value


def _host_cli_flags(args: argparse.Namespace, task: SimpleNamespace) -> tuple[list, bool, object]:
    """取宿主转发的引擎级选项(--detach / --host-wait): 支持写在 task 前或紧跟在 task 后;
    `--` 之后的一律算任务参数, 不偷。"""
    raw_extra = list(getattr(args, "extra", None) or [])
    detach = bool(getattr(args, "detach", False))
    wait = getattr(args, "host_wait", None)
    while raw_extra:
        head = raw_extra[0]
        if head == "--detach":
            detach, raw_extra = True, raw_extra[1:]
            continue
        if head == "--host-wait":
            if len(raw_extra) < 2:
                raise RunnerConfigError("[STOP] --host-wait 缺少秒数(例: --host-wait 30)")
            wait, raw_extra = raw_extra[1], raw_extra[2:]
            continue
        if isinstance(head, str) and head.startswith("--host-wait="):
            wait, raw_extra = head.split("=", 1)[1], raw_extra[1:]
            continue
        break
    return raw_extra, detach, wait


def _host_elapsed(resp: dict) -> float:
    try:
        return max(0.0, float(resp.get("elapsed", 0.0) or 0.0))
    except (TypeError, ValueError):
        return 0.0


def _host_tail_lines(text: str, limit: int = HOST_FAIL_TAIL_LINES) -> str:
    lines = text.rstrip("\n").splitlines()
    return "\n".join(lines[-limit:]) if len(lines) > limit else text.rstrip("\n")


def _host_render_failure(task: SimpleNamespace, resp: dict, label: str) -> int:
    job = resp.get("job") or resp.get("job_id") or "?"
    elapsed = _host_elapsed(resp)
    print(f"[FAIL] {task.id} (宿主作业 {job}, {label or 'failed'}, {elapsed:.1f}s)")
    tail = resp.get("log_tail")
    if not isinstance(tail, str) or not tail.strip():
        output = resp.get("output")
        tail = _host_tail_lines(output) if isinstance(output, str) and output.strip() else ""
    if tail.strip():
        _passthrough(tail)
    elif isinstance(resp.get("message"), str) and resp["message"]:
        print(f"  {resp['message']}")
    log_path = resp.get("log_path")
    if isinstance(log_path, str) and log_path:
        print(f"  日志: {log_path}")
    return FAILED


def _host_print_hints(code: str) -> None:
    """按拒绝码打印下一跳指引: bad_token 的成因是会话未登记, 不是没装机(指引方向错了会绕路)。"""
    if code == "bad_token":
        print(f"  会话登记: {HOST_SESSION_HINT}")
    print(f"  安装/检查: commands run host.install / host.status; 日志: {HOST_LOG_HINT}")


def _host_render_response(task: SimpleNamespace, resp: dict) -> int:
    """按响应渲染: 完成 -> 与原命令一致的输出; 未完 -> 单行 running job=…; 失败 -> 附日志尾部。"""
    if not isinstance(resp, dict):
        print(f"[STOP] {task.id}: 宿主转发响应非法(非对象)")
        return STOP
    ok = resp.get("ok")
    code = str(resp.get("code") or "")
    status = str(resp.get("status") or resp.get("state") or "").lower()
    job = resp.get("job") or resp.get("job_id") or ""
    elapsed = _host_elapsed(resp)

    if ok is False:
        is_job_outcome = bool(job) and (
            status in _HOST_FAILED_STATUSES or "rc" in resp or "log_tail" in resp or "elapsed" in resp
        )
        if is_job_outcome:
            return _host_render_failure(task, resp, status or code or "failed")
        msg = str(resp.get("message") or "守护进程拒绝请求")
        print(f"[STOP] {task.id}: 宿主转发被拒({code or 'error'}): {msg}")
        _host_print_hints(code)
        return STOP
    if ok is not True:
        print(f"[STOP] {task.id}: 宿主转发响应缺少 ok 字段")
        return STOP

    if status in _HOST_RUNNING_STATUSES or (status == "" and code in _HOST_RUNNING_STATUSES):
        if not job:
            print(f"[STOP] {task.id}: 宿主转发响应缺少 job id")
            return STOP
        print(f"running job={job} elapsed={elapsed:.1f}s")
        print(f"  作业仍在运行, 这不是命令结果; 用 commands run host.job -- log {job} 取结论")
        return 0
    if status in _HOST_FAILED_STATUSES or (status == "" and code in _HOST_FAILED_STATUSES):
        return _host_render_failure(task, resp, status or code)

    if "rc" in resp or "returncode" in resp:
        rc_raw = resp.get("rc") if "rc" in resp else resp.get("returncode")
        rc = None
        if isinstance(rc_raw, int) and not isinstance(rc_raw, bool):
            rc = rc_raw
        elif isinstance(rc_raw, str):
            text = rc_raw.strip()
            body = text[1:] if text[:1] in ("+", "-") else text
            if body.isascii() and body.isdigit():
                rc = int(text, 10)
        if rc is None:
            # 畸形 rc(含 float 截断、布尔、非纯整数字符串等)绝不按成功兜底(fail-closed)
            print(f"[STOP] {task.id}: 宿主转发响应 rc 非法(类型 {type(rc_raw).__name__})")
            return STOP
    elif status == "done":
        rc = 0  # 仅当响应明确宣告完成(status=done)且确实没带 rc 字段时才默认成功
    else:
        print(f"[STOP] {task.id}: 宿主转发响应缺少 rc 字段(且 status 不是 done)")
        return STOP
    if rc != 0:
        return _host_render_failure(task, resp, status or "failed")

    output = resp.get("output")
    if isinstance(output, str) and output.strip():
        # 内层 commands.cmd run 已按引擎契约渲染(silent_success/quiet_ok 在内层生效), 原样上屏。
        print(output.rstrip("\n"))
    elif not task.quiet_ok:
        print(f"[ok] {task.id} ({elapsed:.1f}s)")
    return 0


def _host_is_interactive(stream=None) -> bool:
    """交互终端判定: 显式 stream 查它; 否则 stdout/stderr 任一 TTY 视为人在看。"""
    targets = (sys.stdout, sys.stderr) if stream is None else (stream, )
    for target in targets:
        try:
            if bool(target.isatty()):
                return True
        except Exception:
            continue
    return False


def _host_follow(task: SimpleNamespace, root: Path, token: str, request: dict):
    """交互终端默认跟随输出: detach 提交拿 job id 后经控制帧轮询 job.log 增量打印直至终态。

    返回 int 退出码; host_client.control 不可用时返回 None(调用方回落到默认等待块路径)。
    """
    client = _host_load_module(root, "host_client.py")
    control = getattr(client, "control", None) if client is not None else None
    if not callable(control):
        return None
    resp = _host_submit_request(root, request, wait_seconds=0.0, detach=True)
    if not isinstance(resp, dict):
        print(f"[STOP] {task.id}: 宿主转发响应非法(非对象)")
        return STOP
    if resp.get("ok") is not True or not resp.get("job"):
        return _host_render_response(task, resp)
    job = str(resp["job"])
    offset = 0
    printed_any = False
    last_elapsed = _host_elapsed(resp)
    try:
        while True:
            log_resp = control("job.log", token=token, job=job, offset=offset)
            if not isinstance(log_resp, dict):
                print(f"[STOP] {task.id}: 宿主作业 {job} 日志响应非法(非对象)")
                return STOP
            if log_resp.get("ok") is not True:
                code = str(log_resp.get("code") or "error")
                msg = str(log_resp.get("message") or "拉取作业日志失败")
                print(f"[STOP] {task.id}: 宿主作业 {job} 跟随输出失败({code}): {msg}")
                return STOP
            last_elapsed = _host_elapsed(log_resp)
            content = log_resp.get("content")
            if isinstance(content, str) and content:
                sys.stdout.write(content)
                sys.stdout.flush()
                printed_any = True
            prev_offset = offset
            next_offset = log_resp.get("offset", offset)
            if isinstance(next_offset, bool) or not isinstance(next_offset, int) or next_offset < offset:
                next_offset = offset
            offset = next_offset
            status = str(log_resp.get("status") or "").lower()
            eof = log_resp.get("eof", True) is True
            if not eof:
                # F4: 作业已完成/失败但日志跨多块时, 必须继续按 offset 拉取直至 eof=True 再结算
                if offset > prev_offset or content:
                    continue
                time.sleep(HOST_FOLLOW_POLL_SECONDS)
                continue
            if status in _HOST_FAILED_STATUSES:
                print(f"[FAIL] {task.id} (宿主作业 {job}, {status}, {last_elapsed:.1f}s)")
                log_path = log_resp.get("log_path")
                if isinstance(log_path, str) and log_path:
                    print(f"  日志: {log_path}")
                return FAILED
            if status == "done":
                rc_raw = log_resp.get("rc")
                if rc_raw is None:
                    rc = 0
                elif isinstance(rc_raw, int) and not isinstance(rc_raw, bool):
                    rc = rc_raw
                else:
                    rc = None
                if rc is None:
                    print(f"[STOP] {task.id}: 宿主作业 {job} 完成但 rc 非法({type(rc_raw).__name__})")
                    return STOP
                if rc != 0:
                    print(f"[FAIL] {task.id} (宿主作业 {job}, done, {last_elapsed:.1f}s)")
                    log_path = log_resp.get("log_path")
                    if isinstance(log_path, str) and log_path:
                        print(f"  日志: {log_path}")
                    return FAILED
                if not printed_any and not task.quiet_ok:
                    print(f"[ok] {task.id} ({last_elapsed:.1f}s)")
                return 0
            if status not in _HOST_RUNNING_STATUSES:
                # F21: eof=True 且既非失败也非 done/已知运行中 → 未知终态(守护进程空状态等),
                # 立即 STOP, 不继续 sleep 轮询让调用方无限挂住。
                print(f"[STOP] {task.id}: 宿主作业 {job} 未知作业状态({status!r}) —— 停止跟随, 不再轮询")
                return STOP
            time.sleep(HOST_FOLLOW_POLL_SECONDS)
    except KeyboardInterrupt:
        print(f"\nrunning job={job} elapsed={last_elapsed:.1f}s")
        print(f"  拉取后续日志: commands run host.job -- log {job}")
        return 0
    except Exception as exc:  # noqa: BLE001
        code = getattr(exc, "code", type(exc).__name__)
        print(f"[STOP] {task.id}: 宿主作业 {job} 跟随输出中断({code}): {exc}")
        print(f"  拉取后续日志: commands run host.job -- log {job}")
        return STOP


def _host_forward(task: SimpleNamespace, root: Path, extra: list[str], *, wait_override=None, detach: bool = False) -> int:
    """透明转发入口: daemon 不可用/被拒一律明确报错, 绝不回退本地直跑。

    默认(无 --detach / 无显式 --host-wait)一律走 _host_follow 跟随到终态, 不再按 TTY 分流:
    非交互调用方(agent 工具 shell)此前落入等待块, 块到期只回一行 running job 被误当命令回执,
    这是引导缺陷的机械根因。显式 --detach / --host-wait 仍保留各自的等待块/立即返回语义。
    """
    try:
        wait_seconds = _host_wait_seconds(wait_override)
        token = _host_ensure_token(root)
        request = _host_build_request(root, task, extra, token)
        if not detach and wait_override is None:
            followed = _host_follow(task, root, token, request)
            if followed is not None:
                return followed
        resp = _host_submit_request(root, request, wait_seconds=wait_seconds, detach=detach)
    except RunnerConfigError as exc:
        print(str(exc))
        return STOP
    except Exception as exc:  # ProtocolError/HostForwardError/OSError/ImportError 等统一出口
        code = getattr(exc, "code", type(exc).__name__)
        print(f"[STOP] {task.id}: 宿主转发不可用({code}): {exc}")
        _host_print_hints(code)
        return STOP
    return _host_render_response(task, resp)


def _passthrough(out: str) -> None:
    """全文透传(与引擎输出契约同形): 空行不打印, 内容行两格缩进一个不丢。"""
    for ln in out.splitlines():
        if ln.strip():
            print(f"  {ln.rstrip()}")


def _find_root() -> Path:
    """从当前工作目录向上找 .git; 找不到报 bad_cwd(不猜)。"""
    cur = Path.cwd().resolve()
    for cand in (cur, *cur.parents):
        if (cand / ".git").exists():
            return cand
    raise HostForwardError("bad_cwd", f"找不到仓库根: 从 {cur} 向上没有 .git")


def main(argv: list[str] | None = None) -> int:
    """runner 入口: 解析原始 run argv 后走宿主转发链路, 返回码交引擎原样透传。"""
    raw = list(sys.argv[1:] if argv is None else argv)
    parser = argparse.ArgumentParser(prog="host_runner.py", description="宿主转发 runner 入口")
    parser.add_argument("task")
    parser.add_argument("extra", nargs=argparse.REMAINDER)
    parser.add_argument("--detach", action="store_true")
    parser.add_argument("--host-wait", type=float, default=None, metavar="SECONDS")
    args = parser.parse_args(raw)
    task = SimpleNamespace(id=args.task, quiet_ok=False)
    extra, detach, wait_override = _host_cli_flags(args, task)
    job = os.environ.get("COMMANDS_HOST_JOB")
    if job:
        # 已在守护进程作业内: 兼容旧版安装运行时(尚未注入 COMMANDS_RUNNER_JOB),
        # 补齐引擎通用作业标记后本地执行, 不向 daemon 二次提交(与 2a 改前内层直跑等价)。
        return _run_local(raw, job)
    if _host_in_job():
        # 第二层防递归: 作业进程树携带其它 COMMANDS_HOST_* 标记时, 拒绝向 daemon 提交。
        print(
            f"[STOP] {task.id}: 宿主转发被拒(recursion_blocked): "
            "请求携带宿主标记, 拒绝转发(防递归)"
        )
        return STOP
    root_env = os.environ.get("COMMANDS_RUNNER_ROOT")
    root = Path(root_env).resolve() if root_env else _find_root()
    try:
        return _host_forward(task, root, _extra_list(extra), wait_override=wait_override, detach=detach)
    except RunnerConfigError as exc:
        print(str(exc))
        return STOP


def _run_local(raw: list[str], job_id: str) -> int:
    """作业内本地执行: 用当前解释器调 clone 自己的 run.py 跑 `run <raw>`, 注入通用作业标记。

    F17: 先校验 job_id 符合引擎 _RUNNER_JOB_VALUE 形态(非法即 STOP, 否则内层引擎判作业标记无效
    再次派发 runner → 无限递归); 清理 COMMANDS_RUNNER_* 时必须保留 COMMANDS_RUNNER_ACTIVE 防递归标记。
    """
    if not isinstance(job_id, str) or not _RUNNER_JOB_VALUE.fullmatch(job_id.strip()):
        print(f"[STOP] 作业内本地执行失败: 非法作业标记 {job_id!r} —— 拒绝本地直跑(防递归)")
        return STOP
    root = Path(os.environ.get("COMMANDS_RUNNER_ROOT") or _find_root())
    engine = root / ".agents" / "skills" / "commands" / "scripts" / "run.py"
    if not engine.is_file():
        print(f"[STOP] 作业内本地执行失败: 找不到引擎脚本 {engine}")
        return STOP
    env = dict(os.environ)
    active = env.get(_RUNNER_ACTIVE_ENV)
    for key in [k for k in env if k.startswith("COMMANDS_RUNNER_") and k != _RUNNER_ACTIVE_ENV]:
        env.pop(key, None)
    env["COMMANDS_RUNNER_JOB"] = job_id.strip()
    if active is not None:
        env[_RUNNER_ACTIVE_ENV] = active
    try:
        proc = subprocess.run(
            [sys.executable, str(engine), "run", *raw],
            cwd=str(root),
            env=env,
            stdin=sys.stdin,
            stdout=sys.stdout,
            stderr=sys.stderr,
        )
    except OSError as exc:
        print(f"[STOP] 作业内本地执行失败: {exc}")
        return STOP
    return proc.returncode


def _extra_list(raw) -> list[str]:
    """与引擎同口径: `--` 之后原样保留, 之前剥离单个 `--` 分隔符。"""
    out = list(raw)
    if out and out[0] == "--":
        return out[1:]
    return out


if __name__ == "__main__":
    sys.exit(main())
