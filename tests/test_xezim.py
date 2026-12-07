"""The xezim flow: its evidence, read from native transcripts, and the behavior of the real tool."""

import json
import signal
import subprocess
import sys
import threading
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Dict, Optional

import pytest

from xeda import Design
from xeda._internal.design import SourceType
from xeda._internal.flow import FlowSettingsException
from xeda._internal.run_dir import RunDirectoryError
from xeda._internal.flow.sim_evidence import SimEvent
from xeda._internal.flow_runner import DefaultRunner, get_flow_class
from xeda._internal.flows import Xezim
from xeda._internal.flows.xezim import XezimTool, parse_xezim_log
from xeda._internal.tool import ToolException
from xeda._internal.units import Time

from .tool_utils import HANG_GUARD, require_cocotb, require_xezim, use_fake_tools

BANNER = "=== xezim 0.11.7 ===\ngit e826641 (2026-10-31T02:47:36-07:00)\n"
TIMESCALES = (
    "=== module timescales (2 modules) ===\n"
    "  sub                          10ns / 1ns\n"
    "  tb                           1ns / 100ps   (a note)\n"
    "======================================\n"
)
FINISHED = "Simulation finished at time 15 ($finish called)\n"
STOPPED = "Simulation stopped at time 15 ($stop called)\n"
TIMESCALE = "`timescale 1ns/1ps\n"


def _evidence(tmp_path: Path, text: str, stop_time: Optional[str] = None):
    """Read `text` as the transcript of a run with `stop_time`."""
    transcript = tmp_path / "sim.log"
    transcript.write_text(text, encoding="utf-8")
    flow: Any = SimpleNamespace(
        report_file=lambda path: transcript,
        settings=SimpleNamespace(stop_time=None if stop_time is None else Time(stop_time)),
    )
    return parse_xezim_log(flow)


def test_the_tick_is_the_finest_precision_of_the_design(tmp_path: Path) -> None:
    evidence = _evidence(tmp_path, BANNER + TIMESCALES + FINISHED)
    assert (evidence.ended_by, evidence.time, evidence.time_unit) == ("finish", 15, "100ps")


def test_a_transcript_without_timescales_has_no_time_unit(tmp_path: Path) -> None:
    assert _evidence(tmp_path, FINISHED).time_unit is None


@pytest.mark.parametrize("text", ["", BANNER, BANNER + "Simulation error: no top\n"])
def test_a_transcript_without_an_end_line_is_no_evidence(tmp_path: Path, text: str) -> None:
    assert _evidence(tmp_path, text) is None


def test_an_empty_event_queue_is_no_finish(tmp_path: Path) -> None:
    evidence = _evidence(tmp_path, BANNER + TIMESCALES + "Simulation finished at time 15\n")
    assert evidence.ended_by == "drained"


def test_the_output_of_a_design_cannot_stand_in_for_the_end_line(tmp_path: Path) -> None:
    """The native line comes after every `final` block, so the last line decides."""
    spoofed = (
        FINISHED + "Simulation finished at time 15 ($finish called)"
        "Simulation finished at time 15\n"
    )
    assert _evidence(tmp_path, BANNER + spoofed).ended_by == "drained"


def test_output_without_a_newline_cannot_hide_the_end_line(tmp_path: Path) -> None:
    evidence = _evidence(tmp_path, "no newline" + FINISHED)
    assert (evidence.ended_by, evidence.time) == ("finish", 15)


def test_diagnostics_become_events(tmp_path: Path) -> None:
    diagnostics = (
        "** Error: oops\n   Time: 5  Scope: tb.u\n"
        "** Warning\n   Time: 6  Scope: tb\n"
        "** Info: a note\n   Time: 6  Scope: tb\n"
    )
    events = _evidence(tmp_path, TIMESCALES + diagnostics + FINISHED).events
    assert [(event.kind, event.time, event.message) for event in events] == [
        ("error", 5, "oops (in tb.u)"),
        ("warning", 6, "(in tb)"),
        ("finish", 15, ""),
    ]


def test_output_without_a_newline_cannot_hide_a_diagnostic(tmp_path: Path) -> None:
    evidence = _evidence(tmp_path, "text** Error: oops\n   Time: 5  Scope: tb\n" + FINISHED)
    assert [event.kind for event in evidence.events] == ["error", "finish"]


def test_a_diagnostic_needs_no_context_line(tmp_path: Path) -> None:
    """A timing violation has none, and a run with one still exits with status 0."""
    violation = (
        "** Error: $setup( d:10 ns, posedge ck:11 ns, 5 ns ) violation in t.u at time 11 ns\n"
    )
    evidence = _evidence(tmp_path, violation + FINISHED)
    assert [event.kind for event in evidence.events] == ["error", "finish"]
    assert evidence.events[0].time is None
    assert "violation in t.u" in evidence.events[0].message


def test_an_error_of_the_tool_is_an_error(tmp_path: Path) -> None:
    """xezim counts these as errors too, and a run with one exits with status 0."""
    text = "[xezim][error] $readmemh: 'a' does not name an unpacked memory (t=0)\n" + FINISHED
    event = _evidence(tmp_path, text).events[0]
    assert (event.kind, event.time) == ("error", None)
    assert "does not name an unpacked memory" in event.message


def test_text_of_a_testbench_that_only_says_error_is_no_event(tmp_path: Path) -> None:
    evidence = _evidence(tmp_path, "Error: 0 mismatches\nERROR count = 0\n" + FINISHED)
    assert [event.kind for event in evidence.events] == ["finish"]


@pytest.mark.parametrize(
    "line, kind",
    [
        ("UVM_ERROR t.sv(8) @ 10000: uvm_test_top [id] broken\n", "error"),
        ("UVM_FATAL t.sv(8) @ 10000: uvm_test_top [id] broken\n", "fatal"),
        ("UVM_WARNING t.sv(8) @ 10000: uvm_test_top [id] odd\n", "warning"),
    ],
)
def test_a_uvm_report_is_an_event(tmp_path: Path, line: str, kind: str) -> None:
    """A failing UVM test ends by `$finish` with status 0, so this line is its only trace."""
    event = _evidence(tmp_path, line + FINISHED).events[0]
    assert event.kind == kind
    assert "t.sv(8)" in event.message


@pytest.mark.parametrize(
    "line",
    [
        "UVM_ERROR :    0\n",
        "UVM_ERROR :    1\n",
        "UVM_FATAL :    0\n",
        "UVM_INFO t.sv(1) @ 0: top [id] no UVM_ERROR found\n",
        "UVM_INFO t.sv(1) @ 0: top [id] UVM_FATAL count is 0\n",
    ],
)
def test_other_uvm_text_is_no_event(tmp_path: Path, line: str) -> None:
    assert [event.kind for event in _evidence(tmp_path, line + FINISHED).events] == ["finish"]


def test_a_let_error_of_the_tool_is_an_error(tmp_path: Path) -> None:
    text = "Error: too many arguments (IEEE 1800-2023 \u00a711.13)\n" + FINISHED
    assert _evidence(tmp_path, text).events[0].kind == "error"


def test_a_warning_of_the_tool_counts_only_while_simulating(tmp_path: Path) -> None:
    """Elaboration ends where `--dump-timescales` prints its block."""
    text = (
        "[xezim][warning] port width mismatch\n"
        + TIMESCALES
        + "[xezim][warning] randomize() failed\n"
        + "[WARN] settle limit was exhausted 1 time(s)\n"
        + FINISHED
    )
    events = _evidence(tmp_path, text).events
    assert [(event.kind, event.message) for event in events[:-1]] == [
        ("warning", "randomize() failed"),
        ("warning", "settle limit was exhausted 1 time(s)"),
    ]


