"""test_visual_markers_config 测试计划: WEBUI 视觉标识映射配置层(web.visual_markers, 计划 26-12-16-0230 S1;
 26-12-23-1850 D20 加可选 icon)

## 覆盖面(拍板 D6/D7/D8/D9/D11/D12/D20 + §04 S1 行)
- 缺省值与 6 项系统预置(D7/D20): 待删/特殊/在追/珍藏/暂缓/看过, 优先级序 = 列表序, 色号槽位 1~6,
  source=tag, effect=background, 专属图标 i-trash/i-spark/i-play/i-shield/i-hourglass/i-check;
  只预置定义不预建 qB tag(配置层无任何建 tag 行为); 缺省(未配置 web.visual_markers / 无 markers 键)
  与 models 默认实例一致 = 预置生成
- 显式 markers: [] = 清空(零视觉变化, 黄金法则 2 保守默认), 与「缺省」语义可区分(缺省 -> 预置, 空表 -> 空表)
- 合法配置 load_config 往返无损(多条目 / 两种 source / 各色号 / 缺 effect 回落 background / 可选 icon)
- 非法形态聚合报错一次全报(源枚举 tag|category / 值 / 名 / 色号槽位 / 效果枚举 v1 仅 background /
  icon 白名单 —— 非法含 emoji 聚合报错 / 未知键 fail-fast —— 含 priority 字段(优先级 = 列表顺序,
  零新字段, D12) / 重复 (source, value))
- 段/条目形状错误(visual_markers 非字典 / 未知段键 / markers 非列表 / 条目非字典)
- 取值域常量单源守卫(validation/sections 与 schema.fields 同一对象, is 断言)
- 图标白名单同源四皮肤 index.html 的 67 个 SVG symbol(D20, 不改 sprite), 槽位回落图标逐槽互异
- 预置表与 schema payload constants 同源(schema.VISUAL_MARKER_PRESETS 单点 = config/visual_markers.py)
- 存储往返: 清空(空列表)经 YAML 写盘再读回仍是空表(不被 _strip_none 剥掉), 不会意外回落到预置

## 测试计划(每个测试函数一条)
- test_visual_markers_default_presets_order_and_shape
- test_visual_markers_default_generation_is_presets
- test_visual_markers_valid_config_round_trip
- test_visual_markers_clear_list_is_zero_markers
- test_visual_markers_empty_sub_section_is_presets
- test_visual_markers_missing_effect_defaults_background
- test_visual_markers_invalid_fields_aggregate_errors
- test_visual_markers_unknown_keys_fail_fast
- test_visual_markers_duplicate_source_value_rejected
- test_visual_markers_shape_errors
- test_visual_markers_enum_constants_are_schema_derived
- test_visual_markers_presets_single_source
- test_visual_markers_cleared_list_round_trips_yaml
- test_visual_markers_icon_whitelist_matches_sprite
- test_visual_markers_icon_optional_and_invalid_aggregate
"""
import tempfile
from pathlib import Path

import yaml

from auto_qb.config import load_config, schema
from auto_qb.config.models import Config, VisualMarker, VisualMarkersConfig
from auto_qb.config.validation import validate_config
from auto_qb.config.validation import sections as sections_mod
from auto_qb.config.schema import fields as schema_fields

_GOOD_ENTRY = {
    "source": "tag",
    "value": "待删",
    "name": "待删",
    "color": "1",
    "effect": "background",
}


def _validate(spec, **extra_web):
    """校验 web.visual_markers 段(带 config 根节点, 与真实 YAML 同构); extra_web 可夹其它 web 键做聚合验证"""
    web = {"visual_markers": spec}
    web.update(extra_web)
    return validate_config({"config": {"web": web}})


def _write_and_load(visual_markers_spec) -> Config:
    with tempfile.TemporaryDirectory() as td:
        path = Path(td) / "config.yml"
        path.write_text(
            yaml.safe_dump({"config": {
                "web": {
                    "visual_markers": visual_markers_spec
                }
            }}, allow_unicode=True),
            encoding="utf-8",
        )
        return load_config(str(path))


