"""test_memory_bank_docs 测试计划: Memory Bank 结构守卫测试 (TASK010; 2026-09-18 随任务档案改名同步更新)。

守什么: 知识库的"跨会话连续性"完全依赖 `memory-bank/tasks/` 与入口文件的**结构化约定** —
状态分区与档案 `Status` 不一致、必备章节缺失, 下次会话就无法从 `tasks/` 续作
(2026-11-08 重构: tasks 索引与顶层易变件已删, 相关守卫随宿主文件收缩)。这些判定都是纯静态的,
用测试守住成本极低。

2026-09-18 起档案命名由 `TASKnnn-<slug>.md` 改为 `YY-MM-DD-<slug>.md`(全局序号在 9 个并行
worktree 下必然撞号)。本文件在兼容期内同时接受两种命名, 主键一律取"去掉编号 / 日期前缀后的 slug"。

2026-09-30 **cap 债务制**改造 (计划 `memory-bank/plans/26-09-30-2112-plan-memory-bank-cap-debt.html`):
尺寸类 cap 从"提交前置条件"降级为**债务**(超限只是读起来更贵, 事实源完好) —— 除 `AGENTS.md`
(越过它发生的是 IDE 注入**截断**, 尾部对模型真不可见, 是硬规定, 超了仍拦)。所以本文件删掉了
对 KB 角色**现行文档尺寸**的断言, 换成「债务可发现性」断言: 造一个超限文件, 它必须被报成
warn 而不是 problem —— 守住"降级后的严重度仍然正确", 而不是"今天的文件恰好不超"。

## 测试计划


知识库目录化守卫 (检查器在 memory-bank skill 的 `scripts/check_kb_structure.py`, 进程内 import):

- test_kb_files_respect_caps: 原「## 测试计划」条目见 test_memory_bank_naming.py(跨分文件共用同一用例条目, 文案未改)
- test_kb_pitfall_entries_have_required_fields: pitfalls 条目含 触发 / 判别 / 处置
- test_doc_forms_decision_tree_declares_form_axis: 决策树带「形态判定 (Form)」列, 三值齐且写明与四工位正交 (2026-11-05 计划 §07 P3)
- test_kb_cap_debt_is_discoverable_not_blocking: 造超限文件 → 必须报成 warn(债务) 而不是 problem
- test_agents_md_cap_is_hard_not_debt: AGENTS.md 超 8,000 仍是 problem(硬规定), 且不出现在债务清单里
- test_kb_baseline_slice_cap_is_debt_active_reports_none: kb.active 债务移除后 collect 二元组、结构坏仍判红; 基线切片尺寸债务(独立链)仍在
- test_kb_active_has_no_slice_count_debt: 120 条切片也不报债务, --check rc 0 且 stderr 无债务行(防债务链复活)
- test_kb_active_zero_write_in_all_modes: P2 零写入 —— 默认 / --check 一律不改盘; --all / -n 逃生口已删, --check 仍拦坏命名切片
- test_kb_active_timeline_includes_done_and_sources: P2 时间流 —— task/plan/issue/冻结切片每文件一行, Done 状态仍可见, 按时间倒序, 陈旧标记紧凑
- test_kb_active_issue_timeline_uses_last_status_log: 真实 issue 日志 (HH:MM + 描述 + <strong>) 末行给时间; 摘要取 lede 原文, 坏 issue-stamp 不抹掉有效 doc-updated
- test_kb_active_without_slice_dir_still_renders_machine_zone: 无 active-context/ 目录时默认视图照常现算机器区, --check rc=0 且提示「结构校验跳过」
- test_context_caps_hard_and_debt_split: `check_context_caps.py` 的 AGENTS.md 只在 `HARD_CAPS`、不进债务组
- test_skill_caps_values_are_locked: `SKILL_CAPS` 15 条键值逐条钉死 (计划 26-11-28-2037 R5「瘦后 cap 只紧不松」; 后续批次下调 cap 须随批更新本用例期望值; ui-design 3000 为计划 26-12-15-1432 D10 新增)
- test_skill_frontmatter_is_valid: 遍历 `.agents/skills/*/SKILL.md`, YAML frontmatter 起止标记齐、`name` 与目录同名、`description` 非空、`user-invocable` 若出现须为布尔字面量 (2026-12-15, 评审 F12)
- test_context_caps_files_mode_wiring: `check_context_caps.py` 认 `--files`(闸门收窄方案 D) —— 非帽点传入时空组不打印、rc 0
- test_context_caps_default_hides_pass_keeps_debt_and_warn: 命令成功静默 —— 默认无 `[PASS]`, 但债务行(含 guards.md 那条)、`[WARN]` 与汇总行照旧
- test_context_caps_default_keeps_stop_and_summary: 默认仍打 `[STOP]` 行与超限汇总、rc=1 —— 失败路径不静默
- test_context_caps_show_pass_restores_detail: 显式 `--show-pass` 恢复完整 PASS 明细, 行动项一条不丢
- test_context_caps_strict_rc_and_clean_mode: `--strict` 有债务 rc=1 / 无债务 rc=0, 默认模式有债务仍 rc=0
- test_context_caps_quiet_is_noop: `--quiet` 退化为兼容空操作, 与 `--show-pass` 同用时明细优先
- test_check_caps_only_scopes_kb_walk: `check_caps(only=)` 只算传入文件(方案 D) —— 集内报债务、集外不读不报, None=全量不变
- test_doc_links_are_not_broken: 全库相对链接存在性 (检查器 memory-bank skill 的 `scripts/check_doc_links.py`, 2026-10-06 从根 `scripts/` 迁入)
- test_doc_links_rejects_windows_normalized_targets: 存在性按 Linux 口径判 —— 结尾点(`kb/...`) / 大小写不符 判坏链, 本机 Windows 的路径归一化不得让它恒绿 (2026-10-11 CI 单条红的根因)
- test_doc_links_scan_covers_agents_skills: `.agents/skills/` 与 `.agents/ui-skills/` 都在默认扫描面 —— skill 文件的相对链接改名/删件后机检不再恒绿 (issue 26-11-28-2317 条 10; 计划 26-12-15-1432 D7 加 ui-skills 根)
- test_doc_links_freezes_transplanted_skill_subtrees: 第三方移植语料子树冻结排除 (`FROZEN_SKILL_SUBTREES` 三前缀带根名钉死), 排除面外的新 skill 照常入扫 (issue 26-11-28-2317 条 10; 计划 26-12-15-1432 D14)
- test_doc_links_all_mode_collects_docs_once: `--all` 下 docs/ 只收一遍 (`EXTRA_DIRS` 与 all_dirs 分支去重), 坏链不成对; 默认面仍不含 docs/ (issue 26-11-29-2032 条 6)
- test_doc_links_deleted_baseline_slice_is_known_dead: 指向已裁 baselines 旧切片的坏链按已知死亡跳过 (计划 26-12-11-1024 D8), 现存切片坏链照常判红

文档族注册表与 kb.new / kb.wrap (2026-10-17 P1, 计划 26-10-17-0527; 实现与检查器在
memory-bank skill 的 `scripts/new_doc.py` / `wrap_session.py` / `check_doc_templates.py`,
**进程内 import** —— 本项目测试禁止起子进程):

- test_commit_gate_covers_kb_check: 原「## 测试计划」条目见 test_memory_bank_cli.py(跨分文件共用同一用例条目, 文案未改)

kb.status / kb.bump 与 D4 反向补链 (2026-10-17 P2, 计划 26-10-17-0527; 实现与检查器在
memory-bank skill 的 `scripts/flip_status.py` / `bump_doc.py`, **进程内 import**):


二期四族 pitfall/report/baseline/progress 与守卫扩面 (2026-10-17 P3, 计划 26-10-17-0527;
实现 = `_common.FAMILIES` 扩行 + `templates/` 四件 + new_doc 分派 + check_doc_templates
扩扫描面, 进程内 import; 验收: 计划 §07 P3 行):


时间守卫 (检查器 memory-bank skill 的 `scripts/timekit.py`, 2026-10-06 加):

- test_timekit_now_is_utc_plus_8_naive: 取时是 UTC+8 naive 墙钟 (与本地时区无关, 无 tzinfo)
- test_timekit_guards_catch_three_layers: 文件名未来 / 坏「最后活动」/ 斜杠日期三种种子全逮住
- test_timekit_flags_date_only_filename: date-only 旧名显式判红, HHMM 合法名与无前缀件不误报
- test_cap_task_freeze_boundary_by_minute: cap 冻结边界按完整时间戳(11-04-2359 豁免, 11-05-0000/0001 参与)
- test_timekit_flags_illegal_hhmm_value: 非法时分/月日的 HHMM 名仍判红, 合法名绿
- test_timekit_full_scan_descends_into_pitfalls_attachments: 全量递归扫 attachments 子目录, 下划线目录剪枝
- test_timekit_body_ignores_code_and_paths: 正文层跳过代码上下文与路径标识符 (不误报)
- test_timekit_check_is_green_on_current_kb: 存量 KB 零违规 (清洗完成后)
- test_timekit_check_without_files_scans_full_kb: 无参 `--check` 仍全量扫(深层子目未来日期必逮住; 误退化成空清单增量即红)
- test_timekit_files_narrowing_keeps_future_date_red_and_skips_others: `--files` 只扫传入文件 —— 传入的未来日期仍判红, 盘上未传入的脏件既不报也不污染 rc (收窄不放松判据)

回写措辞守卫 (检查器 memory-bank skill 的 `scripts/check_wording.py`, 2026-10-07 加):

- test_wording_guard_is_green_on_current_kb: 存量 KB 零违规 (清洗完成后)
- test_wording_guard_flags_status_but_exempts_dated_and_tree_state: 无日期状态行判红; 日期流水 / 树态 / 行内代码引述 / 豁免标记 都不报
- test_wording_guard_is_wired_into_kb_check: 守卫已挂进 `kb.check` 的 run 列表 (不接线 = 没人跑)
- test_commit_gate_covers_kb_check: 提交闸门 [[gates]] 覆盖 `kb.check` 的每一条 `--check` (gen_all 展开成 GENERATORS) —— 漏挂 = 静默红 (2026-10-11 实测: 基线切片缺三行头致 kb.check 恒红而闸门不拦)
- test_number_guard_exempts_dated_code_and_reports_only_overflow: 判据族 B 裸数字判红; 日期/代码/豁免标记不报; 存量冻结只报溢出
- test_number_guard_is_green_on_current_kb: 当前 KB 裸数字未超冻结常数 (存量冻结; 超出 = 本轮新增手抄)
- test_number_guard_dated_exemption_does_not_cover_continuation_lines: 已知边界 —— 日期豁免只认首行, 续行照常入判
- test_number_guard_diff_reports_true_new_lines_not_tail_sample: 超线报真新增 (对 HEAD 基线多重集做差), 不拿扫描序末 N 条顶「新增」名义 (issue 26-11-17-0852)
- test_number_guard_diff_matches_by_multiset_not_set: 同文行按出现次数配对, 只超出条数算新增
- test_number_guard_head_baseline_absent_without_git_dir: 非 git 环境无子进程短路 (返回 None 退回扫描序启发式)
- test_number_guard_collect_reports_true_new_with_head_baseline: 接线 —— collect_violations 有 HEAD 基线时报真新增而非末 N 条 (monkeypatch 基线, 不起子进程)
- test_memory_bank_instructions_match_current_structure: `memory-bank.instructions.md` 与当前结构一致 (2026-09-23 瘦身后针列表同步换过)
- test_skill_cap_table_matches_cap_policy: SKILL.md 的 cap 表数值集合 == `_common.CAP_POLICY` (防手抄表漂移)
- test_create_issue_type_table_matches_types: create-issue SKILL.md 类型表(slug+中文名 8 对) == `_common.TYPES` (防手抄表漂移; 中英对应钉死在本用例, 改名须随批更新期望)

常驻锚防流水守卫 (检查器 memory-bank skill 的 `scripts/check_mutation_anchor.py`, 2026-10-31 加):

- test_mutation_anchor_guard_is_green_on_current_kb: 蒸馏改版后的常驻锚零违规 (§07 一张记录表 + 一行式状态日志)
- test_mutation_anchor_guard_flags_ledger_log_and_round_numbers: 台账字样 / 白名单外节 / 逐轮流水数字 / 状态日志超限逐类判红; 清白件零误报
- test_mutation_anchor_guard_mounted_explicitly_out_of_default_chain: (2026-11-17 S2, 原 test_mutation_anchor_guard_is_wired_into_kb_check_and_gate 改钉新形态) 守卫摘出 kb.check 默认链、经 kb 包 kb.anchor 显式挂载 + 闸门改指 —— 摘挂同批, 漏挂即红
- test_doc_map_guard_mounted_explicitly_out_of_default_chain: (2026-11-17 S2, 用户拍板 2026-11-16) gen_doc_map 与锚守卫同款处置: 摘出 kb.check 默认链、经 kb 包 kb.docmap 显式挂载 + 闸门改指 —— 摘挂同批, 漏挂即红
- test_kb_check_default_chain_empty_kb_audit: (2026-11-17 S2.4) 默认链空库恒绿审计: 两守卫摘链后其余 8 成员对新空库骨架**全绿** (S2 验收原文「空库首跑绿」实测达标); gen_doc_map / check_mutation_anchor 空库判红(摘链判据)同件钉住。check_html 不接 --root —— monkeypatch find_root 真跑全量 rglob + 坏 HTML 红验, 不让恒绿成员冒充活体校验(评审 RB)


状态漂移守卫 (检查器 memory-bank skill 的 `scripts/check_status_drift.py`, 2026-10-31 加, **进程内
import**, tmp 夹具不碰真实 memory-bank/; B issue badge vs meta / 异常 status-unreadable 两档
硬拦 rc=1, D 完成断言清单只提示; 2026-11-08 重构 W5: 原 A/C 反链两档随 progress/ 目录退役
删除, 对应四条测试同批删除):

- test_status_drift_gate_b_badge_vs_meta: badge≠meta 红; badge==meta / 缺失(文档化边界) / 括注后缀「Open(常驻)」过; ASCII 字母后缀「Opened」红
- test_status_drift_gate_d_exemptions: 否定前缀(未/尚未/没有)/日期行/围栏代码/行内代码豁免; Open/In Progress 正文裸完成词列出; Done 正文完成词不列
- test_status_drift_anomaly_on_unreadable_status: issue-status meta 缺失 / 词表外值 → status-unreadable 异常, rc=1 (doc-status-meta.md: ring, 不静默丢)
- test_status_drift_guard_is_wired_into_kb_check_and_gate: 守卫已挂进 kb.check 与提交闸门两侧(与 test_mutation_anchor_guard_is_wired_into_kb_check_and_gate 同旨)
- test_status_drift_quiet_suppresses_only_all_clear_and_keeps_d_list: 命令成功静默 —— --quiet 只压全绿行, 低置信 D 清单照旧

HTML 结构守卫 (检查器 memory-bank skill 的 `scripts/check_html.py`, 2026-11-01 加, **进程内
import**; L1 行级正则 + L2 stdlib 解析器残缺标签名校验双网, script/style 区遮蔽防 JS 字面量
误报; 全库存量基线 = 零命中, 命中即新增 —— 无存量豁免清单; 更广的规范级伤害归 `--vnu` 巡检):

- test_html_guard_flags_broken_endtag_and_passes_clean: `</code)` 缺 `>` 双网命中(L1 行级 + L2 残缺名), 补 `>` 后零命中 —— 26-11-01 两起事故(issues/26-11-01-0334 s2-s7 掉左栏 / reports/26-10-14-1110:320)的最小复现形态钉住
- test_html_guard_ignores_script_literal_regex: `<script>` 内 JS 字面量 `replace(/</g, …)` 不判红(存量实况 plans/26-09-25-2043:502; 分词器 script data 态不认标签, L1 遮蔽 + L2 CDATA 态双保险, 首跑实测无遮蔽时全库误报)
- test_html_guard_corpus_zero_hits: 全库 645 件 HTML 存量零命中(冻结线起点)
- test_check_html_check_with_explicit_paths_scans_only_them: `--check` 与显式 paths 共存 —— 只扫给定文件(坏件判红/干净件绿, 坏件在盘也不波及), 无参仍全量, 非 html 传入在脚本内摘掉 (2026-11-09 计划 §04 S2)
- test_html_guard_wired_into_kb_check_and_gate: 守卫挂进 kb.check 与提交闸门两侧(同 test_mutation_anchor 钉法), v.Nu 增量闸门行与 kb.html-audit 巡检任务同鍗住
- test_html_vnu_meta_only_normalization_folds_stamp_and_time: 全库改名适配的路径/时刻归一判据 — 旧/新戳与补分前后归一后同串, 正文实质改动仍留差异(纯函数, 不触发 git 子进程)
- test_html_vnu_meta_only_skip_is_opt_in: --skip-meta-only 默认关闭, 不带开关不改 run_vnu 行为
- test_html_vnu_main_wires_skip_flag_and_stable_base: main 传开关到 run_vnu, 合流两轮 diff 基线钉成同一提交
- test_html_meta_only_changes_pairs_diff_and_fails_closed: meta 行/纯路径平移才豁免, 正文实质改动不豁免, git 失败关闭
- test_html_vnu_skips_vue_template_fragments: `shared/tpl/` 下的 Vue 模板分片不送 v.Nu(`v-if`/`@click`/`:prop` 是指令, 必然被判 Attribute not allowed; 26-11-02 首次提交改分片实测 22 条); 判据只认路径, 全被摘掉时不碰 java/vnu.jar

成功静默分类收录守卫 (计划 26-12-10-1112 第4步 / D6 D7, 单点在 commands 收录引导):

- test_silent_success_classification_guide_is_single_point: 四类 + fail-closed 句 + 两个明细开关在 howto-add-command.md, commands SKILL.md / AGENTS.md 不复制分类表且仍在上限内
"""

