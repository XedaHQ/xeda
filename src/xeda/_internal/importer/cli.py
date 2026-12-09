"""CLI command `xeda import`.

Imports only `click` at module import time so CLI startup stays fast.
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any, Optional, Tuple

import click


def add_import_command(
    cli: click.Group, command_cls: type[click.Command], context_settings: dict[str, Any]
) -> None:
    """Register `xeda import` on `cli`."""

    @cli.command(
        "import",
        cls=command_cls,
        context_settings=context_settings,
        short_help="Import existing HDL sources into Xeda YAML design or project files.",
    )
    @click.argument(
        "path",
        type=click.Path(exists=True, file_okay=False, path_type=Path),
        required=False,
        default=None,
    )
    @click.option(
        "--project",
        is_flag=True,
        default=False,
        help="Scan subdirectories and generate a multi-design `xedaproject.yaml` (hybrid layout).",
    )
    @click.option(
        "--single-file",
        is_flag=True,
        default=False,
        help="Inline all imported designs into one `xedaproject.yaml` instead of per-folder files.",
    )
    @click.option(
        "--name",
        default=None,
        help="Override the design name when importing a single design directory.",
    )
    @click.option(
        "--register-in",
        type=click.Path(exists=False, dir_okay=False, path_type=Path),
        default=None,
        help="Register a single imported design in an existing `xedaproject.yaml`.",
    )
    @click.option(
        "--probe-make",
        is_flag=True,
        default=False,
        help="Opt-in Tier 2: invoke `make` (variable query and `make -n -B`) to resolve dynamic "
        "Makefile variables (warning: `make` may execute `$(shell ...)`).",
    )
    @click.option(
        "--make-target",
        "make_targets",
        multiple=True,
        help="Makefile target(s) to probe with `make -n -B` (requires `--probe-make`).",
    )
    @click.option(
        "--dry-run",
        is_flag=True,
        default=False,
        help="Analyze and report what would be generated without writing any files.",
    )
    @click.option(
        "--force",
        is_flag=True,
        default=False,
        help="Overwrite existing Xeda YAML files.",
    )
    @click.option(
        "--json",
        "json_flag",
        is_flag=True,
        default=False,
        help="Write a machine-readable JSON import report (including provenance) to stdout.",
    )
    def import_cmd(
        path: Optional[Path],
        project: bool,
        single_file: bool,
        name: Optional[str],
        register_in: Optional[Path],
        probe_make: bool,
        make_targets: Tuple[str, ...],
        dry_run: bool,
        force: bool,
        json_flag: bool,
    ) -> None:
        """Analyze an existing HDL directory or repository and generate Xeda YAML files.

        Performs zero-execution static analysis of Makefiles, `.f` filelists, and HDL sources
        (SystemVerilog, Verilog, VHDL, Bluespec BSV/BH, and cocotb) by default. Pass `--dry-run
        --json` to inspect inferred fields, provenance, excluded files, and unresolved variables
        before writing anything.
        """
        from ..cli_utils import emit_structured, failure_document, machine_readable_mode
        from .discovery import analyze_path
        from .emit import emit_import

        if json_flag:
            machine_readable_mode()

        if make_targets and not probe_make:
            msg = "`--make-target` requires `--probe-make`."
            if json_flag:
                emit_structured(failure_document("invalid_option", msg), "json")
            else:
                click.echo(f"Error: {msg}", err=True)
            sys.exit(2)

        if register_in is not None and (project or single_file):
            msg = "`--register-in` cannot be combined with `--project` or `--single-file`."
            if json_flag:
                emit_structured(failure_document("invalid_option", msg), "json")
            else:
                click.echo(f"Error: {msg}", err=True)
            sys.exit(2)

        warned = False

        def _on_probe_start() -> None:
            nonlocal warned
            if not warned:
                from .makefile_probe import PROBE_WARNING

                warned = True
                click.echo(f"WARNING: {PROBE_WARNING}", err=True)

        try:
            target = path if path is not None else Path.cwd()
            report = analyze_path(
                target,
                project_mode=project or single_file,
                single_file=single_file,
                name=name,
                probe_make=probe_make,
                make_targets=make_targets,
                on_probe_start=_on_probe_start if probe_make else None,
            )
        except OSError as exc:
            if json_flag:
                emit_structured(failure_document("read_failed", str(exc)), "json")
            else:
                click.echo(f"Error: {exc}", err=True)
            sys.exit(1)

        if not report.candidates:
            msg = f"No HDL sources found under {report.root}."
            if json_flag:
                emit_structured(failure_document("no_sources", msg), "json")
            else:
                click.echo(f"Error: {msg}", err=True)
            sys.exit(1)

        try:
            emit_res = emit_import(
                report,
                dry_run=dry_run,
                force=force,
                register_in=register_in,
            )
        except OSError as exc:
            if json_flag:
                emit_structured(failure_document("emit_failed", str(exc)), "json")
            else:
                click.echo(f"Error: {exc}", err=True)
            sys.exit(1)

        doc = {
            **report.to_dict(),
            "dry_run": dry_run,
            "files": sorted(emit_res.files),
            "written": [str(p) for p in emit_res.written],
            "registered_in": str(emit_res.registered_in) if emit_res.registered_in else None,
            "validation_errors": list(emit_res.validation_errors),
        }
        if json_flag:
            emit_structured(doc, "json")
            if emit_res.validation_errors:
                sys.exit(1)
            return

        from .makefile_probe import PROBE_WARNING

        for w in report.warnings:
            if warned and w == PROBE_WARNING:
                continue
            click.echo(f"WARNING: {w}", err=True)

        verb = "Would write" if dry_run else "Wrote"
        complete = [c for c in report.candidates if not c.incomplete]
        incomplete = [c for c in report.candidates if c.incomplete]
        click.echo(
            f"Discovered {len(report.candidates)} design(s) "
            f"({len(complete)} ready, {len(incomplete)} incomplete draft(s))."
        )
        for cand in report.candidates:
            status = "INCOMPLETE" if cand.incomplete else "ready"
            tops = []
            if cand.rtl_top:
                tops.append(f"rtl.top={cand.rtl_top}")
            if cand.tb_top:
                tops.append(f"tb.top={cand.tb_top}")
            top_str = f" ({', '.join(tops)})" if tops else ""
            if report.project_mode and report.single_file:
                dest_label = (
                    "skipped in xedaproject.yaml"
                    if cand.incomplete
                    else f"xedaproject.yaml ({cand.name})"
                )
            else:
                dest_label = cand.design_file
            click.echo(f"  [{status}] {cand.name} -> {dest_label} [{cand.language}]{top_str}")
            for ex_file, ex_reason in cand.excluded_files:
                click.echo(f"    excluded {ex_file}: {ex_reason}")
            for item in cand.unresolved:
                click.echo(f"    unresolved [{item.kind}] {item.name}: {item.reason}")

        click.echo(f"{verb} {len(emit_res.files)} file(s):")
        for rel in sorted(emit_res.files):
            click.echo(f"  {rel}")
        if emit_res.registered_in:
            click.echo(f"Registered in {emit_res.registered_in}")
        if emit_res.validation_errors:
            for err in emit_res.validation_errors:
                click.echo(f"ERROR (validation): {err}", err=True)
            sys.exit(1)
