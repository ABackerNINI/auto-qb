"""gtm-c++ × auto-qb 功能自检脚本(计划 26-12-20-2238 §04 D18 清单逐项机检).

只做**可机检项**: auto-qb 侧契约、配置键、口径聚合、规则变量、快照/事件、webui 代理与前端接线。
需要 Windows 采集服务 / 真机流量 / UAC / 2h 与 24h 长测的条目一律显式标 SKIP(真机项), 不伪造通过。
用法: `uv run python tools/global-traffic-monitor-cpp/scripts/functional_selfcheck.py`
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "src"))

from auto_qb.config.schema import fields as cfg_fields  # noqa: E402
from auto_qb.config import validation  # noqa: E402
from auto_qb.core import curves  # noqa: E402
from auto_qb.core.traffic_source import agent, paths  # noqa: E402
from auto_qb.rules.expr import env  # noqa: E402
from auto_qb.webui.server.routes import traffic_monitor as tm_routes  # noqa: E402

STATIC = ROOT / "src" / "auto_qb" / "webui" / "static" / "shared"
RESULTS: list[tuple[str, str, str]] = []


def check(name: str, fn) -> None:
    try:
        fn()
    except Exception as e:  # noqa: BLE001 - 自检逐项报原因, 不中断后续
        RESULTS.append(("FAIL", name, f"{type(e).__name__}: {e}"))
    else:
        RESULTS.append(("PASS", name, ""))


def skip(name: str, reason: str) -> None:
    RESULTS.append(("SKIP", name, reason))


def require(cond, msg: str) -> None:
    if not cond:
        raise AssertionError(msg)


# ---------- 1. 配置与键面 ----------
def cfg_check() -> None:
    require("global_traffic_monitor_cpp" in cfg_fields.TRAFFIC_SOURCE_PROVIDERS, "provider 缺第三枚举")
    require(set(cfg_fields.TRAFFIC_CALIBERS) == {"wan", "total"}, "caliber 枚举不符")
    require("caliber" in validation.KNOWN_TRAFFIC_SOURCE_KEYS, "KNOWN_TRAFFIC_SOURCE_KEYS 缺 caliber")
    require("global_traffic_monitor_cpp" in validation.KNOWN_TRAFFIC_SOURCE_KEYS, "缺 cpp 对象块")
    require(validation.KNOWN_TRAFFIC_SOURCE_CPP_KEYS == {"tool_dir", "tool_exe"}, "cpp 子键不符")
    surface = (ROOT / "tests" / "unit" / "fixtures" / "config_key_surface.txt").read_text(encoding="utf-8")
    require("traffic_source.caliber" in surface, "键面基线缺 caliber")


# ---------- 2. 第二指针目录与日序列 ----------
def pointer_check() -> None:
    require(agent.CPP_POINTER_DIR_NAME == "global-traffic-monitor-cpp", "指针目录名不符")
    require(agent.CPP_EXE_NAME == "global-traffic-monitor-cpp.exe", "exe 名不符")
    require(paths.CPP_DAT_FILE_NAME == "history_traffic.tsv", "日序列文件名不符")
    require(curves.TSV_SCHEMA == 1 and curves.TSV_HEADER.startswith("date\ttotal_up\t"), "tsv schema/头不符")


# ---------- 3. 三族严格窗口 / 缺口 / 导入日 ----------
def aggregation_check() -> None:
    from datetime import date
    day = date(2026, 12, 27)
    r1 = curves.DayRow(date=day, total_up=100, total_down=200, wan_up=60, wan_down=120, lan_up=40, lan_down=80)
    r2 = curves.DayRow(date=date(2026, 12, 26), total_up=10, total_down=20, wan_up=None, wan_down=None,
                       lan_up=None, lan_down=None, gap_count=2, gap_seconds=7.5, imported=True)
    rows, bad, meta = curves.parse_history_tsv(
        "# schema=1\n" + curves.TSV_HEADER + "\n"
        "2026-12-27\t100\t200\t60\t120\t40\t80\t0\t0\t\n"
        "2026-12-26\t10\t20\t-\t-\t-\t-\t2\t7.5\timported\n"
        "bad-line\n"
    )
    require(bad == 1 and len(rows) == 2 and rows[0].date == date(2026, 12, 26), "tsv 解析/坏行跳过失败")
    require(meta.get("schema") == 1, "schema 元信息缺失")
    strict = curves.aggregate_series(rows, "2D", "wan", day, caliber="wan", follow_caliber=False)
    require(strict.available is False, "窗口缺公网序列应整窗不可用")
    fallback = curves.aggregate_series(rows, "2D", "wan", day, caliber="wan")
    require(fallback.available and fallback.fallback and fallback.up == 110 and fallback.down == 220, "退回总量数值不符")
    lan = curves.aggregate_series([r2], "day", "lan", r2.date, caliber="wan", follow_caliber=False)
    require(lan.available is False, "GTM 导入日内网应不可用")
    imp_wan = curves.aggregate_series([r2], "day", "wan", r2.date, caliber="wan", follow_caliber=False)
    require(imp_wan.available is False, "导入日公网按总量计但窗口内公网列 '-' 应不可用")
    total = curves.aggregate_series(rows, "2D", "total", day, caliber="total", follow_caliber=False)
    require(total.up == 110 and total.down == 220, "总量族聚合不符")
    require(r1.value("wan", "up") == 60 and r2.gap_count == 2, "DayRow 取值/缺口字段不符")


# ---------- 4. 规则变量与门控 ----------
def rules_check() -> None:
    for family in curves.SERIES_FAMILIES:
        for period in ("today", "month"):
            for direction in ("upload", "download"):
                key = f"sys.{family}_{direction}_{period}"
                require(key in env.NAME_TABLE, f"规则变量表缺 {key}")
                require(key in env.GATED_NAMES, f"GATED_NAMES 缺 {key}")
    require("sys.download_month" in env.NAME_TABLE and "sys.download_month" in env.GATED_NAMES, "缺 sys.download_month")


# ---------- 5. 通知事件与代理 ----------
def webui_check() -> None:
    six = {"event_id": 1, "day": "2026-12-27", "ts": 1.0, "up_bytes": 1, "down_bytes": 2, "total_bytes": 3}
    old = tm_routes._parse_notify_event(six)
    require(old["wan_up_bytes"] is None and old["wan_available"] is None, "旧六键应 200 且新键为 None")
    new = tm_routes._parse_notify_event({**six, "wan_up_bytes": 1, "lan_up_bytes": 0, "wan_available": True})
    require(new["wan_available"] is True and new["lan_up_bytes"] == 0, "新四键解析失败")
    from fastapi import HTTPException
    try:
        tm_routes._parse_notify_event({**six, "wan_available": "bad"})
    except HTTPException as e:
        require(e.status_code == 400, "非法新键应 HTTPException(400)")
    else:
        raise AssertionError("非法新键应 400")
    src = (ROOT / "src" / "auto_qb" / "webui" / "server" / "routes" / "traffic_monitor.py").read_text(encoding="utf-8")
    for path in ('/api/traffic/monitor/collector', '/api/traffic/monitor/import'):
        require(f'@router.post("{path}")' in src, f"缺代理 {path}")
    require('TOOL_PROVIDERS = ("global_traffic_monitor", "global_traffic_monitor_cpp")' in src, "订阅判断未纳入新 provider")


# ---------- 5b. 采集服务动作代理契约(独立自检, 不重复 webui_check) ----------
def collector_check() -> None:
    from types import SimpleNamespace
    from fastapi import FastAPI, HTTPException
    from fastapi.testclient import TestClient
    from auto_qb.webui.server.context import WebContext

    ep = agent.ToolEndpoint(base_url="http://127.0.0.1:12345", token_path=str(ROOT / "monitor.token"))
    conf = SimpleNamespace(
        traffic_source=SimpleNamespace(provider="global_traffic_monitor_cpp", enabled=True),
        web=SimpleNamespace(enabled=True, port=8080),
    )
    status = {
        "state": "ready", "endpoint": ep, "version": "", "pid": 0, "data_dir": str(ROOT),
        "autostart_registered": False, "autostart_error": None, "error": "", "retry_s": 0,
        "claim_note": None,
    }
    manager = SimpleNamespace(
        config=conf,
        web=SimpleNamespace(touch=lambda: None),
        host=SimpleNamespace(get=lambda _name: SimpleNamespace(
            agent=SimpleNamespace(status=lambda _c: dict(status))
        )),
    )
    router = tm_routes.build_router(WebContext(manager))
    app = FastAPI()
    app.include_router(router)
    client = TestClient(app)
    orig_call, orig_read = tm_routes._call_tool, tm_routes._read_token
    tm_routes._read_token = lambda _p: "tok"
    try:
        state = {"code": 202, "payload": {"ok": True, "status": "accepted"}}

        def fake_call(base_url, path, method, token, payload=None, timeout=None):
            if path == "/status" and method == "GET":
                return 200, {"ok": True}
            require(path == "/collector" and method == "POST" and payload in
                    ({"action": "install"}, {"action": "upgrade"}, {"action": "uninstall"}), "collector 载荷不符")
            return state["code"], state["payload"]

        tm_routes._call_tool = fake_call
        for action in ("install", "upgrade", "uninstall"):
            r = client.post("/api/traffic/monitor/collector", json={"action": action})
            require(r.status_code == 202 and r.json()["status"] == "accepted", f"{action} 应 202")
        require(client.post("/api/traffic/monitor/collector", json={"action": "bogus"}).status_code == 400,
                "非法动作应 400")
        state["code"], state["payload"] = 400, {"error": "参数错"}
        require(client.post("/api/traffic/monitor/collector", json={"action": "install"}).status_code == 400,
                "工具 400 应原样透传")
        state["code"], state["payload"] = 501, {"error": "平台不支持"}
        require(client.post("/api/traffic/monitor/collector", json={"action": "uninstall"}).status_code == 501,
                "工具 501 应原样透传")
        route_fn = next(r.endpoint for r in router.routes if getattr(r, "path", "") == "/api/traffic/monitor/collector")
        try:
            route_fn({"action": "bogus"})
        except HTTPException as e:
            require(e.status_code == 400, "非法动作应 HTTPException(400)")
        else:
            raise AssertionError("非法动作应 HTTPException(400)")
    finally:
        tm_routes._call_tool, tm_routes._read_token = orig_call, orig_read


# ---------- 6. 前端接线 ----------
def frontend_check() -> None:
    card = (STATIC / "tpl" / "traffic-card.html").read_text(encoding="utf-8")
    for text in ("整机流量监视器 C++", "启用（需管理员确认）", "升级（需管理员确认）",
                 "卸载（需管理员确认）", "从 GTM 导入", "需要安装一个 Windows 服务",
                 "日常运行零提权", "不读流量内容", "不装的话只有总量口径"):
        require(text in card, f"设置页卡片缺 {text}")
    statusbar = (STATIC / "tpl" / "statusbar.html").read_text(encoding="utf-8")
    require("caliberHint" in statusbar and "ackCaliberHint" in statusbar, "状态栏可关闭提示缺失")
    require("todayCaliberView" in statusbar, "顶栏今日流量口径缺失")
    popovers = (STATIC / "tpl" / "popovers.html").read_text(encoding="utf-8")
    require("histFamilyItems" in popovers and "historyFamily" in popovers, "历史图口径切换缺失")
    tm_js = (STATIC / "config_hub_tm.js").read_text(encoding="utf-8")
    for text in ("tmCppStateText", "tmCppFlags", "tmCppCollectorAction", "tmGtmImport"):
        require(text in tm_js, f"config_hub_tm.js 缺 {text}")
    for skin in ("atlas", "console", "flux", "prism"):
        manifest = (ROOT / "src" / "auto_qb" / "webui" / "static" / skin / "index.html").read_text(encoding="utf-8")
        require("/shared/config_hub_tm.js" in manifest and "/shared/tpl/traffic-card.html" in manifest,
                f"{skin} 清单缺接线")


check("配置枚举、校验与键面基线", cfg_check)
check("第二指针目录与 endpoint.json schema=1", pointer_check)
check("history_traffic.tsv 解析、三族严格窗口、缺口与导入日", aggregation_check)
check("规则变量 12 个 + sys.download_month 与 GATED_NAMES", rules_check)
check("通知事件六键兼容与 /collector /import 代理", webui_check)
check("前端设置页卡片、状态栏提示、顶栏与历史图口径", frontend_check)
check("采集服务安装/升级/卸载/拒绝安装(代理契约与 202/400/501)", collector_check)

# 真机 / 长测项: 按交接 §5.4/§8 裁定保持未完, 绝不伪造通过
for item in (
    "内网访问(HTTP/内网拷贝): 内网列增长、公网列不动",
    "强制 IPv4/IPv6 公网下载: 公网列增长、内网列不动",
    "公网 DNS(IPv4/IPv6) 与网关 DNS 分桶",
    "回环传输不进桶、双栈访问网关落内网",
    "组播与广播(mDNS/SSDP)落内网",
    "IPv6 局域网设备(全球单播)落内网",
    "受控传输字节数精确相等(如 64 MiB)",
    "真机管理员确认安装/升级/卸载与拒绝安装",
    "停启服务后缺口计数与公网补记(真机)",
    "2 小时验收采集与 24 小时驻留",
):
    skip(item, "真机/长测项, 本轮按裁定不执行")

failed = [r for r in RESULTS if r[0] == "FAIL"]
for state, name, detail in RESULTS:
    print(f"[{state}] {name}" + (f" -- {detail}" if detail else ""))
print(f"自检汇总: PASS {sum(r[0] == 'PASS' for r in RESULTS)} / SKIP {sum(r[0] == 'SKIP' for r in RESULTS)} / FAIL {len(failed)}")
sys.exit(1 if failed else 0)
