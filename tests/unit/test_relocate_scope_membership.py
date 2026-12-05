"""test_relocate_scope_membership 测试计划: 作用域命中的成员判据
(issue 26-12-05-0530: 同文件夹多辅种组批量迁移, 后发组源位置被解析成目标位置 src==dst)

本质: 锚点解析(_physical_anchor)与作用域命中(scope_hit)把「内容根相同」当成了「同一组的
成员」。生产实测: 同一子文件夹下每集一个辅种组, 先发组登记带别名的 job 之后, 同批其后
同文件夹的组 src 被解析成先发 job 的 dst(= 本次 target), 建链自链接撞 WinError 183,
自动重建耗尽转 failed(rebuild_exhausted), 其余成员原路径别名没建成而悬空。

成员判据(验收裁决): 逐文件链接形态只解析「hash 成员」或「声明文件恰是 job 的 plan 文件」
的种子 —— 作用域登记表表达物理位置, 文件级链接只挂在 plan 文件上; 同内容根、文件不同的
兄弟组不属于本 job, 别名窗内新增的同内容辅种照旧并组。

## 测试计划(每个测试函数一条)
- test_batch_shared_folder_sibling_group_keeps_own_source: 同批迁移同文件夹两个多成员组,
  后发组 job.src 等于账面根(不是先发 job 的 dst), 别名建在自己的原路径下并正常武装
- test_batch_shared_folder_single_member_sibling_keeps_own_source: 同上, 后发组只有一个成员
  (单成员 direct)时 job.src 同样等于账面根
- test_batch_shared_folder_mixed_groups_all_keep_own_source: 生产形态复刻 —— 同文件夹多成员组与
  单成员组混排同批迁移, 每个组的 job.src 都等于账面根, 别名各建各的原路径
- test_scope_hit_file_form_requires_membership: 逐文件形态 hash 成员命中 / 非成员不命中 /
  hashes=() 不命中; 目录别名形态非成员仍命中; covers_members 成员集口径与坏形账
- test_scope_hit_file_form_same_files_hit: 逐文件形态声明文件恰是 plan 文件即命中(hash 不在
  账上); 文件表不同 / files 未知 / plan.files 缺失或坏形不命中
- test_scope_hit_inherited_file_entry_membership: 继承条目逐文件形态按 extra_members 判成员,
  非成员兄弟组不命中; 目录条目不要求成员
- test_scope_hit_inherited_entry_by_plan_files: 继承条目逐文件形态按本 job 的 plan.files 判
- test_physical_anchor_membership_gate: 非成员兄弟组不解析; hash 成员与文件表恰等的种子
  解析到前任 dst; 终态账不参与
- test_buckets_key_not_hijacked_by_sibling_job: 先发组在途 job 不让同文件夹别组的组键漂移
- test_buckets_new_same_content_member_rides_with_group: 别名窗内新增的同内容辅种被选中时
  按整组迁移(不再是单成员 direct), 前任收官移交
- test_grouping_physical_dir_membership_gate: 归组物理解析同样只认本 job 的成员与同文件表种子
- test_precheck_add_file_form_no_hit_dir_form_hit: 添加预检对逐文件形态不再命中作用域,
  目录别名形态照旧命中
- test_start_job_blocks_when_anchor_equals_target: 锚点与目标同路径时拒绝发起(零副作用)
- test_start_job_blocks_case_variant_anchor: 锚点与目标仅大小写不同(Windows)同样拒绝
- test_build_links_refuses_self_link: 建链位与目标同路径时不发起 create(两种形态)
- test_guard_self_link_blocks_case_variant: 建链位与目标仅大小写不同(Windows)同样拒绝
- test_rebuild_exhausted_hint_by_last_error: rebuild_exhausted 文案按 last_error 分流
- test_file_set_of_rejects_non_int_sizes: 大小坏形(Infinity/NaN/小数/字符串数字)一律 None,
  covers_files 与 scope_hit 对坏形账/坏形入参都不抛
"""

import os
from dataclasses import replace
from decimal import Decimal

import pytest

from auto_qb.core.modules import relocate_units as ru
from auto_qb.core.modules.relocate_units import RelocateJob
from auto_qb.infra import alias_fs as afs
from auto_qb.infra import file_access as fa_mod
from auto_qb.infra import utils as infra_utils

from helpers import FakeTorrent, _fake_file, pin_disk_usage, relocate_env, seed_store

from relocate_exec_support import (
    _armed_env,
    _bare_mod,
    _job,
    _run_ticks,
    _simulate_moved,
    _spy_spawn,
    _stub_probe_pass,
)

OLD = "R:/old"
CUR = "R:/cur"


def _fjob(job_id="j1", hashes=("HA", ), src=OLD, dst="T:/phys", phase=ru.PHASE_ARMED, **kw):
    """逐文件链接形态的在途 job(默认内容根 = save_path/<Show>)"""
    kw.setdefault("scope", src + "/Show")
    kw.setdefault("alias_kind", "file")
    return _job(job_id, phase=phase, hashes=hashes, src=src, dst=dst, **kw)


