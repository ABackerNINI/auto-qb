"""kb.find (U5) 的单元测试: 计划 26-12-04-0912 section 3.3 / section 04 find 行。

真仓 `_data` 只读直读 (计划 26-12-19-0719 D8/D9, 语料 0 复制): 会话级只建一次索引 db 且 db 落
tmp 外置路径, 每个直读用例把索引 db 与 `_misses.jsonl` 落点经环境变量
(AQ_PITFALL_INDEX_DB / AQ_PITFALL_MISSES —— D9 的单点外置口) 指向 tmp。
真仓 `memory-bank/pitfalls/_data` 一个字节也不动: 会话级 autouse 守阵 (tests/unit/conftest.py
`_real_pitfall_data_guard`) 快照前后比对钉死它 (含目录与 `_misses.jsonl`, 本次新增 `*.db` 即判红)。
判据是检索/输出形态, 不是 FTS 重建速度 (重建计时归
test_kb_pit_index 的 perf 用例)。所有写操作一律落 tmp; 不起 git 子进程 (sidefx 只允许 node)。
10 条真实现象句 -> 期望 id 的验收清单见 REAL_PHENOMENA, 覆盖全部 7 类。

## 测试计划(每个测试函数一条)

- test_ten_real_phenomena_hit_expected_entries: 真仓直读 10 条真实现象句逐条命中正确条目, 覆盖 7 类且每条命中数 <= 5
- test_two_char_words_hit: 二字词「卡片」「空隙」真仓命中且 classic-row-fit-content-grid 进 top-N
- test_ascii_typo_tmpdri_hits: ASCII 错拼 tmpdri 命中与正确拼写同一批条目
- test_wrong_class_falls_back_with_hint: 错类查询回退全库且输出含显式提示行, 回退有命中不写 misses (落点外置 tmp)
- test_single_hit_prints_full_text: 单命中打印全文(触发/判别/处置/守阵/复发)
- test_real_corpus_single_hit_prints_full_text: 真仓 856 条上经 pf.main 走单命中全文分支, 五字段标签齐
- test_multi_hit_prints_list_without_bodies: 多命中只给列表且正文 diagnose/fix 不出现
- test_empty_result_logs_miss_once: 空结果追加 _misses.jsonl 一条(词/类/UTC+8 时间)且不覆盖既有记录
- test_external_misses_e2e_writes_outside_and_keeps_root_data_dir: D9 外置口端到端: 空 root 上零命中 miss 落到外置文件且不在语料根下 mkdir `_data`
- test_zero_hit_message_reflects_miss_logged: 0 命中提示依 miss_logged 区分已记入/未记入
- test_placement_overrides_precedence_and_blank_defaults: 外置口优先级(显式参数 > 环境变量 > 默认 data_dir)/空白来源回默认/`~` 展开/相对值以 root 为基准/外置时不 mkdir 语料根 _data
- test_classes_lists_seven_classes_and_856: --classes 输出 7 类且条目数合计 == 856
- test_tag_filter_only_returns_tagged: --tag 只返回带该 tag 的条目
- test_guard_none_filter_only_returns_unguarded: --guard none 只返回无守阵条目
- test_recur_min_boundary: --recur-min 1 边界(0 条不进 / 1 条进)
- test_invalid_invocations_do_not_touch_index: 四条 rc=1 参数校验分支逐条断言 stderr 且不建 _index.db
- test_real_data_guard_detects_miss_log_and_db_writes: 守阵红验: 数据目录新增 _misses.jsonl / 新增 *.db / 同 size 改字节 / 删文件 / 新建空目录逐项判红
- test_conftest_d9_env_cleared_and_guard_wired: 夹具接线: 本用例夹具闭包含 no_pitfall_placement_env 与 _real_pitfall_data_guard; 守阵为 session+autouse 且单点来自 tests/unit/conftest.py; class 级布下的 D9 外置口在用例体内已被清空
"""
from __future__ import annotations

import contextlib
import json
import os
import sys
from pathlib import Path
from typing import NamedTuple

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
from kb_test_support import assert_real_data_unchanged, real_data_snapshot  # noqa: E402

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


class RealCorpus(NamedTuple):
    """真仓直读环境: 语料根 = 真仓, 索引 db 与 _misses.jsonl 落点全部外置到 tmp。"""

    root: Path
    db: Path
    misses: Path


@pytest.fixture(scope="session")
def _real_index_db(tmp_path_factory) -> Path:
    """会话级: 真仓 856 条直读建一次索引, db 落 tmp 外置路径 (不复制语料, 不写真仓)。"""
    db = tmp_path_factory.mktemp("kb-pit-real-index") / "index.db"
    conn = pi.ensure_index(ROOT, force=True, db_path=db)
    conn.close()
    assert db.is_file(), db
    return db


