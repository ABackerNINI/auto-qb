"""S1.2 前端三态守阵: 打开目标文件夹 <2s 无感 / >2s busy / 终态两段式 + 按目标 inflight 闸 + 失败复制兜底

## 测试计划(每个测试函数一条)
- test_open_path_three_state_node_battery: node 真跑 menu.js::openTargetPath(桩 api/waitCmd/
  copyText/_runningToast/_settleRunningToast + 可控 2s 定时器), 覆盖: <2s 完成零 busy 零结果条
  之外的多余条 / >2s 才亮 busy 且终态归档 busy 另起结果条 / 同 kind+id 连点只起一条 POST 且不同
  目标放行 / error 回执与 POST 异常两路都出明确错误条并**结算后**复制本地路径 / 401 不留假 busy
- test_open_path_three_state_static_anchors: 静态钉住三态接线的单点(2s 常量、两段式工厂与结算
  调用、幂等闸的过闸即占闸 + finally 唯一复位、失败复制兜底), 不改后端契约
"""
import json
import os
import shutil
import subprocess

from webui_helpers import STATIC_ROOT

_MENU_JS = os.path.join(STATIC_ROOT, "shared", "menu.js")

# 可控时钟: 只截 2s busy 定时器(_settleRunningToast 桩不挂定时器, 故捕获集恒为 busy 一处)
_NODE_PROBE = r"""
const fs = require("fs");
global.window = {};
const timers = [];
let seq = 0;
global.setTimeout = (fn, ms) => { const t = { id: ++seq, fn, ms, cleared: false }; timers.push(t); return t.id; };
global.clearTimeout = (id) => { const t = timers.find((x) => x.id === id); if (t) t.cleared = true; };
const fire = (ms) => {
  const due = timers.filter((t) => !t.cleared && t.ms === ms);
  for (const t of due) { t.cleared = true; t.fn(); }
  return due.length;
};
const live = (ms) => timers.filter((t) => !t.cleared && t.ms === ms).length;
eval(fs.readFileSync(process.argv[1], "utf8") + "\n;globalThis.__M__ = window.AQB_MENU;");
const M = globalThis.__M__.methods;
const flush = async () => { for (let i = 0; i < 6; i += 1) await Promise.resolve(); };

function makeVm(opts = {}) {
  const st = {
    posts: [], waits: [], toasts: [], running: [], settles: [], copies: [], events: [],
    resolvers: [], rejectPost: null, postGate: false,
    result: { ok: true, truth: { opened: "/data/A", select: false } },
    gateWait: false,
  };
  const vm = {
    menu: { visible: true },
    _openPathInflight: undefined,
    memberByHash: new Map(opts.members || [["h1", { content_path: "/data/A" }]]),
    _findGroup(key) { return (opts.groups || []).find((g) => g.key === key) || null; },
    toast(text, kind, ms) { st.toasts.push({ text, kind, ms }); return st.toasts.length; },
    // 两段式原语: 归档条 + 结果条并存, 事件序用于验「复制在结算之后」
    _runningToast(text) {
      st.running.push(text); st.events.push("running");
      return { tid: 100 + st.running.length, text, at: Date.now() };
    },
    _settleRunningToast(ref, kind, text, ms) {
      st.settles.push({ kind, text, ms }); st.events.push("settle");
      st.toasts.push({ text: ref.text, kind: "info", archived: true });
      if (text) st.toasts.push({ text, kind, ms });
      return Promise.resolve();
    },
    copyText(text, label) { st.copies.push({ text, label }); st.events.push("copy"); },
    api(path, opt) {
      st.posts.push({ path, body: JSON.parse(opt.body) });
      st.events.push("post");
      if (st.postGate) return new Promise((_, reject) => { st.rejectPost = reject; });
      return Promise.resolve({ queued: true, cmd_id: "abcdef0123456789" });
    },
    waitCmd(cmdId) {
      st.waits.push({ cmdId, gate: [...(vm._openPathInflight || [])], atToasts: st.toasts.length, atRunning: st.running.length });
      st.events.push("wait");
      if (st.gateWait) return new Promise((resolve) => { st.resolvers.push(resolve); });
      return Promise.resolve(st.result);
    },
  };
  // 全部方法绑到同一 vm(_openPathCandidate 等本次新增方法也走真实实现)
  for (const k of Object.keys(M)) vm[k] = M[k].bind(vm);
  vm.release = (r) => { for (const resolve of st.resolvers.splice(0)) resolve(r); };
  return { vm, st };
}

(async () => {
  const out = {};

  // 1. <2s 快回执: 全程零 busy, 只有一条结果条; 2s 定时器已清, 后放也不冒条
  {
    const { vm, st } = makeVm();
    await vm.openTargetPath("torrent", "h1");
    out.fast = {
      posts: st.posts, waits: st.waits, toasts: st.toasts, running: st.running.length,
      settles: st.settles.length, fireLater: fire(2000), events: st.events,
    };
  }

  // 2. >2s 慢回执: 2s 前零 toast, 到点才亮 busy; 终态归档 busy 另起结果条, 文案读 truth
  {
    const { vm, st } = makeVm();
    st.gateWait = true;
    st.result = { ok: true, truth: { opened: "/mnt/movie/one.mkv", select: true } };
    const p = vm.openTargetPath("torrent", "h1");
    await flush();
    const before = { toasts: st.toasts.length, running: st.running.length, wait: st.waits[0] };
    const fired = fire(2000);
    await flush();
    const busy = { toasts: st.toasts.length, running: st.running.slice(), liveTimer: live(2000) };
    vm.release(st.result);
    await p;
    out.slow = { before, fired, busy, toasts: st.toasts, settles: st.settles, events: st.events };
  }

  // 3. 幂等闸: 同 kind+id 连点只起一条 POST/一条 wait; 异目标放行; 完成后闸复位
  {
    const { vm, st } = makeVm();
    st.gateWait = true;
    const p1 = vm.openTargetPath("torrent", "h1");
    const p2 = vm.openTargetPath("torrent", "h1");
    const p3 = vm.openTargetPath("group", "g1");
    await flush();
    const during = { posts: st.posts.length, waits: st.waits.length, gates: st.waits.map((w) => w.gate) };
    vm.release(st.result);
    await Promise.all([p1, p2, p3]);
    st.gateWait = false;  // 闸复位后放行第四发
    await vm.openTargetPath("torrent", "h1");
    out.gate = { during, afterRelease: st.posts.length, postBodies: st.posts.map((p) => p.body) };
  }

  // 4. error 回执: 明确错误条 + 结算后复制本地路径(优先 content_path)
  {
    const { vm, st } = makeVm();
    st.result = { ok: false, error: "打开目标文件夹超时: Shell 段超过 8 秒", status: "error" };
    await vm.openTargetPath("torrent", "h1");
    out.receiptFail = { toasts: st.toasts, settles: st.settles, copies: st.copies, events: st.events };
  }

  // 5. POST 异常: busy 已在场 -> 先归档再出错误条, 复制兜底仍排在结算之后
  {
    const { vm, st } = makeVm();
    st.postGate = true;
    const p = vm.openTargetPath("torrent", "h1");
    await flush();
    fire(2000);
    st.rejectPost(new Error("HTTP 501 容器环境不支持打开文件夹, 请使用「复制路径」"));
    await p;
    out.postFail = { toasts: st.toasts, settles: st.settles, copies: st.copies, events: st.events };
  }

  // 6. 组目标失败兜底: 从成员解析路径; 401 静默收口不留假 busy
  {
    const { vm, st } = makeVm({ groups: [{ key: "grp-1", members: [{ hash: "h1" }], save_path: "/grp" }] });
    st.result = { ok: false, error: "目标目录不存在或不可访问", status: "error" };
    await vm.openTargetPath("group", "grp-1");
    out.groupFail = { copies: st.copies, posts: st.posts.map((p) => p.body) };
  }
  {
    const { vm, st } = makeVm();
    st.postGate = true;
    const p = vm.openTargetPath("torrent", "h1");
    await flush();
    fire(2000);
    const auth = new Error("unauthorized"); auth.auth = true;
    st.rejectPost(auth);
    await p;
    out.auth = { settles: st.settles, copies: st.copies, toasts: st.toasts.map((t) => t.kind) };
  }

  console.log(JSON.stringify(out));
})().catch((e) => { console.error(e && e.stack || e); process.exit(1); });
"""


