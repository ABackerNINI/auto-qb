"""linux_ci.py 守阵 —— docker exec 常驻容器形态(计划 26-11-12-0152 S2)的行为钉面。

只测**纯函数与生成的脚本文本**: 真起容器跑全量属 `test.linux` 本体 —— 慢、要网, 不做守阵。
生成面(bash 脚本)是纯文本, 文本断言即行为断言 —— 拆掉任一被钉面(排除清单项 / 内层 timeout /
pid 标记 / 双条件清扫 / delta 路线 / 固定实例目录清扫)对应用例即红。容器网络纯函数(container_env / rewrite_proxy)
钉面沿用 2026-10-11 立的阵: 回环改写 + no_proxy 恒并回环(缺任一 => 回环端点用例假红)。

跑法: python <包>/scripts/test_linux_ci.py  ·  uv run pytest .commands -q --no-cov (test.pkg 口径)

## 测试计划
- test_loopback_proxy_rewritten_to_host_gateway   回环代理 -> host.docker.internal(容器直收 -e)
- test_non_loopback_proxy_passes_through          真网关代理原样透传
- test_no_proxy_always_covers_loopback            no_proxy 恒并入回环(缺它 => 回环用例被代理拦截)
- test_lang_is_pinned_for_utf8_output             LANG 仍钉 C.UTF-8
- test_safety_probe_admits_action_without_args    `--safety` 自认 action-without-args(闸门别白跑全量)
- test_excludes_match_plan_d4_list                tar 排除清单逐项对齐计划 D4(不多不少)
- test_tar_cmd_streams_whole_tree_with_git        打包整棵工作树进 stdin 流, .git 不在排除面
- test_extract_script_unpacks_to_work_code        解包前同 slug 存活守卫(exit 30), 解包段先写标记再快照 rm, 落 $AQB_WORK/code
- test_pick_venv_template_d3_both_baked           3.12/3.13 双模板路径, 其余版本响亮拒绝
- test_auto_slug_shape                            自动 slug = aqb-<pid>-<时刻>
- test_sanitize_name_rejects_unsafe               --name 收紧 slug 安全集, 路径毒字符拒收
- test_run_script_inner_timeout_layering          timeout 与 pytest 本体单条钉紧耦合, 值 < 引擎 1800 且余量 >= 240s
- test_run_script_exports_testbed_profile         pytest 前 export AUTO_QB_TESTBED=1(挂钟性能基准选 testbed 档: 容器配额/并行会话放大非回归)
- test_run_script_writes_and_clears_run_pid       .run-pid 开头写、记 bash $$、EXIT trap 自清(R6, 覆盖 venv 准备段)
- test_run_script_uses_export_pip_delta_route     delta 走 export --no-hashes + uv pip install, 无 uv sync; 准备段失败 rc 20-24 各带 [FAIL]+NEXT
- test_run_script_copies_template_venv            首建 cp -a 模板 venv, 不全建(S1 拍板 R4)
- test_sweep_double_condition_and_bounded_root    清扫 = pid 死 + mtime 超龄双条件, 值钉 12h(linux_ci 单点, 字面强钉; _tmp_bootstrap 已无年龄阈值可对齐), 只动 /root/auto-qb-tests/
- test_instance_sweep_removes_only_dead_owner_instance_dirs    实例目录清扫只删「带 owner 标记且 pid 已死」的条目; 无标记 / 读不出 pid / 仍活或判不准一律跳过; base 解析同 _system_temp(TMP->TEMP->/tmp, 不看 TMPDIR); 不碰 /root/auto-qb-tests; 符号链接条目跳过、删前规范化路径核仍在 base 之下
- test_run_script_sweeps_instance_dirs_before_anything_else     run_script 内嵌该清扫, 顺序: run-pid 标记 -> 清扫 -> venv 拷贝 -> pytest
- test_workdir_sweep_untouched_by_instance_sweep               既有 sweep_script 原样(只动 workdir 单根、看 mtime 年龄); 实例清扫不看年龄、只看属主死活
- test_instance_sweep_names_match_bootstrap_module             base 名 / 属主标记名与 tests/unit/_tmp_bootstrap.py 常量文本对账
- test_engine_timeout_pinned_1800                 config.toml 的 test.linux 引擎 timeout 钉 1800(防回退 900)
- test_ensure_docker_local_engine_ok_leaves_env_alone      本机引擎可达: 不设 DOCKER_HOST, 健康路径零输出
- test_ensure_docker_falls_back_to_remote_and_prints       未设 DOCKER_HOST + 本机不可达: 自动回落默认宿主机并打回落行
- test_ensure_docker_fallback_target_env_override          AUTO_QB_TESTBED_DOCKER_HOST 覆盖回落目标
- test_ensure_docker_default_target_pinned                 默认宿主机钉值 tcp://192.168.1.122:2375(拓扑事实, 改须连 run.md)
- test_ensure_docker_fallback_unreachable_restores_env     回落也不可达: 还原 DOCKER_HOST + [FAIL] 带 netstat/curl 排查行
- test_ensure_docker_degrade_mode_passes_when_unreachable  require_engine=False(linux_clean 降级面): 不可达放行且还原 env
- test_ensure_docker_explicit_host_unreachable_no_refallback  DOCKER_HOST 已设但不可达: 不二次回落, env 不改写, [FAIL] 带目标值
- test_ensure_docker_cli_missing_stops                     CLI 缺席: [STOP] 带安装与 DOCKER_HOST 指引
- test_docker_cli_discovered_from_winget_layout            winget 安装树真实找回: 目录前插 PATH(跨平台双文件名)
- test_engine_reachable_subprocess_contract                探针契约: docker version + timeout 兜悬挂 + rc!=0/超时判不可达
- test_target_port_parses_and_defaults                     诊断行端口从目标解析(评审 nit: netstat/curl 指向同一目标), 缺省/解析失败回 2375
"""

