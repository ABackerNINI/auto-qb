"""ui_harness 对话框回执桩模式的形状守阵(plan 26-12-13-1656 §4.3 / S2 e2e 非浏览器兜底)。

E2E_SKIP_PRECHECK=need-force|forbidden|mixed 与 E2E_CMD_RESULT=probe 的浏览器接缝由
tests/e2e/dialog-receipt-modes.spec.mjs 消费; 本文件在真浏览器不可达的批次里给出最强非浏览器
断言: 直接调桩侧生产函数 _skip_precheck_receipt / _probe_terminal_late, 钉它们吐出的
truth.results 三分流与晚到 confirm 终态形状 —— 前端按码/按 cls 分流吃的正是这些字段, 桩形状
一漂, e2e 即便红了也只表现成"等超时", 在这一层先红可读。另钉四处白名单(CLI argparse /
文件头参数节 / harness.mjs MODE_CHOICES / mode.mjs 门控维度)不静默漂移。

加载方式: scripts/ 不是包, 按路径加载(与 test_ui_harness_traffic_pump.py 同款 _load_script;
import 期只插 sys.path + import, 不起服务)。_probe_terminal_late 的延迟传 0.0, 不 patch 全局
time.sleep。

## 测试计划
- test_skip_precheck_receipt_three_way_shapes: need-force(末枚 force)/forbidden(全 blocked)/
  mixed(依 i%3 三分流)三档 truth.results cls、gate 与 summary 计数逐项钉死
- test_skip_precheck_receipt_passthrough_and_empty: 非预检命令/ok 档/空 hashes 一律返回 None
  (交回 cmd-result 档照旧写回执), 不伪造预检形状
- test_probe_terminal_late_receipt_shape: 延迟终态经 web.set_result 补发同 cmd_id 的 ok+confirm
  (results 带 hashes/target/form, summary.confirm=1), 无 error 无 code
- test_stub_mode_choices_wired_four_places: CLI argparse choices / harness.mjs MODE_CHOICES /
  mode.mjs skipPrecheck 门控维度三处逐字对齐, 任何一处漏改即红
"""
from __future__ import annotations

import importlib.util
import sys
import types
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def _load_script(name: str):
    """scripts/ 不是包, 按路径加载(与 test_ui_harness_traffic_pump.py 同款, 经 sys.modules 去重)。"""
    cached = sys.modules.get(name)
    if cached is not None:
        return cached
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / f"{name}.py")
    m = importlib.util.module_from_spec(spec)
    sys.modules[name] = m
    spec.loader.exec_module(m)
    return m


def _read(rel: str) -> str:
    return (ROOT / rel).read_text(encoding="utf-8")


def _mgr():
    return types.SimpleNamespace(store=types.SimpleNamespace(by_hash={}, groups={}))


def test_skip_precheck_receipt_three_way_shapes():
    """need-force/forbidden/mixed 三档 truth.results 三分流与 summary 计数(前端 verdict 渲染的输入)."""
    mod = _load_script("ui_harness")
    hashes = ["HA", "HB", "HC"]
    body = {"hashes": hashes}

    need = mod._skip_precheck_receipt(_mgr(), "skip_check_precheck", body, "need-force")
    assert need == {
        "status": "ok",
        "error": "",
        "truth":
            {
                "results":
                    [
                        {
                            "hash": "HA",
                            "name": "HA",
                            "cls": "ok",
                            "reasons": []
                        },
                        {
                            "hash": "HB",
                            "name": "HB",
                            "cls": "ok",
                            "reasons": []
                        },
                        {
                            "hash": "HC",
                            "name": "HC",
                            "cls": "force",
                            "reasons": [{
                                "gate": "dedup",
                                "cls": "force",
                                "text": "桩值: 需强制跳检"
                            }],
                        },
                    ],
                "summary": {
                    "ok": 2,
                    "force": 1,
                    "blocked": 0
                },
            },
    }, need

    forb = mod._skip_precheck_receipt(_mgr(), "skip_check_precheck", body, "forbidden")
    assert [r["cls"] for r in forb["truth"]["results"]] == ["blocked"] * 3, forb
    assert forb["truth"]["results"][0]["reasons"][0]["gate"] == "filelist", forb
    assert forb["truth"]["summary"] == {"ok": 0, "force": 0, "blocked": 3}, forb

    mixed = mod._skip_precheck_receipt(_mgr(), "skip_check_precheck", body, "mixed")
    assert [r["cls"] for r in mixed["truth"]["results"]] == ["blocked", "force", "ok"], mixed
    assert [r["reasons"][0]["gate"] for r in mixed["truth"]["results"] if r["reasons"]] == [
        "filelist",
        "dedup",
    ], mixed
    assert mixed["truth"]["summary"] == {"ok": 1, "force": 1, "blocked": 1}, mixed


def test_skip_precheck_receipt_passthrough_and_empty():
    """ok 档/非预检命令/空 hashes 返回 None —— 交回 cmd-result 档照旧写, 不污染预检回执形状。"""
    mod = _load_script("ui_harness")
    assert mod._skip_precheck_receipt(_mgr(), "skip_check_precheck", {"hashes": ["HA"]}, "ok") is None
    assert mod._skip_precheck_receipt(_mgr(), "bulk_torrents", {"hashes": ["HA"]}, "mixed") is None
    assert mod._skip_precheck_receipt(_mgr(), "skip_check_precheck", {"hashes": []}, "forbidden") is None


def test_probe_terminal_late_receipt_shape():
    """probe 档晚到终态: 同 cmd_id 的 ok+confirm 回执(results 带 hashes/target/form, 无 error/code)."""
    mod = _load_script("ui_harness")
    calls = []
    mgr = types.SimpleNamespace(web=types.SimpleNamespace(set_result=lambda *a, **kw: calls.append((a, kw))))
    mod._probe_terminal_late(mgr, "c-probe", ["HA", "HB"], "R:/dst", 0.0)
    assert len(calls) == 1, calls
    args, kwargs = calls[0]
    assert args == ("c-probe", "ok", ""), args
    assert kwargs == {
        "truth":
            {
                "results": [{
                    "cls": "confirm",
                    "hashes": ["HA", "HB"],
                    "target": "R:/dst",
                    "form": "dir_alias",
                }],
                "summary": {
                    "confirm": 1
                },
            },
    }, kwargs
    assert "code" not in kwargs, "晚到终态是 confirm 受理, 不带分流码"


def test_stub_mode_choices_wired_four_places():
    """CLI argparse choices / harness.mjs MODE_CHOICES / mode.mjs 门控维度三处逐字对齐。"""
    cli = _read("scripts/ui_harness.py")
    harness = _read("tests/e2e/harness.mjs")
    mode = _read("tests/e2e/lib/mode.mjs")
    assert 'choices=["ok", "error", "hang", "reject", "probe"]' in cli, "CLI --cmd-result 档位漂移"
    assert 'choices=["ok", "need-force", "forbidden", "mixed"]' in cli, "CLI --skip-precheck 档位漂移"
    assert "CMD_RESULT: ['ok', 'error', 'hang', 'reject', 'probe']" in harness, "harness.mjs MODE_CHOICES 漂移"
    assert "SKIP_PRECHECK: ['ok', 'need-force', 'forbidden', 'mixed']" in harness, "harness.mjs 预检档位漂移"
    assert "SKIP_PRECHECK," in mode and "skipPrecheck: SKIP_PRECHECK" in mode, "mode.mjs 门控维度漏接 skipPrecheck"
