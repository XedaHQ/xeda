"""Safe, zero-execution static parser for a bounded subset of GNU Make.

Parses variable assignments (`=`, `:=`, `::=`, `?=`, `+=`), line continuations, `include` /
`-include`, `ifdef` / `ifndef` / `ifeq` / `ifneq`, and tool recipes (`bsc`, `verilator`,
`iverilog`, `ghdl`, `nvc`, cocotb) while tracking `known` vs `unresolved` variables and never
executing `$(shell ...)` or any external process.
"""

from __future__ import annotations

import os
import re
import shlex
from dataclasses import dataclass, field
from pathlib import Path
from typing import Mapping

from .model import Provenance, UnresolvedItem

_ASSIGN_RE = re.compile(
    r"^(?:export\s+|override\s+)?([A-Za-z_][A-Za-z0-9_.-]*)\s*(\+=|:=|::=|\?=|=)(.*)$"
)
_INCLUDE_RE = re.compile(r"^(-?include|sinclude)\s+(.+)$")
_COND_IFDEF_RE = re.compile(r"^(?:else\s+)?(ifdef|ifndef)\s+([A-Za-z_][A-Za-z0-9_.-]*)\s*$")
_COND_IFEQ_RE = re.compile(r"^(?:else\s+)?(ifeq|ifneq)\s*\((.*)\)\s*$")
_COND_IFEQ_QUOTED_RE = re.compile(
    r"""^(?:else\s+)?(ifeq|ifneq)\s+(?:"([^"]*)"|'([^']*)')\s+(?:"([^"]*)"|'([^']*)')\s*$"""
)
_VAR_REF_RE = re.compile(r"\$\(([^()$]+)\)|\$\{([^${}]+)\}")
_BUILTIN_MAKE_FUNCS = frozenset(
    {
        "shell",
        "wildcard",
        "patsubst",
        "subst",
        "strip",
        "findstring",
        "filter",
        "filter-out",
        "sort",
        "word",
        "wordlist",
        "words",
        "firstword",
        "lastword",
        "dir",
        "notdir",
        "suffix",
        "basename",
        "addsuffix",
        "addprefix",
        "join",
        "realpath",
        "abspath",
        "if",
        "or",
        "and",
        "foreach",
        "call",
        "value",
        "eval",
        "origin",
        "flavor",
        "error",
        "warning",
        "info",
    }
)
_MAKE_AUTO_VARS = frozenset({"@", "<", "^", "+", "?", "*", "|", "CURDIR", "MAKE", "MAKEFILE_LIST"})


@dataclass
class MakeVar:
    """A single variable tracked by the static Makefile parser."""

    name: str
    raw: str
    expanded: str
    source: Path
    line: int
    known: bool = True
    unresolved_refs: tuple[str, ...] = ()
    immediate: bool = False


@dataclass
class StaticMakeInfo:
    """Extracted build metadata from a Makefile and its included `.mk` files."""

    makefile: Path
    included_files: list[Path] = field(default_factory=list)
    variables: dict[str, MakeVar] = field(default_factory=dict)
    recipes: list[tuple[Path, int, str]] = field(default_factory=list)
    bsc_search_paths: list[str] = field(default_factory=list)
    bsc_defines: dict[str, str | bool] = field(default_factory=dict)
    bsc_cpp: bool = False
    bsc_top_file: str | None = None
    bsc_top_module: str | None = None
    bsc_c_sources: list[str] = field(default_factory=list)
    hdl_sources: list[str] = field(default_factory=list)
    include_dirs: list[str] = field(default_factory=list)
    defines: dict[str, str | bool] = field(default_factory=dict)
    cocotb_module: str | None = None
    cocotb_toplevel: str | None = None
    vhdl_standard: str | None = None
    provenance: list[Provenance] = field(default_factory=list)
    unresolved: list[UnresolvedItem] = field(default_factory=list)


def _strip_comment(line: str) -> str:
    in_single = False
    in_double = False
    for idx, ch in enumerate(line):
        if ch == "'" and not in_double:
            in_single = not in_single
        elif ch == '"' and not in_single:
            in_double = not in_double
        elif ch == "#" and not in_single and not in_double:
            if idx > 0 and line[idx - 1] == "\\":
                continue
            return line[:idx]
    return line


