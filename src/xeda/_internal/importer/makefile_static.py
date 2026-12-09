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
_TARGET_ASSIGN_RE = re.compile(
    r"^[^#:=]+:\s*(?:export\s+|override\s+)?[A-Za-z_][A-Za-z0-9_.-]*\s*(?:\+=|:=|::=|\?=|=)"
)
_RULE_HEADER_RE = re.compile(r"^[^#:=]+:(?!=).*$")
_VAR_REF_RE = re.compile(r"\$\(([^()$]+)\)|\$\{([^${}]+)\}")
_MAX_EXPANDED_SIZE = 256 * 1024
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
_IMPORTED_MAKE_VARS = frozenset(
    {
        "TOPFILE",
        "BSVFILE",
        "TOPMODULE",
        "TOP_MODULE",
        "BSC_PATH",
        "BSV_PATH",
        "BSC_DIRS",
        "BSC_FLAGS",
        "BSCFLAGS",
        "BSVFLAGS",
        "BSC_COMPILATION_FLAGS",
        "VERILOG_SOURCES",
        "VHDL_SOURCES",
        "RTL_SOURCES",
        "SRCS",
        "TOPLEVEL",
        "MODULE",
        "COCOTB_TEST_MODULES",
    }
)


def _is_imported_make_var(var_name: str) -> bool:
    return var_name in _IMPORTED_MAKE_VARS or var_name.startswith("BSC_COMP_FLAG")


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
    referenced_vars: tuple[str, ...] = ()
    immediate: bool = False
    cyclic: bool = False


@dataclass
class MakeCondBlock:
    """Tracks statements inside a statically suppressed `make_cond` conditional block."""

    item: UnresolvedItem
    assigned_vars: set[str] = field(default_factory=set)
    has_includes: bool = False
    has_recipes: bool = False
    has_other_directives: bool = False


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
    bsc_provenance: set[Provenance] = field(default_factory=set)
    unresolved: list[UnresolvedItem] = field(default_factory=list)
    cond_blocks: list[MakeCondBlock] = field(default_factory=list)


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


def _expand_affix(affix: str, rest: str, *, is_prefix: bool, running_len: int) -> str | None:
    toks = rest.split()
    if not toks:
        return ""
    aff = affix.strip()
    est_len = len(aff) * len(toks) + sum(len(t) for t in toks) + len(toks) - 1
    if est_len > _MAX_EXPANDED_SIZE or running_len + est_len > _MAX_EXPANDED_SIZE:
        return None
    if is_prefix:
        return " ".join(f"{aff}{tok}" for tok in toks)
    return " ".join(f"{tok}{aff}" for tok in toks)


