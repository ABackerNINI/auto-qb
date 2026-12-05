"""test_web_state_gzip 测试计划: /api/state 端点内 gzip(S5 / D8)

## 测试计划(每个测试函数一条)
- test_state_gzip_compresses_large_body_and_pins_headers: S0 夹具 seed_delta 32 行大载荷接受 gzip ->
  Content-Encoding gzip / Vary / Content-Type / Content-Length 齐全; 解压字节与直出一致,
  裸 ASGI 响应字节锁在 S0 量具推出的定版区间(删压缩 / 换 compresslevel 均转红)
- test_state_gzip_accept_encoding_matrix: Accept-Encoding 多编码 / q 值 / 大小写 / 通配符矩阵 ——
  只认显式 gzip 且 0<q<=1; q 非法、越界(含负值)或同编码冲突一律不压; 各分支均带 Vary
- test_state_gzip_small_body_stays_plain: 小于 1 KB 的载荷即使接受 gzip 也原样直出, 仍带 Vary
- test_state_gzip_one_kb_boundary: 精确 1023/1024 字节边界 —— 不压 / 压
- test_state_gzip_response_does_not_reflect_request_params: rid/view 仅进 ensure_state, 不回显;
  响应里的 rid 是服务端版本号
- test_state_gzip_validation_error_not_compressed: rid 非整数由 FastAPI 在端点前判 422, 不压缩
- test_state_gzip_does_not_touch_sse_or_global_middleware: S5 压缩面只在 state.py 端点内;
  SSE 带 gzip 头仍是 text/event-stream 且无内容编码
"""
import gzip
import json
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import urlsplit

import anyio
import pytest
from state_delivery_fixture_lib import load_fixture, measure_payload, seed_delta_payload

_STATE = "/api/state?rid=6&view=torrent"

# S0 夹具量具定版(可复算): load_fixture() -> seed_delta_payload() 为 32 行完整种子,
# measure_payload(rows) == {"compact_bytes": 81134, "gzip_bytes": 18972}。
# 状态信封另加 252 字节 -> 直出 81386 字节; S5 gzip(level=9, mtime=0) -> 19102 字节。
# 夹具自证与响应守阵共用同一区间 [18500, 20500], 避免 zlib 版本漂移先假红;
# 实测 level=1 为 24847 字节、删压缩为 81386 字节, 均越界。
_S0_COMPACT_BYTES = 81134
_GZIP_BODY_MIN = 18500
_GZIP_BODY_MAX = 20500


def _auth(mgr):
    return {"Authorization": f"Bearer {mgr.web.token}"}


def _set_flat(mgr, name_len):
    mgr.web.group_view_ver = 7
    mgr.web.flat_view = [{
        "hash": "H" * 40,
        "name": "x" * name_len,
        "size": 1024,
        "progress": 0.5,
    }]


def _raw_get(client, path, headers):
    """直调 ASGI 取线上原始字节, 绕开 httpx 对 gzip 响应的透明解压。"""
    parts = urlsplit(path)
    all_headers = {"host": "testserver", **{k.lower(): v for k, v in headers.items()}}
    requests = iter([{"type": "http.request", "body": b"", "more_body": False}])
    messages = []

    async def _call():
        async def receive():
            return next(requests, {"type": "http.disconnect"})

        async def send(message):
            messages.append(message)

        scope = {
            "type": "http",
            "asgi": {
                "version": "3.0"
            },
            "http_version": "1.1",
            "method": "GET",
            "scheme": "http",
            "path": parts.path,
            "raw_path": parts.path.encode(),
            "query_string": parts.query.encode(),
            "root_path": "",
            "headers": [(k.encode(), v.encode()) for k, v in all_headers.items()],
            "client": ("testclient", 50000),
            "server": ("testserver", 80),
        }
        await client.app(scope, receive, send)

    anyio.run(_call)
    start = next(m for m in messages if m["type"] == "http.response.start")
    hdrs = {k.decode().lower(): v.decode() for k, v in start["headers"]}
    body = b"".join(m.get("body", b"") for m in messages if m["type"] == "http.response.body")
    return SimpleNamespace(status_code=start["status"], headers=hdrs, content=body)


def _body_len(client, mgr):
    r = client.get(_STATE, headers={**_auth(mgr), "Accept-Encoding": "identity"})
    assert r.status_code == 200 and "content-encoding" not in r.headers
    return len(r.content)


def _fit_size(client, mgr, target):
    """把直出载荷调到精确 target 字节: 名字是纯 ASCII, 增加 n 个字符就增加 n 字节。"""
    _set_flat(mgr, 0)
    base = _body_len(client, mgr)
    assert base < target, (base, target)
    _set_flat(mgr, target - base)
    assert _body_len(client, mgr) == target


