"""产品进程起停 —— 真机片「进程边界」类用例的公共件(RM01 起, 后续片可复用)。

为什么不复用 runner.py: 那个管的是 **qB 实例**(当前环境主/副实例的进程, 见 env_registry), 这里管的是**产品自身**
(`python -m auto_qb <config>`)。两者的生命周期、日志位置、退出语义完全不同, 混在一起会让
"停的是谁"变成每次都要想一遍的问题。

四条硬事实(前三条 2026-10-31 RM01 实测得出, 全部有现场证据, 别再踩; 第 4 条 2027-01-02 cpp 接线新增):

1. **`--dry-run` 不启 WEB 服务** —— `webui/module.py:66` 是 `if dry_run or not web.enabled: return`。
   所以 WEB 相关用例(启动日志/端口/token)**必须不带 --dry-run**; 反过来, 只验进程边界的用例
   可以带, 少一堆副作用。
2. **Windows 上从外部发 SIGTERM 等于强杀** —— `Popen.send_signal(SIGTERM)` 走 TerminateProcess,
   退出码 1, `finally` 一行都不跑, 日志里没有收尾。真正的 SIGTERM handler(`cli._sigterm_to_keyboardinterrupt`)
   只能用**进程内** `signal.raise_signal(SIGTERM)` 触发(见 `graceful_after`), 或者在 Linux 上从外部发。
   Ctrl+C 那条路也不行: 子进程没有控制台, `CTRL_C_EVENT` 投递不到。
3. **配置必须写 `schema_version: 8`(产品现行版本, infra.versioning.CURRENT_VERSIONS)** —— 写旧
   版本/缺失都走版本迁移; 非 dry-run 时还会**改写**配置文件并留版本号备份, 把临时目录搅浑。
   (原口径「必写 5 避免迁移改写」已过期: 产品 v5→v6 迁移上线的瞬间 5 就不再是免迁版本。)
4. **cpp 后端(REAL_BACKEND=cpp)与 Python 生命周期不同, 别混着假设**(2027-01-02 接线实测):
   二进制直启无启动器; 日志只走 stdout, 由本模块重定向到 <data_dir>/logs/auto-qb.log;
   就绪行措辞是「WebUI 监听 http://…」不是 Python 的「WEB UI 已启动」(wait_web 两者都认);
   **无优雅退出通路**(无信号 handler/停机路由/stop.flag 监听), graceful_after 拒跑,
   优雅退出/锁释放/收尾落盘类用例对 cpp 属产品缺口, 记 BLOCKED 而不是改测试迁就。

安全口径: 生成的配置**只指向副实例**(空库, env_registry 当前环境的 SECONDARY), 端口不走参数;
用例开头可 `assert_cfg_target()` 复核, 防止手滑把产品进程指到主实例(PRIMARY)的真实种子上。
"""
from __future__ import annotations

import os
import socket
import subprocess
import sys
import time
from pathlib import Path

from . import instances

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]  # tests/real/lib -> 仓库根
PY = ROOT / ".venv" / "Scripts" / "python.exe"
WORK = HERE.parent / ".work" / "rm01"  # 与 seed.py 同族的 .work 落点

# ---------- 后端选择(issue 27-01-01-1750: tests/real 接 C++ 二进制) ----------

BACKEND_CHOICES = ("python", "cpp")


def backend() -> str:
    """产品后端: REAL_BACKEND=cpp 切原生二进制, 缺省 python(既有用例与环境面零变化)。

    与 e2e 轨的 E2E_BACKEND 同型; 真机轨用自己的 REAL_BACKEND, 不复用 e2e 的语义
    (那套是给 playwright 桩服务的, 这套直接起产品进程)。
    """
    value = os.environ.get("REAL_BACKEND", "python").strip().lower()
    if value not in BACKEND_CHOICES:
        raise RuntimeError(f"REAL_BACKEND 只认 {'/'.join(BACKEND_CHOICES)}, 得到 {value!r}")
    return value


