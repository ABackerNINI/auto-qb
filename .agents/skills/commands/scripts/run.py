"""入口: run / list / show / add —— 项目命令的统一调用面。

引擎不认识任何具体动作, 一切命令都来自 `.commands/*/config.toml` 或 `.agents/skills/*/commands.toml` 注册的包。
执行者只需要回答"现在该调哪个", 命令怎么拼不归它管。

退出码: 0 成功 · 1 失败(配置写错 / 占位符展不开 / 前置不满足 / 命令本身非 0 —— 统一 0/1, 语义只在输出)

输出契约(2026-09-27 P1, 计划 26-09-26-2345; 2026-09-30 修订): 包脚本可用 RESULT: / WHY: / NEXT: /
EVIDENCE: 协议行收尾(语义单点在脚本), 失败时紧跟 [FAIL] 行转述; 文本输出**不出现裸 rc 数字** ——
退出码只走进程通道, 语义只在协议行, 免得调用方去查码表。
输出**一律全文透传, 引擎不做有损摘要**: 「略过 N 行 + show 拿命令直接跑」的提示会把调用方逼成
show → 裸跑两步返工, 会话后期每步都是带全量历史的整轮请求, 省几行换两轮 token 永远亏。
省 token 走**声明式静默**: 任务自己在包配置里标 silent_success —— 成功只出结论行, 失败照旧全文;
标 quiet_ok 则只压引擎逐条 `[ok] <task> (耗时)` 行, 输出内容/结论行/失败路径完全不动。
编码口径(2026-09-30): 引擎**自身**的 stdout/stderr 在 main() 入口锁 UTF-8 —— 管道下不再按
本地码页出中文(否则部分终端乱码, 详单在 kb.pit show console-encoding-python-utf-8-text-true-locale)。
"""

from __future__ import annotations

import argparse
import io
import json
import locale
import math
import os
import re
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))  # 允许 `python scripts/run.py` 直接跑

import _config as C  # noqa: E402
import _tree as T  # noqa: E402

STOP = 1
FAILED = 1  # 命令本身非 0 —— 与 STOP 同为失败; 语义全在输出里, 码表没有存在的必要(计划 26-09-28-0157)
SUMMARY_LINES = 3  # silent_success 任务无结论形态时的兜底末几行
# 协议行判据(输出契约): 失败时从正文剥出来紧跟 [FAIL] 转述 —— 全文透传后若不剥, 协议行会出现两遍。
_RESULT = re.compile(r"^\s*(?:RESULT|WHY|NEXT|EVIDENCE):")
# 结论行判据(silent_success, 计划 26-09-28-0157 §10): pytest 的 "N passed…" 与覆盖率的 "TOTAL …" 是
# 任务的存在意义本身, 但警告/覆盖率明细可能打在其前其后 —— 声明式静默只留这类行, 其余不上屏。
_CONCLUSION = re.compile(r"^\s*\d+ (?:passed|failed)\b|^\s*TOTAL\s|^\s*no tests ran\b")

# 子进程必须说 UTF-8。Windows 上 Python 子进程的 stdout 一旦被管道接住, 编码取的是
# **本地码页**(本机 cp936) —— 中文按 GBK 出去, 而本引擎按 UTF-8 解, 结果是一串 U+FFFD:
# 实测 2026-09-24 `已生成 16 个索引` 显示成 `������ 16 ������`(kb.index 这类包脚本)。
# 放在 pack env **之前** —— 包仍然可以覆盖。
# UV_FROZEN=1: 子进程里的 uv 不重解析/不改写 uv.lock(继承 shell 的镜像索引会把锁重渲染成
# mirrors.aliyun, 连带丢 size/upload-time); 与 host_executor 作业口径一致。
_CHILD_ENV = {"PYTHONIOENCODING": "utf-8", "UV_FROZEN": "1"}
_UV_LOCKED_KEY = "UV_LOCKED"  # 与 UV_FROZEN 互斥, 同给 uv 直接报错; 子进程显式摘掉


def _child_env(pack_env: dict[str, str] | None = None) -> dict[str, str]:
    """组装子进程环境: 冻结 uv 锁, 并摘掉与 UV_FROZEN 互斥的 UV_LOCKED。"""
    full = {**os.environ, **_CHILD_ENV, **(pack_env or {})}
    full.pop(_UV_LOCKED_KEY, None)
    return full


# 收录五问(计划 26-12-06-2359 §03 原文, 逐字): `add` 每次固定打印 —— 新命令引导的第一层(D11)。
# 五问的顺序就是收录的决策顺序: 先并后新 -> 该不该收 -> 放哪一级 -> 怎么写 -> 超时。
# 第 4 问的字符数取自 MAX_TIER1_WHEN, 与 add 的拒收判据同源(改上限不必回来改文案)。
INTAKE_QUESTIONS = (
    "能并进已有的族命令吗？同一个脚本的子命令就并进去，不新增 id。例外是需要不同的引擎级行为"
    "（常驻、前置检查、高风险自证、静默成功），或者超时差一个量级以上。",
    "命中三条收录判据之一吗？重复、难拼、易错。都不中就不收。",
    "该放一级还是二级？默认二级。常规路径被规程点名（排障和条件触发的不算），或者用出频率，才升一级。",
    f"“何时用”是一句话吗？一级不超过 {C.MAX_TIER1_WHEN} 字符，细节放 note 或包内的 references/。",
    "超时按最坏情况给了吗？族命令取族内最坏。",
)

# ------------------------------------------------------------------ 子命令


def cmd_run(args: argparse.Namespace) -> int:
    global _RUN_FORWARDED
    tree = C.load_tree()
    task = _pick(tree, args.task)
    if task.host and not _host_in_job():
        # 宿主转发钩子(S2): 在自证/前置/展开之前就改道 —— daemon 内层会完整跑一遍 commands run。
        _RUN_FORWARDED = True
        raw_extra, detach, wait_override = _host_cli_flags(args, task)
        return _host_forward(task, tree.root, _extra_list(raw_extra), wait_override=wait_override, detach=detach)
    _RUN_FORWARDED = False
    extra = _extra(args)
    cmds = C.task_commands(task, tree.root, extra)

    # 详略随风险自适应: 带前置检查或标了高风险的, 先自证"将要跑什么"再跑。
    # 只打首条 + 条数 —— 全量展开串每轮提交都重复, 是常规路径上的纯 token 税; 要看全量: show <id>。
    if task.requires or task.risky:
        print(f"[自证] {task.id} 将要执行:")
        for cmd in cmds[:1]:
            print(f"  {cmd}")
        if len(cmds) > 1:
            print(f"  …(共 {len(cmds)} 条, 全量: show {task.id})")

    for check in task.requires:
        ok, out = _shell(C.expand(check, tree.root, C.args_text(extra), pack_dir=task.pack_dir), task.timeout)
        if not ok:
            print(f"[STOP] 前置不满足: {check}")
            if out.strip():
                print(out.rstrip())
            print(f"  NEXT: 处理后重跑 commands run {task.id}; 定义: show {task.id}")
            return STOP
        print(f"[前置] ok: {check}")

    for cmd in cmds:
        started = time.time()
        if task.stream:
            # 前台长跑(常驻服务): stdio 直连终端, 输出实时可见, Ctrl-C 直达子进程组 ——
            # 捕获式 _shell 的"跑完才见输出"对它是反模式; timeout 同理不适用(服务没有"跑完")。
            # env 仍注入 _CHILD_ENV: 一旦输出被管道接住(AI 工具捕获), 子进程照旧说 UTF-8。
            try:
                proc = subprocess.run(
                    cmd,
                    shell=True,
                    cwd=str(C.find_root()),
                    env=_child_env(C.pack_env(task)),
                )
            except KeyboardInterrupt:
                print(f"\n[stop] {task.id} (Ctrl-C)")
                return 0
            spent = time.time() - started
            if proc.returncode != 0:
                print(f"[FAIL] {task.id} (exit {proc.returncode}, {spent:.1f}s) —— 输出见上, 未捕获")
                return FAILED
            if not task.quiet_ok:
                print(f"[ok] {task.id} ({spent:.1f}s)")
            continue
        try:
            ok, out = _shell(cmd, task.timeout, env=C.pack_env(task))
        except subprocess.TimeoutExpired:
            # 超时必须指名卡住的是哪条命令 —— 多命令 task 里"哪条卡死"本身就是排障结论
            print(f"[FAIL] {task.id} 超时({task.timeout}s) —— 卡住的命令: {cmd}")
            return FAILED
        spent = time.time() - started
        if not ok:
            print(f"[FAIL] {task.id} ({spent:.1f}s)")
            proto = _protocol_lines(out)
            body = _strip_protocol(out) if proto else out
            for ln in proto:  # 协议行紧跟 [FAIL] —— 语义单点在脚本, 引擎只负责让它可见
                print(f"  {ln}")
            _passthrough(body)
            return FAILED
        if not task.quiet_ok:
            print(f"[ok] {task.id} ({spent:.1f}s)")
        _emit(out, silent_success=task.silent_success)
    return 0