def _expand_expr_inner(
    text: str,
    variables: Mapping[str, MakeVar],
    env: Mapping[str, str],
    *,
    curdir: Path,
    max_depth: int = 8,
    visiting: frozenset[str] = frozenset(),
    memo: (
        dict[tuple[str, frozenset[str], int], tuple[str, tuple[str, ...], frozenset[str]]] | None
    ) = None,
    budget: list[int] | None = None,
    used_vars: set[str] | None = None,
) -> tuple[str, list[str], set[str]]:
    """Expand `$(VAR)` / `${VAR}` without executing shell commands, tracking variable cycles."""
    if len(text) > _MAX_EXPANDED_SIZE:
        return text, ["__expansion_budget__"], set()
    if memo is None:
        memo = {}
    if budget is None:
        budget = [2048]
    memo_key = (text, visiting, max_depth)
    if memo_key in memo:
        cached_out, cached_unres, cached_cyclic = memo[memo_key]
        return cached_out, list(cached_unres), set(cached_cyclic)
    if budget[0] <= 0:
        return text, ["__expansion_budget__"], set()
    budget[0] -= 1

    unresolved: list[str] = []
    cyclic: set[str] = set()
    blocked: set[str] = set()
    out = text
    for _ in range(max_depth):
        changed = False

        def _eval_match(match: re.Match[str], running_len: int) -> tuple[str, bool]:
            nonlocal changed
            expr = (match.group(1) or match.group(2) or "").strip()
            if not expr:
                return match.group(0), False
            parts = expr.split(None, 1)
            head = parts[0]
            if head in _BUILTIN_MAKE_FUNCS:
                if head in ("addprefix", "addsuffix") and len(parts) == 2 and "," in parts[1]:
                    affix, rest = parts[1].split(",", 1)
                    aff_res = _expand_affix(
                        affix,
                        rest,
                        is_prefix=(head == "addprefix"),
                        running_len=running_len,
                    )
                    if aff_res is None:
                        return "", True
                    changed = True
                    return aff_res, False
                if head == "strip" and len(parts) == 2:
                    changed = True
                    return " ".join(parts[1].split()), False
                fn_ref = f"$({expr})"
                if fn_ref not in unresolved:
                    unresolved.append(fn_ref)
                return match.group(0), False
            if head == "CURDIR":
                changed = True
                return str(curdir), False
            if head in _MAKE_AUTO_VARS:
                return match.group(0), False
            if head in blocked:
                return match.group(0), False
            if head in visiting:
                if used_vars is not None:
                    used_vars.add(head)
                cyclic.add(head)
                blocked.add(head)
                if head not in unresolved:
                    unresolved.append(head)
                return match.group(0), False
            if head in variables:
                mv = variables[head]
                if used_vars is not None:
                    used_vars.add(head)
                if mv.immediate:
                    if not mv.known:
                        refs = mv.unresolved_refs or (head,)
                        for u in refs:
                            if u not in unresolved:
                                unresolved.append(u)
                            blocked.add(u)
                    if mv.cyclic:
                        cyclic.add(head)
                    if mv.expanded != match.group(0):
                        changed = True
                    return mv.expanded, False
                # Recursive (`=`) variables expand their raw definition at the point of use.
                if max_depth <= 0:
                    blocked.add(head)
                    if head not in unresolved:
                        unresolved.append(head)
                    return match.group(0), False
                if budget[0] <= 0:
                    blocked.add(head)
                    if "__expansion_budget__" not in unresolved:
                        unresolved.append("__expansion_budget__")
                    return match.group(0), False
                sub_exp, sub_unres, sub_cyclic = _expand_expr_inner(
                    mv.raw,
                    variables,
                    env,
                    curdir=curdir,
                    max_depth=max_depth - 1,
                    visiting=visiting | {head},
                    memo=memo,
                    budget=budget,
                    used_vars=used_vars,
                )
                for u in sub_unres:
                    if u not in unresolved:
                        unresolved.append(u)
                if "__expansion_budget__" in sub_unres:
                    blocked.add(head)
                if sub_cyclic:
                    cyclic.update(sub_cyclic)
                    cyclic.add(head)
                    blocked.update(sub_cyclic)
                    blocked.add(head)
                if sub_exp != match.group(0):
                    changed = True
                return sub_exp, False
            if head in env:
                changed = True
                return env[head], False
            if head not in unresolved:
                unresolved.append(head)
            return match.group(0), False

        pieces: list[str] = []
        running_len = 0
        last_end = 0
        for match in _VAR_REF_RE.finditer(out):
            prefix_slice = out[last_end : match.start()]
            if prefix_slice:
                running_len += len(prefix_slice)
                if running_len > _MAX_EXPANDED_SIZE:
                    if "__expansion_budget__" not in unresolved:
                        unresolved.append("__expansion_budget__")
                    return text, unresolved, cyclic
                pieces.append(prefix_slice)
            last_end = match.end()

            repl, size_exceeded = _eval_match(match, running_len)
            if size_exceeded:
                if "__expansion_budget__" not in unresolved:
                    unresolved.append("__expansion_budget__")
                return text, unresolved, cyclic
            running_len += len(repl)
            if running_len > _MAX_EXPANDED_SIZE:
                if "__expansion_budget__" not in unresolved:
                    unresolved.append("__expansion_budget__")
                return text, unresolved, cyclic
            pieces.append(repl)

        tail = out[last_end:]
        if tail:
            running_len += len(tail)
            if running_len > _MAX_EXPANDED_SIZE:
                if "__expansion_budget__" not in unresolved:
                    unresolved.append("__expansion_budget__")
                return text, unresolved, cyclic
            pieces.append(tail)

        new_out = "".join(pieces)
        if "__expansion_budget__" in unresolved or not changed or new_out == out:
            out = new_out
            break
        out = new_out
    if "__expansion_budget__" not in unresolved:
        memo[memo_key] = (out, tuple(unresolved), frozenset(cyclic))
    return out, unresolved, cyclic


