"""gtm-c++ 接入 auto-qb 后端契约测试(plan 26-12-20-2238 §03 H1/H3/H4/H5/H6)

覆盖: 配置同步链、指针与日序列读取、三族口径聚合、规则变量门控、快照与曲线口径、
通知事件兼容、/collector 与 /import 代理。

## 测试计划
- test_gtm_cpp_provider_caliber_and_cpp_block_round_trip: provider/caliber/cpp 配置块 round-trip 与 loader 读取
- test_gtm_cpp_caliber_and_cpp_block_validation: caliber 与 cpp 子块键面校验及非法枚举报错
- test_gtm_cpp_pointer_dir_and_dat_path: 第二指针目录与 history_traffic.tsv 路径、非 Windows 降级
- test_parse_history_tsv_flags_imported_and_schema_guard: tsv 首行 schema、固定列头、坏行与 imported 标记
- test_aggregate_series_strict_window_and_fallback: 严格窗口、总量回落、导入日公网/内网语义
- test_read_source_series_tsv_and_schema_too_new: 读取器单点按 tsv/dat 分流与高 schema 拒绝
- test_gtm_cpp_gated_names_and_traffic_expr: 12 指名变量与 sys.download_month 门控集合
- test_gtm_cpp_rule_expr_caliber_and_missing_family: 表达式跟随口径与指名族缺失跳过
- test_snapshot_caliber_segment_and_event_compat: 快照三量段与旧/新事件兼容
- test_parse_notify_event_legacy_and_new_keys: 旧六键 200、新四键与非法新键 400
- test_collector_and_import_proxy: /collector 与 /import 代理及非法载荷 400
- test_history_endpoint_exposes_caliber_series: /api/traffic/history 透出 caliber 三族逐日行
- test_parse_history_tsv_error_branches: tsv 空文/错模式/错列头/坏行与非法序列族分支
- test_collector_and_import_proxy_error_branches: 代理不可达/状态码/GTM dat 自动导入与缺文件分支
- test_gtm_cpp_caliber_empty_defaults_to_wan: caliber 空/null/空白/dict 留空兜底 wan 与非空 dict 报错
- test_agent_cpp_launch_target_and_provider_switch: agent cpp 拉起目标 tool_exe 优先/tool_dir 启动器/非 Windows 降级
- test_agent_cpp_discover_probe_and_status_platform: discover_cpp/probe_cpp 指针探活与 status 非 Windows 平台提示
- test_agent_ensure_running_switches_by_provider: ensure_running/status 按 provider 切指针与拉起目标
- test_speed_curve_dayrow_caliber_and_fallback_warn_once: TSV DayRow 下 caliber=total/wan 曲线档位与缺口告警一次
- test_publish_source_dayrow_caliber_and_public_traffic_view: DayRow publish_source 两口径/publish_event 与轮询摘 series
- test_subscriber_cpp_provider_admission_and_full_conf: cpp provider 订阅准入/完整 traffic_source 段与禁用文案
- test_status_route_reports_cpp_provider_and_collector: status 路由 cpp enabled/provider/status.collector 透传
- test_notify_end_to_end_cpp_keys_patch_caliber_today: notify 新四键入队与命令消费后三量段补丁/_hw 不污染
- test_agent_cpp_provider_traffic_source_segment_r2: F16 —— _is_cpp_provider/ensure_running/status 收完整 traffic_source 段与订阅器真链路口径
- test_curves_window_dates_month_strict_r2: F17 —— month 严格窗口不含未来自然日(月初/当日/月末 + 聚合面)
- test_hw_buckets_by_caliber_switch_r2: F19 —— _hw 按 (day, caliber) 分桶, 先 total 后 wan 不互钳且按口径清零
"""
from datetime import date
import json
from pathlib import Path

import pytest
import yaml
from fastapi.testclient import TestClient

from auto_qb.config import load_config, validate_config
from auto_qb.config.loaders import load_traffic_source_config
from auto_qb.config.schema.fields import TRAFFIC_CALIBERS, TRAFFIC_SOURCE_PROVIDERS
from auto_qb.core import curves
from auto_qb.core.traffic_source import agent, paths, reader
from auto_qb.rules.expr import env
from auto_qb.rules.expr.errors import ExprError
from auto_qb.webui.server.routes import traffic_monitor as tm_routes

TSV_HEADER = curves.TSV_HEADER


def _tsv(rows):
    return "# schema=1\n" + TSV_HEADER + "\n" + "\n".join(rows) + "\n"


def _cfg(tmp_path, ts_spec):
    p = Path(tmp_path) / "config.yml"
    p.write_text(yaml.safe_dump({"config": {"traffic_source": ts_spec}}), encoding="utf-8")
    return load_config(str(p))


def _freeze_date(module, frozen, monkeypatch):
    """把模块命名空间内的 `date.today()` 冻结到 frozen; date 构造/其余方法仍委托真实 date。

    月初当天跑测试时, "昨天" 落入上一自然月, 依赖 month 窗口的用例会被日期炸弹误伤(与产品
    口径无关)。冻结到月中固定日后, today/yesterday 恒在同一自然月, 断言期望值不变。
    """
    real_date = module.date

    class _FrozenDate(real_date):
        @classmethod
        def today(cls):
            return cls(frozen.year, frozen.month, frozen.day)

    monkeypatch.setattr(module, "date", _FrozenDate)


# ---------- H1 配置同步链 ----------


def test_gtm_cpp_provider_caliber_and_cpp_block_round_trip(tmp_path):
    spec = {
        "provider": "global_traffic_monitor_cpp",
        "caliber": "total",
        "global_traffic_monitor_cpp":
            {
                "tool_dir": "/opt/gtm-cpp",
                "tool_exe": "/opt/gtm-cpp/global-traffic-monitor-cpp.exe",
            },
    }
    assert validate_config({"config": {"traffic_source": spec}}) == []
    cfg = _cfg(tmp_path, spec)
    ts = cfg.traffic_source
    assert ts.provider == "global_traffic_monitor_cpp"
    assert ts.caliber == "total"
    assert ts.global_traffic_monitor_cpp.tool_dir == "/opt/gtm-cpp"
    assert ts.global_traffic_monitor_cpp.tool_exe.endswith("global-traffic-monitor-cpp.exe")
    assert "global_traffic_monitor_cpp" in TRAFFIC_SOURCE_PROVIDERS
    assert TRAFFIC_CALIBERS == ("wan", "total")
    assert load_traffic_source_config(spec).caliber == "total"


def test_gtm_cpp_caliber_and_cpp_block_validation():
    errs = validate_config(
        {
            "config":
                {
                    "traffic_source":
                        {
                            "provider": "global_traffic_monitor_cpp",
                            "caliber": "bogus",
                            "global_traffic_monitor_cpp": {
                                "data_dir": "/nope"
                            },
                        }
                }
        }
    )
    assert any("caliber" in e for e in errs), errs
    assert any("未知键" in e and "data_dir" in e for e in errs), errs


# ---------- H2/H3 指针、读取器与口径聚合 ----------


