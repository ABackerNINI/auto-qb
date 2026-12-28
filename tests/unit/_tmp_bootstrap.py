r"""测试临时根 lane 自举入口(计划 26-12-29-0020 lane-core / pytest-entry)。

进程启动极早期由 tests/conftest.py 模块级调用一次(`bootstrap()`)。职责:

1. 候选根单一配置点 `TMP_ROOT_CANDIDATES` / `BOOTSTRAP_MARK` 从 `scripts/_test_lanes.py` 迁入并在此
   再导出(全局唯一, 引用者 import 不得复制字面量 —— 散落守卫见 tests/unit/test_tmp_bootstrap.py;
   映射盘共享 Z:\R 不可入候选, 撤回实证见元组尾注);
2. lane 来源优先级: `--aq-lane=<完整 lane 名>` CLI > env `AQ_TEST_LANE` > 默认 `pytest.main`;
   非法名直接拒绝启动(rc=4, 与 pytest 命令行用法错误同码); `--aq-tmp-dir` 退役、不兼容;
3. 已继承含 `BOOTSTRAP_MARK` 的 TMPDIR(xdist worker / 嵌套 pytest 继承 env)幂等复用, 不重新接管、
   不另加锁; 外部 TMPDIR(不含标记)响亮 `[WARN]` 打印原值/pid/已忽略后清掉, 照常走 lane 自举
   (不许静默: 旧 config 写死 R:/ 静默回落 40 天的教训; 要换根改 TMP_ROOT_CANDIDATES 单一配置点);
4. 调用 `_test_lanes.acquire(lane, base=_pick_root())`: 拿 `<clone>/.locks/<lane>.lock` 内核锁、
   整删重建 `<clone>/<lane>`、写 `started.txt`、顺手扫死 lane; 锁被占 rc=3; 环境变量由
   `_test_lanes.env_for()` 设置 `TMPDIR`/`TEMP`/`TMP` 与 `COVERAGE_FILE`; 锁随进程退出(含崩溃)
   由内核自动释放, 取消属主标记/pid 判活/接管锁/改名暂存/残骸清扫/写重型锁;
5. 保留 `retarget_cov_data_file()`(修 pytest-cov 早于 conftest 绑定 .coverage)、`debug_dir_mismatch()`
   (对账 `--aq-lane` 与实际生效 lane)、`SYSTEM_TEMP_SNAPSHOT`(--basetemp 越界告警参照系) 与 `_warn` /
   `replay_warnings()` 告警通道。

非致命告警的输出通道(2026-12-21 s4-verify 实测后补, 评审 r1 F1/F4 修, 评审 r2 F7 修): 自举期的
`[WARN]` 行一律走 `_warn` 单点 —— stderr 是会把输出收走的捕获流(pytest 加载 conftest 期间默认 fd
级捕获 EncodedFile / sys 级捕获 CaptureIO)时只暂存、不直接写 stderr, 由 `tests/conftest.py::pytest_configure`
调 `replay_warnings()` 在捕获挂起时重放一次; 不吞的流(`-s` / `--capture=no`、已透传的 tee-sys 的
   TeeCaptureIO 带 `_other`、xdist worker 的 execnet 替换流)直出不暂存。自举期直接退出的拒绝出口(rc=3 /
   rc=4, 走不到 pytest_configure)在 raise SystemExit 前也重放一次, 暂存的告警不丢。可见性边界: 裸 pytest
   与非静默任务(如 test.one)看得到; 静默任务(test.full / test.quick / test.commands, silent_success)成功
   输出只留结论行, `[WARN]` 会被引擎过滤。`[FATAL]` 出口不变(仍直写 stderr, 抛异常时 pytest 自己回写捕获内容)。

# 新增测试文件登记 (AGENTS.md: 新增测试同步头部 docstring 清单; 计划 26-12-04-0912 cmd 步):
- tests/unit/test_kb_pit_cmd.py: kb.pit 五命令 pytest (recur / tag-add / tag-rm / show / check --staged)
- tests/unit/test_state_delivery_fixture.py: B0 / S0-fixture 夹具守阵、载荷量具、改造前数字与做差预研
- tests/unit/test_web_group_short_key.py: S2 组短号边界、五处入口 400/404、URL 长度与反查索引发布守阵
- tests/unit/test_webui_s3_client_seam.py: S3 前端合并缝叠加语义、成员补丁反查重物化与真值快照 node 电池
- tests/unit/test_web_state_gzip.py: S5 /api/state 端点内 gzip 的触发条件、1 KB 边界、参数不回显与 SSE 隔离守阵
- tests/unit/test_webui_s6_view_cursor.py: B8 / S6-view-cursor 300 代窗口常量、分视图游标接线与 node 实跑电池
- tests/unit/test_relocate_alias_dependency.py: 组内身份/删链门依赖权威 alias_dependency_of 真值表 pytest (计划 26-12-12-2211: 布局 x dir/file/direct x 等值/前缀内/兄弟/无关 x 清单可得/不可得; 兄弟种子不依赖, 清单不可得保守依赖)
- tests/unit/test_relocate_judgement_faces.py: 四判定面消费同一权威裁决接线守阵 pytest (计划 26-12-12-2211: evaluate_add / chain_gate_hits / _chain_gate_deps / foreign_gate_pass, spy 钉权威调用)
- tests/unit/test_relocate_judgement_text.py: 添加预检文案单点与四皮肤同源静态扫描 pytest (计划 26-12-12-2211: 常量同源、兄弟种子不误报别名永不删除、prism/atlas/console/flux 无文案副本)
- tests/unit/test_relocate_judgement_gate.py: AST 静态禁令 + 四面行为守阵 + 今日场景用例 pytest (计划 26-12-12-2211: save_path 裸判据白名单列理由、jr-ebead437e180 同根兄弟添加不弹窗不串落点、同 save_path 多记录兄弟种子不连累真依赖)
- tests/unit/test_relocate_scope_membership.py: 作用域命中的成员判据 pytest (issue 26-12-05-0530:
  判据 = hash 成员或声明文件恰是 job 的 plan 文件; 同文件夹多辅种组批量迁移 src==dst 的复现 /
  scope_hit / _physical_anchor / 组键 / 添加预检 / 两层自链接兜底 / rebuild_exhausted 文案)
- tests/e2e/traffic-fx-frames.spec.mjs: 流量图三症状像素/指令级钉(轴刻度随 L0 同量滑移 /
  每轨尾线与辉光末段唯一, 静止拍辉光回 n-1 / rewin 数据一次落地且显示锚一格滑入有 >2px 中间帧 /
  hidden->visible 同 seq 回场收口 redraw 且零残留 rAF)
- tests/unit/test_webui_seedview_partial_group_fallback.py: 种子页 groups 缺席时删除框部分组回退 node 电池 (方案 D: occ_key 惰性索引 / 四不触发 / _findGroup 合成最小组与权威优先级 / _delExpandHashes 补集 / _deleteView 与辅种页逐字段一致 / 辅种页零回归)
- .commands/host/scripts/test_host_{executor,queue,cli,integration}.py (改动既有文件): daemon host 强杀运行中作业 cancel 契约 (计划 26-12-22-2222: Win/POSIX 两路径强杀进程树 + cancelled 终态/error/timed_out=False + _finish_locked 归一化回归 + queue 同步等终态/超时不死锁/并发幂等 + CLI 报错码/凭据脱敏 + 真管道槽释放 + 评审 r1 补无 aborter 能力/aborter 返回 False 无 _cancelling 残留/非 cancelled 收敛/wait_timeout 非法值/缺 Job 句柄/POSIX killpg 失败传播 + r2 补 Win cancel 优先级打桩/POSIX 已回收 pid 不发 killpg/cancelled 默认 error/两条异常出口 _cancelling 清理)
- tests/unit/test_visual_markers_config.py: 计划 26-12-16-0230 S1 + 26-12-23-1850 D20 配置层守阵 (web.visual_markers 校验/预置 6 项/显式清空/重复键与未知键矩阵/缺键默认回落/图标白名单同源四皮肤 67 个 SVG symbol 与非法 icon 聚合报错)
- tests/unit/test_visual_markers_editor.py: 计划 26-12-16-0230 S1 + 26-12-23-1850 D20 编辑器写路径契约 + 静态接线/node 电池 (定制面板配置结构与写盘契约、图标白名单选择器与槽位回落预览、偏好/接线守阵)
- tests/unit/test_visual_markers_render.py: 计划 26-12-16-0230 S2 + 26-12-23-1850 D20 渲染引擎守阵 node 电池 + 静态接线 (判定纯函数 matchRow/matchGroup/fill/tipText、compile icon 白名单与槽位回落、mixin vmkMapReload/memo/band 偏好、四皮肤 --vmk-* 令牌名集与层序规则、e2e visual-markers.spec.mjs 四皮肤行底色/叠加态/五主题现读)
- tests/unit/test_visual_markers_menu.py: 计划 26-12-16-0230 S3 + 26-12-23-1850 D20 行右键「标识」子菜单守阵 node 电池 + 静态接线 (子项含 tag/category 两类源与 vmk-cat id/空态/切换方向 tag add-remove + category set_category 先建后设与全员同分类清除不 POST/多选批量/单组 keys/在途重复点 no-op/D20 预置专属与槽位回落图标、注册表三支父项+mixin+四皮肤装载序、e2e visual-markers-quickmark.spec.mjs)
- tests/unit/test_gtm_cpp_integration_backend.py: 计划 26-12-20-2238 §03 + 阶段 E 评审 F4/F7–F12 与 r2 F16/F17/F19 后端契约 (配置 round-trip/校验空 caliber 兜底、指针与 tsv/dat 读取三族口径、规则变量门控、快照与曲线 DayRow 缺口告警、notify 新四键与 _hw 不污染、/collector 与 /import 代理、订阅器/状态路由 cpp provider、traffic_source 段入参 cpp 判定、month 严格窗口、_hw 按 (day, caliber) 分桶)
- tools/global-traffic-monitor-cpp/scripts/functional_selfcheck.py: 阶段 E 评审 F15 独立 collector_check 代理契约 (install|upgrade|uninstall 202/400/501 与 HTTPException(400))
- tests/unit/test_webui_static_r4_dialogs.py + test_webui_static_r4_config_hub.py (改动既有文件): 阶段 E 评审 F13/F14 与 r2 F20/F21 node 电池 (三族历史桶按方向回落/caliberHint fallback 消警/loadHistory 接线落账三族列、采集服务卡七类状态标记与按钮禁用矩阵/tmCppCollectorAction 与 tmGtmImport 成功失败回执/tmLoad provider 联动与 tmCaliberRow 字段项)
"""