@pytest.fixture
def real_corpus(monkeypatch, tmp_path, _real_index_db) -> RealCorpus:
    """把两个落点外置: 环境变量是 D9 的单点外置口, `pf.main` 的 CLI 默认行为不变。"""
    misses = tmp_path / "_misses.jsonl"
    monkeypatch.setenv(pi.DB_ENV_VAR, str(_real_index_db))
    monkeypatch.setenv(pf.MISSES_ENV_VAR, str(misses))
    return RealCorpus(root=ROOT, db=_real_index_db, misses=misses)


def _open_real_index(real_corpus: RealCorpus):
    """打开外置的真仓索引 (指纹未变 -> 直接复用会话级 db, 不重建)。"""
    return contextlib.closing(pi.ensure_index(real_corpus.root, db_path=real_corpus.db))


# --------------------------------------------------------------------------- retrieval quality


def test_ten_real_phenomena_hit_expected_entries(real_corpus):
    root = real_corpus.root
    covered: set[str] = set()
    with _open_real_index(real_corpus) as conn:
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


def test_two_char_words_hit(real_corpus):
    root = real_corpus.root
    with _open_real_index(real_corpus) as conn:
        for word in ("卡片", "空隙"):
            result = pf.execute_find(root, word, class_name="web-ui", conn=conn)
            assert result.hits, word
            # 二字词不是"任意命中"就算过: 映射到真仓具体条目 (F3)
            assert "classic-row-fit-content-grid" in {h.id
                                                      for h in result.hits[:5]
                                                     }, (word, [h.id for h in result.hits[:5]])


def test_ascii_typo_tmpdri_hits(real_corpus):
    root = real_corpus.root
    with _open_real_index(real_corpus) as conn:
        right = pf.execute_find(root, "tmpdir", class_name="testing", conn=conn)
        typo = pf.execute_find(root, "tmpdri", class_name="testing", conn=conn)
    assert right.hits and typo.hits
    assert {h.id for h in right.hits} == {h.id for h in typo.hits}
    assert "tmpdir" in {h.id for h in typo.hits}


def test_wrong_class_falls_back_with_hint(capsys, real_corpus):
    root = real_corpus.root
    # 落盘面外置: 真仓 _misses.jsonl 不在观测面上 (真仓一个字节也不动, 守阵钉死)
    misses = real_corpus.misses
    before = misses.read_text(encoding="utf-8") if misses.exists() else ""
    assert pf.main(["--root", str(root), "git", "psutil"]) == 0
    out = capsys.readouterr().out
    assert "回退全库" in out, out
    assert "backend-gtm-sampler" in out, out
    with _open_real_index(real_corpus) as conn:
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


def test_real_corpus_single_hit_prints_full_text(capsys, real_corpus):
    assert pf.main(["--root", str(real_corpus.root), "ops", "通知太多 弹窗 告警疲劳"]) == 0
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


def test_external_misses_e2e_writes_outside_and_keeps_root_data_dir(tmp_path, monkeypatch):
    """D9 外置口端到端 (F7/F10): 零命中 miss 真的落到外置文件, 且不在语料根下 mkdir `_data`。

    root 是一个空目录(没有 `_data` 也没有真语料): 两个落点都外置, 索引与 misses 都只能出现在
    外置面, 语料根一个目录也不得多。
    """
    root = tmp_path / "empty-root"
    root.mkdir()
    external_db = tmp_path / "outside" / "index.db"
    external_misses = tmp_path / "outside" / "_misses.jsonl"
    monkeypatch.setenv(pi.DB_ENV_VAR, str(external_db))
    monkeypatch.setenv(pf.MISSES_ENV_VAR, str(external_misses))
    result = pf.execute_find(root, "完全不存在的现象词zzz", class_name="kb")
    assert result.hits == [] and result.miss_logged is True
    lines = external_misses.read_text(encoding="utf-8").splitlines()
    assert len(lines) == 1 and json.loads(lines[0])["query"] == "完全不存在的现象词zzz", lines
    assert external_db.is_file(), "外置口指向的索引 db 应在外部面"
    assert not pi.data_dir_of(root).exists(), "外置时不得在语料根下建 _data"
    assert not (pi.data_dir_of(root) / "_misses.jsonl").exists(), "miss 不得落回语料根"


def test_zero_hit_message_reflects_miss_logged():
    logged = pf.FindResult(query="词", class_name="kb", miss_logged=True).render()
    unlogged = pf.FindResult(query="词", class_name="kb", miss_logged=False).render()
    assert "已记入 _misses.jsonl" in logged and "未记入" not in logged, logged
    assert "未记入 _misses.jsonl" in unlogged and "已记入" not in unlogged, unlogged


# --------------------------------------------------------------------------- placement (D9)


