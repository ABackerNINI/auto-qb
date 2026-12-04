"""配置写回: WEB UI 提交的 YAML 形状树 -> 校验 -> R 级字段回退 -> round-trip 写盘

职责与边界(与 memory-bank/conventions.md 的约定一致):
- **校验唯一入口仍是 `load_config`**(先把树落到临时文件, 走与程序启动完全相同的路径),
  本模块不自建任何正确性规则
- **写回版本闸门**(计划 26-09-27-2252): 提交树 schema 版本低于当前(含缺失)直接拒绝 ——
  多为程序升级前打开的页签, 指路刷新; 迁移修补只发生在启动物化单点, 保存路径不做迁移
- **启动物化单点**: `materialize_schema_migration` 在 run() 开头把落后磁盘改写到当前版本
  (版本号备份先行 -> 校验复核 -> 原子写), 幂等、常态零 IO(2026-09-27 生产事故的两道防线)
- **R 级字段(state_file/data_dir)不可热切换**: 树中对应值回退为磁盘旧值(旧行为不变),
  其余级别字段照常写入并热重载
- **readonly 字段防线(issue 26-09-28-2135)**: schema 打了 readonly 标的"程序托管"字段
  (schema_version/data_dir/state_file/fs)提交后一律回退为磁盘旧值 —— R 级回退与版本盖章已实际
  兜住这四点, 本防线按 schema 键面再兜一层, 防未来新增点位漏配时重演「UI 可编辑但保存不生效」
- **掩码化导出单点(计划 26-11-14-0624 S1)**: `mask_yaml_text` 把 YAML 原文按同一套敏感键判定
  整体掩码为可外发文本(配置备份 bundle), ruamel round-trip 保注释/格式, 纯内存不落盘
- **bundle 导入单点(计划 26-11-14-0624 S2)**: `unmask_yaml_doc`(哨兵回填本机磁盘现值,
  不可 resolve 聚合报错绝不落盘)/ `fallback_readonly_yaml_doc`(readonly 字段回退, 旧版本
  bundle 不盖章原样落盘)/ `find_residual_sentinels` + `write_yaml_doc` 内置残留哨兵兜底闸
  (unmask 不下钻的列表位绕过 resolve 的 R1 旁路)/ `prepare_import_yaml_doc` +
  `commit_import_yaml_doc`(读改写闭环: 现读本机旧值 -> resolve -> 校验 -> 写盘同一
  _WRITE_LOCK 临界区, R8)
- **ruamel round-trip 写盘**: 已存在键的注释保留; 列表项与新增键无注释(设计取舍, 见计划)
- **写盘链并发防线(issue 26-11-07-0527 R2#17)**: write_tree / materialize_schema_migration
  全程持模块级 _WRITE_LOCK 串行化(webui PUT handler 走 FastAPI 线程池并发, 无锁时两次保存
  交错会退化备份语义并互相覆盖丢改动); preview_tree 纯读不写盘, 不取锁
- **备份路径由调用方指定**(`write_tree(..., backup_path)`): 生产落 `<data_dir>/<配置名>.bak`,
  不在项目根目录产生 `config.yml.bak`

前端持有的树与磁盘 YAML 同构(标量全为字符串, 由 yaml.BaseLoader 语义决定), 因此
`read_tree` 读出的树可直接编辑后原样提交, 无需任何格式往返转换。
"""
import os
import re
import tempfile
import threading
from dataclasses import dataclass
from io import StringIO
from typing import TYPE_CHECKING, Any, Dict, List, Optional, Tuple

import yaml

from ..infra.errors import SchemaVersionError
from ..infra.versioning import CURRENT_VERSIONS, VERSION_KEY, detect_version
from .errors import ConfigError
from .impact import RESTART_SECTIONS, ConfigChange, diff_config_impacts, restart_required_paths
from .loaders import load_config, migrate_config_schema, normalize_schema_version
from .models import Config
from .schema import readonly_config_paths

if TYPE_CHECKING:
    # ruamel 仅在函数内延迟导入(写盘路径才用); 返回注解经 TYPE_CHECKING 块导入
    # (import-all 守卫对 TYPE_CHECKING 名豁免, 见 kb.pit show annotations-lazy-eval-bug-clone-2026-09-27)
    from ruamel.yaml import YAML

# 树根键(与 validate_config 的"根节点仅允许 config"一致)
ROOT_KEY = "config"

# 写盘链串行锁(issue 26-11-07-0527 R2#17): webui 的 PUT /api/config 是同步 def handler,
# FastAPI 线程池并发执行下两个并发保存会交错 —— 后提交方的 .bak 可能读到前者已写入的新内容
# 而非保存前状态(备份恢复资产退化), 后完成的 _dump_roundtrip 整体覆盖前者(先保存方改动静默丢失)。
# 模块级单锁串行化全部写盘链(write_tree / materialize_schema_migration); preview_tree 纯读
# 不写盘(临时文件与内存 dump 之外零落盘), 不加锁。锁内不做阻塞等待外部资源的操作, 无死锁面。
_WRITE_LOCK = threading.Lock()

# 敏感字段掩码: `/api/config` 把配置树整棵返回前端, qB 密码 / tracker passkey / WEB 密钥会明文
# 进浏览器内存与截图。GET 时按**键名**掩码为哨兵, PUT/预览时由 unmask_tree 用磁盘旧值还原 ——
# 哨兵即"用户未修改"的显式信号, 因此掩码不会把密码写成 "********"(那会直接毁掉生产配置)。
# 默认只处理 dict 内的标量, 不进列表: 列表内项无法与磁盘旧值稳定对应, 掩码后还原不了。
# 唯一例外是 TRANSFER_TARGETS_PATH(见下) —— 该列表条目有 name 唯一键(校验层保证全表唯一),
# 可与磁盘旧条目稳定配对, 做了定向支持。
SENSITIVE_KEY_PARTS = ("password", "passkey", "token", "secret", "cookie", "authkey", "api_key")
MASK_SENTINEL = "********"

