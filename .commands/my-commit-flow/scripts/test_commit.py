"""commit.py 守阵 —— 编排合一 + 一行输出契约。fake 为主、真 git 冒烟为 0:
编排 / 消息机检 / 暂存分流 / 切片 / 复跑扩面 / 评审边界 / 远端前移 rebase / 同文件冲突回滚 /
ref 核对 / kb.gate 契约均由包内 `_fake_git.ScriptedGit` 与 `_fake_kb_gate` 脚本化接缝驱动
(不碰生产逻辑); my-commit-flow 唯一真 git 冒烟是
`test_sync.py::test_diverged_conflict_rolls_back`(写状态拒绝 + 回滚, 跑真 git 临时仓库;
外部依赖闸门 / push 在编排语义用例里替身; 见 2026-10-04 提交先行节)。

## 测试计划
- test_stage_plan_*                       暂存计划: 全量 / 子集(omitted 去重可见) / 拒批量 / 红线 / 空改动
                                          (红线 glob 口径 2026-11-17 S4: 嵌套/带后缀仍拦, 裸串=精确)
                                          F-14: 红线检查面 = 已暂存 + 本轮传入; 子集模式下索引里的
                                          红线文件仍拒并提示先移出索引, 移出后放行(纯函数 + main 红绿)
                                          F-19: 红线面排除删除形态(已暂存删除 / 工作区删除),
                                          从仓库移除红线文件放行; 非删除形态仍拒(纯函数 + main 红绿)
- test_omitted_note_*                     子集提示按索引状态分组(issue 26-10-16-1523): 已暂存仍随整索引进本笔 / 未暂存不进本笔 / 示例截断且空组不列
- test_message_default_path               约定消息路径 = <root>/.git/COMMIT_MSG_AI.txt
- test_message_missing_fails_early        消息缺失 → 提交失败一行, 不碰 git 写操作
- test_full_commit_push_one_line          全流程无合流 → 零步骤行, 结果独占一行「提交推送成功 <hash>」; 消息文件消费即删
- test_staged_delete_skips_add            已暂存的删除: 逐路径 add 不再撞 pathspec 落空(issue 26-09-28-0128)
- test_unstaged_delete_uses_rm_cached     未暂存的删除: 工作区无而索引有 → rm --cached 登记删除(issue 26-09-28-0128)
- test_subset_note_matches_committed_content  ScriptedGit: 子集提示与提交面逐条对齐(已暂存组随整索引进本笔, 未暂存组不进本笔; issue 26-10-16-1523)
- test_sync_offline_after_commit_partial  提交先行: 同步失败(离线)在提交落稳之后 → 推送未完成, 退出码 0
- test_sync_conflict_line_passthrough     冲突类失败行原样透传(约定模板无缝拼接), 不再附死锁护栏
- test_remote_moved_rebases_before_push   ScriptedGit: 远端前移 → 提交后 rebase 保线性, 结果行报改写后的新 hash(上方留 rebase 步骤行)
- test_head_rewrite_trace_ends_at_result_hash  步骤链不变量: 链尾 == 结果行 hash · 相邻两步首尾相接 · 顺序在结果行上面
- test_remote_conflict_reports_partial    ScriptedGit: 同文件冲突 → 同步自报 rebase 自动回滚 → 提交成功(未推送) + 冲突模板(真回滚由 test_sync.py::test_diverged_conflict_rolls_back 守阵)
- test_post_rebase_gates_rerun_on_diverge ScriptedGit: rebase 合入远端 → 闸门复跑一轮(共两轮, 同一份清单)
- test_post_rebase_rerun_scans_remote_merged_kb
                                          S4-1(计划 26-11-09-0559): 远端合入的 KB 文件不产生本地 diff
                                          → 复跑 `<changed:>` 展开面必须扩到它(第一轮没有 / 第二轮有,
                                          闸门据此判红); 本批文件不被挤掉
- test_post_rebase_rerun_scans_non_kb_html
                                          S4-1 扩面补洞: 远端合入的 memory-bank 外 HTML 同样无本地
                                          diff → 第二轮 `<changed:**/*.html>` 能扫到; `<changed:
                                          memory-bank/**>` 不因它多扫(glob 自行收窄)
- test_post_rebase_rerun_falls_back_to_full_kb
                                          S4-1兜底(§01 底线 5): rebase 前后 diff 取不到 → memory-bank
                                          + 全仓 HTML 全量参与 `<changed:>` 展开 + 如实登记一行, 不静默漏扫
- test_post_rebase_rerun_hands_own_batch_to_kb_gate
                                          issue 26-12-12-1310: 复跑轮递给 kb.gate 的清单文件 = 本批(present)
                                          而非远端补集; 基线 env 两轮同值(提交前 HEAD); 清单文件/env 用完即清
- test_post_rebase_rerun_real_kb_gate_*  同 issue 的假闸门契约(ScriptedGit + `_fake_kb_gate`,
                                          不跑真 kb.gate 子进程): 远端改他人档案与不挂档案件 → 绿并推送 /
                                          远端没碰 KB → 绿并推送 / 本批新建的零事件档案复跑仍绿(守基线钉子) /
                                          落库后的本批档案被写坏且树净 → 复跑红不推送(假红对照, 红只可能来自清单通道);
                                          绿用例同时断言闸门跑了两轮、复跑轮清单 = 本批、基线 = 提交前 HEAD
- test_first_round_real_kb_gate_delete_only_batch_is_red_with_count
                                          纯删除批次首轮即红且指明「只有 N 个删除件」, 不再误报「未关联」
- test_first_round_real_kb_gate_keeps_non_ascii_path_in_list
                                          中文文件名: 非 ASCII 路径完整进清单/检查面, 绿并推送
- test_kb_gate_through_commands_engine_honours_batch_channel
                                          经命令引擎调用路(run_capture 接缝桩): 清单文件 + 基线钉子两条通道随 env 透传
- test_post_rebase_rerun_cleanup_survives_gate_crash
                                          复跑轮闸门执行抛异常: 清单文件 / 阶段标记 / 两条 env 仍清干净
- test_post_rebase_gate_red_blocks_push   ScriptedGit: 复跑红 → 推送未完成 + 修复指引, 不推送, 登记评审边界行(未过措辞)
- test_post_rebase_gate_dirty_amends      ScriptedGit: 复跑的 fmt 类闸门又改文件 → amend 折进未推送 tip
- test_post_rebase_pack_changed_leaves_hint ScriptedGit: 合流改动了本包 → 登记一行「仍按启动版本运行, 重跑以采用新版本」
- test_gate_failure_blocks_commit         闸门红 → 提交失败 + 闸门名 + 失败输出, 不产生提交
- test_push_failure_is_partial            推送未完成 → 退出码仍 0 + 补推提示; 消息文件照常消费
- test_no_push_skips_sync_and_push        --no-push 不同步不推送(离线可用), 一行注明未推送
- test_warn_lines_note_on_success         warn_lines 命中 → 成功路径附一行 WARN:(唯一例外, D5)
- test_message_kept_on_commit_fail        git commit 失败 → 消息文件保留
- test_message_kept_on_verify_fail        ref 核对失败且 HEAD 消息与文件不匹配(ref 真丢) → 消息文件保留
- test_message_consumed_on_verify_fail_when_head_matches
                                          ref 核对失败但 HEAD 消息与文件一致( packed-refs 滞后类误报,
                                          2026-10-07 实证) → 提交已落稳, 照常消费不留残骸
- test_stale_message_residue_swept_at_entry
                                          入口残留扫描: 约定消息文件内容 == HEAD 消息(已落库漏删残骸,
                                          树净形态) → 删除 + 拒跑, 不产生新提交
- test_message_kept_when_nothing_to_commit
                                          树净且消息与 HEAD 不匹配(正常待提交消息) → 照旧拒绝, 文件保留
- test_clean_tree_ahead_routes_to_push        树净但本地领先远端(提交已落稳、只差推送, 2026-10-17 误读现场)
                                          → 拒跑行直送 ship.push, 不再读成「改动在别的 clone 或未保存」
- test_clean_tree_in_sync_reports_nothing_to_do
                                          树净且与远端一致 → 如实说「确实无事可做」
- test_clean_tree_offline_keeps_both_exits 取不到远端真值(离线) → 如实说「取不到」+ 两条出路都摆出来
- test_check_refs_pass_on_fresh_repo      ref 三处核对在干净仓库通过
- test_classify_form_pure                 停手形态分流纯函数: packed 落后 vs 分支指针被回退
- test_check_refs_packed_stale_autoheals  v5(2026-10-31): HEAD==refs/heads==loose、仅 packed 落后
                                          → 自动 git pack-refs --all 刷新并放行(ok=True);
                                          v7(2026-11-05)起成功自愈静默(无信息行)
- test_check_refs_packed_stale_passes_when_heal_fails
                                          v5 B 判据: pack-refs 刷不动也放行(loose==HEAD 为准);
                                          v7 起说明行默认静默, 仅 COMMAND_FLOW_DEBUG=1 可见
- test_check_refs_branch_rollback_routes_to_rollback_entry
                                          分支指针真被回退/丢失 → 仍送「分支 ref 被回退」条目
- test_msg_check_*                        提交消息机检纯函数面(计划 26-11-06-0124; 收口评审轮补 200 笔语料回测):
                                          BOM 剥离/非 UTF-8(a2)/乱码签名(a3)/gitmoji 三态(b1 缺/b2 非标准/
                                          VS16 通过/假名谚文走 b1)/旗类不被自动修拆坏/首行无中文(b4+明细截断)/
                                          标签口径(裸段落不催促(c2 已移除)/a5 全角警告/c5 实测无数字)/
                                          占位符(d1 强+行首 SLOT/句中引用放行/d1w 词面)/
                                          traceback+diff+空(d2/d3/d7)/d6 剪裁线/自动修(承接空格归一+补空行)/
                                          前导空行按入库形态/不可见字符与 # 行警告(a4w/d5)/白名单放行
- test_msg_allow_unknown_id_stops         msg_check_allow 未知 id/类型非法 → config STOP; 合法 id 不停(拍板 D5)
- test_message_review_blocks_commit       接线: 全英文消息 → 机检失败行+明细, 无新提交, 文件保留; 金丝雀钉检查点先于闸门
- test_message_review_explicit_file_also_checked
                                          接线: 显式 --message-file 同受检(拍板 D6), 自定义路径不删
- test_message_review_autofix_commits     接线: BOM+NBSP 承接位自动修后正常落库, HEAD 消息已归一, 修正留痕
- test_message_allow_escape               接线: msg_check_allow 放行 b4 → 全英文消息照常提交且零机检输出
- test_review_boundary_printed_for_handwritten_remote
                                          落点 2(计划 26-11-07-0201): ScriptedGit rebase 合入远端且含手写文件
                                          → 登记一行评审边界(远端 N 笔 / 路径 / 相交 M 数值正确)
- test_review_boundary_silent_when_remote_all_bookkeeping
                                          D3 不打条件: 远端改动全在记账类/生成物(gen_all --list 桩
                                          先入 base + tasks/ 前缀) → 不打提示行
- test_review_boundary_silent_when_remote_only_selection_map
                                          D9(26-12-22-0138): 远端仅提交自动采集的
                                          test-selection-map.json → 不打评审边界行
- test_review_boundary_intersection_marked 落点 2 相交标注: 远端两笔、其中 x.txt 与本批同一文件
                                          → N=2 且 M=1, 两条路径都在提示行
- test_commit_no_gate_reuse_forwards_env   --no-gate-reuse 只透传 COMMANDS_NO_GATE_REUSE=1, 闸门照跑
- test_commit_no_gate_reuse_argparse_accepted  静态钉面: 参数进 argparse 且旗标透传(main 直接吃参数)
- test_post_rebase_rerun_runs_same_gates   合流后步骤 6 复跑仍走同一批闸门命令(调度层不判缓存)
- test_commit_auto_attaches_generated_slice  S3b/F4: 改动面命中 test.full → full_gate_hit=True;
                                          报告 reused=False, 切片路径进 add 清单并随本笔落库
- test_commit_full_gate_reused_report_no_slice
                                          命令自己写 reused=True → 不落切片(未真跑 full)
- test_commit_slice_error_blocks_commit     S3b: SliceError 一行原因停手, git commit 前返回 1
- test_commit_prune_appends_deleted_to_stage  S2(26-12-11-1024): 新切片写盘后裁剪, 被删路径进 to_stage 走 rm --cached
- test_commit_reuse_round_skips_prune      S2: 复用轮(slice_path 空)零裁剪, 不打 prune 行
- test_commit_selective_report_skips_slice_and_prune  S5/D12: 报告 drop_baseline_slice=True →
                                          空 path + 零裁剪(选择化轮不落切片)
- test_commit_false_report_paths_land_slice_and_prune  旧报告(无字段)/collect(false) 走真 auto_attach:
                                          切片落盘 + prune 发生(模板缺位时用内嵌合成夹具)
- test_review_trace_gate_wired                         评审留痕提交闸门配置在本包内恒钉(auto=true/每次提交)
- test_review_trace_script_and_task_wired              跨包契约: 以 code-review 包目录判单拷, 包在位先断言
                                          check_review_trace.py 与 commands.toml 存在, 再核 review.trace 登记
- test_commit_missing_or_corrupt_report_passes_drop_false  缺报告/坏 JSON/非 dict → drop 传 False
- test_commit_prune_error_blocks_commit    S2: 裁剪 SliceError 一行原因停手, git commit 前返回 1
"""

from __future__ import annotations

import json
import os
import re
import sys
from pathlib import Path
from subprocess import CompletedProcess
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

import _pipeline as pipeline_mod  # noqa: E402
import commit as commit_mod  # noqa: E402
import msg_check as msg_check_mod  # noqa: E402
import push as push_mod  # noqa: E402
import sync as sync_mod  # noqa: E402
import verify_ref as verify_ref_mod  # noqa: E402
from _fake_git import FakeProc, ScriptedGit  # noqa: E402
from _pipeline import run_capture  # noqa: E402
from _ship_config import config_problems  # noqa: E402

PKG = Path(__file__).resolve().parent.parent
REPO_ROOT = Path(__file__).resolve().parents[3]
RED = ["*config.yml*", "*auto-qb-data/*"]  # 与真实 .my-commit-flow.toml 同款 glob 口径(2026-11-17 S4)


def _must_not_push(steps=None) -> None:
    raise AssertionError("不该走到推送")


def _patch_ok_flow(monkeypatch):
    """成功路径的外部替身: 同步齐平 / 闸门全过 / ref 一致 / 推送成功(镜像静默在 push 内)。"""
    monkeypatch.setattr(sync_mod, "run_sync", lambda steps=None: (True, "已同步 abcdef01"))
    monkeypatch.setattr(commit_mod, "run_gates", lambda hits, ctx: ([], [], 0))
    monkeypatch.setattr(commit_mod, "check_refs", lambda expect="": (True, []))
    monkeypatch.setattr(push_mod, "run_push", lambda steps=None: (True, "推送成功 abcdef01"))


# ------------------------------------------------------------------ fake 接缝夹具(计划 26-12-22-0428 D3/D9)
# 只替换 git 调用接缝与外部依赖(push/sync/gate/ref); commit.main 的暂存分流 / 消息机检 /
# 切片 / 步骤登记 / 输出契约全走生产代码。write-state 的拒绝/回滚由
# test_sync.py::test_diverged_conflict_rolls_back 真 git 冒烟守阵。
C0, C1, C2 = "a" * 40, "b" * 40, "c" * 40


def env_head(env) -> str:
    return env.g.head


def _fake_repo(tmp_path, monkeypatch, *, head: str = C0, staged=(), unstaged=(),
               responses=None, sync_result=None, push_result=None,
               check_refs_result=(True, []), tracked=("base.txt",), post_commit_dirty=()):
    """最小工作树 + 脚本化 git 接缝; 返回 SimpleNamespace(a, g, tmp)。"""
    a = tmp_path / "a"
    (a / ".git").mkdir(parents=True)
    (a / "base.txt").write_text("base\n", encoding="utf-8")
    monkeypatch.setenv("COMMAND_FLOW_PACK_DIR", str(PKG))
    monkeypatch.chdir(a)
    monkeypatch.setattr(commit_mod, "find_root", lambda: a)
    g = ScriptedGit(head=head, root=a.as_posix(), staged=staged, unstaged=unstaged, responses={
        "commit -F": "@HEAD:" + C1,
        "commit --amend --no-edit": "@HEAD:" + C2,
        "add": FakeProc(),
        "rm --cached": FakeProc(),
        **(responses or {}),
    })
    g.install(monkeypatch, commit_mod)
    committed = {"n": 0}
    real_respond = g.respond

    def _respond(args):
        shape = list(args)
        if shape and shape[0] == "git":
            shape = shape[1:]
        if shape[:2] in (("commit", "-F"), ("commit", "--amend", "--no-edit")):
            committed["n"] += 1
        return real_respond(args)

    g.respond = _respond

    def _changed_files(with_safety=False):
        # 产物面替代 git status: 提交前 = 声明清单 + 未跟踪新文件; 提交后树已净(真 git 语义),
        # 复跑闸门改脏由 post_commit_dirty 显式声明。
        if committed["n"]:
            return [], list(post_commit_dirty)
        st, un = list(staged), list(unstaged)
        for p in a.rglob("*"):
            if p.is_file() and ".git" not in p.parts:
                rel = p.relative_to(a).as_posix()
                if rel not in tracked and rel not in st and rel not in un:
                    un.append(rel)
        return st, un

    monkeypatch.setattr(commit_mod, "changed_files", _changed_files)
    monkeypatch.setattr(verify_ref_mod, "REPO", a)
    monkeypatch.setattr(verify_ref_mod, "BRANCH", "develop")
    monkeypatch.setattr(commit_mod, "check_refs", lambda expect="": check_refs_result)
    monkeypatch.setattr(commit_mod, "pack_touched", lambda *a: False)
    monkeypatch.setattr(sync_mod, "run_sync", sync_result or (lambda steps=None: (True, f"已同步 {C1[:8]}")))
    monkeypatch.setattr(push_mod, "run_push", push_result or (lambda steps=None: (True, "推送成功 " + C1[:8])))
    return SimpleNamespace(a=a, g=g, tmp=tmp_path)