def _sibling_group(mgr, client, src, hashes, fname, state="uploading", subdir="Show"):
    """在同一子文件夹下再造一个独立辅种组(与既有 HA/HB 组同 save_path、同内容根、文件不同)

    返回该组的文件表([_fake_file]); 成员按 hashes 顺序入 store 与分组表(首个即 mover)。
    """
    content = os.path.join(src, subdir)
    os.makedirs(content, exist_ok=True)
    with open(os.path.join(content, fname), "wb") as f:
        f.write(b"x" * 64)
    files = [_fake_file(f"{subdir}/{fname}", 64)]
    grouping = mgr.host.get("grouping")
    for h in hashes:
        client.files_map[h] = list(files)
        tor = FakeTorrent(hash=h, name=fname, save_path=src, progress=1.0, state=state)
        client.torrents[h] = tor
        mgr.store.by_hash[h] = tor
        grouping._assign_new_torrent(h)
    return files


def test_batch_shared_folder_sibling_group_keeps_own_source(tmp_path, monkeypatch):
    """同批迁移同文件夹两个多成员组: 后发组 job.src 等于账面根, 别名建在自己的原路径下"""
    pin_disk_usage(monkeypatch)
    _stub_probe_pass(monkeypatch)
    mgr, client, src, dst, content, files_a = relocate_env(tmp_path, state="uploading")
    mod = mgr.host.get("relocate")
    _spy_spawn(mod, [])
    files_b = _sibling_group(mgr, client, src, ("HC", "HD"), "B.mkv")

    items = mod.relocate_execute(["HA", "HC"], dst)
    assert [i["cls"] for i in items] == ["started", "started"], items
    job_b = mod.get_job(items[1]["job_id"])
    assert set(job_b.hashes) == {"HC", "HD"}, job_b.hashes
    assert mod._norm(job_b.src) == mod._norm(src), (f"后发组源位置被解析成先发 job 的目标位置: src={job_b.src} dst={job_b.dst}")

    _simulate_moved(mgr, dst, files_a, content, mover="HA")
    _simulate_moved(mgr, dst, files_b, content, mover="HC")
    _run_ticks(mod, 8)

    assert mod.get_job(items[0]["job_id"]).phase == ru.PHASE_ARMED
    job_b = mod.get_job(items[1]["job_id"])
    assert job_b.phase == ru.PHASE_ARMED, (job_b.phase, job_b.reason, job_b.last_error)
    assert job_b.reason not in ("alias_partial", "rebuild_exhausted"), (job_b.reason, job_b.last_error)
    link = os.path.join(content, "B.mkv")
    target = os.path.join(dst, "Show", "B.mkv")
    assert [mod._norm(p) for p in job_b.alias_paths] == [mod._norm(link)], job_b.alias_paths
    assert afs.alias_points_to(link, target), "后发组的别名必须建在自己的原路径下并指向目标数据"


def test_batch_shared_folder_single_member_sibling_keeps_own_source(tmp_path, monkeypatch):
    """同批迁移同文件夹, 后发组只有一个成员(单成员 direct): job.src 同样等于账面根"""
    pin_disk_usage(monkeypatch)
    _stub_probe_pass(monkeypatch)
    mgr, client, src, dst, content, files_a = relocate_env(tmp_path, state="uploading")
    mod = mgr.host.get("relocate")
    _spy_spawn(mod, [])
    files_b = _sibling_group(mgr, client, src, ("HC", ), "B.mkv")

    items = mod.relocate_execute(["HA", "HC"], dst)
    assert [i["cls"] for i in items] == ["started", "started"], items
    job_b = mod.get_job(items[1]["job_id"])
    assert job_b.hashes == ("HC", ), job_b.hashes
    assert mod._norm(job_b.src) == mod._norm(src), (f"后发单成员组源位置被解析成先发 job 的目标位置: src={job_b.src} dst={job_b.dst}")

    _simulate_moved(mgr, dst, files_a, content, mover="HA")
    _simulate_moved(mgr, dst, files_b, content, mover="HC")
    _run_ticks(mod, 8)
    job_b = mod.get_job(items[1]["job_id"])
    assert job_b.phase == ru.PHASE_DONE and job_b.reason == "direct", (job_b.phase, job_b.reason)
    assert mod._norm(job_b.src) == mod._norm(src)


