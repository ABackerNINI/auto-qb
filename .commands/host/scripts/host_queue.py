"""宿主转发守护进程 S3a: 全局 FIFO 作业队列调度。

语义(计划 §3.4 / §3.7 / D8):
 - 全局单队列 FIFO, 默认 concurrency = 1(所有 clone 串行); 可配更大并发。
 - 同 clone(canonical root, 平台大小写规则折叠) / 同会话强制串行: 即便有空闲槽位也不开跑;
   调度按 FIFO 扫描最早可跑作业(队头被同 clone/会话挡住时允许后面无冲突的作业先跑)。
 - timeout 从实际开跑计时: 入队只记 created_at; 开跑才记 started_at, 并把
   min(作业自带 timeout_seconds, job_max_seconds) 交给执行器; job_max_seconds 绝对上限永远存在。
 - 取消: queued -> cancelled 立即落盘不再调度; running -> 触执行器强杀整棵进程树并同步等
   作业线程 _finish_locked 落盘 cancelled(error="cancelled while running", timed_out=False);
   终态返回 False; 终态仅由作业线程单写, cancel 线程不写终态。
 - 作业记录集中在 host_state.JobStore; 重启后未完成作业由 mark_unfinished_interrupted 标 interrupted, 不重放。
 - 执行器通过 runner(job_record, timeout_seconds=...) -> {"status","rc","elapsed","timed_out","log_path","error","pid"}
   注入; 缺省用 host_executor.JobExecutor(Windows Job Object 承载整棵进程树)。
"""
from __future__ import annotations

import collections
import collections.abc
import math
import os
import threading
import time
from dataclasses import dataclass, field

from host_protocol import HOST_MARKER_PREFIX
from host_state import (
    DEFAULT_CONCURRENCY,
    DEFAULT_JOB_MAX_SECONDS,
    TERMINAL_STATUSES,
    JobStore,
    SessionStore,
    StateError,
    canonical_repo_root,
    redact_credentials,
    require_positive_number,
    root_key,
)

_QUEUED = "queued"
_RUNNING = "running"
_CANCELLED = "cancelled"
_RUNNER_STATUSES = ("done", "failed", "timed_out", _CANCELLED)
# 同步等待运行中作业强杀后终态落盘的上限(对齐执行器强杀后等 5s 惯例 + 调度余量)
DEFAULT_CANCEL_WAIT_SECONDS = 8.0


class QueueError(RuntimeError):
    """队列操作失败。code 为机器可读短码。"""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


def _validate_timeout(timeout, name: str = "timeout"):
    """等待类 timeout: None 或有限非负数; 显式拒绝 bool/非数值/NaN/inf/负数。"""
    if timeout is None:
        return None
    if isinstance(timeout, bool) or not isinstance(timeout, (int, float)):
        raise ValueError(f"{name} 非法: {timeout!r}")
    value = float(timeout)
    if not math.isfinite(value) or value < 0:
        raise ValueError(f"{name} 必须是有限非负数: {timeout!r}")
    return value


@dataclass
class _Running:
    job_id: str
    root_key: str
    session_id: str
    thread: threading.Thread | None = field(default=None, repr=False)


def _clone_key(root, cwd) -> str:
    """同 clone 冲突键: 优先 root, 缺省退回 cwd; 规范化 + 平台大小写折叠。"""
    raw = root if (isinstance(root, str) and root.strip()) else cwd
    if not isinstance(raw, str) or not raw.strip():
        return ""
    return os.path.normcase(os.path.normpath(raw))


