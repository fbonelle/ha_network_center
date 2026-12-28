"""Last known access point of a sleeping client, and the candidates of a waiting one."""

from __future__ import annotations

from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import MagicMock
from uuid import UUID

from custom_components.ha_network_center.runtime.coordinator import Runtime
from custom_components.ha_network_center.model.refresh_readings import RefreshReadings
from custom_components.ha_network_center.model.models import Node
from custom_components.ha_network_center.sources.network_sources import NetworkSources
from custom_components.ha_network_center.model.thresholds import DEFAULTS, LAST_RADIO_DAYS
from custom_components.ha_network_center.model.topology import Topology

ROUTER = Node(UUID(int=1), "Router", node_type="router", is_root=True, broadcast_ssids="Home\nHome_2G")
LIVING = Node(UUID(int=2), "Living room", node_type="access_point", parent_id=ROUTER.node_id, link="wired",
              broadcast_ssids="Home_2G")
CELLAR = Node(UUID(int=3), "Cellar", node_type="access_point", parent_id=ROUTER.node_id, link="wired",
              broadcast_ssids="Cellar")
UPSTAIRS = Node(UUID(int=4), "Upstairs", node_type="access_point", parent_id=ROUTER.node_id, link="wired")
SCREEN = Node(UUID(int=5), "Screen", link="wifi", bssid_entity="sensor.screen_bssid")
OTHER = Node(UUID(int=6), "Other router", node_type="router", is_root=True)
REMOTE = Node(UUID(int=7), "Remote AP", node_type="access_point", parent_id=OTHER.node_id, link="wired")


def runtime(*nodes):
    fake = SimpleNamespace(topology=Topology(nodes or (ROUTER, LIVING, CELLAR, UPSTAIRS, SCREEN, OTHER, REMOTE)),
                           last_radio={}, _radio_heard=set(), _last_radio_saved={}, _candidate_memo={}, _wired_without_candidate=0, _kept_wifi=frozenset(),
                           maintenance_store=MagicMock(), thresholds=dict(DEFAULTS))
    fake.save_kept = lambda delay: fake.maintenance_store.async_delay_save(dict, delay)
    return fake


def readings(**values):
    return RefreshReadings(**{"network_routers": {}, "estimated_wifi": {}, "wifi": {}, "sources": None, **values})