def test_visual_markers_default_presets_order_and_shape():
    """D7/D20: 6 项系统预置, 优先级序 = 列表序; 色号槽位 1~6 与 D7 颜色序一一对应;
    source=tag; effect=background; 每项专属图标见 D20"""
    markers = Config().web.visual_markers.markers
    assert [(m.value, m.name, m.color, m.icon) for m in markers] == [
        ("待删", "待删", "1", "i-trash"),
        ("特殊", "特殊", "2", "i-spark"),
        ("在追", "在追", "3", "i-play"),
        ("珍藏", "珍藏", "4", "i-shield"),
        ("暂缓", "暂缓", "5", "i-hourglass"),
        ("看过", "看过", "6", "i-check"),
    ]
    assert all(m.source == "tag" and m.effect == "background" for m in markers)
    assert all(entry["effect"] in schema.VISUAL_MARKER_EFFECTS for entry in schema.VISUAL_MARKER_PRESETS)
    assert all(entry["icon"] in schema.VISUAL_MARKER_ICONS for entry in schema.VISUAL_MARKER_PRESETS)
    assert len({m.icon for m in markers}) == 6, "6 预置图标必须逐项互异(D20)"


def test_visual_markers_default_generation_is_presets():
    """预置为缺省生成: models 默认实例 / 缺键 / 无 markers 键 三路都落在同一份预置上"""
    from auto_qb.config.models import default_visual_markers

    assert VisualMarkersConfig().markers == default_visual_markers()
    assert _validate({}) == []  # 显式 {} = 无 markers 键 -> 合法, loader 回落预置
    assert _validate(None) == []  # 显式 null 整段未配置 -> 合法空过
    cfg = _write_and_load({})
    assert cfg.web.visual_markers.markers == default_visual_markers()


def test_visual_markers_valid_config_round_trip():
    """合法配置往返无损: 两种 source / 各色号 / 全部字段(含可选 icon 与缺 icon 旧条目)"""
    spec = {
        "markers":
            [
                {
                    "source": "category",
                    "value": "动画",
                    "name": "番剧",
                    "color": "3",
                    "effect": "background",
                    "icon": "i-play",
                },
                {
                    "source": "tag",
                    "value": "待删",
                    "name": "待删除",
                    "color": "1",
                    "effect": "background"
                },
            ]
    }
    assert _validate(spec) == []
    cfg = _write_and_load(spec)
    assert cfg.web.visual_markers.markers == (
        VisualMarker(source="category", value="动画", name="番剧", color="3", effect="background", icon="i-play"),
        VisualMarker(source="tag", value="待删", name="待删除", color="1", effect="background", icon=""),
    )


def test_visual_markers_clear_list_is_zero_markers():
    """清空列表 = 零视觉变化: markers: [] 合法, loader 产出空表(不是回落预置)"""
    assert _validate({"markers": []}) == []
    cfg = _write_and_load({"markers": []})
    assert cfg.web.visual_markers.markers == ()


def test_visual_markers_empty_sub_section_is_presets():
    """只写 visual_markers: {}(无 markers 键) = 未配置 markers = 预置; 与空列表语义不同"""
    assert _validate({}) == []
    assert _write_and_load({}).web.visual_markers.markers == Config().web.visual_markers.markers


