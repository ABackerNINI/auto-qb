"""test_commands_engine 测试计划: commands 引擎(`.agents/skills/commands/scripts/`)的输出契约与 id 解析

引擎不在 `src/` 下(pyproject 的 [tool.pytest.ini_options] pythonpath 只含 src), 用路径显式装载。
输出契约守阵(2026-09-30 定调): 默认**全文透传**, 无有损摘要、无「略过 N 行」提示;
省 token 走声明式 silent_success(成功只出结论行)—— 摘要 + 提示会逼 agent 调用方
show → 裸跑两步返工, 会话后期每步都是带全量历史的整轮请求(token 税)。
输出契约的完整行为矩阵在 .agents/skills/commands/scripts/test_engine.py(随 test.pkg 跑)。
分级视图与族提示(计划 26-12-06-2359 第 1 批): 命令分一级 / 二级(tier), `list` 默认只展开一级、二级每包折成
一行索引, `list --all` 或给包路径时全展开; 旧 id 找不到且能确定是哪条族命令(family 标记)时停手行给出新写法。
本文件的这几条用**临时目录里的合成包树**(tmp_path), 不往真实 .commands/ 写一个字节。
防回潮守卫(第 3 批 / D10)例外: 从真实 `.commands/*/config.toml` 经引擎加载取值 —— 只钉上限, 不钉当前数。

## 测试计划(每个测试函数一条)
- test_passthrough_keeps_middle_warn_lines: 全文透传 —— 检查表中段的 WARN 内容原样可见(有损摘要两版均已被推翻)
- test_passthrough_preserves_short_output: 短输出原样透传(两格缩进, 无别的加工)
- test_emit_no_truncation_note: 「略过 N 行 + show 怎么看全文」的提示不得出现
- test_conclusions_keep_only_conclusion_lines: 声明式静默只留结论行(N passed / TOTAL)
- test_pick_accepts_pack_qualified_id: 包路径限定写法(`包/子包.<task>` 与 `包.<task>`)与短 id 等价 —— 只认一种会在"看起来对"的另一种上 STOP
- test_pick_unknown_id_stops_with_howto: 未知 id → STOP 且提示里给出可解析的写法(不是只说"没有这个 task")
- test_list_footer_offers_expand_flag: list 页脚三项齐全(聚焦 / 展开二级 / 看单条)—— 二级默认折叠后, 调用方靠这一项知道怎么展开
- test_list_default_folds_tier2_per_pack: 默认视图一级带「何时用」、二级每包折成一行「二级 N 条: id …」(平铺初衷不变: 全部 id 仍可见)
- test_list_all_and_pack_path_expand_tier2: `--all` 与给包路径两种视图二级逐条展开, 与「没人标二级」时的平铺逐字相同
- test_list_cli_wires_expand_flag: 命令行接线 `list --all` → render 的展开开关; 不带开关走默认折叠
- test_default_view_tier1_count_within_cap: 防回潮守阵(第 3 批 / D10) —— 默认视图一级 ≤ 40 条(真实包树取值, 不钉死当前数)
- test_tier1_when_within_engine_limit: 防回潮守阵(第 3 批 / D10) —— 一级 when 字符数 ≤ 引擎 MAX_TIER1_WHEN(80), 二级不受此限
- test_retired_command_ids_absent_from_live_surface: 退役 id 守阵(第 4 批末次 / D9) —— 四族旧子命令与两条旧别名按「命令.子命令」整词边界扫非冻结面, 冻结件 + 五处精确白名单外零命中; 生成/缓存目录(.venv/node_modules/.pytest_cache/test-results 等)不属于活代码面, 与冻结件同口径剪枝; 合成探针验白名单不误报、真残留不漏报
- test_pick_family_hint_positive_and_negative: 旧 id 找不到且能确定是哪条族命令才给「族 -- 末段」(三段 id 去掉末段须恰是族命令; 两段 id 须所在包恰一条族命令); test.pkg.xyz 与混住包里拼错的 id 不给
- test_wrapper_bodies_are_platform_specific: POSIX 只给 `commands`, Windows 多一份 `commands.cmd`(cmd/PowerShell 按 PATHEXT 解析)
- test_wrapper_bodies_carry_ownership_marker: 两份内容都带归属标记 —— 没标记就不敢覆盖同名文件
- test_wrapper_cmd_body_is_batch_safe: `.cmd` 只留 ASCII、rem 行不含引号/括号/反引号(实测这三样会让批处理静默退出 2)
- test_wrapper_cmd_written_with_crlf_no_bom: `.cmd` 必须 CRLF 且无 BOM(LF 会被 cmd 拆错行)
- test_wrapper_write_is_idempotent: 重复安装 → "已是最新", 内容不变
- test_wrapper_write_refuses_foreign_file: 同名文件没有标记 → 停手不改; `--force` 才覆盖
- test_wrapper_repo_root_walk: 从深层子目录向上找到含 `.commands/` 的仓库根
- test_wrapper_path_dir_picks_dir_on_path: 只在**已在 PATH 上**的目录里装"项目无关"那份; 在 PATH 上但不存在则建出来
- test_wrapper_end_to_end_passes_args: 真跑一次生成的 wrapper —— 找到假引擎并把参数原样转过去(端到端)
- test_wrapper_bodies_freeze_uv_lock: 生成的 POSIX/Windows wrapper 调 uv run 带 UV_FROZEN=1 并摘掉互斥的 UV_LOCKED, 无裸 uv run
- test_child_env_freezes_uv_lock: 引擎子进程环境注入 UV_FROZEN=1、摘掉 UV_LOCKED; pack env 仍可覆盖
- test_decode_falls_back_to_local_codepage: 子进程按本地码页(GBK)输出中文时必须解出人话 —— 按 UTF-8 硬解会让"已生成 16 个索引"变一串 U+FFFD(2026-09-24 实测); 码页钉在 `_local_codepage` 接缝(cp936), 不随环境漂
- test_local_codepage_ignores_utf8_mode: 防回潮守阵(2026-09-25) —— 码页回退不得被 PYTHONUTF8=1 劫持成 utf-8(原生子进程仍按 ANSI 码页输出); 仅 win32 + UTF-8 模式下有判据
- test_decode_prefers_utf8: UTF-8 是首选(子进程已被强制), 不能被本地码页抢解
- test_decode_never_raises_on_garbage: 任意字节(含 None)都不抛 —— 解码失败不该让整条命令看起来失败
- test_shell_child_env_forces_utf8_stdio: 子进程环境必须带 PYTHONIOENCODING=utf-8 —— 否则 Windows 上 Python 子进程被管道接住时按 cp936 输出
- test_shell_injects_env_and_captures_bytes: `_shell` 真把 _CHILD_ENV 合并进子进程环境(pack env 仍可覆盖), 且按字节收输出(不再 text 模式硬解)
- test_shell_decodes_gbk_child_output: 子进程交回 GBK 字节(kb.index 实测形态)时, `_shell` 返回的文本必须可读
- test_shell_failure_keeps_rc: 非 0 退出码照旧传出去(解码改动不能吞掉失败)
- test_engine_flag_surface_has_both_quiet_flags: 引擎旗标面守阵 —— silent_success / quiet_ok 都在 TASK_KEYS 且从真实配置解析得出, 收录引导点名的两个旗标不能凭空消失(计划 26-12-10 第4步)
- test_usage_records_four_outcomes: 调用流水四类结局(成功 / 执行失败 / 前置失败 / 未知 id)各留一行, rc 记 0/1, 字段白名单不记参数
- test_usage_write_failure_does_not_change_run_output: 流水根目录不可写时 run 成功/失败的输出与退出码逐字不变, stderr 无新增
- test_usage_source_filtering: gate(skip 环境变量) / test(PYTEST_CURRENT_TEST) / human 照实记 source, usage 默认只数 human
- test_usage_zero_call_lists_full_tier_universe: 零调用一级/二级清单以当前 tier 全集为底, 有调用的那条不进清单
- test_usage_cross_repo_merge_and_natural_day_window: 跨 clone 合并计数, --by-repo 按仓库根哈希分组, 近 N 天按自然日边界(窗口外/test 源不计)
- test_usage_registered_tier2_without_touching_tier1_guard: usage 登记二级, 一级条数上限守卫原样保持
"""
from __future__ import annotations

