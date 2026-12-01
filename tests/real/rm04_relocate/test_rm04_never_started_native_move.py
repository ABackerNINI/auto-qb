"""[RM04-39] 未开始种子原生改目录: progress=0 + 全量声明文件 stat miss -> 秒级 setLocation, 零 job/零闸门/零延后; 完成但缺文件仍 source_missing(L3)

计划 memory-bank/plans/26-12-01-0425-plan-relocate-not-started-move-false-block.html P4/S1-S5 真机用例。
环境2(C盘机 56589/56590)可跑: 全部落点走 case 目录(.work/rm04/rm04_39), 不依赖 R: 盘,
不起 junction/symlink, 不碰生产 state.json。复用 rm04_relocate 片的造种/清场/断言助手。

判据只认外部可观测事实: qB save_path 真翻到 dst / 产品 WEB 回执 truth / 产品 state.json
的 job 账 / 产品日志的「迁移发起」与「原生 setLocation ->」锚点 / 磁盘无数据文件。
P1 实测排除 fastresume 判据: 本用例额外断言 .fastresume 在加入瞬间即存在, 但产品仍按
progress==0 + 全量 stat miss 放行 —— 存在性只代表已添加, 不代表已开始。

## 测试计划(单测试函数, A 正向 + B 负向对照 + Z 收尾)
- A1 造未开始样本: 无数据 real-fake 种子落 case/src_never, qB 侧暂停保 progress=0;
  断言声明文件与 .!qB 孪生都不在盘上; .fastresume 在 BT_backup 落盘(P1 反证面);
  等产品 store 快照收录 progress=0。
- A2 即时原生改目录: WEB POST /api/torrents/{hash}/location(confirm=false, 不带确认)
  -> status=ok; truth.results 恰 1 条 cls=started, notes 含「未开始种子: 原生改目录(无搬迁)」;
  summary.started>=1 且 blocked=0/accepted=0; reasons 无 source_missing; item.job_id 为空;
  qB save_path 翻到 dst; dst 无数据文件与孪生; 零 job 账; 日志零「迁移发起」;
  「原生 setLocation ->」恰 1 条 —— 单成员+未开始不误拦、不挂延后、不落 job。
- A3 幂等复投: 同 hash 同 dst 再投一次 -> cls=skip; save_path 不动; job 账仍空;
  「原生 setLocation ->」计数不变 —— 重复发起零副作用。
- B 负向对照(完成但声明文件被删): 带数据 real-fake 种子落 case/src_done, 等 qB 与产品
  store 都 progress=1.0; 删掉声明文件(原名与孪生都不在); 同法投 location -> blocked,
  gate=source_missing 且文案含「源文件缺失」; 无 started/accepted; qB save_path 不动;
  零 job; 「原生 setLocation ->」计数不变 —— E2.2 零搬移假成功防护不回退。
- Z 收尾: 产品优雅退出(AppProc.stop, 禁 taskkill) -> real-fake 删净(连数据) ->
  case 树删净(purge_tree 不递归删穿链接) -> 双实例保持在线。

前置: 环境2 双实例在线(没起先 commands run real.up -- --port <白名单端口>); 副实例无
      real-fake 残留; conftest serial 锁 + 环境 fixture 生效。
副作用: 一个产品进程(WEB 开, relocate.enabled=true); 副实例 2 枚 real-fake 种子(连数据删);
      A 腿一次 qB 原生 setLocation(零搬迁); B 腿磁盘声明文件被删; state.json 零 job 账。
回滚: 见 Z 段。
失败判据: A 腿被 source_missing/incomplete 拦、挂 accepted 延后、落 job、出现迁移发起、
      dst 有数据、或 save_path 未翻; A3 幂等被破; B 腿被放行/误判未开始/gate 非
      source_missing; 任一前提不成立(实例离线、种子未进快照、fastresume 未落盘)显式红。

跑法: commands run real.run -- --case RM04-39 --yes (不要裸 pytest)
"""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import test_rm04_relocate as M  # noqa: E402  (复用 RM04 片造种/清场/断言助手)

from lib import app, guard, instances  # noqa: E402

