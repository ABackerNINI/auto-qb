"""`extension_proxy_support` 支撑: 从 `test_extension_proxy.py` 拆出的模块级辅助/常量(move-only 搬迁, 未改语义)."""

import json

import os

import pathlib

import re

import shutil

import subprocess

import pytest

from auto_qb.hr.channel import API_RESULT, API_SITES, API_TASKS, TOKEN_HEADER, HrChannelError, HrResult

from auto_qb.hr.discovery import API_DISCOVER, DISCOVERY_DEFAULT_PORT

EXT_DIR = pathlib.Path(__file__).resolve().parents[2] / "extensions" / "hr-fetch-proxy"

MANIFEST = EXT_DIR / "manifest.json"

NORMALIZE_JS = EXT_DIR / "normalize.js"

DISCOVERY_JS = EXT_DIR / "discovery.js"

SITE_CAPS_JS = EXT_DIR / "site-caps.js"

SHARED_JS = EXT_DIR / "shared-core.js"

BACKGROUND_JS = EXT_DIR / "background.js"

OPTIONS_JS = EXT_DIR / "options.js"

OPTIONS_HTML = EXT_DIR / "options.html"

JS_FILES = (NORMALIZE_JS, DISCOVERY_JS, SITE_CAPS_JS, SHARED_JS, BACKGROUND_JS, OPTIONS_JS)

#: R3 拆分后 service worker 的真实 importScripts 顺序(shared-core -> log -> support -> 主体)。
BACKGROUND_LOG_JS = EXT_DIR / "background-log.js"

BACKGROUND_SUPPORT_JS = EXT_DIR / "background-support.js"

BACKGROUND_PARTS = (SHARED_JS, BACKGROUND_LOG_JS, BACKGROUND_SUPPORT_JS, BACKGROUND_JS)


def background_text() -> str:
    """按 service worker 加载顺序拼接全部分片(静态断言用, 与运行时同源)。"""
    return "\n".join(p.read_text(encoding="utf-8") for p in BACKGROUND_PARTS)


_BG_BUNDLE: str | None = None


def background_bundle() -> str:
    """vm 沙箱里 importScripts 是 no-op, 故用拼接文件模拟同一全局作用域。

    !落点带 pid: xdist 各 worker 共用同一自举实例根, 固定文件名会被别的 worker 的
    write_text 先截断再写, 其 node 子进程可能读到 0 字节(同 webui_helpers.bundle_file 竞态)。
    """
    global _BG_BUNDLE
    if _BG_BUNDLE is None:
        import tempfile
        bundle = pathlib.Path(tempfile.gettempdir()) / f"aqb_background_bundle_{os.getpid()}.js"
        bundle.write_text(background_text(), encoding="utf-8")
        _BG_BUNDLE = str(bundle)
    return _BG_BUNDLE


#: 归一化的行为钉死表 —— **含用户 2026-09-24 实际踩到的两种写法**。
#: (kind, 输入, 期望输出或 None=应当报错)
#: 去端口+跨机(计划 26-10-14-1241 S4/V5)翻转的两条旧语义: 私网放行(原「非回环即抛」)、
#: https 保留(原「一律折 http」); 新增 disc 类 = normalizeDiscovery(缺端口补 18788)。
NORMALIZE_CASES = [
    ("ep", "127.0.0.1:8788", "http://127.0.0.1:8788"),
    ("ep", "  http://127.0.0.1:8788/  ", "http://127.0.0.1:8788"),
    ("ep", "http://localhost:8788/", "http://127.0.0.1:8788"),
    ("ep", "https://127.0.0.1:8788", "https://127.0.0.1:8788"),
    ("ep", "127.0.0.1", None),
    ("ep", "192.168.1.9:8788", "http://192.168.1.9:8788"),
    ("ep", "10.0.0.5:8788", "http://10.0.0.5:8788"),
    ("ep", "172.16.31.5:8788", "http://172.16.31.5:8788"),
    ("ep", "pt.example.com:8788", None),
    ("ep", "http://pt.example.com:8788", None),
    ("ep", "", None),
    ("disc", "192.168.1.10", "http://192.168.1.10:18788"),
    ("disc", "http://192.168.1.10:18788/", "http://192.168.1.10:18788"),
    ("disc", "nas.local", None),
    ("og", "pt.btschool.club", "https://pt.btschool.club/*"),
    ("og", "https://pt.btschool.club/", "https://pt.btschool.club/*"),
    ("og", "pt.btschool.club/myhr.php", "https://pt.btschool.club/*"),
    ("og", "http://pt.example.com/a/b", "http://pt.example.com/*"),
    ("og", "notadomain", None),
    ("og", "", None),
]

#: 在 node 里 eval normalize.js 并跑上表(纯函数, 不引用 document/chrome ⇒ 可直接载入)
_NODE_RUN_NORMALIZERS = """
const fs = require('fs');
const src = fs.readFileSync(process.argv[1], 'utf8');
const mod = new Function(src + '\\nreturn {normalizeEndpoint, normalizeOrigin, normalizeDiscovery};')();
const out = [];
for (const [kind, input] of JSON.parse(process.argv[2])) {
  try {
    const fn = kind === 'ep' ? mod.normalizeEndpoint : kind === 'disc' ? mod.normalizeDiscovery : mod.normalizeOrigin;
    out.push({ kind, input, got: fn(input) });
  } catch (e) {
    out.push({ kind, input, err: String(e.message) });
  }
}
process.stdout.write(JSON.stringify(out));
"""


def _node() -> str:
    return shutil.which("node") or ""


def _run_node(args):
    """跑 node 并**显式按 UTF-8 解码** —— node 的输出是 UTF-8, 而 `text=True` 会按本机 locale
    (本机是 GBK)去解 ⇒ 归一化的中文报错会让读取线程直接抛 UnicodeDecodeError(实测)。
    """
    return subprocess.run(args, capture_output=True, encoding="utf-8", errors="replace")


def _read(path: pathlib.Path) -> str:
    return path.read_text(encoding="utf-8")


def _balanced_block(text: str, start: int) -> str:
    """从 start(须指向 '{')起取到配平的 '}' —— 切出 JS 回调/函数体(本文件的块内无含花括号的字符串)"""
    depth = 0
    for i in range(start, len(text)):
        if text[i] == "{":
            depth += 1
        elif text[i] == "}":
            depth -= 1
            if depth == 0:
                return text[start:i + 1]
    raise AssertionError("花括号不配平")


def _js_object_block(text: str, decl: str) -> str:
    """切出 `const X = { ... };` 的块体(首个 `};` 收尾)"""
    start = text.index(decl)
    return text[start:text.index("};", start)]


def _js_object_keys(block: str) -> list:
    """取对象字面量的顶层键名(保序; 键可带引号, 如 'no-hit')"""
    return re.findall(r"(?m)^\s*'?([A-Za-z_][\w-]*)'?\s*:", block)


#: 两个页面样本(单点定义: 注入给 node 脚本, Python 侧断言也用同一份)
#: 1. 服务端渲染的真页面(自带表格) 2. 挑战页形态(短小、无表格 ⇒ 应当升级到渲染通道)
PAGE_WITH_TABLE = '<html><body><table class="main"><tr><td>HR编号</td></tr></table></body></html>'

CHALLENGE_LIKE = '<html><head><title>Just a moment...</title></head><body>Checking your browser</body></html>'

#: 带表格的**登录页** —— 直取可能因为 SameSite 不带 cookie 而拿到它, 必须当成"要升级渲染"的信号
LOGIN_LIKE = (
    '<html><body><table><tr><td>登录</td></tr></table>'
    '<form action="takelogin.php"><input type="password" name="password"></form></body></html>'
)

#: 用**假 chrome API** 真跑 background.js, 记录每一次窗口/标签调用 —— 纯字符串断言看不见调用形态。
#: 三个场景一次跑完(省 node 启动开销): direct=直取(页面自带表格) / render=直取内容不像页面 ⇒ 离屏渲染 /
#: steal=渲染时新窗口把浏览器抬到前台(看是否把焦点还回去)。
_NODE_RUN_PAGE_FETCH = """
const fs = require('fs');
const vm = require('vm');
const noop = { addListener() {} };
const PAGE_URL = 'https://pt.example.com/myhr.php?hrtype=A';
const PAGE_WITH_TABLE = __PAGE_WITH_TABLE__;
const CHALLENGE_LIKE = __CHALLENGE_LIKE__;
const LOGIN_LIKE = __LOGIN_LIKE__;
const store = {};
let calls = [];
let stealFocus = false;
function record(name, ret) {
  return function () {
    const args = Array.prototype.slice.call(arguments);
    calls.push([name].concat(args));
    return Promise.resolve(typeof ret === 'function' ? ret.apply(null, args) : ret);
  };
}
let focusedCalls = 0;
const chrome = {
  alarms: { create: record('alarms.create'), onAlarm: noop },
  runtime: { onInstalled: noop, onStartup: noop, onMessage: noop, onSuspend: noop },
  permissions: { onAdded: noop },
  storage: {
    onChanged: noop,   // background.js 顶层注册了「设置联动 / 外部清空采纳」监听
    local: {
      get: (defaults) => {
        const out = {};
        for (const key of Object.keys(defaults || {})) out[key] = (key in store) ? store[key] : defaults[key];
        return Promise.resolve(out);
      },
      set: (obj) => { Object.assign(store, obj); return Promise.resolve(); },
    },
  },   // 真存真读: noteStatus 与硬上限台账都要跨调用可见
  windows: {
    create: record('windows.create', () => ({ id: 777, tabs: [{ id: 42 }] })),
    get: async (id) => ({ id }),
    // 焦点守卫: 取数前返回用户窗口 1; 取数后若被抢走则返回我们建的窗口 777
    getLastFocused: async () => ({ id: (stealFocus && ++focusedCalls > 1) ? 777 : 1 }),
    update: record('windows.update', () => ({})),
    remove: record('windows.remove', () => {}),
  },
  tabs: {
    create: record('tabs.create', () => ({ id: 42, windowId: 777 })),
    get: async () => ({ id: 42, status: 'complete' }),
    remove: record('tabs.remove', () => {}),
  },
  scripting: { executeScript: async () => [{ result: PAGE_WITH_TABLE }] },
};
let nextPage = PAGE_WITH_TABLE;
const sandbox = {
  chrome, importScripts: () => {}, console, setTimeout, clearTimeout, Date, Promise, JSON, URL,
  fetch: async () => ({ ok: true, status: 200, text: async () => nextPage, json: async () => ({}) }),
};
vm.createContext(sandbox);
vm.runInContext(fs.readFileSync(process.argv[3], 'utf8'), sandbox);   // discovery.js(默认发现端口常量; 模拟 importScripts)
vm.runInContext(fs.readFileSync(process.argv[2], 'utf8'), sandbox);   // site-caps.js(模拟 importScripts)
vm.runInContext(fs.readFileSync(process.argv[1], 'utf8'), sandbox);   // background.js
async function scenario(name, page, steal) {
  calls = []; focusedCalls = 0; stealFocus = Boolean(steal); nextPage = page;
  const out = await sandbox.pageText(PAGE_URL);
  return [name, { out, calls }];
}
(async () => {
  const rows = [];
  rows.push(await scenario('direct', PAGE_WITH_TABLE, false));      // 直取: 页面自带表格
  rows.push(await scenario('render', CHALLENGE_LIKE, false));       // 直取内容不像页面 ⇒ 离屏渲染
  rows.push(await scenario('login', LOGIN_LIKE, false));            // 直取拿到登录页 ⇒ 也得升级渲染
  rows.push(await scenario('steal', CHALLENGE_LIKE, true));         // 同上, 且新窗口抢了焦点
  process.stdout.write(JSON.stringify(Object.fromEntries(rows)));
})();
"""

_PAGE_FETCH_TRACE: dict = {}


def page_fetch_trace() -> dict:
    """跑一次 node 拿三个场景的调用轨迹(缓存: 三个用例共用同一次 node 运行)"""
    if _PAGE_FETCH_TRACE:
        return _PAGE_FETCH_TRACE
    node = _node()
    if not node:
        return {}
    proc = _run_node(
        [
            node,
            "-e",
            _NODE_RUN_PAGE_FETCH.replace("__PAGE_WITH_TABLE__", json.dumps(PAGE_WITH_TABLE)).replace(
                "__CHALLENGE_LIKE__", json.dumps(CHALLENGE_LIKE)
            ).replace("__LOGIN_LIKE__", json.dumps(LOGIN_LIKE)),
            background_bundle(),
            str(DISCOVERY_JS),
            str(SITE_CAPS_JS),
        ]
    )
    assert proc.returncode == 0, f"node 跑 background.js 失败: {proc.stderr.strip()}"
    _PAGE_FETCH_TRACE.update(json.loads(proc.stdout))
    return _PAGE_FETCH_TRACE


def _calls(trace: dict, name: str) -> list:
    return [c[0] for c in trace["calls"] if c[0] == name]


def _first(trace: dict, name: str):
    for call in trace["calls"]:
        if call[0] == name:
            return call
    return None


