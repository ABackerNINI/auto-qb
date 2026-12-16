"""WEB UI 浏览器冒烟桩服务(dev-only): 真实 create_app + 合成种子, 不连 qB

为什么需要它
------------
没有可用的浏览器自动化就跑不了这类验证, 而本项目有一整类改动**单测根本测不到**:
(历史背景: 写本脚本时 `agent-browser` 插件还是 1.0.0, 它的 SessionStart hook 在 Windows 上
直接判 `WINDIR` 打印"不支持 Windows"并退出, 连 CLI 都不装 => 当时只能自己搭。1.3.0 起该插件
已支持 Windows x64; 但本脚本走的是 Playwright, 与它无关, 不因此改变做法。
环境细节见 `memory-bank/techContext.md`「浏览器冒烟环境 (Playwright)」。)
乐观 UI 的半透明与失败回滚、按视图回传后切视图、表头同步是否还在每帧强制布局、
行窗口化后滚动是否跳动 —— 这些都属于"pytest 全绿但界面废掉"的故障形态(见
`test_webui_static_skins_skin.py::test_frontend_static_bundle_health` 的同类守阵思路: 静态能查的静态查,
查不了的只能真跑浏览器)。

本脚本用**真实的** `auto_qb.webui.create_app` 起服务(端点/鉴权/静态挂载全是生产代码),
只把 manager 换成"灌了合成种子的真实 QbManager + FakeClient" —— 因此前端拿到的
响应体与真机同构(字段集/版本号/rid 门控均一致), 只是数据是人造的。

用法
----
    uv run python scripts/ui_harness.py --torrents 3000
    # 浏览器侧断言已迁 e2e 轨: 桩服务由它自动起(端口由 OS 分配, Playwright webServer.wait 从
    # 启动行捕获实绑地址), 模式走 E2E_* env(见 tests/e2e/harness.mjs), 命令 `commands run dev.e2e`;
    # 手看页面时直接打开启动行打印的 http://127.0.0.1:<实端口>/prism/

参数
----
    --torrents N   合成种子总数(默认 1500; 用 3000 复现大库)
    --groups G     前 Gx2 个种子两两归组(默认 200 组), 其余为未归组单种子
    --port P       监听端口(默认 0 = 由 OS 分配; 显式指定具体口仍可用)
    --no-groups    不建分组(纯平铺, 测种子页窗口化最快)
    --cmd-result   ok|error|hang|reject|probe(默认 ok): 兜底命令泵给每条命令的回执 ——
                   error 用于验证 P0-3 乐观 UI 的**失败回滚**, hang 用于验证 3s 回落真值,
                   reject 写 status=error + code="partial_group" 的拒单形状(让删除框「整批被拒」
                   回执档在 e2e 里可达 —— 桩不执行后端判定, 只能伪造回执形状, plan 26-12-12-1431 §3.8),
                   probe 对移动命令先写「探测中」受理(warn+probing)再经 set_result 补发同 cmd_id
                   的「需确认」终态(ok+confirm), 让探测窗关闭后的晚到终态分支在 e2e 可达
                   (plan 26-12-13-1656 §4.3; 桩不发 SSE 则该分支永不可达, 故回执统一走 set_result)
                   (例外: 非活跃目标的 reannounce 恒回 warn —— 后端第二道闸同口径,
                    issue 26-10-17-1703; 否则 warn 路径在桩上不可达)
    --skip-precheck ok|need-force|forbidden|mixed(默认 ok): 跳检预检的三分流桩值 ——
                   ok 全可跳检, need-force 混合可跳检/需强制, forbidden 含禁止项(确认双钮禁用),
                   mixed 三种 cls 全含; 经命令泵伪造 truth.results 回执(桩无真 ops 判定),
                   让计划 §3.8 跳检六分支在 e2e 可达; 白名单与 argparse choices /
                   tests/e2e/harness.mjs MODE_CHOICES / 该常量说明注释四处逐字同步
    --skip-check-menu on|off(默认 on): web.skip_check_menu 桩值两态 ——
                   on 走「跳检...」菜单项/确认链断言(计划 26-10-02-1955 W3/W5),
                   off 验 fail-closed 门控(菜单两处都不渲染; 配套 e2e 轮 E2E_SKIP_CHECK=off)
    --hr-scene on|empty|off(默认 on): HR 在线核实桩场景(计划 26-10-04-0312 S5) ——
                   on 灌五形态拉取历史(表3., HHan/HDSky 跨站时间轴), empty 验空态,
                   off 验未启用态; 配套 e2e 轮 E2E_HR_SCENE(仅 on 跑表3.断言组, tests/e2e/hr-history.spec.mjs)
    --boot-first on|off(默认 off): 冷启动两跳观测模式(plan 26-11-18-0259 S2 e2e) ——
                   store **不预灌**: 启动首轮由主线程经真实 _sync_line 跑(空 store ->
                   rounds_applied==0 -> apply_sync 落库后提前发布基础代), 归组 files 单发在
                   闸口挂起; HTTP 侧经 /__harness__/boot_go 放行、/__harness__/boot_gate 开闸,
                   分两跳观察「首跳基础代(flat 满/groups 空/singles 超集) -> 第二跳补全代
                   (groups 落位/singles 收缩)」。配套 e2e 轮 E2E_BOOT_FIRST(仅 on 跑
                   tests/e2e/boot-first-two-hop.spec.mjs); 默认模式(预灌 + 直写组)行为逐字不变。

注意
----
* 仅开发期使用, 不参与打包; 数据全在内存 + 临时 state 文件, 关闭即弃。
* 合成数据面(种子之外): peers / trackers 响应、HR 站点与拉取历史、**添加种子窗口的分类/标签候选**
  (`_inject_add_options`)、**迁移状态 job 快照**(`_inject_relocate_jobs`, issue 26-11-06-0330)
  —— 都是"默认桩恒空 => 某条渲染路径永远测不到"那一类, 按需补灌;
  合成种子的 `save_path` 按组对取同一条, 组键 = 真机口径 `(save_path, ())`。
* 鉴权走 `skip_local_verify`(本机免密钥), 浏览器不需要带 token。
  !正因如此 `--host` **只接受回环地址**(127.0.0.0/8 / ::1 / localhost) —— 绑 0.0.0.0
  等于把一个免鉴权的 WEB UI 交给整个局域网(合成数据也含配置结构), 直接拒绝启动。
"""
import argparse
import hashlib
import ipaddress
import os
import queue
import socket
import sys
import tempfile
from types import MappingProxyType
import threading
import time

import yaml

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src"))
# tests/unit/helpers 直连 clock 顶级模块(wait_until 单点, 计划 26-11-05-0118 S1/S3) ——
# 桩进程不在 pytest 下, 必须自己把 tests/unit/ 也放进 sys.path 才 import 得到(缺了 e2e 桩起不来)
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "tests", "unit"))

from auto_qb.config import WebConfig  # noqa: E402
from auto_qb.config.loaders import load_config  # noqa: E402
from auto_qb.infra.versioning import CURRENT_VERSIONS  # noqa: E402
from auto_qb.webui import create_app  # noqa: E402
from auto_qb.webui.commands import REANNOUNCE_BLOCKED_STATES, REANNOUNCE_INACTIVE_SKIP  # noqa: E402
from auto_qb.webui.commands_common import RC_REANNOUNCE_INACTIVE  # noqa: E402
from tests.unit.helpers import (  # noqa: E402
    FakeClient,
    FakeTorrent,
    FakeTracker,
    make_manager,
    seed_store,
    server_state,
)

_STATES = ["stalledUP", "uploading", "downloading", "pausedUP", "pausedDL", "stalledDL", "checkingUP", "errored"]
_SIZES = [2 * 1024**3, 8 * 1024**3, 25 * 1024**3, 60 * 1024**3]


def _inject_add_options(mgr, torrents) -> None:
    """添加种子三候选(分类/标签)的数据面 —— FakeClient 的分类/标签定义默认恒空 =>
    `/api/categories` 与 `/api/tags` 恒回空, 添加窗口的分类/标签下拉在桩服务下**永远**是空态,
    「按最近使用排序」的渲染路径在 e2e 与截图目检里从未被覆盖(同 drawer peers/trackers 两条)。

    口径与真机同源: 两个端点都读 store 的 client 缓存(`all_categories`/`all_tags` -> 转发
    `client.torrents_categories()`/`torrents_tags()`), 故把按合成种子现算出的分类定义与标签
    集合灌进 client 即可。站点标签(如 HHan)由后端 `exclude_auto=1` 过滤掉 —— 正是要覆盖的真实链路。
    """
    cats, tags = {}, set()
    for tor in torrents:
        if tor.category:
            cats.setdefault(tor.category, {"name": tor.category, "savePath": ""})
        for t in (tor.tags or "").split(","):
            if t.strip():
                tags.add(t.strip())
    mgr.client.categories = cats
    mgr.client.tags = tags
    print(f"[harness] 添加种子候选已注入: 分类={len(cats)} 标签={len(tags)}", flush=True)


class _FakeRelocateJobs:
    """relocate 模块句柄的最小替身: 只暴露 WebUI 构建期消费的 jobs_snapshot()
    (views.py::_relocate_snapshot 只 getattr 这一个方法; 命令面方法桩上不可达, 不造)。
    T5 追加 foreign_notified_view()(views.py::_foreign_entry 的外部旧路径种子发布视图;
    不暴露时呈现面按替身缺位回落 None, 不炸)。
    S4(26-11-21-1546)追加 relocating_hashes(): boot-first 模式走真 _sync_line, 真
    grouping_mod._scan_triggered_groups 会调它(搬迁让路面, 无异常护栏 —— 缺了直接炸
    启动首轮); 桩恒空集 = S5(bde75be0)前桩缺登记集被当空集的既有行为逐字保持。"""
    def __init__(self, snap, foreign=None):
        self._snap = snap
        self._foreign = foreign if foreign is not None else MappingProxyType({})

    def jobs_snapshot(self):
        return self._snap

    def foreign_notified_view(self):
        return self._foreign

    def relocating_hashes(self):
        return frozenset()


def _inject_relocate_jobs(mgr, torrents) -> None:
    """迁移状态标注(issue 26-11-06-0330)的数据面 —— relocate 徽标/筛选的取数源是
    **relocate 模块的 job 快照**(views.py::_relocate_snapshot: config.relocate.enabled 门 +
    ctx.relocate.jobs_snapshot()), 与 qB 种子字段无关 => 桩不装配该模块时投影恒 None,
    前端 relocateOptions 恒空, 「种子页筛选器有数据」的 relocate kind 空筛选器组恒红。

    与 _inject_add_options 同病同治: 默认桩恒空 => 那条渲染路径(迁移徽标/迁移筛选)永远测不到。
    灌 6 个 job 覆盖筛选桶全部取值分支(moving / pending_finalize(armed) / failed /
    done=只进「有过迁移」/ cancelled / rewritten=收尾窗已改写) + 终态账两面
    (issue 26-11-15-0345 e2e 面): done 带穷尽恢复账余量(resume_pending 非空 + retries 达上界,
    P2a 定案「穷尽后照常终态 + 余量挂账」, 浮窗终态窄放行的数据面), cancelled 无账作
    「终态无余量不弹」对照; 前两个落同一组对(i=0,1)让组级聚合出真实的跨状态多 job 形态。
    B3-4 收尾窗行状态细化(计划 26-11-21-1600)追加 rewritten job(i=7, 收尾窗第二态
    「已改写待回连核验」的数据面): src/dst 用独立路径 —— 与 i=0..2 的 Set000/Relocated
    不共值, relocate-pair-filter 的 dst/src 位置集计数断言(进行中三行)不被新 pair 行冲掉。

    qB 连接态(B3-4): 桩置 _last_conn_ok=False(收尾窗场景 = qB 下线改写窗)—— armed job
    (i=1)的行标注由 views.py::_relocate_qb_connected 读 status 快照面派生 finalize=await_window;
    状态徽标随之显「qB 断开」, 与场景同真(e2e 无状态徽标断言, 已核对零冲突)。
    """
    from auto_qb.core.modules.relocate_units import (
        PHASE_ARMED,
        PHASE_CANCELLED,
        PHASE_DONE,
        PHASE_FAILED,
        PHASE_MOVING,
        PHASE_REWRITTEN,
        RelocateSnapshot,
    )
    # 守卫(评审 minor): 本注入按 torrents[0..4,7] 索引, --torrents<8 会 IndexError 崩在启动行打印前
    # (tests/e2e/harness.mjs 只校验正整数, E2E_TORRENTS=1..7 会过校验然后 webServer 捕获超时)。
    # 同文件 _inject_site_alerts 有 len<2 守卫惯例; 少于 8 条时跳过注入(降级为恒空 relocate, 不崩)。
    if len(torrents) < 8:
        print(f"[harness] 迁移状态跳过注入: 种子数 {len(torrents)} < 8(索引面不足)", flush=True)
        return
    now = time.time()
    # qB 连接态最后已知值(B3-4 收尾窗场景面): False = 已断开(status_snapshot().connected 透传)
    mgr._last_conn_ok = False

    def _job(h, phase, job_id, **kw):
        return {
            "phase": phase,
            "job_id": job_id,
            "mover": h,
            "src": "R:\\Downloads\\Set000",
            "dst": "R:\\Downloads\\Relocated",
            "created_at": now - 600.0,
            "updated_at": now,
            "origin": "web",
            **kw,
        }

    by_hash = {
        torrents[0].hash:
            _job(torrents[0].hash, PHASE_MOVING, "job-harness-0"),
        torrents[1].hash:
            _job(torrents[1].hash, PHASE_ARMED, "job-harness-1", armed_at=now),
        torrents[2].hash:
            _job(torrents[2].hash, PHASE_FAILED, "job-harness-2", reason="目标卷空间不足"),
        # done 终态 + 穷尽恢复账余量(issue 26-11-15-0345): member_relocate 投影按 resume_retries
        # 达上界算 resume_exhausted=true -> 前端「不再补发」文案; 无账终态对照 = 下行 cancelled
        torrents[3].hash:
            _job(torrents[3].hash, PHASE_DONE, "job-harness-3", resume_pending=[torrents[3].hash], resume_retries=3),
        torrents[4].hash:
            _job(torrents[4].hash, PHASE_CANCELLED, "job-harness-4"),
        # rewritten(B3-4, 计划 26-11-21-1600): 收尾窗第二态「已改写待回连核验」—— journal
        # 合并态(job.phase=rewritten)的行标注面; src/dst 独立路径(见函数头注)
        torrents[7].hash:
            _job(
                torrents[7].hash,
                PHASE_REWRITTEN,
                "job-harness-7",
                src="R:\\Downloads\\Set003",
                dst="R:\\Downloads\\Relocated3",
            ),
    }
    # 外部旧路径种子通知态(T5, 计划 26-11-20-0434): torrents[5] 不在 job 账 -> 行标注走
    # foreign 回落(views.py::_foreign_entry)—— 旧路径 Set002(IYUU 按组旧根加种的语义与
    # job 注入的 src 同根自洽)/ 数据现位置 Relocated; 「迁移状态」筛选档由此出现
    # 「旧路径外部种子」选项(计数 = 1, 空态不显示的对照面)。
    # !torrents[6] 必须保持**无标注**(恒真无 foreign/job 条目): relocate-pop-terminal.spec
    #   的「无标注行不弹」负向对照自 T5 起从 torrents[5] 让位到 torrents[6](评审 major 2
    #   —— i=5 现在弹 foreign 浮窗, 正向面在 relocate-foreign-notification.spec)。这一耦合
    #   由上方 <8 顶守卫钉住(不足 8 条整体跳过, 不给「i=6 意外带标注」留缝隙), 到这里
    #   torrents[5] 必已在位, 直拼不留条件分支(旧 len>=7 分支在顶守卫收紧后恒真已删)。
    foreign = MappingProxyType(
        {
            torrents[5].hash:
                MappingProxyType(
                    {
                        "root": "R:\\Downloads\\Set002",
                        "kind": "B",
                        "job_id": "job-harness-0",
                        "phase": "done",
                        "location": "R:\\Downloads\\Relocated",
                        "first_seen": now - 120.0,
                    }
                )
        }
    )
    mgr.config.relocate.enabled = True
    mgr.ctx.relocate = _FakeRelocateJobs(RelocateSnapshot(generation=1, by_hash=by_hash), foreign)
    print(
        f"[harness] 迁移状态已注入: job={len(by_hash)} "
        f"(moving/armed/failed/done+穷尽账/cancelled/rewritten)"
        f" foreign={len(foreign)}(对照行 i=6 保持无标注) qB断开桩=True",
        flush=True
    )


