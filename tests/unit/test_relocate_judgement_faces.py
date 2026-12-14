"""四个判定面消费同一权威裁决的接线守阵(计划 26-12-12-2211 §04 faces)

## 测试计划(每个测试函数一条)
- test_evaluate_add_consumes_authority: 添加预检经权威裁决放行同根兄弟种子, actual 为空
- test_chain_gate_hits_equal_face_consumes_authority: 删链门候选面等值面经权威过滤兄弟种子
- test_chain_gate_deps_consumes_authority: 删链门消费侧经权威豁免兄弟种子/保留真依赖
- test_foreign_gate_pass_consumes_authority: foreign 面经权威滤掉同根兄弟组误告警
- test_foreign_gate_pass_file_links_flat_scope_filters_sibling: file_links 平铺退化 job(scope 等于 src)下同根异内容兄弟种子滤掉、真同内容种子过门、清单不可得保守放行(issue 26-12-13-1924)
- test_foreign_gate_pass_inherited_file_entry_not_shadowed_by_owner_plan: dir owner 的 file 继承条目(kind 空靠 alias_paths 兜底)不被 owner.plan.form 误裁成 dir(评审 F1)

每面用 monkeypatch 钉住 ru.alias_dependency_of 的调用, 证明判据来源单点(不是各面自拼)。
"""
import types

from auto_qb.core.modules import relocate_units as ru
from auto_qb.core.modules.relocate_foreign import ForeignHit, ForeignMixin
from relocate_exec_support import _bare_mod, _job

SRC = "R:/Download/PTing"
DST = "T:/Done"
SCOPE = f"{SRC}/Mingming"
SIBLING = "[SA]His Bad Thoughts Were Heard by Him 2026 1080p x265 AAC 2.0 - StageAbove"


def _spy(monkeypatch):
    real = ru.alias_dependency_of
    calls = []

    def wrapped(*args, **kwargs):
        verdict = real(*args, **kwargs)
        calls.append((args, verdict))
        return verdict

    monkeypatch.setattr(ru, "alias_dependency_of", wrapped)
    return calls


def _spy_foreign(monkeypatch):
    """钉住 foreign B1 独立同组权威(issue 26-12-14-2023): 证明 foreign 面判据来源
    是 foreign_same_group_of, 不再消费删链门 alias_dependency_of(两面语义已拆开)。"""
    real = ru.foreign_same_group_of
    calls = []

    def wrapped(*args, **kwargs):
        verdict = real(*args, **kwargs)
        calls.append((args, verdict))
        return verdict

    monkeypatch.setattr(ru, "foreign_same_group_of", wrapped)
    return calls


def _job_dir(**kw):
    base = dict(
        job_id="jr-ebead437e180",
        phase=ru.PHASE_ARMED,
        hashes=("HA", "HB"),
        src=SRC,
        dst=DST,
        scope=SCOPE,
        alias_kind="dir",
        alias_paths=(f"{SCOPE}/link", ),
    )
    base.update(kw)
    return _job(**base)


def test_evaluate_add_consumes_authority(monkeypatch):
    calls = _spy(monkeypatch)
    r = ru.evaluate_add(ru.AddFacts(save_path=SRC, name=SIBLING, jobs=(_job_dir(), ), target_free=123))
    assert calls and calls[0][1]["reason_code"] == ru.DEP_DIR_SIBLING
    assert (r["cls"], r["actual_path"]) == (ru.CLS_OK, None)
    r = ru.evaluate_add(ru.AddFacts(save_path=SRC, name="Mingming", jobs=(_job_dir(), )))
    assert calls[-1][1]["reason_code"] == ru.DEP_DIR_REDIRECT
    assert r["cls"] == ru.CLS_CONFIRM and r["actual_path"] == f"{DST}/Mingming"


def test_chain_gate_hits_equal_face_consumes_authority(monkeypatch):
    calls = _spy(monkeypatch)
    job = _job_dir()
    sibling_only = ru.chain_gate_hits([SRC], SCOPE, equal_root=SRC, files_of=lambda sp: [f"{SIBLING}/a.mkv"], job=job)
    assert calls and sibling_only == ()
    real_member = ru.chain_gate_hits([SRC], SCOPE, equal_root=SRC, files_of=lambda sp: ["Mingming/a.mkv"], job=job)
    assert real_member == (SRC, )


def test_chain_gate_deps_consumes_authority(tmp_path, monkeypatch):
    calls = _spy(monkeypatch)
    rec = types.SimpleNamespace(hash="HZ", save_path=SRC, log_repr="HZ")
    mod = _bare_mod(
        store=types.SimpleNamespace(by_hash={"HZ": rec}),
        api=types.SimpleNamespace(client=object()),
        data_dir=str(tmp_path),
    )
    mod._file_map = lambda _rec, _client: {f"{SIBLING}/a.mkv": 1}
    assert mod._chain_gate_deps(_job_dir()) == []
    assert calls and calls[-1][1]["reason_code"] == ru.DEP_DIR_SIBLING
    mod._file_map = lambda _rec, _client: {"Mingming/a.mkv": 1}
    assert mod._chain_gate_deps(_job_dir()) == [("HZ", SRC)]
    assert calls[-1][1]["depends"] is True


