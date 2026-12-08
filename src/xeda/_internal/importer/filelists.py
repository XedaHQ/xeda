"""Parser for HDL filelists (`.f`, `.flist`, `.vc`)."""

from __future__ import annotations

import os
import re
import shlex
from dataclasses import dataclass, field
from pathlib import Path

from .model import Provenance, UnresolvedItem

_ENV_VAR_RE = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}|\$([A-Za-z_][A-Za-z0-9_]*)")
_BLOCK_COMMENT_RE = re.compile(r"/\*.*?\*/", re.DOTALL)


@dataclass
class FilelistInfo:
    """Parsed contents of one or more HDL filelists."""

    files: list[Path] = field(default_factory=list)
    incdirs: list[Path] = field(default_factory=list)
    libdirs: list[Path] = field(default_factory=list)
    defines: dict[str, str | bool] = field(default_factory=dict)
    provenance: list[Provenance] = field(default_factory=list)
    unresolved: list[UnresolvedItem] = field(default_factory=list)


def _expand_vars(
    token: str,
    *,
    source: Path,
    line_no: int,
    unresolved: list[UnresolvedItem],
) -> tuple[str, bool]:
    had_unresolved = False

    def _repl(match: re.Match[str]) -> str:
        nonlocal had_unresolved
        var = match.group(1) or match.group(2)
        val = os.environ.get(var)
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
    _visited: set[Path] | None = None,
) -> FilelistInfo:
    """Parse a `.f` / `.flist` / `.vc` file without executing anything."""
    info = FilelistInfo()
    resolved = path.resolve()
    visited = _visited if _visited is not None else set()
    if resolved in visited or not resolved.is_file():
        return info
    visited.add(resolved)

    root = (base_dir or resolved.parent).resolve()
    raw = resolved.read_text(encoding="utf-8", errors="replace")
    raw = _BLOCK_COMMENT_RE.sub("", raw)

    for line_no, raw_line in enumerate(raw.splitlines(), start=1):
        line = re.sub(r"(?://|#).*$", "", raw_line).strip()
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
                        item, source=resolved, line_no=line_no, unresolved=info.unresolved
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
                        item, source=resolved, line_no=line_no, unresolved=info.unresolved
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
                    tokens[idx], source=resolved, line_no=line_no, unresolved=info.unresolved
                )
                idx += 1
                if not bad:
                    inc = (root / expanded).resolve()
                    if inc not in info.incdirs:
                        info.incdirs.append(inc)
                continue

            if tok.startswith("-I") and len(tok) > 2:
                expanded, bad = _expand_vars(
                    tok[2:], source=resolved, line_no=line_no, unresolved=info.unresolved
                )
                if not bad:
                    inc = (root / expanded).resolve()
                    if inc not in info.incdirs:
                        info.incdirs.append(inc)
                continue

            if tok == "-D" and idx < len(tokens):
                item, bad = _expand_vars(
                    tokens[idx], source=resolved, line_no=line_no, unresolved=info.unresolved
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
                    tok[2:], source=resolved, line_no=line_no, unresolved=info.unresolved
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
                    nested_raw, source=resolved, line_no=line_no, unresolved=info.unresolved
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
                    sub = parse_filelist(
                        nested_path,
                        base_dir=nested_path.parent if tok == "-F" else root,
                        _visited=visited,
                    )
                    for f in sub.files:
                        if f not in info.files:
                            info.files.append(f)
                    for d in sub.incdirs:
                        if d not in info.incdirs:
                            info.incdirs.append(d)
                    for d in sub.libdirs:
                        if d not in info.libdirs:
                            info.libdirs.append(d)
                    info.defines.update(sub.defines)
                    info.provenance.extend(sub.provenance)
                    info.unresolved.extend(sub.unresolved)
                continue

            if tok in ("-y", "-v") and idx < len(tokens):
                expanded, bad = _expand_vars(
                    tokens[idx], source=resolved, line_no=line_no, unresolved=info.unresolved
                )
                idx += 1
                if not bad:
                    p = (root / expanded).resolve()
                    if tok == "-y" and p not in info.libdirs:
                        info.libdirs.append(p)
                    elif tok == "-v" and p not in info.files:
                        info.files.append(p)
                continue

            if tok.startswith("-") or tok.startswith("+"):
                continue

            expanded, bad = _expand_vars(
                tok, source=resolved, line_no=line_no, unresolved=info.unresolved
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
