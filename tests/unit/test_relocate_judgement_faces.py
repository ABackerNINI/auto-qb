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
    calls = _spy(monkeypatch)
    job = _job_dir()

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
    assert calls and calls[-1][1]["reason_code"] == ru.DEP_DIR_SIBLING
    h._file_map = lambda _rec, _client: {"Mingming/a.mkv": 1}
    assert h._foreign_gate_pass(types.SimpleNamespace(save_path=SRC, hash="FL"), hit) is True
    assert calls[-1][1]["depends"] is True


def test_foreign_gate_pass_file_links_flat_scope_filters_sibling(monkeypatch):
    """file_links 平铺退化 job(scope 等于 src)回归(issue 26-12-13-1924): 旧版硬编码 dir 视图
    在权威 dir 分支把同根异内容兄弟种子判 dir_redirect 全放行 D4; 修后按真实 file 形态裁决,
    兄弟 file_no_intersect 滤掉、真同内容撞 alias_paths 过门、清单不可得保守放行。"""
    calls = _spy(monkeypatch)
    # 真机形态: src=scope=R:/Download/PTing5, alias_paths 只有一个平铺 zip
    zip_name = "[非人哉][一汪空气X分子互动][Chap.0001-Chap.1035].zip"
    sibling = "三个女人一台戏（77集）梅洋&云歌等 - SKIT"
    job = _job(
        job_id="jr-03fb5d55bbf1",
        phase=ru.PHASE_ARMED,
        hashes=("HA", "HB"),
        src="R:/Download/PTing5",
        dst="R:/Download/待删",
        scope="R:/Download/PTing5",  # 平铺退化: scope 恰等 src
        alias_kind="file",
        alias_paths=(f"R:/Download/PTing5/{zip_name}", ),
        plan={"form": "file_links"},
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

    # 1. 同根异内容兄弟种子(文件在子目录): 必须滤掉, 不再误记 mismatch
    h._file_map = lambda _rec, _client: {f"{sibling}/EP01.mkv": 1}
    assert h._foreign_gate_pass(rec, hit) is False
    assert calls[-1][1]["reason_code"] == ru.DEP_FILE_NO_INTERSECT

    # 2. 真同内容种子(撞 alias_paths 的平铺 zip): 仍过门进 D4 清单比对
    h._file_map = lambda _rec, _client: {zip_name: 692359925}
    assert h._foreign_gate_pass(rec, hit) is True
    assert calls[-1][1]["reason_code"] == ru.DEP_FILE_INTERSECT

    # 3. 清单不可得: 保守放行(宁拦勿漏), 与旧口径一致。空表在 foreign_gate_passes
    #    前置早退(不进权威), 所以不断言 reason_code —— 只断言放行的行为契约。
    h._file_map = lambda _rec, _client: {}
    assert h._foreign_gate_pass(rec, hit) is True


def test_foreign_gate_pass_inherited_file_entry_not_shadowed_by_owner_plan(monkeypatch):
    """评审 F1: dir owner 的继承条目 alias_kind 空靠 alias_paths 兜底为 file,
    视图不能塞 owner.plan.form(dir_alias)把条目误裁成 dir 重演 scope==src 回归。"""
    calls = _spy(monkeypatch)
    zip_name = "movie.zip"
    sibling = "sibling-show"
    owner = _job(
        job_id="jr-owner",
        phase=ru.PHASE_ARMED,
        hashes=("HA", ),
        src="R:/direct-owner",
        dst="T:/done",
        scope="R:/direct-owner/Group",
        alias_kind="dir",  # owner 是目录别名
        alias_paths=("R:/direct-owner/Group/link", ),
        plan={
            "form":
                "dir_alias",  # owner.plan.form = dir_alias
            "inherited":
                (
                    {
                        "job_id": "prev",
                        "src": SRC,  # 继承条目旧根 = 命中面
                        "dst": DST,
                        "scope": SRC,  # 平铺退化: scope 恰等 src
                        "alias_kind": "",  # 历史账: kind 空
                        "alias_paths": (f"{SRC}/{zip_name}", ),  # 靠 alias_paths 兜底为 file
                    },
                ),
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

    # 兄弟种子(异内容根)必须滤掉 —— 若视图误带 owner.plan.form=dir_alias,
    # 权威会按 dir 前缀包含把 landing=save_path/sibling 判 dir_redirect 误放行。
    h._file_map = lambda _rec, _client: {f"{sibling}/a.mkv": 1}
    assert h._foreign_gate_pass(rec, hit) is False
    assert calls[-1][1]["reason_code"] == ru.DEP_FILE_NO_INTERSECT
    assert calls[-1][1]["form"] == "file"  # 条目靠 alias_paths 兜底成 file, 未被 owner 覆盖

    # 真同内容(撞继承条目 alias_paths)仍过门。
    h._file_map = lambda _rec, _client: {zip_name: 1}
    assert h._foreign_gate_pass(rec, hit) is True
