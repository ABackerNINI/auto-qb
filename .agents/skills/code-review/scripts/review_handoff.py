"""评审交接机械面: findings 台账内核(计划 26-11-29-0639 机件一 / B1)。

一份台账、全程引用路径 -- reviewer 只写一次 findings JSON, 之后所有消费方(引文校验 / 修复 / 复评 /
档案 / trailer 计数 / 去向事实)都从同一份 `control/ledger.json` 读, 谁也不重述。

落点(机械派生, 不由 agent 起名):
  .review-cache/findings/<anchor12>/            <- anchor12 = snapshot.json 末条记录 anchor 前 12 位
    control/ledger.json                        <- 单一累积台账, 唯一权威
    r<N>/inbox/findings-<face>.json            <- reviewer 交件面(本文件只读)
    r<N>/brief-<for>.md                        <- 下游 prompt(brief 生成)

子命令:
  ingest  [--file F] [--batch B] [--root DIR] [--window N] [--strict]
          收件 -> 校验字段/枚举 -> 赋 id F1..Fn -> 按 (run, file, quote) 合并去重 ->
          合并键只在同一轮内生效(claims 并列, severity 取高, line 取较小者);
          跨轮同 (file, quote) 各成一条, 由复评核对闭合而不重报(重报记 dup_of 旧 id) ->
          复用 review_pack._verify 做引文校验并回写 verdict -> 给本次入账的发现写初值处置
          (计划 26-12-13-1355 D12, 规则见 _initial_state; by=script) -> 打印逐条 PASS/REFUTE 与汇总。
          无 --file 时读当前轮 <批>/r<N>/inbox/findings-*.json; N = 台账编号最大的 run
          (runs 为空退 r1); 同一轮分面多次 ingest 都落这一轮, 不另开轮。
          带 --file 时逐文件按 <批>/r<N>/inbox/ 路径推断轮次(F-19): 混轮(跨多个 r<N>
          或部分文件不在轮路径上)拒收 rc=2 并提示分轮交件, 不再只看首个文件错归。
          台账不存在时建账(runs 为空), 但绝不伪造 runs.<N>.verify.*(B2 的 verify 写入)。
  disp    --set F3=fix F5=issue [F7=drop] [--note TEXT] [--batch B] [--root DIR]
          回写 disposition(state 取 fix|issue|drop|nit, by=agent); 未知 id / 非法枚举 rc=2。
          agent 写过的处置任何一次入账都不覆盖(主 agent 不同意初值才改)。
  brief   --for fix|rereview [--batch B] [--root DIR]
          生成 <批>/r<N>/brief-<for>.md(清单路径 + 增量 diff 取法 + 纪律 + 回报格式)。
          形态只有两种(计划 26-12-13-1355 D6: 定点核验已并入复评): fix = 过检且处置 fix 的清单;
          rereview = 上轮存活发现(过检且处置不是 drop)+ 增量 diff, 只答闭合与否与增量新问题, 不重开
          全批清单。传 --for verify 报用法错误 rc=2 并提示改用 rereview。
  counts  [--batch B] [--root DIR]
          输出 trailer 五个值: 修 / 入池 / 检 P/T / 轮。派生规则(单点在计划 §03 机件一):
          检T = 入账条数(含 REFUTE); 检P = verdict=pass 条数; 修 = disposition=fix 且 pass;
          入池 = disposition=issue 且 pass; 前四只数非 void run; 轮 = 非 void 的 review+rereview
          run 计数(verify 与作废重派不计)。
          fail-closed: 本批任一非 void run 没有 verify.post 的 pass|unverified -> rc=1 拒出。

去向事实(round_facts / ledger_facts, 计划 26-12-13-1355 D6): 读台账取「修复后的去向」判定要的三件事实 ——
已收轮数、最新一轮的 blocker 修复条数、最新一轮是否已收; 判定本身是 review_content.resolve_after_fix,
消费方是 review.pack 的去向行(未收 / 没有台账 / 台账不可读都不下结论)。import 方向: 本文件模块级
import review_pack, review_pack 只能在函数内局部 import 本文件(模块级反向 import 会成环), 所以去向行
落在 review_snapshot, 事实由 review_pack 取好后当参数传进去。

退出码: 0 成功 / 1 判据不通过(counts 拒出, 或 ingest --strict 遇 REFUTE) / 2 用法或环境错误。
用法错误一律多打一行「下一步」。台账写入一律 .tmp + replace 原子落盘; 写失败不静默。

本文件只做 B1 的 findings 面; dispatch / verify 属 B2, 台账 schema 已留好
runs.<N>.verify.* 与 runs.<N>.void 的位置。零改动面: review_pack.py / review_snapshot.py /
review_content.py / check_review_trace.py。
"""

from __future__ import annotations

import argparse
import contextlib
import io
import json
import re
import shutil
import sys
from datetime import datetime
from pathlib import Path

# F-13(计划 26-12-28-0236): 同目录共享模块只在导入期间临时进 sys.path, 导入完原地恢复。
_saved_sys_path = list(sys.path)
sys.path.insert(0, str(Path(__file__).resolve().parent))
try:
    # 共享判定面: 批目录落在 .review-cache/ 下(该前缀已在可评排除面里); 引文校验复用同一份 _verify,
    # 不造第二个校验器(计划 §03 命令面末段)。
    from review_content import (  # noqa: E402
        FACTS_COLLECTED,
        FACTS_NONE,
        FACTS_OPEN,
        FACTS_UNREADABLE,
        SNAPSHOT_CACHE_PREFIX,
        gate_rules,
    )
    from review_pack import (  # noqa: E402
        DEFAULT_WINDOW, RELEVANCES, SEVERITIES, _resolve_root, _verify, anchor_commit, batch_base_hash,
        numstat_batch, untracked_batch,
    )
finally:
    sys.path[:] = _saved_sys_path

FINDINGS_ROOT_REL = f"{SNAPSHOT_CACHE_PREFIX}findings"
SNAPSHOT_REL = f"{SNAPSHOT_CACHE_PREFIX}snapshot.json"
KEEP_BATCHES = 20  # 建新批目录时按 mtime 保留最近 N 个(本批恒保留)
DISPOSITIONS = ("fix", "issue", "drop", "nit")
# 处置写入方(disposition.by): script = ingest 写的初值, 同一轮再次入账时按新值重算; agent = disp 回写,
# 任何一次入账都不覆盖。没有 by 键的处置来自旧台账, 一律按 agent 写的处理(宁可不覆盖)。
DISP_BY_SCRIPT = "script"
DISP_BY_AGENT = "agent"
VERIFY_PASS_STATES = ("pass", "unverified")  # counts 闸只认这两态(anomaly 态翻转拒出)
ROUND_KINDS = ("review", "rereview")  # 轮 = 非 void 的这两类 run 计数(旧台账的 verify 轮照常解析, 只是不计)
BRIEF_FORMS = ("fix", "rereview")  # 定点核验(verify)已并入复评: 计划 26-12-13-1355 D6
MAX_WINDOW = 100  # --window 上界: 再大就等于放弃行号定位, 只留引文全等
_SEV_RANK = {name: idx for idx, name in enumerate(SEVERITIES)}  # blocker=0 最高