from __future__ import annotations

import os
import re
import shutil
import tomllib
from pathlib import Path

import linux_ci
import linux_env

LOOPBACK = {"127.0.0.1", "localhost", "::1"}
ENGINE_TIMEOUT_LIMIT = 1800  # .commands/test/config.toml 里 test.linux 的引擎包装超时

# ---- 代理透传(保留面) ----


def test_loopback_proxy_rewritten_to_host_gateway() -> None:
    pairs = linux_ci.container_env({
        "http_proxy": "http://127.0.0.1:4085",
        "HTTPS_PROXY": "http://localhost:8080/",
    })
    env = dict(pairs)
    assert env["http_proxy"] == "http://host.docker.internal:4085"
    assert env["HTTPS_PROXY"] == "http://host.docker.internal:8080/"


def test_non_loopback_proxy_passes_through() -> None:
    pairs = linux_ci.container_env({"http_proxy": "http://10.1.2.3:3128"})
    assert dict(pairs)["http_proxy"] == "http://10.1.2.3:3128"


def test_no_proxy_always_covers_loopback() -> None:
    for seed in ({}, {"no_proxy": "example.com"}, {"http_proxy": "http://127.0.0.1:4085"}):
        env = dict(linux_ci.container_env(seed))
        bypass = set(env["no_proxy"].split(","))
        assert LOOPBACK <= bypass, seed
        assert env["no_proxy"] == env["NO_PROXY"]
        if "example.com" in (seed.get("no_proxy") or ""):
            assert "example.com" in bypass, "宿主已有的放行项不许被覆盖"


def test_lang_is_pinned_for_utf8_output() -> None:
    assert dict(linux_ci.container_env({}))["LANG"] == "C.UTF-8"


def test_safety_probe_admits_action_without_args() -> None:
    assert linux_ci.main(["--safety"]) == 0


# ---- D4 推模式: tar 流 ----


