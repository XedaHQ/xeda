"""Parser for HDL filelists (`.f`, `.flist`, `.vc`)."""

from __future__ import annotations

import os
import re
import shlex
from dataclasses import dataclass, field
from pathlib import Path
from typing import Mapping

from .model import Provenance, UnresolvedItem

_ENV_VAR_RE = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}|\$([A-Za-z_][A-Za-z0-9_]*)")
_BLOCK_COMMENT_RE = re.compile(r"/\*.*?\*/", re.DOTALL)


def _strip_block_comments(text: str) -> str:
    """Replace `/* ... */` comments outside quotes with spaces while preserving every newline."""
    out: list[str] = []
    in_single = False
    in_double = False
    in_block = False
    escaped = False
    idx = 0
    n = len(text)
    while idx < n:
        ch = text[idx]
        if in_block:
            if ch == "*" and idx + 1 < n and text[idx + 1] == "/":
                in_block = False
                out.append(" ")
                idx += 2
                continue
            if ch == "\n":
                out.append("\n")
            idx += 1
            continue
        if ch == "\n":
            in_single = False
            in_double = False
            escaped = False
            out.append("\n")
            idx += 1
            continue
        if escaped:
            escaped = False
            out.append(ch)
            idx += 1
            continue
        if ch == "\\" and not in_single:
            escaped = True
            out.append(ch)
            idx += 1
            continue
        if ch == "'" and not in_double:
            in_single = not in_single
        elif ch == '"' and not in_single:
            in_double = not in_double
        elif not in_single and not in_double:
            if ch == "/" and idx + 1 < n and text[idx + 1] == "*":
                in_block = True
                idx += 2
                continue
            if ch == "#" or (ch == "/" and idx + 1 < n and text[idx + 1] == "/"):
                while idx < n and text[idx] != "\n":
                    out.append(text[idx])
                    idx += 1
                continue
        out.append(ch)
        idx += 1
    return "".join(out)


def _strip_line_comment(line: str) -> str:
    """Strip `#` or `//` trailing comments outside quotes and backslash escapes."""
    in_single = False
    in_double = False
    escaped = False
    for idx, ch in enumerate(line):
        if escaped:
            escaped = False
            continue
        if ch == "\\" and not in_single:
            escaped = True
            continue
        if ch == "'" and not in_double:
            in_single = not in_single
        elif ch == '"' and not in_single:
            in_double = not in_double
        elif not in_single and not in_double:
            if ch == "#" or (ch == "/" and idx + 1 < len(line) and line[idx + 1] == "/"):
                return line[:idx]
    return line


@dataclass
class FilelistInfo:
    """Parsed contents of one or more HDL filelists."""

    files: list[Path] = field(default_factory=list)
    incdirs: list[Path] = field(default_factory=list)
    libdirs: list[Path] = field(default_factory=list)
    included_filelists: list[Path] = field(default_factory=list)
    defines: dict[str, str | bool] = field(default_factory=dict)
    provenance: list[Provenance] = field(default_factory=list)
    unresolved: list[UnresolvedItem] = field(default_factory=list)


def _expand_vars(
    token: str,
    *,
    source: Path,
    line_no: int,
    unresolved: list[UnresolvedItem],
    env: Mapping[str, str],
) -> tuple[str, bool]:
    had_unresolved = False

    def _repl(match: re.Match[str]) -> str:
        nonlocal had_unresolved
        var = match.group(1) or match.group(2)
        val = env.get(var)
        if val is None:
            had_unresolved = True
            unresolved.append(
                UnresolvedItem(
                    kind="env_var",
                    name=var,
                    reason=f"Environment variable ${var} referenced in {source.name} is not set.",
                    source=str(source),
                    line=line_no,
                )
            )
            return match.group(0)
        return val

    return _ENV_VAR_RE.sub(_repl, token), had_unresolved


