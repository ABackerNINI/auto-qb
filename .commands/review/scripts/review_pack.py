"""收口评审的机械面: 评审包生成(review.pack)与发现引文校验(review.check)。

code-review skill 的配套脚本(八节规程见 .agents/skills/code-review/SKILL.md):
- pack:  基线与 HEAD hash / 评审规模与分档提示(行数 = **闸门实算口径**: 主线逐笔 + 侧分支无
         trailer 提交 + 工作树已跟踪 + 未跟踪可评, 排除面/锚点/实算与提交闸门共用 review_content.py
         单点 —— trailer `<N> 行` 与 `· 基` 过闸用的就是这一个数; --base 缺省自动现算闸门锚点并
         回显, 显式给值 ≠ 锚点时打可见警告) /
         基哈希(「base -> 工作树」过滤后 diff 的确定性哈希, 与闸门同源) / 可评文件清单(树差口径,
         --no-renames 与实算同口径: rename 拆 D 旧路径 + A 新路径两行, 另出「改名对」提示行供对账;
         记账类/生成物列进排除面行, 不进清单) / 红线预警(全量路径, 排除面文件命中也必须亮出来)与
         安全敏感面预警(只扫代码或配置路径, 扫描单点 review_content.sensitive_batch) / 修复去向行(每轮把工作树
         拍成快照落 .review-cache/, 现算自本批首轮快照累计的增量行数并结合批级红线, 再叠加台账的已收轮数与
         最新一轮 blocker 修复数, 输出 `增量: … -> 自查通道: … -> 去向: …` 一行 —— 去向 = 可自查闭合 /
         复评一轮 / 复评后收批 / 再核一轮, 计划 26-11-29-0135 第 5 节修复循环 + 26-12-13-1355 D6 封顶两轮;
         最新一轮未收件时只打「去向待定, 先收轮」。行文案在 review_snapshot.py, 去向判定单点
         review_content.resolve_after_fix, 提交闸门读同一份缓存机检 trailer 的
         `· 自查 <N> 行`)。红线清单与 my-commit-flow 闸门同源(读
         .commands/my-commit-flow/.my-commit-flow.toml 的 red_lines / warn_lines),
         这里只做提示, 拦截仍归提交闸门; 闸门配置读不到/解析失败给可见警告并降级。
- check: 对 reviewer 产出的 findings JSON 逐条校验 —— 字段齐全、severity/relevance 枚举、
         quote 与源码逐字比对(单行内连续片段, 行号允许 +-window 邻近; file 越出仓库根
         一律 REFUTE; 非 UTF-8 文件按字节序兜底比对并在原因行注明)。
         REFUTE 的发现直接弃, 不复核(幻觉引文是 LLM 评审的头号失效模式)。

用法:
  python review_pack.py pack  [--base <rev>] [--root DIR]
  python review_pack.py check --findings <json文件|-> [--root DIR] [--window N]

退出码: check 0=全部通过 1=存在 REFUTE; pack 0=生成(提示面, rc 恒 0/2); 两命令 2=用法/环境/
输入错误(--base 无效, 或未给 --base 且仓库还没有任何提交 / 非 git 仓库 / findings 非 UTF-8
或非法 JSON 等)。
"""

from __future__ import annotations

import argparse
import fnmatch
import json
import subprocess
import sys
import tomllib
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
# 同目录共享模块: 锚点/可评路径判定/逐笔行数实算/基哈希/敏感面扫描/分档固定表, 与提交闸门单点同源
from review_content import (  # noqa: E402
    SNAPSHOT_CACHE_PREFIX,
    _counted,
    anchor_commit,
    batch_base_hash,
    dispatch_faces,
    generated_paths,
    numstat_batch,
    sensitive_batch,
    untracked_batch,
)
# 修复循环增量快照(计划 26-11-29-0135): 自查通道阈值的机械判据, 与提交闸门读同一份缓存;
# 去向行还叠加台账的轮次事实(计划 26-12-13-1355 D6), 取数见 _round_facts
from review_snapshot import record_pack, selfcheck_line  # noqa: E402

