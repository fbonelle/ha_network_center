"""Settings read from the environment of the container.

A refused setting names its variable, never its value: a value may be a host name or a
user name, which stay out of the logs.
"""

from __future__ import annotations

import base64
import os
import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path

from .health import DEFAULT_HEALTH_FILE
from .logs import DEFAULT_LEVEL, level_of
from .settings import BOUNDS, Settings
from .strings import LANGUAGES

_INTERFACE = re.compile(r"^[A-Za-z0-9_.:-]{1,15}$")
_IDENTIFIER = re.compile(r"^[0-9a-f]{12}$")
_KEY = re.compile(r"^[A-Za-z0-9_-]{43}$")
_PREFIX = re.compile(r"^[A-Za-z0-9_-]+(/[A-Za-z0-9_-]+)*$")


# The port Network Center calls unless told otherwise: one no usual service takes, below those the system hands out.
DIRECT_PORT = 28_473


class ConfigError(ValueError):
    """A setting is missing or out of its bounds."""


@dataclass(frozen=True, slots=True)
class Broker:
    """Where the MQTT broker is and how to be let in."""

    host: str
    port: int
    username: str | None
    password: str | None
    tls: bool
    ca_file: str | None


@dataclass(frozen=True, slots=True)
class Direct:
    """Where the agent waits for Network Center, and the key both share."""

    port: int
    # Left out of what the object says of itself: a key is never written anywhere.
    key: bytes = field(repr=False)


@dataclass(frozen=True, slots=True)
class WifiConfig:
    """What the Wi-Fi listener needs to run."""

    interface: str
    name: str
    language: str
    discovery_prefix: str
    away_after: float
    forget_after: float
    dwell: float


@dataclass(frozen=True, slots=True)
class Config:
    """What the agent needs to run. Which functions work is not here: Network Center says it."""

    name: str
    language: str
    # The identifier of the agent, when it is not to be read from the network of its host.
    identifier: str | None
    # How it speaks with Network Center: through a broker, or straight to it with a key. One of the two.
    broker: Broker | None
    direct: Direct | None
    # None without a Wi-Fi card: listening is optional.
    wifi: WifiConfig | None
    health_file: Path
    log_level: str = DEFAULT_LEVEL

    @property
    def settings(self) -> Settings:
        """The values the agent has of its own for what can be set while it runs."""
        wifi = self.wifi
        return Settings(log_level=self.log_level) if wifi is None else Settings(
            log_level=self.log_level, wifi_dwell_ms=round(wifi.dwell * 1000), wifi_away_after=round(wifi.away_after))


class _Settings:
    """The variables of the container, read by name."""

    def __init__(self, source: Mapping[str, str]) -> None:
        self._source = source

    def text(self, key: str) -> str | None:
        """A value without the spaces around it; None when it is not given."""
        return self._source.get(key, "").strip() or None

    def raw(self, key: str) -> str | None:
        """A value as it is given, spaces included."""
        return self._source.get(key) or None

    def required(self, key: str) -> str:
        """A value the agent cannot do without."""
        if (value := self.text(key)) is None:
            raise ConfigError(f"{key} is required")
        return value

    def number(self, key: str, default: int, low: int, high: int) -> int:
        """A whole number within its bounds."""
        if (raw := self.text(key)) is None:
            return default
        try:
            value = int(raw)
        except ValueError:
            raise ConfigError(f"{key} must be a whole number") from None
        if not low <= value <= high:
            raise ConfigError(f"{key} must lie between {low} and {high}")
        return value

    def flag(self, key: str) -> bool:
        """A yes or a no; no when it is not given."""
        raw = (self.text(key) or "false").lower()
        if raw not in ("true", "false", "1", "0", "yes", "no"):
            raise ConfigError(f"{key} must be true or false")
        return raw in ("true", "1", "yes")


