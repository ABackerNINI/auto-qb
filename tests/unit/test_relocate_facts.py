"""relocate_facts 事实采集单点(方案一地基(1), 批次 A)单测

验证两条地基不变量:
1. model/facts 定义**搬移而非复制** —— units 再导出与 model/facts 是同一个类对象,
   isinstance / 构造 / 既有 import 路径全部不破; alias_kind<->form 真值表取值不动。
2. 清单可得性**显式表达** —— collect_files() 从三面来源(job 账 / qB 现场文件表 /
   文件表回调)产出 ManifestFact(files=真实元组 or None), 清单不可得显式 files=None,
   绝不把裸 name 伪造为 (name,) 单元素清单(那是把事实缺失伪装成清单可得)。

## 测试计划(每个测试函数一条)
- test_facts_classes_are_same_objects_across_modules: GroupFacts/AddFacts/RelocateJob/
  RelocateSnapshot 在 units 与 facts/model 是同一类对象(再导出非复制)
- test_alias_kind_form_mapping_truth_table: to_alias_kind/to_form 正反全词表 + 未知/空兜底,
  与历史四处字面量取值逐字一致
- test_mapping_single_point_used_by_units_and_exec: 函数对象同一性 + exec 两静态转换 +
  真正的语义对拍 —— plan.form 在场/alias_kind 缺失的历史账, alias_dependency_of 与
  scope_hit 两改写点取值逐字等于旧字面量字典(dir_alias/file_links/direct/未知四形)
- test_collect_files_from_qb_table: qB 现场文件表(Mapping/名字序列) -> 真实名字元组
- test_collect_files_unavailable_is_explicit_none: 取数失败/空表/裸 name -> files=None,
  available=False(三面一致, 不伪造 (name,))
- test_collect_files_from_callback_and_job_ledger: 文件表回调与 job 账 plan.files 两面
  复现真实清单, 回调缺席/账缺失 -> None
- test_three_faces_equivalent_to_legacy_manifest: 三面采集结果与旧手造清单语义逐项对齐
- test_add_precheck_fabricated_name_is_cutover_diff_baseline: units:1357 伪造 (name,) 调用
  点当前 verdict(含 reason_code) vs 显式 None 未来口径的差异基线(cutover 消费)
"""
from auto_qb.core.modules import relocate_exec as rex
from auto_qb.core.modules import relocate_facts as rf
from auto_qb.core.modules import relocate_model as rm
from auto_qb.core.modules import relocate_units as ru


def test_facts_classes_are_same_objects_across_modules():
    assert ru.GroupFacts is rf.GroupFacts
    assert ru.AddFacts is rf.AddFacts
    assert ru.RelocateJob is rm.RelocateJob
    assert ru.RelocateSnapshot is rm.RelocateSnapshot
    # 模块内只有 model/facts 定义一次类体; units 侧是再导出(通过 __module__ 反证未复制)
    assert rm.RelocateJob.__module__ == "auto_qb.core.modules.relocate_model"
    assert rf.GroupFacts.__module__ == "auto_qb.core.modules.relocate_facts"
    # 既有构造路径照旧可用
    job = ru.RelocateJob(job_id="j", hashes=(), mover="", src="S", dst="T", scope="S")
    assert job.phase == ru.PHASE_MOVING
    facts = ru.GroupFacts(hashes=(), mover="", name="n", save_path="S", target="T", files=(), jobs=(job, ))
    assert facts.jobs == (job, )
    assert ru.AddFacts(save_path="S", name="n", jobs=(job, )).jobs == (job, )