# 种子转移目标列表的键面路径(计划 26-10-31-0306 D4): mask/unmask 对它做**定向**列表下钻 ——
# 条目形状是已知契约(KNOWN_TRANSFER_TARGET_KEYS, 敏感标量 = TARGET_SECRET_KEYS), 配对靠 name 唯一键。
# 不做通用列表递归: 其它列表(如 path_map/trackers)没有稳定配对键, 掩了就还原不回。
TRANSFER_TARGETS_PATH = (ROOT_KEY, "web", "transfer", "targets")
# targets 条目内的敏感标量(issue 26-11-01-0335 起含 api_key): 掩码/还原与 password 同一套哨兵
TARGET_SECRET_KEYS = ("password", "api_key")
# 第二轮下标配对的一致性锚键(issue 26-11-07-0527 R2#16): 非敏感身份键 —— 改名场景里原样保留,
# 是位置配对仅有的稳定锚(见 _target_identity_mismatch)
TARGET_IDENTITY_KEYS = ("type", "base_url")


@dataclass
class WriteResult:
    """写盘结果: 变更列表 + 需重启字段(R 级)"""
    changes: List[ConfigChange]
    restart_required: List[str]


def read_tree(config_path: str) -> Dict[str, Any]:
    """读取配置为 YAML 形状树(标量全为字符串; 文件不存在/为空 -> 空 config 段)

    用 yaml.BaseLoader 与 load_config 完全一致, 保证"读出来再写回去"不产生格式漂移。
    """
    if not os.path.exists(config_path):
        return {ROOT_KEY: {}}
    with open(config_path, "r", encoding="utf-8") as f:
        data = yaml.load(f, Loader=yaml.BaseLoader)
    if not isinstance(data, dict):
        return {ROOT_KEY: {}}
    if not isinstance(data.get(ROOT_KEY), dict):
        data[ROOT_KEY] = {}
    return data


def mask_tree(tree: Dict[str, Any]) -> Dict[str, Any]:
    """深拷贝配置树并把敏感键(键名含 SENSITIVE_KEY_PARTS)的非空标量替换为 MASK_SENTINEL

    空值不掩码: 空密码掩码后前端会以为"已设置密码", 反而误导。
    唯一下钻的列表是 config.web.transfer.targets(见 TRANSFER_TARGETS_PATH): 条目敏感标量
    (password/api_key, 见 TARGET_SECRET_KEYS)非空同样掩码 —— 与主 qB 密码同一套哨兵,
    前端凭哨兵显示「已设置, 留空 = 不修改」。
    """
    return _mask_node(tree, ())


def _mask_node(node: Any, path: Tuple[str, ...]) -> Any:
    if not isinstance(node, dict):
        return node  # 列表整体不动(见 SENSITIVE_KEY_PARTS 注释: 无法稳定还原)
    out = {}
    for key, value in node.items():
        lowered = str(key).lower()
        next_path = path + (str(key), )
        if isinstance(value, dict):
            out[key] = _mask_node(value, next_path)
            continue
        if isinstance(value, list) and next_path == TRANSFER_TARGETS_PATH:
            out[key] = [_mask_target_item(item) for item in value]
            continue
        if value not in (None, "") and any(part in lowered for part in SENSITIVE_KEY_PARTS):
            out[key] = MASK_SENTINEL
        else:
            out[key] = value
    return out


def _mask_target_item(item: Any) -> Any:
    """targets 单条掩码: 遮非空的敏感标量(TARGET_SECRET_KEYS: password/api_key)

    与 _mask_node 同口径: 空值不掩码。非 dict 条目(手编畸形)原样放行, 交给校验层报错。
    """
    if not isinstance(item, dict):
        return item
    out = dict(item)
    for key in TARGET_SECRET_KEYS:
        if out.get(key) not in (None, ""):
            out[key] = MASK_SENTINEL
    return out


def mask_yaml_text(text: str) -> str:
    """把 YAML 原文整体掩码为可外发的文本(配置备份 bundle 导出单点, 计划 26-11-14-0624 S1)

    掩码判定与 mask_tree 同一套单点(SENSITIVE_KEY_PARTS / TRANSFER_TARGETS_PATH /
    TARGET_SECRET_KEYS), 不新增敏感键类别: 键名含敏感片段的非空标量 -> MASK_SENTINEL,
    config.web.transfer.targets 条目的 password/api_key 同哨兵; 空值不掩码
    (web.token/hr.token 留空 = 自动生成落 <data_dir>, 不算机密)。

    ruamel round-trip: 掩码只原地改敏感标量一个值, 注释/引号/缩进/空行等其余字节原样
    (R7 由测试 byte 级钉死)。注意 diff 基线是 ``dump(load(text))`` 无掩码 dump 而非原文
    —— ruamel 对缩进/行内注释空格的归一化是 load+dump 固有行为, 掩码不额外引入差异。

    空文件/非映射文档(列表/标量)返回空串 —— 与 read_tree 把非映射当空 config 段的防御
    口径一致, 绝不把原文明文回传(堵 D2 旁路)。解析失败原样抛错(fail-fast): config.yml
    由启动链与 write_tree 维护, 恒为合法 YAML。
    纯内存操作(读串 -> 内存掩码 -> 内存 dump), 不触碰磁盘, 不取 _WRITE_LOCK。
    """
    ry = _build_yaml()
    doc = ry.load(StringIO(text))
    if not isinstance(doc, dict):
        return ""  # 空文件/非映射: 无可掩码内容 -> 空串(非映射当空, 与 read_tree 同口径; 明文原样返回即 D2 旁路)
    _mask_yaml_node(doc, ())
    buf = StringIO()
    ry.dump(doc, buf)
    return buf.getvalue()


def _mask_yaml_node(node: Any, path: Tuple[str, ...]) -> None:
    """ruamel 文档树的就地掩码: 判定与 _mask_node 逐字同口径, 区别仅在原地改值

    原地改(而非重建映射)是保注释的关键 —— ruamel 的注释挂在键节点上, 换新对象会丢;
    只改标量值时该键的前注/行注/引号形态全部保留。列表项下钻同样只认
    TRANSFER_TARGETS_PATH(配对契约见模块头注释), 其它列表整体按 _mask_node 口径处理。
    """
    if not isinstance(node, dict):
        return
    for key in list(node.keys()):
        value = node[key]
        lowered = str(key).lower()
        next_path = path + (str(key), )
        if isinstance(value, dict):
            _mask_yaml_node(value, next_path)
            continue
        if isinstance(value, list) and next_path == TRANSFER_TARGETS_PATH:
            for item in value:
                if isinstance(item, dict):
                    for secret_key in TARGET_SECRET_KEYS:
                        if item.get(secret_key) not in (None, ""):
                            item[secret_key] = MASK_SENTINEL
            continue
        if value not in (None, "") and any(part in lowered for part in SENSITIVE_KEY_PARTS):
            node[key] = MASK_SENTINEL