from __future__ import annotations

import re

import sys

from collections import Counter

from datetime import datetime
from pathlib import Path

from kb_test_support import (
    MB,
    ROOT,
    SKILL,
    SKILL_SCRIPTS,
    _check_html,
    _doc_links_module,
    _drift_fixture,
    _drift_issue,
    _drift_run,
    _drift_task,
    _kb_checker,
    _mutation_anchor,
    _p2_fixture,
    _status_drift,
    _timekit,
    _wording,
    _write_plan,
    _write_slice,
)


def test_kb_files_respect_caps() -> None:
    """**硬规定** cap 必须绿 —— 2026-09-30 债务制后, `check_caps` 的 problems 只剩这一类。

    尺寸类 cap 降级前后, 本用例的名字没变、语义变了: 它现在只拦 `HARD_CAP_ROLES`
    (唯一成员 `agents` = AGENTS.md —— 越过 8,000 是 IDE 注入**截断**, 尾部对模型真不可见)。
    其余角色的尺寸超限进了 warns(债务): 不拦提交, 由 `doc.caps` 在提交时现算并转告用户,
    清理另开会话 —— 判红的代价是在会话最贵的时刻逼出文档手术返工(计划 §01 根因)。
    """
    problems, _warns = _kb_checker().check_caps(ROOT, MB)
    assert not problems, "\n".join(problems)

    # 硬规定单点: AGENTS.md 的 8,000 不由本文件定义, 但"它必须仍在硬规定里"要钉住 ——
    # 万一有人把它搬进债务组, 上面那条 assert 会变成恒绿(AGENTS.md 超限也不再有人拦)。
    checker = _kb_checker()
    assert checker.HARD_CAP_ROLES == ("agents",
                                     ), (f"硬规定角色集变了: {checker.HARD_CAP_ROLES} —— AGENTS.md 的截断语义必须留在 problems 侧")
    agents_size = checker.char_count(ROOT / "AGENTS.md")
    assert agents_size <= checker.CAP_POLICY["agents"], (
        f"AGENTS.md {agents_size:,} 字符 > 硬上限 {checker.CAP_POLICY['agents']:,} —— "
        "超出部分注入时被 slice 掉, 必须就地削薄(不套 50% 收缩, 也没有挂账通道)"
    )


def test_kb_pitfall_entries_have_required_fields() -> None:
    """pitfalls 条目含 触发 / 判别 / 处置 三必填字段 (`- **触发**: …`)。"""
    problems = _kb_checker().check_pitfall_entries(ROOT, MB)
    assert not problems, "\n".join(problems)


def test_doc_forms_decision_tree_declares_form_axis() -> None:
    """决策树必须带「形态判定 (Form)」列 —— 写前先判 reference / how-to / explanation。

    2026-11-05 计划 26-11-05-1049 §07 P3: 只做判定列, **不引入**四象限目录、也不改四工位命名;
    Form 切内容形态, 与制品用途/寿命正交。
    """
    text = (MB / "conventions" / "doc-forms.md").read_text(encoding="utf-8")
    assert "形态判定 (Form)" in text, "决策树缺形态判定列"
    for word in ("`reference`", "`how-to`", "`explanation`"):
        assert word in text, f"Form 三值缺 {word}"
    assert "正交" in text, "必须写明 Form 与四工位正交 (否则会被误读成第二套目录体系)"


def test_kb_cap_debt_is_discoverable_not_blocking(tmp_path: Path) -> None:
    """尺寸债务**必须可发现**: 造一个超限文件, 它得报成 warn(债务) 而不是 problem(判红)。

    为什么改成这样断言: 降级之后, "断言现行文档都不超"会退化成恒绿 —— 债务制**允许**文件超限,
    那时守卫不响, 但 `doc.caps` 必须响。所以这里守的是"严重度仍然正确", 而不是"今天恰好不超"。
    """
    checker = _kb_checker()
    root, mb = tmp_path, tmp_path / "memory-bank"
    (mb / "evergreen").mkdir(parents=True)
    (mb / "evergreen" / "_about.md").write_text("# t\n> 摘要: x\n> 触发: y\n", encoding="utf-8")
    big = mb / "evergreen" / "big.md"
    big.write_text("# 大\n> 摘要: x\n> 触发: y\n" + "x" * 30_000, encoding="utf-8")

    problems, warns = checker.check_caps(root, mb)

    assert not problems, f"尺寸超限不该再进 problems(它已是债务): {problems}"
    assert any("big.md" in w and "超 cap" in w for w in warns), f"超限文件没被报成债务: {warns}"
    assert any("债务" in w for w in warns), f"债务行必须自带处置口径(转告用户另开会话清理): {warns}"


def test_agents_md_cap_is_hard_not_debt(tmp_path: Path) -> None:
    """AGENTS.md 超 8,000 仍是 problem(硬规定), 且**不出现在债务清单里**。

    它越过的不是预算而是**截断点**: IDE 注入 `slice(0, 8000)`, 尾部对模型真不可见 ——
    所以 2026-09-30 用户拍板: 不能超、不套 50% 收缩、不进债务体系(它不常改, 一旦改了就该顺手合规)。
    """
    checker = _kb_checker()
    root, mb = tmp_path, tmp_path / "memory-bank"
    mb.mkdir()
    (root / "AGENTS.md").write_text("x" * 8_001, encoding="utf-8")

    problems, warns = checker.check_caps(root, mb)
    assert any("AGENTS.md" in p and "超 cap" in p for p in problems), f"AGENTS.md 超限必须仍是 problem: {problems}"
    assert not any("AGENTS.md" in w for w in warns), f"AGENTS.md 不该进债务清单: {warns}"

    # 剔除硬规定角色后(这正是 `doc.caps` 的调用形态), 它既不进债务、也不该留下 problems
    debt_roles = tuple(r for r in checker.DEFAULT_ROLES if r not in checker.HARD_CAP_ROLES)
    debt_problems, debt_warns = checker.check_caps(root, mb, debt_roles)
    assert not debt_problems and not debt_warns, (
        f"剔除 {checker.HARD_CAP_ROLES} 后不该再有任何输出: {debt_problems} / {debt_warns}"
    )


def test_kb_baseline_slice_cap_is_debt_active_reports_none(tmp_path: Path) -> None:
    """kb.active 侧债务已移除(collect 二元组); 命名/三行头结构坏仍判红; 基线切片尺寸债务仍在。

    2026-12-06 用户定调彻底移除 kb.active 债务: 零写入现算后切片冻结只读、不再蒸馏, "蒸馏到 N 条"
    无从执行。基线切片的尺寸债务走 gen_baseline_recent(独立于 kb.active), 不在本次移除范围。
    """
    import gen_active_recent
    import gen_baseline_recent

    slice_dir = tmp_path / "active-context"
    slice_dir.mkdir()
    for i in range(3):
        (slice_dir / f"26-01-0{i + 1}-0000-s{i}.md"
        ).write_text(f"# s{i}\n> 摘要: x\n> 最后活动: 2026-01-0{i + 1} 00:00\n", encoding="utf-8")
    rows, problems = gen_active_recent.collect(slice_dir, tmp_path)
    assert not problems, f"合规切片不该报问题: {problems}"
    assert len(rows) == 3

    # 尺寸超限(>12,000 slice cap)不再产生债务: collect 仍二元组、不报 problem、照常入行
    (slice_dir /
     "26-01-04-0000-big.md").write_text("# big\n> 摘要: x\n> 最后活动: 2026-01-04 00:00\n" + "x" * 13_000, encoding="utf-8")
    rows, problems = gen_active_recent.collect(slice_dir, tmp_path)
    assert not problems, f"尺寸超限不该判红(kb.active 无尺寸债务): {problems}"
    assert len(rows) == 4, "超限切片仍应作为一行进入时间流"

    # 命名坏了 = 结构问题, 仍判红(债务移除不放松结构守阵)
    (slice_dir / "bad-name.md").write_text("# bad\n", encoding="utf-8")
    _rows, problems = gen_active_recent.collect(slice_dir, tmp_path)
    assert any("文件名不合" in p for p in problems), f"不合规命名必须仍是 problem: {problems}"

    # 基线切片(独立链): 尺寸超限仍是债务, 不受 kb.active 债务移除影响
    base_dir = tmp_path / "memory-bank" / "testing" / "baselines"
    base_dir.mkdir(parents=True)
    # root 传 tmp_path, rel 才会是 `memory-bank/testing/baselines/...` → 命中 baseline-slice 档 (8,000)
    (base_dir / "26-01-01-0000-b0.md").write_text("# b\n> 摘要: x\n" + "x" * 9_000, encoding="utf-8")
    _rows2, problems2, warns2 = gen_baseline_recent.collect(base_dir, tmp_path)
    assert not problems2, f"基线切片尺寸不该判红: {problems2}"
    assert any("债务" in w for w in warns2), f"基线切片超限必须报成债务: {warns2}"


def test_kb_active_has_no_slice_count_debt(tmp_path: Path, monkeypatch, capsys) -> None:
    """2026-12-06 彻底移除: 120 条合规切片不产生任何债务行, --check rc 0 且 stderr 静默。

    真实造 120 个合规切片(而非 monkeypatch 压阈值), 钉住三件事: collect 返回二元组无 warns /
    过时的「蒸馏到 60~80」文案不再出现 / --check 退出码仍 0(结构守阵不受影响)。三常量
    SLICE_COUNT_* 已从 _common 删除, 本用例不再引用它们。
    """
    if str(SKILL_SCRIPTS) not in sys.path:
        sys.path.insert(0, str(SKILL_SCRIPTS))
    import gen_active_recent
    import _common

    assert not any(n.startswith("SLICE_COUNT") for n in vars(_common)), ("SLICE_COUNT_* 三常量应随 kb.active 债务一并删除")

    slice_dir = tmp_path / "memory-bank" / "active-context"
    slice_dir.mkdir(parents=True)

    def write_slices(n: int) -> None:
        for i in range(n):
            day, hour = 1 + i // 24, i % 24
            (slice_dir / f"26-01-{day:02d}-{hour:02d}00-s{i}.md"
            ).write_text(f"# s{i}\n> 摘要: x\n> 最后活动: 2026-01-{day:02d} {hour:02d}:00\n", encoding="utf-8")

    write_slices(120)
    _rows, problems = gen_active_recent.collect(slice_dir, tmp_path)
    assert not problems, f"合规切片不该报结构问题: {problems}"

    # 120 条时 --check 仍返回 0, 且 stderr 无任何债务行(旧文案「蒸馏到」「上限 120」必须消失)
    monkeypatch.setattr(
        sys,
        "argv",
        ["gen_active_recent.py", "--check", "--root",
         str(tmp_path), "--mb-dir",
         str(slice_dir.parent)],
    )
    assert gen_active_recent.main() == 0, "无债务时 --check 退出码必须为 0"
    err = capsys.readouterr().err
    assert "[债务]" not in err and "蒸馏到" not in err and "上限 120" not in err, (f"kb.active 不应再输出条数债务/过时蒸馏文案: {err}")


def test_kb_active_zero_write_in_all_modes(tmp_path: Path, monkeypatch) -> None:
    """P2: kb.active 在任何模式都不落盘 —— 默认 / --check 全零写入; --all / -n 已删。

    冻结切片只读: 坏命名的切片仍由 --check 判红 (结构可解析性守阵不因「零文件」退化), 但检查
    本身不改一行。快照覆盖 tmp 根下全部文件, 包含切片、task YAML 与临时输出。
    """
    mb = _p2_fixture(tmp_path)
    _write_slice(mb)
    bad = mb / "active-context" / "bad-name.md"
    bad.write_text("# bad\n", encoding="utf-8")

    def snapshot() -> dict[str, bytes]:
        return {p.relative_to(tmp_path).as_posix(): p.read_bytes() for p in tmp_path.rglob("*") if p.is_file()}

    before = snapshot()
    base = ["--root", str(tmp_path), "--mb-dir", str(mb)]
    for argv in (base, base + ["--check"]):
        rc, out = _run_kb_script(monkeypatch, "gen_active_recent", argv)
        assert rc in (0, 1)
        assert "Traceback" not in out
        assert snapshot() == before, f"kb.active {' '.join(argv)} 不得写盘: {sorted(set(snapshot()) ^ set(before))}"

    rc, out = _run_kb_script(monkeypatch, "gen_active_recent", base + ["--check"])
    assert rc == 1 and "文件名不合" in out, f"存量切片结构仍需可判红: {out}"

    import pytest

    for flag in ("--all", "-n"):
        with pytest.raises(SystemExit) as exc:
            _run_kb_script(monkeypatch, "gen_active_recent", base + [flag])
        assert exc.value.code == 2, f"逃生口 {flag} 必须真的删掉: {exc.value}"


def test_kb_active_timeline_includes_done_and_sources(tmp_path: Path, monkeypatch) -> None:
    """P2: 时间流三源同流 —— task/plan/冻结切片每文件一行, Done 可见, 按时间倒序, 陈旧标记紧凑。"""
    import task_yaml

    mb = _p2_fixture(tmp_path)
    plan_path = _write_plan(mb)
    plan_text = plan_path.read_text(encoding="utf-8")
    plan_path.write_text(
        plan_text.replace("<h2>", '<p class="lede">计划原文摘要: P2 冒烟</p>\n<h2>', 1),
        encoding="utf-8",
        newline="\n",
    )
    slice_path = _write_slice(mb)
    moment = datetime(2026, 12, 2, 2, 0)
    task_yaml.write(
        mb / "tasks" / "26-12-02-active-done.yaml",
        task_yaml.new_document(
            "active-done",
            steps=[{
                "id": "verify",
                "state": "done",
                "evidence": "ok",
                "updated": "2026-12-02 02:00"
            }],
            events=[{
                "time": "2026-12-02 02:00",
                "command": "kb.step",
                "step": "verify",
                "from": "open",
                "to": "done"
            }],
            status="Done",
            moment=moment,
        ),
    )

    rc, out = _run_kb_script(monkeypatch, "gen_active_recent", ["--root", str(tmp_path), "--mb-dir", str(mb)])
    assert rc == 0, out
    assert "active-done.yaml" in out and "kb.step verify: open → done" in out, f"task 最新事件摘要必须入流: {out}"
    assert "Done" in out and "其中 Done" not in out, f"状态列必须可见, 页脚不得复述 Done 计数: {out}"
    assert "计划原文摘要: P2 冒烟" in out, f"plan 摘要必须取 lede 原文: {out}"
    assert "memory-bank/plans/" not in out and plan_path.name in out, f"文件列只留文件名: {out}"
    assert slice_path.name in out, f"冻结切片必须入流: {out}"
    assert out.index("active-done.yaml") < out.index(plan_path.name), "时间流必须按时间倒序 (新事件在前)"
    assert "共3条" in out and out.splitlines()[-1].startswith("共3条·"), f"页脚入流数按每文件一行计: {out}"
    for name in ("26-12-02-active-done.yaml", plan_path.name, slice_path.name):
        assert sum(name in line for line in out.splitlines()) == 1, f"{name} 必须只出一行: {out}"
    stale_lines = [line for line in out.splitlines() if "[陈旧" in line]
    assert all(slice_path.name in line for line in stale_lines), f"陈旧标记只属冻结切片: {stale_lines}"
    assert stale_lines and "待归档" not in out, f"陈旧标记必须压成 [陈旧N天]: {out}"


