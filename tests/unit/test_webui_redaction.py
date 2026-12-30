"""test_webui_redaction: /api/state 与 /api/search 响应边界凭据脱敏守阵。

issue 26-12-30-1606 (parity B5): Python 侧行载荷对齐 C++ state_redaction.hpp /
url_credential_redaction.hpp 的 *** 掩码口径; 脱敏只在响应装配边界做写时复制,
不改动内部视图缓存 / 增量时间线 / 搜索匹配 / 站点绑定等既有功能。

## 测试计划(每个测试函数一条)
- test_state_row_fields_match_cpp_mask: 三条 B5 行字段与 C++ parity 夹具逐字一致
- test_state_sensitive_key_and_benign_url: 敏感键哨兵 + 良性 URL / fragment 保留
- test_search_row_drops_fragment_and_masks_credentials: search 规则丢 fragment 且掩凭据
- test_encoded_and_nested_url_credentials: 百分号编码 userinfo / 嵌套 URL / magnet / 深度上限
- test_redact_payload_copy_on_write_keeps_cache_intact: 写时复制不改入参, 字符串数组元素不动
- test_state_and_search_routes_mask_without_mutating_views: 两路由响应已掩而内部缓存不受影响
- test_state_mask_equals_cpp_regression_matrix: 对齐 C++ test_webui.cpp F1-F32 回归矩阵
- test_search_mask_equals_cpp_regression_matrix: 对齐 C++ /api/search 掩码回归矩阵
- test_redact_payload_nested_list_copy_on_write: 嵌套列表内 dict 变化也走写时复制
- test_redaction_remaining_cpp_edge_branches: 编码 authority / 空片 / 深度耗尽 / 多元素列表写时复制等边角
- test_state_route_gzip_and_delta_removed_masked: gzip 响应与 delta/removed 边界同样脱敏
- test_redact_search_payload_copy_on_write_and_array_parent_key: search 写时复制与数组字符串继承父键
"""
from auto_qb.webui import redaction as r

_CPP_TRACKER = "https://***@tracker.example/announce?passkey=***&keep=***"
_CPP_COMMENT = "https://***@comment.example/x?PASSKEY=***#frag"
_CPP_CREATED_BY = "MAGNET:?xt=***&custom=***&tr=***"


def test_state_row_fields_match_cpp_mask():
    """三条 B5 行字段与 C++ parity 夹具逐字一致(含保留 fragment / 大小写参数名)。"""
    # 入库已过 mask_tracker_url 的 tracker(带 ***@ 占位 + 哈希 query 值)
    assert r.mask_state_member(
        "tracker",
        "https://***@tracker.example/announce?passkey=ba7816bf8f01cfea&keep=6b86b273ff34fce1",
    ) == _CPP_TRACKER
    assert r.mask_state_member(
        "comment", "https://bob:pw@comment.example/x?PASSKEY=comment-secret#frag"
    ) == _CPP_COMMENT
    assert r.mask_state_member(
        "created_by",
        "MAGNET:?xt=urn:btih:abc&custom=FIXTURE-MAGNET-SECRET"
        "&tr=https%3A%2F%2Ftracker.example%2Fannounce%3Fpasskey%3DFIXTURE-TRACKER-SECRET",
    ) == _CPP_CREATED_BY
    assert r.mask_search_member(
        "tracker",
        "https://***@tracker.example/announce?passkey=ba7816bf8f01cfea&keep=6b86b273ff34fce1",
    ) == _CPP_TRACKER


def test_state_sensitive_key_and_benign_url():
    """敏感键非空一律 ********; 良性 URL 与 benign fragment 原样保留。"""
    assert r.mask_state_member("api_key", "plain-secret") == "********"
    assert r.mask_state_member("Tracker_Token", "anything") == "********"
    assert r.mask_state_member("password", "") == ""
    assert r.mask_state_member("password", "********") == "********"
    assert r.mask_state_member("name", "Seed 01? [draft]") == "Seed 01? [draft]"
    assert r.mask_state_member(
        "comment", "https://comment.example/x?keep=1#frag"
    ) == "https://comment.example/x?keep=1#frag"
    assert r.mask_state_member("created_by", "qbittorrent/5.2.3") == "qbittorrent/5.2.3"


