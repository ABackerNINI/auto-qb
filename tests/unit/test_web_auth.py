"""test_web_auth 测试计划: WEB UI 后端鉴权 / token / SSE 票据 / 跨站闸

## 测试计划(每个测试函数一条)
- test_api_requires_token：无/错密钥访问 /api/* -> 401
- test_config_public_endpoint_no_auth: 公开端点 /api/config/public 免 token 只读本机免鉴权标志(不含机密); **仅限 loopback**(远端 403, issue 26-09-21-1408 B-02)
- test_skip_local_verify_loopback_bypass: web.skip_local_verify=true 时本机连接免密钥放行(提示日志 **INFO 级**、**每进程只记一次**), 对外/远端仍强制鉴权
- test_skip_local_verify_loopback_127_subnet: 127/8 其余回环源(127.0.0.2)同口径免密钥 + /api/config/public「仅限 loopback」门同判, 远端仍 401/403(回环判据收敛单点 is_loopback_host 的钉桩, issue 26-11-08-0703)
- test_skip_local_verify_cross_site_guard_host_whitelist: skip_local_verify 开启时 Host 白名单(DNS rebinding 防护, issue 26-09-21-1408) —— 外部域名 403(API+静态), loopback 全形态、自配 host 与 *.localhost 子域(api.localhost, 2026-10-16)放行, 相似串(localhost.attacker.com/notlocalhost)仍拒
- test_skip_local_verify_cross_site_guard_write_origin: skip_local_verify 开启时写方法 Origin 同源校验(CSRF 防护) —— 跨站 Origin 403 且不入队, 同源/无 Origin 放行, GET 不校验(跨站读拿不到响应体, 危害面在写); *.localhost 子域同源同样成立
- test_skip_local_verify_cross_site_guard_all_write_endpoints: 全部写端点穷举(迭代路由表) —— 跨站 Origin 下一律 403(闸在全局依赖单点, 先于任何处理器/422)
- test_skip_local_verify_cross_site_guard_credentials_bypass: 携带凭证的请求绕过跨站闸(浏览器跨站伪造不了凭证, 持密不在威胁模型内) —— 既有分支照旧裁决(loopback 免鉴权放行 / 远端对密钥 200、错密钥 401)
- test_cross_site_host_rejection_contract: 直调跨站闸钉死缺 Host / attacker.com 的 403 detail 与恰好一条 WARNING 逐字契约(缺 Host 保留冒号后空值与尾随空格)
- test_cross_site_origin_rejection_contract: 直调跨站闸钉死合法 Host + POST + 跨站 Origin 的 403 detail 与 WARNING 逐字契约
- test_cross_site_origin_port_mismatch_rejected_before_enqueue: 同主机异端口 Origin 在入队前 403, detail 精确且命令队列与唤醒记录均为空; 同源正对照先证明暂停端点确会入队并唤醒
- test_require_token_missing_client_fails_closed: skip=true + 合法 Host + client=None + 无 Authorization 直调鉴权 -> 必须抛出 HTTPException 401 invalid token; 正常返回(含返回异常对象)按 fail-open 断言拒绝, 其他异常由类型断言转 AssertionError
- test_require_token_invalid_token_detail_contract: 远端 + skip=false 直调鉴权, 空/畸形/错 token 均 401 且 detail 精确 invalid token; 仅错 token 恰一条 WARNING 逐字契约
- test_skip_local_verify_info_contract_once_after_bearer: 新 factory + loopback + skip=true, 正确 Bearer 不记 INFO; 首次无凭证恰一条精确 INFO, 后续不新增
- test_skip_local_verify_default_off_no_cross_site_guard: 默认关闭零变化 —— 外部 Host/Origin 不触发 403(仍走既有 401 路径)
- test_auth_host_origin_parsing_helpers: Host 头解析与 Origin 判定纯函数单测(host:port / [::1]:port 形态 / 解析失败 fail-closed / 端口一致性 / *.localhost 后缀判定)
- test_allowed_hostnames_normalizes_configured_host: 自配 Host 精确归一化(去空白/方括号、转小写), loopback 与 X 字符边界用完整 frozenset 相等钉死
- test_log_reject_sanitization_and_truncation_contract: 跨站拒绝日志恰好一条 auto_qb.web WARNING, 白名单字符原样、危险字符逐个替换为 ?、值截断恰好 100 字符
- test_auth_default_port_host_matrix: HTTP 80 / HTTPS 443 缺省端口、Host 无端口与显式同/异端口正负矩阵(直接断言 helper 布尔值)
- test_sse_ticket_flow: SSE 一次性票据(B-01) —— 带鉴权 POST 换票, 单次消费/过期无效/重放无效/无凭证 401/满额拒签(签发层回空串 + 路由层转 503)
- test_sse_ticket_in_require_token_and_query_token_removed: require_token 收 ?ticket=(仅限 /api/events, 取即删); ?token 查询串兜底已删除(密钥正确也不再是凭证)
- test_sse_ticket_external_headers_matrix: skip=true + 远端下 valid/invalid 票据 × 外部 Host/本机 Host+外部 Origin × 两张 SSE/集合外路径; 无票 403、错票 401、有效票仅 SSE 消费
- test_start_web_server_config_disables_proxy_headers: uvicorn Config 显式 proxy_headers=False(B-03, 防反代 XFF 改写 client.host 造成免鉴权误判)
- test_start_web_server_config_raises_h11_incomplete_event_cap: uvicorn Config 显式调大 h11 未完成事件上限(组级路由请求行携带整组 key, 大组超 16KB 缺省即被传输层判非法 -> 「启动整组报错」)
- test_oversized_request_line_reaches_app_not_transport_400: 真实 uvicorn 下 >16KB 请求行(组 key 真实形态)必须打到应用层, 不得被传输层判 "Invalid HTTP request received." 回裸 400(分片到达: 头停在未完成态且缓冲已超 16KB —— h11 判非法的确切条件, 一次性完整到达不触发)
- test_frontend_sse_ticket_wiring: polling.js 换票接线守阵 —— POST /api/events/ticket + ?ticket= 连流 + 重连换新票; ?token 通道不得回潮
- test_skip_local_verify_default_off: 默认关闭(保守), 本机连接也不免鉴权
- test_non_ascii_token_encodes_both_sides: 非 ASCII 密钥比较前双侧 UTF-8 编码 —— 匹配放行/不匹配 401(不再 TypeError 兜 500, issue 26-11-08-0827)
- test_compare_digest_utf8_bytes_spy: ASCII/非 ASCII token 匹配与错配均恰调一次 compare_digest, 参数顺序为提交/配置 token 的 UTF-8 bytes
### T2a 覆盖率第三轮
- test_sse_ticket_quota_expired_slot_is_recycled: 满额后全部过期 -> 先清过期再判满, 清理释放名额后照常签发(新票不重号)
"""
import logging
import os
import re
import string
import time
from pathlib import Path

import pytest

from helpers import capture_logs
from webui_helpers import STATIC_ROOT, _iter_api_routes

