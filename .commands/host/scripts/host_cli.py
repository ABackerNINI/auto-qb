"""宿主转发 S4 命令面与 CLI: host.status / host.queue / host.job(log|list|cancel) / host.session(ensure|list|end)。

设计约束(计划 26-12-17-0842 §3.3 / §3.5 / §4 S4):
 - 队列/作业/状态操作一律经命名管道控制帧访问 daemon(host_client.control, 复用离线拉起/重连/错误映射),
   不绕过 daemon 直接改内存队列或作业存储。
 - 作业 id 解析严格限当前会话: 精确命中才采用; 未命中只列当前会话内近似候选(编辑距离 <= 2 / 唯一前缀,
     最多 3 条), 不自动采用; 支持 --last 取当前会话最近一条作业。
 - 会话标识来源与 token 复用 host_session / host_state: 主路径 MCP_VM_CONVERSATION_ID 幂等映射;
   无标识时用 clone 内兜底 token 文件 <root>/.commands/host/session.token(原子写 + 限权)。
 - 退出码 0 成功 / 1 失败; 失败输出 [STOP] + 原因(近似候选最多 3 条)。
"""
from __future__ import annotations

import argparse
import os
import sys
from datetime import datetime
from pathlib import Path

_DIR = Path(__file__).resolve().parent
if str(_DIR) not in sys.path:
    sys.path.insert(0, str(_DIR))

import host_client  # noqa: E402
import host_ids  # noqa: E402
import host_install  # noqa: E402
import host_protocol  # noqa: E402
import host_session  # noqa: E402
from host_ids import IdentifierError  # noqa: E402
from host_state import SessionStore, StateError  # noqa: E402

OK = 0
FAILED = 1
HOST_INSTALL_HINT = "commands run host.install"
HOST_SESSION_HINT = "commands run host.session -- ensure"
HOST_LOG_HINT = r"%LOCALAPPDATA%\commands-host\logs"
MAX_CANDIDATES = host_ids.MAX_CANDIDATES
PIPE_FALLBACK_CODES = frozenset({"pipe_unavailable", "unsupported_os"})
# 客户端/传输层失败码(管道不可达或协议坏帧): 只有这些才算守护进程离线;
# 其余 ok!=True 是守护进程已应答的拒绝(如 bad_token), 谎报 offline 会把排障带偏
HOST_TRANSPORT_CODES = frozenset({
    "pipe_unavailable", "unsupported_os", "pipe_owner_mismatch", "pipe_owner_check_failed",
    "pipe_peer_check_failed", "io_error", "bad_response", "bad_request",
    "bad_json", "truncated_frame", "frame_too_large", "write_failed", "empty_response",
    "unsupported_version",
})


def _utf8_stdio() -> None:
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if callable(reconfigure):
            try:
                reconfigure(encoding="utf-8", errors="replace")
            except (OSError, ValueError):
                pass


def _find_root() -> Path:
    """当前 clone 仓库根: 优先脚本所在包的上三级(<root>/.commands/host/scripts/host_cli.py)。"""
    root = Path(__file__).resolve().parents[3]
    if (root / ".commands").is_dir():
        return root
    cur = Path.cwd().resolve()
    for candidate in (cur, *cur.parents):
        if (candidate / ".commands").is_dir():
            return candidate
    return root


def _control(op: str, *, allow_start: bool = True, **fields) -> dict:
    """经 host_client 发控制帧; 客户端错误转统一错误响应 dict, 便于按同一路径渲染。"""
    try:
        resp = host_client.control(op, allow_start=allow_start, **fields)
    except host_client.HostClientError as exc:
        return {"ok": False, "code": exc.code, "message": str(exc)}
    if not isinstance(resp, dict):
        return {"ok": False, "code": "bad_response", "message": f"守护进程响应非对象: {type(resp).__name__}"}
    return resp


