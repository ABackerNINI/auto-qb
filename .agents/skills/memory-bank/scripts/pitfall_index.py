"""Local FTS5 index over the structured pitfall YAML tree (plan 26-12-04-0912 sections 3.3/3.4/04).

Internal module plus a one-off troubleshooting CLI. It is deliberately NOT registered as a
project command: the command surface added this round is only the five `kb.pit` entries, and
`kb.find` (U5) is the sole production consumer of `search`/`build_stats`.

Public API (stable, U5 integrates against these exact signatures):
    fingerprint(data_dir: Path) -> str
    resolve_db_path(root: Path, db_path: Path | str | None = None) -> Path
    ensure_index(root: Path, *, force: bool = False, db_path: Path | str | None = None)
        -> sqlite3.Connection
    search(conn, query: str, *, class_name: str | None = None, tags: Sequence[str] = (),
           guard_none: bool = False, recur_min: int = 0) -> list[Hit]
    build_stats(conn) -> dict

Index db location (plan 26-12-19-0719 D9): `resolve_db_path` is the single resolution point.
Default (both override sources empty) is `data_dir_of(root) / INDEX_NAME`, i.e. unchanged CLI and
production behaviour. Callers that must not write into the repo (the unit tests) either pass
`db_path=` or set `AQ_PITFALL_INDEX_DB`; when the resolved db sits outside the data dir, only the
db's own parent directory is created and the repo `_data` tree is never touched.

Design notes:
  - Chinese is pre-segmented into overlapping bigrams ONLY (single chars and whole CJK runs
    are not indexed): a single char appears in nearly every entry and destroys precision.
    `unicode61` is used; `trigram` is NOT (2-char words such as "卡片"/"空隙" return empty with it).
  - A multi-token query is an AND of token groups; each group holds the prefix/OSA alternatives
    of one original token and is ORed internally. OR-across-all-tokens recalled a whole class.
  - FORMAT_VERSION is stored in meta and checked alongside the content fingerprint: a change
    to tokenization or MATCH semantics must rebuild an otherwise fresh db.
  - ASCII is lowercased, lightly stemmed and queried with FTS prefix match.
  - Short ASCII words (length 4..8) get a Damerau-Levenshtein distance <= 1 fallback through a
    candidate token table, so a misspelling like `tmpdri` still retrieves `tmpdir`.
  - Staleness is content-based: aggregate sha1 over (relative path, sha1(file bytes)) for
    `_data/<class>/*.yaml` plus `_tags.yaml` only. mtime and size are never consulted.
  - The db is a working-tree derivative: never add it to git, never use it for uniqueness checks.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sqlite3
import sys
import time
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Sequence

import yaml

_SCRIPT_DIR = Path(__file__).resolve().parent
if str(_SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPT_DIR))

import _common  # noqa: E402
import pitfall_store as ps  # noqa: E402

INDEX_NAME = "_index.db"
# Env override for the index db location; empty/unset keeps the default in-tree path.
# Same prefix as the miss-log override in `pitfall_find` (both are D9 placement knobs).
DB_ENV_VAR = "AQ_PITFALL_INDEX_DB"
# Bump whenever tokenization / MATCH semantics change, so a db built with the old rules is
# rebuilt even though the YAML bytes (and therefore `fingerprint`) did not change.
FORMAT_VERSION = "2"

_ASCII_RE = re.compile(r"[A-Za-z0-9_]+")
_CJK_RE = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff]+")
# libyaml is ~10x faster on the 846-entry corpus; fall back to the pure loader when absent.
_LOADER = getattr(yaml, "CSafeLoader", yaml.SafeLoader)

# Ranking weights are far apart so a lower tier can never outvote a higher one.
_W_TRIGGER = 1_000_000_000
_W_TAG = 1_000_000
_W_TITLE = 1_000
_W_BODY = 1

# --------------------------------------------------------------------------- data carriers


@dataclass(frozen=True)
class Hit:
    """One search result. `class_name` is the `class` field (`class` is a Python keyword)."""

    id: str
    class_name: str
    title: str
    score: int
    recurrence: int
    has_guard: bool

    @property
    def class_(self) -> str:
        """Alias for callers that want a short name for the `class` field."""
        return self.class_name

    def to_dict(self) -> dict:
        """Dict form with the schema field name `class`, convenient for U5 output."""
        return {
            "id": self.id,
            "class": self.class_name,
            "title": self.title,
            "score": self.score,
            "recurrence": self.recurrence,
            "has_guard": self.has_guard,
        }


# --------------------------------------------------------------------------- tokenization


def _ascii_stem(word: str) -> str:
    """Lowercase ASCII word + a deliberately light stem (trailing plural s)."""
    low = word.lower()
    if len(low) >= 4 and low.endswith("s") and not low.endswith("ss"):
        return low[:-1]
    return low


def tokenize(text: str) -> list[str]:
    """Pre-segment text into index tokens.

    CJK runs: overlapping 2-char windows only. Single chars (and full-run tokens) are dropped:
    they match nearly every entry, which made a real phenomenon sentence recall a whole class.
    A 2-char word is exactly one bigram, so "卡片"/"空隙" remain matchable. ASCII runs: lowercase
    stem. Order is corpus order and may contain duplicates; callers dedupe before storage.
    """
    tokens: list[str] = []
    for match in _CJK_RE.finditer(text or ""):
        run = match.group(0)
        tokens.extend(run[i:i + 2] for i in range(len(run) - 1))
    for match in _ASCII_RE.finditer(text or ""):
        tokens.append(_ascii_stem(match.group(0)))
    return tokens


def _token_string(text: str) -> str:
    """Deterministic, deduplicated token string for one FTS column."""
    return " ".join(sorted(set(tokenize(text))))


def _within_one(a: str, b: str) -> bool:
    """Damerau-Levenshtein (optimal string alignment) distance <= 1, with early exit."""
    if a == b:
        return True
    la, lb = len(a), len(b)
    if abs(la - lb) > 1:
        return False
    if la > lb:
        a, b = b, a
        la, lb = lb, la
    previous = list(range(lb + 1))
    previous2: list[int] = []
    for i in range(1, la + 1):
        current = [i] + [0] * lb
        for j in range(1, lb + 1):
            cost = 0 if a[i - 1] == b[j - 1] else 1
            current[j] = min(previous[j] + 1, current[j - 1] + 1, previous[j - 1] + cost)
            if i > 1 and j > 1 and a[i - 1] == b[j - 2] and a[i - 2] == b[j - 1]:
                # transposition uses d[i-2][j-2], i.e. two rows back, not one
                current[j] = min(current[j], previous2[j - 2] + 1)
        if min(current) > 1:
            return False
        previous2, previous = previous, current
    return previous[lb] <= 1


def _query_groups(tokens: Sequence[str], conn: sqlite3.Connection) -> list[list[str]]:
    """Group query tokens into AND terms; each group ORs the alternatives of one token.

    Keeping alternatives grouped is what preserves the OSA fallback under AND semantics:
    `tmpdri` becomes `(tmpdri* OR tmpdir*)`, not `tmpdri* AND tmpdir*` (which would require
    the misspelling itself to exist in the corpus).
    """
    groups: list[list[str]] = []
    for token in dict.fromkeys(tokens):
        alternatives = [token]
        if (4 <= len(token) <=
            8) and _ASCII_RE.fullmatch(token) and not conn.execute("SELECT 1 FROM tokens WHERE token = ?",
                                                                   (token, )).fetchone():
            rows = conn.execute(
                "SELECT token FROM tokens WHERE length(token) BETWEEN ? AND ?",
                (len(token) - 1, len(token) + 1),
            ).fetchall()
            for (candidate, ) in rows:
                if _within_one(token, candidate):
                    alternatives.append(candidate)
        groups.append(list(dict.fromkeys(alternatives)))
    return groups


def _match_expr(groups: Sequence[Sequence[str]]) -> str:
    """Build an FTS5 MATCH expression: AND of groups, each group ORing its token alternatives."""
    terms: list[str] = []
    for group in groups:
        alternatives: list[str] = []
        for token in group:
            if _ASCII_RE.fullmatch(token):
                alternatives.append(token + "*")
            else:
                alternatives.append('"' + token.replace('"', '""') + '"')
        if not alternatives:
            continue
        terms.append("(" + " OR ".join(alternatives) + ")" if len(alternatives) > 1 else alternatives[0])
    return " AND ".join(terms) if terms else '""'


def _token_hits(query_tokens: Sequence[str], field_tokens: str) -> int:
    """How many query tokens are present in one indexed field (ASCII prefix aware)."""
    present = set(field_tokens.split())
    hits = 0
    for token in query_tokens:
        if token in present:
            hits += 1
        elif _ASCII_RE.fullmatch(token) and any(t.startswith(token) for t in present):
            hits += 1
    return hits


# --------------------------------------------------------------------------- paths + fingerprint


def data_dir_of(root: Path) -> Path:
    """Resolve `<root>/memory-bank/pitfalls/_data`."""
    return Path(root).resolve() / "memory-bank" / "pitfalls" / "_data"


def resolve_override(root: Path, value: str) -> Path:
    """Resolve one placement override value (shared by the db and the miss-log knobs).

    Base: surrounding whitespace is dropped, `~` is expanded, an absolute value is used as-is,
    and a RELATIVE value is taken relative to `root` (never the process CWD), so one override
    string always designates the same file no matter where the caller runs from.

    A drive-relative value on Windows (a drive letter but no root, e.g. `D:x.db`) is rejected
    with ValueError: joining it to `root` would silently yield a path relative to that drive's
    process CWD, which is exactly what this function exists to prevent.
    """
    path = Path(value.strip()).expanduser()
    if path.drive and not path.root:
        raise ValueError(f"placement override must not be drive-relative (no root after the drive): {value!r}")
    if path.is_absolute():
        return path
    return Path(root).resolve() / path


def resolve_db_path(root: Path, db_path: Path | str | None = None) -> Path:
    """Single resolution point for the index db: explicit argument, then env, then the default.

    Precedence: `db_path` argument > `AQ_PITFALL_INDEX_DB` (when non-blank) > `data_dir_of(root)`
    plus `INDEX_NAME`. Blank strings count as unset, so the default behaviour is unchanged.
    Base for both override sources: `~` expanded, absolute as-is, relative against `root`
    (see `resolve_override`).
    """
    if db_path is not None and str(db_path).strip():
        return resolve_override(root, str(db_path))
    env = os.environ.get(DB_ENV_VAR, "")
    if env.strip():
        return resolve_override(root, env)
    return data_dir_of(root) / INDEX_NAME


def _entry_paths(data_dir: Path) -> list[Path]:
    """All `<class>/*.yaml` files, deterministic order; `_tags.yaml` is not an entry."""
    if not data_dir.is_dir():
        return []
    paths: list[Path] = []
    for child in sorted(data_dir.iterdir()):
        if child.is_dir() and not child.name.startswith("_"):
            paths.extend(sorted(child.glob("*.yaml")))
    return paths


def fingerprint(data_dir: Path) -> str:
    """Aggregate sha1 over (posix relative path, sha1(file bytes)) for entries plus _tags.yaml.

    Only `_data/<class>/*.yaml` and `_data/_tags.yaml` are covered. mtime and size are ignored,
    so a touch is a no-op while a same-size byte rewrite changes the fingerprint.
    """
    data_dir = Path(data_dir)
    items: list[tuple[str, str]] = []
    for path in _entry_paths(data_dir):
        items.append((path.relative_to(data_dir).as_posix(), hashlib.sha1(path.read_bytes()).hexdigest()))
    tags = data_dir / "_tags.yaml"
    if tags.is_file():
        items.append(("_tags.yaml", hashlib.sha1(tags.read_bytes()).hexdigest()))
    payload = "".join(f"{name}\0{digest}\n" for name, digest in items).encode("utf-8")
    return hashlib.sha1(payload).hexdigest()


# --------------------------------------------------------------------------- meta helpers


def _meta_get(conn: sqlite3.Connection, key: str) -> str | None:
    try:
        row = conn.execute("SELECT value FROM meta WHERE key = ?", (key, )).fetchone()
    except sqlite3.OperationalError:
        return None
    return row[0] if row else None


def _meta_set(conn: sqlite3.Connection, key: str, value: str) -> None:
    conn.execute(
        "INSERT INTO meta(key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value",
        (key, value),
    )


# --------------------------------------------------------------------------- build


def _rebuild(conn: sqlite3.Connection, data_dir: Path, fp: str) -> None:
    """Recreate every table from the YAML tree in one transaction."""
    previous_count = 0
    try:
        previous_count = int(_meta_get(conn, "build_count") or 0)
    except (TypeError, ValueError):
        previous_count = 0
    conn.executescript(
        """
        DROP TABLE IF EXISTS fts;
        DROP TABLE IF EXISTS entries;
        DROP TABLE IF EXISTS tokens;
        DROP TABLE IF EXISTS meta;
        CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
        CREATE TABLE entries (
            id TEXT PRIMARY KEY,
            class_name TEXT NOT NULL,
            title TEXT NOT NULL,
            recurrence INTEGER NOT NULL,
            has_guard INTEGER NOT NULL,
            tags_json TEXT NOT NULL
        );
        CREATE VIRTUAL TABLE fts USING fts5(
            id UNINDEXED, triggers, tags, title, body, tokenize = 'unicode61'
        );
        CREATE TABLE tokens (token TEXT PRIMARY KEY);
        """
    )

    # 846 条重建是纯本地派生索引, 崩溃后可由 YAML 全量重建; 关掉 fsync/journal 落盘,
    # 避免并行闸门下磁盘争用把 1s 级构建拖到 6s+ (2026-12-04 实测)。
    conn.execute("PRAGMA synchronous = OFF")
    conn.execute("PRAGMA journal_mode = MEMORY")

    entry_rows: list[tuple] = []
    fts_rows: list[tuple] = []
    token_set: set[str] = set()
    seen_ids: set[str] = set()
    for path in _entry_paths(data_dir):
        try:
            data = yaml.load(path.read_text(encoding="utf-8"), Loader=_LOADER)
        except (yaml.YAMLError, UnicodeDecodeError):
            continue
        if not isinstance(data, dict):
            continue
        entry_id = str(data.get("id") or path.stem)
        if entry_id in seen_ids:
            continue
        seen_ids.add(entry_id)
        class_name = str(data.get("class") or path.parent.name)
        title = str(data.get("title") or "")
        tags = tuple(str(t) for t in (data.get("tags") or ()) if str(t))
        triggers = tuple(str(t) for t in (data.get("triggers") or ()) if str(t))
        log = data.get("recurrence_log")
        recurrence = len(log) if isinstance(log, list) else 0
        guard = data.get("guard")
        has_guard = 1 if isinstance(guard, str) and guard.strip() else 0
        body_parts = [data.get(name) for name in ("trigger", "diagnose", "fix", "notes")]
        body = "\n".join(str(p) for p in body_parts if isinstance(p, str))

        columns = {
            "triggers": _token_string("\n".join(triggers)),
            "tags": _token_string("\n".join(tags)),
            "title": _token_string(title),
            "body": _token_string(body),
        }
        entry_rows.append((entry_id, class_name, title, recurrence, has_guard, json.dumps(tags, ensure_ascii=False)))
        fts_rows.append((entry_id, columns["triggers"], columns["tags"], columns["title"], columns["body"]))
        for column in columns.values():
            token_set.update(column.split())

    conn.executemany("INSERT INTO entries VALUES (?, ?, ?, ?, ?, ?)", entry_rows)
    conn.executemany("INSERT INTO fts(id, triggers, tags, title, body) VALUES (?, ?, ?, ?, ?)", fts_rows)
    conn.executemany("INSERT INTO tokens(token) VALUES (?)", ((token, ) for token in token_set))
    for key, value in (
        ("fingerprint", fp),
        ("format_version", FORMAT_VERSION),
        ("build_id", uuid.uuid4().hex),
        ("build_count", str(previous_count + 1)),
        ("built_at", time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())),
        ("entry_count", str(len(entry_rows))),
    ):
        _meta_set(conn, key, value)
    conn.commit()


def ensure_index(root: Path, *, force: bool = False, db_path: Path | str | None = None) -> sqlite3.Connection:
    """Open the local index, rebuilding it when missing/stale or when `force` is set.

    `db_path` (or `AQ_PITFALL_INDEX_DB`) relocates the db out of the repo; the corpus is still
    read from `data_dir_of(root)`. Only the resolved db's parent directory is created, so an
    external db never creates/mutates the repo `_data` directory.
    """
    root = Path(root).resolve()
    data_dir = data_dir_of(root)
    target = resolve_db_path(root, db_path)
    fp = fingerprint(data_dir)
    target.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(target))
    # Content fingerprint alone is not enough: a tokenization/MATCH change leaves the YAML
    # bytes untouched, so the format version is part of the freshness test too.
    if not force and _meta_get(conn, "fingerprint") == fp and _meta_get(conn, "format_version") == FORMAT_VERSION:
        return conn
    _rebuild(conn, data_dir, fp)
    return conn


# --------------------------------------------------------------------------- query


def search(
    conn: sqlite3.Connection,
    query: str,
    *,
    class_name: str | None = None,
    tags: Sequence[str] = (),
    guard_none: bool = False,
    recur_min: int = 0,
) -> list[Hit]:
    """Ranked search. Filters: class, all-of tags, no-guard, recurrence lower bound.

    Ordering: trigger exact > tag > title > body hit count; ties break on recurrence desc.
    """
    base_tokens = tokenize(query)
    if not base_tokens:
        return []
    groups = _query_groups(base_tokens, conn)
    # Flat token list is only for scoring; the MATCH expression keeps the groups separate.
    tokens = [token for group in groups for token in group]
    sql = (
        "SELECT e.id, e.class_name, e.title, e.recurrence, e.has_guard, e.tags_json, "
        "f.triggers, f.tags, f.title, f.body "
        "FROM fts AS f JOIN entries AS e ON e.id = f.id WHERE fts MATCH ?"
    )
    params: list[object] = [_match_expr(groups)]
    if class_name is not None:
        sql += " AND e.class_name = ?"
        params.append(class_name)
    if guard_none:
        sql += " AND e.has_guard = 0"
    if recur_min:
        sql += " AND e.recurrence >= ?"
        params.append(recur_min)

    wanted = tuple(tags)
    hits: list[Hit] = []
    for row in conn.execute(sql, params):
        (
            entry_id, cls, title, recurrence, has_guard, tags_json, trig_tokens, tag_tokens, title_tokens, body_tokens
        ) = row
        if wanted:
            owned = set(json.loads(tags_json))
            if any(tag not in owned for tag in wanted):
                continue
        score = (
            _token_hits(tokens, trig_tokens) * _W_TRIGGER + _token_hits(tokens, tag_tokens) * _W_TAG +
            _token_hits(tokens, title_tokens) * _W_TITLE + _token_hits(tokens, body_tokens) * _W_BODY
        )
        hits.append(Hit(entry_id, cls, title, score, recurrence, bool(has_guard)))
    hits.sort(key=lambda hit: (-hit.score, -hit.recurrence, hit.id))
    return hits


def build_stats(conn: sqlite3.Connection) -> dict:
    """Counters for U5 `--classes`, plus build provenance for troubleshooting.

    `db_path` is the file backing this connection ("" for an in-memory db), so a relocated index
    (D9 override in effect) is visible in `stats` output instead of silently diverging from the
    default `_data/_index.db`.
    """
    total = conn.execute("SELECT COUNT(*) FROM entries").fetchone()[0]
    classes = {name: 0 for name in ps.CLASSES}
    for name, count in conn.execute("SELECT class_name, COUNT(*) FROM entries GROUP BY class_name"):
        classes[name] = count
    with_guard = conn.execute("SELECT COUNT(*) FROM entries WHERE has_guard = 1").fetchone()[0]
    db_file = next((row[2] for row in conn.execute("PRAGMA database_list") if row[1] == "main"), "") or ""
    try:
        build_count = int(_meta_get(conn, "build_count") or 0)
    except (TypeError, ValueError):
        build_count = 0
    return {
        "total": total,
        "classes": classes,
        "with_guard": with_guard,
        "without_guard": total - with_guard,
        "fingerprint": _meta_get(conn, "fingerprint") or "",
        "format_version": _meta_get(conn, "format_version") or "",
        "build_id": _meta_get(conn, "build_id") or "",
        "build_count": build_count,
        "built_at": _meta_get(conn, "built_at") or "",
        "db_path": db_file,
    }


# --------------------------------------------------------------------------- troubleshooting CLI


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="pitfall_index", description="Local pitfall FTS5 index (not a project command)"
    )
    parser.add_argument("--safety", action="store_true", help="answer the gate smoke probe without touching files")
    parser.add_argument("--root", help="repository root (default: discover via .git)")
    sub = parser.add_subparsers(dest="command")
    sub.add_parser("build", help="force a full rebuild, then print stats")
    sub.add_parser("stats", help="open/reuse the index and print stats as JSON")
    sub.add_parser("fingerprint", help="print the current content fingerprint")
    args = parser.parse_args(argv)

    # Gate smoke probe: answer from constants before any filesystem access. A bare invocation
    # has no side effects here either (it only errors on the missing subcommand).
    if args.safety:
        print(f"{Path(__file__).name}: read-only-default")
        return 0
    if args.command is None:
        parser.error("a command is required (build|stats|fingerprint)")
    root = Path(args.root).resolve() if args.root else _common.find_root()
    data_dir = data_dir_of(root)
    if args.command == "fingerprint":
        print(fingerprint(data_dir))
        return 0
    # A drive-relative override (e.g. `D:x.db`) raises ValueError inside resolve_override; report
    # it as one line + rc=1 rather than a traceback. fingerprint above never touches the db.
    try:
        resolve_db_path(root)
    except ValueError as exc:
        print(f"pitfall_index: {exc}", file=sys.stderr)
        return 1
    conn = ensure_index(root, force=(args.command == "build"))
    print(json.dumps(build_stats(conn), ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