import importlib.util
import json
import os
import re
import subprocess
import sys
from datetime import date, timedelta
from pathlib import Path

import pytest

ENGINE_DIR = Path(__file__).resolve().parents[2] / ".agents" / "skills" / "commands" / "scripts"


def _engine():
    """装载引擎入口(带缓存: 模块级 import 会往 sys.path 插它自己的目录, 只需一次)。"""
    if "cmd_engine" not in sys.modules:
        spec = importlib.util.spec_from_file_location("cmd_engine", ENGINE_DIR / "run.py")
        assert spec and spec.loader
        mod = importlib.util.module_from_spec(spec)
        sys.modules["cmd_engine"] = mod
        spec.loader.exec_module(mod)
    return sys.modules["cmd_engine"]


def _preflight_like_output() -> str:
    """预检形态: 12 行检查表(WARN 在中段) + 决策点指针 + 结论行。"""
    return "\n".join(
        [
            "预检结果(PASS / WARN / STOP):",
            "",
            "  [PASS] 外置配置  .commands/my-commit-flow/.my-commit-flow.toml",
            "  [PASS] 分支    当前 develop(探测/配置为 develop)",
            "  [WARN] 上游    origin/develop(期望 gitee/develop)",
            "  [PASS] 落后主线  与主线齐平(本地领先 0)",
            "  [WARN] 工作区   未暂存 6 个 / 已暂存 0 个",
            "  [PASS] 自动闸门  9 条全过 (共 21.6s)",
            "",
            "决策点指针(改代码 / 跑 git 前先读): memory-bank/pitfalls/git/_index.md",
            "",
            "无 STOP；2 项 WARN 需人工确认 —— 可以继续。",
        ]
    )


def test_passthrough_keeps_middle_warn_lines(capsys):
    """全文透传(2026-09-30 定调): 检查表中段的 WARN **内容**必须原样可见 —— 摘要的两版
    (只取末 N 行 / 末 N + 异常行 + 略过提示)都被实测推翻: 前者丢内容, 后者的提示逼调用方重跑或 show 返工"""
    _engine()._passthrough(_preflight_like_output())
    text = capsys.readouterr().out
    assert "[WARN] 上游" in text and "[WARN] 工作区" in text, "中段 WARN 行必须可见"
    assert "可以继续" in text, "结论行照旧保留"
    assert "略过" not in text, "全文透传没有省略, 也就没有提示"


def test_passthrough_preserves_short_output(capsys):
    """短输出原样透传: 只加两格缩进与去空行, 不做任何挑行"""
    _engine()._passthrough("第一行\n第二行")
    assert capsys.readouterr().out == "  第一行\n  第二行\n"


def test_emit_no_truncation_note(capsys):
    """「略过 N 行 + show 拿命令直接跑」的提示不得出现 —— 它会把 agent 调用方逼成
    show → 裸跑两步返工, 会话后期每步都是带全量历史的整轮请求(token 税, 2026-09-30 定调)"""
    _engine()._emit("\n".join(f"line {i}" for i in range(20)))
    out = capsys.readouterr().out
    assert "line 0" in out and "line 19" in out, "默认成功 = 全文透传, 首尾都在"
    assert "略过" not in out and "show " not in out


def test_conclusions_keep_only_conclusion_lines():
    """声明式静默(silent_success 任务): 成功只留结论行(N passed / TOTAL), 明细不上屏"""
    mod = _engine()
    out = "\n".join(
        [f"cov row {i:02d}"
         for i in range(10)] + ["1818 passed, 3 skipped, 6 warnings in 20.09s", "TOTAL 12504 914 4204 388 91%"]
    )
    picked = mod._conclusions(out)
    assert picked == ["1818 passed, 3 skipped, 6 warnings in 20.09s", "TOTAL 12504 914 4204 388 91%"]


def test_pick_accepts_pack_qualified_id():
    """包路径限定写法与短 id 等价 —— 文档/人习惯写全路径, list 里显示的是短 id"""
    mod = _engine()
    tree = mod.C.load_tree()
    assert mod._pick(tree, "my-commit-flow/ship.commit").id == "ship.commit"
    assert mod._pick(tree, "ship.commit").id == "ship.commit"
    assert mod._pick(tree, "my-commit-flow.sync").id == "my-commit-flow.sync"


def test_pick_unknown_id_stops_with_howto():
    """未知 id: STOP 且提示给出可解析的写法(否则调用方只能靠 list 逐级试)"""
    mod = _engine()
    tree = mod.C.load_tree()
    with pytest.raises(SystemExit) as exc:
        mod._pick(tree, "my-commit-flow/ship.pus")
    msg = str(exc.value)
    assert "没有这个 task" in msg and "ship.push" in msg and "包/子包.<task>" in msg


# ---------------------------------------------------------------- 分级视图 / 族提示(计划 26-12-06-2359 第 1 批)

FOOTER = "聚焦某包: list <包>   ·   展开二级: list --all   ·   看单条: show <id>"


def _tree_at(root: Path, files: dict[str, str]):
    """在临时目录里搭一棵合成包树, 用**引擎自己的加载器**加载 —— 不碰真实 .commands/。

    files = {相对 .commands/ 的路径: TOML}。只加载、只渲染, 从不执行里面的命令。
    """
    mod = _engine()
    for rel, text in files.items():
        path = root / ".commands" / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    return mod.C.load_tree(root)


def _cfg(name: str, tasks: str) -> str:
    """最小合法的包配置([pack] 必填项齐) + 若干 [tasks.*] 块。"""
    return f'[pack]\nname = "{name}"\nconfirmed = true\n{tasks}'


def _task(tid: str, extra: str = "") -> str:
    """一条吃参数的 run 型命令; `extra` 是 tier / pin / family 这类附加键。"""
    return f'\n[tasks."{tid}"]\nrun = ["echo <args>"]\nwhen = "{tid} 的何时用"\n{extra}\n'


def test_list_footer_offers_expand_flag():
    """list 页脚契约: 聚焦 / 展开二级 / 看单条三项齐全 —— 二级默认折叠后, 调用方靠页脚这一项知道怎么展开
    (真实包树, 只读)"""
    mod = _engine()
    out = mod.T.render(mod.C.load_tree())
    assert out.splitlines()[-1] == FOOTER


