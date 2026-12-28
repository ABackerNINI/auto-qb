r"""测试期"真实系统副作用"**记账器与判定策略**(2026-09-18 普查后固化)。

**为什么要有它**: 2026-09-18 用户报"测试时会弹出系统通知框", 根因是测试真的走了系统通知通道;
修完通知后做了一次**全量副作用普查**, 又挖出一个"真写 HKCU 注册表且写完不清理"的 AUMID 键。
那次普查用的是临时探针(在 `%TEMP%` 里, 随会话消失)。本模块把它固化成**常驻守卫** ——
同类问题不再靠人肉发现。

**做什么**: 拦在五类"真实副作用入口"之前**记账**(只记录, 一律放行给真实实现), 再按
`is_violation()` 判定是否越界:

| 类别 | 记账入口 | 放行条件(不在放行条件内 = 越界) |
|---|---|---|
| `POPEN` | `subprocess.Popen.__init__` | 可执行名 ∈ `ALLOWED_EXECUTABLES`(`node` / `explorer.exe` / `git`), 或**临时目录里的 wrapper**(`commands` / `commands.cmd`), 或**临时目录内的 `cmd /c mklink /J <link> <target>`**(junction 守阵用例; 26-12-18) |
| `REG` | `winreg.CreateKeyEx` / `DeleteKey` | 键路径 ∈ `ALLOWED_REG_KEYS` |
| `REGVAL` | `winreg.SetValueEx` / `DeleteValue` | 值名 ∈ `ALLOWED_REG_VALUES` |
| `FSDEL` | `os.remove` / `unlink` / `rmdir` + `shutil.rmtree` | 路径落在临时目录(带 `dir_fd` 的先补齐为绝对路径)或 `RAM_SCRATCH_ROOTS`(内存盘纯写面, 26-11-28) |
| `SYMLINK` | `os.symlink` | 路径落在临时目录(同上)或 `RAM_SCRATCH_ROOTS` |
| `BIND` | `socket.socket.bind` | 地址为回环 |
| `CONNECT` | `socket.socket.connect` / `socket.create_connection` | 目标为回环(测试不得连外网) |
| `LAUNCH` | `os.startfile` / `os.system` / `webbrowser.open` / `utils._win_shell_open` / `utils._win_shell_enter` | **无** —— 一律越界 |

`LAUNCH` 是单列的一类: 它们**不走 `subprocess`**(所以 `POPEN` 抓不到), 但同样会"弹个窗口"
(资源管理器 / 浏览器 / shell), 和用户最初报的"测试时弹出系统通知框"是同一族问题。
`open_path()` 在 Windows 上: 文件定位选中走 `utils._win_shell_open`(Shell PIDL), 目录进入
走 `utils._win_external_enter`(`Popen(["explorer.exe", path])`, 由 `POPEN` 覆盖并放行),
两者都不再自动降级回 `os.startfile` 之外的进程内路线; `/api/open-path` 能触达这些入口。
`_win_shell_enter` 已从目录分支下线, 但函数本身仍被单测直接覆盖, 故保留 LAUNCH 记账。
!`_win_shell_open` / `_win_shell_enter` 都是 **ctypes 直调 shell32**, 不经过任何 stdlib 入口
—— 所以必须像 `os.startfile` 一样**各自单列进 LAUNCH**, 否则"长路径打开"这两条路线在守阵里
是**盲区**: 用一个守阵看不见的 API 换掉它看得见的 API, 等于把守卫废掉。
(`subprocess.call/check_output/run` 内部都会走到 `Popen`, 由 `POPEN` 覆盖, 不必单列。)

**不做什么**: 1.**不阻断**任何操作(只记账, 语义不变); 2.不记录只读操作
(`winreg.OpenKey`/`QueryValue`/`os.stat` 等无副作用); 3.`SetValueEx` 只记值名不记键路径 ——
本仓两处调用都紧跟 `CreateKeyEx`, 键路径由 `REG` 那条记录覆盖(见 `is_violation` 注释)。

**已知坑(普查时踩过, 已固化在 `is_temp_path`)**: 用 `tempfile.gettempdir()` 直接做
`abspath` 前缀比对会被 Windows 扩展长度前缀 `\\?\` 绕过(`abspath` 不剥它) —— 那次把
157 条"临时目录内的 pytest 自检清理"全误判成"仓库外删除"。

**已知坑 2(2026-09-19 Linux CI 踩到, 已固化在 `_with_dir_fd`)**: POSIX 的 `shutil.rmtree` 走
fd 版实现, 删目录内条目时传**纯文件名 + `dir_fd`**(Windows 无 `dir_fd`, 走拼接路径版)。
只记 `path` 会记到 `'state.json'` 这种裸名字 ⇒ 被判成"临时目录外删除" ⇒ 一次 Linux CI
78 条假阳性。守卫因此必须在记账前把 `dir_fd` 补成绝对路径, 否则**同一份测试在 Windows 全绿、
在 Linux 全红**。
"""
import os
import shutil
import socket
import subprocess
import tempfile
from typing import Any, List, Optional, Tuple