def parse_filelist(
    path: Path,
    *,
    base_dir: Path | None = None,
    env: Mapping[str, str] | None = None,
    _active: set[tuple[Path, Path]] | None = None,
    _cache: dict[tuple[Path, Path], FilelistInfo] | None = None,
    _cycle_flag: list[bool] | None = None,
    _budget: list[int] | None = None,
) -> FilelistInfo:
    """Parse a `.f` / `.flist` / `.vc` file without executing anything."""
    info = FilelistInfo()
    resolved = path.resolve()
    root = (base_dir or resolved.parent).resolve()
    env_map = os.environ if env is None else env
    active = _active if _active is not None else set()
    cache = _cache if _cache is not None else {}
    budget = _budget if _budget is not None else [1024]
    key = (resolved, root)
    if key in cache:
        return cache[key]
    if key in active:
        if _cycle_flag is not None:
            _cycle_flag[0] = True
        return info
    if not resolved.is_file():
        return info
    if budget[0] <= 0:
        info.unresolved.append(
            UnresolvedItem(
                kind="filelist",
                name=str(resolved.name),
                reason="Filelist include graph exceeded maximum visit budget (possible cycle).",
                source=str(resolved),
            )
        )
        if _cycle_flag is not None:
            _cycle_flag[0] = True
        return info
    budget[0] -= 1
    active.add(key)
    local_cycle = [False]

    try:
        res = _parse_filelist_body(
            resolved,
            root=root,
            env_map=env_map,
            active=active,
            cache=cache,
            cycle_flag=local_cycle,
            budget=budget,
            info=info,
        )
        if not local_cycle[0]:
            cache[key] = res
        elif _cycle_flag is not None:
            _cycle_flag[0] = True
        return res
    finally:
        active.discard(key)


