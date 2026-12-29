"""The documentation says what the integration holds: its languages, its cards, its files, its menus.

A guide falls behind silently: a language is added, a file renamed, a menu moved, and nothing fails.
These tests read the pages as a reader would and compare them with the code they describe.
"""

from __future__ import annotations

import json
import re
import unicodedata
from pathlib import Path
from unittest import TestCase

from scripts.architecture_picture import WORDS, Picture

ROOT = Path(__file__).resolve().parents[2]
COMPONENT = ROOT / "custom_components/ha_network_center"
SOURCES = ROOT / "frontend/src"
#: Each English page and the French one that says the same.
PAIRS = (
    ("README.md", "docs/fr/README.md"),
    ("docs/user-guide.md", "docs/fr/user-guide.md"),
    ("docs/cards.md", "docs/fr/cartes.md"),
    ("docs/network-inventory.md", "docs/fr/inventaire-reseau.md"),
    ("docs/tree-yaml.md", "docs/fr/arbre-yaml.md"),
    ("agent/README.md", "agent/README.fr.md"),
)
#: Every page a reader opens. The notes of a release tell what was true on its day.
PAGES = sorted(
    str(page.relative_to(ROOT)) for folder in (".", "docs", "docs/fr", "agent") for page in (ROOT / folder).glob("*.md"))
NUMBERS = {"nine": 9, "ten": 10, "eleven": 11, "twelve": 12, "thirteen": 13, "seventeen": 17,
           "neuf": 9, "dix": 10, "onze": 11, "douze": 12, "treize": 13, "dix-sept": 17}


def read(path: str) -> str:
    """Return the text of a page of the repository."""
    return (ROOT / path).read_text(encoding="utf-8")


def prose(path: str) -> str:
    """Return a page without its code blocks, whose lines are no titles nor links."""
    return re.sub(r"```.*?```", "", read(path), flags=re.DOTALL)


def anchors(path: str) -> set[str]:
    """Return the anchors GitHub gives the titles of a page, and those the page writes itself."""
    seen: dict[str, int] = {}
    found = set(re.findall(r'(?:id|name)="([^"]+)"', read(path)))
    for title in re.findall(r"^#{1,6} (.+)$", prose(path), re.MULTILINE):
        text = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", re.sub(r"<[^>]+>", "", title))
        slug = re.sub(r"[^\w\- ]", "", text.replace("`", "").replace("*", "").strip().lower()).replace(" ", "-")
        count = seen.get(slug, 0)
        seen[slug] = count + 1
        found.add(f"{slug}-{count}" if count else slug)
    return found


def plain(text: str) -> str:
    """Return a label as it compares: one kind of apostrophe and space, no final ellipsis."""
    text = unicodedata.normalize("NFC", text).replace("\u2019", "'").replace("\u00a0", " ").replace("\u202f", " ")
    return text.strip().rstrip("…").strip()


def labels(language: str) -> set[str]:
    """Return every text the panel and Home Assistant show in one language."""
    catalog = (SOURCES / f"i18n/messages-{language}.ts").read_text(encoding="utf-8")
    texts = {json.loads(f'"{text}"') for text in re.findall(r'"((?:[^"\\]|\\.)*)"', catalog)}

    def walk(value: object) -> None:
        if isinstance(value, dict):
            for item in value.values():
                walk(item)
        elif isinstance(value, str):
            texts.add(value)

    walk(json.loads((COMPONENT / f"translations/{language}.json").read_text(encoding="utf-8")))
    return {plain(text) for text in texts}