def test_list_default_folds_tier2_per_pack(tmp_path):
    """默认视图输出契约(计划 D3): 一级照常带「何时用」; 二级不逐条展开, 每个包折成一行「二级 N 条: id …」——
    一次 list 仍看得到全部 id(平铺的初衷不变), 但不再为低频命令付整行"""
    mod = _engine()
    tasks = _task("demo.top", "pin = true") + _task("demo.alpha", "tier = 2") + _task("demo.beta", "tier = 2")
    out = mod.T.render(_tree_at(tmp_path, {"demo/config.toml": _cfg("demo", tasks)}))
    lines = out.splitlines()
    assert any(ln.startswith("  * demo.top") and ln.endswith("demo.top 的何时用") for ln in lines)
    assert [ln for ln in lines if ln.startswith("  二级 ")] == ["  二级 2 条: demo.alpha demo.beta"]
    assert not any(ln.startswith("    demo.alpha") or ln.startswith("    demo.beta") for ln in lines)
    assert out.count("的何时用") == 1  # 二级的「何时用」不上屏(细节 show 看)
    assert lines[-1] == FOOTER


def test_list_all_and_pack_path_expand_tier2(tmp_path):
    """展开契约: `--all`(show_all) 与给包路径两种视图下二级逐条展开, 且与「没人标二级」时的平铺逐字相同
    (隐藏不等于删除: 展开后就是改造前的样子)"""
    mod = _engine()
    tagged = _cfg("demo", _task("demo.top") + _task("demo.low", "tier = 2"))
    tree = _tree_at(tmp_path / "tagged", {"demo/config.toml": tagged})
    flat = _tree_at(tmp_path / "untagged", {"demo/config.toml": _cfg("demo", _task("demo.top") + _task("demo.low"))})
    expanded = mod.T.render(tree, show_all=True)
    assert expanded == mod.T.render(flat)
    assert any(ln.startswith("    demo.low") and ln.endswith("demo.low 的何时用") for ln in expanded.splitlines())
    focused = mod.T.render(tree, "demo")
    assert any(ln.startswith("  demo.low") for ln in focused.splitlines())  # 聚焦视图: 缩进为 0, 二级照样展开
    assert focused.splitlines()[-1] == FOOTER


def test_list_cli_wires_expand_flag(tmp_path, monkeypatch, capsys):
    """命令行接线: `list --all` 把展开开关送到 render; 不带开关走默认折叠视图"""
    mod = _engine()
    tree = _tree_at(tmp_path, {"demo/config.toml": _cfg("demo", _task("demo.top") + _task("demo.low", "tier = 2"))})
    monkeypatch.setattr(mod.C, "load_tree", lambda: tree)
    monkeypatch.setattr(mod, "_utf8_self_stdio", lambda *a, **k: None)  # 不动本测试进程的 stdio
    assert mod.main(["list"]) == 0
    assert "  二级 1 条: demo.low" in capsys.readouterr().out
    assert mod.main(["list", "--all"]) == 0
    out = capsys.readouterr().out
    assert "    demo.low" in out and "二级 1 条" not in out and out.splitlines()[-1] == FOOTER


# ---------------------------------------------------------------- 防回潮守卫(计划 26-12-06-2359 第 3 批 / D10)

MAX_TIER1_TASKS = 40  # 默认视图一级条数上限(计划 D10); 引擎没有同名常量, 守卫在此钉住


def _default_view_tier1():
    """默认 list 视图真正逐条铺出的一级任务: 与 T.render 同口径 —— 整包禁用的子树不铺。

    数据来自真实 `.commands/*/config.toml`(经引擎 C.load_tree 加载), 不硬编码当前取值。
    """
    mod = _engine()
    tree = mod.C.load_tree()
    out = []
    stack = [p for p in tree.packs.values() if p.enabled]
    while stack:
        pack = stack.pop()
        out += [t for t in pack.tasks.values() if t.tier == mod.C.TIER1]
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
    mod = _engine()
    limit = mod.C.MAX_TIER1_WHEN
    longest = max(((len(t.when), t.id) for t in _default_view_tier1()), default=(0, ""))
    assert longest[0] > 0, "一级任务都没有 when —— 守卫失去意义"
    assert longest[0] <= limit, f"一级 {longest[1]} 的 when 长 {longest[0]}, 超过引擎上限 {limit}"


# ---------------------------------------------------------------- 退役 id 守卫(计划 26-12-06-2359 第 4 批末次 / D9)

# 只豁免下方 RETIRED_ID_LITERALS_BEGIN/END 之间的测试字面量声明, 不豁免本文件其它正文
_LITERALS_BEGIN = "# RETIRED_ID_LITERALS_BEGIN"
_LITERALS_END = "# RETIRED_ID_LITERALS_END"

# RETIRED_ID_LITERALS_BEGIN
RETIRED_COMMAND_IDS = (
    "real.seed.list",
    "real.seed.rm",
    "real.seed.clean",
    "mutants.setup",
    "mutants.run",
    "mutants.report",
    "mutants.verify",
    "mutants.gremlins",
    "mutants.status",
    "release.suggest",
    "release.bump",
    "release.build",
    "release.merge",
    "release.ci-gate",
    "release.tag",
    "release.page",
    "review.lane.manifest",
    "review.lane.claim",
    "review.lane.start",
    "review.lane.verify",
    "review.lane.batch",
    "review.lane.done",
    "review.lane.smoke",
    "test.ascii-full",
    "dev.e2e-check",
)
_SELF_TEST_ALLOWED_LINES = frozenset(
    {
        'msg = stop("real.seed.list")  # 三段: 去掉末段 = real.seed',
        'assert "没有这个 task: real.seed.list" in msg',
        'msg = stop("mutants.run")  # 两段: mutants 包里恰有一条族命令',
    }
)
_EXACT_ALLOWED_FILES = (
    (".agents/skills/commands/references/howto-add-command.md", 22, "real.seed.list"),
    (".agents/skills/commands/scripts/run.py", 265, "real.seed.list"),
    (".commands/mutants/references/why.md", 183, "mutants.run"),
)
# RETIRED_ID_LITERALS_END

_RETIRED_ID_RE = re.compile(
    r"(?<![A-Za-z0-9_.-])(?:" + "|".join(re.escape(tid) for tid in RETIRED_COMMAND_IDS) + r")(?![A-Za-z0-9_.-])"
)
_FROZEN_ROOT_DIRS = (".git", ".review-cache")
_FROZEN_MB_DIRS = ("tasks", "plans", "reports", "issues", "active-context")
_FROZEN_MB_TESTING_DIRS = ("real-baselines", "baselines")
_FROZEN_FILE = "HANDOFF-commands-surface-slim.md"
# 生成/缓存目录不是活代码面: 里面的退役 id 只是历史产物副本, 扫它们只会让闸门吃机器 IO。
_GENERATED_DIRS = frozenset(
    {
        ".pytest_cache",
        ".test-reports",
        ".venv",
        "node_modules",
        "playwright-report",
        "test-results",
        "__pycache__",
        ".mypy_cache",
        ".ruff_cache",
        ".hypothesis",
        ".tox",
        "htmlcov",
        "dist",
        "build",
    }
)
_SELF_TEST_FILE = "tests/unit/test_commands_engine.py"
_SKILL_TEST_FILE = ".agents/skills/commands/scripts/test_engine.py"
# 641-648 = 合成探针里的八行; 754-763/765-768 = 真实 test_engine.py 同八行 + quiet_ok 用例新增的六行
# (S2 宿主钩子在 test_engine.py 前部加了测试计划清单行, 原文行号整体下移; 修复轮补 5 条用例后再次下移 5 行,
# r2 修复轮再补 3 条用例后继续下移 3 行)。
_SKILL_TEST_ALLOWED_LINES = {
    *range(641, 649),  # 合成探针固定行段(探针固定写 640 空行, 与真实文件行号无关, 649 留给必须命中的那行)
    *range(766, 775),  # test_engine.py 族提示用例内的已知字面量(766-774, 随本轮 +5 行偏移同步)
}
# 拍板 A: 两处契约测试之外的三处说明/历史文件只豁免已知字面量所在行(路径, 行号) -> 字面量, 原文一字不改
_EXACT_FILE_ALLOWLIST = {(path, lineno): tid for path, lineno, tid in _EXACT_ALLOWED_FILES}


