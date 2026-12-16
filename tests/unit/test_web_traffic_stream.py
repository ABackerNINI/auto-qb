"""test_web_traffic_stream 测试计划: 流量步进 SSE 传输面(plan 26-11-18-0037 阶段 2, §03 (2))

## 测试计划(每个测试函数一条)
- test_traffic_stream_scope_validation: scope 缺参 422 / 未知形态与裸 hash 400 / 种子哈希
  非法 400 / 组标识畸形 400(同 /api/groups 通道)/ 三形态合法 scope 通过校验(_parse_scope 单点)
- test_traffic_stream_ticket_discipline: 票据无效/缺参 401(全局鉴权闸 _TICKET_STREAM_PATHS
  fail-fast 4xx); 有效票据在本路径被消费(取即删); /api/events 既有路径不受影响;
  换票池满额 503(共用 POST /api/events/ticket 同一池)
- test_traffic_stream_sse_lifecycle: hello 帧 -> 派发帧(event: traffic, {seq,scope,points})
  -> keepalive 心跳(间隔 < WEB_VIEW_TTL)-> 消费端关闭 finally 退订(有界等待, 同
  test_web_hr_endpoints 先例)
- test_traffic_stream_sse_generator_error_still_unsubscribes: 生成器异常死亡也走 finally 退订
- test_traffic_stream_multi_subscriber_isolation: 同 scope 两队列各得一份拷贝(帧对象互不同一),
  不同 scope 互不串(各取各的点)
- test_traffic_stream_seq_continuity: 连续多拍发布 seq 单调递增; 无真值点的 scope 不派帧
  不占号(静默 = 停流信号)
- test_traffic_stream_queue_full_drops: 队列满丢弃 + traffic_notify_dropped 计数可观测 +
  seq 断档(消费端据 D9 重拉兜底)
- test_traffic_stream_group_scope_merge: 组 scope Sigma 口径(_group_merge_points 单 tick 形态):
  已知向求和未知向按 0 计 / 该成员此 t 无点不设观测 / 全 None 真值点不设观测 / 全员无观测
  与组解散不派帧; F2 组修正帧绝对值语义(评审 r1#2)—— 修正点 = 驻留组值+份额合成该 t
  完整修正后组值, 无驻留基线弃发走 GET 对账
- test_publish_global_frame_per_tick: 主循环侧(注入时钟)handler 每 tick 恰 1 帧/scope,
  载荷形状 {seq, scope, points:[{t, dl, up}]}
- test_publish_idle_tick_zero_point: 空闲 tick -> 差分真值点 {t, 0, 0}(z 观测链推进)
- test_publish_disconnect_no_data_points: 断连分支不推数据点(帧数 0), seq 不虚增, 恢复后续上
- test_publish_no_subscriber_keeps_chain: 无订阅者零计算零派发, 观测链照常推进(中途订阅首帧真值)
- test_publish_z_run_close_matches_get_contract: z 游程收口帧与 GET 读侧样本分组装配逐位
  一致(k=1 清洁链)+ F2 修正帧守阵1(改写必重发): 收口帧 = 空闲槽位修正点(同 t 异值,
  升序)+ 收口点单帧多点, 逐点与 GET 真值列同 t 逐位一致; seq 连续(修正点不占额外号)
- test_publish_midnight_seal_close_matches_get: 常态路径守阵(评审 #1)—— 活跃 -> 空闲跨
  00:00 硬切(z 游程跨天封口重开, 摊配链锚跨段持续) -> 次日恢复 r 收口: 收口帧 = 两段
  空闲链全槽修正点 + 收口点, 逐点与 GET 读侧(跨天日块 + 活尾块合流装配)逐位一致,
  收口后链锚清除
- test_publish_marked_recovery_spread_matches_get: 评审 #5 —— 活跃 -> 空闲(z 游程开着) ->
  断连数拍(z 换型封口进 n —— 换型捕获路径) -> 恢复 totals 增长(非零 step): 恢复收口帧 =
  断连前空闲槽修正点 + 收口点(marked 摊配份额值级断言), 与 GET 读侧同链活尾装配逐位一致
- test_publish_z_chain_stepped_open: 链锚首槽台阶形态(空闲首拍 totals 已增长): 锚 = 首零
  样本槽(_ev_note_z_open else 支), z1 台阶点在派发面已真值不入修正集; 收口帧 = z2.. 槽
  修正点 + 收口摊配点与 GET 读侧逐位一致
- test_publish_z_chain_zero_item_close: 收口时链项覆盖 0 的退化面(一拍空闲闪断): 空项面
  摊配不触发收口全步, 与 GET 读侧三点逐位一致
- test_publish_correction_slot_tracking_faces: F2 槽位跟踪面 —— 空闲值点槽入链(含无订阅者
  阶段链连续性)/ 洞缝槽不入(None/None)/ 台阶槽不入(读侧重锚面)/ 锚槽与链首不入
- test_publish_correction_storm_single_frame_bounded: F2 守阵3 修正帧风暴面 —— 长空闲链
  (300 槽 > 跟踪上限 256)收口单帧多点载荷有界(256 修正点 + 收口点), seq 恰 +1; 溢出
  前缀覆盖守恒, 保留槽修正点与收口点仍与 GET 读侧逐位一致, 超界槽不重发
- test_ev_process_obs_aged_chain_fallback: 锚龄超回看界 -> 单段合成项回退, 修正帧不发射
  (份额无槽位身份 —— 回退 x 修正收集组合守阵, 评审 r1#4/r2#2; 纯函数)
- test_publish_abs_ledger_pre_subscribe_history: 轮4 blocker 守阵 —— 订阅前游程历史
  (派发值台账非活跃面照记, 评审轮4)+订阅后首收口: 修正点另一向分量取台账先波份额不被
  [0,0] 误合成擦回 0
- test_publish_polluted_run_no_spread_matches_get: r1#1 污染游程守阵 —— dl 活跃(up r 型
  等值槽入项)+双空闲+up 突发: 读侧 all(z)=False 不摊配, 事件侧同判零修正帧, 突发点与
  GET 逐位一致
- test_publish_two_wave_close_abs_ledger: 轮3#1 双波修正守阵 —— 空闲游程后两向台阶不同
  拍收口(z 型滞后台阶, n 段给开口): 后波修正点经派发值台账合成双向绝对真值("abs"),
  torrent 送达面无擦除(后波 dl 分量 == 先波); n 段写侧 dt 漂移面有界差由对账承载
- test_ev_process_obs_z_step_close_spread: r1#3 z 型步进收口面 —— 空闲游程中段 z 观测
  totals 增长同式收口(修正帧逐槽发射+收口点取余额)
- test_publish_correction_znz_close_matches_get: r2#7 换型回 z 组合守阵 —— 前置+后置
  空闲槽共同摊配, 修正点与 GET 装配列逐位一致(n 段覆盖不入项面)
- test_publish_marked_reset_recovery_null: 轮2 #1 —— 断连恢复 + totals 回落(重置):
  恢复点两向 None(broke = marked 置位守阵), 与 GET 读侧 fold 同判对账
- test_ev_process_obs_aged_triggered_no_fix: r2#4 组合守阵 —— 锚龄超界 + 长游程(摊配
  触发)修正帧仍不发射(无 t=0 伪点), 对照未超界游程逐槽项面修正帧照常发射(两路径可分)
- test_publish_stale_keys_pruned_when_torrent_gone: 轮2 #3 —— 种子移出采样面后观测
  游标/摊配链差集清除(churn 回收), 全局恒在
- test_publish_drift_slot_ts_matches_get: S4-4 守阵(S5 收编修复, plan 26-11-26-2333 §02
  S4-4)—— 时钟漂移场景(每拍 +0.25s, 值全 0.25 倍数二进制精确)下 r 观测事件点 t = 写侧
  槽位 ts(dt 链游标, 与 GET 装配槽位同源同值): global/torrent/组三面帧点 t 全部命中对应
  GET 列 t 集(前端对账按 t 归并零 dropped 的装配面前提, S2-4 两源 t 基准差根除面), 末帧
  t 逐位 == GET 列末槽位 ts; 组帧 t 随成员真值 t 同基准(组合并按成员界 pts[:-1]=修正点
  分类, 槽位基准下成员游标相位可异不再共用全局 tick ts 边界)
- test_publish_group_member_phase_offset_bound: S4-4 成员界面守阵(评审 r1-F3; r2-F6 按
  实证 dt 链行为改口径)—— 相位差成员(采样时钟 0.25s 步进; 生效间隔 = max(1.0, ·) =
  1.0s 结构下限; A 逐拍显式 dt 吸附(每拍漂移 -0.75 超容差), C 块首截断后 tick12 名义分支对齐(无 dt 行, 截断+标称推进恰合实测栅), tick13 起逐拍吸附)下按成员界分类与跨拍同槽 prev 合成
  两面: C 起采块首锚 int(2.75)=2.0 落 A tick8 已派发槽(prev 合成, 组值不回退, 叠加值 ==
  GET 并集值); A/C n 游程占槽造组尾 5.0 洞, B 起采块首锚 int(5.5)=5.0 落洞 -> 落后成员
  新点不被弃发(变异红已证: 分类界回退全局 max, B 首点被误判修正点且无驻留基线弃发);
  B 第二拍槽 = 块首锚 + 1.0 = 6.0(漂移 -0.25 恰在容差边界不含 -> 名义分支 dt_ms 缺省,
  游标超前实测), 值面与 GET 装配逐位对账; prev 合成面只声明 C 面; 吸附槽值面为已知有界
  偏差不在断言内
- test_traffic_group_tail_evicts_min_t_under_out_of_order_insert: S4-4 组尾值缓冲淘汰面
  (评审 r2-F7)—— 槽位基准+按成员界下乱序插入属常态, 淘汰按真最老 t(min(tail), 插入序
  无关): 双成员错相驱动(A 高栅 1000+k / B 低栅 500+k)cap 512 压力, 断言 min t 流先淘汰
  且 A 流最早槽保留(变异红已证: min 回退 next(iter) 插入序淘汰, 第二笔即删 1000 较新 t)
- test_traffic_group_frame_merged_emission_order: S4-4 发射列归并序守阵(评审 r4-F9)——
  相位落后成员(B 新点 t=11.0 小于领先成员 A 修正点 t=11.5)与修正点同帧: 断言帧内点 t
  严格升序 [11.0, 11.5, 12.0](修正在前仅限同刻), 修正点 = 驻留基线+份额合成完整组值,
  B 新观测不被逆序丢弃, 驻留面随归并发射同步(变异红已证: 回退两段拼接, 帧序
  [11.5, 11.0, 12.0] 逆序, 前端按乱序旧点丢弃 = 改写/新观测双双丢失)
- test_publish_prune_store_without_by_hash: store 替身缺 by_hash 判定面 -> 清除静默跳过
- test_traffic_stream_keepalive_ttl_invariant: 静态守阵(评审 #7)—— SSE_KEEPALIVE_S <
  WEB_VIEW_TTL 且两端点共用同一常量
- test_publish_layering_no_webui_import: 层级方向守阵 —— 采样模块五拆分件源码 import 面
  零 webui 引用(core 不得反向依赖表现层, 依赖倒置经 ctx.web 鸭型发布)
- test_publish_hub_absent_silent: hub 缺席(ctx.web None)静默关断, 零异常零派发
- test_publish_reset_point_zero: 计数器重置 -> 差分 None -> 点值 0(三层同判, 绝不产负增量)
- test_publish_long_gap_null_point: 断连跨停机洞(缝 > 60s)恢复 -> 两向 None(断链未知不造 0 值)
- test_publish_same_tick_zero_cov: 同刻病理面(S4-4 槽位基准契约适配: 时钟不推进 -> 写侧
  回拨钳制 dt_ms=1, 事件观测 t = 该槽位 ts)—— 事件帧与 GET 装配同槽位逐位同形(对账等价;
  旧「对跨 0 -> 0 线」形态随槽位基准化被 dt 钳制取代, 两源分歧同根除)
- test_publish_point_error_isolated: 单系列点计算异常不阻断其余系列, 留痕不上抛
- test_publish_hub_publish_error_swallowed: hub 派发异常不上抛(与 notify 同纪律)
- test_traffic_stream_put_error_counts_dropped: put 非 Full 异常同样计丢弃 + 丢弃帧占号不回收
- test_traffic_stream_malformed_series_isolated: 畸形系列(值非点列)按 scope 隔离(issue
  26-12-06-0302)—— 同批 global 单点 dict 触发 _abs_points AttributeError、group 成员 dict
  触发切片 TypeError, 两种都只毁该 scope: 每订阅队列各计一次丢弃 + 占号留断档痕迹 + 不上抛,
  迭代序在后的健康 scope 照常派帧

时钟/节拍纪律: 采样轮直调 handle_traffic_sample(不经队列/到期闸门), FakeClock 逐轮推进
恰一个生效间隔(清洁链 —— 事件口径与读侧逐位对账的前提); 整数对齐 epoch(块首 B.start
int 截断不引入 ts 漂移)。
"""
import queue as _queue
import time as _time

import anyio
import pytest

from auto_qb.config import QbTraffic
from auto_qb.core.traffic_group_assembly import assemble_group_points, assemble_group_points_from_blocks
from auto_qb.core.traffic_store import GLOBAL_KEY, V4Block, parse_v4_day_text, v4_day_file_path, v4_epoch_date_str, v4_live_tail_slots
from auto_qb.infra.utils_paths import group_key_fingerprint
from auto_qb.webui.server.traffic_qb import _group_merge_points

from clock import FakeClock
from helpers import FakeClient, active_torrent, capture_logs, make_manager, seed_store, server_state

SI = 2.0  # 生效采样间隔(秒): multiplier=1 x main_tick=2.0, 清洁链基准
_AUTH_HDR = "Auth" + "orization"  # 写侧凭据判据测试 idiom(traffic_sample_support 同款)

# ---------- 构造辅助 ----------


def _mgr(tmp_path, clock=None, qb_traffic=None):
    """流量步进事件源用采样环境(bare 装配 + 可注入假钟; 间隔 = 1 x main_tick)"""
    mgr = make_manager(str(tmp_path / "state.json"), bare=True, main_tick=SI, client=FakeClient(), clock=clock)
    mgr.config.data_dir = str(tmp_path)
    mgr.config.qb_traffic = qb_traffic if qb_traffic is not None else QbTraffic(
        enabled=True, sample_interval_multiplier=1
    )
    return mgr


def _run(mgr, dry_run: bool = False) -> None:
    """直调一轮采样(不经队列/到期闸门; 与 traffic_sample_support._run_sample 同款)"""
    mgr.host.get("qb_traffic").handle_traffic_sample(dry_run=dry_run)


