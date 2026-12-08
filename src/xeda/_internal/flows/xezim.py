"""Simulate Verilog and SystemVerilog with xezim: https://github.com/aionhw/xezim"""

import json
import logging
import re
from datetime import datetime
from functools import cached_property
from pathlib import Path
from typing import Annotated, Any, ClassVar, Dict, List, Literal, Optional, Tuple, Union

from ..cocotb import cocotb_toplevel
from ..dataclass import Field, waveform
from ..design import Design, Source, SourceType, language_of
from ..flow import Flow, FlowSettingsException, SimFlow, describe_artifacts
from ..flow.flow import describe_results
from ..flow.metrics import COCOTB_METRICS, ArtifactSpec, MetricSpec
from ..flow.sim import (
    SimEvent,
    SimEvidence,
    time_in_fs,
    whole_femtoseconds,
)
from ..flow.sim_evidence import read_sim_log
from ..tool import Tool, ToolException
from ..units import Time, count
from ..utils import LOCATION_FORMS, NonZeroExitCode, unique

log = logging.getLogger(__name__)

#: The transcript of a run, with the native end line and diagnostics of the simulator.
SIM_LOG = "sim.log"
#: The file where xezim writes coverage. It exists only when there is coverage to write.
COVERAGE_DB = "xezim_cov.json"
#: The checkpoint that `save_at` writes.
CHECKPOINT = "checkpoint.ckpt"
#: The directory in the run directory where xezim compiles and caches the C and C++ sources of
#: the design. Without it, xezim caches below the home directory of the user.
CACHE_DIR = "xezim_cache"
#: The types of the design sources that xezim compiles for DPI.
FOREIGN_TYPES = (SourceType.C, SourceType.Cpp)
#: The extensions of the files that xezim compiles as C or C++ (`foreign_kind` in its source).
FOREIGN_SUFFIXES = (".c", ".C", ".cc", ".cpp", ".cxx", ".c++")

# `$stop` ends a run with exit status 1, and `$finish` with status 0. Both lines name the cause.
_END_LINE = re.compile(
    r".*Simulation (?:finished at time (?P<finish>\d+)(?P<called> \(\$finish called\))?"
    r"|stopped at time (?P<stop>\d+) \(\$stop called\))"
)
_INTERRUPTED = re.compile(r".*\[xezim\] interrupted at time \d+\b.*")
_CAP_REACHED = re.compile(r".*\[xezim\]\[hang-report\] simulation reached --max-time \(.*")
_DIAGNOSTIC = re.compile(r".*?\*\* (Error|Warning|Fatal)(?:: (.*))?")
_DIAGNOSTIC_CONTEXT = re.compile(r"   Time: (\d+)  Scope: (.*)")
_TOOL_ERROR = re.compile(
    r".*?(?:\[xezim\]\[error\] (.*)|Error: (.* \(IEEE 1800-\d+ \S+\))"
    r"|Error: (cannot (?:save|restart from) '.*))"
)
_TOOL_FATAL = re.compile(r".*?\[xezim\]\[fatal\] (.*)")
# xezim goes on after an option that it does not know, so this line is the only trace of it. It is
# a usage error: `Xezim.check_results` rejects the run, whatever `fail_severity` says.
_UNKNOWN_FLAG = re.compile(r".*?Warning: unknown flag '(.*)' \(ignored\)")
# The default phase timeout of the UVM library gives the excluded warning on every UVM run.
_TOOL_WARNING = re.compile(
    r".*?\[(?:xezim\]\[warning|WARN)\] (?!a #delay evaluated to a pathological real value)(.*)"
)
# A line start, and no `:`: the text of a `UVM_INFO` and the summary `UVM_ERROR :    0` hold these
# words too.
_UVM_REPORT = re.compile(r"UVM_(WARNING|ERROR|FATAL) (?!:)(.*)")
_EVENT_KINDS: Dict[str, Literal["warning", "error", "fatal"]] = {
    "WARNING": "warning",
    "ERROR": "error",
    "FATAL": "fatal",
}
_TIMESCALES_HEADER = re.compile(r"=== module timescales \(\d+ modules?\) ===")
_TIMESCALE_ENTRY = re.compile(r"  .+?\s+\d+\s*[a-z]+ / (\d+)\s*(s|ms|us|ns|ps|fs)\b.*")
_NOTHING_ANNOTATED = "[SDF] annotated 0 signals with delays"

