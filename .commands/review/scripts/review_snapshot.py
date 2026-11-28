"""评审修复循环的增量快照 —— 自查通道的唯一机械判据(计划 26-11-29-0135, code-review skill 第 5 节(产出与裁决)).

pack 每轮把当前工作树拍成快照(tree hash: 临时 index `read-tree HEAD` + `add -A` + `write-tree`,
不碰真实 index, 尊重 .gitignore), 落 clone 本地 gitignored 缓存 `.review-cache/snapshot.json`;
下一轮 pack 现算「自本批首轮快照累计的可评增量行数 + 本轮批级敏感面/红线」:

- 增量行数 = **本批首条有效树 -> 当前工作树树** 的 numstat 增+删 和(首条有效树 = 首轮 pack
  快照, 即评审看到的那棵树; 增量是"自评审以来累计改了多少", 只随修复单调增长), 只数可评路径
  (review_content._counted, 与闸门行数实算同源); 二进制("-")不计行、其内容不做关键词扫描
  (跟踪态; 未跟踪二进制走批级全文扫描 —— 与 pack 预警面同口径)。
- 阈值 30 行(计划 D2): 增量 ≤30 且批级敏感面/红线为空 -> 自查通道允许; 超线或触面 -> 关闭
  (必须重派复评)。批级敏感面/红线由 pack 现算传入(与本轮 pack 的预警行同源)。
- **累计口径防洗**(评审 blocker): 大修判关闭后, 补 1 行再 pack 不会把增量洗成 1 —— 增量恒按
  首轮评审树累计。复评轮之后的再修同样按累计口径放不放行(多算不少算, fail-closed 方向安全)。
- fail-closed: 快照捕获失败 / 上轮快照缺失 / 缓存损坏 / 增量不可判定 -> 增量记 None, 自查通道
  关闭 —— 闸门见 None 判红, 不猜、不按「疑似小改」放行。缓存曾损坏的批次另有专用状态
  baseline_invalid: 本批基线永久失效(到换锚点), 输出行明说「重跑 pack 不会恢复」。
- 「本轮无 blocker 修复」不在这里判: 那是 SKILL 侧条件, 由提交闸门从 trailer 的 `blocker N` 机检
  (blocker ≥ 1 时 `· 自查` 一律无效)。
- 缓存是 clone 本地缓存: `.review-cache/` 在 review_content 排除面里(它自己的写入永不计入评审
  内容); 跨 clone 不存在 -> 按首批处理(自查不适用, 首轮评审照旧走全量)。

消费方: review_pack.py(写 + 回显) 与 check_review_trace.py(读末条记录机检 trailer `· 自查 <N> 行`)。
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from review_content import _counted, generated_paths  # noqa: E402

SNAPSHOT_REL = ".review-cache/snapshot.json"
SELFCHECK_LINE_LIMIT = 30  # 自查通道阈值(行); 超过必须重派复评 —— 计划 26-11-29-0135 D2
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


def _numstat_between(root: Path, old_tree: str, new_tree: str, gen: set[str]) -> int | None:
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
        if not _counted(path, gen):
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
        "anchor": None, "base_hash": None, "tree": None, "increment": None,
        "first_round": False, "corrupt": False, "baseline_invalid": False,
        "sensitive": [], "red": [],
    }
    rec.update(overrides)
    return rec


def corrupt_record() -> dict:
    """缓存不可读/损坏时的标准记录(闸门 fail-closed 用; 与 record_pack 同 schema)。"""
    return _record(corrupt=True)


def record_pack(root: Path, anchor: str, base_hash: str, sensitive_hits: list[str],
                red_hits: list[str]) -> dict:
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
    gen = generated_paths(root)
    entries, corrupt = _read_entries(root)
    same_anchor = [] if corrupt else [e for e in entries if e.get("anchor") == anchor]
    # 本批基线一旦失效(任意一轮缓存损坏), 该批不再重新建立基线: 损坏 -> 重跑 pack 不得把
    # 未经验证的当前树变成基线(否则增量 0 -> 允许, 与累计口径要防的洗基线同型)。失效直到换锚点
    # (新批次)或人工处理 —— fail-closed 方向安全, 大额修复只能走重派复评。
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
        info["increment"] = _numstat_between(root, baseline["tree"], tree, gen)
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


def selfcheck_line(info: dict) -> str:
    """pack 输出面的自查通道判据行(判定单点在这里; 闸门侧读 last_entry 的同一份记录)。"""
    limit = SELFCHECK_LINE_LIMIT
    if info.get("corrupt"):
        return "增量: 不可用(快照缓存损坏) -> 自查通道: 关闭(必须重派复评)"
    if info.get("baseline_invalid"):
        return ("增量: 不可用(本批基线已失效: 缓存曾损坏, 换锚点前不重建) -> "
                "自查通道: 关闭(重跑 pack 不会恢复, 必须重派复评)")
    if info.get("first_round"):
        return f"增量: 首轮(无上轮快照) -> 自查通道: 不适用(首轮评审, 阈值 {limit} 行只约束修复轮)"
    inc = info.get("increment")
    sens = info.get("sensitive") or []
    red = info.get("red") or []
    inc_txt = f"{inc} 行" if inc is not None else "不可用"
    if red:
        shown = "; ".join(red[:3]) + (f" 等 {len(red)} 个" if len(red) > 3 else "")
        return f"增量: {inc_txt} -> 自查通道: 关闭(本批触红线: {shown}, 必须重派复评)"
    if sens:
        shown = "; ".join(sens[:3]) + (f" 等 {len(sens)} 个" if len(sens) > 3 else "")
        return f"增量: {inc_txt} -> 自查通道: 关闭(本批触安全敏感面: {shown}, 必须重派复评)"
    if inc is None:
        return "增量: 不可用(快照捕获失败或上轮快照缺失) -> 自查通道: 关闭(必须重派复评)"
    if inc > limit:
        return f"增量: {inc} 行(阈值 {limit}) -> 自查通道: 关闭(超 {limit} 行, 必须重派复评)"
    return (f"增量: {inc} 行(阈值 {limit}) -> 自查通道: 允许(≤{limit} 行且未触敏感面/红线; "
            "若有 blocker 修复仍须重派复评, 提交闸门机检)")