def test_search_row_drops_fragment_and_masks_credentials():
    """search 规则丢 fragment, 掩 userinfo 与凭据 query; 非凭据值保留。"""
    assert r.mask_search_member(
        "comment", "https://bob:pw@comment.example/x?PASSKEY=comment-secret#frag"
    ) == "https://***@comment.example/x?PASSKEY=***"
    assert r.mask_search_member(
        "tracker", "https://tracker.example/announce?passkey=abc&keep=1#frag"
    ) == "https://tracker.example/announce?passkey=***&keep=***"
    assert r.mask_search_member("name", "Seed 01") == "Seed 01"


def test_encoded_and_nested_url_credentials():
    """编码 userinfo / 嵌套 URL / magnet / 深度上限都不能漏出凭据原文。"""
    # 主 authority 百分号编码 userinfo: 掩为 ***@host 并保留 path, 与 C++ 及入库 mask_tracker_url 一致
    assert r.mask_state_member(
        "comment", "https://u%3Ap%40encoded.example/x?redirect=https%3A%2F%2Fh.example%2Fy%3Fpasskey%3DSECRET"
    ) == "https://***@encoded.example/x?redirect=***"
    # 多个字面 @ (未编码密码内嵌 @): 末个 @ 才是 host 分隔符, 不残留凭据片段
    assert r.mask_state_member(
        "comment", "https://user:p@ssword@host/announce?passkey=x"
    ) == "https://***@host/announce?passkey=***"
    assert r.mask_state_member(
        "comment", "https://s.example/x?keep=1;PaSsWoRd=SEMI-SECRET;ref=https://u:p@nested.example/y?token=NESTED"
    ) == "https://s.example/x?keep=1;PaSsWoRd=***;ref=https://***@nested.example/y?token=***"
    assert "SECRET" not in r.mask_query("k=" + "a" * 200 + "://u:p@h/x?passkey=LEAK", True, depth=0)


def test_redact_payload_copy_on_write_keeps_cache_intact():
    """写时复制: 入参完全不动, 字符串数组元素(tags/removed)不动, delta 补丁行被掩码。"""
    cached_row = {
        "hash": "seed-00",
        "tracker": "https://***@tracker.example/announce?passkey=ba7816bf8f01cfea",
        "comment": "https://bob:pw@comment.example/x?PASSKEY=comment-secret#frag",
        "tags": ["https://u:p@tag.example/1", "tag-a"],
    }
    payload = {
        "rid": 7,
        "full": False,
        "torrents": [cached_row],
        "delta": {
            "torrents": [dict(cached_row)]
        },
        "removed": {
            "torrents": ["https://u:p@removed.example/1"]
        },
    }
    masked = r.redact_state_payload(payload)
    assert masked is not payload
    assert masked["torrents"][0] is not cached_row
    assert cached_row["comment"] == "https://bob:pw@comment.example/x?PASSKEY=comment-secret#frag"
    assert cached_row["tracker"] == "https://***@tracker.example/announce?passkey=ba7816bf8f01cfea"
    assert masked["torrents"][0]["comment"] == _CPP_COMMENT
    assert masked["torrents"][0]["tracker"] == "https://***@tracker.example/announce?passkey=***"
    assert masked["delta"]["torrents"][0]["comment"] == _CPP_COMMENT
    # 字符串数组元素按 C++ 规则原样透传
    assert masked["torrents"][0]["tags"] == cached_row["tags"]
    assert masked["removed"]["torrents"] == payload["removed"]["torrents"]
    # 无敏感值时原样返回同一对象(零拷贝)
    clean = {"rid": 7, "torrents": [{"hash": "seed-01", "comment": "plain"}]}
    assert r.redact_state_payload(clean) is clean


