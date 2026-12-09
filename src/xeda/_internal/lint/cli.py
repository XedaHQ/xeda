"""CLI entry point for `xeda lint` — fast, IDE-friendly RTL and Bluespec linting.

Imports only `click` at module import time so CLI startup remains lightweight.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import Any, Optional

import click

__all__ = ["add_lint_command"]

_TOOL_CHOICES = ("auto", "bsc", "verilator", "slang", "nvc", "ghdl")


def _use_color() -> bool:
    if os.environ.get("NO_COLOR") is not None:
        return False
    if os.environ.get("FORCE_COLOR"):
        return True
    return sys.stdout.isatty()


def add_lint_command(
    cli: click.Group, command_cls: type[click.Command], context_settings: dict[str, Any]
) -> None:
    """Register `xeda lint` on `cli`."""

    @cli.command(
        "lint",
        cls=command_cls,
        context_settings=context_settings,
        short_help="Lint a design or project quickly with IDE-clickable diagnostics.",
    )
    @click.argument("design_file", metavar="[DESIGN]", required=False, default=None)
    @click.option(
        "--xedaproject",
        type=click.Path(exists=False, dir_okay=False),
        default=None,
        help="Path to Xeda project file. By default, discover xedaproject.yaml, .yml or .toml.",
    )
    @click.option(
        "--design-name",
        default=None,
        help="Lint this design from the project file.",
    )
    @click.option(
        "--all-designs",
        is_flag=True,
        default=False,
        help="Lint every design declared in the project file.",
    )
    @click.option(
        "--target",
        default=None,
        help="Select a named target overlay of the design.",
    )
    @click.option(
        "--tool",
        type=click.Choice(_TOOL_CHOICES),
        default="auto",
        show_default=True,
        help="Linter to run (`auto` picks from the design's HDL language).",
    )
    @click.option(
        "--tb",
        "include_tb",
        is_flag=True,
        default=False,
        help="Include testbench sources and testbench top when linting.",
    )
    @click.option(
        "--werror",
        is_flag=True,
        default=False,
        help="Treat warnings as errors (exit status 1).",
    )
    @click.option(
        "--json",
        "json_flag",
        is_flag=True,
        default=False,
        help="Write a machine-readable JSON lint report to stdout.",
    )
    def lint(
        design_file: Optional[str],
        xedaproject: Optional[str],
        design_name: Optional[str],
        all_designs: bool,
        target: Optional[str],
        tool: str,
        include_tb: bool,
        werror: bool,
        json_flag: bool,
    ) -> None:
        """Run fast HDL linting on a design or project without full flow-runner overhead.

        Prints diagnostics in IDE-clickable `path:line:col: severity [code]: message` format.
        Supports Bluespec (`bsc`), SystemVerilog/Verilog (`verilator`, `slang`), and VHDL
        (`nvc`, `ghdl`).
        """
        from xeda.errors import DesignError, ProjectError

        from ..cli_utils import emit_structured, failure_document, machine_readable_mode
        from ..design import Design
        from ..project import Project
        from ..project_cli import format_diagnostic_line
        from ..types import UNSET
        from ..xedaproject import PROJECT_FILE_NAMES, parent_project_hint, resolve_project_file
        from .adapters import lint_design
        from .types import LintResult

        if json_flag:
            machine_readable_mode()

        if design_file and (design_name or all_designs):
            raise click.UsageError("Give DESIGN, --design-name, or --all-designs, not both.")
        if design_name and all_designs:
            raise click.UsageError("Give --design-name or --all-designs, not both.")

        cwd = Path.cwd()
        designs: list[Design] = []
        hint: str | None = None
        project: Project | None = None

        try:
            if design_file is not None:
                project_path = resolve_project_file(xedaproject, cwd)
                if project_path is None:
                    hint = parent_project_hint(design_file, start_dir=cwd)
                elif xedaproject is not None:
                    project = Project.load(project_path)
                designs.append(Design.load(design_file, target=target))
            else:
                project_path = resolve_project_file(xedaproject, cwd)
                if project_path is None:
                    raise ProjectError(
                        "No design or project file found. Give a design file, pass "
                        f"--xedaproject FILE, or keep one ({', '.join(PROJECT_FILE_NAMES)}) here.",
                        code="project_file_not_found",
                    )
                project = Project.load(project_path)
                chosen_target: Any = UNSET if target is None else target
                if all_designs:
                    if not project.designs:
                        raise ProjectError(
                            f'Project "{project.path}" declares no designs.',
                            code="invalid_project",
                        )
                    for name in project.designs:
                        designs.append(project.design(name, target=chosen_target))
                else:
                    designs.append(
                        project.design(design_name if design_name else UNSET, target=chosen_target)
                    )
        except (DesignError, ProjectError) as exc:
            if json_flag:
                emit_structured(failure_document(exc.code, str(exc)), "json")
            else:
                click.echo(f"Error: {exc}", err=True)
            sys.exit(2)

        from ..remote.profile import config_directory

        local = None
        user_cfg = config_directory() / "config.yaml"
        proj_cfg = (
            project.path.with_name(f"{project.path.stem}.local.yaml")
            if project is not None
            else None
        )
        if user_cfg.is_file() or (proj_cfg is not None and proj_cfg.is_file()):
            from ..local_settings import local_settings

            try:
                local = local_settings(project)
            except ProjectError as exc:
                if json_flag:
                    emit_structured(failure_document(exc.code, str(exc)), "json")
                else:
                    click.echo(f"Error: {exc}", err=True)
                sys.exit(2)
        results: list[LintResult] = [
            lint_design(
                d,
                tool=tool,
                include_tb=include_tb,
                werror=werror,
                cwd=cwd,
                local=local,
            )
            for d in designs
        ]

        total_errors = sum(r.error_count for r in results)
        total_warnings = sum(r.warning_count for r in results)
        failed = sum(1 for r in results if r.outcome == "failed")
        passed = sum(1 for r in results if r.outcome == "passed")
        skipped = sum(1 for r in results if r.outcome == "skipped")
        overall = "failed" if failed else "passed"

        if json_flag:
            emit_structured(
                {
                    "schema_version": 1,
                    "outcome": overall,
                    "results": [r.to_dict() for r in results],
                    "summary": {
                        "designs": len(results),
                        "passed": passed,
                        "failed": failed,
                        "skipped": skipped,
                        "errors": total_errors,
                        "warnings": total_warnings,
                    },
                    "hint": hint,
                },
                "json",
            )
            sys.exit(0 if failed == 0 else 1)

        if hint:
            click.echo(f"INFO: {hint}", err=True)

        color = _use_color()
        for res in results:
            label = f"{res.design_name}[{res.target}]" if res.target else res.design_name
            if res.error and not res.diagnostics:
                click.echo(
                    f"{label} ({res.tool}): {res.outcome} - {res.error}",
                    err=res.outcome == "failed",
                )
                if res.unparsed_output:
                    for raw_line in res.unparsed_output.splitlines()[:10]:
                        click.echo(f"  {raw_line}", err=res.outcome == "failed")
                continue
            for diag in res.diagnostics:
                click.echo(
                    format_diagnostic_line(
                        diag.path,
                        diag.line,
                        diag.column,
                        diag.severity,
                        diag.message,
                        code=diag.code,
                        color=color,
                    )
                )
                for detail in diag.details[:3]:
                    click.echo(f"  {detail}")
            if (res.error or res.outcome == "failed") and res.unparsed_output:
                for raw_line in res.unparsed_output.splitlines()[:10]:
                    click.echo(f"  {raw_line}", err=res.outcome == "failed")
            err_tail = f" ({res.error})" if res.error else ""
            click.echo(
                f"{label} ({res.tool}): {res.outcome}{err_tail} — "
                f"{res.error_count} error(s), {res.warning_count} warning(s) "
                f"in {res.elapsed_s:.2f} s",
                err=res.outcome == "failed",
            )

        if failed:
            sys.exit(1)