#: 用**真** storage(内存)真跑 background.js: 台账必须真存真读, 否则「计数」是自欺欺人。
#: 四个场景一次跑完: 1.页面上限(第 cap+1 次被拒且**不发请求**) 2.下载有独立额度(页面用满照样能下)
#: 3.窗口键过期 ⇒ 计数归零 4.日上限 ⇒ 拒发且 retry_after 指向次日。
#: !阈值一律从 site-caps.js 现值动态取(SITE_CAPS), 场景与断言**不许硬编码魔法数字** ——
#: 09d4109(配额双桶)把 10/50 提到 60/600·50/200 时, 硬编码守阵红了一天没人看见(本机无 node 静默跳过)。
_NODE_RUN_QUOTA = """
const fs = require('fs');
const vm = require('vm');
const noop = { addListener() {} };
const PAGE_URL = 'https://pt.example.com/myhr.php?hrtype=A';
const DL_URL = 'https://pt.example.com/download.php?id=313852';
const PAGE = __PAGE_WITH_TABLE__;
const store = {};
let fetches = 0;
function getWithDefaults(defaults) {
  const out = {};
  for (const key of Object.keys(defaults || {})) out[key] = (key in store) ? store[key] : defaults[key];
  return Promise.resolve(out);
}
const chrome = {
  alarms: { create() {}, onAlarm: noop },
  runtime: { onInstalled: noop, onStartup: noop, onMessage: noop },
  permissions: { onAdded: noop },
  storage: { onChanged: noop, local: {   // onChanged: background.js 顶层注册了「设置联动 / 外部清空采纳」监听
    get: (defaults) => getWithDefaults(defaults),
    set: (obj) => { Object.assign(store, obj); return Promise.resolve(); },
  } },
  windows: {
    create: async () => ({ id: 1, tabs: [{ id: 1 }] }),
    getLastFocused: async () => ({ id: 1 }),
    update: async () => ({}),
    remove: async () => {},
  },
  tabs: { create: async () => ({ id: 1 }), get: async () => ({ status: 'complete' }), remove: async () => {} },
  scripting: { executeScript: async () => [{ result: PAGE }] },
};
const sandbox = {
  chrome, importScripts: () => {}, console, setTimeout, clearTimeout, Date, Promise, JSON, URL, btoa,
  TextDecoder, TextEncoder,   // fetchBinary 解析响应头/首字节要用(真实 SW 里有, 桩必须同形)
  fetch: async () => {
    fetches += 1;
    return { ok: true, status: 200,
             headers: { get: () => 'application/octet-stream' },   // 与真实 Response 同形(fetchBinary 读 content-type)
             text: async () => PAGE, arrayBuffer: async () => new ArrayBuffer(8),
             json: async () => ({}) };
  },
};
vm.createContext(sandbox);
vm.runInContext(fs.readFileSync(process.argv[3], 'utf8'), sandbox);   // discovery.js(默认发现端口常量; 模拟 importScripts)
vm.runInContext(fs.readFileSync(process.argv[2], 'utf8'), sandbox);   // site-caps.js(模拟 importScripts)
vm.runInContext(fs.readFileSync(process.argv[1], 'utf8'), sandbox);   // background.js
const LEDGER = vm.runInContext('SITE_LEDGER_KEY', sandbox);
const CAPS = JSON.parse(vm.runInContext('JSON.stringify(SITE_CAPS)', sandbox));   // 阈值动态取: 不硬编码(漂移教训)
const HOST = 'pt.example.com';
const page = (id) => sandbox.runTask({ id: id, kind: 'page', url: PAGE_URL }).then((r) => r.payload);
const torrent = (id) => sandbox.runTask({ id: id, kind: 'torrent', url: DL_URL }).then((r) => r.payload);
(async () => {
  const out = { pages: [], torrent: null, afterRollover: null, dayRefusal: null, ledgerKey: LEDGER };
  for (let i = 1; i <= CAPS.page.perHour + 1; i += 1) out.pages.push(await page('p' + i));
  out.pageHourCap = CAPS.page.perHour;
  out.fetchesAfterPages = fetches;
  out.torrent = await torrent('t1');            // 下载与访问分开计数: 页面用满不影响它
  out.fetchesAfterTorrent = fetches;
  const led = store[LEDGER] || {};
  led[HOST].page.hk = '1970-01-01T00';          // 造「小时窗口已经翻篇」
  store[LEDGER] = led;
  out.afterRollover = await page('p12');        // 计数归零 ⇒ 又能取
  const led2 = store[LEDGER] || {};
  led2[HOST].page = {
    hk: vm.runInContext('hourKey(Date.now())', sandbox),
    dk: vm.runInContext('dayKey(Date.now())', sandbox),
    hour: 1,
    day: CAPS.page.perDay,                      // 日上限已到
  };
  out.pageDayCap = CAPS.page.perDay;
  store[LEDGER] = led2;
  out.dayRefusal = await page('p13');
  out.fetchesAtEnd = fetches;
  out.ledger = store[LEDGER];
  process.stdout.write(JSON.stringify(out));
})();
"""

_QUOTA_TRACE: dict = {}


def quota_trace() -> dict:
    """跑一次 node 拿四个场景的结果(缓存: 两个用例共用同一次 node 运行)"""
    if _QUOTA_TRACE:
        return _QUOTA_TRACE
    node = _node()
    if not node:
        return {}
    proc = _run_node(
        [
            node, "-e",
            _NODE_RUN_QUOTA.replace("__PAGE_WITH_TABLE__", json.dumps(PAGE_WITH_TABLE)),
            background_bundle(),
            str(DISCOVERY_JS),
            str(SITE_CAPS_JS)
        ]
    )
    assert proc.returncode == 0, f"node 跑 background.js 的配额场景失败: {proc.stderr.strip()}"
    _QUOTA_TRACE.update(json.loads(proc.stdout))
    return _QUOTA_TRACE


#: download.php 返回 HTML(登录页)的场景: fetchBinary 必须识别并标 kind=login-page,
#: 让后端按「HR 登录失效」处置(不计取数失败), 而不是回传 HTML 让 infohash 解析烧重试额度。
_NODE_RUN_LOGIN_PAGE = """
const fs = require('fs');
const vm = require('vm');
const noop = { addListener() {} };
const DL_URL = 'https://pt.example.com/download.php?id=313852';
const LOGIN_HTML = '<!doctype html><html><body><form action="takelogin.php">' +
  '<input type="password" name="password"></form></body></html>';
const store = {};
function getWithDefaults(defaults) {
  const out = {};
  for (const key of Object.keys(defaults || {})) out[key] = (key in store) ? store[key] : defaults[key];
  return Promise.resolve(out);
}
const chrome = {
  alarms: { create() {}, onAlarm: noop },
  runtime: { onInstalled: noop, onStartup: noop, onMessage: noop },
  permissions: { onAdded: noop },
  storage: { onChanged: noop, local: {   // onChanged: background.js 顶层注册了「设置联动 / 外部清空采纳」监听
    get: (defaults) => getWithDefaults(defaults),
    set: (obj) => { Object.assign(store, obj); return Promise.resolve(); },
  } },
};
const sandbox = {
  chrome, importScripts: () => {}, console, setTimeout, clearTimeout, Date, Promise, JSON, URL, btoa,
  TextDecoder, TextEncoder,
  fetch: async () => {
    const bytes = new TextEncoder().encode(LOGIN_HTML);
    return { ok: true, status: 200, headers: { get: () => 'text/html; charset=utf-8' },
             text: async () => LOGIN_HTML, arrayBuffer: async () => bytes.buffer, json: async () => ({}) };
  },
};
vm.createContext(sandbox);
vm.runInContext(fs.readFileSync(process.argv[3], 'utf8'), sandbox);   // discovery.js(默认发现端口常量; 模拟 importScripts)
vm.runInContext(fs.readFileSync(process.argv[2], 'utf8'), sandbox);   // site-caps.js(模拟 importScripts)
vm.runInContext(fs.readFileSync(process.argv[1], 'utf8'), sandbox);   // background.js
(async () => {
  const r = await sandbox.runTask({ id: 't1', kind: 'torrent', url: DL_URL });
  process.stdout.write(JSON.stringify({ payload: r.payload }));
})();
"""

#: 事件环(选项页两表的数据源)守阵: 真跑 background.js 走六类场景 —— 页面成功×2 / HTTP 失败 /
#: .torrent 成功 / .torrent 登录页 / 配额让位 —— 断言每类都双写出结构化事件且字段齐全。
_NODE_RUN_EVENTS = """
const fs = require('fs');
const vm = require('vm');
const noop = { addListener() {} };
const PAGE_URL = 'https://pt.example.com/myhr.php?hrtype=A';
const DL_URL = 'https://pt.example.com/download.php?id=313852';
const PAGE_WITH_TABLE = '<html><body><table class="main"><tr><td>HR</td></tr></table></body></html>';
const LOGIN_HTML = '<!doctype html><html><body><form><input type="password"></form></body></html>';
const BIN = new Uint8Array(2048).fill(65);
let mode = 'page-ok';
const store = {};
const chrome = {
  alarms: { create() {}, onAlarm: noop },
  runtime: { onInstalled: noop, onStartup: noop, onMessage: noop },
  permissions: { onAdded: noop },
  storage: { onChanged: noop, local: {   // onChanged: background.js 顶层注册了「设置联动 / 外部清空采纳」监听
    get: (defaults) => {
      const out = {};
      for (const key of Object.keys(defaults || {})) out[key] = (key in store) ? store[key] : defaults[key];
      return Promise.resolve(out);
    },
    set: (obj) => { Object.assign(store, obj); return Promise.resolve(); },
  } },
};
const sandbox = {
  chrome, importScripts: () => {}, console, setTimeout, clearTimeout, Date, Promise, JSON, URL, btoa,
  TextDecoder, TextEncoder,
  fetch: async () => {
    if (mode === 'http-403') return { ok: false, status: 403 };
    if (mode === 'torrent-ok') {
      return { ok: true, status: 200, headers: { get: () => 'application/x-bittorrent' }, arrayBuffer: async () => BIN.buffer };
    }
    if (mode === 'torrent-login') {
      const bytes = new TextEncoder().encode(LOGIN_HTML);
      return { ok: true, status: 200, headers: { get: () => 'text/html' }, arrayBuffer: async () => bytes.buffer };
    }
    return { ok: true, status: 200, text: async () => PAGE_WITH_TABLE, json: async () => ({}) };
  },
};
vm.createContext(sandbox);
vm.runInContext(fs.readFileSync(process.argv[3], 'utf8'), sandbox);   // discovery.js(默认发现端口常量; 模拟 importScripts)
vm.runInContext(fs.readFileSync(process.argv[2], 'utf8'), sandbox);   // site-caps.js(模拟 importScripts)
vm.runInContext(fs.readFileSync(process.argv[1], 'utf8'), sandbox);   // background.js
(async () => {
  await sandbox.runTask({ id: 'p1', kind: 'page', url: PAGE_URL });    // ok(计 1 次访问)
  await sandbox.runTask({ id: 'p2', kind: 'page', url: PAGE_URL });    // ok(计 2)
  mode = 'http-403';
  await sandbox.runTask({ id: 'p3', kind: 'page', url: PAGE_URL });    // error(计 3)
  mode = 'torrent-ok';
  await sandbox.runTask({ id: 't1', kind: 'torrent', url: DL_URL });   // ok(下种计数独立)
  mode = 'torrent-login';
  await sandbox.runTask({ id: 't2', kind: 'torrent', url: DL_URL });   // login
  mode = 'page-ok';
  const CAPS = JSON.parse(vm.runInContext('JSON.stringify(SITE_CAPS)', sandbox));  // 阈值动态取: 不硬编码(漂移教训)
  for (let i = 0; i < CAPS.page.perHour - 3; i += 1) await sandbox.requireAllowance('page', PAGE_URL);  // 计满本时访问额度(3+fill=cap)
  const quota = await sandbox.runTask({ id: 'p4', kind: 'page', url: PAGE_URL }); // 超限那次 → quota
  await sandbox.flushEvents();
  process.stdout.write(JSON.stringify({ quotaPayload: quota.payload, events: store.events || [] }));
})();
"""

