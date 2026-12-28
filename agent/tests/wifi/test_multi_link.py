"""A Wi-Fi 7 multi-link client is known by the address the network knows it by, not by the address of a link."""

from __future__ import annotations

import json
import unittest

from hnc_agent.wifi.contract import client_attributes
from hnc_agent.wifi.frames import ClientFrame, decode
from hnc_agent.wifi.tracker import LINK_HOLD, LINKS_A_CLIENT, Action, Change, Kind, Tracker
from scapy.layers.dot11 import Dot11Elt
from synthetic import AP_5, AP_24, CLIENT, CLIENT_2, association, heard_once

DECLARED = frozenset({AP_5, AP_24})
MLD = "02:00:5e:20:00:01"
LINK_2 = "02:00:5e:10:00:03"


def multi_link(address: str, *, kind: int = 0, length: int = 7, cut: int = 0) -> Dot11Elt:
    """A Multi-Link element: control (type in its first three bits), common information length, MLD address."""
    body = bytes([107, kind, 0, length]) + bytes.fromhex(address.replace(":", ""))
    return Dot11Elt(ID=255, info=body[:len(body) - cut])


def asked(*elements: Dot11Elt, client: str = CLIENT) -> ClientFrame:
    found = decode(association(client, AP_5, *elements), DECLARED)
    assert isinstance(found, ClientFrame)
    return found


class Named(unittest.TestCase):
    def test_a_request_to_join_names_the_address_of_the_device(self) -> None:
        self.assertEqual(asked(multi_link(MLD)).mld, MLD)
        self.assertEqual(asked(multi_link(MLD, length=9)).mld, MLD, "a longer common information starts the same way")
        self.assertIsNone(asked().mld, "a client on one link names none")
        self.assertEqual(asked(multi_link(MLD)).client, CLIENT, "the frame itself came from the link address")

    def test_what_names_no_device(self) -> None:
        for name, element in (("the address the request came from", multi_link(CLIENT)), ("a declared BSSID", multi_link(AP_24)),
                              ("a group address", multi_link("01:00:5e:00:00:01")), ("the null address", multi_link("00:00:00:00:00:00")),
                              ("another type of the element", multi_link(MLD, kind=1)), ("a common information too short", multi_link(MLD, length=3)),
                              ("an element cut short", multi_link(MLD, cut=2))):
            with self.subTest(name):
                self.assertIsNone(asked(element).mld)