def cpp_exe() -> Path:
    """C++ 二进制路径: REAL_CPP_EXE 显式覆盖, 缺省按平台解析(与 scripts/cpp_ui_harness.py 同源)。"""
    override = os.environ.get("REAL_CPP_EXE", "").strip()
    if override:
        exe = Path(override)
    else:
        name = "windows-msvc/auto-qb.exe" if os.name == "nt" else "linux-release/auto-qb"
        exe = ROOT / "src-cpp" / "build" / name
    if not exe.is_file():
        raise RuntimeError(f"C++ 二进制不存在: {exe}(先构建 windows-msvc 预设, 或用 REAL_CPP_EXE 显式指路)")
    return exe


def __getattr__(name: str):
    """PEP 562: QB_PORT 首次访问惰性求值 —— 保持 app.QB_PORT 访问形式与 int 类型不变。"""
    if name == "QB_PORT":
        value = instances.SECONDARY  # 只碰空库副实例(环境注册表派生)
    else:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    globals()[name] = value
    return value


WEB_PORT_LO, WEB_PORT_HI = 39000, 39999  # 与主/副实例/生产 WEB 端口互不重叠
WEB_START_TIMEOUT = 30.0

CONFIG_TEMPLATE = """\
config:
    schema_version: 8
    qbittorrent:
        host: 127.0.0.1
        port: {qb_port}
        username: ""
        password: ""
    data_dir: "{data_dir}"
    main_tick: 1.5S
    interval: 60S
    log:
        level: INFO
    grouping:
        enabled: false
    web:
        enabled: {web_enabled}
        host: 127.0.0.1
        port: {web_port}
        skip_local_verify: true
    notify:
        enabled: false
"""

# ---------- 端口 ----------


def port_free(port: int) -> bool:
    """能否 bind 到 127.0.0.1:port(探空口径, 不占端口)

    **不要加 SO_REUSEADDR**: Windows 上它的语义是「允许抢占别人正在监听的端口」, 于是
    `bind` 成功并不代表端口空闲 —— 实测 2026-10-31 RM01-07 就因此谎报「已释放」, 紧接着
    重启撞 Errno 10048。裸 bind 才是可信探针。
    """
    s = socket.socket()
    try:
        s.bind(("127.0.0.1", port))
        return True
    except OSError:
        return False
    finally:
        s.close()


_USED_PORTS: set[int] = set()

RETRIES = 3  # 回绑自验被抢的上限(与 tests/_test_ports.py 的 RETRIES=3 同口径)


def free_port(lo: int = WEB_PORT_LO, hi: int = WEB_PORT_HI) -> int:
    """取一个当前空闲、且**本会话没用过**的端口; 段内全被占则抛(不静默退到别的段)

    为什么记 `_USED_PORTS`: 上一条用例刚停掉的进程, 监听套接字在 Windows 上要过一小会儿
    才真正消失(实测 2026-10-31: 整片连跑时 RM01-07 抢到 RM01-05 刚释放的 39000, 立刻
    10048; 单跑则不复现)。端口段够大, 直接不复用比 sleep 等它更可靠 —— 也避免"多睡一会儿
    就好了"这种靠时间的假稳。

    探空之后**立即回绑自验**(计划 26-11-03-0316 S5): `port_free` 的 bind+close 与产品进程真正
    监听之间有 TOCTOU 窗口, 回绑把窗口压到最小; 连抢 RETRIES 次即抛, 不静默换段/降级。
    """
    misses = 0
    for port in range(lo, hi + 1):
        if port in _USED_PORTS:
            continue
        if not port_free(port):
            continue
        try:
            with socket.socket() as probe:
                probe.bind(("127.0.0.1", port))  # 回绑自验: 窗口内被抢则 OSError(10048)
        except OSError:
            misses += 1
            if misses >= RETRIES:
                raise RuntimeError(f"{lo}-{hi} 段连续 {RETRIES} 次取号后回绑均被抢 —— 先查残留进程")
            continue
        _USED_PORTS.add(port)
        return port
    raise RuntimeError(f"{lo}-{hi} 段没有可用端口 —— 先查残留进程")


# ---------- 临时工作区 / 配置 ----------


def case_dir(name: str, fresh: bool = True) -> Path:
    """用例专属目录 <tests/real>/.work/rm01/<name>; fresh=True 时先清空"""
    d = WORK / name
    if fresh and d.exists():
        import shutil

        shutil.rmtree(d, ignore_errors=True)
    d.mkdir(parents=True, exist_ok=True)
    return d


