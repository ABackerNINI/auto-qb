"""test_hr_discovery 测试计划: 发现服务 + 实例注册表 + 配对码(计划 26-10-14-1241 S2/S3/S6)

分四层:
1. 候选表与注册表(纯逻辑/文件): 连号候选与 65535 截断 / upsert+TTL 过滤 / 写路径剪枝超龄条目
   (死实例不永久堆积, 边界与 alive 同判据) / 缺文件与坏文件容忍 / **读侧瞬时拒绝**(退避重试
   成功; 重试耗尽 = 「读不到 ≠ 空表」: upsert 本轮不写以免覆盖别家条目, alive 当空列表) /
   测试期路径隔离守阵
   (runtime 的注册表路径必须被 conftest 重定向到临时目录, 不许写用户真实 app-data);
2. 发现路由(纯逻辑): origin 门 403 / OPTIONS / 404 / 配对三门(缺=pairing_required,
   错=pairing_invalid, 对=200+no-store) / auto 生效分叉(回环免码, 非回环强制) / 凭证等价形态 /
   聚合与 TTL / 0.0.0.0 的 Host 头替换(只影响响应文本);
3. 生命周期(真绑定): 候选先绑先得(首位被占 ⇒ 实绑次位) / 三候选全占 ⇒ start False 不抛 +
   后台退避重试接管(占用者退出后一个周期内) / stop 幂等;
4. 配对码族 + runtime 接线: 展示码跨重启稳定 / 密钥文件生成与复用 / 删除即吊销 / 每来源
   失败计数超阈临时静默(C3) / runtime 构造与启动发现 / discovery_port=0 关闭 / 监听身份
   覆盖 host/discovery_port/pairing / 非回环 auto 的展示码 INFO 与发现门全流程 / 发现绑定
   失败不影响数据端点 / L0 热重载不重建发现对象。
5. 心跳与退避循环(P0-T0.6): _heartbeat_once 登记 + registry 异常只记 ERROR 不上抛 /
   心跳循环跑至 stop; _retry_loop 连续失败退避翻倍 + stop 叫停干净退出。

真绑定用例一律用**动态空闲端口**当候选表基底 —— 全量并行(-n 8)下固定 18788 会被其它
worker 的同族用例占住, 候选轮换是特性而非碰撞。

## 测试计划(每个测试函数一条)

- test_candidates_consecutive_and_cap
- test_channel_entry_name_fallback_and_label: channel_entry_name 纯函数面(26-11-10-0515 S3/D7): 显式 name 优先 / 空(含纯空白串)回落 data_dir 目录名(剥尾分隔符, 根目录防御弧)
- test_two_clone_heartbeat_labels_distinct_or_explicit: 两 clone 场景(26-11-10-0515 S3 验收): 不同 data_dir 均空标签 -> 心跳后登记簿 name = 各自目录名(互异); 显式标签 -> 心跳写配置值; 发现响应字段集 {id, name, endpoint, token} 零变化
- test_default_registry_path_platform_shape
- test_registry_per_clone_files_mutually_invisible
- test_discover_aggregates_and_filters
- test_heartbeat_loop_runs_until_stopped
- test_heartbeat_once_registers_and_survives_registry_failure
- test_hr_registry_path_is_isolated_from_real_file
- test_pairing_auto_branches_by_host
- test_pairing_display_code_shape_and_stability
- test_pairing_flood_limit_silences_per_source
- test_pairing_gate_three_ways
- test_pairing_non_ascii_header_falls_401: 非 ASCII 配对码头值双侧 UTF-8 编码后比较, 不匹配落 401(不再 TypeError 走异常面, issue 26-11-08-0827)
- test_registry_prunes_expired_on_upsert
- test_registry_read_retries_transient_denial
- test_registry_read_transient_denial_is_not_empty_table
- test_registry_tolerates_missing_and_corrupt
- test_registry_upsert_and_ttl
- test_resolve_pairing_secret_creates_once
- test_retry_loop_backoff_and_stop_exit
- test_revocation_by_deleting_file
- test_route_options_preflight_and_404
- test_route_origin_gate_403
- test_runtime_builds_and_starts_discovery
- test_runtime_discovery_bind_failure_keeps_data_endpoint
- test_runtime_discovery_disabled_when_port_zero
- test_runtime_identity_covers_new_keys
- test_runtime_l0_rebuild_keeps_discovery
- test_runtime_non_loopback_pairing_full_flow
- test_start_all_busy_returns_false_and_retries
- test_start_binds_first_free_candidate
- test_startup_log_separates_endpoint_url: 发现端点启动日志的 URL 后必须有空白(编辑器点击不吞括号)
- test_stop_is_idempotent_and_releases
- test_wildcard_host_uses_request_host

### 覆盖率第三轮 T1b: hr/discovery 长尾分支
- test_default_registry_path_posix_shape: 类 Unix 分支(XDG_DATA_HOME 优先 / 缺省 ~/.local/share)
- test_hostport_parsing_units: _host_of_hostport 的 IPv6 括号两弧 + _replace_url_host 非法形态早退
- test_pairing_gate_with_empty_secret_never_passes: 密钥未生成 = 永不通过(_pairing_ok 防御弧)
- test_registry_unrecoverable_os_error_is_empty_table: 非拒绝类 OSError 当空表(不抛, 只记 WARNING)
- test_retry_loop_exits_immediately_when_stop_preset: stop 预置 ⇒ while 即假, 一次绑定尝试都不做
- test_status_snapshot_reports_listening_and_candidates: 自检快照(未监听 note / 监听态字段)
"""
import builtins
import hashlib
import json
import logging
import os
import pytest
import re
import socket
import time

from auto_qb.hr.channel import pairing_display_code, pairing_needed, resolve_pairing_secret
from auto_qb.hr.discovery import (
    API_DISCOVER,
    PAIRING_HEADER,
    INSTANCE_TTL_S,
    REGISTRY_READ_ATTEMPTS,
    HrDiscoveryServer,
    InstanceRegistry,
    default_registry_path,
    discovery_candidates,
)
from auto_qb.hr.runtime import HrRuntime
from test_hr_runtime import _FakeManager, make_config

ORIGIN = "chrome-extension://" + "a" * 32
TK = "t" * 48  # 测试用数据端点密钥(字面量本身无意义, 只验聚合透传)
SC = "s" * 48  # 测试用配对密钥(同上; 真生成路径由 runtime 用例走 resolve_pairing_secret)

from _test_ports import free_port as _free_port  # noqa: E402  端口单点(防散落守卫: tests/unit/test_free_port.py)
from _test_ports import hold_run as _hold_run  # noqa: E402  连号候选段单点(整段自验, 见 issue 26-11-06-0330)
from helpers import capture_logs
from clock import wait_until  # noqa: E402  条件轮询单点(禁裸 time.sleep 睡等: tests/clock.py)