def test_state_and_search_routes_mask_without_mutating_views(web_env):
    """两路由响应已掩而内部视图缓存保持原值 —— 不影响增量差分/搜索匹配/站点绑定。"""
    mgr, client = web_env
    row = {
        "hash": "seed-00",
        "name": "Seed 00",
        "tracker": "https://***@tracker.example/announce?passkey=ba7816bf8f01cfea&keep=6b86b273ff34fce1",
        "comment": "https://bob:pw@comment.example/x?PASSKEY=comment-secret#frag",
        "created_by": "MAGNET:?xt=urn:btih:abc&custom=SECRET",
    }
    mgr.web.group_view_ver = 1
    mgr.web.flat_view = [row]
    search_row = dict(row, by="name", tracker_list=[
        "https://u:p@tracker.example/announce?passkey=SECRET",
    ])
    mgr.search_torrents = lambda q: {"results": [search_row], "rev": 1}
    auth = {"Authorization": f"Bearer {mgr.web.token}"}

    state = client.get("/api/state?rid=0", headers=auth).json()
    got = state["torrents"][0]
    assert got["tracker"] == _CPP_TRACKER
    assert got["comment"] == _CPP_COMMENT
    assert got["created_by"] == "MAGNET:?xt=***&custom=***"

    search = client.get("/api/search?q=seed", headers=auth).json()
    srow = search["results"][0]
    assert srow["tracker"] == _CPP_TRACKER
    assert srow["comment"] == "https://***@comment.example/x?PASSKEY=***"
    assert srow["created_by"] == "MAGNET:?xt=***&custom=***"
    assert "#frag" not in srow["comment"]
    assert srow["tracker_list"] == ["https://***@tracker.example/announce?passkey=***"]
    assert search_row["tracker_list"] == ["https://u:p@tracker.example/announce?passkey=SECRET"]

    # 内部缓存不被响应脱敏污染: 增量差分仍基于原值, 明细/站点消费不受影响
    assert mgr.web.flat_view[0] is row
    assert row["comment"] == "https://bob:pw@comment.example/x?PASSKEY=comment-secret#frag"


