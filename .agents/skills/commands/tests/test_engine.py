"""引擎输出契约测试 —— RESULT 协议 / 无裸 rc / 全文透传 / 声明式静默 / 自证压缩 / 超时指名 /
分级视图(tier) / 族提示(family) / add 收录引导(计划 26-12-06-2359 第 1 批)。

被测对象是 commands 引擎本体(.agents/skills/commands/scripts/run.py), 测试贴着引擎放;
test.commands 收集面 = .commands + .agents/skills/commands, 改引擎必被收到(修复"闸门空转")。
不碰真实仓库状态: cmd_run 的 _shell 全部 monkeypatch, load_tree 只读真实包配置;
分级 / 族 / add 用例一律用**临时目录里的合成包树**(tmp_path), 不往真实 .commands/ 写一个字节。

输出形态(2026-09-30 定调): 默认**全文透传**, 引擎不做有损摘要、不打「略过 N 行」提示 ——
摘要 + 提示会逼调用方 show → 裸跑两步返工(会话后期每步都是带全量历史的整轮请求, token 税)。
省 token 走声明式: 任务标 silent_success → 成功只出结论行, 失败照旧全文。

## 测试计划
- test_conclusions_keep_conclusion_line          声明式静默: 结论行(N passed / TOTAL)必留, 噪音明细不上屏
- test_conclusions_fallback_when_no_conclusion   无结论形态 → 退回末 N 行, 不变盲
- test_conclusion_patterns_are_anchored          结论判据钉锚(行中 passed 不算)
- test_silent_success_flag_parsed_from_config    合成包配置解析 silent_success, 未声明者默认 False
- test_quiet_ok_flag_parsed_from_config          合成包配置解析 quiet_ok, 未声明者默认 False; 拼错键仍 STOP
- test_quiet_ok_success_hides_ok_keeps_passthrough  quiet_ok 成功不打 [ok] 行, 全文透传逐字不变
- test_quiet_ok_failure_keeps_fail_and_protocol  quiet_ok 失败 [FAIL] + 协议行 + 全文逐字保留
- test_quiet_ok_independent_of_silent_success    两个旗标互不牵连: silent_success 仍打一个 [ok], quiet_ok 不影响结论行
- test_quiet_ok_stream_success_hides_ok          stream 任务标 quiet_ok 成功也不打 [ok] (失败路径仍打 [FAIL])
- test_info_class_still_emits_ok_and_full_text    信息类(kb.active)仍打 [ok] 且全文可见
- test_stream_flag_parsed_from_config            合成包配置解析 stream, 其余任务默认不声明
- test_stream_mode_runs_attached                 stream 任务 stdio 直连(不捕获/不吃 timeout), 成功出 [ok]
- test_stream_mode_ctrlc_is_clean_stop           stream 任务 Ctrl-C → rc 0 + [stop] 行, 不裸 traceback
- test_silent_success_success_is_quiet           静默任务成功只出结论行; 「略过」提示不给
- test_silent_success_falls_back_at_cmd_run      静默任务输出形态变了 → cmd_run 层面退回末 N 行, 仍无提示
- test_run_success_passthrough_full              默认成功: 全文透传, 中段内容原样可见, 无「略过」提示
- test_run_failure_passthrough_full              失败: [FAIL] + 协议行转述一遍 + 全文, 中段异常行可见, 无提示
- test_run_failure_transcribes_protocol          失败路径: [FAIL] 行后转述协议行, 文本无裸 rc
- test_run_failure_without_protocol              失败且无协议行 → 原文透传, 不炸
- test_run_success_keeps_evidence                成功路径协议行(证据)存活
- test_run_selfcheck_compressed                  risky 自证 = 首条 + 条数, 不再全量打印
- test_run_timeout_names_command                 超时指名卡住的命令
- test_shell_kills_process_tree_on_timeout       超时杀**整棵进程树**(不 kill 直接子进程) + 上抛 TimeoutExpired
- test_utf8_self_stdio_reconfigures_text_layer   引擎自身 stdio 锁 UTF-8: cp936 文本层重配后中文按 UTF-8 出
- test_engine_self_stdio_utf8_in_pipes           管道 + 剥离 UTF-8 变量子进程: 引擎输出 strict UTF-8 解码必过
- test_extra_argv_passthrough                    含空格的路径原样到达脚本 argv(不 join→split 往返)
- test_extra_run_type_quoted_on_substitution     run 型 <args> 替换前统一加引号, 空格路径仍是完整一个
- test_tier_accepts_only_int_one_or_two          tier 取值: 整数 1/2 合法; 布尔(True/False)/字符串/其它数字/小数一律 STOP
- test_tier_inherits_from_own_pack_only          任务没写 tier 继承直接所在的包; 任务级覆盖包级; 子包不继承父包
- test_tier2_with_pin_stops                      二级 + pin 并存 STOP(任务级 / 继承自包两条路径); 一级带 pin 照常
- test_family_marker_only_accepts_true           family 只认 true(false/1/"true" STOP, 包级不认这个键); 不写即非族
- test_list_default_folds_tier2_per_pack         默认视图: 一级照常带「何时用」, 二级每包折成一行索引(子包索引行缩进 4), 页脚三项
- test_list_all_expands_tier2                    --all: 二级逐条展开(含子包里的二级), 与"没人标二级"时的平铺逐字相同
- test_list_pack_path_expands_tier2              给包路径(父包 / 子包): 该子树全展开, 子包里的二级照样逐条展开
- test_tier2_index_wraps_by_display_width        索引行按显示宽度 110 列折行(中文双宽; 边界 110 放行 / 111 折行), id 完整不截, 续行对齐
- test_family_hint_exact_stem_or_unique_in_pack  族提示: 三段 id 去掉末段恰是族命令才提示; 两段 id 只在所在包恰有一条族命令时提示; 混住包与 test.commands.xyz 不给
- test_add_defaults_to_tier2                     add 默认二级: 片段恒写 tier; dry-run 不落盘, --write 落盘后可加载; 收录五问固定打印
- test_add_rejects_tier1_when_over_limit         一级且「何时用」超过 80 字符直接拒(80 整放行; 二级不限长)
- test_add_rejects_tier2_with_pin                二级 + --pin 直接拒; --tier 1 + --pin 放行
- test_add_rejects_illegal_tier_before_writing   --tier 给 3 / 0 / true: 当场以退出码 2 退出, 目标文件一字未动(只剩 choices 这一层在拦)
- test_intake_questions_are_plan_text            收录五问恰好 5 条且逐字等于计划 §03 原文(字面量钉住, 不拿被测常量自证)
- test_host_flag_parsed_from_config_bool_only    任务级 host 只认布尔 true/false, 缺省 false; 写错类型/未知键仍 STOP
- test_host_hook_unmarked_task_zero_change       未标 host 的任务完全不碰转发链路, 本地执行逐字不变
- test_host_forward_submits_request_and_renders_output  host=true 转发: 请求字段齐、等待块 240s、完成输出原样上屏、不本地直跑(钉 _host_follow 不可用走等待块分支)
- test_host_forward_silent_success_keeps_conclusion_only  host 转发完成输出保持原命令结论行(silent_success 不重复不掺噪音; 钉 follow 不可用分支)
- test_host_marker_runs_locally_no_forward        带 COMMANDS_HOST_* 标记(daemon 作业内)本地执行, 不二次转发(防递归第一层)
- test_host_wait_config_and_detach               等待块默认 240s / AUTOQB_HOST_WAIT / --host-wait 优先; --detach 与 -- 边界
- test_host_daemon_unavailable_errors_without_fallback  daemon 不可用明确 [STOP]+指引, 绝不静默回退本地直跑
- test_host_forward_running_returns_single_line   等块到期未完回 running job=<id> + 明确「不是命令结果、如何取结论」指引行
- test_host_forward_failure_appends_log_tail      宿主作业失败 [FAIL] + 日志尾部 + 日志路径(无裸 rc)
- test_host_forward_outer_skips_usage_and_inner_records  外层转发不落 usage; 内层带宿主标记本地执行照旧落一条
- test_host_forward_missing_package_clear_error   host 包脚本缺失明确报错, 不建 token 文件不回退本地
- test_host_session_id_multi_harness           _host_session_id 多 harness 候选: DoubaoWork MCP_VM 优先, WorkBuddy CODEBUDDY 次之, 空值跳过, 全缺返回空串(与 host_session 同口径)
- test_host_token_file_read_generate_and_session_priority  token: 会话标识优先(host_session.ensure_token), 兜底 session.token 读/生成/复用
- test_host_cli_flags_via_main_forwarded         经 main 解析 task 前/后的 --detach / --host-wait 并透传进提交接缝
- test_host_submit_fallback_pipe_unavailable     不替换 _host_submit_request: 真实兜底接线指向不存在管道 -> STOP + pipe_unavailable
- test_host_forward_outer_failures_skip_usage    外层转发抛错/被拒 STOP 同样零 usage 流水
- test_host_bad_token_hint_points_to_session_ensure  bad_token 拒绝行提示会话登记 host.session -- ensure, 其它拒绝码不误报
- test_host_render_malformed_responses_stop      畸形响应 fail-closed: 拒绝/缺 ok/rc 非整数 -> STOP; status=done 缺 rc 仍成功
- test_host_session_ensure_failure_stops_no_token_file  ensure_token 返回空串/抛异常 -> STOP 且不生成 session.token
- test_host_wait_missing_value_stops             裸 --host-wait 缺秒数: _host_cli_flags 抛 ConfigError, 经 main 也 STOP 且含「缺少秒数」
- test_host_submit_fallback_rejects_wait_and_detach  host_client 缺省时 detach / 自定义等待块 -> wait_unsupported STOP
- test_host_token_file_read_error_and_link_fallback  token 文件读 OSError 上抛不轮换; link 竞争复用胜者/损坏替换/OSError 兜底同上
- test_sync_task_never_forwarded_by_engine           sync-bootstrap: cmd_run 对 sync 不再改道转发, daemon 不可用时仍走本地直跑
- test_embedded_skill_pack_list_show_run              内嵌 commands.toml: name 可异于目录名, list/show/run 均可用, <pack-dir> 展开到该 skill 目录
- test_embedded_only_tree_without_commands_dir_loads  空项目只拷带 commands.toml 的 skill、无 .commands/ 目录时也能加载
- test_embedded_pack_name_collision_stops             [pack].name 全树唯一: 内嵌之间 / 内嵌与 .commands 撞车均 STOP
- test_embedded_task_id_duplicate_stops               内嵌与 .commands 重复注册同一 task id -> STOP
- test_commands_pack_name_must_match_dir              .commands/ 下包名≠目录名仍 STOP
- test_default_view_tier1_count_within_cap             防回潮守阵: 真实包树默认视图一级 ≤ 40 条, 超一屏应先合并/降级
- test_tier1_when_within_engine_limit                  防回潮守阵: 一级「何时用」≤ 引擎 MAX_TIER1_WHEN(80), 二级不受此限
"""

import argparse
import io
import json
import os
import pytest
import subprocess
import sys
import unicodedata
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import _config as C  # noqa: E402
import run as engine  # noqa: E402

_REAL_LOAD = C.load_tree  # 真实加载器: 用例把 C.load_tree 换成"从临时目录加载"时靠它回原实现

# 合成宿主包脚本: 引擎的 host 转发接缝只认 <root>/.commands/host/scripts/<名>.py;
# 引擎自带测试不读宿主真实 host 包(单拷进空目录时它不存在), 用最小替身钉协议面。
_SYNTH_HOST_PROTOCOL = """\
import ctypes
import os
import sys

HOST_MARKER_PREFIX = "COMMANDS_HOST_"


class ProtocolError(RuntimeError):
    def __init__(self, code, message=""):
        super().__init__(message or code)
        self.code = code


class HostRequest:
    def __init__(self, token, cwd, task, args=(), caller_pid=0, caller_created=0, host_marker=None):
        self.token = token
        self.cwd = cwd
        self.task = task
        self.args = tuple(args)
        self.caller_pid = caller_pid
        self.caller_created = caller_created
        self.host_marker = dict(host_marker or {})

    def to_dict(self):
        return {
            "v": 1,
            "token": self.token,
            "cwd": self.cwd,
            "task": self.task,
            "args": list(self.args),
            "caller_pid": self.caller_pid,
            "caller_created": self.caller_created,
            "host_marker": dict(self.host_marker),
        }


def collect_host_markers():
    return {k: v for k, v in os.environ.items() if k.startswith(HOST_MARKER_PREFIX)}


def current_user_sid():
    if sys.platform != "win32":
        return "S-1-5-18"
    from ctypes import wintypes

    adv = ctypes.WinDLL("advapi32", use_last_error=True)
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.GetCurrentProcess.restype = wintypes.HANDLE
    k32.CloseHandle.argtypes = [wintypes.HANDLE]
    k32.CloseHandle.restype = wintypes.BOOL
    k32.LocalFree.argtypes = [ctypes.c_void_p]
    k32.LocalFree.restype = ctypes.c_void_p
    adv.OpenProcessToken.argtypes = [wintypes.HANDLE, wintypes.DWORD, ctypes.POINTER(wintypes.HANDLE)]
    adv.OpenProcessToken.restype = wintypes.BOOL
    adv.GetTokenInformation.argtypes = [
        wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(wintypes.DWORD),
    ]
    adv.GetTokenInformation.restype = wintypes.BOOL
    adv.ConvertSidToStringSidW.argtypes = [ctypes.c_void_p, ctypes.POINTER(wintypes.LPWSTR)]
    adv.ConvertSidToStringSidW.restype = wintypes.BOOL
    token = wintypes.HANDLE()
    if not adv.OpenProcessToken(k32.GetCurrentProcess(), 0x0008, ctypes.byref(token)):
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        size = wintypes.DWORD(0)
        adv.GetTokenInformation(token, 1, None, 0, ctypes.byref(size))
        buf = ctypes.create_string_buffer(size.value)
        if not adv.GetTokenInformation(token, 1, buf, size.value, ctypes.byref(size)):
            raise ctypes.WinError(ctypes.get_last_error())
        sid_ptr = ctypes.cast(buf, ctypes.POINTER(ctypes.c_void_p))[0]
        text = wintypes.LPWSTR()
        if not adv.ConvertSidToStringSidW(sid_ptr, ctypes.byref(text)):
            raise ctypes.WinError(ctypes.get_last_error())
        try:
            return text.value
        finally:
            k32.LocalFree(ctypes.cast(text, ctypes.c_void_p))
    finally:
        k32.CloseHandle(token)


def default_pipe_name(user=None):
    return r"\\\\.\\pipe\\commands-host-synth"


def pipe_roundtrip(pipe_name, request):
    code = "pipe_unavailable" if sys.platform == "win32" else "unsupported_os"
    raise ProtocolError(code, f"无法连接守护进程管道 {pipe_name}")
"""

