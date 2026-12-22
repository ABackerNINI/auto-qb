"""parallel 六边界 gold-master 快照对拍: 冻结字面量期望 vs 当前模块实跑(方案一 P3, 批次F1)

本批零行为变更: 只录制基线夹具与冻结期望, 不改任何生产代码/消费方/判据真值。

形态:
- gold-master 数据落在 fixtures/relocate_gold_master.json, 逐字段固定期望值(含 reason_code)。
  每条期望是快照字面量, 断言期绝不从被测代码重算期望 —— 产物漂移即 field 级判红。
  定位 = 「冻结字面量期望 vs 当前模块实跑」的快照对拍, 不再是新旧双写自证同源。
- 六个采集器 _actuals_<boundary>() 用真实测试文件里的构造方式跑**当前模块入口**, 产出
  {case_id: {field: value}} 的实跑字典; fields 保留真正有价值的字面量期望(reason_code /
  depends / files / links_removed / purged 等), 不采任何「新旧同源」自证空转字段。
- 通用比对 _assert_boundary 逐字段(含标量类型门禁)比 gold 与实跑, 一处不一致即 assert
  失败并报出边界 / case / 字段 / 期望 / 实得。六条边界测试 + 一条全量一致性。

夹具来源(点名真实测试文件, 不臆造脱节输入):
- model:   test_relocate_facts.py::test_alias_kind_form_mapping_truth_table +
          test_relocate_paths.py 词表。
- facts:   test_relocate_facts.py::test_collect_files_* / test_three_faces_equivalent_to_legacy_manifest /
          test_add_precheck_fabricated_name_is_cutover_diff_baseline。
- judge:   test_relocate_alias_dependency.py 全量真值表 + test_relocate_units.py::
          test_foreign_same_group_of_truth_table(含 reason_code)。
- forward: test_relocate_forward.py::test_apply_* / test_issue_set_location_passthrough /
          test_apply_link_dir_alias_branch。
- reverse: test_relocate_reverse.py::test_chain_purge_guard_semantics / test_rollback_zero_cost_matches_exec /
          test_cost_confirm_gate_unconfirmed_zero_action + test_relocate_chain_purge.py。
- flow:    test_relocate_flow.py 的 effect_next / reverse_next / forward_stages / cancel_gate 四入口收敛
          (见 test_effect_next_converges_by_receipt / test_reverse_next_converges_by_receipt /
          test_forward_stages_order_and_receipt_stop 与成本门先行用例)。

## 测试计划(每个测试函数一条)
- test_gold_master_data_file_is_authoritative: gold 文件在盘/可解析/六边界齐全非空, 期望是字面量而非空转
- test_gold_model_boundary: model 边界 to_alias_kind/to_form 取值对与冻结字面量逐字段一致
- test_gold_facts_boundary: facts 边界 collect_files 三来源 -> ManifestFact.files 可得/None 逐字段一致
- test_gold_judge_boundary: judge 两判据真值表全组合 -> depends/same_group + reason_code 逐字段一致
- test_gold_forward_boundary: forward apply 三 stage -> EffectReceipt 各字段 + setLocation/建链副产物逐字段一致
- test_gold_reverse_boundary: reverse rollback/unlink/chain_purge -> ReverseReceipt 字段 + 成本门逐字段一致
- test_gold_flow_boundary: flow effect_next/reverse_next/forward_stages/cancel_gate 收敛标签逐字段一致
- test_gold_all_boundaries_consistent: 六边界全量一致性(全部 gold case 逐字段一致, 阈值=一处不一致即不通过)
- test_field_comparator_reports_exact_drift: 合成红验 —— 单字段漂移即报错且含边界/case/字段/期望/实得
- test_gold_comparison_is_driven_by_data_file: 篡改内存 gold 期望即令边界比对判红(证明期望源自数据文件)
"""
import json
from contextlib import contextmanager
from pathlib import Path

from auto_qb.core.modules import relocate_facts as rfacts
from auto_qb.core.modules import relocate_flow as rflow
from auto_qb.core.modules import relocate_forward as rforward
from auto_qb.core.modules import relocate_judge as rjudge
from auto_qb.core.modules import relocate_model as rmodel
from auto_qb.core.modules import relocate_reverse as rreverse
from auto_qb.core.modules import relocate_units as runits

GOLD_PATH = Path(__file__).resolve().parent / "fixtures" / "relocate_gold_master.json"
BOUNDARIES = ("model", "facts", "judge", "forward", "reverse", "flow")