def cmd_list(args: argparse.Namespace) -> int:
    tree = C.load_tree()
    print(T.render(tree, args.path, show_all=args.show_all))
    if tree.warnings:
        print("")
        for warn in tree.warnings:
            print(f"[WARN] {warn}")
    return 0


def cmd_show(args: argparse.Namespace) -> int:
    tree = C.load_tree()
    task = _pick(tree, args.task)
    extra = _extra(args)
    print(f"{task.id}  ({task.pack_path})")
    if task.when:
        print(f"  何时用: {task.when}")
    if task.note:
        print(f"  注意:   {task.note}")
    if task.doc:
        # "想看细节该读哪份"必须接到决策点上 —— 否则唯一的出路是回头整读包内 README
        print(f"  深读:   {task.doc_path or task.doc}")
    print(f"  超时:   {task.timeout}s")
    # strict: 展不开就 STOP —— show 若把未展开的原文打印出来, 等于"看起来拿到了命令"
    for cmd in C.task_commands(task, tree.root, extra):
        print(f"  $ {cmd}")
    return 0


def cmd_add(args: argparse.Namespace) -> int:
    tree = C.load_tree()
    if not (args.run or args.script):
        print("[STOP] --run 与 --script 至少给一个")
        return STOP
    if args.run and args.script:
        print("[STOP] --run 与 --script 只能二选一")
        return STOP
    if not args.when.strip():
        # "何时用"是下次能被发现的唯一线索 —— 说不出场景就说明这条还不该被收
        print("[STOP] --when 不能为空: 缺了它, 这条命令在 list 里只剩一个 id, 等于没收录")
        return STOP
    tier = args.tier
    if tier == C.TIER1 and len(args.when) > C.MAX_TIER1_WHEN:
        # 一级在默认 list 里整行显示"何时用": 每次会话都付这份钱, 所以限长; 细节有 note / references/ 可去
        print(
            f"[STOP] 一级命令的 --when 不得超过 {C.MAX_TIER1_WHEN} 字符(现 {len(args.when)}): "
            "压成一句话, 细节放 --note 或包内 references/; 场景说不短就改收二级(默认 --tier 2)"
        )
        return STOP
    if tier != C.TIER1 and args.pin:
        # 与引擎加载期的互斥同一判据(_config._load_task): 二级只进索引行, * 无处可显示
        print(f"[STOP] 二级命令(--tier {tier})不能同时 --pin: * 是一级的高频记号, 二级在默认 list 里只进索引行"
              " —— 要 pin 就 --tier 1")
        return STOP
    pack = T.resolve(tree, args.pack)
    if pack is None:
        print(f"[STOP] 没有这个包: {args.pack}(命令只能落进已有的包; 用 list 看有哪些包)")
        return STOP
    if args.id in tree.tasks:
        print(f"[STOP] task id 已存在: {args.id}(改既有命令请直接编辑 {pack.dir / pack.cfg_name})")
        return STOP

    block = _toml_block(args)
    target = pack.dir / pack.cfg_name
    print(f"落点: {target}")
    print("─" * 78)
    print(block)
    # 收录五问固定打印(dry-run 与落盘都打): 引导的第一层就是 add 自己 —— 收录那一刻正是逐条自查的时点
    print("收录五问(逐条自查):")
    for no, question in enumerate(INTAKE_QUESTIONS, 1):
        print(f"  {no}. {question}")
    if not args.write:
        print("(dry-run: 未写入 —— 核对无误后加 --write)")
        return 0
    with target.open("a", encoding="utf-8") as fh:
        fh.write("\n" + block)
    print(f"已写入。自证: show {args.id}")
    return cmd_show(argparse.Namespace(task=args.id, extra=[]))


# ------------------------------------------------------------------ 工具


def _pick(tree: C.Tree, name: str) -> C.Task:
    """取 task; **也接受包路径限定的写法** `包/子包.<task>`(取最后一个 `/` 之后)。

    只认一种写法就会在"看起来对"的另一种上 STOP: `list` 里显示的是短 id(`ship.commit`),
    而文档与人习惯写全路径(`my-commit-flow/ship.commit`)—— 两种都认, 少一次排障往返。

    找不到时, 能确定它是哪条族命令的旧写法, 就在停手行直接给出新写法「commands run <族> -- <末段>」——
    旧 id 失效要响亮, 且让调用方一次自纠; 判不准就不给(判据见 `_family_hints`)。
    """
    task = tree.tasks.get(name)
    short = name.rsplit("/", 1)[-1]
    if task is None and short != name:
        task = tree.tasks.get(short)
    if task is None:
        near = [t for t in tree.tasks if name in t or short in t or t.startswith(name.split(".")[0])]
        hint = f"  相近: {', '.join(sorted(near)[:8])}" if near else "  用 list 找(全树一次列出, 二级在索引行)"
        lines = [f"[STOP] 没有这个 task: {name}", hint]
        sub = short.rsplit(".", 1)[-1]
        lines += [f"  族命令: commands run {fid} -- {sub}" for fid in _family_hints(tree, short)]
        lines.append("  写法: `run <id>`; id 见 list(子包可写 `包/子包.<task>`)")
        raise SystemExit("\n".join(lines))
    return task


def _family_hints(tree: C.Tree, short: str) -> list[str]:
    """缺的 id 能确定是哪条族命令的旧写法时, 返回那条族命令 id(0 或 1 条); 判不准返回空表, 不给提示。

    族命令的 id 是「包.任务」形态, 被并掉的旧 id 有两种:
    - 三段及以上「包.族.子命令」(如 real.seed.list): **去掉末段正好是一条族命令**才提示, 末段就是子命令。
    - 两段「包.旧任务」(如 `包.任务`): 子命令是末段, 但看不出属于哪条族 —— 只在所在包(id 首段相同)里
      **恰好一条**族命令时才提示; 包里没有族命令、或不止一条, 都不给。

    为什么不按首段兜底: 现有包多是混住的(real 包除族命令还有 8 条普通命令, review 包还有 10 条), 按首段
    兜底会给拼错的 id(如 review.findings.count)配上一条确定语气的错误写法; 末段碰巧是合法子命令时
    (如 real.inst.rm)还会把调用方引到一条真实存在的命令上。test.pkg.xyz 同理不会被提示成 test.pkg -- xyz。
    """
    stem = short.rpartition(".")[0]
    if not stem:
        return []  # 裸包名/单段名给不出子命令, 不提示
    task = tree.tasks.get(stem)
    if task is not None and task.family:
        return [stem]
    if "." in stem:
        return []  # 三段及以上: 只认「去掉末段正好是一条族命令」
    families = sorted(t.id for t in tree.tasks.values() if t.family and t.id.startswith(stem + "."))
    return families if len(families) == 1 else []


# ------------------------------------------------------------------ 本地调用流水(写入侧)

USAGE_DIR_ENV = "AUTOQB_COMMANDS_USAGE_FILE"  # 覆盖根目录(测试隔离用), 不是单文件路径
USAGE_SKIP_ENV = "AUTOQB_USAGE_SKIP"  # 闸门脚本入口设置, 经进程树继承
USAGE_KEEP_DAYS = 90  # 滚动保留期: 只删过期天文件
_USAGE_DAY_RE = re.compile(r"^\d{4}-\d{2}-\d{2}\.jsonl$")


