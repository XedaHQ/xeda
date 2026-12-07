# Importing and Scaffolding Xeda Projects

Use these commands to create new designs, import existing HDL repositories, validate configuration
files, and run fast linting.

## Quick reference

| Task | Command |
| --- | --- |
| Create a new design from scratch | `xeda new <dir> --lang {sv,verilog,vhdl,bsv,bh} [--project] [--board BOARD] [--platform PLATFORM] [--with-skill]` |
| Initialize Xeda in an empty directory | `xeda init [dir] --lang {sv,verilog,vhdl,bsv,bh}` |
| Preview an import without writing files | `xeda import [dir] [--project] --dry-run --json` |
| Import a multi-design repo (hybrid layout) | `xeda import <dir> --project` |
| Import into one inline `xedaproject.yaml` | `xeda import <dir> --project --single-file` |
| Import one subfolder and register it | `xeda import <subdir> --register-in xedaproject.yaml` |
| List all designs in a project | `xeda list-designs [--json]` |
| Validate a design or project (no EDA tool) | `xeda validate [file] [--all-targets] [--json]` |
| Fast IDE-friendly HDL lint | `xeda lint [file] [--all-designs] [--tb] [--werror] [--json]` |

## Three-tier import workflow

### Tier 1 — Safe static analysis (default)

`xeda import` never executes Makefiles or arbitrary scripts by default. It combines:

1. A bounded static GNU Make parser (`include`, `=`, `:=`, `?=`, `+=`, `ifdef`/`ifeq`/`else ifeq`,
   and common `bsc`, `verilator`, `iverilog`, `ghdl`, `nvc`, and cocotb variables).
2. A `.f` / `.flist` / `.vc` filelist parser (`-f`, `-F`, `+incdir+`, `+define+`, `-y`, `-v`).
3. Language-specific HDL analyzers for Bluespec (BSV and BH), SystemVerilog/Verilog, and VHDL.

### Tier 2 — Opt-in Makefile probing (`--probe-make`)

When a Makefile computes variables dynamically, pass `--probe-make` (optionally with
`--make-target <target>`). Xeda runs `make -n` in the Makefile directory and warns that GNU Make can
still execute `$(shell ...)` expressions during a dry run.

### Tier 3 — Agent-assisted playbook

When `xeda import --dry-run --json` reports `unresolved` items or `incomplete: true`:

1. Run `xeda import <dir> --project --dry-run --json` and read each candidate's `provenance`,
   `excluded_files`, and `unresolved` entries.
2. Check whether an external environment variable (for example, `FLUTE` or `PDK_ROOT`) is missing.
   Ask the user before setting paths outside the repository.
3. For mutually exclusive preprocessor variants (for example, `#ifdef OPTION1` .. `OPTION4`), put
   each macro in a separate `targets.<name>.rtl.defines` overlay and leave the base `rtl.defines`
   without that macro, because target overlays merge `defines` key-by-key.
4. For Bluespec designs where a synthesizable wrapper and `mkTop` live in the same `.bs` or `.bsv`
   file, place the full dependency closure in `rtl.sources`, set `rtl.top` to the synthesizable
   wrapper, and set `tb.top` to `mkTop` with empty `tb.sources`.
5. Run `xeda validate --all-targets --json`, then `xeda lint --all-designs --json`, then a quick
   simulation (`xeda run bsc_sim`, `xeda run verilator`, or `xeda run ghdl_sim`) to confirm the
   imported configuration.