def test_visual_markers_missing_effect_defaults_background():
    """D9: 旧配置缺 effect 字段自动回落 background(底色), 不是报错也不是空值

    同时钉「空串/纯空白 = 留空」同口径: 直接调 validate_config(不先 _strip_none)不得报非法,
    load_config 走完剥离后仍回落 background —— 两条入口对同一配置结论一致。
    """
    entry = dict(_GOOD_ENTRY)
    entry.pop("effect")
    assert _validate({"markers": [entry]}) == []
    cfg = _write_and_load({"markers": [entry]})
    assert cfg.web.visual_markers.markers[0].effect == "background"
    # 显式空串 / 纯空白: 与缺字段同义(回落 background), 直接校验也不报错
    for blank in ("", "   "):
        with_blank = dict(_GOOD_ENTRY, effect=blank)
        assert _validate({"markers": [with_blank]}) == [], f"effect={blank!r} 被校验误判非法"
        assert _write_and_load({"markers": [with_blank]}).web.visual_markers.markers[0].effect == "background"


def test_visual_markers_invalid_fields_aggregate_errors():
    """坏值聚合: 一条配置里的多个非法点一次全报(保存被 400 拦下, 不落盘)"""
    errs = _validate(
        {
            "markers":
                [
                    {
                        "source": "folder",
                        "value": "",
                        "name": "",
                        "color": "9",
                        "effect": "outline",
                        "icon": "i-not-a-symbol",
                    },
                    {
                        "source": "tag",
                        "value": 123,
                        "name": ["x"],
                        "color": "red",
                        "effect": "background",
                        "icon": 42,
                    },
                    {},
                    {
                        "source": "   ",
                        "value": "  ",
                        "name": "\t",
                        "color": True,
                    },
                ]
        }
    )
    joined = "\n".join(errs)
    assert "config.web.visual_markers.markers[0].source" in joined and "folder" in joined
    assert "config.web.visual_markers.markers[0].value" in joined
    assert "config.web.visual_markers.markers[0].name" in joined
    assert "config.web.visual_markers.markers[0].color" in joined and "9" in joined
    assert "config.web.visual_markers.markers[0].effect" in joined and "outline" in joined
    assert "config.web.visual_markers.markers[0].icon" in joined and "i-not-a-symbol" in joined
    # 第二项: 类型错(非字符串)直接报类型, 不静默 str() 成垃圾串; 色号非槽位; icon 非字符串
    assert "config.web.visual_markers.markers[1].value" in joined and "必须是字符串" in joined
    assert "config.web.visual_markers.markers[1].name" in joined and "必须是字符串" in joined
    assert "config.web.visual_markers.markers[1].color" in joined and "red" in joined
    assert "config.web.visual_markers.markers[1].icon" in joined and "图标非法" in joined
    # 第三项: 必填键全缺——四个必填字段逐项报「不能为空」, effect/icon 可选不报错
    for field in ("source", "value", "name", "color"):
        assert f"config.web.visual_markers.markers[2].{field}: 不能为空" in joined, (field, joined)
    assert "markers[2].effect" not in joined and "markers[2].icon" not in joined
    # 第四项: 纯空白等同空值; color=bool 即使 str(True) 也不得混进槽位
    for field in ("source", "value", "name"):
        assert f"config.web.visual_markers.markers[3].{field}: 不能为空" in joined, (field, joined)
    assert "config.web.visual_markers.markers[3].color: 色号非法" in joined
    # 只报错不抛: 返回 list
    assert isinstance(errs, list) and len(errs) >= 18


def test_visual_markers_unknown_keys_fail_fast():
    """未知键 fail-fast: 段级未知键 / 条目级未知键(含 priority —— 优先级 = 列表顺序, 零新字段, D12)"""
    errs = _validate({"markers": [dict(_GOOD_ENTRY, priority="1")], "enabled": "true"})
    joined = "\n".join(errs)
    assert "config.web.visual_markers: 未知键 ['enabled']" in joined
    assert "config.web.visual_markers.markers[0]: 未知键 ['priority']" in joined
    # 合法的 6 键一个不多一个不少(icon 可选, D20)
    assert sections_mod.KNOWN_VISUAL_MARKER_ENTRY_KEYS == {"source", "value", "name", "color", "effect", "icon"}
    assert sections_mod.KNOWN_VISUAL_MARKERS_KEYS == {"markers"}


