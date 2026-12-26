"""What Network Center asks of the Wi-Fi listener, and what is done of it.

An order is read whole before anything is applied: one that does not follow its form is
refused and what holds stays, published again so that Home Assistant shows it.
"""

from __future__ import annotations

import logging
from collections.abc import Mapping

from ..core import logs
from ..links.mqtt import Order
from .addresses import SLOTS, parse_slot, slot_text
from .capture import CaptureError
from .contract import START
from .publisher import Publisher
from .retained import Memory
from .state import State
from .tracker import Action, Change, Kind

_LOGGER = logging.getLogger(__name__)


class Orders:
    """The orders of the contract, each with its topic."""

    def __init__(self, state: State, publisher: Publisher, memory: Memory) -> None:
        self._state = state
        self._publisher = publisher
        self._memory = memory

    def table(self) -> Mapping[str, Order]:
        """The topics listened to, each with what answers it."""
        contract = self._state.require_contract()
        slots: dict[str, Order] = {contract.slot_command_topic(n): self._slot_order(n) for n in range(1, SLOTS + 1)}
        return slots | {
            contract.follow_command_topic: self.set_follow,
            contract.log_level_command_topic: self.set_log_level,
            contract.forget_command_topic: self.forget,
            contract.analysis_command_topic: self.ask_analysis,
        }

    def _slot_order(self, n: int) -> Order:
        async def answer(payload: str) -> None:
            await self.set_slot(n, payload)

        return answer

    async def set_slot(self, n: int, payload: str) -> None:
        """Listen to the BSSIDs of list ``n`` from now on."""
        parsed = parse_slot(payload)
        if parsed is None:
            _LOGGER.warning("A BSSID list was refused: it does not follow the slot form")
            return
        state, topic = self._state, self._state.require_contract().slot_topic(n)
        former = state.slots[n - 1]
        state.slots[n - 1] = parsed
        try:
            changes = state.apply_declared()
        except CaptureError:
            # A list the capture cannot take is refused like one that is malformed: the former
            # list stays applied and published, and the session goes on.
            state.slots[n - 1] = former
            state.apply_declared()
            _LOGGER.warning("BSSID list %d was refused: the capture could not take it; the former list stays", n)
            await self._publisher.publish(topic, slot_text(former))
            return
        await self._publisher.publish(topic, slot_text(parsed))
        for change in changes:
            await self._publisher.change(change)
        await self._publisher.info()
        state.plan_changed.set()
        _LOGGER.info("BSSID list %d changed; %d BSSIDs declared", n, len(state.declared))

    async def set_follow(self, payload: str) -> None:
        """Stay on one radio, or share the time between all of them again when the list is empty."""
        parsed = parse_slot(payload)
        if parsed is None:
            _LOGGER.warning("A radio to follow was refused: it does not follow the slot form")
            return
        state = self._state
        state.follow = parsed
        await self._publisher.publish(state.require_contract().follow_topic, slot_text(parsed))
        state.plan_changed.set()
        _LOGGER.info("The radio to follow changed: %d BSSIDs, %d of them declared", len(parsed), len(state.followed))

    async def forget(self, payload: str) -> None:
        """Forget the clients removed from Network Center, and clear what the broker holds of them.

        A client the listener does not know is cleared all the same: the broker may hold what
        an earlier run left of it.
        """
        clients = parse_slot(payload)
        if not clients:
            _LOGGER.warning("A list of clients to forget was refused: it does not follow the slot form")
            return
        for mac in sorted(clients):
            self._memory.drop_client(mac)
            await self._publisher.change(Change(Kind.CLIENT, mac, Action.REMOVE))
        _LOGGER.info("Forgot clients removed from Network Center: count=%d", len(clients))

    async def ask_analysis(self, payload: str) -> None:
        """An analysis starts at the next change of channel; one asked while another runs is that one."""
        if payload.strip().lower() != START:
            _LOGGER.warning("A command of the analysis was refused: it is none the listener knows")
            return
        if self._state.analysis_asked:
            _LOGGER.info("An analysis of the channels is already asked or running")
            return
        self._state.analysis_asked = True
        self._state.plan_changed.set()

    async def set_log_level(self, payload: str) -> None:
        """Apply the level chosen in Home Assistant; it holds until the service restarts."""
        topic = self._state.require_contract().log_level_topic
        wanted, former = payload.strip().upper(), logs.current_level()
        if wanted not in logs.LEVELS:
            _LOGGER.warning("A log level was refused: it is none of the levels of the listener; the level stays %s", former)
            await self._publisher.publish(topic, former)
            return
        # The change is told while the more talkative of the two levels applies.
        quieter = logs.LEVELS.index(wanted) > logs.LEVELS.index(former)
        if not quieter:
            logs.set_level(wanted)
        if wanted != former:
            _LOGGER.info("Log level changed: from=%s to=%s (until the next restart)", former, wanted)
        logs.set_level(wanted)
        await self._publisher.publish(topic, wanted)