def _usage_base_dir() -> Path:
    """流水根目录: 默认 ~/.auto-qb/commands-usage, 环境变量整体覆盖。"""
    override = os.environ.get(USAGE_DIR_ENV)
    return Path(override).expanduser() if override else Path.home() / ".auto-qb" / "commands-usage"


def _repo_hash12(root: Path | None = None) -> str:
    """仓库根哈希前 12 位 —— C.find_root() 返回的是 Path, 不是哈希。"""
    import hashlib  # 延后导入: 顶层行数钉住退役 id 守卫的字面量行号

    return hashlib.sha256(str((root or C.find_root()).resolve()).encode("utf-8")).hexdigest()[:12]


def _usage_source() -> str:
    """闸门内部调用标 gate; pytest 进程下的调用标 test; 其余标 human(读侧默认只看 human)。"""
    if os.environ.get(USAGE_SKIP_ENV) == "1":
        return "gate"
    if "PYTEST_CURRENT_TEST" in os.environ:
        return "test"
    return "human"


def _record_usage(task: str, rc: int, elapsed_ms: float) -> None:
    """单行 append 本地流水; 整体静默, 不 print / 不抛错 / 不改退出码。

    rc 取 dispatch 拿到的返回码: Ctrl-C 时 cmd_run 在 stream 路径返回 0, 按 rc 记成功
    (dispatch 拿不到内部 spent, 这是已知近似, 不改返回值)。
    """
    try:
        from datetime import date, datetime, timedelta

        repo = _repo_hash12()
        day = date.today()
        target = _usage_base_dir() / repo / (day.isoformat() + ".jsonl")
        target.parent.mkdir(parents=True, exist_ok=True)
        rec = {
            "ts": datetime.now().astimezone().isoformat(timespec="seconds"),
            "task": task,
            "rc": rc,
            "ms": round(max(0.0, elapsed_ms), 1),
            "repo": repo,
            "source": _usage_source(),
        }
        with target.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
        # 90 天滚动: 只清本 clone 的过期天文件, 不重写正在写的当天分片。
        cutoff = (day - timedelta(days=USAGE_KEEP_DAYS)).isoformat() + ".jsonl"
        for old in target.parent.glob("*.jsonl"):
            if _USAGE_DAY_RE.match(old.name) and old.name < cutoff and old != target:
                old.unlink()
    except (Exception, KeyboardInterrupt):
        pass  # 旁路绝不反噬主流程: 写失败一律静默跳过


# ------------------------------------------------------------------ 本地调用流水(只读视图)

USAGE_DEFAULT_DAYS = 30  # 默认近 30 天(自然日边界, 与 state.prune_day_keys 同口径)
USAGE_TOP_N = 10  # Top N 排行条数


def _usage_files(cutoff: str) -> list[Path]:
    """取窗口内分片: 跨 clone 子目录, 只读 YYYY-MM-DD.jsonl, 按自然日字符串比边界。"""
    base = _usage_base_dir()
    if not base.is_dir():
        return []
    found = []
    for repo_dir in base.iterdir():
        if not repo_dir.is_dir():
            continue
        for path in repo_dir.glob("*.jsonl"):
            if _USAGE_DAY_RE.match(path.name) and path.name[:-6] >= cutoff:
                found.append(path)
    return sorted(found)


def _usage_rows(files: list[Path]) -> list[tuple[str, str]]:
    """逐行读流水: 只认 human, 丢弃坏行/半行; 返回 (task, repo) 序列。"""
    rows: list[tuple[str, str]] = []
    for path in files:
        try:
            with path.open("r", encoding="utf-8-sig", errors="replace") as fh:
                for line in fh:
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        rec = json.loads(line)
                    except ValueError:
                        continue  # 尾部半行 / 撕裂行: 丢弃, 不让读侧失败
                    if not isinstance(rec, dict) or rec.get("source") != "human":
                        continue
                    task = rec.get("task")
                    if not isinstance(task, str) or not task:
                        continue
                    repo = rec.get("repo")
                    rows.append((task, str(repo) if repo else path.parent.name))
        except (OSError, UnicodeError):
            continue
    return rows


def cmd_usage(args: argparse.Namespace) -> int:
    """只读汇总: 默认近 30 天 human 调用, Top N + 以当前 tier 名单为全集的零调用清单。"""
    from datetime import date, timedelta

    today = date.today()
    days = max(0, args.days)
    cutoff = (today - timedelta(days=days)).isoformat()
    rows = _usage_rows(_usage_files(cutoff))
    by_task: dict[str, int] = {}
    by_repo_task: dict[tuple[str, str], int] = {}
    for task, repo in rows:
        by_task[task] = by_task.get(task, 0) + 1
        key = (repo, task)
        by_repo_task[key] = by_repo_task.get(key, 0) + 1

    print(f"调用流水: 近 {days} 天(自然日 >= {cutoff}) / source=human / 共 {len(rows)} 次")
    top = sorted(by_task.items(), key=lambda kv: (-kv[1], kv[0]))[:USAGE_TOP_N]
    if top:
        print(f"Top {USAGE_TOP_N}:")
        for task, n in top:
            print(f"  {n:>5}  {task}")
    else:
        print(f"Top {USAGE_TOP_N}: (无调用)")

    if args.by_repo:
        grouped: dict[str, list[tuple[str, int]]] = {}
        for (repo, task), n in by_repo_task.items():
            grouped.setdefault(repo, []).append((task, n))
        print("按仓库根分组:")
        if not grouped:
            print("  (无调用)")
        for repo in sorted(grouped):
            print(f"  {repo}")
            for task, n in sorted(grouped[repo], key=lambda kv: (-kv[1], kv[0]))[:USAGE_TOP_N]:
                print(f"    {n:>5}  {task}")

    tasks = C.load_tree().tasks
    for tier, label in ((C.TIER1, "一级"), (C.TIER2, "二级")):
        zero = sorted(t.id for t in tasks.values() if t.tier == tier and t.id not in by_task)
        ids = " ".join(zero) if zero else "无"
        print(f"零调用{label}({len(zero)}): {ids}")
    return 0


def _extra(args: argparse.Namespace) -> list[str]:
    """调用方给的额外参数, 以 **argv 列表**直达脚本(2026-09-27 P2) —— 不再 join 成字符串,
    免得后面 `split()` 把含空格的路径拆碎; 引号由调用方 shell 层负责。"""
    return _extra_list(getattr(args, "extra", None))


def _extra_list(raw) -> list[str]:
    extra = list(raw or [])
    if extra and extra[0] == "--":
        extra = extra[1:]
    return extra


def _kill_tree(pid: int) -> None:
    """连孙子一起杀 —— `shell=True` 下直接子进程是 cmd.exe, 真正干活的工具是它的孙子。

    ! `subprocess.run(timeout=)` 超时只 kill **直接子进程**(cmd.exe), 孙子(yapf / uv / git)
      会被留成**孤儿**: 继续 100% CPU 烧着、还占着管道读端, 父进程即便"超时返回"也可能卡在
      communicate 的 join 上(2026-10-08 实报: yapf 在沙箱里挂住, 闸门超时后 yapf 仍在跑且一直
      写磁盘)。与 my-commit-flow `_pipeline._kill_tree` 同款处置, 判据单点见
      kb.pit show sandbox-tool-cache-cpu。
    """
    try:
        subprocess.run(["taskkill", "/F", "/T", "/PID", str(pid)], capture_output=True, timeout=15)
    except (OSError, subprocess.SubprocessError):
        pass


def _shell(cmd: str, timeout: int, env: dict[str, str] | None = None) -> tuple[bool, str]:
    full = _child_env(env)
    # ! 不用 subprocess.run(timeout=): 它超时只杀直接子进程(见 _kill_tree)。用 Popen 拿 pid,
    #   到点杀整棵树并收尸; 然后**照旧上抛 TimeoutExpired** —— cmd_run 靠它打「超时指名卡住的命令」。
    proc = subprocess.Popen(
        cmd,
        shell=True,
        cwd=str(C.find_root()),
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        env=full,
    )
    try:
        out_b, err_b = proc.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        _kill_tree(proc.pid)
        try:
            out_b, err_b = proc.communicate(timeout=5)  # 收尸: 树杀掉了, 管道才会 EOF
        except subprocess.TimeoutExpired:
            out_b, err_b = b"", b""
        raise
    return proc.returncode == 0, _decode(out_b) + _decode(err_b)


