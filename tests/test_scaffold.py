"""Tests for `xeda new` and `xeda init` scaffolding."""

from __future__ import annotations

import json
import os
import shutil
from pathlib import Path

import click
import pytest
from click.testing import CliRunner

from xeda import Design, Project
from xeda._internal.cli import cli
from xeda._internal.scaffold import LANG_CHOICES, plan_scaffold

pytestmark = pytest.mark.python_compat


@pytest.mark.parametrize("lang", LANG_CHOICES)
def test_new_all_languages_validate(tmp_path: Path, lang: str) -> None:
    runner = CliRunner()
    target = tmp_path / f"demo_{lang}"
    res = runner.invoke(cli, ["new", str(target), "--lang", lang, "--json"])
    assert res.exit_code == 0, res.output
    data = json.loads(res.output)
    assert data["schema_version"] == 1
    assert data["lang"] == lang
    assert data["dry_run"] is False

    design_path = target / data["design_file"]
    assert design_path.is_file()
    design = Design.load(design_path)
    assert design.name == f"demo_{lang}"

    val = runner.invoke(cli, ["validate", str(design_path), "--json"])
    assert val.exit_code == 0, val.output
    val_doc = json.loads(val.output)
    assert val_doc["valid"] is True


def test_new_project_layout_and_list_designs(tmp_path: Path) -> None:
    runner = CliRunner()
    target = tmp_path / "my_proj"
    res = runner.invoke(
        cli,
        [
            "new",
            str(target),
            "--lang",
            "sv",
            "--project",
            "--board",
            "ulx3s_85f",
            "--clock",
            "clk:50MHz",
            "--json",
        ],
    )
    assert res.exit_code == 0, res.output
    data = json.loads(res.output)
    assert data["project"] is True
    proj_file = target / "xedaproject.yaml"
    assert proj_file.is_file()
    proj = Project.load(proj_file)
    assert list(proj.designs) == ["my_proj"]

    val = runner.invoke(cli, ["validate", "--xedaproject", str(proj_file), "--json"])
    assert val.exit_code == 0, val.output
    assert json.loads(val.output)["valid"] is True

    listing = runner.invoke(cli, ["list-designs", "--xedaproject", str(proj_file), "--json"])
    assert listing.exit_code == 0, listing.output
    assert json.loads(listing.output)["designs"][0]["name"] == "my_proj"


def test_new_platform_and_cocotb_and_with_skill(tmp_path: Path) -> None:
    runner = CliRunner()
    target = tmp_path / "asic_demo"
    res = runner.invoke(
        cli,
        [
            "new",
            str(target),
            "--lang",
            "sv",
            "--tb",
            "cocotb",
            "--platform",
            "nangate45",
            "--with-skill",
            "--json",
        ],
    )
    assert res.exit_code == 0, res.output
    data = json.loads(res.output)
    assert (target / "tb" / "test_asic_demo.py").is_file()
    assert (target / ".claude" / "skills" / "xeda" / "SKILL.md").is_file()
    assert data["skill_files"]

    val = runner.invoke(cli, ["validate", str(target / data["design_file"]), "--json"])
    assert val.exit_code == 0, val.output


def test_dry_run_writes_nothing(tmp_path: Path) -> None:
    runner = CliRunner()
    target = tmp_path / "dry_demo"
    res = runner.invoke(cli, ["new", str(target), "--lang", "vhdl", "--dry-run", "--json"])
    assert res.exit_code == 0, res.output
    data = json.loads(res.output)
    assert data["dry_run"] is True
    assert not target.exists()


def test_new_refuses_non_empty_dir_and_init_refuses_existing_hdl(tmp_path: Path) -> None:
    runner = CliRunner()
    existing = tmp_path / "existing"
    existing.mkdir()
    (existing / "foo.sv").write_text("module foo; endmodule\n", encoding="utf-8")

    res_new = runner.invoke(cli, ["new", str(existing)])
    assert res_new.exit_code != 0
    assert "not empty" in res_new.output

    res_init = runner.invoke(cli, ["init", str(existing)])
    assert res_init.exit_code != 0
    assert "xeda import" in res_init.output

    res_init_json = runner.invoke(cli, ["init", str(existing), "--json"])
    assert res_init_json.exit_code != 0
    err = json.loads(res_init_json.output)
    assert err["error"]["code"] == "existing_sources"


def test_init_in_empty_directory_and_force_overwrite(tmp_path: Path) -> None:
    runner = CliRunner()
    empty = tmp_path / "fresh"
    empty.mkdir()
    res = runner.invoke(cli, ["init", str(empty), "--lang", "verilog", "--tb", "none"])
    assert res.exit_code == 0, res.output
    assert (empty / "fresh.yaml").is_file()

    res_again = runner.invoke(cli, ["init", str(empty), "--lang", "verilog"])
    assert res_again.exit_code != 0

    res_force = runner.invoke(cli, ["init", str(empty), "--lang", "verilog", "--force"])
    assert res_force.exit_code == 0, res_force.output