def test_kb_active_issue_timeline_uses_last_status_log(tmp_path: Path, monkeypatch) -> None:
    """真实 issue 日志行给时间 + 完整状态迁移: 可带 HH:MM、任意描述、<strong> 包裹。"""
    root = tmp_path
    mb = root / "memory-bank"
    (mb / "issues").mkdir(parents=True)
    issue = mb / "issues" / "26-11-05-2000-bug-issue-timeline.html"
    body = """<html><head>
<meta name="issue-status" content="Done">
<meta name="doc-topic" content="issue-timeline">
<meta name="doc-updated" content="26-11-05-2000">
<meta name="issue-stamp" content="not-a-time">
</head><body>
<p class="lede">issue 原文摘要: 时间流要读状态日志末行</p>
<h2>状态变更日志</h2>
<ul>
  <li>2026-11-05 21:10 — 用户指派认领，状态 <strong>Open → In Progress</strong>；挂靠计划 S1。</li>
  <li>2026-11-06 02:43 — 计划 S1-S5 落地完毕，状态 <strong>In Progress → Done</strong>。Done 口径 = 计划 §01 五条：1) mypy 接入；2) RUF013 归零；3) 优先模块注解补全。</li>
</ul>
</body></html>
"""
    issue.write_text(body, encoding="utf-8", newline="\n")

    rc, out = _run_kb_script(monkeypatch, "gen_active_recent", ["--root", str(root), "--mb-dir", str(mb)])
    assert rc == 0, out
    line = next(line for line in out.splitlines() if issue.name in line)
    assert "26-11-06 02:43" in line, f"时间必须取末行的 HH:MM 而非 doc-updated: {line}"
    assert "26-11-05 21:10" not in line, f"不能用上一条日志的时间: {line}"
    assert "issue 原文摘要: 时间流要读状态日志末行" in line, f"摘要必须取 lede 原文: {line}"
    assert line.split("\t")[3] == "Done", f"状态列仍须来自 issue-status: {line}"

    # F2 回归: issue-stamp 坏值不得把 doc-updated 的合法时间洗成 None (回退文件名日期)。
    issue.write_text(body.replace("2026-11-06 02:43 — 计划", "2026-11-05 19:00 — 计划"), encoding="utf-8", newline="\n")
    rc, out = _run_kb_script(monkeypatch, "gen_active_recent", ["--root", str(root), "--mb-dir", str(mb)])
    line = next(line for line in out.splitlines() if issue.name in line)
    assert "26-11-05 20:00" in line, f"坏 issue-stamp 下应保留 doc-updated: {line}"


def test_kb_active_without_slice_dir_still_renders_machine_zone(tmp_path: Path, monkeypatch) -> None:
    """无 active-context/ 目录: 默认视图仍从机器区现算 (含 Done), --check 只提示跳过结构校验。"""
    import task_yaml

    root = tmp_path
    mb = root / "memory-bank"
    for sub in ("plans", "tasks", "issues"):
        (mb / sub).mkdir(parents=True)
    assert not (mb / "active-context").exists()
    task_yaml.write(
        mb / "tasks" / "26-12-02-no-slice-dir.yaml",
        task_yaml.new_document(
            "no-slice-dir",
            status="Done",
            steps=[{
                "id": "verify",
                "state": "done",
                "evidence": "ok",
                "updated": "2026-12-02 02:00"
            }],
            events=[{
                "time": "2026-12-02 02:00",
                "command": "kb.step",
                "step": "verify",
                "from": "open",
                "to": "done"
            }],
            moment=datetime(2026, 12, 2, 2, 0),
        ),
    )

    rc, out = _run_kb_script(monkeypatch, "gen_active_recent", ["--root", str(root), "--mb-dir", str(mb)])
    assert rc == 0 and "no-slice-dir.yaml" in out and "Done" in out, f"机器区必须照常入流: {out}"
    assert "共1条" in out, f"task 事件 + 当前状态收拢成一行: {out}"
    rc, out = _run_kb_script(monkeypatch, "gen_active_recent", ["--root", str(root), "--mb-dir", str(mb), "--check"])
    assert rc == 0 and "结构校验跳过" in out, f"--check 必须 rc=0 且给提示: {out}"


def test_context_caps_hard_and_debt_split() -> None:
    """`scripts/check_context_caps.py` 的分档: AGENTS.md 只在 `HARD_CAPS`, **不进**任何债务组。

    钉住它的理由: 债务制的牙齿全在"债务必然可见", 而 AGENTS.md 是**唯一**不许挂账的文件 ——
    一旦有人把它挪进 `SKILL_CAPS` / `READ_BUDGET_CAPS`, 它超限就只剩一行提示, 尾部静默截断
    会重新变成"写了但没人看见"。
    """
    import importlib.util

    path = ROOT / "scripts" / "check_context_caps.py"
    spec = importlib.util.spec_from_file_location("check_context_caps", path)
    assert spec and spec.loader, "缺少 scripts/check_context_caps.py"
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    assert set(module.HARD_CAPS) == {"AGENTS.md"}, f"硬规定组应是 AGENTS.md 一份: {set(module.HARD_CAPS)}"
    assert module.HARD_CAPS["AGENTS.md"] == 8000, "AGENTS.md 的 8000 是 IDE 注入常量, 不是可调预算"
    assert "AGENTS.md" not in module.SKILL_CAPS and "AGENTS.md" not in module.READ_BUDGET_CAPS, (
        "AGENTS.md 不得出现在债务组 —— 它没有挂账通道"
    )


def test_skill_caps_values_are_locked() -> None:
    """`SKILL_CAPS` 的 15 条键值**逐条钉死** —— cap 值被调大时全库机检恒绿, 没有第二道守卫。

    为什么值得单独钉 (计划 26-11-28-2037 R5「瘦后 cap 只紧不松」): cap 是上限, 调大从不报错
    (`doc.caps` 只判超限方向), 上面的分档/接线测试盯的是结构不是数值 —— 随手把 11,500 改回
    15,000, test.full 依旧全绿, 瘦身成果静默回吐。本用例把期望值写死: 后续批次每下调一条
    cap 必须**随批更新本用例期望值** ("改动必过守卫", 与 cap 表守卫同款意图)。
    红验: 临时改错任一条期望值, 本用例即红。
    """
    import importlib.util

    path = ROOT / "scripts" / "check_context_caps.py"
    spec = importlib.util.spec_from_file_location("check_context_caps_values", path)
    assert spec and spec.loader, "缺少 scripts/check_context_caps.py"
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    expected = {
        ".agents/skills/agent-docs/SKILL.md": 2900,
        ".agents/skills/code-review/SKILL.md": 8100,
        ".agents/skills/commands/SKILL.md": 3000,
        ".agents/skills/create-issue/SKILL.md": 5500,
        ".agents/skills/deps-upgrade/SKILL.md": 3200,
        ".agents/skills/docs-sync-audit/SKILL.md": 13600,
        ".agents/skills/gitmoji/SKILL.md": 2300,
        ".agents/skills/memory-bank/SKILL.md": 10800,
        ".agents/skills/module-design-diagnosis/SKILL.md": 3700,
        ".agents/skills/mutation-testing/SKILL.md": 13500,
        ".agents/skills/pytest-coverage/SKILL.md": 1300,
        ".agents/skills/release/SKILL.md": 3000,
        ".agents/skills/scope-guard/SKILL.md": 1450,
        ".agents/skills/test-gap-audit/SKILL.md": 13900,
        ".agents/skills/ui-design/SKILL.md": 3000,
    }
    assert module.SKILL_CAPS == expected, (
        "SKILL_CAPS 与锁定值漂移 (计划 R5: 瘦后 cap 只紧不松; 下调 cap 须随批更新本用例):\n"
        f"  期望: {expected}\n  实际: {module.SKILL_CAPS}"
    )


def _skill_frontmatter(text: str) -> tuple[dict[str, str] | None, list[str]]:
    """极简行级 YAML frontmatter 解析 (顶层 `key: value`; 支持 `>`/`|` 块标量及 CRLF), 不引第三方依赖。

    返回 (键值字典 | None, 解析错误列表); 缺 `---` 包裹时字典为 None。
    非缩进且不匹配 `key: value` 的顶层行记解析错误, 不静默跳过。
    """
    m = re.match(r"^---\r?\n(.*?)\r?\n---[ \t]*(?:\r?\n|$)", text, re.S)
    if not m:
        return None, []
    lines = m.group(1).splitlines()
    keys: dict[str, str] = {}
    errs: list[str] = []
    i = 0
    while i < len(lines):
        line = lines[i]
        kv = re.match(r"^([A-Za-z0-9_-]+):\s*(.*)$", line)
        if not kv:
            if line.strip() and not line.startswith((" ", "\t")):
                errs.append(f"非法顶层行: {line!r}")
            i += 1
            continue
        key, value = kv.group(1), kv.group(2).strip()
        i += 1
        if value in (">", "|", ">-", "|-", ">+", "|+"):
            body: list[str] = []
            while i < len(lines) and (lines[i].startswith((" ", "\t")) or not lines[i].strip()):
                body.append(lines[i].strip())
                i += 1
            keys[key] = " ".join(x for x in body if x)
        else:
            keys[key] = value
    return keys, errs


def test_skill_frontmatter_is_valid(tmp_path: Path) -> None:
    """`.agents/skills/*/SKILL.md` 的 frontmatter 目录级守卫 (2026-12-15, 评审 F12)。

    守什么: skill 靠 frontmatter 被索引/触发, 写坏或缺字段不会让任何现有测试判红
    (check_doc_links 只守相对链接)。规则: 起止 `---` 齐、`name` 与目录同名、`description` 非空、
    `user-invocable` 若出现须为 `true`/`false` 字面量、顶层行必须是 `key: value` 或缩进续行。
    块标量(`>`/`|`) 取缩进续行, 无续行内容判空。
    红验: tmp 造 7 种坏样例逐一判坏并按预期报错关键词断言 + 7 种正例(含六种块标量 `>`/`|`/`>-`/`|-`/`>+`/`|+` 与 CRLF)放行。
    """
    def check(skill_dir: Path) -> list[str]:
        path = skill_dir / "SKILL.md"
        fm, parse_errs = _skill_frontmatter(path.read_text(encoding="utf-8"))
        if fm is None:
            return [f"{path}: 缺 --- 包裹的 YAML frontmatter"]
        errs: list[str] = [f"{path}: {e}" for e in parse_errs]
        name = fm.get("name", "").strip("'\"")
        if name != skill_dir.name:
            errs.append(f"{path}: name={name!r} 与目录 {skill_dir.name!r} 不同名")
        if not fm.get("description", "").strip("'\"").strip():
            errs.append(f"{path}: description 为空")
        ui = fm.get("user-invocable")
        if ui is not None and ui not in ("true", "false"):
            errs.append(f"{path}: user-invocable={ui!r} 非布尔字面量")
        return errs

    skills = sorted((ROOT / ".agents" / "skills").glob("*/SKILL.md"))
    assert skills, "未找到任何 .agents/skills/*/SKILL.md"
    bad = [e for p in skills for e in check(p.parent)]
    assert not bad, "skill frontmatter 违规:\n  " + "\n  ".join(bad)

    fixtures = {
        "no-close": ("---\nname: no-close\ndescription: d\n", "缺 --- 包裹"),
        "name-mismatch": ("---\nname: other\ndescription: d\n---\n", "不同名"),
        "empty-desc": ("---\nname: empty-desc\ndescription: ''\n---\n", "description 为空"),
        "bad-bool": ("---\nname: bad-bool\ndescription: d\nuser-invocable: yes\n---\n", "非布尔字面量"),
        "block-empty": ("---\nname: block-empty\ndescription: >\nuser-invocable: true\n---\n", "description 为空"),
        "bad-top-line": ("---\nname: bad-top-line\ndescription: d\n裸文本行\n---\n", "非法顶层行"),
        "crlf-bad-bool": ("---\r\nname: crlf-bad-bool\r\ndescription: d\r\nuser-invocable: yes\r\n---\r\n", "非布尔字面量"),
    }
    for label, (content, keyword) in fixtures.items():
        d = tmp_path / label
        d.mkdir()
        (d / "SKILL.md").write_text(content, encoding="utf-8")
        errs = check(d)
        assert any(keyword in e for e in errs), f"坏样例 {label} 应报含 {keyword!r} 的错误, 实际: {errs}"

    oks = {
        "block-ok": "---\nname: block-ok\ndescription: >\n  第一行说明\n  第二行说明\n---\n",
        "pipe-ok": "---\nname: pipe-ok\ndescription: |\n  第一行说明\n  第二行说明\n---\n",
        "fold-strip-ok": "---\nname: fold-strip-ok\ndescription: >-\n  单行说明\n---\n",
        "pipe-strip-ok": "---\nname: pipe-strip-ok\ndescription: |-\n  第一行说明\n---\n",
        "fold-keep-ok": "---\nname: fold-keep-ok\ndescription: >+\n  单行说明\n---\n",
        "pipe-keep-ok": "---\nname: pipe-keep-ok\ndescription: |+\n  第一行说明\n---\n",
        "crlf-ok": "---\r\nname: crlf-ok\r\ndescription: 说明\r\nuser-invocable: true\r\n---\r\n",
    }
    for label, content in oks.items():
        d = tmp_path / label
        d.mkdir()
        (d / "SKILL.md").write_text(content, encoding="utf-8")
        errs = check(d)
        assert not errs, f"正例 {label} 应放行, 实际: {errs}"


def test_context_caps_files_mode_wiring(monkeypatch) -> None:
    """`check_context_caps.py --files`(方案 D): 传入非帽点文件 → 各组落空仍能打印, rc 0。

    空组必须被剪掉而不是 `max()` 崩 —— 收窄后「传入文件没有任何帽点」是常态
    (改的是普通 KB 文档时, 三条 caps run 里命中的那条就属此形)。
    硬规定语义不变断言: AGENTS.md 不在改动集 → 硬规定组整组不出现。
    """
    import importlib.util
    from contextlib import redirect_stdout

    import io

    spec = importlib.util.spec_from_file_location(
        "check_context_caps_files", ROOT / "scripts" / "check_context_caps.py"
    )
    assert spec and spec.loader, "缺少 scripts/check_context_caps.py"
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setattr(sys, "argv", ["check_context_caps.py", "--files", "memory-bank/not-a-cap-point.md"])
    buf = io.StringIO()
    with redirect_stdout(buf):
        rc = module.main()
    out = buf.getvalue()
    assert rc == 0, out
    assert "硬规定" not in out, "AGENTS.md 不在改动集时硬规定组必须整组跳过"
    assert "无阻塞项" in out


def _caps_silent_fixture(monkeypatch, tmp_path: Path, *, debt: bool, warn: bool, stop: bool):
    """在 tmp 目录搭一套完全受控的 caps 数据 —— 不碰真实 cap 文件、不起子进程。

    四类行各有确定来源: PASS 来自硬规定组(AGENTS.md)与债务组(fake/skill.md);
    WARN 来自硬规定组「文件不存在」与 kb 软提示; 债务来自 kb 单点(故意用计划 §02 那条
    真实行动项路径 memory-bank/testing/guards.md —— 它是静默陷阱, 藏掉即本末倒置);
    STOP 来自硬规定组超限且改动命中。返回的 run() 直接调 main() 并收 stdout。
    """
    import importlib.util
    from contextlib import redirect_stdout
    from io import StringIO

    spec = importlib.util.spec_from_file_location(
        "check_context_caps_silent", ROOT / "scripts" / "check_context_caps.py"
    )
    assert spec and spec.loader, "缺少 scripts/check_context_caps.py"
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    monkeypatch.setattr(module, "REPO_ROOT", tmp_path)
    hard = {"AGENTS.md": 10}
    if stop:
        hard["stop.md"] = 5
    if warn:
        hard["ghost.md"] = 10  # 故意不落盘 -> WARN
    monkeypatch.setattr(module, "HARD_CAPS", hard)
    monkeypatch.setattr(module, "SKILL_CAPS", {"fake/skill.md": 10})
    monkeypatch.setattr(module, "READ_BUDGET_CAPS", {})
    for rel, size in (("AGENTS.md", 5), ("fake/skill.md", 5)) + ((("stop.md", 9), ) if stop else ()):
        p = tmp_path / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text("x" * size, encoding="utf-8")
    monkeypatch.setattr(module, "changed_files", lambda: {"stop.md"} if stop else set())

    kb_rows = [("memory-bank/testing/guards.md", "超 cap 9000/8000")] if debt else []
    kb_hard = "check_kb_structure 硬规则被绕过" if stop else ""
    kb_soft = "check_kb_structure 结构提示" if warn else ""
    monkeypatch.setattr(module, "kb_cap_rows", lambda scope=None: (kb_rows, kb_hard, kb_soft))

    def run(*argv: str):
        monkeypatch.setattr(sys, "argv", ["check_context_caps.py", *argv])
        buf = StringIO()
        with redirect_stdout(buf):
            rc = module.main()
        return rc, buf.getvalue()

    return run