def _local_codepage() -> str:
    """本地码页回退编码 —— 必须是原生子进程的真实输出编码, 不随 Python 的 UTF-8 模式变。

    ! 不能用 `locale.getpreferredencoding(False)`: PYTHONUTF8=1 / -X utf8 下它返回
    'utf-8' 而非码页, GBK 回退整条静默失效(2026-09-25 实测, 守阵
    test_decode_falls_back_to_local_codepage 假红)。原生子进程不吃 PYTHONUTF8,
    Windows 上恒按系统 ANSI 码页输出, 所以直接问系统要 (GetACP)。
    """
    if sys.platform == "win32":
        import ctypes

        return f"cp{ctypes.windll.kernel32.GetACP()}"
    return locale.getpreferredencoding(False)


def _decode(raw: bytes | None) -> str:
    """把子进程输出解成文本 —— ! 不假定它是 UTF-8。

    顺序: 1) UTF-8 (子进程已被 `_CHILD_ENV` 强制, 也是 git / uv 这类工具的原生编码)
    2) 本地码页 (非 Python 子进程仍可能按 cp936 输出中文) 3) 兜底 replace, 永不抛。
    按 UTF-8 硬解历史事故: 中文变 U+FFFD 且**静默** —— 退出码照旧 0, 只是人读不了。
    """
    data = raw or b""
    for enc in ("utf-8", _local_codepage()):
        try:
            return data.decode(enc)
        except UnicodeDecodeError:
            continue
    return data.decode("utf-8", errors="replace")


def _utf8_self_stdio(*streams: io.TextIOBase | None) -> None:
    """把引擎**自己**的 stdout/stderr 锁成 UTF-8 —— "部分终端乱码"的根因(2026-09-30)。

    子进程侧已有 `_CHILD_ENV` + `_decode` 兜住, 但引擎自己 print 的中文(协议行 / 包摘要 /
    透传的子进程正文)走的是 Python 自己的 stdio: 真控制台上走 WriteConsoleW(Unicode, 与
    码页无关, 永不乱); stdout 一旦是**管道**(Git Bash 的 mintty、AI 工具捕获、`| tee`、
    CI 日志), 编码就回退本地码页 cp936 —— 实测 `show kb.active` 的 `何时用` 在管道下按
    GBK 出字节, 按 UTF-8 解的对端看到的就是乱码, 且退出码照旧 0; Windows Terminal /
    VS Code 这类真控制台终端正常 —— 这就是"部分终端"的分界线
    (详单: kb.pit show console-encoding-python-utf-8-text-true-locale)。
    errors=replace 与 `_decode` 同款: 编不出的字符降级显示, 不让打印本身抛
    UnicodeEncodeError 把整条命令打死。
    """
    for stream in streams or (sys.stdout, sys.stderr):
        if stream is not None and hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")


def _protocol_lines(out: str) -> list[str]:
    """输出里的协议行(RESULT / WHY / NEXT / EVIDENCE), 原样保序 —— 失败转述用。"""
    return [ln for ln in out.splitlines() if _RESULT.match(ln)]


def _strip_protocol(out: str) -> str:
    """剥掉协议行后的正文 —— 失败路径已把协议行转述在 [FAIL] 后, 摘要里不再重复它们。"""
    return "\n".join(ln for ln in out.splitlines() if not _RESULT.match(ln))


def _passthrough(out: str) -> None:
    """全文透传 —— 引擎不做有损摘要(2026-09-30 定调, 见模块 docstring)。

    有损摘要 + 「略过 N 行; show 拿命令直接跑」的提示会把调用方逼成 show → 裸跑两步返工:
    会话后期每步都是带全量历史的整轮请求, 省 3 行换两轮 token 永远亏(实测教训, 详见
    kb.pit show scripts-796c0a2245)。空行不打印 —— 两格缩进会把空行打成尾随空白; 内容行一个不丢。
    """
    for ln in out.splitlines():
        if ln.strip():
            print(f"  {ln.rstrip()}")


def _conclusions(out: str, limit: int = SUMMARY_LINES) -> list[str]:
    """silent_success 任务的成功输出: 只留结论行(N passed / TOTAL / no tests ran)。

    与已退役的通用有损摘要不同, 这是任务在包配置里**声明**的静默 —— 不打「略过」提示,
    调用方要明细是主动 show 取命令加参数, 不是被提示逼出的两步返工。
    一条结论都没中(输出形态变了)就退回末 N 行, 不让输出彻底变盲。
    """
    lines = [ln.rstrip() for ln in out.splitlines() if ln.strip()]
    if len(lines) <= limit:
        return lines
    picked = [ln for ln in lines if _CONCLUSION.match(ln)]
    return picked if picked else lines[-limit:]


def _emit(out: str, silent_success: bool = False) -> None:
    """成功输出: 默认全文透传; silent_success 任务只出结论行 —— 两种形态都不打「略过」提示。"""
    if silent_success:
        for line in _conclusions(out):
            print(f"  {line}")
        return
    _passthrough(out)


def _toml_block(args: argparse.Namespace) -> str:
    def val(text: str) -> str:
        return json.dumps(text, ensure_ascii=False)

    out = [f'[tasks."{args.id}"]']
    if args.run:
        out.append(f"run     = [{val(args.run)}]")
    else:
        out.append(f"script  = {val(args.script)}")
        if args.args:
            out.append("args    = [" + ", ".join(val(a) for a in args.args) + "]")
    out.append(f"when    = {val(args.when)}")
    if args.note:
        out.append(f"note    = {val(args.note)}")
    if args.doc:
        out.append(f"doc     = {val(args.doc)}")
    if args.timeout:
        out.append(f"timeout = {args.timeout}")
    # tier 恒写: add 默认收二级, 不写就会继承所在包(多半是一级) —— 片段必须自己说清层级
    out.append(f"tier    = {args.tier}")
    if args.pin:
        out.append("pin     = true")
    if args.risky:
        out.append("risky   = true")
    return "\n".join(out) + "\n"


# ------------------------------------------------------------------ 宿主转发(S2 引擎钩子)
#
# 触发: 任务在 config.toml 标 `host = true`, 且当前进程不在 daemon 作业内 => 透明转发。
# 流程: _host_in_job() 判定未在宿主作业内
#       -> _host_ensure_token(root) 取/建会话 token
#       -> _host_build_request(...) 组装与 host_protocol.HostRequest 同形的请求
#       -> _host_submit_request(root, req, wait_seconds, detach) 经管道提交给 daemon 并拿回响应
#       -> _host_render_response(task, resp) 按原命令口径输出结论行。
# 防递归(第一层): daemon 启动作业时注入 COMMANDS_HOST_* 标记; 引擎见到任一 COMMANDS_HOST_* 即本地执行,
#   因此 ship.commit -> test.full 在 daemon 内直接跑、不二次排队(daemon 侧兜底拒绝见 S3)。
# 外层转发(含转发失败)不落 commands-usage 流水; 内层真实执行照旧落唯一一条流水(计划 §3.8)。
# daemon 不可用/请求被拒一律明确报错, 绝不静默回退沙箱直跑。
#
# S3/S4 衔接点(以下文件当前不存在时走内置单帧往返, 存在即优先调用):
#   * .commands/host/scripts/host_session.py: ensure_token(root: Path, session_id: str) -> str
#       会话登记/幂等映射 MCP_VM_CONVERSATION_ID -> token(S3 会话存储)。缺省时退回 clone 内
#       <root>/.commands/host/session.token(读/生成, 原子写)。
#   * .commands/host/scripts/host_client.py: submit(request: dict, *, wait_seconds: float, detach: bool) -> dict
#       等待时间块 / --detach / 离线拉起 / 多帧流式由宿主侧客户端实现(S3/S4)。缺省时用
#       host_protocol.pipe_roundtrip 单帧往返(daemon 不可用抛 ProtocolError("pipe_unavailable"))。
#   * daemon 响应约定:
#       完成成功: {"ok": True, "code": "ok", "status": "done", "job": "<id>", "rc": 0,
#                  "elapsed": <秒>, "output": "<内层 commands.cmd run 完整输出>", "log_path": "..."}
#       未完(等块到期): {"ok": True, "status": "running", "job": "<id>", "elapsed": <秒>}
#       作业失败: {"ok": False, "code": "failed|timed_out|interrupted|cancelled", "status": 同,
#                  "job": "<id>", "rc": <int>, "elapsed": <秒>, "log_tail": "...", "log_path": "..."}
#       请求被拒: {"ok": False, "code": "pipe_unavailable|recursion_blocked|bad_token|...", "message": "..."}
#   * daemon 作业内注入 COMMANDS_HOST_JOB=<job id>(至少一个 COMMANDS_HOST_* 环境变量)。