#: The options that the flow sets itself, each with the setting to use instead.
OWNED_FLAGS: Dict[str, str] = {
    "-s": "`tb.top`",
    "-top": "`tb.top`",
    "-do": "`stop_time`",
    "--max-time": "`stop_time`",
    "-l": "the log of the run",
    "--log": "the log of the run",
    "-logfile": "the log of the run",
    "--tee": "the log of the run",
    "--wave": "`vcd`",
    "-vcd": "`vcd`",
    "--fst": "`fst`",
    "--parse": "another flow: `xezim` always simulates",
    "--compile": "another flow: `xezim` always simulates",
    "--no-sim": "another flow: `xezim` always simulates",
    "--preprocess": "another flow: `xezim` always simulates",
    "--error-exit": "`fail_severity`",
    "--sdf": "`sdf_file`",
    "--sdf-min": "`sdf_type`",
    "--sdf-typ": "`sdf_type`",
    "--sdf-max": "`sdf_type`",
    "--sv2017": "`language.verilog.standard`",
    "--sv2023": "`language.verilog.standard`",
    "-sv12compat": "`language.verilog.standard`",
    "-sv17compat": "`language.verilog.standard`",
    "--dump-timescales": "nothing: the flow always passes it",
    "--cache": "nothing: a run writes only in its run directory",
    "--cache-dir": "nothing: a run writes only in its run directory",
    "-uvm": "`uvm`",
    "--uvm": "`uvm`",
    "--x-warn": "`x_warn`",
    "--x-warn-limit": "`x_warn_limit`",
    "--code-coverage": "`code_coverage`",
    "--code-coverage-scope": "`code_coverage_scope`",
    "+cover": "`code_coverage`",
    "-coverage": "`code_coverage`",
    "+seed": "`random_seed`",
    "-sv_seed": "`random_seed`",
    "-svseed": "`random_seed`",
    "-seed": "`random_seed`",
    "--save-at": "`save_at`",
    "--restore": "`restore`",
    "--fst-scope": "`fst_scope`",
    **{
        f"{dashes}{name}": "`fst_scope`"
        for dashes in ("-", "--")
        for name in ("fst_scope_file", "fst-scope-file")
    },
    "--wave-suppress": "`wave_suppress`",
    "--wave-suppress-module": "`wave_suppress`",
    **{
        f"{dashes}{name}": "`wave_suppress`"
        for dashes in ("-", "--")
        for name in ("wave_suppress_file", "wave-suppress-file")
    },
    # The variables that these files set are no part of the identity of a run.
    **{
        f"{dashes}{name}": "nothing: it sets `XEZIM_*` variables, which the identity of a run "
        "does not count"
        for dashes in ("-", "--")
        for name in ("xezim_env", "xezim-env")
    },
}
#: The settings that only refine another setting, each with the setting that it refines.
REFINEMENTS: Tuple[Tuple[str, str], ...] = (
    ("sdf_type", "sdf_file"),
    ("x_warn_limit", "x_warn"),
    ("code_coverage_scope", "code_coverage"),
    ("fst_scope", "fst"),
)
#: The option of each value of `language.verilog.standard`.
STANDARD_FLAGS: Dict[str, str] = {
    "17": "--sv2017",
    "2017": "--sv2017",
    "23": "--sv2023",
    "2023": "--sv2023",
}


def _check_foreign_suffix(src: Source) -> None:
    """Refuse a C or C++ source whose extension xezim does not compile."""
    suffix = (src.file or src.path).suffix
    if src.type in (SourceType.C, SourceType.Cpp) and suffix not in FOREIGN_SUFFIXES:
        raise FlowSettingsException(
            f"xezim compiles a C or C++ source only with one of the extensions "
            f"{', '.join(FOREIGN_SUFFIXES)}, and {src.path} has {suffix or 'none'}: "
            "rename the file"
        )


def _value_text(value: Any) -> str:
    """Return a parameter or macro value as xezim reads it: a boolean is 1 or 0."""
    return str(int(value)) if isinstance(value, bool) else str(value)


def _whole_nanoseconds(time: Time) -> Optional[int]:
    """Return `time` as a positive whole number of nanoseconds, or None if it is not one."""
    nanoseconds, remainder = divmod(whole_femtoseconds(time), 10**6)
    return nanoseconds if nanoseconds > 0 and remainder == 0 else None


def _timescales(lines: List[str]) -> Tuple[Optional[str], int]:
    """Return the simulation tick and the index of the first line of the simulation.

    `--dump-timescales` prints a block between elaboration and the start of the simulation. The
    tick is the finest precision in it. Without the block, the tick is None and the index is 0."""
    start = next((i for i, line in enumerate(lines) if _TIMESCALES_HEADER.fullmatch(line)), None)
    if start is None:
        return None, 0
    precisions = []
    end = start + 1
    for line in lines[start + 1 :]:
        entry = _TIMESCALE_ENTRY.fullmatch(line)
        if entry is None:
            break
        precisions.append(entry[1] + entry[2])
        end += 1
    return min(precisions, key=lambda unit: time_in_fs(1, unit), default=None), end


