"""State 分片存储期二「外部写点统一走显式 API」守阵(plan 26-12-20-2343 api-migration)。

守什么: 期一故意让 StateService.save/load 走旧单文件, 写点散在多个模块就地改 `ctx.state.data`
活字典 —— 内容指纹兜底能捕获, 但每轮 save 全量序列化、且"谁在写 state"不可审计。期二把门面
委托 ShardedStateStore 并提供 get/set/setdefault/pop/mutate/pop_from/mark_dirty 显式 API,
所有外部写点必须改走它; 本守阵做**反复活机检**: 任一外部模块重新出现绕过 API 的裸写
(`.data.setdefault/pop/clear/update`、`mgr.state.setdefault`、`get(...).pop` 等), 当场红 ——
防止"迁完又长出来"。

判据(纯静态 AST + 文本, 零运行期依赖, 不构造 QbManager):
- 扫描 src/auto_qb 下**除外** core/state.py 与 core/state_store.py(唯一允许持有/落盘可写真相处)
  的全部 .py: 禁止 mutating 方法挂在裸可写 state 载荷链上 —— 三类: `.state.data` 载荷链
  (ctx.state.data), 裸 QbManager.state 载荷链(mgr.state / manager.state / ctx.manager.state,
  其 property 直接返回 ctx.state.data), 以及 get(...) 派生链(ctx.state.get("k",{}).pop(...));
- `ctx.state.setdefault(...)` / `ctx.manager.ctx.state.setdefault(...)` 等停在门面(ctx.state)的链
  是门面显式 API, 不在禁止之列 —— 判据落在 `state` 前一段: `ctx` = 门面(合法),
  `mgr`/`manager` = QbManager 裸载荷(违规); 只读消费(`.state.data.get(...)` /
  `getattr(st, "data", None)` 后仅 `.get`)也不命中(不绕过脏跟踪);
- facade 显式 API 面必须齐备(StateService 与 ShardedStateStore 同形);
- ops_mod.state property 必须返回门面(不是裸 `ctx.state.data`);
- bind_field_snapshots / bind_transitional_missing_skips 必须用带脏标记的共享对象包装。

## 测试计划(每个测试函数一条)

- test_no_raw_state_data_mutation_outside_facade: 外部模块禁止裸可写 state 载荷链上的就地写(.state.data / 裸 QbManager.state / get(...).pop 派生链, setdefault/pop/clear/update/下标赋值/下标删除 del)
- test_guard_detects_bare_manager_state_and_call_receiver: 自证守阵确实判违规 —— mgr.state.setdefault / manager.state[k]=v / ctx.manager.state.setdefault / ctx.state.get("k",{}).pop / del mgr.state[k] / del ctx.state.data[k]; 门面 ctx.state / ctx.manager.ctx.state / del ctx.state[k] 不误判
- test_explicit_api_surface_complete: StateService 与 ShardedStateStore 显式读写 API 面齐备(get/set/setdefault/pop/mutate/pop_from/mark_dirty)
- test_ops_state_property_returns_facade: ops 模块的 state property 返回门面而非裸 data dict
- test_bind_objects_use_dirty_wrappers: 字段基线/过渡态计数绑定用带脏标记包装, 就地写经门面标脏
"""
import ast
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "src" / "auto_qb"

# 唯一允许持有/落盘可写真相的两个文件(facade 自身 + 存储引擎); 其余模块一律走显式 API。
_FACADE_FILES = {"core/state.py", "core/state_store.py"}

# 禁止的裸写方法: 挂在 `.data` 或 `mgr.state` / `manager.state` 链上的 mutator。
# 只读 `.get` 不在列(不绕过脏跟踪, 生产只读谓词与 Web 只读视图合法消费)。
_BANNED_MUTATORS = {"setdefault", "pop", "clear", "update", "popitem", "add", "discard"}


def _all_src_files():
    return sorted(SRC.rglob("*.py"))


def _relative(path: Path) -> str:
    return path.relative_to(SRC).as_posix()


