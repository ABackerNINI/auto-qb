"""打开路径卡死诊断: S0.1 看门狗 helper 的单点居所。

从 cli.py 抽到 infra 的动机(S1.1 批次1): WEB 端点改成 enqueue 后, 真正的 Shell+置前链路
跑在 daemon 线程里, 异步段必须自己 arm/cancel 15s 全线程栈看门狗才能落栈。若 helper 仍住在
cli.py, `infra/utils.py -> cli.py -> core.qbmanager -> infra/utils.py` 成环, 且 infra 依赖纪律
(见 tests/unit/test_infra_import_discipline.py)禁止 infra 上行 import cli。故把实现下沉到这里,
cli.py 只做 import/re-export, Web 端点与 daemon 入口共用同一份 generation 守卫。

看门狗语义(f56046f5 原样保留): faulthandler.dump_traceback_later 是**进程级单一定时器**
(重复 arm 覆盖前一个), generation token 防陈旧 cancel —— 启动时 / Web 端点 / daemon 各自
arm 自己的那次, 完成时只 cancel 自己, 不误伤别的在途请求或启动看门狗。dump 文件对象必须
模块级持住(GC 掉句柄栈就落不下去)。开关走环境变量 AQB_OPEN_PATH_DIAG, 不改 config 默认值、
不新增 config 键; 关闭时零副作用。
"""
import logging
import os
import sys

from .clock import SYSTEM_CLOCK

# YAML 落点兜底值; infra 依赖纪律禁止运行期 import config, 故 cli.py 导入时会用 config 的
# DEFAULT_CONFIG_FILE 覆盖本常量 —— 这里只留同值兜底(测试/无 cli 上下文可达), 消除第二份口径。
DEFAULT_CONFIG_FILE = "config.yml"

# 诊断日志需要提级的 logger 名(S0.1 口径, 测试据此逐个还原)。
DIAG_LOG_NAMES = ("auto_qb", "auto_qb.infra.utils", "auto_qb.web", "auto_qb.webui.server.routes.fs")

_STARTUP_WATCHDOG_TOKEN = None  # 启动早期 arm 的句柄: 只为持住引用, 正常退出不显式 cancel
_ACTIVE_WATCHDOG = None  # 当前生效(最新一次 arm)的句柄
_WATCHDOG_GENERATION = 0


class _OpenPathWatchdog:
    """看门狗句柄: generation 用于幂等/防陈旧 cancel, dump 为必须持住的文件对象。"""

    __slots__ = ("generation", "dump")

    def __init__(self, generation, dump):
        self.generation = generation
        self.dump = dump


class _NoWatchdog:
    """诊断关闭时的共享空句柄: arm/cancel 零副作用, 调用方无需分支判断。"""

    __slots__ = ()


_NO_WATCHDOG = _NoWatchdog()


def _cleanup_empty_dump(dump) -> None:
    """看门狗未 fire 的正常退出只留 0 字节占位 -> 删掉, 保持「文件存在 == 栈真落过盘」语义。"""
    try:
        if dump is None:
            return
        if not dump.closed:
            dump.close()
        name = dump.name
        if os.path.exists(name) and os.path.getsize(name) == 0:
            os.unlink(name)
    except OSError:
        pass


def arm_open_path_watchdog():
    """arm 15s 全线程栈 dump 看门狗, 返回 token; 诊断关闭时返回共享空句柄(零副作用)。

    复用点: cli.main 启动早期、WEB 端点 /api/open-path、S1.1 的 open_path_isolated daemon 入口
    —— 调用方只需保存 token, 完成时交给 cancel_open_path_watchdog。
    """
    global _ACTIVE_WATCHDOG, _WATCHDOG_GENERATION
    if os.environ.get("AQB_OPEN_PATH_DIAG") != "1":
        return _NO_WATCHDOG
    import atexit
    import faulthandler

    generation = _WATCHDOG_GENERATION + 1
    try:
        dump_dir = os.path.join(_diag_data_dir(), "logs")
        stamp = f"{int(SYSTEM_CLOCK.now() * 1000)}_{os.getpid()}_{generation}"
        os.makedirs(dump_dir, exist_ok=True)
        dump = open(os.path.join(dump_dir, f"open_path_diag_{stamp}.txt"), "wb")
    except Exception as exc:
        print(f"[AQB_OPEN_PATH_DIAG] dump file failed: {exc!r}", file=sys.stderr, flush=True)
        return _NO_WATCHDOG
    atexit.register(_cleanup_empty_dump, dump)
    try:
        faulthandler.dump_traceback_later(15, file=dump, repeat=False)
    except Exception as exc:
        print(f"[AQB_OPEN_PATH_DIAG] faulthandler arm failed: {exc!r}", file=sys.stderr, flush=True)
        _cleanup_empty_dump(dump)
        return _NO_WATCHDOG
    _WATCHDOG_GENERATION = generation
    token = _OpenPathWatchdog(generation, dump)
    _ACTIVE_WATCHDOG = token
    return token


