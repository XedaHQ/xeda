"""Utilities for the command-line interface."""

from __future__ import annotations

import json
import logging
import sys
import traceback
from contextlib import contextmanager
from datetime import timedelta
from importlib import import_module
from typing import (
    TYPE_CHECKING,
    Any,
    Dict,
    Iterable,
    Iterator,
    List,
    Mapping,
    NoReturn,
    Optional,
    Sequence,
    Tuple,
    Type,
    Union,
)

import click
from click_extra import Command as ColorizedCommand
from click_extra import Context as ColorizedContext
from click_extra import Group as ColorizedGroup
from click_extra import HelpFormatter, HelpTheme
from click_extra import Style as HelpStyle
from click_extra.theme import get_default_theme, set_default_theme
from rich import box
from rich.markup import escape
from rich.style import Style
from rich.table import Table
from rich.text import Text

from . import proc_utils
from .artifacts import iter_artifact_paths
from .cli_types import (
    ChainChoice as ChainChoice,
    DOCUMENT_FORMATS as DOCUMENT_FORMATS,
    FlowChoice as FlowChoice,
    OptionEatAll as OptionEatAll,
    OUTPUT_FORMATS as OUTPUT_FORMATS,
    TIER_NAMES,
    _is_key_value,
    output_format_option as output_format_option,
)
from .console import console, console_target, redirect_console, restore_console

if TYPE_CHECKING:
    from .flow import Flow
    from .flow_runner.launch_report import results_of as results_of
    from .introspect_types import SettingInfo
    from .outcomes import Result
    from .records import MetricInfo

_LAZY_IMPORTS = {
    "results_of": (".flow_runner.launch_report", "results_of"),
}


def __getattr__(name: str) -> Any:
    target = _LAZY_IMPORTS.get(name)
    if target is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    module_name, attr = target
    value = getattr(import_module(module_name, __package__), attr)
    globals()[name] = value
    return value


def _bind(*names: str) -> None:
    for name in names:
        if name not in globals():
            globals()[name] = __getattr__(name)


__all__ = [
    "ChainChoice",
    "HELP_FORMATTER_SETTINGS",
    "XEDA_HELP_THEME",
    "ConsoleLogo",
    "FlowChoice",
    "OptionEatAll",
    "XedaCommand",
    "XedaHelpGroup",
    "emit_structured",
    "info_table",
    "machine_readable_mode",
    "output_format_option",
    "print_artifacts",
    "print_flow_settings",
    "print_results",
    "print_run_tables",
    "requested_output_format",
    "reraise_suggesting_visible",
    "unit_after_space_hint",
    "wants_machine_readable",
]

#: The help-screen palette: yellow headings and green options, to match the rich tables.
#: click-extra themes every element of the screen, so the rest of the built-in theme (metavars,
#: choices, envvars, defaults, ...) stays as it is.
XEDA_HELP_THEME: HelpTheme = get_default_theme().with_(
    heading=HelpStyle(fg="yellow", bold=True),
    option=HelpStyle(fg="green", bold=True),
)

#: The formatter settings of the help screens. They belong in `context_settings`, not on a
#: command: cloup resolves the formatter from the context, and a child context inherits the
#: settings of its parent, so the theme placed here reaches every subcommand. A
#: `formatter_settings=` passed to a command would style only that one screen.
HELP_FORMATTER_SETTINGS: Dict[str, Any] = HelpFormatter.settings(theme=XEDA_HELP_THEME)


log = logging.getLogger(__name__)


class ConsoleLogo:
    """The Xeda ASCII logo on the console."""

    logo: str = """
:==-+-:        :=-.-='.---==:::::::==-. .--=:::::::::=.          ,+==::::::+=-.
 .= {X}O{O} -=     .=--.==. *  ,...........:: *:  {X}........{O}  `=-      ,='            *
   :=:--=-  =-..-=.   +  .-:::::::::::' +: {X}=+++++++++-{O} `:+   ,=' .*########:  *
     -=.-:=-.-:=:     +  +:             +: {X}=+++++++++*.{O} `=- .=: :*########%:  *
       -==-.-=-       +  +: ,:::::::-,  +: {X}=++++++++++*:{O} := =: :*%########%:  *
      .==-.-==-       +  +: `:::::::='  +: {X}=++++++++++*:{O} := =: `*%#######%*'  *
     -= -:==. ==-     +  +:             +: {X}=++++++++++*:{O} .= =:                *
   := -==-  ==. ==-   *  `+..........-. +. {X}=+++++++++*:{O} .+  =: .==::::::::=.  *
 .:-.==:     .=- {X}O{O} =. :=+-............: *, {X}:++++++++'{O} .+-   =: -=          +  *
:=--==.        :=--.=: `=+:::::::::::-' `*-::::::::::+-'    `=-='          `-='
    """

    @classmethod
    def print(cls):
        """Print the logo if the console is wide enough."""
        if console.width >= 80:
            console.print(
                cls.logo.format(X="[dark_orange]", O="[/]"),
                highlight=False,
                emoji=False,
            )