#: 真跑 background.js 的日志场景: 1.默认记录级别 info ⇒ debug 直接丢, 且条目字段齐全、超长字段截断
#: 2.环形上限 10 ⇒ 灌 25 条只留最新 10 条 3.记录级别实时生效(debug 收得进 / error 起滤掉 info)
#: 4.clearLogs 清空后 storage 里是空数组。
_NODE_RUN_LOGGER = """
const fs = require('fs');
const vm = require('vm');
const noop = { addListener() {} };
const store = {};
const chrome = {
  alarms: { create() {}, onAlarm: noop },
  runtime: { onInstalled: noop, onStartup: noop, onMessage: noop },
  permissions: { onAdded: noop },
  storage: { onChanged: noop, local: {   // onChanged: background.js 顶层注册了「设置联动 / 外部清空采纳」监听
    get: (defaults) => {
      const out = {};
      for (const key of Object.keys(defaults || {})) out[key] = (key in store) ? store[key] : defaults[key];
      return Promise.resolve(out);
    },
    set: (obj) => { Object.assign(store, obj); return Promise.resolve(); },
  } },
};
const sandbox = { chrome, importScripts: () => {}, console, setTimeout, clearTimeout, Date, Promise, JSON };
vm.createContext(sandbox);
vm.runInContext(fs.readFileSync(process.argv[3], 'utf8'), sandbox);   // discovery.js(默认发现端口常量; 模拟 importScripts)
vm.runInContext(fs.readFileSync(process.argv[2], 'utf8'), sandbox);   // site-caps.js(模拟 importScripts)
vm.runInContext(fs.readFileSync(process.argv[1], 'utf8'), sandbox);   // background.js
(async () => {
  const out = {};
  await sandbox.log('debug', '任务', 'debug 行(应被丢)');
  await sandbox.log('info', '命令', '收到命令', { 站点: 'pt.example.com', url: 'https://pt.example.com/x', 耗时: '12ms' });
  await sandbox.log('warn', '配额', 'warn 行');
  await sandbox.log('error', '任务', 'error 行', { url: 'ab'.repeat(1000) });
  await sandbox.flushLogs();
  out.byLevel = (store.logs || []).map((e) => e.lvl);
  out.fields = (store.logs || [])[0];
  const longEntry = (store.logs || []).find((e) => e.lvl === 'error');
  out.longLen = (longEntry.url || '').length;
  out.longMark = (longEntry.url || '').includes('…(共');
  sandbox.applyLogSettings(10, undefined);
  for (let i = 1; i <= 25; i += 1) await sandbox.log('info', '任务', '行 ' + i);
  await sandbox.flushLogs();
  out.ringLen = store.logs.length;
  out.ringFirst = store.logs[0].msg;
  out.ringLast = store.logs[store.logs.length - 1].msg;
  sandbox.applyLogSettings(undefined, 'debug');
  await sandbox.log('debug', '任务', 'debug 行(应收)');
  sandbox.applyLogSettings(undefined, 'error');
  await sandbox.log('info', '任务', 'info 行(应被丢)');
  await sandbox.flushLogs();
  out.debugKept = store.logs.some((e) => e.msg === 'debug 行(应收)');
  out.infoDropped = !store.logs.some((e) => e.msg === 'info 行(应被丢)');
  await sandbox.clearLogs();
  out.afterClear = Array.isArray(store.logs) && store.logs.length === 0;
  process.stdout.write(JSON.stringify(out));
})();
"""

#: 连不上时的降噪场景(2026-09-28 用户实报: 后端不在跑时每轮一条全量排查清单 ERROR + 状态栏同文,
#: 日志环被复读机灌满)。真跑 background.js 的 pollAll 五步: 1.首报全量 2.连败降 debug 3.第 30 轮重提
#: 4.恢复补 INFO 并清计数 5.恢复后再挂重新首报。记录级别预置 debug —— 连败期的 debug 短句要看得见;
#: normalize.js 也要真载入(safeEndpoint 要用 normalizeEndpoint)。
_NODE_RUN_NOISE = """
const fs = require('fs');
const vm = require('vm');
const noop = { addListener() {} };
const EP = 'http://127.0.0.1:18788';
const TASKS_URL = EP + '/api/hr/tasks';
// discoveryAddress 置空 = 显式关闭发现: 本用例钉的是「连接失败降噪」, 不让发现流的日志混进计数
const store = { enabled: true, logLevel: 'debug', discoveryAddress: '', instances: [{ name: '本机', endpoint: EP, token: 't' }] };
let down = true;
const chrome = {
  alarms: { create() {}, onAlarm: noop },
  runtime: { onInstalled: noop, onStartup: noop, onMessage: noop },
  permissions: { onAdded: noop },
  storage: { onChanged: noop, local: {   // onChanged: background.js 顶层注册了「设置联动 / 外部清空采纳」监听
    get: (defaults) => {
      const out = {};
      for (const key of Object.keys(defaults || {})) out[key] = (key in store) ? store[key] : defaults[key];
      return Promise.resolve(out);
    },
    set: (obj) => { Object.assign(store, obj); return Promise.resolve(); },
  } },
};
const sandbox = { chrome, importScripts: () => {}, console, setTimeout, clearTimeout, Date, Promise, JSON, URL,
  fetch: async () => {
    if (down) throw new TypeError('Failed to fetch');
    return { ok: true, status: 200, text: async () => '', json: async () => ({ tasks: [] }) };
  } };
vm.createContext(sandbox);
vm.runInContext(fs.readFileSync(process.argv[2], 'utf8'), sandbox);   // normalize.js(safeEndpoint 要用)
vm.runInContext(fs.readFileSync(process.argv[3], 'utf8'), sandbox);   // discovery.js(与 importScripts 同序)
vm.runInContext(fs.readFileSync(process.argv[4], 'utf8'), sandbox);   // site-caps.js(模拟 importScripts)
vm.runInContext(fs.readFileSync(process.argv[1], 'utf8'), sandbox);   // background.js
const delta = async (fn) => {   // 只取本轮新增的日志行(级别|类别|文案)
  const before = (store.logs || []).length;
  await fn();
  return (store.logs || []).slice(before).map((e) => e.lvl + '|' + e.cat + '|' + e.msg);
};
(async () => {
  const out = {};
  out.r1 = await delta(() => sandbox.pollAll('定时'));            // 第 1 轮: 首报全量
  out.r2 = await delta(() => sandbox.pollAll('定时'));            // 第 2 轮: 连败降噪
  out.r3 = await delta(() => sandbox.pollAll('定时'));            // 第 3 轮: 同上
  out.streak = JSON.parse(JSON.stringify(store.netFailStreak || {}));   // 深拷贝快照: 活引用会被后续轮次原地变异
  store.netFailStreak = { [TASKS_URL]: { n: 29 } };                     // 造「已连败 29 轮」
  out.r30 = await delta(() => sandbox.pollAll('定时'));                  // 第 30 轮: 重提全量
  down = false;
  out.rOk = await delta(() => sandbox.pollAll('定时'));                  // 恢复: 补一句 INFO + 清计数
  out.streakAfterOk = JSON.parse(JSON.stringify(store.netFailStreak || {}));
  down = true;
  out.rAgain = await delta(() => sandbox.pollAll('定时'));        // 恢复后再挂: 重新首报
  process.stdout.write(JSON.stringify(out));
})();
"""

#: 真跑 discovery.js —— 候选推导 / 合并语义 / 配对判定 / 形态过滤(纯函数, node 直接 eval)。
_NODE_RUN_DISCOVERY_HELPERS = """
const fs = require('fs');
const src = fs.readFileSync(process.argv[1], 'utf8');
const mod = new Function(src + '\\nreturn {API_DISCOVER, DISCOVERY_DEFAULT_PORT, discoveryCandidates, buildDiscoveryUrl, pairingNeeded, mergeInstances, isManualEntry, validDiscoveryPayload};')();
const out = {};
out.apiDiscover = mod.API_DISCOVER;
out.defaultPort = mod.DISCOVERY_DEFAULT_PORT;
out.cands = mod.discoveryCandidates('http://192.168.1.10:18788');
out.candsCap = mod.discoveryCandidates('http://192.168.1.10:65534');
out.candsBad = mod.discoveryCandidates('not-a-url');
out.url = mod.buildDiscoveryUrl('http://192.168.1.10:18788/');
out.pairYes = mod.pairingNeeded({ status: 401, error: 'pairing_required' });
out.pairNoStatus = mod.pairingNeeded({ status: 403, error: 'pairing_required' });
out.pairNoError = mod.pairingNeeded({ status: 401, error: 'unauthorized' });
out.merged = mod.mergeInstances(
  [
    { name: 'm', endpoint: 'http://192.168.1.10:5001', token: 'old' },
    { name: 'hand', endpoint: 'http://127.0.0.1:8788', token: 'h' },
  ],
  [
    { name: 'd1', endpoint: 'http://192.168.1.10:5001', token: 'new' },
    { name: 'd2', endpoint: 'http://192.168.1.10:5002', token: 't2' },
    { name: 'half', endpoint: 'http://192.168.1.10:5003' },
  ]
);
// 整批替换: 旧的 discovered 条目(死端点)必须被剪除, 手动条目照旧
out.replaced = mod.mergeInstances(
  [
    { name: 'hand', endpoint: 'http://127.0.0.1:8788', token: 'h' },
    { name: 'dead', endpoint: 'http://192.168.1.10:5099', token: 'x', source: 'discovered' },
  ],
  [
    { name: 'd1', endpoint: 'http://192.168.1.10:5001', token: 'new' },
    { name: 'd2', endpoint: 'http://192.168.1.10:5002', token: 't2' },
  ]
);
// 空集例外(C1): 发现返回空 ⇒ 保留旧发现集, 绝不清空
out.emptyKept = mod.mergeInstances(
  [
    { name: 'hand', endpoint: 'http://127.0.0.1:8788', token: 'h' },
    { name: 'stale', endpoint: 'http://192.168.1.10:5099', token: 'x', source: 'discovered' },
  ],
  []
);
out.manualFlags = [
  mod.isManualEntry({ endpoint: 'http://a:1' }),
  mod.isManualEntry({ endpoint: 'http://a:1', source: 'discovered' }),
  mod.isManualEntry(null),
];
out.validOk = mod.validDiscoveryPayload({ instances: [{ endpoint: 'http://x:1', token: 't' }] });
out.validNoArray = mod.validDiscoveryPayload({});
out.validHalf = mod.validDiscoveryPayload({ instances: [{ endpoint: 'http://x:1' }] });
process.stdout.write(JSON.stringify(out));
"""

_DISCOVERY_HELPERS_TRACE: dict = {}


def discovery_helpers_trace() -> dict:
    """跑一次 node 拿 discovery.js 纯函数的全部断言点(缓存: 合并语义的多条用例共用同一次 node 运行)"""
    if _DISCOVERY_HELPERS_TRACE:
        return _DISCOVERY_HELPERS_TRACE
    node = _node()
    if not node:
        return {}
    proc = _run_node([node, "-e", _NODE_RUN_DISCOVERY_HELPERS, str(DISCOVERY_JS)])
    assert proc.returncode == 0, f"node 执行 discovery.js 失败: {proc.stderr.strip()}"
    _DISCOVERY_HELPERS_TRACE.update(json.loads(proc.stdout))
    return _DISCOVERY_HELPERS_TRACE