def test_batch_shared_folder_mixed_groups_all_keep_own_source(tmp_path, monkeypatch):
    """生产形态复刻: 同文件夹多成员组与单成员组混排, 一次请求迁走 —— 每个组的 job.src 都等于
    账面根, 多成员组的别名各建各的原路径下并武装, 单成员组 direct 收口"""
    pin_disk_usage(monkeypatch)
    _stub_probe_pass(monkeypatch)
    mgr, client, src, dst, content, files_a = relocate_env(tmp_path, state="uploading")
    mod = mgr.host.get("relocate")
    _spy_spawn(mod, [])
    # (mover, 其余成员或 None, 文件名)
    layout = [("HC", "HD", "E06.mkv"), ("HE", None, "E01.mkv"), ("HF", "HG", "E02.mkv"), ("HH", None, "E03.mkv")]
    files_of = {
        mover: _sibling_group(mgr, client, src, (mover, other) if other else (mover, ), fname)
        for mover, other, fname in layout
    }

    items = mod.relocate_execute(["HA", "HC", "HE", "HF", "HH"], dst)
    assert [i["cls"] for i in items] == ["started"] * 5, items
    jobs = [mod.get_job(i["job_id"]) for i in items]
    assert [len(j.hashes) for j in jobs] == [2, 2, 1, 2, 1], [j.hashes for j in jobs]
    assert all(mod._norm(j.src) == mod._norm(src) and j.dst == dst for j in jobs), [(j.src, j.dst) for j in jobs]

    _simulate_moved(mgr, dst, files_a, content, mover="HA")
    for mover, _other, _fname in layout:
        _simulate_moved(mgr, dst, files_of[mover], content, mover=mover)
    _run_ticks(mod, 8)

    checks = [
        (jobs[0], ["e00.mkv", "e01.mkv"]),
        (jobs[1], ["E06.mkv"]),
        (jobs[2], []),
        (jobs[3], ["E02.mkv"]),
        (jobs[4], []),
    ]
    for job, fnames in checks:
        cur = mod.get_job(job.job_id)
        if not fnames:
            assert (cur.phase, cur.reason, cur.alias_paths) == (ru.PHASE_DONE, "direct", ()), (cur.phase, cur.reason)
            continue
        assert cur.phase == ru.PHASE_ARMED, (cur.job_id, cur.phase, cur.reason, cur.last_error)
        links = [os.path.join(content, f) for f in fnames]
        assert sorted(mod._norm(p) for p in cur.alias_paths) == sorted(mod._norm(p) for p in links), cur.alias_paths
        for f in fnames:
            assert afs.alias_points_to(os.path.join(content, f), os.path.join(dst, "Show", f))


def test_scope_hit_file_form_requires_membership():
    """逐文件形态: 成员命中 / 非成员不命中 / hashes=() 不命中; 目录别名形态不要求成员"""
    job = _fjob()
    root = OLD + "/Show"
    assert job.scope_hit(OLD, root, hashes=("HA", )) is True
    assert job.scope_hit(OLD, root, hashes=("HC", "HA", "HD")) is True  # 交集非空即命中
    assert job.scope_hit(OLD, root, hashes=("HC", "HD")) is False, "同内容根的别组不是本组成员"
    assert job.scope_hit(OLD, root, hashes=()) is False, "空元组 = 已知不是任何 job 的成员"
    # 路径判据原样保留: landing 非恰等 scope / save_path 不等 src / 直搬恒不命中
    assert job.scope_hit(OLD, OLD + "/Other", hashes=("HA", )) is False
    assert job.scope_hit("R:/elsewhere", "R:/elsewhere/Show", hashes=("HA", )) is False
    direct = _fjob(alias_kind="", plan={"form": ru.FORM_DIRECT})
    assert direct.scope_hit(OLD, root, hashes=("HA", )) is False
    # 账面缺 alias_kind 的历史 job: plan.form 兜底判形态, 成员判据同款
    legacy = _fjob(alias_kind="", plan={"form": ru.FORM_FILE_LINKS})
    assert legacy.scope_hit(OLD, root, hashes=("HA", )) is True
    assert legacy.scope_hit(OLD, root, hashes=("HC", )) is False
    # 目录别名: 整目录重定向, 谁落进去都被重定向 —— 不要求成员(含子目录)
    dir_job = _fjob(alias_kind="dir")
    assert dir_job.scope_hit(OLD, root, hashes=()) is True
    assert dir_job.scope_hit(OLD, root + "/sub/deep", hashes=("HC", )) is True
    # 解析面透传成员判据
    assert ru.resolve_physical(OLD, root, (job, ), hashes=("HA", )) == "T:/phys"
    assert ru.resolve_physical(OLD, root, (job, ), hashes=("HC", )) == OLD

    # covers_members 成员集 = hashes ∪ plan.extra_members(hash 串表, 脏条目跳过)
    carry = _fjob(hashes=("HA", ), plan={"extra_members": ["HX", {"hash": "HY"}, {"x": 1}, "", None]})
    assert carry.covers_members(("HA", )) and carry.covers_members(("HX", )) and carry.covers_members(("HY", ))
    assert not carry.covers_members(("HZ", )) and not carry.covers_members(())
    # hash 账不含 resume_hashes 与 plan.deferred(它们不在 hash 账上; 延后成员按文件表认领,
    # 见 test_scope_hit_file_form_same_files_hit 与 grouping_relocate 的 deferred 守阵)
    pending = _fjob(
        hashes=("HA", ),
        resume_hashes=("HR", ),
        plan={
            "deferred": [{
                "hash": "HD",
                "target": "T:/phys"
            }],
            "extra_members": 5
        }
    )
    assert pending.covers_members(("HA", ))  # 账面坏形(非列表的 extra_members)不炸
    assert not pending.covers_members(("HR", )) and not pending.covers_members(("HD", ))