def test_the_default_timeout_of_uvm_is_no_warning(tmp_path: Path) -> None:
    """Every UVM run prints this, so it would fail each one at `fail_severity: warning`."""
    line = "[xezim][warning] a #delay evaluated to a pathological real value 9.2000e15 at t.sv\n"
    events = _evidence(tmp_path, TIMESCALES + line + FINISHED).events
    assert [event.kind for event in events] == ["finish"]


def test_a_stop_is_an_error_with_a_stop_event(tmp_path: Path) -> None:
    evidence = _evidence(tmp_path, TIMESCALES + STOPPED)
    assert (evidence.ended_by, evidence.time, evidence.time_unit) == ("error", 15, "100ps")
    assert [(event.kind, event.time, event.message) for event in evidence.events] == [
        ("stop", 15, "$stop")
    ]


def test_a_stop_line_that_lacks_its_suffix_is_no_end(tmp_path: Path) -> None:
    assert _evidence(tmp_path, "Simulation stopped at time 15\n") is None


def test_a_fatal_error_of_the_tool_is_a_fatal_event(tmp_path: Path) -> None:
    line = "[xezim][fatal] null object dereference: 'h' read through a null handle (t=0)\n"
    evidence = _evidence(tmp_path, line + FINISHED)
    assert evidence.ended_by == "fatal"
    assert [(event.kind, event.message) for event in evidence.events[:1]] == [
        ("fatal", "null object dereference: 'h' read through a null handle (t=0)")
    ]


@pytest.mark.parametrize(
    "line",
    [
        "Error: cannot save '/no/dir/x.ckpt': No such file or directory (os error 2)\n",
        "Error: cannot restart from 'x.ckpt': not a checkpoint of this design\n",
    ],
)
def test_a_checkpoint_error_is_an_error(tmp_path: Path, line: str) -> None:
    """The run exits with status 0 after it."""
    event = _evidence(tmp_path, line + FINISHED).events[0]
    assert (event.kind, event.message) == ("error", line[len("Error: ") :].strip())


def test_an_unknown_option_is_no_event_of_the_log(tmp_path: Path) -> None:
    """`check_results` rejects the run for it, so it is no event that `fail_severity` ranks."""
    text = "Warning: unknown flag '--bogus' (ignored)\n" + TIMESCALES + FINISHED
    assert _evidence(tmp_path, text).events == [SimEvent(kind="finish", time=15)]


def test_a_fatal_event_decides_the_end(tmp_path: Path) -> None:
    evidence = _evidence(tmp_path, "** Fatal: boom\n   Time: 5  Scope: tb\n" + FINISHED)
    assert evidence.ended_by == "fatal"


def test_a_signal_is_no_finish(tmp_path: Path) -> None:
    """xezim exits with status 0 and claims `$finish` when a signal stops it."""
    interrupted = "[xezim] interrupted at time 15 - finalizing waveform dumps\n"
    evidence = _evidence(tmp_path, interrupted + FINISHED)
    assert evidence.ended_by == "error"
    assert [event.kind for event in evidence.events] == ["error"]


def test_a_requested_stop_time_is_reached_at_exactly_that_time(tmp_path: Path) -> None:
    text = TIMESCALES + "Simulation finished at time 20\n"
    evidence = _evidence(tmp_path, text, stop_time="2 ns")
    assert (evidence.ended_by, evidence.time, evidence.time_unit) == ("stop_time", 20, "100ps")


def test_an_end_before_the_stop_time_drained(tmp_path: Path) -> None:
    text = TIMESCALES + "Simulation finished at time 10\n"
    assert _evidence(tmp_path, text, stop_time="2 ns").ended_by == "drained"


def test_a_stop_time_without_a_tick_stays_unconfirmed(tmp_path: Path) -> None:
    evidence = _evidence(tmp_path, "Simulation finished at time 20\n", stop_time="2 ns")
    assert (evidence.ended_by, evidence.time_unit) == ("stop_time", None)


def test_a_limit_that_nobody_asked_for_is_a_stop_time(tmp_path: Path) -> None:
    """`judge_evidence` fails a stop time without a `stop_time` setting."""
    text = (
        "[xezim][hang-report] simulation reached --max-time (9 ticks) without $finish\n"
        "Simulation finished at time 5\n"
    )
    assert _evidence(tmp_path, text).ended_by == "stop_time"


def _settings(**values) -> Xezim.Settings:
    return Xezim.Settings(**values)


@pytest.mark.parametrize("stop_time", ["1500 ps", "1 fs", "0 ns"])
def test_a_stop_time_that_is_no_positive_whole_nanosecond_is_refused(stop_time: str) -> None:
    with pytest.raises(FlowSettingsException, match="whole number of nanoseconds"):
        Xezim.check_settings_supported(_settings(stop_time=stop_time))


@pytest.mark.parametrize(
    "flag, setting",
    [
        ("-do", "`stop_time`"),
        ("--max-time=5ns", "`stop_time`"),
        ("--error-exit", "`fail_severity`"),
        ("+seed=3", "`random_seed`"),
        ("-l", "the log of the run"),
        ("--cache", "a run writes only in its run directory"),
        ("--cache-dir=c", "a run writes only in its run directory"),
        ("--preprocess", "`xezim` always simulates"),
        ("--sdf-max", "`sdf_type`"),
        ("--sv2017", "`language.verilog.standard`"),
        ("-sv17compat", "`language.verilog.standard`"),
        ("+cover=sb", "`code_coverage`"),
        ("-top", "`tb.top`"),
        ("-seed=4", "`random_seed`"),
        ("-svseed", "`random_seed`"),
        ("--save-at=5ns", "`save_at`"),
        ("--restore", "`restore`"),
        ("--fst-scope=tb", "`fst_scope`"),
        ("--fst-scope-file", "`fst_scope`"),
        ("-fst_scope_file", "`fst_scope`"),
        ("-fst-scope-file=f", "`fst_scope`"),
        ("--wave-suppress", "`wave_suppress`"),
        ("--wave-suppress-module=m", "`wave_suppress`"),
        ("--wave-suppress-file", "`wave_suppress`"),
        ("-wave_suppress_file", "`wave_suppress`"),
        ("-xezim_env", "`XEZIM_\\*` variables"),
        ("--xezim-env=f", "`XEZIM_\\*` variables"),
    ],
)
def test_an_option_of_the_flow_is_refused_in_the_flags(flag: str, setting: str) -> None:
    with pytest.raises(FlowSettingsException, match=setting):
        Xezim.check_settings_supported(_settings(xezim_flags=[flag]))


def test_other_flags_pass() -> None:
    Xezim.check_settings_supported(_settings(xezim_flags=["--relax-implicit-static", "+nospecify"]))


@pytest.mark.parametrize(
    "values, refined",
    [
        ({"sdf_type": "max"}, "sdf_file"),
        ({"x_warn_limit": 5}, "x_warn"),
        ({"code_coverage_scope": ["tb.dut"]}, "code_coverage"),
    ],
)
def test_a_refinement_needs_what_it_refines(values: Dict[str, Any], refined: str) -> None:
    with pytest.raises(FlowSettingsException, match=f"set `{refined}`"):
        Xezim.check_settings_supported(_settings(**values))


