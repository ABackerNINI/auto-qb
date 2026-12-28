"""my-commit-flow 的自测(v3) —— 闸门引擎 / 占位符展开 / 静态检查 / 配置体检。stdlib `unittest`, 零依赖。

为什么放在包目录而不是项目的 `tests/`: 这份包是**跨项目资产**, 绑进某个仓库的 `tests/`
会把两边耦合起来; 它依赖的是包自己的脚本, 不是那个仓库的 `src/`。
(本项目 pyproject `[tool.pytest.ini_options]` 的 `testpaths = tests` 也不会收集到它 —— 正合预期; 提交闸门 test.commands 会跑。)

执行模型: writes 闸门池前逐条串行, 其余只读闸门在 GATE_WORKERS=4 线程池里按 weight 降序并发;
每条非 full 的 pytest 闸门(test.one / 收集面含 tests/ 的直接 pytest)注入稳定 env
`AQ_TEST_LANE=pytest.gate.<g>-<c>`, test.full 作业不注入(仍走 pytest.full), pytest 闸门真并发;
失败一律按配置序归位。

跑法:
    python <包>/scripts/test_pipeline.py
    uv run pytest .commands -q --no-cov   (test.commands 的口径)

v3(计划 26-09-28-0157)收掉的旧面: 检查表分类(classify_sync / sync_recipe / behind_rows /
classify_merge_probe)随检查表一起删除 —— 同步行分类改由 test_sync.py 用**真实临时仓库**测。

## 测试计划
- GlobMatchTest                <changed:>/<each:> 的 GLOB 语义(**/ 跨目录)
- HitTest                      red_lines/warn_lines/gates match 的命中面(2026-11-17 S4 起 fnmatch glob):
                               裸串=精确(旧前缀/子串双口径退役, 显式化写 foo*/*foo*)/ `*` 跨 `/` /
                               `*.cookies*` 类写法可命中(T4 面 A 回归)/ glob 元字符与转义 /
                               大小写敏感(不随宿主归一) / 空串哨兵匹配零 + gates_for 空清单仍命中
- ExpandTest                   占位符五类(含 <python> = 当前解释器) + 展开失败 + each_limit + 空格引号
                               + <python> 按宿主 shell 转义(Windows 双引号 / POSIX shlex.quote, 元字符不逃逸, F2)
                               + F-15: _quote 等价 list2cmdline / shlex.quote, 展开后未引用元字符
                                 (& | ^ % ! ") 即 ExpandError STOP, 不交 shell 解释
                               + F3/F6/F7: test_quote_space_and_meta_single_layer_parity(空格+&|^<>
                                 同现仅一层引号, 与引擎 _config._quote parity) /
                                 test_unquoted_meta_stops_posix_dollar_backtick_and_wrapped_single_quote
                                 (POSIX 双引号内 $ / 反引号与 shlex.quote 串被双引号包围均 STOP) /
                                 test_space_and_meta_argv_arrives_verbatim(expand_run / task_commands
                                 经真实 shell 的 argv 原样到达)
                               + F16/F17/F18/F24 红绿守卫: Windows 双引号内 % / ! STOP(引擎与闸门同口径) /
                                 session.token 红线通配覆盖备份副本 / POSIX shlex.quote 三段式转义放行 /
                                 <root> 与 <skill-dir:> 含空格&|^ 单层引用放行、含 % ExpandError
                               + 复跑扩面只喂 <changed:>(changed_extra 去重保序 / <each:> 不读)
                               + 长度守卫(<changed:> 超预算分片不丢件 / 分片后仍超限 ExpandError /
                                 shard=false 聚合闸门不分片, 超限 STOP)
- RunGatesTest                 闸门执行: 全过静默 / 失败留末 20 行 / 超时 / 人工闸门不执行 /
                               展开失败不降级 / 无匹配跳过静默(rc/跳过语义不变, 2026-11-29
                               反转 26-11-17-2339 可见提示) /
                               并发执行(方案 B): 失败按提交序确定 / ran 计数 / 展开失败排在执行失败前 /
                               分片执行不截断(参数全到) / 长度守卫失败 rc=-2 不降级 /
                               聚合闸门 shard=false 在 100+ 文件时单条 STOP /
                               writes 闸门票前逐条串行(会改文件的闸门先跑完才放只读闸门进池,
                               无半截文件竞态) + 失败仍按配置序排列(issue 26-12-21-0427) /
                               weight 高的先入池(长作业占首波 worker, 消队头阻塞) + 失败归位仍按配置序
                               + 脏 gate 的 weight 归一化不崩排序 /
                               闸门并行与 lane 注入: test_pytest_gates_run_in_parallel(多条 pytest 闸门
                               真并发, 峰值>=2, 无 _TEST_INSTANCE_LOCK) /
                               test_gate_lane_env_shape_stable_and_uses_full_config_order(同配置重复跑
                               同值, g=全量配置序 1-based/c=展开序 0-based, 分片 c 递增) /
                               test_full_pytest_gate_does_not_inject_lane(test.full 不注入, 仍走 pytest.full) /
                               test_ordinary_readonly_gates_still_run_in_parallel(只读闸门并发且无 lane env) /
                               test_mixed_gates_keep_config_order_and_ran(混合场景失败按配置序归位、ran 不变) /
                               test_uses_test_instance_semantics(按命令语义判定需要 lane 的 pytest 闸门) /
                               timings 收集器按配置序收全部执行命令(含直调脚本/rc/耗时), 默认 None 静默
- GateScopingConfigTest        闸门收窄形态(计划 26-11-01-0434): drift 三条(--files/--full)/ caps 三条
                               (--files)/ test.commands 一条(按改动类型分发) 逐字钉死 + 脚本侧参数在位
                               test_caps_gate_scoped_mode_exists_in_scripts 单钉 caps 脚本 --files 旗标
                               test_gtm_cpp_check_gate_contract 包内恒验 gtm-cpp.check 闸门契约(auto=true /
                               --static-only / run.py 指向), 不随项目层 skip
                               test_gtm_cpp_check_gate_covers_fingerprint_inputs_and_static_only 以 .commands/gtm-cpp
                               目录判单拷, 包在位先断言 config.toml 与 build_info.py 存在再核指纹覆盖
                               (单拷环境缺 memory-bank / gtm-cpp 包时, 跨包用例显式 skip, 本仓全量仍真执行)
- GitRetryTest                 git 命令: 单次 20s 超时 + 有界重试(网络子命令失败即重试 / 非幂等本地写
                               不重试 / 只读命令仅超时与瞬时签名重试 / attempts=1 关重试 / retry_note
                               / 子命令跳可执行名: Windows 全路径与 POSIX 全路径都认, 反斜杠归一
                               不绑宿主, issue 0912)
- MirrorNoRetryTest            GitHub 镜像只给超时不给重试 —— 静态守住 push.py 那一行(attempts=1)
- ResolveRemoteTest            远端解析: origin 存在即主线 / 镜像由主线主机决定 / 只配 origin 无镜像 /
                               无 origin 走旧逻辑(host_mark / 候选名)逐字不变
- PackageRefreshTest / ReloadConfigTest  (已退役: 快照自举取代了「热刷新 / 配置重取」两条治标机制,
                              守阵迁到 test_snapshot.py —— 机制没了, 测机制的用例留着就是测不到现实的死守阵)
- SmokeSafetyTest              冒烟安全: 配置里两条 `--help` 闸门必须带 `|--with-safety`;
                               <each:> 接受该后缀; 探针摘掉「无参即真动作」脚本(超时按不安全)
- ShortTest                    失败明细里的根路径压缩(Windows 与 POSIX root 的两种分隔符形态
                               都换得掉, 不绑宿主 OS, issue 0912)
- NoTrackingRefTest            判落后一律 ls-remote 真值 —— 静态扫描禁止 refs/remotes 快照与 status -sb
- StaticNameTest               AST 找未定义名(冷门分支 NameError, push.py 曾潜伏过一例;
                               memory-bank 脚本清单用例以 memory-bank 包目录判单拷, 包在位保留
                               assertFalse(missing) 与未定义名检查, 单拷环境显式 skip)
- ConfigProblemsTest           未知键 / timeout 非法 / 生成物自动化解键类型 → STOP
                               + baseline_keep_recent 默认值 1 / 正整数守卫(拒 0/负/bool/字符串/浮点)
                               + shard/writes 合法布尔放行、非 bool 字符串 STOP(writes 静默失效会复活竞态)
                               + weight 合法非负整数放行、负数/字符串/bool/浮点 STOP(长作业优先静默失效)
                               + 2b 外置新键与 [[hooks]] fail-closed 表驱动负例(未知键/stage/when/timeout/
                                 silent/command/非表 hooks/新键类型错误全 STOP, 合法样本放行, F12)
- ShowConfigTest               --show-config 默认隐藏 2b 新键 / --extended 全量展示且不改变 load_config 生效值(F13)
"""

from __future__ import annotations

import ast
import builtins
import contextlib
import importlib.util
import io
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import tomllib
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))

import _pipeline  # noqa: E402
import _ship_config  # noqa: E402
from _ship_config import config_problems, find_root, load_config  # noqa: E402

PY = sys.executable


def ctx(root: Path, changed: list[str], each_limit: int = 99) -> dict:
    return {"root": root, "changed": changed, "each_limit": each_limit}


def _cleanup_temp(tmp: tempfile.TemporaryDirectory) -> None:
    """退避清理临时目录: Windows 上超时杀进程后 cwd/句柄释放有延迟, cleanup() 会撞 WinError 32。

    只吸收这种环境时序的 PermissionError(等待后重试同一 cleanup), 重试耗尽照抛原异常 ——
    不吞真实删除失败, 断言强度不变。非 Windows 上首轮即成功, 零额外开销。

    2026-12-22 提交闸门(test.pkg.scoped, -n8 满载 525s)实证: 生产 _pipeline.run_capture
    已 _kill_tree 杀整棵进程树并 wait, 但 Windows 内核释放被杀 cwd 目录句柄仍可超过 5s,
    旧 5s 退避耗尽 → os.rmdir 撞 WinError 32。放宽到 30s 覆盖满载收尸延迟; 正常路径首轮
    即成功, 零成本。
    """
    deadline = time.monotonic() + 30.0
    while True:
        try:
            tmp.cleanup()
            return
        except PermissionError:
            if time.monotonic() >= deadline:
                raise
            time.sleep(0.1)


class GlobMatchTest(unittest.TestCase):
    def test_star_matches_across_dirs(self) -> None:
        self.assertTrue(_pipeline._glob_match("src/auto_qb/a.py", "*.py"))
        self.assertFalse(_pipeline._glob_match("src/auto_qb/a.py", "*.md"))

    def test_double_star_with_prefix(self) -> None:
        pat = ".agents/skills/**/scripts/*.py"
        self.assertTrue(_pipeline._glob_match(".agents/skills/my-commit-flow/scripts/sync.py", pat))
        self.assertTrue(_pipeline._glob_match(".agents/skills/a/b/scripts/x.py", pat))
        self.assertFalse(_pipeline._glob_match(".agents/skills/a/b/x.py", pat))

    def test_changed_or_pattern_matches_either_subtree(self) -> None:
        """单占位符 OR: `|` 两边任一命中即入选, 无关路径不进命令行。"""
        pat = ".commands/**|.agents/skills/commands/**"
        self.assertEqual(
            _pipeline.match_changed(
                ["README.md", ".commands/kb/scripts/x.py", ".agents/skills/commands/scripts/run.py", "memory-bank/a.md"],
                pat,
            ),
            [".agents/skills/commands/scripts/run.py", ".commands/kb/scripts/x.py"],
        )
        self.assertEqual(_pipeline.match_changed(["README.md"], pat), [])

    def test_changed_or_expands_one_command_with_narrow_surface(self) -> None:
        """OR 占位符展开仍是单条 run(聚合语义), 且只带相关子树路径, 不把全部改动喂进 shell。"""
        files = ["README.md", ".commands/kb/a.py", ".agents/skills/commands/scripts/run.py"]
        cmds, reason = _pipeline.expand_run(
            "python p.py run test.commands -- <changed:.commands/**|.agents/skills/commands/**>",
            ctx(Path("."), files),
            allow_shard=False,
        )
        self.assertIsNone(reason)
        self.assertEqual(len(cmds), 1)
        self.assertIn(".commands/kb/a.py", cmds[0])
        self.assertIn(".agents/skills/commands/scripts/run.py", cmds[0])
        self.assertNotIn("README.md", cmds[0])


