"""test_web_group_short_key 测试计划: S2 组短号边界与五处入口守阵

## 测试计划(每个测试函数一条)
- test_is_group_short_key_format_boundary: 格式判定单点守阵 —— 31/33 位、32 位大写 hex、
  32 位含非 hex 全 False, 32 位小写 hex 恒 True
- test_group_short_key_routes_format_and_lookup_errors: 组命令 / 组流量 / SSE 查询参数 /
  按组批量 / 打开组目录五处入口共用短号解析器, 格式错 400、未知短号 404, 五处均过四条边界
- test_group_short_key_url_under_1kb: 大组键只以 32 位短号进 URL, 组级请求行远小于 1 KB
- test_group_short_index_rebuilt_on_publish: 短号反查索引在发布时由 store.groups 现算
- test_unknown_short_keys_never_rebuild_index: F1 —— 未知短号 miss 不触发全表重建, 多次 miss 零重建
- test_stale_group_short_index_hit_returns_404: F2 —— 组解散未发布时旧短号命中索引但当前组态已无 -> 404
"""
import pytest
from fastapi import HTTPException

from auto_qb.infra.utils import group_key_fingerprint, is_group_short_key
from auto_qb.webui.server.routes.traffic_stream import _parse_scope

_UNKNOWN_SHORT = "0" * 32
# 四条格式边界: 长度两侧 / 大写 hex / 32 位含非 hex(末位) —— 五处入口逐一守阵
_BAD_BOUNDARIES = (
    "0" * 31,
    "0" * 33,
    "A" * 32,
    "0" * 31 + "g",
)


@pytest.mark.parametrize(
    "text, expected",
    [
        ("0" * 31, False),
        ("0" * 33, False),
        ("A" * 32, False),
        ("0" * 31 + "g", False),
        ("0" * 32, True),
        ("0123456789abcdef" * 2, True),
        (None, False),
        (123, False),
    ],
)
def test_is_group_short_key_format_boundary(text, expected):
    """格式判定恒为 32 位小写 hex: 放宽长度或大写字符集都会在这里转红"""
    assert is_group_short_key(text) is expected


def test_group_short_key_routes_format_and_lookup_errors(web_env):
    """五处入口不兼容长键: 格式错 400, 格式对但反查不到 404"""
    mgr, client = web_env
    auth = {"Authorization": f"Bearer {mgr.web.token}"}

    # 组命令路由(/api/groups/{key}/pause)
    assert client.post(f"/api/groups/{_UNKNOWN_SHORT}/pause", headers=auth).status_code == 404
    assert client.post("/api/groups/not-a-short-key/pause", headers=auth).status_code == 400
    for bad in _BAD_BOUNDARIES:
        assert client.post(f"/api/groups/{bad}/pause", headers=auth).status_code == 400, bad

    # 组流量路由(/api/traffic/qb/group/{key})
    assert client.get(f"/api/traffic/qb/group/{_UNKNOWN_SHORT}", headers=auth).status_code == 404
    assert client.get("/api/traffic/qb/group/not-a-short-key", headers=auth).status_code == 400
    for bad in _BAD_BOUNDARIES:
        assert client.get(f"/api/traffic/qb/group/{bad}", headers=auth).status_code == 400, bad

    # 流量 SSE 的 scope=group:<key>
    for scope, status in (("group:" + _UNKNOWN_SHORT, 404), ("group:not-a-short-key", 400)):
        with pytest.raises(HTTPException) as exc:
            _parse_scope(mgr, scope)
        assert exc.value.status_code == status
    for bad in _BAD_BOUNDARIES:
        with pytest.raises(HTTPException) as exc:
            _parse_scope(mgr, "group:" + bad)
        assert exc.value.status_code == 400, bad

    # 按组批量(/api/torrents/bulk keys[])
    assert client.post(
        "/api/torrents/bulk", headers=auth, json={
            "keys": [_UNKNOWN_SHORT],
            "action": "pause"
        }
    ).status_code == 404
    assert client.post(
        "/api/torrents/bulk", headers=auth, json={
            "keys": ["not-a-short-key"],
            "action": "pause"
        }
    ).status_code == 400
    for bad in _BAD_BOUNDARIES:
        assert client.post(
            "/api/torrents/bulk", headers=auth, json={
                "keys": [bad],
                "action": "pause"
            }
        ).status_code == 400, bad

    # 打开组目录(/api/open-path kind=group): 键只经反查索引取, 不接受任意路径
    assert client.post("/api/open-path", headers=auth, json={"kind": "group", "key": _UNKNOWN_SHORT}).status_code == 404
    assert client.post(
        "/api/open-path", headers=auth, json={
            "kind": "group",
            "key": r"C:/Windows/System32"
        }
    ).status_code == 400
    for bad in _BAD_BOUNDARIES:
        assert client.post("/api/open-path", headers=auth, json={"kind": "group", "key": bad}).status_code == 400, bad