def _print_control_error(command: str, resp: dict) -> int:
    code = str(resp.get("code") or "error")
    message = str(resp.get("message") or "宿主守护进程请求失败")
    print(f"[STOP] {command}: {message}" + (f" ({code})" if code and code != "ok" else ""))
    candidates = resp.get("candidates")
    if isinstance(candidates, list) and candidates:
        shown = [str(c) for c in candidates[:MAX_CANDIDATES]]
        print("  近似候选(当前会话, 未自动采用): " + ", ".join(shown))
    if code == "unsupported_os":
        print("  NEXT: 宿主守护进程管道仅支持 Windows; 其它平台会话登记在本地数据目录")
    elif code == "pipe_unavailable":
        print(f"  NEXT: 安装/检查 `{HOST_INSTALL_HINT}` / `commands run host.status`; 日志: {HOST_LOG_HINT}")
    elif code == "bad_token":
        print(f"  NEXT: 会话登记 `{HOST_SESSION_HINT}`")
    return FAILED


def _current_token(root: Path) -> str:
    """取当前调用面会话 token(主路径 harness 会话标识; 兜底 clone token 文件并登记)。"""
    record = host_session.ensure_current_session(root)
    token = record.get("token")
    if not isinstance(token, str) or not token:
        raise StateError("session_invalid", "当前会话记录缺少 token")
    return token


def _fmt_ts(value) -> str:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return "-"
    try:
        return datetime.fromtimestamp(float(value)).astimezone().isoformat(timespec="seconds")
    except (OverflowError, OSError, ValueError):
        return str(value)


def _require_current_token(command: str) -> str | None:
    root = _find_root()
    try:
        return _current_token(root)
    except (StateError, IdentifierError, OSError) as exc:
        print(f"[STOP] {command}: 无法解析当前会话 token: {exc}")
        return None


# ------------------------------------------------------------------ 安装状态与 host.status

def _install_info(install_dir=None) -> dict:
    """读取安装状态(只读); 任何异常降级为展示用快照, 不影响 status 主流程。"""
    try:
        return host_install.inspect_install(install_dir)
    except Exception as exc:  # noqa: BLE001
        return {
            "install_root": str(install_dir or host_install.default_install_dir()),
            "data_dir": "-",
            "installed": False,
            "version": None,
            "source_version": host_install.RUNTIME_VERSION,
            "runtime_state": "unknown",
            "task_state": "unknown",
            "error": f"{type(exc).__name__}: {exc}",
        }


def _print_install_info(info: dict) -> None:
    state = str(info.get("runtime_state") or "unknown")
    version = info.get("version") or "-"
    source_version = info.get("source_version") or host_install.RUNTIME_VERSION
    task_state = str(info.get("task_state") or "unknown")
    print(f"install_root={info.get('install_root', '-')} data_dir={info.get('data_dir', '-')}")
    print(
        f"installed={'yes' if info.get('installed') else 'no'} version={version} "
        f"source_version={source_version} runtime={state} task={task_state}"
    )
    # 增量行在 active_version / versions_kept / layout 任一存在时都打印, 含 layout 与降级提示(F10)
    if info.get("active_version") or info.get("versions_kept") or info.get("layout"):
        parts = []
        if info.get("active_version"):
            parts.append(f"active_version={info['active_version']}")
        kept = info.get("versions_kept") or []
        parts.append(f"versions_kept={','.join(str(x) for x in kept) or '-'}")
        if info.get("layout"):
            parts.append(f"layout={info['layout']}")
        print(" ".join(parts))
    if info.get("layout") == "versioned" and not info.get("active_version"):
        print("install_note=活动版本指针不可用, 已降级显示保留版本目录; 请核查 current 或重跑 `commands run host.install`")
    if info.get("installed") and info.get("task_state") == "present":
        # 兼容旧任务裸命令名(pythonw.exe/python3)靠 PATH 解析, 跳过存在性判断; 新任务为绝对路径。
        # 只报 task_current=False 无从下手, 先说明最可能的两个真实原因并给重装指引
        task_command = str(info.get("task_command") or "")
        bare_command = bool(task_command) and os.path.basename(task_command) == task_command
        if not bare_command and info.get("task_python_exists") is False:
            print(
                "task_note=计划任务固化的解释器已不存在"
                f"({info.get('task_command') or '-'}); 请重跑 `commands run host.install` 重建计划任务"
            )
        elif info.get("task_current") is False:
            print("task_note=计划任务签名与当前安装不一致; 重跑 `commands run host.install` 可更新")
    if info.get("error"):
        print(f"install_note={info.get('error')}")


