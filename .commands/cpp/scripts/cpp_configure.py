#!/usr/bin/env python3
"""commands run cpp.configure wrapper."""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "src-cpp" / "tools" / "build"))
import configure  # noqa: E402

if __name__ == "__main__":
    raise SystemExit(configure.main(sys.argv[1:]))