def test_context_caps_default_hides_pass_keeps_debt_and_warn(monkeypatch, tmp_path: Path) -> None:
    """默认模式(成功静默): PASS 行不打印, 债务/WARN/汇总行与分组标题一条不丢。

    计划 §04 第 2 步的验收核心: `[债务] memory-bank/testing/guards.md` 是全库唯一
    要人立即行动的行, 静默只收过程信息, 不能把它一起藏了。债务不拦提交 → rc=0 不变。
    """
    run = _caps_silent_fixture(monkeypatch, tmp_path, debt=True, warn=True, stop=False)
    rc, out = run()
    assert rc == 0, out
    assert "[PASS" not in out, f"默认必须静默 PASS 行: {out}"
    assert "[债务] memory-bank/testing/guards.md" in out, f"债务行动项不得被静默: {out}"
    assert "[WARN]" in out, f"WARN 行动项不得被静默: {out}"
    assert "cap 债务 1 项" in out, f"债务汇总行必须在: {out}"
    assert "无阻塞项" not in out, f"有债务时不该报无阻塞项: {out}"
    assert "上下文上限检查:" in out and "硬规定" in out, f"分组标题照旧打印: {out}"


def test_context_caps_default_keeps_stop_and_summary(monkeypatch, tmp_path: Path) -> None:
    """默认模式遇 STOP 仍全文打印超限行 + 汇总, rc=1 —— 失败路径不进静默通道。"""
    run = _caps_silent_fixture(monkeypatch, tmp_path, debt=True, warn=True, stop=True)
    rc, out = run()
    assert rc == 1, out
    assert "[PASS" not in out, f"成功静默对 STOP 组无效: {out}"
    assert "[STOP]" in out, f"STOP 行不得被静默: {out}"
    assert "[WARN]" in out and "[债务]" in out, f"STOP 时其余行动项也照旧打印: {out}"
    assert "项超限且本次改动命中" in out, f"STOP 汇总行必须在: {out}"


def test_context_caps_show_pass_restores_detail(monkeypatch, tmp_path: Path) -> None:
    """显式 `--show-pass` 恢复完整 PASS 明细 —— 隐藏可按需取回, 不是删除。"""
    run = _caps_silent_fixture(monkeypatch, tmp_path, debt=True, warn=False, stop=False)
    rc_default, out_default = run()
    rc_detail, out_detail = run("--show-pass")
    assert rc_default == 0 and rc_detail == 0
    assert "[PASS]" not in out_default, out_default
    assert "[PASS]" in out_detail, f"--show-pass 必须恢复 PASS 行: {out_detail}"
    assert "[债务] memory-bank/testing/guards.md" in out_detail, "明细模式也不许丢行动项"


def test_context_caps_strict_rc_and_clean_mode(monkeypatch, tmp_path: Path) -> None:
    """`--strict` 语义不变: 有债务 rc=1、无债务 rc=0; 默认模式有债务仍 rc=0。"""
    run_debt = _caps_silent_fixture(monkeypatch, tmp_path, debt=True, warn=False, stop=False)
    assert run_debt()[0] == 0, "默认模式债务不拦提交"
    assert run_debt("--strict")[0] == 1, "--strict 有债务 rc=1"

    run_clean = _caps_silent_fixture(monkeypatch, tmp_path / "clean", debt=False, warn=False, stop=False)
    rc, out = run_clean("--strict")
    assert rc == 0, out
    assert "无阻塞项" in out, out


def test_context_caps_quiet_is_noop(monkeypatch, tmp_path: Path) -> None:
    """`--quiet` 保留为兼容别名(空操作); 与显式明细同用时, 明细参数优先。"""
    run = _caps_silent_fixture(monkeypatch, tmp_path, debt=True, warn=False, stop=False)
    rc_quiet, out_quiet = run("--quiet")
    assert rc_quiet == 0, out_quiet
    assert "[PASS]" not in out_quiet and "[债务] memory-bank/testing/guards.md" in out_quiet
    _, out_both = run("--show-pass", "--quiet")
    assert "[PASS]" in out_both, f"显式明细优先于兼容空操作: {out_both}"


def test_check_caps_only_scopes_kb_walk(tmp_path: Path) -> None:
    """`check_caps(only=)` 收窄读取面(方案 D): 集内超限报债务, 集外超限不读不报; 缺省 None 行为不变。

    收窄必须**只动面、不动严重度**: 分级单点(`HARD_CAP_ROLES`)与此参数正交 —— 集内文件照旧
    按角色分级, 集外文件连 `char_count` 都不跑(这正是收窄的收益所在)。
    """
    checker = _kb_checker()
    root, mb = tmp_path, tmp_path / "memory-bank"
    (mb / "evergreen").mkdir(parents=True)
    (mb / "evergreen" / "_about.md").write_text("# t\n> 摘要: x\n> 触发: y\n", encoding="utf-8")
    for name in ("big-a.md", "big-b.md"):
        (mb / "evergreen" / name).write_text("# 大\n> 摘要: x\n> 触发: y\n" + "x" * 30_000, encoding="utf-8")

    problems_full, warns_full = checker.check_caps(root, mb)
    debts_full, _ = checker.split_warns(warns_full)
    assert len(debts_full) == 2, debts_full

    problems, warns = checker.check_caps(root, mb, only={"memory-bank/evergreen/big-a.md"})
    debts, _ = checker.split_warns(warns)
    assert not problems
    assert len(debts) == 1 and "big-a.md" in debts[0], debts


def test_memory_bank_instructions_match_current_structure() -> None:
    """`applyTo: memory-bank/**` 的规则载体必须与**当前结构**一致。

    为什么值得单独钉: 它只在**编辑 `memory-bank/` 时**注入 —— 不重写的话, 重构后的新结构
    在改库那一刻**根本不在上下文里**, 于是又会按旧结构去写。2026-09-22 重写前的旧版
    还在教「read ALL memory bank files at the start of every task」—— 那正是本库膨胀到 50 万字符的原因。

    2026-09-23 瘦身: 4,213 → 2,486 字符(106 → 55 行)。
    2026-11-08 重构 W4: 随 D13 检索纪律换轨收缩为**路由桩**(~35 行) —— 口径唯二单点 =
    根 AGENTS.md + memory-bank/README.md, 本文件只留检索纪律三步 + 目录一览 + 机检两行;
    针列表同步换掉 `先索引`(→ `kb.active` 三步) / `CAP_POLICY` / `activeContext.md` / `gen_active_recent.py`,
    并加**负钉**: 旧口径「先索引」与旧目录名 `activeContext` 不得回潮。
    WARN: 仍是**自动注入的规则载体**, 不是纯指针 —— 检索纪律这条最贵的失败模式必须在手边。
    """
    path = ROOT / ".github" / "instructions" / "memory-bank.instructions.md"
    assert path.is_file(), "缺少 memory-bank.instructions.md"
    text = path.read_text(encoding="utf-8")

    # 不能直接查 "read ALL memory bank files": 本文件**引用了这句当反例**并标注废弃,
    # 子串必然存在 —— 第一版守卫就是这么自己把自己判红的(与「os.path.normcase 写在
    # docstring 里当反例」是同一类坑)。改查旧版**祈使句的独有尾巴**。
    assert "this is not optional" not in text, ("旧版反模式的祈使句回潮了: 检索纪律已换轨为 kb.active → README → grep")
    assert "已废弃" in text, "引用旧反模式时必须同时标注它已废弃"
    for needle in (
        "applyTo: 'memory-bank/**'",  # 仍是规则载体(机制本身, 不能外迁)
        "kb.active",  # 检索纪律第一步(D13 换轨): 最贵的失败模式, 必须在手边
        "memory-bank/README.md",  # 口径单点之一(库内细路由)
        ".agents/skills/memory-bank/SKILL.md",  # 指向完整规程
        "pitfalls/_index.md",  # 全库唯一幸存生成索引
        "active-context/",  # 当前目录名(2026-11-08 更名)
    ):
        assert needle in text, f"memory-bank.instructions.md 缺少 `{needle}`"
    # 负钉: 旧检索口径与旧目录名不得回潮(2026-11-08 D13)。
    assert "先索引" not in text, "旧检索口径「先索引」回潮了 —— 换轨后应为 kb.active → README → grep 兜底"
    assert "activeContext" not in text, "旧目录名 activeContext 回潮了 —— 已更名 active-context/"


def test_skill_cap_table_matches_cap_policy() -> None:
    """SKILL.md 的 cap 表必须与 `_common.CAP_POLICY` 的**数值集合**一致 —— 手抄的表会静默漂移。

    2026-09-23 加这条的现场: 给 `CAP_POLICY` 加 `slice = 6,000` 时, SKILL.md 与
    `.github/instructions/memory-bank.instructions.md` 里**两张** cap 表都是手工同步的,
    而当时没有任何守卫盯数值 —— 改了源、忘了表, 全绿。瘦身后那张重复表已删, 剩这一张被钉住。

    WARN: 只比**数值多集合 + 行数**: 能判红「改了源没改表」与「少写一行」, **判不出**「两行数值互换角色」
    —— 后者只能靠人读表, 这里不假装守得住。
    """
    if str(SKILL_SCRIPTS) not in sys.path:
        sys.path.insert(0, str(SKILL_SCRIPTS))
    import _common

    text = SKILL.read_text(encoding="utf-8")
    nums = [int(n.replace(",", "")) for n in re.findall(r"^\|[^|\n]*\|\s*([\d,]+)\s*\|\s*$", text, re.MULTILINE)]

    assert nums, "SKILL.md 里找不到 cap 表 —— 改结构时把这张表弄丢了?"
    assert len(nums) == len(_common.CAP_POLICY
                           ), (f"SKILL.md cap 表 {len(nums)} 行 != `_common.CAP_POLICY` {len(_common.CAP_POLICY)} 条")
    assert sorted(nums) == sorted(
        _common.CAP_POLICY.values()
    ), (f"SKILL.md cap 表与 `_common.CAP_POLICY` 漂移:\n  表: {sorted(nums)}\n  源: {sorted(_common.CAP_POLICY.values())}")


def test_create_issue_type_table_matches_types() -> None:
    """create-issue SKILL.md 的类型表(slug+中文名)必须与 `_common.TYPES` 一致 —— 手抄表会静默漂移。

    2026-11-29 加这条的现场: 漂移清单条 7 —— 表在 create-issue/SKILL.md 手抄, 枚举单点在
    memory-bank skill `scripts/_common.py` 的 `TYPES`(SKILL.md 自己声明"增删类型只改那一处"),
    两间无任何机检, 任一侧单方改名后守卫恒绿。照 `test_skill_cap_table_matches_cap_policy` 先例
    解析文档表并比对源头(同一 `import _common` 形态)。

    WARN: 只守 **slug 集合 + 每项中英对应**(中文名钉死在本用例期望值里, 改名须随批更新);
    表的"什么时候用它"与"默认档位"两列文案漂移不守。
    """
    if str(SKILL_SCRIPTS) not in sys.path:
        sys.path.insert(0, str(SKILL_SCRIPTS))
    import _common

    skill_md = ROOT / ".agents" / "skills" / "create-issue" / "SKILL.md"
    text = skill_md.read_text(encoding="utf-8")
    # 只取「## 类型(」到下一个「## 」小节, 别的表格同构行不进解析面
    section = text.split("## 类型(", 1)[-1].split("\n## ", 1)[0]
    rows = re.findall(r"^\|\s*`([^`]+)`\s*\|\s*([^|]+?)\s*\|", section, re.MULTILINE)

    # 中文名与 slug 的对应唯一真值就在这张表里, 守卫只能把它钉死在期望值(与 cap 数值钉法同款)
    expected = {
        "bug": "缺陷",
        "perf": "性能",
        "docs": "文档",
        "test": "测试",
        "refactor": "技术债",
        "feat": "功能",
        "chore": "杂项",
        "question": "待拍板",
    }

    assert rows, "create-issue SKILL.md 里找不到类型表 —— 改结构时把这张表弄丢了?"
    slugs = [slug for slug, _ in rows]
    assert len(slugs) == len(set(slugs)), f"create-issue 类型表 slug 重复: {slugs}"
    assert len(rows) == len(_common.TYPES
                           ), (f"create-issue 类型表 {len(rows)} 行 != `_common.TYPES` {len(_common.TYPES)} 条")
    only_table, only_src = set(slugs) - set(_common.TYPES), set(_common.TYPES) - set(slugs)
    assert not only_table and not only_src, (
        f"create-issue 类型表与 `_common.TYPES` 漂移:\n  仅表: {sorted(only_table)}\n  仅源: {sorted(only_src)}"
    )
    assert dict(rows) == expected, (f"create-issue 类型表中英对应漂移(改名须随批更新本用例期望):\n  表: {dict(rows)}\n  期望: {expected}")


def test_doc_links_are_not_broken() -> None:
    """全库**相对链接存在性** —— 改名 / 搬家后的坏链不会让任何测试失败, 只能机检。

    知识库目录化重构一次新增/改写了 400+ 处相对链接; 这条守卫把"改文件名后必须查全仓引用"
    从人工扫变成可自动跑的判据(实测首跑就抓出 73 处坏链, 全是搬家导致的相对深度错位)。
    检查器在 memory-bank skill 的 `scripts/check_doc_links.py`(2026-10-06 从根 `scripts/` 迁入,
    随 skill 移植), **进程内 import**(本项目测试禁止起子进程)。存在性口径见下条。
    """
    broken = _doc_links_module().scan_all(ROOT)
    assert not broken, "相对链接坏链:\n" + "\n".join(f"  {p}:{n} → {t}" for p, n, t in broken)


def test_doc_links_rejects_windows_normalized_targets(tmp_path: Path) -> None:
    """存在性必须按 **Linux / CI 口径**判 —— 不许被 Windows 的路径归一化骗成恒绿。

    2026-10-11 的真实 CI 红(本机三道防线全绿): 目标 `...` 在 Windows 上 `(kb / "...").exists()`
    返回 `True` —— Win32 把结尾的点剥掉, 路径塌成父目录 `kb/`, 而 `os.listdir` 里根本没有该条目;
    同族还有大小写不敏感(`kb/Cap.md` 命中 `kb/cap.md`)。于是坏链连过 doc.links 闸门 /
    test.quick 闸门 / 手工 test.full, 只在 ubuntu job 红。
    红验: 把 `link_exists` 退回 `(base / rel).exists()` ⇒ 本用例在本机立刻红。
    """
    mb = tmp_path / "memory-bank"
    (mb / "kb").mkdir(parents=True)
    (mb / "kb" / "cap.md").write_text("# cap\n", encoding="utf-8")
    (mb / "doc.md").write_text(
        "- 真链接 [a](kb/cap.md)\n"
        "- 父目录导航 [b](..)\n"
        "- 锚点 [c](kb/cap.md#sec)\n"
        "- 省略号占位 [d](kb/...)\n"
        "- 结尾点 [e](kb/x.)\n"
        "- 大小写不符 [f](kb/Cap.md)\n"
        "- 引述 `[g](kb/...)` 不算链接\n",
        encoding="utf-8",
    )

    broken = _doc_links_module().scan_all(tmp_path)
    assert [(n, t) for _, n, t in broken] == [(4, "kb/..."), (5, "kb/x."), (6, "kb/Cap.md")], broken


