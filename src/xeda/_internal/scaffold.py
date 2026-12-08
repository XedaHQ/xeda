"""Scaffolding for `xeda new` and `xeda init`.

Creates minimal, idiomatic, self-checking Xeda designs and multi-design projects for
SystemVerilog, Verilog, VHDL, Bluespec SystemVerilog (BSV), and Bluespec Classic (BH).

Imports only `click` at module import time so CLI startup stays fast.
"""

from __future__ import annotations

import difflib
import keyword
import re
import shlex
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal, Optional

import click

__all__ = ["LANG_CHOICES", "TB_CHOICES", "add_scaffold_commands", "plan_scaffold", "write_scaffold"]

Lang = Literal["sv", "verilog", "vhdl", "bsv", "bh"]
TbKind = Literal["auto", "hdl", "cocotb", "bsc", "none"]

LANG_CHOICES = ("sv", "verilog", "vhdl", "bsv", "bh")
TB_CHOICES = ("auto", "hdl", "cocotb", "bsc", "none")

_HDL_SUFFIXES = frozenset({".sv", ".v", ".vhd", ".vhdl", ".bsv", ".bs"})

_SV_RESERVED = frozenset(
    {
        "always",
        "always_comb",
        "always_ff",
        "always_latch",
        "and",
        "assign",
        "automatic",
        "begin",
        "bit",
        "buf",
        "byte",
        "case",
        "casex",
        "casez",
        "class",
        "clocking",
        "const",
        "default",
        "do",
        "edge",
        "else",
        "end",
        "endcase",
        "endfunction",
        "endgenerate",
        "endmodule",
        "endpackage",
        "endtask",
        "enum",
        "event",
        "export",
        "extern",
        "final",
        "for",
        "forever",
        "fork",
        "function",
        "generate",
        "genvar",
        "if",
        "iff",
        "import",
        "initial",
        "inout",
        "input",
        "int",
        "integer",
        "interface",
        "join",
        "localparam",
        "logic",
        "longint",
        "macromodule",
        "modport",
        "module",
        "nand",
        "negedge",
        "nor",
        "not",
        "or",
        "output",
        "package",
        "packed",
        "parameter",
        "posedge",
        "primitive",
        "priority",
        "program",
        "property",
        "reg",
        "repeat",
        "return",
        "sequence",
        "shortint",
        "signed",
        "static",
        "string",
        "struct",
        "supply0",
        "supply1",
        "task",
        "time",
        "tri",
        "typedef",
        "union",
        "unique",
        "unique0",
        "unsigned",
        "var",
        "virtual",
        "void",
        "wait",
        "while",
        "wire",
        "xnor",
        "xor",
    }
)
_VHDL_RESERVED = frozenset(
    {
        "abs",
        "access",
        "after",
        "alias",
        "all",
        "and",
        "architecture",
        "array",
        "assert",
        "assume",
        "attribute",
        "begin",
        "block",
        "body",
        "buffer",
        "bus",
        "case",
        "component",
        "configuration",
        "constant",
        "context",
        "cover",
        "default",
        "disconnect",
        "downto",
        "else",
        "elsif",
        "end",
        "entity",
        "exit",
        "fairness",
        "file",
        "for",
        "force",
        "function",
        "generate",
        "generic",
        "group",
        "guarded",
        "if",
        "impure",
        "in",
        "inertial",
        "inout",
        "is",
        "label",
        "library",
        "linkage",
        "literal",
        "loop",
        "map",
        "mod",
        "nand",
        "new",
        "next",
        "nor",
        "not",
        "null",
        "of",
        "on",
        "open",
        "or",
        "others",
        "out",
        "package",
        "parameter",
        "port",
        "postponed",
        "procedure",
        "process",
        "property",
        "protected",
        "pure",
        "range",
        "record",
        "register",
        "reject",
        "release",
        "rem",
        "report",
        "restrict",
        "return",
        "rol",
        "ror",
        "select",
        "sequence",
        "severity",
        "shared",
        "signal",
        "sla",
        "sll",
        "sra",
        "srl",
        "subtype",
        "then",
        "to",
        "transport",
        "type",
        "unaffected",
        "units",
        "until",
        "use",
        "variable",
        "vmode",
        "vprop",
        "vunit",
        "wait",
        "when",
        "while",
        "with",
        "xnor",
        "xor",
    }
)
_TEMPLATE_IDENTS = frozenset(
    {"rst", "en", "count", "done", "r_count", "width", "g_width", "dut", "rtl", "sim"}
)


