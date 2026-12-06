"""覆盖率闸单一实现点(计划 26-12-06-0854 §04 S1)。

把两件事收成一个 `apply(config)`:
1. 调 `_tmp_bootstrap.retarget_cov_data_file(config)` —— coverage 数据文件重定向到实例根;
2. 读 pytest-cov 插件实例设 `cov_fail_under`(平台档位见下方 `COVERAGE_FLOOR_*` 常量;
   2026-12-06 覆盖债补测后已抬回原档, 见 issue 26-12-06-0925-test-coverage-debt-99-26),
   并把 `cov_precision` 对齐小数档位: pytest-cov 的 `CovPlugin.__init__` 在
   `pytest_load_initial_conftests` 阶段就 `start()`, 把 precision 回落成 coverage config 的 0
   (早于我们的 `pytest_configure`, 此时 plugin.options.cov_precision 已是 0 而非 None);
   以 `config.invocation_params.args` 判定调用方是否显式传 `--cov-precision`, 未传则覆盖回
   `COVERAGE_PRECISION`, 传了(含 =0)则保留 —— 0 会把小数档位四舍五入后判失败。

## 为什么需要本模块(§02 根因)

`pytest tests`(addopts 带 `-n 8`)下, xdist controller 启动期**不加载** `tests/unit/conftest.py`
—— 原实现(阈值 + retarget 都在那里)对 controller 不生效: 主进程 coverage 落仓库根 `.coverage`,
worker 因 `COVERAGE_FILE` 落实例根, 汇总时在仓库根 glob 不到 -> `TOTAL 0%`、无 FAIL 行、rc=0 假绿
(触发提交 ba74c634f, tests 整树迁 tests/unit)。修复 = 逻辑下沉本模块, 由 `tests/conftest.py`
(仓库 tests 根, 启动期加载面)在 `pytest_configure` 调 `apply`; `tests/unit/conftest.py` 复用同一实现。

## 幂等

`bootstrap` 与 `apply` 各只执行一次: `tests/conftest.py` 与 `tests/unit/conftest.py` 都会调;
双跑 `apply` 会重复设阈值(无害但语义不纯), 双跑 `bootstrap` 会撞自己持有的写重型锁 -> rc=3。
`apply` 用模块级 `_APPLIED` 哨兵; bootstrap 的幂等在 `_tmp_bootstrap.bootstrap()` 内(进程内哨兵)。
"""
from __future__ import annotations

import sys

import _tmp_bootstrap

# 平台定档单点(为什么不是一个数, 见 tests/unit/conftest.py::pytest_configure 的 docstring)。
# Windows 独有代码(alias_fs 的 ctypes/junction 等)在 Linux 跑不到, 单一阈值必有一侧恒红。
#
# 2026-12-06 覆盖债补测完成后抬回原档(issue 26-12-06-0925-test-coverage-debt-99-26)。
# 历史: 闸门修复后首次真实测量 Windows 99.26%(缺口 179 行 + 146 分支, 集中在 open_path_diag /
# relocate_exec / traffic_store_acc_ledger 等新增面), 曾按计划 26-12-06-0854 D13 临时降档
# 99.2 / 98.5 放行; A-D 各批补测后 Windows 实测 99.6220%(缺 79 行 + 87 分支), Linux 实测
# 99.17%(缺 231 行 + 106 分支, 2026-12-06 commands run test.linux 容器内全量) —— 两侧分别
# 余 0.122pt / 0.17pt, 足以支撑原档 99.5 / 99.0, 临时档位不再保留。
COVERAGE_FLOOR_WIN = 99.5
COVERAGE_FLOOR_OTHER = 99.0

# 精度必须匹配小数档位: coverage.results.should_fail_under 用 round(total, precision) < fail_under,
# pytest-cov 默认 cov_precision=0 会把小数档位圆掉 -> 档位恒判失败(收尾摘要却用原始 float
# 打印 "reached", 自相矛盾)。降档期引入, 抬档后保留(99.6220% / 99.17% 需 2 位显示)。
COVERAGE_PRECISION = 2

_APPLIED = False


def _explicit_precision_requested(config) -> bool:
    """命令行是否显式传了 `--cov-precision`(等号形式或分离参数形式)。

    `CovPlugin.start()` 在 pytest_configure 之前就把 precision 从 coverage config 回落成 0,
    所以 `plugin.options.cov_precision` 此时已是 0 而非 None, 不能靠它判断「显式」。
    以 pytest 记录的原始调用参数 `config.invocation_params.args` 为准。
    """
    args = getattr(getattr(config, "invocation_params", None), "args", ()) or ()
    return any(str(arg) == "--cov-precision" or str(arg).startswith("--cov-precision=") for arg in args)


def apply(config) -> None:
    """把 retarget + 阈值应用一次(幂等; 第二次调用 no-op)。

    必须在 `_tmp_bootstrap.bootstrap()` 之后调用 —— retarget 依赖已冻结的实例根。
    显式传 `--cov-fail-under=<非零>` 时让路; `=0` 按「未设」处理(pytest-cov 自己把 0 当不卡)。
    `--cov-precision`: 未显式传时覆盖 pytest-cov 在 `start()` 里从 coverage config 回落的 0,
    对齐 `COVERAGE_PRECISION`; 显式传(含 `=0`, 由 `config.invocation_params.args` 判定)则保留。
    没开覆盖率时: 插件不存在(无 `--cov`)→ 只 retarget; 插件存在但被 `--no-cov` 禁用(未 start)
    → 选项照写但覆盖率已关, 写了也不生效。
    """
    global _APPLIED
    if _APPLIED:
        return
    _APPLIED = True
    _tmp_bootstrap.retarget_cov_data_file(config)
    plugin = config.pluginmanager.getplugin("_cov")
    if plugin is None:
        return
    if not _explicit_precision_requested(config):
        plugin.options.cov_precision = COVERAGE_PRECISION
    if getattr(plugin.options, "cov_fail_under", 0):
        return
    plugin.options.cov_fail_under = COVERAGE_FLOOR_WIN if sys.platform == "win32" else COVERAGE_FLOOR_OTHER