def unmask_yaml_doc(doc: Any, old_doc: Any) -> List[str]:
    """ruamel 文档树的掩码哨兵还原(配置备份 bundle 导入单点, 计划 26-11-14-0624 S2)

    语义对位 _mask_yaml_node(同一套判定: SENSITIVE_KEY_PARTS / TRANSFER_TARGETS_PATH /
    TARGET_SECRET_KEYS): 值等于 MASK_SENTINEL 的标量回填本机磁盘现值(old_doc = 本机磁盘
    config.yml 的 ruamel 文档, 与 mask_yaml_text 的读侧同一来源)。

    不可 resolve(bundle 有哨兵条目而本机无对应键 / 本机旧值为 None/空串/本身是哨兵)**不猜**
    —— 路径收进返回列表交调用方聚合 422 整体拒绝(R1), **绝不**把 "********" 字面量写盘
    (fail-fast)。与 unmask_tree「旧值为哨兵则保持不动」的差异: 导入侧没有「保持」的余地 ——
    整份替换写盘会把哨兵字面量落进生产配置, 故旧值为哨兵同样算不可 resolve; 空串旧值同判
    (本机该键未设置 = 没有现值可回填, 写哨兵或写空串都不是「还原本机现值」, 不猜)。

    就地改值保注释(与 _mask_yaml_node 同理由: 注释挂在键节点上, 换新对象会丢); targets 列表
    按 name 唯一键配对回填(与 _unmask_target_items 第一轮同口径; 导入是整份替换, 没有
    「本轮改名」场景, 第二轮位置配对不适用 —— 配不上即跨机无此条目, 聚合报错)。

    返回不可 resolve 的点路径列表(空 = 全部还原成功); old_doc 为 None(本机无配置文件)时
    任何哨兵都不可 resolve。纯内存操作, 不取 _WRITE_LOCK(写盘由调用方经 write_yaml_doc 做)。
    """
    missing: List[str] = []
    _unmask_yaml_node(doc, old_doc, (), missing)
    return missing


def _unmask_backfill_style(value: Any) -> Any:
    """回填值风格修复: CommentedMap 对「替换进既有键的 str」会继承该键旧值的引号形态 ——
    bundle 里哨兵 "********" 因 * 开头(YAML alias 指示符)被 ruamel 强制加引号, 本机磁盘
    原本无引号的值会因此被写成 'xxx'。PlainScalarString 显式钉回无引号(与磁盘旧值同形态);
    本机旧值本身带引号(ScalarString 子类)则原样赋值, 引号形态随本机磁盘。
    """
    from ruamel.yaml.scalarstring import PlainScalarString, ScalarString

    if isinstance(value, str) and not isinstance(value, ScalarString):
        return PlainScalarString(value)
    return value


def _unmask_yaml_node(node: Any, old_node: Any, path: Tuple[str, ...], missing: List[str]) -> None:
    """unmask_yaml_doc 的递归体: 就地回填哨兵, 不可 resolve 的点路径追加进 missing"""
    if not isinstance(node, dict):
        return
    for key in list(node.keys()):
        value = node[key]
        next_path = path + (str(key), )
        old = old_node.get(key) if isinstance(old_node, dict) else None
        if isinstance(value, dict):
            _unmask_yaml_node(value, old, next_path, missing)
            continue
        if isinstance(value, list) and next_path == TRANSFER_TARGETS_PATH:
            _unmask_yaml_target_items(value, old, next_path, missing)
            continue
        if value == MASK_SENTINEL:
            # 旧值缺失/None/空串/本身是哨兵/类型错位(dict/list) = 配不上, 不猜(空串 = 本机
            # 该键未设置, 没有现值可回填 —— 写哨兵或写空串都不是还原, 宁可聚合报错让人发现)
            if isinstance(old, (dict, list)) or old in (None, "", MASK_SENTINEL):
                missing.append(".".join(next_path))
            else:
                node[key] = _unmask_backfill_style(old)


def _unmask_yaml_target_items(items: List[Any], old_items: Any, path: Tuple[str, ...], missing: List[str]) -> None:
    """targets 条目的哨兵还原(导入侧): 按 name 配对旧条目, 逐敏感键回填仍为哨兵的键

    与 _unmask_target_items 第一轮同口径(name 唯一键); 旧条目配不上/旧值为 None/空串/哨兵 =
    不可 resolve, 点路径(targets[<name>] 或缺名时 targets[<下标>])追加进 missing。
    """
    old_by_name: Dict[str, Any] = {}
    for entry in old_items if isinstance(old_items, list) else ():
        if isinstance(entry, dict):
            name = str(entry.get("name", "") or "")
            if name and name not in old_by_name:
                old_by_name[name] = entry
    base = ".".join(path)
    for idx, item in enumerate(items):
        if not isinstance(item, dict):
            continue
        name = str(item.get("name", "") or "")
        for secret_key in TARGET_SECRET_KEYS:
            if item.get(secret_key) != MASK_SENTINEL:
                continue
            old_entry = old_by_name.get(name)
            old_value = old_entry.get(secret_key) if isinstance(old_entry, dict) else None
            # 与 _unmask_yaml_node 顶层分支同口径: None/空串/哨兵 = 不可 resolve, 不猜
            if isinstance(old_value, (dict, list)) or old_value in (None, "", MASK_SENTINEL):
                missing.append(f"{base}[{name if name else str(idx)}].{secret_key}")
            else:
                item[secret_key] = _unmask_backfill_style(old_value)


def fallback_readonly_yaml_doc(doc: dict, old_doc: Any) -> None:
    """ruamel 文档树的 readonly 字段回退(配置备份 bundle 导入, S2): 与 _fallback_readonly_fields
    同语义 —— schema readonly 键面的值回退为本机磁盘旧值, 本机无该键则删除(走默认值)。

    schema_version 不回退(与 _fallback_readonly_fields 同口径): bundle 版本低于当前 = 旧版本
    bundle 原样落盘(磁盘版本章保持 bundle 原值), schema 迁移靠下次启动 materialize_schema_migration
    链兜底(计划 R2); 版本高于当前已在导入闸被拒, 走不到这里。纯内存操作, 不取 _WRITE_LOCK。
    """
    for path in readonly_config_paths():
        if path == VERSION_KEY:
            continue
        parts = [ROOT_KEY, *path.split(".")]
        old_value = _get_path(old_doc, parts)
        if old_value is None:
            _delete_path(doc, parts)
        else:
            _set_path(doc, parts, old_value)