def _secret(name: str, given: _Settings) -> str | None:
    """A secret, from its variable or from the file ``<name>_FILE`` gives, never from both.

    It is taken as it is given: a space at either end is part of it. From a file, only the line
    ending an editor or ``echo`` leaves after it is taken off.
    """
    value, file = given.raw(name), given.text(f"{name}_FILE")
    if value and file:
        raise ConfigError(f"give {name} or {name}_FILE, not both")
    if not file:
        return value
    try:
        # ``newline=""`` keeps the line ending as written, so that exactly one is removed.
        with Path(file).open(encoding="utf-8", newline="") as secret:
            return secret.read().removesuffix("\n").removesuffix("\r") or None
    except (OSError, UnicodeDecodeError):
        raise ConfigError(f"{name}_FILE cannot be read") from None


def load(env: Mapping[str, str] | None = None) -> Config:
    """The settings of ``env`` (the process environment by default)."""
    given = _Settings(os.environ if env is None else env)
    wanted = (given.text("AGENT_LANGUAGE") or "en").lower()
    # A code is recognised whatever its case: pt-br is pt-BR.
    language = next((code for code in LANGUAGES if code.lower() == wanted), None)
    if language is None:
        raise ConfigError(f"AGENT_LANGUAGE must be one of {', '.join(LANGUAGES)}")
    name = given.text("AGENT_NAME") or ""
    if len(name) > 64:
        raise ConfigError("AGENT_NAME must hold at most 64 characters")
    identifier = given.text("AGENT_ID")
    if identifier is not None and not _IDENTIFIER.match(identifier):
        raise ConfigError("AGENT_ID must be 12 lowercase hexadecimal digits")
    direct = _direct(given)
    return Config(
        name=name,
        language=language,
        identifier=identifier,
        broker=_broker(given) if direct is None else None,
        direct=direct,
        wifi=_wifi(given, name, language),
        health_file=Path(given.text("HEALTH_FILE") or DEFAULT_HEALTH_FILE),
        log_level=level_of(given.text("LOG_LEVEL")),
    )


def _direct(given: _Settings) -> Direct | None:
    """The direct connection, once the agent is given a key; the broker is then not used."""
    if (written := _secret("AGENT_KEY", given)) is None:
        return None
    # A key is copied and pasted: a space around it is never part of it.
    if not _KEY.match(written.strip()):
        raise ConfigError("AGENT_KEY is not a key Network Center gave")
    return Direct(given.number("AGENT_PORT", DIRECT_PORT, 1, 65_535), base64.urlsafe_b64decode(written.strip() + "="))


def _broker(given: _Settings) -> Broker:
    """The broker the agent calls."""
    if given.text("MQTT_HOST") is None:
        raise ConfigError("give MQTT_HOST, or AGENT_KEY for a direct connection")
    ca_file = given.text("MQTT_CA_FILE")
    if ca_file and not Path(ca_file).is_file():
        raise ConfigError("MQTT_CA_FILE cannot be read")
    return Broker(
        host=given.required("MQTT_HOST"),
        port=given.number("MQTT_PORT", 1883, 1, 65_535),
        username=given.text("MQTT_USERNAME"),
        password=_secret("MQTT_PASSWORD", given),
        tls=given.flag("MQTT_TLS") or ca_file is not None,
        ca_file=ca_file,
    )


def _wifi(given: _Settings, name: str, language: str) -> WifiConfig | None:
    """The Wi-Fi card and how to listen with it; None when no card is declared."""
    interface = given.text("WIFI_INTERFACE")
    if interface is None:
        return None
    if not _INTERFACE.match(interface):
        raise ConfigError("WIFI_INTERFACE is not an interface name")
    prefix = given.text("DISCOVERY_PREFIX") or "homeassistant"
    if not _PREFIX.match(prefix):
        raise ConfigError("DISCOVERY_PREFIX is not a topic prefix")
    return WifiConfig(
        interface=interface,
        name=name,
        language=language,
        discovery_prefix=prefix,
        # Hopping between channels, the card hears each radio a fraction of the time, and many
        # devices talk every few minutes only: a shorter silence is seldom a departure.
        away_after=float(given.number("AWAY_AFTER_SECONDS", 900, *BOUNDS["wifi_away_after"])),
        forget_after=float(given.number("FORGET_AFTER_DAYS", 7, 1, 365) * 86_400),
        dwell=given.number("DWELL_MS", 1_000, *BOUNDS["wifi_dwell_ms"]) / 1000,
    )