def _is_generated_dir(name: str) -> bool:
    """生成/缓存目录按目录名剪枝(活代码面不含这些派生产物)。"""
    return name in _GENERATED_DIRS or name.endswith(".egg-info")


def _is_frozen_rel(rel: Path) -> bool:
    """冻结面按相对路径剪枝: 历史档案与评审缓存/仓库元数据都不进扫描。"""
    parts = rel.parts
    if not parts:
        return False
    if parts[0] in _FROZEN_ROOT_DIRS:
        return True
    if len(parts) == 1 and parts[0] == _FROZEN_FILE:
        return True
    if parts[0] == "memory-bank":
        if len(parts) >= 2 and parts[1] in _FROZEN_MB_DIRS:
            return True
        if len(parts) >= 3 and parts[1] == "testing" and parts[2] in _FROZEN_MB_TESTING_DIRS:
            return True
    return False


def _allowed_literal(rel: Path, lineno: int, line: str, tid: str) -> bool:
    """白名单只认两处契约测试的指定字面量行与三处说明文件的已知字面量行; 不按文件名整体放行。"""
    posix = rel.as_posix()
    if _EXACT_FILE_ALLOWLIST.get((posix, lineno)) == tid:
        return True
    if posix == _SELF_TEST_FILE:
        return line.strip() in _SELF_TEST_ALLOWED_LINES
    if posix == _SKILL_TEST_FILE:
        return lineno in _SKILL_TEST_ALLOWED_LINES
    return False


def _retired_id_hits(root: Path) -> list[tuple[str, int, str]]:
    """返回 (相对路径, 行号, 命中 id); 整词边界 + 冻结/生成目录剪枝 + 精确白名单。"""
    root = root.resolve()
    hits: list[tuple[str, int, str]] = []
    for dirpath, dirnames, filenames in os.walk(root, topdown=True):
        rel_dir = Path(dirpath).relative_to(root)
        dirnames[:] = sorted(
            d for d in dirnames if not _is_frozen_rel(rel_dir / d) and not _is_generated_dir(d)
            # `.codebuddy/skills/*` 是指向 `.agents/skills/*` 的 junction: 跟着走会把同一文件当两处残留
            and not (Path(dirpath) / d).is_symlink() and not (Path(dirpath) / d).is_junction()
        )
        for filename in sorted(filenames):
            rel = rel_dir / filename
            if _is_frozen_rel(rel):
                continue
            if (Path(dirpath) / filename).is_symlink():
                continue
            try:
                raw = (Path(dirpath) / filename).read_bytes()
            except OSError:
                continue
            if b"\x00" in raw:
                continue
            try:
                text = raw.decode("utf-8")
            except UnicodeDecodeError:
                continue
            marked = False
            for lineno, line in enumerate(text.splitlines(), 1):
                stripped = line.strip()
                if rel.as_posix() == _SELF_TEST_FILE:
                    if stripped == _LITERALS_BEGIN:
                        marked = True
                        continue
                    if stripped == _LITERALS_END:
                        marked = False
                        continue
                    if marked:
                        continue
                for found in _RETIRED_ID_RE.finditer(line):
                    tid = found.group(0)
                    if _allowed_literal(rel, lineno, line, tid):
                        continue
                    hits.append((rel.as_posix(), lineno, tid))
    return hits


def test_retired_command_ids_absent_from_live_surface(tmp_path):
    """退役 id 不得出现在非冻结面(D9): 按「命令.子命令」整词边界判定, 冻结档案与五处白名单外零命中。

    合成探针同时验四件事: 五处精确白名单字面量不误报、边界近似串不算命中、真残留与白名单外的越界行都漏不掉、
    生成缓存目录剪枝不误吞手写脚本目录(tmp-analysis)。
    """
    probe = tmp_path / "probe"
    self_test = probe / _SELF_TEST_FILE
    self_test.parent.mkdir(parents=True)
    # RETIRED_ID_LITERALS_BEGIN
    self_test.write_text(
        "\n".join(
            [
                _LITERALS_BEGIN,
                'RETIRED_COMMAND_IDS = ("real.seed.list", "mutants.run", "review.lane.claim")',
                _LITERALS_END,
                'msg = stop("real.seed.list")  # 三段: 去掉末段 = real.seed',
                'assert "没有这个 task: real.seed.list" in msg',
                'msg = stop("mutants.run")  # 两段: mutants 包里恰有一条族命令',
                'print("real.seed.list")  # 白名单外的同文件行, 必须命中',
            ]
        ) + "\n",
        encoding="utf-8",
    )
    skill_test = probe / _SKILL_TEST_FILE
    skill_test.parent.mkdir(parents=True)
    skill_lines = [""] * 640 + [
        'msg = _pick_stop(tree, "real.seed.list")',
        'assert "[STOP] 没有这个 task: real.seed.list" in msg',
        'assert hints("real.seed.list") == ["族命令: commands run real.seed -- list"]',
        'assert hints("real.seed.rm.extra") == []  # 去掉末段是 real.seed.rm, 不是族命令',
        'assert hints("review.lane.claim") == ["族命令: commands run review.lane -- claim"]',
        'assert hints("real/real.seed.list") == ["族命令: commands run real.seed -- list"]',
        'assert hints("mutants.run") == ["族命令: commands run mutants.step -- run"]',
        'assert hints("review.pack") == ["族命令: commands run review.lane -- pack"]',
        'print("mutants.run")  # 白名单行号之外, 必须命中',
    ]
    skill_test.write_text("\n".join(skill_lines) + "\n", encoding="utf-8")
    for rel, lineno, tid in _EXACT_ALLOWED_FILES:
        allowed = probe / rel
        allowed.parent.mkdir(parents=True, exist_ok=True)
        lines = [""] * (lineno - 1) + [f"示例: {tid}", f'print("{tid}")  # 白名单行号之外, 必须命中']
        allowed.write_text("\n".join(lines) + "\n", encoding="utf-8")
    (probe / "src/auto_qb").mkdir(parents=True)
    (probe / "src/auto_qb/demo.py").write_text("run = 'release.tag'\n", encoding="utf-8")
    (probe / "src/auto_qb/decoy.py").write_text(
        "\n".join(
            [
                'a = "release.tagging"',  # 后向字母
                'b = "my.release.tag"',  # 前向点号
                'c = "release.tag_extra"',  # 后向下划线
                'd = "real.seed.listing"',  # 后向字母
                'e = "xrelease.tag"',  # 前向字母
                'f = "1release.tag"',  # 前向数字
                'g = "_release.tag"',  # 前向下划线
                'h = "release.tag1"',  # 后向数字
                'i = "release.tag.x"',  # 后向点号
                'j = "release.tag-x"',  # 后向连字符
                'k = "-release.tag"',  # 前向连字符
            ]
        ) + "\n",
        encoding="utf-8",
    )
    for rel, tid in (
        ("memory-bank/tasks/old.md", "real.seed.clean"),
        ("memory-bank/plans/old.md", "mutants.status"),
        ("memory-bank/reports/old.md", "release.build"),
        ("memory-bank/issues/old.md", "review.lane.done"),
        ("memory-bank/active-context/old.md", "test.ascii-full"),
        ("memory-bank/testing/real-baselines/old.md", "dev.e2e-check"),
        ("memory-bank/testing/baselines/old.md", "mutants.gremlins"),
        (_FROZEN_FILE, "real.seed.rm"),
        (".review-cache/old.json", "review.lane.smoke"),
        (".git/COMMIT_EDITMSG", "release.page"),
    ):
        frozen = probe / rel
        frozen.parent.mkdir(parents=True, exist_ok=True)
        frozen.write_text(tid + "\n", encoding="utf-8")
    # 生成缓存目录剪枝边界: .pytest_cache 残留不算活代码面; tmp-analysis 是手写脚本目录, 必须仍被扫到。
    generated = probe / ".pytest_cache"
    generated.mkdir(parents=True)
    (generated / "old.md").write_text("release.page\n", encoding="utf-8")
    handwritten = probe / "tmp-analysis"
    handwritten.mkdir(parents=True)
    (handwritten / "handwritten.py").write_text("mutants.run\n", encoding="utf-8")
    # RETIRED_ID_LITERALS_END

    probe_hits = [(path, lineno) for path, lineno, _ in _retired_id_hits(probe)]
    assert probe_hits == [
        (".agents/skills/commands/references/howto-add-command.md", 23),
        (".agents/skills/commands/scripts/run.py", 266),
        (_SKILL_TEST_FILE, 649),
        (".commands/mutants/references/why.md", 184),
        ("src/auto_qb/demo.py", 1),
        (_SELF_TEST_FILE, 7),
        ("tmp-analysis/handwritten.py", 1),
    ], f"白名单/边界/冻结面探针异常: {probe_hits}"

    repo = Path(__file__).resolve().parents[2]
    hits = _retired_id_hits(repo)
    assert not hits, "退役 id 出现在非冻结面: " + ", ".join(f"{path}:{lineno} {tid}" for path, lineno, tid in hits[:20])