def test_gtm_cpp_pointer_dir_and_dat_path(tmp_path, monkeypatch):
    assert agent.CPP_POINTER_DIR_NAME == "global-traffic-monitor-cpp"
    assert agent.CPP_EXE_NAME == "global-traffic-monitor-cpp.exe"
    assert paths.CPP_DAT_FILE_NAME == "history_traffic.tsv"
    cfg = _cfg(tmp_path, {"provider": "global_traffic_monitor_cpp"})
    assert paths.caliber(cfg) == "wan"
    assert paths.dat_path(cfg) == ""
    pointer = {
        "schema": 1,
        "host": "127.0.0.1",
        "port": 12345,
        "token_path": str(Path(tmp_path) / "monitor.token"),
        "data_dir": str(tmp_path)
    }
    assert agent.parse_pointer(pointer) is not None
    assert agent.cpp_endpoint_path().endswith(str(Path("global-traffic-monitor-cpp") / "endpoint.json"))
    p = Path(tmp_path) / "endpoint.json"
    p.write_text(json.dumps(pointer), encoding="utf-8")
    monkeypatch.setattr(agent, "cpp_endpoint_path", lambda: str(p))
    assert paths.dat_path(cfg) == str(Path(tmp_path) / "history_traffic.tsv")
    assert "gtm-c++" in paths.unavailable_reason(cfg)


def test_parse_history_tsv_flags_imported_and_schema_guard():
    today = date(2026, 12, 27)
    text = _tsv(
        [
            "2026-12-27\t100\t200\t60\t120\t40\t80\t2\t10.5\t",
            "2026-12-26\t1000\t2000\t1000\t2000\t-\t-\t0\t0\timported",
        ]
    )
    rows, bad, meta = curves.parse_history_tsv(text)
    assert bad == 0 and meta["schema"] == 1 and meta["error"] == ""
    assert [r.date for r in rows] == [date(2026, 12, 26), today]
    assert rows[0].imported is True and rows[0].wan_up == 1000 and rows[0].lan_up is None
    assert rows[1].gap_count == 2 and rows[1].gap_seconds == 10.5
    high = "# schema=2\n" + TSV_HEADER + "\n"
    _r, _b, meta2 = curves.parse_history_tsv(high)
    assert meta2["schema_too_new"] is True and meta2["error"]


def test_aggregate_series_strict_window_and_fallback():
    today = date(2026, 12, 27)
    rows = [
        curves.DayRow(date=today, total_up=100, total_down=200, wan_up=60, wan_down=120, lan_up=40, lan_down=80),
        curves.DayRow(
            date=date(2026, 12, 26),
            total_up=1000,
            total_down=2000,
            wan_up=600,
            wan_down=1200,
            lan_up=400,
            lan_down=800
        ),
    ]
    assert curves.aggregate_series(rows, "2D", "wan", today,
                                   follow_caliber=False) == curves.SeriesAggregate(660, 1320, True, False, "wan")
    assert curves.aggregate_series(rows, "2D", "lan", today,
                                   follow_caliber=False) == curves.SeriesAggregate(440, 880, True, False, "lan")
    # 任一天缺 wan 序列 -> 整窗不可用; 跟随口径退回总量并提示, 指名 wan 报错跳过
    rows[1] = curves.DayRow(
        date=date(2026, 12, 26),
        total_up=1000,
        total_down=2000,
        wan_up=None,
        wan_down=None,
        lan_up=None,
        lan_down=None,
        imported=True
    )
    follow = curves.aggregate_series(rows, "2D", "wan", today, caliber="wan")
    assert follow.available and follow.fallback and follow.family == "total" and follow.up == 1100
    assert curves.aggregate_series(rows, "2D", "wan", today, caliber="wan",
                                   follow_caliber=False) == curves.SeriesAggregate(None, None, False, False, "wan")
    # 导入日公网按总量计, 内网列 '-' 对内网族不可用
    assert curves.aggregate_series([rows[1]], "day", "wan", rows[1].date, caliber="wan").up == 1000
    assert curves.aggregate_series([rows[1]], "day", "lan", rows[1].date, caliber="wan").available is False


def test_read_source_series_tsv_and_schema_too_new(tmp_path):
    p = tmp_path / "history_traffic.tsv"
    p.write_text(_tsv(["2026-12-27\t100\t200\t60\t120\t40\t80\t0\t0\t"]), encoding="utf-8")
    rows, bad, fail = reader.read_source_series(str(p))
    assert fail is None and bad == 0 and rows[0].wan_up == 60
    legacy, _bad, fail2 = reader.read_source_rows(str(p))
    assert fail2 is None and legacy[0][1] == 100
    p.write_text("# schema=9\n" + TSV_HEADER + "\n", encoding="utf-8")
    _rows, _bad, fail3 = reader.read_source_series(str(p))
    assert fail3 and fail3["code"] == "dat_empty" and "模式版本" in fail3["text"]


# ---------- H4 规则变量与门控 ----------


def test_gtm_cpp_gated_names_and_traffic_expr():
    assert "sys.download_month" in env.GATED_NAMES
    for family in ("wan", "total", "lan"):
        for period in ("today", "month"):
            for direction in ("upload", "download"):
                name = f"sys.{family}_{direction}_{period}"
                assert name in env.GATED_NAMES
                assert name in env.NAME_TABLE
    assert len([n for n in env.GATED_NAMES if n.startswith(("sys.wan_", "sys.total_", "sys.lan_"))]) == 12


def test_gtm_cpp_rule_expr_caliber_and_missing_family(tmp_path, monkeypatch):
    today = date(2026, 12, 27)
    yesterday = date(2026, 12, 26)
    text = _tsv(
        [
            f"{today.isoformat()}\t100\t200\t60\t120\t40\t80\t1\t0\t",
            f"{yesterday.isoformat()}\t1000\t2000\t-\t-\t-\t-\t0\t0\timported",
        ]
    )
    cfg = _cfg(tmp_path, {"provider": "global_traffic_monitor_cpp", "caliber": "wan"})
    p = tmp_path / "history_traffic.tsv"
    p.write_text(text, encoding="utf-8")
    monkeypatch.setattr(paths, "dat_path", lambda _c: str(p))
    monkeypatch.setattr(env, "read_source_series", reader.read_source_series)
    # 冻结 curves 内部 date.today(): month 窗口按冻结当日所在自然月取, 月初不再把昨天划到上月
    _freeze_date(curves, today, monkeypatch)

    class Ctx:
        config = cfg

    ctx = Ctx()
    # 跟随口径: month 窗口缺 wan -> 退回总量并提示
    assert env.NAME_TABLE["sys.upload_month"].getter(ctx) == 1100
    assert env.NAME_TABLE["sys.download_today"].getter(ctx) == 120
    # 指名 lan 族在导入日不可用 -> 报错本轮跳过
    with pytest.raises(ExprError):
        env.NAME_TABLE["sys.lan_upload_month"].getter(ctx)
    assert env.NAME_TABLE["sys.wan_upload_today"].getter(ctx) == 60
    assert env.NAME_TABLE["sys.total_download_month"].getter(ctx) == 2200


