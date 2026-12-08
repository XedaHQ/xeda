"""CLI commands for inspecting and validating Xeda projects and design files.

`list-designs` lists the designs declared in a project file (`xedaproject.yaml`, `.yml`, `.toml`),
showing each design's source file, top modules, languages, and targets.

`validate` checks one design file or every design (and target) of a project file without running
any EDA tool. It reports YAML parse errors, schema errors, missing source files, and unknown flow
names with clickable `path:line:col` locations when available.

The module imports only what `click` needs to declare the commands. Heavy models load inside the
command callbacks so CLI startup stays fast.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import TYPE_CHECKING, Any, Optional

import click

from .cli_types import output_format_option

if TYPE_CHECKING:
    from .design import Design

__all__ = ["add_project_commands", "format_diagnostic_line"]


def _display_path(path: Path | str | None, cwd: Path) -> str:
    """Return `path` relative to `cwd` when inside or near it, else as an absolute path."""
    if path is None:
        return "<unknown>"
    resolved = Path(path).resolve()
    try:
        return str(resolved.relative_to(cwd))
    except ValueError:
        rel = os.path.relpath(resolved, cwd)
        return rel if not rel.startswith("../../../") else str(resolved)


def format_diagnostic_line(
    path: str | None,
    line: int | None,
    column: int | None,
    severity: str,
    message: str,
    *,
    code: str | None = None,
    color: bool = False,
) -> str:
    """Render one IDE-clickable diagnostic line: `path:line:col: severity [code]: message`.

    Keeps the `path:line:col` prefix free of ANSI escapes so terminal link detectors always match.
    """
    loc = path or "<input>"
    if line is not None:
        loc = f"{loc}:{line}"
        if column is not None:
            loc = f"{loc}:{column}"
    sev = severity
    if color:
        palette = {"error": "\033[1;31m", "warning": "\033[1;33m", "info": "\033[1;36m"}
        prefix = palette.get(severity, "")
        if prefix:
            sev = f"{prefix}{severity}\033[0m"
    tag = f" [{code}]" if code else ""
    return f"{loc}: {sev}{tag}: {message}"


def _use_color() -> bool:
    if os.environ.get("NO_COLOR") is not None:
        return False
    if os.environ.get("FORCE_COLOR"):
        return True
    return sys.stdout.isatty()


def _lookup_position(
    positions: dict[str, tuple[int, int]], field_path: str | None
) -> tuple[int | None, int | None]:
    """Find the most specific 1-based `(line, column)` recorded for dotted `field_path`."""
    if not field_path or not positions:
        return None, None
    key = field_path.replace(" -> ", ".")
    while key:
        if key in positions:
            return positions[key]
        if "." not in key:
            break
        key = key.rsplit(".", 1)[0]
    return None, None


def _design_languages(design: Design) -> list[str]:
    """Return sorted unique language names present in a design's RTL and testbench sources."""
    from .design import LANGUAGE_TYPES, SourceType

    langs: set[str] = set()
    for part in (design.rtl, design.tb):
        for src in part.sources:
            if isinstance(src.type, SourceType) and src.type in LANGUAGE_TYPES:
                langs.add(src.type.name)
    return sorted(langs)


def _design_summary(
    design: Design,
    *,
    file: Path | None,
    project_root: Path,
) -> dict[str, Any]:
    rel_file = (
        str(Path(os.path.relpath(file.resolve(), project_root))) if file is not None else None
    )
    tb_top = list(design.tb.top) if design.tb.top else []
    return {
        "name": design.name,
        "file": rel_file,
        "rtl_top": design.rtl.top,
        "tb_top": tb_top[0] if len(tb_top) == 1 else (tb_top or None),
        "languages": _design_languages(design),
        "targets": list(design.targets),
        "description": design.description,
        "valid": True,
        "error": None,
    }


