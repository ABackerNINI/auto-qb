"""包树的加载 / 校验 / 占位符展开。

引擎只认识两样东西: 「包」与「命令」。本模块**唯一读**的文件是 `.commands/*/config.toml` 与
`.agents/skills/*/commands.toml` —— 包里还有什么(私有配置 / 说明 / 别的脚本), 引擎不读、不扫描、不知道它们存在。

schema 只有四块, 且都只描述**结构**, 不描述"我们在做什么事":

    [pack]          包自己: 叫什么 / 管什么事 / 是否启用 / 脚本目录 / 是否已确认 / 默认层级(tier)
    [packs.<名>]    本包由哪些子包组成, 各自是否启用
    [tasks.<id>]    一条命令: 怎么跑 / 何时用 / 是否常显 / 层级(tier) / 是否族命令(family) / 走哪个 runner
    [runners.<名>]  本包为某个 runner 提供的入口脚本(引擎以子进程调用, 不 import 其代码)

凡是含义依赖"我们在做什么事"的键, 一律不属于这里 —— 它们该待在包自己的私有配置里,
由包的脚本自读。这样引擎才能对任何仓库、任何命令都成立。

层级(计划 26-12-06-2359 D2/D3): 命令分一级(tier = 1)与二级(tier = 2), **只影响 list 的默认视图** ——
一级带「何时用」整行显示, 二级折成所在包的一行 id 索引; `list --all` 或给包路径时全部展开。
隐藏不等于删除: 二级的 run / show 照常。tier 只影响展示, 不改变任何命令的执行。
"""

from __future__ import annotations

import os
import re
import shlex
import subprocess
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path

try:
    import tomllib  # Python 3.11+
except ModuleNotFoundError:  # pragma: no cover
    tomllib = None  # type: ignore[assignment]

CONFIG_NAME = "config.toml"
SKILL_CONFIG_NAME = "commands.toml"  # 内嵌在 skill 目录里的命令注册(计划 26-12-28-0236 D19)
PACKS_DIRNAME = ".commands"
SKILLS_DIRNAME = ".agents/skills"
PACK_ENV = "COMMAND_FLOW_PACK_DIR"  # 调包脚本时注入: 本包目录(让脚本自己找自己的配置)

# 三块 schema 各自允许的键。块内出现其它键一律 STOP ——
# 拼错的键会**静默失效**(你以为配了, 其实没生效, 输出里连痕迹都没有),
# 那比直接报错坏得多。付的价钱: 新增键必须先加进这里。
PACK_KEYS = {"name", "when", "enabled", "version", "origin", "scripts_dir", "confirmed", "tier"}
SUBPACK_KEYS = {"enabled"}
RUNNER_KEYS = {"script"}
RUNNER_NAME = re.compile(r"^[A-Za-z][A-Za-z0-9_-]*$")
TASK_KEYS = {
    "run", "script", "args", "when", "note", "doc", "timeout", "requires", "risky", "pin", "silent_success", "quiet_ok",
    "stream", "tier", "family", "runner"
}

DEFAULT_TIMEOUT = 600
MAX_DEPTH = 8  # 层级上限: 套得太深会让人下钻到迷路
MAX_PIN_PER_LEVEL = 8  # 一层视图里能浮出的常显命令上限 —— pin 是稀缺资源(见 _pin_warnings)

# 命令层级: 只影响 list 的默认视图(见模块 docstring), 不影响执行。
TIER1 = 1  # 一级: 默认视图里带「何时用」整行显示
TIER2 = 2  # 二级: 默认视图里只在所在包的索引行里出现; --all 或给包路径时展开
VALID_TIERS = (TIER1, TIER2)
MAX_TIER1_WHEN = 80  # 一级的「何时用」字符上限 —— 默认视图每行都付这份钱, 细节该放 note 或包内 references/

# `<skill-dir:NAME>` 的候选位置 —— 按此顺序找, 第一个存在的即命中。
SKILL_DIR_CANDIDATES = (
    ".agents/skills/{name}",
    ".codebuddy/skills/{name}",
    "~/.workbuddy-ai/skills/{name}",
    "~/.codebuddy/skills/{name}",
)