def _event(lines: List[str], index: int, simulating: bool) -> Optional[SimEvent]:
    """Return the event that the line at `index` reports, or None.

    A warning of the tool counts only while `simulating`: elaboration warnings are no runtime
    diagnostics. The line after `index` exists, since the closing line ends the lines read."""
    line = lines[index]
    tool_error = _TOOL_ERROR.fullmatch(line)
    if tool_error is not None:
        return SimEvent(kind="error", message=tool_error[1] or tool_error[2] or tool_error[3])
    tool_fatal = _TOOL_FATAL.fullmatch(line)
    if tool_fatal is not None:
        return SimEvent(kind="fatal", message=tool_fatal[1])
    uvm_report = _UVM_REPORT.fullmatch(line)
    if uvm_report is not None:
        return SimEvent(kind=_EVENT_KINDS[uvm_report[1]], message=uvm_report[2])
    tool_warning = _TOOL_WARNING.fullmatch(line)
    if tool_warning is not None:
        return SimEvent(kind="warning", message=tool_warning[1]) if simulating else None
    diagnostic = _DIAGNOSTIC.fullmatch(line)
    if diagnostic is None:
        return None
    severity, message = diagnostic.groups()
    kind = _EVENT_KINDS[severity.upper()]
    # `$error` and its kin have this line. A timing violation has none, and is an error too.
    context = _DIAGNOSTIC_CONTEXT.fullmatch(lines[index + 1])
    if context is None:
        return SimEvent(kind=kind, message=message or "")
    described = f"{message + ' ' if message else ''}(in {context[2]})"
    return SimEvent(kind=kind, time=int(context[1]), message=described)


def parse_xezim_log(flow: Flow, path: Union[str, Path] = SIM_LOG) -> Optional[SimEvidence]:
    """Translate the transcript of a run into evidence, or return None if it shows no end.

    The native end line comes after all output of the design, `final` blocks included, so only
    the last one counts: output of the design cannot stand in for it, and `$write` without a
    newline can only come before it on its line. All times are ticks of the finest precision of
    the design, which `--dump-timescales` prints before the run. A `$stop` has its own closing
    line, and the run ends by an error with a `stop` event, as on ModelSim. A signal ends a run
    with exit status 130 (SIGINT) or 143 (SIGTERM), and still claims `$finish`, so the
    interruption line takes precedence over that claim.

    Errors do not change the exit status, so these lines are the only record of them: `** Error`
    (`$error`, assertions, `illegal_bins` and timing violations), `[xezim][error]`, a `let` error,
    the `Error: cannot save` and `Error: cannot restart from` lines of a checkpoint (error events
    like the others, so `fail_severity` applies to them) and a `UVM_ERROR` report. A
    `UVM_FATAL` report also exits with status 0. The `Warning: unknown flag` line (an option that
    xezim ignored) is no event: `Xezim.check_results` rejects the run for it. `[xezim][fatal]` is a fatal event. A line of a
    testbench that spells one of these counts too: a false failure is the safe side. A plain
    `Error:` does not count, since testbenches print it in their own reports."""
    text = read_sim_log(flow, path)
    if text is None:
        return None
    lines = text.splitlines()
    end = next((i for i in reversed(range(len(lines))) if _END_LINE.fullmatch(lines[i])), None)
    if end is None:
        return None
    closing = _END_LINE.fullmatch(lines[end])
    assert closing is not None
    stopped = closing["stop"] is not None
    time = int(closing["stop"] if stopped else closing["finish"])
    finished = closing["called"] is not None
    tick, simulation = _timescales(lines[:end])
    evidence = SimEvidence(ended_by="unknown", time=time, time_unit=tick)
    for index in range(end):
        event = _event(lines, index, index >= simulation)
        if event is not None:
            evidence.events.append(event)
    fatal = any(event.kind == "fatal" for event in evidence.events)
    interrupted = any(_INTERRUPTED.fullmatch(line) for line in lines[:end])
    capped = any(_CAP_REACHED.fullmatch(line) for line in lines[:end])
    stop_time = getattr(flow.settings, "stop_time", None)
    if fatal:
        evidence.ended_by = "fatal"
    elif interrupted:
        evidence.ended_by = "error"
        message = "a signal interrupted the simulation"
        evidence.events.append(SimEvent(kind="error", time=time, message=message))
    elif stopped:
        evidence.ended_by = "error"
        evidence.events.append(SimEvent(kind="stop", time=time, message="$stop"))
    elif finished:
        evidence.ended_by = "finish"
        evidence.events.append(SimEvent(kind="finish", time=time))
    elif capped:
        evidence.ended_by = "stop_time"
    elif stop_time is not None and (
        tick is None or time_in_fs(time, tick) == whole_femtoseconds(stop_time)
    ):
        evidence.ended_by = "stop_time"
    else:
        evidence.ended_by = "drained"
    return evidence