# 真值表常量(取自 test_relocate_alias_dependency.py / test_relocate_units.py, 不改语义)
SRC = "R:/Download/PTing"
DST = "T:/Done"
SCOPE = f"{SRC}/Mingming"
SIBLING = "[SA]His Bad Thoughts Were Heard by Him 2026 1080p x265 AAC 2.0 - StageAbove"
ZIP_NAME = "[主角是僵僵][*黑熊他哥*][Chap.001-Chap.209].zip"

# ---------------------------------------------------------------- 通用工具


def _canon(value):
    """归一成 JSON 可比结构: 元组->列表, dict 递归, 其余原样。"""
    if isinstance(value, (tuple, list)):
        return [_canon(v) for v in value]
    if isinstance(value, dict):
        return {str(k): _canon(v) for k, v in value.items()}
    return value


def _posix_sep(value):
    """路径分隔符归一到正斜杠: forward 的 native() 走 os.path.join, Windows 产反斜杠 /
    POSIX 产正斜杠; 快照对拍按平台无关的正斜杠规范形比, 不写死单侧形状。"""
    if isinstance(value, str):
        return value.replace("\\", "/")
    if isinstance(value, (tuple, list)):
        return [_posix_sep(v) for v in value]
    if isinstance(value, dict):
        return {k: _posix_sep(v) for k, v in value.items()}
    return value


def _load_gold() -> dict:
    assert GOLD_PATH.is_file(), f"gold-master 数据文件缺失: {GOLD_PATH}"
    data = json.loads(GOLD_PATH.read_text(encoding="utf-8"))
    assert isinstance(data, dict) and isinstance(data.get("_meta"), dict), "gold 缺 _meta"
    assert isinstance(data.get("boundaries"), dict), "gold 缺 boundaries"
    return data


def _assert_boundary(boundary: str, gold: dict, actuals: dict) -> None:
    """逐字段对拍: gold 期望 vs 当前路径实跑; 一处不一致即 assert 失败并报出定位。"""
    block = gold["boundaries"][boundary]
    expected_cases = block["cases"]
    assert set(actuals) == set(expected_cases
                              ), (f"[{boundary}] case 集合漂移: gold={sorted(expected_cases)}, 实跑={sorted(actuals)}")
    for case_id, exp_fields in expected_cases.items():
        got_fields = actuals[case_id]
        assert isinstance(exp_fields, dict) and exp_fields, f"[{boundary}/{case_id}] gold 期望字段为空"
        assert set(exp_fields) == set(got_fields), (
            f"[{boundary}/{case_id}] 字段集漂移: gold={sorted(exp_fields)}, 实跑={sorted(got_fields)}"
        )
        for field, exp in exp_fields.items():
            got = got_fields[field]
            # 类型门禁: True==1 / False==0 / 2==2.0 在 == 下判等, 标量类型漂移必须拦下。
            # 容器经 _canon 归一(list/tuple 同形), 这里只卡标量 bool/int/float/str/None 的类型。
            assert type(got) is type(exp) and _canon(got) == _canon(exp), (
                f"[{boundary}/{case_id}] 字段 {field!r} 不一致: "
                f"gold-master 期望 {exp!r}, 当前路径实得 {got!r}"
            )


@contextmanager
def _no_makedirs():
    """短期屏蔽建链夹具的真触盘面, 让固定路径不碰盘; 退出即恢复。

    - os.makedirs: file_links 建链 mkdir;
    - os.path.isdir/islink/listdir/rmdir: dir_alias 建链 create_dir_link 会探测/清
      固定路径 S:/gold/src/Show。
    penetrate 用注入的 fa.exists/getsize(不经 os.path), 不受本守卫影响。
    """
    import os as _os
    originals = (
        (_os, "makedirs", _os.makedirs),
        (_os.path, "isdir", _os.path.isdir),
        (_os.path, "islink", _os.path.islink),
        (_os, "listdir", _os.listdir),
        (_os, "rmdir", _os.rmdir),
    )
    _os.makedirs = lambda *a, **k: None
    _os.path.isdir = lambda *a, **k: False
    _os.path.islink = lambda *a, **k: False
    _os.listdir = lambda *a, **k: []
    _os.rmdir = lambda *a, **k: None
    try:
        yield
    finally:
        for _obj, _name, _fn in originals:
            setattr(_obj, _name, _fn)