class DocumentationTest(TestCase):
    """What the pages promise is what the integration holds."""

    def test_the_languages_are_those_the_integration_speaks(self):
        spoken = {path.stem for path in (COMPONENT / "translations").glob("*.json")}
        self.assertEqual({path.stem.removeprefix("messages-") for path in SOURCES.glob("i18n/messages-*.ts")}, spoken)
        for page in PAIRS[0]:
            listed = re.findall(r"^\| [^|`]+ \| `([\w-]+)` \|$", read(page), re.MULTILINE)
            self.assertEqual(sorted(listed), sorted(spoken), page)

    def test_every_card_is_presented(self):
        cards = {f"network-center-{path}-card" for path in re.findall(
            r'"network-center-([a-z-]+)-card"', "".join(path.read_text(encoding="utf-8") for path in SOURCES.glob("*/*.ts")))}
        self.assertGreater(len(cards), 10)
        for page in (*PAIRS[0], *PAIRS[1], *PAIRS[2]):
            text = read(page)
            self.assertEqual({card for card in cards if card not in text}, set(), page)
        # A count written in words follows: every card, or all but the household summary, open to every account.
        for page in PAGES:
            for word, rest in re.findall(r"\b([A-Za-zÀ-ÿ-]+) ((?:\w+ ){0,2}(?:cards|cartes)\b(?: de topologie)?)", prose(page)):
                if word.lower() in NUMBERS:
                    alone = "topolog" in rest
                    self.assertEqual(NUMBERS[word.lower()], len(cards) - alone, f"{page}: {word} {rest}")

    def test_the_architecture_page_names_the_files_that_exist(self):
        page = read("docs/architecture.md")
        named = set(re.findall(r"`([\w-]+\.ts)`", page))
        sources = {path.name for path in SOURCES.glob("*/*.ts") if not path.name.startswith("messages-")}
        self.assertEqual(sources - named, set())
        self.assertEqual({name for name in named - sources if not (ROOT / "frontend/charts" / name).exists()}, set())
        # Every source stands in a folder the page presents, and the build takes it from there.
        folders = {path.name for path in SOURCES.iterdir()}
        self.assertEqual({folder for folder in folders if f"| `{folder}/` |" not in page}, set())
        listed = json.loads(read("frontend/tsconfig.json"))["files"]
        self.assertEqual(sorted(listed), sorted(str(path.relative_to(ROOT / "frontend")) for path in SOURCES.rglob("*") if path.is_file()))

    def test_the_architecture_pictures_are_the_ones_drawn(self):
        self.assertEqual(set(WORDS["en"]), set(WORDS["fr"]))
        for language, words in WORDS.items():
            self.assertEqual(read(f"docs/assets/architecture-{language}.svg"), Picture(language).draw(), "Run scripts/architecture_picture.py")
            # Each part has its lines in both languages, so that none loses a word of its explanation.
            self.assertEqual({part: len(lines) for part, lines in words.items()}, {part: len(lines) for part, lines in WORDS["en"].items()})

    def test_every_link_leads_somewhere(self):
        known: dict[str, set[str]] = {}
        for page in PAGES:
            text = read(page)
            for link in re.findall(r"\]\(([^)\s]+)\)", text) + re.findall(r'(?:src|href)="([^"]+)"', text):
                if re.match(r"[a-z]+:", link):
                    continue
                path, _, anchor = link.partition("#")
                target = ((ROOT / page).parent / path).resolve() if path else ROOT / page
                self.assertTrue(target.exists(), f"{page}: {link}")
                if anchor and target.suffix == ".md":
                    name = str(target.relative_to(ROOT))
                    self.assertIn(anchor.lower(), known.setdefault(name, anchors(name)), f"{page}: {link}")

    def test_the_guides_the_panel_opens_exist(self):
        links = [link for path in SOURCES.glob("*/*.ts")
                 for link in re.findall(r"https://github\.com/fbonelle/ha_network_center/blob/main/([^\"'`\s]+)", path.read_text(encoding="utf-8"))]
        self.assertGreaterEqual(len(links), 3)
        for link in links:
            page, _, anchor = link.partition("#")
            self.assertTrue((ROOT / page).exists(), link)
            if anchor:
                self.assertIn(anchor, anchors(page), link)

    def test_the_two_languages_hold_the_same_parts(self):
        parts = {"titles": r"^#+ ", "table rows": r"^\|", "list items": r"^\s*[-*] ", "steps": r"^\d+\. ", "images": r"!\[|<img"}
        for english, french in PAIRS:
            for part, pattern in parts.items():
                self.assertEqual(*(len(re.findall(pattern, read(page), re.MULTILINE)) for page in (english, french)),
                                 f"{part} of {english} and {french}")

    def test_the_menus_a_guide_names_are_on_the_screen(self):
        menus = {"en": ("Configuration", "Administration", "Inventory", "Configure"),
                 "fr": ("Configuration", "Administration", "Inventaire", "Configurer")}
        for place, language in enumerate(("en", "fr")):
            shown = labels(language)
            native = json.loads((COMPONENT / f"translations/{language}.json").read_text(encoding="utf-8"))["options"]["step"]
            *panel, options = menus[language]
            for page in (pair[place] for pair in PAIRS):
                for path in re.findall(r"\*\*([^*\n]*→[^*\n]*)\*\*", prose(page)):
                    steps = [plain(re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", step)) for step in path.split("→")]
                    if steps[0] in panel:
                        # A path may go through an item of a list, named in lower case ("equipment").
                        missing = [step for step in steps if step not in shown and not step[0].islower()]
                        self.assertEqual(missing, [], f"{page}: {path}")
                    if options in steps[:-1]:
                        first, *rest = steps[steps.index(options) + 1:]
                        entries = {plain(text): key for key, text in native["init"]["menu_options"].items()}
                        self.assertIn(first, entries, f"{page}: {path}")
                        if rest and "menu_options" in native[entries[first]]:
                            self.assertIn(rest[0], {plain(text) for text in native[entries[first]]["menu_options"].values()},
                                          f"{page}: {path}")
