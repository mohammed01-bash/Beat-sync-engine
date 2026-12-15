"""Optional AI analysis back-ends (stems, neural beat tracking, structure).

Every heavy dependency is imported lazily through ``require`` so the core
engine works without ``requirements-ai.txt`` installed.
"""

from __future__ import annotations

import importlib
from types import ModuleType

INSTALL_HINT = "install the optional AI dependencies with: .venv/bin/pip install -r requirements-ai.txt"


class MissingDependencyError(RuntimeError):
    """An optional AI package needed by a flag is not installed."""


def require(module: str, feature: str, package: str | None = None) -> ModuleType:
    """Import ``module`` or raise ``MissingDependencyError`` naming ``feature`` and the install hint."""
    try:
        return importlib.import_module(module)
    except Exception as exc:  # ImportError, or a broken install crashing at import time
        name = package or module.split(".")[0]
        raise MissingDependencyError(
            f"{feature} needs the optional package '{name}' ({exc}); {INSTALL_HINT}"
        ) from exc


def available(module: str) -> bool:
    """True when ``module`` can be imported (no error raised)."""
    try:
        importlib.import_module(module)
        return True
    except Exception:  # missing, or installed but broken (e.g. a missing compiled extension)
        return False