def _reserved_for_lang(lang: str) -> frozenset[str]:
    if lang == "vhdl":
        return _VHDL_RESERVED
    if lang in ("sv", "verilog"):
        return _SV_RESERVED
    return frozenset()


def _sanitize_name(raw: str, lang: str = "sv") -> str:
    """Convert a directory or project name into a valid Xeda design name and HDL identifier."""
    cleaned = re.sub(r"_+", "_", re.sub(r"[^A-Za-z0-9_]+", "_", raw.strip())).strip("_")
    if not cleaned or not cleaned[0].isalpha():
        cleaned = f"design_{cleaned}" if cleaned else "design"
    lowered = cleaned.lower()
    if lowered in _reserved_for_lang(lang) or lowered in _TEMPLATE_IDENTS:
        lowered = f"design_{lowered}"
    return lowered


def _pascal_name(name: str) -> str:
    parts = [p for p in re.split(r"[^A-Za-z0-9]+", name) if p]
    return "".join(p[:1].upper() + p[1:] for p in parts) or "Design"


def _parse_clock_spec(spec: str | None, lang: str) -> tuple[str, str]:
    """Parse `PORT:FREQ_OR_PERIOD` (or `PORT`) into `(port, constraint_key_and_value)`."""
    default_port = "CLK" if lang in ("bsv", "bh") else "clk"
    if not spec:
        return default_port, "period: 10 ns"
    if ":" not in spec:
        return spec.strip() or default_port, "period: 10 ns"
    port, raw_val = spec.split(":", 1)
    port = port.strip() or default_port
    val = raw_val.strip()
    if any(val.endswith(u) for u in ("Hz", "kHz", "MHz", "GHz")):
        return port, f"freq: {val}"
    return port, f"period: {val}"


def _resolve_tb_kind(lang: str, tb: str) -> str:
    if tb != "auto":
        return tb
    if lang in ("bsv", "bh"):
        return "bsc"
    return "hdl"


def _starter_sv(name: str, clk: str, *, verilog: bool = False) -> tuple[str, str]:
    ext = "v" if verilog else "sv"
    if verilog:
        rtl = (
            f"`timescale 1ns/1ps\n"
            f"module {name} #(\n"
            f"    parameter WIDTH = 8\n"
            f") (\n"
            f"    input  wire             {clk},\n"
            f"    input  wire             rst,\n"
            f"    input  wire             en,\n"
            f"    output reg  [WIDTH-1:0] count\n"
            f");\n"
            f"    always @(posedge {clk}) begin\n"
            f"        if (rst)\n"
            f"            count <= {{WIDTH{{1'b0}}}};\n"
            f"        else if (en)\n"
            f"            count <= count + 1'b1;\n"
            f"    end\n"
            f"endmodule\n"
        )
    else:
        rtl = (
            f"`timescale 1ns/1ps\n"
            f"module {name} #(\n"
            f"    parameter int WIDTH = 8\n"
            f") (\n"
            f"    input  logic             {clk},\n"
            f"    input  logic             rst,\n"
            f"    input  logic             en,\n"
            f"    output logic [WIDTH-1:0] count\n"
            f");\n"
            f"    always_ff @(posedge {clk}) begin\n"
            f"        if (rst) count <= '0;\n"
            f"        else if (en) count <= count + 1'b1;\n"
            f"    end\n"
            f"endmodule\n"
        )
    return f"rtl/{name}.{ext}", rtl


def _starter_sv_tb(name: str, clk: str, *, verilog: bool = False) -> tuple[str, str]:
    ext = "v" if verilog else "sv"
    reg = "reg" if verilog else "logic"
    wire = "wire" if verilog else "logic"
    tb = (
        f"`timescale 1ns/1ps\n"
        f"module tb_{name};\n"
        f"    localparam WIDTH = 8;\n"
        f"    {reg} {clk} = 0;\n"
        f"    {reg} rst = 1;\n"
        f"    {reg} en = 0;\n"
        f"    {wire} [WIDTH-1:0] count;\n\n"
        f"    {name} #(.WIDTH(WIDTH)) dut (\n"
        f"        .{clk}({clk}), .rst(rst), .en(en), .count(count)\n"
        f"    );\n\n"
        f"    always #5 {clk} = ~{clk};\n\n"
        f"    initial begin\n"
        f"        repeat (2) @(negedge {clk});\n"
        f"        rst = 0;\n"
        f"        en = 1;\n"
        f"        repeat (4) @(posedge {clk});\n"
        f"        #1;\n"
        f"        if (count !== 8'd4) begin\n"
        f'            $display("FAIL: expected 4, got %0d", count);\n'
        f"            $fatal(1);\n"
        f"        end\n"
        f'        $display("PASS: count=%0d", count);\n'
        f"        $finish(0);\n"
        f"    end\n"
        f"endmodule\n"
    )
    return f"tb/tb_{name}.{ext}", tb