# ============================ 放行清单(与普查实测一一对应) ============================

# 测试期允许启动的外部进程: 前端静态守阵的 node 语法校验 + 打开目标文件夹的外部 explorer.exe
# + git (git.backup 命令用例在临时目录建仓库/裸库验证捕获与推库; 全部落在临时根, 不碰真实仓库)
ALLOWED_EXECUTABLES = frozenset({"explorer.exe", "node", "node.exe", "git", "git.exe"})

# 测试期允许启动的 **wrapper 脚本** —— 且必须落在临时目录里。
# 为什么必须开这个口: `commands` wrapper 的核心承诺就是"`commands run <task>` 真能敲",
# 所以那条用例必须**真跑一次**生成的脚本; 而 Windows 下 CreateProcess 不认 shebang,
# 只能经 shell(→ cmd.exe)跑 `commands.cmd`。放行面收得很窄: 文件名就是这两个,
# 且路径必须在临时目录(即用例自己刚生成的那一份)。
ALLOWED_TEMP_WRAPPERS = frozenset({"commands", "commands.cmd"})

# Windows junction 只能用 `cmd /c mklink /J` 建 (mklink 是 cmd 内建命令, 无 exe 可走
# ALLOWED_EXECUTABLES)。sync_agent_skills 的守阵用例要真建/真摘链接才测得出自愈, 故
# 窄开口: 命令形态必须是 cmd /c mklink /J, 且 link 与 target 都落在临时目录里 ——
# 防止任意 cmd 调用借这条口子放行。
ALLOWED_MKLINK_FORMS = frozenset({"cmd", "cmd.exe"})

# 允许写入的注册表键: autostart 的 HKCU Run 键(既有明文约定, 且用例在 finally 里自清理)。
# 注意 AUMID 键**不在**其中 —— 它由 conftest 的守卫拦成空操作, 真落盘就是越界。
ALLOWED_REG_KEYS = (r"Software\Microsoft\Windows\CurrentVersion\Run", )

# 允许读写的注册表值名: autostart 自己那个值(写 + 删都走它)
ALLOWED_REG_VALUES = ("auto-qb", )

# ============================ 判定工具 ============================


def _norm_path(path: Any) -> str:
    """规范化路径为可比较形式: 剥掉 Windows 扩展长度前缀 `\\\\?\\` 后转 normcase。

    `os.path.abspath()` **不会**剥掉 `\\\\?\\` 前缀, 直接拿它与 `tempfile.gettempdir()` 比前缀
    会把临时目录下的操作全判成"仓库外"(2026-09-18 普查的 157 条假阳性)。
    """
    s = str(path)
    if s.startswith("\\\\?\\"):
        rest = s[4:]
        s = "\\\\" + rest[4:] if rest.upper().startswith("UNC\\") else rest
    try:
        s = os.path.realpath(s)
    except OSError:  # 路径不存在/不可读时退回原样, 判定交给调用方
        pass
    return os.path.normcase(s)