def requested_output_format(argv: Sequence[str]) -> Optional[str]:
    """Return the machine-readable format that this invocation asked for, or `None` for human
    output.

    `--json` is shorthand for `--format json`. `--format table` is human output, so it returns
    `None` and nothing is intercepted.
    """
    args = list(argv)
    if "--json" in args:
        return "json"
    machine_formats = (*DOCUMENT_FORMATS, "jsonl")
    for i, arg in enumerate(args):
        if arg.startswith("--format="):
            requested = arg.split("=", 1)[1]
            return requested if requested in machine_formats else None
        if arg == "--format" and i + 1 < len(args):
            return args[i + 1] if args[i + 1] in machine_formats else None
    return None


def wants_machine_readable(argv: Sequence[str]) -> bool:
    """Return whether this invocation asked for machine-readable output on stdout."""
    return requested_output_format(argv) is not None


@contextmanager
def _restoring_output_streams() -> Iterator[None]:
    """Show tool output on the terminal for one invocation, and undo any output redirection that
    the invocation applied, however it ends.

    The command line is the client that prints, so it sets `proc_utils.TOOL_OUTPUT` to
    `"terminal"`. `machine_readable_mode()` points the rich console, and with it the terminal
    stream of tool output, at `sys.stderr`, and the console is module-global. Without the
    restore, a `--json` command leaves every later command in the same process writing to a
    stream that belonged to it. This happens under `click.testing.CliRunner` and when the CLI is
    driven as a library. A one-shot `xeda` process is not affected.
    """
    console_previous = console_target()
    token = proc_utils.TOOL_OUTPUT.set("terminal")
    try:
        yield
    finally:
        restore_console(console_previous)
        proc_utils.TOOL_OUTPUT.reset(token)