def test_scope_hit_file_form_same_files_hit():
    """逐文件形态: 声明文件恰是 job 的 plan 文件 -> 命中(hash 不在账上); 文件表不同 / files
    未知 / plan.files 缺失或坏形 -> 不命中(只剩 hash 账)"""
    job = _fjob(plan={"files": [["Show/e00.mkv", 64], ["Show/e01.mkv", 32]]})
    root = OLD + "/Show"
    same = [("Show/e01.mkv", 32), ("Show/e00.mkv", 64)]  # (名, 大小) 可迭代, 顺序无关
    as_map = {"Show/e00.mkv": 64, "Show/e01.mkv": 32}  # Mapping 形态(分组侧的 file_map)
    assert job.covers_files(same) and job.covers_files(as_map)
    assert job.scope_hit(OLD, root, hashes=("HX", ), files=same) is True, "hash 不在账上, 文件表恰等即命中"
    assert job.scope_hit(OLD, root, hashes=(), files=as_map) is True
    assert job.covers((), same) and job.covers(("HA", ))
    # 文件表不同: 少一个 / 多一个 / 同名不同大小 / 同内容根的兄弟组
    other = [
        {
            "Show/e00.mkv": 64
        },
        {
            "Show/e00.mkv": 64,
            "Show/e01.mkv": 32,
            "Show/e02.mkv": 1
        },
        {
            "Show/e00.mkv": 64,
            "Show/e01.mkv": 33
        },
        {
            "Show/e06.mkv": 64
        },
    ]
    assert not any(job.covers_files(f) for f in other)
    assert all(job.scope_hit(OLD, root, hashes=("HX", ), files=f) is False for f in other)
    assert not job.covers(("HX", ), other[0])
    # files 未知(None)/ 空表: 只看 hash
    assert job.scope_hit(OLD, root, hashes=("HX", )) is False
    assert job.scope_hit(OLD, root, hashes=("HX", ), files={}) is False
    assert job.scope_hit(OLD, root, hashes=(), files={}) is False
    # 路径判据原样保留: 文件表恰等但账面根不是该 job 的旧根
    assert job.scope_hit("R:/elsewhere", "R:/elsewhere/Show", hashes=(), files=same) is False
    # 文件名两侧都过平台折叠: Windows 上大小写不同也相等, POSIX 保持敏感
    cased = {"SHOW/E00.MKV": 64, "show/E01.mkv": 32}
    assert job.covers_files(cased) is (os.name == "nt")
    # plan.files 缺失 / 空 / 坏形: 不按文件表命中, hash 账照旧
    for broken in (
        _fjob(),
        _fjob(plan={"files": []}),
        _fjob(plan={"files": "oops"}),
        _fjob(plan={"files": [["Show/e00.mkv", 64], ["Show/e01.mkv", "x"]]}),
        _fjob(plan={"files": [["Show/e00.mkv", 64], ["", 32]]}),
    ):
        assert broken.covers_files(same) is False
        assert broken.scope_hit(OLD, root, hashes=("HX", ), files=same) is False
    assert _fjob().scope_hit(OLD, root, hashes=("HA", ), files=same) is True
    # 入参坏形同样不命中
    for bad in (None, "ab", 5, [("a", None)], [("", 1)], [("a", 1), ("a", 2), ("a", 1)], [("a", 1.5)]):
        assert job.covers_files(bad) is False, bad


def test_file_set_of_rejects_non_int_sizes():
    """P3: 大小坏形(Infinity/NaN/小数/字符串数字)一律按 None 处理, 不抛异常打断整批迁移回执"""
    root = OLD + "/Show"
    normal = {"a.mkv": 64}
    for size in (float("inf"), float("nan"), 1.5, Decimal("1.5"), Decimal("Infinity"), "64"):
        files = {"a.mkv": size}
        assert ru._file_set_of(files) is None, size
        assert ru._file_set_of([("a.mkv", size)]) is None, size
        # 坏形 plan.files: covers_files / scope_hit 不按文件表命中, 也不抛
        broken = _fjob(plan={"files": [["a.mkv", size]]})
        assert broken.covers_files(normal) is False, size
        assert broken.scope_hit(OLD, root, hashes=("HX", ), files=normal) is False, size
        # 坏形入参文件表: 即便账面正常也不命中, 且不抛
        good = _fjob(plan={"files": [["a.mkv", 64]]})
        assert good.covers_files(files) is False, size
        assert good.scope_hit(OLD, root, hashes=("HX", ), files=files) is False, size
    # 守阵: 合法整数大小仍可比, 恰等口径未变
    assert ru._file_set_of(normal) == frozenset({("a.mkv", 64)})
    assert _fjob(plan={"files": [["a.mkv", 64]]}).covers_files(normal) is True


def test_scope_hit_inherited_file_entry_membership():
    """继承条目: 逐文件形态按 covers_members 判成员(前任成员收官时并入 extra_members),
    非成员兄弟组不命中; 目录条目不要求成员"""
    older = "R:/older"
    cur = RelocateJob(
        job_id="j2",
        hashes=("HA", ),
        mover="HA",
        src=CUR,
        dst="R:/final",
        scope=CUR + "/Show",
        alias_kind="file",
        phase=ru.PHASE_ARMED,
        plan={
            "extra_members": ["HX"],
            "inherited":
                [
                    {
                        "job_id": "p1",
                        "src": OLD,
                        "scope": OLD + "/Show",
                        "alias_kind": "file"
                    },
                    {
                        "job_id": "p2",
                        "src": older,
                        "scope": older + "/Show",
                        "alias_kind": "dir"
                    },
                ]
        },
    )
    assert cur.scope_hit(OLD, OLD + "/Show", hashes=("HX", )) is True, "前任成员的账面仍在旧根, 必须解析"
    assert cur.scope_hit(OLD, OLD + "/Show", hashes=("HA", )) is True
    assert cur.scope_hit(OLD, OLD + "/Show", hashes=("HC", "HD")) is False, "旧根上的非成员别组不命中"
    assert cur.scope_hit(OLD, OLD + "/Show", hashes=()) is False
    assert cur.scope_hit(older, older + "/Show/sub", hashes=()) is True