def cmd_status(install_dir=None) -> int:
    info = _install_info(install_dir)
    _print_install_info(info)
    pipe_name = host_protocol.default_pipe_name()
    token = _require_current_token("host.status")
    if token is None:
        print(f"pipe={pipe_name} state=offline")
        return FAILED
    resp = _control("status", token=token)
    if resp.get("ok") is not True:
        code = str(resp.get("code") or "")
        print(f"pipe={pipe_name} " + ("state=offline" if code in HOST_TRANSPORT_CODES else "state=online token=rejected"))
        return _print_control_error("host.status", resp)
    print(f"pipe={pipe_name} state=online")
    queue = resp.get("queue") if isinstance(resp.get("queue"), dict) else {}
    running = queue.get("running") or []
    queued = queue.get("queued") or []
    print(
        f"daemon=online protocol={resp.get('protocol_version', resp.get('v', '?'))} "
        f"runtime_version={resp.get('runtime_version', '-')} pid={resp.get('daemon_pid', '?')}"
    )
    print(
        f"concurrency={queue.get('concurrency', resp.get('concurrency', '?'))} "
        f"job_max_seconds={resp.get('job_max_seconds', '?')} "
        f"jobs_active={len(resp.get('active_jobs') or [])} jobs_total={resp.get('jobs_total', 0)} "
        f"sessions_active={resp.get('sessions_active', 0)}"
    )
    print("running=" + (",".join(str(x) for x in running) if running else "-"))
    print("queued=" + (",".join(str(x) for x in queued) if queued else "-"))
    if resp.get("data_dir"):
        print(f"data_dir={resp['data_dir']}")
    return OK


def cmd_install(install_dir=None, *, force: bool = False) -> int:
    try:
        result = host_install.install(install_dir, force=force)
    except host_install.InstallError as exc:
        print(f"[STOP] host.install: {exc}" + (f" ({exc.code})" if exc.code else ""))
        return FAILED
    except OSError as exc:
        print(f"[STOP] host.install: {type(exc).__name__}: {exc}")
        return FAILED
    previous = result.get("previous_version")
    version_text = str(result.get("runtime_version") or host_install.RUNTIME_VERSION)
    if result.get("runtime_changed"):
        runtime_text = "updated"
        if previous and previous != version_text:
            version_text += f" (from {previous})"
    else:
        runtime_text = "unchanged"
    print(
        f"install_root={result.get('install_root', '-')} runtime_dir={result.get('runtime_dir', '-')} "
        f"data_dir={result.get('data_dir', '-')}"
    )
    print(f"runtime={runtime_text} version={version_text}")
    if result.get("task_skipped"):
        print(f"task={host_install.TASK_NAME} skipped ({result.get('task_skip_reason') or 'unsupported_os'})")
    elif result.get("task_registered"):
        print(f"task={host_install.TASK_NAME} registered")
    else:
        print(f"task={host_install.TASK_NAME} unchanged")
    if result.get("daemon_started"):
        daemon_state = "started"
    elif result.get("daemon_running"):
        daemon_state = "running"
    else:
        daemon_state = "offline"
    print(f"daemon={daemon_state}")
    # F5: 只有真的尝试过拉起才说「启动失败」, 否则别谎报
    if result.get("daemon_start_attempted") and not result.get("daemon_started"):
        print(f"[WARN] 计划任务已就绪但立即启动失败; 下次登录或命令调用时会自动拉起 {host_install.TASK_NAME}")
    elif not result.get("daemon_start_attempted") and daemon_state == "offline":
        print("[WARN] 守护进程未运行且本次未尝试启动(计划任务缺失或系统不支持计划任务)")
    if result.get("interpreter_warning"):
        print(f"[WARN] {result['interpreter_warning']}")
    return OK