def _expand_expr(
    text: str,
    variables: Mapping[str, MakeVar],
    env: Mapping[str, str],
    *,
    curdir: Path,
    max_depth: int = 8,
    visiting: frozenset[str] = frozenset(),
    used_vars: set[str] | None = None,
) -> tuple[str, list[str]]:
    """Expand `$(VAR)` / `${VAR}` without executing shell commands."""
    out, unresolved, _ = _expand_expr_inner(
        text,
        variables,
        env,
        curdir=curdir,
        max_depth=max_depth,
        visiting=visiting,
        used_vars=used_vars,
    )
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
    include_budget: list[int] | None = None,
    seen_limit_failures: set[UnresolvedItem] | None = None,
) -> None:
    if include_budget is None:
        include_budget = [256]
    if seen_limit_failures is None:
        seen_limit_failures = set()
    resolved = makefile.resolve()
    if resolved in active_includes or not resolved.is_file():
        return
    if depth > 8 or include_budget[0] <= 0:
        item = UnresolvedItem(
            kind="include",
            name=resolved.name,
            reason="Makefile include depth or visit budget exceeded.",
            source=str(resolved),
        )
        if item not in seen_limit_failures:
            seen_limit_failures.add(item)
            info.unresolved.append(item)
        return
    include_budget[0] -= 1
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
            include_budget=include_budget,
            seen_limit_failures=seen_limit_failures,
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
    include_budget: list[int],
    seen_limit_failures: set[UnresolvedItem],
) -> None:
    text = resolved.read_text(encoding="utf-8", errors="replace")
    # Stack of `(any_branch_matched_so_far, current_branch_active, suppressed_cond_block)`.
    cond_stack: list[tuple[bool, bool, MakeCondBlock | None]] = []

    def _match_cond_else(line_text: str) -> bool | None:
        if (
            _COND_IFDEF_RE.match(line_text)
            or _COND_IFEQ_RE.match(line_text)
            or _COND_IFEQ_QUOTED_RE.match(line_text)
        ):
            return line_text.startswith("else")
        return None

    def _record_make_cond(name: str, line_no: int, *, reason: str | None = None) -> MakeCondBlock:
        item = UnresolvedItem(
            kind="make_cond",
            name=name,
            reason=reason
            or f"Makefile conditional depends on unsupported function `{name}`; try `--probe-make`.",
            source=str(resolved),
            line=line_no,
        )
        info.unresolved.append(item)
        block = MakeCondBlock(item=item)
        info.cond_blocks.append(block)
        return block

    def _unresolved_cond_block(unres: list[str], line_no: int) -> MakeCondBlock | None:
        if "__expansion_budget__" in unres:
            return _record_make_cond(
                "__expansion_budget__",
                line_no,
                reason="Makefile conditional expansion exceeded maximum budget; try `--probe-make`.",
            )
        bad_fn = _has_unsupported_func(unres)
        if bad_fn is not None:
            return _record_make_cond(bad_fn, line_no)
        return None

    def _eval_cond_active(line_text: str, line_no: int) -> tuple[bool | None, MakeCondBlock | None]:
        m_ifdef = _COND_IFDEF_RE.match(line_text)
        if m_ifdef:
            kw, var_name = m_ifdef.group(1), m_ifdef.group(2)
            if var_name in variables:
                mv = variables[var_name]
                # GNU Make `ifdef` checks whether the stored variable value is non-empty
                # (already expanded for `:=`, unexpanded raw text for `=`).
                defined = bool((mv.expanded if mv.immediate else mv.raw).strip())
            else:
                defined = bool(env.get(var_name))
            return (defined if kw == "ifdef" else not defined), None
        m_ifeq = _COND_IFEQ_RE.match(line_text)
        if m_ifeq:
            kw, body = m_ifeq.group(1), m_ifeq.group(2)
            if "," in body:
                lhs, rhs = body.split(",", 1)
                lhs_e, u_l = _expand_expr(lhs.strip(), variables, env, curdir=curdir)
                rhs_e, u_r = _expand_expr(rhs.strip(), variables, env, curdir=curdir)
                block = _unresolved_cond_block(u_l + u_r, line_no)
                if block is not None:
                    return None, block
                lhs_clean = _VAR_REF_RE.sub("", lhs_e).strip().strip("'\"")
                rhs_clean = _VAR_REF_RE.sub("", rhs_e).strip().strip("'\"")
                eq = lhs_clean == rhs_clean
                return (eq if kw == "ifeq" else not eq), None
            return False, None
        m_ifeq_q = _COND_IFEQ_QUOTED_RE.match(line_text)
        if m_ifeq_q:
            kw = m_ifeq_q.group(1)
            lhs = m_ifeq_q.group(2) if m_ifeq_q.group(2) is not None else (m_ifeq_q.group(3) or "")
            rhs = m_ifeq_q.group(4) if m_ifeq_q.group(4) is not None else (m_ifeq_q.group(5) or "")
            lhs_e, u_l = _expand_expr(lhs, variables, env, curdir=curdir)
            rhs_e, u_r = _expand_expr(rhs, variables, env, curdir=curdir)
            block = _unresolved_cond_block(u_l + u_r, line_no)
            if block is not None:
                return None, block
            eq = _VAR_REF_RE.sub("", lhs_e) == _VAR_REF_RE.sub("", rhs_e)
            return (eq if kw == "ifeq" else not eq), None
        return False, None

    for line_no, line, is_recipe in _logical_lines(text):
        active = all(cur_active for _, cur_active, _ in cond_stack)

        if not is_recipe:
            if line == "else":
                if cond_stack:
                    matched_before, _, sup_block = cond_stack[-1]
                    parent_active = all(cur_active for _, cur_active, _ in cond_stack[:-1])
                    cond_stack[-1] = (True, parent_active and not matched_before, sup_block)
                continue
            if line == "endif":
                if cond_stack:
                    cond_stack.pop()
                continue
            cond_is_else = _match_cond_else(line)
            if cond_is_else is not None:
                if cond_is_else:
                    if cond_stack:
                        matched_before, _, sup_block = cond_stack[-1]
                        parent_active = all(cur_active for _, cur_active, _ in cond_stack[:-1])
                        if not parent_active or matched_before:
                            cond_stack[-1] = (True, False, sup_block)
                        else:
                            cond_val, new_block = _eval_cond_active(line, line_no)
                            if cond_val is None:
                                cond_stack[-1] = (True, False, new_block)
                            else:
                                cond_stack[-1] = (cond_val, cond_val, None)
                else:
                    if not active:
                        cond_stack.append((True, False, None))
                    else:
                        cond_val, new_block = _eval_cond_active(line, line_no)
                        if cond_val is None:
                            cond_stack.append((True, False, new_block))
                        else:
                            cond_stack.append((cond_val, cond_val, None))
                continue

        if not active:
            sup_blocks = [cb for _, _, cb in cond_stack if cb is not None]
            if sup_blocks:
                if is_recipe:
                    for cb in sup_blocks:
                        cb.has_recipes = True
                elif _INCLUDE_RE.match(line):
                    for cb in sup_blocks:
                        cb.has_includes = True
                elif (m_sup_assign := _ASSIGN_RE.match(line)) is not None:
                    sup_var = m_sup_assign.group(1)
                    for cb in sup_blocks:
                        cb.assigned_vars.add(sup_var)
                elif _TARGET_ASSIGN_RE.match(line):
                    for cb in sup_blocks:
                        cb.has_other_directives = True
                elif _RULE_HEADER_RE.match(line):
                    for cb in sup_blocks:
                        cb.has_recipes = True
                else:
                    for cb in sup_blocks:
                        cb.has_other_directives = True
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
                        include_budget=include_budget,
                        seen_limit_failures=seen_limit_failures,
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
            if op == "+=" and name in variables:
                prev = variables[name]
                combined_raw = f"{prev.raw} {rhs}".strip()
                used_refs: set[str] = set()
                if prev.immediate:
                    expanded, unres, cyc = _expand_expr_inner(
                        rhs, variables, env, curdir=curdir, used_vars=used_refs
                    )
                    combined_exp = f"{prev.expanded} {expanded}".strip()
                    combined_unres = tuple(dict.fromkeys([*prev.unresolved_refs, *unres]))
                    combined_refs = tuple(
                        dict.fromkeys([*prev.referenced_vars, *sorted(used_refs)])
                    )
                    variables[name] = MakeVar(
                        name=name,
                        raw=combined_raw,
                        expanded=combined_exp,
                        source=resolved,
                        line=line_no,
                        known=not combined_unres,
                        unresolved_refs=combined_unres,
                        referenced_vars=combined_refs,
                        immediate=True,
                        cyclic=prev.cyclic or bool(cyc),
                    )
                else:
                    combined_exp, unres, cyc = _expand_expr_inner(
                        combined_raw,
                        variables,
                        env,
                        curdir=curdir,
                        visiting=frozenset({name}),
                        used_vars=used_refs,
                    )
                    variables[name] = MakeVar(
                        name=name,
                        raw=combined_raw,
                        expanded=combined_exp,
                        source=resolved,
                        line=line_no,
                        known=not unres,
                        unresolved_refs=tuple(dict.fromkeys(unres)),
                        referenced_vars=tuple(sorted(used_refs)),
                        immediate=False,
                        cyclic=bool(cyc),
                    )
            else:
                is_immediate = op in (":=", "::=")
                init_visiting = frozenset() if is_immediate else frozenset({name})
                used_refs = set()
                expanded, unres, cyc = _expand_expr_inner(
                    rhs,
                    variables,
                    env,
                    curdir=curdir,
                    visiting=init_visiting,
                    used_vars=used_refs,
                )
                variables[name] = MakeVar(
                    name=name,
                    raw=rhs,
                    expanded=expanded,
                    source=resolved,
                    line=line_no,
                    known=not unres,
                    unresolved_refs=tuple(dict.fromkeys(unres)),
                    referenced_vars=tuple(sorted(used_refs)),
                    immediate=is_immediate,
                    cyclic=bool(cyc),
                )