def _parse_filelist_body(
    resolved: Path,
    *,
    root: Path,
    env_map: Mapping[str, str],
    active: set[tuple[Path, Path]],
    cache: dict[tuple[Path, Path], FilelistInfo],
    cycle_flag: list[bool],
    budget: list[int],
    info: FilelistInfo,
) -> FilelistInfo:
    raw = resolved.read_text(encoding="utf-8", errors="replace")
    raw = _strip_block_comments(raw)

    for line_no, raw_line in enumerate(raw.splitlines(), start=1):
        line = _strip_line_comment(raw_line).strip()
        if not line:
            continue
        try:
            tokens = shlex.split(line)
        except ValueError:
            tokens = line.split()

        idx = 0
        while idx < len(tokens):
            tok = tokens[idx]
            idx += 1

            if tok.startswith("+incdir+"):
                for item in tok[len("+incdir+") :].split("+"):
                    if not item:
                        continue
                    expanded, bad = _expand_vars(
                        item,
                        source=resolved,
                        line_no=line_no,
                        unresolved=info.unresolved,
                        env=env_map,
                    )
                    if not bad:
                        inc = (root / expanded).resolve()
                        if inc not in info.incdirs:
                            info.incdirs.append(inc)
                            info.provenance.append(
                                Provenance("rtl.includes", str(inc), str(resolved), line_no)
                            )
                continue

            if tok.startswith("+define+"):
                for item in tok[len("+define+") :].split("+"):
                    if not item:
                        continue
                    expanded, bad = _expand_vars(
                        item,
                        source=resolved,
                        line_no=line_no,
                        unresolved=info.unresolved,
                        env=env_map,
                    )
                    if bad:
                        continue
                    if "=" in expanded:
                        k, v = expanded.split("=", 1)
                        info.defines[k] = v
                    else:
                        info.defines[expanded] = True
                    info.provenance.append(
                        Provenance("rtl.defines", expanded, str(resolved), line_no)
                    )
                continue

            if tok in ("-I", "+incdir") and idx < len(tokens):
                expanded, bad = _expand_vars(
                    tokens[idx],
                    source=resolved,
                    line_no=line_no,
                    unresolved=info.unresolved,
                    env=env_map,
                )
                idx += 1
                if not bad:
                    inc = (root / expanded).resolve()
                    if inc not in info.incdirs:
                        info.incdirs.append(inc)
                continue

            if tok.startswith("-I") and len(tok) > 2:
                expanded, bad = _expand_vars(
                    tok[2:],
                    source=resolved,
                    line_no=line_no,
                    unresolved=info.unresolved,
                    env=env_map,
                )
                if not bad:
                    inc = (root / expanded).resolve()
                    if inc not in info.incdirs:
                        info.incdirs.append(inc)
                continue

            if tok == "-D" and idx < len(tokens):
                item, bad = _expand_vars(
                    tokens[idx],
                    source=resolved,
                    line_no=line_no,
                    unresolved=info.unresolved,
                    env=env_map,
                )
                idx += 1
                if not bad:
                    if "=" in item:
                        k, v = item.split("=", 1)
                        info.defines[k] = v
                    else:
                        info.defines[item] = True
                continue

            if tok.startswith("-D") and len(tok) > 2:
                item, bad = _expand_vars(
                    tok[2:],
                    source=resolved,
                    line_no=line_no,
                    unresolved=info.unresolved,
                    env=env_map,
                )
                if not bad:
                    if "=" in item:
                        k, v = item.split("=", 1)
                        info.defines[k] = v
                    else:
                        info.defines[item] = True
                continue

            if tok in ("-f", "-F") and idx < len(tokens):
                nested_raw = tokens[idx]
                idx += 1
                expanded, bad = _expand_vars(
                    nested_raw,
                    source=resolved,
                    line_no=line_no,
                    unresolved=info.unresolved,
                    env=env_map,
                )
                if not bad:
                    nested_base = resolved.parent if tok == "-F" else root
                    nested_path = (nested_base / expanded).resolve()
                    if not nested_path.is_file():
                        info.unresolved.append(
                            UnresolvedItem(
                                kind="filelist",
                                name=expanded,
                                reason=f"Included filelist `{expanded}` not found.",
                                source=str(resolved),
                                line=line_no,
                            )
                        )
                        continue
                    if nested_path not in info.included_filelists:
                        info.included_filelists.append(nested_path)
                    sub = parse_filelist(
                        nested_path,
                        base_dir=nested_path.parent if tok == "-F" else root,
                        env=env_map,
                        _active=active,
                        _cache=cache,
                        _cycle_flag=cycle_flag,
                        _budget=budget,
                    )
                    seen_included = set(info.included_filelists)
                    seen_files = set(info.files)
                    seen_incdirs = set(info.incdirs)
                    seen_libdirs = set(info.libdirs)
                    seen_prov = set(info.provenance)
                    seen_unres = set(info.unresolved)
                    for nf in sub.included_filelists:
                        if nf not in seen_included:
                            seen_included.add(nf)
                            info.included_filelists.append(nf)
                    for f in sub.files:
                        if f not in seen_files:
                            seen_files.add(f)
                            info.files.append(f)
                    for d in sub.incdirs:
                        if d not in seen_incdirs:
                            seen_incdirs.add(d)
                            info.incdirs.append(d)
                    for d in sub.libdirs:
                        if d not in seen_libdirs:
                            seen_libdirs.add(d)
                            info.libdirs.append(d)
                    info.defines.update(sub.defines)
                    for prov in sub.provenance:
                        if prov not in seen_prov:
                            seen_prov.add(prov)
                            info.provenance.append(prov)
                    for unres in sub.unresolved:
                        if unres not in seen_unres:
                            seen_unres.add(unres)
                            info.unresolved.append(unres)
                continue

            if tok in ("-y", "-v") and idx < len(tokens):
                expanded, bad = _expand_vars(
                    tokens[idx],
                    source=resolved,
                    line_no=line_no,
                    unresolved=info.unresolved,
                    env=env_map,
                )
                idx += 1
                if not bad:
                    p = (root / expanded).resolve()
                    if tok == "-y" and p not in info.libdirs:
                        info.libdirs.append(p)
                    elif tok == "-v":
                        if not p.is_file():
                            info.unresolved.append(
                                UnresolvedItem(
                                    kind="source",
                                    name=expanded,
                                    reason=f"Source file `{expanded}` listed via `-v` in {resolved.name} does not exist.",
                                    source=str(resolved),
                                    line=line_no,
                                )
                            )
                        elif p not in info.files:
                            info.files.append(p)
                continue

            if tok.startswith("-") or tok.startswith("+"):
                continue

            expanded, bad = _expand_vars(
                tok,
                source=resolved,
                line_no=line_no,
                unresolved=info.unresolved,
                env=env_map,
            )
            if not bad:
                f = (root / expanded).resolve()
                if not f.is_file():
                    info.unresolved.append(
                        UnresolvedItem(
                            kind="source",
                            name=expanded,
                            reason=f"Source file `{expanded}` listed in {resolved.name} does not exist.",
                            source=str(resolved),
                            line=line_no,
                        )
                    )
                elif f not in info.files:
                    info.files.append(f)
                    info.provenance.append(
                        Provenance("rtl.sources", str(f), str(resolved), line_no)
                    )

    return info
