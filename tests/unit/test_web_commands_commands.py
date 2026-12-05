"""test_web_commands_commands 测试计划: Web 命令执行 (_drain_web_commands) 与强制汇报确认

## 测试计划(每个测试函数一条)
- test_virtual_tracker_prefix_single_point: 守阵(issue webui-virtual-tracker-prefix-dup) 虚拟 tracker 前缀集只认 infra 单点 —— commands.py 零字面量 + 改单点即改三处过滤(猴补空元组后 DHT 行进基线)
- test_api_torrent_write_endpoints_enqueue: 二轮种子写端点(15个) POST 转发 cmd/参数入队 + 无密钥 401; location 的 confirm 提供才透传(单发 /api/torrents/{hash}/location 与 bulk location 动作两处, T2a2)
- test_api_t_limits_negative_rejected: 单发限速负数 400 拒收(issue 26-11-07-0536 #2, 与 bulk 路由同文案同口径) —— up/dl 负数不入队; 合法 0/正值仍正常入队(0=不限速语义不回归)
### T2a 覆盖率第三轮: 转移命令回执弧
- test_transfer_cmd_receipt_paths: 转移命令回执弧直驱 —— run 目标缺失/空批次成功两路无 cmd_id 只落日志不写回执; test 目标缺失(cmd_id 在场)写 error / 适配器异常无 cmd_id 落 WARNING / tr stub 按不可用处理 / 正常探测成功落 INFO
"""

import tempfile

import time

from types import SimpleNamespace

from auto_qb.infra.utils import group_key_fingerprint, mask_tracker_url

from auto_qb.webui.runtime import WebUIRuntime

from helpers import capture_logs

from webui_helpers import _make_grouped_manager


def test_virtual_tracker_prefix_single_point(monkeypatch):
    """守阵: 虚拟 tracker 前缀集只认 infra 单点(issue webui-virtual-tracker-prefix-dup)

    commands.py 此前把 ("**","[DHT]","[PeX]","[LSD]") 字面量硬编码 3 处(基线/判定/移除),
    而 infra.utils.VIRTUAL_TRACKER_PREFIXES 是既有单点(views.py 早已引用) —— 增删前缀
    要改单点 + 3 处字面量 + 前端 1 处, 是真实漂移点。
    静态: commands.py 源码零字面量; 行为: 模块级名字就是 infra 单点, 且**改单点即改三处过滤**
    (猴补为空元组后 DHT 行会进基线, 证明过滤读的是单点而不是各自抄的字面量)。
    红验: 任一处写回字面量元组, 静态半判红; 单点删一项而 commands 自抄, 行为半判红。
    """
    from pathlib import Path

    from auto_qb.infra.utils import VIRTUAL_TRACKER_PREFIXES
    from auto_qb.webui import commands as cmd_mod

    src = Path(__file__).resolve().parents[2] / "src" / "auto_qb" / "webui" / "commands.py"
    text = src.read_text(encoding="utf-8")
    for literal in ('"[DHT]"', '"[PeX]"', '"[LSD]"', '"**"'):
        assert literal not in text, f"commands.py 仍在硬编码虚拟 tracker 前缀 {literal}(应 import 单点)"
    assert cmd_mod.VIRTUAL_TRACKER_PREFIXES is VIRTUAL_TRACKER_PREFIXES, "必须复用 infra 单点同一对象"

    with tempfile.TemporaryDirectory() as td:
        mgr, client, _key = _make_grouped_manager(td)
        client.trackers_map["HA"] = [
            {
                "url": "** [DHT] **",
                "status": 0
            },
            {
                "url": "https://tracker.hhanclub.net/announce.php",
                "status": 2
            },
        ]
        baseline, _epoch = mgr._trackers_baseline(["HA"])
        assert set(baseline["HA"]) == {"https://tracker.hhanclub.net/announce.php"}, "虚拟行不入基线"
        # 改单点: 过滤读的是单点(不是各自抄的字面量)
        monkeypatch.setattr(cmd_mod, "VIRTUAL_TRACKER_PREFIXES", ())
        baseline2, _ = mgr._trackers_baseline(["HA"])
        assert "** [DHT] **" in baseline2["HA"], "过滤必须读单点: 单点置空后虚拟行应进基线"


