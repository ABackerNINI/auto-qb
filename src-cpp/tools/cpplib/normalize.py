"""Deterministic normalization for golden fixtures.

Real qB and the product emit inherently volatile fields (timestamps, byte
counters, speeds, peer counts, PIDs, request ids, absolute paths, OS-specific
tracker error text).  C++ parity is structural/parsed-JSON equivalence.

Two distinct policies are used:

* identity/path/request fields are replaced in place with stable placeholders
  (paths, tokens, rids, ephemeral ports, local socket endpoints, non-empty
  tracker error messages);
* pure runtime metrics that qB may emit as either a number or omit entirely
  from an incremental delta are **removed** from the normalized object.  This
  keeps field presence identical across repeated runs and avoids treating a
  zero counter as meaningful business state.

Business/identity fields are untouched: infohashes, names, tags, categories,
the qB ``state`` transition, progress for a fully checked seed, sizes, piece
metadata, tracker URLs and the ordered write sequence.  Every rule is
documented in ``tests/golden/README.md``.
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Any
from urllib.parse import unquote

# Exact lower-cased key names for credentials/secrets.  Always dropped from
# normalized objects (and redacted in forms) so passwords/tokens can never end
# up in committed fixtures.
CREDENTIAL_KEYS = {
    "password", "passwd", "pwd", "pass", "passkey", "secret", "client_secret",
    "access_token", "refresh_token", "id_token", "api_key", "apikey",
    "auth_token", "auth_key", "authorization", "cookie", "set_cookie",
    "credential", "credentials", "private_key", "secret_key", "token",
}

# Suffix rules applied to lower-cased credential-like keys.
CREDENTIAL_SUFFIXES = (
    "_password", "_passwd", "_pwd", "_secret", "_token", "_passkey",
    "_api_key", "_apikey", "_access_key", "_secret_key", "_private_key",
    "_auth_key", "_credential", "_credentials",
)

# Exact lower-cased key names that are always volatile.  Do NOT add generic
# substrings like "hash" here: infohash must survive.
VOLATILE_KEYS = {
    # time / activity
    "added_on", "completion_on", "last_activity", "time_active", "seeding_time",
    "eta", "timestamp", "updated_at", "created_at", "saved_at", "saved_at_iso",
    "generated_at", "server_time", "now", "datetime", "logged_at", "started_at",
    "finished_at", "expires_at", "retry_at", "next_run_at", "last_run_at",
    # speeds / byte counters / ratios
    "upspeed", "dlspeed", "upspeed_avg", "dlspeed_avg", "speed_down",
    "speed_up", "download_speed", "upload_speed", "downloaded",
    "downloaded_session", "uploaded", "uploaded_session", "downloaded_data",
    "uploaded_data", "downloaded_total", "uploaded_total", "amount_left",
    "ratio", "ratio_limit", "max_ratio", "popularity", "availability",
    "free_space_on_disk", "free_space", "disk_free", "completed",
    # peer / connection counts
    "num_seeds", "num_leechs", "num_complete", "num_incomplete", "num_peers",
    "num_connections", "num_pending", "num_unread",
    # process / request identity (not infohashes)
    "pid", "process_id", "cmd_id", "command_id", "request_id", "trace_id",
    "correlation_id", "session_id", "sid", "cookie", "token", "authorization",
    # state-store fingerprints (content changes after value normalization)
    "fingerprint", "checksum", "sha256", "hash_sum", "content_hash", "etag",
    # monotonically increasing state generations (renumbered by rid logic
    # where they represent sync identity; masked otherwise)
    "generation", "sync_id", "update_id", "seq_no",
    # relative timing / current calendar clock (capture-window dependent)
    "t_offset_s", "last_seen", "ts", "date",
    # runtime queue / tracker announce countdowns and monotonic revisions
    "average_time_queue", "reannounce", "search_rev",
    "min_announce", "next_announce", "last_announce",
    "num_times_downloaded", "has_other_announce_error",
}

# Suffix rules applied to lower-cased keys.
VOLATILE_SUFFIXES = (
    "_at", "_ts", "_time", "_on", "_speed", "_bytes", "_ms", "_announce",
)

# Traffic monitor telemetry lives under status.traffic and carries cumulative
# counters that are zero only because the test instance has no traffic.  Scoped
# to that subtree so generic short keys (e.g. a future torrent "up" flag) are
# not masked.
TRAFFIC_COUNTER_KEYS = {
    "down", "up", "download", "upload", "downloaded", "uploaded",
    "bytes", "speed", "down_speed", "up_speed", "total_down", "total_up",
    "download_rate", "upload_rate",
}

# A tracker endpoint "name" is a bare local host:port socket (e.g.
# "[::1]:53412" or a link-local address with a zone id such as
# "[fe80::3055:e622:2d9e:6e24%13]:32719"), unlike torrent "name" which is a
# file/directory name.
SOCKET_NAME_RE = re.compile(
    r"^(?:\[[0-9a-fA-F:]+(?:%[A-Za-z0-9_.\-]+)?\]|[A-Za-z0-9_.\-]+):\d+$"
)

_URL_USERINFO_RE = re.compile(
    r"(?i)\b([a-z][a-z0-9+.\-]*://)([^/@\s]+)@"
)
# Matches plain query parameters and single-percent-encoded separators
# (``%3F``/``%26``/``%3D``) such as tracker URLs embedded in magnet links.
_URL_PARAM_RE = re.compile(
    r"(?i)([?&]|%3F|%26)([^=&%#\s\"'<>]+)(=|%3D)([^&#\s\"'<>]+)"
)


def _is_credential_key(key: str) -> bool:
    k = key.lower()
    candidates = [k]
    if k.endswith("s"):
        candidates.append(k[:-1])
    for cand in candidates:
        if cand in CREDENTIAL_KEYS:
            return True
        if any(cand.endswith(suf) for suf in CREDENTIAL_SUFFIXES):
            return True
    return False


def _redact_credentials(text: str, depth: int) -> str:
    out = _URL_USERINFO_RE.sub(r"\1<redacted>@", text)

    def _replace(match: re.Match[str]) -> str:
        sep, name, eq, value = match.groups()
        if _is_credential_key(unquote(name)):
            return f"{sep}{name}{eq}<redacted>"
        if depth < 3:
            nested = _redact_credentials(value, depth + 1)
            if nested != value:
                return f"{sep}{name}{eq}{nested}"
        return match.group(0)

    return _URL_PARAM_RE.sub(_replace, out)


def redact_credentials(text: str) -> str:
    """Mask URL userinfo and sensitive query parameters inside a string."""
    return _redact_credentials(text, 0)


def redact_form(form: Any) -> Any:
    """Redact credential values in a recorded request form/query mapping.

    Used by the recording proxy and the fixture normalizer so login forms
    (qB ``/auth/login`` posts ``username``/``password``) never land in
    fixtures in plaintext.  Non-dict inputs are returned unchanged.
    """
    if not isinstance(form, dict):
        return form
    out: dict[str, Any] = {}
    for k, v in form.items():
        if isinstance(k, str) and _is_credential_key(k):
            out[k] = "<redacted>"
        elif isinstance(v, str):
            out[k] = redact_credentials(v)
        elif isinstance(v, list):
            out[k] = [redact_credentials(x) if isinstance(x, str) else x for x in v]
        else:
            out[k] = v
    return out

# Keys whose *string* value is an absolute filesystem path.  Values are still
# path-masked by root replacement; this set is mostly for clarity/documentation.
PATH_KEYS = {
    "save_path", "content_path", "download_path", "data_dir", "config_path",
    "log_path", "file_path", "path", "location", "root", "dir", "directory",
}

# Progress is intentionally NOT masked or quantized: qB progress is business
# state (1.0 for a fully checked seed, 0.0 for no-data seeds).  Capture waits
# for the initial recheck to finish so the deterministic fixtures carry
# stable values; any fractional value emitted by a future timing window is
# preserved verbatim rather than rounded.  The qB ``state`` field carries the
# paused/resumed distinction and is likewise preserved.


SERVER_RUNTIME_PATHS = {"server_state", "server"}


def _is_volatile(key: str, path: tuple[str, ...] = (),
                  value: Any = None) -> bool:
    k = key.lower()
    if k in VOLATILE_KEYS or _is_credential_key(k):
        return True
    if any(k.endswith(suf) for suf in VOLATILE_SUFFIXES):
        return True
    # Traffic monitor telemetry appears as root ``traffic`` on /api/status and
    # as ``status.traffic`` in /api/state; any path containing a traffic
    # segment is treated as the same runtime-counter subtree.  Numeric values
    # and null (no active limit/measurement) are both dropped.
    in_traffic = "traffic" in path
    if in_traffic and k in TRAFFIC_COUNTER_KEYS:
        return True
    # qB global server_state and the product's status.server are runtime
    # counters/rate limits/queue depths; qB omits some zero fields from deltas.
    # Keep string enums/paths and boolean feature toggles.  Numeric limits are
    # also removed here because they are zero/-1 defaults in this fixture.
    if (path and path[-1] in SERVER_RUNTIME_PATHS
            and isinstance(value, (int, float))
            and not isinstance(value, bool)):
        return True
    return False


def _is_tracker_error(k: str, v: Any, parent: Any,
                      path: tuple[str, ...]) -> bool:
    """qB tracker ``msg`` carries OS/Winsock wording and timing-specific errors.

    Empty messages are stable and mean "no tracker error"; a non-empty message
    is replaced by a constant placeholder so the error *presence* is retained
    without depending on the localized socket error text.  The trackers
    endpoint may be a bare top-level list, so detect a tracker object by its
    ``url``/``tier``/``endpoints`` shape as well as by path.
    """
    if not (k == "msg" and isinstance(v, str) and bool(v)):
        return False
    if any(seg == "trackers" for seg in path):
        return True
    # qB 5.2 puts per-endpoint errors under tracker.endpoints[]: those objects
    # have no url/tier/endpoints keys themselves, and list indices are omitted
    # from ``path``, so identify them by the adjacent ``endpoints`` segment.
    if path and path[-1] == "endpoints":
        return True
    return (
        isinstance(parent, dict)
        and "url" in parent
        and ("tier" in parent or "endpoints" in parent)
    )


class PathMasker:
    """Replace known absolute roots (and both slash forms) with placeholders."""

    def __init__(self, roots: dict[str, str] | None = None):
        # roots maps absolute path -> placeholder, longest path first.
        self.patterns: list[tuple[re.Pattern, str]] = []
        for raw, placeholder in sorted((roots or {}).items(), key=lambda kv: -len(kv[0])):
            p = str(Path(raw))
            variants = {p, p.replace("\\", "/")}
            for v in variants:
                escaped = re.escape(v).replace(r"\\", r"[\\/]")
                self.patterns.append((re.compile(escaped, re.IGNORECASE), placeholder))

    def mask(self, text: str) -> str:
        out = text
        for pattern, placeholder in self.patterns:
            out = pattern.sub(placeholder, out)
        return out


def normalize(value: Any, masker: PathMasker | None = None,
             path: tuple[str, ...] = ()) -> Any:
    """Recursively return a deterministic JSON-compatible structure.

    ``path`` is the sequence of object keys from the root (list indices are
    omitted); it enables scoped rules such as traffic counters and socket
    endpoint names without masking generic short keys elsewhere.
    """
    if isinstance(value, dict):
        result = {}
        for k, v in value.items():
            child_path = path + (k,) if isinstance(k, str) else path
            if (isinstance(k, str) and k == "name"
                    and isinstance(v, str) and SOCKET_NAME_RE.match(v)):
                result[k] = "<peer-endpoint>"
            elif isinstance(k, str) and _is_tracker_error(k, v, value, path):
                result[k] = "<tracker-message>"
            elif isinstance(k, str) and _is_volatile(k, path, v):
                # Pure runtime metric/counter/time/identity field: drop it.
                # qB may omit a zero-valued counter from an incremental delta,
                # so replacing it with 0 would still leave presence drift.
                continue
            else:
                result[k] = normalize(v, masker, child_path)
        return result
    if isinstance(value, list):
        return [normalize(v, masker, path) for v in value]
    if isinstance(value, str):
        text = masker.mask(value) if masker else value
        return redact_credentials(text)
    return value


_RID_QUERY_RE = re.compile(r"([?&]rid=)(\d+)")


def _rid_int(value: Any) -> int | None:
    """qB form params encode rid as a decimal string; JSON uses int."""
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, str) and value.isdigit():
        return int(value)
    return None


def renumber_rids(obj: Any, rid_map: dict[int, int]) -> Any:
    """Replace integer/decimal-string ``rid`` fields and ``?rid=N`` query.

    ``rid_map`` maps each observed raw rid to a canonical ordinal.  rid 0
    (full-sync request) stays 0.  String form values stay strings.
    """
    if isinstance(obj, dict):
        out = {}
        for k, v in obj.items():
            if k == "rid":
                raw = _rid_int(v)
                if raw is not None and raw in rid_map:
                    canonical = rid_map[raw]
                    out[k] = str(canonical) if isinstance(v, str) else canonical
                else:
                    out[k] = v
            else:
                out[k] = renumber_rids(v, rid_map)
        return out
    if isinstance(obj, list):
        return [renumber_rids(v, rid_map) for v in obj]
    if isinstance(obj, str):
        def repl(m: re.Match) -> str:
            raw = int(m.group(2))
            return f"{m.group(1)}{rid_map.get(raw, raw)}"
        return _RID_QUERY_RE.sub(repl, obj)
    return obj


def build_rid_map(objects: list[Any]) -> dict[int, int]:
    """Assign canonical ordinals to every positive rid appearing anywhere.

    Numeric order preserves qB's monotonic ordering and keeps request/response
    linkage (a request rid is the previous response's rid).  Zero maps to zero.
    """
    seen: set[int] = set()

    def walk(v: Any) -> None:
        if isinstance(v, dict):
            for k, x in v.items():
                if k == "rid":
                    rid = _rid_int(x)
                    if rid is not None:
                        seen.add(rid)
                else:
                    walk(x)
        elif isinstance(v, list):
            for x in v:
                walk(x)
        elif isinstance(v, str):
            for m in _RID_QUERY_RE.finditer(v):
                seen.add(int(m.group(2)))

    for obj in objects:
        walk(obj)
    positive = sorted(r for r in seen if r > 0)
    rid_map = {0: 0}
    for i, raw in enumerate(positive, start=1):
        rid_map[raw] = i
    return rid_map


def canonical_json(obj: Any) -> bytes:
    """Stable bytes for hashing / byte-diff (sorted keys, LF newlines)."""
    return (json_dumps(obj) + "\n").encode("utf-8")


def json_dumps(obj: Any) -> str:
    import json

    return json.dumps(obj, ensure_ascii=False, indent=2, sort_keys=True)
