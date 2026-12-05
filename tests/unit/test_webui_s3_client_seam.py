"""test_webui_s3_client_seam 测试计划: S3 前端合并缝(plan 26-12-05-0050 §04 S3)

## 测试计划(每个测试函数一条)
- test_s3_overlay_and_member_remat_node: 稀疏补丁注入 node 电池 —— 真跑 polling.js 合并入口, 钉
  整行输出逐项等价(未脏行引用不变/脏行新实例)、稀疏成员补丁不带组行补丁时 members 按当拍
  成员行重物化、组行自身稀疏 upsert 也重物化、成员移除触发反查; 另含 delta/removed 全空
  原引用恒等、一 hash 多组各自重物化、新组载荷不被就地物化、S4a 前 count 不重算边界留痕
- test_s3_truth_snapshot_payload_keys_node: 真值快照只认载荷行实际带来的键 node 电池 ——
  补丁键出现即收敛且 op.prev 保鲜; 补丁键未出现不误判收敛、不立空快照(回滚不打到 {})
- test_s4b_singles_hash_ref_materialize_node: S4b/D10 singles hash 引用物化 node 电池 ——
  全量 hash 数组从 torrents 物化独立拷贝; 未归组种子补丁到达后 singles 重物化且
  memberByHash 取到新值; delta.singles 新增/removed.singles 剔除; 真值快照按 hash 回查
  同拍 torrents, 不把物化拷贝当服务端真值
"""
import json
import os
import shutil
import subprocess

from webui_helpers import STATIC_ROOT, bundle_file

