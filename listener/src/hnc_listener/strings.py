"""The names the listener gives its entities in Home Assistant, in the seven languages of
Network Center. MQTT discovery carries a name, not a translation key, so the language is
chosen once for the listener (``LISTENER_LANGUAGE``); English is the fallback.
"""

from __future__ import annotations

LANGUAGES = ("en", "fr", "es", "it", "de", "ca", "nl")

_CATALOG: dict[str, dict[str, str]] = {
    "en": {
        "device": "Wi-Fi listener",
        "slot": "BSSIDs to listen to {n}",
        "status": "Listening",
        "radio": "Radio {bssid}",
        "client": "Wi-Fi client {mac}",
    },
    "fr": {
        "device": "Écouteur Wi-Fi",
        "slot": "BSSID à écouter {n}",
        "status": "Écoute",
        "radio": "Radio {bssid}",
        "client": "Client Wi-Fi {mac}",
    },
    "es": {
        "device": "Escucha Wi-Fi",
        "slot": "BSSID que escuchar {n}",
        "status": "Escucha",
        "radio": "Radio {bssid}",
        "client": "Cliente Wi-Fi {mac}",
    },
    "it": {
        "device": "Ascolto Wi-Fi",
        "slot": "BSSID da ascoltare {n}",
        "status": "Ascolto",
        "radio": "Radio {bssid}",
        "client": "Client Wi-Fi {mac}",
    },
    "de": {
        "device": "WLAN-Mithörer",
        "slot": "Abzuhörende BSSIDs {n}",
        "status": "Mithören",
        "radio": "Funkmodul {bssid}",
        "client": "WLAN-Client {mac}",
    },
    "ca": {
        "device": "Escolta Wi-Fi",
        "slot": "BSSID per escoltar {n}",
        "status": "Escolta",
        "radio": "Ràdio {bssid}",
        "client": "Client Wi-Fi {mac}",
    },
    "nl": {
        "device": "Wifi-luisteraar",
        "slot": "Te beluisteren BSSID's {n}",
        "status": "Luisteren",
        "radio": "Radio {bssid}",
        "client": "Wifi-client {mac}",
    },
}


def text(language: str, key: str, **values: object) -> str:
    """The string ``key`` in ``language``, English when the language lacks it."""
    template = _CATALOG.get(language, {}).get(key) or _CATALOG["en"][key]
    return template.format(**values)