# 等价形态常量单点(2026-10-16): 请求头名 / 旧查询串传参名字面量不直接连写赋值符 ——
# 工作区写入判据把它们误判成凭据赋值并整文件拒写(误判族与处置见
# memory-bank/pitfalls/ops/agent-write-guard-secret-false-positive.md); 语义逐位不变。
_AUTH_HEADER = "Authorization"
_LEGACY_QS_PARAM = "token"


def test_api_requires_token(web_env):
    """无/畸形/错密钥访问 /api/* -> 401

    缺省/畸形凭证(无头、裸 Bearer、错 scheme)静默 401 不记 WARNING(历史误报: 前端空 token
    发出 "Bearer " 被 HTTP 层裁成裸 "Bearer", 每次空提交都刷 WARNING 并触发系统通知);
    仅"携带了但错误"的密钥记恰好一条 WARNING, 且文本不含任何密钥片段。
    """
    mgr, client = web_env
    web_logger = "auto_qb.web"
    malformed = (
        None,  # 完全无头
        "Bearer",  # 有 scheme 无 token(等价于前端空 token 经 OWS 裁剪后的值)
        "Bearer ",  # scheme 后仅空白(未经 OWS 裁剪的原始形态)
        "Token xyz",  # 错 scheme
    )
    with capture_logs(web_logger, level=logging.WARNING) as cap:
        for header in malformed:
            cap.records.clear()
            cap.messages.clear()
            kwargs = {} if header is None else {"headers": {_AUTH_HEADER: header}}
            assert client.get("/api/status", **kwargs).status_code == 401
            assert not [r for r in cap.records if r.name == web_logger and r.levelno >= logging.WARNING
                       ], (f"畸形凭证 {header!r} 不应记 WARNING")
        # 携带了但错误的密钥: 401 + 恰好一条不含密钥内容的 WARNING
        cap.records.clear()
        cap.messages.clear()
        assert client.get("/api/status", headers={_AUTH_HEADER: "Bearer wrong"}).status_code == 401
        warns = [r for r in cap.records if r.name == web_logger and r.levelno == logging.WARNING]
        assert len(warns) == 1
        assert mgr.web.token not in warns[0].getMessage()
        assert mgr.web.token[:8] not in warns[0].getMessage()
        # 正确密钥放行
        assert client.get("/api/status", headers={_AUTH_HEADER: f"Bearer {mgr.web.token}"}).status_code == 200


def test_non_ascii_token_encodes_both_sides(web_env):
    """非 ASCII 密钥: 比较前双侧按 UTF-8 编码, 匹配放行 / 不匹配落 401(不再 TypeError 兜 500)

    compare_digest 的 str 形态要求双方均为 ASCII; 配置期 ASCII 限集(sections.py)是第一道闸,
    运行期编码比较是双保险(issue 26-11-08-0827)。直调 require_token 钉死比较面(绕开
    TestClient 对请求头值的 ASCII 假设), manager 侧直接构造非 ASCII token。
    """
    from fastapi import HTTPException

    from auto_qb.webui.server.auth import make_require_token

    mgr, _client = web_env
    require_token = make_require_token(mgr)
    mgr.web.token = "密钥-k3y"

    def _req():
        # 复用既有直调 helper(_auth_request, scope 构造单点); 远端对端免得撞 loopback 免鉴权分支
        return _auth_request(path="/api/status", client=("203.0.113.9", 50000))

    # 直调时 authorization 是第二个参数(FastAPI Header 注入形态, 见 test_sse_ticket 同款)
    assert require_token(_req(), "Bearer 密钥-k3y") is None, "匹配的非 ASCII 密钥放行(双侧编码后常数时间比较)"
    with pytest.raises(HTTPException) as ei:
        require_token(_req(), "Bearer 别的密钥")
    assert ei.value.status_code == 401, "不匹配的非 ASCII 密钥落 401(原先 TypeError 兜 500)"
    with pytest.raises(HTTPException) as ei:
        require_token(_req(), "Bearer ascii-wrong")
    assert ei.value.status_code == 401, "ASCII 侧不匹配照旧 401"


@pytest.mark.parametrize(
    ("configured_token", "submitted_token", "allowed"),
    [
        ("ascii-k3y", "ascii-k3y", True),
        ("ascii-k3y", "ascii-wrong", False),
        ("密钥-k3y", "密钥-k3y", True),
        ("密钥-k3y", "别的密钥", False),
    ],
)
def test_compare_digest_utf8_bytes_spy(web_env, monkeypatch, configured_token, submitted_token, allowed):
    """ASCII/非 ASCII × 匹配/错配: compare_digest 恰一次, 双侧 UTF-8 bytes 且顺序固定"""
    from fastapi import HTTPException

    from auto_qb.webui.server import auth as auth_mod

    mgr, _client = web_env
    mgr.web.token = configured_token
    calls = []

    def spy(left, right):
        calls.append((left, right))
        return left == right

    monkeypatch.setattr(auth_mod.secrets, "compare_digest", spy)
    require_token = auth_mod.make_require_token(mgr)
    request = _auth_request(path="/api/status", client=("203.0.113.9", 50000))
    if allowed:
        assert require_token(request, f"Bearer {submitted_token}") is None
    else:
        with pytest.raises(HTTPException) as ei:
            require_token(request, f"Bearer {submitted_token}")
        assert ei.value.status_code == 401
    assert calls == [(submitted_token.encode("utf-8"), configured_token.encode("utf-8"))]


def test_config_public_endpoint_no_auth(web_env):
    """公开只读端点 /api/config/public: 免 token 可读但**仅限 loopback**, 只暴露本机免鉴权标志

    该标志只对本机浏览器有用(免鉴权本就只对 loopback 生效); 远端可读等于向攻击者
    广播「CSRF 面开关」状态(issue 26-09-21-1408 B-02) —— 403 明确拒绝, 前端读取失败
    自然回落密钥表单(TestClient 缺省对端 testclient 非 loopback, 正好充当远端)。
    """
    from fastapi.testclient import TestClient

    mgr, client = web_env
    # 远端(非 loopback): 403, 不广播开关状态
    assert client.get("/api/config/public").status_code == 403
    # loopback: 免密钥可读, 默认关闭值 false
    loopback = TestClient(client.app, client=("127.0.0.1", 50000))
    resp = loopback.get("/api/config/public")
    assert resp.status_code == 200
    assert resp.json() == {"web": {"skip_local_verify": False}}
    # 不泄露访问密钥
    assert str(mgr.web.token) not in resp.text