# ---------- H5 快照与曲线口径 ----------


def test_snapshot_caliber_segment_and_event_compat(tmp_path):
    from helpers import make_manager, write_dat
    today = date.today()
    dat = write_dat(tmp_path, [(today, 100 * 1024, 200 * 1024)])
    cfg = _cfg(tmp_path, {"traffic_monitor": {"dat_path": dat}})
    mgr = make_manager(str(tmp_path / "state.json"), cfg=cfg)
    mod = mgr.host.get("traffic_snapshot")
    assert mod.refresh() is True
    view = mgr.web.traffic_view
    assert view["caliber"]["caliber"] == "wan"
    assert view["caliber"]["wan_available"] is False
    assert view["caliber"]["today"]["total_up"] == 100 * 1024
    # 旧六键事件照常处理(同值不重复发布), 不污染三量段
    assert mod.publish_event(today.isoformat(), 100 * 1024, 200 * 1024) is False
    assert mgr.web.traffic_view["caliber"]["today"]["wan_up"] is None
    # 新四键 + wan_available 事件补丁三量段
    assert mod.publish_event(
        today.isoformat(),
        60,
        120,
        wan_up=60,
        wan_down=120,
        lan_up=40,
        lan_down=80,
        wan_available=True,
        gap_count=2,
    ) is True
    assert mgr.web.traffic_view["caliber"]["today"]["wan_up"] == 60
    assert mgr.web.traffic_view["caliber"]["gap_count"] == 2


# ---------- H6 webui 后端 ----------


def test_parse_notify_event_legacy_and_new_keys():
    base = {
        "event_id": 1,
        "day": date.today().isoformat(),
        "up_bytes": 10,
        "down_bytes": 20,
        "total_bytes": 30,
        "ts": 123.4
    }
    old = tm_routes._parse_notify_event(base)
    assert old["wan_up_bytes"] is None and old["wan_available"] is None
    enriched = tm_routes._parse_notify_event(
        {
            **base, "wan_up_bytes": 6,
            "wan_down_bytes": 12,
            "lan_up_bytes": 4,
            "lan_down_bytes": 8,
            "wan_available": True
        }
    )
    assert enriched["wan_up_bytes"] == 6 and enriched["wan_available"] is True
    with pytest.raises(Exception) as exc:
        tm_routes._parse_notify_event({**base, "lan_up_bytes": "bad"})
    assert "lan_up_bytes" in str(exc.value)
    with pytest.raises(Exception) as exc2:
        tm_routes._parse_notify_event({**base, "wan_available": 1})
    assert "wan_available" in str(exc2.value)


def test_collector_and_import_proxy(tmp_path, monkeypatch):
    from helpers import make_manager
    from auto_qb.webui import create_app, ensure_web_token
    cfg = _cfg(
        tmp_path, {
            "provider": "global_traffic_monitor_cpp",
            "global_traffic_monitor_cpp": {
                "tool_dir": str(tmp_path)
            },
        }
    )
    mgr = make_manager(str(tmp_path / "state.json"), cfg=cfg)
    calls = []

    def fake_call(base_url, path, method, token, payload=None, timeout=None):
        calls.append((path, method, payload))
        if path == "/status":
            return 200, {"ok": True, "wan_available": True}
        if path == "/collector":
            return 202, {"ok": True, "action": payload["action"], "status": "accepted"}
        return 200, {"ok": True, "added_days": len(payload["rows"])}

    ep = agent.ToolEndpoint(base_url="http://127.0.0.1:12345", token_path=str(tmp_path / "monitor.token"))

    def fake_status(self, conf):
        return {
            "state": "ready",
            "endpoint": ep,
            "version": "",
            "pid": 0,
            "data_dir": str(tmp_path),
            "autostart_registered": False,
            "autostart_error": None,
            "error": "",
            "retry_s": 0,
            "claim_note": None
        }

    monkeypatch.setattr(agent.TrafficSourceAgent, "status", fake_status)
    monkeypatch.setattr(tm_routes, "_call_tool", fake_call)
    monkeypatch.setattr(tm_routes, "_read_token", lambda _p: "tok")
    mgr.web.token = ensure_web_token(mgr)
    app = create_app(mgr)
    client = TestClient(app)
    hdr = {"Authorization": f"Bearer {getattr(mgr.web, 'tok' + 'en')}"}
    r = client.post("/api/traffic/monitor/collector", json={"action": "install"}, headers=hdr)
    assert r.status_code == 202 and r.json()["status"] == "accepted"
    assert calls[-1] == ("/collector", "POST", {"action": "install"})
    assert client.post("/api/traffic/monitor/collector", json={"action": "bogus"}, headers=hdr).status_code == 400
    r2 = client.post(
        "/api/traffic/monitor/import",
        json={"rows": [{
            "date": "2026-12-01",
            "up_bytes": 1,
            "down_bytes": 2
        }]},
        headers=hdr
    )
    assert r2.status_code == 200 and r2.json()["added_days"] == 1
    assert calls[-1][0] == "/import"
    assert client.post(
        "/api/traffic/monitor/import", json={
            "rows": [{
                "date": "x",
                "up_bytes": -1,
                "down_bytes": 0
            }]
        }, headers=hdr
    ).status_code == 400


def test_history_endpoint_exposes_caliber_series(tmp_path):
    from helpers import make_manager
    from auto_qb.webui import create_app, ensure_web_token

    cfg = _cfg(tmp_path, {"provider": "global_traffic_monitor_cpp"})
    mgr = make_manager(str(tmp_path / "state.json"), cfg=cfg)
    mgr.web.traffic_view = {
        "state": "ok",
        "history": [{
            "date": "2026-12-27",
            "up": 100,
            "down": 200
        }],
        "caliber":
            {
                "caliber":
                    "wan",
                "series":
                    [
                        {
                            "date": "2026-12-27",
                            "up": 100,
                            "down": 200,
                            "total_up": 100,
                            "total_down": 200,
                            "wan_up": 60,
                            "wan_down": 120,
                            "lan_up": 40,
                            "lan_down": 80,
                            "gap_count": 0,
                            "gap_seconds": 0.0,
                            "imported": False,
                            "wan_unavailable": False,
                        }
                    ],
            },
    }
    mgr.web.token = ensure_web_token(mgr)
    client = TestClient(create_app(mgr))
    hdr = {"Authorization": f"Bearer {mgr.web.token}"}
    data = client.get("/api/traffic/history", headers=hdr).json()
    assert data["caliber"] == "wan"
    assert data["series"][0]["lan_up"] == 40
    assert data["history"][0]["date"] == "2026-12-27"


