"""relocate_judge: 两判据权威单点(方案一 地基二, 按副作用方向切边界)

方案一的核心不变量: 本模块是 relocate 域**两判据的唯一权威**, 二者**有意解耦** ——
第 6 踩(b9a8682e4)证明错共享默认值会让保守方向互借, 故两真值表各自独立、不合并、
互不 import 对方默认:

- ``alias_dependency_of``(**安全裁决权威**): 组内身份/删链门依赖; 清单不可得 -> 保守
  depends=True(宁拦勿漏, 漏拦=误删数据)。
- ``foreign_same_group_of``(**识别裁决权威**): foreign B1 旧路径同组识别; 不可判定 ->
  保守放行(误判=告警噪音)。

判据早在 14819314d(计划 26-12-12-2211 D1-D9 / issue 26-12-14-2023)单点化, 本模块
**只搬归属、不改语义**: 两函数体(真值表 / reason_code / docstring / 注释)逐字保留,
只改必要的 import 路径。两判据的保守默认常量(DEP_* / FSG_*)各自写在本模块内, 不抽
公共默认、不互相引用。

本模块是**纯判定层**: 不触盘、不读 qB、不写 state; 事实由调用方经参数传入。为避开与
relocate_units 顶部再导出形成的循环 import, 本模块自持依赖的纯路径/账面 helper
(逐字复制自 units, 行为同一), 不 import relocate_units; 反向由 units 顶部再导出本模块
的两个入口与 reason_code 常量, 保持旧 import 路径与 monkeypatch 语义零改动。
"""
import os
from typing import Any, Mapping, Optional, Sequence, Tuple

# 判定面归一单点的 no-fold 分支取 infra.utils.path_normalize(core -> infra 正向依赖;
# infra 不回依 core, 无环)。path_normalize 本体仍是斜杠归一的单一实现, 本模块不复制。
from ...infra import utils
from .relocate_model import to_alias_kind

__all__ = [
    "alias_dependency_of",  # 安全裁决权威(删链门依赖; 保守 True)
    "foreign_same_group_of",  # 识别裁决权威(foreign 同组识别; 精判)
    "DEP_DIRECT_NO_ALIAS",
    "DEP_DIR_REDIRECT",
    "DEP_DIR_SCOPE_FILE",
    "DEP_DIR_SIBLING",
    "DEP_DIR_UNRELATED",
    "DEP_FILE_INTERSECT",
    "DEP_FILE_NO_INTERSECT",
    "DEP_FILES_UNAVAILABLE",
    "DEP_NO_JOB",
    "FSG_SAME_ROOT_NAME",
    "FSG_SIBLING_ROOT",
    "FSG_SIBLING_FLAT",
    "FSG_UNAVAILABLE",
]

# ---------------------------------------------------------------- 纯路径/账面 helper
# 以下 helper 逐字复制自 relocate_units(行为同一), 供两判据自持使用, 不 import units,
# 避免「units 顶部再导出 judge」与「judge 回引 units」形成循环 import。


def _norm(path: str, fold_case: bool = True) -> str:
    """路径归一**单点**(计划 26-11-15-2340 刀2/I5: 全仓 relocate 判定面的斜杠/大小写归一
    只在本函数一份, 大小写模式为显式参数, 单点外无 normcase/path_normalize 判定散布):

    - fold_case=True(默认, 作用域/谓词口径): 叠加 os.path.normcase 平台折叠(§3.3:
      POSIX 大小写敏感 / Windows 不敏感, 按 os.name 取向, 组键解析后仍需 normcase 兜底)。
      normcase 在 Windows 上的分隔符是反斜杠 —— 归一后再折回正斜杠, 让比较与平台无关
      (POSIX 无影响; 反斜杠作合法文件名字符的 POSIX 边角场景不在此判定域内)。
    - fold_case=False(执行侧等值口径): 仅统一斜杠并压缩冗余斜杠(infra.utils.path_
      normalize 单一实现), 保留大小写与词法形态 —— qB 快照 save_path 与 job.dst 等值
      判定用: 大小写病态形态按原样不等, 落保守分支(_startup_reconcile_one 口径, R4:
      迁移到单点时不放宽)。

    与 group_key_of 的 path_normalize 分层: 那里保持词法形态做组键, 这里是判定面比较口径。
    """
    p = (path or "").replace("\\", "/")
    if not fold_case:
        return utils.path_normalize(p)
    n = os.path.normcase(os.path.normpath(p))
    return n.replace("\\", "/")


