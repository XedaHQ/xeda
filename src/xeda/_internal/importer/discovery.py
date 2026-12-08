"""Directory discovery and multi-language coordination for `xeda import`."""

from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Mapping, Sequence

from .analyzers import (
    _sanitize_design_name,
    analyze_bluespec,
    analyze_verilog,
    analyze_vhdl,
)
from .filelists import FilelistInfo, parse_filelist
from .makefile_probe import probe_makefile
from .makefile_static import StaticMakeInfo, parse_makefile_static
from .model import ImportCandidate, ImportReport

_SKIP_DIR_NAMES = frozenset(
    {
        ".git",
        ".hg",
        ".svn",
        ".venv",
        "venv",
        "__pycache__",
        "node_modules",
        "xeda_run",
        "obj_dir",
        "sim_build",
        "verilog_RTL",
        "verilog_rtl",
        "build",
        "build_bsim",
        "build_v",
        "build_dir",
        "dist",
        "work",
    }
)
_HDL_EXTS = frozenset({".sv", ".v", ".vhd", ".vhdl", ".bsv", ".bs"})
_FILELIST_EXTS = frozenset({".f", ".flist", ".vc"})
_MAKEFILE_NAMES = ("Makefile", "GNUmakefile", "makefile")
_COCOTB_IMPORT_RE = re.compile(r"^\s*(?:import\s+cocotb\b|from\s+cocotb\b)", re.MULTILINE)


def _should_skip_dir(name: str) -> bool:
    if name.startswith("."):
        return True
    if name in _SKIP_DIR_NAMES:
        return True
    if name.startswith("build_") or name.startswith("sim_"):
        return True
    return False


def _find_makefile(directory: Path) -> Path | None:
    for name in _MAKEFILE_NAMES:
        cand = directory / name
        if cand.is_file():
            return cand
    return None


def _collect_local_files(directory: Path) -> tuple[list[Path], list[Path], list[Path]]:
    """Collect HDL files, filelists, and cocotb Python files inside `directory`."""
    hdl: list[Path] = []
    filelists: list[Path] = []
    cocotb_py: list[Path] = []

    for cur_root, dirnames, filenames in os.walk(directory):
        dirnames[:] = sorted(d for d in dirnames if not _should_skip_dir(d))
        cur = Path(cur_root)
        for fname in sorted(filenames):
            p = cur / fname
            suf = p.suffix.lower()
            if suf in _HDL_EXTS:
                hdl.append(p)
            elif suf in _FILELIST_EXTS:
                filelists.append(p)
            elif suf == ".py" and (
                fname.startswith("test_") or fname.endswith("_tb.py") or "cocotb" in fname.lower()
            ):
                try:
                    head = p.read_text(encoding="utf-8", errors="replace")[:2048]
                except OSError:
                    continue
                if _COCOTB_IMPORT_RE.search(head):
                    cocotb_py.append(p)
    return hdl, filelists, cocotb_py