_SYNTH_HOST_IDS = """\
import re
import secrets

_PAT = re.compile(r"^dh(?:-[0-9a-f]{4}){4}-[0-9a-f]{2}$")


def new_token():
    return "dh-" + "-".join(secrets.token_hex(2) for _ in range(4)) + "-" + secrets.token_hex(1)


def validate_token(raw):
    if not isinstance(raw, str) or not _PAT.match(raw.strip()):
        raise ValueError("invalid token")
    return raw.strip()
"""


def _write_synth_host(root: Path) -> None:
    scripts = root / ".commands" / "host" / "scripts"
    scripts.mkdir(parents=True, exist_ok=True)
    (scripts / "host_protocol.py").write_text(_SYNTH_HOST_PROTOCOL, encoding="utf-8")
    (scripts / "host_ids.py").write_text(_SYNTH_HOST_IDS, encoding="utf-8")


def _synth_tree_files() -> dict[str, str]:
    """引擎测试默认合成包树: 覆盖 silent_success / quiet_ok / stream / host / script 型 / <args> 占位。"""
    kb_tasks = (
        '\n[tasks."kb.check"]\nrun = ["echo gen_all.py --check", "echo second.py", "echo third.py"]\n'
        'when = "检查"\nquiet_ok = true\ntimeout = 300\n'
        '\n[tasks."kb.active"]\nrun = ["echo active"]\nwhen = "活跃"\n'
        '\n[tasks."kb.nav"]\nrun = ["python nav_server.py"]\nwhen = "导航"\nstream = true\n'
        '\n[tasks."kb.links"]\nrun = ["python check_doc_links.py"]\nwhen = "链接"\ntimeout = 180\n'
    )
    test_tasks = (
        '\n[tasks."test.full"]\nrun = ["pytest tests -q"]\nwhen = "全量"\n'
        'silent_success = true\nhost = true\ntimeout = 1800\n'
        '\n[tasks."test.commands"]\nrun = ["pytest .commands -q"]\nwhen = "命令包"\n'
        'silent_success = true\nhost = true\n'
        '\n[tasks."test.one"]\nrun = ["pytest <args>"]\nwhen = "单测"\nhost = true\n'
    )
    mcf_tasks = (
        '\n[tasks."my-commit-flow.sync"]\nscript = "sync.py"\nwhen = "同步"\n'
        '\n[tasks."my-commit-flow.verify-ref"]\nscript = "verify_ref.py"\ntier = 2\nwhen = "核对 ref"\n'
    )
    dev_tasks = '\n[tasks."dev.fmt"]\nrun = ["yapf -i <args>"]\nwhen = "格式化"\ntimeout = 60\n'
    return {
        "kb/config.toml": _cfg("kb", tasks=kb_tasks),
        "test/config.toml": _cfg("test", tasks=test_tasks),
        "my-commit-flow/config.toml": _cfg("my-commit-flow", tasks=mcf_tasks),
        "dev/config.toml": _cfg("dev", tasks=dev_tasks),
    }


@pytest.fixture(autouse=True)
def _synth_default_tree(tmp_path, monkeypatch):
    """所有引擎用例默认吃合成包树(不读宿主 .commands/): 任务名沿用 kb.*/test.*/my-commit-flow.*/dev.fmt,
    旗标与超时按用例需要搭在合成配置里; 宿主转发脚本用最小替身。"""
    root = tmp_path / "synth-repo"
    tree = _tree_at(root, _synth_tree_files())
    _write_synth_host(root)
    scripts = root / ".commands" / "my-commit-flow" / "scripts"
    scripts.mkdir(parents=True, exist_ok=True)
    (scripts / "sync.py").write_text("print('sync')\n", encoding="utf-8")
    (scripts / "verify_ref.py").write_text("print('verify')\n", encoding="utf-8")
    monkeypatch.setattr(C, "load_tree", lambda root=None: tree if root is None else _REAL_LOAD(root))
    monkeypatch.setattr(C, "find_root", lambda: tree.root)
    return tree


@pytest.fixture(autouse=True)
def _isolate_host_module_loading():
    """隔离 _host_load_module 对 sys.modules/sys.path 的全局写入: 同进程再跑 .commands/host 测试时
    不留下同名模块(否则 host_client._sibling_module 会拿到本文件加载的那份, 异常类身份对不上)。"""
    saved_modules = dict(sys.modules)
    saved_path = list(sys.path)
    yield
    engine._HOST_MODULE_CACHE.clear()
    for name in list(sys.modules):
        if name not in saved_modules:
            sys.modules.pop(name, None)
    sys.modules.update(saved_modules)
    sys.path[:] = saved_path


def _shell_returning(ok: bool, out: str):
    return lambda *a, **k: (ok, out)


def test_conclusions_keep_conclusion_line():
    """声明式静默只留结论行: pytest 警告明细 / 覆盖率表打在结论行前后, 都不上屏。"""
    lines = [f"coverage row {i:02d}" for i in range(20)]
    lines[2] = "1818 passed, 3 skipped, 6 warnings in 20.09s"  # 结论在 coverage 表之前
    lines[-1] = "src\\auto_qb\\webui\\views.py  305  6  130  3  97%"  # 末行是表尾噪音
    lines[6] = "TOTAL 12504 914 4204 388 91%"
    picked = engine._conclusions("\n".join(lines))
    text = "\n".join(picked)
    assert "1818 passed" in text  # 结论行必留
    assert "TOTAL 12504" in text
    assert "views.py" not in text  # 噪音明细不上屏


def test_conclusions_fallback_when_no_conclusion():
    """无结论形态 → 退回末 N 行, 不让输出彻底变盲。"""
    lines = [f"plain line {i}" for i in range(10)]
    picked = engine._conclusions("\n".join(lines))
    assert picked == [f"plain line {i}" for i in range(7, 10)]


def test_conclusion_patterns_are_anchored():
    """结论判据钉锚: 表格中段含 'passed' 字样的行不算结论, 免得静默输出被撑爆。"""
    lines = [f"noise {i:02d}" for i in range(30)]
    lines[10] = "  it passed the sanity check of module x"  # 行中 passed, 非结论形态
    picked = engine._conclusions("\n".join(lines))
    assert "it passed the sanity check" not in "\n".join(picked)


def test_silent_success_flag_parsed_from_config(tmp_path):
    """silent_success 从合成包配置解析; 未声明者默认 False(信息类成功全文透传, 靠声明而非引擎摘要省 token)。"""
    tree = _tree_at(
        tmp_path, {
            "demo/config.toml":
                _cfg(
                    "demo",
                    tasks=(
                        _task("demo.quiet", "silent_success = true") + _task("demo.quiet2", "silent_success = true") +
                        _task("demo.info")
                    ),
                )
        }
    )
    assert tree.tasks["demo.quiet"].silent_success is True
    assert tree.tasks["demo.quiet2"].silent_success is True
    assert tree.tasks["demo.info"].silent_success is False


def test_quiet_ok_flag_parsed_from_config(tmp_path):
    """quiet_ok 从配置解析(只压引擎 [ok] 行); 未声明者默认 False; 拼错键仍 fail-closed STOP。"""
    tree = _tree_at(
        tmp_path, {
            "demo/config.toml":
                _cfg(
                    "demo",
                    tasks=(
                        _task("demo.q", "quiet_ok = true") + _task("demo.info") +
                        _task("demo.other", "silent_success = true")
                    ),
                )
        }
    )
    assert tree.tasks["demo.q"].quiet_ok is True
    assert tree.tasks["demo.info"].quiet_ok is False
    assert tree.tasks["demo.other"].quiet_ok is False
    typo = lambda: _tree_at(
        tmp_path / "typo", {"demo/config.toml": _cfg("demo", tasks=_task("demo.q", "quiet_okz = true"))}
    )
    assert "未知键" in _stop(typo)


def test_quiet_ok_success_hides_ok_keeps_passthrough(monkeypatch, capsys):
    """quiet_ok 成功: 引擎逐条 [ok] 全部不打; 子进程正文全文透传, 一个字不改。"""
    out = "\n".join(f"chain line {i:02d}" for i in range(20))
    monkeypatch.setattr(engine, "_shell", _shell_returning(True, out))
    rc = engine.cmd_run(argparse.Namespace(task="kb.check", extra=[]))
    captured = capsys.readouterr().out
    assert rc == 0
    assert "[ok] kb.check" not in captured
    assert "chain line 00" in captured and "chain line 19" in captured  # 全文仍在
    assert "chain line 10" in captured  # 中段不被截
    assert "略过" not in captured


def test_quiet_ok_failure_keeps_fail_and_protocol(monkeypatch, capsys):
    """quiet_ok 失败: [FAIL] + 协议行转述 + 全文逐字保留 —— 静默只作用于成功路径。"""
    out = "\n".join([
        "chain line 00",
        "  [STOP] 中段的具体原因",
        "RESULT: FAIL 链上一条红了",
        "NEXT: 处理后重跑",
    ])
    monkeypatch.setattr(engine, "_shell", _shell_returning(False, out))
    rc = engine.cmd_run(argparse.Namespace(task="kb.check", extra=[]))
    captured = capsys.readouterr().out
    assert rc == engine.FAILED
    assert "[FAIL] kb.check" in captured
    assert "chain line 00" in captured and "[STOP] 中段的具体原因" in captured
    assert captured.count("RESULT: FAIL 链上一条红了") == 1
    assert captured.count("NEXT: 处理后重跑") == 1
    assert "[ok] kb.check" not in captured


def test_quiet_ok_independent_of_silent_success(monkeypatch, capsys):
    """两个旗标互不牵连: silent_success 任务仍打自己的一个 [ok]; 给 quiet_ok 任务塞 pytest 形态输出也不改正文。"""
    out = "\n".join(
        [
            "=" * 40, "1818 passed, 3 skipped in 20.17s", "TOTAL 12512 914 4204 388 91%",
            *(f"cov row {i}" for i in range(30))
        ]
    )
    monkeypatch.setattr(engine, "_shell", _shell_returning(True, out))
    # test.full 已标 host = true: 本用例验证的是内层(daemon 作业内)本地执行口径, 直接认定在作业内
    monkeypatch.setattr(engine, "_host_in_job", lambda *a, **k: True)
    assert engine.cmd_run(argparse.Namespace(task="test.full", extra=[])) == 0
    captured = capsys.readouterr().out
    assert "[ok] test.full" in captured  # 不许顺手把 silent_success 的 [ok] 也藏了
    assert "cov row" not in captured  # silent_success 的结论行收口照旧


def test_quiet_ok_stream_success_hides_ok(monkeypatch, capsys):
    """stream 分支的 [ok] 同样受 quiet_ok 控制; [FAIL] 分支不受影响。"""
    tree = C.load_tree()
    tree.tasks["kb.nav"].quiet_ok = True
    monkeypatch.setattr(C, "load_tree", lambda: tree)

    class _Proc:
        returncode = 0

    monkeypatch.setattr(engine.subprocess, "run", lambda cmd, **kwargs: _Proc())
    rc = engine.cmd_run(argparse.Namespace(task="kb.nav", extra=[]))
    captured = capsys.readouterr().out
    assert rc == 0
    assert "[ok] kb.nav" not in captured

    tree.tasks["kb.nav"].quiet_ok = False
    monkeypatch.setattr(engine.subprocess, "run", lambda cmd, **kwargs: _Proc())
    assert engine.cmd_run(argparse.Namespace(task="kb.nav", extra=[])) == 0
    assert "[ok] kb.nav" in capsys.readouterr().out


def test_info_class_still_emits_ok_and_full_text(monkeypatch, capsys):
    """信息类(kb.active)没声明 quiet_ok: [ok] 行与全文照旧, 不许被多命令任务的新旗标误伤。"""
    out = "\n".join(f"info line {i:02d}" for i in range(10))
    monkeypatch.setattr(engine, "_shell", _shell_returning(True, out))
    rc = engine.cmd_run(argparse.Namespace(task="kb.active", extra=[]))
    captured = capsys.readouterr().out
    assert rc == 0
    assert "[ok] kb.active" in captured
    assert "info line 00" in captured and "info line 09" in captured


def test_stream_flag_parsed_from_config(tmp_path):
    """stream 从配置解析(前台长跑); 其余任务默认不声明。"""
    tree = _tree_at(
        tmp_path,
        {"demo/config.toml": _cfg(
            "demo",
            tasks=_task("demo.stream", "stream = true") + _task("demo.plain"),
        )}
    )
    assert tree.tasks["demo.stream"].stream is True
    assert tree.tasks["demo.plain"].stream is False


def test_stream_mode_runs_attached(monkeypatch, capsys):
    """stream 任务直连执行: 不捕获输出(实时可见)、不吃 timeout(常驻服务没有"跑完")。"""
    recorded = {}

    class _Proc:
        returncode = 0

    def _fake_run(cmd, **kwargs):
        recorded["cmd"] = cmd
        recorded.update(kwargs)
        return _Proc()

    monkeypatch.setattr(engine.subprocess, "run", _fake_run)
    rc = engine.cmd_run(argparse.Namespace(task="kb.nav", extra=[]))
    captured = capsys.readouterr().out
    assert rc == 0
    assert "capture_output" not in recorded or recorded["capture_output"] is False
    assert "timeout" not in recorded  # timeout 不适用 —— 常驻服务不能被引擎按秒杀掉
    assert "[ok] kb.nav" in captured


def test_stream_mode_ctrlc_is_clean_stop(monkeypatch, capsys):
    """stream 任务 Ctrl-C: 引擎层捕获 KeyboardInterrupt → rc 0 + [stop] 行, 不给调用方裸 traceback。"""
    def _fake_run(cmd, **kwargs):
        raise KeyboardInterrupt()

    monkeypatch.setattr(engine.subprocess, "run", _fake_run)
    rc = engine.cmd_run(argparse.Namespace(task="kb.nav", extra=[]))
    captured = capsys.readouterr().out
    assert rc == 0
    assert "[stop] kb.nav" in captured