def _install_search_refresh_probe(app, mgr, site_conf, groups_cap: int | None = None) -> None:
    """仅测试用控制端点(plan 26-11-03-0120 P3): 新增/删除一个合成种子

    动机: e2e 要验"搜索进行中新增命中种子 -> 一个轮询周期内自动出现在结果里"。真机由 qB
    侧新增, 浏览器没有添加接口; 桩若只能在启动时灌数据, "时间维度的新增"永远测不到。

    实现走**生产同款**路径: 先放进 FakeClient, 再调 QbManager._refresh_torrents —— 由 store
    apply_sync 推出 added/removed, S2 触发面自然给 search_rev +1。**不手写版本号**, 否则 e2e
    测的是一条假通路。删种子端点供用例收尾(长驻桩共享实例, 不清理会让视图/计数用例互相污染)。

    仅回环可访问(harness 已拒绝非回环监听), 不参与打包、不进生产代码。
    """
    # !create_app 末尾把 StaticFiles 挂在 "/" 上, 它也是 POST 的兜底匹配(回 405) —— 后追加的
    #   路由永远轮不到。故先登记、再整体挪到路由表最前(仅测试桩内做, 生产工厂不动)。
    first_probe = len(app.router.routes)

    @app.post("/__harness__/add_torrent")
    def _add_torrent(name: str, category: str = "", save_path: str = r"R:\Downloads\Harness"):
        h = hashlib.sha1(name.encode("utf-8")).hexdigest()
        if h in mgr.client.torrents:
            return {"hash": h, "added": False, "search_rev": mgr.web.search_rev}
        size = 8 * 1024**3
        tor = FakeTorrent(
            hash=h,
            name=name,
            size=size,
            total_size=size,
            save_path=save_path,
            # 测试期合成种子保持非活跃(与真机硬约束同口径; 合成种子本可活跃, 但 paused 更稳)
            state="pausedUP",
            progress=1.0,
            downloaded=size,
            added_on=int(time.time()),
            category=category,
            tracker=f"https://tracker.hhanclub.net/announce/{h[:8]}",
            tracker_conf=site_conf,
        )
        mgr.client.torrents[h] = tor
        mgr.client.files_map[h] = [
            _FileEntry(name=f"{name}/{name}.mkv", size=size, progress=1.0, priority=1),
        ]
        mgr._refresh_torrents(False)
        # !生产里视图发布由主循环每拍 flush_views; 桩没有主循环 —— 不补这一次, store 有了新种子、
        #   /api/search 也能查到, 但 /api/state 的 torrents 仍是旧快照(新行永远进不了列表)
        mgr.web.flush_views(force=True)
        return {"hash": h, "added": True, "search_rev": mgr.web.search_rev}

    @app.post("/__harness__/remove_torrent")
    def _remove_torrent(hash: str):
        if hash not in mgr.client.torrents:
            return {"hash": hash, "removed": False, "search_rev": mgr.web.search_rev}
        del mgr.client.torrents[hash]
        mgr.client.files_map.pop(hash, None)
        mgr._refresh_torrents(False)
        mgr.web.flush_views(force=True)  # 同 add: 桩无主循环, 发布视图须手动补一拍
        return {"hash": hash, "removed": True, "search_rev": mgr.web.search_rev}

    @app.post("/__harness__/set_save_path")
    def _set_save_path(hashes: str, save_path: str):
        """改种子保存路径(仅测试桩; issue 26-11-11-0553 e2e 面): 模拟「迁移收官瞬间 qB
        侧 save_path 变更」—— 组键 = (规范化 save_path, 文件), 路径一变组行 data-key 换键。

        hashes = 逗号分隔多 hash(**一次**调用内全部改完并只重建发布一代 —— 换键的加/删
        两半必须同代原子到达, 分两次调用会让客户端收到「新旧键并存/回摆」的中间代, 换键
        窗口形态失真)。归组走**桩的既有直写口径**(与 main 启动段同款: 桩本就直写
        groups/member_to_key 绕过归组模块 —— 存量 group_sizes 无缓存映射, 走 grouping 的
        save_path delta 重归组会按「无缓存文件映射维持原行为」跳过, 测不到换键)。
        仅回环可访问, 不参与打包、不进生产代码。
        """
        changed = []
        for h in [x for x in (hashes or "").split(",") if x]:
            tor = mgr.client.torrents.get(h)
            if tor is None:
                continue
            tor.save_path = save_path
            changed.append(h)
        if not changed:
            return {"changed": False, "search_rev": mgr.web.search_rev}
        all_tors = list(mgr.client.torrents.values())
        groups = {}
        # 归组口径与启动段初始归组同款封顶(groups_cap = args.groups): 种子数超过初始归组
        # 覆盖面时(E2E_TORRENTS=600, --groups 默认 200), 不封顶的重建会把成批未归组种子
        # 拆成新组涌入组键集 -> 引擎换键携带面 ROWH_FRESH 被无关新键洪泛, 配对判据歧义
        # 退让, 换键携带 e2e 稳定红(issue 26-11-19-0534 两池快照取证)。
        # 哨兵 None = 不封顶(缺省兼容); 传 0 如实封 0 组, 与启动段 --groups 0「不建组」同义。
        pair_n = len(all_tors) // 2 if groups_cap is None else min(groups_cap, len(all_tors) // 2)
        for i in range(pair_n):
            a, b = all_tors[i * 2], all_tors[i * 2 + 1]
            groups[(a.save_path, ())] = [a.hash, b.hash]
        mgr.store.groups = groups
        mgr.store.member_to_key = {h: k for k, hs in groups.items() for h in hs}
        # 组行数据面在 view 缓存与 delta 时间线里 —— 直写 groups 不经任何脏标记, 必须显式
        # 置 full 脏再走发布漏斗: 纯 rebuild_views 会落「空键集且 full=False」的代, delta
        # 客户端漏组键变更(R11 注释同款缺口); flush_views 只在 group_view_dirty 时 rebuild。
        mgr.web.mark_dirty(full=True, reason="harness_set_save_path")
        mgr.web.flush_views(force=True)
        return {"changed": True, "hashes": changed, "save_path": save_path, "search_rev": mgr.web.search_rev}

    probes = app.router.routes[first_probe:]
    del app.router.routes[first_probe:]
    app.router.routes[0:0] = probes


def _pump_frame(scope: str, t: float, dl: int, up: int) -> dict:
    """流量泵单帧载荷: {scope: [点]} —— 点列形态(F2 契约: publish_traffic_batch 的 global /
    torrent 系列值 = 点列 [{t, dl, up}...], _abs_points 逐点 .get("abs"); 单点 dict 会被逐键
    迭代成字符串而抛 AttributeError)。每 tick 一个新点, 与 F2 前生产代码自行包出的 [点] 逐字
    等价; 契约由 tests/unit/test_ui_harness_traffic_pump.py 钉住。"""
    return {scope: [{"t": t, "dl": dl, "up": up}]}