def _discover_design_dirs(
    root: Path, *, project_mode: bool
) -> tuple[list[Path], list[tuple[str, str]]]:
    """Find design directories under `root`."""
    if not project_mode:
        return [root], []

    candidates: list[Path] = []
    skipped: list[tuple[str, str]] = []

    def _walk(cur: Path, depth: int) -> None:
        if depth > 4:
            return
        sub_dirs = sorted(d for d in cur.iterdir() if d.is_dir() and not _should_skip_dir(d.name))
        # If `cur` has its own Makefile or `src/`/`rtl/`/`tb/` HDL layout, treat it as a design
        # unit (including `root` itself when a single-design repo is imported with `--project`).
        has_make = _find_makefile(cur) is not None
        direct_hdl = any(f.is_file() and f.suffix.lower() in _HDL_EXTS for f in cur.iterdir())
        src_hdl = any(
            (cur / sub).is_dir()
            and any(f.is_file() and f.suffix.lower() in _HDL_EXTS for f in (cur / sub).iterdir())
            for sub in ("src", "rtl", "tb")
        )
        if cur != root:
            if has_make or src_hdl:
                candidates.append(cur)
                return
            if direct_hdl and not sub_dirs:
                # Skip shared helper libraries without a Makefile or top module (like `Resources/`).
                if cur.name.lower() in ("resources", "common", "lib", "libs", "shared", "include"):
                    skipped.append(
                        (
                            Path(os.path.relpath(cur, root)).as_posix(),
                            "shared library directory without a top-level design",
                        )
                    )
                    return
                candidates.append(cur)
                return
        elif has_make or src_hdl:
            # Only treat `root` as a single design when no child subdirs have their own design
            # layout (Makefile, `src/`/`rtl/`/`tb/` HDL, or direct HDL files).
            def _child_has_design(child: Path) -> bool:
                if _find_makefile(child) is not None:
                    return True
                if any(
                    (child / sub).is_dir()
                    and any(
                        f.is_file() and f.suffix.lower() in _HDL_EXTS
                        for f in (child / sub).iterdir()
                    )
                    for sub in ("src", "rtl", "tb")
                ):
                    return True
                if child.name.lower() not in (
                    "src",
                    "rtl",
                    "tb",
                    "test",
                    "tests",
                    "sim",
                    "hdl",
                    "inc",
                    "resources",
                    "common",
                    "lib",
                    "libs",
                    "shared",
                    "include",
                ) and any(f.is_file() and f.suffix.lower() in _HDL_EXTS for f in child.iterdir()):
                    return True
                return False

            if not any(_child_has_design(d) for d in sub_dirs):
                candidates.append(cur)
                return
        for d in sub_dirs:
            _walk(d, depth + 1)

    _walk(root, 0)
    if not candidates:
        candidates = [root]
    return candidates, skipped


def _merge_filelists(
    paths: Sequence[Path], base_dir: Path, *, env: Mapping[str, str] | None = None
) -> FilelistInfo | None:
    if not paths:
        return None
    # Pre-scan to find filelists included via `-f` / `-F` by sibling filelists so nested `-F`
    # files are not reparsed against `base_dir`.
    nested: set[Path] = set()
    for p in paths:
        probe_sub = parse_filelist(p, base_dir=base_dir, env=env)
        nested.update(probe_sub.included_filelists)
    top_paths = [p for p in paths if p.resolve() not in nested] or list(paths)

    merged = FilelistInfo()
    for p in top_paths:
        sub = parse_filelist(p, base_dir=base_dir, env=env)
        for f in sub.files:
            if f not in merged.files:
                merged.files.append(f)
        for d in sub.incdirs:
            if d not in merged.incdirs:
                merged.incdirs.append(d)
        for d in sub.libdirs:
            if d not in merged.libdirs:
                merged.libdirs.append(d)
        merged.defines.update(sub.defines)
        merged.provenance.extend(sub.provenance)
        merged.unresolved.extend(sub.unresolved)
    return merged