def _auth_request(path="/api/traffic/qb/stream", query="", client=("127.0.0.1", 50000)):
    """require_token 直调用的 Request 构造(test_web_auth._auth_request 同款内联形)"""
    from starlette.requests import Request as StarletteRequest

    scope = {
        "type": "http",
        "asgi": {
            "version": "3.0"
        },
        "http_version": "1.1",
        "method": "GET",
        "scheme": "http",
        "path": path,
        "raw_path": path.encode(),
        "query_string": query.encode(),
        "root_path": "",
        "headers": [(b"host", b"127.0.0.1:8080")],
        "client": client,
        "server": ("127.0.0.1", 8080),
    }
    return StarletteRequest(scope)


def _stream_route(mgr):
    """直调生产路由端点(绕开 TestClient 的流式端点阻塞; test_web_hr_endpoints 同款)"""
    from auto_qb.webui.server.context import WebContext
    from auto_qb.webui.server.routes import traffic_stream as traffic_stream_mod

    return next(
        r for r in traffic_stream_mod.build_router(WebContext(mgr)).routes if r.path == "/api/traffic/qb/stream"
    )


# ---------- 端点电池 ----------


def test_traffic_stream_scope_validation(web_env):
    """scope 缺参 422 / 未知形态与裸 hash 400 / 哈希非法 400 / 组标识畸形 400 / 三形态合法"""
    from auto_qb.webui.server.routes.traffic_stream import _parse_scope

    mgr, client = web_env
    auth = {_AUTH_HDR: f"Bearer {mgr.web.token}"}
    # 缺参 -> 422(FastAPI 必填查询参数), 未知形态/裸 hash -> 400
    assert client.get("/api/traffic/qb/stream", headers=auth).status_code == 422
    for bad in ("", "foo:bar", "HASH123", "torrent:", "group:"):
        assert client.get(f"/api/traffic/qb/stream?scope={bad}", headers=auth).status_code == 400
    # 种子哈希非法(路径不安全字符) -> 400, 与 GET /api/traffic/qb/torrent/{hash} 同判
    assert client.get("/api/traffic/qb/stream?scope=torrent:..%2Fx", headers=auth).status_code == 400
    # 组标识畸形 -> 400(同 /api/groups/{key} 通道)
    assert client.get("/api/traffic/qb/stream?scope=group:not-b64!!", headers=auth).status_code == 400
    # 三形态合法 scope 过校验单点(不触 hub); torrent 合法哈希放行
    assert _parse_scope(mgr, "global") == ("global", None)
    assert _parse_scope(mgr, "torrent:HASH123")[0] == "torrent:HASH123"
    gk = next(iter(mgr.store.groups))
    short = group_key_fingerprint(gk)
    assert _parse_scope(mgr, "group:" + short) == ("group:" + short, gk)


def test_traffic_stream_ticket_discipline(web_env):
    """票据无效/缺参 401(fail-fast 4xx); 有效票据本路径消费即删; /api/events 不受影响;
    换票池满额 503(共用同一签发池)"""
    from auto_qb.webui.server.auth import make_require_token
    from auto_qb.webui.runtime import EVENT_TICKET_MAX

    mgr, client = web_env
    auth = {_AUTH_HDR: f"Bearer {mgr.web.token}"}
    # 无票据(缺参)与无效票据 -> 401
    assert client.get("/api/traffic/qb/stream?scope=global").status_code == 401
    assert client.get("/api/traffic/qb/stream?scope=global&ticket=bogus").status_code == 401
    # 有效票据在本路径被全局闸消费(取即删)—— require_token 直调
    require_token = make_require_token(mgr)
    ticket = mgr.web.issue_event_ticket()
    assert require_token(_auth_request(query=f"ticket={ticket}"), "") is None
    assert mgr.web.consume_event_ticket(ticket) is False, "闸必须已消费该票据"
    # /api/events 既有票据路径行为不变(放行 + 消费); 集合外路径不消费
    t2 = mgr.web.issue_event_ticket()
    assert require_token(_auth_request(path="/api/events", query=f"ticket={t2}"), "") is None
    assert mgr.web.consume_event_ticket(t2) is False
    t3 = mgr.web.issue_event_ticket()
    with pytest.raises(Exception):
        require_token(_auth_request(path="/api/state", query=f"ticket={t3}"), "")
    assert mgr.web.consume_event_ticket(t3) is True, "集合外路径不得误消费票据"
    # 满额 503(同一签发池, 前端据此退 GET 轮询兜底 E7)
    for _ in range(EVENT_TICKET_MAX):
        mgr.web.issue_event_ticket()
    assert client.post("/api/events/ticket", headers=auth).status_code == 503


def test_traffic_stream_sse_lifecycle(web_env, monkeypatch):
    """hello 帧 -> 派发帧 -> keepalive 心跳 -> 消费端关闭 finally 退订(有界等待)"""
    import gc

    from auto_qb.webui.server.routes import traffic_stream as traffic_stream_mod

    mgr, _client = web_env
    monkeypatch.setattr(traffic_stream_mod, "SSE_KEEPALIVE_S", 0.05)
    touches = []
    monkeypatch.setattr(mgr.web, "touch", lambda: touches.append(1))
    resp = _stream_route(mgr).endpoint(scope="global")
    assert resp.media_type == "text/event-stream"
    assert resp.headers["cache-control"] == "no-cache"
    assert resp.headers["x-accel-buffering"] == "no"  # 反代不缓冲, SSE 才能逐帧到

    async def _drive():
        frames = resp.body_iterator
        assert await frames.__anext__() == 'event: hello\ndata: {"ok": true, "scope": "global"}\n\n'
        assert touches == []  # hello 帧不触发 touch(还没进事件循环)
        hit = mgr.web.publish_traffic_batch({"global": [{"t": 100.0, "dl": 5, "up": 6}]})
        assert hit == 1
        assert await frames.__anext__(
        ) == ('event: traffic\ndata: {"seq": 1, "scope": "global", "points": [{"t": 100.0, "dl": 5, "up": 6}]}\n\n')
        assert len(touches) == 1  # 事件帧先 touch 再发
        t0 = _time.monotonic()
        assert await frames.__anext__() == ": keepalive\n\n"  # 队列空 -> 心跳注释帧
        assert _time.monotonic() - t0 >= 0.05 - 0.02  # 挂钟下界留余量(kb.pit show timing-tolerance)
        assert len(touches) == 2
        # 心跳后循环继续(continue): 再派发一条, 事件帧照常送达
        mgr.web.publish_traffic_batch({"global": [{"t": 101.0, "dl": 1, "up": 2}]})
        assert await frames.__anext__(
        ) == ('event: traffic\ndata: {"seq": 2, "scope": "global", "points": [{"t": 101.0, "dl": 1, "up": 2}]}\n\n')
        assert len(touches) == 3
        await frames.aclose()  # 客户端断开: 消费端关闭

    anyio.run(_drive)
    # 终结退订是跨线程终态(生成器由 anyio 工作线程持有)—— 有界等待判据, 缘由与实测数字
    # 见 test_web_hr_endpoints.test_api_events_sse_stream_lifecycle 同族注释
    del resp
    gc.collect()
    deadline = _time.monotonic() + 5.0
    while mgr.web.traffic_stream_subscriber_count() and _time.monotonic() < deadline:
        _time.sleep(0.005)  # 让出 GIL, 工作线程才能跑完它那几个 del
    if mgr.web.traffic_stream_subscriber_count():
        gc.collect()
    assert mgr.web.traffic_stream_subscriber_count() == 0, "断流后必须退订, 防句柄堆叠"


def test_traffic_stream_sse_generator_error_still_unsubscribes(web_env, monkeypatch):
    """生成器中途异常死亡(touch 异常)也必须走 finally 退订 —— fail-safe 语义"""
    import anyio as _anyio

    mgr, _client = web_env
    resp = _stream_route(mgr).endpoint(scope="global")

    async def _drive():
        frames = resp.body_iterator
        assert (await frames.__anext__()).startswith("event: hello")
        monkeypatch.setattr(mgr.web, "touch", lambda: (_ for _ in ()).throw(RuntimeError("touch boom")))
        mgr.web.publish_traffic_batch({"global": [{"t": 1.0, "dl": 0, "up": 0}]})
        with pytest.raises(RuntimeError, match="touch boom"):
            await frames.__anext__()

    _anyio.run(_drive)
    assert mgr.web.traffic_stream_subscriber_count() == 0, "生成器异常死亡也要退订, 防句柄堆叠"


def test_traffic_stream_multi_subscriber_isolation(web_env):
    """同 scope 两队列各得一份拷贝(帧对象互不同一), 不同 scope 互不串"""
    mgr, _client = web_env
    q1 = mgr.web.subscribe_traffic_stream("global")
    q2 = mgr.web.subscribe_traffic_stream("global")
    qt = mgr.web.subscribe_traffic_stream("torrent:HASH123")
    assert mgr.web.traffic_stream_subscriber_count() == 3
    mgr.web.publish_traffic_batch({"global": [{"t": 1.0, "dl": 5, "up": 6}]})
    f1, f2 = q1.get_nowait(), q2.get_nowait()
    assert f1["points"] == f2["points"] == [{"t": 1.0, "dl": 5, "up": 6}]
    assert f1 == f2 and f1 is not f2, "同 scope 两队列各得一份拷贝(隔离面)"
    assert f1["seq"] == f2["seq"] == 1  # 同 scope 同帧号(同一派发)
    with pytest.raises(_queue.Empty):
        qt.get_nowait(), "torrent scope 本 tick 无观测 -> 不派帧(互不串)"
    # 不同 scope 各取各的点
    mgr.web.publish_traffic_batch(
        {
            "global": [{
                "t": 2.0,
                "dl": 7,
                "up": 8
            }],
            "torrent:HASH123": [{
                "t": 2.0,
                "dl": 9,
                "up": 1
            }],
        }
    )
    assert qt.get_nowait()["points"] == [{"t": 2.0, "dl": 9, "up": 1}]
    assert q1.get_nowait()["points"] == [{"t": 2.0, "dl": 7, "up": 8}]
    assert q2.get_nowait()["seq"] == 2  # 同 scope 第二帧照常送达
    # 退订成对: 单队列退订后另一队列照常, 空 scope 表项清理; 未知队列/未知 scope 退订零操作
    mgr.web.unsubscribe_traffic_stream("global", q1)
    mgr.web.unsubscribe_traffic_stream("global", object())  # 非本 scope 队列: 零操作
    mgr.web.unsubscribe_traffic_stream("nope", object())  # 未知 scope: 零操作
    mgr.web.publish_traffic_batch({"global": [{"t": 3.0, "dl": 0, "up": 0}]})
    assert q2.get_nowait()["seq"] == 3
    mgr.web.unsubscribe_traffic_stream("torrent:HASH123", qt)
    mgr.web.unsubscribe_traffic_stream("global", q2)
    assert mgr.web.traffic_stream_active() is False
    assert mgr.web.traffic_stream_subscriber_count() == 0
    assert mgr.web.publish_traffic_batch({"global": [{"t": 4.0, "dl": 0, "up": 0}]}) == 0, "零订阅者零派发零占号"


def test_traffic_stream_seq_continuity(web_env):
    """连续多拍发布 seq 单调; 无真值点的 scope 不派帧不占号(seq 不虚增)"""
    mgr, _client = web_env
    q = mgr.web.subscribe_traffic_stream("global")
    qg = mgr.web.subscribe_traffic_stream("group:GX")
    for _ in range(3):
        mgr.web.publish_traffic_batch({"global": [{"t": 1.0, "dl": 5, "up": 6}]})
    seqs = [q.get_nowait()["seq"] for _ in range(3)]
    assert seqs == [1, 2, 3], "seq 每 scope 单调递增"
    with pytest.raises(_queue.Empty):
        qg.get_nowait(), "组 scope 本 tick 无观测(无 batch 键命中)-> 不派帧不占号"
    # 恢复派发: seq 从上一帧续上(静默期无空洞)
    mgr.web.publish_traffic_batch({"global": [{"t": 2.0, "dl": 0, "up": 0}]})
    assert q.get_nowait()["seq"] == 4


def test_traffic_stream_queue_full_drops(web_env):
    """队列满丢弃 + traffic_notify_dropped 计数可观测 + seq 断档(D9 重拉兜底锚)"""
    from auto_qb.webui.runtime import EVENT_QUEUE_MAX

    mgr, _client = web_env
    q = mgr.web.subscribe_traffic_stream("global")
    for i in range(EVENT_QUEUE_MAX):
        assert mgr.web.publish_traffic_batch({"global": [{"t": float(i), "dl": 0, "up": 0}]}) == 1
    assert q.qsize() == EVENT_QUEUE_MAX
    hit = mgr.web.publish_traffic_batch({"global": [{"t": 999.0, "dl": 0, "up": 0}]})
    assert hit == 0 and mgr.web.traffic_notify_dropped == 1, "队列满丢弃计数可观测(notify_dropped 同款)"
    assert q.get_nowait()["seq"] == 1
    q.get_nowait()
    assert list(q.queue)[-1]["seq"] == EVENT_QUEUE_MAX, "丢弃帧之前的帧号连续"
    mgr.web.publish_traffic_batch({"global": [{"t": 1000.0, "dl": 0, "up": 0}]})
    assert list(q.queue)[-1]["seq"] == EVENT_QUEUE_MAX + 2, "丢弃帧占号不回收 -> 消费端见 seq 断档(D9 兜底)"