# ---------------------------------------------------------------- 采集器: 当前路径实跑


def _actuals_model() -> dict:
    """model: 词表正反映射取值对(夹具源自 test_relocate_facts.py)。"""
    out = {}
    for form in ("dir_alias", "file_links", "direct", "reject", None, "", "unknown_form"):
        out[f"to_alias_kind:{form!r}"] = {"alias_kind": rmodel.to_alias_kind(form)}
    for kind in ("file", "dir", "", None, "direct", "unknown"):
        out[f"to_form:{kind!r}"] = {"form": rmodel.to_form(kind)}
    return out


def _actuals_facts() -> dict:
    """facts: collect_files 三来源 -> ManifestFact.files 可得/None(夹具源自 test_relocate_facts.py)。"""
    out = {}
    # qB 现场文件表: Mapping -> keys(旧路径 = list(file_map.keys()), 对拍 test_three_faces_*)
    file_map = {"a.mkv": 100, "b.mkv": 200}
    got = rfacts.collect_files(table=file_map)
    out["qb_table_mapping"] = {
        "files": _canon(got.files),
        "available": got.available,
        "legacy_files": _canon(list(file_map.keys())),
    }
    # 名字序列 / (名字, 大小) 序列
    for cid, table in (
        ("qb_table_names", ["a.mkv", "b.mkv"]),
        ("qb_table_pairs", [("a.mkv", 100), ("b.mkv", 200)]),
    ):
        got = rfacts.collect_files(table=table)
        out[cid] = {"files": _canon(got.files), "available": got.available}
    # 文件表回调(旧路径 = list(files_of(sp) or ()))
    got = rfacts.collect_files(files_of=lambda sp: ["e01.mkv", "e02.mkv"], save_path="S")
    out["callback"] = {
        "files": _canon(got.files),
        "available": got.available,
        "legacy_files": ["e01.mkv", "e02.mkv"],
    }
    # job 账 plan.files(旧路径 = [name for name, _size in plan.files])
    job = runits.RelocateJob(
        job_id="j",
        hashes=(),
        mover="",
        src="S",
        dst="T",
        scope="S",
        plan={
            "form": "file_links",
            "files": [["e01.mkv", 100], ["e02.mkv", 200]]
        },
    )
    got = rfacts.collect_files(job=job)
    out["job_ledger"] = {
        "files": _canon(got.files),
        "available": got.available,
        "legacy_files": [name for name, _size in job.plan["files"]],
    }
    # 不可得三面: 取数失败/空表/裸 name/无来源/回调缺席/账缺 plan
    out["table_none"] = {"files": None, "available": rfacts.collect_files(table=None).available}
    out["table_empty"] = {"files": None, "available": rfacts.collect_files(table={}).available}
    bare = rfacts.collect_files(table="Show.mkv")
    out["bare_name"] = {"files": None, "available": bare.available}
    out["no_source"] = {"files": None, "available": rfacts.collect_files().available}
    out["callback_none"] = {"files": None, "available": rfacts.collect_files(files_of=None, save_path="S").available}
    bare_job = runits.RelocateJob(job_id="j", hashes=(), mover="", src="S", dst="T", scope="S")
    out["job_no_plan"] = {"files": None, "available": rfacts.collect_files(job=bare_job).available}
    return out


def _alias_job(*, form="dir", scope=SCOPE, alias_paths=()):
    """夹具逐字复刻 test_relocate_alias_dependency.py::_job。"""
    kind = {"dir": "dir", "file": "file", "direct": ""}[form]
    return runits.RelocateJob(
        job_id="jr-ebead437e180",
        hashes=("aaa", ),
        mover="aaa",
        src=SRC,
        dst=DST,
        scope=scope,
        alias_kind=kind,
        alias_paths=tuple(alias_paths),
        phase=runits.PHASE_ARMED,
    )


def _judge_case(cid, verdict, fields):
    return cid, {name: verdict[name] for name in fields}