def test_silent_success_success_is_quiet(monkeypatch, capsys):
    out = "\n".join(
        [
            "=" * 40, "1818 passed, 3 skipped in 20.17s", "TOTAL 12512 914 4204 388 91%",
            *(f"cov row {i}" for i in range(30))
        ]
    )
    monkeypatch.setattr(engine, "_shell", _shell_returning(True, out))
    # test.full 已标 host = true: 该用例验证内层本地执行的 silent_success 口径
    monkeypatch.setattr(engine, "_host_in_job", lambda *a, **k: True)
    rc = engine.cmd_run(argparse.Namespace(task="test.full", extra=[]))
    captured = capsys.readouterr().out
    assert rc == 0
    assert "[ok] test.full" in captured
    assert "1818 passed" in captured and "TOTAL 12512" in captured  # 结论行在
    assert "略过" not in captured  # 「略过」提示任何形态都不给
    assert "cov row" not in captured  # 明细不上屏


def test_silent_success_falls_back_at_cmd_run(monkeypatch, capsys):
    """旗标任务输出形态变了(一条结论都没有) → 退回末 N 行, 不变盲; 提示仍不打。"""
    out = "\n".join(f"plain line {i}" for i in range(10))
    monkeypatch.setattr(engine, "_shell", _shell_returning(True, out))
    monkeypatch.setattr(engine, "_host_in_job", lambda *a, **k: True)  # 内层本地执行口径(同 test.full 已标 host)
    rc = engine.cmd_run(argparse.Namespace(task="test.full", extra=[]))
    captured = capsys.readouterr().out
    assert rc == 0
    assert "plain line 9" in captured  # 末 N 行兜底
    assert "plain line 0" not in captured
    assert "略过" not in captured


def test_run_success_passthrough_full(monkeypatch, capsys):
    """默认(未声明静默)成功 = 全文透传: 首尾与中段全部可见, 无「略过」提示 —— 修两步返工的 token 税。"""
    out = "\n".join(f"slice {i}" for i in range(30))
    monkeypatch.setattr(engine, "_shell", _shell_returning(True, out))
    rc = engine.cmd_run(argparse.Namespace(task="kb.links", extra=[]))
    captured = capsys.readouterr().out
    assert rc == 0
    assert "slice 0" in captured and "slice 29" in captured  # 首尾都在
    assert "slice 15" in captured  # 中段不被截
    assert "略过" not in captured


def test_run_failure_passthrough_full(monkeypatch, capsys):
    """失败 = 协议行转述一遍 + 全文透传: 中段的异常内容必须可见, 失败不该再逼一次重跑。"""
    lines = [f"noise {i:02d}" for i in range(40)]
    lines[10] = "  [STOP] 中段的具体原因"
    lines += ["RESULT: FAIL 预检未过", "NEXT: 处理后重跑"]
    monkeypatch.setattr(engine, "_shell", _shell_returning(False, "\n".join(lines)))
    rc = engine.cmd_run(argparse.Namespace(task="kb.links", extra=[]))
    captured = capsys.readouterr().out
    assert rc == engine.FAILED
    assert "[FAIL] kb.links" in captured
    assert "[STOP] 中段的具体原因" in captured  # 中段异常行不被截
    assert captured.count("RESULT: FAIL 预检未过") == 1  # 转述一遍, 正文里已剥掉
    assert captured.count("NEXT: 处理后重跑") == 1
    assert "略过" not in captured


def test_run_failure_transcribes_protocol(monkeypatch, capsys):
    out = "\n".join(
        [
            "预检结果:",
            "  [STOP] 落后主线: 落后 3 个提交 —— 先合并远端, 再收尾回写、后提交",
            "RESULT: FAIL 落后远端 3 个提交, 未提交",
            "WHY: 收尾回写必须落在合并后的新基线上",
            "NEXT: git fetch gitee develop && git merge --ff-only FETCH_HEAD",
        ]
    )
    monkeypatch.setattr(engine, "_shell", _shell_returning(False, out))
    rc = engine.cmd_run(argparse.Namespace(task="kb.links", extra=[]))
    captured = capsys.readouterr().out
    assert rc == engine.FAILED
    assert "[FAIL] kb.links" in captured
    assert "RESULT: FAIL 落后远端 3 个提交" in captured
    assert "WHY: 收尾回写" in captured
    assert "NEXT: git fetch gitee develop" in captured
    assert "rc" not in captured  # 文本通道无裸 rc —— 别给调用方留"去查码表"的钩子


def test_run_failure_without_protocol(monkeypatch, capsys):
    monkeypatch.setattr(engine, "_shell", _shell_returning(False, "Traceback …\nValueError: boom"))
    rc = engine.cmd_run(argparse.Namespace(task="kb.links", extra=[]))
    captured = capsys.readouterr().out
    assert rc == engine.FAILED
    assert "[FAIL] kb.links" in captured  # [FAIL] 行照旧
    assert "ValueError: boom" in captured  # 原文透传, 不炸


def test_run_success_keeps_evidence(monkeypatch, capsys):
    out = "推送完成\nEVIDENCE: remote=abc local=abc\nRESULT: OK 已推送, 远端一致"
    monkeypatch.setattr(engine, "_shell", _shell_returning(True, out))
    rc = engine.cmd_run(argparse.Namespace(task="kb.links", extra=[]))
    captured = capsys.readouterr().out
    assert rc == 0
    assert "RESULT: OK 已推送, 远端一致" in captured
    assert "EVIDENCE: remote=abc local=abc" in captured


def test_run_selfcheck_compressed(monkeypatch, capsys):
    tree = C.load_tree()
    task = tree.tasks["kb.check"]  # 借**多命令** task 冒充 risky(进程内改动, 不落盘)
    task.risky = True
    monkeypatch.setattr(C, "load_tree", lambda: tree)  # cmd_run 内部还会 load 一次 —— 必须让它拿到同一份
    monkeypatch.setattr(engine, "_shell", _shell_returning(True, ""))
    rc = engine.cmd_run(argparse.Namespace(task="kb.check", extra=[]))
    captured = capsys.readouterr().out
    assert rc == 0
    assert "[自证] kb.check 将要执行:" in captured
    n = len(C.task_commands(task, tree.root, []))
    assert n > 1  # 这条用例专测「多命令压缩」—— 单命令 task 根本不出压缩行(2026-10-03 kb.index 收成一条后换 kb.check)
    assert f"…(共 {n} 条, 全量: show kb.check)" in captured
    assert captured.count("gen_all.py") == 1  # 只打首条, 其余不再全量展开


def test_run_timeout_names_command(monkeypatch, capsys):
    def _timeout_shell(*a, **k):
        raise subprocess.TimeoutExpired(cmd="pytest", timeout=300)

    monkeypatch.setattr(engine, "_shell", _timeout_shell)
    rc = engine.cmd_run(argparse.Namespace(task="kb.links", extra=[]))
    captured = capsys.readouterr().out
    assert rc == engine.FAILED
    assert "超时(180s)" in captured
    assert "check_doc_links" in captured  # 指名卡住的命令


def test_shell_kills_process_tree_on_timeout(monkeypatch):
    """超时必须杀**整棵进程树**, 且照旧上抛 TimeoutExpired。

    根因(2026-10-08 实报): `shell=True` 下直接子进程是 cmd.exe, 真正干活的工具是孙子; 旧实现走
    `subprocess.run(timeout=)` 只 kill 直接子进程 ⇒ 工具(yapf)被留成**孤儿**, 继续 100% CPU 烧着、
    还占着管道读端。守阵: 超时路径必须走 `_kill_tree(pid)`, 且**不得**只 `kill()` 直接子进程。
    """
    killed: list = []

    class _FakeProc:
        pid = 4242

        def communicate(self, timeout=None):
            raise subprocess.TimeoutExpired(cmd="yapf", timeout=timeout)

        def kill(self):  # 只杀直接子进程 = 正是要禁掉的旧行为
            raise AssertionError("不得只 kill 直接子进程 —— shell=True 下那是 cmd.exe, 孙子会成孤儿")

    monkeypatch.setattr(engine.subprocess, "Popen", lambda *a, **k: _FakeProc())
    monkeypatch.setattr(engine, "_kill_tree", lambda pid: killed.append(pid))
    try:
        engine._shell("yapf -i x.py", 1)
    except subprocess.TimeoutExpired:
        pass
    else:
        raise AssertionError("超时必须上抛 TimeoutExpired(cmd_run 靠它打「超时指名卡住的命令」)")
    assert killed == [4242], f"超时必须杀整棵进程树(且带真实 pid): {killed}"


def test_extra_argv_passthrough():
    # P2 契约: 含空格的路径必须原样到达脚本 argv —— 旧链路 join→split 会把它拆成两半
    tree = C.load_tree()
    task = tree.tasks["my-commit-flow.verify-ref"]
    cmds = C.task_commands(task, tree.root, ["R:/Temp/x y/a b.py"])
    assert '"R:/Temp/x y/a b.py"' in cmds[0]


def test_extra_run_type_quoted_on_substitution():
    # run 型(<args> 占位符): 文本替换前对每个元素统一加引号, 空格路径进命令串仍是完整一个
    tree = C.load_tree()
    task = tree.tasks["dev.fmt"]
    cmds = C.task_commands(task, tree.root, ["R:/Temp/x y/a b.py"])
    assert 'yapf -i "R:/Temp/x y/a b.py"' in cmds[0]


def test_utf8_self_stdio_reconfigures_text_layer():
    """助手单测: cp936 文本层被重配成 UTF-8 —— 与系统码页无关, 全平台确定。"""
    buf = io.BytesIO()
    stream = io.TextIOWrapper(buf, encoding="cp936")
    engine._utf8_self_stdio(stream)
    stream.write("何时用")
    stream.flush()
    assert buf.getvalue() == "何时用".encode("utf-8")


def test_engine_self_stdio_utf8_in_pipes():
    """管道 + 剥离全局 UTF-8 变量: 引擎自己的输出必须仍是 UTF-8(部分终端乱码的端到端回归)。

    真控制台走 WriteConsoleW 永不乱; 乱的是 stdout 被管道接住且进程没开 UTF-8 模式的
    场景(mintty / AI 工具捕获 / CI 日志) —— 剥变量就是在模拟它。strict 解码: 引擎若仍
    按本地码页出, 这里当场 UnicodeDecodeError, 静默乱码变硬失败。系统码页本就是 UTF-8
    的机器上本测试失去分辨力(不假红, 与 _local_codepage 的口径一致)。
    """
    env = {
        k: v
        for k, v in os.environ.items() if k not in ("PYTHONUTF8", "PYTHONIOENCODING", "PYTHONLEGACYWINDOWSSTDIO")
    }
    proc = subprocess.run(
        [sys.executable, str(Path(engine.__file__)), "show", "no-such.task"],
        capture_output=True,
        env=env,
        timeout=60,
        cwd=str(C.find_root()),
    )
    assert proc.returncode == 1
    text = proc.stderr.decode("utf-8")  # strict —— 引擎仍按 GBK 出的话这里当场炸
    assert "没有这个 task" in text


# ---------------------------------------------------------------- 分级(tier) / 族命令(family) / 收录引导(add)

FOOTER = "聚焦某包: list <包>   ·   展开二级: list --all   ·   看单条: show <id>"
_TIER2_IDS = ("demo.alpha", "demo.beta", "demo.gamma")
_ADD = ["add", "--id", "demo.new", "--pack", "demo", "--script", "noop.py", "--when", "新命令的何时用"]


def _tree_at(root: Path, files: dict[str, str]) -> C.Tree:
    """在 root 下搭一棵合成包树并加载 —— 不碰真实 .commands/。files = {相对 .commands/ 的路径: TOML}。"""
    for rel, text in files.items():
        path = root / ".commands" / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    return _REAL_LOAD(root)


def _cfg(name: str, tasks: str = "", pack: str = "") -> str:
    """最小合法的包配置: `pack` 追加进 [pack] 段, `tasks` 是若干 [tasks.*] 块。"""
    return f'[pack]\nname = "{name}"\nconfirmed = true\n{pack}\n{tasks}'


def _task(tid: str, extra: str = "") -> str:
    """一条吃参数的 run 型命令(只用于加载与渲染, 从不执行); `extra` 是 tier / pin / family 这类附加键。"""
    return f'\n[tasks."{tid}"]\nrun = ["echo <args>"]\nwhen = "{tid} 的何时用"\n{extra}\n'


def _demo_tasks(tag: str = "tier = 2") -> str:
    """一级一条(带 pin) + 二级三条; `tag` 传空串 = 谁都不标二级(展开视图的对照样本)。"""
    return _task("demo.top", "pin = true") + "".join(_task(tid, tag) for tid in _TIER2_IDS)


def _two_level_files(tag: str = "tier = 2") -> dict[str, str]:
    """两级包树: 顶级包 top(一级 top.a + 二级 top.b)带子包 sub(一级 sub.x + 二级 sub.y), 另有顶级包 zeta(按包名排在 top 之后)。
    真实包树里就有 my-commit-flow/ship 这种子包, 渲染用例不能只测单层。`tag` 传空串 = 对照样本(谁都不标二级)。"""
    top = '[pack]\nname = "top"\nconfirmed = true\n\n[packs.sub]\nenabled = true\n'
    return {
        "top/config.toml": top + _task("top.a") + _task("top.b", tag),
        "top/sub/config.toml": _cfg("sub", tasks=_task("sub.x") + _task("sub.y", tag)),
        "zeta/config.toml": _cfg("zeta", tasks=_task("zeta.z")),
    }


def _cols(text: str) -> int:
    """显示宽度(测试侧独立口径): 东亚宽字符占两列, 其余一列。"""
    return sum(2 if unicodedata.east_asian_width(ch) in "WF" else 1 for ch in text)


def _stop(fn) -> str:
    """断言 fn 以 [STOP] 文案停手(ConfigError)并返回文案; 没停手 = 按默认值放行, 当场失败。"""
    try:
        fn()
    except C.ConfigError as exc:
        text = str(exc)
        assert text.startswith("[STOP]"), text
        return text
    raise AssertionError("必须停手(ConfigError + [STOP]), 却放行了")