@pytest.mark.parametrize(
    "plusarg, message",
    [
        ("DEPTH=3", "does not start with"),
        ("+seed=3", "`random_seed`"),
        ("+seed", "`random_seed`"),
    ],
)
def test_a_plusarg_that_is_none_is_refused(plusarg: str, message: str) -> None:
    with pytest.raises(FlowSettingsException, match=message):
        Xezim.check_settings_supported(_settings(plusargs=[plusarg]))


def test_plusargs_pass() -> None:
    Xezim.check_settings_supported(_settings(plusargs=["+DEPTH=3", "+VERBOSE"]))


def test_a_wave_suppress_needs_a_waveform() -> None:
    with pytest.raises(FlowSettingsException, match="set `fst` or `vcd`"):
        Xezim.check_settings_supported(_settings(wave_suppress=["alu"]))
    Xezim.check_settings_supported(_settings(wave_suppress=["alu"], fst=True))
    Xezim.check_settings_supported(_settings(wave_suppress=["alu"], vcd=True))


def test_a_save_time_that_is_no_whole_femtosecond_is_refused() -> None:
    with pytest.raises(FlowSettingsException, match="whole number of femtoseconds"):
        Xezim.check_settings_supported(_settings(save_at="0.5 fs"))


@pytest.mark.parametrize("name", ["a.h", "a.v", "a"])
def test_a_c_source_that_xezim_would_not_compile_is_refused(tmp_path: Path, name: str) -> None:
    (tmp_path / "tb.sv").write_text("module tb; endmodule\n")
    (tmp_path / name).write_text("")
    design = Design(
        name="d",
        root=tmp_path,
        rtl={"sources": [], "top": None},
        tb={"sources": ["tb.sv", {"file": name, "type": "C"}], "top": "tb"},
    )
    with pytest.raises(FlowSettingsException, match=r"extensions \.c, \.C, \.cc, \.cpp"):
        Xezim.check_design_supported(design, _settings())


@pytest.mark.parametrize("name", ["a.c", "a.cc", "a.cpp", "a.cxx", "a.c++", "a.C"])
def test_a_c_source_that_xezim_compiles_is_accepted(tmp_path: Path, name: str) -> None:
    (tmp_path / "tb.sv").write_text("module tb; endmodule\n")
    (tmp_path / name).write_text("")
    design = Design(
        name="d",
        root=tmp_path,
        rtl={"sources": [], "top": None},
        tb={"sources": ["tb.sv", {"file": name, "type": "Cpp"}], "top": "tb"},
    )
    Xezim.check_design_supported(design, _settings())


def test_the_flow_reads_c_and_cpp_sources() -> None:
    assert {SourceType.C, SourceType.Cpp} <= get_flow_class("xezim").reads_sources


def test_an_old_release_is_refused() -> None:
    assert XezimTool.model_fields["minimum_version"].default == (0, 11, 7)
    assert "$stop" in XezimTool.minimum_version_reason


def _design(root: Path, top: str = "tb", **values: Any) -> Design:
    """A design whose testbench is the file `tb.sv`, which the caller wrote."""
    tb = {"sources": ["tb.sv"], "top": top}
    return Design(name="d", root=root, tb=tb, rtl={"sources": [], "top": None}, **values)


@pytest.mark.parametrize("standard", ["2005", "09"])
def test_a_standard_that_xezim_does_not_parse_is_refused(tmp_path: Path, standard: str) -> None:
    (tmp_path / "tb.sv").write_text("module tb; endmodule\n")
    design = _design(tmp_path, language={"verilog": {"standard": standard}})
    with pytest.raises(FlowSettingsException, match="1800-2017 and 1800-2023"):
        Xezim.check_design_supported(design, _settings())


def test_vcd_with_cocotb_is_refused(tmp_path: Path) -> None:
    (tmp_path / "dut.sv").write_text("module dut; endmodule\n")
    (tmp_path / "t.py").write_text("")
    design = Design(
        name="d",
        root=tmp_path,
        rtl={"sources": ["dut.sv"], "top": "dut"},
        tb={"sources": ["t.py"], "cocotb": True},
    )
    with pytest.raises(FlowSettingsException, match="use `fst`"):
        Xezim.check_design_supported(design, _settings(vcd=True))


def test_the_flow_reads_verilog_and_no_vhdl() -> None:
    flow = get_flow_class("xezim")
    assert SourceType.SystemVerilog in flow.reads_sources
    assert SourceType.Vhdl not in flow.reads_sources


def _simulate(tmp_path: Path, testbench: str, design: Optional[Design] = None, **settings: Any):
    """Run `testbench` on the real xezim."""
    require_xezim()
    root = tmp_path / "design"
    root.mkdir(parents=True, exist_ok=True)
    (root / "tb.sv").write_text(TIMESCALE + testbench, encoding="utf-8")
    runner = DefaultRunner(tmp_path / "runs", display_results=False)
    flow = runner.run_flow(Xezim, design or _design(root), settings)
    assert flow is not None
    return flow


@pytest.mark.real_tool
def test_a_finish_passes_with_the_time_in_femtoseconds(tmp_path: Path) -> None:
    flow = _simulate(tmp_path, "module tb; initial #10 $finish; endmodule\n")
    assert flow.succeeded
    assert flow.results["sim.ended_by"] == "finish"
    assert flow.results["sim.time"] == 10_000_000


@pytest.mark.real_tool
def test_a_silent_finish_passes(tmp_path: Path) -> None:
    assert _simulate(tmp_path, "module tb; initial #10 $finish(0); endmodule\n").succeeded


@pytest.mark.real_tool
def test_a_stop_fails_and_says_why(tmp_path: Path) -> None:
    flow = _simulate(tmp_path, "module tb; initial #10 $stop; endmodule\n")
    assert not flow.succeeded
    assert flow.results["sim.ended_by"] == "error"
    assert [e["kind"] for e in flow.results["sim.evidence"]["events"]] == ["stop"]
    assert flow.results["error"]["code"] == "nonzero_exit"
    assert "called `$stop`" in flow.results["error"]["message"]


@pytest.mark.real_tool
def test_an_empty_event_queue_fails(tmp_path: Path) -> None:
    flow = _simulate(tmp_path, "module tb; initial #10 $display(0); endmodule\n")
    assert not flow.succeeded
    assert flow.results["sim.ended_by"] == "drained"


@pytest.mark.real_tool
def test_an_error_fails_at_the_default_severity(tmp_path: Path) -> None:
    flow = _simulate(tmp_path, 'module tb; initial begin $error("e"); $finish; end endmodule\n')
    assert not flow.succeeded
    assert flow.results["sim.errors"] == 1
    assert "e (in tb)" in flow.results["error"]["message"]


@pytest.mark.real_tool
def test_an_error_below_the_severity_passes(tmp_path: Path) -> None:
    testbench = 'module tb; initial begin $error("e"); $finish; end endmodule\n'
    assert _simulate(tmp_path, testbench, fail_severity="failure").succeeded


@pytest.mark.real_tool
def test_a_warning_counts_only_at_its_severity(tmp_path: Path) -> None:
    testbench = 'module tb; initial begin $warning("w"); $finish; end endmodule\n'
    assert _simulate(tmp_path / "a", testbench).succeeded
    assert not _simulate(tmp_path / "b", testbench, fail_severity="warning").succeeded