def test_placement_overrides_precedence_and_blank_defaults(tmp_path, monkeypatch):
    """D9 外置口: 显式参数 > 环境变量 > 默认 data_dir 落点; 空/空白来源不生效(默认行为不变)。"""
    root = _make_repo(tmp_path, [_entry("present", "kb")])
    data_dir = pi.data_dir_of(root)
    monkeypatch.delenv(pi.DB_ENV_VAR, raising=False)
    monkeypatch.delenv(pf.MISSES_ENV_VAR, raising=False)
    assert pi.resolve_db_path(root) == data_dir / pi.INDEX_NAME
    assert pf.resolve_misses_path(root) == data_dir / "_misses.jsonl"
    # 显式传空串/空白 = 未设 -> 回默认 (F11)
    assert pi.resolve_db_path(root, "") == data_dir / pi.INDEX_NAME
    assert pf.resolve_misses_path(root, "  ") == data_dir / "_misses.jsonl"
    # `~` 展开; 相对覆盖值以 root 为基准(不随进程 CWD 漂移) (F3)
    assert pi.resolve_db_path(root, "~/x.db") == Path("~/x.db").expanduser()
    assert pi.resolve_db_path(root, "rel/x.db") == Path(root).resolve() / "rel" / "x.db"
    assert pf.resolve_misses_path(root, "rel/m.jsonl") == Path(root).resolve() / "rel" / "m.jsonl"
    # 空白来源不生效 -> 回默认
    monkeypatch.setenv(pi.DB_ENV_VAR, "  ")
    monkeypatch.setenv(pf.MISSES_ENV_VAR, "")
    assert pi.resolve_db_path(root) == data_dir / pi.INDEX_NAME
    assert pf.resolve_misses_path(root) == data_dir / "_misses.jsonl"
    # 环境变量外置
    monkeypatch.setenv(pi.DB_ENV_VAR, str(tmp_path / "env.db"))
    monkeypatch.setenv(pf.MISSES_ENV_VAR, str(tmp_path / "env.jsonl"))
    assert pi.resolve_db_path(root) == tmp_path / "env.db"
    assert pf.resolve_misses_path(root) == tmp_path / "env.jsonl"
    # 显式参数优先级最高
    assert pi.resolve_db_path(root, tmp_path / "arg.db") == tmp_path / "arg.db"
    assert pf.resolve_misses_path(root, tmp_path / "arg.jsonl") == tmp_path / "arg.jsonl"
    # 外置时不 mkdir 真仓 _data: 只确保 db 自己的父目录存在
    fresh = tmp_path / "fresh-root"
    pi.ensure_index(fresh, db_path=tmp_path / "external" / "index.db").close()
    assert (tmp_path / "external" / "index.db").is_file()
    assert not pi.data_dir_of(fresh).exists(), "外置索引不得在语料根下建 _data"


# --------------------------------------------------------------------------- filters


def test_classes_lists_seven_classes_and_856(capsys, real_corpus):
    assert pf.main(["--root", str(real_corpus.root), "--classes"]) == 0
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


def test_real_data_guard_detects_miss_log_and_db_writes(tmp_path):
    """守阵红验: 在临时数据目录上逐项注入写穿形态, 判据必须报红 (合成源, 不碰真仓)。"""
    _make_repo(tmp_path, [_entry("present", "kb")])
    data_dir = pi.data_dir_of(tmp_path)
    clean = real_data_snapshot(data_dir)
    assert_real_data_unchanged(clean, real_data_snapshot(data_dir))  # 未写穿 -> 不报
    # 1. 零命中直读用例往数据目录写 _misses.jsonl
    (data_dir / "_misses.jsonl").write_text('{"query": "x"}\n', encoding="utf-8")
    with pytest.raises(AssertionError, match="_misses.jsonl"):
        assert_real_data_unchanged(clean, real_data_snapshot(data_dir))
    (data_dir / "_misses.jsonl").unlink()
    # 2. 直读用例把索引 db 建在数据目录里
    (data_dir / "_index.db").write_bytes(b"sqlite placeholder")
    with pytest.raises(AssertionError, match=r"\*\.db"):
        assert_real_data_unchanged(clean, real_data_snapshot(data_dir))
    (data_dir / "_index.db").unlink()
    # 3. 同 size 字节改写(等长替换一个字符, 字节数与 mtime 都不变) -> 判据只看字节, 必报红
    vocab_path = data_dir / "_tags.yaml"
    text = vocab_path.read_text(encoding="utf-8")
    assert "config" in text
    stamp_before = vocab_path.stat()
    rewritten = text.replace("config", "confih", 1)
    assert len(rewritten.encode("utf-8")) == len(text.encode("utf-8")), "注入必须保持同 size"
    vocab_path.write_text(rewritten, encoding="utf-8")
    os.utime(vocab_path, (stamp_before.st_atime, stamp_before.st_mtime))
    with pytest.raises(AssertionError, match="字节变化"):
        assert_real_data_unchanged(clean, real_data_snapshot(data_dir))
    vocab_path.write_text(text, encoding="utf-8")
    assert_real_data_unchanged(clean, real_data_snapshot(data_dir))  # 复原后重新不报
    # 3b. 追加换行 (size 变化) 同样报红
    vocab_path.write_text(text + "\n", encoding="utf-8")
    with pytest.raises(AssertionError, match="字节变化"):
        assert_real_data_unchanged(clean, real_data_snapshot(data_dir))
    vocab_path.write_text(text, encoding="utf-8")
    # 4. 删条目 -> 删除判据
    (data_dir / "kb" / "present.yaml").unlink()
    with pytest.raises(AssertionError, match="删除"):
        assert_real_data_unchanged(clean, real_data_snapshot(data_dir))
    # 5. 只建空类目录(不写文件) -> 目录进快照, 新增判据必报 (F4)
    (data_dir / "docs").mkdir()
    with pytest.raises(AssertionError, match="docs/"):
        assert_real_data_unchanged(clean, real_data_snapshot(data_dir))
    (data_dir / "docs").rmdir()
    # 6. 跑前既有的 *.db (真仓 kb.find 命令行合法留下 / 已 gitignore) 不判红: 只认本次新增 (F1/F6)
    (data_dir / "_index.db").write_bytes(b"sqlite placeholder")
    preexisting = real_data_snapshot(data_dir)
    assert_real_data_unchanged(preexisting, real_data_snapshot(data_dir))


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


