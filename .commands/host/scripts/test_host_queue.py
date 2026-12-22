"""host_queue.py 单测: FIFO 调度 / 默认串行 / 同 clone 同会话互斥 / 开跑计时 / 取消未开始 / 归属校验 / 递归兜底 / 故障恢复。

## 测试计划
- test_defaults_and_validation                   默认 concurrency=1/job_max_seconds=7200; 构造与 submit 非法参数; 关闭后拒绝提交; 默认执行器声明递归检查可用
- test_fifo_serial_default_concurrency           默认并发 1 时跨 clone 全局 FIFO 串行, 终态字段齐全
- test_concurrency_two_different_clones_parallel concurrency=2 时不同 clone 真正并行
- test_same_clone_serialized_despite_concurrency 同 clone 即使有空槽也串行; 同会话跨 clone 串行
- test_same_session_serialized_across_clones    同会话跨 clone 串行(不同 clone 也不得并行)
- test_same_clone_case_insensitive_windows       Windows 下路径大小写不同仍视为同 clone(仅 Windows)
- test_fifo_eligible_scan_skips_blocked_head     队头被同 clone 挡住时按 FIFO 扫描让后面无冲突作业先跑
- test_timeout_starts_when_running_and_caps      超时开跑才计时; 传执行器超时 = min(作业 timeout, job_max_seconds)
- test_cancel_queued_only                       仅本会话 queued 可取消(落盘 cancelled 且不再调度); 无强杀能力时运行中/终态/未知返回 False; 跨会话拒绝
- test_cancel_running_job_status_contract       running 触执行器强杀并同步等终态: cancelled/error/timed_out=False/finished_at/槽释放
- test_finish_locked_keeps_cancelled             _RUNNER_STATUSES 纳入 cancelled, 归一化回归(非 0 rc/timed_out 不吞成 failed)
- test_cancel_running_wait_timeout_and_deadlock 等待上限超时抛 cancel_timeout 且不持 _cond 死锁, 作业线程兜底收敛
- test_cancel_running_abort_failure             强杀抛错抛 cancel_failed 不谎报成功, 作业线程兜底收敛
- test_cancel_running_concurrent_repeated       并发重复 cancel 幂等(仅一者 True), 无死锁, 终态 cancelled
- test_cancel_running_without_aborter_capability 自定义 runner 无 cancel_job 能力时 running cancel 返回 False 不谎报成功
- test_cancel_running_aborter_returns_false_no_leak aborter 返回 False 不残留 _cancelling, 再次 cancel 可重新触发强杀
- test_cancel_running_converges_to_non_cancelled 强杀后收敛 done/failed/timed_out 时 cancel 返回 False 不谎报成功
- test_cancel_invalid_wait_timeout             cancel 的 wait_timeout 非法值(负数/bool/NaN/inf/非数值)抛 ValueError 且不触发强杀
- test_runner_failures_and_result_mapping        runner 异常/非 dict/非零 rc/未知 status/timed_out 归一化, 不拖垮队列
- test_runner_error_redacts_credentials          runner 异常文本里的 token 凭据在记录/落盘中被过滤
- test_snapshot_and_wait                         snapshot 状态; wait/wait_idle 超时与非法参数(含 NaN/inf); 未知作业报错
- test_shutdown                                  shutdown 拒新作业、保留排队项、超时返回 False
- test_process_in_any_job_delegation             自定义 runner 显式声明递归检查不可用并抛错; 带 checker 的执行器委托查询
- test_submit_session_containment                提交必须带会话记录; 会话/根/cwd 越界拒绝(cwd_outside_session/root_mismatch/session_mismatch)
- test_job_ownership_checks                      跨会话 get/cancel/wait 抛 job_forbidden; 本会话正常; 缺 session_id ValueError
- test_recursion_markers_rejected_not_queued     携带 COMMANDS_HOST_* 标记当场拒绝, 不入队, snapshot 为空
- test_recursion_caller_created_time_checks      缺 caller_created 拒绝; 错创建时间不误判; 命中进程树拒绝
- test_recursion_rejected_inside_running_job     运行中作业回调内再次提交被拒, snapshot 不含第二项, 结束后队列可排空且后续作业照常调度
- test_recursion_real_process_tree_windows       Windows: 真实阻塞作业进程树归属命中被拒, 错创建时间不误拒, 结束后不重放且槽位释放
- test_pick_retains_queue_on_read_error          store.get_job 瞬时异常保留队列项不静默摘除, 恢复后可调度且 FIFO 保持
- test_pump_update_failure_keeps_job             落 running 失败作业仍留在队列; 收尾 update 失败由 internal_queue_error 兜底并释放槽位
- test_pump_update_failure_continues_other_jobs 落 running 失败仅跳过该 id 并继续调度其它无冲突可跑作业(不退出整个 pump), 失败项随后重试成功
- test_pump_thread_start_failure_releases_slot 线程启动失败(资源耗尽)时同步落 failed 并释放并发槽, 作业不卡 running, 后续作业照常调度
- test_pump_thread_ctor_failure_releases_slot 线程构造失败(资源耗尽)同样同步落 failed 并释放槽, 覆盖构造与 start 两处异常面
- test_restart_recovery_marks_interrupted        重启: 新 JobStore mark_unfinished_interrupted 后 running/queued 均 interrupted, 新队列不重放, 重复调用幂等
"""
from __future__ import annotations

import os
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

SCRIPTS_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPTS_DIR))

import host_executor  # noqa: E402
import host_ids  # noqa: E402
import host_queue as hq  # noqa: E402
import host_state as hs  # noqa: E402

IS_WINDOWS = sys.platform == "win32"

TREE_HELPER = r'''
import os, subprocess, sys, time
raw = sys.argv[1:]
args = raw[2:]
child_script, child_pid_file, parent_pid_file = args[0], args[1], args[2]
release_file = args[3] if len(args) > 3 else ""
subprocess.Popen([sys.executable, child_script, child_pid_file])
with open(parent_pid_file, "w", encoding="utf-8") as fh:
    fh.write(str(os.getpid()))
deadline = time.time() + 30
while time.time() < deadline:
    if release_file and os.path.exists(release_file):
        break
    time.sleep(0.05)
'''

CHILD_SLEEP = r'''
import os, sys, time
with open(sys.argv[1], "w", encoding="utf-8") as fh:
    fh.write(str(os.getpid()))
time.sleep(30)
'''


class FakeRunner:
    """可控假执行器: 记录 start/end 顺序与并发数, 支持闸门(Event)与按任务定制返回。"""

    def __init__(
        self, *, delays=None, gates=None, results=None, raises=None, cancel_gates=None, cancel_raises=None,
        cancel_return_false=None, cancel_no_mark=None,
    ):
        self.lock = threading.Lock()
        self.events = []
        self.started = {}
        self.timeouts = {}
        self.active = set()
        self.max_active = 0
        self.delays = delays or {}
        self.gates = gates or {}
        self.results = results or {}
        self.raises = raises or {}
        self.job_tasks = {}
        self.cancel_calls = []
        self.cancel_triggered = set()
        self.cancel_gates = cancel_gates or {}
        self.cancel_raises = cancel_raises or {}
        self.cancel_return_false = set(cancel_return_false or ())
        self.cancel_no_mark = set(cancel_no_mark or ())

    def _event(self, task):
        with self.lock:
            ev = self.started.get(task)
            if ev is None:
                ev = self.started[task] = threading.Event()
            return ev

    def wait_started(self, task, timeout=5.0):
        return self._event(task).wait(timeout)

    def order(self, kind):
        with self.lock:
            return [t for k, t, _ in self.events if k == kind]

    def started_task(self, task):
        with self.lock:
            return any(k == "start" and t == task for k, t, _ in self.events)

    def cancel_job(self, job_id: str) -> bool:
        with self.lock:
            self.cancel_calls.append(str(job_id))
            task = self.job_tasks.get(str(job_id))
            if task in self.cancel_raises:
                raise self.cancel_raises[task]
            if task in self.cancel_return_false or task is None or task not in self.active:
                return False
            if task not in self.cancel_no_mark:
                self.cancel_triggered.add(task)
            gate = self.cancel_gates.get(task)
            if gate is not None:
                gate.set()
            return True

    def run_job(self, job, *, timeout_seconds=None):
        task = job["task"]
        ev = self._event(task)
        with self.lock:
            self.events.append(("start", task, time.monotonic()))
            self.timeouts[task] = timeout_seconds
            self.job_tasks[str(job.get("id"))] = task
            self.active.add(task)
            self.max_active = max(self.max_active, len(self.active))
        ev.set()
        try:
            gate = self.gates.get(task)
            if gate is not None and not gate.wait(timeout=15):
                raise RuntimeError(f"gate timeout: {task}")
            delay = self.delays.get(task, 0.0)
            if delay:
                time.sleep(delay)
            if task in self.raises:
                raise self.raises[task]
            if task in self.cancel_triggered:
                return {
                    "status": "cancelled", "rc": 1, "elapsed": 0.01, "timed_out": False,
                    "log_path": None, "error": "cancelled while running", "pid": 1234,
                }
            res = self.results.get(
                task,
                {"status": "done", "rc": 0, "elapsed": 0.01, "timed_out": False,
                 "log_path": None, "error": None, "pid": 1234},
            )
            if callable(res):
                res = res(job)
            return res
        finally:
            with self.lock:
                self.events.append(("end", task, time.monotonic()))
                self.active.discard(task)


