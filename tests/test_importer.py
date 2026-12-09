"""Tests for `xeda import` static analysis, Makefile/filelist parsing, and YAML emission."""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest
from click.testing import CliRunner

from xeda import Design, Project
from xeda._internal.cli import cli
from xeda._internal.importer import analyze_path, emit_import
from xeda._internal.importer.filelists import parse_filelist
from xeda._internal.importer.makefile_probe import MakeProbeResult
from xeda._internal.importer.makefile_static import parse_makefile_static


def test_makefile_static_else_ifeq_and_no_shell_exec(tmp_path: Path) -> None:
    marker = tmp_path / "should_not_exist"
    inc = tmp_path / "common.mk"
    inc.write_text(
        "ifeq ($(TOPLANG),BSV)\n"
        "TOPFILE = src/Top.bsv\n"
        "else ifeq ($(TOPLANG),BH)\n"
        "TOPFILE = src/Top.bs\n"
        "else\n"
        "TOPFILE = src/Top.BAD\n"
        "endif\n"
        "BSC_COMP_FLAGS = -cpp $(BSC_COMP_FLAG1)\n",
        encoding="utf-8",
    )
    mk = tmp_path / "Makefile"
    mk.write_text(
        f"TOPLANG = BH\n" f"BAD := $(shell touch {marker})\n" f"include common.mk\n",
        encoding="utf-8",
    )
    info = parse_makefile_static(mk, env={})
    assert info.bsc_top_file == "src/Top.bs"
    assert info.bsc_cpp is True
    assert not marker.exists()
    assert not info.unresolved


def test_filelist_parser_nested_incdir_define_and_unresolved_env(tmp_path: Path) -> None:
    sub = tmp_path / "sub"
    sub.mkdir()
    (sub / "inc").mkdir()
    (sub / "a.sv").write_text("module a; endmodule\n", encoding="utf-8")
    (sub / "inner.f").write_text(
        "+incdir+inc\n" "+define+FOO=1+BAR\n" "a.sv\n",
        encoding="utf-8",
    )
    top_f = tmp_path / "files.f"
    top_f.write_text(
        "// comment\n" "-F sub/inner.f\n" "$UNSET_RTL_ROOT/missing.sv\n",
        encoding="utf-8",
    )
    info = parse_filelist(top_f)
    assert (sub / "a.sv").resolve() in info.files
    assert (sub / "inc").resolve() in info.incdirs
    assert info.defines == {"FOO": "1", "BAR": True}
    assert any(u.name == "UNSET_RTL_ROOT" for u in info.unresolved)


