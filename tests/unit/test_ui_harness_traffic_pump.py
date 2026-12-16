"""ui_harness 流量泵桩(scripts/ui_harness.py::_pump_frame / _pump_loop)对生产发布点的契约守卫(B6-4a)。

归因(B6-4a 批取证): e2e 事件泵(_pump_loop)绕过采样模块直调生产发布点
WebUIRuntime.publish_traffic_batch。F2 修正帧重发(提交 669a11fd)之前, 生产代码对单点 p 自行
包成 [p], 泵传单点 dict {scope: {t, dl, up}} 能用; 之后 global/torrent 系列值按点列契约逐点
迭代(_abs_points 的 p.get("abs")), dict 被迭代出字符串键 -> AttributeError -> 被泵的 except
吞成一行 print 与 last_hit = -1 -> testbed 全量 e2e 的 traffic 域 25 个用例因「等帧超时」全败,
SSE 线上零帧。生产契约是对的(F2 明确要「修正点按 scope 合并成单帧多点」), 要改的是桩: 泵载荷
改走 _pump_frame(点列形态)。本文件钉「泵产物能被生产发布点消费」, 契约再变在这一层就红,
不靠 e2e「等帧超时」反推; e2e 侧另有开泵守卫兜底(tests/e2e/lib/traffic-stream.mjs
assertPumpFirstFrameLanded: 首帧 last_hit === -1 即在开泵处抛错并带 last_err)。

覆盖面四层(评审 r1 F5 / F8 / F9、r2 F12 / F13 后):
- 载荷面: _pump_frame 产物经生产 _abs_points / publish_traffic_batch 可消费;
- 调用边: 空 FastAPI app 上装 _install_traffic_stream_probe, 直调端点开真泵线程
  (harness-traffic-pump), 订阅队列收到的那帧 points 即 _pump_frame 产物 —— 载荷在调用点
  回退成单点 dict(669a11fd 之后出事的原始形态)在这一层就红;
- 桩状态机: 自停靠档(status 在自停后仍回末泵字段)、stop 清档、publish 失败写 last_err /
  成功清空 last_err;
- 守卫接线: 静态读 tests/e2e/lib/traffic-stream.mjs 文本, 钉住 pumpStart 必经开泵守卫
  assertPumpFirstFrameLanded 与守卫判据的字段名(14 个开泵点全靠这一处接线在守)。

加载方式: scripts/ 不是包, 按路径加载(与 test_ui_harness_gtm_sandbox.py 同款 _load_script;
import 期只有 sys.path 插入与模块 import, 不起服务、不连 qB)。真管理器走 helpers.make_manager
(与 test_web_traffic_stream.py 同款), 发布 / 订阅 / 组帧全走生产代码。驱动真泵的三条全程
确定性: si 取 0.1 / 0.25(端点下限 0.1 之上, 泵首帧立即发)、取帧与 join 均带限时、等待只走
clock.wait_until; 取不到帧时带桩 status 全文报错(_take_frame), 不表现成「等帧超时」。

## 测试计划
- test_pump_frame_points_pass_abs_points: _pump_frame 载荷顶层键 = scope, 取出的点列交 StreamMixin._abs_points 原样返回 [{t, dl, up}] 且不抛(global / torrent 两系)
- test_pump_frame_consumed_by_publish_traffic_batch: 真管理器 + 真订阅队列上 publish_traffic_batch(_pump_frame(...)) 送达 1 个队列, 帧 scope / seq / points 如期(global / torrent 两系)
- test_pump_frame_without_subscribers_hits_zero: 零订阅者时 publish_traffic_batch 回 0 不抛(泵 last_hit = 0 档, e2e 开泵守卫不判失败)
- test_pump_loop_frame_reaches_subscriber: 调用边 -- 空 FastAPI app 上装探针、直调端点开真泵线程(steps=1), 订阅队列收到的那帧 scope / seq / points 即 _pump_frame 产物(载荷在调用点回退成单点 dict 即红)
- test_pump_status_keeps_self_stopped_pump_until_stop: 自停靠档 -- steps 采满自停后 status 回 running=False + pushed=1 + last_hit=1; mode=stop 后 status 恰为 {running: False}(与旧行为一致)
- test_pump_loop_records_publish_failure_then_clears: 失败路径 -- publish 桩首帧抛 RuntimeError(si=0.25, steps=2): 第 1 帧后 last_hit == -1 且 last_err 以 "RuntimeError: " 开头, 第 2 帧恢复后 last_err 清空、last_hit == 1
- test_pump_frame_red_single_point_dict: characterization 测试(非契约) -- 钉 _abs_points 对单点 dict(畸形输入)上抛 AttributeError 的现状; issue 26-12-06-0302 只改 publish 层, 本条保留(改 _abs_points 才改断言/删); 畸形载荷的上抛信号已在 publish 层被吞成 last_hit=0, e2e 开泵守卫判据已同步加「有订阅者零命中」分支(见下条)
- test_e2e_pump_guard_wiring_pinned: 静态接线 -- 读 tests/e2e/lib/traffic-stream.mjs 文本(正则, 对空白与行尾注释宽容; 行首锚定 + re.M + 先剥块注释(部分识字面量): 被注释掉的调用不算接线): pumpStart 函数体含 await assertPumpFirstFrameLanded(request, cfg);, 守卫 assertPumpFirstFrameLanded 函数体含 st.last_hit === -1、st.scope_subs > 0 && st.last_hit === 0 与 last_err: st.last_err; 失败信息指向 traffic-stream.mjs
- test_pump_status_reports_scope_subs: 桩 status 带出 per-scope 订阅数(issue 26-12-06-0302 守卫判据数据面)—— 本泵 scope 订阅数随订阅/退订增减, 与全 scope 总数 subs 分开报
- test_pump_malformed_payload_last_hit_zero: publish 吞畸形系列后, 泵发单点 dict 不再得到 last_hit=-1, 而是 last_hit=0 且 scope_subs>0(有订阅者零命中 = 信号 B), 保留 last_err 空串与 pushed 计数
"""
from __future__ import annotations

