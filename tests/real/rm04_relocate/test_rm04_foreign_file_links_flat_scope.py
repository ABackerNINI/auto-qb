"""[RM04-43] file_links 平铺退化 job(scope 等于 src)的 foreign 兄弟种子真机复核(issue 26-12-13-1924)

12-13 真机回归: 14819314d 把 _foreign_gate_pass 的视图硬编码 alias_kind=dir,
scope==src 时权威 dir 分支的前缀包含把同根异内容兄弟种子全判 dir_redirect -> D4 误告警 35 条。
本用例按真 qB 5.2.3 真种子 + 真文件清单搭 file_links + scope==src 的账面 job,
断言修复后真消费侧兄弟种子 False / 真同内容 True / 清单不可得 True 保守, 并做可证伪对照:
把视图退回旧 dir 形态时兄弟种子必被误判 True(证明断言不是同义反复)。

同盘 C 盘工作区, 不碰物理 R:, 不调 _require_r_topology(); 只验判据层。
"""
import time

from auto_qb.core.modules import relocate_units as ru
from auto_qb.core.modules.relocate_foreign import ForeignHit
from auto_qb.core.modules.relocate_mod import RelocateModule

from test_rm04_judgement_same_disk import (
    SMALL,
    SIBLING,
    _add_real,
    _ctx,
    _real_files,
    _real_save_path,
    _record,
)


def test_rm04_43_foreign_file_links_flat_scope(secondary, workdir):
    """真 qB 种子驱动 file_links+scope==src 的 foreign 门三形态 + 旧 dir 视图可证伪对照。"""
    assert secondary.version().startswith("v5.2"), f"副实例版本异常: {secondary.version()}"
    ctx, client = _ctx(  # noqa: F841 - ctx 用于 refresh, client 用于加种子
        56590
    )
    old_root = workdir / "PTing5"  # 旧保存根(语义 = R:/Download/PTing5, 实为 C 盘)
    dst = workdir / "Done"
    old_root.mkdir(parents=True, exist_ok=True)
    dst.mkdir(parents=True, exist_ok=True)

    added: list[str] = []
    try:
        # 两枚真种子: mover(成员, 已在 dst, 平铺 zip) / sibling(组外兄弟, 内容根在子目录)
        zip_name = "[非人哉][一汪空气X分子互动][Chap.0001-Chap.1035].zip"
        h_sib = _add_real(client, old_root, SIBLING, "EP01.mkv", "rm42-sib")
        added.append(h_sib)
        h_mov = _add_real(client, dst, zip_name.replace("/", "_"), zip_name, "rm42-mov")
        added.append(h_mov)

        save_path = _real_save_path(client, h_sib)
        sib_files = _real_files(client, h_sib)  # ["SIBLING/EP01.mkv"] —— 内容根在子目录
        mov_files = _real_files(client, h_mov)  # [zip_name] —— 平铺单文件
        assert sib_files and mov_files and any(n.startswith(SIBLING + "/") for n in sib_files), \
            f"真文件清单形态异常: sib={sib_files} mov={mov_files}"

        # 账面 job: file_links + scope 恰等 src(12-13 真机 jr-03fb5d55bbf1 的形态)
        # alias_paths 用真 qB 返回的清单首项绝对化(_build_torrent 造的是 top/filename 形态),
        # 保证「真同内容」这一格撞得到 —— 这里验的是门判据, 不是造种子的形态。
        alias_path = ru._join(save_path, mov_files[0])
        job = ru.RelocateJob(
            job_id="jr-03fb5d55bbf1",
            hashes=(h_mov, ),
            mover=h_mov,
            src=save_path,
            dst=str(dst),
            scope=save_path,  # 平铺退化: scope 恰等 src
            alias_kind="file",
            alias_paths=(alias_path, ),
            plan={"form": "file_links"},
            phase=ru.PHASE_ARMED,
        )
        ctx.store.refresh(client.torrents_info())
        sib_rec = ctx.store.by_hash[h_sib]

        mod = RelocateModule(ctx)
        mod._jobs = {job.job_id: job}
        hit = ForeignHit(
            hash=h_sib,
            save_path=save_path,
            scenario="A",
            job_id=job.job_id,
            phase=job.phase,
            old_root=job.src,
            location=job.dst,
        )

        # 三形态: 兄弟滤掉 / 真同内容过门 / 清单不可得保守放行。
        # 用真 qB 拉到的三份文件清单打桩 _file_map(惰性缓存只读, 不直改 record)。
        mod._file_map = lambda _rec, _client: {n: SMALL for n in sib_files}
        assert mod._foreign_gate_pass(sib_rec, hit) is False, "兄弟种子误放行 D4(回归未修)"
        mod._file_map = lambda _rec, _client: {n: SMALL for n in mov_files}  # 真同内容撞 alias_paths
        assert mod._foreign_gate_pass(sib_rec, hit) is True, "真同内容种子未过门"
        mod._file_map = lambda _rec, _client: {}  # 清单不可得
        assert mod._foreign_gate_pass(sib_rec, hit) is True, "清单不可得未保守过门"

        # 可证伪对照: 旧视图硬编码 dir 时, 兄弟种子必须被误判 True(证明上面断言不是同义反复)
        old_view = {"src": job.src, "scope": job.scope, "dst": job.dst, "alias_kind": "dir"}
        old_gate = ru.foreign_gate_passes(save_path, list(sib_files), job.scope, job=old_view)
        assert old_gate is True, f"旧 dir 视图未复现误判, 用例不可证伪: {old_gate}"

        _record(
            {
                "env": "环境2(C盘机)",
                "port": 56590,
                "version": secondary.version(),
                "save_path_real": save_path,
                "scope": job.scope,
                "alias_kind": "file",
                "real_hashes": {
                    "sibling": h_sib,
                    "mover": h_mov
                },
                "real_file_lists": {
                    "sibling": sib_files,
                    "mover": mov_files
                },
                "result": "PASS",
                "fixed_gate": {
                    "sibling": False,
                    "real_content": True,
                    "unavailable": True
                },
                "old_dir_view_sibling": old_gate,
            }
        )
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
