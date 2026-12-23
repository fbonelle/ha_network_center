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
        "follow": "Radio to follow",
        "log_level": "Log level",
        "status": "Listening",
        "radio": "Radio {bssid}",
        "radio_stations": "Radio {bssid} announced clients",
        "radio_utilization": "Radio {bssid} channel occupancy",
        "radio_signal": "Radio {bssid} signal received",
        "frames": "Frames heard",
        "dropped": "Frames dropped",
        "clients": "Clients heard",
        "client": "Wi-Fi client {mac}",
    },
    "fr": {
        "device": "Écouteur Wi-Fi",
        "slot": "BSSID à écouter {n}",
        "follow": "Radio à suivre",
        "log_level": "Niveau de journal",
        "status": "Écoute",
        "radio": "Radio {bssid}",
        "radio_stations": "Radio {bssid} clients annoncés",
        "radio_utilization": "Radio {bssid} occupation du canal",
        "radio_signal": "Radio {bssid} signal reçu",
        "frames": "Trames entendues",
        "dropped": "Trames perdues",
        "clients": "Clients entendus",
        "client": "Client Wi-Fi {mac}",
    },
    "es": {
        "device": "Escucha Wi-Fi",
        "slot": "BSSID que escuchar {n}",
        "follow": "Radio que seguir",
        "log_level": "Nivel de registro",
        "status": "Escucha",
        "radio": "Radio {bssid}",
        "radio_stations": "Radio {bssid} clientes anunciados",
        "radio_utilization": "Radio {bssid} ocupación del canal",
        "radio_signal": "Radio {bssid} señal recibida",
        "frames": "Tramas oídas",
        "dropped": "Tramas perdidas",
        "clients": "Clientes oídos",
        "client": "Cliente Wi-Fi {mac}",
    },
    "it": {
        "device": "Ascolto Wi-Fi",
        "slot": "BSSID da ascoltare {n}",
        "follow": "Radio da seguire",
        "log_level": "Livello di registro",
        "status": "Ascolto",
        "radio": "Radio {bssid}",
        "radio_stations": "Radio {bssid} client annunciati",
        "radio_utilization": "Radio {bssid} occupazione del canale",
        "radio_signal": "Radio {bssid} segnale ricevuto",
        "frames": "Frame sentiti",
        "dropped": "Frame persi",
        "clients": "Client sentiti",
        "client": "Client Wi-Fi {mac}",
    },
    "de": {
        "device": "WLAN-Mithörer",
        "slot": "Abzuhörende BSSIDs {n}",
        "follow": "Zu verfolgendes Funkmodul",
        "log_level": "Protokollstufe",
        "status": "Mithören",
        "radio": "Funkmodul {bssid}",
        "radio_stations": "Funkmodul {bssid} gemeldete Clients",
        "radio_utilization": "Funkmodul {bssid} Kanalauslastung",
        "radio_signal": "Funkmodul {bssid} empfangenes Signal",
        "frames": "Gehörte Frames",
        "dropped": "Verlorene Frames",
        "clients": "Gehörte Clients",
        "client": "WLAN-Client {mac}",
    },
    "ca": {
        "device": "Escolta Wi-Fi",
        "slot": "BSSID per escoltar {n}",
        "follow": "Ràdio per seguir",
        "log_level": "Nivell de registre",
        "status": "Escolta",
        "radio": "Ràdio {bssid}",
        "radio_stations": "Ràdio {bssid} clients anunciats",
        "radio_utilization": "Ràdio {bssid} ocupació del canal",
        "radio_signal": "Ràdio {bssid} senyal rebut",
        "frames": "Trames sentides",
        "dropped": "Trames perdudes",
        "clients": "Clients sentits",
        "client": "Client Wi-Fi {mac}",
    },
    "nl": {
        "device": "Wifi-luisteraar",
        "slot": "Te beluisteren BSSID's {n}",
        "follow": "Te volgen radio",
        "log_level": "Logniveau",
        "status": "Luisteren",
        "radio": "Radio {bssid}",
        "radio_stations": "Radio {bssid} gemelde clients",
        "radio_utilization": "Radio {bssid} kanaalbezetting",
        "radio_signal": "Radio {bssid} ontvangen signaal",
        "frames": "Gehoorde frames",
        "dropped": "Verloren frames",
        "clients": "Gehoorde clients",
        "client": "Wifi-client {mac}",
    },
}


def text(language: str, key: str, **values: object) -> str:
    """The string ``key`` in ``language``, English when the language lacks it."""
    template = _CATALOG.get(language, {}).get(key) or _CATALOG["en"][key]
    return template.format(**values)
