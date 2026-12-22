"""The card: monitor mode checked after it is set, frequencies read from iw."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest import mock

from hnc_listener import radio
from hnc_listener.radio import Card, RadioError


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
        """Enter monitor mode while iw reports ``types`` in turn; returns the commands run."""
        commands: list[tuple[str, ...]] = []
        reported = iter(types)

        async def fake_run(operation: str, *command: str) -> str:
            commands.append(command)
            return f"Interface wl0\n\ttype {next(reported)}\n" if command[-1] == "info" else ""

        with mock.patch.object(radio, "_run", fake_run), mock.patch.object(Card, "_set_state"):
            await self.card.enter_monitor()
        return commands

    async def test_monitor_mode_that_holds(self) -> None:
        commands = await self.run_with(["monitor"])
        self.assertEqual(sum(1 for c in commands if c[-1] == "monitor"), 1)

    async def test_mode_undone_by_another_program_is_set_again(self) -> None:
        commands = await self.run_with(["managed", "monitor"])
        self.assertEqual(sum(1 for c in commands if c[-1] == "monitor"), 2)

    async def test_mode_that_never_holds_is_an_error(self) -> None:
        with self.assertRaises(RadioError):
            await self.run_with(["managed"] * 3)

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