def _fake_rebase_repo(tmp_path, monkeypatch, *, head: str = C2, remote_paths=("b.txt",),
                      remote_n: int = 1, merged_paths=(), diff_rc: int = 0,
                      ls_tree_paths=(), tracked=(), post_commit_dirty=(), unstaged=()):
    """合流复跑场景的脚本化 git 接缝: run_sync 改写假 HEAD, 并喂远端侧/合入面 diff。"""
    env = _fake_repo(tmp_path, monkeypatch, head=C0, post_commit_dirty=post_commit_dirty, unstaged=unstaged,
                     tracked=("base.txt",) + tuple(merged_paths) + tuple(ls_tree_paths) + tuple(tracked),
                     responses={
        ("merge-base",): lambda argv: FakeProc(
            "", "", 0 if "--is-ancestor" in argv and argv[3] == head else 1
        ) if "--is-ancestor" in argv else FakeProc("0" * 40 + "\n"),
        ("rev-list",): lambda argv: FakeProc(
            f"{remote_n}\n" if "--count" in argv else "d" * 40 + "\n"
        ),
        ("diff", "--name-only"): lambda argv: FakeProc(
            ("\n".join(merged_paths) if "--" in argv else "\n".join(remote_paths)) + "\n",
            "", diff_rc,
        ),
        ("ls-tree", "-r", "--name-only"): "\n".join(ls_tree_paths) + "\n",
    })

    def _sync(steps=None):
        env.g.head = head
        return True, f"已同步 {head[:8]}"

    monkeypatch.setattr(sync_mod, "run_sync", _sync)
    return env


def _write_msg(repo: Path, text: str = "✨ 测试") -> Path:  # 默认消息必须过机检(b4 首行要中文)
    msg = repo / ".git" / "COMMIT_MSG_AI.txt"
    msg.write_text(text, encoding="utf-8")
    return msg


# ------------------------------------------------------------------ 暂存计划(纯函数)


def test_stage_plan_full_changed():
    to_stage, omitted, refuse = commit_mod.resolve_stage_plan([], RED, ["src/a.py"], ["tests/t.py"])
    assert refuse is None and to_stage == ["src/a.py", "tests/t.py"] and omitted == []


def test_stage_plan_subset_reports_omitted():
    to_stage, omitted, refuse = commit_mod.resolve_stage_plan(["src/a.py"], RED, ["src/a.py", "src/b.py"], [])
    assert refuse is None and to_stage == ["src/a.py"] and omitted == ["src/b.py"]


def test_stage_plan_subset_omitted_dedup():
    """MM 文件(staged / unstaged 两份清单都在)在 omitted 里只算一次 ——
    旧口径按拼接清单取, 该文件会翻倍出现在计数与示例里(issue 26-10-16-1523 同族: 计数要可信)。"""
    to_stage, omitted, refuse = commit_mod.resolve_stage_plan(["src/a.py"], RED, ["src/b.py"], ["src/b.py"])
    assert refuse is None and to_stage == ["src/a.py"] and omitted == ["src/b.py"]


def test_omitted_note_splits_staged_and_unstaged():
    """子集提示按索引状态分组(issue 26-10-16-1523): 已暂存的仍会随整索引进本笔, 未暂存的不会 ——
    旧文案「未纳入」把两者混成"没进本笔", 与实际提交面相反。"""
    note = commit_mod.omitted_note(["a.py", "b.py", "c.py"], staged=["b.py"])
    assert "另有 3 个改动未参与 add" in note
    assert "已暂存 1 个(仍会随整索引进本笔: b.py)" in note
    assert "未暂存 2 个(不会进本笔: a.py、c.py)" in note
    assert "确认这是有意的" in note


def test_omitted_note_sample_truncated_and_single_group():
    """示例 3 个后省略; 某组为空时该组整段不出现(不打印「0 个」的空组)。"""
    note = commit_mod.omitted_note(["a", "b", "c", "d"], staged=["a", "b", "c", "d"])
    assert "已暂存 4 个(仍会随整索引进本笔: a、b、c…)" in note
    assert "未暂存" not in note


def test_stage_plan_bulk_refused():
    for token in ("-A", ".", "*"):
        _, _, refuse = commit_mod.resolve_stage_plan([token], RED, ["src/a.py"], [])
        assert refuse and "批量" in refuse


def test_stage_plan_red_lines_refused():
    _, _, refuse = commit_mod.resolve_stage_plan([], RED, ["config.yml"], ["src/a.py"])
    assert refuse and "config.yml" in refuse


def test_stage_plan_red_line_glob_hits_nested_and_suffixed_paths():
    # 红线覆盖不缩(R-1): glob 化后嵌套/带后缀形态仍拦 —— 拦截面从旧子串口径迁移零缩水
    _, _, refuse = commit_mod.resolve_stage_plan([], RED, ["backup/config.yml.old"], ["sub/auto-qb-data/state.json"])
    assert refuse and "config.yml.old" in refuse and "state.json" in refuse


def test_stage_plan_bare_string_red_is_exact_only():
    # 裸串条目 = 精确相等(旧前缀/子串双口径退役): 写红线时应显式写 glob
    _, _, refuse = commit_mod.resolve_stage_plan([], ["config.yml"], ["xconfig.yml"], ["a/config.yml.bak"])
    assert refuse is None


def test_stage_plan_nothing_to_commit():
    _, _, refuse = commit_mod.resolve_stage_plan([], RED, [], [])
    assert refuse and "没有可提交的改动" in refuse


def test_stage_plan_red_lines_in_staged_block_subset():
    """F-14 红: git commit 提交整个索引, 子集模式只查本轮传入会放过已暂存的红线文件。"""
    _, _, refuse = commit_mod.resolve_stage_plan(["src/a.py"], RED, ["config.yml", "src/a.py"], [])
    assert refuse and "config.yml" in refuse and "移出索引" in refuse


def test_stage_plan_red_lines_cleared_from_index_passes():
    """F-14 绿: 红线文件移出索引后, 同一子集提交放行。"""
    to_stage, _, refuse = commit_mod.resolve_stage_plan(["src/a.py"], RED, ["src/a.py"], ["src/b.py"])
    assert refuse is None and to_stage == ["src/a.py"]


def test_commit_subset_refuses_staged_red_line_and_allows_after_removal(tmp_path, monkeypatch, capsys):
    """F-14 行为级红绿(main 通道): 已暂存红线文件随子集提交必须拒且零 commit; 移出索引后放行。"""
    env = _fake_repo(tmp_path, monkeypatch, staged=["config.yml", "src/a.py"],
                     tracked=("base.txt", "config.yml", "src/a.py"))
    _patch_ok_flow(monkeypatch)
    monkeypatch.setattr(commit_mod._slice_auto, "auto_attach",
                        lambda **kw: (None, "[slice] 本批未触发 test.full 闸门, 不落切片"))
    (env.a / "config.yml").write_text("secret\n", encoding="utf-8")
    (env.a / "src").mkdir()
    (env.a / "src" / "a.py").write_text("x = 1\n", encoding="utf-8")
    _write_msg(env.a)
    assert commit_mod.main(["src/a.py"]) == 1
    out = capsys.readouterr().out
    assert "提交失败" in out and "config.yml" in out and "移出索引" in out
    assert env.g.count("commit", "-F") == 0

    # 红线文件移出索引(staged 不再含 config.yml), 同一子集放行
    monkeypatch.setattr(commit_mod, "changed_files", lambda with_safety=False: (["src/a.py"], []))
    _write_msg(env.a)
    assert commit_mod.main(["src/a.py"]) == 0
    assert env.g.count("commit", "-F") == 1


def test_stage_plan_staged_deleted_red_line_passes():
    """F19 绿: 删除形态的红线文件不进红线面; 同一路径非删除形态仍拒。"""
    to_stage, _, refuse = commit_mod.resolve_stage_plan(
        [], RED, ["config.yml", "src/a.py"], [], {"config.yml"}
    )
    assert refuse is None and to_stage == ["config.yml", "src/a.py"]
    _, _, refuse = commit_mod.resolve_stage_plan(["src/a.py"], RED, ["config.yml", "src/a.py"], [], set())
    assert refuse and "移出索引" in refuse


def test_commit_staged_deleted_red_line_passes(tmp_path, monkeypatch, capsys):
    """F19 行为级红绿(main 通道): 红线文件以删除形态暂存放行; 非删除形态仍拒且零新增 commit。"""
    env = _fake_repo(
        tmp_path, monkeypatch, staged=["config.yml", "src/a.py"],
        tracked=("base.txt", "config.yml", "src/a.py"),
        responses={"status --porcelain": "D  config.yml\n"},
    )
    _patch_ok_flow(monkeypatch)
    monkeypatch.setattr(commit_mod._slice_auto, "auto_attach",
                        lambda **kw: (None, "[slice] 本批未触发 test.full 闸门, 不落切片"))
    (env.a / "src").mkdir()
    (env.a / "src" / "a.py").write_text("x = 1\n", encoding="utf-8")
    _write_msg(env.a)
    assert commit_mod.main([]) == 0
    assert "红线文件不得提交" not in capsys.readouterr().out
    assert env.g.count("commit", "-F") == 1

    # 红对照: 同一红线文件以修改形态暂存(删除集合为空) -> 拒且零新增 commit
    monkeypatch.setattr(commit_mod, "deleted_paths", lambda: set())
    _write_msg(env.a)
    assert commit_mod.main([]) == 1
    assert "红线文件不得提交" in capsys.readouterr().out
    assert env.g.count("commit", "-F") == 1


def test_message_default_path(tmp_path):
    assert commit_mod.default_message_path(tmp_path) == tmp_path / ".git" / "COMMIT_MSG_AI.txt"


# ------------------------------------------------------------------ 提交消息机检(msg_check, 计划 26-11-06-0124)


def test_msg_check_bom_stripped_and_reported():
    r = msg_check_mod.review_text("\ufeff✨ 测试")  # 实测: git -F 不剥 BOM, 必须自己剥
    assert not r.violations and r.fixed and "BOM" in r.fixed[0]
    assert r.text == "✨ 测试"


def test_msg_check_non_utf8_reports_a2(tmp_path):
    p = tmp_path / "m.txt"
    p.write_bytes("中文".encode("gbk"))  # cmd echo 写出的形态; UTF-16LE 同样在 strict 解码处炸
    r = msg_check_mod.check_message_file(p)
    assert [vid for vid, _ in r.violations] == ["a2"] and r.text == ""


def test_msg_check_mojibake_signature_reports_a3():
    r = msg_check_mod.review_text("✨ 修复锟斤拷问题\n\n动机: 文本已损伤")
    assert any(vid == "a3" for vid, _ in r.violations)


def test_msg_check_gitmoji_missing_unknown_and_vs16():
    assert any(vid == "b1" for vid, _ in msg_check_mod.review_text("update stuff").violations)  # 纯文本开头
    assert any(vid == "b2" for vid, _ in msg_check_mod.review_text("🎯 中文概述").violations)  # 自造 emoji
    assert not [
        v for v in msg_check_mod.review_text("🗑️ 弃置过期文件").violations if v[0] in ("b1", "b2")
    ]  # 带 VS16 的 🗑️ 必须在标准集内通过
    # 假名/谚文/CJK 扩展 A 起首走 b1(补 gitmoji), 不给「不在标准集」的误导性 b2(收口评审 nit)
    assert [v[0] for v in msg_check_mod.review_text("テスト件名の確認").violations if v[0] in ("b1", "b2")] == ["b1"]


def test_msg_check_flag_emoji_not_autofixed():
    # 收口评审 major 回归锚: RI 旗对曾被 B3 拆成「🇨 🇳」写回文件 —— B3 只对已知 gitmoji 生效
    r = msg_check_mod.review_text("🇨🇳 中文概述")
    assert r.fixed == [] and r.text == "🇨🇳 中文概述"
    assert any(vid == "b2" for vid, _ in r.violations)  # 未知 emoji 走 b2 硬拦重写, 不代改


def test_msg_check_subject_no_cjk_reports_b4():
    assert any(vid == "b4" for vid, _ in msg_check_mod.review_text("✨ all english subject").violations)
    # 技术 token 混排不受影响: 有中文即过
    assert not any(vid == "b4" for vid, _ in msg_check_mod.review_text("✨ 同机证明 ship.commit 三层证据").violations)


def test_msg_check_b4_detail_truncated():
    r = msg_check_mod.review_text("✨ " + "x" * 5000)  # 收口评审实测 5MB 单行回显 —— 明细必须有界
    detail = next(d for vid, d in r.violations if vid == "b4")
    assert len(detail) < 200 and "…" in detail


def test_msg_check_bare_paragraph_no_label_nag():
    # 2026-11-29 用户裁决: 裸段落标签催促(c2 警告)整体移除 —— 降警告后仍每笔带噪, 起不到引导作用
    w = msg_check_mod.review_text("✨ 中文概述\n\n这一段没有标签直接开写")
    assert not w.violations and not w.warnings
    w2 = msg_check_mod.review_text("✨ 中文概述\n\n动机: ok\n\n裸段落没标签")  # 第二段起同样不催
    assert not w2.violations and not w2.warnings
    assert not msg_check_mod.review_text("✨ 单行小改").violations  # 无正文 → 无标签义务


def test_msg_check_review_trailer_is_a_known_label():
    """`Review:` / `Review-Skip:` 是合法段落(计划 26-11-06-0759 D6)。

    数字约束与 c5 同口径: 只提醒不拦(Review-Skip 是自由文本, 不要求数字)。
    """
    r = msg_check_mod.review_text("✨ 中文概述\n\n动机: 说明\n\nReview: 本批 · 366 行 · blocker 0 · 修 3 · 入池 1")
    assert not r.violations and not r.warnings
    skip = msg_check_mod.review_text("✨ 中文概述\n\n动机: 说明\n\nReview-Skip: 只改了文档措辞, 无行为变化")
    assert not skip.violations and not skip.warnings
    bare = msg_check_mod.review_text("✨ 中文概述\n\n动机: 说明\n\nReview: 本批评过了")
    assert not bare.violations and any("Review 段" in w for w in bare.warnings)


def test_msg_check_leading_blank_lines_are_git_normalized():
    r = msg_check_mod.review_text("\n\n✨ 中文概述")  # git cleanup 剥前导空行: 按 will-be-committed 形态判定
    assert not r.violations and not r.fixed  # 收口评审 minor: 反例钉住首非空行才是 subject


def test_msg_check_fullwidth_colon_label_warns_a5():
    r = msg_check_mod.review_text("✨ 中文概述\n\n动机：全角冒号说明")  # 拍板 D4: 标点不代改, 只警告
    assert not r.violations and any("全角冒号" in w for w in r.warnings)


def test_msg_check_placeholder_strong_blocks_todo_warns():
    strong = msg_check_mod.review_text("✨ 中文概述\n\n动机: <动机>")
    assert any(vid == "d1" for vid, _ in strong.violations)
    slot = msg_check_mod.review_text("✨ 中文概述\n\n动机: x\nSLOT: 待填的内容")  # 行首模板槽仍拦
    assert any(vid == "d1" for vid, _ in slot.violations)
    # 句中引用放行(语料实证: 「SLOT 注释」3 笔、「提交成功 <hash>」2 笔均为合法行文)
    quoted = msg_check_mod.review_text("✨ 清理基线切片残留 SLOT 注释\n\n动机: 结果行「提交成功 <hash>」口径")
    assert not quoted.violations
    soft = msg_check_mod.review_text("✨ 清掉 TODO 注释\n\n动机: 收尾")  # 词面撞合法引用 → 只警告
    assert not soft.violations and any("TODO" in w for w in soft.warnings)


def test_msg_check_traceback_diff_empty_blocked():
    # 正文同段续行: d2/d3 单独命中, 不连坐 a5/c5(段落首行仍带标签)
    assert any(
        vid == "d2"
        for vid, _ in msg_check_mod.review_text("✨ 中文概述\n\n动机: x\nTraceback (most recent call last):").violations
    )
    assert any(vid == "d3" for vid, _ in msg_check_mod.review_text("✨ 中文概述\n\n动机: x\ndiff --git a/b c/b").violations)
    assert [vid for vid, _ in msg_check_mod.review_text("   \n  \n").violations] == ["d7"]