class HitTest(unittest.TestCase):
    """红线/警告/闸门 match 的命中面(_pipeline.hit, 2026-11-17 S4 起 fnmatch glob 语义)。

    旧实现 = 前缀 startswith 或子串 in 双口径; 新口径: 条目一律 fnmatch glob(整路径,
    大小写敏感, `*` 跨 `/`), 裸串 = 精确相等。迁移对照表(零意图漂移)在
    memory-bank/tasks/26-11-17-0046-memory-bank-skill-portability.md 进度日志。
    """
    def test_exact_bare_string_is_no_longer_prefix_or_substring(self) -> None:
        # 裸串只精确相等 —— 旧口径下 "xconfig.yml" 有前缀命中、"a/config.yml.bak" 有子串命中, 现在都不
        self.assertEqual(
            _pipeline.hit(["config.yml", "xconfig.yml", "a/config.yml.bak"], ["config.yml"]), ["config.yml"]
        )
        # 旧双口径的完整覆盖面 = 子串语义, 迁移后用 `*x*` 显式化(本仓红线条目的写法)
        self.assertEqual(
            _pipeline.hit(["config.yml", "xconfig.yml", "a/config.yml.bak"], ["*config.yml*"]),
            ["config.yml", "xconfig.yml", "a/config.yml.bak"]
        )

    def test_prefix_glob(self) -> None:
        self.assertEqual(
            _pipeline.hit(["src/a.py", "src/auto_qb/b.py", "lib/src/c.py", "srcx/d.py"], ["src/*"]),
            ["src/a.py", "src/auto_qb/b.py"]
        )  # `*` 跨 `/`; 不吃嵌套/异名前缀

    def test_substring_glob(self) -> None:
        self.assertEqual(
            _pipeline.hit(["想法.md", "docs/想法.md", "想法.md.bak"], ["*想法.md*"]), ["想法.md", "docs/想法.md", "想法.md.bak"]
        )

    def test_cookies_glob_actually_hits(self) -> None:
        # T4 面 A 回归: `*.cookies*` 类写法在旧实现下永不命中且无告警; glob 化后必须命中
        self.assertEqual(
            _pipeline.hit(["a/b.cookies.txt", "x.cookies", "a.md"], ["*.cookies*"]), ["a/b.cookies.txt", "x.cookies"]
        )

    def test_glob_metachars_are_special_and_escaping_works(self) -> None:
        self.assertEqual(_pipeline.hit(["datax1.txt"], ["data?1.txt"]), ["datax1.txt"])  # ? = 单字符
        self.assertEqual(_pipeline.hit(["data[1].txt"], ["data[1].txt"]), [])  # [1] 是字符组 = x
        self.assertEqual(_pipeline.hit(["data[1].txt"], ["data[[]1[]].txt"]), ["data[1].txt"])  # 转义字面量

    def test_case_sensitive_regardless_of_host(self) -> None:
        # fnmatchcase 钉死大小写敏感 —— fnmatch.fnmatch 在 Windows 上会归一, 会静默放宽红线面
        self.assertEqual(_pipeline.hit(["Config.YML"], ["*config.yml*"]), [])

    def test_empty_pattern_matches_nothing(self) -> None:
        # 空串不是 glob: 命中面为零; 「每次提交都跑」哨兵由 gates_for 在进 hit 之前短路
        self.assertEqual(_pipeline.hit(["a.py"], [""]), [])

    def test_gates_for_sentinel_fires_on_empty_file_list(self) -> None:
        # 纯删除提交: present 只收工作区仍存在的路径, 可为空 —— 空串哨兵闸门仍要命中
        # (2026-11-06 评审实测: 删 500 行可零评审入库的洞, 靠这条哨兵短路兜住)
        gate = {"match": [""], "run": ["x"], "auto": True}
        self.assertEqual(_pipeline.gates_for([], [gate]), [gate])
        self.assertEqual(_pipeline.gates_for([], [{"match": ["memory-bank/*"], "run": ["x"]}]), [])


class ExpandTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        # 2026-11-07 W1 起夹具用 memory-bank(计划 26-11-07-0549: 闸门里 skill-dir 的实际指向;
        # create-issue 已不再含 scripts) —— 机制断言与 skill 名无关, 名字只求贴近真实用法。
        (self.root / ".agents" / "skills" / "memory-bank").mkdir(parents=True)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_root_placeholder(self) -> None:
        cmds, skip = _pipeline.expand_run("python <root>/scripts/x.py", ctx(self.root, []))
        self.assertIsNone(skip)
        self.assertEqual(cmds, [f"python {self.root}/scripts/x.py"])

    def test_changed_placeholder(self) -> None:
        cmds, skip = _pipeline.expand_run("yapf -i <changed:*.py>", ctx(self.root, ["src/b.py", "src/a.py", "a.md"]))
        self.assertIsNone(skip)
        self.assertEqual(cmds, ["yapf -i src/a.py src/b.py"])  # 排序后拼接

    def test_changed_no_match_is_skipped(self) -> None:
        cmds, skip = _pipeline.expand_run("yapf -i <changed:*.py>", ctx(self.root, ["a.md"]))
        self.assertEqual(cmds, [])
        self.assertIn("无匹配文件", skip or "")

    def test_each_placeholder_fan_out(self) -> None:
        cmds, skip = _pipeline.expand_run(
            "<python> <each:.agents/skills/**/scripts/*.py> --help",
            ctx(self.root, [".agents/skills/a/scripts/x.py", ".agents/skills/b/scripts/y.py"])
        )
        self.assertIsNone(skip)
        self.assertEqual(len(cmds), 2)
        self.assertTrue(all(c.endswith("--help") for c in cmds))

    def test_each_limit_exceeded(self) -> None:
        files = [f".agents/skills/s{i}/scripts/x.py" for i in range(3)]
        with self.assertRaises(_pipeline.ExpandError) as raised:
            _pipeline.expand_run("<python> <each:*.py> --help", ctx(self.root, files, each_limit=2))
        self.assertIn("each_limit", str(raised.exception))

    def test_skill_dir_placeholder(self) -> None:
        cmds, skip = _pipeline.expand_run("python <skill-dir:memory-bank>/scripts/gen.py --check", ctx(self.root, []))
        self.assertIsNone(skip)
        found = _pipeline.find_skill_dir("memory-bank", self.root)
        self.assertEqual(cmds, [f"python {found}/scripts/gen.py --check"])

    def test_skill_dir_missing_is_error(self) -> None:
        with self.assertRaises(_pipeline.ExpandError) as raised:
            _pipeline.expand_run("<python> <skill-dir:create-issues>/x.py", ctx(self.root, []))
        self.assertIn("找不到 skill 目录", str(raised.exception))

    def test_python_placeholder_expands_current_interpreter(self) -> None:
        """2e / D10: 闸门展开器认 <python>, 取值即当前解释器; 未知名仍 STOP(红绿)。"""
        cmds, skip = _pipeline.expand_run("<python> -c ok", ctx(self.root, []))
        self.assertIsNone(skip)
        self.assertEqual(cmds, [f"{_pipeline._quote_python()} -c ok"])
        with self.assertRaises(_pipeline.ExpandError) as raised:
            _pipeline.expand_run("<python> <unknown:probe>", ctx(self.root, []))
        self.assertIn("无法展开", str(raised.exception))

    def test_python_placeholder_shell_quotes_special_paths(self) -> None:
        """F2: POSIX 下含 `;` / `&` / `$` 的解释器路径必须 shlex.quote, Windows 用双引号。"""
        import shlex
        from unittest import mock

        weird = "/opt/my py;echo pwned/$bin/python.exe"
        with mock.patch.object(_pipeline.sys, "executable", weird):
            for host, want in (("nt", f'"{weird}"'), ("posix", shlex.quote(weird))):
                with mock.patch.object(_pipeline.os, "name", host):
                    cmds, skip = _pipeline.expand_run("<python> -c ok", ctx(self.root, []))
                    self.assertIsNone(skip)
                    self.assertEqual(cmds, [f"{want} -c ok"])
            with mock.patch.object(_pipeline.sys, "executable", '/opt/p"y/python.exe'):
                with self.assertRaises(_pipeline.ExpandError):
                    _pipeline.expand_run("<python> -c ok", ctx(self.root, []))

    def test_unknown_placeholder_is_error(self) -> None:
        with self.assertRaises(_pipeline.ExpandError) as raised:
            _pipeline.expand_run("yapf -i <改过的 py 文件>", ctx(self.root, []))
        self.assertIn("无法展开", str(raised.exception))

    def test_quotes_paths_with_spaces(self) -> None:
        cmds, _ = _pipeline.expand_run("yapf -i <changed:*.py>", ctx(self.root, ["src/a b.py"]))
        self.assertEqual(cmds, ['yapf -i "src/a b.py"'])

    def test_quote_matches_host_shell_convention(self) -> None:
        """F-15: _quote 等价 list2cmdline(元字符补双引号) / shlex.quote, 无法安全引用即 STOP。"""
        import shlex
        import subprocess
        from unittest import mock

        with mock.patch.object(_pipeline.os, "name", "nt"):
            self.assertEqual(_pipeline._quote("src/a b.py"), subprocess.list2cmdline(["src/a b.py"]))
            self.assertEqual(_pipeline._quote("src/a&b.py"), '"src/a&b.py"')
            self.assertEqual(_pipeline._quote("src/a^b.py"), '"src/a^b.py"')
            for meta in ('%', '!', '"'):
                with self.assertRaises(_pipeline.ExpandError):
                    _pipeline._quote(f"src/a{meta}b.py")
        with mock.patch.object(_pipeline.os, "name", "posix"):
            self.assertEqual(_pipeline._quote("src/a b.py"), shlex.quote("src/a b.py"))
            self.assertEqual(_pipeline._quote("src/a&b.py"), shlex.quote("src/a&b.py"))
            for meta in ('%', '!', '"'):
                with self.assertRaises(_pipeline.ExpandError):
                    _pipeline._quote(f"src/a{meta}b.py")

    @staticmethod
    def _engine_config():
        """只读加载引擎 _config.py 做口径对照(不注入 sys.path, 不改任何引擎文件)。"""
        path = Path(__file__).resolve().parents[3] / ".agents" / "skills" / "commands" / "scripts" / "_config.py"
        spec = importlib.util.spec_from_file_location("_engine_config_probe", path)
        assert spec is not None and spec.loader is not None
        mod = importlib.util.module_from_spec(spec)
        # dataclasses + `from __future__ import annotations` 在类创建期查 sys.modules[cls.__module__]
        sys.modules[spec.name] = mod
        try:
            spec.loader.exec_module(mod)
        finally:
            sys.modules.pop(spec.name, None)
        return mod

    def test_quote_space_and_meta_single_layer_parity(self) -> None:
        """F6/F7 红绿: 空格+&|^<> 同现时两处 _quote 都只加一层引号, _unquoted_meta 放行。"""
        import shlex
        import subprocess
        from unittest import mock

        cfg = self._engine_config()
        for meta in "&|^<>":
            path = f"src/a{meta}b c.py"
            with mock.patch.object(_pipeline.os, "name", "nt"):
                want = subprocess.list2cmdline([path])
                self.assertEqual(want, f'"{path}"', f"list2cmdline 应已加一层引号: {meta}")
                for fn in (_pipeline._quote, cfg._quote):
                    got = fn(path)
                    self.assertEqual(got, want, f"nt {meta}")
                    self.assertEqual(got.count('"'), 2, f"nt 仅一层引号: {got}")
                self.assertIsNone(_pipeline._unquoted_meta(_pipeline._quote(path)))
            with mock.patch.object(_pipeline.os, "name", "posix"):
                want = shlex.quote(path)
                self.assertEqual(want, f"'{path}'", f"shlex.quote 应加一层单引号: {meta}")
                for fn in (_pipeline._quote, cfg._quote):
                    got = fn(path)
                    self.assertEqual(got, want, f"posix {meta}")
                    self.assertEqual(got.count("'"), 2, f"posix 仅一层引号: {got}")
                self.assertIsNone(_pipeline._unquoted_meta(_pipeline._quote(path)))

    def test_unquoted_meta_stops_posix_dollar_backtick_and_wrapped_single_quote(self) -> None:
        """F3 红绿: POSIX 双引号内 $ / 反引号仍会命令替换; shlex.quote 串被双引号包围污染 argv, 均 STOP。"""
        from unittest import mock

        with mock.patch.object(_pipeline.os, "name", "posix"):
            self.assertEqual(_pipeline._unquoted_meta('python -c "echo $HOME"'), "$")
            self.assertEqual(_pipeline._unquoted_meta('python -c "echo `id`"'), "`")
            self.assertIsNone(_pipeline._unquoted_meta("python -c 'echo $HOME `id`'"))
            quoted = _pipeline._quote("src/a&b c.py")
            self.assertEqual(quoted, "'src/a&b c.py'")
            self.assertIsNone(_pipeline._unquoted_meta(quoted))
            for tpl in ('python p.py "<changed:*.py>"', 'python p.py --files "<changed:*.py>"'):
                with self.assertRaises(_pipeline.ExpandError):
                    _pipeline.expand_run(tpl, ctx(self.root, ["src/a&b c.py"]))
            cmds, skip = _pipeline.expand_run("python p.py <changed:*.py>", ctx(self.root, ["src/a&b c.py"]))
            self.assertIsNone(skip)
            self.assertEqual(cmds, ["python p.py 'src/a&b c.py'"])
        with mock.patch.object(_pipeline.os, "name", "nt"):
            self.assertIsNone(_pipeline._unquoted_meta('python p.py "src/a&b c.py"'))

    def test_space_and_meta_argv_arrives_verbatim(self) -> None:
        """F7 红绿: 空格+&|^<> 经 expand_run / task_commands 拼出的命令仅一层引号且 argv 原样到达。"""
        cfg = self._engine_config()
        probe = self.root / "argv_probe.py"
        probe.write_text(
            "import json, sys\n"
            "from pathlib import Path\n"
            "Path(sys.argv[1]).write_text(json.dumps(sys.argv[2:]), encoding='utf-8')\n",
            encoding="utf-8",
        )
        marker = self.root / "argv.json"
        one = _pipeline._quote(str(probe))
        out_arg = _pipeline._quote(str(marker))
        task = cfg.Task(id="probe", pack_path="probe", run=[f"<python> {one} {out_arg} <args>"])
        for meta in "&|^<>":
            path = f"src/a{meta}b c.py"
            cmds, skip = _pipeline.expand_run(
                f"<python> {one} {out_arg} <changed:*.py>", ctx(self.root, [path])
            )
            self.assertIsNone(skip)
            engine_cmds = cfg.task_commands(task, self.root, [path])
            self.assertEqual(len(engine_cmds), 1)
            for cmd in (cmds[0], engine_cmds[0]):
                self.assertNotIn(f'""{path}""', cmd, cmd)
                self.assertNotIn(f"''{path}''", cmd, cmd)
                marker.unlink(missing_ok=True)
                proc = subprocess.run(cmd, cwd=self.root, shell=True, capture_output=True, text=True)
                self.assertEqual(proc.returncode, 0, f"{cmd}: {proc.stderr}")
                self.assertEqual(json.loads(marker.read_text(encoding="utf-8")), [path], cmd)
        marker.unlink(missing_ok=True)

    def test_expansion_stops_on_unquoted_shell_metachars(self) -> None:
        """F-15 红绿: `& | ^` 正确引用后传递, `% ! "` 拒收, 未引用元字符即 STOP。"""
        from unittest import mock

        for meta in ('&', '|', '^'):
            good = f"src/a{meta}b.py"
            with mock.patch.object(_pipeline.os, "name", "nt"):
                cmds, skip = _pipeline.expand_run("<python> <changed:*.py> --check", ctx(self.root, [good]))
                self.assertIsNone(skip)
                self.assertIn(f'"{good}"', cmds[0])
            with mock.patch.object(_pipeline.os, "name", "posix"):
                cmds, skip = _pipeline.expand_run("<python> <changed:*.py> --check", ctx(self.root, [good]))
                self.assertIsNone(skip)
                self.assertIn(f"'{good}'", cmds[0])
        for meta, host in (('%', 'nt'), ('%', 'posix'),
                           ('!', 'nt'), ('!', 'posix'), ('"', 'nt'), ('"', 'posix')):
            bad = f"src/a{meta}b.py"
            with mock.patch.object(_pipeline.os, "name", host):
                with self.assertRaises(_pipeline.ExpandError) as raised:
                    _pipeline.expand_run("<python> <changed:*.py> --check", ctx(self.root, [bad]))
                self.assertIn("元字符", str(raised.exception))
        # 模板里裸写的 shell 连接符同样 STOP(不被 <changed:> 引入也会被守卫拦下)
        for host in ("nt", "posix"):
            with mock.patch.object(_pipeline.os, "name", host):
                with self.assertRaises(_pipeline.ExpandError):
                    _pipeline.expand_run("<python> -c ok && echo pwned", ctx(self.root, []))

    def test_f16_windows_double_quoted_percent_bang_stop(self) -> None:
        """F16 红绿: Windows 双引号内 % / ! 仍会被环境变量 / 延迟展开解释, 闸门与引擎同口径 STOP。"""
        from unittest import mock

        cfg = self._engine_config()
        for ch in ("%", "!"):
            cmd = f'python p.py "a{ch}VAR{ch}b"'
            with mock.patch.object(_pipeline.os, "name", "nt"):
                self.assertEqual(_pipeline._unquoted_meta(cmd), ch)
                with self.assertRaises(cfg.ConfigError):
                    cfg.check_command(cmd)
                with self.assertRaises(_pipeline.ExpandError):
                    _pipeline.expand_run(cmd, ctx(self.root, []))
        with mock.patch.object(_pipeline.os, "name", "nt"):
            self.assertIsNone(_pipeline._unquoted_meta('python p.py "a&b c.py"'))
            self.assertEqual(cfg.check_command('python p.py "a&b c.py"'), 'python p.py "a&b c.py"')

    def test_f17_session_token_red_line_is_glob(self) -> None:
        """F17 红绿: session.token 红线带通配, 覆盖备份与副本形态(不只精确命中裸路径)。"""
        toml = Path(__file__).resolve().parents[1] / ".my-commit-flow.toml"
        red = tomllib.loads(toml.read_text(encoding="utf-8"))["red_lines"]
        self.assertIn("*session.token*", red)
        paths = [
            ".commands/host/session.token",
            ".commands/host/session.token.bak",
            "copy/.commands/host/session.token",
            "src/notes.md",
        ]
        self.assertEqual(_pipeline.hit(paths, red), paths[:3])

    def test_f18_posix_shlex_three_part_escape_passes(self) -> None:
        """F18 红绿: POSIX 识别 shlex.quote 三段式转义并放行合法路径; 仅模板外层双引号包住 quoted 串才 STOP。"""
        import shlex
        from unittest import mock

        cfg = self._engine_config()
        tricky = "a'b c.py"
        quoted = shlex.quote(tricky)
        self.assertEqual(quoted, "'a'\"'\"'b c.py'")
        with mock.patch.object(_pipeline.os, "name", "posix"):
            self.assertIsNone(_pipeline._unquoted_meta(f"python p.py {quoted}"))
            self.assertEqual(cfg.check_command(f"python p.py {quoted}"), f"python p.py {quoted}")
            cmds, skip = _pipeline.expand_run("<python> <changed:*.py>", ctx(self.root, [tricky]))
            self.assertIsNone(skip)
            self.assertEqual(cmds, [f"{_pipeline._quote_python()} {quoted}"])
            wrapped = f'python p.py "{quoted}"'
            self.assertEqual(_pipeline._unquoted_meta(wrapped), "'")
            with self.assertRaises(cfg.ConfigError):
                cfg.check_command(wrapped)
            with self.assertRaises(_pipeline.ExpandError):
                _pipeline.expand_run('python p.py "<changed:*.py>"', ctx(self.root, [tricky]))

    def test_f24_root_and_skill_dir_special_chars_red_green(self) -> None:
        """F24 红绿: <root> / <skill-dir:> 含空格与 &|^ 时单层引用放行, 含 % 即 ExpandError。"""
        import shlex
        import subprocess
        from pathlib import PurePosixPath
        from unittest import mock

        # Windows 文件系统禁 `|` / `<` / `>`, 真实目录用空格 + & + ^, 其余元字符用合成路径验
        weird = self.root / "my root&^one"
        skill = weird / ".agents" / "skills" / "memory-bank"
        skill.mkdir(parents=True)
        samples = (
            ("python <root>/scripts/x.py", str(weird), "x.py"),
            ("python <skill-dir:memory-bank>/scripts/gen.py", str(skill), "gen.py"),
        )
        for host, quote_fn in (("nt", lambda s: subprocess.list2cmdline([s])), ("posix", shlex.quote)):
            with mock.patch.object(_pipeline.os, "name", host):
                for tpl, path, script in samples:
                    cmds, skip = _pipeline.expand_run(tpl, ctx(weird, []))
                    self.assertIsNone(skip)
                    self.assertEqual(cmds, [f"python {quote_fn(path)}/scripts/{script}"])
                    self.assertIsNone(_pipeline._unquoted_meta(cmds[0]))
        synth = "/tmp/my root&|^one"
        synth_path = PurePosixPath(synth)
        for host, quote_fn in (("nt", lambda s: subprocess.list2cmdline([s])), ("posix", shlex.quote)):
            with mock.patch.object(_pipeline.os, "name", host), \
                 mock.patch.object(_pipeline, "find_skill_dir", lambda name, root: synth_path):
                for tpl, script in (("python <root>/scripts/x.py", "x.py"),
                                    ("python <skill-dir:memory-bank>/scripts/gen.py", "gen.py")):
                    cmds, skip = _pipeline.expand_run(tpl, ctx(synth_path, []))
                    self.assertIsNone(skip)
                    self.assertEqual(cmds, [f"python {quote_fn(synth)}/scripts/{script}"])
                    self.assertIsNone(_pipeline._unquoted_meta(cmds[0]))
        bad = self.root / "my root%one"
        (bad / ".agents" / "skills" / "memory-bank").mkdir(parents=True)
        for host in ("nt", "posix"):
            with mock.patch.object(_pipeline.os, "name", host):
                for tpl, _path, _script in samples:
                    with self.assertRaises(_pipeline.ExpandError):
                        _pipeline.expand_run(tpl, ctx(bad, []))

    def test_changed_extra_only_feeds_changed_placeholder(self) -> None:
        """复跑扩面(计划 26-11-09-0559 §04 S4-1)只喂 `<changed:>`: 远端合入的文件不产生本地 diff,
        纯增量闸门扫不到它们。`<each:>` 不读扩面(冒烟只对本地改过的脚本有意义), 重复项去重。"""
        merged = {
            "root": self.root,
            "changed": ["x.py"],
            "changed_extra": ["memory-bank/a.md", "memory-bank/b.md"],
            "each_limit": 99,
        }
        cmds, skip = _pipeline.expand_run("python p.py --files <changed:memory-bank/**>", merged)
        self.assertIsNone(skip)
        self.assertEqual(cmds, ["python p.py --files memory-bank/a.md memory-bank/b.md"])
        cmds, skip = _pipeline.expand_run("<python> <each:memory-bank/**> --help", merged)
        self.assertEqual(cmds, [])  # 扩面不进 <each:>
        self.assertIn("无匹配文件", skip or "")
        # 与基础清单相交时只出现一次(远端改了本批同一文件)
        dedupe = dict(merged, changed=["memory-bank/a.md"], changed_extra=["memory-bank/a.md", "memory-bank/b.md"])
        cmds, _ = _pipeline.expand_run("python p.py --files <changed:memory-bank/**>", dedupe)
        self.assertEqual(cmds, ["python p.py --files memory-bank/a.md memory-bank/b.md"])

    def test_changed_expansion_shards_over_length_budget(self) -> None:
        """S4-2: `<changed:>` 展开后是一条命令行 —— 超预算必须分片, 且一段都不能丢(计划 §02 洞 2)。"""
        files = [f"memory-bank/plans/26-11-09-0559-{'x' * 40}-{i:03d}.html" for i in range(150)]
        cmds, skip = _pipeline.expand_run(
            "<python> <skill-dir:memory-bank>/scripts/timekit.py --check --files <changed:memory-bank/**>",
            ctx(self.root, files),
        )
        self.assertIsNone(skip)
        self.assertGreater(len(cmds), 1, "150 条约 77 字符的路径必须分片, 否则 cmd.exe 会截断")
        self.assertTrue(all(len(c) <= _pipeline.CMD_LINE_LIMIT for c in cmds), [len(c) for c in cmds])
        delivered = [f for c in cmds for f in c.split(" --files ", 1)[1].split(" ")]
        self.assertEqual(sorted(delivered), sorted(files))  # 内容逐字不变: 只切分, 不丢不改
        self.assertEqual(len(delivered), len(set(delivered)))

    def test_over_limit_single_arg_is_expand_error(self) -> None:
        """分片后仍超上限 = 单条命令本身装不下 → ExpandError(STOP), 绝不交给 shell 被静默截断。"""
        huge = "memory-bank/" + "x" * 9000 + ".md"
        with self.assertRaises(_pipeline.ExpandError) as raised:
            _pipeline.expand_run("python p.py --files <changed:memory-bank/**>", ctx(self.root, [huge]))
        self.assertIn("超过单条上限", str(raised.exception))

    def test_no_shard_keeps_single_command_and_stops_when_over_limit(self) -> None:
        """聚合语义闸门显式 `shard = false`: `<changed:>` 不分片 —— 装得下就一条,
        装不下就 STOP(而不是拆成多片、让每片都看不到完整集合)。"""
        files = [f".commands/pkg{i}/scripts/{'x' * 50}-{i:03d}.py" for i in range(150)]
        with self.assertRaises(_pipeline.ExpandError) as raised:
            _pipeline.expand_run(
                "python p.py run test.commands -- <changed:.commands/**>",
                ctx(self.root, files),
                allow_shard=False,
            )
        self.assertIn("shard = false", str(raised.exception))
        # 装得下时仍是一条完整命令(不是被 "优化" 成多片)
        small = files[:3]
        cmds, _ = _pipeline.expand_run(
            "python p.py run test.commands -- <changed:.commands/**>",
            ctx(self.root, small),
            allow_shard=False,
        )
        self.assertEqual(len(cmds), 1)
        self.assertTrue(all(f in cmds[0] for f in small))


