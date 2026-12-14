"""[RM04-41] 判据单点化同盘真机复验: 四判定面读真 qB 种子/文件清单(环境2/C盘机, 无物理 R:)

计划 26-12-12-2211 §04 判据专用真机用例(用户授权计划外测试, 豁免入池)。本轮只验判据层,
不碰物理 R:、绝不调 _require_r_topology(): 判据链是纯字符串逻辑, save_path/name/files 取自
真 qB 5.2.3(副实例 56590) 真种子 + 真文件清单, job 是按真实路径/真哈希搭的账面 RelocateJob。

四判定面逐条真机断言(每面至少一条, 数据非纯合成, 且可证伪 —— 判据回退到 save_path 等值即
confirm/依赖则必红):
1. alias_dependency_of: 今日场景 —— 同保存根下兄弟种子(内容根在 scope 外) => depends=False /
   actual_path=None / reason=dir_sibling; 清单不可得 => 保守 depends=True; 落 scope 内真重定向
   => depends=True / actual 按 dst 镜像。
2. evaluate_add: 向旧根添加同根兄弟种子 => cls=ok / actual_path=None / 不串到迁移组种子名;
   等值面真重定向 => cls=confirm / actual_path 按 dst 镜像。
3. chain_gate_hits: 兄弟种子不进 hits(候选几何并列), 真依赖仍进; 消费侧 _chain_gate_deps
   同 save_path 多记录、兄弟排前不连累真依赖(逐记录用自身真文件清单裁决)。
4. foreign_gate_passes: 兄弟组不误告警(False); 清单不可得保守过门(True); 真依赖放行进 D4(True)。

真机纪律: src/dst 全在 C 盘 .work/ 工作区; 自造种子打 real-fake 标签并在 finally 删净;
取证副本落 .work/rm04/judgement_same_disk_evidence.json(gitignored), 供报告引用真实数字。

跑法: `commands run real.run -- --case RM04-41 --yes`(不要裸 pytest)。
"""
from __future__ import annotations

import hashlib
import json
import sys
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from auto_qb.config import QbittorrentConfig
from auto_qb.core.modules import relocate_units as ru
from auto_qb.core.modules.relocate_mod import RelocateModule
from auto_qb.core.qbapi import QbApi
from auto_qb.core.qbclient import new_client
from auto_qb.torrents.store import TorrentStore
from lib import guard, instances, torrent
from lib.bencode import encode

pytestmark = [
    pytest.mark.skipif(sys.platform != "win32", reason="真机轨含 Windows 路径语义"),
]

WORK = Path(__file__).resolve().parents[1] / ".work" / "rm04"
EVIDENCE = WORK / "judgement_same_disk_evidence.json"

# 今日场景语义映射(C 盘路径替代 R:/Download/PTing; 组名用 SKIT 代指另一组内容根)
PTING_DIR = "PTing"
DONE_DIR = "Done"
GROUP = "SKIT"  # 迁移组内容根名(别名锚 = save_root/SKIT)
SIBLING = "[SA]His Bad Thoughts Were Heard by Him 2026 1080p x265 AAC 2.0 - StageAbove"
PIECE_LEN = torrent.PIECE_LEN
SMALL = 4096


def _qb_conf(port: int) -> QbittorrentConfig:
    return QbittorrentConfig(host="127.0.0.1", port=port)


def _ctx(port: int):
    """产品形态 ctx: 真 Client + TorrentStore + QbApi + 真 state 容器 + config 段。"""
    client = new_client(_qb_conf(port))
    client.auth_log_in()
    store = TorrentStore(client)
    api = QbApi(client, store)
    conf = SimpleNamespace(
        qbittorrent=_qb_conf(port),
        relocate=SimpleNamespace(assume_shared=False),
    )
    ctx = SimpleNamespace(api=api, store=store, state=SimpleNamespace(data={}), config=conf, dry_run=False)
    return ctx, client