def test_scope_hit_inherited_entry_by_plan_files():
    """继承条目(逐文件形态): 文件表恰等于**本 job**的 plan.files 即命中 —— 前任与本 job 是
    同一组, 文件表相同; 不给继承条目加字段"""
    files = [("Show/e00.mkv", 64)]
    inherited = [{"job_id": "p1", "src": OLD, "scope": OLD + "/Show", "alias_kind": "file"}]
    cur = RelocateJob(
        job_id="j2",
        hashes=("HA", ),
        mover="HA",
        src=CUR,
        dst="R:/final",
        scope=CUR + "/Show",
        alias_kind="file",
        phase=ru.PHASE_ARMED,
        plan={
            "files": [list(f) for f in files],
            "inherited": inherited
        },
    )
    root = OLD + "/Show"
    assert cur.scope_hit(OLD, root, hashes=("HX", ), files=files) is True
    assert cur.scope_hit(OLD, root, hashes=("HX", ), files={"Show/e00.mkv": 64}) is True
    assert cur.scope_hit(OLD, root, hashes=("HX", ), files=[("Show/e06.mkv", 64)]) is False
    assert cur.scope_hit(OLD, root, hashes=("HX", )) is False, "files 未知时只看 hash"
    # 本 job 没有可比的 plan.files: 继承条目同样只剩 hash 账
    bare = replace(cur, plan={"inherited": inherited})
    assert bare.scope_hit(OLD, root, hashes=("HX", ), files=files) is False
    assert bare.scope_hit(OLD, root, hashes=("HA", ), files=files) is True


def test_physical_anchor_membership_gate(tmp_path):
    """搬迁锚点: 非成员兄弟组不解析; hash 成员与文件表恰等的种子解析到前任 dst; 终态账不参与;
    成员判据单点在 scope_hit"""
    mod = _bare_mod(data_dir=str(tmp_path / "data"))
    files = (("Show/e00.mkv", 64), )
    mod._jobs["js"] = _fjob("js", hashes=("HA", "HB"), dst="R:/livedst")
    assert mod._physical_anchor("R:/old", files, ("HC", "HD")) == OLD, "同 save_path 同内容根、文件不同的别组不解析"
    assert mod._physical_anchor("R:/old", files, ()) == OLD
    assert mod._physical_anchor("R:/old", files, ("HB", "HZ")) == "R:/livedst", "hash 成员交集非空即解析到前任 dst"
    # 是成员但作用域不匹配(账面根不是该 job 的旧根): 同样不解析
    mod._jobs["js"] = _fjob("js", hashes=("HA", "HB"), src="R:/elsewhere", dst="R:/otherdst")
    assert mod._physical_anchor("R:/old", files, ("HA", )) == OLD
    mod._jobs["js"] = _fjob("js", hashes=("HA", "HB"), dst="R:/livedst", phase=ru.PHASE_DONE)
    assert mod._physical_anchor("R:/old", files, ("HA", )) == OLD

    # 声明文件恰是前任 plan 文件、但 hash 不在账上的种子(别名窗内新增的同内容辅种): 数据物理在
    # 前任 dst, 锚点同样落到那里; 文件不同或账面没有 plan.files 可比时只剩 hash 账
    mod._jobs["js"] = _fjob("js", hashes=("HA", "HB"), dst="R:/livedst", plan={"files": [list(f) for f in files]})
    assert mod._physical_anchor("R:/old", files, ("HC", )) == "R:/livedst"
    assert mod._physical_anchor("R:/old", (("Show/e06.mkv", 64), ), ("HC", )) == OLD
    mod._jobs["js"] = _fjob("js", hashes=("HA", "HB"), dst="R:/livedst")
    assert mod._physical_anchor("R:/old", files, ("HC", )) == OLD


def test_buckets_key_not_hijacked_by_sibling_job(tmp_path, monkeypatch):
    """先发组的在途 job 不让同文件夹别组的组键漂移: 只选中别组一个成员时仍按整组迁移"""
    pin_disk_usage(monkeypatch)
    _stub_probe_pass(monkeypatch)
    mgr, client, src, dst, content, _files_a = relocate_env(tmp_path, state="uploading")
    mod = mgr.host.get("relocate")
    _spy_spawn(mod, [])
    _sibling_group(mgr, client, src, ("HC", "HD"), "B.mkv")
    assert mod.relocate_execute(["HA"], dst)[0]["cls"] == "started"  # 先发组在途(phase moving)
    dst2 = os.path.join(str(tmp_path), "dst2")
    os.makedirs(dst2)

    _gone, groups = mod._buckets(["HD"])
    got = [sorted(r.hash for r in g) for g in groups]
    assert got == [["HC", "HD"]], f"别组组键被先发 job 解析到它的目标位置, store 查不到组: {got}"
    items = mod.relocate_execute(["HD"], dst2)
    assert items[0]["cls"] == "started", items
    job = mod.get_job(items[0]["job_id"])
    assert set(job.hashes) == {"HC", "HD"}, "只选中一个成员也必须按整组迁移"
    assert job.alias_kind == "file" and mod._norm(job.src) == mod._norm(src), job