def test_group_short_key_url_under_1kb():
    """组键含完整文件列表但 URL 只带短号, 组级请求行远小于 1 KB"""
    huge_key = (r"R:/very/long/path", tuple(f"file-{i:04d}.mkv" for i in range(5000)))
    short = group_key_fingerprint(huge_key)
    assert len(short) == 32
    assert len(f"/api/groups/{short}/pause") < 1024
    assert len(f"/api/traffic/qb/stream?scope=group:{short}") < 1024


def test_group_short_index_rebuilt_on_publish(tmp_path):
    """反查索引由发布时的 store.groups 键现算, 旧索引不残留已解散组"""
    from helpers import make_manager

    mgr = make_manager(str(tmp_path / "state.json"), bare=True)
    key = (r"R:/short", ("a.mkv", ))
    mgr.store.groups[key] = ["HA"]
    with mgr.web.view_lock:
        mgr.web._publish_locked()
    short = group_key_fingerprint(key)
    assert mgr.web.resolve_group_key(short) == key
    mgr.store.groups.clear()
    with mgr.web.view_lock:
        mgr.web._publish_locked()
    assert mgr.web.resolve_group_key(short) is None


def test_unknown_short_keys_never_rebuild_index(monkeypatch, web_env):
    """F1 证据: 连续未知短号 miss 零全表重建 —— 直调与 bulk 入口均不碰发布锁"""
    mgr, client = web_env
    auth = {"Authorization": f"Bearer {mgr.web.token}"}
    rebuilds = []
    original = mgr.web._refresh_group_short_index_locked

    def _counting(store):
        rebuilds.append(1)
        return original(store)

    monkeypatch.setattr(mgr.web, "_refresh_group_short_index_locked", _counting)
    for i in range(32):
        short = f"{i:032x}"  # 合法 32 位小写 hex, 但不在当前索引
        assert mgr.web.resolve_group_key(short) is None
        assert client.post(
            "/api/torrents/bulk", headers=auth, json={
                "keys": [short],
                "action": "pause"
            }
        ).status_code == 404
    # 单次请求塞大量合法格式未知短号(原攻击面)也不触发重建
    assert client.post(
        "/api/torrents/bulk",
        headers=auth,
        json={
            "keys": [f"{i:032x}" for i in range(32, 160)],
            "action": "pause"
        },
    ).status_code == 404
    assert not rebuilds, f"未知短号触发了 {len(rebuilds)} 次全表索引重建"


def test_stale_group_short_index_hit_returns_404(web_env):
    """F2 证据: 组解散但本拍未发布时, 旧短号虽命中索引, 当前组态已无 -> 404 不入队"""
    mgr, client = web_env
    auth = {"Authorization": f"Bearer {mgr.web.token}"}
    key = (r"R:/stale", ("stale.mkv", ))
    mgr.store.groups[key] = ["HS"]
    mgr.web.refresh_group_short_index()
    short = group_key_fingerprint(key)
    assert mgr.web.resolve_group_key(short) == key
    mgr.store.groups.pop(key)  # 组已解散, 本拍未发布 -> 索引仍指向旧元组
    assert mgr.web.resolve_group_key(short) is None  # 命中后核对当前组态失效
    assert client.post(f"/api/groups/{short}/pause", headers=auth).status_code == 404