def _run_probe():
    node = shutil.which("node")
    if not node:
        return None
    proc = subprocess.run(
        [node, "-e", _NODE_PROBE, _MENU_JS],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    assert proc.returncode == 0, f"node 三态电池跑挂: {proc.stderr.strip()}"
    return json.loads(proc.stdout.strip().splitlines()[-1])


def test_open_path_three_state_node_battery():
    """node 真跑 openTargetPath 三态 + 幂等闸 + 两段式 + 失败复制(无 node 静默跳过)"""
    rep = _run_probe()
    assert rep is not None, "无 node: 本电池静默跳过(与既有电池同口径)"

    # 1. <2s 完成: 只有结果条, 没有 busy/归档条; 残留 2s 定时已清
    fast = rep["fast"]
    assert len(fast["posts"]) == 1 and fast["posts"][0]["path"] == "/api/open-path", fast
    assert fast["posts"][0]["body"] == {"kind": "torrent", "hash": "h1"}, fast
    assert fast["waits"][0]["cmdId"] == "abcdef0123456789", fast
    assert fast["running"] == 0 and fast["settles"] == 0 and len(fast["toasts"]) == 1, fast
    assert fast["toasts"][0] == {
        "text": "已打开目标文件夹: /data/A",
        "kind": "ok",
        "ms": 3000,
    }, fast
    assert fast["fireLater"] == 0, "2s 定时器没有在终态前清掉(<2s 完成仍冒 busy)"

    # 2. >2s: 2s 前零 toast, 到点亮 busy, 终态归档 + 结果条, 文案读 truth(select 分支)
    slow = rep["slow"]
    assert slow["before"]["toasts"] == 0 and slow["before"]["running"] == 0, slow
    assert slow["fired"] == 1 and slow["busy"]["running"] == ["打开目标文件夹…"], slow
    assert slow["busy"]["toasts"] == 0, "busy 自身不是结果条"
    assert [t["kind"] for t in slow["toasts"]] == ["info", "ok"], slow
    assert slow["toasts"][0]["archived"] and slow["toasts"][0]["text"] == "打开目标文件夹…", slow
    assert slow["settles"] == [{
        "kind": "ok",
        "text": "已在文件夹中选中该文件: /mnt/movie/one.mkv",
        "ms": 3000,
    }], slow

    # 3. 幂等: 同目标连点只 1 条 POST/1 条 wait; 异目标放行; 完成后闸复位
    gate = rep["gate"]
    assert gate["during"]["posts"] == 2 and gate["during"]["waits"] == 2, gate
    # 两发各自占闸(kind+id 两把钥匙并存), 不是全仓一把全局闸
    assert {k for keys in gate["during"]["gates"] for k in keys} == {"torrent:h1", "group:g1"}, gate
    assert gate["afterRelease"] == 3, gate
    assert gate["postBodies"][1] == {"kind": "group", "key": "g1"}, gate

    # 4. error 回执: 错误条 + 结算后复制
    fail = rep["receiptFail"]
    # <2s 失败: 无 busy 可归档, 直接出一条明确错误条; 复制兜底仍排在其后
    assert fail["settles"] == [], fail
    assert fail["toasts"][0] == {
        "text": "打开目标文件夹失败: 打开目标文件夹超时: Shell 段超过 8 秒",
        "kind": "error",
        "ms": None,
    }, fail
    assert fail["copies"] == [{"text": "/data/A", "label": "目标路径"}], fail
    assert fail["events"].index("wait") < fail["events"].index("copy"), "复制兜底早于终态回执"

    # 5. POST 异常: busy 在场时抛错 -> busy 归档 + 错误条 + 结算后复制
    post = rep["postFail"]
    assert post["copies"] == [{"text": "/data/A", "label": "目标路径"}], post
    assert post["settles"][0]["kind"] == "error", post
    assert "HTTP 501" in post["settles"][0]["text"], post
    assert post["events"].index("settle") < post["events"].index("copy"), post

    # 6. 组兜底解析成员路径; 401 只归档 busy 不叠错误条也不复制
    assert rep["groupFail"]["copies"] == [{"text": "/data/A", "label": "目标路径"}], rep["groupFail"]
    assert rep["groupFail"]["posts"][0] == {"kind": "group", "key": "grp-1"}
    assert all(s["kind"] == "info" and s["text"] == "" for s in rep["auth"]["settles"]), rep["auth"]
    # 401 只把 busy 归档成中性 info 条, 不叠错误条也不复制
    assert rep["auth"]["copies"] == [] and "error" not in rep["auth"]["toasts"], rep["auth"]


def test_open_path_three_state_static_anchors():
    """静态钉住两段式三态接线: 2s 常量 / busy 工厂 / 结算调用 / 幂等闸 / 复制兜底"""
    src = open(_MENU_JS, encoding="utf-8").read()
    assert "OPEN_PATH_BUSY_AFTER_MS = 2000" in src, "busy 延迟不再是 2s"
    assert 'this._runningToast("打开目标文件夹…", ' in src, "busy 没走统一工厂"
    assert src.count("this._settleRunningToast(") >= 2, "成功/失败结算未走两段式"
    assert "this._openPathInflight.add(gate)" in src and "this._openPathInflight.delete(gate)" in src
    assert src.count("this._openPathInflight.delete(gate)") == 1, "幂等闸复位不在唯一最外层 finally"
    assert "this.copyText(path" in src, "失败复制兜底缺失"
    # { sticky: true } 的唯一供给面不能被这里抄走(与 webui_static_scan_js.py 同口径)
    assert "{ sticky: true }" not in src