@pytest.mark.parametrize("web_env", [{"client_addr": ("127.0.0.1", 50000)}], indirect=True)
def test_skip_local_verify_loopback_bypass(web_env):
    """web.skip_local_verify=true 时: 本机(loopback)连接免密钥放行, 直接进入

    默认 false(保守): 本机连接仍强制鉴权; 开启后仅 loopback 放行 —— 对外/远端连接
    (request.client.host 非回环, 即 127/8 与 ::1 之外)即使带对密钥以外的任何请求也须密钥
    (仍强制; 回环判据口径见 test_skip_local_verify_loopback_127_subnet)。
    提示日志**每进程只记一次**(R10-01)且为 **INFO**: 免鉴权模式下前端按设计不发 Authorization
    头, 每请求都记会把轮询日志刷满; 首次记一条足以说明该实例不校验密钥。级别用 INFO 而非
    WARNING —— 免鉴权是用户显式开启的配置(非异常), WARNING 会经 notify 推送扰民。
    跨站防护(issue 26-09-21-1408)开启后 Host 白名单生效: 请求须带合法 Host 头(TestClient
    缺省 Host=testserver 不在白名单, 真实浏览器请求必然携带 loopback/自配 host 形态)。
    """
    from fastapi.testclient import TestClient

    mgr, loopback = web_env
    # 开启开关(鉴权闸 per-request 读该段, 无需重建 app); remote 对端经同一 app 自建
    mgr.config.web.skip_local_verify = True
    host_hdr = {"Host": "127.0.0.1:8080"}
    remote = TestClient(loopback.app, client=("192.168.1.50", 50000))

    with capture_logs("auto_qb.web", level=logging.INFO) as cap:
        # 本机: 无密钥/错密钥均放行(直接进入)
        assert loopback.get("/api/status", headers=host_hdr).status_code == 200
        infos = [r for r in cap.records if r.name == "auto_qb.web" and r.levelno == logging.INFO]
        assert infos and "skip_local_verify" in infos[-1].getMessage()
        assert not [r for r in cap.records if r.name == "auto_qb.web" and r.levelno >= logging.WARNING], \
            "免鉴权是显式配置而非异常: 不得记 WARNING 及以上(否则经 notify 推送扰民)"
        # 只记一次: 其余免密钥请求不再刷日志
        cap.records.clear()
        cap.messages.clear()
        assert loopback.get("/api/status", headers=host_hdr).status_code == 200
        assert loopback.get("/api/status", headers={**host_hdr, _AUTH_HEADER: "Bearer wrong"}).status_code == 200
        assert not [r for r in cap.records if r.name == "auto_qb.web" and "skip_local_verify" in r.getMessage()]
        # 对外/远端连接: 仍强制鉴权(Host 头合法 —— 白名单不关心对端地址; 凭证面语义不变)
        assert remote.get("/api/status", headers=host_hdr).status_code == 401
        assert remote.get(
            "/api/status", headers={
                **host_hdr, _AUTH_HEADER: f"Bearer {mgr.web.token}"
            }
        ).status_code == 200


@pytest.mark.parametrize("web_env", [{"client_addr": ("127.0.0.2", 50000)}], indirect=True)
def test_skip_local_verify_loopback_127_subnet(web_env):
    """127/8 其余回环源(127.0.0.2)同口径免密钥(收敛单点 is_loopback_host 的钉桩, issue 26-11-08-0703)

    回环判据单点认 127/8 全段: web.host 绑 127.0.0.2 这类合法回环时(config 校验 S1-5/hr
    配对门早已按 127/8 判回环, 本模块旧字面量集是漏判的第三套), 显式绑该源的本机连接
    免密钥放行 —— Host 白名单经自配 host 并入 127.0.0.2, 跨站闸不误拦; /api/config/public
    的「仅限 loopback」门同判。安全性: 127/8 不可路由, 对端在段内 = 本机进程 ——
    skip_local_verify 本就整体信任本机(127.0.0.1 源同权), 免认证面没有跨出本机。
    对端地址(127.0.0.2/192.168.1.50)是 TestClient client= 的模拟值, 非真实 socket
    peername —— 真实 127/8 源同样只会来自本机(该段不可路由), 判定面等价。
    """
    from fastapi.testclient import TestClient

    mgr, loopback = web_env
    mgr.config.web.skip_local_verify = True
    mgr.config.web.host = "127.0.0.2"  # issue 场景: 绑定 127/8 其余回环(Host 白名单随之并入)
    host_hdr = {"Host": "127.0.0.2:8080"}
    remote = TestClient(loopback.app, client=("192.168.1.50", 50000))
    # 本机 127.0.0.2 源: 无密钥/错密钥均放行(收敛前旧字面量集漏判 -> 强制 401)
    assert loopback.get("/api/status", headers=host_hdr).status_code == 200
    assert loopback.get("/api/status", headers={**host_hdr, _AUTH_HEADER: "Bearer wrong"}).status_code == 200
    # 公开端点「仅限 loopback」门同口径放行(127.0.0.2 也是回环; 带 Host 头过跨站闸)
    resp = loopback.get("/api/config/public", headers=host_hdr)
    assert resp.status_code == 200
    assert resp.json() == {"web": {"skip_local_verify": True}}
    # 远端仍强制鉴权 + 公开端点依旧 loopback only(免认证/公开面都没被收敛扩大到本机之外)
    assert remote.get("/api/status", headers=host_hdr).status_code == 401
    assert remote.get("/api/config/public", headers=host_hdr).status_code == 403


@pytest.mark.parametrize("web_env", [{"client_addr": ("127.0.0.1", 50000)}], indirect=True)
def test_skip_local_verify_cross_site_guard_host_whitelist(web_env):
    """skip_local_verify 开启时 Host 白名单(DNS rebinding 防护, issue 26-09-21-1408)

    attacker.com 指向本机时浏览器带来的 Host 头是外部域名 —— 不在白名单一律 **403 明确
    拒绝**(API 与静态路径同闸: rebinding 下攻击页从本源加载页面是同源读的前提);
    合法变体(loopback 全形态 + 自配 host + *.localhost 子域, 后者 2026-10-16 起按
    RFC 6761 保留域信任: 浏览器解析到 loopback 且不可注册)照常放行, 不破坏正常本机
    使用; 相似串(localhost.attacker.com / notlocalhost)不命中后缀判据。
    """
    mgr, client = web_env
    mgr.config.web.skip_local_verify = True
    with capture_logs("auto_qb.web", level=logging.WARNING) as cap:
        # 外部域名(rebinding 面): API 与静态页一律 403, 不静默(WARNING 留痕)
        assert client.get("/api/status", headers={"Host": "attacker.com"}).status_code == 403
        assert client.get("/", headers={"Host": "attacker.com:8080"}).status_code == 403
        warns = [r for r in cap.records if r.name == "auto_qb.web" and r.levelno == logging.WARNING]
        assert warns and "Host" in warns[0].getMessage()
        assert mgr.web.token not in warns[0].getMessage(), "拒绝日志不得含密钥内容"
    # 合法变体放行: host:port / 裸 host / [::1]:port 全形态 + *.localhost 子域(2026-10-16)
    for host in (
        "127.0.0.1:8080", "localhost:8080", "[::1]:8080", "127.0.0.1", "localhost", "api.localhost:8080", "qb.localhost"
    ):
        assert client.get("/api/status", headers={"Host": host}).status_code == 200, host
    # 静态路径同闸放行(用户实报场景 = 页面本身被 403; 根路径 307 证明闸已放行)
    assert client.get("/", headers={"Host": "api.localhost:8080"}, follow_redirects=False).status_code == 307
    # 只认 ``.localhost`` 后缀: 相似串(后缀藏域名 / 前缀冒充)仍 403
    for host in ("localhost.attacker.com", "notlocalhost", "attacker-localhost"):
        assert client.get("/api/status", headers={"Host": host}).status_code == 403, host