def _pick_stop(tree: C.Tree, name: str) -> str:
    """_pick 的停手形态是 SystemExit(文案在 args[0], 即停手行); 找到了就是用例搭错, 当场失败。"""
    try:
        engine._pick(tree, name)
    except SystemExit as exc:
        return str(exc.args[0])
    raise AssertionError(f"{name} 不该被找到")


def _wire_add(monkeypatch, tmp_path: Path) -> Path:
    """让 add 走临时包树: 引擎的加载面(C.load_tree)接到 tmp_path, 包里放一个真实存在的脚本(--write 后自证要用);
    main() 对本进程 stdio 的重配关掉(那是它自己的用例管的事)。返回包配置路径, 供用例断言落盘与否。"""
    cfg = tmp_path / ".commands" / "demo" / "config.toml"
    _tree_at(tmp_path, {"demo/config.toml": _cfg("demo", tasks=_task("demo.top"))})
    scripts = tmp_path / ".commands" / "demo" / "scripts"
    scripts.mkdir(parents=True, exist_ok=True)
    (scripts / "noop.py").write_text("print('noop')\n", encoding="utf-8")
    monkeypatch.setattr(C, "load_tree", lambda: _REAL_LOAD(tmp_path))
    monkeypatch.setattr(engine, "_utf8_self_stdio", lambda *a, **k: None)
    return cfg


def test_tier_accepts_only_int_one_or_two(tmp_path):
    """tier 只认整数 1 / 2。布尔必须单独拦(bool 是 int 的子类, True == 1); 字符串、其它数字、小数同理 ——
    任务级与包级同一判据, 非法值一律 STOP, 不按默认值放行。"""
    def tree_at(label: str, task_extra: str = "", pack_extra: str = "") -> C.Tree:
        files = {"demo/config.toml": _cfg("demo", tasks=_task("demo.probe", task_extra), pack=pack_extra)}
        return _tree_at(tmp_path / label, files)

    for ok in ("1", "2"):
        assert tree_at(f"ok-{ok}", f"tier = {ok}").tasks["demo.probe"].tier == int(ok)
        assert tree_at(f"pack-ok-{ok}", pack_extra=f"tier = {ok}").tasks["demo.probe"].tier == int(ok)
    for i, bad in enumerate(("true", "false", '"2"', '"1"', "3", "0", "-1", "1.0", "2.5")):
        assert "tier 非法" in _stop(lambda: tree_at(f"bad-{i}", f"tier = {bad}"))
        assert "tier 非法" in _stop(lambda: tree_at(f"pack-bad-{i}", pack_extra=f"tier = {bad}"))


def test_tier_inherits_from_own_pack_only(tmp_path):
    """任务没写 tier → 继承**直接所在的包**; 任务级覆盖包级; 子包不继承父包(各看各的 [pack].tier)。"""
    top = '[pack]\nname = "top"\nconfirmed = true\ntier = 2\n\n[packs.sub]\nenabled = true\n'
    tree = _tree_at(
        tmp_path,
        {
            "top/config.toml": top + _task("top.inherit") + _task("top.override", "tier = 1"),
            "top/sub/config.toml": _cfg("sub", tasks=_task("sub.own")),
            "plain/config.toml": _cfg("plain", tasks=_task("plain.x")),
        },
    )
    assert tree.tasks["top.inherit"].tier == 2  # 没写 → 所在包是二级
    assert tree.tasks["top.override"].tier == 1  # 任务级覆盖包级
    assert tree.tasks["sub.own"].tier == 1  # 子包不继承父包的二级
    assert tree.tasks["plain.x"].tier == 1  # 都没写 → 默认一级


def test_tier2_with_pin_stops(tmp_path):
    """二级 + pin 并存 → STOP(不静默降级): 任务级二级、从包继承的二级两条路径都拦; 一级带 pin 照常。"""
    def tree_at(label: str, pack: str, task_extra: str) -> C.Tree:
        files = {"demo/config.toml": _cfg("demo", tasks=_task("demo.p", task_extra), pack=pack)}
        return _tree_at(tmp_path / label, files)

    msg = _stop(lambda: tree_at("task-level", "", "tier = 2\npin = true"))
    assert "tasks.demo.p" in msg and "tier = 2" in msg and "pin" in msg
    msg = _stop(lambda: tree_at("inherited", "tier = 2", "pin = true"))
    assert "tasks.demo.p" in msg and "继承自所在包" in msg  # 指出层级来自包, 修的人才知道去哪改
    task = tree_at("tier1", "tier = 2", "tier = 1\npin = true").tasks["demo.p"]
    assert task.pin is True and task.tier == 1
    assert tree_at("plain", "", "pin = true").tasks["demo.p"].pin is True


def test_family_marker_only_accepts_true(tmp_path):
    """family 是任务级标记键, 只认 true: 不写即非族命令; false / 1 / "true" 一律 STOP("false" 经 bool() 会变成
    True, 静默按族处理比报错坏得多); 写进 [pack] 是未知键, 同样 STOP。"""
    def tree_at(label: str, task_extra: str = "", pack_extra: str = "") -> C.Tree:
        files = {"demo/config.toml": _cfg("demo", tasks=_task("demo.f", task_extra), pack=pack_extra)}
        return _tree_at(tmp_path / label, files)

    assert tree_at("on", "family = true").tasks["demo.f"].family is True
    assert tree_at("off").tasks["demo.f"].family is False
    for i, bad in enumerate(("false", "1", "0", '"true"', '"false"')):
        assert "family 非法" in _stop(lambda: tree_at(f"bad-{i}", f"family = {bad}"))
    assert "未知键" in _stop(lambda: tree_at("pack-level", pack_extra="family = true"))


def _task_prefix(indent: int, tid: str) -> str:
    """未 pin 的 task 在视图里的行首: `indent` 级缩进 + 两格 pin 占位 + id。
    全树视图: 顶级包的任务 indent = 2, 子包的任务 indent = 4; 聚焦视图(给包路径)整体减 2。"""
    return " " * indent + "  " + tid


def _index_lines(lines: list[str]) -> list[str]:
    """视图里的索引行(「二级 N 条: …」), 原样带缩进返回。"""
    return [ln for ln in lines if ln.lstrip().startswith("二级 ")]


def _find(lines: list[str], prefix: str) -> int:
    """第一行以 `prefix` 开头的行号(包标题行带补齐空格, 只能按前缀找); 找不到让 StopIteration 当场炸。"""
    return next(i for i, ln in enumerate(lines) if ln.startswith(prefix))


def test_list_default_folds_tier2_per_pack(tmp_path):
    """默认视图: 一级照常(带「何时用」与 * 记号), 二级每包折成一行「二级 N 条: id …」; 页脚多出展开指引。
    带子包的包树同样成立: 子包索引行跟着子包缩进(4 格), 排在子包标题之后、只收子包自己的二级。"""
    out = engine.T.render(_tree_at(tmp_path, {"demo/config.toml": _cfg("demo", tasks=_demo_tasks())}))
    lines = out.splitlines()
    assert lines[-1] == FOOTER
    assert any(ln.startswith("  * demo.top") and ln.endswith("demo.top 的何时用") for ln in lines)
    assert _index_lines(lines) == ["  二级 3 条: demo.alpha demo.beta demo.gamma"]
    assert not any(ln.startswith(_task_prefix(2, tid)) for tid in _TIER2_IDS for ln in lines)  # 二级不逐条展开
    assert out.count("的何时用") == 1  # 二级的「何时用」不上屏(细节 show 看)

    lines = engine.T.render(_tree_at(tmp_path / "two-level", _two_level_files())).splitlines()
    assert lines[-1] == FOOTER
    assert _index_lines(lines) == ["  二级 1 条: top.b", "    二级 1 条: sub.y"]  # 子包索引行缩进 4
    top_index, sub_head, sub_index = (_find(lines, p) for p in ("  二级 1 条: top.b", "  sub/", "    二级 1 条: sub.y"))
    assert top_index < sub_head < sub_index  # 本包命令(含索引)在前, 子包连带它的子树随后
    assert lines[sub_head + 1].startswith(_task_prefix(4, "sub.x"))  # 子包的一级照常, 缩进 4
    assert not any(ln.startswith(_task_prefix(2, "top.b")) or ln.startswith(_task_prefix(4, "sub.y")) for ln in lines)
    top_view = lines[_find(lines, "top/"):_find(lines, "zeta/")]
    assert sum(ln.endswith("的何时用") for ln in top_view) == 2  # top 子树里只有 top.a 与 sub.x 带「何时用」


def test_list_all_expands_tier2(tmp_path):
    """--all: 二级逐条展开成平铺的样子 —— 与「没人标二级」时的渲染逐字相同(展开 = 原来的平铺);
    展开开关要一路传进子包: 子包里的二级同样逐条展开, 不留索引行。"""
    tree = _tree_at(tmp_path / "tagged", {"demo/config.toml": _cfg("demo", tasks=_demo_tasks())})
    flat = _tree_at(tmp_path / "untagged", {"demo/config.toml": _cfg("demo", tasks=_demo_tasks(tag=""))})
    out = engine.T.render(tree, show_all=True)
    assert out == engine.T.render(flat)
    lines = out.splitlines()
    assert not _index_lines(lines)
    for tid in _TIER2_IDS:
        assert any(ln.startswith(_task_prefix(2, tid)) and ln.endswith(f"{tid} 的何时用") for ln in lines)
    assert lines[-1] == FOOTER

    tree = _tree_at(tmp_path / "two-level", _two_level_files())
    flat = _tree_at(tmp_path / "two-level-flat", _two_level_files(tag=""))
    out = engine.T.render(tree, show_all=True)
    assert out == engine.T.render(flat)
    lines = out.splitlines()
    assert not _index_lines(lines)
    for indent, tid in ((2, "top.b"), (4, "sub.y")):  # 子包里的二级也逐条展开(递归没把开关传丢)
        assert any(ln.startswith(_task_prefix(indent, tid)) and ln.endswith(f"{tid} 的何时用") for ln in lines)
    assert lines[-1] == FOOTER


def test_list_pack_path_expands_tier2(tmp_path):
    """给包路径 = 聚焦视图: 该子树全展开(含二级, 也含子包里的二级), 别的包不出镜; 直接聚焦子包同样全展开。"""
    tree = _tree_at(tmp_path, _two_level_files())
    out = engine.T.render(tree, "top")
    assert out == engine.T.render(tree, "top", show_all=True)
    lines = out.splitlines()
    assert any(ln.startswith(_task_prefix(0, "top.b")) for ln in lines)  # 本包的二级逐条展开
    assert lines[_find(lines, "sub/") + 1].startswith(_task_prefix(2, "sub.x"))  # 子包标题缩进 0, 其任务缩进 2
    assert any(ln.startswith(_task_prefix(2, "sub.y")) and ln.endswith("sub.y 的何时用") for ln in lines)
    assert not any(ln.lstrip().startswith("zeta.") for ln in lines)  # 别的包不出镜
    assert not _index_lines(lines)  # 全展开, 无索引行
    assert lines[-1] == FOOTER

    lines = engine.T.render(tree, "top/sub").splitlines()
    assert any(ln.startswith(_task_prefix(0, "sub.y")) and ln.endswith("sub.y 的何时用") for ln in lines)
    assert not any(ln.lstrip().startswith(("top.", "zeta.")) for ln in lines)
    assert not _index_lines(lines) and lines[-1] == FOOTER


def test_tier2_index_wraps_by_display_width(tmp_path):
    """索引行按显示宽度折行(上限 W_INDEX, 中文占两列): 每行不超宽、续行与首行第一个 id 对齐、id 一个不少且
    顺序不变; 单个超宽 id 不截断, 独占一行; 折行边界恰好落在 110 这一列(含 id 之间的 1 列分隔符)。"""
    ids = [f"demo.item{i:02d}" for i in range(20)]  # 每条 11 列: 20 条远超一行

    def index_block(label: str, tasks: str) -> list[str]:
        """索引行及其续行: 从「二级 N 条:」起到页脚前的空行为止。"""
        files = {"demo/config.toml": _cfg("demo", tasks=tasks)}
        lines = engine.T.render(_tree_at(tmp_path / label, files)).splitlines()
        start = next(i for i, ln in enumerate(lines) if ln.startswith("  二级 "))
        return lines[start:lines.index("", start)]

    lines = index_block("many", "".join(_task(t, "tier = 2") for t in ids))
    assert len(lines) == 3 and lines[0].startswith("  二级 20 条: demo.item00 demo.item01")
    assert all(_cols(ln) <= engine.T.W_INDEX for ln in lines)
    head_text = "  二级 20 条: "
    head = _cols(head_text)
    assert all(ln.startswith(" " * head) for ln in lines[1:])  # 续行缩进到首行第一个 id 的列(显示列)
    # 首行去头(按字符) + 续行去等宽缩进(按显示列, 纯空格) = 原 id 序列, 一个不少、顺序不变
    assert " ".join([lines[0][len(head_text):]] + [ln[head:] for ln in lines[1:]]).split() == ids

    head2 = _cols("  二级 2 条: ")
    # 中文按双宽算: 一条宽 94 列的 id 把首行(头 13 列)占到 107 列, 再接 7 列的 demo.ab 会到 115 > 110 → 必须折行;
    # 若按字符数(单宽)算首行才 63 列、接得上 —— 这一例专门钉住"中文双宽"口径。(id 前缀取 "0" 是为了排序在前)
    wide = "demo.0" + "中" * 44
    assert _cols(wide) == 94
    lines = index_block("wide", _task(wide, "tier = 2") + _task("demo.ab", "tier = 2"))
    assert lines == ["  二级 2 条: " + wide, " " * head2 + "demo.ab"]

    huge = "demo.0" + "x" * 120  # 单条就超宽: 不截断, 独占首行, 下一条另起一行
    lines = index_block("huge", _task(huge, "tier = 2") + _task("demo.after", "tier = 2"))
    assert lines == ["  二级 2 条: " + huge, " " * head2 + "demo.after"]

    # 折行边界: 头 13 列 + 首条 89 列 = 102, 再续 7 列的 demo.ab 恰好 110 → 放得下, 同行; 首条 90 列 → 111, 放不下, 折行。
    # 比较符写成 >= (110 也折) 或漏算那 1 列分隔符 (111 也放) 时, 这两例必红一例。
    fits, spills = "demo.0" + "x" * 83, "demo.0" + "x" * 84
    assert _cols(fits) == 89 and _cols(spills) == 90
    lines = index_block("fits", _task(fits, "tier = 2") + _task("demo.ab", "tier = 2"))
    assert lines == ["  二级 2 条: " + fits + " demo.ab"]
    assert _cols(lines[0]) == engine.T.W_INDEX == 110
    lines = index_block("spills", _task(spills, "tier = 2") + _task("demo.ab", "tier = 2"))
    assert lines == ["  二级 2 条: " + spills, " " * head2 + "demo.ab"]