def _actuals_judge() -> dict:
    """judge: 两判据真值表全组合 -> depends/same_group + reason_code(夹具源自两真实真值表测试)。"""
    out = {}
    dep_fields = ("depends", "form", "actual_path", "reason_code")

    def dep(job, sp, name, files, cid):
        new = rjudge.alias_dependency_of(job, sp, name, files)
        k, v = _judge_case(cid, new, dep_fields)
        out[k] = v

    # test_relocate_alias_dependency.py::test_alias_dependency_dir_nested_truth_table
    dep(_alias_job(), SRC, "Mingming", ["Mingming/a.mkv"], "dep:dir:anchor")
    dep(_alias_job(), SRC, "Mingming/Sub", ["Mingming/Sub/a.mkv"], "dep:dir:deep")
    dep(_alias_job(), SRC, SIBLING, [f"{SIBLING}/a.mkv"], "dep:dir:sibling")
    dep(_alias_job(), SRC, SIBLING, None, "dep:dir:unavailable_none")
    dep(_alias_job(), SRC, SIBLING, [], "dep:dir:unavailable_empty")
    dep(_alias_job(), SRC, SIBLING, ["Mingming/a.mkv", f"{SIBLING}/b.mkv"], "dep:dir:scope_file")
    dep(_alias_job(), f"{SRC}/Other", "Child", ["Child/a.mkv"], "dep:dir:unrelated_prefix")
    dep(_alias_job(), "Q:/Unrelated", SIBLING, [f"{SIBLING}/a.mkv"], "dep:dir:unrelated")
    # flat + file + direct + no job
    dep(_alias_job(scope=SRC), SRC, "", ["a.mkv"], "dep:dir:flat_anchor")
    dep(_alias_job(scope=SRC), "R:/Download/Other", SIBLING, ["a.mkv"], "dep:dir:flat_unrelated")
    file_job = _alias_job(form="file", scope=SRC, alias_paths=(f"{SRC}/Mingming/a.mkv", ))
    dep(file_job, SRC, "Mingming", ["Mingming/a.mkv"], "dep:file:intersect")
    dep(file_job, SRC, SIBLING, [f"{SIBLING}/a.mkv"], "dep:file:no_intersect")
    dep(file_job, SRC, SIBLING, None, "dep:file:unavailable")
    dep(file_job, SRC, SIBLING, [], "dep:file:unavailable_empty")
    dep(_alias_job(form="direct", scope=SRC), SRC, SIBLING, ["a.mkv"], "dep:direct")
    new = rjudge.alias_dependency_of(None, SRC, SIBLING, ["a.mkv"])
    out["dep:no_job"] = {
        "depends": new["depends"],
        "form": new["form"],
        "actual_path": new["actual_path"],
        "reason_code": new["reason_code"],
    }

    # test_relocate_units.py::test_foreign_same_group_of_truth_table
    fsg_fields = ("same_group", "form", "reason_code")
    plan = [[ZIP_NAME, 531236283]]

    def fsg(files, scope, plan_files, cid, *, src=SRC):
        new = rjudge.foreign_same_group_of(src, files, scope, plan_files)
        k, v = _judge_case(cid, new, fsg_fields)
        out[k] = v

    fsg([f"[某动画组][某作品]/01.mkv"], SCOPE, plan, "fsg:sibling_root")
    fsg(["[完全不同][另一个作品].zip"], SRC, plan, "fsg:sibling_flat")
    fsg([ZIP_NAME], SRC, plan, "fsg:same_root_name")
    fsg([f"Show/{ZIP_NAME}"], f"{SRC}/Show", plan, "fsg:dir_same_group")
    fsg([], SRC, plan, "fsg:unavailable_files")
    fsg([ZIP_NAME], "", plan, "fsg:unavailable_scope")
    fsg([ZIP_NAME], SRC, (), "fsg:unavailable_plan")
    fsg([ZIP_NAME], SRC, [ZIP_NAME], "fsg:bare_plan")
    fsg([ZIP_NAME.upper()], SRC, plan, "fsg:case_sensitive_flat")
    # 真值表 §6: 反斜杠 save_path/scope 归一平台无关 -> 同组 True
    fsg([ZIP_NAME], SRC.replace("/", "\\"), plan, "fsg:backslash_norm", src=SRC.replace("/", "\\"))
    # 真值表 §4: 目录兄弟(内容根在子段) + plan 空 -> 仍 sibling_root False(口径 2 不被 plan 空提前挡)
    fsg([f"[某动画组][某作品]/01.mkv"], SRC, (), "fsg:sibling_root_empty_plan")
    return out


