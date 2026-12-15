"""判据单点化守阵: 静态禁令 + 行为守阵 + 今日场景(计划 26-12-12-2211 §04 gate)

## 测试计划(每个测试函数一条)
- test_no_bare_save_path_identity_outside_authority: AST 扫四个面, 裸 save_path 等值/前缀
  判据一律红, 白名单逐条带理由; 权威函数自身显式登记
- test_behavior_guard_faces_share_verdict: 四面对同一兄弟输入得同一 depends=False 结论
- test_today_scenario_sibling_add_never_prompts: armed / jr-ebead437e180 类布局 / 旧根
  R:/Download/PTing 添加同根兄弟种子 -> 不弹确认、落点不串到另一组种子名
- test_same_save_path_sibling_does_not_shadow_real_dependency: 同 save_path 多记录, 兄弟种子
  排在真依赖种子前 -> 候选面只做几何预筛, 消费侧逐记录用自身清单裁决, 真依赖不被连累漏拦
- test_reexport_is_same_object_not_copy: units 再导出的两判据与常量是 judge 同一对象(非复制)
- test_judge_helpers_match_units_verbatim: judge 自持的九个 helper 副本与 units 逐字一致, 漂移即红
"""
import ast
import inspect
import re
from pathlib import Path

from auto_qb.core.modules import relocate_judge as rj
from auto_qb.core.modules import relocate_units as ru
from auto_qb.core.modules.relocate_foreign import ForeignHit, ForeignMixin
from relocate_exec_support import _bare_mod, _job

ROOT = Path(__file__).resolve().parents[2]
SRC_DIR = ROOT / "src" / "auto_qb" / "core" / "modules"
SIBLING = "[SA]His Bad Thoughts Were Heard by Him 2026 1080p x265 AAC 2.0 - StageAbove"
OLD_ROOT = "R:/Download/PTing"
OTHER_GROUP = "明明是来当卧底…SKIT"  # 迁移组自己的内容根名(今日误展示对象)

# 被扫的判定面与权威自身; 白名单键 = 函数内可命中的源码片段(逐条带理由)。
FACES = {
    "evaluate_add":
        (
            "relocate_units.py", {
                "_norm(facts.save_path) != _norm(job.src) or not _within(job.scope, landing)":
                    "moved 相位别名作用域入口预筛: 仅决定进入哪段文案, 结论由权威与 hit_redirect 给出",
                "under_alias_root(facts.save_path, (job.src, )) is None":
                    "文件级/直搬分支的取数前置门: 不在旧根面即不进该形态分支, 非组内身份结论",
                "under_alias_root(facts.save_path, (job.src, )) is not None":
                    "direct 告知性 notes 面: 只写提示不弹窗, 不构成依赖判据",
            }
        ),
    "chain_gate_hits":
        (
            "relocate_units.py", {
                "under_alias_root(sp, (root, )) is not None": "便宜候选面: scope 前缀预筛, 最终 verdict 在消费侧重算(候选/消费分层保留)",
                "if eq and _norm(sp) == eq": "等值面候选: 传 job 时已先问权威, job=None 是 qbapi D16 旧调用面零行为差",
            }
        ),
    "_chain_gate_deps":
        (
            "relocate_exec.py", {
                "geo_hit = ru.under_alias_root(sp, (anchor, )) is not None": "只用来跳过无谓文件表取数(目录级前缀面), depends 仍由同一权威裁决",
            }
        ),
    "_foreign_gate_pass": ("relocate_foreign.py", {}),
    "foreign_gate_passes":
        (
            "relocate_units.py", {
                "_norm(content_root_of(save_path, files)) == _norm(scope)":
                    "job=None 旧调用面零行为差; 比对锚是内容根不是 save_path, 传 job 时走权威",
            }
        ),
    "alias_dependency_of":
        (
            "relocate_judge.py", {  # 方案一地基二(批次 B): 权威已搬到 judge 单点
                "if _norm(save_path) != _norm(src)":
                    "权威自身: 判据单点, 四个面只消费它的结构化裁决",
                "if _within(anchor, landing)":
                    "权威自身: landing 落内容根锚 = 真重定向面",
                "if any(_within(anchor, _join(save_path, str(rel))) for rel in files)":
                    "权威自身: 文件清单落作用域精判(兄弟种子豁免/混合布局保留)",
            }
        ),
}


