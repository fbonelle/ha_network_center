"""The ping: the addresses that are followed, and which of them answer."""

from __future__ import annotations

import asyncio
import dataclasses
import errno
import threading
import unittest
from ipaddress import IPv4Interface
from unittest import mock

from functions.bench import NOWHERE, Bench
from harness import HOST, until
from hnc_agent.core.settings import Settings
from hnc_agent.functions import presence
from hnc_agent.functions.presence import AT_ONCE, TRIES, Presence, ping


class Followed(Bench):
    def setUp(self) -> None:
        super().setUp()
        self.there: dict[str, float] = {"192.168.1.10": 1.234}
        self.asked: list[str] = []
        self.presence = Presence(self.clock, self.changed, self.read_host, self.answer)
        patch = mock.patch.object(presence, "_may_ping", lambda: True)
        patch.start()
        self.addCleanup(patch.stop)

    def answer(self, address: str) -> float | None:
        self.asked.append(address)
        return self.there.get(address)

    async def test_the_followed_addresses_are_asked_and_a_new_one_at_once(self) -> None:
        self.presence.follow(("192.168.1.10", "192.168.1.11", "8.8.8.8"))
        await self.working(self.presence)
        found = await self.finds(self.presence, lambda devices: len(devices) == 2, "the first round")
        self.assertEqual(found, [{"ip": "192.168.1.10", "alive": True, "ms": 1.2, "at": 1_700_001_000}, {"ip": "192.168.1.11", "alive": False, "at": 1_700_001_000}])
        self.assertEqual(self.presence.report(), {"every": 60, "count": 2, "answering": 1, "outside": 1})
        self.assertNotIn("8.8.8.8", self.asked, "nothing outside the networks of the host is asked")
        self.presence.follow(("192.168.1.12",))
        found = await self.finds(self.presence, lambda devices: [item["ip"] for item in devices] == ["192.168.1.12"], "the new one, without waiting")
        self.assertEqual(self.presence.report(), {"every": 60, "count": 1, "answering": 0})

    async def test_no_address_of_the_internet_is_asked_whatever_the_network_and_the_order(self) -> None:
        self.host = dataclasses.replace(HOST, networks=(dataclasses.replace(HOST.networks[0], address=IPv4Interface("192.168.1.5/8")),))
        self.presence.follow(("192.0.2.7", "192.168.9.9"))
        await self.working(self.presence)
        await self.finds(self.presence, lambda devices: devices, "the answer")
        self.assertEqual((self.asked, self.presence.report()["outside"]), (["192.168.9.9"], 1))

    async def test_the_answers_of_a_network_the_host_left_go_with_it(self) -> None:
        self.presence.follow(("192.168.1.10",))
        await self.working(self.presence)
        await self.finds(self.presence, lambda devices: devices, "the answer")
        self.presence.leave(())
        self.assertEqual(self.devices(self.presence), [])

    async def test_it_goes_on_every_minute(self) -> None:
        self.presence.follow(("192.168.1.10",))
        self.presence.tune(Settings(ping_every=0.01))
        await self.working(self.presence)
        await until(lambda: len(self.asked) > 2, "the next rounds")
        self.there.clear()
        await self.finds(self.presence, lambda devices: devices and not devices[0]["alive"], "the one that left")

    async def test_another_rhythm_starts_with_a_round(self) -> None:
        self.presence.follow(("192.168.1.10",))
        await self.working(self.presence)
        await until(lambda: len(self.asked) == 1, "the first round")
        self.presence.tune(Settings())
        await asyncio.sleep(0.05)
        self.assertEqual(len(self.asked), 1, "the same rhythm changes nothing")
        self.presence.tune(Settings(ping_every=30))
        await until(lambda: len(self.asked) == 2, "a round at once")
        self.assertEqual(self.presence.report()["every"], 30)

    async def test_a_question_that_cannot_leave_says_nothing_and_stops_no_other(self) -> None:
        def ask(address: str) -> float | None:
            if address == "192.168.1.11":
                raise OSError(errno.ENETUNREACH, "synthetic")
            return 1.0

        self.presence = Presence(self.clock, self.changed, self.read_host, ask)
        self.presence.follow(("192.168.1.10", "192.168.1.11"))
        run = await self.working(self.presence)
        found = await self.finds(self.presence, bool, "the one that answers")
        self.assertEqual([(item["ip"], item["alive"]) for item in found], [("192.168.1.10", True)])
        self.assertFalse(run.done())

    async def test_a_few_are_asked_at_once(self) -> None:
        busy, most, lock = [0], [0], threading.Lock()
        done = threading.Event()

        def slow(address: str) -> float:
            with lock:
                busy[0] += 1
                most[0] = max(most[0], busy[0])
            done.wait(0.02)
            with lock:
                busy[0] -= 1
            return 1.0

        found = Presence(self.clock, self.changed, self.read_host, slow)
        found.follow(tuple(f"192.168.1.{index}" for index in range(100, 130)))
        await self.working(found)
        await self.finds(found, lambda devices: len(devices) == 30, "all of them")
        self.assertLessEqual(most[0], AT_ONCE)

    async def test_it_takes_a_network_and_a_right(self) -> None:
        with mock.patch.object(presence, "_may_ping", lambda: False):
            await self.refused(self.presence, "no_rights")
        self.host = NOWHERE
        await self.refused(self.presence, "no_network")


class Pings(unittest.TestCase):
    def test_one_that_misses_a_ping_is_asked_again_before_it_is_said_absent(self) -> None:
        for answers, expected in (([None, False, 3.0], 3.0), ([0.0], 0.0), ([None] * TRIES, None), ([False] * TRIES, None)):
            with self.subTest(answers=answers), mock.patch.object(presence.ping3, "ping", side_effect=answers) as asked:
                self.assertEqual(ping("192.168.1.10"), expected)
                self.assertEqual(asked.call_count, len(answers))

    def test_nobody_at_an_address_is_no_answer_and_a_network_down_no_reading(self) -> None:
        with mock.patch.object(presence.ping3, "ping", side_effect=OSError(errno.EHOSTUNREACH, "synthetic")):
            self.assertIsNone(presence.ping("192.168.1.10"))
        with mock.patch.object(presence.ping3, "ping", side_effect=OSError(errno.ENETUNREACH, "synthetic")), self.assertRaises(OSError):
            presence.ping("192.168.1.10")

    def test_the_right_to_ping_is_the_one_of_the_kernel(self) -> None:
        with mock.patch.object(presence, "holds", lambda wanted: True):
            self.assertTrue(presence._may_ping())
        with mock.patch.object(presence, "holds", lambda wanted: False):
            for number, expected in ((errno.EPERM, False), (errno.EACCES, False), (errno.EMFILE, True)):
                with self.subTest(number=number), mock.patch.object(presence.socket, "socket", side_effect=OSError(number, "x")):
                    self.assertEqual(presence._may_ping(), expected)


class ForReal(Bench):
    async def test_the_loopback_answers(self) -> None:
        if not presence._may_ping():
            self.skipTest("this host lets nobody ping")
        self.assertIsNotNone(ping("127.0.0.1"))