from __future__ import annotations

import io
import os
import sys
import tempfile
from pathlib import Path

_SCRIPTS_DIR = Path(__file__).resolve().parents[2] / "scripts"
if str(_SCRIPTS_DIR) not in sys.path:
    sys.path.append(str(_SCRIPTS_DIR))

import _test_lanes as lanes  # noqa: E402

# ===== 单一配置点: 从 _test_lanes 导入再导出(保现有守阵与引用) =====
TMP_ROOT_CANDIDATES = lanes.TMP_ROOT_CANDIDATES
BOOTSTRAP_MARK = lanes.BOOTSTRAP_MARK
STALE_LANE_AGE_SECONDS = lanes.STALE_LANE_AGE_SECONDS
DEFAULT_LANE = lanes.DEFAULT_LANE
AQ_LANE_OPTION = lanes.AQ_LANE_OPTION
AQ_TEST_LANE_ENV = lanes.AQ_TEST_LANE_ENV
RC_LANE_BUSY = lanes.RC_LANE_BUSY
RC_BAD_LANE = lanes.RC_BAD_LANE

_INSTANCE_ROOT: Path | None = None  # 实际生效的 lane 目录
_ACTIVE_LANE: str | None = None  # 实际生效的 lane 名
_BOOTSTRAPPED = False


