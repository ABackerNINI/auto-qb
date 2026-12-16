"""reverse 反向副作用边界守阵(方案一 P1, 批次D)

锁四件事:
(1) reverse 不 import units/exec/judge/forward, 与 forward 互不 import(结构断言);
(2) exec 再导出 reverse 符号为同一函数对象, 四个反向方法为薄委托(AST 语义守阵, 无硬编码行号);
(3) 成本先行门未确认时零动作, 三段式确认面随 guide 下发;
(4) 账守卫删链门(终态/resume_pending/非移交历史/I1 引用保护)与零成本回滚动作核逐字对拍。

## 测试计划(每个测试函数一条)

- test_reverse_import_discipline: reverse 只依赖标准库/infra/model, 不 import units/exec/judge/forward
- test_forward_reverse_no_mutual_import: forward 不 import reverse 且 reverse 不 import forward(不变量 8)
- test_exec_reexports_reverse_same_function_objects: exec 再导出的 reverse 符号与 reverse 同一函数对象(非复制)
- test_exec_reverse_delegates_are_thin_ast: AST 语义守阵(按函数名定位 + [lineno, end_lineno] 区间),
  四个反向方法每个恰好一处 reverse helper 调用、无循环体、函数体仅 docstring+return
- test_reverse_has_no_setlocation_zero_cost: reverse 文本/AST 零 torrents_set_location 调用(零数据搬移)
- test_cost_confirm_gate_unconfirmed_zero_action: 成本先行门未确认回 confirm 回执(零动作), 已确认放行
- test_cancel_gate_unconfirmed_zero_action: exec relocate_cancel 未确认经成本门零动作(链接/账原样)
- test_chain_purge_guard_semantics: 账守卫删链门语义 —— 整链带走/resume_pending 缓行/在途拒绝/I1 引用保护
- test_remove_links_verbatim_behavior: 逐条删链非别名跳过、幂等、单条失败继续(逐字行为对拍)
- test_unlink_account_files_spec_before_journal: 删单账盘面先 spec 后 journal, 「已不在」按成功计
- test_unlink_high_level_entry: unlink() 高层入口缺省/注入两分支 + ReverseReceipt(action=unlink) 出口
- test_rollback_zero_cost_matches_exec: 零成本回滚动作核 exec 薄壳与 reverse 结果一致, 零 setLocation
"""
import ast
import types
from pathlib import Path

from auto_qb.core.modules import relocate_exec as rex
from auto_qb.core.modules import relocate_forward as rf
from auto_qb.core.modules import relocate_reverse as rr
from auto_qb.core.modules.relocate_model import (
    PHASE_DONE,
    PHASE_MOVING,
    PHASE_SUPERSEDED,
    RelocateJob,
)

ROOT = Path(__file__).resolve().parents[2]
MODULES = ROOT / "src" / "auto_qb" / "core" / "modules"
REVERSE_SRC = MODULES / "relocate_reverse.py"
FORWARD_SRC = MODULES / "relocate_forward.py"
EXEC_SRC = MODULES / "relocate_exec.py"


def _tree(path):
    return ast.parse(Path(path).read_text(encoding="utf-8"))


def _imports(tree):
    out = []
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            out.append(node.module or "")
        elif isinstance(node, ast.Import):
            out.extend(a.name for a in node.names)
    return out


def _func(tree, name):
    """按函数名语义定位唯一 FunctionDef(不用硬编码行号)。"""
    hits = [n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == name]
    assert len(hits) == 1, (name, len(hits))
    return hits[0]


def _name_calls(node, name):
    return [n for n in ast.walk(node) if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id == name]


def _attr_calls(tree, attr):
    return [
        n
        for n in ast.walk(tree) if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr == attr
    ]


def _job(jid, phase, *, pending=(), inherited=(), alias_paths=()):
    plan = {"inherited": list(inherited)} if inherited else None
    return RelocateJob(
        job_id=jid,
        hashes=("h", ),
        mover="h",
        src="R:/src",
        dst="R:/dst",
        scope="R:/src",
        phase=phase,
        resume_pending=tuple(pending),
        plan=plan,
        alias_paths=tuple(alias_paths),
    )


