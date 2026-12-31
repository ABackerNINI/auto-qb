"""test.full 的选择消费包装器(26-11-30 测试提速改造 D5; 26-12-06-0854 §04 S2 结构化报告; 26-12-22-0138 两态化)。

用法:
    commands run test.full
    python .commands/test/scripts/full_wrapper.py

无参直接执行(26-12-22-0138 D7 取消 --reason 必填; 旧 --reason <text> 仍兼容解析但不作门槛),
额外参数原样透传给 pytest。本包装不缩样本、不松判据、不加静默重试, 覆盖率闸仍由全量收集面
上的 conftest 判定。`.test-reports/last.json` 的 `reason` 自动填机器决策来源(decision['reason'])。

## 结构化报告(计划 26-12-06-0854 §04 S2)

pytest 跑完把结构化结果写到 `.test-reports/last.json`(目录不存在就建)。**不捕获 stdout** ——
5 分钟跑动期间必须保持流式输出, 故改用 pytest 自带落盘产物解析: 追加
`--junitxml=.test-reports/junit.xml` 与 `--cov-report=json:.test-reports/coverage.json`,
再从这两个文件提取 passed/skipped/failed/duration_s/coverage_percent/statements/missed。
报告写失败只打一行 `[WARN]`, **不影响 rc**。

自测: .commands/test/scripts/test_full_wrapper.py(纯函数 + main 用替身, 不真跑 pytest)。

## S4 选择化接入(计划 26-12-17-0154; 两态化 26-12-22-0138)
本包装是 test.full 的选择消费端, 单点共用 scripts/test_selection.py 选择器。
选择只在**显式 --select** 时开启(config.toml 的 test.full run 行传入), 裸跑本脚本 / 裸
pytest 都不选择(poka-yoke)。两态语义(26-12-22-0138 D1/D2, collect 并入 full):
- selective: 把选择器给出的文件清单喂给 pytest, 追加 --no-cov(窄收集面不判覆盖率闸、
  不落基线切片), 并响亮声明;
- full: 跑整个 `tests` + 覆盖率闸 + 落切片; 当 decision.auto_collect=True(除
  selection-not-enabled 外的所有 full)时追加 --cov-context=test, 并在 pytest 成功后
  自调 collector 刷新映射、base 前移本轮 HEAD、窗口归零(D9), 打印引导行; collector
  失败则整轮 rc≠0、不写映射、base 不前移, 下轮自愈(D5)。collector 只写文件不碰 git。
--force(可配 --select 或不配) 走全量, 绕过选择。

## 命令层凭据接入(issue 26-12-21-0427 架构重做)
缓存属于**命令本身**, 不属于调度层: 手动 `commands run test.full` 与 ship.gate 的同名闸门跑的是
同一条命令, 用同一个命令身份 + 同一份声明面指纹读写同一份凭据(`.git/gate-reuse-cache.json`)。
全量/采集轮参与: 跑前判复用(命中即跳过 pytest, 保留上一轮报告并补 `reused` 信号), 真跑绿后
写凭据、红则清; 选择化轮 / 窄化 pytest 参数不读写(窄覆盖面不能当全量结论)。
`--no-gate-reuse` 或 `COMMANDS_NO_GATE_REUSE=1` 强制真跑(后者供调度层旗标透传)。
判定/记账全部 fail-closed, 不影响 pytest 的 rc。凭据算法单点在 scripts/command_cache.py。
"""

from __future__ import annotations

import json
import os
import platform
import subprocess
import sys
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[3]  # .commands/test/scripts/ → 仓库根
PYTEST_CMD = ["uv", "run", "pytest", "tests", "-q"]
REPORTS_DIR = REPO_ROOT / ".test-reports"
# S4: 共享选择器单点。scripts/ 不在包路径上, 需显式注入。
sys.path.insert(0, str(REPO_ROOT / "scripts"))
import test_selection as sel  # noqa: E402
import collect_test_selection_map as collector  # noqa: E402  (S6 D13.1 map guard)
import command_cache as gate_cache  # noqa: E402  (命令层凭据单点)