def test_buckets_new_same_content_member_rides_with_group(tmp_path, monkeypatch):
    """别名窗内新增的同内容辅种(不在 job 的 hash 账上, 声明文件恰是 job 的 plan 文件): 被选中
    时随整组迁移 —— 不再被当成单成员 direct 单独发起, 前任收官并移交链接工作"""
    pin_disk_usage(monkeypatch)
    mgr, client, mod, j1, spawned, src, dst, content = _armed_env(tmp_path, monkeypatch)
    client.files_map["HC"] = list(client.files_map["HA"])
    hc = FakeTorrent(hash="HC", name="Show", save_path=src, progress=1.0, state="pausedUP")
    client.torrents["HC"] = hc
    seed_store(mgr, [client.torrents["HA"], client.torrents["HB"], hc])
    mgr.host.get("grouping")._assign_new_torrent("HC")
    assert mgr.store.member_to_key["HC"] == mgr.store.member_to_key["HA"], "新增的同内容辅种并进原组"

    _gone, groups = mod._buckets(["HC"])
    got = [sorted(r.hash for r in g) for g in groups]
    assert got == [["HA", "HB", "HC"]], f"窗口内新增的同内容辅种必须随整组走: {got}"
    dst_c = os.path.join(str(tmp_path), "dst_c")
    os.makedirs(dst_c)
    items = mod.relocate_execute(["HC"], dst_c)
    assert items[0]["cls"] == "started", items
    job = mod.get_job(items[0]["job_id"])
    assert set(job.hashes) == {"HA", "HB", "HC"}, "不是单成员 direct"
    assert job.alias_kind == "file" and mod._norm(job.src) == mod._norm(dst), job
    assert mod.get_job(j1).phase == ru.PHASE_SUPERSEDED, "前任收官并移交(有 handover)"


def test_grouping_physical_dir_membership_gate(tmp_path, monkeypatch):
    """归组物理解析同样只认本 job 的成员与同文件表种子: 先发 job 武装重归组时, 同文件夹文件
    不同的兄弟组组键不漂移"""
    pin_disk_usage(monkeypatch)
    _stub_probe_pass(monkeypatch)
    mgr, client, src, dst, content, files_a = relocate_env(tmp_path, state="uploading")
    mod = mgr.host.get("relocate")
    _spy_spawn(mod, [])
    _sibling_group(mgr, client, src, ("HC", "HD"), "B.mkv")

    assert mod.relocate_execute(["HA"], dst)[0]["cls"] == "started"
    _simulate_moved(mgr, dst, files_a, content, mover="HA")
    _run_ticks(mod, 6)
    key_a = mgr.store.member_to_key["HA"]
    assert key_a[0] == dst.replace("\\", "/") and set(mgr.store.groups[key_a]) == {"HA", "HB"}
    key_b = mgr.store.member_to_key["HD"]
    assert key_b[0] == src.replace("\\", "/"), f"别组数据仍在原根, 组键首元不得被带偏: {key_b}"
    assert set(mgr.store.groups[key_b]) == {"HC", "HD"}


def test_precheck_add_file_form_no_hit_dir_form_hit(tmp_path, monkeypatch):
    """添加预检: 待添加的新种子不是任何 job 的成员 —— 逐文件链接形态不再命中作用域(不为它
    探测目标卷剩余), 目录别名形态照旧命中(实际落点 + 目标卷剩余)

    逐文件形态下作用域命中要求落点恰等于内容根(种子根目录名 == job 的内容根目录名),
    所以取这个落点: 新旧语义的差别只来自成员判据。观测面取 disk_usage 调用记录 ——
    scope_job 的唯一消费就是探目标卷剩余。
    """
    pin_disk_usage(monkeypatch)
    probed = []
    pinned = fa_mod.LocalFileAccess.disk_usage
    monkeypatch.setattr(
        fa_mod.LocalFileAccess, "disk_usage", lambda self, path: probed.append(path) or pinned(self, path)
    )
    mgr, client, src, dst, content, _ = relocate_env(tmp_path, data_dir=False)
    mod = mgr.host.get("relocate")
    # 逐文件链接形态: 落点恰等内容根, 路径判据成立 —— 成员判据(空元组)把它挡下
    mod.register_job(
        RelocateJob(
            job_id="j3", hashes=("HA", ), mover="HA", src=src, dst=dst, scope=content, alias_kind="file", phase="moved"
        )
    )
    r = mod.precheck_add(src, "Show")
    assert probed == [], f"逐文件链接不重定向目录, 待添加种子不命中它的作用域: {probed}"
    assert r["cls"] == "ok", r
    # 目录别名形态: 整目录重定向, 不要求成员, 照旧命中(确认框带实际落点与目标卷剩余)
    mod._jobs.clear()
    mod.register_job(
        RelocateJob(
            job_id="j1", hashes=("HA", ), mover="HA", src=src, dst=dst, scope=content, alias_kind="dir", phase="armed"
        )
    )
    r = mod.precheck_add(src, "Show")
    assert r["cls"] == "confirm" and r["reasons"][0]["gate"] == "finalize_window", r
    assert os.path.normcase(r["actual_path"]) == os.path.normcase(os.path.join(dst, "Show")), r
    assert r["volume_free"] is not None and probed == [dst], (r["volume_free"], probed)