def test_unknown_board_and_platform_and_tb_combo(tmp_path: Path) -> None:
    runner = CliRunner()
    res_board = runner.invoke(cli, ["new", str(tmp_path / "a"), "--board", "ulx3s_85x"])
    assert res_board.exit_code == 2
    assert "Unknown board" in res_board.output

    res_plat = runner.invoke(cli, ["new", str(tmp_path / "b"), "--platform", "nonexistent_pdk"])
    assert res_plat.exit_code == 2
    assert "Unknown platform" in res_plat.output

    res_tb = runner.invoke(cli, ["new", str(tmp_path / "c"), "--lang", "sv", "--tb", "bsc"])
    assert res_tb.exit_code == 2
    assert "--tb bsc" in res_tb.output

    res_bsv_cocotb = runner.invoke(
        cli, ["new", str(tmp_path / "d"), "--lang", "bsv", "--tb", "cocotb"]
    )
    assert res_bsv_cocotb.exit_code == 2
    assert "--tb cocotb" in res_bsv_cocotb.output

    res_bsv_clk = runner.invoke(
        cli, ["new", str(tmp_path / "e"), "--lang", "bh", "--clock", "myclk:10ns"]
    )
    assert res_bsv_clk.exit_code == 2
    assert "Custom clock port" in res_bsv_clk.output

    res_collide_clk = runner.invoke(
        cli, ["new", str(tmp_path / "f"), "--lang", "sv", "--clock", "rst:10ns"]
    )
    assert res_collide_clk.exit_code == 2
    assert "collides" in res_collide_clk.output


def test_with_skill_dry_run_and_atomic_collision_check(tmp_path: Path) -> None:
    runner = CliRunner()
    dry_dir = tmp_path / "dry_skill"
    dry = runner.invoke(cli, ["new", str(dry_dir), "--with-skill", "--dry-run", "--json"])
    assert dry.exit_code == 0, dry.output
    assert ".claude/skills/xeda/SKILL.md" in json.loads(dry.stdout)["skill_files"]
    assert not dry_dir.exists()

    collide_dir = tmp_path / "collide_skill"
    skill_md = collide_dir / ".claude" / "skills" / "xeda" / "SKILL.md"
    skill_md.parent.mkdir(parents=True)
    skill_md.write_text("existing\n", encoding="utf-8")
    blocked = runner.invoke(cli, ["init", str(collide_dir), "--with-skill"])
    assert blocked.exit_code == 1
    assert "Refusing to overwrite existing skill directory" in blocked.output
    assert not (collide_dir / "collide_skill.yaml").exists()