_PLACEHOLDER = re.compile(r"<([^<>\s]+)>")
# <args> 的内容是用户透传的 argv, 不是配置占位符: 先换成不含尖括号的哨兵展开配置,
# 严格残留检查过后再还原, 免得 argv 里的字面量(如 <python>)被当成未展开占位符 STOP(已知遗留①)。
_ARGS_SENTINEL = "\x00COMMANDS_ARGS\x00"
_ARGS_RE = re.compile(re.escape(_ARGS_SENTINEL))
# cmd.exe 下 % / ! / " 即使落在双引号内仍会被环境变量或延迟展开解释, 无法安全引用 -> fail-closed。
_UNQUOTEABLE = '%!"\r\n'
_UNQUOTED_META = set('&|^%!"<>\r\n')
_UNQUOTED_META_POSIX = _UNQUOTED_META | set("$`;()")


@contextmanager
def local_sys_path(extra: Path | str | None = None) -> Iterator[None]:
    """临时把脚本目录插入 sys.path, 退出即恢复原状(F-13), 不永久污染宿主进程。"""
    here = str(Path(extra or Path(__file__).resolve().parent))
    saved = list(sys.path)
    if here not in saved:
        sys.path.insert(0, here)
    try:
        yield
    finally:
        sys.path[:] = saved


class ConfigError(RuntimeError):
    """配置写错 / 展不开 —— 调用方应打印本异常文案并停手(退出码 1), 不静默降级。"""


# ------------------------------------------------------------------ 数据模型


@dataclass
class Task:
    """一条命令。`run` 与 `script` 二选一: 前者是命令行, 后者指向包内的脚本。"""

    id: str
    pack_path: str  # 所属包路径, 顶级为包名, 子包为 "<父>/<子>"
    run: list[str] = field(default_factory=list)
    script: str = ""
    args: list[str] = field(default_factory=list)
    when: str = ""
    note: str = ""
    doc: str = ""  # 包内"深读"文档的相对路径 —— 排障才读, 不进常规路径
    doc_path: Path | None = None  # 解析后的绝对路径; 指向不存在的文件在加载期即 STOP
    timeout: int = DEFAULT_TIMEOUT
    requires: list[str] = field(default_factory=list)
    risky: bool = False
    pin: bool = False
    # W2-4(计划 26-09-28-0157 §10): 成功路径只出结论行、不打「略过 N 行」提示 —— 给"成功即静默"
    # 的任务(test.full / test.pkg)声明; 信息类命令(kb.active 等)**不加**, 它们的有损摘要靠提示兜底。
    silent_success: bool = False
    # 命令成功静默(计划 26-12-10-1112): 成功路径不逐条打引擎的 `[ok] <task> (耗时)` 行 ——
    # 只压这一行, 不改输出内容/结论行/_emit/失败路径; 与 silent_success 相互独立(可只设其一或都设)。
    quiet_ok: bool = False
    # 前台长跑任务(kb.nav 这类常驻服务): stdio 直连终端 —— 输出实时可见、Ctrl-C 直达子进程;
    # 与默认捕获式路径(capture_output=True, 跑完才见输出)互斥, 且 timeout 不生效。
    stream: bool = False
    tier: int = TIER1  # 层级: 没写就继承**直接所在的包**(子包不继承父包); 只影响 list 的默认视图
    family: bool = False  # 族命令: 子命令写在 `--` 之后的第一位(如 `real.seed -- add`); 旧 id 找不到时引擎据此给族提示
    # runner 标记(计划 26-12-28-0236 2a): 非空 = 本任务由声明该 runner 的包入口脚本以子进程代跑;
    # 引擎只做标记检测, 不认识任何具体 runner 的实现; 未标即本地直跑(行为零变化)。
    runner: str = ""
    scripts_dir: Path | None = None  # 脚本所在目录(继承而来)
    pack_dir: Path | None = None  # 本包目录(<pack-dir> 的展开值)

    @property
    def kind(self) -> str:
        return "script" if self.script else "run"


@dataclass
class Runner:
    """一个 runner 声明: 名字 -> 包内入口脚本(引擎以子进程调用, 不 import 其代码)。"""

    name: str
    pack_path: str
    script: Path


@dataclass
class Pack:
    """一个包。包是**复用单位**: 整包复制即可带走, 连它自己的私有配置一起。"""

    name: str
    path: str  # 树中路径, 顶级为包名, 子包为 "父/子"
    dir: Path
    cfg_name: str = CONFIG_NAME  # 本包的命令注册文件名(.commands 下为 config.toml, 内嵌 skill 为 commands.toml)
    when: str = ""
    enabled: bool = True
    version: str = ""
    origin: str = ""
    tier: int = TIER1  # 本包任务的默认层级; 子包**不继承**(各看各的 [pack].tier)
    scripts_dir: Path | None = None
    doc_dir: Path | None = None  # `doc` 相对路径的基准: 顶级包是自己的目录, 子包**继承父包**
    tasks: dict[str, Task] = field(default_factory=dict)
    subs: dict[str, Pack] = field(default_factory=dict)