def write_config(
    case: Path,
    web_port: int | None = None,
    web_enabled: bool = True,
    qb_port: int | None = None,
) -> Path:
    """生成临时配置; 返回配置路径。data_dir 落在 case 目录内(状态/锁/token/日志都在里面)"""
    if qb_port is None:
        qb_port = instances.SECONDARY
    data_dir = (case / "data").as_posix()
    cfg = case / "config.yml"
    cfg.write_text(
        CONFIG_TEMPLATE.format(
            qb_port=qb_port,
            data_dir=data_dir,
            web_enabled="true" if web_enabled else "false",
            web_port=web_port if web_port is not None else free_port(),
        ),
        encoding="utf-8",
    )
    return cfg


def assert_cfg_target(cfg: Path, qb_port: int | None = None) -> None:
    """复核配置指向副实例(空库) —— 防手滑把产品进程指到主实例的真实种子上"""
    if qb_port is None:
        qb_port = instances.SECONDARY
    text = cfg.read_text(encoding="utf-8")
    if f"port: {qb_port}" not in text:
        raise AssertionError(f"配置未指向 {qb_port}, 拒跑: {cfg}")
    primary = instances.PRIMARY
    if f"port: {primary}" in text:
        raise AssertionError(f"配置指向了 {primary}(真实种子), 拒跑: {cfg}")


def log_path(case: Path) -> Path:
    """产品日志: <data_dir>/logs/auto-qb.log"""
    return case / "data" / "logs" / "auto-qb.log"


def read_log(case: Path) -> str:
    p = log_path(case)
    return p.read_text(encoding="utf-8", errors="replace") if p.is_file() else ""


# ---------- 进程 ----------

# cpp 后端的日志文件占用登记: {归一化 log_path: AppProc} —— open("wb") 是截断打开, 同一
# 日志文件已有存活 cpp 进程时二次 start(如 RM01-09 托盘双开形态)会把两进程的写偏移错位、
# 日志出 NUL 空洞, 拒跑比容错诚实(评审 r1 minor, 2027-01-02)。
_CPP_LOG_OWNERS: dict[str, "AppProc"] = {}