def test_family_hint_exact_stem_or_unique_in_pack(tmp_path):
    """旧 id 找不到时的族提示要指得准, 判不准就不给:
    - 三段及以上「包.族.子命令」: 去掉末段正好是一条族命令才提示(同首段还有别的族也只提这一条);
    - 两段「包.旧任务」: 所在包里恰好一条族命令才提示, 没有或不止一条都不给;
    - 混住包里拼错的 id(如 review.findings.count)不得被配上别的族; test.commands.xyz 不会被提示成 test.commands -- xyz。"""
    real = _task("real.seed", "family = true") + _task("real.prune", "family = true") + _task("real.up")
    review = _task("review.lane", "family = true") + _task("review.findings.counts") + _task("review.check")
    mutants = _task("mutants.step", "family = true") + _task("mutants.why")
    tree = _tree_at(
        tmp_path,
        {
            "real/config.toml": _cfg("real", tasks=real),  # 混住包: 两条族命令 + 普通命令
            "review/config.toml": _cfg("review", tasks=review),  # 混住包: 一条族命令 + 普通命令
            "mutants/config.toml": _cfg("mutants", tasks=mutants),
            "test/config.toml": _cfg("test", tasks=_task("test.commands") + _task("test.one")),
        },
    )

    def hints(name: str) -> list[str]:
        return [ln.strip() for ln in _pick_stop(tree, name).splitlines() if "族命令" in ln]

    msg = _pick_stop(tree, "real.seed.list")  # 三段: 去掉末段 = real.seed
    assert "[STOP] 没有这个 task: real.seed.list" in msg
    assert hints("real.seed.list") == ["族命令: commands run real.seed -- list"]
    assert hints("real.prune.rm") == ["族命令: commands run real.prune -- rm"]  # 同首段两条族, 各提各的, 不串
    assert hints("real.seed.rm.extra") == []  # 去掉末段是 real.seed.rm, 不是族命令
    assert hints("review.lane.claim") == ["族命令: commands run review.lane -- claim"]
    assert hints("real/real.seed.list") == ["族命令: commands run real.seed -- list"]  # 包路径限定写法同样给
    assert hints("mutants.run") == ["族命令: commands run mutants.step -- run"]  # 两段: 包里恰好一条族命令
    assert hints("review.pack") == ["族命令: commands run review.lane -- pack"]  # 两段: 同上, 子命令取末段
    assert hints("real.inst") == []  # 两段: real 包里有两条族命令, 判不准, 不给

    assert hints("review.findings.count") == []  # 混住包里拼错的 id: 不许配 review.lane -- count
    assert "review.lane -- count" not in _pick_stop(tree, "review.findings.count")
    msg = _pick_stop(tree, "test.commands.xyz")  # 反例: test 包没有族命令, 只给既有的「相近」提示
    assert "[STOP] 没有这个 task: test.commands.xyz" in msg
    assert "族命令" not in msg and "test.commands -- xyz" not in msg
    assert "相近: test.commands, test.one" in msg and "包/子包.<task>" in msg
    assert hints("test.ghost") == []  # 两段: 包里没有族命令
    assert hints("nope.whatever") == []  # 包前缀对不上任何族命令
    assert hints("real") == []  # 裸包名给不出子命令, 不提示


def test_add_defaults_to_tier2(monkeypatch, capsys, tmp_path):
    """add 默认收二级, 片段恒写 tier(不写就会继承所在包); 收录五问固定打印。dry-run 不落盘; --write 落盘后
    引擎能加载, 且新任务确实是二级。"""
    target = _wire_add(monkeypatch, tmp_path)
    before = target.read_text(encoding="utf-8")

    assert engine.main(_ADD) == 0
    out = capsys.readouterr().out
    assert "落点: " in out and '[tasks."demo.new"]' in out
    assert "tier    = 2" in out and "pin     = true" not in out
    assert "收录五问(逐条自查):\n" in out
    for no, question in enumerate(engine.INTAKE_QUESTIONS, 1):
        assert f"\n  {no}. {question}\n" in out
    assert out.endswith("(dry-run: 未写入 —— 核对无误后加 --write)\n")
    assert target.read_text(encoding="utf-8") == before  # dry-run 零写入

    assert engine.main(_ADD + ["--write"]) == 0
    out = capsys.readouterr().out
    assert "已写入。自证: show demo.new" in out and "收录五问(逐条自查):\n" in out
    task = _REAL_LOAD(tmp_path).tasks["demo.new"]
    assert task.tier == 2 and task.pin is False and task.script == "noop.py"


def test_add_rejects_tier1_when_over_limit(monkeypatch, capsys, tmp_path):
    """选一级且「何时用」超过 80 字符 → 直接拒(不落盘); 正好 80 放行; 二级不限长。"""
    target = _wire_add(monkeypatch, tmp_path)
    before = target.read_text(encoding="utf-8")
    limit = C.MAX_TIER1_WHEN
    assert limit == 80

    def add(when: str, *flags: str) -> int:
        return engine.main(_ADD[:-1] + [when, *flags])

    assert add("长" * (limit + 1), "--tier", "1") == engine.STOP
    out = capsys.readouterr().out
    assert out.startswith(f"[STOP] 一级命令的 --when 不得超过 80 字符(现 {limit + 1}): ")
    assert target.read_text(encoding="utf-8") == before
    assert add("长" * limit, "--tier", "1") == 0  # 边界: 正好 80 放行
    assert "tier    = 1" in capsys.readouterr().out
    assert add("长" * (limit + 1)) == 0  # 二级只进索引行, 不带「何时用」, 不限长
    assert "tier    = 2" in capsys.readouterr().out
    assert target.read_text(encoding="utf-8") == before


def test_add_rejects_tier2_with_pin(monkeypatch, capsys, tmp_path):
    """二级 + --pin → 直接拒(默认二级与显式 --tier 2 都拦, 与引擎加载期的互斥同一判据); --tier 1 才能带 pin。"""
    target = _wire_add(monkeypatch, tmp_path)
    before = target.read_text(encoding="utf-8")

    assert engine.main(_ADD + ["--pin"]) == engine.STOP
    assert "[STOP] 二级命令(--tier 2)不能同时 --pin" in capsys.readouterr().out
    assert engine.main(_ADD + ["--tier", "2", "--pin"]) == engine.STOP
    assert "[STOP] 二级命令(--tier 2)不能同时 --pin" in capsys.readouterr().out
    assert engine.main(_ADD + ["--tier", "1", "--pin"]) == 0  # 升一级才能 pin
    out = capsys.readouterr().out
    assert "tier    = 1" in out and "pin     = true" in out
    assert target.read_text(encoding="utf-8") == before


def test_add_rejects_illegal_tier_before_writing(monkeypatch, capsys, tmp_path):
    """--tier 给非法值: 当场以退出码 2 退出, 目标文件一字未动。这一层只有 argparse 的 choices / type 在拦 ——
    去掉 choices, tier = 3 就会被写进包配置, 之后引擎所有命令(含 add 自己)都在加载期 STOP, 而别的用例照样全绿。"""
    target = _wire_add(monkeypatch, tmp_path)
    before = target.read_text(encoding="utf-8")
    # argparse 的报错文案随 Python 版本变(值带不带引号), 只钉稳定部分: 出错参数名 + 错误类别
    for bad, why in (("3", "invalid choice"), ("0", "invalid choice"), ("true", "invalid int value")):
        try:
            engine.main(_ADD + ["--tier", bad, "--write"])
        except SystemExit as exc:
            assert exc.code == 2, (bad, exc.code)  # argparse 的用法错误: 退出码 2, 不是引擎的 1
        else:
            raise AssertionError(f"--tier {bad} 必须被拒, 却放行了")
        err = capsys.readouterr().err
        assert f"argument --tier: {why}" in err and bad in err  # 用法错误走 stderr
        assert target.read_text(encoding="utf-8") == before
    assert "demo.new" not in _REAL_LOAD(tmp_path).tasks  # 包配置确实没被写进非法任务


_PLAN_QUESTIONS = (
    "能并进已有的族命令吗？同一个脚本的子命令就并进去，不新增 id。例外是需要不同的引擎级行为"
    "（常驻、前置检查、高风险自证、静默成功），或者超时差一个量级以上。",
    "命中三条收录判据之一吗？重复、难拼、易错。都不中就不收。",
    "该放一级还是二级？默认二级。常规路径被规程点名（排障和条件触发的不算），或者用出频率，才升一级。",
    "“何时用”是一句话吗？一级不超过 80 字符，细节放 note 或包内的 references/。",
    "超时按最坏情况给了吗？族命令取族内最坏。",
)


def test_intake_questions_are_plan_text():
    """收录五问恰好 5 条, 且逐字等于计划 26-12-06-2359 §03 原文。期望值写字面量: 拿被测常量自证的话,
    删掉一问或改错原文都不会红。"""
    assert len(engine.INTAKE_QUESTIONS) == 5
    assert tuple(engine.INTAKE_QUESTIONS) == _PLAN_QUESTIONS


# ---------------------------------------------------------------- 宿主转发(S2 引擎钩子)


def _clear_host_markers(monkeypatch) -> None:
    """清掉宿主环境变量, 让用例不依赖宿主配置: COMMANDS_HOST_* 标记 + 等待块/会话标识两个开关。"""
    for key in [k for k in os.environ if k.startswith(engine.HOST_MARKER_PREFIX)]:
        monkeypatch.delenv(key, raising=False)
    monkeypatch.delenv(engine.HOST_WAIT_ENV, raising=False)
    monkeypatch.delenv(engine.HOST_SESSION_ENV, raising=False)
    for key in engine.HOST_SESSION_ENVS[1:]:  # WorkBuddy 等其余候选: 用例不依赖运行机注入
        monkeypatch.delenv(key, raising=False)


def _real_tree_with_host(task_id: str) -> C.Tree:
    """取默认合成包树, 只在进程内把某条任务标成 host = true(不写盘)。"""
    tree = C.load_tree()
    tree.tasks[task_id].host = True
    return tree


def _boom(*a, **k):
    raise AssertionError("不该走到这里: 宿主转发链路与本地直跑互为排斥")


def test_host_flag_parsed_from_config_bool_only(tmp_path):
    """任务级 host 只认布尔 true/false, 缺省 false; 数字/字符串/列表一律 STOP;
    拼错的键与写进 [pack] 仍是未知键 STOP(未知键行为不变)。"""
    def tree_at(label: str, task_extra: str = "", pack_extra: str = "") -> C.Tree:
        files = {"demo/config.toml": _cfg("demo", tasks=_task("demo.h", task_extra), pack=pack_extra)}
        return _tree_at(tmp_path / label, files)

    assert tree_at("on", "host = true").tasks["demo.h"].host is True
    assert tree_at("off", "host = false").tasks["demo.h"].host is False
    assert tree_at("absent").tasks["demo.h"].host is False
    for i, bad in enumerate(("1", "0", '"true"', '"false"', "1.0", "[true]")):
        assert "host 非法" in _stop(lambda i=i, bad=bad: tree_at(f"bad-{i}", f"host = {bad}"))
    assert "未知键" in _stop(lambda: tree_at("typo", "hosz = true"))
    assert "未知键" in _stop(lambda: tree_at("pack-level", pack_extra="host = true"))


def test_host_hook_unmarked_task_zero_change(monkeypatch, capsys):
    """未标 host 的任务: 完全不触碰 token/提交链路, 本地执行与输出逐字不变。"""
    _clear_host_markers(monkeypatch)
    monkeypatch.setattr(engine, "_host_ensure_token", _boom)
    monkeypatch.setattr(engine, "_host_submit_request", _boom)
    monkeypatch.setattr(engine, "_shell", _shell_returning(True, "plain output"))
    rc = engine.cmd_run(argparse.Namespace(task="kb.links", extra=[]))
    out = capsys.readouterr().out
    assert rc == 0
    assert "[ok] kb.links" in out and "plain output" in out


def test_sync_task_never_forwarded_by_engine(monkeypatch, capsys):
    """引擎级断言: sync 任务解析后 host=false, cmd_run 不转发 ——
    转发链路一被碰到就 _boom; 本地直跑必须经 _shell 成功返回。"""
    _clear_host_markers(monkeypatch)  # 确保不在 daemon 作业内, 复现「daemon 不可用」的普通会话
    tree = C.load_tree()
    assert tree.tasks["my-commit-flow.sync"].host is False
    monkeypatch.setattr(C, "load_tree", lambda: tree)
    monkeypatch.setattr(engine, "_host_ensure_token", _boom)
    monkeypatch.setattr(engine, "_host_submit_request", _boom)
    seen: list[str] = []

    def fake_shell(cmd, *a, **k):
        seen.append(cmd)
        return True, "sync ok"

    monkeypatch.setattr(engine, "_shell", fake_shell)
    rc = engine.cmd_run(argparse.Namespace(task="my-commit-flow.sync", extra=[]))
    out = capsys.readouterr().out
    assert rc == 0
    assert seen, "sync 必须走本地直跑分支(_shell 被调用), 不得被宿主转发改道"
    assert "[ok] my-commit-flow.sync" in out and "sync ok" in out
    assert engine._RUN_FORWARDED is False