SEVERITIES = ("blocker", "major", "minor", "nit")
RELEVANCES = ("相关", "不相关")
REQUIRED_FIELDS = ("file", "line", "quote", "severity", "claim", "relevance", "fix")
MIN_QUOTE = 4  # 过短引文无法定位, 视同无效证据
DEFAULT_WINDOW = 3  # quote 实际行与声称行允许的邻近偏差

GATE_CONFIG = ".commands/my-commit-flow/.my-commit-flow.toml"

# 安全敏感面(凭据/网络/状态写入)的路径分类、词表与扫描都在 review_content 单点(2026-11-29 收编词表,
# 2026-12-13 收编扫描为 sensitive_batch): 路径词 + 已跟踪新增行关键词 + 未跟踪全文, 只对代码或配置路径生效
# —— 是提示不是闸门; 与提交闸门的「不论行数必须评」面、派遣单共用同一个函数。


def _die(msg: str) -> None:
    print(f"[FAIL] {msg}", file=sys.stderr)
    raise SystemExit(2)


def _flat(value) -> str:
    """不受信字段进输出前单行化: 控制字符(含换行)替换为空格, 堵输出行注入。"""
    return "".join(ch if ch.isprintable() else " " for ch in str(value))


def _git(root: Path, *args: str) -> str:
    # 固定 quotepath=off: 仓库有成百上千个非 ASCII 路径, 依赖机器级 git 配置会让清单/归因在别的 clone
    # 或 CI 上静默失真(同包 _pipeline.py 同类事故的处置口径)。
    cmd = ["git", "-c", "core.quotepath=off", *args]
    try:
        proc = subprocess.run(cmd, cwd=root, capture_output=True, text=True, encoding="utf-8", errors="replace")
    except OSError as exc:
        _die(f"git 启动失败: {exc}")
    if proc.returncode != 0:
        _die(f"git {' '.join(args)} 失败: {proc.stderr.strip()}")
    return proc.stdout


def _resolve_root(explicit: str | None, require_git: bool = True) -> Path:
    # require_git=False: check 支持 --root 指向 git archive 导出的快照(非 git 只读树),
    # 引文校验只按 root/file 读文件, 不需要 git; pack 要做 diff 归因, 保持强校验。
    if explicit:
        root = Path(explicit).resolve()
        if require_git and not (root / ".git").exists():
            _die(f"--root {root} 不是 git 仓库(缺 .git)")
        return root
    proc = None
    try:
        proc = subprocess.run(["git", "rev-parse", "--show-toplevel"], capture_output=True, text=True, encoding="utf-8")
    except OSError as exc:
        _die(f"git 启动失败: {exc}")
    if proc.returncode != 0:
        _die("当前目录不在 git 仓库内(也没有 --root)")
    return Path(proc.stdout.strip()).resolve()


def _load_gate_lines(root: Path) -> tuple[list[str], list[str]]:
    """红线/警告清单与提交闸门同源; 读不到或解析失败给可见警告并降级为空(不静默)。"""
    path = root / GATE_CONFIG
    if not path.exists():
        print(f"[warn] 读不到 {GATE_CONFIG}, 红线预警不可用(提交闸门不受影响)")
        return [], []
    try:
        cfg = tomllib.loads(path.read_text(encoding="utf-8"))
    except (tomllib.TOMLDecodeError, UnicodeDecodeError, OSError) as exc:
        print(f"[warn] {GATE_CONFIG} 解析失败({exc}), 红线预警不可用(提交闸门不受影响)")
        return [], []
    return list(cfg.get("red_lines", [])), list(cfg.get("warn_lines", []))


def _match_rule(path: str, pattern: str) -> bool:
    # 与提交闸门同口径(2026-11-17 S4 起): 条目是 fnmatch glob, commit.py 的红线拦截面与这里都走
    # _pipeline.hit() 同款语义(fnmatchcase, 大小写敏感, `*` 跨 `/`) —— 预警口径跟闸门, 不另立
    return fnmatch.fnmatchcase(path, pattern)


def _hit_rules(paths: list[str], rules: list[str]) -> list[str]:
    return sorted({f"{p} (命中 {r})" for p in paths for r in rules if _match_rule(p, r)})


