"""An access point whose router sees it on Wi-Fi in place of its cable: what a whole refresh reads, publishes and tells."""

from __future__ import annotations

import unittest
from datetime import UTC, datetime
from types import SimpleNamespace as Obj
from unittest.mock import MagicMock, patch
from uuid import UUID

from homeassistant.core import CoreState, State

from custom_components.ha_network_center.history.journal_day import EVENT_FAMILIES, FACTS
from custom_components.ha_network_center.model.topology import parse_nodes
from custom_components.ha_network_center.runtime import coordinator
from custom_components.ha_network_center.runtime.coordinator import Runtime
from custom_components.ha_network_center.sources.provider_settings import SourceStates
from custom_components.ha_network_center.storage.journal import KINDS

ROUTER, HALL, ATTIC, PHONE = (UUID(int=index) for index in range(1, 5))
START = 1_800_000_000.0
PACKAGE = "custom_components.ha_network_center"
HELD = 600


def records(**hall):
    point = {"node_id": str(HALL), "name": "Hall", "node_type": "access_point", "parent_id": str(ROUTER), "link": "wired",
             "router_tracker": "device_tracker.hall", "tracker_router_id": str(ROUTER), **hall}
    return [
        {"node_id": str(ROUTER), "name": "Router", "node_type": "router", "is_root": True},
        {key: value for key, value in point.items() if value is not None},
        {"node_id": str(ATTIC), "name": "Attic", "node_type": "access_point", "parent_id": str(ROUTER), "link": "wifi", "router_tracker": "device_tracker.attic", "tracker_router_id": str(ROUTER)},
        {"node_id": str(PHONE), "name": "Laptop", "parent_id": str(HALL), "link": "wired", "router_tracker": "device_tracker.laptop", "tracker_router_id": str(ROUTER)},
    ]