def _collect_list_designs(xedaproject: Optional[str]) -> dict[str, Any]:
    from xeda.errors import DesignError, ProjectError

    from .project import Project
    from .xedaproject import PROJECT_FILE_NAMES, resolve_project_file

    project_path = resolve_project_file(xedaproject)
    if project_path is None:
        raise ProjectError(
            "No project file found in the current directory. Pass --xedaproject FILE, "
            f"or keep one ({', '.join(PROJECT_FILE_NAMES)}) here.",
            code="project_file_not_found",
        )
    project = Project.load(project_path)
    designs_out: list[dict[str, Any]] = []
    for entry in project._entries:  # pylint: disable=protected-access
        rel_file = (
            str(Path(os.path.relpath(entry.file.resolve(), project.root)))
            if entry.file is not None
            else None
        )
        try:
            design = project.design(entry.name, target=None)
        except DesignError as exc:
            designs_out.append(
                {
                    "name": entry.name,
                    "file": rel_file,
                    "rtl_top": None,
                    "tb_top": None,
                    "languages": [],
                    "targets": [],
                    "description": None,
                    "valid": False,
                    "error": str(exc),
                }
            )
            continue
        designs_out.append(_design_summary(design, file=entry.file, project_root=project.root))
    return {
        "schema_version": 1,
        "project_file": str(project.path),
        "default_target": project.default_target,
        "run_root": str(project.run_root),
        "designs": designs_out,
    }


def _unknown_flow_diagnostics(
    flows_mapping: dict[str, Any],
    *,
    file_path: Path,
    cwd: Path,
    positions: dict[str, tuple[int, int]],
    prefix: str = "flows",
    design_name: str | None = None,
    target_name: str | None = None,
) -> list[dict[str, Any]]:
    import difflib

    from .flow_catalog import flow_names

    known = set(flow_names())
    diags: list[dict[str, Any]] = []
    rel = _display_path(file_path, cwd)
    for flow_name in flows_mapping:
        if flow_name in known:
            continue
        close = difflib.get_close_matches(flow_name, sorted(known), n=1)
        hint = f" (did you mean {close[0]!r}?)" if close else ""
        key_path = f"{prefix}.{flow_name}"
        line, col = _lookup_position(positions, key_path)
        diags.append(
            {
                "path": rel,
                "line": line,
                "column": col,
                "severity": "error",
                "code": "flow_not_found",
                "message": f"Unknown flow {flow_name!r}{hint}.",
                "design": design_name,
                "target": target_name,
            }
        )
    return diags


def _error_to_diagnostics(
    exc: Exception,
    *,
    fallback_path: Path | None,
    cwd: Path,
    positions_cache: dict[Path, dict[str, tuple[int, int]]],
    design_name: str | None = None,
    target_name: str | None = None,
    field_prefix: str = "",
) -> list[dict[str, Any]]:
    from .design import DesignFileParseError, DesignValidationError
    from .yaml_loader import yaml_key_positions

    def get_positions(path: Path | None) -> dict[str, tuple[int, int]]:
        if path is None or path.suffix not in (".yaml", ".yml"):
            return {}
        resolved = path.resolve()
        if resolved not in positions_cache:
            positions_cache[resolved] = yaml_key_positions(resolved)
        return positions_cache[resolved]

    if isinstance(exc, DesignFileParseError):
        err_path = Path(exc.file) if exc.file else fallback_path
        return [
            {
                "path": _display_path(err_path, cwd),
                "line": exc.line,
                "column": exc.column,
                "severity": "error",
                "code": exc.code,
                "message": exc.reason,
                "design": design_name,
                "target": target_name,
            }
        ]
    if isinstance(exc, DesignValidationError):
        err_path = Path(exc.file) if exc.file else fallback_path
        positions = get_positions(err_path)
        rel = _display_path(err_path, cwd)
        out: list[dict[str, Any]] = []
        for location, message, _context, err_type in exc.errors:
            dotted = location.replace(" -> ", ".") if location else None
            lookup = f"{field_prefix}.{dotted}" if field_prefix and dotted else dotted
            line, col = _lookup_position(positions, lookup)
            if line is None and field_prefix:
                line, col = _lookup_position(positions, field_prefix)
            text = f"{dotted}: {message}" if dotted else str(message or exc)
            out.append(
                {
                    "path": rel,
                    "line": line,
                    "column": col,
                    "severity": "error",
                    "code": exc.code if not err_type else str(exc.code),
                    "message": text,
                    "design": design_name,
                    "target": target_name,
                }
            )
        return out or [
            {
                "path": rel,
                "line": None,
                "column": None,
                "severity": "error",
                "code": exc.code,
                "message": str(exc),
                "design": design_name,
                "target": target_name,
            }
        ]
    err_path = getattr(exc, "path", None) or fallback_path
    code = getattr(exc, "code", "invalid_design")
    return [
        {
            "path": _display_path(err_path, cwd),
            "line": None,
            "column": None,
            "severity": "error",
            "code": str(code),
            "message": str(exc),
            "design": design_name,
            "target": target_name,
        }
    ]