def _starter_vhdl(name: str, clk: str) -> tuple[str, str]:
    rtl = (
        f"library ieee;\n"
        f"use ieee.std_logic_1164.all;\n"
        f"use ieee.numeric_std.all;\n\n"
        f"entity {name} is\n"
        f"  generic (\n"
        f"    G_WIDTH : positive := 8\n"
        f"  );\n"
        f"  port (\n"
        f"    {clk}   : in  std_logic;\n"
        f"    rst   : in  std_logic;\n"
        f"    en    : in  std_logic;\n"
        f"    count : out unsigned(G_WIDTH - 1 downto 0)\n"
        f"  );\n"
        f"end entity {name};\n\n"
        f"architecture rtl of {name} is\n"
        f"  signal r_count : unsigned(G_WIDTH - 1 downto 0) := (others => '0');\n"
        f"begin\n"
        f"  process ({clk}) is\n"
        f"  begin\n"
        f"    if rising_edge({clk}) then\n"
        f"      if rst = '1' then\n"
        f"        r_count <= (others => '0');\n"
        f"      elsif en = '1' then\n"
        f"        r_count <= r_count + 1;\n"
        f"      end if;\n"
        f"    end if;\n"
        f"  end process;\n"
        f"  count <= r_count;\n"
        f"end architecture rtl;\n"
    )
    return f"rtl/{name}.vhdl", rtl


def _starter_vhdl_tb(name: str, clk: str) -> tuple[str, str]:
    tb = (
        f"library ieee;\n"
        f"use ieee.std_logic_1164.all;\n"
        f"use ieee.numeric_std.all;\n"
        f"use std.env.stop;\n\n"
        f"entity tb_{name} is\n"
        f"end entity tb_{name};\n\n"
        f"architecture sim of tb_{name} is\n"
        f"  signal {clk}   : std_logic := '0';\n"
        f"  signal rst   : std_logic := '1';\n"
        f"  signal en    : std_logic := '0';\n"
        f"  signal count : unsigned(7 downto 0);\n"
        f"  signal done  : boolean := false;\n"
        f"begin\n"
        f"  {clk} <= not {clk} after 5 ns when not done else '0';\n\n"
        f"  dut : entity work.{name}\n"
        f"    generic map (G_WIDTH => 8)\n"
        f"    port map ({clk} => {clk}, rst => rst, en => en, count => count);\n\n"
        f"  process is\n"
        f"  begin\n"
        f"    wait for 20 ns;\n"
        f"    rst <= '0';\n"
        f"    en  <= '1';\n"
        f"    wait for 40 ns;\n"
        f"    assert count = to_unsigned(4, 8)\n"
        f'      report "FAIL: expected 4, got " & integer\'image(to_integer(count))\n'
        f"      severity failure;\n"
        f'    report "PASS";\n'
        f"    done <= true;\n"
        f"    stop;\n"
        f"  end process;\n"
        f"end architecture sim;\n"
    )
    return f"tb/tb_{name}.vhdl", tb


def _starter_cocotb(name: str, clk: str) -> tuple[str, str]:
    clk_ref = (
        f"dut.{clk}" if (clk.isidentifier() and not keyword.iskeyword(clk)) else f"dut[{clk!r}]"
    )
    py = (
        f"import cocotb\n"
        f"from cocotb.clock import Clock\n"
        f"from cocotb.triggers import RisingEdge\n\n\n"
        f"@cocotb.test()\n"
        f"async def test_{name}_counts(dut):\n"
        f'    cocotb.start_soon(Clock({clk_ref}, 10, unit="ns").start())\n'
        f"    dut.rst.value = 1\n"
        f"    dut.en.value = 0\n"
        f"    await RisingEdge({clk_ref})\n"
        f"    dut.rst.value = 0\n"
        f"    dut.en.value = 1\n"
        f"    for _ in range(4):\n"
        f"        await RisingEdge({clk_ref})\n"
        f"    await RisingEdge({clk_ref})\n"
        f"    assert int(dut.count.value) >= 4\n"
    )
    return f"tb/test_{name}.py", py