def test_pick_family_hint_positive_and_negative(tmp_path):
    """族提示契约(计划 D9/D20): 旧 id 找不到时, 能确定是哪条族命令就在停手行直接给出「commands run <族> -- <末段>」,
    判不准就不给 —— 三段 id 去掉末段须恰是族命令, 两段 id 须所在包恰有一条族命令; test.pkg.xyz 与混住包里拼错的 id
    (review.findings.count)都不会被配上别的族"""
    mod = _engine()
    packs = {
        "real": _task("real.seed", "family = true") + _task("real.run"),
        "mutants": _task("mutants.step", "family = true") + _task("mutants.why"),
        "review": _task("review.lane", "family = true") + _task("review.findings.counts"),
        "test": _task("test.pkg") + _task("test.one"),
    }
    files = {f"{name}/config.toml": _cfg(name, tasks) for name, tasks in packs.items()}
    tree = _tree_at(tmp_path, files)

    def stop(name):
        with pytest.raises(SystemExit) as exc:
            mod._pick(tree, name)
        return str(exc.value)

    msg = stop("real.seed.list")  # 三段: 去掉末段 = real.seed
    assert "没有这个 task: real.seed.list" in msg
    assert "  族命令: commands run real.seed -- list" in msg
    msg = stop("mutants.run")  # 两段: mutants 包里恰有一条族命令
    assert "  族命令: commands run mutants.step -- run" in msg
    msg = stop("review.findings.count")  # 混住包里拼错的 id: 不许配 review.lane -- count
    assert "没有这个 task: review.findings.count" in msg and "族命令" not in msg
    msg = stop("test.pkg.xyz")  # 包里没有族命令
    assert "没有这个 task: test.pkg.xyz" in msg and "族命令" not in msg and "test.pkg -- xyz" not in msg


# ---------------------------------------------------------------- wrapper


def _wrapper():
    """装载 wrapper 生成器(与引擎同目录, 同样按路径装载)。"""
    if "cmd_wrapper" not in sys.modules:
        spec = importlib.util.spec_from_file_location("cmd_wrapper", ENGINE_DIR / "install_wrapper.py")
        assert spec and spec.loader
        mod = importlib.util.module_from_spec(spec)
        sys.modules["cmd_wrapper"] = mod
        spec.loader.exec_module(mod)
    return sys.modules["cmd_wrapper"]


def test_wrapper_bodies_are_platform_specific():
    """Windows 两种都给(`commands` 给 Git Bash, `commands.cmd` 给 cmd/PowerShell); POSIX 只要 `commands`"""
    assert set(_wrapper().bodies("posix")) == {"commands"}
    assert set(_wrapper().bodies("nt")) == {"commands", "commands.cmd"}


def test_wrapper_bodies_carry_ownership_marker():
    """两份内容都带归属标记 —— 没有它就不敢覆盖目标位置的同名文件"""
    for text in _wrapper().bodies("nt").values():
        assert _wrapper().MARK in text


def test_wrapper_cmd_body_is_batch_safe():
    """`.cmd`: 全 ASCII; rem 行不含引号/括号/反引号 —— 带这些字符的版本实测静默退出 2 且无输出"""
    body = _wrapper().bodies("nt")["commands.cmd"]
    assert all(ord(ch) < 128 for ch in body), "cmd 按 OEM 码页读批处理, 非 ASCII 会变 mojibake"
    for line in body.splitlines():
        if line.strip().lower().startswith("rem"):
            assert not set(line) & {'"', "`", "(", ")"}, f"rem 行含批处理敏感字符: {line}"
    assert "exit /b 2" in body, "找不到仓库根/引擎时必须有非 0 退出码"


def test_wrapper_cmd_written_with_crlf_no_bom(tmp_path):
    """`.cmd` 必须 CRLF 且无 BOM —— LF 会被 cmd 拆错行(报 'exist 不是内部或外部命令')"""
    mod = _wrapper()
    target = tmp_path / "commands.cmd"
    mod.write_one(target, mod.bodies("nt")["commands.cmd"], dry_run=False, force=False)
    raw = target.read_bytes()
    assert b"\r\n" in raw and raw.count(b"\n") == raw.count(b"\r\n"), "必须整篇 CRLF"
    assert raw[:3] != b"\xef\xbb\xbf", "带 BOM 的批处理会被 cmd 拒"