MAP_PATH = REPO_ROOT / sel.DEFAULT_MAP_PATH
# 缓存身份由命令自己声明 —— 不读闸门配置、不看 --reason, 手动与闸门跑同一条命令必须同身份。
CACHE_COMMAND_ID = "test.full"
# 指纹面必须覆盖全库扫描型守卫的依赖面(issue 26-12-27-0823): tests/ 下多条用例直接
# REPO.rglob("*.py") 扫全仓 Python 源(如 test_free_port_single_source), 按目录白名单列举
# 必然漏掉 src-cpp/、tools/、.agents/、.commands/<其它包>/ 等面, 造成「改 py 却复用旧绿凭据」
# 的假绿。"*.py" 在 fnmatch 中 * 跨 /, 覆盖任意深度的 py; 新增目录无需再改本表。
CACHE_SURFACE = (
    "*.py",
    "src/*", "tests/*", "pyproject.toml", "uv.lock", "conftest.py",
    "scripts/*", ".commands/test/*", ".commands/conftest.py",
)
CACHE_EXTRA = {"schema": "command-cache-v2"}  # v2: 声明面扩至全库 *.py, 旧凭据失效
USAGE = (
    "用法: commands run test.full [-- --select | --no-select | --force | <pytest 参数>]\n"
    "      python .commands/test/scripts/full_wrapper.py [<pytest 参数>]\n"
    "test.full 是提交闸门同款全量复核(带覆盖率; 两态化后 full ⊇ collect, 自动采集)。\n"
    "同树全量轮复用命令凭据(TTL 3h); --no-gate-reuse / COMMANDS_NO_GATE_REUSE=1 强制真跑; "
    "选择化轮不读写凭据。"
)


def parse_reason(argv: list[str]) -> tuple[str | None, list[str]]:
    """从 argv 抽出遗留的 --reason / --reason=<text>; 其余参数原样返回给 pytest。纯函数。

    26-12-22-0138 D7: --reason 已取消必填, 这里仅保留解析以便旧调用方传入时不误透传给
    pytest; 缺值 / 空串一律返回 None, main 不再据此拒跑。
    """
    reason: str | None = None
    rest: list[str] = []
    i = 0
    while i < len(argv):
        arg = argv[i]
        if arg == "--reason":
            # 下一个是另一个旗标(以 - 开头)或缺值 → 视为无理由, 且不吞掉那个旗标。
            if i + 1 < len(argv) and not argv[i + 1].startswith("-"):
                reason = argv[i + 1]
                i += 2
            else:
                i += 1
            continue
        if arg.startswith("--reason="):
            reason = arg.split("=", 1)[1]
            i += 1
            continue
        if arg == "--":  # 引擎 REMAINDER 可能留前导分隔符
            i += 1
            continue
        rest.append(arg)
        i += 1
    return reason, rest


def parse_selection_args(rest: list[str]) -> tuple[dict, list[str]]:
    """从 parse_reason 留下的 rest 中抽选择旗标, 其余原样留给 pytest。纯函数。

    识别: --select(开启选择) / --no-select(显式全量) / --force(全量绕过) /
    --changed-file <path> 或 --changed-file=<path>(变更集覆盖, 仅试跑用)。
    """
    opts = {"select": False, "no_select": False, "force": False, "changed": []}
    out: list[str] = []
    i = 0
    while i < len(rest):
        arg = rest[i]
        if arg == "--select":
            opts["select"] = True
            i += 1
            continue
        if arg == "--no-select":
            opts["no_select"] = True
            i += 1
            continue
        if arg == "--force":
            opts["force"] = True
            i += 1
            continue
        if arg == "--changed-file" and i + 1 < len(rest):
            opts["changed"].append(rest[i + 1])
            i += 2
            continue
        if arg.startswith("--changed-file="):
            opts["changed"].append(arg.split("=", 1)[1])
            i += 1
            continue
        out.append(arg)
        i += 1
    return opts, out