def _logical_lines(text: str) -> list[tuple[int, str, bool]]:
    """Join backslash-continued lines, returning `(start_line_no, text, is_recipe)`."""
    result: list[tuple[int, str, bool]] = []
    raw_lines = text.splitlines()
    idx = 0
    while idx < len(raw_lines):
        start_no = idx + 1
        line = raw_lines[idx]
        is_recipe = line.startswith("\t")
        if is_recipe:
            buf = line[1:]
            while buf.endswith("\\") and idx + 1 < len(raw_lines):
                idx += 1
                buf = buf[:-1] + " " + raw_lines[idx].lstrip("\t ")
            result.append((start_no, buf.strip(), True))
        else:
            buf = _strip_comment(line)
            while buf.endswith("\\") and idx + 1 < len(raw_lines):
                idx += 1
                buf = buf[:-1] + " " + _strip_comment(raw_lines[idx]).lstrip()
            cleaned = buf.strip()
            if cleaned:
                result.append((start_no, cleaned, False))
        idx += 1
    return result


def _expand_expr(
    text: str,
    variables: Mapping[str, MakeVar],
    env: Mapping[str, str],
    *,
    curdir: Path,
    max_depth: int = 8,
) -> tuple[str, list[str]]:
    """Expand `$(VAR)` / `${VAR}` without executing shell commands."""
    unresolved: list[str] = []
    out = text
    for _ in range(max_depth):
        changed = False

        def _repl(match: re.Match[str]) -> str:
            nonlocal changed
            expr = (match.group(1) or match.group(2) or "").strip()
            if not expr:
                return match.group(0)
            parts = expr.split(None, 1)
            head = parts[0]
            if head in _BUILTIN_MAKE_FUNCS:
                if head == "addprefix" and len(parts) == 2 and "," in parts[1]:
                    prefix, rest = parts[1].split(",", 1)
                    changed = True
                    return " ".join(f"{prefix.strip()}{tok}" for tok in rest.split())
                if head == "addsuffix" and len(parts) == 2 and "," in parts[1]:
                    suffix, rest = parts[1].split(",", 1)
                    changed = True
                    return " ".join(f"{tok}{suffix.strip()}" for tok in rest.split())
                if head == "strip" and len(parts) == 2:
                    changed = True
                    return " ".join(parts[1].split())
                if head == "shell":
                    unresolved.append(f"$({expr})")
                    return match.group(0)
                unresolved.append(f"$({expr})")
                return match.group(0)
            if head == "CURDIR":
                changed = True
                return str(curdir)
            if head in _MAKE_AUTO_VARS:
                return match.group(0)
            if head in variables:
                mv = variables[head]
                changed = True
                if mv.immediate:
                    if not mv.known:
                        unresolved.extend(mv.unresolved_refs or (head,))
                    return mv.expanded
                # Recursive (`=`) variables expand their raw definition at the point of use.
                return mv.raw
            if head in env:
                changed = True
                return env[head]
            if head not in unresolved:
                unresolved.append(head)
            return match.group(0)

        new_out = _VAR_REF_RE.sub(_repl, out)
        if not changed or new_out == out:
            out = new_out
            break
        out = new_out
    return out, unresolved


def _parse_makefile_file(
    makefile: Path,
    *,
    curdir: Path,
    variables: dict[str, MakeVar],
    env: Mapping[str, str],
    info: StaticMakeInfo,
    active_includes: set[Path],
    depth: int = 0,
) -> None:
    resolved = makefile.resolve()
    if depth > 8 or resolved in active_includes or not resolved.is_file():
        return
    active_includes.add(resolved)
    if resolved != info.makefile and resolved not in info.included_files:
        info.included_files.append(resolved)

    try:
        _parse_makefile_body(
            resolved,
            curdir=curdir,
            variables=variables,
            env=env,
            info=info,
            active_includes=active_includes,
            depth=depth,
        )
    finally:
        active_includes.discard(resolved)


def _has_unsupported_func(unres: list[str]) -> str | None:
    for item in unres:
        if item.startswith("$("):
            return item
    return None