def find_residual_sentinels(doc: Any) -> List[str]:
    """整棵文档(含列表与内嵌 dict)扫描残留掩码哨兵(bundle 导入写盘前的兜底闸, S2)

    unmask_yaml_node 对非 TRANSFER_TARGETS_PATH 的列表**不下钻**(掩码/还原两侧同口径),
    手编 bundle 在这类列表位(如 delete_tags/domains 的字符串项)放哨兵会绕过 resolve 原样
    落盘(R1 旁路)—— 写盘前全树扫描兜底: 发现 MASK_SENTINEL 标量即聚合点路径列表, 调用方
    整体拒(422), **绝不**把哨兵字面量写盘(fail-fast)。容器 id 去重遍历(线性; alias 共享
    引用已在导入闸被拒, 此处去重是独立兜底)。
    """
    out: List[str] = []
    _find_residual_sentinels(doc, "", set(), out)
    return out


def _find_residual_sentinels(node: Any, prefix: str, seen: set, out: List[str]) -> None:
    """find_residual_sentinels 的递归体: prefix 为点路径(列表项为 path[<idx>]), 命中即收进 out"""
    if isinstance(node, dict):
        if id(node) in seen:
            return
        seen.add(id(node))
        for key, value in node.items():
            _find_residual_sentinels(value, f"{prefix}.{key}" if prefix else str(key), seen, out)
        return
    if isinstance(node, list):
        if id(node) in seen:
            return
        seen.add(id(node))
        for idx, item in enumerate(node):
            _find_residual_sentinels(item, f"{prefix}[{idx}]", seen, out)
        return
    if node == MASK_SENTINEL:
        out.append(prefix or "<root>")


def validate_yaml_doc(doc: Any) -> None:
    """ruamel 文档落到临时文件走 load_config 全量聚合校验(与启动/写盘完全同一路径)

    与 _validate_tree 同一「写什么校什么」纪律, 差异只在输入形态(ruamel 文档而非普通树,
    为保注释的 bundle 导入管线服务)。校验失败抛 ConfigError(load_config 已聚合全部错误)。
    """
    import tempfile

    ry = _build_yaml()
    buf = StringIO()
    ry.dump(doc, buf)
    tmp_path: Optional[str] = None
    try:
        with tempfile.NamedTemporaryFile("w", encoding="utf-8", suffix=".yml", delete=False) as f:
            tmp_path = f.name
            f.write(buf.getvalue())
        load_config(tmp_path)
    finally:
        if tmp_path and os.path.exists(tmp_path):
            os.remove(tmp_path)


def _read_yaml_doc(config_path: str) -> Any:
    """本机磁盘 config.yml 的 ruamel 文档(保注释, resolve/readonly 回退的旧值来源); 不存在 -> None

    必须在 _WRITE_LOCK 临界区内调用(见 prepare/commit_import_yaml_doc)。
    """
    if not os.path.exists(config_path):
        return None
    ry = _build_yaml()
    with open(config_path, "r", encoding="utf-8") as f:
        return ry.load(f)


def _prepare_import_locked(config_path: str, doc: Any) -> List[str]:
    """导入临界区只读面: 本机文档现读 -> 哨兵 resolve -> readonly 回退 -> load_config 聚合校验

    不写盘(doc 就地改写)。返回不可 resolve 路径列表(非空则后续不必做); 校验失败抛 ConfigError。
    """
    local_doc = _read_yaml_doc(config_path)
    missing = unmask_yaml_doc(doc, local_doc)
    if missing:
        return missing
    fallback_readonly_yaml_doc(doc, local_doc)
    validate_yaml_doc(doc)
    return []


def prepare_import_yaml_doc(config_path: str, doc: Any) -> List[str]:
    """bundle 导入先验(_WRITE_LOCK 内只读, 不写盘): resolve/回退/校验全在同一临界区跑

    R8(评审 fix): resolve 读的本机旧值必须在同一锁内现读现用 —— 锁外读盘会被并发
    PUT /api/config 撕出读改写窗口(把别人刚保存的新凭据回滚成旧值)。调用方只用于
    **聚合报错面**(传副本进来, 原文档保持哨兵原样); 提交路径走 commit_import_yaml_doc
    (同一临界区内现读现 resolve 后写盘, 不需要单独的先验)。doc 被就地改写(resolve/回退)。
    返回不可 resolve 路径列表; 校验失败抛 ConfigError。
    """
    with _WRITE_LOCK:
        return _prepare_import_locked(config_path, doc)


def commit_import_yaml_doc(config_path: str, doc: Any, backup_path: str) -> List[str]:
    """bundle 导入提交(锁内读改写闭环, S2/R8): 现读本机旧值 -> resolve -> readonly 回退 ->
    聚合校验 -> 整份替换写盘, 全程在同一 _WRITE_LOCK 临界区内

    resolve 必须与写盘同锁(评审 fix): 先锁外 resolve 再进锁写盘的话, 两锁之间并发
    PUT /api/config 保存的新凭据会被本次导入用旧值覆盖(读改写不闭环)。doc 应是**未被
    resolve 过**的原样 bundle 文档(哨兵仍在), 就地改写。返回不可 resolve 路径列表(非空 =
    未写盘, 调用方聚合 422); 校验失败/残留哨兵兜底闸抛 ConfigError(未写盘, .bak 也未创建)。
    """
    with _WRITE_LOCK:
        missing = _prepare_import_locked(config_path, doc)
        if missing:
            return missing
        _write_yaml_doc_locked(config_path, doc, backup_path)
        return []


