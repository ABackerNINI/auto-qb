"""test_traffic_store_contract 测试计划: qb_traffic_store.js store API 契约(node 真跑)

快照缝 S1 的数据层 API(create / commit / subscribe / getSnapshot/reconcileGet)此前只有纯函数
行为电池, 本文件补真跑契约: 冻结快照(顶/数组/逐点/逐变化事件/嵌套对象)与入参零共享、seq
严格递增、订阅派发拿到同一快照且异常隔离、replacePoints/replaceTail 与 changes 累积逐位;
S2c-GET 迁入的 reconcileGet 另钉 k=1 裁尾/尾归并/余量线保留与 k>1 折叠种子逐位。

## 测试计划(每个测试函数一条)
- test_store_contract_node_battery: node 真跑 store API 契约电池 —— create 深冻结/入参隔离、
  commit seq+1 新快照与逐点冻结、订阅同快照与抛错订阅者不中断派发、replace/changes 逐位
  累积、reconcileGet 落袋变换经 commit 后的 k=1/k>1 逐位结果。
"""
import json
import os
import shutil
import subprocess

from webui_helpers import STATIC_ROOT

_NODE_STDIN = "eval(require('fs').readFileSync(0,'utf8'))"

# 契约电池: 直接 eval 真 store.js(无桩无跳过), 全部断言在 node 内逐条留名。
_NODE_STORE_CONTRACT_PROBE = r"""
const fs = require("fs");
eval(fs.readFileSync(process.argv[1], "utf8"));
const checks = [];
const ok = (name, cond) => checks.push([name, !!cond]);
const frozen = (o) => Object.isFrozen(o);
const shape = (pts) => pts.map((p) => [p.t, p.dl, p.up]);

// A. create 初始快照: 顶/数组/逐点/逐事件深冻结 + 与入参零共享
const inPoints = [{ t: 10, dl: 1, up: 2 }, { t: 20, dl: 3, up: 4 }];
const inTail = [{ t: 20, dl: 3, up: 4 }];
const inChanges = [{ kind: "init", meta: { tag: "a" } }];
const st = QBTrafficStore.create({ points: inPoints, tail: inTail, changes: inChanges, seq: 7 });
const s0 = st.getSnapshot();
ok("create seq=7", s0.seq === 7);
ok("create 顶/数组冻结", frozen(s0) && frozen(s0.points) && frozen(s0.tail) && frozen(s0.changes));
ok("create 逐点/逐事件冻结",
  s0.points.every(frozen) && s0.tail.every(frozen) && s0.changes.every(frozen));
ok("create 事件嵌套冻结", frozen(s0.changes[0].meta));
ok("create 子对象零共享",
  s0.points[0] !== inPoints[0] && s0.tail[0] !== inTail[0]
  && s0.changes[0] !== inChanges[0] && s0.changes[0].meta !== inChanges[0].meta);
inPoints[0].dl = 999;
inChanges[0].meta.tag = "mutated";
ok("create 后改入参不污染快照", s0.points[0].dl === 1 && s0.changes[0].meta.tag === "a");
s0.points[0].dl = 555;
ok("冻结点写入无效", s0.points[0].dl === 1 && frozen(s0.points[0]));

// B. subscribe + commit: seq+1 / 新快照 / 同一快照派发 / 抛错订阅者异常隔离
const seen = [];
const errors = [];
const origErr = console.error;
console.error = (...args) => errors.push(args);
let boomCalled = false;
st.subscribe((s) => seen.push(["a", s]));
st.subscribe((s) => { boomCalled = true; throw new Error("boom"); });
st.subscribe((s) => seen.push(["c", s]));
const s1 = st.commit({ points: [{ t: 30, dl: 5, up: 6 }], changes: [{ kind: "add", at: 30 }] });
console.error = origErr;
ok("commit seq+1 / 新快照 / getSnapshot 同步",
  s1.seq === 8 && s1 !== s0 && st.getSnapshot() === s1);
ok("commit points/tail/changes 冻结",
  frozen(s1.points) && frozen(s1.tail) && frozen(s1.changes));
ok("commit 逐点/逐事件冻结",
  s1.points.every(frozen) && s1.tail.every(frozen) && s1.changes.every(frozen));
ok("commit 旧快照不变", s0.seq === 7 && s0.points.length === 2 && s0.changes.length === 1
  && JSON.stringify(shape(s0.points)) === "[[10,1,2],[20,3,4]]");
ok("commit 追加点逐位", JSON.stringify(shape(s1.points)) === "[[10,1,2],[20,3,4],[30,5,6]]"
  && JSON.stringify(shape(s1.tail)) === "[[20,3,4],[30,5,6]]");
ok("订阅者收到同一快照且抛错不中断派发", seen.length === 2 && boomCalled
  && seen[0][0] === "a" && seen[0][1] === s1 && seen[1][0] === "c" && seen[1][1] === s1);
ok("订阅抛错统一上报且 commit 不抛", errors.length === 1
  && errors[0][0] === "[QBTrafficStore] subscriber error(s)"
  && errors[0][1][0].message === "boom");

// C. replacePoints/replaceTail 与 changes 累积逐位
const rp = [{ t: 100, dl: 7, up: 8 }];
const rt = [{ t: 100, dl: 7, up: 8 }];
const rc = { kind: "replace", nested: { x: [1, 2] } };
const s2 = st.commit({ replacePoints: rp, replaceTail: rt, changes: [rc] });
ok("replace seq+1 / 新快照", s2.seq === 9 && s2 !== s1 && st.getSnapshot() === s2);
ok("replacePoints 整列替换逐位", JSON.stringify(shape(s2.points)) === "[[100,7,8]]");
ok("replaceTail 整列替换逐位", JSON.stringify(shape(s2.tail)) === "[[100,7,8]]");
ok("changes 累积逐位", s2.changes.length === 3
  && s2.changes[0].kind === "init" && s2.changes[0].meta.tag === "a"
  && s2.changes[1].kind === "add" && s2.changes[1].at === 30
  && s2.changes[2].kind === "replace"
  && s2.changes[2].nested.x[0] === 1 && s2.changes[2].nested.x[1] === 2);
ok("replace 入参零共享 + 深冻结", s2.points[0] !== rp[0] && s2.tail[0] !== rt[0]
  && s2.changes[2] !== rc && s2.changes[2].nested !== rc.nested
  && frozen(s2.points[0]) && frozen(s2.tail[0])
  && frozen(s2.changes[2].nested) && frozen(s2.changes[2].nested.x));
rp[0].dl = 999;
rc.nested.x[0] = 999;
ok("改 replace 入参不污染快照", s2.points[0].dl === 7 && s2.changes[2].nested.x[0] === 1);
const s3 = st.commit({});
ok("空 commit 仍 seq+1 且冻结", s3.seq === 10 && s3 !== s2 && frozen(s3)
  && frozen(s3.points) && frozen(s3.tail) && frozen(s3.changes)
  && JSON.stringify(shape(s3.points)) === "[[100,7,8]]");

// D. reconcileGet(S2c-GET 迁入面): k=1 裁尾/尾归并/余量线保留 + k>1 折叠种子, 经 commit 落袋
const rg1 = QBTrafficStore.create();
const get1 = { points: [{ t: 100, dl: 1, up: 2 }, { t: 110, dl: 3, up: 4 }] };
const old1 = [{ t: 70, dl: 9, up: 9 }, { t: 80, dl: 8, up: 8 }, { t: 60, dl: 6, up: 6 }];
const r1 = rg1.reconcileGet(old1, get1, { schema: 2, stride: 1, span_s: 30, interval_s: 10 },
  { tail: [{ t: 105, dl: 5, up: 6 }, { t: 110, dl: 99, up: 99 }, { t: 120, dl: 7, up: 8 }], cap: 10 });
ok("reconcileGet k=1: 裁尾只留 t>cut, 尾点按 ts 回并, 余量线 70 含界保留/60 弃",
  JSON.stringify(shape(r1.points)) === "[[70,9,9],[80,8,8],[100,1,2],[110,3,4],[120,7,8]]"
  && JSON.stringify(shape(r1.tail)) === "[[120,7,8]]" && r1.cut === 110 && r1.base === null);
const c1 = rg1.commit({ replacePoints: r1.points, replaceTail: r1.tail });
ok("reconcileGet k=1 经 commit 落袋逐位/冻结", c1.seq === 1 && frozen(c1.points[0])
  && JSON.stringify(shape(c1.points)) === "[[70,9,9],[80,8,8],[100,1,2],[110,3,4],[120,7,8]]");
const rg2 = QBTrafficStore.create();
const get2 = { points: [{ t: 996, dl: 100, up: 40 }, { t: 1000, dl: 110, up: 45 }, { t: 1004, dl: 150, up: 50 }] };
const r2 = rg2.reconcileGet(null, get2, { schema: 2, stride: 3, sample_interval_s: 2, interval_s: 6 },
  { tail: [{ t: 1006, dl: 130, up: 30 }, { t: 1008, dl: 140, up: 35 }], cap: 10 });
ok("reconcileGet k>1: 折叠种子 + 银行家舍入逐位(143/43), base 为 GET 原列",
  r2.base === get2.points && JSON.stringify(shape(r2.points))
    === "[[996,100,40],[1000,110,45],[1006,143,43],[1008,140,35]]"
  && JSON.stringify(shape(r2.tail)) === "[[1006,130,30],[1008,140,35]]");
const c2 = rg2.commit({ replacePoints: r2.points, replaceTail: r2.tail });
ok("reconcileGet k>1 经 commit 落袋逐位/冻结", c2.seq === 1 && frozen(c2.points)
  && JSON.stringify(shape(c2.points)) === "[[996,100,40],[1000,110,45],[1006,143,43],[1008,140,35]]");
console.log(JSON.stringify({ ok: checks.filter((c) => c[1]).length, total: checks.length,
  failed: checks.filter((c) => !c[1]).map((c) => c[0]) }));
"""


def test_store_contract_node_battery():
    """node 真跑 store API 契约(create/commit/subscribe/getSnapshot), 无 node 静默跳过口径。"""
    node = shutil.which("node")
    assert node, "node 不可用: store API 契约电池无静默跳过口径"
    store_path = os.path.join(STATIC_ROOT, "shared", "qb_traffic_store.js")
    proc = subprocess.run(
        [node, "-e", _NODE_STDIN, store_path],
        input=_NODE_STORE_CONTRACT_PROBE,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    assert proc.returncode == 0, f"store 契约 node 电池跑挂: {proc.stderr.strip()}"
    report = json.loads(proc.stdout.strip().splitlines()[-1])
    assert report["failed"] == [], \
        f"store 契约电池 {report['ok']}/{report['total']} 过, 失败: {report['failed']}"
