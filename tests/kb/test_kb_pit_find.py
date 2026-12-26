"""kb.find (U5) 的单元测试: 计划 26-12-04-0912 section 3.3 / section 04 find 行。

真仓 `_data` 只读直读 (计划 26-12-19-0719 D8/D9, 语料 0 复制): 会话级只建一次索引 db 且 db 落
tmp 外置路径, 每个直读用例把索引 db 与 `_misses.jsonl` 落点经环境变量
(AQ_PITFALL_INDEX_DB / AQ_PITFALL_MISSES —— D9 的单点外置口) 指向 tmp。
真仓 `memory-bank/pitfalls/_data` 一个字节也不动, 由 tests/kb/conftest.py 的两道守阵钉死:
写入口绊线 (本进程把 db / `_misses.jsonl` 落点解析到真仓 _data 之下即当场报错) + 会话级快照比对
`_real_pitfall_data_guard` (条目/词表/目录变了或 `_misses.jsonl` 被截断改写即判红; 生产 kb.find 的
合法差异只告警)。
判据是检索/输出形态, 不是 FTS 重建速度 (重建计时归
test_kb_pit_index 的 perf 用例)。所有写操作一律落 tmp; 不起 git 子进程 (sidefx 只允许 node)。
10 条真实现象句 -> 期望 id 的验收清单见 REAL_PHENOMENA, 覆盖全部 7 类。

## 测试计划(每个测试函数一条)

- test_ten_real_phenomena_hit_expected_entries: 真仓直读 10 条真实现象句逐条命中正确条目, 覆盖 7 类且每条命中数 <= 5
- test_host_forward_daemon_findable_by_error_code: 报错码可检索 (host-forward-daemon 两次复发的共同原因之一是触发词不含报错码): 「宿主转发被拒 bad_token token 未登记」与「bad_cwd 守护进程」两句在 ops 类首位命中 host-forward-daemon
- test_two_char_words_hit: 二字词「卡片」「空隙」真仓命中且 classic-row-fit-content-grid 进 top-N
- test_ascii_typo_tmpdri_hits: ASCII 错拼 tmpdri 命中与正确拼写同一批条目
- test_wrong_class_falls_back_with_hint: 错类查询回退全库且输出含显式提示行, 回退有命中不写 misses (落点外置 tmp)
- test_single_hit_prints_full_text: 单命中打印全文(触发/判别/处置/守阵/复发)
- test_real_corpus_single_hit_prints_full_text: 真仓全量条目上经 pf.main 走单命中全文分支, 五字段标签齐
- test_multi_hit_prints_list_without_bodies: 多命中只给列表且正文 diagnose/fix 不出现
- test_empty_result_logs_miss_once: 空结果追加 _misses.jsonl 一条(词/类/UTC+8 时间)且不覆盖既有记录; 默认落点渲染仍为「已记入 _misses.jsonl」, 显式传默认落点也不标外置
- test_external_misses_e2e_writes_outside_and_keeps_root_data_dir: D9 外置口端到端: 空 root 上零命中 miss 落到外置文件且不在语料根下 mkdir `_data`
- test_execute_find_explicit_misses_path_writes_there_only: D9 显式参数第一优先: execute_find(misses_path=...) 零命中只落在外置处(父目录缺两级), 默认落点不建文件, 渲染文本带出实际落点
- test_zero_hit_message_reflects_miss_logged: 0 命中提示依 miss_logged 区分已记入/未记入
- test_relocated_miss_log_path_shown_in_zero_hit_line: 外置生效时零命中行写出真实落点并标「外置生效」, 默认文案「已记入 _misses.jsonl」不出现
- test_placement_overrides_precedence_and_blank_defaults: 外置口优先级(显式参数 > 环境变量 > 默认 data_dir)/空白来源回默认/带首尾空格的非空值去掉空白/`~` 展开/相对值以 root 为基准/外置时不 mkdir 语料根 _data
- test_classes_lists_seven_classes_with_consistent_total: --classes 输出 7 类且各行计数之和等于首行自报的条目合计(不写魔数); 索引外置时补一行索引落点, 默认落点不补
- test_tag_filter_only_returns_tagged: --tag 只返回带该 tag 的条目
- test_guard_none_filter_only_returns_unguarded: --guard none 只返回无守阵条目
- test_recur_min_boundary: --recur-min 1 边界(0 条不进 / 1 条进)
- test_invalid_invocations_do_not_touch_index: 四条 rc=1 参数校验分支逐条断言 stderr 且不建 _index.db
- test_drive_relative_placement_override_reports_one_line: 盘符相对路径外置口在两个 main 里都只给一行报错 + rc=1(Win), 不出 traceback; 坏 misses 口只拦查询形态, --classes 照常可用
- test_real_data_guard_detects_miss_log_and_db_writes: 快照层红验(合成源): 同 size 改字节 / 追加换行 / 删条目 / 新建空目录 / _misses.jsonl 新建或截断改写或被删逐项判红; _misses.jsonl 纯追加、*.db 及其 journal/wal/shm 边车的新增/删除/字节变化只告警
- test_real_pitfall_data_tripwire_blocks_writes_into_real_data: 写入口绊线红验(真仓上): ensure_index 与 log_miss 落到真仓 _data 之下时当场报错并带用例名, 索引库与 _misses.jsonl 字节不变; 两个外置口经环境变量指向真仓时同样被拦
- test_conftest_d9_env_cleared_and_guard_wired: 夹具接线: 本用例夹具闭包含 no_pitfall_placement_env 与 _real_pitfall_data_guard; 守阵为 session+autouse 且单点来自 tests/kb/conftest.py; class 级布下的 D9 外置口在用例体内已被清空; 两个环境变量常量与文档化的名字对账; 守阵夹具读模块级跑前快照(取值时机, 不在夹具体内现取)
"""
from __future__ import annotations