def _simulate_read_denial(monkeypatch, path, *, times=None):
    """把对 `path` 的 `open()` 前 `times` 次(默认无限次)伪造成 Windows 的瞬时拒绝(WinError 5)

    复现读侧的竞态: 写者的替换事务窗口内, 读者的 `open()` 被瞬时拒绝(Python 的 open 不含
    FILE_SHARE_DELETE)。只拦**目标文件**、且只拦 `builtins.open`(discovery 的读取走的正是它) ——
    其余路径与 `Path.read_text`(走 io.open)原样放行, 断言侧读文件因此不受影响。返回逐次记下的
    拒绝列表(供断言重试次数)。S3 收敛后不再把退避 sleep 置空(那要经模块 time 名 patch
    stdlib): 读侧重试退避 REGISTRY_READ_RETRY_DELAY_S=0.05s x 重试次数真实发生, 总量毫秒级。
    """
    real_open = builtins.open
    target = os.path.abspath(str(path))
    denials = []
    left = {"n": times}

    def denied(file, *args, **kwargs):
        if os.path.abspath(str(file)) == target and (left["n"] is None or left["n"] > 0):
            if left["n"] is not None:
                left["n"] -= 1
            denials.append(str(file))
            raise PermissionError(13, "拒绝访问", str(file))
        return real_open(file, *args, **kwargs)

    monkeypatch.setattr(builtins, "open", denied)
    return denials


def make_discovery(**overrides):
    """构造被测发现服务(默认: 回环 + 随机端口基底 + on 配对 + 密钥已注入)"""
    params = dict(
        host="127.0.0.1",
        port=_free_port(),
        entry_id="e" * 12,
        entry_name="inst-1",
        endpoint_fn=lambda: "http://127.0.0.1:51000",
        token=TK,
        registry=None,
        pairing="on",
        pairing_secret=SC,
        extension_id="",
    )
    params.update(overrides)
    return HrDiscoveryServer(**params)


def _get(srv, headers, path=API_DISCOVER):
    return srv.route("GET", path, headers)


# ---------- 1. 候选表与注册表 ----------


def test_candidates_consecutive_and_cap():
    assert discovery_candidates(18788) == [18788, 18789, 18790, 18791, 18792, 18793, 18794, 18795]
    assert discovery_candidates(65534) == [65534, 65535], "上限 65535 截断"
    assert discovery_candidates(65535) == [65535]
    assert discovery_candidates(0) == [], "0 = 关闭发现, 不产生候选(运行期不会走到, 防御性)"


def test_registry_upsert_and_ttl(tmp_path):
    reg = InstanceRegistry(str(tmp_path / "instances.json"))
    now = 1000.0
    reg.upsert(entry_id="a" * 12, name="one", endpoint="http://127.0.0.1:1", token="k1", ts=now)
    reg.upsert(entry_id="b" * 12, name="two", endpoint="http://127.0.0.1:2", token="k2", ts=now - 10)
    got = reg.alive(ttl=INSTANCE_TTL_S, now=now)
    assert [e["id"] for e in got] == ["a" * 12, "b" * 12], "两条都活着"
    # 同 id 再登记 = 覆盖(upsert), 不出双条; 续写条目追加在表尾(顺序即文件序)
    reg.upsert(entry_id="a" * 12, name="one", endpoint="http://127.0.0.1:11", token="k1", ts=now)
    got = reg.alive(ttl=INSTANCE_TTL_S, now=now)
    assert [e["endpoint"] for e in got] == ["http://127.0.0.1:2", "http://127.0.0.1:11"]
    # TTL 过滤: 超龄条目消失(b 落在 now-10, 5s 窗口外)
    assert [e["id"] for e in reg.alive(ttl=5.0, now=now)] == ["a" * 12]
    # 残条目(缺 token / 坏 ts)剔除, 不给扩展半条
    raw = json.loads((tmp_path / "instances.json").read_text(encoding="utf-8"))
    raw.append({"id": "c" * 12, "name": "bad", "endpoint": "http://x:3", "token": "", "ts": now})
    raw.append({"id": "d" * 12, "name": "bad2", "endpoint": "http://x:4", "token": "k", "ts": "最近"})
    (tmp_path / "instances.json").write_text(json.dumps(raw), encoding="utf-8")
    assert [e["id"]
            for e in reg.alive(ttl=INSTANCE_TTL_S, now=now)] == ["b" * 12, "a" * 12], "顺序 = 文件序(a 上次 upsert 追加到表尾)"


def test_registry_tolerates_missing_and_corrupt(tmp_path):
    reg = InstanceRegistry(str(tmp_path / "none.json"))
    assert reg.alive(ttl=INSTANCE_TTL_S, now=1.0) == [], "缺文件当空"
    (tmp_path / "none.json").write_text("{oops", encoding="utf-8")
    assert reg.alive(ttl=INSTANCE_TTL_S, now=1.0) == [], "坏 JSON 当空不抛"
    (tmp_path / "none.json").write_text('{"a": 1}', encoding="utf-8")
    assert reg.alive(ttl=INSTANCE_TTL_S, now=1.0) == [], "非列表形态当空"
    # 写路径自愈: upsert 一次后文件恢复合法列表
    reg.upsert(entry_id="a" * 12, name="n", endpoint="http://x:1", token="k", ts=1.0)
    data = json.loads((tmp_path / "none.json").read_text(encoding="utf-8"))
    assert [e["id"] for e in data] == ["a" * 12]


def test_registry_read_transient_denial_is_not_empty_table(tmp_path, monkeypatch):
    """读侧瞬时拒绝(重试耗尽)按「**读不到**」处理 —— 绝不等于「空表」

    坑档 platform-fs「Windows 原子写与并发读者的双向瞬时拒绝」要求读侧失败要重试, 不要当内容
    损坏; 本用例钉住更进一步的一条: 重试耗尽后仍读不到时, upsert **本轮不写** —— 拿不到别家
    条目却写回只含自己的表, 等于静默抹掉其它实例(要等对端 30s 心跳才回来)。只读面(alive)当空
    列表, 一次空响应比中断发现安全(2026-10-16 心跳实报的同族写侧失败)。
    """
    p = tmp_path / "instances.json"
    reg = InstanceRegistry(str(p))
    now = 1000.0
    reg.upsert(entry_id="other" * 4, name="other", endpoint="http://127.0.0.1:1", token="k1", ts=now)
    before = p.read_text(encoding="utf-8")

    denials = _simulate_read_denial(monkeypatch, p)
    with pytest.raises(RuntimeError):
        reg.upsert(entry_id="self" * 3, name="self", endpoint="http://127.0.0.1:2", token="k2", ts=now)
    assert len(denials) == REGISTRY_READ_ATTEMPTS, "读被拒必须退避重试(次数按单点常量)"
    assert p.read_text(encoding="utf-8") == before, "读不到时绝不写回(否则抹掉别家条目)"
    assert reg.alive(ttl=INSTANCE_TTL_S, now=now) == [], "只读面当空列表, 不抛错"