def _round_facts(root: Path, anchor: str) -> tuple[str, int, int]:
    """本批台账的轮次事实(去向行的另一半输入): (状态, 已收轮数, 最新一轮 blocker 修复条数)。

    批键 = 锚点前 12 位(与 review_handoff 按 snapshot 派生批键同法: record_pack 刚把本锚点写成末条)。
    函数内局部 import: review_handoff 在模块级 import 本模块, 本模块若在模块级反向 import 它就成环
    (handoff -> pack -> handoff); 只在 pack 收尾走一次, 不发生在模块加载期。
    """
    from review_handoff import ledger_facts

    return ledger_facts(root, anchor[:12].lower())


# --------------------------------------------------------------------------- pack


def run_pack(root: Path, base_arg: str | None) -> dict:
    """pack 的核心(计划 26-12-13-1355 第 2 批): 现算 + 打印评审包 + 拍快照, 返回供开轮命令复用的事实。

    cmd_pack 是它的 CLI 包装; review.dispatch 在开轮时直接调它, 一个调用完成「pack + 派遣单」
    —— agent 不再需要先单独跑 review.pack。返回字典含 base/head/total/faces/sensitive/base_hash/
    info(快照记录), 开轮命令据此定面、写基哈希、判修复后去向。调用方须保证仓库可解析出 base
    (cmd_pack 在 unborn 仓库未给 --base 时先拦), 否则 _git 走 rc=2。
    """
    # 锚点核对(2026-11-11): 闸门的批次范围恒从最近一条 Review:/Review-Skip: 提交现算; pack 若按
    # 别的 --base 算规模, 与闸门实算必分叉, trailer `<N> 行` 过不了闸 —— 可见警告不拦提交
    # (pack 是提示面, rc=0), 让 agent 当场换锚点重跑。
    # 2026-11-19 起 --base 可选: 缺省自动现算锚点并回显 —— 与 review.trace 的锚点法同哲学
    # (agent 手填 hash, 填错就是假账); 显式给值时 ≠ 锚点仍警告。
    anchor = anchor_commit(root)
    if base_arg is None:
        base = anchor
        print(f"[pack] 批次锚点(自动现算) = {base[:12]}(最近一条 Review:/Review-Skip: 提交; 冷启动无则退 HEAD)")
    else:
        base = _git(root, "rev-parse", "--verify", base_arg).strip()
        if anchor != base:
            print(
                f"[warn] --base {base[:12]} ≠ 闸门锚点 {anchor[:12]}(最近一条 Review:/Review-Skip: 提交) "
                "-- trailer 的 `<N> 行` 与 `· 基` 都按锚点批实算, 请改用锚点重跑 pack"
            )
    head = _git(root, "rev-parse", "HEAD").strip()

    gen = generated_paths(root)

    # 评审规模 = 闸门实算口径(review_content 单点): 主线逐笔 + 侧分支无 trailer 提交 + 工作树已跟踪
    # + 未跟踪可评; 记账类/生成物/二进制不计行。与 trailer `<N> 行` 恒同源, 分档判据也用它。
    batch_total, _ = numstat_batch(root, base, gen)
    untracked_total, _, untracked_counts = untracked_batch(root, gen)
    total = batch_total + untracked_total

    # 展示面(reviewer 实际要读的树差): 可评文件清单 + 记账/生成物排除面行。红线/敏感面预警仍扫
    # 全量路径(排除面文件命中红线也必须亮出来, 过滤只影响计行与清单, 不影响预警)。
    # --no-renames 与实算面同口径: rename 拆成 D 旧路径 + A 新路径两行, 删+增双计的规模构成在
    # 清单里当场可对账(2026-11-17 实测: name-status 默认检出 rename 时旧路径被折叠, 清单只见
    # 新路径, 2357 行的规模却无处对账, 被误判成脚本缺陷)。改名对另出提示行(仅提示, 不进计行/清单)。
    changed_all: list[str] = []
    deleted_all: list[str] = []
    for row in _git(root, "diff", "--name-status", "--no-renames", base).splitlines():
        parts = row.split("\t")
        if not parts or not parts[0]:
            continue
        status, path = parts[0][0], parts[-1]
        changed_all.append(path)
        if status == "D":
            deleted_all.append(path)
    # 与实算面 untracked_batch 同钉 core.excludesFile(评审一轮 minor): 否则被 repo/global 额外
    # 忽略清单排除的可评未跟踪文件会被计行, 却不进文件清单/排除面/敏感面扫描 —— reviewer 的
    # 窗口看不到 pack 自己计了行的文件。
    # 快照缓存目录(review_snapshot 机件)一并剔除: 它的记录里含 sensitive/red 路径字符串, 无
    # .gitignore 的 clone 里被全文扫描会把它自己算成敏感面, 分档与预警被自己的记录带偏。
    untracked_all = [
        p for p in _git(root, "-c", "core.excludesFile=", "ls-files", "--others", "--exclude-standard").splitlines()
        if p and not p.startswith(SNAPSHOT_CACHE_PREFIX)
    ]

    changed, changed_excluded = [], []
    for p in changed_all:
        (changed if _counted(p, gen) else changed_excluded).append(p)
    untracked_disp = {p: untracked_counts.get(p, 0) for p in untracked_all if _counted(p, gen)}
    excluded = changed_excluded + [
        p for p in untracked_all if not _counted(p, gen) and not p.startswith(SNAPSHOT_CACHE_PREFIX)
    ]
    # 增量快照缓存(review_snapshot)是本工具的机件, 不计行也不进排除面清单 —— 生产面通常已被
    # .gitignore 排除, 这里兜住无 .gitignore 的 clone/测试仓, 免得每轮 pack 输出多一条噪声。
    deleted = [p for p in deleted_all if _counted(p, gen)]

    # 改名对提示(仅提示面): name-status + rename 检测, 把被实算拆成 D+A 的移动对亮出来供对账;
    # 两侧都在排除面的对不亮(与计行/清单同过滤口径)。name-status 的 rename 行是
    # `R<相似度>\t旧路径\t新路径` 两字段真路径, 无 numstat 合成串 `a/{b => c}/d` 的解析问题。
    rename_pairs = []
    for row in _git(root, "diff", "--name-status", "-M", base).splitlines():
        parts = row.split("\t")
        if len(parts) >= 3 and parts[0].startswith("R") and (_counted(parts[1], gen) or _counted(parts[2], gen)):
            rename_pairs.append((parts[1], parts[2], parts[0]))

    # 安全敏感面(计划 26-12-13-1355 D11): 路径词 / 新增行关键词 / 未跟踪全文三路只对代码或配置路径生效,
    # 扫描单点 review_content.sensitive_batch —— 与提交闸门、派遣单是同一个函数同一套口径。路径集照给
    # 全量(含排除面文件), 过滤在扫描函数里做。
    sensitive_hits = sorted({p for p, _ in sensitive_batch(root, changed_all, untracked_all, base)})

    all_paths = changed_all + untracked_all
    red_rules, warn_rules = _load_gate_lines(root)
    red_hits = _hit_rules(all_paths, red_rules)
    warn_hits = _hit_rules(all_paths, warn_rules)

    # 分档 = 固定表(计划 26-12-13-1355 D3, 单点 review_content.dispatch_faces): 超 400 行不拆批, 行数与
    # 敏感面只决定派几个、派哪些面, 每个评审者都读整批。
    faces = dispatch_faces(total, bool(sensitive_hits))

    print(f"基线: {base}")
    print(f"HEAD: {head}" + (" (== 基线, 只有未提交改动)" if head == base else ""))
    print(f"评审规模: {total} 行(闸门实算口径, 与 trailer `<N> 行` 同源) -> "
          f"分档: 派 {len(faces)} 个 ({' + '.join(faces)})")
    # 基哈希(计划 26-11-08-1240 §03 3.3): 「base -> 工作树」过滤后 diff 的确定性哈希 —— 过滤判定与
    # 提交闸门共用 review_content 单点, 末轮评审后补写记账类/生成物不影响它(不误红, D6/R4)。
    base_hash = batch_base_hash(root, base)
    print(f"基哈希: {base_hash}")
    print(f"安全敏感面: {'; '.join(sensitive_hits) if sensitive_hits else '无'}")
    print(f"红线预警: {'; '.join(red_hits) if red_hits else '无'}" + ("  <-- 出现即停, 移出评审范围并回滚" if red_hits else ""))
    # 修复循环去向行(计划 26-11-29-0135 / 26-12-13-1355 D6): 拍工作树快照 + 现算自本批首轮累计的增量,
    # 再叠加台账的轮次事实给出修复后的去向 —— 可自查闭合 / 复评一轮 / 复评后收批 / 再核一轮; 最新一轮
    # 未收件、台账不可读时只打「去向待定」(fail-closed)。增量与批级红线由 pack 现算传入, 判定单点在
    # review_content.resolve_after_fix(批级敏感面不再否决自查)。
    # 放在预警行之后: 快照捕获失败也先让两条必看预警输出, 且去向行与敏感面行相邻可对账。
    info = record_pack(root, base, base_hash, sensitive_hits, red_hits)
    print(selfcheck_line(info, _round_facts(root, base)))
    if warn_hits:
        print(f"警告清单: {'; '.join(warn_hits)}")
    if excluded:
        shown = "; ".join(excluded[:5]) + (f" 等 {len(excluded)} 个" if len(excluded) > 5 else "")
        print(f"排除面: {len(excluded)} 个记账/生成物文件不计行不入清单: {shown}")
    if deleted:
        print(f"删除文件(引文校验将不可用): {'; '.join(deleted)}")
    if rename_pairs:
        shown = "; ".join(f"{o} -> {n} ({s})" for o, n, s in rename_pairs[:5])
        more = f" 等 {len(rename_pairs)} 对" if len(rename_pairs) > 5 else ""
        print(f"改名对(仅提示; 实算不识别 rename, 旧/新两路径各自按删+增与排除面判定, "
              f"可评侧照常计行): {shown}{more}")
    print("文件清单:")
    for p in changed:
        mark = " [已删除]" if p in deleted else ""
        print(f"  {p}{mark}")
    for p in untracked_all:
        if p in untracked_disp:
            print(f"  {p} [未跟踪 +{untracked_disp[p]} 行]")
    return {
        "base": base,
        "head": head,
        "total": total,
        "faces": faces,
        "sensitive": sensitive_hits,
        "base_hash": base_hash,
        "info": info,
        "changed": changed,
        "untracked": untracked_disp,
    }


