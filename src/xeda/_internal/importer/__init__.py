"""Existing HDL project importer for `xeda import`.

Imports stay lazy at package import time so `from .importer.cli import add_import_command`
keeps CLI startup light.
"""

from __future__ import annotations

from importlib import import_module
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from .cli import add_import_command as add_import_command
    from .discovery import analyze_path as analyze_path
    from .emit import (
        EmitResult as EmitResult,
        emit_import as emit_import,
        plan_import_files as plan_import_files,
        render_design_yaml as render_design_yaml,
    )
    from .model import (
        ImportCandidate as ImportCandidate,
        ImportReport as ImportReport,
        Provenance as Provenance,
        UnresolvedItem as UnresolvedItem,
    )

_LAZY = {
    "add_import_command": ".cli",
    "analyze_path": ".discovery",
    "EmitResult": ".emit",
    "emit_import": ".emit",
    "plan_import_files": ".emit",
    "render_design_yaml": ".emit",
    "ImportCandidate": ".model",
    "ImportReport": ".model",
    "Provenance": ".model",
    "UnresolvedItem": ".model",
}

__all__ = sorted(_LAZY)


def __getattr__(name: str) -> Any:
    mod_name = _LAZY.get(name)
    if mod_name is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    val = getattr(import_module(mod_name, __name__), name)
    globals()[name] = val
    return val