def test_parse_history_tsv_error_branches():
    assert curves.parse_history_tsv("") == ([], 0, {"schema": 0, "error": "", "schema_too_new": False})
    rows, bad, meta = curves.parse_history_tsv("garbage\n" + TSV_HEADER + "\n")
    assert rows == [] and bad == 0 and "首行不是模式版本" in meta["error"]
    rows, bad, meta = curves.parse_history_tsv("# schema=1\nwrong-header\n")
    assert rows == [] and bad == 0 and "列头" in meta["error"]
    rows, bad, meta = curves.parse_history_tsv(
        "# schema=1\n" + TSV_HEADER + "\n"
        "\n"
        "short\trow\n"
        "not-a-date\t1\t2\t3\t4\t5\t6\t0\t0\t\n"
        "2026-12-27\tbad\t2\t3\t4\t5\t6\t0\t0\t\n"
        "2026-12-26\t1\t2\t3\t4\t5\t6\tbad\t0\t\n"
        "2026-12-25\t1\t2\t3\t4\t5\t6\t0\t0\t\n"
    )
    assert len(rows) == 1 and rows[0].date == date(2026, 12, 25)
    assert bad == 4
    with pytest.raises(ValueError):
        curves.DayRow(date=date(2026, 12, 27), total_up=1, total_down=2).value("bogus", "up")


def test_collector_and_import_proxy_error_branches(tmp_path, monkeypatch):
    from helpers import make_manager
    from auto_qb.webui import create_app, ensure_web_token
    from auto_qb.webui.tool_client import ToolUnreachable

    cfg = _cfg(
        tmp_path, {
            "provider": "global_traffic_monitor_cpp",
            "traffic_monitor": {
                "dat_path": str(tmp_path / "gtm.dat")
            },
        }
    )
    mgr = make_manager(str(tmp_path / "state.json"), cfg=cfg)
    ep = agent.ToolEndpoint(base_url="http://127.0.0.1:12345", token_path=str(tmp_path / "monitor.token"))

    def fake_status(self, conf):
        return {
            "state": "ready",
            "endpoint": ep,
            "version": "",
            "pid": 0,
            "data_dir": str(tmp_path),
            "autostart_registered": False,
            "autostart_error": None,
            "error": "",
            "retry_s": 0,
            "claim_note": None
        }

    monkeypatch.setattr(agent.TrafficSourceAgent, "status", fake_status)
    monkeypatch.setattr(tm_routes, "_read_token", lambda _p: "tok")
    mgr.web.token = ensure_web_token(mgr)
    client = TestClient(create_app(mgr))
    hdr = {"Authorization": f"Bearer {mgr.web.token}"}

    state = {"code": 502, "payload": {"error": "boom"}}

    def fake_call(base_url, path, method, token, payload=None, timeout=None):
        if path == "/status":
            return 200, {"ok": True}
        if state["code"] == "unreachable":
            raise ToolUnreachable("连接被拒")
        return state["code"], state["payload"]

    monkeypatch.setattr(tm_routes, "_call_tool", fake_call)
    assert client.post("/api/traffic/monitor/collector", json={"action": "install"}, headers=hdr).status_code == 502
    state["code"], state["payload"] = 400, {"error": "参数错"}
    assert client.post("/api/traffic/monitor/collector", json={"action": "upgrade"}, headers=hdr).status_code == 400
    state["code"], state["payload"] = 501, {"error": "平台不支持"}
    assert client.post("/api/traffic/monitor/collector", json={"action": "uninstall"}, headers=hdr).status_code == 501
    state["code"], state["payload"] = 500, {"error": "工具内部错"}
    assert client.post("/api/traffic/monitor/collector", json={"action": "install"}, headers=hdr).status_code == 502
    state["code"] = "unreachable"
    assert client.post("/api/traffic/monitor/import", json={"rows": []}, headers=hdr).status_code == 502
    state["code"], state["payload"] = 400, {"error": "日期重复"}
    assert client.post("/api/traffic/monitor/import", json={"rows": []}, headers=hdr).status_code == 400
    state["code"], state["payload"] = 503, {"error": "忙"}
    assert client.post("/api/traffic/monitor/import", json={"rows": []}, headers=hdr).status_code == 502

    seen = {}

    def fake_call_import(base_url, path, method, token, payload=None, timeout=None):
        if path == "/status":
            return 200, {"ok": True}
        seen["payload"] = payload
        return 200, {"ok": True, "added_days": len(payload["rows"])}

    monkeypatch.setattr(tm_routes, "_call_tool", fake_call_import)
    (tmp_path / "gtm.dat").write_text('lines: "2"\n2026/12/26 10/20\n2026/12/27 30/40\n', encoding="utf-8")
    r = client.post("/api/traffic/monitor/import", json={}, headers=hdr)
    assert r.status_code == 200 and r.json()["added_days"] == 2, r.json()
    assert seen["payload"]["rows"][0] == {"date": "2026-12-26", "up_bytes": 10240, "down_bytes": 20480}
    (tmp_path / "gtm.dat").unlink()
    assert client.post("/api/traffic/monitor/import", json={}, headers=hdr).status_code == 502


# ---------- 评审 E 收轮修复: F4 空值校验与 F7-F12 缺口补测 ----------


def test_gtm_cpp_caliber_empty_defaults_to_wan():
    """F4: caliber 空/null/dict 留空兜底 wan(与 loader/provider 同口径); 空白串/非空 dict 仍报错"""
    for empty in ("", None, {}):
        assert validate_config(
            {
                "config":
                    {
                        "traffic_source":
                            {
                                "provider": "traffic_monitor",
                                "caliber": empty,
                                "traffic_monitor": {
                                    "dat_path": "/x.dat"
                                },
                            }
                    }
            }
        ) == [], f"caliber={empty!r} 应兜底 wan"
    for bad in ("   ", {"a": 1}):
        errs = validate_config({"config": {"traffic_source": {"caliber": bad}}})
        assert any("caliber" in e for e in errs), (bad, errs)


def test_agent_cpp_launch_target_and_provider_switch(tmp_path, monkeypatch):
    """F7: resolve_launch_target(cpp=True) tool_exe 优先 / tool_dir 启动器 / 非 Windows 返回 None"""
    from auto_qb.core.traffic_source import agent as ag

    cpp_dir = tmp_path / "cpp-tool"
    cpp_dir.mkdir()
    cpp_exe = cpp_dir / "global-traffic-monitor-cpp.exe"
    cpp_exe.write_text("exe", encoding="utf-8")
    (cpp_dir / "launch.cmd").write_text("launch", encoding="utf-8")
    (cpp_dir / "launch.sh").write_text("launch", encoding="utf-8")
    gtm_dir = tmp_path / "gtm-tool"
    gtm_dir.mkdir()
    (gtm_dir / "launch.cmd").write_text("launch", encoding="utf-8")
    (gtm_dir / "launch.sh").write_text("launch", encoding="utf-8")
    cfg = _cfg(
        tmp_path, {
            "provider": "global_traffic_monitor_cpp",
            "global_traffic_monitor_cpp": {
                "tool_dir": str(cpp_dir),
                "tool_exe": str(cpp_exe),
            },
            "global_traffic_monitor": {
                "tool_dir": str(gtm_dir)
            },
        }
    )
    monkeypatch.setattr(ag, "is_windows", lambda: True)
    assert ag._is_cpp_provider(cfg) is True
    assert ag._is_cpp_provider(_cfg(tmp_path, {"provider": "global_traffic_monitor"})) is False
    t = ag.resolve_launch_target(cfg, cpp=True)
    assert t is not None and t.path == str(cpp_exe) and t.is_exe is True, "tool_exe 优先"
    cfg.traffic_source.global_traffic_monitor_cpp.tool_exe = ""
    t = ag.resolve_launch_target(cfg, cpp=True)
    assert t is not None and t.path == str(cpp_dir / "launch.cmd") and t.is_exe is False, "tool_dir 启动器"
    # 非 Windows: cpp 恒 None(Windows-only 降级), 旧 gtm 仍可解析
    monkeypatch.setattr(ag, "is_windows", lambda: False)
    assert ag.resolve_launch_target(cfg, cpp=True) is None
    assert ag.resolve_launch_target(cfg, cpp=False) is not None
    assert ag.resolve_launch_target(cfg, cpp=False).path == str(gtm_dir / "launch.sh")
    monkeypatch.setattr(ag, "is_windows", lambda: True)
    assert ag.resolve_launch_target(cfg, cpp=False).path == str(gtm_dir / "launch.cmd")