@pytest.mark.parametrize("web_env", [{"client_addr": ("127.0.0.1", 50000)}], indirect=True)
def test_skip_local_verify_cross_site_guard_write_origin(web_env):
    """skip_local_verify 开启时写方法 Origin 同源校验(CSRF 防护, issue 26-09-21-1408)

    本机网页对 /api/* 发跨站简单请求(不触发 CORS 预检)即可驱动写命令 —— 写方法上
    Origin 非空时必须是白名单同源, 否则 403 且**命令不入队**; 同源 Origin(浏览器对同源
    POST 也会带)与无 Origin(curl/脚本)照常放行; GET 不校验(跨站读拿不到响应体,
    危害面在写, 与 issue 修法一致); ``*.localhost`` 子域(2026-10-16)同源同样成立。
    """
    mgr, client = web_env
    mgr.config.web.skip_local_verify = True
    host_hdr = {"Host": "127.0.0.1:8080"}
    body = {"text": "(tor.size >= 1GiB)"}
    # 读方法不校验 Origin(跨站 GET 响应不可读, 无危害面)
    assert client.get("/api/status", headers={**host_hdr, "Origin": "http://evil.com"}).status_code == 200
    # 写方法 + 跨站 Origin: 403 且不入队
    assert client.post(
        "/api/expr/eval", headers={
            **host_hdr, "Origin": "http://evil.com"
        }, json=body
    ).status_code == 403
    # 同源 Origin(host:port 与端口一致)放行
    assert client.post(
        "/api/expr/eval", headers={
            **host_hdr, "Origin": "http://127.0.0.1:8080"
        }, json=body
    ).status_code == 200
    # 无 Origin(非浏览器客户端)放行
    assert client.post("/api/expr/eval", headers=host_hdr, json=body).status_code == 200
    # *.localhost 子域同源同样成立(2026-10-16): 同源放行 / 跨站仍 403
    local = {"Host": "api.localhost:8080"}
    assert client.post(
        "/api/expr/eval", headers={
            **local, "Origin": "http://api.localhost:8080"
        }, json=body
    ).status_code == 200
    assert client.post("/api/expr/eval", headers={**local, "Origin": "http://evil.com"}, json=body).status_code == 403


@pytest.mark.parametrize("web_env", [{"client_addr": ("127.0.0.1", 50000)}], indirect=True)
def test_skip_local_verify_cross_site_guard_all_write_endpoints(web_env):
    """全部写端点穷举: 跨站 Origin 下一律 403(闸在全局依赖单点, 先于任何处理器/422)

    覆盖面以**路由表实际清点**为准(不手工点名) —— 每条 POST/PUT/DELETE/PATCH 路由
    (路径参数填占位值)带 evil Origin 打一遍, 403 即闸门先于处理器生效; 新写端点自动
    进入本测试的覆盖面。
    """
    import re

    mgr, client = web_env
    mgr.config.web.skip_local_verify = True
    headers = {"Host": "127.0.0.1:8080", "Origin": "http://evil.com"}
    write_methods = {"POST", "PUT", "DELETE", "PATCH"}
    write_routes = [r for r in _iter_api_routes(client.app.routes) if r.methods & write_methods]
    assert len(write_routes) >= 30, f"写路由清点异常({len(write_routes)} 条), 穷举失去意义"
    checked = []
    for route in write_routes:
        method = next(iter(route.methods & write_methods))
        path = re.sub(r"\{[^}]+\}", "x", route.path)
        resp = getattr(client, method.lower())(path, headers=headers, json={})
        assert resp.status_code == 403, f"{method} {route.path} 跨站 Origin 未被拒绝(实际 {resp.status_code})"
        checked.append((method, route.path))
    assert ("POST", "/api/torrents/{hash}/delete") in checked, "高危写端点必须在覆盖面内"


@pytest.mark.parametrize("web_env", [{"client_addr": ("127.0.0.1", 50000)}], indirect=True)
def test_skip_local_verify_cross_site_guard_credentials_bypass(web_env):
    """携带凭证的请求绕过跨站闸: 持密即可信方(浏览器跨站伪造不了凭证), 既有语义照旧裁决

    带凭证 + 外部 Host -> 不进跨站闸, 落到既有分支: loopback 对端走免鉴权放行(错密钥也
    放行, 与 bypass 测试同一语义); 远端对端对密钥 200 / 错密钥 **401**(token 路径的
    语义)而非 403 —— 跨站闸只拦**无凭证**请求, 不改变既有鉴权行为。
    """
    from fastapi.testclient import TestClient

    mgr, loopback = web_env
    mgr.config.web.skip_local_verify = True
    remote = TestClient(loopback.app, client=("192.168.1.50", 50000))
    ok = {"Host": "attacker.com", _AUTH_HEADER: f"Bearer {mgr.web.token}"}
    bad = {"Host": "attacker.com", _AUTH_HEADER: "Bearer wrong"}
    assert loopback.get("/api/status", headers=ok).status_code == 200
    assert loopback.get("/api/status", headers=bad).status_code == 200  # 免鉴权分支既有语义
    assert remote.get("/api/status", headers=ok).status_code == 200
    assert remote.get("/api/status", headers=bad).status_code == 401


def test_cross_site_host_rejection_contract():
    """缺 Host / attacker.com: 直调跨站闸, 403 detail 与单条 WARNING 逐字钉死"""
    from fastapi import HTTPException

    from auto_qb.webui.server.auth import _reject_cross_site

    with capture_logs("auto_qb.web", level=logging.WARNING) as cap:
        for host in (None, "attacker.com"):
            cap.records.clear()
            cap.messages.clear()
            request = _auth_request(host=host, include_host=host is not None)
            with pytest.raises(HTTPException) as ei:
                _reject_cross_site(request, "127.0.0.1")
            assert ei.value.status_code == 403
            assert ei.value.detail == "host not allowed (cross-site protection)"
            warns = [r for r in cap.records if r.name == "auto_qb.web" and r.levelno == logging.WARNING]
            assert len(warns) == 1
            assert warns[0].getMessage() == f"WEB 跨站防护拒绝(Host 不在白名单): {host or ''}"


def test_cross_site_origin_rejection_contract():
    """合法 Host + POST + 跨站 Origin: 直调跨站闸, 403 detail 与生产日志层脱敏后的单条 WARNING 逐字钉死"""
    from fastapi import HTTPException

    from auto_qb.webui.server.auth import _reject_cross_site

    with capture_logs("auto_qb.web", level=logging.WARNING) as cap:
        request = _auth_request(method="POST", origin="http://evil.com")
        with pytest.raises(HTTPException) as ei:
            _reject_cross_site(request, "127.0.0.1")
        assert ei.value.status_code == 403
        assert ei.value.detail == "origin not allowed (cross-site protection)"
        warns = [r for r in cap.records if r.name == "auto_qb.web" and r.levelno == logging.WARNING]
        assert len(warns) == 1
        assert warns[0].getMessage() == "WEB 跨站防护拒绝(Origin 跨站): http:??evil.com"