def test_registry_read_retries_transient_denial(tmp_path, monkeypatch):
    """读侧退避重试: 首次被拒(写者正持目标文件)后重试成功, 不误判为损坏/空表"""
    p = tmp_path / "instances.json"
    reg = InstanceRegistry(str(p))
    now = 1000.0
    reg.upsert(entry_id="a" * 12, name="one", endpoint="http://127.0.0.1:1", token="k1", ts=now)

    denials = _simulate_read_denial(monkeypatch, p, times=1)
    assert [e["id"] for e in reg.alive(ttl=INSTANCE_TTL_S, now=now)] == ["a" * 12], "退避重试后照常读到"
    assert len(denials) == 1, "只被拒一次, 第二次必须真的读"


def test_default_registry_path_platform_shape():
    entry_id = "ab12cd34ef56"
    p = default_registry_path(entry_id)
    assert os.path.basename(p) == f"{entry_id}.json", "登记簿文件名 = <entry_id>.json(计划 26-11-10-0515 S1 按 clone 拆分)"
    assert os.path.basename(p) != "instances.json", "旧共享文件名不再是任何派生结果(遗留不读不删不迁移)"
    assert "auto-qb-hr" in p


def test_registry_prunes_expired_on_upsert(tmp_path):
    """写路径剪枝(2026-10-16 用户实报「发现产生很多无关条目」的成因之一)

    只读时过滤(alive)不够: 死实例只是「看不见」, 文件仍无界增长(实报时累积到 684 条),
    且每次心跳都要整份读 + 整份写。upsert 顺手剪掉超龄条目, 边界与 alive 用同一条判据。
    """
    reg = InstanceRegistry(str(tmp_path / "instances.json"))
    now = 1000.0
    reg.upsert(entry_id="old" * 4, name="dead", endpoint="http://127.0.0.1:1", token="k1", ts=now - INSTANCE_TTL_S - 1)
    assert reg.alive(ttl=INSTANCE_TTL_S, now=now) == [], "超龄条目读时本就看不见"
    reg.upsert(entry_id="new" * 4, name="live", endpoint="http://127.0.0.1:2", token="k2", ts=now)
    raw = json.loads((tmp_path / "instances.json").read_text(encoding="utf-8"))
    assert [e["id"] for e in raw] == ["new" * 4], "写路径把它从文件里剪掉了(不只是读时过滤)"
    # 边界: 恰好等于 TTL 的条目仍在窗口内(与 alive 同判据, 不许差一)
    reg.upsert(entry_id="edge" * 3, name="edge", endpoint="http://127.0.0.1:3", token="k3", ts=now - INSTANCE_TTL_S)
    assert [e["id"] for e in reg.alive(ttl=INSTANCE_TTL_S, now=now)] == ["new" * 4, "edge" * 3]


def test_hr_registry_path_is_isolated_from_real_file(_isolated_hr_registry):
    """守阵: 测试期 runtime 用的注册表路径必须被 conftest 重定向到临时目录

    !为什么: 真实注册表在用户 `%LOCALAPPDATA%/auto-qb-hr/instances.json` 且**无界增长** ——
    条目 id 是 `sha1(data_dir)[:12]` 而测试的 data_dir 是每例唯一的 tmp_path ⇒ 每个用例都算
    「一个全新实例」, 实测跑一次 test_hr_runtime.py 就往真实文件追加 24 条死条目; 累积后被扩展
    「立即发现」整批采纳(列表全是无关实例、主实例指向死端口)。本守阵钉住「测试永不写真实注册表」
    这条纪律 —— 删掉或改坏 conftest 的 `_isolated_hr_registry` 夹具, 它就会红。
    """
    import auto_qb.hr.runtime as hr_runtime

    from auto_qb.hr.discovery import default_registry_path as real_path

    assert hr_runtime.default_registry_path("0" * 12) == _isolated_hr_registry
    assert _isolated_hr_registry != real_path("0" * 12), "临时路径不得与真实 app-data 路径重合"


def test_registry_per_clone_files_mutually_invisible(tmp_path, monkeypatch):
    """登记簿按 clone 物理拆分(计划 26-11-10-0515 S1/D3): 不同 data_dir 的 registry 各自读写各自文件

    !隔离是**文件层面的物理事实**, 不是代码里一道需被遵守的过滤: entry_id = sha1(data_dir)[:12]
    派生 per-clone 文件后, 两个 registry(不同 data_dir)互不可见 —— 一方的条目物理上不在另一方的
    文件里, 发现响应也随之天然只含本 clone 条目。旧共享文件名 instances.json 不再可派生。
    """
    import auto_qb.hr.discovery as discovery_mod

    # 平台分支钉到 win32 + LOCALAPPDATA 指向临时目录: 走真实 default_registry_path 派生,
    # 但底座落在 tmp(绝不写用户真实 app-data)
    monkeypatch.setattr(discovery_mod.sys, "platform", "win32")
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    data_dir_a, data_dir_b = str(tmp_path / "clone-a"), str(tmp_path / "clone-b")
    id_a = hashlib.sha1(data_dir_a.encode("utf-8")).hexdigest()[:12]
    id_b = hashlib.sha1(data_dir_b.encode("utf-8")).hexdigest()[:12]
    path_a, path_b = default_registry_path(id_a), default_registry_path(id_b)
    assert os.path.basename(path_a) == f"{id_a}.json" and os.path.basename(path_b) == f"{id_b}.json"
    assert path_a != path_b, "不同 data_dir 派生不同文件"
    assert all(os.path.basename(p) != "instances.json" for p in (path_a, path_b))

    now = 1000.0
    reg_a, reg_b = InstanceRegistry(path_a), InstanceRegistry(path_b)
    reg_a.upsert(entry_id=id_a, name="clone-a", endpoint="http://127.0.0.1:1", token="k1", ts=now)
    reg_b.upsert(entry_id=id_b, name="clone-b", endpoint="http://127.0.0.1:2", token="k2", ts=now)

    assert [e["id"] for e in reg_a.alive(ttl=INSTANCE_TTL_S, now=now)] == [id_a], "a 只看得见自己"
    assert [e["id"] for e in reg_b.alive(ttl=INSTANCE_TTL_S, now=now)] == [id_b], "b 只看得见自己"
    raw_a = json.loads((tmp_path / "auto-qb-hr" / f"{id_a}.json").read_text(encoding="utf-8"))
    raw_b = json.loads((tmp_path / "auto-qb-hr" / f"{id_b}.json").read_text(encoding="utf-8"))
    assert [e["id"] for e in raw_a] == [id_a] and [e["id"] for e in raw_b] == [id_b], "文件层面物理隔离"

    # 发现响应同理: 两台发现服务各自聚合自己的登记簿, 响应互不含对方条目
    # (聚合走真实时钟的 TTL 过滤 ⇒ 条目 ts 用真实时刻再刷一轮心跳, upsert 同 id 覆盖)
    now_real = time.time()
    reg_a.upsert(entry_id=id_a, name="clone-a", endpoint="http://127.0.0.1:1", token="k1", ts=now_real)
    reg_b.upsert(entry_id=id_b, name="clone-b", endpoint="http://127.0.0.1:2", token="k2", ts=now_real)
    srv_a = make_discovery(registry=reg_a, entry_id=id_a, pairing="off")
    srv_b = make_discovery(registry=reg_b, entry_id=id_b, pairing="off")
    for srv, own_id, other_id in ((srv_a, id_a, id_b), (srv_b, id_b, id_a)):
        _status, _h, body = _get(srv, {"Origin": ORIGIN})
        ids = [e["id"] for e in json.loads(body)["instances"]]
        assert ids == [own_id], f"发现响应只含本 clone 条目: {ids}(不得出现 {other_id})"