@dataclass
class Tree:
    root: Path
    packs: dict[str, Pack]  # 仅顶级
    tasks: dict[str, Task]  # 全树, id 唯一
    runners: dict[str, Runner] = field(default_factory=dict)  # 全树, runner 名唯一
    warnings: list[str] = field(default_factory=list)


# ------------------------------------------------------------------ 定位


def find_root(start: Path | None = None) -> Path:
    """仓库根: 从 start(默认本文件)向上找 `.git`(目录或 worktree 的 .git 文件)。"""
    cur = (start or Path(__file__).resolve()).resolve()
    if cur.is_file():
        cur = cur.parent
    for parent in (cur, *cur.parents):
        if (parent / ".git").exists():
            return parent
    raise ConfigError(f"[STOP] 找不到仓库根: 从 {cur} 向上没有 .git")


def find_skill_dir(name: str, root: Path | None = None) -> Path | None:
    """定位 skill 目录: 项目级 → 用户级; 都找不到返回 None(由调用方转 STOP)。

    **不猜**: 找不到就交给调用方停手, 而不是降级成"打印给人" —— 降级意味着
    "看起来跑过了", 那比报错坏得多。
    """
    base = Path(root or find_root())
    for tpl in SKILL_DIR_CANDIDATES:
        cand = Path(tpl.format(name=name)).expanduser()
        if not cand.is_absolute():
            cand = base / cand
        if cand.is_dir():
            return cand
    return None


# ------------------------------------------------------------------ 加载


def _read_toml(path: Path) -> dict:
    if tomllib is None:
        raise ConfigError("[STOP] 需要 Python 3.11+ 的 tomllib 才能读取 " + CONFIG_NAME)
    try:
        return tomllib.loads(path.read_text(encoding="utf-8"))
    except ValueError as exc:
        raise ConfigError(f"[STOP] {path} 不是合法 TOML: {exc}") from exc


def load_tree(root: Path | None = None) -> Tree:
    """扫描 `.commands/*/config.toml` 与 `.agents/skills/*/commands.toml`, 全量校验后返回。

    `.commands/` 下的包要求 `[pack].name` 等于目录名; 内嵌在 skill 里的命令注册
    (`commands.toml`) 只要求 `[pack].name` 全树唯一, 可与目录名不同(计划 26-12-28-0236 D19)。
    包名撞车与 task id 重复一律 STOP。
    """
    root = Path(root or find_root()).resolve()
    base = root / PACKS_DIRNAME
    tree = Tree(root=root, packs={}, tasks={})
    if base.is_dir():
        for entry in sorted(base.iterdir()):
            if not entry.is_dir():
                continue
            cfg = entry / CONFIG_NAME
            if not cfg.exists():
                tree.warnings.append(f"{entry.name}/ 下没有 {CONFIG_NAME} —— 不是包, 已跳过")
                continue
            pack = _load_pack(cfg, entry, tree, parent=None, enabled=True, depth=1, require_dir_name=True)
            _register_pack(tree, pack, cfg)
    skills_base = root / SKILLS_DIRNAME
    if skills_base.is_dir():
        for entry in sorted(skills_base.iterdir()):
            if not entry.is_dir():
                continue
            cfg = entry / SKILL_CONFIG_NAME
            if not cfg.exists():
                continue
            pack = _load_pack(cfg, entry, tree, parent=None, enabled=True, depth=1, require_dir_name=False)
            _register_pack(tree, pack, cfg)
    if not tree.packs:
        raise ConfigError(
            f"[STOP] {base} 与 {skills_base} 下没有任何包 —— "
            f"命令放在 {PACKS_DIRNAME}/<包名>/{CONFIG_NAME} 或 {SKILLS_DIRNAME}/<skill>/{SKILL_CONFIG_NAME}。"
        )
    tree.packs = dict(sorted(tree.packs.items()))
    tree.warnings.extend(_pin_warnings(tree))
    return tree