# 自举前的系统 temp 快照(模块导入即捕获, 早于任何 bootstrap() 调用): 供 tests/unit/conftest.py
# 的 --basetemp 越界告警取参照系。bootstrap() 会把 TMPDIR 改写成 lane 目录, 之后
# tempfile.gettempdir() 返回 lane 目录而不是系统 temp —— 快照必须在改写前冻结(计划 26-12-06-0854
# §04 S1: 自举上提到 tests/conftest.py 后, tests/unit/conftest.py 的本地快照会晚于自举)。
def _pre_bootstrap_system_temp_snapshot() -> tuple[str, ...]:
    """自举前的系统 temp 参照系: 滤掉继承来的 lane 值, 保证含真实系统 temp。

    xdist worker / 嵌套 pytest 继承的 TMPDIR/TEMP/TMP 可能已指向外层 lane(含 BOOTSTRAP_MARK),
    此刻 tempfile.gettempdir() 也已是外层 lane —— 若不滤掉并补平台系统 temp,
    `--basetemp` 落在真实系统 temp 内也会被误报越界(xdist 全量轮实测)。
    """
    raw = [
        tempfile.gettempdir(),
        os.environ.get("TMPDIR"),
        os.environ.get("TEMP"),
        os.environ.get("TMP"),
        lanes._system_temp(),
    ]
    if os.name == "nt":
        local = os.environ.get("LOCALAPPDATA") or os.path.join(os.environ.get("USERPROFILE", ""), "AppData", "Local")
        if local:
            raw.append(os.path.join(local, "Temp"))
        raw.append(os.path.join(os.environ.get("SystemRoot", "C:\\"), "Temp"))
    else:
        raw.extend(["/tmp", "/var/tmp"])
    return tuple(dict.fromkeys(v for v in raw if v and not lanes._is_bootstrap_path(v)))