def _starter_bsv(name: str) -> tuple[str, str, str, str]:
    pkg = _pascal_name(name)
    mod = f"mk{pkg}"
    tb_pkg = f"Tb{pkg}"
    tb_mod = f"mkTb{pkg}"
    rtl = (
        f"package {pkg};\n\n"
        f"interface {pkg}Ifc;\n"
        f"    method Action inc;\n"
        f"    method UInt#(8) value;\n"
        f"endinterface\n\n"
        f"(* synthesize *)\n"
        f"module {mod} ({pkg}Ifc);\n"
        f"    Reg#(UInt#(8)) count <- mkReg(0);\n\n"
        f"    method Action inc;\n"
        f"        count <= count + 1;\n"
        f"    endmethod\n\n"
        f"    method UInt#(8) value = count;\n"
        f"endmodule\n\n"
        f"endpackage\n"
    )
    tb = (
        f"package {tb_pkg};\n\n"
        f"import {pkg}::*;\n\n"
        f"(* synthesize *)\n"
        f"module {tb_mod} (Empty);\n"
        f"    {pkg}Ifc dut <- {mod};\n"
        f"    Reg#(UInt#(4)) step <- mkReg(0);\n\n"
        f"    rule run;\n"
        f"        if (step < 4) begin\n"
        f"            dut.inc;\n"
        f"            step <= step + 1;\n"
        f"        end else begin\n"
        f"            if (dut.value != 4) begin\n"
        f'                $display("FAIL: expected 4, got %0d", dut.value);\n'
        f"                $fatal(1);\n"
        f"            end\n"
        f'            $display("PASS: value=%0d", dut.value);\n'
        f"            $finish(0);\n"
        f"        end\n"
        f"    endrule\n"
        f"endmodule\n\n"
        f"endpackage\n"
    )
    return f"rtl/{pkg}.bsv", rtl, f"tb/{tb_pkg}.bsv", tb


def _starter_bh(name: str) -> tuple[str, str, str, str]:
    pkg = _pascal_name(name)
    mod = f"mk{pkg}"
    tb_pkg = f"Tb{pkg}"
    tb_mod = f"mkTb{pkg}"
    rtl = (
        f"package {pkg} where\n\n"
        f"interface {pkg}_IFC =\n"
        f"    inc   :: Action\n"
        f"    value :: UInt 8\n\n"
        f"{{-# verilog {mod} #-}}\n"
        f"{mod} :: Module {pkg}_IFC\n"
        f"{mod} =\n"
        f"    module\n"
        f"        count :: Reg (UInt 8) <- mkReg 0\n"
        f"        interface\n"
        f"            inc   = count := count + 1\n"
        f"            value = count\n"
    )
    tb = (
        f"package {tb_pkg} where\n\n"
        f"import {pkg}\n\n"
        f"{{-# verilog {tb_mod} #-}}\n"
        f"{tb_mod} :: Module Empty\n"
        f"{tb_mod} =\n"
        f"    module\n"
        f"        dut  :: {pkg}_IFC    <- {mod}\n"
        f"        step :: Reg (UInt 4) <- mkReg 0\n"
        f"        rules\n"
        f'            "rl_run": when True ==> do\n'
        f"                if (step < 4) then do\n"
        f"                    dut.inc\n"
        f"                    step := step + 1\n"
        f"                else do\n"
        f"                    if (dut.value /= 4) then do\n"
        f'                        $display "FAIL: expected 4, got %0d" dut.value\n'
        f"                        $fatal 1\n"
        f"                    else do\n"
        f'                        $display "PASS: value=%0d" dut.value\n'
        f"                        $finish 0\n"
    )
    return f"rtl/{pkg}.bs", rtl, f"tb/{tb_pkg}.bs", tb


def _validate_board_and_platform(board: str | None, platform: str | None) -> dict[str, Any] | None:
    board_data: dict[str, Any] | None = None
    if board is not None:
        from .board import bundled_boards

        boards = bundled_boards()
        if board not in boards:
            close = difflib.get_close_matches(board, sorted(boards), n=3)
            hint = f" (did you mean {', '.join(repr(c) for c in close)}?)" if close else ""
            raise click.ClickException(
                f"Unknown board {board!r}{hint}. Run `xeda list-boards` to see bundled boards."
            )
        board_data = boards[board]
    if platform is not None:
        from .platforms import bundled_platform_names

        platforms = sorted(bundled_platform_names())
        if platform not in platforms:
            close = difflib.get_close_matches(platform, platforms, n=3)
            hint = f" (did you mean {', '.join(repr(c) for c in close)}?)" if close else ""
            raise click.ClickException(
                f"Unknown platform {platform!r}{hint}. Run `xeda list-platforms` to see bundled platforms."
            )
    return board_data