def _register_pack(tree: Tree, pack: Pack, cfg: Path) -> None:
    """顶级包入树: 包名全树唯一即 STOP(R-1)。"""
    if pack.name in tree.packs:
        raise ConfigError(
            f"[STOP] 包名撞车: {pack.name!r} ({cfg} 与 {tree.packs[pack.name].dir})"
            " —— [pack].name 全树唯一, 否则 run 无法判断调的是哪个包"
        )
    tree.packs[pack.name] = pack


def _pin_warnings(tree: Tree) -> list[str]:
    """标 *(pin)的命令过多 → WARN。

    pin 只能标在一级上(二级带 pin 在加载期就 STOP, 见 `_load_task`), 而 2026-09-29 起 list 默认平铺一级,
    pin 不再有"浮到父级"的行为, 只剩 * 记号 —— * 太多会稀释"高频命令"的锚点价值。
    这是纪律问题不是结构错误, 故 WARN 不 STOP。
    """
    out: list[str] = []
    stack: list[tuple[str, dict[str, Pack]]] = [("(一级)", tree.packs)]
    while stack:
        where, subs = stack.pop()
        pinned = [t.id for sub in subs.values() if sub.enabled for t in sub.tasks.values() if t.pin]
        if len(pinned) > MAX_PIN_PER_LEVEL:
            out.append(
                f"{where} 有 {len(pinned)} 条 * 常显标记(上限 {MAX_PIN_PER_LEVEL}): "
                "pin 只给「每次会话都要用」的命令 —— 滥用会让 * 失去锚点价值"
            )
        stack += [(pack.path, pack.subs) for pack in subs.values() if pack.subs]
    return out


def _load_pack(
    cfg_path: Path,
    pack_dir: Path,
    tree: Tree,
    parent: Pack | None,
    enabled: bool,
    depth: int,
    require_dir_name: bool = True,
) -> Pack:
    if depth > MAX_DEPTH:
        raise ConfigError(f"[STOP] 包层级超过 {MAX_DEPTH} 层: {pack_dir}")
    data = _read_toml(cfg_path)

    # 顶层未知键只 WARN: 它可能正是包私有配置的残留(引擎本就不该认识它)。
    for key in sorted(set(data) - {"pack", "packs", "tasks", "runners"}):
        tree.warnings.append(f"{pack_dir.name}: 顶层未知键 `{key}`(引擎不认识, 若为包私有配置请移出本文件)")

    raw_pack = data.get("pack")
    if not isinstance(raw_pack, dict):
        raise ConfigError(f"[STOP] {cfg_path} 缺 [pack] 段")
    _check_keys(raw_pack, PACK_KEYS, f"[pack] @ {cfg_path}")

    name = raw_pack.get("name")
    if not isinstance(name, str) or not name:
        raise ConfigError(f"[STOP] {cfg_path}: [pack].name 缺失或不是非空字符串: {name!r}")
    if require_dir_name and name != pack_dir.name:
        raise ConfigError(
            f"[STOP] {cfg_path}: [pack].name = {name!r} 与目录名 {pack_dir.name!r} 不一致"
            " —— 两处名字各写一份, 迟早会漂移"
        )
    if not raw_pack.get("confirmed"):
        raise ConfigError(f"[STOP] {cfg_path}: [pack].confirmed 缺失或为 false"
                          " —— 包是复用单位, 拷过来的包往往没核对过, 逐项确认后改为 true")

    scripts_name = raw_pack.get("scripts_dir") or ("scripts" if parent is None else None)
    if scripts_name:
        scripts_dir = pack_dir / scripts_name
    elif parent is not None:
        scripts_dir = parent.scripts_dir
    else:
        scripts_dir = pack_dir / "scripts"

    pack = Pack(
        name=name,
        path=name if parent is None else f"{parent.path}/{pack_dir.name}",
        dir=pack_dir,
        cfg_name=cfg_path.name,
        when=str(raw_pack.get("when", "")),
        enabled=bool(raw_pack.get("enabled", True)) if parent is None else enabled,
        version=str(raw_pack.get("version", "")),
        origin=str(raw_pack.get("origin", "")),
        tier=_tier(raw_pack.get("tier"), f"[pack] @ {cfg_path}"),
        scripts_dir=scripts_dir,
        # 深读文档属于"包族": 子包与父包共用一套 references/, 故基准继承而非各自一份
        doc_dir=pack_dir if parent is None else parent.doc_dir,
    )

    for tid, raw in sorted((data.get("tasks") or {}).items()):
        task = _load_task(tid, raw, pack, cfg_path)
        if task.id in tree.tasks:
            raise ConfigError(
                f"[STOP] task id 重复: {task.id}"
                f"({tree.tasks[task.id].pack_path} 与 {pack.path}) —— run 要能全局直达, 重名会让"
                "「调的是哪个」不可知"
            )
        tree.tasks[task.id] = task
        pack.tasks[task.id] = task

    raw_runners = data.get("runners")
    if raw_runners is not None:
        if not isinstance(raw_runners, dict):
            raise ConfigError(f"[STOP] {cfg_path}: [runners] 必须是个表")
        for rname, rraw in sorted(raw_runners.items()):
            where = f"[runners.{rname}] @ {cfg_path}"
            if not isinstance(rname, str) or not RUNNER_NAME.match(rname):
                raise ConfigError(f"[STOP] {where} 的 runner 名非法: {rname!r}(只认 [A-Za-z][A-Za-z0-9_-]*)")
            if not isinstance(rraw, dict):
                raise ConfigError(f"[STOP] {where} 必须是个表")
            _check_keys(rraw, RUNNER_KEYS, where)
            rel = rraw.get("script")
            if not isinstance(rel, str) or not rel.strip():
                raise ConfigError(f"[STOP] {where} 的 script 缺失或不是非空字符串(相对本包目录)")
            script = (pack_dir / rel).resolve()
            if not script.is_relative_to(pack_dir.resolve()):
                raise ConfigError(f"[STOP] {where} 的 script 越出本包目录: {rel}")
            if not script.is_file():
                raise ConfigError(f"[STOP] {where} 的 script 指向的文件不存在: {script}")
            if rname in tree.runners:
                prev = tree.runners[rname]
                raise ConfigError(f"[STOP] runner 名重复: {rname}({prev.pack_path} 与 {pack.path})")
            tree.runners[rname] = Runner(name=rname, pack_path=pack.path, script=script)

    for sub_name, raw in sorted((data.get("packs") or {}).items()):
        if not isinstance(raw, dict):
            raise ConfigError(f"[STOP] {cfg_path}: [packs.{sub_name}] 必须是个表")
        _check_keys(raw, SUBPACK_KEYS, f"[packs.{sub_name}] @ {cfg_path}")
        sub_dir = pack_dir / sub_name
        sub_cfg = sub_dir / CONFIG_NAME
        if not sub_cfg.exists():
            raise ConfigError(f"[STOP] {cfg_path} 注册了子包 {sub_name}, 但 {sub_cfg} 不存在")
        sub = _load_pack(sub_cfg, sub_dir, tree, parent=pack, enabled=bool(raw.get("enabled", True)), depth=depth + 1)
        pack.subs[sub.name] = sub

    return pack