def _face_source(filename, func):
    source = (SRC_DIR / filename).read_text(encoding="utf-8")
    tree = ast.parse(source)
    node = next(
        (n for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name == func), None
    )
    assert node is not None, (filename, func)
    lines = source.splitlines()
    hits = []
    for child in ast.walk(node):
        if not isinstance(child, (ast.Compare, ast.Call)):
            continue
        line = lines[child.lineno - 1].strip()
        if (
            "save_path" not in line and "sp," not in line and "sp)" not in line and " sp " not in line
        ) or "..." in line:
            continue
        if not (
            any(t in line for t in ("under_alias_root(", "_within(")) or
            ("_norm(" in line and (" == " in line or " != " in line))
        ):
            continue
        hits.append(line)
    return hits


def test_no_bare_save_path_identity_outside_authority():
    for func, (filename, allowed) in FACES.items():
        hits = _face_source(filename, func)
        for line in hits:
            assert any(token in line for token in allowed), (func, line)
        if func == "alias_dependency_of":
            continue  # 权威自身的几何面不都带 save_path 字面, 不做逐条过期检查
        for token in allowed:
            assert any(token in line for line in hits), (func, token, "白名单条目已过期")


def test_behavior_guard_faces_share_verdict(tmp_path):
    job = _today_job()
    verdict = ru.alias_dependency_of(job, OLD_ROOT, SIBLING, [f"{SIBLING}/a.mkv"])
    assert (verdict["depends"], verdict["reason_code"]) == (False, ru.DEP_DIR_SIBLING)
    add = ru.evaluate_add(ru.AddFacts(save_path=OLD_ROOT, name=SIBLING, jobs=(job, )))
    assert (add["cls"], add["actual_path"]) == (ru.CLS_OK, None)
    hits = ru.chain_gate_hits(
        [OLD_ROOT],
        job.scope,
        equal_root=job.src,
        files_of=lambda _sp: [f"{SIBLING}/a.mkv"],
        job=job,
    )
    assert hits == ()
    view = {"src": job.src, "scope": job.scope, "dst": job.dst, "alias_kind": "dir"}
    assert ru.foreign_gate_passes(OLD_ROOT, [f"{SIBLING}/a.mkv"], job.scope, job=view) is False

    class Harness(ForeignMixin):
        def get_job(self, _job_id):
            return job

    h = Harness()
    h._ctx = type("Ctx", (), {"api": type("Api", (), {"client": object()})()})()
    h._file_map = lambda _rec, _client: {f"{SIBLING}/a.mkv": 1}
    hit = ForeignHit(
        hash="HZ",
        save_path=OLD_ROOT,
        scenario="A",
        job_id=job.job_id,
        phase=job.phase,
        old_root=OLD_ROOT,
        location=job.dst,
    )
    assert h._foreign_gate_pass(type("Rec", (), {"save_path": OLD_ROOT})(), hit) is False
    mod = _bare_mod(
        store=type("Store", (), {"by_hash": {
            "HZ": type("Rec", (), {
                "hash": "HZ",
                "save_path": OLD_ROOT
            })()
        }})(),
        api=type("Api", (), {"client": object()})(),
        data_dir=str(tmp_path),
    )
    mod._file_map = lambda _rec, _client: {f"{SIBLING}/a.mkv": 1}
    assert mod._chain_gate_deps(job) == []


def _today_job():
    return _job(
        job_id="jr-ebead437e180",
        phase=ru.PHASE_ARMED,
        hashes=("HA", "HB"),
        src=OLD_ROOT,
        dst="T:/Done",
        scope=f"{OLD_ROOT}/{OTHER_GROUP}",
        alias_kind="dir",
        alias_paths=(f"{OLD_ROOT}/{OTHER_GROUP}/link", ),
    )


def test_today_scenario_sibling_add_never_prompts():
    job = _today_job()
    verdict = ru.alias_dependency_of(job, OLD_ROOT, SIBLING, [f"{SIBLING}/a.mkv"])
    assert verdict["depends"] is False and verdict["actual_path"] is None
    r = ru.evaluate_add(ru.AddFacts(save_path=OLD_ROOT, name=SIBLING, jobs=(job, )))
    assert r["cls"] == ru.CLS_OK and r["reasons"] == []
    assert r["actual_path"] is None
    assert OTHER_GROUP not in str(r), "落点串到了另一组种子名"