# ---------- 2. 发现路由 ----------


def test_route_origin_gate_403():
    srv = make_discovery()
    status, headers, body = _get(srv, {"Origin": "https://evil.example"})
    assert status == 403 and b"origin not allowed" in body
    assert "Access-Control-Allow-Origin" not in headers
    status, _h, _b = _get(srv, {"Origin": "chrome-extension://" + "b" * 32})
    assert status == 401, "其它扩展 origin 过 origin 门(未配 extension_id), 落到配对门"


def test_route_options_preflight_and_404():
    srv = make_discovery()
    status, headers, body = srv.route("OPTIONS", API_DISCOVER, {"Origin": ORIGIN})
    assert status == 204 and body == b""
    assert PAIRING_HEADER in headers["Access-Control-Allow-Headers"]
    assert headers["Access-Control-Allow-Origin"] == ORIGIN
    # 预检不要求配对码(浏览器预检不带自定义头)
    assert status == 204
    # 门序(计划 §04 S2): origin 门 -> 配对门 -> discover; 配对门作用于 discover 之外的路径
    status, _h, body = srv.route("POST", API_DISCOVER, {}, b"{}")
    assert status == 401 and json.loads(body) == {"error": "pairing_required"}, "配对门先于 404"
    status, _h, body = srv.route("POST", API_DISCOVER, {PAIRING_HEADER: pairing_display_code(SC)}, b"{}")
    assert status == 404 and b"not found" in body, "过配对门后非 GET 不受理"
    status, _h, body = _get(srv, {PAIRING_HEADER: pairing_display_code(SC)}, path="/api/hr/other")
    assert status == 404 and b"not found" in body


def test_pairing_gate_three_ways():
    srv = make_discovery()
    code = pairing_display_code(SC)
    # 缺码
    status, headers, body = _get(srv, {"Origin": ORIGIN})
    assert status == 401 and json.loads(body) == {"error": "pairing_required"}
    # 错码
    status, _h, body = _get(srv, {"Origin": ORIGIN, PAIRING_HEADER: "000000"})
    assert status == 401 and json.loads(body) == {"error": "pairing_invalid"}
    # 对码(展示码形态): 200 + no-store + 实例数组字段齐全
    status, headers, body = _get(srv, {"Origin": ORIGIN, PAIRING_HEADER: code})
    assert status == 200
    assert headers["Cache-Control"] == "no-store"
    payload = json.loads(body)
    assert payload["instances"] == [], "registry 未注入时给空清单"
    assert "server_time" in payload
    # 对码(凭证形态): 机器比对等价
    from auto_qb.hr.channel import pairing_credential

    status, _h, _b = _get(srv, {"Origin": ORIGIN, PAIRING_HEADER: pairing_credential(SC)})
    assert status == 200, "HMAC 凭证与展示码等价(无额外状态, 同一密钥现导)"


def test_pairing_non_ascii_header_falls_401():
    """非 ASCII 配对码头值: 比较前双侧按 UTF-8 编码, 不匹配落 401(不再 TypeError 走异常面)

    compare_digest 的 str 形态要求双方均为 ASCII; given 来自发现端点的请求头(用户输入),
    含非 ASCII 时旧实现抛 TypeError 进调用方异常兜底面 —— 编码后比较与 server._token_ok
    同款双保险(issue 26-11-08-0827)。展示码/凭证由 HMAC 现导恒为 ASCII, 非 ASCII 头值必然不匹配。
    """
    srv = make_discovery()
    status, _h, body = _get(srv, {"Origin": ORIGIN, PAIRING_HEADER: "配对码abc123"})
    assert status == 401 and json.loads(body) == {"error": "pairing_invalid"}
    status, _h, body = _get(srv, {"Origin": ORIGIN, PAIRING_HEADER: pairing_display_code(SC)})
    assert status == 200, "ASCII 正码照常放行"


def test_pairing_auto_branches_by_host():
    assert pairing_needed("auto", "127.0.0.1") is False
    assert pairing_needed("auto", "::1") is False
    assert pairing_needed("auto", "localhost") is False
    assert pairing_needed("auto", "192.168.1.10") is True
    assert pairing_needed("auto", "10.0.0.5") is True
    assert pairing_needed("auto", "172.16.31.5") is True
    assert pairing_needed("on", "127.0.0.1") is True
    assert pairing_needed("off", "192.168.1.10") is False
    # auto + 回环 ⇒ 免码直通; auto + 私网 ⇒ 401 pairing_required
    loop = make_discovery(pairing="auto")
    assert loop.pairing_required is False
    status, _h, _b = _get(loop, {"Origin": ORIGIN})
    assert status == 200, "同机默认形态(回环 + auto)不需要配对码"
    priv = make_discovery(pairing="auto", host="192.168.1.10")
    status, _h, body = _get(priv, {"Origin": ORIGIN})
    assert status == 401 and json.loads(body) == {"error": "pairing_required"}


def test_discover_aggregates_and_filters(tmp_path):
    reg = InstanceRegistry(str(tmp_path / "instances.json"))
    now = time.time()  # 服务用真实时钟: 条目 ts 必须落真实时刻, TTL 过滤才可判
    reg.upsert(entry_id="a" * 12, name="one", endpoint="http://192.168.1.10:5001", token="k1", ts=now)
    # 过期条目直接落盘(超龄 b)
    raw = json.loads((tmp_path / "instances.json").read_text(encoding="utf-8"))
    raw.append(
        {
            "id": "b" * 12,
            "name": "two",
            "endpoint": "http://192.168.1.10:5002",
            "token": "k2",
            "ts": now - INSTANCE_TTL_S - 1
        }
    )
    (tmp_path / "instances.json").write_text(json.dumps(raw), encoding="utf-8")
    srv = make_discovery(registry=reg, pairing="off")
    status, _h, body = _get(srv, {"Origin": ORIGIN})
    assert status == 200
    payload = json.loads(body)
    assert [e["id"] for e in payload["instances"]] == ["a" * 12], "超 TTL 的条目被过滤"
    assert payload["instances"][0]["token"] == "k1", "token 随发现响应自动分发(免手抄)"