TIMING = (
    "module ff(input d, input ck); reg n;\n"
    "  specify $setup(d, posedge ck, 5, n); endspecify\n"
    "endmodule\n"
    "module tb; reg d = 0, c = 0; ff u(d, c);\n"
    "  initial begin #10 d = 1; #1 c = 1; #1 $finish; end\n"
    "endmodule\n"
)


@pytest.mark.real_tool
def test_a_timing_violation_fails(tmp_path: Path) -> None:
    flow = _simulate(tmp_path, TIMING)
    assert not flow.succeeded
    assert flow.results["sim.errors"] == 1
    assert "violation in tb.u" in flow.results["error"]["message"]


@pytest.mark.real_tool
def test_an_error_of_the_tool_fails(tmp_path: Path) -> None:
    testbench = 'module tb; reg a; initial begin $readmemh("m.hex", a); $finish; end endmodule\n'
    flow = _simulate(tmp_path, testbench)
    assert not flow.succeeded
    assert "does not name an unpacked memory" in flow.results["error"]["message"]


@pytest.mark.real_tool
@pytest.mark.parametrize("severity", ["ERROR", "FATAL"])
def test_a_uvm_failure_fails(tmp_path: Path, severity: str) -> None:
    """The line that UVM prints, since CI has no UVM library. xezim exits with status 0."""
    report = f"UVM_{severity} tb.sv(8) @ 10: uvm_test_top [id] broken"
    testbench = f'module tb; initial begin $display("{report}"); $finish; end endmodule\n'
    flow = _simulate(tmp_path, testbench)
    assert not flow.succeeded
    assert flow.results["sim.errors"] == 1


@pytest.mark.real_tool
def test_a_failed_randomize_counts_as_a_warning(tmp_path: Path) -> None:
    testbench = (
        "module tb; class C; rand int x; constraint c {x > 0; x < 0;} endclass\n"
        "  C o = new; int r;\n"
        "  initial begin r = o.randomize(); $finish; end\n"
        "endmodule\n"
    )
    flow = _simulate(tmp_path, testbench)
    assert flow.succeeded
    assert flow.results["sim.warnings"] == 1


@pytest.mark.real_tool
def test_an_elaboration_warning_is_no_runtime_warning(tmp_path: Path) -> None:
    testbench = (
        "module sub(input [1:0] x); endmodule\n"
        "module tb; wire [3:0] a; sub u(.x(a)); initial #1 $finish; endmodule\n"
    )
    flow = _simulate(tmp_path, testbench, fail_severity="warning")
    assert flow.succeeded
    assert flow.results["sim.warnings"] == 0


@pytest.mark.real_tool
def test_a_failed_assertion_fails(tmp_path: Path) -> None:
    testbench = (
        "module tb; reg c = 0, a = 0; always #5 c = ~c;\n"
        "  assert property (@(posedge c) a);\n"
        "  initial #7 $finish;\n"
        "endmodule\n"
    )
    flow = _simulate(tmp_path, testbench)
    assert not flow.succeeded
    assert flow.results["sim.errors"] >= 1


@pytest.mark.real_tool
def test_an_illegal_bin_fails(tmp_path: Path) -> None:
    testbench = (
        "module tb; reg c = 0; reg [1:0] v = 2;\n"
        "  covergroup g @(posedge c); coverpoint v { illegal_bins bad = {2}; } endgroup\n"
        "  g i = new;\n"
        "  initial begin #1 c = 1; #1 $finish; end\n"
        "endmodule\n"
    )
    flow = _simulate(tmp_path, testbench)
    assert not flow.succeeded
    assert flow.results["sim.errors"] == 1


@pytest.mark.real_tool
def test_a_fatal_fails(tmp_path: Path) -> None:
    flow = _simulate(tmp_path, 'module tb; initial $fatal(1, "f"); endmodule\n')
    assert not flow.succeeded


@pytest.mark.real_tool
def test_a_parse_error_fails(tmp_path: Path) -> None:
    assert not _simulate(tmp_path, "module tb; initial begin end\n").succeeded


CLOCK = "module tb; reg c = 0; always #5 c = ~c; endmodule\n"


@pytest.mark.real_tool
def test_a_stop_time_passes_at_exactly_that_time(tmp_path: Path) -> None:
    """The last event of this run is at 5 ns: the end is at the request, not at the last event."""
    flow = _simulate(tmp_path, CLOCK, stop_time="7 ns")
    assert flow.succeeded
    assert flow.results["sim.ended_by"] == "stop_time"
    assert flow.results["sim.time"] == 7_000_000


@pytest.mark.real_tool
def test_a_run_goes_past_the_default_limit_of_the_tool(tmp_path: Path) -> None:
    testbench = "module tb; initial #200_000_000 $finish; endmodule\n"
    flow = _simulate(tmp_path, testbench)
    assert flow.succeeded
    assert flow.results["sim.time"] == 200 * 10**12


@pytest.mark.real_tool
def test_a_timeout_fails_although_the_tool_exits_with_status_0(tmp_path: Path) -> None:
    """xeda stops the tool with a signal, which xezim takes as a clean end."""
    flow = _simulate(tmp_path, CLOCK, timeout="1 s")
    assert not flow.succeeded
    assert flow.results["error"]["code"] == "timeout"


@pytest.mark.real_tool
@pytest.mark.parametrize("number", [signal.SIGTERM, signal.SIGINT])
def test_a_signal_gives_the_exit_status_of_the_signal(tmp_path: Path, number: int) -> None:
    """The closing line still claims `$finish`, so the interruption line stays the proof."""
    require_xezim()
    source = tmp_path / "tb.sv"
    source.write_text(
        TIMESCALE + "module tb; reg c = 0; always #5 c = ~c;\n"
        '  initial begin #1 $display("ready"); $fflush; end\n'
        "endmodule\n"
    )
    with subprocess.Popen(
        ["xezim", "-do", "run -all", "-s", "tb", str(source)],
        cwd=tmp_path,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        # `pytest &` in a non-interactive shell starts its children with SIGINT ignored.
        preexec_fn=lambda: signal.signal(signal.SIGINT, signal.SIG_DFL),
    ) as process:
        assert process.stdout is not None
        watchdog = threading.Timer(HANG_GUARD, process.kill)
        watchdog.start()
        # A running testbench proves that the simulation has its handler.
        for line in process.stdout:
            if line.strip() == "ready":
                break
        process.send_signal(number)
        output = process.stdout.read()
        watchdog.cancel()
    assert process.returncode == 128 + number
    assert "interrupted at time" in output
    assert "($finish called)" in output


@pytest.mark.real_tool
def test_parameters_reach_the_top_alone(tmp_path: Path) -> None:
    """`-G` would rewrite the value that the instance gives to `sub`."""
    root = tmp_path / "design"
    root.mkdir()
    testbench = (
        'module sub #(parameter W = 2) (); initial $display("sub W=%0d", W); endmodule\n'
        'module tb #(parameter W = 1, parameter string S = "a");\n'
        "  sub #(.W(9)) u();\n"
        '  initial begin $display("top W=%0d S=%s D=%0d", W, S, `DEPTH); $finish; end\n'
        "endmodule\n"
    )
    (root / "tb.sv").write_text(testbench)
    design = Design(
        name="d",
        root=root,
        rtl={"sources": [], "top": None},
        tb={
            "sources": ["tb.sv"],
            "top": "tb",
            "parameters": {"W": 5, "S": "text"},
            "defines": {"DEPTH": 3},
        },
    )
    flow = _simulate(tmp_path, testbench, design=design)
    assert flow.succeeded
    text = (flow.run_path / "sim.log").read_text()
    assert "top W=5 S=text D=3" in text
    assert "sub W=9" in text


