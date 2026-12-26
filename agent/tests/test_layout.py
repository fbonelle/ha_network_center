"""The shape of the code: what each folder may read, and that every part says what it is for."""

from __future__ import annotations

import ast
import unittest
from pathlib import Path

import hnc_agent

ROOT = Path(hnc_agent.__file__).parent
# The shared folder is a link in the repository, a copy in the image.
MODULES = sorted(ROOT.rglob("*.py", recurse_symlinks=True))
# Each folder reads itself and those before it; the modules at the top put them together.
ORDER = ("probes", "core", "links", "functions", "wifi", "")


def layer(path: Path) -> str:
    """The folder of a module, empty for those at the top."""
    return path.relative_to(ROOT).parts[0] if path.parent != ROOT else ""


def reads(path: Path) -> set[str]:
    """The folders of the agent a module imports from."""
    found = set()
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if not isinstance(node, ast.ImportFrom) or not node.level:
            continue
        base = path.parent if node.level == 1 else path.parents[node.level - 1]
        for name in [node.module] if node.module else [alias.name for alias in node.names]:
            target = base.joinpath(*name.split("."))
            if target.is_dir() or target.with_suffix(".py").is_file():
                found.add(target.relative_to(ROOT).parts[0] if target.is_dir() or target.parent != ROOT else "")
            else:
                # A name the package itself holds, such as its version.
                found.add(layer(base / "__init__.py") if base != ROOT else "package")
    return found - {"package"}


class Layout(unittest.TestCase):
    def test_each_folder_reads_only_those_before_it(self) -> None:
        for path in MODULES:
            here = ORDER.index(layer(path))
            for other in reads(path):
                self.assertLessEqual(ORDER.index(other), here, f"{path.relative_to(ROOT)} reads {other or 'the top'}/")

    def test_every_module_class_and_public_function_says_what_it_is_for(self) -> None:
        silent = []
        for path in MODULES:
            tree = ast.parse(path.read_text(encoding="utf-8"))
            if ast.get_docstring(tree) is None:
                silent.append(str(path.relative_to(ROOT)))
            holders = [tree, *(node for node in tree.body if isinstance(node, ast.ClassDef))]
            for holder in holders:
                for node in holder.body:
                    if isinstance(node, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)) and not node.name.startswith("_") and (
                            ast.get_docstring(node) is None):
                        silent.append(f"{path.relative_to(ROOT)}: {node.name}")
        self.assertEqual(silent, [])


if __name__ == "__main__":
    unittest.main()