def _path_of_fd(fd: Any) -> Optional[str]:
    """文件描述符 -> 它指向的目录路径; 取不到返回 None

    Linux 读 `/proc/self/fd/<fd>`; macOS 用 `fcntl.F_GETPATH`。两者都不可用时返回 None ——
    此时调用方保留原始(相对)路径, 判定按"宁可误报"处理。
    """
    try:
        target = os.readlink("/proc/self/fd/%d" % int(fd))
    except (OSError, ValueError, TypeError, AttributeError):
        target = None
    if not target:
        try:
            import fcntl
            raw = fcntl.fcntl(int(fd), getattr(fcntl, "F_GETPATH", 0), b"\x00" * 4096)  # 仅 macOS 有 F_GETPATH
            target = raw.split(b"\x00", 1)[0].decode("utf-8", "replace")
        except (OSError, ValueError, TypeError, AttributeError, ImportError):
            target = None
    if target and target.endswith(" (deleted)"):  # 目录已被删时 Linux 返回的形态, 剥掉后缀再拼接
        target = target[:-len(" (deleted)")]
    return target or None


def _with_dir_fd(path: Any, kw: dict) -> Any:
    """把 `dir_fd` 相对的路径补全为绝对路径(无 `dir_fd` 时原样返回)

    !为什么必须补: POSIX 上 `shutil.rmtree` 走 fd 版实现(`_rmtree_safe_fd`), 删目录内条目时传的是
    **纯文件名 + dir_fd** —— Windows 不支持 `dir_fd`, 走的是拼接好绝对路径的另一支。于是同一份
    `TemporaryDirectory` 清理, 在 Windows 上记到 `<temp>\\xxx\\state.json`, 在 Linux 上只记到
    `'state.json'`; 后者 realpath 后落在 CWD(仓库根目录), 被判成"临时目录外删除"。
    2026-09-19 Linux CI 的 78 条越界里有 76 条是这个假阳性。
    """
    if not kw.get("dir_fd"):
        return path
    base = _path_of_fd(kw["dir_fd"])
    if not base:
        return path
    try:
        return os.path.join(base, str(path))
    except (TypeError, ValueError):
        return path


# ============================ 临时根登记面 ============================

# 已登记的临时根(归一化后, 唯一一份)。pytest 的 `--basetemp` 由
# `tests/unit/conftest.py::pytest_configure` 登记进来 —— `tmp_path` 落在 basetemp 下,
# basetemp 越界时若不入根集, `tmp_path` 里的删除/建链会被判越界, 会话夹具收尾让整轮假红
# (2026-12-04 现场复现 4 failed + 1 error)。与 `_temp_roots()` / `_roots_signature()`
# 同源: 两处都只读本表, 不在别处再存一份根集。
_REGISTERED_TEMP_ROOTS: List[str] = []


def register_temp_root(path: Any) -> None:
    """登记一个临时根(经 `_norm_path` 归一化、幂等、去重)

    登记值同时进入 `_temp_roots()` 的判定面与 `_roots_signature()`; 后者含登记值 ⇒ 新登记
    必然改变签名, `_ROOTS_CACHE` 随之失效重算(否则登记形同虚设)。不做存在性前置: pytest
    首次取 `tmp_path` 才创建 basetemp, 配置期该目录必然不存在。
    """
    try:
        norm = _norm_path(path)
    except (OSError, ValueError):
        return
    if norm and norm not in _REGISTERED_TEMP_ROOTS:
        _REGISTERED_TEMP_ROOTS.append(norm)


def _roots_signature() -> Tuple[str, ...]:
    """临时根来源的**当前**快照: 任一项变化即重算根集合(见 `_temp_roots` 的导入顺序坑)

    !必须含 `_REGISTERED_TEMP_ROOTS`: 登记新根不改签名的话 `_ROOTS_CACHE` 不失效, 登记就白做了。
    """
    return (
        (tempfile.gettempdir(), ) + tuple(os.environ.get(name, "")
                                          for name in ("TMPDIR", "TEMP", "TMP")) + tuple(_REGISTERED_TEMP_ROOTS)
    )


