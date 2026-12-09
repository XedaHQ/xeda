"""Lightweight tool adapters for `xeda lint`.

Each adapter reuses Xeda's loaded `Design` model and tool PATH resolution, runs the linter
directly in an isolated temporary directory, parses errors and warnings into structured
`Diagnostic` records, and resolves every file path relative to the caller's working directory
so IDE terminals make diagnostics clickable.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import tempfile
import time
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import TYPE_CHECKING, Any

from .types import Diagnostic, LintOutcome, LintResult, Severity

if TYPE_CHECKING:
    from ..design import Design
    from ..local_settings import LocalSettings

__all__ = [
    "LINT_TOOLS",
    "lint_design",
    "parse_bsc_diagnostics",
    "parse_ghdl_diagnostics",
    "parse_nvc_diagnostics",
    "parse_slang_diagnostics",
    "parse_verilator_diagnostics",
    "select_lint_tool",
]

LINT_TOOLS = ("bsc", "verilator", "slang", "nvc", "ghdl")

_ANSI_RE = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")
_SV_COMMENT_OR_STR_RE = re.compile(r'"(?:\\.|[^"\\])*"|//[^\n]*|/\*[\s\S]*?\*/')
_BH_COMMENT_OR_STR_RE = re.compile(r'"(?:\\.|[^"\\])*"|--[^\n]*|\{-(?!#)[\s\S]*?-\}')
_VHDL_COMMENT_OR_STR_RE = re.compile(r'"(?:""|[^"])*"|--[^\n]*')


def _strip_ansi(text: str) -> str:
    return _ANSI_RE.sub("", text)


def _sv_declares_module(sources: Sequence[Path], top: str) -> bool:
    """Return True when any file in `sources` declares module `top` outside comments and strings."""
    pat = re.compile(rf"\b(?:module|macromodule)\s+(?:automatic\s+|static\s+)?{re.escape(top)}\b")
    for src in sources:
        try:
            text = src.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        if pat.search(_SV_COMMENT_OR_STR_RE.sub(" ", text)):
            return True
    return False


def _bsc_declares_module(sources: Sequence[Any], top: str) -> bool:
    """Return True when any Bluespec source in `sources` declares top module `top`."""
    bsv_pat = re.compile(rf"\bmodule\s+(?:\[[^\]]*\]\s+)?{re.escape(top)}\b")
    bh_pat = re.compile(
        rf"(?:\{{-#\s*verilog\s+{re.escape(top)}\b|^\s*{re.escape(top)}\b\s*(?:::|=|\w))",
        re.MULTILINE,
    )
    for src in sources:
        src_file = getattr(src, "file", None)
        if src_file is None:
            continue
        try:
            text = src_file.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        if src_file.suffix == ".bs":
            if bh_pat.search(_BH_COMMENT_OR_STR_RE.sub(" ", text)):
                return True
        elif bsv_pat.search(_SV_COMMENT_OR_STR_RE.sub(" ", text)):
            return True
    return False


def _vhdl_declares_entity(sources: Sequence[Path], top: str) -> bool:
    """Return True when any VHDL file in `sources` declares entity `top`."""
    pat = re.compile(rf"\bentity\s+{re.escape(top)}\s+is\b", re.IGNORECASE)
    for src in sources:
        try:
            text = src.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        if pat.search(_VHDL_COMMENT_OR_STR_RE.sub(" ", text)):
            return True
    return False


def _caller_path(
    raw: str | None, *, base_dir: Path, cwd: Path, path_map: Mapping[str, Path] | None = None
) -> str | None:
    """Resolve tool-reported path `raw` against `path_map` or `base_dir`, then format for `cwd`."""
    if not raw:
        return None
    cleaned = re.sub(r"/{2,}", "/", raw.strip())
    resolved: Path | None = None
    if path_map:
        resolved = _lookup_staged_path(cleaned, path_map)
    if resolved is None:
        candidate = Path(cleaned)
        if not candidate.is_absolute():
            candidate = base_dir / candidate
        try:
            resolved = candidate.resolve()
        except OSError:
            return cleaned
    try:
        return str(resolved.relative_to(cwd))
    except ValueError:
        rel = os.path.relpath(resolved, cwd)
        return rel if not rel.startswith("../../../") else str(resolved)


def _lookup_staged_path(name: str, path_map: Mapping[str, Path]) -> Path | None:
    """Resolve a staged BSC path (`bsc_sources/Foo.bs` or `bsc_search/0/Bar.bs`) to real Path."""
    candidates = [name]
    idx = name.find("/")
    while idx != -1:
        candidates.append(name[idx + 1 :])
        idx = name.find("/", idx + 1)
    for cand in candidates:
        if cand in path_map:
            return path_map[cand]
        folder = cand
        while "/" in folder:
            folder, _, rest = folder.rpartition("/")
            if folder in path_map:
                return (path_map[folder] / cand[len(folder) + 1 :]).resolve()
    return None


def _tool_env(local: LocalSettings | None, *, need_tool: str | None = None) -> dict[str, str]:
    """Assemble PATH honoring private `path:` entries and the installed OSS CAD Suite."""
    env = dict(os.environ)
    extra_dirs: list[str] = []
    if local is not None:
        for entry in local.path:
            extra_dirs.append(str(entry))
        if local.env:
            env.update({k: str(v) for k, v in local.env.items()})
    if extra_dirs:
        existing = env.get("PATH", "")
        env["PATH"] = (
            os.pathsep.join([*extra_dirs, existing]) if existing else os.pathsep.join(extra_dirs)
        )
    # Only scan the tool store when private settings pin a suite or the tool is not yet on PATH.
    has_tool_pin = bool(local is not None and local.tools)
    if has_tool_pin or need_tool is None or shutil.which(need_tool, path=env.get("PATH")) is None:
        from ..tool_store import ToolNotInstalled, launch_selection

        try:
            tools_cfg = local.tools if local is not None else {}
            selected = launch_selection(env, tools_cfg)
            if selected is not None:
                suite_bin = str(selected.bin)
                existing = env.get("PATH", "")
                if extra_dirs:
                    # Keep private `path:` entries ahead of the installed suite.
                    base_path = env.get("PATH", "")
                    prefix = os.pathsep.join(extra_dirs)
                    rest = (
                        base_path[len(prefix) :].lstrip(os.pathsep)
                        if base_path.startswith(prefix)
                        else base_path
                    )
                    env["PATH"] = os.pathsep.join(p for p in (prefix, suite_bin, rest) if p)
                else:
                    env["PATH"] = f"{suite_bin}{os.pathsep}{existing}" if existing else suite_bin
        except ToolNotInstalled:
            if has_tool_pin:
                raise
        except Exception:
            pass
    return env


def _which(program: str, env: Mapping[str, str]) -> str | None:
    found = shutil.which(program, path=env.get("PATH"))
    return os.path.abspath(found) if found is not None else None


def _design_language_set(design: Design, *, include_tb: bool) -> set[str]:
    from ..design import LANGUAGE_TYPES, SourceType

    langs: set[str] = set()
    parts = (design.rtl, design.tb) if include_tb else (design.rtl,)
    for part in parts:
        for src in part.sources:
            if isinstance(src.type, SourceType) and src.type in LANGUAGE_TYPES:
                langs.add(src.type.name)
    return langs


def _pick_vhdl_tool(design: Design, env_map: Mapping[str, str]) -> str:
    vhdl_cfg = design.language.get("vhdl")
    std_raw = vhdl_cfg.get("standard") if isinstance(vhdl_cfg, Mapping) else None
    if str(std_raw or "") in ("87", "1987"):
        return "ghdl"
    if _which("nvc", env_map):
        return "nvc"
    if _which("ghdl", env_map):
        return "ghdl"
    return "nvc"


def _auto_lint_tools(
    design: Design, *, include_tb: bool, env_map: Mapping[str, str]
) -> tuple[list[str], list[str]]:
    langs = _design_language_set(design, include_tb=include_tb)
    tools: list[str] = []
    if "Bluespec" in langs:
        tools.append("bsc")
    if "SystemVerilog" in langs or "Verilog" in langs:
        sv_tool = (
            "verilator" if _which("verilator", env_map) or not _which("slang", env_map) else "slang"
        )
        tools.append(sv_tool)
    if "Vhdl" in langs:
        tools.append(_pick_vhdl_tool(design, env_map))
    unsupported = sorted(langs - {"Bluespec", "SystemVerilog", "Verilog", "Vhdl"})
    return tools, unsupported


def select_lint_tool(
    design: Design,
    *,
    requested: str = "auto",
    include_tb: bool = False,
    env: Mapping[str, str] | None = None,
) -> tuple[str | None, str | None]:
    """Select the lint tool (or `+`-joined tool set) for `design`, returning `(tool_name, skip_reason)`."""
    if requested != "auto":
        return requested, None
    langs = _design_language_set(design, include_tb=include_tb)
    if not langs:
        return None, "design has no HDL sources to lint"
    env_map = env if env is not None else os.environ
    tools, unsupported = _auto_lint_tools(design, include_tb=include_tb, env_map=env_map)
    if tools:
        return "+".join(tools), None
    return None, f"no lint adapter for languages: {', '.join(unsupported or sorted(langs))}"


# --------------------------------------------------------------------------- Diagnostic parsers

_BSC_HEADER_RE = re.compile(
    r'^(Error|Warning):\s+"([^"]+)",\s+line\s+(\d+),\s+column\s+(\d+):\s*(?:\(([A-Z]\d{4})\))?\s*(.*)$'
)
_BSC_NO_POS_RE = re.compile(
    r"^(Error|Warning):\s+(?:Command line:\s*)?(?:\(([A-Z]\d{4})\))?\s*(.*)$"
)
_CPP_DIAG_RE = re.compile(
    r"^([^\s:][^:]*):(\d+):(?:(\d+):)?\s*(?:fatal\s+)?(error|warning|note):\s*(.*)$",
    re.IGNORECASE,
)


def parse_bsc_diagnostics(
    output: str,
    *,
    base_dir: Path,
    cwd: Path,
    path_map: Mapping[str, Path] | None = None,
) -> tuple[list[Diagnostic], str]:
    """Parse `bsc` errors, warnings, and C preprocessor messages into `Diagnostic` objects."""
    diags: list[Diagnostic] = []
    unparsed: list[str] = []
    lines = _strip_ansi(output).splitlines()
    i = 0
    while i < len(lines):
        raw = lines[i]
        stripped = raw.strip()
        if not stripped:
            i += 1
            continue
        m = _BSC_HEADER_RE.match(stripped)
        if m:
            sev: Severity = "error" if m.group(1) == "Error" else "warning"
            raw_path = m.group(2)
            line_no = int(m.group(3))
            col_no = int(m.group(4))
            code = m.group(5)
            head_msg = m.group(6).strip()
            body: list[str] = []
            i += 1
            while i < len(lines):
                nxt = lines[i]
                if nxt and nxt[0].isspace():
                    body.append(nxt.strip())
                    i += 1
                else:
                    break
            if head_msg:
                msg = head_msg
                details = tuple(body)
            elif body:
                msg = body[0]
                details = tuple(body[1:])
            else:
                msg = "bsc diagnostic"
                details = ()
            diags.append(
                Diagnostic(
                    path=_caller_path(raw_path, base_dir=base_dir, cwd=cwd, path_map=path_map),
                    line=line_no,
                    column=col_no,
                    severity=sev,
                    code=code,
                    message=msg,
                    tool="bsc",
                    details=details,
                )
            )
            continue
        m_nopos = _BSC_NO_POS_RE.match(stripped)
        if m_nopos:
            sev = "error" if m_nopos.group(1) == "Error" else "warning"
            code = m_nopos.group(2)
            head_msg = m_nopos.group(3).strip()
            body = []
            i += 1
            while i < len(lines):
                nxt = lines[i]
                if nxt and nxt[0].isspace():
                    body.append(nxt.strip())
                    i += 1
                else:
                    break
            msg = head_msg or (body[0] if body else "bsc diagnostic")
            details = tuple(body) if head_msg else tuple(body[1:])
            diags.append(
                Diagnostic(
                    path=None,
                    line=None,
                    column=None,
                    severity=sev,
                    code=code,
                    message=msg,
                    tool="bsc",
                    details=details,
                )
            )
            continue
        m_cpp = _CPP_DIAG_RE.match(stripped)
        if m_cpp:
            sev_word = m_cpp.group(4).lower()
            sev = (
                "error" if sev_word == "error" else ("warning" if sev_word == "warning" else "info")
            )
            diags.append(
                Diagnostic(
                    path=_caller_path(
                        m_cpp.group(1), base_dir=base_dir, cwd=cwd, path_map=path_map
                    ),
                    line=int(m_cpp.group(2)),
                    column=int(m_cpp.group(3)) if m_cpp.group(3) else None,
                    severity=sev,
                    code=None,
                    message=m_cpp.group(5).strip(),
                    tool="bsc",
                )
            )
            i += 1
            continue
        if not stripped.startswith(
            (
                "checking package dependencies",
                "compiling ",
                "recompiling ",
                "code generation for ",
                "Elaborated module file created:",
                "Verilog file created:",
                "Use file created:",
                "Schedule dump file created:",
                "All packages are up to date.",
            )
        ):
            unparsed.append(raw)
        i += 1
    return diags, "\n".join(unparsed).strip()


_VERILATOR_RE = re.compile(
    r"^%(Error|Warning)(?:-([A-Z0-9_]+))?:\s+(?:([^:\s][^:]*):(\d+):(?:(\d+):)?\s*)?(.*)$"
)


def parse_verilator_diagnostics(
    output: str, *, base_dir: Path, cwd: Path
) -> tuple[list[Diagnostic], str]:
    """Parse `verilator --lint-only` output into `Diagnostic` objects."""
    diags: list[Diagnostic] = []
    unparsed: list[str] = []
    for raw in _strip_ansi(output).splitlines():
        stripped = raw.strip()
        if not stripped or stripped.startswith("%Error: Exiting due to"):
            continue
        m = _VERILATOR_RE.match(stripped)
        if m:
            sev: Severity = "error" if m.group(1) == "Error" else "warning"
            diags.append(
                Diagnostic(
                    path=(
                        _caller_path(m.group(3), base_dir=base_dir, cwd=cwd) if m.group(3) else None
                    ),
                    line=int(m.group(4)) if m.group(4) else None,
                    column=int(m.group(5)) if m.group(5) else None,
                    severity=sev,
                    code=m.group(2),
                    message=m.group(6).strip(),
                    tool="verilator",
                )
            )
        elif not raw[0:1].isspace() and not stripped.startswith("..."):
            unparsed.append(raw)
    return diags, "\n".join(unparsed).strip()


_SLANG_RE = re.compile(
    r"^([^:\s][^:]*):(\d+):(\d+):\s+(error|warning|note):\s+(.*?)(?:\s+\[-W([^\]]+)\])?$"
)


def parse_slang_diagnostics(
    output: str, *, base_dir: Path, cwd: Path
) -> tuple[list[Diagnostic], str]:
    """Parse `slang` diagnostics into `Diagnostic` objects."""
    diags: list[Diagnostic] = []
    unparsed: list[str] = []
    for raw in _strip_ansi(output).splitlines():
        stripped = raw.strip()
        if (
            not stripped
            or stripped.startswith("Build succeeded:")
            or stripped.startswith("Build failed:")
        ):
            continue
        m = _SLANG_RE.match(stripped)
        if m:
            sev_text = m.group(4).lower()
            sev: Severity = (
                "error" if sev_text == "error" else ("warning" if sev_text == "warning" else "info")
            )
            diags.append(
                Diagnostic(
                    path=_caller_path(m.group(1), base_dir=base_dir, cwd=cwd),
                    line=int(m.group(2)),
                    column=int(m.group(3)),
                    severity=sev,
                    code=m.group(6),
                    message=m.group(5).strip(),
                    tool="slang",
                )
            )
        elif not raw[0:1].isspace() and not stripped.startswith("^"):
            unparsed.append(raw)
    return diags, "\n".join(unparsed).strip()


_GHDL_RE = re.compile(
    r"^([^:\s][^:]*):(\d+):(\d+):\s*(?:(warning|error|note):\s*)?(.*)$", re.IGNORECASE
)


def parse_ghdl_diagnostics(
    output: str, *, base_dir: Path, cwd: Path
) -> tuple[list[Diagnostic], str]:
    """Parse `ghdl -a` diagnostics into `Diagnostic` objects."""
    diags: list[Diagnostic] = []
    unparsed: list[str] = []
    for raw in _strip_ansi(output).splitlines():
        stripped = raw.strip()
        if not stripped:
            continue
        m = _GHDL_RE.match(stripped)
        if m:
            word = (m.group(4) or "error").lower()
            sev: Severity = (
                "warning" if word == "warning" else ("info" if word == "note" else "error")
            )
            diags.append(
                Diagnostic(
                    path=_caller_path(m.group(1), base_dir=base_dir, cwd=cwd),
                    line=int(m.group(2)),
                    column=int(m.group(3)),
                    severity=sev,
                    code=None,
                    message=m.group(5).strip(),
                    tool="ghdl",
                )
            )
        else:
            unparsed.append(raw)
    return diags, "\n".join(unparsed).strip()


_NVC_HEADER_RE = re.compile(r"^\*\*\s+(Error|Warning|Note):\s+(.*)$")
_NVC_LOC_RE = re.compile(r"^\s*>\s+(.+?):(\d+)\s*$")


def parse_nvc_diagnostics(
    output: str, *, base_dir: Path, cwd: Path
) -> tuple[list[Diagnostic], str]:
    """Parse `nvc -a` diagnostics into `Diagnostic` objects."""
    diags: list[Diagnostic] = []
    unparsed: list[str] = []
    lines = _strip_ansi(output).splitlines()
    i = 0
    while i < len(lines):
        stripped = lines[i].strip()
        m = _NVC_HEADER_RE.match(stripped)
        if m:
            word = m.group(1).lower()
            sev: Severity = (
                "error" if word == "error" else ("warning" if word == "warning" else "info")
            )
            msg = m.group(2).strip()
            path_val: str | None = None
            line_no: int | None = None
            if i + 1 < len(lines):
                loc = _NVC_LOC_RE.match(lines[i + 1])
                if loc:
                    path_val = _caller_path(loc.group(1), base_dir=base_dir, cwd=cwd)
                    line_no = int(loc.group(2))
                    i += 1
            diags.append(
                Diagnostic(
                    path=path_val,
                    line=line_no,
                    column=None,
                    severity=sev,
                    code=None,
                    message=msg,
                    tool="nvc",
                )
            )
        elif stripped and not stripped.startswith(("|", ">")):
            unparsed.append(lines[i])
        i += 1
    return diags, "\n".join(unparsed).strip()


# --------------------------------------------------------------------------- Tool runners


def _flow_table(design: Design, *names: str, local: LocalSettings | None = None) -> dict[str, Any]:
    """Merge selected flow settings from project layer, `design.flows`, and `local`."""
    merged: dict[str, Any] = {}
    layers: list[Mapping[str, Any]] = []
    project_layer = getattr(design, "_project_layer", None)
    if isinstance(project_layer, Mapping):
        layers.append(project_layer)
    if isinstance(design.flows, Mapping):
        layers.append(design.flows)
    if local is not None:
        for attr in ("user", "project"):
            layer = getattr(local, attr, None)
            if isinstance(layer, Mapping):
                layers.append(layer)
    for layer in layers:
        for name in names:
            table = layer.get(name)
            if isinstance(table, Mapping):
                merged.update(table)
    return merged


def _bsc_macro_flags(macros: Mapping[str, Any], *, cpp: bool) -> list[str]:
    flags: list[str] = []
    for key, value in macros.items():
        if value is False:
            continue
        if value is None or value is True:
            flags += ["-D", str(key)]
            if cpp:
                flags += ["-Xcpp", f"-D{key}"]
        else:
            flags += ["-D", f"{key}={value}"]
            if cpp:
                flags += ["-Xcpp", f"-D{key}={value}"]
    return flags


def _lint_bsc(
    design: Design,
    *,
    include_tb: bool,
    werror: bool,
    cwd: Path,
    env: dict[str, str],
    local: LocalSettings | None = None,
) -> LintResult:
    from ..design import SourceType

    t0 = time.perf_counter()
    exe = _which("bsc", env)
    if exe is None:
        return LintResult(
            design_name=design.name,
            target=design.target,
            tool="bsc",
            outcome="failed",
            diagnostics=(),
            elapsed_s=time.perf_counter() - t0,
            error="Executable 'bsc' not found on PATH.",
        )

    bsc_cfg = (
        _flow_table(design, "bsc", "bsc_sim", local=local)
        if include_tb
        else _flow_table(design, "bsc", local=local)
    )
    if not bsc_cfg and not include_tb:
        # Pick up `cpp` or `search_paths` declared under `bsc_sim` when `bsc` is absent.
        bsc_cfg = _flow_table(design, "bsc_sim", local=local)

    bs_types = {SourceType.Bluespec, SourceType.BluespecHeader}
    cpp_enabled = bool(bsc_cfg.get("cpp", False))
    if cpp_enabled:
        bs_types.add(SourceType.CHeader)

    parts = (design.rtl, design.tb) if include_tb else (design.rtl,)
    sources = [src for part in parts for src in part.sources if src.type in bs_types]
    compile_sources = [src for src in sources if src.type is SourceType.Bluespec]
    if not compile_sources:
        return LintResult(
            design_name=design.name,
            target=design.target,
            tool="bsc",
            outcome="skipped",
            diagnostics=(),
            elapsed_s=time.perf_counter() - t0,
            error="No Bluespec sources to lint.",
        )

    macros: dict[str, Any] = dict(design.rtl.defines)
    macros.update(design.rtl.parameters)
    if include_tb:
        macros.update(design.tb.defines)
        macros.update(design.tb.parameters)

    raw_top: str | None
    if include_tb and design.tb.top:
        raw_top = design.tb.top[0]
    else:
        raw_top = design.rtl.top
    multi_lang = len(_design_language_set(design, include_tb=include_tb)) > 1
    top_mod = (
        raw_top
        if (raw_top and (not multi_lang or _bsc_declares_module(sources, raw_top)))
        else None
    )

    with tempfile.TemporaryDirectory(prefix="xeda-lint-bsc-") as tmp:
        tmp_path = Path(tmp)
        stage_src = tmp_path / "bsc_sources"
        bobjs = tmp_path / "bobjs"
        sim_dir = tmp_path / "sim_build"
        stage_src.mkdir()
        bobjs.mkdir()
        sim_dir.mkdir()

        path_map: dict[str, Path] = {}
        listed_stems: set[str] = set()
        for src in sources:
            if src.file is None:
                return LintResult(
                    design_name=design.name,
                    target=design.target,
                    tool="bsc",
                    outcome="failed",
                    diagnostics=(),
                    elapsed_s=time.perf_counter() - t0,
                    error="Design has unlocated generated sources; run the generator flow first.",
                )
            real = src.file.resolve()
            link = stage_src / real.name
            if link.exists():
                existing = path_map.get(f"bsc_sources/{real.name}")
                if existing is not None and existing != real:
                    return LintResult(
                        design_name=design.name,
                        target=design.target,
                        tool="bsc",
                        outcome="failed",
                        diagnostics=(),
                        elapsed_s=time.perf_counter() - t0,
                        error=f"Duplicate Bluespec source filename {real.name!r}: {existing} and {real}",
                    )
            else:
                os.symlink(real, link)
            path_map[f"bsc_sources/{real.name}"] = real
            if src.type is SourceType.Bluespec:
                listed_stems.add(real.stem)

        search_entries = ["bsc_sources"]
        raw_search = bsc_cfg.get("search_paths") or []
        for idx, raw_dir in enumerate(raw_search):
            folder = Path(raw_dir)
            if not folder.is_absolute():
                folder = (design.root / folder).resolve()
            if not folder.is_dir():
                return LintResult(
                    design_name=design.name,
                    target=design.target,
                    tool="bsc",
                    outcome="failed",
                    diagnostics=(),
                    elapsed_s=time.perf_counter() - t0,
                    error=f"Bluespec search_paths directory does not exist: {folder}",
                )
            staged_dir = tmp_path / "bsc_search" / str(idx)
            staged_dir.mkdir(parents=True)
            path_map[f"bsc_search/{idx}"] = folder
            stems_with_src = {
                p.stem for p in folder.iterdir() if p.is_file() and p.suffix in (".bsv", ".bs")
            }
            for item in folder.iterdir():
                if item.suffix == ".bo" and item.stem in stems_with_src:
                    continue
                if item.suffix in (".bsv", ".bs", ".bo") and item.stem in listed_stems:
                    continue
                os.symlink(item, staged_dir / item.name)
            search_entries.append(f"bsc_search/{idx}")

        for lib in bsc_cfg.get("installed_libraries") or []:
            search_entries.append(f"%/Libraries/{lib}")
        search_entries.append("%/Libraries")

        cmd = [
            exe,
            "-u",
            "-sim" if include_tb else "-verilog",
            "-bdir",
            "bobjs",
            "-info-dir",
            "bobjs",
            *(["-simdir", "sim_build"] if include_tb else ["-vdir", "sim_build"]),
            "-p",
            ":".join(search_entries),
            "-no-show-timestamps",
            "-show-range-conflict",
        ]
        if cpp_enabled:
            cmd.append("-cpp")
            for flag in bsc_cfg.get("cpp_flags") or []:
                cmd += ["-Xcpp", str(flag)]
        if bsc_cfg.get("warn_action_shadowing", True):
            cmd.append("-warn-action-shadowing")
        else:
            cmd.append("-no-warn-action-shadowing")
        if bsc_cfg.get("warn_method_urgency", True):
            cmd.append("-warn-method-urgency")
        else:
            cmd.append("-no-warn-method-urgency")
        if bsc_cfg.get("warn_undetermined_predicate", True):
            cmd.append("-warn-undet-predicate")
        else:
            cmd.append("-no-warn-undet-predicate")
        if bsc_cfg.get("suppress_warnings"):
            cmd += ["-suppress-warnings", ":".join(str(t) for t in bsc_cfg["suppress_warnings"])]
        if bsc_cfg.get("promote_warnings"):
            cmd += ["-promote-warnings", ":".join(str(t) for t in bsc_cfg["promote_warnings"])]
        if bsc_cfg.get("haskell_runtime_flags"):
            cmd += ["+RTS", *[str(f) for f in bsc_cfg["haskell_runtime_flags"]], "-RTS"]
        cmd += _bsc_macro_flags(macros, cpp=cpp_enabled)
        for extra in bsc_cfg.get("extra_flags") or []:
            cmd.append(str(extra))

        run_env = {**env, "BSC_OPTIONS": ""}
        all_diags: list[Diagnostic] = []
        all_unparsed: list[str] = []
        returncode = 0
        for idx, src in enumerate(compile_sources):
            is_last = idx == len(compile_sources) - 1
            step_cmd = list(cmd)
            if is_last and top_mod:
                step_cmd += ["-g", top_mod]
            step_cmd.append(f"bsc_sources/{src.file.resolve().name}")
            try:
                proc = subprocess.run(
                    step_cmd,
                    cwd=str(tmp_path),
                    env=run_env,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT,
                    text=True,
                    check=False,
                )
            except OSError as exc:
                return LintResult(
                    design_name=design.name,
                    target=design.target,
                    tool="bsc",
                    outcome="failed",
                    diagnostics=tuple(all_diags),
                    elapsed_s=time.perf_counter() - t0,
                    error=f"Failed to start bsc: {exc}",
                )
            step_diags, step_unparsed = parse_bsc_diagnostics(
                proc.stdout, base_dir=tmp_path, cwd=cwd, path_map=path_map
            )
            all_diags.extend(step_diags)
            if step_unparsed:
                all_unparsed.append(step_unparsed)
            if proc.returncode != 0:
                returncode = proc.returncode
                break
        diags = all_diags
        unparsed = "\n".join(all_unparsed)

    elapsed = time.perf_counter() - t0
    has_err = returncode != 0 or any(d.severity == "error" for d in diags)
    has_warn = any(d.severity == "warning" for d in diags)
    outcome: LintOutcome = "failed" if (has_err or (werror and has_warn)) else "passed"
    err_msg = (
        f"bsc exited with status {returncode}"
        if returncode != 0 and not any(d.severity == "error" for d in diags)
        else None
    )
    return LintResult(
        design_name=design.name,
        target=design.target,
        tool="bsc",
        outcome=outcome,
        diagnostics=tuple(diags),
        elapsed_s=elapsed,
        error=err_msg,
        unparsed_output=unparsed,
    )


def _has_unlocated_sources(design: Design, types: set[Any], *, include_tb: bool) -> bool:
    parts = (design.rtl, design.tb) if include_tb else (design.rtl,)
    return any(src.file is None and src.type in types for part in parts for src in part.sources)


def _sv_sources(design: Design, *, include_tb: bool) -> list[Path]:
    from ..design import SourceType

    sv_types = {SourceType.Verilog, SourceType.SystemVerilog}
    parts = (design.rtl, design.tb) if include_tb else (design.rtl,)
    return [
        src.file.resolve()
        for part in parts
        for src in part.sources
        if src.file is not None and src.type in sv_types
    ]


def _sv_include_dirs(
    design: Design, flow_cfg: Mapping[str, Any], *, include_tb: bool
) -> list[Path]:
    from ..design import SourceType

    hdr_types = {SourceType.VerilogHeader, SourceType.SVHeader}
    dirs: list[Path] = []
    seen: set[Path] = set()
    parts = (design.rtl, design.tb) if include_tb else (design.rtl,)
    for part in parts:
        for src in part.sources:
            if src.file is not None and src.type in hdr_types:
                parent = src.file.resolve().parent
                if parent not in seen:
                    seen.add(parent)
                    dirs.append(parent)
    for raw in flow_cfg.get("include_dirs") or []:
        p = Path(raw)
        if not p.is_absolute():
            p = (design.root / p).resolve()
        if p not in seen:
            seen.add(p)
            dirs.append(p)
    return dirs


def _sv_effective_top(design: Design, sources: Sequence[Path], *, include_tb: bool) -> str | None:
    """Return the top module name for Verilator/Slang, omitting foreign-language tops."""
    from ..design import SourceType

    linting_tb_top = bool(include_tb and design.tb.top)
    raw_top = design.tb.top[0] if linting_tb_top else design.rtl.top
    if not raw_top:
        return None
    foreign_langs = _design_language_set(design, include_tb=include_tb) - {
        "Verilog",
        "SystemVerilog",
    }
    if not foreign_langs:
        return raw_top

    parts = (design.rtl, design.tb) if include_tb else (design.rtl,)
    hdr_types = {SourceType.VerilogHeader, SourceType.SVHeader}
    sv_check_paths = [
        *sources,
        *(
            src.file.resolve()
            for part in parts
            for src in part.sources
            if src.file is not None and src.type in hdr_types
        ),
    ]
    if _sv_declares_module(sv_check_paths, raw_top):
        return raw_top
    if "Bluespec" in foreign_langs:
        bsc_sources = [
            src
            for part in parts
            for src in part.sources
            if src.type in {SourceType.Bluespec, SourceType.BluespecHeader}
        ]
        if _bsc_declares_module(bsc_sources, raw_top):
            return None
    if "Vhdl" in foreign_langs and _vhdl_declares_entity(
        _vhdl_sources(design, include_tb=include_tb), raw_top
    ):
        return None
    return raw_top


def _lint_verilator(
    design: Design,
    *,
    include_tb: bool,
    werror: bool,
    cwd: Path,
    env: dict[str, str],
    local: LocalSettings | None = None,
) -> LintResult:
    t0 = time.perf_counter()
    exe = _which("verilator", env)
    if exe is None:
        return LintResult(
            design_name=design.name,
            target=design.target,
            tool="verilator",
            outcome="failed",
            diagnostics=(),
            elapsed_s=time.perf_counter() - t0,
            error="Executable 'verilator' not found on PATH.",
        )
    from ..design import SourceType

    if _has_unlocated_sources(
        design,
        {
            SourceType.Verilog,
            SourceType.SystemVerilog,
            SourceType.VerilogHeader,
            SourceType.SVHeader,
        },
        include_tb=include_tb,
    ):
        return LintResult(
            design_name=design.name,
            target=design.target,
            tool="verilator",
            outcome="failed",
            diagnostics=(),
            elapsed_s=time.perf_counter() - t0,
            error="Design has unlocated generated sources; run the generator flow first.",
        )
    sources = _sv_sources(design, include_tb=include_tb)
    if not sources:
        return LintResult(
            design_name=design.name,
            target=design.target,
            tool="verilator",
            outcome="skipped",
            diagnostics=(),
            elapsed_s=time.perf_counter() - t0,
            error="No Verilog/SystemVerilog sources to lint.",
        )
    cfg = _flow_table(design, "verilator", local=local)
    raw_warn = (
        cfg["warn_flags"] if "warn_flags" in cfg and cfg["warn_flags"] is not None else ["-Wall"]
    )
    warn_flags = [str(f) for f in raw_warn]
    cmd = [exe, "--lint-only", *warn_flags]
    timing_cfg = cfg.get("timing")
    if timing_cfg is True or (timing_cfg is None and include_tb):
        cmd.append("--timing")
    elif timing_cfg is False:
        cmd.append("--no-timing")
    if not (werror or cfg.get("warnings_fatal", False)):
        cmd.append("-Wno-fatal")
    top = _sv_effective_top(design, sources, include_tb=include_tb)
    if top:
        cmd += ["--top-module", top]
    for inc in _sv_include_dirs(design, cfg, include_tb=include_tb):
        cmd.append(f"-I{inc}")
    defines: dict[str, Any] = dict(design.rtl.defines)
    if include_tb:
        defines.update(design.tb.defines)
    for key, val in defines.items():
        cmd.append(f"-D{key}" if val is None else f"-D{key}={val}")
    if top is not None and top == design.rtl.top:
        params: dict[str, Any] = (
            {**design.rtl.parameters, **design.tb.parameters}
            if include_tb
            else dict(design.rtl.parameters)
        )
    else:
        params = dict(design.tb.parameters) if (include_tb and top is not None) else {}
    for key, val in params.items():
        cmd.append(f"-G{key}={val}")
    cmd.extend(str(s) for s in sources)

    with tempfile.TemporaryDirectory(prefix="xeda-lint-verilator-") as tmp:
        tmp_path = Path(tmp)
        try:
            proc = subprocess.run(
                cmd,
                cwd=str(tmp_path),
                env=env,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                check=False,
            )
        except OSError as exc:
            return LintResult(
                design_name=design.name,
                target=design.target,
                tool="verilator",
                outcome="failed",
                diagnostics=(),
                elapsed_s=time.perf_counter() - t0,
                error=f"Failed to start verilator: {exc}",
            )
        diags, unparsed = parse_verilator_diagnostics(proc.stdout, base_dir=tmp_path, cwd=cwd)

    elapsed = time.perf_counter() - t0
    has_err = proc.returncode != 0 or any(d.severity == "error" for d in diags)
    has_warn = any(d.severity == "warning" for d in diags)
    outcome: LintOutcome = "failed" if (has_err or (werror and has_warn)) else "passed"
    return LintResult(
        design_name=design.name,
        target=design.target,
        tool="verilator",
        outcome=outcome,
        diagnostics=tuple(diags),
        elapsed_s=elapsed,
        error=(
            f"verilator exited with status {proc.returncode}"
            if proc.returncode != 0 and not any(d.severity == "error" for d in diags)
            else None
        ),
        unparsed_output=unparsed,
    )


def _lint_slang(
    design: Design,
    *,
    include_tb: bool,
    werror: bool,
    cwd: Path,
    env: dict[str, str],
    local: LocalSettings | None = None,
) -> LintResult:
    t0 = time.perf_counter()
    exe = _which("slang", env)
    if exe is None:
        return LintResult(
            design_name=design.name,
            target=design.target,
            tool="slang",
            outcome="failed",
            diagnostics=(),
            elapsed_s=time.perf_counter() - t0,
            error="Executable 'slang' not found on PATH.",
        )
    from ..design import SourceType

    if _has_unlocated_sources(
        design,
        {
            SourceType.Verilog,
            SourceType.SystemVerilog,
            SourceType.VerilogHeader,
            SourceType.SVHeader,
        },
        include_tb=include_tb,
    ):
        return LintResult(
            design_name=design.name,
            target=design.target,
            tool="slang",
            outcome="failed",
            diagnostics=(),
            elapsed_s=time.perf_counter() - t0,
            error="Design has unlocated generated sources; run the generator flow first.",
        )
    sources = _sv_sources(design, include_tb=include_tb)
    if not sources:
        return LintResult(
            design_name=design.name,
            target=design.target,
            tool="slang",
            outcome="skipped",
            diagnostics=(),
            elapsed_s=time.perf_counter() - t0,
            error="No Verilog/SystemVerilog sources to lint.",
        )
    cfg = _flow_table(design, "verilator", local=local)
    cmd = [exe, "--color-diagnostics=false"]
    top = _sv_effective_top(design, sources, include_tb=include_tb)
    if top:
        cmd += ["--top", top]
    for inc in _sv_include_dirs(design, cfg, include_tb=include_tb):
        cmd += ["-I", str(inc)]
    defines: dict[str, Any] = dict(design.rtl.defines)
    if include_tb:
        defines.update(design.tb.defines)
    for key, val in defines.items():
        cmd += ["-D", str(key) if val is None else f"{key}={val}"]
    if top is not None and top == design.rtl.top:
        params: dict[str, Any] = (
            {**design.rtl.parameters, **design.tb.parameters}
            if include_tb
            else dict(design.rtl.parameters)
        )
    else:
        params = dict(design.tb.parameters) if (include_tb and top is not None) else {}
    for key, val in params.items():
        cmd += ["-G", f"{key}={val}"]
    cmd.extend(str(s) for s in sources)

    with tempfile.TemporaryDirectory(prefix="xeda-lint-slang-") as tmp:
        tmp_path = Path(tmp)
        try:
            proc = subprocess.run(
                cmd,
                cwd=str(tmp_path),
                env=env,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                check=False,
            )
        except OSError as exc:
            return LintResult(
                design_name=design.name,
                target=design.target,
                tool="slang",
                outcome="failed",
                diagnostics=(),
                elapsed_s=time.perf_counter() - t0,
                error=f"Failed to start slang: {exc}",
            )
        diags, unparsed = parse_slang_diagnostics(proc.stdout, base_dir=tmp_path, cwd=cwd)

    elapsed = time.perf_counter() - t0
    has_err = proc.returncode != 0 or any(d.severity == "error" for d in diags)
    has_warn = any(d.severity == "warning" for d in diags)
    outcome: LintOutcome = "failed" if (has_err or (werror and has_warn)) else "passed"
    return LintResult(
        design_name=design.name,
        target=design.target,
        tool="slang",
        outcome=outcome,
        diagnostics=tuple(diags),
        elapsed_s=elapsed,
        error=(
            f"slang exited with status {proc.returncode}"
            if proc.returncode != 0 and not any(d.severity == "error" for d in diags)
            else None
        ),
        unparsed_output=unparsed,
    )


def _vhdl_sources(design: Design, *, include_tb: bool) -> list[Path]:
    from ..design import SourceType

    parts = (design.rtl, design.tb) if include_tb else (design.rtl,)
    return [
        src.file.resolve()
        for part in parts
        for src in part.sources
        if src.file is not None and src.type is SourceType.Vhdl
    ]


def _lint_vhdl(
    design: Design,
    *,
    tool: str,
    include_tb: bool,
    werror: bool,
    cwd: Path,
    env: dict[str, str],
) -> LintResult:
    t0 = time.perf_counter()
    vhdl_cfg = design.language.get("vhdl")
    std_raw = vhdl_cfg.get("standard") if isinstance(vhdl_cfg, Mapping) else None
    synopsys = bool(vhdl_cfg.get("synopsys")) if isinstance(vhdl_cfg, Mapping) else False
    std = str(std_raw or "2008")
    if std in ("87", "1987") and tool == "nvc":
        return LintResult(
            design_name=design.name,
            target=design.target,
            tool=tool,
            outcome="failed",
            diagnostics=(),
            elapsed_s=time.perf_counter() - t0,
            error="NVC does not support VHDL-1987; pass `--tool ghdl`.",
        )
    exe = _which(tool, env)
    if exe is None:
        return LintResult(
            design_name=design.name,
            target=design.target,
            tool=tool,
            outcome="failed",
            diagnostics=(),
            elapsed_s=time.perf_counter() - t0,
            error=f"Executable {tool!r} not found on PATH.",
        )
    from ..design import SourceType

    if _has_unlocated_sources(design, {SourceType.Vhdl}, include_tb=include_tb):
        return LintResult(
            design_name=design.name,
            target=design.target,
            tool=tool,
            outcome="failed",
            diagnostics=(),
            elapsed_s=time.perf_counter() - t0,
            error="Design has unlocated generated sources; run the generator flow first.",
        )
    sources = _vhdl_sources(design, include_tb=include_tb)
    if not sources:
        return LintResult(
            design_name=design.name,
            target=design.target,
            tool=tool,
            outcome="skipped",
            diagnostics=(),
            elapsed_s=time.perf_counter() - t0,
            error="No VHDL sources to lint.",
        )
    if std in ("08", "2008"):
        ghdl_std, nvc_std = "08", "2008"
    elif std in ("93", "1993"):
        ghdl_std, nvc_std = "93", "1993"
    elif std in ("87", "1987"):
        ghdl_std, nvc_std = "87", "1993"
    elif std in ("02", "2002"):
        ghdl_std, nvc_std = "02", "2002"
    elif std in ("19", "2019"):
        ghdl_std, nvc_std = "19", "2019"
    else:
        ghdl_std, nvc_std = std, std

    with tempfile.TemporaryDirectory(prefix=f"xeda-lint-{tool}-") as tmp:
        tmp_path = Path(tmp)
        if tool == "ghdl":
            syn_flags = ["-fsynopsys", "-fexplicit"] if synopsys else []
            cmd = [exe, "-a", f"--std={ghdl_std}", *syn_flags, *(str(s) for s in sources)]
        else:
            cmd = [exe, f"--std={nvc_std}", "-a", *(str(s) for s in sources)]
        try:
            proc = subprocess.run(
                cmd,
                cwd=str(tmp_path),
                env=env,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                check=False,
            )
        except OSError as exc:
            return LintResult(
                design_name=design.name,
                target=design.target,
                tool=tool,
                outcome="failed",
                diagnostics=(),
                elapsed_s=time.perf_counter() - t0,
                error=f"Failed to start {tool}: {exc}",
            )
        if tool == "ghdl":
            diags, unparsed = parse_ghdl_diagnostics(proc.stdout, base_dir=tmp_path, cwd=cwd)
        else:
            diags, unparsed = parse_nvc_diagnostics(proc.stdout, base_dir=tmp_path, cwd=cwd)

    elapsed = time.perf_counter() - t0
    has_err = proc.returncode != 0 or any(d.severity == "error" for d in diags)
    has_warn = any(d.severity == "warning" for d in diags)
    outcome: LintOutcome = "failed" if (has_err or (werror and has_warn)) else "passed"
    return LintResult(
        design_name=design.name,
        target=design.target,
        tool=tool,
        outcome=outcome,
        diagnostics=tuple(diags),
        elapsed_s=elapsed,
        error=(
            f"{tool} exited with status {proc.returncode}"
            if proc.returncode != 0 and not any(d.severity == "error" for d in diags)
            else None
        ),
        unparsed_output=unparsed,
    )


def _run_one_tool(
    chosen: str,
    design: Design,
    *,
    include_tb: bool,
    werror: bool,
    cwd: Path,
    env: dict[str, str],
    local: LocalSettings | None,
) -> LintResult:
    if chosen == "bsc":
        return _lint_bsc(
            design, include_tb=include_tb, werror=werror, cwd=cwd, env=env, local=local
        )
    if chosen == "verilator":
        return _lint_verilator(
            design, include_tb=include_tb, werror=werror, cwd=cwd, env=env, local=local
        )
    if chosen == "slang":
        return _lint_slang(
            design, include_tb=include_tb, werror=werror, cwd=cwd, env=env, local=local
        )
    if chosen in ("nvc", "ghdl"):
        return _lint_vhdl(
            design, tool=chosen, include_tb=include_tb, werror=werror, cwd=cwd, env=env
        )
    return LintResult(
        design_name=design.name,
        target=design.target,
        tool=chosen,
        outcome="failed",
        diagnostics=(),
        elapsed_s=0.0,
        error=f"Unsupported lint tool: {chosen!r}",
    )


def lint_design(
    design: Design,
    *,
    tool: str = "auto",
    include_tb: bool = False,
    werror: bool = False,
    cwd: Path,
    local: LocalSettings | None = None,
) -> LintResult:
    """Run fast RTL/HDL lint on `design` and return normalized diagnostics."""
    need = None if tool == "auto" else tool
    try:
        env = _tool_env(local, need_tool=need)
    except Exception as exc:
        return LintResult(
            design_name=design.name,
            target=design.target,
            tool=tool,
            outcome="failed",
            diagnostics=(),
            elapsed_s=0.0,
            error=str(exc),
        )

    if tool == "auto":
        auto_tools, unsupported_langs = _auto_lint_tools(design, include_tb=include_tb, env_map=env)
        extra_diags: tuple[Diagnostic, ...] = (
            (
                Diagnostic(
                    path=None,
                    line=None,
                    column=None,
                    severity="info",
                    code=None,
                    message=f"No lint adapter for language(s): {', '.join(unsupported_langs)}.",
                    tool="xeda",
                ),
            )
            if auto_tools and unsupported_langs
            else ()
        )
        if len(auto_tools) > 1 or extra_diags:
            sub_results = [
                _run_one_tool(
                    t,
                    design,
                    include_tb=include_tb,
                    werror=werror,
                    cwd=cwd,
                    env=env,
                    local=local,
                )
                for t in auto_tools
            ]
            combined_diags = tuple(d for r in sub_results for d in r.diagnostics) + extra_diags
            any_failed = any(r.outcome == "failed" for r in sub_results)
            all_skipped = all(r.outcome == "skipped" for r in sub_results)
            outcome: LintOutcome = (
                "failed" if any_failed else ("skipped" if all_skipped else "passed")
            )
            errors = [r.error for r in sub_results if r.error]
            unparsed = "\n".join(r.unparsed_output for r in sub_results if r.unparsed_output)
            return LintResult(
                design_name=design.name,
                target=design.target,
                tool="+".join(auto_tools),
                outcome=outcome,
                diagnostics=combined_diags,
                elapsed_s=sum(r.elapsed_s for r in sub_results),
                error="; ".join(errors) if errors else None,
                unparsed_output=unparsed,
            )

    chosen, reason = select_lint_tool(design, requested=tool, include_tb=include_tb, env=env)
    if chosen is None:
        return LintResult(
            design_name=design.name,
            target=design.target,
            tool=tool,
            outcome="skipped",
            diagnostics=(),
            elapsed_s=0.0,
            error=reason,
        )
    return _run_one_tool(
        chosen, design, include_tb=include_tb, werror=werror, cwd=cwd, env=env, local=local
    )
