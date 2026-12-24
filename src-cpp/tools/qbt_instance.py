#!/usr/bin/env python
"""Manage the white-listed real-machine qB test instance for C++ golden/baseline.

Subcommands:
  status   print whitelist/version/online/fake-seed counts (default)
  up       start via the shared tests/real runner (explorer launch, idempotent)
  down     graceful WebAPI app/shutdown via the shared runner (no taskkill)
  reset    delete every real-fake torrent WITH its data and the dedicated
           cpp-golden category; never touches non-fake torrents. Idempotent.

Examples (PowerShell):
  .venv\\Scripts\\python.exe src-cpp\\tools\\qbt_instance.py status
  .venv\\Scripts\\python.exe src-cpp\\tools\\qbt_instance.py --port 56590 up
  .venv\\Scripts\\python.exe src-cpp\\tools\\qbt_instance.py reset --yes
  .venv\\Scripts\\python.exe src-cpp\\tools\\qbt_instance.py --port 56590 down

The default port is the secondary instance (56590 on env 2), the empty draft
library that tests/real/lib/app.py derives product configs for.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

# Allow `python src-cpp/tools/qbt_instance.py` without installation.
sys.path.insert(0, str(Path(__file__).resolve().parent))

from cpplib import qbctl  # noqa: E402
from cpplib.bootstrap import prepare_imports  # noqa: E402

prepare_imports()
from lib import guard  # noqa: E402


def _port(args: argparse.Namespace) -> int:
    return args.port or qbctl.default_port()


def cmd_status(args: argparse.Namespace) -> int:
    info = qbctl.status(_port(args))
    if args.json:
        print(json.dumps(info.__dict__, ensure_ascii=False, indent=2))
        return 0 if info.online else 1
    print(f"[{info.env_id}/{info.machine}] port={info.port} exe={info.exe}")
    if not info.pid:
        print("  state=DOWN (not listening)")
        return 0
    print(f"  pid={info.pid} image={info.image}")
    print(f"  version={info.version} connection={info.connection}")
    print(f"  torrents={info.total} real-fake={info.fake}")
    return 0 if info.online else 1


def cmd_up(args: argparse.Namespace) -> int:
    port = _port(args)
    if qbctl.listening(port) is not None:
        print(f"[skip] {port} already listening")
        return 0
    return qbctl.up(port)


def cmd_down(args: argparse.Namespace) -> int:
    return qbctl.down(_port(args))


def cmd_reset(args: argparse.Namespace) -> int:
    port = _port(args)
    if not args.yes:
        print(f"[dry-run] reset {port} would delete all '{guard.REAL_FAKE_TAG}' "
              "torrents with files and category "
              f"'{args.category or qbctl.GOLDEN_CATEGORY}'. Re-run with --yes.")
        info = qbctl.status(port)
        print(f"[plan ] currently {info.fake} fake torrents")
        return 0
    if qbctl.listening(port) is None:
        if args.no_start:
            print(f"[FAIL] {port} is down and --no-start given", file=sys.stderr)
            return 1
        print(f"[..] {port} not listening; starting first")
        rc = qbctl.up(port)
        if rc != 0:
            return rc
    purge = [Path(p) for p in (args.purge_root or [])]
    result = qbctl.reset_fakes(
        port,
        delete_files=not args.keep_data,
        category=args.category if args.category != "__none__" else None,
        purge_roots=purge,
        yes=True,
    )
    print(f"[ok] reset {port}: deleted {len(result['deleted_torrents'])} "
          f"fake torrents; category_deleted={result['category_deleted']}; "
          f"purged={len(result['purged_roots'])} roots")
    for item in result["deleted_torrents"]:
        print(f"  - {item['hash'][:12]} {item['name']}")
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="qbt_instance", description=__doc__,
                               formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--port", type=int, choices=list(guard.WHITELIST_PORTS),
                  help="whitelisted port (default: secondary)")
    sub = p.add_subparsers(dest="cmd", required=True)

    sp = sub.add_parser("status", help="instance status")
    sp.add_argument("--json", action="store_true")
    sp.set_defaults(fn=cmd_status)

    up = sub.add_parser("up", help="start via shared real.up")
    up.set_defaults(fn=cmd_up)

    down = sub.add_parser("down", help="graceful shutdown via shared real.down")
    down.set_defaults(fn=cmd_down)

    rs = sub.add_parser("reset", help="delete real-fake torrents + our category")
    rs.add_argument("--yes", action="store_true", help="really delete (default dry-run)")
    rs.add_argument("--keep-data", action="store_true",
                    help="delete torrent entries but keep downloaded files")
    rs.add_argument("--category", default=qbctl.GOLDEN_CATEGORY,
                    help="dedicated category to also delete (default %(default)s); "
                         "pass __none__ to skip category cleanup")
    rs.add_argument("--purge-root", action="append", default=[],
                    help="additional managed scratch dir to remove after qB delete "
                         "(strictly contained; repeatable)")
    rs.add_argument("--no-start", action="store_true",
                    help="do not auto-start a down instance")
    rs.add_argument("--json", action="store_true")
    rs.set_defaults(fn=cmd_reset)
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return args.fn(args)
    except Exception as exc:  # noqa: BLE001 - CLI boundary: report and fail
        print(f"[FAIL] {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