@dataclass(frozen=True)
class ScaffoldPlan:
    """Planned files and next commands for `xeda new` or `xeda init`."""

    root: Path
    name: str
    lang: str
    tb: str
    project: bool
    files: dict[str, str]
    design_file: str
    next_commands: tuple[str, ...]

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_version": 1,
            "root": str(self.root),
            "name": self.name,
            "lang": self.lang,
            "tb": self.tb,
            "project": self.project,
            "design_file": self.design_file,
            "files": sorted(self.files),
            "next_commands": list(self.next_commands),
        }


def plan_scaffold(
    target_dir: Path,
    *,
    name: str | None = None,
    lang: str = "sv",
    tb: str = "auto",
    board: str | None = None,
    platform: str | None = None,
    clock: str | None = None,
    project: bool = False,
) -> ScaffoldPlan:
    """Build the in-memory file map for a new Xeda design or project."""
    board_data = _validate_board_and_platform(board, platform)
    root = target_dir.resolve()
    design_name = _sanitize_name(name or root.name, lang)
    tb_kind = _resolve_tb_kind(lang, tb)
    clk_port, clk_constraint = _parse_clock_spec(clock, lang)

    if lang in ("bsv", "bh") and tb_kind == "hdl":
        tb_kind = "bsc"
    if lang in ("bsv", "bh") and tb_kind == "cocotb":
        raise click.ClickException(
            "`--tb cocotb` is not supported for Bluespec starter templates (`bsv`/`bh`); "
            "use `--tb bsc` or `--tb none`."
        )
    if lang in ("bsv", "bh") and clk_port != "CLK":
        raise click.ClickException(
            f"Custom clock port {clk_port!r} is not supported for Bluespec starter templates "
            "(`bsc` generates `CLK`); use `--clock CLK:<period_or_freq>`."
        )
    if lang not in ("bsv", "bh"):
        if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_]*", clk_port):
            raise click.ClickException(f"Clock port {clk_port!r} is not a valid HDL identifier.")
        if lang == "vhdl" and ("__" in clk_port or clk_port.endswith("_")):
            raise click.ClickException(
                f"Clock port {clk_port!r} is not a valid VHDL basic identifier."
            )
        clk_lower = clk_port.lower()
        if clk_lower in _reserved_for_lang(lang):
            raise click.ClickException(
                f"Clock port {clk_port!r} is a reserved {lang.upper()} keyword."
            )
        if clk_lower in _TEMPLATE_IDENTS or clk_lower in {design_name, f"tb_{design_name}"}:
            raise click.ClickException(
                f"Clock port {clk_port!r} collides with a starter template identifier."
            )
    if lang not in ("bsv", "bh") and tb_kind == "bsc":
        raise click.ClickException("`--tb bsc` is only valid with `--lang bsv` or `--lang bh`.")

    files: dict[str, str] = {}
    prefix = f"{design_name}/" if project else ""

    if lang in ("sv", "verilog"):
        is_v = lang == "verilog"
        rtl_rel, rtl_src = _starter_sv(design_name, clk_port, verilog=is_v)
        rtl_top = design_name
        files[prefix + rtl_rel] = rtl_src
        tb_sources: list[str] = []
        tb_top: str | None = None
        if tb_kind == "hdl":
            tb_rel, tb_src = _starter_sv_tb(design_name, clk_port, verilog=is_v)
            files[prefix + tb_rel] = tb_src
            tb_sources = [tb_rel]
            tb_top = f"tb_{design_name}"
        elif tb_kind == "cocotb":
            tb_rel, tb_src = _starter_cocotb(design_name, clk_port)
            files[prefix + tb_rel] = tb_src
            tb_sources = [tb_rel]
        sim_flow = "verilator"
    elif lang == "vhdl":
        rtl_rel, rtl_src = _starter_vhdl(design_name, clk_port)
        rtl_top = design_name
        files[prefix + rtl_rel] = rtl_src
        tb_sources = []
        tb_top = None
        if tb_kind == "hdl":
            tb_rel, tb_src = _starter_vhdl_tb(design_name, clk_port)
            files[prefix + tb_rel] = tb_src
            tb_sources = [tb_rel]
            tb_top = f"tb_{design_name}"
        elif tb_kind == "cocotb":
            tb_rel, tb_src = _starter_cocotb(design_name, clk_port)
            files[prefix + tb_rel] = tb_src
            tb_sources = [tb_rel]
        sim_flow = "ghdl_sim"
    else:
        pkg = _pascal_name(design_name)
        rtl_top = f"mk{pkg}"
        if lang == "bsv":
            rtl_rel, rtl_src, tb_rel, tb_src = _starter_bsv(design_name)
        else:
            rtl_rel, rtl_src, tb_rel, tb_src = _starter_bh(design_name)
        files[prefix + rtl_rel] = rtl_src
        tb_sources = []
        tb_top = None
        if tb_kind == "bsc":
            files[prefix + tb_rel] = tb_src
            tb_sources = [tb_rel]
            tb_top = f"mkTb{pkg}"
        elif tb_kind == "cocotb":
            ctb_rel, ctb_src = _starter_cocotb(design_name, clk_port)
            files[prefix + ctb_rel] = ctb_src
            tb_sources = [ctb_rel]
        sim_flow = "bsc_sim" if tb_kind == "bsc" else "verilator"

    yaml_lines = [
        f'name: "{design_name}"',
        f'description: "Starter {lang.upper()} design created by xeda."',
    ]
    if lang == "vhdl":
        yaml_lines.append("language.vhdl.standard: 2008")
    yaml_lines += [
        "rtl:",
        f'  sources: ["{rtl_rel}"]',
        f'  top: "{rtl_top}"',
        f'  clock.port: "{clk_port}"',
    ]
    if tb_sources:
        yaml_lines += [
            "tb:",
            f'  sources: ["{tb_sources[0]}"]',
        ]
        if tb_top:
            yaml_lines.append(f'  top: "{tb_top}"')

    flow_lines: list[str] = []
    if lang in ("sv", "verilog") and tb_kind == "hdl":
        flow_lines += ["  verilator:", "    timing: true"]
    if platform:
        flow_lines += ["  yosys:", f"    platform: {platform}", f"    clock.{clk_constraint}"]
    if board:
        fpga_part = (
            board_data.get("fpga", {}).get("part")
            if isinstance(board_data, dict) and isinstance(board_data.get("fpga"), dict)
            else None
        )
        if fpga_part:
            flow_lines += [
                "  yosys_fpga:",
                f"    fpga.part: {fpga_part}",
                f"    clock.{clk_constraint}",
            ]
        flow_lines += [
            "  nextpnr:",
            f"    board: {board}",
        ]
    elif not platform:
        flow_lines += [
            "  yosys_fpga:",
            "    fpga.part: LFE5U-85F-6BG381C",
            f"    clock.{clk_constraint}",
        ]

    if flow_lines and not project:
        yaml_lines.append("flows:")
        yaml_lines.extend(flow_lines)

    design_yaml_rel = f"{prefix}{design_name}.yaml"
    files[design_yaml_rel] = "\n".join(yaml_lines) + "\n"

    if project:
        proj_lines = [
            "designs:",
            f'  - {{file: "{design_yaml_rel}"}}',
        ]
        if flow_lines:
            proj_lines.append("flows:")
            proj_lines.extend(flow_lines)
        files["xedaproject.yaml"] = "\n".join(proj_lines) + "\n"

    files[".gitignore"] = "xeda_run/\nxedaproject.local.yaml\n"

    synth_flow = "yosys" if (platform and not board) else "yosys_fpga"
    next_cmds: tuple[str, ...]
    if project:
        next_cmds = (
            "xeda list-designs",
            "xeda validate",
            "xeda lint --all-designs",
            (
                f"xeda run {sim_flow} --design-name {design_name}"
                if tb_sources
                else f"xeda run {synth_flow} --design-name {design_name}"
            ),
        )
    else:
        next_cmds = (
            f"xeda validate {design_yaml_rel}",
            f"xeda lint {design_yaml_rel}",
            (
                f"xeda run {sim_flow} {design_yaml_rel}"
                if tb_sources
                else f"xeda run {synth_flow} {design_yaml_rel}"
            ),
        )

    return ScaffoldPlan(
        root=root,
        name=design_name,
        lang=lang,
        tb=tb_kind,
        project=project,
        files=files,
        design_file=design_yaml_rel,
        next_commands=next_cmds,
    )