class RunGatesTest(unittest.TestCase):
    """v3 契约: 闸门全过**静默**(没有 PASS 行), 失败才说话; 展开期跳过(零匹配等)同样静默
    —— 沉默即成功契约覆盖跳过(2026-11-29 用户裁决, 反转 26-11-17-2339 可见提示)。"""
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)

    def tearDown(self) -> None:
        _cleanup_temp(self.tmp)  # test_timeout_is_failure 杀进程后句柄释放延迟, 退避清理

    def _gate(self, cmd: str, auto: bool = True, timeout: int = 60, note: str = "测试闸门") -> dict:
        return {"match": [""], "run": [cmd], "auto": auto, "timeout": timeout, "note": note}

    def test_passing_gate_is_silent(self) -> None:
        failures, manual, ran = _pipeline.run_gates([self._gate(f'"{PY}" -c "pass"')], ctx(self.root, []))
        self.assertEqual(failures, [])
        self.assertEqual(manual, [])
        self.assertEqual(ran, 1)

    def test_failing_gate_reports_note_rc_tail(self) -> None:
        failures, _, ran = _pipeline.run_gates(
            [self._gate(f'"{PY}" -c "import sys; print(\'boom\'); sys.exit(3)"')], ctx(self.root, [])
        )
        self.assertEqual(len(failures), 1)
        note, cmd, rc, secs, tail = failures[0]
        self.assertEqual((note, rc), ("测试闸门", 3))
        self.assertIn("boom", tail)  # 失败输出要留末 20 行供定位
        self.assertGreater(secs, 0)
        self.assertEqual(ran, 1)

    def test_timeout_is_failure(self) -> None:
        failures, _, _ = _pipeline.run_gates(
            [self._gate(f'"{PY}" -c "import time; time.sleep(5)"', timeout=1)], ctx(self.root, [])
        )
        self.assertEqual(len(failures), 1)
        self.assertEqual(failures[0][2], -1)
        # rc=-1 的看门狗有两条合法文案: communicate 到点 = "超时", 线程卡在管道/系统调用 = "卡死";
        # 高负载下后者也会出现(2026-12-22 ship.commit 合流复跑实测), 两者都属超时失败。
        self.assertTrue(
            "超时" in failures[0][4] or "卡死" in failures[0][4],
            f"看门狗失败文案须带超时语义: {failures[0][4]}",
        )

    def test_manual_gate_is_not_executed(self) -> None:
        cmd = f'"{PY}" -c "import sys; sys.exit(3)"'
        failures, manual, ran = _pipeline.run_gates([self._gate(cmd, auto=False)], ctx(self.root, []))
        self.assertEqual((failures, ran), ([], 0))
        self.assertEqual(manual, [cmd])

    def test_expand_failure_of_auto_gate_is_failure(self) -> None:
        failures, manual, _ = _pipeline.run_gates([self._gate("python <nope:x>")], ctx(self.root, []))
        self.assertEqual(len(failures), 1)
        self.assertEqual(failures[0][2], -2)  # 展开失败: 不是 git 的码, 但必须停
        self.assertEqual(manual, [])  # 不降级成打印

    def test_no_match_skip_is_silent(self) -> None:
        # 展开期跳过是设计行为(rc / 跳过语义不动), 且静默 —— 沉默即成功契约覆盖跳过
        # (2026-11-29 用户裁决, 反转 26-11-17-2339 的可见提示)。
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            gate = {"match": [""], "run": ["<python> <each:src/**/*.py> --help"], "auto": True, "note": "t"}
            failures, _, ran = _pipeline.run_gates([gate], ctx(self.root, ["docs/a.md"]))
        self.assertEqual((failures, ran), ([], 0))  # 跳过语义不变: 不算失败, 也不计 ran
        self.assertEqual(buf.getvalue(), "")  # 静默: 不打提示行

    def test_changed_no_match_skip_is_silent(self) -> None:
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            gate = {"match": [""], "run": ["python p.py --files <changed:docs/**>"], "auto": True, "note": "g2"}
            failures, _, ran = _pipeline.run_gates([gate], ctx(self.root, ["src/a.py"]))
        self.assertEqual((failures, ran), ([], 0))
        self.assertEqual(buf.getvalue(), "")

    def test_gates_for_empty_match_hits_everything(self) -> None:
        gates = [{"match": [""], "run": ["x"], "auto": True}]
        self.assertEqual(len(_pipeline.gates_for(["src/a.py"], gates)), 1)
        self.assertEqual(_pipeline.gates_for(["src/a.py"], [{"match": ["docs/"], "run": ["x"]}]), [])

    def test_parallel_failure_order_is_config_order(self) -> None:
        # 方案 B 并发执行不改变失败行语义: 全量收集、按提交序(=配置序)排列 —— 调用方取 failures[0]
        cmd1 = PY + ' -c "import sys; print(\'a-boom\'); sys.exit(1)"'
        cmd2 = PY + ' -c "import sys; print(\'b-boom\'); sys.exit(2)"'
        gates = [self._gate(cmd1, note="g1"), self._gate(cmd2, note="g2")]
        failures, _, ran = _pipeline.run_gates(gates, ctx(self.root, []))
        self.assertEqual([f[0] for f in failures], ["g1", "g2"])
        self.assertEqual([f[2] for f in failures], [1, 2])
        self.assertEqual(ran, 2)

    def test_expand_failure_precedes_exec_failures(self) -> None:
        # 展开阶段先串行走完(配置序), 执行阶段才并发 —— 展开失败(rc=-2)恒排在执行失败之前
        gates = [
            self._gate(PY + ' -c "import sys; sys.exit(3)"', note="g-exec"),
            self._gate("python <nope:x>", note="g-expand")
        ]
        failures, manual, _ = _pipeline.run_gates(gates, ctx(self.root, []))
        self.assertEqual(failures[0][0], "g-expand")
        self.assertEqual(failures[0][2], -2)
        self.assertEqual(len(failures), 2)

    def test_ran_counts_all_executed(self) -> None:
        gates = [self._gate(PY + ' -c "pass"', note=f"g{i}") for i in range(5)]
        _, _, ran = _pipeline.run_gates(gates, ctx(self.root, []))
        self.assertEqual(ran, 5)

    def test_changed_shards_execute_without_truncation(self) -> None:
        """S4-2 执行面: 分片的每条子命令都真的跑到了, 参数一个不少(不是只测展开字符串)。"""
        probe = self.root / "probe.py"
        # 分片是并发 job; 多进程写文件时不保证「创建即可读全」: 主进程在 run_gates 返回后
        # 立即 glob, 高负载下首字节被吃(atch/f028 vs batch/f000)。每片先写临时文件再
        # os.replace 原子落定, 主进程另外等到 ran 个落定文件齐了才聚合 —— 测的是「参数
        # 一个不少」, 不被文件系统的可见时序误伤; 断言强度不变。
        probe.write_text(
            "import os, sys\n"
            "final = f'out-{os.getpid()}.txt'\n"
            "tmp = final + '.tmp'\n"
            "with open(tmp, 'w', encoding='utf-8') as fh:\n"
            "    fh.write(' '.join(sys.argv[1:]) + '\\n')\n"
            "os.replace(tmp, final)\n",
            encoding="utf-8",
        )
        files = [f"batch/f{i:03d}-{'y' * 60}.md" for i in range(120)]
        gate = self._gate(f'"{PY}" probe.py <changed:*.md>')
        failures, _, ran = _pipeline.run_gates([gate], {"root": self.root, "changed": files, "each_limit": 99})
        self.assertEqual(failures, [])
        self.assertGreater(ran, 1, "120 条约 72 字符的路径必须分片执行")
        # 子进程退出≠目录项已全部可见(Windows 句柄释放有延迟), 有界轮询等分片文件落齐;
        # 超时不静默放过 —— 下面的逐字比对照旧拦漏片/截断。
        deadline = time.monotonic() + 10.0
        while len(list(self.root.glob("out-*.txt"))) < ran and time.monotonic() < deadline:
            time.sleep(0.02)
        got: list[str] = []
        for shard_file in self.root.glob("out-*.txt"):
            got.extend(shard_file.read_text(encoding="utf-8").split())
        self.assertEqual(sorted(got), sorted(files))  # 全部到达, 无截断

    def test_over_limit_expand_failure_stops_gate(self) -> None:
        """S4-2: 长度守卫失败仍走「展开失败 = rc -2 STOP」, 不降级成打印/跳过。"""
        huge = "memory-bank/" + "x" * 9000 + ".md"
        failures, manual, ran = _pipeline.run_gates(
            [self._gate("python p.py --files <changed:memory-bank/**>")],
            {
                "root": self.root,
                "changed": [huge],
                "each_limit": 99
            },
        )
        self.assertEqual(len(failures), 1)
        self.assertEqual(failures[0][2], -2)
        self.assertIn("超过单条上限", failures[0][4])
        self.assertEqual((manual, ran), ([], 0))  # 不降级: 既不打印也不执行半截命令

    def test_aggregate_gate_not_sharded_stops_over_limit(self) -> None:
        """闸门级显式 `shard = false`: 100+ 文件也不拆片 —— 单条超限直接 rc=-2 STOP,
        一条都不执行(聚合语义在拆片时已失真, 跑半截比不跑更坏)。"""
        files = [f".commands/pkg{i:03d}/scripts/{'z' * 50}-{i:03d}.py" for i in range(150)]
        gate = self._gate("python p.py run test.commands -- <changed:.commands/**>")
        gate["shard"] = False
        failures, manual, ran = _pipeline.run_gates([gate], ctx(self.root, files))
        self.assertEqual(len(failures), 1)
        self.assertEqual(failures[0][2], -2)  # 展开失败
        self.assertIn("shard = false", failures[0][4])
        self.assertEqual((manual, ran), ([], 0))  # 没有执行任何分片

    def test_writes_gate_runs_serially_before_pool(self) -> None:
        """issue 26-12-21-0427: writes 闸门会改文件, 必须在池前串行跑完; 只读闸门等它结束才进池。
        复现原竞态: 格式化门 sleep 0.5s 后写标记, 测试门一启动就读标记 —— 若并发则读到空树 rc=1;
        池前串行后测试门必然读到已写好的标记 rc=0。"""
        marker = self.root / "fmt_done.txt"
        fmt = self._gate(
            f'"{PY}" -c "import time,pathlib; time.sleep(0.5); pathlib.Path(\'fmt_done.txt\').write_text(\'ok\')"',
            note="dev.fmt",
        )
        fmt["writes"] = True
        test = self._gate(
            f'"{PY}" -c "import pathlib,sys; sys.exit(0 if pathlib.Path(\'fmt_done.txt\').exists() else 1)"',
            note="test.full",
        )
        t0 = time.monotonic()
        failures, _, ran = _pipeline.run_gates([test, fmt], ctx(self.root, []))
        self.assertEqual(failures, [])  # 测试门读到格式化后的树
        self.assertEqual(ran, 2)
        self.assertEqual(marker.read_text(encoding="utf-8"), "ok")
        self.assertGreaterEqual(time.monotonic() - t0, 0.5)  # 确实等了串行段

    def test_writes_and_pool_failures_stay_in_config_order(self) -> None:
        """串行段与并发段失败都按配置提交序归位, failures[0] 语义不变。"""
        fmt = self._gate(PY + ' -c "import sys; sys.exit(3)"', note="g-fmt")
        fmt["writes"] = True
        test = self._gate(PY + ' -c "import sys; sys.exit(4)"', note="g-test")
        # 故意把 writes 门放在第二位 —— 失败排列仍须按配置序 [g-test, g-fmt]
        failures, _, ran = _pipeline.run_gates([test, fmt], ctx(self.root, []))
        self.assertEqual([f[0] for f in failures], ["g-test", "g-fmt"])
        self.assertEqual([f[2] for f in failures], [4, 3])
        self.assertEqual(ran, 2)

    def test_higher_weight_job_runs_before_lower_weight_blockers(self) -> None:
        """issue 26-12-21-0427 §03: weight 高的长作业先入池占住首波 worker, 不被短检查堵在队头。
        4 条低权重占位门占满 GATE_WORKERS=4 个 worker 等 flag 文件; 高权重门排在配置末位、
        一启动就写 flag。若按配置序入池, 4 条占位门占满池且拿不到 flag 全部超时失败;
        按 weight 降序入池则高权重门先跑写 flag, 占位门随即全绿。"""
        flag = self.root / "heavy_started.txt"
        write_flag = (
            f'"{PY}" -c "import pathlib; '
            f"pathlib.Path('heavy_started.txt').write_text('ok')\""
        )
        wait_flag = (
            f'"{PY}" -c "import time,pathlib,sys; '
            "p=pathlib.Path('heavy_started.txt'); "
            "[time.sleep(0.02) for _ in range(200) if not p.exists()]; "
            "sys.exit(0 if p.exists() else 1)\""
        )
        blockers = [self._gate(wait_flag, note=f"light-{i}", timeout=10) for i in range(4)]
        heavy = self._gate(write_flag, note="heavy", timeout=10)
        heavy["weight"] = 10
        # 高权重门放配置末位 —— 只有 weight 排序能让它抢在 4 条占位门之前入池
        failures, _, ran = _pipeline.run_gates(blockers + [heavy], ctx(self.root, []))
        self.assertEqual(failures, [])
        self.assertEqual(ran, 5)
        self.assertEqual(flag.read_text(encoding="utf-8"), "ok")

    def test_weight_ordering_keeps_failures_in_config_order(self) -> None:
        """weight 只改入池先后, 失败归位仍按配置序 —— failures[0] 语义不变。"""
        low = self._gate(PY + ' -c "import sys; sys.exit(3)"', note="g-low")
        low["weight"] = 0
        high = self._gate(PY + ' -c "import sys; sys.exit(4)"', note="g-high")
        high["weight"] = 10
        # 高权重门放第二位 —— 先入池、先失败, 但 failures[0] 仍应是配置序第一位的 g-low
        failures, _, ran = _pipeline.run_gates([low, high], ctx(self.root, []))
        self.assertEqual([f[0] for f in failures], ["g-low", "g-high"])
        self.assertEqual([f[2] for f in failures], [3, 4])
        self.assertEqual(ran, 2)

    def test_timings_collector_records_every_command_in_config_order(self) -> None:
        """timings 收集器按配置序收全部执行命令(note/cmd/rc/耗时), 含不经引擎的直调脚本;
        不传时默认 None = 成功静默零开销, 与旧行为逐字一致(ship.gate --show-timing 的底座)。"""
        gates = [
            self._gate(f'"{PY}" -c "pass"', note="g-甲"),
            self._gate(f'"{PY}" -c "pass"', note="g-乙"),
        ]
        timings: list[tuple[str, str, int, float]] = []
        failures, _, ran = _pipeline.run_gates(gates, ctx(self.root, []), timings=timings)
        self.assertEqual((failures, ran), ([], 2))
        self.assertEqual([t[0] for t in timings], ["g-甲", "g-乙"])
        self.assertEqual([t[2] for t in timings], [0, 0])
        self.assertTrue(all(t[3] >= 0 for t in timings))
        self.assertTrue(all('"pass"' in t[1] for t in timings))

    def test_dirty_weight_does_not_crash_sort(self) -> None:
        """手塞的脏 gate(绕过 config_problems)带非 int/bool/负数 weight 时归一化为 0,
        不让排序键 -weight 抛 TypeError 崩掉整轮闸门。"""
        for bad in ("10", True, False, -1, 1.5, None):
            with self.subTest(bad=bad):
                gate = self._gate(f'"{PY}" -c "pass"', note="dirty")
                gate["weight"] = bad
                failures, _, ran = _pipeline.run_gates([gate], ctx(self.root, []))
                self.assertEqual((failures, ran), ([], 1))

    def _fake_capture(self, hold: float = 0.30, rc_for=None):
        """patch `_pipeline.run_capture` 的假执行体: 不真起 pytest, 只记并发 active/峰值、命令与 env。

        env 由被测 `run_gates` 直接传入, 用例据此核对 `AQ_TEST_LANE` 注入形态; hold 给 0.30s
        避开满载 Windows 线程启动延迟造成的并发假红。
        """
        lock = threading.Lock()
        state = {"active": 0, "peak": 0, "cmds": [], "pairs": []}

        def fake(real, **kwargs):
            env = kwargs.get("env")
            with lock:
                state["cmds"].append(real)
                state["pairs"].append((real, env))
                state["active"] += 1
                state["peak"] = max(state["peak"], state["active"])
            time.sleep(hold)
            with lock:
                state["active"] -= 1
            rc = rc_for(real) if rc_for else 0
            return subprocess.CompletedProcess(args=real, returncode=rc, stdout="", stderr="")

        return mock.patch.object(_pipeline, "run_capture", side_effect=fake), state

    def test_pytest_gates_run_in_parallel(self) -> None:
        """计划 26-12-29-0020 D10: pytest 闸门真并发, 不再有 _TEST_INSTANCE_LOCK 串行。"""
        self.assertFalse(hasattr(_pipeline, "_TEST_INSTANCE_LOCK"), "串行互斥锁须已删除")
        gates = [
            self._gate("python run.py run test.one -- tests/unit/fake_a.py", note="t-one-a"),
            self._gate("python C:/repo/scripts/run.py run test.full", note="t-full"),
            self._gate("python -m pytest tests/unit/fake_b.py -q", note="t-direct-pytest"),
            self._gate("pytest -o testpaths=tests", note="t-default-paths"),
        ]
        patcher, state = self._fake_capture()
        with patcher:
            failures, _, ran = _pipeline.run_gates(gates, ctx(self.root, []))
        self.assertEqual(failures, [])
        self.assertEqual(ran, 4)
        self.assertEqual(len(state["cmds"]), 4)
        self.assertEqual(state["active"], 0)
        self.assertGreaterEqual(state["peak"], 2, f"pytest 闸门须真并发, 实测峰值 {state['peak']}")
        self.assertEqual(
            [(env or {}).get(_pipeline.GATE_LANE_ENV) for _cmd, env in state["pairs"]],
            ["pytest.gate.1-0", None, "pytest.gate.3-0", "pytest.gate.4-0"],
        )

    def test_gate_lane_env_shape_stable_and_uses_full_config_order(self) -> None:
        """env 注入形态稳定(同配置重复跑同值), g=全量配置序 1-based, c=闸门内展开命令/分片 0-based。"""
        one_a_cmd = "python run.py run test.one -- tests/unit/fake_a.py"
        one_a = self._gate(one_a_cmd, note="one-a")
        shards = self._gate("python run.py run test.one -- <changed:tests/unit/*.py>", note="one-shards")
        full_gate = self._gate("python run.py run test.full", note="full")
        all_gates = [self._gate(f"python check_{i}.py", note=f"ro-{i}") for i in range(2)] + [
            one_a, shards, full_gate
        ]
        hits = [one_a, shards, full_gate]  # 命中序 1..3, 但全量配置序是 3..5
        files = [f"tests/unit/{'x' * 60}-{i:03d}.py" for i in range(120)]
        fake_ctx = dict(ctx(self.root, files), gates=all_gates)
        runs = []
        for _ in range(2):
            patcher, state = self._fake_capture(hold=0.02)
            with patcher:
                failures, _, _ran = _pipeline.run_gates(hits, fake_ctx)
            self.assertEqual(failures, [])
            runs.append(list(state["pairs"]))
        self.assertEqual(runs[0], runs[1], "同配置重复跑必须得到同一批 lane 值")
        envs = dict(runs[0])
        self.assertEqual(envs[one_a_cmd][_pipeline.GATE_LANE_ENV], "pytest.gate.3-0")
        self.assertIsNone(envs["python run.py run test.full"], "test.full 不注入")
        shard_cmds = [cmd for cmd in envs if cmd.startswith("python run.py run test.one -- tests/unit/xxx")]
        self.assertGreater(len(shard_cmds), 1, "120 条长路径必须分片, 才验得出 c 递增")
        self.assertEqual(
            [envs[cmd][_pipeline.GATE_LANE_ENV] for cmd in shard_cmds],
            [f"pytest.gate.4-{i}" for i in range(len(shard_cmds))],
        )
        for cmd, env in runs[0]:
            if env is not None:
                self.assertRegex(
                    env[_pipeline.GATE_LANE_ENV], r"^pytest\.gate\.[1-9]\d*-\d+$",
                    f"lane 名须稳定且不含 pid/时间/随机数: {cmd}",
                )

    def test_gate_lane_env_strips_inherited_bootstrap_temp_vars(self) -> None:
        """评审 r2 F18: 闸门注入 lane 时必须剥离继承的 TMPDIR/TEMP/TMP/COVERAGE_FILE,
        否则 _tmp_bootstrap 幂等口会把 gate pytest 吞回外层 lane(撞 rc=3 或覆盖外层 cov.*)。"""
        outer = self.root / "auto-qb-tests" / "pytest.full"
        outer.mkdir(parents=True, exist_ok=True)
        with mock.patch.dict(os.environ, {
            "TMPDIR": str(outer), "TEMP": str(outer), "TMP": str(outer),
            "COVERAGE_FILE": str(outer / "cov"),
        }):
            env = _pipeline._gate_lane_env(2, 1)
        self.assertEqual(env[_pipeline.GATE_LANE_ENV], "pytest.gate.2-1")
        for key in ("TMPDIR", "TEMP", "TMP", "COVERAGE_FILE"):
            self.assertNotIn(key, env, f"继承的 {key} 未剥离, gate pytest 会复用外层 lane")

    def test_full_pytest_gate_does_not_inject_lane(self) -> None:
        """未提供 ctx["gates"] 时回退 hits 序; test.full 作业不注入 gate lane, 仍走 pytest.full。"""
        one_cmd = "python run.py run test.one -- tests/unit/fake_a.py"
        full_cmd = "python run.py run test.full"
        gates = [self._gate(one_cmd, note="one"), self._gate(full_cmd, note="full")]
        patcher, state = self._fake_capture(hold=0.05)
        with patcher:
            failures, _, ran = _pipeline.run_gates(gates, ctx(self.root, []))
        self.assertEqual((failures, ran), ([], 2))
        envs = dict(state["pairs"])
        self.assertEqual(envs[one_cmd][_pipeline.GATE_LANE_ENV], "pytest.gate.1-0")
        self.assertIsNone(envs[full_cmd], "test.full 作业不注入 gate lane(仍走 pytest.full)")

    def test_ordinary_readonly_gates_still_run_in_parallel(self) -> None:
        """普通只读闸门仍可在 GATE_WORKERS=4 池内并发, 且不被注入 lane env。"""
        gates = [self._gate(f"python check_{i}.py", note=f"ro-{i}") for i in range(2)]
        patcher, state = self._fake_capture()
        with patcher:
            failures, _, ran = _pipeline.run_gates(gates, ctx(self.root, []))
        self.assertEqual(failures, [])
        self.assertEqual(ran, 2)
        self.assertGreaterEqual(state["peak"], 2, f"普通只读闸门须仍并发, 实测峰值 {state['peak']}")
        self.assertTrue(all(env is None for _cmd, env in state["pairs"]), "只读闸门不得注入 lane env")

    def test_mixed_gates_keep_config_order_and_ran(self) -> None:
        """混合场景(普通只读 + 非 full pytest + test.full): 失败仍按配置序归位, ran 计数不变,
        只有非 full pytest 作业拿到 gate lane。"""
        gates = [
            self._gate("python check_first.py", note="g-first"),
            self._gate("python run.py run test.one -- tests/unit/fake_a.py", note="g-one"),
            self._gate("python run.py run test.full", note="g-full"),
        ]
        gates[1]["weight"] = 10  # 故意让 pytest 闸门高权重先入池, 不改归位序
        rc_map = {"check_first.py": 1, "test.one": 3, "test.full": 2}
        patcher, state = self._fake_capture(
            rc_for=lambda cmd: next((rc for key, rc in rc_map.items() if key in cmd), 0)
        )
        with patcher:
            failures, _, ran = _pipeline.run_gates(gates, ctx(self.root, []))
        self.assertEqual([f[0] for f in failures], ["g-first", "g-one", "g-full"])
        self.assertEqual([f[2] for f in failures], [1, 3, 2])
        self.assertEqual(ran, 3)
        envs = dict(state["pairs"])
        self.assertIsNone(envs["python check_first.py"])
        self.assertEqual(envs["python run.py run test.one -- tests/unit/fake_a.py"][_pipeline.GATE_LANE_ENV],
                         "pytest.gate.2-0")
        self.assertIsNone(envs["python run.py run test.full"])

    def test_uses_test_instance_semantics(self) -> None:
        """只按命令语义识别占测试实例目录的闸门, 不写死测试文件名或项目路径。"""
        for cmd in (
            "python run.py run test.one -- tests/unit/whatever.py",
            'python "C:\\dir with space\\scripts\\run.py" run test.full',
            "python -m pytest tests/unit/whatever.py -q",
            "pytest tests/",
            "python -m pytest -o testpaths=tests",
            "pytest",
            # r1 F1: -k/-m 表达式多词, 尾词不得被当成显式收集路径
            'python -m pytest -k "not slow" -q',
            "python -m pytest -m not slow --no-cov",
            # r1 F2: -o / --override-ini 的逗号列表、等号与引号写法
            "python -m pytest -o testpaths=tests,unit",
            'python -m pytest --override-ini=testpaths="tests"',
            "python -m pytest -o addopts=-q",
            # r2 F5/F6/F9: 启动器前缀、带值选项、`.` 显式路径均按默认收集保守加锁
            "uv run pytest -q",
            "python -m pytest -W ignore",
            "pytest --capture no",
            "pytest .",
        ):
            with self.subTest(yes=cmd):
                self.assertTrue(_pipeline._uses_test_instance(cmd), cmd)
        for cmd in (
            "python run.py run test.commands -- .commands/test/scripts/test_engine.py",
            "python -m pytest .commands -q --no-cov",
            "python -m pytest --version",
            "python -m pytest tests_extra/whatever.py",
            "python scripts/check_links.py",
            # r1 F3: pytest 作为参数值出现, 不是 pytest 入口
            "python check_docs.py --tool pytest",
            # r1 F2: 显式 testpaths 覆盖离开 tests/
            "python -m pytest -o testpaths=.commands",
        ):
            with self.subTest(no=cmd):
                self.assertFalse(_pipeline._uses_test_instance(cmd), cmd)

    def test_uses_test_instance_covers_real_config_gates(self) -> None:
        """r2 F10: 真实 `.my-commit-flow.toml` 中所有 test.one/test.full auto 闸门展开后
        都必须被 `_uses_test_instance` 判为真 —— 配置改名(如 test.one→test.unit)时此阵先红,
        不让互斥随配置漂移静默失效。"""
        # 显式指定配置: test.one 由 .commands/test 包发起, 环境里的 COMMAND_FLOW_PACK_DIR
        # 会指向该包而不是 my-commit-flow, 不显式给路径会误读配置。
        cfg_path = _pipeline.find_root() / ".commands" / "my-commit-flow" / ".my-commit-flow.toml"
        cfg, _src = _pipeline.load_config(explicit=str(cfg_path))
        real_ctx = {"root": _pipeline.find_root(), "changed": [], "each_limit": 99}
        seen = 0
        for gate in cfg["gates"]:
            if not gate.get("auto", False):
                continue
            for cmd in gate.get("run", []):
                cmds, _skip = _pipeline.expand_run(cmd, real_ctx)
                for real in cmds:
                    if "run test.one" in real or "run test.full" in real:
                        seen += 1
                        self.assertTrue(_pipeline._uses_test_instance(real), real)
        self.assertGreater(seen, 0, "真实配置里找不到 test.one/test.full 闸门, 判定与配置已脱钩")