def _join(save_path: str, rel: str) -> str:
    """save_path + qB 风格相对路径(正斜杠)拼接(纯字符串, 不触盘)"""
    base = save_path.replace("\\", "/").rstrip("/")
    return f"{base}/{rel.strip('/')}" if rel else base


def _within(scope: str, path: str, *, fold_case: bool = True) -> bool:
    """「path 落在 scope 目录内(含等于)」根内谓词**单点**(计划 26-11-15-2340 刀2: 4 份
    「落点在根内」判定合一 —— units._within/under_alias_root/执行侧 _rel_under 前缀面/
    plan 侧内容根前缀面全部收编于此或经 _rel_under 取尾段); 归一走 _norm 单点,
    前缀以分隔符为界(前缀同串的兄弟目录不误伤)。

    fold_case=True(默认): 作用域/删链门平台折叠口径; False: 执行侧词法口径(不折叠)。
    """
    s, p = _norm(scope, fold_case), _norm(path, fold_case)
    if not s:  # 防御支: _norm 底层 normpath 恒返回 ".", 现实调用不可达; 契约由 _norm 替身直驱用例钉住(issue 26-11-05-0200)
        return False
    return p == s or p.startswith(s + "/")


def _rel_under(path: str, base: str, *, fold_case: bool = True) -> Optional[str]:
    """path 相对 base 的尾段(单点, 双口径; 计划 26-11-15-2340 刀2: units 与执行侧同名
    双实现合一): 相等 -> ""; 不在 base 之下(含空 path/空 base) -> None(执行侧「账不自洽」
    形态沿用 —— 评审 minor-1: 空串输入不得被并入相等支, 否则消费面 rel is None 的账不
    自洽守卫(_repoint_inherited 跳过改指交人)对空 alias_path 失效, 会把链接 retarget 到
    dst 根本身)。

    - fold_case=True(默认): 比对走 _norm 平台折叠口径, 截取按「归一形测长、原形取尾」
      —— 现实输入(precheck-add 的 save_path/name 词法拼接)不含 normpath 可折叠段,
      归一前后长度恒一致, 尾段大小写得以保留; 防御支(折叠发生)返回 ""(调用侧 actual
      退化为根本身, 不伪段)。
    - fold_case=False: 归一形(path_normalize 口径)取尾, 保留大小写 —— 执行侧改指换算
      (_repoint_inherited/_scope_rel)与 plan 侧内容根前缀面用。
    """
    n_p, n_b = _norm(path, fold_case), _norm(base, fold_case)
    if n_p == n_b:
        return ""
    if not n_p or not n_b or not n_p.startswith(n_b + "/"):
        return None
    if not fold_case:
        return n_p[len(n_b) + 1:]
    tail = len(n_p) - len(n_b) - 1
    raw = path.replace("\\", "/").rstrip("/")
    if 0 < tail <= len(raw) and len(raw) == len(n_p):
        return raw[-tail:]
    return ""


def layout_of(save_path: str, files: Sequence[str]) -> Tuple[bool, str]:
    """内容布局判定(§3.2) -> (flat, content_root_rel)

    - flat=True:  所有文件直接铺在 save_path 下(NoSubfolder/单文件平铺) —— 内容根就是
                  save_path 本身, **整目录别名一律不提供**(§3.2, D8)。
    - flat=False, rel="":  文件跨多个顶层段(混合布局) —— 无单一专属内容根, 目录别名不可用。
    - flat=False, rel=<段>: 唯一顶层子目录, 内容根 = save_path/<段>(目录别名候选)。
    """
    segs = [str(f).replace("\\", "/").strip("/") for f in files if str(f).strip()]
    if not segs:
        return True, ""
    if all("/" not in s for s in segs):
        return True, ""
    firsts = {s.split("/", 1)[0] for s in segs}
    if len(firsts) == 1:
        return False, next(iter(firsts))
    return False, ""


