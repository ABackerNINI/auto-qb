"""[RM04-44] v3 存量 mismatch 账经 state schema v3→v5 逐级迁移自愈(升级场景, L2)

环境2(C盘机 56589/56590)可跑: 全部落点走 case 目录(.work/rm04/rm04_44), 不依赖 R: 盘,
不起 junction/symlink, 不碰生产 state.json。复用 rm04_relocate 片的造种/清场助手与双实例守卫。

与 RM04-38 的区别: RM04-38 测「启动清孤儿账」(job 消失/终态触发), 本例测「版本 patch 清账」——
停机态注入生产形态的 v3 state(schema_version=3 / relocate.model_version=1 / 多条 mismatch,
job 全 armed 且种子全在 qB 快照内 => 启动清孤儿账与全量扫都不可能代劳), 启动后断言加载期
v3→v5 逐级迁移独力完成: v3→v4 清 mismatch + 退役 model_version, v4→v5(第 6 踩根治)
再幂等清一次重落 mismatch, 终态 mismatch 清空、model_version 退役、schema=5、A/B 动作账
原样保留、WebUI 陈旧 foreign 行消失。判据版本变更纳入 state.schema_version 逐级迁移(计划
26-12-13-2231 + 根治 issue 26-12-14-2023)。

前置: 环境2 双实例在线(没起先 commands run real.up -- --port <白名单端口>); 副实例无
      real-fake 残留; 串行锁 + 环境 fixture 生效。
副作用: 预热起停生成 state.json 底座; 停机态整段注入 v3 shape(jobs + foreign.notified 4 条
      [3 mismatch + 1 B] + schema_version=3 + model_version=1); 再起一个产品进程(WEB 开,
      relocate.enabled=true); 副实例数枚假种子(连数据删)。A 动作账受既有启动清孤儿账管辖,
      不注入以隔离本例(patch 保留 A/B 的契约由单测 v3_v4_clears_mismatch 精确锁定)。
回滚: 产品进程停止(AppProc.stop, 禁 taskkill) + real-fake 删净 + case 树删净(purge_tree)。
失败判据: mismatch 未被 patch 清 / B 被误清 / schema 未盖 v5 / model_version 仍在 /
      WebUI 陈旧 foreign 行未消失 / 产品崩溃; 前提不成立显式红, 不伪装 PASS。

跑法: commands run real.run -- --case RM04-44 --yes (不要裸 pytest)
"""
from __future__ import annotations

import json
import re
import sys
import time
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import test_rm04_relocate as M  # noqa: E402
from lib import app, guard, instances  # noqa: E402
import test_rm04_foreign_startup_selfheal as SH  # noqa: E402  (复用守卫/读账助手)

pytestmark = [
    pytest.mark.skipif(sys.platform != "win32", reason="真机轨: 环境2(C盘机) Windows 双实例"),
]

SLICE_EV = HERE.parent / ".work" / "rm04" / "foreign"


def _state(case: Path) -> dict:
    sp = case / "data" / "state.json"
    return json.loads(sp.read_text(encoding="utf-8")) if sp.is_file() else {}


