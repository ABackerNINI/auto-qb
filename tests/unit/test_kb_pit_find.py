"""kb.find (U5) 的单元测试: 计划 26-12-04-0912 section 3.3 / section 04 find 行。

真仓 `_data` 只读: 会话级模板只建一次索引, 每个用例从模板硬链接 YAML + 复制 db 到 tmp,
不在真仓建 db。判据是检索/输出形态, 不是 FTS 重建速度(重建计时归 test_kb_pit_index 的 perf 用例)。
所有写操作 (索引 / _misses.jsonl) 一律落 tmp; 不起 git 子进程 (sidefx 只允许 node)。
10 条真实现象句 -> 期望 id 的验收清单见 REAL_PHENOMENA, 覆盖全部 7 类。

## 测试计划(每个测试函数一条)

- test_ten_real_phenomena_hit_expected_entries: 10 条真实现象句逐条命中正确条目, 覆盖 7 类且每条命中数 <= 5
- test_two_char_words_hit: 二字词「卡片」「空隙」真仓命中且 classic-row-fit-content-grid 进 top-N
- test_ascii_typo_tmpdri_hits: ASCII 错拼 tmpdri 命中与正确拼写同一批条目
- test_wrong_class_falls_back_with_hint: 错类查询回退全库且输出含显式提示行, 回退有命中不写 _misses.jsonl
- test_single_hit_prints_full_text: 单命中打印全文(触发/判别/处置/守阵/复发)
- test_real_corpus_single_hit_prints_full_text: 真仓 856 条上经 pf.main 走单命中全文分支, 五字段标签齐
- test_multi_hit_prints_list_without_bodies: 多命中只给列表且正文 diagnose/fix 不出现
- test_empty_result_logs_miss_once: 空结果追加 _misses.jsonl 一条(词/类/UTC+8 时间)且不覆盖既有记录
- test_zero_hit_message_reflects_miss_logged: 0 命中提示依 miss_logged 区分已记入/未记入
- test_classes_lists_seven_classes_and_856: --classes 输出 7 类且条目数合计 == 856
- test_tag_filter_only_returns_tagged: --tag 只返回带该 tag 的条目
- test_guard_none_filter_only_returns_unguarded: --guard none 只返回无守阵条目
- test_recur_min_boundary: --recur-min 1 边界(0 条不进 / 1 条进)
- test_invalid_invocations_do_not_touch_index: 四条 rc=1 参数校验分支逐条断言 stderr 且不建 _index.db
"""
from __future__ import annotations

import contextlib
import json
import os
import shutil
import sys
from pathlib import Path

import pytest
import yaml

TESTS_DIR = Path(__file__).resolve().parent
ROOT = TESTS_DIR.parent.parent
SKILL_SCRIPTS = ROOT / ".agents" / "skills" / "memory-bank" / "scripts"
if str(SKILL_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SKILL_SCRIPTS))

import pitfall_find as pf  # noqa: E402
import pitfall_index as pi  # noqa: E402
import pitfall_store as ps  # noqa: E402

REAL_DATA = ROOT / "memory-bank" / "pitfalls" / "_data"

# 验收清单: (类, 现象句原文, 期望 id)。覆盖 7 类: git/web-ui/backend/testing/ops/kb/docs。
REAL_PHENOMENA: tuple[tuple[str, str, str], ...] = (
    ("git", "同一文件在一条消息里多次 Edit 会互相覆盖", "editing-traps-edit"),
    ("git", "修复被落到非工作区 clone", "cross-clone-absolute-path"),
    ("web-ui", "祖先 overflow hidden 裁后代 box-shadow 外发光", "ancestor-overflow-clips-descendant-glow"),
    ("web-ui", "scrollY 无故跳变", "browser-scroll-anchoring"),
    ("backend", "psutil 的 Windows 网卡全集", "backend-gtm-sampler"),
    ("backend", "建符号链接失败 拿到 1314 直接按「请提权」给用户文案", "alias-links-winerror-1314"),
    ("testing", "带圈数字 撞 ASCII 符号守卫", "ascii-circled-digits-py-comments"),
    ("ops", "通知太多 弹窗 告警疲劳", "alert-levels"),
    ("kb", "字符数对不上 字节 vs 字符", "cap-counting-cap-common-char-count-read-text"),
    ("docs", "指针里的「引文」被顺手压了空格", "anchor-quote"),
)