def _analyze_single_dir(
    design_dir: Path,
    *,
    project_root: Path,
    explicit_name: str | None = None,
    probe_make: bool = False,
    make_targets: Sequence[str] = (),
    env: Mapping[str, str] | None = None,
) -> tuple[ImportCandidate | None, list[str]]:
    warnings: list[str] = []
    hdl, filelists, cocotb_py = _collect_local_files(design_dir)
    makefile = _find_makefile(design_dir)
    make_info: StaticMakeInfo | None = None
    if makefile is not None:
        make_info = parse_makefile_static(makefile, env=env)
        if probe_make:
            import shlex

            from .makefile_static import _extract_bsc_flags, _record_define

            probed = probe_makefile(makefile, targets=make_targets)
            warnings.extend(probed.warnings)
            pvars = probed.variables
            for tf_key in ("TOPFILE", "BSVFILE"):
                if pvars.get(tf_key) and (
                    not make_info.bsc_top_file
                    or "$(" in make_info.bsc_top_file
                    or "${" in make_info.bsc_top_file
                ):
                    make_info.bsc_top_file = pvars[tf_key]
            for tm_key in ("TOPMODULE", "TOP_MODULE"):
                if pvars.get(tm_key) and (
                    not make_info.bsc_top_module
                    or "$(" in make_info.bsc_top_module
                    or "${" in make_info.bsc_top_module
                ):
                    make_info.bsc_top_module = pvars[tm_key]
            for bp_key in ("BSC_PATH", "BSV_PATH"):
                if pvars.get(bp_key):
                    make_info.bsc_search_paths = [
                        p for p in make_info.bsc_search_paths if "$(" not in p and "${" not in p
                    ]
                    for entry in pvars[bp_key].split(":"):
                        if entry and entry not in make_info.bsc_search_paths:
                            make_info.bsc_search_paths.append(entry)
            for src_key in ("VERILOG_SOURCES", "VHDL_SOURCES"):
                if pvars.get(src_key):
                    for tok in pvars[src_key].split():
                        if tok and tok not in make_info.hdl_sources:
                            make_info.hdl_sources.append(tok)
            if pvars.get("MODULE") and (
                not make_info.cocotb_module or "$(" in make_info.cocotb_module
            ):
                make_info.cocotb_module = pvars["MODULE"]
            if pvars.get("TOPLEVEL") and (
                not make_info.cocotb_toplevel or "$(" in make_info.cocotb_toplevel
            ):
                make_info.cocotb_toplevel = pvars["TOPLEVEL"]
            for line in probed.dry_run_lines:
                try:
                    toks = shlex.split(line)
                except ValueError:
                    toks = line.split()
                if not toks:
                    continue
                cmd = Path(toks[0].lstrip("@-")).name
                if cmd == "bsc":
                    _extract_bsc_flags(toks[1:], make_info, makefile, 0)
                elif cmd in ("verilator", "iverilog"):
                    idx_t = 1
                    while idx_t < len(toks):
                        tok = toks[idx_t]
                        idx_t += 1
                        if tok == "-I" and idx_t < len(toks):
                            make_info.include_dirs.append(toks[idx_t])
                            idx_t += 1
                        elif tok.startswith("-I") and len(tok) > 2:
                            make_info.include_dirs.append(tok[2:])
                        elif tok == "-D" and idx_t < len(toks):
                            _record_define(
                                make_info.defines, toks[idx_t], make_info.provenance, makefile, 0
                            )
                            idx_t += 1
                        elif tok.startswith("-D") and len(tok) > 2:
                            _record_define(
                                make_info.defines, tok[2:], make_info.provenance, makefile, 0
                            )
                        elif tok.endswith((".sv", ".v")) and tok not in make_info.hdl_sources:
                            make_info.hdl_sources.append(tok)
            # Only clear `make_var` unresolved entries that no longer remain unexpanded in fields.
            still_referenced_text = " ".join(
                [
                    make_info.bsc_top_file or "",
                    make_info.bsc_top_module or "",
                    *make_info.bsc_search_paths,
                    *make_info.hdl_sources,
                ]
            )
            resolved_names = {
                k
                for k, v in pvars.items()
                if v.strip()
                and f"$({k})" not in still_referenced_text
                and f"${{{k}}}" not in still_referenced_text
            }
            if resolved_names:
                make_info.unresolved = [
                    u
                    for u in make_info.unresolved
                    if not (u.kind == "make_var" and u.name in resolved_names)
                ]

    filelist = _merge_filelists(filelists, design_dir, env=env)
    effective_hdl: list[Path] = list(hdl)
    if filelist:
        for f in filelist.files:
            if f.is_file() and f not in effective_hdl:
                effective_hdl.append(f)
    if make_info:
        for raw_src in make_info.hdl_sources:
            if "$(" not in raw_src and "${" not in raw_src:
                p = (design_dir / raw_src).resolve()
                if p.is_file() and p not in effective_hdl:
                    effective_hdl.append(p)
    if not effective_hdl:
        return None, warnings

    name = _sanitize_design_name(explicit_name or design_dir.name)
    rel_dir = Path(os.path.relpath(design_dir.resolve(), project_root.resolve())).as_posix()
    design_file = f"{name}.yaml" if rel_dir == "." else f"{rel_dir}/{name}.yaml"

    # Decide primary language from the effective source list (local + filelists + Makefile).
    bs_files = [f for f in effective_hdl if f.suffix.lower() in (".bs", ".bsv")]
    sv_files = [f for f in effective_hdl if f.suffix.lower() in (".sv", ".v")]
    vhdl_files = [f for f in effective_hdl if f.suffix.lower() in (".vhd", ".vhdl")]

    if bs_files:
        cand = analyze_bluespec(
            design_dir,
            design_name=name,
            design_file=design_file,
            local_files=bs_files,
            extra_rtl_files=sv_files,
            make_info=make_info,
        )
    elif vhdl_files and not sv_files:
        cand = analyze_vhdl(
            design_dir,
            design_name=name,
            design_file=design_file,
            local_files=vhdl_files,
            filelist=filelist,
            make_info=make_info,
            cocotb_files=cocotb_py,
        )
    else:
        cand = analyze_verilog(
            design_dir,
            design_name=name,
            design_file=design_file,
            local_files=sv_files or effective_hdl,
            filelist=filelist,
            make_info=make_info,
            cocotb_files=cocotb_py,
        )

    if warnings:
        cand = ImportCandidate(
            **{**cand.__dict__, "warnings": tuple(dict.fromkeys([*cand.warnings, *warnings]))}
        )
    return cand, warnings


