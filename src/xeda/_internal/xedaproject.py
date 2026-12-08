"""Find the project file: `xedaproject.yaml`, `xedaproject.yml` or `xedaproject.toml`.

`xeda._internal.project.Project` reads the file."""

from __future__ import annotations

import json
import os
from pathlib import Path

from xeda.errors import ProjectError

PROJECT_FILE_NAMES = ("xedaproject.yaml", "xedaproject.yml", "xedaproject.toml")


def find_default_xedaproject(directory: str | Path = ".") -> Path | None:
    """Return the sole conventional project file in `directory`, if present.

    Raise `ProjectError` (`several_project_files`) when `directory` holds more than one of
    `PROJECT_FILE_NAMES`.
    """
    directory = Path(directory)
    found = [directory / name for name in PROJECT_FILE_NAMES if (directory / name).exists()]
    if len(found) > 1:
        names = ", ".join(path.name for path in found)
        raise ProjectError(
            f"Multiple project files found in {directory}: {names}; keep one project file",
            code="several_project_files",
            path=directory,
        )
    return found[0] if found else None


def resolve_project_file(
    given: str | Path | None = None, directory: str | Path = "."
) -> Path | None:
    """Return the project file that a launch reads, the same for a local and a remote launch.

    It is the file `given` (which must exist; `""` is no file given), else the sole conventional
    project file in `directory`, else `None`. A missing file `given` and an ambiguous directory
    raise `ProjectError`."""
    if given:
        path = Path(given)
        if not path.exists():
            raise ProjectError(
                f'Cannot open project file "{given}": no such file',
                code="project_file_not_found",
                path=path,
            )
        return path
    return find_default_xedaproject(directory)


def _read_project_file_entries(project_path: Path) -> list[tuple[Path, str]]:
    """Read only `{file: ...}` entries from `project_path` without failing on invalid files."""
    suffix = project_path.suffix
    try:
        if suffix in (".yaml", ".yml"):
            from .yaml_loader import load_yaml

            data = load_yaml(project_path)
        elif suffix == ".toml":
            import tomllib

            with project_path.open("rb") as f:
                data = tomllib.load(f)
        elif suffix == ".json":
            with project_path.open(encoding="utf-8") as f:
                data = json.load(f)
        else:
            return []
    except Exception:
        return []
    if not isinstance(data, dict):
        return []
    designs = data.get("designs")
    if not isinstance(designs, list):
        return []
    root = project_path.parent.resolve()
    entries: list[tuple[Path, str]] = []
    for item in designs:
        if not isinstance(item, dict) or "file" not in item or not isinstance(item["file"], str):
            continue
        raw_file = item["file"]
        try:
            design_path = (root / raw_file).resolve()
        except (OSError, ValueError):
            continue
        # Derive the design name lightly: read `name` if it is a small YAML/TOML/JSON mapping,
        # falling back to the written file stem without `.xeda`.
        stem = Path(raw_file).stem.removesuffix(".xeda")
        name = stem
        if design_path.is_file():
            try:
                if design_path.suffix in (".yaml", ".yml"):
                    from .yaml_loader import load_yaml

                    declared = load_yaml(design_path)
                elif design_path.suffix == ".toml":
                    import tomllib

                    with design_path.open("rb") as df:
                        declared = tomllib.load(df)
                elif design_path.suffix == ".json":
                    with design_path.open(encoding="utf-8") as df:
                        declared = json.load(df)
                else:
                    declared = None
                if isinstance(declared, dict) and isinstance(declared.get("name"), str):
                    name = declared["name"]
            except Exception:
                pass
        entries.append((design_path, name))
    return entries


def find_parent_project_for_design(
    design_file: str | Path, *, start_dir: Path
) -> tuple[Path, str] | None:
    """Look above `start_dir` (stopping at `.git`) for a project file listing `design_file`.

    Returns `(project_path, design_name)` when a parent project references `design_file`, else
    `None`. Never raises on malformed parent files and never inspects `start_dir` itself.
    """
    try:
        target = Path(design_file).resolve()
        current = start_dir.resolve()
    except OSError:
        return None
    if (current / ".git").exists():
        return None
    for parent in current.parents:
        found = [parent / name for name in PROJECT_FILE_NAMES if (parent / name).is_file()]
        if len(found) == 1:
            project_path = found[0]
            for ref_path, design_name in _read_project_file_entries(project_path):
                if ref_path == target:
                    return project_path, design_name
        if (parent / ".git").exists():
            break
    return None


def parent_project_hint(design_file: str | Path, *, start_dir: Path) -> str | None:
    """Return an informational hint when a parent project file lists `design_file`, else None."""
    match = find_parent_project_for_design(design_file, start_dir=start_dir)
    if match is None:
        return None
    project_path, design_name = match
    rel = Path(os.path.relpath(project_path, start_dir.resolve()))
    return (
        f"Parent project {rel} lists this design as {design_name!r}. "
        f"To inherit its shared flow settings and run root, pass "
        f"--xedaproject {rel} --design-name {design_name}."
    )