class LastRadioTests(TestCase):
    def test_a_client_keeps_its_last_access_point_while_it_sleeps(self):
        coordinator = runtime()
        Runtime._remember_radios(coordinator, readings(observed_wifi={SCREEN.node_id: str(LIVING.node_id)}), 1000)
        self.assertEqual(coordinator.last_radio, {SCREEN.node_id: (str(LIVING.node_id), 1000)})
        coordinator.maintenance_store.async_delay_save.assert_called_once()
        # Observed again within the hour: the time is exact, the store is not written again.
        Runtime._remember_radios(coordinator, readings(observed_wifi={SCREEN.node_id: str(LIVING.node_id)}), 1500)
        self.assertEqual(coordinator.maintenance_store.async_delay_save.call_count, 1)
        asleep = readings()
        Runtime._remember_radios(coordinator, asleep, 5000)
        self.assertEqual(asleep.last_wifi, {SCREEN.node_id: (str(LIVING.node_id), 1500)})
        # An hour after the last save the store is written again.
        Runtime._remember_radios(coordinator, readings(observed_wifi={SCREEN.node_id: str(LIVING.node_id)}), 4600)
        self.assertEqual(coordinator.maintenance_store.async_delay_save.call_count, 2)

    def test_a_current_observation_another_network_or_thirty_days_set_it_aside(self):
        coordinator = runtime()
        coordinator.last_radio = {SCREEN.node_id: (str(LIVING.node_id), 1000)}
        current = readings(observed_wifi={SCREEN.node_id: str(UPSTAIRS.node_id)})
        Runtime._remember_radios(coordinator, current, 2000)
        self.assertEqual(current.last_wifi, {})
        self.assertEqual(coordinator.last_radio[SCREEN.node_id], (str(UPSTAIRS.node_id), 2000))
        elsewhere = readings(network_routers={SCREEN.node_id: str(OTHER.node_id)})
        Runtime._remember_radios(coordinator, elsewhere, 3000)
        self.assertEqual(elsewhere.last_wifi, {}, "the router now places the client on another network")
        late = readings()
        Runtime._remember_radios(coordinator, late, 2000 + DEFAULTS[LAST_RADIO_DAYS] * 86400)
        self.assertEqual(late.last_wifi, {})

    def test_the_access_point_a_listener_heard_a_client_with_is_kept_once_it_hears_it_no_longer(self):
        coordinator, client = runtime(), SCREEN.node_id
        heard = lambda: readings(estimated_wifi={client: str(LIVING.node_id)}, listener_wifi={client})  # noqa: E731
        Runtime._remember_radios(coordinator, heard(), 1000)
        current = heard()
        Runtime._remember_radios(coordinator, current, 1900)
        self.assertEqual((coordinator.last_radio, current.last_wifi), ({client: (str(LIVING.node_id), 1900)}, {}),
                         "while it is heard the memory follows the refresh, and nothing is told as past: a reading places it now")
        # The listener turns it away after its delay, and says when it last heard it.
        left = readings(left_radios={client: (str(LIVING.node_id), 1000, 2.4)})
        Runtime._remember_radios(coordinator, left, 1905)
        self.assertEqual(left.last_wifi, {client: (str(LIVING.node_id), 1000)}, "the exact time replaces the one of the refresh")
        # The listener itself goes away: what it said stays.
        silent = readings()
        Runtime._remember_radios(coordinator, silent, 5000)
        self.assertEqual(silent.last_wifi, {client: (str(LIVING.node_id), 1000)})
        self.assertEqual(coordinator.maintenance_store.async_delay_save.call_count, 1, "the same access point is not written at each refresh")

    def test_a_client_heard_at_each_refresh_tells_nothing_that_moves_with_the_clock(self):
        coordinator, client = runtime(), SCREEN.node_id
        told = []
        for now in (1000, 1005, 1010, 1015, 4700):
            current = readings(estimated_wifi={client: str(LIVING.node_id)}, listener_wifi={client})
            Runtime._remember_radios(coordinator, current, now)
            told.append(current.last_wifi)
        self.assertEqual(told, [{}] * 5, "its row would otherwise carry another time, and make another revision, at every refresh")
        self.assertEqual(coordinator.last_radio, {client: (str(LIVING.node_id), 4700)}, "the memory is exact all the same")
        self.assertEqual(coordinator.maintenance_store.async_delay_save.call_count, 2, "written when first heard, then an hour later")
        # The listener goes away without a word: the client keeps the access point of the last refresh that had it heard.
        gone = readings()
        Runtime._remember_radios(coordinator, gone, 4705)
        self.assertEqual(gone.last_wifi, {client: (str(LIVING.node_id), 4700)})
        # A source that names another access point now is the current reading, and the listener's is not told either.
        named = readings(observed_wifi={client: str(UPSTAIRS.node_id)}, estimated_wifi={client: str(LIVING.node_id)}, listener_wifi={client})
        Runtime._remember_radios(coordinator, named, 4710)
        self.assertEqual(named.last_wifi, {})

    def test_the_latest_of_what_a_router_named_and_a_listener_heard_is_kept(self):
        coordinator, client = runtime(), SCREEN.node_id
        Runtime._remember_radios(coordinator, readings(observed_wifi={client: str(UPSTAIRS.node_id)}), 2000)
        older = readings(left_radios={client: (str(LIVING.node_id), 1500, None)})
        Runtime._remember_radios(coordinator, older, 2100)
        self.assertEqual(older.last_wifi, {client: (str(UPSTAIRS.node_id), 2000)}, "heard before the router named another one")
        newer = readings(left_radios={client: (str(LIVING.node_id), 2050, None)})
        Runtime._remember_radios(coordinator, newer, 2200)
        self.assertEqual(newer.last_wifi, {client: (str(LIVING.node_id), 2050)}, "heard after")
        both = readings(observed_wifi={client: str(UPSTAIRS.node_id)}, left_radios={client: (str(LIVING.node_id), 2150, None)})
        Runtime._remember_radios(coordinator, both, 2300)
        self.assertEqual((both.last_wifi, coordinator.last_radio[client]), ({}, (str(UPSTAIRS.node_id), 2300)), "named now")

    def test_an_access_point_attached_below_the_equipment_is_no_longer_its_last_known_one(self):
        bridge = Node(SCREEN.node_id, "Wi-Fi bridge", link="wifi", bssid_entity="sensor.bridge_bssid")
        before = runtime(ROUTER, LIVING, bridge)
        Runtime._remember_radios(before, readings(observed_wifi={bridge.node_id: str(LIVING.node_id)}), 1000)
        # The access point is then attached under the bridge, by mistake, and a television under it.
        below = Node(LIVING.node_id, "Living room", node_type="access_point", parent_id=bridge.node_id, link="wifi")
        after = runtime(ROUTER, below, bridge, Node(UUID(int=9), "Television", parent_id=below.node_id, link="wifi"))
        after.last_radio = dict(before.last_radio)
        told = readings()
        Runtime._remember_radios(after, told, 2000)
        self.assertEqual(told.last_wifi, {}, "each would hang from the other, and both would leave every view")
        self.assertEqual(after.last_radio, before.last_radio, "the memory stays, for the day the tree is put right")
        right = runtime(ROUTER, LIVING, bridge)
        right.last_radio = dict(after.last_radio)
        told = readings()
        Runtime._remember_radios(right, told, 3000)
        self.assertEqual(told.last_wifi, {bridge.node_id: (str(LIVING.node_id), 1000)})

    def test_a_declared_parent_or_a_wired_link_needs_no_memory(self):
        for node in (Node(SCREEN.node_id, "Screen", link="wifi", parent_id=LIVING.node_id),
                     Node(SCREEN.node_id, "Screen", link="wired")):
            coordinator = runtime(ROUTER, LIVING, CELLAR, UPSTAIRS, node)
            coordinator.last_radio = {SCREEN.node_id: (str(LIVING.node_id), 1000)}
            result = readings()
            Runtime._remember_radios(coordinator, result, 2000)
            self.assertEqual(result.last_wifi, {})