def test_alias_kind_form_mapping_truth_table():
    # form -> alias_kind(逐字等于 {"dir_alias": "dir", "file_links": "file"}.get(form, ""))
    assert rm.to_alias_kind("dir_alias") == "dir"
    assert rm.to_alias_kind("file_links") == "file"
    assert rm.to_alias_kind("direct") == ""
    assert rm.to_alias_kind("reject") == ""
    assert rm.to_alias_kind(None) == ""
    assert rm.to_alias_kind("") == ""
    # alias_kind -> form(逐字等于 {"file": FORM_FILE_LINKS, "dir": FORM_DIR_ALIAS}.get(..., FORM_DIRECT))
    assert rm.to_form("file") == rm.FORM_FILE_LINKS == "file_links"
    assert rm.to_form("dir") == rm.FORM_DIR_ALIAS == "dir_alias"
    assert rm.to_form("") == rm.FORM_DIRECT == "direct"
    assert rm.to_form(None) == rm.FORM_DIRECT
    assert rm.to_form("direct") == rm.FORM_DIRECT
    # 词表取值与 units 再导出同源
    assert (rm.FORM_DIRECT, rm.FORM_FILE_LINKS, rm.FORM_DIR_ALIAS, rm.FORM_REJECT) == \
        (ru.FORM_DIRECT, ru.FORM_FILE_LINKS, ru.FORM_DIR_ALIAS, ru.FORM_REJECT)


def test_mapping_single_point_used_by_units_and_exec():
    # units alias_dependency_of 消费的 to_alias_kind 与 model 同源
    assert ru.to_alias_kind is rm.to_alias_kind
    # exec 两个静态转换经单点, 返回与旧字面量一致
    assert rex.ExecMixin._alias_kind_of_form("file_links") == "file"
    assert rex.ExecMixin._alias_kind_of_form("dir_alias") == "dir"
    assert rex.ExecMixin._alias_kind_of_form("direct") == ""
    assert rex.ExecMixin._form_of_alias_kind("file") == "file_links"
    assert rex.ExecMixin._form_of_alias_kind("dir") == "dir_alias"
    assert rex.ExecMixin._form_of_alias_kind("") == "direct"

    # 真正的语义对拍: 构造 plan.form 在场但 alias_kind 缺失的历史账, 两个改写点都必须经
    # form 兜底走到与旧字面量字典逐字一致的结果(不是只比函数对象同一性)。
    old_literal = {"dir_alias": "dir", "file_links": "file"}  # 旧四处手写字面量(基线)
    src, scope = "R:/Download/Show", "R:/Download/Show/Inner"
    landing = scope + "/child.mkv"  # 严格落在 scope 内: dir 命中; file 需 landing==scope 故不命中
    files = ["Inner/child.mkv"]
    for form in ("dir_alias", "file_links", "direct", "unknown_form"):
        legacy = old_literal.get(form, "")
        expect_form = legacy if legacy in ("dir", "file") else "direct"
        job = ru.RelocateJob(
            job_id="j",
            hashes=("H", ),
            mover="",
            src=src,
            dst="T:/D",
            scope=scope,
            plan={"form": form},  # alias_kind 缺省 "" => 两处都走 form 兜底
        )
        verdict = ru.alias_dependency_of(job, src, "Inner/child.mkv", files)
        assert verdict["form"] == expect_form, (form, verdict)  # units:2164 改写点
        hit = job.scope_hit(src, landing, hashes=("H", ), files=files)
        assert hit is (legacy == "dir"), (form, hit)  # model:205 改写点


def test_collect_files_from_qb_table():
    # qB 现场文件表: Mapping -> keys 名字元组
    got = rf.collect_files(table={"a.mkv": 100, "b.mkv": 200})
    assert got.available is True
    assert set(got.files) == {"a.mkv", "b.mkv"}
    # 名字序列 -> 名字元组
    got = rf.collect_files(table=["a.mkv", "b.mkv"])
    assert got.files == ("a.mkv", "b.mkv")
    # (名字, 大小) 序列 -> 取名字
    got = rf.collect_files(table=[("a.mkv", 100), ("b.mkv", 200)])
    assert got.files == ("a.mkv", "b.mkv")


def test_collect_files_unavailable_is_explicit_none():
    # 取数失败(None) / 空表 / 裸 name 三面都显式 None, 绝不伪造 (name,)
    for kwargs in (
        {
            "table": None
        },
        {
            "table": {}
        },
        {
            "table": []
        },
        {
            "table": "Show.mkv"
        },  # 裸 name 不是清单
        {},  # 无任何来源
    ):
        got = rf.collect_files(**kwargs)
        assert got.files is None, kwargs
        assert got.available is False, kwargs
    # 显式反证: 绝不出现 (name,) 单元素清单
    assert rf.collect_files(table="Show.mkv").files != ("Show.mkv", )