def test_doc_links_scan_covers_agents_skills(tmp_path: Path) -> None:
    """`.agents/skills/` 与 `.agents/ui-skills/` 必须在**默认扫描面**内 —— skill 文件的相对链接改名 / 删件后机检不再恒绿。

    条 10(2026-11-29): SCAN_DIRS 此前只扫 `memory-bank/` 与 `.github/`, skill 语料里的坏链
    无人守; 扩围后默认面 = `memory-bank/` · `.github/` · `.agents/skills/` ·
    `.agents/ui-skills/`(ui-skills 根为 2026-12-15 计划 26-12-15-1432 D7 加入)。
    红验: 把 SCAN_DIRS 里的 ".agents/skills" 或 ".agents/ui-skills" 摘掉 ⇒ 本用例立刻红。
    """
    skill = tmp_path / ".agents" / "skills" / "demo-skill"
    skill.mkdir(parents=True)
    (skill / "SKILL.md").write_text("- 坏链 [x](../no-such-file.md)\n", encoding="utf-8")
    ui_skill = tmp_path / ".agents" / "ui-skills" / "demo-ui"
    ui_skill.mkdir(parents=True)
    (ui_skill / "SKILL.md").write_text("- 坏链 [y](../no-such-ui-file.md)\n", encoding="utf-8")

    broken = _doc_links_module().scan_all(tmp_path)
    assert [(n, t) for _, n, t in broken] == [
        (1, "../no-such-file.md"),
        (1, "../no-such-ui-file.md"),
    ], broken


def test_doc_links_freezes_transplanted_skill_subtrees(tmp_path: Path) -> None:
    """第三方移植语料子树**冻结排除** —— 上游相对链接指向上游包内文件, 不改写第三方内容、死链不修。

    条 10(2026-11-29): `FROZEN_SKILL_SUBTREES` 单点钉住三个子树前缀(与「历史留档例外」同一哲学);
    2026-12-15 计划 26-12-15-1432 D14: 前缀改为 `.agents` 之后的分量并带根名(skills / ui-skills),
    `_skill_subtree()` 不再校验 `skills`。排除面之外的新 skill 照常入扫 —— 排除只兜第三方语料,
    不是给首方 skill 开豁免口子。
    红验: 从 FROZEN_SKILL_SUBTREES 摘掉任一前缀 ⇒ 本用例立刻红(该子树重新入扫, 上游死链暴露)。
    """
    m = _doc_links_module()
    assert set(m.FROZEN_SKILL_SUBTREES) == {
        ("ui-skills", "autoclaw-design-capability", "审美相关skill"),
        ("skills", "skill-creator"),
        ("ui-skills", "delivery-artifact", "references", "huashu-design"),
    }, m.FROZEN_SKILL_SUBTREES

    third_party = tmp_path / ".agents" / "skills" / "skill-creator" / "SKILL.md"
    third_party.parent.mkdir(parents=True)
    third_party.write_text("- 上游包内文件 [x](FORMS.md)\n", encoding="utf-8")
    assert m.is_frozen(third_party), "skill-creator/ 整目录应冻结排除"
    ui_frozen = tmp_path / ".agents" / "ui-skills" / "autoclaw-design-capability" / "审美相关skill" / "SKILL.md"
    ui_frozen.parent.mkdir(parents=True)
    ui_frozen.write_text("- 上游包内文件 [x](FORMS.md)\n", encoding="utf-8")
    assert m.is_frozen(ui_frozen), "ui-skills/autoclaw-design-capability/审美相关skill/ 应冻结排除"
    assert m.scan_all(tmp_path) == [], "冻结子树不入扫描 —— 上游死链不报"

    first_party = tmp_path / ".agents" / "skills" / "fresh-skill" / "SKILL.md"
    first_party.parent.mkdir(parents=True)
    first_party.write_text("- 坏链 [x](NOPE.md)\n", encoding="utf-8")
    assert not m.is_frozen(first_party), "排除面外的新 skill 不冻结"
    ui_first_party = tmp_path / ".agents" / "ui-skills" / "theme-factory" / "SKILL.md"
    ui_first_party.parent.mkdir(parents=True)
    ui_first_party.write_text("- 坏链 [y](NOPE-UI.md)\n", encoding="utf-8")
    assert not m.is_frozen(ui_first_party), "ui-skills 下首方技能不冻结"
    assert [(n, t) for _, n, t in m.scan_all(tmp_path)] == [(1, "NOPE.md"), (1, "NOPE-UI.md")], "排除面外照常入扫"


def test_doc_links_deleted_baseline_slice_is_known_dead(tmp_path: Path) -> None:
    """指向已裁 baselines 旧切片的坏链按「已知死亡」跳过 (计划 26-12-11-1024 D8)。

    裁剪(顶层只留最新 N + attachments 全清)后, 活体文档里指向被删切片的历史相对链接
    目标已不存在 —— 冻结正文不改写(Q6), baselines 面整体按已知死亡跳过, 同 pitfalls /
    历史留档哲学。切片是不可变快照且会自动裁剪, 面内不存在目标的链接一律按已裁处理
    (无法也不必区分「被裁」「名字写错」); 面外坏链照常判红 —— 豁免只到 baselines 面。
    红验: 摘掉 check_doc_links.scan_file 里 baselines 的 skip 分支 ⇒ 本用例立刻红。
    """
    mb = tmp_path / "memory-bank"
    keeper = mb / "testing" / "baselines" / "26-12-11-0718-live.md"
    keeper.parent.mkdir(parents=True)
    keeper.write_text("# live\n", encoding="utf-8")
    doc = mb / "testing" / "ledger.md"
    doc.write_text(
        "- 已裁切片 [gone](testing/baselines/26-10-31-0518-old.md)\n"
        "- 面内写错名 [bad](testing/baselines/26-12-11-0718-nope.md)\n"
        "- 面外坏链 [out](NOPE.md)\n",
        encoding="utf-8",
    )

    broken = _doc_links_module().scan_all(tmp_path)
    assert [(n, t) for _, n, t in broken] == [(3, "NOPE.md")], broken


def test_doc_links_all_mode_collects_docs_once(tmp_path: Path) -> None:
    """`--all` 下 docs/ 只收一遍 —— `EXTRA_DIRS` 与 all_dirs 分支的两路收集不得叠加。

    条 6(2026-11-29 issue 26-11-29-2032): `collect_files` 先前在 all_dirs 分支里
    `dirs = SCAN_DIRS + EXTRA_DIRS("docs",)` 已收过 docs/, 末尾又补了一路
    `(root / "docs").rglob("*.md")` —— 同一文档的坏链成对输出(实测
    docs/hr-online-verify-docs.md 31 条 x2 = 62)。修复只留一路: 默认面仍是
    memory-bank/ · .github/ · .agents/skills/, `--all` 额外覆盖 docs/ 与根级 md。
    红验: 把重复的那路 rglob 加回 ⇒ 本用例立刻红(坏链数量翻倍)。
    """
    m = _doc_links_module()
    docs = tmp_path / "docs"
    docs.mkdir()
    (docs / "guide.md").write_text("- 坏链 [x](NOPE.md)\n", encoding="utf-8")
    (tmp_path / "README.md").write_text("- 根级坏链 [x](GONE.md)\n", encoding="utf-8")
    mb = tmp_path / "memory-bank"
    mb.mkdir()
    (mb / "kb.md").write_text("# ok\n", encoding="utf-8")

    default_files = [p.relative_to(tmp_path).as_posix() for p in m.collect_files(tmp_path)]
    assert default_files == ["memory-bank/kb.md"], f"默认面不该含 docs/ 与根级 md: {default_files}"

    all_files = [p.relative_to(tmp_path).as_posix() for p in m.collect_files(tmp_path, all_dirs=True)]
    assert all_files.count("docs/guide.md") == 1, f"docs/ 被收了多次: {all_files}"
    assert all_files.count("README.md") == 1, f"根级 md 被收了多次: {all_files}"

    broken = [(p.replace("\\", "/"), n, t) for p, n, t in m.scan_all(tmp_path, all_dirs=True)]
    assert broken == [
        ("docs/guide.md", 1, "NOPE.md"),
        ("README.md", 1, "GONE.md"),
    ], f"--all 下坏链不成对: {broken}"
    assert m.scan_all(tmp_path) == [], "默认面不扫 docs/ 与根级 md"


def test_timekit_now_is_utc_plus_8_naive() -> None:
    from datetime import datetime, timedelta, timezone

    timekit = _timekit()
    before = (datetime.now(timezone.utc) + timedelta(hours=8)).replace(tzinfo=None)
    got = timekit.now()
    after = (datetime.now(timezone.utc) + timedelta(hours=8)).replace(tzinfo=None)

    assert got.tzinfo is None, "取时必须是 naive 墙钟 (与全库 naive 解析一致, 不混 aware)"
    assert before <= got <= after, f"取时不是 UTC+8 墙钟: {got} (期望 {before} ~ {after})"


def test_timekit_guards_catch_three_layers(tmp_path: Path) -> None:
    """三种种子经 `--mb-dir` 指向的 tmp 夹具, 三层 (文件名 / 元数据 / 正文) 全部逮住。"""
    timekit = _timekit()
    mb = tmp_path / "memory-bank"
    (mb / "tasks").mkdir(parents=True)
    (mb / "active-context").mkdir(parents=True)

    (mb / "tasks" / "99-01-01-0000-future-slug.md").write_text("# t\n> 摘要: x\n> 触发: y\n", encoding="utf-8")
    (mb / "active-context" /
     "26-01-01-0000-bad.md").write_text("# t\n> 摘要: x\n> 最后活动: 2026-01-01 00:0x\n", encoding="utf-8")
    (mb / "tasks" / "26-01-01-0000-slash.md").write_text("# t\n> 摘要: x\n> 触发: y\n正文 2026/01/01\n", encoding="utf-8")

    joined = "\n".join(timekit.collect_violations(tmp_path, mb))

    assert "文件名时间戳在未来" in joined, joined
    assert "最后活动" in joined, joined
    assert "斜杠日期" in joined, joined


def test_timekit_flags_date_only_filename(tmp_path: Path) -> None:
    """date-only 旧名必须显式判红 —— 不再「不匹配 HHMM 前缀就放行」, 否则 490 件迁移会静默回潮。"""
    timekit = _timekit()
    mb = tmp_path / "memory-bank"
    (mb / "tasks").mkdir(parents=True)
    (mb / "active-context").mkdir(parents=True)
    (mb / "tasks" / "26-10-05-old.md").write_text("# t\n> 摘要: x\n> 触发: y\n", encoding="utf-8")
    (mb / "active-context" / "26-10-05-old.md").write_text("# t\n> 摘要: x\n> 最后活动: 2026-10-05 10:05\n", encoding="utf-8")

    joined = "\n".join(timekit.collect_violations(tmp_path, mb))
    assert joined.count("现为 date-only") == 2, joined

    # 反向: 合法 HHMM 与无日期前缀的件都不误报
    (mb / "tasks" / "26-10-05-0416-ok.md").write_text("# t\n> 摘要: x\n> 触发: y\n", encoding="utf-8")
    (mb / "tasks" / "notes.md").write_text("# t\n> 摘要: x\n> 触发: y\n", encoding="utf-8")
    for p in (mb / "tasks" / "26-10-05-old.md", mb / "active-context" / "26-10-05-old.md"):
        p.rename(p.with_name("tmp"))
    joined2 = "\n".join(timekit.collect_violations(tmp_path, mb))
    assert "date-only" not in joined2, joined2


def test_timekit_flags_illegal_hhmm_value(tmp_path: Path) -> None:
    """HHMM 精度提升后, 4 位时分本身必须过 parse_stamp, 不是「形状对就放行」。"""
    timekit = _timekit()
    mb = tmp_path / "memory-bank"
    (mb / "tasks").mkdir(parents=True)
    (mb / "active-context").mkdir(parents=True)
    for rel in (
        "tasks/26-10-05-9999-x.md",
        "tasks/26-99-99-0416-x.md",
        "active-context/26-10-05-9999-x.md",
    ):
        (mb / rel).write_text("# t\n> 摘要: x\n> 触发: y\n", encoding="utf-8")
    (mb / "tasks" / "26-10-05-0416-ok.md").write_text("# t\n> 摘要: x\n> 触发: y\n", encoding="utf-8")
    joined = "\n".join(timekit.collect_violations(tmp_path, mb))
    assert joined.count("文件名时间戳不是合法时间") == 3, joined


def test_timekit_full_scan_descends_into_pitfalls_attachments(tmp_path: Path) -> None:
    """全量 rglob 递归覆盖 pitfalls/<类>/attachments/, 但下划线目录剪枝。"""
    timekit = _timekit()
    mb = tmp_path / "memory-bank"
    att = mb / "pitfalls" / "kb" / "attachments"
    draft = mb / "pitfalls" / "kb" / "_draft"
    att.mkdir(parents=True)
    draft.mkdir(parents=True)
    (att / "26-10-05-old.md").write_text("# t\n> 摘要: x\n> 触发: y\n", encoding="utf-8")
    (draft / "26-10-05-old.md").write_text("# t\n> 摘要: x\n> 触发: y\n", encoding="utf-8")

    joined = "\n".join(timekit.collect_violations(tmp_path, mb))
    assert "attachments/26-10-05-old.md" in joined and "现为 date-only" in joined, joined
    assert "_draft/26-10-05-old.md" not in joined, joined


def test_cap_task_freeze_boundary_by_minute() -> None:
    """cap 冻结边界按完整时间戳: 11-04-2359 豁免, 11-05-0000 / 0001 参与 cap。"""
    if str(SKILL_SCRIPTS) not in sys.path:
        sys.path.insert(0, str(SKILL_SCRIPTS))

    import check_kb_structure as checker

    assert checker._is_stock_task(Path("26-11-04-2359-x.md")) is True
    assert checker._is_stock_task(Path("26-11-05-0000-x.md")) is False
    assert checker._is_stock_task(Path("26-11-05-0001-x.md")) is False


def test_timekit_body_ignores_code_and_paths(tmp_path: Path) -> None:
    """正文层跳过围栏代码 / 行内代码与路径里的紧凑 8 位数字 —— 不误报 (2026-10-06 存量清洗口径)。"""
    timekit = _timekit()
    mb = tmp_path / "memory-bank"
    mb.mkdir()
    (mb / "doc.md").write_text(
        "# t\n> 摘要: x\n> 触发: y\n"
        "行内 `2026/01/01` 与围栏:\n"
        "```\n2026/01/02\n```\n"
        "路径 .cluster/audit-20260921/ 与备份 git-backup-20260922-2343 不是日期 token\n",
        encoding="utf-8",
    )

    problems = timekit.collect_violations(tmp_path, mb)

    assert not problems, f"代码上下文/路径标识符被误报: {problems}"


def test_timekit_check_is_green_on_current_kb() -> None:
    """存量 KB 零违规 (清洗完成后) —— 未来日期 / 坏体例都必须已清干净。"""
    problems = _timekit().collect_violations(ROOT, MB)

    assert not problems, "日期守卫违规 (取时走 `commands run kb.time`):\n" + "\n".join(problems)


def test_timekit_check_without_files_scans_full_kb(tmp_path: Path, capsys) -> None:
    """无参 `--check` = 全量 (不是增量): 深层子目录里种的未来日期必须被逮住。

    收窄只认 `--files`; 缺省 / 空参必须回落全库 (`kb.check` 与手工全量调用都走无参形态)。
    若误退化成「清单为空 → 零对象」的增量, 结果会是 rc=0、脏件静默漏过 —— 本用例即红。
    """
    timekit = _timekit()
    mb = tmp_path / "memory-bank"
    deep = mb / "documents" / "nested"
    deep.mkdir(parents=True)
    (deep / "a.md").write_text("# t\n\n**Added:** 2099-01-01\n", encoding="utf-8")

    rc = timekit.main(["--check", "--root", str(tmp_path), "--mb-dir", str(mb)])
    out = capsys.readouterr().out

    assert rc == 1, f"无参 --check 必须全量扫 (深层脏件应收红): {out}"
    assert "2099-01-01" in out and "日期在未来" in out, out