def test_wildcard_host_uses_request_host(tmp_path):
    reg = InstanceRegistry(str(tmp_path / "instances.json"))
    reg.upsert(entry_id="a" * 12, name="one", endpoint="http://192.168.1.10:5001", token="k1", ts=time.time())
    wild = make_discovery(registry=reg, pairing="off", host="0.0.0.0")
    status, _h, body = _get(wild, {"Origin": ORIGIN, "Host": "198.51.100.7:18788"})
    payload = json.loads(body)
    assert payload["instances"][0]["endpoint"] == "http://198.51.100.7:5001", "0.0.0.0 自述按请求 Host 头换主机部分"
    # Host 头缺失 ⇒ 原样返回(只影响响应文本, 不进任何判据)
    _s, _h, body = _get(wild, {"Origin": ORIGIN})
    assert json.loads(body)["instances"][0]["endpoint"] == "http://192.168.1.10:5001"
    specific = make_discovery(registry=reg, pairing="off", host="192.168.1.10")
    _s, _h, body = _get(specific, {"Origin": ORIGIN, "Host": "198.51.100.7:18788"})
    assert json.loads(body)["instances"][0]["endpoint"] == "http://192.168.1.10:5001", "具体 bind 地址优先"


# ---------- 3. 生命周期(真绑定) ----------


def test_start_binds_first_free_candidate():
    # 整段三位先自验(避开 Windows 排除段), 再放回后两位、只留首位占住: 服务必然顺延到次位。
    # 只 hold 首位(base)不够 —— 基址恰好紧邻一段排除区时 base+1/base+2 会同时不可绑, start()
    # 直接返回 False, 那是换了个断言点重演同一假红(评审 major, 2026-11-06)。
    base, holds = _hold_run(3)
    for s in holds[1:]:
        s.close()
    srv = make_discovery(port=base)
    try:
        assert srv.start() is True
        # 不钉死 == base+1: 放回次位到服务真绑之间若被别的 worker 抢走, 顺延到第三位同样是
        # 正确行为(issue 26-11-06-0330 同族)。断言落在「候选表非首位」这个语义上, 而不是具体端口号。
        assert srv.bound_port in discovery_candidates(base)[1:], f"顺延到候选表非首位, 实绑 {srv.bound_port}"
        assert srv.started
    finally:
        srv.stop()
        for s in holds:
            s.close()


def test_startup_log_separates_endpoint_url():
    """启动日志: 发现端点 URL 后必须有空格, 否则 `(候选 ..., 实绑 ...)` 会被吞进 URL"""
    base = _free_port()
    srv = make_discovery(port=base)
    with capture_logs("auto_qb.hr.discovery", level=logging.INFO) as cap:
        assert srv.start() is True
        try:
            line = next(r.getMessage() for r in cap.records if "发现端点已启动" in r.getMessage())
            assert f"http://{srv.host}:{srv.bound_port} (候选" in line, line
        finally:
            srv.stop()


def test_start_all_busy_returns_false_and_retries():
    base, holds = _hold_run(8)  # 连号八位一起占住: 单点整段自验, +1..+7 落排除段/被独占都不进这段
    candidates = discovery_candidates(base)
    assert candidates == [base + i for i in range(8)], "占住的正是候选表八位(连号语义)"
    srv = make_discovery(port=base)
    srv.retry_min_s = 0.05
    srv.retry_max_s = 0.1
    try:
        assert srv.start() is False, "候选全占 ⇒ 不抛、返回 False(数据端点照常的语义)"
        # 不断言「此刻还没 started」(issue 26-11-15-0546): 后台重试线程最早 retry_min_s=0.05s
        # 就能接管翻真, 主线程在这里被停摆 ≥50ms(全量 -n 8 冷启动)就是假红 —— 那是对线程
        # 调度的裸奔断言, 且零信息增量(返回 False 已承载「未同步绑成」语义)。
        holds[0].close()  # 释放首位: 占用者退出
        # 15s 而非 5s: 并行下释放出的首位是动态端口, OS 会把它再分配给别的 worker 的 bind(0),
        # 抢住时长 = 那个用例的服务器存活期, 可能 >5s; 重试线程 0.1s 一拍, 抢住者一退即接管,
        # 加宽只在真失败时多等, 成功路径零代价。
        assert wait_until(lambda: srv.started, timeout=15.0), "后台退避重试在占用者退出后接管(R6 翻转)"
        assert srv.bound_port == base, "接管绑定的正是释放出来的首位"
    finally:
        srv.stop()
        for s in holds:
            s.close()


def test_stop_is_idempotent_and_releases():
    base = _free_port()
    srv = make_discovery(port=base)
    assert srv.start() is True
    bound = srv.bound_port
    assert srv.stop() is True
    assert srv.stop() is True, "幂等"
    assert not srv.started and srv.bound_port == 0
    probe = socket.socket()
    try:
        probe.bind(("127.0.0.1", bound)), "端口已释放(可再次绑定)"
    finally:
        probe.close()


def test_heartbeat_once_registers_and_survives_registry_failure(tmp_path):
    """心跳登记: registry 存在 -> upsert 本实例(endpoint/token/ts); upsert 抛任何异常都只记
    ERROR 不上抛(发现服务不因注册表故障中断; 下一周期自然重试)"""
    reg = InstanceRegistry(str(tmp_path / "instances.json"))
    srv = make_discovery(registry=reg)
    srv._heartbeat_once()
    got = reg.alive(ttl=INSTANCE_TTL_S, now=srv._now())
    assert [e["id"] for e in got] == [srv.entry_id]
    assert got[0]["endpoint"] == "http://127.0.0.1:51000"

    class _Boom(InstanceRegistry):
        def upsert(self, **kw):
            raise RuntimeError("registry on fire")

    srv2 = make_discovery(registry=_Boom(str(tmp_path / "b.json")))
    with _capture_errors("auto_qb.hr.discovery") as errors:
        srv2._heartbeat_once()  # 不得抛
    assert any("心跳失败" in m for m in errors), errors

    # registry=None(未启用注册表的形态): 直接返回, 不碰盘
    srv3 = make_discovery(registry=None)
    srv3._heartbeat_once()


def test_heartbeat_loop_runs_until_stopped(tmp_path, monkeypatch):
    """心跳循环: 未叫停周期跑 _heartbeat_once; stop 置位即退出(有界等待, 不挂线程)"""
    import auto_qb.hr.discovery as discovery_mod

    reg = InstanceRegistry(str(tmp_path / "instances.json"))
    srv = make_discovery(registry=reg)
    monkeypatch.setattr(discovery_mod, "HEARTBEAT_INTERVAL_S", 0.01)
    import threading

    t = threading.Thread(target=srv._heartbeat_loop, daemon=True)
    t.start()
    try:
        assert wait_until(lambda: reg.alive(ttl=INSTANCE_TTL_S, now=srv._now()), timeout=3.0), "心跳循环应登记本实例"
    finally:
        srv._heartbeat_stop.set()
        t.join(timeout=3.0)
        assert not t.is_alive(), "stop 置位后心跳循环必须退出"


def _capture_errors(logger_name):
    """挂模块 logger 的自建 handler 收集 ERROR 记录(pitfalls/testing/log-capture: 禁 root 采集)"""
    return _ErrorCollector(logger_name)


class _ErrorCollector:
    def __init__(self, name):
        self._logger = logging.getLogger(name)
        self.records = []

    def __enter__(self):
        self._handler = _ListHandler(self.records)
        self._old_level, self._old_propagate = self._logger.level, self._logger.propagate
        self._logger.addHandler(self._handler)
        self._logger.setLevel(logging.ERROR)
        self._logger.propagate = False
        return self.records

    def __exit__(self, *exc):
        self._logger.removeHandler(self._handler)
        self._logger.setLevel(self._old_level)
        self._logger.propagate = self._old_propagate
        return False