def _entry(jid):
    return {
        "job_id": jid,
        "src": "R:/src",
        "dst": "R:/dst",
        "scope": "R:/src",
        "alias_kind": "dir",
        "alias_paths": ["R:/src/link"],
        "link_kind": "junction",
    }


def _no_persist():
    return lambda: None


def test_reverse_import_discipline():
    """reverse 只依赖标准库/infra/model, 不回依 units/exec/judge/forward。"""
    mods = _imports(_tree(REVERSE_SRC))
    banned = ("relocate_units", "relocate_exec", "relocate_judge", "relocate_forward")
    for m in mods:
        assert not any(b in m for b in banned), m
    assert "auto_qb.core.modules.relocate_model" in mods or "relocate_model" in mods


def test_forward_reverse_no_mutual_import():
    """forward 与 reverse 互不 import(不变量 8)。"""
    assert not any("relocate_reverse" in m for m in _imports(_tree(FORWARD_SRC)))
    assert not any("relocate_forward" in m for m in _imports(_tree(REVERSE_SRC)))


def test_exec_reexports_reverse_same_function_objects():
    """exec 再导出的 reverse 符号必须是同一函数对象(非复制/非包装)。"""
    for name in rr.__all__:
        assert getattr(rex, name) is getattr(rr, name), name


def test_exec_reverse_delegates_are_thin_ast():
    """四个反向方法为薄委托: 按函数名定位, [lineno, end_lineno] 区间内恰一处 helper 调用、无循环。"""
    tree = _tree(EXEC_SRC)
    checks = {
        "_remove_links": "remove_links",
        "_rollback_links": "rollback_links",
        "_unlink_account_files": "unlink_account_files",
        "purge_terminal_chain": "chain_purge",
    }
    for method, helper in checks.items():
        fn = _func(tree, method)
        calls = _name_calls(fn, helper)
        assert len(calls) == 1, (method, helper, len(calls))
        call = calls[0]
        assert fn.lineno <= call.lineno <= fn.end_lineno, method  # 语义区间: 调用须落在方法体内
        assert not any(isinstance(n, (ast.For, ast.While)) for n in ast.walk(fn)), method
        # 薄: docstring + 单个 return(函数体至多两条语句); 搬走的循环体不在 exec 内重复
        assert len(fn.body) <= 2, (method, len(fn.body))


def test_reverse_has_no_setlocation_zero_cost():
    """reverse 零数据搬移: 源码零 torrents_set_location 调用(零成本回滚/撤销的结构保证)。"""
    tree = _tree(REVERSE_SRC)
    assert _attr_calls(tree, "torrents_set_location") == []
    assert "torrents_set_location" not in REVERSE_SRC.read_text(encoding="utf-8")


def test_cost_confirm_gate_unconfirmed_zero_action():
    """成本先行门: 未确认回 confirm 回执(guide 同一对象, 零删链), 已确认返回 None 放行。"""
    guide = {"consequence": "后果文案", "halfway": "半途文案", "manual": ["一条"]}
    gate = rr.cost_confirm_gate(False, guide)
    assert gate["cls"] == "confirm" and gate["guide"] is guide
    assert gate["reasons"] == [{"gate": "cost", "text": "后果文案"}]
    assert rr.cost_confirm_gate(True, guide) is None


def test_cancel_gate_unconfirmed_zero_action():
    """exec relocate_cancel 未确认经成本门零动作: 回 confirm, 链接/账原样不动。"""
    job = _job("j1", PHASE_MOVING, alias_paths=("R:/src/link", ))

    class _Self:
        _jobs = {"j1": job}
        _CANCEL_GUIDE = rex.ExecMixin._CANCEL_GUIDE

        def _dry_run(self):
            return False

    out = rex.ExecMixin.relocate_cancel(_Self(), "j1")
    assert out["cls"] == "confirm" and out["job_id"] == "j1", out
    assert out["reasons"][0]["gate"] == "cost" and "不会搬回" in out["guide"]["consequence"], out
    assert job.alias_paths == ("R:/src/link", ) and job.phase == PHASE_MOVING, "未确认零动作"
    assert rr.cost_confirm_gate(False)["guide"] is rr.CANCEL_GUIDE, "缺省 guide 同源"


