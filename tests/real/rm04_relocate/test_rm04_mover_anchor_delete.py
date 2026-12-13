"""[RM04-42] mover 锚点删净 × 三形态真机用例（环境2/C盘，不依赖物理 R:）

固化报告 26-12-13-1616 §02「三形态全部 PASS」的可回归证据：造 mover(save_path=新位置)
+ 成员(save_path=旧别名) + 组外种子，注入带活动 job 的 ctx，调产品代码路径
QbApi.torrents_delete([成员], delete_files=True)，断言 anchor 自动追加 mover：
成员与 mover 从 qB 消失、新位置真数据删净、组外种子与数据幸存。

三形态: 目录 junction / 文件 symlink / 文件 hardlink。全部在 C 盘 .work/ 工作区，
绝不调 _require_r_topology()。造种打 real-fake 标签并在 finally 删净，取证副本落
.work/rm04/mover_anchor_delete_evidence.json(gitignored)，供报告引用。

跑法: `uv run pytest tests/real/rm04_relocate/test_rm04_mover_anchor_delete.py -q -o addopts="" -m real_machine`
（本目录 conftest 无条件打 real_machine 标，主套件 -m "not real_machine" 默认 deselect，
test.full 收集面干净；显式跑真机需反向选择并清掉 ini 默认 addopts）。
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from auto_qb.config import QbittorrentConfig
from auto_qb.core.qbapi import QbApi
from auto_qb.core.qbclient import new_client
from auto_qb.torrents.store import TorrentStore
from lib import guard, instances, torrent

pytestmark = [
    pytest.mark.real_machine,  # 显式声明真机轨（conftest 钩子亦无条件打标，双保险）
    pytest.mark.skipif(sys.platform != "win32", reason="真机轨含 Windows 路径语义(junction/symlink/hardlink)"),
]

WORK = Path(__file__).resolve().parents[1] / ".work" / "rm04"
EVIDENCE = WORK / "mover_anchor_delete_evidence.json"
ANNOUNCE = "http://127.0.0.1:1/announce"
SMALL = 256 * 1024
DATA_NAME = "groupdata.bin"
OUT_NAME = "outsider.bin"


def _qb_conf(port: int) -> QbittorrentConfig:
    return QbittorrentConfig(host="127.0.0.1", port=port)


def _ctx(port: int, jobs: list):
    """产品形态 ctx: 真 Client + TorrentStore + QbApi（注入带活动 job 的 ctx.relocate）。

    照 test_rm04_judgement_same_disk.py::_ctx 构造；差别仅在给 QbApi 传入 ctx，
    使 _anchor_jobs() 现取到 active_jobs()（anchor 追加的数据源）。
    """
    client = new_client(_qb_conf(port))
    client.auth_log_in()
    store = TorrentStore(client)
    conf = SimpleNamespace(
        qbittorrent=_qb_conf(port),
        relocate=SimpleNamespace(assume_shared=False),
    )
    ctx = SimpleNamespace(
        api=None,
        store=store,
        state=SimpleNamespace(data={}),
        config=conf,
        dry_run=False,
        relocate=SimpleNamespace(active_jobs=lambda: jobs),
    )
    api = QbApi(client, store, ctx)
    ctx.api = api
    return ctx, client, api


def _write_data(path: Path, salt: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"".join(torrent.chunks(SMALL, "random", salt)))
    return path


def _run(*args: str) -> tuple[int, str]:
    r = subprocess.run(list(args), stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    return r.returncode, (r.stdout + r.stderr).decode("gbk", "replace")


def _make_alias(kind: str, oldroot: Path, newloc: Path) -> tuple[bool, Path, Path]:
    """造旧别名位置，返回 (ok, 成员 save_path, 成员数据文件)。"""
    data_new = newloc / DATA_NAME
    if kind == "junction":
        # 目录 junction: oldroot -> newloc；成员文件清单即 groupdata.bin（经 junction 落到真数据）
        oldroot.rmdir()
        rc, _ = _run("cmd", "/c", "mklink", "/J", str(oldroot), str(newloc))
        ok = rc == 0 and oldroot.exists()
        return ok, oldroot, data_new
    if kind == "symlink":
        # 文件级符号链接: oldroot/groupdata.bin -> newloc/groupdata.bin
        rc, _ = _run("cmd", "/c", "mklink", str(oldroot / DATA_NAME), str(data_new))
        ok = rc == 0 and (oldroot / DATA_NAME).is_symlink()
        return ok, oldroot, oldroot / DATA_NAME
    if kind == "hardlink":
        # 文件级硬链接: 同一 inode，两份路径名
        os.link(data_new, oldroot / DATA_NAME)
        return (oldroot / DATA_NAME).exists(), oldroot, oldroot / DATA_NAME
    raise ValueError(kind)


def _add_seed(client, save_path: Path, data_file: Path, salt: str, piece_len: int) -> str:
    """真写数据已在调用前完成；按磁盘文件造种子 + 真加种子(real-fake 标签) + 等入库。"""
    raw, ih = torrent.build_from_path(
        str(data_file), DATA_NAME if data_file.name == DATA_NAME else OUT_NAME, ANNOUNCE, piece_len=piece_len
    )
    stale = client.torrents_info(torrent_hashes=[ih])
    if stale:
        client.torrents_delete(torrent_hashes=[ih], delete_files=True)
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


def _alive(client, ih: str) -> bool:
    return bool(client.torrents_info(torrent_hashes=[ih]))


def _wait_gone(client, ih: str, timeout: float = 30) -> bool:
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if not _alive(client, ih):
            return True
        time.sleep(0.5)
    return False


def _record(alias_kind: str, payload: dict) -> None:
    WORK.mkdir(parents=True, exist_ok=True)
    data = {}
    if EVIDENCE.is_file():
        try:
            data = json.loads(EVIDENCE.read_text(encoding="utf-8"))
        except ValueError:
            data = {}
    data[alias_kind] = payload
    EVIDENCE.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


@pytest.mark.parametrize("alias_kind", ["junction", "symlink", "hardlink"])
def test_rm04_42_mover_anchor_delete(secondary, workdir, alias_kind):
    """三形态逐一：删成员(带文件) -> anchor 追加 mover -> 新位置删净 + 组外幸存。"""
    assert secondary.version().startswith("v5.2"), f"副实例版本异常: {secondary.version()}"
    jobs: list = []
    ctx, client, api = _ctx(instances.SECONDARY, jobs)

    base = workdir / alias_kind
    newloc = base / "newloc"
    oldroot = base / "oldroot"
    outside = base / "outside"
    for d in (newloc, oldroot, outside):
        d.mkdir(parents=True, exist_ok=True)

    data_new = _write_data(newloc / DATA_NAME, f"rm42-{alias_kind}-group")
    data_out = _write_data(outside / OUT_NAME, f"rm42-{alias_kind}-out")

    added: list[str] = []
    ev: dict = {"alias": alias_kind}
    try:
        ok, member_sp, member_file = _make_alias(alias_kind, oldroot, newloc)
        assert ok, f"建链失败: {alias_kind}"
        ev["member_save_path"] = str(member_sp)
        ev["new_location"] = str(newloc)

        # 造种: mover(save_path=新位置) + 成员(save_path=旧别名) + 组外(独立目录)
        # 成员与 mover 声明同一物理文件: 用不同 piece_len 保证 infohash 不撞车（照 d16 验收脚本）
        h_mover = _add_seed(client, newloc, data_new, f"rm42-{alias_kind}-mover", torrent.PIECE_LEN)
        added.append(h_mover)
        h_member = _add_seed(client, member_sp, member_file, f"rm42-{alias_kind}-member", torrent.PIECE_LEN * 2)
        added.append(h_member)
        h_out = _add_seed(client, outside, data_out, f"rm42-{alias_kind}-outsider", torrent.PIECE_LEN)
        added.append(h_out)
        assert h_mover != h_member != h_out, "种子 infohash 撞车"

        # 建账: 让 store.get(mover) 有记录（anchor 追加前置条件）；走产品 apply_sync
        ctx.store.apply_sync(api)
        assert ctx.store.get(h_mover) is not None, "mover 未入快照, anchor 无法追加"
        assert ctx.store.get(h_member) is not None, "成员未入快照"

        # 活动 job: hashes 含成员、mover 指向 mover hash、非终态
        jobs.append(
            SimpleNamespace(
                hashes=(h_member, ),
                resume_hashes=(),
                plan=None,
                mover=h_mover,
                is_terminal=False,
            )
        )

        # 只删成员(带文件) —— 产品删除代码路径，anchor 应追加 mover 下发
        api.torrents_delete(torrent_hashes=[h_member], delete_files=True)

        # 真机断言（每条可证伪：anchor 不追加则 mover 仍在 qB、新位置数据不删）
        gone_member = _wait_gone(client, h_member)
        gone_mover = _wait_gone(client, h_mover)
        new_data_deleted = not data_new.exists()
        out_alive_qb = _alive(client, h_out)
        out_data_alive = data_out.exists()
        ev.update(
            {
                "member_gone_from_qb": gone_member,
                "mover_gone_from_qb": gone_mover,
                "new_location_data_deleted": new_data_deleted,
                "outsider_still_in_qb": out_alive_qb,
                "outsider_data_alive": out_data_alive,
            }
        )
        assert gone_member, "成员未从 qB 消失"
        assert gone_mover, "mover 未从 qB 消失(anchor 未追加?)"
        assert new_data_deleted, f"新位置数据未删净: {data_new}"
        assert out_alive_qb, "组外种子被误删"
        assert out_data_alive, "组外数据被误删"

        ev["result"] = "PASS"
        _record(alias_kind, ev)
    finally:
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