class GateScopingConfigTest(unittest.TestCase):
    """闸门配置的**按改动收窄形态**(计划 memory-bank/plans/26-11-01-0434, 2026-11-01 落地)。

    drift / caps / test.commands 三条闸门各自一拆多 run, 靠 `<changed:GLOB>` 无匹配即整条静默跳过
    实现收窄 —— run 清单的 glob 形态被改坏(拼错 / 删条)时收窄变**漏检**, 这里逐字钉死;
    脚本侧的 --files/--full 参数与配置引用两侧同钉(引用在、实现不在 = 展开即炸, 反之 = 漏检)。
    """

    CONFIG = Path(__file__).resolve().parent.parent / ".my-commit-flow.toml"
    ROOT = Path(__file__).resolve().parents[3]

    def setUp(self) -> None:
        self.text = self.CONFIG.read_text(encoding="utf-8")

    def test_drift_gate_scoped_runs(self) -> None:
        for frag in (
            '"<python> <skill-dir:commands>/scripts/run.py run commands.drift -- --files <changed:*.md>"',
            '"<python> <skill-dir:commands>/scripts/run.py run commands.drift -- --full <changed:.commands/**/config.toml|.agents/skills/*/commands.toml>"',
            '"<python> <skill-dir:commands>/scripts/run.py run commands.drift -- --full <changed:.agents/skills/commands/scripts/*.py>"',
            '"<python> <skill-dir:commands>/scripts/run.py run dev.fmt -- <changed:.agents/skills/**/*.py>"',
        ):
            self.assertIn(frag, self.text, f"drift 闸门缺 run 行: {frag}")

    def test_caps_gate_scoped_runs(self) -> None:
        for frag in (
            '"<python> <skill-dir:commands>/scripts/run.py run kb.caps -- --files <changed:AGENTS.md>"',
            '"<python> <skill-dir:commands>/scripts/run.py run kb.caps -- --files <changed:.agents/skills/**>"',
            '"<python> <skill-dir:commands>/scripts/run.py run kb.caps -- --files <changed:memory-bank/**>"',
        ):
            self.assertIn(frag, self.text, f"caps 闸门缺 run 行: {frag}")

    def test_pkg_gate_scoped_runs(self) -> None:
        # 计划 26-12-22-0428 r1 修复: 两条 run 合并为单条, 用单占位符 OR 覆盖包与引擎两棵子树
        # (双占位符 fail-open, <changed:**> 放大注入面与命令行长度; OR 两者都避开)
        frag = (
            '"<python> <skill-dir:commands>/scripts/run.py run test.commands -- '
            '<changed:.commands/**|.agents/skills/*/*>"'
        )
        self.assertIn(frag, self.text, f"test.commands 闸门缺 run 行: {frag}")

    def test_pkg_gate_is_declared_no_shard(self) -> None:
        """聚合语义闸门必须**显式**声明 shard = false —— 否则 100+ 改动文件时会被拆成多片,
        每片只看到局部改动集合, 「引擎 + 全部包合并分发」静默失效。"""
        gates = tomllib.loads(self.text)["gates"]
        pkg = [g for g in gates if any("test.commands" in r for r in g.get("run", []))]
        self.assertEqual(len(pkg), 1, "test.commands 闸门应只有一条")
        self.assertIs(pkg[0].get("shard"), False)

    def test_scoped_modes_exist_in_scripts(self) -> None:
        # 只钉旗标名本身, 不钉 argparse 写法 —— yapf 会把多行 add_argument 重排(实测 2026-11-01);
        # 强形态(逐字 run 行)由上面三条守住, 这里只保证"配置引用的模式脚本侧真的存在"。
        drift = (self.ROOT / ".agents" / "skills" / "commands" / "scripts" / "check_command_drift.py").read_text(encoding="utf-8")
        self.assertIn('"--files"', drift)
        self.assertIn('"--full"', drift)

    def test_caps_gate_scoped_mode_exists_in_scripts(self) -> None:
        """caps 的 --files 旗标由 memory-bank 脚本侧提供(单拷环境无该包时显式 skip)。"""
        if not (self.ROOT / ".agents" / "skills" / "memory-bank").is_dir():
            self.skipTest("单拷环境不含 memory-bank 包; caps 脚本旗标契约需项目层脚本, 本仓全量仍真实执行")
        caps_script = self.ROOT / ".agents" / "skills" / "memory-bank" / "scripts" / "check_context_caps.py"
        self.assertTrue(caps_script.is_file(), "memory-bank 的 check_context_caps.py 不在盘上")
        caps = caps_script.read_text(encoding="utf-8")
        self.assertIn('"--files"', caps)

    def test_gtm_cpp_check_gate_contract(self) -> None:
        """F1/F14: 入库二进制核对闸门契约在 my-commit-flow 包内恒验:
        闸门被删 / auto 关掉 / 去掉 --static-only / run.py 指向改写都必须红, 不随项目层 skip。"""
        gates = tomllib.loads(self.text)["gates"]
        found = [g for g in gates if any("gtm-cpp.check" in r for r in g.get("run", []))]
        self.assertEqual(len(found), 1, "gtm-cpp.check 提交闸门应恰有一条")
        gate = found[0]
        self.assertIs(gate.get("auto"), True, "入库二进制核对闸门必须自动执行")
        run = gate["run"][0]
        self.assertIn("<skill-dir:commands>/scripts/run.py run gtm-cpp.check", run)
        self.assertIn("--static-only", run, "提交闸门不得执行仓库入库 exe")

    def test_gtm_cpp_check_gate_covers_fingerprint_inputs_and_static_only(self) -> None:
        """F1/F14: 入库二进制核对闸门与 gtm-cpp 命令单点、build_info.INCLUDE 同钉 ——
        指纹清单扩大或任务改名都必须红, 不能静默漏检入库 exe。"""
        pkg_dir = self.ROOT / ".commands" / "gtm-cpp"
        if not pkg_dir.is_dir():
            self.skipTest("单拷环境不含 gtm-cpp 包; 项目层来电核对契约需真脚本, 本仓全量仍真实执行")
        pkg_cfg_path = pkg_dir / "config.toml"
        build_info_path = self.ROOT / "tools" / "global-traffic-monitor-cpp" / "scripts" / "build_info.py"
        self.assertTrue(pkg_cfg_path.is_file(), "gtm-cpp/config.toml 不在盘上")
        self.assertTrue(build_info_path.is_file(), "tools/global-traffic-monitor-cpp/scripts/build_info.py 不在盘上")
        gates = tomllib.loads(self.text)["gates"]
        found = [g for g in gates if any("gtm-cpp.check" in r for r in g.get("run", []))]
        self.assertEqual(len(found), 1, "gtm-cpp.check 提交闸门应恰有一条")
        gate = found[0]
        self.assertIs(gate.get("auto"), True, "入库二进制核对闸门必须自动执行")

        pkg_cfg = tomllib.loads(pkg_cfg_path.read_text(encoding="utf-8"))
        self.assertIn("gtm-cpp.check", pkg_cfg["tasks"], "run 指向的任务必须在 gtm-cpp 配置里已声明")
        run = gate["run"][0]
        self.assertIn("<skill-dir:commands>/scripts/run.py run gtm-cpp.check", run)
        self.assertIn("--static-only", run, "提交闸门不得执行仓库入库 exe")

        # 指纹输入清单取权威定义 build_info.INCLUDE, 不抄常量; 用真实 hit 语义逐项验覆盖率
        spec = importlib.util.spec_from_file_location(
            "_gtm_build_info",
            build_info_path,
        )
        assert spec is not None and spec.loader is not None
        build_info = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(build_info)
        prefix = "tools/global-traffic-monitor-cpp/"
        for inc in build_info.INCLUDE:
            probe = prefix + (inc[:-3] + "/a/b.cpp" if inc.endswith("/**") else inc)
            self.assertEqual(_pipeline.hit([probe], gate["match"]), [probe], f"闸门 match 漏了指纹输入 {inc}")


