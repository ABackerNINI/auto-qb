"""tests 根共享的副作用守卫原语(计划 26-12-24-0053 repo-buckets 评审 F4)。

`tests/conftest.py`(全 tests 根生效)与 `tests/unit/conftest.py` 共用同一份判据与常量,
避免把 5 个公共 autouse 夹具上提后出现两套守卫逻辑漂移。
"""
from __future__ import annotations

import os

# 通知器可执行名(小写、不含 .exe): 与 notify.PlatformChannel 的三个平台后端一一对应。
# !只作 is_notifier_cmd 的第一道筛, 不单独成判据 —— powershell/pwsh 还有非通知用途,
# 最终判据是「argv 命中通知载荷形态」(见该函数 docstring)。
NOTIFIER_EXECUTABLES = frozenset({"notify-send", "osascript", "powershell", "pwsh"})

# 通知载荷特征(与 notify.PlatformChannel._build_* 的 argv 形态一一对应):
# - windows: powershell -EncodedCommand <toast 脚本双 base64> —— -EncodedCommand 是 toast 专用
#   传递通道(port_owner 的端口探针走 -Command, 非通知用途, 不得误拦);
# - darwin: osascript -e 'display notification ...' —— 按脚本短语认;
# - linux: notify-send 没有非通知用途, 命中命令名即算。
NOTIFIER_PAYLOAD_FLAG = "-encodedcommand"
NOTIFIER_OSASCRIPT_PHRASE = "display notification"

# AUMID 键前缀: PlatformChannel("win32") 构造时会真写这个键
AUMID_KEY_PREFIX = "Software\\Classes\\AppUserModelId\\"


def is_notifier_cmd(cmd) -> bool:
    """argv 是否命中**通知载荷形态**(判「用来干什么」, 不是「谁」—— 动机见 tests/unit/conftest.py docstring 1.)

    与 `notify.PlatformChannel._build_windows/_build_darwin` 的 argv 形态一一对应;
    notify-send 没有非通知用途, 命中命令名即算。非 list/tuple(如 shell=True 的命令串)
    与旧守卫同口径: 不拦(真实执行后由 sidefx 台账按 POPEN 记账判定)。
    """
    if not isinstance(cmd, (list, tuple)) or not cmd:
        return False
    exe = os.path.basename(str(cmd[0])).lower().removesuffix(".exe")
    if exe not in NOTIFIER_EXECUTABLES:
        return False
    if exe == "notify-send":
        return True
    return any(str(a).lower() == NOTIFIER_PAYLOAD_FLAG or NOTIFIER_OSASCRIPT_PHRASE in str(a).lower() for a in cmd[1:])


def make_guard_run(get_real_run):
    """构造 `subprocess.run` 守卫: 拦通知载荷, 其余子进程原样交给真实 run。

    `get_real_run()` 动态取真实 run(而非闭包捕获), 以便测试 monkeypatch 宿主 conftest 的 `_real_run`
    仍能生效(见 tests/unit/test_notify.py::test_notify_guard_payload_matching)。
    """
    def _guard_run(cmd, *args, **kwargs):
        if is_notifier_cmd(cmd):
            raise FileNotFoundError(2, "测试期禁止真实系统通知(conftest 拦截)", cmd[0])
        return get_real_run()(cmd, *args, **kwargs)

    return _guard_run
