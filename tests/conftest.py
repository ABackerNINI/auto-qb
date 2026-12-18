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

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent / "unit"))

import _tmp_bootstrap  # noqa: E402  (sys.path 注入后才能导入)
import _covgate  # noqa: E402

# 模块级自举一次; bootstrap() 自身进程内幂等(tests/unit/conftest.py 里也会调)。
_tmp_bootstrap.bootstrap()


def pytest_configure(config):
    _covgate.apply(config)


@pytest.fixture(autouse=True)
def reap_transfer_verify_workers(monkeypatch):
    """函数级收尾: 拦 TransferVerifyCenter.start, 收尾 stop+join 它拉起的 daemon worker。

    动机(测试卫生, 非生产行为变更): 多个测试文件构造 WebUIRuntime / TransferVerifyCenter 并递交
    批次, submit_batch 会懒启动名为 transfer-verify-worker 的 daemon 线程(runtime_transfer.py:301)。
    test_transfer_verify_center.py 自带 center_factory 会 stop+join, 但其它文件(test_transfer_routes /
    test_webui_beat_signal / test_webui_delta_* / test_web_* 等)没有 —— 泄漏的 worker 会在当前
    pytest-cov 测试上下文继续跑 _worker_loop 弧, 把 runtime_transfer.py 的假足迹污染到无关用例的
    test-selection 图上(实测曾手工剔除 19 条纯噪声条目)。

    语义不变: stop() 只置 Event + warned-once 丢弃清单, 幂等; 显式测 stop 的用例照旧有效。
    - monkeypatch.setattr 打在类上, patch 自动回滚; 若某用例自己 patch 了 start, 本 wrapper 作为
      外层先记录再放行, 不破坏其语义(当前无此类用例)。
    - 对「经其它路径已 start 的中心」(如更高 scope 的 fixture): 收尾除本用例记录的中心外, 再扫一遍
      存活的 transfer-verify-worker 线程, 从线程 target 找回属主中心一并 stop+join, 保证不漏网。
    - 断言收尾后无 transfer-verify-worker 存活; 泄漏即当场让该用例失败。
    """
    import threading

    # 延迟导入: 避免 conftest 启动期就拉起 webui/runtime 的重依赖链。
    from auto_qb.webui.runtime_transfer import TransferVerifyCenter

    started = []  # 本用例里真正拉起 worker 的中心(按身份去重)
    real_start = TransferVerifyCenter.start

    def _tracking_start(self, *args, **kwargs):
        result = real_start(self, *args, **kwargs)
        worker = getattr(self, "_worker", None)
        if worker is not None and not any(center is self for center in started):
            started.append(self)
        return result

    monkeypatch.setattr(TransferVerifyCenter, "start", _tracking_start)
    try:
        yield
    finally:
        for center in started:
            center.stop()  # 幂等: 已 stop 的中心重复调用无副作用
            worker = getattr(center, "_worker", None)
            if worker is not None and worker.is_alive():
                worker.join(timeout=2.0)
        # 兜底: 经未走本 wrapper 的路径拉起、未被上面记录的中心(如 session/module 级 fixture)。
        for thread in list(threading.enumerate()):
            if thread.name != "transfer-verify-worker" or not thread.is_alive():
                continue
            owner = getattr(getattr(thread, "_target", None), "__self__", None)
            if isinstance(owner, TransferVerifyCenter):
                owner.stop()
                thread.join(timeout=2.0)
        leaked = [
            thread.name
            for thread in threading.enumerate() if thread.name == "transfer-verify-worker" and thread.is_alive()
        ]
        assert not leaked, f"transfer-verify-worker 线程泄漏(未随用例收尾): {leaked}"