def _install_traffic_stream_probe(app, mgr) -> None:
    """流量步进 SSE 事件泵控制端点(plan 26-11-18-0037 阶段 3 e2e 面; 仅回环测试桩, 不进生产)

    动机: T4a 后前端取数主路 = SSE 流(票据 -> EventSource -> traffic 帧), 判定帧节拍源 =
    事件到达 —— e2e 要按用例**脚本化节拍/停推/恢复/数值**才能测步进渲染(A5 冻结期终点=末
    样本不动、徽标滞后、事件到达->渲染延迟)。票据与 /api/traffic/qb/stream 两端点桩上本就
    在(真 create_app), 缺的是**事件源**: 生产事件源 = 采样 handler(主循环线程), 桩没有主
    循环 —— 本泵把每 tick 显示点真值按到与生产**同一发布点**(WebUIRuntime.publish_traffic_
    batch, hub 侧做 scope 扇出/seq 占号/队列满丢弃), 帧走真 SSE 线(一次性票据/心跳/
    StreamingResponse 全真)。

    与生产事件源的偏差(诚实划界): 生产点 = 差分链输出(delta/覆盖/摊配), 泵直接给显示点
    {t, dl, up} —— 差分语义由 pytest 电池钉, e2e 面只消费「帧到达 -> 渲染」管线。发布发生在
    泵线程(非主循环线程): hub 订阅表自带锁 + put_nowait 非阻塞, 桩无主循环故不触碰黄金法则
    5 的主循环单写面(任务队列/state_file 泵一概不碰)。

    POST /__harness__/traffic_stream(查询串参数, 与既有探针同形态):
      mode=start  scope=torrent:<hash>|global  si=<帧间隔秒>  t0=<首帧 epoch 秒>
                  steps=<0=不限>  up=<B/s>  dl=<B/s>  ttl_s=<安全自停秒, 默认 45>
        start = 顶掉旧泵(单槽, 用例间互不残留); 启动后**首帧立即落**, 此后每 si 秒一帧,
        每帧 t 前进 si(泵内 t 只按 si 脚本化步进, 不读墙钟); ttl 到点或 steps 采满自停,
        防失败用例残留泵污染下一用例。t0 由调用方锚当前墙钟(tests/e2e/lib/traffic-stream.mjs
        pumpT0: floor(now/si)*si + si, 评审 T4b #1) —— 事件 lastT 跟住墙钟, 前端 watchdog
        (D9 静默重拉)与「滞后 Ns」徽标量纲不误触发。例外(步进连续性案,
        tests/e2e/traffic-fx-frames.spec.mjs): 调用方传桩列末 + si / + 2 si(首帧一格 / 两格
        两档), 代价是事件 lastT 落后墙钟、前端 watchdog 可能重拉(该案断言面已适配)。
      mode=stop    停泵(幂等)。
      mode=status  -> {running, scope, si, steps, pushed, last_t, last_push_at, last_hit, last_err,
                        subs, scope_subs};
        last_push_at = 末次 publish 墙钟(time.time) —— 渲染延迟断言以它为「样本落地」时刻,
        与页面侧 fxBeatAt(Date.now)同主机时钟对读; last_hit = 末次 publish 送达的订阅队列数
        (0 = 无订阅者/帧被静默丢弃 —— hub 契约: 静默是停流信号; -1 = 末次 publish 抛了异常,
        last_err 带异常摘要「类型: 消息」, publish 成功即清空 —— 泵烂了查 status 一眼可见, 不再
        只表现成用例「等帧超时」); issue 26-12-06-0302 落地后 publish 按 scope 吞畸形系列,
        畸形载荷的 last_hit 从 -1 变成 0 —— 开泵守卫改判「scope_subs > 0 却 last_hit == 0」
        (有订阅者零命中 = 泵坏); subs = 当前订阅队列总数(排障「帧没到」第一眼); scope_subs =
        本泵 scope 的订阅队列数(守卫判据, 不能用 subs 全总数代替)。
        泵自停(steps 采满 / ttl 到点)后 status 仍回末泵字段、running=False(steps=1 的泵首帧
        即自停, 开泵守卫要读到首帧结果); start / stop 清档, 之后只剩 {running: False}。
    """
    first_probe = len(app.router.routes)
    _pump_lock = threading.Lock()
    _pump_slot: dict = {"cfg": None, "done": None}

    def _stop_locked() -> None:
        cfg = _pump_slot["cfg"]
        if cfg is not None:
            cfg["stop"].set()
            _pump_slot["cfg"] = None
        _pump_slot["done"] = None

    def _pump_loop(cfg: dict) -> None:
        """泵线程: 首帧立即, 之后每 si 秒一帧; steps 采满/ttl 到点/stop 置位三出口。"""
        try:
            t = float(cfg["t0"])
            si = float(cfg["si"])
            deadline = time.time() + float(cfg["ttl_s"])
            pushed = 0
            while not cfg["stop"].is_set():
                try:
                    frame = _pump_frame(cfg["scope"], t, cfg["dl"], cfg["up"])
                    hit, err = mgr.web.publish_traffic_batch(frame), ""
                except Exception as e:
                    hit, err = -1, f"{type(e).__name__}: {e}"
                # last_err / last_hit 配对描述同一次 publish: 先落病因, 最后落命中数(提交标记) ——
                # status 读到 last_hit 即配对到同一次的 last_err, 不会落在两次赋值之间。两行都排在
                # 下面的 print 之前: print 自己抛错(桩 stdout 管道断开)让线程带病死亡时, 病因已落
                cfg["last_err"] = err
                cfg["last_hit"] = hit
                if err:
                    print("[harness] traffic pump publish failed(帧丢失, 与生产派发同纪律不中断)", flush=True)
                pushed += 1
                cfg["pushed"] = pushed
                cfg["last_t"] = t
                cfg["last_push_at"] = time.time()
                if cfg["steps"] and pushed >= int(cfg["steps"]):
                    return
                if time.time() >= deadline:
                    return
                if cfg["stop"].wait(si):
                    return
                t += si
        finally:
            with _pump_lock:
                if _pump_slot["cfg"] is cfg:
                    _pump_slot["cfg"] = None
                    _pump_slot["done"] = cfg  # 自停靠档: status 仍回末泵字段(开泵守卫读首帧结果)

    @app.post("/__harness__/traffic_stream")
    def _traffic_stream(
        mode: str = "status",
        scope: str = "",
        si: float = 1.5,
        t0: float = 0.0,
        steps: int = 0,
        up: int = 1000,
        dl: int = 2000,
        ttl_s: float = 45.0,
    ):
        if mode == "stop":
            with _pump_lock:
                _stop_locked()
            return {"running": False}
        if mode == "status":
            with _pump_lock:
                cfg = _pump_slot["cfg"]
                running = cfg is not None
                if cfg is None:
                    cfg = _pump_slot["done"]
                if cfg is None:
                    return {"running": False}
                return {
                    "running": running,
                    "scope": cfg["scope"],
                    "si": cfg["si"],
                    "steps": cfg["steps"],
                    "pushed": cfg.get("pushed", 0),
                    "last_t": cfg.get("last_t", 0),
                    "last_push_at": cfg.get("last_push_at", 0),
                    "last_hit": cfg.get("last_hit", 0),
                    "last_err": cfg.get("last_err", ""),
                    "subs": mgr.web.traffic_stream_subscriber_count(),
                    "scope_subs": mgr.web.traffic_stream_scope_subscriber_count(cfg["scope"]),
                }
        if mode == "start":
            if not (scope == "global" or scope.startswith("torrent:")):
                return {"ok": False, "error": "scope must be global|torrent:<hash>"}
            if not (0.1 <= si <= 600) or ttl_s <= 0:
                return {"ok": False, "error": "si must be in [0.1, 600] and ttl_s > 0"}
            with _pump_lock:
                _stop_locked()
                cfg = {
                    "scope": scope,
                    "si": float(si),
                    "t0": float(t0),
                    "steps": int(steps),
                    "up": int(up),
                    "dl": int(dl),
                    "ttl_s": float(ttl_s),
                    "stop": threading.Event(),
                    "pushed": 0,
                    "last_t": 0,
                    "last_push_at": 0.0,
                    "last_err": "",
                }
                _pump_slot["cfg"] = cfg
            threading.Thread(target=_pump_loop, args=(cfg, ), daemon=True, name="harness-traffic-pump").start()
            return {"ok": True, "running": True, "scope": scope, "si": si, "steps": steps}
        return {"ok": False, "error": "mode must be start|stop|status"}

    probes = app.router.routes[first_probe:]
    del app.router.routes[first_probe:]
    app.router.routes[0:0] = probes


def _inject_site_alerts(torrents) -> None:
    """站点健康两态(计划 26-10-19-2007 S3 e2e): 造 1 行缺站点配置 + 1 行 tracker 报错

    桩里**没有主循环**(不跑 refresh_tracker_health), 故直接写终态 —— 与主循环写出的字段同形:
      - `tracker_conf=None` + 真实 tracker URL -> `site_alert=no_site_conf`(固定文案)
      - 有站点配置 + `tracker_health_msg`      -> `site_alert=tracker_error`(报错原文进 title)
    取**末尾两个**(added_on 最大 = 种子页默认序最前两行, 且行窗口化下必然被渲染;
    合成数据里它们同属最后一组): 组行的两个 chip 与种子页平铺行**同时**覆盖,
    e2e 一处断言即验到两个视图, 右槽用例也不必先搜索把目标拉进窗口。
    `tracker_health_ts` 置到未来, 防任何取数路径(若将来桩接了主循环)在用例中途把图标灭掉。
    """
    # 守卫(评审 #23): 本注入取末尾倒数第 4/第 3 两个种子(torrents[-4]/[-3]), 少于 4 条
    # 会 IndexError 崩在启动行打印前(--torrents 2/3 + 默认 --site-alert on 必触发; 旧守卫只
    # 判 <2 挡不住)。同文件 _inject_relocate_jobs 的索引注入同款守卫 len<4。少于 4 条时
    # 跳过注入(站点健康两态缺席, 不崩)。
    if len(torrents) < 4:
        return
    # 取末尾倒数第 4/第 3(状态池 296%8=stalledUP / 297%8=uploading, 两者活跃且同属最后一组):
    #   - 同组 -> 组行的两个 chip 上两种告警并存(左槽断言);
    #   - **不是最上面那个活跃行**(末尾 298 才是) -> 不劫持既有用例里 `.torrent-row.s-seeding,
    #     .s-downloading` 的 `.first()` 选取(那条用例走删除链, 汇报被拒会按设计中止删除)。
    a, b = torrents[-4], torrents[-3]
    a.tracker_conf = None
    a.tracker = "https://tracker.unknown-site.net/announce.php"
    b.tracker_health_msg = "由本地系统中止网络连接。"
    b.tracker_health_ts = time.time() + 3600
    print("[harness] 站点健康两态已注入: 1 行缺配置(no_site_conf) + 1 行 tracker 报错(tracker_error)", flush=True)


def _inject_hr_category(torrents, site_conf) -> None:
    """HR 分类三态(计划 26-11-14-0001 S4 e2e): 分类列 cat-chip 的 pending/done/排除数据面

    与 peers/trackers 同病: 合成种子的分类池(["", "Movies", "TV", "Anime"])与站点 HR 规则的
    add_category("!!HR${required_seeding_time}!!" 展开为 "!!HR3D!!")永不相等 => catClass 恒空,
    分类列的 HR 语义色与排除态在真浏览器里从未渲染过。这里把三态灌进桩:

    口径(对齐既有注入"不新造结构"的纪律, 且**不新增分类值**):
      - 站点 HR 规则的输出值直接对齐合成种子的既有分类池: add_category -> "TV" /
        add_category_for_satisfied -> "Anime" / exclude_categories -> ["Movies"] —— 新增分类值
        会破坏 add-options-recent-order.spec 的候选全量断言(它按 _make_torrents 公式现算
        EXPECT_CATS, 明言"改桩的合成数据必须同步"); 不改种子分类/名称/added_on 同理(期望序
        与搜索词唯一性都锚在原公式上)。
      - 其余同分类种子按公式自然落位, 与真机"打标后分类命中"形态同构: TV 触发未达标 =
        hr-pending(i%4==2 且 i<84 且 i%3!=0), Anime 触发已达标 =
        hr-done(i%4==3 且 i>=84 且 i%3!=0), Movies 全部 = hr-excl(排除表命中,
        excluded_by="category"); 触发门 = 下载量达线(done 轮转 i%3!=0 给满下载量)。
      - pending 样本(i=82)原态 downloading、done 样本(i=103)原态 errored, 都不能当让路
        counterfactual(downloading 的 counterfactual 是 blue-soft; errored 不是合法 qB 状态名
        -> kind=other, 根本没有覆盖规则)—— 两个样本统一切成 stalledUP(seeding 态)并清 dlspeed,
        让 e2e 的「行状态不让路」computed 背景断言都踩 green-soft 让路面(计划 S4-1 口径, S4-2
        同理); 排除样本(297 等全部 Movies 行)不动。
      - 样本搜索词锚组名(x265-GROUP82 / x265-GROUP102): 组对内 b.name = a.name, 奇数号种子
        与偶数号同伴同名 —— 两个词各命中恰好一对, e2e 在搜索收窄后的窗口里断言。
    必须在 seed_store/apply_sync **之前**调用: state/downloaded 是快照字段, 同步后再改不进记录。
    """
    hr = site_conf.hr if site_conf is not None else None
    if hr is None:
        return
    if len(torrents) < 104:
        # 守卫(同 _inject_site_alerts 惯例): 样本锚 i=82/103, 种子数不足时跳过注入(三态缺席, 不崩)
        print(f"[harness] HR 分类三态跳过注入: 种子数 {len(torrents)} < 104(样本索引面不足)", flush=True)
        return
    hr.add_category = "TV"
    hr.add_category_for_satisfied = "Anime"
    hr.exclude_categories = ["Movies"]
    pending = torrents[82]  # TV, 已触发(下载量满), 做种 82h < 84h 要求 => 未达标(pending)
    pending.state = "stalledUP"
    pending.dlspeed = 0
    done = torrents[103]  # Anime, 已触发, 做种 103h >= 84h 要求 => 已达标(done)
    done.state = "stalledUP"
    done.dlspeed = 0
    print(
        "[harness] HR 分类三态已注入: add_category=TV / for_satisfied=Anime / exclude=Movies; "
        "pending 样本=GROUP82(seeding 态) done 样本=GROUP102 对(seeding 态) 排除=全部 Movies 行",
        flush=True
    )


def _make_torrents(count: int, site_conf):
    """合成种子: 名字/大小/状态/进度轮转, 保证每行列宽不整齐(更接近真机)"""
    out = []
    for i in range(count):
        size = _SIZES[i % len(_SIZES)]
        state = _STATES[i % len(_STATES)]
        done = i % 3 != 0  # 1/3 未完成, 让进度条/ETA 列有内容
        out.append(
            FakeTorrent(
                hash=f"{i:040x}",
                name=f"Some.Show.S01E{(i % 24) + 1:02d}.1080p.WEB-DL.x265-GROUP{i}",
                size=size,
                total_size=size,
                # 保存路径按**组对**(2k, 2k+1)取同一条(`i // 2`): 组内一致 = 真机形态(同组同目录)、
                # 组间互异 => /api/paths 有多个真候选(而不是全库一条), 组键 (save_path, ()) 也不会塌成一组。
                save_path=f"R:\\Downloads\\Set{i // 2:03d}",
                state=state,
                progress=1.0 if done else (i % 10) / 10,
                downloaded=size if done else size // 3,
                uploaded=int(size * ((i % 20) / 10)),
                dlspeed=0 if done else 1024 * (i % 900),
                upspeed=1024 * (i % 400),
                seeding_time=(i % 400) * 3600,
                ratio=(i % 30) / 10,
                added_on=1700000000 + i * 37,
                # magnet: 真实 qB 恒有(合成名 + 40 位 hash)。**必须给** —— 前端"复制磁力"
                # 要按需取详情读它(BUG-9), 桩里留空则那条断言退化成"永远提示没有 magnet"。
                magnet_uri=f"magnet:?xt=urn:btih:{i:040x}&dn=Some.Show.S01E{(i % 24) + 1:02d}",
                category=["", "Movies", "TV", "Anime"][i % 4],
                # 第 4 位 hr-e2e = HR 状态标签数据面(计划 26-11-12-1012 S3, 注入见 main): 位 3
                # (每 16 个种子的后 8 个携带; 组对 2k/2k+1 只差 bit0, bit3 恒同) => 表尾/表头
                # 各有成批带 HR 状态类的 tag-chip。名字进 hr 输出标签 => /api/tags?exclude_auto=1
                # 与站点标签同款滤出添加窗口候选, add-options-recent-order 的 3 标签期望序不受影响。
                tags=",".join([t for k, t in enumerate(["HHan", "seed-3D", "low-ratio", "hr-e2e"]) if (i >> k) & 1]),
                tracker=f"https://tracker.hhanclub.net/announce/{i}",
                num_seeds=i % 40,
                num_leechs=i % 7,
                tracker_conf=site_conf,
            )
        )
    return out