SYSTEM_TEMP_SNAPSHOT = _pre_bootstrap_system_temp_snapshot()


def _norm(p: str | os.PathLike) -> str:
    return lanes._norm(p)


def _repo_root() -> Path:
    return lanes._repo_root()


def _repo_hash() -> str:
    return lanes._repo_hash()


def _is_bootstrap_path(value: str) -> bool:
    return lanes._is_bootstrap_path(value)


def _pick_root() -> Path:
    """探测候选根(薄封装, 供测试打桩): 真正实现单点在 scripts/_test_lanes.py。"""
    return lanes._pick_root()


# ===================== 非致命告警的输出通道 =====================

_WARN_STASH: list[str] = []  # 自举期攒下的 [WARN] 行(stderr 被换掉时): tests/conftest.py::pytest_configure 调 replay_warnings() 重放


def _stderr_swallows() -> bool:
    """当前 sys.stderr 是不是「写了会被收走、看不见」的捕获流(评审 r1 F4 收窄判据, r2 F7 补边界)。"""
    stream = sys.stderr
    if stream is getattr(sys, "__stderr__", None):
        return False
    if hasattr(stream, "_other"):
        return False
    if type(stream) is io.TextIOWrapper:
        return False
    return True


def _warn(text: str) -> None:
    """非致命告警单点([WARN] 行): 会吞输出的捕获流只暂存, 不吞的流直接写 stderr。"""
    if _stderr_swallows():
        _WARN_STASH.append(text)
        return
    print(text, file=sys.stderr)


def replay_warnings() -> None:
    """把自举期暂存的 [WARN] 行写到 stderr: 由 tests/conftest.py::pytest_configure 调; 拒绝出口前也调一次。"""
    pending = list(_WARN_STASH)
    _WARN_STASH.clear()
    for text in pending:
        try:
            print(text, file=sys.stderr)
            sys.stderr.flush()
        except Exception:  # noqa: BLE001 -- 重放是尽力而为, 任何异常都不许打断 pytest 配置
            return


# ===================== lane 来源与自举 =====================


def _requested_lane(argv: list[str]) -> str | None:
    """从 argv 读 `--aq-lane=<完整 lane 名>`; 认 `=` 与空格两种写法, 末次为准, 裸 `--` 之后不再扫。"""
    value = None
    i = 0
    while i < len(argv):
        arg = argv[i]
        if arg == "--":
            break
        if arg == AQ_LANE_OPTION and i + 1 < len(argv):
            value = argv[i + 1]
            i += 2
            continue
        if arg.startswith(AQ_LANE_OPTION + "="):
            value = arg[len(AQ_LANE_OPTION) + 1:]
        i += 1
    return value