def test_import_bluespec_project_hybrid_and_single_file(tmp_path: Path) -> None:
    # Build a mini multi-example Bluespec Classic repo mirroring ICFP2020 edge cases.
    res_dir = tmp_path / "Examples" / "Resources"
    res_dir.mkdir(parents=True)
    (res_dir / "Utils.bs").write_text(
        "package Utils where\nval :: Int 8\nval = 1\n", encoding="utf-8"
    )
    (res_dir / "Include.mk").write_text(
        "TOPFILE = src/Top.bs\n" "TOPMODULE = mkTop\n" "BSC_PATH = src:../Resources:+\n",
        encoding="utf-8",
    )

    # 1. Sim-only example with stray duplicate Top2.bs.
    eg1 = tmp_path / "Examples" / "Eg01_Hello"
    (eg1 / "src").mkdir(parents=True)
    (eg1 / "Makefile").write_text("include ../Resources/Include.mk\n", encoding="utf-8")
    (eg1 / "src" / "Top.bs").write_text(
        "package Top where\n"
        "{-# verilog mkTop #-}\n"
        "mkTop :: Module Empty\n"
        "mkTop = module\n"
        '  rules "r": when True ==> $finish 0\n',
        encoding="utf-8",
    )
    (eg1 / "src" / "Top2.bs").write_text("package Top where\nbroken\n", encoding="utf-8")

    # 2. Shared RTL + TB file with #ifdef OPTION1 / OPTION2 variants.
    eg2 = tmp_path / "Examples" / "Eg02_Sort"
    (eg2 / "src").mkdir(parents=True)
    (eg2 / "Makefile").write_text(
        "BSC_COMP_FLAG1 = -Xcpp '-D OPTION1'\n"
        "BSC_COMP_FLAGS = -cpp $(BSC_COMP_FLAG1) $(BSC_COMP_FLAG2)\n"
        "include ../Resources/Include.mk\n",
        encoding="utf-8",
    )
    (eg2 / "src" / "Sort.bs").write_text(
        "package Sort where\n"
        "import Utils\n"
        "#ifdef OPTION1\n"
        "x :: Int 8\nx = val\n"
        "#elif defined(OPTION2)\n"
        "x :: Int 8\nx = val + 1\n"
        "#endif\n",
        encoding="utf-8",
    )
    (eg2 / "src" / "Top.bs").write_text(
        "package Top where\n"
        "import Sort\n"
        "{-# verilog mkSort_nt #-}\n"
        "mkSort_nt :: Module (Reg (Int 8))\n"
        "mkSort_nt = mkReg x\n"
        "{-# verilog mkTop #-}\n"
        "mkTop :: Module Empty\n"
        "mkTop = module\n"
        '  rules "r": when True ==> $finish 0\n',
        encoding="utf-8",
    )

    # 3. Incomplete example with unresolved external FLUTE dependency.
    eg3 = tmp_path / "Examples" / "Eg03_Flute"
    (eg3 / "src").mkdir(parents=True)
    (eg3 / "Makefile").write_text(
        "REPO ?= $(FLUTE)\n" "BSC_PATH = src:$(REPO)/src_Core:+\n" "TOPFILE = src/Top.bs\n",
        encoding="utf-8",
    )
    (eg3 / "src" / "Top.bs").write_text(
        "package Top where\n"
        "import Semi_FIFOF\n"
        "{-# verilog mkTop #-}\n"
        "mkTop :: Module Empty\n"
        "mkTop = module\n"
        '  rules "r": when True ==> $finish 0\n',
        encoding="utf-8",
    )

    runner = CliRunner()
    # Dry-run JSON first.
    dry = runner.invoke(cli, ["import", str(tmp_path), "--project", "--dry-run", "--json"])
    assert dry.exit_code == 0, dry.output
    doc = json.loads(dry.output)
    assert doc["schema_version"] == 1
    assert doc["dry_run"] is True
    assert not (tmp_path / "xedaproject.yaml").exists()

    by_name = {c["name"]: c for c in doc["candidates"]}
    assert by_name["eg01_hello"]["incomplete"] is False
    assert by_name["eg01_hello"]["rtl"]["sources"] == ["src/Top.bs"]
    assert by_name["eg01_hello"]["tb"]["top"] == "mkTop"
    assert any(ex["file"] == "src/Top2.bs" for ex in by_name["eg01_hello"]["excluded_files"])

    assert by_name["eg02_sort"]["incomplete"] is False
    assert by_name["eg02_sort"]["rtl"]["top"] == "mkSort_nt"
    assert by_name["eg02_sort"]["tb"]["top"] == "mkTop"
    assert by_name["eg02_sort"]["tb"]["sources"] == []
    assert by_name["eg02_sort"]["rtl"]["sources"] == [
        "../Resources/Utils.bs",
        "src/Sort.bs",
        "src/Top.bs",
    ]
    assert by_name["eg02_sort"]["flows"]["bsc"]["cpp"] is True
    assert set(by_name["eg02_sort"]["targets"]) == {"option1", "option2"}
    assert by_name["eg02_sort"]["rtl"]["defines"] == {}

    assert by_name["eg03_flute"]["incomplete"] is True
    assert any(u["name"] == "FLUTE" for u in by_name["eg03_flute"]["unresolved"])
    assert any(u["name"] == "Semi_FIFOF" for u in by_name["eg03_flute"]["unresolved"])

    # Real Hybrid emit.
    res = runner.invoke(cli, ["import", str(tmp_path), "--project", "--json"])
    assert res.exit_code == 0, res.output
    proj = Project.load(tmp_path / "xedaproject.yaml")
    assert set(proj.designs) == {"eg01_hello", "eg02_sort"}
    assert (eg3 / "eg03_flute.yaml").is_file()

    # Refuses overwrite without --force.
    again = runner.invoke(cli, ["import", str(tmp_path), "--project"])
    assert again.exit_code != 0

    # Single-file emit with --force.
    sf = runner.invoke(cli, ["import", str(tmp_path), "--project", "--single-file", "--force"])
    assert sf.exit_code == 0, sf.output
    proj_sf = Project.load(tmp_path / "xedaproject.yaml")
    assert set(proj_sf.designs) == {"eg01_hello", "eg02_sort"}


def test_import_sv_with_filelist_and_cocotb_and_register_in(tmp_path: Path) -> None:
    proj_root = tmp_path / "repo"
    proj_root.mkdir()
    proj_file = proj_root / "xedaproject.yaml"
    proj_file.write_text("designs:\n", encoding="utf-8")

    mod_dir = proj_root / "counter"
    (mod_dir / "rtl").mkdir(parents=True)
    (mod_dir / "tb").mkdir(parents=True)
    (mod_dir / "rtl" / "pkg.sv").write_text("package my_pkg; endpackage\n", encoding="utf-8")
    (mod_dir / "rtl" / "counter.sv").write_text(
        "module counter(input logic clk, output logic q);\n"
        "  always_ff @(posedge clk) q <= ~q;\n"
        "endmodule\n",
        encoding="utf-8",
    )
    (mod_dir / "tb" / "test_counter.py").write_text(
        "import cocotb\n@cocotb.test()\nasync def test_it(dut): pass\n",
        encoding="utf-8",
    )
    (mod_dir / "files.f").write_text("rtl/pkg.sv\nrtl/counter.sv\n", encoding="utf-8")

    runner = CliRunner()
    res = runner.invoke(
        cli,
        ["import", str(mod_dir), "--register-in", str(proj_file), "--json"],
    )
    assert res.exit_code == 0, res.output
    d = Design.load(mod_dir / "counter.yaml")
    assert d.rtl.top == "counter"
    assert [Path(s.file).name for s in d.rtl.sources] == ["pkg.sv", "counter.sv"]
    assert [Path(s.file).name for s in d.tb.sources] == ["test_counter.py"]

    p = Project.load(proj_file)
    assert "counter" in p.designs