class GitRetryTest(unittest.TestCase):
    """git 命令的**单次超时 + 有界重试**(2026-10-06 用户口径: Gitee 间歇性卡住 → 提交常被拆成
    「未推送 + 手工补推」)。判据单点在 `_pipeline._retryable`, 机制在 `run_git`。

    run_capture 用替身: 真起进程测不出「重试了几次」, 也没必要为一条用例真等 20s 超时。
    退避改成 0 —— 否则每条用例白等三个 1s。
    """
    def setUp(self) -> None:
        self.calls: list[list[str]] = []
        self.timeouts: list[float] = []
        self.script: list[tuple[int, str]] = []  # 第 N 次调用的 (rc, stderr); 用尽后沿用最后一个
        orig_capture, orig_backoff = _pipeline.run_capture, _pipeline.GIT_RETRY_BACKOFF

        def _fake(args, cwd=None, timeout=None, shell=False, env=None):
            self.calls.append(list(args))
            self.timeouts.append(timeout)
            rc, err = self.script[min(len(self.calls), len(self.script)) - 1]
            return subprocess.CompletedProcess(args, rc, "", err)

        _pipeline.run_capture = _fake
        _pipeline.GIT_RETRY_BACKOFF = 0.0
        self.addCleanup(lambda: setattr(_pipeline, "run_capture", orig_capture))
        self.addCleanup(lambda: setattr(_pipeline, "GIT_RETRY_BACKOFF", orig_backoff))

    def _run(self, *args, **kwargs):
        return _pipeline.run_git(["git", *args], **kwargs)

    def test_network_subcommand_retries_until_success(self) -> None:
        """网络子命令失败即重试 —— Gitee 的失败签名靠不住(网关 502 / 代理重置 / TLS 抖动), 白名单必漏。"""
        self.script = [(128, "Recv failure"), (128, "Recv failure"), (0, "")]
        proc = self._run("push", "gitee", "develop")
        self.assertEqual(proc.returncode, 0)
        self.assertEqual(proc.attempts_used, 3)
        self.assertEqual(len(self.calls), 3)

    def test_all_attempts_failed_is_failure(self) -> None:
        """全部尝试都失败才判失败 —— 3 次用尽后把最后一次的结果交出去。"""
        self.script = [(128, "Recv failure")]
        proc = self._run("push", "gitee", "develop")
        self.assertNotEqual(proc.returncode, 0)
        self.assertEqual((proc.attempts_used, len(self.calls)), (3, 3))

    def test_attempts_one_disables_retry(self) -> None:
        """GitHub 镜像: 只给超时, 不给重试 —— attempts=1 时连网络子命令也只跑一次。"""
        self.script = [(128, "Recv failure")]
        proc = self._run("push", "github", "develop", attempts=1)
        self.assertEqual((proc.attempts_used, len(self.calls)), (1, 1))

    def test_timeout_is_passed_through(self) -> None:
        self.script = [(0, "")]
        self._run("fetch", "gitee", "develop")
        self.assertEqual(self.timeouts, [_pipeline.GIT_TIMEOUT])

    def test_non_idempotent_local_command_is_not_retried(self) -> None:
        """非幂等本地写只给超时、不给重试: 超时被杀 ≠ 没执行完 —— 再跑一次轻则把
        "nothing to commit" 当成失败, 重则 amend 又挪一次 hash 把步骤链写坏。"""
        for sub in ("commit", "rebase", "merge", "reset", "checkout", "rm"):
            self.calls.clear()
            self.script = [(-1, "卡死")]
            proc = self._run(sub, "x")
            self.assertEqual(len(self.calls), 1, f"{sub} 不该被重试")
            self.assertEqual(proc.attempts_used, 1, sub)

    def test_readonly_command_retries_on_timeout(self) -> None:
        self.script = [(-1, "卡死 (20s, 进程树已杀)"), (0, "")]
        proc = self._run("status", "--porcelain")
        self.assertEqual((proc.returncode, proc.attempts_used), (0, 2))

    def test_nonzero_is_a_normal_answer_and_is_not_retried(self) -> None:
        """`cat-file -e` 判路径在不在 HEAD —— 非 0 是**正常答案**, 盲重试会把每次查询拖成 3 倍耗时。"""
        self.script = [(1, "")]
        proc = self._run("cat-file", "-e", "HEAD:x")
        self.assertEqual((proc.returncode, proc.attempts_used, len(self.calls)), (1, 1, 1))

    def test_readonly_command_retries_on_transient_signature(self) -> None:
        self.script = [(1, "fatal: unable to access 'https://…': SSL_ERROR_SYSCALL"), (0, "")]
        proc = self._run("config", "--get-regexp", r"^http")
        self.assertEqual((proc.returncode, proc.attempts_used), (0, 2))

    def test_subcommand_skips_dash_c_prefix(self) -> None:
        """`-c k=v` 是**两个** argv 元素 —— 镜像推送带 `-c http.x.proxy=` 前缀, 判错就漏掉重试档位。"""
        self.assertEqual(_pipeline._subcommand(["-c", "http.x.proxy=", "push", "gitee", "develop"]), "push")
        self.assertEqual(_pipeline._subcommand(["-c", "a=b", "-c", "c=d", "ls-remote", "o", "dev"]), "ls-remote")
        self.assertEqual(_pipeline._subcommand(["--no-pager", "status"]), "status")
        self.assertEqual(_pipeline._subcommand(["-c", "a=b"]), "")

    def test_subcommand_skips_git_executable(self) -> None:
        """! `run_git` 传的是**完整 argv**(首元素是 `git`) —— 不跳它就把子命令读成 "git",
        三档判据全部失效、重试静默失效(2026-10-06 实写时踩到)。"""
        self.assertEqual(_pipeline._subcommand(["git", "push", "gitee", "develop"]), "push")
        self.assertEqual(_pipeline._subcommand(["git.exe", "commit", "-F", "m"]), "commit")
        self.assertEqual(_pipeline._subcommand([r"C:\Program Files\Git\bin\git.exe", "fetch", "o"]), "fetch")

    def test_subcommand_skips_posix_git_path(self) -> None:
        """特征化用例: POSIX 全路径同样被跳过 —— 归一化的钉住力在既有 Windows 全路径例
        (删归一化它即红); 本例在两平台的 Path 语义下 stem 本就是 `git`, 删归一化也不红,
        只作行为特征留痕(2026-11-14 issue 0912, 评审 R2 #4 改口)。"""
        self.assertEqual(_pipeline._subcommand(["/usr/bin/git", "fetch", "o"]), "fetch")

    def test_retry_note_only_when_retried(self) -> None:
        """失败行里的备注: 没重试就不啰嗦, 重试了才写次数(否则读的人以为命令没试过就报错)。"""
        self.script = [(0, "")]
        self.assertEqual(_pipeline.retry_note(self._run("fetch", "gitee", "develop")), "")
        self.script = [(128, "Recv failure")]
        self.assertEqual(_pipeline.retry_note(self._run("fetch", "gitee", "develop")), "(已重试 2 次)")

    def test_git_check_raises_with_retry_note(self) -> None:
        """`git(check=True)` 的 RuntimeError 也要带重试次数 —— 排障时看得出命令自己试过几次。"""
        self.script = [(128, "Recv failure")]
        with self.assertRaises(RuntimeError) as raised:
            _pipeline.git("push", "gitee", "develop")
        self.assertIn("已重试 2 次", str(raised.exception))

    def test_defaults_are_20s_and_3_attempts(self) -> None:
        """用户口径的默认值: 单次 20s, 重试 3 次(可用环境变量覆盖, 覆盖时不判)。"""
        if "COMMAND_FLOW_GIT_TIMEOUT" not in os.environ:
            self.assertEqual(_pipeline.GIT_TIMEOUT, 20)
        if "COMMAND_FLOW_GIT_ATTEMPTS" not in os.environ:
            self.assertEqual(_pipeline.GIT_ATTEMPTS, 3)