class _DeclaredEnvvarsContext(ColorizedContext):
    """A context with no automatic environment variables. Otherwise click derives a prefix from
    the parent (`XEDA_RUN_<OPTION>`) even when the command asks for none."""

    def __init__(self, *args, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        self.auto_envvar_prefix = None


def reraise_suggesting_visible(
    command: click.Command, ctx: click.Context, error: click.NoSuchOption
) -> NoReturn:
    """Raise `error` again, with the close matches of the mistyped option taken from the options
    that the help of `command` lists.

    click suggests from every option that a command has. A hidden option exists only to say what
    replaced a removed one (`--xeda-run-dir`), so a suggestion must never lead to it. Every
    command and group of Xeda calls this function, so the rule holds for each of them.
    """
    if not error.possibilities:  # nothing was close, or a short option: nothing to leave out
        raise error
    # click suggests from the long names. A short name (`-s`) is not among them.
    visible = [
        name
        for param in command.get_params(ctx)
        if isinstance(param, click.Option) and not param.hidden
        for name in (*param.opts, *param.secondary_opts)
        if len(name) > 2
    ]
    raise click.NoSuchOption(
        error.option_name, error.message, possibilities=visible, ctx=error.ctx
    ) from error


_EXTRA_ARGUMENT = "Got unexpected extra argument ("


def unit_after_space_hint(message: str, args: Sequence[str]) -> Optional[str]:
    """Return the hint for a unit that a user wrote after a space, or None.

    `-s clocks.main_clock.period=5.5 ns` ends the list of `KEY=VALUE` items at `ns`, and click reports `ns` as
    an extra argument. `message` is the text of that error and `args` the command line. The hint
    applies when the first extra argument is exactly a unit of a quantity and the token before it
    is an item whose value is a number.
    """
    if not message.startswith(_EXTRA_ARGUMENT):
        return None
    from .units import is_number_text, is_quantity_unit

    unit = message.removeprefix(_EXTRA_ARGUMENT).split(" ", 1)[0].removesuffix(")")
    if not is_quantity_unit(unit):
        return None
    for index in range(1, len(args)):
        if args[index] != unit:
            continue
        item = args[index - 1]
        key, _, value = item.partition("=")
        if not _is_key_value(item) or not is_number_text(value.strip()):
            continue
        option = next((t for t in reversed(args[: index - 1]) if t.startswith("-")), None)
        prefix = f"{option} " if option is not None else ""
        return (
            f"Write the unit without a space ({prefix}{key}={value.strip()}{unit}), or quote the "
            f'item ({prefix}"{key}={value.strip()} {unit}").'
        )
    return None


def _declared_envvars_only(kwargs: dict[str, Any]) -> dict[str, Any]:
    """Return the keyword arguments of a command or group with the automatic prefix of
    environment variables turned off, so that its options read only the variables that they
    declare (`envvar=`).

    With an `auto_envvar_prefix`, every option has a hidden second name. A leftover
    `export XEDA_CLEAN=1` would then empty every run directory on every run, and
    `XEDA_FORCE=1` would overwrite every installed skill, with nothing on the command line to turn
    it off. click-extra also registers the automatic names on the options themselves (to show them
    in the help), and derives a prefix from the command name when none is given, so both the
    settings of the command and its context drop the prefix.
    """
    return {
        **kwargs,
        "context_settings": {**(kwargs.get("context_settings") or {}), "auto_envvar_prefix": None},
    }


class XedaCommand(ColorizedCommand):
    """The command class of the Xeda commands. Its options read only the environment variables
    that they declare. It suggests only options that its help lists, and explains a unit that a
    user wrote after a space."""

    context_class = _DeclaredEnvvarsContext

    def __init__(self, *args, **kwargs) -> None:
        super().__init__(*args, **_declared_envvars_only(kwargs))

    def parse_args(self, ctx: click.Context, args: List[str]) -> List[str]:
        command_line = list(args)  # the parser consumes `args`
        try:
            return super().parse_args(ctx, args)
        except click.NoSuchOption as error:
            reraise_suggesting_visible(self, ctx, error)
        except click.UsageError as error:
            hint = unit_after_space_hint(error.message, command_line)
            if hint is None:
                raise
            raise click.UsageError(f"{error.message}. {hint}", ctx=error.ctx) from error


class XedaHelpGroup(ColorizedGroup):
    """The command group that shows the Xeda help screens and reports errors in the requested
    output format. Its options, like those of its commands, read only the environment variables
    that they declare."""

    context_class = _DeclaredEnvvarsContext

    def __init__(self, *args, **kwargs) -> None:
        super().__init__(*args, **_declared_envvars_only(kwargs))

    command_class = XedaCommand

    def parse_args(self, ctx: click.Context, args: List[str]) -> List[str]:
        try:
            return super().parse_args(ctx, args)
        except click.NoSuchOption as error:
            reraise_suggesting_visible(self, ctx, error)

    def format_usage(self, ctx: click.Context, formatter: click.HelpFormatter):
        ConsoleLogo.print()
        super().format_usage(ctx, formatter)

    def main(self, args=None, **extra):  # type: ignore[override]
        """Report argument errors in the format that the invocation asked for.

        Click handles a `UsageError` itself: it prints to stderr and exits with status 2. A
        caller that asked for machine-readable output then gets empty stdout and nothing to
        parse. This method writes the error document in the requested format, so `--format yaml`
        gets YAML. It intercepts only the machine-readable path. Ordinary invocations are not
        changed.
        """
        # The `help` subcommand that click-extra injects renders its target through a plain
        # `click.Context`, which carries no `formatter_settings` and so falls back to the default
        # palette. Setting the process-wide default here keeps `xeda help run` looking like
        # `xeda run --help`. This happens in `main()` and not at import, so importing this
        # module never restyles the help screens of another click-extra application.
        set_default_theme(XEDA_HELP_THEME)
        argv = list(sys.argv[1:] if args is None else args)
        fmt = requested_output_format(argv)
        with _restoring_output_streams():
            if fmt is None:
                return super().main(args=args, **extra)
            return self._main_machine_readable(fmt, args, **extra)

    def _main_machine_readable(self, fmt: str, args=None, **extra):
        try:
            return super().main(args=args, **{**extra, "standalone_mode": False})
        except click.UsageError as e:
            if _is_run_command(e.ctx):
                from .outcomes import run_document

                # The document of a launch that did not start: the command line has no spec.
                emit_structured(
                    run_document(
                        outcome=None,
                        error=_usage_error_info(e),
                        launch_id=None,
                        spec=None,
                        roots=(),
                        nodes=(),
                    ),
                    fmt,
                )
                sys.exit(e.exit_code)
            for name in ("scrub", "dse"):
                if _is_command(e.ctx, name):
                    argv = list(sys.argv[1:] if args is None else args)
                    self._report_usage_error(e, fmt, name, argv[argv.index(name) + 1 :])
            self._report_click_error(e, fmt)
        except click.ClickException as e:
            self._report_click_error(e, fmt)
        except click.exceptions.Abort:
            emit_structured(failure_document("canceled", "Aborted."), fmt)
            sys.exit(1)
        except Exception as e:  # pylint: disable=broad-except
            # A failure that no command reports itself: a file system error, or a bug.
            traceback.print_exc()
            code = "storage_error" if isinstance(e, OSError) else "internal_error"
            emit_structured(failure_document(code, str(e) or type(e).__name__), fmt)
            sys.exit(1)

    @staticmethod
    def _report_usage_error(
        e: click.UsageError, fmt: str, command: str, arguments: List[str]
    ) -> NoReturn:
        """Write the document of a `scrub` or `dse` that did not start. It has what the command
        line gave (`arguments`, those after the command) and no outcome, as the document of a
        launch that did not start has no outcome."""
        ctx = e.ctx
        assert ctx is not None
        # The arguments are read again without any conversion, since a conversion (the flow
        # name) or a check of an option may be what failed.
        ctx.ignore_unknown_options = True
        try:
            # The parser consumes the list it gets.
            given, _, _ = ctx.command.make_parser(ctx).parse_args(args=list(arguments))
        except click.UsageError:
            given = _scan_text_options(ctx.command, arguments)

        def text(name: str) -> Optional[str]:
            value = given.get(name)
            return value if isinstance(value, str) else None  # not given: None or click's sentinel

        if command == "scrub":
            document = scrub_document(
                outcome=None,
                error=_usage_error_info(e),
                flow=text("flow"),
                design_name=text("design_name"),
                target=text("target"),
                run_root=text("run_root"),
            )
        else:
            document = dse_document(
                outcome=None,
                error=_usage_error_info(e),
                flow=text("flow"),
                design_name=text("design_name"),
                target=text("target"),
                optimizer=text("optimizer"),
            )
        emit_structured(document, fmt)
        sys.exit(e.exit_code)

    @staticmethod
    def _report_click_error(e: click.ClickException, fmt: str) -> NoReturn:
        if isinstance(e, click.UsageError):
            info = _usage_error_info(e)
            document = failure_document(info.code, info.message)
        else:
            file_error = isinstance(e, click.FileError)
            document = failure_document(
                "storage_error" if file_error else "internal_error", e.format_message()
            )
        emit_structured(document, fmt)
        sys.exit(e.exit_code)


def _scan_text_options(command: click.Command, arguments: List[str]) -> Dict[str, str]:
    """Return the single-value text options (`--name VALUE` or `--name=VALUE`) that `arguments`
    give, found without the option parser, which a bad item of another option may have stopped."""
    options = {
        opt: param.name
        for param in command.params
        if isinstance(param, click.Option)
        and param.name is not None
        and not (param.is_flag or param.multiple or param.count or param.nargs != 1)
        for opt in param.opts
        if opt.startswith("--")
    }
    found: Dict[str, str] = {}
    position = 0
    while position < len(arguments):
        argument = arguments[position]
        name, equals, value = argument.partition("=")
        if name in options and equals:
            found[options[name]] = value
        elif name in options and position + 1 < len(arguments):
            position += 1
            found[options[name]] = arguments[position]
        position += 1
    return found


#: The code of a file that a path parameter of `run` names and that does not exist.
_MISSING_FILE_CODES = {
    "design_file": "design_file_not_found",
    "xedaproject": "project_file_not_found",
}


def _usage_error_info(error: click.UsageError) -> Any:
    """Return the `ErrorInfo` of a usage error of `run`.

    A parameter that Xeda converts with its own rules (a flow name, a chain) fails with the
    refusal of that rule, and the error has its code and message. A file that does not exist has
    the code of the missing file. Any other usage error is click's own: `usage_error`."""
    from .records import ErrorInfo

    cause = error.__context__
    if isinstance(cause, Exception):
        from .flow_runner.error_codes import public_error, request_error_info
        from .utils import XedaException

        if isinstance(cause, XedaException) and public_error(cause).code != "internal_error":
            return request_error_info(cause)
    param = getattr(error, "param", None)
    code = _MISSING_FILE_CODES.get(getattr(param, "name", None) or "")
    message = error.format_message()
    if code is not None and "does not exist" not in message:
        code = None
    return ErrorInfo(
        code=code or "usage_error", message=message, node=None, exit_status=None, log=None
    )


def _is_command(ctx: Optional[click.Context], name: str) -> bool:
    """Return whether `ctx` is the context of the command `name` of `xeda`."""
    return ctx is not None and ctx.parent is not None and ctx.command.name == name


def _is_run_command(ctx: Optional[click.Context]) -> bool:
    """Return whether `ctx` is the context of `xeda run`, the command whose `--json` document is
    the document of a launch."""
    return _is_command(ctx, "run")


def scrub_document(
    *,
    outcome: Any,
    error: Any,
    flow: Optional[str],
    design_name: Optional[str],
    target: Optional[str],
    run_root: Optional[str],
    result: Any = None,
) -> Dict[str, Any]:
    """Return the document that `xeda scrub --json` prints (schema 1).

    `outcome` is an `Outcome`, or `None` when the command line was refused before anything was
    scanned. `error` is an `ErrorInfo` or `None`. `flow`, `design_name`, `target` and `run_root` are
    what the command line gave, `None` for what it did not give. `result` is the `ScrubResult`; the
    lists are empty without it."""

    def paths(name: str) -> List[str]:
        return [str(path) for path in getattr(result, name)] if result is not None else []

    return {
        "schema_version": 1,
        "outcome": None if outcome is None else outcome.value,
        "error": None if error is None else error.to_dict(),
        "flow": flow,
        "design_name": design_name,
        "target": target,
        "run_root": run_root,
        **{name: paths(name) for name in ("scanned", "removed", "kept", "gone", "skipped")},
    }


def dse_document(
    *,
    outcome: Any,
    error: Any,
    flow: Optional[str],
    design_name: Optional[str],
    target: Optional[str],
    optimizer: Optional[str],
    best: Any = None,
    best_run_dir: Any = None,
    points: Sequence[Any] = (),
) -> Dict[str, Any]:
    """Return the document that `xeda dse --json` prints (schema 1).

    `outcome` is an `Outcome`, or `None` when the command line was refused before an exploration
    started. `error` is an `ErrorInfo` or `None`. `best` is the `RunRecord` of the best run, or
    `None`, and `best_run_dir` the run directory of that run, or `None`. `points` are the
    `DsePoint`s that the exploration tried, in order."""
    return {
        "schema_version": 1,
        "outcome": None if outcome is None else outcome.value,
        "error": None if error is None else error.to_dict(),
        "flow": flow,
        "design_name": design_name,
        "target": target,
        "optimizer": optimizer,
        "best": None if best is None else best.to_dict(),
        "best_run_dir": None if best_run_dir is None else str(best_run_dir),
        "points": [point.as_json_value() for point in points],
    }


def info_table(title: str, columns: Iterable[Tuple[str, Dict[str, Any]]]) -> Table:
    """Return the empty table that a query command fills: the `title` and the `columns`, each a
    name with the keyword arguments of its rich column."""
    table = Table(
        title=title,
        show_header=True,
        header_style="bold yellow",
        title_style=Style(frame=True, bold=True),
        box=box.HEAVY_HEAD,
        show_lines=True,
    )
    for name, kwargs in columns:
        # Fold long text instead of truncating it: a truncated name cannot be typed back into a
        # command.
        table.add_column(name, overflow="fold", **kwargs)
    return table


def resolve_format(output_format: str, json_flag: bool) -> str:
    """Return the output format, with `--json` as shorthand for `--format json`."""
    return "json" if json_flag else output_format


def failure_document(code: str, message: str) -> dict[str, Any]:
    """Return the document of a failed command that has no result of its own: `schema_version`,
    `success` false and an `error` with the five keys of the error of a run (`node`,
    `exit_status` and `log` are null)."""
    from .records import ErrorInfo

    error = ErrorInfo(code=code, message=message, node=None, exit_status=None, log=None)
    return {"schema_version": 1, "success": False, "error": error.to_dict()}


def emit_structured(data: Any, fmt: str, records: Optional[Sequence[Any]] = None) -> None:
    """Write `data` to stdout in `fmt`.

    This function bypasses the rich console: nothing is wrapped, styled or truncated to the
    terminal width, so identifiers stay complete when the output is piped.

    `records` supplies the stream of one object per line for `jsonl` when that stream differs
    from `data` (for example, the fields of a settings document instead of the document itself).
    """
    out = sys.stdout
    if fmt == "json":
        json.dump(data, out, indent=2, default=str)
        out.write("\n")
    elif fmt == "jsonl":
        if records is None:
            records = data if isinstance(data, list) else [data]
        for record in records:
            out.write(json.dumps(record, default=str) + "\n")
    elif fmt == "yaml":
        import yaml

        yaml.safe_dump(data, out, sort_keys=False, default_flow_style=False, allow_unicode=True)
    else:
        raise click.UsageError(f"Unsupported output format: {fmt!r}")
    out.flush()


# --- the tables of a run ----------------------------------------------------------------------


def _metric_cells(value: Any, info: MetricInfo | None) -> tuple[str, str]:
    """Return the value text and the unit text of a metric in the results table.

    The descriptor type decides, never the Python type: an `integer` quantity is rescaled to the
    largest exact unit (`integer_with_unit`), a `number` keeps its unit and shows six significant
    digits (`number_text`). A key without a descriptor shows as it always did."""
    if info is None:
        if isinstance(value, float):
            return f"{value:,.3f}", ""
        if isinstance(value, int) and not isinstance(value, bool):
            return f"{value:,}", ""
        return str(value), ""
    if _is_plain_number(value):
        from .units import integer_with_unit, number_text

        kind = info.type  # a metric type, not a `SourceType`
        if kind == "integer" and isinstance(value, int):
            return integer_with_unit(value, info.unit)
        if kind == "number":
            return number_text(value), info.unit or ""
    return str(value), info.unit or ""


def print_results(
    results: Dict[str, Any],
    title: Optional[str] = None,
    subset: Optional[Iterable[str]] = None,
    skip_if_false: Union[bool, Iterable[str], None] = None,
    metric_info: Mapping[str, MetricInfo] | None = None,
) -> None:
    """Print the selected results of a flow in a table of name, value and unit.

    `metric_info` describes the metrics of `results` by their keys (`RunRecord.metric_info`). A
    metric shows with its unit. A key that it does not describe (`success`, `runtime`, ...) has no
    unit."""
    from .units import number_text
    from .utils import json_encodable, with_json_keys

    # The table shows what `results.json` holds: keys as that file writes them, so a key it can
    # write (a tuple, a `Path`) cannot crash the table printed after the run.
    results = with_json_keys(dict(results))
    metric_info = metric_info or {}
    console.print()
    table = Table(
        title=title,
        title_style=Style(frame=True, bold=True),
        show_header=False,
        box=box.ROUNDED,
        show_lines=True,
    )
    table.add_column(style="bold", min_width=8, no_wrap=True, overflow="fold")
    table.add_column(justify="right", min_width=8, overflow="fold")
    table.add_column(justify="left", no_wrap=True, overflow="fold")
    skip_fields = [
        "timestamp",
        "design",
        "design_hash",
        "flow",
        "flow_hash",
        "settings_hash",
        "tools",
        "run_path",
        "artifacts",
        "outputs",
    ]

    def add_row(name: str, value: str, unit: str = "", style: Style | None = None) -> None:
        # `Text` is literal: a value is never read as markup.
        table.add_row(Text(name), Text(value), Text(unit), style=style)

    for k, v in results.items():
        skipable = skip_if_false and (isinstance(skip_if_false, bool) or k in skip_if_false)
        if skipable and not v:
            continue
        if v is not None and not str(k).startswith("_"):
            if k == "success":
                table.add_row("Status", "[green]OK[/green]" if v else "[red]FAILED[/red]", "")
                continue
            if (subset and k not in subset) or k in skip_fields:
                continue
            if k == "runtime" and isinstance(v, (float, int)):
                add_row("Run time", str(timedelta(seconds=round(v))), style=Style(dim=True))
                continue
            info = metric_info.get(str(k))
            if isinstance(v, (dict,)):
                add_row(f"{k}:", "", style=Style(bold=True))
                unit = info.unit if info is not None and info.unit else ""
                kind = info.type if info is not None else None  # a metric type
                for xk, xv in v.items():
                    if kind == "numbers" and not isinstance(xv, dict):
                        text = number_text(xv) if _is_plain_number(xv) else str(xv)
                        add_row(f" {xk}", text, unit)
                    elif kind == "counts" and _is_plain_number(xv):
                        add_row(f" {xk}", f"{xv:,}" if isinstance(xv, int) else str(xv))
                    elif isinstance(xv, dict):
                        add_row(f" {xk}", json.dumps(xv, indent=1, default=json_encodable))
                    else:
                        add_row(f" {xk}", str(xv))
                continue
            text, unit = _metric_cells(v, info)
            add_row(str(k), text, unit)
    console.print(table)


def _is_plain_number(value: Any) -> bool:
    """Return whether `value` is an `int` or a `float`, and no `bool`."""
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def artifact_rows(artifacts: Mapping[str, Any]) -> list[tuple[str, str, bool]]:
    """Flatten an artifacts mapping into the rows of the "Artifacts:" table.

    Each row is `(label, path, end_section)`. The paths of a label are found with
    `iter_artifact_paths`, so a value nested through any mix of mappings, lists and tuples is
    flattened the same way as everywhere else that artifacts are walked. The label is shown
    once, on the row of its first path. A label with no path leaves (`None`, `""`, an empty list
    or dict, ...) gets no rows at all.
    """
    rows: list[tuple[str, str, bool]] = []
    for label, value in artifacts.items():
        paths = [str(path) for path in iter_artifact_paths(value)]
        for i, path in enumerate(paths):
            rows.append((label if i == 0 else "", path, i == len(paths) - 1))
    return rows


def print_artifacts(artifacts: Mapping[str, Any]) -> None:
    """Print the "Artifacts:" table of a flow that passed."""
    table = Table(
        box=box.SIMPLE,
        show_header=True,
        show_edge=False,
        show_footer=True,
        collapse_padding=True,
        pad_edge=False,
    )
    table.add_column("Artifacts:", justify="left", style="cyan", header_style="blue", no_wrap=False)
    table.add_column("", justify="left", style="green", no_wrap=False)
    for label, artifact, end_section in artifact_rows(artifacts):
        table.add_row(label, artifact, end_section=end_section)
    console.print("")
    console.print(table)
    console.print("")


def print_run_tables(result: Result, design_name: str) -> None:
    """Print, for each node of a launch that has a record, the artifacts it made and its results.

    The command line shows these when it is not asked for a machine-readable document. A node that
    was reused is shown as one that ran."""
    _bind("results_of")
    for node in result.nodes.values():
        record = node.record
        if record is None:
            continue
        results = results_of(record)
        if record.passed and results["artifacts"]:
            print_artifacts(results["artifacts"])
        print_results(
            results,
            title=f"Results of flow:{node.flow} design:{design_name}",
            skip_if_false={"artifacts", "reports"},
            metric_info=record.metric_info,
        )


def machine_readable_mode() -> None:
    """Give stdout exclusively to the machine-readable result.

    Rich output (tables, prompts, the logo) and the stdout of every tool move to stderr: the
    terminal stream of tool output is the one of the console (`proc_utils.tool_output_stream`).
    Child processes that would otherwise inherit stdout are redirected too. Logging already goes
    to stderr.
    """
    redirect_console(sys.stderr)


def _fmt_default(value: Any, required: bool) -> str:
    """Render a default value for a table cell.

    Everything but the `<required>` marker is markup-escaped. Otherwise rich would read a type or
    default that contains square brackets (`array[string]`, `["a"]`) as a style tag, and the text
    would disappear from the table.
    """
    if required:
        return "[red]<required>[/red]"
    if value is None:
        return "None"
    if isinstance(value, bool):
        return escape(str(value).lower())
    if isinstance(value, str):
        return escape(f'"{value}"')
    if isinstance(value, (dict, list)):
        return escape(json.dumps(value, default=str))
    return escape(str(value))


def experimental_text(entry: Mapping[str, object], description: str) -> str:
    """Return the description of a listing entry, with "Experimental." first for a marked one."""
    return f"Experimental. {description}".strip() if entry.get("experimental") else description


def _settings_table(title: str, fields: Sequence[SettingInfo]) -> Table:
    table = Table(
        title=title,
        show_header=True,
        header_style="bold yellow",
        title_style=Style(frame=True, bold=True),
        box=box.HEAVY_HEAD,
        show_lines=True,
    )
    # Use `overflow="fold"` and not the ellipsis that rich uses by default: a truncated setting
    # name ("set_synth_proper...") cannot be typed back into `-s KEY=VALUE`.
    table.add_column("Setting", header_style="bold green", style="bold", overflow="fold")
    table.add_column("Type", overflow="fold")
    table.add_column("Unit", overflow="fold")
    table.add_column("Default", overflow="fold")
    table.add_column("Description", overflow="fold")
    for field in fields:
        name = escape(field["name"])
        description = experimental_text(field, field.get("description") or "")
        choices_of = field["enum"]
        if choices_of:
            choices = ", ".join(str(c) for c in choices_of)
            description = (description + f"\nOne of: {choices}").strip()
        table.add_row(
            name,
            escape(field.get("type", "any")),
            escape(field.get("unit") or "-"),
            _fmt_default(field.get("default"), bool(field.get("required"))),
            escape(description),
        )
    return table


def _definitions_tables(definitions: Dict[str, Any]) -> None:
    for type_name, type_def in definitions.items():
        properties = (type_def or {}).get("properties")
        if not properties:
            enum = (type_def or {}).get("enum")
            if enum:
                console.print(
                    f"Type [blue]{type_name}[/blue]: one of "
                    + ", ".join(f"[bold]{v}[/bold]" for v in enum)
                )
            continue
        table = Table(
            title=f"Type [blue]{type_name}[/blue]",
            show_header=True,
            header_style="bold green",
            title_style=Style(frame=True, bold=True),
            box=box.SQUARE_DOUBLE_HEAD,
            show_lines=True,
        )
        table.add_column("property", overflow="fold")
        table.add_column("type", overflow="fold")
        table.add_column("unit", overflow="fold")
        table.add_column("description", overflow="fold")
        from .introspect import type_str, unit_of

        for prop, prop_def in properties.items():
            if prop_def.get("hidden_from_schema"):
                continue
            description = prop_def.get("description", prop_def.get("title", "-"))
            table.add_row(
                escape(prop),
                escape(type_str(prop_def, definitions)),
                escape(unit_of(prop_def) or "-"),
                escape(str(description).rstrip(" .")),
            )
        console.print(table)


def print_flow_settings(
    flow: Union[str, Type[Flow]],
    output_format: str = "table",
    include_common: bool = True,
    tier: Optional[str] = None,
) -> None:
    """Render the settings of a flow, as tables or as a machine-readable document.

    With `tier`, only the settings up to that tier are shown (`advanced` shows `common` and
    `advanced`). A table lists the `common` settings of the flow first, then a table for each
    further tier that has settings, then the settings that every flow accepts."""
    from .introspect import settings_class_info

    flow_class = discover_flow_class(flow) if isinstance(flow, str) else flow
    info = settings_class_info(flow_class)
    shown = TIER_NAMES if tier is None else TIER_NAMES[: TIER_NAMES.index(tier) + 1]
    fields: List[SettingInfo] = [
        f
        for f in info["fields"]
        if (include_common or not f.get("common")) and f.get("tier", "common") in shown
    ]
    if output_format != "table":
        document = {**info, "fields": fields}
        if output_format == "json":
            document = {"schema_version": 1, **document}
        emit_structured(
            document,
            output_format,
            records=[{"flow": info["flow"], **f} for f in fields],
        )
        return
    specific = [f for f in fields if not f.get("common")]
    common = [f for f in fields if f.get("common")]
    console.print(
        _settings_table(
            f"{info['flow']} settings", [f for f in specific if f["tier"] == TIER_NAMES[0]]
        )
    )
    for name in TIER_NAMES[1:]:
        in_tier = [f for f in specific if f["tier"] == name]
        if in_tier:
            console.print(_settings_table(f"{info['flow']} settings: {name}", in_tier))
    if common:
        console.print(_settings_table("Common settings (accepted by every flow)", common))
    _definitions_tables(info.get("definitions", {}))


def discover_flow_class(flow: str) -> Type[Flow]:
    from .flow_runner import FlowNotFoundError, get_flow_class

    try:
        return get_flow_class(flow)
    except FlowNotFoundError:
        log.critical(
            "Flow %s is not known to Xeda. Please make sure the name is correctly specified.",
            flow,
        )
        sys.exit(1)