def test_timekit_files_narrowing_keeps_future_date_red_and_skips_others(tmp_path: Path, capsys) -> None:
    """`--files` 只扫传入文件: 传入的未来日期仍红; 盘上同目录的脏件未传入 → 绿。

    后半句是收窄的**证据**: 坏件一直在盘上, 只传干净件仍绿, 说明没有偷偷全量 (而增量判据
    本身不因收窄而放松 —— 前半句)。
    """
    timekit = _timekit()
    mb = tmp_path / "memory-bank"
    mb.mkdir()
    dirty = mb / "dirty.md"
    clean = mb / "clean.md"
    dirty.write_text("# t\n\n**Updated:** 2099-01-01\n", encoding="utf-8")
    clean.write_text("# t\n\n**Updated:** 2020-01-01\n", encoding="utf-8")
    base = ["--check", "--root", str(tmp_path), "--mb-dir", str(mb), "--files"]

    rc = timekit.main(base + [str(dirty)])
    out = capsys.readouterr().out
    assert rc == 1, f"增量下未来日期仍须判红: {out}"
    assert "2099-01-01" in out and "日期在未来" in out, out

    rc = timekit.main(base + [str(clean)])
    out = capsys.readouterr().out
    assert rc == 0, f"只传干净件应绿 (dirty 在盘上但不在清单里): {out}"


def test_wording_guard_is_green_on_current_kb() -> None:
    """存量 KB 零违规 (清洗完成后) —— 两个滚动更新面上不得再有「待提交」类时点相对断言。"""
    problems = _wording().collect_violations(ROOT, MB)

    assert not problems, ("回写措辞违规 (提交后必然过期; 改用时不变措辞「随本专题入库」或直接省去):\n" + "\n".join(problems))


def test_wording_guard_flags_status_but_exempts_dated_and_tree_state(tmp_path: Path) -> None:
    """五条边界各走一次: 无日期的状态行判红; 带日期流水 / 树态描述 / 行内代码 / 豁免标记 都不判红。

    这些豁免不是"放松", 是判据本身: 带日期的条目**自带时点**(改写它是篡改日志);
    `未提交改动` 是**树态描述**而非状态断言 (基线切片里 76 处这类合法用法);
    行内代码要能**引述**被禁措辞 (元讨论 —— 口径文档 / 坑档 / 本档案自己都要写它)。
    """
    wording = _wording()
    mb = tmp_path / "memory-bank"
    (mb / "tasks").mkdir(parents=True)
    (mb / "tasks" / "a.md").write_text(
        "- 修复完成, 待提交。\n"
        "- 2026-10-07 批 3 落地(改动留工作区待提交)。\n"
        "- 工作树含本轮未提交改动。\n"
        "- 口径禁写 `待提交` 这类断言。\n"
        "- 改动待提交 <!-- wording:allow -->\n"
        "- **未 commit**(用户未说「提交」)。\n"
        "- 等用户显式指令。\n",
        encoding="utf-8",
    )

    problems = wording.collect_violations(tmp_path, mb)
    joined = "\n".join(problems)

    assert len(problems) == 3, f"应恰好判红 3 条 (状态行 / 粗体标记 / 等指令): {problems}"
    assert "待提交" in joined and "未 commit" in joined and "等…指令" in joined
    assert "批 3 落地" not in joined, "带日期的历史流水条目必须豁免"
    assert "工作树含本轮未提交改动" not in joined, "树态描述必须豁免"
    assert "口径禁写" not in joined, "行内代码里的引述必须豁免"
    assert "wording:allow" not in joined, "豁免标记行不得被判红"


def test_wording_guard_is_wired_into_kb_check() -> None:
    """守卫必须挂在 `kb.check` 的 run 列表里 —— 不接线 = 没人跑 (与 timekit 同款要求)。"""
    cfg = (ROOT / ".commands" / "kb" / "config.toml").read_text(encoding="utf-8")
    body = re.search(r'^\[tasks\."kb\.check"\]\n(.*?)(?=^\[|\Z)', cfg, re.S | re.M)

    assert body, "kb/config.toml 里找不到 kb.check"
    assert "check_wording.py --check" in body.group(1), "check_wording.py --check 未挂进 kb.check"


def test_mutation_anchor_guard_is_green_on_current_kb() -> None:
    """蒸馏改版后的常驻锚零违规 —— §07 覆盖进度总表一张记录表 + 一行式状态日志。"""
    problems = _mutation_anchor().collect_violations(ROOT, MB)

    assert not problems, ("常驻锚流水回归 (台账 / 逐轮日志写回锚里; 轮次明细的事实源是任务档案 + 基线切片):\n" + "\n".join(problems))


def test_mutation_anchor_guard_flags_ledger_log_and_round_numbers(tmp_path: Path) -> None:
    """四类判据逐类判红: 台账字样 / 白名单外节 / 逐轮流水数字 / 状态日志超限; 清白件零误报。"""
    anchor = _mutation_anchor()
    clean = (
        "<html><body>"
        "<h2><span class=\"no\">01</span>这个锚是干什么的</h2>"
        "<section><h2><span class=\"no\">07</span>覆盖进度总表</h2></section>"
        "<section><h2><span class=\"no\">08</span>状态变更日志</h2>"
        "<ul><li>2026-10-08 06:42 — 建立, 状态 Open。</li></ul></section>"
        "</body></html>"
    )

    assert anchor.scan_anchor(clean) == [], "清白件不得误报"

    dirty = (
        "<html><body>"
        "<h2><span class=\"no\">08</span>轮次台账</h2>"
        "<h2><span class=\"no\">09</span>自创节</h2>"
        "<p>存活 604 → 502, 红验 481/540 KILLED, 坑复发 +1</p>"
        "<section><h2>状态变更日志</h2><ul>" + "".join("<li>" + "长" * 400 + "</li>" for _ in range(9)) + "</ul></section>"
        "</body></html>"
    )
    problems = anchor.scan_anchor(dirty)
    joined = "\n".join(problems)

    assert "台账回归" in joined and "轮次台账" in joined
    assert "节白名单" in joined and "自创节" in joined
    assert "存活对差" in joined and "逐轮红验数字" in joined and "坑复发计数" in joined
    assert "日志体量" in joined, "9 条 × 400 字符的日志必须双限全红"


def test_mutation_anchor_guard_mounted_explicitly_out_of_default_chain() -> None:
    """锚守卫摘出 kb.check 默认链、本项目侧显式挂载, 摘挂同批 (计划 26-11-17-0010 S2, R-2)。

    fail-closed 守卫(锚文件缺失即红)不满足「对新空库恒绿」, 默认链不得含它(计划 §01 原则 2);
    但本仓(auto-qb)行为零变化: kb 包另立 `kb.anchor` task, 提交闸门(memory-bank/)经 commands
    引擎指向它 —— 本行调用形态同 dev.fmt / test.quick / review.trace, 该拦的仍拦。
    """
    kb_cfg = (ROOT / ".commands" / "kb" / "config.toml").read_text(encoding="utf-8")
    kb_check = re.search(r'^\[tasks\."kb\.check"\]\n(.*?)(?=^\[|\Z)', kb_cfg, re.S | re.M)
    assert kb_check, "kb/config.toml 里找不到 kb.check"
    assert not re.search(r'"python [^"]*check_mutation_anchor',
                         kb_check.group(1)), ("锚守卫仍在 kb.check 的 run 列表里 (fail-closed, 空库必红; note 里的摘链史注不在此列)")

    anchor_task = re.search(r'^\[tasks\."kb\.anchor"\]\n(.*?)(?=^\[|\Z)', kb_cfg, re.S | re.M)
    assert anchor_task, "kb 包没有 kb.anchor task —— 摘链后本项目漏挂锚守卫 (R-2)"
    assert "check_mutation_anchor.py --check" in anchor_task.group(1), "kb.anchor 未指向 check_mutation_anchor.py --check"

    gate_cfg = (ROOT / ".commands" / "my-commit-flow" / ".my-commit-flow.toml").read_text(encoding="utf-8")
    assert "run kb.anchor" in gate_cfg, "提交闸门未改指 kb.anchor (R-2: 摘挂同批, 只摘不挂 = 排期台账回写不再被拦)"


def test_doc_map_guard_mounted_explicitly_out_of_default_chain() -> None:
    """gen_doc_map 守卫与锚守卫同款处置: 摘出 kb.check 默认链、本项目侧显式挂载, 摘挂同批
    (计划 26-11-17-0010 S2, 用户拍板 2026-11-16)。

    fail-closed 守卫(空库判红「没有任何件声明引用——认领链守阵失去校验对象」)不满足
    「对新空库恒绿」, 默认链不得含它(计划 §01 原则 2); 但本仓(auto-qb)行为零变化: kb 包另立
    `kb.docmap` task, 提交闸门(memory-bank/)经 commands 引擎指向它 —— 认领链该拦的仍拦。
    """
    kb_cfg = (ROOT / ".commands" / "kb" / "config.toml").read_text(encoding="utf-8")
    kb_check = re.search(r'^\[tasks\."kb\.check"\]\n(.*?)(?=^\[|\Z)', kb_cfg, re.S | re.M)
    assert kb_check, "kb/config.toml 里找不到 kb.check"
    assert not re.search(r'"python [^"]*gen_doc_map',
                         kb_check.group(1)), ("gen_doc_map 仍在 kb.check 的 run 列表里 (fail-closed, 空库必红; note 里的摘链史注不在此列)")

    docmap_task = re.search(r'^\[tasks\."kb\.docmap"\]\n(.*?)(?=^\[|\Z)', kb_cfg, re.S | re.M)
    assert docmap_task, "kb 包没有 kb.docmap task —— 摘链后本项目漏挂认领链守卫"
    assert "gen_doc_map.py --check" in docmap_task.group(1), "kb.docmap 未指向 gen_doc_map.py --check"

    gate_cfg = (ROOT / ".commands" / "my-commit-flow" / ".my-commit-flow.toml").read_text(encoding="utf-8")
    assert "run kb.docmap" in gate_cfg, "提交闸门未改指 kb.docmap (摘挂同批, 只摘不挂 = 认领链回写不再被拦)"


def _run_kb_script(monkeypatch, name: str, argv: list[str]) -> tuple[int, str]:
    """进程内跑 memory-bank skill 的一个检查脚本 main() (不 --quiet: 无违规时输出 all-clear 行)。

    gen_doc_map / gen_active_recent / gen_baseline_recent 的 main() 无 argv 形参 (parse_args()
    直读 sys.argv) —— 统一 monkeypatch sys.argv, 对两种签名都成立。返回 (rc, stdout+stderr)。
    """
    import io
    from contextlib import redirect_stderr, redirect_stdout

    if str(SKILL_SCRIPTS) not in sys.path:
        sys.path.insert(0, str(SKILL_SCRIPTS))
    module = __import__(name)
    monkeypatch.setattr(sys, "argv", [f"{name}.py", *argv])
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        rc = module.main()
    return rc, out.getvalue() + err.getvalue()


def test_kb_check_default_chain_empty_kb_audit(tmp_path: Path, monkeypatch) -> None:
    """kb.check 默认链「对新空库恒绿」全链审计 (计划 26-11-17-0010 S2.4, 2026-11-17 实测)。

    夹具 = 新空库骨架 (各族目录全建, 零文档件; PORTING「最小移植」第 2 步形态)。审计结论
    (两处 fail-closed —— check_mutation_anchor / gen_doc_map —— 均已摘出默认链经 kb.anchor /
    kb.docmap 显式挂载, 用户拍板 2026-11-16): 摘链后默认链 8 成员对新空库骨架**全绿**,
    S2 验收原文「kb.check 对空库首跑绿」实测达标。本守阵把分界线钉死:
    再有成员落到红侧 / 两个 fail-closed 守卫的空库判红文案漂移, 这里立刻可见。
    """
    root = tmp_path
    mb = root / "memory-bank"
    for sub in ("tasks", "active-context", "plans", "reports", "issues", "pitfalls/kb", "testing/baselines"):
        (mb / sub).mkdir(parents=True)

    green = (
        "gen_all",
        "gen_active_recent",
        "gen_baseline_recent",
        "check_wording",
        "check_doc_templates",
        "timekit",
        "check_status_drift",
    )
    for name in green:
        rc, output = _run_kb_script(monkeypatch, name, ["--check", "--root", str(root)])
        assert rc == 0, f"{name}.py --check 对新空库判红 (默认链成员必须对新空库恒绿):\n{output}"

    # check_html 不接 --root (main 里 root=find_root(), 由脚本安装位置定): --root 会被当陌生
    # 旗标忽略、其值被收进 paths 再被 collect_files 过滤成空 —— 靠它断言绿是空洞的 (评审 RB)。
    # 真跑走全量路径: monkeypatch 模块内 find_root 指向 tmp 根, `--check` 无显式 paths 时对
    # tmp 的 memory-bank 整面 rglob (空库 = 0 个 HTML); 随后坏 HTML 红验同一调用形态,
    # 证明绿不是恒绿。
    html_mod = __import__("check_html")
    monkeypatch.setattr(html_mod, "find_root", lambda start=None: root)
    rc, output = _run_kb_script(monkeypatch, "check_html", ["--check"])
    assert rc == 0 and "0 个 HTML" in output, f"check_html 对空库骨架真跑应绿 (0 个 HTML):\n{output}"
    broken = mb / "plans" / "broken.html"
    broken.write_text("<p>x</p>\n<code>y</code)\n", encoding="utf-8")
    rc, output = _run_kb_script(monkeypatch, "check_html", ["--check"])
    assert rc == 1, f"check_html 同一调用形态对坏 HTML 必须红 (证明空库绿非恒绿):\n{output}"

    # 摘链判据 1: gen_doc_map 空库上认领链守阵无对象即红 (fail-closed, 故不进默认链)。
    rc, output = _run_kb_script(monkeypatch, "gen_doc_map", ["--check", "--root", str(root)])
    assert rc == 1 and "没有任何件声明引用" in output, "gen_doc_map 空库行为变了 —— 同步本守阵与 PORTING 可选守卫清单"

    # 摘链判据 2: 锚守卫空库上锚文件缺失即红 (fail-closed, 故不进默认链)。
    rc, output = _run_kb_script(monkeypatch, "check_mutation_anchor", ["--check", "--root", str(root)])
    assert rc == 1 and "未找到常驻锚文件" in output, "锚守卫空库行为变了 —— 同步本守阵与 PORTING 可选守卫清单"


def test_commit_gate_covers_kb_check() -> None:
    """提交闸门必须覆盖 `kb.check` 的**每一条** `--check` —— 漏挂的那条就是**静默红**。

    2026-10-11 实测缺陷 (issue `26-10-11-1630-docs-baselines-missing-summary-header`): 三份基线切片
    缺三行头, `kb.check` 第 4 条 (`gen_baseline_recent --check`) 恒红, 而提交闸门里**没有**这条
    (`check_wording --check` 同样漏挂) ⇒ "能判红却不在闸门里": 缺陷静默通过所有提交, 只能靠人
    手动跑 `kb.check` 撞见。根因是闸门的 `[[gates]]` run 清单与 `kb.check` 各自演化 (手抄副本)。

    判据: 取 `kb.check` run 列表里所有 `X.py --check`, 把 `gen_all.py` 展开成它**实际仍重建**的
    生成器 (2026-11-08 重构起只有 gen_kb_index/pitfalls 一家; GENERATORS 里 tasks/docs/issues
    三个退役生成器的生成物已删, 不再要求闸门挂载 —— 其脚本本体与展开机制随 W3 一并收缩),
    要求每个都出现在 `.my-commit-flow.toml` 的某个 `[[gates]]` run 里。
    与 `test_gen_cmd_hints_name_real_tasks` 的"`kb.index` 覆盖面 ⊇ 闸门判红集"同旨, 这里是反方向
    (闸门 ⊇ `kb.check`), 两条合起来钉住"闸门判红的每一条都有人能修、且该跑的都真的在跑"。
    """
    kb_cfg = (ROOT / ".commands" / "kb" / "config.toml").read_text(encoding="utf-8")
    body = re.search(r'^\[tasks\."kb\.check"\]\n(.*?)(?=^\[|\Z)', kb_cfg, re.S | re.M)
    assert body, "kb/config.toml 里找不到 kb.check"
    checked = set(re.findall(r"([\w_]+\.py) --check", body.group(1)))
    assert checked, "kb.check 的 run 列表里没有 `--check` (写法变了? 同步本守阵)"

    if "gen_all.py" in checked:
        # 索引生成器集合单点: 展开成 gen_all **实际仍重建**的生成器 —— 2026-11-08 重构后
        # collect() 只驱动 gen_kb_index(pitfalls); GENERATORS 里 tasks/docs/issues 三个
        # 退役生成器的生成物已删, 不再要求闸门挂载 (脚本本体随 W3 退役, 展开机制届时一并收缩)。
        checked.discard("gen_all.py")
        checked.add("gen_kb_index.py")

    gate_cfg = (ROOT / ".commands" / "my-commit-flow" / ".my-commit-flow.toml").read_text(encoding="utf-8")
    gated = set(re.findall(r"([\w_]+\.py) --check", gate_cfg))

    missing = sorted(checked - gated)
    assert not missing, (
        f"提交闸门漏挂 kb.check 的 `--check`: {missing} —— 这些检查能判红却不在闸门里 = 静默红; "
        "把对应 `<脚本> --check` 加进 .my-commit-flow.toml 的 [[gates]] run 列表"
    )