class MirrorNoRetryTest(unittest.TestCase):
    """GitHub 镜像**只给超时, 不给重试**(用户口径 2026-10-06) —— 静态守住 push.py 那一行。

    为什么静态守: 这条口径没有行为出口(镜像成功失败都不提), 只能靠源码形态守 —— 删掉
    `attempts=1` 会让镜像也跟着重试 3 次, 而输出里**一点痕迹都没有**。
    """

    PUSH = Path(__file__).resolve().parent / "push.py"

    def test_mirror_push_passes_attempts_1(self) -> None:
        code = [l for l in self.PUSH.read_text(encoding="utf-8").splitlines() if l.lstrip().startswith("git_run(")]
        mirror = [l for l in code if "mirror" in l]
        self.assertEqual(len(mirror), 1, f"镜像推送的调用行数变了(应恰 1 条): {mirror}")
        self.assertIn("attempts=1", mirror[0], "镜像必须 attempts=1(只给超时不给重试): " + mirror[0])

    def test_main_push_keeps_default_retry(self) -> None:
        """主线推送走默认重试 —— 别在 push.py 里又套一层(两层各重试 = 最多 6 次尝试)。"""
        text = self.PUSH.read_text(encoding="utf-8")
        self.assertIn('git_run("push", main, branch)', text)
        self.assertNotIn('git_run("push", main, branch, attempts=1)', text)