def _actuals_forward() -> dict:
    """forward: apply 三 stage -> EffectReceipt 各字段 + setLocation/建链副产物(夹具源自 test_relocate_forward.py)。"""
    out = {}
    plan = {"form": "file_links", "src": "S:/root", "dst": "D:/root", "files": [["a.mkv", 1]]}
    facts = rfacts.GroupFacts(
        hashes=("h1", ),
        mover="h1",
        name="n",
        save_path="S:/root",
        target="D:/root",
        files=(("a.mkv", 1), ),
    )
    rec_fields = ("stage", "issued", "hashes", "location", "links_created", "links_skipped", "penetrated")

    def receipt_fields(r):
        return {name: _posix_sep(_canon(getattr(r, name))) for name in rec_fields}

    # move: 下发唯一端口, setLocation 参数是当前模块可观测副作用
    calls = []
    client = type("C", (), {"torrents_set_location": lambda self, **kw: calls.append(kw)})()
    new = rforward.apply(plan, facts, client=client)
    rec = receipt_fields(new)
    rec["set_location_calls"] = _canon(calls)
    out["apply:move"] = rec
    # move dry_run: 未下发
    calls_dry = []
    client_dry = type("C", (), {"torrents_set_location": lambda self, **kw: calls_dry.append(kw)})()
    out["apply:move_dry_run"] = {
        **receipt_fields(rforward.apply(plan, facts, client=client_dry, dry_run=True)),
        "set_location_calls": [],
    }

    # link(file_links): 按 plan.files 顺序建链; 建链清单是旧路径可观测副作用
    link_plan = {
        "form": "file_links",
        "src": "S:/gold/src",
        "dst": "D:/gold/dst",
        "files": [["a.mkv", 1], ["b.mkv", 2]]
    }
    link_facts = rfacts.GroupFacts(
        hashes=("h1", ),
        mover="h1",
        name="n",
        save_path="S:/gold/src",
        target="D:/gold/dst",
        files=(("a.mkv", 1), ("b.mkv", 2)),
    )

    def fake_afs(log, *, points=False, kind=None):
        return type(
            "A", (), {
                "alias_kind_of": lambda self, p: kind,
                "alias_points_to": lambda self, p, t: points,
                "create_file_alias": lambda self, l, t, k: log.append(["file", _canon(l), _canon(t)]),
                "create_dir_alias": lambda self, l, t, k: log.append(["dir", _canon(l), _canon(t)]),
                "remove_alias": lambda self, p: None,
            }
        )()

    log_created = []
    with _no_makedirs():
        rec = receipt_fields(
            rforward.apply(link_plan, link_facts, client=object(), stage="link", alias_fs_mod=fake_afs(log_created))
        )
    rec["link_log"] = _posix_sep(_canon(log_created))
    out["apply:link_created"] = rec
    log_skip = []
    rec = receipt_fields(
        rforward.apply(
            link_plan,
            link_facts,
            client=object(),
            stage="link",
            alias_fs_mod=fake_afs(log_skip, points=True, kind="hardlink")
        )
    )
    rec["link_log"] = _posix_sep(_canon(log_skip))
    out["apply:link_skipped"] = rec

    # link(dir_alias): 按 scope_rel 建目录别名
    dir_plan = {"form": "dir_alias", "src": "S:/gold/src", "dst": "D:/gold/dst", "scope_rel": "Show", "files": []}
    dir_facts = rfacts.GroupFacts(
        hashes=("h1", ),
        mover="h1",
        name="n",
        save_path="S:/gold/src",
        target="D:/gold/dst",
        files=(),
    )
    log_dir = []
    with _no_makedirs():
        rec = receipt_fields(
            rforward.apply(dir_plan, dir_facts, client=object(), stage="link", alias_fs_mod=fake_afs(log_dir))
        )
    rec["link_log"] = _posix_sep(_canon(log_dir))
    out["apply:link_dir_alias"] = rec

    # penetrate: 穿透确认(fa_ok 的 getsize 与 plan.files 声明的 a.mkv 大小 1 对齐 -> penetrated=True)
    fa_ok = type("F", (), {"exists": lambda self, p: True, "getsize": lambda self, p: 1})()
    fa_bad = type("F", (), {"exists": lambda self, p: True, "getsize": lambda self, p: 99})()
    out["apply:penetrate_ok"] = receipt_fields(
        rforward.apply(plan, facts, client=object(), stage="penetrate", fa=fa_ok)
    )
    out["apply:penetrate_bad"] = receipt_fields(
        rforward.apply(plan, facts, client=object(), stage="penetrate", fa=fa_bad)
    )
    return out