import contextlib
import json
import os
import re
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
from kb_test_support import (  # noqa: E402
    INDEX_SIDECAR_SUFFIXES,
    MISS_LOG_NAME,
    PITFALL_DATA,
    assert_real_data_unchanged,
    real_data_snapshot,
    real_miss_log_bytes,
)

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
    """会话级: 真仓全量直读建一次索引, db 落 tmp 外置路径 (不复制语料, 不写真仓)。"""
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


def test_host_forward_daemon_findable_by_error_code(real_corpus):
    # 报错码必须能检索到条目: host-forward-daemon 在 2026-12-26 两次复发, 共同原因之一是触发词不含报错码。
    root = real_corpus.root
    with _open_real_index(real_corpus) as conn:
        for sentence in ("宿主转发被拒 bad_token token 未登记", "bad_cwd 守护进程"):
            result = pf.execute_find(root, sentence, class_name="ops", conn=conn)
            assert result.hits, (sentence, "zero hits")
            assert result.hits[0].id == "host-forward-daemon", (sentence, [(h.id, h.score) for h in result.hits[:3]])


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
    # 真仓 YAML 每条都带 trigger/diagnose/fix/guard/recurrence_log 键,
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
    assert "已记入 _misses.jsonl" in out and "外置生效" not in out, out
    lines = misses.read_text(encoding="utf-8").splitlines()
    assert len(lines) == 2, lines
    assert json.loads(lines[0]) == {"sentinel": "keep me"}
    record = json.loads(lines[1])
    assert record["query"] == "完全不存在的现象xyz"
    assert record["class"] == "kb"
    assert record["time"].endswith("+08:00") and "T" in record["time"], record
    # 显式传默认落点 = 仍走默认, 渲染不得冒出「外置生效」(miss_path 只在真外置时设置)
    default_target = pi.data_dir_of(root) / MISS_LOG_NAME
    result = pf.execute_find(root, "完全不存在的现象词def", class_name="kb", misses_path=default_target)
    assert result.miss_logged and result.miss_path is None, result
    assert "已记入 _misses.jsonl" in result.render(), result.render()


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