# --------------------------------------------------------------------------- conftest 夹具接线 (F16)


@pytest.fixture(scope="class")
def _d9_env_planted():
    """在 class 级(scope 早于函数级 autouse)故意布下两个 D9 外置口, 供接线用例证明清理夹具生效。

    用例体内 `monkeypatch.setenv` 证明不了 `no_pitfall_placement_env` 干活 —— 函数级 autouse 夹具
    在用例体**之前**就跑完了, 体内再设当然还在。要证明清得掉, 只能把环境变量布在清理夹具之前:
    scope 排序(会话 < 包 < 模块 < 类 < 函数)保证本夹具先于 conftest 的函数级夹具执行。
    收尾 `MonkeyPatch.undo()` 复原(布点前不存在 ⇒ 复原后也不存在)。
    """
    planted = {
        "AQ_PITFALL_INDEX_DB": "/d9-probe/never-a-real-index.db",
        "AQ_PITFALL_MISSES": "/d9-probe/never-a-real-misses.jsonl",
    }
    mp = pytest.MonkeyPatch()
    try:
        for name, value in planted.items():
            mp.setenv(name, value)
            assert os.environ[name] == value, f"布点未生效(夹具排序变了?): {name}"
        yield planted
    finally:
        mp.undo()


def test_conftest_d9_env_cleared_and_guard_wired(request, _d9_env_planted):
    """F16: tests/unit/conftest.py 的两个保护夹具确实挂在本用例上 —— D9 外置口被清、会话级守阵在盘。

    只钉接线形态, 不重复判据本身(判据由 test_real_data_guard_detects_miss_log_and_db_writes 钉)。
    """
    # 1. 夹具闭包: 两个名字都在本用例上
    assert "no_pitfall_placement_env" in request.fixturenames, request.fixturenames
    assert "_real_pitfall_data_guard" in request.fixturenames, request.fixturenames

    # 2. 守阵形态: 唯一定义 = 会话级 + autouse, 且定义点在 tests/unit/conftest.py(非别处覆盖)
    defs = request._arg2fixturedefs["_real_pitfall_data_guard"]
    assert [(d.scope, d._autouse, d.baseid)
            for d in defs] == [("session", True, "tests/unit")], [(d.scope, d._autouse, d.baseid) for d in defs]

    # 2b. 清理夹具形态: 函数级 + autouse(与 conftest 模块头的表述同口径)
    env_defs = request._arg2fixturedefs["no_pitfall_placement_env"]
    assert [(d.scope, d._autouse, d.baseid) for d in env_defs] == [("function", True, "tests/unit")], [
        (d.scope, d._autouse, d.baseid) for d in env_defs
    ]

    # 3. 清理生效: class 级布下的两个口在用例体内已不存在(布点本身已由夹具内断言过)
    assert sorted(_d9_env_planted) == ["AQ_PITFALL_INDEX_DB", "AQ_PITFALL_MISSES"], _d9_env_planted
    leaked = {name: os.environ.get(name) for name in _d9_env_planted if name in os.environ}
    assert not leaked, f"no_pitfall_placement_env 未清掉 D9 外置口: {leaked}"