def map_guard_warning(map_path: Path | None = None, repo_root: Path | None = None) -> str | None:
    """S6 D13.1: 损坏 / schema 不符 / 条目过少的映射一律 fail-closed 全跑, 绝不静默选择。

    复用 S3 采集器的 validate_map(与 `--check` 同一权威), 但只做结构/条目数检查
    (check_hashes=False): 单个测试文件 hash 漂移由 sel.decide 的 hash-mismatch 路径
    选中该文件, 不整张映射判废; `--check` 仍保留完整 hash 检查。守卫本身绝不把包装脚本跑挂。
    路径默认值在调用时解析模块全局(MAP_PATH / REPO_ROOT), 方便测试替身。
    """
    if map_path is None:
        map_path = MAP_PATH
    if repo_root is None:
        repo_root = REPO_ROOT
    try:
        collector.validate_map(str(map_path), str(repo_root), check_hashes=False)
    except SystemExit as exc:
        return "map schema guard: " + str(exc)
    except Exception as exc:  # noqa: BLE001 - 守卫失败即全跑, 不往外抛
        return "map schema guard: " + str(exc)
    return None


_UNSET = object()


def compute_decision(opts: dict, *, extra_warning: str | None | object = _UNSET) -> dict:
    """调用共享选择器算决策(仅 --select 时由 main 调用; 可单测替身)。

    默认自带 map schema 守卫; 测试可显式传 extra_warning 覆盖。
    """
    os.environ[sel.ENV_ENABLE] = "1"  # 显式门: 声明本进程处于选择消费端
    map_data, warning = sel.load_map(str(MAP_PATH))
    if extra_warning is _UNSET:
        extra_warning = map_guard_warning()
    if extra_warning:
        warning = (warning + "; " if warning else "") + str(extra_warning)
    return sel.decide(
        map_data, str(REPO_ROOT), enabled=True, force=opts["force"],
        changed_override=(opts["changed"] or None),
        lastfailed_path=str(REPO_ROOT / sel.LASTFAILED_REL),
        universe=sel.collect_universe(str(REPO_ROOT)), map_warning=warning,
    )


def _report_args(reports_dir: Path) -> list[str]:
    """pytest 自带落盘产物旗标(不靠捕获 stdout)。"""
    return [
        f"--junitxml={reports_dir / 'junit.xml'}",
        f"--cov-report=json:{reports_dir / 'coverage.json'}",
    ]


def _git(args: list[str]) -> str | None:
    """取一条 git 信息(head / branch); 失败返回 None(不抛)。"""
    try:
        out = subprocess.run(["git", *args], cwd=str(REPO_ROOT), capture_output=True, text=True, timeout=15)
    except (OSError, subprocess.SubprocessError):
        return None
    if out.returncode != 0:
        return None
    return (out.stdout or "").strip() or None


def _parse_junit(path: Path) -> tuple[int | None, int | None, int | None, float | None]:
    """从 junit.xml 提 (passed, skipped, failed, duration_s); 文件缺失/坏格式返回全 None。

    failed = failures + errors(用例失败与收集/执行错误都算「没通过」)。
    """
    try:
        root = ET.parse(path).getroot()
    except (OSError, ET.ParseError):
        return None, None, None, None
    suites = root.findall("testsuite") if root.tag == "testsuites" else [root]
    tests = failures = errors = skipped = 0
    duration = 0.0
    for s in suites:
        tests += int(s.get("tests", 0) or 0)
        failures += int(s.get("failures", 0) or 0)
        errors += int(s.get("errors", 0) or 0)
        skipped += int(s.get("skipped", 0) or 0)
        duration += float(s.get("time", 0) or 0)
    passed = tests - failures - errors - skipped
    return passed, skipped, failures + errors, round(duration, 3)


def _parse_coverage(path: Path) -> tuple[float | None, int | None, int | None]:
    """从 coverage.json 提 (percent, statements, missed); 文件缺失/坏格式返回全 None。"""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None, None, None
    totals = data.get("totals", {})
    percent = totals.get("percent_covered")
    return (
        round(percent, 2) if isinstance(percent, (int, float)) else None,
        totals.get("num_statements"),
        totals.get("missing_lines"),
    )