HOST_MARKER_PREFIX = "COMMANDS_HOST_"  # 与 host_protocol.HOST_MARKER_PREFIX 同值
HOST_SESSION_ENV = "MCP_VM_CONVERSATION_ID"  # DoubaoWork harness vendor 约定; 与 host_session.SESSION_ID_ENVS 首选同值
HOST_SESSION_ENVS = ("MCP_VM_CONVERSATION_ID", "CODEBUDDY_SESSION_ID")  # 按优先级取第一个非空; WorkBuddy 注入后者
HOST_WAIT_ENV = "AUTOQB_HOST_WAIT"  # 等待时间块秒数(可配), 显式传参 > 本环境变量 > 默认 240
HOST_WAIT_DEFAULT = 240.0
HOST_FOLLOW_POLL_SECONDS = 0.5
HOST_FAIL_TAIL_LINES = 40
HOST_LOG_HINT = r"%LOCALAPPDATA%\commands-host\logs"
HOST_SESSION_HINT = "commands run host.session -- ensure"
_HOST_SCRIPTS_REL = Path(".commands") / "host" / "scripts"
_HOST_TOKEN_REL = Path(".commands") / "host" / "session.token"
_HOST_MODULE_CACHE: dict[str, object] = {}
_HOST_RUNNING_STATUSES = {"running", "queued", "pending", "accepted"}
_HOST_FAILED_STATUSES = {"failed", "timed_out", "interrupted", "cancelled", "canceled", "error"}
_RUN_FORWARDED = False  # 本次 run 是否走了外层转发(是则 main 的 finally 不记 usage)


class HostForwardError(RuntimeError):
    """宿主转发链路上的明确失败(code 为机器可读短码)。"""
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


def _host_in_job(environ=None) -> bool:
    """当前进程是否已在 daemon 作业内: 环境里只要出现任一 COMMANDS_HOST_* 即算(第一层防递归)。"""
    env = os.environ if environ is None else environ
    return any(str(key).startswith(HOST_MARKER_PREFIX) for key in env)


def _host_session_id(environ=None) -> str:
    """当前 harness 会话标识: 按 HOST_SESSION_ENVS 优先级取第一个非空值; 全缺失返回空串。

    DoubaoWork harness 注入 MCP_VM_CONVERSATION_ID(vendor 约定), WorkBuddy 注入 CODEBUDDY_SESSION_ID, 语义相同;
    同时存在以 DoubaoWork 为首选(既有行为), 与 host_session.current_session_id 同口径。
    """
    env = os.environ if environ is None else environ
    for key in HOST_SESSION_ENVS:
        value = str(env.get(key, "") or "").strip()
        if value:
            return value
    return ""


def _host_load_module(root: Path, filename: str):
    """从 <root>/.commands/host/scripts/<filename> 动态加载模块; 不存在返回 None, 缓存按绝对路径。"""
    path = (Path(root) / _HOST_SCRIPTS_REL / filename).resolve()
    if not path.is_file():
        return None
    key = str(path)
    cached = _HOST_MODULE_CACHE.get(key)
    if cached is not None:
        return cached
    import importlib.util

    mod_name = f"_commands_host_{path.stem}_{abs(hash(key))}"
    spec = importlib.util.spec_from_file_location(mod_name, path)
    if spec is None or spec.loader is None:
        return None
    mod = importlib.util.module_from_spec(spec)
    scripts_dir = str(path.parent)
    if scripts_dir in sys.path:
        # 每个 root 的宿主包目录排到最前: 同进程先后加载两个 root 时, 各自目录里那份同名模块
        # 才是裸 import 解析到的那份, 不串到上一个 root
        sys.path.remove(scripts_dir)
    # 永久留在 sys.path 上: 宿主包内的模块在函数体内做裸 import(如 host_state 的
    # `import host_protocol`), 临时插入会在 exec_module 返回后失效 -> ModuleNotFoundError
    # (2026-12-18 S6 实机: 外层转发直接报 "No module named 'host_protocol'")。
    sys.path.insert(0, scripts_dir)
    try:
        sys.modules.setdefault(mod_name, mod)
        # 裸 import 也要拿到同一份模块(不再加载出第二份, 保证异常/常量同源);
        # 当前 root 的这份覆盖同名旧条目, 与上面 sys.path 的顺序一致
        sys.modules[path.stem] = mod
        spec.loader.exec_module(mod)
    except Exception:
        for key_name in (mod_name, path.stem):
            if sys.modules.get(key_name) is mod:
                sys.modules.pop(key_name, None)
        raise
    _HOST_MODULE_CACHE[key] = mod
    return mod


def _host_restrict_token_file(root: Path, path: Path) -> None:
    """把 token 文件权限收紧到仅当前用户: 非 Windows chmod 0600; Windows 设保护性 DACL(仅当前用户 SID)。
    收紧失败直接抛错(不静默按弱权限继续)。"""
    if sys.platform != "win32":
        os.chmod(path, 0o600)
        return
    host_protocol = _host_load_module(root, "host_protocol.py")
    if host_protocol is None:
        raise HostForwardError(
            "host_package_missing",
            f"缺少宿主转发包脚本: {Path(root) / _HOST_SCRIPTS_REL / 'host_protocol.py'}",
        )
    sid = host_protocol.current_user_sid()
    import ctypes
    from ctypes import wintypes

    adv = ctypes.WinDLL("advapi32", use_last_error=True)
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    adv.ConvertStringSecurityDescriptorToSecurityDescriptorW.argtypes = [
        wintypes.LPCWSTR,
        wintypes.DWORD,
        ctypes.POINTER(wintypes.LPVOID),
        ctypes.POINTER(wintypes.DWORD),
    ]
    adv.ConvertStringSecurityDescriptorToSecurityDescriptorW.restype = wintypes.BOOL
    adv.SetFileSecurityW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.LPVOID]
    adv.SetFileSecurityW.restype = wintypes.BOOL
    k32.LocalFree.argtypes = [wintypes.LPVOID]
    k32.LocalFree.restype = wintypes.LPVOID
    sddl = f"D:P(A;;FA;;;{sid})"  # 保护性 DACL: 仅当前用户完全控制
    psd = wintypes.LPVOID()
    if not adv.ConvertStringSecurityDescriptorToSecurityDescriptorW(sddl, 1, ctypes.byref(psd), None):
        raise OSError(f"构建 token 文件安全描述符失败: {ctypes.WinError(ctypes.get_last_error())}")
    try:
        if not adv.SetFileSecurityW(str(path), 0x4, psd):  # DACL_SECURITY_INFORMATION
            raise OSError(f"收紧 token 文件 ACL 失败: {ctypes.WinError(ctypes.get_last_error())}")
    finally:
        k32.LocalFree(psd)