def test_import_vhdl_topological_order_and_2008(tmp_path: Path) -> None:
    (tmp_path / "z_pkg.vhdl").write_text(
        "package z_pkg is\n  constant W : positive := 8;\nend package;\n", encoding="utf-8"
    )
    (tmp_path / "a_top.vhdl").write_text(
        "library ieee;\nuse ieee.std_logic_1164.all;\nuse work.z_pkg.all;\n"
        "entity a_top is port (clk : in std_logic); end entity;\n"
        "architecture rtl of a_top is begin process(all) begin end process; end architecture;\n",
        encoding="utf-8",
    )
    (tmp_path / "tb_a_top.vhdl").write_text(
        "use std.env.stop;\n"
        "entity tb_a_top is end entity;\n"
        "architecture sim of tb_a_top is begin\n"
        "  u : entity work.a_top port map (clk => '0');\n"
        "end architecture;\n",
        encoding="utf-8",
    )
    report = analyze_path(tmp_path, name="vhdl_demo")
    cand = report.candidates[0]
    assert cand.language == "vhdl"
    assert cand.rtl_sources == ("z_pkg.vhdl", "a_top.vhdl")
    assert cand.rtl_top == "a_top"
    assert cand.tb_sources == ("tb_a_top.vhdl",)
    assert cand.tb_top == "tb_a_top"
    assert cand.language_settings == {"vhdl": {"standard": "2008"}}

    emitted = emit_import(report)
    assert not emitted.validation_errors
    Design.load(tmp_path / "vhdl_demo.yaml")


def test_probe_make_requires_flag_and_warns(tmp_path: Path) -> None:
    (tmp_path / "top.sv").write_text("module top; endmodule\n", encoding="utf-8")
    (tmp_path / "Makefile").write_text("TOPMODULE = top\n", encoding="utf-8")
    runner = CliRunner()
    bad = runner.invoke(cli, ["import", str(tmp_path), "--make-target", "sim"])
    assert bad.exit_code == 2

    if shutil.which("make") is None:
        pytest.skip("make not installed")
    ok = runner.invoke(cli, ["import", str(tmp_path), "--probe-make", "--dry-run", "--json"])
    assert ok.exit_code == 0, ok.output
    assert "$(shell" in ok.stderr
    doc = json.loads(ok.stdout)
    assert doc["probe_used"] is True
    assert any("$(shell" in w for w in doc["warnings"])


def test_incdir_nested_filelist_y_lib_and_yaml_special_names(tmp_path: Path) -> None:
    lib = tmp_path / "lib"
    lib.mkdir()
    (lib / "leaf.sv").write_text("module leaf(input logic clk); endmodule\n", encoding="utf-8")
    (lib / "mid.sv").write_text(
        "module mid(input logic clk); leaf u_leaf(.clk(clk)); endmodule\n", encoding="utf-8"
    )
    sub = tmp_path / "sub"
    (sub / "inc").mkdir(parents=True)
    (sub / "top.sv").write_text(
        "module top #(parameter int P = 1) (input logic clk);\n"
        '  if (P < 0) $fatal(1, "bad P");\n'
        "  mid u_mid(.clk(clk));\n"
        "endmodule\n",
        encoding="utf-8",
    )
    (sub / "inner.f").write_text("+incdir+inc\ntop.sv\n", encoding="utf-8")
    (tmp_path / "files.f").write_text("-y lib\n-F sub/inner.f\n+define+true=1\n", encoding="utf-8")

    report = analyze_path(tmp_path, name="true")
    cand = report.candidates[0]
    assert not cand.incomplete, cand.unresolved
    assert cand.rtl_top == "top"
    assert cand.rtl_clock_port == "clk"
    assert set(cand.rtl_sources) == {"sub/top.sv", "lib/mid.sv", "lib/leaf.sv"}

    emitted = emit_import(report)
    assert not emitted.validation_errors
    loaded = Design.load(tmp_path / "true.yaml")
    assert loaded.name == "true"
    assert tuple(loaded.flows["verilator"]["include_dirs"]) == ("sub/inc",)


def test_makefile_recursive_point_of_use_and_missing_vhdl_unit(tmp_path: Path) -> None:
    mk_dir = tmp_path / "mk"
    mk_dir.mkdir()
    (mk_dir / "Makefile").write_text(
        "F = old.bsv\nS = $(F)\nF = new.bsv\nTOPFILE := $(S)\n",
        encoding="utf-8",
    )
    info = parse_makefile_static(mk_dir / "Makefile", env={})
    assert info.bsc_top_file == "new.bsv"

    vhdl_dir = tmp_path / "vhdl_missing"
    vhdl_dir.mkdir()
    (vhdl_dir / "top.vhdl").write_text(
        "use work.missing_pkg.all;\nentity top is end entity;\n",
        encoding="utf-8",
    )
    vrep = analyze_path(vhdl_dir)
    assert vrep.candidates[0].incomplete is True
    assert any(
        u.kind == "vhdl_unit" and u.name == "missing_pkg" for u in vrep.candidates[0].unresolved
    )