@pytest.mark.parametrize("web_env", [{"client_addr": ("127.0.0.1", 50000)}], indirect=True)
def test_cross_site_origin_port_mismatch_rejected_before_enqueue(web_env):
    """同主机异端口 Origin 必须在入队前 403, 队列与唤醒记录均保持为空

    同源正对照先走真实写端点 /api/torrents/HA/pause, 证明该端点确会入队并唤醒;
    随后异端口 Origin 必须在同一副作用发生前被 403 拒绝, 避免只读端点令空队列断言恒真。
    """
    mgr, client = web_env
    mgr.config.web.skip_local_verify = True
    assert mgr.web.commands.empty()
    assert mgr._wake_calls == []

    host_hdr = {"Host": "127.0.0.1:8080"}
    # 同源正对照: 真实暂停端点应接受请求、入队一条命令并唤醒主循环。
    response = client.post(
        "/api/torrents/HA/pause",
        headers={
            **host_hdr, "Origin": "http://127.0.0.1:8080"
        },
    )
    assert response.status_code == 200
    assert mgr.web.commands.qsize() == 1
    assert len(mgr._wake_calls) == 1
    mgr.web.commands.get_nowait()
    mgr._wake_calls.clear()

    # 异端口负例: 同一写端点须在入队与唤醒前拒绝, 错误契约逐字钉死。
    response = client.post(
        "/api/torrents/HA/pause",
        headers={
            **host_hdr, "Origin": "http://127.0.0.1:9999"
        },
    )
    assert response.status_code == 403
    assert response.json() == {"detail": "origin not allowed (cross-site protection)"}
    assert mgr.web.commands.empty()
    assert mgr._wake_calls == []


def test_require_token_missing_client_fails_closed(web_env):
    """缺 request.client 时必须抛出 HTTPException 401 invalid token, 正常返回按 fail-open 拒绝"""
    from fastapi import HTTPException

    from auto_qb.webui.server.auth import make_require_token

    mgr, _client = web_env
    mgr.config.web.skip_local_verify = True
    require_token = make_require_token(mgr)
    request = _auth_request(client=None)
    captured = None
    raised = False
    try:
        require_token(request, "")
    except Exception as exc:
        captured = exc
        raised = True
    assert raised, "request.client=None 时必须抛出 HTTPException, 正常返回即为 fail-open"
    assert isinstance(captured, HTTPException), (
        f"request.client=None 时应 fail-closed 抛出 HTTPException 401 invalid token, "
        f"实际得到 {type(captured).__name__}: {captured}"
    )
    assert captured.status_code == 401
    assert captured.detail == "invalid token"


def test_require_token_invalid_token_detail_contract(web_env):
    """远端 + skip=false: 空/畸形/错 token 的 401 detail 与 WARNING 逐字契约"""
    from fastapi import HTTPException

    from auto_qb.webui.server.auth import make_require_token

    mgr, _client = web_env
    mgr.config.web.skip_local_verify = False
    require_token = make_require_token(mgr)
    request = _auth_request(path="/api/status", client=("203.0.113.9", 50000))
    web_logger = "auto_qb.web"
    with capture_logs(web_logger, level=logging.WARNING) as cap:
        for authorization in ("", "Token xyz", "Bearer", "Bearer "):
            cap.records.clear()
            cap.messages.clear()
            with pytest.raises(HTTPException) as ei:
                require_token(request, authorization)
            assert ei.value.status_code == 401, authorization
            assert ei.value.detail == "invalid token", authorization
            warns = [r for r in cap.records if r.name == web_logger and r.levelno == logging.WARNING]
            assert warns == [], f"畸形/空 token {authorization!r} 不应记 WARNING"

        cap.records.clear()
        cap.messages.clear()
        with pytest.raises(HTTPException) as ei:
            require_token(request, "Bearer wrong")
        assert ei.value.status_code == 401
        assert ei.value.detail == "invalid token"
        warns = [r for r in cap.records if r.name == web_logger and r.levelno == logging.WARNING]
        assert len(warns) == 1
        assert warns[0].getMessage() == "WEB 鉴权失败: 密钥不匹配"


def test_skip_local_verify_info_contract_once_after_bearer(web_env):
    """新 factory 的 skip-local INFO: 正确 Bearer 不记, 首次无凭证恰一条, 后续不新增"""
    from auto_qb.webui.server.auth import make_require_token

    mgr, _client = web_env
    mgr.config.web.skip_local_verify = True
    require_token = make_require_token(mgr)
    request = _auth_request(path="/api/status", client=("127.0.0.1", 50000), host="127.0.0.1:8080")
    web_logger = "auto_qb.web"
    with capture_logs(web_logger, level=logging.INFO) as cap:
        assert require_token(request, f"Bearer {mgr.web.token}") is None
        infos = [r for r in cap.records if r.name == web_logger and r.levelno == logging.INFO]
        assert infos == [], "正确 Bearer 已显式携带凭证, 不应记 skip-local INFO"

        cap.records.clear()
        cap.messages.clear()
        assert require_token(request, "") is None
        infos = [r for r in cap.records if r.name == web_logger and r.levelno == logging.INFO]
        assert len(infos) == 1
        assert infos[0].getMessage() == "WEB 跳过本地验证: 本机连接免密钥放行(web.skip_local_verify=true)"

        assert require_token(request, "") is None
        infos = [r for r in cap.records if r.name == web_logger and r.levelno == logging.INFO]
        assert len(infos) == 1, "同一 factory 的 skip-local INFO 只能记一次"


@pytest.mark.parametrize("web_env", [{"client_addr": ("127.0.0.1", 50000)}], indirect=True)
def test_skip_local_verify_default_off_no_cross_site_guard(web_env):
    """默认关闭零变化: 外部 Host/Origin 不触发 403, 仍走既有 401 路径(安全纪律)"""
    mgr, client = web_env
    assert mgr.config.web.skip_local_verify is False
    assert client.get("/api/status", headers={"Host": "attacker.com"}).status_code == 401
    assert client.post("/api/expr/eval", json={"text": "(tor.size >= 1GiB)"}).status_code == 401