class Known(unittest.TestCase):
    def setUp(self) -> None:
        self.tracker = Tracker(300.0, 7 * 86400.0)
        self.tracker.set_declared(DECLARED)
        heard_once(self.tracker, CLIENT, CLIENT_2, MLD, at=0.0)

    def test_the_client_is_met_under_its_own_address_whichever_link_is_heard(self) -> None:
        tracker = self.tracker
        self.assertEqual(tracker.client_frame(ClientFrame(CLIENT, AP_5, 5240, -50, present=False, mld=MLD), 1.0), [])
        self.assertEqual(tracker.client_frame(ClientFrame(CLIENT, AP_5, 5240, -50), 2.0), [Change(Kind.CLIENT, MLD, Action.ANNOUNCE)])
        self.assertEqual(list(tracker.clients), [MLD])
        self.assertEqual(tracker.clients[MLD].links, (CLIENT,))
        # A second link, on the other radio: the same client, and its attributes say both.
        changes = tracker.client_frame(ClientFrame(LINK_2, AP_24, 2412, -60, present=False, mld=MLD), 3.0)
        self.assertIn(Change(Kind.CLIENT, MLD, Action.ATTRIBUTES), changes)
        tracker.client_frame(ClientFrame(LINK_2, AP_24, 2412, -60), 4.0)
        self.assertEqual((list(tracker.clients), tracker.clients[MLD].links, tracker.clients[MLD].bssid), ([MLD], (CLIENT, LINK_2), AP_5),
                         "one client, placed where it was first heard while that link is heard")
        self.assertEqual(json.loads(client_attributes(tracker.clients[MLD], None))["links"], [CLIENT, LINK_2])

    def test_a_client_met_under_a_link_address_leaves_for_its_own(self) -> None:
        tracker = self.tracker
        tracker.client_frame(ClientFrame(CLIENT, AP_5, 5240, -50), 1.0)
        self.assertEqual(list(tracker.clients), [CLIENT], "heard before its request to join: its link address is all that is known")
        changes = tracker.client_frame(ClientFrame(CLIENT, AP_5, 5240, -50, present=False, mld=MLD), 2.0)
        self.assertEqual(changes, [Change(Kind.CLIENT, CLIENT, Action.REMOVE)])
        self.assertEqual(tracker.client_frame(ClientFrame(CLIENT, AP_5, 5240, -50), 3.0), [Change(Kind.CLIENT, MLD, Action.ANNOUNCE)])
        self.assertEqual(list(tracker.clients), [MLD])

    def test_a_request_that_names_no_device_ends_the_link_a_former_one_made(self) -> None:
        """A forged request linked a client to another address for good: its frames were told under that address."""
        tracker = self.tracker
        tracker.client_frame(ClientFrame(MLD, AP_5, 5240, -50), 1.0)
        tracker.client_frame(ClientFrame(CLIENT, AP_5, 5240, -50), 1.0)
        self.assertEqual(sorted(tracker.clients), sorted([CLIENT, MLD]), "two clients, each under its own address")
        # A request to join from the address of the first one names the second one as its device.
        changes = tracker.client_frame(ClientFrame(CLIENT, AP_5, 5240, -50, present=False, mld=MLD), 2.0)
        self.assertEqual(changes, [Change(Kind.CLIENT, CLIENT, Action.REMOVE), Change(Kind.CLIENT, MLD, Action.ATTRIBUTES)])
        self.assertEqual(tracker.clients[MLD].links, (CLIENT,))
        self.assertEqual(tracker.client_frame(ClientFrame(CLIENT, AP_5, 5240, -50), 3.0), [], "its frames are those of the other one")
        # Its next request to join names no device: the address is its own again, and the other client gives it back.
        changes = tracker.client_frame(ClientFrame(CLIENT, AP_5, 5240, -50, present=False), 4.0)
        self.assertEqual(changes, [Change(Kind.CLIENT, MLD, Action.ATTRIBUTES)])
        self.assertEqual((tracker._links, tracker.clients[MLD].links), ({}, ()))
        self.assertEqual(json.loads(client_attributes(tracker.clients[MLD], None)).get("links") or [], [], "nothing of the link is taken back after a restart")
        self.assertEqual(tracker.client_frame(ClientFrame(CLIENT, AP_5, 5240, -50), 5.0), [Change(Kind.CLIENT, CLIENT, Action.ANNOUNCE)])
        self.assertEqual(sorted(tracker.clients), sorted([CLIENT, MLD]))
        # A request without the element from an address nothing linked changes nothing, and a multi-link client that asks again stays one.
        self.assertEqual(tracker.client_frame(ClientFrame(LINK_2, AP_24, 2412, -60, present=False), 6.0), [])
        tracker.client_frame(ClientFrame(LINK_2, AP_24, 2412, -60, present=False, mld=MLD), 7.0)
        tracker.client_frame(ClientFrame(LINK_2, AP_24, 2412, -60, present=False, mld=MLD), 8.0)
        self.assertEqual((tracker._links, tracker.clients[MLD].links), ({LINK_2: MLD}, (LINK_2,)))
        # A link to a device that was never heard is forgotten the same way, with nobody to tell.
        other = Tracker(300.0, 7 * 86400.0)
        other.set_declared(DECLARED)
        other.client_frame(ClientFrame(CLIENT, AP_5, 5240, -50, present=False, mld=MLD), 1.0)
        self.assertEqual(other.client_frame(ClientFrame(CLIENT, AP_5, 5240, -50, present=False), 2.0), [])
        self.assertEqual(other._links, {})

    def test_a_request_to_join_is_a_first_hearing_of_the_device_it_names(self) -> None:
        tracker = Tracker(300.0, 7 * 86400.0)
        tracker.set_declared(DECLARED)
        tracker.client_frame(ClientFrame(CLIENT, AP_5, 5240, -50, present=False, mld=MLD), 1.0)
        self.assertEqual(tracker.client_frame(ClientFrame(CLIENT, AP_5, 5240, -50), 2.0), [Change(Kind.CLIENT, MLD, Action.ANNOUNCE)])

    def test_a_client_that_talks_on_two_links_is_not_told_as_moving(self) -> None:
        tracker = self.tracker
        tracker.client_frame(ClientFrame(CLIENT, AP_5, 5240, -50, present=False, mld=MLD), 1.0)
        tracker.client_frame(ClientFrame(LINK_2, AP_24, 2412, -60, present=False, mld=MLD), 1.0)
        tracker.client_frame(ClientFrame(CLIENT, AP_5, 5240, -50), 2.0)
        told = []
        for n in range(100):
            link, bssid, frequency = ((LINK_2, AP_24, 2412), (CLIENT, AP_5, 5240))[n % 2]
            told += tracker.client_frame(ClientFrame(link, bssid, frequency, -55), 2.0 + n * 0.1)
        self.assertEqual(told, [], "interleaved frames of its two links publish nothing")
        client = tracker.clients[MLD]
        self.assertEqual((client.bssid, client.frequency, client.rssi), (AP_5, 5240, -55), "it stays where it is placed")
        self.assertAlmostEqual(client.last_seen, 11.9, msg="a frame on either link is the client being there")
        # The link it is placed with goes silent: after the hold, the other link places it, once.
        self.assertEqual(tracker.client_frame(ClientFrame(LINK_2, AP_24, 2412, -60), 11.8 + LINK_HOLD - 1), [])
        moved = tracker.client_frame(ClientFrame(LINK_2, AP_24, 2412, -60), 11.8 + LINK_HOLD + 1)
        self.assertEqual(moved, [Change(Kind.CLIENT, MLD, Action.ATTRIBUTES)])
        self.assertEqual((client.bssid, client.frequency), (AP_24, 2412))
        self.assertEqual(tracker.client_frame(ClientFrame(LINK_2, AP_24, 2412, -60), 11.8 + LINK_HOLD + 2), [])

    def test_a_client_on_one_link_roams_at_once(self) -> None:
        tracker = self.tracker
        tracker.client_frame(ClientFrame(CLIENT_2, AP_5, 5240, -50), 1.0)
        self.assertEqual(tracker.client_frame(ClientFrame(CLIENT_2, AP_24, 2412, -50), 2.0), [Change(Kind.CLIENT, CLIENT_2, Action.ATTRIBUTES)])

    def test_a_client_on_one_link_is_untouched(self) -> None:
        tracker = self.tracker
        tracker.client_frame(ClientFrame(CLIENT_2, AP_5, 5240, -50, present=False), 1.0)
        tracker.client_frame(ClientFrame(CLIENT_2, AP_5, 5240, -50), 2.0)
        self.assertEqual((list(tracker.clients), tracker.clients[CLIENT_2].links), ([CLIENT_2], ()))
        self.assertEqual(json.loads(client_attributes(tracker.clients[CLIENT_2], None))["links"], [])

    def test_the_links_are_taken_back_after_a_restart_and_bounded(self) -> None:
        tracker = self.tracker
        attributes = {"bssid": AP_5, "frequency": 5240, "last_seen_ts": 90.0,
                      "links": [CLIENT.upper().replace(":", "-"), "nothing", 3, MLD, LINK_2]}
        tracker.restore_client(MLD, attributes, 100.0, True)
        self.assertEqual(tracker.clients[MLD].links, (CLIENT, LINK_2), "addresses only, and never its own")
        self.assertEqual(tracker.client_frame(ClientFrame(LINK_2, AP_5, 5240, -50), 101.0), [], "a frame on a link is the client's")
        self.assertEqual(list(tracker.clients), [MLD])
        for damaged in (None, "text", {"a": 1}, 7):
            other = Tracker(300.0, 7 * 86400.0)
            other.set_declared(DECLARED)
            other.restore_client(MLD, {**attributes, "links": damaged}, 100.0, True)
            self.assertEqual(other.clients[MLD].links, ())
        # One client keeps a bounded number of links.
        for n in range(LINKS_A_CLIENT + 3):
            tracker.client_frame(ClientFrame(f"02:00:5e:30:00:{n:02x}", AP_5, 5240, -50, present=False, mld=MLD), 102.0)
        self.assertEqual(len(tracker.clients[MLD].links), LINKS_A_CLIENT)


if __name__ == "__main__":
    unittest.main()
