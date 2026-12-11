"""test_webui_skip_check_event_payload 测试计划: skip_check SSE 事件载荷层级(2026-12-11 假失败修复)

## 测试计划(每个测试函数一条)
- test_skip_check_event_payload_shape: node 电池真跑 onSkipCheckEvent —— 成功载荷(ok=true,
  带 name/message)静默零 toast、空对象/坏帧不误报失败、失败载荷(ok=false)才弹 toast 且
  名字/原因取真实字段、hash 兜底名取前 12 位; 固件钉死「SSE data = payload 本体」
  (polling.js 解析后直传, commands.js 不得再读 ev.payload), 摘掉修复即红。
"""
import json
import os
import shutil
import subprocess

from webui_helpers import STATIC_ROOT

_SHARED = os.path.join(STATIC_ROOT, "shared")

# SSE 帧 data = 后端 web.notify("skip_check", {hash,name,ok,message}) 的 payload 本体;
# polling.js 解析后把本体直传 onSkipCheckEvent(见 polling.js:109)。电池把这条真实形状喂进去。
_NODE_PROBE = r"""
const fs = require("fs");
global.window = {};
eval(fs.readFileSync(process.argv[1], "utf8"));   // commands.js 域聚合(commands + optimistic + send)
const C = window.AQB_COMMANDS.methods;
const checks = [];
const ok = (name, cond) => checks.push([name, !!cond]);
const mk = () => {
  const toasts = [];
  return {
    toasts,
    toast(msg, kind, ttl, opt) { toasts.push({ msg, kind, opt }); },
    fire(payload) { C.onSkipCheckEvent.call(this, payload); },
  };
};

// 1. 成功事件: 后端 ok=true 的载荷必须静默(修复前读 ev.payload 得 {} -> 误报失败)
const s = mk();
s.fire({ hash: "HASH1234567890ABCDEF", name: "测试种子", ok: true, message: "skip-checking 跳检完成" });
ok("ok=true 静默零 toast", s.toasts.length === 0);

// 2. 空对象/坏帧兜底: 不该凭空造一条「未知原因」失败
const e = mk();
e.fire({});
ok("空载荷不误报失败", e.toasts.length === 0);
e.fire(null);
ok("null 载荷不误报失败", e.toasts.length === 0);

// 3. 失败事件: ok=false 才弹, 名字/原因取真实字段
const f = mk();
f.fire({ hash: "HASH1234567890ABCDEF", name: "测试种子", ok: false, message: "导出 .torrent 失败" });
ok("ok=false 恰一条 error toast", f.toasts.length === 1 && f.toasts[0].kind === "error");
ok("失败 toast 文案带真名与真原因",
  f.toasts[0].msg.indexOf("测试种子") >= 0 && f.toasts[0].msg.indexOf("导出 .torrent 失败") >= 0 &&
  f.toasts[0].msg.indexOf("未知原因") < 0);
ok("失败 toast detail 同源真实字段",
  f.toasts[0].opt && typeof f.toasts[0].opt.detail === "string" &&
  f.toasts[0].opt.detail.indexOf("测试种子") >= 0 &&
  f.toasts[0].opt.detail.indexOf("导出 .torrent 失败") >= 0 &&
  f.toasts[0].opt.detail.indexOf("事件未给原因") < 0);

// 4. name 缺失时 hash 兜底前 12 位
const h = mk();
h.fire({ hash: "HASH1234567890ABCDEF", ok: false, message: "重加种子失败" });
ok("name 缺失以 hash 前 12 位兜底", h.toasts.length === 1 && h.toasts[0].msg.indexOf("HASH12345678") >= 0);

console.log(JSON.stringify({ ok: checks.filter((c) => c[1]).length, total: checks.length,
                             failed: checks.filter((c) => !c[1]).map((c) => c[0]) }));
"""


def test_skip_check_event_payload_shape():
    node = shutil.which("node")
    assert node is not None, "无 node: 本电池无法运行"
    proc = subprocess.run(
        [node, "-e", _NODE_PROBE, os.path.join(_SHARED, "commands.js")],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=60,
    )
    assert proc.returncode == 0, f"node 电池跑挂: {proc.stderr.strip()}"
    report = json.loads(proc.stdout.strip().splitlines()[-1])
    assert report["failed"] == [], f"skip_check 载荷电池 {report['ok']}/{report['total']} 过, 失败: {report['failed']}"