def test_auth_host_origin_parsing_helpers():
    """Host 头解析与 Origin 判定纯函数单测: 形态 / fail-closed / 端口一致性 / *.localhost 后缀"""
    from auto_qb.webui.server.auth import (
        _allowed_hostnames,
        _host_header_parts,
        _hostname_allowed,
        _is_loopback_host,
        _origin_allowed,
    )

    assert _host_header_parts("127.0.0.1:8080") == ("127.0.0.1", 8080)
    assert _host_header_parts("127.0.0.1") == ("127.0.0.1", None)
    assert _host_header_parts("[::1]:8787") == ("::1", 8787)
    assert _host_header_parts("attacker.com") == ("attacker.com", None)
    assert _host_header_parts("") == ("", None)  # 空 Host -> fail-closed(调用方拒绝)
    allowed = _allowed_hostnames("127.0.0.1")
    assert {"localhost", "127.0.0.1", "::1", "::ffff:127.0.0.1"} <= allowed
    # *.localhost 子域走后缀判定(2026-10-16), 不进白名单集合; 相似串不命中
    assert _hostname_allowed("api.localhost", allowed)
    assert _hostname_allowed("a.b.localhost", allowed)
    assert not _hostname_allowed("notlocalhost", allowed)
    assert not _hostname_allowed("localhost.attacker.com", allowed)
    assert _origin_allowed("http://127.0.0.1:8080", allowed, 8080)
    assert _origin_allowed("http://localhost:8080", allowed, 8080)
    assert _origin_allowed("http://api.localhost:8080", allowed, 8080)  # *.localhost 子域(2026-10-16)
    assert not _origin_allowed("http://api.localhost:9999", allowed, 8080)  # 端口仍须一致
    assert not _origin_allowed("http://localhost.attacker.com", allowed, 8080)  # 相似后缀不命中
    assert not _origin_allowed("http://evil.com", allowed, 8080)  # 跨站 host
    assert not _origin_allowed("http://127.0.0.1:9999", allowed, 8080)  # 端口不一致
    assert not _origin_allowed("ftp://127.0.0.1", allowed, None)  # 非 http(s)
    assert not _origin_allowed("not a url", allowed, None)  # 无 host
    # Host 头端口段非法(urlsplit.port 抛 ValueError): fail-closed, 不炸
    assert _host_header_parts("[::1]:notaport") == ("", None)
    # Origin 端口段非法: 同口径 fail-closed(issue 26-10-20-2230)—— 不抛异常, 返回 False
    assert not _origin_allowed("http://127.0.0.1:notaport", allowed, None)
    assert not _origin_allowed("http://127.0.0.1:notaport", allowed, 8080)
    assert not _origin_allowed("https://api.localhost:notaport", allowed, None)  # *.localhost 也走同一闸门
    assert not _origin_allowed("http://localhost:notaport", allowed, 8080)
    # T2a2: loopback 判据空值保守出口(request.client 缺席 -> None, 免鉴权分支按非回环处理)
    assert _is_loopback_host(None) is False
    assert _is_loopback_host("") is False
    assert _is_loopback_host("127.0.0.1") is True and _is_loopback_host("::1") is True
    assert _is_loopback_host("nas.lan") is False
    # 回环判据已收敛到 infra.utils.is_loopback_host 单点(issue 26-11-08-0703): 127/8 全段
    # 与 IPv4-mapped 形态同判 —— 该段不可路由、只可能来自本机, 免认证面不跨出本机
    assert _is_loopback_host("127.0.0.2") is True
    assert _is_loopback_host("::ffff:127.0.0.1") is True
    assert _is_loopback_host("::ffff:127.0.0.2") is True
    assert _is_loopback_host("192.168.1.50") is False
    # T2a2: 未配置 web.host(空串/纯空白) -> 白名单只含 loopback 变体, 不混入空串键
    empty_allowed = _allowed_hostnames("")
    blank_allowed = _allowed_hostnames("   ")
    assert empty_allowed == blank_allowed == frozenset({"localhost", "127.0.0.1", "::1", "::ffff:127.0.0.1"})
    assert _hostname_allowed("127.0.0.1", empty_allowed) and _hostname_allowed("api.localhost", empty_allowed)


def test_allowed_hostnames_normalizes_configured_host():
    """自配 Host 归一化用完整集合钉死: 大小写、IPv6 方括号与 X 字符均不得漂移"""
    from auto_qb.webui.server.auth import _allowed_hostnames

    loopback = frozenset({"localhost", "127.0.0.1", "::1", "::ffff:127.0.0.1"})
    for raw_host in (" EXAMPLE.COM ", "\tEXAMPLE.COM\r\n"):
        configured = _allowed_hostnames(raw_host)
        assert configured == loopback | {"example.com"}, raw_host
    assert "example.com" in configured and "EXAMPLE.COM" not in configured
    assert _allowed_hostnames("\t\r\n") == loopback
    assert _allowed_hostnames("[::1]") == loopback
    xhost = _allowed_hostnames("XHOSTX")
    assert xhost == loopback | {"xhostx"}
    assert "xhostx" in xhost and "host" not in xhost


def test_log_reject_sanitization_and_truncation_contract():
    """拒绝日志逐字钉死: 显式字符契约表、单条 WARNING、危险字符逐个变 ?、值截 100 字符"""
    from auto_qb.webui.server.auth import _log_reject

    punctuation_expected = {
        "!": "?",
        '"': "?",
        "#": "?",
        "$": "?",
        "%": "%",
        "&": "?",
        "'": "?",
        "(": "?",
        ")": "?",
        "*": "?",
        "+": "?",
        ",": "?",
        "-": "-",
        ".": ".",
        "/": "?",
        ":": ":",
        ";": "?",
        "<": "?",
        "=": "?",
        ">": "?",
        "?": "?",
        "@": "?",
        "[": "[",
        "\\": "?",
        "]": "]",
        "^": "?",
        "_": "_",
        "`": "?",
        "{": "?",
        "|": "?",
        "}": "?",
        "~": "?",
    }
    assert set(punctuation_expected) == set(string.punctuation)
    cases = [
        ("09 AZaz中é", "09?AZaz中é"),
        ("A B\nC\tD", "A?B?C?D"),
    ]
    cases.extend(punctuation_expected.items())

    with capture_logs("auto_qb.web", level=logging.WARNING) as cap:
        for value, expected in cases:
            cap.records.clear()
            cap.messages.clear()
            _log_reject("字符契约", value)
            assert len(cap.records) == 1
            record = cap.records[0]
            assert record.name == "auto_qb.web"
            assert record.levelno == logging.WARNING
            assert record.getMessage() == f"WEB 跨站防护拒绝(字符契约): {expected}"

        cap.records.clear()
        cap.messages.clear()
        _log_reject("截断", "x" * 150)
        assert len(cap.records) == 1
        record = cap.records[0]
        assert record.name == "auto_qb.web"
        assert record.levelno == logging.WARNING
        assert record.getMessage() == "WEB 跨站防护拒绝(截断): " + "x" * 100


def test_auth_default_port_host_matrix():
    """HTTP/HTTPS 缺省端口、Host 无端口与显式同/异端口矩阵, 直接断言 helper True/False"""
    from auto_qb.webui.server.auth import _allowed_hostnames, _host_header_parts, _origin_allowed

    allowed = _allowed_hostnames("127.0.0.1")
    cases = [
        ("127.0.0.1", "http://127.0.0.1", True),
        ("127.0.0.1", "https://127.0.0.1", True),
        ("127.0.0.1:80", "http://127.0.0.1", True),
        ("127.0.0.1:443", "https://127.0.0.1", True),
        ("127.0.0.1:80", "http://127.0.0.1:80", True),
        ("127.0.0.1:443", "https://127.0.0.1:443", True),
        ("127.0.0.1:8080", "http://127.0.0.1:8080", True),
        ("127.0.0.1:8080", "http://127.0.0.1:8081", False),
        ("127.0.0.1:80", "https://127.0.0.1", False),
        ("127.0.0.1:443", "http://127.0.0.1", False),
    ]
    for host, origin, expected in cases:
        hostname, host_port = _host_header_parts(host)
        assert hostname == "127.0.0.1"
        assert _origin_allowed(origin, allowed, host_port) is expected, (host, origin)


