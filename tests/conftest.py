"""仓库 tests 根的启动期加载面(计划 26-12-06-0854 §04 S1)。

目录形参 `pytest tests`(addopts 带 `-n 8`)下, xdist controller 启动期**不加载**
`tests/unit/conftest.py` —— 那里的覆盖率闸(retarget + 阈值)对 controller 不生效, 主进程 coverage
落仓库根 `.coverage`、worker 落实例根, 汇总 glob 不到 -> `TOTAL 0%` 假绿。本文件在 tests 根
(启动期加载面, controller 也会加载)承担三件事:

1. 把 `tests/unit` 注入 `sys.path`(共享模块 `_tmp_bootstrap` / `_covgate` 与既有 support 模块都在那);
2. 模块级 `_tmp_bootstrap.bootstrap()` 一次(实例根 + 写重型锁; 自身进程内幂等, `tests/unit/conftest.py`
   里也会调, 不会建出第二个实例根);
3. `pytest_configure` 调 `_covgate.apply(config)`(retarget + 平台阈值; 单点在 `_covgate`, 幂等)。

! 与 `tests/unit/conftest.py` 的分工: 本文件只管「启动期就要生效」的覆盖率闸; unit 那份继续承担
fixtures 与守阵(--basetemp 登记、collection 禁令、副作用记账等)。
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "unit"))

import _tmp_bootstrap  # noqa: E402  (sys.path 注入后才能导入)
import _covgate  # noqa: E402

# 模块级自举一次; bootstrap() 自身进程内幂等(tests/unit/conftest.py 里也会调)。
_tmp_bootstrap.bootstrap()


def pytest_configure(config):
    _covgate.apply(config)
