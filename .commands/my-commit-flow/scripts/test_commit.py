"""commit.py 守阵 —— 编排合一 + 一行输出契约。真实临时仓库测 git 路径, 外部依赖按需替身:
闸门 / push 一律替身; 同步在编排语义用例里替身, 在真仓场景用例里真跑(见 2026-10-04 提交先行节)。

## 测试计划
- test_stage_plan_*                       暂存计划: 全量 / 子集(omitted 去重可见) / 拒批量 / 红线 / 空改动
                                          (红线 glob 口径 2026-11-17 S4: 嵌套/带后缀仍拦, 裸串=精确)
- test_omitted_note_*                     子集提示按索引状态分组(issue 26-10-16-1523): 已暂存仍随整索引进本笔 / 未暂存不进本笔 / 示例截断且空组不列
- test_message_default_path               约定消息路径 = <root>/.git/COMMIT_MSG_AI.txt
- test_message_missing_fails_early        消息缺失 → 提交失败一行, 不碰 git 写操作
- test_full_commit_push_one_line          全流程无合流 → 零步骤行, 结果独占一行「提交推送成功 <hash>」; 消息文件消费即删
- test_staged_delete_skips_add            已暂存的删除: 逐路径 add 不再撞 pathspec 落空(issue 26-09-28-0128)
- test_unstaged_delete_uses_rm_cached     未暂存的删除: 工作区无而索引有 → rm --cached 登记删除(issue 26-09-28-0128)
- test_subset_note_matches_committed_content  真仓: 子集提示与提交面逐条对齐(已暂存组真在 HEAD, 未暂存组真不在; issue 26-10-16-1523)
- test_sync_offline_after_commit_partial  提交先行: 同步失败(离线)在提交落稳之后 → 推送未完成, 退出码 0
- test_sync_conflict_line_passthrough     冲突类失败行原样透传(约定模板无缝拼接), 不再附死锁护栏
- test_remote_moved_rebases_before_push   真仓: 远端前移 → 提交后 rebase 保线性, 结果行报改写后的新 hash(上方留 rebase 步骤行)
- test_head_rewrite_trace_ends_at_result_hash  步骤链不变量: 链尾 == 结果行 hash · 相邻两步首尾相接 · 顺序在结果行上面
- test_remote_conflict_reports_partial    真仓: 同文件冲突 → rebase 自动回滚 → 提交成功(未推送) + 冲突模板
- test_post_rebase_gates_rerun_on_diverge 真仓: rebase 合入远端 → 闸门复跑一轮(共两轮, 同一份清单)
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
- test_post_rebase_rerun_real_kb_gate_*  同 issue 的真闸门契约(不替身: 临时仓库真跑编排 + 真 kb.gate 脚本,
                                          仓库无 memory-bank skill 时跳过): 远端改他人档案与不挂档案件 → 绿并推送 /
                                          远端没碰 KB → 绿并推送 / 本批新建的零事件档案复跑仍绿(守基线钉子) /
                                          落库后的本批档案被写坏且树净 → 复跑红不推送(真红对照, 红只可能来自清单通道);
                                          绿用例同时断言闸门真跑了两轮、远端 tip 已是 HEAD 祖先
- test_first_round_real_kb_gate_delete_only_batch_is_red_with_count
                                          纯删除批次首轮即红且指明「只有 N 个删除件」, 不再误报「未关联」
- test_first_round_real_kb_gate_keeps_non_ascii_path_in_list
                                          中文文件名: 闸门子进程关 UTF-8 模式(cp936 宿主态)跑, 清单仍完整、绿并推送
- test_kb_gate_through_commands_engine_honours_batch_channel
                                          经命令引擎真跑 kb.gate(与闸门配置同一条调用路): 清单文件 + 基线钉子两条通道生效
- test_post_rebase_rerun_cleanup_survives_gate_crash
                                          复跑轮闸门执行抛异常: 清单文件 / 阶段标记 / 两条 env 仍清干净
- test_post_rebase_gate_red_blocks_push   真仓: 复跑红 → 推送未完成 + 修复指引, 不推送, 登记评审边界行(未过措辞)
- test_post_rebase_gate_dirty_amends      真仓: 复跑的 fmt 类闸门又改文件 → amend 折进未推送 tip
- test_post_rebase_pack_changed_leaves_hint 真仓: 合流改动了本包 → 登记一行「仍按启动版本运行, 重跑以采用新版本」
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
                                          落点 2(计划 26-11-07-0201): rebase 真合入远端且含手写文件
                                          → 登记一行评审边界(远端 N 笔 / 路径 / 相交 M 数值正确)
- test_review_boundary_silent_when_remote_all_bookkeeping
                                          D3 不打条件: 远端改动全在记账类/生成物(gen_all --list 桩
                                          先入 base + tasks/ 前缀) → 不打提示行
- test_review_boundary_intersection_marked 落点 2 相交标注: 远端两笔、其中 x.txt 与本批同一文件
                                          → N=2 且 M=1, 两条路径都在提示行
- test_commit_reuses_same_tree_gate        凭据复用(P3): 首跑绿写凭据后树不变再跑 → run_gates 替身零调用
- test_commit_no_gate_reuse_forces         --no-gate-reuse 参数透传 → 替身照跑(参数解析同测)
- test_commit_no_gate_reuse_argparse_accepted  静态钉面: 两参都进 argparse(main 直接吃参数)
- test_post_rebase_rerun_also_reuses       合流后步骤 6 复跑也走同一凭据判定: 树未变不再真跑
- test_commit_auto_attaches_generated_slice  S3b/F4: 改动面命中 test.full → full_gate_hit=True;
                                          非 full 闸门复用被滤掉(F1), 切片路径进 add 清单并随本笔落库
- test_commit_full_gate_reuse_forwarded_no_slice
                                          F4: full 闸门自身复用行原样转发, 不落切片(未真跑 full)
- test_commit_slice_error_blocks_commit     S3b: SliceError 一行原因停手, git commit 前返回 1
- test_commit_prune_appends_deleted_to_stage  S2(26-12-11-1024): 新切片写盘后裁剪, 被删路径进 to_stage 走 rm --cached
- test_commit_reuse_round_skips_prune      S2: 复用轮(slice_path 空)零裁剪, 不打 prune 行
- test_commit_selective_report_skips_slice_and_prune  S5/D12: 报告 drop_baseline_slice=True →
                                          空 path + 零裁剪(选择化轮不落切片)
- test_commit_false_report_paths_land_slice_and_prune  旧报告(无字段)/collect(false) 走真 auto_attach:
                                          切片落盘 + prune 发生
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

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

import _gate_cache as cache  # noqa: E402
import _pipeline as pipeline_mod  # noqa: E402
import commit as commit_mod  # noqa: E402
import msg_check as msg_check_mod  # noqa: E402
import push as push_mod  # noqa: E402
import sync as sync_mod  # noqa: E402
import verify_ref as verify_ref_mod  # noqa: E402
from _pipeline import run_capture  # noqa: E402
from _ship_config import config_problems  # noqa: E402

PKG = Path(__file__).resolve().parent.parent
REPO_ROOT = Path(__file__).resolve().parents[3]
RED = ["*config.yml*", "*auto-qb-data/*"]  # 与真实 .my-commit-flow.toml 同款 glob 口径(2026-11-17 S4)


def _git(cwd: Path, *args: str) -> str:
    # 走 run_capture: 同批真实临时仓库用例共用防挂死入口(根因见 _pipeline.run_capture 注释)。
    proc = run_capture(["git", *args], cwd=cwd)
    assert proc.returncode == 0, f"git {' '.join(args)} 失败: {proc.stderr}"
    return proc.stdout.strip()


def _commit_file(repo: Path, name: str, content: str, msg: str) -> None:
    (repo / name).write_text(content, encoding="utf-8")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-m", msg)


@pytest.fixture()
def repo(tmp_path, monkeypatch):
    """带 bare 远端的工作仓(已推送 base 提交); cwd 钉在仓内, find_root / verify_ref 钉到仓根。"""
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
    monkeypatch.setattr(commit_mod, "find_root", lambda: a)
    # 真 check_refs 用例需要: verify_ref 的 REPO / BRANCH 是 import 时定死的模块级值
    monkeypatch.setattr(verify_ref_mod, "REPO", a)
    monkeypatch.setattr(verify_ref_mod, "BRANCH", "develop")
    return a


def _push_remote_commit(repo: Path, tmp: Path, name: str, content: str, msg: str = "remote") -> None:
    """第二个工作仓 b: 模拟"别的 clone 推了新提交"(与 test_sync 同款)。"""
    b = tmp / "b"
    if not b.exists():
        _git(tmp, "clone", "-b", "develop", "origin.git", "b")
        _git(b, "config", "user.email", "t@t")
        _git(b, "config", "user.name", "t")
    target = b / name
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(content, encoding="utf-8")
    _git(b, "add", "-A")
    _git(b, "commit", "-m", msg)
    _git(b, "push", "origin", "develop")


def _must_not_push(steps=None) -> None:
    raise AssertionError("不该走到推送")


def _patch_ok_flow(monkeypatch):
    """成功路径的外部替身: 同步齐平 / 闸门全过 / ref 一致 / 推送成功(镜像静默在 push 内)。"""
    monkeypatch.setattr(sync_mod, "run_sync", lambda steps=None: (True, "已同步 abcdef01"))
    monkeypatch.setattr(commit_mod, "run_gates", lambda hits, ctx: ([], [], 0))
    monkeypatch.setattr(commit_mod, "check_refs", lambda expect="": (True, []))
    monkeypatch.setattr(push_mod, "run_push", lambda steps=None: (True, "推送成功 abcdef01"))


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
}


def test_message_review_blocks_commit(repo, monkeypatch, capsys):
    # 金丝雀(收口评审 minor): 机检必须先于闸门 —— run_gates 被调用即说明检查点被挪到了闸门后
    def _no_gates(*args, **kwargs):
        raise AssertionError("机检应先于闸门拦下, 不该轮到 run_gates")

    monkeypatch.setattr(commit_mod, "run_gates", _no_gates)
    (repo / "x.txt").write_text("x\n", encoding="utf-8")
    msg = _write_msg(repo, "update stuff only")  # 无 gitmoji(b1) + 全英文(b4)
    rc = commit_mod.main([])
    out = capsys.readouterr().out
    assert rc == 1
    assert "提交信息机检 2 项未过" in out and "[b1]" in out and "[b4]" in out
    assert "msg_check_allow" in out  # 失败行自带逃生提示
    assert msg.exists()  # 文件保留: 修好重跑还能用
    assert "\n" not in _git(repo, "log", "--oneline")  # 无新提交(fixture 只有 base 一笔)


def test_message_review_explicit_file_also_checked(repo, capsys):
    # 拍板 D6: 显式 --message-file 同受检(收口评审 minor: 此前零测试, 加 `if args.message_file
    # is None` 守卫这类自然重构会让自定义路径整体绕过机检而套件照绿)
    (repo / "x.txt").write_text("x\n", encoding="utf-8")
    custom = repo / "custom-msg.txt"
    custom.write_text("update stuff", encoding="utf-8")
    rc = commit_mod.main(["--message-file", str(custom)])
    out = capsys.readouterr().out
    assert rc == 1 and "提交信息机检" in out
    assert custom.exists()  # 自定义路径不删(消费即删只对约定路径)


def test_message_review_autofix_commits(repo, monkeypatch, capsys):
    _patch_ok_flow(monkeypatch)
    (repo / "x.txt").write_text("x\n", encoding="utf-8")
    msg = _write_msg(repo, "\ufeff✨\u00a0测试")  # BOM + 承接位 NBSP: 两处骨架位自动修
    rc = commit_mod.main([])
    out = capsys.readouterr().out
    assert rc == 0 and "提交推送成功" in out
    assert out.count("已自动修正") == 2  # 修必留痕
    assert not msg.exists()  # 照常消费即删
    assert _git(repo, "log", "-1", "--format=%B") == "✨ 测试"  # HEAD 消息已归一


def test_message_allow_escape(repo, monkeypatch, capsys):
    _patch_ok_flow(monkeypatch)
    (repo / "x.txt").write_text("x\n", encoding="utf-8")
    _write_msg(repo, "✨ all english via allow")  # b4 在白名单里 → 放行
    monkeypatch.setattr(commit_mod, "load_config", lambda: (dict(_CFG_ALLOW), PKG / ".my-commit-flow.toml"))
    rc = commit_mod.main([])
    out = capsys.readouterr().out
    assert rc == 0 and "提交推送成功" in out and "机检" not in out  # 放行 = 静默, 配置文件本身就是记录


# ------------------------------------------------------------------ 真实仓库路径


def test_message_missing_fails_early(repo, capsys):
    (repo / "x.txt").write_text("x\n", encoding="utf-8")  # 有改动才走得到消息检查
    rc = commit_mod.main([])
    out = capsys.readouterr().out
    assert rc == 1
    assert "提交失败: 提交消息文件不存在" in out and ".git" in out and "COMMIT_MSG_AI.txt" in out


def _result(out: str) -> str:
    """成功/失败的结果行 —— 步骤行在它上面, 断言只看这最后一行(步骤守卫另有专测)。"""
    lines = out.strip().splitlines()
    assert lines, f"没有任何输出: {out!r}"
    return lines[-1]


def test_full_commit_push_one_line(repo, monkeypatch, capsys):
    _patch_ok_flow(monkeypatch)
    msg = _write_msg(repo)
    (repo / "x.txt").write_text("x\n", encoding="utf-8")
    rc = commit_mod.main([])
    out = capsys.readouterr().out
    assert rc == 0
    # 一路无合流 = 没有任何 HEAD 改写 = 零步骤行, 结果独占一行(v3.1 的「没发生的不报」)
    assert re.fullmatch(
        r"\[slice\] 本批未触发 test\.full 闸门, 不落切片\n提交推送成功 [0-9a-f]{8}\n", out
    ), f"无步骤时切片跳过行 + 结果行之外不得有别的输出, 实际: {out!r}"
    assert not msg.exists()  # 消费即删: 提交落稳后不残留旧消息


def test_staged_delete_skips_add(repo, monkeypatch, capsys):
    # issue 26-09-28-0128: 删除进暂存区后, 该路径工作区与索引都不复存在 ——
    # 旧实现逐路径 add 撞 "pathspec did not match"; v3 按 (存在? add : (索引里? rm --cached : 跳过)) 分流。
    _patch_ok_flow(monkeypatch)
    _git(repo, "rm", "base.txt")  # 删除已进暂存区
    msg = _write_msg(repo)
    rc = commit_mod.main([])
    out = capsys.readouterr().out
    assert rc == 0 and "提交推送成功" in out
    assert not msg.exists()
    assert _git(repo, "show", "--stat", "--name-status", "HEAD").count("D") >= 1  # 删除真的进了提交


def test_unstaged_delete_uses_rm_cached(repo, monkeypatch, capsys):
    # issue 26-09-28-0128 方向 A 的另一半: 未暂存删除( D)时工作区已无该文件而索引还有条目 ——
    # 逐路径暂存按存在性分流走 `git rm --cached`, 把删除登记进暂存区后照常提交。
    _patch_ok_flow(monkeypatch)
    (repo / "base.txt").unlink()  # 只删工作区, 不进暂存区(porcelain 形态 ` D`)
    msg = _write_msg(repo)
    rc = commit_mod.main([])
    out = capsys.readouterr().out
    assert rc == 0 and "提交推送成功" in out
    assert not msg.exists()
    assert _git(repo, "show", "--stat", "--name-status", "HEAD").count("D") >= 1  # 删除经 rm --cached 进了提交


def test_subset_note_matches_committed_content(repo, monkeypatch, capsys):
    """issue 26-10-16-1523 实例化: 子集提示必须与提交面逐条对齐 ——
    「已暂存」组(未传参的 D 删除)真在 HEAD 里, 「未暂存」组(未传参的新文件)真不在。"""
    _patch_ok_flow(monkeypatch)
    _git(repo, "rm", "base.txt")  # 已暂存删除(D ) —— 未传参, 仍会随整索引进本笔
    (repo / "loose.txt").write_text("loose\n", encoding="utf-8")  # 未暂存(??) —— 未传参, 不会进本笔
    (repo / "x.txt").write_text("x\n", encoding="utf-8")  # 本次子集要提交的
    _write_msg(repo)
    rc = commit_mod.main(["x.txt"])
    out = capsys.readouterr().out
    assert rc == 0
    assert "另有 2 个改动未参与 add" in out
    assert "已暂存 1 个(仍会随整索引进本笔: base.txt)" in out
    assert "未暂存 1 个(不会进本笔: loose.txt)" in out
    assert "未纳入" not in out  # 旧误导文案零回潮
    names = _git(repo, "show", "--name-only", "--format=", "HEAD").split()
    assert "base.txt" in names and "x.txt" in names  # 「已暂存」组与提交面一致(删除真落笔)
    assert "loose.txt" not in names  # 「未暂存」组确实没进


# ------------------------------------------------------------------ 同步失败 = 推送未完成(2026-10-04 提交先行)


def test_sync_offline_after_commit_partial(repo, monkeypatch, capsys):
    """提交先行(2026-10-04): 同步失败发生在提交落稳之后 —— 按「推送未完成」处理, 不回滚提交。"""
    monkeypatch.setattr(sync_mod, "run_sync", lambda steps=None: (False, "拿不到远端 origin/develop (离线?) —— 联网后重跑"))
    monkeypatch.setattr(commit_mod, "run_gates", lambda hits, ctx: ([], [], 0))
    monkeypatch.setattr(push_mod, "run_push", _must_not_push)
    msg = _write_msg(repo)
    (repo / "x.txt").write_text("x\n", encoding="utf-8")
    rc = commit_mod.main([])
    out = capsys.readouterr().out
    assert rc == 0  # 提交这个主目标已达成 —— 别重新提交
    assert "提交成功" in out and "未推送" in out
    assert "推送未完成: 同步失败: 拿不到远端" in out and "commands run ship.push" in out
    assert not msg.exists()  # ref 核对已过, 消息照常消费
    assert "git stash push -u" not in out  # 离线不是脏类, 别拿 stash 配方误导
    assert "x.txt" in _git(repo, "show", "--name-only", "--format=", "HEAD")  # 提交在, 等补推


def test_sync_conflict_line_passthrough(repo, monkeypatch, capsys):
    """冲突类失败行原样透传, 与 sync.py main() 同一条拼接缝(「同步失败需解决冲突 …」无分隔冒号)。"""
    conflict_line = "需解决冲突 本地12345678 远端87654321 —— rebase 已自动回滚, 手动合流(解冲突)后重跑"
    monkeypatch.setattr(sync_mod, "run_sync", lambda steps=None: (False, conflict_line))
    monkeypatch.setattr(commit_mod, "run_gates", lambda hits, ctx: ([], [], 0))
    monkeypatch.setattr(push_mod, "run_push", _must_not_push)
    _write_msg(repo)
    (repo / "x.txt").write_text("x\n", encoding="utf-8")
    rc = commit_mod.main([])
    out = capsys.readouterr().out
    assert rc == 0
    assert "提交成功" in out and "未推送" in out
    assert "推送未完成: 同步失败需解决冲突 本地12345678 远端87654321" in out  # 模板无缝拼接(v3 约定)
    assert "本命令内部那一步" not in out  # 旧死锁护栏已随提交先行退役


# ------------------------------------------------------------------ 真仓同步场景(rebase / 冲突 / 闸门复跑)


def test_remote_moved_rebases_before_push(repo, tmp_path, monkeypatch, capsys):
    """提交先行主路径: 远端前移 → 提交后 rebase 保线性, 成功行报改写后的新 hash。"""
    pushed = []
    monkeypatch.setattr(commit_mod, "run_gates", lambda hits, ctx: ([], [], 0))
    monkeypatch.setattr(push_mod, "run_push", lambda steps=None: pushed.append(1) or (True, "推送成功 abcdef01"))
    _write_msg(repo)
    (repo / "x.txt").write_text("x\n", encoding="utf-8")
    _push_remote_commit(repo, tmp_path, "b.txt", "b\n")  # 会话中途远端推进
    rc = commit_mod.main([])  # run_sync 不替身 —— 真跑(fetch + 提交后 rebase)
    out = capsys.readouterr().out
    assert rc == 0
    m = re.fullmatch(r"提交推送成功 ([0-9a-f]{8})", _result(out))
    assert m, f"结果行必须是「提交推送成功 <hash>」, 实际: {out!r}"
    # rebase 改写了 HEAD: 上面必须有一行把旧 hash 接到新 hash 的痕迹 —— 否则结果行就是黑箱
    assert re.search(rf"→ rebase 重放本地 1 笔 [0-9a-f]{{8}}→{m.group(1)}", out), out
    assert _git(repo, "rev-parse", "HEAD").startswith(m.group(1))  # 成功行报的是 rebase 后的真值
    remote_tip = _git(repo, "ls-remote", "origin", "develop").split()[0]
    assert _git(repo, "rev-list", "--count", f"{remote_tip}..HEAD") == "1"  # 本地提交重放在远端 tip 上
    assert _git(repo, "rev-list", "--merges", "--count", "HEAD") == "0"  # 历史保持线性
    assert (repo / "b.txt").exists() and (repo / "x.txt").exists()  # 两边内容都在
    assert "本次仍按启动版本运行" not in out  # 上游没动本包 → 不留「重跑以采用新版本」那行
    assert pushed == [1]


def test_remote_conflict_reports_partial(repo, tmp_path, monkeypatch, capsys):
    """同文件冲突 → rebase 自动回滚 → 提交成功(未推送) + 约定冲突模板; 退出码 0, 不重新提交。"""
    monkeypatch.setattr(commit_mod, "run_gates", lambda hits, ctx: ([], [], 0))
    monkeypatch.setattr(push_mod, "run_push", _must_not_push)
    msg = _write_msg(repo)
    (repo / "base.txt").write_text("my line\n", encoding="utf-8")
    _push_remote_commit(repo, tmp_path, "base.txt", "remote line\n")  # 同文件不同行 → rebase 必撞
    rc = commit_mod.main([])
    out = capsys.readouterr().out
    assert rc == 0
    assert "提交成功" in out and "未推送" in out
    assert re.search(r"推送未完成: 同步失败需解决冲突 本地[0-9a-f]{8} 远端[0-9a-f]{8}", out)
    assert "commands run ship.push" in out
    assert not msg.exists()  # ref 核对已过 → 消息已消费
    assert not (repo / ".git" / "rebase-merge").exists()  # 回滚无残留
    assert not (repo / ".git" / "rebase-apply").exists()
    assert _git(repo, "log", "--format=%s", "-1") == "✨ 测试"  # HEAD 仍是本地提交(rebase 已回滚)


def test_post_rebase_gates_rerun_on_diverge(repo, tmp_path, monkeypatch, capsys):
    """rebase 真合入远端(HEAD 改写) → 闸门复跑一轮: 共两轮(提交前 + 合流后), 按同一份本地改动清单。"""
    calls = []

    def _gates(hits, ctx):
        calls.append(list(ctx["changed"]))
        return [], [], 0

    monkeypatch.setattr(commit_mod, "run_gates", _gates)
    monkeypatch.setattr(push_mod, "run_push", lambda steps=None: (True, "推送成功 abcdef01"))
    _write_msg(repo)
    (repo / "x.txt").write_text("x\n", encoding="utf-8")
    _push_remote_commit(repo, tmp_path, "b.txt", "b\n")
    rc = commit_mod.main([])
    out = capsys.readouterr().out
    assert rc == 0 and _result(out).startswith("提交推送成功 ")
    assert len(calls) == 2  # 提交前一轮 + 合流后复跑一轮
    assert calls[0] == calls[1] == ["x.txt"]


def test_post_rebase_gate_red_blocks_push(repo, tmp_path, monkeypatch, capsys):
    """复跑红 → 推送未完成 + 修复指引(修复重跑将作为新提交入库), 不推送, 退出码 0。"""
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
    _push_remote_commit(repo, tmp_path, "b.txt", "b\n")
    rc = commit_mod.main([])
    out = capsys.readouterr().out
    assert rc == 0
    assert "提交成功" in out and "未推送" in out
    assert "推送未完成: 闸门「测试闸门」未过(合并远端后复跑" in out
    assert "评审边界: 组合树测试闸门未过, 评审未覆盖远端 1 笔 · 路径 b.txt · 与本批相交 0 处" in out
    assert "重跑 commands run ship.commit" in out and "boom" in out
    assert runs["n"] == 2


def test_post_rebase_gate_dirty_amends(repo, tmp_path, monkeypatch, capsys):
    """复跑的 fmt 类闸门又改了文件 → 逐路径 add + amend 折进未推送 tip(不产生第二个提交)。"""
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
    _push_remote_commit(repo, tmp_path, "b.txt", "b\n")
    rc = commit_mod.main([])
    out = capsys.readouterr().out
    assert rc == 0 and _result(out).startswith("提交推送成功 ")
    remote_tip = _git(repo, "ls-remote", "origin", "develop").split()[0]
    assert _git(repo, "rev-list", "--count", f"{remote_tip}..HEAD") == "1"  # 仍只有一个本地提交
    assert "formatted" in _git(repo, "show", "HEAD:x.txt")  # 闸门改动折进了 tip
    # amend 又挪了一次 tip —— 结果行的 hash 与 rebase 那行末端不同, 必须有一条步骤行接上
    assert re.search(r"闸门复跑: 合流后闸门改了 1 个文件 → amend [0-9a-f]{8}→[0-9a-f]{8}", out), out


def test_post_rebase_rerun_scans_remote_merged_kb(repo, tmp_path, monkeypatch, capsys):
    """S4-1(计划 26-11-09-0559 §04): rebase 合入的远端 KB 文件**不产生本地 diff** —— 复跑阶段必须把它
    并进 `<changed:>` 的展开面, 否则纯增量闸门在唯一能扫到它的那一轮（合流后第二轮)漏扫。

    现场模拟: 本批改一个 KB 文件(闸门命中) + 远端推入另一个「未来日期」KB 文件(本地无 diff);
    闸门脚本按收到 `<changed:memory-bank/**>` 展开后的清单判红(冒充 timekit 的未来日期守卫)。
    断言: 第一轮只见本批文件 / 第二轮扩面含远端文件 / 判红走「合并远端后复跑」出口。
    """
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
    _git(repo, "add", "-A")
    _git(repo, "commit", "-m", "stub kb probe")  # 探针先进 base(否则会被当本批改动暂存进提交)
    _git(repo, "push", "origin", "develop")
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
    _push_remote_commit(repo, tmp_path, "memory-bank/plans/26-11-09-0700-plan-x.html", "<html></html>\n")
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


def test_post_rebase_rerun_scans_non_kb_html(repo, tmp_path, monkeypatch, capsys):
    """S4-1 扩面补洞(2026-11-09 终审 minor): HTML 闸门已是全仓 `<changed:**/*.html>`, 远端 rebase
    合入的 `memory-bank/**` 之外 HTML(如 `resources/x.html`)同样不产生本地 diff —— 复跑扩面必须
    把它带进 `<changed:**/*.html>`, 否则唯一能扫到它的一轮仍漏扫。

    同时钉住收窄: 同一个扩面喂给 `<changed:memory-bank/**>` 时不会因它多扫(glob 自行收窄) ——
    扩面只放宽"候选清单", 不改变各占位符的匹配面。
    """
    probe = repo / "html_probe.py"
    probe.write_text(
        "import sys\n"
        "tag = sys.argv[1]\n"
        "args = [a.replace('\\\\', '/') for a in sys.argv[2:]]\n"
        "with open(f'.git/gate_{tag}.txt', 'a', encoding='utf-8') as fh:\n"
        "    fh.write(' '.join(args) + '\\n')\n",
        encoding="utf-8",
    )
    _git(repo, "add", "-A")
    _git(repo, "commit", "-m", "stub html probe")  # 探针先进 base
    _git(repo, "push", "origin", "develop")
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
    _push_remote_commit(repo, tmp_path, "resources/x.html", "<html></html>\n")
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


def test_post_rebase_rerun_falls_back_to_full_kb(repo, tmp_path, monkeypatch, capsys):
    """S4-1兜底(计划 §01 底线 5): rebase 前后 diff 取不到 = 改动面拿不准 → memory-bank +
    全仓 HTML 全量参与 `<changed:>` 展开(宁可多扫不可漏扫), 并如实登记一行, 不静默漏扫。"""
    kb = repo / "memory-bank" / "plans" / "26-11-09-0800-plan-y.html"
    kb.parent.mkdir(parents=True)
    kb.write_text("<html></html>\n", encoding="utf-8")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-m", "kb base")
    _git(repo, "push", "origin", "develop")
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
    _push_remote_commit(repo, tmp_path, "b.txt", "b\n")
    assert commit_mod.main([]) == 0
    out = capsys.readouterr().out
    assert calls[0] == []  # 第一轮不扩面
    assert calls[1] == ["memory-bank/plans/26-11-09-0800-plan-y.html"]  # 兜底 = 全量跟踪的 KB 文件
    assert "远端合入面取不到" in out and "memory-bank 全量 + 全仓 HTML 参与 <changed:> 展开" in out
    # 清单文件与环境变量在复跑 finally 里清理干净, 不污染同进程后续调用
    assert not (repo / ".git" / "kb_gate_batch").exists()
    assert "COMMIT_FLOW_GATE_BATCH_FILE" not in os.environ
    assert "COMMIT_FLOW_GATE_BASE" not in os.environ, "闸门基线 env 不得在 main() 返回后残留"


def test_post_rebase_rerun_hands_own_batch_to_kb_gate(repo, tmp_path, monkeypatch, capsys):
    """issue 26-12-12-1310 修法面: 复跑轮递给 kb.gate 的输入 = 首轮同一份清单 + 同一基线。

    提交后树已净, `--from-git` 从 git status 算不出本批文件 —— commit.py 经清单文件把**本批**(present)
    递给它, 不是远端合入的补集(补集只喂 `<changed:>` 的逐文件闸门)。基线 env 两轮同值 = 提交前 HEAD。
    """
    seen: list[dict] = []
    pre_commit = _git(repo, "rev-parse", "HEAD")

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
    _push_remote_commit(repo, tmp_path, "memory-bank/plans/26-12-12-1000-plan-remote.html", "<html></html>\n")
    assert commit_mod.main([]) == 0
    capsys.readouterr()
    assert len(seen) == 2  # 提交前一轮 + 合流后复跑一轮
    assert seen[0]["batch"] is None, "首轮不递清单: --from-git 自己从 git status 取"
    assert seen[1]["batch"] == seen[1]["changed"] == ["memory-bank/plans/26-12-12-0900-local.html", "x.txt"
                                                     ], seen[1]  # 清单 = 本批, 与首轮同一份
    assert seen[1]["extra"] == ["memory-bank/plans/26-12-12-1000-plan-remote.html"], "补集仍只喂 <changed:>"
    assert seen[0]["base"] == seen[1]["base"] == pre_commit, "基线两轮同值 = 提交前 HEAD"
    # 清单文件与环境变量在复跑 finally 里清理干净, 不污染同进程后续调用
    assert not (repo / ".git" / "kb_gate_batch").exists()
    assert "COMMIT_FLOW_GATE_BATCH_FILE" not in os.environ
    assert "COMMIT_FLOW_GATE_BASE" not in os.environ


# ------------------------------------------------------------------ 合流复跑 x 真 kb.gate 契约(issue 26-12-12-1310)


def _kb_gate_script() -> Path | None:
    """契约对面的实物: memory-bank skill 的提交闸门脚本。搬走后的仓库没有它 => 调用方跳过。"""
    script = PKG.parent.parent / ".agents" / "skills" / "memory-bank" / "scripts" / "check_commit_gate.py"
    return script if script.is_file() else None


def _kb_task_yaml(script: Path):
    """闸门同目录的 task_yaml: 契约用例要造带合法 checksum 的机器档案(与闸门读的是同一份实现)。

    只有这几条契约用例 import 它 —— 包本身不依赖 memory-bank skill。
    """
    scripts = str(script.parent)
    if scripts not in sys.path:
        sys.path.insert(0, scripts)
    import task_yaml  # noqa: PLC0415

    return task_yaml


def _kb_gate_cfg(script: Path, repo: Path) -> dict:
    """与真 .my-commit-flow.toml 的工位档案闸门同形: 每次提交都命中 / --from-git 自查 / 不分片。

    多一个 --root: 真脚本按**脚本所在目录**找仓库根, 在临时仓库里跑要显式指过去。
    """
    cfg = dict(_CFG_ALLOW)
    cfg["gates"] = [
        {
            "match": [""],
            "run": [f'"{sys.executable}" "{script}" check --from-git --root "{repo}"'],
            "auto": True,
            "shard": False,
            "timeout": 120,
            "note": "工位档案闸门",
        }
    ]
    return cfg


def _scrub_pipeline_gate_env(monkeypatch) -> None:
    """清掉可能从外层 ship.commit 继承来的两条闸门通道变量, 契约用例开头必调。

    包测试会在 ship.commit 的合流复跑轮里当闸门真跑 —— 那时进程环境里带着**真实仓库**的清单文件路径与
    基线哈希。不清的话, 临时仓库里的真闸门会去读那个路径, 以「清单读不到」判红; 红不红取决于用例被
    分到首轮还是复跑轮, 表现为间歇性。
    """
    monkeypatch.delenv("COMMIT_FLOW_GATE_BATCH_FILE", raising=False)
    monkeypatch.delenv("COMMIT_FLOW_GATE_BASE", raising=False)


def _seed_kb_task(repo: Path, script: Path, name: str, topic: str) -> Path:
    """往 base 提一份合法 task 机器档案(零事件, 首步 open)并推上远端 —— 之后它就是基线里已有的档案。"""
    task_yaml = _kb_task_yaml(script)
    path = repo / "memory-bank" / "tasks" / name
    path.parent.mkdir(parents=True, exist_ok=True)
    task_yaml.write(path, task_yaml.new_document(topic, steps=task_yaml.make_steps(["verify"])))
    _git(repo, "add", "-A")
    _git(repo, "commit", "-m", f"seed {topic}")
    _git(repo, "push", "origin", "develop")
    return path


def _remote_work(tmp: Path) -> Path:
    """第二个工作仓 b(与 _push_remote_commit 同款), 调用方自己改文件后 _commit_and_push。"""
    b = tmp / "b"
    if not b.exists():
        _git(tmp, "clone", "-b", "develop", "origin.git", "b")
        _git(b, "config", "user.email", "t@t")
        _git(b, "config", "user.name", "t")
    return b


def _commit_and_push(work: Path, msg: str) -> None:
    _git(work, "add", "-A")
    _git(work, "commit", "-m", msg)
    _git(work, "push", "origin", "develop")


def _wire_real_kb_gate(repo: Path, monkeypatch, script: Path) -> tuple[list[int], dict[str, int]]:
    """真闸门契约用例的公共接线: 清继承变量 / 只挂 kb.gate 一条真配置 / 推送替身 / 给真闸门计轮数。

    返回 (推送计数, 轮数)。轮数让绿用例能证明「确实跑过合流后的复跑那一轮」—— 没分叉的空绿也算绿。
    """
    _scrub_pipeline_gate_env(monkeypatch)
    monkeypatch.setattr(commit_mod, "load_config", lambda: (_kb_gate_cfg(script, repo), PKG / ".my-commit-flow.toml"))
    pushed: list[int] = []
    monkeypatch.setattr(push_mod, "run_push", lambda steps=None: pushed.append(1) or (True, "推送成功 abcdef01"))
    rounds = {"n": 0}
    real_run_gates = commit_mod.run_gates

    def _counting(hits, ctx):
        rounds["n"] += 1
        return real_run_gates(hits, ctx)

    monkeypatch.setattr(commit_mod, "run_gates", _counting)
    return pushed, rounds


def _wire_gate_stdout_probe(monkeypatch, script: Path) -> list[str]:
    """把真闸门子进程的 stdout 留痕 —— 成功闸门按 v3 契约静默, 不探针就看不到它判了什么。

    只拦 `run_capture` 并原样转发, 闸门仍真跑; 用脚本路径认出闸门命令, git 等其它子进程不记。
    """
    real = pipeline_mod.run_capture
    seen: list[str] = []

    def _capture(*args, **kwargs):
        proc = real(*args, **kwargs)
        cmd = args[0] if args else kwargs.get("args", "")
        if str(script) in str(cmd):
            seen.append((proc.stdout or "") + (proc.stderr or ""))
        return proc

    monkeypatch.setattr(pipeline_mod, "run_capture", _capture)
    return seen


def _assert_remote_merged(repo: Path) -> None:
    """远端 develop 的 tip 已是 HEAD 的祖先: 这条提交真的分叉过、合流过。"""
    remote = _git(repo, "ls-remote", "origin", "refs/heads/develop").split()[0]
    _git(repo, "merge-base", "--is-ancestor", remote, "HEAD")  # 不是祖先 => git 非 0 => _git 断言失败


_NO_GATE_SCRIPT = "本仓没有 memory-bank skill 的提交闸门脚本(搬运后的仓库), 跳过契约用例"


def test_post_rebase_rerun_real_kb_gate_judges_own_batch_not_remote(repo, tmp_path, monkeypatch, capsys):
    """issue 26-12-12-1310 事故现场复刻: 合流复跑那一轮, 真 kb.gate 判的必须是**本批**。

    本批给自家 task 档案追加一条 kb.wrap 事件; 远端一笔同时给别人的档案追加了事件、还改了一份不挂
    档案的 KB 文件。提交后树已净, --from-git 从 git status 算不出本批文件 —— 修复前闸门拿到的是远端
    合入面, 把远端作者的档案判成「没有新增记账事件」, 推送被挂。修复后清单 = 本批文件、基线 = 提交前
    HEAD, 复跑绿并走到推送。
    """
    script = _kb_gate_script()
    if script is None:
        pytest.skip(_NO_GATE_SCRIPT)
    pushed, rounds = _wire_real_kb_gate(repo, monkeypatch, script)
    gate_out = _wire_gate_stdout_probe(monkeypatch, script)
    task_yaml = _kb_task_yaml(script)
    mine = _seed_kb_task(repo, script, "26-12-01-0000-my-task.yaml", "my-task")
    other = _seed_kb_task(repo, script, "26-12-02-0000-other-task.yaml", "other-task")
    b = _remote_work(tmp_path)
    remote_other = b / other.relative_to(repo).as_posix()
    task_yaml.write(remote_other, task_yaml.append_event(task_yaml.read(remote_other), "kb.wrap", to="远端收尾"))
    (b / "memory-bank" / "README.md").write_text("# kb\n", encoding="utf-8")
    _commit_and_push(b, "remote closes other task")  # 会话中途远端推进

    _write_msg(repo)
    task_yaml.write(mine, task_yaml.append_event(task_yaml.read(mine), "kb.wrap", to="收尾"))  # 本批 = 自家档案补记账
    rc = commit_mod.main([])  # 闸门 / run_sync 都不替身: 真跑提交后 rebase 与合流复跑
    out = capsys.readouterr().out
    assert rc == 0 and _result(out).startswith("提交推送成功 "), out
    assert "合并远端后复跑" not in out, out  # 复跑轮没有把远端合入面当成本批判红
    assert pushed == [1]
    assert rounds["n"] == 2, "首轮 + 合流后的复跑, 两轮都真跑了闸门"
    # F1 发现×修复对照: 只断言 rc/pushed/rounds 时, 清单通道整段失效 -> 复跑走 _empty_verdict
    # 放行也会全绿。两轮闸门都必须真判到本批那条事件(不能出现空清单放行句)。
    assert len(gate_out) == 2, (len(gate_out), out)
    assert all("无可判对象" not in text and "本次新增事件 1 份" in text for text in gate_out), gate_out
    _assert_remote_merged(repo)


def test_post_rebase_rerun_real_kb_gate_green_when_remote_skips_kb(repo, tmp_path, monkeypatch, capsys):
    """同 issue 的另一头: 远端那笔没碰 memory-bank / HTML => 合入面为空。修复前闸门拿到空清单, 以
    「本次改动 0 个文件」判红; 修复后清单来自本批(与远端改没改 KB 无关), 复跑绿并走到推送。"""
    script = _kb_gate_script()
    if script is None:
        pytest.skip(_NO_GATE_SCRIPT)
    pushed, rounds = _wire_real_kb_gate(repo, monkeypatch, script)
    gate_out = _wire_gate_stdout_probe(monkeypatch, script)
    task_yaml = _kb_task_yaml(script)
    mine = _seed_kb_task(repo, script, "26-12-01-0000-my-task.yaml", "my-task")
    b = _remote_work(tmp_path)
    (b / "b.txt").write_text("b\n", encoding="utf-8")
    _commit_and_push(b, "remote")  # 会话中途远端推进(不碰 KB)

    _write_msg(repo)
    task_yaml.write(mine, task_yaml.append_event(task_yaml.read(mine), "kb.wrap", to="收尾"))
    rc = commit_mod.main([])
    out = capsys.readouterr().out
    assert rc == 0 and _result(out).startswith("提交推送成功 "), out
    assert "合并远端后复跑" not in out, out
    assert pushed == [1] and rounds["n"] == 2, out
    # F1 同旨: 远端不碰 KB 时最容易靠空清单放行蒙绿; 两轮都必须判到本批事件。
    assert len(gate_out) == 2, (len(gate_out), out)
    assert all("无可判对象" not in text and "本次新增事件 1 份" in text for text in gate_out), gate_out
    _assert_remote_merged(repo)


def test_post_rebase_rerun_real_kb_gate_catches_broken_batch_archive(repo, tmp_path, monkeypatch, capsys):
    """真红对照: 复跑不是橡皮章。首轮绿、提交落库之后、复跑之前, 把**本批档案**的 checksum 写坏并折进
    提交(amend), 树恢复干净 —— 复跑必须红且不推送, 且红的就是本批这份档案。

    树是净的, git status 看不到任何改动: 这条红只可能来自清单通道(清单文件递进来的本批文件),
    不是闸门从工作区顺手看见的 —— 修在工作区上的坏档只能证明「--from-git 会看 status」。
    """
    script = _kb_gate_script()
    if script is None:
        pytest.skip(_NO_GATE_SCRIPT)
    pushed, _rounds = _wire_real_kb_gate(repo, monkeypatch, script)
    task_yaml = _kb_task_yaml(script)
    mine = _seed_kb_task(repo, script, "26-12-01-0000-my-task.yaml", "my-task")
    b = _remote_work(tmp_path)
    (b / "b.txt").write_text("b\n", encoding="utf-8")
    _commit_and_push(b, "remote")
    real_run_gates = commit_mod.run_gates  # _wire_real_kb_gate 包过计数的那个
    calls = {"n": 0}

    def _break_committed_archive_before_rerun(hits, ctx):
        calls["n"] += 1
        if calls["n"] == 2:  # 第二轮 = 合流后的复跑, 本批提交已在 HEAD 里
            text = mine.read_text(encoding="utf-8")
            checksum_line = next(line for line in text.splitlines() if line.startswith("checksum:"))
            mine.write_text(text.replace(checksum_line, "checksum: " + "0" * 64, 1), encoding="utf-8", newline="\n")
            _git(repo, "add", "--", mine.relative_to(repo).as_posix())
            _git(repo, "commit", "--amend", "--no-edit")
            assert _git(repo, "status", "--porcelain") == "", "坏档案已折进提交, 树必须是净的"
        return real_run_gates(hits, ctx)

    monkeypatch.setattr(commit_mod, "run_gates", _break_committed_archive_before_rerun)
    _write_msg(repo)
    task_yaml.write(mine, task_yaml.append_event(task_yaml.read(mine), "kb.wrap", to="收尾"))
    rc = commit_mod.main([])
    out = capsys.readouterr().out
    assert rc == 0 and calls["n"] == 2
    assert "提交成功" in out and "(未推送)" in out, out  # 失败出口的结果行后面还跟着闸门明细, 整段匹配
    assert "闸门「工位档案闸门」未过(合并远端后复跑" in out, out
    assert "memory-bank/tasks/26-12-01-0000-my-task.yaml: 机器区不可读/被手改" in out, out
    assert pushed == []
    assert _git(repo, "status", "--porcelain") == ""


def test_post_rebase_rerun_real_kb_gate_new_archive_stays_green(repo, tmp_path, monkeypatch, capsys):
    """守基线的钉子: 本批刚建的 task 档案(零事件, 还没走首步)首轮按「新档即机器产物」放行; 复跑轮 HEAD
    已含这份档案, 基线若不钉回提交前 HEAD, 它就成了「存量且无事件」而判红。钉对了 => 复跑仍绿。"""
    script = _kb_gate_script()
    if script is None:
        pytest.skip(_NO_GATE_SCRIPT)
    pushed, rounds = _wire_real_kb_gate(repo, monkeypatch, script)
    gate_out = _wire_gate_stdout_probe(monkeypatch, script)
    task_yaml = _kb_task_yaml(script)
    b = _remote_work(tmp_path)
    (b / "b.txt").write_text("b\n", encoding="utf-8")
    _commit_and_push(b, "remote")
    _write_msg(repo)
    fresh = repo / "memory-bank" / "tasks" / "26-12-01-0000-fresh-task.yaml"
    fresh.parent.mkdir(parents=True, exist_ok=True)
    task_yaml.write(fresh, task_yaml.new_document("fresh-task", steps=task_yaml.make_steps(["verify"])))
    rc = commit_mod.main([])
    out = capsys.readouterr().out
    assert rc == 0 and _result(out).startswith("提交推送成功 "), out
    assert pushed == [1] and rounds["n"] == 2, out
    # F1 同旨: 零事件新档按「机器产物」计 1 份, 两轮都必须判本批, 不能因清单失效走 _empty_verdict。
    assert len(gate_out) == 2, (len(gate_out), out)
    assert all("无可判对象" not in text and "本次新增事件 1 份" in text for text in gate_out), gate_out
    _assert_remote_merged(repo)


def test_first_round_real_kb_gate_delete_only_batch_is_red_with_count(repo, monkeypatch, capsys):
    """纯删除批次: 删除件不入检查面, 可判清单为空但 git 确有改动 —— 闸门判红并指明「只有 N 个删除件」,
    不再误报「未关联任何 task, 先去建档」(issue 26-12-12-1310 的空清单边界)。"""
    script = _kb_gate_script()
    if script is None:
        pytest.skip(_NO_GATE_SCRIPT)
    _scrub_pipeline_gate_env(monkeypatch)
    monkeypatch.setattr(commit_mod, "load_config", lambda: (_kb_gate_cfg(script, repo), PKG / ".my-commit-flow.toml"))
    monkeypatch.setattr(push_mod, "run_push", _must_not_push)
    _git(repo, "rm", "-q", "base.txt")
    _write_msg(repo)
    rc = commit_mod.main([])
    out = capsys.readouterr().out
    assert rc == 1 and "提交失败: 闸门「工位档案闸门」未过" in out, out
    assert "本批只有 1 个删除件" in out and "未关联任何 task" not in out, out


def test_first_round_real_kb_gate_keeps_non_ascii_path_in_list(repo, monkeypatch, capsys):
    """中文文件名不许被解码解坏(kb.pit show console-encoding-python-utf-8-text-true-locale)。

    闸门子进程关掉 UTF-8 模式跑(PYTHONUTF8=0, 复刻中文 Windows 宿主默认的 cp936 解码): 裸 text=True 时
    git status / ls-tree 里的中文路径按 cp936 解坏、对不上盘, 这份存量档案就被悄悄漏判, 同批的代码件
    成了「未关联任何 task」而假红; 闸门内 git 调用钉死 UTF-8 解码后清单完整, 绿并推送。
    """
    script = _kb_gate_script()
    if script is None:
        pytest.skip(_NO_GATE_SCRIPT)
    pushed, _rounds = _wire_real_kb_gate(repo, monkeypatch, script)
    monkeypatch.setenv("PYTHONUTF8", "0")  # 只影响闸门子进程; 本进程的 UTF-8 模式在解释器启动时已定
    monkeypatch.delenv("PYTHONIOENCODING", raising=False)
    legacy = repo / "memory-bank" / "tasks" / "26-11-01-0000-旧档案.md"
    legacy.parent.mkdir(parents=True, exist_ok=True)
    legacy.write_text(
        "# 存量档案\n\n**Status:** In Progress\n\n## 子任务状态表\n\n"
        "| 步 | 内容 | 状态 |\n|---|---|---|\n| 1 | 旧工位 | In Progress |\n",
        encoding="utf-8",
        newline="\n",
    )
    _git(repo, "add", "-A")
    _git(repo, "commit", "-m", "seed legacy")
    _git(repo, "push", "origin", "develop")
    _write_msg(repo)
    legacy.write_text(legacy.read_text(encoding="utf-8") + "\n补一行\n", encoding="utf-8", newline="\n")
    (repo / "x.txt").write_text("x\n", encoding="utf-8")  # 同批代码件: 靠上面那份存量档案才关联得上
    rc = commit_mod.main([])
    out = capsys.readouterr().out
    assert rc == 0 and _result(out).startswith("提交推送成功 "), out
    assert pushed == [1] and _rounds["n"] == 1  # 远端没动: 只有首轮


def _commands_engine() -> Path | None:
    """命令引擎入口(.my-commit-flow.toml 的闸门就是经它调 kb.gate 的); 搬走后的仓库没有 => 调用方跳过。"""
    engine = PKG.parent.parent / ".agents" / "skills" / "commands" / "scripts" / "run.py"
    return engine if engine.is_file() and (PKG.parent / "kb" / "config.toml").is_file() else None


def test_kb_gate_through_commands_engine_honours_batch_channel(tmp_path, monkeypatch):
    """经命令引擎真跑 kb.gate(与闸门配置同一条调用路, 不替身): 清单文件 + 基线钉子两条通道穿过引擎
    照样生效。此前的契约用例都直调脚本, 引擎这一跳没人守 —— 占位符展开或参数透传坏了这里会先红。"""
    script, engine = _kb_gate_script(), _commands_engine()
    if script is None or engine is None:
        pytest.skip("本仓没有 memory-bank 闸门脚本或命令引擎(搬运后的仓库), 跳过契约用例")
    for key in ("COMMIT_FLOW_GATE_BATCH_FILE", "COMMIT_FLOW_GATE_BASE"):
        monkeypatch.delenv(key, raising=False)
    work = tmp_path / "engine-repo"
    _git(tmp_path, "init", "-b", "develop", "engine-repo")
    _git(work, "config", "user.email", "t@t")
    _git(work, "config", "user.name", "t")
    task_yaml = _kb_task_yaml(script)
    archive = work / "memory-bank" / "tasks" / "26-12-01-0000-my-task.yaml"
    archive.parent.mkdir(parents=True)
    task_yaml.write(archive, task_yaml.new_document("my-task", steps=task_yaml.make_steps(["verify"])))
    _git(work, "add", "-A")
    _git(work, "commit", "-m", "seed")
    task_yaml.write(archive, task_yaml.append_event(task_yaml.read(archive), "kb.wrap", to="收尾"))
    _git(work, "add", "-A")
    _git(work, "commit", "-m", "close")  # 树净, HEAD 已含本批那条事件 = 合流复跑轮的现场
    base = _git(work, "rev-parse", "HEAD~1")
    batch = work / ".git" / "kb_gate_batch"
    batch.write_text(archive.relative_to(work).as_posix() + "\n", encoding="utf-8")

    def run_gate(extra_env: dict[str, str]):
        # AUTOQB_USAGE_SKIP: 与提交流水线同款, 这次调用不是人发的, 别记进人的调用流水。
        # run_capture 的 env 是整份替换: 引擎起 shell 要 ComSpec / PATH, 必须继承当前进程环境。
        return run_capture(
            [sys.executable, str(engine), "run", "kb.gate", "--", "--from-git", "--root",
             str(work)],
            cwd=PKG.parent.parent,
            timeout=120,
            env={
                **os.environ, "AUTOQB_USAGE_SKIP": "1",
                **extra_env
            },
        )

    pinned = run_gate({"COMMIT_FLOW_GATE_BATCH_FILE": str(batch), "COMMIT_FLOW_GATE_BASE": base})
    assert pinned.returncode == 0, pinned.stdout + pinned.stderr
    assert "本次新增事件 1 份" in pinned.stdout and f"基线 {base[:8]}" in pinned.stdout, pinned.stdout
    # 两条通道都不给 = 干净树上手跑: 放行并明示(上一条若靠别的东西判绿, 这里会跟着变)
    bare = run_gate({})
    assert bare.returncode == 0 and "无可判对象" in bare.stdout, bare.stdout + bare.stderr


def test_post_rebase_rerun_cleanup_survives_gate_crash(repo, tmp_path, monkeypatch):
    """复跑轮的闸门执行抛异常(进程内崩溃): 清单文件 / 阶段标记 / 两条 env 仍要清干净。

    残留的清单变量会随进程长驻: 之后每一次首轮闸门都按「清单读不到」判红, 且只在出过一次崩溃之后冒头。
    """
    def _gates(hits, ctx):
        if os.environ.get("COMMIT_FLOW_GATE_BATCH_FILE"):
            raise RuntimeError("闸门执行中崩溃")
        return [], [], 0

    _scrub_pipeline_gate_env(monkeypatch)
    monkeypatch.setattr(commit_mod, "run_gates", _gates)
    monkeypatch.setattr(push_mod, "run_push", _must_not_push)
    (repo / "x.txt").write_text("x\n", encoding="utf-8")
    _push_remote_commit(repo, tmp_path, "b.txt", "b\n")
    _write_msg(repo)
    with pytest.raises(RuntimeError, match="闸门执行中崩溃"):
        commit_mod.main([])
    assert not (repo / ".git" / "kb_gate_batch").exists()
    assert not (repo / ".git" / "review_trace_post").exists()
    assert "COMMIT_FLOW_GATE_BATCH_FILE" not in os.environ
    assert "COMMIT_FLOW_GATE_BASE" not in os.environ


def test_post_rebase_pack_changed_leaves_hint(repo, tmp_path, monkeypatch, capsys):
    """合流改动了**本包目录** → 登记一行「仍按启动版本运行, 重跑以采用新版本」。

    快照语义(一次调用 = 一个版本)下本进程对自我改写免疫, 但"上游换了本包"对用户是有价值的信号:
    静默会让人以为已经用上新版本。判据 = `git diff <旧> HEAD -- <本包路径>` 非空。
    """
    monkeypatch.setattr(commit_mod, "run_gates", lambda hits, ctx: ([], [], 0))
    monkeypatch.setattr(push_mod, "run_push", lambda steps=None: (True, "推送成功 abcdef01"))
    _write_msg(repo)
    (repo / "x.txt").write_text("x\n", encoding="utf-8")
    # 远端那笔改本包目录(测试里本包不在仓内, 走 pack_rel_path 的引擎约定位置 .commands/my-commit-flow)
    _push_remote_commit(repo, tmp_path, ".commands/my-commit-flow/new_tool.py", "upstream\n")
    assert commit_mod.main([]) == 0
    out = capsys.readouterr().out
    assert "快照: 上游改动了本包 → 本次仍按启动版本运行, 重跑以采用新版本" in out, out


def test_head_rewrite_trace_ends_at_result_hash(repo, tmp_path, monkeypatch, capsys):
    """步骤链不变量: 每一步的箭头右侧 == 下一步箭头左侧, 链尾 == 结果行的 hash(三者必须自洽)。"""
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
    _push_remote_commit(repo, tmp_path, "b.txt", "b\n")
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


def test_review_boundary_printed_for_handwritten_remote(repo, tmp_path, monkeypatch, capsys):
    """rebase 真合入远端提交且含手写文件 → 登记一行评审边界提示, 让「组合树只过了测试闸门、
    评审未覆盖远端改动」从静默变可见; 远端笔数 N 与路径如实呈现, 相交 M=0(与本批无交集)。"""
    monkeypatch.setattr(commit_mod, "run_gates", lambda hits, ctx: ([], [], 0))
    monkeypatch.setattr(push_mod, "run_push", lambda steps=None: (True, "推送成功 abcdef01"))
    _write_msg(repo)
    (repo / "x.txt").write_text("x\n", encoding="utf-8")
    _push_remote_commit(repo, tmp_path, "src/remote_new.py", "upstream\n")
    assert commit_mod.main([]) == 0
    out = capsys.readouterr().out
    m = re.search(r"评审边界: 组合树仅过测试闸门, 评审未覆盖远端 (\d+) 笔 · 路径 (.+) · 与本批相交 (\d+) 处", out)
    assert m, f"缺评审边界行: {out}"
    assert m.group(1) == "1"  # 远端合入 1 笔
    assert m.group(2) == "src/remote_new.py"  # 手写路径进提示行
    assert m.group(3) == "0"  # 与本批(x.txt)无交集


def test_review_boundary_silent_when_remote_all_bookkeeping(repo, tmp_path, monkeypatch, capsys):
    """D3 不打条件: 远端改动全部落在记账类/生成物 → 不打提示行。
    生成物清单走 gen_all.py --list 桩(先入 base —— 桩本体不能留在远端改动集里, 否则成手写件)。"""
    gen_script = repo / ".agents" / "skills" / "memory-bank" / "scripts" / "gen_all.py"
    gen_script.parent.mkdir(parents=True)
    gen_script.write_text("print('gen/out.md')\n", encoding="utf-8")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-m", "stub gen_all")
    _git(repo, "push", "origin", "develop")
    monkeypatch.setattr(commit_mod, "run_gates", lambda hits, ctx: ([], [], 0))
    monkeypatch.setattr(push_mod, "run_push", lambda steps=None: (True, "推送成功 abcdef01"))
    _write_msg(repo)
    (repo / "x.txt").write_text("x\n", encoding="utf-8")
    _push_remote_commit(repo, tmp_path, "gen/out.md", "generated\n")
    _push_remote_commit(repo, tmp_path, "memory-bank/tasks/26-11-07-x.md", "note\n")
    assert commit_mod.main([]) == 0
    out = capsys.readouterr().out
    assert _result(out).startswith("提交推送成功 ")
    assert "评审边界" not in out, out


def test_review_boundary_intersection_marked(repo, tmp_path, monkeypatch, capsys):
    """相交标注(D3): 远端改动路径 ∩ 本批清单 → M 标注点亮「远端改了本批同一批文件」; N 数远端笔数。
    本批与远端改 x.txt 的不同行 → rebase 自动合并, 相交在无冲突下也必须标出来。"""
    (repo / "x.txt").write_text("l1\nl2\nl3\n", encoding="utf-8")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-m", "base x")
    _git(repo, "push", "origin", "develop")  # x.txt 先进远端, 别的 clone 才改得到同一批文件
    monkeypatch.setattr(commit_mod, "run_gates", lambda hits, ctx: ([], [], 0))
    monkeypatch.setattr(push_mod, "run_push", lambda steps=None: (True, "推送成功 abcdef01"))
    (repo / "x.txt").write_text("L1-local\nl2\nl3\n", encoding="utf-8")  # 本批改 line1
    _write_msg(repo)
    _push_remote_commit(repo, tmp_path, "x.txt", "l1\nl2\nL3-remote\n", msg="remote x")  # 远端改 line3
    _push_remote_commit(repo, tmp_path, "other.txt", "o\n", msg="remote other")
    assert commit_mod.main([]) == 0
    out = capsys.readouterr().out
    m = re.search(r"评审边界: 组合树仅过测试闸门, 评审未覆盖远端 (\d+) 笔 · 路径 (.+) · 与本批相交 (\d+) 处", out)
    assert m, f"缺评审边界行: {out}"
    assert m.group(1) == "2"  # 两笔远端提交
    assert m.group(3) == "1"  # x.txt 与本批相交
    assert "x.txt" in m.group(2) and "other.txt" in m.group(2)  # 两条路径都在


# ------------------------------------------------------------------ 失败与例外路径


def test_gate_failure_blocks_commit(repo, monkeypatch, capsys):
    monkeypatch.setattr(
        commit_mod, "run_gates", lambda hits, ctx: ([("测试闸门", "pytest -q", 1, 0.4, "boom\nE   assert False")], [], 1)
    )
    _write_msg(repo)
    (repo / "x.txt").write_text("x\n", encoding="utf-8")
    rc = commit_mod.main([])
    out = capsys.readouterr().out
    assert rc == 1
    assert "提交失败: 闸门「测试闸门」未过" in out
    assert "boom" in out and "pytest -q" in out  # 命令 + 末 20 行都在
    assert _git(repo, "status", "--porcelain").count("x.txt") == 1  # 未产生提交


def test_push_failure_is_partial(repo, monkeypatch, capsys):
    _patch_ok_flow(monkeypatch)
    monkeypatch.setattr(push_mod, "run_push", lambda steps=None: (False, "主线推送未通过 —— rejected"))
    msg = _write_msg(repo)
    (repo / "x.txt").write_text("x\n", encoding="utf-8")
    rc = commit_mod.main([])
    out = capsys.readouterr().out
    assert rc == 0  # 提交这个主目标已达成 —— 补推即可, 别重提交
    assert "提交成功" in out and "未推送" in out
    assert "推送未完成: 主线推送未通过" in out and "commands run ship.push" in out
    assert not msg.exists()  # 提交已落稳(ref 通过), 消息照常消费


def test_no_push_skips_sync_and_push(repo, monkeypatch, capsys):
    _patch_ok_flow(monkeypatch)

    def _must_not_run(steps=None):
        raise AssertionError("--no-push 不该碰同步 / 推送")

    monkeypatch.setattr(sync_mod, "run_sync", _must_not_run)
    monkeypatch.setattr(push_mod, "run_push", _must_not_run)
    msg = _write_msg(repo)
    (repo / "x.txt").write_text("x\n", encoding="utf-8")
    rc = commit_mod.main(["--no-push"])
    out = capsys.readouterr().out
    assert rc == 0
    assert re.fullmatch(
        r"\[slice\] 本批未触发 test\.full 闸门, 不落切片\n"
        r"提交成功 [0-9a-f]{8}\(未推送 —— 补推: commands run ship\.push\)\n", out
    ), out
    assert not msg.exists()  # --no-push 也算提交落稳, 照样消费


def test_warn_lines_note_on_success(repo, monkeypatch, capsys):
    _patch_ok_flow(monkeypatch)
    _write_msg(repo)
    (repo / "想法.md").write_text("在途想法\n", encoding="utf-8")  # 真实配置的 warn_lines 命中
    rc = commit_mod.main([])
    out = capsys.readouterr().out
    assert rc == 0
    assert any(l.startswith("WARN: 已包含: 想法.md") for l in out.splitlines())  # 成功路径唯一例外(D5)


def test_message_kept_on_commit_fail(repo, monkeypatch, capsys):
    _patch_ok_flow(monkeypatch)
    msg = _write_msg(repo)
    (repo / "x.txt").write_text("x\n", encoding="utf-8")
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


def test_message_kept_on_verify_fail(repo, monkeypatch, capsys):
    _patch_ok_flow(monkeypatch)
    monkeypatch.setattr(
        commit_mod, "check_refs", lambda expect="": (False, ["  HEAD         deadbeef", "[STOP] ref 不一致"])
    )
    # ref 真丢的形态: HEAD 仍指旧 tip, 其消息与待提交消息不匹配 —— 钉住判定替身
    monkeypatch.setattr(commit_mod, "message_matches_head", lambda p: False)
    msg = _write_msg(repo)
    (repo / "x.txt").write_text("x\n", encoding="utf-8")
    rc = commit_mod.main([])
    out = capsys.readouterr().out
    assert rc == 1
    assert "ref 三处不一致" in out
    assert msg.exists()  # 提交可能没落稳: 保留现场不消费


def test_message_consumed_on_verify_fail_when_head_matches(repo, monkeypatch, capsys):
    """2026-10-07 实证的残留形态: 提交已落稳(HEAD 消息 == 文件内容), 核对红只是 packed-refs
    滞后一类误报 —— 此时照常消费, 不把「已入库的消息」留在 .git 里当残骸。"""
    _patch_ok_flow(monkeypatch)
    monkeypatch.setattr(
        commit_mod, "check_refs", lambda expect="": (False, ["  HEAD         deadbeef", "[STOP] ref 不一致"])
    )
    msg = _write_msg(repo)  # 不钉判定替身: commit 成功后 HEAD 消息真实等于文件内容
    (repo / "x.txt").write_text("x\n", encoding="utf-8")
    rc = commit_mod.main([])
    out = capsys.readouterr().out
    assert rc == 1
    assert "ref 三处不一致" in out  # 失败行照发(ref 处置指引不变)
    assert "消息文件已消费" in out and "已落稳" in out
    assert "已落稳" in out and "不要重跑 ship.commit" in out  # 结果行不许与「已落稳」自相矛盾(2026-10-17)
    assert not msg.exists()  # 提交已落稳 → 不留残骸


def test_stale_message_residue_swept_at_entry(repo, capsys):
    """入口残留扫描: 约定消息文件内容 == HEAD 消息 = 上次已落库提交漏删的残骸(树净形态,
    2026-10-07 实证) → 删除 + 拒跑; 必须在「没有可提交的改动」之前拦, 否则树净时永不可达。"""
    msg = _write_msg(repo, "base")  # fixture 的 HEAD 提交消息就是 "base"
    before = _git(repo, "rev-list", "--count", "HEAD")
    rc = commit_mod.main([])
    out = capsys.readouterr().out
    assert rc == 1
    assert "已落库提交的残留" in out and "已删除" in out
    assert not msg.exists()  # 残骸自愈
    assert _git(repo, "rev-list", "--count", "HEAD") == before  # 未产生新提交


def test_message_kept_when_nothing_to_commit(repo, capsys):
    """树净且消息与 HEAD 不匹配 = 正常待提交消息(不是残骸) → 照旧拒绝, 文件保留等改动就绪。"""
    msg = _write_msg(repo)  # "✨ 测试" != HEAD 消息 "base"
    rc = commit_mod.main([])
    out = capsys.readouterr().out
    assert rc == 1
    assert "没有可提交的改动" in out
    assert msg.exists()


def test_clean_tree_ahead_routes_to_push(repo, capsys):
    """树净但本地领先远端 —— 即「首跑提交成功(未推送)」后再跑 ship.commit 的现场: 提交已在本地、
    只差推送。拒跑行必须直送 `commands run ship.push`(2026-10-17 实证: 旧口径把它读成
    「改动在别的 clone 或未保存」, 报告里被读成"提交丢了")。"""
    _commit_file(repo, "local.txt", "x\n", "✨ local only")  # 本地新提交, 故意不推
    rc = commit_mod.main([])
    out = capsys.readouterr().out
    assert rc == 1
    assert "没有可提交的改动" in out
    assert "有未推送的提交" in out and "commands run ship.push" in out and "不要重跑 ship.commit" in out


def test_clean_tree_in_sync_reports_nothing_to_do(repo, capsys):
    """树净且与远端一致 → 如实说「确实无事可做」, 别瞎指 ship.push。"""
    rc = commit_mod.main([])
    out = capsys.readouterr().out
    assert rc == 1
    assert "没有可提交的改动" in out and "一致" in out and "无事可做" in out


def test_clean_tree_offline_keeps_both_exits(repo, monkeypatch, capsys):
    """取不到远端真值(离线 / 未配主线) → 如实说「取不到远端真值」, 两条出路(补推 / 改动在别处)都摆出来。"""
    monkeypatch.setattr(sync_mod, "remote_sha", lambda name, branch, attempts=3: "")
    rc = commit_mod.main([])
    out = capsys.readouterr().out
    assert rc == 1
    assert "取不到远端真值" in out and "commands run ship.push" in out and "别的 clone" in out


def test_check_refs_pass_on_fresh_repo(repo, monkeypatch):
    ok, detail = verify_ref_mod.check_refs()
    assert ok and detail == []


def test_classify_form_pure():
    """停手形态分流纯函数: 三处本地真值(HEAD/refs/heads/loose)一致且仅 packed 落后 → packed_stale;
    其余(指针被回退/丢失、packed 一致或未 pack) → branch_rollback。"""
    sha, old = "a" * 40, "b" * 40
    assert verify_ref_mod.classify_form(sha, sha, sha, old) == "packed_stale"
    assert verify_ref_mod.classify_form(sha, sha, sha, sha) == "branch_rollback"  # packed 一致
    assert verify_ref_mod.classify_form(sha, sha, sha, "") == "branch_rollback"  # 未 pack
    assert verify_ref_mod.classify_form(sha, old, old, old) == "branch_rollback"  # HEAD 领先指针
    assert verify_ref_mod.classify_form(sha, old, "", old) == "branch_rollback"  # loose 丢失


def test_check_refs_packed_stale_autoheals(repo, monkeypatch):
    """v5(2026-10-31): HEAD==refs/heads==loose、仅 packed-refs 落后 → 自动 git pack-refs --all
    并放行(ok=True); v7(2026-11-05)起成功自愈静默(无信息行, 排障开关开着也不输出)。"""
    _git(repo, "pack-refs", "--all")  # develop 进 packed-refs(loose 文件被删)
    _commit_file(repo, "new.txt", "new\n", "new")  # 提交只写 loose → packed 落后
    monkeypatch.setenv(verify_ref_mod.DEBUG_ENV, "1")  # 排障开关不影响成功路径的静默
    ok, detail = verify_ref_mod.check_refs()
    assert ok
    assert detail == []  # 成功自愈静默: 不向用户输出提醒行
    # 修复真实生效: packed 已刷新到 HEAD —— 再核一遍直接干净通过(无信息行)
    assert verify_ref_mod.packed_ref("develop") == _git(repo, "rev-parse", "HEAD")
    ok2, detail2 = verify_ref_mod.check_refs()
    assert ok2 and detail2 == []


def test_check_refs_packed_stale_passes_when_heal_fails(repo, monkeypatch):
    """v5 B 判据: pack-refs --all 刷不动(非 0)也放行 —— git 解析 ref 时 loose 优先于 packed,
    HEAD==refs/heads==loose 三处一致即落稳, packed 落后仅是噪音; v7(2026-11-05)起说明行
    默认静默, 仅 COMMAND_FLOW_DEBUG=1 时可见(排障出口), 两种模式都不失败。"""
    _git(repo, "pack-refs", "--all")
    _commit_file(repo, "new.txt", "new\n", "new")
    monkeypatch.setattr(
        verify_ref_mod, "git_run", lambda *a, **k: CompletedProcess(["git", "pack-refs", "--all"], 1, "", "boom")
    )
    monkeypatch.delenv(verify_ref_mod.DEBUG_ENV, raising=False)  # 宿主 shell 可能留着排障开关
    ok, detail = verify_ref_mod.check_refs()
    assert ok and detail == []  # 正常路径: 放行且不暴露 ref 细节
    monkeypatch.setenv(verify_ref_mod.DEBUG_ENV, "1")
    ok_d, detail_d = verify_ref_mod.check_refs()
    text = "\n".join(detail_d)
    assert ok_d
    assert "未生效" in text and "放行" in text
    assert "[STOP]" not in text


def test_check_refs_branch_rollback_routes_to_rollback_entry(repo, monkeypatch):
    """分支指针真被回退/丢失(HEAD 与 refs/heads/loose 不一致) → 仍送「分支 ref 被回退」条目
    (format-patch 留底 + update-ref 锚点 + reset --soft)。"""
    _git(repo, "checkout", "--detach", "HEAD")
    _commit_file(repo, "d.txt", "d\n", "detached")  # HEAD 前移但 develop 指针不动 → 指针被回退形态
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
    assert (root / ".commands/review/scripts/check_review_trace.py").exists(), "闸门脚本不在盘上"

    rcfg = tomllib.loads((root / ".commands/review/config.toml").read_text(encoding="utf-8"))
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


def test_commit_reuses_same_tree_gate(repo, monkeypatch, capsys):
    calls = _setup_untouched_tree(repo, monkeypatch)
    assert commit_mod.main(["--no-push"]) == 1  # 首跑: commit 红停手, 但闸门已真跑并写绿凭据
    assert len(calls) == 1
    assert cache.load_cache(repo)  # 凭据落盘
    capsys.readouterr()

    assert commit_mod.main(["--no-push"]) == 0  # 树不变再跑: 凭据命中
    out = capsys.readouterr().out
    assert len(calls) == 1  # 第二次 run_gates 替身未被调用
    assert "闸门复用 1 条" in out and _result(out).startswith("提交成功 ")  # --no-push: 结果行仍报未推送


def test_commit_no_gate_reuse_forces(repo, monkeypatch, capsys):
    calls = _setup_untouched_tree(repo, monkeypatch)
    assert commit_mod.main(["--no-push"]) == 1
    assert len(calls) == 1
    capsys.readouterr()

    # --no-gate-reuse 与 --no-push 共存, 被 argparse 接受并透传到两处闸门调用
    assert commit_mod.main(["--no-push", "--no-gate-reuse"]) == 0
    out = capsys.readouterr().out
    assert len(calls) == 2  # 强制真跑: 替身照跑
    assert "闸门复用" not in out


def test_commit_no_gate_reuse_argparse_accepted():
    src = Path(commit_mod.__file__).read_text(encoding="utf-8")
    assert 'add_argument("--no-gate-reuse"' in src
    assert "force=args.no_gate_reuse" in src  # 两处闸门调用同一 force(静态钉面)


def test_post_rebase_rerun_also_reuses(repo, tmp_path, monkeypatch, capsys):
    """合流后步骤 6 复跑走同一凭据判定: match 面未变 → 第二轮不再真跑(同一 force)。"""
    calls = _patch_reuse_gate(monkeypatch)
    monkeypatch.setattr(commit_mod, "check_refs", lambda *a, **k: (True, []))
    monkeypatch.setattr(push_mod, "run_push", lambda steps=None: (True, "推送成功 abcdef01"))
    _write_msg(repo)
    (repo / "src").mkdir(exist_ok=True)
    (repo / "src" / "a.py").write_text("x = 1\n", encoding="utf-8")
    _push_remote_commit(repo, tmp_path, "b.txt", "b\n")  # 远端改非 match 面, src 面指纹不变

    assert commit_mod.main([]) == 0
    out = capsys.readouterr().out
    assert len(calls) == 1  # 提交前真跑一轮; 合流后复跑复用, 不再调 run_gates
    assert calls[0] == ["src/a.py"]
    assert "闸门复用 1 条" in out and _result(out).startswith("提交推送成功 ")


# ------------------------------------------------------------------ 机械基线切片(S3b)

SLICE_REL = "memory-bank/testing/baselines/26-12-06-1200-auto-abcdef12.md"


def _full_gate_note(hits) -> str:
    """复用行的 note 取自 test.full 那条命中(_gate_reuse 拼行用 gate.note)。"""
    notes = [str(g.get("note", "")) for g in hits if "test.full" in " ".join(str(x) for x in g.get("run", []))]
    assert notes and notes[0], "harness 必须命中真实 test.full 闸门"  # F4: 防 full_gate_hit 恒 False 回归
    return notes[0]


def _record_added(monkeypatch) -> list[str]:
    """记录逐路径 add 的参数, 其余 git 调用照真跑。"""
    added: list[str] = []
    real_git_run = commit_mod.git_run

    def _record_add(*args, **kwargs):
        if args[:2] == ("add", "--"):
            added.append(args[2])
        return real_git_run(*args, **kwargs)

    monkeypatch.setattr(commit_mod, "git_run", _record_add)
    return added


def test_commit_auto_attaches_generated_slice(repo, monkeypatch, capsys):
    """F4/F1: 改动面命中 test.full → full_gate_hit 必为 True; 非 full 闸门的复用行不得被当成
    full 复用, 切片照常落盘并随本笔暂存。替身不再吞掉 kwargs —— 逐项核对转发证据。"""
    _patch_ok_flow(monkeypatch)
    slice_file = repo / SLICE_REL
    slice_file.parent.mkdir(parents=True, exist_ok=True)
    slice_file.write_text("# 1 passed —— auto\n", encoding="utf-8")  # 让主流程真走到 git add

    other_reuse = "  - 闸门复用「ASCII 增量」: 凭据有效"  # 只复用别的闸门, full 真跑了

    def _gates_with_reuse(hits, ctx, *, force, emit=print, runner=None):
        assert _full_gate_note(hits)  # 本用例的 hits 必须含 full 闸门
        return [], [], 0, [other_reuse]

    monkeypatch.setattr(commit_mod, "run_gates_with_reuse", _gates_with_reuse)

    def _recorder(**kw):
        assert kw["full_gate_hit"] is True, kw  # F4: 钉住 full_gate_hit, 防恒 False 回归
        assert kw["full_gate_reuse_lines"] == [], kw  # F1: 非 full 复用被滤掉, 不挡切片
        return SLICE_REL, f"[slice] 已自动生成 {SLICE_REL}"

    monkeypatch.setattr(commit_mod._slice_auto, "auto_attach", _recorder)
    added = _record_added(monkeypatch)
    _write_msg(repo)
    (repo / "tests").mkdir(exist_ok=True)  # tests/* 命中真实 test.full 闸门(match = src/*, tests/*)
    (repo / "tests" / "t.py").write_text("def test_x(): pass\n", encoding="utf-8")
    assert commit_mod.main([]) == 0
    out = capsys.readouterr().out
    assert f"[slice] 已自动生成 {SLICE_REL}" in out
    assert SLICE_REL in added
    assert SLICE_REL in _git(repo, "show", "--name-only", "--format=", "HEAD").split()


def test_commit_full_gate_reuse_forwarded_no_slice(repo, monkeypatch, capsys):
    """F4: full 闸门自身的复用行必须原样转发给 auto_attach; 未真跑 full → 不暂存切片。"""
    _patch_ok_flow(monkeypatch)
    seen: dict = {}

    def _gates_with_reuse(hits, ctx, *, force, emit=print, runner=None):
        line = f"  - 闸门复用「{_full_gate_note(hits)}」: 凭据有效"
        seen["reuse_lines"] = [line]
        return [], [], 0, seen["reuse_lines"]

    monkeypatch.setattr(commit_mod, "run_gates_with_reuse", _gates_with_reuse)

    def _recorder(**kw):
        assert kw["full_gate_hit"] is True, kw
        assert kw["full_gate_reuse_lines"] == seen["reuse_lines"], kw  # 原样转发, 未被过滤掉
        return None, "[slice] 本轮闸门复用, 未真跑 full, 不落切片"

    monkeypatch.setattr(commit_mod._slice_auto, "auto_attach", _recorder)
    added = _record_added(monkeypatch)
    _write_msg(repo)
    (repo / "src").mkdir(exist_ok=True)  # src/* 命中真实 test.full 闸门
    (repo / "src" / "a.py").write_text("x = 1\n", encoding="utf-8")
    assert commit_mod.main([]) == 0
    out = capsys.readouterr().out
    assert "[slice] 本轮闸门复用, 未真跑 full, 不落切片" in out
    assert SLICE_REL not in added  # 复用轮不暂存切片
    assert SLICE_REL not in _git(repo, "show", "--name-only", "--format=", "HEAD").split()


def test_commit_slice_error_blocks_commit(repo, monkeypatch, capsys):
    """切片生成失败 = 一行原因 + 立即停手, 不带着缺失切片走到 git commit。"""
    _patch_ok_flow(monkeypatch)

    def _raise(**kw):
        raise commit_mod._slice_auto.SliceError("闸门报告缺失或不可读: .test-reports/last.json")

    monkeypatch.setattr(commit_mod._slice_auto, "auto_attach", _raise)
    msg = _write_msg(repo)
    (repo / "x.txt").write_text("x\n", encoding="utf-8")
    assert commit_mod.main([]) == 1
    assert capsys.readouterr().out == ("提交失败: 自动基线切片未生成 —— 闸门报告缺失或不可读: .test-reports/last.json\n")
    assert msg.exists()  # 提交未发生 → 消息文件保留
    assert _git(repo, "rev-list", "--count", "HEAD") == "1"


# ------------------------------------------------------------------ 基线切片裁剪(S2, 计划 26-12-11-1024)

# 必须比 SLICE_REL(26-12-06)更旧, 否则保留集把它一起留下(新切片强制纳入)
PRUNE_OLD_REL = "memory-bank/testing/baselines/26-11-01-0000-auto-11111111.md"


def _stub_full_gate(monkeypatch) -> None:
    """让闸门替身报 full 命中(无复用), 使 main 走到 auto_attach 的落切片分支。"""
    def _gates(hits, ctx, *, force, emit=print, runner=None):
        return [], [], 0, []

    monkeypatch.setattr(commit_mod, "run_gates_with_reuse", _gates)


def test_commit_prune_appends_deleted_to_stage(repo, monkeypatch, capsys):
    """真跑 full 的提交: 裁剪删掉的物理路径进 to_stage, 复用既有 rm --cached 路径进同一笔提交。"""
    _patch_ok_flow(monkeypatch)
    _stub_full_gate(monkeypatch)
    # 旧切片已落盘 + 已在 git 索引里, 供裁剪删除后走 rm --cached 登记删除
    old = repo / PRUNE_OLD_REL
    old.parent.mkdir(parents=True, exist_ok=True)
    old.write_text("# old\n", encoding="utf-8")
    _git(repo, "add", PRUNE_OLD_REL)

    def _recorder(**kw):
        return SLICE_REL, f"[slice] 已自动生成 {SLICE_REL}"

    monkeypatch.setattr(commit_mod._slice_auto, "auto_attach", _recorder)
    removed: list[str] = []
    real_git_run = commit_mod.git_run

    def _record_rm(*args, **kwargs):
        if args[:2] == ("rm", "--cached"):
            removed.append(args[3])  # git rm --cached -- <path>
        return real_git_run(*args, **kwargs)

    monkeypatch.setattr(commit_mod, "git_run", _record_rm)
    slice_file = repo / SLICE_REL
    slice_file.parent.mkdir(parents=True, exist_ok=True)
    slice_file.write_text("# 1 passed —— auto\n", encoding="utf-8")
    _write_msg(repo)
    (repo / "tests").mkdir(exist_ok=True)
    (repo / "tests" / "t.py").write_text("def test_x(): pass\n", encoding="utf-8")

    assert commit_mod.main([]) == 0
    out = capsys.readouterr().out
    assert "[prune]" in out
    assert PRUNE_OLD_REL in removed  # 被删路径复用了 rm --cached
    assert PRUNE_OLD_REL not in _git(repo, "show", "--name-only", "--format=", "HEAD").split()
    assert SLICE_REL in _git(repo, "show", "--name-only", "--format=", "HEAD").split()


def test_commit_reuse_round_skips_prune(repo, monkeypatch, capsys):
    """复用轮(slice_path 空)不裁剪, 不打 prune 行。"""
    _patch_ok_flow(monkeypatch)

    def _gates_with_reuse(hits, ctx, *, force, emit=print, runner=None):
        return [], [], 0, [f"  - 闸门复用「test.full」: 凭据有效"]

    monkeypatch.setattr(commit_mod, "run_gates_with_reuse", _gates_with_reuse)

    def _recorder(**kw):
        return None, "[slice] 本轮闸门复用, 未真跑 full, 不落切片"

    monkeypatch.setattr(commit_mod._slice_auto, "auto_attach", _recorder)

    def _must_not_prune(*args, **kwargs):
        raise AssertionError("复用轮不该触发裁剪")

    monkeypatch.setattr(commit_mod._slice_auto, "prune_slices", _must_not_prune)
    _write_msg(repo)
    (repo / "x.txt").write_text("x\n", encoding="utf-8")
    assert commit_mod.main([]) == 0
    assert "[prune]" not in capsys.readouterr().out


def test_commit_selective_report_skips_slice_and_prune(repo, monkeypatch, capsys):
    """S5/D12: 报告带 drop_baseline_slice=True → auto_attach 给空 path, prune 也一起跳过。"""
    _patch_ok_flow(monkeypatch)
    _stub_full_gate(monkeypatch)  # full 闸门真跑命中, 无复用 —— 只靠报告旗标拦切片
    reports = repo / ".test-reports"
    reports.mkdir(exist_ok=True)
    (reports / "last.json").write_text('{"drop_baseline_slice": true, "rc": 0}', encoding="utf-8")

    def _must_not_prune(*args, **kwargs):
        raise AssertionError("选择化轮不该触发裁剪")

    monkeypatch.setattr(commit_mod._slice_auto, "prune_slices", _must_not_prune)
    added = _record_added(monkeypatch)
    _write_msg(repo)
    (repo / "tests").mkdir(exist_ok=True)
    (repo / "tests" / "t.py").write_text("def test_x(): pass\n", encoding="utf-8")

    assert commit_mod.main([]) == 0
    out = capsys.readouterr().out
    assert "[slice] 选择化轮(不当基线), 不落切片" in out
    assert "[prune]" not in out
    assert not (repo / SLICE_REL).exists()
    assert SLICE_REL not in added
    assert SLICE_REL not in _git(repo, "show", "--name-only", "--format=", "HEAD").split()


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


def _seed_slice_template(repo: Path) -> None:
    dst = repo / ".agents" / "skills" / "memory-bank" / "templates" / "baseline.md"
    dst.parent.mkdir(parents=True, exist_ok=True)
    src = REPO_ROOT / ".agents" / "skills" / "memory-bank" / "templates" / "baseline.md"
    dst.write_text(src.read_text(encoding="utf-8"), encoding="utf-8")


@pytest.mark.parametrize("report_overrides", [
    {},  # 旧报告: 无 mode / drop_baseline_slice 字段
    {"mode": "collect", "drop_baseline_slice": False},  # 采集轮: 权威轮
], ids=["old-report-no-field", "collect-round"])
def test_commit_false_report_paths_land_slice_and_prune(repo, monkeypatch, capsys, report_overrides):
    """S5/D12: 旧报告 / collect 报告走真 auto_attach → 切片落盘 + prune 照常发生。"""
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
    added = _record_added(monkeypatch)
    _write_msg(repo)
    (repo / "tests").mkdir(exist_ok=True)
    (repo / "tests" / "t.py").write_text("def test_x(): pass\n", encoding="utf-8")

    assert commit_mod.main([]) == 0
    out = capsys.readouterr().out
    assert f"[slice] 已自动生成 {SLICE_REL}" in out
    assert "[prune]" in out and "[slice] 选择化轮" not in out
    assert (repo / SLICE_REL).is_file()
    assert not old.exists()
    assert SLICE_REL in added
    assert SLICE_REL in _git(repo, "show", "--name-only", "--format=", "HEAD").split()


@pytest.mark.parametrize("report_text", [None, "{bad", "[]"], ids=["missing", "bad-json", "non-dict"])
def test_commit_missing_or_corrupt_report_passes_drop_false(repo, monkeypatch, capsys, report_text):
    """缺报告/坏 JSON/非 dict 不得被误判成选择化轮: drop_baseline_slice 必须传 False。"""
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


def test_commit_prune_error_blocks_commit(repo, monkeypatch, capsys):
    """裁剪失败 = 一行原因 + 立即停手, 不带着半截裁剪走到 git commit。"""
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
    assert _git(repo, "rev-list", "--count", "HEAD") == "1"