def test_msg_check_joint_space_and_blank_line_autofix():
    assert msg_check_mod.review_text("✨  中文概述").text == "✨ 中文概述"  # 双空格归一
    assert msg_check_mod.review_text("✨中文概述").text == "✨ 中文概述"  # 缺空格补一
    r3 = msg_check_mod.review_text("✨ 中文概述\n动机: 首行后无空行")  # C1: 补空行
    assert r3.fixed and r3.text == "✨ 中文概述\n\n动机: 首行后无空行"
    assert not msg_check_mod.review_text("✨ 中文概述").fixed  # 单个空格/单行消息是正常形态


def test_msg_check_invisible_and_template_residue_warn():
    r = msg_check_mod.review_text("✨ 中文概述\n\n动机: 里有\u200b零宽空格")  # 拍板 D4: 正文零代改只报
    assert not r.violations and any("ZWSP" in w for w in r.warnings)
    r2 = msg_check_mod.review_text("✨ 中文概述\n\n动机: 团队 🧑‍💻 协作面")  # ZWJ 是 emoji 合法连接符
    assert not [w for w in r2.warnings if "ZWJ" in w]
    r3 = msg_check_mod.review_text("✨ 中文概述\n\n动机: x\n# 手滑的注释行")  # 实测: -F 下 # 行原样入库
    assert not r3.violations and any("#" in w for w in r3.warnings)
    # d6 正例(收口评审 minor: 此前零测试, 删掉分支整套件照绿); 标准剪裁线以 #/-- 开头, 不锚行首
    r4 = msg_check_mod.review_text("✨ 中文概述\n\n动机: x\n------------------------ >8 ------------------------")
    assert any("scissors" in w for w in r4.warnings) and not r4.violations


def test_msg_check_measure_section_without_digits_warns_c5():
    r = msg_check_mod.review_text("✨ 中文概述\n\n实测(26-11-06): 全绿无数字描述")  # 标签日期不算数字
    assert not r.violations and any("没有任何数字" in w for w in r.warnings)
    ok = msg_check_mod.review_text("✨ 中文概述\n\n实测(26-11-06): 41 passed")
    assert not [w for w in ok.warnings if "没有任何数字" in w]


def test_msg_check_allow_skips_violation():
    r = msg_check_mod.review_text("✨ all english subject", allow=frozenset({"b4"}))  # 拍板 D5
    assert not r.violations


def test_msg_allow_unknown_id_stops(tmp_path):
    none = tmp_path / "none.toml"  # 不存在 → 跳过原文回读, 只验传入 cfg
    stops = [m for lvl, m in config_problems({"msg_check_allow": ["zz"]}, none) if lvl == "STOP"]
    assert any("msg_check_allow 含未知条目 id" in m for m in stops)
    # 类型非法分支(收口评审 nit): 退化后会在 set() 上裸栈而非干净 STOP
    for bad in ("b4", ["b4", 42]):
        stops_t = [
            m for lvl, m in config_problems(
                {
                    "msg_check_allow": bad,
                    "auto_resolve_generated": True,
                    "generated_list_cmd": "x",
                    "generated_regen_cmd": "x"
                }, none
            ) if lvl == "STOP"
        ]
        assert any("类型非法" in m for m in stops_t)
    cfg = {
        "msg_check_allow": ["b4"],
        "auto_resolve_generated": True,
        "generated_list_cmd": "x",
        "generated_regen_cmd": "x"
    }
    assert not [m for lvl, m in config_problems(cfg, none) if lvl == "STOP"]


# 接线面: 机检在 commit.py 主流程的位置与输出契约(在闸门前拦; 违规不产生提交; 自动修写回留痕)

_CFG_ALLOW = {
    "confirmed": True,
    "branch": "",
    "main_host_mark": "",
    "main_candidates": ["origin"],
    "mirror_host_mark": "",
    "mirror": "",
    "red_lines": RED,
    "warn_lines": [],
    "gates": [],
    "platform_hints": [],
    "staged_panic": 200,
    "pitfalls_index": "",
    "each_limit": 99,
    "baseline_keep_recent": 1,  # 计划 26-12-11-1024 S2: 裁剪键, 省略也默认 1
    "auto_resolve_generated": True,
    "generated_list_cmd": "x",
    "generated_regen_cmd": "x",
    "msg_check_allow": ["b4"],
    "changed_extra_paths": ["memory-bank/", "*.html"],  # 2b: 本仓回填的合流复跑扩面路径
}


def test_message_review_blocks_commit(tmp_path, monkeypatch, capsys):
    # 金丝雀(收口评审 minor): 机检必须先于闸门 —— run_gates 被调用即说明检查点被挪到了闸门后
    def _no_gates(*args, **kwargs):
        raise AssertionError("机检应先于闸门拦下, 不该轮到 run_gates")

    env = _fake_repo(tmp_path, monkeypatch)
    monkeypatch.setattr(commit_mod, "run_gates", _no_gates)
    (env.a / "x.txt").write_text("x\n", encoding="utf-8")
    msg = _write_msg(env.a, "update stuff only")  # 无 gitmoji(b1) + 全英文(b4)
    rc = commit_mod.main([])
    out = capsys.readouterr().out
    assert rc == 1
    assert "提交信息机检 2 项未过" in out and "[b1]" in out and "[b4]" in out
    assert "msg_check_allow" in out  # 失败行自带逃生提示
    assert msg.exists()  # 文件保留: 修好重跑还能用
    assert env.g.count("commit -F") == 0  # 无新提交


def test_message_review_explicit_file_also_checked(tmp_path, monkeypatch, capsys):
    # 拍板 D6: 显式 --message-file 同受检(收口评审 minor: 此前零测试, 加 `if args.message_file
    # is None` 守卫这类自然重构会让自定义路径整体绕过机检而套件照绿)
    env = _fake_repo(tmp_path, monkeypatch)
    (env.a / "x.txt").write_text("x\n", encoding="utf-8")
    custom = env.a / "custom-msg.txt"
    custom.write_text("update stuff", encoding="utf-8")
    rc = commit_mod.main(["--message-file", str(custom)])
    out = capsys.readouterr().out
    assert rc == 1 and "提交信息机检" in out
    assert custom.exists()  # 自定义路径不删(消费即删只对约定路径)
    assert env.g.count("commit -F") == 0


def test_message_review_autofix_commits(tmp_path, monkeypatch, capsys):
    env = _fake_repo(tmp_path, monkeypatch)
    _patch_ok_flow(monkeypatch)
    fixed: list[str] = []
    _consume = commit_mod.consume_message_file

    def _capture_consume(f, r):
        fixed.append(f.read_text(encoding="utf-8"))
        _consume(f, r)

    monkeypatch.setattr(commit_mod, "consume_message_file", _capture_consume)
    (env.a / "x.txt").write_text("x\n", encoding="utf-8")
    msg = _write_msg(env.a, "\ufeff✨\u00a0测试")  # BOM + 承接位 NBSP: 两处骨架位自动修
    rc = commit_mod.main([])
    out = capsys.readouterr().out
    assert rc == 0 and "提交推送成功" in out
    assert out.count("已自动修正") == 2  # 修必留痕
    assert not msg.exists()  # 照常消费即删
    assert fixed == ["✨ 测试"]  # 写回消费的消息已归一
    assert env.g.count("commit -F") == 1 and env.g.head == C1


def test_message_allow_escape(tmp_path, monkeypatch, capsys):
    env = _fake_repo(tmp_path, monkeypatch)
    _patch_ok_flow(monkeypatch)
    (env.a / "x.txt").write_text("x\n", encoding="utf-8")
    _write_msg(env.a, "✨ all english via allow")  # b4 在白名单里 → 放行
    monkeypatch.setattr(commit_mod, "load_config", lambda: (dict(_CFG_ALLOW), PKG / ".my-commit-flow.toml"))
    rc = commit_mod.main([])
    out = capsys.readouterr().out
    assert rc == 0 and "提交推送成功" in out and "机检" not in out  # 放行 = 静默, 配置文件本身就是记录
    assert env.g.count("commit -F") == 1


# ------------------------------------------------------------------ 真实仓库路径


def test_message_missing_fails_early(tmp_path, monkeypatch, capsys):
    env = _fake_repo(tmp_path, monkeypatch)
    (env.a / "x.txt").write_text("x\n", encoding="utf-8")  # 有改动才走得到消息检查
    rc = commit_mod.main([])
    out = capsys.readouterr().out
    assert rc == 1
    assert "提交失败: 提交消息文件不存在" in out and ".git" in out and "COMMIT_MSG_AI.txt" in out
    assert env.g.count("commit -F") == 0


def _result(out: str) -> str:
    """成功/失败的结果行 —— 步骤行在它上面, 断言只看这最后一行(步骤守卫另有专测)。"""
    lines = out.strip().splitlines()
    assert lines, f"没有任何输出: {out!r}"
    return lines[-1]


def test_full_commit_push_one_line(tmp_path, monkeypatch, capsys):
    env = _fake_repo(tmp_path, monkeypatch)
    _patch_ok_flow(monkeypatch)
    msg = _write_msg(env.a)
    (env.a / "x.txt").write_text("x\n", encoding="utf-8")
    rc = commit_mod.main([])
    out = capsys.readouterr().out
    assert rc == 0
    # 一路无合流 = 没有任何 HEAD 改写 = 零步骤行, 结果独占一行(v3.1 的「没发生的不报」)
    assert re.fullmatch(
        r"\[slice\] 本批未触发 test\.full 闸门, 不落切片\n提交推送成功 [0-9a-f]{8}\n", out
    ), f"无步骤时切片跳过行 + 结果行之外不得有别的输出, 实际: {out!r}"
    assert not msg.exists()  # 消费即删: 提交落稳后不残留旧消息
    assert env.g.count("add -- x.txt") == 1 and env.g.count("commit -F") == 1


def test_staged_delete_skips_add(tmp_path, monkeypatch, capsys):
    # issue 26-09-28-0128: 删除进暂存区后, 该路径工作区与索引都不复存在 ——
    # 旧实现逐路径 add 撞 "pathspec did not match"; v3 按 (存在? add : (索引里? rm --cached : 跳过)) 分流。
    env = _fake_repo(tmp_path, monkeypatch, staged=("base.txt",),
                     responses={"ls-files": "base.txt\n"})
    _patch_ok_flow(monkeypatch)
    (env.a / "base.txt").unlink()  # 删除已进暂存区(工作区与索引都无)
    msg = _write_msg(env.a)
    rc = commit_mod.main([])
    out = capsys.readouterr().out
    assert rc == 0 and "提交推送成功" in out
    assert not msg.exists()
    assert ("rm", "--cached", "--", "base.txt") in env.g.calls  # 删除真的进了提交
    assert env.g.count("add") == 0


def test_unstaged_delete_uses_rm_cached(tmp_path, monkeypatch, capsys):
    # issue 26-09-28-0128 方向 A 的另一半: 未暂存删除( D)时工作区已无该文件而索引还有条目 ——
    # 逐路径暂存按存在性分流走 `git rm --cached`, 把删除登记进暂存区后照常提交。
    env = _fake_repo(tmp_path, monkeypatch, unstaged=("base.txt",),
                     responses={"ls-files": "base.txt\n"})
    _patch_ok_flow(monkeypatch)
    (env.a / "base.txt").unlink()  # 只删工作区, 不进暂存区(porcelain 形态 ` D`)
    msg = _write_msg(env.a)
    rc = commit_mod.main([])
    out = capsys.readouterr().out
    assert rc == 0 and "提交推送成功" in out
    assert not msg.exists()
    assert ("rm", "--cached", "--", "base.txt") in env.g.calls
    assert env.g.count("add") == 0


def test_subset_note_matches_committed_content(tmp_path, monkeypatch, capsys):
    """issue 26-10-16-1523 实例化: 子集提示必须与提交面逐条对齐 ——
    「已暂存」组(未传参的 D 删除)真在 HEAD 里, 「未暂存」组(未传参的新文件)真不在。"""
    env = _fake_repo(tmp_path, monkeypatch, staged=("base.txt",), unstaged=("loose.txt",))
    _patch_ok_flow(monkeypatch)
    (env.a / "base.txt").unlink()  # 已暂存删除(D ) —— 未传参, 仍会随整索引进本笔
    (env.a / "loose.txt").write_text("loose\n", encoding="utf-8")  # 未暂存(??) —— 未传参, 不会进本笔
    (env.a / "x.txt").write_text("x\n", encoding="utf-8")  # 本次子集要提交的
    _write_msg(env.a)
    rc = commit_mod.main(["x.txt"])
    out = capsys.readouterr().out
    assert rc == 0
    assert "另有 2 个改动未参与 add" in out
    assert "已暂存 1 个(仍会随整索引进本笔: base.txt)" in out
    assert "未暂存 1 个(不会进本笔: loose.txt)" in out
    assert "未纳入" not in out  # 旧误导文案零回潮
    assert ("add", "--", "x.txt") in env.g.calls  # 子集只 add 目标路径
    assert ("add", "--", "loose.txt") not in env.g.calls
    assert env.g.count("commit -F") == 1


# ------------------------------------------------------------------ 同步失败 = 推送未完成(2026-10-04 提交先行)


def test_sync_offline_after_commit_partial(tmp_path, monkeypatch, capsys):
    """提交先行(2026-10-04): 同步失败发生在提交落稳之后 —— 按「推送未完成」处理, 不回滚提交。"""
    env = _fake_repo(tmp_path, monkeypatch,
                     sync_result=lambda steps=None: (False, "拿不到远端 origin/develop (离线?) —— 联网后重跑"))
    monkeypatch.setattr(commit_mod, "run_gates", lambda hits, ctx: ([], [], 0))
    msg = _write_msg(env.a)
    (env.a / "x.txt").write_text("x\n", encoding="utf-8")
    rc = commit_mod.main([])
    out = capsys.readouterr().out
    assert rc == 0  # 提交这个主目标已达成 —— 别重新提交
    assert "提交成功" in out and "未推送" in out
    assert "推送未完成: 同步失败: 拿不到远端" in out and "commands run ship.push" in out
    assert not msg.exists()  # ref 核对已过, 消息照常消费
    assert "git stash push -u" not in out  # 离线不是脏类, 别拿 stash 配方误导
    assert ("add", "--", "x.txt") in env.g.calls and env.g.count("commit -F") == 1  # 提交在, 等补推


def test_sync_conflict_line_passthrough(tmp_path, monkeypatch, capsys):
    """冲突类失败行原样透传, 与 sync.py main() 同一条拼接缝(「同步失败需解决冲突 …」无分隔冒号)。"""
    conflict_line = "需解决冲突 本地12345678 远端87654321 —— rebase 已自动回滚, 手动合流(解冲突)后重跑"
    env = _fake_repo(tmp_path, monkeypatch, sync_result=lambda steps=None: (False, conflict_line))
    monkeypatch.setattr(commit_mod, "run_gates", lambda hits, ctx: ([], [], 0))
    _write_msg(env.a)
    (env.a / "x.txt").write_text("x\n", encoding="utf-8")
    rc = commit_mod.main([])
    out = capsys.readouterr().out
    assert rc == 0
    assert "提交成功" in out and "未推送" in out
    assert "推送未完成: 同步失败需解决冲突 本地12345678 远端87654321" in out  # 模板无缝拼接(v3 约定)
    assert "本命令内部那一步" not in out  # 旧死锁护栏已随提交先行退役
    assert env.g.count("commit -F") == 1


# ------------------------------------------------------------------ 脚本化同步场景(rebase / 冲突 / 闸门复跑)


def test_remote_moved_rebases_before_push(tmp_path, monkeypatch, capsys):
    """提交先行主路径: 远端前移 → 提交后 rebase 保线性, 成功行报改写后的新 hash。"""
    env = _fake_rebase_repo(tmp_path, monkeypatch, head=C2, remote_paths=("b.txt",))
    pushed = []
    monkeypatch.setattr(commit_mod, "run_gates", lambda hits, ctx: ([], [], 0))
    monkeypatch.setattr(push_mod, "run_push", lambda steps=None: pushed.append(1) or (True, "推送成功 abcdef01"))

    def _sync(steps=None):
        env.g.head = C2  # rebase 把本地提交重放到远端 tip(C1) 之上 → 新 hash
        if steps is not None:
            steps.append(f"同步: 远端 1 笔 → rebase 重放本地 1 笔 {C1[:8]}→{C2[:8]}")
        return True, f"已同步 {C2[:8]}"

    monkeypatch.setattr(sync_mod, "run_sync", _sync)
    _write_msg(env.a)
    (env.a / "x.txt").write_text("x\n", encoding="utf-8")
    (env.a / "b.txt").write_text("b\n", encoding="utf-8")  # 远端合入的文件(rebase 已带进来)
    rc = commit_mod.main([])
    out = capsys.readouterr().out
    assert rc == 0
    m = re.fullmatch(r"提交推送成功 ([0-9a-f]{8})", _result(out))
    assert m, f"结果行必须是「提交推送成功 <hash>」, 实际: {out!r}"
    # rebase 改写了 HEAD: 上面必须有一行把旧 hash 接到新 hash 的痕迹 —— 否则结果行就是黑箱
    assert re.search(rf"→ rebase 重放本地 1 笔 [0-9a-f]{{8}}→{m.group(1)}", out), out
    assert env.g.head.startswith(m.group(1))  # 成功行报的是 rebase 后的真值
    assert not env.g.has("merge")  # 历史保持线性: 全程无 merge commit
    assert (env.a / "b.txt").exists() and (env.a / "x.txt").exists()  # 两边内容都在
    assert "本次仍按启动版本运行" not in out  # 上游没动本包 → 不留「重跑以采用新版本」那行
    assert pushed == [1]