class AppProc:
    """一个产品进程。所有起法都经 `start()`; 收尾必须 `stop()/kill()` 之一。"""
    def __init__(self, popen: subprocess.Popen, case: Path, cfg: Path, *, log_fh=None):
        self.popen = popen
        self.case = case
        self.cfg = cfg
        # cpp 后端的 stdout 重定向句柄(start() 打开, stop/kill 关闭); python 路径恒 None
        self._log_fh = log_fh

    # 观测
    @property
    def pid(self) -> int:
        """**启动器**的 pid(Popen 拿到的那个)。

        WARN: 不等于跑代码那个进程的 pid: uv 在 Windows 上给 venv 的 `Scripts/python.exe` 是个
        47KB 启动器(基解释器 91KB), 它 CreateProcess 出真解释器再等着 —— 所以 `Popen.pid`
        与产品日志/锁 meta 里的 pid **不是同一个**。要真 pid 用 `real_pid()`。
        """
        return self.popen.pid

    def real_pid(self) -> int:
        """真正在跑产品代码的 pid: 优先取锁 meta(持锁者就是它), 拿不到退回启动器 pid"""
        meta = self.case / "data" / "state.lock.meta.json"
        try:
            import json

            return int(json.loads(meta.read_text(encoding="utf-8"))["pid"])
        except (OSError, ValueError, KeyError):
            return self.popen.pid

    def alive(self) -> bool:
        return self.popen.poll() is None

    def returncode(self) -> int | None:
        return self.popen.poll()

    def wait(self, timeout: float = 30.0) -> int:
        return self.popen.wait(timeout=timeout)

    def log(self) -> str:
        return read_log(self.case)

    def wait_log(self, pattern: str | tuple[str, ...], timeout: float = WEB_START_TIMEOUT) -> bool:
        """等日志里出现 pattern(给 tuple = 任一命中即算); 超时返回 False(由用例决定怎么判, 这里不抛)"""
        patterns = (pattern, ) if isinstance(pattern, str) else tuple(pattern)
        deadline = time.time() + timeout
        while time.time() < deadline:
            log = self.log()
            if any(p in log for p in patterns):
                return True
            if not self.alive():
                log = self.log()
                return any(p in log for p in patterns)
            time.sleep(0.15)
        return False

    def wait_web(self, timeout: float = WEB_START_TIMEOUT) -> bool:
        # 就绪行措辞随后端不同: Python = "WEB UI 已启动", C++ = "WebUI 监听 http://"
        # (2027-01-02 接线实测 src-cpp/apps/auto_qb/app.cpp:3710)。语义都是"web 可服务"。
        return self.wait_log(("WEB UI 已启动", "WebUI 监听 http://"), timeout)

    # 收尾

    def _close_log_fh(self) -> None:
        if self._log_fh is not None:
            try:
                self._log_fh.close()
            except OSError:
                pass
            self._log_fh = None
            _CPP_LOG_OWNERS.pop(str(log_path(self.case).resolve()), None)

    def stop(self, timeout: float = 15.0) -> int | None:
        """请求退出并等待: 先走优雅路径(见 graceful_after), 不行再强杀"""
        if not self.alive():
            self._close_log_fh()
            return self.returncode()
        try:
            self.popen.terminate()
            rc = self.popen.wait(timeout=timeout)
            self._close_log_fh()
            return rc
        except subprocess.TimeoutExpired:
            self.kill()
            return self.returncode()

    def kill(self) -> None:
        """强杀整棵进程树(taskkill /F /T): 模拟崩溃/断电, 用于验「锁会不会被永久占住」

        外部强杀非优雅: 退出码恒 1、finally 不跑、state 不优雅落盘。受控停走
        sentinel 通路(start_bypass_app, 进程内 SIGTERM)或 start(graceful_after=...)
        自发 SIGTERM —— 理由是 rc 可断言 + 优雅落盘, 不是防孤儿; stop() 本体即
        外部 terminate, 同属非优雅路径。
        孤儿机制已证伪: uv venv trampoline 下 stub 死连带真解释器终止(job-object),
        无孤儿持锁(片B 26-11-18-0425 §03.2-1 + RM04-22 两遍, 见
        kb.pit show bg-process-cleanup-taskstop); /T 保留无害。
        """
        if not self.alive():
            self._close_log_fh()
            return
        subprocess.run(
            ["taskkill", "/F", "/T", "/PID", str(self.popen.pid)],
            capture_output=True,
            check=False,
        )
        try:
            self.popen.wait(timeout=10)
        except subprocess.TimeoutExpired:
            pass
        self._close_log_fh()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.stop()
        return False


def _graceful_runner(case: Path) -> Path:
    """生成"N 秒后给自己发 SIGTERM"的跑壳 —— Windows 上唯一能触发 handler 的办法(见模块 docstring 第 2 条)"""
    runner = case / "runner_graceful.py"
    runner.write_text(
        "import signal, sys, threading\n"
        "from auto_qb import cli\n"
        "# argv: <脚本> <配置> <延迟秒>; 延迟先 pop, 否则 argparse 报 unrecognized\n"
        "delay = float(sys.argv.pop(2))\n"
        "threading.Timer(delay, lambda: signal.raise_signal(signal.SIGTERM)).start()\n"
        "raise SystemExit(cli.main() or 0)\n",
        encoding="utf-8",
    )
    return runner