def test_excludes_match_plan_d4_list() -> None:
    assert set(linux_ci.EXCLUDES) == {
        "__pycache__",
        ".venv",
        "node_modules",
        "dist",
        ".tools",
        ".coverage",
        ".coverage.*",
        ".pytest_cache",
        ".ruff_cache",
        "auto-qb-data",
        "tmp-analysis",
    }
    assert all(not p.startswith("/") for p in linux_ci.EXCLUDES), "排除模式必须是相对形态"


def test_tar_cmd_streams_whole_tree_with_git() -> None:
    root = Path("repo-root")
    cmd = linux_ci.tar_cmd(root)
    assert cmd[:2] == ["tar", "-C"] and cmd[2] == str(root), "打包基准 = 仓库根"
    for pat in linux_ci.EXCLUDES:
        assert pat in cmd, f"排除清单项漏传: {pat}"
    assert "-cf" in cmd and cmd[-2:] == ["-", "."], "输出走 stdin 流, 打包整棵树"
    assert ".git" not in linux_ci.EXCLUDES, ".git 必须随拷(find_root 坑)"


def test_extract_script_unpacks_to_work_code() -> None:
    script = linux_ci.extract_script()
    # 同 slug 存活守卫(D5): 前一轮孤儿/同名并发双启时, 不许在活进程头顶删 code 双跑 pytest
    assert "kill -0" in script and "exit 30" in script, "标记 pid 仍活 -> [FAIL] exit 30 拒删 code"
    assert "[FAIL]" in script and "NEXT:" in script, "存活拒绝行自带 NEXT(换 --name / 等结束或清扫)"
    guard = script.index("kill -0")
    rm = script.index('rm -rf "$AQB_WORK/code"')
    marker = script.index('printf \'%s\\n\' "$$" > "$m"')
    assert guard < marker < rm, "顺序: 存活核验 -> 写解包段标记 -> 才许 rm(快照语义)"
    assert "trap" not in script, "解包段标记不设 trap(被杀 = bash 死 pid 留存, 交下轮 sweep 回收)"
    assert script.index('mkdir -p "$AQB_WORK/code"') > rm, "先删后建再解(顺序错了快照语义失效)"
    assert "tar -xf - -C" in script, "从 stdin 解 tar 流"


# ---- 会话面(D5) ----


def test_pick_venv_template_d3_both_baked() -> None:
    assert linux_ci.pick_venv_template("3.12") == "/opt/venv-3.12"
    assert linux_ci.pick_venv_template("3.13") == "/opt/venv-3.13"
    try:
        linux_ci.pick_venv_template("3.14")
    except ValueError as exc:
        assert "3.12" in str(exc) and "3.13" in str(exc), "失败行带已烘版本指引"
    else:
        raise AssertionError("未烘的版本必须响亮拒绝, 不许静默回落")


def test_auto_slug_shape() -> None:
    assert re.fullmatch(r"aqb-\d+-\d{8}T\d{6}", linux_ci.auto_slug()), "aqb-<pid>-<时刻>"


def test_sanitize_name_rejects_unsafe() -> None:
    assert linux_ci.sanitize_name("My-Run") == "my-run", "大写折小写(只此一处静默变换)"
    for bad in ("../evil", "a b", "my_run", "-lead", "", "x" * 65):
        try:
            linux_ci.sanitize_name(bad)
        except ValueError:
            continue
        raise AssertionError(f"毒 slug 应拒收: {bad!r}")


# ---- 容器内主脚本 ----


def test_run_script_exports_testbed_profile() -> None:
    script = linux_ci.run_script()
    assert "export AUTO_QB_TESTBED=1" in script and script.index("export AUTO_QB_TESTBED=1") < script.index(
        ".venv/bin/python -m pytest"
    ), "pytest 前必须置 testbed 档标记: 挂钟性能基准按容器实测档判(并行会话放大非回归)"