def write_scaffold(plan: ScaffoldPlan, *, force: bool = False) -> list[Path]:
    """Write every file in `plan` to disk, refusing to overwrite existing files without `force`."""
    collisions = [rel for rel in sorted(plan.files) if (plan.root / rel).exists()]
    if collisions and not force:
        joined = ", ".join(collisions)
        raise FileExistsError(
            f"Refusing to overwrite existing file(s): {joined}. Pass --force to overwrite."
        )
    from .utils import replacing_file

    written: list[Path] = []
    plan.root.mkdir(parents=True, exist_ok=True)
    for rel, content in sorted(plan.files.items()):
        dest = plan.root / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        with replacing_file(dest, "w", encoding="utf-8") as fh:
            fh.write(content)
        written.append(dest)
    return written


def _existing_hdl_files(directory: Path) -> list[Path]:
    if not directory.is_dir():
        return []
    found: list[Path] = []
    for p in directory.rglob("*"):
        if any(
            part.startswith(".") or part == "xeda_run" for part in p.relative_to(directory).parts
        ):
            continue
        if p.is_file() and p.suffix in _HDL_SUFFIXES:
            found.append(p)
            if len(found) >= 5:
                break
    return found


def _scaffold_options(func: Any) -> Any:
    for opt in reversed(
        [
            click.option("--name", default=None, help="Design name (defaults to directory name)."),
            click.option(
                "--lang",
                type=click.Choice(LANG_CHOICES),
                default="sv",
                show_default=True,
                help="HDL language for the starter design.",
            ),
            click.option(
                "--tb",
                type=click.Choice(TB_CHOICES),
                default="auto",
                show_default=True,
                help="Testbench style (`auto` selects `bsc` for Bluespec, `hdl` otherwise).",
            ),
            click.option("--board", default=None, help="Bundled FPGA board (`xeda list-boards`)."),
            click.option(
                "--platform", default=None, help="Bundled ASIC platform (`xeda list-platforms`)."
            ),
            click.option(
                "--clock",
                default=None,
                help="Clock port and period/frequency, e.g. `clk:100MHz` or `CLK:10ns`.",
            ),
            click.option(
                "--project",
                is_flag=True,
                default=False,
                help="Create a multi-design `xedaproject.yaml` referencing the starter design.",
            ),
            click.option(
                "--with-skill",
                is_flag=True,
                default=False,
                help="Also install the Xeda coding-agent skill into `.claude/skills/xeda`.",
            ),
            click.option(
                "--dry-run",
                is_flag=True,
                default=False,
                help="Show the files that would be created without writing anything.",
            ),
            click.option(
                "--force",
                is_flag=True,
                default=False,
                help="Overwrite existing files.",
            ),
            click.option(
                "--json",
                "json_flag",
                is_flag=True,
                default=False,
                help="Write a machine-readable JSON summary to stdout.",
            ),
        ]
    ):
        func = opt(func)
    return func