# 合成 peer 场景(轮转取用): flags / 速度 / 进度 / 客户端 / 地域多样性 —— 覆盖前端 peers 页签
# (经典表 + 变体 07/08/09)的全部派生分支: 方向五桶(U/D/u/K/握手未完成)、吸血嫌疑启发式
# (迅雷/XL)、内网(192.168/10.)与公网/IPv6、速度与进度的零值与非零值、files 渐进字段。
# 字段集与 qB sync/torrentPeers 的 peer_info 同形(缺省字段渐进省略: country_code/connection/files)。
_PEER_SCENES = [
    # client, flags, ip, port, progress, dl_speed, up_speed, relevance, country_code, connection, files
    ("qBittorrent 5.0.2", "U K E", "203.0.113.7", 51413, 1.0, 0, 512 * 1024, 1.0, "DE", "BT", None),
    ("Transmission 4.0.5", "D E", "198.51.100.23", 6881, 0.62, 256 * 1024, 0, 0.31, "US", "BT", None),
    (
        "libtorrent 2.0.9", "U D", "192.168.1.42", 6881, 0.85, 128 * 1024, 64 * 1024, 0.72, "", "uTP",
        "Some.Show.S01E01.mkv"
    ),
    ("Deluge 2.1.1", "K", "2001:db8::1", 51413, 1.0, 0, 0, 1.0, "FR", "BT", None),
    ("迅雷 11.0.8", "D u", "203.0.113.99", 40000, 0.12, 480 * 1024, 0, 0.09, "CN", "BT", None),
    ("XL0012", "?", "10.0.0.5", 6881, 0.0, 0, 0, 0.0, "", "uTP", None),
    ("qBittorrent 4.6.7", "U K E P", "198.51.100.88", 16881, 1.0, 0, 220 * 1024, 1.0, "NL", "BT", None),
]


def _make_peers_response(i: int) -> dict:
    """单种子的合成 sync/torrentPeers 整包(与 qB 响应同形)

    !peers 用 **dict**(以 "ip:port" 为键)而非数组 —— 真 qB 恒为 dict, 前端 drawerPeerRows 做
    dict/数组双形态归一; 桩若图省事给数组, 归一的 dict 分支就永远测不到(口径同 tests/unit/helpers.py
    FakeClient.sync_torrent_peers)。**速度字段名必须是 qB 原始 dl_speed / up_speed**(与
    torrents/info 的 dlspeed / upspeed 不同名)—— 曾按 dlspeed / upspeed 造假数据, 前端据此
    「看得见速度」, 真机却恒 0, 测假; 前端在 drawer.js::_drawerNormPeers 落袋单点适配两键。
    对端数与组合按种子序号 i 轮转(1~7 个, 首尾相接地错开), 让不同种子拿到不同的 flags/速度/
    进度组合 —— 单种全量轮转只覆盖一种形态, 冒烟就会"自以为测过"(见 kb.pit show stubs-sim-helpers-fakeconfig-config)。
    """
    n = 1 + (i % len(_PEER_SCENES))
    peers = {}
    for k in range(n):
        scene = _PEER_SCENES[(i + k) % len(_PEER_SCENES)]
        client, flags, ip, port, progress, dl_speed, up_speed, relevance, cc, conn, files = scene
        peer = {
            "ip": ip,
            "port": port,
            "client": client,
            "flags": flags,
            "progress": progress,
            "dl_speed": dl_speed,
            "up_speed": up_speed,
            "downloaded": int(progress * 4 * 1024**3),
            "uploaded": (k + 1) * 128 * 1024**2,
            "relevance": relevance,
        }
        if cc:
            peer["country_code"] = cc
        if conn:
            peer["connection"] = conn
        if files:
            peer["files"] = files
        peers[f"{ip}:{port}"] = peer
    return {"rid": 0, "full_update": True, "peers": peers, "peers_removed": {}}


# 合成 tracker 站点(逐种子轮转, 让不同行的 host 可辨)
_TRACKER_SITES = ("tracker.hhanclub.net", "tracker.hdsky.me", "tracker.pt.example")


def _make_trackers_response(i: int) -> list:
    """单种子的合成 /torrents/trackers 列表(与 **qB 5.2+** 同形, 含 per-tracker 汇报时间)

    06 变体逐行汇报倒计时按 P-02 升级为真 per-tracker 口径(行级 next_announce, epoch 秒) ——
    桩若只回单条无 next_announce 的 tracker(FakeClient 默认), 冒烟/截图只走到回退分支, 真口径
    从未被渲染过。这里固定 3 条 real tracker, 前两条 status=2(正常), 第三条按种子序号奇偶给
    4(失败)/3(更新中) —— 保证**每个种子恒有 2 行非「更新中」**(真口径倒计时可渲染且互不相同),
    同时覆盖 06 的 正常/失败/更新中 三档与「仅看异常」分桶。字段与 qB 5.2.3 getTrackers 同名
    (见 reports/26-10-05-0854 §4.1), 不含虚拟条目。next_announce 自 now+30min 起逐行 +30min
    (30/60/90 分钟), 倒计时可辨且余量足够长(同一桩服务连跑 1h 内两行仍互不相同, 不因钳到 0 而撞值)。
    """
    now = int(time.time())
    third = 3 if (i % 2) else 4
    out = []
    for k, status in enumerate((2, 2, third)):
        site = _TRACKER_SITES[(i + k) % len(_TRACKER_SITES)]
        na = now + 1800 + k * 1800
        out.append(
            {
                "url":
                    f"https://{site}/announce.php",
                "status":
                    status,
                "tier":
                    k,
                "num_peers":
                    4 + k,
                "num_seeds":
                    10 + i + k,
                "num_complete":
                    10 + i + k,
                "num_leeches":
                    2 + k,
                "num_incomplete":
                    2 + k,
                "num_downloaded":
                    50 + i * 3 + k,
                "msg":
                    "" if status == 2 else ("Working" if status == 3 else "torrent not registered with this tracker"),
                "next_announce":
                    na,
                "min_announce":
                    na,
            }
        )
    return out


# 桩服务"真改状态"用的目标状态(与后端 _state_kind 的口径一致: pausedDL -> kind=paused,
# uploading -> seeding, downloading -> downloading) —— 前端乐观补丁写的就是这几个 kind。
_PAUSED_STATE = "pausedDL"
_RESUME_DONE = "uploading"
_RESUME_TODO = "downloading"
# !刻意让**回执先到、状态后改**(复刻真机竞态: 服务端 P0-5 补刷新在回执**之后**才跑,
# 见 webui/commands.py)。前端"回执后立刻拉真值"第一次会扑空(rid 还没变),
# 必须靠退避重试才拿得到 —— 这段延迟就是为了让重试逻辑被测到(issue 26-09-19-2024)。
_TRUTH_DELAY = 0.12
# probe 档: 探测中受理回执到晚到需确认终态之间的间隔(plan 26-12-13-1656 §4.3) —— 给
# e2e 足够时间关掉「探测中」窗、让前端登记同 cmd_id 的晚到收口人; 经 set_result 发 SSE。
_PROBE_LATE_DELAY_S = 2.0


def _inject_hr_site(torrents):
    """--hr-site: 按种子轮转注入**真实 HrJudgement**(站点接入形态) —— 冒烟的既知盲区:

    FakeTorrent.hr_judgement 恒 None(替身没接判定桥), 故桩冒烟从头到尾只渲染过
    safety_display 的 judged=None 分支(本地兜底/不适用); 站点在线判定的 hr_safety_src
    token 与详情抽屉 hrStateLine 短语在前端从未被真渲染过。
    这里 monkeypatch 每个种子的 hr_judgement, 按 v3 四行判定表逐行轮转 7 场景:
    行1 考察中 / 行2 终态 B-C-D / 行3 放行记录 / 行4 本地兜底 / judged=None 未接入回落。
    身份与 facts.lane 强耦合(真判定里档位决定身份, resolve_identity 各行的 reason 原文直抄。
    注: 2026-11-07 起两侧 reason 字面有意不一致 -- 本文件按图形符号禁令把间隔号改作连字符,
    生产 resolve.py 仍是间隔号; 无断言依赖, e2e 断言取 lane 标签渲染而非 reason),
    站点侧达标结论按 HrEntry.satisfied_verdict 的档位即结论口径给(A/C=False, B=True, D=None)。
    只构造真 dataclass, 不接取数链 —— _hr_view_fields 消费的就是这些对象, 与真机同构。
    """
    from auto_qb.hr.model import (
        LANE_EXEMPT,
        LANE_SATISFIED,
        LANE_SCOPE,
        LANE_UNSATISFIED,
        SOURCE_EXEMPT,
        SOURCE_NOT_LISTED,
        SOURCE_SATISFIED,
    )
    from auto_qb.hr.resolve import HrIdentity, HrJudgement, HrSiteFacts

    # (identity, lane, reason, released_src, site_satisfied); lane="" => 命中行缺席, facts=None
    _SCENES = [
        (HrIdentity.HR, LANE_SCOPE, "清单命中-考察中(档位 A)", "", False),
        (HrIdentity.RELEASED, LANE_SATISFIED, "清单命中-已达标(B, 终态放行)", SOURCE_SATISFIED, True),
        (HrIdentity.RELEASED, LANE_UNSATISFIED, "清单命中-未达标(C, 考核结论已定, 终态放行)", "", False),
        (HrIdentity.RELEASED, LANE_EXEMPT, "清单命中-已免罪(D, 终态放行)", SOURCE_EXEMPT, None),
        (HrIdentity.RELEASED, "", "放行记录(覆盖范围内未列出)", SOURCE_NOT_LISTED, None),
        (HrIdentity.NO_EVIDENCE, "", "无有效站点证据(本地判据兜底)", "", None),
    ]

    def _mk(i):
        if i % 7 == 6:
            return None  # 站点未接入: 回落 judged=None(本地兜底口径)
        identity, lane, reason, released_src, site_satisfied = _SCENES[i % 7]
        facts = HrSiteFacts(
            lane=lane,
            need_seed_seconds=3600 * (i % 48),
            remain_seconds=3600 * (i % 12),
            ratio=(i % 30) / 10,
            downloaded_bytes=None,
        ) if lane else None
        return HrJudgement(
            identity=identity,
            reason=reason,
            site_satisfied=site_satisfied,
            site="BTSchool",
            facts=facts,
            released_src=released_src,
        )

    for i, tor in enumerate(torrents):
        tor.hr_judgement = lambda i=i: _mk(i)  # 实例级覆盖: 真记录该方法无参