# 与 C++ src-cpp/tests/unit/test_webui.cpp:1395-1613 的 /api/state 掩码回归矩阵逐字对齐
_STATE_CPP_MATRIX = [
    ("note", "https://u:p@n.example/x", "https://***@n.example/x"),
    (
        "note_query", "https://u:p@n.example/x?passkey=secret-pk&keep=ok#frag",
        "https://***@n.example/x?passkey=***&keep=ok#frag"
    ),
    (
        "tracker", "https://host.example/announce?site_key=xyz&plain=1",
        "https://host.example/announce?site_key=***&plain=***"
    ),
    ("magnet_uri", "magnet:?xt=urn:btih:abc&custom=site-secret", "magnet:?xt=***&custom=***"),
    ("pre_url_query", "why? https://u:p@h.example/x?passkey=abc", "why? https://***@h.example/x?passkey=***"),
    ("q_in_userinfo", "https://u?p@h.example/x?passkey=abc", "https://***@h.example/x?passkey=***"),
    (
        "mixed_case_query", "https://u:p@m.example/x?PASSKEY=upper-secret&ToKeN=mixed-token&empty=&passkey=&token=",
        "https://***@m.example/x?PASSKEY=***&ToKeN=***&empty=&passkey=***&token=***"
    ),
    ("fragment_cred", "https://f.example/x#keep?passkey=frag-secret", "https://f.example/x#keep?passkey=***"),
    ("semicolon_query", "https://s.example/x?keep=1;passkey=semi-secret", "https://s.example/x?keep=1;passkey=***"),
    (
        "nested_query", "https://n.example/x?redirect=https://host.example/announce?passkey=nested-secret",
        "https://n.example/x?redirect=***"
    ),
    ("upper_magnet", "MAGNET:?xt=urn:btih:abc&custom=upper-magnet-secret", "MAGNET:?xt=***&custom=***"),
    ("no_slash_query", "https://host?passkey=noslash-secret#frag", "https://host?passkey=***#frag"),
    (
        "url", "magnet:?xt=urn:btih:abc&tr=https%3A%2F%2Ftracker.example%2Fannounce%3Fpasskey%3DMAGNET-SECRET",
        "magnet:?xt=***&tr=***"
    ),
    (
        "encoded_nested", "https://e.example/x?redirect=https%3A%2F%2Fhost.example%2Ffile%3Fpasskey%3DENCODED-SECRET",
        "https://e.example/x?redirect=***"
    ),
    (
        "uri_with_nested_scheme", "magnet:?xt=urn:btih:abc&passkey=NESTED-MAGNET&tr=http://tracker.example/announce",
        "magnet:?xt=***&passkey=***&tr=***"
    ),
    ("magnet_in_fragment", "https://host.example/x?passkey=abc#magnet:", "https://host.example/x?passkey=***#magnet:"),
    ("magnet_in_value", "https://host/x?passkey=LEAK&ref=magnet:?xt=1", "https://host/x?passkey=***&ref=***"),
    (
        "comment_nested", "https://host/x?ref=magnet:?xt=GENERIC-NESTED-MAGNET&custom=keep",
        "https://host/x?ref=magnet:?xt=***&custom=keep"
    ),
    (
        "fragment_nested_url", "https://host/x#https://u:p@other/y?passkey=FRAG-NESTED-SECRET",
        "https://host/x#https://***@other/y?passkey=***"
    ),
    (
        "fragment_mixed", "https://host/x#passkey=FRAG-MIXED&ref=https://u:p@mixed.example/y",
        "https://host/x#passkey=***&ref=https://***@mixed.example/y"
    ),
    (
        "fragment_encoded", "https://host/x#https%3A%2F%2Fhost.example%2Fannounce%3Fpasskey%3DFRAG-ENCODED",
        "https://host/x#***"
    ),
    ("fragment_encoded_userinfo", "https://host/x#keep=1&https://u%3Ap%40other/y", "https://host/x#keep=1&***"),
    ("encoded_cred_query", "https://host/x?keep=1&passkey%3DENC-QUERY-SECRET", "https://host/x?keep=1&***"),
    ("fragment_encoded_cred", "https://host/x#passkey%3DFRAG-ENCODED", "https://host/x#***"),
    (
        "fragment_encoded_userinfo_query", "https://host/x#https://u%3Ap%40other/y?passkey=F32-SECRET",
        "https://host/x#***"
    ),
    (
        "fragment_semicolon", "https://host/x#passkey=FRAG-SEMI;ref=https://u:p@other/y?passkey=SEMI-PASS",
        "https://host/x#passkey=***;ref=https://***@other/y?passkey=***"
    ),
    (
        "tracker_fragment", "https://host/announce?passkey=abc#keep=TRACKER-FRAG",
        "https://host/announce?passkey=***#keep=***"
    ),
    (
        "uri_userinfo_nested", "magnet:?xt=urn:btih:abc&tr=http://u:p@tracker.example/announce&passkey=NESTED-USERINFO",
        "magnet:?xt=***&tr=***&passkey=***"
    ),
    ("encoded_cred_value", "https://host/x?redirect=passkey%3DSECRET-1&keep=ok", "https://host/x?redirect=***&keep=ok"),
    (
        "deep_nested_query", "https://h/?a=https://h/?b=https://h/?c=https://h/?passkey=DEEP-SECRET",
        "https://h/?a=https://h/?b=https://h/?c=https://h/?passkey=***"
    ),
    (
        "encoded_userinfo_nested", "https://host/x?ref=https://u%3Ap%40other/y?passkey=NESTED-ENC-USER",
        "https://host/x?ref=***"
    ),
    ("encoded_userinfo_authority", "https://u%3Ap%40other/y?passkey=MAIN-ENC-USER", "https://***@other/y?passkey=***"),
    ("encoded_userinfo_authority_bare", "https://u%3Ap%40other/y", "https://***@other/y"),
    (
        "encoded_userinfo_authority_no_slash", "https://u%3Ap%40other?keep=1&passkey=BARE-ENC-SECRET",
        "https://***@other?keep=1&passkey=***"
    ),
    ("multiple_at_userinfo", "https://user:p@ssword@host/announce?passkey=x", "https://***@host/announce?passkey=***"),
    ("multiple_at_userinfo_q", "https://u?p@ss@h.example/x?passkey=abc", "https://***@h.example/x?passkey=***"),
    ("encoded_userinfo_multi_at", "https://u%3Ap%40other%40deep/y?passkey=DEEP", "https://***@deep/y?passkey=***"),
    (
        "query_slash_no_path", "https://tracker.example?passkey=MYSECRET&redirect=/foo",
        "https://tracker.example?passkey=***&redirect=***"
    ),
    ("query_at_no_path", "https://u:p@host?email=a@example.com", "https://***@host?email=a@example.com"),
    (
        "masked_userinfo_encoded_host", "https://***@ss%40host.example/announce?passkey=abc",
        "https://***@ss%40host.example/announce?passkey=***"
    ),
    ("session", "SESSION-PLAIN-SECRET", "********"),
    ("access_key", "ACCESS-PLAIN-SECRET", "********"),
    ("apikey", "APIKEY-PLAIN-SECRET", "********"),
    ("pwd", "PWD-PLAIN-SECRET", "********"),
    ("credential", "CREDENTIAL-PLAIN-SECRET", "********"),
    ("secret_key", "SECRETKEY-PLAIN-SECRET", "********"),
    ("signature", "SIGNATURE-PLAIN-SECRET", "********"),
    ("auth", "Bearer AUTH-PLAIN-SECRET", "********"),
    ("pass", "PASS-PLAIN-SECRET", "********"),
    ("authority_url", "https://u:p@h/x?keep=1", "https://***@h/x?keep=1"),
    (
        "query_userinfo_at", "https://u?p@ss@h.example?email=a@example.com&passkey=SECRET",
        "https://***@h.example?email=a@example.com&passkey=***"
    ),
    (
        "benign_encoded_value", "https://host/x?title=a%3Db&email=user%40example",
        "https://host/x?title=a%3Db&email=user%40example"
    ),
    ("bare_segment", "https://host/x?passkey%3DSECRET", "https://host/x?***"),
    ("malformed_percent", "https://host/x?k=%ZZ%2", "https://host/x?k=%ZZ%2"),
]