def _effective_lane(argv: list[str]) -> str:
    """lane 来源优先级: CLI --aq-lane > env AQ_TEST_LANE > 默认 pytest.main; 非法名 rc=4。"""
    requested = _requested_lane(argv)
    if requested is not None:
        return lanes.validate_lane(requested)
    env_lane = os.environ.get(AQ_TEST_LANE_ENV)
    if env_lane:
        return lanes.validate_lane(env_lane)
    return DEFAULT_LANE


def debug_dir_mismatch(pytest_value: str | None) -> str | None:
    """对账: pytest 认到的 `--aq-lane` 取值 与 自举实际生效的 lane 名。一致(或 pytest 没认到取值)返回 None,
    否则返回给 pytest.UsageError 的说明(tests/conftest.py::pytest_configure 调用)。

    自举发生在 conftest 导入期, 只读 argv; pytest 则把 PYTEST_ADDOPTS 与 ini addopts 并进自己的
    参数表、不写回 sys.argv —— 经这两个渠道给出的 lane 自举看不见, 不对账就是「pytest 认了、自举没听」。
    """
    if pytest_value is None:
        return None
    effective = _ACTIVE_LANE or (None if _INSTANCE_ROOT is None else _INSTANCE_ROOT.name)
    if effective == pytest_value:
        return None
    return (
        f"{AQ_LANE_OPTION} 取值与实际生效 lane 不一致: pytest 认到 {pytest_value!r}, "
        f"自举实际生效的是 {effective!r}。\n"
        f"自举在 conftest 导入期运行, 只读命令行 argv; 经 PYTEST_ADDOPTS / ini addopts 给的取值它看不见"
        f"(继承了自举 TMPDIR 的子进程也会复用外层 lane, 不重新接管)。拒绝启动, 不许静默用别的目录。\n"
        f"NEXT: 把 {AQ_LANE_OPTION}={pytest_value!r} 直接写在 pytest 命令行上; 子进程里去掉它。"
    )


def _inherited_lane_dir_ok(value: str, lane: str) -> bool:
    """幂等复用前的形态闸: 委托 scripts/_test_lanes.py 单点校验 `<base>/<MARK>/<clone>/<lane>`。"""
    return lanes.inherited_lane_dir_ok(value, lane)


def _acquire_instance_root(argv: list[str] | None = None) -> Path:
    global _INSTANCE_ROOT, _ACTIVE_LANE
    if _INSTANCE_ROOT is not None:
        return _INSTANCE_ROOT
    args = list(sys.argv[1:] if argv is None else argv)
    explicit_lane = _requested_lane(args) is not None or bool(os.environ.get(AQ_TEST_LANE_ENV))
    try:
        lane = _effective_lane(args)
    except SystemExit:
        replay_warnings()
        raise
    env = os.environ.get("TMPDIR")
    # 无显式 lane 请求时(xdist worker 只继承 TMPDIR), 允许复用任意合法继承 lane;
    # 有显式 lane 请求时(gate / --aq-lane), 必须末段恰等于生效 lane, 否则忽略并 acquire。
    if env and lanes.inherited_lane_dir_ok(env, lane if explicit_lane else None):
        # 幂等口: 继承自举值(xdist worker / 嵌套 pytest / 容器预置 TMPDIR)且 lane 与生效值一致,
        # 复用它、不重新接管也不加锁。同步补齐 COVERAGE_FILE: 否则外层未设该 env 时
        # (如 Linux CI 容器预置 TMPDIR) worker 的 coverage 落 cwd 的 .coverage.*,
        # controller 只在 lane/cov.* 汇总 -> TOTAL 0% 假红。
        _INSTANCE_ROOT = Path(env)
        _ACTIVE_LANE = _INSTANCE_ROOT.name
        for key, value in lanes.env_for(_INSTANCE_ROOT).items():
            os.environ[key] = value
        tempfile.tempdir = None
        return _INSTANCE_ROOT
    if env:
        # 保留「不许静默」(旧 R:/ 配置静默失效 40 天的教训) —— 只是警告后忽略, 不再 rc=4。
        # 带自举标记但 lane 与本次生效值不一致时也不能静默复用: 否则注入的 gate lane 被外层 lane 吞掉。
        if _is_bootstrap_path(env):
            reason = "继承 lane 与生效 lane 不一致" if explicit_lane else "继承自举值形态不合法"
        else:
            reason = "外部 TMPDIR"
        _warn(
            f"[WARN] {reason} 已忽略: {env!r}(进程 {os.getpid()})。\n"
            f"外部值被忽略, 已改由本模块按 lane 自举接管, 无须调用者清环境变量。\n"
            f"要换根, 改 scripts/_test_lanes.py::TMP_ROOT_CANDIDATES 单一配置点。",
        )
        os.environ.pop("TMPDIR", None)
        tempfile.tempdir = None
    try:
        root = lanes.acquire(lane, base=_pick_root())
    except SystemExit:
        replay_warnings()
        raise
    for key, value in lanes.env_for(root).items():
        os.environ[key] = value
    tempfile.tempdir = None  # 清 gettempdir 缓存, 强制按新 TMPDIR 重算
    _INSTANCE_ROOT = root
    _ACTIVE_LANE = lane
    actual = _norm(tempfile.gettempdir())
    expect = _norm(root)
    if actual != expect:
        replay_warnings()
        raise SystemExit(
            f"[FATAL] TMPDIR 自举后 gettempdir()={actual} 未落在 lane 目录 {expect} 下 —— "
            f"有插件先于本模块固化了 tempfile 缓存, 拒绝带病继续。"
        )
    return root


