"""test_kb_pit_tags: U6 tags 步内部脚本 audit / apply 的单元测试 (计划 26-12-04-0912 §04 tags 行 / D13)。

## 测试计划(每个测试函数一条)

- test_audit_three_metrics: tmp 树上造 tbd/孤儿 tag/同类撞词各一, 断言 untagged/orphan_tags/collisions/out_of_vocab 四指标精确
- test_apply_is_idempotent: 同一 plan 连跑两次, 第二次 changed_files=0 且 YAML 字节不变; 全库已无的 drop 词按幂等 no-op
- test_apply_drops_real_plan_words_on_tmp_copy: F5 真决策表 trigger_drops + 真 _data 中被点名的 17 条持有者复制到 tmp 后逐条 apply, 已删词留幂等说明, 仍持有词必须消失(全库复制只服务于 wrong-holder 红例, 不在这里重复付 856 份 YAML 的 IO)
- test_apply_rejects_wrong_holder_drop: F5 红例: 从真 _data 取一个单持有词与真条目 id, 只复制真持有者+一个非持有者到 tmp, drop 挂到非持有者 -> ValueError(守卫判据是持有者身份, 不是语料规模)
- test_discard_winner_and_holders_match_real_data: F11 全量 discard 行 winner 必为真实持有者、候选覆盖全部持有者，且这些词在真实 YAML triggers 中已不存在
- test_promoted_tags_carry_axis_and_desc: F8 读真实决策表 53 个 tag 与真实 _tags.yaml 全量逐条校验 name/axis/desc, 保留合成词表边界
- test_specify_removes_intra_class_collision: F6 两条同持 shared 先检出 1 撞词, 具体化其中一条后撞词清零且两词不相等
- test_discard_preserves_trigger_prose: 丢弃只删 triggers 词, trigger/diagnose/fix 正文逐字不变
- test_audit_flags_out_of_vocab_tag: F9 apply 不校验词表(设计如此), 词表校验归 audit; 本用例验证 audit 检出词表外 tag
- test_apply_only_touches_tag_and_trigger_arrays: F7 除 tags/triggers 块外逐字不变(注释/键序/缩进), 抓 SafeDumper 丢注释回归

全程 tmp_path, 无 git 子进程, 真仓 _data 仅只读复制。
"""
from __future__ import annotations

import json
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
PLAN_PATH = ROOT / "memory-bank" / "reports" / "26-12-04-1420-data-pitfall-tags-plan.json"
REAL_DATA = ROOT / "memory-bank" / "pitfalls" / "_data"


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


def _copy_real_entries(tmp_path: Path, real_entries: dict, entry_ids=None) -> Path:
    """Copy real entries (bytes) into tmp; default = the whole corpus, never touch real _data.

    A full copy keeps the wrong-holder guard honest: a drop aimed at a non-holder
    cannot be masked by removing the real holder from the tree.
    """
    data_dir = tmp_path / "memory-bank" / "pitfalls" / "_data"
    data_dir.mkdir(parents=True, exist_ok=True)
    (data_dir / "_tags.yaml").write_bytes((REAL_DATA / "_tags.yaml").read_bytes())
    for entry_id in (real_entries if entry_ids is None else entry_ids):
        path, data = real_entries[entry_id]
        class_dir = data_dir / str(data.get("class", ""))
        class_dir.mkdir(parents=True, exist_ok=True)
        (class_dir / f"{entry_id}.yaml").write_bytes(path.read_bytes())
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


def _real_plan() -> dict:
    return json.loads(PLAN_PATH.read_text(encoding="utf-8"))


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


def test_apply_drops_real_plan_words_on_tmp_copy(tmp_path):
    """F5/F10: 真决策表点名的持有者副本; re-seeded drop words must be removed by apply, replay is a no-op.

    全库 856 份 YAML 只服务于 wrong-holder 红例(见 test_apply_rejects_wrong_holder_drop):
    这里的判据是「真实 drop 词被其真实持有者持有 -> apply 必须摘除且重放零写入」,
    复制决策表点名的 17 条已足够, 不必为无关 839 条付 YAML IO。
    """
    plan = _real_plan()
    real_entries = pt._load_entries(REAL_DATA)
    data_dir = _copy_real_entries(tmp_path, real_entries, tuple(plan["trigger_drops"]))
    loaded = pt._load_entries(data_dir)
    for entry_id, words in plan["trigger_drops"].items():
        assert entry_id in loaded, entry_id
        assert not (set(words) & set(loaded[entry_id][1].get("triggers") or ())), entry_id
    # 全部 discard 已摘除 -> 真计划重放必须零写入。
    assert pt.apply_plan(data_dir, {"trigger_drops": plan["trigger_drops"]})["changed_files"] == 0
    # 把每个 drop 词重新种回它的真实持有者, 再跑 apply 必须物理摘除且只动 triggers 块。
    before_bytes = {p: p.read_bytes() for p in data_dir.rglob("*.yaml")}
    seeded: dict[str, list[str]] = {}
    for entry_id, words in plan["trigger_drops"].items():
        path, data = loaded[entry_id]
        data["triggers"] = list(data.get("triggers") or ()) + list(words)
        path.write_text(pt._dump(data), encoding="utf-8", newline="\n")
        seeded[entry_id] = list(words)
    result = pt.apply_plan(data_dir, {"trigger_drops": plan["trigger_drops"]})
    assert result["changed_files"] == len(seeded), result
    after = pt._load_entries(data_dir)
    for entry_id, words in seeded.items():
        assert not (set(words) & set(after[entry_id][1].get("triggers") or ())), entry_id
    assert {p: p.read_bytes() for p in data_dir.rglob("*.yaml")} == before_bytes


