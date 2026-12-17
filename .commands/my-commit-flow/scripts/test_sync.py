"""sync.py 的场景测试 —— **真实临时仓库**(本地 bare 远端), 覆盖 v3 同步行分类与线性历史承诺。

同步是写状态的操作, mock 测不出 git 的真实拒绝/回滚行为 —— 全部场景跑真 git, 仓库建在
pytest 的 tmp_path 下(不碰任何真实 clone); 判据引用 kb.pit show refs-ref-ship-commit-head-refs-heads-branch-loose 的环境约束。

## 测试计划
- test_in_sync_reports_same_hash        齐平 → 已同步 <hash>(HEAD 不变)

v3.1 步骤行(「改写留痕」; 纪律见 `_pipeline.py`「步骤登记」段 —— 真发生了才报, 改写必带 旧→新):
- test_no_steps_when_nothing_happened   齐平 → 零步骤行(没发生的不报, 沉默即成功不倒退)
- test_step_line_traces_head_rewrite    快进 → 一行 旧hash→新hash, 链尾 == 结果行 hash
- test_dirty_fast_forward_step_says_kept  落后+树脏快进 → 写明本地未提交改动原样保留
- test_rebase_step_explains_hash_change 分叉 rebase → 写明「重放 N 笔 旧→新」(hash 变化头号疑惑源)
- test_rebase_then_amend_steps_are_in_order 一次同步连改两次 HEAD → 两行按发生顺序排(链子不倒)
- test_main_prints_steps_above_result   main(): 步骤行在上面, 结果行压尾
- test_ahead_only_is_noop               本地领先(未推送) → 已同步, 零步骤行, 推送即快进
- test_behind_clean_fast_forwards       纯落后+树净 → 同步成功, HEAD == 远端 tip
- test_behind_dirty_without_overlap_ok  落后+树脏无重叠 → 同步成功, 本地改动原样保留
- test_behind_dirty_overlap_refuses     落后+脏重叠 → 失败(重叠), HEAD 与脏文件原样; 失败行自带解锁配方
- test_diverged_rebases_linear          分叉(不同文件) → rebase 保线性: 零 merge commit, 提交内容不变
- test_diverged_conflict_rolls_back     分叉同文件冲突 → 「同步失败需解决冲突 本地<x> 远端<y>」,
                                        rebase 已回滚(无残留状态, HEAD 不变)
- test_diverged_dirty_refuses           分叉+树脏 → 失败(自带解锁配方, 不再给「先提交」这条死锁指引)
- test_dirty_block_flag_recognized      脏类失败行被 is_dirty_block 认出; 冲突/离线类不被认成脏类
- test_offline_reports_unreachable      远端不可达 → 拿不到远端
- test_remote_branch_absent_reports_unpushed  远端通但无同名分支 → 只报「不存在(分支未推送, 非离线)」事实,
                                       不塞 push -u 指引, 不写「离线?/联网后重跑」(旧文案误导人查网络)
- test_staged_overflow_refuses          staged 暴增 → 拒绝(ref 回退信号)
- test_main_prints_one_line_contract    main() 输出形态: 无步骤时成功一行 / 冲突行恰为约定模板
- test_cli_flag_reaches_main_without_running_sync  裸调 main() 时 sys.argv 的参数必须到达
                                        (旧 `argv or []` 把 --help/--safety 丢掉 → 真同步一次)
- test_cli_unknown_flag_exits_without_action        陌生参数 Exit(2), 不下沉到 run_sync()
- test_main_empty_list_still_is_the_action_entry    显式空表([])仍是无参动作入口

生成物冲突自动化解(计划 26-10-03-1544; 用「假生成器」小脚本当白名单与重建命令, 与库内容解耦):
- test_behind_dirty_overlap_generated_autoresolves  落后+脏重叠且重叠=生成物 → 自动丢弃+快进+重跑; 成功行含标记; 内容==生成结果
- test_behind_dirty_overlap_handwritten_refuses     落后+重叠含非生成物 → 仍失败; HEAD 与脏文件原样(现状回归)
- test_diverged_conflict_generated_autoresolves     分叉冲突仅在生成物 → 自动解决; 零 merge commit(线性); 内容==生成结果
- test_diverged_conflict_handwritten_rolls_back     分叉冲突含手写文件 → 回滚; 失败行逐字不变(现状回归)
- test_autoresolve_whitelist_unavailable_refuses    白名单取不到 → 失败; 仓库状态与跑之前一致
- test_autoresolve_regen_failure_rolls_back         重跑 rc≠0 → 失败; 仓库状态与跑之前一致
- test_autoresolve_check_red_refuses                自证红 → 失败; 仓库状态与跑之前一致
- test_autoresolve_is_idempotent                    化解成功后重跑 sync → 已同步
- test_autoresolve_step_says_discarded              自动化解 → 步骤行写明「重叠 N 处全在生成物 → 丢弃本地那份」

暂存面与观测面(2026-11-01, issue 26-11-01-2140):
- test_diverged_new_generated_path_autoresolves     远端新基引入新生成物路径 + 本地重叠提交 → 自动化解;
                                                    新路径件被重跑后**入库**(不再因 MM 态 continue 被拒)
- test_conflict_failure_line_lists_conflicts        失败行自带冲突清单: 非生成物冲突给出路径(不再裸「需解决冲突」)

选择映射撞车裁决(S6/D7, 与生成物同通道):
- test_diverged_selection_map_conflict_merges      两侧各改一条映射 → 同通道裁决: 足迹按平台并集、
                                                    ts=max / base 取较老 / hash 取新, rebase 不阻塞;
                                                    结果行只报「选择映射裁决 1 处」不计入生成物重跑
- test_diverged_selection_map_corrupt_side_fails_closed  一侧坏 JSON → 写 schema 无效映射, rebase 照常完成,
                                                    消费端 load_map 拒收 → fail-closed 全跑
- test_diverged_selection_map_missing_stage_side_invalid 仅一侧存在(modify/delete) → 无效映射, rebase 完成
- test_diverged_selection_map_collector_import_fails     collector 不可导入 → 无效映射, rebase 完成
- test_diverged_selection_map_only_ignores_generator     纯映射撞车不依赖生成器白名单/重跑
- test_diverged_selection_map_plus_generated_merges      映射 + 白名单生成物同轮冲突 → 两者均落库
- test_diverged_selection_map_plus_handwritten_rolls_back 映射 + 手写冲突 → 整体回滚

危险操作前静默备份(计划 26-12-14-2136):
- test_sync_without_bank_config_never_calls_backup  无 backup.bankPath: sync 输出契约逐字不变, backup 绝不被调用(完全无感)
- test_sync_with_bank_config_calls_backup_silently  已配置: sync 输出契约仍逐字不变, backup 静默执行过(marker 证明)
- test_backup_failure_is_silent                    已配置但 backup 非 0 退出 + 双流噪声: 静默跳过, 结果行与退出码逐字不变(误加 check=True / stderr 透出都拦住)

开工 venv 路径自愈(2026-12-17): heal_venv.py 探针放在真实工作树根(快照自举后 __file__ 指向仓库外):
- test_sync_heal_script_absent_is_noop              无 heal_venv.py: 输出契约逐字不变, 不报错(老 clone / 精简仓)
- test_sync_calls_heal_silently_with_root           heal 脚本存在: 静默执行过(marker + argv 带 --root <真根>), 输出契约不变(capfd 抓 fd 级噪声)
- test_heal_failure_or_noise_is_silent              heal 非 0 + 双流噪声: 静默跳过, 结果行/退出码逐字不变(capfd 抓子进程 fd 透出)
- test_heal_timeout_is_silent                       heal 抛 TimeoutExpired: 静默跳过, 无 traceback, 结果行/退出码逐字不变(r2-N1)

(注: 旧的「配置被自我改写后的重取」4 条守阵已随快照自举退役 —— 快照语义下自动化解一律用本进程
启动时那份配置, 不重取; 机制守阵迁到 test_snapshot.py。)
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
REPO_ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(REPO_ROOT / "scripts"))

import sync as sync_mod  # noqa: E402
import test_selection as sel  # noqa: E402
from _pipeline import run_capture  # noqa: E402
from _ship_config import find_root  # noqa: E402

PKG = Path(__file__).resolve().parent.parent
HASH_RE = re.compile(r"^[0-9a-f]{8}$")


def _git(cwd: Path, *args: str) -> str:
    # 走 run_capture 而非裸 subprocess.run: Windows 上高负载 + 大量 spawn 时
    # `CreateProcess` / `communicate()` 会**无限挂住**(根因见 _pipeline.run_capture 注释),
    # 裸调会把整条 test_sync / 提交闸门冻死 —— 见 kb.pit show parallel-run-n-0-my-commit-flow-2026-10-03。
    proc = run_capture(["git", *args], cwd=cwd)
    assert proc.returncode == 0, f"git {' '.join(args)} 失败: {proc.stderr}"
    return proc.stdout.strip()


def _commit_file(repo: Path, name: str, content: str, msg: str) -> None:
    (repo / name).parent.mkdir(parents=True, exist_ok=True)  # 新生成物路径可能带新目录(issue 26-11-01-2140 回归)
    (repo / name).write_text(content, encoding="utf-8")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-m", msg)


@pytest.fixture()
def env(tmp_path, monkeypatch):
    """bare 远端 origin.git + 工作仓 a(已推送 base 提交); cwd 钉在 a, 配置指向本包。"""
    monkeypatch.setenv("COMMAND_FLOW_PACK_DIR", str(PKG))
    origin = tmp_path / "origin.git"
    _git(tmp_path, "init", "--bare", "-b", "develop", origin.name)
    a = tmp_path / "a"
    _git(tmp_path, "init", "-b", "develop", "a")
    _git(a, "config", "user.email", "t@t")
    _git(a, "config", "user.name", "t")
    _commit_file(a, "base.txt", "base\n", "base")
    _git(a, "remote", "add", "origin", str(origin))
    _git(a, "push", "-u", "origin", "develop")
    monkeypatch.chdir(a)
    return SimpleNamespace(tmp=tmp_path, origin=origin, a=a)


def _push_remote_commit(env: dict, name: str, content: str, msg: str = "remote") -> Path:
    """第二个工作仓 b: 模拟"别的 clone 推了新提交"。"""
    b = env.tmp / "b"
    if not b.exists():
        _git(env.tmp, "clone", "-b", "develop", env.origin.name, "b")
        _git(b, "config", "user.email", "t@t")
        _git(b, "config", "user.name", "t")
    _commit_file(b, name, content, msg)
    _git(b, "push", "origin", "develop")
    return b


# ------------------------------------------------------------------ 生成物自动化解夹具
# 用一个「假生成器」小脚本当白名单(--list)与重建/自证命令: 写固定内容, 与真实 memory-bank 解耦,
# 也不受库内索引真实漂移影响。配置指向它即可(见 _install_fake_generator)。
NL = chr(10)


def _gen_content(path: str) -> str:
    return "generated:" + path + NL


# 注意: 模板里**不出现任何反斜杠**(用 chr(10) 代换行), 免得跨工具/跨平台的转义差异污染夹具。
FAKE_GEN = '''import sys
from pathlib import Path

PATHS = {paths!r}
TAG = {tag!r}
LIST_OK = {list_ok!r}
REGEN_OK = {regen_ok!r}
CHECK_OK = {check_ok!r}


def content(p):
    return "generated:" + TAG + p + chr(10)


def main():
    args = sys.argv[1:]
    if "--list" in args:
        if not LIST_OK:
            return 3
        for p in PATHS:
            print(p)
        return 0
    if "--check" in args:
        if not CHECK_OK:
            return 1
        for p in PATHS:
            f = Path(p)
            if not f.exists() or f.read_text(encoding="utf-8") != content(p):
                return 1
        return 0
    if not REGEN_OK:
        return 1
    for p in PATHS:
        f = Path(p)
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(content(p), encoding="utf-8")
    return 0


raise SystemExit(main())
'''

CONFIG_TEMPLATE = '''confirmed = true
branch = ""
main_candidates = ["origin"]
auto_resolve_generated = {auto}
generated_list_cmd = 'python "{gen}" --list'
generated_regen_cmd = 'python "{gen}"'
'''


def _cfg_text(gen: Path, *, auto: str = "true") -> str:
    """外置配置文本(生成器写绝对 posix 路径) —— `auto` 用字符串, TOML 只认小写 true/false。"""
    return CONFIG_TEMPLATE.format(gen=gen.as_posix(), auto=auto)


def _install_fake_generator(
    env: dict,
    monkeypatch,
    paths=("gen/a.md", ),
    tag: str = "",
    list_ok: bool = True,
    regen_ok: bool = True,
    check_ok: bool = True
) -> Path:
    """把外置配置指向一个「假生成器」—— 覆盖 COMMAND_FLOW_PACK_DIR, 用临时包目录当配置源。"""
    gen = env.tmp / "fake_gen.py"
    gen.write_text(
        FAKE_GEN.format(paths=list(paths), tag=tag, list_ok=list_ok, regen_ok=regen_ok, check_ok=check_ok),
        encoding="utf-8"
    )
    pack = env.tmp / "pack"
    pack.mkdir(exist_ok=True)
    (pack / ".my-commit-flow.toml").write_text(_cfg_text(gen), encoding="utf-8")
    monkeypatch.setenv("COMMAND_FLOW_PACK_DIR", str(pack))
    return gen


def _seed_generated_conflict(env: dict, monkeypatch, **fake_kwargs) -> None:
    """建一个生成物索引冲突场景: HEAD 有一份旧生成物, 本地重跑过(脏), 远端也改了同一文件。"""
    (env.a / "gen").mkdir(exist_ok=True)
    (env.a / "gen" / "a.md").write_text("stale" + NL, encoding="utf-8")
    _git(env.a, "add", "-A")
    _git(env.a, "commit", "-m", "add gen index")
    _git(env.a, "push", "origin", "develop")
    _install_fake_generator(env, monkeypatch, **fake_kwargs)
    (env.a / "gen" / "a.md").write_text(_gen_content("gen/a.md"), encoding="utf-8")  # 本地重跑过 → 脏
    _push_remote_commit(env, "gen/a.md", "remote" + NL)  # 远端也改了同一生成物


def test_in_sync_reports_same_hash(env, monkeypatch):
    monkeypatch.chdir(env.a)
    before = _git(env.a, "rev-parse", "HEAD")
    ok, line = sync_mod.run_sync()
    assert ok
    m = re.match(r"^已同步 ([0-9a-f]{8})$", line)
    assert m and _git(env.a, "rev-parse", "HEAD").startswith(m.group(1))
    assert _git(env.a, "rev-parse", "HEAD") == before


def test_ahead_only_is_noop(env, monkeypatch):
    monkeypatch.chdir(env.a)
    _commit_file(env.a, "local.txt", "local\n", "local work")
    before = _git(env.a, "rev-parse", "HEAD")
    steps: list[str] = []
    ok, line = sync_mod.run_sync(steps)
    assert ok and line.startswith("已同步 ")
    assert _git(env.a, "rev-parse", "HEAD") == before
    assert steps == [], f"本地领先也没改写 HEAD, 不该有步骤行: {steps}"


def test_no_steps_when_nothing_happened(env, monkeypatch):
    """登记纪律第 2 条: 没发生的步骤一律不报 —— 齐平时零步骤行(run_sync 直接 return, 出口还差一圈麻烦)。"""
    monkeypatch.chdir(env.a)
    steps: list[str] = []
    ok, line = sync_mod.run_sync(steps)
    assert ok and re.match(r"^已同步 [0-9a-f]{8}$", line)
    assert steps == [], f"齐平不该留任何步骤行: {steps}"


def test_step_line_traces_head_rewrite(env, monkeypatch):
    """登记纪律第 1 条 + 第 3 条: 改写 HEAD 的步骤必带 旧hash→新hash, 链尾 == 结果行 hash, 完事儿。"""
    monkeypatch.chdir(env.a)
    _push_remote_commit(env, "b.txt", "b\n")
    old = _git(env.a, "rev-parse", "HEAD")[:8]
    steps: list[str] = []
    ok, line = sync_mod.run_sync(steps)
    assert ok and re.match(r"^同步成功 ([0-9a-f]{8})$", line)
    new = re.match(r"^同步成功 ([0-9a-f]{8})$", line).group(1)
    assert len(steps) == 1 and steps[0].startswith("同步: 远端领先 1 笔 → 快进 ")
    assert steps[0].endswith(f"{old}→{new}")  # 链尾(箭头右侧) == 结果行的 hash


def test_dirty_fast_forward_step_says_kept(env, monkeypatch):
    """落后 + 树脏无重叠: 快进保住了本地未提交改动 —— 不写这句, 读的人会去怀疑自己的改动被冲了。"""
    monkeypatch.chdir(env.a)
    (env.a / "local.txt").write_text("dirty\n", encoding="utf-8")  # 未跟踪 = 树脏
    _push_remote_commit(env, "b.txt", "b\n")
    steps: list[str] = []
    ok, _line = sync_mod.run_sync(steps)
    assert ok and len(steps) == 1 and "本地未提交改动原样保留" in steps[0]


def test_rebase_step_explains_hash_change(env, monkeypatch):
    """分叉 rebase 是 hash 变化的头号疑惑源: 步骤行必须把「重放 N 笔 旧→新」摆出来。"""
    monkeypatch.chdir(env.a)
    _commit_file(env.a, "a-only.txt", "a\n", "local work")
    _push_remote_commit(env, "b.txt", "b\n")
    old = _git(env.a, "rev-parse", "HEAD")[:8]
    steps: list[str] = []
    ok, line = sync_mod.run_sync(steps)
    new = re.match(r"^同步成功 ([0-9a-f]{8})$", line).group(1)
    assert ok and new != old
    assert steps == [f"同步: 远端领先 1 笔 · 本地领先 1 笔(分叉) → rebase 重放本地 1 笔 {old}→{new}"]


def test_rebase_then_amend_steps_are_in_order(env, monkeypatch):
    """一次同步里连改两次 HEAD(先 rebase 重放, 再收尾重跑后 amend): 两行必须**按发生顺序**排,
    否则箭头链读起来是倒的(上一步的终点对不上下一步的起点)。

    用替身钉住编排顺序 —— 真实场景要求「重放完 tip 上仍是中间态」, 用假生成器构造不出来
    (它写的是与树无关的固定内容), 而顺序这件事本身是纯编排, 正好是替身能覆盖的。
    """
    monkeypatch.chdir(env.a)
    _commit_file(env.a, "a-only.txt", "a\n", "local work")
    _push_remote_commit(env, "b.txt", "b\n")
    old = _git(env.a, "rev-parse", "HEAD")
    monkeypatch.setattr(sync_mod, "_resolve_rebase", lambda rsha, cfg, ahead, head: (True, 1, 0, "a" * 40, "b" * 40, ""))
    steps: list[str] = []
    ok, _line = sync_mod.run_sync(steps)
    assert ok and steps == [
        f"同步: 远端领先 1 笔 · 本地领先 1 笔(分叉) → rebase 重放本地 1 笔 {old[:8]}→{'a' * 8}",
        f"同步: 生成物自动重跑后 amend {'a' * 8}→{'b' * 8}",
    ], steps


def test_behind_clean_fast_forwards(env, monkeypatch):
    monkeypatch.chdir(env.a)
    _push_remote_commit(env, "b.txt", "b\n")
    remote_tip = _git(env.a, "ls-remote", "origin", "develop").split()[0]
    ok, line = sync_mod.run_sync()
    assert ok and re.match(r"^同步成功 [0-9a-f]{8}$", line)
    assert _git(env.a, "rev-parse", "HEAD") == remote_tip


def test_behind_dirty_without_overlap_ok(env, monkeypatch):
    monkeypatch.chdir(env.a)
    (env.a / "local.txt").write_text("dirty\n", encoding="utf-8")  # 未跟踪 = 树脏
    _push_remote_commit(env, "b.txt", "b\n")
    ok, line = sync_mod.run_sync()
    assert ok and line.startswith("同步成功 ")
    assert (env.a / "local.txt").read_text(encoding="utf-8") == "dirty\n"  # 本地改动原样


def test_behind_dirty_overlap_refuses(env, monkeypatch):
    monkeypatch.chdir(env.a)
    (env.a / "base.txt").write_text("my edit\n", encoding="utf-8")  # 与远端将改的文件重叠
    _push_remote_commit(env, "base.txt", "remote edit\n")
    before = _git(env.a, "rev-parse", "HEAD")
    ok, line = sync_mod.run_sync()
    assert not ok
    assert "重叠" in line
    # 死锁护栏(2026-10-03): 失败行必须自带解锁配方, 且**不能**再给「先提交」这条死锁指引
    assert sync_mod.is_dirty_block(line)
    assert "git stash push -u" in line and "git stash pop" in line
    assert "先提交或移出" not in line
    assert _git(env.a, "rev-parse", "HEAD") == before  # 仓库状态不变
    assert (env.a / "base.txt").read_text(encoding="utf-8") == "my edit\n"


def test_diverged_rebases_linear(env, monkeypatch):
    monkeypatch.chdir(env.a)
    _commit_file(env.a, "a-only.txt", "a\n", "local work")  # 本地独有(未推送)
    _push_remote_commit(env, "b.txt", "b\n")  # 远端新提交
    old_local = _git(env.a, "rev-parse", "HEAD")
    ok, line = sync_mod.run_sync()
    assert ok and re.match(r"^同步成功 [0-9a-f]{8}$", line)
    assert _git(env.a, "rev-parse", "HEAD") != old_local  # rebase 改写 hash
    assert _git(env.a, "rev-list", "--merges", "--count", "HEAD") == "0"  # 历史保持线性
    assert (env.a / "a-only.txt").exists()  # 提交内容不变
    remote_tip = _git(env.a, "ls-remote", "origin", "develop").split()[0]
    assert _git(env.a, "rev-list", "--count", f"{remote_tip}..HEAD") == "1"  # 本地提交重放在远端 tip 上


def test_diverged_conflict_rolls_back(env, monkeypatch):
    monkeypatch.chdir(env.a)
    _commit_file(env.a, "base.txt", "my line\n", "local edit")
    before = _git(env.a, "rev-parse", "HEAD")
    _push_remote_commit(env, "base.txt", "remote line\n")  # 同文件不同行 → rebase 必撞
    ok, line = sync_mod.run_sync()
    assert not ok
    assert re.search(r"需解决冲突 本地[0-9a-f]{8} 远端[0-9a-f]{8}", line)
    assert "已自动回滚" in line
    assert _git(env.a, "rev-parse", "HEAD") == before  # 回滚后 HEAD 不变
    assert not (env.a / ".git" / "rebase-merge").exists()  # 无残留 rebase 状态
    assert not (env.a / ".git" / "rebase-apply").exists()


def test_diverged_dirty_refuses(env, monkeypatch):
    monkeypatch.chdir(env.a)
    _commit_file(env.a, "a-only.txt", "a\n", "local work")
    (env.a / "base.txt").write_text("dirty\n", encoding="utf-8")
    _push_remote_commit(env, "b.txt", "b\n")
    ok, line = sync_mod.run_sync()
    assert not ok
    assert "已分叉且工作区脏" in line
    assert sync_mod.is_dirty_block(line) and "git stash push -u" in line and "git stash pop" in line
    assert "先提交或 stash 后重跑" not in line  # 旧指引会把执行者推进死锁


def test_dirty_block_flag_recognized(env, monkeypatch):
    """is_dirty_block 的分流: 只有「本地改动挡路」这一类算脏类 —— commit.py 靠它决定补不补死锁护栏。"""
    monkeypatch.chdir(env.a)
    (env.a / "base.txt").write_text("my edit\n", encoding="utf-8")
    _push_remote_commit(env, "base.txt", "remote edit\n")
    _, dirty = sync_mod.run_sync()
    assert sync_mod.is_dirty_block(dirty)
    # 冲突(已提交后分叉)与离线都不是脏类 —— 各自的处置不含 stash 配方
    _git(env.a, "checkout", "--", "base.txt")
    _commit_file(env.a, "base.txt", "my line\n", "local edit")
    _push_remote_commit(env, "base.txt", "remote line\n")
    _, conflict = sync_mod.run_sync()
    assert not sync_mod.is_dirty_block(conflict)
    _git(env.a, "remote", "set-url", "origin", str(env.tmp / "nonexistent.git"))
    _, offline = sync_mod.run_sync()
    assert not sync_mod.is_dirty_block(offline)


def test_offline_reports_unreachable(env, monkeypatch):
    monkeypatch.chdir(env.a)
    _git(env.a, "remote", "set-url", "origin", str(env.tmp / "nonexistent.git"))
    ok, line = sync_mod.run_sync()
    assert not ok
    assert "拿不到远端 origin/develop" in line and "联网后重跑" in line


def test_remote_branch_absent_reports_unpushed(env, monkeypatch):
    monkeypatch.chdir(env.a)
    # 远端可达(develop 在), 但当前特性分支从未推送 —— ls-remote rc=0 且无 refs/heads/<branch>。
    _git(env.a, "checkout", "-b", "feat/new-branch")
    assert _git(env.origin, "for-each-ref", "--format=%(refname)", "refs/heads/") == "refs/heads/develop"
    ok, line = sync_mod.run_sync()
    assert not ok
    assert "远端 origin/feat/new-branch 不存在" in line
    assert "非离线" in line
    # 旧文案的两处误导都不能留: 「离线?」让人查网络, 「联网后重跑」让人空等。
    # 本地分支不需要推送 —— 也不要塞 push -u 指引(用户平时走 develop 同步)
    assert "离线?" not in line and "联网后重跑" not in line
    assert "push -u" not in line


def test_staged_overflow_refuses(env, monkeypatch):
    monkeypatch.chdir(env.a)
    bulk = env.a / "bulk"
    bulk.mkdir()
    for i in range(201):
        (bulk / f"f{i}.txt").write_text("x\n", encoding="utf-8")
    _git(env.a, "add", "-A")
    ok, line = sync_mod.run_sync()
    assert not ok
    assert "staged 201" in line and "add -A" in line  # ref 回退信号, 拒绝继续


def test_main_prints_one_line_contract(env, monkeypatch, capsys):
    monkeypatch.chdir(env.a)
    # 显式空表: main() 裸调会去读 pytest 自己的 sys.argv(2026-10-03 修 `argv or []` 带来的
    # 必然结果) —— 本用例测的是输出契约, 与 CLI 参数无关, 所以钉住动作入口。
    assert sync_mod.main([]) == 0
    assert capsys.readouterr().out.count("\n") == 1  # 成功恰好一行
    _push_remote_commit(env, "base.txt", "remote line\n")
    _commit_file(env.a, "base.txt", "my line\n", "local edit")
    assert sync_mod.main([]) == 1
    out = capsys.readouterr().out
    assert re.search(r"^同步失败需解决冲突 本地[0-9a-f]{8} 远端[0-9a-f]{8}", out)  # 约定模板
    assert len(out.strip().splitlines()) == 1  # 失败也是一行(原因 + 步骤都在行内)


# ------------------------------------------------------------------ CLI 参数入口(2026-10-03 缺陷回归)


def test_cli_flag_reaches_main_without_running_sync(env, monkeypatch, capsys):
    """`main()` 裸调(= CLI 直跑)时参数必须能到达 —— 旧 `parse_args(argv or [])` 把 sys.argv
    整个丢掉, 于是 `sync.py --help` **真的同步一次**(冒烟闸门就在跑它)。

    判据: 裸调 + sys.argv 带 `--safety` → 只答探针, HEAD 不动。这条用例是"CLI 参数入口"的
    唯一守卫 —— 下面那条 main([]) 用例走的是显式空表, 覆盖不到 `argv or []` 这个形态。
    """
    monkeypatch.chdir(env.a)
    before = _git(env.a, "rev-parse", "HEAD")
    monkeypatch.setattr(sys, "argv", ["sync.py", "--safety"])
    assert sync_mod.main() == 0
    out = capsys.readouterr().out
    assert "action-without-args" in out
    assert _git(env.a, "rev-parse", "HEAD") == before  # 真的没跑同步


def test_cli_unknown_flag_exits_without_action(env, monkeypatch, capsys):
    """陌生参数必须 Exit(2), **绝不下沉到 run_sync()** —— 否则任何探活都会变成真同步。"""
    monkeypatch.chdir(env.a)
    before = _git(env.a, "rev-parse", "HEAD")
    monkeypatch.setattr(sys, "argv", ["sync.py", "--bogus"])
    with pytest.raises(SystemExit) as raised:
        sync_mod.main()
    assert raised.value.code == 2
    assert _git(env.a, "rev-parse", "HEAD") == before


def test_main_empty_list_still_is_the_action_entry(env, monkeypatch, capsys):
    """显式空表([])= 无参动作 —— 测试里裸调 main() 的入口语义不能被上面的修法改掉。"""
    monkeypatch.chdir(env.a)
    assert sync_mod.main([]) == 0
    assert capsys.readouterr().out.count("\n") == 1


# ------------------------------------------------------------------ 生成物冲突自动化解


def test_behind_dirty_overlap_generated_autoresolves(env, monkeypatch):
    """落后 + 脏重叠且重叠 = 生成物 → 自动丢弃本地那份 + 快进 + 重跑; 内容 == 生成结果。"""
    monkeypatch.chdir(env.a)
    _seed_generated_conflict(env, monkeypatch)
    ok, line = sync_mod.run_sync()
    assert ok and "自动重跑生成物" in line
    assert (env.a / "gen" / "a.md").read_text(encoding="utf-8") == _gen_content("gen/a.md")
    remote_tip = _git(env.a, "ls-remote", "origin", "develop").split()[0]
    assert _git(env.a, "rev-parse", "HEAD") == remote_tip


def test_behind_dirty_overlap_handwritten_refuses(env, monkeypatch):
    """落后 + 重叠含非生成物 → 仍失败; HEAD 与脏文件原样(现状回归)。"""
    monkeypatch.chdir(env.a)
    _install_fake_generator(env, monkeypatch)
    (env.a / "base.txt").write_text("my edit" + NL, encoding="utf-8")
    _push_remote_commit(env, "base.txt", "remote edit" + NL)
    before = _git(env.a, "rev-parse", "HEAD")
    ok, line = sync_mod.run_sync()
    assert not ok and "重叠" in line
    assert sync_mod.is_dirty_block(line)
    assert _git(env.a, "rev-parse", "HEAD") == before
    assert (env.a / "base.txt").read_text(encoding="utf-8") == "my edit" + NL


def test_diverged_conflict_generated_autoresolves(env, monkeypatch):
    """分叉冲突仅在生成物 → 自动解决; 零 merge commit(线性); 内容 == 生成结果。"""
    monkeypatch.chdir(env.a)
    _seed_generated_conflict(env, monkeypatch)
    _commit_file(env.a, "gen/a.md", _gen_content("gen/a.md"), "local regen")
    ok, line = sync_mod.run_sync()
    assert ok and "自动重跑生成物" in line
    assert _git(env.a, "rev-list", "--merges", "--count", "HEAD") == "0"
    assert (env.a / "gen" / "a.md").read_text(encoding="utf-8") == _gen_content("gen/a.md")
    remote_tip = _git(env.a, "ls-remote", "origin", "develop").split()[0]
    assert _git(env.a, "rev-list", "--count", f"{remote_tip}..HEAD") == "1"


def test_diverged_conflict_handwritten_rolls_back(env, monkeypatch):
    """分叉冲突含手写文件 → 回滚; 失败行逐字不变(现状回归)。"""
    monkeypatch.chdir(env.a)
    _install_fake_generator(env, monkeypatch)
    _commit_file(env.a, "base.txt", "my line" + NL, "local edit")
    before = _git(env.a, "rev-parse", "HEAD")
    _push_remote_commit(env, "base.txt", "remote line" + NL)
    ok, line = sync_mod.run_sync()
    assert not ok
    assert re.search(r"需解决冲突 本地[0-9a-f]{8} 远端[0-9a-f]{8}", line)
    assert "已自动回滚" in line
    assert _git(env.a, "rev-parse", "HEAD") == before
    assert not (env.a / ".git" / "rebase-merge").exists()
    assert not (env.a / ".git" / "rebase-apply").exists()


def test_autoresolve_whitelist_unavailable_refuses(env, monkeypatch):
    """白名单取不到(--list 非 0) → 失败; 仓库状态与跑之前一致。"""
    monkeypatch.chdir(env.a)
    _seed_generated_conflict(env, monkeypatch, list_ok=False)
    before = _git(env.a, "rev-parse", "HEAD")
    before_bytes = (env.a / "gen" / "a.md").read_bytes()
    ok, line = sync_mod.run_sync()
    assert not ok and "重叠" in line
    assert _git(env.a, "rev-parse", "HEAD") == before
    assert (env.a / "gen" / "a.md").read_bytes() == before_bytes


def test_autoresolve_regen_failure_rolls_back(env, monkeypatch):
    """重跑 rc≠0 → 失败; 仓库状态与跑之前一致。"""
    monkeypatch.chdir(env.a)
    _seed_generated_conflict(env, monkeypatch, regen_ok=False)
    before = _git(env.a, "rev-parse", "HEAD")
    before_bytes = (env.a / "gen" / "a.md").read_bytes()
    ok, line = sync_mod.run_sync()
    assert not ok and "重叠" in line
    assert _git(env.a, "rev-parse", "HEAD") == before
    assert (env.a / "gen" / "a.md").read_bytes() == before_bytes


def test_autoresolve_check_red_refuses(env, monkeypatch):
    """自证红(--check 非 0) → 失败; 仓库状态与跑之前一致(预检即在改动前拦下)。"""
    monkeypatch.chdir(env.a)
    _seed_generated_conflict(env, monkeypatch, check_ok=False)
    before = _git(env.a, "rev-parse", "HEAD")
    before_bytes = (env.a / "gen" / "a.md").read_bytes()
    ok, line = sync_mod.run_sync()
    assert not ok and "重叠" in line
    assert _git(env.a, "rev-parse", "HEAD") == before
    assert (env.a / "gen" / "a.md").read_bytes() == before_bytes


def test_autoresolve_step_says_discarded(env, monkeypatch):
    """生成物自动化解: 本地那份是**被丢弃后重跑**的 —— 步骤行必须说明, 否则读的人以为改动还在。"""
    monkeypatch.chdir(env.a)
    _seed_generated_conflict(env, monkeypatch)
    old = _git(env.a, "rev-parse", "HEAD")[:8]
    steps: list[str] = []
    ok, line = sync_mod.run_sync(steps)
    new = re.match(r"^同步成功 ([0-9a-f]{8}) 自动重跑生成物 1 处$", line).group(1)
    assert ok and steps == [f"同步: 远端领先 1 笔 · 重叠 1 处全在生成物 → 丢弃本地那份后快进 {old}→{new}"]


def test_main_prints_steps_above_result(env, monkeypatch, capsys):
    """入口的顺序: 步骤行在上面, 结果行压尾(结果行才是要贴进回复 / 档案的那个值)。"""
    monkeypatch.chdir(env.a)
    _commit_file(env.a, "a-only.txt", "a\n", "local work")
    _push_remote_commit(env, "b.txt", "b\n")
    assert sync_mod.main([]) == 0
    lines = capsys.readouterr().out.strip().splitlines()
    assert len(lines) == 2 and lines[0].startswith("同步: ") and lines[1].startswith("同步成功 ")


def test_diverged_new_generated_path_autoresolves(env, monkeypatch):
    """issue 26-11-01-2140 的最小复现: 远端新基引入**本地 tip 树里不存在**的新生成物路径, 本地又有
    与生成物重叠的提交。旧代码重跑后只 add 冲突集: 新路径件被重跑改成未暂存修改(MM),
    `rebase --continue` 被 git 拒绝 → 整体 abort → 失败行只有一句「需解决冲突」。
    修后: add 面与改动面对齐, 自动化解成功且新路径件被重跑结果**入库**(不留在工作区脏着)。
    """
    monkeypatch.chdir(env.a)
    # 本地 tip: 只有 gen/a.md; 远端新基额外引入 gen/b/arc.md(本地 tip 树里不存在的新生成物路径)
    _seed_generated_conflict(env, monkeypatch, paths=("gen/a.md", "gen/b/arc.md"))
    _push_remote_commit(env, "gen/b/arc.md", "remote" + NL)
    _commit_file(env.a, "gen/a.md", _gen_content("gen/a.md"), "local regen")
    ok, line = sync_mod.run_sync()
    assert ok and "自动重跑生成物" in line, line
    assert _git(env.a, "rev-list", "--merges", "--count", "HEAD") == "0"  # 线性
    assert (env.a / "gen" / "a.md").read_text(encoding="utf-8") == _gen_content("gen/a.md")
    # 关键回归: 新生成物路径的件被重跑并入库, 内容 == 生成结果, 工作区干净
    assert (env.a / "gen" / "b" / "arc.md").read_text(encoding="utf-8") == _gen_content("gen/b/arc.md")
    assert _git(env.a, "status", "--porcelain", "-uall") == ""  # 不留 MM / 未跟踪残留


def test_conflict_failure_line_lists_conflicts(env, monkeypatch):
    """失败行观测面(同 issue): 冲突清单直接进失败行 —— 旧行不带路径, 全生成物冲突被误判成
    手写件冲突, 要人工 merge-tree 探测才能认出。这里钉非生成物冲突的形态: 给出路径。"""
    monkeypatch.chdir(env.a)
    _install_fake_generator(env, monkeypatch)
    _commit_file(env.a, "base.txt", "my line" + NL, "local edit")
    _push_remote_commit(env, "base.txt", "remote line" + NL)
    ok, line = sync_mod.run_sync()
    assert not ok
    assert re.search(r"需解决冲突 本地[0-9a-f]{8} 远端[0-9a-f]{8}", line)  # 约定模板前缀不变
    assert "已自动回滚" in line and "手动合流" in line
    assert "冲突含非生成物" in line and "base.txt" in line  # 冲突清单进了失败行
    assert NL not in line  # 仍是一行


def test_autoresolve_is_idempotent(env, monkeypatch):
    """化解成功后重跑 sync → 已同步(幂等)。"""
    monkeypatch.chdir(env.a)
    _seed_generated_conflict(env, monkeypatch)
    ok1, line1 = sync_mod.run_sync()
    assert ok1 and "自动重跑生成物" in line1
    ok2, line2 = sync_mod.run_sync()
    assert ok2 and line2.startswith("已同步 ")


# ------------------------------------------------------------------ 危险操作前静默备份(计划 26-12-14-2136)
def _install_backup_probe(a: Path, marker: Path, rc: int = 0) -> None:
    """在临时 clone 的工作树根放一个假 backup.py: 打印噪声(应被吞)+ 把执行痕迹写进 marker。

    路径必须是 ``<真实工作树根>/.commands/git/scripts/backup.py`` —— 若 sync 用 ``__file__``
    拼路径(快照自举后指向仓库外临时副本), 这里放的探针不会被命中, marker 不会出现。
    ``rc`` 让探针可以非 0 退出, 覆盖「backup 失败静默跳过」这条承诺。
    """
    d = a / ".commands" / "git" / "scripts"
    d.mkdir(parents=True, exist_ok=True)
    (d / "backup.py").write_text(
        "import sys\n"
        "print('BACKUP-STDOUT-NOISE')\n"
        "print('BACKUP-STDERR-NOISE', file=sys.stderr)\n"
        f"from pathlib import Path\nPath({str(marker)!r}).write_text('ran', encoding='utf-8')\n"
        f"raise SystemExit({rc})\n",
        encoding="utf-8",
    )


def test_sync_without_bank_config_never_calls_backup(env, monkeypatch, capsys):
    """无 backup.bankPath 配置的 clone: sync 输出契约逐字不变, backup.py 绝不被调用(完全无感)。"""
    monkeypatch.chdir(env.a)
    assert run_capture(["git", "config", "--local", "--get", "backup.bankPath"], cwd=env.a).returncode != 0
    marker = env.tmp / "backup-ran-none.marker"
    _install_backup_probe(env.a, marker)  # 探针在, 但未配置 -> 不该被触发

    ok, line = sync_mod.run_sync()
    assert ok and re.match(r"^已同步 [0-9a-f]{8}$", line)
    assert not marker.exists(), "无配置时绝不调用 backup.py"

    # main() 输出契约: 恰好一行结果, 无备份噪声
    assert sync_mod.main([]) == 0
    out = capsys.readouterr().out
    assert re.match(r"^已同步 [0-9a-f]{8}\n$", out)
    assert "BACKUP-" not in out


def test_sync_with_bank_config_calls_backup_silently(env, monkeypatch, capsys):
    """已配置 backup.bankPath 的 clone: sync 输出契约仍逐字不变, backup 静默执行过(marker 证明)。"""
    monkeypatch.chdir(env.a)
    _git(env.a, "config", "--local", "backup.bankPath", str(env.tmp / "bank.git"))
    marker = env.tmp / "backup-ran-yes.marker"
    _install_backup_probe(env.a, marker)

    steps: list[str] = []
    ok, line = sync_mod.run_sync(steps)
    assert ok and re.match(r"^已同步 [0-9a-f]{8}$", line)  # 结果行逐字不变
    assert marker.read_text(encoding="utf-8") == "ran", "已配置时 backup.py 必须被真正执行过"

    # 输出契约(经 main 验证): 恰好一行结果, backup 的 stdout/stderr 噪声不得污染
    assert sync_mod.main([]) == 0
    out = capsys.readouterr().out
    assert out.count("\n") == 1
    assert re.match(r"^已同步 [0-9a-f]{8}\n$", out)
    assert "BACKUP-" not in out


def test_backup_failure_is_silent(env, monkeypatch, capsys):
    """已配置但 backup.py 非 0 退出 + 双流噪声: 静默跳过, sync 结果行与退出码逐字不变。

    守 `_silent_backup` docstring 的核心承诺 —— 失败也绝不污染输出、绝不改退出码。若实现误加
    check=True(非 0 即抛)或把子进程 stdout/stderr 透出, 这条用例会立刻拦住(旧的恒成功探针做不到)。
    """
    monkeypatch.chdir(env.a)
    _git(env.a, "config", "--local", "backup.bankPath", str(env.tmp / "bank.git"))
    marker = env.tmp / "backup-ran-fail.marker"
    _install_backup_probe(env.a, marker, rc=7)  # 非 0 退出, stdout/stderr 都打噪声

    assert sync_mod.main([]) == 0
    captured = capsys.readouterr()
    assert re.match(r"^已同步 [0-9a-f]{8}\n$", captured.out)  # 仍逐字单行, 退出码不变
    assert "BACKUP-" not in captured.out and "BACKUP-" not in captured.err  # 双流噪声都不得透出
    assert marker.read_text(encoding="utf-8") == "ran", "backup.py 必须被真正执行过"


# ------------------------------------------------------------------ 开工 venv 路径自愈(2026-12-17)
def _install_heal_probe(a: Path, marker: Path, argv_log: Path, rc: int = 0) -> None:
    """在临时 clone 工作树根放一个假 heal_venv.py: 打印噪声(应被吞)+ 写执行痕迹 marker +
    把收到的 argv 写进 argv_log(验证 --root 指向真实工作树根) + 可配非 0 退出。
    路径必须是 ``<真实工作树根>/.commands/env/scripts/heal_venv.py`` —— 若 sync 用 ``__file__``
    拼路径(快照自举后指向仓库外), 探针不会被命中。用 sys.executable 跑, 故探针用纯标准库。
    """
    d = a / ".commands" / "env" / "scripts"
    d.mkdir(parents=True, exist_ok=True)
    (d / "heal_venv.py").write_text(
        "import sys\n"
        "from pathlib import Path\n"
        "print('HEAL-STDOUT-NOISE')\n"
        "print('HEAL-STDERR-NOISE', file=sys.stderr)\n"
        f"Path({str(marker)!r}).write_text('ran', encoding='utf-8')\n"
        f"Path({str(argv_log)!r}).write_text(repr(sys.argv[1:]), encoding='utf-8')\n"
        f"raise SystemExit({rc})\n",
        encoding="utf-8",
    )


def test_sync_heal_script_absent_is_noop(env, monkeypatch, capsys):
    """无 heal_venv.py: sync 输出契约逐字不变、不报错(老 clone / 精简仓没有 env 包)。"""
    monkeypatch.chdir(env.a)
    assert not (env.a / ".commands" / "env" / "scripts" / "heal_venv.py").exists()
    ok, line = sync_mod.run_sync()
    assert ok and re.match(r"^已同步 [0-9a-f]{8}$", line)
    assert sync_mod.main([]) == 0
    assert re.match(r"^已同步 [0-9a-f]{8}\n$", capsys.readouterr().out)


def test_sync_calls_heal_silently_with_root(env, monkeypatch, capfd):
    """heal 脚本存在: 静默执行过(marker)+ argv 带 --root <真实工作树根>, 输出契约逐字不变。

    F5: 用 capfd 而非 capsys —— 子进程对 fd 1/2 的噪声只有 capfd 观测得到。
    """
    monkeypatch.chdir(env.a)
    marker = env.tmp / "heal-ran.marker"
    argv_log = env.tmp / "heal-argv.txt"
    _install_heal_probe(env.a, marker, argv_log)

    steps: list[str] = []
    ok, line = sync_mod.run_sync(steps)
    assert ok and re.match(r"^已同步 [0-9a-f]{8}$", line)  # 结果行逐字不变
    assert marker.read_text(encoding="utf-8") == "ran", "heal_venv.py 必须被真正静默执行过"
    argv = argv_log.read_text(encoding="utf-8")
    assert "--root" in argv and "--quiet" in argv
    assert str(env.a.resolve()).replace("\\", "/").lower() in argv.replace("\\", "/").lower()

    assert sync_mod.main([]) == 0
    captured = capfd.readouterr()  # F5: fd 级捕获, 子进程噪声不得透出
    out = captured.out
    assert re.match(r"^已同步 [0-9a-f]{8}\n$", out)
    assert "HEAL-" not in out and "HEAL-" not in captured.err


def test_heal_failure_or_noise_is_silent(env, monkeypatch, capfd):
    """heal 非 0 退出 + 双流噪声: 静默跳过, 结果行与退出码逐字不变(误加 check=True / 透出 stderr 都拦住)。

    F5: 用 capfd —— capsys 抓不到子进程 fd 级 stderr 透出, 换 capfd 才真正守得住。
    """
    monkeypatch.chdir(env.a)
    marker = env.tmp / "heal-ran-fail.marker"
    argv_log = env.tmp / "heal-argv-fail.txt"
    _install_heal_probe(env.a, marker, argv_log, rc=9)

    assert sync_mod.main([]) == 0
    captured = capfd.readouterr()  # F5: fd 级捕获, 子进程 stderr 噪声不得透出
    assert re.match(r"^已同步 [0-9a-f]{8}\n$", captured.out)  # 仍逐字单行, 退出码不变
    assert "HEAL-" not in captured.out and "HEAL-" not in captured.err  # 双流噪声不得透出
    assert marker.read_text(encoding="utf-8") == "ran", "失败探针也必须被真正执行过"


def test_heal_timeout_is_silent(env, monkeypatch, capfd):
    """r2-N1: _silent_venv_heal 的 TimeoutExpired 静默跳过分支 —— 超时绝不阻断开工。

    补 subprocess.run 抛超时的守阵: 该 except 被删/漏捕获会让 traceback 冒出,
    击穿「自愈绝不阻断开工」契约。结果行逐字不变、退出码 0、fd 级零噪声。
    """
    monkeypatch.chdir(env.a)
    _install_heal_probe(env.a, env.tmp / "heal-timeout.marker", env.tmp / "heal-timeout-argv.txt")

    real_run = sync_mod.subprocess.run

    def timeout_run(argv, *a, **k):
        # 只对 heal 脚本调用抛超时; git 探测等其他 subprocess 调用走真实实现。
        if any("heal_venv.py" in str(x) for x in (argv or [])):
            raise subprocess.TimeoutExpired(["uv", "sync"], 900)
        return real_run(argv, *a, **k)

    monkeypatch.setattr(sync_mod.subprocess, "run", timeout_run)
    assert sync_mod.main([]) == 0
    captured = capfd.readouterr()
    assert re.match(r"^已同步 [0-9a-f]{8}\n$", captured.out)  # 结果行逐字不变
    assert "Traceback" not in captured.err and "Timeout" not in captured.err  # 异常不外泄


# ------------------------------------------------------------------ 选择映射撞车裁决(S6/D7, 同 rebase 管线)
MAP_TF = "tests/unit/test_map.py"


def _install_map_scripts(env) -> None:
    """把真实 S3 纯函数脚本复制进临时仓 —— 裁决走真代码, 不在测试里另写一套合并逻辑。"""
    src = REPO_ROOT / "scripts"
    dst = env.a / "scripts"
    dst.mkdir(exist_ok=True)
    for name in ("collect_test_selection_map.py", "aggregate_test_context_lines.py", "test_selection.py"):
        shutil.copy(src / name, dst / name)


def _map_text(fp: list[str], ts: str, base: str, digest: str) -> str:
    entry = {
        "platform_footprints": {"win32": fp},
        "platform_ts": {"win32": ts},
        "base_commit": base,
        "test_file_hash": digest,
    }
    return json.dumps({"schema_version": 1, "test_files": {MAP_TF: entry}})


def _seed_map_base(env, monkeypatch) -> None:
    """base 提交带一份映射 + 假生成器(白名单/自证), 后续两侧各自改同一行制造冲突。"""
    monkeypatch.chdir(env.a)
    _install_map_scripts(env)
    target = env.a / sync_mod.SELECTION_MAP_REL
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(_map_text(["src/base.py"], "2026-01-01T00:00:00Z", "b0", "h0"), encoding="utf-8")
    _git(env.a, "add", "-A")
    _git(env.a, "commit", "-m", "base map")
    _git(env.a, "push", "origin", "develop")
    _install_fake_generator(env, monkeypatch)  # 收尾 _regen/_self_check 仍需生成物白名单


def _push_remote_files(env, files: dict[str, str], msg: str = "remote") -> None:
    """第二个工作仓 b: 一个远端提交同时改多文件并推送。"""
    b = env.tmp / "b"
    if not b.exists():
        _git(env.tmp, "clone", "-b", "develop", env.origin.name, "b")
        _git(b, "config", "user.email", "t@t")
        _git(b, "config", "user.name", "t")
    for name, content in files.items():
        target = b / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
    _git(b, "add", "-A")
    _git(b, "commit", "-m", msg)
    _git(b, "push", "origin", "develop")


def _assert_no_rebase_left(repo: Path) -> None:
    assert not (repo / ".git" / "rebase-merge").exists()
    assert not (repo / ".git" / "rebase-apply").exists()


def _local_map_edit(env, target: Path, fp: str = "src/local.py") -> None:
    target.write_text(_map_text([fp], "2026-02-01T00:00:00Z", "b2", "h2"), encoding="utf-8")
    _git(env.a, "add", "-A")
    _git(env.a, "commit", "-m", "local map edit")


def _remote_map_edit(env, fp: str = "src/remote.py") -> None:
    _push_remote_commit(env, sync_mod.SELECTION_MAP_REL,
                        _map_text([fp], "2026-03-01T00:00:00Z", "b3", "h3"), "remote map edit")


def test_diverged_selection_map_conflict_merges(env, monkeypatch):
    """两侧各改映射同一行 → 同通道裁决: 足迹并集 / ts=max / base 较老 / hash 取新, rebase 不阻塞。"""
    _seed_map_base(env, monkeypatch)
    target = env.a / sync_mod.SELECTION_MAP_REL
    _local_map_edit(env, target)
    _remote_map_edit(env)

    ok, line = sync_mod.run_sync()
    assert ok and "同步成功" in line, line
    assert "自动重跑生成物" not in line, "映射裁决不得计入生成物重跑: " + line
    assert "选择映射裁决 1 处" in line, line
    assert _git(env.a, "rev-list", "--merges", "--count", "HEAD") == "0"  # 线性, 无 merge commit
    data = json.loads(target.read_text(encoding="utf-8"))
    entry = data["test_files"][MAP_TF]
    assert set(entry["platform_footprints"]["win32"]) == {"src/local.py", "src/remote.py"}
    assert entry["platform_ts"]["win32"] == "2026-03-01T00:00:00Z"  # ts=max
    assert entry["base_commit"] == "b2"  # 较老采集侧(ts=02-01)
    assert entry["test_file_hash"] == "h3"  # hash 冲突取 ts 新侧(03-01)
    status = _git(env.a, "status", "--porcelain", "-uall")
    tracked = [line for line in status.splitlines() if "__pycache__" not in line]  # 导入纯函数会落 pyc
    assert tracked == [], status  # 裁决结果已入库, 工作区无残留改动


def test_diverged_selection_map_corrupt_side_fails_closed(env, monkeypatch):
    """一侧坏 JSON → 写 schema 无效映射(消费端 fail-closed), rebase 照常完成不阻塞。"""
    _seed_map_base(env, monkeypatch)
    target = env.a / sync_mod.SELECTION_MAP_REL
    _local_map_edit(env, target)
    _push_remote_commit(env, sync_mod.SELECTION_MAP_REL, "{not json", "corrupt map edit")

    ok, line = sync_mod.run_sync()
    assert ok and "同步成功" in line, line  # 损坏侧不阻塞 rebase
    assert "自动重跑生成物" not in line and "选择映射裁决 1 处" in line
    data, warning = sel.load_map(str(target))
    assert warning and not data["test_files"]  # schema 无效 → 消费端拒收
    decision = sel.decide(data, str(env.a), enabled=True, map_warning=warning, changed_override=[])
    assert decision["mode"] == "full" and decision["drop_baseline_slice"] is False
    _assert_no_rebase_left(env.a)


def test_diverged_selection_map_missing_stage_side_invalid(env, monkeypatch):
    """映射仅一侧存在(modify/delete) → git show 缺一侧 → 写无效映射, rebase 照常完成。"""
    _seed_map_base(env, monkeypatch)
    target = env.a / sync_mod.SELECTION_MAP_REL
    _git(env.a, "rm", sync_mod.SELECTION_MAP_REL)
    _git(env.a, "commit", "-m", "delete map")
    _remote_map_edit(env)

    ok, line = sync_mod.run_sync()
    assert ok and "同步成功" in line, line
    assert "自动重跑生成物" not in line and "选择映射裁决 1 处" in line
    data = json.loads(target.read_text(encoding="utf-8"))
    assert data == sync_mod.INVALID_SELECTION_MAP
    data_loaded, warning = sel.load_map(str(target))
    assert warning and not data_loaded["test_files"]
    _assert_no_rebase_left(env.a)


def test_diverged_selection_map_collector_import_fails(env, monkeypatch):
    """collector 不可导入 → 写无效映射(fail-closed), rebase 照常完成不阻塞。"""
    _seed_map_base(env, monkeypatch)
    target = env.a / sync_mod.SELECTION_MAP_REL
    _local_map_edit(env, target)
    _remote_map_edit(env)
    monkeypatch.setitem(sys.modules, "collect_test_selection_map", None)  # import 抛 ImportError

    ok, line = sync_mod.run_sync()
    assert ok and "同步成功" in line, line
    assert "自动重跑生成物" not in line and "选择映射裁决 1 处" in line
    data = json.loads(target.read_text(encoding="utf-8"))
    assert data == sync_mod.INVALID_SELECTION_MAP
    _assert_no_rebase_left(env.a)


def test_diverged_selection_map_only_ignores_generator(env, monkeypatch):
    """纯映射撞车不受生成物白名单 / 重跑 / 自证约束: 生成器全挂也照常完成。"""
    _seed_map_base(env, monkeypatch)
    target = env.a / sync_mod.SELECTION_MAP_REL
    _local_map_edit(env, target)
    _remote_map_edit(env)
    _install_fake_generator(env, monkeypatch, list_ok=False, regen_ok=False, check_ok=False)

    ok, line = sync_mod.run_sync()
    assert ok and "同步成功" in line, line
    assert "自动重跑生成物" not in line and "选择映射裁决 1 处" in line
    data = json.loads(target.read_text(encoding="utf-8"))
    entry = data["test_files"][MAP_TF]
    assert set(entry["platform_footprints"]["win32"]) == {"src/local.py", "src/remote.py"}
    _assert_no_rebase_left(env.a)


def test_diverged_selection_map_plus_generated_merges(env, monkeypatch):
    """映射 + 白名单生成物同轮冲突 → 映射裁决与生成物重跑一起落库。"""
    _seed_map_base(env, monkeypatch)
    _commit_file(env.a, "gen/a.md", "stale" + NL, "add gen base")
    _git(env.a, "push", "origin", "develop")
    target = env.a / sync_mod.SELECTION_MAP_REL
    target.write_text(_map_text(["src/local.py"], "2026-02-01T00:00:00Z", "b2", "h2"), encoding="utf-8")
    (env.a / "gen" / "a.md").write_text("local gen" + NL, encoding="utf-8")
    _git(env.a, "add", "-A")
    _git(env.a, "commit", "-m", "local map+gen edit")
    _push_remote_files(env, {
        sync_mod.SELECTION_MAP_REL: _map_text(["src/remote.py"], "2026-03-01T00:00:00Z", "b3", "h3"),
        "gen/a.md": "remote gen" + NL,
    }, "remote map+gen edit")

    ok, line = sync_mod.run_sync()
    assert ok and "同步成功" in line, line
    assert "自动重跑生成物 1 处" in line and "选择映射裁决 1 处" in line
    assert _git(env.a, "rev-list", "--merges", "--count", "HEAD") == "0"
    data = json.loads(target.read_text(encoding="utf-8"))
    entry = data["test_files"][MAP_TF]
    assert set(entry["platform_footprints"]["win32"]) == {"src/local.py", "src/remote.py"}
    assert (env.a / "gen" / "a.md").read_text(encoding="utf-8") == _gen_content("gen/a.md")
    assert _git(env.a, "show", "HEAD:gen/a.md") == _gen_content("gen/a.md").strip()
    status = _git(env.a, "status", "--porcelain", "-uall")
    tracked = [s for s in status.splitlines() if "__pycache__" not in s]
    assert tracked == [], status
    _assert_no_rebase_left(env.a)


def test_diverged_selection_map_plus_handwritten_rolls_back(env, monkeypatch):
    """映射 + 手写非白名单文件同轮冲突 → 整体回滚, 工作树与 HEAD 恢复原样。"""
    _seed_map_base(env, monkeypatch)
    target = env.a / sync_mod.SELECTION_MAP_REL
    local_map = _map_text(["src/local.py"], "2026-02-01T00:00:00Z", "b2", "h2")
    target.write_text(local_map, encoding="utf-8")
    (env.a / "base.txt").write_text("local handwritten" + NL, encoding="utf-8")
    _git(env.a, "add", "-A")
    _git(env.a, "commit", "-m", "local map+handwritten edit")
    before = _git(env.a, "rev-parse", "HEAD")
    _push_remote_files(env, {
        sync_mod.SELECTION_MAP_REL: _map_text(["src/remote.py"], "2026-03-01T00:00:00Z", "b3", "h3"),
        "base.txt": "remote handwritten" + NL,
    }, "remote map+handwritten edit")

    ok, line = sync_mod.run_sync()
    assert not ok
    assert "冲突含非生成物" in line and "base.txt" in line, line
    assert _git(env.a, "rev-parse", "HEAD") == before
    assert target.read_text(encoding="utf-8") == local_map
    assert (env.a / "base.txt").read_text(encoding="utf-8") == "local handwritten" + NL
    _assert_no_rebase_left(env.a)