def _build_torrent(top: str, filename: str, size: int, salt: str) -> tuple[bytes, str]:
    """子目录布局多文件种子(单文件成员): 内容根 = save_path/top, 文件清单名 = top/filename。"""
    data = b"".join(torrent.chunks(size, "random", f"{salt}:{filename}"))
    pieces = b"".join(hashlib.sha1(data[i:i + PIECE_LEN]).digest() for i in range(0, len(data), PIECE_LEN))
    info = {
        "name": top,
        "piece length": PIECE_LEN,
        "pieces": pieces,
        "private": 1,
        "files": [{
            "path": [filename],
            "length": size
        }],
    }
    raw = encode({"info": info, "comment": "RM04-41 judgement fixture"})
    ih = hashlib.sha1(encode(info)).hexdigest()
    return raw, ih


def _add_real(client, save_path: Path, top: str, filename: str, salt: str) -> str:
    """真写数据 + 真加种子(real-fake 标签) + 等入库, 返回真 infohash。"""
    raw, ih = _build_torrent(top, filename, SMALL, salt)
    stale = client.torrents_info(torrent_hashes=[ih])
    if stale:
        client.torrents_delete(torrent_hashes=[ih], delete_files=True)
    data_dir = save_path / top
    data_dir.mkdir(parents=True, exist_ok=True)
    torrent.write_file(str(data_dir / filename), SMALL, "random", f"{salt}:{filename}")
    client.torrents_add(
        torrent_files=[raw],
        save_path=str(save_path),
        tags=guard.REAL_FAKE_TAG,
        is_stopped=True,
        use_auto_torrent_management=False,
    )
    deadline = time.monotonic() + 20
    while time.monotonic() < deadline:
        if client.torrents_info(torrent_hashes=[ih]):
            return ih
        time.sleep(0.3)
    raise AssertionError(f"种子未入库: {ih[:8]}")


def _real_files(client, ih: str) -> list[str]:
    """真 qB 文件清单: 相对 save_path 的 posix 路径(含内容根首段)。"""
    return [str(f.get("name")) for f in (client.torrents_files(ih) or [])]


def _real_save_path(client, ih: str) -> str:
    tors = client.torrents_info(torrent_hashes=[ih]) or []
    assert tors, f"取不到真种子 save_path: {ih[:8]}"
    return str(tors[0].save_path)