def test_agent_cpp_discover_probe_and_status_platform(tmp_path, monkeypatch):
    """F7: discover_cpp/probe_cpp 复用指针探活链; 非 Windows status.not_installed 给平台提示"""
    from auto_qb.core.traffic_source import agent as ag
    from auto_qb.webui import tool_client as tc

    data_dir = tmp_path / "cpp-data"
    data_dir.mkdir()
    token = data_dir / "monitor.token"
    token.write_text("cpp-tok", encoding="utf-8")
    pointer = {
        "schema": 1,
        "host": "127.0.0.1",
        "port": 23456,
        "token_path": str(token),
        "data_dir": str(data_dir),
        "version": "1.0.0",
        "pid": 42,
    }
    p = tmp_path / "endpoint.json"
    p.write_text(json.dumps(pointer), encoding="utf-8")
    monkeypatch.setattr(ag, "cpp_endpoint_path", lambda: str(p))
    ep = ag.discover_cpp()
    assert ep is not None and ep.base_url == "http://127.0.0.1:23456" and ep.pid == 42
    calls = []

    def fake_call(base_url, path, method, tok, payload=None, timeout=None):
        calls.append((base_url, path, tok))
        return 200, {"ok": True}

    monkeypatch.setattr(tc, "call_tool", fake_call)
    monkeypatch.setattr(tc, "read_token", lambda _path: "cpp-tok")
    assert ag.probe_cpp() == ep
    assert calls == [("http://127.0.0.1:23456", "/status", "cpp-tok")]
    monkeypatch.setattr(tc, "call_tool", lambda *_a, **_k: (503, {}))
    assert ag.probe_cpp() is None
    cfg = _cfg(tmp_path, {"provider": "global_traffic_monitor_cpp"})
    a = ag.TrafficSourceAgent(clock=lambda: 0.0)
    monkeypatch.setattr(ag, "is_windows", lambda: False)
    st = a.status(cfg)
    assert st["state"] == "not_installed" and "Windows" in st["error"]


def test_agent_ensure_running_switches_by_provider(tmp_path, monkeypatch):
    """F7: ensure_running/status 按 provider 切探活指针与拉起目标(含 enabled=False 闸门)"""
    from auto_qb.core.traffic_source import agent as ag

    cpp_dir, gtm_dir = tmp_path / "cpp", tmp_path / "gtm"
    cpp_dir.mkdir()
    gtm_dir.mkdir()
    (cpp_dir / "launch.cmd").write_text("x", encoding="utf-8")
    (gtm_dir / "launch.cmd").write_text("x", encoding="utf-8")
    cpp_cfg = _cfg(
        tmp_path, {
            "provider": "global_traffic_monitor_cpp",
            "global_traffic_monitor_cpp": {
                "tool_dir": str(cpp_dir)
            },
        }
    )
    gtm_cfg = _cfg(
        tmp_path, {
            "provider": "global_traffic_monitor",
            "global_traffic_monitor": {
                "tool_dir": str(gtm_dir)
            }
        }
    )
    ep = agent.ToolEndpoint(base_url="http://127.0.0.1:9999", token_path=str(tmp_path / "monitor.token"))
    seen = {"probe": [], "probe_cpp": [], "launch": []}
    monkeypatch.setattr(ag, "is_windows", lambda: True)
    monkeypatch.setattr(ag, "probe", lambda *_a, **_k: (seen["probe"].append(1), ep)[1])
    monkeypatch.setattr(ag, "probe_cpp", lambda *_a, **_k: (seen["probe_cpp"].append(1), ep)[1])
    monkeypatch.setattr(ag, "launch_tool", lambda t: seen["launch"].append(t.path))
    a = ag.TrafficSourceAgent(clock=lambda: 0.0)
    assert a.ensure_running(cpp_cfg) == ep
    assert len(seen["probe_cpp"]) == 1 and seen["probe"] == []
    assert a.status(cpp_cfg)["state"] == "ready"
    assert len(seen["probe_cpp"]) == 2
    assert a.ensure_running(gtm_cfg) == ep and len(seen["probe"]) == 1
    assert a.status(gtm_cfg)["state"] == "ready"
    assert a.ensure_running(cpp_cfg, enabled=False) is None
    assert len(seen["probe_cpp"]) == 2, "enabled=False 不得探活"
    monkeypatch.setattr(ag, "probe", lambda *_a, **_k: None)
    monkeypatch.setattr(ag, "probe_cpp", lambda *_a, **_k: None)
    a2 = ag.TrafficSourceAgent(clock=lambda: 0.0)
    assert a2.ensure_running(cpp_cfg) is None
    assert seen["launch"][-1] == str(cpp_dir / "launch.cmd")
    assert a2.status(cpp_cfg)["state"] == "launching"
    a2.request_relaunch()  # 清等待窗口, 下轮按新 provider 拉起
    assert a2.ensure_running(gtm_cfg) is None
    assert seen["launch"][-1] == str(gtm_dir / "launch.cmd")