class _ListHandler(logging.Handler):
    def __init__(self, sink):
        super().__init__()
        self._sink = sink

    def emit(self, record):
        self._sink.append(record.getMessage())


# ---------- 4. 配对码族 + runtime 接线 ----------


def test_pairing_display_code_shape_and_stability():
    code = pairing_display_code(SC)
    assert re.fullmatch(r"\d{6}", code), "6 位十进制"
    assert pairing_display_code(SC) == code, "同密钥跨重启稳定"
    assert pairing_display_code(SC + "x") != code, "不同密钥不同码"


def test_resolve_pairing_secret_creates_once(tmp_path):
    logger = logging.getLogger("probe.pairing")
    first = resolve_pairing_secret(str(tmp_path), logger=logger)
    path = tmp_path / "hr.pairing"
    assert path.exists()
    assert path.read_text(encoding="ascii").strip() == first, "密钥持久化, 重启复用同一值"
    assert resolve_pairing_secret(str(tmp_path), logger=logger) == first


def test_revocation_by_deleting_file(tmp_path):
    logger = logging.getLogger("probe.revoke")
    first = resolve_pairing_secret(str(tmp_path), logger=logger)
    (tmp_path / "hr.pairing").unlink()
    second = resolve_pairing_secret(str(tmp_path), logger=logger)
    assert second != first, "删除文件即吊销: 重新生成新密钥"
    assert pairing_display_code(first) != pairing_display_code(second), "旧展示码一并失效"


def test_pairing_flood_limit_silences_per_source():
    srv = make_discovery()
    with capture_logs("auto_qb.hr.server", level=logging.DEBUG) as cap:
        for _ in range(8):
            _get(srv, {"Origin": ORIGIN, PAIRING_HEADER: "000000"})
        warns = [r for r in cap.records if r.levelno >= logging.WARNING]
        assert len(warns) == 2, [r.getMessage() for r in warns]
        assert "配对失败" in warns[0].getMessage()
        assert "临时静默" in warns[1].getMessage(), "第 6 次起(60s 窗口 5 次上限)转静默, 只报一次"
        cap.records.clear()
        cap.messages.clear()
        _get(srv, {"Origin": ORIGIN, PAIRING_HEADER: "000000"})
        warns2 = [r for r in cap.records if r.levelno >= logging.WARNING]
        assert len(warns2) == 0, "仍在静默窗口内"


def _isolate_registry(monkeypatch, tmp_path) -> None:
    """把 runtime 命名空间的注册表路径单点指到 tmp: 测试不得写真实 app-data 注册表"""
    import auto_qb.hr.runtime as rt

    monkeypatch.setattr(rt, "default_registry_path", lambda entry_id: str(tmp_path / f"{entry_id}.json"))


def test_runtime_builds_and_starts_discovery(tmp_path, monkeypatch):
    _isolate_registry(monkeypatch, tmp_path)
    # 整段三位自验后立即放回: 「候选段可绑」成为前置条件, 防「base 被抢 + 后两位全落排除段 ⇒
    # 发现端点起不来」的残窗(评审 minor, 2026-11-06); 断言侧再容忍单次抢号的顺延。
    base, holds = _hold_run(3)
    for s in holds:
        s.close()
    cfg = make_config(tmp_path, enabled=True, channel=True)
    cfg.hr_check.channel.discovery_port = base
    runtime = HrRuntime(_FakeManager(cfg))
    assert runtime.start() is True
    try:
        assert runtime.discovery is not None and runtime.discovery.started
        # registry 文件必须由与心跳同源的 entry_id 派生(per-clone 拆分的接线一致性, 评审 minor
        # 2026-11-10): 若 runtime 里两处各用一套表达式, 此断言先行红掉, 不等「旧条目成孤儿」才暴露。
        assert os.path.basename(runtime.discovery.registry.path) == f"{runtime.discovery.entry_id}.json"
        # 实绑落在候选表内即可: 基底是"取号那一刻"的空闲端口, 高机载/并行下可能被别的 worker
        # 抢先绑走 ⇒ 顺延 base+1 是**正确行为**(issue 26-11-06-0330 同族); 钉死 == base 才是假红源。
        assert runtime.discovery.bound_port in discovery_candidates(base), \
            f"实绑落在候选表内, 实得 {runtime.discovery.bound_port}(基底 {base})"
        st = runtime.status()
        assert re.fullmatch(r"发现 \d+ · 配对 关 · 数据 \d+", st.channel.note), st.channel.note
        assert str(runtime.discovery.bound_port) in st.channel.note, "note 携带发现实绑端口(C6)"
    finally:
        runtime.stop()
    assert runtime.discovery is None, "stop 一并收掉发现服务"


def test_runtime_discovery_disabled_when_port_zero(tmp_path, monkeypatch):
    _isolate_registry(monkeypatch, tmp_path)
    cfg = make_config(tmp_path, enabled=True, channel=True)
    cfg.hr_check.channel.discovery_port = 0
    runtime = HrRuntime(_FakeManager(cfg))
    runtime.start()
    try:
        assert runtime.discovery is None
        st = runtime.status()
        assert st.channel.note.startswith("发现 关 · 配对 关 · 数据 "), st.channel.note
    finally:
        runtime.stop()


def test_runtime_identity_covers_new_keys(tmp_path):
    cfg = make_config(tmp_path, enabled=True, channel=True)
    ident = HrRuntime._identity(cfg.hr_check)
    cfg.hr_check.channel.host = "192.168.1.10"
    assert HrRuntime._identity(cfg.hr_check) != ident, "host 变 = 监听身份变"
    cfg.hr_check.channel.host = "127.0.0.1"
    cfg.hr_check.channel.discovery_port = 18790
    assert HrRuntime._identity(cfg.hr_check) != ident, "discovery_port 变 = 监听身份变"
    cfg.hr_check.channel.discovery_port = 18788
    cfg.hr_check.channel.pairing = "on"
    assert HrRuntime._identity(cfg.hr_check) != ident, "pairing 变 = 监听身份变"


