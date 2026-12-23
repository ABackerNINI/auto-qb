"""test_kb_pit_tags: U6 tags 步内部脚本 audit / apply 的单元测试 (计划 26-12-04-0912 §04 tags 行 / D13)。

## 测试计划(每个测试函数一条)

- test_audit_three_metrics: tmp 树上造 tbd/孤儿 tag/同类撞词各一, 断言 untagged/orphan_tags/collisions/out_of_vocab 四指标精确
- test_apply_is_idempotent: 同一 plan 连跑两次, 第二次 changed_files=0 且 YAML 字节不变; 全库已无的 drop 词按幂等 no-op
- test_apply_drops_real_plan_words_on_synthetic_corpus: F5/F10 真决策表 trigger_drops 的词落在代码构造的合成小语料上(D8: 0 复制), apply 必摘词/重放零写入/种回后仍只摘词; 真仓只读断言这些词在真实持有者上已不存在
- test_apply_keeps_real_holder_bytes_outside_arrays: D8 的补面: 决策表点名的 17 条持有者按真实字节全量复制到 tmp(引号风格与多行引号标量里的 # 正文行), 种回 drop 词再摘除后逐文件回到真仓原字节, 重放零写入
- test_apply_rejects_wrong_holder_drop: F5 红例: 单持有词与两个 id 从真仓只读取, 落盘是合成两条; drop 挂非持有者 -> ValueError(守卫判据是持有者身份, 不是语料规模)
- test_discard_winner_and_holders_match_real_data: F11 全量 discard 行 winner 必为真实持有者、候选覆盖全部持有者，且这些词在真实 YAML triggers 中已不存在
- test_promoted_tags_carry_axis_and_desc: F8 读真实决策表 53 个 tag 与真实 _tags.yaml 全量逐条校验 name/axis/desc, 保留合成词表边界
- test_specify_removes_intra_class_collision: F6 两条同持 shared 先检出 1 撞词, 具体化其中一条后撞词清零且两词不相等
- test_discard_preserves_trigger_prose: 丢弃只删 triggers 词, trigger/diagnose/fix 正文逐字不变
- test_audit_flags_out_of_vocab_tag: F9 apply 不校验词表(设计如此), 词表校验归 audit; 本用例验证 audit 检出词表外 tag
- test_apply_only_touches_tag_and_trigger_arrays: F7 除 tags/triggers 块外逐字不变(注释/键序/缩进), 抓 SafeDumper 丢注释回归

全程 tmp_path(apply 写用例落代码构造的合成小语料, 或决策表点名持有者的字节副本), 无 git 子进程, 真仓 _data
只读; tests/unit/conftest.py 的两道守阵钉死「本进程不得写真仓 _data」: 写入口绊线 + 会话级快照比对
`_real_pitfall_data_guard`(计划 26-12-19-0719 D8/D9)。
"""
from __future__ import annotations

import functools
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


@functools.lru_cache(maxsize=1)
def _real_entries() -> dict:
    """真仓 _data 全量只读加载, 模块内缓存一份(issue 26-12-21-0425 重尾): 4 条用例各自
    pt._load_entries(REAL_DATA) 一次, ruamel 往返解析 847+ 条 yaml 每次 ~2s; 真仓只读守阵
    (conftest 绊线 + 会话快照)保证测试期内容不变, 缓存返回的 (path, data) 只读消费不修改。"""
    return pt._load_entries(REAL_DATA)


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


def test_apply_drops_real_plan_words_on_synthetic_corpus(tmp_path):
    """F5/F10: 真决策表的 drop 词落在合成小语料上 (D8: 条目在代码里构造, 不从真仓复制字节)。

    判据: (a) 合成持有者上的 drop 词被 apply 物理摘除; (b) 重放零写入且字节不变;
    (c) 把词种回持有者再跑仍只摘词; (d) 真仓只读不变量 —— 真决策表点名的词在真实持有者上
    确实已不存在。
    """
    plan = _real_plan()
    picked = dict(list(plan["trigger_drops"].items())[:3])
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
    # 真仓只读不变量(只读读不算写): 真决策表点名的词在真实持有者上已不存在。
    real_loaded = _real_entries()
    for entry_id, words in plan["trigger_drops"].items():
        assert entry_id in real_loaded, entry_id
        assert not (set(words) & set(real_loaded[entry_id][1].get("triggers") or ())), entry_id