def test_number_guard_exempts_dated_code_and_reports_only_overflow(tmp_path: Path) -> None:
    """判据族 B 边界 (2026-10-08 方案 C): 裸数字判红; 日期行 / 行内代码 / 豁免标记不判红; 存量不刷屏。

    存量冻结是**数目制**: 命中数 ≤ FROZEN 放行, 超出只报溢出条数 (不刷全部存量 —— 那会把提交闸门刷屏)。
    """
    wording = _wording()
    mb = tmp_path / "memory-bank"
    (mb / "tasks").mkdir(parents=True)
    (mb / "tasks" / "a.md").write_text(
        "- 本轮 test.full 2772 passed。\n"
        "- 2026-10-08 实测 2772 passed (历史流水)。\n"
        "- 口径里写 `2772 passed` 是引述。\n"
        "- 数字 2772 passed <!-- wording:allow -->\n",
        encoding="utf-8",
    )

    # 只有第 1 行 (无日期 / 无豁免) 命中; 日期行 / 行内代码 / 豁免标记都不命中。
    assert len(wording.list_test_numbers(tmp_path, mb)) == 1
    # 冻结常数设为 0 → 溢出 1 条, collect 只报溢出 (不刷全部存量)。
    original = wording.FROZEN_TEST_NUM_COUNT
    try:
        wording.FROZEN_TEST_NUM_COUNT = 0
        problems = wording.collect_violations(tmp_path, mb)
    finally:
        wording.FROZEN_TEST_NUM_COUNT = original
    assert sum(1 for p in problems if "裸" in p) == 1, f"存量冻结: 只报新增 1 条: {problems}"
    assert any("新增 1 处" in p for p in problems), f"应报新增条数: {problems}"

    # 冻结常数够大 → 全放行 (存量不拦)。
    wording.FROZEN_TEST_NUM_COUNT = 99
    try:
        assert not wording.collect_violations(tmp_path, mb)
    finally:
        wording.FROZEN_TEST_NUM_COUNT = original


def test_number_guard_dated_exemption_does_not_cover_continuation_lines(tmp_path: Path) -> None:
    """! 已知边界 (2026-10-08): 日期豁免只认**首行**, 多行流水条目的**续行**照常入判。

    这不是缺陷而是判据的已知形态 (见 `kb.pit show scripts-796c0a2245`): 处置 = 续行内容回避禁写形态
    (流水里写数字改「见 kb.baseline」)。本用例钉住它, 免得有人以为"带日期的整条流水都安全"。
    """
    wording = _wording()
    mb = tmp_path / "memory-bank"
    (mb / "tasks").mkdir(parents=True)
    (mb / "tasks" / "a.md").write_text(
        "- 2026-10-08 08:42 — 首行带日期 (豁免), 但下面续行里的数字照常入判:\n"
        "  本轮 test.full 2772 passed (续行, 不豁免)。\n",
        encoding="utf-8",
    )

    hits = wording.list_test_numbers(tmp_path, mb)

    assert len(hits) == 1, f"续行里的裸数字应入判 (首行已豁免): {hits}"


def test_number_guard_diff_reports_true_new_lines_not_tail_sample() -> None:
    """真新增定位 (issue 26-11-17-0852): 超线时对 HEAD 基线做差, 报真新增而非扫描序末 N 条。

    构造: HEAD 基线 2 条存量命中 (都在 active-context 段), 工作区新增 1 条且排在**扫描序开头**
    (SCAN_DIRS tasks 段在前、active-context 段在后) —— 旧实现报末 N 条 (active-context 段尾的
    存量行) 必然误导排障; 现实现按 (路径, 分类, 行文) 多重集配对, 行号漂移不参与。
    """
    wording = _wording()
    hits = [
        ("memory-bank/tasks/a.md", 3, "裸 passed 数字", "本轮新增 6226 passed"),
        ("memory-bank/active-context/z.md", 6, "裸 passed 数字", "存量行 2772 passed"),
        ("memory-bank/active-context/z.md", 9, "裸 passed 数字", "另一条存量 2772 passed"),
    ]
    head = Counter(
        {
            ("memory-bank/active-context/z.md", "裸 passed 数字", "存量行 2772 passed"): 1,
            ("memory-bank/active-context/z.md", "裸 passed 数字", "另一条存量 2772 passed"): 1,
        }
    )

    new = wording._diff_new_number_hits(hits, head)

    assert len(new) == 1, f"应只报 1 条真新增: {new}"
    assert new[0][0] == "memory-bank/tasks/a.md", f"必须报 tasks 段的新行, 不是 active-context 段的存量: {new}"


def test_number_guard_diff_matches_by_multiset_not_set() -> None:
    """多重集配对: 同文行 HEAD 1 条 / 工作区 2 条 -> 只超出那条算新增 (集合配对会把两条全判存量)。"""
    wording = _wording()
    hits = [
        ("memory-bank/tasks/a.md", 1, "裸 passed 数字", "2772 passed"),
        ("memory-bank/tasks/a.md", 7, "裸 passed 数字", "2772 passed"),
    ]
    head = Counter({("memory-bank/tasks/a.md", "裸 passed 数字", "2772 passed"): 1})

    new = wording._diff_new_number_hits(hits, head)

    assert len(new) == 1 and new[0][1] == 7, f"同文行按出现次数配对, 只超出那条算新增: {new}"


def test_number_guard_head_baseline_absent_without_git_dir(tmp_path: Path) -> None:
    """HEAD 基线现算的无子进程短路: 非 git 环境 (无 .git) 直接返回 None, 不起 git 子进程。

    本项目测试禁止起子进程 —— 短路必须在任何 `git archive` 之前 (fallback 启发式由
    test_number_guard_exempts_dated_code_and_reports_only_overflow 在同款无 git 夹具上覆盖)。
    """
    wording = _wording()
    mb = tmp_path / "memory-bank"
    mb.mkdir()

    assert wording._head_hit_counter(tmp_path, mb) is None


def test_number_guard_collect_reports_true_new_with_head_baseline(tmp_path: Path, monkeypatch) -> None:
    """接线测试 (评审 minor): collect_violations 的「有 HEAD 基线」分支必须报真新增而非末 N 条。

    monkeypatch `_head_hit_counter` 返回固定基线 (不起 git 子进程); 基线配平 active-context 段
    的 2 条存量, 新增行落在扫描序**开头** (tasks 段) —— 旧末 N 条实现会报 active-context 存量行。
    """
    wording = _wording()
    mb = tmp_path / "memory-bank"
    (mb / "tasks").mkdir(parents=True)
    (mb / "active-context").mkdir(parents=True)
    (mb / "tasks" / "a.md").write_text("- 本轮新增 6226 passed\n", encoding="utf-8")
    (mb / "active-context" / "z.md").write_text("- 存量行 2772 passed\n- 另一条存量 2772 passed\n", encoding="utf-8")
    head = Counter(
        {
            # 键第三元 = scan_text_numbers 返回的 line.strip() —— 保留列表前缀「- 」
            ("memory-bank/active-context/z.md", "裸 passed 数字", "- 存量行 2772 passed"):
                1,
            ("memory-bank/active-context/z.md", "裸 passed 数字", "- 另一条存量 2772 passed"):
                1,
        }
    )
    monkeypatch.setattr(wording, "_head_hit_counter", lambda root_arg, mb_arg: head)
    original = wording.FROZEN_TEST_NUM_COUNT
    try:
        wording.FROZEN_TEST_NUM_COUNT = 2
        problems = wording.collect_violations(tmp_path, mb)
    finally:
        wording.FROZEN_TEST_NUM_COUNT = original

    bare = [p for p in problems if "裸" in p]
    assert len(bare) == 1 and "tasks/a.md" in bare[0], f"必须报 tasks 段真新增, 不是 active-context 存量: {problems}"
    assert any("新增 1 处" in p and "HEAD" in p for p in problems), f"总述应标明 diff 现算来源: {problems}"


def test_number_guard_is_green_on_current_kb() -> None:
    """当前 KB 的裸数字不得超过冻结常数 (存量冻结; 超出 = 本轮又手抄了)。"""
    wording = _wording()
    actual = wording.count_test_numbers(ROOT, MB)

    assert actual <= wording.FROZEN_TEST_NUM_COUNT, (
        f"手抄测试数字 {actual} 处 > 冻结常数 {wording.FROZEN_TEST_NUM_COUNT} —— 本轮新增了手抄; "
        "数字只写 testing/baselines/ 切片, 正文改「见 kb.baseline」"
    )


def test_status_drift_gate_b_badge_vs_meta(tmp_path: Path) -> None:
    """B 档硬拦: badge 文本 vs `<meta name="issue-status">` —— 不一致判红 (rc=1);
    badge 缺失不判违规 (文档化边界); 括注后缀「Open(常驻)」与 meta Open 一致;
    后缀是 ASCII 字母「Opened」= 另一个词, 不一致。"""
    mb = _drift_fixture(tmp_path)
    _drift_issue(mb, "b1-contradict.html", "Open", badge="Done")
    _drift_issue(mb, "b2-equal.html", "Open", badge="Open")
    _drift_issue(mb, "b3-no-badge.html", "Open", badge=None)
    _drift_issue(mb, "b4-paren.html", "Open", badge="Open(常驻)")
    _drift_issue(mb, "b5-ascii-suffix.html", "Open", badge="Opened")

    rc, out, _err = _drift_run(tmp_path, mb)

    assert rc == 1
    rows = [line for line in out.split("\n") if "[badge-vs-meta]" in line]
    assert len(rows) == 2, f"只有 b1/b5 该判红: {rows}"
    assert "b1-contradict.html" in rows[0] and "badge='Done'" in rows[0] and "meta='Open'" in rows[0]
    assert "b5-ascii-suffix.html" in rows[1] and "badge='Opened'" in rows[1]
    for tolerated in ("b2-equal", "b3-no-badge", "b4-paren"):
        assert tolerated not in out, f"{tolerated} 不得进 B 档 (缺失/一致/括注后缀都放行)"


def test_status_drift_gate_d_exemptions(tmp_path: Path) -> None:
    """D 档豁免面: 否定前缀 (未/尚未/没有 + 「还没有已实现」的实义形态) / 日期行 /
    围栏代码 / 行内代码都不列; Open/In Progress 正文裸完成词列出 (带状态注记);
    Done 正文完成词不列 (完结件正文说「已完成」天经地义)。
    默认模式只打 summary 行; --verbose 逐条展开, 豁免判定本身在两种模式下一致。"""
    drift = _status_drift()
    mb = _drift_fixture(tmp_path)
    open_done = _drift_task(
        mb,
        "open-done.md",
        "Open",
        body=(
            "- 已完成 首版\n"
            "- 未完成 收尾\n"
            "- 尚未完成 验收\n"
            "- 没有完成 联调\n"
            "- 还没有已实现的同类功能\n"
            "- 2026-10-31 已完成 历史流水\n"
            "- 口径 `已完成` 引述\n"
            "```\n"
            "- 已完成 围栏内\n"
            "```\n"
        ),
    )
    _drift_task(mb, "inflight-word.md", "In Progress", body="- 已修复 一个bug\n")
    _drift_task(mb, "done-quiet.md", "Done", body="- 已完成 全部\n")
    _drift_issue(mb, "open-h.html", "Open", body="<p>已完成</p>\n<p>引述 <code>已完成</code></p>\n<pre>已完成 围栏内</pre>\n")
    _drift_issue(mb, "done-h.html", "Done", body="<p>已完成</p>\n")

    # --- 默认模式: summary only
    rc, out, _err = _drift_run(tmp_path, mb)
    assert rc == 0, "D 清单不红"
    assert "== D list: done-style words in Open/In Progress bodies (low confidence): 3 (--verbose to unfold per-row detail) ==" in out
    assert "[done-assert]" not in out, "默认模式 D 档不应展开条目"
    assert "open-done.md" not in out, "默认模式 D 档不应出现文件名"

    # --- --verbose 模式: 逐条展开 + 豁免验证
    rc2, out2, _ = _drift_run(tmp_path, mb, extra_args=["--verbose"])
    assert rc2 == 0
    flagged = [line for line in out2.split("\n") if "[done-assert]" in line]
    assert len(flagged) == 3, f"每个在办载体恰 1 条裸完成词: {flagged}"
    expect_line = open_done.read_text(encoding="utf-8").split("\n").index("- 已完成 首版") + 1
    assert f"memory-bank/tasks/open-done.md:{expect_line}: [done-assert] word='已完成' (status: Open)" in flagged
    assert any("inflight-word.md" in row and "word='已修复'" in row and "(status: In Progress)" in row for row in flagged)
    assert any("open-h.html" in row and "(status: Open)" in row for row in flagged)
    for exempt in ("done-quiet", "done-h", "未完成", "尚未", "没有", "还没有", "历史流水", "引述", "围栏内"):
        assert exempt not in "\n".join(flagged), f"豁免形态不得入列: {exempt}"

    # 否定前缀的实义命中形态 (单词直接跟在否定词后): 单测钉住豁免判定本身。
    assert drift.scan_md_done_words("- 还没有已实现的功能") == []
    assert drift.scan_md_done_words("- 已实现的功能") == [(1, "已实现")]


def test_status_drift_anomaly_on_unreadable_status(tmp_path: Path) -> None:
    """异常档硬拦 (rc=1): issue-status meta 缺失 / 词表外值 → status-unreadable 行
    (doc-status-meta.md: 状态层坏了必须响铃, 不许静默丢; 2026-11-08 重构 W5: 原反链侧
    的缺 Status/词表外/悬空目标异常随 progress 反链档退役, 本档只剩 badge 驱动的
    issue-status meta 异常)。"""
    mb = _drift_fixture(tmp_path)
    _drift_issue(mb, "nostatus.html", None)
    _drift_issue(mb, "bad-vocab.html", "Doing")

    rc, out, _err = _drift_run(tmp_path, mb)

    assert rc == 1
    rows = [line for line in out.splitlines() if "[status-unreadable]" in line]
    assert len(rows) == 2, f"两类异常各一条: {rows}"
    assert any("nostatus.html" in row and "issue-status meta missing" in row for row in rows)
    assert any("bad-vocab.html" in row and "out-of-vocab: 'Doing'" in row for row in rows)


def test_status_drift_guard_is_wired_into_kb_check_and_gate() -> None:
    """守卫必须挂在 kb.check 与提交闸门两侧 —— 不接线 = 没人跑, 漏闸门 = 静默红
    (与 test_mutation_anchor_guard_is_wired_into_kb_check_and_gate 同旨;
    覆盖面一致性由 test_commit_gate_covers_kb_check 按 run 列表推导)。"""
    kb_cfg = (ROOT / ".commands" / "kb" / "config.toml").read_text(encoding="utf-8")
    gate_cfg = (ROOT / ".commands" / "my-commit-flow" / ".my-commit-flow.toml").read_text(encoding="utf-8")

    assert "check_status_drift.py --check" in kb_cfg, "check_status_drift.py 未挂进 kb.check"
    assert "check_status_drift.py --check" in gate_cfg, "check_status_drift.py 未挂进提交闸门 (静默红)"


def test_status_drift_quiet_suppresses_only_all_clear_and_keeps_d_list(tmp_path: Path) -> None:
    """kb.check 链的 --quiet 只压全绿行: 低置信 D 清单(要人判断)必须逐字保留。"""
    mb = _drift_fixture(tmp_path)
    task = _drift_task(mb, "quiet-d.md", "Open", body="- 已完成 首版\n")

    rc, out, _err = _drift_run(tmp_path, mb, extra_args=["--quiet"])
    assert rc == 0
    assert "status drift guard: no hard drift" not in out, "--quiet 只压全绿行"
    assert "== D list: done-style words in Open/In Progress bodies (low confidence): 1 (--verbose to unfold per-row detail) ==" in out
    assert "quiet-d.md" not in out, "D 清单默认仍只出汇总行"

    rc2, out2, _ = _drift_run(tmp_path, mb, extra_args=["--quiet", "--verbose"])
    assert rc2 == 0
    assert "status drift guard: no hard drift" not in out2
    assert any("quiet-d.md" in line and "[done-assert]" in line for line in out2.splitlines()), "D 清单逐条不可被 --quiet 吞掉"