def test_root_makefile_with_src_and_independent_bsv_ifdefs(tmp_path: Path) -> None:
    proj = tmp_path / "single_proj"
    (proj / "src").mkdir(parents=True)
    (proj / "Makefile").write_text(
        "EMPTY :=\nA := $(EMPTY)\nifdef A\nBSCFLAGS = -D BAD\nelse\nBSCFLAGS = -D STAGE1\nendif\n",
        encoding="utf-8",
    )
    (proj / "src" / "Top.bsv").write_text(
        "package Top;\n"
        "#ifdef STAGE1\n"
        "typedef 1 T1;\n"
        "#endif\n"
        "#ifdef STAGE2\n"
        "typedef 2 T2;\n"
        "#endif\n"
        "(* synthesize *)\n"
        "module mkTop (Empty);\n"
        "endmodule\n"
        "endpackage\n",
        encoding="utf-8",
    )
    rep = analyze_path(proj)
    assert len(rep.candidates) == 1
    assert rep.candidates[0].targets == {}
    assert rep.candidates[0].rtl_defines == {"STAGE1": True}


def test_review_edge_cases_discovery_filelists_make_and_register(tmp_path: Path) -> None:
    # 1. Root Makefile + direct top.sv + models/leaf.sv stays unified under project_mode=True;
    # multiline SV inst + `-y` secondary module + external `-y ../ext_lib` transitive lookup.
    root_proj = tmp_path / "root_with_models"
    (root_proj / "models").mkdir(parents=True)
    ext_lib = tmp_path / "ext_lib"
    ext_lib.mkdir()
    (ext_lib / "ext_leaf.sv").write_text(
        "module ext_leaf(input logic clk); endmodule\n", encoding="utf-8"
    )
    (ext_lib / "ext_mid.sv").write_text(
        "module ext_mid(input logic clk); ext_leaf u_leaf(.clk(clk)); endmodule\n",
        encoding="utf-8",
    )
    (root_proj / "Makefile").write_text("TOPMODULE = top\n", encoding="utf-8")
    (root_proj / "models" / "zeta.sv").write_text(
        "module zeta(input logic clk); ext_mid u_mid(.clk(clk)); endmodule\n"
        "module alpha(input logic clk); endmodule\n",
        encoding="utf-8",
    )
    (root_proj / "top.sv").write_text(
        "module top(input logic clk);\n"
        "  alpha\n"
        "    u_a\n"
        "    (.clk(clk));\n"
        "  zeta\n"
        "    #(.W(1)) u_z\n"
        "    (.clk(clk));\n"
        "endmodule\n",
        encoding="utf-8",
    )
    # Diamond filelist with apostrophe in `#` comment before `/* ... */` block comment.
    (root_proj / "common.f").write_text(
        "# don't break block comments\n/* skipped_missing.sv */\n+define+D=1\n",
        encoding="utf-8",
    )
    (root_proj / "b.f").write_text("-f common.f\n+define+D=2\n-f common.f\n", encoding="utf-8")
    (root_proj / "files.f").write_text(
        "-y models\n-y ../ext_lib\n-f b.f\ntop.sv\n", encoding="utf-8"
    )

    rep1 = analyze_path(root_proj, project_mode=True)
    assert len(rep1.candidates) == 1
    c1 = rep1.candidates[0]
    assert not c1.incomplete, c1.unresolved
    assert c1.rtl_top == "top"
    assert c1.rtl_defines["D"] == "1"
    assert "../ext_lib/ext_mid.sv" in c1.rtl_sources
    assert "../ext_lib/ext_leaf.sv" in c1.rtl_sources

    # 2. Bluespec `#if WIDTH > 3` is not turned into boolean variant targets.
    bsv_dir = tmp_path / "bsv_num"
    bsv_dir.mkdir()
    (bsv_dir / "Top.bsv").write_text(
        "package Top;\n"
        "#if WIDTH > 3\n"
        "typedef 4 W;\n"
        "#elif HEIGHT > 1\n"
        "typedef 2 W;\n"
        "#endif\n"
        "(* synthesize *)\n"
        "module mkTop (Empty);\n"
        "endmodule\n"
        "endpackage\n",
        encoding="utf-8",
    )
    rep_bsv = analyze_path(bsv_dir)
    assert rep_bsv.candidates[0].targets == {}
    # `--probe-make` without Makefile emits no stderr warning.
    runner = CliRunner()
    no_mk = runner.invoke(cli, ["import", str(bsv_dir), "--probe-make", "--dry-run", "--json"])
    assert no_mk.exit_code == 0
    assert no_mk.stderr == ""

    # 3. Makefile recursive variable cycle is marked unresolved, and dead `ifeq` branch emits no `make_cond`.
    mk_cyc = tmp_path / "mk_cyc"
    mk_cyc.mkdir()
    (mk_cyc / "Makefile").write_text(
        "A = $(B)\nB = $(A)\nTOPFILE = $(A)\n"
        "FLAG := yes\nifeq ($(FLAG),yes)\nX := 1\nelse ifeq ($(shell uname),Linux)\nX := 2\nendif\n",
        encoding="utf-8",
    )
    minfo = parse_makefile_static(mk_cyc / "Makefile", env={})
    assert minfo.variables["A"].known is False
    assert not any(u.kind == "make_cond" for u in minfo.unresolved)

    # 4. `--register-in` rejects duplicate design names before writing files.
    existing_proj = tmp_path / "xedaproject.yaml"
    existing_proj.write_text(
        'designs:\n  - {name: "bsv_num", rtl: {sources: []}}\n', encoding="utf-8"
    )
    dup = runner.invoke(
        cli, ["import", str(bsv_dir), "--register-in", str(existing_proj), "--json"]
    )
    assert dup.exit_code == 1
    assert not (bsv_dir / "bsv_num.yaml").exists()