def cmd_uninstall(install_dir=None, *, purge_data: bool = False) -> int:
    try:
        result = host_install.uninstall(install_dir, purge_data=purge_data)
    except host_install.InstallError as exc:
        print(f"[STOP] host.uninstall: {exc}" + (f" ({exc.code})" if exc.code else ""))
        return FAILED
    except OSError as exc:
        print(f"[STOP] host.uninstall: {type(exc).__name__}: {exc}")
        return FAILED
    if result.get("delegated"):
        # 委托路径: 安装目录那份代码的卸载输出原样透传, 不重复打印本地摘要;
        # 子进程无控制台输出(如 pythonw.exe)时回落到本地摘要, 由 result 字段保证口径一致
        output = str(result.get("delegate_output") or "").strip()
        if output:
            print(output)
            return OK
    runtime_text = "removed" if result.get("runtime_removed") else "absent"
    if result.get("task_state") == "unsupported":
        task_text = "skipped (unsupported_os)"
    elif result.get("task_removed"):
        task_text = "removed"
    elif result.get("task_state") == "unknown":
        task_text = "unknown"
    else:
        task_text = "absent"
    print(
        f"install_root={result.get('install_root', '-')} runtime={runtime_text} "
        f"marker={'removed' if result.get('marker_removed') else 'absent'} "
        f"task={host_install.TASK_NAME} {task_text} "
        f"data={result.get('data_state', 'preserved')} data_dir={result.get('data_dir', '-')}"
    )
    # 增量字段: 规范路径全集删除结果(旧字段与语义完全保留)
    if result.get("current_removed") or result.get("versions_removed"):
        print(
            f"current={'removed' if result.get('current_removed') else 'absent'} "
            f"versions={'removed' if result.get('versions_removed') else 'absent'}"
        )
    if result.get("purged_dirs"):
        print("purged=" + ",".join(str(p) for p in result["purged_dirs"]))
    if result.get("root_missing"):
        print("[WARN] 安装目录不存在: 未清理运行时/版本标识, 仅核查了计划任务")
    if result.get("task_note"):
        print(f"[WARN] {result['task_note']}")
    if result.get("marker_error"):
        print(f"[WARN] 版本标识无法读取, 已按降级策略处理: {result['marker_error']}")
    return OK


def _print_queue_jobs(jobs: list) -> None:
    if not jobs:
        print("  (队列为空)")
        return
    for job in jobs:
        if not isinstance(job, dict):
            continue
        args = job.get("args") or []
        task = str(job.get("task") or "")
        if args:
            task = task + " " + " ".join(str(a) for a in args)
        print(
            f"  {str(job.get('status') or '?'):<7} {job.get('id', '?')}  {task}  "
            f"session={job.get('session_id', '?')}  root={job.get('root', '?')}"
        )


def cmd_queue() -> int:
    token = _require_current_token("host.queue")
    if token is None:
        return FAILED
    resp = _control("queue", token=token)
    if resp.get("ok") is not True:
        return _print_control_error("host.queue", resp)
    queue = resp.get("queue") if isinstance(resp.get("queue"), dict) else {}
    jobs = resp.get("jobs") if isinstance(resp.get("jobs"), list) else []
    print(
        f"concurrency={queue.get('concurrency', '?')} "
        f"running={queue.get('running_count', 0)} queued={queue.get('queued_count', 0)}"
    )
    _print_queue_jobs(jobs)
    return OK


# ------------------------------------------------------------------ host.job


def _print_job_rows(jobs: list) -> None:
    if not jobs:
        print("(当前会话没有作业)")
        return
    for job in jobs:
        if not isinstance(job, dict):
            continue
        args = job.get("args") or []
        task = str(job.get("task") or "")
        if args:
            task = task + " " + " ".join(str(a) for a in args)
        rc = job.get("rc")
        rc_text = "-" if rc is None else str(rc)
        try:
            elapsed = float(job.get("elapsed") or 0.0)
        except (TypeError, ValueError):
            elapsed = 0.0
        print(
            f"{job.get('id', '?')}  {str(job.get('status') or '?')}  {task}  "
            f"rc={rc_text}  elapsed={elapsed:.1f}s"
        )


def cmd_job_list(*, last_only: bool = False) -> int:
    root = _find_root()
    try:
        token = _current_token(root)
    except (StateError, IdentifierError, OSError) as exc:
        print(f"[STOP] host.job list: 无法解析当前会话 token: {exc}")
        return FAILED
    resp = _control("job.list", token=token)
    if resp.get("ok") is not True:
        return _print_control_error("host.job", resp)
    jobs = resp.get("jobs") if isinstance(resp.get("jobs"), list) else []
    if last_only:
        jobs = jobs[:1]
    _print_job_rows(jobs)
    return OK


def _validate_job_ref(command: str, job: str | None, last: bool) -> tuple[str, bool] | None:
    job_text = (job or "").strip()
    if last and job_text:
        print(f"[STOP] {command}: 作业 id 与 --last 只能二选一")
        return None
    if not last and not job_text:
        print(f"[STOP] {command}: 需要作业 id 或 --last")
        return None
    return job_text, bool(last)


