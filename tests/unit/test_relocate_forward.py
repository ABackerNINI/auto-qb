"""forward 正向副作用边界守阵(方案一 P1, 批次C)

锁三件事: (1) qB 搬字节只经唯一端口 setLocation(静态扫描 + 委托同一性);
(2) 建链顺序 / 建后对账行为与 exec 旧路径逐字一致(对拍);
(3) forward 不 import units/exec/judge/reverse, 与 reverse 互不 import(结构断言)。

## 测试计划(每个测试函数一条)

- test_set_location_unique_port_static_scan: AST 扫 exec 零直接 setLocation 调用 + forward 恰好一处(唯一端口内) + exec 四处端口委托
- test_forward_import_discipline: forward 的 import 不含 units/exec/judge/reverse, exec 可 import forward(单向)
- test_forward_reverse_no_mutual_import: forward 不 import reverse; reverse 文件若在亦不回 import forward
- test_exec_reexports_same_function_objects: exec 再导出的 forward 符号与 forward 同一函数对象(非复制)
- test_issue_set_location_passthrough: 唯一端口把 torrent_hashes/location 关键字逐字透传给 client
- test_build_links_order_via_forward_primitives: _build_links 经 forward 建链原语按 plan.files 顺序建链并落账(对拍建链顺序)
- test_penetration_and_verify_delegates_agree: _penetration_ok/_verify_member_state 薄委托与 forward helper 同结果(对拍建后对账)
- test_apply_move_stage_uses_unique_port: apply(move) 经唯一端口下发且回执记动作事实(不裁决)
- test_apply_link_stage_order_and_idempotent: apply(link) 按文件表顺序建链, 已指向目标的幂等跳过
- test_apply_link_dir_alias_branch: apply(link) 目录别名支按 scope_rel 建链, 已指向目标时跳过且 create_dir_link 零调用
- test_apply_penetrate_stage: apply(penetrate) 经原路径 stat 返回穿透结论
"""
import ast
import os
import types
from pathlib import Path

import pytest

from auto_qb.core.modules import relocate_exec as rex
from auto_qb.core.modules import relocate_forward as rf
from auto_qb.core.modules.relocate_facts import GroupFacts
from auto_qb.core.modules.relocate_model import FORM_DIR_ALIAS, RelocateJob

ROOT = Path(__file__).resolve().parents[2]
MODULES = ROOT / "src" / "auto_qb" / "core" / "modules"
EXEC_SRC = MODULES / "relocate_exec.py"
FORWARD_SRC = MODULES / "relocate_forward.py"


def _tree(path):
    return ast.parse(Path(path).read_text(encoding="utf-8"))


def _attr_calls(tree, attr):
    return [
        n
        for n in ast.walk(tree) if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr == attr
    ]


def _name_calls(tree, name):
    return [n for n in ast.walk(tree) if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id == name]


def _mini_mod():
    """ExecMixin 的建链/穿透/核验方法挂到轻量宿主, 只补 _set_job(不落盘)。"""
    class _Mini:
        _plan_files = ExecMixin_plan_files
        _native = staticmethod(ExecMixin_native)
        _guard_self_link = ExecMixin_guard
        _build_links = ExecMixin_build
        _penetration_ok = ExecMixin_penetration
        _verify_member_state = ExecMixin_verify_state

        def __init__(self):
            self._ctx = types.SimpleNamespace(store=types.SimpleNamespace(by_hash={}))

        def _set_job(self, job):
            self.last_job = job
            return job

        def _rollback_links(self, job, built):
            return 0

    return _Mini()


ExecMixin_plan_files = rex.ExecMixin._plan_files
ExecMixin_native = rex.ExecMixin._native
ExecMixin_guard = rex.ExecMixin._guard_self_link
ExecMixin_build = rex.ExecMixin._build_links
ExecMixin_penetration = rex.ExecMixin._penetration_ok
ExecMixin_verify_state = rex.ExecMixin._verify_member_state