def _load_task(tid: str, raw: object, pack: Pack, cfg_path: Path) -> Task:
    if not isinstance(raw, dict):
        raise ConfigError(f"[STOP] {cfg_path}: [tasks.{tid}] 必须是个表")
    _check_keys(raw, TASK_KEYS, f"[tasks.{tid}] @ {cfg_path}")

    run = raw.get("run", [])
    script = raw.get("script", "")
    if not run and not script:
        raise ConfigError(f"[STOP] {cfg_path}: tasks.{tid} 既无 run 也无 script")
    if run and script:
        raise ConfigError(f"[STOP] {cfg_path}: tasks.{tid} 的 run 与 script 只能二选一")
    if run:
        if not isinstance(run, list) or not all(isinstance(x, str) for x in run):
            raise ConfigError(f"[STOP] {cfg_path}: tasks.{tid} 的 run 必须是字符串数组")
    else:
        if not isinstance(script, str):
            raise ConfigError(f"[STOP] {cfg_path}: tasks.{tid} 的 script 必须是字符串")

    timeout = raw.get("timeout", DEFAULT_TIMEOUT)
    if isinstance(timeout, bool) or not isinstance(timeout, int) or timeout <= 0:
        raise ConfigError(f"[STOP] {cfg_path}: tasks.{tid} 的 timeout 非法: {timeout!r}(正整数秒)")

    def arr(key: str) -> list[str]:
        val = raw.get(key, [])
        if not isinstance(val, list) or not all(isinstance(x, str) for x in val):
            raise ConfigError(f"[STOP] {cfg_path}: tasks.{tid} 的 {key} 必须是字符串数组")
        return list(val)

    doc = raw.get("doc", "")
    if not isinstance(doc, str):
        raise ConfigError(f"[STOP] {cfg_path}: tasks.{tid} 的 doc 必须是字符串(相对本包目录)")
    doc_path: Path | None = None
    if doc:
        base = pack.doc_dir or pack.dir
        doc_path = base / doc
        # 指针指空 = 静默失效: 想看细节的人读不到, 只能回头整读包内 README —— 正是 doc 要防的事
        if not doc_path.is_file():
            raise ConfigError(f"[STOP] {cfg_path}: tasks.{tid} 的 doc 指向的文件不存在: {doc_path}"
                              " —— 深读指针必须指向包内真实文件")

    # 层级: 任务没写就继承**直接所在的包**(子包各看各的 [pack].tier, 不继承父包)。
    where = f"[tasks.{tid}] @ {cfg_path}"
    raw_tier = raw.get("tier")
    tier = pack.tier if raw_tier is None else _tier(raw_tier, where)
    if raw.get("pin", False) and tier != TIER1:
        # pin 是一级的高频记号: 二级在默认 list 里只进索引行, * 无处可显示 —— 并存说明配置自相矛盾, 停手。
        inherited = ", 继承自所在包" if raw_tier is None else ""
        raise ConfigError(
            f"[STOP] {where} 是二级(tier = {tier}{inherited})却标了 pin"
            " —— pin 是一级的高频记号, 二级在默认 list 里只进索引行; 要么去掉 pin, 要么给它写 tier = 1 升为一级"
        )

    # runner 标记只认合法标识符字符串: 不写即本地直跑; 布尔/数字/非法字符一律 STOP ——
    # 静默把 true 当成某个 runner 会让轻命令改道, 比报错坏得多。
    raw_runner = raw.get("runner", "")
    if not isinstance(raw_runner, str) or (raw_runner and not RUNNER_NAME.match(raw_runner)):
        raise ConfigError(f"[STOP] {where} 的 runner 非法: {raw_runner!r}"
                          " (只认 [A-Za-z][A-Za-z0-9_-]* 的非空字符串; 不写即本地执行)")

    # 族命令标记只认 true: 不写即不是族命令; false / 1 / "true" 这类写法说明手滑了, 一律 STOP ——
    # 尤其 "false" 经 bool() 会变成 True, 静默按族处理比报错坏得多。
    raw_family = raw.get("family")
    if raw_family is not None and raw_family is not True:
        raise ConfigError(f"[STOP] {where} 的 family 非法: {raw_family!r}(只认 true; 不写即不是族命令)")

    return Task(
        id=tid,
        pack_path=pack.path,
        run=list(run),
        script=str(script),
        args=arr("args"),
        when=str(raw.get("when", "")),
        note=str(raw.get("note", "")),
        doc=str(doc),
        doc_path=doc_path,
        timeout=int(timeout),
        requires=arr("requires"),
        risky=bool(raw.get("risky", False)),
        pin=bool(raw.get("pin", False)),
        silent_success=bool(raw.get("silent_success", False)),
        quiet_ok=bool(raw.get("quiet_ok", False)),
        stream=bool(raw.get("stream", False)),
        tier=tier,
        family=raw_family is True,
        runner=raw_runner,
        scripts_dir=pack.scripts_dir,
        pack_dir=pack.dir,
    )