def content_root_of(save_path: str, files: Sequence[str]) -> str:
    """内容根路径(目录别名的作用域; 平铺/混合 = save_path 本身)"""
    _flat, rel = layout_of(save_path, files)
    return _join(save_path, rel) if rel else save_path


def _job_field(job: Any, name: str, default: Any = None) -> Any:
    """job 字段读取单点: 兼容 RelocateJob 对象与 Mapping(历史账/测试替身同形)"""
    if isinstance(job, Mapping):
        return job.get(name, default)
    return getattr(job, name, default)


def _job_form(job: Any) -> str:
    """job.plan.form 读取单点(plan 为 dict / 带 form 属性的对象 / 缺失均可)"""
    plan = _job_field(job, "plan", None)
    if isinstance(plan, Mapping):
        return str(plan.get("form") or "")
    return str(getattr(plan, "form", "") or "")


def file_alias_intersects(save_path: str, files: Sequence[str], alias_paths: Sequence[str]) -> Optional[bool]:
    """「候选种子文件清单 x job.alias_paths 交集」判据(R2 删链门 / R3 删种拦截共用谓词,
    计划 26-11-13-0448 §03 R2/R3, D4; 单点纯函数)

    文件级别名形态下, 组外种子是否真依赖/真穿链接, 由「它的文件清单落点是否撞 job 落账的
    链接路径集」精判: 相交 = True(成员身份面 / 同名跨种共享, E3 实证必判依赖), 不相交 =
    False(组外异名的数据落原盘真实目录, 不经别名 —— 两单误拦的修正面), 清单不可得 =
    None(调用侧**保守计依赖/拦**, 宁拦勿漏 —— §01 设计底线, 绝不猜「不相交」)。

    输入口径:
    - save_path: 候选种子 qB 账面 save_path(缺失/空 = 不可判 -> None);
    - files: 该种子 files API 相对路径清单(qB 风格正斜杠)。E7a/E7b 实证(报告
      26-11-13-0617): FILE_LINKS 成员与 NoSubfolder 剥根形态的 files API 名单都与磁盘
      逐项一致, 平铺形态**不带 info 根前缀** —— 本谓词直接 _join(save_path, rel) 绝对化,
      无需剥根校正; 空清单 = 取数失败形态 -> None;
    - alias_paths: job 落账的绝对链接路径集(armed 落账必非空; 空/条目全空串 = 账面异常
      -> None)。
    归一走 _norm 单点(斜杠统一 + normcase 平台折叠)后求交。纯函数不触盘、不读 qB;
    取数在调用侧(relocate_exec 走 PlanMixin._file_map 缓存单点 / qbapi 走
    TorrentRecord.files 同一惰性缓存)。!判空一律按原文(空串): _norm("") 底层 normpath
    恒返回 "." 恒真值(issue 26-11-05-0200 同款防御支), save_path 与 alias_paths 条目都
    不能拿 _norm 真值当判据(评审轮 1 修 3: 条目死过滤会让全空账混进 links 返回 False
    豁免, 违背保守契约)。
    """
    if not files or not str(save_path or "").strip():
        return None
    links = {_norm(ap) for ap in alias_paths or () if str(ap or "").strip()}
    if not links:
        return None  # 账面异常(armed 落账必非空, 空条目混入同口径): 保守, 不猜「不相交」
    for rel in files:
        if _norm(_join(save_path, str(rel))) in links:
            return True
    return False


# ---------------------------------------------------------------- 安全裁决权威: 删链门依赖