def test_rm04_44_schema_patch_mismatch_selfheal(secondary, workdir):
    """[RM04-44] v3 存量 mismatch 经 schema v3→v5 逐级迁移自愈(停机注入 -> 启动 -> 清账/保留/换代)"""
    case = M.case_dir("rm04_44")
    ev: dict = {"case": str(case)}
    p = None
    try:
        qb = M.qbfake()
        assert not M.rm_all_fakes(qb), "开跑前 副实例 有 real-fake 残留, 先清场"
        SH._guard_online()

        cfg, web_port = M.write_cfg(case, relocate=True)
        noise = case / "noise"
        old = case / "old_root"
        moved = case / "moved"
        noise.mkdir(parents=True, exist_ok=True)

        # 4 枚无数据假种子全在快照内、旧根不重合: 排除「种子消失清条目」与全量扫重判代劳。
        # A 动作账不注入 —— 它受既有「启动清孤儿账」逻辑管辖, 会干扰本例对版本 patch 的隔离验证;
        # patch「只清 mismatch、保留 A/B」的契约由单测 v3_v4_clears_mismatch 精确锁定。
        seeds = {
            "mis1": ("f44_mis1.bin", "f44mis1"),
            "mis2": ("f44_mis2.bin", "f44mis2"),
            "mis3": ("f44_mis3.bin", "f44mis3"),
            "b": ("f44_b.bin", "f44b"),
        }
        hs = {k: M.fake_no_data(qb, name, 4096, noise, salt) for k, (name, salt) in seeds.items()}
        assert len(set(hs.values())) == len(hs), "假种子 infohash 撞车"
        M.wait_until(lambda: len(qb.torrents()) >= len(hs), 30, "qB 未收录假种子")
        ev["seeds"] = {k: v[:8] for k, v in hs.items()}

        # 预热起停生成合法 state.json 底座
        p = app.start(cfg, case, graceful_after=6.0)
        rc = p.wait(90)
        assert rc == 0, f"预热起停退出码 {rc}:\n{p.log()[-600:]}"
        p = None
        sp = case / "data" / "state.json"
        assert sp.is_file(), "预热退出后 state.json 没落盘"

        # 停机态注入 v3 形态: schema_version=3 + model_version=1 + 1 个 armed job + 5 条账
        # mismatch 挂 armed job、种子在快照内 => 启动清孤儿账与全量扫都不清它, 只有版本 patch 清。
        now = time.time()
        data = json.loads(sp.read_text(encoding="utf-8"))
        data["schema_version"] = 3
        rel = data.setdefault("relocate", {})
        rel["model_version"] = 1
        jobs = rel.setdefault("jobs", {})
        jobs.clear()
        job_id = "rm04c44armed"
        jobs[job_id] = {
            "id": job_id,
            "phase": "armed",
            "src": old.as_posix(),
            "dst": moved.as_posix(),
            "scope": old.as_posix(),
            "alias_kind": "file",
            "alias_paths": [],
            "hashes": [],
            "resume_hashes": [],
            "extra_members": [],
            "inherited": [],
            "plan": {
                "form": "file_links",
                "files": ["f.bin"]
            },
            "updated_at": now,
        }
        notified = rel.setdefault("foreign", {}).setdefault("notified", {})
        notified.clear()
        spec = (
            ("mis1", "mismatch", job_id),
            ("mis2", "mismatch", job_id),
            ("mis3", "mismatch", job_id),
            ("b", "B", job_id),  # B 一律保留, 验证 patch 不误伤动作账
        )
        for key, kind, jid in spec:
            notified[hs[key]] = {
                "root": old.as_posix(),
                "kind": kind,
                "job_id": jid,
                "phase": "armed",
                "location": moved.as_posix(),
                "first_seen": now,
            }
        sp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        assert set(SH._notified(case)) == set(hs.values()), "注入账未落盘"
        ev["injected"] = {"schema": 3, "model_version": 1, "notified": len(notified)}

        # 启动: 加载期跑 v3→v4→v5 逐级迁移, 结果随 materialize 写盘(start_all 前)
        n_start = len(re.findall(r"整组迁移已启用", M.log_text(case)))
        p = app.start(cfg, case)
        assert p.wait_web(40), f"WEB 没起来:\n{p.log()[-800:]}"
        M.wait_until(
            lambda: len(re.findall(r"整组迁移已启用", M.log_text(case))) > n_start,
            20,
            "重启后没有新的 relocate 启动日志行",
        )

        # 断言 1: 盘面迁移结果 —— mismatch 全清、B 保留、model_version 退役、schema=5
        def _patched():
            d = _state(case)
            if d.get("schema_version") != 5:
                return None
            return d

        d = M.wait_until(_patched, 30, lambda: f"schema 未盖 v5: {_state(case).get('schema_version')}")
        nt = (d.get("relocate") or {}).get("foreign", {}).get("notified", {})
        for key in ("mis1", "mis2", "mis3"):
            assert hs[key] not in nt, f"mismatch 未被 patch 清: {key} {hs[key][:8]}"
        ent = nt.get(hs["b"])
        assert ent is not None and ent.get("kind") == "B", f"B 动作账被误清/漂移: {ent}"
        assert "model_version" not in (d.get("relocate") or {}), "model_version 未退役"
        ev["patched"] = {"schema": d["schema_version"], "mismatch_left": 0, "kept": ["B"]}

        # 断言 2: WebUI 陈旧 foreign 行消失(mismatch 三枚), B 行仍在
        M.wait_until(lambda: M.member_detail(web_port, hs["b"]) is not None, 30, "快照未收录 B 种子")
        for key in ("mis1", "mis2", "mis3"):
            det = M.member_detail(web_port, hs[key])
            assert det is not None, f"WebUI 快照缺种子: {key}"
            assert det.get("relocate") is None, f"WebUI 仍有陈旧 foreign 行: {key} -> {det.get('relocate')}"
        db = M.member_detail(web_port, hs["b"]) or {}
        rel_view = db.get("relocate") or {}
        assert rel_view.get("kind") == "B", f"WebUI B 行丢失/漂移: {rel_view}"
        ev["web"] = {"stale_rows": 0, "b_kept": True}
        assert p.alive(), "产品在 patch 自愈过程中崩溃"
        assert "Traceback" not in p.log(), "patch 路径出现未捕获异常堆栈"
        SH._flush(ev, "rm04_44_final")
    finally:
        errs: list[str] = []
        if p is not None:
            try:
                ev["stop_rc"] = p.stop(40)
            except Exception as e:  # noqa: BLE001
                errs.append(f"产品停止失败: {e!r}")
        try:
            ev["seeds_removed"] = M.rm_all_fakes(M.qbfake())
        except Exception as e:  # noqa: BLE001
            errs.append(f"real-fake 清理失败: {e!r}")
        try:
            M.purge_tree(case)
        except Exception as e:  # noqa: BLE001
            errs.append(f"case 清理失败: {e!r}")
        SH._flush(ev, "rm04_44_cleanup")
        if errs:
            raise AssertionError("; ".join(errs))
