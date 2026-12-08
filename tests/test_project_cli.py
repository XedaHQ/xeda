"""Tests for `xeda list-designs`, `xeda validate`, YAML key positions, and parent-project hints."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from click.testing import CliRunner

from xeda._internal.cli import cli
from xeda._internal.xedaproject import find_parent_project_for_design, parent_project_hint
from xeda._internal.yaml_loader import yaml_key_positions

pytestmark = pytest.mark.python_compat


def _make_hybrid_project(tmp_path: Path) -> Path:
    (tmp_path / ".git").mkdir()
    sub_a = tmp_path / "examples" / "a"
    sub_b = tmp_path / "examples" / "b"
    sub_a.mkdir(parents=True)
    sub_b.mkdir(parents=True)

    (sub_a / "top_a.sv").write_text("module top_a(input logic clk); endmodule\n", encoding="utf-8")
    (sub_a / "a.yaml").write_text(
        "name: design_a\n"
        "rtl:\n"
        "  sources: [top_a.sv]\n"
        "  top: top_a\n"
        "  clock.port: clk\n"
        "targets:\n"
        "  fast:\n"
        "    flows:\n"
        "      yosys_fpga:\n"
        "        clock.period: 5 ns\n",
        encoding="utf-8",
    )

    (sub_b / "Top.bs").write_text("package Top where\n", encoding="utf-8")
    (sub_b / "b.yaml").write_text(
        "name: design_b\n"
        "rtl:\n"
        "  sources: [Top.bs]\n"
        "  top: mkTop\n"
        "tb:\n"
        "  top: mkTop\n",
        encoding="utf-8",
    )

    project = tmp_path / "xedaproject.yaml"
    project.write_text(
        "designs:\n"
        "  - {file: examples/a/a.yaml}\n"
        "  - {file: examples/b/b.yaml}\n"
        "flows:\n"
        "  yosys_fpga:\n"
        "    fpga.part: LFE5U-85F-6BG381C\n",
        encoding="utf-8",
    )
    return project


def test_yaml_key_positions_records_nested_and_dotted_keys(tmp_path: Path) -> None:
    path = tmp_path / "d.yaml"
    path.write_text(
        "name: demo\n" "rtl:\n" "  sources:\n" "    - a.sv\n" "  clock.port: clk\n",
        encoding="utf-8",
    )
    pos = yaml_key_positions(path)
    assert pos["name"] == (1, 1)
    assert pos["rtl"] == (2, 1)
    assert pos["rtl.sources.0"] == (4, 7)
    assert pos["rtl.clock.port"] == (5, 3)
    assert pos["rtl.clock"] == (5, 3)


def test_list_designs_json_and_table(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _make_hybrid_project(tmp_path)
    monkeypatch.chdir(tmp_path)
    runner = CliRunner()

    res = runner.invoke(cli, ["list-designs", "--json"], catch_exceptions=False)
    assert res.exit_code == 0, res.output
    doc = json.loads(res.stdout)
    assert doc["schema_version"] == 1
    names = [d["name"] for d in doc["designs"]]
    assert names == ["design_a", "design_b"]
    assert doc["designs"][0]["languages"] == ["SystemVerilog"]
    assert doc["designs"][0]["targets"] == ["fast"]
    assert doc["designs"][1]["languages"] == ["Bluespec"]

    table_res = runner.invoke(cli, ["list-designs"], catch_exceptions=False)
    assert table_res.exit_code == 0
    assert "design_a" in table_res.output
    assert "design_b" in table_res.output


def test_validate_project_passes_and_reports_clickable_errors(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _make_hybrid_project(tmp_path)
    monkeypatch.chdir(tmp_path)
    runner = CliRunner()

    ok = runner.invoke(cli, ["validate", "--json"], catch_exceptions=False)
    assert ok.exit_code == 0, ok.output
    doc = json.loads(ok.stdout)
    assert doc["schema_version"] == 1
    assert doc["valid"] is True
    assert len(doc["designs"]) == 2
    assert doc["diagnostics"] == []

    # Introduce an unknown flow name and a missing source in a.yaml.
    bad_a = tmp_path / "examples" / "a" / "a.yaml"
    bad_a.write_text(
        "name: design_a\n"
        "rtl:\n"
        "  sources: [missing.sv]\n"
        "  top: top_a\n"
        "flows:\n"
        "  yosys_fpg:\n"
        "    clock.period: 5 ns\n",
        encoding="utf-8",
    )
    fail = runner.invoke(cli, ["validate", "--json"], catch_exceptions=False)
    assert fail.exit_code == 1
    fdoc = json.loads(fail.stdout)
    assert fdoc["valid"] is False
    assert any(d["line"] == 3 for d in fdoc["diagnostics"])

    # Unknown flow name when source exists gets exact YAML line/column.
    bad_a.write_text(
        "name: design_a\n"
        "rtl:\n"
        "  sources: [top_a.sv]\n"
        "  top: top_a\n"
        "flows:\n"
        "  yosys_fpg:\n"
        "    clock.period: 5 ns\n",
        encoding="utf-8",
    )
    flow_fail = runner.invoke(cli, ["validate"], catch_exceptions=False)
    assert flow_fail.exit_code == 1
    assert "examples/a/a.yaml:6:3: error [flow_not_found]:" in flow_fail.output
    assert "yosys_fpga" in flow_fail.output


def test_parent_project_hint_finds_upper_project_and_stops_at_git(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    project = _make_hybrid_project(tmp_path)
    sub_a = tmp_path / "examples" / "a"
    match = find_parent_project_for_design(sub_a / "a.yaml", start_dir=sub_a)
    assert match == (project.resolve(), "design_a")

    hint = parent_project_hint(sub_a / "a.yaml", start_dir=sub_a)
    assert hint is not None
    assert "--xedaproject ../../xedaproject.yaml --design-name design_a" in hint

    # Running `xeda validate a.yaml` from inside `examples/a` prints the hint to stderr.
    monkeypatch.chdir(sub_a)
    res = CliRunner().invoke(cli, ["validate", "a.yaml"], catch_exceptions=False)
    assert res.exit_code == 0
    assert "Parent project ../../xedaproject.yaml lists this design as 'design_a'" in res.output