def _job(files, tmp_path, form="file_links"):
    src = str(tmp_path / "src")
    dst = str(tmp_path / "dst")
    (tmp_path / "src").mkdir(exist_ok=True)
    (tmp_path / "dst").mkdir(exist_ok=True)
    return RelocateJob(
        job_id="j1",
        hashes=("h1", ),
        mover="h1",
        src=src,
        dst=dst,
        scope=src,
        plan={
            "form": form,
            "link_kind": "symlink",
            "files": files
        },
    )


def _fake_afs(log):
    return types.SimpleNamespace(
        alias_kind_of=lambda p: None,
        alias_points_to=lambda p, t: False,
        create_file_alias=lambda l, t, k: log.append(("file", l, t)),
        create_dir_alias=lambda l, t, k: log.append(("dir", l, t)),
        remove_alias=lambda p: None,
    )


def test_set_location_unique_port_static_scan():
    """exec 零直接调用; forward 恰好一处且在 issue_set_location 内; exec 四处端口委托实参逐字守阵。"""
    exec_tree = _tree(EXEC_SRC)
    forward_tree = _tree(FORWARD_SRC)
    assert _attr_calls(exec_tree, "torrents_set_location") == [], "exec 不得直接搬字节"
    hits = _attr_calls(forward_tree, "torrents_set_location")
    assert len(hits) == 1, "forward 只准唯一端口一处 setLocation"
    # 语义守阵: 这一处须落在 issue_set_location 函数体内(行号漂移不断言, 但脱离端口即红)。
    ports = [n for n in ast.walk(forward_tree) if isinstance(n, ast.FunctionDef) and n.name == "issue_set_location"]
    assert len(ports) == 1, "唯一端口函数须恰好一处定义"
    port = ports[0]
    assert port.lineno <= hits[0].lineno <= port.end_lineno, "setLocation 调用须在唯一端口函数体内"
    delegates = _name_calls(exec_tree, "issue_set_location")
    assert len(delegates) == 4, f"exec 四处 setLocation 原调用点应改走端口, 实得 {len(delegates)}"
    # 实参逐字守阵: 四处改前实参见 git show HEAD relocate_exec.py 旧 572/1090/1131/3016 行。
    # 每处委托 3 个位置实参, 第二/三实参 unparse 后须等于原 setLocation 的字面形态。
    expected = [
        (["self._ctx.api", "[job.mover]", "job.dst"]),
        (["client", "hashes", "target"]),
        (["client", "[entry['hash']]", "entry['target']"]),
        (["self._ctx.api", "[job.mover]", "job.dst"]),
    ]
    by_line = sorted(delegates, key=lambda n: n.lineno)
    for node, want in zip(by_line, expected):
        args = [ast.unparse(a) for a in node.args]
        assert len(args) == 3 and args == want, (node.lineno, args, want)


def test_forward_import_discipline():
    """forward 只依赖标准库/infra/model/facts; 不回依 units/exec/judge/reverse。"""
    tree = _tree(FORWARD_SRC)
    banned = ("relocate_units", "relocate_exec", "relocate_judge", "relocate_reverse")
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            mod = node.module or ""
            assert not any(b in mod for b in banned), (node.lineno, mod)
        elif isinstance(node, ast.Import):
            for alias in node.names:
                assert not any(b in alias.name for b in banned), (node.lineno, alias.name)
    # 反向: exec 单向 import forward, forward 不 import exec(上面已断言)
    src = EXEC_SRC.read_text(encoding="utf-8")
    assert "relocate_forward" in src


def test_forward_reverse_no_mutual_import():
    """forward 的 import 不指向 reverse; reverse 文件若在也不得 import forward(不变量 8)。"""
    def _imports(path):
        out = []
        for node in ast.walk(_tree(path)):
            if isinstance(node, ast.ImportFrom):
                out.append(node.module or "")
            elif isinstance(node, ast.Import):
                out.extend(a.name for a in node.names)
        return out

    assert not any("relocate_reverse" in m for m in _imports(FORWARD_SRC))
    reverse = MODULES / "relocate_reverse.py"
    if reverse.exists():
        assert not any("relocate_forward" in m for m in _imports(reverse))