def test_start_job_blocks_when_anchor_equals_target(tmp_path, monkeypatch):
    """兜底第一层: 搬迁锚点与目标位置同路径时拒绝发起 —— 零副作用(不暂停、不下发、不建账)"""
    pin_disk_usage(monkeypatch)
    _stub_probe_pass(monkeypatch)
    mgr, client, src, dst, content, _ = relocate_env(tmp_path, state="uploading")
    mod = mgr.host.get("relocate")
    monkeypatch.setattr(mod, "_physical_anchor", lambda *a, **k: dst)
    client.calls.clear()

    items = mod.relocate_execute(["HA", "HB"], dst)
    assert len(items) == 1, items
    item = items[0]
    assert item["cls"] == "blocked", item
    assert [r["gate"] for r in item["reasons"]] == [ru.GATE_ANCHOR_COLLISION], item["reasons"]
    assert "源位置解析结果与目标位置相同" in item["reasons"][0]["text"], item["reasons"][0]
    assert not any(c[0] in ("pause", "set_location", "resume") for c in client.calls), client.calls
    assert mod.jobs_view() == [] and mod.active_jobs() == (), "拒绝发起不得留下 job 账"


def test_build_links_refuses_self_link(tmp_path, monkeypatch):
    """兜底第二层: 建链位与目标是同一路径时不发起 create(两种形态), 走既有失败路径
    (回滚 -> armed + alias_partial); 目录别名支的占位 rmdir 也被挡在自链接拒绝之后"""
    created = []
    monkeypatch.setattr(afs, "create_file_alias", lambda link, target, kind: created.append(("file", link)))
    monkeypatch.setattr(afs, "create_dir_alias", lambda link, target, kind: created.append(("dir", link)))
    mod = _bare_mod(data_dir=str(tmp_path / "data"))
    root = str(tmp_path)

    # 逐文件: 链接位 == 目标
    job = _job(
        "jf",
        phase=ru.PHASE_MOVED,
        src=root,
        dst=root,
        plan={
            "form": ru.FORM_FILE_LINKS,
            "link_kind": "hardlink",
            "files": [["Show/a.mkv", 10]]
        }
    )
    assert mod._build_links(job, {"links": [], "link_pos": 0}) is False
    saved = mod._jobs["jf"]
    assert (saved.phase, saved.reason, saved.attempts, saved.alias_paths) == (ru.PHASE_ARMED, "alias_partial", 1, ())
    assert "链接位与目标同路径, 拒绝自链接" in saved.last_error, saved.last_error
    assert os.path.join(root, "Show", "a.mkv") in saved.last_error, saved.last_error
    assert not os.path.lexists(os.path.join(root, "Show")), "拒绝自链接不得留下任何建链痕迹"

    # 目录别名: 链接位 == 目标 —— 目标侧空的内容根目录不得被当「占位目录」删掉
    scope = os.path.join(root, "Show")
    os.makedirs(scope)
    djob = _job(
        "jd",
        phase=ru.PHASE_MOVED,
        src=root,
        dst=root,
        scope=scope,
        plan={
            "form": ru.FORM_DIR_ALIAS,
            "link_kind": "junction",
            "files": [["Show/a.mkv", 10]]
        }
    )
    assert mod._build_links(djob, {"links": [], "link_pos": 0}) is False
    saved = mod._jobs["jd"]
    assert (saved.phase, saved.reason) == (ru.PHASE_ARMED, "alias_partial"), (saved.phase, saved.reason)
    assert "链接位与目标同路径, 拒绝自链接" in saved.last_error and scope in saved.last_error, saved.last_error
    assert os.path.isdir(scope), "自链接拒绝必须先于「真目录占位」支的 rmdir"
    assert created == [], f"自链接不得发起 create: {created}"

    # 判定本体: 归一后同路径即拒(斜杠形态无关), 不同路径放行
    with pytest.raises(RuntimeError, match="拒绝自链接"):
        mod._guard_self_link("R:/x/a.mkv", "R:\\x\\a.mkv")
    mod._guard_self_link("R:/x/a.mkv", "R:/y/a.mkv")


