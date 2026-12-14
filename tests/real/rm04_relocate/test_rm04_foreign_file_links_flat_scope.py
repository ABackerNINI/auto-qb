"""[RM04-43] file_links 平铺退化 job(scope 等于 src)的 foreign 兄弟种子真机复核(issue 26-12-13-1924 + 26-12-14-2023)

12-13 真机回归: 14819314d 把 _foreign_gate_pass 的视图硬编码 alias_kind=dir,
scope==src 时权威 dir 分支的前缀包含把同根异内容兄弟种子全判 dir_redirect -> D4 误告警 35 条。
12-14 第 6 次复发: job 收官翻 done 清空 alias_paths 后, foreign B1 误消费删链门依赖权威
(files_unavailable -> depends=True)又放穿这批兄弟种子。根治后 foreign B1 走独立同组权威,
只看稳定账面 scope + plan.files, 不看相位/alias_paths。

本用例按真 qB 5.2.3 真种子 + 真文件清单搭 file_links + scope==src 的账面 job,
用 **done + 空 alias_paths**(第 6 次复发的真实形态)断言: 目录兄弟 False / 平铺兄弟 False /
真同内容 True / 清单不可得 True 保守; 可证伪对照: 删链门权威 alias_dependency_of 在同一
done 视图下仍保守判 depends=True(证明旧语义确会放穿, 新权威的 False 不是同义反复)。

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

        # 账面 job: file_links + scope 恰等 src + **done 收官**(12-14 第6次复发 jr-302518c95af6 形态)
        # alias_paths=() 是 done 的正常收官状态; 新判据只消费稳定账面 scope + plan.files,
        # plan.files 用真 qB 返回的 mover 文件清单(真 zip 名), 保证「真同内容」这一格撞得到。
        job = ru.RelocateJob(
            job_id="jr-302518c95af6",
            hashes=(h_mov, ),
            mover=h_mov,
            src=save_path,
            dst=str(dst),
            scope=save_path,  # 平铺退化: scope 恰等 src
            alias_kind="file",
            alias_paths=(),  # done 收官清空 —— 旧判据在此退化成 files_unavailable 放穿
            plan={
                "form": "file_links",
                "files": [[n, SMALL] for n in mov_files]
            },
            phase=ru.PHASE_DONE,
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

        # 三形态 + done 空 alias_paths: 目录兄弟/平铺兄弟滤掉 / 真同内容过门 / 清单不可得保守放行。
        # 用真 qB 拉到的文件清单打桩 _file_map(惰性缓存只读, 不直改 record)。
        mod._file_map = lambda _rec, _client: {n: SMALL for n in sib_files}  # 真目录兄弟清单
        assert mod._foreign_gate_pass(sib_rec, hit) is False, "目录兄弟种子误放行 D4(回归未修)"
        flat_sib = ["[完全不同][另一个作品].zip"]
        mod._file_map = lambda _rec, _client: {n: SMALL for n in flat_sib}  # 平铺兄弟(同根异名)
        assert mod._foreign_gate_pass(sib_rec, hit) is False, "平铺兄弟种子误放行 D4(回归未修)"
        # 真同内容格: 真机助手 _build_torrent 只能造 top/filename(内容根在子段), 造不出
        # 真机那种平铺单 zip; 故用真 qB 拉到的 mov_files 直接喂纯函数, scope 取 mover 真实
        # 内容根(ru.content_root_of), plan.files 取文件名 —— 真文件清单驱动同组判定。
        mover_scope = ru.content_root_of(_real_save_path(client, h_mov), mov_files)
        mover_plan = [[n.split("/")[-1], SMALL] for n in mov_files]
        same = ru.foreign_same_group_of(_real_save_path(client, h_mov), mov_files, mover_scope, mover_plan)
        assert same["same_group"] is True, f"真同内容种子未判同组: {same}"
        mod._file_map = lambda _rec, _client: {}  # 清单不可得
        assert mod._foreign_gate_pass(sib_rec, hit) is True, "清单不可得未保守过门"

        # 可证伪对照: 删链门权威 alias_dependency_of 在同一 done + 空 alias_paths 视图下仍保守
        # depends=True(files_unavailable) —— 证明旧判据确会放穿, 新权威的 False 不是同义反复。
        dep_view = {
            "src": job.src,
            "scope": job.scope,
            "dst": job.dst,
            "alias_kind": "file",
            "alias_paths": (),
            "plan": job.plan
        }
        dep_verdict = ru.alias_dependency_of(dep_view, save_path, "", list(sib_files))
        assert dep_verdict["depends"] is True and dep_verdict["reason_code"] == ru.DEP_FILES_UNAVAILABLE, \
            f"删链门权威未复现保守放穿, 用例不可证伪: {dep_verdict}"
        old_gate = dep_verdict["depends"]

        _record(
            {
                "env": "环境2(C盘机)",
                "port": 56590,
                "version": secondary.version(),
                "save_path_real": save_path,
                "scope": job.scope,
                "alias_kind": "file",
                "phase": job.phase,
                "alias_paths": list(job.alias_paths),
                "real_hashes": {
                    "sibling": h_sib,
                    "mover": h_mov
                },
                "real_file_lists": {
                    "sibling": sib_files,
                    "mover": mov_files
                },
                "result": "PASS",
                "same_group": {
                    "dir_sibling": False,
                    "flat_sibling": False,
                    "real_content": True,
                    "unavailable": True
                },
                "chain_gate_authority_depends": old_gate,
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
