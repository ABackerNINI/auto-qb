"""四个判定面消费同一权威裁决的接线守阵(计划 26-12-12-2211 §04 faces)

## 测试计划(每个测试函数一条)
- test_evaluate_add_consumes_authority: 添加预检经权威裁决放行同根兄弟种子, actual 为空
- test_chain_gate_hits_equal_face_consumes_authority: 删链门候选面等值面经权威过滤兄弟种子
- test_chain_gate_deps_consumes_authority: 删链门消费侧经权威豁免兄弟种子/保留真依赖
- test_foreign_gate_pass_consumes_authority: foreign 面经权威滤掉同根兄弟组误告警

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