def _validate_one_design(
    *,
    design_file: Path | None,
    project: Any | None,
    design_name: str | None,
    entry_index: int | None,
    target: str | None,
    all_targets: bool,
    cwd: Path,
    positions_cache: dict[Path, dict[str, tuple[int, int]]],
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    from xeda.errors import DesignError, ProjectError

    from .design import Design
    from .yaml_loader import yaml_key_positions

    diags: list[dict[str, Any]] = []
    source_file = design_file if design_file is not None else (project.path if project else None)
    field_prefix = (
        f"designs.{entry_index}" if design_file is None and entry_index is not None else ""
    )

    def get_positions(path: Path | None) -> dict[str, tuple[int, int]]:
        if path is None or path.suffix not in (".yaml", ".yml"):
            return {}
        resolved = path.resolve()
        if resolved not in positions_cache:
            positions_cache[resolved] = yaml_key_positions(resolved)
        return positions_cache[resolved]

    from .types import UNSET

    try:
        if design_file is not None and project is None:
            base = Design.load(design_file, target=target)
        else:
            assert project is not None and design_name is not None
            chosen_target: Any = UNSET if target is None else target
            base = project.design(design_name, target=chosen_target)
    except (DesignError, ProjectError) as exc:
        diags.extend(
            _error_to_diagnostics(
                exc,
                fallback_path=source_file,
                cwd=cwd,
                positions_cache=positions_cache,
                design_name=design_name,
                target_name=target,
                field_prefix=field_prefix,
            )
        )
        return (
            {
                "name": design_name or (design_file.stem if design_file else "<unknown>"),
                "file": _display_path(source_file, cwd),
                "targets_checked": [target] if target else [],
                "valid": False,
            },
            diags,
        )

    positions = get_positions(source_file)
    if source_file is not None:
        flow_prefix = f"{field_prefix}.flows" if field_prefix else "flows"
        diags.extend(
            _unknown_flow_diagnostics(
                dict(base.flows),
                file_path=source_file,
                cwd=cwd,
                positions=positions,
                prefix=flow_prefix,
                design_name=base.name,
                target_name=target,
            )
        )

    checked_targets: list[str] = [target] if target else []
    if target is None and all_targets:
        for tname in base.targets:
            checked_targets.append(tname)
            try:
                if design_file is not None and project is None:
                    tdesign = Design.load(design_file, target=tname)
                else:
                    assert project is not None and design_name is not None
                    tdesign = project.design(design_name, target=tname)
                if source_file is not None:
                    tprefix = (
                        f"{field_prefix}.targets.{tname}.flows"
                        if field_prefix
                        else f"targets.{tname}.flows"
                    )
                    target_only_flows = {
                        k: v for k, v in tdesign.flows.items() if k not in base.flows
                    }
                    diags.extend(
                        _unknown_flow_diagnostics(
                            target_only_flows,
                            file_path=source_file,
                            cwd=cwd,
                            positions=positions,
                            prefix=tprefix,
                            design_name=base.name,
                            target_name=tname,
                        )
                    )
            except (DesignError, ProjectError) as exc:
                t_field_prefix = (
                    f"{field_prefix}.targets.{tname}" if field_prefix else f"targets.{tname}"
                )
                diags.extend(
                    _error_to_diagnostics(
                        exc,
                        fallback_path=source_file,
                        cwd=cwd,
                        positions_cache=positions_cache,
                        design_name=base.name,
                        target_name=tname,
                        field_prefix=t_field_prefix,
                    )
                )

    return (
        {
            "name": base.name,
            "file": _display_path(source_file, cwd),
            "targets_checked": checked_targets,
            "valid": not diags,
        },
        diags,
    )


def _run_validate(
    *,
    design_file: Optional[str],
    xedaproject: Optional[str],
    design_name: Optional[str],
    target: Optional[str],
    all_targets: bool,
    cwd: Path,
) -> dict[str, Any]:
    from xeda.errors import ProjectError

    from .project import Project
    from .xedaproject import (
        PROJECT_FILE_NAMES,
        parent_project_hint,
        resolve_project_file,
    )
    from .yaml_loader import yaml_key_positions

    positions_cache: dict[Path, dict[str, tuple[int, int]]] = {}
    diagnostics: list[dict[str, Any]] = []
    designs_checked: list[dict[str, Any]] = []
    hint: str | None = None

    if design_file and design_name:
        raise click.UsageError("Give DESIGN or --design-name, not both.")

    if design_file is not None:
        path = Path(design_file)
        project_path = resolve_project_file(xedaproject, cwd)
        if project_path is None:
            hint = parent_project_hint(path, start_dir=cwd)
        summary, diags = _validate_one_design(
            design_file=path,
            project=None,
            design_name=None,
            entry_index=None,
            target=target,
            all_targets=all_targets,
            cwd=cwd,
            positions_cache=positions_cache,
        )
        designs_checked.append(summary)
        diagnostics.extend(diags)
        return {
            "schema_version": 1,
            "valid": not diagnostics,
            "project_file": None,
            "designs": designs_checked,
            "diagnostics": diagnostics,
            "hint": hint,
        }

    project_path = resolve_project_file(xedaproject, cwd)
    if project_path is None:
        raise ProjectError(
            "No design or project file found. Give a design file, pass --xedaproject FILE, "
            f"or keep one ({', '.join(PROJECT_FILE_NAMES)}) in the current directory.",
            code="project_file_not_found",
        )
    try:
        project = Project.load(project_path)
    except ProjectError as exc:
        diagnostics.extend(
            _error_to_diagnostics(
                exc,
                fallback_path=project_path,
                cwd=cwd,
                positions_cache=positions_cache,
            )
        )
        return {
            "schema_version": 1,
            "valid": False,
            "project_file": str(project_path.resolve()),
            "designs": [],
            "diagnostics": diagnostics,
            "hint": None,
        }

    # Check shared project-level flow names too.
    if project.path.suffix in (".yaml", ".yml"):
        positions_cache[project.path.resolve()] = yaml_key_positions(project.path)
    diagnostics.extend(
        _unknown_flow_diagnostics(
            dict(project.flows),
            file_path=project.path,
            cwd=cwd,
            positions=positions_cache.get(project.path.resolve(), {}),
            prefix="flows",
        )
    )

    entries = list(enumerate(project._entries))  # pylint: disable=protected-access
    if design_name is not None:
        matched = [(i, e) for i, e in entries if e.name == design_name]
        if not matched:
            project._entry(design_name)  # pylint: disable=protected-access  # raises ProjectError
        entries = matched

    for idx, entry in entries:
        summary, diags = _validate_one_design(
            design_file=entry.file,
            project=project,
            design_name=entry.name,
            entry_index=idx,
            target=target,
            all_targets=all_targets,
            cwd=cwd,
            positions_cache=positions_cache,
        )
        designs_checked.append(summary)
        diagnostics.extend(diags)

    return {
        "schema_version": 1,
        "valid": not diagnostics,
        "project_file": str(project.path),
        "designs": designs_checked,
        "diagnostics": diagnostics,
        "hint": None,
    }


def add_project_commands(
    cli: click.Group, command_cls: type[click.Command], context_settings: dict[str, Any]
) -> None:
    """Register `list-designs` and `validate` on `cli`."""

    @cli.command(
        "list-designs",
        cls=command_cls,
        context_settings=context_settings,
        short_help="List the designs in a Xeda project file.",
    )
    @click.option(
        "--xedaproject",
        type=click.Path(exists=False, dir_okay=False),
        default=None,
        help="Path to Xeda project file. By default, discover xedaproject.yaml, .yml or .toml.",
    )
    @output_format_option()
    def list_designs(xedaproject: Optional[str], output_format: str, json_flag: bool) -> None:
        """List every design declared in a Xeda project file, with its source file, tops,
        languages, and targets."""
        from rich.markup import escape

        from xeda.errors import ProjectError

        from .cli_utils import (
            emit_structured,
            failure_document,
            info_table,
            machine_readable_mode,
            resolve_format,
        )
        from .console import console

        fmt = resolve_format(output_format, json_flag)
        if fmt != "table":
            machine_readable_mode()
        try:
            doc = _collect_list_designs(xedaproject)
        except ProjectError as exc:
            if fmt != "table":
                emit_structured(failure_document(exc.code, str(exc)), fmt)
            else:
                click.echo(f"Error: {exc}", err=True)
            sys.exit(2)
        if fmt != "table":
            emit_structured(
                doc if fmt == "json" else doc["designs"],
                fmt,
                records=doc["designs"],
            )
            return
        table = info_table(
            f"Designs in {Path(doc['project_file']).name}",
            [
                ("Design", {"header_style": "bold green", "style": "bold", "no_wrap": True}),
                ("File", {}),
                ("Languages", {}),
                ("RTL top", {}),
                ("TB top", {}),
                ("Targets", {}),
            ],
        )
        for item in doc["designs"]:
            tb = item["tb_top"]
            tb_text = ", ".join(tb) if isinstance(tb, list) else (tb or "-")
            if not item["valid"]:
                table.add_row(
                    escape(item["name"]),
                    escape(item["file"] or "(inline)"),
                    "[red]invalid[/red]",
                    "-",
                    "-",
                    escape(str(item["error"] or "")),
                )
            else:
                table.add_row(
                    escape(item["name"]),
                    escape(item["file"] or "(inline)"),
                    escape(", ".join(item["languages"]) or "-"),
                    escape(item["rtl_top"] or "-"),
                    escape(tb_text),
                    escape(", ".join(item["targets"]) or "-"),
                )
        console.print(table)

    @cli.command(
        "validate",
        cls=command_cls,
        context_settings=context_settings,
        short_help="Validate a design file or every design in a project.",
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
        help="Validate only this design from the project file.",
    )
    @click.option(
        "--target",
        default=None,
        help="Validate only this target overlay.",
    )
    @click.option(
        "--all-targets/--no-all-targets",
        default=True,
        show_default=True,
        help="Validate every target overlay declared in each design.",
    )
    @click.option(
        "--json",
        "json_flag",
        is_flag=True,
        default=False,
        help="Write a machine-readable JSON validation report to stdout.",
    )
    def validate(
        design_file: Optional[str],
        xedaproject: Optional[str],
        design_name: Optional[str],
        target: Optional[str],
        all_targets: bool,
        json_flag: bool,
    ) -> None:
        """Validate a design file or a project file without running any EDA tool.

        Checks YAML/TOML/JSON syntax, design schema, source file existence, target overlays, and
        flow names. Prints IDE-clickable `path:line:col` diagnostics on errors.
        """
        from xeda.errors import ProjectError

        from .cli_utils import emit_structured, failure_document, machine_readable_mode

        if json_flag:
            machine_readable_mode()
        cwd = Path.cwd()
        try:
            report = _run_validate(
                design_file=design_file,
                xedaproject=xedaproject,
                design_name=design_name,
                target=target,
                all_targets=all_targets,
                cwd=cwd,
            )
        except ProjectError as exc:
            if json_flag:
                emit_structured(failure_document(exc.code, str(exc)), "json")
            else:
                click.echo(f"Error: {exc}", err=True)
            sys.exit(2)

        if json_flag:
            emit_structured(report, "json")
            sys.exit(0 if report["valid"] else 1)

        if report.get("hint"):
            click.echo(f"INFO: {report['hint']}", err=True)

        color = _use_color()
        for diag in report["diagnostics"]:
            click.echo(
                format_diagnostic_line(
                    diag["path"],
                    diag["line"],
                    diag["column"],
                    diag["severity"],
                    diag["message"],
                    code=diag["code"],
                    color=color,
                )
            )
        count = len(report["designs"])
        errors = len(report["diagnostics"])
        noun = "design" if count == 1 else "designs"
        err_noun = "error" if errors == 1 else "errors"
        if report["valid"]:
            click.echo(f"Validated {count} {noun} (0 errors).")
            return
        click.echo(f"Validation failed for {count} {noun} ({errors} {err_noun}).", err=True)
        sys.exit(1)