def _tier(raw: object, where: str) -> int:
    """`tier` 只认整数 1 或 2; 缺省(键没写)返回一级。

    布尔必须单独拦: Python 里 bool 是 int 的子类, `True == 1` 且 `True in (1, 2)` 成立 —— 不拦的话
    `tier = true` 会被当成一级静默放行。字符串、其它数字同理: 非法值一律 STOP, 不按默认值降级
    (与未知键同源: "看起来配了, 其实没生效"比直接报错坏得多)。
    """
    if raw is None:
        return TIER1
    if isinstance(raw, bool) or not isinstance(raw, int) or raw not in VALID_TIERS:
        raise ConfigError(f"[STOP] {where} 的 tier 非法: {raw!r}(只认整数 1 或 2)")
    return raw


def _check_keys(raw: dict, allowed: set[str], where: str) -> None:
    for key in sorted(set(raw) - allowed):
        raise ConfigError(f"[STOP] {where} 出现未知键: {key}(允许: {', '.join(sorted(allowed))})")


# ------------------------------------------------------------------ 占位符


def expand(
    text: str,
    root: Path,
    args: str = "",
    strict: bool = True,
    pack_dir: Path | None = None,
    quote_values: bool = True,
) -> str:
    """展开 `<python>` / `<root>` / `<pack-dir>` / `<skill-dir:NAME>` / `<args>`; 残留其它尖括号即 STOP。

    `<python>` 取值即当前解释器 `sys.executable`, 与 `script =` 型任务同源(D10); 零配置零探测。
    占位符替换只作用于配置里的命令串: `<args>` 先换成哨兵, 严格检查配置残留后再还原用户透传的 argv
    文本, 因此 argv 里的 `<python>` 等字面量不再被误当占位符展开或触发残留 STOP(已知遗留①)。
    """
    has_args = "<args>" in text
    config_text = text.replace("<args>", _ARGS_SENTINEL) if has_args else text

    def _val(value: str) -> str:
        return _quote(value) if quote_values else value

    def sub(m: re.Match[str]) -> str:
        token = m.group(1)
        if token == "root":
            return _val(str(root))
        if token == "python":
            return _quote_python() if quote_values else sys.executable
        if token == "pack-dir":
            if pack_dir is None:
                raise ConfigError(f"[STOP] 无法展开 <pack-dir>: {text} —— 没有所属包目录")
            return _val(str(pack_dir))
        if token.startswith("skill-dir:"):
            name = token.split(":", 1)[1]
            found = find_skill_dir(name, root)
            if found is None:
                raise ConfigError(f"[STOP] 找不到 skill 目录: {name}(搜过 {', '.join(SKILL_DIR_CANDIDATES)})")
            return _val(str(found))
        return m.group(0)

    out = _PLACEHOLDER.sub(sub, config_text)
    if strict:
        left = _PLACEHOLDER.search(out)
        if left:
            raise ConfigError(
                f"[STOP] 残留无法展开的占位符 <{left.group(1)}>: {text}"
                " —— 引擎只认 <python> / <root> / <pack-dir> / <skill-dir:NAME> / <args>"
            )
    return _ARGS_RE.sub(lambda _: args, out) if has_args else out


