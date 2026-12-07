"""Data types for fast Xeda linting diagnostics and results."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Literal

Severity = Literal["error", "warning", "info"]
LintOutcome = Literal["passed", "failed", "skipped"]


@dataclass(frozen=True, kw_only=True)
class Diagnostic:
    """One parsed tool diagnostic, normalized to caller-clickable paths."""

    path: str | None
    line: int | None
    column: int | None
    severity: Severity
    code: str | None
    message: str
    tool: str
    details: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return {
            "path": self.path,
            "line": self.line,
            "column": self.column,
            "severity": self.severity,
            "code": self.code,
            "message": self.message,
            "tool": self.tool,
            "details": list(self.details),
        }


@dataclass(frozen=True, kw_only=True)
class LintResult:
    """Outcome and diagnostics for linting one design with one tool."""

    design_name: str
    target: str | None
    tool: str
    outcome: LintOutcome
    diagnostics: tuple[Diagnostic, ...]
    elapsed_s: float
    error: str | None = None
    unparsed_output: str = ""

    @property
    def error_count(self) -> int:
        return sum(1 for d in self.diagnostics if d.severity == "error")

    @property
    def warning_count(self) -> int:
        return sum(1 for d in self.diagnostics if d.severity == "warning")

    def to_dict(self) -> dict[str, Any]:
        return {
            "design_name": self.design_name,
            "target": self.target,
            "tool": self.tool,
            "outcome": self.outcome,
            "errors": self.error_count,
            "warnings": self.warning_count,
            "elapsed": f"{self.elapsed_s:.3f} s",
            "error": self.error,
            "diagnostics": [d.to_dict() for d in self.diagnostics],
            "unparsed_output": self.unparsed_output or None,
        }