def retarget_cov_data_file(config) -> None:
    """把 coverage 数据文件重定向到 lane 目录(计划 26-11-02-0657 「coverage 落实例根」)。

    为什么不只靠 COVERAGE_FILE env(2026-11-02 实测): pytest-cov 在
    pytest_load_initial_conftests(tryfirst=True) 里就构造并 start() 了 Coverage ——
    早于任何 conftest 导入, 此刻 env 尚未由 bootstrap 设置, data_file 绑死为
    CWD 的 .coverage(=仓库根); 且 start() 后 CoverageData 已把含后缀的完整文件名
    缓存进 _filename, 事后改 config.data_file / _basename 均无效(实测 A/B/C/D 探针)。
    唯一有效面是改写主 cov 的 _data._filename(保留原后缀); combining_cov 到 finish
    才懒绑定, 改它的 config.data_file 有效。xdist worker 的 cov 在 sessionstart 才
    start(), 晚于 worker 自己的 conftest 导入 —— env 对 worker 天然有效, 无需修。
    依赖 pytest-cov==7.1.0 + coverage 7.x 私有面(uv.lock 钉版; 升级时随回归用例暴露)。
    """
    if _INSTANCE_ROOT is None:
        return
    plugin = config.pluginmanager.get_plugin("_cov")
    ctl = getattr(plugin, "cov_controller", None)
    cov = getattr(ctl, "cov", None)
    if cov is None:
        return
    target = str(_INSTANCE_ROOT / "cov")
    data = getattr(cov, "_data", None)
    filename = getattr(data, "_filename", None)
    if filename:
        base = getattr(data, "_basename", "") or ""
        suffix = filename[len(base):] if base and filename.startswith(base) else ""
        data._filename = target + suffix
    else:
        cov.config.data_file = target
    combining = getattr(ctl, "combining_cov", None)
    if combining is not None:
        combining.config.data_file = target


def pytest_session_finish_hook() -> None:
    """conftest 的 pytest_sessionfinish 转调这里(与 atexit 双挂), 显式释放 lane 内核锁。"""
    lanes.release()


def bootstrap(argv: list[str] | None = None) -> Path:
    """入口: conftest 模块级调用。返回 lane 目录。进程内幂等(tests/conftest.py 与 tests/unit/conftest.py 都会调)。"""
    global _BOOTSTRAPPED
    if _BOOTSTRAPPED:
        return _INSTANCE_ROOT
    root = _acquire_instance_root(argv)
    _BOOTSTRAPPED = True
    return root
