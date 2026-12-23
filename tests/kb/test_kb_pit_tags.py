"""test_kb_pit_tags: U6 tags 步内部脚本 audit / apply 的单元测试 (计划 26-12-04-0912 §04 tags 行 / D13)。

## 测试计划(每个测试函数一条)

- test_audit_three_metrics: tmp 树上造 tbd/孤儿 tag/同类撞词各一, 断言 untagged/orphan_tags/collisions/out_of_vocab 四指标精确
- test_apply_is_idempotent: 同一 plan 连跑两次, 第二次 changed_files=0 且 YAML 字节不变; 全库已无的 drop 词按幂等 no-op
- test_apply_drops_synthetic_words_on_synthetic_corpus: 代码内固定 3 组合成 drop 词落在合成小语料上, apply 必摘词/重放零写入/种回后仍只摘词(不读真决策表与真库)
- test_apply_keeps_synthetic_holder_bytes_outside_arrays: 合成 YAML(单/双引号、块/折叠标量内含 # 文本、注释与键序)种回合成 drop 词再摘除后, 数组外文本逐字节复原, 重放零写入
- test_apply_rejects_wrong_holder_drop: F5 红例: 固定合成 holder-a/holder-b 与词, drop 挂非持有者 -> ValueError(守卫判据是持有者身份, 不是语料规模)
- test_promoted_tags_carry_axis_and_desc: parse_tag_vocab 红绿双验: 合法 axis+desc 通过; 非法 axis(不在 TAG_AXES)与空 desc 报 problems
- test_specify_removes_intra_class_collision: F6 两条同持 shared 先检出 1 撞词, 具体化其中一条后撞词清零且两词不相等
- test_discard_preserves_trigger_prose: 丢弃只删 triggers 词, trigger/diagnose/fix 正文逐字不变
- test_audit_flags_out_of_vocab_tag: F9 apply 不校验词表(设计如此), 词表校验归 audit; 本用例验证 audit 检出词表外 tag
- test_apply_only_touches_tag_and_trigger_arrays: F7 除 tags/triggers 块外逐字不变(注释/键序/缩进), 抓 SafeDumper 丢注释回归

全程 tmp_path(apply 写用例落代码构造的合成小语料), 无 git 子进程, 不读真仓决策表/真库 _data;
tests/kb/conftest.py 的两道守阵钉死「本进程不得写真仓 _data」: 写入口绊线 + 会话级快照比对
`_real_pitfall_data_guard`(计划 26-12-19-0719 D8/D9)。
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest
import yaml

TESTS_DIR = Path(__file__).resolve().parent
ROOT = TESTS_DIR.parent.parent
SKILL_SCRIPTS = ROOT / ".agents" / "skills" / "memory-bank" / "scripts"
if str(SKILL_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SKILL_SCRIPTS))

import pitfall_store as ps  # noqa: E402
import pitfall_tags as pt  # noqa: E402

VOCAB_TEXT = (
    "tags:\n"
    "  - name: config\n    axis: 工具\n    desc: config related\n"
    "  - name: orphan-tag\n    axis: 现象\n    desc: unused tag\n"
)


def _entry(entry_id: str, class_name: str, triggers: list[str], tags: list[str]) -> dict:
    return {
        "id": entry_id,
        "class": class_name,
        "title": f"title of {entry_id}",
        "triggers": triggers,
        "tags": tags,
        "trigger": "原文触发文本\n第二行",
        "diagnose": "原文判别",
        "fix": "原文处置",
        "guard": None,
        "no_guard_reason": "test",
        "recurrence_log": [],
        "status": "open",
    }


def _write_tree(tmp_path: Path, entries: dict[str, dict], vocab: str = VOCAB_TEXT) -> Path:
    data_dir = tmp_path / "memory-bank" / "pitfalls" / "_data"
    data_dir.mkdir(parents=True)
    (data_dir / "_tags.yaml").write_text(vocab, encoding="utf-8")
    for entry_id, data in entries.items():
        cls = data["class"]
        class_dir = data_dir / cls
        class_dir.mkdir(exist_ok=True)
        (class_dir /
         f"{entry_id}.yaml").write_text(yaml.safe_dump(data, allow_unicode=True, sort_keys=False), encoding="utf-8")
    return data_dir


def _outside_array_lines(text: str) -> list[str]:
    """Keep every line outside tags/triggers blocks verbatim; keep headers as order markers."""
    kept: list[str] = []
    in_array = False
    for line in text.splitlines():
        if line.startswith(("tags:", "triggers:")):
            kept.append(line)
            in_array = True
            continue
        if in_array and (line.startswith(" ") or not line.strip()):
            continue
        in_array = False
        kept.append(line)
    return kept


def test_audit_three_metrics(tmp_path):
    entries = {
        "a-one": _entry("a-one", "testing", ["shared-key", "x", "y"], ["tbd"]),
        "a-two": _entry("a-two", "testing", ["shared-key", "p", "q"], ["config"]),
    }
    data_dir = _write_tree(tmp_path, entries)
    result = pt.audit(data_dir)
    assert result["untagged"] == 1 and result["untagged_ids"] == ["a-one"]
    assert result["orphan_tags"] == 1 and result["orphan_tag_names"] == ["orphan-tag"]
    assert result["collisions"] == 1
    assert result["collision_keys"] == [("testing", "shared-key", ["a-one", "a-two"])]
    assert result["out_of_vocab"] == 1


def test_apply_is_idempotent(tmp_path):
    entries = {"b-one": _entry("b-one", "ops", ["old-word"], ["tbd"])}
    data_dir = _write_tree(tmp_path, entries)
    plan = {
        "entry_tags": {
            "b-one": ["config"]
        },
        "trigger_drops": {
            "b-one": ["old-word"]
        },
        "trigger_adds": {
            "b-one": ["new-word"]
        },
    }
    path = data_dir / "ops" / "b-one.yaml"
    first = pt.apply_plan(data_dir, plan)
    snapshot = path.read_bytes()
    second = pt.apply_plan(data_dir, plan)
    assert first["changed_files"] == 1 and second["changed_files"] == 0
    assert path.read_bytes() == snapshot
    assert b"\r\n" not in snapshot


def test_apply_drops_synthetic_words_on_synthetic_corpus(tmp_path):
    """F5/F10: 代码内固定 3 组合成 drop 词落在合成小语料上 (D8: 条目在代码里构造, 不读真仓)。

    判据: (a) 合成持有者上的 drop 词被 apply 物理摘除; (b) 重放零写入且字节不变;
    (c) 把词种回持有者再跑仍只摘词 -> 回到摘除态字节。
    """
    picked = {
        "kb-drop-a": ["legacy-drop-alpha", "legacy-drop-beta"],
        "kb-drop-b": ["legacy-drop-gamma"],
        "kb-drop-c": ["legacy-drop-delta", "legacy-drop-epsilon"],
    }
    entries = {
        entry_id: _entry(entry_id, "kb",
                         list(words) + ["keep-one", "keep-two"], ["config"])
        for entry_id, words in picked.items()
    }
    data_dir = _write_tree(tmp_path, entries)
    seeded = {path: path.read_bytes() for path in data_dir.rglob("*.yaml")}
    result = pt.apply_plan(data_dir, {"trigger_drops": picked})
    assert result["changed_files"] == len(picked), result
    dropped = {path: path.read_bytes() for path in data_dir.rglob("*.yaml")}
    assert dropped != seeded, "apply 必须真的改动了持有者的 triggers"
    loaded = pt._load_entries(data_dir)
    for entry_id, words in picked.items():
        assert not (set(words) & set(loaded[entry_id][1].get("triggers") or ())), entry_id
    # 已摘除的词再重放 -> 幂等零写入。
    assert pt.apply_plan(data_dir, {"trigger_drops": picked})["changed_files"] == 0
    assert {path: path.read_bytes() for path in data_dir.rglob("*.yaml")} == dropped
    # 把每个 drop 词重新种回持有者, 再跑 apply 必须只摘词 -> 回到摘除态字节。
    for entry_id, words in picked.items():
        path, data = pt._load_entries(data_dir)[entry_id]
        data["triggers"] = list(data.get("triggers") or ()) + list(words)
        path.write_text(pt._dump(data), encoding="utf-8", newline="\n")
    assert pt.apply_plan(data_dir, {"trigger_drops": picked})["changed_files"] == len(picked)
    assert {path: path.read_bytes() for path in data_dir.rglob("*.yaml")} == dropped


def test_apply_keeps_synthetic_holder_bytes_outside_arrays(tmp_path):
    """数组外字节保真: 合成 YAML 走一遍 apply, 除 tags/triggers 外逐字节不变。

    夹具显式覆盖单/双引号、块标量(``|``)与折叠标量(``>``)内含行内 ``#`` 文本、行首注释与键序;
    种回合成 drop 词再 apply 摘除后, 每个文件必须回到原字节(注释/引号风格/标量块/键序都不能变),
    重放零写入。防 SafeDumper/格式化回归。
    """
    drops = {"holder-a": ["legacy-drop-one", "legacy-drop-two"]}
    data_dir = tmp_path / "memory-bank" / "pitfalls" / "_data"
    class_dir = data_dir / "kb"
    class_dir.mkdir(parents=True)
    (data_dir / "_tags.yaml").write_text(VOCAB_TEXT, encoding="utf-8")
    original_text = (
        "# header comment: keep me\n"
        "id: holder-a\n"
        "class: kb\n"
        "# title comment\n"
        "title: 'single quoted: # not a comment'\n"
        "tags:\n"
        "  - config\n"
        "triggers:\n"
        "  - keep-one\n"
        "  - keep-two\n"
        "trigger: \"double quoted # hash\"\n"
        "diagnose: |\n"
        "  block line with # hash inside\n"
        "  second block line\n"
        "fix: >\n"
        "  folded line with # hash inside\n"
        "  next folded line\n"
        "# notes comment\n"
        "notes: 'it''s # fine'\n"
        "guard: null\n"
        "no_guard_reason: test\n"
        "recurrence_log: []\n"
        "status: open\n"
    )
    for token in ("'single quoted", '"double quoted', "|\n", ">\n", "# header comment", "# hash inside"):
        assert token in original_text, token
    path = class_dir / "holder-a.yaml"
    path.write_bytes(original_text.encode("utf-8"))
    # 原计划重放 -> 零写入(词本就不在)
    assert pt.apply_plan(data_dir, {"trigger_drops": drops})["changed_files"] == 0
    assert path.read_bytes() == original_text.encode("utf-8")
    # 种回 drop 词(经脚本自己的 ruamel 往返 dump), 再 apply 摘除 -> 逐字节回到原字节
    seeded = pt._load_entries(data_dir)
    for entry_id, words in drops.items():
        target, data = seeded[entry_id]
        data["triggers"] = list(data.get("triggers") or ()) + list(words)
        target.write_text(pt._dump(data), encoding="utf-8", newline="\n")
    result = pt.apply_plan(data_dir, {"trigger_drops": drops})
    assert result["changed_files"] == len(drops), result
    assert path.read_bytes() == original_text.encode("utf-8")
    after = pt._load_entries(data_dir)
    for entry_id, words in drops.items():
        assert not (set(words) & set(after[entry_id][1].get("triggers") or ())), entry_id
    assert pt.apply_plan(data_dir, {"trigger_drops": drops})["changed_files"] == 0


def test_apply_rejects_wrong_holder_drop(tmp_path):
    """F5 red case: drop 吊在非持有者上必须 raise, not 幂等 no-op。

    用固定合成 id 与词构造两条语料(D8: 不读真仓) —— 守卫判据是持有者身份, 不依赖语料规模。
    """
    live_word = "unique-word"
    entries = {
        "holder-a": _entry("holder-a", "kb", [live_word, "p", "q"], ["config"]),
        "holder-b": _entry("holder-b", "kb", ["r", "s", "t"], ["config"]),
    }
    data_dir = _write_tree(tmp_path, entries)
    loaded = pt._load_entries(data_dir)
    assert loaded["holder-a"][1]["triggers"][0] == live_word
    assert live_word not in (loaded["holder-b"][1].get("triggers") or ())
    with pytest.raises(ValueError, match="hung on wrong holder"):
        pt.apply_plan(data_dir, {"trigger_drops": {"holder-b": [live_word]}})


def test_promoted_tags_carry_axis_and_desc():
    """词表 axis/desc 契约红绿双验 (不读真决策表与真库)。

    绿: 闭集 axis + 非空 desc 的词表通过 parse_tag_vocab。
    红: 非法 axis (不在 ps.TAG_AXES) 报 problems; 空 desc 报 problems 且该 tag 不入词表。
    """
    spec = [
        {
            "name": "line-ending",
            "axis": "现象",
            "desc": "CRLF/LF 行尾差异"
        },
        {
            "name": "playwright",
            "axis": "工具",
            "desc": "Playwright 浏览器自动化"
        },
    ]
    for item in spec:
        assert item["axis"] in ps.TAG_AXES
        assert isinstance(item["desc"], str) and item["desc"].strip()
    vocab_text = "tags:\n" + "".join(
        f"  - name: {i['name']}\n    axis: {i['axis']}\n    desc: \"{i['desc']}\"\n" for i in spec
    )
    vocab, problems = ps.parse_tag_vocab(vocab_text)
    assert not problems and set(vocab) == {"line-ending", "playwright"}

    # 红验 1: axis 不在 TAG_AXES -> 必须报 problems。
    bad_axis_text = "tags:\n  - name: ghost-tag\n    axis: 非法轴\n    desc: bad axis\n"
    _bad_vocab, bad_axis_problems = ps.parse_tag_vocab(bad_axis_text)
    assert any("axis" in p for p in bad_axis_problems), bad_axis_problems

    # 红验 2: 空 desc -> 必须报 problems 且该 tag 不入词表。
    empty_desc_text = "tags:\n  - name: hollow-tag\n    axis: 现象\n    desc: '  '\n"
    empty_vocab, empty_desc_problems = ps.parse_tag_vocab(empty_desc_text)
    assert any("desc" in p for p in empty_desc_problems), empty_desc_problems
    assert "hollow-tag" not in empty_vocab


def test_specify_removes_intra_class_collision(tmp_path):
    entries = {
        "c-one": _entry("c-one", "kb", ["shared", "a", "b"], ["config"]),
        "c-two": _entry("c-two", "kb", ["shared", "p", "q"], ["config"]),
    }
    data_dir = _write_tree(tmp_path, entries)
    before = pt.audit(data_dir)
    assert before["collisions"] == 1, before["collision_keys"]
    assert before["collision_keys"] == [("kb", "shared", ["c-one", "c-two"])]
    plan = {
        "trigger_drops": {
            "c-two": ["shared"]
        },
        "trigger_adds": {
            "c-two": ["shared@c-two"]
        },
    }
    pt.apply_plan(data_dir, plan)
    after = pt.audit(data_dir)
    assert after["collisions"] == 0, after["collision_keys"]
    one = yaml.safe_load((data_dir / "kb" / "c-one.yaml").read_text(encoding="utf-8"))
    two = yaml.safe_load((data_dir / "kb" / "c-two.yaml").read_text(encoding="utf-8"))
    assert one["triggers"][0] == "shared"
    assert two["triggers"][-1] == "shared@c-two"
    assert one["triggers"][0] != two["triggers"][-1]


def test_discard_preserves_trigger_prose(tmp_path):
    entries = {"d-one": _entry("d-one", "docs", ["000", "alpha", "beta"], ["config"])}
    data_dir = _write_tree(tmp_path, entries)
    path = data_dir / "docs" / "d-one.yaml"
    before = yaml.safe_load(path.read_text(encoding="utf-8"))
    plan = {"trigger_drops": {"d-one": ["000"]}}
    pt.apply_plan(data_dir, plan)
    after = yaml.safe_load(path.read_text(encoding="utf-8"))
    assert "000" not in after["triggers"] and len(after["triggers"]) == 2
    for field in ("trigger", "diagnose", "fix", "title", "guard", "status", "no_guard_reason"):
        assert after[field] == before[field], field


def test_audit_flags_out_of_vocab_tag(tmp_path):
    """apply 不校验词表(设计如此); 词表校验由 audit 负责, 本用例只验证 audit 检出。"""
    entries = {"e-one": _entry("e-one", "git", ["a", "b", "c"], ["config"])}
    data_dir = _write_tree(tmp_path, entries)
    assert pt.audit(data_dir)["out_of_vocab"] == 0
    pt.apply_plan(data_dir, {"entry_tags": {"e-one": ["ghost-tag"]}})
    result = pt.audit(data_dir)
    assert result["out_of_vocab"] == 1 and result["untagged"] == 1
    assert "ghost-tag" in yaml.safe_load((data_dir / "git" / "e-one.yaml").read_text(encoding="utf-8"))["tags"]


def test_apply_only_touches_tag_and_trigger_arrays(tmp_path):
    """F7: comments/key order/indentation outside tags/triggers must survive byte-for-byte."""
    data_dir = tmp_path / "memory-bank" / "pitfalls" / "_data"
    class_dir = data_dir / "web-ui"
    class_dir.mkdir(parents=True)
    path = class_dir / "g-one.yaml"
    before_text = (
        "# keep me: header\n"
        "id: g-one\n"
        "# keep me: class\n"
        "class: roundtrip\n"
        "# keep me: title\n"
        "title: title of g-one\n"
        "tags:\n"
        "  - tbd\n"
        "triggers:\n"
        "  - a\n"
        "  - b\n"
        "  - c\n"
        "trigger: original trigger\n"
        "diagnose: original diagnose\n"
        "fix: original fix\n"
        "status: open\n"
    )
    path.write_text(before_text, encoding="utf-8", newline="\n")
    plan = {
        "entry_tags": {
            "g-one": ["config"]
        },
        "trigger_drops": {
            "g-one": ["b"]
        },
        "trigger_adds": {
            "g-one": ["b@g-one"]
        },
    }
    pt.apply_plan(data_dir, plan)
    after_text = path.read_text(encoding="utf-8")
    assert _outside_array_lines(after_text) == _outside_array_lines(before_text)
    lines = after_text.splitlines()
    for comment in ("# keep me: header", "# keep me: class", "# keep me: title"):
        assert comment in lines
    assert "  - config" in lines and "  - b@g-one" in lines
    data = yaml.safe_load(after_text)
    assert data["tags"] == ["config"]
    assert data["triggers"] == ["a", "c", "b@g-one"]