def test_execute_find_explicit_misses_path_writes_there_only(tmp_path):
    """D9 显式参数是第一优先来源: `execute_find(misses_path=...)` 真的只落在外置处, 默认落点不建文件。"""
    root = _make_repo(tmp_path, [_entry("present", "kb")])
    # 父目录缺两级: 落盘前要把父目录逐级建出来
    external = tmp_path / "arg-miss" / "deeper" / "m.jsonl"
    result = pf.execute_find(root, "完全不存在的现象词qqq", class_name="kb", misses_path=external)
    assert result.hits == [] and result.miss_logged is True
    lines = external.read_text(encoding="utf-8").splitlines()
    assert len(lines) == 1 and json.loads(lines[0])["query"] == "完全不存在的现象词qqq", lines
    assert not (pi.data_dir_of(root) / "_misses.jsonl").exists(), "显式参数生效时不得落回默认位置"
    assert str(external) in result.render(), result.render()


def test_zero_hit_message_reflects_miss_logged():
    logged = pf.FindResult(query="词", class_name="kb", miss_logged=True).render()
    unlogged = pf.FindResult(query="词", class_name="kb", miss_logged=False).render()
    assert "已记入 _misses.jsonl" in logged and "未记入" not in logged, logged
    assert "未记入 _misses.jsonl" in unlogged and "已记入" not in unlogged, unlogged


def test_relocated_miss_log_path_shown_in_zero_hit_line(tmp_path, monkeypatch, capsys):
    """外置生效时零命中行写出真实落点 —— 环境变量泄漏进会话时, 输出里看得见 miss 记到了哪里。"""
    root = _make_repo(tmp_path, [_entry("present", "kb")])
    external = tmp_path / "leaked" / "_misses.jsonl"
    monkeypatch.setenv(pf.MISSES_ENV_VAR, str(external))
    assert pf.main(["--root", str(root), "kb", "完全不存在的现象词www"]) == 0
    out = capsys.readouterr().out
    assert "0 命中" in out, out
    assert f"已记入 {external} (外置生效)" in out, out
    assert "已记入 _misses.jsonl" not in out, out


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
    # 带首尾空格的非空值: 空白不进路径 (显式参数与环境变量两条路)
    assert pf.resolve_misses_path(root, f"  {tmp_path / 'arg.jsonl'}  ") == tmp_path / "arg.jsonl"
    monkeypatch.setenv(pf.MISSES_ENV_VAR, f" {tmp_path / 'env.jsonl'} ")
    assert pf.resolve_misses_path(root) == tmp_path / "env.jsonl"
    # 外置时不 mkdir 真仓 _data: 只确保 db 自己的父目录存在(缺两级也能逐级建出)
    fresh = tmp_path / "fresh-root"
    nested_db = tmp_path / "external" / "nested" / "index.db"
    pi.ensure_index(fresh, db_path=nested_db).close()
    assert nested_db.is_file()
    assert not pi.data_dir_of(fresh).exists(), "外置索引不得在语料根下建 _data"


# --------------------------------------------------------------------------- filters