@pytest.mark.skipif(not infra_utils.is_windows(), reason="大小写变体只在大小写不敏感的 Windows 上是同一路径")  # owner: abacker
def test_start_job_blocks_case_variant_anchor(tmp_path, monkeypatch):
    """兜底第一层用平台折叠口径: 锚点与目标仅大小写不同(Windows 上是同一路径)同样拒绝 ——
    不折叠会放它带着成员走到建链才失败, 那时 qB 已把 mover 的数据搬走"""
    pin_disk_usage(monkeypatch)
    _stub_probe_pass(monkeypatch)
    mgr, client, src, dst, content, _ = relocate_env(tmp_path, state="uploading")
    mod = mgr.host.get("relocate")
    variant = dst[:-1] + dst[-1].swapcase()  # 与目标仅最后一个字符的大小写不同
    assert variant != dst
    monkeypatch.setattr(mod, "_physical_anchor", lambda *a, **k: variant)
    client.calls.clear()

    items = mod.relocate_execute(["HA", "HB"], dst)
    assert items[0]["cls"] == "blocked", items
    assert [r["gate"] for r in items[0]["reasons"]] == [ru.GATE_ANCHOR_COLLISION], items[0]["reasons"]
    assert not any(c[0] in ("pause", "set_location", "resume") for c in client.calls), client.calls
    assert mod.jobs_view() == [], "拒绝发起不得留下 job 账"


@pytest.mark.skipif(not infra_utils.is_windows(), reason="大小写变体只在大小写不敏感的 Windows 上是同一路径")  # owner: abacker
def test_guard_self_link_blocks_case_variant(tmp_path, monkeypatch):
    """兜底第二层同款平台折叠口径: 链接位与目标仅大小写不同同样拒绝自链接, 不发起 create"""
    created = []
    monkeypatch.setattr(afs, "create_file_alias", lambda link, target, kind: created.append(link))
    mod = _bare_mod(data_dir=str(tmp_path / "data"))
    with pytest.raises(RuntimeError, match="拒绝自链接"):
        mod._guard_self_link("R:/x/a.mkv", "r:/X/A.MKV")
    root = str(tmp_path)
    # tmp_path 末位必为数字, swapcase() 对数字无作用 —— 翻转末级目录名中首字母的大小写
    base = os.path.basename(root)
    i = next(i for i, c in enumerate(base) if c.isalpha())
    variant = os.path.join(os.path.dirname(root), base[:i] + base[i].swapcase() + base[i + 1:])
    assert variant != root, f"变体必须与源位置不同: {variant}"
    assert ru._norm(root) == ru._norm(variant), f"Windows 折叠口径下须判为同一路径: {root} vs {variant}"
    job = _job(
        "jc",
        phase=ru.PHASE_MOVED,
        src=root,
        dst=variant,
        plan={
            "form": ru.FORM_FILE_LINKS,
            "link_kind": "hardlink",
            "files": [["a.mkv", 10]]
        },
    )
    assert mod._build_links(job, {"links": [], "link_pos": 0}) is False
    saved = mod._jobs["jc"]
    assert (saved.phase, saved.reason) == (ru.PHASE_ARMED, "alias_partial"), (saved.phase, saved.reason)
    assert "拒绝自链接" in saved.last_error, saved.last_error
    assert created == [], f"自链接不得发起 create: {created}"


def test_rebuild_exhausted_hint_by_last_error(tmp_path):
    """rebuild_exhausted 人读文案按最后一次建链错误分流, 不再把自链接/同名占用说成权限不足"""
    win183 = "[WinError 183] 当文件已存在时，无法创建该文件。: 'H:\\\\x\\\\a.mkv' -> 'H:\\\\x\\\\a.mkv'"
    hint = ru.rebuild_exhausted_hint(win183)
    assert "链接位上已有同名内容" in hint and "不是权限问题" in hint, hint
    assert "链接位上已有同名内容" in ru.rebuild_exhausted_hint("[Errno 17] File exists: 'a.mkv'")
    denied = ru.rebuild_exhausted_hint("[WinError 5] 拒绝访问。: 'R:\\\\x\\\\a.mkv'")
    assert "权限不足" in denied and "拒绝访问" in denied and "同名内容" not in denied, denied
    assert "权限不足" in ru.rebuild_exhausted_hint("[Errno 13] Permission denied: 'a.mkv'")
    generic = "通常是权限不足, 修好后重新发起即可"
    assert ru.rebuild_exhausted_hint("") == generic, "其余: 保留通用说法"
    assert ru.rebuild_exhausted_hint(None) == generic
    assert ru.rebuild_exhausted_hint("[WinError 1314] 客户端没有所需的特权。") == generic
    assert ru.rebuild_exhausted_hint("[WinError 50] 请求不受支持") == generic, "错误码带右中括号精确匹配"
    self_link = ru.rebuild_exhausted_hint("链接位与目标同路径, 拒绝自链接: H:/x/a.mkv -> H:/x/a.mkv")
    assert "同一路径" in self_link and "不是权限问题" in self_link and "同名内容" not in self_link, self_link

    # 接线: 对账达上限时的失败文案带上分流后的提示
    mod = _bare_mod(data_dir=str(tmp_path / "data"))
    mod._apply_reconcile(
        _job("j9", phase=ru.PHASE_ARMED, attempts=ru.REBUILD_MAX_ATTEMPTS, last_error=win183), {}, ru.ACT_REBUILD
    )
    saved = mod._jobs["j9"]
    assert saved.phase == ru.PHASE_FAILED and saved.reason == "rebuild_exhausted"
    assert saved.last_error == f"重建别名已失败 3 次(上限 3) —— 保留现场交人处理: {hint}", saved.last_error