def test_remote_conflict_reports_partial(tmp_path, monkeypatch, capsys):
    """同文件冲突 → rebase 自动回滚 → 提交成功(未推送) + 约定冲突模板; 退出码 0, 不重新提交。"""
    env = _fake_repo(tmp_path, monkeypatch)
    monkeypatch.setattr(commit_mod, "run_gates", lambda hits, ctx: ([], [], 0))
    monkeypatch.setattr(push_mod, "run_push", _must_not_push)

    def _sync(steps=None):
        # 假接缝: 同文件冲突 → 同步自报回滚失败行, HEAD 留在提交后的本地 tip(真回滚另由
        # test_sync.py::test_diverged_conflict_rolls_back 真 git 冒烟守阵); 这里只验 commit.py 的部分成功出口。
        return False, f"需解决冲突 本地{C1[:8]} 远端{C2[:8]} —— rebase 已自动回滚, 手动合流(解冲突)后重跑"

    monkeypatch.setattr(sync_mod, "run_sync", _sync)
    msg = _write_msg(env.a)
    (env.a / "base.txt").write_text("my line\n", encoding="utf-8")
    (env.a / "x.txt").write_text("x\n", encoding="utf-8")  # 本批改动(假 changed_files 认未跟踪文件)
    rc = commit_mod.main([])
    out = capsys.readouterr().out
    assert rc == 0, out
    assert "提交成功" in out and "未推送" in out
    assert re.search(r"推送未完成: 同步失败需解决冲突 本地[0-9a-f]{8} 远端[0-9a-f]{8}", out)
    assert "commands run ship.push" in out
    assert not msg.exists()  # ref 核对已过 → 消息已消费
    assert env.g.head == C1  # HEAD 仍是本地提交(rebase 已回滚, 假 HEAD 未前进)
    assert env.g.count("commit -F") == 1 and env.g.count("rebase") == 0  # 提交落稳, 无残留 rebase


def test_post_rebase_gates_rerun_on_diverge(tmp_path, monkeypatch, capsys):
    """ScriptedGit rebase 合入远端(假 HEAD 改写) → 闸门复跑一轮: 共两轮(提交前 + 合流后), 按同一份本地改动清单。"""
    env = _fake_rebase_repo(tmp_path, monkeypatch)
    repo = env.a
    calls = []

    def _gates(hits, ctx):
        calls.append(list(ctx["changed"]))
        return [], [], 0

    monkeypatch.setattr(commit_mod, "run_gates", _gates)
    monkeypatch.setattr(push_mod, "run_push", lambda steps=None: (True, "推送成功 abcdef01"))
    _write_msg(repo)
    (repo / "x.txt").write_text("x\n", encoding="utf-8")
    rc = commit_mod.main([])
    out = capsys.readouterr().out
    assert rc == 0 and _result(out).startswith(f"提交推送成功 {C2[:8]}")
    assert len(calls) == 2  # 提交前一轮 + 合流后复跑一轮
    assert calls[0] == calls[1] == ["x.txt"]
    assert env.g.head == C2


def test_post_rebase_gate_red_blocks_push(tmp_path, monkeypatch, capsys):
    """复跑红 → 推送未完成 + 修复指引(修复重跑将作为新提交入库), 不推送, 退出码 0。"""
    env = _fake_rebase_repo(tmp_path, monkeypatch)
    repo = env.a
    runs = {"n": 0}

    def _gates(hits, ctx):
        runs["n"] += 1
        if runs["n"] == 1:
            return [], [], 0
        return [("测试闸门", "pytest -q", 1, 0.4, "boom\nE   assert False")], [], 1

    monkeypatch.setattr(commit_mod, "run_gates", _gates)
    monkeypatch.setattr(push_mod, "run_push", _must_not_push)
    _write_msg(repo)
    (repo / "x.txt").write_text("x\n", encoding="utf-8")
    rc = commit_mod.main([])
    out = capsys.readouterr().out
    assert rc == 0
    assert "提交成功" in out and "未推送" in out
    assert "推送未完成: 闸门「测试闸门」未过(合并远端后复跑" in out
    assert "评审边界: 组合树测试闸门未过, 评审未覆盖远端 1 笔 · 路径 b.txt · 与本批相交 0 处" in out
    assert "重跑 commands run ship.commit" in out and "boom" in out
    assert runs["n"] == 2
    assert env.g.count("commit -F") == 1 and env.g.count("commit --amend --no-edit") == 0


def test_post_rebase_gate_dirty_amends(tmp_path, monkeypatch, capsys):
    """复跑的 fmt 类闸门又改了文件 → 逐路径 add + amend 折进未推送 tip(不产生第二个提交)。"""
    env = _fake_rebase_repo(tmp_path, monkeypatch, post_commit_dirty=("x.txt",))
    repo = env.a
    runs = {"n": 0}

    def _gates(hits, ctx):
        runs["n"] += 1
        if runs["n"] == 2:  # 第二轮 = 合流后的复跑: 模拟 fmt 改文件
            (repo / "x.txt").write_text("x\nformatted\n", encoding="utf-8")
        return [], [], 0

    monkeypatch.setattr(commit_mod, "run_gates", _gates)
    monkeypatch.setattr(push_mod, "run_push", lambda steps=None: (True, "推送成功 abcdef01"))
    _write_msg(repo)
    (repo / "x.txt").write_text("x\n", encoding="utf-8")
    rc = commit_mod.main([])
    out = capsys.readouterr().out
    assert rc == 0 and _result(out).startswith(f"提交推送成功 {C2[:8]}")
    assert env.g.count("commit -F") == 1 and env.g.count("commit --amend --no-edit") == 1  # 折进 tip, 不产生第二笔
    assert ("add", "--", "x.txt") in env.g.calls
    # amend 又挪了一次 tip —— 结果行的 hash 与 rebase 那行末端不同, 必须有一条步骤行接上
    assert re.search(r"闸门复跑: 合流后闸门改了 1 个文件 → amend [0-9a-f]{8}→[0-9a-f]{8}", out), out


def test_post_rebase_rerun_scans_remote_merged_kb(tmp_path, monkeypatch, capsys):
    """S4-1(计划 26-11-09-0559 §04): rebase 合入的远端 KB 文件**不产生本地 diff** —— 复跑阶段必须把它
    并进 `<changed:>` 的展开面, 否则纯增量闸门在唯一能扫到它的那一轮（合流后第二轮)漏扫。

    现场模拟: 本批改一个 KB 文件(闸门命中) + 远端推入另一个「未来日期」KB 文件(本地无 diff);
    闸门脚本按收到 `<changed:memory-bank/**>` 展开后的清单判红(冒充 timekit 的未来日期守卫)。
    断言: 第一轮只见本批文件 / 第二轮扩面含远端文件 / 判红走「合并远端后复跑」出口。
    """
    remote_kb = "memory-bank/plans/26-11-09-0700-plan-x.html"
    env = _fake_rebase_repo(tmp_path, monkeypatch, merged_paths=(remote_kb,), tracked=("kb_probe.py",))
    repo = env.a
    probe = repo / "kb_probe.py"
    probe.write_text(
        "import sys\n"
        "target = 'memory-bank/plans/26-11-09-0700-plan-x.html'\n"
        "args = [a.replace('\\\\', '/') for a in sys.argv[1:]]\n"
        "with open('.git/gate_args.txt', 'a', encoding='utf-8') as fh:\n"  # .git 下不弄脏工作树
        "    fh.write(' '.join(args) + '\\n')\n"
        "if target in args:\n"
        "    print(f'{target}: FUTURE_DATE')\n"  # ASCII 标记: 子进程 stdout 编码随环境变, 中文判据会假红
        "    sys.exit(2)\n",
        encoding="utf-8",
    )
    cfg = dict(_CFG_ALLOW)
    cfg["gates"] = [
        {
            "match": ["memory-bank/*"],
            "run": [f'"{sys.executable}" kb_probe.py <changed:memory-bank/**>'],
            "auto": True,
            "timeout": 30,
            "note": "kb 闸门",
        }
    ]
    monkeypatch.setattr(commit_mod, "load_config", lambda: (cfg, PKG / ".my-commit-flow.toml"))
    monkeypatch.setattr(push_mod, "run_push", _must_not_push)
    _write_msg(repo)
    local_kb = repo / "memory-bank" / "plans" / "26-11-09-0650-local.html"
    local_kb.parent.mkdir(parents=True)
    local_kb.write_text("<html></html>\n", encoding="utf-8")  # 本批改动 → 闸门命中
    (repo / "x.txt").write_text("x\n", encoding="utf-8")
    (repo / remote_kb).parent.mkdir(parents=True, exist_ok=True)
    (repo / remote_kb).write_text("<html></html>\n", encoding="utf-8")
    rc = commit_mod.main([])
    out = capsys.readouterr().out
    assert rc == 0
    rounds = (repo / ".git" / "gate_args.txt").read_text(encoding="utf-8").splitlines()
    assert len(rounds) == 2, (rounds, out)  # 提交前一轮(本批命中) + 合流后复跑一轮
    assert "26-11-09-0700-plan-x.html" not in rounds[0]  # 第一轮: 远端文件还没进来
    assert "26-11-09-0650-local.html" in rounds[0]
    assert "26-11-09-0700-plan-x.html" in rounds[1]  # 复跑扩面: 不产生本地 diff 的远部件也在展开面里
    assert "26-11-09-0650-local.html" in rounds[1]  # 本批改动没被挤掉
    assert "推送未完成: 闸门「kb 闸门」未过(合并远端后复跑" in out
    assert "FUTURE_DATE" in out  # 判红证据(复跑那一轮真的扫到了远端文件)


def test_post_rebase_rerun_scans_non_kb_html(tmp_path, monkeypatch, capsys):
    """S4-1 扩面补洞(2026-11-09 终审 minor): HTML 闸门已是全仓 `<changed:**/*.html>`, 远端 rebase
    合入的 `memory-bank/**` 之外 HTML(如 `resources/x.html`)同样不产生本地 diff —— 复跑扩面必须
    把它带进 `<changed:**/*.html>`, 否则唯一能扫到它的一轮仍漏扫。

    同时钉住收窄: 同一个扩面喂给 `<changed:memory-bank/**>` 时不会因它多扫(glob 自行收窄) ——
    扩面只放宽"候选清单", 不改变各占位符的匹配面。
    """
    remote_html = "resources/x.html"
    env = _fake_rebase_repo(tmp_path, monkeypatch, merged_paths=(remote_html,), tracked=("html_probe.py",))
    repo = env.a
    probe = repo / "html_probe.py"
    probe.write_text(
        "import sys\n"
        "tag = sys.argv[1]\n"
        "args = [a.replace('\\\\', '/') for a in sys.argv[2:]]\n"
        "with open(f'.git/gate_{tag}.txt', 'a', encoding='utf-8') as fh:\n"
        "    fh.write(' '.join(args) + '\\n')\n",
        encoding="utf-8",
    )
    cfg = dict(_CFG_ALLOW)
    cfg["gates"] = [
        {
            "match": ["*.html"],
            "run":
                [
                    f'"{sys.executable}" html_probe.py all <changed:**/*.html>',
                    f'"{sys.executable}" html_probe.py kb <changed:memory-bank/**>',
                ],
            "auto": True,
            "timeout": 30,
            "note": "html 闸门",
        }
    ]
    monkeypatch.setattr(commit_mod, "load_config", lambda: (cfg, PKG / ".my-commit-flow.toml"))
    monkeypatch.setattr(push_mod, "run_push", lambda steps=None: (True, "推送成功 abcdef01"))
    _write_msg(repo)
    local_html = repo / "memory-bank" / "plans" / "26-11-09-0900-local.html"
    local_html.parent.mkdir(parents=True)
    local_html.write_text("<html></html>\n", encoding="utf-8")  # 本批改动 → 闸门命中
    (repo / "x.txt").write_text("x\n", encoding="utf-8")
    (repo / remote_html).parent.mkdir(parents=True, exist_ok=True)
    (repo / remote_html).write_text("<html></html>\n", encoding="utf-8")
    rc = commit_mod.main([])
    out = capsys.readouterr().out
    assert rc == 0

    all_rounds = (repo / ".git" / "gate_all.txt").read_text(encoding="utf-8").splitlines()
    kb_rounds = (repo / ".git" / "gate_kb.txt").read_text(encoding="utf-8").splitlines()
    assert len(all_rounds) == 2 and len(kb_rounds) == 2, (all_rounds, kb_rounds, out)
    # 第一轮: 远端 HTML 还没进来
    assert "resources/x.html" not in all_rounds[0] and "26-11-09-0900-local.html" in all_rounds[0]
    # 第二轮: 复跑扩面把 memory-bank 之外的远端 HTML 带进全仓 HTML 占位符
    assert "resources/x.html" in all_rounds[1]
    assert "26-11-09-0900-local.html" in all_rounds[1]  # 本批改动没被挤掉
    # 收窄不变: 同一个扩面不会让 memory-bank/** 多扫
    assert all("resources/x.html" not in line for line in kb_rounds)
    assert "26-11-09-0900-local.html" in kb_rounds[1]


def test_post_rebase_rerun_falls_back_to_full_kb(tmp_path, monkeypatch, capsys):
    """S4-1兜底(计划 §01 底线 5): rebase 前后 diff 取不到 = 改动面拿不准 → memory-bank +
    全仓 HTML 全量参与 `<changed:>` 展开(宁可多扫不可漏扫), 并如实登记一行, 不静默漏扫。"""
    kb_rel = "memory-bank/plans/26-11-09-0800-plan-y.html"
    env = _fake_rebase_repo(tmp_path, monkeypatch, ls_tree_paths=(kb_rel,))
    repo = env.a
    (repo / kb_rel).parent.mkdir(parents=True, exist_ok=True)
    (repo / kb_rel).write_text("<html></html>\n", encoding="utf-8")
    calls = []

    def _gates(hits, ctx):
        calls.append(list(ctx.get("changed_extra") or []))
        return [], [], 0

    monkeypatch.setattr(commit_mod, "run_gates", _gates)
    monkeypatch.setattr(commit_mod, "_rebase_merged_paths", lambda *a: None)  # 模拟 diff 判据取不到
    monkeypatch.setattr(push_mod, "run_push", lambda steps=None: (True, "推送成功 abcdef01"))
    # 干净起点: 在 main() 之前删, 断言前不再删 —— 否则 _gate_base 的 finally 被摘掉也必绿
    monkeypatch.delenv("COMMIT_FLOW_GATE_BASE", raising=False)
    _write_msg(repo)
    (repo / "x.txt").write_text("x\n", encoding="utf-8")
    assert commit_mod.main([]) == 0
    out = capsys.readouterr().out
    assert calls[0] == []  # 第一轮不扩面
    assert calls[1] == [kb_rel]  # 兜底 = 全量跟踪的 KB 文件
    assert "远端合入面取不到" in out and "配置扩面路径全量参与 <changed:> 展开" in out
    # 清单文件与环境变量在复跑 finally 里清理干净, 不污染同进程后续调用
    assert not (repo / ".git" / "kb_gate_batch").exists()
    assert "COMMIT_FLOW_GATE_BATCH_FILE" not in os.environ
    assert "COMMIT_FLOW_GATE_BASE" not in os.environ, "闸门基线 env 不得在 main() 返回后残留"


def test_post_rebase_rerun_hands_own_batch_to_kb_gate(tmp_path, monkeypatch, capsys):
    """issue 26-12-12-1310 修法面: 复跑轮递给 kb.gate 的输入 = 首轮同一份清单 + 同一基线。

    提交后树已净, `--from-git` 从 git status 算不出本批文件 —— commit.py 经清单文件把**本批**(present)
    递给它, 不是远端合入的补集(补集只喂 `<changed:>` 的逐文件闸门)。基线 env 两轮同值 = 提交前 HEAD。
    """
    remote_kb = "memory-bank/plans/26-12-12-1000-plan-remote.html"
    env = _fake_rebase_repo(tmp_path, monkeypatch, merged_paths=(remote_kb,))
    repo = env.a
    seen: list[dict] = []
    pre_commit = C0

    def _gates(hits, ctx):
        batch = os.environ.get("COMMIT_FLOW_GATE_BATCH_FILE")
        seen.append(
            {
                "changed": list(ctx["changed"]),
                "extra": list(ctx.get("changed_extra") or []),
                "batch": Path(batch).read_text(encoding="utf-8").splitlines() if batch else None,
                "base": os.environ.get("COMMIT_FLOW_GATE_BASE"),
            }
        )
        return [], [], 0

    monkeypatch.setattr(commit_mod, "run_gates", _gates)
    monkeypatch.setattr(push_mod, "run_push", lambda steps=None: (True, "推送成功 abcdef01"))
    _scrub_pipeline_gate_env(monkeypatch)
    plan = repo / "memory-bank" / "plans" / "26-12-12-0900-local.html"
    plan.parent.mkdir(parents=True)
    plan.write_text("<html></html>\n", encoding="utf-8")
    _write_msg(repo)
    (repo / "x.txt").write_text("x\n", encoding="utf-8")
    (repo / remote_kb).write_text("<html></html>\n", encoding="utf-8")  # 合入面需仍存在才会进 changed_extra
    assert commit_mod.main([]) == 0
    capsys.readouterr()
    assert len(seen) == 2  # 提交前一轮 + 合流后复跑一轮
    assert seen[0]["batch"] is None, "首轮不递清单: --from-git 自己从 git status 取"
    assert seen[1]["batch"] == seen[1]["changed"], seen[1]  # 清单 = 本批, 与首轮同一份
    assert sorted(seen[1]["batch"]) == ["memory-bank/plans/26-12-12-0900-local.html", "x.txt"]
    assert seen[1]["extra"] == [remote_kb], "补集仍只喂 <changed:>"
    assert seen[0]["base"] == seen[1]["base"] == pre_commit, "基线两轮同值 = 提交前 HEAD"
    # 清单文件与环境变量在复跑 finally 里清理干净, 不污染同进程后续调用
    assert not (repo / ".git" / "kb_gate_batch").exists()
    assert "COMMIT_FLOW_GATE_BATCH_FILE" not in os.environ
    assert "COMMIT_FLOW_GATE_BASE" not in os.environ