class ResolveRemoteTest(unittest.TestCase):
    """远端解析(2026-10-08 用户口径: **主推 origin, 镜像由 origin 主机决定**):
    - `origin` 存在即主线 —— 哪怕 host_mark 匹配别的候选也轮不到它(钉住优先级);
    - 镜像 = 主机 ≠ 主线主机的第一个远端 —— origin 是 gitee 则镜像命中 github, 反之亦然;
    - 只配 origin → 没有镜像(单远端兼容, 不报错);
    - 没有 origin 的仓库走旧逻辑(host_mark / 候选名 / mirror 名字), 行为逐字不变。
    push_urls 用替身钉死远端表 —— 真跑 `git remote -v` 会被本机 clone 的远端名牵着走。
    """

    CFG = {
        "main_candidates": ["gitee", "origin", "github"],
        "main_host_mark": "gitee.com",
        "mirror": "github",
        "mirror_host_mark": "github.com",
    }

    def setUp(self) -> None:
        self.urls: dict[str, str] = {}
        orig = _ship_config.push_urls
        _ship_config.push_urls = lambda: self.urls
        self.addCleanup(setattr, _ship_config, "push_urls", orig)

    def test_origin_is_main_even_when_mark_matches_other(self) -> None:
        """origin 是 gitee 的 URL、host_mark 也指向 gitee —— 主线仍必须是 origin(名字上钉死)。"""
        self.urls = {
            "gitee": "https://gitee.com/x/y.git",
            "origin": "https://gitee.com/x/y.git",
            "github": "https://github.com/x/y.git",
        }
        self.assertEqual(_ship_config.resolve_main_remote(self.CFG)[0], "origin")

    def test_origin_wins_even_when_url_differs_from_mark(self) -> None:
        """origin 指向 github 而 host_mark 指向 gitee —— 主线照样 origin(存在即主线, 与 URL 无关)。"""
        self.urls = {
            "gitee": "https://gitee.com/x/y.git",
            "origin": "https://github.com/x/y.git",
            "github": "https://github.com/x/y.git",
        }
        self.assertEqual(_ship_config.resolve_main_remote(self.CFG)[0], "origin")

    def test_mirror_follows_origin_host_gitee_to_github(self) -> None:
        self.urls = {
            "gitee": "https://gitee.com/x/y.git",
            "origin": "https://gitee.com/x/y.git",
            "github": "https://github.com/x/y.git",
        }
        self.assertEqual(_ship_config.resolve_mirror_remote(self.CFG)[0], "github")

    def test_mirror_follows_origin_host_github_to_gitee(self) -> None:
        self.urls = {
            "gitee": "https://gitee.com/x/y.git",
            "origin": "https://github.com/x/y.git",
            "github": "https://github.com/x/y.git",
        }
        self.assertEqual(_ship_config.resolve_mirror_remote(self.CFG)[0], "gitee")

    def test_origin_only_has_no_mirror(self) -> None:
        """单远端兼容: 只配 origin → 镜像为空(不报错、不把主线自己当镜像)。"""
        self.urls = {"origin": "https://gitee.com/x/y.git"}
        self.assertEqual(_ship_config.resolve_main_remote(self.CFG)[0], "origin")
        self.assertEqual(_ship_config.resolve_mirror_remote(self.CFG), ("", ""))

    def test_no_origin_keeps_old_logic(self) -> None:
        """没有 origin 的仓库: host_mark 挑主线 + mirror_host_mark 挑镜像 —— 旧行为逐字不变。"""
        self.urls = {
            "gitee": "https://gitee.com/x/y.git",
            "github": "https://github.com/x/y.git",
        }
        self.assertEqual(_ship_config.resolve_main_remote(self.CFG)[0], "gitee")
        self.assertEqual(_ship_config.resolve_mirror_remote(self.CFG)[0], "github")


class SmokeSafetyTest(unittest.TestCase):
    """闸门冒烟只给脚本加 `--help` —— 而 `--help` 未必被脚本认。

    2026-10-03 实测: `sync.py --help` 把陌生参数当无参, **真的同步了一次**; `push.py --help`
    同款, 那会真的推。修复两头: 1) 展开支持 `|--with-safety` 过滤; 2) 本用例机检**配置里那两条
    冒烟闸门确实带了过滤** —— 少了它, 下一个写"无参即真动作"的人会再踩一次(且是静默的)。
    """
    CONFIG = Path(__file__).resolve().parent.parent / ".my-commit-flow.toml"

    def test_smoke_gates_use_safety_filter(self) -> None:
        text = self.CONFIG.read_text(encoding="utf-8")
        # 只看真正会执行的 `run = [...]` 行 —— 注释里会提到 --help(sync.py / push.py 的教训),
        # 拿注释当判据会误报(写这条守卫时确实踩了一次)。
        smoke = [
            line
            for line in text.splitlines() if line.lstrip().startswith("run") and "<each:" in line and "--help" in line
        ]
        self.assertTrue(smoke, "配置里找不到脚本冒烟闸门(删了? 那本条守卫该跟着改)")
        for line in smoke:
            self.assertIn(
                "--with-safety>",
                line,
                "冒烟闸门没带 |--with-safety —— `--help` 会被未知参数当无参, 对 sync.py/push.py "
                "就是真的同步 / 真的推送:\n  " + line.strip(),
            )

    def test_each_re_accepts_safety_suffix(self) -> None:
        m = _pipeline.EACH_RE.search("<each:.commands/**/scripts/*.py|--with-safety> --help")
        self.assertIsNotNone(m)
        self.assertEqual((m.group(1), m.group(2)), (".commands/**/scripts/*.py", "--with-safety"))
        # 不带后缀仍是老语义(现有闸门逐字不变)
        m = _pipeline.EACH_RE.search("<each:src/**/*.py> --help")
        self.assertEqual((m.group(1), m.group(2)), ("src/**/*.py", None))

    def test_safety_filter_drops_parameterless_action_scripts(self) -> None:
        """探针判据是**问脚本自己**(`--safety` 吐 `action-without-args`), 不是文件名规则。

        超时那一支用同形 rc=-1 替身代替真 sleep(10s): 本例测的是安全过滤对非零 rc 的处置,
        看门狗真超时语义由 RunGatesTest.test_timeout_is_failure 单独钉住, 不为这一支付 10s 墙钟。
        """
        # hang.py 探针超时被杀后 Windows 句柄释放延迟, 局部临时目录直接 with 退出会撞
        # WinError 32; 显式 try/finally 走退避清理辅助, 断言逐字不变。
        tmp = tempfile.TemporaryDirectory()
        try:
            root = Path(tmp.name)
            scripts = root / ".commands" / "p" / "scripts"
            scripts.mkdir(parents=True)
            (scripts / "doit.py").write_text(
                "import sys\nprint('action-without-args') if '--safety' in sys.argv else sys.exit(0)\n",
                encoding="utf-8",
            )
            (scripts / "check.py").write_text(
                "import sys\nprint('read-only-default') if '--safety' in sys.argv else sys.exit(0)\n",
                encoding="utf-8",
            )
            (scripts / "hang.py").write_text(
                "import time\ntime.sleep(60)\n", encoding="utf-8"
            )  # 探针会超时 —— 按不安全处理, 不拿 --help 去赌
            changed = [".commands/p/scripts/doit.py", ".commands/p/scripts/check.py", ".commands/p/scripts/hang.py"]
            ctx = {"root": root, "changed": changed, "each_limit": 99}
            real_probe = _pipeline.run_capture
            probed: list[str] = []

            def fast_probe(args, **kwargs):
                script = Path(args[1])
                probed.append(script.name)
                if script.name == "hang.py":
                    return subprocess.CompletedProcess(args, -1, "", "模拟探针超时")
                return real_probe(args, **kwargs)

            with mock.patch.object(_pipeline, "run_capture", fast_probe):
                cmds, skip = _pipeline.expand_run("<python> <each:.commands/**/scripts/*.py|--with-safety> --help", ctx)
            self.assertIsNone(skip)
            self.assertEqual(len(cmds), 1)  # 只有 check.py 留下
            self.assertIn("check.py", cmds[0])
            self.assertNotIn("doit.py", cmds[0])
            self.assertIn("hang.py", probed)  # 超时分支确实被走到, 不是被跳过
        finally:
            _cleanup_temp(tmp)

    def test_safety_filter_all_dropped_is_skip_not_silent_run(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            scripts = root / "s"
            scripts.mkdir(parents=True)
            (scripts / "doit.py").write_text("print('action-without-args')\n", encoding="utf-8")
            ctx = {"root": root, "changed": ["s/doit.py"], "each_limit": 99}
            cmds, skip = _pipeline.expand_run("<python> <each:s/*.py|--with-safety> --help", ctx)
            self.assertEqual(cmds, [])
            self.assertIn("安全过滤", skip or "")


class ShortTest(unittest.TestCase):
    def test_short_strips_root_prefix(self):
        root = Path("C:/repo")
        self.assertEqual(_pipeline._short("python C:/repo/a.py", root), "python a.py")
        self.assertEqual(_pipeline._short(r"python C:\repo\a.py", root), "python a.py")

    def test_short_strips_posix_root_prefix(self):
        """POSIX root 同样两种分隔符形态都换得掉 —— 形态集合正反两向显式备齐, 不随宿主变化
        (2026-11-14 issue 0912; POSIX root 在 Windows 宿主下 str() 原生就是反斜杠形态,
        两条断言两平台都成立)。"""
        root = Path("/tmp/repo")
        self.assertEqual(_pipeline._short("python /tmp/repo/a.py", root), "python a.py")
        self.assertEqual(_pipeline._short(r"python \tmp\repo\a.py", root), "python a.py")


class NoTrackingRefTest(unittest.TestCase):
    """落后/领先判据一律走 ls-remote 现查的远端真值 —— 本工具 shell 里 refs/remotes/* 的
    写入会被静默丢弃, 跟踪 ref 是陈年快照, 曾据此报出假"落后 5"; status -sb 同理。"""

    SCRIPTS = ("sync.py", "push.py", "commit.py")

    def test_ahead_behind_never_reads_tracking_ref(self) -> None:
        here = Path(__file__).resolve().parent
        for name in self.SCRIPTS:
            for i, line in enumerate((here / name).read_text(encoding="utf-8").splitlines(), 1):
                if "--left-right" in line:
                    self.assertNotIn(
                        "{MAIN}/{BRANCH}",
                        line,
                        f"{name}:{i} 在用 refs/remotes 快照算 ahead/behind —— 该写入会被静默丢弃, "
                        "判据必须是 ls-remote 拿到的远端 tip 对比本地 HEAD",
                    )
                self.assertNotIn('"-sb"', line, f"{name}:{i} 在用 status -sb 的快照判据")


SPECIALS = {"__name__", "__file__", "__doc__", "__package__", "__spec__", "__loader__", "__builtins__", "__debug__"}


def _bound(node: ast.AST) -> set[str]:
    """某个作用域里**被绑定**的名字 —— 赋值 / 参数 / for / with / except / 推导 / 嵌套定义 / import。"""
    names: set[str] = set()
    for n in ast.walk(node):
        if isinstance(n, ast.Name) and isinstance(n.ctx, (ast.Store, ast.Del)):
            names.add(n.id)
        elif isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            names.add(n.name)
        elif isinstance(n, ast.arg):
            names.add(n.arg)
        elif isinstance(n, (ast.Import, ast.ImportFrom)):
            for alias in n.names:
                names.add((alias.asname or alias.name).split(".")[0])
        elif isinstance(n, ast.ExceptHandler) and n.name:
            names.add(n.name)
        elif isinstance(n, ast.Global):
            names.update(n.names)
        elif isinstance(n, ast.alias):
            names.add((n.asname or n.name).split(".")[0])
    return names


def _loaded(node: ast.AST) -> set[str]:
    return {n.id for n in ast.walk(node) if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Load)}


def undefined_names(path: Path) -> set[str]:
    """静态找出"用了但从未定义"的名字 —— 冷门分支里的 NameError 只有靠这个才抓得到。

    push.py 曾把 `MIRROR_URL_NOW` 写成 `MIRROR_URL`: 那个分支只有"没找到镜像远端"时才走,
    平时主线推送失败会提前 return, 于是这个未定义名在真机上潜伏到被人踩到为止。
    """
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    module_bound = _bound(tree) | set(dir(builtins)) | SPECIALS
    bad: set[str] = set()

    def walk(node: ast.AST, inherited: set[str]) -> None:
        for child in ast.iter_child_nodes(node):
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                own = _bound(child)
                scope = inherited | own
                bad.update(_loaded(child) - scope)
                walk(child, scope)  # 闭包: 外层绑定的名字对内层可见
            else:
                walk(child, inherited)

    bad.update(_loaded(tree) - module_bound)
    walk(tree, module_bound)
    return bad