def analyze_path(
    target: Path,
    *,
    project_mode: bool = False,
    single_file: bool = False,
    name: str | None = None,
    probe_make: bool = False,
    make_targets: Sequence[str] = (),
    env: Mapping[str, str] | None = None,
) -> ImportReport:
    """Analyze `target` and return an `ImportReport` without writing any files."""
    root = target.resolve()
    design_dirs, skipped = _discover_design_dirs(root, project_mode=project_mode)
    if len(design_dirs) > 1:
        project_mode = True

    candidates: list[ImportCandidate] = []
    global_warnings: list[str] = []
    seen_names: set[str] = set()

    for d in design_dirs:
        explicit = name if len(design_dirs) == 1 else None
        cand, warns = _analyze_single_dir(
            d,
            project_root=root,
            explicit_name=explicit,
            probe_make=probe_make,
            make_targets=make_targets,
            env=env,
        )
        for w in warns:
            if w not in global_warnings:
                global_warnings.append(w)
        if cand is None:
            rel = Path(os.path.relpath(d, root)).as_posix()
            if rel != ".":
                skipped.append((rel, "no HDL sources found"))
            continue
        # Ensure unique design names in a multi-design project.
        if cand.name in seen_names:
            idx = 2
            while f"{cand.name}_{idx}" in seen_names:
                idx += 1
            new_name = f"{cand.name}_{idx}"
            rel_dir = Path(os.path.relpath(d, root)).as_posix()
            new_file = f"{new_name}.yaml" if rel_dir == "." else f"{rel_dir}/{new_name}.yaml"
            cand = ImportCandidate(**{**cand.__dict__, "name": new_name, "design_file": new_file})
        if project_mode and not single_file and cand.design_file == "xedaproject.yaml":
            cand = ImportCandidate(**{**cand.__dict__, "design_file": "xedaproject_design.yaml"})
        seen_names.add(cand.name)
        candidates.append(cand)

    return ImportReport(
        root=root,
        project_mode=project_mode,
        single_file=single_file,
        candidates=tuple(candidates),
        skipped_dirs=tuple(skipped),
        warnings=tuple(global_warnings),
        probe_used=probe_make,
    )
