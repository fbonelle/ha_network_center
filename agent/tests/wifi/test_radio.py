"""The card: monitor mode checked after it is set, frequencies read from iw."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest import mock

from hnc_agent.wifi import radio
from hnc_agent.wifi.radio import Card, RadioError


class MonitorMode(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        (self.root / "wl0" / "phy80211").mkdir(parents=True)
        (self.root / "wl0" / "address").write_text("02:00:5e:00:ff:01\n")
        (self.root / "wl0" / "phy80211" / "name").write_text("phy0\n")
        (self.root / "wl0" / "flags").write_text("0x1003\n")
        self.card = Card("wl0", sys_root=self.root)
        patcher = mock.patch.object(radio, "_MONITOR_RETRY", 0)
        patcher.start()
        self.addCleanup(patcher.stop)

    async def run_with(self, types: list[str]) -> list[tuple[str, ...]]:
        """Enter monitor mode while iw reports ``types`` in turn; returns the commands run, kept in ``self.commands`` too."""
        commands: list[tuple[str, ...]] = []
        self.commands = commands
        reported = iter(types)

        async def fake_run(operation: str, *command: str) -> str:
            commands.append(command)
            return f"Interface wl0\n\ttype {next(reported)}\n" if command[-1] == "info" else ""

        with mock.patch.object(radio, "_run", fake_run), mock.patch.object(Card, "_set_state"):
            await self.card.enter_monitor()
        return commands

    def block(self, switch: str, **kinds: str) -> None:
        folder = self.root / "wl0" / "phy80211" / switch
        folder.mkdir(exist_ok=True)
        for kind, value in kinds.items():
            (folder / kind).write_text(value)

    async def test_a_blocked_card_says_so_and_is_not_tried(self) -> None:
        self.assertIsNone(self.card.blocked(), "no switch at all")
        self.block("rfkill0", hard="0\n", soft="0\n")
        self.assertIsNone(self.card.blocked())
        self.assertTrue(await self.run_with(["monitor"]), "a card that is not blocked is used as before")
        self.block("rfkill0", soft="1\n")
        self.assertEqual(self.card.blocked(), "soft")
        with self.assertRaisesRegex(RadioError, "blocked by the host .*rfkill unblock wifi") as raised:
            await self.run_with(["monitor"])
        self.assertNotIn("wl0", str(raised.exception), "the error names no interface")
        # A hardware switch wins over the host's block, whichever switch of the card says so.
        self.block("rfkill3", hard="1\n", soft="0\n")
        self.assertEqual(self.card.blocked(), "hard")
        commands: list[tuple[str, ...]] = []
        with mock.patch.object(radio, "_run", mock.AsyncMock(side_effect=lambda *c: commands.append(c))), \
                self.assertRaisesRegex(RadioError, "hardware switch"):
            await self.card.enter_monitor()
        self.assertEqual(commands, [], "nothing is asked of a blocked card")

    async def test_a_block_that_cannot_be_read_says_nothing(self) -> None:
        self.block("rfkill0", hard="yes", soft="")
        (self.root / "wl0" / "phy80211" / "rfkill1").mkdir()
        (self.root / "wl0" / "phy80211" / "rfkill1" / "soft").mkdir()
        self.assertIsNone(self.card.blocked())
        self.assertTrue(await self.run_with(["monitor"]))

    async def test_monitor_mode_that_holds(self) -> None:
        commands = await self.run_with(["monitor"])
        self.assertEqual(sum(1 for c in commands if c[-1] == "monitor"), 1)

    async def test_mode_undone_by_another_program_is_set_again(self) -> None:
        commands = await self.run_with(["managed", "monitor"])
        self.assertEqual(sum(1 for c in commands if c[-1] == "monitor"), 2)

    async def test_mode_that_never_holds_is_an_error(self) -> None:
        with self.assertRaises(RadioError):
            await self.run_with(["managed"] * 3)
        # The card is not left half way: it is given back in station mode, as the host had it.
        self.assertEqual(self.commands[-1][-3:], ("set", "type", "managed"))
        self.assertEqual(sum(1 for command in self.commands if command[-1] == "managed"), 1, "once, after the last attempt")

    async def test_a_card_that_refuses_every_attempt_is_given_back_and_one_that_was_not_tried_is_left_alone(self) -> None:
        commands: list[tuple[str, ...]] = []

        async def refuse(operation: str, *command: str) -> str:
            commands.append(command)
            if command[-1] == "monitor":
                raise RadioError("monitor mode: iw failed")
            return ""

        with mock.patch.object(radio, "_run", refuse), mock.patch.object(Card, "_set_state") as state, self.assertRaises(RadioError):
            await self.card.enter_monitor()
        self.assertEqual([command[-1] for command in commands], ["monitor"] * 3 + ["managed"])
        self.assertEqual(state.call_args_list[-1].args, ("down",))
        # A blocked card was not touched: nothing is asked of it, not even to go back.
        self.block("rfkill0", type="wlan", soft="1", hard="0")
        commands.clear()
        with mock.patch.object(radio, "_run", refuse), mock.patch.object(Card, "_set_state") as state, self.assertRaises(RadioError):
            await self.card.enter_monitor()
        self.assertEqual((commands, state.call_count), ([], 0))

    async def test_what_the_kernel_refuses_is_a_refusal_of_the_card(self) -> None:
        """The netlink library raises its own error, which escaped the attempts and read as a failure of the function."""
        from pyroute2.netlink.exceptions import NetlinkError

        class Route:
            def __init__(self, error: Exception | None, indexes: list[int]) -> None:
                self.error, self.indexes = error, indexes

            def __enter__(self) -> Route:
                return self

            def __exit__(self, *raised: object) -> None:
                return None

            def link_lookup(self, ifname: str) -> list[int]:
                return self.indexes

            def link(self, *args: object, **kwargs: object) -> None:
                if self.error is not None:
                    raise self.error

        for error in (NetlinkError(16, "Device or resource busy"), NetlinkError(1, "Operation not permitted"), OSError(97, "Address family not supported")):
            with mock.patch.object(radio, "IPRoute", lambda error=error: Route(error, [3])), self.assertRaises(RadioError) as refused:
                self.card._set_state("up")
            self.assertNotIn("wl0", str(refused.exception), "the interface is not named")
        with mock.patch.object(radio, "IPRoute", lambda: Route(None, [])), self.assertRaises(RadioError):
            self.card._set_state("up")
        with mock.patch.object(radio, "IPRoute", lambda: Route(None, [3])):
            self.card._set_state("down")
        # Leaving monitor mode on a card the kernel refuses is told as a refusal too, which whoever gives the card back sets aside.
        with mock.patch.object(radio, "IPRoute", lambda: Route(NetlinkError(19, "No such device"), [3])), self.assertRaises(RadioError):
            await self.card.leave_monitor()

    async def test_interface_down_is_not_monitoring(self) -> None:
        (self.root / "wl0" / "flags").write_text("0x1002\n")
        with self.assertRaises(RadioError):
            await self.run_with(["monitor"] * 3)

    def test_identity(self) -> None:
        self.assertEqual(self.card.mac(), "02:00:5e:00:ff:01")
        self.assertEqual(self.card.phy(), "phy0")
        with self.assertRaises(RadioError):
            Card("absent", sys_root=self.root).mac()


if __name__ == "__main__":
    unittest.main()