def test_host_forward_submits_request_and_renders_output(monkeypatch, capsys):
    """host = true 任务: 组装 host_protocol 同形请求经接缝提交, 等待块 240s; 后端原样上屏、不本地直跑。

    钉 follow 不可用(返回 None)的分支: 默认已改为跟随到终态, 只有 control 接缝缺失才回落等待块,
    本例要测的正是这条等待块提交/渲染接缝, 故显式把它钉住。
    """
    _clear_host_markers(monkeypatch)
    tree = _real_tree_with_host("kb.links")
    monkeypatch.setattr(C, "load_tree", lambda: tree)
    monkeypatch.setattr(engine, "_shell", _boom)
    monkeypatch.setattr(engine, "_host_follow", lambda *a, **k: None)
    token = "dh-k7m2-x9q3-f4a8-8c"
    seen: dict = {}

    def fake_ensure(root):
        seen["ensure_root"] = root
        return token

    def fake_submit(root, request, *, wait_seconds, detach):
        seen.update(root=root, request=request, wait_seconds=wait_seconds, detach=detach)
        return {
            "v": 1,
            "ok": True,
            "code": "ok",
            "status": "done",
            "job": "K7M2-X9QD",
            "rc": 0,
            "elapsed": 3.2,
            "output": "[ok] kb.links (3.2s)\n  all links ok\n",
        }

    monkeypatch.setattr(engine, "_host_ensure_token", fake_ensure)
    monkeypatch.setattr(engine, "_host_submit_request", fake_submit)
    rc = engine.cmd_run(argparse.Namespace(task="kb.links", extra=["--depth", "2"]))
    out = capsys.readouterr().out
    assert rc == 0
    assert seen["ensure_root"] == C.find_root()
    assert seen["root"] == C.find_root()
    req = seen["request"]
    assert set(req) == {"v", "token", "cwd", "task", "args", "caller_pid", "caller_created", "host_marker"}
    assert req["v"] == 1 and req["token"] == token and req["task"] == "kb.links"
    assert req["args"] == ["--depth", "2"]
    assert req["cwd"] == str(C.find_root().resolve())
    assert req["caller_pid"] == os.getpid() and isinstance(req["caller_created"], int)
    assert isinstance(req["host_marker"], dict)
    assert seen["wait_seconds"] == engine.HOST_WAIT_DEFAULT == 240.0
    assert seen["detach"] is False
    assert out == "[ok] kb.links (3.2s)\n  all links ok\n"  # 不重复 [ok], 原样上屏


def test_host_forward_silent_success_keeps_conclusion_only(monkeypatch, capsys):
    """silent_success 语义不变: 后端返回的已是内层引擎渲染后的结论行, 外层原样输出, 不重复 [ok] 不掺噪音。

    钉 follow 不可用分支, 专测等待块完成响应的渲染接缝。
    """
    _clear_host_markers(monkeypatch)
    tree = _real_tree_with_host("test.full")
    monkeypatch.setattr(C, "load_tree", lambda: tree)
    monkeypatch.setattr(engine, "_host_follow", lambda *a, **k: None)
    monkeypatch.setattr(engine, "_host_ensure_token", lambda root: "dh-fake")
    monkeypatch.setattr(
        engine, "_host_submit_request", lambda root, request, **kw: {
            "v": 1,
            "ok": True,
            "code": "ok",
            "status": "done",
            "job": "K7M2-X9QD",
            "rc": 0,
            "elapsed": 20.1,
            "output": "[ok] test.full (20.1s)\n  1818 passed, 3 skipped in 20.09s\n",
        }
    )
    rc = engine.cmd_run(argparse.Namespace(task="test.full", extra=[]))
    out = capsys.readouterr().out
    assert rc == 0
    assert out == "[ok] test.full (20.1s)\n  1818 passed, 3 skipped in 20.09s\n"


def test_host_marker_runs_locally_no_forward(monkeypatch, capsys):
    """防递归第一层: 环境里出现任一 COMMANDS_HOST_* 标记即本地执行(内层 commands run 不再转发)。"""
    _clear_host_markers(monkeypatch)
    monkeypatch.setenv("COMMANDS_HOST_JOB", "K7M2-X9QD")
    assert engine._host_in_job() is True
    assert engine._host_in_job({"COMMANDS_HOST_SESSION": "x"}) is True
    assert engine._host_in_job({"PATH": "p", "OTHER_SENTINEL": "x"}) is False
    tree = _real_tree_with_host("test.full")
    monkeypatch.setattr(C, "load_tree", lambda: tree)
    monkeypatch.setattr(engine, "_host_ensure_token", _boom)
    monkeypatch.setattr(engine, "_host_submit_request", _boom)
    monkeypatch.setattr(engine, "_shell", _shell_returning(True, "1818 passed in 1.00s"))
    rc = engine.cmd_run(argparse.Namespace(task="test.full", extra=[]))
    out = capsys.readouterr().out
    assert rc == 0
    assert "[ok] test.full" in out and "1818 passed" in out


def test_host_wait_config_and_detach(monkeypatch):
    """等待块: 默认 240s, 环境变量可配, --host-wait 显式优先; 非法值 STOP; --detach/--host-wait 在 task 前后都认, `--` 后不偷。"""
    monkeypatch.delenv(engine.HOST_WAIT_ENV, raising=False)
    assert engine._host_wait_seconds() == engine.HOST_WAIT_DEFAULT == 240.0
    monkeypatch.setenv(engine.HOST_WAIT_ENV, "7.5")
    assert engine._host_wait_seconds() == 7.5
    assert engine._host_wait_seconds("3") == 3.0  # 显式 --host-wait 优先于环境变量
    for i, bad in enumerate(("0", "-1", "abc", "inf", "nan")):
        msg = _stop(lambda bad=bad: engine._host_wait_seconds(bad))
        assert "--host-wait" in msg

    tree = _real_tree_with_host("kb.links")
    task = tree.tasks["kb.links"]
    ns = argparse.Namespace(extra=["--detach", "--host-wait", "9", "--taskarg"], detach=False, host_wait=None)
    raw, detach, wait = engine._host_cli_flags(ns, task)
    assert raw == ["--taskarg"] and detach is True and wait == "9"
    ns = argparse.Namespace(extra=["--", "--detach"], detach=False, host_wait=None)
    raw, detach, wait = engine._host_cli_flags(ns, task)
    assert raw == ["--", "--detach"] and detach is False and wait is None
    assert engine._extra_list(raw) == ["--detach"]  # `--` 之后是字面任务参数
    plain = C.load_tree().tasks["kb.active"]
    ns = argparse.Namespace(extra=["--detach"], detach=False, host_wait=None)
    raw, detach, wait = engine._host_cli_flags(ns, plain)
    assert raw == ["--detach"] and detach is False  # 非 host 任务: 不认引擎级选项, 行为零变化


def test_host_wait_missing_value_stops(monkeypatch, capsys, tmp_path):
    """裸 --host-wait 缺秒数: _host_cli_flags 当时就 ConfigError; 经 main 同样 STOP 且输出含「缺少秒数」。"""
    _clear_host_markers(monkeypatch)
    tree = _real_tree_with_host("kb.links")
    task = tree.tasks["kb.links"]
    ns = argparse.Namespace(extra=["--host-wait"], detach=False, host_wait=None)
    msg = _stop(lambda: engine._host_cli_flags(ns, task))
    assert "缺少秒数" in msg

    usage = tmp_path / "usage"
    monkeypatch.setenv(engine.USAGE_DIR_ENV, str(usage))
    monkeypatch.setattr(engine, "_utf8_self_stdio", lambda *a, **k: None)
    monkeypatch.setattr(C, "load_tree", lambda: tree)
    monkeypatch.setattr(engine, "_host_ensure_token", _boom)  # 选项校验必须先于令牌/提交
    monkeypatch.setattr(engine, "_host_submit_request", _boom)
    assert engine.main(["run", "kb.links", "--host-wait"]) == engine.STOP
    out = capsys.readouterr().out
    assert "[STOP] --host-wait 缺少秒数" in out, out
    assert list(usage.glob("**/*.jsonl")) == []


def test_host_submit_fallback_rejects_wait_and_detach(monkeypatch, capsys, tmp_path):
    """host_client 缺省(兜底单帧)时 --detach / 非默认等待块不能静默降级: 明确 wait_unsupported STOP。"""
    _clear_host_markers(monkeypatch)
    root = C.find_root()
    real_load = engine._host_load_module

    def load_without_client(r, filename):
        return None if filename == "host_client.py" else real_load(r, filename)

    monkeypatch.setattr(engine, "_host_load_module", load_without_client)
    tree = _real_tree_with_host("kb.links")
    task = tree.tasks["kb.links"]
    request = engine._host_build_request(root, task, [], "dh-fake")
    for kwargs in ({"wait_seconds": engine.HOST_WAIT_DEFAULT, "detach": True}, {"wait_seconds": 9.0, "detach": False}):
        try:
            engine._host_submit_request(root, request, **kwargs)
        except engine.HostForwardError as exc:
            assert exc.code == "wait_unsupported", kwargs
        else:
            raise AssertionError(f"必须报 wait_unsupported: {kwargs}")

    usage = tmp_path / "usage"
    monkeypatch.setenv(engine.USAGE_DIR_ENV, str(usage))
    monkeypatch.setattr(engine, "_utf8_self_stdio", lambda *a, **k: None)
    monkeypatch.setattr(C, "load_tree", lambda: tree)
    monkeypatch.setattr(engine, "_host_ensure_token", lambda r: "dh-fake")
    monkeypatch.setattr(engine, "_shell", _boom)
    assert engine.main(["run", "--detach", "kb.links"]) == engine.STOP
    out = capsys.readouterr().out
    assert "[STOP] kb.links: 宿主转发不可用(wait_unsupported)" in out, out
    assert "host.install" in out
    assert list(usage.glob("**/*.jsonl")) == []


def test_host_daemon_unavailable_errors_without_fallback(monkeypatch, capsys):
    """daemon 不可用: 明确 [STOP] + 安装/日志指引, 绝不静默回退本地直跑(_shell 不得被调用)。"""
    _clear_host_markers(monkeypatch)
    tree = _real_tree_with_host("kb.links")
    monkeypatch.setattr(C, "load_tree", lambda: tree)
    monkeypatch.setattr(engine, "_host_ensure_token", lambda root: "dh-fake")

    def unavailable(root, request, **kw):
        raise engine.HostForwardError("pipe_unavailable", r"无法连接守护进程管道 \\.\pipe\commands-host-test")

    monkeypatch.setattr(engine, "_host_submit_request", unavailable)
    monkeypatch.setattr(engine, "_shell", _boom)
    rc = engine.cmd_run(argparse.Namespace(task="kb.links", extra=[]))
    out = capsys.readouterr().out
    assert rc == engine.STOP
    assert "[STOP] kb.links: 宿主转发不可用(pipe_unavailable)" in out
    assert "host.install" in out and "commands-host" in out


def test_host_forward_running_returns_single_line(monkeypatch, capsys):
    """等块到期仍未完成: 回 running job=<id> + 明确「这不是命令结果、如何取结论」的指引行。

    钉 follow 不可用分支, 专测等待块到期这条接缝; 指引行让 agent 不再把回执误当命令结果。
    """
    _clear_host_markers(monkeypatch)
    tree = _real_tree_with_host("test.full")
    monkeypatch.setattr(C, "load_tree", lambda: tree)
    monkeypatch.setattr(engine, "_host_follow", lambda *a, **k: None)
    monkeypatch.setattr(engine, "_host_ensure_token", lambda root: "dh-fake")
    monkeypatch.setattr(
        engine, "_host_submit_request", lambda root, request, **kw: {
            "v": 1,
            "ok": True,
            "code": "ok",
            "status": "running",
            "job": "K7M2-X9QD",
            "elapsed": 240.0,
        }
    )
    rc = engine.cmd_run(argparse.Namespace(task="test.full", extra=[]))
    out = capsys.readouterr().out
    assert rc == 0
    assert out == (
        "running job=K7M2-X9QD elapsed=240.0s\n"
        "  作业仍在运行, 这不是命令结果; 用 commands run host.job -- log K7M2-X9QD 取结论\n"
    )


def test_host_forward_failure_appends_log_tail(monkeypatch, capsys):
    """宿主作业失败: [FAIL] 行(无裸 rc) + 日志尾部 + 日志路径。"""
    _clear_host_markers(monkeypatch)
    tree = _real_tree_with_host("kb.links")
    monkeypatch.setattr(C, "load_tree", lambda: tree)
    monkeypatch.setattr(engine, "_host_ensure_token", lambda root: "dh-fake")
    monkeypatch.setattr(
        engine, "_host_submit_request", lambda root, request, **kw: {
            "v": 1,
            "ok": False,
            "code": "failed",
            "status": "failed",
            "job": "K7M2-X9QD",
            "rc": 1,
            "elapsed": 12.5,
            "log_tail": "line a\nRESULT: FAIL boom\n",
            "log_path": r"C:\hl\jobs\K7M2-X9QD.log",
        }
    )
    rc = engine.cmd_run(argparse.Namespace(task="kb.links", extra=[]))
    out = capsys.readouterr().out
    assert rc == engine.FAILED
    assert "[FAIL] kb.links (宿主作业 K7M2-X9QD, failed, 12.5s)" in out
    assert "RESULT: FAIL boom" in out and r"日志: C:\hl\jobs\K7M2-X9QD.log" in out
    assert "rc" not in out  # 文本通道无裸 rc


def test_host_forward_outer_skips_usage_and_inner_records(monkeypatch, capsys, tmp_path):
    """外层转发不落 commands-usage 流水; 内层(带宿主标记)本地真实执行照旧落唯一一条。"""
    _clear_host_markers(monkeypatch)
    usage = tmp_path / "usage"
    monkeypatch.setenv(engine.USAGE_DIR_ENV, str(usage))
    monkeypatch.setattr(engine, "_utf8_self_stdio", lambda *a, **k: None)
    tree = _real_tree_with_host("kb.links")
    monkeypatch.setattr(C, "load_tree", lambda: tree)
    monkeypatch.setattr(engine, "_host_follow", lambda *a, **k: None)
    monkeypatch.setattr(engine, "_host_ensure_token", lambda root: "dh-fake")
    monkeypatch.setattr(
        engine, "_host_submit_request", lambda root, request, **kw: {
            "v": 1,
            "ok": True,
            "code": "ok",
            "status": "done",
            "job": "K7M2-X9QD",
            "rc": 0,
            "elapsed": 1.0,
            "output": "[ok] kb.links (1.0s)\n",
        }
    )
    assert engine.main(["run", "kb.links"]) == 0
    capsys.readouterr()
    assert list(usage.glob("**/*.jsonl")) == []  # 外层转发零流水

    monkeypatch.setenv("COMMANDS_HOST_JOB", "K7M2-X9QD")
    monkeypatch.setattr(engine, "_shell", _shell_returning(True, "inner output"))
    assert engine.main(["run", "kb.links"]) == 0
    capsys.readouterr()
    files = list(usage.glob("**/*.jsonl"))
    assert len(files) == 1
    rec = json.loads(files[0].read_text(encoding="utf-8").strip().splitlines()[-1])
    assert rec["task"] == "kb.links"