def test_foreign_gate_pass_consumes_authority(monkeypatch):
    """foreign B1 判据来源 = 独立权威 foreign_same_group_of(issue 26-12-14-2023);
    与删链门权威 alias_dependency_of 已拆开 —— 这里钉住 foreign 不再消费后者。"""
    calls = _spy_foreign(monkeypatch)
    # dir job: 内容根 = scope=SRC/Mingming; plan.files 带同组文件名供交集判定
    job = _job_dir(plan={"form": "dir_alias", "files": [["a.mkv", 10]]})

    class Harness(ForeignMixin):
        def get_job(self, _job_id):
            return job

    h = Harness()
    h._ctx = types.SimpleNamespace(api=types.SimpleNamespace(client=object()))
    h._file_map = lambda _rec, _client: {f"{SIBLING}/a.mkv": 1}
    hit = ForeignHit(
        hash="FL",
        save_path=SRC,
        scenario="A",
        job_id=job.job_id,
        phase=job.phase,
        old_root=SRC,
        location=DST,
    )
    assert h._foreign_gate_pass(types.SimpleNamespace(save_path=SRC, hash="FL"), hit) is False
    assert calls and calls[-1][1]["reason_code"] == ru.FSG_SIBLING_ROOT  # 目录兄弟: 内容根不等
    h._file_map = lambda _rec, _client: {"Mingming/a.mkv": 1}  # 内容根=SRC/Mingming=scope, 撞 plan a.mkv
    assert h._foreign_gate_pass(types.SimpleNamespace(save_path=SRC, hash="FL"), hit) is True
    assert calls[-1][1]["same_group"] is True


def test_foreign_gate_pass_file_links_flat_scope_filters_sibling(monkeypatch):
    """file_links 平铺退化 job(scope 等于 src)兄弟种子滤掉(issue 26-12-13-1924 +
    26-12-14-2023): foreign B1 走独立同组权威, 目录兄弟按内容根不等滤掉、平铺兄弟按
    plan 文件名无交集滤掉、真同内容撞 plan 过门、清单不可得保守放行。plan.files 是
    稳定账面(收官不清), 不依赖会被清空的 alias_paths —— 覆盖 done+空 alias_paths 形态。"""
    calls = _spy_foreign(monkeypatch)
    # 真机形态: src=scope=R:/Download/PTing5, plan 只有一个平铺 zip(alias_paths 是否空无关)
    zip_name = "[非人哉][一汪空气X分子互动][Chap.0001-Chap.1035].zip"
    sibling = "三个女人一台戏（77集）梅洋&云歌等 - SKIT"
    job = _job(
        job_id="jr-03fb5d55bbf1",
        phase=ru.PHASE_DONE,  # done job: 收官清空 alias_paths —— 第 6 次复发的真实形态
        hashes=("HA", "HB"),
        src="R:/Download/PTing5",
        dst="R:/Download/待删",
        scope="R:/Download/PTing5",  # 平铺退化: scope 恰等 src
        alias_kind="file",
        alias_paths=(),  # done 收官已清空 —— 新判据不依赖它
        plan={
            "form": "file_links",
            "files": [[zip_name, 692359925]]
        },
    )

    class Harness(ForeignMixin):
        def get_job(self, _job_id):
            return job

    h = Harness()
    h._ctx = types.SimpleNamespace(api=types.SimpleNamespace(client=object()))
    hit = ForeignHit(
        hash="FL",
        save_path=job.src,
        scenario="A",
        job_id=job.job_id,
        phase=job.phase,
        old_root=job.src,
        location=job.dst,
    )
    rec = types.SimpleNamespace(save_path=job.src, hash="FL")

    # 1. 同根异内容兄弟种子(文件在子目录): 内容根在子段 != scope -> 滤掉, 不再误记 mismatch
    h._file_map = lambda _rec, _client: {f"{sibling}/EP01.mkv": 1}
    assert h._foreign_gate_pass(rec, hit) is False
    assert calls[-1][1]["reason_code"] == ru.FSG_SIBLING_ROOT

    # 1b. 平铺兄弟(同内容根 scope==src, 但文件名与 plan 无交集): 也必须滤掉
    h._file_map = lambda _rec, _client: {"[完全不同][另一个作品].zip": 123}
    assert h._foreign_gate_pass(rec, hit) is False
    assert calls[-1][1]["reason_code"] == ru.FSG_SIBLING_FLAT

    # 2. 真同内容种子(撞 plan.files 的平铺 zip): 仍过门进 D4 清单比对
    h._file_map = lambda _rec, _client: {zip_name: 692359925}
    assert h._foreign_gate_pass(rec, hit) is True
    assert calls[-1][1]["reason_code"] == ru.FSG_SAME_ROOT_NAME

    # 3. 清单不可得: 保守放行(宁拦勿漏), 与旧口径一致。空表在 foreign_gate_passes
    #    前置早退(不进权威), 所以不断言 reason_code —— 只断言放行的行为契约。
    h._file_map = lambda _rec, _client: {}
    assert h._foreign_gate_pass(rec, hit) is True


