"""评审修复循环的增量快照 —— 自查通道的唯一机械判据(计划 26-11-29-0135, code-review skill「修完再跑开轮」).

pack 每轮把当前工作树拍成快照(tree hash: 临时 index `read-tree HEAD` + `add -A` + `write-tree`,
不碰真实 index, 尊重 .gitignore), 落 clone 本地 gitignored 缓存 `.review-cache/snapshot.json`;
下一轮 pack 现算「自本批首轮快照累计的可评增量行数 + 本轮批级红线」(批级敏感面照记进记录, 只作信息):

- 增量行数 = **本批首条有效树 -> 当前工作树树** 的 numstat 增+删 和(首条有效树 = 首轮 pack
  快照, 即评审看到的那棵树; 增量是"自评审以来累计改了多少", 只随修复单调增长), 只数可评路径
  (review_content._counted, 与闸门行数实算同源); 二进制("-")不计行、其内容不做关键词扫描
  (跟踪态; 未跟踪二进制走批级全文扫描 —— 与 pack 预警面同口径)。
- 阈值 SELFCHECK_LINE_LIMIT(100 行; 计划 26-11-29-0135 D2 定 30, 26-12-13-1355 D6 提到 100): 增量
  ≤阈值 且批级红线为空 -> 自查通道允许; 超线或触红线 -> 关闭(首轮后须复评一轮; 复评之后不看行数,
  见下面「去向行」)。批级敏感面不再否决自查(D6), 快照记录里照旧记 sensitive(信息用; 「触敏感面必须评」
  那条规则不变)。两者由 pack 现算传入。
- **累计口径防洗**(评审 blocker): 大修判关闭后, 补 1 行再 pack 不会把增量洗成 1 —— 增量恒按
  首轮评审树累计。复评轮之后的再修同样按累计口径记(多算不少算; 但复评后的去向不看行数, 见「去向行」)。
- fail-closed: 快照捕获失败 / 上轮快照缺失 / 缓存损坏 / 增量不可判定 -> 增量记 None, 自查通道
  关闭 —— 闸门见 None 判红, 不猜、不按「疑似小改」放行。缓存曾损坏的批次另有专用状态
  baseline_invalid: 本批基线永久失效(到换锚点), 输出行明说「重跑 pack 不会恢复」。
- 去向行(selfcheck_line, 计划 26-12-13-1355 D6 修复循环封顶两轮): 快照记录只答「累计修复多少行、
  自查资格有没有被快照层面否决」; 评过几轮、最新一轮有没有修 blocker 来自台账(轮次历史不在快照里),
  由 review_pack 取好后当参数传进来(本模块不能 import review_handoff: handoff 模块级 import pack,
  pack 模块级 import 本模块, 再反向就是环)。去向判定单点 review_content.resolve_after_fix:
  首轮后 可自查闭合 / 复评一轮; 复评后 直接收批 / 又修 blocker 再核一轮。没有已收的轮不下结论 ——
  首轮记录照旧给首轮行, 最新一轮未收件或台账不可读时打「去向待定, 先收轮」。
  旧口径「超线一律必须重派复评」从此不再出现: 复评之后超线也是直接收批(复评后的修复不设行数上限)。
- 「本轮有没有修 blocker」不在这里判: 那是台账事实(review_handoff.round_facts); 提交闸门则从 trailer
  的 `blocker N` 机检(blocker ≥ 1 时 `· 自查` 无效)。
- 缓存是 clone 本地缓存: `.review-cache/` 在 review_content 排除面里(它自己的写入永不计入评审
  内容); 跨 clone 不存在 -> 按首批处理(自查不适用, 首轮评审照旧走全量)。

消费方: review_pack.py(写 + 回显去向行) 与 check_review_trace.py(读末条记录机检 trailer `· 自查 <N> 行`)。
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

# F-13(计划 26-12-28-0236): 同目录共享模块只在导入期间临时进 sys.path, 导入完原地恢复。
_saved_sys_path = list(sys.path)
sys.path.insert(0, str(Path(__file__).resolve().parent))
try:
    from review_content import (  # noqa: E402
        DEST_CLOSE,
        DEST_SELFCHECK,
        FACTS_NONE,
        FACTS_OPEN,
        FACTS_UNREADABLE,
        _counted,
        resolve_after_fix,
    )
finally:
    sys.path[:] = _saved_sys_path

SNAPSHOT_REL = ".review-cache/snapshot.json"
SELFCHECK_LINE_LIMIT = 100  # 自查通道阈值(行); 超过不能自查(首轮后须复评一轮) —— 计划 26-11-29-0135 D2 定 30, 26-12-13-1355 D6 提到 100
KEEP_ENTRIES = 20  # 缓存只留最近 N 条(每轮一条, 跨批自动被新批次挤出)


def _git_soft(root: Path, *args: str) -> bytes | None:
    """快照面 git 调用: 失败返回 None(增量不可判定 -> 自查 fail-closed), 不 SystemExit。

    与 review_content._git_bytes 的差别: 那边失败是环境/用法错误(fail-fast), 这边的失败语义是
    "本轮快照不可用" —— pack 是提示面(rc 恒 0), 闸门按 fail-closed 处理, 不能把 pack 打成 rc=2。
    """
    try:
        proc = subprocess.run(["git", *args], cwd=str(root), capture_output=True)
    except OSError:
        return None
    return proc.stdout if proc.returncode == 0 else None


def worktree_tree(root: Path) -> str | None:
    """当前工作树的 tree hash(临时 index, 不碰真实 index; 不可读/失败返回 None)。

    排除面两层: 临时 excludesFile 只写 `.review-cache/`(机件目录不得进快照树 —— 否则快照树自身
    随缓存内容变化而漂移, 基线比较被自己的记录污染); `core.excludesFile`
    指向该临时文件而非空值 —— 只额外压掉缓存目录, 不经 repo/global 的忽略清单改写可评集合
    (被全局忽略清单命中的可评文件进得了闸门行数、进不了快照树会让它们的修复增量恒为 0)。
    """
    idx = excl = None
    try:
        fd, idx = tempfile.mkstemp(prefix="review-snap-", suffix=".idx")
        os.close(fd)
        fd2, excl = tempfile.mkstemp(prefix="review-excl-", suffix=".gitignore")
        with os.fdopen(fd2, "w", encoding="utf-8") as fh:
            fh.write(".review-cache/\n")
    except OSError:
        for path in (idx, excl):  # 失败路径不留孤儿临时文件
            if path:
                try:
                    os.unlink(path)
                except OSError:
                    pass
        return None
    env = os.environ.copy()
    env["GIT_INDEX_FILE"] = idx
    try:
        for cmd in (
            ["git", "read-tree", "HEAD"],
            ["git", "-c", f"core.excludesFile={excl}", "add", "-A", "--", "."],
            ["git", "write-tree"],
        ):
            proc = subprocess.run(cmd, cwd=str(root), env=env, capture_output=True)
            if proc.returncode != 0:
                return None
        tree = proc.stdout.decode("ascii", "replace").strip()
        return tree or None
    except OSError:
        return None
    finally:
        for path in (idx, excl):
            try:
                os.unlink(path)
            except OSError:
                pass


def _numstat_between(root: Path, old_tree: str, new_tree: str) -> int | None:
    """两棵快照树之间的可评增量行数(增+删); git 失败返回 None。"""
    out = _git_soft(root, "-c", "core.quotepath=off", "diff", "--numstat", "--no-renames", old_tree, new_tree)
    if out is None:
        return None
    total = 0
    for line in out.decode("utf-8", "replace").splitlines():
        parts = line.split("\t")
        if len(parts) < 3:
            continue
        add, delete, path = parts[0], parts[1], parts[2].strip()
        if not _counted(path):
            continue
        if add == "-" or delete == "-":  # 二进制
            continue
        total += int(add) + int(delete)
    return total


def _snapshot_path(root: Path) -> Path:
    return root / SNAPSHOT_REL


def _read_entries(root: Path) -> tuple[list[dict], bool]:
    """(entries, corrupt): 文件不存在 -> ([], False); 存在但不可读/非合法结构 -> ([], True)。

    corrupt 与「从未记录」必须分开: 前者是异常态(自查 fail-closed), 后者才是首批(自查不适用)。
    """
    path = _snapshot_path(root)
    if not path.exists():
        return [], False
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return [], True
    entries = data.get("entries") if isinstance(data, dict) else None
    if not isinstance(entries, list):
        return [], True
    return [e for e in entries if isinstance(e, dict)], False


def last_entry(root: Path, anchor: str) -> dict | None:
    """本批次(锚点)最近一条快照记录; 无记录返回 None(首批/新 clone -> 自查不适用)。"""
    for entry in reversed(_read_entries(root)[0]):
        if entry.get("anchor") == anchor:
            return entry
    return None


def _record(**overrides) -> dict:
    """快照记录的统一构造器 —— 字段表集中此处(record_pack / corrupt_record 都从这里出发)。"""
    rec: dict = {
        "anchor": None,
        "base_hash": None,
        "tree": None,
        "increment": None,
        "first_round": False,
        "corrupt": False,
        "baseline_invalid": False,
        "sensitive": [],
        "red": [],
    }
    rec.update(overrides)
    return rec


def corrupt_record() -> dict:
    """缓存不可读/损坏时的标准记录(闸门 fail-closed 用; 与 record_pack 同 schema)。"""
    return _record(corrupt=True)


def record_pack(root: Path, anchor: str, base_hash: str, sensitive_hits: list[str], red_hits: list[str]) -> dict:
    """pack 收尾调用: 拍快照 + 现算增量, 追加缓存并返回判据字典。

    返回 {"anchor", "base_hash", "tree", "increment", "first_round", "corrupt", "sensitive", "red"}:
    - first_round=True: 本批无上轮记录(首批/新 clone) —— 自查不适用;
    - corrupt=True: 缓存存在但损坏 —— 不自证首批, 本次一律 fail-closed; 且本批基线永久失效
      (直到换锚点): 损坏后重跑 pack 不得把未经验证的当前树立成新基线(否则增量 0 -> 允许);
    - increment=None: 增量不可判定(快照捕获/diff 失败) —— 自查关闭。

    **增量基线 = 本批首条有效树(首轮快照 = 评审看到的那棵树), 不是最近一轮 pack**: 增量是
    「自评审以来累计改了多少」, 只随修复单调增长 —— 大修判关闭后补 1 行再 pack 仍是累计大数,
    洗不成「增量 1 -> 允许」(评审 blocker 的通路); 代价是复评轮之后的再修也按累计口径(fail-closed
    方向安全: 宁可多算不许少算)。
    """
    entries, corrupt = _read_entries(root)
    same_anchor = [] if corrupt else [e for e in entries if e.get("anchor") == anchor]
    # 本批基线一旦失效(任意一轮缓存损坏), 该批不再重新建立基线: 损坏 -> 重跑 pack 不得把
    # 未经验证的当前树变成基线(否则增量 0 -> 允许, 与累计口径要防的洗基线同型)。失效直到换锚点
    # (新批次)或人工处理 —— fail-closed 方向安全, 大额修复不能自查, 只能走复评一轮。
    baseline_invalid = corrupt or any(e.get("corrupt") for e in same_anchor)
    baseline = None if baseline_invalid else next((e for e in same_anchor if e.get("tree")), None)
    tree = None if baseline_invalid else worktree_tree(root)
    info = _record(
        anchor=anchor,
        base_hash=base_hash,
        tree=tree,
        increment=None,
        first_round=(not same_anchor) and not corrupt,
        corrupt=corrupt,
        baseline_invalid=baseline_invalid,
        sensitive=sorted(sensitive_hits),
        red=sorted(red_hits),
    )
    if tree and baseline is not None:
        info["increment"] = _numstat_between(root, baseline["tree"], tree)
    _append_entry(root, info)
    return info


def _append_entry(root: Path, info: dict) -> None:
    entries, corrupt = _read_entries(root)
    if corrupt:
        entries = []  # 损坏缓存直接重建, 不让坏条目继续参与判据
    anchor = info.get("anchor")
    keep = [e for e in entries if e.get("anchor") == anchor]
    others = [e for e in entries if e.get("anchor") != anchor]
    if len(keep) > 40:  # 防无限增长; 首条(基线)恒保留, 只裁中间的旧条目
        keep = keep[:1] + keep[-(40 - 1):]
    budget = max(KEEP_ENTRIES - len(keep) - 1, 0)
    entries = (others[-budget:] if budget else []) + keep
    entries.append(info)
    path = _snapshot_path(root)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps({"entries": entries}, ensure_ascii=False, indent=1), encoding="utf-8")
        tmp.replace(path)
    except OSError:
        pass  # 缓存写失败不拦 pack(提示面); 下一轮按"上轮快照缺失"fail-closed, 方向安全


def _snapshot_facts(info: dict) -> tuple[str, int | None, str | None]:
    """单条快照记录 -> (增量事实文案, 累计修复行数, 快照层面否决自查的原因); 只看这一条记录, 不下去向结论。

    去向还要叠加台账的轮次事实(评过几轮、最新一轮有没有修 blocker), 那在 selfcheck_line 里合。三个返回值:
    - 文案: 首轮记录返回空串(没有增量可言; 调用方按台账状态决定打首轮行还是按「不可核对」处理);
    - 累计修复行数: None = 不可判定(缓存损坏 / 基线失效 / 捕获失败), 不猜 —— 具体是哪种只写在文案里;
    - 否决原因: 行数可判定但批级红线非空(触红线的批不能自查), None = 快照层面不否决。
    不可判定的几种不另给否决原因: 去向段统一报「累计修复行数不可判定」, 原因看前面的文案, 不重复。
    批级敏感面不在这里否决(计划 26-12-13-1355 D6): 记录里的 sensitive 只作信息, 闸门同口径。
    """
    if info.get("corrupt"):
        return "增量: 不可用(快照缓存损坏)", None, None
    if info.get("baseline_invalid"):
        return ("增量: 不可用(本批基线已失效: 缓存曾损坏, 换锚点前不重建; 重跑 pack 不会恢复)", None, None)
    if info.get("first_round"):
        return "", None, None
    inc = info.get("increment")
    if inc is None:
        return "增量: 不可用(快照捕获失败或上轮快照缺失)", None, None
    red = info.get("red") or []
    if red:
        shown = "; ".join(red[:3]) + (f" 等 {len(red)} 个" if len(red) > 3 else "")
        return f"增量: {inc} 行", inc, f"本批触红线: {shown}"
    return f"增量: {inc} 行(阈值 {SELFCHECK_LINE_LIMIT})", inc, None


def _channel_text(fact: str, inc: int | None, blocked: str | None, rereviewed: bool) -> str:
    """去向行的自查资格段(`增量: … -> 自查通道: …`): 只陈述事实, 不含去留结论(结论由去向段给)。"""
    limit = SELFCHECK_LINE_LIMIT
    if rereviewed:
        return f"{fact} -> 自查通道: 不适用(已复评, 去向看有没有再修 blocker 或尺寸补派)"
    if inc is None:
        return f"{fact} -> 自查通道: 关闭"  # 增量不可判定: 自查无从核对(哪种原因见前面的文案)
    if blocked is not None:
        return f"{fact} -> 自查通道: 关闭({blocked})"
    if inc > limit:
        return f"{fact} -> 自查通道: 关闭(超 {limit} 行)"
    return f"{fact} -> 自查通道: 允许(≤{limit} 行且未触红线)"


def selfcheck_line(
    info: dict,
    facts: tuple[str, int, int],
    *,
    total: int | None = None,
    sensitive: bool = False,
    max_dispatch: int | None = None,
) -> str:
    """pack 输出面的去向行: 增量与自查资格的事实 + 修复后的去向。

    facts = review_handoff.ledger_facts 的返回 (状态, 已收轮数, 最新一轮 blocker 修复条数), 由 review_pack
    取好传进来(本模块不能 import review_handoff, 见模块头)。去向判定走 review_content.resolve_after_fix;
    total/sensitive/max_dispatch 是尺寸规则的输入(26-12-25-0949: 批涨过 400 行且已有轮派发不足固定表
    需求 -> 复评补派), review_pack 以现算值传入, 直调不传 = 旧口径(规则不参与)。
    没有已收的轮就不下结论(fail-closed):
    - 首轮记录且台账里没有已收的轮: 与从前一样给首轮行(首批首轮之前);
    - 其余没有已收的轮(没开过轮 / 最新一轮未收件): 事实照打, 去向待定, 先收轮;
    - 台账不可读: 事实照打, 去向待定。
    提交闸门的 `· 自查` 机检与这里同源(复评后不带自查字段, 超线不得自查): 改口径两处一起改。
    """
    state, rounds, blocker_fix = facts
    fact, inc, blocked = _snapshot_facts(info)
    if state in (FACTS_NONE, FACTS_OPEN):
        if not fact:  # 首轮记录: 评审还没发生, 去向无从谈起
            return (f"增量: 首轮(无上轮快照) -> 自查通道: 不适用"
                    f"(首轮评审, 阈值 {SELFCHECK_LINE_LIMIT} 行只约束修复轮)")
        return f"{_channel_text(fact, inc, blocked, False)} -> 本轮评审未收件, 去向待定, 先收轮"
    if not fact:
        # 快照是首轮记录、台账里却已有已收的轮: 快照缓存被重建过, 累计修复无从累计 -> 按不可判定走(不猜)
        fact, inc, blocked = "增量: 不可用(本批无首轮快照, 缓存被重建过)", None, None
    if state == FACTS_UNREADABLE:
        return f"{_channel_text(fact, inc, blocked, False)} -> 台账不可读, 去向待定(修好台账后重跑 pack)"
    dest, reason = resolve_after_fix(
        rounds,
        inc,
        blocker_fix > 0,
        SELFCHECK_LINE_LIMIT,
        blocked=blocked,
        total_lines=total,
        sensitive=sensitive,
        max_dispatch=max_dispatch,
    )
    head = _channel_text(fact, inc, blocked, rounds > 1)
    if dest == DEST_SELFCHECK:
        return (f"{head} -> 去向: 可自查闭合(已收 {rounds} 轮, {reason}) -> "
                f"填发现×修复对照表收批, trailer 记 `· 自查 {inc} 行`")
    if dest == DEST_CLOSE:
        return (f"{head} -> 去向: 复评后收批(已收 {rounds} 轮, {reason}) -> "
                "发现修完填对照表直接收批, trailer 不带 `· 自查`")
    label = "再核一轮" if rounds > 1 else "复评一轮"
    return (f"{head} -> 去向: {label}(已收 {rounds} 轮; {reason}) -> "
            "下一步: commands run review.dispatch --kind rereview")
