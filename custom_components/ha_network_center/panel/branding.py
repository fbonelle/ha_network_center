"""Localized integration name shared by the config entry and sidebar."""

from __future__ import annotations

from homeassistant.core import HomeAssistant
from homeassistant.helpers.translation import async_get_translations

from ..const import DOMAIN


async def async_display_name(hass: HomeAssistant) -> str:
    labels = await async_get_translations(hass, hass.config.language, "config", [DOMAIN])
    return labels.get(f"component.{DOMAIN}.config.step.user.title", "Network Center")