def cmd_job_log(job: str | None = None, *, last: bool = False) -> int:
    ref = _validate_job_ref("host.job log", job, last)
    if ref is None:
        return FAILED
    job_text, use_last = ref
    root = _find_root()
    try:
        token = _current_token(root)
    except (StateError, IdentifierError, OSError) as exc:
        print(f"[STOP] host.job log: 无法解析当前会话 token: {exc}")
        return FAILED
    resp = _control("job.log", token=token, job=job_text, last=use_last, offset=0)
    if resp.get("ok") is not True:
        return _print_control_error("host.job", resp)
    resolved_job = str(resp.get("job") or "")
    if not resolved_job:
        print("[STOP] host.job log: 守护进程响应缺少作业 id")
        return FAILED
    offset = 0
    current = resp
    while True:
        content = current.get("content")
        if isinstance(content, str) and content:
            sys.stdout.write(content)
            sys.stdout.flush()
        next_offset = current.get("offset", offset)
        if isinstance(next_offset, bool) or not isinstance(next_offset, int) or next_offset < offset:
            next_offset = offset
        if current.get("eof", True) is True:
            break
        if next_offset <= offset and not content:
            break
        offset = next_offset
        current = _control("job.log", token=token, job=resolved_job, last=False, offset=offset)
        if current.get("ok") is not True:
            return _print_control_error("host.job", current)
    return OK


def cmd_job_cancel(job: str | None = None, *, last: bool = False) -> int:
    ref = _validate_job_ref("host.job cancel", job, last)
    if ref is None:
        return FAILED
    job_text, use_last = ref
    root = _find_root()
    try:
        token = _current_token(root)
    except (StateError, IdentifierError, OSError) as exc:
        print(f"[STOP] host.job cancel: 无法解析当前会话 token: {exc}")
        return FAILED
    resp = _control("job.cancel", token=token, job=job_text, last=use_last)
    if resp.get("ok") is not True:
        return _print_control_error("host.job", resp)
    print(f"cancelled job={resp.get('job', '')}")
    return OK


# ------------------------------------------------------------------ host.session


def cmd_session_ensure() -> int:
    root = _find_root()
    sid = host_session.current_session_id()
    # 能走管道就不绕过 daemon(allow_start=False: 离线立即回落本地登记, 不等 schtasks 拉起)
    if sid:
        resp = _control("session.ensure", allow_start=False, root=str(root), session_id=sid)
        if resp.get("ok") is True:
            info = resp.get("session_info") if isinstance(resp.get("session_info"), dict) else {}
            print(f"session={resp.get('session', info.get('id', ''))}")
            print(f"token={resp.get('token', info.get('token', ''))}")
            print(f"root={resp.get('root', info.get('root', ''))}")
            return OK
        if resp.get("code") not in PIPE_FALLBACK_CODES:
            return _print_control_error("host.session ensure", resp)
    try:
        record = host_session.ensure_current_session(root)
    except (StateError, IdentifierError, OSError) as exc:
        print(f"[STOP] host.session ensure: 无法建立/恢复会话: {exc}")
        return FAILED
    print(f"session={record.get('id', '')}")
    print(f"token={record.get('token', '')}")
    print(f"root={record.get('root', '')}")
    return OK


def _print_session_row(session: dict) -> None:
    line = (
        f"{session.get('id', '?')}  root={session.get('root', '?')}  "
        f"created={_fmt_ts(session.get('created_at'))}  last_used={_fmt_ts(session.get('last_used_at'))}"
    )
    if session.get("ended_at") is not None:
        line += f"  ended={_fmt_ts(session.get('ended_at'))}  reason={session.get('end_reason') or '?'}"
    print(line)


def cmd_session_list(*, include_ended: bool = False) -> int:
    resp = _control("session.list", allow_start=False, include_ended=include_ended)
    if resp.get("ok") is True:
        sessions = resp.get("sessions") if isinstance(resp.get("sessions"), list) else []
        if not sessions:
            print("(没有会话)")
            return OK
        for session in sessions:
            if isinstance(session, dict):
                _print_session_row(session)
        return OK
    if resp.get("code") not in PIPE_FALLBACK_CODES:
        return _print_control_error("host.session list", resp)
    store = SessionStore()
    try:
        sessions = store.list_sessions(include_ended=include_ended)
    except StateError as exc:
        print(f"[STOP] host.session list: {exc}")
        return FAILED
    if not sessions:
        print("(没有会话)")
        return OK
    for session in sessions:
        _print_session_row(session)
    return OK


