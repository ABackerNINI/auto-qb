r"""[RM04-40] 同文件夹多辅种组一次批量整组迁移: 三个组的源位置都是账面根(不被先发 job 串成它的目标), 逐文件硬链接各建各的原路径

issue 26-12-05-0530 真机复刻(L2; 单测守阵 tests/unit/test_relocate_scope_membership.py)。
生产布局: 一个 save_path 下多个辅种组共用同一个子文件夹 —— S\Show\ 下 A.mkv 归组 A
(两成员同内容异 piece_len)、B.mkv 归组 B(同)、C.mkv 归组 C(单成员)。三组内容根同为
S\Show(不专属), 每组 1 个文件(低于阈值 8) => 多成员组走逐文件链接, 同卷即硬链接。
修复前: 同批一次请求里后发组的源位置被先发 job 的作用域解析成它的目标(= 本次目标),
建链自链接撞 WinError 183, 重建耗尽转 rebuild_exhausted, 其余成员原路径的别名没建成。

动作 = 产品 WEB 批量移动端点 POST /api/torrents/bulk(action=location; WebUI 多选
「批量移动位置(整组迁移)」走的那条): 5 个 hash 一次请求, 目标 T 与 S 同卷。

只断言外部可观测事实: 回执 truth / state.json 的 relocate.jobs 账 / 磁盘硬链接
(st_ino + st_nlink)/ 产品日志 / GET /api/groups。基座助手全部复用 test_rm04_relocate。

种子归属: 测试实例是多 clone 共用的一套 —— 开跑只清**本 clone** RM04 落点下的 real-fake
残留, 收尾只删本次自造的种子; 别的 clone 留在副实例的 real-fake 种子原样不动, 并断言收尾
后仍在(删别人落点下的数据等于跨 clone 写操作)。

证据: 设了环境变量 QBT_REAL_EVIDENCE_DIR=<仓库外目录> 才把证据 JSON 写到那里(回执摘要 /
三个 job 账 / 硬链接判定 / 日志命中 / 分组视图), 不设零落盘; 用例目录收尾一律删净。

前置: 白名单双实例在线且 connection_status 非 disconnected(real.guard 先过); 副实例可写;
      产品 WEB 起在用例临时配置(relocate.enabled=true, alias_file_threshold 默认 8)。
副作用: 副实例 5 枚 real-fake 假种子(连数据, 收尾删); qB 真搬三个文件(S -> T, 同卷);
      S\Show 下留 2 条硬链接(随用例目录删除); 一个产品进程 + 它拉起的回收 daemon
      (规格目录删净后宽限 60s 自退, 不在外部强杀)。
回滚: 产品退出 -> 删本次自造的 real-fake 种子(连数据) -> 核副实例 BT_backup 无新增的
      逐种子残留 -> 等回收 daemon 自退后删净用例目录树(purge_tree 不递归删穿链接)
      -> 核别人的 real-fake 种子还在。
失败判据: 回执非 ok / 非 3 项 started / 有 blocked、confirm、probing、skip、accepted;
      任一 job 的 src 不等于 S 或 dst 不等于 T; 组 A/B 未到 armed 或 reason 非空
      (alias_partial / rebuild_exhausted); 组 C 未 done/direct; mover 账面未到目标或多成员组
      其余成员账面离开原根; 原路径 A.mkv、B.mkv 不是
      与目标同名文件同 inode 的硬链接; C.mkv 原路径仍在或目标缺失; 日志出现「建链接失败」;
      分组视图组 A/B 未各归各组成员、组键相同或组键首元不是 T; 收尾不净或动了别人的种子。

跑法: commands run real.run -- --case RM04-40 --yes (不要裸 pytest)
"""
from __future__ import annotations

import json
import os
import re
import sys
import time
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))  # lib(真机基座; 收集期 import 无副作用)
sys.path.insert(0, str(HERE))  # test_rm04_relocate(片内基座, 模块级有内存盘探针, 用例体内才导入)

from lib import app, guard, instances  # noqa: E402

pytestmark = [
    pytest.mark.skipif(sys.platform != "win32", reason="真机轨: Windows 双实例 + NTFS 硬链接语义")  # owner: abacker
]