def test_apply_rejects_wrong_holder_drop(tmp_path):
    """F5 red case: 真持有者+真非持有者的两条副本; drop 挂错持有者必须 raise, not idempotent-skip.

    持有者身份从真 _data 取(不让合成词遮住真实形态), 但守卫判据不依赖语料规模:
    一个单持有词 + 一个真非持有者 id 就能把「非持有者上挂 drop」钉死。
    """
    real_entries = pt._load_entries(REAL_DATA)
    counts: dict[str, set[str]] = {}
    for entry_id, (_path, data) in real_entries.items():
        for word in (data.get("triggers") or ()):
            counts.setdefault(word, set()).add(entry_id)
    live_word, holders = next((word, ids) for word, ids in counts.items() if len(ids) == 1)
    true_holder = next(iter(holders))
    wrong_holder = next(
        entry_id for entry_id, (_path, data) in real_entries.items() if live_word not in (data.get("triggers") or ())
    )
    data_dir = _copy_real_entries(tmp_path, real_entries, (true_holder, wrong_holder))
    assert true_holder in pt._load_entries(data_dir)
    with pytest.raises(ValueError, match="hung on wrong holder"):
        pt.apply_plan(data_dir, {"trigger_drops": {wrong_holder: [live_word]}})


def test_discard_winner_and_holders_match_real_data():
    """F11: every discard row's winner must be a real holder and its candidates must cover them."""
    from collections import defaultdict

    plan = _real_plan()
    real_entries = pt._load_entries(REAL_DATA)
    current: dict[str, set[str]] = defaultdict(set)
    for entry_id, (_path, data) in real_entries.items():
        for word in (data.get("triggers") or ()):
            current[word].add(entry_id)
    # trigger_drops 是决策表对真实 _data 持有者的全量留痕; 拼上现存持有者还原决策前状态。
    original: dict[str, set[str]] = defaultdict(set)
    for word, ids in current.items():
        original[word].update(ids)
    for entry_id, words in plan["trigger_drops"].items():
        assert entry_id in real_entries, entry_id
        for word in words:
            original[word].add(entry_id)

    discards = [row for row in plan["decisions"] if row["action"] == "discard"]
    assert len(discards) == plan["meta"]["counts"]["actions"]["discard"] == 19
    for row in discards:
        word = row["word"]
        holders = original[word]
        assert holders, (row["idx"], word)
        assert row["winner"] in holders, (row["idx"], word, row["winner"], sorted(holders))
        assert holders <= {row["winner"], *row["candidates"]}, (row["idx"], word, sorted(holders))
        if len(holders) > 1:
            # 多持有者行(如 idx 1283 的 '10')候选必须逐个补全真实持有者。
            assert set(row["candidates"]) >= holders, (row["idx"], word, sorted(holders))
        assert not current[word], (row["idx"], word, sorted(current[word]))


def test_promoted_tags_carry_axis_and_desc(tmp_path):
    """F8: every promoted tag in the real plan must match the real vocabulary entry."""
    plan = _real_plan()
    real_vocab, problems = ps.parse_tag_vocab((REAL_DATA / "_tags.yaml").read_text(encoding="utf-8"))
    assert not problems
    tags = plan["tags"]
    names = [item["name"] for item in tags]
    assert len(tags) == len(set(names)) == 53
    assert plan["meta"]["counts"]["promoted_tags"] == len(tags) == len(real_vocab)
    for item in tags:
        assert item["axis"] in ps.TAG_AXES, item
        assert isinstance(item["desc"], str) and item["desc"].strip(), item
        assert item["name"] in real_vocab, item
        assert real_vocab[item["name"]]["axis"] == item["axis"], item["name"]
        assert real_vocab[item["name"]]["desc"] == item["desc"], item["name"]

    # 合成边界: 闭集 axis + 非空 desc 的词表可通过 parse_tag_vocab。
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