def _write_report(reason: str, rc: int, *, mode: str | None = None,
                  drop_baseline_slice: bool = False,
                  reused: bool = False, reuse_reason: str | None = None) -> None:
    """把结构化结果落到 .test-reports/last.json(目录不存在就建)。

    S5: 持久化本轮 mode / drop_baseline_slice, 供提交链判「选择化轮不落切片」。
    命令层凭据: 持久化 reused / reuse_reason, 供提交链判「复用轮不落基线切片」;
    旧报告无这些字段时消费端按默认值(全量轮 / 真跑)处理, 向后兼容。
    """
    REPORTS_DIR.mkdir(parents=True, exist_ok=True)
    passed, skipped, failed, duration_s = _parse_junit(REPORTS_DIR / "junit.xml")
    coverage_percent, statements, missed = _parse_coverage(REPORTS_DIR / "coverage.json")
    report = {
        "ts": datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds"),
        "head": _git(["rev-parse", "HEAD"]),
        "branch": _git(["rev-parse", "--abbrev-ref", "HEAD"]),
        "platform": platform.platform(),
        "reason": reason,
        "mode": mode,
        "drop_baseline_slice": bool(drop_baseline_slice),
        "reused": bool(reused),
        "reuse_reason": reuse_reason,
        "rc": rc,
        "passed": passed,
        "skipped": skipped,
        "failed": failed,
        "duration_s": duration_s,
        "coverage_percent": coverage_percent,
        "statements": statements,
        "missed": missed,
    }
    (REPORTS_DIR / "last.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")


def _effective_full_lane(pytest_rest: list[str] | None = None) -> str:
    """本轮 test.full 生效 lane: 显式 --aq-lane > env AQ_TEST_LANE > 默认 pytest.full。

    仅两者都缺席时默认 pytest.full(与手工 full / 闸门 test.full 共用一把锁, 保护
    共享 .test-reports/); 计划 26-12-29-0020 D10/D11。
    """
    sys.path.insert(0, str(REPO_ROOT / "tests" / "unit"))
    import _tmp_bootstrap as bootstrap  # noqa: E402
    import _test_lanes as lanes  # noqa: E402
    requested = bootstrap._requested_lane(list(pytest_rest or []))
    if requested:
        return lanes.validate_lane(requested)
    env_lane = os.environ.get(bootstrap.AQ_TEST_LANE_ENV)
    return lanes.validate_lane(env_lane) if env_lane else "pytest.full"


def _full_lane_dir(pytest_rest: list[str] | None = None) -> Path:
    """本仓本轮 lane 目录: `<base>/<slug>-<hash8>/<lane>`(从本仓 lane 找 cov, 不碰兄弟 clone)。"""
    sys.path.insert(0, str(REPO_ROOT / "tests" / "unit"))
    import _tmp_bootstrap as bootstrap  # noqa: E402
    import _test_lanes as lanes  # noqa: E402
    return Path(str(bootstrap._pick_root())) / lanes.clone_dir_name(REPO_ROOT) / _effective_full_lane(pytest_rest)


def run_auto_collect(pytest_rest: list[str] | None = None) -> dict:
    """26-12-22-0138 D2: after a successful full+contexts round, refresh the map.

    Looks up the merged coverage DB from THIS clone's lane dir
    ``<base>/<slug>-<hash8>/<pytest.full | AQ_TEST_LANE | --aq-lane>``, never from the
    shared base where another clone's larger ``cov`` could be picked (same
    discipline as S1: never set COVERAGE_FILE, read the lane dir only),
    then calls the collector in ``--auto`` mode (fresh write, base -> HEAD,
    _guidance). Raises on any failure so the caller can fail the round.
    """
    db = collector.discover_cov(str(_full_lane_dir(pytest_rest)))
    merged, stats = collector.auto_collect_map(
        db, str(REPO_ROOT), str(MAP_PATH), base_commit=_git(["rev-parse", "HEAD"]),
        prune_unrefreshed=not pytest_rest,
    )
    collector.write_map_atomic(str(MAP_PATH), merged)
    return stats


def _clean_stale(reports_dir: Path) -> None:
    """跑前删上一轮落盘产物。

    pytest 没写出新文件时(用法错 rc=4 / 中途中断 / rest 里带了 --no-cov), 残留的 junit.xml 与
    coverage.json 会被 _parse_* 当成本轮结果; 而 _write_report 自身失败时, 旧 last.json 也会冒充
    本轮报告 —— 三者都要清, 缺失即跳过。
    """
    for name in ("junit.xml", "coverage.json", "last.json"):
        try:
            (reports_dir / name).unlink()
        except FileNotFoundError:
            pass
        except OSError as exc:  # 被外部进程占用等: 清产物只是防御步骤, 不能拦跑
            print(f"[WARN] 清理上一轮 {name} 失败(继续跑): {exc}", file=sys.stderr)