def test_classes_lists_seven_classes_with_consistent_total(capsys, real_corpus, tmp_path, monkeypatch):
    assert pf.main(["--root", str(real_corpus.root), "--classes"]) == 0
    out = capsys.readouterr().out
    lines = [line for line in out.splitlines() if line.startswith("  ")]
    assert len(lines) == 7, out
    counts = [int(line.split()[1]) for line in lines]
    for name in ps.CLASSES:
        assert any(line.strip().startswith(name) for line in lines), name
    # 真仓是活语料, 条目总数不写魔数: 各行计数之和必须等于首行自报的「条目合计 N」, 且 N > 0
    total = int(re.search(r"条目合计 (\d+)", out).group(1))
    assert total > 0 and sum(counts) == total, (total, counts, out)
    # 索引外置生效时补一行落点(与 miss 落点的「外置生效」同口径); 默认落点不补
    assert "(外置生效)" in out and str(real_corpus.db) in out, out
    monkeypatch.delenv(pi.DB_ENV_VAR)
    monkeypatch.delenv(pf.MISSES_ENV_VAR)
    synthetic = _make_repo(tmp_path, [_entry("present", "kb")])
    assert pf.main(["--root", str(synthetic), "--classes"]) == 0
    default_out = capsys.readouterr().out
    assert "外置生效" not in default_out, default_out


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
    """快照层红验: 在临时数据目录上逐项注入差异, 该判红的判红、只该告警的告警 (合成源, 不碰真仓)。"""
    _make_repo(tmp_path, [_entry("present", "kb")])
    data_dir = pi.data_dir_of(tmp_path)

    def check(before, **kwargs):
        return assert_real_data_unchanged(before, real_data_snapshot(data_dir), data_dir=data_dir, **kwargs)

    clean = real_data_snapshot(data_dir)
    assert check(clean) == []  # 未写穿 -> 不报也不告警
    # 1. _misses.jsonl 在真仓已被 git 跟踪, 生产只会追加 -> 新建判红(强度不低于改版前)
    miss_log = data_dir / MISS_LOG_NAME
    miss_log.write_text('{"query": "x"}\n', encoding="utf-8")
    with pytest.raises(AssertionError, match="新增"):
        check(clean)
    # 1b. 纯追加是生产合法差异 -> 只告警
    with_miss_log = real_data_snapshot(data_dir)
    miss_log_before = miss_log.read_bytes()
    with miss_log.open("a", encoding="utf-8") as handle:
        handle.write('{"query": "y"}\n')
    with pytest.warns(UserWarning, match="_misses.jsonl 纯追加"):
        check(with_miss_log, miss_log_before=miss_log_before)
    # 1c. *.db 及其 sqlite 边车的新增/字节变化/删除都只告警; 每个用例以当前状态为基准, 只留一类
    #     差异(pytest.warns 会把不匹配的告警重新抛出)
    appended = real_data_snapshot(data_dir)
    (data_dir / "_index.db").write_bytes(b"sqlite placeholder")
    with pytest.warns(UserWarning, match=r"新增: _index\.db"):
        check(appended, miss_log_before=miss_log.read_bytes())
    with_db = real_data_snapshot(data_dir)
    (data_dir / "_index.db").write_bytes(b"sqlite placeholder v2")
    with pytest.warns(UserWarning, match=r"字节变化: _index\.db"):
        check(with_db, miss_log_before=miss_log.read_bytes())
    (data_dir / "_index.db").unlink()
    with pytest.warns(UserWarning, match=r"删除: _index\.db"):
        check(with_db, miss_log_before=miss_log.read_bytes())
    no_db = real_data_snapshot(data_dir)
    for suffix in INDEX_SIDECAR_SUFFIXES:
        sidecar = data_dir / f"_index.db{suffix}"
        sidecar.write_bytes(b"sidecar")
        with pytest.warns(UserWarning, match=rf"新增: _index\.db{suffix}"):
            check(no_db, miss_log_before=miss_log.read_bytes())
        with_sidecar = real_data_snapshot(data_dir)
        sidecar.write_bytes(b"sidecar v2")
        with pytest.warns(UserWarning, match=rf"字节变化: _index\.db{suffix}"):
            check(with_sidecar, miss_log_before=miss_log.read_bytes())
        sidecar.unlink()
        with pytest.warns(UserWarning, match=rf"删除: _index\.db{suffix}"):
            check(with_sidecar, miss_log_before=miss_log.read_bytes())
    # 2. _misses.jsonl 不是纯追加(截断改写) -> 判红; 被删 -> 判红; 给不出跑前字节的变化 -> 判红
    miss_log.write_text('{"query": "rewritten"}\n', encoding="utf-8")
    with pytest.raises(AssertionError, match="字节变化"):
        check(with_miss_log, miss_log_before=miss_log_before)
    with pytest.raises(AssertionError, match="字节变化"):
        check(with_miss_log)
    miss_log.unlink()
    with pytest.raises(AssertionError, match="删除"):
        check(with_miss_log)
    # 以下以当前状态(含已删 miss 记录)为基准
    current = real_data_snapshot(data_dir)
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
        check(current)
    vocab_path.write_text(text, encoding="utf-8")
    assert check(current) == []  # 复原后重新不报
    # 3b. 追加换行 (size 变化) 同样报红
    vocab_path.write_text(text + "\n", encoding="utf-8")
    with pytest.raises(AssertionError, match="字节变化"):
        check(current)
    vocab_path.write_text(text, encoding="utf-8")
    # 4. 删条目 -> 删除判据
    (data_dir / "kb" / "present.yaml").unlink()
    with pytest.raises(AssertionError, match="删除"):
        check(current)
    # 5. 只建空类目录(不写文件) -> 目录进快照, 新增判据必报 (F4)
    (data_dir / "docs").mkdir()
    with pytest.raises(AssertionError, match="docs/"):
        check(current)
    (data_dir / "docs").rmdir()
    # 6. 跑前既有的 *.db (真仓 kb.find 命令行合法留下 / 已 gitignore) 字节不变时不报也不告警
    (data_dir / "_index.db").write_bytes(b"sqlite placeholder")
    preexisting = real_data_snapshot(data_dir)
    assert check(preexisting) == []


