"""命令行入口"""
import argparse
import logging
import os
import signal
import sys

from .config import DEFAULT_CONFIG_FILE, ConfigError, load_config
from .infra.clock import SYSTEM_CLOCK
from .infra.errors import AutoQbError
from .core.exporter import export_yaml_template
from .infra.locking import SingleInstanceLockError
from .infra.notify import notify_fatal
from .core.qbmanager import QbManager

# S0.1 诊断看门狗: faulthandler.dump_traceback_later 是**进程级单一定时器**(重复 arm 会覆盖
# 前一个), 故用 generation token 防陈旧 cancel —— 端点请求结束时的 cancel 只能作用于自己的
# 那次 arm, 不会误伤启动早期看门狗或别的在途请求。dump 文件对象必须模块级持住(GC 掉句柄栈
# 就落不下去)。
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

    复用点: cli.main 启动早期、WEB 端点 /api/open-path、后续 S1.1 的 daemon 执行入口 ——
    调用方只需保存 token, 完成时交给 cancel_open_path_watchdog。开关走环境变量(D12),
    不改 config 默认值、不新增 config 键。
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

    这样端点请求结束时的 cancel 不会误 cancel 启动早期看门狗, 也不会打断别的在途请求。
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

    只在 cli.main() 最前面调用 —— 启动早期挂死也必须有栈证据。运行期卡死由端点和 daemon
    各自复用 arm_open_path_watchdog()(helper 单点, 两者不冲突)。开关走环境变量(D12),
    不改 config 默认值、不新增 config 键; 关闭时零副作用。
    """
    if os.environ.get("AQB_OPEN_PATH_DIAG") != "1":
        return

    global _STARTUP_WATCHDOG_TOKEN
    _STARTUP_WATCHDOG_TOKEN = arm_open_path_watchdog()  # 启动早期看门狗(持住引用)

    # logger 提到 DEBUG; 普通 config log.level=INFO 的 handler 会滤掉 DEBUG, 故在 auto_qb
    # 自己身上挂一个 DEBUG handler, 保证 Shell 段进/出与耗时真落盘(不碰 config 默认等级)。
    dump_dir = os.path.join(_diag_data_dir(), "logs")
    stamp = f"{int(SYSTEM_CLOCK.now() * 1000)}_{os.getpid()}"
    for name in ("auto_qb", "auto_qb.infra.utils", "auto_qb.web", "auto_qb.webui.server.routes.fs"):
        logging.getLogger(name).setLevel(logging.DEBUG)
    try:
        os.makedirs(dump_dir, exist_ok=True)
        handler = logging.FileHandler(os.path.join(dump_dir, f"open_path_diag_{stamp}.log"), encoding="utf-8")
        handler.setLevel(logging.DEBUG)
        handler.setFormatter(logging.Formatter("%(asctime)s [%(levelname)s] %(name)s: %(message)s"))
        logging.getLogger("auto_qb").addHandler(handler)
    except Exception as exc:
        print(f"[AQB_OPEN_PATH_DIAG] debug log arm failed: {exc!r}", file=sys.stderr, flush=True)


def _cli_version_string() -> str:
    """--version 输出值: 打包元数据优先, __version__ 兜底(计划 26-09-22-2318 v2 §05)。

    懒加载: 元数据/包内版本都不能在模块导入期读(包初始化次序坑, 见
    webui/server/common.py 的同款注释)。
    """
    try:
        import importlib.metadata

        return importlib.metadata.version("auto-qb")
    except importlib.metadata.PackageNotFoundError:
        from . import __version__

        return __version__


def _is_same_path(a: str, b: str) -> bool:
    """路径同一性判断(纯路径数学, 不要求文件存在): abspath 归一 + normcase

    Windows 大小写不敏感且正/反斜杠等价, 冗余段("./"等)由 abspath 折叠; 输出文件尚未创建
    也能比较(不用 samefile)。
    """
    return os.path.normcase(os.path.abspath(a)) == os.path.normcase(os.path.abspath(b))


def export_yaml(manager: QbManager, args):
    """导出模式: 连接后由 exporter 模块完成导出"""
    if not manager.connect():
        logging.error("导出失败: 无法连接 qBittorrent")
        return False
    export_yaml_template(
        manager.api,
        manager.config,
        manager.config_path,
        args.export_yaml,
        args.dry_run,
        only_missing=args.only_missing,
        split_trackers=args.split_trackers
    )
    return True


def export_torrents_info(manager: QbManager, output_file: str):
    """导出种子信息到指定文件"""
    if not manager.connect():
        logging.error("导出失败: 无法连接 qBittorrent")
        return False
    manager.export_torrents_info(output_file)
    return True


def fuse_release(manager: QbManager, hashes, release_all: bool, dry_run: bool) -> bool:
    """保险丝显式放行(fuse release <hash> / --all): 连接后由模块按 CAS 恢复 pre_limit 并落 state

    显式 hash 列表零命中(拼错 hash/条目已 released)返回 False -> 退出码 1, 不无声成功;
    --all 零条目是合法清点(常与 enabled=false 配合), 仍返回 True。
    """
    if not manager.connect():
        logging.error("放行失败: 无法连接 qBittorrent")
        return False
    # CLI 是一次性进程: 模块构造时 store 为空, 必须先同步一轮快照, 否则 CAS 读不到当前限速,
    # 只会把条目标记 released 而写不回 orig_limit(真机 S4 验出)。只读同步, 不触发业务相位。
    try:
        manager.store.apply_sync(manager.api)
    except Exception as e:  # qB 断连/旧版本降级: 保持「只标记不写」的安全侧, 不掩盖错误
        logging.warning(f"fuse: 放行前快照同步失败, 按无快照处理(CAS 不成立): {e}")
    released = manager.ctx.fuse.release(None if release_all else hashes, dry_run=dry_run)
    if not dry_run:
        manager.ctx.state.save()
    if released == 0 and not release_all:
        logging.warning(f"fuse: 放行 0 条(显式列表未命中任何非 released 条目): {','.join(hashes)}")
        return False
    logging.info(f"fuse: 已放行 {released} 个条目" + ("(dry-run: 未写 qB/state)" if dry_run else ""))
    return True


def _sigterm_to_keyboardinterrupt(signum, frame):
    """SIGTERM 处理: 转 KeyboardInterrupt, 复用 Ctrl+C 的整条优雅关闭路径(见 _install_sigterm_handler)"""
    # 首个信号后改 SIG_IGN: 清理期间(finally 落盘/停服)再到的 SIGTERM 不打断收尾
    signal.signal(signal.SIGTERM, signal.SIG_IGN)
    raise KeyboardInterrupt


def _install_sigterm_handler() -> None:
    """注册 SIGTERM -> 优雅退出(容器/服务化场景: docker stop / systemctl stop 发 SIGTERM)

    SIGTERM 默认处置直接杀进程, 主循环 finally 的停 WEB/HR -> 状态落盘 -> 放锁全不走,
    运行态丢失上界 = state_save_interval(默认 120s)。handler 在主线程执行, 抛出的
    KeyboardInterrupt 从主循环栈冒出, 写点全在主循环线程, 不破单一写线程红线。
    托盘模式例外: KeyboardInterrupt 从 Tk mainloop 冒出会跳过 TrayUi.run 的收尾编排, 进程
    退出又挂在 pystray 非 daemon 线程上(issue 26-10-31-1030) —— TrayUi.run 换装为「投递 quit
    事件」的 handler, 与托盘菜单「退出」合流; 本 handler 只覆盖托盘启动早期(换装前)的窗口。
    注册失败(非主线程 / 平台不支持)静默跳过 —— 与改动前行为一致, Ctrl+C 不受影响。
    """
    try:
        signal.signal(signal.SIGTERM, _sigterm_to_keyboardinterrupt)
    except (OSError, ValueError):
        pass


def main():
    _maybe_arm_open_path_diag()  # S0.1: 必须早于下面全部主体, 否则启动早期挂死抓不到栈
    parser = argparse.ArgumentParser(description="PT Seed Manager for qBittorrent")
    parser.add_argument(
        "--version",
        action="version",
        version=f"auto-qb {_cli_version_string()}",
        help="输出版本号后退出",
    )
    parser.add_argument(
        "config",
        nargs="?",
        default=DEFAULT_CONFIG_FILE,
        help="Path to configuration YAML file",
    )
    parser.add_argument(
        "--export-yaml",
        "-e",
        metavar="OUTPUT",
        help="Export YAML templates to OUTPUT file and exit",
    )
    parser.add_argument(
        "--only-missing",
        action="store_true",
        help="只导出未配置的 tracker 站点(需配合 --export-yaml, 生成最小骨架)",
    )
    parser.add_argument(
        "--split-trackers",
        action="store_true",
        help="同一颗种子共现的缺失 tracker 域名默认合并为一个站点; 本开关拆回逐域名(需配合 --export-yaml)",
    )
    parser.add_argument("--dry-run", "-n", action="store_true", help="Dry run")
    parser.add_argument(
        "--tray",
        action="store_true",
        help="托盘常驻模式: 系统托盘图标 + 主窗口(再次启动将唤起已运行实例的窗口)",
    )
    parser.add_argument(
        "--export-torrents_info",
        action="store_true",
        help="Export torrents info to a file 'torrents.txt' for debugging"
    )
    parser.add_argument(
        "--hr-once",
        action="store_true",
        help="HR 在线核实只读走查: 跑一遍刷新管道并打印报告(不写文件、不联动 qB)",
    )
    parser.add_argument(
        "--hr-html-dir",
        metavar="DIR",
        help="搭配 --hr-once: 用目录里保存的 HR 页(按 <档位>.html 命名)作为离线页面替身, 验证解析与索引",
    )
    parser.add_argument(
        "--hr-status",
        action="store_true",
        help="HR 在线核实现状: 把已落盘的站点数据摊开(各档波次/下载量/放行/频控), 只读不取数",
    )
    parser.add_argument(
        "--hr-status-rows",
        type=int,
        default=10,
        metavar="N",
        help="搭配 --hr-status: 每站点最多显示多少行明细(默认 10)",
    )
    parser.add_argument(
        "--hr-discovery-port",
        type=int,
        metavar="PORT",
        help="覆盖 HR 发现端口(只改本进程内存生效值, 不写配置文件): dev.run 注入测试带 28788 的"
        "注入面(计划 26-11-10-0515 S5); 0 = 关闭发现。日常不要手传 —— 经 dev.run 自动注入",
    )
    parser.add_argument(
        "--hr-confirm-empty",
        metavar="SITE",
        help="人工对账: 确认站点账号的 HR 清单确实为空后写一次性确认戳(逗号分隔多个), "
        "之后结构完好的零行波可正常签发放行; 清单再现非零行时确认戳自动失效; "
        "页头计数可自证空集的站点无需人工确认",
    )
    parser.add_argument(
        "--fuse-release",
        metavar="HASH",
        help="保险丝显式放行(等价 fuse release <hash>): CAS 恢复写哨兵前的限速, 逗号分隔多个; "
        "写操作需单独执行(持单实例锁, 生产实例在跑时会冲突)",
    )
    parser.add_argument(
        "--fuse-release-all",
        action="store_true",
        help="保险丝显式放行全部条目(等价 fuse release --all), 常与 enabled=false 配合清残留限速",
    )
    args = parser.parse_args()

    if args.tray and (args.export_yaml or args.export_torrents_info):
        parser.error("--tray 与导出模式互斥")
    if args.hr_html_dir and not args.hr_once:
        parser.error("--hr-html-dir 需配合 --hr-once 使用")
    if args.split_trackers and not args.export_yaml:
        parser.error("--split-trackers 需配合 --export-yaml 使用")
    if args.export_yaml and _is_same_path(args.export_yaml, args.config):
        # 导出模式 no_lock 不持锁、可与运行实例并发(issue 26-11-07-0527 R1#9): 输出落配置
        # 文件自身会被 yaml.dump 重排重写(注释全丢/键序重排/示例值混入真实配置), 拒绝导出
        parser.error("--export-yaml 的输出路径与配置文件相同: 导出会按模板格式重排重写该文件"
                     "(注释丢失/键序重排), 请指定其它输出路径")
    if args.export_yaml and _is_same_path(args.export_yaml, DEFAULT_CONFIG_FILE):
        # R1#9 第二守卫: --config 指向其它文件(如 examples/minimal.yml)时, 输出仍可能命中默认生产
        # 配置路径, 同样会被 yaml.dump 重排重写, 拒绝导出(原因与第一守卫一致)
        parser.error(f"--export-yaml 的输出路径与默认配置文件 {DEFAULT_CONFIG_FILE} 相同: "
                     "导出会按模板格式重排重写该文件(注释丢失/键序重排), 请指定其它输出路径")
    if args.hr_once and (args.tray or args.export_yaml or args.export_torrents_info):
        parser.error("--hr-once 与托盘/导出模式互斥")
    if args.hr_status and (args.tray or args.export_yaml or args.export_torrents_info):
        parser.error("--hr-status 与托盘/导出模式互斥")
    if args.hr_status and args.hr_once:
        parser.error("--hr-status 与 --hr-once 互斥(前者读已有数据, 后者真去抓一轮)")
    if args.hr_status_rows < 1:
        parser.error("--hr-status-rows 需为正整数")
    if args.hr_discovery_port is not None and not (0 <= args.hr_discovery_port <= 65535):
        parser.error("--hr-discovery-port 须为 0-65535 的端口(0 = 关闭发现)")
    if args.hr_confirm_empty and (
        args.tray or args.export_yaml or args.export_torrents_info or args.hr_once or args.hr_status
    ):
        parser.error("--hr-confirm-empty 与其它 HR 模式互斥(它本身是写操作, 单独执行)")
    if args.fuse_release and args.fuse_release_all:
        parser.error("--fuse-release 与 --fuse-release-all 互斥")
    if (args.fuse_release or args.fuse_release_all) and (
        args.tray or args.export_yaml or args.export_torrents_info or args.hr_once or args.hr_status or
        args.hr_confirm_empty
    ):
        parser.error("保险丝放行是写操作, 需单独执行(与托盘/导出/HR 模式互斥)")
    fuse_hashes = []
    if args.fuse_release:
        fuse_hashes = [s.strip().lower() for s in args.fuse_release.replace("，", ",").split(",") if s.strip()]
        if not fuse_hashes:
            parser.error("--fuse-release 需要至少一个 torrent hash(逗号分隔)")
        bad = [s for s in fuse_hashes if len(s) != 40 or any(c not in "0123456789abcdef" for c in s)]
        if bad:
            parser.error(f"--fuse-release 须为 40 位十六进制 torrent hash(逗号分隔): {','.join(bad)}")

    # 容器/服务化场景: SIGTERM 转入 Ctrl+C 同款优雅关闭(非托盘模式经 KeyboardInterrupt 在下面捕获;
    # 托盘模式由 TrayUi.run 换装 quit 事件 handler —— 异常路径跳过托盘收尾会挂死进程退出, issue 26-10-31-1030)
    _install_sigterm_handler()

    manager = None
    try:
        # 人工对账确认戳: 唯一的写文件 HR 模式(设 empty_confirmed_at), 与正常实例靠站点锁互斥
        if args.hr_confirm_empty:
            from .hr.report import run_hr_confirm_empty

            sites = [s.strip() for s in args.hr_confirm_empty.replace("，", ",").split(",") if s.strip()]
            if not sites:
                parser.error("--hr-confirm-empty 需要至少一个站点名")
            return run_hr_confirm_empty(load_config(args.config), sites)

        # HR 在线核实现状: 连站点文件都不写, 更不连 qB —— 可与正常实例并发安全运行
        if args.hr_status:
            from .hr.report import run_hr_status

            return run_hr_status(load_config(args.config), args.hr_status_rows)

        # HR 在线核实只读走查: 不持锁(不写任何文件)、不连 qB —— 可与正常实例并发
        if args.hr_once:
            from .hr.report import run_hr_once

            return run_hr_once(load_config(args.config), args.hr_html_dir)

        # 出口模式不持锁(只读, 可与正常实例并发); 正常 run 模式持锁
        # --hr-discovery-port: dev.run 注入测试带的注入面(S5/P1 CLI 覆盖路线), 落点在
        # QbManager 构造期(_apply_hr_discovery_override) —— 不在此预载配置, 装载仍归 QbManager
        manager = QbManager(
            args.config,
            no_lock=bool(args.export_yaml or args.export_torrents_info),
            hr_discovery_port_override=args.hr_discovery_port,
        )

        if args.export_yaml:
            return 0 if export_yaml(manager, args) else 1

        if args.export_torrents_info:
            return 0 if export_torrents_info(manager, "torrents.txt") else 1

        # 保险丝显式放行(写模式): 先写 state 再让下轮扫描按 released 收敛, 不自动 resume
        if args.fuse_release or args.fuse_release_all:
            return 0 if fuse_release(manager, fuse_hashes, args.fuse_release_all, args.dry_run) else 1

        # 托盘常驻模式: 第二实例(锁被占)尝试唤起已运行实例的窗口后静默退出
        if args.tray:
            from .tray import run_tray  # 延迟导入: GUI 栈仅托盘模式加载(无显示环境不影响其它模式)

            return run_tray(manager, args.dry_run)

        # 正常运行模式
        manager.run(args.dry_run)
    except KeyboardInterrupt:
        logging.info("Shutting down...")
    except AutoQbError as e:
        # 托盘双开唤起: 单实例锁被占且 ui.port 可达 -> 唤起已运行实例的窗口, 本实例静默退出(退出码 0)。
        # 此时 manager 未构造成功, 重新读配置以定位端口文件(state_file 同目录); 唤起失败走常规锁错误提示
        if args.tray and isinstance(e, SingleInstanceLockError):
            try:
                from .tray import UI_PORT_FILE_NAME, send_show

                state_file = load_config(args.config).state_file
                if send_show(os.path.join(os.path.dirname(state_file), UI_PORT_FILE_NAME)):
                    return 0
            except Exception:
                pass
        # 致命错误(AutoQbError 体系)统一干净退出: 仅输出消息到 stderr, 不打印堆栈, 退出码 1
        # - ConfigError(配置读取/YAML 解析/校验失败): 加"配置错误"前缀
        # - SingleInstanceLockError(锁竞争, 构造期)/QbCompatError(qB 字段不兼容, 运行期)等:
        #   消息自身已含完整上下文, 直接输出
        # 非 AutoQbError 异常属程序 bug, 照常抛出保留堆栈
        prefix = "配置错误: " if isinstance(e, ConfigError) else ""
        print(f"{prefix}{e}", file=sys.stderr)
        # 运行期致命错误(如 QbCompatError)时 manager 已构造且通知启用 -> 补发一条退出通知;
        # 启动失败(配置错误/锁竞争)场景 manager 为 None(无配置可读), 不发; 任何失败不影响退出码
        notify_fatal(f"{prefix}{e}", manager.config.notify if manager is not None else None)
        return 1


if __name__ == "__main__":
    main()