def test_state_mask_equals_cpp_regression_matrix():
    """逐条对齐 C++ state_redaction.hpp / url_credential_redaction.hpp 回归矩阵。"""
    for key, raw, expected in _STATE_CPP_MATRIX:
        assert r.mask_state_member(key, raw) == expected, f"{key}: {raw}"
        # 幂等: C++ 写出的掩码值再次过掩码不得变化
        assert r.mask_state_member(key, expected) == expected, f"idempotent: {key}: {expected}"


def test_search_mask_equals_cpp_regression_matrix():
    """对齐 C++ /api/search 掩码: 丢 fragment, 掩 userinfo/query, 良性值保留。"""
    cases = [
        (
            "tracker",
            "https://tracker-user:tracker-pass@tracker.example/announce?passkey=alpha-passkey&token=alpha-token&authkey=alpha-auth",
            "https://***@tracker.example/announce?passkey=***&token=***&authkey=***"
        ),
        (
            "comment", "https://u?p@comment.example/x?passkey=COMMENT-SECRET&keep=1#frag",
            "https://***@comment.example/x?passkey=***&keep=1"
        ),
        ("created_by", "MAGNET:?xt=urn:btih:comment&custom=GENERIC-MAGNET-SECRET", "MAGNET:?xt=***&custom=***"),
        (
            "semi_nested",
            "https://s.example/x?keep=1;PaSsWoRd=SEMI-SECRET;ref=https://u:p@nested.example/y?token=NESTED-TOKEN",
            "https://s.example/x?keep=1;PaSsWoRd=***;ref=https://***@nested.example/y?token=***"
        ),
        (
            "key_table",
            "https://k.example/x?auth=SEARCH-AUTH&sig=SEARCH-SIG&redirect=https%3A%2F%2Fhost.example%2Fannounce%3Fpasskey%3DSEARCH-ENCODED",
            "https://k.example/x?auth=***&sig=***&redirect=***"
        ),
        (
            "comment", "https://user:p@ssword@comment.example/x?passkey=MULTI-AT&keep=1#frag",
            "https://***@comment.example/x?passkey=***&keep=1"
        ),
        (
            "comment", "https://u%3Ap%40encoded.example/y?passkey=MAIN-ENC-USER",
            "https://***@encoded.example/y?passkey=***"
        ),
        (
            "note", "https://tracker.example?passkey=MYSECRET&redirect=/foo",
            "https://tracker.example?passkey=***&redirect=***"
        ),
        ("note", "https://u:p@host?email=a@example.com", "https://***@host?email=a@example.com"),
        (
            "note", "https://***@ss%40host.example/announce?passkey=abc",
            "https://***@ss%40host.example/announce?passkey=***"
        ),
        (
            "note", "https://u?p@ss@h.example?email=a@example.com&passkey=SECRET",
            "https://***@h.example?email=a@example.com&passkey=***"
        ),
        ("name", "Seed 01", "Seed 01"),
        ("comment", "", ""),
    ]
    for key, raw, expected in cases:
        assert r.mask_search_member(key, raw) == expected, f"{key}: {raw}"
        assert r.mask_search_member(key, expected) == expected, f"idempotent: {key}: {expected}"