def _execute_scaffold(
    *,
    target_dir: Path,
    explicit_dir: bool = True,
    mode: Literal["new", "init"],
    name: Optional[str],
    lang: str,
    tb: str,
    board: Optional[str],
    platform: Optional[str],
    clock: Optional[str],
    project: bool,
    with_skill: bool,
    dry_run: bool,
    force: bool,
    json_flag: bool,
) -> None:
    from .cli_utils import emit_structured, failure_document, machine_readable_mode

    if json_flag:
        machine_readable_mode()

    if mode == "new" and target_dir.exists() and any(target_dir.iterdir()) and not force:
        msg = (
            f"Directory {target_dir} already exists and is not empty. "
            "Use `xeda init`, `xeda import`, or pass --force."
        )
        if json_flag:
            emit_structured(failure_document("path_exists", msg), "json")
        else:
            click.echo(f"Error: {msg}", err=True)
        sys.exit(1)

    if mode == "init" and not force:
        existing_hdl = _existing_hdl_files(target_dir)
        if existing_hdl:
            msg = (
                f"Found existing HDL files in {target_dir} (for example, {existing_hdl[0].name}). "
                "Use `xeda import` to import existing HDL sources, or pass --force to write starter files."
            )
            if json_flag:
                emit_structured(failure_document("existing_sources", msg), "json")
            else:
                click.echo(f"Error: {msg}", err=True)
            sys.exit(1)

    try:
        plan = plan_scaffold(
            target_dir,
            name=name,
            lang=lang,
            tb=tb,
            board=board,
            platform=platform,
            clock=clock,
            project=project,
        )
    except click.ClickException as exc:
        if json_flag:
            emit_structured(failure_document("invalid_option", exc.format_message()), "json")
        else:
            click.echo(f"Error: {exc.format_message()}", err=True)
        sys.exit(2)

    skill_files: list[str] = []
    if with_skill:
        from .agent_skill import SKILL_NAME, default_skill_dir, install_skill, skill_source_dir

        skill_target = default_skill_dir(plan.root) / SKILL_NAME
        planned_skill_rels: list[str] = [str((skill_target / "SKILL.md").relative_to(plan.root))]
        with skill_source_dir() as src_dir:
            for ref in sorted((src_dir / "references").glob("*.md")):
                planned_skill_rels.append(
                    str((skill_target / "references" / ref.name).relative_to(plan.root))
                )
        flows_ref = str((skill_target / "references" / "flows.md").relative_to(plan.root))
        if flows_ref not in planned_skill_rels:
            planned_skill_rels.append(flows_ref)
        planned_skill_rels.sort()

        if not force and not dry_run and skill_target.exists():
            msg = (
                f"Refusing to overwrite existing skill directory {skill_target}. "
                "Pass --force to overwrite."
            )
            if json_flag:
                emit_structured(failure_document("path_exists", msg), "json")
            else:
                click.echo(f"Error: {msg}", err=True)
            sys.exit(1)
        if dry_run:
            skill_files = planned_skill_rels

    if not dry_run:
        try:
            write_scaffold(plan, force=force)
        except FileExistsError as exc:
            if json_flag:
                emit_structured(failure_document("path_exists", str(exc)), "json")
            else:
                click.echo(f"Error: {exc}", err=True)
            sys.exit(1)
        if with_skill:
            from .agent_skill import default_skill_dir, install_skill

            try:
                installed = install_skill(default_skill_dir(plan.root), force=force)
            except OSError as exc:
                if json_flag:
                    emit_structured(failure_document("io_error", str(exc)), "json")
                else:
                    click.echo(f"Error: {exc}", err=True)
                sys.exit(1)
            skill_files = [str(p.relative_to(plan.root)) for p in installed]

    doc = {**plan.to_dict(), "dry_run": dry_run, "skill_files": skill_files}
    if json_flag:
        emit_structured(doc, "json")
        return

    verb = "Would create" if dry_run else "Created"
    click.echo(f"{verb} Xeda {'project' if project else 'design'} '{plan.name}' in {plan.root}:")
    for rel in sorted(plan.files):
        click.echo(f"  {rel}")
    for rel in skill_files:
        click.echo(f"  {rel}")
    click.echo("Next steps:")
    if mode == "new" or (explicit_dir and str(target_dir) not in (".", "")):
        click.echo(f"  cd {shlex.quote(str(target_dir))}")
    for cmd in plan.next_commands:
        click.echo(f"  {cmd}")


