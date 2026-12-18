"""宿主转发守护进程 S3b: HostService 把协议请求接到会话/队列/执行器。

职责(计划 §3.4-§3.7 / §4 S3):
 - startup(): 启动时把未完成作业(queued/running)标 interrupted, 绝不重放。
 - handle(request): 递归/自锁兜底(host_marker 非空或调用方属于在跑作业 Job Object 进程树 -> 当场
   recursion_blocked, 不入队不等待) -> token 鉴权(格式/校验位/登记表) -> 会话根绑定校验
   (cwd 必须位于会话绑定 canonical 根内, 跨根拒绝并提示「当前会话已绑定 clone <路径>」) ->
   入队 HostQueue(FIFO/同 clone 串行/开跑计时/硬超时) -> 按 wait_seconds / detach 等待并返回:
    * detach 或等待块到期未完: ok=True status="running" job=<id> elapsed=<秒>
    * 完成: ok=True status="done" job rc=0 elapsed output=<日志全文/限长尾部> log_path
    * 失败/超时/中断/取消: ok=False code=status status=<同> job rc elapsed log_tail log_path
    * 拒绝/协议类错误: ok=False code=<bad_token|cwd_outside_session|recursion_blocked|...> message
 - 所有错误消息经 redact_credentials 脱敏, 不把 token 原值写进响应/作业记录。
"""
from __future__ import annotations

import math
import os
import time
from pathlib import Path

from host_executor import TAIL_DEFAULT_LINES, tail_log
from host_ids import IdentifierError
from host_protocol import HostRequest, error_response, ok_response
from host_queue import JobQueue, QueueError
from host_state import (
    DEFAULT_CONCURRENCY,
    DEFAULT_JOB_MAX_SECONDS,
    TERMINAL_STATUSES,
    JobStore,
    SessionStore,
    StateError,
    is_within_root,
    redact_credentials,
)

MAX_OUTPUT_BYTES = 128 * 1024
MAX_TAIL_BYTES = 64 * 1024