def test_run_script_inner_timeout_layering() -> None:
    script = linux_ci.run_script()
    # 单条钉紧耦合: timeout 必须直接包裹 pytest 本体 —— 拆成两条独立子串断言时,
    # 变异把 timeout 挪去包裹别的命令而两段子串各自仍在, 会假绿。
    assert (
        f"timeout -k {linux_ci.TIMEOUT_KILL_GRACE} {linux_ci.INNER_PYTEST_TIMEOUT} "
        ".venv/bin/python -m pytest tests -q"
    ) in script, "pytest 必须被容器内 timeout 内层直接包裹(R6: 内层先到先干净退出)"
    margin = ENGINE_TIMEOUT_LIMIT - linux_ci.INNER_PYTEST_TIMEOUT
    assert margin >= 240, f"内外层余量 {margin}s < 240s: tar 推送 + venv 准备没地方放"


def test_run_script_writes_and_clears_run_pid() -> None:
    script = linux_ci.run_script()
    marker = 'printf \'%s\\n\' "$$" > "$AQB_WORK/.run-pid"'
    assert marker in script, "标记在脚本开头写入且记 bash 自身 pid(覆盖 venv 准备段, 客户端被杀即死)"
    assert script.index(marker) < script.index("cd \"$AQB_WORK/code\""), "标记先于一切准备步(后置会漏准备段)"
    assert 'trap \'rm -f "$AQB_WORK/.run-pid"\' EXIT' in script, "EXIT trap 自清(正常/准备段失败均清; SIGKILL 不跑 trap = 留给 sweep)"
    assert "$PT_PID" not in script, "旧形态(timeout 子进程 pid)已退役"


def test_run_script_uses_export_pip_delta_route() -> None:
    script = linux_ci.run_script()
    assert "uv export --frozen --format requirements-txt --no-hashes" in script, \
        "delta 走 export --no-hashes(S1 拍板: 锁文件绝对 URL 不吃镜像索引, 计划 §10 R4)"
    assert "uv pip install" in script and "-e . --no-deps" in script, "editable 补装项目本体"
    assert "uv sync" not in script, "禁 uv sync --frozen(下载源按锁文件绝对 URL 直连, 镜像索引无效)"
    for code in ("exit 20", "exit 21", "exit 22", "exit 23", "exit 24"):
        assert code in script, f"准备段失败须独立 rc({code})与 pytest 失败可分辨"
    fail_lines = [line for line in script.splitlines() if "[FAIL]" in line]
    assert len(fail_lines) == 5 and all("NEXT:" in line for line in fail_lines), \
        "准备段每步失败行自带 NEXT(生产口径)"


def test_run_script_copies_template_venv() -> None:
    script = linux_ci.run_script()
    assert 'cp -a "$AQB_VENV/." .venv/' in script, "首建 cp -a 模板 venv(不全建)"
    assert '[ ! -x .venv/bin/python ]' in script, "已有 venv 时跳过 cp(幂等复用)"


# ---- R6 兜底清扫 ----


def test_sweep_double_condition_and_bounded_root() -> None:
    script = linux_ci.sweep_script(linux_ci.SWEEP_AGE_SECONDS)
    assert f"-ge {linux_ci.SWEEP_AGE_SECONDS}" in script, "mtime 超龄条件在"
    assert "kill -0" in script, "内嵌 pid 已死条件在 —— 双条件缺一不可, 绝不按名字猜删"
    assert '[ -f "$m" ] || continue' in script, "无 .run-pid 标记的目录绝不碰"
    root = linux_ci.TESTS_ROOT
    assert f'root="{root}"' in script and "$root" in script, "清扫只动 /root/auto-qb-tests/ 面"
    assert script.count('rm -rf "$d"') == 1, "只 rmtree 整个 workdir, 不钻子树"
    # 阈值强钉: 常量注入再核对自身是同义反复, 阈值漂离 12h 须红。12h 自此以 linux_ci 自身为单点
    # (tests/unit/_tmp_bootstrap.py 已改为固定实例目录 + 自举时同步清空, 不再有年龄阈值可对齐)。
    assert linux_ci.SWEEP_AGE_SECONDS == 12 * 3600, \
        "清扫 mtime 阈值钉 12h(linux_ci 单点; 与头注宣称口径一致)"