def _parse_makefile_body(
    resolved: Path,
    *,
    curdir: Path,
    variables: dict[str, MakeVar],
    env: Mapping[str, str],
    info: StaticMakeInfo,
    active_includes: set[Path],
    depth: int,
) -> None:
    text = resolved.read_text(encoding="utf-8", errors="replace")
    # Stack of `(any_branch_matched_so_far, current_branch_active)`.
    cond_stack: list[tuple[bool, bool]] = []

    def _eval_cond(line_text: str, line_no: int) -> tuple[bool, bool | None] | None:
        m_ifdef = _COND_IFDEF_RE.match(line_text)
        if m_ifdef:
            is_else = line_text.startswith("else")
            kw, var_name = m_ifdef.group(1), m_ifdef.group(2)
            if var_name in variables:
                mv = variables[var_name]
                # GNU Make `ifdef` checks whether the stored variable value is non-empty
                # (already expanded for `:=`, unexpanded raw text for `=`).
                defined = bool((mv.expanded if mv.immediate else mv.raw).strip())
            else:
                defined = bool(env.get(var_name))
            return is_else, (defined if kw == "ifdef" else not defined)
        m_ifeq = _COND_IFEQ_RE.match(line_text)
        if m_ifeq:
            is_else = line_text.startswith("else")
            kw, body = m_ifeq.group(1), m_ifeq.group(2)
            if "," in body:
                lhs, rhs = body.split(",", 1)
                lhs_e, u_l = _expand_expr(lhs.strip(), variables, env, curdir=curdir)
                rhs_e, u_r = _expand_expr(rhs.strip(), variables, env, curdir=curdir)
                bad_fn = _has_unsupported_func(u_l + u_r)
                if bad_fn is not None:
                    info.unresolved.append(
                        UnresolvedItem(
                            kind="make_cond",
                            name=bad_fn,
                            reason=f"Makefile conditional depends on unsupported function `{bad_fn}`; try `--probe-make`.",
                            source=str(resolved),
                            line=line_no,
                        )
                    )
                    return is_else, None
                lhs_clean = _VAR_REF_RE.sub("", lhs_e).strip().strip("'\"")
                rhs_clean = _VAR_REF_RE.sub("", rhs_e).strip().strip("'\"")
                eq = lhs_clean == rhs_clean
                return is_else, (eq if kw == "ifeq" else not eq)
            return is_else, False
        m_ifeq_q = _COND_IFEQ_QUOTED_RE.match(line_text)
        if m_ifeq_q:
            is_else = line_text.startswith("else")
            kw = m_ifeq_q.group(1)
            lhs = m_ifeq_q.group(2) if m_ifeq_q.group(2) is not None else (m_ifeq_q.group(3) or "")
            rhs = m_ifeq_q.group(4) if m_ifeq_q.group(4) is not None else (m_ifeq_q.group(5) or "")
            lhs_e, u_l = _expand_expr(lhs, variables, env, curdir=curdir)
            rhs_e, u_r = _expand_expr(rhs, variables, env, curdir=curdir)
            bad_fn = _has_unsupported_func(u_l + u_r)
            if bad_fn is not None:
                info.unresolved.append(
                    UnresolvedItem(
                        kind="make_cond",
                        name=bad_fn,
                        reason=f"Makefile conditional depends on unsupported function `{bad_fn}`; try `--probe-make`.",
                        source=str(resolved),
                        line=line_no,
                    )
                )
                return is_else, None
            eq = _VAR_REF_RE.sub("", lhs_e) == _VAR_REF_RE.sub("", rhs_e)
            return is_else, (eq if kw == "ifeq" else not eq)
        return None

    for line_no, line, is_recipe in _logical_lines(text):
        active = all(cur_active for _, cur_active in cond_stack)

        if not is_recipe:
            if line == "else":
                if cond_stack:
                    matched_before, _ = cond_stack[-1]
                    cond_stack[-1] = (True, not matched_before)
                continue
            if line == "endif":
                if cond_stack:
                    cond_stack.pop()
                continue
            cond_res = _eval_cond(line, line_no)
            if cond_res is not None:
                is_else, cond_val = cond_res
                if cond_val is None:
                    # Unknown conditional: suppress both branches (`matched_before=True, active=False`).
                    if is_else:
                        if cond_stack:
                            cond_stack[-1] = (True, False)
                    else:
                        cond_stack.append((True, False))
                elif is_else:
                    if cond_stack:
                        matched_before, _ = cond_stack[-1]
                        now_active = (not matched_before) and cond_val
                        cond_stack[-1] = (matched_before or now_active, now_active)
                else:
                    cond_stack.append((cond_val, cond_val))
                continue

        if not active:
            continue

        if is_recipe:
            info.recipes.append((resolved, line_no, line))
            continue

        m_inc = _INCLUDE_RE.match(line)
        if m_inc:
            optional = m_inc.group(1).startswith("-") or m_inc.group(1) == "sinclude"
            targets_raw, unres = _expand_expr(m_inc.group(2), variables, env, curdir=curdir)
            for item in targets_raw.split():
                if "$(" in item or "${" in item:
                    for u in unres:
                        info.unresolved.append(
                            UnresolvedItem(
                                kind="make_var",
                                name=u,
                                reason=f"Unresolved variable {u!r} in Makefile include `{item}`.",
                                source=str(resolved),
                                line=line_no,
                            )
                        )
                    continue
                inc_path = (curdir / item).resolve()
                if inc_path.is_file():
                    _parse_makefile_file(
                        inc_path,
                        curdir=curdir,
                        variables=variables,
                        env=env,
                        info=info,
                        active_includes=active_includes,
                        depth=depth + 1,
                    )
                elif not optional:
                    info.unresolved.append(
                        UnresolvedItem(
                            kind="include",
                            name=item,
                            reason=f"Included Makefile {item!r} not found.",
                            source=str(resolved),
                            line=line_no,
                        )
                    )
            continue

        m_assign = _ASSIGN_RE.match(line)
        if m_assign:
            name, op, rhs = m_assign.group(1), m_assign.group(2), m_assign.group(3).strip()
            if op == "?=":
                if name in variables:
                    continue
                if name in env:
                    variables[name] = MakeVar(
                        name=name,
                        raw=env[name],
                        expanded=env[name],
                        source=resolved,
                        line=line_no,
                        known=True,
                        immediate=True,
                    )
                    continue
            expanded, unres = _expand_expr(rhs, variables, env, curdir=curdir)
            if op == "+=" and name in variables:
                prev = variables[name]
                combined_raw = f"{prev.raw} {rhs}".strip()
                combined_exp = f"{prev.expanded} {expanded}".strip()
                combined_unres = tuple(dict.fromkeys([*prev.unresolved_refs, *unres]))
                variables[name] = MakeVar(
                    name=name,
                    raw=combined_raw,
                    expanded=combined_exp,
                    source=resolved,
                    line=line_no,
                    known=not combined_unres,
                    unresolved_refs=combined_unres,
                    immediate=prev.immediate,
                )
            else:
                variables[name] = MakeVar(
                    name=name,
                    raw=rhs,
                    expanded=expanded,
                    source=resolved,
                    line=line_no,
                    known=not unres,
                    unresolved_refs=tuple(dict.fromkeys(unres)),
                    immediate=op in (":=", "::="),
                )