def check_command(cmd: str, where: str = "", strict: bool = True) -> str:
    """F-15: 展开后的 shell 命令串不得残留未引用的元字符; 有即 STOP, 否则原样返回。

    口径: 引用做对(等价 Windows list2cmdline / POSIX shlex.quote)的参数与路径**正确传递**;
    cmd.exe 无法安全引用的 `% ! "` 由 `_quote` 直接 STOP, 配置里落单的未引用元字符由本函数 STOP。
    引号内的字符按已引用处理, 但 POSIX 双引号内 `$` / 反引号仍会命令替换、
    Windows 双引号内 `%` / `!` 仍会被环境变量/延迟展开解释, 同样 STOP(F16);
    POSIX 双引号包住 shlex.quote 串时单引号退化为字面量, 同样 STOP(F15),
    但 shlex.quote 的三段式转义 `'...'"'"'...'` 放行(F18); POSIX 反斜杠转义按已引用处理。
    """
    posix = os.name != "nt"
    meta = _UNQUOTED_META_POSIX if posix else _UNQUOTED_META
    label = f"{where}: " if where else ""
    quote = ""
    quote_start = 0
    i = 0
    while i < len(cmd):
        ch = cmd[i]
        if posix and ch == "\\" and quote != "'":
            i += 2
            continue
        if quote:
            if ch == quote:
                quote = ""
            elif posix and quote == '"':
                if ch in "$`":
                    raise ConfigError(f"[STOP] {label}展开后命令含未引用的元字符 {ch!r}: {cmd}")
                if ch == "'" and i >= 2 and cmd[i - 2:i + 3] == "'\"'\"'":
                    quote = ""  # shlex.quote 三段式转义中的合法双引号单引号段
                    i += 2
                    continue
                if ch == "'" and (i == quote_start + 1 or cmd[i - 1].isspace()):
                    raise ConfigError(f"[STOP] {label}展开后命令含未引用的元字符 {ch!r}: {cmd}")
            elif not posix and quote == '"' and ch in "%!":
                raise ConfigError(f"[STOP] {label}展开后命令含未引用的元字符 {ch!r}: {cmd}")
        elif ch == '"' or (posix and ch == "'"):
            quote = ch
            quote_start = i
        elif ch in meta:
            if ch in "<>" and not strict:
                m = _PLACEHOLDER.match(cmd, i)
                if m:
                    i = m.end()
                    continue
            raise ConfigError(f"[STOP] {label}展开后命令含未引用的元字符 {ch!r}: {cmd}")
        i += 1
    if quote:
        raise ConfigError(f"[STOP] {label}展开后命令引号未闭合: {cmd}")
    return cmd