def test_wrapper_write_is_idempotent(tmp_path):
    """重复安装: 第二次报"已是最新", 不重写、不报错"""
    mod = _wrapper()
    target = tmp_path / "commands"
    text = mod.bodies("posix")["commands"]
    assert "已写入" in mod.write_one(target, text, dry_run=False, force=False)
    assert "已是最新" in mod.write_one(target, text, dry_run=False, force=False)
    assert target.read_text(encoding="utf-8") == text


def test_wrapper_write_refuses_foreign_file(tmp_path):
    """目标已存在且不是本脚本生成的 → 停手(不覆盖别人的同名文件); --force 才动"""
    mod = _wrapper()
    target = tmp_path / "commands"
    target.write_text("#!/bin/sh\necho 别人的脚本\n", encoding="utf-8")
    result = mod.write_one(target, mod.bodies("posix")["commands"], dry_run=False, force=False)
    assert "[STOP]" in result and "别人的脚本" in target.read_text(encoding="utf-8")
    assert "已写入" in mod.write_one(target, mod.bodies("posix")["commands"], dry_run=False, force=True)
    assert mod.MARK in target.read_text(encoding="utf-8")


def test_wrapper_bodies_freeze_uv_lock():
    """wrapper 调 uv run 必须带 frozen 语义: 不重解析/不改写 uv.lock, 并摘掉互斥的 UV_LOCKED"""
    mod = _wrapper()
    posix = mod.bodies("posix")["commands"]
    nt = mod.bodies("nt")["commands.cmd"]
    assert "UV_FROZEN=1" in posix
    assert "unset UV_LOCKED" in posix
    assert "UV_FROZEN=1" in nt
    assert 'set "UV_LOCKED="' in nt
    # POSIX: 行内赋值守卫; Windows: 前置 set 导出后再跑 uv run
    for i, line in enumerate(posix.splitlines()):
        if "uv run" in line:
            assert "UV_FROZEN=1" in line, f"posix 裸 uv run 未冻结: {line}"
    nt_lines = nt.splitlines()
    for i, line in enumerate(nt_lines):
        if "uv run" in line:
            head = "\n".join(nt_lines[:i])
            assert 'set "UV_FROZEN=1"' in head, f"nt uv run 前未导出 UV_FROZEN: {line}"
            assert 'set "UV_LOCKED="' in head, f"nt uv run 前未摘 UV_LOCKED: {line}"


def test_child_env_freezes_uv_lock(monkeypatch):
    """引擎子进程环境注入 UV_FROZEN=1 并摘掉 UV_LOCKED; pack env 仍可覆盖"""
    mod = _engine()
    monkeypatch.setenv("UV_LOCKED", "1")
    env = mod._child_env({"PACK_MARKER": "kb"})
    assert env["UV_FROZEN"] == "1"
    assert "UV_LOCKED" not in env
    assert env["PACK_MARKER"] == "kb"
    # pack env 可以覆盖冻结(显式放开)
    assert mod._child_env({"UV_FROZEN": ""})["UV_FROZEN"] == ""


# ---------------------------------------------------------------- 子进程编码


def test_decode_falls_back_to_local_codepage(monkeypatch):
    """回归守阵(2026-09-24 实测): 子进程按本地码页(GBK)输出中文时, 必须解出人话而非 U+FFFD

    码页钉在 `_local_codepage` 接缝上 —— 守阵的主体是"回退链拿到 cp936 时解得动人",
    不是"当前机器恰好是中文 Windows"(平台差异一律 monkeypatch 固定, 见
    kb.pit show patching-windows-linux-ci-linux-ci-4); 环境免疫由 test_local_codepage_ignores_utf8_mode 单独守。
    """
    mod = _engine()
    monkeypatch.setattr(mod, "_local_codepage", lambda: "cp936")
    raw = "已生成 16 个索引".encode("gbk")
    assert mod._decode(raw) == "已生成 16 个索引"
    assert "\ufffd" not in mod._decode(raw)


def test_local_codepage_ignores_utf8_mode():
    """防回潮守阵(2026-09-25): 码页回退不得吃 Python 的 UTF-8 模式 —— 原生子进程仍按 ANSI 码页输出

    PYTHONUTF8=1 会把 locale.getpreferredencoding(False) 劫持成 'utf-8', 回退若写它,
    GBK 字节两轮全解不动、静默落 replace 变 U+FFFD(本工具 shell 恒红的根因)。
    判据只在危险形态(win32 + UTF-8 模式)下成立, 其余环境两种写法同值, 跳过。
    """
    mod = _engine()
    if sys.platform != "win32" or not sys.flags.utf8_mode:
        pytest.skip("仅 win32 + PYTHONUTF8=1 环境有判据(非 UTF-8 模式下回退值相同)")
    assert mod._local_codepage() != "utf-8"


def test_decode_prefers_utf8():
    """UTF-8 是首选: 子进程已被强制 UTF-8, 不能被本地码页抢解成乱码"""
    mod = _engine()
    text = "更新 memory-bank/tasks/_index.md"
    assert mod._decode(text.encode("utf-8")) == text


def test_decode_never_raises_on_garbage():
    """任意字节(含 None)都不抛 —— 解码失败不该让整条命令看起来失败了"""
    mod = _engine()
    assert mod._decode(None) == ""
    assert mod._decode(b"\xff\xfe\x00\x81") != ""


def test_shell_child_env_forces_utf8_stdio():
    """子进程环境必须带 PYTHONIOENCODING=utf-8 —— Windows 上管道接住的 Python 子进程默认按 cp936 输出"""
    assert _engine()._CHILD_ENV.get("PYTHONIOENCODING") == "utf-8"


class _FakeProc:
    """假子进程: 提供 `_shell` 要读的属性(Popen 形态 —— pid / communicate / returncode)。

    ! 形态随实现走: `_shell` 已不用 `subprocess.run`, 改为 `Popen` 拿 pid 才能在超时点
    **杀整棵进程树**(2026-10-08)。假对象不同步改就会"看起来在测、其实真起子进程"。
    """
    def __init__(self, stdout: bytes, stderr: bytes = b"", returncode: int = 0):
        self.pid = 4242
        self._stdout, self._stderr, self.returncode = stdout, stderr, returncode

    def communicate(self, timeout=None):
        return self._stdout, self._stderr


def _patch_run(monkeypatch, proc: _FakeProc) -> dict:
    """换掉 subprocess.Popen 并回传收到的参数 —— **进程内**验证接线。

    本项目测试禁止真起外部进程(`tests/sidefx.py` 的 POPEN 记账会判越界), 所以
    "子进程给了什么字节"由假对象直接给, 反而比真跑更好控制。
    """
    mod = _engine()
    seen: dict = {}

    def fake(cmd, **kwargs):
        seen["cmd"] = cmd
        seen.update(kwargs)
        return proc

    monkeypatch.setattr(mod.subprocess, "Popen", fake)
    return seen


def test_shell_injects_env_and_captures_bytes(monkeypatch):
    """接线守阵: 注入 _CHILD_ENV(pack env 仍可覆盖), 并按**字节**收输出。"""
    seen = _patch_run(monkeypatch, _FakeProc(b"ok"))
    ok, out = _engine()._shell("python x.py", 5, env={"CMD_PACK": "kb"})
    assert ok and out == "ok"
    assert seen["env"]["PYTHONIOENCODING"] == "utf-8", "子进程必须被强制 UTF-8 stdio"
    assert seen["env"]["CMD_PACK"] == "kb", "包自己的环境变量不能被引擎覆盖"
    assert not seen.get("text") and not seen.get("encoding"), "按字节收, 解码交给 _decode 兜底"