def test_host_forward_missing_package_clear_error(monkeypatch, capsys, tmp_path):
    """host = true 但 clone 里没有 host 包脚本: 明确报错且不建 token 文件、不回退本地直跑。"""
    _clear_host_markers(monkeypatch)
    tree = _tree_at(tmp_path, {"demo/config.toml": _cfg("demo", tasks=_task("demo.hosted", "host = true"))})
    monkeypatch.setattr(C, "load_tree", lambda: tree)
    monkeypatch.setattr(engine, "_shell", _boom)
    rc = engine.cmd_run(argparse.Namespace(task="demo.hosted", extra=[]))
    out = capsys.readouterr().out
    assert rc == engine.STOP
    assert "宿主转发不可用(host_package_missing)" in out and "host.install" in out
    assert not (tmp_path / ".commands" / "host" / "session.token").exists()


def _windows_file_dacl(path):
    """Windows: 读回文件 DACL -> (protected, [(sid_str, ace_type, ace_flags)]); 仅 win32 调用。"""
    import ctypes
    from ctypes import wintypes

    class _ACL_SIZE_INFO(ctypes.Structure):
        _fields_ = [
            ("AceCount", wintypes.DWORD),
            ("AclBytesInUse", wintypes.DWORD),
            ("AclBytesFree", wintypes.DWORD),
        ]

    class _ACE_HEADER(ctypes.Structure):
        _fields_ = [
            ("AceType", ctypes.c_ubyte),
            ("AceFlags", ctypes.c_ubyte),
            ("AceSize", wintypes.WORD),
        ]

    adv = ctypes.WinDLL("advapi32", use_last_error=True)
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    adv.GetNamedSecurityInfoW.argtypes = [
        wintypes.LPCWSTR,
        wintypes.DWORD,
        wintypes.DWORD,
        ctypes.POINTER(ctypes.c_void_p),
        ctypes.POINTER(ctypes.c_void_p),
        ctypes.POINTER(ctypes.c_void_p),
        ctypes.POINTER(ctypes.c_void_p),
        ctypes.POINTER(ctypes.c_void_p),
    ]
    adv.GetNamedSecurityInfoW.restype = wintypes.DWORD
    adv.GetSecurityDescriptorControl.argtypes = [
        ctypes.c_void_p,
        ctypes.POINTER(wintypes.WORD),
        ctypes.POINTER(wintypes.DWORD),
    ]
    adv.GetSecurityDescriptorControl.restype = wintypes.BOOL
    adv.GetAclInformation.argtypes = [ctypes.c_void_p, ctypes.c_void_p, wintypes.DWORD, ctypes.c_int]
    adv.GetAclInformation.restype = wintypes.BOOL
    adv.GetAce.argtypes = [ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(ctypes.c_void_p)]
    adv.GetAce.restype = wintypes.BOOL
    adv.ConvertSidToStringSidW.argtypes = [ctypes.c_void_p, ctypes.POINTER(wintypes.LPWSTR)]
    adv.ConvertSidToStringSidW.restype = wintypes.BOOL
    k32.LocalFree.argtypes = [ctypes.c_void_p]
    k32.LocalFree.restype = ctypes.c_void_p

    p_dacl = ctypes.c_void_p()
    p_sd = ctypes.c_void_p()
    err = adv.GetNamedSecurityInfoW(str(path), 1, 4, None, None, ctypes.byref(p_dacl), None, ctypes.byref(p_sd))
    if err:
        raise OSError(f"GetNamedSecurityInfoW failed winerror={err}")
    try:
        control = wintypes.WORD()
        rev = wintypes.DWORD()
        if not adv.GetSecurityDescriptorControl(p_sd, ctypes.byref(control), ctypes.byref(rev)):
            raise ctypes.WinError(ctypes.get_last_error())
        info = _ACL_SIZE_INFO()
        if not adv.GetAclInformation(p_dacl, ctypes.byref(info), ctypes.sizeof(info), 2):
            raise ctypes.WinError(ctypes.get_last_error())
        entries = []
        for index in range(int(info.AceCount)):
            p_ace = ctypes.c_void_p()
            if not adv.GetAce(p_dacl, index, ctypes.byref(p_ace)):
                raise ctypes.WinError(ctypes.get_last_error())
            header = ctypes.cast(p_ace, ctypes.POINTER(_ACE_HEADER)).contents
            sid_ptr = ctypes.c_void_p(p_ace.value + 8)  # ACE_HEADER(4) + ACCESS_ALLOWED Mask(4)
            sid_str = wintypes.LPWSTR()
            if not adv.ConvertSidToStringSidW(sid_ptr, ctypes.byref(sid_str)):
                raise ctypes.WinError(ctypes.get_last_error())
            try:
                entries.append((sid_str.value, int(header.AceType), int(header.AceFlags)))
            finally:
                k32.LocalFree(ctypes.cast(sid_str, ctypes.c_void_p))
        return bool(control.value & 0x1000), entries  # SE_DACL_PROTECTED
    finally:
        k32.LocalFree(p_sd)


def _host_token_test_root(base: Path) -> Path:
    import shutil

    real_scripts = C.find_root() / ".commands" / "host" / "scripts"  # 合成宿主包脚本(见 _write_synth_host)
    scripts = base / ".commands" / "host" / "scripts"
    scripts.mkdir(parents=True)
    for name in ("host_ids.py", "host_protocol.py"):  # Windows ACL 收紧用 host_protocol.current_user_sid
        shutil.copy2(real_scripts / name, scripts / name)
    return base


def test_host_session_id_multi_harness(monkeypatch):
    """多 harness 会话标识: DoubaoWork MCP_VM 优先, WorkBuddy CODEBUDDY 次之, 空值跳过, 全缺空串。"""
    # DoubaoWork 首选(既有行为不变)
    assert engine._host_session_id(
        {
            "MCP_VM_CONVERSATION_ID": "conv-a",
            "CODEBUDDY_SESSION_ID": "conv-b",
        }
    ) == "conv-a"
    # 仅 WorkBuddy 注入: 命中其次候选(转发路径不再无脑走 clone token 兜底)
    assert engine._host_session_id(
        {
            "CODEBUDDY_SESSION_ID": "73430ab3-fd32-47a6-8f8d-1f99486b4e97",
        }
    ) == "73430ab3-fd32-47a6-8f8d-1f99486b4e97"
    # 首选空白跳过取次选; 两候选都空/都缺 -> 空串
    assert engine._host_session_id({
        "MCP_VM_CONVERSATION_ID": "  ",
        "CODEBUDDY_SESSION_ID": "conv-b",
    }) == "conv-b"
    assert engine._host_session_id({}) == ""
    assert engine._host_session_id({
        "MCP_VM_CONVERSATION_ID": "",
        "CODEBUDDY_SESSION_ID": "  ",
    }) == ""


def test_host_token_file_read_generate_and_session_priority(monkeypatch, tmp_path):
    """会话 token: 有 harness 会话标识(DoubaoWork/WorkBuddy)时优先交给 host_session.ensure_token(S3 衔接);
    缺省/无标识走 <clone>/.commands/host/session.token: 首次生成、合法复用、损坏重建。"""
    import shutil

    real_scripts = C.find_root() / ".commands" / "host" / "scripts"
    scripts = tmp_path / ".commands" / "host" / "scripts"
    scripts.mkdir(parents=True)
    for name in ("host_ids.py", "host_protocol.py"):  # Windows ACL 收紧用 host_protocol.current_user_sid
        shutil.copy2(real_scripts / name, scripts / name)
    host_ids = engine._host_load_module(tmp_path, "host_ids.py")
    assert host_ids is not None
    monkeypatch.delenv(engine.HOST_SESSION_ENV, raising=False)
    monkeypatch.delenv("CODEBUDDY_SESSION_ID", raising=False)  # 期望走 token 文件兜底, 清掉其余候选

    token1 = engine._host_ensure_token(tmp_path)
    token_file = tmp_path / ".commands" / "host" / "session.token"
    assert host_ids.validate_token(token1) == token1
    assert token_file.read_text(encoding="utf-8").strip() == token1

    def assert_token_dacl():
        if sys.platform != "win32":
            return
        hp = engine._host_load_module(tmp_path, "host_protocol.py")
        assert hp is not None
        protected, aces = _windows_file_dacl(token_file)
        assert protected is True  # SE_DACL_PROTECTED: 无继承 ACE
        assert len(aces) == 1, aces
        sid, ace_type, ace_flags = aces[0]
        assert sid == hp.current_user_sid(), (sid, hp.current_user_sid())
        assert ace_type == 0 and not (ace_flags & 0x10)  # ACCESS_ALLOWED, 非 INHERITED_ACE

    assert_token_dacl()
    assert engine._host_ensure_token(tmp_path) == token1  # 有效 token 复用, 绝不轮换
    token_file.write_text("not-a-token\n", encoding="utf-8")
    token2 = engine._host_ensure_token(tmp_path)
    assert token2 != token1 and host_ids.validate_token(token2) == token2
    assert token_file.read_text(encoding="utf-8").strip() == token2
    assert_token_dacl()  # 替换重建后的文件同样保持单 ACE + 无继承

    (scripts / "host_session.py").write_text(
        "def ensure_token(root, session_id):\n"
        "    return 'dh-FAKE-SESSION-' + session_id\n",
        encoding="utf-8",
    )
    monkeypatch.setenv(engine.HOST_SESSION_ENV, "conv-123")
    assert engine._host_ensure_token(tmp_path) == "dh-FAKE-SESSION-conv-123"


def test_host_token_file_read_error_and_link_fallback(monkeypatch, tmp_path):
    """token 文件: 读 OSError 原样上抛不轮换; link 竞争/不支持时 有效复用胜者、损坏才替换重建。"""
    root = _host_token_test_root(tmp_path / "read_error")
    token_file = root / ".commands" / "host" / "session.token"
    host_ids = engine._host_load_module(root, "host_ids.py")
    assert host_ids is not None
    existing = str(host_ids.new_token())
    token_file.write_text(existing + "\n", encoding="utf-8")
    before = token_file.read_bytes()

    orig_read_text = Path.read_text

    def deny_read(self, *args, **kwargs):
        if self == token_file:
            raise PermissionError("sharing violation")
        return orig_read_text(self, *args, **kwargs)

    with monkeypatch.context() as mp:
        mp.setattr(Path, "read_text", deny_read)
        try:
            engine._host_token_file_ensure(root)
        except PermissionError:
            pass
        else:
            raise AssertionError("token 读 OSError 必须原样上抛, 不得当成损坏去轮换")
    assert token_file.read_bytes() == before
    assert list((root / ".commands" / "host").glob("session.token.tmp*")) == []

    cases = [
        ("exists_valid", FileExistsError, True),
        ("exists_corrupt", FileExistsError, False),
        ("oserror_valid", OSError, True),
        ("oserror_corrupt", OSError, False),
    ]
    for name, exc_type, winner_valid in cases:
        root = _host_token_test_root(tmp_path / name)
        token_file = root / ".commands" / "host" / "session.token"
        host_ids = engine._host_load_module(root, "host_ids.py")
        assert host_ids is not None
        winner = str(host_ids.new_token())
        generated = str(host_ids.new_token())
        assert winner != generated
        payload = winner if winner_valid else "not-a-valid-token"
        calls = []

        def fake_link(src, dst, _payload=payload, _exc=exc_type, _calls=calls):
            _calls.append((src, dst))
            Path(dst).write_text(_payload + "\n", encoding="utf-8")  # 模拟 link 前目标已出现
            raise _exc()

        with monkeypatch.context() as mp:
            mp.setattr(engine.os, "link", fake_link)
            mp.setattr(host_ids, "new_token", lambda: generated)
            got = engine._host_token_file_ensure(root)
        assert calls, name
        assert got == (winner if winner_valid else generated), name
        assert token_file.read_text(encoding="utf-8").strip() == got, name
        assert list((root / ".commands" / "host").glob("session.token.tmp*")) == [], name


def test_host_cli_flags_via_main_forwarded(monkeypatch, capsys, tmp_path):
    """经 main 解析 task 前/后的 --detach / --host-wait 并透传进 _host_submit_request(detach=True / wait_seconds 覆盖值)。"""
    _clear_host_markers(monkeypatch)
    monkeypatch.delenv(engine.HOST_WAIT_ENV, raising=False)
    monkeypatch.setenv(engine.USAGE_DIR_ENV, str(tmp_path / "usage"))
    monkeypatch.setattr(engine, "_utf8_self_stdio", lambda *a, **k: None)
    tree = _real_tree_with_host("kb.links")
    monkeypatch.setattr(C, "load_tree", lambda: tree)
    monkeypatch.setattr(engine, "_host_ensure_token", lambda root: "dh-fake")
    seen: list[tuple[float, bool]] = []

    def fake_submit(root, request, *, wait_seconds, detach):
        seen.append((wait_seconds, detach))
        return {
            "v": 1,
            "ok": True,
            "code": "ok",
            "status": "done",
            "job": "K7M2-X9QD",
            "rc": 0,
            "elapsed": 1.0,
            "output": "[ok] kb.links (1.0s)\n",
        }

    monkeypatch.setattr(engine, "_host_submit_request", fake_submit)
    assert engine.main(["run", "--detach", "kb.links"]) == 0
    capsys.readouterr()
    assert engine.main(["run", "kb.links", "--host-wait", "9"]) == 0
    capsys.readouterr()
    assert seen == [(engine.HOST_WAIT_DEFAULT, True), (9.0, False)]