def write_yaml_doc(config_path: str, doc: Any, backup_path: str) -> None:
    """bundle 导入整份替换写盘(计划 26-11-14-0624 S2): _WRITE_LOCK + 残留哨兵兜底闸 + .bak + 原子写

    与 write_tree 同一锁单点(R8: 导入与 PUT /api/config 竞写防护走同一串行域)与同一备份路径
    约定(backup_path 由调用方给出, 生产 = config_backup_path)。与 write_tree 的差异:

    - 不做版本闸/掩码还原/聚合校验 —— 导入管线在调用前已完成(整体拒语义在前, 不半应用);
    - **不盖 schema_version 章**: bundle 原样落盘(旧版本 bundle 的磁盘版本章保持原值, 迁移靠
      下次启动 materialize_schema_migration 链, R2; 当前版本 bundle 原章即当前章);
    - 整份替换(D6)= 直接 dump 还原后的 bundle 文档, 不走 _dump_roundtrip 的「同步进磁盘现树」
      (那会把本机注释保留进覆盖面, 与「bundle 为权威」语义相悖); 注释随 bundle 文本本身保留;
    - **残留哨兵兜底闸**(R1 旁路, 见 find_residual_sentinels): 文档任何位置仍含 MASK_SENTINEL
      即抛 ConfigError, .bak 也未创建。

    导入端点的正常提交路径走 commit_import_yaml_doc(resolve+写盘同锁); 本函数供「文档已
    在锁内 resolve 完毕」或非端点场景直接落盘。锁内不做阻塞等待外部资源的操作(既有纪律)。
    """
    with _WRITE_LOCK:
        _write_yaml_doc_locked(config_path, doc, backup_path)


def _write_yaml_doc_locked(config_path: str, doc: Any, backup_path: str) -> None:
    """write_yaml_doc/commit_import_yaml_doc 共用的落盘体(调用方已持 _WRITE_LOCK)"""
    from ..infra import utils

    residual = find_residual_sentinels(doc)
    if residual:
        raise ConfigError(
            "配置文档仍含掩码哨兵, 整份替换拒绝写盘(手编 bundle 在 unmask 不下钻的列表位放"
            "哨兵会绕过 resolve —— 写盘前兜底闸), 共 "
            f"{len(residual)} 处:\n" + "\n".join(f"  [{i + 1}] {p}" for i, p in enumerate(residual))
        )
    _backup(config_path, backup_path)
    utils.atomic_write(config_path, lambda f: _build_yaml().dump(doc, f))


def unmask_tree(tree: Dict[str, Any], old_tree: Dict[str, Any], path: Tuple[str, ...] = ()) -> Dict[str, Any]:
    """就地还原哨兵: 值等于 MASK_SENTINEL 的键回填磁盘旧值(即"用户没改密码")

    旧值缺失或旧值本身就是哨兵时**保持哨兵不动** —— 宁可写成一个明显的占位串让人发现,
    也不要静默把密码写成空。返回同一棵树(便于链式调用)。
    config.web.transfer.targets 列表按条目配对还原(见 _unmask_target_items)。
    """
    if not isinstance(tree, dict) or not isinstance(old_tree, dict):
        return tree
    for key, value in tree.items():
        old = old_tree.get(key)
        next_path = path + (str(key), )
        if isinstance(value, dict) and isinstance(old, dict):
            unmask_tree(value, old, next_path)
            continue
        if isinstance(value, list) and isinstance(old, list) and next_path == TRANSFER_TARGETS_PATH:
            _unmask_target_items(value, old)
            continue
        if value == MASK_SENTINEL:
            if old not in (None, MASK_SENTINEL):
                tree[key] = old
    return tree


def _unmask_target_items(items: List[Any], old_items: List[Any]) -> None:
    """targets 列表的哨兵还原: 提交条目与磁盘旧条目配对, 就地回填旧敏感值(password/api_key)

    配对两轮(计划 26-10-31-0306 D4):
    1. **按 name**(唯一键, 校验层保证全表非空唯一): 提交条目(无论哨兵与否)按名字认领旧条目,
       哨兵条目当场回填 —— 删除/新增/改序后其余条目都能对上。
    2. 剩余哨兵条目(典型 = 本轮**改名**了) vs 未被认领的旧条目: **数量相等才按下标配对**
       —— 覆盖「只改名」; 数量不等说明同时增删过, 不猜, 哨兵原样留下(与 unmask_tree
       「旧值缺失保持哨兵」同口径: 宁可留明显占位串让人发现, 不静默写错密码)。
       配对前先做非敏感身份键(type/base_url)一致性核对(_target_identity_mismatch):
       两边都有非空值且不同, 更可能是相对顺序被调换的改名(也可能是改名同时改了身份键)——
       两种都按不猜处置, 位置配对不可信, 哨兵原样留下, 防「把 A 的旧密码回填进 B」的凭据串写。
    旧值缺失/本身是哨兵时同样不动(与顶层标量守卫一致); 条目内**逐键**判定 ——
    只回填仍是哨兵的键, 用户本轮真键入的其它敏感键不被旧值覆盖。
    """
    old_by_name: Dict[str, Any] = {}
    for entry in old_items:
        if isinstance(entry, dict):
            name = str(entry.get("name", "") or "")
            if name and name not in old_by_name:
                old_by_name[name] = entry
    consumed = set()  # 已按 name 认领的旧条目 id()
    pending: List[dict] = []  # 名字没配上的哨兵条目(保序)
    for entry in items:
        if not isinstance(entry, dict):
            continue
        name = str(entry.get("name", "") or "")
        if not any(entry.get(key) == MASK_SENTINEL for key in TARGET_SECRET_KEYS):
            # 无哨兵(键入了新值/留空/新建条目)无需还原, 但同名旧条目仍算被认领,
            # 不给第二轮位置配对抢走
            old = old_by_name.get(name)
            if old is not None:
                consumed.add(id(old))
            continue
        old = old_by_name.get(name)
        if old is not None and id(old) not in consumed:
            consumed.add(id(old))
            _unmask_target_secrets(entry, old)
        else:
            pending.append(entry)
    rest_old = [e for e in old_items if isinstance(e, dict) and id(e) not in consumed]
    if len(pending) == len(rest_old):
        for entry, old in zip(pending, rest_old):
            if _target_identity_mismatch(entry, old):
                continue  # 身份键对不上 = 配错对象, 不猜: 哨兵原样留下(与「数量不等不猜」同口径)
            _unmask_target_secrets(entry, old)


