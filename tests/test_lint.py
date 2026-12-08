"""Tests for fast IDE-friendly `xeda lint` adapters, path rewriting, and CLI output."""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest
from click.testing import CliRunner

from xeda._internal.cli import cli
from xeda._internal.lint.adapters import (
    parse_bsc_diagnostics,
    parse_ghdl_diagnostics,
    parse_nvc_diagnostics,
    parse_slang_diagnostics,
    parse_verilator_diagnostics,
)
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