def test_collect_files_from_callback_and_job_ledger():
    # 文件表回调面: files_of(save_path)
    got = rf.collect_files(files_of=lambda sp: ["e01.mkv", "e02.mkv"], save_path="S")
    assert got.files == ("e01.mkv", "e02.mkv")
    # 回调缺席 -> None
    assert rf.collect_files(files_of=None, save_path="S").files is None
    # job 账面: plan.files
    job = ru.RelocateJob(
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
    got = rf.collect_files(job=job)
    assert got.files == ("e01.mkv", "e02.mkv")
    # 账缺 plan -> None
    bare = ru.RelocateJob(job_id="j", hashes=(), mover="", src="S", dst="T", scope="S")
    assert rf.collect_files(job=bare).files is None


def test_three_faces_equivalent_to_legacy_manifest():
    """三面采集与旧手造清单语义逐项对齐(含显式 None)。"""
    # exec 删链门旧面: list(self._file_map(r, client).keys())
    file_map = {"a.mkv": 1, "b.mkv": 2}
    legacy_exec = list(file_map.keys())
    assert set(rf.collect_files(table=file_map).files) == set(legacy_exec)
    # 清单不可得(目录级几何命中)旧面: files_arg = None
    assert rf.collect_files(table=None).files is None

    # units 链门候选旧面: list(files_of(sp) or ()) if files_of is not None else None
    def files_of(sp):
        return ["a.mkv", "b.mkv"]

    legacy_units = list(files_of("S") or ())
    assert rf.collect_files(files_of=files_of, save_path="S").files == tuple(legacy_units)
    assert rf.collect_files(files_of=None, save_path="S").files is None

    # units 添加预检旧面曾伪造 (name,) —— 新 API 无裸名入参, 显式不可得
    assert rf.collect_files(table=None).files is None


def test_add_precheck_fabricated_name_is_cutover_diff_baseline():
    """锁定 units:1357 伪造 (name,) 调用点的当前 verdict, 与「清单不可得显式 None」
    的未来口径形成差异基线 —— 供后续 cutover 批次消费; 本批次不改调用点本身。"""
    src = "R:/Download/PTing"
    scope = f"{src}/Mingming"
    name = "[SA]Sibling"  # 候选内容根首段, 与 scope 段不同 => 兄弟种子面
    # 按 units:1357 调用点形状构造: dir 形态 + 收尾窗(最终ize_window) job
    job = ru.RelocateJob(
        job_id="j",
        hashes=("aaa", ),
        mover="aaa",
        src=src,
        dst="T:/Done",
        scope=scope,
        alias_kind="dir",
        phase=ru.PHASE_ARMED,
    )
    facts = ru.AddFacts(save_path=src, name=name, jobs=(job, ))

    # 当前调用点(units:1357)原样: 把 fake 单元素 (name,) 当「清单可得」喂进权威
    verdict = ru.alias_dependency_of(job, facts.save_path, facts.name, (facts.name, ))
    assert verdict["form"] == "dir"
    assert verdict["depends"] is False
    assert verdict["reason_code"] == ru.DEP_DIR_SIBLING  # 清单可得 + 全在 scope 外 => 兄弟放行

    # 未来口径: 同一落点, 清单不可得显式 None(新采集入口表达的事实)
    unavailable = rf.collect_files(table=None)
    assert unavailable.files is None and unavailable.available is False
    verdict_future = ru.alias_dependency_of(job, facts.save_path, facts.name, unavailable.files)
    assert verdict_future["depends"] is True
    assert verdict_future["reason_code"] == ru.DEP_FILES_UNAVAILABLE  # 不可得 => 保守计依赖

    # 差异断言 = cutover 面行为基线: 伪造清单把 verdict 从「保守依赖」翻成「兄弟放行」。
    # 后续批次把 units:1357 的 (name,) 换成显式 None 时, 该差异即被消除(守卫到时反转本断言)。
    assert verdict["reason_code"] != verdict_future["reason_code"]
    assert verdict["depends"] is not verdict_future["depends"]