def start(
    cfg: Path,
    case: Path | None = None,
    *,
    dry_run: bool = False,
    graceful_after: float | None = None,
    extra_args: list[str] | None = None,
    check_target: bool = True,
) -> AppProc:
    """起一个产品进程。

    dry_run:        传 --dry-run(注意: 同时**不会**启 WEB 服务)
    graceful_after: 不为 None 时走 `_graceful_runner`, N 秒后给自己发 SIGTERM ⇒ 走优雅退出
    check_target:   False 时跳过 assert_cfg_target(给 rm02 这类把 qB 端口指向本地代理/
                    空端口做测量的片; 安全自查由各片 write_cfg 自负)

    cpp 后端(REAL_BACKEND=cpp)差异(2027-01-02 接线时实测, 见模块 docstring 第 4 条):
      * cmd 换成二进制直启(无 python/uv 启动器, real_pid() 退路 popen.pid 就是真 pid);
      * stdout/stderr 重定向到与 Python 相同的 <data_dir>/logs/auto-qb.log —— C++ 日志
        只走 stdout 无文件 sink, 不重定向 wait_log/wait_web 就没东西可读(与
        cpplib.start_product / acceptance 脚本同做法); AppProc.stop/kill 负责关句柄;
      * graceful_after 不支持: 进程内 SIGTERM 跑壳是 Python 专属, C++ 无优雅退出通路
        (无信号 handler/停机路由/stop.flag 监听), 触发即报错, 用例对 cpp 记 BLOCKED/N-A。
    """
    case = case or cfg.parent
    if check_target:
        assert_cfg_target(cfg)
    if backend() == "cpp":
        if graceful_after is not None:
            raise RuntimeError(
                "cpp 后端不支持 graceful_after(进程内 SIGTERM 跑壳是 Python 专属; "
                "C++ 二进制目前无优雅退出通路) —— 优雅退出类用例对 cpp 记 BLOCKED"
            )
        cmd = [str(cpp_exe()), str(cfg)]
        if dry_run:
            cmd.append("--dry-run")
        if extra_args:
            cmd.extend(extra_args)
        log_file = log_path(case)
        log_file.parent.mkdir(parents=True, exist_ok=True)
        owner_key = str(log_file.resolve())
        prev = _CPP_LOG_OWNERS.get(owner_key)
        if prev is not None and prev.alive():
            raise RuntimeError(f"cpp 后端同一日志文件已有存活进程占用(截断打开会写穿), 拒跑: {log_file}")
        log_fh = open(log_file, "wb")
        try:
            popen = subprocess.Popen(
                cmd,
                cwd=str(ROOT),
                stdout=log_fh,
                stderr=subprocess.STDOUT,
                env={**os.environ},
            )
        except BaseException:
            log_fh.close()
            raise
        proc = AppProc(popen, case, cfg, log_fh=log_fh)
        _CPP_LOG_OWNERS[owner_key] = proc
        return proc
    if graceful_after is not None:
        cmd = [str(PY), str(_graceful_runner(case)), str(cfg), str(graceful_after)]
    else:
        cmd = [str(PY), "-m", "auto_qb", str(cfg)]
    if dry_run:
        cmd.append("--dry-run")
    if extra_args:
        cmd.extend(extra_args)
    popen = subprocess.Popen(
        cmd,
        cwd=str(ROOT),
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        env={
            **os.environ, "PYTHONIOENCODING": "utf-8"
        },
    )
    return AppProc(popen, case, cfg)


def run_cli(args: list[str], timeout: float = 60.0) -> subprocess.CompletedProcess:
    """跑一次产品 CLI 并收齐 stdout/stderr(用于"起不来"类断言: 退出码 + stderr 文案)"""
    if backend() == "cpp":
        cmd = [str(cpp_exe()), *args]
    else:
        cmd = [str(PY), "-m", "auto_qb", *args]
    return subprocess.run(
        cmd,
        cwd=str(ROOT),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
        env={
            **os.environ, "PYTHONIOENCODING": "utf-8"
        },
    )


# ---------- 注册表(开机自启) ----------

RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
APP_KEY = "auto-qb"


def registry_backup() -> tuple[bool, str | None]:
    """备份 HKCU\\...\\Run\\auto-qb: (是否存在, 原值)。读不到按不存在处理(不抛)"""
    if sys.platform != "win32":
        return (False, None)
    import winreg

    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as key:
            value, _ = winreg.QueryValueEx(key, APP_KEY)
            return (True, str(value))
    except OSError:
        return (False, None)


def registry_restore(existed: bool, value: str | None) -> None:
    """按备份还原: 原本不存在就删掉(不留痕), 原本有值就写回。失败抛, 由用例记红"""
    if sys.platform != "win32":
        return
    import winreg

    if existed and value is not None:
        with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as key:
            winreg.SetValueEx(key, APP_KEY, 0, winreg.REG_SZ, value)
        return
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as key:
            winreg.DeleteValue(key, APP_KEY)
    except OSError:
        pass