def test_exec_reexports_same_function_objects():
    """exec 再导出的 forward 符号必须是同一函数对象(非复制/非包装)。"""
    for name in rf.__all__:
        assert getattr(rex, name) is getattr(rf, name), name
    # 实例方法(_alias_live)保持薄委托: 源码仅一行 return alias_live(path)
    import inspect
    assert "return alias_live(path)" in inspect.getsource(rex.ExecMixin._alias_live)


def test_issue_set_location_passthrough():
    """唯一端口把 torrent_hashes/location 原样透传, 不造清单不裁决。"""
    calls = []
    client = types.SimpleNamespace(torrents_set_location=lambda **kw: calls.append(kw))
    rf.issue_set_location(client, ["h1", "h2"], "D:/root")
    assert calls == [{"torrent_hashes": ["h1", "h2"], "location": "D:/root"}]


def test_build_links_order_via_forward_primitives(monkeypatch, tmp_path):
    """_build_links 经 forward 建链原语按 plan.files 顺序建链并落账(对拍建链顺序)。"""
    files = [("a.mkv", 1), ("sub/b.mkv", 2), ("c.mkv", 3)]
    log = []
    monkeypatch.setattr(rex, "alias_fs", _fake_afs(log))
    mod = _mini_mod()
    job = _job(files, tmp_path)
    rt = {"links": [], "link_pos": 0}
    assert mod._build_links(job, rt) is True
    assert [os.path.basename(entry[1]) for entry in log] == ["a.mkv", "b.mkv", "c.mkv"]
    assert rt["link_pos"] == 3
    assert len(mod.last_job.alias_paths) == 3


def test_penetration_and_verify_delegates_agree(monkeypatch, tmp_path):
    """_penetration_ok/_verify_member_state 薄委托与 forward helper 同结果(对拍建后对账)。"""
    fa = types.SimpleNamespace(exists=lambda p: True, getsize=lambda p: 2)
    monkeypatch.setattr(rex.file_access, "get_file_access", lambda: fa)
    mod = _mini_mod()
    job = _job([("a.mkv", 2)], tmp_path)
    assert mod._penetration_ok(job) is True
    assert rf.penetration_ok(job.src, (("a.mkv", 2), ), fa, os.path.join) is True
    mod._ctx.store.by_hash["h1"] = types.SimpleNamespace(save_path="S:/old/a.mkv")
    assert mod._verify_member_state("h1", job) == "save_path 仍在 S:/old/a.mkv"
    assert mod._verify_member_state("zz", job) == "已不在客户端"


def test_apply_move_stage_uses_unique_port():
    """apply(move) 经唯一端口下发, 回执只记动作事实; 签名不含 at_dst(不裁决到位)。"""
    import inspect
    assert "at_dst" not in inspect.signature(rf.apply).parameters
    facts = GroupFacts(
        hashes=("h1", ),
        mover="h1",
        name="n",
        save_path="S:/root",
        target="D:/root",
        files=(("a.mkv", 1), ),
    )
    plan = {"form": "file_links", "src": "S:/root", "dst": "D:/root", "files": [["a.mkv", 1]]}
    calls = []
    client = types.SimpleNamespace(torrents_set_location=lambda **kw: calls.append(kw))
    receipt = rf.apply(plan, facts, client=client)
    assert receipt.stage == "move" and receipt.issued is True
    assert receipt.hashes == ("h1", ) and receipt.location == "D:/root"
    assert calls == [{"torrent_hashes": ["h1"], "location": "D:/root"}]
    calls.clear()
    assert rf.apply(plan, facts, client=client, dry_run=True).issued is False
    assert calls == []