class HostService:
    """daemon 请求处理核心: 校验 -> 入队 -> 等待 -> 响应(sessions=SessionStore, queue=JobQueue)。"""

    def __init__(
        self,
        data_dir=None,
        *,
        concurrency=DEFAULT_CONCURRENCY,
        job_max_seconds=DEFAULT_JOB_MAX_SECONDS,
        executor=None,
        clock=time.time,
    ):
        if not callable(clock):
            raise ValueError("clock 必须可调用")
        self._clock = clock
        self.data_dir = Path(data_dir) if data_dir is not None else None
        self.sessions = SessionStore(data_dir)
        self.store = JobStore(data_dir)
        self.queue = JobQueue(
            self.store,
            runner=executor,
            concurrency=concurrency,
            job_max_seconds=job_max_seconds,
            clock=clock,
        )

    # ------------------------------------------------------------------ 生命周期

    def startup(self) -> list[str]:
        """daemon 启动恢复: 未完成作业标 interrupted(不重放); 返回受影响作业 id 列表。"""
        return self.store.mark_unfinished_interrupted(now=self._clock())

    def close(self) -> None:
        """停止调度新作业(运行中作业自行收尾; 排队项保留, 重启后由 startup 标 interrupted)。"""
        try:
            self.queue.shutdown(wait=False)
        except Exception:  # noqa: BLE001
            pass

    # ------------------------------------------------------------------ 请求处理

    def handle(self, request: HostRequest) -> dict:
        """单请求 -> 响应 dict(绝不抛异常, 异常统一转 internal_error 并脱敏)。"""
        if not isinstance(request, HostRequest):
            return error_response("bad_request", "请求对象非法")
        try:
            return self._handle(request)
        except QueueError as exc:
            return error_response(exc.code, redact_credentials(str(exc)))
        except StateError as exc:
            return error_response(exc.code, redact_credentials(str(exc)))
        except IdentifierError as exc:
            return error_response("bad_token", redact_credentials(str(exc)))
        except Exception as exc:  # noqa: BLE001
            return error_response("internal_error", redact_credentials(f"{type(exc).__name__}: {exc}"))

    def _handle(self, request: HostRequest) -> dict:
        # D14 第二层兜底: 宿主标记非空或调用方位于在跑作业进程树 -> 当场拒绝, 不入队不等待
        if request.host_marker:
            return error_response("recursion_blocked", "请求携带宿主标记(host_marker 非空), 拒绝转发(防递归/自锁)")
        try:
            self.queue.check_forward_allowed(
                None,
                caller_pid=request.caller_pid,
                caller_created=request.caller_created,
            )
        except QueueError as exc:
            return error_response(exc.code, redact_credentials(str(exc)))

        # token = 鉴权 + 会话句柄(格式 -> 校验位 -> 登记表)
        try:
            session = self.sessions.resolve_token(request.token)
        except IdentifierError as exc:
            return error_response("bad_token", redact_credentials(str(exc)))

        session_root = str(session.get("root") or "")
        if not session_root:
            return error_response("session_invalid", "会话记录缺少绑定仓库根")
        cwd_real = os.path.realpath(os.path.abspath(request.cwd))
        if not is_within_root(session_root, cwd_real):
            return error_response(
                "cwd_outside_session",
                redact_credentials(f"当前会话已绑定 clone {session_root}; 跨根请求被拒: {request.cwd}"),
            )
        if not os.path.isdir(cwd_real):
            return error_response("bad_cwd", f"请求 cwd 不存在或不是目录: {request.cwd}")
        if not os.path.isfile(os.path.join(cwd_real, "commands.cmd")):
            return error_response("bad_cwd", f"请求 cwd 缺少 commands.cmd: {cwd_real}")

        session_id = str(session["id"])
        try:
            record = self.queue.submit(
                session_id=session_id,
                root=session_root,
                cwd=cwd_real,
                task=request.task,
                args=list(request.args),
                session=session,
                caller_markers=None,
                caller_pid=request.caller_pid,
                caller_created=request.caller_created,
            )
        except QueueError as exc:
            return error_response(exc.code, redact_credentials(str(exc)))
        except (StateError, ValueError) as exc:
            return error_response(getattr(exc, "code", "bad_request"), redact_credentials(str(exc)))

        job_id = str(record["id"])
        if request.detach:
            return self._build_response(record)
        record = self.queue.wait(job_id, timeout=request.wait_seconds, session_id=session_id)
        return self._build_response(record)

    # ------------------------------------------------------------------ 响应构造

    def _elapsed(self, record: dict) -> float:
        elapsed = record.get("elapsed")
        if (
            isinstance(elapsed, (int, float))
            and not isinstance(elapsed, bool)
            and math.isfinite(float(elapsed))
            and float(elapsed) >= 0
        ):
            return round(float(elapsed), 3)
        started = record.get("started_at")
        if isinstance(started, (int, float)) and not isinstance(started, bool):
            return round(max(0.0, float(self._clock()) - float(started)), 3)
        return 0.0

    @staticmethod
    def _read_output(log_path) -> str:
        """读作业日志作为完成输出; 超过上限只留末尾并注明全文路径(保证响应帧不超限)。"""
        if not isinstance(log_path, str) or not log_path:
            return ""
        try:
            path = Path(log_path)
            size = path.stat().st_size
            with path.open("rb") as handle:
                if size > MAX_OUTPUT_BYTES:
                    handle.seek(size - MAX_OUTPUT_BYTES)
                    raw = handle.read(MAX_OUTPUT_BYTES)
                    text = raw.decode("utf-8", errors="replace")
                    newline = text.find("\n")
                    if newline >= 0:
                        text = text[newline + 1:]
                    return f"[... 输出过长, 仅显示末尾 {MAX_OUTPUT_BYTES} 字节; 全文日志: {log_path}]\n" + text
                return handle.read().decode("utf-8", errors="replace")
        except OSError:
            return ""

    def _build_response(self, record: dict) -> dict:
        status = str(record.get("status") or "running").lower()
        job = str(record.get("id") or "")
        rc_raw = record.get("rc")
        rc = rc_raw if isinstance(rc_raw, int) and not isinstance(rc_raw, bool) else None
        log_raw = record.get("log_path")
        log_path = log_raw if isinstance(log_raw, str) and log_raw else None
        elapsed = self._elapsed(record)

        if status not in TERMINAL_STATUSES:
            return ok_response("running", status="running", job=job, elapsed=elapsed)

        if status == "done":
            return ok_response(
                "done",
                status="done",
                job=job,
                rc=0 if rc is None else rc,
                elapsed=elapsed,
                output=self._read_output(log_path),
                log_path=log_path,
            )

        tail = tail_log(log_path, TAIL_DEFAULT_LINES, MAX_TAIL_BYTES) if log_path else ""
        error = record.get("error")
        message = error if isinstance(error, str) and error else status
        return error_response(
            status,
            redact_credentials(message),
            status=status,
            job=job,
            rc=rc,
            elapsed=elapsed,
            log_tail=tail,
            log_path=log_path,
        )