def _record(payload: dict) -> None:
    WORK.mkdir(parents=True, exist_ok=True)
    data = {}
    if EVIDENCE.is_file():
        try:
            data = json.loads(EVIDENCE.read_text(encoding="utf-8"))
        except ValueError:
            data = {}
    data["RM04-41"] = payload
    EVIDENCE.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def test_rm04_41_judgement_four_faces_same_disk(secondary, workdir):
    """四判定面同盘真机断言: 真 qB 种子/文件清单, 数据可证伪。"""
    assert secondary.version().startswith("v5.2"), f"副实例版本异常: {secondary.version()}"
    ctx, client = _ctx(instances.SECONDARY)

    old_root = workdir / PTING_DIR  # 旧保存根(语义 = R:/Download/PTing, 实为 C 盘)
    dst = workdir / DONE_DIR  # 新位置(同机 C 盘)
    old_root.mkdir(parents=True, exist_ok=True)
    dst.mkdir(parents=True, exist_ok=True)

    added: list[str] = []
    try:
        # 三枚真种子: mover(成员, 已在 dst) / sibling(组外兄弟, 内容根 scope 外) /
        # real_dep(组外真依赖, 内容根 = scope)。兄弟先加入 => by_hash 排前。
        h_sib = _add_real(client, old_root, SIBLING, "another.mkv", "rm41-sib")
        added.append(h_sib)
        h_dep = _add_real(client, old_root, GROUP, "other.mkv", "rm41-dep")
        added.append(h_dep)
        h_mov = _add_real(client, dst, GROUP, "movie.mkv", "rm41-mov")
        added.append(h_mov)

        # 真 qB 数据: save_path / 三份真文件清单
        save_path = _real_save_path(client, h_sib)  # 兄弟的真 save_path = 旧保存根
        save_path_dep = _real_save_path(client, h_dep)
        sib_files = _real_files(client, h_sib)  # ["SIBLING/another.mkv"]
        dep_files = _real_files(client, h_dep)  # ["SKIT/other.mkv"]
        mov_files = _real_files(client, h_mov)  # ["SKIT/movie.mkv"]
        assert sib_files and dep_files and mov_files, "真文件清单取空"
        assert any(n.startswith(SIBLING + "/") for n in sib_files), f"兄弟清单形态异常: {sib_files}"
        assert any(n.startswith(GROUP + "/") for n in dep_files), f"真依赖清单形态异常: {dep_files}"
        assert ru._norm(save_path) == ru._norm(save_path_dep), "兄弟/真依赖不在同一真保存根"

        scope = ru._join(save_path, GROUP)  # 别名锚 = 迁移组内容根
        job = ru.RelocateJob(
            job_id="jr-ebead437e180",
            hashes=(h_mov, ),
            mover=h_mov,
            src=save_path,
            dst=str(dst),
            scope=scope,
            alias_kind="dir",
            alias_paths=(ru._join(scope, "link"), ),
            phase=ru.PHASE_ARMED,
        )
        # plan.files 按真依赖的文件名拼: 新权威 foreign_same_group_of 需要它做文件名交集,
        # 否则 plan 空 -> FSG_UNAVAILABLE 保守放行, f_dep=True 成同义反复(评审 finding)。
        dep_names = [n.rsplit("/", 1)[-1] for n in dep_files]
        view = {
            "src": job.src,
            "scope": job.scope,
            "dst": job.dst,
            "alias_kind": "dir",
            "plan": {
                "form": "file_links",
                "files": [[n, SMALL] for n in dep_names]
            },
        }
        ev: dict = {
            "env": "环境2(C盘机)",
            "port": instances.SECONDARY,
            "version": secondary.version(),
            "save_path_real": save_path,
            "scope": scope,
            "dst": str(dst),
            "real_hashes": {
                "sibling": h_sib,
                "real_dep": h_dep,
                "mover": h_mov
            },
            "real_file_lists": {
                "sibling": sib_files,
                "real_dep": dep_files,
                "mover": mov_files
            },
        }

        # ---- 面 1: alias_dependency_of ----
        v_sib = ru.alias_dependency_of(job, save_path, SIBLING, sib_files)
        assert v_sib["depends"] is False and v_sib["actual_path"] is None, f"兄弟误判依赖: {v_sib}"
        assert v_sib["reason_code"] == ru.DEP_DIR_SIBLING, f"兄弟 reason 非 dir_sibling: {v_sib}"
        v_unavail = ru.alias_dependency_of(job, save_path, SIBLING, [])
        assert v_unavail["depends"] is True and v_unavail["reason_code"] == ru.DEP_FILES_UNAVAILABLE, \
            f"清单不可得未保守依赖: {v_unavail}"
        v_redirect = ru.alias_dependency_of(job, save_path, GROUP, dep_files)
        assert v_redirect["depends"] is True and v_redirect["reason_code"] == ru.DEP_DIR_REDIRECT, \
            f"scope 内真重定向未识别: {v_redirect}"
        expect_actual = ru._join(str(dst), GROUP)
        assert v_redirect["actual_path"] == expect_actual, f"actual 未按 dst 镜像: {v_redirect['actual_path']}"
        ev["face1_alias_dependency_of"] = {
            "sibling": v_sib,
            "unavailable": v_unavail,
            "redirect": v_redirect,
        }

        # ---- 面 2: evaluate_add ----
        add_sib = ru.evaluate_add(ru.AddFacts(save_path=save_path, name=SIBLING, jobs=(job, )))
        assert add_sib["cls"] == ru.CLS_OK and add_sib["actual_path"] is None, \
            f"同根兄弟添加被误拦: {add_sib}"
        assert GROUP not in json.dumps(add_sib, ensure_ascii=False), \
            f"落点串到迁移组种子名 {GROUP}: {add_sib}"
        add_redirect = ru.evaluate_add(ru.AddFacts(save_path=save_path, name=GROUP, jobs=(job, )))
        assert add_redirect["cls"] == ru.CLS_CONFIRM, f"真重定向未弹确认: {add_redirect}"
        assert add_redirect["actual_path"] == expect_actual, \
            f"真重定向 actual 未按 dst 镜像: {add_redirect['actual_path']}"
        ev["face2_evaluate_add"] = {"sibling": add_sib, "redirect": add_redirect}

        # ---- 面 3: chain_gate_hits + 消费侧 _chain_gate_deps ----
        hits_sib = ru.chain_gate_hits(
            [save_path],
            scope,
            equal_root=job.src,
            files_of=lambda _sp: sib_files,
            job=job,
        )
        assert hits_sib == (), f"兄弟种子误进 hits: {hits_sib}"
        hits_dep = ru.chain_gate_hits(
            [save_path],
            scope,
            equal_root=job.src,
            files_of=lambda _sp: dep_files,
            job=job,
        )
        assert save_path in hits_dep, f"真依赖未进 hits: {hits_dep}"

        # 真 store 同步(三枚真 TorrentRecord), 真模块走消费侧逐记录裁决
        ctx.store.refresh(client.torrents_info())
        assert h_sib in ctx.store.by_hash and h_dep in ctx.store.by_hash and h_mov in ctx.store.by_hash
        mod = RelocateModule(ctx)
        deps = mod._chain_gate_deps(job)
        dep_hashes = {h for h, _sp in deps}
        assert h_dep in dep_hashes, f"同 save_path 兄弟排前连累真依赖漏拦: {deps}"
        assert h_sib not in dep_hashes and h_mov not in dep_hashes, f"兄弟/成员误入依赖: {deps}"
        ev["face3_chain_gate"] = {
            "hits_sibling": list(hits_sib),
            "hits_real_dep": list(hits_dep),
            "deps": list(deps),
        }

        # ---- 面 4: foreign_gate_passes(+真消费 _foreign_gate_pass) ----
        f_sib = ru.foreign_gate_passes(save_path, sib_files, scope, job=view)
        assert f_sib is False, f"兄弟组误告警(应静默丢弃): {f_sib}"
        f_unavail = ru.foreign_gate_passes(save_path, [], scope, job=view)
        assert f_unavail is True, f"清单不可得未保守过门: {f_unavail}"
        f_dep = ru.foreign_gate_passes(save_path, dep_files, scope, job=view)
        assert f_dep is True, f"真依赖未放行进 D4: {f_dep}"
        # f_dep 必须走文件名交集(FSG_SAME_ROOT_NAME), 不能靠 plan 空的保守放行同义反复。
        # 直接调权威钉 reason_code, 并用同根异名做可证伪对照: 内容根等值但文件名不在 plan,
        # 若判据退化成「内容根等值就放行」必红。
        dep_plan = view["plan"]["files"]
        v_dep = ru.foreign_same_group_of(save_path, dep_files, scope, dep_plan)
        assert v_dep["reason_code"] == ru.FSG_SAME_ROOT_NAME, f"真依赖未走文件名交集: {v_dep}"
        alien = [f"{GROUP}/not-in-plan.mkv"]
        v_alien = ru.foreign_same_group_of(save_path, alien, scope, dep_plan)
        assert v_alien["same_group"] is False and v_alien["reason_code"] == ru.FSG_SIBLING_FLAT, \
            f"同根异名未被交集判据滤掉(判据退化成内容根等值就放行): {v_alien}"

        from auto_qb.core.modules.relocate_foreign import ForeignHit
        mod._jobs = {job.job_id: job}
        sib_rec = ctx.store.by_hash[h_sib]
        hit = ForeignHit(
            hash=h_sib,
            save_path=save_path,
            scenario="A",
            job_id=job.job_id,
            phase=job.phase,
            old_root=job.src,
            location=job.dst,
        )
        gate_sib = mod._foreign_gate_pass(sib_rec, hit)
        assert gate_sib is False, f"真消费侧兄弟组误告警: {gate_sib}"
        ev["face4_foreign_gate"] = {
            "pure_sibling": f_sib,
            "pure_unavailable": f_unavail,
            "pure_real_dep": f_dep,
            "dep_reason": v_dep["reason_code"],
            "alien_same_group": v_alien["same_group"],
            "alien_reason": v_alien["reason_code"],
            "consumer_sibling": gate_sib,
        }

        ev["result"] = "PASS"
        _record(ev)
    finally:
        if added:
            live = {t.hash for t in (client.torrents_info() or [])}
            kill = [h for h in added if h in live]
            if kill:
                client.torrents_delete(torrent_hashes=kill, delete_files=True)
            deadline = time.monotonic() + 20
            while time.monotonic() < deadline:
                rest = {t.hash for t in (client.torrents_info() or [])} & set(added)
                if not rest:
                    break
                time.sleep(0.3)
