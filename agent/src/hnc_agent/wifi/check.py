"""Whether the declared Wi-Fi card can listen, looked at before anything is asked of it.

Listening takes a card of its own that knows monitor mode, and two rights Docker does not give
by default. Each thing that is missing has its word, which Network Center explains; nothing is
changed on the card to find out.
"""

from __future__ import annotations

from ..core.function import Unavailable
from ..core.host import Host
from ..core.rights import NET_ADMIN, NET_RAW, holds
from .radio import Card

# No card is declared: listening is optional, and this is no fault.
NO_CARD = "no_card"
# The interface does not exist, or is no Wi-Fi interface.
MISSING, NOT_WIFI = "missing", "not_wifi"
# The interface holds an address or carries the default route: listening would cut the agent off.
IN_USE = "in_use"
# The radio is switched off by its hardware, or by the host.
BLOCKED_HARD, BLOCKED_SOFT = "blocked_hard", "blocked_soft"
# Docker did not give the container NET_ADMIN and NET_RAW.
NO_RIGHTS = "no_rights"
# The card does not know monitor mode, or refused it.
NO_MONITOR, REFUSED = "no_monitor", "refused"
REASONS = (NO_CARD, MISSING, NOT_WIFI, IN_USE, BLOCKED_HARD, BLOCKED_SOFT, NO_RIGHTS, NO_MONITOR, REFUSED)


async def check_card(card: Card, host: Host) -> None:
    """Look at the declared card; Unavailable with the first thing that keeps it from listening."""
    if not card.exists():
        raise Unavailable(MISSING)
    if not card.is_wifi():
        raise Unavailable(NOT_WIFI)
    if card.interface in host.addressed or card.interface == host.uplink:
        raise Unavailable(IN_USE)
    if (blocked := card.blocked()) is not None:
        raise Unavailable(BLOCKED_HARD if blocked == "hard" else BLOCKED_SOFT)
    if not holds(NET_ADMIN | NET_RAW):
        raise Unavailable(NO_RIGHTS)
    if await card.knows_monitor() is False:
        raise Unavailable(NO_MONITOR)