class AbsentClientTests(TestCase):
    def test_a_client_its_tracker_no_longer_reports_stays_on_its_declared_router_network(self):
        absent = Node(UUID(int=8), "Absent client", link="wifi", router_tracker="device_tracker.absent",
                      tracker_router_id=ROUTER.node_id)
        coordinator = runtime(ROUTER, LIVING, absent)
        coordinator.source_states = SimpleNamespace(get=lambda entity: None)
        coordinator.network_sources = NetworkSources(coordinator.topology)
        now = readings(wifi={absent.node_id: {"radio_ap": None}})
        Runtime._place_node(coordinator, absent, now, SimpleNamespace(async_get=lambda entity: None), 1000)
        self.assertEqual(now.network_routers, {absent.node_id: str(ROUTER.node_id)},
                         "an absent client is on the network of the router declared for its tracker")
        self.assertEqual(now.observed_wifi, {}, "its absence names no access point")
        self.assertEqual(now.kept_on_router, 1, "the decision is counted for the trace")


class CandidateTests(TestCase):
    def payload(self, node, router=str(ROUTER.node_id), ssid=None, observed=None, estimated=None):
        return Runtime._candidate_payload(runtime(ROUTER, LIVING, CELLAR, UPSTAIRS, node, OTHER, REMOTE), node,
                                          observed or {}, estimated or {}, router, {"observed_ssid": ssid})

    def test_the_network_name_sets_aside_radios_that_do_not_broadcast_it(self):
        result = self.payload(SCREEN, ssid="Home_2G")
        self.assertEqual(result["access_point_candidates"],
                         [str(ROUTER.node_id), str(LIVING.node_id), str(UPSTAIRS.node_id)])
        self.assertEqual(result["access_point_excluded"], [str(CELLAR.node_id)])

    def test_a_declared_name_is_compared_as_written_spaces_included(self):
        spaced = Node(UUID(int=8), "Garage", node_type="access_point", parent_id=ROUTER.node_id, link="wired", broadcast_ssids="Home_2G ")
        def read(ssid):
            return Runtime._candidate_payload(runtime(ROUTER, LIVING, spaced, SCREEN), SCREEN, {}, {}, str(ROUTER.node_id),
                                              {"observed_ssid": ssid})
        self.assertEqual(read("Home_2G")["access_point_excluded"], [str(spaced.node_id)], "a space at the end makes another network")
        self.assertEqual(read("Home_2G ")["access_point_candidates"], [str(spaced.node_id)])

    def test_without_a_network_name_every_radio_of_the_router_is_a_candidate(self):
        result = self.payload(SCREEN)
        self.assertEqual(len(result["access_point_candidates"]), 4)
        self.assertNotIn(str(REMOTE.node_id), result["access_point_candidates"])

    def test_clients_of_one_router_and_network_share_one_computation(self):
        coordinator = runtime(ROUTER, LIVING, CELLAR, UPSTAIRS, SCREEN, OTHER, REMOTE)
        first = Runtime._candidate_payload(coordinator, SCREEN, {}, {}, str(ROUTER.node_id), {"observed_ssid": "Home_2G"})
        self.assertEqual(list(coordinator._candidate_memo), [(str(ROUTER.node_id), "Home_2G")])
        first["access_point_candidates"].clear()
        again = Runtime._candidate_payload(coordinator, SCREEN, {}, {}, str(ROUTER.node_id), {"observed_ssid": "Home_2G"})
        self.assertEqual(len(again["access_point_candidates"]), 3, "each client gets its own copy")

    def test_a_client_whose_router_is_doubted_is_not_asked_about(self):
        coordinator = runtime()
        coordinator._kept_wifi = frozenset({SCREEN.node_id})
        self.assertEqual(Runtime._candidate_payload(coordinator, SCREEN, {}, {}, str(ROUTER.node_id), {}), {},
                         "its integration names the wrong access point: nobody has to say where it is")

    def test_a_client_the_router_sees_on_a_cable_gets_no_access_point(self):
        undeclared = Node(SCREEN.node_id, "Screen", router_tracker="device_tracker.screen", tracker_router_id=ROUTER.node_id)
        coordinator = runtime(ROUTER, LIVING, CELLAR, UPSTAIRS, undeclared, OTHER, REMOTE)
        wired = Runtime._candidate_payload(coordinator, undeclared, {}, {}, str(ROUTER.node_id), {"reported_medium": "wired"})
        self.assertEqual(wired, {}, "it is to place under a switch or the router")
        self.assertEqual(coordinator._wired_without_candidate, 1, "the decision is counted for the trace")
        declared = Node(SCREEN.node_id, "Screen", link="wifi")
        wireless = Runtime._candidate_payload(runtime(ROUTER, LIVING, CELLAR, UPSTAIRS, declared, OTHER, REMOTE), declared, {}, {},
                                              str(ROUTER.node_id), {"reported_medium": "wired"})
        self.assertIn(str(LIVING.node_id), wireless["access_point_candidates"],
                      "a client declared on Wi-Fi keeps its question: a router sees the clients of an outside access point as wired")

    def test_placed_or_unknown_clients_get_no_candidates(self):
        self.assertEqual(self.payload(SCREEN, router=None), {})
        self.assertEqual(self.payload(SCREEN, observed={SCREEN.node_id: str(LIVING.node_id)}), {})
        self.assertEqual(self.payload(Node(SCREEN.node_id, "Screen", link="wired")), {})
        self.assertEqual(self.payload(Node(SCREEN.node_id, "Screen", parent_id=LIVING.node_id, link="wifi")), {})


class PlacementTraceTests(TestCase):
    def test_the_placement_decisions_are_traced_as_counts_when_they_change(self):
        coordinator = runtime(ROUTER, LIVING)
        coordinator.placement_summary = None
        coordinator._wired_without_candidate = 2
        kept = readings()
        kept.kept_on_router = 3
        with self.assertLogs("custom_components.ha_network_center.runtime.source_reading", "DEBUG") as logs:
            Runtime._trace_placement(coordinator, kept)
        self.assertEqual(len(logs.output), 1)
        self.assertIn("absent_clients_kept_on_router_network=3, wired_clients_without_access_point_candidate=2", logs.output[0])
        for private in ("Screen", "device_tracker", str(ROUTER.node_id)):
            self.assertNotIn(private, logs.output[0], "the trace carries counts only")
        with self.assertNoLogs("custom_components.ha_network_center.runtime.source_reading", "DEBUG"):
            Runtime._trace_placement(coordinator, kept)

