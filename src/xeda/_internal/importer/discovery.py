"""Directory discovery and multi-language coordination for `xeda import`."""

from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Callable, Mapping, Sequence

from .analyzers import (
    _sanitize_design_name,
    analyze_bluespec,
    analyze_verilog,
    analyze_vhdl,
)
from .filelists import FilelistInfo, parse_filelist
from .makefile_probe import probe_makefile
from .makefile_static import StaticMakeInfo, parse_makefile_static
from .model import ImportCandidate, ImportReport, Provenance, UnresolvedItem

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
_SHARED_LIB_DIRS = ("resources", "common", "lib", "libs", "shared", "include")
_INTERNAL_OR_SHARED_DIRS = (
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
)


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


def _collect_local_files(
    directory: Path, *, exclude_dirs: Sequence[Path] = ()
) -> tuple[list[Path], list[Path], list[Path]]:
    """Collect HDL files, filelists, and cocotb Python files inside `directory`."""
    hdl: list[Path] = []
    filelists: list[Path] = []
    cocotb_py: list[Path] = []
    excluded = {p.resolve() for p in exclude_dirs}

    for cur_root, dirnames, filenames in os.walk(directory):
        cur = Path(cur_root)
        dirnames[:] = sorted(
            d for d in dirnames if not _should_skip_dir(d) and (cur / d).resolve() not in excluded
        )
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

    resolved_root = root.resolve()
    candidates: list[Path] = []
    skipped: list[tuple[str, str]] = []

    def _is_contained_dir(d: Path) -> bool:
        return d.is_dir() and not d.is_symlink() and d.resolve().is_relative_to(resolved_root)

    def _child_has_independent_layout(child: Path) -> bool:
        if not _is_contained_dir(child):
            return False
        if _find_makefile(child) is not None:
            return True
        return any(
            _is_contained_dir(child / sub)
            and any(f.is_file() and f.suffix.lower() in _HDL_EXTS for f in (child / sub).iterdir())
            for sub in ("src", "rtl", "tb")
        )

    def _child_has_direct_design(child: Path) -> bool:
        if not _is_contained_dir(child):
            return False
        return child.name.lower() not in _INTERNAL_OR_SHARED_DIRS and any(
            f.is_file() and f.suffix.lower() in _HDL_EXTS for f in child.iterdir()
        )

    def _subtree_has_independent_layout(d: Path, depth: int = 1) -> bool:
        if depth > 4 or not _is_contained_dir(d) or _should_skip_dir(d.name):
            return False
        if _child_has_independent_layout(d):
            return True
        try:
            children = sorted(d.iterdir())
        except OSError:
            return False
        return any(_subtree_has_independent_layout(sub, depth + 1) for sub in children)

    def _walk(cur: Path, depth: int) -> None:
        if depth > 4:
            return
        sub_dirs = sorted(
            d for d in cur.iterdir() if _is_contained_dir(d) and not _should_skip_dir(d.name)
        )
        # Treat `cur` as a design unit when it has its own Makefile, `src/`/`rtl/`/`tb/` HDL
        # layout, or direct HDL files without independent child designs.
        has_make = _find_makefile(cur) is not None
        direct_hdl = any(f.is_file() and f.suffix.lower() in _HDL_EXTS for f in cur.iterdir())
        src_hdl = any(
            _is_contained_dir(cur / sub)
            and any(f.is_file() and f.suffix.lower() in _HDL_EXTS for f in (cur / sub).iterdir())
            for sub in ("src", "rtl", "tb")
        )
        if cur != root:
            if has_make or src_hdl:
                candidates.append(cur)
                return
            if direct_hdl:
                # Skip shared helper libraries without a Makefile or top module (like `Resources/`).
                if cur.name.lower() in _SHARED_LIB_DIRS:
                    skipped.append(
                        (
                            Path(os.path.relpath(cur, root)).as_posix(),
                            "shared library directory without a top-level design",
                        )
                    )
                    return
                if not any(
                    _child_has_independent_layout(d) or _child_has_direct_design(d)
                    for d in sub_dirs
                ):
                    candidates.append(cur)
                    return
        elif has_make or src_hdl or direct_hdl:
            if direct_hdl or src_hdl:
                candidates.append(cur)
                for d in sub_dirs:
                    if _subtree_has_independent_layout(d):
                        _walk(d, depth + 1)
                return
            if not any(
                _child_has_independent_layout(d) or _child_has_direct_design(d) for d in sub_dirs
            ):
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
    # Traverse filelists shallowest-first so outer filelists parse nested `-F` includes against
    # their own parent directories before those nested files could be parsed against `base_dir`.
    sorted_paths = sorted(paths, key=lambda p: (len(p.resolve().parts), str(p)))
    reached_nested: set[Path] = set()
    cache: dict[tuple[Path, Path], FilelistInfo] = {}
    parsed_roots: list[tuple[Path, FilelistInfo]] = []
    for p in sorted_paths:
        rp = p.resolve()
        if rp in reached_nested:
            continue
        sub = parse_filelist(rp, base_dir=base_dir, env=env, _cache=cache)
        reached_nested.update(sub.included_filelists)
        parsed_roots.append((rp, sub))

    surviving = [
        sub
        for i, (rp, sub) in enumerate(parsed_roots)
        if not any(
            rp in other_sub.included_filelists
            for j, (_, other_sub) in enumerate(parsed_roots)
            if j != i
        )
    ] or [sub for _, sub in parsed_roots]
    merged = FilelistInfo()
    seen_included: set[Path] = set()
    seen_files: set[Path] = set()
    seen_incdirs: set[Path] = set()
    seen_libdirs: set[Path] = set()
    seen_prov: set[Provenance] = set()
    seen_unres: set[UnresolvedItem] = set()
    for sub in surviving:
        for nf in sub.included_filelists:
            if nf not in seen_included:
                seen_included.add(nf)
                merged.included_filelists.append(nf)
        for f in sub.files:
            if f not in seen_files:
                seen_files.add(f)
                merged.files.append(f)
        for d in sub.incdirs:
            if d not in seen_incdirs:
                seen_incdirs.add(d)
                merged.incdirs.append(d)
        for d in sub.libdirs:
            if d not in seen_libdirs:
                seen_libdirs.add(d)
                merged.libdirs.append(d)
        merged.defines.update(sub.defines)
        for prov in sub.provenance:
            if prov not in seen_prov:
                seen_prov.add(prov)
                merged.provenance.append(prov)
        for unres in sub.unresolved:
            if unres not in seen_unres:
                seen_unres.add(unres)
                merged.unresolved.append(unres)
    return merged