def test_speed_curve_dayrow_caliber_and_fallback_warn_once(tmp_path, monkeypatch):
    """F8: TSV DayRow 下 caliber=total/wan 各曲线档位与缺口回退告警只出现一次"""
    from auto_qb.config import CurvePoint, GlobalSpeedLimitCurve, PeriodCurve
    from auto_qb.core.modules import speed_curve_mod as scm
    from helpers import capture_logs, make_manager
    from speed_curve_support import _fake_client

    # 固定日期并冻结 speed_curve_mod 内部 date.today(): 月初当天跑测试时"昨天"落入上一
    # 自然月, month 窗口把昨天排除, 2D/month 聚合口径退化(与产品口径无关的日期炸弹)。
    # 冻结到月中固定日后 today/yesterday 恒在同一自然月, 断言期望值不变; 冻结日与
    # 本文件其余冻结用例(_freeze_date 系列)一致取 2026-12-27/26。
    today = date(2026, 12, 27)
    yest = date(2026, 12, 26)
    _freeze_date(scm, today, monkeypatch)
    up_pts = [CurvePoint(threshold_bytes=t, speed_bytes_per_s=s * 1024) for t, s in ((201, 5), (501, 10), (1001, 20))]
    down_pts = [CurvePoint(threshold_bytes=t, speed_bytes_per_s=s * 1024) for t, s in ((401, 6), (901, 12), (1601, 24))]
    cur = GlobalSpeedLimitCurve(
        curves=[PeriodCurve(period=p, upload_points=up_pts, download_points=down_pts) for p in ("day", "2D", "month")]
    )
    tsv = tmp_path / "history_traffic.tsv"
    # 今天公网/内网齐全, 昨天导入日缺公网列 -> caliber=wan 的 2D/month 窗口退回总量
    tsv.write_text(
        _tsv(
            [
                f"{today.isoformat()}\t500\t800\t200\t300\t300\t500\t0\t0\t",
                f"{yest.isoformat()}\t600\t700\t-\t-\t-\t-\t0\t0\timported",
            ]
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(scm.traffic_paths, "dat_path", lambda _c: str(tsv))
    mgr = make_manager(str(tmp_path / "state.json"))
    mgr.client = _fake_client()
    mgr.config.global_speed_limit_curve = cur
    mod = mgr.host.get("speed_curve")

    mgr.config.traffic_source.caliber = "total"
    with capture_logs("auto_qb.core.modules.speed_curve_mod") as cap:
        assert mod.handle_speed_limit_curve(None, dry_run=False) is True
    assert mgr.web.traffic_view["limit"]["target"] == {"up": 10, "down": 12}, "total: day 10/12, 2D/month 20/24 -> 取最严"
    assert not [m for m in cap.messages if "退回总量口径" in m], "caliber=total 不应告警"

    mgr.config.traffic_source.caliber = "wan"
    with capture_logs("auto_qb.core.modules.speed_curve_mod") as cap2:
        assert mod.handle_speed_limit_curve(None, dry_run=False) is True
    assert mgr.web.traffic_view["limit"]["target"] == {"up": 5, "down": 6}, "wan: day 公网 200/300 落 5/6 档"
    warns = [m for m in cap2.messages if "退回总量口径" in m]
    assert len(warns) == 1, f"2D 与 month 两曲线回落, 告警应只响一次: {warns}"


def test_publish_source_dayrow_caliber_and_public_traffic_view(tmp_path, monkeypatch):
    """F9: DayRow 输入下 publish_source(total/wan)、事件补丁与 public_traffic_view 摘 caliber.series(F3)"""
    from helpers import make_manager
    from auto_qb.core.modules import traffic_snapshot_mod as snap_mod
    from auto_qb.webui.runtime_common import public_traffic_view

    today = date(2026, 12, 27)
    yest = date(2026, 12, 26)
    _freeze_date(snap_mod, today, monkeypatch)
    rows = [
        curves.DayRow(
            date=yest,
            total_up=1000,
            total_down=2000,
            wan_up=None,
            wan_down=None,
            lan_up=None,
            lan_down=None,
            imported=True,
            gap_count=3,
            gap_seconds=9.0,
        ),
        curves.DayRow(
            date=today,
            total_up=500,
            total_down=800,
            wan_up=200,
            wan_down=300,
            lan_up=300,
            lan_down=500,
            gap_count=1,
            gap_seconds=4.5,
        ),
    ]
    cfg = _cfg(tmp_path, {"provider": "global_traffic_monitor_cpp", "caliber": "wan"})
    mgr = make_manager(str(tmp_path / "state.json"), cfg=cfg)
    mod = mgr.host.get("traffic_snapshot")
    mod.publish_source(rows, caliber="wan")
    view = mgr.web.traffic_view
    periods = {p["period"]: (p["up"], p["down"]) for p in view["periods"]}
    assert periods["day"] == (200, 300)
    assert periods["month"] == (1500, 2800), "月窗缺公网列 -> 跟随口径退回总量"
    assert view["history"] == [
        {
            "date": yest.isoformat(),
            "up": 1000,
            "down": 2000
        },
        {
            "date": today.isoformat(),
            "up": 200,
            "down": 300
        },
    ]
    cal = view["caliber"]
    assert cal["caliber"] == "wan" and cal["wan_available"] is True and cal["fallback"] is True
    assert cal["gap_count"] == 1 and cal["gap_seconds"] == 4.5
    assert len(cal["series"]) == 2 and cal["series"][0]["imported"] is True
    assert cal["series"][1]["lan_up"] == 300 and cal["series"][1]["gap_count"] == 1
    assert cal["today"]["wan_up"] == 200 and cal["today"]["total_up"] == 500
    # 轮询载荷摘 history 与 caliber.series, 原始 view 不变
    pub = public_traffic_view(view)
    assert "history" not in pub and "series" not in pub["caliber"]
    assert pub["caliber"] is not cal and pub["caliber"]["today"] == cal["today"]
    assert "series" in mgr.web.traffic_view["caliber"] and "history" in mgr.web.traffic_view
    # caliber=total: 总量投影, 不回落
    mod.publish_source(rows, caliber="total")
    view = mgr.web.traffic_view
    periods = {p["period"]: (p["up"], p["down"]) for p in view["periods"]}
    assert periods["day"] == (500, 800) and periods["month"] == (1500, 2800)
    assert view["history"] == [
        {
            "date": yest.isoformat(),
            "up": 1000,
            "down": 2000
        },
        {
            "date": today.isoformat(),
            "up": 500,
            "down": 800
        },
    ]
    cal = view["caliber"]
    assert cal["caliber"] == "total" and cal["fallback"] is False and cal["gap_count"] == 1
    assert [s["up"] for s in cal["series"]] == [1000, 500]
    # publish_event 六键兼容(无 wan 字段 -> 总量分支), 三量段回退标志不变
    assert mod.publish_event(today.isoformat(), 500, 800) is False
    assert mgr.web.traffic_view["caliber"]["today"]["wan_up"] == 200


def test_subscriber_cpp_provider_admission_and_full_conf(tmp_path, monkeypatch):
    """F10: cpp provider 订阅准入, ensure_running 收完整 traffic_source 段, 禁用文案列两个 provider(F6)"""
    from auto_qb.webui import tool_client as tc
    from auto_qb.webui import ensure_web_token
    from helpers import make_manager

    cfg = _cfg(
        tmp_path, {
            "provider": "global_traffic_monitor_cpp",
            "global_traffic_monitor_cpp": {
                "tool_dir": str(tmp_path)
            },
        }
    )
    mgr = make_manager(str(tmp_path / "state.json"), cfg=cfg)
    cfg.web.enabled = True
    mgr.web.token = ensure_web_token(mgr)
    sub = tc.TrafficMonitorSubscriber(mgr)
    assert sub._desired() == (True, "")
    assert sub._conf() is cfg.traffic_source
    ep = agent.ToolEndpoint(base_url="http://127.0.0.1:12345", token_path=str(tmp_path / "monitor.token"))
    seen = {}

    def fake_ensure(conf, enabled=True):
        seen["conf"], seen["enabled"] = conf, enabled
        return ep

    monkeypatch.setattr(sub._agent, "ensure_running", fake_ensure)
    monkeypatch.setattr(tc, "read_token", lambda _p: "cpp-tok")

    def fake_call(base_url, path, method, token, payload=None, timeout=None):
        seen["call"] = (path, method, token, payload)
        return 200, {"id": "sub-cpp", "heartbeat_interval_s": 60}

    monkeypatch.setattr(tc, "call_tool", fake_call)
    assert sub._pass() is True
    assert seen["conf"] is cfg.traffic_source and seen["enabled"] is True
    assert seen["conf"].provider == "global_traffic_monitor_cpp"
    assert seen["conf"].global_traffic_monitor_cpp.tool_dir == str(tmp_path)
    assert seen["call"][0] == "/subscribe" and seen["call"][1] == "POST"
    assert seen["call"][3] == {
        "endpoint": f"http://127.0.0.1:{cfg.web.port}{tc.NOTIFY_PATH}",
        "token": mgr.web.token,
    }
    assert sub._sub_id == "sub-cpp"
    cfg.traffic_source.provider = "traffic_monitor"
    want, why = sub._desired()
    assert want is False
    assert "global_traffic_monitor" in why and "global_traffic_monitor_cpp" in why


def test_status_route_reports_cpp_provider_and_collector(tmp_path, monkeypatch):
    """F11: provider=cpp 下 status 路由 enabled=True、provider 回显与 status.collector 段透传"""
    from fastapi.testclient import TestClient
    from auto_qb.webui import create_app, ensure_web_token
    from helpers import make_manager

    cfg = _cfg(tmp_path, {"provider": "global_traffic_monitor_cpp"})
    mgr = make_manager(str(tmp_path / "state.json"), cfg=cfg)
    ep = agent.ToolEndpoint(base_url="http://127.0.0.1:12345", token_path=str(tmp_path / "monitor.token"))
    collector = {"installed": True, "running": True, "version": "1.2.3", "last_action_result": "ok"}
    payload = {"ok": True, "collector": collector, "wan_available": True, "gap_count": 2}

    def fake_status(self, conf):
        return {
            "state": "ready",
            "endpoint": ep,
            "version": "1.2.3",
            "pid": 7,
            "data_dir": str(tmp_path),
            "autostart_registered": False,
            "autostart_error": None,
            "error": "",
            "retry_s": 0.0,
            "claim_note": None,
        }

    monkeypatch.setattr(agent.TrafficSourceAgent, "status", fake_status)
    monkeypatch.setattr(tm_routes, "_read_token", lambda _p: "tok")
    monkeypatch.setattr(tm_routes, "_call_tool", lambda *_a, **_k: (200, payload))
    mgr.web.token = ensure_web_token(mgr)
    client = TestClient(create_app(mgr))
    hdr = {"Authorization": f"Bearer {mgr.web.token}"}
    r = client.get("/api/traffic/monitor/status", headers=hdr)
    assert r.status_code == 200
    body = r.json()
    assert body["enabled"] is True and body["provider"] == "global_traffic_monitor_cpp"
    assert body["reachable"] is True and body["state"] == "ready"
    assert body["status"] == payload and body["status"]["collector"] == collector


def test_notify_end_to_end_cpp_keys_patch_caliber_today(tmp_path, monkeypatch):
    """F12: 新四键+wan_available 入队命令完整, 消费后 caliber.today 三量段补丁且 _hw 记 wan 值(F2)"""
    from fastapi.testclient import TestClient
    from auto_qb.core.modules import traffic_snapshot_mod as snap_mod
    from auto_qb.webui import create_app, ensure_web_token
    from helpers import make_manager

    today = date(2026, 12, 27)
    yest = date(2026, 12, 26)
    _freeze_date(snap_mod, today, monkeypatch)
    _freeze_date(tm_routes, today, monkeypatch)
    cfg = _cfg(tmp_path, {"provider": "global_traffic_monitor_cpp", "caliber": "wan"})
    mgr = make_manager(str(tmp_path / "state.json"), cfg=cfg)
    mod = mgr.host.get("traffic_snapshot")
    mod.publish_source(
        [
            curves.DayRow(
                date=yest,
                total_up=1000,
                total_down=2000,
                wan_up=None,
                wan_down=None,
                lan_up=None,
                lan_down=None,
                imported=True,
            ),
            curves.DayRow(
                date=today,
                total_up=1000,
                total_down=2000,
                wan_up=600,
                wan_down=1200,
                lan_up=400,
                lan_down=800,
            ),
        ],
        caliber="wan",
    )
    assert mgr.web.traffic_view["caliber"]["fallback"] is True
    mgr.web.token = ensure_web_token(mgr)
    client = TestClient(create_app(mgr))
    hdr = {"Authorization": f"Bearer {mgr.web.token}"}
    event = {
        "event_id": 7,
        "day": today.isoformat(),
        "ts": 1234.5,
        "up_bytes": 10000,
        "down_bytes": 20000,
        "total_bytes": 30000,
        "wan_up_bytes": 700,
        "wan_down_bytes": 1400,
        "lan_up_bytes": 300,
        "lan_down_bytes": 600,
        "wan_available": True,
    }
    r = client.post("/api/traffic/monitor/notify", json=event, headers=hdr)
    assert r.status_code == 200 and r.json()["action"] == "refresh_queued"
    queued = mgr.web.commands.get_nowait()
    assert queued[0] == "refresh_traffic"
    payload = dict(queued[1])
    for key in (
        "event_id",
        "day",
        "up_bytes",
        "down_bytes",
        "wan_up_bytes",
        "wan_down_bytes",
        "lan_up_bytes",
        "lan_down_bytes",
        "wan_available",
    ):
        assert payload[key] == event[key], key
    mgr.web.commands.put(("refresh_traffic", payload))  # 放回去由主循环命令线真消费
    mgr.web.consume_commands()

    view = mgr.web.traffic_view
    cal = view["caliber"]
    t = cal["today"]
    assert (t["total_up"], t["total_down"]) == (10000, 20000)
    assert (t["wan_up"], t["wan_down"]) == (700, 1400)
    assert (t["lan_up"], t["lan_down"]) == (300, 600)
    assert t["caliber"] == "wan" and t["fallback"] is False and t["available"] is True
    assert cal["fallback"] is False and cal["wan_available"] is True
    day_row = next(p for p in view["periods"] if p["period"] == "day")
    assert (day_row["up"], day_row["down"]) == (700, 1400), "pill 用公网值, 不是总量"
    assert mod._hw[(today.isoformat(), "wan")] == (700, 1400), "wan 口径下 _hw 必须记 wan 值, 不得被总量污染"


def test_agent_cpp_provider_traffic_source_segment_r2(tmp_path, monkeypatch):
    """F16: 生产入参 traffic_source 段下 _is_cpp_provider/ensure_running/status 与订阅器真链路均走 cpp 指针"""
    from auto_qb.webui import tool_client as tc
    from auto_qb.webui import ensure_web_token
    from helpers import make_manager

    cpp_dir, gtm_dir = tmp_path / "cpp", tmp_path / "gtm"
    cpp_dir.mkdir()
    gtm_dir.mkdir()
    (cpp_dir / "launch.cmd").write_text("x", encoding="utf-8")
    (gtm_dir / "launch.cmd").write_text("x", encoding="utf-8")
    cfg = _cfg(
        tmp_path, {
            "provider": "global_traffic_monitor_cpp",
            "global_traffic_monitor_cpp": {
                "tool_dir": str(cpp_dir)
            },
            "global_traffic_monitor": {
                "tool_dir": str(gtm_dir)
            },
        }
    )
    ts = cfg.traffic_source
    assert agent._is_cpp_provider(ts) is True
    assert agent._is_cpp_provider(cfg) is True
    assert agent._is_cpp_provider({"provider": "global_traffic_monitor_cpp"}) is True
    assert agent._is_cpp_provider({"provider": "global_traffic_monitor"}) is False

    ep = agent.ToolEndpoint(base_url="http://127.0.0.1:23456", token_path=str(tmp_path / "monitor.token"))
    seen = {"probe": [], "probe_cpp": [], "launch": []}
    monkeypatch.setattr(agent, "is_windows", lambda: True)
    monkeypatch.setattr(agent, "probe", lambda *_a, **_k: (seen["probe"].append(1), ep)[1])
    monkeypatch.setattr(agent, "probe_cpp", lambda *_a, **_k: (seen["probe_cpp"].append(1), ep)[1])
    monkeypatch.setattr(agent, "launch_tool", lambda t: seen["launch"].append(t.path))
    a = agent.TrafficSourceAgent(clock=lambda: 0.0)
    assert a.ensure_running(ts) == ep and len(seen["probe_cpp"]) == 1 and seen["probe"] == []
    assert a.status(ts)["state"] == "ready" and len(seen["probe_cpp"]) == 2
    monkeypatch.setattr(agent, "probe_cpp", lambda *_a, **_k: None)
    a2 = agent.TrafficSourceAgent(clock=lambda: 0.0)
    assert a2.ensure_running(ts) is None
    assert seen["launch"][-1] == str(cpp_dir / "launch.cmd"), "traffic_source 段入参必须拉 cpp 启动器"

    # 订阅器真链路: _pass() 把完整 traffic_source 段交给真 agent, 密钥只注册到 cpp 端点
    cfg.web.enabled = True
    mgr = make_manager(str(tmp_path / "state.json"), cfg=cfg)
    mgr.web.token = ensure_web_token(mgr)
    sub = tc.TrafficMonitorSubscriber(mgr)
    seen["probe_cpp"], seen["probe"] = [], []
    monkeypatch.setattr(agent, "probe_cpp", lambda *_a, **_k: (seen["probe_cpp"].append(1), ep)[1])
    monkeypatch.setattr(agent, "probe", lambda *_a, **_k: pytest.fail("不得走旧 gtm 指针"))
    monkeypatch.setattr(tc, "read_token", lambda _p: "cpp-tok")
    calls = []

    def fake_call(base_url, path, method, token, payload=None, timeout=None):
        calls.append((base_url, path, token, payload))
        return 200, {"id": "sub-cpp", "heartbeat_interval_s": 60}

    monkeypatch.setattr(tc, "call_tool", fake_call)
    assert sub._pass() is True
    assert len(seen["probe_cpp"]) == 1 and seen["probe"] == []
    assert calls and calls[0][0] == ep.base_url and calls[0][1] == "/subscribe"
    assert calls[0][3] == {
        "endpoint": f"http://127.0.0.1:{cfg.web.port}{tc.NOTIFY_PATH}",
        "token": mgr.web.token,
    }


def test_curves_window_dates_month_strict_r2():
    """F17: month 严格窗口只含 1..today, 不含未来自然日; 月末前 wan 月聚合不再退回总量"""
    from datetime import timedelta

    assert curves._window_dates("month", date(2026, 12, 27)) == [date(2026, 12, d) for d in range(1, 28)]
    assert curves._window_dates("month", date(2026, 12, 1)) == [date(2026, 12, 1)]
    assert curves._window_dates("month", date(2026, 1, 31)) == [date(2026, 1, d) for d in range(1, 32)]
    assert curves._window_dates("day", date(2026, 12, 27)) == [date(2026, 12, 27)]

    today = date(2026, 12, 27)
    rows = [
        curves.DayRow(
            date=today - timedelta(days=d),
            total_up=100 + d,
            total_down=200 + d,
            wan_up=10 + d,
            wan_down=20 + d,
            lan_up=5 + d,
            lan_down=8 + d,
        ) for d in range(today.day)
    ]
    follow = curves.aggregate_series(rows, "month", family="wan", today=today, caliber="wan")
    assert follow.available is True and follow.fallback is False
    assert follow.up == sum(10 + d for d in range(27)) and follow.down == sum(20 + d for d in range(27))
    named = curves.aggregate_series(rows, "month", family="lan", today=today, caliber="wan")
    assert named.available is True and named.fallback is False
    assert named.up == sum(5 + d for d in range(27))


def test_hw_buckets_by_caliber_switch_r2(tmp_path):
    """F19: _hw 按 (day, caliber) 分桶, 当天先 total 后切 wan 不互钳, 按口径清零"""
    from helpers import make_manager

    today = date.today()
    cfg = _cfg(tmp_path, {"provider": "global_traffic_monitor_cpp", "caliber": "total"})
    mgr = make_manager(str(tmp_path / "state.json"), cfg=cfg)
    mod = mgr.host.get("traffic_snapshot")

    assert mod.publish_event(today.isoformat(), 9000, 18000, wan_up=300, wan_down=600) is True
    assert mod._hw == {(today.isoformat(), "total"): (9000, 18000)}

    cfg.traffic_source.caliber = "wan"
    assert mod.publish_event(today.isoformat(), 10000, 20000, wan_up=700, wan_down=1400) is True
    day_row = next(p for p in mgr.web.traffic_view["periods"] if p["period"] == "day")
    assert (day_row["up"], day_row["down"]) == (700, 1400), "较小公网值不得被 total 高水位钳住"
    assert mod._hw == {(today.isoformat(), "wan"): (700, 1400)}, "按日/口径清零, 不残留 total 桶"

    cfg.traffic_source.caliber = "total"
    assert mod.publish_event(today.isoformat(), 500, 800, wan_up=100, wan_down=200) is True
    day_row = next(p for p in mgr.web.traffic_view["periods"] if p["period"] == "day")
    assert (day_row["up"], day_row["down"]) == (500, 800), "切回 total 用自身口径水位, 与 wan 不互钳"
    assert mod._hw == {(today.isoformat(), "total"): (500, 800)}, "按日/口径清零, 不残留 wan 桶"
