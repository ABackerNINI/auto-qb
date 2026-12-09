#!/usr/bin/env python3
"""Machine-readable task archive schema (P0 + P1 of plan 26-12-01-2202).

One authority for the task YAML field set, step merge, checksum and the derived
progress status. callers (`kb.new plan/issue/task`, `kb.step`, `kb.state`,
`gen_doc_map`) import this module instead of growing a second parser or a second
status vocabulary.

Fields (single point `SCHEMA_FIELDS`):
    key, topic, plan, issues, status, steps_provisional, steps, events, hold, checksum

`key` is the task identity (globally unique across all task YAMLs); `topic` is only a
view grouping and never merges tasks. `new_document` derives `key=topic` when the
caller omits it, so legacy call sites stay valid while the stored field is always
non-empty. Global uniqueness is checked by `kb.state --check` (I1/I6).

Step states (`STEP_STATES`) are the machine-zone vocabulary, deliberately
separate from the 4-word archive status vocabulary (`_common.TASK_STATUSES`).
Time values are supplied by the caller from `timekit` - this module never reads
the wall clock and never imports a date from model context.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import yaml

import timekit  # noqa: E402  (timestamp authority; injected via moment=None)
from _common import TASK_STATUSES  # noqa: E402  (4-word archive vocabulary, single point)

SCHEMA_FIELDS = (
    "key",
    "topic",
    "plan",
    "issues",
    "status",
    "steps_provisional",
    "steps",
    "events",
    "hold",
    "checksum",
)
STEP_FIELDS = ("id", "state", "evidence", "updated")
STEP_STATES = ("open", "done", "blocked")
EVENT_FIELDS = ("time", "command", "step", "from", "to")
DEFAULT_STEP = {"id": "verify", "state": "open", "evidence": "", "updated": ""}


def _stamp(moment) -> str:
    return moment.strftime(timekit.TIME_FMT)


def _canonical(data: dict) -> dict:
    """Field-order-independent view used by both validation and checksum."""
    steps = []
    for step in data.get("steps") or []:
        steps.append(
            {
                "id": str(step.get("id", "")),
                "state": str(step.get("state", "")),
                "evidence": str(step.get("evidence", "") or ""),
                "updated": str(step.get("updated", "") or ""),
            }
        )
    events = []
    for event in data.get("events") or []:
        events.append({key: str(event.get(key, "") or "") for key in EVENT_FIELDS})
    return {
        "key": str(data.get("key", "") or ""),
        "topic": str(data.get("topic", "") or ""),
        "plan": str(data.get("plan", "") or ""),
        "issues": [str(ref) for ref in (data.get("issues") or [])],
        "status": str(data.get("status", "") or ""),
        "steps_provisional": bool(data.get("steps_provisional", False)),
        "steps": steps,
        "events": events,
        "hold": str(data.get("hold", "") or ""),
    }


def _validate(data: dict) -> dict:
    """Validate shape and vocabularies. Returns a canonical copy without checksum."""
    if not isinstance(data, dict):
        raise ValueError("task YAML must be a mapping")
    unknown = [key for key in data if key not in SCHEMA_FIELDS]
    if unknown:
        raise ValueError(f"task YAML unknown field(s): {', '.join(sorted(unknown))}")
    # checksum is derived, not supplied: callers pass canonical data on merge/write.
    missing = [key for key in SCHEMA_FIELDS if key != "checksum" and key not in data]
    if missing:
        raise ValueError(f"task YAML missing field(s): {', '.join(missing)}")
    canonical = _canonical(data)
    if not canonical["key"].strip():
        raise ValueError("task YAML key must not be empty")
    if not canonical["topic"]:
        raise ValueError("task YAML topic must not be empty")
    if canonical["status"] not in TASK_STATUSES:
        raise ValueError(f"task YAML status must be one of {', '.join(TASK_STATUSES)}: {canonical['status']}")
    for step in canonical["steps"]:
        if not step["id"]:
            raise ValueError("task YAML step id must not be empty")
        if step["state"] not in STEP_STATES:
            raise ValueError(f"task YAML step state must be one of {', '.join(STEP_STATES)}: {step['state']}")
        if step["state"] == "blocked" and not step["evidence"]:
            raise ValueError("task YAML blocked step requires a reason in evidence")
    return canonical


def compute_checksum(data: dict) -> str:
    """Deterministic checksum over every machine field except checksum itself."""
    payload = json.dumps(_canonical(data), sort_keys=True, ensure_ascii=True, separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def verify_checksum(data: dict) -> bool:
    """Single point for tamper detection; `kb.state --check` makes a mismatch rc=1 (P1)."""
    return str(data.get("checksum", "")) == compute_checksum(data)


def document(data: dict) -> dict:
    """Return a full document (key included) with a freshly computed checksum."""
    canonical = _validate(data)
    canonical["checksum"] = compute_checksum(canonical)
    return canonical


def new_document(
    topic: str,
    *,
    key: str | None = None,
    plan: str = "",
    issues=(),
    status: str = "Open",
    steps=(),
    steps_provisional: bool = False,
    events=(),
    hold: str = "",
    moment=None,
) -> dict:
    """Create a task document. `moment` comes from `timekit.now()` at the call site.

    `key` defaults to `topic` so existing call sites keep working; an explicit empty
    key is rejected by `_validate` rather than silently replaced.
    """
    moment = moment or timekit.now()
    if key is None:
        key = topic
    return document(
        {
            "key": key,
            "topic": topic,
            "plan": plan,
            "issues": list(issues),
            "status": status,
            "steps_provisional": bool(steps_provisional),
            "steps": [dict(step) for step in steps],
            "events": [dict(event) for event in events],
            "hold": hold,
            "checksum": "",
        }
    )


def append_event(data: dict, command: str, moment=None, *, step: str = "", frm: str = "", to: str = "") -> dict:
    """Append one bookkeeping event and return a full document with a fresh checksum (P2 kb.wrap).

    Single point for "记账命令给机器区留事件": callers must still `write()` the returned document.
    `moment` is supplied by the caller from `timekit` — this module never reads the wall clock on
    import, and a caller-supplied moment keeps tests deterministic. `kb.state --check` recognizes
    any command in `task_state.KNOWN_EVENT_COMMANDS`; bookkeeping events leave `step` empty.
    """
    moment = moment or timekit.now()
    canonical = _validate(data)
    canonical["events"] = [
        *canonical["events"],
        {
            "time": _stamp(moment),
            "command": command,
            "step": step,
            "from": frm,
            "to": to
        },
    ]
    return document(canonical)


def make_steps(ids, moment=None) -> list[dict]:
    """Render provisional open steps from kebab ids; timestamp from timekit."""
    moment = moment or timekit.now()
    return [{"id": step_id, "state": "open", "evidence": "", "updated": _stamp(moment)} for step_id in ids]


def merge(
    existing: dict,
    *,
    key: str | None = None,
    plan: str = "",
    issues=(),
    steps=(),
    steps_provisional: bool | None = None,
) -> dict:
    """Merge by step id: done steps keep their state/evidence/updated; new ids append.

    `plan` and `issues` only grow - a later issue must not erase a plan link and
    a later plan must not erase already-claimed issues. `key` is the task identity:
    `None` keeps the existing value, an equal value is a no-op, a different value
    is rejected (merge never silently rebinds a task to another identity).
    """
    data = _validate(existing)
    if key is not None and key != data["key"]:
        raise ValueError(f"task key mismatch: existing {data['key']!r} != requested {key!r}")
    if plan and plan != data["plan"]:
        data["plan"] = plan
    for ref in issues:
        if ref not in data["issues"]:
            data["issues"].append(ref)
    by_id = {step["id"]: step for step in data["steps"]}
    for step in steps:
        if step["id"] not in by_id:
            data["steps"].append(dict(step))
            by_id[step["id"]] = step
    if steps_provisional is not None:
        # Once a plan has defined real steps, a later issue must not mark the zone
        # provisional again (monotonic: False never flips back to True).
        data["steps_provisional"] = bool(data["steps_provisional"] and steps_provisional)
    return document(data)


def progress_status(data: dict) -> str:
    """Derive the machine-driven 4-word status from steps + hold (P1, plan §01 I4).

    Single point shared by `kb.step` (write side) and `kb.state --check` (read side):
    - no step has left `open` -> `Open` (a `hold` alone never claims work);
    - a `blocked` step or a non-empty `hold` -> `In Progress` (never auto-`Done`);
    - every step `done` **with evidence** and no hold -> `Done`;
    - otherwise -> `In Progress`.
    """
    canonical = _canonical(data)
    steps = canonical["steps"]
    if not steps or all(step["state"] == "open" for step in steps):
        return "Open"
    if canonical["hold"] or any(step["state"] == "blocked" for step in steps):
        return "In Progress"
    if all(step["state"] == "done" and step["evidence"] for step in steps):
        return "Done"
    return "In Progress"


def refs_of(data: dict) -> list[str]:
    """Outgoing claim-chain refs: the plan plus every companion issue."""
    canonical = _canonical(data)
    refs = []
    for ref in [canonical["plan"], *canonical["issues"]]:
        if ref and ref not in refs:
            refs.append(ref)
    return refs


def read(path: Path) -> dict:
    """Read, validate **and verify** a task YAML — the shared gate for every writer.

    A stored checksum that does not match the content means the machine zone was
    hand-edited. Refusing here (instead of letting a writer recompute the
    checksum) is what prevents `kb.step` / `kb.state --hold` / `kb.status Dropped`
    / `kb.new` merge from laundering a tampered file. `kb.state --check` catches
    the same ValueError and stays red. Read-only tolerant views use
    `read_lenient()` instead and never verify.
    """
    try:
        loaded = yaml.safe_load(path.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError) as exc:
        raise ValueError(f"cannot read task YAML {path}: {exc}") from exc
    if not isinstance(loaded, dict):
        raise ValueError(f"task YAML must be a mapping: {path}")
    data = _validate(loaded)
    data["checksum"] = str(loaded.get("checksum", ""))
    if not verify_checksum(data):
        raise ValueError(
            f"task YAML checksum mismatch (tampered/hand-edited): {path} —— "
            "refuse to load into a write path; run kb.state --check for details"
        )
    return data


def read_lenient(path: Path) -> dict:
    """Read a task YAML for read-only views without schema validation (F7).

    Returns a canonical-shaped dict so views can still see topic/status/refs and
    report problems instead of crashing with a traceback. Validation stays
    authoritative in read()/document() for writers. Bad status passes through
    so the status-vocabulary checker in gen_doc_map can flag it.
    """
    try:
        loaded = yaml.safe_load(path.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError):
        loaded = None
    if not isinstance(loaded, dict):
        loaded = {}
    try:
        return _canonical(loaded)
    except (AttributeError, TypeError, ValueError):
        return _canonical({})


def write(path: Path, data: dict) -> None:
    """Write one document with LF endings; no partial file on validation failure."""
    payload = document(data)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        yaml.safe_dump(payload, sort_keys=False, allow_unicode=True, default_flow_style=False, width=1000),
        encoding="utf-8",
        newline="\n",
    )


def find_for_topic(mb: Path, topic: str) -> Path | None:
    """Find the task YAML whose `topic` equals the doc-topic primary key."""
    tasks = mb / "tasks"
    if not tasks.is_dir():
        return None
    for path in sorted(tasks.glob("*.yaml")):
        if path.name.startswith("_"):
            continue
        if read(path)["topic"] == topic:
            return path
    return None


if __name__ == "__main__":
    raise SystemExit("task_yaml is a library; use commands run kb.new / kb.time")