# ---- 固定实例目录清扫(起 pytest 前; 独立于上面的 R6 workdir 清扫) ----


def test_instance_sweep_removes_only_dead_owner_instance_dirs() -> None:
    script = linux_ci.instance_sweep_script()
    # 只动容器系统 temp 下的固定实例目录 base(与 tests/unit/_tmp_bootstrap.py::_system_temp 同口径: TMP -> TEMP -> /tmp,
    # 不看 TMPDIR —— 自举会把外部 TMPDIR 当外部值忽略掉), 不碰 workdir 根
    assert 'base="${TMP:-${TEMP:-/tmp}}/' + linux_ci.INSTANCE_BASE_NAME + '"' in script, \
        "清扫根 = 容器系统 temp 下的固定实例目录 base, 解析顺序同 _system_temp"
    assert "TMPDIR" not in script, "不看 TMPDIR: 自举先清掉外部 TMPDIR, 按它清扫会在错的 base 下静默空转"
    assert linux_ci.TESTS_ROOT not in script, "与 workdir 清扫互不相干: 不得出现 /root/auto-qb-tests"
    # 无属主标记的条目(旧名 / 杂项)绝不碰
    assert f'mark="$d/{linux_ci.INSTANCE_OWNER_MARK}"' in script and '[ -f "$mark" ] || continue' in script, \
        "没有 owner 属主标记的条目不碰"
    assert "sed -n 's/^pid=\\([0-9][0-9]*\\)$/\\1/p' \"$mark\"" in script, "pid 只认 pid=<纯数字> 整行"
    assert '[ -n "$pid" ] || continue' in script, "标记里读不出纯数字 pid: 拿不准, 跳过"
    # 判活拿不准一律跳过: /proc 在 或 kill -0 成功, 任一说活就跳过(只会多留, 不会多删)
    assert 'if [ -d "/proc/$pid" ] || kill -0 "$pid" 2>/dev/null; then' in script, "双探针取宽: 任一说活即跳过"
    skip = script.index('echo "[linux-ci] 实例目录清扫跳过')
    assert script.index("kill -0") < skip < script.index('rm -rf "$d"'), "顺序: 判活 -> 跳过行 -> 才许删"
    assert skip < script.index("continue", skip) < script.index('rm -rf "$d"'), "跳过行之后紧跟 continue, 不落到 rm -rf"
    assert script.count('rm -rf "$d"') == 1, "只整目录删命中的条目, 不钻子树"
    # F22: bash 的 */ 会匹配到指向目录的符号链接, rm -rf 顺着它删就出了 base -> 链接条目一律跳过, 只删真实目录;
    #      删之前把路径规范化核一遍仍在 base 之下, 核不了(realpath / readlink 都不可用)就整段不删
    assert script.index('[ -L "$d" ] && continue') < script.index('[ -d "$d" ] || continue') \
        < script.index('[ -f "$mark" ] || continue'), "先拒符号链接、再认真实目录, 之后才看属主标记"
    assert 'base_real=$(realpath "$base"' in script and '[ -n "$base_real" ] || exit 0' in script, \
        "base 先规范化; 规范化不了就整段空转, 不带病核边界"
    assert 'real=$(realpath "$d"' in script and 'case "$real/" in' in script and '"$base_real"/*) ;;' in script
    assert script.index('case "$real/" in') < script.index('rm -rf "$d"'), "边界核对在删除之前"
    assert 'realpath "$d" 2>/dev/null || readlink -f "$d" 2>/dev/null || true' in script, \
        "规范化失败的条目 real 为空, 落到 *) 分支跳过"
    # 整段是子壳 + exit 0: run_script 是 set -eu, 清扫出任何状况都不许挡本轮
    assert script.startswith("(\n") and script.rstrip().endswith("\nexit 0\n)"), "包在子壳里并以 exit 0 收尾"
    assert "[FAIL]" not in script, "清扫失败只打 [linux-ci] 行, 不混进准备段的 [FAIL] 计数"