def test_round2_importer_fixes(tmp_path: Path) -> None:
    # 1. VHDL `"use work.fake.all"` inside a string literal does not create a missing dependency.
    vhdl_dir = tmp_path / "vhdl_str"
    vhdl_dir.mkdir()
    (vhdl_dir / "top.vhdl").write_text(
        "entity top is end entity;\n"
        "architecture rtl of top is begin\n"
        '  process begin report "use work.fake.all"; wait; end process;\n'
        "end architecture;\n",
        encoding="utf-8",
    )
    vrep = analyze_path(vhdl_dir)
    assert not vrep.candidates[0].incomplete, vrep.candidates[0].unresolved

    # 2. Bluespec commented `#ifdef` / `#elif` directives do not create targets or `cpp: true`.
    bsv_cmt = tmp_path / "bsv_cmt"
    bsv_cmt.mkdir()
    (bsv_cmt / "Top.bsv").write_text(
        "package Top;\n"
        "/*\n"
        "#ifdef FAKE_A\n"
        "#elif defined(FAKE_B)\n"
        "#endif\n"
        "*/\n"
        "// #ifdef FAKE_C\n"
        "(* synthesize *)\n"
        "module mkTop (Empty);\n"
        "endmodule\n"
        "endpackage\n",
        encoding="utf-8",
    )
    brep = analyze_path(bsv_cmt)
    assert brep.candidates[0].targets == {}
    assert "bsc" not in brep.candidates[0].flows

    # 3. Unused cyclic Make variable does not block import; diamond expansion is memoized/bounded.
    mk_unused = tmp_path / "mk_unused_cyc"
    mk_unused.mkdir()
    (mk_unused / "Top.bsv").write_text(
        "package Top;\n(* synthesize *)\nmodule mkTop (Empty); endmodule\nendpackage\n",
        encoding="utf-8",
    )
    (mk_unused / "Makefile").write_text(
        "SCRATCH_A = $(SCRATCH_B)\n"
        "SCRATCH_B = $(SCRATCH_A)\n"
        "D0 = x\n"
        "D1 = $(D0) $(D0)\n"
        "D2 = $(D1) $(D1)\n"
        "D3 = $(D2) $(D2)\n"
        "D4 = $(D3) $(D3)\n"
        "D5 = $(D4) $(D4)\n"
        "D6 = $(D5) $(D5)\n"
        "D7 = $(D6) $(D6)\n"
        "D8 = $(D7) $(D7)\n"
        "TOPFILE = Top.bsv\n"
        "TOPMODULE = mkTop\n",
        encoding="utf-8",
    )
    mrep = analyze_path(mk_unused)
    assert not mrep.candidates[0].incomplete, mrep.candidates[0].unresolved

    # 4. `--register-in` on flow-style `designs: [{file: ...}]` preserves valid YAML and loads.
    flow_root = tmp_path / "flow_proj"
    (flow_root / "other").mkdir(parents=True)
    (flow_root / "other" / "other.yaml").write_text(
        "name: other\nrtl:\n  sources:\n    - other.sv\n", encoding="utf-8"
    )
    (flow_root / "other" / "other.sv").write_text("module other; endmodule\n", encoding="utf-8")
    flow_proj_file = flow_root / "xedaproject.yaml"
    flow_proj_file.write_text('designs: [{file: "other/other.yaml"}]\n', encoding="utf-8")

    sv_mod = flow_root / "added"
    sv_mod.mkdir()
    (sv_mod / "added.sv").write_text("module added; endmodule\n", encoding="utf-8")
    runner = CliRunner()
    reg_res = runner.invoke(
        cli, ["import", str(sv_mod), "--register-in", str(flow_proj_file), "--json"]
    )
    assert reg_res.exit_code == 0, reg_res.output
    loaded_proj = Project.load(flow_proj_file)
    assert set(loaded_proj.designs) == {"other", "added"}

    # 5. Wrapper directory `examples/demo/Makefile` under direct-HDL root is discovered and pruned.
    wrap_root = tmp_path / "wrap_root"
    (wrap_root / "models").mkdir(parents=True)
    (wrap_root / "examples" / "demo").mkdir(parents=True)
    (wrap_root / "top.sv").write_text("module top; endmodule\n", encoding="utf-8")
    (wrap_root / "models" / "helper.sv").write_text("module helper; endmodule\n", encoding="utf-8")
    (wrap_root / "examples" / "demo" / "Makefile").write_text(
        "TOPMODULE = demo_top\n", encoding="utf-8"
    )
    (wrap_root / "examples" / "demo" / "demo_top.sv").write_text(
        "module demo_top; endmodule\n", encoding="utf-8"
    )
    wrap_rep = analyze_path(wrap_root, project_mode=True)
    by_dir = {c.root_dir: c for c in wrap_rep.candidates}
    assert wrap_root.resolve() in by_dir
    assert (wrap_root / "examples" / "demo").resolve() in by_dir
    assert "models/helper.sv" in by_dir[wrap_root.resolve()].rtl_sources
    assert "examples/demo/demo_top.sv" not in by_dir[wrap_root.resolve()].rtl_sources

    # 6. Cyclic filelist component `a.f <-> b.f` is not dropped when unrelated `c.f` exists,
    #    and bounded visit budget stops gracefully.
    fl_dir = tmp_path / "fl_cyc"
    fl_dir.mkdir()
    (fl_dir / "a.sv").write_text("module a; endmodule\n", encoding="utf-8")
    (fl_dir / "c.sv").write_text("module c; endmodule\n", encoding="utf-8")
    (fl_dir / "a.f").write_text("-f b.f\na.sv\n", encoding="utf-8")
    (fl_dir / "b.f").write_text("-f a.f\n", encoding="utf-8")
    (fl_dir / "c.f").write_text("c.sv\n", encoding="utf-8")
    fl_rep = analyze_path(fl_dir)
    assert set(fl_rep.candidates[0].rtl_sources) == {"a.sv", "c.sv"}
    budget_info = parse_filelist(fl_dir / "a.f", _budget=[1])
    assert any(u.kind == "filelist" and "budget" in u.reason for u in budget_info.unresolved)

    # 7. Control characters in emitted YAML strings round-trip cleanly via Design.load.
    ctrl_dir = tmp_path / "ctrl"
    ctrl_dir.mkdir()
    (ctrl_dir / "top.sv").write_text("module top; endmodule\n", encoding="utf-8")
    ctrl_rep = analyze_path(ctrl_dir, name="ctrl_demo")
    ctrl_cand = ctrl_rep.candidates[0]
    ctrl_rep = type(ctrl_rep)(
        **{
            **ctrl_rep.__dict__,
            "candidates": (
                type(ctrl_cand)(**{**ctrl_cand.__dict__, "description": "line1\r\x07\u2028end"}),
            ),
        }
    )
    ctrl_emit = emit_import(ctrl_rep)
    assert not ctrl_emit.validation_errors, ctrl_emit.validation_errors
    assert Design.load(ctrl_dir / "ctrl_demo.yaml").description == "line1\r\x07\u2028end"