def _die(msg: str, nxt: str) -> None:
    """用法/环境错误: rc=2, 并给一行下一步(项目约定)。"""
    print(f"[FAIL] {msg}", file=sys.stderr)
    print(f"下一步: {nxt}", file=sys.stderr)
    raise SystemExit(2)


def _flat(value: object) -> str:
    """不受信字段进输出前单行化, 堵输出行注入。"""
    return "".join(ch if ch.isprintable() else " " for ch in str(value))


def _now() -> str:
    return datetime.now().strftime("%y-%m-%d-%H%M")


def _window_arg(value: str) -> int:
    """--window 正整数范围校验; 非法值走 argparse 的 rc=2 + 下一步通路。"""
    try:
        window = int(value)
    except ValueError:
        raise argparse.ArgumentTypeError(f"必须是整数: {value!r}") from None
    if not 1 <= window <= MAX_WINDOW:
        raise argparse.ArgumentTypeError(f"必须在 1..{MAX_WINDOW} 之间: {window}")
    return window


def _brief_form_arg(value: str) -> str:
    """--for 取值校验: verify 已并入复评, 传它单独给一句去向(其余非法值交给 choices 的通用报错)。

    放在 argparse 的 type 上: 用法错误在任何 IO(解析批键 / 读台账 / 写 brief)之前就以 rc=2 止步。
    """
    if value == "verify":
        raise argparse.ArgumentTypeError("verify 已退役(定点核验已并入复评), 用 --for rereview")
    return value


def _read_json(path: Path, what: str) -> object:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        _die(f"{what} 不存在: {path}", "先跑 commands run review.pack / review.findings.ingest")
    except (UnicodeDecodeError, OSError) as exc:
        _die(f"{what} 读取失败(需 UTF-8): {exc}", "检查文件编码后重试")
    except (json.JSONDecodeError, RecursionError, ValueError) as exc:
        _die(f"{what} 不是合法 JSON: {exc}", "修正 JSON 后重试")