#: 真跑 discovery.js 的裁决状态机 adjudicateInstances(计划 26-11-10-0515 装置二/S4a, 纯函数):
#: 六态真值表 + P2 手动恒服务 + D8 兼容粒度(应答份)+ 标签回落与去重。
_NODE_RUN_ADJUDICATE = """
const fs = require('fs');
const src = fs.readFileSync(process.argv[1], 'utf8');
const mod = new Function(src + '\\nreturn {adjudicateInstances, answerLabelNames, instanceLabel, servedInstancesOf};')();
const M = [{ name: 'm', endpoint: 'http://127.0.0.1:6001', token: 'km' }];
const P = [{ id: 'p', name: 'prod', endpoint: 'http://127.0.0.1:5001', token: 'k1' }];
const D = [{ id: 'd', name: 'dev', endpoint: 'http://127.0.0.1:5002', token: 'k2' }];
const out = {};
// 唯一应答 + 无选择 -> auto: 手动置顶 + 整份照收, 选择 = 应答唯一标签(待持久化)
out.auto = mod.adjudicateInstances([{ port: '18788', instances: P }], [], M);
// D8 legacy 行: 旧后端聚合全机 = 一份含 N 实例的应答, 恰 1 份照收全部(等价今天);
// 但标签去重后 >1 -> selection 空(不持久化, 下轮重新裁决 —— 旧 uuid 不被 pin)
out.legacy = mod.adjudicateInstances([{ port: '18788', instances: [P[0], D[0]] }], [], []);
// 两份应答 + 无选择 -> needsSelection: 一个都不服务(只手动), 无选择可持久化
out.needsSel = mod.adjudicateInstances(
  [{ port: '18788', instances: P }, { port: '18789', instances: D }], [], M
);
// 有选择 -> 只服务所选标签的应答(另一份不进服务集)
out.selected = mod.adjudicateInstances(
  [{ port: '18788', instances: P }, { port: '18789', instances: D }], ['prod'], M
);
// 撞名歧义: 两份应答都带所选标签(两 clone 撞名 / legacy 应答含同名条) -> 不允许以
// 「用户已选择」名义静默全服务, 只打手动, 选择原样保留, 绝不改投
out.ambiguous = mod.adjudicateInstances(
  [{ port: '18788', instances: P },
   { port: '18789', instances: [{ id: 'p2', name: 'prod', endpoint: 'http://127.0.0.1:5011', token: 'kx' }] }],
  ['prod'], M
);
// 所选 clone 消失 -> selectedMissing: 服务空转(只手动), 绝不自动改投别家, 选择原样保留
out.selMissing = mod.adjudicateInstances([{ port: '18789', instances: D }], ['prod'], M);
// 零应答 + 有选择: 同为空转
out.noAnswerSel = mod.adjudicateInstances([], ['prod'], M);
// 零应答 + 无选择: noAnswer
out.noAnswer = mod.adjudicateInstances(null, null, null);
// 缺 name 的实例按 endpoint 当标签(与持久化同一把钥匙)
out.labelFallback = mod.adjudicateInstances(
  [{ port: '18788', instances: [{ endpoint: 'http://127.0.0.1:5009', token: 't' }] }], [], []
);
// 空 instances 的应答不算一份候选(没有可服务实体), 不把 1 份真应答顶成 needsSelection
out.emptyAnswer = mod.adjudicateInstances(
  [{ port: '18788', instances: [] }, { port: '18789', instances: D }], [], M
);
// 与手动同端点的发现条目让位(Q8 手动整条胜延伸到服务面): 不重复进服务集
out.manCollide = mod.adjudicateInstances(
  [{ port: '18788', instances: [{ id: 'x', name: 'm2', endpoint: 'http://127.0.0.1:6001', token: 'k9' }] }], [], M
);
// 同一份应答内 endpoint 重复 -> 服务集去重保首个(对齐 mergeInstances, 计数不虚高 —— 评审轮 2 修 3a)
out.dupEps = mod.adjudicateInstances(
  [{ port: '18788', instances: [
    { id: 'a1', name: 'a', endpoint: 'http://127.0.0.1:5021', token: 't1' },
    { id: 'a2', name: 'b', endpoint: 'http://127.0.0.1:5021', token: 't2' },
  ] }],
  [], []
);
// 缺 token 的手动条目: 消费面 isManualEntry 现判放行, 服务集**原样透传**同口径(计数不虚低 —— 修 3b)
out.tokenlessManual = mod.adjudicateInstances([{ port: '18788', instances: P }], [], [
  { name: 'm3', endpoint: 'http://127.0.0.1:6003' },
]);
// 同一 clone 多条目同标签 -> 标签去重; 缺 name 缺 endpoint 的废条不给标签
out.labels = mod.answerLabelNames([
  { name: 'nas', endpoint: 'a' }, { name: 'nas', endpoint: 'b' }, { endpoint: 'c' }, { name: '  ' },
]);
// 消费面过滤 servedInstancesOf: 裁决快照缺失 = 升级瞬态, 退化全量(等价升级前);
// needsSelection/空 discovered = 只手动; selected = 手动 + 白名单端点; 手动按 isManualEntry
// 现判(裁决轮间隙新加的手动条目照常服务); 顺序保持存储原序
const STORE = [
  M[0],
  { name: 'd1', endpoint: 'http://127.0.0.1:5001', token: 'k1', source: 'discovered' },
  { name: 'd2', endpoint: 'http://127.0.0.1:5002', token: 'k2', source: 'discovered' },
  { name: 'm2', endpoint: 'http://127.0.0.1:6002', token: 'km2' },
];
out.wireFallback = mod.servedInstancesOf(STORE, null);
out.wireNeeds = mod.servedInstancesOf(STORE, { state: 'needsSelection', discovered: [] });
out.wireSelected = mod.servedInstancesOf(STORE, { state: 'selected', discovered: ['http://127.0.0.1:5001'] });
out.wireLegacyVerdict = mod.servedInstancesOf(STORE, {});
process.stdout.write(JSON.stringify(out));
"""

_ADJUDICATE_TRACE: dict = {}


def adjudicate_trace() -> dict:
    """跑一次 node 拿裁决状态机的全部断言点(缓存: 裁决规则多条用例共用同一次 node 运行)"""
    if _ADJUDICATE_TRACE:
        return _ADJUDICATE_TRACE
    node = _node()
    if not node:
        return {}
    proc = _run_node([node, "-e", _NODE_RUN_ADJUDICATE, str(DISCOVERY_JS)])
    assert proc.returncode == 0, f"node 执行 discovery.js 裁决状态机失败: {proc.stderr.strip()}"
    _ADJUDICATE_TRACE.update(json.loads(proc.stdout))
    return _ADJUDICATE_TRACE


#: 真跑 background.js 的发现裁决流程(S4a): 两 clone 各占一个候选口应答 —— 多命中收集(不再 find-first)/
#: needsSelection 零服务零持久化 / 按选择服务 / 所选消失空转且 activeNames 抗发现集整批替换 /
#: 清除选择回 auto 并持久化 / 手动条目恒服务 / D8 legacy 应答(旧后端聚合全机)恰 1 份整份自动服务 /
#: r7-r8(T4 评审修 3): auto pin 双写者竞态 —— 窗口内用户写入保住(pin 放弃), 对照无竞态 pin 照常。
_NODE_RUN_DISCOVERY_VERDICT = """
const fs = require('fs');
const vm = require('vm');
const noop = { addListener() {} };
const store = { enabled: true, logLevel: 'debug', discoveryAddress: 'http://127.0.0.1:18788' };
let mode = 'two';   // two = 两 clone 各占一口 | devOnly = 只剩 dev | prodOnly | legacy = 旧后端聚合全机
let injectPinRace = false;   // T4 评审修 3 竞态注入: 模拟选项页 serveToggleChange 在 pin 窗口内落盘
const CLONE_P = { instances: [{ id: 'p', name: 'prod', endpoint: 'http://127.0.0.1:5001', token: 'k1' }] };
const CLONE_D = { instances: [{ id: 'd', name: 'dev', endpoint: 'http://127.0.0.1:5002', token: 'k2' }] };
const LEGACY = { instances: [
  { id: 'l1', name: 'old1', endpoint: 'http://127.0.0.1:5003', token: 'k3' },
  { id: 'l2', name: 'old2', endpoint: 'http://127.0.0.1:5004', token: 'k4' },
] };
const chrome = {
  alarms: { create() {}, onAlarm: noop },
  runtime: { onInstalled: noop, onStartup: noop, onMessage: noop },
  permissions: { onAdded: noop },
  storage: { onChanged: noop, local: {
    get: (defaults) => {
      // 竞态钩子: runDiscovery 的 auto pin 落盘前会**重读一次** activeNames(单键 get)—— 注入开启时
      // 在这一刻模拟选项页 serveToggleChange 的写入已落盘(双写者窗口)
      if (injectPinRace && defaults && Object.keys(defaults).length === 1 && 'activeNames' in defaults) {
        store.activeNames = ['userChoice'];
      }
      const out = {};
      for (const k of Object.keys(defaults || {})) out[k] = (k in store) ? store[k] : defaults[k];
      return Promise.resolve(out);
    },
    set: (obj) => { Object.assign(store, obj); return Promise.resolve(); },
  } },
};
const sandbox = { chrome, importScripts: () => {}, console, setTimeout, clearTimeout, Date, Promise, JSON, URL,
  fetch: async (url) => {
    const u = String(url);
    if (!u.endsWith('/api/hr/discover')) return { ok: true, status: 200, json: async () => ({ tasks: [] }) };
    const port = Number(new URL(u).port);
    const hit = (body) => ({ status: 200, json: async () => body });
    const miss = () => ({ status: 404, json: async () => ({}) });
    if (mode === 'two') {
      if (port === 18788) return hit(CLONE_P);
      if (port === 18789) return hit(CLONE_D);
      return miss();
    }
    if (mode === 'devOnly') return port === 18789 ? hit(CLONE_D) : miss();
    if (mode === 'prodOnly') return port === 18788 ? hit(CLONE_P) : miss();
    if (mode === 'legacy') return port === 18788 ? hit(LEGACY) : miss();
    return miss();
  } };
vm.createContext(sandbox);
vm.runInContext(fs.readFileSync(process.argv[2], 'utf8'), sandbox);   // normalize.js
vm.runInContext(fs.readFileSync(process.argv[3], 'utf8'), sandbox);   // discovery.js
vm.runInContext(fs.readFileSync(process.argv[4], 'utf8'), sandbox);   // site-caps.js
vm.runInContext(fs.readFileSync(process.argv[1], 'utf8'), sandbox);   // background.js
const endpoints = () => (store.instances || []).map((e) => e.endpoint);
const snap = (v) => JSON.parse(JSON.stringify(v));
(async () => {
  const out = {};
  store.instances = [{ name: 'm1', endpoint: 'http://127.0.0.1:6001', token: 'km' }];   // 手动条目
  // r1: 两份应答 + 无选择 -> needsSelection: 发现条目全落库(选项页要列全), 但服务集只手动、不持久化选择
  out.r1 = await sandbox.runDiscovery('t');
  out.r1Endpoints = endpoints();
  out.r1Active = snap(store.activeNames === undefined ? null : store.activeNames);
  out.r1Snapshot = snap(store.lastDiscovery || null);
  // r2: 按选择 prod 服务 -> 服务集 = 手动 + prod
  store.activeNames = ['prod'];
  out.r2 = await sandbox.runDiscovery('t');
  out.r2Active = snap(store.activeNames);
  out.r2Snapshot = snap(store.lastDiscovery || null);
  // r3: 所选 prod 消失(只剩 dev) -> selectedMissing 空转; prod 条目被发现集整批替换剪除,
  //     但 activeNames 纹丝不动(独立存储键, 抗整批替换 = S4a 硬要求)
  mode = 'devOnly';
  out.r3 = await sandbox.runDiscovery('t');
  out.r3Endpoints = endpoints();
  out.r3Active = snap(store.activeNames);
  out.r3Snapshot = snap(store.lastDiscovery || null);
  // r4: 用户清除选择 -> 回无选择分支: 单份应答 auto, 选择持久化为该应答的全部标签
  store.activeNames = [];
  out.r4 = await sandbox.runDiscovery('t');
  out.r4Active = snap(store.activeNames);
  out.r4Snapshot = snap(store.lastDiscovery || null);
  // r5: 选择 dev + 两份应答 -> 只服务 dev 一份(prod 不进服务集)
  mode = 'two';
  out.r5 = await sandbox.runDiscovery('t');
  out.r5Active = snap(store.activeNames);
  out.r5Snapshot = snap(store.lastDiscovery || null);
  // r6(D8 legacy 行): 清选择后单份 legacy 应答(聚合全机 2 实例) -> auto 整份照收并持久化两个标签
  mode = 'legacy';
  store.activeNames = [];
  out.r6 = await sandbox.runDiscovery('t');
  out.r6Endpoints = endpoints();
  out.r6Active = snap(store.activeNames);
  out.r6Snapshot = snap(store.lastDiscovery || null);
  // r7(T4 评审修 3): auto pin 的双写者竞态 —— 选项页在 runDiscovery 读裁决输入与落盘之间写入
  // activeNames(['userChoice'])时, pin 必须放弃(重读非空), 用户写入保住不被整组覆盖;
  // 服务集裁决照常(auto 是服务面结论, pin 只是被放弃的选择持久化)
  mode = 'prodOnly';
  store.activeNames = [];
  injectPinRace = true;
  out.r7 = await sandbox.runDiscovery('t');
  injectPinRace = false;
  out.r7Verdict = out.r7.verdict;
  out.r7Active = snap(store.activeNames);
  // r8 对照: 无窗口写入时 auto pin 照常落盘(唯一标签持久化)
  store.activeNames = [];
  out.r8 = await sandbox.runDiscovery('t');
  out.r8Verdict = out.r8.verdict;
  out.r8Active = snap(store.activeNames);
  process.stdout.write(JSON.stringify(out));
})();
"""

_DISCOVERY_VERDICT_TRACE: dict = {}


def discovery_verdict_trace() -> dict:
    """跑一次 node 拿发现裁决流程的全部断言点(缓存: 多条用例共用同一次 node 运行)"""
    if _DISCOVERY_VERDICT_TRACE:
        return _DISCOVERY_VERDICT_TRACE
    node = _node()
    if not node:
        return {}
    proc = _run_node(
        [
            node, "-e", _NODE_RUN_DISCOVERY_VERDICT,
            background_bundle(),
            str(NORMALIZE_JS),
            str(DISCOVERY_JS),
            str(SITE_CAPS_JS)
        ]
    )
    assert proc.returncode == 0, f"node 跑 background.js 的发现裁决流程失败: {proc.stderr.strip()}"
    _DISCOVERY_VERDICT_TRACE.update(json.loads(proc.stdout))
    return _DISCOVERY_VERDICT_TRACE