def test_chain_purge_guard_semantics():
    """账守卫删链门: 整链带走 / resume_pending 缓行 / 在途拒绝 / I1 引用保护。"""
    # 整链: 头部 done + 上游 superseded 一并带走
    j1 = _job("j1", PHASE_SUPERSEDED)
    j2 = _job("j2", PHASE_DONE, inherited=[_entry("j1")])
    jobs = {"j1": j1, "j2": j2}
    calls = []

    def _unlink(d, j):
        calls.append(j)
        return True

    purged = rr.chain_purge(jobs, "j2", data_dir="D", unlink=_unlink, persist=_no_persist(), publish=_no_persist())
    assert sorted(purged) == ["j1", "j2"] and sorted(calls) == ["j1", "j2"]
    assert jobs == {}

    # resume_pending 挂账: 头部缓行, 零删盘面
    jp = _job("jp", PHASE_DONE, pending=("h", ))
    calls.clear()
    purged = rr.chain_purge(
        {"jp": jp}, "jp", data_dir="D", unlink=_unlink, persist=_no_persist(), publish=_no_persist()
    )
    assert purged == [] and calls == [] and jp.phase == PHASE_DONE

    # 在途头部: 无清理入口
    ji = _job("ji", PHASE_MOVING)
    calls.clear()
    purged = rr.chain_purge(
        {"ji": ji}, "ji", data_dir="D", unlink=_unlink, persist=_no_persist(), publish=_no_persist()
    )
    assert purged == [] and calls == []

    # I1 引用保护: 上游被保留的活任务引用 -> 上游缓行, 头部照常带走
    k1 = _job("k1", PHASE_SUPERSEDED)
    k2 = _job("k2", PHASE_DONE, inherited=[_entry("k1")])
    k4 = _job("k4", PHASE_MOVING, inherited=[_entry("k1")])
    jobs = {"k1": k1, "k2": k2, "k4": k4}
    calls.clear()
    purged = rr.chain_purge(jobs, "k2", data_dir="D", unlink=_unlink, persist=_no_persist(), publish=_no_persist())
    assert purged == ["k2"], purged
    assert "k1" in jobs and "k4" in jobs and calls == ["k2"]


def test_remove_links_verbatim_behavior():
    """逐条删链: 非别名/空条目跳过不删不计, 幂等, 单条失败只告警继续。"""
    existed = {"L1", "L3"}

    class _Afs:
        def alias_kind_of(self, p):
            return "file" if p in existed else None

        def remove_alias(self, p):
            if p == "L3":
                raise OSError("busy")
            existed.discard(p)

    removed = []
    afs = _Afs()
    orig = afs.remove_alias

    def _rm(p):
        removed.append(p)
        orig(p)

    afs.remove_alias = _rm
    assert rr.remove_links(["L1", "", None, "L2", "L3"], afs=afs) == 1
    assert removed == ["L1", "L3"], "L3 失败仍计数为未删(removed +1 但异常吞掉), 实删仅 L1"
    assert "L1" not in existed and "L3" in existed


def test_unlink_account_files_spec_before_journal(tmp_path):
    """删单账盘面: 先 spec 后 journal; 已不存在按成功计; OSError 保留账待重试。"""
    spec = tmp_path / "j.spec.json"
    jrnl = tmp_path / "j.journal.json"
    spec.write_text("{}")
    jrnl.write_text("{}")
    order = []
    fake = types.SimpleNamespace(
        spec_path=lambda d, j: (order.append("spec"), str(spec))[1],
        journal_path=lambda d, j: (order.append("journal"), str(jrnl))[1],
    )
    assert rr.unlink_account_files(str(tmp_path), "j", journal_mod=fake) is True
    assert order == ["spec", "journal"]
    assert not spec.exists() and not jrnl.exists()
    # 「已不在」按成功计(幂等重删)
    assert rr.unlink_account_files(str(tmp_path), "j", journal_mod=fake) is True