def _inject_hr_history(mgr, data_dir: str, scene: str):
    """--hr-scene: HR「站点状态」块与拉取历史表3.(计划 26-10-04-0312)的桩场景

    三态(冒烟的既知盲区与 --hr-site 同源: 桩 manager 没有 HR 取数线程, /api/hr/* 全族
    端点此前在冒烟里只能走到「未启用」空态, 启用态 / 表3. 时间轴从未被真浏览器渲染过):
      on    启用 + 五形态历史(默认): 完成(ok) / 部分-截断(warn) / 拦下-未到时刻(dim,
            defer) / 通道不可用(err) / 对账(blue) 各一条, 跨两站(HHan + HDSky)合并成
            时间轴; 完成行带 A/B/C 三档 lanes 快照 = 「行展开明细子行」的数据面。
            五形态的 action/kind/trigger 字面量逐一对齐 service 记录器的真实写点
            (refreshed/partial/waiting/no-channel/confirm-empty), 不凭空造形态。
      empty 启用 + 零历史: 空态文案(「最近还没有拉取记录」)。
      off   未启用: 保持 FakeConfig 默认(hr_check.enabled=False), /api/hr/status 回
            enabled=false, 前端站点状态块与表3. 段都显示未启用文案。

    保真口径: 只灌 HrHistoryEvent **输入**, 22 键人话行(徽章色档/耗时文案/档位人话)
    全部经生产 hr.status.history_rows 现算 —— 桩不复制展示层的映射逻辑(替身漂移 =
    自以为在测, 见 kb.pit show stubs-sim-helpers-fakeconfig-config)。HDSky 除进 service 的 site_confs
    外, 还要在 config.trackers 补一个**绑定壳**(见下方站点绑定段): 表3. 是跨站合并
    时间轴, 站点 chips 需要第二个站才能目检; 种子行的站点匹配不受影响 —— 行 site 取
    rec.tracker_conf(合成种子的 tracker_conf 恒指 HHan 对象), HDSky 壳无任何种子引用。
    """
    from types import SimpleNamespace

    from auto_qb.config.models import HrCheckConfig, SiteHrCheckConfig
    from auto_qb.hr.fetcher import NullFetcher
    from auto_qb.hr.model import HrHistoryEvent
    from auto_qb.hr.runtime import HrRuntimeStatus
    from auto_qb.hr.service import HrRefreshService

    if scene == "off":
        return  # 未启用态: 配置保持默认关, 端点回 enabled=false(前端显示未启用文案)

    mgr.config.hr_check = HrCheckConfig(enabled=True)
    svc = HrRefreshService(
        data_dir=data_dir,
        global_conf=mgr.config.hr_check,
        site_confs={
            # 桩模拟「已绑定」: 页面形态显式给 list(models 派生键默认已改空, 真值在 SITE_PRESETS)
            "HHan": SiteHrCheckConfig(enabled=True, tracker="HHan", listing="list"),
            "HDSky": SiteHrCheckConfig(enabled=True, tracker="HDSky", listing="list"),
        },
        fetcher=NullFetcher("桩服务不执行取数"),
        owner="harness",
        allow_fetch=False,
    )
    if scene == "on":
        now = time.time()
        events = {
            "HHan":
                [
                    # 完成(ok) + lanes 多档可展开行: A/B/C 三档快照(status=ok 本波有效),
                    # 字段抄 _append_history 的 snapshot 口径(lane/status/pages/rows/detail)
                    HrHistoryEvent(
                        ts=now - 300,
                        kind="wave",
                        trigger="auto",
                        action="refreshed",
                        reason="覆盖完成(A 全深度, B/C 命中本地全集)",
                        pages=6,
                        rows=214,
                        torrents_ok=3,
                        torrents_fail=0,
                        verified=1,
                        elapsed_s=42.6,
                        lanes=[
                            {
                                "lane": "A",
                                "status": "ok",
                                "pages": 3,
                                "rows": 96,
                                "detail": "全深度翻完"
                            },
                            {
                                "lane": "B",
                                "status": "ok",
                                "pages": 2,
                                "rows": 78,
                                "detail": "命中本地全集"
                            },
                            {
                                "lane": "C",
                                "status": "ok",
                                "pages": 1,
                                "rows": 40,
                                "detail": "命中本地全集"
                            },
                        ],
                        notes=["B/C 档第 1 页即命中本地全集, 提前收档"],
                        by="harness",
                    ),
                    # 部分-截断(warn): 预算/页数上限截断, 截断点之前的数据仍有效
                    HrHistoryEvent(
                        ts=now - 1900,
                        kind="wave",
                        trigger="auto",
                        action="partial",
                        reason="达到单波页数上限(30), A 档截断",
                        pages=4,
                        rows=118,
                        torrents_ok=1,
                        torrents_fail=0,
                        verified=0,
                        elapsed_s=28.1,
                        lanes=[{
                            "lane": "A",
                            "status": "ok",
                            "pages": 4,
                            "rows": 118,
                            "detail": "达到单波页数上限截断(截断点之前有效)"
                        }],
                        by="harness",
                    ),
                    # 通道不可用(err): HrChannelUnavailable 波终态(还没碰到任何档位, lanes 空)
                    HrHistoryEvent(
                        ts=now - 4900,
                        kind="wave",
                        trigger="auto",
                        action="no-channel",
                        reason="扩展未连接(静默 184s)",
                        elapsed_s=0.4,
                        by="harness",
                    ),
                ],
            "HDSky":
                [
                    # 拦下-未到时刻(dim): defer(立即拉取被频控闸拦下; 记录器口径
                    # kind=defer + trigger=manual + action=waiting, 计数字段全 0)
                    HrHistoryEvent(
                        ts=now - 3400,
                        kind="defer",
                        trigger="manual",
                        action="waiting",
                        reason="未到可取时刻(min_interval, 还差 812s)",
                        by="harness",
                    ),
                    # 对账(blue): confirm_empty 事件(action=confirm-empty 本就不在徽章表内,
                    # kind 特判优先 —— run_hr_confirm_empty 的原话 reason 直抄)
                    HrHistoryEvent(
                        ts=now - 6600,
                        kind="confirm_empty",
                        trigger="confirm",
                        action="confirm-empty",
                        reason="人工对账: 确认账号 HR 清单为空(--hr-confirm-empty), 零行波恢复签发放行, 非零行自动失效",
                        by="harness",
                    ),
                ],
        }
        for site, evs in events.items():
            with svc.store(site).hold() as session:
                session.data.history.extend(evs)
                session.commit(now)

    # 端点侧的站点接入绑定: /api/hr/sites/{site}/entries 与 /api/hr/history?site= 按
    # config.trackers.<站>.hr_check.enabled 判站点接入(生产口径), 不绑则站点明细端点
    # 全 404 —— 前端打开站点状态块会给每个站点拉一次表1.(loadHrStatus 首拉), 404 以
    # console.error 落进冒烟末尾的「无 console.error」总检(实测 2 错误/皮肤, 恒红)。
    # 壳只当绑定用: domains/tags 给无害占位值, 不与任何合成种子的 tracker 域相撞。
    for name in svc.enabled_sites():
        tracker = mgr.config.trackers.get(name)
        if tracker is None:
            tracker = FakeTracker(name, hr=None, rules=[])
            tracker.tags = [name]
            tracker.domains = [f"tracker.{name.lower()}.invalid"]
            mgr.config.trackers[name] = tracker
        tracker.hr_check = SiteHrCheckConfig(enabled=True, tracker=name, listing="list")

    # 站点状态块(/api/hr/status)与表3.(/api/hr/history)同源的消费面: 真读 service 的
    # 磁盘文件, 桩只补「线程在跑」的运行时快照与一个永远 409 的立即拉取(桩没有取数线程)。
    # revision 也一并给(webui 视图重建基线读它, 真 HrRuntime 上是 publisher.revision 属性)
    mgr.hr = SimpleNamespace(
        service=svc,
        revision=0,
        status=lambda: HrRuntimeStatus(
            enabled=True,
            sites=svc.enabled_sites(),
            sites_dir=svc.dir,
            writer="harness",
            fetch_enabled=False,
            worker_running=False,
            poll_interval=300.0,
            note="桩服务: 只读展示, 不执行取数",
        ),
        request_refresh=lambda sites=None: {
            "requested": [],
            "note": "桩服务不执行取数"
        },
    )


class _FileEntry(dict):
    """文件条目: dict 兼容 + 属性访问(qB 真机同形态)

    两个消费面的交集: (a)详情抽屉 /api/torrents/{hash}/files 直出 JSONResponse(dict 可序列化);
    (b)真实归组管线读 f.name / f.size(属性访问, qB TorrentFileDictionary 是对象)。冷启动两跳
    模式(--boot-first on)走真归组, 纯 dict 会让 300 次归组全数落进待归组补偿
    ('dict' object has no attribute 'name', 2026-11-18 实测); 纯 SimpleNamespace 会让 files
    端点 500(json.dumps 不认)。dict 子类两头都过, JSON 输出与纯 dict 逐字节一致。
    """
    def __getattr__(self, k):
        try:
            return self[k]
        except KeyError as e:
            raise AttributeError(k) from e


class _BootGate:
    """归组 files 单发闸(冷启动两跳观测, plan 26-11-18-0259 S2 e2e; 仅 --boot-first on 武装)

    动机: 桩管线(进程内 FakeClient)整条跑完是毫秒级, 「首跳基础代」的 HTTP 观察窗口天然
    不存在 —— 与 S0 真机取证同款瓶颈(管线挡住发布窗口)。武装后首个 torrents_files 调用
    (归组逐种子单发的第一发)挂起, 管线就停在「提前发布基础代之后、归组之前」—— HTTP 侧
    确定性观察基础代; open() 放行后管线照常完成, 既有收尾发布点落补全代。

    挂点安全性: 提前发布在 _refresh_torrents 内 apply_sync 之后立即执行(在任何 files 单发
    之前), 所以无论首个调用来自归组还是其它相位, 闸口都停在基础代已发布的窗口内。
    超时自动放行(默认 30s): 观测端崩溃/忘记开闸时管线自行走完, 桩永不死锁。
    """
    def __init__(self, client, timeout_s: float = 30.0):
        self._event = threading.Event()
        self._timeout = timeout_s
        self._orig = client.torrents_files
        client.torrents_files = self._files  # 实例级替换: 包装 FakeClient 的 files 单发

    def _files(self, h, **kw):
        if not self._event.wait(self._timeout):
            print("[harness] boot gate 超时自动放行(观测端未开闸?)", flush=True)
        return self._orig(h, **kw)

    def open(self) -> None:
        self._event.set()


def _install_boot_first_controls(app, mgr, boot_go: "threading.Event", gate: _BootGate) -> None:
    """冷启动两跳观测控制端点(plan 26-11-18-0259 S2 e2e; 仅回环测试桩, 不进生产)

    - POST /__harness__/boot_go : 放行主线程的启动首轮, 并等「提前发布的基础代」落位后返回
      —— 观测端随后轮询拿到的就是首跳; 放行前先补一次 web.touch(提前发布门控要求
      Web 客户端活跃, 观测端只打本端点时也能工作)。
    - POST /__harness__/boot_gate: 开归组 files 闸 -> 管线完成 -> 既有收尾发布点落补全代。
    路由登记与 _install_search_refresh_probe 同款: 先登记再整体挪到路由表最前
    (create_app 末尾的 StaticFiles "/" 是 POST 兜底匹配, 后追加的路由永远轮不到)。
    """
    first_probe = len(app.router.routes)

    @app.post("/__harness__/boot_go")
    def _boot_go():
        ver0 = mgr.web.group_view_ver
        mgr.web.touch()  # 提前发布门控(is_active: WEB_VIEW_TTL=10s)需要活跃窗口
        boot_go.set()
        deadline = time.time() + 15.0
        while time.time() < deadline and mgr.web.group_view_ver == ver0:
            time.sleep(0.05)  # 等基础代落位(闸口挂起前必已发布; 超时兜底防观测端死等)
        return {"go": True, "ver_before": ver0, "ver": mgr.web.group_view_ver}

    @app.post("/__harness__/boot_gate")
    def _boot_gate():
        ver0 = mgr.web.group_view_ver
        gate.open()
        return {"gate": "open", "ver_before": ver0, "ver": mgr.web.group_view_ver}

    probes = app.router.routes[first_probe:]
    del app.router.routes[first_probe:]
    app.router.routes[0:0] = probes


def _target_hashes(mgr, cmd: str, body: dict):
    """命令影响到的 hash 列表(桩里没有真实 qB, 只能按 payload 展开)"""
    if cmd in ("pause_torrent", "resume_torrent"):
        h = body.get("hash")
        return [h] if h else []
    if cmd in ("pause_group", "resume_group"):
        return list(mgr.store.groups.get(body.get("key") or (), []))
    if cmd == "bulk_torrents":
        out = list(body.get("hashes") or [])
        for k in body.get("keys") or []:
            out.extend(mgr.store.groups.get(k, []))
        return list(dict.fromkeys(out))
    return []


def _reannounce_hashes(mgr, cmd: str, body: dict):
    """强制汇报的目标 hash(桩里按 payload 展开; 组目标取当前组成员)"""
    if cmd == "reannounce_torrent":
        h = body.get("hash")
        return [h] if h else []
    if cmd == "reannounce_group":
        return list(mgr.store.groups.get(body.get("key") or (), []))
    return []


def _restore_state(mgr, hashes):
    """把 _apply_truth 改过的种子还原成**最初**的 state

    !为什么需要: 真机上"暂停"是永久的, 但桩服务是**长驻**的(起一次要跑很多轮冒烟, 红绿双验
    更是同一进程反复跑)。状态一旦永久累积, 跑过一轮"整剧暂停"(合成数据里一剧 = 全部种子)之后,
    下一轮冒烟里**所有行都是 s-paused** => 所有"挑一个未暂停的行"的断言全部假失败 —— 实测第二轮
    就 4 条断言因此变红, 而它们跟被测代码毫无关系。
    !记的是**最初**值(不是上一次命令后的值): pause->resume 连续两次操作同一批种子时, 若记
    "上一次", 回弹会把它们还原成暂停态。
    """
    orig = getattr(mgr, "_harness_orig_state", None) or {}
    new_states = {}
    for h in hashes:
        if h in orig and mgr.store.by_hash.get(h) is not None:
            new_states[h] = orig[h]
    if new_states:
        _publish_with_delta(mgr, new_states)


def _publish_with_delta(mgr, new_states):
    """发布"状态已变"的新版视图, 并**按增量协议保真**把脏行喂进增量时间线(plan 26-10-07-0414 S4)

    真机上状态变化经主循环 sync 增量推导: store._apply 应用增量 patch, 写 delta_fields
    (变化字段集)/view_changed/dirty_groups 并推进 rounds_applied, flush_views 每拍排空
    (_drain_delta_locked)并入 _delta_pending, _publish_locked 落代时折叠成时间线条目。

    !桩保真(S6/S7 间回归修复, 2026-10-07): 本函数 S4 期曾直改 FakeTorrent.state + 手写
      delta_fields/view_changed 绕过 _apply —— 当时能过; S5b 给 flush_views 加了 keyed
      判定(「本拍确有新 _apply 轮(rounds_applied 前进)」才认行级键, 防 S1 残值误判),
      绕过 => rounds_applied 不前进 => keyed=False => unkeyed_command_source => 命令真值轮
      **恒 full**(增量被静默降级为全量, 违背"增量成为默认路径"的计划目标; S7 收尾冒烟
      抓到, 净树 stash 对照确认非 S7 引入)。生产主循环每拍都跑 _apply 不受影响 => 这是
      **桩失真不是生产回归**。
    修法 = 让桩走生产同一条推导: 目标 state 作为增量 patch 喂给**真 store._apply**
    (patch 形状与 qB sync 增量响应同形: 只含变化种子的变化字段), 不再手工预写任何
    store 增量字段。FakeTorrent.apply_delta 与 TorrentRecord.apply_delta 同语义
    (tests/unit/helpers.py :805), patch 里 state 变化会推出 delta_fields/dirty_groups/
    view_changed/rounds_applied++ 全套。若只 rebuild_views, 新代的 delta 桶恒空:
    前端(S4 起默认带 delta=1)每轮都收 "full=false + 空 delta", 真值永远到不了行上
    (2026-10-07 S4 冒烟实测: 暂停后 delta.torrents=[] 而非真值行)。

    !回弹(_restore_state)同样走这里 —— 否则回弹版同样推不出脏行, 前端行会永久停在
    "已暂停"的陈旧增量上(旧全量前端每轮整表替换, 天然掩盖了这一失真)。
    """
    patches = {}
    for h, s in new_states.items():
        if mgr.store.by_hash.get(h) is not None:
            patches[h] = {"state": s}
    if not patches:
        return
    mgr.store._apply(patches, [], full=False)
    mgr.web.flush_views(force=True)