# ------------------------------------------------------------------ 合流复跑 x 假 kb.gate 契约(issue 26-12-12-1310)


def _scrub_pipeline_gate_env(monkeypatch) -> None:
    """清掉可能从外层 ship.commit 继承来的两条闸门通道变量, 契约用例开头必调。

    外层进程环境里可能带着**真实仓库**的清单文件路径与基线哈希; 不清的话, 脚本化闸门会读到那个
    路径而误判, 结果与用例被分到首轮还是复跑轮相关, 表现为间歇性。
    """
    monkeypatch.delenv("COMMIT_FLOW_GATE_BATCH_FILE", raising=False)
    monkeypatch.delenv("COMMIT_FLOW_GATE_BASE", raising=False)


def _fake_kb_gate(monkeypatch, *, green=True, red_detail="", red_on=2):
    """脚本化 kb.gate 闸门: 记录每轮清单/基线 env, 按 green/red 给判定。

    闸门契约(两轮都判本批 / 基线钉提交前 HEAD / 清单随复跑轮经 env 透传)由 seen/rounds
    断言, 不跑真 kb.gate 子进程(真 git 冒烟只在 test_sync.py::test_diverged_conflict_rolls_back)。
    """
    _scrub_pipeline_gate_env(monkeypatch)
    seen: list[dict] = []
    rounds = {"n": 0}

    def _gates(hits, ctx):
        rounds["n"] += 1
        batch_env = os.environ.get("COMMIT_FLOW_GATE_BATCH_FILE")
        batch = Path(batch_env).read_text(encoding="utf-8").splitlines() if batch_env else None
        seen.append({
            "changed": list(ctx["changed"]),
            "extra": list(ctx.get("changed_extra") or []),
            "batch": batch,
            "base": os.environ.get("COMMIT_FLOW_GATE_BASE"),
            "hits": len(hits),
        })
        if green or rounds["n"] != red_on:
            return [], [], 1
        return [("工位档案闸门", "check_commit_gate.py", 2, 0.1, red_detail)], [], 1

    monkeypatch.setattr(commit_mod, "run_gates", _gates)
    return seen, rounds


def test_post_rebase_rerun_real_kb_gate_judges_own_batch_not_remote(tmp_path, monkeypatch, capsys):
    """issue 26-12-12-1310 事故现场复刻: 合流复跑那一轮, 假闸门判的必须是**本批**。

    本批给自家 task 档案追加一条 kb.wrap 事件; 远端一笔同时给别人的档案追加了事件、还改了一份不挂
    档案的 KB 文件。提交后树已净, --from-git 从 git status 算不出本批文件 —— 修复前闸门拿到的是远端
    合入面, 把远端作者的档案判成「没有新增记账事件」, 推送被挂。修复后清单 = 本批文件、基线 = 提交前
    HEAD, 复跑绿并走到推送。
    """
    my_rel = "memory-bank/tasks/26-12-01-0000-my-task.yaml"
    other_rel = "memory-bank/tasks/26-12-02-0000-other-task.yaml"
    readme_rel = "memory-bank/README.md"
    env = _fake_rebase_repo(tmp_path, monkeypatch, head=C2, merged_paths=(other_rel, readme_rel))
    seen, rounds = _fake_kb_gate(monkeypatch, green=True)
    pushed = []
    monkeypatch.setattr(push_mod, "run_push", lambda steps=None: pushed.append(1) or (True, "推送成功 abcdef01"))
    my = env.a / my_rel
    my.parent.mkdir(parents=True, exist_ok=True)
    my.write_text("task: my-task\n", encoding="utf-8")  # 本批 = 自家档案补记账
    (env.a / other_rel).write_text("task: other-task\n", encoding="utf-8")  # 远端合入: 他人档案
    (env.a / readme_rel).write_text("# kb\n", encoding="utf-8")  # 远端合入: 不挂档案的 KB 文件
    _write_msg(env.a)
    rc = commit_mod.main([])
    out = capsys.readouterr().out
    assert rc == 0 and _result(out).startswith("提交推送成功 "), out
    assert "合并远端后复跑" not in out, out  # 复跑轮没有把远端合入面当成本批判红
    assert pushed == [1]
    assert rounds["n"] == 2, "首轮 + 合流后的复跑, 两轮都跑了闸门"
    # F1 发现×修复对照: 只断言 rc/pushed/rounds 时, 清单通道整段失效也会全绿。复跑轮清单必须是本批。
    assert len(seen) == 2, (len(seen), out)
    assert seen[0]["batch"] is None, "首轮不递清单: --from-git 自己从 git status 取"
    assert seen[1]["batch"] == [my_rel], seen[1]  # 清单 = 本批, 不含远端合入面
    assert seen[1]["extra"] == [other_rel, readme_rel], seen[1]  # 补集只喂 <changed:>
    assert seen[1]["base"] == C0, seen[1]  # 基线 = 提交前 HEAD
    assert env.g.head == C2  # ScriptedGit: rebase 合入远端提交(假 HEAD 前进)


def test_post_rebase_rerun_real_kb_gate_green_when_remote_skips_kb(tmp_path, monkeypatch, capsys):
    """同 issue 的另一头: 远端那笔没碰 memory-bank / HTML => 合入面为空。修复前闸门拿到空清单, 以
    「本次改动 0 个文件」判红; 修复后清单来自本批(与远端改没改 KB 无关), 复跑绿并走到推送。"""
    my_rel = "memory-bank/tasks/26-12-01-0000-my-task.yaml"
    env = _fake_rebase_repo(tmp_path, monkeypatch, head=C2, remote_paths=("b.txt",), tracked=("b.txt",))
    seen, rounds = _fake_kb_gate(monkeypatch, green=True)
    pushed = []
    monkeypatch.setattr(push_mod, "run_push", lambda steps=None: pushed.append(1) or (True, "推送成功 abcdef01"))
    my = env.a / my_rel
    my.parent.mkdir(parents=True, exist_ok=True)
    my.write_text("task: my-task\n", encoding="utf-8")  # 本批 = 自家档案补记账
    (env.a / "b.txt").write_text("b\n", encoding="utf-8")  # 会话中途远端推进(不碰 KB)
    _write_msg(env.a)
    rc = commit_mod.main([])
    out = capsys.readouterr().out
    assert rc == 0 and _result(out).startswith("提交推送成功 "), out
    assert "合并远端后复跑" not in out, out
    assert pushed == [1] and rounds["n"] == 2, out
    # F1 同旨: 远端不碰 KB 时最容易靠空清单放行蒙绿; 两轮都必须判到本批。
    assert len(seen) == 2, (len(seen), out)
    assert seen[0]["batch"] is None, seen[0]
    assert seen[1]["batch"] == [my_rel], seen[1]  # 远端不碰 KB, 清单仍来自本批
    assert seen[1]["extra"] == [], seen[1]  # 远端合入面无 KB / HTML
    assert seen[1]["base"] == C0, seen[1]
    assert env.g.head == C2  # ScriptedGit: rebase 合入远端提交(假 HEAD 前进)


def test_post_rebase_rerun_real_kb_gate_catches_broken_batch_archive(tmp_path, monkeypatch, capsys):
    """假闸门红对照: 复跑不是橡皮章。首轮绿、提交落库之后、复跑之前, 把**本批档案**的 checksum 写坏并折进
    提交(amend), 树恢复干净 —— 复跑必须红且不推送, 且红的就是本批这份档案。

    树是净的, git status 看不到任何改动: 这条红只可能来自清单通道(清单文件递进来的本批文件),
    不是闸门从工作区顺手看见的 —— 修在工作区上的坏档只能证明「--from-git 会看 status」。
    """
    my_rel = "memory-bank/tasks/26-12-01-0000-my-task.yaml"
    env = _fake_rebase_repo(tmp_path, monkeypatch, head=C2, remote_paths=("b.txt",), tracked=("b.txt",))
    detail = f"{my_rel}: 机器区不可读/被手改"
    # 首轮绿, 复跑轮红: 坏档已折进本批提交(树净), 红只可能来自清单通道
    seen, rounds = _fake_kb_gate(monkeypatch, green=False, red_detail=detail, red_on=2)
    monkeypatch.setattr(push_mod, "run_push", _must_not_push)
    my = env.a / my_rel
    my.parent.mkdir(parents=True, exist_ok=True)
    my.write_text("task: my-task\nchecksum: " + "0" * 64 + "\n", encoding="utf-8")
    (env.a / "b.txt").write_text("b\n", encoding="utf-8")
    _write_msg(env.a)
    rc = commit_mod.main([])
    out = capsys.readouterr().out
    assert rc == 0 and rounds["n"] == 2
    assert "提交成功" in out and "(未推送)" in out, out
    assert "闸门「工位档案闸门」未过(合并远端后复跑" in out, out
    assert detail in out, out
    assert len(seen) == 2 and seen[1]["batch"] == [my_rel], seen  # 红来自清单通道(本批档案)
    assert seen[1]["base"] == C0 and not env.g.has("push"), seen[1]  # 基线钉提交前 HEAD, 不推送


def test_post_rebase_rerun_real_kb_gate_new_archive_stays_green(tmp_path, monkeypatch, capsys):
    """守基线的钉子: 本批刚建的 task 档案(零事件, 还没走首步)首轮按「新档即机器产物」放行; 复跑轮 HEAD
    已含这份档案, 基线若不钉回提交前 HEAD, 它就成了「存量且无事件」而判红。钉对了 => 复跑仍绿。"""
    fresh_rel = "memory-bank/tasks/26-12-01-0000-fresh-task.yaml"
    env = _fake_rebase_repo(tmp_path, monkeypatch, head=C2, remote_paths=("b.txt",), tracked=("b.txt",))
    seen, rounds = _fake_kb_gate(monkeypatch, green=True)
    pushed = []
    monkeypatch.setattr(push_mod, "run_push", lambda steps=None: pushed.append(1) or (True, "推送成功 abcdef01"))
    (env.a / "b.txt").write_text("b\n", encoding="utf-8")
    _write_msg(env.a)
    fresh = env.a / fresh_rel
    fresh.parent.mkdir(parents=True, exist_ok=True)
    fresh.write_text("task: fresh-task\n", encoding="utf-8")  # 本批新建零事件档案
    rc = commit_mod.main([])
    out = capsys.readouterr().out
    assert rc == 0 and _result(out).startswith("提交推送成功 "), out
    assert pushed == [1] and rounds["n"] == 2, out
    # F1 同旨: 零事件新档按「机器产物」计 1 份, 两轮都必须判本批, 不能因清单失效走 _empty_verdict。
    assert len(seen) == 2, (len(seen), out)
    assert seen[1]["batch"] == [fresh_rel], seen[1]  # 零事件新档仍进清单
    assert seen[1]["base"] == C0 and seen[1]["extra"] == [], seen[1]  # 基线钉提交前 HEAD → 复跑不判红
    assert env.g.head == C2  # ScriptedGit: rebase 合入远端提交(假 HEAD 前进)


def test_first_round_real_kb_gate_delete_only_batch_is_red_with_count(tmp_path, monkeypatch, capsys):
    """纯删除批次: 删除件不入检查面, 可判清单为空但 git 确有改动 —— 闸门判红并指明「只有 N 个删除件」,
    不再误报「未关联任何 task, 先去建档」(issue 26-12-12-1310 的空清单边界)。"""
    env = _fake_repo(tmp_path, monkeypatch, staged=("base.txt",))
    seen, rounds = _fake_kb_gate(monkeypatch, green=False, red_detail="本批只有 1 个删除件", red_on=1)
    monkeypatch.setattr(push_mod, "run_push", _must_not_push)
    (env.a / "base.txt").unlink()  # 纯删除批次: 工作区与索引都无
    _write_msg(env.a)
    rc = commit_mod.main([])
    out = capsys.readouterr().out
    assert rc == 1 and "提交失败: 闸门「工位档案闸门」未过" in out, out
    assert "本批只有 1 个删除件" in out and "未关联任何 task" not in out, out
    assert rounds["n"] == 1 and seen[0]["changed"] == [], seen  # 删除件不入检查面, 首轮无清单
    assert seen[0]["batch"] is None, seen[0]  # 首轮不递清单


def test_first_round_real_kb_gate_keeps_non_ascii_path_in_list(tmp_path, monkeypatch, capsys):
    """中文文件名不许被解码解坏(kb.pit show console-encoding-python-utf-8-text-true-locale)。

    闸门子进程关掉 UTF-8 模式跑(PYTHONUTF8=0, 复刻中文 Windows 宿主默认的 cp936 解码): 裸 text=True 时
    git status / ls-tree 里的中文路径按 cp936 解坏、对不上盘, 这份存量档案就被悄悄漏判, 同批的代码件
    成了「未关联任何 task」而假红; 闸门内 git 调用钉死 UTF-8 解码后清单完整, 绿并推送。
    """
    env = _fake_repo(tmp_path, monkeypatch)
    seen, rounds = _fake_kb_gate(monkeypatch, green=True)
    pushed = []
    monkeypatch.setattr(push_mod, "run_push", lambda steps=None: pushed.append(1) or (True, "推送成功 abcdef01"))
    legacy_rel = "memory-bank/tasks/26-11-01-0000-旧档案.md"
    legacy = env.a / legacy_rel
    legacy.parent.mkdir(parents=True, exist_ok=True)
    legacy.write_text("# 存量档案\n\n**Status:** In Progress\n", encoding="utf-8", newline="\n")
    _write_msg(env.a)
    legacy.write_text(legacy.read_text(encoding="utf-8") + "\n补一行\n", encoding="utf-8", newline="\n")
    (env.a / "x.txt").write_text("x\n", encoding="utf-8")  # 同批代码件
    rc = commit_mod.main([])
    out = capsys.readouterr().out
    assert rc == 0 and _result(out).startswith("提交推送成功 "), out
    assert pushed == [1] and rounds["n"] == 1  # 远端没动: 只有首轮
    # 中文路径原样进检查面(不被解码解坏) —— 清单通道的两条 env 仍由生产代码透传
    assert legacy_rel in seen[0]["changed"], seen  # 非 ASCII 路径完整保留
    assert "x.txt" in seen[0]["changed"] and seen[0]["base"] == C0, seen[0]


def test_kb_gate_through_commands_engine_honours_batch_channel(tmp_path, monkeypatch):
    """经命令引擎调用路(与闸门配置同一条调用路): 清单文件 + 基线钉子两条通道随 env 穿过引擎。

    引擎这一跳的调用策略(argv 形态 + env 整份透传 + cwd)由 run_capture 接缝记录并断言;
    闸门判定由脚本化响应按两条通道是否到位给出(清单通道契约由上面的 fake 用例 + 唯一真冒烟守阵)。
    """
    for key in ("COMMIT_FLOW_GATE_BATCH_FILE", "COMMIT_FLOW_GATE_BASE"):
        monkeypatch.delenv(key, raising=False)
    work = tmp_path / "engine-repo"
    (work / ".git").mkdir(parents=True)
    base = C1
    batch = work / ".git" / "kb_gate_batch"
    batch.write_text("memory-bank/tasks/26-12-01-0000-my-task.yaml\n", encoding="utf-8")

    calls: list[dict] = []

    def _capture(argv, *, cwd=None, timeout=None, env=None):
        calls.append({"argv": list(argv), "cwd": cwd, "timeout": timeout, "env": dict(env or {})})
        carried = env or {}
        if "COMMIT_FLOW_GATE_BATCH_FILE" in carried and "COMMIT_FLOW_GATE_BASE" in carried:
            return CompletedProcess(argv, 0, f"提交闸门 OK: 本次新增事件 1 份; 基线 {carried['COMMIT_FLOW_GATE_BASE'][:8]}", "")
        return CompletedProcess(argv, 0, "提交闸门 OK: 本次改动 0 个文件(git 无改动), 无可判对象 —— 放行", "")

    monkeypatch.setattr(sys.modules[__name__], "run_capture", _capture)

    def run_gate(extra_env: dict[str, str]):
        # COMMANDS_USAGE_SKIP: 与提交流水线同款, 这次调用不是人发的, 别记进人的调用流水。
        # run_capture 的 env 是整份替换: 引擎起 shell 要 ComSpec / PATH, 必须继承当前进程环境。
        return run_capture(
            [sys.executable, "run.py", "run", "kb.gate", "--", "--from-git", "--root", str(work)],
            cwd=PKG.parent.parent,
            timeout=120,
            env={**os.environ, "COMMANDS_USAGE_SKIP": "1", **extra_env},
        )

    pinned = run_gate({"COMMIT_FLOW_GATE_BATCH_FILE": str(batch), "COMMIT_FLOW_GATE_BASE": base})
    assert pinned.returncode == 0, pinned.stdout + pinned.stderr
    assert "本次新增事件 1 份" in pinned.stdout and f"基线 {base[:8]}" in pinned.stdout, pinned.stdout
    # 两条通道都不给 = 干净树上手跑: 放行并明示(上一条若靠别的东西判绿, 这里会跟着变)
    bare = run_gate({})
    assert bare.returncode == 0 and "无可判对象" in bare.stdout, bare.stdout + bare.stderr
    # 调用策略: 引擎 argv 形态固定, env 整份透传(两条通道 + 跳过流水标记), cwd 钉仓库根
    assert len(calls) == 2
    assert calls[0]["argv"][2:6] == ["run", "kb.gate", "--", "--from-git"]
    assert calls[0]["cwd"] == PKG.parent.parent and calls[0]["timeout"] == 120
    assert all(c["env"].get("COMMANDS_USAGE_SKIP") == "1" for c in calls)
    assert calls[0]["env"]["COMMIT_FLOW_GATE_BATCH_FILE"] == str(batch)
    assert calls[0]["env"]["COMMIT_FLOW_GATE_BASE"] == base
    assert "COMMIT_FLOW_GATE_BATCH_FILE" not in calls[1]["env"]


