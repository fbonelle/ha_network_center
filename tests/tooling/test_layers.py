"""The folders of the integration keep one direction: each reads only those before it."""

from __future__ import annotations

import ast
from pathlib import Path
from unittest import TestCase

PACKAGE = Path(__file__).resolve().parents[2] / "custom_components" / "ha_network_center"
# From what depends on nothing to what brings everything together (docs/architecture.md). The
# platforms of Home Assistant, the setup and the configuration flow stay at the root and read any folder.
ORDER = ("model", "storage", "connectors", "sources", "inventory", "addresses", "alerts", "runtime", "history", "panel", "forms")
# The one file of the root every folder may read: it holds names and reads nothing.
SHARED = "const"


def read_folders(path: Path, folder: str) -> set[str]:
    """The folders, or the files of the root, one file imports from, whenever it does."""
    found = set()
    for node in ast.walk(ast.parse(path.read_text())):
        if isinstance(node, ast.ImportFrom) and node.level == 2:
            found.update([node.module.split(".")[0]] if node.module else [alias.name for alias in node.names])
    return found - {folder}


class LayerTests(TestCase):
    def test_each_folder_reads_only_those_before_it(self):
        for rank, folder in enumerate(ORDER):
            allowed = {*ORDER[:rank], SHARED}
            for path in sorted((PACKAGE / folder).glob("*.py")):
                with self.subTest(file=f"{folder}/{path.name}"):
                    self.assertLessEqual(read_folders(path, folder), allowed)

    def test_every_folder_of_code_is_in_the_order_and_says_what_it_holds(self):
        folders = {path.parent.name for path in PACKAGE.glob("*/*.py")}
        self.assertEqual(folders, set(ORDER))
        for folder in ORDER:
            self.assertTrue(ast.get_docstring(ast.parse((PACKAGE / folder / "__init__.py").read_text())), folder)

    def test_the_shared_names_read_nothing_of_the_integration(self):
        tree = ast.parse((PACKAGE / f"{SHARED}.py").read_text())
        self.assertFalse([node for node in ast.walk(tree) if isinstance(node, ast.ImportFrom) and node.level])