def _host_token_file_ensure(root: Path) -> str:
    """兜底 token 文件: 读 <root>/.commands/host/session.token, 缺失/校验失效则生成并独占落盘。"""
    path = Path(root) / _HOST_TOKEN_REL
    host_ids = _host_load_module(root, "host_ids.py")
    if host_ids is None:
        raise HostForwardError(
            "host_package_missing",
            f"缺少宿主转发包脚本: {Path(root) / _HOST_SCRIPTS_REL / 'host_ids.py'}",
        )

    def read_valid() -> str:
        # OSError 原样上抛(瞬时共享冲突/权限抖动不能当成损坏去轮换有效 token); 只有校验失败才重建。
        raw = path.read_text(encoding="utf-8").strip()
        return str(host_ids.validate_token(raw))

    if path.exists():
        try:
            return read_valid()
        except ValueError:
            pass  # 内容损坏/失效: 才落到重建
    path.parent.mkdir(parents=True, exist_ok=True)
    token = str(host_ids.new_token())
    tmp = path.with_name(f"{path.name}.tmp.{os.getpid()}.{time.time_ns()}")
    fd = -1
    try:
        # 先独占建空文件 -> 立即收紧 ACL/0600 -> 最后才写明文: 创建到收紧之间不留可读凭据
        flags = os.O_CREAT | os.O_EXCL | os.O_WRONLY | getattr(os, "O_BINARY", 0)
        fd = os.open(tmp, flags, 0o600)
        _host_restrict_token_file(root, tmp)
        data = memoryview((token + "\n").encode("utf-8"))
        while data:
            written = os.write(fd, data)
            if not written:
                raise OSError("写入 token 文件未推进")
            data = data[written:]
        os.close(fd)
        fd = -1
        try:
            os.link(tmp, path)  # 原子独占创建: 其它并发者先建出文件则抛 FileExistsError, 绝不覆盖
            return token
        except FileExistsError:
            try:
                return read_valid()  # 采用并发胜者的 token(已存在则重读校验)
            except ValueError:
                os.replace(tmp, path)  # 原文件确实损坏: 才替换重建
                return token
        except OSError:
            # 个别文件系统不支持硬链接: 已存在则重读校验(损坏才替换), 仍缺失才落盘
            if path.exists():
                try:
                    return read_valid()
                except ValueError:
                    pass
            os.replace(tmp, path)
            return token
    finally:
        if fd >= 0:
            try:
                os.close(fd)
            except OSError:
                pass
        try:
            if tmp.exists():
                tmp.unlink()
        except OSError:
            pass


def _host_ensure_token(root: Path) -> str:
    """解析当前会话 token(读取/生成)。

    主路径: 有 harness 会话标识(HOST_SESSION_ENVS 候选, DoubaoWork MCP_VM / WorkBuddy CODEBUDDY)
    时先交给 host_session.ensure_token(S3 衔接点: daemon 幂等映射会话 -> token); 模块未交付退回 token 文件。
    兜底: 无会话标识 -> <root>/.commands/host/session.token(不存在/失效时生成并原子独占写)。
    """
    session_id = _host_session_id()
    if session_id:
        session_mod = _host_load_module(root, "host_session.py")
        ensure = getattr(session_mod, "ensure_token", None) if session_mod is not None else None
        if callable(ensure):
            token = ensure(Path(root), session_id)
            if not isinstance(token, str) or not token.strip():
                # 异常文案只报类型/长度, 绝不插值 token 原值(凭据不落 stdout/会话记录)
                kind = type(token).__name__
                length = len(token) if isinstance(token, str) else 0
                raise HostForwardError(
                    "session_ensure_failed",
                    f"host_session.ensure_token 返回非法 token(类型 {kind}, 长度 {length})",
                )
            return token.strip()
    return _host_token_file_ensure(root)


def _host_process_created() -> int:
    """当前进程创建时间(Windows FILETIME ticks, 16*100ns 精度); 取不到回 0(协议允许)。"""
    try:
        if sys.platform == "win32":
            import ctypes
            from ctypes import wintypes

            class _FILETIME(ctypes.Structure):
                _fields_ = [("dwLowDateTime", wintypes.DWORD), ("dwHighDateTime", wintypes.DWORD)]

            k32 = ctypes.WinDLL("kernel32", use_last_error=True)
            k32.GetCurrentProcess.restype = wintypes.HANDLE
            k32.GetProcessTimes.argtypes = [
                wintypes.HANDLE,
                ctypes.POINTER(_FILETIME),
                ctypes.POINTER(_FILETIME),
                ctypes.POINTER(_FILETIME),
                ctypes.POINTER(_FILETIME),
            ]
            k32.GetProcessTimes.restype = wintypes.BOOL
            times = [_FILETIME() for _ in range(4)]
            if k32.GetProcessTimes(k32.GetCurrentProcess(), *[ctypes.byref(x) for x in times]):
                return (int(times[0].dwHighDateTime) << 32) | int(times[0].dwLowDateTime)
    except Exception:
        pass
    return 0


def _host_build_request(root: Path, task: C.Task, extra: list[str], token: str) -> dict:
    """组装与 host_protocol.HostRequest 完全同形的请求 dict(字段由 host_protocol 校验)。"""
    host_protocol = _host_load_module(root, "host_protocol.py")
    if host_protocol is None:
        raise HostForwardError(
            "host_package_missing",
            f"缺少宿主转发包脚本: {Path(root) / _HOST_SCRIPTS_REL / 'host_protocol.py'}",
        )
    request = host_protocol.HostRequest(
        token=token,
        cwd=str(Path(root).resolve()),
        task=task.id,
        args=tuple(extra),
        caller_pid=os.getpid(),
        caller_created=_host_process_created(),
        host_marker=host_protocol.collect_host_markers(),
    )
    return request.to_dict()


def _host_submit_request(root: Path, request: dict, *, wait_seconds: float, detach: bool) -> dict:
    """提交请求帧并取回一帧响应(S2 接缝; S3/S4 的 host_client.submit 存在时优先)。"""
    client = _host_load_module(root, "host_client.py")
    submit = getattr(client, "submit", None) if client is not None else None
    if callable(submit):
        resp = submit(request, wait_seconds=wait_seconds, detach=detach)
        if not isinstance(resp, dict):
            raise HostForwardError("bad_response", f"host_client.submit 返回非对象: {type(resp).__name__}")
        return resp
    host_protocol = _host_load_module(root, "host_protocol.py")
    if host_protocol is None:
        raise HostForwardError(
            "host_package_missing",
            f"缺少宿主转发包脚本: {Path(root) / _HOST_SCRIPTS_REL / 'host_protocol.py'}",
        )
    if detach or wait_seconds != HOST_WAIT_DEFAULT:
        # 兜底单帧往返承载不了等待块/--detach: 用户显式要求了就必须明说暂不支持, 不能静默丢选项。
        raise HostForwardError(
            "wait_unsupported",
            f"host_client 尚未交付, 兜底单帧提交不支持 --detach / 自定义等待块(仅默认 {int(HOST_WAIT_DEFAULT)}s)",
        )
    return host_protocol.pipe_roundtrip(host_protocol.default_pipe_name(), request)


def _host_wait_seconds(override=None) -> float:
    """等待时间块优先级: 显式 --host-wait > 环境变量 AUTOQB_HOST_WAIT > 默认 240s; 非正/非法 STOP。"""
    raw = override
    source = "参数 --host-wait"
    if raw is None:
        env_val = os.environ.get(HOST_WAIT_ENV)
        if env_val is not None and str(env_val).strip() != "":
            raw, source = env_val, f"环境变量 {HOST_WAIT_ENV}"
        else:
            return HOST_WAIT_DEFAULT
    try:
        value = float(raw)
    except (TypeError, ValueError):
        raise C.ConfigError(f"[STOP] {source} 非法: {raw!r}(需要正数秒)")
    if not math.isfinite(value) or value <= 0:
        raise C.ConfigError(f"[STOP] {source} 非法: {raw!r}(需要正数秒)")
    return value


def _host_cli_flags(args: argparse.Namespace, task: C.Task) -> tuple[list, bool, object]:
    """取宿主转发的引擎级选项(--detach / --host-wait): 支持写在 task 前或紧跟在 task 后;
    `--` 之后的一律算任务参数, 不偷。非 host 任务原样返回 extra(行为零变化)。"""
    raw_extra = list(getattr(args, "extra", None) or [])
    detach = bool(getattr(args, "detach", False))
    wait = getattr(args, "host_wait", None)
    if not task.host:
        return raw_extra, detach, wait
    while raw_extra:
        head = raw_extra[0]
        if head == "--detach":
            detach, raw_extra = True, raw_extra[1:]
            continue
        if head == "--host-wait":
            if len(raw_extra) < 2:
                raise C.ConfigError("[STOP] --host-wait 缺少秒数(例: --host-wait 30)")
            wait, raw_extra = raw_extra[1], raw_extra[2:]
            continue
        if isinstance(head, str) and head.startswith("--host-wait="):
            wait, raw_extra = head.split("=", 1)[1], raw_extra[1:]
            continue
        break
    return raw_extra, detach, wait


