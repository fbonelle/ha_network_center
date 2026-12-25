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
_PREFIX = re.compile(r"^[A-Za-z0-9_-]+(/[A-Za-z0-9_-]+)*$")


class ConfigError(ValueError):
    """A setting is missing or out of its bounds."""


@dataclass(frozen=True, slots=True)
class Config:
    """What the listener needs to run."""

    interface: str
    name: str
    language: str
    mqtt_host: str
    mqtt_port: int
    mqtt_username: str | None
    mqtt_password: str | None
    mqtt_tls: bool
    mqtt_ca_file: str | None
    discovery_prefix: str
    away_after: float
    forget_after: float
    dwell: float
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


def load(env: Mapping[str, str] | None = None) -> Config:
    """The settings of ``env`` (the process environment by default)."""
    source = os.environ if env is None else env

    def text(key: str, default: str | None = None) -> str | None:
        value = source.get(key, "").strip()
        return value or default

    def required(key: str) -> str:
        value = text(key)
        if value is None:
            raise ConfigError(f"{key} is required")
        return value

    def number(key: str, default: int, low: int, high: int) -> int:
        raw = text(key)
        if raw is None:
            return default
        try:
            value = int(raw)
        except ValueError:
            raise ConfigError(f"{key} must be a whole number") from None
        if not low <= value <= high:
            raise ConfigError(f"{key} must lie between {low} and {high}")
        return value

    def flag(key: str) -> bool:
        raw = (text(key) or "false").lower()
        if raw not in ("true", "false", "1", "0", "yes", "no"):
            raise ConfigError(f"{key} must be true or false")
        return raw in ("true", "1", "yes")

    interface = required("LISTENER_INTERFACE")
    if not _INTERFACE.match(interface):
        raise ConfigError("LISTENER_INTERFACE is not an interface name")
    wanted = (text("LISTENER_LANGUAGE", "en") or "en").lower()
    # A code is recognised whatever its case: pt-br is pt-BR.
    language = next((code for code in LANGUAGES if code.lower() == wanted), None)
    if language is None:
        raise ConfigError(f"LISTENER_LANGUAGE must be one of {', '.join(LANGUAGES)}")
    name = text("LISTENER_NAME") or ""
    if len(name) > 64:
        raise ConfigError("LISTENER_NAME must hold at most 64 characters")
    prefix = text("DISCOVERY_PREFIX", "homeassistant") or "homeassistant"
    if not _PREFIX.match(prefix):
        raise ConfigError("DISCOVERY_PREFIX is not a topic prefix")
    password = _password(source.get("MQTT_PASSWORD") or None, text("MQTT_PASSWORD_FILE"))
    ca_file = text("MQTT_CA_FILE")
    if ca_file and not Path(ca_file).is_file():
        raise ConfigError("MQTT_CA_FILE cannot be read")
    # Hopping between channels, the card hears each radio a fraction of the time, and many
    # devices talk every few minutes only: a shorter silence is seldom a departure.
    away = number("AWAY_AFTER_SECONDS", 900, 30, 86_400)
    forget = number("FORGET_AFTER_DAYS", 7, 1, 365) * 86_400
    return Config(
        interface=interface,
        name=name,
        language=language,
        mqtt_host=required("MQTT_HOST"),
        mqtt_port=number("MQTT_PORT", 1883, 1, 65_535),
        mqtt_username=text("MQTT_USERNAME"),
        mqtt_password=password,
        mqtt_tls=flag("MQTT_TLS") or ca_file is not None,
        mqtt_ca_file=ca_file,
        discovery_prefix=prefix,
        away_after=float(away),
        forget_after=float(forget),
        dwell=number("DWELL_MS", 1_000, 120, 5_000) / 1000,
        health_file=Path(text("HEALTH_FILE") or DEFAULT_HEALTH_FILE),
    )