def _extract_bsc_flags(tokens: list[str], info: StaticMakeInfo, src: Path, line_no: int) -> None:
    idx = 0
    while idx < len(tokens):
        tok = tokens[idx]
        idx += 1
        if tok == "-cpp":
            info.bsc_cpp = True
            prov = Provenance("flows.bsc.cpp", True, str(src), line_no)
            info.provenance.append(prov)
            info.bsc_provenance.add(prov)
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
                    _record_define(
                        info.bsc_defines,
                        sub[2:],
                        info.provenance,
                        src,
                        line_no,
                        info.bsc_provenance,
                    )
                elif sub == "-D" and sub_i < len(sub_toks):
                    _record_define(
                        info.bsc_defines,
                        sub_toks[sub_i],
                        info.provenance,
                        src,
                        line_no,
                        info.bsc_provenance,
                    )
                    sub_i += 1
        elif tok == "-D" and idx < len(tokens):
            _record_define(
                info.bsc_defines,
                tokens[idx],
                info.provenance,
                src,
                line_no,
                info.bsc_provenance,
            )
            idx += 1
        elif tok.startswith("-D") and len(tok) > 2:
            _record_define(
                info.bsc_defines,
                tok[2:],
                info.provenance,
                src,
                line_no,
                info.bsc_provenance,
            )
        elif tok == "-p" and idx < len(tokens):
            for entry in tokens[idx].split(":"):
                if entry and entry not in info.bsc_search_paths:
                    info.bsc_search_paths.append(entry)
            idx += 1
        elif tok == "-g" and idx < len(tokens):
            if not info.bsc_top_module:
                info.bsc_top_module = tokens[idx]
                prov = Provenance("tb.top", tokens[idx], str(src), line_no)
                info.provenance.append(prov)
                info.bsc_provenance.add(prov)
            idx += 1
        elif tok.endswith((".c", ".cc", ".cpp")) and tok not in info.bsc_c_sources:
            info.bsc_c_sources.append(tok)