class JobQueue:
    """FIFO 作业队列 + 约束调度器(同 clone/会话串行, 取消排队/强杀运行中, 开跑计时)。"""

    def __init__(
        self,
        store: JobStore,
        *,
        runner=None,
        concurrency=DEFAULT_CONCURRENCY,
        job_max_seconds=DEFAULT_JOB_MAX_SECONDS,
        clock=time.time,
    ):
        if isinstance(concurrency, bool) or not isinstance(concurrency, int) or concurrency < 1:
            raise ValueError(f"concurrency 必须是正整数: {concurrency!r}")
        if not callable(clock):
            raise ValueError("clock 必须可调用")
        self.store = store
        self.concurrency = concurrency
        self.job_max_seconds = require_positive_number(job_max_seconds, "job_max_seconds")
        self._clock = clock
        self.executor = None
        if runner is None:
            from host_executor import JobExecutor

            self.executor = JobExecutor(store.logs_dir, job_max_seconds=self.job_max_seconds)
            self._runner = self.executor.run_job
        elif hasattr(runner, "run_job") and callable(runner.run_job):
            self.executor = runner
            self._runner = runner.run_job
        elif callable(runner):
            self._runner = runner
        else:
            raise ValueError("runner 必须是可调用对象或带 run_job 方法的执行器")

        checker = getattr(self.executor, "process_in_any_job", None)
        self._process_checker = checker if callable(checker) else None
        # D14 第二层递归兜底: 自定义 callable runner 未提供 process_in_any_job 时显式标为不可用
        # (process_in_any_job/带 caller_pid 的 submit 会抛 QueueError, 不再静默返回 False)。
        self.recursion_check_available = self._process_checker is not None
        self.recursion_check_unavailable_reason = (
            None if self.recursion_check_available else "runner 未提供 process_in_any_job, 无法核对进程树归属"
        )

        self._cond = threading.Condition(threading.RLock())
        self._queue: collections.deque[str] = collections.deque()
        self._running: dict[str, _Running] = {}
        self._cancelling: set[str] = set()  # 已触发强杀、正等终态的作业(并发重复 cancel 只触发一次强杀)
        self._threads: set[threading.Thread] = set()
        self._closed = False

    # ------------------------------------------------------------------ 提交 / 取消 / 查询

    @staticmethod
    def _require_session_id(session_id) -> str:
        if not isinstance(session_id, str) or not session_id.strip():
            raise ValueError("session_id 必填(用于作业归属校验)")
        return session_id.strip()

    def check_forward_allowed(self, markers=None, *, caller_pid=None, caller_created=0) -> None:
        """D14 递归/自锁兜底: 标记命中或调用方进程属于在跑作业进程树时抛 QueueError(recursion_blocked)。

        携带 COMMANDS_HOST_* 标记 -> 当场拒绝; 提供 caller_pid 时必须同时提供 caller_created(创建时间),
        不允许仅凭 PID 判断; 自定义 runner 无法核对进程树时显式抛 QueueError(recursion_check_unavailable)。
        """
        if markers:
            if isinstance(markers, collections.abc.Mapping):
                entries = list(markers.keys())
            elif isinstance(markers, (str, bytes)):
                entries = [markers]
            else:
                try:
                    entries = list(markers)
                except TypeError:
                    entries = [markers]
            for item in entries:
                text = item.decode("utf-8", "replace") if isinstance(item, bytes) else str(item)
                if text.upper().startswith(HOST_MARKER_PREFIX):
                    raise QueueError("recursion_blocked", "请求携带 COMMANDS_HOST_* 标记, 拒绝转发(防递归)")
        if caller_pid is not None:
            if isinstance(caller_pid, bool) or not isinstance(caller_pid, int) or caller_pid <= 0:
                raise QueueError("bad_caller_pid", f"caller_pid 非法: {caller_pid!r}")
            if isinstance(caller_created, bool) or not isinstance(caller_created, int) or caller_created <= 0:
                raise QueueError(
                    "caller_created_required",
                    "必须提供调用方进程创建时间 caller_created(不允许仅凭 PID 判断是否作业树成员)",
                )
            if self._process_checker is None:
                raise QueueError("recursion_check_unavailable", str(self.recursion_check_unavailable_reason))
            try:
                matched = bool(self._process_checker(caller_pid, caller_created))
            except Exception as exc:  # noqa: BLE001
                raise QueueError("recursion_check_unavailable", f"进程树归属查询失败: {type(exc).__name__}") from exc
            if matched:
                raise QueueError("recursion_blocked", "调用方进程属于在跑作业进程树, 拒绝转发(防自锁)")

    def _validate_submit_session(self, session_id, root, cwd, session):
        """F3/F7: submit 必须携带已校验会话记录; 会话/根/cwd 归属匹配才允许入队。"""
        if not isinstance(session_id, str) or not session_id.strip():
            raise QueueError("session_required", "提交作业必须携带非空 session_id")
        sid = session_id.strip()
        if not isinstance(session, dict):
            raise QueueError("session_required", "提交作业必须携带已校验的会话记录")
        session_sid = session.get("id")
        if not isinstance(session_sid, str) or session_sid.strip() != sid:
            raise QueueError("session_mismatch", "session_id 与已校验会话记录不一致")
        session_root = session.get("root")
        if not isinstance(session_root, str) or not session_root.strip():
            raise QueueError("session_required", "会话记录缺少绑定仓库根")
        if not isinstance(cwd, str) or not cwd.strip() or any(ch in cwd for ch in "\x00\r\n"):
            raise ValueError("cwd 必须是非空字符串且不能含 NUL 或换行")
        try:
            canon_root = canonical_repo_root(root)
            canon_session_root = canonical_repo_root(session_root)
        except StateError as exc:
            raise QueueError("bad_root", str(exc)) from exc
        if root_key(canon_root) != root_key(canon_session_root):
            raise QueueError("root_mismatch", "作业仓库根与会话绑定根不一致")
        cwd_real = os.path.realpath(os.path.abspath(cwd))
        if not SessionStore.session_allows_cwd({"root": canon_session_root}, cwd_real):
            raise QueueError("cwd_outside_session", "作业 cwd 越出会话绑定仓库根")
        return sid, canon_root, cwd_real

    def submit(
        self,
        *,
        session_id: str,
        root: str,
        cwd: str,
        task: str,
        args=(),
        timeout_seconds=None,
        job_id: str | None = None,
        session: dict | None = None,
        caller_markers=None,
        caller_pid: int | None = None,
        caller_created: int = 0,
    ) -> dict:
        """入队一个作业(queued 落盘); 有空槽且无 clone/会话冲突时立即开跑。返回作业记录。

        必须携带已校验会话记录 session(含 id/root): cwd 须位于会话根内; 携带 COMMANDS_HOST_* 标记
        或位于在跑作业进程树的调用方会被当场拒绝且不进入队列(D14)。
        """
        if timeout_seconds is not None:
            timeout_seconds = require_positive_number(timeout_seconds, "timeout_seconds")
        with self._cond:
            if self._closed:
                raise QueueError("queue_closed", "队列已关闭, 不再接收新作业")
            self.check_forward_allowed(caller_markers, caller_pid=caller_pid, caller_created=caller_created)
            sid, canon_root, cwd_real = self._validate_submit_session(session_id, root, cwd, session)
            record = self.store.create_job(
                session_id=sid,
                root=canon_root,
                cwd=cwd_real,
                task=task,
                args=args,
                now=self._clock(),
                timeout_seconds=timeout_seconds,
                job_max_seconds=self.job_max_seconds,
                job_id=job_id,
            )
            self._queue.append(str(record["id"]))
            self._pump_locked()
            return record

    def _owned_job(self, job_id: str, session_id) -> dict | None:
        """按作业归属(session_id)校验后读记录: 不存在返回 None, 跨会话抛 QueueError(job_forbidden)。"""
        sid = self._require_session_id(session_id)
        record = self.store.get_job(job_id)
        if record is None:
            return None
        if str(record.get("session_id") or "") != sid:
            raise QueueError("job_forbidden", "作业不属于当前会话")
        return record

    def cancel(self, job_id: str, *, session_id: str, wait_timeout: float | None = None) -> bool:
        """取消本会话作业: queued 立即落盘 cancelled; running 触执行器强杀并同步等终态落盘。

        跨会话抛 QueueError(job_forbidden); 终态/不存在返回 False; 重复 cancel 幂等。
        强杀失败或等待终态超时抛 QueueError(cancel_failed/cancel_timeout), 不谎报成功;
        终态仅由作业线程 _finish_locked 单写并兜底收敛。
        """
        wait_f = _validate_timeout(wait_timeout, "wait_timeout")
        if wait_f is None:
            wait_f = DEFAULT_CANCEL_WAIT_SECONDS
        record = self._owned_job(job_id, session_id)
        if record is None:
            return False
        display = str(record["id"])
        with self._cond:
            if display in self._queue:
                current = self.store.get_job(display)
                if current is None or current.get("status") != _QUEUED:
                    try:
                        self._queue.remove(display)
                    except ValueError:
                        pass
                    self._cond.notify_all()
                    return False
                # 先落盘成功再出队, 避免 update 失败时把仍在 queued 的作业从内存队列摘掉
                self.store.update_job(
                    display,
                    status=_CANCELLED,
                    finished_at=self._clock(),
                    timed_out=False,
                    error=None,
                )
                try:
                    self._queue.remove(display)
                except ValueError:
                    pass
                self._cond.notify_all()
                self._pump_locked()
                return True
            if display not in self._running:
                return False
            current = self.store.get_job(display)
            if current is None or current.get("status") != _RUNNING:
                return False
            aborter = getattr(self.executor, "cancel_job", None)
            if not callable(aborter):
                return False  # 自定义 runner 无强杀能力: 不谎报成功
            added = display not in self._cancelling
            if added:
                self._cancelling.add(display)
            try:
                if added:
                    try:
                        triggered = aborter(display)
                    except Exception as exc:  # noqa: BLE001
                        raise QueueError(
                            "cancel_failed", f"强杀作业 {display} 失败: {type(exc).__name__}: {exc}",
                        ) from exc
                    if not triggered:
                        return False  # 无活跃句柄(F4 僵死态/已自然结束): 不强改状态, 不谎报成功
                deadline = time.monotonic() + wait_f
                while True:
                    current = self.store.get_job(display)
                    if current is None or current.get("status") in TERMINAL_STATUSES:
                        return current is not None and current.get("status") == _CANCELLED
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        raise QueueError("cancel_timeout", f"等待作业 {display} 强杀终态超时({wait_f:g}s)")
                    # 必须释放 _cond 等待, 靠 _finish_locked 的 notify_all 唤醒;
                    # 持 _cond sleep/忙等会与 _finish_locked 争锁死锁到超时。
                    self._cond.wait(remaining)
            finally:
                if added:
                    self._cancelling.discard(display)

    def get_job(self, job_id: str, *, session_id: str) -> dict | None:
        """按作业 id + 会话归属读记录; 跨会话抛 QueueError(job_forbidden), 不存在返回 None。"""
        return self._owned_job(job_id, session_id)

    def wait(self, job_id: str, timeout: float | None = None, *, session_id: str) -> dict:
        """等待作业进入终态或超时; 返回当前作业记录(超时时仍为 queued/running)。"""
        timeout_f = _validate_timeout(timeout)
        deadline = None if timeout_f is None else time.monotonic() + timeout_f
        with self._cond:
            while True:
                record = self._owned_job(job_id, session_id)
                if record is None:
                    raise StateError("job_not_found", f"作业不存在: {job_id}")
                if record.get("status") in TERMINAL_STATUSES:
                    return record
                remaining = None if deadline is None else deadline - time.monotonic()
                if remaining is not None and remaining <= 0:
                    return record
                self._cond.wait(remaining)

    def wait_idle(self, timeout: float | None = None) -> bool:
        """等待队列清空且无运行中作业; 超时返回 False。"""
        timeout_f = _validate_timeout(timeout)
        deadline = None if timeout_f is None else time.monotonic() + timeout_f
        with self._cond:
            while self._queue or self._running:
                remaining = None if deadline is None else deadline - time.monotonic()
                if remaining is not None and remaining <= 0:
                    return False
                self._cond.wait(remaining)
            return True

    def snapshot(self) -> dict:
        """队列现状: 排队/运行中的作业 id 列表与并发配置(供 host.queue 展示)。"""
        with self._cond:
            running = sorted(self._running)
            queued = list(self._queue)
            return {
                "concurrency": self.concurrency,
                "closed": self._closed,
                "running": running,
                "queued": queued,
                "running_count": len(running),
                "queued_count": len(queued),
            }

    def process_in_any_job(self, pid: int, created: int = 0) -> bool:
        """调用方进程是否属于任一在跑作业的进程树(委托执行器)。

        自定义 runner 未提供 process_in_any_job 时显式抛 QueueError(recursion_check_unavailable),
        不再静默返回 False; 非 Windows 由执行器按降级口径返回 False。
        """
        if self._process_checker is None:
            raise QueueError("recursion_check_unavailable", str(self.recursion_check_unavailable_reason))
        return bool(self._process_checker(pid, created))

    # ------------------------------------------------------------------ 调度 / 执行

    def _effective_timeout(self, job: dict) -> float:
        raw = job.get("timeout_seconds")
        if raw is None:
            return self.job_max_seconds
        try:
            value = float(raw)
        except (TypeError, ValueError):
            return self.job_max_seconds
        if not math.isfinite(value) or value <= 0:
            return self.job_max_seconds
        return min(value, self.job_max_seconds)

    def _pick_eligible_locked(self, skip: set[str] | None = None) -> str | None:
        """按 FIFO 扫描最早可跑作业: 同 clone / 同会话与运行中作业冲突则跳过; 非 queued 的陈旧项剔除。"""
        running_roots = {item.root_key for item in self._running.values() if item.root_key}
        running_sessions = {item.session_id for item in self._running.values() if item.session_id}
        skipped = skip or set()
        for job_id in list(self._queue):
            if job_id in skipped:
                continue
            try:
                job = self.store.get_job(job_id)
            except Exception:  # noqa: BLE001
                # 瞬时读失败/记录损坏: 保留队列项(不静默摘除), 继续向后扫描其它可跑作业
                continue
            if job is None or job.get("status") != _QUEUED:
                try:
                    self._queue.remove(job_id)
                except ValueError:
                    pass
                continue
            clone_key = _clone_key(job.get("root"), job.get("cwd"))
            session_id = str(job.get("session_id") or "")
            if clone_key and clone_key in running_roots:
                continue
            if session_id and session_id in running_sessions:
                continue
            return job_id
        return None

    def _pump_locked(self) -> None:
        """在持锁状态尽可能多地开跑可调度作业(不超过 concurrency)。"""
        if self._closed:
            return
        update_failed: set[str] = set()
        while len(self._running) < self.concurrency and self._queue:
            job_id = self._pick_eligible_locked(skip=update_failed)
            if job_id is None:
                return
            job = self.store.get_job(job_id)
            if job is None or job.get("status") != _QUEUED:
                try:
                    self._queue.remove(job_id)
                except ValueError:
                    pass
                continue
            started_at = self._clock()
            try:
                # 先成功落 running 再出队; update 失败时队列项原地保留并跳过该 id,
                # 继续扫描其它可跑作业(不退出整个 pump, 避免无冲突作业被无限期延迟/同 id 死循环)
                self.store.update_job(job_id, status=_RUNNING, started_at=started_at)
            except Exception:  # noqa: BLE001
                update_failed.add(job_id)
                self._cond.notify_all()
                continue
            try:
                self._queue.remove(job_id)
            except ValueError:
                pass
            info = _Running(
                job_id=job_id,
                root_key=_clone_key(job.get("root"), job.get("cwd")),
                session_id=str(job.get("session_id") or ""),
            )
            thread = None
            try:
                # 从落 running 成功后, 认领每一步都可回滚: Thread 构造、加入集合、start 任一处
                # 抛异常(资源耗尽可在构造或 start 两处触发)时 _run_job 从未执行、其 finally 兜底
                # 不会触发 —— 必须同步落终态并释放槽, 否则作业永久卡 running、占死唯一槽位
                # 使后续作业全部饿死。语义同 _run_job 内 runner 异常兜底: 落 failed。
                thread = threading.Thread(target=self._run_job, args=(job_id,), name=f"host-job-{job_id}", daemon=True)
                info.thread = thread
                self._threads.add(thread)
                self._running[job_id] = info
                thread.start()
            except Exception as exc:  # noqa: BLE001
                self._running.pop(job_id, None)
                if thread is not None:
                    self._threads.discard(thread)
                try:
                    self.store.update_job(
                        job_id,
                        status="failed",
                        rc=None,
                        elapsed=0.0,
                        finished_at=self._clock(),
                        timed_out=False,
                        log_path=None,
                        error=redact_credentials(f"{type(exc).__name__}: {exc}"),
                        pid=None,
                    )
                except Exception:  # noqa: BLE001
                    pass  # 落盘失败也不得占死槽位; 重启时 mark_unfinished_interrupted 兜底
                self._cond.notify_all()

    def _run_job(self, job_id: str) -> None:
        job = None
        try:
            job = self.store.require_job(job_id)
            timeout = self._effective_timeout(job)
            try:
                outcome = self._runner(job, timeout_seconds=timeout)
                if not isinstance(outcome, dict):
                    raise TypeError(f"runner 返回非 dict: {type(outcome).__name__}")
            except Exception as exc:  # runner 缺陷/启动失败不能拖垮队列线程
                outcome = {
                    "status": "failed",
                    "rc": None,
                    "elapsed": None,
                    "timed_out": False,
                    "log_path": None,
                    "error": redact_credentials(f"{type(exc).__name__}: {exc}"),
                    "pid": None,
                }
            try:
                self._finish_locked(job_id, job, outcome)
            except Exception:  # noqa: BLE001
                pass  # finally 兜底释放槽位并落 failed/internal_queue_error
        finally:
            with self._cond:
                if job_id in self._running:
                    # 兜底: 任何意外都必须释放槽位并落终态, 不能让作业永远卡在 running
                    self._running.pop(job_id, None)
                    try:
                        self.store.update_job(
                            job_id,
                            status="failed",
                            finished_at=self._clock(),
                            timed_out=False,
                            error="internal_queue_error",
                        )
                    except Exception:
                        pass
                    self._cond.notify_all()
                    self._pump_locked()
                current = threading.current_thread()
                self._threads.discard(current)

    def _finish_locked(self, job_id: str, job: dict, outcome: dict) -> None:
        finished_at = self._clock()
        status = str(outcome.get("status") or "").lower()
        timed_out_raw = outcome.get("timed_out")
        if isinstance(timed_out_raw, bool):
            timed_out = timed_out_raw
        else:
            timed_out = timed_out_raw is not None and bool(timed_out_raw)
        rc_raw = outcome.get("rc")
        rc = rc_raw if isinstance(rc_raw, int) and not isinstance(rc_raw, bool) else None
        if status == _CANCELLED:
            # 强杀取消优先裁决: 保留 error/timed_out=False, 不被 timed_out 或非 0 rc 归一化吞成 failed
            timed_out = False
        elif timed_out or status == "timed_out":
            status = "timed_out"
            timed_out = True
        elif status not in _RUNNER_STATUSES:
            status = "done" if rc == 0 else "failed"
        elif status == "done" and rc not in (None, 0):
            status = "failed"

        elapsed_raw = outcome.get("elapsed")
        if (
            isinstance(elapsed_raw, (int, float))
            and not isinstance(elapsed_raw, bool)
            and math.isfinite(float(elapsed_raw))
            and float(elapsed_raw) >= 0
        ):
            elapsed = float(elapsed_raw)
        else:
            started = job.get("started_at")
            if isinstance(started, (int, float)) and not isinstance(started, bool):
                elapsed = max(0.0, finished_at - float(started))
            else:
                elapsed = 0.0

        log_path = outcome.get("log_path")
        if not isinstance(log_path, str) or not log_path:
            log_path = None
        error = outcome.get("error")
        if error is not None and not isinstance(error, str):
            error = str(error)
        if isinstance(error, str):
            error = redact_credentials(error)
        if status == _CANCELLED and not error:
            error = "cancelled while running"  # 自定义 runner 仅给 status=cancelled 时补齐契约文案
        pid_raw = outcome.get("pid")
        pid = pid_raw if isinstance(pid_raw, int) and not isinstance(pid_raw, bool) else None
        if pid is None:
            pid = job.get("pid")

        with self._cond:
            self.store.update_job(
                job_id,
                status=status,
                rc=rc,
                elapsed=round(elapsed, 6),
                finished_at=finished_at,
                log_path=log_path,
                timed_out=timed_out,
                error=error,
                pid=pid,
            )
            self._running.pop(job_id, None)
            self._cond.notify_all()
            self._pump_locked()

    # ------------------------------------------------------------------ 关闭

    def shutdown(self, wait: bool = True, timeout: float | None = None) -> bool:
        """停止接收新作业并等待运行中作业收尾; 排队作业保留(重启后标 interrupted)。超时返回 False。"""
        timeout_f = _validate_timeout(timeout)
        with self._cond:
            self._closed = True
            self._cond.notify_all()
            deadline = None if timeout_f is None else time.monotonic() + timeout_f
            while self._running:
                if not wait:
                    return False
                remaining = None if deadline is None else deadline - time.monotonic()
                if remaining is not None and remaining <= 0:
                    return False
                self._cond.wait(remaining)
            return True