def test_with_skill_rejects_symlinks_and_non_dir_ancestors_and_rolls_back(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    runner = CliRunner()

    dangling_dir = tmp_path / "dangling_skill"
    (dangling_dir / ".claude" / "skills").mkdir(parents=True)
    (dangling_dir / ".claude" / "skills" / "xeda").symlink_to(tmp_path / "nowhere")
    res_dangling = runner.invoke(cli, ["init", str(dangling_dir), "--with-skill"])
    assert res_dangling.exit_code == 1
    assert "symlink" in res_dangling.output
    assert not (dangling_dir / "dangling_skill.yaml").exists()

    nondir_dir = tmp_path / "file_dot_claude"
    nondir_dir.mkdir()
    (nondir_dir / ".claude").write_text("not a directory\n", encoding="utf-8")
    res_nondir = runner.invoke(cli, ["init", str(nondir_dir), "--with-skill"])
    assert res_nondir.exit_code == 1
    assert "not a directory" in res_nondir.output
    assert not (nondir_dir / "file_dot_claude.yaml").exists()

    outside = tmp_path / "outside_skill.md"
    outside.write_text("keep untouched\n", encoding="utf-8")
    force_sym_dir = tmp_path / "force_sym"
    (force_sym_dir / ".claude" / "skills" / "xeda").mkdir(parents=True)
    (force_sym_dir / ".claude" / "skills" / "xeda" / "SKILL.md").symlink_to(outside)
    res_force_sym = runner.invoke(cli, ["init", str(force_sym_dir), "--with-skill", "--force"])
    assert res_force_sym.exit_code == 1
    assert "Refusing to overwrite symlink" in res_force_sym.output
    assert outside.read_text(encoding="utf-8") == "keep untouched\n"
    assert (force_sym_dir / ".claude" / "skills" / "xeda" / "SKILL.md").is_symlink()
    assert not (force_sym_dir / "force_sym.yaml").exists()

    def _boom_install_skill(_dest: Path, force: bool = False) -> list[Path]:
        raise OSError("simulated disk full")

    monkeypatch.setattr("xeda._internal.agent_skill.install_skill", _boom_install_skill)
    rollback_dir = tmp_path / "rollback_proj"
    res_rb = runner.invoke(cli, ["new", str(rollback_dir), "--with-skill", "--json"])
    assert res_rb.exit_code == 1
    assert json.loads(res_rb.output)["error"]["code"] == "io_error"
    assert not rollback_dir.exists()


def test_rollback_verifies_inodes_before_unlinking(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    runner = CliRunner()
    concurrent_dir = tmp_path / "concurrent_proj"

    def _concurrent_create_and_fail(dest: Path, force: bool = False) -> list[Path]:
        skill_md = dest / "xeda" / "SKILL.md"
        skill_md.parent.mkdir(parents=True, exist_ok=True)
        skill_md.write_text("created concurrently\n", encoding="utf-8")
        other_tmp = tmp_path / "ext_replacement.yaml"
        other_tmp.write_text("replaced: true\n", encoding="utf-8")
        os.replace(other_tmp, concurrent_dir / "concurrent_proj.yaml")
        raise FileExistsError("created concurrently")

    monkeypatch.setattr("xeda._internal.agent_skill.install_skill", _concurrent_create_and_fail)
    res = runner.invoke(cli, ["new", str(concurrent_dir), "--with-skill", "--json"])
    assert res.exit_code == 1
    assert (concurrent_dir / ".claude" / "skills" / "xeda" / "SKILL.md").read_text(
        encoding="utf-8"
    ) == "created concurrently\n"
    assert (concurrent_dir / "concurrent_proj.yaml").read_text(
        encoding="utf-8"
    ) == "replaced: true\n"
    assert not (concurrent_dir / "rtl" / "concurrent_proj.sv").exists()


def test_plan_scaffold_sanitizes_name_and_platform_next_cmd(tmp_path: Path) -> None:
    plan = plan_scaffold(tmp_path / "123-weird name!", lang="bsv")
    assert plan.name.startswith("design_")
    assert "-" not in plan.name
    assert plan.tb == "bsc"

    asic = plan_scaffold(tmp_path / "my-asic", lang="sv", tb="none", platform="nangate45")
    assert asic.name == "my_asic"
    assert any("xeda run yosys " in cmd for cmd in asic.next_commands)

    kw_sv = plan_scaffold(tmp_path / "module", lang="verilog")
    assert kw_sv.name == "design_module"
    assert plan_scaffold(tmp_path / "bind", lang="sv").name == "design_bind"
    vhdl_dbl = plan_scaffold(tmp_path / "a__b", lang="vhdl")
    assert vhdl_dbl.name == "a_b"

    clk_underscore = plan_scaffold(tmp_path / "clk_us", lang="sv", clock="_clk:10ns")
    assert "_clk" in clk_underscore.files["rtl/clk_us.sv"]
    uclk = plan_scaffold(tmp_path / "uclk", lang="sv", tb="cocotb", clock="_clk:10ns")
    assert "dut['_clk']" in uclk.files["tb/test_uclk.py"]
    assert "dut._clk" not in uclk.files["tb/test_uclk.py"]
    clk_upper_rst = plan_scaffold(tmp_path / "clk_upper", lang="sv", clock="RST:10ns")
    assert "RST," in clk_upper_rst.files["rtl/clk_upper.sv"]

    with pytest.raises(click.ClickException, match="collides"):
        plan_scaffold(tmp_path / "clk_width", lang="sv", clock="WIDTH:10ns")
    with pytest.raises(click.ClickException, match="reserved SV keyword"):
        plan_scaffold(tmp_path / "clk_bind", lang="sv", clock="bind:10ns")


@pytest.mark.real_tool
@pytest.mark.parametrize(
    ("lang", "tool"),
    [
        ("sv", "slang"),
        ("verilog", "slang"),
        ("vhdl", "ghdl"),
        ("bsv", "bsc"),
        ("bh", "bsc"),
    ],
)
def test_scaffolded_designs_pass_real_lint(tmp_path: Path, lang: str, tool: str) -> None:
    if shutil.which(tool) is None:
        if os.environ.get("XEDA_TESTS_REQUIRE_TOOLS"):
            pytest.fail(f"{tool} is required by XEDA_TESTS_REQUIRE_TOOLS but not found on PATH")
        pytest.skip(f"{tool} not installed")
    runner = CliRunner()
    target = tmp_path / f"lint_{lang}"
    res = runner.invoke(cli, ["new", str(target), "--lang", lang, "--json"])
    assert res.exit_code == 0, res.output
    design_path = target / json.loads(res.output)["design_file"]

    lint_rtl = runner.invoke(cli, ["lint", str(design_path), "--tool", tool, "--json"])
    assert lint_rtl.exit_code == 0, lint_rtl.output
    assert json.loads(lint_rtl.output)["summary"]["failed"] == 0

    lint_tb = runner.invoke(cli, ["lint", str(design_path), "--tool", tool, "--tb", "--json"])
    assert lint_tb.exit_code == 0, lint_tb.output
    assert json.loads(lint_tb.output)["summary"]["failed"] == 0