def cmd_pack(args: argparse.Namespace) -> int:
    """pack 的 CLI 包装: unborn 仓库未给 --base 时 rc=2(无批可言), 其余交给 run_pack。"""
    root = _resolve_root(args.root)
    if args.base is None and not anchor_commit(root):
        print("review.pack: 仓库还没有任何提交且未给 --base —— 无批可言, 不生成评审包")
        return 2
    run_pack(root, args.base)
    return 0


# --------------------------------------------------------------------------- check


def _verify(finding: dict, root: Path, window: int) -> tuple[bool, str]:
    missing = [k for k in REQUIRED_FIELDS if k not in finding]
    if missing:
        return False, f"字段缺失: {', '.join(missing)}"
    if finding["severity"] not in SEVERITIES:
        return False, f"severity 非法: {finding['severity']!r} (合法: {'|'.join(SEVERITIES)})"
    if finding["relevance"] not in RELEVANCES:
        return False, f"relevance 非法: {finding['relevance']!r} (合法: {'|'.join(RELEVANCES)})"
    quote = finding["quote"]
    if not isinstance(quote, str) or len(quote) < MIN_QUOTE:
        return False, f"quote 过短(<{MIN_QUOTE} 字符), 无法作为证据"
    if not isinstance(finding["line"], int) or finding["line"] < 1:
        return False, "line 必须是正整数(1 起)"
    if not isinstance(finding["file"], str) or not finding["file"]:
        return False, "file 必须是非空字符串(仓库相对路径)"
    resolved = (root / finding["file"]).resolve()
    try:
        resolved.relative_to(root.resolve())
    except ValueError:
        return False, "file 越出仓库根(绝对路径/.. 穿越, 拒绝)"
    if not resolved.is_file():
        return False, f"文件不存在或已删除: {_flat(finding['file'])}"
    try:
        text = resolved.read_text(encoding="utf-8")
        enc_note = ""
    except UnicodeDecodeError:
        text = resolved.read_bytes().decode("latin-1")  # 1:1 字节映射, ASCII 引文仍可逐字命中
        enc_note = "(文件非 UTF-8, 按字节序比对)"
    except OSError as exc:
        return False, f"文件读取失败: {exc}"
    lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    found = [i + 1 for i, line in enumerate(lines) if quote in line]
    if not found:
        return False, f"引文不在文件中(幻觉引文, 直接弃){enc_note}"
    drift = min(abs(found_at - finding["line"]) for found_at in found)
    if drift > window:
        shown = ", ".join(str(x) for x in found[:5])
        return False, f"行号偏移 {drift} 行(>{window}), 引文实际在: {shown}{enc_note}"
    return True, f"实际行 {min(found, key=lambda x: abs(x - finding['line']))}{enc_note}"