import importlib.util
import queue
import re
import sys
import threading
from pathlib import Path

import pytest
from fastapi import FastAPI

from auto_qb.webui.runtime_stream import StreamMixin
from clock import wait_until
from helpers import FakeClient, make_manager

ROOT = Path(__file__).resolve().parents[2]

_TORRENT = "torrent:0123456789abcdef0123456789abcdef01234567"
_SCOPES = ["global", _TORRENT]
_POINT = {"t": 1700000000.0, "dl": 2000, "up": 1000}
_GUARD_MJS = "tests/e2e/lib/traffic-stream.mjs"
_GUARD_WIRING_HINT = "e2e 开泵守卫接线被改: 泵坏了会重新只表现成「等帧超时」, 见 " + _GUARD_MJS


def _read(rel: str) -> str:
    return (ROOT / rel).read_text(encoding="utf-8")


def _load_script(name: str):
    """scripts/ 不是包, 按路径加载(与 test_ui_harness_gtm_sandbox.py 同款做法);
    经 sys.modules 去重, 同一 pytest 进程里先加载过的模块直接复用。"""
    cached = sys.modules.get(name)
    if cached is not None:
        return cached
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / f"{name}.py")
    m = importlib.util.module_from_spec(spec)
    sys.modules[name] = m
    spec.loader.exec_module(m)
    return m


def _frame(scope: str) -> dict:
    """泵的一个 tick 产物(数值取桩端点缺省 dl=2000 / up=1000)。"""
    return _load_script("ui_harness")._pump_frame(scope, 1700000000.0, 2000, 1000)


def _mgr(tmp_path):
    return make_manager(str(tmp_path / "state.json"), bare=True, client=FakeClient())


def _pump_endpoint(mgr):
    """在空 app 上装流量泵探针, 取 /__harness__/traffic_stream 的 endpoint 直调(不起服务)。"""
    app = FastAPI()
    _load_script("ui_harness")._install_traffic_stream_probe(app, mgr)
    for route in app.router.routes:
        if getattr(route, "path", None) == "/__harness__/traffic_stream":
            return route.endpoint
    raise AssertionError("探针路由 /__harness__/traffic_stream 未注册")


def _start(endpoint, si: float = 0.1, **kw) -> dict:
    """开泵(si 缺省取端点下限 0.1: 泵首帧立即发, 不靠长等待)。"""
    body = endpoint(mode="start", scope=_TORRENT, si=si, t0=1700000000.0, **kw)
    assert body.get("ok"), body
    return body