#: 真跑 background.js 的**外呼消费面接线**(S4a 评审必修 1): pollAll / requestBackendRefresh /
#: probeAll 三条路径只打「裁决后服务集」(servedInstancesOf + 每轮落盘的 servedVerdict)——
#: needsSelection 态全轮询(含测试世界 clone)是 T3 提交态的回归, 这里钉死: 存储发现条目仍全量
#: (选项页列全), 三条外呼在 needsSelection / selectedMissing 态只打手动条目, selected 态打
#: 手动 + 所选 clone; 裁决快照 served 数与真实外呼数同源一致。
_NODE_RUN_SERVED_WIRING = """
const fs = require('fs');
const vm = require('vm');
const noop = { addListener() {} };
const EP_M = 'http://127.0.0.1:6001';    // 手动条目
const EP_P = 'http://127.0.0.1:5001';    // clone prod(候选口 18788)
const EP_D = 'http://127.0.0.1:5002';    // clone dev(候选口 18789)
const store = { enabled: true, logLevel: 'debug', discoveryAddress: 'http://127.0.0.1:18788' };
let mode = 'two';   // two = 两 clone 各占一口 | devOnly = 只剩 dev | prodOnly | empty = 200 + instances:[]
const CLONE_P = { instances: [{ id: 'p', name: 'prod', endpoint: EP_P, token: 'k1' }] };
const CLONE_D = { instances: [{ id: 'd', name: 'dev', endpoint: EP_D, token: 'k2' }] };
let dataFetches = [];
let onMessageFn = null;
const chrome = {
  alarms: { create() {}, onAlarm: noop },
  runtime: {
    onInstalled: noop, onStartup: noop,
    onMessage: { addListener: (fn) => { onMessageFn = fn; } },
  },
  permissions: { onAdded: noop },
  action: { onClicked: { addListener() {} } },
  storage: { onChanged: noop, local: {
    get: (defaults) => { const out = {}; for (const k of Object.keys(defaults || {})) out[k] = (k in store) ? store[k] : defaults[k]; return Promise.resolve(out); },
    set: (obj) => { Object.assign(store, obj); return Promise.resolve(); },
  } },
};
const sandbox = { chrome, importScripts: () => {}, console, setTimeout, clearTimeout, Date, Promise, JSON, URL,
  fetch: async (url, opts) => {
    const u = String(url);
    if (u.endsWith('/api/hr/discover')) {
      const port = Number(new URL(u).port);
    if (mode === 'two') {
      if (port === 18788) return { status: 200, json: async () => CLONE_P };
      if (port === 18789) return { status: 200, json: async () => CLONE_D };
      return { status: 404, json: async () => ({}) };
    }
    if (mode === 'empty') {
      // 单 clone 重启、registry 未热身: 端点有应答(200)但 instances 空
      return port === 18788 ? { status: 200, json: async () => ({ instances: [] }) } : { status: 404, json: async () => ({}) };
    }
    if (mode === 'prodOnly') return port === 18788 ? { status: 200, json: async () => CLONE_P } : { status: 404, json: async () => ({}) };
    return port === 18789 ? { status: 200, json: async () => CLONE_D } : { status: 404, json: async () => ({}) };
    }
    dataFetches.push(u);
    if (u.endsWith('/api/hr/refresh')) return { ok: true, status: 200, json: async () => ({ requested: ['a', 'b'] }) };
    if (u.startsWith(EP_D)) return { ok: false, status: 401, json: async () => ({}) };   // dev 探测/轮询给行级红
    return { ok: true, status: 200, json: async () => ({ tasks: [], next_poll_s: 60 }) };
  } };
vm.createContext(sandbox);
vm.runInContext(fs.readFileSync(process.argv[2], 'utf8'), sandbox);   // normalize.js
vm.runInContext(fs.readFileSync(process.argv[3], 'utf8'), sandbox);   // discovery.js
vm.runInContext(fs.readFileSync(process.argv[4], 'utf8'), sandbox);   // site-caps.js
vm.runInContext(fs.readFileSync(process.argv[1], 'utf8'), sandbox);   // background.js
const eps = () => dataFetches.map((u) => u.split('/api/')[0]);
const labels = (resp) => (resp.results || []).map((r) => String(r.line || '').split(':')[0]);
const snap = (v) => JSON.parse(JSON.stringify(v));
(async () => {
  const out = {};
  store.instances = [{ name: 'm1', endpoint: EP_M, token: 'km' }];
  // 阶段 1: 两份应答 + 无选择 -> needsSelection: 三条外呼都只打手动, 发现条目全量落库但零外呼
  await sandbox.runDiscovery('t');
  out.state = store.servedVerdict && store.servedVerdict.state;
  out.storedEndpoints = (store.instances || []).map((e) => e.endpoint);   // 全量落库(选项页列全)
  out.verdictDiscovered = store.servedVerdict && store.servedVerdict.discovered;
  dataFetches = [];
  await sandbox.pollAll('t');
  out.pollNeeds = eps();
  dataFetches = [];
  await sandbox.requestBackendRefresh();
  out.refreshNeeds = eps();
  let probeResp = null;
  onMessageFn({ type: 'probe-all' }, {}, (r) => { probeResp = r; });
  for (let i = 0; i < 400 && probeResp === null; i += 1) await new Promise((r) => setTimeout(r, 5));
  out.probeNeeds = labels(probeResp);
  // 阶段 2: 选择 prod -> selected: 轮询/探测/立即拉取都打 手动 + prod, 不碰 dev; 快照 served 数一致
  dataFetches = [];
  store.activeNames = ['prod'];
  const r2 = await sandbox.runDiscovery('t');
  out.state2 = r2.verdict;
  out.servedSnapshot = snap(store.lastDiscovery || {}).served;
  out.verdictDiscovered2 = store.servedVerdict && store.servedVerdict.discovered;
  dataFetches = [];
  await sandbox.pollAll('t');
  out.pollSelected = eps();
  dataFetches = [];
  await sandbox.requestBackendRefresh();
  out.refreshSelected = eps();
  out.refreshTotal = await sandbox.requestBackendRefresh();
  probeResp = null;
  onMessageFn({ type: 'probe-all' }, {}, (r) => { probeResp = r; });
  for (let i = 0; i < 400 && probeResp === null; i += 1) await new Promise((r) => setTimeout(r, 5));
  out.probeSelected = labels(probeResp);
  // 阶段 3: 所选 prod 消失(只剩 dev) -> selectedMissing: 三条外呼回落到只打手动(绝不改投 dev)
  mode = 'devOnly';
  const r3 = await sandbox.runDiscovery('t');
  out.state3 = r3.verdict;
  dataFetches = [];
  await sandbox.pollAll('t');
  out.pollMissing = eps();
  dataFetches = [];
  await sandbox.requestBackendRefresh();
  out.refreshMissing = eps();
  // 阶段 4(评审轮 2 修 1): 空应答击穿 C1 消费面 —— 先恢复单 clone auto 白名单, 再打
  // 「200 + instances:[]」(registry 未热身的重启瞬间): 落库面 C1 保留 prevDiscovered, 消费面
  // 白名单**沿用上轮**, 轮询不断(真死了也有失败可触发「失败即发现」, 自愈链路完整), 不清成停服
  mode = 'prodOnly';
  store.activeNames = [];
  const rp = await sandbox.runDiscovery('t');
  out.stateAutoP = rp.verdict;
  out.discAutoP = store.servedVerdict && store.servedVerdict.discovered;
  mode = 'empty';
  const re = await sandbox.runDiscovery('t');
  out.stateEmpty = re.verdict;
  out.discEmpty = store.servedVerdict && store.servedVerdict.discovered;
  out.snapshotEmpty = snap(store.lastDiscovery || {}).served;
  dataFetches = [];
  await sandbox.pollAll('t');
  out.pollEmpty = eps();
  process.stdout.write(JSON.stringify(out));
})();
"""

_SERVED_WIRING_TRACE: dict = {}


def served_wiring_trace() -> dict:
    """跑一次 node 拿外呼消费面接线的全部断言点(缓存: 多条用例共用同一次 node 运行)"""
    if _SERVED_WIRING_TRACE:
        return _SERVED_WIRING_TRACE
    node = _node()
    if not node:
        return {}
    proc = _run_node(
        [
            node, "-e", _NODE_RUN_SERVED_WIRING,
            background_bundle(),
            str(NORMALIZE_JS),
            str(DISCOVERY_JS),
            str(SITE_CAPS_JS)
        ]
    )
    assert proc.returncode == 0, f"node 跑 background.js 的外呼消费面接线失败: {proc.stderr.strip()}"
    _SERVED_WIRING_TRACE.update(json.loads(proc.stdout))
    return _SERVED_WIRING_TRACE


#: 真跑 background.js 的发现流程: 八候选并行探测(命中次位)/ 配对码随头上来 / 合并落盘 +
#: 清等待标记 / 401 pairing_required 置标记 / 异形应答按「非本服务」忽略 / 全未命中明确报告(退手动)。
#: !S4a 起应答全部收集进裁决 —— 桩只让次候选(18789)应答: 一个 clone 只绑一个口, 这是真实拓扑;
#:   多命中 + 裁决的专测在 _NODE_RUN_DISCOVERY_VERDICT(若让 7 个口全答同一份, 会被如实判成
#:   needsSelection, 那不是本用例要钉的东西)。
_NODE_RUN_DISCOVERY_FLOW = """
const fs = require('fs');
const vm = require('vm');
const noop = { addListener() {} };
const store = { enabled: true, logLevel: 'debug', discoveryAddress: 'http://192.168.1.10:18788', pairingCode: '123456' };
let mode = 'ok-second';   // 首候选被普通应用占用(404), 次候选命中
let calls = [];
const DISCOVER_BODY = { instances: [
  { id: 'a1', name: 'nas', endpoint: 'http://192.168.1.10:5001', token: 'k1' },
  { id: 'a2', name: 'nas2', endpoint: 'http://192.168.1.10:5002', token: 'k2' },
] };
const chrome = {
  alarms: { create() {}, onAlarm: noop },
  runtime: { onInstalled: noop, onStartup: noop, onMessage: noop },
  permissions: { onAdded: noop },
  storage: { onChanged: noop, local: {
    get: (defaults) => { const out = {}; for (const k of Object.keys(defaults || {})) out[k] = (k in store) ? store[k] : defaults[k]; return Promise.resolve(out); },
    set: (obj) => { Object.assign(store, obj); return Promise.resolve(); },
  } },
};
const sandbox = { chrome, importScripts: () => {}, console, setTimeout, clearTimeout, Date, Promise, JSON, URL,
  fetch: async (url, opts) => {
    calls.push([String(url), opts && opts.headers ? opts.headers['X-Hr-Pairing'] : undefined]);
    if (mode === 'down') throw new TypeError('Failed to fetch');
    if (mode === 'pairing') return { status: 401, json: async () => ({ error: 'pairing_required' }) };
    if (mode === 'weird') return { status: 200, json: async () => ({ html: '<html>not-us</html>' }) };
    if (mode === 'ok-second' && Number(new URL(url).port) !== 18789) return { status: 404, json: async () => ({}) };
    return { status: 200, json: async () => DISCOVER_BODY };
  } };
vm.createContext(sandbox);
vm.runInContext(fs.readFileSync(process.argv[2], 'utf8'), sandbox);   // normalize.js
vm.runInContext(fs.readFileSync(process.argv[3], 'utf8'), sandbox);   // discovery.js
vm.runInContext(fs.readFileSync(process.argv[4], 'utf8'), sandbox);   // site-caps.js
vm.runInContext(fs.readFileSync(process.argv[1], 'utf8'), sandbox);   // background.js
(async () => {
  const out = {};
  out.hit = await sandbox.runDiscovery('测试');
  out.hitCalls = calls.slice();
  out.instances = JSON.parse(JSON.stringify(store.instances || []));
  out.activeNames = JSON.parse(JSON.stringify(store.activeNames === undefined ? null : store.activeNames));
  out.snapshot = JSON.parse(JSON.stringify(store.lastDiscovery || null));
  out.pairingCleared = store.pairingNeeded;
  calls = []; mode = 'pairing';
  store.pairingNeeded = false;
  out.pair = await sandbox.runDiscovery('测试');
  out.pairFlag = store.pairingNeeded;
  mode = 'weird';
  out.weird = await sandbox.runDiscovery('测试');
  mode = 'down';
  out.down = await sandbox.runDiscovery('测试');
  process.stdout.write(JSON.stringify(out));
})();
"""