@pytest.mark.real_tool
def test_parameters_reach_every_top(tmp_path: Path) -> None:
    root = tmp_path / "design"
    root.mkdir()
    testbench = (
        'module tb #(parameter W = 1); initial begin $display("tb W=%0d", W); #1 $finish; end\n'
        "endmodule\n"
        'module chk #(parameter W = 2); initial $display("chk W=%0d", W); endmodule\n'
    )
    (root / "tb.sv").write_text(testbench)
    design = Design(
        name="d",
        root=root,
        rtl={"sources": [], "top": None},
        tb={"sources": ["tb.sv"], "top": ["tb", "chk"], "parameters": {"W": 5}},
    )
    flow = _simulate(tmp_path, testbench, design=design)
    assert flow.succeeded
    text = (flow.run_path / "sim.log").read_text()
    assert "tb W=5" in text and "chk W=5" in text


@pytest.mark.real_tool
def test_a_header_is_found_through_its_directory(tmp_path: Path) -> None:
    root = tmp_path / "design"
    (root / "inc").mkdir(parents=True)
    (root / "inc" / "values.svh").write_text("`define ANSWER 42\n")
    testbench = (
        '`include "values.svh"\n'
        'module tb; initial begin $display("%0d", `ANSWER); $finish; end endmodule\n'
    )
    (root / "tb.sv").write_text(testbench)
    design = Design(
        name="d",
        root=root,
        rtl={"sources": [], "top": None},
        tb={"sources": ["tb.sv", "inc/values.svh"], "top": "tb"},
    )
    assert _simulate(tmp_path, testbench, design=design).succeeded


@pytest.mark.real_tool
def test_fst_needs_nothing_from_the_testbench(tmp_path: Path) -> None:
    flow = _simulate(tmp_path, "module tb; reg a = 0; initial #10 $finish; endmodule\n", fst=True)
    assert flow.succeeded
    assert (flow.run_path / "dump.fst").exists()


DUMPS = 'initial begin $dumpfile("dump.vcd"); $dumpvars(0, tb); #10 $finish; end'


@pytest.mark.real_tool
def test_vcd_comes_from_the_testbench(tmp_path: Path) -> None:
    flow = _simulate(tmp_path, f"module tb; {DUMPS} endmodule\n", vcd=True)
    assert flow.succeeded
    assert (flow.run_path / "dump.vcd").exists()


@pytest.mark.real_tool
def test_vcd_takes_the_name_of_the_setting(tmp_path: Path) -> None:
    testbench = f"module tb; {DUMPS.replace('dump.vcd', 'waves.vcd')} endmodule\n"
    flow = _simulate(tmp_path, testbench, vcd="waves.vcd")
    assert flow.succeeded
    assert (flow.run_path / "waves.vcd").exists()


@pytest.mark.real_tool
def test_vcd_fails_a_testbench_that_writes_another_name(tmp_path: Path) -> None:
    flow = _simulate(tmp_path, f"module tb; {DUMPS} endmodule\n", vcd="waves.vcd")
    assert not flow.succeeded
    assert "wrote no waves.vcd" in flow.results["error"]["message"]


@pytest.mark.real_tool
def test_vcd_fails_a_testbench_that_dumps_nothing(tmp_path: Path) -> None:
    flow = _simulate(tmp_path, "module tb; initial #10 $finish; endmodule\n", vcd=True)
    assert not flow.succeeded
    assert "wrote no dump.vcd" in flow.results["error"]["message"]


@pytest.mark.real_tool
def test_fst_reaches_its_location(tmp_path: Path) -> None:
    location = tmp_path / "out" / "w.fst"
    testbench = "module tb; reg a = 0; initial #10 $finish; endmodule\n"
    flow = _simulate(tmp_path, testbench, fst=location)
    assert flow.succeeded
    assert (flow.run_path / "dump.fst").exists()
    assert location.exists()


@pytest.mark.real_tool
def test_fst_fails_a_design_with_no_signal(tmp_path: Path) -> None:
    flow = _simulate(tmp_path, "module tb; initial #10 $finish; endmodule\n", fst=True)
    assert not flow.succeeded
    assert "no signal to dump" in flow.results["error"]["message"]


@pytest.mark.real_tool
def test_coverage_gives_results_and_an_artifact(tmp_path: Path) -> None:
    testbench = (
        "module tb; reg a = 0;\n"
        "  always @* if (a) $display(1); else $display(0);\n"
        "  initial begin #1 a = 1; #1 $finish; end\n"
        "endmodule\n"
    )
    flow = _simulate(tmp_path, testbench, code_coverage=["stmt", "branch"])
    assert flow.succeeded
    assert 0 < flow.results["coverage.statement"] <= 1
    assert 0 < flow.results["coverage.branch"] <= 1
    assert "coverage.toggle" not in flow.results
    assert flow.artifacts["coverage"] == "xezim_cov.json"
    assert json.loads((flow.run_path / "xezim_cov.json").read_text())["code_coverage"]


def test_coverage_is_a_ratio_from_zero_to_one(tmp_path: Path) -> None:
    """xezim reports a percentage. Xeda reports a ratio, as for `utilization`."""
    (tmp_path / "tb.sv").write_text("module tb; endmodule\n")
    flow = Xezim(
        Xezim.Settings.from_input({"code_coverage": ["stmt", "toggle"]}),
        _design(tmp_path),
        tmp_path,
    )
    (tmp_path / "xezim_cov.json").write_text(
        json.dumps(
            {
                "code_coverage": {
                    "kinds": ["statement", "toggle"],
                    "statement": {"covered": 3, "total": 4, "percent": 75.0},
                    "toggle": {"covered": 0, "total": 0, "percent": None},
                }
            }
        )
    )
    assert flow.parse_reports()
    assert flow.results["coverage.statement"] == 0.75
    assert "coverage.toggle" not in flow.results


@pytest.mark.real_tool
def test_coverage_of_nothing_is_no_result_and_no_failure(tmp_path: Path) -> None:
    testbench = "module tb; initial $finish; endmodule\n"
    flow = _simulate(tmp_path, testbench, code_coverage=["branch"])
    assert flow.succeeded
    assert "coverage.branch" not in flow.results


GATE = (
    "module cbuf(input a, output y); assign y = a; specify (a => y) = (8, 9); endspecify endmodule\n"
    "module tb; reg a = 0; wire y; cbuf uut(.a(a), .y(y));\n"
    '  always @(y) $display("y=%b at %0t", y, $time);\n'
    "  initial begin #1 a = 1; #50 $finish; end\n"
    "endmodule\n"
)


def _sdf(path: Path, instance: str) -> Path:
    path.write_text(
        f'(DELAYFILE (SDFVERSION "3.0") (DESIGN "tb") (TIMESCALE 1ns)\n'
        f' (CELL (CELLTYPE "cbuf") (INSTANCE {instance})\n'
        "  (DELAY (ABSOLUTE (IOPATH a y (10:20:30) (10:20:30))))))\n"
    )
    return path


@pytest.mark.real_tool
@pytest.mark.parametrize("delay, arrival", [("min", 11), ("typ", 21), ("max", 31)])
def test_sdf_delays_apply(tmp_path: Path, delay: str, arrival: int) -> None:
    sdf = _sdf(tmp_path / "d.sdf", "uut")
    flow = _simulate(tmp_path, GATE, sdf_file=sdf, sdf_type=delay)
    assert flow.succeeded
    assert f"y=1 at {arrival * 1000}" in (flow.run_path / "sim.log").read_text()