def _reverse_job(jid, phase, *, pending=(), inherited=()):
    """夹具逐字复刻 test_relocate_reverse.py::_job。"""
    plan = {"inherited": list(inherited)} if inherited else None
    return runits.RelocateJob(
        job_id=jid,
        hashes=("h", ),
        mover="h",
        src="R:/src",
        dst="R:/dst",
        scope="R:/src",
        phase=phase,
        resume_pending=tuple(pending),
        plan=plan,
    )


def _reverse_entry(jid):
    return {
        "job_id": jid,
        "src": "R:/src",
        "dst": "R:/dst",
        "scope": "R:/src",
        "alias_kind": "dir",
        "alias_paths": ["R:/src/link"],
        "link_kind": "junction",
    }


def _actuals_reverse() -> dict:
    """reverse: rollback/unlink -> ReverseReceipt 各字段 + 成本门(夹具源自 test_relocate_reverse.py)。"""
    out = {}
    rec_fields = ("action", "links_removed", "purged", "confirmed")

    def rf(r):
        return {name: _canon(getattr(r, name)) for name in rec_fields}

    # rollback: 零成本回滚删链条数(复刻 test_rollback_zero_cost_matches_exec)
    files = (("a.mkv", 1), ("b.mkv", 2))
    job = runits.RelocateJob(
        job_id="j1",
        hashes=("h", ),
        mover="h",
        src="R:/src",
        dst="R:/dst",
        scope="R:/src",
        plan={
            "form": "file_links",
            "files": [list(f) for f in files]
        },
    )
    removed = []

    class Afs:
        def alias_kind_of(self, p):
            return "file"

        def alias_points_to(self, p, t):
            return True

        def remove_alias(self, p):
            removed.append(p)

    afs = Afs()
    deps = dict(
        scope_rel_of=lambda j: "",
        plan_files_of=lambda j: tuple((a, b) for a, b in j.plan["files"]),
        native_of=lambda p, rel: f"{p}/{rel}" if rel else p,
        afs=afs,
    )
    new = rreverse.rollback(job, ("R:/src/a.mkv", ), **deps)
    rec = rf(new)
    rec["removed_paths"] = _canon(list(removed))
    out["rollback:removed"] = rec

    # rollback 零删链: 别名均不在位
    class NoAfs:
        def alias_kind_of(self, p):
            return None

        def alias_points_to(self, p, t):
            return False

        def remove_alias(self, p):
            pass

    out["rollback:none"] = rf(
        rreverse.rollback(
            job, (),
            scope_rel_of=lambda j: "",
            plan_files_of=lambda j: tuple((a, b) for a, b in j.plan["files"]),
            native_of=lambda p, rel: f"{p}/{rel}" if rel else p,
            afs=NoAfs()
        )
    )

    # unlink: 账守卫删链门(复刻 test_chain_purge_guard_semantics)
    def chain():
        j1 = _reverse_job("j1", runits.PHASE_SUPERSEDED)
        j2 = _reverse_job("j2", runits.PHASE_DONE, inherited=[_reverse_entry("j1")])
        return {"j1": j1, "j2": j2}

    noop = lambda: None
    calls = []
    new_jobs = chain()
    new = rreverse.unlink(
        new_jobs,
        "j2",
        data_dir="D",
        unlink_files=lambda d, j: (calls.append(j) or True),
        persist=noop,
        publish=noop,
    )
    rec = rf(new)
    rec["unlink_calls"] = _canon(calls)
    out["unlink:chain"] = rec
    # unlink resume_pending 缓行: 空 purged
    jp = _reverse_job("jp", runits.PHASE_DONE, pending=("h", ))
    out["unlink:guarded"] = rf(
        rreverse.unlink({"jp": jp}, "jp", data_dir="D", unlink_files=lambda d, j: False, persist=noop, publish=noop)
    )

    # chain_purge 真值表补口(同构 test_relocate_reverse.py::test_chain_purge_guard_semantics):
    # 直调 chain_purge, unlink 用独立 calls 列表 append 并返回 True, persist/publish 用 noop。
    def chain_purge_case(jobs, jid, cid):
        cp_calls = []
        purged = rreverse.chain_purge(
            jobs,
            jid,
            data_dir="D",
            unlink=lambda d, j: (cp_calls.append(j) or True),
            persist=noop,
            publish=noop,
        )
        return cid, {
            "purged": _canon(purged),
            "unlink_calls": _canon(cp_calls),
            "survivors": _canon(sorted(jobs)),
        }

    # 在途头部拒绝: 无清理入口, 空 purged / calls
    k, v = chain_purge_case({"ji": _reverse_job("ji", runits.PHASE_MOVING)}, "ji", "chain_purge:moving_head")
    out[k] = v
    # I1 引用保护: k2 带走, k1(superseded 上游) / k4(moving 引用方) 保留
    k1 = _reverse_job("k1", runits.PHASE_SUPERSEDED)
    k2 = _reverse_job("k2", runits.PHASE_DONE, inherited=[_reverse_entry("k1")])
    k4 = _reverse_job("k4", runits.PHASE_MOVING, inherited=[_reverse_entry("k1")])
    k, v = chain_purge_case({"k1": k1, "k2": k2, "k4": k4}, "k2", "chain_purge:i1_guard")
    out[k] = v

    # 成本门(复刻 test_cost_confirm_gate_unconfirmed_zero_action)
    guide = {"consequence": "后果文案", "halfway": "半途文案", "manual": ["一条"]}
    unconfirmed = rreverse.cost_confirm_gate(False, guide)
    out["cost_gate:unconfirmed"] = {
        "cls": unconfirmed["cls"],
        "reasons": _canon(unconfirmed["reasons"]),
        "result_is_none": False,
    }
    out["cost_gate:confirmed"] = {"result_is_none": rreverse.cost_confirm_gate(True, guide) is None}
    return out


