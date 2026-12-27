#!/usr/bin/env python3
"""Build the self-contained desk CLI zip embedded into generated INSTALL.md.

The zip is a Python zipapp: it contains the ``agentdesk`` package plus the pure-Python
PyYAML implementation. It uses only the Python standard library for HTTP, so once the
zip is extracted no extra package installation is needed (Python 3.9+ is required).
"""

from __future__ import annotations

import importlib.metadata
import pathlib
import zipfile

ROOT = pathlib.Path(__file__).resolve().parent.parent
OUT = ROOT / "agentdesk" / "desk_bundle.zip"

MAIN = """import sys
from agentdesk.cli import main

if __name__ == "__main__":
    sys.exit(main())
"""


def add_package(zf: zipfile.ZipFile, base: pathlib.Path, arc_root: str, packed: set[str]) -> None:
    for path in sorted(base.rglob("*")):
        if not path.is_file():
            continue
        if "__pycache__" in path.parts or path.suffix in (".pyc", ".so", ".pyd", ".zip"):
            continue
        if path.suffix != ".py" and not (arc_root == "agentdesk" and path.name == "INSTALL.template.md"):
            continue
        if arc_root == "yaml" and path.name == "cyaml.py":
            continue
        arc = (pathlib.PurePosixPath(arc_root) / path.relative_to(base).as_posix()).as_posix()
        if arc in packed:
            continue
        packed.add(arc)
        zf.write(path, arc)


def _yaml_license() -> bytes | None:
    try:
        dist = importlib.metadata.distribution("PyYAML")
    except importlib.metadata.PackageNotFoundError:
        return None
    for candidate in pathlib.Path(dist._path).rglob("LICENSE*"):
        if candidate.is_file():
            return candidate.read_bytes()
    return None


def main() -> int:
    import yaml

    yaml_base = pathlib.Path(yaml.__file__).resolve().parent
    packed: set[str] = set()
    OUT.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(OUT, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as zf:
        zf.writestr("__main__.py", MAIN)
        packed.add("__main__.py")
        add_package(zf, ROOT / "agentdesk", "agentdesk", packed)
        add_package(zf, yaml_base, "yaml", packed)
        license_text = _yaml_license()
        if license_text:
            zf.writestr("licenses/PyYAML-LICENSE", license_text)
            packed.add("licenses/PyYAML-LICENSE")
    print(f"wrote {OUT} ({OUT.stat().st_size} bytes, {len(packed)} entries)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