def add_scaffold_commands(
    cli: click.Group, command_cls: type[click.Command], context_settings: dict[str, Any]
) -> None:
    """Register `xeda new` and `xeda init` on `cli`."""

    @cli.command(
        "new",
        cls=command_cls,
        context_settings=context_settings,
        short_help="Create a new Xeda design or project directory from scratch.",
    )
    @click.argument("directory", type=click.Path(file_okay=False, path_type=Path))
    @_scaffold_options
    def new_cmd(
        directory: Path,
        name: Optional[str],
        lang: str,
        tb: str,
        board: Optional[str],
        platform: Optional[str],
        clock: Optional[str],
        project: bool,
        with_skill: bool,
        dry_run: bool,
        force: bool,
        json_flag: bool,
    ) -> None:
        """Create a new directory containing a starter HDL design, testbench, and Xeda YAML."""
        _execute_scaffold(
            target_dir=directory,
            mode="new",
            name=name,
            lang=lang,
            tb=tb,
            board=board,
            platform=platform,
            clock=clock,
            project=project,
            with_skill=with_skill,
            dry_run=dry_run,
            force=force,
            json_flag=json_flag,
        )

    @cli.command(
        "init",
        cls=command_cls,
        context_settings=context_settings,
        short_help="Initialize a Xeda design or project in an existing directory.",
    )
    @click.argument(
        "directory",
        type=click.Path(file_okay=False, path_type=Path),
        required=False,
        default=None,
    )
    @_scaffold_options
    def init_cmd(
        directory: Optional[Path],
        name: Optional[str],
        lang: str,
        tb: str,
        board: Optional[str],
        platform: Optional[str],
        clock: Optional[str],
        project: bool,
        with_skill: bool,
        dry_run: bool,
        force: bool,
        json_flag: bool,
    ) -> None:
        """Initialize Xeda files in DIRECTORY (default: current directory).

        If HDL files already exist in the directory, suggests `xeda import` instead of writing
        starter sources.
        """
        target = directory if directory is not None else Path.cwd()
        _execute_scaffold(
            target_dir=target,
            explicit_dir=directory is not None,
            mode="init",
            name=name,
            lang=lang,
            tb=tb,
            board=board,
            platform=platform,
            clock=clock,
            project=project,
            with_skill=with_skill,
            dry_run=dry_run,
            force=force,
            json_flag=json_flag,
        )