def test_apply_keeps_real_holder_bytes_outside_arrays(tmp_path):
    """D8 的补面: 合成语料是无注释的 safe_dump 产物, 这里让真仓持有者的真实字节走一遍 apply。

    决策表点名的 17 条持有者全量按字节复制到 tmp(不截前 3 条); 把各自的 drop 词种回去再 apply 摘除后,
    每个文件必须回到真仓原字节(引号风格、多行引号标量里以 # 开头的正文行等都在 tags/triggers 块之外,
    一个都不能变), 重放零写入。这 17 条没有行首列 0 的真 YAML 注释, 所以本用例钉的是「非数组面字节
    保真」, 不是注释保真。真仓只读: 只读它的字节, 不回写。
    """
    plan = _real_plan()
    drops = plan["trigger_drops"]
    assert len(drops) == 17, len(drops)
    real_loaded = _real_entries()  # 只读
    data_dir = tmp_path / "memory-bank" / "pitfalls" / "_data"
    data_dir.mkdir(parents=True)
    (data_dir / "_tags.yaml").write_bytes((REAL_DATA / "_tags.yaml").read_bytes())
    original: dict[Path, bytes] = {}
    hash_lines = 0
    for entry_id, (source, data) in real_loaded.items():
        if entry_id not in drops:
            continue
        raw = source.read_bytes()
        text_lines = raw.decode("utf-8").splitlines()
        assert not any(line.startswith("#") for line in text_lines), f"{entry_id}: 真仓出现行首注释, 本断言口径需重写"
        hash_lines += any(line.lstrip().startswith("#") for line in text_lines)
        class_dir = data_dir / str(data.get("class", ""))
        class_dir.mkdir(parents=True, exist_ok=True)
        target = class_dir / f"{entry_id}.yaml"
        target.write_bytes(raw)
        original[target] = raw
    assert len(original) == 17 and hash_lines >= 1, "复制的必须含 # 正文行(引号标量内)的真实字节, 否则本用例退化成合成语料"
    # 真计划在这 17 条上重放 -> 零写入(真仓里这些词早已摘除)
    assert pt.apply_plan(data_dir, {"trigger_drops": drops})["changed_files"] == 0
    # 种回 drop 词(经脚本自己的 ruamel 往返 dump), 再 apply 摘除 -> 逐文件回到真仓原字节
    seeded = pt._load_entries(data_dir)
    for entry_id, words in drops.items():
        path, data = seeded[entry_id]
        data["triggers"] = list(data.get("triggers") or ()) + list(words)
        path.write_text(pt._dump(data), encoding="utf-8", newline="\n")
    result = pt.apply_plan(data_dir, {"trigger_drops": drops})
    assert result["changed_files"] == len(drops), result
    assert {path: path.read_bytes() for path in original} == original
    after = pt._load_entries(data_dir)
    for entry_id, words in drops.items():
        assert not (set(words) & set(after[entry_id][1].get("triggers") or ())), entry_id
    assert pt.apply_plan(data_dir, {"trigger_drops": drops})["changed_files"] == 0


def test_apply_rejects_wrong_holder_drop(tmp_path):
    """F5 red case: drop 吊在非持有者上必须 raise, not 幂等 no-op。

    持有者身份与词从真仓只读取(不让合成词遮住真实形态), 但落盘语料是代码构造的最少两条
    (D8: 不复制真仓条目) —— 守卫判据是持有者身份, 不依赖语料规模。
    """
    real_loaded = _real_entries()  # 只读
    counts: dict[str, set[str]] = {}
    for entry_id, (_path, data) in real_loaded.items():
        for word in (data.get("triggers") or ()):
            counts.setdefault(word, set()).add(entry_id)
    live_word, holders = next((word, ids) for word, ids in counts.items() if len(ids) == 1)
    true_holder = next(iter(holders))
    wrong_holder = next(
        entry_id for entry_id, (_path, data) in real_loaded.items() if live_word not in (data.get("triggers") or ())
    )
    entries = {
        true_holder: _entry(true_holder, "kb", [live_word, "p", "q"], ["config"]),
        wrong_holder: _entry(wrong_holder, "kb", ["r", "s", "t"], ["config"]),
    }
    data_dir = _write_tree(tmp_path, entries)
    loaded = pt._load_entries(data_dir)
    assert loaded[true_holder][1]["triggers"][0] == live_word
    assert live_word not in (loaded[wrong_holder][1].get("triggers") or ())
    with pytest.raises(ValueError, match="hung on wrong holder"):
        pt.apply_plan(data_dir, {"trigger_drops": {wrong_holder: [live_word]}})


def test_discard_winner_and_holders_match_real_data():
    """F11: every discard row's winner must be a real holder and its candidates must cover them."""
    from collections import defaultdict

    plan = _real_plan()
    real_entries = _real_entries()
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