def _revert_after_consume(mgr, hashes, wait_ms: int):
    """等真值这一版**真的被 /api/state 取走**之后, 再等 wait_ms 回弹

    !不能直接 `Timer(revert_ms)` 定时回弹: 回弹可能跑在前端看到真值**之前**(实测一次"整组暂停"
    的撤下因此被拖到 4149ms —— 真值被回弹改回去了, 前端要等到下一次回弹才碰巧对上)。以
    `web.pending_ver` 判"这一版已被消费"(它在 `web.ensure_state` 里被清空), 再等一小段,
    回弹就一定落在前端观测之后。
    """
    deadline = time.time() + 8.0
    while time.time() < deadline and getattr(mgr.web, "pending_ver", None) is not None:
        time.sleep(0.05)
    time.sleep(max(0, wait_ms) / 1000.0)
    _restore_state(mgr, hashes)


def _apply_truth(mgr, cmd: str, body: dict, revert_ms: int = 0):
    """把命令**真的**落到合成数据上 —— 否则真值永远不到, 乐观态只能靠 3s 兜底收尾,
    于是任何「真值对齐」类断言都测不到东西(只会测到"走满 3s")。

    这也是本桩此前最大的失真: 只回 ok 不改状态, 于是 issue 26-09-19-2024 那种
    "真值到了也不清 pending"的缺陷在本地完全无法暴露。

    `revert_ms` > 0 时, 真值被前端取走后再等这么久把它还原(见 _revert_after_consume) ——
    让长驻桩服务可以反复跑而不累积状态。

    S5 e2e 真值落地(计划 26-10-30-0610): rename_torrent / speed_alt_toggle 两命令的真值通道
    与 pause/resume 的 kind 同理 —— 桩没有真实 qB, 命令泵只回执不执行, 不在这里落地的话
    乐观值永远走 3s/8s 兜底收尾, e2e 的「轮询/快照确认后不弹回」断言测不到东西(与本函数
    原动机同: 真值不到, 对齐类断言集体测假)。
      rename: 真值 = 快照 name —— 经 store._apply 增量 patch 走生产同款推导(与
              _publish_with_delta 的保真纪律一致, 直改 rec.name 推不出 delta 桶);
      alt:    真值 = server_state.use_alt_speed_limits —— store.server_state 随
              /api/state status.server 恒回传且不进视图版本, 直改即可; 首次样例用
              helpers 的六字段齐全 server_state(), 免得统计面板读到缺键。
    两条都不参与 --state-revert-ms 回弹: rename 由用例自己改名还原, alt 由用例点回
    (长驻桩共享实例, 用例自理收尾 —— 与既有 pause/resume 的回弹机制互不搭界)。
    """
    if cmd == "rename_torrent":
        h = (body or {}).get("hash")
        name = str((body or {}).get("name") or "").strip()
        if h and name and mgr.store.by_hash.get(h) is not None:
            mgr.store._apply({h: {"name": name}}, [], full=False)
            mgr.web.flush_views(force=True)
        return
    if cmd == "speed_alt_toggle":
        ss = dict(mgr.store.server_state or server_state())
        ss["use_alt_speed_limits"] = not bool(ss.get("use_alt_speed_limits"))
        mgr.store.server_state = ss
        return
    act = body.get("action") if cmd == "bulk_torrents" else cmd.split("_", 1)[0]
    if act not in ("pause", "resume"):
        return
    orig = getattr(mgr, "_harness_orig_state", None)
    if orig is None:
        orig = {}
        mgr._harness_orig_state = orig
    hashes = _target_hashes(mgr, cmd, body)
    new_states = {}
    for h in hashes:
        tor = mgr.store.by_hash.get(h)
        if tor is None:
            continue
        orig.setdefault(h, tor.state)  # 只记最初值(见 _restore_state)
        if act == "pause":
            new_states[h] = _PAUSED_STATE
        else:
            new_states[h] = _RESUME_DONE if getattr(tor, "progress", 0) >= 1 else _RESUME_TODO
    # !不再直改 tor.state(那会让真 _apply 的 apply_delta 比不出变化), 目标 state 作为
    #   增量 patch 经 _publish_with_delta 喂给真 _apply, 由 store 完成生产同款推导。
    # 版本号自增 => 前端下一次 /api/state 拿到新数组(而不是"版本未变"空响应)
    _publish_with_delta(mgr, new_states)
    if revert_ms > 0 and hashes:
        threading.Thread(target=_revert_after_consume, args=(mgr, hashes, revert_ms), daemon=True).start()


def _reannounce_receipt(mgr, cmd: str, body: dict):
    """reannounce 命令的回执(按 state 判活跃, 复刻后端第二道闸, issue 26-10-17-1703 D7-2.)

    兜底命令泵原来对一切命令直接写 {"status": "ok"} —— 非活跃种子的 reannounce 因此永远回
    ok, 后端第二道闸的 warn 路径(与前端 _reannounceAll 的 skip 降级、删除链的收敛)在 e2e
    桩上**不可达**: 删除确认框那条 warn 不放行的旧 bug 在桩上永远复现不了。这里按
    `commands.py::reannounce_blocked` 同判据(从生产单点导入, 不另抄一份)补上:
      单种: 目标非活跃 -> warn「种子非活跃...」(文案与后端逐字一致);
      组:   成员全部非活跃 -> warn「组内 N 个种子均非活跃, 已跳过」(含部分活跃 -> ok,
            与后端 _reannounce_active 过滤后投递同效果)。
    返回 None = 不受影响, 照旧按 mode 写 ok/error。
    """
    if cmd == "reannounce_torrent":
        h = body.get("hash")
        rec = mgr.store.by_hash.get(h) if h else None
        if rec is not None and getattr(rec, "state", None) in REANNOUNCE_BLOCKED_STATES:
            return {"status": "warn", "error": "未确认: " + REANNOUNCE_INACTIVE_SKIP, "code": RC_REANNOUNCE_INACTIVE}
    elif cmd == "reannounce_group":
        members = mgr.store.groups.get(body.get("key") or (), [])
        if members and all(getattr(m, "state", None) in REANNOUNCE_BLOCKED_STATES for m in members):
            return {
                "status": "warn",
                "error": f"未确认: 组内 {len(members)} 个种子均非活跃, 已跳过",
                "code": RC_REANNOUNCE_INACTIVE,
            }
    return None


def _skip_precheck_receipt(mgr, cmd: str, body: dict, mode: str):
    """跳检预检三分流桩回执(plan 26-12-13-1656 §3.8/§4.3): 桩无真 ops 判定, 按 mode
    伪造 truth.results(每行 {hash, name, cls, reasons}), 让跳检六分支在 e2e 可达。
    ok 全可跳检 / need-force 混 ok+force / forbidden 含 blocked / mixed 三种 cls 全含。
    返回 None = 非预检命令, 照旧按 cmd-result 写回执。"""
    if cmd != "skip_check_precheck" or mode == "ok":
        return None
    hashes = [str(h) for h in (body.get("hashes") or []) if h]
    if not hashes:
        return None
    results = []
    for i, h in enumerate(hashes):
        name = getattr(mgr.store.by_hash.get(h), "name", "") or h[:8]
        cls, reasons = "ok", []
        if mode == "need-force" and i == len(hashes) - 1:
            cls = "force"
            reasons = [{"gate": "dedup", "cls": "force", "text": "桩值: 需强制跳检"}]
        elif mode == "forbidden":
            cls = "blocked"
            reasons = [{"gate": "filelist", "cls": "blocked", "text": "桩值: 禁止跳检"}]
        elif mode == "mixed":
            if i % 3 == 0:
                cls = "blocked"
                reasons = [{"gate": "filelist", "cls": "blocked", "text": "桩值: 禁止跳检"}]
            elif i % 3 == 1:
                cls = "force"
                reasons = [{"gate": "dedup", "cls": "force", "text": "桩值: 需强制跳检"}]
        results.append({"hash": h, "name": name, "cls": cls, "reasons": reasons})
    summary = {
        "ok": sum(1 for r in results if r["cls"] == "ok"),
        "force": sum(1 for r in results if r["cls"] == "force"),
        "blocked": sum(1 for r in results if r["cls"] == "blocked"),
    }
    return {"status": "ok", "error": "", "truth": {"results": results, "summary": summary}}


def _probe_terminal_late(mgr, cmd_id: str, hashes: list, target: str, delay_s: float):
    """probe 档晚到终态(plan 26-12-13-1656 §4.3): 延迟后经 set_result 补发同 cmd_id
    的 ok+confirm 回执, SSE 的 cmd 事件触发前端 _relocateProbeTerminal 待续分派。"""
    time.sleep(delay_s)
    mgr.web.set_result(
        cmd_id,
        "ok",
        "",
        truth={
            "results": [{
                "cls": "confirm",
                "hashes": hashes,
                "target": target,
                "form": "dir_alias"
            }],
            "summary": {
                "confirm": 1
            },
        },
    )


def _start_command_pump(mgr, mode: str, revert_ms: int = 0, wait_ms: int = 0, skip_precheck: str = "ok"):
    """兜底命令泵: 桩服务没有主循环, 命令没人消费 => 前端 waitCmd 会一直轮询到超时。

    这里不**执行**命令(合成数据没有真实 qB 可打), 只按 mode 写回执, 让前端的命令
    闭环可测: ok = 正常完成(乐观值被真值取代), error = 失败(乐观值必须**回滚**),
    hang = 不回执(验证 3s 回落真值, 不留假状态), reject = 拒单形状(status=error +
    code="partial_group", 无状态变更) —— 让删除框按码分流的「整批被拒」档首次可达
    (plan 26-12-12-1431 §3.8; 后端判定本身仍只在单测里覆盖), probe = 移动命令两段
    回执(plan 26-12-13-1656 §4.3: 先 warn+probing 受理开探测中窗, 再经 set_result
    补发 ok+confirm 终态触发晚到收口)。

    !所有回执统一经 mgr.web.set_result 写(不再直写 results 字典) —— set_result 内部
    notify("cmd") 才发 SSE; 直写只有轮询能读到, 探测晚到终态只由 SSE 待续分派触发,
    桩不发 SSE 则该分支永不可达(计划 §4.3 S2 第一步打通点)。
    skip_precheck 仅拦截 skip_check_precheck 命令, 伪造 truth.results 的三分流形状。
    """
    if mode == "hang":
        return None

    def _loop():
        while True:
            try:
                # !队列元素是 **2 元组** (cmd, body), cmd_id 在 body 里 —— 按 3 元组解包会抛
                # ValueError, 命令被吃掉且永远没有回执(前端一直轮询, 表现为"点了没反应")。
                _cmd, body = mgr.web.commands.get(timeout=0.2)
            except queue.Empty:
                continue
            except Exception:
                time.sleep(0.2)
                continue
            cmd_id = (body or {}).get("cmd_id")
            if not cmd_id:
                continue
            # 跳检预检桩值(plan 26-12-13-1656 §4.3): 伪造 truth.results 三分流, 让跳检
            # 六分支在 e2e 可达(桩无真 ops 判定); 非预检命令返回 None 照旧走下面各档。
            pre = _skip_precheck_receipt(mgr, _cmd, body or {}, skip_precheck)
            if pre is not None:
                mgr.web.set_result(cmd_id, pre["status"], pre["error"], truth=pre["truth"])
                continue
            # probe 档: 移动命令两段回执 —— warn+probing 受理(前端开探测中窗+登记收口人),
            # 再延迟补发 ok+confirm 终态(SSE 触发 _relocateProbeTerminal)。非移动命令不受影响。
            is_move = _cmd == "set_torrent_location" or (
                _cmd == "bulk_torrents" and (body or {}).get("action") == "location"
            )
            if mode == "probe" and is_move:
                mh = [str(h) for h in ((body or {}).get("hashes") or []) if h]
                if not mh and (body or {}).get("hash"):
                    mh = [str(body["hash"])]
                target = str((body or {}).get("location") or "")
                mgr.web.set_result(
                    cmd_id,
                    "warn",
                    "已受理: 同机探测进行中 1 项, 探测结论到达后自动续跑",
                    truth={
                        "results": [{
                            "cls": "probing",
                            "hashes": mh,
                            "target": target
                        }],
                        "summary": {
                            "probing": 1
                        }
                    },
                )
                threading.Thread(
                    target=_probe_terminal_late,
                    args=(mgr, cmd_id, mh, target, _PROBE_LATE_DELAY_S),
                    name="harness-probe-terminal",
                    daemon=True,
                ).start()
                continue
            # 非活跃目标的 reannounce 先过第二道闸(与后端同判据): 回 warn 而非 ok ——
            # 否则删除链「照发->warn->不放行->删除被中止」的旧 bug 在桩上永不可达
            gate = _reannounce_receipt(mgr, _cmd, body or {})
            if gate is not None:
                mgr.web.set_result(cmd_id, gate["status"], gate["error"], code=gate.get("code", ""))
                continue
            # 强制汇报的逐目标回执(计划 26-10-19-2007 S5/S6): 与后端 check_pending 同形 ——
            # truth.results 带出每个 hash 的结论, 前端据此把结果落到**行上**(站点 chip 右槽)。
            # 桩里没有真 tracker: 判据取「该行站点已报错(tracker_health_msg 非空)」= 拒绝,
            # 其余 = 确认。这样 e2e 能构造"3 个目标、1 个被拒"的部分失败场景。
            if _cmd in ("reannounce_torrent", "reannounce_group"):
                hs = _reannounce_hashes(mgr, _cmd, body or {})
                results = []
                for h in hs:
                    rec = mgr.store.by_hash.get(h)
                    bad = bool(getattr(rec, "tracker_health_msg", ""))
                    results.append(
                        {
                            "hash": h,
                            "status": "error" if bad else "ok",
                            "reason": ("失败: tracker 未接受汇报(not working): " + rec.tracker_health_msg) if bad else "",
                        }
                    )
                ok_n = sum(1 for r in results if r["status"] == "ok")
                err_n = len(results) - ok_n
                msg = f"成功 {ok_n}, 失败 {err_n}, 未确认 0"
                reasons = [r["reason"] for r in results if r["reason"]]
                if reasons:
                    msg += ": " + "; ".join(reasons[:3])
                mgr.web.set_result(
                    cmd_id,
                    "error" if err_n else "ok",
                    msg if err_n else "",
                    truth={"results": results},
                )
                continue
            if mode == "error":
                # 失败**不改状态**: 前端必须回滚到原值(回滚干净由冒烟 error 模式断言)
                mgr.web.set_result(cmd_id, "error", "桩服务注入的失败(用于验证乐观 UI 回滚)")
            elif mode == "reject":
                # 整批被拒形状(plan 26-12-12-1431 §3.8): status=error + code="partial_group",
                # 文案刻意沿用真实拒单口径(组名是用户可控内容) —— 前端必须按 code 分流,
                # 不能靠文本关键词, 否则这个「名字里带关键词」的坑在 e2e 里测不出来。
                # 不改状态、不带 truth: 拒单意味着整批未执行, 前端该档不渲染计数。
                mgr.web.set_result(
                    cmd_id,
                    "error",
                    ("辅种组「Show」还有 1 个成员未包含: 删除文件会破坏它们共享的文件(不可逆), "
                     "请改选整组后重试"),
                    code="partial_group",
                )
            else:
                if wait_ms:
                    # !模拟真机「主循环正忙着, 命令排在后面」: 回执与真值是**同一轮主循环**里
                    # 出来的, 所以两者一起延后 —— 不是只延后回执。本地桩没有主循环, wait_ms 恒为 0,
                    # 于是"命令投递到回执"这一段在本地从来测不到, 而真机上它恰恰是最长的那一段。
                    time.sleep(wait_ms / 1000.0)
                mgr.web.set_result(
                    cmd_id,
                    "ok",
                    timing={
                        "wait_ms": round(wait_ms, 1),
                        "exec_ms": 1
                    },  # 埋点口径与后端 _timing() 一致
                )
                # 先回执、后改状态(复刻真机补刷新的错位, 见 _TRUTH_DELAY 注释)
                time.sleep(_TRUTH_DELAY)
                try:
                    _apply_truth(mgr, _cmd, body, revert_ms)  # !队列解出来的是 _cmd(与 cmd 区分开)
                except Exception as e:  # 桩的健壮性优先: 同步失败也不能拖死命令泵
                    print(f"[harness] 状态同步失败: {e}", file=sys.stderr)

    t = threading.Thread(target=_loop, name="harness-cmd-pump", daemon=True)
    t.start()
    return t