def test_api_torrent_write_endpoints_enqueue(web_env):
    """二轮种子写端点(15个) POST 转发: cmd 与参数正确入队; 无密钥 401(鉴权沿用 /api/* 依赖)。
    T2a2 补: location 的 confirm 提供才透传(单发与 bulk 两处, 整组迁移的目录别名确认)"""
    mgr, client = web_env
    auth = {"Authorization": f"Bearer {mgr.web.token}"}
    cases = [
        ("/api/torrents/HA/recheck", None, "recheck_torrent", {
            "hash": "HA"
        }),
        ("/api/torrents/HA/super-seeding", {
            "enable": True
        }, "super_seeding", {
            "hash": "HA",
            "enable": True
        }),
        ("/api/torrents/HA/force-start", {
            "enable": False
        }, "force_start", {
            "hash": "HA",
            "enable": False
        }),
        (
            "/api/torrents/HA/limits", {
                "up_limit": 1024,
                "dl_limit": 0
            }, "set_torrent_limits", {
                "hash": "HA",
                "up_limit": 1024,
                "dl_limit": 0
            }
        ),
        ("/api/torrents/HA/limits", {
            "dl_limit": 512
        }, "set_torrent_limits", {
            "hash": "HA",
            "dl_limit": 512
        }),
        (
            "/api/torrents/HA/share-limits", {
                "ratio_limit": 1.5,
                "seeding_time_limit": -1,
                "inactive_seeding_time_limit": -2
            }, "set_share_limits", {
                "hash": "HA",
                "ratio_limit": 1.5,
                "seeding_time_limit": -1,
                "inactive_seeding_time_limit": -2
            }
        ),
        ("/api/torrents/HA/location", {
            "location": "R:/X"
        }, "set_torrent_location", {
            "hash": "HA",
            "location": "R:/X"
        }),
        # T2a2: location 的 confirm 提供才透传(整组迁移的目录别名确认)
        (
            "/api/torrents/HA/location", {
                "location": "R:/X",
                "confirm": True
            }, "set_torrent_location", {
                "hash": "HA",
                "location": "R:/X",
                "confirm": True
            }
        ),
        # T2a2: bulk location 动作同样透传 confirm(提供才透传, 缺省载荷与历史一致)
        (
            "/api/torrents/bulk", {
                "hashes": ["HA"],
                "action": "location",
                "location": "R:/X",
                "confirm": True
            }, "bulk_torrents", {
                "hashes": ["HA"],
                "action": "location",
                "delete_files": False,
                "location": "R:/X",
                "confirm": True
            }
        ),
        ("/api/torrents/HA/rename", {
            "name": "New"
        }, "rename_torrent", {
            "hash": "HA",
            "name": "New"
        }),
        ("/api/torrents/HA/queue", {
            "action": "top"
        }, "queue_torrent", {
            "hash": "HA",
            "action": "top"
        }),
        ("/api/torrents/HA/auto-tmm", {
            "enable": True
        }, "set_auto_tmm", {
            "hash": "HA",
            "enable": True
        }),
        ("/api/torrents/HA/trackers/add", {
            "urls": ["u1", "u2"]
        }, "add_trackers", {
            "hash": "HA",
            "urls": ["u1", "u2"]
        }),
        ("/api/torrents/HA/trackers/remove", {
            "url": "a"
        }, "remove_tracker", {
            "hash": "HA",
            "url": "a"
        }),
        (
            "/api/torrents/HA/files/priority", {
                "indices": [0, 2],
                "priority": 7
            }, "set_file_priority", {
                "hash": "HA",
                "indices": [0, 2],
                "priority": 7
            }
        ),
        (
            "/api/torrents/HA/rename-fs", {
                "old_path": "a",
                "new_path": "b",
                "is_folder": True
            }, "rename_fs", {
                "hash": "HA",
                "old_path": "a",
                "new_path": "b",
                "is_folder": True
            }
        ),
        (
            "/api/torrents/bulk", {
                "hashes": ["HA", "HB"],
                "action": "pause"
            }, "bulk_torrents", {
                "hashes": ["HA", "HB"],
                "action": "pause",
                "delete_files": False
            }
        ),
        (
            "/api/torrents/bulk", {
                "hashes": ["HA"],
                "action": "delete",
                "delete_files": True
            }, "bulk_torrents", {
                "hashes": ["HA"],
                "action": "delete",
                "delete_files": True
            }
        ),
    ]
    for path, body, want_cmd, want_payload in cases:
        resp = client.post(path, headers=auth, json=body)
        assert resp.status_code == 200, f"{path}: {resp.text}"
        data = resp.json()
        assert data["queued"] is True and data["cmd_id"], path
        got_cmd, got_payload = mgr.web.commands.get_nowait()
        assert got_cmd == want_cmd, f"{path}: {got_cmd}"
        got_payload.pop("cmd_id")
        got_payload.pop("_queued_ts", None)  # P0-0 埋点元数据, 不参与入队参数断言
        got_payload.pop("_queued_ts", None)  # P0-0 埋点元数据, 不参与入队参数断言
        assert got_payload == want_payload, f"{path}: {got_payload}"
    # 鉴权沿用既有 /api/* 依赖: 无/错密钥 401
    assert client.post("/api/torrents/HA/recheck").status_code == 401
    assert client.post("/api/torrents/bulk", json={"hashes": ["HA"], "action": "pause"}).status_code == 401