def _entry(
    entry_id: str,
    class_name: str,
    *,
    title: str = "sample title",
    triggers: tuple[str, ...] = ("t1", "t2", "t3"),
    tags: tuple[str, ...] = ("tbd", ),
    trigger: str = "plain trigger",
    diagnose: str = "plain diagnose",
    fix: str = "plain fix",
    guard: str | None = "tests/unit/test_x.py::test_y",
    recurrences: int = 0,
) -> dict:
    data = {
        "id": entry_id,
        "class": class_name,
        "title": title,
        "triggers": list(triggers),
        "tags": list(tags),
        "trigger": trigger,
        "diagnose": diagnose,
        "fix": fix,
        "guard": guard,
        "status": "open",
    }
    if guard is None:
        data["no_guard_reason"] = "no dedicated guard test"
    if recurrences:
        data["recurrence_log"] = [{"date": "2026-12-04", "why": f"repeat {i}"} for i in range(recurrences)]
    return data


def _make_repo(tmp_path: Path, entries: list[dict], tag_names: tuple[str, ...] = ("tbd", "config")) -> Path:
    """Build a minimal fake repo under tmp_path; never touches the real _data tree."""
    data_dir = pi.data_dir_of(tmp_path)
    for entry in entries:
        class_dir = data_dir / entry["class"]
        class_dir.mkdir(parents=True, exist_ok=True)
        (class_dir / f"{entry['id']}.yaml"
        ).write_text(yaml.safe_dump(entry, allow_unicode=True, sort_keys=False), encoding="utf-8")
    vocab = {"tags": [{"name": name, "axis": "工具", "desc": "sample"} for name in tag_names]}
    data_dir.mkdir(parents=True, exist_ok=True)
    (data_dir / "_tags.yaml").write_text(yaml.safe_dump(vocab, allow_unicode=True, sort_keys=False), encoding="utf-8")
    return tmp_path


@pytest.fixture(scope="session")
def _real_index_template(tmp_path_factory):
    """会话级真仓索引模板: 856 条 YAML 只读复制一次 + 一次 FTS 建索引。"""
    root = tmp_path_factory.mktemp("kb-pit-real-template")
    shutil.copytree(REAL_DATA, pi.data_dir_of(root), ignore=shutil.ignore_patterns("*index.db"))
    conn = pi.ensure_index(root, force=True)
    conn.close()
    return root


def _real_repo(tmp_path: Path, template: Path) -> Path:
    """从模板硬链接真仓 YAML + 独立复制 db; 每用例独立 tmp, 不重复建索引。"""
    src = pi.data_dir_of(template)
    dst = pi.data_dir_of(tmp_path)

    def _link_yaml_copy_db(src_file, dst_file):
        if Path(src_file).name == "_index.db":
            shutil.copy2(src_file, dst_file)  # db 必须独立, 用例会改 meta / 写 misses
        else:
            os.link(src_file, dst_file)  # YAML 只读, 硬链接免 856 份内容复制

    shutil.copytree(
        src,
        dst,
        ignore=shutil.ignore_patterns("_misses.jsonl", "*index.db-wal", "*index.db-shm"),
        copy_function=_link_yaml_copy_db,
    )
    # 模板里已建好的 db 单独拷(上面的 ignore 把它排除了)
    shutil.copy2(src / "_index.db", dst / "_index.db")
    return tmp_path


# --------------------------------------------------------------------------- retrieval quality


def test_ten_real_phenomena_hit_expected_entries(tmp_path, _real_index_template):
    root = _real_repo(tmp_path, _real_index_template)
    covered: set[str] = set()
    with contextlib.closing(pi.ensure_index(root)) as conn:
        for class_name, sentence, expected in REAL_PHENOMENA:
            result = pf.execute_find(root, sentence, class_name=class_name, conn=conn)
            assert result.hits, (class_name, sentence, "zero hits")
            assert result.hits[0].id == expected, (
                class_name, sentence, expected, [(h.id, h.score) for h in result.hits[:3]]
            )
            assert len(result.hits) <= 5, (class_name, sentence, len(result.hits))
            covered.add(class_name)
    assert len(REAL_PHENOMENA) == 10
    assert covered == set(ps.CLASSES), covered


def test_two_char_words_hit(tmp_path, _real_index_template):
    root = _real_repo(tmp_path, _real_index_template)
    with contextlib.closing(pi.ensure_index(root)) as conn:
        for word in ("卡片", "空隙"):
            result = pf.execute_find(root, word, class_name="web-ui", conn=conn)
            assert result.hits, word
            # 二字词不是"任意命中"就算过: 映射到真仓具体条目 (F3)
            assert "classic-row-fit-content-grid" in {h.id
                                                      for h in result.hits[:5]
                                                     }, (word, [h.id for h in result.hits[:5]])