_NODE_S3_PROBE = r"""
const fs = require("fs");
global.window = {};
eval(fs.readFileSync(process.argv[1], "utf8"));   // polling.js(合并入口 + 物化助手)
eval(fs.readFileSync(process.argv[2], "utf8"));   // commands.js 域聚合(commands + optimistic + send)
const P = window.AQB_POLL.methods;
const C = window.AQB_COMMANDS.methods;
const checks = [];
const ok = (name, cond) => checks.push([name, !!cond]);
const J = (x) => JSON.stringify(x);
const mk = () => Object.assign({}, P, C, {
  torrents: [], singles: [], groups: [],
  shows: { list: [], unrecognized: [] },
  pendingOps: {}, truthSnapshot: null,
});
const seed = () => {
  const vm = mk();
  vm.torrents = [
    { hash: "H1", name: "旧1", upspeed: 5, uploaded: 100, kind: "downloading" },
    { hash: "H2", name: "旧2", upspeed: 6, uploaded: 200, kind: "seeding" },
    { hash: "H3", name: "旧3", upspeed: 7, uploaded: 300, kind: "seeding" },
  ];
  vm.singles = [];
  vm.groups = [
    { key: "g1", count: 2, members: ["H1", "H2"] },
    { key: "g2", count: 1, members: ["H3"] },
    { key: "g3", count: 2, members: ["H1", "H3"] },  // 一 hash 多组边界(H1 同属 g1/g3)
  ];
  vm._materializeGroupRows(vm.groups, vm._memberIndexBuild(vm.torrents, vm.singles));
  return vm;
};

(async () => {
  // 1. 今天的整行输出: 逐项等价于替换 —— 未脏行引用不变, 脏行新实例
  const vm1 = seed();
  const oldH1 = vm1.torrents[0], oldH2 = vm1.torrents[1], oldH3 = vm1.torrents[2];
  const oldG1 = vm1.groups[0], oldG2 = vm1.groups[1];
  const oldG2Members = oldG2.members;
  const upT = { ...oldH1, name: "整行1" };
  const upG = { ...oldG1, members: ["H1", "H2"], name: "组1" };
  const arrT = vm1.torrents, arrG = vm1.groups;
  vm1.applyStateRows({ rid: 1, full: false, delta: { torrents: [upT], groups: [upG] }, removed: {} });
  ok("整行等价: 数组新实例", vm1.torrents !== arrT && vm1.groups !== arrG);
  ok("整行等价: 未脏行引用不变", vm1.torrents.includes(oldH2) && vm1.torrents.includes(oldH3)
    && vm1.groups.includes(oldG2) && oldG2.members === oldG2Members);
  const dirtyH1 = vm1.torrents.find((x) => x.hash === "H1");
  const g1 = vm1.groups.find((x) => x.key === "g1");
  ok("整行等价: 脏行新实例且内容等于载荷行", dirtyH1 !== oldH1 && J(dirtyH1) === J(upT));
  ok("整行等价: 脏组行新实例且 members 仍为独立拷贝", g1 !== oldG1 && g1.name === "组1"
    && g1.members[0] !== dirtyH1 && g1.members[0].name === "整行1");

  // 2. 稀疏成员补丁、不带组行补丁: 组行按 hash 反查重物化(不变量 12)
  const vm2 = seed();
  const oldG1b = vm2.groups[0], oldG2b = vm2.groups[1], oldG3b = vm2.groups[2];
  const up = { hash: "H1", name: "新1" };
  const payload2 = { rid: 2, full: false, delta: { torrents: [up] }, removed: {} };
  vm2.applyStateRows(payload2);
  const h1b = vm2.torrents.find((x) => x.hash === "H1");
  const h2b = vm2.torrents.find((x) => x.hash === "H2");
  const g1b = vm2.groups.find((x) => x.key === "g1");
  const g3b = vm2.groups.find((x) => x.key === "g3");
  ok("稀疏补丁: 未带来的键继承旧行", h1b.upspeed === 5 && h1b.uploaded === 100 && h1b.name === "新1");
  ok("稀疏补丁: 载荷行未被就地改写(真值快照读原始键)", Object.keys(up).join(",") === "hash,name");
  ok("成员补丁无组补丁: 组行重物化(新实例)", g1b !== oldG1b);
  ok("成员补丁无组补丁: members 与当拍成员行逐字段一致",
    J(g1b.members[0]) === J(h1b) && J(g1b.members[1]) === J(h2b));
  ok("成员补丁无组补丁: 组员是独立浅拷贝(乐观链 prev 不变式)", g1b.members[0] !== h1b && g1b.members[1] !== h2b);
  ok("一 hash 多组: 两组各自命中同一成员补丁且 members 互不复用的浅拷贝",
    g3b && g3b !== oldG3b && J(g3b.members[0]) === J(h1b) && g3b.members[0] !== h1b
    && J(g1b.members[0]) === J(h1b) && g3b.members[0] !== g1b.members[0]);
  ok("成员补丁无组补丁: 未涉及组行引用不变", vm2.groups.includes(oldG2b));
  ok("成员补丁无组补丁: payload 未挂 groups(派生拷贝不进快照)", payload2.groups === undefined);

  // 3. 成员移除(无组行补丁): 反查命中后重取, 缺项保留 hash 串不产 undefined
  const vm3 = seed();
  const oldG1c = vm3.groups[0];
  const oldCount = oldG1c.count;
  vm3.applyStateRows({ rid: 3, full: false, delta: {}, removed: { torrents: ["H2"] } });
  const g1c = vm3.groups.find((x) => x.key === "g1");
  ok("成员移除: 组行重物化(新实例)", g1c !== oldG1c);
  ok("成员移除: 剩余成员仍是当拍拷贝, 缺项保留 hash 串",
    g1c.members[0].name === "旧1" && g1c.members[1] === "H2" && g1c.members.length === 2);
  // S4a 前已知边界: 成员移除只重物化 members(缺项保留 hash 串), count 不重算, 必须留旧值
  ok("成员移除: S4a 前边界 count 保持旧值(不重算)", g1c.count === oldCount);

  // 4. 组行自身稀疏 upsert(不带 members): 旧字段继承, members 仍按当拍成员行重物化
  const vm4 = seed();
  const oldG1d = vm4.groups[0];
  vm4.applyStateRows({ rid: 4, full: false, delta: { groups: [{ key: "g1", name: "仅改名" }] }, removed: {} });
  const g1d = vm4.groups.find((x) => x.key === "g1");
  ok("组行稀疏补丁: 旧字段继承(含 members 形状)", g1d !== oldG1d && g1d.count === 2
    && g1d.members.length === 2 && g1d.name === "仅改名");
  ok("组行稀疏补丁: members 重物化为当拍成员行拷贝",
    typeof g1d.members[0] === "object" && g1d.members[0].name === "旧1");

  // 5. delta/removed 全空: 原引用恒等分支(桶键缺失 + 桶键存在但空数组两拍)
  const vm5 = seed();
  const arrT5 = vm5.torrents, arrG5 = vm5.groups;
  const ms5 = vm5.groups.map((g) => g.members);
  vm5.applyStateRows({ rid: 5, full: false, delta: {}, removed: {} });
  ok("全空拍(桶键缺失): torrents/groups 数组与 members 数组均原引用不变",
    vm5.torrents === arrT5 && vm5.groups === arrG5 && vm5.groups.every((g, i) => g.members === ms5[i]));
  vm5.applyStateRows({ rid: 6, full: false,
    delta: { torrents: [], groups: [] }, removed: { torrents: [], groups: [] } });
  ok("全空拍(桶键存在但空): applyRows 早退 + 空桶不换数组(引用恒等)",
    vm5.torrents === arrT5 && vm5.groups === arrG5 && vm5.groups.every((g, i) => g.members === ms5[i]));

  // 6. 新组进入增量: 载荷行 members 仍是服务端 hash 串, 视图内才是独立浅拷贝(真值快照守阵)
  const vm6 = seed();
  const payload6 = { rid: 7, full: false,
    delta: { groups: [{ key: "gNew", count: 2, members: ["H1", "H2"] }] }, removed: {} };
  vm6.applyStateRows(payload6);
  const gNew = vm6.groups.find((x) => x.key === "gNew");
  const h1New = vm6.torrents.find((x) => x.hash === "H1");
  ok("新组: payload.groups 行 members 保持服务端 hash 串(不进真值快照的本地派生值)",
    J(payload6.delta.groups[0].members) === J(["H1", "H2"]));
  ok("新组: 视图行是载荷浅拷贝且 members 为当拍成员行独立浅拷贝",
    gNew && gNew !== payload6.delta.groups[0] && J(gNew.members[0]) === J(h1New)
    && gNew.members[0] !== h1New);

  console.log(JSON.stringify({ ok: checks.filter((c) => c[1]).length, total: checks.length,
    failed: checks.filter((c) => !c[1]).map((c) => c[0]) }));
})().catch((e) => { console.error(e && e.stack || e); process.exit(1); });
"""