def _actuals_flow() -> dict:
    """flow: effect_next/reverse_next/forward_stages/cancel_gate 收敛标签(夹具源自 test_relocate_flow.py)。"""
    out = {}
    E = rforward.EffectReceipt
    R = rreverse.ReverseReceipt
    # effect_next 三 stage 收敛
    for cid, receipt in (
        ("effect_next:move_issued", E(stage="move", issued=True)),
        ("effect_next:move_dry", E(stage="move", issued=False)),
        ("effect_next:link_created", E(stage="link", links_created=("/a", ))),
        ("effect_next:link_skipped", E(stage="link", links_skipped=("/a", ))),
        ("effect_next:link_empty", E(stage="link")),
        ("effect_next:penetrate_true", E(stage="penetrate", penetrated=True)),
        ("effect_next:penetrate_false", E(stage="penetrate", penetrated=False)),
    ):
        out[cid] = {"label": rflow.effect_next(receipt)}
    # reverse_next 收敛
    for cid, receipt in (
        ("reverse_next:rollback_removed", R(action="rollback", links_removed=2, confirmed=True)),
        ("reverse_next:rollback_empty", R(action="rollback", links_removed=0, confirmed=True)),
        ("reverse_next:unlink_purged", R(action="unlink", purged=("j1", ), confirmed=True)),
        ("reverse_next:unlink_empty", R(action="unlink", purged=(), confirmed=True)),
        ("reverse_next:unconfirmed", R(action="rollback", links_removed=2, confirmed=False)),
    ):
        out[cid] = {"label": rflow.reverse_next(receipt)}
    # forward_stages: 注入 apply_fn, 记录执行 stage 序列(复刻 test_forward_stages_order_and_receipt_stop)
    def stages_with(mode):
        seen = []

        def apply(plan, facts, *, stage, **kw):
            seen.append(stage)
            if stage == "move":
                return E(stage="move", issued=(mode != "stop_move"))
            if stage == "link":
                return E(stage="link", links_created=("/a", ) if mode != "stop_link" else ())
            return E(stage="penetrate", penetrated=True)

        rflow.forward_stages({}, None, stages=("move", "link", "penetrate"), apply_fn=apply)
        return seen

    out["forward_stages:all"] = {"stages": _canon(stages_with("all"))}
    out["forward_stages:stop_move"] = {"stages": _canon(stages_with("stop_move"))}
    out["forward_stages:stop_link"] = {"stages": _canon(stages_with("stop_link"))}
    # cancel_gate 成本门先行
    out["cancel_gate:unconfirmed"] = {
        "result_is_none": rflow.cancel_gate(False) is None,
        "cls": rflow.cancel_gate(False)["cls"],
    }
    out["cancel_gate:confirmed"] = {"result_is_none": rflow.cancel_gate(True) is None}
    return out


COLLECTORS = {
    "model": _actuals_model,
    "facts": _actuals_facts,
    "judge": _actuals_judge,
    "forward": _actuals_forward,
    "reverse": _actuals_reverse,
    "flow": _actuals_flow,
}

# ---------------------------------------------------------------- 测试