def _is_loopback(host: str) -> bool:
    """只认回环地址: `localhost` / `::1` / 127.0.0.0/8(含 `0.0.0.0` 之外的任何写法)"""
    if host in ("localhost", "::1"):
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def _isolate_gtm_discovery(tmp: str) -> None:
    """把 GTM 指针发现根重定向到桩私有临时目录 —— 桩前提「工具不运行」不能赌开发者机器状态

    背景(issue 26-11-18-0308-test-e2e-settings-backup-gtm-bundle-drift): GTM bundle 段上线后,
    `backup._gtm_section` 经 `traffic_monitor._source_status` -> `agent.status()` -> `probe()`
    -> `discover()` -> `read_pointer()` -> `endpoint_path()` 发现工具; 指针是**用户级平台目录**
    的整机共享文件(agent.pointer_dir)。本机装过工具时, 桩进程会读到真指针并探活成功 -> 导出
    bundle 带 gtm 段、导入框 gtm pill 可选 -> e2e 8 例确定性红。产品行为正确, 是**桩污染**:
    桩本该是"工具缺席"的离线形态, 却漏进了宿主的整机状态(与 tests/unit/conftest.py 的
    gtm_spike_isolation fixture 同族问题, 只是 e2e 桩不在 pytest 下, 没人替它隔离)。

    做法: 只把 agent 的 `pointer_dir()` 单点指到 <tmp>/gtm-pointer(该目录不存在 =>
    endpoint.json / deferred.json 都读不到 => discover()=None, status=not_running/not_installed)。
    不改产品代码、不写假指针、不发 HTTP; 其它 e2e(views.spec 的工具未安装态、gtm-alert 的
    /api/state 改写面)本就按"桩无工具进程"写断言, 隔离后反而与注释口径一致。
    """
    from auto_qb.core.traffic_source import agent as _gtm_agent

    isolated = os.path.join(tmp, "gtm-pointer")
    _gtm_agent.pointer_dir = lambda: isolated
    print(f"[harness] GTM 指针发现已隔离: {isolated}(不读用户级 endpoint.json)", flush=True)


def _materialize_config(path: str, port: int, skip_check_menu: bool) -> None:
    """给桩物化一份**带当前版本章**的最小合法配置(boot 期 load_config 自校验, 漂移即拒绝启动)

    桩的运行期配置是 FakeConfig(内存), 但 /api/config GET/PUT 走的是磁盘树(manager.config_path)
    —— 磁盘上没有文件时 GET 树没有 config.schema_version, PUT 的版本闸门(_reject_stale_version)
    对缺章一律拒绝, 「保存并应用」在桩上永远 400, 保存流 tests/e2e/冒烟完全测不到
    (2026-10-10 规则卡冒烟实证)。reload_config 在桩上只回执不应用(_apply_truth 只认
    pause/resume), 真配置不会顶掉 FakeConfig。
    """
    tree = {
        "config":
            {
                "schema_version": CURRENT_VERSIONS["config"],
                "interval": "60S",
                "qbittorrent": {
                    "host": "127.0.0.1",
                    "port": "16585",
                    "username": "u",
                    "password": "***"
                },
                "web":
                    {
                        "enabled": "true",
                        "host": "127.0.0.1",
                        "port": str(port),
                        "token": "",
                        "skip_local_verify": "true",
                        "skip_check_menu": "true" if skip_check_menu else "false",
                    },
            }
    }
    with open(path, "w", encoding="utf-8") as f:
        yaml.dump(tree, f, allow_unicode=True, sort_keys=False)
    load_config(path)  # 模板漂移让桩显式起不来, 而不是第一次 PUT 才 400(fail loud)