# reason_code 词表单点(机器码, 进测试断言与文案分流; 不进 state/界面文案)。
DEP_DIRECT_NO_ALIAS = "direct_no_alias"  # 直搬: 无别名即无依赖, 恒不拦
DEP_DIR_REDIRECT = "dir_redirect"  # landing 落在目录别名锚内: 真重定向, actual 有效
DEP_DIR_SCOPE_FILE = "dir_scope_file"  # 等值/兄弟面: 文件清单有文件落 scope 内 -> 真依赖
DEP_DIR_SIBLING = "dir_sibling"  # 等值面兄弟种子: 清单可得且全在 scope 外 -> 无依赖
DEP_DIR_UNRELATED = "dir_unrelated"  # 旧根外且不经别名: 无依赖
DEP_FILE_INTERSECT = "file_alias_intersect"  # 文件级: 文件清单撞 alias_paths -> 真依赖
DEP_FILE_NO_INTERSECT = "file_no_intersect"  # 文件级: 清单可得且不相交 -> 无依赖
DEP_FILES_UNAVAILABLE = "files_unavailable"  # 清单不可得: 保守计依赖(宁拦勿漏)
DEP_NO_JOB = "no_job"  # 无可判定 job: 无别名信息 -> 保守计依赖


def alias_dependency_of(
    job: Any,
    save_path: str,
    name: str,
    files: Optional[Sequence[str]] = None,
) -> dict:
    """组内身份/删链门依赖的**唯一权威**(计划 26-12-12-2211, D4): 四个判定面消费同一裁决

    输入(job 账面 + 候选落点事实) -> 输出结构化裁决 dict:
    ``{depends: bool, form: str, actual_path: Optional[str], reason_code: str}``。
    纯函数: 不触盘、不读 qB、不写 state。form ∈ {"dir", "file", "direct"}(与
    job.alias_kind 词表一致; 历史账用 plan.form 兜底); reason_code 取上方 DEP_* 单点。

    判据分层(收口的是**判据来源**, 不是合并四个面):

    1. form=direct(无别名): 恒 ``depends=False`` —— 无链可删, 无重定向; 清单不可得也
       不放宽成依赖(旧口径 direct 收尾自锁已随 0711 修法 b 退役)。
    2. form=dir(目录别名): ``anchor = job.scope or job.src``(别名真实落点)。
       - ``landing = _join(save_path, name)`` 落在 anchor 内(含等于)= **真重定向面**:
         depends=True, ``actual_path = dst 侧 scope 镜像 + rel-to-anchor``;
       - 等值/兄弟面(landing 在 anchor 外且 save_path 归一恰等 job.src): 兄弟种子
         的内容根不同, 数据落原盘不经别名 —— 清单可得且无文件落 anchor 内 =>
         depends=False(本坑第 4 踩的修正面); 任一文件落 anchor 内 => 真依赖;
         **清单不可得(None/空表)仍保守 depends=True**(宁拦勿漏);
       - 旧根外且不经别名: depends=False。
       ``actual_path`` 只在真重定向面非空 —— 落原盘的等值/兄弟面 **不显示迁移组镜像根**
       (今日 bug: 把同根兄弟种子的落点显示成另一组种子名的内容根)。
    3. form=file(逐文件链接): 走 ``file_alias_intersects`` 单点(文件清单 x alias_paths):
       相交 True / 不相交 False / 清单不可得 None => 保守 True。无目录重定向,
       ``actual_path`` 恒 None(链接目标由展示面独立取, 不冒充目录镜像根)。
    4. job 缺失/不可判定 => 保守 depends=True(宁拦勿漏), form="direct", reason=no_job。

    真值表覆盖: 布局(job.scope == job.src 平铺退化 / scope=src/<段> 嵌套) x 形态
    (dir/file/direct) x 落点关系(等值/前缀内/兄弟/无关) x 清单可得/不可得; 见
    tests/unit/test_relocate_alias_dependency.py。
    """
    if job is None:
        return {
            "depends": True,
            "form": "direct",
            "actual_path": None,
            "reason_code": DEP_NO_JOB,
        }
    kind = str(_job_field(job, "alias_kind", "") or "")
    if not kind:
        kind = to_alias_kind(_job_form(job))
    if not kind and any(str(p or "").strip() for p in (_job_field(job, "alias_paths", ()) or ())):
        # 历史账 alias_kind/plan.form 双缺但 alias_paths 非空 = 建过逐文件链(linked_job_of
        # 同款兜底), 按 file 形态保守判, 不因字段缺失静默降级成 direct 放行。
        kind = "file"
    form = kind if kind in ("dir", "file") else "direct"
    verdict = {"depends": False, "form": form, "actual_path": None, "reason_code": DEP_DIRECT_NO_ALIAS}
    if form == "direct":
        return verdict

    src = str(_job_field(job, "src", "") or "")
    dst = str(_job_field(job, "dst", "") or "")
    anchor = str(_job_field(job, "scope", "") or "") or src
    landing = _join(save_path, name)
    has_files = bool(files) and any(str(f or "").strip() for f in files)

    if form == "dir":
        if _within(anchor, landing):
            tail = _rel_under(landing, anchor) or ""
            root_rel = _rel_under(anchor, src) or ""
            verdict.update(
                {
                    "depends": True,
                    "actual_path": _join(_join(dst, root_rel), tail),
                    "reason_code": DEP_DIR_REDIRECT,
                }
            )
            return verdict
        if _norm(save_path) != _norm(src):
            verdict["reason_code"] = DEP_DIR_UNRELATED
            return verdict
        # 等值面: 只有内容根证据能证明「不经别名」才放行; 清单不可得保守计依赖。
        if not has_files:
            verdict.update({"depends": True, "reason_code": DEP_FILES_UNAVAILABLE})
            return verdict
        if any(_within(anchor, _join(save_path, str(rel))) for rel in files):
            verdict.update({"depends": True, "reason_code": DEP_DIR_SCOPE_FILE})
        else:
            verdict["reason_code"] = DEP_DIR_SIBLING
        return verdict

    # form == file: 逐文件链接无目录重定向, 只按文件清单交集判定。
    hit = file_alias_intersects(save_path, files, _job_field(job, "alias_paths", ()) or ())
    if hit is True:
        verdict.update({"depends": True, "reason_code": DEP_FILE_INTERSECT})
    elif hit is None:
        verdict.update({"depends": True, "reason_code": DEP_FILES_UNAVAILABLE})
    else:
        verdict["reason_code"] = DEP_FILE_NO_INTERSECT
    return verdict