def _target_identity_mismatch(entry: dict, old_entry: dict) -> bool:
    """第二轮下标配对前的一致性核对(issue 26-11-07-0527 R2#16): 非敏感身份键是否矛盾

    下标配对只看「数量相等」, 两个以上条目同时改名且相对顺序被调换时会把 A 的旧密码回填进
    B(凭据静默写串)。name 在第二轮恒配不上(它就是进不了第一轮的原因), 不能当锚; type 与
    base_url 是改名不动、能区分条目身份的非敏感键 —— 两边都有非空值且值不同即判配对不可信。
    键缺失/空值不算反证(改名 + 增删这类键的合法编辑不该被误拒, 维持位置配对的原有信任级)。
    """
    for key in TARGET_IDENTITY_KEYS:
        ev = entry.get(key)
        ov = old_entry.get(key)
        if ev not in (None, "") and ov not in (None, "") and str(ev) != str(ov):
            return True
    return False


def _unmask_target_secrets(entry: dict, old_entry: dict) -> None:
    """单条回填: 只回填**仍为哨兵**的敏感键; 与顶层标量同守卫 —— 旧值为 None/哨兵时保持哨兵, 其余(含空串)回填"""
    for key in TARGET_SECRET_KEYS:
        if entry.get(key) != MASK_SENTINEL:
            continue
        old_value = old_entry.get(key)
        if old_value not in (None, MASK_SENTINEL):
            entry[key] = old_value


def _stamp_schema_version(tree: Dict[str, Any]) -> None:
    """写回侧打标(计划 26-09-26-0506): 把 config.schema_version 盖成当前版本

    该键是文件格式标记, 由程序统一维护 —— WebUI 保存/预览时无条件盖章, 用户手编配置不需要
    写它(加载时缺失 = v1)。值必须是 int 而不是字符串: _sync_mapping 对「值未变化」的键跳过
    赋值以保留注释/引号形态, 树里的 int 与磁盘 ruamel 解析出的 int 才能判等 —— 盖成字符串
    会把无引号的 1 重写成带引号的 '1', 白白改变文件可读性。
    """
    cfg = tree.get(ROOT_KEY)
    if isinstance(cfg, dict):
        cfg["schema_version"] = CURRENT_VERSIONS["config"]


def write_tree(config_path: str, tree: Dict[str, Any], old_config: Config, backup_path: str) -> WriteResult:
    """校验并写回配置树

    流程: 结构自检 -> 临时文件校验(load_config) -> R 级字段回退旧值 -> 备份 -> round-trip 写盘。
    `backup_path` 由调用方给出 —— 生产为 `<data_dir>/<配置文件名>.bak`(见 web.py), 备份集中到
    运行时数据目录, 不在项目根目录散落 `config.yml.bak`; 备份目录不存在时自动创建。
    校验失败抛 `ConfigError`(由调用方转 400 且不触碰磁盘); 结构非法抛 `ValueError`。
    全程持模块级 _WRITE_LOCK(issue 26-11-07-0527 R2#17): 并发保存串行化, 备份恒读「本次保存前」
    的磁盘状态, 两次保存不交错。
    """
    with _WRITE_LOCK:
        changes, restart_required = _prepare(config_path, tree, old_config)
        _stamp_schema_version(tree)
        _backup(config_path, backup_path)
        _dump_roundtrip(config_path, tree)
    return WriteResult(changes=changes, restart_required=restart_required)


def preview_tree(config_path: str, tree: Dict[str, Any], old_config: Config) -> str:
    """生成"即将写入"的 YAML 文本(含 R 级字段回退), 不落盘 —— 供 UI 只读预览

    与 write_tree 共用校验与 round-trip 逻辑, 因此预览内容与写入内容一致(除注释形态);
    校验失败同样抛 ConfigError。
    纯读不写盘(读磁盘 + 临时文件校验 + 内存 dump, 不触碰配置文件与备份), 不取 _WRITE_LOCK ——
    锁只护写盘链, 读侧经 atomic_write 的原子替换天然只见完整旧/新内容(issue 26-11-07-0527 R2#17)。
    """
    _prepare(config_path, tree, old_config)
    _stamp_schema_version(tree)
    buf = StringIO()
    _build_yaml().dump(_build_doc(config_path, tree), buf)
    return buf.getvalue()


def materialize_schema_migration(config_path: str, backup_dir: str, *, write: bool = True) -> Tuple[str, str]:
    """启动物化单点(计划 26-09-27-2252): 磁盘版本落后则迁移 -> 校验复核 -> 版本号备份 -> 原子写回

    QbManager.run() 开头调用(单实例锁内、日志就绪后、先于 WebUI 对外服务): 磁盘恒被改写到
    当前版本, WebUI 编辑器任何时刻看到的都是当前结构, 「保存时才发现迁移问题」不复存在。
    已是当前版本时零 IO 直接返回("", "") —— 幂等, 常态零开销。write=False 供 dry-run 探测:
    只迁移内存副本报告 desc, 不校验不备份不写盘。

    迁移只认磁盘真实状态(自己 read_tree 重读, 不信任调用方内存副本 —— 两读之间文件被手改
    也不至于写错); 落盘前 _validate_tree 复核(写什么校验什么), 不过则抛 ConfigError 且磁盘
    一字未动。文件不存在(配置由调用方直接注入的测试/非常规构造)无事可做, 原样返回 ("", "")。
    返回 (迁移描述, 备份路径); 无迁移 = ("", "")。
    全程持模块级 _WRITE_LOCK(issue 26-11-07-0527 R2#17): 生产上它先于 WebUI 对外服务(单实例锁内),
    与并发保存本无交集, 加锁是让「重读 -> 版本备份 -> 写回」与 write_tree 共用同一串行域,
    版本号备份不会被并发保存的写盘插进别的状态。
    """
    with _WRITE_LOCK:
        if not os.path.exists(config_path):
            return "", ""
        tree = read_tree(config_path)
        cfg = tree.get(ROOT_KEY)
        if not isinstance(cfg, dict):
            return "", ""
        normalize_schema_version(cfg)  # read_tree 标量全为字符串, 先归一才能 detect
        try:
            from_version = detect_version("config", cfg)
        except SchemaVersionError as e:
            raise ConfigError(f"配置 schema 版本问题({config_path}): {e}") from e
        desc = migrate_config_schema(tree, config_path)
        if not desc:
            return "", ""
        if not write:
            return desc, ""
        _validate_tree(tree)  # 写什么校验什么: 迁移结果复核, 不过则抛错且磁盘未动
        backup_path = backup_versioned(config_path, backup_dir, from_version)
        _dump_roundtrip(config_path, tree)
        return desc, backup_path


