"""宿主转发包测试基座: 真命名管道集成用例跨进程串行。

根 pyproject `[tool.pytest.ini_options]` 的 addopts 是 `-n 8 --dist=worksteal`(非 `loadgroup` 调度), 该模式下
`xdist_group` 标记**不生效**(同款结论见 tests/real/rm01_startup/conftest.py)。
RealPipeIntegrationTest 每条都在进程内起临时 daemon + 真命名管道 + cmd.exe 子进程,
且「递归拒绝 <1.5s」「detach 立即返回 <1.5s」是紧墙钟阈值: 与其它用例并发时机器
调度抖动会把它们推过线 —— 实测提交闸门里 detach 2.29s 判失败、另一条报 WinError 232
管道提前关闭, 而两条单跑均在 4.49s 内通过(无回归)。

这里用 filelock 把该类用例在同一台机器上跨 worker 串行 —— 只锁真管道用例, 本包其余
单测照常 `-n 8` 并行, 不缩样本、不松判据。锁文件放系统 temp: 不污染工作树, 多个
clone/进程树共享同一把锁。新增真管道测试类时同步下面的类名集合。
"""
from __future__ import annotations

import tempfile
from pathlib import Path

import pytest
from filelock import FileLock

_REAL_PIPE_CLASSES = {"RealPipeIntegrationTest"}
REAL_PIPE_SERIAL_LOCK_NAME = "commands-host-real-pipe.serial.lock"
_LOCK_PATH = Path(tempfile.gettempdir()) / REAL_PIPE_SERIAL_LOCK_NAME


@pytest.fixture(autouse=True)
def _serial_real_pipe(request):
    """真管道用例跨进程串行; 其它用例零开销直接放行。"""
    cls = request.cls
    if cls is None or cls.__name__ not in _REAL_PIPE_CLASSES:
        yield
        return
    _LOCK_PATH.parent.mkdir(parents=True, exist_ok=True)
    # 单个真管道用例最长 wait 30s + job_max_seconds 60s, 600s 只作挂死兜底。
    with FileLock(str(_LOCK_PATH), timeout=600):
        yield