CASE_NAME = "rm04_40"
SIZE = 256 * 1024
EVIDENCE_ENV = "QBT_REAL_EVIDENCE_DIR"
LINK_FAIL = "建链接失败"
ARMED = "已武装收尾"
DIRECT_DONE = "单成员组迁移完成"
ISSUED = "迁移发起"
_PER_SEED_FILE = re.compile(r"^[0-9a-fA-F]{40}\.(torrent|fastresume)(\.bak)?$")


def _guard_online() -> None:
    """开工闸: 双实例端口白名单 + connection_status 非 disconnected(规程 2.4 假红陷阱)。"""
    for port in (instances.PRIMARY, instances.SECONDARY):
        guard.check_port(port)
        status = guard.check_online(instances.make(port))
        assert status != "disconnected", f"{port} connection_status=disconnected(假红陷阱), 拒跑"


def _bt_backup() -> Path:
    """副实例 BT_backup(与基座 write_cfg 同一派生: env_registry EXE -> portable profile)。"""
    return Path(guard.EXE[instances.SECONDARY]).parent / "profile" / "qBittorrent" / "data" / "BT_backup"


def _bt_backup_seeds() -> set[str]:
    """BT_backup 里逐种子文件名(.torrent / .fastresume 及其 .bak); 与用例无关的文件不在口径内。"""
    root = _bt_backup()
    return {p.name for p in root.iterdir() if _PER_SEED_FILE.match(p.name)} if root.is_dir() else set()


def _fakes(M, qb) -> dict[str, dict]:
    """副实例里全部 real-fake 种子(hash -> qB 条目), 不分谁造的。"""
    return {t["hash"]: t for t in qb.torrents() if M.TAG in M._tags_of(t)}


def _fakes_under(M, qb, root: Path) -> dict[str, dict]:
    """real-fake 种子里 save_path 落在 root 下的那些(hash -> qB 条目)。"""
    base = M.norm(root) + "/"
    return {h: t for h, t in _fakes(M, qb).items() if M.norm(t.get("save_path") or "").startswith(base)}


def _rm_seeds(M, qb, hashes: list[str]) -> list[str]:
    """按 hash 删 real-fake 种子(连数据)并等删除生效; 返回删掉的 hash。"""
    for h in hashes:
        qb.delete(h, delete_files=True)
    if hashes:
        M.wait_until(
            lambda: not [h for h in hashes if qb.torrent(h)], 15, f"real-fake 删除未生效: {[h[:8] for h in hashes]}"
        )
    return list(hashes)


_JOB_KEYS = ("phase", "reason", "src", "dst", "hashes", "mover", "alias_kind", "alias_paths")
_RECEIPT_KEYS = (
    "cls", "job_id", "phase", "mover", "hashes", "save_path", "target", "form", "alias_kind", "link_count", "notes",
    "reasons"
)


def _brief(d: dict, keys) -> dict:
    """证据用瘦身: 只留关心的键(回执项 / job 账)。"""
    return {k: d.get(k) for k in keys}


def _hardlink_fact(link: Path, data: Path) -> dict:
    """硬链接判定输入: 两个路径的 (st_dev, st_ino) 与链接数(同一文件 => 同 inode, nlink 相等且 >= 2)。"""
    sl, sd = os.stat(link), os.stat(data)
    return {
        "link": str(link),
        "data": str(data),
        "link_ino": sl.st_ino,
        "data_ino": sd.st_ino,
        "link_dev": sl.st_dev,
        "data_dev": sd.st_dev,
        "link_nlink": sl.st_nlink,
        "data_nlink": sd.st_nlink,
        "same_file": (sl.st_dev, sl.st_ino) == (sd.st_dev, sd.st_ino),
    }


def _flush(ev: dict) -> None:
    """证据: 总是打印(失败时随用例输出可见); 只有给了 QBT_REAL_EVIDENCE_DIR 才落盘到仓库外。"""
    text = json.dumps(ev, ensure_ascii=False, indent=2, default=str)
    print(f"\n[RM04-40 evidence]\n{text}")
    out = os.environ.get(EVIDENCE_ENV, "").strip()
    if not out:
        return
    d = Path(out)
    d.mkdir(parents=True, exist_ok=True)
    (d / f"{CASE_NAME}_{time.strftime('%Y%m%d_%H%M%S')}.json").write_text(text, encoding="utf-8")