def _join_pump(timeout: float = 5.0) -> None:
    """等本进程的泵线程(harness-traffic-pump)退出: 枚举里找不到 = 已退出。"""
    for th in threading.enumerate():
        if th.name == "harness-traffic-pump":
            th.join(timeout)
            assert not th.is_alive(), "泵线程限时内未退出"


# 单测层反向验证(2026-12-06, 评审 r2 F12): 把 _pump_loop 调用点临时改回内联单点 dict(绕过
# _pump_frame)只跑本文件 —— 三条真泵用例全红、其余七条绿, 报错直接带 status 全文, 如
# 「AssertionError: 泵未发出帧, 末次 status = {..., 'pushed': 1, 'last_hit': -1, 'last_err':
# "AttributeError: 'str' object has no attribute 'get'", ...}」; 仓外备份还原(sha256 核对)后转绿。
def _take_frame(endpoint, q) -> dict:
    """取泵发来的一帧; 取不到时不表现成「等帧超时」(裸 queue.Empty), 而是带桩 status 全文
    (含 last_hit / last_err)报错 —— 泵在调用点发坏载荷时病因直接进报错。"""
    try:
        return q.get(timeout=5)
    except queue.Empty:
        raise AssertionError(f"泵未发出帧, 末次 status = {endpoint()}") from None


def _js_function_src(src: str, name: str) -> str:
    """取 mjs 里 `function <name>(` 声明起到下一个函数声明前的源码段(正则定位, 对空白与
    换行宽容, 不钉排版)。"""
    m = re.search(rf"\bfunction\s+{name}\s*\(", src)
    assert m, f"{_GUARD_MJS} 里找不到函数 {name}: {_GUARD_WIRING_HINT}"
    nxt = re.search(r"\n[ \t]*(?:export\s+)?(?:async\s+)?function\s+\w+\s*\(", src[m.end():])
    return src[m.start():m.end() + nxt.start() if nxt else len(src)]


def _js_code(src: str) -> str:
    """剥掉 /* ... */ 块注释(含 JSDoc)后的源码, 交 _js_function_src 切函数段: 行首锚识别不了
    块注释体里行首无 * 的裸写行(/* 换行后直接写 await ...), 匹配前先剥, 注释里的同形文本一律
    不算接线。注释起点带否定后顾(评审 r2 F9): 紧邻引号 / 反引号 / 词字符的 /* 属字面量或
    表达式(如同目录 spec 里的 glob 串 '**/api/traffic/qb/torrent/*'), 不是注释, 不剥 —— 否则
    会从串内一路剥到下一个 */, 把中间的真调用吃掉, 表现成「守卫接线被改」的假红。
    已知局限(评审 r3 F13 / r1 F4): 否定后顾只豁免上列三类前导, 串内前导是空格或标点的 /*
    (如 glob 串里跟在 * 后面的 **/*)仍会被当注释起点, 其后再遇到 */ 就一路剥掉 —— 剥注释只
    引入假红(被剥掉的是真码); 未剥的词字符前导真注释(foo/* ... */)则可能引入漏红 —— 真调用
    删掉、注释里留同形调用时行首锚仍会命中。守卫只读 traffic-stream.mjs, 其中 /* 全是真注释
    起点, 现文件无此形态, 两类局限都不误判。"""
    return re.sub(r"(?<![\w'\"`])/\*.*?\*/", "", src, flags=re.S)


@pytest.mark.parametrize("scope", _SCOPES)
def test_pump_frame_points_pass_abs_points(scope):
    frame = _frame(scope)
    assert list(frame) == [scope], "载荷顶层键 = scope 本身(发布点按 scope 直取系列点列)"
    assert StreamMixin._abs_points(frame[scope]) == [_POINT]


@pytest.mark.parametrize("scope", _SCOPES)
def test_pump_frame_consumed_by_publish_traffic_batch(tmp_path, scope):
    mgr = _mgr(tmp_path)
    q = mgr.web.subscribe_traffic_stream(scope)
    assert mgr.web.publish_traffic_batch(_frame(scope)) == 1, "送达的订阅队列数"
    evt = q.get_nowait()
    assert evt["scope"] == scope
    assert evt["seq"] == 1
    assert evt["points"] == [_POINT]


def test_pump_frame_without_subscribers_hits_zero(tmp_path):
    mgr = _mgr(tmp_path)
    assert mgr.web.publish_traffic_batch(_frame(_TORRENT)) == 0, "零订阅者: 零派发零占号, 不抛"