_NODE_TRUTH_PROBE = r"""
const fs = require("fs");
global.window = {};
eval(fs.readFileSync(process.argv[1], "utf8"));   // polling.js
eval(fs.readFileSync(process.argv[2], "utf8"));   // commands.js 域聚合
const P = window.AQB_POLL.methods;
const C = window.AQB_COMMANDS.methods;
const checks = [];
const ok = (name, cond) => checks.push([name, !!cond]);
const mk = (row) => Object.assign({}, P, C, {
  torrents: [row], singles: [], groups: [], pendingOps: {}, truthSnapshot: null,
});

(async () => {
  // 1. 稀疏补丁带来补丁键: 快照只认这些键, 收敛且 op.prev 保鲜为载荷真值
  const vm1 = mk({ hash: "H1", name: "旧", upspeed: 1, kind: "downloading" });
  C.applyOptimisticPatch.call(vm1, ["H1"], "rename", { name: "目标" });
  const p1 = { rid: 1, full: false, delta: { torrents: [{ hash: "H1", name: "目标" }] }, removed: {} };
  vm1.applyStateRows(p1);
  vm1._snapshotTruth(p1);
  ok("补丁键出现: 真值快照收敛", vm1._optimisticSettled("H1", vm1.pendingOps.H1) === true);
  ok("补丁键出现: op.prev 保鲜为载荷真值", vm1.pendingOps.H1.prev.name === "目标");
  ok("补丁键出现: 未带来的键不进快照", vm1.truthSnapshot.get("H1").upspeed === undefined);

  // 2. 稀疏补丁未带来补丁键: 不误判收敛, 不立空快照(回滚不能打 {})
  const vm2 = mk({ hash: "H1", name: "旧", upspeed: 1, kind: "downloading" });
  C.applyOptimisticPatch.call(vm2, ["H1"], "rename", { name: "目标2" });
  const p2 = { rid: 2, full: false, delta: { torrents: [{ hash: "H1", upspeed: 9 }] }, removed: {} };
  vm2.applyStateRows(p2);
  vm2._snapshotTruth(p2);
  ok("补丁键未出现: 不误判收敛", vm2._optimisticSettled("H1", vm2.pendingOps.H1) === false);
  ok("补丁键未出现: 不立空快照(回滚不打到 {})", !vm2.truthSnapshot.has("H1"));
  ok("补丁键未出现: op.prev 不被旧行覆盖", vm2.pendingOps.H1.prev.name === "旧");

  console.log(JSON.stringify({ ok: checks.filter((c) => c[1]).length, total: checks.length,
    failed: checks.filter((c) => !c[1]).map((c) => c[0]) }));
})().catch((e) => { console.error(e && e.stack || e); process.exit(1); });
"""