def cancel_open_path_watchdog(token) -> None:
    """只 cancel token 对应的那次 arm; 陈旧 token(已被更新 arm 取代)直接忽略。

    这样 daemon / 端点请求结束时的 cancel 不会误 cancel 启动早期看门狗, 也不会打断别的在途请求。
    """
    global _ACTIVE_WATCHDOG
    if token is _NO_WATCHDOG or token is None or _ACTIVE_WATCHDOG is not token:
        return
    _ACTIVE_WATCHDOG = None
    try:
        import faulthandler

        faulthandler.cancel_dump_traceback_later()
    except Exception as exc:
        print(f"[AQB_OPEN_PATH_DIAG] faulthandler cancel failed: {exc!r}", file=sys.stderr, flush=True)
    _cleanup_empty_dump(token.dump)


def _diag_data_dir() -> str:
    """轻量读 config.data_dir(只读 YAML, 不走 load_config): 失败回落 models 默认。

    诊断必须在 cli.main 主体之前 arm, 那时还没有 args/config 对象 —— 这里只读一个键取落盘根,
    不触发全量校验/迁移, 也不碰 config.yml 的红线语义。
    """
    default = "auto-qb-data"
    path = DEFAULT_CONFIG_FILE
    for tok in sys.argv[1:]:
        # 只认 .yml/.yaml 实参, 避免把 --export-yaml 的输出文件等误当配置(取错 data_dir)
        if tok.lower().endswith((".yml", ".yaml")) and os.path.isfile(tok):
            path = tok
            break
    try:
        import yaml

        with open(path, encoding="utf-8") as f:
            raw = yaml.safe_load(f) or {}
        return str((raw.get("config") or {}).get("data_dir") or default)
    except Exception:
        return default


def _maybe_arm_open_path_diag() -> None:
    """AQB_OPEN_PATH_DIAG=1 时 arm S0.1 取证: 15s 全线程栈 dump + auto_qb DEBUG 专门落盘。

    只在 cli.main() 最前面调用 —— 启动早期挂死也必须有栈证据。运行期卡死由 Web 端点和
    open_path_isolated daemon 入口各自复用 arm_open_path_watchdog()(helper 单点, 两者不冲突)。
    开关走环境变量(D12), 不改 config 默认值、不新增 config 键; 关闭时零副作用。
    """
    if os.environ.get("AQB_OPEN_PATH_DIAG") != "1":
        return

    global _STARTUP_WATCHDOG_TOKEN
    _STARTUP_WATCHDOG_TOKEN = arm_open_path_watchdog()  # 启动早期看门狗(持住引用)

    # logger 提到 DEBUG; 普通 config log.level=INFO 的 handler 会滤掉 DEBUG, 故在 auto_qb
    # 自己身上挂一个 DEBUG handler, 保证 Shell 段进/出与耗时真落盘(不碰 config 默认等级)。
    dump_dir = os.path.join(_diag_data_dir(), "logs")
    stamp = f"{int(SYSTEM_CLOCK.now() * 1000)}_{os.getpid()}"
    for name in DIAG_LOG_NAMES:
        logging.getLogger(name).setLevel(logging.DEBUG)
    try:
        os.makedirs(dump_dir, exist_ok=True)
        handler = logging.FileHandler(os.path.join(dump_dir, f"open_path_diag_{stamp}.log"), encoding="utf-8")
        handler.setLevel(logging.DEBUG)
        handler.setFormatter(logging.Formatter("%(asctime)s [%(levelname)s] %(name)s: %(message)s"))
        logging.getLogger("auto_qb").addHandler(handler)
    except Exception as exc:
        print(f"[AQB_OPEN_PATH_DIAG] debug log arm failed: {exc!r}", file=sys.stderr, flush=True)