_ROOTS_CACHE: Optional[Tuple[Tuple[str, ...], List[str]]] = None


def _temp_roots() -> List[str]:
    """临时目录根集合(取所有可能的来源, 避免不同机器上 gettempdir 不一致)

    !不能固化成模块级常量(2026-11-02 串行 `-n 0` 的 12 条假阳性): `tests/conftest.py` 先
    `import sidefx`、后跑 `_tmp_bootstrap.bootstrap()` 把 `TMPDIR` 切到 lane 目录
    (`<base>\\<slug>-<hash8>\\<lane>`)。导入时求值只拿到切换前的系统 temp ⇒ lane 目录内的
    删除/建链全被判"临时目录外"(xdist worker 导入时 TMPDIR 已就位, 所以只有串行暴露)。
    改为首次判定时求值 + 按 `_roots_signature()` 失效: 每条路径多几次 env 读取, 不重复 realpath。
    """
    global _ROOTS_CACHE
    signature = _roots_signature()
    if _ROOTS_CACHE is not None and _ROOTS_CACHE[0] == signature:
        return _ROOTS_CACHE[1]
    candidates = [tempfile.gettempdir(), "/tmp", "/var/tmp"]
    for name in ("TMPDIR", "TEMP", "TMP"):
        value = os.environ.get(name)
        if value:
            candidates.append(value)
    # 已登记的根(如 pytest 的 --basetemp)与上面**同源**判定; 登记值已归一化, 这里再走一次
    # `_norm_path` 是幂等的, 保留统一入口便于异常路径被同一段 try 兜住。
    candidates.extend(_REGISTERED_TEMP_ROOTS)
    roots = []
    for c in candidates:
        try:
            roots.append(_norm_path(c))
        except (OSError, ValueError):
            # 环境变量里的临时目录取值可能是畸形串(含空字节/超长等); 记账器绝不能因此拖垮整个测试会话
            continue
    _ROOTS_CACHE = (signature, roots)
    return roots


def is_temp_path(path: Any) -> bool:
    """路径是否落在临时目录下(经 realpath, 符号链接指向仓库外也会被识别)

    判定不了时返回 False(= 当作"不在临时目录" ⇒ 记越界) —— 守卫的取舍是**宁可误报也不能漏报**。
    """
    try:
        target = _norm_path(path)
    except (OSError, ValueError):  # 畸形路径(空字节/超长等): 记账器不得因此拖垮被记的那个调用
        return False
    for root in _temp_roots():
        if target == root or target.startswith(root.rstrip("\\/") + os.sep):
            return True
    return False


# ============================ 内存盘纯写面(26-11-28) ============================
# 宿主机内存盘 R:\ 经共享挂载 Z:\R(VMware HGFS) —— 真机大种子/rm04 探针的落点
# (tests/real/seed.py::RAM_ROOT_CANDIDATES、rm04_relocate._ram_root)。这些根下的
# FS 删除/建链是**探针刻意行为**(探测内存盘可用性), 不是越界副作用, 放行。
# ! Z:\R 是映射盘: realpath 会把它解析成 \\vmware-host\... UNC, 因此这里两侧同样经
#   _norm_path 归一后比对, 事件路径与根字面量各自归一, 不裸拼前缀。
RAM_SCRATCH_ROOTS = (r"R:\qbt-fake", r"Z:\R\qbt-fake")


def _in_ram_scratch(path: Any) -> bool:
    try:
        target = _norm_path(path)
    except (OSError, ValueError):
        return False
    for root in RAM_SCRATCH_ROOTS:
        try:
            base = _norm_path(root)
        except (OSError, ValueError):
            continue
        if target == base or target.startswith(base.rstrip("\\/") + os.sep):
            return True
    return False


def is_loopback(addr: Any) -> bool:
    """socket 地址是否为回环(测试只允许监听本机)"""
    host = addr[0] if isinstance(addr, (list, tuple)) else addr
    host = str(host).lower()
    return host in ("localhost", "::1") or host.startswith("127.")