def test_shell_decodes_gbk_child_output(monkeypatch):
    """回归守阵(2026-09-24 实测形态): 子进程交回 GBK 字节时, 返回文本必须可读而非 U+FFFD"""
    mod = _engine()
    monkeypatch.setattr(mod, "_local_codepage", lambda: "cp936")
    _patch_run(
        monkeypatch,
        _FakeProc("已生成 16 个索引\n".encode("gbk"), "更新 memory-bank/tasks/_index.md\n".encode("gbk")),
    )
    ok, out = _engine()._shell("python gen_index.py", 5)
    assert ok
    assert "已生成 16 个索引" in out and "更新 memory-bank/tasks/_index.md" in out
    assert "\ufffd" not in out, "按 UTF-8 硬解 GBK 字节会得到一串 U+FFFD"


def test_shell_failure_keeps_rc(monkeypatch):
    """非 0 退出码照旧传出去 —— 解码改动不能把失败吞成成功"""
    _patch_run(monkeypatch, _FakeProc("boom\n".encode("gbk"), returncode=1))
    ok, out = _engine()._shell("python fail.py", 5)
    assert not ok and "boom" in out


def test_wrapper_repo_root_walk(tmp_path):
    """从深层子目录向上找含 `.commands/` 的仓库根 —— wrapper 运行期用的是同一判据"""
    mod = _wrapper()
    root = tmp_path / "proj"
    (root / ".commands" / "demo").mkdir(parents=True)
    deep = root / "src" / "pkg" / "sub"
    deep.mkdir(parents=True)
    assert mod.repo_root(deep) == root
    assert mod.repo_root(tmp_path) is None, "不在项目里必须返回 None(而不是瞎猜一个根)"


def test_wrapper_path_dir_picks_dir_on_path(tmp_path, monkeypatch):
    """只在**已在 PATH 上**的目录里装"项目无关"那份; 在 PATH 上但不存在 → 建出来"""
    mod = _wrapper()
    monkeypatch.setattr(Path, "home", staticmethod(lambda: tmp_path))
    absent = tmp_path / "bin"
    got, note = mod.path_dir({"PATH": str(absent)})
    assert got == absent and absent.is_dir(), "在 PATH 上但不存在 → 建出来"
    assert "新建" in note
    got, note = mod.path_dir({"PATH": str(absent)})
    assert got == absent and "已在 PATH 上" in note
    got, note = mod.path_dir({"PATH": str(tmp_path / "elsewhere")})
    assert got is None and "不在 PATH 上" in note


def test_wrapper_end_to_end_passes_args(tmp_path):
    """端到端: 生成的 wrapper 真跑一次 —— 向上找到假仓库根 → 找到假引擎 → 参数原样转过去

    这是这个功能的**核心承诺**(`commands run <task>` 真的可敲), 所以按平台跑真脚本:
    POSIX 直接 exec sh; Windows 经 shell 跑 `.cmd`(CreateProcess 不认 shebang)。
    """
    mod = _wrapper()
    root = tmp_path / "proj"
    engine = root / ".agents" / "skills" / "commands" / "scripts" / "run.py"
    engine.parent.mkdir(parents=True)
    (root / ".commands" / "demo").mkdir(parents=True)
    engine.write_text("import sys\nprint('STUB', *sys.argv[1:])\n", encoding="utf-8")
    names = mod.bodies(os.name)
    for name, text in names.items():
        mod.write_one(root / name, text, dry_run=False, force=False)

    if os.name == "nt":
        proc = subprocess.run(
            f'"{root / "commands.cmd"}" show demo.x',
            cwd=str(root),
            shell=True,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace"
        )
    else:
        proc = subprocess.run(
            [str(root / "commands"), "show", "demo.x"],
            cwd=str(root),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace"
        )
    assert proc.returncode == 0, proc.stderr
    assert "STUB show demo.x" in proc.stdout, "参数必须原样转发给引擎"

    # 从子目录调用也要能找到仓库根(项目无关那份靠的就是这个)
    sub = root / "src"
    sub.mkdir()
    if os.name == "nt":
        proc = subprocess.run(
            f'"{root / "commands.cmd"}" list',
            cwd=str(sub),
            shell=True,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace"
        )
    else:
        proc = subprocess.run(
            [str(root / "commands"), "list"],
            cwd=str(sub),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace"
        )
    assert proc.returncode == 0 and "STUB list" in proc.stdout


# ---------------------------------------------------------------- 成功静默旗标面(计划 26-12-10-1112 第 4 步 / D7)


def test_engine_flag_surface_has_both_quiet_flags():
    """引擎旗标面守阵: 收录引导要求声明的 silent_success / quiet_ok 都在 TASK_KEYS 且能从真实配置解析。

    两个旗标是「成功静默分类」的落点, 少一个引导里点名的声明式配置就成了空话; 从真实包树取值,
    不钉当前哪条命令设了旗标以外的细节。
    """
    mod = _engine()
    assert {"silent_success", "quiet_ok"} <= mod.C.TASK_KEYS
    tree = mod.C.load_tree()
    assert tree.tasks["test.full"].silent_success is True
    assert tree.tasks["kb.check"].quiet_ok is True


# ---------------------------------------------------------------- 本地调用流水(计划 26-12-12-1315)


def _usage_cfg() -> str:
    """合成包树: 成功 / 执行失败 / 前置失败三条, 子进程由假 _shell 接管。"""
    return _cfg(
        "demo",
        '\n[tasks."demo.ok"]\nrun = ["echo OK"]\nwhen = "ok"\n'
        '\n[tasks."demo.fail"]\nrun = ["echo FAIL"]\nwhen = "fail"\n'
        '\n[tasks."demo.pre"]\nrun = ["echo PRE_OK"]\nwhen = "pre"\nrequires = ["echo GATE"]\n',
    )


def _usage_setup(monkeypatch, tmp_path, cfg: str | None = None):
    """临时目录合成包树 + 临时流水根 + 固定仓库根; 不碰真实 ~/.auto-qb 与真实 .commands/。"""
    mod = _engine()
    tree = _tree_at(tmp_path, {"demo/config.toml": cfg or _usage_cfg()})
    repo = tmp_path / "repo"
    repo.mkdir(exist_ok=True)
    usage_root = tmp_path / "usage"
    monkeypatch.setattr(mod.C, "load_tree", lambda: tree)
    monkeypatch.setattr(mod.C, "find_root", lambda: repo)
    monkeypatch.setattr(mod, "_utf8_self_stdio", lambda *a, **k: None)
    monkeypatch.setenv(mod.USAGE_DIR_ENV, str(usage_root))
    monkeypatch.delenv(mod.USAGE_SKIP_ENV, raising=False)
    return mod, tree, repo, usage_root


def _patch_usage_shell(monkeypatch, mod) -> None:
    def fake(cmd, timeout, env=None):
        if cmd == "echo GATE":
            return False, "前置炸了"
        if cmd == "echo FAIL":
            return False, "boom"
        return True, "ok"

    monkeypatch.setattr(mod, "_shell", fake)