def test_ascii_typo_tmpdri_hits(tmp_path, _real_index_template):
    root = _real_repo(tmp_path, _real_index_template)
    with contextlib.closing(pi.ensure_index(root)) as conn:
        right = pf.execute_find(root, "tmpdir", class_name="testing", conn=conn)
        typo = pf.execute_find(root, "tmpdri", class_name="testing", conn=conn)
    assert right.hits and typo.hits
    assert {h.id for h in right.hits} == {h.id for h in typo.hits}
    assert "tmpdir" in {h.id for h in typo.hits}


def test_wrong_class_falls_back_with_hint(tmp_path, capsys, _real_index_template):
    root = _real_repo(tmp_path, _real_index_template)
    misses = pi.data_dir_of(root) / "_misses.jsonl"
    before = misses.read_text(encoding="utf-8") if misses.exists() else ""
    assert pf.main(["--root", str(root), "git", "psutil"]) == 0
    out = capsys.readouterr().out
    assert "回退全库" in out, out
    assert "backend-gtm-sampler" in out, out
    with contextlib.closing(pi.ensure_index(root)) as conn:
        result = pf.execute_find(root, "psutil", class_name="git", conn=conn)
    assert result.fallback is True
    assert result.hits[0].id == "backend-gtm-sampler"
    # 回退后仍有命中 => 不是空结果, 不能写 miss (与空结果落盘用例形成对照)
    after = misses.read_text(encoding="utf-8") if misses.exists() else ""
    assert after == before, (before, after)


# --------------------------------------------------------------------------- output shape


def test_single_hit_prints_full_text(tmp_path, capsys):
    root = _make_repo(
        tmp_path, [
            _entry(
                "unique-hit",
                "ops",
                title="unique title",
                triggers=("uniqueword", "other one", "other two"),
                trigger="触发原文 UNIQUE_TRIGGER_TEXT",
                diagnose="判别原文 UNIQUE_DIAGNOSE_TEXT",
                fix="处置原文 UNIQUE_FIX_TEXT",
                guard="tests/unit/test_unique.py::test_guard",
                recurrences=2,
            ),
            _entry("noise", "ops", triggers=("alpha", "beta", "gamma")),
        ]
    )
    assert pf.main(["--root", str(root), "ops", "uniqueword"]) == 0
    out = capsys.readouterr().out
    assert "1 命中" in out, out
    for token in ("UNIQUE_TRIGGER_TEXT", "UNIQUE_DIAGNOSE_TEXT", "UNIQUE_FIX_TEXT", "guard", "recurrence_log"):
        assert token in out, (token, out)


def test_real_corpus_single_hit_prints_full_text(tmp_path, capsys, _real_index_template):
    root = _real_repo(tmp_path, _real_index_template)
    assert pf.main(["--root", str(root), "ops", "通知太多 弹窗 告警疲劳"]) == 0
    out = capsys.readouterr().out
    assert "1 命中" in out and "alert-levels" in out, out
    # 真仓 856 条 YAML 每条都带 trigger/diagnose/fix/guard/recurrence_log 键,
    # 单命中分支把权威原文整段返回, 五个字段标签必须都在。
    for label in ("trigger:", "diagnose:", "fix:", "guard:", "recurrence_log:"):
        assert label in out, (label, out)


def test_multi_hit_prints_list_without_bodies(tmp_path, capsys):
    root = _make_repo(
        tmp_path, [
            _entry(
                "multi-one",
                "kb",
                title="first title",
                triggers=("sharedword", "other one", "other two"),
                diagnose="秘密诊断 FIRST_DIAGNOSE_TEXT",
                fix="秘密处置 FIRST_FIX_TEXT",
            ),
            _entry(
                "multi-two",
                "kb",
                title="second title",
                triggers=("sharedword", "another one", "another two"),
                guard=None,
                recurrences=1,
                diagnose="秘密诊断 SECOND_DIAGNOSE_TEXT",
                fix="秘密处置 SECOND_FIX_TEXT",
            ),
        ]
    )
    assert pf.main(["--root", str(root), "kb", "sharedword"]) == 0
    out = capsys.readouterr().out
    assert "2 命中" in out, out
    for token in ("multi-one", "multi-two", "first title", "second title", "复发=1", "守阵=无"):
        assert token in out, (token, out)
    for secret in ("FIRST_DIAGNOSE_TEXT", "FIRST_FIX_TEXT", "SECOND_DIAGNOSE_TEXT", "SECOND_FIX_TEXT"):
        assert secret not in out, secret