def _cleanup_stale_clone_token(root: Path, store: SessionStore) -> None:
    """end 后若 clone token 文件对应 token 已失效/未登记, 删除它避免下次 ensure 复用已吊销 token。"""
    raw = host_session.read_clone_token(root)
    if raw is None:
        return
    try:
        store.resolve_token(raw, touch=False)
        return
    except IdentifierError:
        pass
    except StateError:
        return
    try:
        (root / host_session.SESSION_TOKEN_REL).unlink()
    except OSError:
        pass


def _resolve_session_sid(store: SessionStore, sid: str) -> str:
    """别名 -> 主会话标识(经 registry aliases 解析); 未登记别名原样返回。"""
    with store._lock.locked():
        registry = store._load()
        return str(SessionStore._resolve_alias(registry, sid))


def _lookup_session(store: SessionStore, sid: str) -> dict | None:
    for record in store.list_sessions(include_ended=True):
        if str(record.get("id") or "") == sid:
            return record
    return None


def cmd_session_end(session: str | None = None) -> int:
    root = _find_root()
    store = SessionStore()
    target = (session or "").strip()
    token = ""
    sid = ""
    try:
        if target:
            is_token = False
            try:
                host_ids.normalize_token(target)
                is_token = True
            except IdentifierError:
                is_token = False
            if is_token:
                token = target
                try:
                    sid = str(store.resolve_token(token, touch=False)["id"])
                except (IdentifierError, StateError) as exc:
                    print(f"[STOP] host.session end: {exc}")
                    return FAILED
            else:
                requested = target
                sid = _resolve_session_sid(store, requested)
                record = _lookup_session(store, sid)
                if record is None:
                    print(f"[STOP] host.session end: 找不到会话: {requested}")
                    return FAILED
                if record.get("ended_at") is not None:
                    _cleanup_stale_clone_token(root, store)
                    print(f"session={sid} ended=no")
                    return OK
                token = str(record.get("token") or "")
                if not token:
                    print(f"[STOP] host.session end: 会话缺少 token: {sid}")
                    return FAILED
        else:
            sid = host_session.current_session_id()
            if sid:
                sid = _resolve_session_sid(store, sid)
                record = _lookup_session(store, sid)
                if record is None:
                    print(f"session={sid} ended=no")
                    return OK
                if record.get("ended_at") is not None:
                    _cleanup_stale_clone_token(root, store)
                    print(f"session={sid} ended=no")
                    return OK
                token = str(record.get("token") or "")
                if not token:
                    print(f"[STOP] host.session end: 会话缺少 token: {sid}")
                    return FAILED
            else:
                clone_token = host_session.read_clone_token(root)
                if clone_token:
                    token = clone_token
                    try:
                        sid = str(store.resolve_token(token, touch=False)["id"])
                    except (IdentifierError, StateError) as exc:
                        print(f"[STOP] host.session end: 当前会话不可用: {exc}")
                        return FAILED
    except StateError as exc:
        print(f"[STOP] host.session end: {exc}")
        return FAILED
    if not sid or not token:
        print("[STOP] host.session end: 找不到当前会话")
        return FAILED
    # F2: 携带目标会话自身 token 走管道; session_id 一并下发供 daemon 交叉校验归属
    resp = _control("session.end", allow_start=False, token=token, session_id=sid)
    if resp.get("ok") is True:
        ended = bool(resp.get("ended"))
        _cleanup_stale_clone_token(root, store)
        print(f"session={resp.get('session', sid)} ended={'yes' if ended else 'no'}")
        return OK
    if resp.get("code") not in PIPE_FALLBACK_CODES:
        return _print_control_error("host.session end", resp)
    try:
        resolved = store.resolve_token(token, touch=False)
    except (IdentifierError, StateError) as exc:
        print(f"[STOP] host.session end: {exc}")
        return FAILED
    if str(resolved.get("id") or "") != sid:
        print("[STOP] host.session end: token 与目标会话不匹配")
        return FAILED
    try:
        ended = store.end_session(sid, reason="cli")
    except StateError as exc:
        print(f"[STOP] host.session end: {exc}")
        return FAILED
    _cleanup_stale_clone_token(root, store)
    print(f"session={sid} ended={'yes' if ended else 'no'}")
    return OK