def test_real_pitfall_data_tripwire_blocks_writes_into_real_data(monkeypatch):
    """写入口绊线红验(真仓上): 落到真仓 _data 之下时两个写入口当场报错、带上用例名, 且不落盘。

    环境变量形态也走一遍: 套件内两个外置口恒被清空, 这里在用例体内重新布点, 才覆盖到
    「泄漏的环境变量把落点解析回真仓」这条解析路。
    """
    default_db = pi.resolve_db_path(ROOT)  # 两个外置口已被 no_pitfall_placement_env 清掉
    assert PITFALL_DATA in default_db.parents, "前提: 不外置时 db 默认落在真仓 _data 之下"

    def stamp():
        return (default_db.stat().st_mtime_ns, default_db.stat().st_size) if default_db.exists() else None

    miss_log_before = real_miss_log_bytes(PITFALL_DATA)
    before = stamp()
    with pytest.raises(AssertionError, match="被测试写穿") as excinfo:
        pi.ensure_index(ROOT)
    assert str(default_db) in str(excinfo.value) and "test_kb_pit_find" in str(excinfo.value), excinfo.value
    with pytest.raises(AssertionError, match="被测试写穿"):
        pf.log_miss(PITFALL_DATA / MISS_LOG_NAME, "现象", "kb")
    assert stamp() == before, "绊线必须在写入口真动手之前拦下"
    # 「先写后报错」一样算写穿: log_miss 的落盘面(被 git 跟踪的 miss 记录)必须一字不动
    assert real_miss_log_bytes(PITFALL_DATA) == miss_log_before, "log_miss 分支必须在落盘之前拦下"
    # 环境变量把落点解析回真仓 _data 时, 绊线照样拦
    monkeypatch.setenv(pi.DB_ENV_VAR, str(default_db))
    with pytest.raises(AssertionError, match="被测试写穿"):
        pi.ensure_index(ROOT)
    monkeypatch.setenv(pf.MISSES_ENV_VAR, str(PITFALL_DATA / MISS_LOG_NAME))
    with pytest.raises(AssertionError, match="被测试写穿"):
        pf.log_miss(pf.resolve_misses_path(ROOT), "现象", "kb")
    assert real_miss_log_bytes(PITFALL_DATA) == miss_log_before
    assert stamp() == before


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


