"""Draws the architecture of the README, in English and in French, as two SVG pictures.

The drawing is one: only its words change with the language, so that both pictures always say the
same thing. The pictures are committed, and a test compares them with what this script draws.

Run from the repository: python scripts/architecture_picture.py
"""

from __future__ import annotations

from html import escape
from pathlib import Path

ASSETS = Path(__file__).resolve().parents[1] / "docs/assets"
WIDTH, HEIGHT = 1000, 878

#: The words of each picture. A part is its title, then its lines.
WORDS: dict[str, dict[str, tuple[str, ...]]] = {
    "en": {
        "title": ("Architecture of Network Center",),
        "summary": ("What is required, what is included and what is optional, and which way the information goes.",),
        "need": ("Required",), "included": ("Included",), "optional": ("Optional",),
        "recommended": ("Optional · recommended",), "off": ("Optional · off at first",),
        "legend_included": ("Included, nothing to install",), "legend_way": ("Way the information goes",),
        "use": ("What you use",), "home": ("Home Assistant",), "networks": ("Your networks",),
        "panel": ("Sidebar panel", "The whole Network Center, on", "a computer and on a phone"),
        "cards": ("Lovelace cards", "The same views, in your", "dashboards"),
        "notifications": ("Notifications", "On your phone, else in", "Home Assistant"),
        "automations": ("Automations", "Your rules, with the entities", "and the events"),
        "known": ("What Home Assistant already knows", "Devices, addresses (DHCP, ARP),", "Bonjour, UPnP"),
        "recorder": ("Recorder, the history", "For the Journal and Quality"),
        "router": ("Integration of your router", "Who is connected, access point, band"),
        "monitoring": ("Monitoring and measurements", "Ping, Uptime Kuma, Internet speed,", "power, UPS"),
        "center": ("Network Center", "Tree and inventory", "Supervision, incidents, alerts", "Journal, quality", "Wi-Fi advice"),
        "questions": ("Questions to the network", "Address sweep,", "reverse DNS, mDNS,", "NetBIOS, SNMP"),
        "broker": ("MQTT broker", "For the agents and the", "listeners that go through it"),
        "network": ("Your network", "Gateway, routers, switches,", "access points and devices"),
        "read_only": ("Read only: nothing is changed on it",),
        "machine": ("A Linux machine, here or on another network",),
        "agent": ("Agent", "Docker, x86 or ARM 64-bit", "Sweep, arrivals, names,", "ping"),
        "listening": ("Wi-Fi listening", "Spare Wi-Fi card", "that supports", "monitor mode"),
        "listener": ("Another Wi-Fi listener", "For instance an ESPHome", "device that follows the", "same contract"),
        "direct": ("encrypted", "direct", "connection"), "mqtt": ("MQTT",), "read": ("read by your integrations",),
    },
    "fr": {
        "title": ("Architecture du Centre réseau",),
        "summary": ("Ce qui est indispensable, ce qui est inclus et ce qui est optionnel, et par où passent les informations.",),
        "need": ("Indispensable",), "included": ("Inclus",), "optional": ("Optionnel",),
        "recommended": ("Optionnel · conseillé",), "off": ("Optionnel · éteint au départ",),
        "legend_included": ("Inclus, rien à installer",), "legend_way": ("Sens des informations",),
        "use": ("Ce que vous utilisez",), "home": ("Home Assistant",), "networks": ("Vos réseaux",),
        "panel": ("Panneau latéral", "Tout le Centre réseau, sur", "ordinateur et sur téléphone"),
        "cards": ("Cartes Lovelace", "Les mêmes vues, dans vos", "tableaux de bord"),
        "notifications": ("Notifications", "Sur votre téléphone, sinon", "dans Home Assistant"),
        "automations": ("Automatisations", "Vos règles, avec les entités", "et les événements"),
        "known": ("Ce que Home Assistant sait déjà", "Appareils, adresses (DHCP, ARP),", "Bonjour, UPnP"),
        "recorder": ("Recorder, l’historique", "Pour le Journal et la Qualité"),
        "router": ("Intégration de votre routeur", "Qui est connecté, sa borne, sa bande"),
        "monitoring": ("Supervision et mesures", "Ping, Uptime Kuma, débit Internet,", "consommation, onduleur"),
        "center": ("Centre réseau", "Arbre et inventaire", "Supervision, incidents, alertes", "Journal, qualité", "Conseils Wi-Fi"),
        "questions": ("Questions au réseau", "Balayage des adresses,", "DNS inverse, mDNS,", "NetBIOS, SNMP"),
        "broker": ("Serveur MQTT", "Pour les agents et les", "écouteurs qui passent par lui"),
        "network": ("Votre réseau", "Box, routeurs, switches,", "bornes Wi-Fi et appareils"),
        "read_only": ("Lu seulement : rien n’y est modifié",),
        "machine": ("Une machine Linux, ici ou sur un autre réseau",),
        "agent": ("Agent", "Docker x86 ou ARM 64 bits", "Balayage, arrivées, noms,", "ping"),
        "listening": ("Écoute Wi-Fi", "Carte Wi-Fi libre,", "compatible avec le", "mode moniteur"),
        "listener": ("Autre écouteur Wi-Fi", "Par exemple un appareil", "ESPHome qui suit", "le même contrat"),
        "direct": ("connexion", "directe", "chiffrée"), "mqtt": ("MQTT",), "read": ("vos intégrations le lisent",),
    },
}