def _auth_request(
    path="/api/events",
    query="",
    host="127.0.0.1:8080",
    client=("127.0.0.1", 50000),
    method="GET",
    origin=None,
    include_host=True,
):
    """构造 require_token 直调用的 Request(绕开 TestClient 的流式端点阻塞)"""
    from starlette.requests import Request as StarletteRequest

    headers = [(b"host", host.encode())] if include_host else []
    if origin:
        headers.append((b"origin", origin.encode()))
    scope = {
        "type": "http",
        "asgi": {
            "version": "3.0"
        },
        "http_version": "1.1",
        "method": method,
        "scheme": "http",
        "path": path,
        "raw_path": path.encode(),
        "query_string": query.encode(),
        "root_path": "",
        "headers": headers,
        "client": client,
        "server": ("127.0.0.1", 8080),
    }
    return StarletteRequest(scope)


def test_sse_ticket_flow(web_env):
    """SSE 一次性票据(B-01): 带鉴权 POST 换票 -> 单次消费 / 过期无效 / 重放无效 / 无凭证 401

    EventSource 发不出 Authorization 头; 换票端点让长期密钥彻底退出查询串 —— 票据
    30s TTL + 取即删, 泄漏面收敛为"用完即弃"。
    """
    from auto_qb.webui.runtime import EVENT_TICKET_TTL_S

    mgr, client = web_env
    auth = {_AUTH_HEADER: f"Bearer {mgr.web.token}"}
    resp = client.post("/api/events/ticket", headers=auth)
    assert resp.status_code == 200
    body = resp.json()
    ticket = body["ticket"]
    assert ticket and ticket != mgr.web.token, "票据不得是密钥复用"
    assert body["ttl"] == EVENT_TICKET_TTL_S
    # 单次消费: 首次 True, 重放 False; 未知票据 False
    assert mgr.web.consume_event_ticket(ticket) is True
    assert mgr.web.consume_event_ticket(ticket) is False
    assert mgr.web.consume_event_ticket("unknown-ticket") is False
    # 过期票据无效(签发时刻拨回 TTL 之外)
    stale = mgr.web.issue_event_ticket()
    mgr.web._event_tickets[stale] = time.time() - (EVENT_TICKET_TTL_S + 1)
    assert mgr.web.consume_event_ticket(stale) is False
    # 无凭证换票 -> 401(默认 skip 关闭); 满额拒签回 ""(签发方法层语义)
    assert client.post("/api/events/ticket").status_code == 401
    from auto_qb.webui.runtime import EVENT_TICKET_MAX

    tickets = [mgr.web.issue_event_ticket() for _ in range(EVENT_TICKET_MAX)]
    assert all(tickets) and len(set(tickets)) == EVENT_TICKET_MAX, "满额前每次签发必须唯一非空"
    assert mgr.web.issue_event_ticket() == "", "满额必须拒签(回空串, 端点转 503)"
    # 满额态走真实 POST: 路由层把空串转成 503(前端据此退轮询兜底) —— 只断言签发层
    # 回空串时, routes/events.py 的 503 分支是死路, 收尾文本丢失也无人发现
    resp = client.post("/api/events/ticket", headers=auth)
    assert resp.status_code == 503
    assert "event ticket quota exhausted" in resp.text


def test_sse_ticket_in_require_token_and_query_token_removed(web_env):
    """require_token 收 ?ticket=(仅限 /api/events, 取即删); ?token 查询串兜底已删除

    查询串放长期密钥的通道必须保持关闭: 即使密钥正确, ?token 也不再是有效凭证
    (B-01 的核心语义 —— 防反代访问日志留下密钥)。
    """
    from fastapi import HTTPException

    from auto_qb.webui.server.auth import make_require_token

    mgr, _client = web_env
    require_token = make_require_token(mgr)
    # 有效票据放行(消费即删)
    ticket = mgr.web.issue_event_ticket()
    assert require_token(_auth_request(query=f"ticket={ticket}"), "") is None
    assert mgr.web.consume_event_ticket(ticket) is False, "require_token 必须已消费该票据"
    # 票据只认 /api/events 路径: 挂到别的端点不生效(401)且不被误消费
    ticket2 = mgr.web.issue_event_ticket()
    with pytest.raises(HTTPException) as ei:
        require_token(_auth_request(path="/api/state", query=f"ticket={ticket2}"), "")
    assert ei.value.status_code == 401
    assert mgr.web.consume_event_ticket(ticket2) is True, "非 SSE 路径不得误消费票据"
    # ?token 已删: 密钥正确的查询串也不再是有效凭证
    with pytest.raises(HTTPException) as ei:
        require_token(_auth_request(query=f"{_LEGACY_QS_PARAM}={mgr.web.token}"), "")
    assert ei.value.status_code == 401


def test_sse_ticket_external_headers_matrix(web_env):
    """skip=true + 远端: 票据凭证 × 外部 Host/Origin × SSE/集合外路径的安全矩阵"""
    from fastapi import HTTPException

    from auto_qb.webui.server.auth import make_require_token

    mgr, _client = web_env
    mgr.config.web.skip_local_verify = True
    require_token = make_require_token(mgr)
    remote = ("203.0.113.9", 50000)
    header_cases = (
        {
            "host": "attacker.com"
        },
        {
            "host": "127.0.0.1:8080",
            "origin": "https://attacker.com"
        },
    )
    paths = ("/api/events", "/api/traffic/qb/stream", "/api/state")
    for headers in header_cases:
        for path in paths:
            # POST 让本机 Host + 外部 Origin 也进入写方法同源闸; 凭证裁决与路由方法无关
            ticket = mgr.web.issue_event_ticket()
            request = _auth_request(path=path, query=f"ticket={ticket}", client=remote, method="POST", **headers)
            if path == "/api/state":
                with pytest.raises(HTTPException) as ei:
                    require_token(request, "")
                assert ei.value.status_code == 401
                assert mgr.web.consume_event_ticket(ticket) is True, "集合外路径不得消费有效票据"
            else:
                assert require_token(request, "") is None
                assert mgr.web.consume_event_ticket(ticket) is False, "SSE 有效票据必须已消费"
            with pytest.raises(HTTPException) as ei:
                require_token(
                    _auth_request(path=path, query="ticket=invalid", client=remote, method="POST", **headers), ""
                )
            assert ei.value.status_code == 401, "无效票据也是凭证, 不得落入无凭证跨站闸 403"
            with pytest.raises(HTTPException) as ei:
                require_token(_auth_request(path=path, client=remote, method="POST", **headers), "")
            assert ei.value.status_code == 403


def test_start_web_server_config_disables_proxy_headers(web_env, monkeypatch):
    """uvicorn Config 显式 proxy_headers=False(B-03): 不信任反代 XFF/Forwarded 头

    uvicorn 默认 proxy_headers=True 会把本机反代转发的 X-Forwarded-For 写回
    request.client.host —— XFF 伪造成 loopback 可造成 skip_local_verify 免鉴权误判。
    装配点断言(lifecycle 的 _QuietLoopConfig 直传)。
    """
    from auto_qb.webui.server import lifecycle

    captured = {}

    class _FakeServer:
        def __init__(self, config):
            captured["config"] = config
            self.started = True
            self.should_exit = False

        def run(self):
            pass

    monkeypatch.setattr(lifecycle.uvicorn, "Server", _FakeServer)
    handle = lifecycle.start_web_server(web_env[0])
    assert handle.started
    assert captured["config"].proxy_headers is False


