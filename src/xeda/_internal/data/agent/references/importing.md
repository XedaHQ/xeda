# Importing and Scaffolding Xeda Projects

Use these commands to create new designs, import existing HDL repositories, validate configuration
files, and run fast linting.

## Quick reference

| Task | Command |
| --- | --- |
| Create a new design from scratch | `xeda new <dir> --lang {sv,verilog,vhdl,bsv,bh} [--project] [--board BOARD] [--platform PLATFORM] [--with-skill]` |
| Initialize Xeda in an empty directory | `xeda init [DIR] --lang {sv,verilog,vhdl,bsv,bh}` |
| Preview an import without writing files | `xeda import [DIR] [--project] --dry-run --json` |
| Import a multi-design repo (hybrid layout) | `xeda import <dir> --project` |
| Import into one inline `xedaproject.yaml` | `xeda import <dir> --project --single-file` |
| Import one subfolder and register it | `xeda import <subdir> --register-in xedaproject.yaml` (skips registration if the draft is incomplete) |
| List all designs in a project | `xeda list-designs [--json]` |
| Validate a design or project (no EDA tool) | `xeda validate [DESIGN] [--xedaproject FILE] [--all-targets] [--json]` |
| Fast IDE-friendly HDL lint | `xeda lint [DESIGN] [--all-designs] [--tb] [--werror] [--json]` |

## Three-tier import workflow

### Tier 1 — Safe static analysis (default)

`xeda import` never executes Makefiles or arbitrary scripts by default. It combines:

1. A bounded static GNU Make parser (`include`, `=`, `:=`, `?=`, `+=`, `ifdef`/`ifeq`/`else ifeq`,
   and common `bsc`, `verilator`, `iverilog`, `ghdl`, `nvc`, and cocotb variables).
2. A `.f` / `.flist` / `.vc` filelist parser (`-f`, `-F`, `+incdir+`, `+define+`, `-y`, `-v`).
3. Language-specific HDL analyzers for Bluespec (BSV and BH), SystemVerilog/Verilog, and VHDL.

### Tier 2 — Opt-in Makefile probing (`--probe-make`)

When a Makefile computes variables dynamically, pass `--probe-make` (optionally with
`--make-target <target>`). Xeda runs a GNU Make variable query (and `make -n -B` for any
requested targets) in the Makefile directory and warns that GNU Make can execute `$(shell ...)`
expressions during both invocations.

### Tier 3 — Agent-assisted playbook

When `xeda import --dry-run --json` reports `unresolved` items or `incomplete: true`:

1. Preview with `xeda import <dir> --project --dry-run --json` and inspect each candidate's
   `provenance`, `excluded_files`, and `unresolved` entries, then write the files with
   `xeda import <dir> --project` (or `xeda import <dir>` for a single design).
2. Check whether an external environment variable (for example, `FLUTE` or `PDK_ROOT`) is missing.
   Ask the user before setting paths outside the repository.
3. For mutually exclusive preprocessor variants (for example, `#ifdef OPTION1` .. `OPTION4`), put
   each macro in a separate `targets.<name>.rtl.defines` overlay and leave the base `rtl.defines`
   without that macro, because target overlays merge `defines` key-by-key.
4. For Bluespec designs where a synthesizable wrapper and `mkTop` live in the same `.bs` or `.bsv`
   file, place the full dependency closure in `rtl.sources` with that shared top file last, set
   `rtl.top` to the synthesizable wrapper, and set `tb.top` to `mkTop` with empty `tb.sources`.
5. Hybrid imports comment out incomplete drafts in `xedaproject.yaml`, and `--register-in` skips
   incomplete drafts until repaired. After fixing an incomplete draft, uncomment or add its
   `- {file: ...}` entry in `xedaproject.yaml` (or validate and lint the standalone draft file
   directly).
6. For a multi-design project, run `xeda validate --all-targets --json` and
   `xeda lint --all-designs --json` from `<dir>` (or pass `--xedaproject <dir>/xedaproject.yaml`).
   For a standalone design file, run `xeda validate <design.yaml> --all-targets --json` and
   `xeda lint <design.yaml> --json`. Then run a quick simulation (for example,
   `xeda run bsc_sim --design-name <name> [--target <t>]`, `xeda run bsc_sim <design.yaml>`,
   `xeda run verilator <design.yaml>`, or `xeda run ghdl_sim <design.yaml>`) to confirm the
   imported configuration.