def task_commands(task: Task, root: Path, args: list[str] | None = None, strict: bool = True) -> list[str]:
    """把一条 task 变成**可直接执行**的命令行数组(占位符已展开、引号与元字符已校验)。

    `args` 是 **argv 列表**, 不再经 join→split 往返(2026-09-27 P2): 旧链路把含空格的路径
    拆成两半, `_quote` 补在 split 之后救不回来。脚本类把列表原样接到 argv 末尾;
    命令类(`<args>` 占位符)在文本替换前对每个元素统一 `_quote`。

    `args` 非空却**无处可去**时 STOP —— 静默丢掉调用方给的参数, 就是让"看起来跑过了"悄悄发生
    (与引擎其余判据同源: 不静默降级)。
    """
    args = list(args or [])
    if args and not _takes_args(task):
        raise ConfigError(
            f"[STOP] {task.id} 不接参数(run 里没有 <args> 占位符), 但传入了: {args_text(args)}"
            " —— 要么去掉参数, 要么在包里给这条 run 补上 <args>"
        )
    if task.script:
        if task.scripts_dir is None:
            raise ConfigError(f"[STOP] {task.id}: 所属包没有脚本目录")
        script_path = task.scripts_dir / task.script
        if not script_path.exists():
            raise ConfigError(f"[STOP] {task.id}: 脚本不存在: {script_path}")
        return [check_command(args_text(_script_argv(script_path, task, args, strict)), task.id, strict)]
    text = args_text(args)
    return [check_command(expand(c, root, text, strict, pack_dir=task.pack_dir), task.id, strict) for c in task.run]


def _takes_args(task: Task) -> bool:
    """这条 task 吃不吃额外参数: 脚本类吃(接到 argv 末尾); 命令类得写了 `<args>` 占位符才算吃。"""
    return bool(task.script) or any("<args>" in cmd for cmd in task.run)


def _script_argv(script_path: Path, task: Task, args: list[str], strict: bool) -> list[str]:
    import sys
    argv = [sys.executable, str(script_path)]
    argv += [
        expand(a, find_root(), " ".join(args), strict, pack_dir=task.pack_dir, quote_values=False)
        for a in task.args
    ]
    argv += args  # 原始 argv 元素, 由 args_text 统一引用一次 —— 不拆不拼
    return argv


def args_text(args: list[str]) -> str:
    """argv 列表 → 拼进 shell 命令串的形态: 逐元素按宿主 shell 转义口径引用。"""
    return " ".join(_quote(x) for x in args)


def _quote(text: str) -> str:
    """单个 argv 元素或路径值的 shell 引用: Windows 以 list2cmdline 为基、POSIX 用 shlex.quote。

    list2cmdline 面向 CreateProcess, 不含空格但含 cmd.exe 元字符(& | < > ^)的 token 不会加引号,
    在 `shell=True` 下仍会逃逸 —— 故对这类 token 再补一层双引号(等价于 cmd.exe 的 shell 引用)。
    `% ! "` 与换行即使在 cmd.exe 双引号内仍会被解释, 无法安全引用 -> STOP(保守默认, F-15)。
    """
    if any(ch in text for ch in _UNQUOTEABLE):
        raise ConfigError(f"[STOP] 参数/路径含无法安全引用的元字符: {text!r}")
    if os.name != "nt":
        return shlex.quote(text)
    out = subprocess.list2cmdline([text])
    if not (out.startswith('"') and out.endswith('"')) and any(ch in out for ch in "&|<>^"):
        out = f'"{out}"'
    return out


def _quote_python(exe: str = "") -> str:
    """`<python>` 的 shell 转义口径: Windows cmd.exe `shell=True` 用双引号, POSIX 用 shlex.quote。

    与闸门展开器 / 同步钩子同口径(D10); 解释器路径含引号时直接 STOP, 不拼出可逃逸的命令文本。
    """
    path = exe or sys.executable
    if '"' in path:
        raise ConfigError(f"[STOP] 解释器路径含非法双引号: {path!r}")
    return _quote(path)


def pack_env(task: Task) -> dict[str, str]:
    """调包脚本时注入的环境: 只告知本包目录, 配置由脚本自己找。"""
    if task.scripts_dir is None:
        return {}
    return {PACK_ENV: str(task.scripts_dir.parent)}