def _usage_lines(root: Path, repo: str) -> list[dict]:
    path = root / repo / (date.today().isoformat() + ".jsonl")
    return [json.loads(ln) for ln in path.read_text(encoding="utf-8").splitlines() if ln.strip()]


def _write_usage_line(root: Path, repo: str, day: date, task: str, source: str = "human") -> None:
    target = root / repo / (day.isoformat() + ".jsonl")
    target.parent.mkdir(parents=True, exist_ok=True)
    rec = {"ts": day.isoformat() + "T00:00:00+08:00", "task": task, "rc": 0, "ms": 1, "repo": repo, "source": source}
    with target.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(rec, ensure_ascii=False) + "\n")


def test_usage_records_four_outcomes(monkeypatch, tmp_path):
    """dispatch 钩子覆盖四类结局: 成功 / 执行失败 / 前置失败 / 未知 id(SystemExit)各一行, rc 正确。"""
    mod, _tree, repo, usage_root = _usage_setup(monkeypatch, tmp_path)
    _patch_usage_shell(monkeypatch, mod)
    assert mod.main(["run", "demo.ok"]) == 0
    assert mod.main(["run", "demo.fail"]) == mod.FAILED
    assert mod.main(["run", "demo.pre"]) == mod.STOP
    with pytest.raises(SystemExit):
        mod.main(["run", "demo.no-such-task"])
    rows = _usage_lines(usage_root, mod._repo_hash12(repo))
    assert [(r["task"], r["rc"])
            for r in rows] == [("demo.ok", 0), ("demo.fail", 1), ("demo.pre", 1), ("demo.no-such-task", 1)]
    assert all(set(r) == {"ts", "task", "rc", "ms", "repo", "source"} for r in rows), "字段白名单: 不记参数/harness"
    assert all(r["repo"] == mod._repo_hash12(repo) for r in rows)


def test_usage_write_failure_does_not_change_run_output(monkeypatch, tmp_path, capsys):
    """写入根不可写时, 成功与失败两条路径的输出/退出码逐字等于可写时, stderr 无新增。"""
    mod, _tree, _repo, usage_root = _usage_setup(monkeypatch, tmp_path)
    _patch_usage_shell(monkeypatch, mod)

    class _Clock:
        @staticmethod
        def time():
            return 1000.0  # 钉住 [ok]/[FAIL] 行里的耗时, 让逐字比对成立

        @staticmethod
        def perf_counter():
            return 2000.0

    monkeypatch.setattr(mod, "time", _Clock)
    blocked = tmp_path / "not-a-dir"
    blocked.write_text("file", encoding="utf-8")

    def once(root: Path, task: str):
        monkeypatch.setenv(mod.USAGE_DIR_ENV, str(root))
        rc = mod.main(["run", task])
        out, err = capsys.readouterr()
        return rc, out, err

    for task in ("demo.ok", "demo.fail"):
        bad = once(blocked / "child", task)
        good = once(usage_root, task)
        assert bad == good, f"{task}: 写失败改变了 run 的输出或退出码"
        assert bad[2] == "", "钩子不得往 stderr 吐字"
    assert _usage_lines(usage_root, mod._repo_hash12(tmp_path / "repo")), "可写侧确实落了流水, 对照有效"


def test_usage_source_filtering(monkeypatch, tmp_path, capsys):
    """skip 环境变量标 gate, pytest 环境变量标 test, 其余 human; 默认 usage 只数 human。"""
    mod, _tree, repo, usage_root = _usage_setup(monkeypatch, tmp_path)
    monkeypatch.setattr(mod, "cmd_run", lambda args: 0)
    monkeypatch.delenv("PYTEST_CURRENT_TEST", raising=False)
    assert mod.main(["run", "demo.ok"]) == 0
    monkeypatch.setenv(mod.USAGE_SKIP_ENV, "1")
    assert mod.main(["run", "demo.ok"]) == 0
    monkeypatch.delenv(mod.USAGE_SKIP_ENV, raising=False)
    monkeypatch.setenv("PYTEST_CURRENT_TEST", "tests/unit/demo.py::test_x")
    assert mod.main(["run", "demo.ok"]) == 0
    rows = _usage_lines(usage_root, mod._repo_hash12(repo))
    assert [r["source"] for r in rows] == ["human", "gate", "test"]
    capsys.readouterr()
    assert mod.main(["usage", "--days", "1"]) == 0
    out = capsys.readouterr().out
    assert "/ source=human / 共 1 次" in out
    assert "    1  demo.ok" in out


def test_usage_zero_call_lists_full_tier_universe(monkeypatch, tmp_path, capsys):
    """零调用清单以当前 tier 名单为全集: 有调用的删掉, 其余一级/二级全列出。"""
    cfg = _cfg(
        "demo",
        _task("demo.called", "pin = true") + _task("demo.one") + _task("demo.two", "tier = 2"),
    )
    mod, _tree, _repo, usage_root = _usage_setup(monkeypatch, tmp_path, cfg)
    _write_usage_line(usage_root, mod._repo_hash12(tmp_path / "repo"), date.today(), "demo.called")
    assert mod.main(["usage"]) == 0
    lines = capsys.readouterr().out.splitlines()
    zero1 = next(ln for ln in lines if ln.startswith("零调用一级"))
    zero2 = next(ln for ln in lines if ln.startswith("零调用二级"))
    assert "demo.one" in zero1 and "demo.called" not in zero1
    assert "demo.two" in zero2 and "demo.called" not in zero2
    assert "(1)" in zero1 and "(1)" in zero2


def test_usage_cross_repo_merge_and_natural_day_window(monkeypatch, tmp_path, capsys):
    """跨 clone 合并 / --by-repo 分仓 / 自然日窗口: 边界当天计入, 前一天与 test 源不计。"""
    mod, _tree, _repo, usage_root = _usage_setup(monkeypatch, tmp_path)
    repo_a, repo_b = mod._repo_hash12(Path("clone-A")), mod._repo_hash12(Path("clone-B"))
    today = date.today()
    edge = today - timedelta(days=2)
    for repo in (repo_a, repo_b):
        _write_usage_line(usage_root, repo, today, "demo.ok")
    _write_usage_line(usage_root, repo_b, edge, "demo.ok")
    _write_usage_line(usage_root, repo_a, edge, "demo.ok", source="test")
    _write_usage_line(usage_root, repo_a, today - timedelta(days=3), "demo.ok")
    _write_usage_line(usage_root, repo_b, today - timedelta(days=1), "demo.fail")

    assert mod.main(["usage", "--days", "2"]) == 0
    out = capsys.readouterr().out
    assert "/ source=human / 共 4 次" in out
    assert "    3  demo.ok" in out and "    1  demo.fail" in out
    assert "/ source=human / 共 5 次" not in out

    assert mod.main(["usage", "--days", "2", "--by-repo"]) == 0
    grouped = capsys.readouterr().out
    assert repo_a in grouped and repo_b in grouped
    assert f"  {repo_b}" in grouped
    assert "按仓库根分组:" in grouped


def test_usage_registered_tier2_without_touching_tier1_guard():
    """usage 只做二级登记; 一级条数守卫的口径与上限保持原样。"""
    mod = _engine()
    assert mod.C.load_tree().tasks["dev.usage"].tier == mod.C.TIER2
    one = _default_view_tier1()
    assert one and len(one) <= MAX_TIER1_TASKS