def test_apply_link_stage_order_and_idempotent(tmp_path):
    """apply(link) 按文件表顺序建链; 已指向目标的位幂等跳过(create 零调用)。"""
    src = str(tmp_path / "src")
    dst = str(tmp_path / "dst")
    (tmp_path / "src").mkdir(exist_ok=True)
    (tmp_path / "dst").mkdir(exist_ok=True)
    files = [("a.mkv", 1), ("b.mkv", 2)]
    facts = GroupFacts(
        hashes=("h1", ),
        mover="h1",
        name="n",
        save_path=src,
        target=dst,
        files=tuple(files),
    )
    plan = {"form": "file_links", "src": src, "dst": dst, "files": files}
    log = []
    afs = _fake_afs(log)
    receipt = rf.apply(plan, facts, client=types.SimpleNamespace(), stage="link", alias_fs_mod=afs)
    assert [os.path.basename(p) for p in receipt.links_created] == ["a.mkv", "b.mkv"]
    assert len(log) == 2
    # 文件支幂等: 指向目标即跳过
    afs.alias_points_to = lambda p, t: True
    afs.alias_kind_of = lambda p: "hardlink"
    receipt2 = rf.apply(plan, facts, client=types.SimpleNamespace(), stage="link", alias_fs_mod=afs)
    assert len(receipt2.links_skipped) == 2 and receipt2.links_created == ()


def test_apply_link_dir_alias_branch(tmp_path):
    """apply(link) 目录别名支按 scope_rel 建链; 已指向目标则跳过且 create_dir_link 零调用。"""
    src = str(tmp_path / "src")
    dst = str(tmp_path / "dst")
    (tmp_path / "src").mkdir(exist_ok=True)
    (tmp_path / "dst").mkdir(exist_ok=True)
    facts = GroupFacts(
        hashes=("h1", ),
        mover="h1",
        name="n",
        save_path=src,
        target=dst,
        files=(),
    )
    plan = {"form": FORM_DIR_ALIAS, "src": src, "dst": dst, "scope_rel": "Show", "files": []}
    link = rf.native(src, "Show")
    target = rf.native(dst, "Show")
    # (a) 已指向目标: 幂等跳过, create_dir_link 不走(create_dir_alias 零调用)
    log = []
    afs = _fake_afs(log)
    afs.alias_kind_of = lambda p: "junction"
    afs.alias_points_to = lambda p, t: True
    receipt = rf.apply(plan, facts, client=types.SimpleNamespace(), stage="link", alias_fs_mod=afs)
    assert receipt.links_skipped == (link, ) and receipt.links_created == ()
    assert log == []
    # (b) 未指向: create_dir_link 被调, links_created 记 scope_rel 解析出的 link
    log2 = []
    afs2 = _fake_afs(log2)
    receipt2 = rf.apply(plan, facts, client=types.SimpleNamespace(), stage="link", alias_fs_mod=afs2)
    assert receipt2.links_created == (link, ) and receipt2.links_skipped == ()
    assert log2 == [("dir", link, target)]


def test_apply_penetrate_stage():
    """apply(penetrate) 经原路径 stat 返回穿透结论(只确认不裁决)。"""
    facts = GroupFacts(
        hashes=("h1", ),
        mover="h1",
        name="n",
        save_path="S:/root",
        target="D:/root",
        files=(("a.mkv", 2), ),
    )
    plan = {"form": "file_links", "src": "S:/root", "dst": "D:/root", "files": [["a.mkv", 2]]}
    fa = types.SimpleNamespace(exists=lambda p: True, getsize=lambda p: 2)
    assert rf.apply(plan, facts, client=types.SimpleNamespace(), stage="penetrate", fa=fa).penetrated is True
    fa2 = types.SimpleNamespace(exists=lambda p: True, getsize=lambda p: 99)
    assert rf.apply(plan, facts, client=types.SimpleNamespace(), stage="penetrate", fa=fa2).penetrated is False