def main() -> int:
    ap = argparse.ArgumentParser(description="WEB UI 浏览器冒烟桩服务")
    ap.add_argument("--torrents", type=int, default=1500, help="合成种子总数")
    ap.add_argument("--groups", type=int, default=200, help="归组数量(每组 2 个种子)")
    ap.add_argument("--no-groups", action="store_true", help="不建分组(纯平铺)")
    ap.add_argument(
        "--hr-site",
        action="store_true",
        help="注入站点接入形态的真实 HrJudgement(轮转全分支) —— 冒烟盲区复现用, 见 _inject_hr_site",
    )
    ap.add_argument(
        "--hr-scene",
        choices=["on", "empty", "off"],
        default="on",
        help="HR 在线核实桩场景(默认 on, 见 _inject_hr_history): on = 启用 + 五形态拉取历史"
        "(表3.); empty = 启用 + 零历史(空态); off = 未启用(前端显示未启用态)。"
        "配套 e2e 轮 E2E_HR_SCENE —— 仅 on 跑表3.断言组(tests/e2e/hr-history.spec.mjs)",
    )
    ap.add_argument(
        "--site-alert",
        choices=["on", "off"],
        default="on",
        help="站点健康两态桩(默认 on, 见 _inject_site_alerts): 1 行缺站点配置 + 1 行 tracker 报错, "
        "供 tests/e2e/site-alerts.spec.mjs 断言站点 chip 左槽图标(计划 26-10-19-2007 S3)",
    )
    ap.add_argument(
        "--boot-first",
        choices=["on", "off"],
        default="off",
        help="冷启动两跳观测模式(默认 off, 见文件头参数节): on = store 不预灌, 启动首轮经真实"
        " _sync_line 在主线程跑(提前发布基础代), 归组 files 单发在闸口挂起, 由"
        " /__harness__/boot_go 与 /__harness__/boot_gate 分两跳放行。配套 e2e 轮 E2E_BOOT_FIRST",
    )
    ap.add_argument(
        "--cmd-result",
        choices=["ok", "error", "hang", "reject", "probe"],
        default="ok",
        help="命令泵回执(默认 ok; probe = 移动命令探测中受理 + 晚到需确认终态, 见文件头参数节)",
    )
    ap.add_argument(
        "--skip-precheck",
        choices=["ok", "need-force", "forbidden", "mixed"],
        default="ok",
        help="跳检预检三分流桩值(默认 ok; 见文件头参数节)",
    )
    ap.add_argument(
        "--skip-check-menu",
        choices=["on", "off"],
        default="on",
        help="web.skip_check_menu 桩值(默认 on): off 起盘验 fail-closed 门控 —— "
        "「跳检...」在多选与单选菜单都不渲染(配套 e2e 轮 E2E_SKIP_CHECK=off, tests/e2e/menus.spec.mjs)",
    )
    ap.add_argument(
        "--state-revert-ms",
        type=int,
        default=1500,
        help="真值**被 /api/state 取走后**再等多少 ms 还原成初始状态(默认 1500, 让长驻桩服务可反复跑;"
        " 0 = 不还原, 永久生效)。注意不是「真值生效后 N ms」—— 定时回弹会跑到前端观测之前"
        "(见 _revert_after_consume)",
    )
    ap.add_argument(
        "--cmd-wait-ms",
        type=int,
        default=0,
        help="模拟真机「主循环正忙, 命令排在其后」: 回执与真值**一起**延后这么久(两者出自同一轮"
        "主循环)。本地桩没有主循环, wait_ms 恒为 0 => 「命令投递->回执」这一段从来测不到, "
        "而真机上它往往是最长的那一段。0 = 瞬时(默认)",
    )
    ap.add_argument("--host", default="127.0.0.1", help="监听地址(**只接受回环**)")
    ap.add_argument("--port", type=int, default=0, help="监听端口(默认 0 = OS 分配; 排障时才显式指定具体口, 多 clone 下固定口会互相抢)")
    args = ap.parse_args()

    # !本服务故意免鉴权(skip_local_verify), 绑到非回环等于把 WEB UI 交给整个局域网。
    if not _is_loopback(args.host):
        print(
            f"[harness] 拒绝启动: --host 只接受回环地址(127.0.0.0/8 / ::1 / localhost), 收到 {args.host!r}\n"
            "          该服务免鉴权, 绑非回环会把它暴露给同网段的任何人。",
            file=sys.stderr
        )
        return 2

    # 端口与监听共用**同一个 socket**(计划 26-11-03-0316 S1): 先 bind 拿到实端口, 再交给
    # uvicorn `run(sockets=[sock])`, 取号与监听之间没有 TOCTOU 窗口。--port 0 = OS 分配;
    # 绑定失败在这里就响亮报错(打印地址/原因/下一步), 不等到 uvicorn 内部才炸。
    # 监听族按 --host 选(::1 走 IPv6; 其余回环走 IPv4), 避免预绑 socket 反而废掉原 --host 支持。
    family = socket.AF_INET6 if ":" in args.host else socket.AF_INET
    sock = socket.socket(family, socket.SOCK_STREAM)
    try:
        sock.bind((args.host, args.port))
    except OSError as exc:
        print(
            f"[harness] 绑定失败: {args.host}:{args.port} ({exc})\n"
            "          NEXT: 换 --port 0 交由 OS 分配, 或确认该端口未被占用后重试",
            file=sys.stderr
        )
        sock.close()
        return 2
    actual = sock.getsockname()[1]

    tmp = tempfile.mkdtemp(prefix="aqb-harness-")
    # 桩前提"gtm 工具不运行"必须**由桩自己保证**: 先隔离用户级指针发现, 再建 manager/create_app
    # (订阅模块构造期就可能读状态) —— 见 _isolate_gtm_discovery docstring。
    _isolate_gtm_discovery(tmp)
    state_file = os.path.join(tmp, "state.json")
    mgr = make_manager(state_file)
    mgr.client = FakeClient()
    # skip_check_menu 两态可参数化(W5 汇总): 默认 on —— 既有断言依赖「跳检...」菜单项与确认链
    # (计划 26-10-02-1955 W3); off 复刻生产默认(fail-closed), 供 e2e 轮 E2E_SKIP_CHECK=off
    # 验证门控(菜单两处都不渲染)。走真实 /api/webui/flags 端点渲染菜单, 桩只决定旗标值。
    mgr.config.web = WebConfig(
        enabled=True,
        host=args.host,
        port=actual,
        token="",
        skip_local_verify=True,
        skip_check_menu=(args.skip_check_menu == "on"),
    )
    mgr._last_conn_ok = True  # 状态栏显示"已连接"(否则前端走断连提示分支)

    # 物化落盘配置(带版本章): /api/config GET 读磁盘树, PUT 写回并过版本闸门 —— 磁盘无文件时
    # GET 树缺 config.schema_version, 保存流在桩上永远 400(见 _materialize_config docstring);
    # data_dir 同步钉到临时目录, 保存备份(.bak)不落仓库根
    mgr.config_path = os.path.join(tmp, "config.yml")
    mgr.config.data_dir = tmp
    _materialize_config(mgr.config_path, actual, args.skip_check_menu == "on")

    site_conf = mgr.config.trackers["HHan"]
    # HR 状态标签的 e2e 数据面(计划 26-11-12-1012 S3): 桩默认 add_tag / add_tag_for_satisfied
    # 恒空串 => 前端 tagClass(decorate.js)永远打不出 hr-pending / hr-done, 列表里没有带 HR 状态
    # 类的标签 chip, S3 的竖线像素断言无样本。两档统一指到位 3 池名 hr-e2e(_make_torrents):
    # done(i%3!=0)种子全部触发 HR(dlsratio 0.7), 达标线 = 做种 84h((i%400)h >= 84h 达标) =>
    # 未达标成员的 hr-e2e chip 打 hr-pending / 已达标打 hr-done, 两态各成批(表尾 Set004 起 /
    # 表头 Set149 起)。名字随 hr 输出标签进 auto_managed_tag_rules 精确集(infra/utils_paths.py),
    # /api/tags?exclude_auto=1 把它滤出添加窗口候选 —— 不能指到池名 seed-3D/low-ratio, 那会把
    # add-options-recent-order 的标签候选过滤成空(2026-11-13 整跑实测双皮肤红)。
    # 只改**内存** FakeConfig(上方 _materialize_config 已落盘, /api/config 读磁盘树不受影响);
    # 注入只进列表行成员载荷的 tagClass 数据面(行 tag-chip 状态类, 计划 S3 spec 的断言面);
    # 抽屉徽章断言面存在(drawer-general-variants.spec.mjs:154 .dt01-hr-badge / :215
    # .dt02-hr-badge), 与本次注入绝缘的机理是详情载荷 hr_* 字段被 stubDetail route 补丁
    # (BASE_PATCH / HR_TRIGGERED_OK)覆写; 未打桩抽屉 hero 的 is-hr 小徽章
    # (01-general-hero-tall.js:177)随 hr_tag 出现, 全库无 spec 断言该处。
    site_conf.hr.add_tag = "hr-e2e"
    site_conf.hr.add_tag_for_satisfied = "hr-e2e"
    print("[harness] HR 状态标签已注入: add_tag=hr-e2e / add_tag_for_satisfied=hr-e2e(计划 26-11-12-1012 S3)")
    torrents = _make_torrents(args.torrents, site_conf)
    # HR 分类三态(计划 26-11-14-0001 S4): 改 HR 规则输出值 + pending 样本态 —— 快照字段
    # (state/downloaded)必须在 seed_store/apply_sync 之前就位, 见 _inject_hr_category docstring
    _inject_hr_category(torrents, site_conf)
    if args.hr_site:
        _inject_hr_site(torrents)
        print(f"[harness] HR 站点判定已注入: {args.torrents} 个种子轮转全分支")
    _inject_hr_history(mgr, tmp, args.hr_scene)
    if args.hr_scene != "off":
        print(f"[harness] HR 场景={args.hr_scene}: 站点状态 + 拉取历史表3.已注入(HHan/HDSky)")
    # 冷启动两跳模式(plan 26-11-18-0259 S2 e2e): store 不预灌 —— 启动首轮由主线程经真实
    # _sync_line 跑(空 store -> rounds_applied==0 -> apply_sync 落库后提前发布基础代),
    # 归组在 files 闸口挂起; 默认模式(预灌 + 直写组 + 启动即 rebuild)行为逐字不变。
    boot_first = args.boot_first == "on"
    boot_go: "threading.Event" = threading.Event()
    gate = _BootGate(mgr.client) if boot_first else None
    if boot_first:
        mgr.config.grouping.enabled = True  # 冷启动走真实归组管线(默认模式直写组绕过它)
        # e2e 桩数据对齐(plan 26-11-23-1339 S4): rec.tracker 是快照扩展字段(_EXTENSION_FIELDS),
        # 不在 REQUIRED_TORRENT_FIELDS —— FakeClient.sync_maindata 的字段表不带它, 启动首轮的
        # 站点名廉价解析推断(rec.tracker)拿不到 URL 会恒为 Unknown。按单测 _inject_trackers 同款
        # 做法在 apply_sync 后把种子 tracker URL 注入 store 记录, 给 e2e 提供「已配域名种子」
        # (tracker.hhanclub.net ∈ HHan), 让 sa-provisional 视觉断言真钉推断名而非空跑。
        # 只动桩(测试面), 不改产品代码/不动模式矩阵; 默认模式走 seed_store 直写对象不受影响。
        _real_apply_sync = mgr.store.apply_sync

        def _apply_sync_with_tracker(api):
            added, removed = _real_apply_sync(api)
            for tor in torrents:
                rec = mgr.store.by_hash.get(tor.hash)
                if rec is not None:
                    rec.tracker = tor.tracker
            return added, removed

        mgr.store.apply_sync = _apply_sync_with_tracker
        print("[harness] 冷启动两跳模式: store 空, 启动首轮等 /__harness__/boot_go 放行; 归组在 files 闸口挂起", flush=True)
    else:
        seed_store(mgr, torrents)
    for tor in torrents:  # 抽屉/详情端点按 hash 取, 与 store 保持一致
        mgr.client.torrents[tor.hash] = tor
    if boot_first:
        # 增量游标对齐由启动首轮本身完成(apply_sync 即首个全量轮); 站点健康两态注入跳过:
        # 首轮 full_round 会重匹配 tracker_conf=None 的记录, 把 no_site_conf 行改回 HHan
        print("[harness] 冷启动两跳模式: 跳过站点健康两态注入(首轮 full_round 重匹配会覆写 tracker_conf)", flush=True)
    else:
        # 对齐增量同步游标(issue 26-11-03-1135): seed_store 直写 by_hash 绕过了首轮同步, store.rid
        # 仍为 0 —— 首个 /__harness__/add_torrent|remove_torrent 探针拿 rid=0 会得到 full_update,
        # _refresh_torrents 随即 emit full_round, TrackerModule 按 client.torrents_trackers 重匹配所有
        # tracker_conf=None 的记录, 把 _inject_site_alerts 注入的 no_site_conf 行改回 HHan(站点告警
        # 用例便随“哪个 spec 先用了探针”而红)。生产首轮本就是全量轮, 这里补跑一次真实全量同步, 让
        # 后续探针都走增量路径。注入必须在这之后: 否则全量 delta 会覆盖注入的 tracker 字段。
        mgr.store.apply_sync(mgr.api)
        if args.site_alert == "on":
            _inject_site_alerts(torrents)
    # 抽屉 peers 页签的数据面(issue 26-10-07-2309): FakeClient.peers_map 默认恒空 => peers 页签
    # 在桩服务下永远渲染空态, e2e 与截图目检从未覆盖「有数据」渲染路径。按种子序号灌合成对端
    # (含 flags/速度/进度/客户端多样性, 见 _make_peers_response), 端点 /api/torrents/{h}/peers
    # 走 sync_torrent_peers 整包透传, 前端据此渲染。
    for i, tor in enumerate(torrents):
        mgr.client.peers_map[tor.hash] = _make_peers_response(i)
        # 抽屉 trackers 页签的数据面(P-02 升级, 2026-10-09): 逐行汇报倒计时改真 per-tracker 口径后,
        # 桩按 qB 5.2+ 形态灌多条含 next_announce 的 tracker(见 _make_trackers_response) —— 否则
        # 06 变体在桩下只走回退分支, 真口径渲染路径(e2e / 截图目检)从未被覆盖。
        mgr.client.trackers_map[tor.hash] = _make_trackers_response(i)
        # 抽屉内容页签的数据面(R2 计划 26-10-09-2219): 合并视图右列=内容页, 桩灌两文件
        # (一目录一文件、优先级一普通一跳过)让经典表走「有数据」渲染路径, e2e 可断言行内容
        if tor.hash not in mgr.client.files_map:
            mgr.client.files_map[tor.hash] = [
                _FileEntry(
                    name="Show/Season 01/Show - S01E01.mkv",
                    size=734003200,
                    progress=1.0,
                    priority=1,
                ),
                _FileEntry(
                    name="Show/Season 01/Show - S01E02.mkv",
                    size=712000000,
                    progress=0.42,
                    priority=0,
                ),
            ]

    # 添加种子窗口的分类/标签候选(2026-10-09): 与 peers/trackers 同病 —— 默认桩恒空 => 那两条
    # 下拉的「最近使用排序」渲染路径在 e2e 与截图里从未被覆盖过(see _inject_add_options)。
    _inject_add_options(mgr, torrents)

    if boot_first:
        pass  # 组面由真实归组管线在开闸后建出(组键 = 真机口径 (save_path, 文件列表))
    elif not args.no_groups:
        groups = {}
        for i in range(min(args.groups, len(torrents) // 2)):
            a, b = torrents[i * 2], torrents[i * 2 + 1]
            b.name = a.name  # 同组同名(真机: 同文件不同站)
            # 组键 = (规范化 save_path, 文件列表) —— **真机口径**(store 归组键)。旧的 (name, ()) 是假键:
            # /api/paths 与 /api/fs/dirs 的允许根都取 key[0](见 routes/fs.py), 拿名字当路径会把全库
            # 种子名灌成"保存位置"候选, open-path(group) 也会去开一个名字。改走 save_path 后三处同时
            # 归真; 组名显示取自成员 rec.name(views.py), 与组键无关 => 观感不变。
            groups[(a.save_path, ())] = [a.hash, b.hash]
        mgr.store.groups = groups
        # member_to_key 同步重建(增量协议保真, plan 26-10-07-0414 S4 冒烟): 真机上组键索引
        # 由 store 的归组路径维护, 桩直写 groups 绕过了它 —— 索引为空时 _drain_delta_locked
        # 推不出组行键(组桶恒空), 且"归组成员被判未归组"会触发 singles 防御检查整代转 full,
        # 分组视图的增量链路在冒烟里完全测不到。
        mgr.store.member_to_key = {h: k for k, hs in groups.items() for h in hs}
    # relocate 投影的数据面(issue 26-11-06-0330): job 快照在 rebuild_views 前挂上, 首轮视图即带标注
    _inject_relocate_jobs(mgr, torrents)
    if not boot_first:
        mgr.web.rebuild_views()
    _start_command_pump(mgr, args.cmd_result, args.state_revert_ms, args.cmd_wait_ms, args.skip_precheck)

    app = create_app(mgr)
    # 搜索自动更新 e2e 的控制面(plan 26-11-03-0120 P3; 仅回环测试桩, 不进生产)
    _install_search_refresh_probe(app, mgr, site_conf, groups_cap=args.groups)
    if boot_first:
        # 冷启动两跳观测控制面(plan 26-11-18-0259 S2 e2e; 仅回环测试桩, 不进生产)
        _install_boot_first_controls(app, mgr, boot_go, gate)
    # 流量步进 SSE 事件泵(plan 26-11-18-0037 阶段 3 e2e 面; 仅回环测试桩, 不进生产)
    _install_traffic_stream_probe(app, mgr)
    # 捕获契约(计划 26-11-03-0316 §03): Playwright `webServer.wait` 的正则从这里取实绑定口,
    # 必须形如 `[harness] http://127.0.0.1:<实端口>/...` 且 flush=True。
    print(
        f"[harness] http://127.0.0.1:{actual}/atlas/  /prism/  种子={args.torrents} 组={len(mgr.store.groups)} "
        f"命令回执={args.cmd_result} 跳检预检={args.skip_precheck} 跳检菜单={args.skip_check_menu} HR场景={args.hr_scene}",
        flush=True
    )

    import uvicorn

    uv_config = uvicorn.Config(app, host=args.host, port=actual, log_level="warning")
    try:
        if boot_first:
            # 冷启动两跳: uvicorn 先行(观测端必须能 touch + 放行), 主线程当"主循环"跑启动首轮 ——
            # 单一写线程假设不破: 视图/state 的写都在本线程, HTTP 侧只有 ensure_state 的
            # web 线程语义(与生产同一把 view_lock)。
            server = uvicorn.Server(uv_config)
            thread = threading.Thread(
                target=server.run, kwargs={"sockets": [sock]}, daemon=True, name="harness-uvicorn"
            )
            thread.start()
            while not server.started:
                time.sleep(0.05)
            print("[harness] 冷启动两跳: HTTP 已就绪, 等观测端 boot_go ...", flush=True)
            if not boot_go.wait(timeout=60.0):
                print("[harness] boot_go 超时(无观测端放行), 照常跑启动首轮", flush=True)
            mgr._sync_line(False)  # 启动首轮: 提前发布基础代 -> 归组挂闸 -> (boot_gate 开闸后)收尾发布补全代
            print("[harness] 冷启动启动首轮完成(基础代/补全代两跳均已落位)", flush=True)
            thread.join()  # 桩是长驻进程: 主线程在此等 uvicorn(收尾由 Playwright teardown 兜底)
        else:
            uvicorn.Server(uv_config).run(sockets=[sock])
    finally:
        sock.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
