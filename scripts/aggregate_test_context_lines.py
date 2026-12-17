r"""Per-test-file line-set aggregation from a combined coverage DB (plan 26-12-17-0154 S1).

原料: `pytest tests -q -n 8 --cov-context=test` 完成后, 由 `_tmp_bootstrap` 自举的实例根里的
合并产物 `cov`(coverage sqlite, branch 模式)。纪律: **不设 COVERAGE_FILE**, 跑完从实例根读;
手设会让 master/combining_cov 被 retarget 绑回实例根 -> 合并只剩 import 覆盖, 产物失真(附件 B)。

branch 模式下 `line_bits` 表为空, 行数据全在 `arc(context_id, file_id, fromno, tono)`:
行集 = 落点正端点 `tono > 0` 的并集(只取 arc 落点, 不含 `fromno` 侧; 按测试文件跨上下文取并集,
非 coverage.py `lines()` 双端点逐行口径, 附件 B 1b)。
静态 '' 上下文是 import 级覆盖, 不属于任何测试文件, 聚合时排除。

纯函数都在本文件, 可用 `--self-test` 跑小样本自检(不碰 sqlite / 不真跑 pytest), 便于 S3 复用。
"""
from __future__ import annotations

import argparse
import gzip
import json
import sqlite3
import sys
from collections import defaultdict
from pathlib import Path

# per-test 上下文后缀(pytest_cov.TestContextPlugin.switch_context 命名: <nodeid>|<phase>)
PHASE_SUFFIXES = ("|run", "|setup", "|teardown")


def nodeid_of_context(context: str) -> str | None:
    """per-test 上下文 -> 测试 nodeid; 静态/未知上下文返回 None。"""
    if context and any(context.endswith(s) for s in PHASE_SUFFIXES):
        return context.rsplit("|", 1)[0]
    return None


def test_file_of(nodeid: str) -> str:
    """nodeid -> 测试文件路径(参数化/测试名一律归到声明它的测试文件)。"""
    return nodeid.split("::", 1)[0]


def collect_arc_lines(rows) -> dict[str, dict[str, set[int]]]:
    """(context, file_path, tono) 行流 -> {context: {src_file: {line, ...}}}。

    只取正端点 tono>0(分支 arc 的落点 = 执行到的语句行), 与 --cov-branch 口径一致。
    """
    out: dict[str, dict[str, set[int]]] = {}
    for context, path, tono in rows:
        if tono is None or tono <= 0:
            continue
        out.setdefault(context, {}).setdefault(path, set()).add(int(tono))
    return out


def aggregate_by_test_file(ctx_lines: dict[str, dict[str, set[int]]]) -> dict[str, dict[str, list[int]]]:
    """按测试文件聚合 per-test 行集: 同文件所有用例的 (src_file -> 行集) 取并集。"""
    merged: dict[str, dict[str, set[int]]] = {}
    for context, files in ctx_lines.items():
        nodeid = nodeid_of_context(context)
        if nodeid is None:
            continue  # 静态 '' 上下文: import 级覆盖, 不归属任何测试文件
        bucket = merged.setdefault(test_file_of(nodeid), {})
        for path, lines in files.items():
            bucket.setdefault(path, set()).update(lines)
    return {
        tf: {path: sorted(lines) for path, lines in sorted(files.items())}
        for tf, files in sorted(merged.items())
    }