def test_host_submit_fallback_pipe_unavailable(monkeypatch, capsys):
    """不替换 _host_submit_request: 真实兜底接线(加载 host_protocol -> default_pipe_name -> pipe_roundtrip)
    指向不存在的管道, ProtocolError 转 [STOP], Windows 输出含 pipe_unavailable。"""
    _clear_host_markers(monkeypatch)
    tree = _real_tree_with_host("kb.links")
    monkeypatch.setattr(C, "load_tree", lambda: tree)
    monkeypatch.setattr(engine, "_host_ensure_token", lambda root: "dh-fake")
    monkeypatch.setattr(engine, "_shell", _boom)
    hp = engine._host_load_module(C.find_root(), "host_protocol.py")
    assert hp is not None
    monkeypatch.setattr(hp, "default_pipe_name", lambda user=None: r"\\.\pipe\commands-host-no-such-pipe-test-9f3a")
    rc = engine.cmd_run(argparse.Namespace(task="kb.links", extra=[]))
    out = capsys.readouterr().out
    assert rc == engine.STOP
    assert "宿主转发不可用(" in out and "host.install" in out
    assert ("pipe_unavailable" if sys.platform == "win32" else "unsupported_os") in out


def test_host_forward_outer_failures_skip_usage(monkeypatch, capsys, tmp_path):
    """外层转发失败/被拒(STOP)同样零 usage 流水(计划 §3.8 明确含转发失败)。"""
    _clear_host_markers(monkeypatch)
    usage = tmp_path / "usage"
    monkeypatch.setenv(engine.USAGE_DIR_ENV, str(usage))
    monkeypatch.setattr(engine, "_utf8_self_stdio", lambda *a, **k: None)
    tree = _real_tree_with_host("kb.links")
    monkeypatch.setattr(C, "load_tree", lambda: tree)
    monkeypatch.setattr(engine, "_host_ensure_token", lambda root: "dh-fake")

    def raising(root, request, **kw):
        raise engine.HostForwardError("pipe_unavailable", "daemon down")

    monkeypatch.setattr(engine, "_host_submit_request", raising)
    assert engine.main(["run", "kb.links"]) == engine.STOP
    out = capsys.readouterr().out
    assert "宿主转发不可用(pipe_unavailable)" in out
    assert "会话登记:" not in out

    monkeypatch.setattr(
        engine, "_host_submit_request", lambda root, request, **kw: {
            "v": 1,
            "ok": False,
            "code": "bad_token",
            "message": "token 未登记",
        }
    )
    assert engine.main(["run", "kb.links"]) == engine.STOP
    out = capsys.readouterr().out
    assert "宿主转发被拒(bad_token)" in out
    assert "会话登记: commands run host.session -- ensure" in out
    assert list(usage.glob("**/*.jsonl")) == []


def test_host_bad_token_hint_points_to_session_ensure(capsys):
    """bad_token 拒绝行补对症指引(会话登记 host.session -- ensure); 其它拒绝码不误报这条提示。"""
    task = C.load_tree().tasks["kb.links"]
    rc = engine._host_render_response(task, {"v": 1, "ok": False, "code": "bad_token", "message": "token 未登记"})
    out = capsys.readouterr().out
    assert rc == engine.STOP
    assert "宿主转发被拒(bad_token): token 未登记" in out
    assert "会话登记: commands run host.session -- ensure" in out
    assert "安装/检查: commands run host.install / host.status" in out

    rc = engine._host_render_response(task, {"v": 1, "ok": False, "code": "recursion_blocked", "message": "递归/自锁"})
    out = capsys.readouterr().out
    assert rc == engine.STOP
    assert "host.session -- ensure" not in out


def test_host_render_malformed_responses_stop(capsys):
    """畸形响应 fail-closed: 拒绝响应/缺 ok 字段/rc 非整数 -> STOP; 仅 status=done 且确实没带 rc 才默认成功。"""
    task = C.load_tree().tasks["kb.links"]
    cases = [
        (
            {
                "v": 1,
                "ok": False,
                "code": "recursion_blocked",
                "message": "递归/自锁"
            }, engine.STOP, "宿主转发被拒(recursion_blocked)", "递归/自锁"
        ),
        ({}, engine.STOP, "宿主转发响应缺少 ok 字段", ""),
        (
            {
                "v": 1,
                "ok": True,
                "status": "done",
                "job": "K7M2-X9QD",
                "rc": "oops",
                "elapsed": 1.0,
                "output": "[ok] kb.links (1.0s)\n"
            }, engine.STOP, "宿主转发响应 rc 非法(类型 str)", ""
        ),
        (
            {
                "v": 1,
                "ok": True,
                "status": "done",
                "job": "K7M2-X9QD",
                "rc": 0.0,
                "elapsed": 1.0,
                "output": "[ok] kb.links (1.0s)\n"
            }, engine.STOP, "宿主转发响应 rc 非法(类型 float)", ""
        ),
        (
            {
                "v": 1,
                "ok": True,
                "status": "done",
                "job": "K7M2-X9QD",
                "rc": "0.5",
                "elapsed": 1.0,
                "output": "[ok] kb.links (1.0s)\n"
            }, engine.STOP, "宿主转发响应 rc 非法(类型 str)", ""
        ),
        (
            {
                "v": 1,
                "ok": True,
                "status": "done",
                "job": "K7M2-X9QD",
                "rc": True,
                "elapsed": 1.0,
                "output": "[ok] kb.links (1.0s)\n"
            }, engine.STOP, "宿主转发响应 rc 非法(类型 bool)", ""
        ),
        ({
            "v": 1,
            "ok": True,
            "status": "done",
            "job": "K7M2-X9QD",
            "elapsed": 1.0,
            "output": "hi\n"
        }, 0, "hi", ""),
    ]
    for resp, want_rc, needle, extra in cases:
        rc = engine._host_render_response(task, resp)
        out = capsys.readouterr().out
        assert rc == want_rc, (resp, out)
        assert needle in out, (resp, out)
        if extra:
            assert extra in out
        if want_rc == engine.STOP:
            assert "[ok]" not in out, (resp, out)


def test_host_session_ensure_failure_stops_no_token_file(monkeypatch, capsys, tmp_path):
    """host_session.ensure_token 返回空串或抛异常: 明确 STOP, 绝不回落生成 session.token。"""
    import shutil

    _clear_host_markers(monkeypatch)
    monkeypatch.delenv(engine.HOST_WAIT_ENV, raising=False)
    real_scripts = C.find_root() / ".commands" / "host" / "scripts"
    cases = [
        ("empty", "def ensure_token(root, session_id):\n    return ''\n", "宿主转发不可用(session_ensure_failed)"),
        (
            "raise", "def ensure_token(root, session_id):\n    raise RuntimeError('ensure boom')\n",
            "宿主转发不可用(RuntimeError)"
        ),
    ]
    monkeypatch.setenv(engine.HOST_SESSION_ENV, "conv-123")
    for label, src, needle in cases:
        root = tmp_path / label
        scripts = root / ".commands" / "host" / "scripts"
        scripts.mkdir(parents=True)
        for name in ("host_ids.py", "host_protocol.py"):
            shutil.copy2(real_scripts / name, scripts / name)
        (scripts / "host_session.py").write_text(src, encoding="utf-8")
        tree = _tree_at(root, {"demo/config.toml": _cfg("demo", tasks=_task("demo.hosted", "host = true"))})
        rc = engine._host_forward(tree.tasks["demo.hosted"], tree.root, [])
        out = capsys.readouterr().out
        assert rc == engine.STOP, (label, out)
        assert needle in out, (label, out)
        assert not (root / ".commands" / "host" / "session.token").exists()


def _embedded_tree_at(root: Path, skill_files: dict[str, str], pack_files: dict[str, str] | None = None) -> C.Tree:
    """搭合成树: skill_files = {相对 .agents/skills/ 的 commands.toml 路径}, pack_files = {相对 .commands/ 的路径}。"""
    (root / ".commands").mkdir(parents=True, exist_ok=True)
    for rel, text in (pack_files or {}).items():
        path = root / ".commands" / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    for rel, text in skill_files.items():
        path = root / ".agents" / "skills" / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    return _REAL_LOAD(root)


def test_embedded_skill_pack_list_show_run(monkeypatch, capsys, tmp_path):
    """内嵌命令注册: name 可异于目录名, list/show/run 全通; <pack-dir> 展开到该 skill 目录。"""
    skill_cfg = _cfg("kb", tasks='\n[tasks."kb.probe"]\nrun = ["echo <pack-dir> <args>"]\nwhen = "内嵌探针"\n')
    tree = _embedded_tree_at(tmp_path, {"memory-bank/commands.toml": skill_cfg})
    assert tree.packs["kb"].dir == tmp_path / ".agents" / "skills" / "memory-bank"
    assert tree.packs["kb"].cfg_name == "commands.toml"
    assert "kb.probe" in tree.tasks
    monkeypatch.setattr(C, "load_tree", lambda: _REAL_LOAD(tmp_path))
    monkeypatch.setattr(engine, "_utf8_self_stdio", lambda *a, **k: None)

    assert engine.main(["list", "--all"]) == 0
    listed = capsys.readouterr().out
    assert "kb/" in listed and "kb.probe" in listed

    assert engine.main(["show", "kb.probe"]) == 0
    shown = capsys.readouterr().out
    assert "<pack-dir>" not in shown
    assert str(tmp_path / ".agents" / "skills" / "memory-bank") in shown

    seen: list[str] = []
    monkeypatch.setattr(engine, "_shell", lambda cmd, timeout, env=None: (seen.append(cmd) or (True, "done")))
    assert engine.main(["run", "kb.probe", "--", "--hello"]) == 0
    capsys.readouterr()
    assert len(seen) == 1 and "echo " in seen[0]
    assert str(tmp_path / ".agents" / "skills" / "memory-bank") in seen[0]
    assert "--hello" in seen[0]


def test_embedded_only_tree_without_commands_dir_loads(tmp_path):
    """空项目只拷了带 commands.toml 的 skill、没有 .commands/ 目录时也能加载(单元独立可取)。"""
    skill_cfg = _cfg("kb", tasks='\n[tasks."kb.probe"]\nrun = ["echo <pack-dir> <args>"]\nwhen = "内嵌探针"\n')
    path = tmp_path / ".agents" / "skills" / "memory-bank" / "commands.toml"
    path.parent.mkdir(parents=True)
    path.write_text(skill_cfg, encoding="utf-8")
    tree = C.load_tree(tmp_path)
    assert "kb" in tree.packs and "kb.probe" in tree.tasks
    assert not (tmp_path / ".commands").exists()


def test_embedded_pack_name_collision_stops(tmp_path):
    """[pack].name 全树唯一: 内嵌之间撞车、内嵌与 .commands 撞车均 STOP(R-1)。"""
    with pytest.raises(C.ConfigError, match="包名撞车"):
        _embedded_tree_at(
            tmp_path / "between",
            {
                "one/commands.toml": _cfg("kb", tasks=_task("kb.one")),
                "two/commands.toml": _cfg("kb", tasks=_task("kb.two")),
            },
        )
    with pytest.raises(C.ConfigError, match="包名撞车"):
        _embedded_tree_at(
            tmp_path / "cross",
            {"memory-bank/commands.toml": _cfg("kb", tasks=_task("kb.probe"))},
            {"kb/config.toml": _cfg("kb", tasks=_task("kb.other"))},
        )


def test_embedded_task_id_duplicate_stops(tmp_path):
    """内嵌与 .commands 重复注册同一 task id 必须 STOP(R-1)。"""
    with pytest.raises(C.ConfigError, match="task id 重复"):
        _embedded_tree_at(
            tmp_path,
            {"memory-bank/commands.toml": _cfg("kb", tasks=_task("demo.x"))},
            {"demo/config.toml": _cfg("demo", tasks=_task("demo.x"))},
        )


def test_commands_pack_name_must_match_dir(tmp_path):
    """目录名相等规则只约束 .commands/, 内嵌 skill 才允许 name≠目录名(D19)。"""
    with pytest.raises(C.ConfigError, match="与目录名"):
        _tree_at(tmp_path, {"demo/config.toml": _cfg("other", tasks=_task("demo.x"))})


# ---------------------------------------------------------------- 防回潮守卫(计划 26-12-06-2359 第 3 批 / D10)

MAX_TIER1_TASKS = 40  # 默认视图一级条数上限(计划 D10); 引擎没有同名常量, 守卫在此钉住


def _default_view_tier1():
    """默认 list 视图真正逐条铺出的一级任务: 与 engine.render 同口径 —— 整包禁用的子树不铺。

    数据来自真实 `.commands/*/config.toml` 与内嵌 `commands.toml`(经 C.load_tree 加载), 不硬编码当前取值。
    """
    tree = C.load_tree()
    out = []
    stack = [p for p in tree.packs.values() if p.enabled]
    while stack:
        pack = stack.pop()
        out += [t for t in pack.tasks.values() if t.tier == C.TIER1]
        stack += [s for s in pack.subs.values() if s.enabled]
    return out


def test_default_view_tier1_count_within_cap():
    """防回潮守阵(第 3 批 / D10): 默认视图一级 ≤ 40 条 —— 超一屏就该先合并/降级再新增。

    断言上限而非当前条数: 后续合法增减不该让守卫误红; 只留非空判据防「空树假绿」。
    """
    one = _default_view_tier1()
    assert one, "真实包树没有加载到一级任务 —— 守卫失去意义"
    assert len(one) <= MAX_TIER1_TASKS, (
        f"默认视图一级 {len(one)} 条, 超过上限 {MAX_TIER1_TASKS}: " + ", ".join(sorted(t.id for t in one))
    )


def test_tier1_when_within_engine_limit():
    """防回潮守阵(第 3 批 / D10): 一级 when ≤ 引擎 MAX_TIER1_WHEN(=80 字符); 二级只进索引行, 不受此限。

    上限取引擎常量(add 的拒收判据同源), 不在这里另写一份 80; 真实配置里取最长的一条做判据。
    """
    limit = C.MAX_TIER1_WHEN
    longest = max(((len(t.when), t.id) for t in _default_view_tier1()), default=(0, ""))
    assert longest[0] > 0, "一级任务都没有 when —— 守卫失去意义"
    assert longest[0] <= limit, f"一级 {longest[1]} 的 when 长 {longest[0]}, 超过引擎上限 {limit}"