def _chain_roots(node: ast.AST) -> list[str]:
    """把属性链展平成文本(如 ctx.state.data / self._ctx.state.data); 用于识别写目标的根。"""
    parts = []
    cur = node
    while isinstance(cur, ast.Attribute):
        parts.append(cur.attr)
        cur = cur.value
    if isinstance(cur, ast.Name):
        parts.append(cur.id)
    return list(reversed(parts))


def _is_state_facade_chain(chain: list[str]) -> bool:
    """链尾为门面 ctx.state(前一段是 ctx): ctx.state / ctx.manager.ctx.state / self._ctx.state。"""
    return len(chain) >= 2 and chain[-1] == "state" and chain[-2] == "ctx"


def _is_bare_manager_state_chain(chain: list[str]) -> bool:
    """链尾为裸 QbManager.state 载荷(前一段是 mgr/manager): mgr.state / manager.state /
    ctx.manager.state —— QbManager.state property 直接返回 ctx.state.data, 写它绕过门面标脏。"""
    return len(chain) >= 2 and chain[-1] == "state" and chain[-2] in ("mgr", "manager")


def _is_state_data_chain(node: ast.AST) -> bool:
    """写目标是否命中裸可写 state 载荷(绕过门面显式 API 的写口)。

    三类信号:
    1. `.state.data` 载荷链(ctx.state.data / mgr.state.data), 链尾 data 且前面有 state;
    2. 裸 QbManager.state 载荷链(mgr.state / manager.state / ctx.manager.state), 链尾 state
       且前一段是 mgr/manager —— 关键区别: 门面 ctx.state 前一段是 ctx, 不在禁止之列;
    3. get(...) 派生链(如 ctx.state.get("k",{}).pop(...)) —— receiver 是 Call, 其 func 为
       挂在 state 链上的 .get, 返回的是活字典, 再挂 mutator 即绕开门面标脏。
    裸局部 data 变量、门面显式 API(ctx.state.setdefault / ctx.manager.ctx.state.setdefault)
    以及只读消费(.get)都不命中。
    """
    chain = _chain_roots(node)
    # 1) 裸载荷 .state.data
    if len(chain) >= 2 and chain[-1] == "data" and "state" in chain[:-1]:
        return True
    # 2) 裸 QbManager.state 载荷链
    if _is_bare_manager_state_chain(chain):
        return True
    # 3) receiver 为 get(...) 的派生链
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "get":
        inner = _chain_roots(node.func.value)
        if (len(inner) >= 2 and inner[-1] == "data" and "state" in inner[:-1]) or \
                _is_bare_manager_state_chain(inner) or _is_state_facade_chain(inner):
            return True
    return False


def _scan_tree_for_raw_writes(tree: ast.AST, rel: str) -> list[str]:
    """扫描一棵 AST, 返回裸写 state 载荷的违规描述(全量守阵与自证用例共用)。"""
    violations = []
    for node in ast.walk(tree):
        # 1) mutator 方法调用: ctx.state.data.setdefault(...) / mgr.state.pop(...) / ctx.state.get("k",{}).pop(...)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
            if node.func.attr in _BANNED_MUTATORS and _is_state_data_chain(node.func.value):
                violations.append(
                    f"{rel}:{node.lineno} 裸写 .{node.func.attr} on {'.'.join(_chain_roots(node.func.value))}"
                )
        # 2) 下标赋值: ctx.state.data[k] = v / mgr.state[k] = v
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Subscript) and _is_state_data_chain(target.value):
                    violations.append(f"{rel}:{node.lineno} 裸下标赋值 {'.'.join(_chain_roots(target.value))}[k]=")
        # 3) 下标删除: del ctx.state.data[k] / del mgr.state[k] —— 同样绕过门面标脏
        if isinstance(node, ast.Delete):
            for target in node.targets:
                if isinstance(target, ast.Subscript) and _is_state_data_chain(target.value):
                    violations.append(f"{rel}:{node.lineno} 裸下标删除 {'.'.join(_chain_roots(target.value))}[k] del")
    return violations


def test_no_raw_state_data_mutation_outside_facade():
    """外部模块禁止裸可写 state 载荷链上的就地写(setdefault/pop/clear/update/下标赋值)。"""
    violations = []
    for path in _all_src_files():
        rel = _relative(path)
        if rel in _FACADE_FILES:
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        violations.extend(_scan_tree_for_raw_writes(tree, rel))
    assert not violations, "外部写点绕过显式 API(应走 ctx.state.* 显式 API):\n" + "\n".join(violations)


