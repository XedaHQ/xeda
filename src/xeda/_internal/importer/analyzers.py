"""Language-specific HDL analyzers for `xeda import` (Bluespec, SystemVerilog/Verilog, VHDL)."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterator, Sequence

from ..proc_utils import run_child
from .filelists import FilelistInfo
from .makefile_static import StaticMakeInfo
from .model import ImportCandidate, Provenance, UnresolvedItem

# Standard Bluespec Prelude / Libraries packages (excluded from user source closure).
_BLUESPEC_STDLIB_PACKAGES = frozenset(
    {
        "Prelude",
        "PreludeBSV",
        "Vector",
        "List",
        "ListN",
        "FIFO",
        "FIFOF",
        "FIFOLevel",
        "SpecialFIFOs",
        "GetPut",
        "ClientServer",
        "Connectable",
        "StmtFSM",
        "FSM",
        "RegFile",
        "BRAM",
        "BRAMCore",
        "BRAMFIFO",
        "ConfigReg",
        "DReg",
        "CReg",
        "RWire",
        "Wire",
        "PulseWire",
        "Clocks",
        "Reset",
        "BuildVector",
        "LFSR",
        "Real",
        "FixedPoint",
        "FloatingPoint",
        "Assert",
        "DefaultValue",
        "FShow",
        "Probe",
        "TieOff",
        "ModuleContext",
        "Reserved",
        "Arbitrate",
        "Arbiter",
        "Counter",
        "Gearbox",
        "GrayCounter",
        "CompletionBuffer",
        "Memory",
        "PAClib",
        "SceMi",
        "BVI",
        "BitonicSort",
        "CRC",
        "Divide",
        "SquareRoot",
        "Randomizable",
        "BUtils",
        "ZBus",
        "TriState",
        "XilinxCells",
        "AlteraCells",
    }
)


def _rel_posix(path: Path, base: Path) -> str:
    return Path(os.path.relpath(path.resolve(), base.resolve())).as_posix()


def _sanitize_design_name(raw: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9_-]+", "_", raw.strip()).strip("_-")
    if not cleaned or not cleaned[0].isalpha():
        cleaned = f"design_{cleaned}" if cleaned else "design"
    return cleaned.lower()


# ---------------------------------------------------------------------------
# Bluespec (BSV and BH / Bluespec Classic)
# ---------------------------------------------------------------------------

_BSV_PKG_RE = re.compile(r"^\s*package\s+([A-Za-z_][A-Za-z0-9_]*)\s*;", re.MULTILINE)
_BH_PKG_RE = re.compile(r"^\s*package\s+([A-Za-z_][A-Za-z0-9_]*)\b.*\bwhere\b", re.MULTILINE)
_BSV_IMPORT_RE = re.compile(r"^\s*import\s+([A-Za-z_][A-Za-z0-9_]*)\s*::", re.MULTILINE)
_BH_IMPORT_RE = re.compile(r"^\s*import\s+(?:qualified\s+)?([A-Z][A-Za-z0-9_]*)\b", re.MULTILINE)
# Linear-time regex (avoids nested quantified attribute groups that cause catastrophic backtracking).
_BSV_SYNTH_MOD_RE = re.compile(
    r"\(\*\s*synthesize\s*\*\)\s*(?:\(\*[^*]*\*\)\s*)?module\s+(?:\[[^\]]*\]\s*)?"
    r"([A-Za-z_][A-Za-z0-9_]*)\s*(?:#\s*\([^)]*\)\s*)?\(([^)]*)\)",
    re.DOTALL,
)
_BH_VERILOG_PRAGMA_RE = re.compile(r"\{-\#\s*verilog\s+([A-Za-z_][A-Za-z0-9_]*)\s*\#-\}")
_BH_MOD_SIG_RE = re.compile(
    r"^([A-Za-z_][A-Za-z0-9_]*)\s*::\s*Module\s+([A-Za-z0-9_()\[\]\s]+)", re.MULTILINE
)
_CPP_DIRECTIVE_RE = re.compile(
    r"^[ \t]*#[ \t]*(ifdef|ifndef|if|elif|else|endif)\b([^\n]*)$", re.MULTILINE
)
_CPP_IDENT_RE = re.compile(r"\b(?:defined\s*\(\s*)?([A-Z][A-Z0-9_]{1,})\b")
_CPP_SINGLE_IFDEF_RE = re.compile(r"\s*[A-Z][A-Z0-9_]+\s*")
_CPP_SINGLE_IF_RE = re.compile(
    r"\s*(?:defined\s*(?:\(\s*[A-Z][A-Z0-9_]+\s*\)|[A-Z][A-Z0-9_]+)|[A-Z][A-Z0-9_]+)\s*"
)
_BVI_RE = re.compile(r'import\s+"BVI"')
_BDPI_RE = re.compile(r'import\s+"BDPI"')


@dataclass
class _BsFileInfo:
    path: Path
    is_bh: bool
    package: str
    imports: list[str] = field(default_factory=list)
    synth_modules: list[tuple[str, bool]] = field(default_factory=list)  # (name, is_empty)
    empty_modules: list[str] = field(default_factory=list)
    has_cpp: bool = False
    cpp_macros: list[str] = field(default_factory=list)
    exclusive_macro_groups: list[tuple[str, ...]] = field(default_factory=list)
    has_bvi: bool = False
    has_bdpi: bool = False
    has_finish: bool = False


def _strip_bs_comments(text: str, *, is_bh: bool) -> str:
    # Keep `{-# ... #-}` pragmas intact; preserve newlines across `/* ... */` blocks.
    text = re.sub(
        r"/\*.*?\*/",
        lambda m: "\n" * m.group(0).count("\n") + " ",
        text,
        flags=re.DOTALL,
    )
    text = re.sub(r"//[^\n]*", "", text)
    if is_bh:
        text = re.sub(r"--[^\n]*", "", text)
    return text


def _parse_bluespec_file(path: Path) -> _BsFileInfo:
    raw = path.read_text(encoding="utf-8", errors="replace")
    is_bh = path.suffix.lower() == ".bs"
    text = _strip_bs_comments(raw, is_bh=is_bh)

    if is_bh:
        m_pkg = _BH_PKG_RE.search(text)
    else:
        m_pkg = _BSV_PKG_RE.search(text)
    pkg = m_pkg.group(1) if m_pkg else path.stem

    imports: list[str] = []
    imp_re = _BH_IMPORT_RE if is_bh else _BSV_IMPORT_RE
    for m in imp_re.finditer(text):
        name = m.group(1)
        if name not in imports and name != pkg:
            imports.append(name)

    synth_modules: list[tuple[str, bool]] = []
    empty_modules: list[str] = []

    if is_bh:
        sig_map: dict[str, str] = {}
        for m in _BH_MOD_SIG_RE.finditer(text):
            mod_name, ifc = m.group(1), m.group(2).strip()
            sig_map[mod_name] = ifc
            if re.match(r"^Empty\b", ifc):
                if mod_name not in empty_modules:
                    empty_modules.append(mod_name)
        for m in _BH_VERILOG_PRAGMA_RE.finditer(text):
            mod_name = m.group(1)
            ifc = sig_map.get(mod_name, "")
            is_empty = bool(re.match(r"^Empty\b", ifc))
            synth_modules.append((mod_name, is_empty))
            if is_empty and mod_name not in empty_modules:
                empty_modules.append(mod_name)
    else:
        for m in _BSV_SYNTH_MOD_RE.finditer(text):
            mod_name = m.group(1)
            ifc = m.group(2).strip()
            is_empty = bool(re.fullmatch(r"Empty", ifc))
            synth_modules.append((mod_name, is_empty))
            if is_empty and mod_name not in empty_modules:
                empty_modules.append(mod_name)

    cpp_macros: list[str] = []
    exclusive_groups: list[tuple[str, ...]] = []
    cond_stack: list[list[str] | None] = []
    has_cpp = False
    for m in _CPP_DIRECTIVE_RE.finditer(text):
        has_cpp = True
        kw, expr = m.group(1), m.group(2)
        expr_clean = re.sub(r"/\*.*?(?:\*/|$)", " ", expr)
        expr_clean = re.sub(r"//.*", "", expr_clean)
        idents = [
            ident for ident in _CPP_IDENT_RE.findall(expr_clean) if ident not in ("BSV", "BLUESIM")
        ]
        for ident in idents:
            if ident not in cpp_macros:
                cpp_macros.append(ident)
        if kw == "ifdef":
            is_positive_single = (
                len(idents) == 1 and _CPP_SINGLE_IFDEF_RE.fullmatch(expr_clean) is not None
            )
        elif kw in ("if", "elif"):
            is_positive_single = (
                len(idents) == 1 and _CPP_SINGLE_IF_RE.fullmatch(expr_clean) is not None
            )
        else:
            is_positive_single = False
        if kw in ("ifdef", "if"):
            cond_stack.append([idents[0]] if is_positive_single else None)
        elif kw == "ifndef":
            cond_stack.append(None)
        elif kw == "elif" and cond_stack:
            top_chain = cond_stack[-1]
            if top_chain is not None and is_positive_single:
                if idents[0] not in top_chain:
                    top_chain.append(idents[0])
            else:
                cond_stack[-1] = None
        elif kw == "endif" and cond_stack:
            finished = cond_stack.pop()
            if finished is not None and len(finished) >= 2:
                grp = tuple(finished)
                if grp not in exclusive_groups:
                    exclusive_groups.append(grp)

    return _BsFileInfo(
        path=path.resolve(),
        is_bh=is_bh,
        package=pkg,
        imports=imports,
        synth_modules=synth_modules,
        empty_modules=empty_modules,
        has_cpp=has_cpp,
        cpp_macros=cpp_macros,
        exclusive_macro_groups=exclusive_groups,
        has_bvi=bool(_BVI_RE.search(text)),
        has_bdpi=bool(_BDPI_RE.search(text)),
        has_finish="$finish" in text,
    )


def analyze_bluespec(
    design_dir: Path,
    *,
    design_name: str,
    design_file: str,
    local_files: Sequence[Path],
    extra_rtl_files: Sequence[Path] = (),
    make_info: StaticMakeInfo | None = None,
) -> ImportCandidate:
    """Analyze a Bluespec (BSV or BH) design directory with package dependency closure."""
    root = design_dir.resolve()
    provenance: list[Provenance] = []
    unresolved: list[UnresolvedItem] = []
    warnings: list[str] = []
    excluded: list[tuple[str, str]] = []

    if make_info is not None:
        provenance.extend(make_info.provenance)
        unresolved.extend(make_info.unresolved)

    # Build ordered search directories from Makefile `-p` plus local directories.
    search_dirs: list[Path] = []
    if make_info is not None:
        for raw_dir in make_info.bsc_search_paths:
            if raw_dir in ("%", "+") or "$(" in raw_dir or "${" in raw_dir:
                continue
            cand = (root / raw_dir).resolve()
            if cand.is_dir() and cand not in search_dirs:
                search_dirs.append(cand)
    for local_sub in (root / "src", root / "rtl", root / "tb", root):
        if local_sub.is_dir() and local_sub not in search_dirs:
            search_dirs.append(local_sub)

    # Parse all local Bluespec files and index packages by search path priority.
    parsed_local: dict[Path, _BsFileInfo] = {}
    for p in sorted(local_files):
        parsed_local[p.resolve()] = _parse_bluespec_file(p)

    pkg_candidates: dict[str, list[_BsFileInfo]] = defaultdict(list)
    for info in parsed_local.values():
        pkg_candidates[info.package].append(info)

    def _find_package(pkg: str) -> _BsFileInfo | None:
        # 1. Exact stem match in local files (prefers `Top.bs` over `Top2.bs`).
        local_matches = pkg_candidates.get(pkg, [])
        for m in local_matches:
            if m.path.stem == pkg:
                return m
        if local_matches:
            return local_matches[0]
        # 2. Search external search dirs from Makefile `-p` (e.g. `../Resources`).
        for sdir in search_dirs:
            for ext in (".bs", ".bsv"):
                cand = (sdir / f"{pkg}{ext}").resolve()
                if cand.is_file():
                    return _parse_bluespec_file(cand)
        return None

    # Determine entry file(s).
    entry_files: list[_BsFileInfo] = []
    if make_info and make_info.bsc_top_file:
        tf = (root / make_info.bsc_top_file).resolve()
        if tf.is_file():
            entry_files.append(parsed_local.get(tf) or _parse_bluespec_file(tf))
            provenance.append(
                Provenance(
                    "entry_file",
                    _rel_posix(tf, root),
                    str(make_info.makefile),
                    note="from Makefile TOPFILE/BSVFILE",
                )
            )

    if not entry_files:
        # Fall back to local files that define synthesizable or Empty top modules,
        # resolving duplicate packages by preferring files whose stem matches the package name.
        chosen_by_pkg: dict[str, _BsFileInfo] = {}
        for pkg, matches in sorted(pkg_candidates.items()):
            best = next((m for m in matches if m.path.stem == pkg), matches[0])
            chosen_by_pkg[pkg] = best
        # Pick files that are not imported by any other chosen local file.
        imported_pkgs = {imp for info in chosen_by_pkg.values() for imp in info.imports}
        roots = [info for pkg, info in chosen_by_pkg.items() if pkg not in imported_pkgs]
        entry_files = roots or list(chosen_by_pkg.values())

    # Build topological dependency closure (dependencies before dependents).
    ordered: list[_BsFileInfo] = []
    visited_pkgs: set[str] = set()
    missing_pkgs: list[str] = []

    def _visit(info: _BsFileInfo) -> None:
        if info.package in visited_pkgs:
            return
        visited_pkgs.add(info.package)
        for imp in info.imports:
            if imp in _BLUESPEC_STDLIB_PACKAGES:
                continue
            dep = _find_package(imp)
            if dep is None:
                if imp not in missing_pkgs:
                    missing_pkgs.append(imp)
                    unresolved.append(
                        UnresolvedItem(
                            kind="package",
                            name=imp,
                            reason=f"Imported Bluespec package `{imp}` not found in local search paths.",
                            source=_rel_posix(info.path, root),
                        )
                    )
            else:
                _visit(dep)
        ordered.append(info)

    for ef in entry_files:
        _visit(ef)

    # Record unreached local files (such as stray duplicate `src/Top2.bs`).
    reached_paths = {info.path for info in ordered}
    for path, info in sorted(parsed_local.items()):
        if path not in reached_paths:
            if info.package in visited_pkgs:
                reason = f"duplicate package `{info.package}` not reachable from entry point"
            else:
                reason = "not reachable from entry point"
            excluded.append((_rel_posix(path, root), reason))

    # Classify RTL synthesizable top vs Empty testbench top.
    rtl_top: str | None = None
    rtl_top_file: _BsFileInfo | None = None
    tb_top: str | None = None
    tb_top_file: _BsFileInfo | None = None

    for info in ordered:
        for mod_name, is_empty in info.synth_modules:
            if is_empty:
                tb_top = mod_name
                tb_top_file = info
            else:
                rtl_top = mod_name
                rtl_top_file = info
        if tb_top is None and info.empty_modules:
            tb_top = info.empty_modules[-1]
            tb_top_file = info

    if make_info and make_info.bsc_top_module:
        # Makefile `TOPMODULE` is usually the simulation top (`mkTop`).
        if tb_top is None or tb_top == make_info.bsc_top_module:
            tb_top = make_info.bsc_top_module
            if tb_top_file is None and entry_files:
                tb_top_file = entry_files[0]

    # Split rtl.sources and tb.sources cleanly:
    # - If RTL top and TB top live in the SAME file (e.g. Eg030c-e `Top.bs`), keep the full
    #   closure in `rtl.sources` and set `tb.top` with empty `tb.sources`.
    # - If there is no separate RTL top (sim-only like Eg020a), keep the closure in `rtl.sources`
    #   and set `tb.top` with empty `tb.sources`.
    # - If TB top is in its own leaf file distinct from RTL top, put TB file in `tb.sources`.
    rtl_sources: list[str] = []
    tb_sources: list[str] = []
    if (
        rtl_top_file is not None
        and tb_top_file is not None
        and tb_top_file.path != rtl_top_file.path
    ):
        for info in ordered:
            rel = _rel_posix(info.path, root)
            if info.path == tb_top_file.path:
                tb_sources.append(rel)
            else:
                rtl_sources.append(rel)
    else:
        rtl_sources = [_rel_posix(info.path, root) for info in ordered]

    # Preserve any mixed-language Verilog/SystemVerilog files alongside Bluespec sources.
    for extra_f in sorted(extra_rtl_files):
        rel = _rel_posix(extra_f, root)
        if rel not in rtl_sources and rel not in tb_sources:
            rtl_sources.append(rel)

    # Include any C sources referenced by BDPI / Makefile.
    if make_info:
        for c_src in make_info.bsc_c_sources:
            if "$(" not in c_src and "${" not in c_src:
                cand = (root / c_src).resolve()
                if cand.is_file():
                    rtl_sources.append(_rel_posix(cand, root))

    # Enable `cpp: true` when sources use preprocessor directives, defines are present, or a
    # non-BH Makefile explicitly requests `-cpp` (avoiding `-Winvalid-pp-token` on BH comments).
    all_bh = bool(ordered) and all(i.is_bh for i in ordered)
    needs_cpp = bool(
        any(i.has_cpp for i in ordered)
        or (make_info and make_info.bsc_defines)
        or (make_info and make_info.bsc_cpp and not all_bh)
    )
    all_cpp_macros: list[str] = []
    for info in ordered:
        for m in info.cpp_macros:
            if m not in all_cpp_macros:
                all_cpp_macros.append(m)

    flows: dict[str, dict[str, Any]] = {}
    if needs_cpp:
        flows.setdefault("bsc", {})["cpp"] = True
        flows.setdefault("bsc_sim", {})["cpp"] = True
    if any(i.has_bvi for i in ordered):
        flows.setdefault("bsc_sim", {})["simulator"] = "verilator"
        warnings.append('Detected `import "BVI"`; configured `bsc_sim.simulator: verilator`.')

    rtl_defines: dict[str, Any] = dict(make_info.bsc_defines) if make_info else {}
    targets: dict[str, dict[str, Any]] = {}

    # Detect mutually exclusive `#ifdef` / `#elif` boolean variant macro chains (e.g. `#ifdef
    # OPTION1` .. `#elif defined(OPTION4)`), preserving independent `#ifdef` blocks, valued
    # defines (`-D OPTION1=7`), and multi-macro selections.
    distinct_groups: list[tuple[str, ...]] = []
    for info in ordered:
        for grp in info.exclusive_macro_groups:
            if grp not in distinct_groups:
                distinct_groups.append(grp)
    variant_macros: list[str] = list(distinct_groups[0]) if len(distinct_groups) == 1 else []
    active_variants = [vm for vm in variant_macros if vm in rtl_defines]
    has_valued_variant = any(not isinstance(rtl_defines[vm], bool) for vm in active_variants)
    if len(variant_macros) >= 2 and len(active_variants) <= 1 and not has_valued_variant:
        for vm in variant_macros:
            rtl_defines.pop(vm, None)
            targets[vm.lower()] = {"rtl": {"defines": {vm: True}}}
        provenance.append(
            Provenance(
                "targets",
                list(targets),
                _rel_posix(ordered[-1].path, root) if ordered else str(root),
                note="mutually exclusive #ifdef variants detected in Bluespec source",
            )
        )

    lang = "bh" if all(i.is_bh for i in ordered) and ordered else "bsv"
    if any(i.is_bh for i in ordered) and any(not i.is_bh for i in ordered):
        lang = "bh"

    incomplete = bool(
        unresolved
        and any(u.kind in ("make_var", "make_cond", "package", "include") for u in unresolved)
    )
    if incomplete:
        warnings.append(
            "Design has unresolved external dependencies and is marked as an incomplete draft."
        )

    return ImportCandidate(
        name=design_name,
        root_dir=root,
        design_file=design_file,
        language=lang,
        rtl_sources=tuple(rtl_sources),
        rtl_top=rtl_top,
        rtl_defines=rtl_defines,
        rtl_clock_port="CLK" if rtl_top else None,
        rtl_clock_inferred=bool(rtl_top),
        tb_sources=tuple(tb_sources),
        tb_top=tb_top,
        flows=flows,
        targets=targets,
        excluded_files=tuple(excluded),
        provenance=tuple(provenance),
        unresolved=tuple(unresolved),
        warnings=tuple(warnings),
        incomplete=incomplete,
    )


# ---------------------------------------------------------------------------
# SystemVerilog / Verilog
# ---------------------------------------------------------------------------

_SV_PKG_RE = re.compile(r"\bpackage\s+([A-Za-z_][A-Za-z0-9_]*)\s*;")
_SV_MOD_RE = re.compile(
    r"\bmodule\s+(?:automatic\s+|static\s+)?([A-Za-z_][A-Za-z0-9_]*)\b([^;]*);", re.DOTALL
)
_SV_INST_HEAD_RE = re.compile(r"(?:^|;)[ \t]*([A-Za-z_][A-Za-z0-9_]*)\b", re.MULTILINE)
_SV_INST_PARAM_START_RE = re.compile(r"\s*#\s*\(")
_SV_INST_PARAM_TAIL_RE = re.compile(r"\s*([A-Za-z_][A-Za-z0-9_]*)\b\s*\(")
_SV_INST_PLAIN_TAIL_RE = re.compile(r"\s+([A-Za-z_][A-Za-z0-9_]*)\b\s*\(")


def _iter_sv_instances(clean: str) -> Iterator[tuple[str, str]]:
    """Yield `(callee, inst_name)` pairs for SystemVerilog and Verilog instantiations."""
    n = len(clean)
    for m in _SV_INST_HEAD_RE.finditer(clean):
        callee = m.group(1)
        pos = m.end()
        m_param = _SV_INST_PARAM_START_RE.match(clean, pos)
        if m_param is not None:
            depth = 1
            in_string = False
            escaped = False
            idx = m_param.end()
            while idx < n and depth > 0:
                ch = clean[idx]
                if in_string:
                    if escaped:
                        escaped = False
                    elif ch == "\\":
                        escaped = True
                    elif ch == '"':
                        in_string = False
                elif ch == '"':
                    in_string = True
                elif ch == "(":
                    depth += 1
                elif ch == ")":
                    depth -= 1
                elif ch == ";":
                    depth = -1
                    break
                idx += 1
            if depth != 0:
                continue
            m_tail = _SV_INST_PARAM_TAIL_RE.match(clean, idx)
        else:
            m_tail = _SV_INST_PLAIN_TAIL_RE.match(clean, pos)
        if m_tail is not None:
            yield callee, m_tail.group(1)


def _strip_sv_comments(text: str) -> str:
    """Remove SystemVerilog/Verilog block and line comments."""
    clean = re.sub(r"/\*.*?\*/", "", text, flags=re.DOTALL)
    return re.sub(r"//[^\n]*", "", clean)


def _sv_file_declares_module(
    path: Path,
    mod_name: str,
    cache: dict[Path, frozenset[str]] | None = None,
) -> bool:
    """Return True when the SystemVerilog or Verilog file declares `mod_name`."""
    resolved = path.resolve()
    declared = cache.get(resolved) if cache is not None else None
    if declared is None:
        if not resolved.is_file():
            declared = frozenset()
        else:
            clean = _strip_sv_comments(resolved.read_text(encoding="utf-8", errors="replace"))
            declared = frozenset(m.group(1) for m in _SV_MOD_RE.finditer(clean))
        if cache is not None:
            cache[resolved] = declared
    return mod_name in declared


_SV_KEYWORDS = frozenset(
    {
        "module",
        "endmodule",
        "if",
        "else",
        "for",
        "while",
        "do",
        "case",
        "casex",
        "casez",
        "unique",
        "unique0",
        "priority",
        "default",
        "always",
        "always_ff",
        "always_comb",
        "always_latch",
        "initial",
        "assign",
        "begin",
        "end",
        "fork",
        "disable",
        "function",
        "task",
        "generate",
        "endgenerate",
        "genvar",
        "return",
        "repeat",
        "forever",
        "wait",
        "assert",
        "assume",
        "cover",
        "property",
        "sequence",
        "typedef",
        "struct",
        "enum",
        "class",
        "package",
        "interface",
        "program",
        "import",
        "export",
        "bind",
        "automatic",
        "static",
        "const",
        "virtual",
        "extern",
        "wire",
        "reg",
        "logic",
        "bit",
        "int",
        "integer",
        "localparam",
        "parameter",
        "input",
        "output",
        "inout",
        "and",
        "or",
        "nand",
        "nor",
        "xor",
        "xnor",
        "not",
        "buf",
        "bufif0",
        "bufif1",
        "notif0",
        "notif1",
        "pullup",
        "pulldown",
    }
)


def _try_slang_tops(files: Sequence[Path], cwd: Path) -> set[str] | None:
    slang = shutil.which("slang")
    if not slang or not files:
        return None
    import threading

    timed_out = threading.Event()
    timer = threading.Timer(10.0, timed_out.set)
    timer.daemon = True
    timer.start()
    try:
        proc = run_child(
            [slang, "--ast-json", "-", "--quiet", *(str(f) for f in files)],
            cwd=cwd,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            canceled=timed_out.is_set,
        )
        if proc.returncode != 0 or not (proc.stdout or "").strip():
            return None
        doc = json.loads(proc.stdout)
        tops: set[str] = set()
        for member in doc.get("members", []):
            if member.get("kind") == "Instance" and isinstance(member.get("name"), str):
                tops.add(member["name"])
        return tops or None
    except Exception:
        return None
    finally:
        timer.cancel()


def analyze_verilog(
    design_dir: Path,
    *,
    design_name: str,
    design_file: str,
    local_files: Sequence[Path],
    filelist: FilelistInfo | None = None,
    make_info: StaticMakeInfo | None = None,
    cocotb_files: Sequence[Path] = (),
) -> ImportCandidate:
    """Analyze a SystemVerilog or Verilog design directory."""
    root = design_dir.resolve()
    provenance: list[Provenance] = []
    unresolved: list[UnresolvedItem] = []
    warnings: list[str] = []

    if filelist:
        provenance.extend(filelist.provenance)
        unresolved.extend(filelist.unresolved)
    if make_info:
        provenance.extend(make_info.provenance)
        unresolved.extend(make_info.unresolved)

    ordered_files: list[Path] = []
    if filelist and filelist.files:
        for f in filelist.files:
            if f.is_file() and f not in ordered_files:
                ordered_files.append(f)
    if make_info and make_info.hdl_sources:
        for raw in make_info.hdl_sources:
            if "$(" not in raw and "${" not in raw:
                p = (root / raw).resolve()
                if p.is_file() and p not in ordered_files:
                    ordered_files.append(p)
    for f in sorted(local_files):
        rf = f.resolve()
        if rf.suffix.lower() in (".sv", ".v") and rf not in ordered_files:
            ordered_files.append(rf)

    pkg_files: list[Path] = []
    mod_to_file: dict[str, Path] = {}
    mod_ports_empty: dict[str, bool] = {}
    mod_has_tb_hints: dict[str, bool] = {}
    mod_has_delay: dict[str, bool] = {}
    mod_clock: dict[str, str] = {}
    instantiated: set[str] = set()
    scanned_files: set[Path] = set()

    def _scan_sv_file(f: Path) -> None:
        if f in scanned_files:
            return
        scanned_files.add(f)
        text = f.read_text(encoding="utf-8", errors="replace")
        clean = _strip_sv_comments(text)
        if _SV_PKG_RE.search(clean) and f not in pkg_files:
            pkg_files.append(f)
        for m in _SV_MOD_RE.finditer(clean):
            mname, header = m.group(1), m.group(2)
            mod_to_file[mname] = f
            # Empty port list (no parentheses or empty `()`).
            port_part = re.sub(r"#\s*\([^)]*\)", "", header, flags=re.DOTALL).strip()
            is_empty_ports = not port_part or re.fullmatch(r"\(\s*\)", port_part) is not None
            mod_ports_empty[mname] = is_empty_ports
            has_delay = bool(re.search(r"always\s*#\d|initial\b", clean))
            mod_has_delay[mname] = has_delay
            # Do not classify a module with ports as a testbench solely from `$fatal` assertions.
            is_named_tb = mname.lower().startswith("tb_") or mname.lower().endswith("_tb")
            mod_has_tb_hints[mname] = is_named_tb or (
                is_empty_ports
                and ("tb" in f.stem.lower() or "$finish" in clean or "$fatal" in clean or has_delay)
            )
            m_clk = re.search(r"\b(clk|clock|CLK|i_clk|clk_i)\b", header)
            if m_clk:
                mod_clock[mname] = m_clk.group(1)
        for callee, inst_name in _iter_sv_instances(clean):
            if callee not in _SV_KEYWORDS and inst_name not in _SV_KEYWORDS:
                instantiated.add(callee)

    for f in ordered_files:
        _scan_sv_file(f)

    # Iteratively resolve instantiated modules from `-y` library directories, scanning newly
    # added files for transitive dependencies; record any still-missing modules after fixed point.
    if filelist and filelist.libdirs:
        probed_missing: set[str] = set()
        declared_mods_cache: dict[Path, frozenset[str]] = {}
        while True:
            missing_mods = sorted(
                m for m in instantiated if m not in mod_to_file and m not in probed_missing
            )
            if not missing_mods:
                break
            made_progress = False
            for mod_name in missing_mods:
                resolved_lib: Path | None = None
                for ldir in filelist.libdirs:
                    for ext in (".sv", ".v"):
                        cand_lib = (ldir / f"{mod_name}{ext}").resolve()
                        if cand_lib.is_file() and _sv_file_declares_module(
                            cand_lib, mod_name, declared_mods_cache
                        ):
                            resolved_lib = cand_lib
                            break
                    if resolved_lib is not None:
                        break
                if resolved_lib is not None:
                    if resolved_lib not in ordered_files:
                        ordered_files.append(resolved_lib)
                    _scan_sv_file(resolved_lib)
                    made_progress = True
                else:
                    probed_missing.add(mod_name)
            if not made_progress:
                break
        for mod_name in sorted(m for m in instantiated if m not in mod_to_file):
            unresolved.append(
                UnresolvedItem(
                    kind="libdir",
                    name=mod_name,
                    reason=f"Module `{mod_name}` not found in local files or `-y` library directories.",
                )
            )

    slang_tops = _try_slang_tops(ordered_files, root)
    top_candidates = [
        m for m in mod_to_file if (slang_tops and m in slang_tops) or m not in instantiated
    ]

    tb_mods = [
        m
        for m in top_candidates
        if mod_has_tb_hints.get(m) or (mod_ports_empty.get(m) and mod_has_delay.get(m))
    ]
    rtl_mods = [m for m in mod_to_file if m not in tb_mods]

    tb_top: str | None = tb_mods[0] if tb_mods else None
    rtl_top: str | None = None
    if make_info and make_info.cocotb_toplevel and make_info.cocotb_toplevel in mod_to_file:
        rtl_top = make_info.cocotb_toplevel
    else:
        rtl_tops = [m for m in rtl_mods if m not in instantiated]
        rtl_top = rtl_tops[0] if rtl_tops else (rtl_mods[0] if rtl_mods else None)
    clock_guess = mod_clock.get(rtl_top) if rtl_top else None

    rtl_file_set = {mod_to_file[m] for m in rtl_mods if m in mod_to_file}
    tb_file_set = {mod_to_file[m] for m in tb_mods if m in mod_to_file}
    # Keep files that contain both RTL and TB modules in `rtl.sources`.
    tb_only_files = tb_file_set - rtl_file_set
    rtl_files_ordered = [f for f in pkg_files if f not in tb_only_files] + [
        f for f in ordered_files if f not in pkg_files and f not in tb_only_files
    ]
    tb_files_ordered = [f for f in ordered_files if f in tb_only_files]

    tb_cocotb = False
    if cocotb_files and not tb_files_ordered:
        tb_cocotb = True
        tb_files_ordered = list(cocotb_files)
        tb_top = None
    elif make_info and make_info.cocotb_module:
        cand_py = (root / f"{make_info.cocotb_module}.py").resolve()
        if cand_py.is_file() and cand_py not in tb_files_ordered:
            tb_cocotb = True
            tb_files_ordered.append(cand_py)

    includes: list[str] = []
    if filelist:
        for inc in filelist.incdirs:
            rel = _rel_posix(inc, root)
            if rel not in includes:
                includes.append(rel)
    if make_info:
        for inc_raw in make_info.include_dirs:
            cand = (root / inc_raw).resolve()
            if cand.is_dir():
                rel = _rel_posix(cand, root)
                if rel not in includes:
                    includes.append(rel)

    defines: dict[str, Any] = {}
    if filelist:
        defines.update(filelist.defines)
    if make_info:
        defines.update(make_info.defines)

    flows: dict[str, dict[str, Any]] = {}
    if tb_top and mod_has_delay.get(tb_top):
        flows["verilator"] = {"timing": True}

    lang = "sv" if any(f.suffix.lower() == ".sv" for f in ordered_files) else "verilog"

    return ImportCandidate(
        name=design_name,
        root_dir=root,
        design_file=design_file,
        language=lang,
        rtl_sources=tuple(_rel_posix(f, root) for f in rtl_files_ordered),
        rtl_top=rtl_top,
        rtl_defines=defines,
        rtl_includes=tuple(includes),
        rtl_clock_port=clock_guess,
        rtl_clock_inferred=bool(clock_guess),
        tb_sources=tuple(_rel_posix(f, root) for f in tb_files_ordered),
        tb_top=tb_top,
        tb_cocotb=tb_cocotb,
        flows=flows,
        provenance=tuple(provenance),
        unresolved=tuple(unresolved),
        warnings=tuple(warnings),
        incomplete=bool(unresolved),
    )


# ---------------------------------------------------------------------------
# VHDL
# ---------------------------------------------------------------------------

_VHDL_PKG_RE = re.compile(r"\bpackage\s+(?!body\b)([A-Za-z_][A-Za-z0-9_]*)\s+is\b", re.IGNORECASE)
_VHDL_ENTITY_RE = re.compile(r"\bentity\s+([A-Za-z_][A-Za-z0-9_]*)\s+is\b", re.IGNORECASE)
_VHDL_USE_WORK_RE = re.compile(r"\buse\s+work\.([A-Za-z_][A-Za-z0-9_]*)\.", re.IGNORECASE)
_VHDL_INST_RE = re.compile(r"\bentity\s+work\.([A-Za-z_][A-Za-z0-9_]*)\b", re.IGNORECASE)


def analyze_vhdl(
    design_dir: Path,
    *,
    design_name: str,
    design_file: str,
    local_files: Sequence[Path],
    filelist: FilelistInfo | None = None,
    make_info: StaticMakeInfo | None = None,
    cocotb_files: Sequence[Path] = (),
) -> ImportCandidate:
    """Analyze a VHDL design directory and topologically order packages before entities."""
    root = design_dir.resolve()
    provenance: list[Provenance] = []
    unresolved: list[UnresolvedItem] = []
    if filelist:
        provenance.extend(filelist.provenance)
        unresolved.extend(filelist.unresolved)
    if make_info:
        provenance.extend(make_info.provenance)
        unresolved.extend(make_info.unresolved)

    files = sorted(f.resolve() for f in local_files if f.suffix.lower() in (".vhd", ".vhdl"))
    pkg_to_file: dict[str, Path] = {}
    entity_to_file: dict[str, Path] = {}
    file_deps: dict[Path, set[str]] = defaultdict(set)
    instantiated: set[str] = set()
    tb_entities: list[str] = []
    vhdl_2008 = bool(make_info and make_info.vhdl_standard == "2008")
    clock_guess: str | None = None

    for f in files:
        raw = f.read_text(encoding="utf-8", errors="replace")
        clean = re.sub(r'--[^\n]*|/\*[\s\S]*?\*/|"(?:""|[^"\n])*"', " ", raw)
        if "std.env" in clean.lower() or re.search(r"\bprocess\s*\(\s*all\s*\)", clean, re.I):
            vhdl_2008 = True
        for m in _VHDL_PKG_RE.finditer(clean):
            pkg_to_file[m.group(1).lower()] = f
        for m in _VHDL_ENTITY_RE.finditer(clean):
            ent = m.group(1)
            entity_to_file[ent.lower()] = f
            is_tb = (
                ent.lower().startswith("tb_")
                or ent.lower().endswith("_tb")
                or "tb" in f.stem.lower()
                or (
                    "port" not in clean.lower()
                    and (
                        "std.env" in clean.lower()
                        or re.search(r"\bwait\s+for\b|\bassert\b", clean, re.I) is not None
                    )
                )
            )
            if is_tb:
                tb_entities.append(ent)
            if clock_guess is None:
                m_clk = re.search(r"\b(clk|clock|i_clk|clk_i)\s*:\s*in\s+std_logic\b", clean, re.I)
                if m_clk:
                    clock_guess = m_clk.group(1)
        for m in _VHDL_USE_WORK_RE.finditer(clean):
            file_deps[f].add(m.group(1).lower())
        for m in _VHDL_INST_RE.finditer(clean):
            inst = m.group(1).lower()
            instantiated.add(inst)
            file_deps[f].add(inst)

    # Topological order: packages and referenced entities before dependents.
    ordered: list[Path] = []
    visited: set[Path] = set()
    missing_vhdl_deps: set[str] = set()

    def _visit(path: Path) -> None:
        if path in visited:
            return
        visited.add(path)
        for dep_name in sorted(file_deps.get(path, ())):
            dep_file = pkg_to_file.get(dep_name) or entity_to_file.get(dep_name)
            if dep_file is None:
                if dep_name not in missing_vhdl_deps:
                    missing_vhdl_deps.add(dep_name)
                    unresolved.append(
                        UnresolvedItem(
                            kind="vhdl_unit",
                            name=dep_name,
                            reason=f"Referenced VHDL unit `work.{dep_name}` not found in local sources.",
                            source=_rel_posix(path, root),
                        )
                    )
            elif dep_file != path:
                _visit(dep_file)
        ordered.append(path)

    for f in files:
        _visit(f)

    rtl_entities = [e for e in entity_to_file if e not in {t.lower() for t in tb_entities}]
    rtl_entity_files = {entity_to_file[e] for e in rtl_entities}
    tb_set = {entity_to_file[e.lower()] for e in tb_entities if e.lower() in entity_to_file}
    # Retain files that contain both RTL and TB entities in `rtl_files`.
    tb_only_set = tb_set - rtl_entity_files
    rtl_files = [f for f in ordered if f not in tb_only_set]
    tb_files = [f for f in ordered if f in tb_only_set]
    rtl_tops = [e for e in rtl_entities if e not in instantiated]
    rtl_top = rtl_tops[0] if rtl_tops else (rtl_entities[0] if rtl_entities else None)
    tb_top = tb_entities[0] if tb_entities else None

    tb_cocotb = False
    if cocotb_files and not tb_files:
        tb_cocotb = True
        tb_files = list(cocotb_files)
        tb_top = None

    lang_settings: dict[str, Any] = {}
    if vhdl_2008:
        lang_settings["vhdl"] = {"standard": "2008"}
    elif make_info and make_info.vhdl_standard:
        lang_settings["vhdl"] = {"standard": make_info.vhdl_standard}

    return ImportCandidate(
        name=design_name,
        root_dir=root,
        design_file=design_file,
        language="vhdl",
        rtl_sources=tuple(_rel_posix(f, root) for f in rtl_files),
        rtl_top=rtl_top,
        rtl_clock_port=clock_guess,
        rtl_clock_inferred=bool(clock_guess),
        tb_sources=tuple(_rel_posix(f, root) for f in tb_files),
        tb_top=tb_top,
        tb_cocotb=tb_cocotb,
        language_settings=lang_settings,
        provenance=tuple(provenance),
        unresolved=tuple(unresolved),
        incomplete=bool(unresolved),
    )