def test_pump_loop_frame_reaches_subscriber(tmp_path):
    """调用边: 泵线程真发出的载荷 = _pump_frame 产物(在调用点回退成单点 dict 即红)。"""
    mgr = _mgr(tmp_path)
    q = mgr.web.subscribe_traffic_stream(_TORRENT)
    endpoint = _pump_endpoint(mgr)
    _start(endpoint, steps=1)
    evt = _take_frame(endpoint, q)
    assert (evt["scope"], evt["seq"], evt["points"]) == (_TORRENT, 1, [_POINT])
    _join_pump()


def test_pump_status_keeps_self_stopped_pump_until_stop(tmp_path):
    """自停靠档: steps 采满后 status 仍回末泵字段(running=False); 显式 stop 清档回旧形状。"""
    mgr = _mgr(tmp_path)
    q = mgr.web.subscribe_traffic_stream(_TORRENT)
    endpoint = _pump_endpoint(mgr)
    assert endpoint() == {"running": False}
    _start(endpoint, steps=1)
    assert _take_frame(endpoint, q)["points"] == [_POINT]
    _join_pump()
    st = endpoint()
    assert (st["running"], st["pushed"], st["last_hit"], st["last_err"]) == (False, 1, 1, "")
    assert endpoint(mode="stop") == {"running": False}
    assert endpoint() == {"running": False}


def test_pump_loop_records_publish_failure_then_clears(tmp_path, monkeypatch):
    """失败路径: publish 抛异常 -> last_hit = -1 且 last_err 带「类型: 消息」; 恢复后下一帧清空。"""
    mgr = _mgr(tmp_path)
    q = mgr.web.subscribe_traffic_stream(_TORRENT)
    endpoint = _pump_endpoint(mgr)
    real_publish = mgr.web.publish_traffic_batch
    release = threading.Event()  # 压住第 2 帧: 等测试读完第 1 帧的失败状态再放行
    calls = []

    def flaky(batch):
        calls.append(batch)
        if len(calls) == 1:
            raise RuntimeError("boom")
        release.wait(5)
        return real_publish(batch)

    monkeypatch.setattr(mgr.web, "publish_traffic_batch", flaky)
    _start(endpoint, si=0.25, steps=2)  # si 取可精确表示的值: 第 2 帧 t = t0 + si 无浮点尾差
    assert wait_until(lambda: endpoint().get("pushed", 0) >= 1), "第 1 帧未提交"
    st = endpoint()
    assert (st["pushed"], st["last_hit"]) == (1, -1)
    assert st["last_err"].startswith("RuntimeError: ")
    release.set()
    assert _take_frame(endpoint, q)["points"] == [{"t": 1700000000.25, "dl": 2000, "up": 1000}]  # 第 2 帧
    _join_pump()
    st = endpoint()
    assert (st["running"], st["pushed"], st["last_hit"], st["last_err"]) == (False, 2, 1, "")
    assert len(calls) == 2


def test_e2e_pump_guard_wiring_pinned():
    """静态接线(评审 r2 F13; issue 26-12-06-0302 加零命中分支): e2e 开泵守卫的红路径证据
    只在注释里, 这里把「pumpStart 必经守卫」与守卫两条判据的字段名钉住 —— 接线被拿掉或
    字段名写错, 14 个开泵点会静默失守。行首锚 + re.M + 先剥块注释(F14): 被注释掉的真调用
    (行首 //、JSDoc 带 *、块注释体裸写)一律不算接线 —— 旧写法直接匹配原始文本, 注释掉
    await 那行断言仍绿, 只防删行; 行尾 // 说明与尾逗号不碍事(不以 $ 收尾)。"""
    src = _js_code(_read(_GUARD_MJS))
    # 匹配的必须是行首(缩进之后)的真调用, 注释里的同形文本不算; 不以 $ 收尾: 属性行加行尾
    # 注释仍是真调用, 不该红
    call_re = r"^[ \t]*await\s+assertPumpFirstFrameLanded\s*\(\s*request\s*,\s*cfg\s*\)\s*;"
    guard_if_re = r"^[ \t]*if\s*\(\s*st\s*\.\s*last_hit\s*===\s*-1\s*\)"
    zero_hit_if_re = (r"^[ \t]*if\s*\(\s*st\s*\.\s*scope_subs\s*>\s*0\s*&&\s*"
                      r"st\s*\.\s*last_hit\s*===\s*0\s*\)")
    err_field_re = r"^[ \t]*last_err\s*:\s*st\s*\.\s*last_err\b"
    assert re.search(call_re, _js_function_src(src, "pumpStart"), re.M), _GUARD_WIRING_HINT
    guard = _js_function_src(src, "assertPumpFirstFrameLanded")
    assert re.search(guard_if_re, guard, re.M), _GUARD_WIRING_HINT
    assert re.search(zero_hit_if_re, guard, re.M), _GUARD_WIRING_HINT
    assert re.search(err_field_re, guard, re.M), _GUARD_WIRING_HINT