def test_traffic_stream_group_scope_merge(web_env):
    """组 scope Sigma 口径(_group_merge_points 单 tick 形态): 已知向求和未知向按 0 计 /
    成员无点不设观测 / 全 None 真值点不设观测 / 全员无观测与组解散不派帧"""
    mgr, _client = web_env
    gk = ("剧名", ("a.mkv", ))
    scope = "group:" + group_key_fingerprint(gk)
    mgr.store.groups[gk] = ["A", "B", "C"]
    q = mgr.web.subscribe_traffic_stream(scope, gk)
    # 已知向求和, 未知向按 0 计(有成员观测); 无点成员 C 不设观测
    mgr.web.publish_traffic_batch(
        {
            "torrent:A": [{
                "t": 100.0,
                "dl": 10,
                "up": None
            }],
            "torrent:B": [{
                "t": 100.0,
                "dl": 5,
                "up": 7
            }],
        }
    )
    assert q.get_nowait()["points"] == [{"t": 100.0, "dl": 15, "up": 7}]
    # 全 None 真值点(断链未知)不设观测 -> 全员无观测不派帧
    mgr.web.publish_traffic_batch({"torrent:A": [{"t": 101.0, "dl": None, "up": None}]})
    with pytest.raises(_queue.Empty):
        q.get_nowait(), "全员无观测不派帧"
    # 有观测成员(其余全 None)照常派帧
    mgr.web.publish_traffic_batch(
        {
            "torrent:A": [{
                "t": 102.0,
                "dl": 3,
                "up": 3
            }],
            "torrent:B": [{
                "t": 102.0,
                "dl": None,
                "up": None
            }],
        }
    )
    assert q.get_nowait()["points"] == [{"t": 102.0, "dl": 3, "up": 3}]
    # 单向未知: 全成员该向皆未知 -> 该向 None(断链未知不画 0 值孤点, _group_merge_points 同判)
    mgr.web.publish_traffic_batch(
        {
            "torrent:A": [{
                "t": 102.5,
                "dl": None,
                "up": 5
            }],
            "torrent:B": [{
                "t": 102.5,
                "dl": None,
                "up": 7
            }],
        }
    )
    assert q.get_nowait()["points"] == [{"t": 102.5, "dl": None, "up": 12}]
    # 组解散(成员集清空)不派帧
    mgr.store.groups.pop(gk)
    mgr.web.publish_traffic_batch({"torrent:A": [{"t": 103.0, "dl": 4, "up": 4}]})
    with pytest.raises(_queue.Empty):
        q.get_nowait(), "组解散不派帧"
    # 退订(评审 #6): 活跃门关 + 组键/seq 死键清理(#4, seq = 每连接游标)
    mgr.web.unsubscribe_traffic_stream(scope, q)
    assert mgr.web.traffic_stream_active() is False
    assert scope not in mgr.web._traffic_group_keys and scope not in mgr.web._traffic_seq
    # 重订阅同 scope -> 组键重缓存生效, seq 从 1 重新起(每连接游标语义)
    mgr.store.groups[gk] = ["A"]
    q2 = mgr.web.subscribe_traffic_stream(scope, gk)
    mgr.web.publish_traffic_batch({"torrent:A": [{"t": 104.0, "dl": 6, "up": 6}]})
    frame = q2.get_nowait()
    assert frame["seq"] == 1 and frame["points"] == [{"t": 104.0, "dl": 6, "up": 6}], ("重订阅组键重缓存生效, seq 每连接游标从 1 起")
    # F2 组修正帧绝对值语义(评审 r1#2): 前端中段改写是绝对值替换, 组帧修正点必须携带
    # 该 t 完整修正后组值 —— 无驻留基线(订阅晚于派发/已淘汰)的修正点弃发走 GET 对账
    mgr.store.groups[gk] = ["A", "B"]
    mgr.web.publish_traffic_batch(
        {
            "torrent:A": [{
                "t": 200.0,
                "dl": 10,
                "up": None
            }, {
                "t": 204.0,
                "dl": 3,
                "up": 4
            }],
            "torrent:B": [{
                "t": 202.0,
                "dl": 5,
                "up": 5
            }, {
                "t": 204.0,
                "dl": None,
                "up": 6
            }],
        }
    )
    frame = q2.get_nowait()
    assert frame["points"] == [
        {
            "t": 204.0,
            "dl": 3,
            "up": 10
        },  # 新点 Sigma(A dl 3 / A up 4 + B up 6); t=200/202 修正点无驻留基线弃发
    ], "组修正帧: 无驻留基线的修正点弃发(宁可少发不可发错), 新点照常 Sigma"
    # 合成面: 基础 tick 组帧驻留 -> 修正 tick 的份额叠加驻留组值 = 完整修正后组值
    mgr.web.publish_traffic_batch(
        {
            "torrent:A": [{
                "t": 300.0,
                "dl": 0,
                "up": 0
            }],  # A 空闲 z 槽(未来修正目标)
            "torrent:B": [{
                "t": 300.0,
                "dl": 4,
                "up": 6
            }],
        }
    )
    assert q2.get_nowait()["points"] == [{"t": 300.0, "dl": 4, "up": 6}], "基础帧驻留组值(A 的 0 计入)"
    mgr.web.publish_traffic_batch(
        {
            "torrent:A": [{
                "t": 300.0,
                "dl": 7,
                "up": 3
            }, {
                "t": 302.0,
                "dl": 2,
                "up": 1
            }],
            "torrent:B": [{
                "t": 302.0,
                "dl": 3,
                "up": 2
            }],
        }
    )
    frame = q2.get_nowait()
    assert frame["points"] == [
        {
            "t": 300.0,
            "dl": 11,
            "up": 9
        },  # 驻留(4,6) + A 份额(7,3) = 修正后完整组值(绝对值)
        {
            "t": 302.0,
            "dl": 5,
            "up": 3
        },  # 新点 Sigma
    ], "组修正帧: 驻留组值+份额合成该 t 完整组值(绝对值语义), 升序单帧多点"
    # 组 Σ 消费 dl/up(本波增量), "abs"(双向绝对真值, torrent/global 组装面)不参与组面:
    mgr.web.publish_traffic_batch(
        {
            "torrent:A": [{
                "t": 300.0,
                "dl": 0,
                "up": 4,
                "abs": [7, 3]
            }, {
                "t": 304.0,
                "dl": 1,
                "up": 1
            }],
        }
    )
    frame = q2.get_nowait()
    assert frame["points"] == [
        {
            "t": 300.0,
            "dl": 11,
            "up": 13
        },  # 驻留(11,9) + 本波增量(0,4) —— abs 不入组面
        {
            "t": 304.0,
            "dl": 1,
            "up": 1
        },
    ], "组面消费本波增量(dl/up), abs 面仅 torrent/global 直取消费"


# ---------- 发布路径主循环侧电池(注入时钟) ----------


def _drive_rounds(mgr, clk, rounds):
    """逐轮推进恰一个生效间隔并采样(清洁链); rounds = [(server_state, [torrents 形变])...]"""
    for st in rounds:
        clk.advance(SI)
        mgr.store.server_state = st
        _run(mgr)


def test_publish_global_frame_per_tick(tmp_path):
    """handler 每 tick 恰 1 帧/scope; 载荷形状 {seq, scope, points:[{t, dl, up}]}"""
    clk = FakeClock()  # 整数对齐 epoch(块首 int 截断不引入 ts 漂移)
    mgr = _mgr(tmp_path, clock=clk)
    q = mgr.web.subscribe_traffic_stream("global")
    v0 = 10_000_000
    mgr.store.server_state = server_state(dl_info_speed=5000, up_info_speed=2000, alltime_dl=v0, alltime_ul=v0)
    _run(mgr)  # 首轮(此刻不推进 —— 事件首点 t = 当前时钟)
    _drive_rounds(
        mgr, clk, [
            server_state(dl_info_speed=5000, up_info_speed=2000, alltime_dl=v0 + 9000, alltime_ul=v0),
        ]
    )
    frames = [q.get_nowait() for _ in range(2)]
    assert [f["seq"] for f in frames] == [1, 2]
    assert all(f["scope"] == "global" for f in frames)
    p0, p1 = frames[0]["points"], frames[1]["points"]
    assert len(p0) == 1 and set(p0[0]) == {"t", "dl", "up"}
    assert p0[0] == {"t": 1_700_000_000.0, "dl": 0, "up": 0}  # 链首: fold c=0 非 broke -> 0
    assert p1[0] == {"t": 1_700_000_002.0, "dl": 4500, "up": 0}  # inc 9000B / 2.0s = 4500 B/s


def test_publish_idle_tick_zero_point(tmp_path):
    """空闲 tick -> 差分真值点 {t, 0, 0}(z 观测链推进, 每 tick 恰 1 帧)"""
    clk = FakeClock()
    mgr = _mgr(tmp_path, clock=clk)
    q = mgr.web.subscribe_traffic_stream("global")
    mgr.store.server_state = server_state()  # 活跃一轮立基线
    _run(mgr)
    idle = server_state(dl_info_speed=0, up_info_speed=0, alltime_dl=10_000_000, alltime_ul=20_000_000)
    _drive_rounds(mgr, clk, [idle, idle, idle])
    frames = [q.get_nowait() for _ in range(4)]
    assert [f["points"][0]["dl"] for f in frames] == [0, 0, 0, 0], "z 观测 = 差分真值 0(与 GET 槽值同)"
    assert all(f["points"][0]["dl"] == 0 and f["points"][0]["up"] == 0 for f in frames)


def test_publish_disconnect_no_data_points(tmp_path):
    """断连分支不推数据点(帧数 0), seq 不虚增, 恢复后 seq 续上"""
    clk = FakeClock()
    mgr = _mgr(tmp_path, clock=clk)
    q = mgr.web.subscribe_traffic_stream("global")
    mgr.store.server_state = server_state()
    _run(mgr)  # 首轮
    mgr.client = None  # 断连(重连退避期同款)
    _drive_rounds(mgr, clk, [server_state()] * 3)
    assert q.qsize() == 1, "断连分支无新样本 -> 不推数据点(仅首轮 1 帧)"
    assert mgr.web._traffic_seq["global"] == 1, "seq 不虚增(静默 = 停流信号, 前端 >3si 徽标)"
    # 恢复: seq 续上(无空洞), 恢复样本为观测(短缝 3 x SI < 停机洞阈值 -> 摊配形态非 None)
    mgr.client = FakeClient()
    _drive_rounds(mgr, clk, [server_state()])
    assert q.qsize() == 2
    assert [f["seq"] for f in (q.get_nowait(), q.get_nowait())] == [1, 2], "恢复后 seq 续上"


def test_publish_no_subscriber_keeps_chain(tmp_path):
    """无订阅者零计算零派发, 观测链照常推进; 中途订阅首帧即真值(链连续性)"""
    clk = FakeClock()
    mgr = _mgr(tmp_path, clock=clk)
    mod = mgr.host.get("qb_traffic")
    assert mgr.web.traffic_stream_active() is False
    mgr.store.server_state = server_state()
    _run(mgr)
    _drive_rounds(mgr, clk, [server_state(alltime_dl=10_009_000)])
    assert mod._ev_prev_obs[GLOBAL_KEY][1] == 10_009_000, "无人订阅观测链照常推进"
    assert mod._ev_prev_obs[GLOBAL_KEY][0] == 1_700_000_002.0
    # 中途订阅: 首帧即真值(基于已推进的链; up 无增量 = 0)
    q = mgr.web.subscribe_traffic_stream("global")
    _drive_rounds(mgr, clk, [server_state(alltime_dl=10_018_000)])
    frame = q.get_nowait()
    assert frame["seq"] == 1 and frame["points"] == [{"t": 1_700_000_004.0, "dl": 4500, "up": 0}]


def test_publish_z_run_close_matches_get_contract(tmp_path):
    """z 游程收口帧与 GET 读侧样本分组装配逐位一致(k=1 清洁链)+ F2 修正帧守阵1(改写必
    重发): 收口帧 = 空闲槽位修正点(同 t 异值, 升序)+ 收口点单帧多点, 逐点与 GET 装配
    真值列同 t 逐位一致(收口双向上台阶 —— dl/up 两向份额面全覆盖, 评审 r2#3)—— 摊配
    追溯改写经事件流重发, 不允许「只在 GET 里变」"""
    clk = FakeClock()
    mgr = _mgr(tmp_path, clock=clk)
    q = mgr.web.subscribe_traffic_stream("global")
    v0 = 10_000_000
    u0 = 20_000_000
    mgr.store.server_state = server_state(dl_info_speed=5000, up_info_speed=2000, alltime_dl=v0, alltime_ul=u0)
    _run(mgr)  # r1(t0): 活跃立基线, 事件链首 0
    idle = server_state(dl_info_speed=0, up_info_speed=0, alltime_dl=v0, alltime_ul=u0)
    _drive_rounds(mgr, clk, [idle] * 40)  # 40 拍空闲 -> z 游程 40 样本(链内无缝, dt 链零漂移)
    v1 = v0 + 150_000
    u1 = u0 + 60_000  # 收口双向上台阶(评审 r2#3: up 份额面同覆盖 —— 方向参数/双向修正守阵)
    _drive_rounds(mgr, clk, [server_state(dl_info_speed=3000, up_info_speed=1000, alltime_dl=v1, alltime_ul=u1)])  # 收口
    frames = [q.get_nowait() for _ in range(42)]
    assert [f["seq"] for f in frames] == list(range(1, 43)), "每 tick 恰 1 帧, seq 连续(修正点不占额外号)"
    # 空闲期事件点 = 派发时刻的真值 0 单点帧(改写尚未发生 —— 摊配在收口才判定份额)
    assert all(f["points"] == [{"t": 1_700_000_000.0 + i * SI, "dl": 0, "up": 0}] for i, f in enumerate(frames[:-1]))
    # 收口帧 = 40 修正点(空闲槽位)+ 收口点: 单帧多点, 升序, 收口点居末
    close_pts = frames[-1]["points"]
    assert len(close_pts) == 41, "收口帧 = 40 修正点 + 收口点(单帧多点)"
    t0 = 1_700_000_000.0
    assert [p["t"] for p in close_pts] == [t0 + i * SI for i in range(1, 42)], "修正点升序(槽位 ts)+ 收口点居末"
    # 读侧同链装配: 活尾快照(整块未落盘)复原槽流 -> 样本分组点列(k=1: 42 样本 < 500)
    tail = mgr.host.get("qb_traffic").live_tail[GLOBAL_KEY]
    slots = v4_live_tail_slots(tail)
    res = assemble_group_points(slots, t0, t0 + 43 * SI, SI)
    assert res.stride == 1
    get_by_t = {p["t"]: dict(p) for p in res.points}
    # 修正帧逐点与 GET 真值列同 t 逐位一致(守阵1: 值与 GET 真值一致); 收口点 = 摊配
    # 份额(非全步尖刺), 每个被改写槽位都拿到修正点(改写必重发)
    assert all(get_by_t[p["t"]] == p for p in close_pts), "修正帧逐点 == GET 真值列(同 t 同 dl/up)"
    assert close_pts[-1]["dl"] * 42 <= 150_000 and close_pts[-1]["up"] * 42 <= 60_000, (
        "收口点双向取摊配份额(非全步尖刺 —— 空闲字节按覆盖摊回; up 向经方向参数入份额)"
    )
    assert any(p["dl"] > 0 for p in close_pts[:-1]) and any(p["up"] > 0 for p in close_pts[:-1]
                                                           ), ("空闲槽位修正点双向非零(追溯改写已重发, 修前全 0; up 份额不入 dl 桶 —— r2#1 守阵)")