# An opaque page keeps the picture readable in the light and in the dark theme of GitHub.
STYLE = """  <style>
    .page {fill:#fbfcfd;stroke:#d5dde3}
    .zone {fill:#f0f4f6}
    .home {fill:#eef6fb;stroke:#0f766e;stroke-width:2}
    .box {fill:#fff;stroke-width:1.6}
    .box.need {fill:#d3efea;stroke:#0f766e;stroke-width:2.4}
    .box.included {stroke:#51677a}
    .box.optional {stroke:#a06a00;stroke-dasharray:6 4}
    .machine {fill:#fffaf0;stroke:#a06a00;stroke-width:1.6;stroke-dasharray:6 4}
    .tag.need {fill:#0f766e}
    .tag.included {fill:#dfe7ed}
    .tag.optional {fill:#fdebc8}
    text {fill:#1f2d38}
    .tag-text {font-size:11.5px;font-weight:600}
    .tag-text.need {fill:#fff}
    .tag-text.included {fill:#33475a}
    .tag-text.optional {fill:#6f4700}
    .zone-name {font-size:15px;font-weight:700}
    .name {font-size:15px;font-weight:600}
    .main-name {font-size:20px;font-weight:700}
    .line {font-size:13px;fill:#3d4f5d}
    .note {font-size:13px;font-weight:600;fill:#0f766e}
    .label {font-size:12px;fill:#3d4f5d}
    .way {fill:none;stroke:#51677a;stroke-width:1.8}
    .way.optional {stroke:#a06a00;stroke-dasharray:6 4}
    .head {fill:#51677a}
  </style>
  <defs>
    <marker id="to" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto">
      <path d="M0 0L10 5L0 10z" class="head"/>
    </marker>
    <marker id="from" viewBox="0 0 10 10" refX="1" refY="5" markerWidth="7" markerHeight="7" orient="auto">
      <path d="M10 0L0 5L10 10z" class="head"/>
    </marker>
  </defs>"""