class XezimTool(Tool):
    """The xezim simulator, which compiles and simulates in one command."""

    executable: str = "xezim"
    # `xezim -V`: "xezim version 0.11.7", then the Git line and the nearest tag
    version_flag: Optional[List[str]] = ["-V"]
    version_regexps: List[Union[re.Pattern[str], str]] = [
        r"\bxezim version (?P<version>\d+(\.\d+)+)"
    ]
    minimum_version: Optional[Tuple[Union[int, str], ...]] = (0, 11, 7)
    minimum_version_reason: ClassVar[str] = (
        "Older releases report a `$stop` as a `$finish` with exit status 0, so a stopped run "
        "would pass."
    )

    #: The first release with the `$stop` fix is a later one than 0.11.7. The 0.11.7 tag was cut
    #: before the fix, so a build of 0.11.7 also needs the date of a commit that has it.
    STOP_FIX_RELEASE: ClassVar[Tuple[str, ...]] = ("0", "11", "7")
    STOP_FIX_COMMIT: ClassVar[str] = "6b5a603d"
    STOP_FIX_DATE: ClassVar[datetime] = datetime.fromisoformat("2026-12-04T23:12:32-08:00")
    #: The second line of `xezim -V`: `git <hash> (<committer date, ISO 8601>)`. The date is
    #: `unknown` for a build without Git.
    _GIT_LINE: ClassVar[re.Pattern[str]] = re.compile(
        r"^git\s+(?P<hash>\S+)\s+\((?P<date>[^)]*)\)\s*$", re.MULTILINE
    )

    def require_minimum_version(self) -> None:
        """Also refuse a build of 0.11.7 from a commit that is older than the `$stop` fix, and a
        build of 0.11.7 whose commit date is missing, `unknown` or not readable: a build from the
        sources of the 0.11.7 tag without Git prints `unknown`, and it does not have the fix."""
        super().require_minimum_version()
        if self.version != self.STOP_FIX_RELEASE:
            return
        found = self._GIT_LINE.search(self.version_output or "")
        built: Optional[datetime] = None
        if found is not None:
            try:
                built = datetime.fromisoformat(found["date"].strip())
            except ValueError:
                built = None
        if built is not None and built.tzinfo is not None and built >= self.STOP_FIX_DATE:
            return
        origin = (
            f"was built from commit {found['hash']} ({found['date']})"
            if found is not None
            else "gives no commit date"
        )
        raise ToolException(
            f"Minimum version not met: xezim {self.version_str} {origin}. Xeda needs a build of "
            f"xezim main from commit {self.STOP_FIX_COMMIT} ({self.STOP_FIX_DATE.date()}) or "
            f"later, built from a Git checkout, or a release after 0.11.7. "
            f"{self.minimum_version_reason}"
        )


