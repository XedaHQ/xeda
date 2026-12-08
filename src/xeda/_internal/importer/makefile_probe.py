"""Opt-in Tier 2 Makefile probing via GNU Make `$(info ...)` and `make -n -B`.

Never runs by default; callers must pass `--probe-make` explicitly.
"""

from __future__ import annotations

import shutil
import subprocess
import tempfile
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Sequence

from ..proc_utils import run_child
from ..utils import replacing_file

_QUERY_VARS = (
    "TOPFILE",
    "BSVFILE",
    "TOPMODULE",
    "TOP_MODULE",
    "BSC_PATH",
    "BSV_PATH",
    "BSC_COMP_FLAGS",
    "BSC_COMPILATION_FLAGS",
    "VERILOG_SOURCES",
    "VHDL_SOURCES",
    "TOPLEVEL",
    "MODULE",
    "REPO",
)

_VAR_PREFIX = "__XEDA_VAR__"

PROBE_WARNING = (
    "`--probe-make` invokes `make` (a variable query and optional `make -n -B`), which can "
    "execute `$(shell ...)` expressions inside the Makefile."
)


@dataclass
class MakeProbeResult:
    """Output of probing a Makefile with `make`."""

    variables: dict[str, str] = field(default_factory=dict)
    dry_run_lines: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


def _run_with_timeout(
    cmd: Sequence[str], *, cwd: Path, timeout: float
) -> subprocess.CompletedProcess[str]:
    timed_out = threading.Event()
    timer = threading.Timer(timeout, timed_out.set)
    timer.daemon = True
    timer.start()
    try:
        return run_child(
            list(cmd),
            cwd=cwd,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            canceled=timed_out.is_set,
        )
    finally:
        timer.cancel()


def probe_makefile(
    makefile: Path,
    *,
    targets: Sequence[str] = (),
    timeout: float = 15.0,
) -> MakeProbeResult:
    """Probe `makefile` using Make's `$(info ...)` (no shell interpolation) and `make -n -B`."""
    result = MakeProbeResult(warnings=[PROBE_WARNING])
    make_bin = shutil.which("make")
    if not make_bin:
        result.warnings.append("`make` was not found on PATH; skipping `--probe-make`.")
        return result

    make_dir = makefile.resolve().parent
    with tempfile.TemporaryDirectory(prefix="xeda_make_probe_") as tmp_dir:
        query_mk = Path(tmp_dir) / "xeda_query.mk"
        # Pure Make-side `$(info ...)` avoids shell quoting breaks on apostrophes/quotes/spaces.
        lines = [".PHONY: __xeda_dump_vars__", "__xeda_dump_vars__:"]
        for var in _QUERY_VARS:
            lines.append(f"\t@$(info {_VAR_PREFIX}{var}=$({var}))")
        lines.append("\t@:")
        with replacing_file(query_mk, "w", encoding="utf-8") as fh:
            fh.write("\n".join(lines) + "\n")

        try:
            proc = _run_with_timeout(
                [make_bin, "-s", "-f", makefile.name, "-f", str(query_mk), "__xeda_dump_vars__"],
                cwd=make_dir,
                timeout=timeout,
            )
            if proc.returncode == 0:
                for raw_line in (proc.stdout or "").splitlines():
                    if raw_line.startswith(_VAR_PREFIX) and "=" in raw_line:
                        rest = raw_line[len(_VAR_PREFIX) :]
                        k, v = rest.split("=", 1)
                        if v.strip():
                            result.variables[k.strip()] = v.strip()
            else:
                result.warnings.append(
                    f"`make` variable probe exited with status {proc.returncode}."
                )
        except Exception as exc:
            result.warnings.append(f"`make` variable probe failed: {exc}")

        if targets:
            try:
                proc2 = _run_with_timeout(
                    [make_bin, "-n", "-B", "-f", makefile.name, *targets],
                    cwd=make_dir,
                    timeout=timeout,
                )
                if proc2.returncode != 0:
                    err_line = next(
                        (ln.strip() for ln in (proc2.stderr or "").splitlines() if ln.strip()),
                        f"exit status {proc2.returncode}",
                    )
                    result.warnings.append(f"`make -n -B {' '.join(targets)}` failed: {err_line}")
                elif proc2.stdout:
                    result.dry_run_lines = [
                        ln.strip() for ln in proc2.stdout.splitlines() if ln.strip()
                    ]
            except Exception as exc:
                result.warnings.append(f"`make -n -B` failed: {exc}")

    return result