def _bsc_has_recognized_flag(tokens: Sequence[str]) -> bool:
    idx = 0
    while idx < len(tokens):
        tok = tokens[idx]
        idx += 1
        if tok == "-cpp":
            return True
        if tok in ("-Xcpp", "-p", "-g") and idx < len(tokens):
            return True
        if tok.endswith((".c", ".cc", ".cpp")):
            return True
        if tok == "-D" and idx < len(tokens):
            idx += 1
    return False


def _has_compound_shell_syntax(line: str) -> bool:
    """Return True when `line` contains `cd` or unquoted compound shell operators."""
    stripped = line.lstrip("@- \t")
    if stripped == "cd" or stripped.startswith(("cd ", "cd\t")):
        return True
    in_single = False
    in_double = False
    escaped = False
    idx = 0
    n = len(stripped)
    while idx < n:
        ch = stripped[idx]
        if in_single:
            if ch == "'":
                in_single = False
            idx += 1
            continue
        if escaped:
            escaped = False
            idx += 1
            continue
        if ch == "\\":
            escaped = True
            idx += 1
            continue
        if in_double:
            if ch == '"':
                in_double = False
            elif ch == "`" or (ch == "$" and idx + 1 < n and stripped[idx + 1] == "("):
                return True
            idx += 1
            continue
        if ch == "'":
            in_single = True
        elif ch == '"':
            in_double = True
        elif ch in (";", "`"):
            return True
        elif ch == "$" and idx + 1 < n and stripped[idx + 1] == "(":
            return True
        elif ch in ("&", "|") and idx + 1 < n and stripped[idx + 1] == ch:
            return True
        idx += 1
    return in_single or in_double or escaped