class Xezim(SimFlow):
    """Simulate a Verilog or SystemVerilog design with xezim, a 4-state event-driven simulator.

    One process compiles and simulates. The flow supports cocotb testbenches, UVM, SDF timing
    annotation, code coverage and VCD and FST waveforms. A run passes on the native end line of
    this run and its diagnostics. A `$stop` fails the run, as on other simulators. A testbench
    that ends a run must use `$finish`, and one that reports a failure must use `$error` or
    `$fatal`, or a UVM error or fatal report. xezim compiles the C and C++ sources of the design
    for DPI, with the directories of its C headers on the include path, in a cache inside the run
    directory. Needs xezim 0.11.7 built from a Git checkout of main at commit 6b5a603d
    (2026-12-04) or later, or a later release. The 0.11.7 release tag is refused. Verified with xezim 0.11.7 (main, ff1c120a).
    """

    experimental = True
    executables = ("xezim",)
    locator_variables = ("XEZIM_UVM_DIR", "XEZIM_UVM_VERSION")
    simulated_time_fields = ("stop_time", "save_at")

    #: cocotb has no library of its own for xezim. Its library for VCS is a plain VPI client.
    cocotb_sim_name = "vcs"

    #: xezim reads Verilog and SystemVerilog, and finds a header through its directory (`-I`).
    reads_sources = frozenset(
        {
            SourceType.Verilog,
            SourceType.SystemVerilog,
            SourceType.VerilogHeader,
            SourceType.SVHeader,
            SourceType.C,
            SourceType.Cpp,
            SourceType.CHeader,
        }
    )

    artifacts_description = describe_artifacts(
        "log",
        checkpoint=ArtifactSpec(
            "The checkpoint that xezim saved at `save_at`. It holds the state of the simulation.",
            "when the setting `save_at` is set",
        ),
        coverage=ArtifactSpec(
            "Code, functional and assertion coverage, as xezim writes it.",
            "when the setting `code_coverage` is set",
        ),
    )

    results_description = describe_results(
        "sim.evidence",
        "sim.ended_by",
        "sim.time",
        "sim.errors",
        "sim.warnings",
        *COCOTB_METRICS,
        **{
            f"coverage.{kind}": MetricSpec(
                f"Fraction of {name} that the simulation covered, as a ratio from 0 to 1, within "
                "`code_coverage_scope`. Present when `code_coverage` selects it and the scope "
                "has something of this kind.",
                "number",
            )
            for kind, name in (
                ("statement", "statements"),
                ("branch", "branches"),
                ("toggle", "signal bits toggled in both directions"),
            )
        },
    )

    class Settings(SimFlow.Settings):
        fst: Optional[Union[str, Path]] = Field(
            None,
            description="Write the waveform as an FST file: a name in the run directory, or a "
            f"location it is delivered to ({LOCATION_FORMS}). `true` writes `dump.fst`; a name "
            "without an extension gets `.fst`. The testbench needs no `$dumpvars`.",
            json_schema_extra=waveform("fst"),
        )
        fst_scope: List[str] = Field(
            [],
            description="Limit the FST dump to the signals below these hierarchical names, such "
            "as `tb.dut` (`--fst-scope`). A name matches itself and everything below it. Needs "
            "`fst`.",
        )
        wave_suppress: List[str] = Field(
            [],
            description="Leave signals out of the VCD and FST dumps (`--wave-suppress`). A bare "
            "name, such as `alu`, is a module definition: every instance of it, at any depth, is "
            "left out. A dotted name, such as `tb.dut.alu`, is a hierarchical path: the subtree "
            "below it is left out. Needs `fst` or `vcd`.",
        )
        plusargs: List[str] = Field(
            [],
            description="Arguments for the simulation that `$test$plusargs` and "
            "`$value$plusargs` read, such as `+DEPTH=3`. Each is `+NAME` or `+NAME=VALUE`. "
            "`random_seed` sets `+seed`.",
        )
        random_seed: Union[Literal["random"], Annotated[int, Field(ge=1)]] = Field(
            1,
            description="Seed of the simulator's random numbers (`+seed=`): the same seed gives "
            'the same run. "random" draws a new seed on every run, so the flow then always runs '
            "and is never reused.",
            json_schema_extra=count(),
        )
        uvm: bool = Field(
            False,
            description="Add the UVM library (`-uvm`) that the environment variable "
            "`XEZIM_UVM_DIR` names. `XEZIM_UVM_VERSION` picks a release of a checkout that holds "
            "several. Xeda tracks these two values, not the files of the library, so an edit in "
            "place does not make a run stale.",
        )
        sdf_file: Optional[Path] = Field(
            None,
            description="SDF file that back-annotates delays (`--sdf`). xezim has no region for "
            "it: each `INSTANCE` is a dotted path from the simulation top, such as `uut.u1`. A "
            "run that annotates no signal fails.",
        )
        sdf_type: Literal["min", "typ", "max"] = Field(
            "typ", description="SDF delay type to back-annotate. Needs `sdf_file`."
        )
        code_coverage: List[Literal["stmt", "branch", "toggle"]] = Field(
            [],
            description="Kinds of code coverage to collect (`--code-coverage`): `stmt`, `branch` "
            "and `toggle`. The results `coverage.statement`, "
            "`coverage.branch` and `coverage.toggle` are ratios from 0 to 1, and the artifact "
            "`coverage` holds the details.",
        )
        code_coverage_scope: List[str] = Field(
            [],
            description="Limit code coverage to these instance subtrees and packages, such as "
            "`tb.dut` (`--code-coverage-scope`). Needs `code_coverage`.",
        )
        x_warn: bool = Field(
            False,
            description="Warn when a signal that held 0 or 1 takes an X value after time 0, "
            "and name its drivers (`--x-warn`). These warnings count like any other against "
            "`fail_severity`.",
        )
        x_warn_limit: Optional[int] = Field(
            None,
            ge=0,
            description="Stop reporting X warnings after this many; 0 sets no limit "
            "(`--x-warn-limit`). None keeps the default of xezim. Needs `x_warn`.",
            json_schema_extra=count(),
        )
        save_at: Optional[Time] = Field(
            None,
            description="Save a checkpoint at the end of the last time slot at or before this "
            "simulated time (`--save-at`), and go on. It is a whole number of femtoseconds. The "
            "run fails if it ends before it saves. The artifact `checkpoint` is the file. A "
            "checkpoint is valid only for the same design and the same xezim build. Use it with "
            "`restore` in a later run.",
        )
        restore: Optional[Path] = Field(
            None,
            description="Checkpoint to start from (`--restore`), a file that a run with "
            "`save_at` or a `$save` call wrote. A relative path is relative to the design "
            "root. The checkpoint must lie outside the run directory of the flow, which Xeda "
            "empties and rewrites: copy it next to the design first. It must come from the same "
            "design and the same xezim build. An edit of the file makes the run stale.",
        )
        xezim_flags: List[str] = Field(
            [],
            description="Extra arguments for `xezim`, placed before the source files. A file "
            "that an argument names is no input of the run. xezim ignores an option that it does "
            "not know, with a warning, and Xeda rejects an otherwise passing run on that warning, "
            "whatever `fail_severity` is.",
        )

    @cached_property
    def xezim(self) -> XezimTool:
        return XezimTool()  # pyright: ignore[reportCallIssue]

    @classmethod
    def check_settings_supported(cls, settings: Flow.Settings) -> None:
        """Refuse what xezim cannot take: a `stop_time` that is no positive whole number of
        nanoseconds, an option that the flow sets itself, a plusarg that is none, and a setting
        that only refines another one that is not set. The base class checks `save_at`."""
        super().check_settings_supported(settings)
        assert isinstance(settings, cls.Settings)
        if settings.stop_time is not None and _whole_nanoseconds(settings.stop_time) is None:
            raise FlowSettingsException(
                f"`stop_time` is {settings.stop_time}, and xezim stops a run only at a positive "
                "whole number of nanoseconds"
            )
        for setting in ("xezim_flags", "plusargs"):
            for flag in getattr(settings, setting):
                if setting == "plusargs" and not flag.startswith("+"):
                    raise FlowSettingsException(
                        f"`plusargs` holds `{flag}`, which does not start with `+`: `xezim_flags` "
                        "holds the options of `xezim`"
                    )
                name = flag.split("=", 1)[0]
                if name in OWNED_FLAGS:
                    raise FlowSettingsException(
                        f"`{setting}` holds `{flag}`, which the flow sets itself: use "
                        f"{OWNED_FLAGS[name]}"
                    )
        if settings.wave_suppress and settings.fst is None and settings.vcd is None:
            raise FlowSettingsException(
                "`wave_suppress` leaves signals out of a waveform: set `fst` or `vcd`"
            )
        for name, refined in REFINEMENTS:
            default = cls.Settings.model_fields[name].default
            if getattr(settings, name) != default and not getattr(settings, refined):
                raise FlowSettingsException(f"`{name}` refines `{refined}`: set `{refined}`")

    @classmethod
    def check_design_supported(cls, design: Design, settings: Flow.Settings | None = None) -> None:
        """Refuse a design that xezim cannot run: one with a Verilog standard that xezim does not
        parse, a C or C++ source that xezim would not compile, and a cocotb testbench that asks
        for a VCD file, which only the `$dumpfile` of an HDL testbench can name."""
        super().check_design_supported(design, settings)
        for src in design._sources_of_type(SourceType.CHeader, rtl=True, tb=True):
            if any(character.isspace() for character in str(src.path.parent)):
                raise FlowSettingsException(
                    f"the directory of the C header {src.path} has a space: xezim splits the "
                    "`-CFLAGS` that carry it at spaces, so move the header"
                )
        for src in design._sources_of_type("*", rtl=True, tb=True):
            # A declaration of a generator (a pattern) names no file yet: `run` checks the file.
            if src.generated and src.file is None:
                continue
            _check_foreign_suffix(src)
        standard = language_of(design).verilog.standard
        if standard is not None and standard not in STANDARD_FLAGS:
            raise FlowSettingsException(
                f"xezim parses IEEE 1800-2017 and 1800-2023, and `language.verilog.standard` is "
                f"{standard}: use one of {', '.join(sorted(STANDARD_FLAGS))}"
            )
        if design.tb.cocotb is not None and getattr(settings, "vcd", None) is not None:
            raise FlowSettingsException(
                "xezim writes VCD only from the `$dumpfile` of an HDL testbench, and this "
                "testbench is cocotb's: use `fst`"
            )

    def init(self) -> None:
        super().init()
        assert isinstance(self.settings, self.Settings)
        ss = self.settings
        # a flow built directly is not planned, so check here
        self.check_settings_supported(ss)

    def _simulated_tops(self) -> List[str]:
        """Return the top modules: the one that cocotb drives, or else those of the design."""
        if self.cocotb:
            top = cocotb_toplevel(self.design)
            return [top] if top else []
        return [top for top in self.design._sim_tops if top]

    def _parameters(self, top: str) -> Dict[str, Any]:
        """Return the parameters of `top`. `rtl.parameters` apply only when it is the RTL top."""
        tb_parameters = dict(self.design.tb.parameters)
        if top == self.design.rtl.top:
            return {**self.design.rtl.parameters, **tb_parameters}
        return tb_parameters

    def run(self) -> None:
        """Compile and simulate the design, in one `xezim` process."""
        assert isinstance(self.settings, self.Settings)
        ss = self.settings
        design = self.design
        self.run_directory.remove(SIM_LOG, COVERAGE_DB, CHECKPOINT)
        # `run -all` lifts the default limit of 100 ms of simulated time.
        run_for = "-all" if ss.stop_time is None else f"{_whole_nanoseconds(ss.stop_time)}ns"
        args: List[Any] = ["--dump-timescales", "-do", f"run {run_for}"]
        standard = language_of(design).verilog.standard
        if standard is not None:
            args.append(STANDARD_FLAGS[standard])
        defines = {**design.rtl.defines, **design.tb.defines}
        args += [f"-D{k}" if v is None else f"-D{k}={_value_text(v)}" for k, v in defines.items()]
        for directory in design._header_dirs(tb=True):
            args += ["-I", directory]
        for top in self._simulated_tops():
            args += ["-s", top]
            # `-g/<top>/` sets the top alone. `-G` would also rewrite the instances of the design.
            args += [
                f"-g/{top}/{name}={_value_text(value)}"
                for name, value in self._parameters(top).items()
                if value is not None
            ]
        args.append(f"+seed={ss.random_seed}")
        if ss.vcd is not None:
            args.append("--wave")
        if ss.fst is not None:
            args += ["--fst", ss.fst]
        for scope in ss.fst_scope:
            args += ["--fst-scope", scope]
        for entry in ss.wave_suppress:
            args += ["--wave-suppress", entry]
        if ss.save_at is not None:
            args += ["--save-at", f"{whole_femtoseconds(ss.save_at)}fs,{CHECKPOINT}"]
        if ss.restore is not None:
            args += ["--restore", ss.restore]
        if ss.uvm:
            args.append("-uvm")
        if ss.sdf_file:
            args += ["--sdf", ss.sdf_file, f"--sdf-{ss.sdf_type}"]
        if ss.code_coverage:
            args.append("--code-coverage=" + ",".join(ss.code_coverage))
        if ss.code_coverage_scope:
            args += ["--code-coverage-scope", ",".join(ss.code_coverage_scope)]
        if ss.x_warn:
            args.append("--x-warn")
        if ss.x_warn_limit is not None:
            args += ["--x-warn-limit", ss.x_warn_limit]
        # xezim compiles and caches the C and C++ sources of the design below this directory. By
        # default, the cache is below the home directory of the user.
        env: Dict[str, Any] = {"XEZIM_CACHE_DIR": self.run_directory.writable(CACHE_DIR)}
        if self.cocotb:
            library = self.cocotb.lib_path()
            assert library, "the cocotb VPI library was not found"
            args += ["--vpi-lib", library]
            env = {**env, **self.cocotb.env(design)}
        sources = [
            src
            for src in self.sources_read(tb=True)
            if src.type in (SourceType.Verilog, SourceType.SystemVerilog, *FOREIGN_TYPES)
        ]
        for src in sources:  # a generated source has its file only now
            _check_foreign_suffix(src)
        # `-CFLAGS` values add up, and xezim splits each at white space.
        for directory in unique(
            [
                src.path.parent
                for src in self.sources_read(tb=True)
                if src.type is SourceType.CHeader
            ]
        ):
            args += ["-CFLAGS", f"-I{directory}"]
        try:
            self.xezim.run(
                *args,
                *ss.xezim_flags,
                *(str(src) for src in sources),
                *ss.plusargs,
                env=env,
                timeout=ss.timeout_in_seconds(),
                tee=self.run_directory.writable(SIM_LOG),
                merge_stderr=True,
            )
        except NonZeroExitCode as error:
            cause = self._exit_cause()
            if cause is None or type(error) is not NonZeroExitCode:
                raise
            raise error.with_message(cause) from error

    def _exit_cause(self) -> Optional[str]:
        """Return what the transcript says ended a run with a nonzero exit status, or None.

        xezim exits with status 1 for a `$stop` and for a fatal error. The exit status alone does
        not say which one it was."""
        evidence = parse_xezim_log(self)
        if evidence is None:
            return None
        unit = f" (ticks of {evidence.time_unit})" if evidence.time_unit else ""
        for event in evidence.events:
            if event.kind == "stop":
                return (
                    f"The testbench called `$stop` at time {event.time}{unit}. A `$stop` fails "
                    "the run: use `$finish` to end it."
                )
            if event.kind == "fatal":
                return f"A fatal error ended the simulation: {event.message}"
        return None

    def has_evidence_adapter(self) -> bool:
        return not self.cocotb

    def simulation_evidence(self) -> Optional[SimEvidence]:
        return parse_xezim_log(self)

    def waveform_problem(self) -> Optional[str]:
        """Return a problem text if a run did not write the waveform it asked for, else None.

        Only the testbench can write a VCD file, so it must use the name of the setting. xezim
        writes no FST file for a design with no signal to dump, and goes on."""
        assert isinstance(self.settings, self.Settings)
        ss = self.settings
        if ss.vcd is not None and self.report_file(ss.vcd) is None:
            return (
                f"`vcd` is set, and the testbench wrote no {ss.vcd} in this run: it must call "
                f'$dumpfile("{ss.vcd}") and $dumpvars, or use `fst`, which needs neither'
            )
        if ss.fst is not None and self.report_file(ss.fst) is None:
            return f"`fst` is set, and xezim wrote no {ss.fst}: the design has no signal to dump"
        return None

    def parse_reports(self) -> bool:
        """Register the checkpoint and read the coverage ratios that the settings asked for."""
        assert isinstance(self.settings, self.Settings)
        if (
            self.settings.save_at is not None
            and self.report_file(CHECKPOINT, optional=True) is not None
        ):
            self.artifacts["checkpoint"] = CHECKPOINT
        if not self.settings.code_coverage:
            return True
        report = self.report_file(COVERAGE_DB)
        if report is None:
            return False
        try:
            coverage = json.loads(report.read_text(encoding="utf-8"))["code_coverage"]
            for kind in coverage["kinds"]:
                percent = coverage[kind]["percent"]
                if percent is not None:  # None: the scope has nothing of this kind to cover
                    self.results[f"coverage.{kind}"] = float(percent) / 100.0
        except (OSError, ValueError, KeyError, TypeError) as error:
            log.error("Cannot read coverage from %s: %s", report, error)
            return False
        self.artifacts["coverage"] = COVERAGE_DB
        return True

    def check_results(self) -> bool:
        """Judge the run, and reject a run that was to save a checkpoint and saved none, or was
        to annotate delays and annotated none, or that xezim ignored an option of `xezim_flags`.
        Each check applies only to a run that passed so far."""
        assert isinstance(self.settings, self.Settings)
        passed = super().check_results()
        if passed:
            text = read_sim_log(self, SIM_LOG)
            unknown = [
                match[1]
                for line in (text or "").splitlines()
                if (match := _UNKNOWN_FLAG.fullmatch(line)) is not None
            ]
            if unknown:
                names = ", ".join(f"'{name}'" for name in unknown)
                self.reject(f"xezim ignored {names}, which it does not know: fix `xezim_flags`")
                return False
        if passed and self.settings.save_at is not None and "checkpoint" not in self.artifacts:
            self.reject(
                f"`save_at` is {self.settings.save_at}, and xezim saved no checkpoint: the run "
                "ended earlier. Set a time before the run ends."
            )
            return False
        if passed and self.settings.sdf_file:
            text = read_sim_log(self, SIM_LOG)
            if text is not None and _NOTHING_ANNOTATED in text.splitlines():
                self.reject(
                    "xezim annotated no signal from `sdf_file`. To fix it, make each INSTANCE "
                    "in the SDF file a dotted path from the simulation top, such as `uut.u1`"
                )
                return False
        return passed

    def always_runs(self) -> Optional[str]:
        assert isinstance(self.settings, self.Settings)
        if self.settings.random_seed == "random":
            return "it draws a new random seed"
        return super().always_runs()