def test_redact_payload_nested_list_copy_on_write():
    """嵌套列表内 dict 变化也走写时复制, 非 dict/list 标量原样返回。"""
    payload = {"groups": [{"members": [{"comment": "https://u:p@h/x?passkey=SECRET"}]}], "n": None}
    masked = r.redact_state_payload(payload)
    assert masked is not payload
    assert masked["groups"][0]["members"][0]["comment"] == "https://***@h/x?passkey=***"
    assert payload["groups"][0]["members"][0]["comment"] == "https://u:p@h/x?passkey=SECRET"
    assert masked["n"] is None
    assert r.redact_search_payload(payload)["groups"][0]["members"][0]["comment"] == "https://***@h/x?passkey=***"


def test_redaction_remaining_cpp_edge_branches():
    """编码 authority / 空片 / 深度耗尽 / 多元素列表写时复制等边角与 C++ 一致。"""
    assert r.mask_search_member("note", "https://u%3Ap%40other/y?passkey=MAIN") == "https://***@other/y?passkey=***"
    assert r.mask_search_member("note", "https://u:p@other/y") == "https://***@other/y"
    assert r.mask_search_member("note", "https://u:p@ss@other/y") == "https://***@other/y"
    assert r.mask_search_url("plain text", False) == "plain text"
    assert r.mask_fragment("", False) == ""
    # depth 耗尽: 裸 URL 段与 URL 型 query 值整体换 ***, 带 = 的凭据段仍按 key 规则掩
    assert r.mask_query("https://u:p@other/y", False, depth=0) == "***"
    assert r.mask_query("ref=https://u:p@other/y", False, depth=0) == "ref=***"
    assert r.mask_fragment("https://u:p@other/y", False, depth=0) == "***"
    assert r.mask_query("https://u:p@other/y?passkey=MOD", False, depth=0) == "https://u:p@other/y?passkey=***"
    assert r.percent_decode("%2Z") == "%2Z"
    assert r.redact_state_payload(
        [
            {
                "comment": "https://u:p@h1/x?passkey=S1"
            },
            {
                "comment": "https://u:p@h2/x?passkey=S2"
            },
        ]
    ) == [
        {
            "comment": "https://***@h1/x?passkey=***"
        },
        {
            "comment": "https://***@h2/x?passkey=***"
        },
    ]