def test_transfer_cmd_receipt_paths(monkeypatch):
    """转移命令回执弧直驱: run 在「目标不存在」与「空批次成功」两路无 cmd_id 时只落日志不写
    回执; test 的四路各归其位 —— 目标缺失(cmd_id 在场)写 error 回执 / 适配器异常无 cmd_id
    只落 WARNING / tr stub 探测按不可用处理(无 cmd_id 只落 INFO) / 正常探测成功只落 INFO"""
    import os

    from auto_qb.config.models import TransferConfig, TransferTargetConfig
    from auto_qb.webui import commands as cmd_mod
    from helpers import make_manager

    with tempfile.TemporaryDirectory() as td:
        mgr = make_manager(os.path.join(td, "state.json"))
        mgr.config.web.transfer = TransferConfig(
            targets=(
                TransferTargetConfig(name="T1", type="qb", base_url="http://127.0.0.1:1", enabled=True),
                TransferTargetConfig(name="TS", type="tr"),
                TransferTargetConfig(name="TB", type="zzz"),
            )
        )
        assert mgr.config.web.transfer.targets, "前置: 目标表已就位"

        # run: 目标不存在且无 cmd_id -> 静默返回(不写回执, 不碰源)
        mgr._cmd_transfer_run("ghost", hashes=["HA"], cmd_id="")
        assert mgr.web.results == {}
        # run: 目标在、空批次、无 cmd_id -> 不写回执, 只落汇总日志
        with capture_logs("auto_qb.webui.commands") as cap:
            mgr._cmd_transfer_run("T1", hashes=[], cmd_id="")
        assert mgr.web.results == {}, "无 cmd_id 不写回执"
        assert any("转移批次 -> T1" in m for m in cap.messages)

        # test: 目标不存在且 cmd_id 在场 -> error 回执(投递-执行之间目标被删的热重载窗口兜底)
        mgr._cmd_transfer_test("ghost", cmd_id="c1")
        assert mgr.web.results["c1"]["status"] == "error"
        assert "转移目标不存在" in mgr.web.results["c1"]["error"]
        mgr.web.results.pop("c1")
        # test: 目标不存在且无 cmd_id -> 静默返回(与 run 同口径)
        mgr._cmd_transfer_test("ghost", cmd_id="")
        assert mgr.web.results == {}

        # test: 未知适配器类型(create_adapter 抛 TransferAdapterError 子类)且无 cmd_id -> 只落 WARNING
        with capture_logs("auto_qb.webui.commands") as cap:
            mgr._cmd_transfer_test("TB", cmd_id="")
        assert mgr.web.results == {}
        assert any("转移目标测试失败" in m for m in cap.messages)

        # test: tr stub 探测恒回「暂未实现」文案 -> 按不可用处理, 无 cmd_id 只落 INFO
        with capture_logs("auto_qb.webui.commands") as cap:
            mgr._cmd_transfer_test("TS", cmd_id="")
        assert mgr.web.results == {}
        assert any("转移目标测试 TS" in m and "暂未实现" in m for m in cap.messages)

        # test: 正常适配器探测成功且无 cmd_id -> 只落 INFO(不写回执)
        fake = SimpleNamespace(test_connection=lambda: "qBittorrent v5.2.3")
        monkeypatch.setattr(cmd_mod, "create_adapter", lambda t: fake)
        with capture_logs("auto_qb.webui.commands") as cap:
            mgr._cmd_transfer_test("T1", cmd_id="")
        assert mgr.web.results == {}
        assert any("转移目标测试 T1: qBittorrent v5.2.3" in m for m in cap.messages)


def test_api_t_limits_negative_rejected(web_env):
    """单发限速负数 400 拒收(issue 26-11-07-0536 #2): 与 bulk 路由同文案同口径

    qB 端点对负数 limit 的语义是"不限速" —— 修复前单发直调 API 传负数静默入队直传 qB,
    "限 5MB/s"反向变成不限速, 与 bulk 路由的 400("up_limit 不能为负数")同一输入两种裁决。
    路由层拒收不入队(参数错误在路由层 400 的既有分层惯例); 合法 0/正值不回归。
    """
    mgr, client = web_env
    auth = {"Authorization": f"Bearer {mgr.web.token}"}
    for field in ("up_limit", "dl_limit"):
        resp = client.post("/api/torrents/HA/limits", headers=auth, json={field: -1})
        assert resp.status_code == 400, f"{field}=-1: {resp.status_code} {resp.text}"
        assert resp.json()["detail"] == f"{field} 不能为负数(0 = 不限速)", resp.json()
    assert mgr.web.commands.empty(), "负数拒收不得入队"
    # 合法值不回归: 0 = 不限速(qB 语义), 正常入队
    resp = client.post("/api/torrents/HA/limits", headers=auth, json={"up_limit": 0, "dl_limit": 5242880})
    assert resp.status_code == 200, resp.text
    got_cmd, got_payload = mgr.web.commands.get_nowait()
    assert got_cmd == "set_torrent_limits"
    got_payload.pop("cmd_id")
    got_payload.pop("_queued_ts", None)
    assert got_payload == {"hash": "HA", "up_limit": 0, "dl_limit": 5242880}