def test_pump_frame_red_single_point_dict():
    """characterization(评审 r1 F9): 钉的是生产私有函数 _abs_points 对畸形输入「会上抛」的
    现状, 不是契约。issue 26-12-06-0302 只改 publish 层(按 scope 吞掉畸形系列), _abs_points
    未动 -> 本条保留; 畸形载荷的上抛信号在 publish 层被吞成 last_hit = 0, e2e 开泵守卫
    (tests/e2e/lib/traffic-stream.mjs assertPumpFirstFrameLanded)已同步加「有订阅者零命中」
    判据(见 test_e2e_pump_guard_wiring_pinned)。改了 _abs_points 才需改断言或删本条。"""
    legacy = {  # F2 前泵的旧写法: scope 下直接挂单点 dict
        _TORRENT: {
            "t": 1700000000.0,
            "dl": 2000,
            "up": 1000
        },
    }
    with pytest.raises(AttributeError):
        StreamMixin._abs_points(legacy[_TORRENT])


def test_pump_status_reports_scope_subs(tmp_path):
    """桩 status 带出 per-scope 订阅数(issue 26-12-06-0302 守卫判据数据面): 本泵 scope
    订阅数随订阅/退订增减, 与全 scope 总数 subs 分开报 —— 守卫不能拿 subs 代替 scope_subs。"""
    mgr = _mgr(tmp_path)
    endpoint = _pump_endpoint(mgr)
    q = mgr.web.subscribe_traffic_stream(_TORRENT)
    _start(endpoint, steps=1)
    assert _take_frame(endpoint, q)["points"] == [_POINT]
    _join_pump()
    st = endpoint()
    assert st["scope_subs"] == 1, "本泵 scope 一个订阅者"
    assert st["subs"] == 1, "全 scope 总数此刻同为 1"
    # 另一个 scope 订阅: subs 变 2, 本泵 scope_subs 仍 1(证明两者分开报)
    q2 = mgr.web.subscribe_traffic_stream("global")
    assert endpoint()["scope_subs"] == 1
    assert endpoint()["subs"] == 2
    mgr.web.unsubscribe_traffic_stream(_TORRENT, q)
    assert endpoint()["scope_subs"] == 0, "本泵 scope 退订归零"
    assert endpoint()["subs"] == 1
    mgr.web.unsubscribe_traffic_stream("global", q2)


def test_pump_malformed_payload_last_hit_zero(tmp_path, monkeypatch):
    """issue 26-12-06-0302 信号 B: publish 按 scope 吞掉畸形系列后, 泵发单点 dict 不再得到
    last_hit = -1, 而是 last_hit = 0 且 scope_subs > 0(有订阅者零命中); last_err 空串,
    pushed 照常自增 —— 对应 e2e 守卫新判据 st.scope_subs > 0 && st.last_hit === 0。"""
    mgr = _mgr(tmp_path)
    q = mgr.web.subscribe_traffic_stream(_TORRENT)
    endpoint = _pump_endpoint(mgr)
    # 桩侧把 _pump_frame 临时回退成 F2 前的单点 dict 形态(本测试内 monkeypatch, 不改文件)
    harness = _load_script("ui_harness")
    monkeypatch.setattr(
        harness,
        "_pump_frame",
        lambda scope, t, dl, up: {scope: {
            "t": t,
            "dl": dl,
            "up": up
        }},
    )
    _start(endpoint, steps=1)
    _join_pump()
    assert not q.qsize(), "畸形帧被 publish 吞掉, 订阅队列无帧"
    st = endpoint()
    assert st["pushed"] == 1, "泵照常记一拍"
    assert st["last_hit"] == 0 and st["scope_subs"] == 1, "有订阅者零命中(不再 -1)"
    assert st["last_err"] == "", "publish 未上抛, last_err 空"