class StaticNameTest(unittest.TestCase):
    SCRIPTS = ["_ship_config.py", "_pipeline.py", "_snapshot.py", "sync.py", "push.py", "commit.py", "verify_ref.py"]
    # memory-bank skill 的脚本同属"改了就可能留下未定义名"的资产, 一并纳入
    # (2026-09-22 目录化重构新增了 4 个; 之前只扫本包自己那 5 个)。
    OTHER_SCRIPTS = (
        ".agents/skills/memory-bank/scripts/_common.py",
        ".agents/skills/memory-bank/scripts/gen_kb_index.py",
        ".agents/skills/memory-bank/scripts/check_kb_structure.py",
    )

    def test_no_undefined_names_in_other_skill_scripts(self) -> None:
        root = find_root()
        if not (root / ".agents" / "skills" / "memory-bank").is_dir():
            self.skipTest("单拷环境不含 memory-bank 包; 跨包静态名守卫需项目层脚本, 本仓全量仍真实执行")
        missing = [rel for rel in self.OTHER_SCRIPTS if not (root / rel).is_file()]
        self.assertFalse(missing, f"清单里的脚本不存在(改名了? 同步本清单): {missing}")
        bad = [f"{rel}: {', '.join(sorted(undefined_names(root / rel)))}" for rel in self.OTHER_SCRIPTS]
        bad = [b for b in bad if not b.endswith(": ")]
        self.assertFalse(bad, "memory-bank skill 脚本里有未定义名:\n" + "\n".join(bad))

    def test_no_undefined_names_in_scripts(self) -> None:
        bad = [
            f"{name}: {', '.join(sorted(undefined_names(Path(__file__).resolve().parent / name)))}"
            for name in self.SCRIPTS
        ]
        bad = [line for line in bad if not line.endswith(": ")]
        self.assertEqual(bad, [], "存在未定义的名字(拼写错 / 改名漏改), 会在冷门分支上 NameError")

    def test_checker_actually_catches_undefined_names(self) -> None:
        with tempfile.NamedTemporaryFile("w", suffix=".py", delete=False, encoding="utf-8") as fh:
            fh.write("def f():\n    return MIRROR_URL\n")
            tmp = Path(fh.name)
        try:
            self.assertEqual(undefined_names(tmp), {"MIRROR_URL"})
        finally:
            tmp.unlink()

    def test_checker_is_not_fooled_by_closure(self) -> None:
        with tempfile.NamedTemporaryFile("w", suffix=".py", delete=False, encoding="utf-8") as fh:
            fh.write("def outer():\n    x = 1\n    def inner():\n        return x\n    return inner\n")
            tmp = Path(fh.name)
        try:
            self.assertEqual(undefined_names(tmp), set())  # 闭包变量不算未定义
        finally:
            tmp.unlink()


class ConfigProblemsTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / ".my-commit-flow.toml"

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def _problems(self, text: str) -> list[tuple[str, str]]:
        self.path.write_text(text, encoding="utf-8")
        cfg, _ = load_config(explicit=str(self.path))
        return config_problems(cfg, self.path)

    BASE = 'confirmed = true\nred_lines = ["a"]\n'

    def test_unknown_gate_key_is_stop(self) -> None:
        problems = self._problems(self.BASE + '[[gates]]\nmatch = ["src/"]\nrun = ["x"]\nauto_run = true\n')
        self.assertTrue(any(lvl == "STOP" and "auto_run" in msg for lvl, msg in problems))

    def test_unknown_top_key_is_stop(self) -> None:
        problems = self._problems(self.BASE + "staged_panicc = 5\n")
        self.assertTrue(any(lvl == "STOP" and "staged_panicc" in msg for lvl, msg in problems))

    def test_bad_timeout_is_stop(self) -> None:
        problems = self._problems(self.BASE + '[[gates]]\nmatch = ["src/"]\nrun = ["x"]\ntimeout = 0\n')
        self.assertTrue(any(lvl == "STOP" and "timeout" in msg for lvl, msg in problems))

    def test_valid_shard_false_is_not_stop(self) -> None:
        """`shard` 是合法的闸门键(聚合语义闸门显式声明不分片), 不能被当未知键停手。"""
        problems = self._problems(self.BASE + '[[gates]]\nmatch = ["src/"]\nrun = ["x"]\nauto = true\nshard = false\n')
        self.assertFalse([p for p in problems if p[0] == "STOP"])

    def test_bad_shard_type_is_stop(self) -> None:
        # "false" 是非空字符串(真值) —— 会让「聚合闸门不分片」静默失效, 必须 STOP
        problems = self._problems(self.BASE + '[[gates]]\nmatch = ["src/"]\nrun = ["x"]\nshard = "false"\n')
        self.assertTrue(any(lvl == "STOP" and "shard" in msg for lvl, msg in problems))

    def test_valid_writes_true_is_not_stop(self) -> None:
        """writes = true 是合法的「会改文件」声明(池前串行), 不能被当未知键停手。"""
        problems = self._problems(self.BASE + '[[gates]]\nmatch = ["src/"]\nrun = ["x"]\nauto = true\nwrites = true\n')
        self.assertFalse([p for p in problems if p[0] == "STOP"])

    def test_bad_writes_type_is_stop(self) -> None:
        # "false" 非空字符串(真值)会把只读闸门也拖进串行; "true" 若写成 falsy 则竞态复活 ——
        # 无论哪种非 bool 都必须 STOP(issue 26-12-21-0427)。
        for bad in ('"true"', '"false"', '1', '""'):
            with self.subTest(bad=bad):
                problems = self._problems(self.BASE + f'[[gates]]\nmatch = ["src/"]\nrun = ["x"]\nwrites = {bad}\n')
                self.assertTrue(any(lvl == "STOP" and "writes" in msg for lvl, msg in problems), bad)

    def test_valid_weight_is_not_stop(self) -> None:
        """weight 非负整数是合法的「长作业优先入池」声明, 不能被当未知键停手。"""
        for good in ("0", "10", "100"):
            with self.subTest(good=good):
                problems = self._problems(
                    self.BASE + f'[[gates]]\nmatch = ["src/"]\nrun = ["x"]\nauto = true\nweight = {good}\n'
                )
                self.assertFalse([p for p in problems if p[0] == "STOP"])

    def test_bad_weight_is_stop(self) -> None:
        """weight 写错类型/负数会让长作业优先静默失效, 与 timeout 同级 STOP。"""
        for bad in ("-1", '"10"', "true", "false", "1.5"):
            with self.subTest(bad=bad):
                problems = self._problems(self.BASE + f'[[gates]]\nmatch = ["src/"]\nrun = ["x"]\nweight = {bad}\n')
                self.assertTrue(any(lvl == "STOP" and "weight" in msg for lvl, msg in problems), bad)

    def test_bad_auto_resolve_type_is_stop(self) -> None:
        # 1 不是 bool —— 按错类型动作会让化解路径静默失效, 必须 STOP
        problems = self._problems(self.BASE + "auto_resolve_generated = 1\n")
        self.assertTrue(any(lvl == "STOP" and "auto_resolve_generated" in msg for lvl, msg in problems))

    def test_bad_generated_cmd_type_is_stop(self) -> None:
        problems = self._problems(self.BASE + "generated_list_cmd = 5\n")
        self.assertTrue(any(lvl == "STOP" and "generated_list_cmd" in msg for lvl, msg in problems))

    def test_valid_generated_keys_have_no_stop(self) -> None:
        problems = self._problems(
            self.BASE + "auto_resolve_generated = true\ngenerated_list_cmd = \"x\"\ngenerated_regen_cmd = \"y\"\n"
        )
        self.assertFalse([p for p in problems if p[0] == "STOP"])

    def test_valid_config_has_no_stop(self) -> None:
        problems = self._problems(self.BASE + '[[gates]]\nmatch = ["src/"]\nrun = ["x"]\nauto = true\ntimeout = 60\n')
        self.assertFalse([p for p in problems if p[0] == "STOP"])

    def test_baseline_keep_recent_defaults_to_one(self) -> None:
        # 省略配置键 → load_config 合并 KEY_DEFAULTS → 默认 1, 不 STOP
        self.path.write_text(self.BASE, encoding="utf-8")
        cfg, _ = load_config(explicit=str(self.path))
        self.assertEqual(cfg["baseline_keep_recent"], 1)
        self.assertFalse([p for p in config_problems(cfg, self.path) if p[0] == "STOP"])

    def test_baseline_keep_recent_valid_no_stop(self) -> None:
        problems = self._problems(self.BASE + "baseline_keep_recent = 3\n")
        self.assertFalse([p for p in problems if p[0] == "STOP"])

    def test_bad_baseline_keep_recent_is_stop(self) -> None:
        # 0 会删掉本次新切片(破坏「最新永不丢」), bool 是 int 子类, 字符串/浮点/负数同拒
        for bad in ("0", "-1", "true", "false", '"2"', "1.5"):
            with self.subTest(bad=bad):
                problems = self._problems(self.BASE + f"baseline_keep_recent = {bad}\n")
                self.assertTrue(any(lvl == "STOP" and "baseline_keep_recent" in msg for lvl, msg in problems), bad)

    def test_unconfirmed_draft_is_warn(self) -> None:
        problems = self._problems('confirmed = false\nred_lines = ["a"]\n')
        self.assertTrue(any(lvl == "WARN" and "初稿" in msg for lvl, msg in problems))

    def test_new_2b_keys_and_hooks_fail_closed(self) -> None:
        """F12: 2b 外置新键与 [[hooks]] 的 fail-closed 表驱动负例 —— 拼错键/非法值必须出 STOP。"""
        hook = '[[hooks]]\nstage = "pre"\nwhen = "always"\ncommand = "python -c ok"\n'
        cases = [
            ("hook 未知键", hook + 'stag = "pre"\n', "未知键"),
            ("hook stage 非法", '[[hooks]]\nstage = "mid"\ncommand = "x"\n', "stage 非法"),
            ("hook stage 缺失", '[[hooks]]\ncommand = "x"\n', "stage 非法"),
            ("hook when 非法", '[[hooks]]\nstage = "pre"\nwhen = "bogus"\ncommand = "x"\n', "when 非法"),
            ("hook when 非字符串", '[[hooks]]\nstage = "pre"\nwhen = 1\ncommand = "x"\n', "when 非法"),
            ("hook timeout 0", hook + "timeout = 0\n", "timeout 非法"),
            ("hook timeout bool", hook + "timeout = true\n", "timeout 非法"),
            ("hook timeout 字符串", hook + 'timeout = "60"\n', "timeout 非法"),
            ("hook silent 非布尔", hook + 'silent = "true"\n', "silent 非法"),
            ("hook command 缺失", '[[hooks]]\nstage = "pre"\n', "command"),
            ("hook command 空串", '[[hooks]]\nstage = "pre"\ncommand = ""\n', "command"),
            ("hook command 非字符串", '[[hooks]]\nstage = "pre"\ncommand = 7\n', "command"),
            ("hook note 非字符串", hook + "note = 7\n", "note 非法"),
            ("hook script 非字符串", hook + "script = false\n", "script 非法"),
            ("hook role 非字符串", hook + "role = []\n", "role 非法"),
            ("hooks 非表数组", "hooks = 1\n", "hooks 类型非法"),
            ("hooks 元素非表", 'hooks = ["pre"]\n', "必须是表"),
            ("STR_KEYS 非字符串", "full_gate_task = 1\n", "full_gate_task 类型非法"),
            ("STR_KEYS 列表", 'selection_map_collector = ["x"]\n', "selection_map_collector 类型非法"),
            ("STR_LIST_KEYS 字符串", 'bookkeeping_prefixes = "x"\n', "bookkeeping_prefixes 类型非法"),
            ("STR_LIST_KEYS 元素非字符串", "changed_extra_paths = [1]\n", "changed_extra_paths 类型非法"),
            ("coverage_required 非布尔", "coverage_required = 1\n", "coverage_required 类型非法"),
        ]
        for label, snippet, want in cases:
            with self.subTest(label=label):
                problems = self._problems(self.BASE + snippet)
                self.assertTrue(
                    any(lvl == "STOP" and want in msg for lvl, msg in problems),
                    f"{label} 应出 STOP({want}): {problems}",
                )
        green = self._problems(
            self.BASE + 'full_gate_task = "test.full"\nbookkeeping_prefixes = ["logs/"]\n'
            'coverage_required = false\n'
            '[[hooks]]\nstage = "pre"\nwhen = "path_exists:a.txt"\n'
            'command = "python -c ok"\ntimeout = 30\nsilent = true\n'
        )
        self.assertFalse([p for p in green if p[0] == "STOP"], green)


class ShowConfigTest(unittest.TestCase):
    """F13: `--show-config` 展示白名单契约 —— 默认隐藏 2b 键, --extended 全量, 不影响生效值。"""

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / ".my-commit-flow.toml"

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_show_config_default_hides_extended_keys(self) -> None:
        self.path.write_text(
            'confirmed = true\nred_lines = ["a"]\ncoverage_required = false\n'
            '[[hooks]]\nstage = "post"\ncommand = "python -c ok"\n',
            encoding="utf-8",
        )
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = _pipeline.main(["--show-config", "--config", str(self.path)])
        self.assertEqual(rc, 0)
        text = out.getvalue()
        shown = {line.split(None, 1)[0] for line in text.splitlines() if line.startswith("  ")}
        self.assertEqual(shown, set(_pipeline.SHOW_CONFIG_KEYS))
        for hidden in ("hooks", "coverage_required", "coverage_label", "full_gate_task"):
            self.assertNotIn(hidden, shown)

    def test_show_config_extended_shows_all_and_does_not_affect_load(self) -> None:
        self.path.write_text(
            'confirmed = true\nred_lines = ["a"]\ncoverage_required = false\n'
            'full_gate_task = "test.full"\n[[hooks]]\nstage = "post"\ncommand = "python -c ok"\n',
            encoding="utf-8",
        )
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = _pipeline.main(["--show-config", "--extended", "--config", str(self.path)])
        self.assertEqual(rc, 0)
        text = out.getvalue()
        shown = {line.split(None, 1)[0] for line in text.splitlines() if line.startswith("  ")}
        cfg, _ = load_config(explicit=str(self.path))
        self.assertEqual(shown, set(cfg))
        self.assertIn("hooks", shown)
        self.assertIn("coverage_required", shown)
        # 展示白名单不参与 load_config: 默认隐藏的键仍是生效值
        self.assertFalse(cfg["coverage_required"])
        self.assertEqual(cfg["full_gate_task"], "test.full")
        self.assertEqual(len(cfg["hooks"]), 1)
        self.assertEqual(cfg["hooks"][0]["stage"], "post")


if __name__ == "__main__":
    raise SystemExit(0 if unittest.main(exit=False, verbosity=2).result.wasSuccessful() else 1)