def _extract_bsc_flags(tokens: list[str], info: StaticMakeInfo, src: Path, line_no: int) -> None:
    idx = 0
    while idx < len(tokens):
        tok = tokens[idx]
        idx += 1
        if tok == "-cpp":
            info.bsc_cpp = True
            info.provenance.append(Provenance("flows.bsc.cpp", True, str(src), line_no))
        elif tok == "-Xcpp" and idx < len(tokens):
            info.bsc_cpp = True
            arg = tokens[idx]
            idx += 1
            try:
                sub_toks = shlex.split(arg)
            except ValueError:
                sub_toks = arg.split()
            sub_i = 0
            while sub_i < len(sub_toks):
                sub = sub_toks[sub_i]
                sub_i += 1
                if sub.startswith("-D") and len(sub) > 2:
                    _record_define(info.bsc_defines, sub[2:], info.provenance, src, line_no)
                elif sub == "-D" and sub_i < len(sub_toks):
                    _record_define(info.bsc_defines, sub_toks[sub_i], info.provenance, src, line_no)
                    sub_i += 1
        elif tok == "-D" and idx < len(tokens):
            _record_define(info.bsc_defines, tokens[idx], info.provenance, src, line_no)
            idx += 1
        elif tok.startswith("-D") and len(tok) > 2:
            _record_define(info.bsc_defines, tok[2:], info.provenance, src, line_no)
        elif tok == "-p" and idx < len(tokens):
            for entry in tokens[idx].split(":"):
                if entry and entry not in info.bsc_search_paths:
                    info.bsc_search_paths.append(entry)
            idx += 1
        elif tok == "-g" and idx < len(tokens):
            if not info.bsc_top_module:
                info.bsc_top_module = tokens[idx]
                info.provenance.append(Provenance("tb.top", tokens[idx], str(src), line_no))
            idx += 1
        elif tok.endswith((".c", ".cc", ".cpp")) and tok not in info.bsc_c_sources:
            info.bsc_c_sources.append(tok)


