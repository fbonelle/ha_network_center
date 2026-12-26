"""The folders of the integration keep one direction: each reads only those before it."""

from __future__ import annotations

import ast
import json
from pathlib import Path
from unittest import TestCase

from homeassistant.const import Platform

PACKAGE = Path(__file__).resolve().parents[2] / "custom_components" / "ha_network_center"
# From what depends on nothing to what brings everything together (docs/architecture.md). The
# platforms of Home Assistant, the setup and the configuration flow stay at the root and read any folder.
ORDER = ("probes", "model", "storage", "connectors", "sources", "agents", "inventory", "addresses", "alerts", "runtime", "history", "panel", "forms")
# The one file of the root every folder may read: it holds names and reads nothing.
SHARED = "const"


def read_folders(path: Path, folder: str) -> set[str]:
    """The folders, or the files of the root, one file imports from, whenever it does."""
    found = set()
    for node in ast.walk(ast.parse(path.read_text())):
        if isinstance(node, ast.ImportFrom) and node.level == 2:
            found.update([node.module.split(".")[0]] if node.module else [alias.name for alias in node.names])
    return found - {folder}


def used_integrations(path: Path) -> set[str]:
    """The integrations of Home Assistant one file imports when it runs, whenever it does."""
    found: set[str] = set()

    def visit(node: ast.AST) -> None:
        if isinstance(node, ast.If) and isinstance(node.test, ast.Name) and node.test.id == "TYPE_CHECKING":
            return
        if isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            parts = node.module.split(".")
            if parts[:2] == ["homeassistant", "components"]:
                found.update(parts[2:3] or [alias.name for alias in node.names])
        for child in ast.iter_child_nodes(node):
            visit(child)

    visit(ast.parse(path.read_text()))
    return found


class ManifestTests(TestCase):
    def test_each_integration_the_code_imports_is_declared(self):
        """What hassfest asks on the pull request: a declared integration has its libraries installed and starts first."""
        manifest = json.loads((PACKAGE / "manifest.json").read_text())
        declared = {*manifest["dependencies"], *manifest["after_dependencies"]}
        # Those Home Assistant always loads: its own platforms and its base integration.
        always = {*(platform.value for platform in Platform), "homeassistant"}
        for path in sorted(PACKAGE.rglob("*.py")):
            with self.subTest(file=path.relative_to(PACKAGE).as_posix()):
                self.assertLessEqual(used_integrations(path), declared | always)
        self.assertEqual(manifest["after_dependencies"], sorted(manifest["after_dependencies"]))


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