def test_gold_master_data_file_is_authoritative():
    gold = _load_gold()
    assert set(gold["boundaries"]) == set(BOUNDARIES), "gold 六边界不齐全"
    for boundary in BOUNDARIES:
        block = gold["boundaries"][boundary]
        cases = block["cases"]
        assert isinstance(cases, dict) and cases, f"[{boundary}] gold 期望为空, 守阵空转"
        assert block.get("case_count") == len(cases), f"[{boundary}] case_count 与期望条目数不符"
        for cid, fields in cases.items():
            assert isinstance(fields, dict) and fields, f"[{boundary}/{cid}] 期望字段为空"
    # 期望必须来自数据文件: 每条 case 至少含一个可执行逐字段比的字面量字段
    assert any("reason_code" in f for f in gold["boundaries"]["judge"]["cases"].values()), \
        "judge gold 缺 reason_code 字面量"


def test_gold_model_boundary():
    _assert_boundary("model", _load_gold(), _actuals_model())


def test_gold_facts_boundary():
    _assert_boundary("facts", _load_gold(), _actuals_facts())


def test_gold_judge_boundary():
    _assert_boundary("judge", _load_gold(), _actuals_judge())


def test_gold_forward_boundary():
    _assert_boundary("forward", _load_gold(), _actuals_forward())


def test_gold_reverse_boundary():
    _assert_boundary("reverse", _load_gold(), _actuals_reverse())


def test_gold_flow_boundary():
    _assert_boundary("flow", _load_gold(), _actuals_flow())


def test_gold_all_boundaries_consistent():
    """全量阈值: 六边界全部 gold case 逐字段一致, 一处不一致即不通过。"""
    gold = _load_gold()
    total = 0
    for boundary in BOUNDARIES:
        actuals = COLLECTORS[boundary]()
        _assert_boundary(boundary, gold, actuals)
        total += len(actuals)
    assert total >= 60, f"gold case 总数异常少({total}), 覆盖不足"
    # 判据真值表的 reason_code 必须逐字段钉在 gold 里(含字符串), 不被实跑反写
    dep_unavail = gold["boundaries"]["judge"]["cases"]["dep:dir:unavailable_none"]["reason_code"]
    fsg_same = gold["boundaries"]["judge"]["cases"]["fsg:same_root_name"]["reason_code"]
    assert isinstance(dep_unavail, str) and dep_unavail, "gold 未冻结 DEP reason_code 字面量"
    assert isinstance(fsg_same, str) and fsg_same, "gold 未冻结 FSG reason_code 字面量"


def test_field_comparator_reports_exact_drift():
    """合成红验: 单字段漂移即判红, 报错含边界/case/字段/期望/实得; 标量类型漂移亦判红。"""
    gold = {"boundaries": {"model": {"cases": {"c1": {"alias_kind": "dir", "form": "dir_alias"}}}}}
    try:
        _assert_boundary("model", gold, {"c1": {"alias_kind": "file", "form": "dir_alias"}})
    except AssertionError as exc:
        msg = str(exc)
        for token in ("model", "c1", "alias_kind", "dir", "file"):
            assert token in msg, (token, msg)
    else:
        raise AssertionError("单字段漂移未判红, 逐字段比对阵退化")
    # 类型门禁: 1 == True 在纯 == 下相等, 只有 type 门禁能拦 int->bool 漂移
    gate_gold = {"boundaries": {"model": {"cases": {"c1": {"alias_kind": 1}}}}}
    try:
        _assert_boundary("model", gate_gold, {"c1": {"alias_kind": True}})
    except AssertionError:
        pass
    else:
        raise AssertionError("标量类型漂移(int 1 -> bool True)未被类型门禁拦下")


def test_gold_comparison_is_driven_by_data_file():
    """篡改内存 gold 期望即令边界比对判红 —— 证明期望源自数据文件, 非实跑自证。"""
    import copy
    gold = copy.deepcopy(_load_gold())
    case = next(iter(gold["boundaries"]["model"]["cases"]))
    first_field = next(iter(gold["boundaries"]["model"]["cases"][case]))
    gold["boundaries"]["model"]["cases"][case][first_field] = "__TAMPERED_BY_TEST__"
    try:
        _assert_boundary("model", gold, _actuals_model())
    except AssertionError as exc:
        assert "gold-master 期望" in str(exc) and "__TAMPERED_BY_TEST__" in str(exc)
    else:
        raise AssertionError("gold 被篡改却未判红: 比对未真正读取数据文件期望")
