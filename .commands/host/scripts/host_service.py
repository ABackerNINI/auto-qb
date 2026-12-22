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
 - S4 控制面(HostControlRequest): status/queue/job.{list,status,log,cancel}/session.{ensure,list,end}
   复用同一 service 与存储; 作业类操作严格按 token 对应会话隔离, 作业 id 精确命中才采用,
   未命中只回当前会话内近似候选(最多 3 条, 不自动采用); 日志按 offset 分块返回全文。
"""
from __future__ import annotations

import codecs
import math
import os
import time
from pathlib import Path

import host_ids
import host_session
from host_executor import TAIL_DEFAULT_LINES, tail_log
from host_ids import IdentifierError
from host_protocol import HostControlRequest, HostRequest, PROTOCOL_VERSION, RUNTIME_VERSION, error_response, ok_response
from host_queue import JobQueue, QueueError
from host_state import (
    DEFAULT_CONCURRENCY,
    DEFAULT_JOB_MAX_SECONDS,
    TERMINAL_STATUSES,
    JobStore,
    SessionStore,
    StateError,
    default_data_dir,
    is_within_root,
    redact_credentials,
)

MAX_OUTPUT_BYTES = 128 * 1024
MAX_TAIL_BYTES = 64 * 1024
CONTROL_LOG_CHUNK_BYTES = 128 * 1024
MAX_CANDIDATES = 3
_TERMINAL = TERMINAL_STATUSES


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

    def handle(self, request: HostRequest | HostControlRequest) -> dict:
        """单请求 -> 响应 dict(绝不抛异常, 异常统一转 internal_error 并脱敏)。"""
        if isinstance(request, HostControlRequest):
            try:
                return self._handle_control(request)
            except IdentifierError as exc:
                return error_response("bad_token", redact_credentials(str(exc)))
            except StateError as exc:
                return error_response(exc.code, redact_credentials(str(exc)))
            except Exception as exc:  # noqa: BLE001
                return error_response("internal_error", redact_credentials(f"{type(exc).__name__}: {exc}"))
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

    # ------------------------------------------------------------------ 控制面(S4)

    @staticmethod
    def _public_session(session: dict, *, include_token: bool = False) -> dict:
        out = {
            "id": str(session.get("id") or ""),
            "root": str(session.get("root") or ""),
            "created_at": session.get("created_at"),
            "last_used_at": session.get("last_used_at"),
            "ended_at": session.get("ended_at"),
            "end_reason": session.get("end_reason"),
        }
        if include_token:
            out["token"] = str(session.get("token") or "")
        return out

    def _job_summary(self, record: dict) -> dict:
        status = str(record.get("status") or "running").lower()
        return {
            "id": str(record.get("id") or ""),
            "session_id": str(record.get("session_id") or ""),
            "root": str(record.get("root") or ""),
            "cwd": str(record.get("cwd") or ""),
            "task": str(record.get("task") or ""),
            "args": list(record.get("args") or []),
            "status": status,
            "rc": record.get("rc"),
            "timed_out": bool(record.get("timed_out")),
            "created_at": record.get("created_at"),
            "queued_at": record.get("queued_at"),
            "started_at": record.get("started_at"),
            "finished_at": record.get("finished_at"),
            "elapsed": self._elapsed(record),
            "log_path": record.get("log_path"),
            "error": record.get("error"),
        }

    def _session_jobs(self, session_id: str) -> list[dict]:
        return [r for r in self.store.list_jobs() if str(r.get("session_id") or "") == session_id]

    def _session_queue_snapshot(self, session_jobs: list[dict]) -> dict:
        """全局队列快照按当前会话过滤 id 与计数(跨会话作业 id 也不下发)。"""
        snapshot = dict(self.queue.snapshot())
        session_ids = {str(r.get("id")) for r in session_jobs if r.get("id")}
        running = [jid for jid in snapshot.get("running", []) if jid in session_ids]
        queued = [jid for jid in snapshot.get("queued", []) if jid in session_ids]
        snapshot["running"] = running
        snapshot["queued"] = queued
        snapshot["running_count"] = len(running)
        snapshot["queued_count"] = len(queued)
        return snapshot

    def _resolve_session_job(self, request: HostControlRequest, session_id: str):
        """按当前会话解析 job 引用: --last 取最近一条, 否则精确命中才采用; 未命中回近似候选。"""
        jobs = self._session_jobs(session_id)
        if request.last:
            if not jobs:
                return None, []
            jobs_sorted = sorted(jobs, key=lambda r: (float(r.get("created_at") or 0.0), str(r.get("id") or "")))
            return jobs_sorted[-1], []
        known = [str(r.get("id")) for r in jobs if isinstance(r.get("id"), str) and r.get("id")]
        display, candidates = host_ids.resolve_job_id(request.job, known, limit=MAX_CANDIDATES)
        if display is None:
            return None, candidates
        for record in jobs:
            if record.get("id") == display:
                return record, []
        return None, candidates

    @staticmethod
    def _read_log_chunk(path: Path, offset: int, max_bytes: int = CONTROL_LOG_CHUNK_BYTES) -> dict:
        """从 offset 读一块 UTF-8 日志; 块尾不切断多字节字符, 返回 next_offset/eof/size/content。

        进度保证: max_bytes 不足以容纳一个多字节字符时, 自动补读到字符边界(至多 4 字节),
        不把合法首字节误判为替换符; 非法字节序列按 replacement 推进。
        """
        size = path.stat().st_size
        start = min(max(0, int(offset)), size)
        if start >= size:
            return {"content": "", "offset": size, "eof": True, "size": size}
        want = max(1, int(max_bytes))
        with path.open("rb") as handle:
            handle.seek(start)
            raw = handle.read(want)
        at_eof = start + len(raw) >= size
        if at_eof:
            return {"content": raw.decode("utf-8", errors="replace"), "offset": start + len(raw), "eof": True, "size": size}
        decoder = codecs.getincrementaldecoder("utf-8")("replace")
        text = decoder.decode(raw, final=False)
        pending = decoder.getstate()[0] or b""
        consumed = len(raw) - len(pending)
        if consumed <= 0:
            # max_bytes 落在多字节字符中间: 补读到至多 4 字节以包含完整字符, 保证 offset 推进且不失真
            with path.open("rb") as handle:
                handle.seek(start)
                raw = handle.read(max(len(raw), 4))
            at_eof = start + len(raw) >= size
            if at_eof:
                return {"content": raw.decode("utf-8", errors="replace"), "offset": start + len(raw), "eof": True, "size": size}
            decoder = codecs.getincrementaldecoder("utf-8")("replace")
            text = decoder.decode(raw, final=False)
            pending = decoder.getstate()[0] or b""
            consumed = len(raw) - len(pending)
            if consumed <= 0:
                # 极端非法前缀(4 字节内仍无完整字符): 按 replace 消费整块, 保证单调推进
                return {"content": raw.decode("utf-8", errors="replace"), "offset": start + len(raw), "eof": False, "size": size}
        return {"content": text, "offset": start + consumed, "eof": False, "size": size}

    def _handle_control(self, request: HostControlRequest) -> dict:
        op = request.op
        if op in ("status", "queue"):
            # 会话隔离(F3): 状态/队列同样需 token, 作业详情与队列 id 仅按当前会话返回
            session = self.sessions.resolve_token(request.token, touch=False)
            sid = str(session["id"])
            session_jobs = self._session_jobs(sid)
            active_records = [r for r in session_jobs if r.get("status") not in _TERMINAL]
            snapshot = self._session_queue_snapshot(session_jobs)
            if op == "status":
                active = [self._job_summary(r) for r in active_records]
                return ok_response(
                    "status",
                    status="ok",
                    protocol_version=PROTOCOL_VERSION,
                    runtime_version=RUNTIME_VERSION,
                    daemon_pid=os.getpid(),
                    data_dir=str(self.data_dir if self.data_dir is not None else default_data_dir()),
                    concurrency=snapshot.get("concurrency"),
                    job_max_seconds=self.queue.job_max_seconds,
                    queue=snapshot,
                    active_jobs=active,
                    jobs_total=len(session_jobs),
                    sessions_active=len(self.sessions.list_sessions()),
                )
            active = [self._job_summary(r) for r in active_records]
            active.sort(key=lambda r: (r["status"] != "running", float(r.get("created_at") or 0.0), r["id"]))
            return ok_response("queue", queue=snapshot, jobs=active)
        if op == "job.list":
            session = self.sessions.resolve_token(request.token, touch=False)
            sid = str(session["id"])
            jobs = [self._job_summary(r) for r in self._session_jobs(sid)]
            jobs.sort(key=lambda r: (float(r.get("created_at") or 0.0), r["id"]), reverse=True)
            return ok_response("job.list", session=sid, jobs=jobs)
        if op in ("job.status", "job.log", "job.cancel"):
            session = self.sessions.resolve_token(request.token, touch=False)
            sid = str(session["id"])
            record, candidates = self._resolve_session_job(request, sid)
            if record is None:
                message = "当前会话没有作业" if request.last else f"作业不存在(当前会话): {request.job}"
                return error_response(
                    "job_not_found",
                    message,
                    candidates=list(candidates[:MAX_CANDIDATES]),
                    session=sid,
                )
            job_id = str(record["id"])
            if op == "job.status":
                return ok_response("job.status", job=self._job_summary(record))
            if op == "job.cancel":
                try:
                    cancelled = self.queue.cancel(job_id, session_id=sid)
                except QueueError as exc:
                    return error_response(exc.code, redact_credentials(str(exc)), job=job_id)
                if cancelled:
                    refreshed = self.store.get_job(job_id) or record
                    summary = self._job_summary(refreshed)
                    return ok_response("cancelled", job=job_id, status="cancelled", job_info=summary)
                refreshed = self.store.get_job(job_id) or record
                status = str(refreshed.get("status") or "").lower()
                return error_response(
                    "not_cancellable",
                    f"作业 {job_id} 当前状态: {status}, 无法取消(仅排队或运行中作业可取消)",
                    job=job_id,
                    status=status,
                    job_info=self._job_summary(refreshed),
                )
            # job.log: 按 offset 分块返回日志, 同时带作业状态供交互终端跟随
            summary = self._job_summary(record)
            content = ""
            next_offset = int(request.offset or 0)
            eof = True
            size = 0
            log_path = record.get("log_path")
            if isinstance(log_path, str) and log_path:
                try:
                    path = Path(log_path)
                    if path.is_file():
                        chunk = self._read_log_chunk(path, next_offset, CONTROL_LOG_CHUNK_BYTES)
                        content = chunk["content"]
                        next_offset = chunk["offset"]
                        eof = chunk["eof"]
                        size = chunk["size"]
                    else:
                        next_offset = 0
                except OSError:
                    eof = True
            return ok_response(
                "job.log",
                job=job_id,
                status=summary["status"],
                rc=summary["rc"],
                elapsed=summary["elapsed"],
                log_path=log_path if isinstance(log_path, str) else None,
                content=content,
                offset=next_offset,
                eof=eof,
                size=size,
            )
        if op == "session.ensure":
            token = host_session.ensure_token(
                request.root,
                request.session_id,
                data_dir=self.data_dir,
                clone_token=request.clone_token or None,
            )
            record = self.sessions.resolve_token(token, touch=False)
            info = self._public_session(record, include_token=True)
            return ok_response("session.ensure", session=info["id"], token=info["token"], session_info=info)
        if op == "session.list":
            sessions = [self._public_session(s) for s in self.sessions.list_sessions(include_ended=request.include_ended)]
            return ok_response("session.list", sessions=sessions)
        if op == "session.end":
            # F2: 必须持目标会话 token 才能吊销; 带 session_id 时校验与 token 归属一致(别名按主会话解析)
            session = self.sessions.resolve_token(request.token, touch=False)
            sid = str(session["id"])
            requested_sid = sid
            if request.session_id:
                with self.sessions._lock.locked():
                    registry = self.sessions._load()
                    requested_sid = str(type(self.sessions)._resolve_alias(registry, request.session_id))
            if request.session_id and requested_sid != sid:
                return error_response(
                    "session_mismatch",
                    "session.end 的 token 与 session_id 不匹配, 拒绝跨会话吊销",
                    session=request.session_id,
                )
            ended = self.sessions.end_session(sid, reason="cli")
            return ok_response("session.end", session=sid, ended=ended)
        return error_response("bad_request", f"不支持的 op: {op!r}")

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