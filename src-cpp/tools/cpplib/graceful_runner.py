"""Graceful-stop runner for the auto-qb product child process.

The product CLI runs in the main thread.  A daemon watchdog watches for a
``stop.flag`` next to this file (or a wall-clock timeout) and raises SIGTERM,
which the product's own handler turns into a graceful shutdown + state flush.
This mirrors the watchdog idea in tests/real/lib/app.py but adds a sentinel so
the capture/baseline driver can stop early.
"""
from __future__ import annotations

import signal
import sys
import threading
import time
from pathlib import Path


def _watchdog(flag: Path, timeout: float) -> None:
    deadline = time.time() + timeout
    while time.time() < deadline:
        if flag.exists():
            break
        time.sleep(0.2)
    signal.raise_signal(signal.SIGTERM)


def main() -> int:
    cfg = sys.argv[1]
    timeout = float(sys.argv[2])
    flag = Path(__file__).with_name("stop.flag")
    threading.Thread(target=_watchdog, args=(flag, timeout), daemon=True).start()

    # The timeout is a runner-only argument; remove it so argparse sees the
    # positional config path (mirrors tests/real/lib/app.py).
    sys.argv.pop(2)
    from auto_qb import cli

    return cli.main() or 0


if __name__ == "__main__":
    raise SystemExit(main())