def _atomic_write_text(path: Path, text: str) -> None:
    """写 .tmp 再 replace: 台账/brief 不留半截文件。失败清掉 .tmp 并抛 OSError。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    try:
        tmp.write_text(text, encoding="utf-8")
        tmp.replace(path)
    except OSError:
        try:
            tmp.unlink()
        except OSError:
            pass
        raise


def _write_ledger(path: Path, ledger: dict) -> None:
    try:
        _atomic_write_text(path, json.dumps(ledger, ensure_ascii=False, indent=1) + "\n")
    except OSError as exc:
        _die(f"台账写入失败: {exc}", "检查 .review-cache/findings 目录权限后重试")


# --------------------------------------------------------------------------- 批次键


def _findings_root(root: Path) -> Path:
    return root / FINDINGS_ROOT_REL


def _snapshot_entry_soft(root: Path) -> dict | None:
    """snapshot.json 末条记录(取不到/坏/空一律 None); 用于「批键是否合法」的旁路判定。"""
    path = root / SNAPSHOT_REL
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError, RecursionError, ValueError):
        return None
    entries = data.get("entries") if isinstance(data, dict) else None
    if not isinstance(entries, list) or not entries or not isinstance(entries[-1], dict):
        return None
    return entries[-1]


def _snapshot_anchor12(root: Path) -> str | None:
    entry = _snapshot_entry_soft(root)
    if entry is None:
        return None
    anchor = entry.get("anchor")
    if isinstance(anchor, str) and re.fullmatch(r"[0-9a-fA-F]{12,40}", anchor.strip()):
        return anchor.strip().lower()[:12]
    return None


def _snapshot_last_entry(root: Path) -> dict:
    """snapshot.json 末条记录; 缺失/不可解析/空记录一律 rc=2(不降级回手抄)。"""
    path = root / SNAPSHOT_REL
    if not path.is_file():
        _die(f"找不到 {SNAPSHOT_REL}(没有可派生的批次键)", "先跑 commands run review.pack")
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError, RecursionError, ValueError) as exc:
        _die(f"snapshot.json 不可解析: {exc}", "先跑 commands run review.pack 重写缓存")
    entries = data.get("entries") if isinstance(data, dict) else None
    if not isinstance(entries, list) or not entries:
        _die("snapshot.json 没有记录(entries 为空)", "先跑 commands run review.pack")
    entry = entries[-1]
    if not isinstance(entry, dict):
        _die("snapshot.json 末条记录不是对象", "先跑 commands run review.pack 重写缓存")
    return entry


def _resolve_batch(root: Path, batch_arg: str | None) -> tuple[str, dict | None]:
    """返回 (anchor12, snapshot 末条记录或 None)。

    --batch 显式指定: 12 位 hex 直接用; 其余按前缀在已有批目录里消歧(命中多/零 -> rc=2)。
    省略 --batch: 读 snapshot.json 末条 anchor 前 12 位; anchor 缺失/形状非法 -> 「锚点歧义」rc=2。
    """
    if batch_arg:
        raw = batch_arg.strip().lower()
        if not raw:
            _die("--batch 不能为空", "传 12 位 anchor 或省略以按 snapshot.json 派生")
        if re.fullmatch(r"[0-9a-f]{12}", raw):
            # 只认两种合法来源: 批目录已存在, 或与 snapshot 末条 anchor 前 12 位吻合。
            # 拼错 12 位 hex 时静默新建批目录会把一批 findings 分裂到孤儿目录, 必须拒。
            if _batch_dir(root, raw).is_dir() or _snapshot_anchor12(root) == raw:
                return raw, None
            _die(f"批键不存在: {raw}", "先跑 commands run review.pack 或检查批键")
        base = _findings_root(root)
        matches = (
            sorted(p.name
                   for p in base.iterdir() if p.is_dir() and p.name.lower().startswith(raw)) if base.is_dir() else []
        )
        if len(matches) > 1:
            _die(
                f"锚点歧义: --batch {batch_arg} 匹配多个批目录: {', '.join(matches)}",
                "改用 12 位 anchor 全值重试",
            )
        if not matches:
            _die(f"--batch {batch_arg} 未匹配任何批目录", "先跑 commands run review.pack 再重试")
        return matches[0], None

    entry = _snapshot_last_entry(root)
    anchor = entry.get("anchor")
    if not isinstance(anchor, str) or not re.fullmatch(r"[0-9a-fA-F]{12,40}", anchor.strip()):
        _die(
            "锚点歧义: snapshot.json 末条记录的 anchor 缺失或形状非法",
            "先跑 commands run review.pack 重写当前批缓存",
        )
    return anchor.strip().lower()[:12], entry


def _snapshot_meta(root: Path, anchor12: str) -> tuple[str, str]:
    """建账时的 anchor / base_hash 取自末条快照(仅当 anchor 前 12 位吻合); 取不到就留空。"""
    entry = _snapshot_entry_soft(root)
    if entry is None:
        return anchor12, ""
    anchor = entry.get("anchor")
    if isinstance(anchor, str) and anchor.strip().lower()[:12] == anchor12:
        return anchor.strip().lower(), str(entry.get("base_hash") or "")
    return anchor12, ""


def _batch_dir(root: Path, anchor12: str) -> Path:
    return _findings_root(root) / anchor12


def _ledger_path(root: Path, anchor12: str) -> Path:
    return _batch_dir(root, anchor12) / "control" / "ledger.json"


def _prune_batches(findings_root: Path, keep_name: str) -> None:
    """按 mtime 保留最近 KEEP_BATCHES 个批目录, 本批恒保留; 删失败只警告不静默。"""
    if not findings_root.is_dir():
        return
    dirs = [p for p in findings_root.iterdir() if p.is_dir()]
    try:
        dirs.sort(key=lambda p: p.stat().st_mtime, reverse=True)
    except OSError:
        return
    others = [p for p in dirs if p.name != keep_name]
    for stale in others[KEEP_BATCHES - 1:]:
        try:
            shutil.rmtree(stale)
        except OSError as exc:
            print(f"[warn] 旧批目录清理失败(不影响本批): {stale}: {exc}", file=sys.stderr)


# --------------------------------------------------------------------------- 台账


def _new_ledger(anchor: str, base_hash: str) -> dict:
    # runs 为空: ingest 自己登记本轮; verify.* 只由 B2 的 verify 写, 这里绝不伪造。
    return {"anchor": anchor, "base_hash": base_hash, "runs": {}, "findings": []}


def _load_ledger(path: Path, *, create: bool, anchor: str = "", base_hash: str = "") -> dict:
    if not path.is_file():
        if not create:
            _die(f"台账不存在: {path}", "先跑 commands run review.findings.ingest 建账")
        return _new_ledger(anchor, base_hash)
    try:
        raw = path.read_text(encoding="utf-8")
    except (UnicodeDecodeError, OSError) as exc:
        _die(f"台账结构损坏(读取失败): {exc}", "检查台账文件编码/权限后重试")
    # 与 B2 dispatch 的契约: dispatch 先建空台账(0 字节或 {})并纳入 control manifest,
    # 初始化由首个 ingest 完成; 空壳不是损坏, 补缺省键后照常走。
    if create and not raw.strip():
        return _new_ledger(anchor, base_hash)
    try:
        data = json.loads(raw)
    except (json.JSONDecodeError, RecursionError, ValueError) as exc:
        _die(f"台账结构损坏(不是合法 JSON): {exc}", "检查台账 JSON 后重试; 不自动重建, 避免吞掉已有裁决")
    if not isinstance(data, dict):
        _die("台账结构损坏(顶层不是对象)", "检查台账 JSON 后重试; 不自动重建, 避免吞掉已有裁决")
    has_findings = isinstance(data.get("findings"), list) and bool(data["findings"])
    if create and not has_findings:
        # 空壳: 只补缺失键, 不覆盖已有值(exit 前不写盘)
        data.setdefault("anchor", anchor)
        data.setdefault("base_hash", base_hash)
        data.setdefault("runs", {})
        data.setdefault("findings", [])
    if not isinstance(data.get("runs"), dict) or not isinstance(data.get("findings"), list):
        _die(
            f"台账结构损坏(runs/findings 形态非法): {path}",
            "检查台账 JSON 后重试; 不自动重建, 避免吞掉已有裁决",
        )
    for key, run in data["runs"].items():
        if not isinstance(run, dict):
            _die(f"台账结构损坏: runs.{key} 不是对象: {path}", "修正台账后重试; 不自动重建, 避免吞掉已有裁决")
    for finding in data["findings"]:
        if not isinstance(finding, dict):
            _die(f"台账结构损坏: findings 含非对象条目: {path}", "修正台账后重试; 不自动重建, 避免吞掉已有裁决")
    return data


def _run_no(key: str) -> int:
    m = re.fullmatch(r"r(\d+)", key)
    return int(m.group(1)) if m else -1


def _current_run_no(runs: dict) -> int:
    """当前轮 = 台账编号最大的 run; runs 为空(刚建账)才退 r1, 不预开下一轮。"""
    nums = [n for n in (_run_no(k) for k in runs) if n >= 0]
    return max(nums, default=1)


def _run_of_file(path: Path, batch_dir: Path) -> int | None:
    """--file 落在 <批>/r<N>/inbox/ 下时按路径定轮(重试不另开轮); 否则 None。"""
    try:
        rel = path.resolve().relative_to(batch_dir.resolve())
    except (ValueError, OSError):
        return None
    parts = rel.parts
    if len(parts) >= 3 and re.fullmatch(r"r\d+", parts[0]) and parts[1] == "inbox":
        return int(parts[0][1:])
    return None


def _state_of(bucket: object, key: str = "state") -> str:
    if isinstance(bucket, dict):
        value = bucket.get(key)
        if isinstance(value, str):
            return value.strip().lower()
    return ""


def _verify_post_state(run: object) -> str:
    """runs.<N>.verify.post 归一: 支持 "pass" / "PASS 26-11-29-0740" / {"state": "pass"}。"""
    if not isinstance(run, dict):
        return ""
    verify = run.get("verify")
    if not isinstance(verify, dict):
        return ""
    post = verify.get("post")
    if isinstance(post, dict):
        post = post.get("state")
    if not isinstance(post, str):
        return ""
    token = post.strip().split()
    return token[0].lower() if token else ""


# --------------------------------------------------------------------------- 去向事实


def _ledger_for_facts(path: Path) -> dict | None:
    """去向事实面的台账软读取 -> 台账, 或 None(读不出 / 结构损坏)。

    形态校验复用 _load_ledger(不另抄一份); create=True 让「文件不在 / 空壳」直接得到空台账。_die 的
    rc=2 与它的 [FAIL] 行在这里拦掉: 留着会出现「[FAIL] 前缀 + rc=0」的组合, 误导读输出的 agent。
    """
    try:
        with contextlib.redirect_stderr(io.StringIO()):
            return _load_ledger(path, create=True)
    except SystemExit as exc:
        if exc.code != 2:
            raise
        return None


def round_facts(ledger: dict) -> tuple[str, int, int]:
    """已解析的台账 -> (状态, 已收轮数, 最新一轮 blocker 修复条数); 口径见 ledger_facts。不读盘。"""
    runs = ledger.get("runs") or {}
    live = sorted(
        (key for key, run in runs.items() if _run_no(key) >= 0 and isinstance(run, dict) and not run.get("void")),
        key=_run_no,
    )
    if not live:
        return (FACTS_NONE if not runs else FACTS_OPEN), 0, 0
    # 与 counts 同口径(fail-closed): 任一非 void 轮没收都算未收, 不只看编号最大的那条 —— 收尾出不了
    # 五值的台账, 去向也不该先下结论。
    if any(_verify_post_state(runs[key]) not in VERIFY_PASS_STATES for key in live):
        return FACTS_OPEN, 0, 0
    rounds = sum(1 for key in live if runs[key].get("kind") in ROUND_KINDS)
    if not rounds:
        return FACTS_OPEN, 0, 0  # 活着的只有不计轮的旧 verify 轮: 没有可据以判去向的已收轮
    latest = live[-1]
    blocker_fix = sum(
        1 for f in ledger.get("findings") or []
        if isinstance(f, dict) and f.get("run") == latest and f.get("severity") == "blocker" and
        _state_of(f.get("verdict")) == "pass" and _state_of(f.get("disposition")) == "fix"
    )
    return FACTS_COLLECTED, rounds, blocker_fix


def ledger_facts(root: Path, anchor12: str) -> tuple[str, int, int]:
    """读台账取修复后去向判定要的事实(计划 26-12-13-1355 D6) -> (状态, 已收轮数, 最新一轮 blocker 修复条数)。

    - 已收轮数 = 非 void 的 review + rereview run 数, 与 counts 的「轮」同口径(作废重派与旧台账的
      verify 轮不计);
    - 最新一轮 = 编号最大的非 void run(不论 kind): 只数它里面「严重度 blocker、过检、处置 fix」的发现
      —— 更早几轮的发现已经被后一轮核过, 不算「本轮之后修了 blocker」; 作废轮的条目一律不算;
    - 已收 = 每条非 void 轮的 verify.post 都是 pass|unverified。未收(评审者还没交件 / post 没跑 / 只有
      作废轮)返回 (FACTS_OPEN, 0, 0): 轮数恒 0, 交给 resolve_after_fix 会被拒 —— 调用方不得据此判
      去向(fail-closed)。
    台账不在或还是空壳 -> (FACTS_NONE, 0, 0); 台账在但读不出 / 结构损坏 -> (FACTS_UNREADABLE, 0, 0)。
    本函数不走 _die 的 rc=2: pack 是提示面, 台账坏了不该打挂它; 真正消费台账的命令(ingest/counts)照常 rc=2。
    """
    ledger = _ledger_for_facts(_ledger_path(root, anchor12))
    if ledger is None:
        return FACTS_UNREADABLE, 0, 0
    return round_facts(ledger)


def max_dispatch_of(root: Path, anchor12: str) -> int | None:
    """读台账取各非 void 轮派发最大值(26-12-25-0949 方案 D, 去向尺寸规则的覆盖输入)。

    与 ledger_facts 同款软读取: 台账不在/空壳给 None(没有活轮), 读不出/结构损坏也给 None —— pack 是
    提示面不走 _die; None 一旦与 total_lines 一起传进 resolve_after_fix 会被「成对」校验拦下, 调用方
    只在 facts 已收时才把两者一起传(fail-closed 不另设通道)。
    """
    ledger = _ledger_for_facts(_ledger_path(root, anchor12))
    if ledger is None:
        return None
    return max_dispatch_runs(ledger.get("runs") or {})


# --------------------------------------------------------------------------- ingest


def _normalize(item: object, source: Path, index: int, face: str) -> dict:
    """收件归一: 契约错误(缺字段/坏枚举/坏类型)一律 rc=2, 不写半条。"""
    if not isinstance(item, dict):
        _die(f"{source.name} 第 {index} 条不是 JSON 对象", "按 skill 收轮·产出 findings schema 重写该条")
    missing = [k for k in ("file", "line", "quote", "severity", "relevance", "fix") if k not in item]
    if "claim" not in item and "claims" not in item:
        missing.append("claim")
    if missing:
        _die(f"{source.name} 第 {index} 条缺字段: {', '.join(missing)}", "补齐字段后重新交件")
    if item["severity"] not in SEVERITIES:
        _die(
            f"{source.name} 第 {index} 条 severity 非法: {item['severity']!r}",
            f"改用 {'|'.join(SEVERITIES)} 之一",
        )
    if item["relevance"] not in RELEVANCES:
        _die(
            f"{source.name} 第 {index} 条 relevance 非法: {item['relevance']!r}",
            f"改用 {'|'.join(RELEVANCES)} 之一",
        )
    if not isinstance(item["file"], str) or not item["file"]:
        _die(f"{source.name} 第 {index} 条 file 必须是非空字符串", "填仓库相对路径后重新交件")
    if not isinstance(item["line"], int) or isinstance(item["line"], bool) or item["line"] < 1:
        _die(f"{source.name} 第 {index} 条 line 必须是正整数", "填 1 起的行号后重新交件")
    if not isinstance(item["quote"], str):
        _die(f"{source.name} 第 {index} 条 quote 必须是字符串", "填源码单行连续片段后重新交件")
    if not isinstance(item["fix"], str):
        _die(f"{source.name} 第 {index} 条 fix 必须是字符串", "填修法后重新交件")
    raw_claims = item["claims"] if "claims" in item else [item["claim"]]
    if not isinstance(raw_claims, list) or not raw_claims:
        _die(f"{source.name} 第 {index} 条 claims 必须是非空数组", "至少给一条问题描述")
    claims = []
    for claim in raw_claims:
        if not isinstance(claim, str) or not claim.strip():
            _die(f"{source.name} 第 {index} 条 claims 含空值/非字符串", "claims 逐条给非空问题描述")
        if claim not in claims:
            claims.append(claim)
    return {
        "file": item["file"],
        "line": item["line"],
        "quote": item["quote"],
        "severity": item["severity"],
        "claims": claims,
        "relevance": item["relevance"],
        "fix": item["fix"],
        "face": face,
    }


def _face_of(path: Path) -> str:
    m = re.fullmatch(r"findings-(.+)\.json", path.name)
    return m.group(1) if m else path.stem


def _merge_claims(dst: list, extra: list) -> None:
    for claim in extra:
        if claim not in dst:
            dst.append(claim)


def _verify_finding(finding: dict, root: Path, window: int) -> tuple[bool, str]:
    probe = {
        "file": finding["file"],
        "line": finding["line"],
        "quote": finding["quote"],
        "severity": finding["severity"],
        "claim": (finding.get("claims") or [""])[0],
        "relevance": finding["relevance"],
        "fix": finding.get("fix", ""),
    }
    return _verify(probe, root, window)


def _initial_state(finding: dict) -> str | None:
    """处置初值(计划 26-12-13-1355 D12): 从上往下第一条命中为准; None = 不写处置。

    引文没过校验(refute)不写处置, 它本来就不进 修/入池; nit 不论相关性只留痕; 不相关入池;
    其余(相关且不是 nit)当场修。只看台账里已有的 verdict/severity/relevance, 不另做判断。
    """
    if _state_of(finding.get("verdict")) != "pass":
        return None
    if finding.get("severity") == "nit":
        return "nit"
    if finding.get("relevance") == "不相关":
        return "issue"
    return "fix"


def _is_agent_disposition(disposition: object) -> bool:
    """处置是不是 agent 写的: by=agent, 或旧台账没有 by 键(一律按 agent 处理, 与 _seed_disposition
    同口径) —— 只有 by=script 的才是脚本初值。"""
    return disposition is not None and not (isinstance(disposition, dict) and disposition.get("by") == DISP_BY_SCRIPT)


def _seed_disposition(finding: dict) -> None:
    """给本次入账的发现落初值处置; 只动脚本自己写的(by=script), agent 写过的一律不碰。

    初值是 (verdict, severity, relevance) 的函数: 同一轮再次入账时按合并与引文校验后的新值重算,
    不停在旧值上(引文校验翻成 refute 时脚本初值随之撤掉, 与「refute 不带处置」一致)。
    """
    current = finding.get("disposition")
    if _is_agent_disposition(current):
        return  # agent 用 disp 写的, 或旧台账里没有 by 键的: 都按 agent 写的处理
    state = _initial_state(finding)
    if state is None:
        finding.pop("disposition", None)
        return
    finding["disposition"] = {"state": state, "note": "", "at": _now(), "by": DISP_BY_SCRIPT}


def cmd_ingest(args: argparse.Namespace) -> int:
    root = _resolve_root(args.root, require_git=False)
    anchor12, _ = _resolve_batch(root, args.batch)
    batch_dir = _batch_dir(root, anchor12)
    ledger_path = _ledger_path(root, anchor12)
    new_batch = not ledger_path.is_file()  # 首次建账 = 新批; 即使 dispatch 已预建 inbox 目录也要裁剪
    anchor, base_hash = _snapshot_meta(root, anchor12)
    ledger = _load_ledger(ledger_path, create=True, anchor=anchor, base_hash=base_hash)

    run_source = "台账当前轮"
    if args.file:
        files = [Path(p) for p in args.file]
        missing = [str(p) for p in files if not p.is_file()]
        if missing:
            _die(f"--file 不存在: {', '.join(missing)}", "检查路径后重试, 或不带 --file 读本轮 inbox")
        # F-19(计划 26-12-28-0236 §04 波次 3): 逐文件推断轮次, 混轮拒收并提示分轮交件
        inferred = [(p, _run_of_file(p, batch_dir)) for p in files]
        found_runs = sorted({r for _p, r in inferred if r is not None})
        if len(found_runs) > 1 or (found_runs and any(r is None for _p, r in inferred)):
            labels = ", ".join(f"r{r}" for r in found_runs)
            _die(
                f"混轮交件拒收: --file 逐文件推断出 {labels} 或多个轮次(不得跨轮合并入账)",
                "分轮交件: 按轮分别调用 review.findings.ingest, 每次只传同一轮 r<N>/inbox/ 下的收件",
            )
        path_run = found_runs[0] if found_runs else None
        if path_run is None:
            run_no = _current_run_no(ledger["runs"])
        else:
            run_no = path_run
            run_source = "--file 路径"
    else:
        run_no = _current_run_no(ledger["runs"])

    run_key = f"r{run_no}"
    existing_run = ledger["runs"].get(run_key)
    if isinstance(existing_run, dict) and existing_run.get("void"):
        _die(f"{run_key} 本轮已作废, 不得再收件", "先跑 review.dispatch 开新轮")
    print(f"轮次: {run_key} (来源: {run_source})")
    if not args.file:
        inbox = batch_dir / run_key / "inbox"
        files = sorted(inbox.glob("findings-*.json"))
        if not files:
            _die(
                f"未找到收件: {inbox}/findings-<face>.json",
                "让 reviewer 写收件文件(零发现也必须交 []), 或先跑 review.dispatch 建本轮目录",
            )
    inbox_dir = batch_dir / run_key / "inbox"
    try:
        (batch_dir / "control").mkdir(parents=True, exist_ok=True)
        inbox_dir.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        _die(f"批目录创建失败: {exc}", "检查 .review-cache/findings 权限后重试")

    incoming: list[dict] = []
    faces: list[str] = []
    for path in files:
        data = _read_json(path, f"收件 {path.name}")
        if not isinstance(data, list):
            _die(f"收件 {path.name} 必须是 JSON 数组(零发现交 [])", "按 skill 收轮·产出 schema 重写收件")
        face = _flat(_face_of(path))  # 文件名不可信: 写 runs.faces 与打印前先单行化
        if face not in faces:
            faces.append(face)
        for idx, item in enumerate(data, 1):
            incoming.append(_normalize(item, path, idx, face))

    run = ledger["runs"].setdefault(run_key, {"kind": "review", "faces": [], "void": False})
    if not isinstance(run.get("faces"), list):
        run["faces"] = []
    for face in faces:
        if face not in run["faces"]:
            run["faces"].append(face)
    run.setdefault("void", False)

    working: list[dict] = ledger["findings"]
    touched: list[dict] = []
    merges = new_count = 0
    for rec in incoming:
        # 合并键 = (run, file, quote) 精确全等: 只在同一轮内合并(分面档 2-3 个面看同一棵树,
        # 行号本就一致); 跨轮各成一条 —— 复评应核对闭合而不重报, 真重报则记 dup_of 并照实计数。
        hit = next(
            (
                f for f in working
                if f.get("run") == run_key and f.get("file") == rec["file"] and f.get("quote") == rec["quote"]
            ),
            None,
        )
        if hit is not None:
            # merged 记"并列条数": 只在新信息进来时 +1, 同件重放(重试)不虚增
            changed = False
            if _SEV_RANK.get(rec["severity"], 99) < _SEV_RANK.get(str(hit.get("severity")), 99):
                hit["severity"] = rec["severity"]
                changed = True
            if rec["line"] < int(hit.get("line", rec["line"])):
                hit["line"] = rec["line"]
                changed = True
            before = len(hit.get("claims") or [])
            _merge_claims(hit.setdefault("claims", []), rec["claims"])
            if len(hit["claims"]) > before:
                changed = True
            if not hit.get("fix") and rec["fix"]:
                hit["fix"] = rec["fix"]
                changed = True
            if hit.get("relevance") != "相关" and rec["relevance"] == "相关":
                hit["relevance"] = "相关"
                changed = True
            merged_faces = str(hit.get("face", "")).split("|")
            if rec["face"] not in merged_faces:
                hit["face"] = f"{hit.get('face')}|{rec['face']}" if hit.get("face") else rec["face"]
                changed = True
            if changed:
                hit["merged"] = int(hit.get("merged", 1)) + 1
            merges += 1
            if hit not in touched:
                touched.append(hit)
        else:
            # 跨轮同 (file, quote) 不合并: 新条目入当前 run, 用 dup_of 留一条追溯线索
            # (不参与任何计数), 避免把活轮重报并回已作废的旧轮后被永久排除。
            dup = next(
                (f for f in working if f.get("file") == rec["file"] and f.get("quote") == rec["quote"] and f.get("id")),
                None,
            )
            new = {
                "id": None,
                "run": run_key,
                "face": rec["face"],
                "merged": 1,
                "file": rec["file"],
                "line": rec["line"],
                "quote": rec["quote"],
                "severity": rec["severity"],
                "claims": list(rec["claims"]),
                "relevance": rec["relevance"],
                "fix": rec["fix"],
            }
            if dup is not None:
                new["dup_of"] = dup["id"]
                # 2026-12-13 评审交回 minor: 旧条目已有 agent 裁决(issue/drop/nit)时继承它, 不给新条目
                # 落脚本初值 —— 否则复评把同一引文再报一次(相关、非 nit)就被 _seed_disposition 翻回 fix,
                # agent 上一轮的判断被推翻。by=agent / 旧台账无 by 键都算 agent, 按原样整块继承。
                # 旧条目只有脚本初值(by=script)时不继承: 它本就该按本次的 verdict/severity/relevance 重算。
                if _is_agent_disposition(dup.get("disposition")):
                    old = dup["disposition"]
                    new["disposition"] = dict(old) if isinstance(old, dict) else old
            working.append(new)
            touched.append(new)
            new_count += 1

    ids = [
        int(m.group(1)) for f in working if isinstance(f.get("id"), str)
        for m in [re.fullmatch(r"F(\d+)", f["id"])] if m
    ]
    next_id = 1 + max(ids, default=0)
    for finding in working:
        if not finding.get("id"):
            finding["id"] = f"F{next_id}"
            next_id += 1

    passed = refuted = 0
    for finding in touched:
        ok, reason = _verify_finding(finding, root, args.window)
        finding["verdict"] = {
            "state": "pass" if ok else "refute",
            "reason": reason,
            "at": _now(),
        }
        label = (
            f"{finding['id']} {_flat(finding['file'])}:{_flat(finding['line'])} "
            f"[{_flat(finding['severity'])}]"
        )
        print(f"[{'PASS' if ok else 'REFUTE'}] {label} {_flat(reason)}")
        if ok:
            passed += 1
        else:
            refuted += 1

    # 初值处置在引文校验之后写(初值看的就是本次校验出的 verdict); 只动本次入账的条目, 早先轮次里
    # 没被再次入账的条目原样不动。
    for finding in touched:
        _seed_disposition(finding)

    _write_ledger(ledger_path, ledger)
    # 裁剪放在台账写盘成功之后: 契约错误/引文校验前失败的 rc=2 路径不得删任何旧批目录。
    if new_batch:
        _prune_batches(_findings_root(root), anchor12)
    print(
        f"汇总: 收件 {len(incoming)} 条 / 新增 {new_count} 条 / 合并 {merges} 次 / "
        f"通过 {passed} / 弃 {refuted}(轮 {run_key}, 面 {'+'.join(faces) if faces else '无'})"
    )
    print(f"台账: {_flat(ledger_path)}")
    if refuted:
        print("被弃条目仍入账(verdict=refute), 不进入 修/入池 计数; 加 --strict 可让本命令 rc=1")
    return 1 if refuted and args.strict else 0


# --------------------------------------------------------------------------- disp


def cmd_disp(args: argparse.Namespace) -> int:
    root = _resolve_root(args.root, require_git=False)
    anchor12, _ = _resolve_batch(root, args.batch)
    ledger_path = _ledger_path(root, anchor12)
    ledger = _load_ledger(ledger_path, create=False)
    by_id = {f.get("id"): f for f in ledger["findings"] if f.get("id")}

    updates: list[tuple[dict, str]] = []
    for spec in args.set:
        if "=" not in spec:
            _die(f"--set 条目缺 '=': {spec}", "按 --set F3=fix F5=issue 的形式传")
        fid, state = (part.strip() for part in spec.split("=", 1))
        if state not in DISPOSITIONS:
            _die(
                f"--set {fid} 的 disposition 非法: {state!r}",
                f"改用 {'|'.join(DISPOSITIONS)} 之一",
            )
        finding = by_id.get(fid)
        if finding is None:
            _die(f"未知 finding id: {fid}", "先跑 commands run review.findings.ingest, 并按台账里的 id 裁决")
        updates.append((finding, state))

    at = _now()
    for finding, state in updates:
        # by=agent: 之后任何一次入账都不覆盖这条裁决(ingest 的初值只重算脚本自己写的)
        finding["disposition"] = {"state": state, "note": args.note or "", "at": at, "by": DISP_BY_AGENT}
        note = f" note={_flat(args.note)}" if args.note else ""
        print(f"{finding['id']} disposition={state}{note}")

    _write_ledger(ledger_path, ledger)
    print(f"汇总: 回写 {len(updates)} 条裁决(台账 {_flat(ledger_path)})")
    return 0


# --------------------------------------------------------------------------- brief


def _rel(root: Path, path: Path) -> str:
    try:
        return path.relative_to(root).as_posix()
    except ValueError:
        return path.as_posix()


def _finding_bullet(finding: dict) -> str:
    claims = " | ".join(_flat(c) for c in (finding.get("claims") or []))
    return (
        f"- {finding.get('id')} {_flat(finding.get('file'))}:{_flat(finding.get('line'))} "
        f"[{_flat(finding.get('severity'))}] {claims} | 修法: {_flat(finding.get('fix') or '')}"
    )


def _brief_text(
    form: str,
    root: Path,
    anchor12: str,
    ledger_path: Path,
    run_dir: Path,
    ledger: dict,
    run_no: int,
) -> str:
    anchor_rev = ledger.get("anchor") if re.fullmatch(r"[0-9a-f]{40}", str(ledger.get("anchor") or "")) else "HEAD"
    # 作废轮的发现不进入任何下游清单(与 counts 只数非 void run 同口径)
    live = {key for key, run in ledger.get("runs", {}).items() if isinstance(run, dict) and not run.get("void")}
    findings = [f for f in ledger["findings"] if isinstance(f, dict) and f.get("run") in live]
    passed = [f for f in findings if _state_of(f.get("verdict")) == "pass"]
    if form == "fix":
        selected = [f for f in passed if _state_of(f.get("disposition")) == "fix"]
        scope = "只修 disposition=fix 且 verdict=pass 的条目; 不扩面, 不改无关文件。"
    else:
        # rereview 采用原「定点核验」的形态(计划 26-12-13-1355 D6: 两种复评形态合一, 复评最多一轮,
        # 只核上轮发现闭合没有、修复有没有引入新问题, 不再整批重报)。存活 = 过检且未被显式 drop 的条目
        # (未裁决也算存活, 不替 agent 猜); 作废轮与 REFUTE 的条目已被上面的 live / passed 滤掉。
        selected = [f for f in passed if _state_of(f.get("disposition")) != "drop"]
        scope = "只答上轮存活发现是否闭合 + 增量 diff 里的新问题; 不重开全批清单。"

    dispatch_rel = _rel(root, run_dir.parent / "control" / "dispatch.md")
    # 红线文案从闸门配置读(lane.toml [review].gate_config), 代码不内嵌项目红线路径
    reds, _warns = gate_rules(root, quiet=True)
    red_text = " / ".join(reds) if reds else "闸门配置 red_lines"
    lines = [
        f"# 评审下游单: {form} (批 {anchor12} / r{run_no})",
        "",
        "## 读这些文件",
        f"- 台账(唯一权威, 不要手抄 JSON): {_rel(root, ledger_path)}",
        f"- 本轮收件面: {_rel(root, run_dir / 'inbox')}/",
        f"- 本单: {_rel(root, run_dir / f'brief-{form}.md')}",
        f"- 派遣单(契约/三钉/阅读范围/加固类约定): {dispatch_rel}",
        "",
        "## 清单",
        scope,
        "",
    ]
    lines.extend([_finding_bullet(f) for f in selected] or ["(清单为空)"])
    lines += [
        "",
        "## diff 取法",
        f"- 全批: git -c core.quotepath=off diff {anchor_rev} -- .",
        "- 增量 diff: 先 git status --porcelain 取本轮改动路径, 再 "
        f"git -c core.quotepath=off diff {anchor_rev} -- <改动路径>",
        "",
        "## 纪律",
    ]
    if form == "fix":
        lines += [
            "- 只改清单内文件; 不提交, 不跑 pytest/uv; 单条命令预期 <= 2 分钟。",
            f"- 不碰 {red_text}(红线); 不重命名或删除清单外文件。",
            "- 改完再跑一次 review.pack 看去向行; 去向是复评时另跑 review.dispatch 开新 run"
            "(--kind rereview, 不复用本轮)。",
        ]
    else:
        lines += [
            f"- 只读: 除 {_rel(root, run_dir / 'inbox')}/ 内文件外不得写任何文件; 零发现也必须交 []。",
            f"- 不提交; 不跑 pytest/uv; 单条命令预期 <= 2 分钟; 不碰 {red_text}。",
            f"- findings 交件: {_rel(root, run_dir / 'inbox')}/findings-<face>.json",
        ]
    lines += [
        "",
        "## 回报格式",
        "- 正文只回一行摘要; findings 正文只落收件文件, 不贴进回报。",
    ]
    if form == "fix":
        lines.append("- 例: 修复 3 条 / 仍存 0 条 / 新增 0 条")
    else:
        lines.append("- 例: 闭合 2 / 未闭合 1 / 新增 0")
    return "\n".join(lines) + "\n"


def cmd_brief(args: argparse.Namespace) -> int:
    # 形态守卫(与 dispatch 的 --kind 同款): CLI 面由 argparse 的 type 先拦, 这里兜住编程面直调
    # (后续批次的开轮命令会自动带上轮清单, 走的就是这条直调路径)。
    if args.for_ == "verify":
        _die("--for verify 已退役(定点核验已并入复评)", "改用 commands run review.findings.brief --for rereview")
    if args.for_ not in BRIEF_FORMS:
        _die(f"--for 非法: {args.for_!r}", f"改用 {'|'.join(BRIEF_FORMS)} 之一")
    root = _resolve_root(args.root, require_git=False)
    anchor12, _ = _resolve_batch(root, args.batch)
    batch_dir = _batch_dir(root, anchor12)
    ledger_path = _ledger_path(root, anchor12)
    ledger = _load_ledger(ledger_path, create=False)
    run_no = _current_run_no(ledger["runs"])  # 落当前轮, 不预开 r<N+1>
    run_key = f"r{run_no}"
    current_run = ledger["runs"].get(run_key)
    if isinstance(current_run, dict) and current_run.get("void"):
        _die(f"{run_key} 本轮已作废, 不得写入 brief", "先跑 review.dispatch 开新轮")
    run_dir = batch_dir / run_key
    text = _brief_text(args.for_, root, anchor12, ledger_path, run_dir, ledger, run_no)
    out = run_dir / f"brief-{args.for_}.md"
    try:
        _atomic_write_text(out, text)
    except OSError as exc:
        _die(f"brief 写入失败: {exc}", "检查批目录权限后重试")
    print(_flat(out))
    return 0


# --------------------------------------------------------------------------- 计数与 trailer 生成


def _live_runs(ledger: dict) -> dict:
    """非 void 有效轮(_run_no>=0 且为 dict 且未作废): counts_of 五值与 trailer blocker 共用口径。

    修 blocker / 计五值 / 判 blocker_fix 都只认这批活轮 —— void 轮的发现不参与, 否则自查闭合的
    trailer 会带 void 轮的旧 blocker 被提交闸门误判红(code-review 评审 C1)。
    """
    return {
        key: run
        for key, run in ledger["runs"].items() if _run_no(key) >= 0 and isinstance(run, dict) and not run.get("void")
    }


def counts_of(ledger: dict) -> tuple[int, int, int, int, int]:
    """台账 -> (修, 入池, 检P, 检T, 轮): 与 cmd_counts 同口径, 但不做 fail-closed 校验。

    抽出来给 trailer 生成器复用(计划 26-12-13-1355 D7/D14): 打印 trailer 的命令现算五值, 不另抄
    一套派生规则。只数非 void 轮; 轮 = 非 void 的 review+rereview run 数。
    """
    live = _live_runs(ledger)
    findings = [f for f in ledger["findings"] if f.get("run") in live]
    total = len(findings)
    passed = sum(1 for f in findings if _state_of(f.get("verdict")) == "pass")
    fixing = sum(
        1 for f in findings if _state_of(f.get("verdict")) == "pass" and _state_of(f.get("disposition")) == "fix"
    )
    pooled = sum(
        1 for f in findings if _state_of(f.get("verdict")) == "pass" and _state_of(f.get("disposition")) == "issue"
    )
    rounds = sum(1 for run in live.values() if run.get("kind") in ROUND_KINDS)
    return fixing, pooled, passed, total, rounds


def max_dispatch_runs(runs: dict) -> int | None:
    """各非 void 轮拓扑派遣数的最大值(26-12-25-0949 方案 D); 没有非 void 轮给 None。

    每轮取 `派发`(int ≥ 1), 缺省退 faces 长度, 再退 1 —— 与旧 build_trailer 对 r1 的取值规则同型,
    取样从「冻结的 r1」改为「全部活轮取最大」: 首轮 ≤400 行合法派 1 面、之后批涨过 400 的批, 复评
    补派轮的派发如实计入(生成器按台账现算, 闸门按提交时行数核下界, 口径注释见 check_review_trace
    「派发 K」节)。void 轮不顶数(与 counts_of 同口径: 作废轮的派遣没有产出有效覆盖)。
    """
    best = None
    for key, run in (runs or {}).items():
        if _run_no(key) < 0 or not isinstance(run, dict) or run.get("void"):
            continue
        value = 1
        raw = run.get("派发")
        if isinstance(raw, int) and raw >= 1:
            value = raw
        elif isinstance(run.get("faces"), list) and run["faces"]:
            value = len(run["faces"])
        best = value if best is None else max(best, value)
    return best


def build_trailer(
    root: Path,
    anchor12: str,
    *,
    scope: str = "代码配置",
    selfcheck_lines: int | None = None,
    rereview_fix_lines: int | None = None,
    behind: int | None = None,
) -> str:
    """从台账与当前工作树现算一整行 `Review:` trailer(计划 26-12-13-1355 D7/D14, 第 3 批复用)。

    字段与提交闸门(check_review_trace.decide)逐一对齐: `<N> 行` = 闸门实算口径(锚点→工作树,
    numstat_batch + untracked_batch), blocker = 过检且处置 fix 的 blocker 条数, 修/入池/检P/T/轮 =
    counts_of; `· 基` = batch_base_hash; `· 派发 K` = 各非 void 轮拓扑派遣数的最大值
    (max_dispatch_runs, 26-12-25-0949 方案 D; 缺省退 faces 长度再退 1); `· 轮 R` 缺省 1。信息字段:
    `· 自查 <N> 行`(可自查闭合) /
    `· 复评后修 <N> 行`(复评后收批, 不判红) / `· 落后 <N>`(现算落后笔数, behind=None 记不可核实)。

    打印这条命令 = 收批命令, 落后笔数在打印时现算(D8), 随 trailer 进 git 历史; 本地分支无远端时
    调用方传 behind=None, 这里给「不可核实」而不判红。不写分面字段(D14)。调用方须确保台账已建、
    至少一条非 void 轮(否则 counts_of 给全 0, 不构成合法收批)。
    """
    ledger = _load_ledger(_ledger_path(root, anchor12), create=False)
    fixing, pooled, passed, total_findings, rounds = counts_of(ledger)
    # blocker 与 counts_of 五值同口径: 只数非 void 有效轮的发现(void 轮残留 blocker 不得让自查闭合
    # 的 trailer 写出 blocker>=1 被提交闸门误判红, code-review 评审 C1)。
    live = _live_runs(ledger)
    findings = [f for f in ledger["findings"] if f.get("run") in live]
    blocker = sum(
        1 for f in findings if f.get("severity") == "blocker" and _state_of(f.get("verdict")) == "pass" and
        _state_of(f.get("disposition")) == "fix"
    )
    anchor = str(ledger.get("anchor") or anchor12)
    base = anchor if re.fullmatch(r"[0-9a-f]{40}", anchor) else anchor_commit(root)
    batch_lines, _ = numstat_batch(root, base)
    untracked_lines, _, _ = untracked_batch(root)
    batch_total = batch_lines + untracked_lines
    base_hash = batch_base_hash(root, base)
    dispatch_k = max_dispatch_runs(ledger.get("runs") or {}) or 1
    parts = [
        f"Review: {scope} · {batch_total} 行 · blocker {blocker} · 修 {fixing} · 入池 {pooled} · "
        f"检 {passed}/{total_findings} · 基 {base_hash} · 派发 {dispatch_k} · 轮 {max(rounds, 1)}",
    ]
    if selfcheck_lines is not None:
        parts.append(f"· 自查 {selfcheck_lines} 行")
    if rereview_fix_lines is not None:
        parts.append(f"· 复评后修 {rereview_fix_lines} 行")
    parts.append(f"· 落后 {behind}" if behind is not None else "· 落后 不可核实")
    return " ".join(parts)


# --------------------------------------------------------------------------- counts


def cmd_counts(args: argparse.Namespace) -> int:
    root = _resolve_root(args.root, require_git=False)
    anchor12, _ = _resolve_batch(root, args.batch)
    ledger = _load_ledger(_ledger_path(root, anchor12), create=False)

    runs = ledger["runs"]
    live = {
        key: run
        for key, run in runs.items() if _run_no(key) >= 0 and isinstance(run, dict) and not run.get("void")
    }
    if not live:
        print("[FAIL] 本批没有有效的 review/rereview run, 拒出计数", file=sys.stderr)
        print("下一步: 先跑 review.dispatch 与 review.findings.ingest 建出非 void 轮", file=sys.stderr)
        return 1
    # fail-closed: 任一非 void 轮的 post 不是 pass|unverified 就拒出(含缺失与 anomaly 态翻转);
    # 只放行"整批都验过"的台账, 不猜某一轮可以跳过。
    bad_posts = [
        (key, _verify_post_state(live[key]))
        for key in sorted(live, key=_run_no) if _verify_post_state(live[key]) not in VERIFY_PASS_STATES
    ]
    if bad_posts:
        shown = ", ".join(f"{key}({state or '缺失'})" for key, state in bad_posts)
        print(
            f"[FAIL] 本批非 void 轮的 verify.post 不是 pass|unverified: {shown}, 拒出计数",
            file=sys.stderr,
        )
        print(
            "下一步: 先跑 commands run review.dispatch.verify --phase post 取得 PASS/unverified 后重试",
            file=sys.stderr,
        )
        return 1

    fixing, pooled, passed, total, rounds = counts_of(ledger)

    if not (fixing + pooled <= passed <= total):
        print(
            f"[FAIL] 计数自洽性不成立: 修 {fixing} + 入池 {pooled} <= 检P {passed} <= 检T {total}",
            file=sys.stderr,
        )
        print("下一步: 检查台账 verdict/disposition 是否被手改后重试", file=sys.stderr)
        return 1
    print(f"修 {fixing} / 入池 {pooled} / 检 {passed}/{total} / 轮 {rounds}")
    return 0


# --------------------------------------------------------------------------- main


def main(argv: list[str] | None = None) -> int:
    class _Parser(argparse.ArgumentParser):
        # 用法错误一律给一行下一步(与 _die 口径一致); 子解析器默认继承本类。
        def error(self, message: str) -> None:
            self.print_usage(sys.stderr)
            print(f"[FAIL] {message}", file=sys.stderr)
            print("下一步: 用 --help 查看 ingest / disp / brief / counts 的用法", file=sys.stderr)
            raise SystemExit(2)

    parser = _Parser(description="评审交接 findings 台账: ingest / disp / brief / counts")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_ingest = sub.add_parser("ingest", help="收 reviewer 交件: 校验+赋号+合并去重+引文校验回写 verdict")
    p_ingest.add_argument("--file", action="append", metavar="JSON", help="收件路径(可重复); 缺省读 r<N>/inbox/findings-*.json")
    p_ingest.add_argument("--batch", help="显式批键(anchor 前 12 位或唯一前缀)")
    p_ingest.add_argument("--root", help="仓库根(默认取 cwd 所在仓库)")
    p_ingest.add_argument(
        "--window",
        type=_window_arg,
        default=DEFAULT_WINDOW,
        help=f"引文行号邻近窗口(1..{MAX_WINDOW}, 默认 {DEFAULT_WINDOW})",
    )
    p_ingest.add_argument("--strict", action="store_true", help="存在 REFUTE 时 rc=1")

    p_disp = sub.add_parser("disp", help="裁决回写 disposition")
    p_disp.add_argument(
        "--set", nargs="+", action="extend", required=True, metavar="ID=STATE", help="F3=fix F5=issue [F7=drop]"
    )
    p_disp.add_argument("--note", default="", help="本次裁决备注(落 disposition.note)")
    p_disp.add_argument("--batch", help="显式批键(anchor 前 12 位或唯一前缀)")
    p_disp.add_argument("--root", help="仓库根(默认取 cwd 所在仓库)")

    p_brief = sub.add_parser("brief", help="生成下游 prompt 文件 r<N>/brief-<for>.md")
    p_brief.add_argument(
        "--for",
        dest="for_",
        type=_brief_form_arg,
        choices=BRIEF_FORMS,
        required=True,
        help="fix(修复) / rereview(复评, 含定点核验)",
    )
    p_brief.add_argument("--batch", help="显式批键(anchor 前 12 位或唯一前缀)")
    p_brief.add_argument("--root", help="仓库根(默认取 cwd 所在仓库)")

    p_counts = sub.add_parser("counts", help="输出 trailer 五个值(修/入池/检P-T/轮)")
    p_counts.add_argument("--batch", help="显式批键(anchor 前 12 位或唯一前缀)")
    p_counts.add_argument("--root", help="仓库根(默认取 cwd 所在仓库)")

    args = parser.parse_args(argv)
    handlers = {"ingest": cmd_ingest, "disp": cmd_disp, "brief": cmd_brief, "counts": cmd_counts}
    return handlers[args.cmd](args)


if __name__ == "__main__":
    raise SystemExit(main())