pytestmark = [pytest.mark.skipif(sys.platform != "win32", reason="真机轨: 环境2(C盘机) Windows 双实例")]

CASE_NAME = "rm04_39"
EV = HERE.parent / ".work" / "rm04" / "never_started"
NATIVE_ANCHOR = "原生 setLocation ->"
NEVER_NAME = "rm04c39never.bin"
DONE_PACK = "rm04c39done"
DONE_REL = f"{DONE_PACK}/data/f0.bin"


def _guard_online() -> None:
    """开工闸: 双实例端口白名单 + connection_status 非 disconnected(假红陷阱)。"""
    for port in (instances.PRIMARY, instances.SECONDARY):
        guard.check_port(port)
        status = guard.check_online(instances.make(port))
        assert status != "disconnected", f"{port} connection_status=disconnected(假红陷阱), 拒跑"


def _flush(ev: dict, tag: str) -> None:
    """证据落盘(gitignored .work/rm04/never_started): 时刻后缀防覆写, 取证失败不掩盖断言。"""
    ev["ts"] = time.strftime("%Y-%m-%d %H:%M:%S")
    try:
        EV.mkdir(parents=True, exist_ok=True)
        stamp = time.strftime("%Y%m%d_%H%M%S")
        (EV / f"{CASE_NAME}_{tag}_{stamp}.json"
        ).write_text(json.dumps(ev, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    except Exception as e:  # noqa: BLE001 -- 取证失败如实带错, 不静默吞掉
        print(f"[evidence] 写盘失败: {e!r}", file=sys.stderr, flush=True)


def _summary(result: dict) -> dict:
    return ((result or {}).get("truth") or {}).get("summary") or {}


def _items(result: dict) -> list:
    return ((result or {}).get("truth") or {}).get("results") or []


def test_rm04_39_never_started_native_move():
    """[RM04-39] 未开始种子原生改目录 + 完成但缺文件仍 source_missing(断言明细见模块 docstring)

    前置: 双实例在线 + 副实例无 real-fake 残留 + 产品 WEB 起在 case 端口。
    副作用/回滚/失败判据: 见模块 docstring 四行契约。
    """
    _guard_online()
    qb = M.qbfake()
    assert not M.rm_all_fakes(qb), "开跑前 副实例 有 real-fake 残留, 先清场"
    case = M.case_dir(CASE_NAME)
    ev: dict = {"case": str(case)}
    p = None
    try:
        cfg, web_port = M.write_cfg(case, relocate=True)
        p = app.start(cfg, case)
        assert p.wait_web(40), f"WEB 没起来:\n{p.log()[-800:]}"
        assert p.wait_log("整组迁移已启用", 20), "relocate 启动日志缺失"

        # ---- A1 未开始样本: 声明文件与孪生都不在盘, fastresume 却在(P1 反证面)
        src_never = case / "src_never"
        dst_never = case / "dst_never"
        hn = M.fake_no_data(qb, NEVER_NAME, 256 * 1024, src_never, "rm04c39never")
        qb.pause(hn)  # 钉死从未开始: stoppedDL, progress 0, 零落盘
        collected: set[str] = {hn}
        M.wait_until(lambda: qb.torrent(hn), 30, lambda: f"qB 未收录未开始种子: {hn[:8]}")
        M.wait_until(
            lambda: (qb.torrent(hn) or {}).get("state", "").startswith("stopped"), 20,
            lambda: f"未开始种子未停在 stopped*: {(qb.torrent(hn) or {}).get('state')}"
        )
        tq = qb.torrent(hn) or {}
        assert tq.get("progress") == 0, f"未开始种子 qB 账面 progress != 0: {tq.get('progress')}"
        declared = src_never / NEVER_NAME
        twin = src_never / (NEVER_NAME + ".!qB")
        assert not declared.exists() and not twin.exists(), "未开始样本声明名/孪生名不该在盘上"

        bt_backup = Path(guard.EXE[instances.SECONDARY]).parent / "profile" / "qBittorrent" / "data" / "BT_backup"
        assert bt_backup.is_dir(), f"副实例 BT_backup 不在: {bt_backup}"

        def _fastresume():
            return any(x.name.lower() == f"{hn}.fastresume" for x in bt_backup.glob("*.fastresume"))

        M.wait_until(_fastresume, 30, lambda: f"未开始种子 fastresume 未落盘(P1 取证面): {hn[:8]}")

        def _never_in_store():
            d = M.member_detail(web_port, hn)
            return d if d is not None and d.get("progress") == 0 else None

        M.wait_until(
            _never_in_store, 40, lambda: f"产品 store 未收录未开始样本: {((M.member_detail(web_port, hn) or {}).get('progress'))}"
        )
        ev["A1"] = {
            "hash": hn[:8],
            "state": tq.get("state"),
            "progress": tq.get("progress"),
            "declared_absent": True,
            "twin_absent": True,
            "fastresume_present": True,
        }
        _flush(ev, "A1")

        # ---- A2 即时原生改目录: 零确认、零闸门、零 job、零延后
        native_before = M.log_text(case).count(NATIVE_ANCHOR)
        issued_before = M.log_text(case).count("迁移发起")
        result = M.cmd_post_and_wait(
            web_port, f"/api/torrents/{hn}/location", {
                "location": str(dst_never),
                "confirm": False
            }
        )
        summary = _summary(result)
        items = _items(result)
        assert (result or {}).get("status") == "ok", f"A 腿回执非 ok: {json.dumps(result, ensure_ascii=False)[:600]}"
        assert summary.get("started", 0) >= 1 and summary.get("blocked", 0) == 0 \
            and summary.get("accepted", 0) == 0, f"A 腿 summary 不符: {summary}"
        started = [it for it in items if it.get("cls") == "started"]
        assert len(started) == 1, f"A 腿 started 项数不符: {json.dumps(items, ensure_ascii=False)[:600]}"
        note = " ".join(str(x) for x in (started[0].get("notes") or []))
        assert "未开始种子: 原生改目录(无搬迁)" in note, f"A 腿 note 缺原生改目录口径: {note}"
        assert not started[0].get("job_id"), f"A 腿 started 项不该带 job_id: {started[0]}"
        reasons = [r for it in items for r in (it.get("reasons") or [])]
        assert not any((r or {}).get("gate") == "source_missing" for r in reasons), \
            f"A 腿仍报 source_missing: {reasons}"

        def _moved():
            cur = qb.torrent(hn) or {}
            return cur.get("save_path") if M.norm(cur.get("save_path")) == M.norm(dst_never) else None

        M.wait_until(_moved, 60, lambda: f"A 腿 qB save_path 未翻到 dst: {(qb.torrent(hn) or {}).get('save_path')}")
        assert not (dst_never / NEVER_NAME).exists(), "A 腿 dst 出现数据文件(未开始不该搬数据)"
        assert not (dst_never / (NEVER_NAME + ".!qB")).exists(), "A 腿 dst 出现 .!qB 孪生"
        assert not M.jobs_on_disk(case), f"A 腿落了 job 账: {list(M.jobs_on_disk(case))[:3]}"
        log = M.log_text(case)
        assert log.count("迁移发起") == issued_before, "A 腿出现「迁移发起」(进了 relocate 执行链)"
        assert log.count(NATIVE_ANCHOR) == native_before + 1, \
            f"A 腿原生 setLocation 锚点数不符: {log.count(NATIVE_ANCHOR) - native_before}"
        ev["A2"] = {
            "status": (result or {}).get("status"),
            "summary": summary,
            "note": note[:200],
            "save_path": (qb.torrent(hn) or {}).get("save_path"),
            "jobs": 0,
            "native_anchor_delta": 1,
            "issued_delta": 0,
        }
        _flush(ev, "A2")

        # ---- A3 幂等复投: 同 hash 同 dst 再投一次必须 skip, 零重复下发
        again = M.cmd_post_and_wait(
            web_port, f"/api/torrents/{hn}/location", {
                "location": str(dst_never),
                "confirm": False
            }
        )
        sa = _summary(again)
        ia = _items(again)
        assert sa.get("skip", 0) >= 1 and sa.get("started", 0) == 0, f"A3 summary 不符: {sa}"
        assert all(it.get("cls") != "accepted" for it in ia), f"A3 不该出现 accepted: {ia}"
        assert M.norm((qb.torrent(hn) or {}).get("save_path")) == M.norm(dst_never), "A3 save_path 被改动"
        assert not M.jobs_on_disk(case), "A3 落了 job 账"
        assert M.log_text(case).count(NATIVE_ANCHOR) == native_before + 1, "A3 重复下发了原生 setLocation"
        ev["A3"] = {"summary": sa, "native_anchor_delta": 0, "jobs": 0}
        _flush(ev, "A3")

        # ---- B 负向对照: 完成但声明文件被删 -> source_missing 硬拦(E2.2 不回退)
        src_done = case / "src_done"
        dst_done = case / "dst_done"
        hb = M.fake_multi(qb, DONE_PACK, [(DONE_REL, 256 * 1024)], src_done, "rm04c39done", write=True)
        collected.add(hb)
        M.wait_complete(qb, [hb], 120)
        M.wait_store_progress(web_port, [hb], 60)
        declared_done = src_done / DONE_REL
        assert declared_done.is_file(), f"B 腿声明文件构造前提不成立: {declared_done}"
        declared_done.unlink()
        twin_done = src_done / (DONE_REL + ".!qB")
        assert not declared_done.exists() and not twin_done.exists(), "B 腿删除声明文件后孪生不该在场"

        def _done_snapshot():
            d = M.member_detail(web_port, hb)
            return d if d is not None and d.get("progress") == 1.0 else None

        M.wait_until(
            _done_snapshot, 40,
            lambda: f"B 腿产品快照 progress 不是 1.0: {((M.member_detail(web_port, hb) or {}).get('progress'))}"
        )
        rb = M.cmd_post_and_wait(
            web_port, f"/api/torrents/{hb}/location", {
                "location": str(dst_done),
                "confirm": False
            }
        )
        sb = _summary(rb)
        ib = _items(rb)
        blocked = [it for it in ib if it.get("cls") == "blocked"]
        assert blocked, f"B 腿未拦住: {json.dumps(rb, ensure_ascii=False)[:600]}"
        gates = [r for it in blocked for r in (it.get("reasons") or []) if (r or {}).get("gate") == "source_missing"]
        assert gates, f"B 腿 gate 非 source_missing: {json.dumps(blocked, ensure_ascii=False)[:600]}"
        text = " ".join(str((r or {}).get("text") or "") for r in gates)
        assert "源文件缺失" in text, f"B 腿文案缺「源文件缺失」: {text}"
        assert not [it for it in ib if it.get("cls") in ("started", "accepted")], \
            f"B 腿出现 started/accepted: {json.dumps(ib, ensure_ascii=False)[:600]}"
        assert sb.get("blocked", 0) >= 1, f"B 腿 summary 未计 blocked: {sb}"
        assert M.norm((qb.torrent(hb) or {}).get("save_path")) == M.norm(src_done), "B 腿 save_path 被改动"
        assert not M.jobs_on_disk(case), "B 腿落了 job 账"
        assert M.log_text(case).count(NATIVE_ANCHOR) == native_before + 1, "B 腿误走原生 setLocation(被判成未开始)"
        ev["B"] = {
            "hash": hb[:8],
            "gate": "source_missing",
            "text": text[:200],
            "summary": sb,
            "save_path": (qb.torrent(hb) or {}).get("save_path"),
            "jobs": 0,
            "native_anchor_delta": 0,
        }
        _flush(ev, "B")

    finally:
        errs: list[str] = []
        if p is not None:
            try:
                ev["stop_rc"] = p.stop(40)
            except Exception as e:  # noqa: BLE001 -- 收尾失败聚合重抛, 不静默
                errs.append(f"产品停止失败: {e!r}")
        try:
            ev["seeds_removed"] = M.rm_all_fakes(M.qbfake())
        except Exception as e:  # noqa: BLE001
            errs.append(f"real-fake 种子清理失败: {e!r}")
        try:
            M.purge_tree(case)
        except Exception as e:  # noqa: BLE001
            errs.append(f"case 树清理失败: {e!r}")
        _flush(ev, "Z")
        if errs:
            raise AssertionError(f"收尾未净(Z): {'; '.join(errs)}")
