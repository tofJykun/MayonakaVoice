"""Audit standard library imports used by the independently installed language frontends."""
from __future__ import annotations

import ast
from collections import defaultdict
from pathlib import Path
import sys
import zipfile


def stdlib_imports(path):
    """Find absolute imports without importing or executing any of the installed packages."""
    tree = ast.parse(path.read_bytes(), filename=path.name)
    result = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names = [a.name for a in node.names]
        elif isinstance(node, ast.ImportFrom) and not node.level and node.module:
            names = [node.module]
        else:
            continue
        result.update(name.split(".", 1)[0] for name in names)
    return result & sys.stdlib_module_names


def contents(executable):
    """Inspect the shipped binary directly, including the bootstrap zip and .pyd extensions."""
    from PyInstaller.archive.readers import CArchiveReader
    bundle = CArchiveReader(str(executable))
    toc = bundle.open_embedded_archive("PYZ.pyz").toc
    modules = {k.split(".", 1)[0] for k in toc}
    if any(row[-1] in ("b", "x", "Z") for row in bundle.toc.values()):
        raise ValueError("Unexpected self-extracting executable")
    folder = Path(executable).parent / "AppRuntime"
    for path in folder.glob("*.pyd"):
        modules.add(path.name.split(".", 1)[0])
    with zipfile.ZipFile(folder / "base_library.zip") as z:
        modules.update(k.split("/", 1)[0].split(".", 1)[0] for k in z.namelist())
    return modules | set(sys.builtin_module_names)


def check_runtime(runtime, modules):
    missing = defaultdict(set)
    inspected = 0
    for path in runtime.rglob("*.py"):
        inspected += 1
        for key in stdlib_imports(path) - modules:
            missing[key].add(path.relative_to(runtime).as_posix())
    if not inspected:
        raise ValueError("No external modules in the language runtime")
    if missing:
        details = ", ".join(f"{name} ({sorted(files)[0]})" for name, files in sorted(missing.items()))
        raise ValueError("Missing standard library imports in frozen app: " + details)
    return inspected


def verify(executable, runtime):
    found = check_runtime(runtime, contents(executable))
    print("Checked Python standard library coverage for", found, "external modules.", flush=True)
    return found


if __name__ == "__main__":
    root = Path(__file__).resolve().parents[1]
    verify(root / "MayonakaVoice.exe", root / "release/MayonakaVoice/Runtime")