class Picture:
    """One picture being drawn, in one language."""

    def __init__(self, language: str) -> None:
        self.words = WORDS[language]
        self.parts: list[str] = []

    def text(self, x: float, y: float, value: str, kind: str, anchor: str = "start") -> None:
        """Write one line of text."""
        self.parts.append(f'  <text x="{x:g}" y="{y:g}" class="{kind}" text-anchor="{anchor}">{escape(value)}</text>')

    def lines(self, x: float, y: float, values: tuple[str, ...], kind: str, step: int = 17) -> None:
        """Write lines one under the other."""
        for index, value in enumerate(values):
            self.text(x, y + index * step, value, kind)

    def frame(self, x: float, y: float, width: float, height: float, kind: str, radius: float = 12) -> None:
        """Draw a rounded rectangle."""
        self.parts.append(f'  <rect x="{x:g}" y="{y:g}" width="{width:g}" height="{height:g}" rx="{radius:g}" class="{kind}"/>')

    def tag(self, x: float, y: float, kind: str, word: str) -> None:
        """Say in words what the border of a box says by its shape and its colour."""
        label = self.words[word][0]
        width = round(len(label) * 5.9 + 18)
        self.frame(x, y, width, 19, f"tag {kind}", 9.5)
        self.text(x + width / 2, y + 13.5, label, f"tag-text {kind}", "middle")

    def box(self, x: float, y: float, width: float, height: float, kind: str, word: str, part: str) -> None:
        """Draw a part of the architecture: its border, its tag, its title and its lines."""
        title, *lines = self.words[part]
        main = part == "center"
        self.frame(x, y, width, height, f"box {kind}")
        self.tag(x + 12, y - 9.5, kind, word)
        top = y + (38 if main else 30)
        self.text(x + 14, top, title, "main-name" if main else "name")
        self.lines(x + 14, top + (26 if main else 19), tuple(lines), "line", 22 if main else 17)

    def way(self, path: str, *, optional: bool = False, to: bool = True, both: bool = False) -> None:
        """Draw which way the information goes."""
        marks = (' marker-end="url(#to)"' if to else "") + (' marker-start="url(#from)"' if both else "")
        self.parts.append(f'  <path d="{path}" class="way{" optional" if optional else ""}"{marks}/>')

    def legend(self) -> None:
        """Explain the three borders and the arrows."""
        x = 24.0
        for kind, word in (("need", "need"), ("included", "legend_included"), ("optional", "optional")):
            label = self.words[word][0]
            self.frame(x, 20, 30, 20, f"box {kind}", 6)
            self.text(x + 39, 35, label, "line")
            x = round(x + 69 + len(label) * 6.9)
        self.way(f"M{x} 30H{x + 34}")
        self.text(x + 43, 35, self.words["legend_way"][0], "line")

    def use(self) -> None:
        """Draw what the reader uses, above Home Assistant."""
        self.frame(14, 56, 972, 126, "zone", 14)
        self.text(30, 78, self.words["use"][0], "zone-name")
        for index, (part, kind) in enumerate((("panel", "included"), ("cards", "included"),
                                              ("notifications", "optional"), ("automations", "optional"))):
            left = 28 + index * 239
            self.box(left, 98, 227, 74, kind, kind, part)
            self.way(f"M{left + 113} 206V175", optional=kind == "optional")
        self.way("M512 206H141", to=False)
        self.way("M512 206H858", optional=True, to=False)

    def home(self) -> None:
        """Draw Home Assistant, with what it knows on the left and Network Center in the middle."""
        self.frame(14, 226, 972, 386, "home", 14)
        self.text(30, 251, self.words["home"][0], "zone-name")
        self.tag(156, 237, "need", "need")
        self.way("M512 284V206", to=False)
        for part, y, height, kind, word in (("known", 284, 74, "included", "included"), ("recorder", 376, 57, "included", "included"),
                                            ("router", 451, 57, "optional", "recommended"), ("monitoring", 526, 76, "optional", "optional")):
            self.box(30, y, 290, height, kind, word, part)
            middle = y + height / 2
            if part == "recorder":
                self.way(f"M322 {middle:g}H390", both=True)
            else:
                self.way(f"M320 {middle:g}H356", optional=kind == "optional", to=False)
        self.way("M356 321V370H390")
        self.way("M356 564V442H390", optional=True)
        self.box(392, 284, 244, 176, "need", "need", "center")
        self.box(392, 500, 244, 102, "optional", "off", "questions")
        self.way("M618 460V498", optional=True)
        self.box(724, 284, 246, 82, "optional", "optional", "broker")
        self.way("M722 325H638", optional=True, both=True)

    def networks(self) -> None:
        """Draw the networks, with the agent and the listeners that see them from elsewhere."""
        self.frame(14, 640, 972, 224, "zone", 14)
        self.text(30, 663, self.words["networks"][0], "zone-name")
        title, *lines = self.words["network"]
        self.frame(30, 684, 318, 156, "box included")
        self.text(44, 714, title, "name")
        self.lines(44, 733, tuple(lines), "line")
        self.text(44, 784, self.words["read_only"][0], "note")
        self.way("M175 684V604")
        self.text(184, 630, self.words["read"][0], "label")
        self.way("M410 602V626H330V682", optional=True)
        self.frame(372, 684, 396, 156, "machine")
        self.tag(384, 674.5, "optional", "optional")
        self.text(386, 714, self.words["machine"][0], "label")
        self.box(386, 734, 202, 96, "optional", "optional", "agent")
        self.box(600, 734, 154, 96, "optional", "optional", "listening")
        self.box(792, 684, 180, 156, "optional", "optional", "listener")
        self.way("M348 772H370", optional=True)
        self.way("M200 840V853H882V842", optional=True)
        self.way("M672 684V420H638", optional=True, both=True)
        self.lines(680, 440, self.words["direct"], "label", 15)
        for x in (757, 882):
            self.way(f"M{x} 684V368", optional=True, both=True)
            self.text(x + 9, 560, self.words["mqtt"][0], "label")

    def draw(self) -> str:
        """Return the whole picture."""
        self.frame(0.5, 0.5, WIDTH - 1, HEIGHT - 1, "page", 16)
        self.legend()
        self.use()
        self.home()
        self.networks()
        fonts = "system-ui,-apple-system,'Segoe UI',Roboto,'Helvetica Neue',Arial,sans-serif"
        return "\n".join((
            f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {WIDTH} {HEIGHT}" role="img" aria-labelledby="title summary" font-family="{fonts}">',
            f'  <title id="title">{escape(self.words["title"][0])}</title>',
            f'  <desc id="summary">{escape(self.words["summary"][0])}</desc>',
            STYLE, *self.parts, "</svg>", ""))


def main() -> None:
    """Write both pictures."""
    for language in WORDS:
        (ASSETS / f"architecture-{language}.svg").write_text(Picture(language).draw(), encoding="utf-8")


if __name__ == "__main__":
    main()