# ---------------------------------------------------------------- 识别裁决权威: foreign 同组识别

# reason_code 词表(foreign 同组识别三态; 机器码, 进测试断言与 docstring; 不进 state/界面文案)
FSG_SAME_ROOT_NAME = "same_root_and_name"  # 内容根等值且文件名相交: 同组, 放行 D4
FSG_SIBLING_ROOT = "sibling_root"  # 候选内容根 != job.scope: 异内容根兄弟, 静默丢弃
FSG_SIBLING_FLAT = "sibling_flat"  # 同内容根(含平铺退化)但文件名无交集: 异内容兄弟, 丢弃
FSG_UNAVAILABLE = "unavailable"  # 清单/scope/plan 不可得: 保守放行 D4(不静默吞真命中)


def foreign_same_group_of(
    save_path: str,
    files: Sequence[str],
    scope: str,
    plan_files: Sequence[Any],
) -> dict:
    """foreign B1 内容根预筛的**独立同组识别权威**(issue 26-12-14-2023, 坑档第 6 踩根治)

    判的是「这颗旧路径候选种子是否属于命中 job 的迁移组」，与删链门依赖权威
    ``alias_dependency_of`` 是**两个不同语义**: 后者是安全决策(清单不可得保守计依赖,
    漏拦=误删数据), 前者是识别决策(按内容根 + 文件名精判, 保守=误告警噪音)。2211 把
    foreign 门收编去消费后者, 在 job 收官清空 alias_paths(relocate_exec.py done 写点)后
    退化成 files_unavailable → depends=True → B1 对全部兄弟种子放穿 → D4 mismatch 洪泛
    (15/26-12 两次 + 12-14 第 6 踩)。本函数把识别判据收成自己的单点, **只消费稳定账面**
    (scope + plan.files, 收官不清), 不看 job 相位、不依赖 alias_paths。

    输入 -> 输出 ``{same_group: Optional[bool], form: str, reason_code: str}``:
    - same_group=True:  同组(内容根等值且文件名相交) -> 放行进 D4 精确清单比对;
    - same_group=False: 异内容根兄弟 / 同根但文件名无交集 -> 静默丢弃(不入 notified 不告警);
    - same_group=None:  不可判定(files / scope 空, 或内容根等值但 plan 文件名空) -> 保守
      放行 D4(延续既有 D2 口径: 不把事实缺失误判成「内容根不符」, 真命中下个时机扫重试)。

    判据分层(plan_files 元素兼容 ``(name, size)`` 二元组与裸字符串, 与文件清单同形):
    1. 不可判定: save_path / scope / files 空任一 -> None(保守)。**plan 空不在此挡** ——
       内容根不等的目录兄弟不需要 plan 即可判(口径 2), 提前 None 会误放行这类兄弟。
    2. 内容根维度: ``content_root_of(save_path, files)`` 与 scope 归一恰等才继续;
       不等(目录形态兄弟, 内容根在子段) -> False(sibling_root)。
    3. 文件名维度(覆盖平铺退化 scope==src 时内容根恒等的情形): plan 文件名空 -> None
       (保守); 非空时候选相对路径集与 plan 文件名集**按 basename 求交** —— 命中
       (same_root_and_name) -> True; 无交集(sibling_flat) -> False。用 basename 而非整条
       相对路径: qB 平铺形态 files 不带 info 根前缀, plan.files 也存原名(见 _plan_files),
       且 NoSubfolder 剥根两形态一致; 归一走 _norm(fold_case=False) 词法口径(与 D4 清单
       比对的 fold_case=False 同口径, 严格同名才算交集, 避免大小写折叠把不同文件误并)。
       不相交判定必须清单可得 — 空表已在口径 1/3 挡成 None。

    纯函数: 不触盘、不读 qB、不写 state, 与 alias_dependency_of 并列互不消费。
    """
    n_sp = _norm(save_path, fold_case=False)
    n_scope = _norm(scope, fold_case=False)
    names = [str(f) for f in (files or ()) if str(f or "").strip()]
    plan_names = []
    for item in (plan_files or ()):
        if isinstance(item, (list, tuple)):
            if item:
                plan_names.append(str(item[0]))
        elif str(item or "").strip():
            plan_names.append(str(item))
    # 口径 1: save_path / scope / 候选清单空 = 内容根不可判定 -> 保守放行。注意 plan 空
    # **不在此挡** —— 内容根不等的目录兄弟不需要 plan 就能判(口径 2), 提前 return None
    # 会把这类兄弟误放行(旧 dir 兄弟守阵依赖此路)。
    if not n_sp or not n_scope or not names:
        return {"same_group": None, "form": "file", "reason_code": FSG_UNAVAILABLE}
    if _norm(content_root_of(save_path, names), fold_case=False) != n_scope:
        return {"same_group": False, "form": "dir", "reason_code": FSG_SIBLING_ROOT}
    # 口径 3: 内容根等值(含平铺退化 scope==src)—— 此时才需要 plan 文件名区分同组兄弟;
    # plan 文件名不可得 = 不可判定 -> 保守放行(不把事实缺失当异内容兄弟)。
    if not plan_names:
        return {"same_group": None, "form": "file", "reason_code": FSG_UNAVAILABLE}
    cand = {_norm(n.replace("\\", "/").rsplit("/", 1)[-1], fold_case=False) for n in names}
    want = {_norm(n.replace("\\", "/").rsplit("/", 1)[-1], fold_case=False) for n in plan_names}
    if cand & want:
        return {"same_group": True, "form": "file", "reason_code": FSG_SAME_ROOT_NAME}
    return {"same_group": False, "form": "file", "reason_code": FSG_SIBLING_FLAT}