def test_round2_toml_symlink_and_recipe_make_cond(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # 1. `--register-in` detects name collision in referenced `.toml` design and preserves
    #    lexical identity for symlinked design filenames.
    proj_root = tmp_path / "proj"
    proj_root.mkdir()
    (proj_root / "existing.toml").write_text(
        'name = "taken_name"\n[rtl]\nsources = ["a.sv"]\n', encoding="utf-8"
    )
    (proj_root / "a.sv").write_text("module a; endmodule\n", encoding="utf-8")
    proj_yaml = proj_root / "xedaproject.yaml"
    proj_yaml.write_text('designs:\n  - {file: "existing.toml"}\n', encoding="utf-8")

    new_dir = proj_root / "new_mod"
    new_dir.mkdir()
    (new_dir / "new_mod.sv").write_text("module new_mod; endmodule\n", encoding="utf-8")
    taken_rep = analyze_path(new_dir, name="taken_name")
    with pytest.raises(FileExistsError):
        emit_import(taken_rep, register_in=proj_yaml)
    assert not (new_dir / "taken_name.yaml").exists()

    # Symlinked design path `alias.yaml -> target_design.yaml` compares by lexical filename.
    (proj_root / "target_design.yaml").write_text(
        "name: other_name\nrtl:\n  sources:\n    - a.sv\n", encoding="utf-8"
    )
    alias_path = proj_root / "alias.yaml"
    alias_path.symlink_to(proj_root / "target_design.yaml")
    proj_sym = proj_root / "sym_proj.yaml"
    proj_sym.write_text('designs:\n  - {file: "alias.yaml"}\n', encoding="utf-8")
    sym_rep = analyze_path(new_dir, name="other_name")
    with pytest.raises(FileExistsError):
        emit_import(sym_rep, register_in=proj_sym)

    # 2. Recipe `make_cond` stays unresolved if dry-run has compound shell syntax (`&&`),
    #    and clears only when dry-run extracts recognized tool flags without compound syntax.
    from xeda._internal.importer import discovery as disc_mod

    mk_dir = tmp_path / "mk_cond_recipe"
    mk_dir.mkdir()
    (mk_dir / "top.sv").write_text("module top; endmodule\n", encoding="utf-8")
    (mk_dir / "Makefile").write_text(
        "ifeq ($(shell uname),Linux)\n" "sim:\n" "\tverilator -DFROM_PROBE top.sv\n" "endif\n",
        encoding="utf-8",
    )

    monkeypatch.setattr(
        disc_mod,
        "probe_makefile",
        lambda *_a, **_kw: MakeProbeResult(
            variables={},
            dry_run_lines=["cd sub && verilator -DFROM_PROBE top.sv"],
            warnings=[],
        ),
    )
    rep_compound = analyze_path(mk_dir, probe_make=True, make_targets=("sim",))
    assert any(u.kind == "make_cond" for u in rep_compound.candidates[0].unresolved)

    monkeypatch.setattr(
        disc_mod,
        "probe_makefile",
        lambda *_a, **_kw: MakeProbeResult(
            variables={},
            dry_run_lines=["verilator -DFROM_PROBE top.sv"],
            warnings=[],
        ),
    )
    rep_clean = analyze_path(mk_dir, probe_make=True, make_targets=("sim",))
    assert not any(u.kind == "make_cond" for u in rep_clean.candidates[0].unresolved)
    assert rep_clean.candidates[0].rtl_defines == {"FROM_PROBE": True}

    # Quoted semicolon in dry-run (`'-DMSG="a;b"'`) is not treated as compound shell syntax.
    monkeypatch.setattr(
        disc_mod,
        "probe_makefile",
        lambda *_a, **_kw: MakeProbeResult(
            variables={},
            dry_run_lines=["verilator '-DMSG=\"a;b\"' -DFROM_PROBE top.sv"],
            warnings=[],
        ),
    )
    rep_quoted = analyze_path(mk_dir, probe_make=True, make_targets=("sim",))
    assert not any(u.kind == "make_cond" for u in rep_quoted.candidates[0].unresolved)
    assert rep_quoted.candidates[0].rtl_defines == {"MSG": '"a;b"', "FROM_PROBE": True}

    # Unquoted pipe `|` keeps recipe `make_cond` unresolved.
    monkeypatch.setattr(
        disc_mod,
        "probe_makefile",
        lambda *_a, **_kw: MakeProbeResult(
            variables={},
            dry_run_lines=["verilator -DFOO top.sv | cat"],
            warnings=[],
        ),
    )
    rep_pipe = analyze_path(mk_dir, probe_make=True, make_targets=("sim",))
    assert any(u.kind == "make_cond" for u in rep_pipe.candidates[0].unresolved)


def test_round3_nested_params_vhdl_block_comments_and_register_preflight(tmp_path: Path) -> None:
    # 1. 3-level nested `#(...)` SV instantiation + `-y` lookup, and VHDL-2008 `/* ... */` comments.
    ext = tmp_path / "lib3"
    ext.mkdir()
    (ext / "deep_leaf.sv").write_text(
        "module deep_leaf #(parameter int W = 1) (input logic clk); endmodule\n", encoding="utf-8"
    )
    sv_dir = tmp_path / "sv_deep"
    sv_dir.mkdir()
    (sv_dir / "files.f").write_text("-y ../lib3\ntop.sv\n", encoding="utf-8")
    (sv_dir / "top.sv").write_text(
        "module top #(parameter int WIDTH = 8) (input logic clk);\n"
        "  deep_leaf #(.W($clog2((WIDTH + 1)))) u_leaf (.clk(clk));\n"
        "endmodule\n",
        encoding="utf-8",
    )
    rep_sv = analyze_path(sv_dir)
    assert not rep_sv.candidates[0].incomplete, rep_sv.candidates[0].unresolved
    assert "../lib3/deep_leaf.sv" in rep_sv.candidates[0].rtl_sources

    vhdl_dir = tmp_path / "vhdl2008_cmt"
    vhdl_dir.mkdir()
    (vhdl_dir / "top.vhdl").write_text(
        "/* use work.nonexistent_pkg.all; */\nentity top is end entity;\n", encoding="utf-8"
    )
    assert not analyze_path(vhdl_dir).candidates[0].incomplete

    # 2. Immediate `:=` assignment before later cyclic reassignment does not flag a blocking cycle.
    mk_imm = tmp_path / "mk_imm"
    mk_imm.mkdir()
    (mk_imm / "top.sv").write_text("module top; endmodule\n", encoding="utf-8")
    (mk_imm / "Makefile").write_text(
        "BASE = top.sv\nVERILOG_SOURCES := $(BASE)\nBASE = $(BASE)\n", encoding="utf-8"
    )
    assert not analyze_path(mk_imm).candidates[0].incomplete

    # 3. `--register-in` handles plain-scalar apostrophes in flow list and rejects missing entries preflight.
    apos_root = tmp_path / "apos"
    (apos_root / "owner's").mkdir(parents=True)
    (apos_root / "owner's" / "a.sv").write_text("module a; endmodule\n", encoding="utf-8")
    (apos_root / "owner's" / "a.yaml").write_text(
        "name: a\nrtl:\n  sources:\n    - a.sv\n", encoding="utf-8"
    )
    apos_proj = apos_root / "xedaproject.yaml"
    apos_proj.write_text("designs: [{file: owner's/a.yaml}]\n", encoding="utf-8")
    b_dir = apos_root / "b"
    b_dir.mkdir()
    (b_dir / "b.sv").write_text("module b; endmodule\n", encoding="utf-8")
    res_b = emit_import(analyze_path(b_dir, name="b"), register_in=apos_proj)
    assert not res_b.validation_errors
    assert set(Project.load(apos_proj).designs) == {"a", "b"}

    broken_proj = tmp_path / "broken_xedaproject.yaml"
    broken_proj.write_text("designs: [{file: missing_old.yaml}]\n", encoding="utf-8")
    c_dir = tmp_path / "c_mod"
    c_dir.mkdir()
    (c_dir / "c.sv").write_text("module c; endmodule\n", encoding="utf-8")
    with pytest.raises(OSError):
        emit_import(analyze_path(c_dir, name="c"), register_in=broken_proj)
    assert not (c_dir / "c.yaml").exists()


def test_round4_sv_string_parens_ylib_flow_hash_and_make_fixes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # 1. SV instantiation with string parens/semicolon and `-y` candidate module-name check.
    lib_bad = tmp_path / "lib_bad"
    lib_bad.mkdir()
    (lib_bad / "wrong.sv").write_text("module not_wrong; endmodule\n", encoding="utf-8")

    lib_good = tmp_path / "lib_good"
    lib_good.mkdir()
    (lib_good / "deep_leaf.sv").write_text(
        'module deep_leaf #(parameter int W = 1, parameter string TAG = "") '
        "(input logic clk); endmodule\n",
        encoding="utf-8",
    )
    (lib_good / "wrong.sv").write_text("module wrong; endmodule\n", encoding="utf-8")

    sv_dir = tmp_path / "sv_str_parens"
    sv_dir.mkdir()
    (sv_dir / "files.f").write_text("-y ../lib_bad\n-y ../lib_good\ntop.sv\n", encoding="utf-8")
    (sv_dir / "top.sv").write_text(
        "module top #(parameter int WIDTH = 8) (input logic clk);\n"
        '  deep_leaf #(.W($clog2((WIDTH + 1))), .TAG("(a;b)")) u_leaf (.clk(clk));\n'
        "  wrong u_wrong ();\n"
        "endmodule\n",
        encoding="utf-8",
    )
    rep_sv = analyze_path(sv_dir)
    assert not rep_sv.candidates[0].incomplete, rep_sv.candidates[0].unresolved
    assert "../lib_good/deep_leaf.sv" in rep_sv.candidates[0].rtl_sources
    assert "../lib_good/wrong.sv" in rep_sv.candidates[0].rtl_sources
    assert "../lib_bad/wrong.sv" not in rep_sv.candidates[0].rtl_sources

    (sv_dir / "files.f").write_text("-y ../lib_bad\ntop.sv\n", encoding="utf-8")
    rep_missing = analyze_path(sv_dir)
    assert rep_missing.candidates[0].incomplete
    assert any(
        u.kind == "libdir" and u.name == "wrong" for u in rep_missing.candidates[0].unresolved
    )
    assert "../lib_bad/wrong.sv" not in rep_missing.candidates[0].rtl_sources

    # 2. `--register-in` on flow-style `designs: [{file: old#rev.yaml}]` succeeds cleanly.
    hash_root = tmp_path / "flow_hash"
    hash_root.mkdir()
    (hash_root / "old#rev.sv").write_text("module old_rev; endmodule\n", encoding="utf-8")
    (hash_root / "old#rev.yaml").write_text(
        "name: old_rev\nrtl:\n  sources:\n    - old#rev.sv\n", encoding="utf-8"
    )
    hash_proj = hash_root / "xedaproject.yaml"
    hash_proj.write_text("designs: [{file: old#rev.yaml}]\n", encoding="utf-8")
    new_mod = hash_root / "new_mod"
    new_mod.mkdir()
    (new_mod / "new_mod.sv").write_text("module new_mod; endmodule\n", encoding="utf-8")
    res_hash = emit_import(analyze_path(new_mod, name="new_mod"), register_in=hash_proj)
    assert not res_hash.validation_errors
    assert set(Project.load(hash_proj).designs) == {"old_rev", "new_mod"}

    # 3. `ifeq` exceeding expansion budget emits `make_cond` without selecting the branch, and
    #    BSC flag reconciliation preserves non-BSC `rtl.defines` provenance.
    mk_budget = tmp_path / "mk_budget_cond"
    mk_budget.mkdir()
    lines = ["V0 = " + " ".join(["x"] * 64)]
    for i in range(1, 7):
        lines.append(f"V{i} = " + " ".join([f"$(V{i - 1})"] * 8))
    lines.extend(["ifeq ($(V6),)", "TOPFILE = bad.bsv", "endif"])
    mk_b = mk_budget / "Makefile"
    mk_b.write_text("\n".join(lines) + "\n", encoding="utf-8")
    minfo_b = parse_makefile_static(mk_b, env={})
    assert minfo_b.bsc_top_file is None
    assert any(
        u.kind == "make_cond" and u.name == "__expansion_budget__" for u in minfo_b.unresolved
    )

    from xeda._internal.importer import discovery as disc_mod

    bsc_dir = tmp_path / "bsc_prov_keep"
    bsc_dir.mkdir()
    (bsc_dir / "Top.bsv").write_text("package Top; endpackage\n", encoding="utf-8")
    (bsc_dir / "top.sv").write_text("module top; endmodule\n", encoding="utf-8")
    (bsc_dir / "Makefile").write_text(
        "TOPFILE = Top.bsv\n"
        "BSC_COMP_FLAGS = -DOLD_BSC\n"
        "sim:\n"
        "\tverilator -DVLT_KEEP top.sv\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(
        disc_mod,
        "probe_makefile",
        lambda *_a, **_kw: MakeProbeResult(
            variables={"BSC_COMP_FLAGS": "-DNEW_BSC"},
            dry_run_lines=[],
            warnings=[],
        ),
    )
    rep_bsc = analyze_path(bsc_dir, probe_make=True)
    assert any(
        p.field == "rtl.defines" and p.value == "VLT_KEEP" for p in rep_bsc.candidates[0].provenance
    )
    assert any(
        p.field == "rtl.defines" and p.value == "NEW_BSC" for p in rep_bsc.candidates[0].provenance
    )
    assert not any(
        p.field == "rtl.defines" and p.value == "OLD_BSC" for p in rep_bsc.candidates[0].provenance
    )