#: 真跑 background.js 的**自愈**场景(六轮 pollAll + 徽标四态), 一轮一断言点:
#: 1. 1 死 1 活(旧口径「全部实例连败」不触发) ⇒ 任一失败即发现 + 落结构化快照 + 台账/徽标
#: 2. 紧接着再跑一轮 ⇒ 60s 节流: 不重复发现
#: 3. 全 401(端点有应答=连接是通的, 距上次 70s) ⇒ **不**触发发现
#: 4. 同钟位正对照: 真失败 ⇒ 发现开火(证明第 3 轮的"没开火"不是被节流挡的)
#: 5. 实例清单为空 + 距上次 130s ⇒ 仍按周期发现(R1: 否则发现集为空时连接再也回不来)
#: 6. 徽标四态纯函数取值 + 禁用清空 + 图标点击开选项页
_NODE_RUN_SELFHEAL = """
const fs = require('fs');
const vm = require('vm');
const noop = { addListener() {} };
const A = 'http://127.0.0.1:9001';   // 恒活
const B = 'http://127.0.0.1:9002';   // 可坏
const store = {
  enabled: true, logLevel: 'debug', discoveryAddress: 'http://127.0.0.1:18788',
  instances: [{ name: 'a', endpoint: A, token: 't1' }, { name: 'b', endpoint: B, token: 't2' }],
};
let bDown = true;
let b401 = false;
let fetches = [];
let badge = { text: null, color: null, title: null };
let icon = null;
let opened = 0;
let onClicked = null;
const chrome = {
  alarms: { create() {}, onAlarm: noop },
  runtime: {
    onInstalled: noop, onStartup: noop, onMessage: noop,
    openOptionsPage: () => { opened += 1; return Promise.resolve(); },
  },
  permissions: { onAdded: noop },
  action: {
    onClicked: { addListener: (fn) => { onClicked = fn; } },
    setBadgeText: (o) => { badge.text = o.text; return Promise.resolve(); },
    setBadgeBackgroundColor: (o) => { badge.color = o.color; return Promise.resolve(); },
    setTitle: (o) => { badge.title = o.title; return Promise.resolve(); },
    setIcon: (o) => { icon = o.path; return Promise.resolve(); },
  },
  storage: { onChanged: noop, local: {
    get: (defaults) => { const out = {}; for (const k of Object.keys(defaults || {})) out[k] = (k in store) ? store[k] : defaults[k]; return Promise.resolve(out); },
    set: (obj) => { Object.assign(store, obj); return Promise.resolve(); },
  } },
};
const sandbox = { chrome, importScripts: () => {}, console, setTimeout, clearTimeout, Date, Promise, JSON, URL,
  fetch: async (url) => {
    const u = String(url);
    fetches.push(u);
    if (u.endsWith('/api/hr/discover')) {
      // 首候选被普通应用占用(404), 次候选(18788)命中 —— 逐候选结果因此有内容可渲染
      if (!u.includes(':18788')) return { status: 404, json: async () => ({}) };
      return { status: 200, json: async () => ({ instances: [{ id: 'd', name: 'd', endpoint: 'http://127.0.0.1:9003', token: 'k3' }] }) };
    }
    if (u.startsWith(B) && bDown) throw new TypeError('Failed to fetch');
    if (u.startsWith(B) && b401) return { status: 401, ok: false, json: async () => ({}) };
    return { ok: true, status: 200, json: async () => ({ tasks: [] }) };
  } };
vm.createContext(sandbox);
vm.runInContext(fs.readFileSync(process.argv[2], 'utf8'), sandbox);   // normalize.js
vm.runInContext(fs.readFileSync(process.argv[3], 'utf8'), sandbox);   // discovery.js
vm.runInContext(fs.readFileSync(process.argv[4], 'utf8'), sandbox);   // site-caps.js
vm.runInContext(fs.readFileSync(process.argv[1], 'utf8'), sandbox);   // background.js
const discovers = () => fetches.filter((u) => u.endsWith('/api/hr/discover')).length;
const snap = (v) => JSON.parse(JSON.stringify(v));
(async () => {
  const out = {};
  out.period = vm.runInContext('DISCOVERY_EVERY_MINUTES', sandbox);
  out.minGapMs = vm.runInContext('DISCOVERY_MIN_GAP_MS', sandbox);

  await sandbox.pollAll('定时');                       // 1. 1 死 1 活
  out.aDiscovers = discovers();
  out.aSnapshot = snap(store.lastDiscovery || null);
  out.aHealth = snap(store.instanceHealth || {});
  out.aBadge = snap(badge);

  await sandbox.pollAll('定时');                       // 2. 60s 节流
  out.bDiscovers = discovers();
  out.bHealth = snap(store.instanceHealth || {});

  store.lastDiscoveryAt = Date.now() - 70000;          // 3. 全 401: 有应答 ⇒ 不算失败
  bDown = false; b401 = true;
  await sandbox.pollAll('定时');
  out.cDiscovers = discovers();

  b401 = false; bDown = true;                          // 4. 同钟位正对照: 真失败 ⇒ 开火
  store.lastDiscoveryAt = Date.now() - 70000;
  await sandbox.pollAll('定时');
  out.dDiscovers = discovers();

  store.instances = [];                                // 5. 实例为空也跑周期发现(R1)
  store.lastDiscoveryAt = Date.now() - 130000;
  await sandbox.pollAll('定时');
  out.eDiscovers = discovers();
  out.eHealth = snap(store.instanceHealth || {});

  out.badgeStates = [                                  // 6. 徽标四态 + 禁用清空 + 点击
    sandbox.badgeStateOf({ instances: [], discoveryAddress: '' }),
    sandbox.badgeStateOf({
      instances: [{ endpoint: A }], discoveryAddress: 'http://127.0.0.1:18788', instanceHealth: { [A]: { ok: true } }
    }),
    sandbox.badgeStateOf({
      instances: [], discoveryAddress: 'http://127.0.0.1:18788', instanceHealth: {},
      lastDiscovery: { ok: false, answered: true }
    }),
    sandbox.badgeStateOf({
      instances: [{ endpoint: A }], discoveryAddress: 'http://127.0.0.1:18788', instanceHealth: {},
      lastDiscovery: { ok: false, answered: false }
    }),
  ];
  store.instances = [{ name: 'a', endpoint: A, token: 't1' }];
  store.instanceHealth = { [A]: { ok: true, at: Date.now(), note: 'a: 无任务', failStreak: 0 } };
  store.lastDiscovery = { ok: true, answered: true };
  await sandbox.refreshBadge();
  out.badgeOk = snap(badge);
  out.iconOk = snap(icon);
  store.enabled = false;
  await sandbox.refreshBadge();
  out.badgeDisabled = snap(badge);
  out.iconDisabled = snap(icon);
  // R4(计划 26-10-16-0214 S6): 四态图标外框 + 徽标文本仅「发现失败」态非空(平时零遮挡)
  const iconCfgs = [
    ['unconfigured', { instances: [], discoveryAddress: '' }],
    ['ok', { instances: [{ endpoint: A }], discoveryAddress: 'http://127.0.0.1:18788', instanceHealth: { [A]: { ok: true } } }],
    ['reconnecting', { instances: [{ endpoint: A }], discoveryAddress: 'http://127.0.0.1:18788', instanceHealth: {}, lastDiscovery: { ok: false, answered: true } }],
    ['discoveryFailed', { instances: [{ endpoint: A }], discoveryAddress: 'http://127.0.0.1:18788', instanceHealth: {}, lastDiscovery: { ok: false, answered: false } }],
  ];
  out.iconStates = [];
  for (const [st, cfg] of iconCfgs) {
    Object.assign(store, { enabled: true }, cfg);
    await sandbox.refreshBadge();
    out.iconStates.push({ state: st, text: badge.text, color: badge.color, icon: snap(icon), title: badge.title });
  }
  out.hasOnClicked = typeof onClicked === 'function';
  if (onClicked) await onClicked();
  out.opened = opened;
  // 评审轮 2 修 2: anyOk 按**服务集**算 —— 停服条目(第二个 clone 上线 -> needsSelection 把原
  // clone 停服)的健康台账冻结, 按全量算徽标恒亮「连接正常」, 与 P2「显性失败: 亮着等选」矛盾。
  // 同一份冻结 ok 台账: 白名单不含它 -> 不得亮 ok(回落 reconnecting); 白名单含它 -> 照常 ok。
  const FROZEN_D = { name: 'd', endpoint: 'http://127.0.0.1:9003', token: 'k', source: 'discovered' };
  const FROZEN_H = { 'http://127.0.0.1:9003': { ok: true, at: 1, note: '', state: 'ok', failStreak: 0 } };
  out.verdictBadgeFrozen = sandbox.badgeStateOf({
    instances: [FROZEN_D],
    discoveryAddress: 'http://127.0.0.1:18788',
    instanceHealth: FROZEN_H,
    servedVerdict: { state: 'needsSelection', discovered: [] },
  });
  out.verdictBadgeSelected = sandbox.badgeStateOf({
    instances: [FROZEN_D],
    discoveryAddress: 'http://127.0.0.1:18788',
    instanceHealth: FROZEN_H,
    servedVerdict: { state: 'selected', discovered: ['http://127.0.0.1:9003'] },
  });
  out.verdictBadgeNoVerdict = sandbox.badgeStateOf({
    instances: [FROZEN_D],
    discoveryAddress: 'http://127.0.0.1:18788',
    instanceHealth: FROZEN_H,
  });
  process.stdout.write(JSON.stringify(out));
})();
"""

_SELFHEAL_TRACE: dict = {}


def selfheal_trace() -> dict:
    """跑一次 node 拿自愈场景的全部断言点(缓存: 多条用例共用同一次 node 运行)"""
    if _SELFHEAL_TRACE:
        return _SELFHEAL_TRACE
    node = _node()
    if not node:
        return {}
    proc = _run_node(
        [node, "-e", _NODE_RUN_SELFHEAL,
         background_bundle(),
         str(NORMALIZE_JS),
         str(DISCOVERY_JS),
         str(SITE_CAPS_JS)]
    )
    assert proc.returncode == 0, f"node 跑 background.js 的自愈场景失败: {proc.stderr.strip()}"
    _SELFHEAL_TRACE.update(json.loads(proc.stdout))
    return _SELFHEAL_TRACE


#: 真跑 options.js::rowHealthOf(切出函数体, 不载入整页): 行级四态真值表 —— 数据源是后台落的
#: instanceHealth 台账条目(键=端点); 红(401/403)优先于 ok(401 在轮询口径里记 ok:true, 但表格必须
#: 标红); 旧台账无 state 字段按 C2 降级(ok->绿, 否则橙), 无迁移脚本。
_NODE_RUN_ROW_HEALTH = """
const fs = require('fs');
function grab(src, name) {
  const i = src.indexOf('function ' + name + '(');
  if (i < 0) throw new Error('未找到函数 ' + name);
  let depth = 0, seen = false;
  for (let k = i; k < src.length; k += 1) {
    const ch = src[k];
    if (ch === '{') { depth += 1; seen = true; }
    else if (ch === '}') { depth -= 1; if (seen && depth === 0) return src.slice(i, k + 1); }
  }
  throw new Error('函数体花括号不配平: ' + name);
}
const fn = new Function(grab(fs.readFileSync(process.argv[1], 'utf8'), 'rowHealthOf') + '\\nreturn rowHealthOf;')();
const cases = [
  ['null', null],
  ['empty', {}],
  ['ok', { ok: true }],
  ['ok-state-ok', { ok: true, state: 'ok' }],
  ['bad-401-oktrue', { ok: true, state: '401' }],
  ['bad-403-oktrue', { ok: true, state: '403' }],
  ['bad-401-okfalse', { ok: false, state: '401' }],
  ['bad-403-okfalse', { ok: false, state: '403' }],
  ['warn-legacy-no-state', { ok: false }],
  ['warn-down', { ok: false, state: 'down' }],
  ['warn-http', { ok: false, state: 'http' }],
  ['warn-bad-endpoint', { ok: false, state: 'bad-endpoint' }],
  ['warn-streak1', { ok: false, failStreak: 1 }],
  ['warn-streak2', { ok: false, failStreak: 2 }],
  ['warn-streak5-down', { ok: false, failStreak: 5, state: 'down' }],
];
process.stdout.write(JSON.stringify(cases.map(([k, h]) => ({ k, out: fn(h) }))));
"""

#: 真跑 background.js 的 probe-all 消息: 三实例各一(200 / 连不上 / 401), 逐实例只读探测,
#: 结论经 noteInstanceHealth 落台账 —— 实例表状态列的单一数据源(C1 单一写入口)。
_NODE_RUN_PROBE_ALL = """
const fs = require('fs');
const vm = require('vm');
const noop = { addListener() {} };
const A = 'http://127.0.0.1:9001';   // 200 无任务 => ok
const B = 'http://127.0.0.1:9002';   // 连不上 => down
const C = 'http://127.0.0.1:9003';   // 401 => ok:true + state:'401'(端点有应答, 行级红判据源)
const store = {
  enabled: true, logLevel: 'info', discoveryAddress: '',
  instances: [
    { name: 'a', endpoint: A, token: 't1' },
    { name: 'b', endpoint: B, token: 't2' },
    { name: 'c', endpoint: C, token: 't3' },
  ],
};
let onMessageFn = null;
const chrome = {
  alarms: { create() {}, onAlarm: noop },
  runtime: {
    onInstalled: noop, onStartup: noop,
    onMessage: { addListener: (fn) => { onMessageFn = fn; } },
    openOptionsPage: () => Promise.resolve(),
  },
  permissions: { onAdded: noop },
  action: {
    onClicked: { addListener() {} },
    setBadgeText: () => Promise.resolve(),
    setBadgeBackgroundColor: () => Promise.resolve(),
    setTitle: () => Promise.resolve(),
    setIcon: () => Promise.resolve(),
  },
  storage: { onChanged: noop, local: {
    get: (defaults) => { const out = {}; for (const k of Object.keys(defaults || {})) out[k] = (k in store) ? store[k] : defaults[k]; return Promise.resolve(out); },
    set: (obj) => { Object.assign(store, obj); return Promise.resolve(); },
  } },
};
const sandbox = { chrome, importScripts: () => {}, console, setTimeout, clearTimeout, Date, Promise, JSON, URL,
  fetch: async (url) => {
    const u = String(url);
    if (u.startsWith(A)) return { ok: true, status: 200, json: async () => ({ tasks: [], next_poll_s: 60 }) };
    if (u.startsWith(B)) throw new TypeError('Failed to fetch');
    if (u.startsWith(C)) return { ok: false, status: 401, json: async () => ({}) };
    throw new Error('unexpected fetch: ' + u);
  } };
vm.createContext(sandbox);
vm.runInContext(fs.readFileSync(process.argv[2], 'utf8'), sandbox);   // normalize.js
vm.runInContext(fs.readFileSync(process.argv[3], 'utf8'), sandbox);   // discovery.js
vm.runInContext(fs.readFileSync(process.argv[4], 'utf8'), sandbox);   // site-caps.js
vm.runInContext(fs.readFileSync(process.argv[1], 'utf8'), sandbox);   // background.js
(async () => {
  let resp = null;
  const sendResponse = (r) => { resp = r; };
  if (!onMessageFn) throw new Error('background.js 没注册 onMessage');
  onMessageFn({ type: 'probe-all' }, {}, sendResponse);
  for (let i = 0; i < 400 && resp === null; i += 1) await new Promise((r) => setTimeout(r, 5));
  process.stdout.write(JSON.stringify({ resp, health: store.instanceHealth || {} }));
})();
"""