class QueueTestBase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix="host-queue-test-")
        self.tmp = Path(self._tmp.name)
        self.addCleanup(self._tmp.cleanup)
        self.root_a = str(self.tmp / "clone-a")
        self.root_b = str(self.tmp / "clone-b")
        self.root_c = str(self.tmp / "clone-c")
        for root in (self.root_a, self.root_b, self.root_c):
            (Path(root) / ".commands").mkdir(parents=True, exist_ok=True)

    def ensure_root(self, root):
        root = str(root)
        (Path(root) / ".commands").mkdir(parents=True, exist_ok=True)
        return root

    def make_queue(self, runner, **kwargs):
        self.store = hs.JobStore(self.tmp / "data")
        kwargs.setdefault("job_max_seconds", 100)
        q = hq.JobQueue(self.store, runner=runner, **kwargs)
        self.addCleanup(self._cleanup_queue, q, runner)
        return q

    @staticmethod
    def _cleanup_queue(q, runner):
        if isinstance(runner, FakeRunner):
            for ev in list(runner.gates.values()):
                ev.set()
        try:
            q.shutdown(wait=True, timeout=10)
        except Exception:
            pass

    def session(self, sid, root):
        return {"id": sid, "root": root}

    def sub(self, q, task, *, root=None, session="sess-1", session_record=None, job_id=None, args=("--x",), **kwargs):
        root = self.ensure_root(root or self.root_a)
        session = session.strip()
        record = session_record if session_record is not None else self.session(session, root)
        return q.submit(
            session_id=session, root=root, cwd=root, task=task, args=list(args),
            job_id=job_id, session=record, **kwargs,
        )

    def join_thread(self, thread, timeout=20.0):
        thread.join(timeout=timeout)
        self.assertFalse(thread.is_alive(), f"作业线程 {timeout}s 未结束")