def test_run_script_sweeps_instance_dirs_before_anything_else() -> None:
    script = linux_ci.run_script()
    assert linux_ci.instance_sweep_script().rstrip() in script, \
        "run_script 必须内嵌 instance_sweep_script(不与 sweep_script 混写)"
    first_rm = script.index('rm -rf "$d"')
    assert script.index('trap \'rm -f "$AQB_WORK/.run-pid"\' EXIT') < first_rm, "先落 run-pid 标记与 trap, 再清扫"
    assert first_rm < script.index('cp -a "$AQB_VENV/."'), "清扫先于 venv 拷贝(先把盘腾出来)"
    assert first_rm < script.index(".venv/bin/python -m pytest"), "清扫必须先于 pytest: 本轮自举之前把死属主目录清掉"
    assert script.count('rm -rf "$d"') == 1, "清扫段只嵌入一次"


def test_workdir_sweep_untouched_by_instance_sweep() -> None:
    """既有 sweep_script 被钉死只动 /root/auto-qb-tests(见上); 实例目录清扫另起一段, 两边判据互不渗透。"""
    workdir_sweep = linux_ci.sweep_script(linux_ci.SWEEP_AGE_SECONDS)
    assert 'root="/root/auto-qb-tests"' in workdir_sweep and "kill -0" in workdir_sweep, "workdir 清扫仍是原样"
    assert "/tmp" not in workdir_sweep and linux_ci.INSTANCE_OWNER_MARK not in workdir_sweep, \
        "workdir 清扫不认实例目录的 base, 也不认它的属主标记"
    instance_sweep = linux_ci.instance_sweep_script()
    assert "mtime" not in instance_sweep and "stat -c" not in instance_sweep and ".run-pid" not in instance_sweep, \
        "实例目录清扫不看年龄、不认 workdir 标记, 只看属主死活"


def test_instance_sweep_names_match_bootstrap_module() -> None:
    """文本对账: base 名与属主标记名必须与 tests/unit/_tmp_bootstrap.py 的常量同字面(那边改名这边必须跟, 否则清扫
    永远扫不到东西 —— 不报错, 只是静默失效)。"""
    src = (Path(linux_ci.__file__).resolve().parents[3] / "tests" / "unit" /
           "_tmp_bootstrap.py").read_text(encoding="utf-8")
    mark = re.search(r'^BOOTSTRAP_MARK\s*=\s*"([^"]+)"', src, re.MULTILINE)
    owner = re.search(r'^OWNER_MARK\s*=\s*"([^"]+)"', src, re.MULTILINE)
    assert mark and owner, "_tmp_bootstrap.py 里找不到 BOOTSTRAP_MARK / OWNER_MARK 的字面定义"
    assert linux_ci.INSTANCE_BASE_NAME == mark.group(1), "base 名漂移: 清扫会扫错目录"
    assert linux_ci.INSTANCE_OWNER_MARK == owner.group(1), "属主标记名漂移: 清扫会把所有实例目录当成无标记而不碰"


# ---- 引擎面 ----


def test_engine_timeout_pinned_1800() -> None:
    cfg_path = Path(linux_ci.__file__).resolve().parents[1] / "config.toml"
    with cfg_path.open("rb") as fh:
        cfg = tomllib.load(fh)
    timeout = cfg["tasks"]["test.linux"]["timeout"]
    assert timeout == ENGINE_TIMEOUT_LIMIT, \
        f"引擎包装超时钉 {ENGINE_TIMEOUT_LIMIT}(900s 旧值连推送带全量必超, issue 26-11-12-0053)"
    assert linux_ci.INNER_PYTEST_TIMEOUT < timeout, "内层必须先于引擎包装到点, 否则分层失效"


# ---- docker 就绪回落面(linux_env.ensure_docker, 客户机形态) ----
# 全部走桩: 不探真 docker、不依赖本机 docker 状态 —— 拓扑事实钉在常量与消息文本上。
# 常量与桩的环境面(DOCKER_HOST / AUTO_QB_TESTBED_DOCKER_HOST)逐用例清场, 防本机用户级
# 环境变量(客户机常态)串味。