def test_publish_layering_no_webui_import():
    """层级方向守阵: 采样模块五拆分件 import 面零 webui 引用(core 不得反向依赖表现层)"""
    import ast
    from pathlib import Path

    root = Path(__file__).resolve().parents[2] / "src" / "auto_qb" / "core" / "modules"
    for fname in (
        "traffic_sample_mod.py",
        "traffic_sample_blocks.py",
        "traffic_sample_common.py",
        "traffic_sample_agg.py",
        "traffic_sample_events.py",
    ):
        tree = ast.parse((root / fname).read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                mods = [a.name for a in node.names]
            elif isinstance(node, ast.ImportFrom):
                mods = [node.module or ""]
            else:
                continue
            for m in mods:
                assert "webui" not in m, f"{fname}: 采样模块不得 import webui 面(现 {m!r})"


def test_publish_hub_absent_silent(tmp_path):
    """hub 缺席(ctx.web None)静默关断, 零异常零派发; hub 无方法替身同判(保守默认)"""
    clk = FakeClock()
    mgr = _mgr(tmp_path, clock=clk)
    mod = mgr.host.get("qb_traffic")
    mgr.ctx.web = None
    mod._publish_traffic_events()  # 无捕获防御面: 空跑直接返回
    _run(mgr)  # 零异常
    _drive_rounds(mgr, clk, [server_state(alltime_dl=10_009_000)])
    assert mod._ev_prev_obs[GLOBAL_KEY][1] == 10_009_000, "链照常推进(订阅者中途加入首帧即真值)"
    # 替身缺方法 -> 同静默
    mgr.ctx.web = object()
    _drive_rounds(mgr, clk, [server_state(alltime_dl=10_018_000)])
    assert mod._ev_prev_obs[GLOBAL_KEY][1] == 10_018_000


def test_publish_reset_point_zero(tmp_path):
    """计数器重置(cur < prev 观测) -> 差分记 None -> 点值 0(fold 立点 c=0 非 broke 同判)"""
    clk = FakeClock()
    mgr = _mgr(tmp_path, clock=clk)
    q = mgr.web.subscribe_traffic_stream("global")
    mgr.store.server_state = server_state(alltime_dl=10_000_000, alltime_ul=20_000_000)
    _run(mgr)
    _drive_rounds(
        mgr, clk, [server_state(dl_info_speed=0, up_info_speed=0, alltime_dl=9_000_000, alltime_ul=20_000_000)]
    )
    frames = [q.get_nowait() for _ in range(2)]
    assert frames[1]["points"] == [{"t": 1_700_000_002.0, "dl": 0, "up": 0}], "重置点增量 None -> 0(绝不产负增量, 三层同判)"


def test_publish_long_gap_null_point(tmp_path):
    """断连跨停机洞(缝 > 60s)恢复 -> 恢复样本两向 None(fold 立点 + broke -> 断链未知)"""
    clk = FakeClock()
    mgr = _mgr(tmp_path, clock=clk)
    q = mgr.web.subscribe_traffic_stream("global")
    mgr.store.server_state = server_state()
    _run(mgr)
    mgr.client = None
    clk.advance(70.0)  # 断连 70s(> 停机洞阈值)后恢复 —— n 观测不推进链, 缝 = 70s
    mgr.client = FakeClient()
    mgr.store.server_state = server_state()
    _run(mgr)
    frames = [q.get_nowait() for _ in range(2)]
    assert frames[0]["points"] == [{"t": 1_700_000_000.0, "dl": 0, "up": 0}]  # 断连前链首帧
    assert frames[1]["points"] == [{"t": 1_700_000_070.0, "dl": None, "up": None}], "跨停机洞恢复样本 = 断链未知, 不造 0 值孤点"


def test_publish_same_tick_zero_cov(tmp_path):
    """同刻病理面(S4-4 槽位基准契约适配: 时钟不推进 -> 写侧回拨钳制 dt_ms=1, 事件观测
    t = 该槽位 ts, 对跨 = 槽距 1ms 而非旧实测口径的 0): 事件帧与 GET 装配同槽位逐位同形
    (值面 = 槽距覆盖下的差分速率, 两源同值由对账等价钉住 —— 旧「对跨 0 -> 覆盖 0 不归因
    0 线」形态随事件 t 槽位基准化被写侧 dt 钳制取代, 旧帧 {t0, 0, 0} 与 GET {t0+0.001,
    9e6} 两源分歧同根除)"""
    clk = FakeClock()
    mgr = _mgr(tmp_path, clock=clk)
    q = mgr.web.subscribe_traffic_stream("global")
    mgr.store.server_state = server_state(alltime_dl=10_000_000, alltime_ul=20_000_000)
    _run(mgr)
    mgr.store.server_state = server_state(alltime_dl=10_009_000, alltime_ul=20_000_000)
    _run(mgr)  # 时钟不推进: 写侧回拨钳制 dt_ms=1(槽位 t0+0.001)
    frames = [q.get_nowait() for _ in range(2)]
    tail = mgr.host.get("qb_traffic").live_tail[GLOBAL_KEY]
    res = assemble_group_points(v4_live_tail_slots(tail), 1_700_000_000.0, 1_700_000_001.0, SI)
    get_by_t = {p["t"]: dict(p) for p in res.points}
    assert frames[1]["points"] == [get_by_t[1_700_000_000.001]], \
        "同刻病理面: 事件帧 == GET 装配同槽位(对账等价, 槽距覆盖面两源同值)"


def test_publish_point_error_isolated(tmp_path, monkeypatch):
    """单系列点计算异常不阻断其余系列(batch 仍含健康系列), 异常不上抛(事件面非数据面)"""
    clk = FakeClock()
    mgr = _mgr(tmp_path, clock=clk)
    seed_store(mgr, [active_torrent(hash="H1")])
    q = mgr.web.subscribe_traffic_stream("global")
    qt = mgr.web.subscribe_traffic_stream("torrent:H1")
    mgr.store.server_state = server_state()
    _run(mgr)  # 链首(两系列各一帧)
    import auto_qb.core.modules.traffic_sample_events as ev_mod

    origin = ev_mod._ev_process_obs

    def boom(chain, kind, ts, dl_total, up_total, pre, si, closed, corrections=None):
        if dl_total == 10_009_000:
            raise RuntimeError("point boom")  # 只炸全局第二轮(链上点), H1 系列照常
        return origin(chain, kind, ts, dl_total, up_total, pre, si, closed, corrections)

    monkeypatch.setattr(ev_mod, "_ev_process_obs", boom)
    with capture_logs("auto_qb.core.modules.traffic_sample_mod") as cap:
        mgr.store.server_state = server_state(alltime_dl=10_009_000)
        clk.advance(SI)
        _run(mgr)  # 全局点计算异常 / H1 已有链 -> 正常出点
    assert q.qsize() == 1, "全局只余链首帧, 第二轮缺帧(点计算异常)"
    q.get_nowait()
    frames_t = [qt.get_nowait(), qt.get_nowait()]
    assert frames_t[1]["seq"] == 2, "健康系列照常出帧"
    assert frames_t[1]["points"] == [{"t": 1_700_000_002.0, "dl": 0, "up": 0}], "健康系列点为同 totals 差分真值 0"
    assert any("步进点计算失败" in m for m in cap.messages), "异常留痕不上抛"


def test_publish_hub_publish_error_swallowed(tmp_path):
    """hub 派发异常不上抛(丢失退化 GET 轮询, 与 notify 同纪律)"""
    class _BoomHub:
        def traffic_stream_active(self):
            return True

        def publish_traffic_batch(self, batch):
            raise RuntimeError("hub boom")

    clk = FakeClock()
    mgr = _mgr(tmp_path, clock=clk)
    mgr.ctx.web = _BoomHub()
    mgr.store.server_state = server_state()
    with capture_logs("auto_qb.core.modules.traffic_sample_mod") as cap:
        _run(mgr)  # 零异常上抛
    assert any("派发失败" in m for m in cap.messages), "派发异常留痕"


class _BadQueue:
    """put_nowait 恒抛非 Full 异常的订阅者替身(丢弃兜底面的红验载体)"""
    @staticmethod
    def put_nowait(_item):
        raise RuntimeError("put boom")


def test_traffic_stream_put_error_counts_dropped(web_env):
    """put_nowait 非 Full 异常同样计丢弃(与 notify 同款兜底面); 丢弃帧占号不回收"""
    mgr, _client = web_env
    mgr.web.subscribe_traffic_stream("global")
    mgr.web._traffic_subs["global"] = [_BadQueue()]
    before = mgr.web.traffic_notify_dropped
    assert mgr.web.publish_traffic_batch({"global": [{"t": 1.0, "dl": 0, "up": 0}]}) == 0
    assert mgr.web.traffic_notify_dropped == before + 1
    mgr.web._traffic_subs["global"] = [_queue.Queue(maxsize=10)]
    mgr.web.publish_traffic_batch({"global": [{"t": 2.0, "dl": 0, "up": 0}]})
    assert mgr.web._traffic_seq["global"] == 2, "丢弃帧已占号 -> 下一帧 seq=2(断档可判定)"


def test_traffic_stream_malformed_series_isolated(web_env):
    """畸形系列(值非点列)按 scope 隔离(issue 26-12-06-0302): 算点列异常只毁该 scope,
    计丢弃 + 占号留断档痕迹, 不上抛, 迭代序在后的健康 scope 照常派帧"""
    mgr, _client = web_env
    # 订阅序: 畸形系列在前、健康系列在后 —— 旧代码在畸形处抛出, 后者这一 tick 无帧
    q_bad = mgr.web.subscribe_traffic_stream("global")
    q_bad2 = mgr.web.subscribe_traffic_stream("global")  # 同 scope 第二订阅者: 丢弃按队列计
    q_ok = mgr.web.subscribe_traffic_stream("torrent:AAA")
    before = mgr.web.traffic_notify_dropped
    # 单点 dict(非点列)喂进 _abs_points: 迭代出字符串键, p.get("abs") 抛 AttributeError
    malformed = {"t": 1.0, "dl": 5, "up": 6}
    hit = mgr.web.publish_traffic_batch({"global": malformed, "torrent:AAA": [{"t": 1.0, "dl": 1, "up": 2}]})
    assert hit == 1, "健康 scope 照常送达 1 队列(异常未中断扇出循环)"
    assert q_bad.qsize() == 0 and q_bad2.qsize() == 0, "畸形 scope 两个订阅队列都不派帧"
    frame = q_ok.get_nowait()
    assert frame["seq"] == 1 and frame["points"] == [{"t": 1.0, "dl": 1, "up": 2}]
    assert mgr.web.traffic_notify_dropped == before + 2, "畸形 scope 每订阅队列各计一次丢弃(与队列满同口径)"
    assert mgr.web._traffic_seq["global"] == 1, "畸形 scope 只占一个号(断档痕迹按 scope, 不按队列)"

    # group 成员畸形: 成员值是 dict -> _traffic_scope_points 的 pts[:-1] 抛 TypeError
    gk = ("grp", ("a.mkv", ))
    gscope = "group:" + group_key_fingerprint(gk)
    mgr.store.groups[gk] = ["BBB"]
    q_group = mgr.web.subscribe_traffic_stream(gscope, gk)
    q_ok2 = mgr.web.subscribe_traffic_stream("torrent:CCC")
    before2 = mgr.web.traffic_notify_dropped
    hit2 = mgr.web.publish_traffic_batch(
        {
            "torrent:BBB": {
                "t": 2.0,
                "dl": 3,
                "up": 3
            },  # 畸形成员(dict)
            "torrent:CCC": [{
                "t": 2.0,
                "dl": 4,
                "up": 4
            }],
        }
    )
    assert hit2 == 1, "group 成员畸形不阻断其后 torrent scope"
    assert q_group.qsize() == 0, "畸形 group scope 不派帧"
    assert q_ok2.get_nowait()["points"] == [{"t": 2.0, "dl": 4, "up": 4}]
    assert mgr.web.traffic_notify_dropped == before2 + 1, "group 畸形成员计丢弃"
    assert mgr.web._traffic_seq[gscope] == 1, "group 畸形 scope 占号"


def test_publish_midnight_seal_close_matches_get(tmp_path):
    """常态路径守阵(评审 #1): 活跃 -> 空闲跨 00:00 硬切(z 游程跨天封口重开) -> 次日恢复
    r 收口 —— 收口点与 GET 读侧装配逐位一致(跨天日块(已落盘) + 活尾块合流装配; 事件摊配
    链锚跨封口段持续, span/cov 与读侧 fold 整段空闲链同分母)"""
    from datetime import date, datetime, time as dtime

    clk = FakeClock()
    mgr = _mgr(tmp_path, clock=clk)
    mod = mgr.host.get("qb_traffic")
    q = mgr.web.subscribe_traffic_stream("global")
    v0 = 10_000_000
    t0 = float(int(datetime.combine(date.today(), dtime(23, 58, 0)).timestamp()))  # 整数秒(块首零漂移)
    clk.freeze(t0)
    mgr.store.server_state = server_state(dl_info_speed=5000, up_info_speed=2000, alltime_dl=v0, alltime_ul=20_000_000)
    _run(mgr)  # r @23:58:00(事件链首)
    idle = server_state(dl_info_speed=0, up_info_speed=0, alltime_dl=v0, alltime_ul=20_000_000)
    # 60 拍空闲(120s > 60s 摊配触发阈): z @23:58:02..23:59:58(段1, 59 样本) -> z @00:00:00
    # (00:00 硬切: 封段1落盘 + 段2开, 1 样本)
    for _ in range(60):
        clk.advance(SI)
        mgr.store.server_state = idle
        _run(mgr)
    _ch = mod._ev_z_chain[GLOBAL_KEY]
    assert _ch.dl.anchor_ts == t0 and len(
        _ch.dl.items
    ) == 60 and _ch.dl.all_z, ("链锚跨 00:00 封口段持续(= 前观测槽 ts), 两段空闲槽全在项面(all_z 未被 r 型槽污染)")
    v1 = v0 + 150_000
    clk.advance(SI)
    mgr.store.server_state = server_state(dl_info_speed=3000, up_info_speed=1000, alltime_dl=v1)
    _run(mgr)  # r 收口 @00:00:02(t0+122 = 23:58:00+120+SI; 段2: 1 样本)
    frames = [q.get_nowait() for _ in range(62)]
    assert [f["seq"] for f in frames] == list(range(1, 63)), "seq 连续(修正点随帧不占额外号)"
    assert all(
        f["points"] == [{
            "t": t0 + i * SI,
            "dl": 0,
            "up": 0
        }] for i, f in enumerate(frames[:-1])
    ), "空闲期事件点 = 派发时刻真值 0(含 00:00 硬切次段首槽)"
    _ch = mod._ev_z_chain[GLOBAL_KEY]
    assert _ch.dl.value == v1 and _ch.dl.anchor_ts == t0 + 122 and not _ch.dl.items, (
        "收口后游程重立(收口点为新锚, 项面清空)—— 链常驻不清除, 重立即下一游程代)"
    )
    close_pts = frames[-1]["points"]
    assert len(close_pts) == 61, "收口帧 = 60 修正点(跨封口段两段空闲链全槽)+ 收口点(单帧多点)"
    # 读侧同链装配: 跨天日块(00:00 硬切已落盘) + 活尾块(段2 z + 收口 r, 未落盘)
    day1 = parse_v4_day_text(
        open(v4_day_file_path(mgr.config.data_dir, GLOBAL_KEY, v4_epoch_date_str(t0)), encoding="utf-8").read()
    )
    tail = mod.live_tail[GLOBAL_KEY]
    tail_block = V4Block(int(tail.start_epoch), tail.interval_s, None, None, tail.records)
    res = assemble_group_points_from_blocks(day1.blocks + (tail_block, ), t0, t0 + 123.0, SI)
    assert res.stride == 1
    get_by_t = {p["t"]: dict(p) for p in res.points}
    # 修正帧逐点与 GET 读侧逐位一致(链首/空闲槽修正/跨 00:00 封口链收口三点全对齐)
    assert all(get_by_t[p["t"]] == p for p in close_pts), "修正点与收口点均与 GET 读侧逐位一致"
    assert get_by_t[t0] == frames[0]["points"][0], "链首逐位一致"
    # 值级: 收口份额 = 摊配份额(整段空闲链分母), 非全步尖刺(150000B/2s)
    assert 0 < close_pts[-1]["dl"] < 150_000 // 2


def test_publish_marked_recovery_spread_matches_get(tmp_path):
    """评审 #5: 活跃 -> 空闲(z 游程开着) -> 断连数拍(z 换型封口进 n —— 换型捕获路径) ->
    恢复 totals 继续增长(非零 step) —— 恢复点摊配值与 GET 读侧逐位一致(marked + 链项面)"""
    clk = FakeClock()
    mgr = _mgr(tmp_path, clock=clk)
    mod = mgr.host.get("qb_traffic")
    q = mgr.web.subscribe_traffic_stream("global")
    v0 = 10_000_000
    mgr.store.server_state = server_state(alltime_dl=v0, alltime_ul=20_000_000)
    _run(mgr)  # r @t0
    idle = server_state(dl_info_speed=0, up_info_speed=0, alltime_dl=v0, alltime_ul=20_000_000)
    for _ in range(3):  # z @t0+2/4/6(游程开着)
        clk.advance(SI)
        mgr.store.server_state = idle
        _run(mgr)
    mgr.client = None  # 断连: z 游程换型封口进 n(两条 n 拍, 无帧)
    for _ in range(2):
        clk.advance(SI)
        mgr.store.server_state = server_state()
        _run(mgr)
    assert q.qsize() == 4, "断连期不推数据点"
    mgr.client = FakeClient()
    v1 = v0 + 12_000
    clk.advance(SI)
    mgr.store.server_state = server_state(alltime_dl=v1, alltime_ul=20_000_000)
    _run(mgr)  # 恢复 r @t0+12(totals 增长 -> 非零 step, marked 摊配面)
    frames = [q.get_nowait() for _ in range(5)]
    assert [len(f["points"]) for f in frames] == [1, 1, 1, 1, 4], "恢复收口帧 = 3 空闲槽修正点 + 收口点(单帧多点)"
    close_pts = frames[-1]["points"]
    assert close_pts[-1] == {
        "t": 1_700_000_012.0,
        "dl": 1000,
        "up": 0
    }, ("恢复点 = marked 摊配份额(12000B x 收口覆盖/整段对跨 = 2000B/2s), 非全步尖刺")
    assert [p["t"] for p in close_pts[:-1]] == [1_700_000_002.0, 1_700_000_004.0, 1_700_000_006.0], \
        "断连前空闲槽修正点升序(同 t 异值重发 —— F2 守阵1)"
    # 读侧同链活尾装配(z + n + r 同块): 真值点列与事件一致(n 缺口为显式空值点, 事件流不推)
    slots = v4_live_tail_slots(mod.live_tail[GLOBAL_KEY])
    res = assemble_group_points(slots, 1_700_000_000.0, 1_700_000_013.0, SI)
    truth = [dict(p) for p in res.points if not (p["dl"] is None and p["up"] is None)]
    truth_by_t = {p["t"]: p for p in truth}
    assert all(truth_by_t[p["t"]] == p for p in close_pts), "marked 摊配修正点与收口点均与 GET 读侧逐位一致"


def test_publish_correction_znz_close_matches_get(tmp_path):
    """F2 换型回 z 组合守阵(评审 r2#7): 活跃 -> 前置空闲(3 槽) -> 断连数拍(n 换型封口)
    -> 恢复空闲(后置 2 槽入项) -> r 收口: 前置+后置空闲槽共同摊配, 收口帧修正点与
    assemble_group_points 装配列同 t 逐位一致(n 段覆盖不入项面 —— 读侧 run 跨 n 持续同判);
    marked 随恢复空闲槽消费复位(收口面非 marked 摊配 —— span>cov 触发)"""
    clk = FakeClock()
    mgr = _mgr(tmp_path, clock=clk)
    mod = mgr.host.get("qb_traffic")
    q = mgr.web.subscribe_traffic_stream("global")
    v0 = 10_000_000
    mgr.store.server_state = server_state(alltime_dl=v0, alltime_ul=20_000_000)
    _run(mgr)  # r @t0
    idle = server_state(dl_info_speed=0, up_info_speed=0, alltime_dl=v0, alltime_ul=20_000_000)
    for _ in range(3):  # 前置空闲 z @t0+2/4/6
        clk.advance(SI)
        mgr.store.server_state = idle
        _run(mgr)
    mgr.client = None  # 断连: z 换型封口进 n(两条 n 拍, 无帧)
    for _ in range(2):
        clk.advance(SI)
        mgr.store.server_state = server_state()
        _run(mgr)
    mgr.client = FakeClient()
    for _ in range(2):  # 恢复空闲 z @t0+12/14(后置空闲槽入项)
        clk.advance(SI)
        mgr.store.server_state = idle
        _run(mgr)
    ch = mod._ev_z_chain[GLOBAL_KEY]
    assert [ts for ts, _cov in ch.dl.items] == [
        1_700_000_002.0, 1_700_000_004.0, 1_700_000_006.0, 1_700_000_012.0, 1_700_000_014.0
    ], "前置+后置空闲槽同游程入项(链跨 n 段持续, 读侧折叠 run 跨 n 同判)"
    assert not ch.marked, "marked 随恢复空闲槽消费复位(读侧 marked 复位同判)"
    v1 = v0 + 12_000
    clk.advance(SI)
    mgr.store.server_state = server_state(alltime_dl=v1, alltime_ul=20_000_000)
    _run(mgr)  # r 收口 @t0+16
    frames = [q.get_nowait() for _ in range(7)]
    close_pts = frames[-1]["points"]
    assert len(close_pts) == 6, "收口帧 = 5 修正点(前置 3 + 后置 2)+ 收口点(单帧多点)"
    assert [p["t"] for p in close_pts[:-1]] == [
        1_700_000_002.0, 1_700_000_004.0, 1_700_000_006.0, 1_700_000_012.0, 1_700_000_014.0
    ], "修正点升序(前置 + 后置空闲槽同集)"
    slots = v4_live_tail_slots(mod.live_tail[GLOBAL_KEY])
    res = assemble_group_points(slots, 1_700_000_000.0, 1_700_000_017.0, SI)
    truth_by_t = {p["t"]: dict(p) for p in res.points if not (p["dl"] is None and p["up"] is None)}
    assert all(truth_by_t[p["t"]] == p for p in close_pts), "跨 n 段收口的修正点与收口点均与 GET 读侧逐位一致"
    assert truth_by_t[1_700_000_012.0] == close_pts[3], "后置空闲槽修正点非零且与读侧同值(n 段覆盖不入项面)"


def test_publish_polluted_run_no_spread_matches_get(tmp_path):
    """F2 污染游程守阵(评审 r1#1): dl 活跃(up 等值 r 槽入项) -> 双空闲(z 槽续入项) ->
    up 突发收口 —— 读侧 all(z)=False 不摊配(突发全记突发槽), 事件侧镜像同判: 不发修正
    帧、收口点全步, 与 GET 装配逐位一致(修前事件侧按纯 z 项面摊配并重发反向修正点)"""
    clk = FakeClock()
    mgr = _mgr(tmp_path, clock=clk)
    q = mgr.web.subscribe_traffic_stream("global")
    v0 = 10_000_000
    u0 = 20_000_000
    mgr.store.server_state = server_state(alltime_dl=v0, alltime_ul=u0)
    _run(mgr)  # r1 @t0
    t = 1_700_000_000.0
    # dl 活跃期 10 拍: dl 每拍 +6000(up 等值 —— up 游程入 r 型项, all_z 破坏)
    for i in range(10):
        clk.advance(SI)
        mgr.store.server_state = server_state(
            dl_info_speed=3000, up_info_speed=0, alltime_dl=v0 + 6000 * (i + 1), alltime_ul=u0
        )
        _run(mgr)
    # 双空闲 40 拍(> 60s 摊配触发阈 —— 若无污染旗, up 收口会按 z 项面摊配)
    for _ in range(40):
        clk.advance(SI)
        mgr.store.server_state = server_state(dl_info_speed=0, up_info_speed=0, alltime_dl=v0 + 60_000, alltime_ul=u0)
        _run(mgr)
    # up 突发收口: 单帧单点(无修正帧), 全步值
    u1 = u0 + 50_000
    clk.advance(SI)
    mgr.store.server_state = server_state(dl_info_speed=0, up_info_speed=25000, alltime_dl=v0 + 60_000, alltime_ul=u1)
    _run(mgr)
    frames = [q.get_nowait() for _ in range(52)]
    assert all(len(f["points"]) == 1 for f in frames), "污染游程全程零修正帧(读侧 all(z)=False 不摊配同判)"
    burst = frames[-1]["points"][0]
    assert burst == {"t": t + 51 * SI, "dl": 0, "up": 25_000}, "up 突发全步记突发槽(50,000B/2s), 不摊回空闲槽"
    tail = mgr.host.get("qb_traffic").live_tail[GLOBAL_KEY]
    slots = v4_live_tail_slots(tail)
    res = assemble_group_points(slots, t, t + 52 * SI, SI)
    get_by_t = {p["t"]: dict(p) for p in res.points}
    assert get_by_t[burst["t"]] == burst, "突发点与 GET 装配逐位一致(修前事件侧摊配反向面根除)"


def test_publish_two_wave_close_abs_ledger(tmp_path):
    """F2 双波修正守阵(评审轮3#1): 空闲游程(>=60s)后两向 totals 台阶不同拍收口(z 型
    滞后台阶: dl 先收口, up 后收口)—— 后波修正点经派发值台账合成双向绝对真值("abs"),
    torrent scope 送达面点分量 == GET 该槽真值(修前后波直发本波分量 {dl:0, up:Y} 会把
    先波已改写的 dl 擦回 0)。两向台阶都走 z 型开口面(零速率+totals 增长, r 型台阶会经
    等值槽污染另一向游程 —— 读侧 all(z) 同判), n 段(速率>0+totals 字段缺失)给开口。"""
    clk = FakeClock()
    mgr = _mgr(tmp_path, clock=clk)
    q = mgr.web.subscribe_traffic_stream("torrent:H1")
    v0, u0 = 10_000_000, 20_000_000
    seed_store(mgr, [active_torrent(hash="H1", dlspeed=512, upspeed=256, downloaded=v0, uploaded=u0)])
    mgr.store.server_state = server_state()
    _run(mgr)  # r1 @t0(活跃立基线, 链首)
    idle = active_torrent(hash="H1", dlspeed=0, upspeed=0, downloaded=v0, uploaded=u0)
    seed_store(mgr, [idle])
    _drive_rounds(mgr, clk, [idle] * 40)  # 40 拍空闲 -> z 游程 40 样本(双向项面)
    # n 拍: 速率>0 + totals 字段缺失 -> 读数无效 -> n 游程(封 z 游程, 无观测无帧无污染)
    nseed = active_torrent(hash="H1", dlspeed=3000, upspeed=0, downloaded=v0, uploaded=u0)
    nseed.downloaded = None  # totals 字段缺失(构造面不接受 None, 构造后置 None)
    seed_store(mgr, [nseed])
    clk.advance(SI)
    mgr.store.server_state = server_state()
    _run(mgr)
    seed_store(mgr, [idle])  # 静默拍: 字段恢复(速率 0)-> 被动推进封 n 游程, z 开游程缺 totals -> 无观测无帧
    clk.advance(SI)
    mgr.store.server_state = server_state()
    _run(mgr)
    v1 = v0 + 150_000
    zstep = active_torrent(hash="H1", dlspeed=0, upspeed=0, downloaded=v1, uploaded=u0)
    seed_store(mgr, [zstep])
    clk.advance(SI)
    mgr.store.server_state = server_state()
    _run(mgr)  # z 型台阶 @t0+86: dl 收口(波1: 40 空闲槽份额修正)
    for _ in range(2):  # 空闲 2 拍(up 游程续项, 全 z 不污染)
        clk.advance(SI)
        mgr.store.server_state = server_state()
        _run(mgr)
    nseed2 = active_torrent(hash="H1", dlspeed=3000, upspeed=0, downloaded=v0, uploaded=u0)
    nseed2.downloaded = None  # 同上
    seed_store(mgr, [nseed2])
    clk.advance(SI)
    mgr.store.server_state = server_state()
    _run(mgr)  # 第二次 n 拍(封 z 游程, 给 up 台阶开口)
    seed_store(mgr, [zstep])  # 静默拍: 字段恢复 -> 封 n 游程(同上)
    clk.advance(SI)
    mgr.store.server_state = server_state()
    _run(mgr)  # 静默拍
    u1 = u0 + 50_000
    upstep = active_torrent(hash="H1", dlspeed=0, upspeed=0, downloaded=v1, uploaded=u1)
    seed_store(mgr, [upstep])
    clk.advance(SI)
    mgr.store.server_state = server_state()
    _run(mgr)  # z 型台阶 @t0+96: up 收口(波2)
    frames = [q.get_nowait() for _ in range(45)]
    shapes = [len(f["points"]) for f in frames]
    assert shapes == [1] + [1] * 40 + [41] + [1] * 2 + [44], f"帧形态: {shapes}"
    t0 = 1_700_000_000.0
    wave1 = frames[41]["points"]
    assert all(p["dl"] > 0 and p["up"] == 0 for p in wave1[:-1]), "波1 = dl 份额修正点(up 未收口 = 0)"
    wave2 = frames[44]["points"]
    assert all(p["up"] > 0 for p in wave2[:-1]), "波2 up 修正份额非零(本波分量 up=Y 经台账合成进送达面)"
    # 硬线(评审轮3#1): 后波送达点的 dl 分量 == 先波份额(无擦除 —— 修前后波直发本波
    # 分量 {dl:0, up:Y}, 前端绝对值改写把先波 dl 擦回 0)。n 段封口面的写侧 dt 链漂移
    #(事件实测 ts vs 读侧槽位游标, 「已知有界偏差」首条)使本场景事件份额与 GET 装配
    # 有 ≤si 量级有界差 —— 逐位对账由清洁链电池面(旗舰/污染/znz)承担, 本面钉无擦除。
    assert all(wave2[i]["dl"] == wave1[i]["dl"] for i in range(40)), ("后波送达点的 dl 分量 == 先波份额(无擦除 —— 修前为 0)")
    assert all(p["up"] > 0 for p in wave2[:-1]), "后波 up 分量非零(两向真值俱全)"


def test_publish_abs_ledger_pre_subscribe_history(tmp_path):
    """轮4 blocker 守阵: 订阅前游程历史(派发值台账非活跃面照记, 评审轮4)—— 订阅后首
    收口波的修正点另一向分量取台账(先波 up 份额), 不被 [0,0] 误合成擦回 0(修前: 台账
    只在活跃面入账, 订阅沿前槽位缺位 -> abs 携 [本波 dl 份额, 0], k=1 列改写擦掉 GET
    另一向真值)。先波 up 台阶走 z 型开口(n 段给开口, marked 面强制触发)"""
    clk = FakeClock()
    mgr = _mgr(tmp_path, clock=clk)
    v0, u0 = 10_000_000, 20_000_000
    seed_store(mgr, [active_torrent(hash="H1", dlspeed=512, upspeed=256, downloaded=v0, uploaded=u0)])
    mgr.store.server_state = server_state()
    _run(mgr)  # r1 @t0(无订阅者 —— 派发值台账照记, 评审轮4)
    idle = active_torrent(hash="H1", dlspeed=0, upspeed=0, downloaded=v0, uploaded=u0)
    seed_store(mgr, [idle])
    _drive_rounds(mgr, clk, [idle] * 40)  # 40 拍空闲(无订阅者: 游程入项 + 台账照记)
    nseed = active_torrent(hash="H1", dlspeed=3000, upspeed=0, downloaded=v0, uploaded=u0)
    nseed.downloaded = None  # totals 字段缺失 -> n 游程(封 z 游程, 给台阶开口)
    seed_store(mgr, [nseed])
    clk.advance(SI)
    mgr.store.server_state = server_state()
    _run(mgr)
    seed_store(mgr, [idle])  # 静默拍: 字段恢复 -> 封 n 游程
    clk.advance(SI)
    mgr.store.server_state = server_state()
    _run(mgr)
    u1 = u0 + 12_000
    upstep = active_torrent(hash="H1", dlspeed=0, upspeed=0, downloaded=v0, uploaded=u1)
    seed_store(mgr, [upstep])
    clk.advance(SI)
    mgr.store.server_state = server_state()
    _run(mgr)  # 先波: up z 型台阶(marked 面强制触发)—— 份额入台账, 非活跃面不发修正
    for _ in range(2):  # 空闲 2 拍(dl 游程续项)
        clk.advance(SI)
        mgr.store.server_state = server_state()
        _run(mgr)
    q = mgr.web.subscribe_traffic_stream("torrent:H1")  # 订阅沿: 台账已含先波 up 份额
    v1 = v0 + 150_000
    dlstep = active_torrent(hash="H1", dlspeed=3000, upspeed=0, downloaded=v1, uploaded=u1)
    seed_store(mgr, [dlstep])
    clk.advance(SI)
    mgr.store.server_state = server_state()
    _run(mgr)  # dl 恢复首收口(r 型台阶, span > 60s 触发): 修正点 up 分量取台账
    frame = q.get_nowait()
    fixes = frame["points"][:-1]
    assert fixes, "订阅后首收口修正点确实发射"
    assert sum(1
               for p in fixes if p["up"] > 0) >= 40, ("空闲槽修正点 up 分量取台账先波份额(非零; 先波收口槽取其派发余额同非零)"
                                                      "—— 修前缺位 [0,0] 合成擦回 0")
    assert all(p["dl"] > 0 for p in fixes), "本波 dl 份额照常"


def test_traffic_stream_keepalive_ttl_invariant():
    """静态守阵(评审 #7): SSE 心跳间隔必须 < WEB_VIEW_TTL —— 间隔 >= TTL 会自锁(主循环
    判不活跃停组装视图, 推送自己也没内容); /api/events 与本端点共用同一常量。"""
    from auto_qb.webui.runtime_common import SSE_KEEPALIVE_S, WEB_VIEW_TTL
    from auto_qb.webui.server.routes import events as events_mod
    from auto_qb.webui.server.routes import traffic_stream as traffic_stream_mod

    assert SSE_KEEPALIVE_S < WEB_VIEW_TTL, "心跳间隔必须 < 活跃窗口(自锁防线)"
    assert events_mod.SSE_KEEPALIVE_S == traffic_stream_mod.SSE_KEEPALIVE_S == SSE_KEEPALIVE_S, (
        "两端点共用同一心跳常量(改一处即两处漂移)"
    )


def test_publish_z_chain_stepped_open(tmp_path):
    """链锚首槽台阶形态(空闲首拍 totals 已增长 —— 活跃尾带字节收尾): 链锚 = 首零样本槽
    (_ev_note_z_open else 支), z1 台阶点与收口摊配点均与 GET 读侧逐位一致"""
    clk = FakeClock()
    mgr = _mgr(tmp_path, clock=clk)
    mod = mgr.host.get("qb_traffic")
    q = mgr.web.subscribe_traffic_stream("global")
    v0 = 10_000_000
    mgr.store.server_state = server_state(alltime_dl=v0, alltime_ul=20_000_000)
    _run(mgr)  # r @t0(V0)
    # z1 @t0+2 totals 已增长(+500): fold z1 step 归账(锚 = z1 槽), 非等值接续形态
    clk.advance(SI)
    mgr.store.server_state = server_state(dl_info_speed=0, up_info_speed=0, alltime_dl=v0 + 500, alltime_ul=20_000_000)
    _run(mgr)
    idle = server_state(dl_info_speed=0, up_info_speed=0, alltime_dl=v0 + 500, alltime_ul=20_000_000)
    for _ in range(35):  # 空闲至链 span > 60s 摊配触发阈
        clk.advance(SI)
        mgr.store.server_state = idle
        _run(mgr)
    v1 = v0 + 500 + 90_000
    clk.advance(SI)
    mgr.store.server_state = server_state(dl_info_speed=3000, up_info_speed=1000, alltime_dl=v1)
    _run(mgr)  # r 收口 @t0+74
    frames = [q.get_nowait() for _ in range(38)]
    assert frames[1]["points"] == [{"t": 1_700_000_002.0, "dl": 250, "up": 0}], "z1 台阶点(500B/2s)与读侧同值"
    close_pts = frames[-1]["points"]
    assert len(close_pts) == 36, "收口帧 = 35 修正点(z2..z36)+ 收口点(单帧多点)"
    assert all(p["t"] != 1_700_000_002.0 for p in close_pts), "锚槽(z1 台阶点)不在修正集 —— 派发面已真值, 无同 t 改写"
    _ch = mod._ev_z_chain[GLOBAL_KEY]
    assert _ch.dl.value == v1 and not _ch.dl.items, "收口后游程重立(收口点为新锚, 项面清空)"
    slots = v4_live_tail_slots(mod.live_tail[GLOBAL_KEY])
    res = assemble_group_points(slots, 1_700_000_000.0, 1_700_000_075.0, SI)
    truth_by_t = {p["t"]: dict(p) for p in res.points if not (p["dl"] is None and p["up"] is None)}
    assert all(truth_by_t[p["t"]] == p for p in close_pts), "修正点与收口摊配点均与 GET 读侧逐位一致"
    assert 0 < close_pts[-1]["dl"] < 90_000 // 2, "收口取摊配份额(整段空闲链分母)"


def test_publish_z_chain_zero_item_close(tmp_path):
    """收口时链项覆盖为 0 的退化面(z1 台阶即封段, 收口紧随 —— 一拍空闲闪断): 链锚 = z1 槽,
    链项覆盖 0 -> 空项面摊配不触发 -> 收口点全步 —— 与 GET 读侧逐位一致(链首/z1/收口三点)"""
    clk = FakeClock()
    mgr = _mgr(tmp_path, clock=clk)
    mod = mgr.host.get("qb_traffic")
    q = mgr.web.subscribe_traffic_stream("global")
    v0 = 10_000_000
    mgr.store.server_state = server_state(alltime_dl=v0, alltime_ul=20_000_000)
    _run(mgr)  # r @t0(V0)
    clk.advance(SI)
    mgr.store.server_state = server_state(dl_info_speed=0, up_info_speed=0, alltime_dl=v0 + 300, alltime_ul=20_000_000)
    _run(mgr)  # z1 @t0+2 台阶形态(totals +300), 游程即封段
    clk.advance(SI)
    mgr.store.server_state = server_state(alltime_dl=v0 + 900, alltime_ul=20_000_000)
    _run(mgr)  # r @t0+4 收口(600B 台阶, 链项覆盖 0)
    frames = [q.get_nowait() for _ in range(3)]
    ev = [f["points"][0] for f in frames]
    _ch = mod._ev_z_chain[GLOBAL_KEY]
    assert _ch.dl.value == v0 + 900 and not _ch.dl.items, "收口后游程重立(空项面收口全步)"
    slots = v4_live_tail_slots(mod.live_tail[GLOBAL_KEY])
    res = assemble_group_points(slots, 1_700_000_000.0, 1_700_000_005.0, SI)
    assert [dict(p) for p in res.points] == ev, "三 truth 点(r 链首/z1 台阶/收口)与 GET 逐位一致"


def test_publish_correction_slot_tracking_faces(tmp_path):
    """F2 槽位跟踪面(修正帧发射目标面): 空闲值点槽入链(含无订阅者阶段 —— 链连续性,
    中途订阅修正帧照常)/ 洞缝槽不入(值面 None/None, 与读侧 run 断链同判)/ 台阶槽不入
    (派发面非 0 值 —— 读侧 run 重锚面)/ 锚槽与链首不入"""
    clk = FakeClock()
    mgr = _mgr(tmp_path, clock=clk)
    mod = mgr.host.get("qb_traffic")
    # 无订阅者阶段: 空闲链槽位照常入链(链连续性同 prev_obs 口径)
    mgr.store.server_state = server_state(alltime_dl=10_000_000, alltime_ul=20_000_000)
    _run(mgr)  # r1(t0): 链首
    idle = server_state(dl_info_speed=0, up_info_speed=0, alltime_dl=10_000_000, alltime_ul=20_000_000)
    for _ in range(3):
        clk.advance(SI)
        mgr.store.server_state = idle
        _run(mgr)
    chain = mod._ev_z_chain[GLOBAL_KEY]
    assert [ts for ts, _cov in chain.dl.items] == [1_700_000_002.0, 1_700_000_004.0, 1_700_000_006.0], \
        "无订阅者空闲槽照常入项(链首 r1 立点不入项 —— r1 为立点槽)"
    assert all(cov == 2000 for _ts, cov in chain.dl.items), "项覆盖 = 派发时覆盖(清洁链 = si)"
    assert chain.dl.anchor_ts == 1_700_000_000.0 and chain.dl.all_z, "游程锚 = 立点槽(r1), z 型项不污染 all_z"
    assert [ts for ts, _cov in chain.up.items] == [1_700_000_002.0, 1_700_000_004.0, 1_700_000_006.0], \
        "双向独立游程(up 等值槽同面入项 —— 读侧 dl_run/up_run 镜像)"
    # 洞缝槽不入(对跨超停机洞阈值的恢复 z 槽: 值面 None/None)
    mgr.web.subscribe_traffic_stream("global")
    mgr.client = None
    clk.advance(70.0)
    mgr.store.server_state = idle
    _run(mgr)  # 断连 n 观测(无帧, 链不推进)
    mgr.client = FakeClient()
    clk.advance(SI)
    mgr.store.server_state = idle
    _run(mgr)  # 恢复 z @t0+78: 对跨 72s - 声称 2s = 70s 洞 -> 槽点 None/None
    assert not chain.dl.items and chain.dl.anchor_ts == 1_700_000_078.0, ("洞缝槽不入项且游程重立(读侧 hole 立点同判 —— 恢复槽为新游程锚, 项面清空)")
    # 台阶槽不入: totals 增长的 z 槽(派发面非 0)是读侧 run 重锚面
    clk.advance(SI)
    mgr.store.server_state = server_state(
        dl_info_speed=0, up_info_speed=0, alltime_dl=10_000_500, alltime_ul=20_000_000
    )
    _run(mgr)  # z 台阶(+500)@t0+80
    assert not chain.dl.items and chain.dl.value == 10_000_500, ("台阶槽 = 收口面(游程重立, 值面非 0 无同 t 改写目标)—— 读侧步进收口同构")


def test_publish_correction_storm_single_frame_bounded(tmp_path):
    """F2 守阵3 修正帧风暴面: 长空闲链(300 槽 > 槽位跟踪上限 256)收口 —— 按 scope 合并
    单帧多点载荷有界(256 修正点 + 收口点, 不逐槽成帧), seq 恰 +1; 溢出前缀覆盖守恒 ->
    保留槽修正点与收口点仍与 GET 读侧逐位一致(份额数学经 run_prefix 与全量项面等价),
    超界槽不重发(30s 对账校准 —— F2 前现行为)"""
    clk = FakeClock()
    mgr = _mgr(tmp_path, clock=clk)
    mod = mgr.host.get("qb_traffic")
    q = mgr.web.subscribe_traffic_stream("global")
    v0 = 10_000_000
    mgr.store.server_state = server_state(dl_info_speed=5000, up_info_speed=2000, alltime_dl=v0, alltime_ul=20_000_000)
    _run(mgr)  # r1(t0)
    idle = server_state(dl_info_speed=0, up_info_speed=0, alltime_dl=v0, alltime_ul=20_000_000)
    _drive_rounds(mgr, clk, [idle] * 300)  # 300 拍空闲 -> 链槽位截断于 256
    chain = mod._ev_z_chain[GLOBAL_KEY]
    assert len(chain.dl.items) == 256 and chain.dl.prefix_cov == 44 * 2000, ("游程项截断于上限, 溢出覆盖入前缀(合计守恒)")
    while not q.empty():
        q.get_nowait()  # 排空空闲期帧(EVENT_QUEUE_MAX 上限内)—— 只留收口帧在断言面
    v1 = v0 + 600_000
    _drive_rounds(mgr, clk, [server_state(dl_info_speed=3000, up_info_speed=1000, alltime_dl=v1)])  # 收口
    assert q.qsize() == 1, "收口 tick 恰 1 帧(风暴面单帧合并, 不逐槽成帧)"
    close_frame = q.get_nowait()
    pts = close_frame["points"]
    assert len(pts) == 257, "载荷有界: 256 修正点 + 收口点(上限截断, 不随链长无界)"
    assert [p["t"] for p in pts] == sorted(p["t"] for p in pts), "升序(修正点在前收口点居末)"
    assert pts[0]["t"] == 1_700_000_000.0 + 2 * 45, "最老保留槽(第 45 槽)起修正, 溢出槽不重发"
    # 读侧同链装配(302 样本 < 500 k=1; 600s 空闲触发中途落盘 -> 跨天日块 + 活尾块合流,
    # 同 test_publish_midnight_seal_close_matches_get 装配形态): 保留槽修正点 + 收口点
    # 逐位一致 —— 截断不改份额数学
    t0 = 1_700_000_000.0
    day = parse_v4_day_text(
        open(v4_day_file_path(mgr.config.data_dir, GLOBAL_KEY, v4_epoch_date_str(t0)), encoding="utf-8").read()
    )
    tail = mod.live_tail[GLOBAL_KEY]
    tail_block = V4Block(int(tail.start_epoch), tail.interval_s, None, None, tail.records)
    res = assemble_group_points_from_blocks(day.blocks + (tail_block, ), t0, t0 + 302 * SI, SI)
    assert res.stride == 1
    get_by_t = {p["t"]: dict(p) for p in res.points}
    assert all(get_by_t[p["t"]] == p for p in pts), "保留槽修正点与收口点 == GET 真值(溢出截断不扰份额)"
    assert any(p["dl"] > 0 for p in pts[:-1]), "修正点非零(大摊配逐槽重发)"


def test_ev_process_obs_aged_chain_fallback():
    """锚龄超读侧回看界(_V4_SEAM_LOOKBACK_S)-> 单段合成项回退(读侧窗内重立锚的分母
    不可复现面 —— 有界差由对账吸收); 修正帧不发射(份额无槽位身份, 评审 r1#4/r2#2 守阵:
    回退路径 corrections 收集与匹配成败绑定, 合成项键不进记录器); 未超界游程照常逐槽
    摊配+发射修正帧(两路径值可分)"""
    from auto_qb.core.modules.traffic_sample_events import _EvChain, _ev_process_obs

    pre = (99996.0, 1000, 500)
    closed = ("z", 99998.0, 99999.0, 3)
    ts = 100000.0
    aged = _EvChain()
    aged.dl.reset(1000, 10.0)  # 锚龄 99990s > 86400s -> 回退
    aged.up.reset(500, 10.0)
    corr_aged = []
    p_aged = _ev_process_obs(aged, "r", ts, 1600, 500, pre, 2.0, closed, corr_aged)
    assert p_aged == {"t": ts, "dl": 300, "up": 0}, "超界回退单段合成项(span < cov 不触发)全步"
    assert corr_aged == [], "超界回退不发射修正帧(份额无槽位身份 —— 回退 x 修正收集组合守阵)"
    assert aged.dl.value == 1600 and not aged.dl.items and aged.dl.anchor_ts == ts, "回退收口后游程照常重立"


def test_publish_marked_reset_recovery_null(tmp_path):
    """轮2 #1: 断连恢复 + totals 回落(计数器重置)—— 恢复点两向 None(fold 立点 c=0
    broke -> 断链未知; broke = marked, 评审指出的恒 False 缺陷守阵), 与 GET 对账"""
    clk = FakeClock()
    mgr = _mgr(tmp_path, clock=clk)
    mod = mgr.host.get("qb_traffic")
    q = mgr.web.subscribe_traffic_stream("global")
    mgr.store.server_state = server_state(alltime_dl=10_000_000, alltime_ul=20_000_000)
    _run(mgr)  # r @t0(V0)
    mgr.client = None
    for _ in range(2):  # 断连两拍 -> n 观测(marked 面)
        clk.advance(SI)
        mgr.store.server_state = server_state()
        _run(mgr)
    mgr.client = FakeClient()
    clk.advance(SI)
    mgr.store.server_state = server_state(alltime_dl=9_000_000, alltime_ul=19_000_000)
    _run(mgr)  # 恢复 r @t0+6: totals 回落 -> 重置 + marked
    frames = [q.get_nowait() for _ in range(2)]
    ev = [f["points"][0] for f in frames]
    assert ev[0] == {"t": 1_700_000_000.0, "dl": 0, "up": 0}
    assert ev[-1] == {"t": 1_700_000_006.0, "dl": None, "up": None}, ("恢复点两向 None(重置 + marked -> broke), 绝不造 0 值孤点")
    # 读侧同链装配对账(重置关块已把 n 前缀落盘 -> 跨天日块 + 活尾块合流): 恢复点同形
    # None(fold 立点 + broke 同判)
    day = parse_v4_day_text(
        open(v4_day_file_path(mgr.config.data_dir, GLOBAL_KEY, v4_epoch_date_str(1_700_000_000.0)),
             encoding="utf-8").read()
    )
    tail = mod.live_tail[GLOBAL_KEY]
    tail_block = V4Block(int(tail.start_epoch), tail.interval_s, None, None, tail.records)
    res = assemble_group_points_from_blocks(day.blocks + (tail_block, ), 1_700_000_000.0, 1_700_000_007.0, SI)
    assert res.points[-1] == {"t": 1_700_000_006.0, "dl": None, "up": None}


def test_ev_process_obs_aged_triggered_no_fix():
    """r2#4 组合守阵: 锚龄超界 + 游程够长(span > 60s 摊配触发阈, 合成项面摊配触发)——
    修正帧仍不发射(合成项键无槽位身份, 无 t=0 伪点), 收口点 = 合成项余额(有界差);
    对照: 未超界同形游程走逐槽项面, 修正帧照常发射(两路径可分)"""
    from auto_qb.core.modules.traffic_sample_events import _EvChain, _ev_process_obs

    # 超界 + 长游程: 合成项 = (closed[1]-si) 起整段(62000ms), 摊配经 60s 阈触发
    aged = _EvChain()
    aged.dl.reset(1000, 10.0)  # 锚龄 99990s > 86400s -> 超界
    aged.up.reset(500, 10.0)
    corr = []
    p = _ev_process_obs(aged, "r", 100000.0, 1600, 500, (99998.0, 1000, 500), 2.0, ("z", 99938.0, 99998.0, 31), corr)
    assert p == {
        "t": 100000.0,
        "dl": 10,
        "up": 0
    }, ("超界合成项摊配触发: step_w=600(64000ms span <= 64000ms cov), 余额 = 600 - 600x62000//64000 = 19 -> 10")
    assert corr == [], "摊配触发面也不发修正帧(合成项键 0 不进记录器 —— 无 t=0 伪点)"
    assert aged.dl.value == 1600 and not aged.dl.items, "回退收口后游程照常重立"
    # 对照: 未超界同形游程(锚 99936, 31 个 z 型等值项)走逐槽项面 -> 修正帧发射
    young = _EvChain()
    young.dl.reset(1000, 99936.0)
    young.up.reset(500, 99936.0)
    for i in range(31):
        young.dl.push_item(99938.0 + 2.0 * i, 2000, True)
    corr2 = []
    p2 = _ev_process_obs(young, "r", 100000.0, 1600, 500, (99998.0, 1000, 500), 2.0, ("z", 99938.0, 99998.0, 31), corr2)
    assert p2 == {"t": 100000.0, "dl": 10, "up": 0}, "未超界同形: 逐槽项面 share 数学与合成项同值(份额合计守恒)"
    item_ts = {99938.0 + 2.0 * i for i in range(31)}
    assert corr2 and {c["t"] for c in corr2} <= item_ts, "未超界游程修正帧照常发射(目标 = 项面槽位)"
    assert corr2[0] == {
        "t": 99938.0,
        "dl": 9,
        "up": 0,
        "abs": [9, 0]
    }, ("首项份额 18 -> 修正值 9; abs = 双向绝对真值(台账合成面, 评审轮3#1)")


def test_ev_process_obs_z_step_close_spread():
    """r1#3 z 型步进收口面: 空闲游程中段 z 观测 totals 增长(读侧 run 步进分支对任意型
    步进槽同判)—— 事件侧同式收口: 修正帧逐槽发射 + 收口点取余额(修前不发修正且链
    totals 过期, 下个 r 收口必回退单段锚)"""
    from auto_qb.core.modules.traffic_sample_events import _EvChain, _ev_process_obs

    chain = _EvChain()
    chain.dl.reset(1000, 100.0)
    chain.up.reset(500, 100.0)
    for i in range(1, 35):
        chain.dl.push_item(100.0 + 2.0 * i, 2000, True)
    corr = []
    p = _ev_process_obs(chain, "z", 170.0, 1600, 500, (168.0, 1000, 500), 2.0, None, corr)
    assert p == {
        "t": 170.0,
        "dl": 9,
        "up": 0
    }, ("z 型步进收口: step_w=600(span=cov=70000ms, 60s 阈触发), 余额 = 600 - 600x68000//70000 = 18 -> 9")
    item_ts = {100.0 + 2.0 * i for i in range(1, 35)}
    assert corr and {c["t"] for c in corr} <= item_ts, "空闲槽修正帧逐槽发射(z 收口同 r 收口)"
    assert corr[0] == {"t": 102.0, "dl": 8, "up": 0, "abs": [8, 0]}, "首项份额 17 -> 修正值 8(与读侧同式)"
    assert chain.dl.value == 1600 and not chain.dl.items, "收口后游程重立(totals 不再过期)"


def test_publish_stale_keys_pruned_when_torrent_gone(tmp_path):
    """轮2 #3: 种子移出采样面(by_hash 消失)后其观测游标/摊配链差集清除(随种子 churn
    单点回收); 全局恒在; 断连不清(by_hash 未变, 链保留)"""
    clk = FakeClock()
    mgr = _mgr(tmp_path, clock=clk)
    mod = mgr.host.get("qb_traffic")
    seed_store(mgr, [active_torrent(hash="H1")])
    mgr.store.server_state = server_state()
    _run(mgr)
    assert "torrent:H1" in mod._ev_prev_obs, "采样一轮后游标在位"
    seed_store(mgr, [])  # H1 移出采样面(删种/移除同形)
    mgr.store.server_state = server_state()
    _run(mgr)
    assert "torrent:H1" not in mod._ev_prev_obs and "torrent:H1" not in mod._ev_z_chain, ("采样面之外的系列键差集清除(无界增长回收)")
    assert GLOBAL_KEY in mod._ev_prev_obs, "全局恒在"


def test_publish_prune_store_without_by_hash(tmp_path):
    """store 替身缺 by_hash 判定面 -> 清除静默跳过(防御面, 轮2 #3)"""
    clk = FakeClock()
    mgr = _mgr(tmp_path, clock=clk)
    mod = mgr.host.get("qb_traffic")
    mod._ev_prev_obs[GLOBAL_KEY] = (1.0, 10, 20)
    mod._ctx.store = type("S", (), {})()  # 无 by_hash 属性
    mod._ev_prune_stale_keys()  # 零异常
    assert mod._ev_prev_obs == {GLOBAL_KEY: (1.0, 10, 20)}, "缺判定面 -> 保留不动"


def test_publish_drift_slot_ts_matches_get(tmp_path):
    """S4-4 守阵(plan 26-11-26-2333 §02 S4-4, S5 收编修复): 时钟漂移场景下事件点 t 与 GET
    槽位 t 对齐 —— r 观测事件 t = 写侧槽位 ts(dt 链游标, _append_record 推进后的
    projected_ts, 与 GET 装配槽位同源同值), 组帧 t 随成员真值 t 同基准; 全部帧点 t 落在
    GET 列 t 集内 = 前端对账按 t 归并零 dropped(S2-4 两源 t 基准差根除面)。
    漂移链: 每拍 +0.25s(值全为 0.25 倍数 -> 二进制精确, 槽位倒推重建逐位无损);
    游标标称推进 + 每 2 拍显式 dt 吸附(漂移 0.5 > DRIFT_TOL_MS 250ms)。红(修前):
    帧点 t = 实测样本 ts, 非吸附拍与槽位 ts 错位 -> 同 t 不命中。"""
    clk = FakeClock()
    mgr = _mgr(tmp_path, clock=clk)
    mod = mgr.host.get("qb_traffic")
    seed_store(mgr, [active_torrent(hash="DRFTA"), active_torrent(hash="DRFTB")])
    gk = ("剧名", ("d.mkv", ))
    scope = "group:" + group_key_fingerprint(gk)
    mgr.store.groups[gk] = ["DRFTA", "DRFTB"]
    qg = mgr.web.subscribe_traffic_stream(scope, gk)
    qt = mgr.web.subscribe_traffic_stream("torrent:DRFTA")
    qall = mgr.web.subscribe_traffic_stream("global")
    v0 = 10_000_000
    mgr.store.server_state = server_state(dl_info_speed=5000, up_info_speed=2000, alltime_dl=v0, alltime_ul=20_000_000)
    _run(mgr)  # 首轮立基线(t0, 帧点 t = 当前时钟)
    rounds = 8
    for k in range(rounds):
        clk.advance(SI + 0.25)  # 漂移链: 实测节拍 2.25s, 写侧游标标称 2.0 + 周期吸附
        mgr.store.server_state = server_state(
            dl_info_speed=5000,
            up_info_speed=2000,
            alltime_dl=v0 + 9000 * (k + 1),
            alltime_ul=20_000_000,
        )
        _run(mgr)
    frame_t = {}
    for name, q in (("group", qg), ("torrent", qt), ("global", qall)):
        pts = []
        while True:
            try:
                pts.extend(q.get_nowait()["points"])
            except _queue.Empty:
                break
        assert len(pts) == rounds + 1, f"{name} 每拍恰 1 真值点帧(清洁链无修正点)"
        frame_t[name] = [p["t"] for p in pts]
    # GET 面: 各系列活尾槽位装配(k=1 清洁链) -> 槽位 t 集; 组列 = _group_merge_points t 并集
    slots_ts = {}
    member_res = []
    for key in (GLOBAL_KEY, "torrent:DRFTA", "torrent:DRFTB"):
        res = assemble_group_points(v4_live_tail_slots(mod.live_tail[key]), 1_700_000_000.0, 1_700_000_000.0 + 30.0, SI)
        assert res.stride == 1
        slots_ts[key] = {p["t"] for p in res.points}
        if key != GLOBAL_KEY:
            member_res.append(res)
    g_pts, g_tots = _group_merge_points([list(r.points) for r in member_res], [list(r.totals) for r in member_res])
    # 对齐断言: 三面帧点 t 全部落在对应 GET 列 t 集内(对账零 dropped 的装配面前提);
    # 末帧 t 逐位 == GET 列末槽位 ts(游标同源同值 —— S4-4 消错位的正脸)
    assert all(t in slots_ts[GLOBAL_KEY] for t in frame_t["global"]), \
        f"global 帧点 t 全部命中 GET 槽位集: {frame_t['global']} vs {sorted(slots_ts[GLOBAL_KEY])}"
    assert all(t in slots_ts["torrent:DRFTA"] for t in frame_t["torrent"]), \
        f"torrent 帧点 t 全部命中 GET 槽位集: {frame_t['torrent']} vs {sorted(slots_ts['torrent:DRFTA'])}"
    assert all(t in {p["t"] for p in g_pts} for t in frame_t["group"]), \
        f"组帧 t 全部命中 GET 组列 t 并集: {frame_t['group']} vs {sorted(p['t'] for p in g_pts)}"
    assert frame_t["global"][-1] == max(slots_ts[GLOBAL_KEY]), "末帧 t == GET 列末槽位 ts(逐位)"


def test_publish_group_member_phase_offset_bound(tmp_path):
    """S4-4 成员界面守阵(评审 r1-F3; F6 按实证 dt 链行为改口径): 相位差成员下组合并
    「按成员界分类」与「跨拍同槽 prev 合成」两面。采样时钟 0.25s 步进; 生效采样间隔 =
    max(1.0, multiplier x main_tick) = 1.0s(结构下限, traffic_sample_blocks._apply_interval
    —— 0.25 请求落空, 实证: B 游标投影 t0+6.0 且 dt_ms 缺省); A 逐拍显式 dt 吸附(每拍
    漂移 -0.75 超容差), C 块首截断后 tick12 名义分支对齐(无 dt 行, 截断+标称推进恰合实测栅),
    tick13 起逐拍吸附, 槽位/断言值全二进制精确:
    - C 第 12 拍(t0+2.75)起采: 块首锚 int(2.75)=t0+2.0 恰落 A tick8 已派发槽(游标滞后)
      -> prev 合成分支: C 链首点叠加 A 已派发组值, 组值不回退, 叠加值 == GET 组列并集值;
    - tick 20(t0+5.0): A/C 字段缺失 -> n 游程(n 记录占槽 t0+5.0 但无事件点 -> 组尾洞);
    - B 第 23 拍(t0+5.5)起采: 块首锚 int(5.5)=t0+5.0 恰落洞 -> 落后成员新点不被弃发
      (成员界分类; 旧全局 max 界下该点 t < tick_ts 被误判修正点且无驻留基线弃发 = 新观测
      丢失 —— 变异红已证: 分类界回退全局 max 跑本测试, tick22 帧缺 B 首点红);
    - B 第 24 拍(t0+5.75)槽 = 块首锚 + 1.0 = t0+6.0(名义推进 = 生效间隔下限; 漂移 =
      实测 - (游标+1.0) = -0.25 恰在容差边界不含 -> 名义分支 dt_ms 缺省, 游标超前实测
      0.25)—— 该槽为 B 领先实测的新槽, 值面(差分 400/覆盖 1.0s = 400)与 GET 装配逐位
      对账; prev 合成面只声明 C 面(B 第二拍不落已派发槽 —— r2-F6 实证口径);
    - 全部组帧点 t 命中 GET 组列 t 并集, 非吸附槽值面逐位对账。吸附槽(A/C 逐拍显式 dt 面)
      值面 = 「已知有界偏差」(事件覆盖=min(对跨, si) vs 读侧 min(对跨, 声称 dt)), 不在
      本守阵值面断言内。"""
    clk = FakeClock()
    mgr = make_manager(str(tmp_path / "state.json"), bare=True, main_tick=0.25, client=FakeClient(), clock=clk)
    mgr.config.data_dir = str(tmp_path)
    mgr.config.qb_traffic = QbTraffic(enabled=True, sample_interval_multiplier=1)
    mod = mgr.host.get("qb_traffic")
    t0 = 1_700_000_000.0
    SIQ = 0.25
    t_a = active_torrent(hash="GOFA", downloaded=1_000_000, uploaded=2_000_000)
    t_b = active_torrent(hash="GOFB", dlspeed=0, upspeed=0, downloaded=5_000_000, uploaded=6_000_000)
    t_c = active_torrent(hash="GOFC", dlspeed=0, upspeed=0, downloaded=9_000_000, uploaded=8_000_000)
    seed_store(mgr, [t_a, t_b, t_c])
    gk = ("相膜", ("p.mkv", ))
    scope = "group:" + group_key_fingerprint(gk)
    mgr.store.groups[gk] = ["GOFA", "GOFB", "GOFC"]
    q = mgr.web.subscribe_traffic_stream(scope, gk)
    frames: list = []

    def _collect():
        while True:
            try:
                f = q.get_nowait()
            except _queue.Empty:
                return
            frames.append(f["points"])

    def _by_t(pts):
        return {p["t"]: p for p in pts}

    # ticks 0-10: A 活跃 totals 每拍 +500(slots t0+0.0 .. t0+2.5, 非零差分值面)
    for k in range(11):
        if k:
            clk.advance(SIQ)
        t_a.downloaded = 1_000_000 + 500 * k
        _run(mgr)
        _collect()
    a_prev = _by_t(frames[8])  # tick8 帧(A 独点 t0+2.0 —— C 块首锚的碰撞目标)
    assert len(frames) == 11 and list(_by_t(frames[-1])) == [t0 + 2.5], "前 11 拍 A 单成员逐拍一帧"
    # tick 11 (t0+2.75): C 起采 —— 块首锚 int(2.75)=2.0 落 A tick8 已派发槽 -> prev 合成
    clk.advance(SIQ)
    t_a.downloaded = 1_000_000 + 500 * 11
    t_c.dlspeed = 512
    _run(mgr)
    _collect()
    f11 = _by_t(frames[-1])
    assert sorted(f11) == [t0 + 2.0, t0 + 2.75], f"C 滞后首点与 A 新点同帧升序: {sorted(f11)}"
    assert f11[t0 + 2.0] == a_prev[t0 + 2.0], \
        "prev 合成: C 链首点(0 向)叠加 A 已派发组值 = 组值不回退(t0+2.0 保持 A tick8 派发值)"
    # ticks 12-19: A/C 推进(C 滞后 0.75 = t0+2.75 - 块首锚 2.0; tick12 名义分支对齐无 dt 行, tick13 起吸附); totals 持续增长
    for k in range(12, 20):
        clk.advance(SIQ)
        t_a.downloaded = 1_000_000 + 500 * k
        t_c.downloaded = 9_000_000 + 300 * (k - 11)
        _run(mgr)
        _collect()
    # tick 20 (t0+5.0): A/C 字段缺失 -> n 游程占槽(无事件点 -> 组尾 t0+5.0 洞)
    clk.advance(SIQ)
    t_a.downloaded = None
    t_c.downloaded = None
    _run(mgr)
    _collect()
    # tick 21 (t0+5.25): A/C 恢复(totals 冻结 -> 等值 0 线)
    clk.advance(SIQ)
    t_a.downloaded = 1_000_000 + 500 * 19
    t_c.downloaded = 9_000_000 + 300 * 8
    _run(mgr)
    _collect()
    # tick 22 (t0+5.5): B 起采 —— 块首锚 int(5.5)=5.0 落洞(落后成员新点面)
    clk.advance(SIQ)
    t_b.dlspeed = 512
    _run(mgr)
    _collect()
    f22 = _by_t(frames[-1])
    assert sorted(f22) == [t0 + 5.0, t0 + 5.5], f"B 滞后首点(t0+5.0)不弃发, 与 A/C 恢复点同帧: {sorted(f22)}"
    assert f22[t0 + 5.0] == {"t": t0 + 5.0, "dl": 0, "up": 0}, "B 链首点真值落帧(洞不吞新观测)"
    # tick 23 (t0+5.75): B 第二拍槽 = 块首锚 + 生效间隔 1.0 = t0+6.0(漂移 -0.25 恰在容差
    # 边界不含 -> 名义分支 dt_ms 缺省, r2-F6 实证口径)
    clk.advance(SIQ)
    t_b.downloaded = 5_000_000 + 400
    _run(mgr)
    _collect()

    # GET 面: 三成员活尾槽位装配 -> 组列并集, 非吸附槽值面逐位对账
    member_res = []
    for key in ("torrent:GOFA", "torrent:GOFB", "torrent:GOFC"):
        res = assemble_group_points(v4_live_tail_slots(mod.live_tail[key]), t0, t0 + 8.0, SIQ)
        assert res.stride == 1
        member_res.append(res)
    g_pts, _g_tots = _group_merge_points([list(r.points) for r in member_res], [list(r.totals) for r in member_res])
    get_by_t = {p["t"]: dict(p) for p in g_pts}
    flat_by_t = _by_t([p for pts in frames for p in pts])
    assert all(p["t"] in get_by_t for p in (p for pts in frames for p in pts)), \
        f"组帧点 t 全部命中 GET 组列并集: {sorted(flat_by_t)} vs {sorted(get_by_t)}"
    for t in (t0 + 2.0, t0 + 5.0, t0 + 6.0):
        assert get_by_t[t] == flat_by_t[t], \
            f"槽位值面 == GET 并集值(t={t - t0}): 帧 {flat_by_t[t]} vs GET {get_by_t[t]}"


def test_traffic_group_tail_evicts_min_t_under_out_of_order_insert(web_env):
    """S4-4 组尾值缓冲淘汰面(评审 r2-F7): 槽位基准+按成员界下乱序插入属常态(相位落后
    成员的新点 t 可小于 tail 已有最大 t), dict 插入序 != t 升序 —— 淘汰按真最老 t(min),
    保留集 = 最新 t 基线面, 插入序无关。红绿构造: 双成员错相驱动(A 高栅 t=1000+k /
    B 低栅 t=500+k, 每 tick 各一新点 -> 插入序 [500,1000,501,1001..] 而 t 序
    500<501<...<1000<1001), cap 512 压力(260 拍 x 2 点 = 520 插入 -> 淘汰 8 笔):
    断言被淘汰者 = min t 流(B 500..507 先出)且 A 流最早槽(1000/1001)保留 —— 修前实现
    按插入序淘汰(第二笔即淘汰 1000 较新 t)红(变异已证: min 回退 next(iter) 跑本测试)。"""
    mgr, _client = web_env
    gk = ("淘汰", ("e.mkv", ))
    scope = "group:" + group_key_fingerprint(gk)
    mgr.store.groups[gk] = ["EVA", "EVB"]
    q = mgr.web.subscribe_traffic_stream(scope, gk)
    for k in range(260):
        mgr.web.publish_traffic_batch(
            {
                "torrent:EVA": [{
                    "t": 1000.0 + k,
                    "dl": 1,
                    "up": 1
                }],
                "torrent:EVB": [{
                    "t": 500.0 + k,
                    "dl": 2,
                    "up": 2
                }],
            }
        )
        while True:
            try:
                q.get_nowait()
            except _queue.Empty:
                break
    tail = mgr.web._traffic_group_tail[scope]
    assert len(tail) == 512, f"cap 压力到位(520 插入 - 8 淘汰 = 512): {len(tail)}"
    assert 500.0 not in tail and 501.0 not in tail, "min t 流(B 低栅)按真最老 t 先淘汰"
    assert 1000.0 in tail and 1001.0 in tail, \
        "A 高栅最早槽保留(非最老插入)—— 插入序淘汰会把 1000/1001 当最老插入先删(修前红面)"


def test_traffic_group_frame_merged_emission_order(web_env):
    """S4-4 发射列归并序守阵(评审 r4-F9): 槽位基准+按成员界下, 相位落后成员(其新点 t
    小于领先成员修正点 t)的新观测与领先成员修正点在同帧相遇 —— 旧「修正段拼接+新点段」
    两段拼接发射 [修正 11.5, 新点 11.0, 新点 12.0] 逆序, 逆序点被前端按乱序旧点丢弃 =
    改写/新观测双双丢失; 单循环按 t 归并升序(修正在前仅限同刻)为修复动机面。红绿:
    变异回退两段拼接跑本测试, 帧序 [11.5, 11.0, 12.0] 违严格升序红。"""
    mgr, _client = web_env
    gk = ("归并", ("m.mkv", ))
    scope = "group:" + group_key_fingerprint(gk)
    mgr.store.groups[gk] = ["MGA", "MGB"]
    q = mgr.web.subscribe_traffic_stream(scope, gk)
    # 拍 1: A 真值点 t=11.5 落帧驻留(修正合成基线)
    mgr.web.publish_traffic_batch({"torrent:MGA": [{"t": 11.5, "dl": 5, "up": 5}]})
    assert q.get_nowait()["points"] == [{"t": 11.5, "dl": 5, "up": 5}], "A 基线点落帧驻留"
    # 拍 2: A 修正点(t=11.5, t < 其新点 12.0)+ B 新点(t=11.0, 小于 A 修正点 t)同帧
    mgr.web.publish_traffic_batch(
        {
            "torrent:MGA": [{
                "t": 11.5,
                "dl": 6,
                "up": 6
            }, {
                "t": 12.0,
                "dl": 7,
                "up": 7
            }],
            "torrent:MGB": [{
                "t": 11.0,
                "dl": 3,
                "up": 3
            }],
        }
    )
    frame = q.get_nowait()["points"]
    assert [p["t"] for p in frame] == [11.0, 11.5, 12.0], \
        f"帧内点 t 严格升序(修正在前仅限同刻; 两段拼接逆序面): {[p['t'] for p in frame]}"
    assert frame[0] == {"t": 11.0, "dl": 3, "up": 3}, \
        "相位落后成员(B, 新点 t 小于 A 修正点 t)新观测不被逆序丢弃"
    assert frame[1] == {"t": 11.5, "dl": 11, "up": 11}, \
        "A 修正点 = 驻留基线(5)+份额(6)合成完整修正后组值"
    assert frame[2] == {"t": 12.0, "dl": 7, "up": 7}, "A 新点照常发射"
    tail = mgr.web._traffic_group_tail[scope]
    assert tail[11.5] == [11, 11] and tail[11.0] == [3, 3] and tail[12.0] == [7, 7], \
        "驻留面随归并发射同步(修正在原位推进, 新点各槽驻留)"