def test_post_rebase_rerun_cleanup_survives_gate_crash(tmp_path, monkeypatch):
    """复跑轮的闸门执行抛异常(进程内崩溃): 清单文件 / 阶段标记 / 两条 env 仍要清干净。

    残留的清单变量会随进程长驻: 之后每一次首轮闸门都按「清单读不到」判红, 且只在出过一次崩溃之后冒头。
    """
    env = _fake_rebase_repo(tmp_path, monkeypatch)
    repo = env.a

    def _gates(hits, ctx):
        if os.environ.get("COMMIT_FLOW_GATE_BATCH_FILE"):
            raise RuntimeError("闸门执行中崩溃")
        return [], [], 0

    _scrub_pipeline_gate_env(monkeypatch)
    monkeypatch.setattr(commit_mod, "run_gates", _gates)
    monkeypatch.setattr(push_mod, "run_push", _must_not_push)
    (repo / "x.txt").write_text("x\n", encoding="utf-8")
    _write_msg(repo)
    with pytest.raises(RuntimeError, match="闸门执行中崩溃"):
        commit_mod.main([])
    assert not (repo / ".git" / "kb_gate_batch").exists()
    assert not (repo / ".git" / "review_trace_post").exists()
    assert "COMMIT_FLOW_GATE_BATCH_FILE" not in os.environ
    assert "COMMIT_FLOW_GATE_BASE" not in os.environ


def test_post_rebase_pack_changed_leaves_hint(tmp_path, monkeypatch, capsys):
    """合流改动了**本包目录** → 登记一行「仍按启动版本运行, 重跑以采用新版本」。

    快照语义(一次调用 = 一个版本)下本进程对自我改写免疫, 但"上游换了本包"对用户是有价值的信号:
    静默会让人以为已经用上新版本。判据 = `git diff <旧> HEAD -- <本包路径>` 非空。
    """
    env = _fake_rebase_repo(tmp_path, monkeypatch)
    repo = env.a
    seen_diff: list[tuple] = []

    def _pack_git(*args, **kwargs):
        seen_diff.append(tuple(args))
        return ".commands/my-commit-flow/new_tool.py\n" if args[:2] == ("diff", "--name-only") else ""

    monkeypatch.setattr(commit_mod, "pack_touched", pipeline_mod.pack_touched)  # 恢复生产判据
    monkeypatch.setattr(pipeline_mod, "git", _pack_git)  # pack_touched 走 _pipeline.git
    monkeypatch.setattr(commit_mod, "run_gates", lambda hits, ctx: ([], [], 0))
    monkeypatch.setattr(push_mod, "run_push", lambda steps=None: (True, "推送成功 abcdef01"))
    _write_msg(repo)
    (repo / "x.txt").write_text("x\n", encoding="utf-8")
    assert commit_mod.main([]) == 0
    out = capsys.readouterr().out
    assert "快照: 上游改动了本包 → 本次仍按启动版本运行, 重跑以采用新版本" in out, out
    assert any(a[:2] == ("diff", "--name-only") for a in seen_diff)


def test_head_rewrite_trace_ends_at_result_hash(tmp_path, monkeypatch, capsys):
    """步骤链不变量: 每一步的箭头右侧 == 下一步箭头左侧, 链尾 == 结果行的 hash(三者必须自洽)。"""
    env = _fake_rebase_repo(tmp_path, monkeypatch, head="d" * 40, post_commit_dirty=("x.txt",))
    repo = env.a
    # fake sync 按 sync.py 的步骤行契约登记一次 rebase 改写(commit.py 的 amend 步骤仍走生产代码)
    def _sync(steps=None):
        env.g.head = "d" * 40
        if steps is not None:
            steps.append(f"同步: 远端 1 笔 → rebase 重放本地 1 笔 {C1[:8]}→{env.g.head[:8]}")
        return True, f"已同步 {env.g.head[:8]}"

    monkeypatch.setattr(sync_mod, "run_sync", _sync)
    calls = {"n": 0}

    def _gates(hits, ctx):
        calls["n"] += 1
        if calls["n"] == 2:  # 合流后复跑: fmt 改文件 → 走 amend
            (repo / "x.txt").write_text("x\nformatted\n", encoding="utf-8")
        return [], [], 0

    monkeypatch.setattr(commit_mod, "run_gates", _gates)
    monkeypatch.setattr(push_mod, "run_push", lambda steps=None: (True, "推送成功 abcdef01"))
    _write_msg(repo)
    (repo / "x.txt").write_text("x\n", encoding="utf-8")
    assert commit_mod.main([]) == 0
    lines = capsys.readouterr().out.strip().splitlines()
    res = lines[-1]
    pairs = re.findall(r"([0-9a-f]{8})→([0-9a-f]{8})", "\n".join(lines[:-1]))  # 每个步骤行的「旧hash→新hash」
    assert pairs, f"没有任何 HEAD 改写步骤, 实际: {lines}"
    assert pairs[-1][1] in res, f"结果行的 hash 必须与最后一步箭头右侧一致: {lines}"
    assert [p[1] for p in pairs[:-1]] == [p[0] for p in pairs[1:]], f"步骤链必须首尾相接: {lines}"
    steps = [l for l in lines[:-1] if not l.startswith("[slice] ")]
    assert steps[0].startswith("同步: ")  # 步骤行按发生顺序排在结果行上面


# ------------------------------------------------------------------ 评审边界提示行(计划 26-11-07-0201 落点 2)


def test_review_boundary_printed_for_handwritten_remote(tmp_path, monkeypatch, capsys):
    """ScriptedGit rebase 合入远端提交且含手写文件 → 登记一行评审边界提示, 让「组合树只过了测试闸门、
    评审未覆盖远端改动」从静默变可见; 远端笔数 N 与路径如实呈现, 相交 M=0(与本批无交集)。"""
    env = _fake_rebase_repo(tmp_path, monkeypatch, remote_paths=("src/remote_new.py",))
    repo = env.a
    monkeypatch.setattr(commit_mod, "run_gates", lambda hits, ctx: ([], [], 0))
    monkeypatch.setattr(push_mod, "run_push", lambda steps=None: (True, "推送成功 abcdef01"))
    _write_msg(repo)
    (repo / "x.txt").write_text("x\n", encoding="utf-8")
    assert commit_mod.main([]) == 0
    out = capsys.readouterr().out
    m = re.search(r"评审边界: 组合树仅过测试闸门, 评审未覆盖远端 (\d+) 笔 · 路径 (.+) · 与本批相交 (\d+) 处", out)
    assert m, f"缺评审边界行: {out}"
    assert m.group(1) == "1"  # 远端合入 1 笔
    assert m.group(2) == "src/remote_new.py"  # 手写路径进提示行
    assert m.group(3) == "0"  # 与本批(x.txt)无交集


def test_review_boundary_silent_when_remote_all_bookkeeping(tmp_path, monkeypatch, capsys):
    """D3 不打条件: 远端改动全部落在配置声明的记账类前缀 → 不打提示行。
    2b 起 gen_all 死管线已删, 豁免清单单点在 bookkeeping_prefixes。"""
    env = _fake_rebase_repo(
        tmp_path, monkeypatch,
        remote_paths=("memory-bank/tasks/26-11-07-x.md",),
    )
    repo = env.a
    monkeypatch.setattr(commit_mod, "run_gates", lambda hits, ctx: ([], [], 0))
    monkeypatch.setattr(push_mod, "run_push", lambda steps=None: (True, "推送成功 abcdef01"))
    _write_msg(repo)
    (repo / "x.txt").write_text("x\n", encoding="utf-8")
    assert commit_mod.main([]) == 0
    out = capsys.readouterr().out
    assert _result(out).startswith("提交推送成功 ")
    assert "评审边界" not in out, out


def test_review_boundary_silent_when_remote_only_selection_map(tmp_path, monkeypatch, capsys):
    """26-12-22-0138 D9: 远端仅提交自动采集的 test-selection-map.json → 不打评审边界行。"""
    env = _fake_rebase_repo(tmp_path, monkeypatch,
                            remote_paths=("memory-bank/testing/test-selection-map.json",))
    repo = env.a
    monkeypatch.setattr(commit_mod, "run_gates", lambda hits, ctx: ([], [], 0))
    monkeypatch.setattr(push_mod, "run_push", lambda steps=None: (True, "推送成功 abcdef01"))
    _write_msg(repo)
    (repo / "x.txt").write_text("x\n", encoding="utf-8")
    assert commit_mod.main([]) == 0
    out = capsys.readouterr().out
    assert _result(out).startswith("提交推送成功 ")
    assert "评审边界" not in out, out


def test_review_boundary_intersection_marked(tmp_path, monkeypatch, capsys):
    """相交标注(D3): 远端改动路径 ∩ 本批清单 → M 标注点亮「远端改了本批同一批文件」; N 数远端笔数。
    本批与远端改 x.txt 的不同行 → rebase 自动合并, 相交在无冲突下也必须标出来。"""
    env = _fake_rebase_repo(tmp_path, monkeypatch, remote_paths=("x.txt", "other.txt"), remote_n=2,
                            tracked=("base.txt", "x.txt"), unstaged=("x.txt",))
    repo = env.a
    monkeypatch.setattr(commit_mod, "run_gates", lambda hits, ctx: ([], [], 0))
    monkeypatch.setattr(push_mod, "run_push", lambda steps=None: (True, "推送成功 abcdef01"))
    (repo / "x.txt").write_text("L1-local\nl2\nl3\n", encoding="utf-8")  # 本批改 line1
    _write_msg(repo)
    assert commit_mod.main([]) == 0
    out = capsys.readouterr().out
    m = re.search(r"评审边界: 组合树仅过测试闸门, 评审未覆盖远端 (\d+) 笔 · 路径 (.+) · 与本批相交 (\d+) 处", out)
    assert m, f"缺评审边界行: {out}"
    assert m.group(1) == "2"  # 两笔远端提交
    assert m.group(3) == "1"  # x.txt 与本批相交
    assert "x.txt" in m.group(2) and "other.txt" in m.group(2)  # 两条路径都在


# ------------------------------------------------------------------ 失败与例外路径


def test_gate_failure_blocks_commit(tmp_path, monkeypatch, capsys):
    env = _fake_repo(tmp_path, monkeypatch)
    monkeypatch.setattr(
        commit_mod, "run_gates", lambda hits, ctx: ([("测试闸门", "pytest -q", 1, 0.4, "boom\nE   assert False")], [], 1)
    )
    _write_msg(env.a)
    (env.a / "x.txt").write_text("x\n", encoding="utf-8")
    rc = commit_mod.main([])
    out = capsys.readouterr().out
    assert rc == 1
    assert "提交失败: 闸门「测试闸门」未过" in out
    assert "boom" in out and "pytest -q" in out  # 命令 + 末 20 行都在
    assert env.g.count("commit -F") == 0  # 未产生提交


def test_push_failure_is_partial(tmp_path, monkeypatch, capsys):
    env = _fake_repo(tmp_path, monkeypatch)
    _patch_ok_flow(monkeypatch)
    monkeypatch.setattr(push_mod, "run_push", lambda steps=None: (False, "主线推送未通过 —— rejected"))
    msg = _write_msg(env.a)
    (env.a / "x.txt").write_text("x\n", encoding="utf-8")
    rc = commit_mod.main([])
    out = capsys.readouterr().out
    assert rc == 0  # 提交这个主目标已达成 —— 补推即可, 别重提交
    assert "提交成功" in out and "未推送" in out
    assert "推送未完成: 主线推送未通过" in out and "commands run ship.push" in out
    assert not msg.exists()  # 提交已落稳(ref 通过), 消息照常消费
    assert env.g.count("commit -F") == 1


def test_no_push_skips_sync_and_push(tmp_path, monkeypatch, capsys):
    env = _fake_repo(tmp_path, monkeypatch)
    _patch_ok_flow(monkeypatch)

    def _must_not_run(steps=None):
        raise AssertionError("--no-push 不该碰同步 / 推送")

    monkeypatch.setattr(sync_mod, "run_sync", _must_not_run)
    monkeypatch.setattr(push_mod, "run_push", _must_not_run)
    msg = _write_msg(env.a)
    (env.a / "x.txt").write_text("x\n", encoding="utf-8")
    rc = commit_mod.main(["--no-push"])
    out = capsys.readouterr().out
    assert rc == 0
    assert re.fullmatch(
        r"\[slice\] 本批未触发 test\.full 闸门, 不落切片\n"
        r"提交成功 [0-9a-f]{8}\(未推送 —— 补推: commands run ship\.push\)\n", out
    ), out
    assert not msg.exists()  # --no-push 也算提交落稳, 照样消费
    assert env.g.count("commit -F") == 1


def test_warn_lines_note_on_success(tmp_path, monkeypatch, capsys):
    env = _fake_repo(tmp_path, monkeypatch)
    _patch_ok_flow(monkeypatch)
    _write_msg(env.a)
    (env.a / "想法.md").write_text("在途想法\n", encoding="utf-8")  # 真实配置的 warn_lines 命中
    rc = commit_mod.main([])
    out = capsys.readouterr().out
    assert rc == 0
    assert any(l.startswith("WARN: 已包含: 想法.md") for l in out.splitlines())  # 成功路径唯一例外(D5)
    assert env.g.count("add -- 想法.md") == 1


def test_message_kept_on_commit_fail(tmp_path, monkeypatch, capsys):
    env = _fake_repo(tmp_path, monkeypatch)
    _patch_ok_flow(monkeypatch)
    msg = _write_msg(env.a)
    (env.a / "x.txt").write_text("x\n", encoding="utf-8")
    # 让 commit 必败: 替身拦 git commit 命令本身(计划 26-11-06-0124 起空消息在机检 d7 就被拦,
    # 到不了 git commit —— 旧的"写空消息文件逼 git 拒绝"手法不再到达目标路径)
    real_run = commit_mod.git_run

    def _commit_fails(*args):
        if args and args[0] == "commit":
            return CompletedProcess(args, 1, "", "hook declined")
        return real_run(*args)

    monkeypatch.setattr(commit_mod, "git_run", _commit_fails)
    rc = commit_mod.main([])
    out = capsys.readouterr().out
    assert rc == 1
    assert "提交失败: git commit 未通过" in out
    assert msg.exists()  # 未消费: 修好后重跑还能用同一份消息
    assert env.g.head == C0


def test_message_kept_on_verify_fail(tmp_path, monkeypatch, capsys):
    env = _fake_repo(tmp_path, monkeypatch)
    _patch_ok_flow(monkeypatch)
    monkeypatch.setattr(
        commit_mod, "check_refs", lambda expect="": (False, ["  HEAD         deadbeef", "[STOP] ref 不一致"])
    )
    # ref 真丢的形态: HEAD 仍指旧 tip, 其消息与待提交消息不匹配 —— 钉住判定替身
    monkeypatch.setattr(commit_mod, "message_matches_head", lambda p: False)
    msg = _write_msg(env.a)
    (env.a / "x.txt").write_text("x\n", encoding="utf-8")
    rc = commit_mod.main([])
    out = capsys.readouterr().out
    assert rc == 1
    assert "ref 三处不一致" in out
    assert msg.exists()  # 提交可能没落稳: 保留现场不消费
    assert env.g.count("commit -F") == 1