def test_foreign_gate_pass_inherited_file_entry_not_shadowed_by_owner_plan(monkeypatch):
    """评审 F1 继承面在新判据下的等价保障(issue 26-12-14-2023 + 评审 finding): 命中继承
    条目时, B1 的 scope 必须取**条目自身**(SRC)而非 owner 的 scope(SRC/Group); 且继承
    条目无独立 files 账面, 文件名集须从条目自身冻结的 alias_paths 派生(收官不清), 不能
    读 owner.plan.form(files 缺失会走 FSG_UNAVAILABLE 保守放行, 异名兄弟重进 D4)。
    真同内容 zip 必须走 FSG_SAME_ROOT_NAME(文件名交集)过门 —— 同时钉住 scope 取数来源
    与文件名集来源, 任一回退(误用 owner scope / 不派生 plan.files)本用例必红。
    继承条目 alias_kind 用空串(历史账 alias_paths 兜底形态, 旧权威同款兜底)—— 派生守
    卫若只认 kind=="file" 而漏掉空 kind, 平铺异名兄弟会走 FSG_UNAVAILABLE 放行(评审 r2
    finding), 故另钉一条平铺异名兄弟必被 FSG_SIBLING_FLAT 滤掉。"""
    calls = _spy_foreign(monkeypatch)
    zip_name = "movie.zip"
    sibling = "sibling-show"
    owner = _job(
        job_id="jr-owner",
        phase=ru.PHASE_ARMED,
        hashes=("HA", ),
        src="R:/direct-owner",
        dst="T:/done",
        scope="R:/direct-owner/Group",  # owner scope(与命中面不同)
        alias_kind="dir",
        alias_paths=("R:/direct-owner/Group/link", ),
        plan={
            "form": "dir_alias",
            "inherited":
                (
                    {
                        "job_id": "prev",
                        "src": SRC,  # 继承条目旧根 = 命中面
                        "dst": DST,
                        "scope": SRC,  # 条目自身 scope(平铺退化) —— B1 必须取它而非 owner scope
                        "alias_kind": "",  # 历史账: kind 空但 alias_paths 非空 -> 兜底 file
                        "alias_paths": (f"{SRC}/{zip_name}", ),
                    },
                ),
            # owner 自己的 files(干扰项): 继承条目不得误用它判同组 —— 文件名集应从条目
            # 自身 alias_paths 派生。owner 与条目撞同一个 zip 名, 若误用 owner.plan 也会
            # 命中, 故另靠 alias_paths 派生断言(reason + 传入 plan_files)钉住真正来源。
            "files": [[zip_name, 1]],
        },
    )

    class Harness(ForeignMixin):
        def get_job(self, _job_id):
            return owner

    h = Harness()
    h._ctx = types.SimpleNamespace(api=types.SimpleNamespace(client=object()))
    hit = ForeignHit(
        hash="FI",
        save_path=SRC,
        scenario="A",
        job_id=owner.job_id,
        phase=owner.phase,
        old_root=SRC,
        location=DST,
    )
    rec = types.SimpleNamespace(save_path=SRC, hash="FI")

    # 兄弟种子(异内容根)滤掉 —— scope 取条目自身 SRC, 候选内容根 SRC/sibling != SRC
    h._file_map = lambda _rec, _client: {f"{sibling}/a.mkv": 1}
    assert h._foreign_gate_pass(rec, hit) is False
    assert calls[-1][1]["reason_code"] == ru.FSG_SIBLING_ROOT

    # 真同内容(内容根=SRC=条目 scope): 若 scope 误取 owner 的 SRC/Group 会 False 误丢, 这里必须 True
    h._file_map = lambda _rec, _client: {zip_name: 1}
    assert h._foreign_gate_pass(rec, hit) is True
    # 钉住文件名来源: 必须走 alias_paths 派生的文件名集交集, 而非 plan 空的 FSG_UNAVAILABLE
    # 保守放行。删掉继承条目的 alias_paths 或改走 owner.plan, 本断言必红。
    assert calls[-1][1]["reason_code"] == ru.FSG_SAME_ROOT_NAME
    # 派生文件名直接可见: 传入权威的 plan_files 应含 alias_paths 的 basename(zip_name)
    assert zip_name in [str(x).rsplit("/", 1)[-1] for x in (calls[-1][0][3] or ())]
    # 空 kind 历史账形态的平铺异名兄弟(内容根=SRC=scope, 但文件名不在派生清单): 必须
    # FSG_SIBLING_FLAT 滤掉。若派生守卫只认 kind=="file" 漏掉空 kind, plan 空会走
    # FSG_UNAVAILABLE 保守放行 True, 本断言必红(r2 finding 守阵)。
    h._file_map = lambda _rec, _client: {"another-show.zip": 1}
    assert h._foreign_gate_pass(rec, hit) is False
    assert calls[-1][1]["reason_code"] == ru.FSG_SIBLING_FLAT
