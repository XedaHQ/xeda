"""Tests for fast IDE-friendly `xeda lint` adapters, path rewriting, and CLI output."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path
from typing import Any

import pytest
from click.testing import CliRunner

from xeda import Design
from xeda._internal.cli import cli
from xeda._internal.lint.adapters import (
    lint_design,
    parse_bsc_diagnostics,
    parse_ghdl_diagnostics,
    parse_nvc_diagnostics,
    parse_slang_diagnostics,
    parse_verilator_diagnostics,
)
from xeda._internal.lint.types import Diagnostic, LintResult
from xeda._internal.project_cli import format_diagnostic_line

pytestmark = pytest.mark.python_compat

EXAMPLES = Path(__file__).parent.parent / "examples"


def test_parse_bsc_diagnostics_rewrites_staged_paths_relative_to_cwd(tmp_path: Path) -> None:
    real_file = tmp_path / "src" / "Bubblesort.bs"
    real_file.parent.mkdir()
    real_file.write_text("package Bubblesort where\n", encoding="utf-8")

    raw = (
        'Warning: "bsc_sources/Bubblesort.bs", line 32, column 0: (G0010)\n'
        '  Rule "rl_swap_0_1" was treated as more urgent than "rl_swap_1_2".\n'
        '    "rl_swap_0_1" cannot fire before "rl_swap_1_2"\n'
        'Error: "bsc_sources/Bubblesort.bs", line 40, column 4: (T0004)\n'
        "  Unbound variable `foo'\n"
    )
    diags, unparsed = parse_bsc_diagnostics(
        raw,
        base_dir=tmp_path / "tmp_run",
        cwd=tmp_path,
        path_map={"bsc_sources/Bubblesort.bs": real_file},
    )
    assert unparsed == ""
    assert len(diags) == 2
    assert diags[0].path == "src/Bubblesort.bs"
    assert diags[0].line == 32
    assert diags[0].column == 0
    assert diags[0].severity == "warning"
    assert diags[0].code == "G0010"
    assert "rl_swap_0_1" in diags[0].message
    assert diags[1].severity == "error"
    assert diags[1].code == "T0004"
    assert diags[1].line == 40

    line = format_diagnostic_line(
        diags[0].path,
        diags[0].line,
        diags[0].column,
        diags[0].severity,
        diags[0].message,
        code=diags[0].code,
    )
    assert line.startswith("src/Bubblesort.bs:32:0: warning [G0010]: ")


def test_parse_verilator_slang_ghdl_nvc_diagnostics(tmp_path: Path) -> None:
    sv = tmp_path / "rtl" / "top.sv"
    sv.parent.mkdir()
    sv.write_text("", encoding="utf-8")

    v_diags, _ = parse_verilator_diagnostics(
        f"%Warning-WIDTHEXPAND: {sv}:14:9: Operator ASSIGN expects 8 bits\n"
        f"%Error: {sv}:20:1: syntax error\n",
        base_dir=tmp_path,
        cwd=tmp_path,
    )
    assert len(v_diags) == 2
    assert (v_diags[0].path, v_diags[0].line, v_diags[0].column, v_diags[0].code) == (
        "rtl/top.sv",
        14,
        9,
        "WIDTHEXPAND",
    )
    assert v_diags[1].severity == "error"

    s_diags, _ = parse_slang_diagnostics(
        f"{sv}:9:5: warning: unused variable 'x' [-Wunused-variable]\n",
        base_dir=tmp_path,
        cwd=tmp_path,
    )
    assert len(s_diags) == 1
    assert (s_diags[0].path, s_diags[0].line, s_diags[0].column, s_diags[0].code) == (
        "rtl/top.sv",
        9,
        5,
        "unused-variable",
    )

    vhdl = tmp_path / "rtl" / "adder.vhdl"
    vhdl.write_text("", encoding="utf-8")
    g_diags, _ = parse_ghdl_diagnostics(
        f"{vhdl}:11:3:error: ';' is expected\n{vhdl}:12:5: identifier expected\n",
        base_dir=tmp_path,
        cwd=tmp_path,
    )
    assert len(g_diags) == 2
    assert g_diags[0].path == "rtl/adder.vhdl" and g_diags[0].line == 11
    assert g_diags[1].severity == "error" and g_diags[1].line == 12

    n_diags, _ = parse_nvc_diagnostics(
        f"** Error: no visible declaration for foo\n    > {vhdl}:15\n",
        base_dir=tmp_path,
        cwd=tmp_path,
    )
    assert len(n_diags) == 1 and n_diags[0].path == "rtl/adder.vhdl" and n_diags[0].line == 15


def test_lint_empty_project_and_nvc_vhdl87_refused(tmp_path: Path) -> None:
    proj = tmp_path / "xedaproject.yaml"
    proj.write_text("designs: []\n", encoding="utf-8")
    runner = CliRunner()
    empty = runner.invoke(cli, ["lint", "--xedaproject", str(proj), "--all-designs", "--json"])
    assert empty.exit_code != 0
    assert json.loads(empty.stdout)["error"]["code"] == "invalid_project"

    src = tmp_path / "top.vhdl"
    src.write_text("entity top is end entity;\n", encoding="utf-8")
    des = tmp_path / "vhdl87.yaml"
    des.write_text(
        "name: vhdl87\nlanguage:\n  vhdl:\n    standard: '87'\nrtl:\n  sources:\n    - top.vhdl\n  top: top\n",
        encoding="utf-8",
    )
    res87 = runner.invoke(cli, ["lint", str(des), "--tool", "nvc", "--json"])
    assert res87.exit_code != 0
    doc87 = json.loads(res87.stdout)
    assert "VHDL-1987" in doc87["results"][0]["error"]


def test_lint_cli_prints_unparsed_output_on_failure_with_diagnostics(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    sv = tmp_path / "top.sv"
    sv.write_text("module top; endmodule\n", encoding="utf-8")
    des = tmp_path / "top.yaml"
    des.write_text("name: top\nrtl:\n  sources: [top.sv]\n  top: top\n", encoding="utf-8")

    fake_result = LintResult(
        design_name="top",
        target=None,
        tool="verilator",
        outcome="failed",
        diagnostics=(
            Diagnostic(
                path="top.sv",
                line=1,
                column=8,
                severity="error",
                code="SYNTAX",
                message="unexpected token",
                tool="verilator",
            ),
        ),
        elapsed_s=0.01,
        error=None,
        unparsed_output="internal fatal detail line",
    )
    monkeypatch.setattr("xeda._internal.lint.adapters.lint_design", lambda *a, **kw: fake_result)

    runner = CliRunner()
    res = runner.invoke(cli, ["lint", str(des)])
    assert res.exit_code == 1
    assert "top.sv:1:8: error [SYNTAX]: unexpected token" in res.output
    assert "internal fatal detail line" in res.output


def test_unset_top_does_not_pass_parameters_and_multilang_auto_scopes_top(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    rtl_sv = tmp_path / "dut.sv"
    rtl_sv.write_text("module dut #(parameter int WIDTH = 8) (); endmodule\n", encoding="utf-8")
    tb_sv = tmp_path / "tb_dut.sv"
    tb_sv.write_text("module tb_dut; dut u(); endmodule\n", encoding="utf-8")
    des_no_top = Design(
        name="no_top",
        root=tmp_path,
        rtl={"sources": [str(rtl_sv)], "parameters": {"WIDTH": 16}},
        tb={"sources": [str(tb_sv)], "parameters": {"TB_PARAM": 4}},
    )
    assert des_no_top.rtl.top is None
    assert des_no_top.tb.top == ()

    recorded_cmds: list[list[str]] = []

    def _fake_which(prog: str, _env: Any) -> str | None:
        if prog in ("verilator", "slang", "bsc"):
            return f"/fake/bin/{prog}"
        return None

    def _fake_run(cmd: list[str], **_kwargs: Any) -> subprocess.CompletedProcess[str]:
        recorded_cmds.append(list(cmd))
        return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")

    monkeypatch.setattr("xeda._internal.lint.adapters._tool_env", lambda *_a, **_kw: {})
    monkeypatch.setattr("xeda._internal.lint.adapters._which", _fake_which)
    monkeypatch.setattr("xeda._internal.lint.adapters.subprocess.run", _fake_run)

    for tool_name in ("verilator", "slang"):
        recorded_cmds.clear()
        res_rtl = lint_design(des_no_top, tool=tool_name, include_tb=False, cwd=tmp_path)
        assert res_rtl.outcome == "passed"
        assert len(recorded_cmds) == 1
        assert not any(arg.startswith("-G") or arg == "-G" for arg in recorded_cmds[0])

        recorded_cmds.clear()
        res_tb = lint_design(des_no_top, tool=tool_name, include_tb=True, cwd=tmp_path)
        assert res_tb.outcome == "passed"
        assert len(recorded_cmds) == 1
        assert not any(arg.startswith("-G") or arg == "-G" for arg in recorded_cmds[0])

    bsv_file = tmp_path / "MulUnit.bsv"
    bsv_file.write_text(
        "package MulUnit;\n"
        'import "BVI" pipe_mul = module mkPipeMul(Empty); endmodule\n'
        "(* synthesize *)\n"
        "module mkMulUnit(Empty);\n"
        "endmodule\n"
        "endpackage\n",
        encoding="utf-8",
    )
    ver_file = tmp_path / "pipe_mul.v"
    ver_file.write_text(
        "module pipe_mul #(parameter WIDTH = 16) (); endmodule\n",
        encoding="utf-8",
    )
    mixed_bsv_top = Design(
        name="mixed_bsv_top",
        root=tmp_path,
        rtl={
            "sources": [str(ver_file), str(bsv_file)],
            "top": "mkMulUnit",
            "parameters": {"WIDTH": 32},
        },
    )
    recorded_cmds.clear()
    mixed_res = lint_design(mixed_bsv_top, tool="auto", include_tb=False, cwd=tmp_path)
    assert mixed_res.outcome == "passed"
    assert mixed_res.tool == "bsc+verilator"
    assert len(recorded_cmds) == 2
    bsc_cmd, ver_cmd = recorded_cmds
    assert "-g" in bsc_cmd and bsc_cmd[bsc_cmd.index("-g") + 1] == "mkMulUnit"
    assert "--top-module" not in ver_cmd
    assert not any(arg.startswith("-G") for arg in ver_cmd)

    mixed_ver_top = Design(
        name="mixed_ver_top",
        root=tmp_path,
        rtl={
            "sources": [str(ver_file), str(bsv_file)],
            "top": "pipe_mul",
            "parameters": {"WIDTH": 32},
        },
    )
    recorded_cmds.clear()
    mixed_ver_res = lint_design(mixed_ver_top, tool="auto", include_tb=False, cwd=tmp_path)
    assert mixed_ver_res.outcome == "passed"
    bsc_cmd2, ver_cmd2 = recorded_cmds
    assert "-g" not in bsc_cmd2
    assert "--top-module" in ver_cmd2 and ver_cmd2[ver_cmd2.index("--top-module") + 1] == "pipe_mul"
    assert "-GWIDTH=32" in ver_cmd2

    v_sub = tmp_path / "sub.v"
    v_sub.write_text("module sub; endmodule\n", encoding="utf-8")
    sv_macro_top = tmp_path / "macro_top.sv"
    sv_macro_top.write_text('`include "defs.svh"\n`DECL_TOP(macro_top)\n', encoding="utf-8")
    sv_hdr = tmp_path / "defs.svh"
    sv_hdr.write_text(
        "`define DECL_TOP(name) module name #(parameter int WIDTH = 8) (); sub u(); endmodule\n",
        encoding="utf-8",
    )
    mixed_v_sv = Design(
        name="mixed_v_sv",
        root=tmp_path,
        rtl={
            "sources": [str(v_sub), str(sv_macro_top), str(sv_hdr)],
            "top": "macro_top",
            "parameters": {"WIDTH": 24},
        },
    )
    for tool_name, top_flag in (("verilator", "--top-module"), ("slang", "--top")):
        recorded_cmds.clear()
        res_v_sv = lint_design(mixed_v_sv, tool=tool_name, include_tb=False, cwd=tmp_path)
        assert res_v_sv.outcome == "passed"
        assert len(recorded_cmds) == 1
        cmd = recorded_cmds[0]
        assert top_flag in cmd and cmd[cmd.index(top_flag) + 1] == "macro_top"
        if tool_name == "verilator":
            assert "-GWIDTH=24" in cmd
        else:
            assert "-G" in cmd and cmd[cmd.index("-G") + 1] == "WIDTH=24"

    vhdl_ent = tmp_path / "vhdl_top.vhdl"
    vhdl_ent.write_text("entity vhdl_top is end entity;\n", encoding="utf-8")
    mixed_vhdl_sv = Design(
        name="mixed_vhdl_sv",
        root=tmp_path,
        rtl={
            "sources": [str(v_sub), str(vhdl_ent)],
            "top": "vhdl_top",
            "parameters": {"WIDTH": 12},
        },
    )
    for tool_name, top_flag in (("verilator", "--top-module"), ("slang", "--top")):
        recorded_cmds.clear()
        res_vhdl_sv = lint_design(mixed_vhdl_sv, tool=tool_name, include_tb=False, cwd=tmp_path)
        assert res_vhdl_sv.outcome == "passed"
        assert len(recorded_cmds) == 1
        assert top_flag not in recorded_cmds[0]
        assert not any(arg.startswith("-G") for arg in recorded_cmds[0])


@pytest.mark.real_tool
def test_lint_cli_real_sv_and_bsc(monkeypatch: pytest.MonkeyPatch) -> None:
    runner = CliRunner()
    if shutil.which("slang"):
        res = runner.invoke(
            cli,
            ["lint", str(EXAMPLES / "sv" / "fifo" / "fifo.xeda.yaml"), "--tool", "slang", "--json"],
            catch_exceptions=False,
        )
        assert res.exit_code == 0, res.output
        doc = json.loads(res.stdout)
        assert doc["schema_version"] == 1
        assert doc["outcome"] == "passed"
        assert doc["results"][0]["tool"] == "slang"

    if shutil.which("bsc"):
        res = runner.invoke(
            cli,
            ["lint", str(EXAMPLES / "bluespec" / "collatz" / "collatz.yaml"), "--json"],
            catch_exceptions=False,
        )
        assert res.exit_code == 0, res.output
        doc = json.loads(res.stdout)
        assert doc["outcome"] == "passed"
        assert doc["results"][0]["tool"] == "bsc"
