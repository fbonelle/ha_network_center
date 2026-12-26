"""Settings read from the environment of the container.

A refused setting names its variable, never its value: a value may be a host name or a
user name, which stay out of the logs.
"""

from __future__ import annotations

import os
import re
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from .health import DEFAULT_HEALTH_FILE
from .strings import LANGUAGES

_INTERFACE = re.compile(r"^[A-Za-z0-9_.:-]{1,15}$")
_IDENTIFIER = re.compile(r"^[0-9a-f]{12}$")
_PREFIX = re.compile(r"^[A-Za-z0-9_-]+(/[A-Za-z0-9_-]+)*$")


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
    broker: Broker
    # None without a Wi-Fi card: listening is optional.
    wifi: WifiConfig | None
    # Whether to listen until Network Center says otherwise: a listener installed before the
    # agent existed goes on working when only the name of its image changes.
    wifi_from_start: bool
    health_file: Path


def _password(given: str | None, password_file: str | None) -> str | None:
    """The broker password, from the environment or from a secret file, never from both.

    A password is sent as it is given: a space at either end is part of it. From a file, only
    the line ending an editor or ``echo`` leaves after it is taken off.
    """
    if given and password_file:
        raise ConfigError("give MQTT_PASSWORD or MQTT_PASSWORD_FILE, not both")
    if not password_file:
        return given
    try:
        # ``newline=""`` keeps the line ending as written, so that exactly one is removed.
        with Path(password_file).open(encoding="utf-8", newline="") as secret:
            return secret.read().removesuffix("\n").removesuffix("\r") or None
    except (OSError, UnicodeDecodeError):
        raise ConfigError("MQTT_PASSWORD_FILE cannot be read") from None


class _Settings:
    """The variables of the container, each under its name, or under the one it had before the agent."""

    def __init__(self, source: Mapping[str, str]) -> None:
        self._source = source

    def text(self, key: str, *former: str) -> str | None:
        """A value without the spaces around it; None when it is not given."""
        return next((value for name in (key, *former) if (value := self._source.get(name, "").strip())), None)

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


def load(env: Mapping[str, str] | None = None) -> Config:
    """The settings of ``env`` (the process environment by default)."""
    given = _Settings(os.environ if env is None else env)
    wanted = (given.text("AGENT_LANGUAGE", "LISTENER_LANGUAGE") or "en").lower()
    # A code is recognised whatever its case: pt-br is pt-BR.
    language = next((code for code in LANGUAGES if code.lower() == wanted), None)
    if language is None:
        raise ConfigError(f"AGENT_LANGUAGE must be one of {', '.join(LANGUAGES)}")
    name = given.text("AGENT_NAME", "LISTENER_NAME") or ""
    if len(name) > 64:
        raise ConfigError("AGENT_NAME must hold at most 64 characters")
    identifier = given.text("AGENT_ID")
    if identifier is not None and not _IDENTIFIER.match(identifier):
        raise ConfigError("AGENT_ID must be 12 lowercase hexadecimal digits")
    return Config(
        name=name,
        language=language,
        identifier=identifier,
        broker=_broker(given),
        wifi=_wifi(given, name, language),
        wifi_from_start=given.text("WIFI_INTERFACE") is None,
        health_file=Path(given.text("HEALTH_FILE") or DEFAULT_HEALTH_FILE),
    )


def _broker(given: _Settings) -> Broker:
    """The broker the agent calls."""
    ca_file = given.text("MQTT_CA_FILE")
    if ca_file and not Path(ca_file).is_file():
        raise ConfigError("MQTT_CA_FILE cannot be read")
    return Broker(
        host=given.required("MQTT_HOST"),
        port=given.number("MQTT_PORT", 1883, 1, 65_535),
        username=given.text("MQTT_USERNAME"),
        password=_password(given.raw("MQTT_PASSWORD"), given.text("MQTT_PASSWORD_FILE")),
        tls=given.flag("MQTT_TLS") or ca_file is not None,
        ca_file=ca_file,
    )


def _wifi(given: _Settings, name: str, language: str) -> WifiConfig | None:
    """The Wi-Fi card and how to listen with it; None when no card is declared."""
    interface = given.text("WIFI_INTERFACE", "LISTENER_INTERFACE")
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
        away_after=float(given.number("AWAY_AFTER_SECONDS", 900, 30, 86_400)),
        forget_after=float(given.number("FORGET_AFTER_DAYS", 7, 1, 365) * 86_400),
        dwell=given.number("DWELL_MS", 1_000, 120, 5_000) / 1000,
    )