def test_visual_markers_duplicate_source_value_rejected():
    """同一 (source, value) 重复 = 映射歧义(列表序优先级下后者永不命中), 报重复并指向先出现者

    判重按 strip 后归一(loader 也 strip): 只差首尾空白的两条同样判重复 —— 否则校验放行后
    loader 会把两条归一并成同一匹配值, 优先级契约被静默破坏。
    """
    dup = {"source": "tag", "value": "待删", "name": "另一个名", "color": "2", "effect": "background"}
    errs = _validate({"markers": [dict(_GOOD_ENTRY), dup]})
    assert any("markers[1]" in e and "markers[0]" in e and "重复" in e for e in errs), errs
    # 仅首尾空白不同 -> strip 归一后同值同源, 仍判重复
    dup_blank = {"source": "tag", "value": " 待删 ", "name": "另一个名", "color": "2", "effect": "background"}
    errs = _validate({"markers": [dict(_GOOD_ENTRY), dup_blank]})
    assert any("markers[1]" in e and "markers[0]" in e and "重复" in e for e in errs), errs
    # 同值不同源合法(category 的「待删」与 tag 的「待删」是两条不同匹配器)
    cat = {"source": "category", "value": "待删", "name": "待删", "color": "2", "effect": "background"}
    assert _validate({"markers": [dict(_GOOD_ENTRY), cat]}) == []


def test_visual_markers_shape_errors():
    """形状错误: 段非字典 / markers 非列表 / 条目非字典"""
    errs = _validate("nope")
    assert any("config.web.visual_markers: 必须是字典" in e for e in errs), errs

    errs = _validate({"markers": "nope"})
    assert any("config.web.visual_markers.markers: 必须是列表" in e for e in errs), errs

    errs = _validate({"markers": ["nope"]})
    assert any("config.web.visual_markers.markers[0]: 必须是字典" in e for e in errs), errs


def test_visual_markers_enum_constants_are_schema_derived():
    """枚举族单源: validation/sections 的取值域常量必须就是 schema.fields 的同一对象(is 断言)"""
    for name in ("VISUAL_MARKER_SOURCES", "VISUAL_MARKER_EFFECTS", "VISUAL_MARKER_COLOR_SLOTS", "VISUAL_MARKER_ICONS"):
        assert getattr(sections_mod, name) is getattr(schema_fields, name), f"sections.{name} 偏离 schema 单点"
    assert schema_fields.VISUAL_MARKER_SOURCES == ("tag", "category")
    assert schema_fields.VISUAL_MARKER_EFFECTS == ("background", )  # v1 仅「底色」
    assert schema_fields.VISUAL_MARKER_COLOR_SLOTS == ("1", "2", "3", "4", "5", "6")
    assert len(schema_fields.VISUAL_MARKER_ICONS) == 67


def test_visual_markers_presets_single_source():
    """预置表单点: config/visual_markers.py 同时喂 models 缺省与 schema payload(改一处两边同步)"""
    from auto_qb.config.visual_markers import VISUAL_MARKER_PRESETS

    assert schema.VISUAL_MARKER_PRESETS is VISUAL_MARKER_PRESETS
    assert [dict(p) for p in schema.schema_payload()["constants"]["visual_marker_presets"]] == [
        dict(p) for p in VISUAL_MARKER_PRESETS
    ]
    assert [VisualMarker(**p) for p in VISUAL_MARKER_PRESETS] == list(VisualMarkersConfig().markers)


def test_visual_markers_cleared_list_round_trips_yaml():
    """清空(显式空列表)经 YAML 落盘再读回仍是空表 —— 不被 _strip_none 剥成缺键而意外回落预置"""
    with tempfile.TemporaryDirectory() as td:
        path = Path(td) / "config.yml"
        path.write_text("config:\n  web:\n    visual_markers:\n      markers: []\n", encoding="utf-8")
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
        assert raw["config"]["web"]["visual_markers"]["markers"] == []
        cfg = load_config(str(path))
        assert cfg.web.visual_markers.markers == ()