def _record_define(
    target: dict[str, str | bool],
    raw: str,
    provenance: list[Provenance],
    src: Path,
    line_no: int,
) -> None:
    name = raw.split("=", 1)[0].strip()
    if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", name):
        return
    if "=" in raw:
        k, v = raw.split("=", 1)
        target[k] = v
    else:
        target[raw] = True
    provenance.append(Provenance("rtl.defines", raw, str(src), line_no))


def parse_makefile_static(
    makefile: Path, *, env: Mapping[str, str] | None = None
) -> StaticMakeInfo:
    """Statically parse `makefile` and its included `.mk` files with zero execution."""
    resolved = makefile.resolve()
    curdir = resolved.parent
    env_map = dict(os.environ if env is None else env)
    info = StaticMakeInfo(makefile=resolved)
    variables: dict[str, MakeVar] = {}
    _parse_makefile_file(
        resolved,
        curdir=curdir,
        variables=variables,
        env=env_map,
        info=info,
        active_includes=set(),
    )

    # Re-expand deferred (`=`) variables once all includes have been read (never `:=`/`::=`).
    for _ in range(2):
        for name, mv in list(variables.items()):
            if mv.immediate:
                continue
            exp, unres = _expand_expr(mv.raw, variables, env_map, curdir=curdir)
            variables[name] = MakeVar(
                name=name,
                raw=mv.raw,
                expanded=exp,
                source=mv.source,
                line=mv.line,
                known=not unres,
                unresolved_refs=tuple(dict.fromkeys(unres)),
                immediate=False,
            )
    info.variables = variables

    # Interpret well-known Bluespec / HDL / cocotb Makefile variables.
    for var_name in ("TOPFILE", "BSVFILE"):
        found = variables.get(var_name)
        if found and found.expanded.strip() and not info.bsc_top_file:
            info.bsc_top_file = found.expanded.strip()
            info.provenance.append(
                Provenance("bsc.top_file", info.bsc_top_file, str(found.source), found.line)
            )

    for var_name in ("TOPMODULE", "TOP_MODULE"):
        found = variables.get(var_name)
        if found and found.expanded.strip() and not info.bsc_top_module:
            info.bsc_top_module = found.expanded.strip()
            info.provenance.append(
                Provenance("bsc.top_module", info.bsc_top_module, str(found.source), found.line)
            )

    for var_name, mv in variables.items():
        if var_name.startswith("BSC_COMP_FLAG") or var_name in (
            "BSC_FLAGS",
            "BSCFLAGS",
            "BSVFLAGS",
            "BSC_COMPILATION_FLAGS",
        ):
            try:
                toks = shlex.split(mv.expanded)
            except ValueError:
                toks = mv.expanded.split()
            _extract_bsc_flags(toks, info, mv.source, mv.line)
        if var_name in ("BSC_PATH", "BSV_PATH", "BSC_DIRS"):
            for entry in re.split(r"[:\s]+", mv.expanded.strip()):
                if entry and entry not in info.bsc_search_paths:
                    info.bsc_search_paths.append(entry)
        if var_name in ("VERILOG_SOURCES", "VHDL_SOURCES", "RTL_SOURCES", "SRCS"):
            for tok in mv.expanded.split():
                if tok and tok not in info.hdl_sources:
                    info.hdl_sources.append(tok)
                    info.provenance.append(Provenance("rtl.sources", tok, str(mv.source), mv.line))

    if "MODULE" in variables and (
        "TOPLEVEL" in variables or "VERILOG_SOURCES" in variables or "VHDL_SOURCES" in variables
    ):
        info.cocotb_module = variables["MODULE"].expanded.strip() or None
        if "TOPLEVEL" in variables:
            info.cocotb_toplevel = variables["TOPLEVEL"].expanded.strip() or None

    # Inspect recipes for `bsc`, `verilator`, `iverilog`, `ghdl`, `nvc` flags.
    for src, line_no, raw_recipe in info.recipes:
        exp_recipe, unres = _expand_expr(raw_recipe, variables, env_map, curdir=curdir)
        try:
            toks = shlex.split(exp_recipe)
        except ValueError:
            toks = exp_recipe.split()
        if not toks:
            continue
        cmd = Path(toks[0].lstrip("@-")).name
        if cmd == "bsc":
            _extract_bsc_flags(toks[1:], info, src, line_no)
        elif cmd in ("verilator", "iverilog"):
            t_idx = 1
            while t_idx < len(toks):
                tok = toks[t_idx]
                t_idx += 1
                if tok == "-I" and t_idx < len(toks):
                    info.include_dirs.append(toks[t_idx])
                    t_idx += 1
                elif tok.startswith("-I") and len(tok) > 2:
                    info.include_dirs.append(tok[2:])
                elif tok == "-D" and t_idx < len(toks):
                    _record_define(info.defines, toks[t_idx], info.provenance, src, line_no)
                    t_idx += 1
                elif tok.startswith("-D") and len(tok) > 2:
                    _record_define(info.defines, tok[2:], info.provenance, src, line_no)
                elif tok.endswith((".sv", ".v")) and tok not in info.hdl_sources:
                    info.hdl_sources.append(tok)
        elif cmd in ("ghdl", "nvc"):
            for tok in toks[1:]:
                if tok.startswith("--std="):
                    std = tok.split("=", 1)[1]
                    info.vhdl_standard = "2008" if std in ("08", "2008") else std

    # Record unresolved variables that are clearly required path roots (e.g. `$(REPO)/...` or
    # `REPO ?= $(FLUTE)`), rather than optional empty GNU Make hook variables like `BSC_COMP_FLAG1`.
    seen_unres: set[str] = {u.name for u in info.unresolved}
    for var_name in ("REPO", "VERILOG_SOURCES", "VHDL_SOURCES", "TOPFILE"):
        found = variables.get(var_name)
        if found and found.unresolved_refs:
            for ref in found.unresolved_refs:
                if ref not in seen_unres and ref not in ("%", "+"):
                    seen_unres.add(ref)
                    info.unresolved.append(
                        UnresolvedItem(
                            kind="make_var",
                            name=ref,
                            reason=f"Makefile variable `{var_name}` references unset `{ref}`.",
                            source=str(found.source),
                            line=found.line,
                        )
                    )
    cleaned_paths: list[str] = []
    for entry in info.bsc_search_paths:
        # `$(VAR)/subdir` means `VAR` is a required directory root; `$(OPT_PREFIX)src` is an
        # optional prefix that expands to empty in GNU Make.
        if re.search(r"(?:\$\([^)]+\)|\$\{[^}]+\})/", entry):
            for m in _VAR_REF_RE.finditer(entry):
                ref = (m.group(1) or m.group(2) or "").strip()
                if ref and ref not in seen_unres and ref not in ("%", "+"):
                    seen_unres.add(ref)
                    info.unresolved.append(
                        UnresolvedItem(
                            kind="make_var",
                            name=ref,
                            reason=f"Bluespec search path `{entry}` depends on unset `{ref}`.",
                            source=str(resolved),
                        )
                    )
            cleaned_paths.append(entry)
        else:
            stripped = _VAR_REF_RE.sub("", entry).strip()
            if stripped and stripped not in cleaned_paths:
                cleaned_paths.append(stripped)
    info.bsc_search_paths = cleaned_paths

    return info