def _mark_reused_report(reason_line: str) -> None:
    """复用轮保留上一轮真跑报告的数字, 只补 reused 信号供提交链判「不落切片」。

    凭据存在就说明此前真跑过, 但 last.json 可能被手工清掉 —— 此时写最小信号, 消费端先判
    reused 再读数字, 不会拿空报告去渲染切片。写失败只 WARN, 不改本轮 rc。
    """
    path = REPORTS_DIR / "last.json"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            raise ValueError("报告不是 JSON 对象")
    except (OSError, ValueError) as exc:
        print(f"[WARN] 复用轮无可读报告, 写最小凭据信号: {exc}", file=sys.stderr)
        data = {}
    data.update({
        "reused": True,
        "reuse_reason": reason_line,
        "reuse_ts": datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds"),
    })
    try:
        REPORTS_DIR.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    except OSError as exc:
        print(f"[WARN] 写复用信号失败: {exc}", file=sys.stderr)


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if "--safety" in argv:
        # 冒烟探针: 只打印用法并 rc=0, 不执行 pytest —— 不是「无参即真动作」的脚本。
        print("safe: --safety 仅打印用法并返回 0, 不执行 pytest")
        return 0
    if "--help" in argv or "-h" in argv:
        print(USAGE)
        return 0

    _legacy_reason, rest = parse_reason(argv)  # D7: --reason 兼容解析, 不再作门槛
    sel_opts, pytest_rest = parse_selection_args(rest)
    # 凭据强制旗标: 命令行 --no-gate-reuse 或调度层透传的 COMMANDS_NO_GATE_REUSE=1。
    # 命令行旗标必须在这里摘掉 —— 否则会当未知参数透传给 pytest, 收集阶段直接报 unrecognized。
    force_run = ("--no-gate-reuse" in pytest_rest
                 or os.environ.get(gate_cache.FORCE_ENV) == "1")
    if "--no-gate-reuse" in pytest_rest:
        pytest_rest = [a for a in pytest_rest if a != "--no-gate-reuse"]
    # 选择只在 --select 且未 --no-select 时开启; 否则强制全量(poka-yoke / D13.4)。
    selecting = sel_opts["select"] and not sel_opts["no_select"]
    if selecting:
        decision = compute_decision(sel_opts, extra_warning=map_guard_warning())
        sel.print_decision(decision)
    else:
        decision = {
            "mode": "full", "reason": "selection-not-enabled", "selected": [],
            "skipped": [], "skipped_count": 0, "changed": [], "directive": "",
            "auto_collect": False,  # D11: poka-yoke bare full does not collect
            "drop_baseline_slice": False,
        }
    # D7: last.json 的 reason 自动填机器决策来源(不再依赖人工 --reason)。
    reason = str(decision.get("reason") or "selection-not-enabled")
    print(f"[test.full] reason: {reason}")
    if decision.get("mode") == "selective" and not decision.get("selected"):
        # F5: an empty selective list must NOT be fed to pytest (which would
        # fall back to testpaths and silently run the whole tests tree). Declare
        # honestly and finish with rc=0 without launching pytest at all.
        print("[test-selection] 选择化清单为空, 无测试需跑, 跳过执行")
        return 0

    # 命令层凭据(issue 26-12-21-0427): 只全量/采集轮参与 —— 选择化轮的结果不是全量结论,
    # 不能替代命令凭据(否则闸门跑同一条命令时会拿窄覆盖面的结果当全量绿)。判定放在清产物之前:
    # 复用轮保留上一轮 last.json 的数字, 只补 reused 信号, 提交链据此不落切片。
    # pytest_rest 非空 = 用户额外带了 -k/-m/测试文件等收窄参数: 既不能拿它复用全量凭据,
    # 也不能把窄跑的绿结果写成全量凭据(否则会跳过真正的全量真跑)。
    cache_eligible = (decision.get("mode") == "full"
                      and not decision.get("drop_baseline_slice", False)
                      and not pytest_rest)
    if cache_eligible:
        expected_fp = gate_cache.fingerprint(
            REPO_ROOT, command_id=CACHE_COMMAND_ID, surface=CACHE_SURFACE, extra=CACHE_EXTRA
        )
        can_reuse, reason_line = gate_cache.resolve(
            REPO_ROOT, command_id=CACHE_COMMAND_ID, fp=expected_fp, force=force_run
        )
        print(f"[test.full] 凭据: {reason_line}")
        if can_reuse:
            _mark_reused_report(reason_line)
            return 0

    target = sel.target_for(decision)
    extra_pytest = sel.pytest_args_for(decision)
    REPORTS_DIR.mkdir(parents=True, exist_ok=True)
    _clean_stale(REPORTS_DIR)
    cmd = ["uv", "run", "pytest", *target, "-q", *extra_pytest,
           *_report_args(REPORTS_DIR), *pytest_rest]
    # 计划 26-12-29-0020 D10: 默认落 pytest.full(无 AQ_TEST_LANE 与显式 --aq-lane 时生效);
    # 已有 lane 值时保留生效 lane, 不覆盖调用方指定。
    pytest_env = {**os.environ, "AQ_TEST_LANE": _effective_full_lane(pytest_rest)}
    # ! 不捕获 stdout/stderr —— 5 分钟跑动期间保持流式输出; 结果从 junit/cov 落盘产物解析。
    rc = subprocess.run(cmd, cwd=str(REPO_ROOT), env=pytest_env).returncode
    # 26-12-22-0138 D2/D5: full ⊇ collect. Only AFTER a clean full+contexts
    # round do we refresh the map (base -> HEAD, window reset). A collector
    # failure loud-fails the whole round (rc != 0) without writing the map or
    # advancing base, so the next round self-heals. Never touches git.
    # 放在凭据记账之前: 采集失败把 rc 置 1 → 记账 ok=False 清凭据, 下轮必自愈真跑。
    if rc == 0 and decision.get("mode") == "full" and decision.get("auto_collect"):
        try:
            stats = run_auto_collect(pytest_rest)
        except (Exception, SystemExit) as exc:  # noqa: BLE001 - D5: loud fail, never silent pass
            rc = 1
            print(
                "[test-selection] [FAIL] 自动采集失败, 整轮判失败: " + str(exc),
                file=sys.stderr,
            )
            print(
                "[test-selection] 映射未改写、base 未前移; 下一轮 full 会重新采集(自愈)",
                file=sys.stderr,
            )
        else:
            print(
                "[test-selection] 自动采集完成: 已刷新 " + sel.DEFAULT_MAP_PATH
                + " (base -> HEAD " + str(stats.get("base_commit", ""))[:12]
                + ", 测试文件 " + str(stats.get("test_files", 0))
                + "); 此文件由 test.full 自动生成, 随正常提交入库, 不要手工编辑或回退"
            )
    if cache_eligible:
        # 真跑后按当前树记账(绿写 / 红清); 跑后树与判定时不一致就不写, 防把未测的树标绿。
        after_fp = gate_cache.fingerprint(
            REPO_ROOT, command_id=CACHE_COMMAND_ID, surface=CACHE_SURFACE, extra=CACHE_EXTRA
        )
        if rc == 0 and expected_fp is not None and after_fp != expected_fp:
            print("[WARN] test.full 跑后树与判定时不同, 不写凭据(避免把未测的树标绿)", file=sys.stderr)
        try:
            gate_cache.mark(
                REPO_ROOT, command_id=CACHE_COMMAND_ID, fp=after_fp,
                ok=rc == 0, expected_fp=expected_fp,
            )
        except Exception as exc:  # noqa: BLE001 - 记账是副产物, 失败不得影响 rc
            print(f"[WARN] test.full 凭据记账失败({exc})", file=sys.stderr)
    try:
        _write_report(reason, rc, mode=decision.get("mode"),
                      drop_baseline_slice=decision.get("drop_baseline_slice", False),
                      reused=False)
    except Exception as exc:  # noqa: BLE001 - 报告是副产物, 写失败不得影响 rc
        print(f"[WARN] 写 .test-reports/last.json 失败: {exc}", file=sys.stderr)
    return rc


if __name__ == "__main__":
    raise SystemExit(main())