def _at_exit(M, case: Path, qb, hashes: list[str]) -> dict:
    """失败现场快照(只在用例体内抛错时采): qB 侧各枚种子的状态/落点 + state.json 的 job 账 + 产品日志尾。"""
    return {
        "torrents": {
            h[:8]: {
                k: (qb.torrent(h) or {}).get(k)
                for k in ("state", "save_path", "progress")
            }
            for h in hashes
        },
        "jobs_on_disk": {
            jid: _brief(j, _JOB_KEYS)
            for jid, j in M.jobs_on_disk(case).items()
        },
        "log_tail": [ln for ln in M.log_text(case).splitlines() if "relocate" in ln.lower()][-60:],
    }


def _purge_until_gone(M, case: Path, timeout: float) -> bool:
    """反复删用例目录树直到删净。

    回收 daemon 起来后一直开着 <data_dir>/logs/recycle_daemon.log; 规格文件删掉后它要
    宽限 60s 才自退(不在外部强杀), 期间日志文件删不掉 —— 等它自己退出后再删。"""
    def gone():
        M.purge_tree(case)
        return not case.exists()

    return M.wait_until(gone, timeout, lambda: f"用例目录未删净(回收 daemon 未退?): {[str(p) for p in case.rglob('*')][:8]}")


def test_rm04_40_shared_folder_groups_batch_relocate():
    r"""[RM04-40] 同文件夹多辅种组一次批量整组迁移(断言明细见模块 docstring)

    前置: 双实例在线 + 产品 WEB 起在用例临时配置 + 同文件夹三个组的假种子已校验完成并各归各组。
    副作用 / 回滚 / 失败判据: 见模块 docstring 四行契约。
    """
    import test_rm04_relocate as M

    _guard_online()
    qb = M.qbfake()
    case = M.case_dir(CASE_NAME)
    t0 = time.monotonic()
    ev: dict = {"case": str(case), "timeline": {}}

    def mark(name: str) -> None:
        ev["timeline"][name] = round(time.monotonic() - t0, 1)  # 各步距开跑的秒数(排时序用)

    p = None
    hashes: list[str] = []
    fakes_before: dict[str, dict] = {}
    bt_before: set[str] = set()
    mine: set[str] = set()
    try:
        # ---- 开跑清场: 只清本 clone RM04 落点下的 real-fake 残留(历次运行/崩溃遗留), 别人的不动
        ev["open_leftovers_removed"] = [h[:8] for h in _rm_seeds(M, qb, sorted(_fakes_under(M, qb, M.WORK)))]
        fakes_before = _fakes(M, qb)
        bt_before = _bt_backup_seeds()
        ev["fakes_before"] = {
            h[:8]: {
                "name": t.get("name"),
                "save_path": t.get("save_path")
            }
            for h, t in fakes_before.items()
        }

        cfg, web_port = M.write_cfg(case, relocate=True)
        p = app.start(cfg, case)
        assert p.wait_web(40), f"WEB 没起来:\n{p.log()[-800:]}"
        assert p.wait_log("整组迁移已启用", 20), f"relocate 启动日志缺失(开关没生效?):\n{p.log()[-600:]}"

        # ---- 造种: 同一 save_path、同一个子文件夹 Show 下的三个组(数据各写一份, 第二成员换 piece_len)
        src = case / "src"  # S: 账面根
        dst = case / "dst"  # T: 目标(与 S 同卷)
        ha1 = M.fake_multi(qb, "Show", [("Show/A.mkv", SIZE)], src, "rm04c40a", write=True)
        mine.add(ha1)
        ha2 = M.fake_multi(qb, "Show", [("Show/A.mkv", SIZE)], src, "rm04c40a", piece_len=32768, write=False)
        mine.add(ha2)
        hb1 = M.fake_multi(qb, "Show", [("Show/B.mkv", SIZE)], src, "rm04c40b", write=True)
        mine.add(hb1)
        hb2 = M.fake_multi(qb, "Show", [("Show/B.mkv", SIZE)], src, "rm04c40b", piece_len=32768, write=False)
        mine.add(hb2)
        hc = M.fake_multi(qb, "Show", [("Show/C.mkv", SIZE)], src, "rm04c40c", write=True)
        mine.add(hc)
        hashes = [ha1, ha2, hb1, hb2, hc]
        assert len(set(hashes)) == 5, f"五枚种子 infohash 没造出五个不同的: {hashes}"
        ev["seeds"] = {"A": [ha1, ha2], "B": [hb1, hb2], "C": [hc]}

        M.wait_complete(qb, hashes, 120)
        layout = (
            ("A", ha1, {ha1, ha2}, "Show/A.mkv"), ("B", hb1, {hb1, hb2}, "Show/B.mkv"), ("C", hc, {hc}, "Show/C.mkv")
        )
        before = {}
        for label, h, members, rel in layout:
            g = M.wait_group(web_port, h, members, 30, f"组 {label} 未成组(前提不成立)")
            assert g["key"] == M.group_key_short(qb, h, [rel]), \
                f"组 {label} 组键短号不符(期望 src+{rel}): {g['key']}"
            before[label] = (qb.torrent(h)["save_path"], (rel, ))
        ev["groups_before"] = {k: {"path": v[0], "files": list(v[1])} for k, v in before.items()}
        assert all(M.norm(v[0]) == M.norm(src) for v in before.values()), f"迁移前组键首元应为账面根: {ev['groups_before']}"
        assert len({v[1] for v in before.values()}) == 3, f"三组文件表应各不相同: {ev['groups_before']}"
        M.wait_store_progress(web_port, hashes, 60)
        for name in ("A.mkv", "B.mkv", "C.mkv"):
            assert (src / "Show" / name).is_file(), f"迁移前源文件不在: {name}"
        mark("seeded_and_grouped")

        # ---- 动作: 一次请求, 5 个 hash 同批发起(WebUI 批量移动位置(整组迁移)走的端点)
        dst.mkdir(parents=True, exist_ok=True)
        result = M.cmd_post_and_wait(
            web_port,
            "/api/torrents/bulk",
            {
                "action": "location",
                "hashes": hashes,
                "location": str(dst),
                "confirm": True
            },
            timeout=60,
        )
        truth = (result or {}).get("truth") or {}
        items = truth.get("results") or []
        summary = truth.get("summary") or {}
        ev["receipt"] = {
            "status": (result or {}).get("status"),
            "error": (result or {}).get("error"),
            "summary": summary,
            "results": [_brief(it, _RECEIPT_KEYS) for it in items],
        }
        assert (result or {}).get("status") == "ok", f"批量迁移回执非 ok: {json.dumps(result, ensure_ascii=False)[:800]}"
        assert summary.get("started") == 3 and summary.get("blocked") == 0, f"回执应为 3 项 started / 0 blocked: {summary}"
        assert all(summary.get(k, 0) == 0 for k in ("confirm", "probing", "skip", "accepted")), \
            f"回执出现待确认/探测中/幂等跳过/待执行: {summary}"
        started = [it for it in items if it.get("cls") == "started"]
        assert sorted(h for it in started for h in it["hashes"]) == sorted(hashes), \
            f"started 项没有覆盖全部 5 个 hash: {json.dumps(items, ensure_ascii=False)[:800]}"
        job_of = {frozenset(it["hashes"]): it["job_id"] for it in started}
        id_a, id_b, id_c = (job_of[frozenset({h1, h2})] for h1, h2 in ((ha1, ha2), (hb1, hb2), (hc, hc)))
        ev["job_ids"] = {"A": id_a, "B": id_b, "C": id_c}
        mark("receipt_ok")

        # ---- 1 + 2: state.json 的 job 账 —— 源位置都是账面根 S(不是 T), 目标都是 T
        job_a = M.wait_job_phase(
            case, id_a, {"armed"}, 120,
            lambda: f"组 A job 未到 armed: {_brief(M.jobs_on_disk(case).get(id_a) or {}, _JOB_KEYS)}"
        )
        job_b = M.wait_job_phase(
            case, id_b, {"armed"}, 120,
            lambda: f"组 B job 未到 armed: {_brief(M.jobs_on_disk(case).get(id_b) or {}, _JOB_KEYS)}"
        )
        job_c = M.wait_job_phase(
            case, id_c, {"done"}, 120,
            lambda: f"组 C job 未到 done: {_brief(M.jobs_on_disk(case).get(id_c) or {}, _JOB_KEYS)}"
        )
        ev["jobs"] = {
            label: {
                "job_id": jid,
                **_brief(job, _JOB_KEYS)
            }
            for label, jid, job in (("A", id_a, job_a), ("B", id_b, job_b), ("C", id_c, job_c))
        }
        mark("jobs_on_disk")
        for label, job, members in (("A", job_a, {ha1, ha2}), ("B", job_b, {hb1, hb2}), ("C", job_c, {hc})):
            assert M.norm(job.get("src")) == M.norm(src), \
                f"组 {label} 的源位置不是账面根(被解析成了先发 job 的目标?): src={job.get('src')} dst={job.get('dst')}"
            assert M.norm(job.get("dst")) == M.norm(dst), f"组 {label} 的目标位置不符: {job.get('dst')}"
            assert set(job.get("hashes") or ()) == members, f"组 {label} job 成员不符: {job.get('hashes')}"
        for label, job in (("A", job_a), ("B", job_b)):
            got = (job.get("phase"), job.get("reason"))
            assert got == ("armed", ""), f"组 {label} 应停在 armed 且 reason 为空(无 alias_partial / rebuild_exhausted): {got}"
        got_c = (job_c.get("phase"), job_c.get("reason"))
        assert got_c == ("done", "direct"), f"组 C 应 done/direct: {got_c}"

        # ---- qB 侧账面: mover(产品选的, 取自 job 账, 不假设是哪一枚)已在目标;
        #      多成员组的其余成员仍指原根 —— 数据经别名读得到, 等 qB 下线窗才由回收 daemon 改写
        save_paths = {}
        for label, job in (("A", job_a), ("B", job_b), ("C", job_c)):
            mover = str(job.get("mover") or "")
            others = [h for h in job["hashes"] if h != mover]
            assert mover in set(job["hashes"]), f"组 {label} job 账缺 mover: {_brief(job, _JOB_KEYS)}"
            M.wait_until(
                lambda mover=mover: M.norm((qb.torrent(mover) or {}).get("save_path")) == M.norm(dst),
                30,
                lambda mover=mover: f"mover save_path 未到目标: {(qb.torrent(mover) or {}).get('save_path')}",
            )
            save_paths[label] = {h[:8]: (qb.torrent(h) or {}).get("save_path") for h in job["hashes"]}
            assert all(M.norm((qb.torrent(h) or {}).get("save_path")) == M.norm(src) for h in others), \
                f"组 {label} 其余成员的账面应仍在原根: {save_paths[label]}"
        ev["qb_save_paths"] = save_paths
        mark("movers_at_dst")

        # ---- 3: 磁盘 —— 原路径是指向目标数据的硬链接; 单成员组的文件原路径已不在
        facts = {}
        for name in ("A.mkv", "B.mkv"):
            fact = _hardlink_fact(src / "Show" / name, dst / "Show" / name)
            facts[name] = fact
            assert fact["same_file"], f"原路径 {name} 与目标同名文件不是同一个文件(硬链接没建成?): {fact}"
            assert fact["link_nlink"] >= 2 and fact["link_nlink"] == fact["data_nlink"], f"{name} 链接数不符: {fact}"
            assert (dst / "Show" / name).stat().st_size == SIZE, f"目标侧 {name} 大小不符"
        assert not os.path.lexists(src / "Show" / "C.mkv"), "单成员组的 C.mkv 搬走后原路径不该再有(更不该留链接)"
        assert (dst / "Show" / "C.mkv").is_file() and (dst / "Show" / "C.mkv").stat().st_size == SIZE, "目标侧缺 C.mkv"
        ev["hardlinks"] = facts
        ev["listing"] = {
            "src_show": sorted(os.listdir(src / "Show")),
            "dst_show": sorted(os.listdir(dst / "Show")),
            "c_mkv_left_at_src": os.path.lexists(src / "Show" / "C.mkv"),
        }

        # ---- 4: 产品日志没有「建链接失败」
        log = M.log_text(case)
        ev["log"] = {
            "link_fail_count": log.count(LINK_FAIL),
            "issued_count": log.count(ISSUED),
            "armed_count": log.count(ARMED),
            "direct_done_count": log.count(DIRECT_DONE),
            "relocate_lines": [ln for ln in log.splitlines() if "relocate" in ln.lower()][-80:],
        }
        assert LINK_FAIL not in log, f"日志出现「建链接失败」: {[ln for ln in log.splitlines() if LINK_FAIL in ln]}"
        assert log.count(ISSUED) == 3, f"「迁移发起」应恰 3 条(三个组各一次): {log.count(ISSUED)}"
        assert all(f"job {jid}: {ARMED}" in log for jid in (id_a, id_b)), "组 A/B 缺「已武装收尾」日志"
        assert f"job {id_c}: {DIRECT_DONE}" in log, "组 C 缺「单成员组迁移完成」日志"

        # ---- 5: 分组视图 —— 组 A 两成员同组、组 B 两成员同组, 两个组键不同(数据都在 T)
        def group_at(h, members, rel):
            g = M.group_row(M.groups_view(web_port), h)
            # 用已知目标 dst 现算短号, 不读 qB 实时 save_path(收尾窗内其形态滞后于产品端组键)
            if g and set(g["members"]) == members and g["key"] == M.group_key_short_of(dst, [rel]):
                return g
            return None

        g_a = M.wait_until(
            lambda: group_at(ha1, {ha1, ha2}, "Show/A.mkv"), 60,
            lambda: f"组 A 未在目标位置成组: {M.group_row(M.groups_view(web_port), ha1)}"
        )
        g_b = M.wait_until(
            lambda: group_at(hb1, {hb1, hb2}, "Show/B.mkv"), 60,
            lambda: f"组 B 未在目标位置成组: {M.group_row(M.groups_view(web_port), hb1)}"
        )
        assert g_a["key"] != g_b["key"], f"组 A 与组 B 的组键相同: {g_a['key']}"
        ev["groups_after"] = {}
        for label, h in (("A", ha1), ("B", hb1), ("C", hc)):
            g = g_a if label == "A" else (g_b if label == "B" else M.group_row(M.groups_view(web_port), hc))
            if g is None:
                ev["groups_after"][label] = None
                continue
            # 组行 key 自 P7 起是不可反解短号: 证据记 key + qB 侧实际 save_path, 不再解 path/files
            ev["groups_after"][label] = {
                "key": g["key"],
                "save_path": (qb.torrent(h) or {}).get("save_path"),
                "members": list(g["members"])
            }
    finally:
        errs: list[str] = []
        err = sys.exc_info()[1]
        if err is not None:  # 用例体内抛了错: 先留现场(产品还在跑, qB / state.json / 日志都是活的)
            ev["failure"] = f"{type(err).__name__}: {err}"[:3000]
            try:
                ev["at_exit"] = _at_exit(M, case, qb, hashes)
            except Exception as e:  # noqa: BLE001 -- 快照失败如实带错, 不掩盖原始失败
                ev["at_exit"] = f"现场快照失败: {e!r}"
        mark("teardown_begin")
        if p is not None:
            try:
                ev["product_stop_rc"] = p.stop(40)
            except Exception as e:  # noqa: BLE001 -- 收尾失败聚合重抛, 不静默
                errs.append(f"产品停止失败: {e!r}")
        try:
            q2 = M.qbfake()
            left = _fakes_under(M, q2, case)  # 本次自造的种子落点都在用例目录下
            left.update({h: t for h, t in _fakes(M, q2).items() if h in mine})
            ev["cleanup_removed"] = [h[:8] for h in _rm_seeds(M, q2, sorted(left))]
            after = _fakes(M, q2)
            lost = sorted(h for h in fakes_before if h not in left and h not in after)
            ev["fakes_after"] = {h[:8]: t.get("name") for h, t in after.items()}
            ev["cleanup_foreign_lost"] = lost
            if lost:
                errs.append(f"动了别的 clone 留在副实例的 real-fake 种子: {lost}")
            try:
                M.wait_until(
                    lambda: not (_bt_backup_seeds() - bt_before), 15,
                    lambda: f"BT_backup 残留: {sorted(_bt_backup_seeds() - bt_before)}"
                )
            except AssertionError as e:
                errs.append(str(e))
        except Exception as e:  # noqa: BLE001 -- 收尾失败聚合重抛, 不静默
            errs.append(f"种子清理/核验失败: {e!r}")
        try:
            if not _purge_until_gone(M, case, 100):
                errs.append("用例目录未删净")
        except AssertionError as e:
            errs.append(str(e))
        ev["cleanup_errors"] = errs
        mark("teardown_end")
        _flush(ev)
        if errs:
            raise AssertionError(f"收尾未净: {'; '.join(errs)}")
