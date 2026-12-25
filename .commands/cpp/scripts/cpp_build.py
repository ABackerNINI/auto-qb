#!/usr/bin/env python3
"""commands run cpp.build wrapper."""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "src-cpp" / "tools" / "build"))
import build  # noqa: E402

if __name__ == "__main__":
    raise SystemExit(build.main(sys.argv[1:]))