def test_message_consumed_on_verify_fail_when_head_matches(tmp_path, monkeypatch, capsys):
    """2026-10-07 实证的残留形态: 提交已落稳(HEAD 消息 == 文件内容), 核对红只是 packed-refs
    滞后一类误报 —— 此时照常消费, 不把「已入库的消息」留在 .git 里当残骸。"""
    env = _fake_repo(tmp_path, monkeypatch,
                     responses={"log -1 --format=%B": lambda _argv: "base\n" if env_head(env) == C0 else "✨ 测试\n"},
                     check_refs_result=(False, ["  HEAD         deadbeef", "[STOP] ref 不一致"]))
    monkeypatch.setattr(commit_mod, "run_gates", lambda hits, ctx: ([], [], 0))
    msg = _write_msg(env.a)  # 不钉判定替身: commit 成功后 HEAD 消息真实等于文件内容
    (env.a / "x.txt").write_text("x\n", encoding="utf-8")
    rc = commit_mod.main([])
    out = capsys.readouterr().out
    assert rc == 1
    assert "ref 三处不一致" in out  # 失败行照发(ref 处置指引不变)
    assert "消息文件已消费" in out and "已落稳" in out
    assert "已落稳" in out and "不要重跑 ship.commit" in out  # 结果行不许与「已落稳」自相矛盾(2026-10-17)
    assert not msg.exists()  # 提交已落稳 → 不留残骸
    assert env.g.count("commit -F") == 1


def test_stale_message_residue_swept_at_entry(tmp_path, monkeypatch, capsys):
    """入口残留扫描: 约定消息文件内容 == HEAD 消息 = 上次已落库提交漏删的残骸(树净形态,
    2026-10-07 实证) → 删除 + 拒跑; 必须在「没有可提交的改动」之前拦, 否则树净时永不可达。"""
    env = _fake_repo(tmp_path, monkeypatch, responses={"log -1 --format=%B": "base\n"})
    msg = _write_msg(env.a, "base")  # HEAD 提交消息就是 "base"
    rc = commit_mod.main([])
    out = capsys.readouterr().out
    assert rc == 1
    assert "已落库提交的残留" in out and "已删除" in out
    assert not msg.exists()  # 残骸自愈
    assert env.g.count("commit -F") == 0  # 未产生新提交


def test_message_kept_when_nothing_to_commit(tmp_path, monkeypatch, capsys):
    """树净且消息与 HEAD 不匹配 = 正常待提交消息(不是残骸) → 照旧拒绝, 文件保留等改动就绪。"""
    env = _fake_repo(tmp_path, monkeypatch, responses={"log -1 --format=%B": "base\n"})
    msg = _write_msg(env.a)  # "✨ 测试" != HEAD 消息 "base"
    rc = commit_mod.main([])
    out = capsys.readouterr().out
    assert rc == 1
    assert "没有可提交的改动" in out
    assert msg.exists()
    assert env.g.count("commit -F") == 0


def test_clean_tree_ahead_routes_to_push(tmp_path, monkeypatch, capsys):
    """树净但本地领先远端 —— 即「首跑提交成功(未推送)」后再跑 ship.commit 的现场: 提交已在本地、
    只差推送。拒跑行必须直送 `commands run ship.push`(2026-10-17 实证: 旧口径把它读成
    「改动在别的 clone 或未保存」, 报告里被读成"提交丢了")。"""
    env = _fake_repo(tmp_path, monkeypatch, head=C1)
    monkeypatch.setattr(commit_mod, "resolve_main_remote", lambda cfg: ("origin", "origin.git"))
    monkeypatch.setattr(commit_mod, "resolve_branch", lambda cfg: "develop")
    monkeypatch.setattr(sync_mod, "remote_sha", lambda *a, **k: C0)
    rc = commit_mod.main([])
    out = capsys.readouterr().out
    assert rc == 1
    assert "没有可提交的改动" in out
    assert "有未推送的提交" in out and "commands run ship.push" in out and "不要重跑 ship.commit" in out
    assert env.g.count("commit -F") == 0


def test_clean_tree_in_sync_reports_nothing_to_do(tmp_path, monkeypatch, capsys):
    """树净且与远端一致 → 如实说「确实无事可做」, 别瞎指 ship.push。"""
    env = _fake_repo(tmp_path, monkeypatch, head=C1)
    monkeypatch.setattr(commit_mod, "resolve_main_remote", lambda cfg: ("origin", "origin.git"))
    monkeypatch.setattr(commit_mod, "resolve_branch", lambda cfg: "develop")
    monkeypatch.setattr(sync_mod, "remote_sha", lambda *a, **k: C1)
    rc = commit_mod.main([])
    out = capsys.readouterr().out
    assert rc == 1
    assert "没有可提交的改动" in out and "一致" in out and "无事可做" in out
    assert env.g.count("commit -F") == 0


def test_clean_tree_offline_keeps_both_exits(tmp_path, monkeypatch, capsys):
    """取不到远端真值(离线 / 未配主线) → 如实说「取不到远端真值」, 两条出路(补推 / 改动在别处)都摆出来。"""
    env = _fake_repo(tmp_path, monkeypatch)
    monkeypatch.setattr(sync_mod, "remote_sha", lambda name, branch, attempts=3: "")
    rc = commit_mod.main([])
    out = capsys.readouterr().out
    assert rc == 1
    assert "取不到远端真值" in out and "commands run ship.push" in out and "别的 clone" in out
    assert env.g.count("commit -F") == 0


def _fake_verify_repo(tmp_path, monkeypatch, *, head=C0, branch_ref=None, loose=None, packed=None,
                      status="", pack_rc=0, pack_updates=False):
    """check_refs 的脚本化现场: 三处 ref 值由 .git 文件 + git 响应声明, 零真子进程。"""
    a = tmp_path / "a"
    (a / ".git" / "refs" / "heads").mkdir(parents=True)
    branch_ref = head if branch_ref is None else branch_ref
    loose = head if loose is None else loose
    if loose is not None:
        (a / ".git" / "refs" / "heads" / "develop").write_text(loose + "\n", encoding="utf-8")
    if packed is not None:
        (a / ".git" / "packed-refs").write_text(
            f"# pack-refs with: peeled fully-peeled sorted \n{packed} refs/heads/develop\n", encoding="utf-8")
    monkeypatch.setattr(verify_ref_mod, "REPO", a)
    monkeypatch.setattr(verify_ref_mod, "BRANCH", "develop")

    def _pack(*args, **kwargs):
        if pack_updates:
            (a / ".git" / "packed-refs").write_text(
                f"# pack-refs with: peeled fully-peeled sorted \n{head} refs/heads/develop\n", encoding="utf-8")
        return CompletedProcess(["git", "pack-refs", "--all"], pack_rc, "", "")

    g = ScriptedGit(head=head, responses={
        "rev-parse refs/heads/develop": (branch_ref or "") + "\n",
        "status --porcelain": status,
    })
    monkeypatch.setattr(verify_ref_mod, "git", g.git)
    monkeypatch.setattr(verify_ref_mod, "git_run", _pack)
    return SimpleNamespace(a=a, g=g)


def test_check_refs_pass_on_fresh_repo(tmp_path, monkeypatch):
    env = _fake_verify_repo(tmp_path, monkeypatch, head=C0)
    ok, detail = verify_ref_mod.check_refs()
    assert ok and detail == []
    assert env.g.count("rev-parse HEAD") == 1 and env.g.count("status --porcelain") == 1


def test_classify_form_pure():
    """停手形态分流纯函数: 三处本地真值(HEAD/refs/heads/loose)一致且仅 packed 落后 → packed_stale;
    其余(指针被回退/丢失、packed 一致或未 pack) → branch_rollback。"""
    sha, old = "a" * 40, "b" * 40
    assert verify_ref_mod.classify_form(sha, sha, sha, old) == "packed_stale"
    assert verify_ref_mod.classify_form(sha, sha, sha, sha) == "branch_rollback"  # packed 一致
    assert verify_ref_mod.classify_form(sha, sha, sha, "") == "branch_rollback"  # 未 pack
    assert verify_ref_mod.classify_form(sha, old, old, old) == "branch_rollback"  # HEAD 领先指针
    assert verify_ref_mod.classify_form(sha, old, "", old) == "branch_rollback"  # loose 丢失


def test_check_refs_packed_stale_autoheals(tmp_path, monkeypatch):
    """v5(2026-10-31): HEAD==refs/heads==loose、仅 packed-refs 落后 → 自动 git pack-refs --all
    并放行(ok=True); v7(2026-11-05)起成功自愈静默(无信息行, 排障开关开着也不输出)。"""
    env = _fake_verify_repo(tmp_path, monkeypatch, head=C1, packed=C0, pack_updates=True,
                            status="?? new.txt\n")  # 提交只写 loose → packed 落后
    monkeypatch.setenv(verify_ref_mod.DEBUG_ENV, "1")  # 排障开关不影响成功路径的静默
    ok, detail = verify_ref_mod.check_refs()
    assert ok
    assert detail == []  # 成功自愈静默: 不向用户输出提醒行
    # 修复真实生效: packed 已刷新到 HEAD —— 再核一遍直接干净通过(无信息行)
    assert verify_ref_mod.packed_ref("develop") == C1
    ok2, detail2 = verify_ref_mod.check_refs()
    assert ok2 and detail2 == []


def test_check_refs_packed_stale_passes_when_heal_fails(tmp_path, monkeypatch):
    """v5 B 判据: pack-refs --all 刷不动(非 0)也放行 —— git 解析 ref 时 loose 优先于 packed,
    HEAD==refs/heads==loose 三处一致即落稳, packed 落后仅是噪音; v7(2026-11-05)起说明行
    默认静默, 仅 COMMAND_FLOW_DEBUG=1 时可见(排障出口), 两种模式都不失败。"""
    _fake_verify_repo(tmp_path, monkeypatch, head=C1, packed=C0, pack_rc=1,
                      status="?? new.txt\n")  # pack-refs --all 刷不动(rc=1), packed 仍落后
    monkeypatch.delenv(verify_ref_mod.DEBUG_ENV, raising=False)  # 宿主 shell 可能留着排障开关
    ok, detail = verify_ref_mod.check_refs()
    assert ok and detail == []  # 正常路径: 放行且不暴露 ref 细节
    monkeypatch.setenv(verify_ref_mod.DEBUG_ENV, "1")
    ok_d, detail_d = verify_ref_mod.check_refs()
    text = "\n".join(detail_d)
    assert ok_d
    assert "未生效" in text and "放行" in text
    assert "[STOP]" not in text


def test_check_refs_branch_rollback_routes_to_rollback_entry(tmp_path, monkeypatch):
    """分支指针真被回退/丢失(HEAD 与 refs/heads/loose 不一致) → 仍送「分支 ref 被回退」条目
    (format-patch 留底 + update-ref 锚点 + reset --soft)。"""
    _fake_verify_repo(tmp_path, monkeypatch, head=C1, branch_ref=C0, loose=C0, packed=C0)
    # HEAD 前移但 refs/heads/loose 都停在 C0 → 指针被回退形态
    ok, detail = verify_ref_mod.check_refs()
    text = "\n".join(detail)
    assert not ok
    assert "分支 ref 被回退" in text
    assert "update-ref refs/heads/develop" in text
    assert "git pack-refs --all" not in text


def test_review_trace_gate_wired():
    """评审留痕闸门必须挂在提交路径上(2026-11-06 分批评审, report 26-11-06-0723)。

    守的是「闸门被删/被注释掉」这种静默失效 —— 2026-10-11 的静默红教训: 能判红却不在闸门里,
    等于没有。三条一起查: 条目在 + auto=true + 每次提交都跑(触发条件是按累计行数, 不是按路径)。
    """
    import tomllib

    root = Path(__file__).resolve().parents[3]
    cfg = tomllib.loads((root / ".commands/my-commit-flow/.my-commit-flow.toml").read_text(encoding="utf-8"))
    hits = [g for g in cfg.get("gates", []) if any("review.trace" in cmd for cmd in g.get("run", []))]
    assert hits, "提交闸门里没有 review.trace —— 评审留痕的强制面被拆掉了"
    gate = hits[0]
    assert gate.get("auto") is True, "review.trace 必须 auto=true(只打印等于没挂)"
    assert gate.get("match") == [""], "review.trace 必须每次提交都跑(判据是累计行数, 按路径匹配永远命中不了)"


def test_review_trace_script_and_task_wired():
    """跨包契约: 闸门脚本在位 + review.trace 登记进 review 包(命令单点)。"""
    import tomllib

    root = Path(__file__).resolve().parents[3]
    review_dir = root / ".agents" / "skills" / "code-review"
    if not review_dir.is_dir():
        pytest.skip("单拷环境仅含 commands 引擎 + my-commit-flow, 无 code-review 包; 本仓全量仍真实执行")

    assert (root / ".agents/skills/code-review/scripts/check_review_trace.py").exists(), "闸门脚本不在盘上"
    assert (review_dir / "commands.toml").is_file(), "code-review 包 commands.toml 不在盘上"
    rcfg = tomllib.loads((review_dir / "commands.toml").read_text(encoding="utf-8"))
    assert "review.trace" in rcfg["tasks"], "review.trace 没登记进 review 包(命令单点)"
    assert "<args>" in rcfg["tasks"]["review.trace"]["run"][0], "引擎要求 <args> 占位符才接参"


def test_always_gate_hits_even_on_empty_change_list():
    """`match=[""]` = 每次提交都跑 —— 纯删除提交时改动清单为空也必须命中。

    2026-11-06 分批评审实测: commit.py 传给闸门的是 `present`(工作区仍存在的路径), 纯删除提交
    它是空的, 于是 `match=[""]` 的评审留痕闸门**根本不跑**, 删 500 行可零评审入库。
    """
    from _pipeline import gates_for

    gates = [{"match": [""], "run": ["x"], "note": "always"}, {"match": ["src/*"], "run": ["y"], "note": "src"}]
    assert [g["note"] for g in gates_for([], gates)] == ["always"]
    assert [g["note"] for g in gates_for(["src/a.py"], gates)] == ["always", "src"]


# ------------------------------------------------------------------ 凭据复用接线(计划 26-12-01-0327 P3)


def _src_gate() -> dict:
    """无 <changed:> 占位符的 src 面闸门 —— 指纹可算, 才能验凭据复用。"""
    return {"match": ["src/*"], "run": ["echo gate"], "auto": True, "timeout": 30, "note": "src 闸门"}


def _patch_reuse_gate(monkeypatch) -> list[list[str]]:
    """装 src 闸门 + 计数 run_gates 替身; 返回替身收到的 changed 清单列表。"""
    cfg = dict(_CFG_ALLOW)
    cfg["gates"] = [_src_gate()]
    monkeypatch.setattr(commit_mod, "load_config", lambda: (cfg, PKG / ".my-commit-flow.toml"))
    calls: list[list[str]] = []

    def _gates(hits, ctx):
        calls.append(list(ctx["changed"]))
        return [], [], 0

    monkeypatch.setattr(commit_mod, "run_gates", _gates)
    return calls


def _patch_first_commit_fails(monkeypatch) -> None:
    """首跑 git commit 失败(消息保留、树不变), 第二跑起真实提交 —— 制造「同树再跑一次」现场。

    不能拿 ref 核对失败来制造: 那发生在提交之后, 树已被提交改写, 第二跑就不是同树了。
    """
    real_git_run = commit_mod.git_run
    commits: list[object] = []

    def _git_run(*args, **kwargs):
        if args and args[0] == "commit":
            commits.append(1)
            if len(commits) == 1:
                return CompletedProcess(args, 1, "", "hook declined")
        return real_git_run(*args, **kwargs)

    monkeypatch.setattr(commit_mod, "git_run", _git_run)
    monkeypatch.setattr(commit_mod, "check_refs", lambda *a, **k: (True, []))


def _setup_untouched_tree(repo, monkeypatch) -> list[list[str]]:
    """src/a.py 留工作区不提交: 首跑写绿凭据 + commit 红停手, 树保持原样供第二跑复用。"""
    calls = _patch_reuse_gate(monkeypatch)
    _patch_first_commit_fails(monkeypatch)
    _write_msg(repo)
    (repo / "src").mkdir(exist_ok=True)
    (repo / "src" / "a.py").write_text("x = 1\n", encoding="utf-8")
    return calls


def test_commit_no_gate_reuse_forwards_env(tmp_path, monkeypatch, capsys) -> None:
    """--no-gate-reuse 只透传强制旗标给命令层; 两轮闸门照跑, 调度层不判缓存。"""
    env = _fake_repo(tmp_path, monkeypatch)
    calls = _setup_untouched_tree(env.a, monkeypatch)
    monkeypatch.delenv(commit_mod.FORCE_ENV, raising=False)
    assert commit_mod.main(["--no-push"]) == 1  # 首跑 commit 红停手
    assert len(calls) == 1
    capsys.readouterr()

    assert commit_mod.main(["--no-push", "--no-gate-reuse"]) == 0
    assert len(calls) == 2  # 强制真跑只影响命令层, 调度层照跑闸门
    assert os.environ.get(commit_mod.FORCE_ENV) == "1"
    assert "闸门复用" not in capsys.readouterr().out
    assert env.g.count("commit -F") == 1  # 首跑被 hook 替身拦在接缝外, 第二跑落地记入接缝


def test_commit_no_gate_reuse_argparse_accepted():
    src = Path(commit_mod.__file__).read_text(encoding="utf-8")
    assert 'add_argument("--no-gate-reuse"' in src
    assert 'os.environ[FORCE_ENV] = "1"' in src  # 静态钉面: 旗标只透传, 不进闸门调用