def _atomic_copy(src_path: str, dst_path: str) -> None:
    """把 src 文件原样复制到 dst(经 utils.atomic_write; 父目录按需创建) —— 备份复制块单点

    backup_versioned(迁移前版本号备份)与 _backup(保存前 .bak)共用(issue 26-10-11-0032
    config-writer-backup-copy-dup): 备份恰是坏配置的恢复资产, 写盘中断不得留半截文件
    (issue 26-10-06-0028 chore-config-writer-backup-atomic)。
    """
    parent = os.path.dirname(dst_path)
    if parent:
        os.makedirs(parent, exist_ok=True)
    with open(src_path, "r", encoding="utf-8") as src:
        content = src.read()
    from ..infra import utils

    utils.atomic_write(dst_path, lambda f: f.write(content))


def backup_versioned(config_path: str, backup_dir: str, from_version: int) -> str:
    """迁移前原样的版本号备份(计划 26-09-27-2252): <backup_dir>/<名>.v<m>.bak, 返回备份路径

    与每次保存覆盖写的 <名>.bak 不同名 —— 迁移备份不会被其他操作覆盖。同版本重入(如用户把
    备份恢复回去再启)覆盖写, 内容仍是「本次迁移前原样」, 刻意不做「已存在则跳过」—— 那会让
    陈旧备份冒充本次状态。备份本身走 atomic_write: 中断不留半截文件。
    """
    backup_path = os.path.join(backup_dir, f"{os.path.basename(config_path)}.v{from_version}.bak")
    _atomic_copy(config_path, backup_path)
    return backup_path


def _prepare(config_path: str, tree: Dict[str, Any], old_config: Config) -> Tuple[List[ConfigChange], List[str]]:
    """写盘/预览的公共前置: 结构自检 -> 版本闸门 -> 校验 -> R 级字段回退(就地修改 tree)"""
    if not isinstance(tree, dict) or not isinstance(tree.get(ROOT_KEY), dict):
        raise ValueError(f"配置树必须是含 {ROOT_KEY} 段的对象")

    _reject_stale_version(tree)  # 旧版树直接拒绝(页签过期); 迁移修补只发生在启动物化单点
    new_config = _validate_tree(tree)
    old_tree = read_tree(config_path)
    changes = diff_config_impacts(old_config, new_config)
    restart_required = restart_required_paths(changes)
    if restart_required:
        # 只回退命中 R 闸的段(W4 后 changes 含全部变更段, 不能整表回退)
        _fallback_restart_fields(tree, old_tree, [c for c in changes if c.path in RESTART_SECTIONS])
    _fallback_readonly_fields(tree, old_tree)  # readonly 键面防线(issue 26-09-28-2135), 与 R 级回退同语义
    return changes, restart_required


def _reject_stale_version(tree: Dict[str, Any]) -> None:
    """写回版本闸门(计划 26-09-27-2252 §10 D-C 用户裁决): 提交树版本低于当前 = 直接拒绝

    启动物化后磁盘恒为当前版本, GET 发出的树必带当前版本章; 提交树版本落后只可能是程序升级
    前打开的页签(或手造数据)。**不做迁移修补** —— 静默把用户没见过的结构写进磁盘等于替用户
    做主; 拒绝并指路刷新, 未保存改动由用户自行取舍。版本缺失按 v1 存量口径同样拒绝(物化后
    磁盘必带版本章, 缺失即旧树/手造); 非整数形状与比程序新的版本不在此拦 —— 交给
    _validate_tree 走 load_config 报精确错(「必须是整数」/「高于本程序支持」)。
    """
    cfg = tree.get(ROOT_KEY)
    raw = cfg.get(VERSION_KEY) if isinstance(cfg, dict) else None
    current = CURRENT_VERSIONS["config"]
    if raw is None:
        raise ConfigError(
            f"提交的配置树缺少 schema_version(按 v1 存量口径, 当前程序为 v{current}) —— "
            "多为浏览器页签在程序升级前打开所致, 请刷新配置页重新加载后再保存"
            "(刷新会丢弃页面上未保存的改动, 需要保留请先自行复制)"
        )
    try:
        version = int(str(raw).strip())
    except (TypeError, ValueError):
        return  # 非整数形状: 交给校验层报精确错
    if version < current:
        raise ConfigError(
            f"提交的配置树 schema 版本(v{version})低于当前程序(v{current}) —— "
            "多为浏览器页签在程序升级前打开所致, 请刷新配置页重新加载后再保存"
            "(刷新会丢弃页面上未保存的改动, 需要保留请先自行复制)"
        )


def _validate_tree(tree: Dict[str, Any]) -> Any:
    """把树落到临时文件后用 load_config 校验(与启动同一路径), 返回解析后的 Config"""
    tmp_path: Optional[str] = None
    try:
        with tempfile.NamedTemporaryFile("w", encoding="utf-8", suffix=".yml", delete=False) as f:
            tmp_path = f.name
            yaml.dump(tree, f, allow_unicode=True, default_flow_style=False)
        return load_config(tmp_path)
    finally:
        if tmp_path and os.path.exists(tmp_path):
            os.remove(tmp_path)


def _fallback_restart_fields(tree: dict, old_tree: dict, changes: List[ConfigChange]) -> None:
    """R 级字段(段)回退为磁盘旧值: 旧值存在则覆盖, 旧值不存在则删除该键(走默认值)"""
    for change in changes:
        parts = [ROOT_KEY, *change.path.split(".")]
        old_value = _get_path(old_tree, parts)
        if old_value is None:
            _delete_path(tree, parts)
        else:
            _set_path(tree, parts, old_value)


def _fallback_readonly_fields(tree: dict, old_tree: dict) -> None:
    """readonly(程序托管)字段回退为磁盘旧值 —— schema 键面防线(issue 26-09-28-2135)

    与 R 级回退同语义: 旧值存在则覆盖, 旧值不存在则删除该键(走默认值)。R 级回退只认"本次变更
    命中 R 闸的段", 本防线按 schema 的 readonly 标全量兜底, 两者独立生效、覆盖面有交集无冲突
    (都回退到同一磁盘旧值)。

    schema_version 不在此列: 它的只读语义由 _stamp_schema_version 盖章承担(本函数执行后、
    写盘前无条件盖章); 若也在这里回退, 提交树里「比程序新的版本」会被抹平成磁盘旧值 ——
    那类树要放行给校验层报精确错(「高于本程序支持」), 不能在回退里误伤。
    """
    for path in readonly_config_paths():
        if path == VERSION_KEY:
            continue
        parts = [ROOT_KEY, *path.split(".")]
        old_value = _get_path(old_tree, parts)
        if old_value is None:
            _delete_path(tree, parts)
        else:
            _set_path(tree, parts, old_value)