def test_runtime_non_loopback_pairing_full_flow(tmp_path, monkeypatch):
    _isolate_registry(monkeypatch, tmp_path)
    """非回环 + auto: 密钥按需生成 + 展示码 INFO + 发现门全流程

    !不真绑私网地址: 本机无私网 NIC 时绑定报 10049, 且 sidefx 台账只放行回环绑定 ——
    配对门逻辑与端口绑定解耦, 走 _build()(只建不绑) + route() 纯逻辑; 真机跨机直绑
    归验收判据 V3 的真机步(本机 + LAN 别名)。
    """
    cfg = make_config(tmp_path, enabled=True, channel=True)
    cfg.hr_check.channel.host = "192.168.1.10"
    # 显式给发现端口: make_config 默认 discovery_port=0(发现关, issue 26-10-16-0348),
    # 本用例要的是「发现对象已就绪」—— _build() 只建不绑, 取个空闲基底即可
    cfg.hr_check.channel.discovery_port = _free_port()
    runtime = HrRuntime(_FakeManager(cfg))
    runtime._build()  # 只建不绑: 发现服务与配对密钥在此就绪, 端口尚未监听
    try:
        assert (tmp_path / "hr.pairing").exists(), "非回环 + auto ⇒ 需要配对, 密钥文件此时才生成"
        sec_val = (tmp_path / "hr.pairing").read_text(encoding="ascii").strip()
        code = pairing_display_code(sec_val)
        with capture_logs("auto_qb.hr", level=logging.INFO) as cap:
            runtime._advise_pairing()
        msgs = [r.getMessage() for r in cap.records if "配对已生效" in r.getMessage()]
        assert any(code in m for m in msgs), "启动 INFO 带展示码(S3 展示面)"
        # 发现门全流程: 免码 401 pairing_required -> 对码过门(数据端点未监听 ⇒ 聚合为空, 不撒谎)
        assert runtime.discovery.pairing_required is True
        status, _h, body = runtime.discovery.route("GET", API_DISCOVER, {"Origin": ORIGIN})
        assert status == 401 and json.loads(body) == {"error": "pairing_required"}
        status, _h, body = runtime.discovery.route("GET", API_DISCOVER, {"Origin": ORIGIN, PAIRING_HEADER: code})
        assert status == 200
        assert json.loads(body)["instances"] == []
    finally:
        runtime.stop()


def test_runtime_discovery_bind_failure_keeps_data_endpoint(tmp_path, monkeypatch):
    _isolate_registry(monkeypatch, tmp_path)
    base, holds = _hold_run(8)  # 连号八位整段占住(单点自验, +1..+7 落排除段不进这段)
    cfg = make_config(tmp_path, enabled=True, channel=True)
    cfg.hr_check.channel.discovery_port = base
    runtime = HrRuntime(_FakeManager(cfg))
    try:
        with capture_logs("auto_qb.hr.discovery", level=logging.WARNING) as cap:
            runtime.start()
        try:
            assert runtime.endpoint is not None and runtime.endpoint.started, "发现全占 ⇒ 数据端点照常"
            assert runtime.discovery is not None and not runtime.discovery.started
            assert any("全部被占" in r.getMessage() for r in cap.records), "明确日志(R2)"
            assert runtime.status().channel.note.startswith("发现 关 ·"), "note 如实反映发现不可用"
        finally:
            runtime.stop()
    finally:
        for s in holds:
            s.close()


def test_runtime_l0_rebuild_keeps_discovery(tmp_path, monkeypatch):
    _isolate_registry(monkeypatch, tmp_path)
    base = _free_port()
    cfg = make_config(tmp_path, enabled=True, channel=True)
    cfg.hr_check.channel.discovery_port = base
    runtime = HrRuntime(_FakeManager(cfg))
    runtime.start()
    try:
        before = runtime.discovery
        old = runtime.global_conf
        # 整份换配置对象防短路(issue 26-11-05-0200): hr_site_confs() 返回 trackers 里的同一
        # 对象, 原地改 refresh_interval 会连 service.site_confs 一起改 ⇒ site_confs 比较恒等
        # ⇒ apply 短路, 下面的「不重建发现」断言空转。换整份 trackers 才真走 L0 重建路径。
        fresh = make_config(tmp_path, enabled=True, channel=True, discovery_port=base)
        fresh.trackers["pt.example.com"].hr_check.refresh_interval = 6 * 3600.0
        runtime.config.hr_check = fresh.hr_check
        runtime.config.trackers = fresh.trackers
        runtime.apply(old)
        assert runtime.service.site_confs["pt.example.com"].refresh_interval == 6 * 3600.0, \
            "L0 重建真发生(整份换配置对象防短路)"
        assert runtime.discovery is before, "L0 重建不重建发现对象(监听身份未变)"
        assert runtime.discovery.started
    finally:
        runtime.stop()


def test_retry_loop_backoff_and_stop_exit(monkeypatch):
    """退避循环内部路径(C8): 连续失败 delay 翻倍直至上限; stop 置位时 wait 立即返回并收线"""
    srv = make_discovery()
    srv.retry_min_s = 0.01
    srv.retry_max_s = 0.04
    fails = {"n": 0}

    def _always_fail():
        fails["n"] += 1
        return False

    monkeypatch.setattr(srv, "_try_bind", _always_fail)
    import threading

    t = threading.Thread(target=srv._retry_loop, daemon=True)
    t.start()
    try:
        assert wait_until(lambda: fails["n"] >= 3, timeout=3.0), "退避循环应持续重试(失败不退出)"
    finally:
        srv._retry_stop.set()
        t.join(timeout=3.0)
        assert not t.is_alive(), "stop 置位后退避循环必须退出"


# ---------- 6. 覆盖率第三轮 T1b: 长尾分支 ----------


def test_default_registry_path_posix_shape(monkeypatch):
    """类 Unix 分支(S2 2 平台单点): XDG_DATA_HOME 优先, 缺省回落 ~/.local/share"""
    import auto_qb.hr.discovery as discovery_mod

    monkeypatch.setattr(discovery_mod.sys, "platform", "linux")
    monkeypatch.setenv("XDG_DATA_HOME", "/xdg-root")
    assert default_registry_path("ab12cd34ef56") == os.path.join("/xdg-root", "auto-qb-hr", "ab12cd34ef56.json")
    monkeypatch.delenv("XDG_DATA_HOME", raising=False)
    assert default_registry_path("ab12cd34ef56") == os.path.join(
        os.path.expanduser("~"), ".local", "share", "auto-qb-hr", "ab12cd34ef56.json"
    ), "XDG 缺省回落 ~/.local/share"


def test_registry_unrecoverable_os_error_is_empty_table(tmp_path, monkeypatch):
    """非拒绝类 OSError(重试救不了) → 按空表处理(R5): 读面不抛, 只记 WARNING"""
    p = tmp_path / "instances.json"
    reg = InstanceRegistry(str(p))
    real_open = builtins.open
    target = os.path.abspath(str(p))

    def broken(file, *args, **kwargs):
        if os.path.abspath(str(file)) == target:
            raise OSError(9, "坏的文件描述符", str(file))
        return real_open(file, *args, **kwargs)

    monkeypatch.setattr(builtins, "open", broken)
    with capture_logs("auto_qb.hr.discovery") as cap:
        assert reg.alive(ttl=INSTANCE_TTL_S, now=1.0) == [], "OSError 当空表, 不抛"
    assert any("无法读取" in m for m in cap.messages), cap.messages