def _host_elapsed(resp: dict) -> float:
    try:
        return max(0.0, float(resp.get("elapsed", 0.0) or 0.0))
    except (TypeError, ValueError):
        return 0.0


def _host_tail_lines(text: str, limit: int = HOST_FAIL_TAIL_LINES) -> str:
    lines = text.rstrip("\n").splitlines()
    return "\n".join(lines[-limit:]) if len(lines) > limit else text.rstrip("\n")


def _host_render_failure(task: C.Task, resp: dict, label: str) -> int:
    job = resp.get("job") or resp.get("job_id") or "?"
    elapsed = _host_elapsed(resp)
    print(f"[FAIL] {task.id} (宿主作业 {job}, {label or 'failed'}, {elapsed:.1f}s)")
    tail = resp.get("log_tail")
    if not isinstance(tail, str) or not tail.strip():
        output = resp.get("output")
        tail = _host_tail_lines(output) if isinstance(output, str) and output.strip() else ""
    if tail.strip():
        _passthrough(tail)
    elif isinstance(resp.get("message"), str) and resp["message"]:
        print(f"  {resp['message']}")
    log_path = resp.get("log_path")
    if isinstance(log_path, str) and log_path:
        print(f"  日志: {log_path}")
    return FAILED


def _host_print_hints(code: str) -> None:
    """按拒绝码打印下一跳指引: bad_token 的成因是会话未登记, 不是没装机(指引方向错了会绕路)。"""
    if code == "bad_token":
        print(f"  会话登记: {HOST_SESSION_HINT}")
    print(f"  安装/检查: commands run host.install / host.status; 日志: {HOST_LOG_HINT}")


def _host_render_response(task: C.Task, resp: dict) -> int:
    """按响应渲染: 完成 -> 与原命令一致的输出; 未完 -> 单行 running job=…; 失败 -> 附日志尾部。"""
    if not isinstance(resp, dict):
        print(f"[STOP] {task.id}: 宿主转发响应非法(非对象)")
        return STOP
    ok = resp.get("ok")
    code = str(resp.get("code") or "")
    status = str(resp.get("status") or resp.get("state") or "").lower()
    job = resp.get("job") or resp.get("job_id") or ""
    elapsed = _host_elapsed(resp)

    if ok is False:
        is_job_outcome = bool(job) and (
            status in _HOST_FAILED_STATUSES or "rc" in resp or "log_tail" in resp or "elapsed" in resp
        )
        if is_job_outcome:
            return _host_render_failure(task, resp, status or code or "failed")
        msg = str(resp.get("message") or "守护进程拒绝请求")
        print(f"[STOP] {task.id}: 宿主转发被拒({code or 'error'}): {msg}")
        _host_print_hints(code)
        return STOP
    if ok is not True:
        print(f"[STOP] {task.id}: 宿主转发响应缺少 ok 字段")
        return STOP

    if status in _HOST_RUNNING_STATUSES or (status == "" and code in _HOST_RUNNING_STATUSES):
        if not job:
            print(f"[STOP] {task.id}: 宿主转发响应缺少 job id")
            return STOP
        print(f"running job={job} elapsed={elapsed:.1f}s")
        print(f"  作业仍在运行, 这不是命令结果; 用 commands run host.job -- log {job} 取结论")
        return 0
    if status in _HOST_FAILED_STATUSES or (status == "" and code in _HOST_FAILED_STATUSES):
        return _host_render_failure(task, resp, status or code)

    if "rc" in resp or "returncode" in resp:
        rc_raw = resp.get("rc") if "rc" in resp else resp.get("returncode")
        rc = None
        if isinstance(rc_raw, int) and not isinstance(rc_raw, bool):
            rc = rc_raw
        elif isinstance(rc_raw, str):
            text = rc_raw.strip()
            body = text[1:] if text[:1] in ("+", "-") else text
            if body.isascii() and body.isdigit():
                rc = int(text, 10)
        if rc is None:
            # 畸形 rc(含 float 截断、布尔、非纯整数字符串等)绝不按成功兜底(fail-closed)
            print(f"[STOP] {task.id}: 宿主转发响应 rc 非法(类型 {type(rc_raw).__name__})")
            return STOP
    elif status == "done":
        rc = 0  # 仅当响应明确宣告完成(status=done)且确实没带 rc 字段时才默认成功
    else:
        print(f"[STOP] {task.id}: 宿主转发响应缺少 rc 字段(且 status 不是 done)")
        return STOP
    if rc != 0:
        return _host_render_failure(task, resp, status or "failed")

    output = resp.get("output")
    if isinstance(output, str) and output.strip():
        # 内层 commands.cmd run 已按引擎契约渲染(silent_success/quiet_ok 在内层生效), 原样上屏。
        print(output.rstrip("\n"))
    elif not task.quiet_ok:
        print(f"[ok] {task.id} ({elapsed:.1f}s)")
    return 0


def _host_is_interactive(stream=None) -> bool:
    """交互终端判定: 显式 stream 查它; 否则 stdout/stderr 任一 TTY 视为人在看。"""
    targets = (sys.stdout, sys.stderr) if stream is None else (stream, )
    for target in targets:
        try:
            if bool(target.isatty()):
                return True
        except Exception:
            continue
    return False


def _host_follow(task: C.Task, root: Path, token: str, request: dict):
    """交互终端默认跟随输出: detach 提交拿 job id 后经控制帧轮询 job.log 增量打印直至终态。

    返回 int 退出码; host_client.control 不可用时返回 None(调用方回落到默认等待块路径)。
    """
    client = _host_load_module(root, "host_client.py")
    control = getattr(client, "control", None) if client is not None else None
    if not callable(control):
        return None
    resp = _host_submit_request(root, request, wait_seconds=0.0, detach=True)
    if not isinstance(resp, dict):
        print(f"[STOP] {task.id}: 宿主转发响应非法(非对象)")
        return STOP
    if resp.get("ok") is not True or not resp.get("job"):
        return _host_render_response(task, resp)
    job = str(resp["job"])
    offset = 0
    printed_any = False
    last_elapsed = _host_elapsed(resp)
    try:
        while True:
            log_resp = control("job.log", token=token, job=job, offset=offset)
            if not isinstance(log_resp, dict):
                print(f"[STOP] {task.id}: 宿主作业 {job} 日志响应非法(非对象)")
                return STOP
            if log_resp.get("ok") is not True:
                code = str(log_resp.get("code") or "error")
                msg = str(log_resp.get("message") or "拉取作业日志失败")
                print(f"[STOP] {task.id}: 宿主作业 {job} 跟随输出失败({code}): {msg}")
                return STOP
            last_elapsed = _host_elapsed(log_resp)
            content = log_resp.get("content")
            if isinstance(content, str) and content:
                sys.stdout.write(content)
                sys.stdout.flush()
                printed_any = True
            prev_offset = offset
            next_offset = log_resp.get("offset", offset)
            if isinstance(next_offset, bool) or not isinstance(next_offset, int) or next_offset < offset:
                next_offset = offset
            offset = next_offset
            status = str(log_resp.get("status") or "").lower()
            eof = log_resp.get("eof", True) is True
            if not eof:
                # F4: 作业已完成/失败但日志跨多块时, 必须继续按 offset 拉取直至 eof=True 再结算
                if offset > prev_offset or content:
                    continue
                time.sleep(HOST_FOLLOW_POLL_SECONDS)
                continue
            if status in _HOST_FAILED_STATUSES:
                print(f"[FAIL] {task.id} (宿主作业 {job}, {status}, {last_elapsed:.1f}s)")
                log_path = log_resp.get("log_path")
                if isinstance(log_path, str) and log_path:
                    print(f"  日志: {log_path}")
                return FAILED
            if status == "done":
                rc_raw = log_resp.get("rc")
                if rc_raw is None:
                    rc = 0
                elif isinstance(rc_raw, int) and not isinstance(rc_raw, bool):
                    rc = rc_raw
                else:
                    rc = None
                if rc is None:
                    print(f"[STOP] {task.id}: 宿主作业 {job} 完成但 rc 非法({type(rc_raw).__name__})")
                    return STOP
                if rc != 0:
                    print(f"[FAIL] {task.id} (宿主作业 {job}, done, {last_elapsed:.1f}s)")
                    log_path = log_resp.get("log_path")
                    if isinstance(log_path, str) and log_path:
                        print(f"  日志: {log_path}")
                    return FAILED
                if not printed_any and not task.quiet_ok:
                    print(f"[ok] {task.id} ({last_elapsed:.1f}s)")
                return 0
            time.sleep(HOST_FOLLOW_POLL_SECONDS)
    except KeyboardInterrupt:
        print(f"\nrunning job={job} elapsed={last_elapsed:.1f}s")
        print(f"  拉取后续日志: commands run host.job -- log {job}")
        return 0
    except Exception as exc:  # noqa: BLE001
        code = getattr(exc, "code", type(exc).__name__)
        print(f"[STOP] {task.id}: 宿主作业 {job} 跟随输出中断({code}): {exc}")
        print(f"  拉取后续日志: commands run host.job -- log {job}")
        return STOP