def _stub_engine(monkeypatch, ok_without_host: bool, ok_with_host: bool) -> None:
    """_engine_reachable 打桩: 未设 DOCKER_HOST(本机探测)与已设(回落/显式目标)分别给真假。"""
    def fake(timeout_s: int = 10) -> bool:
        if os.environ.get("DOCKER_HOST"):
            return ok_with_host
        return ok_without_host

    monkeypatch.setattr(linux_env, "_engine_reachable", fake)


def _clean_env(monkeypatch) -> None:
    monkeypatch.delenv("DOCKER_HOST", raising=False)
    monkeypatch.delenv(linux_env.REMOTE_DOCKER_HOST_ENV, raising=False)
    monkeypatch.setattr(linux_env, "_docker_cli_available", lambda: True)


def test_ensure_docker_local_engine_ok_leaves_env_alone(monkeypatch, capsys) -> None:
    _clean_env(monkeypatch)
    _stub_engine(monkeypatch, ok_without_host=True, ok_with_host=False)
    assert linux_env.ensure_docker() is True
    assert "DOCKER_HOST" not in os.environ, "本机引擎可达: 不许设 DOCKER_HOST"
    assert capsys.readouterr().out == "", "健康路径零输出"


def test_ensure_docker_falls_back_to_remote_and_prints(monkeypatch, capsys) -> None:
    _clean_env(monkeypatch)
    _stub_engine(monkeypatch, ok_without_host=False, ok_with_host=True)
    assert linux_env.ensure_docker() is True
    assert os.environ["DOCKER_HOST"] == linux_env.REMOTE_DOCKER_HOST_DEFAULT, "回落即钉默认宿主机"
    out = capsys.readouterr().out
    assert "[docker]" in out and linux_env.REMOTE_DOCKER_HOST_DEFAULT in out, "回落行带目标"
    assert linux_env.REMOTE_DOCKER_HOST_ENV in out, "回落行带覆盖变量指引"


def test_ensure_docker_fallback_target_env_override(monkeypatch) -> None:
    _clean_env(monkeypatch)
    monkeypatch.setenv(linux_env.REMOTE_DOCKER_HOST_ENV, "tcp://other-host:2375")
    _stub_engine(monkeypatch, ok_without_host=False, ok_with_host=True)
    assert linux_env.ensure_docker() is True
    assert os.environ["DOCKER_HOST"] == "tcp://other-host:2375", "覆盖变量优先于默认钉值"


def test_ensure_docker_default_target_pinned() -> None:
    assert linux_env.REMOTE_DOCKER_HOST_DEFAULT == "tcp://192.168.1.122:2375", \
        "默认宿主机钉值(拓扑事实; 改宿主机须连 memory-bank/testing/run.md「客户机形态」一起改)"


def test_ensure_docker_fallback_unreachable_restores_env(monkeypatch, capsys) -> None:
    _clean_env(monkeypatch)
    _stub_engine(monkeypatch, ok_without_host=False, ok_with_host=False)
    assert linux_env.ensure_docker() is False
    assert "DOCKER_HOST" not in os.environ, "回落失败不残留半成品 DOCKER_HOST"
    out = capsys.readouterr().out
    assert "[FAIL]" in out and "netstat" in out and "curl" in out, "失败行带宿主机侧排查指引"


def test_ensure_docker_degrade_mode_passes_when_unreachable(monkeypatch, capsys) -> None:
    _clean_env(monkeypatch)
    _stub_engine(monkeypatch, ok_without_host=False, ok_with_host=False)
    assert linux_env.ensure_docker(require_engine=False) is True, \
        "linux_clean 降级面: 引擎不可达不挡路(daemon 未起也要出盘点报告, 旧行为)"
    assert "DOCKER_HOST" not in os.environ, "降级面同样还原环境变量"
    assert capsys.readouterr().out == "", "降级面成功路径不打 [FAIL](报告面自行降级)"