def _record_define(
    target: dict[str, str | bool],
    raw: str,
    provenance: list[Provenance],
    src: Path,
    line_no: int,
    bsc_provenance: set[Provenance] | None = None,
) -> None:
    name = raw.split("=", 1)[0].strip()
    if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", name):
        return
    if "=" in raw:
        k, v = raw.split("=", 1)
        target[k] = v
    else:
        target[raw] = True
    prov = Provenance("rtl.defines", raw, str(src), line_no)
    provenance.append(prov)
    if bsc_provenance is not None:
        bsc_provenance.add(prov)


def parse_makefile_static(
    makefile: Path, *, env: Mapping[str, str] | None = None
) -> StaticMakeInfo:
    """Statically parse `makefile` and its included `.mk` files with zero execution."""
    resolved = makefile.resolve()
    curdir = resolved.parent
    env_map = dict(os.environ if env is None else env)
    info = StaticMakeInfo(makefile=resolved)
    variables: dict[str, MakeVar] = {}
    include_budget = [256]
    seen_limit_failures: set[UnresolvedItem] = set()
    _parse_makefile_file(
        resolved,
        curdir=curdir,
        variables=variables,
        env=env_map,
        info=info,
        active_includes=set(),
        include_budget=include_budget,
        seen_limit_failures=seen_limit_failures,
    )

    # Re-expand deferred (`=`) variables once all includes have been read (never `:=`/`::=`).
    for _ in range(2):
        for name, mv in list(variables.items()):
            if mv.immediate:
                continue
            used_refs: set[str] = set()
            exp, unres, cyc = _expand_expr_inner(
                mv.raw,
                variables,
                env_map,
                curdir=curdir,
                visiting=frozenset({name}),
                used_vars=used_refs,
            )
            variables[name] = MakeVar(
                name=name,
                raw=mv.raw,
                expanded=exp,
                source=mv.source,
                line=mv.line,
                known=not unres,
                unresolved_refs=tuple(dict.fromkeys(unres)),
                referenced_vars=tuple(sorted(used_refs)),
                immediate=False,
                cyclic=bool(cyc),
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
    recipe_used_vars: set[str] = set()
    recipe_budget_hit = False
    for src, line_no, raw_recipe in info.recipes:
        exp_recipe, unres = _expand_expr(
            raw_recipe, variables, env_map, curdir=curdir, used_vars=recipe_used_vars
        )
        if "__expansion_budget__" in unres:
            recipe_budget_hit = True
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
    imported_or_referenced_vars: set[str] = set(recipe_used_vars)
    for var_name, mv in variables.items():
        if _is_imported_make_var(var_name):
            imported_or_referenced_vars.add(var_name)
            if not mv.immediate:
                imported_or_referenced_vars.update(mv.referenced_vars)

    seen_unres: set[str] = {u.name for u in info.unresolved}
    for var_name, mv in variables.items():
        if mv.cyclic and var_name in imported_or_referenced_vars and var_name not in seen_unres:
            seen_unres.add(var_name)
            info.unresolved.append(
                UnresolvedItem(
                    kind="make_var",
                    name=var_name,
                    reason=f"Makefile variable `{var_name}` has a recursive reference cycle.",
                    source=str(mv.source),
                    line=mv.line,
                )
            )
        if (
            "__expansion_budget__" in mv.unresolved_refs
            and var_name in imported_or_referenced_vars
            and "__expansion_budget__" not in seen_unres
        ):
            seen_unres.add("__expansion_budget__")
            info.unresolved.append(
                UnresolvedItem(
                    kind="make_var",
                    name="__expansion_budget__",
                    reason=f"Makefile variable `{var_name}` expansion exceeded maximum budget.",
                    source=str(mv.source),
                    line=mv.line,
                )
            )
    if recipe_budget_hit and "__expansion_budget__" not in seen_unres:
        seen_unres.add("__expansion_budget__")
        info.unresolved.append(
            UnresolvedItem(
                kind="make_var",
                name="__expansion_budget__",
                reason="Makefile recipe expansion exceeded maximum budget.",
                source=str(resolved),
            )
        )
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