def _js_func_body(js: str, name: str) -> str:
    """切出 `function name(...) { ... }` 的函数体(花括号配平; 模板串里的 ${} 自带配平)"""
    i = js.index(f"function {name}(")
    start = js.index("{", i)
    depth = 0
    for k in range(start, len(js)):
        if js[k] == "{":
            depth += 1
        elif js[k] == "}":
            depth -= 1
            if depth == 0:
                return js[start:k + 1]
    raise AssertionError(f"函数 {name} 花括号不配平")


def _js_string_literals(js: str) -> list:
    """JS 字符串字面量(单引号/双引号/反引号), 先剥注释 —— 反向断言只钉用户可见串, 不误伤历史注释"""
    body = re.sub(r"/\*.*?\*/", "", js, flags=re.S)
    body = re.sub(r"(?<![:\\])//[^\n]*", "", body)  # (?<!:) 放过 http:// 这类 URL
    return re.findall(r"'[^'\n]*'|\"[^\"\n]*\"|`[^`\n]*`", body)


#: 真跑 background.js::badgeIconOf(切出函数体): 四态 -> {16,32} 图标路径映射(R4 路径 A)。
_NODE_RUN_BADGE_ICON = """
const fs = require('fs');
function grab(src, name) {
  const i = src.indexOf('function ' + name + '(');
  if (i < 0) throw new Error('未找到函数 ' + name);
  let depth = 0, seen = false;
  for (let k = i; k < src.length; k += 1) {
    const ch = src[k];
    if (ch === '{') { depth += 1; seen = true; }
    else if (ch === '}') { depth -= 1; if (seen && depth === 0) return src.slice(i, k + 1); }
  }
  throw new Error('函数体花括号不配平: ' + name);
}
const src = fs.readFileSync(process.argv[1], 'utf8');
const iconDecl = src.indexOf('const BADGE_ICON = {');
const iconBlock = src.slice(iconDecl, src.indexOf('};', iconDecl) + 2);
const fn = new Function(iconBlock + '\\n' + grab(src, 'badgeIconOf') + '\\nreturn badgeIconOf;')();
process.stdout.write(JSON.stringify(['unconfigured', 'ok', 'reconnecting', 'discoveryFailed'].map((s) => [s, fn(s)])));
"""

#: 跨层机械比对(计划 26-10-15-2357 S6 + 档案「机械比对缺口」): 徽标态(background.js::badgeStateOf)与
#: 顶部总览态(options.js::connStateOf)是**同一条判据的两个展示面** —— 两份实现分头演化就会出现
#: 「徽标报警但页面说正常」这类最危险的静默漂移(用户最怕的正是这个)。这里把两个函数体各自从文件里
#: **切出来真跑**同一张真值表逐输入比对; 另钉四态键集(BADGE vs CONN_STATE_TEXT)与徽标图例文案同源。
_NODE_RUN_CROSS_LAYER_STATE = """
const fs = require('fs');
function grab(src, name) {
  const i = src.indexOf('function ' + name + '(');
  if (i < 0) throw new Error('未找到函数 ' + name);
  let depth = 0;
  let seen = false;
  for (let k = i; k < src.length; k += 1) {
    const ch = src[k];
    if (ch === '{') { depth += 1; seen = true; }
    else if (ch === '}') { depth -= 1; if (seen && depth === 0) return src.slice(i, k + 1); }
  }
  throw new Error('函数体花括号不配平: ' + name);
}
function objKeys(src, name) {
  const i = src.indexOf('const ' + name + ' = {');
  if (i < 0) throw new Error('未找到常量 ' + name);
  const body = src.slice(i, src.indexOf('};', i));
  return (body.match(/^\\s*([A-Za-z_][\\w]*):/gm) || []).map((s) => s.trim().replace(':', ''));
}
const bg = fs.readFileSync(process.argv[1], 'utf8');
const opt = fs.readFileSync(process.argv[2], 'utf8');
const disc = fs.readFileSync(process.argv[3], 'utf8');
const shared = fs.readFileSync(process.argv[4], 'utf8');
// S4: badgeStateOf / connStateOf 已抽到 shared-core.js(两页同一份真值源); 判据共用 sharedStateOf,
// 经 servedInstancesOf / isManualEntry 按服务集算 anyOk —— 切出函数体单独跑要把 discovery 依赖带上
const deps = grab(disc, 'isManualEntry') + '\\n' + grab(disc, 'servedInstancesOf') + '\\n';
const sharedDeps = grab(shared, 'splitPattern') + '\\n' + grab(shared, 'originGranted') + '\\n' + grab(shared, 'sharedStateOf') + '\\n';
const badgeFn = new Function(deps + sharedDeps + grab(shared, 'badgeStateOf') + '\\nreturn badgeStateOf;')();
const connFn = new Function(deps + sharedDeps + grab(shared, 'connStateOf') + '\\nreturn connStateOf;')();
const A = 'http://127.0.0.1:9001';
const cases = [
  { instances: [], discoveryAddress: '' },
  { instances: [], discoveryAddress: 'http://127.0.0.1:18788' },
  { instances: [{ endpoint: A }], discoveryAddress: '', instanceHealth: { [A]: { ok: true } } },
  {
    instances: [{ endpoint: A }], discoveryAddress: 'http://127.0.0.1:18788',
    instanceHealth: { [A]: { ok: false } }, lastDiscovery: { ok: false, answered: false }
  },
  {
    instances: [{ endpoint: A }], discoveryAddress: 'http://127.0.0.1:18788',
    instanceHealth: {}, lastDiscovery: { ok: false, answered: true }
  },
  { instances: [{ endpoint: A }], discoveryAddress: '', instanceHealth: {}, lastDiscovery: null },
  {
    instances: [{ endpoint: A }], discoveryAddress: 'http://127.0.0.1:18788',
    instanceHealth: { [A]: { ok: true } }, lastDiscovery: { ok: false, answered: false }
  },
  // 26-10-29-0147 D5: 通道通 + 站点未授权 ⇒ noSitePermission(必须压过 ok, 否则「连接正常」是假话)
  {
    instances: [{ endpoint: A }], discoveryAddress: '',
    instanceHealth: { [A]: { ok: true } },
    sitePerms: { 'https://pt.example.com': { granted: false, checkedAt: 1 } }
  },
  // 反向对照: 同样有未授权记录但端点不通 ⇒ 仍是重连中(不许拿站点未授权盖住连接故障)
  {
    instances: [{ endpoint: A }], discoveryAddress: '',
    instanceHealth: { [A]: { ok: false } },
    sitePerms: { 'https://pt.example.com': { granted: false, checkedAt: 1 } }
  },
  // 全部已授权 ⇒ 回到 ok
  {
    instances: [{ endpoint: A }], discoveryAddress: '',
    instanceHealth: { [A]: { ok: true } },
    sitePerms: { 'https://pt.example.com': { granted: true, checkedAt: 1 } }
  },
  // 26-11-10-0515 S4b: anyOk 按**服务集**算 —— needsSelection 停服后, 冻结的 ok 台账不许再报「连接正常」
  // (!instance 必须带 source:'discovered' —— 缺 source 按 C8 判手动, 手动恒服务, 那就不是本行要钉的事)
  {
    instances: [{ endpoint: A, source: 'discovered' }], discoveryAddress: 'http://127.0.0.1:18788',
    instanceHealth: { [A]: { ok: true } },
    servedVerdict: { state: 'needsSelection', discovered: [], at: 1 }
  },
  // 同一份台账在白名单内(被服务)照常 ok
  {
    instances: [{ endpoint: A, source: 'discovered' }], discoveryAddress: 'http://127.0.0.1:18788',
    instanceHealth: { [A]: { ok: true } },
    servedVerdict: { state: 'selected', discovered: [A], at: 1 }
  },
];
const badgeStart = bg.indexOf('const BADGE = {');
const badgeBlock = bg.slice(badgeStart, bg.indexOf('};', badgeStart) + 2);
const labels = (badgeBlock.match(/label: '([^']*)'/g) || []).map((s) => s.replace("label: '", '').replace("'", ''));
process.stdout.write(JSON.stringify({
  badgeOut: cases.map((c) => badgeFn(c)),
  connOut: cases.map((c) => connFn(c)),
  badgeKeys: objKeys(bg, 'BADGE'),
  connKeys: objKeys(opt, 'CONN_STATE_TEXT'),
  labels: labels,
}));
"""