def _reconcile_probed_bsc_flags(
    make_info: StaticMakeInfo,
    pvars: Mapping[str, str],
    makefile: Path,
    env: Mapping[str, str] | None,
) -> None:
    """Replace static BSC flag state when probed `BSC_COMP_FLAGS` overrides it."""
    import shlex

    from .makefile_static import MakeVar, _expand_expr, _extract_bsc_flags

    overridden_bf_keys = [k for k in ("BSC_COMP_FLAGS", "BSC_COMPILATION_FLAGS") if pvars.get(k)]
    if not overridden_bf_keys:
        return

    had_flag_tb_top = any(p.field == "tb.top" for p in make_info.provenance)
    make_info.bsc_cpp = False
    make_info.bsc_defines.clear()
    make_info.bsc_c_sources.clear()
    if had_flag_tb_top and not pvars.get("TOPMODULE") and not pvars.get("TOP_MODULE"):
        make_info.bsc_top_module = None
    make_info.provenance = [
        p for p in make_info.provenance if p.field not in ("flows.bsc.cpp", "rtl.defines", "tb.top")
    ]

    recipe_vars = dict(make_info.variables)
    for bf_key in overridden_bf_keys:
        old_mv = recipe_vars.get(bf_key)
        recipe_vars[bf_key] = MakeVar(
            name=bf_key,
            raw=pvars[bf_key],
            expanded=pvars[bf_key],
            source=old_mv.source if old_mv is not None else makefile,
            line=old_mv.line if old_mv is not None else 0,
            known=True,
            immediate=True,
        )
    env_map = dict(os.environ if env is None else env)
    curdir = makefile.resolve().parent

    for var_name, mv in make_info.variables.items():
        if var_name in overridden_bf_keys:
            continue
        if var_name.startswith("BSC_COMP_FLAG") or var_name in (
            "BSC_FLAGS",
            "BSCFLAGS",
            "BSVFLAGS",
            "BSC_COMPILATION_FLAGS",
        ):
            val_text = (
                mv.expanded
                if mv.immediate
                else _expand_expr(mv.raw, recipe_vars, env_map, curdir=curdir)[0]
            )
            try:
                st_toks = shlex.split(val_text)
            except ValueError:
                st_toks = val_text.split()
            _extract_bsc_flags(st_toks, make_info, mv.source, mv.line)

    for bf_key in overridden_bf_keys:
        try:
            bf_toks = shlex.split(pvars[bf_key])
        except ValueError:
            bf_toks = pvars[bf_key].split()
        _extract_bsc_flags(bf_toks, make_info, makefile, 0)

    for src, line_no, raw_recipe in make_info.recipes:
        exp_recipe, _ = _expand_expr(raw_recipe, recipe_vars, env_map, curdir=curdir)
        try:
            r_toks = shlex.split(exp_recipe)
        except ValueError:
            r_toks = exp_recipe.split()
        if r_toks and Path(r_toks[0].lstrip("@-")).name == "bsc":
            _extract_bsc_flags(r_toks[1:], make_info, src, line_no)

    dedup_prov: list[Provenance] = []
    for p in make_info.provenance:
        if p not in dedup_prov:
            dedup_prov.append(p)
    make_info.provenance = dedup_prov