@pytest.mark.real_tool
def test_an_edited_sdf_file_makes_the_run_stale(tmp_path: Path) -> None:
    sdf = _sdf(tmp_path / "d.sdf", "uut")
    first = _simulate(tmp_path, GATE, sdf_file=sdf)
    assert "y=1 at 21000" in (first.run_path / "sim.log").read_text()
    sdf.write_text(sdf.read_text().replace("10:20:30", "10:40:30"))
    second = _simulate(tmp_path, GATE, sdf_file=sdf)
    assert "y=1 at 41000" in (second.run_path / "sim.log").read_text()


@pytest.mark.real_tool
def test_sdf_that_annotates_nothing_is_rejected(tmp_path: Path) -> None:
    flow = _simulate(tmp_path, GATE, sdf_file=_sdf(tmp_path / "d.sdf", "elsewhere"))
    assert not flow.succeeded
    assert "annotated no signal" in flow.results["error"]["message"]


@pytest.mark.real_tool
def test_x_warnings_are_in_the_log(tmp_path: Path) -> None:
    testbench = "module tb; reg b = 0; initial begin #1 b = 1'bx; #1 $finish; end endmodule\n"
    flow = _simulate(tmp_path, testbench, x_warn=True, x_warn_limit=1)
    assert flow.succeeded
    assert "X on 'b'" in (flow.run_path / "sim.log").read_text()


@pytest.mark.real_tool
def test_the_seed_gives_the_same_run(tmp_path: Path) -> None:
    testbench = 'module tb; initial begin $display("r=%0d", $random); $finish; end endmodule\n'
    runs = [_simulate(tmp_path / name, testbench, random_seed=7) for name in ("a", "b")]
    logs = [flow.run_path / "sim.log" for flow in runs]
    assert logs[0].read_text().count("r=") == 1
    line = [text for text in logs[0].read_text().splitlines() if text.startswith("r=")]
    assert line and line[0] in logs[1].read_text()


@pytest.mark.real_tool
def test_a_random_seed_reaches_the_tool(tmp_path: Path) -> None:
    flow = _simulate(tmp_path, "module tb; initial $finish; endmodule\n", random_seed="random")
    assert flow.succeeded
    assert "random seed:" in (flow.run_path / "sim.log").read_text()


def test_a_random_seed_always_runs(tmp_path: Path) -> None:
    (tmp_path / "tb.sv").write_text("module tb; endmodule\n")
    flow = Xezim({"random_seed": "random"}, _design(tmp_path), tmp_path / "run")
    assert flow.always_runs() == "it draws a new random seed"


@pytest.mark.real_tool
def test_a_standard_reaches_the_tool(tmp_path: Path, monkeypatch) -> None:
    arguments = []
    run = XezimTool.run

    def recording_run(self, *args, **kwargs):
        arguments.extend(args)
        return run(self, *args, **kwargs)

    monkeypatch.setattr(XezimTool, "run", recording_run)
    root = tmp_path / "design"
    root.mkdir()
    (root / "tb.sv").write_text("")
    design = _design(root, language={"verilog": {"standard": "2017"}})
    flow = _simulate(tmp_path, "module tb; initial $finish; endmodule\n", design=design)
    assert flow.succeeded
    assert "--sv2017" in arguments


@pytest.mark.real_tool
def test_cocotb_runs_on_its_stock_library(tmp_path: Path) -> None:
    require_cocotb()
    require_xezim()
    root = tmp_path / "design"
    root.mkdir()
    (root / "dut.sv").write_text(
        TIMESCALE + "module dut(input logic clk, input logic [7:0] a, output logic [7:0] q);\n"
        "  always_ff @(posedge clk) q <= a + 1;\n"
        "endmodule\n"
    )
    (root / "test_dut.py").write_text(
        "import cocotb\n"
        "from cocotb.clock import Clock\n"
        "from cocotb.triggers import ReadOnly, RisingEdge\n\n\n"
        "@cocotb.test()\n"
        "async def increments(dut):\n"
        '    cocotb.start_soon(Clock(dut.clk, 10, unit="ns").start())\n'
        "    dut.a.value = 5\n"
        "    await RisingEdge(dut.clk)\n"
        "    await RisingEdge(dut.clk)\n"
        "    await ReadOnly()\n"
        "    assert dut.q.value == 6\n"
    )
    design = Design(
        name="d",
        root=root,
        rtl={"sources": ["dut.sv"], "top": "dut"},
        tb={"sources": ["test_dut.py"], "cocotb": True},
    )
    runner = DefaultRunner(tmp_path / "runs", display_results=False)
    flow = runner.run_flow(Xezim, design, {"fst": True})
    assert flow is not None and flow.succeeded
    assert flow.results["cocotb.tests"] == 1
    assert (flow.run_path / "dump.fst").exists()


def _fake(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, state: str = "finish", **settings: Any):
    """Run the fake xezim, which reports `state`, and return the flow and its command."""
    use_fake_tools(monkeypatch)
    monkeypatch.setenv("XEDA_FAKE_XEZIM_STATE", state)
    root = tmp_path / "design"
    root.mkdir(parents=True, exist_ok=True)
    (root / "tb.sv").write_text("module tb; endmodule\n")
    (root / "model.c").write_text("int one(void) { return 1; }\n")
    design = Design(
        name="d",
        root=root,
        rtl={"sources": [], "top": None},
        tb={"sources": ["tb.sv", "model.c"], "top": "tb"},
    )
    runner = DefaultRunner(tmp_path / "runs", display_results=False)
    flow = runner.run_flow(Xezim, design, settings)
    assert flow is not None
    invocations = flow.run_path / "fake_xezim.invocations"
    command = json.loads(invocations.read_text().splitlines()[-1]) if invocations.exists() else []
    return flow, command


