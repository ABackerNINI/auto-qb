#!/usr/bin/env python3
"""commands run gtm-cpp.check wrapper: 入库二进制对当前源码的指纹核对。"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "tools" / "global-traffic-monitor-cpp" / "scripts"))
import check_binaries  # noqa: E402

if __name__ == "__main__":
    raise SystemExit(check_binaries.main(sys.argv[1:]))
