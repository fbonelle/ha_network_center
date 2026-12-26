"""The words the server names and the panel looks up by that name: each has its text.

The compiler of the panel cannot see these readings, because the name comes with the answer of the
server: a text taken out of the catalogs would show as a blank or as a raw key. What the panel and
Home Assistant both name has one name, in every language.
"""

import json
import re
import unittest
from pathlib import Path

from custom_components.ha_network_center.addresses.monitor import WIFI_ENTITIES
from custom_components.ha_network_center.const import NETWORK_CONTROLS
from custom_components.ha_network_center.history.journal_day import FAMILIES
from custom_components.ha_network_center.sources import provider_settings
from custom_components.ha_network_center.storage.journal import KINDS

ROOT = Path(__file__).resolve().parents[2]
CATALOG = (ROOT / "frontend/src/i18n/messages-en.ts").read_text(encoding="utf-8")


def group_of(text, *path):
    """The text of one group of a catalog, or of a group inside it, on one line or on several."""
    indent = "  "
    for group in path:
        start = re.search(rf'^{indent}"{group}": \{{' if indent else rf'"{group}": \{{', text, re.MULTILINE).end()
        depth, at, quoted = 1, start, False
        while depth:
            char = text[at]
            if char == '"' and text[at - 1] != "\\":
                quoted = not quoted
            elif not quoted:
                depth += (char == "{") - (char == "}")
            at += 1
        text, indent = text[start:at], ""
    return text


def words(*path):
    """The keys of one group of texts of the English catalog."""
    return set(re.findall(r'"([a-z0-9_]+)": ', group_of(CATALOG, *path)))


class ServerWordsTest(unittest.TestCase):
    def test_every_capability_of_a_source_has_its_text(self):
        source = Path(provider_settings.__file__).read_text(encoding="utf-8")
        told = set(provider_settings.NATIVE) | {"tracker", "mac", "device"}
        told |= set(re.findall(r'return "([a-z_]+)"', source))
        told |= set(re.findall(r'"provides": .*\["([a-z_]+)"\]', source))
        told |= set(re.findall(r'\("[a-z_]+_(?:entity|tracker|switch|sensor)", "([a-z_]+)"\)', source))
        self.assertIn("absent", told)
        self.assertIn("reachability", told)
        self.assertLessEqual(told, words("source_capabilities"))

    def test_the_journal_can_name_a_tracking_and_an_entity(self):
        self.assertLessEqual({"supervise", "observe", "ignore", "branch", *WIFI_ENTITIES}, words("inventory"))

    def test_every_change_and_every_family_of_the_journal_has_its_text(self):
        # A change is worded by its name, or by a sentence of its own in the lines of the Journal.
        lines = (ROOT / "frontend/src/journal/journal-lines.ts").read_text(encoding="utf-8")
        worded = words("changes", "kinds") | words("journal", "lines")
        self.assertEqual([kind for kind in KINDS if kind not in worded and f'"{kind}"' not in lines], [])
        self.assertLessEqual(set(FAMILIES), words("journal", "families"))

    def test_a_switch_has_one_name_in_the_panel_and_in_home_assistant(self):
        for catalog in sorted((ROOT / "frontend/src/i18n").glob("messages-*.ts")):
            language = catalog.stem.removeprefix("messages-")
            panel = dict(re.findall(r'"([a-z_]+)": ("(?:[^"\\]|\\.)*")', group_of(catalog.read_text(encoding="utf-8"), "network_controls")))
            native = json.loads((ROOT / f"custom_components/ha_network_center/translations/{language}.json").read_text(encoding="utf-8"))
            for control in NETWORK_CONTROLS:
                with self.subTest(language=language, control=control):
                    self.assertEqual(json.loads(panel[control]), native["entity"]["switch"][control]["name"])


if __name__ == "__main__":
    unittest.main()