def test_the_sources_precede_the_plusargs_and_c_sources_reach_the_tool(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    flow, command = _fake(tmp_path, monkeypatch, plusargs=["+DEPTH=3", "+VERBOSE"])
    assert flow.succeeded
    tail = command[command.index(str(tmp_path / "design" / "tb.sv")) :]
    assert tail == [
        str(tmp_path / "design" / "tb.sv"),
        str(tmp_path / "design" / "model.c"),
        "+DEPTH=3",
        "+VERBOSE",
    ]


def test_the_cache_of_the_tool_is_in_the_run_directory(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    flow, _ = _fake(tmp_path, monkeypatch)
    cache = (flow.run_path / "fake_xezim.cache_dir").read_text()
    assert Path(cache) == flow.run_path / "xezim_cache"


def test_waveform_scopes_and_suppressions_reach_the_tool(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _, command = _fake(
        tmp_path,
        monkeypatch,
        fst=True,
        fst_scope=["tb.a", "tb.b"],
        wave_suppress=["alu", "tb.a.u"],
    )
    pairs = list(zip(command, command[1:]))
    assert [b for a, b in pairs if a == "--fst-scope"] == ["tb.a", "tb.b"]
    assert [b for a, b in pairs if a == "--wave-suppress"] == ["alu", "tb.a.u"]


def test_a_checkpoint_is_saved_and_registered(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    flow, command = _fake(tmp_path, monkeypatch, save_at="2 ns")
    assert command[command.index("--save-at") + 1] == "2000000fs,checkpoint.ckpt"
    assert flow.succeeded
    assert flow.artifacts["checkpoint"] == "checkpoint.ckpt"
    assert (flow.run_path / "checkpoint.ckpt").exists()


def test_a_run_that_ends_before_the_save_time_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    flow, _ = _fake(tmp_path, monkeypatch, save_at="9 ns")
    assert not flow.succeeded
    assert "checkpoint" not in flow.artifacts
    assert "`save_at` is 9 ns, and xezim saved no checkpoint" in flow.results["error"]["message"]


def test_a_checkpoint_is_restored_from_an_absolute_path(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / "design").mkdir()
    (tmp_path / "design" / "saved.ckpt").write_text("x")
    flow, command = _fake(tmp_path, monkeypatch, restore="saved.ckpt")
    assert flow.succeeded
    assert command[command.index("--restore") + 1] == str(tmp_path / "design" / "saved.ckpt")


@pytest.mark.parametrize(
    "state, text",
    [
        ("stop", "called `$stop`"),
        ("tool_fatal", "A fatal error ended the simulation: null object dereference"),
    ],
)
def test_the_error_of_a_run_that_exits_with_status_1_says_the_cause(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, state: str, text: str
) -> None:
    flow, _ = _fake(tmp_path, monkeypatch, state)
    assert not flow.succeeded
    error = flow.results["error"]
    assert (error["code"], error["exit_status"]) == ("nonzero_exit", 1)
    assert text in error["message"]


@pytest.mark.parametrize(
    "state, text",
    [
        ("save_error", "cannot save"),
    ],
)
def test_a_run_with_a_silent_error_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, state: str, text: str
) -> None:
    flow, _ = _fake(tmp_path, monkeypatch, state, save_at="2 ns")
    assert not flow.succeeded
    assert text in flow.results["error"]["message"]


@pytest.mark.parametrize("fail_severity", ["warning", "error", "fatal"])
def test_a_misspelled_flag_fails_the_run(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, fail_severity: str
) -> None:
    """The option reaches the tool, and every `fail_severity` rejects the run."""
    flow, command = _fake(
        tmp_path, monkeypatch, "unknown_flag", xezim_flags=["--bogus"], fail_severity=fail_severity
    )
    assert "--bogus" in command
    assert not flow.succeeded
    message = flow.results["error"]["message"]
    assert "'--bogus'" in message and "fix `xezim_flags`" in message


def test_a_correct_run_with_the_unknown_flag_state_passes_without_the_option(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    flow, command = _fake(tmp_path, monkeypatch, "unknown_flag")
    assert "--bogus" not in command
    assert flow.succeeded


def test_a_misspelled_flag_rejects_a_cocotb_run_that_passed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = tmp_path / "design"
    root.mkdir()
    (root / "dut.sv").write_text("module dut; endmodule\n")
    design = Design(
        name="d",
        root=root,
        rtl={"sources": ["dut.sv"], "top": "dut"},
        tb={"sources": [], "cocotb": True},
    )
    flow = Xezim(Xezim.Settings(), design, tmp_path)
    flow.start_run()
    (flow.run_path / "results.xml").write_text(
        '<testsuites><testsuite name="t" tests="1"><testcase name="ok"/></testsuite></testsuites>'
    )
    (flow.run_path / "sim.log").write_text("Warning: unknown flag '--bogus' (ignored)\n" + FINISHED)
    assert flow.check_results() is False
    assert "fix `xezim_flags`" in (flow.rejection or "")


def test_a_checkpoint_inside_the_run_directory_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Xeda empties the run directory of the flow, so a checkpoint there would be lost."""
    inside = tmp_path / "runs" / "d" / "xezim" / "old.ckpt"
    inside.parent.mkdir(parents=True)
    (tmp_path / "runs" / ".xeda-run-root").write_text("")
    inside.write_text("a checkpoint\n")
    with pytest.raises(RunDirectoryError, match=r"old\.ckpt lies in .*empties and rewrites"):
        _fake(tmp_path, monkeypatch, restore=inside)


def test_a_generated_c_declaration_without_a_suffix_plans(tmp_path: Path) -> None:
    """The generator has not run, so a pattern names no file and has no suffix to check."""
    (tmp_path / "gen.py").write_text("")
    (tmp_path / "tb.sv").write_text("module tb; endmodule\n")
    design = Design(
        name="d",
        root=tmp_path,
        rtl={
            "sources": [{"path": "gen/*", "type": "C"}],
            "top": None,
            "generator": {
                "executable": sys.executable,
                "args": ["gen.py"],
                "sources": ["gen.py"],
            },
        },
        tb={"sources": ["tb.sv"], "top": "tb"},
    )
    Xezim.check_design_supported(design, _settings())


def test_a_located_c_source_with_a_wrong_suffix_is_refused_before_the_run(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from xeda._internal.flows.xezim import _check_foreign_suffix

    (tmp_path / "model.txt").write_text("int one(void) { return 1; }\n")
    design = Design(
        name="d",
        root=tmp_path,
        rtl={"sources": [{"path": "model.txt", "type": "C"}], "top": None},
    )
    with pytest.raises(FlowSettingsException, match="only with one of the extensions"):
        _check_foreign_suffix(design.rtl.sources[0])


@pytest.mark.real_tool
def test_plusargs_reach_the_testbench(tmp_path: Path) -> None:
    testbench = (
        "module tb; integer depth;\n"
        "  initial begin\n"
        '    if ($value$plusargs("DEPTH=%d", depth)) $display("depth=%0d", depth);\n'
        '    $display("verbose=%0d", $test$plusargs("VERBOSE"));\n'
        "    $finish;\n"
        "  end\n"
        "endmodule\n"
    )
    flow = _simulate(tmp_path, testbench, plusargs=["+DEPTH=7", "+VERBOSE"])
    assert flow.succeeded
    text = (flow.run_path / "sim.log").read_text()
    assert "depth=7" in text and "verbose=1" in text


@pytest.mark.real_tool
def test_a_c_function_is_called_and_the_cache_stays_in_the_run_directory(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The tool caches below `XDG_CACHE_HOME` or the home directory, unless the flow sets it."""
    home = tmp_path / "home"
    cache_home = tmp_path / "cache_home"
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("XDG_CACHE_HOME", str(cache_home))
    root = tmp_path / "design"
    root.mkdir()
    (root / "add.c").write_text("int add_one(int x) { return x + 1; }\n")
    testbench = (
        'module tb; import "DPI-C" function int add_one(int x);\n'
        '  initial begin $display("r=%0d", add_one(41)); $finish; end\n'
        "endmodule\n"
    )
    (root / "tb.sv").write_text(testbench)
    design = Design(
        name="d",
        root=root,
        rtl={"sources": [], "top": None},
        tb={"sources": ["tb.sv", "add.c"], "top": "tb"},
    )
    flow = _simulate(tmp_path, testbench, design=design)
    assert flow.succeeded
    assert "r=42" in (flow.run_path / "sim.log").read_text()
    assert any((flow.run_path / "xezim_cache").rglob("*.so")) or any(
        (flow.run_path / "xezim_cache").rglob("*.dylib")
    )
    assert not home.exists() and not cache_home.exists()


TWO_BLOCKS = (
    "module sub(input c, output reg q); initial q = 0; always @(posedge c) q <= ~q; endmodule\n"
    "module tb; reg c = 0; wire q1, q2; sub a(c, q1); sub b(c, q2);\n"
    "  always #5 c = ~c;\n"
    "  initial #100 $finish;\n"
    "endmodule\n"
)


@pytest.mark.real_tool
def test_fst_scope_limits_the_dump(tmp_path: Path) -> None:
    flow = _simulate(tmp_path, TWO_BLOCKS, fst=True, fst_scope=["tb.a"])
    assert flow.succeeded
    assert "dumping 2 signals" in (flow.run_path / "sim.log").read_text()


@pytest.mark.real_tool
def test_wave_suppress_leaves_a_module_out(tmp_path: Path) -> None:
    flow = _simulate(tmp_path, TWO_BLOCKS, fst=True, wave_suppress=["sub"])
    assert flow.succeeded
    assert "dumping 3 signals" in (flow.run_path / "sim.log").read_text()


CHECKPOINTED = (
    "module tb; reg c = 0; always #5 c = ~c;\n"
    '  always @(posedge c) $display("tick %0t", $time);\n'
    "  initial #100 $finish;\n"
    "endmodule\n"
)


@pytest.mark.real_tool
def test_a_checkpoint_saves_and_a_second_run_resumes_from_it(tmp_path: Path) -> None:
    first = _simulate(tmp_path / "first", CHECKPOINTED, save_at="50 ns")
    assert first.succeeded
    checkpoint = first.run_path / first.artifacts["checkpoint"]
    assert checkpoint.is_file()
    second = _simulate(tmp_path / "second", CHECKPOINTED, restore=checkpoint)
    assert second.succeeded
    text = (second.run_path / "sim.log").read_text()
    assert "[xezim] restored" in text
    assert "tick 55000" in text and "tick 45000" not in text


@pytest.mark.real_tool
def test_a_save_time_after_the_end_of_the_run_fails(tmp_path: Path) -> None:
    flow = _simulate(tmp_path, CHECKPOINTED, save_at="500 ns")
    assert not flow.succeeded
    assert "saved no checkpoint" in flow.results["error"]["message"]


@pytest.mark.real_tool
def test_a_checkpoint_that_cannot_be_written_fails(tmp_path: Path) -> None:
    """The testbench saves to a missing directory. xezim reports it and exits with status 0."""
    testbench = (
        "module tb; initial begin\n"
        '  #1 $save("/nonexistent/directory/x.ckpt");\n'
        "  #1 $finish;\n"
        "end endmodule\n"
    )
    flow = _simulate(tmp_path, testbench)
    assert not flow.succeeded
    assert "cannot save" in flow.results["error"]["message"]


@pytest.mark.real_tool
def test_a_fatal_of_the_tool_fails(tmp_path: Path) -> None:
    testbench = (
        "module tb; class C; int x; endclass C h;\n"
        "  initial begin $display(h.x); $finish; end\n"
        "endmodule\n"
    )
    flow = _simulate(tmp_path, testbench)
    assert not flow.succeeded
    assert flow.results["sim.ended_by"] == "fatal"


@pytest.mark.real_tool
def test_an_option_that_xezim_does_not_know_fails(tmp_path: Path) -> None:
    flow = _simulate(tmp_path, "module tb; initial $finish; endmodule\n", xezim_flags=["--bogus"])
    assert not flow.succeeded
    assert "'--bogus'" in flow.results["error"]["message"]


def _header_design(root: Path, value: int) -> Design:
    """A design whose C source includes a header from another directory."""
    (root / "inc").mkdir(parents=True, exist_ok=True)
    (root / "src").mkdir(exist_ok=True)
    (root / "tb.sv").write_text(TIMESCALE + HEADER_TESTBENCH)
    (root / "inc" / "value.h").write_text(f"#define VALUE {value}\n")
    (root / "src" / "add.c").write_text(
        '#include "value.h"\nint add_value(int x) { return x + VALUE; }\n'
    )
    return Design(
        name="d",
        root=root,
        rtl={"sources": [], "top": None},
        tb={"sources": ["tb.sv", "src/add.c", "inc/value.h"], "top": "tb"},
    )


HEADER_TESTBENCH = (
    'module tb; import "DPI-C" function int add_value(int x);\n'
    '  initial begin $display("r=%0d", add_value(40)); $finish; end\n'
    "endmodule\n"
)


@pytest.mark.real_tool
def test_an_edited_c_header_makes_the_run_stale(tmp_path: Path) -> None:
    """The header lies in another directory than the C source: its directory is an include path."""
    root = tmp_path / "design"
    root.mkdir()
    first = _simulate(tmp_path, HEADER_TESTBENCH, design=_header_design(root, 2))
    assert first.succeeded
    assert "r=42" in (first.run_path / "sim.log").read_text()
    second = _simulate(tmp_path, HEADER_TESTBENCH, design=_header_design(root, 5))
    assert "r=45" in (second.run_path / "sim.log").read_text()


def test_the_directory_of_a_c_header_is_an_include_directory(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    use_fake_tools(monkeypatch)
    root = tmp_path / "design"
    root.mkdir()
    (root / "tb.sv").write_text("module tb; endmodule\n")
    design = _header_design(root, 1)
    flow = DefaultRunner(tmp_path / "runs", display_results=False).run_flow(Xezim, design, {})
    assert flow is not None and flow.succeeded
    command = json.loads((flow.run_path / "fake_xezim.invocations").read_text().splitlines()[-1])
    assert command[command.index("-CFLAGS") + 1] == f"-I{root / 'inc'}"
    assert str(root / "inc" / "value.h") not in command


def _tool(monkeypatch: pytest.MonkeyPatch, version: str, git_line: str) -> XezimTool:
    """Build the tool, which checks its version, from a `-V` output with this Git line."""
    output = f"xezim version {version}\n{git_line}\ntag {version}\n"
    monkeypatch.setattr(XezimTool, "version_output", output)
    return XezimTool()


def test_a_build_of_the_release_tag_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    with pytest.raises(ToolException) as raised:
        _tool(monkeypatch, "0.11.7", "git 76251c09 (2026-11-21T16:15:20-08:00)")
    message = str(raised.value)
    assert "76251c09" in message and "2026-11-21T16:15:20-08:00" in message
    assert "6b5a603d" in message and "release after 0.11.7" in message
    assert "$stop" in message


@pytest.mark.parametrize(
    ("version", "git_line"),
    [
        ("0.11.7", "git ff1c120a (2026-12-06T23:40:03-08:00)"),
        ("0.11.7", "git 6b5a603d (2026-12-05T07:12:32+00:00)"),  # the same instant, in UTC
        ("0.11.8", "git 76251c09 (2026-11-21T16:15:20-08:00)"),
        ("0.11.8", "git unknown (unknown)"),
    ],
)
def test_a_build_with_the_fix_or_of_a_later_release_is_accepted(
    monkeypatch: pytest.MonkeyPatch, version: str, git_line: str
) -> None:
    _tool(monkeypatch, version, git_line)


@pytest.mark.parametrize(
    "git_line",
    [
        "git unknown (unknown)",  # a build without Git, such as one of the tag's source archive
        "git abc (not a date)",
        "git abc (2026-12-06T23:40:03)",  # no time zone
        "",
    ],
)
def test_a_build_of_0_11_7_without_a_readable_date_is_refused(
    monkeypatch: pytest.MonkeyPatch, git_line: str
) -> None:
    """Without a commit date, nothing shows that the build has the `$stop` fix."""
    with pytest.raises(ToolException) as raised:
        _tool(monkeypatch, "0.11.7", git_line)
    assert "6b5a603d" in str(raised.value) and "Git checkout" in str(raised.value)