def _allowed_executable(args: Any) -> bool:
    if isinstance(args, (list, tuple)) and args:
        exe = os.path.basename(str(args[0])).lower()
        return exe in ALLOWED_EXECUTABLES
    return False


def _allowed_temp_wrapper(args: Any) -> bool:
    """临时目录里的 wrapper 脚本(`commands` / `commands.cmd`)。

    两种形态都要认: 普通调用是 list(`args[0]` 即可执行文件), `shell=True` 时是一个命令串
    (首个 token 才是可执行文件)。
    """
    if isinstance(args, (list, tuple)):
        if not args:
            return False
        head = str(args[0])
    elif isinstance(args, str):
        head = args.strip().split(" ", 1)[0].strip('"')
    else:
        return False
    if os.path.basename(head).lower() not in ALLOWED_TEMP_WRAPPERS:
        return False
    return is_temp_path(head)


def _allowed_temp_mklink(args: Any) -> bool:
    """临时目录内 `cmd /c mklink /J <link> <target>` 放行(两端路径都必须在临时目录)。"""
    if not (isinstance(args, (list, tuple)) and len(args) == 6):
        return False
    parts = [str(a) for a in args]  # 精确 6 元: cmd /c mklink /J <link> <target>, 多一个尾参就可能是被 & 拼接的命令
    if any(ch in part for part in parts for ch in "&|<>"):
        return False
    if os.path.basename(parts[0]).lower() not in ALLOWED_MKLINK_FORMS:
        return False
    if [p.lower() for p in parts[1:4]] != ["/c", "mklink", "/j"]:
        return False
    return is_temp_path(parts[4]) and is_temp_path(parts[5])


def is_violation(record: "Record") -> bool:
    """一条记录是否越界(不在放行清单里)"""
    kind, detail = record
    if kind == "POPEN":
        return not (_allowed_executable(detail) or _allowed_temp_wrapper(detail) or _allowed_temp_mklink(detail))
    if kind == "REG":
        return not str(detail).startswith(ALLOWED_REG_KEYS)
    if kind == "REGVAL":
        return str(detail) not in ALLOWED_REG_VALUES
    if kind == "FSDEL":
        return not (is_temp_path(detail) or _in_ram_scratch(detail))
    if kind == "SYMLINK":
        return not (is_temp_path(detail) or _in_ram_scratch(detail))
    if kind in ("BIND", "CONNECT"):
        return not is_loopback(detail)
    if kind == "LAUNCH":
        return True  # 弹窗口类副作用没有"测试期可以忍"的情形
    return True  # 未知类别一律当越界, 免得新类别悄悄漏过


# ============================ AUMID 空操作替身 ============================

# 记录项: (类别, 明细) —— 明细是可打印对象, 失败时便于定位
Record = Tuple[str, Any]


class StubRegKey:
    """`winreg.CreateKeyEx` 的替身: 支持 `with`, 不落盘。

    放在本模块(而不是 conftest)是为了让记账器能**识别**"被守卫拦下的调用" ——
    否则两个夹具谁先安装谁后安装会让 AUMID 键一会儿被记成越界、一会儿不被记。
    记账器见到本类型即知"这次调用没真的写注册表", 不记账、不判越界。
    """
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


# ============================ 记账器 ============================


