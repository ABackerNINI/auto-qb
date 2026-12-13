"""组内身份/删链门依赖权威 alias_dependency_of 真值表(计划 26-12-12-2211 §04 authority)

## 测试计划(每个测试函数一条)
- test_alias_dependency_dir_nested_truth_table: 嵌套布局 x 目录别名 x 落点关系(等值/前缀内/
  兄弟/无关) x 清单可得/不可得 -> depends/form/actual_path/reason_code 全维真值
- test_alias_dependency_dir_flat_layout: 平铺布局(scope==src, 内容根退化)目录别名落点
- test_alias_dependency_file_form_truth_table: 文件级别名 x 落点关系 x 清单可得/不可得
- test_alias_dependency_direct_and_missing_job: 直搬无别名恒不依赖 + job 缺失保守依赖
- test_alias_dependency_reason_code_vocabulary: reason_code 全词表与字段契约

真值表口径(D3 判据正确优先): 兄弟种子 depends=False; 清单不可得仍保守 True;
actual_path 只在真重定向面非空(落原盘不显示迁移组镜像根)。
"""
import pytest

from auto_qb.core.modules import relocate_units as ru

SRC = "R:/Download/PTing"
DST = "T:/Done"
SCOPE = f"{SRC}/Mingming"
SIBLING = "[SA]His Bad Thoughts Were Heard by Him 2026 1080p x265 AAC 2.0 - StageAbove"


def _job(*, form="dir", scope=SCOPE, alias_paths=()):
    kind = {"dir": "dir", "file": "file", "direct": ""}[form]
    return ru.RelocateJob(
        job_id="jr-ebead437e180",
        hashes=("aaa", ),
        mover="aaa",
        src=SRC,
        dst=DST,
        scope=scope,
        alias_kind=kind,
        alias_paths=tuple(alias_paths),
        phase=ru.PHASE_ARMED,
    )


@pytest.mark.parametrize(
    "save_path,name,files,depends,reason,actual",
    [
        # 等值面 + 内容根恰是 scope: landing 落在 anchor 内 = 真重定向(actual 为 dst 侧镜像)
        (SRC, "Mingming", ["Mingming/a.mkv"], True, ru.DEP_DIR_REDIRECT, f"{DST}/Mingming"),
        # 前缀内(landing 在 anchor 内深层): 真重定向, actual 带 rel-to-anchor 尾段
        (SRC, "Mingming/Sub", ["Mingming/Sub/a.mkv"], True, ru.DEP_DIR_REDIRECT, f"{DST}/Mingming/Sub"),
        # 等值面兄弟种子 + 清单可得且全在 scope 外: 不依赖(今日误拦面), actual 恒空
        (SRC, SIBLING, [f"{SIBLING}/a.mkv"], False, ru.DEP_DIR_SIBLING, None),
        # 等值面兄弟种子 + 清单不可得: 保守计依赖(宁拦勿漏)
        (SRC, SIBLING, None, True, ru.DEP_FILES_UNAVAILABLE, None),
        (SRC, SIBLING, [], True, ru.DEP_FILES_UNAVAILABLE, None),
        # 等值面 + 混合布局(有文件落 scope 内): 真依赖
        (SRC, SIBLING, ["Mingming/a.mkv", f"{SIBLING}/b.mkv"], True, ru.DEP_DIR_SCOPE_FILE, None),
        # src 前缀内但 landing 在 anchor 外: 不经别名, 不依赖(不拼镜像根)
        (f"{SRC}/Other", "Child", ["Child/a.mkv"], False, ru.DEP_DIR_UNRELATED, None),
        # 无关路径: 不依赖
        ("Q:/Unrelated", SIBLING, [f"{SIBLING}/a.mkv"], False, ru.DEP_DIR_UNRELATED, None),
    ],
)
def test_alias_dependency_dir_nested_truth_table(save_path, name, files, depends, reason, actual):
    v = ru.alias_dependency_of(_job(), save_path, name, files)
    assert set(v) == {"depends", "form", "actual_path", "reason_code"}
    assert v["form"] == "dir"
    assert v["depends"] is depends
    assert v["reason_code"] == reason
    assert v["actual_path"] == actual


def test_alias_dependency_dir_flat_layout():
    job = _job(scope=SRC)
    # 平铺布局: scope=src, landing 就是 save_path 本身 -> 恒在锚内(真重定向, actual=dst)
    v = ru.alias_dependency_of(job, SRC, "", ["a.mkv"])
    assert v["depends"] is True
    assert v["reason_code"] == ru.DEP_DIR_REDIRECT
    assert v["actual_path"] == DST
    # 兄弟路径落旧根外: 不经别名, 不依赖
    v = ru.alias_dependency_of(job, "R:/Download/Other", SIBLING, ["a.mkv"])
    assert (v["depends"], v["reason_code"], v["actual_path"]) == (False, ru.DEP_DIR_UNRELATED, None)


@pytest.mark.parametrize(
    "name,files,depends,reason",
    [
        ("Mingming", ["Mingming/a.mkv"], True, ru.DEP_FILE_INTERSECT),
        (SIBLING, [f"{SIBLING}/a.mkv"], False, ru.DEP_FILE_NO_INTERSECT),
        (SIBLING, None, True, ru.DEP_FILES_UNAVAILABLE),
        (SIBLING, [], True, ru.DEP_FILES_UNAVAILABLE),
    ],
)
def test_alias_dependency_file_form_truth_table(name, files, depends, reason):
    job = _job(form="file", scope=SRC, alias_paths=(f"{SRC}/Mingming/a.mkv", ))
    v = ru.alias_dependency_of(job, SRC, name, files)
    assert v["form"] == "file"
    assert v["depends"] is depends
    assert v["reason_code"] == reason
    assert v["actual_path"] is None  # 逐文件链接无目录重定向, 不冒充镜像根


@pytest.mark.parametrize("files", [None, ["a.mkv"]])
def test_alias_dependency_direct_and_missing_job(files):
    v = ru.alias_dependency_of(_job(form="direct", scope=SRC), SRC, SIBLING, files)
    assert (v["depends"], v["form"], v["reason_code"], v["actual_path"]) == \
        (False, "direct", ru.DEP_DIRECT_NO_ALIAS, None)
    v = ru.alias_dependency_of(None, SRC, SIBLING, files)
    assert (v["depends"], v["reason_code"]) == (True, ru.DEP_NO_JOB)


def test_alias_dependency_reason_code_vocabulary():
    codes = (
        ru.DEP_DIRECT_NO_ALIAS,
        ru.DEP_DIR_REDIRECT,
        ru.DEP_DIR_SCOPE_FILE,
        ru.DEP_DIR_SIBLING,
        ru.DEP_DIR_UNRELATED,
        ru.DEP_FILE_INTERSECT,
        ru.DEP_FILE_NO_INTERSECT,
        ru.DEP_FILES_UNAVAILABLE,
        ru.DEP_NO_JOB,
    )
    assert len(codes) == len(set(codes))
    assert all(code and code.isascii() for code in codes)