class QueueTest(QueueTestBase):
    def test_defaults_and_validation(self):
        store = hs.JobStore(self.tmp / "defaults")
        q = hq.JobQueue(store)
        self.addCleanup(lambda: q.shutdown(wait=False))
        self.assertEqual(q.concurrency, 1)
        self.assertEqual(q.concurrency, hs.DEFAULT_CONCURRENCY)
        self.assertEqual(q.job_max_seconds, 7200.0)
        self.assertEqual(q.job_max_seconds, hs.DEFAULT_JOB_MAX_SECONDS)
        self.assertIsInstance(q.executor, host_executor.JobExecutor)
        self.assertTrue(q.recursion_check_available)
        self.assertIsNone(q.recursion_check_unavailable_reason)

        runner = FakeRunner()
        q2 = self.make_queue(runner, concurrency=2, job_max_seconds=5)
        self.assertEqual(q2.concurrency, 2)
        self.assertEqual(q2.job_max_seconds, 5.0)
        self.assertIs(q2.executor, runner, "带 run_job 的 runner 对象被保留为 executor")
        self.assertFalse(q2.recursion_check_available)
        self.assertTrue(q2.recursion_check_unavailable_reason)

        for bad_conc in (0, -1, 1.5, True, "1", None):
            with self.assertRaises(ValueError, msg=repr(bad_conc)):
                hq.JobQueue(store, runner=runner, concurrency=bad_conc)
        for bad_max in (0, -1, float("inf"), float("nan"), True, "10", None):
            with self.assertRaises(ValueError, msg=repr(bad_max)):
                hq.JobQueue(store, runner=runner, job_max_seconds=bad_max)
        with self.assertRaises(ValueError):
            hq.JobQueue(store, runner=runner, clock="not-callable")
        with self.assertRaises(ValueError):
            hq.JobQueue(store, runner=object())

        for bad_timeout in (0, -1, True, float("inf"), float("nan"), "5"):
            with self.assertRaises(ValueError, msg=repr(bad_timeout)):
                self.sub(q2, "bad-timeout", timeout_seconds=bad_timeout)
        self.assertEqual(q2.snapshot()["queued_count"], 0)
        self.assertEqual(self.store.list_jobs(), [])

        q3 = self.make_queue(FakeRunner())
        q3.shutdown(wait=True, timeout=5)
        with self.assertRaises(hq.QueueError) as ctx:
            self.sub(q3, "after-close")
        self.assertEqual(ctx.exception.code, "queue_closed")
        with self.assertRaises(ValueError):
            q3.wait(host_ids.new_job_id(), timeout=-1, session_id="sess-1")
        with self.assertRaises(ValueError):
            q3.wait_idle(timeout=-1)

    def test_fifo_serial_default_concurrency(self):
        runner = FakeRunner(delays={"t1": 0.05, "t2": 0.05, "t3": 0.05})
        q = self.make_queue(runner)
        self.assertEqual(q.concurrency, 1)
        j1 = self.sub(q, "t1", root=self.root_a, session="s1")
        self.assertTrue(runner.wait_started("t1"))
        j2 = self.sub(q, "t2", root=self.root_b, session="s2")
        j3 = self.sub(q, "t3", root=self.root_c, session="s3")
        self.assertTrue(q.wait_idle(timeout=10))
        for job, sess in ((j1, "s1"), (j2, "s2"), (j3, "s3")):
            rec = q.wait(job["id"], timeout=5, session_id=sess)
            self.assertEqual(rec["status"], "done")
            self.assertEqual(rec["rc"], 0)
            self.assertGreater(rec["elapsed"], 0)
            self.assertFalse(rec["timed_out"])
            self.assertEqual(rec["pid"], 1234)
            self.assertIsNotNone(rec["started_at"])
            self.assertGreaterEqual(rec["finished_at"], rec["started_at"])
            self.assertEqual(q.get_job(job["id"], session_id=sess)["status"], "done")
        self.assertEqual(runner.order("start"), ["t1", "t2", "t3"])
        self.assertEqual(runner.order("end"), ["t1", "t2", "t3"])
        self.assertEqual(runner.max_active, 1)

    def test_concurrency_two_different_clones_parallel(self):
        gate1, gate2 = threading.Event(), threading.Event()
        runner = FakeRunner(gates={"p1": gate1, "p2": gate2})
        q = self.make_queue(runner, concurrency=2)
        j1 = self.sub(q, "p1", root=self.root_a, session="s1")
        self.assertTrue(runner.wait_started("p1", timeout=5))
        j2 = self.sub(q, "p2", root=self.root_b, session="s2")
        self.assertTrue(runner.wait_started("p2", timeout=5), "concurrency=2 时不同 clone 应并行开跑")
        self.assertEqual(runner.max_active, 2)
        gate1.set()
        gate2.set()
        self.assertTrue(q.wait_idle(timeout=10))
        self.assertEqual(q.get_job(j1["id"], session_id="s1")["status"], "done")
        self.assertEqual(q.get_job(j2["id"], session_id="s2")["status"], "done")

    def test_same_clone_serialized_despite_concurrency(self):
        gate_a1, gate_a2, gate_b1 = threading.Event(), threading.Event(), threading.Event()
        runner = FakeRunner(gates={"a1": gate_a1, "a2": gate_a2, "b1": gate_b1})
        q = self.make_queue(runner, concurrency=2)
        j_a1 = self.sub(q, "a1", root=self.root_a, session="s1")
        self.assertTrue(runner.wait_started("a1"))
        j_a2 = self.sub(q, "a2", root=self.root_a, session="s2")
        j_b1 = self.sub(q, "b1", root=self.root_b, session="s3")
        self.assertTrue(runner.wait_started("b1"), "不同 clone 的空闲槽位应允许启动")
        time.sleep(0.15)
        self.assertFalse(runner.started_task("a2"), "同 clone 作业不得与运行中作业并行")
        gate_a1.set()
        self.assertTrue(runner.wait_started("a2"), "前一个同 clone 作业结束后应启动")
        time.sleep(0.02)
        gate_b1.set()
        gate_a2.set()
        self.assertTrue(q.wait_idle(timeout=10))
        starts = {}
        ends = {}
        for kind, task, ts in runner.events:
            if kind == "start":
                starts[task] = ts
            else:
                ends[task] = ts
        self.assertGreaterEqual(starts["a2"], ends["a1"])
        for job, sess in ((j_a1, "s1"), (j_a2, "s2"), (j_b1, "s3")):
            self.assertEqual(q.get_job(job["id"], session_id=sess)["status"], "done")

    def test_same_session_serialized_across_clones(self):
        gate_a, gate_b, gate_c = threading.Event(), threading.Event(), threading.Event()
        runner = FakeRunner(gates={"sa": gate_a, "sb": gate_b, "sc": gate_c})
        q = self.make_queue(runner, concurrency=2)
        j_a = self.sub(q, "sa", root=self.root_a, session="same")
        self.assertTrue(runner.wait_started("sa"))
        j_b = self.sub(q, "sb", root=self.root_b, session="same")
        j_c = self.sub(q, "sc", root=self.root_c, session="other")
        self.assertTrue(runner.wait_started("sc"), "不同会话应占用空闲槽位")
        time.sleep(0.15)
        self.assertFalse(runner.started_task("sb"), "同会话跨 clone 必须串行")
        gate_a.set()
        self.assertTrue(runner.wait_started("sb"))
        gate_b.set()
        gate_c.set()
        self.assertTrue(q.wait_idle(timeout=10))
        times = {}
        for kind, task, ts in runner.events:
            times.setdefault((kind, task), ts)
        self.assertGreaterEqual(times[("start", "sb")], times[("end", "sa")])
        for job, sess in ((j_a, "same"), (j_b, "same"), (j_c, "other")):
            self.assertEqual(q.get_job(job["id"], session_id=sess)["status"], "done")

    @unittest.skipUnless(IS_WINDOWS, "Windows 路径大小写折叠专属")
    def test_same_clone_case_insensitive_windows(self):
        gate1, gate2 = threading.Event(), threading.Event()
        runner = FakeRunner(gates={"c1": gate1, "c2": gate2})
        q = self.make_queue(runner, concurrency=2)
        j1 = self.sub(q, "c1", root=self.root_a, session="s1")
        self.assertTrue(runner.wait_started("c1"))
        j2 = self.sub(q, "c2", root=self.root_a.upper(), session="s2",
                      session_record={"id": "s2", "root": self.root_a})
        self.assertFalse(runner.wait_started("c2", timeout=0.2), "大小写不同的同一路径应视为同 clone")
        gate1.set()
        self.assertTrue(runner.wait_started("c2", timeout=5))
        gate2.set()
        self.assertTrue(q.wait_idle(timeout=10))
        self.assertEqual(q.get_job(j2["id"], session_id="s2")["status"], "done")

    def test_fifo_eligible_scan_skips_blocked_head(self):
        gate_a, gate_b, gate_c = threading.Event(), threading.Event(), threading.Event()
        runner = FakeRunner(gates={"A": gate_a, "B": gate_b, "C": gate_c})
        q = self.make_queue(runner, concurrency=2)
        j_a = self.sub(q, "A", root=self.root_a, session="sA")
        self.assertTrue(runner.wait_started("A"))
        j_b = self.sub(q, "B", root=self.root_a, session="sB")  # 同 clone, 被 A 挡
        time.sleep(0.05)
        j_c = self.sub(q, "C", root=self.root_c, session="sC")
        self.assertTrue(runner.wait_started("C"), "队头被挡时应向后续扫描, 让无冲突作业先跑")
        self.assertFalse(runner.started_task("B"))
        gate_a.set()
        self.assertTrue(runner.wait_started("B"))
        gate_b.set()
        gate_c.set()
        self.assertTrue(q.wait_idle(timeout=10))
        self.assertEqual(runner.order("start"), ["A", "C", "B"])
        for job, sess in ((j_a, "sA"), (j_b, "sB"), (j_c, "sC")):
            self.assertEqual(q.get_job(job["id"], session_id=sess)["status"], "done")

    def test_timeout_starts_when_running_and_caps(self):
        gate_a = threading.Event()
        runner = FakeRunner(gates={"A": gate_a})
        q = self.make_queue(runner, concurrency=1, job_max_seconds=2.0)
        j_a = self.sub(q, "A", root=self.root_a, timeout_seconds=None)
        self.assertTrue(runner.wait_started("A"))
        self.assertEqual(runner.timeouts["A"], 2.0, "未指定 timeout 时用 job_max_seconds")
        j_b = self.sub(q, "B", root=self.root_b, timeout_seconds=0.5)
        time.sleep(0.25)
        self.assertNotIn("B", runner.timeouts, "排队时间不得计入 timeout/不得提前开跑")
        gate_a.set()
        rec_b = q.wait(j_b["id"], timeout=5, session_id="sess-1")
        self.assertEqual(rec_b["status"], "done")
        self.assertEqual(runner.timeouts["B"], 0.5)
        self.assertGreaterEqual(rec_b["started_at"] - rec_b["created_at"], 0.2)
        self.assertEqual(rec_b["timeout_seconds"], 0.5)
        self.assertEqual(rec_b["job_max_seconds"], 2.0)
        j_c = self.sub(q, "C", root=self.root_c, timeout_seconds=10)
        self.assertTrue(runner.wait_started("C"))
        self.assertEqual(runner.timeouts["C"], 2.0, "作业 timeout 超过 job_max_seconds 时取上限")
        rec_c = q.wait(j_c["id"], timeout=5, session_id="sess-1")
        self.assertEqual(rec_c["status"], "done")
        j_d = self.sub(q, "D", root=self.root_a, timeout_seconds=None)
        self.assertTrue(runner.wait_started("D"))
        self.assertEqual(runner.timeouts["D"], 2.0)
        q.wait(j_d["id"], timeout=5, session_id="sess-1")
        self.assertEqual(q.get_job(j_a["id"], session_id="sess-1")["status"], "done")

    def test_cancel_queued_only(self):
        gate_a = threading.Event()
        runner = FakeRunner(gates={"A": gate_a})
        q = self.make_queue(runner, concurrency=1)
        j_a = self.sub(q, "A", root=self.root_a, session="s1")
        self.assertTrue(runner.wait_started("A"))
        j_b = self.sub(q, "B", root=self.root_b, session="s2")
        j_c = self.sub(q, "C", root=self.root_c, session="s3")
        self.assertEqual(q.snapshot()["queued"], [j_b["id"], j_c["id"]])
        # 跨会话取消被拒且作业保持 queued
        with self.assertRaises(hq.QueueError) as ctx:
            q.cancel(j_b["id"], session_id="s1")
        self.assertEqual(ctx.exception.code, "job_forbidden")
        self.assertIn(j_b["id"], q.snapshot()["queued"])
        self.assertTrue(q.cancel(j_b["id"], session_id="s2"))
        rec_b = q.get_job(j_b["id"], session_id="s2")
        self.assertEqual(rec_b["status"], "cancelled")
        self.assertIn(rec_b["status"], hs.TERMINAL_STATUSES)
        self.assertIsNone(rec_b["started_at"])
        self.assertIsNotNone(rec_b["finished_at"])
        self.assertFalse(rec_b["timed_out"])
        self.assertEqual(q.snapshot()["queued"], [j_c["id"]])
        self.assertFalse(q.cancel(j_b["id"], session_id="s2"), "已取消不得重复取消")
        self.assertFalse(q.cancel(host_ids.new_job_id(), session_id="s1"), "不存在的作业返回 False")
        with self.assertRaises(host_ids.IdentifierError):
            q.cancel("not-a-job-id", session_id="s1")
        gate_a.set()
        self.assertTrue(q.wait_idle(timeout=10))
        self.assertEqual(q.get_job(j_a["id"], session_id="s1")["status"], "done")
        self.assertEqual(q.get_job(j_c["id"], session_id="s3")["status"], "done")
        self.assertFalse(runner.started_task("B"), "被取消的排队作业不得再开跑")
        self.assertFalse(q.cancel(j_c["id"], session_id="s3"), "终态作业不可取消")

    def test_runner_failures_and_result_mapping(self):
        runner = FakeRunner(
            results={
                "nonzero": {"status": "done", "rc": 3, "elapsed": 0.2},
                "failed_res": {"status": "failed", "rc": 2, "elapsed": 0.1, "error": "boom"},
                "timeout_res": {"status": "timed_out", "rc": 1, "timed_out": True, "elapsed": 0.3},
                "weird": {"status": "weird", "rc": 0, "elapsed": "bad"},
                "no_elapsed": {"status": "done", "rc": 0},
                "done_rc_none": {"status": "done", "rc": None, "elapsed": 0.05},
                "done_flag_timeout": {"status": "done", "rc": 0, "timed_out": True, "elapsed": 0.05},
                "badret": "not a dict",
            },
            raises={"raise": RuntimeError("explode")},
        )
        q = self.make_queue(runner, concurrency=1)
        tasks = ["nonzero", "failed_res", "timeout_res", "weird", "no_elapsed",
                 "done_rc_none", "done_flag_timeout", "raise", "badret"]
        jobs = {}
        for task in tasks:
            jobs[task] = self.sub(q, task, root=str(self.tmp / f"clone-{task}"), session=f"s-{task}")
        self.assertTrue(q.wait_idle(timeout=15))
        recs = {task: self.store.require_job(job["id"]) for task, job in jobs.items()}
        self.assertEqual(recs["nonzero"]["status"], "failed")
        self.assertEqual(recs["nonzero"]["rc"], 3)
        self.assertEqual(recs["nonzero"]["elapsed"], 0.2)
        self.assertEqual(recs["failed_res"]["status"], "failed")
        self.assertEqual(recs["failed_res"]["error"], "boom")
        self.assertEqual(recs["timeout_res"]["status"], "timed_out")
        self.assertTrue(recs["timeout_res"]["timed_out"])
        self.assertEqual(recs["timeout_res"]["rc"], 1)
        self.assertEqual(recs["weird"]["status"], "done")
        self.assertGreaterEqual(recs["weird"]["elapsed"], 0.0)
        self.assertEqual(recs["no_elapsed"]["status"], "done")
        self.assertGreaterEqual(recs["no_elapsed"]["elapsed"], 0.0)
        self.assertEqual(recs["done_rc_none"]["status"], "done")
        self.assertIsNone(recs["done_rc_none"]["rc"])
        self.assertEqual(recs["done_rc_none"]["elapsed"], 0.05)
        self.assertEqual(recs["done_flag_timeout"]["status"], "timed_out")
        self.assertTrue(recs["done_flag_timeout"]["timed_out"])
        self.assertEqual(recs["raise"]["status"], "failed")
        self.assertIn("RuntimeError: explode", recs["raise"]["error"])
        self.assertIsNone(recs["raise"]["rc"])
        self.assertIsNone(recs["raise"]["log_path"])
        self.assertEqual(recs["badret"]["status"], "failed")
        self.assertIn("TypeError", recs["badret"]["error"])
        self.assertIn("runner 返回非 dict", recs["badret"]["error"])
        self.assertEqual(runner.max_active, 1)
        self.assertEqual(len(self.store.list_jobs()), len(tasks))

    def test_runner_error_redacts_credentials(self):
        token = host_ids.new_token()
        compact = host_ids.token_key(token)
        runner = FakeRunner(raises={"leak": RuntimeError(f"bad token {token} compact {compact}")})
        q = self.make_queue(runner)
        job = self.sub(q, "leak", root=self.root_a, session="s1")
        rec = q.wait(job["id"], timeout=5, session_id="s1")
        self.assertEqual(rec["status"], "failed")
        self.assertNotIn(token, rec["error"])
        self.assertNotIn(compact, rec["error"].upper())
        self.assertIn("[token]", rec["error"])
        on_disk = self.store.require_job(job["id"])
        self.assertNotIn(token, on_disk["error"])
        self.assertNotIn(compact, on_disk["error"].upper())

    def test_snapshot_and_wait(self):
        gate_a = threading.Event()
        runner = FakeRunner(gates={"A": gate_a})
        q = self.make_queue(runner, concurrency=1)
        j_a = self.sub(q, "A", root=self.root_a, session="s1")
        self.assertTrue(runner.wait_started("A"))
        j_b = self.sub(q, "B", root=self.root_b, session="s2")
        snap = q.snapshot()
        self.assertEqual(snap["concurrency"], 1)
        self.assertFalse(snap["closed"])
        self.assertEqual(snap["running"], [j_a["id"]])
        self.assertEqual(snap["queued"], [j_b["id"]])
        self.assertEqual(snap["running_count"], 1)
        self.assertEqual(snap["queued_count"], 1)
        t0 = time.monotonic()
        rec_b = q.wait(j_b["id"], timeout=0.05, session_id="s2")
        self.assertEqual(rec_b["status"], "queued")
        self.assertLess(time.monotonic() - t0, 1.0)
        self.assertEqual(q.wait(j_a["id"], timeout=0.02, session_id="s1")["status"], "running")
        # 非法 timeout: 负数/NaN/inf/bool/字符串均 ValueError 且不阻塞
        for bad in (-0.5, float("nan"), float("inf"), float("-inf"), True, "1"):
            t0 = time.monotonic()
            with self.assertRaises(ValueError, msg=repr(bad)):
                q.wait(j_b["id"], timeout=bad, session_id="s2")
            with self.assertRaises(ValueError, msg=repr(bad)):
                q.wait_idle(timeout=bad)
            self.assertLess(time.monotonic() - t0, 1.0)
        with self.assertRaises(ValueError):
            q.shutdown(wait=False, timeout=float("nan"))
        self.assertFalse(q.wait_idle(timeout=0.05))
        with self.assertRaises(hs.StateError) as ctx:
            q.wait(host_ids.new_job_id(), timeout=0.01, session_id="s2")
        self.assertEqual(ctx.exception.code, "job_not_found")
        gate_a.set()
        self.assertTrue(q.wait_idle(timeout=10))
        rec_b = q.wait(j_b["id"], timeout=5, session_id="s2")
        self.assertEqual(rec_b["status"], "done")
        snap = q.snapshot()
        self.assertEqual((snap["running_count"], snap["queued_count"]), (0, 0))

    def test_shutdown(self):
        gate_a = threading.Event()
        runner = FakeRunner(gates={"A": gate_a})
        q = self.make_queue(runner, concurrency=1)
        j_a = self.sub(q, "A", root=self.root_a, session="s1")
        self.assertTrue(runner.wait_started("A"))
        j_b = self.sub(q, "B", root=self.root_b, session="s2")
        self.assertFalse(q.shutdown(wait=False))
        self.assertTrue(q.snapshot()["closed"])
        with self.assertRaises(hq.QueueError) as ctx:
            self.sub(q, "C", root=self.root_c, session="s3")
        self.assertEqual(ctx.exception.code, "queue_closed")
        gate_a.set()
        self.assertTrue(q.shutdown(wait=True, timeout=10))
        self.assertEqual(q.get_job(j_a["id"], session_id="s1")["status"], "done")
        self.assertEqual(q.get_job(j_b["id"], session_id="s2")["status"], "queued", "排队项保留, 重启后标 interrupted")
        self.assertEqual(q.snapshot()["queued"], [j_b["id"]])
        self.assertFalse(q.wait_idle(timeout=0.05))

        gate_x = threading.Event()
        runner2 = FakeRunner(gates={"X": gate_x})
        q2 = self.make_queue(runner2, concurrency=1)
        j_x = self.sub(q2, "X", root=self.root_a, session="s1")
        self.assertTrue(runner2.wait_started("X"))
        self.assertFalse(q2.shutdown(wait=True, timeout=0.05))
        gate_x.set()
        self.assertTrue(q2.shutdown(wait=True, timeout=10))
        self.assertEqual(q2.get_job(j_x["id"], session_id="s1")["status"], "done")

    def test_process_in_any_job_delegation(self):
        q = self.make_queue(lambda job, timeout_seconds=None: {"status": "done", "rc": 0})
        self.assertIsNone(q.executor)
        self.assertFalse(q.recursion_check_available)
        with self.assertRaises(hq.QueueError) as ctx:
            q.process_in_any_job(42)
        self.assertEqual(ctx.exception.code, "recursion_check_unavailable")
        with self.assertRaises(hq.QueueError) as ctx:
            self.sub(q, "pid-guard", caller_pid=123, caller_created=456)
        self.assertEqual(ctx.exception.code, "recursion_check_unavailable")
        self.assertEqual(self.store.list_jobs(), [])

        class DummyExecutor:
            def __init__(self):
                self.calls = []

            def run_job(self, job, *, timeout_seconds=None):
                return {"status": "done", "rc": 0, "elapsed": 0.0}

            def process_in_any_job(self, pid, created=0):
                self.calls.append((pid, created))
                return pid == 42

        dummy = DummyExecutor()
        q2 = self.make_queue(dummy)
        self.assertIs(q2.executor, dummy)
        self.assertTrue(q2.recursion_check_available)
        self.assertTrue(q2.process_in_any_job(42, 99))
        self.assertFalse(q2.process_in_any_job(7))
        self.assertEqual(dummy.calls, [(42, 99), (7, 0)])
        j = self.sub(q2, "dummy-task", root=self.root_a)
        self.assertEqual(q2.wait(j["id"], timeout=5, session_id="sess-1")["status"], "done")

    def test_submit_session_containment(self):
        runner = FakeRunner()
        q = self.make_queue(runner)
        sub_dir = Path(self.root_a) / "pkg"
        sub_dir.mkdir()
        outside = self.tmp / "outside-clone"
        (outside / ".commands").mkdir(parents=True)
        # 缺会话记录/会话标识不匹配
        with self.assertRaises(hq.QueueError) as ctx:
            q.submit(session_id="s1", root=self.root_a, cwd=self.root_a, task="t", session=None)
        self.assertEqual(ctx.exception.code, "session_required")
        with self.assertRaises(hq.QueueError) as ctx:
            q.submit(session_id="s1", root=self.root_a, cwd=self.root_a, task="t", session={"id": "s2", "root": self.root_a})
        self.assertEqual(ctx.exception.code, "session_mismatch")
        # 根与会话绑定根不一致
        with self.assertRaises(hq.QueueError) as ctx:
            q.submit(session_id="s1", root=self.root_b, cwd=self.root_b, task="t", session={"id": "s1", "root": self.root_a})
        self.assertEqual(ctx.exception.code, "root_mismatch")
        # cwd 越出会话根(其它 clone / .. 逃逸)
        for bad_cwd in (str(outside), os.path.join(self.root_a, "..", "outside-clone")):
            with self.assertRaises(hq.QueueError) as ctx:
                q.submit(session_id="s1", root=self.root_a, cwd=bad_cwd, task="t", session={"id": "s1", "root": self.root_a})
            self.assertEqual(ctx.exception.code, "cwd_outside_session")
        for bad_cwd in ("", "  ", "bad\x00cwd", "bad\ncwd"):
            with self.assertRaises(ValueError):
                q.submit(session_id="s1", root=self.root_a, cwd=bad_cwd, task="t", session={"id": "s1", "root": self.root_a})
        with self.assertRaises(hq.QueueError) as ctx:
            q.submit(session_id="s1", root=str(self.tmp / "missing-root"), cwd=self.root_a, task="t", session={"id": "s1", "root": self.root_a})
        self.assertEqual(ctx.exception.code, "bad_root")
        self.assertEqual(self.store.list_jobs(), [])
        self.assertEqual(q.snapshot()["queued"], [])
        # 本根子目录归一放行, 记录落 canonical root/绝对 cwd
        j = q.submit(session_id="s1", root=self.root_a, cwd=str(sub_dir), task="t", args=[], session={"id": "s1", "root": self.root_a})
        rec = q.wait(j["id"], timeout=5, session_id="s1")
        self.assertEqual(rec["status"], "done")
        self.assertEqual(os.path.normcase(rec["cwd"]), os.path.normcase(os.path.realpath(sub_dir)))
        self.assertEqual(os.path.normcase(rec["root"]), os.path.normcase(os.path.realpath(self.root_a)))

    def test_job_ownership_checks(self):
        runner = FakeRunner(delays={"t": 0.01})
        q = self.make_queue(runner)
        j_alice = self.sub(q, "t", root=self.root_a, session="alice", job_id=host_ids.new_job_id())
        j_bob = self.sub(q, "t", root=self.root_b, session="bob")
        self.assertTrue(q.wait_idle(timeout=5))
        self.assertEqual(q.get_job(j_alice["id"], session_id="alice")["status"], "done")
        with self.assertRaises(hq.QueueError) as ctx:
            q.get_job(j_alice["id"], session_id="bob")
        self.assertEqual(ctx.exception.code, "job_forbidden")
        with self.assertRaises(hq.QueueError) as ctx:
            q.wait(j_alice["id"], timeout=0.1, session_id="bob")
        self.assertEqual(ctx.exception.code, "job_forbidden")
        with self.assertRaises(hq.QueueError) as ctx:
            q.cancel(j_alice["id"], session_id="bob")
        self.assertEqual(ctx.exception.code, "job_forbidden")
        self.assertEqual(q.get_job(host_ids.new_job_id(), session_id="alice"), None)
        with self.assertRaises(ValueError):
            q.get_job(j_alice["id"], session_id="  ")
        with self.assertRaises(ValueError):
            q.wait(j_alice["id"], timeout=0.1, session_id=None)
        with self.assertRaises(ValueError):
            q.cancel(j_alice["id"], session_id="")
        self.assertEqual(q.get_job(j_bob["id"], session_id="bob")["status"], "done")

    def test_recursion_markers_rejected_not_queued(self):
        runner = FakeRunner()
        q = self.make_queue(runner)
        for markers in (
            {"COMMANDS_HOST_JOB": "K7M2-X9QD"},
            {"commands_host_session": "s"},
            {"PATH": "x", "COMMANDS_HOST_FOO": "1"},
            ["COMMANDS_HOST_JOB=K7M2-X9QD"],
            [b"COMMANDS_HOST_SESSION"],
        ):
            with self.assertRaises(hq.QueueError, msg=repr(markers)) as ctx:
                self.sub(q, "t", root=self.root_a, caller_markers=markers)
            self.assertEqual(ctx.exception.code, "recursion_blocked")
        self.assertEqual(self.store.list_jobs(), [])
        self.assertEqual(q.snapshot()["queued_count"], 0)
        self.assertEqual(q.snapshot()["running_count"], 0)
        # 无标记/无关注释标记放行
        j = self.sub(q, "ok", root=self.root_a, caller_markers={"PATH": "x"})
        self.assertEqual(q.wait(j["id"], timeout=5, session_id="sess-1")["status"], "done")
        self.assertIsNone(q.check_forward_allowed({"PATH": "x"}))

    def test_recursion_caller_created_time_checks(self):
        class CreatedChecker:
            def __init__(self):
                self.calls = []

            def run_job(self, job, *, timeout_seconds=None):
                return {"status": "done", "rc": 0, "elapsed": 0.0}

            def process_in_any_job(self, pid, created=0):
                self.calls.append((pid, created))
                return pid == 42 and created == 777

        checker = CreatedChecker()
        q = self.make_queue(checker)
        for bad_pid in (0, -1, True, "42"):
            with self.assertRaises(hq.QueueError) as ctx:
                self.sub(q, "t", root=self.root_a, caller_pid=bad_pid, caller_created=777)
            self.assertEqual(ctx.exception.code, "bad_caller_pid")
        for bad_created in (0, -1, None, True, "777"):
            with self.assertRaises(hq.QueueError) as ctx:
                self.sub(q, "t", root=self.root_a, caller_pid=42, caller_created=bad_created)
            self.assertEqual(ctx.exception.code, "caller_created_required")
        # 错创建时间: 不误判为作业树成员, 允许提交并完成
        j_wrong = self.sub(q, "wrong-created", root=self.root_a, caller_pid=42, caller_created=778)
        self.assertEqual(q.wait(j_wrong["id"], timeout=5, session_id="sess-1")["status"], "done")
        # 命中(正确 PID+创建时间) -> 拒绝且不入队
        before = len(self.store.list_jobs())
        with self.assertRaises(hq.QueueError) as ctx:
            self.sub(q, "hit", root=self.root_b, session="s2", caller_pid=42, caller_created=777)
        self.assertEqual(ctx.exception.code, "recursion_blocked")
        self.assertEqual(len(self.store.list_jobs()), before)
        self.assertIn((42, 777), checker.calls)

    def test_recursion_rejected_inside_running_job(self):
        class SelfCallbackExecutor:
            def __init__(self, root_inner, root_other):
                self.root_inner = root_inner
                self.root_other = root_other
                self.q = None
                self.inner_codes = []
                self.snapshot_inside = None

            def run_job(self, job, *, timeout_seconds=None):
                if job["task"] == "outer":
                    for kwargs in (
                        {"caller_pid": 999, "caller_created": 777},
                        {"caller_markers": {"COMMANDS_HOST_JOB": "X"}},
                    ):
                        try:
                            self.q.submit(
                                session_id="inner", root=self.root_inner, cwd=self.root_inner,
                                task="inner", args=[], session={"id": "inner", "root": self.root_inner},
                                **kwargs,
                            )
                        except hq.QueueError as exc:
                            self.inner_codes.append(exc.code)
                    self.snapshot_inside = self.q.snapshot()
                return {"status": "done", "rc": 0, "elapsed": 0.01}

            def process_in_any_job(self, pid, created=0):
                return pid == 999 and created == 777

        root_inner = self.ensure_root(self.tmp / "clone-inner")
        root_other = self.ensure_root(self.tmp / "clone-after")
        executor = SelfCallbackExecutor(root_inner, root_other)
        q = self.make_queue(executor)
        executor.q = q
        j_outer = self.sub(q, "outer", root=self.root_a, session="outer")
        self.assertTrue(q.wait_idle(timeout=10))
        self.assertEqual(executor.inner_codes, ["recursion_blocked", "recursion_blocked"])
        self.assertEqual(executor.snapshot_inside["running"], [j_outer["id"]])
        self.assertEqual(executor.snapshot_inside["queued_count"], 0)
        self.assertEqual([rec["id"] for rec in self.store.list_jobs()], [j_outer["id"]])
        self.assertEqual(q.get_job(j_outer["id"], session_id="outer")["status"], "done")
        # 槽位释放, 后续作业照常调度, 队列可排空
        j_after = self.sub(q, "after", root=root_other, session="after")
        self.assertEqual(q.wait(j_after["id"], timeout=5, session_id="after")["status"], "done")
        self.assertTrue(q.wait_idle(timeout=5))

    @unittest.skipUnless(IS_WINDOWS, "Windows 真实进程树归属专属")
    def test_recursion_real_process_tree_windows(self):
        clone = self.tmp / "clone-real-outer"
        (clone / ".commands").mkdir(parents=True)
        helper = clone / "helper.py"
        helper.write_text(TREE_HELPER, encoding="utf-8")
        (clone / "commands.cmd").write_text(f'@echo off\r\n"{sys.executable}" "{helper}" %*\r\n', encoding="utf-8")
        child = clone / "child.py"
        child.write_text(CHILD_SLEEP, encoding="utf-8")
        child_pid_file = clone / "child.pid"
        parent_pid_file = clone / "parent.pid"
        release_file = clone / "release.flag"
        inner = self.ensure_root(self.tmp / "clone-real-inner")
        (Path(inner) / "commands.cmd").write_text('@echo off\r\necho inner\r\n', encoding="utf-8")
        final_clone = self.ensure_root(self.tmp / "clone-real-final")
        (Path(final_clone) / "commands.cmd").write_text('@echo off\r\necho final\r\n', encoding="utf-8")

        store = hs.JobStore(self.tmp / "real-data")
        q = hq.JobQueue(store, concurrency=1, job_max_seconds=30)
        self.addCleanup(lambda: q.shutdown(wait=False))
        self.assertTrue(q.recursion_check_available)
        outer_session = {"id": "outer", "root": str(clone)}
        j_outer = q.submit(
            session_id="outer", root=str(clone), cwd=str(clone), task="test.full",
            args=[str(child), str(child_pid_file), str(parent_pid_file), str(release_file)],
            session=outer_session,
        )
        try:
            deadline = time.monotonic() + 10
            pids = None
            while time.monotonic() < deadline:
                try:
                    p_text = parent_pid_file.read_text(encoding="utf-8").strip()
                    c_text = child_pid_file.read_text(encoding="utf-8").strip()
                    if p_text and c_text:
                        pids = (int(p_text), int(c_text))
                        break
                except OSError:
                    pass
                time.sleep(0.05)
            self.assertIsNotNone(pids, "真实作业未写出 pid 文件")
            parent_pid = pids[0]
            created = host_executor.process_creation_time(parent_pid)
            self.assertIsNotNone(created)
            # 命中真实作业进程树: 拒绝且不入队, snapshot 不含第二项
            with self.assertRaises(hq.QueueError) as ctx:
                q.submit(
                    session_id="intruder", root=inner, cwd=inner, task="test.full", args=[],
                    session={"id": "intruder", "root": inner}, caller_pid=parent_pid, caller_created=created,
                )
            self.assertEqual(ctx.exception.code, "recursion_blocked")
            snap = q.snapshot()
            self.assertEqual(snap["running"], [j_outer["id"]])
            self.assertEqual(snap["queued_count"], 0)
            self.assertEqual([rec["id"] for rec in store.list_jobs()], [j_outer["id"]])
            # 错创建时间: 不误判为作业树, 允许入队(concurrency=1 -> 排队), 随后取消
            j_wrong = q.submit(
                session_id="intruder", root=inner, cwd=inner, task="test.full", args=[],
                session={"id": "intruder", "root": inner}, caller_pid=parent_pid, caller_created=created + 1,
            )
            self.assertIn(j_wrong["id"], q.snapshot()["queued"])
            self.assertTrue(q.cancel(j_wrong["id"], session_id="intruder"))
            self.assertEqual(q.snapshot()["queued_count"], 0)
        finally:
            release_file.write_text("go", encoding="utf-8")
        rec_outer = q.wait(j_outer["id"], timeout=15, session_id="outer")
        self.assertEqual(rec_outer["status"], "done")
        self.assertTrue(q.wait_idle(timeout=10))
        # 作业结束后槽位释放、归属查询不再命中; 同一 PID/创建时间提交放行且正常完成
        self.assertFalse(q.process_in_any_job(parent_pid, created))
        j_final = q.submit(
            session_id="final", root=final_clone, cwd=final_clone, task="test.full", args=[],
            session={"id": "final", "root": final_clone}, caller_pid=parent_pid, caller_created=created,
        )
        rec_final = q.wait(j_final["id"], timeout=10, session_id="final")
        self.assertEqual(rec_final["status"], "done")
        self.assertTrue(q.wait_idle(timeout=5))

    def test_pick_retains_queue_on_read_error(self):
        runner = FakeRunner()
        q = self.make_queue(runner, concurrency=1)
        orig_get = self.store.get_job

        def flaky(job_id):
            record = orig_get(job_id)
            if record is not None and record.get("task") == "A":
                raise hs.StateError("read_failed", "transient read failure")
            return record

        with mock.patch.object(self.store, "get_job", side_effect=flaky):
            # 提交 A 时读取异常: 保留在内存队列, 不静默摘除, 磁盘仍是 queued
            j_a = self.sub(q, "A", root=self.root_a, session="s1")
            self.assertEqual(q.snapshot()["queued"], [j_a["id"]])
            self.assertEqual(q.snapshot()["running_count"], 0)
            self.assertEqual(orig_get(j_a["id"])["status"], "queued")
            # A 仍读失败时, 后续无冲突作业 B 先跑; A 保留队首等待重试
            j_b = self.sub(q, "B", root=self.root_b, session="s2")
            self.assertTrue(runner.wait_started("B", timeout=5))
            b_done = q.wait(j_b["id"], timeout=5, session_id="s2")
            self.assertEqual(b_done["status"], "done")
            self.assertEqual(q.snapshot()["queued"], [j_a["id"]])
            self.assertEqual(orig_get(j_a["id"])["status"], "queued")
        # 读取恢复后, 新提交触发 pump: A 先于 C 调度, 队列最终排空
        j_c = self.sub(q, "C", root=self.root_c, session="s3")
        self.assertTrue(q.wait_idle(timeout=10))
        self.assertEqual(runner.order("start"), ["B", "A", "C"])
        for job, sess in ((j_a, "s1"), (j_b, "s2"), (j_c, "s3")):
            self.assertEqual(q.get_job(job["id"], session_id=sess)["status"], "done")

    def test_pump_update_failure_keeps_job(self):
        # 场景 1: 落 running 失败 -> 作业仍留在队列, 后续 pump 重试成功
        runner = FakeRunner()
        q = self.make_queue(runner, concurrency=1)
        orig_update = self.store.update_job
        fail_running = {"left": 1}

        def flaky_running(job_id, **fields):
            if fields.get("status") == "running" and fail_running["left"] > 0:
                fail_running["left"] -= 1
                raise hs.StateError("write_failed", "disk hiccup")
            return orig_update(job_id, **fields)

        with mock.patch.object(self.store, "update_job", side_effect=flaky_running):
            j_a = self.sub(q, "A", root=self.root_a, session="s1")
            self.assertFalse(runner.started_task("A"))
            self.assertEqual(q.snapshot()["queued"], [j_a["id"]])
            self.assertEqual(q.snapshot()["running_count"], 0)
            self.assertEqual(self.store.require_job(j_a["id"])["status"], "queued")
            j_b = self.sub(q, "B", root=self.root_b, session="s2")
            self.assertTrue(q.wait_idle(timeout=10))
        self.assertEqual(runner.order("start"), ["A", "B"])
        for job, sess in ((j_a, "s1"), (j_b, "s2")):
            self.assertEqual(q.get_job(job["id"], session_id=sess)["status"], "done")

        # 场景 2: 收尾 update_job 失败 -> finally 兜底落 failed/internal_queue_error, 释放槽位后续可调度
        runner2 = FakeRunner(results={"F": {"status": "done", "rc": 0, "elapsed": 0.01}})
        q2 = self.make_queue(runner2, concurrency=1)
        orig_update2 = self.store.update_job
        fail_finish = {"left": 1}

        def flaky_finish(job_id, **fields):
            if fields.get("status") == "done" and "elapsed" in fields and fail_finish["left"] > 0:
                fail_finish["left"] -= 1
                raise hs.StateError("write_failed", "finish hiccup")
            return orig_update2(job_id, **fields)

        with mock.patch.object(self.store, "update_job", side_effect=flaky_finish):
            j_f = self.sub(q2, "F", root=self.root_a, session="f1")
            self.assertTrue(q2.wait_idle(timeout=10))
            self.assertEqual(q2.snapshot()["running_count"], 0)
            self.assertEqual(q2.snapshot()["queued_count"], 0)
            rec = self.store.require_job(j_f["id"])
            self.assertEqual(rec["status"], "failed")
            self.assertEqual(rec["error"], "internal_queue_error")
            j_next = self.sub(q2, "N", root=self.root_b, session="n1")
            self.assertTrue(q2.wait_idle(timeout=10))
        self.assertEqual(q2.get_job(j_next["id"], session_id="n1")["status"], "done")

    def test_pump_thread_start_failure_releases_slot(self):
        #线程启动失败(资源耗尽 RuntimeError)时 _run_job 从未执行, 其 finally 兜底不会触发;
        # 必须同步落 failed 并释放并发槽, 否则作业永久卡 running、占死 concurrency=1 唯一槽。
        runner = FakeRunner()
        q = self.make_queue(runner, concurrency=1)

        class BrokenThread:
            def __init__(self, *a, **kw):
                pass

            def start(self):
                raise RuntimeError("can't start new thread")

        with mock.patch.object(hq.threading, "Thread", BrokenThread):
            j_bad = self.sub(q, "BAD", root=self.root_a, session="bad")
        rec = self.store.require_job(j_bad["id"])
        self.assertEqual(rec["status"], "failed")
        self.assertIn("RuntimeError", rec["error"])
        self.assertIsNotNone(rec["finished_at"])
        self.assertIsNone(rec["pid"])
        self.assertFalse(runner.started_task("BAD"))
        self.assertEqual(q.snapshot()["running_count"], 0)
        self.assertEqual(q.snapshot()["queued_count"], 0)

        #槽位已释放: 后续作业必须能正常调度执行, 不被僵死作业饿死
        j_next = self.sub(q, "NEXT", root=self.root_b, session="next")
        self.assertTrue(q.wait_idle(timeout=10))
        self.assertEqual(q.get_job(j_next["id"], session_id="next")["status"], "done")
        self.assertTrue(runner.started_task("NEXT"))

    def test_pump_thread_ctor_failure_releases_slot(self):
        #资源耗尽也可在 threading.Thread 构造阶段抛异常(不止 start); 同样必须同步落 failed
        # 并释放槽, 否则作业永久卡 running、占死唯一槽。
        runner = FakeRunner()
        q = self.make_queue(runner, concurrency=1)

        class BrokenCtorThread:
            def __init__(self, *a, **kw):
                raise RuntimeError("can't start new thread")

        with mock.patch.object(hq.threading, "Thread", BrokenCtorThread):
            j_bad = self.sub(q, "CTOR", root=self.root_a, session="ctor")
        rec = self.store.require_job(j_bad["id"])
        self.assertEqual(rec["status"], "failed")
        self.assertIn("RuntimeError", rec["error"])
        self.assertIsNotNone(rec["finished_at"])
        self.assertFalse(runner.started_task("CTOR"))
        self.assertEqual(q.snapshot()["running_count"], 0)

        j_next = self.sub(q, "NEXT2", root=self.root_b, session="next2")
        self.assertTrue(q.wait_idle(timeout=10))
        self.assertEqual(q.get_job(j_next["id"], session_id="next2")["status"], "done")

    def test_pump_update_failure_continues_other_jobs(self):
        # F34: A 落 running 失败时只跳过 A 并继续扫描, 同批中无冲突的 B 必须立刻开跑;
        # A 留在队列, 后续事件(如 B 收尾)触发 pump 时重试成功; 不得对同一 id 死循环。
        runner = FakeRunner()
        q = self.make_queue(runner, concurrency=1)
        orig_update = self.store.update_job
        state = {"fail_a": True}
        calls = []
        seen_job_ids = []

        def flaky_a(job_id, **fields):
            if job_id not in seen_job_ids:
                seen_job_ids.append(job_id)
            calls.append((job_id, fields.get("status")))
            first_job = seen_job_ids[0]
            if job_id == first_job and fields.get("status") == "running" and state["fail_a"]:
                raise hs.StateError("write_failed", "running hiccup")
            if job_id != first_job and fields.get("status") == "running":
                state["fail_a"] = False  # B 成功落 running 后恢复 A, 供后续 pump 重试
            return orig_update(job_id, **fields)

        with mock.patch.object(self.store, "update_job", side_effect=flaky_a):
            # A 排在队首, B 随后提交: B 的提交触发 pump, A 落 running 失败后必须继续扫描到 B
            j_a = self.sub(q, "A", root=self.root_a, session="s1")
            # 等 A 提交触发的首次 pump 结束(A 仍在排队)
            self.assertEqual(q.snapshot()["queued"], [j_a["id"]])
            j_b = self.sub(q, "B", root=self.root_b, session="s2")
            self.assertTrue(q.wait_idle(timeout=10))
        self.assertEqual(runner.order("start"), ["B", "A"], "A 落 running 失败不得阻塞同批 B; B 完成后 A 重试成功")
        self.assertEqual(q.get_job(j_a["id"], session_id="s1")["status"], "done")
        self.assertEqual(q.get_job(j_b["id"], session_id="s2")["status"], "done")
        self.assertLessEqual(calls.count((j_a["id"], "running")), 3, "同一 pump 内不得对失败 id 死循环")

    def test_restart_recovery_marks_interrupted(self):
        gate_a = threading.Event()
        runner = FakeRunner(gates={"A": gate_a})
        q1 = self.make_queue(runner, concurrency=1)
        j_a = self.sub(q1, "A", root=self.root_a, session="s1")
        self.assertTrue(runner.wait_started("A"))
        j_b = self.sub(q1, "B", root=self.root_b, session="s2")
        self.assertFalse(q1.shutdown(wait=False))  # 模拟 daemon 停机: 停止接收, 不等待运行中作业
        # 新 daemon 实例: 重启恢复把 running/queued 都标 interrupted, 不重放
        store2 = hs.JobStore(self.tmp / "data")
        affected = store2.mark_unfinished_interrupted(now=time.time())
        self.assertEqual(affected, [j_a["id"], j_b["id"]])
        self.assertEqual(store2.require_job(j_a["id"])["status"], "interrupted")
        self.assertEqual(store2.require_job(j_b["id"])["status"], "interrupted")
        self.assertEqual(store2.require_job(j_a["id"])["error"], "daemon_restart")
        runner2 = FakeRunner()
        q2 = hq.JobQueue(store2, runner=runner2, concurrency=1)
        self.addCleanup(lambda: q2.shutdown(wait=False))
        self.assertTrue(q2.wait_idle(timeout=0.2))
        self.assertEqual(runner2.events, [], "重启后不得自动重放 interrupted 作业")
        self.assertEqual(q2.snapshot()["queued_count"], 0)
        self.assertEqual(q2.snapshot()["running_count"], 0)
        # 重复调用幂等
        self.assertEqual(store2.mark_unfinished_interrupted(now=time.time() + 10), [])
        self.assertEqual(store2.require_job(j_a["id"])["status"], "interrupted")
        # 清理: 释放旧队列被闸门挡住的线程
        gate_a.set()
        q1.shutdown(wait=True, timeout=5)