class UplinkRefreshTests(unittest.TestCase):
    def setUp(self):
        self.now, self.states, self.told = START, {}, []
        self.hass = MagicMock()
        self.hass.state = CoreState.running
        self.hass.config.components = set()
        self.hass.states.get = self.states.get
        self.registry = MagicMock()
        self.registry.entities = {}
        self.registry.async_get = lambda entity_id: Obj(platform="tplink_router", disabled_by=None, device_id=None, config_entry_id="box", unique_id=entity_id,
                                                        entity_id=entity_id, domain="device_tracker", capabilities=None)
        for module in ("runtime.coordinator", "runtime.setting_preview", "sources.provider_settings"):
            self.enterContext(patch(f"{PACKAGE}.{module}.er")).async_get.return_value = self.registry
        for module in ("runtime.source_reading", "runtime.coordinator"):
            self.enterContext(patch(f"{PACKAGE}.{module}.dr"))
        for module in ("runtime.coordinator", "runtime.maintenance_state", "runtime.wifi_refresh", "alerts.alert_delivery"):
            self.enterContext(patch(f"{PACKAGE}.{module}.record_change",
                                    side_effect=lambda _hass, _entry, kind, **facts: kind.startswith("uplink") and self.told.append((kind, facts))))
        for module in ("async_track_state_change_event", "async_track_time_interval", "async_track_point_in_utc_time"):
            self.enterContext(patch.object(coordinator, module))
        clock = self.enterContext(patch.object(coordinator.dt_util, "utcnow"))
        clock.side_effect = lambda: datetime.fromtimestamp(self.now, UTC)
        self.target = self.runtime(records())

    def runtime(self, nodes):
        with patch(f"{PACKAGE}.storage.incident_journal.Store"):
            target = Runtime(self.hass, parse_nodes(nodes), "synthetic-entry", None)
        target.source_states = SourceStates(self.hass, set())
        target.node_entities = MagicMock()
        return target

    def read(self, seconds, how="wired", name="hall", state="home", **attributes):
        """One refresh later: the router says how it sees an access point."""
        self.now += seconds
        moment = datetime.fromtimestamp(self.now, UTC)
        entity = f"device_tracker.{name}"
        self.states[entity] = State(entity, state, {"source_type": "router", "is_main_router": False, "connection_type": how, **attributes},
                                    last_changed=moment, last_reported=moment, last_updated=moment)
        self.target.refresh()
        self.assertIsNone(self.target.refresh_failure)
        return self.row()

    def row(self, node=HALL):
        return next(row for row in self.target.snapshot["nodes"] if row["node_id"] == str(node))

    def test_a_lost_cable_is_dated_told_once_and_given_with_the_row(self):
        self.assertNotIn("uplink_lost_at", self.read(5))
        lost = self.now + 5
        for _ in range(HELD // 60):
            self.assertNotIn("uplink_lost_at", self.read(5 if self.now < lost else 60, "wireless"))
        row = self.read(60, "wireless")
        self.assertEqual(row["uplink_lost_at"], lost)
        (kind, facts), = self.told
        self.assertEqual((kind, facts["name"], facts["sources"], facts["before"], facts["after"], facts["occurred_at"], facts["facts"]),
                         ("uplink_lost", "Hall", ["device_tracker.hall"], "wired", "wifi", lost, None))
        self.target.maintenance_store.async_delay_save.assert_called()
        self.read(60, "wireless")
        found = self.now + 60
        self.read(60, "wired")
        self.assertIn("uplink_lost_at", self.row(), "a cable found again counts once it holds, too")
        self.assertNotIn("uplink_lost_at", self.read(HELD, "wired"))
        kind, facts = self.told[1]
        self.assertEqual((kind, facts["before"], facts["after"], facts["occurred_at"], facts["facts"]), ("uplink_restored", "wifi", "wired", found, {"since": lost}))
        self.assertEqual(len(self.told), 2)

    def test_the_same_thing_is_not_said_twice(self):
        """The contradiction between a declared cable and its router is a declaration to review: the loss of a cable seen before is told by itself."""
        self.assertIn("medium_difference", self.read(5, "wireless")["wifi_issues"], "never seen on its cable: the declaration is to review")
        self.read(5)
        self.assertNotIn("medium_difference", self.read(5, "wireless")["wifi_issues"])
        self.assertNotIn("medium_difference", self.read(HELD, "wireless")["wifi_issues"])

    def test_a_router_that_says_nothing_changes_nothing(self):
        self.read(5)
        self.read(5, "wireless")
        self.read(60, "wireless", state="not_home")
        self.read(60, None)
        self.read(3600, "wireless", state="unavailable")
        self.assertEqual((self.told, self.target.uplinks.lost()), ([], {}))
        self.assertIn("uplink_lost_at", self.read(5, "wireless"))

    def test_only_radio_equipment_declared_on_a_cable_is_followed(self):
        for name in ("attic", "laptop"):
            self.read(5, "wired", name)
        self.read(5, "wireless", "attic")
        self.read(HELD, "wireless", "laptop")
        self.read(HELD, "wireless", "laptop")
        self.assertEqual(({str(key) for key in self.target.uplinks.known}, self.told), (set(), []))
        # A place in the mesh that says a cable, without a declared link, is a declaration too.
        self.target = self.runtime(records(link=None, backhaul="wired"))
        self.read(5)
        self.assertEqual(set(self.target.uplinks.known), {HALL})
        for change in ({"backhaul": "wireless", "link": None}, {"link": "wifi"}, {"importance": "ignored"}):
            self.target = self.runtime(records(**change))
            self.read(5)
            self.assertEqual(self.target.uplinks.known, {}, change)

    def test_the_tracker_its_device_brings_says_it_when_the_record_declares_none(self):
        self.target = self.runtime(records(router_tracker=None, tracker_router_id=None, inventory_tracker="device_tracker.hall"))
        self.read(5)
        self.read(5, "wireless")
        self.assertIn("uplink_lost_at", self.read(HELD, "wireless"))

    def test_another_router_says_nothing_of_a_record_that_names_its_own(self):
        """A box further up sees the access point through a cable, whatever it is on."""
        self.target = self.runtime(records(inventory_tracker="device_tracker.box"))
        self.read(5)
        self.read(5, "wireless")
        self.assertIn("uplink_lost_at", self.read(HELD, "wireless"))
        for seconds in (60, HELD, HELD):
            self.read(seconds, "wired", "box")
        self.assertIn("uplink_lost_at", self.row())

    def test_a_declaration_changed_ends_it_without_a_word(self):
        self.read(5)
        self.read(5, "wireless")
        self.read(HELD, "wireless")
        self.target.update_topology(parse_nodes(records(link="wifi")), None)
        self.assertNotIn("uplink_lost_at", self.read(5, "wireless"))
        self.assertEqual(([kind for kind, _ in self.told], self.target.uplinks.known), (["uplink_lost"], {}))

    def test_a_pause_follows_nothing_and_what_had_begun_starts_again(self):
        self.read(5)
        self.read(5, "wireless")
        self.target.apply_supervision_options({"supervision_enabled": False, "supervision_changed_at": self.now})
        self.now += 86400
        self.target.apply_supervision_options({"supervision_changed_at": self.now})
        self.assertNotIn("uplink_lost_at", self.read(5, "wireless"))
        self.assertIn("uplink_lost_at", self.read(HELD, "wireless"))

    def test_it_is_kept_over_a_restart_and_leaves_with_its_equipment(self):
        self.read(5)
        self.read(5, "wireless")
        lost = self.read(HELD, "wireless")["uplink_lost_at"]
        kept = self.target.maintenance_payload()["uplinks"]
        self.assertEqual(kept, {str(HALL): lost})
        fresh = self.runtime(records())
        self.assertEqual(fresh.uplinks.restore(kept, {str(key): key for key in fresh.topology.nodes}), 0)
        self.target = fresh
        self.assertEqual((self.read(5, "wireless")["uplink_lost_at"], len(self.told)), (lost, 1))
        self.target.topology = parse_nodes([record for record in records() if record["node_id"] in (str(ROUTER), str(ATTIC))])
        self.target.forget_removed()
        self.assertEqual(self.target.uplinks.known, {})

    def test_the_journal_knows_both(self):
        for kind in ("uplink_lost", "uplink_restored"):
            self.assertIn(kind, KINDS)
            self.assertEqual(EVENT_FAMILIES[kind], "wifi")
        self.assertEqual(FACTS["uplink_restored"], ("since",))