def json_gzip_sizes(payload) -> tuple[int, int, bytes]:
    """紧凑 JSON 的裸字节数与 gzip 字节数(mtime=0 保证可复现)。"""
    raw = json.dumps(payload, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    return len(raw), len(gzip.compress(raw, mtime=0)), raw


def reconcile_contexts(
    executed_nodeids: set[str],
    all_contexts: set[str],
    ctx_lines: dict[str, dict[str, set[int]]],
) -> dict:
    """per-test context 对账机器判据(计划 S1 验收)。

    判据: 每个 executed 且触达非零 src arc 的用例, 必须有 per-test context
    (`<nodeid>|run` 或 `|setup` / `|teardown` 任一阶段)。无 per-test context 的用例
    必须是零 src arc —— fixture/测试体都未触达 src, coverage 的 switch_context 不落表
    (附件 B 1a: 空上下文不落表; E3b2 2281/3098 缺口同因)。

    `setup_or_teardown_only` 单列: 有用例 arc 全部落在 setup/teardown 阶段(无 |run),
    它们仍有 per-test context, 不属于缺口, 只作口径说明。
    """
    by_nodeid: dict[str, set[str]] = defaultdict(set)
    for context in all_contexts:
        nodeid = nodeid_of_context(context)
        if nodeid is not None:
            by_nodeid[nodeid].add(context)

    # src arc 落在既非静态 '' 也非合法 per-test 阶段的 context -> 用例有 arc 却无可归属 per-test context。
    # 静态 '' 是 import 级覆盖, 排除; 用 rsplit 还原候选 nodeid 以便对回执行集(判据 Red 路径)。
    stray_arc_nodes = {
        (c.rsplit("|", 1)[0] if "|" in c else c)
        for c in ctx_lines if c and nodeid_of_context(c) is None
    }
    arcs_no_context: list[str] = []
    missing_context_zero_arc: list[str] = []
    setup_or_teardown_only: list[str] = []
    for nodeid in sorted(executed_nodeids):
        contexts = by_nodeid.get(nodeid, set())
        has_context = bool(contexts)
        has_arcs = any(c in ctx_lines for c in contexts) or nodeid in stray_arc_nodes
        if has_arcs and not has_context:
            arcs_no_context.append(nodeid)
        elif has_context:
            if not any(f"{nodeid}|run" == c for c in contexts) and has_arcs:
                setup_or_teardown_only.append(nodeid)
        else:
            missing_context_zero_arc.append(nodeid)

    orphan_contexts = sorted(
        c for c in all_contexts
        if (n := nodeid_of_context(c)) is not None and n not in executed_nodeids
    )
    return {
        "executed": len(executed_nodeids),
        "per_test_contexts": sum(1 for c in all_contexts if nodeid_of_context(c) is not None),
        "per_test_run_contexts": sum(1 for c in all_contexts if c.endswith("|run")),
        "missing_per_test_context": len(missing_context_zero_arc),
        "arcs_but_no_context": arcs_no_context,  # 必须为空(机器判据)
        "setup_or_teardown_only": setup_or_teardown_only,  # 有 per-test context, 非缺口
        "orphan_contexts": orphan_contexts,  # 应为空(执行集以本次 collect 为准)
        "sample_missing": missing_context_zero_arc[:8],
    }


def criterion_exit_code(rec: dict) -> int:
    """判据接回主流程的退出码: 有 arc 无 context 即红(2)。"""
    return 2 if rec["arcs_but_no_context"] else 0


def load_db(db_path: str) -> tuple[set[str], dict[str, dict[str, set[int]]]]:
    """只读打开合并产物: 返回 (全部 context 集合, 有 arc 的 {context: {file: lines}})。"""
    cx = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    try:
        all_contexts = {row[0] for row in cx.execute("SELECT context FROM context")}
        rows = cx.execute(
            "SELECT c.context, f.path, a.tono FROM arc a "
            "JOIN context c ON a.context_id = c.id JOIN file f ON a.file_id = f.id"
        )
        return all_contexts, collect_arc_lines(rows)
    finally:
        cx.close()


def self_test() -> None:
    """小样本纯函数自检: 不碰 sqlite, 不真跑 pytest。"""
    rows = [
        ("t.py::test_a|run", "src/m.py", 1),
        ("t.py::test_a|run", "src/m.py", 3),
        ("t.py::test_a|run", "src/m.py", 0),       # fromno 侧, 不算行
        ("t.py::test_b|run", "src/n.py", 9),
        ("t.py::test_b|teardown", "src/n.py", 9),  # 同名并集
        ("t.py::test_e|setup", "src/m.py", 7),     # 仅 setup 有 arc
        ("t.py::test_orphan|run", "src/n.py", 8),  # 不在执行集 -> orphan
        ("", "src/m.py", 1),                        # 静态上下文, 不聚合
    ]
    ctx_lines = collect_arc_lines(rows)
    assert ctx_lines["t.py::test_a|run"]["src/m.py"] == {1, 3}
    payload = aggregate_by_test_file(ctx_lines)
    assert payload == {"t.py": {"src/m.py": [1, 3, 7], "src/n.py": [8, 9]}}, payload
    raw, gz, _ = json_gzip_sizes(payload)
    assert raw > 0 and gz > 0  # 小样本 gzip 头开销可能令 gz > raw, 只验非空
    assert nodeid_of_context("") is None
    assert nodeid_of_context("t.py::test_x[1]|run") == "t.py::test_x[1]"
    assert nodeid_of_context("t.py::test_x[a|b]|teardown") == "t.py::test_x[a|b]"
    assert nodeid_of_context("t.py::test_x|setup") == "t.py::test_x"
    assert test_file_of("tests/unit/t.py::test_x[1]") == "tests/unit/t.py"

    rec = reconcile_contexts(
        {"t.py::test_a", "t.py::test_b", "t.py::test_c", "t.py::test_d", "t.py::test_e"},
        set(ctx_lines) | {"t.py::test_c|setup"},  # test_c 有 |setup 上下文但零 arc; test_d 完全无上下文
        ctx_lines,
    )
    assert rec["executed"] == 5
    assert rec["per_test_run_contexts"] == 3
    assert rec["arcs_but_no_context"] == []
    assert rec["missing_per_test_context"] == 1  # 仅 test_d 零 arc 且无上下文, 缺口符合解释
    assert rec["setup_or_teardown_only"] == ["t.py::test_e"]
    assert rec["orphan_contexts"] == ["t.py::test_orphan|run"]
    assert criterion_exit_code(rec) == 0
    # 违规注入: 用例有 src arc 却落进非 per-test 杂项 context -> 判据必须转红(非 vacuous)。
    bad = dict(ctx_lines)
    bad["t.py::test_v|weird"] = {"src/m.py": {5}}
    rec_bad = reconcile_contexts({"t.py::test_v"}, set(bad), bad)
    assert rec_bad["arcs_but_no_context"] == ["t.py::test_v"]
    assert criterion_exit_code(rec_bad) == 2
    print("[ok] self-test passed")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--db", help="combined coverage sqlite path (instance root /cov)")
    ap.add_argument("--collect-log", help="pytest --collect-only -q output; each line is a nodeid")
    ap.add_argument("--out", help="write aggregation JSON here (default: no file)")
    ap.add_argument("--self-test", action="store_true", help="run pure-function self-test and exit")
    args = ap.parse_args(argv)

    if args.self_test:
        self_test()
        return 0
    if not args.db or not args.collect_log:
        ap.error("--db and --collect-log are required unless --self-test")

    all_contexts, ctx_lines = load_db(args.db)
    payload = aggregate_by_test_file(ctx_lines)
    raw, gz, blob = json_gzip_sizes(payload)
    if args.out:
        Path(args.out).write_bytes(blob)

    executed = {
        line.strip() for line in Path(args.collect_log).read_text(encoding="utf-8", errors="replace").splitlines()
        if "::" in line
    }
    rec = reconcile_contexts(executed, all_contexts, ctx_lines)
    stats = {
        "db": str(Path(args.db).resolve()),
        "src_files": len({p for files in ctx_lines.values() for p in files}),
        "test_files": len(payload),
        "per_test_contexts_with_arcs": sum(1 for c in ctx_lines if c.endswith("|run")),
        "contexts_total": len(all_contexts),
        "line_entries": sum(len(lines) for files in payload.values() for lines in files.values()),
        "json_bytes": raw,
        "gzip_bytes": gz,
        "reconcile": rec,
    }
    print(json.dumps(stats, indent=2, ensure_ascii=False))
    return criterion_exit_code(rec)


if __name__ == "__main__":
    sys.exit(main())