def test_guard_detects_bare_manager_state_and_call_receiver():
    """自证: 裸 QbManager.state 载荷链与 get(...) 派生链确实判违规, 门面 ctx.state 不误判。"""
    bad = '''
mgr.state.setdefault("k", {})
manager.state["x"] = 1
ctx.manager.state.setdefault("k", {})
ctx.state.get("k", {}).pop("x")
del mgr.state["k"]
del ctx.state.data["k"]
'''
    violations = _scan_tree_for_raw_writes(ast.parse(bad), "selfcheck.py")
    assert len(violations) == 6, f"六类裸写均应判违规, 实得: {violations}"
    assert any("setdefault" in v and "mgr" in v for v in violations)
    assert any("裸下标赋值" in v and "manager" in v for v in violations)
    assert any(".pop" in v for v in violations), "get(...).pop 派生链必须判违规"
    assert any("裸下标删除" in v and "mgr.state" in v for v in violations), "del mgr.state[k] 必须判违规"
    assert any("裸下标删除" in v and "ctx.state.data" in v for v in violations), "del ctx.state.data[k] 必须判违规"

    good = '''
ctx.state.setdefault("k", {})
ctx.manager.ctx.state.setdefault("k", {})
self._ctx.state.setdefault("k", {})
del ctx.state["k"]
'''
    assert _scan_tree_for_raw_writes(ast.parse(good), "selfcheck.py") == [], "门面显式 API(含门面链 del)不得误判"


def test_explicit_api_surface_complete():
    """StateService 与 ShardedStateStore 显式读写 API 面齐备。"""
    from auto_qb.core.state import StateService
    from auto_qb.core.state_store import ShardedStateStore

    api = ("get", "set", "setdefault", "pop", "mutate", "pop_from", "mark_dirty")
    for cls in (StateService, ShardedStateStore):
        missing = [name for name in api if not callable(getattr(cls, name, None))]
        assert not missing, f"{cls.__name__} 缺显式 API: {missing}"


def test_ops_state_property_returns_facade():
    """ops 模块的 state property 返回门面而非裸 data dict。"""
    src = (SRC / "core" / "modules" / "ops_mod.py").read_text(encoding="utf-8")
    tree = ast.parse(src)
    prop = None
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef) and node.name == "state":
            for dec in node.decorator_list:
                if isinstance(dec, ast.Name) and dec.id == "property":
                    prop = node
    assert prop is not None, "ops_mod 应有 state property"
    ret = [n for n in ast.walk(prop) if isinstance(n, ast.Return)]
    assert ret, "state property 应有 return"
    chain = _chain_roots(ret[0].value)
    # 必须返回 self._ctx.state(门面), 不得是 ...state.data
    assert chain and chain[-1] == "state" and "data" not in chain, f"state property 应返回门面, 实为 {'.'.join(chain)}"


def test_bind_objects_use_dirty_wrappers():
    """字段基线/过渡态计数绑定用带脏标记包装, 就地写经门面标脏。"""
    src = (SRC / "core" / "state.py").read_text(encoding="utf-8")
    for marker in ("_DirtyFieldSnapshots", "_DirtyTransitionalSkipCounts"):
        assert marker in src, f"缺带脏标记包装 {marker} —— bind_* 就地写绕过脏跟踪"
    # 两个 bind 方法体内必须实例化对应包装
    tree = ast.parse(src)
    bind_wrappers = {}
    for node in ast.walk(tree):
        if isinstance(node,
                      ast.FunctionDef) and node.name in ("bind_field_snapshots", "bind_transitional_missing_skips"):
            names = {n.id for n in ast.walk(node) if isinstance(n, ast.Name)}
            bind_wrappers[node.name] = names
    assert "_DirtyFieldSnapshots" in bind_wrappers.get("bind_field_snapshots", set()), "bind_field_snapshots 未用脏包装"
    assert "_DirtyTransitionalSkipCounts" in bind_wrappers.get("bind_transitional_missing_skips", set()), \
        "bind_transitional_missing_skips 未用脏包装"