def test_drive_relative_placement_override_reports_one_line(tmp_path, monkeypatch, capsys):
    """盘符相对路径(Windows 语义)是无效外置口: 两个 main 都只给一行报错 + rc=1, 不出 traceback。

    两个外置口分两段布: db 口经 --classes 走 pitfall_find.main 与 pitfall_index.main; misses 口
    只经查询形态走 pitfall_find.main(--classes 不读 miss 落点, 坏 misses 口不该拦只读命令)。
    """
    if os.name != "nt":
        pytest.skip("盘符相对路径是 Windows 语义")
    root = _make_repo(tmp_path, [_entry("present", "kb")])
    monkeypatch.setenv(pi.DB_ENV_VAR, "D:leaked.db")
    assert pf.main(["--root", str(root), "--classes"]) == 1
    err = capsys.readouterr().err
    assert "must not be drive-relative" in err and "Traceback" not in err, err
    assert pi.main(["--root", str(root), "stats"]) == 1
    err = capsys.readouterr().err
    assert "must not be drive-relative" in err and "Traceback" not in err, err
    # misses 口坏值: --classes 照常可用(只读索引), 查询形态才报一行错
    monkeypatch.delenv(pi.DB_ENV_VAR)
    monkeypatch.setenv(pf.MISSES_ENV_VAR, "D:leaked.jsonl")
    assert pf.main(["--root", str(root), "--classes"]) == 0
    capsys.readouterr()
    assert pf.main(["--root", str(root), "kb", "完全不存在的现象词"]) == 1
    err = capsys.readouterr().err
    assert "must not be drive-relative" in err and "Traceback" not in err, err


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
    """F16: tests/kb/conftest.py 的两个保护夹具确实挂在本用例上 —— D9 外置口被清、会话级守阵在盘。

    只钉接线形态, 不重复判据本身(判据由 test_real_data_guard_detects_miss_log_and_db_writes 钉)。
    """
    # 0. 常量与文档化的环境变量名对账: conftest 按常量清理, 下面布点用的是文档化的名字 ——
    #    常量改了而名字没跟上, 清理夹具就会漏清真实存在的外部变量
    assert (pi.DB_ENV_VAR, pf.MISSES_ENV_VAR) == ("AQ_PITFALL_INDEX_DB", "AQ_PITFALL_MISSES")
    # 0b. 文件名常量对账: 快照判据按 MISS_LOG_NAME 认文件, 脚本按 MISSES_NAME 落盘
    assert MISS_LOG_NAME == pf.MISSES_NAME
    # 1. 夹具闭包: 两个名字都在本用例上
    assert "no_pitfall_placement_env" in request.fixturenames, request.fixturenames
    assert "_real_pitfall_data_guard" in request.fixturenames, request.fixturenames

    # 2. 守阵形态: 唯一定义 = 会话级 + autouse, 且定义点在 tests/kb/conftest.py(非别处覆盖)
    defs = request._arg2fixturedefs["_real_pitfall_data_guard"]
    assert [(d.scope, d._autouse, d.baseid)
            for d in defs] == [("session", True, "tests/kb")], [(d.scope, d._autouse, d.baseid) for d in defs]

    # 2b. 清理夹具形态: 函数级 + autouse(与 conftest 模块头的表述同口径)
    env_defs = request._arg2fixturedefs["no_pitfall_placement_env"]
    assert [(d.scope, d._autouse, d.baseid)
            for d in env_defs] == [("function", True, "tests/kb")], [(d.scope, d._autouse, d.baseid) for d in env_defs]

    # 2c. 跑前快照取值时机: 守阵夹具读的是模块级基线(conftest 加载期取好), 不是夹具体内现取 ——
    #     旧形态把 before 取在夹具体内, 漏掉 import/collection 期, 这条断言会红
    guard_func = defs[0].func
    assert {"_REAL_PITFALL_DATA_AT_START",
            "_REAL_MISS_LOG_AT_START"} <= set(guard_func.__code__.co_names), (guard_func.__code__.co_names)
    baseline = guard_func.__globals__["_REAL_PITFALL_DATA_AT_START"]
    assert isinstance(baseline, dict) and "./" in baseline, "基线必须是 conftest 加载期就取好的真仓快照"

    # 3. 清理生效: class 级布下的两个口在用例体内已不存在(布点本身已由夹具内断言过)
    assert sorted(_d9_env_planted) == ["AQ_PITFALL_INDEX_DB", "AQ_PITFALL_MISSES"], _d9_env_planted
    leaked = {name: os.environ.get(name) for name in _d9_env_planted if name in os.environ}
    assert not leaked, f"no_pitfall_placement_env 未清掉 D9 外置口: {leaked}"
