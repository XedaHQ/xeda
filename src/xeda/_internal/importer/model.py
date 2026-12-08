"""Data models for `xeda import`."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


@dataclass(frozen=True)
class Provenance:
    """Records where an inferred field value came from."""

    field: str
    value: Any
    source: str
    line: int | None = None
    note: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "field": self.field,
            "value": self.value,
            "source": self.source,
            "line": self.line,
            "note": self.note,
        }


@dataclass(frozen=True)
class UnresolvedItem:
    """Records an external dependency, variable, or ambiguity that could not be resolved statically."""

    kind: str
    name: str
    reason: str
    source: str | None = None
    line: int | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "kind": self.kind,
            "name": self.name,
            "reason": self.reason,
            "source": self.source,
            "line": self.line,
        }


@dataclass(frozen=True)
class ImportCandidate:
    """A discovered HDL design candidate ready to render as Xeda YAML."""

    name: str
    root_dir: Path
    design_file: str
    language: str
    rtl_sources: tuple[str, ...] = ()
    rtl_top: str | None = None
    rtl_defines: dict[str, Any] = field(default_factory=dict)
    rtl_includes: tuple[str, ...] = ()
    rtl_clock_port: str | None = None
    rtl_clock_inferred: bool = False
    tb_sources: tuple[str, ...] = ()
    tb_top: str | None = None
    tb_defines: dict[str, Any] = field(default_factory=dict)
    tb_cocotb: bool = False
    flows: dict[str, dict[str, Any]] = field(default_factory=dict)
    targets: dict[str, dict[str, Any]] = field(default_factory=dict)
    language_settings: dict[str, Any] = field(default_factory=dict)
    excluded_files: tuple[tuple[str, str], ...] = ()
    provenance: tuple[Provenance, ...] = ()
    unresolved: tuple[UnresolvedItem, ...] = ()
    warnings: tuple[str, ...] = ()
    incomplete: bool = False
    description: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "root_dir": str(self.root_dir),
            "design_file": self.design_file,
            "language": self.language,
            "incomplete": self.incomplete,
            "rtl": {
                "sources": list(self.rtl_sources),
                "top": self.rtl_top,
                "defines": dict(self.rtl_defines),
                "includes": list(self.rtl_includes),
                "clock_port": self.rtl_clock_port,
                "clock_inferred": self.rtl_clock_inferred,
            },
            "tb": {
                "sources": list(self.tb_sources),
                "top": self.tb_top,
                "defines": dict(self.tb_defines),
                "cocotb": self.tb_cocotb,
            },
            "flows": self.flows,
            "targets": self.targets,
            "language_settings": self.language_settings,
            "excluded_files": [
                {"file": path, "reason": reason} for path, reason in self.excluded_files
            ],
            "provenance": [p.to_dict() for p in self.provenance],
            "unresolved": [u.to_dict() for u in self.unresolved],
            "warnings": list(self.warnings),
        }


@dataclass(frozen=True)
class ImportReport:
    """Full result of analyzing a directory for `xeda import`."""

    root: Path
    project_mode: bool
    single_file: bool
    candidates: tuple[ImportCandidate, ...]
    skipped_dirs: tuple[tuple[str, str], ...] = ()
    warnings: tuple[str, ...] = ()
    probe_used: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_version": 1,
            "root": str(self.root),
            "project_mode": self.project_mode,
            "single_file": self.single_file,
            "probe_used": self.probe_used,
            "candidates": [c.to_dict() for c in self.candidates],
            "skipped_dirs": [{"dir": d, "reason": reason} for d, reason in self.skipped_dirs],
            "warnings": list(self.warnings),
        }
