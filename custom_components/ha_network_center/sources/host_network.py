"""Whether Home Assistant stands on the network of the home.

In a container with a network of its own, Home Assistant is attached to the network between
the containers of its machine: its adapters, its neighbours and its name server are those of
that network, never of the home. Home Assistant says so itself, with a repair of its ``network``
integration; nothing is asked of the system here.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from homeassistant.helpers import issue_registry as ir

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant

# What Home Assistant lists in Repairs when it runs in a container without the network of its machine.
ISOLATED = "docker_host_network"


def isolated(hass: HomeAssistant) -> bool:
    """Whether Home Assistant runs in a container that does not share the network of its machine."""
    return ir.async_get(hass).async_get_issue("network", ISOLATED) is not None