def _host_forward(task: C.Task, root: Path, extra: list[str], *, wait_override=None, detach: bool = False) -> int:
    """透明转发入口: daemon 不可用/被拒一律明确报错, 绝不回退本地直跑。

    默认(无 --detach / 无显式 --host-wait)一律走 _host_follow 跟随到终态, 不再按 TTY 分流:
    非交互调用方(agent 工具 shell)此前落入等待块, 块到期只回一行 running job 被误当命令回执,
    这是引导缺陷的机械根因。显式 --detach / --host-wait 仍保留各自的等待块/立即返回语义。
    """
    try:
        wait_seconds = _host_wait_seconds(wait_override)
        token = _host_ensure_token(root)
        request = _host_build_request(root, task, extra, token)
        if not detach and wait_override is None:
            followed = _host_follow(task, root, token, request)
            if followed is not None:
                return followed
        resp = _host_submit_request(root, request, wait_seconds=wait_seconds, detach=detach)
    except C.ConfigError as exc:
        print(str(exc))
        return STOP
    except Exception as exc:  # ProtocolError/HostForwardError/OSError/ImportError 等统一出口
        code = getattr(exc, "code", type(exc).__name__)
        print(f"[STOP] {task.id}: 宿主转发不可用({code}): {exc}")
        _host_print_hints(code)
        return STOP
    return _host_render_response(task, resp)


# ------------------------------------------------------------------ 入口


def main(argv: list[str] | None = None) -> int:
    global _RUN_FORWARDED
    _utf8_self_stdio()  # 引擎自己的输出先锁 UTF-8 —— 管道对端一律按 UTF-8 解(见函数 docstring)
    parser = argparse.ArgumentParser(
        prog="run.py",
        description="项目命令的统一调用面 —— 只认 task id, 命令本体在包里单点定义。",
    )
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_run = sub.add_parser("run", help="校验前置后执行(常规路径只用它)")
    p_run.add_argument("task")
    p_run.add_argument("extra", nargs=argparse.REMAINDER, help="填进 <args> 占位符")
    p_run.add_argument("--detach", action="store_true", help="host = true 任务: 提交后立即返回, 不等时间块")
    p_run.add_argument(
        "--host-wait",
        type=float,
        default=None,
        metavar="SECONDS",
        help=f"host = true 任务: 等待时间块秒数(默认 {int(HOST_WAIT_DEFAULT)} 或环境变量 {HOST_WAIT_ENV})",
    )

    p_list = sub.add_parser("list", help="列出全部包与命令: 一级带「何时用」, 二级每包折成一行索引; --all 或给包路径时全展开")
    p_list.add_argument("path", nargs="?", default=None, help="只看某子树, 如 <父包>/<子包>(二级也逐条展开)")
    p_list.add_argument("--all", dest="show_all", action="store_true", help="二级也逐条展开(默认只折成每包一行索引)")

    p_show = sub.add_parser("show", help="打印展开后的真实命令, 不执行")
    p_show.add_argument("task")
    p_show.add_argument("extra", nargs=argparse.REMAINDER)

    p_usage = sub.add_parser("usage", help="只读汇总近 N 天 human 调用: Top N + 零调用清单(升降级依据)")
    p_usage.add_argument("--days", type=int, default=USAGE_DEFAULT_DAYS, help="自然日窗口天数(默认 30)")
    p_usage.add_argument("--by-repo", action="store_true", help="Top N 按仓库根哈希分组(默认跨 clone 合并)")

    p_add = sub.add_parser("add", help="收录一条命令进包(默认 dry-run, 默认二级)")
    p_add.add_argument("--id", required=True)
    p_add.add_argument("--pack", required=True)
    p_add.add_argument("--when", required=True, help=f"必填: 什么时候该调它(一级不超过 {C.MAX_TIER1_WHEN} 字符)")
    p_add.add_argument("--run", default=None, help="命令行(可用 <args> 占位符)")
    p_add.add_argument("--script", default=None, help="包内脚本名")
    p_add.add_argument("--args", nargs="*", default=[], help="传给脚本的固定参数")
    p_add.add_argument("--note", default="", help="环境陷阱判据: 为什么必须这么写")
    p_add.add_argument("--doc", default="", help="包内深读文档的相对路径(排障才读, 不进常规路径)")
    p_add.add_argument("--timeout", type=int, default=0)
    p_add.add_argument(
        "--tier",
        type=int,
        choices=C.VALID_TIERS,
        default=C.TIER2,
        help="层级: 2 二级(默认; list 里只进所在包的索引行) / 1 一级(list 默认带「何时用」)"
    )
    p_add.add_argument("--pin", action="store_true", help="标 *(高频命令记号; 只给一级, 二级带 pin 会被拒)")
    p_add.add_argument("--risky", action="store_true", help="高风险: run 时先打印命令")
    p_add.add_argument("--write", action="store_true", help="真的落盘(默认只打印)")

    args = parser.parse_args(argv)
    _RUN_FORWARDED = False  # 防上一条直接 cmd_run 调用留下的旗标影响本次流水判定
    dispatch = {
        "run": cmd_run,
        "list": cmd_list,
        "show": cmd_show,
        "usage": cmd_usage,
        "add": cmd_add,
    }
    if args.cmd == "run":
        # 唯一能同时覆盖成功 / 执行失败 / 前置失败 / 未知 id(SystemExit)的落点:
        # cmd_run 有三个 return 出口, 未知 id 在 _pick 里 raise SystemExit 不经 return。
        started = time.perf_counter()
        rc = STOP
        pending: BaseException | None = None
        try:
            rc = dispatch[args.cmd](args)
        except SystemExit:
            raise  # 停手行原样输出; rc 保持 STOP(未知 id)
        except (C.ConfigError, subprocess.TimeoutExpired) as exc:
            pending = exc
            rc = STOP if isinstance(exc, C.ConfigError) else FAILED
        finally:
            forwarded = _RUN_FORWARDED
            _RUN_FORWARDED = False
            if not forwarded:  # 外层转发(含转发失败)不落流水; 内层 daemon 作业本地执行照旧落一条
                _record_usage(args.task, rc, (time.perf_counter() - started) * 1000)
        if isinstance(pending, C.ConfigError):
            print(str(pending))
        elif isinstance(pending, subprocess.TimeoutExpired):
            print(f"[FAIL] 超时(按失败计, 不让卡死的命令挂住调用方)")
        return rc
    try:
        return dispatch[args.cmd](args)
    except C.ConfigError as exc:
        print(str(exc))
        return STOP
    except subprocess.TimeoutExpired:
        print(f"[FAIL] 超时(按失败计, 不让卡死的命令挂住调用方)")
        return FAILED


if __name__ == "__main__":
    sys.exit(main())