def test_same_save_path_sibling_does_not_shadow_real_dependency(tmp_path):
    """评审回归: 候选面若按首条记录的清单判 depends, 同 save_path 的兄弟种子会把
    真依赖种子一起顶出 hits(消费侧 continue 挡住逐记录精判) —— 删链门漏拦风险。"""
    job = _today_job()
    sibling = type("Rec", (), {"hash": "HZ", "save_path": OLD_ROOT, "log_repr": "HZ"})()
    real = type("Rec", (), {"hash": "HY", "save_path": OLD_ROOT, "log_repr": "HY"})()
    mod = _bare_mod(
        store=type("Store", (), {"by_hash": {
            "HZ": sibling,
            "HY": real
        }})(),
        api=type("Api", (), {"client": object()})(),
        data_dir=str(tmp_path),
    )
    own_files = {
        "HZ": {
            f"{SIBLING}/a.mkv": 1
        },  # 兄弟种子: 清单全在 scope 外
        "HY": {
            f"{OTHER_GROUP}/a.mkv": 1
        },  # 真依赖: 文件落 scope 内
    }
    mod._file_map = lambda rec, _client: own_files[rec.hash]
    deps = mod._chain_gate_deps(job)
    assert ("HY", OLD_ROOT) in deps, "真依赖种子被同 save_path 的兄弟种子连累漏拦"
    assert ("HZ", OLD_ROOT) not in deps, "兄弟种子仍被判成依赖"


def test_reexport_is_same_object_not_copy():
    """批次B 评审 F2: re-export 是同一函数对象(非复制)是本批核心不变量 —— 旧 import
    路径 ru.* 与新权威 rj.* 必须是同一个对象; reason_code 常量同理同一对象。
    """
    assert ru.alias_dependency_of is rj.alias_dependency_of
    assert ru.foreign_same_group_of is rj.foreign_same_group_of
    for name in (
        "DEP_DIRECT_NO_ALIAS", "DEP_DIR_REDIRECT", "DEP_DIR_SCOPE_FILE", "DEP_DIR_SIBLING", "DEP_DIR_UNRELATED",
        "DEP_FILE_INTERSECT", "DEP_FILE_NO_INTERSECT", "DEP_FILES_UNAVAILABLE", "DEP_NO_JOB", "FSG_SAME_ROOT_NAME",
        "FSG_SIBLING_ROOT", "FSG_SIBLING_FLAT", "FSG_UNAVAILABLE"
    ):
        assert getattr(ru, name) is getattr(rj, name), name


# judge 自持的 9 个纯 helper 与 units 同名 helper 一一对应(逐字复制自 units; 方案一
# 地基二/批次 B)。对应关系: judge._norm/_join/_within/_rel_under/layout_of/
# content_root_of/_job_field/_job_form/file_alias_intersects <-> units 同名函数。
# 它们不通过 import 共享(避免循环 import 与接口守阵 P2), 故需静态对拍锁定防静默分叉。
JUDGE_HELPERS = (
    "_norm",
    "_join",
    "_within",
    "_rel_under",
    "layout_of",
    "content_root_of",
    "_job_field",
    "_job_form",
    "file_alias_intersects",
)


def _norm_src(src: str) -> str:
    """源码规范化: 压空白, 使逐字比对不受缩进/换行形态影响(正文 token 仍逐字钉住)。"""
    return re.sub(r"\s+", " ", src).strip()


def test_judge_helpers_match_units_verbatim():
    """评审 F1+F3: judge 自持 helper 副本与 units 同名 helper 源码逐字对拍 —— 日后
    units 改 helper 而 judge 漏改即红, 防两份纯函数静默分叉。"""
    for name in JUDGE_HELPERS:
        j_src = _norm_src(inspect.getsource(getattr(rj, name)))
        u_src = _norm_src(inspect.getsource(getattr(ru, name)))
        assert j_src == u_src, f"{name}: judge 副本与 units 已分叉"