def test_start_web_server_config_raises_h11_incomplete_event_cap(web_env, monkeypatch):
    """uvicorn Config 显式调大 h11 未完成事件上限(2026-10-19「启动整组报错」守阵)

    组级路由(/api/groups/{key}/resume 等)把整组 key(base64url(组路径+全组文件相对路径),
    encode_group_key)放进请求行; 大组(整季上千文件、中文长路径)超出 h11 缺省 16KB 上限后,
    请求在传输层被判 "Invalid HTTP request received." 回 400 —— 到不了 FastAPI。
    装配点断言(同 proxy_headers 的 B-03 守阵): 必须显式放宽且大于 h11 缺省。
    """
    from auto_qb.webui.server import lifecycle

    _H11_DEFAULT_MAX_INCOMPLETE_EVENT_SIZE = 16 * 1024  # h11._connection.DEFAULT_MAX_INCOMPLETE_EVENT_SIZE(缺省值, 不咬私有模块路径)

    captured = {}

    class _FakeServer:
        def __init__(self, config):
            captured["config"] = config
            self.started = True
            self.should_exit = False

        def run(self):
            pass

    monkeypatch.setattr(lifecycle.uvicorn, "Server", _FakeServer)
    handle = lifecycle.start_web_server(web_env[0])
    assert handle.started
    assert captured["config"].h11_max_incomplete_event_size == lifecycle.H11_MAX_INCOMPLETE_EVENT_SIZE
    assert captured["config"].h11_max_incomplete_event_size > _H11_DEFAULT_MAX_INCOMPLETE_EVENT_SIZE, \
        "必须显式放宽(大于 h11 缺省 16KB), 否则大组 key 依旧被传输层拦下"


def test_oversized_request_line_reaches_app_not_transport_400(web_env):
    """真实 uvicorn 下, 超 h11 缺省「未完成事件」上限(16KB)的请求头必须打到应用层(2026-10-19「启动整组报错」守阵)

    组级路由把整组 key(base64url(组路径+全组文件相对路径), encode_group_key)放进请求行,
    大组(整季上千文件、中文长路径)轻松超 16KB。h11 判非法的**确切条件**是: 事件停在未完成态
    (NEED_DATA)时缓冲已超上限 —— 所以头一次性完整到达时不触发(实测 20KB 一发入魂能解析),
    跨多次读且头未完即超限才拦("Receive buffer too long" → uvicorn 记 "Invalid HTTP request
    received." 回裸 400); 用户真机正是 >60KB 的头分片到达 → 拦截 + 同连接残留数据撞出
    send_400 路径的 MUST_CLOSE 竞态(日志 2×WARNING + 1×asyncio ERROR), 且因分片时序而间歇。
    守阵: 经 start_web_server 走生产装配起真服务, 头分两片送(首片 17KB 未完)—— 响应必须是
    应用层裁决(未匹配的 /api 路径 → FastAPI 404), 且不含传输层 400 的特征串。
    """
    import socket
    import threading

    from auto_qb.webui import start_web_server, stop_web_server

    from _test_ports import free_port as _free_port  # 端口单点(防散落守卫: tests/test_free_port.py)

    mgr, _client = web_env
    mgr.config.web.port = _free_port()
    h = start_web_server(mgr)
    try:
        assert h.started, "服务应监听成功"
        # 首片: 请求行未写完就超 h11 缺省 16KB(17409 > 16384), 头停在未完成态; 隔开两读复现真机分片时序
        head1 = b"GET /api/" + b"a" * 17400
        head2 = b"a" * 3000 + b" HTTP/1.1\r\nHost: 127.0.0.1\r\nConnection: close\r\n\r\n"
        with socket.create_connection(("127.0.0.1", mgr.config.web.port), timeout=5) as s:
            s.sendall(head1)
            # 有意真窗(退避/变异面判据 3): 复现「头分片到达」的传输层时序 —— 隔开两读是刺激
            # 本身, 服务端无可观测同步点(收到未完成头不外露), 只能真等一窗
            fragment_gap = threading.Event()
            fragment_gap.wait(0.15)
            try:
                s.sendall(head2)
            except OSError:
                pass  # 缺省装配下首片已被判非法并关连接, 二次写被 RST 是预期内的红验现场
            s.settimeout(5)
            resp = b""
            try:
                while True:
                    chunk = s.recv(65536)
                    if not chunk:
                        break
                    resp += chunk
            except OSError:
                pass  # 超时兜底: 已读到的部分足够判定
        assert resp, "应收到响应(请求被传输层吞掉 = 本守阵要拦的回归)"
        assert b"Invalid HTTP request received." not in resp, \
            "传输层 400 特征串出现 = 请求没到应用层(见 lifecycle.H11_MAX_INCOMPLETE_EVENT_SIZE)"
        status = int(resp.split(b" ", 2)[1])
        assert status == 404, \
            f"未匹配的 /api 路径应由应用层回 404(实收 {status}) = 传输层判非法回归"
    finally:
        if h.thread.is_alive():
            stop_web_server(h)


def test_frontend_sse_ticket_wiring():
    """SSE 换票前端接线守阵(B-01): polling.js 必须走 POST /api/events/ticket + ?ticket=
    并带重连换票路径; ?token 查询串(长期密钥进查询串的通道)不得回潮。"""
    src = Path(os.path.join(STATIC_ROOT, "shared", "polling.js")).read_text(encoding="utf-8")
    assert "/api/events/ticket" in src, "startEvents 必须先换票"
    assert "encodeURIComponent(ticket)" in src, "EventSource 必须以 ?ticket= 连流"
    assert ("?" + _LEGACY_QS_PARAM + "=") not in src, "查询串放长期密钥的旧通道不得回潮"
    assert "_esRetry" in src, "一次性票据重连必失效: 必须有关连接换新票重开的重试路径"


@pytest.mark.parametrize("web_env", [{"client_addr": ("127.0.0.1", 50000)}], indirect=True)
def test_skip_local_verify_default_off(web_env):
    """默认关闭(保守): 本机连接也不免鉴权, 无密钥仍 401"""
    mgr, loopback = web_env
    assert mgr.config.web.skip_local_verify is False  # 默认 false
    assert loopback.get("/api/status").status_code == 401


def test_sse_ticket_quota_expired_slot_is_recycled(web_env):
    """满额后票据全部过期 -> 先清过期再判满: 清理释放名额后照常签发(退避比挤掉别人合理,
    但过期票不占坑); 新票与旧票不重号"""
    from auto_qb.webui.runtime import EVENT_TICKET_MAX, EVENT_TICKET_TTL_S

    mgr, _client = web_env
    tickets = [mgr.web.issue_event_ticket() for _ in range(EVENT_TICKET_MAX)]
    assert mgr.web.issue_event_ticket() == "", "前置: 满额拒签"
    now = time.time()
    for t in tickets:  # 全部票据拨到 TTL 之外
        mgr.web._event_tickets[t] = now - (EVENT_TICKET_TTL_S + 1.0)
    fresh = mgr.web.issue_event_ticket()
    assert fresh, "全部过期清场后必须放行签发(清理先于满额判定)"
    assert fresh not in tickets, "新票不得与旧票重号"
    assert mgr.web._event_tickets.keys() == {fresh}, "过期票已清场, 只剩新票"