def test_ensure_docker_explicit_host_unreachable_no_refallback(monkeypatch, capsys) -> None:
    monkeypatch.delenv(linux_env.REMOTE_DOCKER_HOST_ENV, raising=False)
    monkeypatch.setenv("DOCKER_HOST", "tcp://down-host:2375")
    monkeypatch.setattr(linux_env, "_docker_cli_available", lambda: True)
    _stub_engine(monkeypatch, ok_without_host=False, ok_with_host=False)
    assert linux_env.ensure_docker() is False
    assert os.environ["DOCKER_HOST"] == "tcp://down-host:2375", "用户显式钉的目标不许被改写/清除"
    assert "tcp://down-host:2375" in capsys.readouterr().out, "[FAIL] 行带用户钉的目标值"


def test_ensure_docker_cli_missing_stops(monkeypatch, capsys) -> None:
    monkeypatch.setattr(linux_env, "_docker_cli_available", lambda: False)
    assert linux_env.ensure_docker() is False
    out = capsys.readouterr().out
    assert "[STOP]" in out and "DOCKER_HOST" in out, "STOP 行带 CLI 安装与 DOCKER_HOST 指引"


def test_docker_cli_discovered_from_winget_layout(monkeypatch, tmp_path) -> None:
    # 真实 which + 伪造 winget 安装树: PATH 清空使 CLI 缺席, 再证目录前插找回(跨平台双文件名)
    monkeypatch.setenv("PATH", "")
    monkeypatch.setenv("PATHEXT", ".EXE")
    bindir = tmp_path / "Microsoft" / "WinGet" / "Packages" / "Docker.DockerCLI_test" / "docker"
    bindir.mkdir(parents=True)
    (bindir / "docker.exe").write_bytes(b"")
    if os.name != "nt":
        posix_cli = bindir / "docker"
        posix_cli.write_bytes(b"")
        posix_cli.chmod(0o755)
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    assert linux_env._docker_cli_available() is True
    assert os.environ["PATH"].split(os.pathsep)[0] == str(bindir), "winget 目录前插进 PATH"
    assert shutil.which("docker") is not None, "前插后真实 which 找回"


def test_engine_reachable_subprocess_contract(monkeypatch) -> None:
    calls: list[tuple] = []

    class OkProc:
        returncode = 0

    def fake_run_ok(cmd, **kwargs):
        calls.append((cmd, kwargs.get("timeout")))
        return OkProc()

    monkeypatch.setattr(linux_env.subprocess, "run", fake_run_ok)
    assert linux_env._engine_reachable() is True
    assert calls[0][0][:2] == ["docker", "version"], "引擎探针 = docker version(Server 段)"
    assert calls[0][1] == linux_env.DOCKER_PROBE_TIMEOUT_SECONDS, \
        "探针必须带 timeout(防火墙静默丢包时连接悬挂, 无限等会卡死整个 task)"

    class FailProc:
        returncode = 1

    monkeypatch.setattr(linux_env.subprocess, "run", lambda *a, **k: FailProc())
    assert linux_env._engine_reachable() is False, "rc!=0 -> 不可达"

    def boom(*a, **k):
        raise linux_env.subprocess.TimeoutExpired(cmd="docker", timeout=10)

    monkeypatch.setattr(linux_env.subprocess, "run", boom)
    assert linux_env._engine_reachable() is False, "探针悬挂 -> 判不可达, 不许抛穿"


def test_target_port_parses_and_defaults() -> None:
    assert linux_env._target_port("tcp://192.168.1.122:2375") == 2375
    assert linux_env._target_port("tcp://other-host:12399") == 12399, "覆盖端口须进诊断行(评审 nit: netstat/curl 指向同一目标)"
    assert linux_env._target_port("tcp://bare-host") == 2375, "目标缺端口回默认"
    assert linux_env._target_port("nonsense") == 2375, "解析失败回默认, 诊断行不许比连接先挂"