def test_state_gzip_compresses_large_body_and_pins_headers(web_env):
    mgr, client = web_env
    rows = seed_delta_payload(load_fixture())
    # S0 量具自证: 夹具仍未漂移, 下面区间才可由 measure_payload / gzip_bytes 复算。
    measured = measure_payload(rows)
    assert measured["compact_bytes"] == _S0_COMPACT_BYTES
    assert _GZIP_BODY_MIN <= measured["gzip_bytes"] <= _GZIP_BODY_MAX
    mgr.web.group_view_ver = 7
    mgr.web.flat_view = rows

    headers = {**_auth(mgr), "Accept-Encoding": "identity"}
    raw = client.get(_STATE, headers=headers).content
    assert _S0_COMPACT_BYTES + 200 <= len(raw) <= _S0_COMPACT_BYTES + 300

    r = _raw_get(client, _STATE, {**_auth(mgr), "Accept-Encoding": "gzip"})
    assert r.status_code == 200
    assert r.headers["content-encoding"] == "gzip"
    assert r.headers["vary"] == "Accept-Encoding"
    assert r.headers["content-type"] == "application/json"
    assert int(r.headers["content-length"]) == len(r.content)
    # 守阵落在裸 ASGI 原始字节上, 不在测试里用同款 gzip.compress 现算期望值自比。
    assert _GZIP_BODY_MIN <= len(r.content) <= _GZIP_BODY_MAX, (len(raw), len(r.content))
    assert gzip.decompress(r.content) == raw


@pytest.mark.parametrize(
    "encoding, compressed",
    [
        ("gzip", True),
        ("deflate, gzip", True),
        ("GZIP;q=1.0", True),
        ("gzip;q=0.5, deflate", True),
        ("gzip;q=0", False),
        ("gzip;q=0.0, deflate", False),
        ("deflate", False),
        ("identity", False),
        ("*", False),
        ("gzip;q=0, *;q=1", False),
        ("gzip;q=bogus", False),
        ("gzip;q=1.1", False),
        ("gzip;q=-0.1", False),
        ("gzip;q=-1", False),
        ("gzip;q=0, gzip;q=1", False),
    ],
)
def test_state_gzip_accept_encoding_matrix(web_env, encoding, compressed):
    mgr, client = web_env
    _fit_size(client, mgr, 2048)
    r = _raw_get(client, _STATE, {**_auth(mgr), "Accept-Encoding": encoding})
    assert r.status_code == 200
    assert r.headers["vary"] == "Accept-Encoding"
    assert (r.headers.get("content-encoding") == "gzip") is compressed
    if compressed:
        assert gzip.decompress(r.content).startswith(b"{")
    else:
        assert r.content.startswith(b"{")


def test_state_gzip_small_body_stays_plain(web_env):
    mgr, client = web_env
    r = _raw_get(client, _STATE, {**_auth(mgr), "Accept-Encoding": "gzip"})
    assert r.status_code == 200 and len(r.content) < 1024
    assert "content-encoding" not in r.headers
    assert r.headers["vary"] == "Accept-Encoding"
    assert json.loads(r.content)["status"]


@pytest.mark.parametrize("target, compressed", [(1023, False), (1024, True)])
def test_state_gzip_one_kb_boundary(web_env, target, compressed):
    mgr, client = web_env
    _fit_size(client, mgr, target)
    r = _raw_get(client, _STATE, {**_auth(mgr), "Accept-Encoding": "gzip"})
    assert r.status_code == 200
    assert (r.headers.get("content-encoding") == "gzip") is compressed
    raw = gzip.decompress(r.content) if compressed else r.content
    assert len(raw) == target


def test_state_gzip_response_does_not_reflect_request_params(web_env):
    mgr, client = web_env
    _fit_size(client, mgr, 2048)
    seen = []
    real_ensure_state = mgr.web.ensure_state

    def _spy(rid, view=None):
        seen.append((rid, view))
        return real_ensure_state(rid, view)

    mgr.web.ensure_state = _spy
    r = _raw_get(client, "/api/state?rid=987654321&view=torrent", {**_auth(mgr), "Accept-Encoding": "gzip"})
    assert r.status_code == 200 and r.headers["content-encoding"] == "gzip"
    body = gzip.decompress(r.content)
    assert seen == [(987654321, "torrent")]
    assert b"987654321" not in body
    assert b'"view"' not in body
    assert b'"torrent"' not in body
    payload = json.loads(body)
    assert payload["rid"] == mgr.web.group_view_ver == 7
    assert "view" not in payload
    assert {"status", "rid", "updated", "torrents"} <= set(payload)


def test_state_gzip_validation_error_not_compressed(web_env):
    mgr, client = web_env
    r = client.get("/api/state?rid=not-int&view=torrent", headers={**_auth(mgr), "Accept-Encoding": "gzip"})
    assert r.status_code == 422
    assert "content-encoding" not in r.headers
    assert isinstance(r.json()["detail"], list)


def test_state_gzip_does_not_touch_sse_or_global_middleware(web_env):
    from auto_qb.webui.server.routes import state as state_mod
    from auto_qb.webui.server import factory as factory_mod

    source = Path(state_mod.__file__).read_text(encoding="utf-8")
    assert source.count("gzip.compress(") == 1
    assert "Content-Encoding" in source
    assert "add_middleware" not in source
    assert "GZipMiddleware" not in Path(factory_mod.__file__).read_text(encoding="utf-8")

    mgr, client = web_env
    ticket = mgr.web.issue_event_ticket()
    url = f"/api/traffic/qb/stream?scope=global&ticket={ticket}"
    with client.stream("GET", url, headers={**_auth(mgr), "Accept-Encoding": "gzip"}) as resp:
        assert resp.status_code == 200
        assert resp.headers["content-type"].startswith("text/event-stream")
        assert "content-encoding" not in resp.headers
        assert "vary" not in resp.headers
        assert next(resp.iter_lines()).startswith("event: hello")