#: 真跑 options.js **整页**(mock document/chrome, 计划 26-11-10-0515 S4b): 实例表名称列 + 行级服务开关
#: + 裁决横幅 + fetchSites/probeMainInstance 的「首个被服务实例」接线 —— chrome API 全 mock, load()
#: 真跑(实例表渲染 + 自动拉站点清单), 之后逐阶段驱动。
#: !发现条目 name 是用户可配自由字符串: XSS 转义(esc)与开关写入(activeNames)都在这里真跑钉死。
_NODE_RUN_OPTIONS_WIRING = """
const fs = require('fs');
const vm = require('vm');
const noop = { addListener() {} };
const EP_P = 'http://127.0.0.1:5001';   // clone prod(未选)
const EP_D = 'http://127.0.0.1:5002';   // clone dev(被服务)
const EP_M = 'http://127.0.0.1:6001';   // 手动条目(恒服务)
const store = {
  enabled: true,
  instances: [
    { name: 'prod', endpoint: EP_P, token: 'k1', source: 'discovered' },
    { name: 'dev', endpoint: EP_D, token: 'k2', source: 'discovered' },
    { name: 'm1', endpoint: EP_M, token: 'km' },
  ],
  servedVerdict: { state: 'selected', discovered: [EP_D], at: 1 },
  activeNames: ['dev'],
  lastDiscovery: { at: 1, ok: true, port: '18789', ports: ['18789'], verdict: 'selected', served: 2, merged: 2, answered: true, candidates: ['x'], probes: [{ note: '' }] },
  discoveryAddress: 'http://127.0.0.1:18788',
};
const els = {};
function mkEl(id) {
  return {
    id: id,
    value: '', textContent: '', innerHTML: '', checked: false, className: '', open: false, hidden: false,
    dataset: {},
    listeners: {},
    scrolled: [],
    addEventListener(type, fn) { this.listeners[type] = fn; },
    classList: { toggle() {}, add() {}, remove() {} },
    scrollIntoView(opts) { this.scrolled.push(opts || null); },
  };
}
const document = {
  getElementById: (id) => (els[id] || (els[id] = mkEl(id))),
  querySelectorAll: () => [],
  addEventListener() {},
};
let siteFetches = [];
const chrome = {
  storage: { onChanged: noop, local: {
    get: (defaults) => { const out = {}; for (const k of Object.keys(defaults || {})) out[k] = (k in store) ? store[k] : defaults[k]; return Promise.resolve(out); },
    set: (obj) => { Object.assign(store, obj); return Promise.resolve(); },
  } },
  permissions: { getAll: async () => ({ origins: [] }), request: async () => true },
  runtime: { sendMessage: async () => ({ ok: true }) },
};
const sandbox = {
  chrome, document, window: { addEventListener() {} },
  console, setTimeout, clearTimeout, Date, Promise, JSON, URL,
  fetch: async (url) => {
    siteFetches.push(String(url));
    const u = String(url);
    if (u.indexOf('/api/hr/sites') >= 0) return { ok: true, status: 200, json: async () => ({ sites: [{ site: 'demo', origin: 'https://demo.example' }] }) };
    if (u.indexOf('/api/hr/tasks') >= 0) return { ok: true, status: 200, json: async () => ({ tasks: [], next_poll_s: 60 }) };
    return { ok: true, status: 200, json: async () => ({}) };
  },
};
vm.createContext(sandbox);
vm.runInContext(fs.readFileSync(process.argv[2], 'utf8'), sandbox);   // normalize.js
vm.runInContext(fs.readFileSync(process.argv[3], 'utf8'), sandbox);   // discovery.js(instanceLabel 等)
vm.runInContext(fs.readFileSync(process.argv[4], 'utf8'), sandbox);   // site-caps.js
vm.runInContext(fs.readFileSync(process.argv[5], 'utf8'), sandbox);   // shared-core.js( connStateOf / originGranted )
vm.runInContext(fs.readFileSync(process.argv[1], 'utf8'), sandbox);   // options.js(顶层 wiring + load)
async function settle() { for (let i = 0; i < 400; i += 1) await new Promise((r) => setTimeout(r, 5)); }
(async () => {
  const out = {};
  await settle();   // load() 完成: 实例表渲染 + 自动拉站点清单(取首个被服务实例)
  out.rows = els.instList.innerHTML;
  out.sitesFetchOnLoad = siteFetches.slice();
  siteFetches = [];
  out.probeServed = await sandbox.probeMainInstance();
  out.probeFetches = siteFetches.slice();
  // 阶段 2: 服务集为空(needsSelection 停服且无手动条目 —— 手动恒服务 P2, 留着它服务集就不为空)
  // -> 两处接线显式报, 不静默、不回退 [0]
  store.servedVerdict = { state: 'needsSelection', discovered: [], at: 2 };
  store.activeNames = [];
  store.instances = [
    { name: 'prod', endpoint: EP_P, token: 'k1', source: 'discovered' },
    { name: 'dev', endpoint: EP_D, token: 'k2', source: 'discovered' },
  ];
  store.lastDiscovery = Object.assign({}, store.lastDiscovery, { verdict: 'needsSelection' });
  await sandbox.refreshConnFromStorage(false);
  siteFetches = [];
  await sandbox.fetchSites(true);
  out.statusEmptyServe = els.status.textContent;
  out.sitesFetchEmpty = siteFetches.slice();
  out.probeNoServed = await sandbox.probeMainInstance();
  out.bannerNeeds = { hidden: els.verdictBanner.hidden, html: els.verdictBanner.innerHTML };
  els.verdictBanner.listeners.click({ target: { id: 'verdictGoto' } });
  out.bannerScrolled = els.instTable.scrolled.slice();
  // 阶段 3: 行级服务开关 = 写 activeNames; 全部取消 = 清除选择(回「无选择」态)
  // !handler 是 async(set 落盘后才给状态行回执), 必须逐个 await, 否则读到的是竞态前的 status
  await els.instList.listeners.change({ target: { closest: () => ({ checked: true, dataset: { act: 'serve', i: '0' } }) } });
  out.activeAfterOn = JSON.parse(JSON.stringify(store.activeNames));
  await els.instList.listeners.change({ target: { closest: () => ({ checked: false, dataset: { act: 'serve', i: '0' } }) } });
  out.activeAfterOff = JSON.parse(JSON.stringify(store.activeNames));
  await els.instList.listeners.change({ target: { closest: () => ({ checked: false, dataset: { act: 'serve', i: '1' } }) } });
  out.activeAfterClear = JSON.parse(JSON.stringify(store.activeNames));
  out.statusAfterClear = els.status.textContent;
  // 阶段 4: 横幅只认 needsSelection/ambiguous/selectedMissing; auto/selected/noAnswer 不亮
  out.banners = {};
  for (const v of ['needsSelection', 'ambiguous', 'selectedMissing', 'auto', 'selected', 'noAnswer']) {
    store.lastDiscovery = Object.assign({}, store.lastDiscovery, { verdict: v });
    await sandbox.refreshConnFromStorage(false);
    out.banners[v] = { hidden: els.verdictBanner.hidden, html: els.verdictBanner.innerHTML };
  }
  // 阶段 4b: 开关初值的另外三条渲染路径(T4 评审修 1/修 2 + 轮 2 改判)——
  // a) ambiguous: 勾选值仍按 activeNames(可见可取消), 勾上的加 serve-halt 灰化(停服提示, 不与
  //    横幅矛盾); 且取消勾选真能摘除 activeNames(撞名恢复闭环: 摘致歧标签 -> 下轮回 needsSelection);
  // b) 无选择: 按 servedVerdict 白名单亮(白名单内勾 / 外不勾); c) 快照缺失: 退化全量全亮(升级瞬态)
  store.instances = [
    { name: 'prod', endpoint: EP_P, token: 'k1', source: 'discovered' },
    { name: 'dev', endpoint: EP_D, token: 'k2', source: 'discovered' },
  ];
  store.activeNames = ['prod'];
  store.servedVerdict = { state: 'ambiguous', discovered: [], at: 5 };
  store.lastDiscovery = Object.assign({}, store.lastDiscovery, { verdict: 'ambiguous' });
  await sandbox.refreshConnFromStorage(false);
  out.rowsAmbiguous = els.instList.innerHTML;
  // ambiguous 恢复闭环: 对勾上的致歧标签取消勾选 -> activeNames 摘除成功(轮 2 修 1 钉死)
  await els.instList.listeners.change({ target: { closest: () => ({ checked: false, dataset: { act: 'serve', i: '0' } }) } });
  out.activeAfterAmbiguousOff = JSON.parse(JSON.stringify(store.activeNames));
  store.activeNames = [];
  store.servedVerdict = { state: 'selected', discovered: [EP_P], at: 6 };
  store.lastDiscovery = Object.assign({}, store.lastDiscovery, { verdict: 'selected' });
  await sandbox.refreshConnFromStorage(false);
  out.rowsByWhitelist = els.instList.innerHTML;
  store.servedVerdict = null;
  await sandbox.refreshConnFromStorage(false);
  out.rowsNoVerdict = els.instList.innerHTML;
  // 阶段 5: XSS —— name 是用户可配自由字符串, 名称列必须过 esc
  store.instances = [{ name: '<img src=x onerror=alert(1)>', endpoint: EP_P, token: 'k', source: 'discovered' }];
  store.servedVerdict = { state: 'selected', discovered: [EP_P], at: 3 };
  await sandbox.refreshConnFromStorage(false);
  out.xssRow = els.instList.innerHTML;
  process.stdout.write(JSON.stringify(out));
})().catch((e) => { console.error(e && e.stack || e); process.exit(1); });
"""

_OPTIONS_WIRING_TRACE: dict = {}


def options_wiring_trace() -> dict:
    """跑一次 node 拿选项页 S4b 接线的全部断言点(缓存: 多条用例共用同一次 node 运行)"""
    if _OPTIONS_WIRING_TRACE:
        return _OPTIONS_WIRING_TRACE
    node = _node()
    if not node:
        return {}
    proc = _run_node(
        [
            node, "-e", _NODE_RUN_OPTIONS_WIRING,
            str(OPTIONS_JS),
            str(NORMALIZE_JS),
            str(DISCOVERY_JS),
            str(SITE_CAPS_JS),
            str(SHARED_JS)
        ]
    )
    assert proc.returncode == 0, f"node 跑 options.js 的 S4b 接线场景失败: {proc.stderr.strip()}"
    _OPTIONS_WIRING_TRACE.update(json.loads(proc.stdout))
    return _OPTIONS_WIRING_TRACE


#: 一次跑完: 1. 两份 originGranted(background / options)对同一张真值表必须一致;
#: 2. runTask 三场景 —— 未授权(不发请求, kind=no-permission) / 已授权但 fetch 抛 Failed to fetch
#: (kind=network) / 已授权且成功(ok)。
_NODE_RUN_SITE_PERM = """
const fs = require('fs');
const vm = require('vm');
function grab(src, name) {
  const i = src.indexOf('function ' + name + '(');
  if (i < 0) throw new Error('未找到函数 ' + name);
  let depth = 0, seen = false;
  for (let k = i; k < src.length; k += 1) {
    const ch = src[k];
    if (ch === '{') { depth += 1; seen = true; }
    else if (ch === '}') { depth -= 1; if (seen && depth === 0) return src.slice(i, k + 1); }
  }
  throw new Error('函数体花括号不配平: ' + name);
}
const bg = fs.readFileSync(process.argv[1], 'utf8');
const shared = fs.readFileSync(process.argv[5], 'utf8');
// S4: splitPattern / originGranted 已抽到 shared-core.js, 两页共用同一份 —— 仍保留 bgOut/optOut 输出键
// 以便跨层守阵逐格对照(并另在 Python 侧断言两页确实都载入 shared-core.js 且无本地副本)。
const mk = (src) => new Function(
  grab(src, 'splitPattern') + '\\n' + grab(src, 'originGranted') + '\\nreturn originGranted;'
)();
const bgFn = mk(shared);
const optFn = mk(shared);

// 真值表: [origin, 已授予模式, 期望]
const CASES = [
  ['https://pt.example.com', ['https://pt.example.com/*'], true],
  ['https://pt.example.com', ['http://pt.example.com/*'], false],
  ['https://pt.example.com', ['https://*.example.com/*'], true],
  ['https://example.com', ['https://*.example.com/*'], false],
  ['https://pt.example.com', ['https://*/*'], true],
  ['https://pt.example.com', [], false],
  ['https://pt.example.com', ['<all_urls>'], false],
  ['https://pt.example.com', ['http://127.0.0.1/*'], false],
  ['https://pt.example.com', ['https://pt.example.com'], true],
];

const noop = { addListener() {} };
const PAGE = '<html><body><table><tr><td>1</td></tr></table></body></html>';
const PAGE_URL = 'https://pt.example.com/myhr.php?hrtype=A';
const store = {};
let fetches = 0;
let grantedOrigins = [];
let failFetch = false;
const chrome = {
  alarms: { create: () => {}, onAlarm: noop },
  runtime: { onInstalled: noop, onStartup: noop, onMessage: noop, onSuspend: noop },
  permissions: {
    onAdded: noop, onRemoved: noop,
    getAll: async () => ({ origins: grantedOrigins.slice() }),
  },
  storage: {
    onChanged: noop,
    local: {
      get: (defaults) => {
        const out = {};
        for (const key of Object.keys(defaults || {})) out[key] = (key in store) ? store[key] : defaults[key];
        return Promise.resolve(out);
      },
      set: (obj) => { Object.assign(store, obj); return Promise.resolve(); },
    },
  },
  action: {
    setBadgeText: async () => {}, setBadgeBackgroundColor: async () => {},
    setIcon: async () => {}, setTitle: async () => {}, onClicked: noop,
  },
  scripting: { executeScript: async () => [{ result: PAGE }] },
  windows: {
    create: async () => ({ id: 1, tabs: [{ id: 2 }] }),
    get: async () => ({ id: 1 }), getLastFocused: async () => ({ id: 1 }),
    update: async () => ({}), remove: async () => {},
  },
  tabs: { create: async () => ({ id: 2, windowId: 1 }), get: async () => ({ id: 2, status: 'complete' }), remove: async () => {} },
};
const sandbox = {
  chrome, importScripts: () => {}, console, setTimeout, clearTimeout, Date, Promise, JSON, URL,
  btoa, TextDecoder, TextEncoder,
  fetch: async () => {
    fetches += 1;
    if (failFetch) throw new TypeError('Failed to fetch');
    return {
      ok: true, status: 200, headers: { get: () => 'text/html' },
      text: async () => PAGE, arrayBuffer: async () => new ArrayBuffer(8), json: async () => ({}),
    };
  },
};
vm.createContext(sandbox);
vm.runInContext(fs.readFileSync(process.argv[3], 'utf8'), sandbox);   // discovery.js
vm.runInContext(fs.readFileSync(process.argv[4], 'utf8'), sandbox);   // site-caps.js
vm.runInContext(bg, sandbox);                                        // background.js

async function run(label, origins, fail) {
  grantedOrigins = origins; failFetch = Boolean(fail); fetches = 0;
  const got = await sandbox.runTask({ id: label, kind: 'page', url: PAGE_URL });
  return { label: label, payload: got.payload, fetches: fetches, sitePerms: JSON.parse(JSON.stringify(store.sitePerms || {})) };
}
(async () => {
  const tasks = [];
  tasks.push(await run('no-perm', [], false));                                  // 未授权: 一个字节都不发
  tasks.push(await run('net-fail', ['https://pt.example.com/*'], true));        // 已授权但网络层失败
  tasks.push(await run('ok', ['https://pt.example.com/*'], false));             // 已授权且成功
  process.stdout.write(JSON.stringify({
    cases: CASES,
    bgOut: CASES.map((c) => bgFn(c[0], c[1])),
    optOut: CASES.map((c) => optFn(c[0], c[1])),
    tasks: tasks,
    sitePerms: store.sitePerms || {},
  }));
})();
"""

_SITE_PERM_TRACE: dict = {}


def site_perm_trace() -> dict:
    """跑一次 node 拿真值表 + runTask 三场景(缓存: 两个用例共用同一次 node 运行)"""
    if _SITE_PERM_TRACE:
        return _SITE_PERM_TRACE
    node = _node()
    if not node:
        return {}
    proc = _run_node(
        [
            node, "-e", _NODE_RUN_SITE_PERM,
            background_bundle(),
            str(OPTIONS_JS),
            str(DISCOVERY_JS),
            str(SITE_CAPS_JS),
            str(SHARED_JS)
        ]
    )
    assert proc.returncode == 0, f"node 跑站点权限场景失败: {proc.stderr.strip()}"
    _SITE_PERM_TRACE.update(json.loads(proc.stdout))
    return _SITE_PERM_TRACE