class CancelRunningJobTest(QueueTestBase):
    """running 作业强杀取消: 同步确认 / 终态契约 / 归一化回归 / 死锁与超时边界。"""

    def test_cancel_running_job_status_contract(self):
        gate_a = threading.Event()
        runner = FakeRunner(gates={"A": gate_a})
        q = self.make_queue(runner, concurrency=1)
        j_a = self.sub(q, "A", root=self.root_a, session="s1")
        self.assertTrue(runner.wait_started("A"))
        j_b = self.sub(q, "B", root=self.root_b, session="s2")
        timer = threading.Timer(0.15, gate_a.set)
        timer.start()
        try:
            self.assertTrue(q.cancel(j_a["id"], session_id="s1", wait_timeout=5.0),
                            "强杀后应同步等终态落盘并返回成功")
        finally:
            timer.cancel()
        rec_a = q.get_job(j_a["id"], session_id="s1")
        self.assertEqual(rec_a["status"], "cancelled")
        self.assertEqual(rec_a["error"], "cancelled while running")
        self.assertFalse(rec_a["timed_out"])
        self.assertIsNotNone(rec_a["finished_at"])
        self.assertGreaterEqual(rec_a["finished_at"], rec_a["started_at"])
        self.assertEqual(runner.cancel_calls, [j_a["id"]])
        self.assertNotIn(j_a["id"], q.snapshot()["running"], "被取消作业必须释放并发槽")
        self.assertFalse(q.cancel(j_a["id"], session_id="s1"), "终态重复 cancel 幂等返回 False")
        self.assertTrue(q.wait_idle(timeout=5))
        self.assertEqual(q.get_job(j_b["id"], session_id="s2")["status"], "done", "释放槽后排队作业应继续调度")

    def test_finish_locked_keeps_cancelled(self):
        self.assertIn("cancelled", hq._RUNNER_STATUSES)
        runner = FakeRunner()
        q = self.make_queue(runner, concurrency=1)
        job = self.sub(q, "NORM", root=self.root_a, session="s1")
        self.assertTrue(runner.wait_started("NORM"))
        for outcome in (
            {"status": "cancelled", "rc": 1, "timed_out": False, "error": "cancelled while running"},
            {"status": "cancelled", "rc": 1, "timed_out": True, "error": "cancelled while running"},
            {"status": "cancelled", "rc": 0, "timed_out": False, "error": "cancelled while running"},
            {"status": "cancelled", "rc": 1, "timed_out": True},  # 缺 error 补默认文案
            {"status": "cancelled", "rc": 1, "timed_out": False, "error": ""},  # 空 error 补默认文案
        ):
            q._finish_locked(job["id"], job, outcome)
            rec = self.store.require_job(job["id"])
            self.assertEqual(rec["status"], "cancelled", f"归一化不得吞掉 cancelled: {outcome}")
            self.assertEqual(rec["error"], "cancelled while running")
            self.assertFalse(rec["timed_out"])
        # 未知 status 仍按既有规则归一化(回归)
        q._finish_locked(job["id"], job, {"status": "weird", "rc": 0, "timed_out": False, "error": None})
        self.assertEqual(self.store.require_job(job["id"])["status"], "done")
        q._finish_locked(job["id"], job, {"status": "weird", "rc": 3, "timed_out": False, "error": None})
        self.assertEqual(self.store.require_job(job["id"])["status"], "failed")

    def test_cancel_running_wait_timeout_and_deadlock(self):
        gate_a = threading.Event()
        runner = FakeRunner(gates={"A": gate_a})
        q = self.make_queue(runner, concurrency=1)
        j_a = self.sub(q, "A", root=self.root_a, session="s1")
        self.assertTrue(runner.wait_started("A"))
        started = time.monotonic()
        with self.assertRaises(hq.QueueError) as ctx:
            q.cancel(j_a["id"], session_id="s1", wait_timeout=0.2)
        elapsed = time.monotonic() - started
        self.assertEqual(ctx.exception.code, "cancel_timeout")
        self.assertEqual(q._cancelling, set(), "等待超时异常出口必须清理 _cancelling")
        self.assertLess(elapsed, 2.0, "等待上限超时不得卡死调用方")
        self.assertTrue(q._cond.acquire(blocking=False), "超时后不得仍持有 _cond(死锁)")
        q._cond.release()
        self.assertEqual(q.get_job(j_a["id"], session_id="s1")["status"], "running",
                         "超时不得由 cancel 线程私写终态")
        gate_a.set()
        self.assertTrue(q.wait_idle(timeout=5))
        self.assertIn(q.get_job(j_a["id"], session_id="s1")["status"], hs.TERMINAL_STATUSES,
                      "作业线程兜底收敛, 不留在 running")

    def test_cancel_running_abort_failure(self):
        gate_a = threading.Event()
        runner = FakeRunner(gates={"A": gate_a}, cancel_raises={"A": OSError("terminate denied")})
        q = self.make_queue(runner, concurrency=1)
        j_a = self.sub(q, "A", root=self.root_a, session="s1")
        self.assertTrue(runner.wait_started("A"))
        with self.assertRaises(hq.QueueError) as ctx:
            q.cancel(j_a["id"], session_id="s1", wait_timeout=0.3)
        self.assertEqual(ctx.exception.code, "cancel_failed")
        self.assertEqual(q._cancelling, set(), "强杀抛错异常出口必须清理 _cancelling")
        self.assertIn("terminate denied", str(ctx.exception))
        self.assertEqual(q.get_job(j_a["id"], session_id="s1")["status"], "running",
                         "强杀失败不得谎报成功或私写终态")
        gate_a.set()
        self.assertTrue(q.wait_idle(timeout=5))
        self.assertEqual(q.get_job(j_a["id"], session_id="s1")["status"], "done")

    def test_cancel_running_concurrent_repeated(self):
        gate_a = threading.Event()
        runner = FakeRunner(gates={"A": gate_a})
        q = self.make_queue(runner, concurrency=1)
        j_a = self.sub(q, "A", root=self.root_a, session="s1")
        self.assertTrue(runner.wait_started("A"))
        results = []
        errors = []
        barrier = threading.Barrier(5)

        def worker():
            barrier.wait()
            try:
                results.append(q.cancel(j_a["id"], session_id="s1", wait_timeout=5.0))
            except Exception as exc:  # noqa: BLE001
                errors.append(exc)

        threads = [threading.Thread(target=worker, daemon=True) for _ in range(5)]
        for thread in threads:
            thread.start()
        timer = threading.Timer(0.1, gate_a.set)
        timer.start()
        for thread in threads:
            thread.join(timeout=10)
        timer.cancel()
        self.assertFalse(any(t.is_alive() for t in threads), "并发 cancel 不得死锁")
        self.assertEqual(errors, [])
        self.assertEqual(results, [True] * 5, "并发重复 cancel 均同步确认终态 cancelled 且幂等")
        self.assertEqual(runner.cancel_calls, [j_a["id"]], "强杀只触发一次")
        rec = q.get_job(j_a["id"], session_id="s1")
        self.assertEqual(rec["status"], "cancelled")
        self.assertEqual(rec["error"], "cancelled while running")
        self.assertFalse(rec["timed_out"])
        self.assertEqual(q.snapshot()["running"], [])

    def test_cancel_running_without_aborter_capability(self):
        gate = threading.Event()
        runner = FakeRunner(gates={"A": gate})
        q = self.make_queue(
            lambda job, *, timeout_seconds=None: runner.run_job(job, timeout_seconds=timeout_seconds),
            concurrency=1,
        )
        j_a = self.sub(q, "A", root=self.root_a, session="s1")
        self.assertTrue(runner.wait_started("A"))
        self.assertFalse(q.cancel(j_a["id"], session_id="s1"), "无 cancel_job 能力不得谎报成功")
        self.assertEqual(q.get_job(j_a["id"], session_id="s1")["status"], "running")
        gate.set()
        self.assertTrue(q.wait_idle(timeout=5))
        self.assertEqual(q.get_job(j_a["id"], session_id="s1")["status"], "done")

    def test_cancel_running_aborter_returns_false_no_leak(self):
        gate_a = threading.Event()
        runner = FakeRunner(gates={"A": gate_a}, cancel_gates={"A": gate_a}, cancel_return_false={"A"})
        q = self.make_queue(runner, concurrency=1)
        j_a = self.sub(q, "A", root=self.root_a, session="s1")
        self.assertTrue(runner.wait_started("A"))
        self.assertFalse(q.cancel(j_a["id"], session_id="s1"), "无活跃句柄返回 False")
        self.assertEqual(q.get_job(j_a["id"], session_id="s1")["status"], "running")
        self.assertNotIn(j_a["id"], q._cancelling, "提前 return 必须清理 _cancelling, 不得残留")
        runner.cancel_return_false.clear()
        self.assertTrue(q.cancel(j_a["id"], session_id="s1", wait_timeout=5.0),
                        "再次 cancel 必须重新触发强杀而非空等超时")
        self.assertEqual(runner.cancel_calls, [j_a["id"], j_a["id"]])
        self.assertEqual(q.get_job(j_a["id"], session_id="s1")["status"], "cancelled")

    def test_cancel_running_converges_to_non_cancelled(self):
        for status, rc in (("done", 0), ("failed", 2), ("timed_out", 1)):
            with self.subTest(status=status):
                gate = threading.Event()
                runner = FakeRunner(
                    gates={"A": gate}, cancel_gates={"A": gate}, cancel_no_mark={"A"},
                    results={"A": {"status": status, "rc": rc, "elapsed": 0.01,
                                   "timed_out": status == "timed_out", "error": None, "pid": 1234}},
                )
                q = self.make_queue(runner, concurrency=1)
                j_a = self.sub(q, "A", root=self.root_a, session="s1")
                self.assertTrue(runner.wait_started("A"))
                self.assertFalse(q.cancel(j_a["id"], session_id="s1", wait_timeout=5.0),
                                 "强杀后收敛为非 cancelled 终态不得谎报成功")
                rec = q.get_job(j_a["id"], session_id="s1")
                self.assertEqual(rec["status"], status)
                self.assertEqual(q._cancelling, set())

    def test_cancel_invalid_wait_timeout(self):
        gate = threading.Event()
        runner = FakeRunner(gates={"A": gate})
        q = self.make_queue(runner, concurrency=1)
        j_a = self.sub(q, "A", root=self.root_a, session="s1")
        self.assertTrue(runner.wait_started("A"))
        for bad in (-1, -0.1, True, float("inf"), float("nan"), "5", object()):
            with self.assertRaises(ValueError, msg=repr(bad)):
                q.cancel(j_a["id"], session_id="s1", wait_timeout=bad)
        self.assertEqual(runner.cancel_calls, [], "非法参数不得触发强杀")
        self.assertEqual(q.get_job(j_a["id"], session_id="s1")["status"], "running")
        gate.set()


if __name__ == "__main__":
    unittest.main()