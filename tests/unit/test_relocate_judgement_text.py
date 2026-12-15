"""添加预检文案单点与四皮肤同源守阵(计划 26-12-12-2211 §04 text)

## 测试计划(每个测试函数一条)
- test_add_confirm_text_uses_single_source: 后端确认文案走同一常量, 绝对断言已退役
- test_sibling_seed_never_claims_alias_forever: 同根兄弟种子不弹窗, 不出现「别名永不删除」
- test_four_skins_share_add_torrent_text: D10 落点确认改结构化 warn 框后 title/「实际落点」仍全仓单点(行 name 字段), 并钉 hero/meta/chips/blocks 字段级; prism/atlas/console/flux 四皮肤都引 shared 单源, 皮肤目录无文案副本(静态扫描漂移即红)
"""
from pathlib import Path
import re

from auto_qb.core.modules import relocate_units as ru

ROOT = Path(__file__).resolve().parents[2]
STATIC = ROOT / "src" / "auto_qb" / "webui" / "static"
SKINS = ("prism", "atlas", "console", "flux")
SHARED_JS = STATIC / "shared" / "add_torrent.js"
UNITS_PY = ROOT / "src" / "auto_qb" / "core" / "modules" / "relocate_units.py"


def _job():
    return ru.RelocateJob(
        job_id="j1",
        hashes=("HA", ),
        mover="HA",
        src="R:/Download/PTing",
        dst="T:/Done",
        scope="R:/Download/PTing/Mingming",
        alias_kind="dir",
        phase=ru.PHASE_ARMED,
    )


def test_add_confirm_text_uses_single_source():
    assert "依赖清零前旧路径别名不会删除" == ru.TEXT_ADD_ALIAS_KEEP
    r = ru.evaluate_add(ru.AddFacts(save_path="R:/Download/PTing", name="Mingming", jobs=(_job(), )))
    assert r["cls"] == ru.CLS_CONFIRM
    assert ru.TEXT_ADD_ALIAS_KEEP in r["reasons"][0]["text"]
    assert r["actual_path"].endswith("/Mingming")
    source = UNITS_PY.read_text(encoding="utf-8")
    assert "旧路径别名将永不删除" not in source  # 旧绝对断言已退役
    assert source.count("TEXT_ADD_ALIAS_KEEP") >= 3  # 常量被确认文案实际消费


def test_sibling_seed_never_claims_alias_forever():
    sibling = "[SA]His Bad Thoughts Were Heard by Him 2026 1080p x265 AAC 2.0 - StageAbove"
    r = ru.evaluate_add(ru.AddFacts(save_path="R:/Download/PTing", name=sibling, jobs=(_job(), )))
    assert r["cls"] == ru.CLS_OK and r["reasons"] == [] and r["actual_path"] is None
    assert not any("别名" in note and "永不删除" in note for note in r["notes"])


def test_four_skins_share_add_torrent_text():
    js = SHARED_JS.read_text(encoding="utf-8")
    # D10(S3 §3.4): 请求路径/实际落点只留 chips.paths, 原因块只留「落点提示」行(P14)。
    assert js.count('name: "实际落点"') == 0
    assert js.count('name: "请求路径"') == 0
    assert js.count('name: "落点提示"') == 1
    assert js.count('title: "落点确认"') == 1
    # F11: 按 _dlgOpen 调用块判定不含 wide 字段(不再依赖 title 与 wide 同行相邻的脆性子串)
    _at = js.find('title: "落点确认"')
    _open = js.rfind("_dlgOpen({", 0, _at)
    assert _open >= 0, "D10 落点确认必须走 _dlgOpen"
    _blk = js[_open:]
    _end = _blk.find("});")
    assert _end >= 0, "D10 _dlgOpen 调用块未闭合"
    _blk = _blk[:_end + 3]
    assert 'tone: "warn"' in _blk and not re.search(r"(?<![\w$.])wide\s*:", _blk), \
        "D10 落点确认必须走结构化 warn 框(旧 icon:#i-warn 语义由 tone 表达; 600 宽档不传 wide)"
    assert 'hero: { kind: "name", text: name }' in js \
        and 'meta.push(`目标卷剩余 ${Math.round(r.volume_free / (1024 ** 3))} GiB`)' in js \
        and "chips: { sites: [], paths: [r.requested_path, r.actual_path].filter(Boolean) }" in js \
        and 'blocks: [{ tone: "warn", title: "原因", note: "", rows, foot: body }]' in js, \
        "D10 结构化字段缺失(主对象/卷剩余 meta/可复制路径标签/警示原因块)"
    for skin in SKINS:
        index = (STATIC / skin / "index.html").read_text(encoding="utf-8")
        assert index.count('"/shared/add_torrent.js"') == 1, skin
        local_files = list((STATIC / skin).rglob("*add_torrent*.js"))
        assert not local_files, (skin, local_files)
        for path in (STATIC / skin).rglob("*.html"):
            body = path.read_text(encoding="utf-8")
            assert '"落点确认"' not in body and '"实际落点"' not in body, (skin, path)