# --------------------------------------------------------------------------- miss log


def test_empty_result_logs_miss_once(tmp_path, capsys):
    root = _make_repo(tmp_path, [_entry("present", "kb", triggers=("alpha", "beta", "gamma"))])
    misses = pi.data_dir_of(root) / "_misses.jsonl"
    misses.write_text('{"sentinel": "keep me"}\n', encoding="utf-8")
    assert pf.main(["--root", str(root), "kb", "完全不存在的现象xyz"]) == 0
    out = capsys.readouterr().out
    assert "0 命中" in out, out
    lines = misses.read_text(encoding="utf-8").splitlines()
    assert len(lines) == 2, lines
    assert json.loads(lines[0]) == {"sentinel": "keep me"}
    record = json.loads(lines[1])
    assert record["query"] == "完全不存在的现象xyz"
    assert record["class"] == "kb"
    assert record["time"].endswith("+08:00") and "T" in record["time"], record


def test_zero_hit_message_reflects_miss_logged():
    logged = pf.FindResult(query="词", class_name="kb", miss_logged=True).render()
    unlogged = pf.FindResult(query="词", class_name="kb", miss_logged=False).render()
    assert "已记入 _misses.jsonl" in logged and "未记入" not in logged, logged
    assert "未记入 _misses.jsonl" in unlogged and "已记入" not in unlogged, unlogged


# --------------------------------------------------------------------------- filters


def test_classes_lists_seven_classes_and_856(tmp_path, capsys, _real_index_template):
    root = _real_repo(tmp_path, _real_index_template)
    assert pf.main(["--root", str(root), "--classes"]) == 0
    out = capsys.readouterr().out
    lines = [line for line in out.splitlines() if line.startswith("  ")]
    assert len(lines) == 7, out
    counts = [int(line.split()[1]) for line in lines]
    assert sum(counts) == 856, counts
    for name in ps.CLASSES:
        assert any(line.strip().startswith(name) for line in lines), name


def test_tag_filter_only_returns_tagged(tmp_path, capsys):
    root = _make_repo(
        tmp_path, [
            _entry("tagged", "kb", title="tagged title", triggers=("sharedword", "b", "c"), tags=("config", )),
            _entry("untagged", "kb", title="untagged title", triggers=("sharedword", "d", "e"), tags=("tbd", )),
        ]
    )
    assert pf.main(["--root", str(root), "kb", "sharedword", "--tag", "config"]) == 0
    out = capsys.readouterr().out
    assert "tagged" in out and "untagged" not in out, out
    assert "1 命中" in out, out


def test_guard_none_filter_only_returns_unguarded(tmp_path, capsys):
    root = _make_repo(
        tmp_path, [
            _entry("with-guard", "ops", triggers=("sharedword", "b", "c")),
            _entry("no-guard", "ops", triggers=("sharedword", "d", "e"), guard=None),
        ]
    )
    assert pf.main(["--root", str(root), "ops", "sharedword", "--guard", "none"]) == 0
    out = capsys.readouterr().out
    assert "no-guard" in out and "with-guard" not in out, out
    assert "1 命中" in out, out


def test_recur_min_boundary(tmp_path, capsys):
    root = _make_repo(
        tmp_path, [
            _entry("zero", "testing", triggers=("sharedword", "b", "c"), recurrences=0),
            _entry("one", "testing", triggers=("sharedword", "d", "e"), recurrences=1),
        ]
    )
    assert pf.main(["--root", str(root), "testing", "sharedword", "--recur-min", "1"]) == 0
    out = capsys.readouterr().out
    assert "one" in out and "zero" not in out, out
    assert "1 命中" in out, out


# --------------------------------------------------------------------------- validation (F4)


@pytest.mark.parametrize(
    ("argv_tail", "stderr_fragment"),
    [
        (["--classes", "kb", "现象"], "--classes takes no query or filter"),
        (["kb"], "usage"),
        (["bogus-class", "现象"], "class must be one of"),
        (["kb", "现象", "--recur-min", "-1"], "--recur-min must be >= 0"),
    ],
)
def test_invalid_invocations_do_not_touch_index(tmp_path, capsys, argv_tail, stderr_fragment):
    root = _make_repo(tmp_path, [_entry("present", "kb")])
    db = pi.data_dir_of(root) / "_index.db"
    assert not db.exists()
    assert pf.main(["--root", str(root), *argv_tail]) == 1
    err = capsys.readouterr().err
    assert stderr_fragment in err, err
    assert not db.exists(), "参数校验必须在建索引之前完成"