def test_visual_markers_icon_whitelist_matches_sprite():
    """D20 白名单单点: 与四皮肤 index.html 的 67 个 SVG symbol 逐字相等, 不改 sprite、禁 emoji

    槽位回落图标逐槽互异且在白名单内; 6 项预置图标 == 槽位回落序列(旧配置不带 icon 也能
    呈现与预置一致的逐项互异图标)。
    """
    import re
    from webui_helpers import STATIC_ROOT

    allow = schema.VISUAL_MARKER_ICONS
    assert len(allow) == len(set(allow)) == 67, "图标白名单须为 67 个互异 symbol"
    assert all(re.fullmatch(r"i-[a-z0-9-]+", s) for s in allow), "白名单只认既有 i-* ASCII symbol id"
    for ui in ("atlas", "console", "flux", "prism"):
        html = (Path(STATIC_ROOT) / ui / "index.html").read_text(encoding="utf-8")
        symbols = set(re.findall(r'<symbol[^>]*\bid="(i-[a-z0-9-]+)"', html))
        assert symbols == set(allow), f"{ui} sprite symbol 集与白名单不齐(差 {symbols ^ set(allow)})"
    slots = schema.VISUAL_MARKER_SLOT_ICONS
    assert len(slots) == 6 and len(set(slots)) == 6 and set(slots) <= set(allow)
    assert slots == tuple(p["icon"] for p in schema.VISUAL_MARKER_PRESETS)


def test_visual_markers_icon_optional_and_invalid_aggregate():
    """D20 可选 icon: 缺键/空串旧配置零影响; 非法值(含 emoji/# 前缀/非白名单/非字符串)聚合报错"""
    # 旧配置不带 icon / 显式留空: 校验放行, loader 读为 "", 不改动其它字段
    for blank in (None, "", "   "):
        entry = dict(_GOOD_ENTRY)
        if blank is None:
            entry.pop("icon", None)
        else:
            entry["icon"] = blank
        assert _validate({"markers": [entry]}) == [], f"icon={blank!r} 应视为未配置"
        cfg = _write_and_load({"markers": [entry]})
        assert cfg.web.visual_markers.markers[0].icon == ""
    # 白名单内任意 symbol 合法并往返无损; 首尾空白与 loader 的 strip 归一结论一致
    ok = dict(_GOOD_ENTRY, icon="i-bolt")
    assert _validate({"markers": [ok]}) == []
    assert _write_and_load({"markers": [ok]}).web.visual_markers.markers[0].icon == "i-bolt"
    pad = dict(_GOOD_ENTRY, color=" 3 ", effect=" background ", icon=" i-bolt ")
    assert _validate({"markers": [pad]}) == [], "首尾空白的合法枚举应与 loader strip 后结论一致"
    loaded_pad = _write_and_load({"markers": [pad]}).web.visual_markers.markers[0]
    assert (loaded_pad.color, loaded_pad.effect, loaded_pad.icon) == ("3", "background", "i-bolt")
    # 非法: emoji 码点(用转义避免源码出现图形符)、带 # 前缀、非白名单、非字符串 —— 一次全报
    emoji = chr(0x1F5D1)
    bad = [
        dict(_GOOD_ENTRY, value="a", icon=emoji),
        dict(_GOOD_ENTRY, value="b", icon="#i-trash"),
        dict(_GOOD_ENTRY, value="c", icon="i-unknown"),
        dict(_GOOD_ENTRY, value="d", icon=["i-trash"]),
    ]
    errs = _validate({"markers": bad})
    joined = "\n".join(errs)
    for i in range(len(bad)):
        assert f"config.web.visual_markers.markers[{i}].icon" in joined, (i, joined)
    assert "i-unknown" in joined and "#i-trash" in joined, joined