_NODE_S4B_SINGLES_PROBE = r"""
const fs = require("fs");
global.window = {};
eval(fs.readFileSync(process.argv[1], "utf8"));   // polling.js(applyStateRows + 物化助手)
eval(fs.readFileSync(process.argv[2], "utf8"));   // commands.js 域聚合(真值快照)
eval(fs.readFileSync(process.argv[3], "utf8"));   // decorate.js(memberByHash 消费位)
const P = window.AQB_POLL.methods;
const C = window.AQB_COMMANDS.methods;
const D = window.AQB_DECORATE.methods;
const checks = [];
const ok = (name, cond) => checks.push([name, !!cond]);
const J = (x) => JSON.stringify(x);
const row = (h, name) => ({
  hash: h, name: name, kind: "seeding", upspeed: 5, uploaded: 100,
  category: "cat", tags: ["t"], save_path: "R:/Seeds/" + h, added_on: 10,
});
const DC = window.AQB_DECORATE.computed;
const vm = Object.assign({}, P, C, D, {
  torrents: [], singles: [], groups: [],
  shows: { list: [], unrecognized: [] },
  pendingOps: {}, truthSnapshot: null,
});
Object.defineProperty(vm, "memberByHash", {
  get() { return DC.memberByHash.call(vm); }, configurable: true,
});

(async () => {
  // 1. 全量拍: singles 是 hash 数组, 明细从 torrents 物化为独立拷贝
  const full = { rid: 1, full: true, singles: ["H2"], torrents: [row("H1", "甲"), row("H2", "乙")] };
  vm.applyStateRows(full);
  ok("全量: 载荷 singles 保持 hash 数组", J(full.singles) === J(["H2"]));
  ok("全量: singles 物化为行对象且独立于 torrents 行",
    vm.singles.length === 1 && vm.singles[0].hash === "H2" && vm.singles[0].name === "乙"
    && vm.singles[0] !== vm.torrents[1]);
  ok("全量: memberByHash 取到物化明细", vm.memberByHash.get("H2").name === "乙");

  // 2. 未归组种子补丁只走 torrents 桶: singles 同步重物化, memberByHash 取到新值
  const oldSingle = vm.singles[0];
  const delta = { rid: 2, full: false,
    delta: { torrents: [{ hash: "H2", name: "乙新" }] }, removed: {} };
  vm.applyStateRows(delta);
  ok("补丁: singles 行重物化(新实例)", vm.singles[0] !== oldSingle && vm.singles[0].name === "乙新");
  ok("补丁: memberByHash 取到新值", vm.memberByHash.get("H2").name === "乙新");
  ok("补丁: singles 仍是 torrents 的独立拷贝", vm.singles[0] !== vm.torrents[1]);

  // 3. 真值快照: state.singles 是 hash 引用, 按 hash 回查同拍 torrents 原始载荷
  C.applyOptimisticPatch.call(vm, ["H2"], "rename", { name: "乙目标" });
  const truth = { rid: 3, full: false,
    delta: { torrents: [{ hash: "H2", name: "乙真值" }], singles: ["H2"] }, removed: {} };
  vm.applyStateRows(truth);
  vm._snapshotTruth(truth);
  ok("真值快照: hash 引用从同拍 torrents 取真值", vm.truthSnapshot.has("H2")
    && vm.truthSnapshot.get("H2").name === "乙真值");

  // 4. delta.singles 新增 + removed.singles 剔除
  const churn = { rid: 4, full: false,
    delta: { torrents: [row("H3", "丙")], singles: ["H3"] },
    removed: { singles: ["H2"] } };
  vm.applyStateRows(churn);
  ok("新增: delta.singles 的 hash 从 torrents 物化",
    vm.singles.some((r) => r.hash === "H3" && r.name === "丙"));
  ok("剔除: removed.singles 移出行对象", !vm.singles.some((r) => r.hash === "H2"));
  ok("新增后 memberByHash 取到新行", vm.memberByHash.get("H3").name === "丙");

  console.log(JSON.stringify({ ok: checks.filter((c) => c[1]).length, total: checks.length,
    failed: checks.filter((c) => !c[1]).map((c) => c[0]) }));
})().catch((e) => { console.error(e && e.stack || e); process.exit(1); });
"""


def _run_probe(probe, extra_files=()):
    node = shutil.which("node")
    assert node, "node is required for the S3 client-seam battery (machine guard)"
    proc = subprocess.run(
        [
            node, "-e", probe,
            os.path.join(STATIC_ROOT, "shared", "polling.js"),
            bundle_file("commands.js"), *[os.path.join(STATIC_ROOT, "shared", name) for name in extra_files]
        ],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=60,
    )
    assert proc.returncode == 0, "S3 node probe crashed: {}".format((proc.stderr or "").strip()[:800])
    return json.loads(proc.stdout.strip().splitlines()[-1])


def _assert_report(report):
    assert report["failed"] == [], "S3 node battery {}/{} failed: {}".format(
        report["ok"], report["total"], report["failed"]
    )


def test_s3_overlay_and_member_remat_node():
    """稀疏补丁注入 node 电池: 叠加语义 + 成员补丁反查重物化 + 引用纪律。"""
    _assert_report(_run_probe(_NODE_S3_PROBE))


def test_s3_truth_snapshot_payload_keys_node():
    """真值快照 node 电池: 只认载荷行实际带来的键。"""
    _assert_report(_run_probe(_NODE_TRUTH_PROBE))


def test_s4b_singles_hash_ref_materialize_node():
    """S4b node 电池: hash 引用物化 + 补丁重物化 + memberByHash 新值 + 真值快照。"""
    _assert_report(_run_probe(_NODE_S4B_SINGLES_PROBE, ("decorate.js", )))