def _analyze_single_dir(
    design_dir: Path,
    *,
    project_root: Path,
    explicit_name: str | None = None,
    probe_make: bool = False,
    make_targets: Sequence[str] = (),
    env: Mapping[str, str] | None = None,
    on_probe_start: Callable[[], None] | None = None,
    exclude_dirs: Sequence[Path] = (),
) -> tuple[ImportCandidate | None, list[str]]:
    warnings: list[str] = []
    hdl, filelists, cocotb_py = _collect_local_files(design_dir, exclude_dirs=exclude_dirs)
    makefile = _find_makefile(design_dir)
    make_info: StaticMakeInfo | None = None
    if makefile is not None:
        make_info = parse_makefile_static(makefile, env=env)
        if probe_make:
            import shlex

            from .makefile_probe import PROBE_WARNING, _QUERY_VARS
            from .makefile_static import _extract_bsc_flags, _record_define

            if on_probe_start is not None:
                on_probe_start()
            probed = probe_makefile(makefile, targets=make_targets)
            warnings.extend(probed.warnings)
            probe_succeeded = not any(w != PROBE_WARNING for w in probed.warnings)
            pvars = probed.variables
            for tf_key in ("TOPFILE", "BSVFILE"):
                if pvars.get(tf_key):
                    make_info.bsc_top_file = pvars[tf_key]
                    break
            for tm_key in ("TOPMODULE", "TOP_MODULE"):
                if pvars.get(tm_key):
                    make_info.bsc_top_module = pvars[tm_key]
                    break
            for bp_key in ("BSC_PATH", "BSV_PATH"):
                if pvars.get(bp_key):
                    make_info.bsc_search_paths = [
                        p for p in make_info.bsc_search_paths if "$(" not in p and "${" not in p
                    ]
                    for entry in re.split(r"[:\s]+", pvars[bp_key].strip()):
                        if entry and entry not in make_info.bsc_search_paths:
                            make_info.bsc_search_paths.append(entry)
            _reconcile_probed_bsc_flags(make_info, pvars, makefile, env)
            for src_key in ("VERILOG_SOURCES", "VHDL_SOURCES"):
                if pvars.get(src_key):
                    static_mv = make_info.variables.get(src_key)
                    if static_mv is not None:
                        stale_toks = set(static_mv.expanded.split())
                        make_info.hdl_sources = [
                            s for s in make_info.hdl_sources if s not in stale_toks
                        ]
                    for tok in pvars[src_key].split():
                        if tok and tok not in make_info.hdl_sources:
                            make_info.hdl_sources.append(tok)
            if pvars.get("MODULE"):
                make_info.cocotb_module = pvars["MODULE"]
            if pvars.get("TOPLEVEL"):
                make_info.cocotb_toplevel = pvars["TOPLEVEL"]
            if pvars.get("REPO"):
                repo_val = pvars["REPO"]

                def _sub_repo(val: str) -> str:
                    return val.replace("$(REPO)", repo_val).replace("${REPO}", repo_val)

                if make_info.bsc_top_file:
                    make_info.bsc_top_file = _sub_repo(make_info.bsc_top_file)
                if make_info.bsc_top_module:
                    make_info.bsc_top_module = _sub_repo(make_info.bsc_top_module)
                make_info.bsc_search_paths = [_sub_repo(p) for p in make_info.bsc_search_paths]
                make_info.hdl_sources = [_sub_repo(p) for p in make_info.hdl_sources]
            dry_run_extracted = False
            dry_run_has_compound_shell = False
            for line in probed.dry_run_lines:
                if _has_compound_shell_syntax(line):
                    dry_run_has_compound_shell = True
                try:
                    toks = shlex.split(line)
                except ValueError:
                    toks = line.split()
                if not toks:
                    continue
                cmd = Path(toks[0].lstrip("@-")).name
                if cmd == "bsc":
                    before_prov = len(make_info.provenance)
                    _extract_bsc_flags(toks[1:], make_info, makefile, 0)
                    if len(make_info.provenance) > before_prov or _bsc_has_recognized_flag(
                        toks[1:]
                    ):
                        dry_run_extracted = True
                elif cmd in ("verilator", "iverilog"):
                    idx_t = 1
                    while idx_t < len(toks):
                        tok = toks[idx_t]
                        idx_t += 1
                        if tok == "-I" and idx_t < len(toks):
                            make_info.include_dirs.append(toks[idx_t])
                            dry_run_extracted = True
                            idx_t += 1
                        elif tok.startswith("-I") and len(tok) > 2:
                            make_info.include_dirs.append(tok[2:])
                            dry_run_extracted = True
                        elif tok == "-D" and idx_t < len(toks):
                            before_prov = len(make_info.provenance)
                            _record_define(
                                make_info.defines, toks[idx_t], make_info.provenance, makefile, 0
                            )
                            if len(make_info.provenance) > before_prov:
                                dry_run_extracted = True
                            idx_t += 1
                        elif tok.startswith("-D") and len(tok) > 2:
                            before_prov = len(make_info.provenance)
                            _record_define(
                                make_info.defines, tok[2:], make_info.provenance, makefile, 0
                            )
                            if len(make_info.provenance) > before_prov:
                                dry_run_extracted = True
                        elif tok.endswith((".sv", ".v")):
                            if tok not in make_info.hdl_sources:
                                make_info.hdl_sources.append(tok)
                            dry_run_extracted = True
                elif cmd in ("ghdl", "nvc"):
                    for tok in toks[1:]:
                        if tok.startswith("--std="):
                            std = tok.split("=", 1)[1]
                            make_info.vhdl_standard = "2008" if std in ("08", "2008") else std
                            dry_run_extracted = True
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
            dry_run_ok = bool(make_targets) and dry_run_extracted and not dry_run_has_compound_shell
            cleared_cond_items = set()
            if probe_succeeded:
                queried_set = frozenset(_QUERY_VARS)
                for cb in make_info.cond_blocks:
                    if cb.has_includes or cb.has_other_directives:
                        continue
                    if cb.has_recipes and not dry_run_ok:
                        continue
                    if cb.assigned_vars <= queried_set and all(
                        v in pvars
                        or not (
                            v in make_info.variables and make_info.variables[v].expanded.strip()
                        )
                        for v in cb.assigned_vars
                    ):
                        cleared_cond_items.add(cb.item)
            if resolved_names or cleared_cond_items:
                make_info.unresolved = [
                    u
                    for u in make_info.unresolved
                    if not (u.kind == "make_var" and u.name in resolved_names)
                    and u not in cleared_cond_items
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
    on_probe_start: Callable[[], None] | None = None,
) -> ImportReport:
    """Analyze `target` and return an `ImportReport` without writing any files."""
    root = target.resolve()
    design_dirs, skipped = _discover_design_dirs(root, project_mode=project_mode)
    if len(design_dirs) > 1:
        project_mode = True

    candidates: list[ImportCandidate] = []
    global_warnings: list[str] = []
    seen_names: set[str] = set()
    probe_notified = False

    def _notify_probe_once() -> None:
        nonlocal probe_notified
        if not probe_notified:
            probe_notified = True
            if on_probe_start is not None:
                on_probe_start()

    resolved_design_dirs = [d.resolve() for d in design_dirs]
    for d, d_res in zip(design_dirs, resolved_design_dirs):
        explicit = name if len(design_dirs) == 1 else None
        nested_designs = [
            other
            for other in resolved_design_dirs
            if other != d_res and other.is_relative_to(d_res)
        ]
        cand, warns = _analyze_single_dir(
            d,
            project_root=root,
            explicit_name=explicit,
            probe_make=probe_make,
            make_targets=make_targets,
            env=env,
            on_probe_start=_notify_probe_once if on_probe_start is not None else None,
            exclude_dirs=nested_designs,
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