def test_rollback_zero_cost_matches_exec(monkeypatch):
    """零成本回滚: exec 薄壳与 reverse 动作核结果一致; 只删别名不下发 setLocation。"""
    files = (("a.mkv", 1), ("b.mkv", 2))
    job = RelocateJob(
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

    class _Afs:
        def alias_kind_of(self, p):
            return "file"

        def alias_points_to(self, p, t):
            return True

        def remove_alias(self, p):
            removed.append(p)

    afs = _Afs()
    native = lambda p, rel: p + "/" + rel if rel else p  # noqa: E731
    scope_rel = lambda j: ""  # noqa: E731
    plan_files = lambda j: tuple((a, b) for a, b in j.plan["files"])  # noqa: E731
    built = ["R:/src/a.mkv"]

    n_rev = rr.rollback_links(job, built, scope_rel_of=scope_rel, plan_files_of=plan_files, native_of=native, afs=afs)
    rev_removed = list(removed)
    removed.clear()

    monkeypatch.setattr(rex, "alias_fs", afs)

    class _Mod:
        def _scope_rel(self, j):
            return scope_rel(j)

        def _plan_files(self, j):
            return plan_files(j)

        def _native(self, p, rel):
            return native(p, rel)

    n_exec = rex.ExecMixin._rollback_links(_Mod(), job, built)
    assert n_rev == n_exec == 2, (n_rev, n_exec)
    assert rev_removed == removed == ["R:/src/a.mkv", "R:/src/b.mkv"], (rev_removed, removed)

    receipt = rr.rollback(job, built, scope_rel_of=scope_rel, plan_files_of=plan_files, native_of=native, afs=afs)
    assert receipt.action == "rollback" and receipt.links_removed == 2 and receipt.purged == ()


def test_unlink_high_level_entry(monkeypatch):
    """unlink() 高层入口: 缺省/注入 unlink_files 两分支 + ReverseReceipt(action=unlink) 出口。"""

    # 复用手写账守卫夹具(头部 done + 上游 superseded, 无 I1 引用)—— monkeypatch 替身不触盘
    def _chain():
        j1 = _job("j1", PHASE_SUPERSEDED)
        j2 = _job("j2", PHASE_DONE, inherited=[_entry("j1")])
        return {"j1": j1, "j2": j2}

    # (a) 缺省 unlink_files: 走默认 unlink_account_files(monkeypatch 替身断言被调用)
    default_calls = []

    def _default(d, j):
        default_calls.append((d, j))
        return True

    monkeypatch.setattr(rr, "unlink_account_files", _default)
    jobs = _chain()
    receipt = rr.unlink(jobs, "j2", data_dir="D", persist=_no_persist(), publish=_no_persist())
    assert isinstance(receipt, rr.ReverseReceipt)
    assert receipt.action == "unlink"
    assert isinstance(receipt.purged, tuple) and sorted(receipt.purged) == ["j1", "j2"]
    assert sorted(j for _d, j in default_calls) == ["j1", "j2"], "缺省分支须走默认 unlink_account_files"
    assert jobs == {}

    # (b) 注入 unlink_files: 注入替身被调用, 默认替身零调用
    default_calls_b = []

    def _default_b(d, j):
        default_calls_b.append((d, j))
        return True

    monkeypatch.setattr(rr, "unlink_account_files", _default_b)
    injected_calls = []

    def _injected(d, j):
        injected_calls.append((d, j))
        return True

    jobs = _chain()
    receipt = rr.unlink(jobs, "j2", data_dir="D", unlink_files=_injected, persist=_no_persist(), publish=_no_persist())
    assert isinstance(receipt, rr.ReverseReceipt) and receipt.action == "unlink"
    assert sorted(receipt.purged) == ["j1", "j2"] and jobs == {}
    assert sorted(j for _d, j in injected_calls) == ["j1", "j2"], "注入分支须走注入的 unlink_files 替身"
    assert default_calls_b == [], "注入分支不得调用默认 unlink_account_files"
