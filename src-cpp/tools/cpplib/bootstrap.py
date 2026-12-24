"""Shared bootstrap for src-cpp real-machine tooling.

The C++ rewrite slice ``baseline`` reuses the existing Python real-machine
harness (``tests/real/lib``) and the product under test (``src/auto_qb``).
It must NOT modify either tree.  This module only fixes import paths and
the interpreter; all port/path/whitelist knowledge stays the single source
of truth in ``tests/real/lib/env_registry.py`` and ``guard.py``.
"""
from __future__ import annotations

import sys
from pathlib import Path

# src-cpp/tools/cpplib/bootstrap.py -> parents[3] = repository root
TOOLS_DIR = Path(__file__).resolve().parents[1]
SRC_CPP_DIR = TOOLS_DIR.parent
REPO_ROOT = SRC_CPP_DIR.parent
REAL_DIR = REPO_ROOT / "tests" / "real"
SRC_DIR = REPO_ROOT / "src"
VENV_PY = REPO_ROOT / ".venv" / "Scripts" / "python.exe"

_PREPARED = False


def prepare_imports() -> None:
    """Insert tests/real and src on sys.path (idempotent)."""
    global _PREPARED
    if _PREPARED:
        return
    for p in (str(REAL_DIR), str(SRC_DIR), str(REPO_ROOT)):
        if p not in sys.path:
            sys.path.insert(0, p)
    _PREPARED = True


def python_executable() -> str:
    """Prefer the repository venv interpreter (deps: auto_qb, qbittorrent-api)."""
    if VENV_PY.is_file():
        return str(VENV_PY)
    return sys.executable
