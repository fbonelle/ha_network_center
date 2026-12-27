"""The words a reader meets are the ones of the product, not those of its code.

The integration was first named after the topology of a network, and its code still is: the
commands, the address of a view and the key of a backup carry the word, and changing them would
break dashboards and backups. A reader, though, is told of the network and of its tree: no text of
a catalog, no line of a log and no answer of a command says "topology".
"""

import ast
import json
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
WORD = re.compile(r"topol|топол", re.IGNORECASE)
# The code a command answers with, which a log may name as the reason of a refusal.
CODES = re.compile(r"\binvalid_topology\b")


def texts(node, path=()):
    """Every text of a catalog with the path of its key."""
    for key, value in node.items():
        if isinstance(value, str):
            yield ".".join((*path, key)), value
        elif isinstance(value, dict):
            yield from texts(value, (*path, key))


class PlainWordTests(unittest.TestCase):
    def test_no_text_of_home_assistant_says_topology(self):
        catalogs = sorted((ROOT / "custom_components/ha_network_center/translations").glob("*.json"))
        self.assertEqual(len(catalogs), 17)
        found = [f"{path.stem}: {key}" for path in catalogs
                 for key, text in texts(json.loads(path.read_text(encoding="utf-8"))) if WORD.search(text)]
        self.assertEqual(found, [])

    def test_no_text_of_the_panel_says_topology(self):
        catalogs = sorted((ROOT / "frontend/src/i18n").glob("messages-*.ts"))
        self.assertEqual(len(catalogs), 17)
        found = []
        for path in catalogs:
            # A text is what follows a key: the keys themselves are names of the code.
            for text in re.findall(r'":\s*"((?:[^"\\]|\\.)*)"', path.read_text(encoding="utf-8")):
                if WORD.search(text):
                    found.append(f"{path.stem}: {text[:60]}")
        self.assertEqual(found, [])

    def test_no_log_line_and_no_answer_of_a_command_says_topology(self):
        found = []
        for folder in ("custom_components/ha_network_center", "agent/src"):
            for path in sorted((ROOT / folder).rglob("*.py")):
                for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
                    if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Attribute):
                        continue
                    logged = node.func.attr in ("debug", "info", "warning", "error", "exception", "critical", "log")
                    if not logged and node.func.attr != "send_error":
                        continue
                    # The sentence that is written: the first argument of a log line (the second of
                    # ``log``, after its level), the third of an answer, after its identifier and its code.
                    place = 2 if not logged else 1 if node.func.attr == "log" else 0
                    if len(node.args) <= place:
                        continue
                    for part in ast.walk(node.args[place]):
                        if isinstance(part, ast.Constant) and isinstance(part.value, str) and WORD.search(CODES.sub("", part.value)):
                            found.append(f"{path.relative_to(ROOT)}:{node.lineno}: {part.value[:60]}")
        self.assertEqual(found, [])

    def test_no_line_of_the_browser_console_says_topology(self):
        found = []
        for path in sorted((ROOT / "frontend/src").rglob("*.ts")):
            for number, line in enumerate(path.read_text(encoding="utf-8").split("\n"), 1):
                written = re.search(r'console\.(?:debug|info|warn|error|log)\(\s*"([^"]*)"', line)
                if written and WORD.search(written.group(1)):
                    found.append(f"{path.relative_to(ROOT)}:{number}")
        self.assertEqual(found, [])