def test_post_rebase_rerun_runs_same_gates(tmp_path, monkeypatch, capsys):
    """合流后步骤 6 复跑仍走同一批闸门命令 —— 复用由命令自己判, 调度层不摘闸门。"""
    env = _fake_repo(tmp_path, monkeypatch)
    calls = _patch_reuse_gate(monkeypatch)

    def _rebase_sync(steps=None):
        env.g.head = C2  # run_sync 里 rebase 改写了 HEAD → 触发合流后闸门复跑
        return True, f"已同步 {C2[:8]}"

    monkeypatch.setattr(sync_mod, "run_sync", _rebase_sync)
    monkeypatch.setattr(push_mod, "run_push", lambda steps=None: (True, "推送成功 abcdef01"))
    _write_msg(env.a)
    (env.a / "src").mkdir(exist_ok=True)
    (env.a / "src" / "a.py").write_text("x = 1\n", encoding="utf-8")

    assert commit_mod.main([]) == 0
    assert len(calls) == 2  # 提交前一轮 + 合流后复跑一轮
    assert calls[0] == ["src/a.py"] and calls[1] == ["src/a.py"]
    assert _result(capsys.readouterr().out).startswith(f"提交推送成功 {C2[:8]}")
    assert env.g.head == C2


# ------------------------------------------------------------------ 机械基线切片(S3b)

SLICE_REL = "memory-bank/testing/baselines/26-12-06-1200-auto-abcdef12.md"


def _full_gate_note(hits) -> str:
    """取命中 test.full 的那条闸门 note, 钉住 full_gate_hit 的判据面。"""
    notes = [str(g.get("note", "")) for g in hits if "test.full" in " ".join(str(x) for x in g.get("run", []))]
    assert notes and notes[0], "harness 必须命中真实 test.full 闸门"  # F4: 防 full_gate_hit 恒 False 回归
    return notes[0]


def _record_added(monkeypatch, env) -> list[str]:
    """从脚本化 git 接缝的调用记录里取逐路径 add 的参数(不起真 git)。"""
    return [call[2] for call in env.g.calls if call[:2] == ("add", "--")]


def test_commit_auto_attaches_generated_slice(tmp_path, monkeypatch, capsys):
    """F4: 改动面命中 test.full → full_gate_hit 必为 True; 报告 reused=False → 切片照常落盘。"""
    env = _fake_repo(tmp_path, monkeypatch)
    repo = env.a
    _patch_ok_flow(monkeypatch)
    slice_file = repo / SLICE_REL
    slice_file.parent.mkdir(parents=True, exist_ok=True)
    slice_file.write_text("# 1 passed —— auto\n", encoding="utf-8")  # 让主流程真走到 git add

    def _gates(hits, ctx):
        assert _full_gate_note(hits)  # 本用例的 hits 必须含 full 闸门
        return [], [], 0

    monkeypatch.setattr(commit_mod, "run_gates", _gates)

    def _recorder(**kw):
        assert kw["full_gate_hit"] is True, kw  # F4: 钉住 full_gate_hit, 防恒 False 回归
        assert kw["full_gate_reused"] is False, kw  # 真跑轮报告无 reused 字段时按 False 处理
        return SLICE_REL, f"[slice] 已自动生成 {SLICE_REL}"

    monkeypatch.setattr(commit_mod._slice_auto, "auto_attach", _recorder)
    _write_msg(repo)
    (repo / "tests").mkdir(exist_ok=True)  # tests/* 命中真实 test.full 闸门(match = src/*, tests/*)
    (repo / "tests" / "t.py").write_text("def test_x(): pass\n", encoding="utf-8")
    assert commit_mod.main([]) == 0
    out = capsys.readouterr().out
    assert f"[slice] 已自动生成 {SLICE_REL}" in out
    assert SLICE_REL in _record_added(monkeypatch, env)
    assert env.g.count("commit -F") == 1


def test_commit_full_gate_reused_report_no_slice(tmp_path, monkeypatch, capsys):
    """命令自己写 reused=True → commit.py 从报告读出并转发, 未真跑 full → 不暂存切片。"""
    env = _fake_repo(tmp_path, monkeypatch)
    repo = env.a
    _patch_ok_flow(monkeypatch)
    reports = repo / ".test-reports"
    reports.mkdir(exist_ok=True)
    (reports / "last.json").write_text('{"reused": true}', encoding="utf-8")

    def _gates(hits, ctx):
        assert _full_gate_note(hits)
        return [], [], 0

    monkeypatch.setattr(commit_mod, "run_gates", _gates)

    def _recorder(**kw):
        assert kw["full_gate_hit"] is True, kw
        assert kw["full_gate_reused"] is True, kw  # 报告信号原样转发
        return None, "[slice] 本轮命令层复用, 未真跑 full, 不落切片"

    monkeypatch.setattr(commit_mod._slice_auto, "auto_attach", _recorder)
    _write_msg(repo)
    (repo / "src").mkdir(exist_ok=True)  # src/* 命中真实 test.full 闸门
    (repo / "src" / "a.py").write_text("x = 1\n", encoding="utf-8")
    assert commit_mod.main([]) == 0
    out = capsys.readouterr().out
    assert "[slice] 本轮命令层复用, 未真跑 full, 不落切片" in out
    assert SLICE_REL not in _record_added(monkeypatch, env)  # 复用轮不暂存切片
    assert env.g.count("commit -F") == 1


def test_commit_slice_error_blocks_commit(tmp_path, monkeypatch, capsys):
    """切片生成失败 = 一行原因 + 立即停手, 不带着缺失切片走到 git commit。"""
    env = _fake_repo(tmp_path, monkeypatch)
    repo = env.a
    _patch_ok_flow(monkeypatch)

    def _raise(**kw):
        raise commit_mod._slice_auto.SliceError("闸门报告缺失或不可读: .test-reports/last.json")

    monkeypatch.setattr(commit_mod._slice_auto, "auto_attach", _raise)
    msg = _write_msg(repo)
    (repo / "x.txt").write_text("x\n", encoding="utf-8")
    assert commit_mod.main([]) == 1
    assert capsys.readouterr().out == ("提交失败: 自动基线切片未生成 —— 闸门报告缺失或不可读: .test-reports/last.json\n")
    assert msg.exists()  # 提交未发生 → 消息文件保留
    assert env.g.count("commit -F") == 0
    assert env.g.count("add --") == 0


# ------------------------------------------------------------------ 基线切片裁剪(S2, 计划 26-12-11-1024)

# 必须比 SLICE_REL(26-12-06)更旧, 否则保留集把它一起留下(新切片强制纳入)
PRUNE_OLD_REL = "memory-bank/testing/baselines/26-11-01-0000-auto-11111111.md"


def _stub_full_gate(monkeypatch) -> None:
    """让闸门替身全绿, 使 main 走到 auto_attach 的落切片分支。"""
    def _gates(hits, ctx):
        return [], [], 0

    monkeypatch.setattr(commit_mod, "run_gates", _gates)


def test_commit_prune_appends_deleted_to_stage(tmp_path, monkeypatch, capsys):
    """真跑 full 的提交: 裁剪删掉的物理路径进 to_stage, 复用既有 rm --cached 路径进同一笔提交。"""
    env = _fake_repo(tmp_path, monkeypatch)
    repo = env.a
    _patch_ok_flow(monkeypatch)
    _stub_full_gate(monkeypatch)
    # 旧切片已在索引里(脚本化 ls-files 命中), 供裁剪删除后走 rm --cached 登记删除
    old = repo / PRUNE_OLD_REL
    old.parent.mkdir(parents=True, exist_ok=True)
    old.write_text("# old\n", encoding="utf-8")
    real_git_run = commit_mod.git_run

    def _indexed_files(*args, **kwargs):
        if args[:2] == ("ls-files", "--") and args[2] == PRUNE_OLD_REL:
            return FakeProc(PRUNE_OLD_REL + "\n")
        return real_git_run(*args, **kwargs)

    monkeypatch.setattr(commit_mod, "git_run", _indexed_files)

    def _recorder(**kw):
        return SLICE_REL, f"[slice] 已自动生成 {SLICE_REL}"

    monkeypatch.setattr(commit_mod._slice_auto, "auto_attach", _recorder)
    slice_file = repo / SLICE_REL
    slice_file.parent.mkdir(parents=True, exist_ok=True)
    slice_file.write_text("# 1 passed —— auto\n", encoding="utf-8")
    _write_msg(repo)
    (repo / "tests").mkdir(exist_ok=True)
    (repo / "tests" / "t.py").write_text("def test_x(): pass\n", encoding="utf-8")

    assert commit_mod.main([]) == 0
    out = capsys.readouterr().out
    assert "[prune]" in out
    assert ("rm", "--cached", "--", PRUNE_OLD_REL) in env.g.calls  # 被删路径复用了 rm --cached
    assert ("add", "--", SLICE_REL) in env.g.calls
    assert not old.exists()
    assert env.g.count("commit -F") == 1


def test_commit_reuse_round_skips_prune(tmp_path, monkeypatch, capsys):
    """命令层复用轮(slice_path 空)不裁剪, 不打 prune 行。"""
    env = _fake_repo(tmp_path, monkeypatch)
    repo = env.a
    _patch_ok_flow(monkeypatch)
    reports = repo / ".test-reports"
    reports.mkdir(exist_ok=True)
    (reports / "last.json").write_text('{"reused": true}', encoding="utf-8")

    def _recorder(**kw):
        assert kw["full_gate_reused"] is True, kw
        return None, "[slice] 本轮命令层复用, 未真跑 full, 不落切片"

    monkeypatch.setattr(commit_mod._slice_auto, "auto_attach", _recorder)

    def _must_not_prune(*args, **kwargs):
        raise AssertionError("复用轮不该触发裁剪")

    monkeypatch.setattr(commit_mod._slice_auto, "prune_slices", _must_not_prune)
    _write_msg(repo)
    (repo / "x.txt").write_text("x\n", encoding="utf-8")
    assert commit_mod.main([]) == 0
    assert "[prune]" not in capsys.readouterr().out


def test_commit_selective_report_skips_slice_and_prune(tmp_path, monkeypatch, capsys):
    """S5/D12: 报告带 drop_baseline_slice=True → auto_attach 给空 path, prune 也一起跳过。"""
    env = _fake_repo(tmp_path, monkeypatch)
    repo = env.a
    _patch_ok_flow(monkeypatch)
    _stub_full_gate(monkeypatch)  # full 闸门真跑命中, 无复用 —— 只靠报告旗标拦切片
    reports = repo / ".test-reports"
    reports.mkdir(exist_ok=True)
    (reports / "last.json").write_text('{"drop_baseline_slice": true, "rc": 0}', encoding="utf-8")

    def _must_not_prune(*args, **kwargs):
        raise AssertionError("选择化轮不该触发裁剪")

    monkeypatch.setattr(commit_mod._slice_auto, "prune_slices", _must_not_prune)
    _write_msg(repo)
    (repo / "tests").mkdir(exist_ok=True)
    (repo / "tests" / "t.py").write_text("def test_x(): pass\n", encoding="utf-8")

    assert commit_mod.main([]) == 0
    out = capsys.readouterr().out
    assert "[slice] 选择化轮(不当基线), 不落切片" in out
    assert "[prune]" not in out
    assert not (repo / SLICE_REL).exists()
    assert SLICE_REL not in _record_added(monkeypatch, env)
    assert env.g.count("commit -F") == 1


def _slice_report(**overrides) -> dict:
    report = {
        "ts": "2026-12-06T12:00:00+08:00",
        "head": "abcdef1234567890abcdef1234567890abcdef12",
        "branch": "work/test-selection-coverage-p1",
        "platform": "test-platform",
        "reason": "S5 report wiring",
        "rc": 0,
        "passed": 42,
        "skipped": 1,
        "failed": 0,
        "duration_s": 1.5,
        "coverage_percent": 88.5,
        "statements": 100,
        "missed": 10,
    }
    report.update(overrides)
    return report


# 合成夹具: 与真模板逐字等价, 供单拷环境(只带 commands 引擎 + 本包)自持落盘。
_SYNTHETIC_BASELINE_TEMPLATE = (
    "# @@TOTAL@@ —— @@TITLE@@\n"
    "\n"
    "> 摘要: @@SUMMARY@@\n"
    "> 基线时间: @@TIME@@\n"
    "\n"
    "## 验收数字\n"
    "\n"
    "@@NUMBERS@@\n"
)


def _seed_slice_template(repo: Path) -> None:
    dst = repo / ".agents" / "skills" / "memory-bank" / "templates" / "baseline.md"
    dst.parent.mkdir(parents=True, exist_ok=True)
    src = REPO_ROOT / ".agents" / "skills" / "memory-bank" / "templates" / "baseline.md"
    text = src.read_text(encoding="utf-8") if src.is_file() else _SYNTHETIC_BASELINE_TEMPLATE
    dst.write_text(text, encoding="utf-8")


@pytest.mark.parametrize("report_overrides", [
    {},  # 旧报告: 无 mode / drop_baseline_slice 字段
    {"mode": "collect", "drop_baseline_slice": False},  # 采集轮: 权威轮
], ids=["old-report-no-field", "collect-round"])
def test_commit_false_report_paths_land_slice_and_prune(tmp_path, monkeypatch, capsys, report_overrides):
    """S5/D12: 旧报告 / collect 报告走真 auto_attach → 切片落盘 + prune 照常发生。"""
    env = _fake_repo(tmp_path, monkeypatch)
    repo = env.a
    _patch_ok_flow(monkeypatch)
    _stub_full_gate(monkeypatch)
    _seed_slice_template(repo)
    old = repo / PRUNE_OLD_REL
    old.parent.mkdir(parents=True, exist_ok=True)
    old.write_text("# old\n", encoding="utf-8")
    reports = repo / ".test-reports"
    reports.mkdir(exist_ok=True)
    (reports / "last.json").write_text(
        json.dumps(_slice_report(**report_overrides), ensure_ascii=False), encoding="utf-8"
    )
    _write_msg(repo)
    (repo / "tests").mkdir(exist_ok=True)
    (repo / "tests" / "t.py").write_text("def test_x(): pass\n", encoding="utf-8")

    assert commit_mod.main([]) == 0
    out = capsys.readouterr().out
    assert f"[slice] 已自动生成 {SLICE_REL}" in out
    assert "[prune]" in out and "[slice] 选择化轮" not in out
    assert (repo / SLICE_REL).is_file()
    assert not old.exists()
    assert SLICE_REL in _record_added(monkeypatch, env)
    assert env.g.count("commit -F") == 1


@pytest.mark.parametrize("report_text", [None, "{bad", "[]"], ids=["missing", "bad-json", "non-dict"])
def test_commit_missing_or_corrupt_report_passes_drop_false(tmp_path, monkeypatch, capsys, report_text):
    """缺报告/坏 JSON/非 dict 不得被误判成选择化轮: drop_baseline_slice 必须传 False。"""
    env = _fake_repo(tmp_path, monkeypatch)
    repo = env.a
    _patch_ok_flow(monkeypatch)
    _stub_full_gate(monkeypatch)
    if report_text is not None:
        reports = repo / ".test-reports"
        reports.mkdir(exist_ok=True)
        (reports / "last.json").write_text(report_text, encoding="utf-8")
    seen: dict = {}

    def _recorder(**kw):
        seen["drop"] = kw["drop_baseline_slice"]
        return None, "[slice] 报告无效(替身)"

    monkeypatch.setattr(commit_mod._slice_auto, "auto_attach", _recorder)
    _write_msg(repo)
    (repo / "tests").mkdir(exist_ok=True)
    (repo / "tests" / "t.py").write_text("def test_x(): pass\n", encoding="utf-8")

    assert commit_mod._report_drop_baseline_slice(repo) is False
    assert commit_mod.main([]) == 0
    assert seen["drop"] is False
    assert "[slice] 报告无效(替身)" in capsys.readouterr().out


def test_commit_prune_error_blocks_commit(tmp_path, monkeypatch, capsys):
    """裁剪失败 = 一行原因 + 立即停手, 不带着半截裁剪走到 git commit。"""
    env = _fake_repo(tmp_path, monkeypatch)
    repo = env.a
    _patch_ok_flow(monkeypatch)
    _stub_full_gate(monkeypatch)

    def _recorder(**kw):
        return SLICE_REL, f"[slice] 已自动生成 {SLICE_REL}"

    monkeypatch.setattr(commit_mod._slice_auto, "auto_attach", _recorder)

    def _raise(*args, **kwargs):
        raise commit_mod._slice_auto.SliceError("删除旧切片失败: x.md (占锁)")

    monkeypatch.setattr(commit_mod._slice_auto, "prune_slices", _raise)
    msg = _write_msg(repo)
    slice_file = repo / SLICE_REL
    slice_file.parent.mkdir(parents=True, exist_ok=True)
    slice_file.write_text("# 1 passed —— auto\n", encoding="utf-8")
    (repo / "tests").mkdir(exist_ok=True)
    (repo / "tests" / "t.py").write_text("def test_x(): pass\n", encoding="utf-8")

    assert commit_mod.main([]) == 1
    out = capsys.readouterr().out
    assert out.endswith("提交失败: 基线切片裁剪失败 —— 删除旧切片失败: x.md (占锁)\n"), out
    assert msg.exists()  # 提交未发生 → 消息文件保留
    assert env.g.count("commit -F") == 0
    assert env.g.count("add --") == 0