def test_hostport_parsing_units():
    """Host 头解析与 0.0.0.0 自述替换的纯函数单元: IPv6 括号两弧 + 非法形态早退"""
    from auto_qb.hr.discovery import _host_of_hostport, _replace_url_host

    assert _host_of_hostport("") == ""
    assert _host_of_hostport("198.51.100.7:18788") == "198.51.100.7"
    assert _host_of_hostport("example.com") == "example.com"
    assert _host_of_hostport("[2001:db8::1]:18788") == "[2001:db8::1]", "带 [] 的 IPv6 字面量原样保留括号"
    assert _host_of_hostport("[2001:db8::1") == "[2001:db8::1", "缺右括号: 原样返回(不崩)"
    # _replace_url_host: 无 scheme / 空 host 一律原样返回(只影响响应文本, 不进判据)
    assert _replace_url_host("not-a-url", "1.2.3.4") == "not-a-url"
    assert _replace_url_host("http://1.2.3.4:5001/myhr.php", "") == "http://1.2.3.4:5001/myhr.php"
    assert _replace_url_host("http://1.2.3.4:5001/myhr.php", "[2001:db8::1]") == \
        "http://[2001:db8::1]:5001/myhr.php", "换主机部分, 端口与路径保留(条目自己的实绑端口不能跟换)"


def test_status_snapshot_reports_listening_and_candidates():
    """自检快照: 未监听给兜 note; 监听态字段如实(port/bound_port/candidates/pairing)"""
    base = _free_port()
    srv = make_discovery(port=base, pairing="on")
    st = srv.status(enabled=True)
    assert st.enabled is True and st.listening is False and st.bound_port == 0
    assert st.port == base
    assert st.candidates == tuple(discovery_candidates(base))
    assert st.pairing_required is True
    assert st.note == "发现端点未在监听(候选端口被占时后台重试中)"
    assert srv.start() is True
    try:
        st = srv.status()
        assert st.listening is True and st.bound_port == srv.bound_port and st.note == "", "监听态不给 note"
    finally:
        srv.stop()


def test_pairing_gate_with_empty_secret_never_passes():
    """密钥未生成 = 永不通过(_pairing_ok 防御弧): 对码请求也 401 pairing_invalid(不该发生形态)"""
    srv = make_discovery(pairing="on", pairing_secret="")
    status, _h, body = _get(srv, {"Origin": ORIGIN, PAIRING_HEADER: pairing_display_code(SC)})
    assert status == 401 and json.loads(body) == {"error": "pairing_invalid"}


def test_retry_loop_exits_immediately_when_stop_preset(monkeypatch):
    """stop 预置 ⇒ while 条件即假: 一次绑定尝试都不做, 同步返回(不挂线程)"""
    srv = make_discovery()

    def _boom():
        raise AssertionError("stop 已置位就不该再尝试绑定")

    monkeypatch.setattr(srv, "_try_bind", _boom)
    srv._retry_stop.set()
    srv._retry_loop()
    assert srv.bound_port == 0 and not srv.started, "预置 stop: 未绑定未启动, 干净退出"


# ---------- 6. S3 标签键(计划 26-11-10-0515 S3/D7) ----------


def test_channel_entry_name_fallback_and_label():
    """channel_entry_name 纯函数面(S3/D7): 显式 name 优先, 空回落 data_dir 目录名(剥尾分隔符)"""
    from auto_qb.hr.runtime import channel_entry_name

    assert channel_entry_name("clone-dev", "/data/auto-qb-prod") == "clone-dev", "非空 = 用配置标签"
    assert channel_entry_name("  clone-dev  ", "/data/auto-qb-prod") == "clone-dev", "两侧空白剥掉"
    assert channel_entry_name("   ", "/data/auto-qb-prod") == "auto-qb-prod", "纯空白 = 视同未配置回落"
    assert channel_entry_name("", "/data/auto-qb-prod") == "auto-qb-prod", "空 = 回落 data_dir 目录名"
    assert channel_entry_name("", "/data/auto-qb-prod/") == "auto-qb-prod", "尾分隔符不影响回落"
    assert channel_entry_name("", "D:" + os.sep + "data" + os.sep + "auto-qb-prod" + os.sep) == "auto-qb-prod", \
        "Windows 尾分隔符同上"
    assert channel_entry_name("", "/") == "/", "根目录剥空 = 原样返回(防御弧, 不给空名)"
    assert channel_entry_name(None, "/data/x") == "x", "name 缺失(非字符串)也走回落"


def test_two_clone_heartbeat_labels_distinct_or_explicit(tmp_path, monkeypatch):
    """两 clone 场景(S3 验收): 不同 data_dir 都不配 name -> 心跳后各自登记簿 name = 各自目录名(互异);
    配了 name -> 心跳写配置值。发现响应结构零变化: 实例字段集还是 {id, name, endpoint, token},
    只是 name 的来源从「进程随机 uuid」换成本标签(响应由 registry alive 条目直出, 这里端到端验证)。
    """
    from auto_qb.hr.runtime import channel_entry_name

    reg_dir = tmp_path / "registry"
    reg_dir.mkdir()
    _isolate_registry(monkeypatch, reg_dir)
    clone_a, clone_b = tmp_path / "auto-qb-dev", tmp_path / "auto-qb-prod"
    cfg_a = make_config(clone_a, enabled=True, channel=True)
    cfg_a.hr_check.channel.discovery_port = 18788  # 只建对象不起端点: 本测不绑定候选口
    cfg_b = make_config(clone_b, enabled=True, channel=True)
    cfg_b.hr_check.channel.discovery_port = 18788
    cfg_c = make_config(clone_a, enabled=True, channel=True)  # 同 data_dir: entry_id 同 a(覆盖其条目)
    cfg_c.hr_check.channel.discovery_port = 18788
    cfg_c.hr_check.channel.name = " workspace-x "
    servers = []
    names = {}
    for key, cfg in (("a", cfg_a), ("b", cfg_b), ("c", cfg_c)):
        rt = HrRuntime(_FakeManager(cfg))
        srv = rt._build_discovery()
        assert srv is not None
        # 心跳要写出可被发现响应采纳的条目: 自述端点与 token 由测试注入(生产由端点/resolve_token 提供)
        srv.token = "t" * 48
        srv.endpoint_fn = lambda: "http://127.0.0.1:51001"
        srv._heartbeat_once()
        servers.append(srv)
        names[key] = srv.entry_name
    assert names["a"] == "auto-qb-dev" and names["b"] == "auto-qb-prod", "空标签各自回落 data_dir 目录名"
    assert names["a"] != names["b"], "两 clone 心跳后登记簿 name 可读互异"
    assert names["c"] == "workspace-x", "显式标签剥空白后生效"
    # 登记簿落盘内容与响应直出一致(a 与 c 同 entry_id: c 的心跳覆盖 a 的条目)
    raw_c = json.loads((reg_dir / f"{servers[2].entry_id}.json").read_text(encoding="utf-8"))
    assert [e["name"] for e in raw_c] == ["workspace-x"], "心跳写进登记簿的就是标签值"
    status, _h, body = _get(servers[2], {"Origin": ORIGIN})
    assert status == 200
    payload = json.loads(body)
    assert set(payload["instances"][0]) == {"id", "name", "endpoint", "token"}, "响应结构零变化"
    assert payload["instances"][0]["name"] == "workspace-x", "发现响应携带标签"