def test_state_route_gzip_and_delta_removed_masked(web_env):
    """gzip 分支与 delta/removed 载荷同样走响应边界脱敏, 内部 delta 时间线不变。"""
    mgr, client = web_env
    delta_row = {
        "hash": "seed-01",
        "comment": "https://bob:pw@comment.example/x?PASSKEY=comment-secret#frag",
    }
    state = {
        "rid": 9,
        "torrents": [{
            "hash": "seed-01",
            "comment": "plain"
        }],
        "delta": {
            "torrents": [dict(delta_row)]
        },
        "removed": {
            "torrents": ["https://u:p@removed.example/1"]
        },
        "pad": "x" * 1200,
    }
    mgr.web.ensure_state = lambda rid, view=None: state
    auth = {"Authorization": f"Bearer {mgr.web.token}"}

    resp = client.get("/api/state?rid=9", headers={**auth, "Accept-Encoding": "gzip"})
    # TestClient 透明解压 gzip, Content-Encoding 头证明走了压缩分支
    assert resp.headers.get("Content-Encoding") == "gzip"
    body = resp.json()
    assert body["delta"]["torrents"][0]["comment"] == _CPP_COMMENT
    # 字符串数组元素按 C++ redact_node 原样透传
    assert body["removed"]["torrents"] == state["removed"]["torrents"]
    assert state["delta"]["torrents"][0]["comment"] == delta_row["comment"]


def test_redact_search_payload_copy_on_write_and_array_parent_key():
    """search 写时复制不动入参; 数组字符串继承父键按 mask_search_member 脱敏。"""
    payload = {
        "results":
            [
                {
                    "tracker": ["https://u:p@tracker.example/announce?passkey=SECRET"],
                    "tags": ["https://u:p@tag.example/1", "tag-a"],
                    "nested": [{
                        "comment": "https://u:p@h/x?passkey=NESTED"
                    }],
                }
            ],
        "removed": ["https://u:p@removed.example/1"],
    }
    masked = r.redact_search_payload(payload)
    assert masked is not payload
    assert masked["results"][0] is not payload["results"][0]
    assert masked["results"][0]["tracker"] == ["https://***@tracker.example/announce?passkey=***"]
    assert masked["results"][0]["tags"] == ["https://***@tag.example/1", "tag-a"]
    assert masked["results"][0]["nested"][0]["comment"] == "https://***@h/x?passkey=***"
    assert payload["results"][0]["tracker"] == ["https://u:p@tracker.example/announce?passkey=SECRET"]
    assert payload["results"][0]["nested"][0]["comment"] == "https://u:p@h/x?passkey=NESTED"
    # state 路径保持数组字符串原样透传
    state_masked = r.redact_state_payload(payload)
    assert state_masked["results"][0]["tracker"] == payload["results"][0]["tracker"]
    assert state_masked["results"][0]["nested"][0]["comment"] == "https://***@h/x?passkey=***"
    # 无敏感值时零拷贝: 原对象原样返回
    clean = {"results": [{"hash": "seed-01", "tags": ["tag-a"]}], "removed": ["seed-00"]}
    assert r.redact_search_payload(clean) is clean
