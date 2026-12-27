"""The Wi-Fi card: monitor mode, the frequency it listens on, the frequencies it can use.

``iw`` drives the card through nl80211 and pyroute2 brings the interface up and down. The
card only listens: monitor mode transmits nothing.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
from pathlib import Path

from pyroute2 import IPRoute
from pyroute2.netlink.exceptions import NetlinkError

from .channels import FALLBACK_FREQUENCIES, enabled_frequencies, monitor_known, survey_times

_LOGGER = logging.getLogger(__name__)
_IW = "iw"
_TIMEOUT = 5.0
_MONITOR_ATTEMPTS = 3
_MONITOR_RETRY = 2.0
_IFF_UP = 0x1


class RadioError(RuntimeError):
    """The card refused a command."""


class Card:
    """One Wi-Fi interface of the host, used in monitor mode."""

    def __init__(self, interface: str, sys_root: Path = Path("/sys/class/net")) -> None:
        self.interface = interface
        self._sys = sys_root / interface

    def exists(self) -> bool:
        """Whether the host has this interface."""
        return self._sys.exists()

    def is_wifi(self) -> bool:
        """Whether the interface is one of a Wi-Fi card."""
        return (self._sys / "phy80211").exists()

    async def knows_monitor(self) -> bool | None:
        """Whether the card lists monitor mode among those it knows; None when it does not say."""
        try:
            return monitor_known(await _run("phy info", _IW, "phy", self.phy(), "info"))
        except RadioError:
            return None

    def mac(self) -> str:
        """The interface's own MAC address, which names the listener."""
        try:
            return (self._sys / "address").read_text(encoding="ascii").strip().lower()
        except OSError:
            raise RadioError("the interface does not exist") from None

    def phy(self) -> str:
        """The wireless device (phy) behind the interface."""
        try:
            return (self._sys / "phy80211" / "name").read_text(encoding="ascii").strip()
        except OSError:
            raise RadioError("the interface is not a Wi-Fi interface") from None

    def blocked(self) -> str | None:
        """How the radio of the card is blocked (rfkill): ``hard``, ``soft``, or None when it is not.

        A hardware switch (``hard``) or the host (``soft``) can keep a radio off: the interface
        then refuses to come up, whatever the listener asks. A state that cannot be read says
        nothing, and the card is tried as it is.
        """
        found: str | None = None
        for switch in sorted((self._sys / "phy80211").glob("rfkill*")):
            for kind in ("hard", "soft"):
                try:
                    on = (switch / kind).read_text(encoding="ascii").strip() == "1"
                except OSError:
                    continue
                if on and found != "hard":
                    found = kind
        return found

    async def frequencies(self) -> tuple[int, ...]:
        """The 2.4, 5 and 6 GHz frequencies the card may listen on, as the regulatory domain allows."""
        try:
            found = enabled_frequencies(await _run("phy info", _IW, "phy", self.phy(), "info"))
        except RadioError:
            found = ()
        if not found:
            _LOGGER.warning("The card did not list its frequencies; the channels allowed in the European Union are used")
            return FALLBACK_FREQUENCIES
        return found

    async def enter_monitor(self) -> None:
        """Put the interface in monitor mode and bring it up, and check that it holds.

        Another program can still be handling the interface (NetworkManager just told to leave
        it, for instance) and undo a step: the mode actually reached is read back, and the
        steps are tried again a few times before giving up. A card whose radio is blocked is
        not tried at all: the error says so, which no number of attempts would. A card that was
        tried and did not hold is given back in station mode, down, as the host had it: it is
        not left half way, in monitor mode with nobody listening.
        """
        blocked = self.blocked()
        if blocked == "hard":
            raise RadioError("the Wi-Fi card is switched off by a hardware switch or by the firmware of the host (rfkill hard block)")
        if blocked == "soft":
            raise RadioError("the Wi-Fi card is blocked by the host (rfkill soft block): `rfkill unblock wifi` on the host lifts it")
        for attempt in range(1, _MONITOR_ATTEMPTS + 1):
            try:
                await asyncio.to_thread(self._set_state, "down")
                await _run("monitor mode", _IW, "dev", self.interface, "set", "type", "monitor")
                await asyncio.to_thread(self._set_state, "up")
                if await self._in_monitor_mode():
                    return
            except RadioError:
                if attempt == _MONITOR_ATTEMPTS:
                    await self._give_back()
                    raise
            if attempt < _MONITOR_ATTEMPTS:
                _LOGGER.warning("Monitor mode did not hold (attempt %d of %d); trying again", attempt, _MONITOR_ATTEMPTS)
                await asyncio.sleep(_MONITOR_RETRY)
        await self._give_back()
        raise RadioError("monitor mode: the interface did not stay in monitor mode")

    async def _give_back(self) -> None:
        """Give back a card that could not be put in monitor mode; what it refuses now changes nothing to the failure."""
        with contextlib.suppress(RadioError):
            await self.leave_monitor()

    async def _in_monitor_mode(self) -> bool:
        """Whether the interface is up and in monitor mode now."""
        info = await _run("interface info", _IW, "dev", self.interface, "info")
        try:
            up = int((self._sys / "flags").read_text(encoding="ascii").strip(), 16) & _IFF_UP
        except (OSError, ValueError):
            return False
        return bool(up) and any(line.split() == ["type", "monitor"] for line in info.splitlines())

    async def leave_monitor(self) -> None:
        """Give the interface back in station mode, down, as the host had it."""
        await asyncio.to_thread(self._set_state, "down")
        await _run("station mode", _IW, "dev", self.interface, "set", "type", "managed")

    async def tune(self, frequency: int, width: int = 20, centre: int | None = None) -> None:
        """Listen on the 20 MHz channel at ``frequency`` (MHz), or on the wider channel that holds it.

        A radio sends most of its data frames as wide as its channel, and a card tuned on
        20 MHz does not decode those. ``width`` (40, 80 or 160 MHz) and ``centre``, the centre
        of that wide channel, tune the card on it; the 20 MHz channel at ``frequency`` stays its
        primary one, where beacons are heard as before.
        """
        wide = [str(width), str(centre)] if width > 20 and centre is not None else []
        await _run("tuning", _IW, "dev", self.interface, "set", "freq", str(frequency), *wide)

    async def survey(self, frequency: int) -> tuple[int, int] | None:
        """How long the card listened to ``frequency`` and found it busy so far, in ms; None when it does not count it.

        This is what Linux asks the driver of a card (nl80211), and only reads counters.
        """
        try:
            return survey_times(await _run("survey", _IW, "dev", self.interface, "survey", "dump"), frequency)
        except RadioError:
            return None

    def _set_state(self, state: str) -> None:
        """Bring the interface up or down; RadioError when it does not exist or the kernel refuses."""
        try:
            with IPRoute() as ipr:
                indexes = ipr.link_lookup(ifname=self.interface)
                if not indexes:
                    raise RadioError("the interface does not exist")
                ipr.link("set", index=indexes[0], state=state)
        except (NetlinkError, OSError) as err:
            # What the kernel refuses (a card another program holds, a right that lacks) comes as an error of
            # the netlink library, and a socket that cannot be opened as one of the system: both are the card
            # refusing a command, tried again and told as such like any other.
            raise RadioError(f"interface {state}: the kernel refused ({type(err).__name__} {getattr(err, 'code', None) or getattr(err, 'errno', None)})") from None


async def _run(operation: str, *command: str) -> str:
    """Run ``command`` and return its output; RadioError naming ``operation`` when it fails or hangs."""
    try:
        process = await asyncio.create_subprocess_exec(
            *command, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE
        )
    except OSError:
        raise RadioError(f"{operation}: {command[0]} cannot be run") from None
    try:
        out, _ = await asyncio.wait_for(process.communicate(), _TIMEOUT)
    except TimeoutError:
        process.kill()
        await process.wait()
        raise RadioError(f"{operation}: {command[0]} did not answer") from None
    if process.returncode:
        # The error text of iw names the interface: only the exit status is kept.
        raise RadioError(f"{operation}: {command[0]} failed with status {process.returncode}")
    return out.decode("utf-8", errors="replace")