def cmd_check(args: argparse.Namespace) -> int:
    root = _resolve_root(args.root, require_git=False)  # --root 允许指向快照目录(非 git 树), 见 _resolve_root 注释
    if args.findings == "-":
        try:
            sys.stdin.reconfigure(encoding="utf-8", errors="replace")  # 裸 python 可能按 locale(cp936)解码
        except (AttributeError, OSError):
            pass
        raw = sys.stdin.read()
    else:
        fpath = Path(args.findings)
        if not fpath.is_file():
            _die(f"--findings 文件不存在: {args.findings}")
        try:
            raw = fpath.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError) as exc:
            _die(f"--findings 读取失败(需 UTF-8 文本): {exc}")
    try:
        findings = json.loads(raw)
    except (json.JSONDecodeError, RecursionError, ValueError) as exc:
        _die(f"findings 不是合法 JSON: {exc}")
    if not isinstance(findings, list):
        _die("findings 必须是 JSON 数组(skill 第 4 步 schema)")

    passed: dict[str, int] = dict.fromkeys(SEVERITIES, 0)
    refuted = 0
    for idx, finding in enumerate(findings, 1):
        if not isinstance(finding, dict):
            print(f"[REFUTE] #{idx} 不是 JSON 对象")
            refuted += 1
            continue
        ok, reason = _verify(finding, root, args.window)
        label = f"#{idx} {_flat(finding.get('file', '?'))}:{_flat(finding.get('line', '?'))} [{_flat(finding.get('severity', '?'))}]"
        print(f"[{'PASS' if ok else 'REFUTE'}] {label} {reason}")
        if ok:
            passed[finding["severity"]] += 1
        else:
            refuted += 1

    total_ok = sum(passed.values())
    print(
        f"汇总: {len(findings)} 条 / 通过 {total_ok} / 弃 {refuted}" +
        f" (blocker {passed['blocker']} / major {passed['major']} / minor {passed['minor']} / nit {passed['nit']})"
    )
    if refuted:
        print("被弃条目不进入裁决; 引文约定的单行连续片段与 ±%d 行邻近窗口见 code-review skill 第 4 步" % args.window)
    return 1 if refuted else 0


def main() -> int:
    parser = argparse.ArgumentParser(description="收口评审机械面: pack=评审包生成, check=发现引文校验")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_pack = sub.add_parser("pack", help="评审包: 基线/分档/文件清单/红线预警")
    p_pack.add_argument("--base", default=None, help="批次起点 rev(缺省自动现算闸门锚点: 最近一条 Review:/Review-Skip: 提交, 冷启动退 HEAD)")
    p_pack.add_argument("--root", help="仓库根(默认取 cwd 所在仓库)")

    p_check = sub.add_parser("check", help="findings 引文逐字校验")
    p_check.add_argument("--findings", required=True, help="findings JSON 文件路径, '-' 读 stdin")
    p_check.add_argument("--root", help="仓库根(默认取 cwd 所在仓库)")
    p_check.add_argument("--window", type=int, default=DEFAULT_WINDOW, help=f"行号邻近窗口(默认 {DEFAULT_WINDOW})")

    args = parser.parse_args()
    return cmd_pack(args) if args.cmd == "pack" else cmd_check(args)


if __name__ == "__main__":
    raise SystemExit(main())