# ------------------------------------------------------------------ 入口


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="host_cli.py", description="宿主转发守护进程控制面 CLI")
    sub = parser.add_subparsers(dest="command", required=True)
    p_status = sub.add_parser("status", help="查看安装状态/守护进程管道/版本/队列/会话状态")
    p_status.add_argument("--install-dir", default=None, help="安装根目录(缺省 COMMANDS_HOST_INSTALL_DIR 或 %%LOCALAPPDATA%%\\commands-host)")
    p_install = sub.add_parser("install", help="安装/升级宿主转发运行时并注册最高权限计划任务")
    p_install.add_argument("--install-dir", default=None, help="安装根目录(缺省 COMMANDS_HOST_INSTALL_DIR 或 %%LOCALAPPDATA%%\\commands-host)")
    p_install.add_argument("--force", action="store_true", help="允许降级覆盖已安装的更高版本")
    p_uninstall = sub.add_parser("uninstall", help="移除计划任务与运行时(默认保留数据目录)")
    p_uninstall.add_argument("--install-dir", default=None, help="安装根目录(缺省 COMMANDS_HOST_INSTALL_DIR 或 %%LOCALAPPDATA%%\\commands-host)")
    p_uninstall.add_argument("--purge-data", action="store_true", help="同时清理已知数据子目录(sessions/jobs/logs)")
    sub.add_parser("queue", help="查看全局队列与活动作业")

    p_job = sub.add_parser("job", help="作业操作: list / log / cancel")
    job_sub = p_job.add_subparsers(dest="job_command", required=True)
    p_job_list = job_sub.add_parser("list", help="列出当前会话作业")
    p_job_list.add_argument("--last", action="store_true", help="只看当前会话最近一条作业")
    p_job_log = job_sub.add_parser("log", help="按需拉取作业日志全文")
    p_job_log.add_argument("job", nargs="?", default=None, help="作业 id(xxxx-xxxx)")
    p_job_log.add_argument("--last", action="store_true", help="当前会话最近一条作业")
    p_job_cancel = job_sub.add_parser("cancel", help="取消尚未开始的作业")
    p_job_cancel.add_argument("job", nargs="?", default=None, help="作业 id(xxxx-xxxx)")
    p_job_cancel.add_argument("--last", action="store_true", help="当前会话最近一条作业")

    p_session = sub.add_parser("session", help="会话操作: ensure / list / end")
    session_sub = p_session.add_subparsers(dest="session_command", required=True)
    session_sub.add_parser("ensure", help="建立/恢复当前会话并输出 token")
    p_session_list = session_sub.add_parser("list", help="列出会话")
    p_session_list.add_argument("--all", dest="include_ended", action="store_true", help="包含已结束会话")
    p_session_end = session_sub.add_parser("end", help="结束会话并吊销 token")
    p_session_end.add_argument("session", nargs="?", default=None, help="会话标识或 token; 缺省当前会话")
    return parser


def main(argv: list[str] | None = None) -> int:
    _utf8_stdio()
    ns = _build_parser().parse_args(argv)
    if ns.command == "status":
        return cmd_status(ns.install_dir)
    if ns.command == "install":
        return cmd_install(ns.install_dir, force=bool(ns.force))
    if ns.command == "uninstall":
        return cmd_uninstall(ns.install_dir, purge_data=bool(ns.purge_data))
    if ns.command == "queue":
        return cmd_queue()
    if ns.command == "job":
        if ns.job_command == "list":
            return cmd_job_list(last_only=bool(ns.last))
        if ns.job_command == "log":
            return cmd_job_log(ns.job, last=bool(ns.last))
        if ns.job_command == "cancel":
            return cmd_job_cancel(ns.job, last=bool(ns.last))
    if ns.command == "session":
        if ns.session_command == "ensure":
            return cmd_session_ensure()
        if ns.session_command == "list":
            return cmd_session_list(include_ended=bool(ns.include_ended))
        if ns.session_command == "end":
            return cmd_session_end(ns.session)
    print(f"[STOP] 未知命令: {ns.command}", file=sys.stderr)
    return FAILED


if __name__ == "__main__":
    raise SystemExit(main())