def test_html_guard_flags_broken_endtag_and_passes_clean() -> None:
    """`</code)` 缺 `>` 双网命中 (L1 行级 + L2 残缺名), 补 `>` 后零命中。

    26-11-01 两起事故的最小复现形态: 分词器把 `</code): 目标 …。</p` 整段吃进非法尾标签,
    `<code>` 永不闭合, 其后内容全部嵌进它 (issues/26-11-01-0334 s2-s7 掉左栏 /
    reports/26-10-14-1110:320 同型)。WARN: 正则不许写成单 lookahead: 引擎会把 `</title>`
    回溯成 `</titl`+`e` 穿过否定前瞻而全库误报 (首跑实测, 见脚本内注释)。
    """
    m = _check_html()
    broken = "<p>记录 <code>x.md</code): 目标 qB。</p><section><h2>02</h2></section>"
    problems = m.check_text(broken)
    assert any("闭合标签缺" in p for p in problems), f"L1 应命中: {problems}"
    assert any("残缺标签名" in p for p in problems), f"L2 应命中: {problems}"
    assert not m.check_text(broken.replace("</code):", "</code>):")), "补 `>` 后应零命中"


def test_html_guard_ignores_script_literal_regex() -> None:
    """`<script>` 内 JS 字面量 `replace(/</g, …)` 不判红 (存量实况 plans/26-09-25-2043:502)。

    分词器在 script data 态不把 `</g,` 当标签 —— L1 遮蔽 script/style 区, L2 走解析器自身
    CDATA 态, 双保险同判; 没有遮蔽时 L1 会全库误报 (2026-11-01 首跑实测)。
    """
    m = _check_html()
    text = "<html><body><script>var x = a.replace(/</g, '&lt;').replace(/>/g, '&gt;');</script></body></html>"
    assert not m.check_text(text), "script 内字面量不得判红"


def test_html_guard_corpus_zero_hits() -> None:
    """全库存量基线 = 零命中 (2026-11-01 起冻结: 命中即新增, 无存量豁免清单)。"""
    m = _check_html()
    files = m.collect_files(MB, None)
    assert files, "memory-bank 下没有 HTML?"
    bad = [str(f) for f in files if m.check_text(f.read_bytes().decode("utf-8"))]
    assert not bad, f"存量 HTML 结构命中 (修好后有人又写坏了?): {bad[:5]}"


def test_check_html_check_with_explicit_paths_scans_only_them(tmp_path: Path, monkeypatch, capsys) -> None:
    """`--check` 与显式 paths 共存: 带 paths 只扫给定文件, 无参仍全量, 非 html 脚本内摘掉。

    闸门第 9 条改 `check_html.py --check <changed:**/*.html>` (2026-11-09 计划 §04 S2) 后,
    `--check` 不能把 paths 当噪声忽略回全量 (那是空跑), 也不能让 L1+L2 判据因收窄而放松。
    """
    m = _check_html()
    root = tmp_path / "repo"
    mb = root / "memory-bank"
    mb.mkdir(parents=True)
    broken = mb / "broken.html"
    clean = mb / "clean.html"
    broken.write_text("<p>记录 <code>x.md</code): 目标 qB。</p>", encoding="utf-8")
    clean.write_text("<html><body><p>ok</p></body></html>", encoding="utf-8")
    monkeypatch.setattr(m, "find_root", lambda: root)

    rc = m.main(["--check", str(broken)])
    out = capsys.readouterr().out
    assert rc == 1, f"显式传入坏件必须判红: {out}"
    assert "broken.html" in out and "闭合标签缺" in out, out

    # 坏件仍在盘上但不在清单里 → 绿: 证明 `--check <paths>` 真的只扫清单 (不是回退全量)。
    rc = m.main(["--check", str(clean)])
    assert rc == 0, capsys.readouterr().out

    # 无参 `--check` 仍全量: 同一个坏件这次要红。
    rc = m.main(["--check"])
    out = capsys.readouterr().out
    assert rc == 1, f"无参 --check 必须全量扫: {out}"
    assert "broken.html" in out, out

    # 非 html 后缀在脚本内摘掉: 不误判、不炸 (闸门 `<changed:>` 会把任何改动都带进来)。
    note = mb / "note.md"
    note.write_text("<code)x>", encoding="utf-8")
    rc = m.main(["--check", str(note)])
    out = capsys.readouterr().out
    assert rc == 0 and "0 个 HTML" in out, out


def test_html_guard_wired_into_kb_check_and_gate() -> None:
    """守卫挂进 kb.check 与提交闸门两侧 (同 test_mutation_anchor 钉法, 防静默红);
    v.Nu 增量闸门行 (`<changed:>` 只查本次改动, 2026-11-01 扩面: 全仓改动 HTML 不限 memory-bank)
    与 kb.html-audit 全库巡检任务同在。"""
    kb_cfg = (ROOT / ".commands" / "kb" / "config.toml").read_text(encoding="utf-8")
    gate_cfg = (ROOT / ".commands" / "my-commit-flow" / ".my-commit-flow.toml").read_text(encoding="utf-8")
    assert "check_html.py --check" in kb_cfg, "check_html.py 未挂进 kb.check"
    assert "check_html.py --check" in gate_cfg, "check_html.py 未挂进提交闸门 (静默红)"
    assert 'match = ["*.html"]' in gate_cfg, "v.Nu 闸门触发面未放开到全仓改动 HTML (静默漏; 2026-11-17 S4 起 match 条目为 fnmatch glob, 旧子串写法 .html 已退役)"
    # 2026-12-03 全库改名适配: 闸门可带 --skip-meta-only (只改路径/时间戳 meta 行的
    # HTML 不进 v.Nu); 两种形态都算 v.Nu 增量闸门仍在位。
    vnu_forms = ("--vnu --strict <changed:**/*.html>", "--vnu --strict --skip-meta-only <changed:**/*.html>")
    assert any(form in gate_cfg for form in vnu_forms), "v.Nu 增量闸门行缺失"
    assert "kb.html-audit" in kb_cfg, "kb.html-audit 巡检任务缺失"


def test_html_vnu_meta_only_normalization_folds_stamp_and_time() -> None:
    """全库改名适配的归一判据: 旧/新路径与补分前后归一后必须逐字相同。

    这条只测纯函数 (不触发 git 子进程) —— 保证默认调用 check_html 的用例不受
    sidefx 台账影响; 真正的 git diff 判据只在闸门显式 --skip-meta-only 时跑。
    """
    m = _check_html()
    old = '<meta name="doc-refs" content="memory-bank/tasks/26-10-05-backup.md">'
    new = '<meta name="doc-refs" content="memory-bank/tasks/26-10-05-0416-backup.md">'
    assert m._META_ONLY_LINE_RE.match(old) and m._META_ONLY_LINE_RE.match(new)
    assert m._normalize_path_only(old) == m._normalize_path_only(new)

    body_old = '<p>见 <a href="../tasks/26-10-05-backup.md">tasks · 26-10-05-backup</a></p>'
    body_new = '<p>见 <a href="../tasks/26-10-05-0416-backup.md">tasks · 26-10-05-backup</a></p>'
    assert m._normalize_path_only(body_old) == m._normalize_path_only(body_new)

    # 正文实质改动仍必须留下差异 —— 豁免不能放宽到任意正文编辑
    real_change = '<p>见 <a href="../tasks/26-10-05-0416-backup.md">tasks · 完全不同的说法</a></p>'
    assert m._normalize_path_only(body_old) != m._normalize_path_only(real_change)


def test_html_vnu_meta_only_skip_is_opt_in() -> None:
    """默认关闭: kb.html-audit / 手工 --vnu 不得静默跳过任何 HTML。"""
    m = _check_html()
    import inspect

    sig = inspect.signature(m.run_vnu)
    assert sig.parameters["skip_meta_only"].default is False, "meta-only 豁免必须显式开启"
    assert "--skip-meta-only" in (ROOT / ".commands" / "my-commit-flow" /
                                  ".my-commit-flow.toml").read_text(encoding="utf-8"), "闸门必须显式带该开关才生效"


def test_html_vnu_main_wires_skip_flag_and_stable_base(tmp_path, monkeypatch) -> None:
    """main 解析 --skip-meta-only 必须传到 run_vnu; diff 基线两轮钉成同一提交。"""
    m = _check_html()
    seen: dict[str, object] = {}

    def fake_run_vnu(files, root, strict, java, *, skip_meta_only=False):
        seen["skip"] = skip_meta_only
        seen["files"] = files
        return 0

    monkeypatch.setattr(m, "run_vnu", fake_run_vnu)
    html = tmp_path / "a.html"
    html.write_text("<html></html>", encoding="utf-8")
    m.set_root(tmp_path) if hasattr(m, "set_root") else None
    assert m.main(["--vnu", "--strict", "--skip-meta-only", str(html)]) == 0
    assert seen["skip"] is True, "闸门带开关时 main 必须传给 run_vnu, 否则豁免空转"
    assert m.main(["--vnu", "--strict", str(html)]) == 0
    assert seen["skip"] is False, "不带开关时不得豁免"

    # diff 基线: 环境变量优先, 缺省 HEAD; 非提交哈希形态不认(防注入)
    monkeypatch.setenv("COMMIT_FLOW_GATE_BASE", "")
    seen_argv: list[list[str]] = []

    class _Proc:
        returncode = 0
        stdout = ""
        stderr = ""

    def fake_run(argv, **kwargs):
        seen_argv.append(list(argv))
        return _Proc()

    monkeypatch.setattr(m.subprocess, "run", fake_run)
    assert m._meta_only_changes([html], tmp_path) == set()
    assert "HEAD" in seen_argv[-1], "未设基线时回落 HEAD"
    sha = "a" * 40
    monkeypatch.setenv("COMMIT_FLOW_GATE_BASE", sha)
    m._meta_only_changes([html], tmp_path)
    assert sha in seen_argv[-1], "复跑时钉成提交前基线, 与首轮同一份 diff"
    monkeypatch.setenv("COMMIT_FLOW_GATE_BASE", "--output=/tmp/pwned")
    m._meta_only_changes([html], tmp_path)
    assert "HEAD" in seen_argv[-1], "非法基线(尤其 - 开头)不得进 git argv, 回落 HEAD"


def test_html_meta_only_changes_pairs_diff_and_fails_closed(tmp_path, monkeypatch) -> None:
    """配对判据: 只有 meta / 纯路径平移的行才豁免; 正文实质改动与 git 失败都留在检查面。"""
    m = _check_html()
    root = tmp_path / "repo"
    a = root / "memory-bank" / "a.html"
    b = root / "memory-bank" / "b.html"
    a.parent.mkdir(parents=True)
    a.write_text("<html></html>", encoding="utf-8")
    b.write_text("<html></html>", encoding="utf-8")

    class _Proc:
        returncode = 0
        stderr = ""
        stdout = (
            "diff --git a/memory-bank/a.html b/memory-bank/a.html\n"
            "--- a/memory-bank/a.html\n"
            "+++ b/memory-bank/a.html\n"
            "@@ -1 +1 @@\n"
            "-<meta name=\"doc-refs\" content=\"memory-bank/tasks/26-10-05-x.md\">\n"
            "+<meta name=\"doc-refs\" content=\"memory-bank/tasks/26-10-05-0416-x.md\">\n"
            "diff --git a/memory-bank/b.html b/memory-bank/b.html\n"
            "--- a/memory-bank/b.html\n"
            "+++ b/memory-bank/b.html\n"
            "@@ -1 +1 @@\n"
            "-<p>原文</p>\n"
            "+<p>改了说法</p>\n"
        )

    monkeypatch.setattr(m.subprocess, "run", lambda *a, **kw: _Proc())
    safe = m._meta_only_changes([a, b], root)
    assert safe == {a}, f"只改 meta 的 HTML 才豁免, 正文改了的必须在检查面: {safe}"

    class _Fail:
        returncode = 1
        stderr = "fatal"
        stdout = ""

    monkeypatch.setattr(m.subprocess, "run", lambda *a, **kw: _Fail())
    assert m._meta_only_changes([a, b], root) == set(), "git diff 读失败 => 不豁免, fail-closed"


def test_html_vnu_skips_vue_template_fragments(tmp_path) -> None:
    """v.Nu 校验的是 HTML 文档语义; `shared/tpl/` 下的 Vue 模板**分片**先摘掉 (摘掉要可见)。

    2026-11-02 首次提交改分片实测: `static/shared/tpl/overlays.html` 的 `v-if` / `@click` /
    `:class` 被 v.Nu 逐条判 `Attribute "…" not allowed` (22 条), 全批只有这一类 —— 范畴错误,
    不是缺陷; 同批 `fx/showcase.html` 零 error, 说明网本身是好的。判据只认路径 (tpl-manifest
    的家), 不用"内容含 v- 就跳过" —— 那会把真正写坏属性名的页面一起放过。皮肤壳
    `static/<皮肤>/index.html` 的内联 `<div id="app">` 是 Vue 根模板, 同一类范畴错误由
    `is_webui_skin_shell` 按路径摘除。
    全被摘掉时不得触碰 java / vnu.jar (不下载、不装 JDK 也能提交纯模板改动) —— 用不存在的
    可执行名证明根本没走到子进程。
    """
    m = _check_html()
    root = tmp_path / "repo"
    tpl = root / "src" / "auto_qb" / "webui" / "static" / "shared" / "tpl" / "overlays.html"
    tpl.parent.mkdir(parents=True)
    tpl.write_text('<div :class="x" v-if="y">a</div>', encoding="utf-8")
    page = root / "src" / "auto_qb" / "webui" / "static" / "fx" / "showcase.html"
    page.parent.mkdir(parents=True)
    page.write_text("<html><body><p>ok</p></body></html>", encoding="utf-8")

    shell = root / "src" / "auto_qb" / "webui" / "static" / "prism" / "index.html"
    shell.parent.mkdir(parents=True)
    shell.write_text('<div id="app"><form v-else>a</form></div>', encoding="utf-8")

    assert m.is_vue_template_fragment(tpl, root), "tpl 分片未被认出 —— v.Nu 会整批误报"
    assert not m.is_vue_template_fragment(page, root), "普通页面被误判成分片 —— 真错误会被放行"
    assert m.is_webui_skin_shell(shell, root), "皮肤壳内联根模板未被认出 —— v.Nu 会整批误报"
    assert not m.is_webui_skin_shell(page, root), "普通页面被误判成皮肤壳 —— 真错误会被放行"
    assert not m.is_webui_skin_shell(tpl, root), "tpl 分片被误判成皮肤壳 —— 该走 tpl 判据"
    assert m.run_vnu([tpl, shell], root, True,
                     "java-does-not-exist") == 0, ("全是 Vue 承载面时仍应 rc=0, 且不得调用 java (调用即抛/下载 jar)")


# ---------------------------------------------------------------- 成功静默分类收录守卫(计划 26-12-10-1112 第4步 / D6 D7)


def test_silent_success_classification_guide_is_single_point() -> None:
    """成功静默原则单点守阵: 四类判据 + fail-closed 句 + 两个引擎旗标在收录引导里, commands SKILL.md 与
    AGENTS.md 不得复制同一张表(它们余量极小, 也不该成为第二张分类表), 且两份仍在上限内。
    """
    guide = (ROOT / ".agents/skills/commands/references/howto-add-command.md").read_text(encoding="utf-8")
    for token in (
        "成功静默分类",
        "信息类",
        "过程型",
        "交付语句型",
        "pytest",
        "分类缺失不猜默认值",
        "--show-pass",
        "--show-zero",
        "silent_success",
        "quiet_ok",
    ):
        assert token in guide, f"收录引导缺成功静默分类要素: {token}"
    for path in (ROOT / ".agents/skills/commands/SKILL.md", ROOT / "AGENTS.md"):
        text = path.read_text(encoding="utf-8")
        assert "成功静默分类" not in text and "交付语句型" not in text, (f"分类原则只能单点在 howto-add-command.md, 不得复制进 {path.name} (D6)")
    assert len((ROOT / ".agents/skills/commands/SKILL.md").read_text(encoding="utf-8")) <= 3000
    assert len((ROOT / "AGENTS.md").read_text(encoding="utf-8")) <= 5100
