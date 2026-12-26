"""The rights of the process, as its kernel writes them."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest import mock

from hnc_agent.core import rights
from hnc_agent.core.rights import NET_ADMIN, NET_RAW, holds


class Rights(unittest.TestCase):
    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.status = Path(folder.name) / "status"
        patch = mock.patch.object(rights, "STATUS", self.status)
        patch.start()
        self.addCleanup(patch.stop)

    def test_each_right_is_read_from_the_kernel(self) -> None:
        for held, both, raw in (("0000000000003000", True, True), ("0000000000001000", False, False), ("0000000000002000", False, True), ("0", False, False)):
            self.status.write_text(f"Name:\tpython\nCapEff:\t{held}\n", encoding="ascii")
            with self.subTest(held=held):
                self.assertEqual((holds(NET_ADMIN | NET_RAW), holds(NET_RAW)), (both, raw))

    def test_what_cannot_be_read_keeps_nothing_from_being_tried(self) -> None:
        self.assertTrue(holds(NET_RAW), "no such file")
        for written in ("CapEff:\tnothing\n", "CapEff:\n", "Name:\tpython\n"):
            self.status.write_text(written, encoding="ascii")
            with self.subTest(written=written):
                self.assertTrue(holds(NET_RAW))