class SideFxRecorder:
    """五类真实副作用的记账器: 安装后持续记账, 结束后按 `is_violation` 判定。"""
    def __init__(self) -> None:
        self.records: List[Record] = []
        self.installed = False
        self._saved: List[Tuple[Any, str, Any]] = []

    # ---------- 安装 / 卸载 ----------

    def install(self) -> None:
        """装上各入口的记账包装(幂等: 重复调用无副作用)"""
        if self.installed:
            return

        def patch(container, name, wrapper):
            self._saved.append((container, name, getattr(container, name)))
            setattr(container, name, wrapper)

        recorder = self

        # 1. 外部进程
        orig_popen_init = subprocess.Popen.__init__

        def popen_init(self, args, *a, **kw):
            recorder.records.append(("POPEN", args))
            return orig_popen_init(self, args, *a, **kw)

        patch(subprocess.Popen, "__init__", popen_init)

        # 1.b "启动"类: 不走 subprocess, 但同样会弹窗口(资源管理器 / 浏览器 / shell)
        for mod, name in ((os, "startfile"), (os, "system")):
            orig_launch = getattr(mod, name, None)
            if orig_launch is None:  # 非 Windows 上 os.startfile 不存在
                continue

            def make_launch(orig=orig_launch):
                def wrapper(target, *a, **kw):
                    recorder.records.append(("LAUNCH", target))
                    return orig(target, *a, **kw)

                return wrapper

            patch(mod, name, make_launch())

        import webbrowser

        orig_open_browser = webbrowser.open

        def open_browser(url, *a, **kw):
            recorder.records.append(("LAUNCH", url))
            return orig_open_browser(url, *a, **kw)

        patch(webbrowser, "open", open_browser)

        # 1.c Shell PIDL 长路径路线(本项目自己的打开入口): ctypes 直调 shell32, **不走任何
        #     stdlib 入口** ⇒ POPEN 与上面几个都抓不到, 必须单列(理由见模块 docstring 的 LAUNCH 段)。
        #     两个入口都要列: `_win_shell_open`(定位选中) 与 `_win_shell_enter`(进入目录) ——
        #     用一个守阵看不见的 API 换掉它看得见的 API, 等于把守卫废掉。
        try:
            from auto_qb.infra import utils as _aq_utils
        except ImportError:  # pragma: no cover - auto_qb 是本仓源码, 正常必在
            _aq_utils = None
        if _aq_utils is not None:
            for _shell_name in ("_win_shell_open", "_win_shell_enter"):
                if not hasattr(_aq_utils, _shell_name):
                    continue
                _orig_shell = getattr(_aq_utils, _shell_name)

                def shell_open(path, *a, _orig=_orig_shell, **kw):
                    # 只在 Windows 上记账: 该函数在 POSIX 上是**空转**(前置 return False), 与
                    # os.startfile 在非 Windows 上"根本不存在"同理 —— 没有真实副作用就不该记,
                    # 否则单测直接调它验证"非 Windows 返回 False"会被判成越界假阳性。
                    if _aq_utils.is_windows():
                        recorder.records.append(("LAUNCH", path))
                    return _orig(path, *a, **kw)

                patch(_aq_utils, _shell_name, shell_open)

        # 2. 注册表(非 Windows 无 winreg, 跳过)
        try:
            import winreg
        except ImportError:
            winreg = None  # type: ignore
        if winreg is not None:
            orig_create = winreg.CreateKeyEx

            def create_key_ex(key, sub_key, *a, **kw):
                result = orig_create(key, sub_key, *a, **kw)
                if isinstance(result, StubRegKey):
                    return result  # 被 AUMID 守卫拦成空操作 —— 不是真实写入, 不记账
                recorder.records.append(("REG", sub_key))
                return result

            patch(winreg, "CreateKeyEx", create_key_ex)

            orig_delete_key = winreg.DeleteKey

            def delete_key(key, sub_key, *a, **kw):
                recorder.records.append(("REG", sub_key))
                return orig_delete_key(key, sub_key, *a, **kw)

            patch(winreg, "DeleteKey", delete_key)

            orig_set_value = winreg.SetValueEx

            def set_value_ex(key, name, *a, **kw):
                if not isinstance(key, StubRegKey):
                    recorder.records.append(("REGVAL", name))
                return orig_set_value(key, name, *a, **kw)

            patch(winreg, "SetValueEx", set_value_ex)

            orig_delete_value = winreg.DeleteValue

            def delete_value(key, name, *a, **kw):
                recorder.records.append(("REGVAL", name))
                return orig_delete_value(key, name, *a, **kw)

            patch(winreg, "DeleteValue", delete_value)

        # 3. 文件删除
        for name in ("remove", "unlink", "rmdir"):
            orig = getattr(os, name, None)
            if orig is None:
                continue

            def make_fs_del(orig=orig):
                def wrapper(path, *a, **kw):
                    recorder.records.append(("FSDEL", _with_dir_fd(path, kw)))
                    return orig(path, *a, **kw)

                return wrapper

            patch(os, name, make_fs_del())

        orig_rmtree = shutil.rmtree

        def rmtree(path, *a, **kw):
            recorder.records.append(("FSDEL", _with_dir_fd(path, kw)))
            return orig_rmtree(path, *a, **kw)

        patch(shutil, "rmtree", rmtree)

        # 4. 建符号链接(极老版本 Windows 上 os.symlink 不存在, 那就无从"真实建链", 跳过)
        orig_symlink = getattr(os, "symlink", None)
        if orig_symlink is not None:

            def symlink(src, dst, *a, **kw):
                recorder.records.append(("SYMLINK", _with_dir_fd(dst, kw)))
                return orig_symlink(src, dst, *a, **kw)

            patch(os, "symlink", symlink)

        # 5. 网络监听
        orig_bind = socket.socket.bind

        def bind(self, addr, *a, **kw):
            recorder.records.append(("BIND", addr))
            return orig_bind(self, addr, *a, **kw)

        patch(socket.socket, "bind", bind)

        # 6. 出站连接: 测试不得连外网(本地假服务是回环, 放行)
        orig_connect = socket.socket.connect

        def connect(self, addr, *a, **kw):
            recorder.records.append(("CONNECT", addr))
            return orig_connect(self, addr, *a, **kw)

        patch(socket.socket, "connect", connect)

        orig_create_connection = socket.create_connection

        def create_connection(addr, *a, **kw):
            recorder.records.append(("CONNECT", addr))
            return orig_create_connection(addr, *a, **kw)

        patch(socket, "create_connection", create_connection)

        self.installed = True

    def uninstall(self) -> None:
        for container, name, original in reversed(self._saved):
            setattr(container, name, original)
        self._saved.clear()
        self.installed = False

    # ---------- 查询 ----------

    @property
    def violations(self) -> List[Record]:
        """越界记录(不在放行清单里的真实副作用)"""
        return [r for r in self.records if is_violation(r)]

    def report(self) -> str:
        """人类可读的台账摘要(与 2026-09-18 普查报告同形态)

        !`violations` **必须在循环外只求值一次**(2026-09-23 性能实测): 它内部对每条
        FSDEL/SYMLINK 记录都要走 `is_temp_path` -> `_norm_path` -> `os.path.realpath`,
        而本机 realpath 单次 0.18~0.48ms, 全量跑有 ~1600 条路径记录。原写法在 for 循环里
        **每种 kind 重算一次**(8 次)= 约 1.4 万次 realpath, 会话收尾白白多花 4~7s
        (实测: 该处优化后最后一个用例的 teardown 由 4.7~9.0s 降到 1.0s)。
        """
        violations = self.violations  # 单次求值; 见 docstring —— 循环内重算会把收尾拖成秒级
        lines = [f"副作用台账: 共 {len(self.records)} 条, 越界 {len(violations)} 条"]
        for kind in ("POPEN", "LAUNCH", "REG", "REGVAL", "FSDEL", "SYMLINK", "BIND", "CONNECT"):
            total = sum(1 for k, _ in self.records if k == kind)
            if not total:
                continue
            bad = sum(1 for r in violations if r[0] == kind)
            lines.append(f"  {kind:<8} {total:>4} 条, 越界 {bad}")
        for kind, detail in violations[:20]:
            lines.append(f"  !! {kind}: {detail!r}")
        return "\n".join(lines)


# 会话级单例: 由 conftest 的 autouse 夹具安装, 测试可通过同名夹具取用
SESSION: Optional[SideFxRecorder] = None

# 收尾台账文本: 夹具在 finally 里写好, 由 conftest 的 pytest_terminal_summary 打印。
# 存在的理由: 没有越界时守卫**完全静默** —— 不打印就没人知道它在工作, 久了会被当死代码删掉。
LAST_REPORT: Optional[str] = None