def _get_path(tree: Any, parts: List[str]) -> Any:
    node = tree
    for p in parts:
        if not isinstance(node, dict) or p not in node:
            return None
        node = node[p]
    return node


def _set_path(tree: dict, parts: List[str], value: Any) -> None:
    node = tree
    for p in parts[:-1]:
        nxt = node.get(p)
        if not isinstance(nxt, dict):
            nxt = {}
            node[p] = nxt
        node = nxt
    node[parts[-1]] = value


def _delete_path(tree: dict, parts: List[str]) -> None:
    node = tree
    for p in parts[:-1]:
        node = node.get(p)
        if not isinstance(node, dict):
            return
    if isinstance(node, dict):
        node.pop(parts[-1], None)


def _backup(config_path: str, backup_path: str) -> None:
    """写盘前把当前配置备份到 backup_path(调用方指定的绝对/相对路径; 父目录按需创建)

    备份走 atomic_write(与 backup_versioned 统一): 备份恰是坏配置的恢复资产, 写盘中断
    不得留半截文件(issue 26-10-06-0028 chore-config-writer-backup-atomic)。
    """
    if not os.path.exists(config_path):
        return
    _atomic_copy(config_path, backup_path)


def _build_yaml() -> "YAML":
    """ruamel 实例工厂: 与原 config.yml 的 4 空格缩进风格一致, 保留引号形态"""
    from ruamel.yaml import YAML

    ry = YAML()
    ry.preserve_quotes = True
    ry.indent(mapping=4, sequence=4, offset=2)
    return ry


def _build_doc(config_path: str, tree: Dict[str, Any]) -> dict:
    """读现有文件为 CommentedMap(保留注释)并把树同步进去, 返回待 dump 的文档对象"""
    ry = _build_yaml()
    doc = None
    if os.path.exists(config_path):
        with open(config_path, "r", encoding="utf-8") as f:
            doc = ry.load(f)
    if not isinstance(doc, dict):
        doc = {}
    _sync_mapping(doc, tree)
    return doc


def _dump_roundtrip(config_path: str, tree: Dict[str, Any]) -> None:
    """ruamel round-trip 写盘: 已存在键原地改值以保留注释, 新增键追加, 缺失键删除

    列表整体替换(项级注释不保留) —— 树与磁盘的同构结构使其可安全重建。

    走 utils.atomic_write: 配置文件是生产资产, 直写会在中断时留下半截 YAML(热重载随即读到
    半写状态)。写盘前已由 write_tree 做过 .bak 备份, 故此处不再重复备份。
    """
    from ..infra import utils

    ry = _build_yaml()
    doc = _build_doc(config_path, tree)
    utils.atomic_write(config_path, lambda f: ry.dump(doc, f))


def _sync_mapping(commented: dict, plain: dict) -> None:
    """把普通树同步到 CommentedMap: 递归已有 mapping(保注释), 其余整体赋值/删除

    值未变化的键**跳过赋值** —— 保留磁盘上的原标量及其注释/引号形态(否则 ruamel 会把
    原本无引号的 16585/true 重写为带引号字符串, 白白改变文件可读性)。
    """
    for key in list(commented):
        if key not in plain:
            del commented[key]
    for key, value in plain.items():
        existing = commented.get(key)
        if isinstance(value, dict) and isinstance(existing, dict):
            _sync_mapping(existing, value)
            continue
        if isinstance(value, list) and isinstance(existing, list) and _same_value(existing, value):
            continue
        if not isinstance(value, (dict, list)) and not isinstance(existing,
                                                                  (dict, list)) and _same_value(existing, value):
            continue
        commented[key] = _plain_scalar(value)


def _same_value(existing: Any, value: Any) -> bool:
    """按 YAML BaseLoader 语义比较(标量一律字符串), 用于"值未变则不动原节点"判定"""
    if existing is None:
        return False
    return _as_builtin(existing) == _as_builtin(value)


def _as_builtin(node: Any) -> Any:
    """把 ruamel 节点(CommentedMap/CommentedSeq/标量)转为普通结构

    标量统一为**字符串**且布尔小写化 —— 与 yaml.BaseLoader 的读取语义对齐(round-trip
    loader 会把 true/16585 读成 bool/int, 直接比较会误判为"值已变化"而重写整个标量)。
    """
    if isinstance(node, bool):
        return "true" if node else "false"
    if isinstance(node, dict):
        return {str(k): _as_builtin(v) for k, v in node.items()}
    if isinstance(node, (list, tuple)):
        return [_as_builtin(v) for v in node]
    return "" if node is None else str(node)


# 本项目 YAML 风格(见 config.yml): 数字/布尔均不以引号包裹, 由 BaseLoader 统一读为字符串
_INT_RE = re.compile(r"^-?\d+$")
_FLOAT_RE = re.compile(r"^-?\d+\.\d+$")


def _plain_scalar(value: Any) -> Any:
    """数字/布尔样式的字符串写成原生标量, 保持与原文件一致的书写风格(递归处理新增子树)

    ruamel 为保证"字符串类型守恒"会把 16585/true 写成 '16585'/'true'; 而本项目 YAML 读写
    全程走 BaseLoader(标量一律字符串), 写成原生标量后 BaseLoader 读回仍是字符串, 语义完全
    等价 —— 因此这里优先与磁盘原有风格保持一致; 其它字符串交给 ruamel 自行判断/加引号。

    **必须做等值校验**: 只有 `str(转换结果) == 原字符串` 才转换, 否则会丢失信息
    (如 "1.10" → 1.1 → 读回 "1.1"; "007" → 7 → 读回 "7")。
    """
    if isinstance(value, dict):
        return {k: _plain_scalar(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_plain_scalar(v) for v in value]
    if not isinstance(value, str):
        return value
    if _INT_RE.match(value) and str(int(value)) == value:
        return int(value)
    if _FLOAT_RE.match(value) and str(float(value)) == value:
        return float(value)
    lowered = value.lower()
    if lowered in ("true", "false"):
        return lowered == "true"
    return value
