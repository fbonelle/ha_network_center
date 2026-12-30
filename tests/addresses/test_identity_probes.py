"""The identification probes: the questions they send, the answers they keep, whom they ask and how often."""
import asyncio
import unittest
from ipaddress import IPv4Network
from types import SimpleNamespace as Obj
from unittest import TestCase
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import UUID

from pysnmp.proto import api

from custom_components.ha_network_center.addresses import monitor as addresses, probe_runner
from custom_components.ha_network_center.addresses.address_readings import identity_precision
from custom_components.ha_network_center.addresses.monitor import AddressMonitor
from datetime import datetime

from homeassistant.util import dt as dt_util

from custom_components.ha_network_center.addresses.probe_runner import announced_names, probe_key
from custom_components.ha_network_center.const import (
    NETWORK_CONTROLS, PROBE_INTERVAL_HOURS, PROBE_MDNS, PROBE_NETBIOS, PROBE_SNMP, PROBE_START_HOUR,
)
from custom_components.ha_network_center.addresses.identity_probes import proposed_name


def published(mock, field):
    """The last value the runtime was asked to publish for one snapshot field (``publish_fields``)."""
    return [call.kwargs[field] for call in mock.call_args_list if field in call.kwargs][-1]

ADDRESS = "192.168.1.41"
MAC = "02:00:00:00:00:01"
V2C = api.PROTOCOL_MODULES[api.SNMP_VERSION_2C]


class RankTests(TestCase):
    def test_the_name_proposed_comes_from_mdns_then_netbios_then_snmp(self):
        self.assertEqual(proposed_name({"snmp": {"name": "a"}, "netbios": {"name": "B"}}), ("B", "netbios"))
        self.assertEqual(proposed_name({"mdns": {"at": 1}, "snmp": {"name": "a"}}), ("a", "snmp"))
        self.assertIsNone(proposed_name({"mdns": {"at": 1}}))

    def test_snmp_identity_ranks_above_the_mac_prefix_only(self):
        self.assertLess(identity_precision("registry"), identity_precision("router"))
        self.assertLess(identity_precision("router"), identity_precision("snmp"))
        self.assertLess(identity_precision("snmp"), identity_precision("oui"))

    def test_the_three_probes_are_off_unless_turned_on(self):
        self.assertEqual([NETWORK_CONTROLS[key] for key in (PROBE_MDNS, PROBE_NETBIOS, PROBE_SNMP)], [False] * 3)


def row(key, node=None, macs=(MAC,), ips=(ADDRESS,), policy="review", identity=(), reports=()):
    return {"key": key, "node": node, "macs": list(macs), "ips": list(ips), "ip_rank": {}, "policy": policy,
            "identity": list(identity), "reports": list(reports)}


class MonitorTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.anonymous, self.named, self.ignored = (str(UUID(int=n)) for n in range(1, 4))
        self.entry = Obj(entry_id="test", options={PROBE_MDNS: True, PROBE_NETBIOS: True, PROBE_SNMP: True}, data={"nodes": [
            {"node_id": self.anonymous, "name": MAC, "ip": ADDRESS},
            {"node_id": self.named, "name": "Printer", "ip": "192.168.1.43", "mac_addresses": ["02:00:00:00:00:03"]},
            {"node_id": self.ignored, "name": "02:00:00:00:00:04", "ip": "192.168.1.44", "inventory_hidden": True}]})
        self.runtime = MagicMock()
        self.entry.runtime_data = self.runtime
        self.enterContext(patch.object(addresses, "address_store", return_value=AsyncMock()))
        self.monitor = AddressMonitor(MagicMock(), self.entry)
        self.monitor.networks = (IPv4Network("192.168.1.0/24"),)
        self.rows = [row("a", self.anonymous), row("n", self.named, macs=["02:00:00:00:00:03"], ips=["192.168.1.43"]),
                     row("i", self.ignored, macs=["02:00:00:00:00:04"], ips=["192.168.1.44"], policy="ignore"),
                     row("new", macs=["02:00:00:00:00:05"], ips=["192.168.1.45"]),
                     row("public", macs=["02:00:00:00:00:06"], ips=["203.0.113.6"]),
                     row("off-link", macs=["02:00:00:00:00:07"], ips=["192.168.9.7"]),
                     row("dhcp-named", macs=["02:00:00:00:00:08"], ips=["192.168.1.48"],
                         identity=[{"field": "hostname", "value": "tablet", "source": "dhcp"},
                                   {"field": "model", "value": "T1", "source": "router"}])]
        self.mdns = self.enterContext(patch.object(probe_runner, "mdns_name", AsyncMock(return_value=("nas-salon", True))))
        self.netbios = self.enterContext(patch.object(probe_runner, "netbios_name", AsyncMock(return_value=(None, True))))
        self.monitor.probes.snmp = MagicMock(ready=AsyncMock(), engine=None, identity=AsyncMock(
            return_value=({"manufacturer": "Exemplar", "model": "EP-1"}, True)))

    async def probe(self, now, rows=None):
        await self.monitor.probes.run(self.rows if rows is None else rows, self.monitor.networks, now)

    def published(self):
        return published(self.runtime.publish_fields, "identity_probes")

    def asked(self, mock):
        return sorted(call.args[0] for call in mock.await_args_list)

    async def test_every_known_device_at_a_private_observed_address_is_asked_once_per_cycle(self):
        await self.probe(1000.0)
        everyone = [ADDRESS, "192.168.1.43", "192.168.1.45", "192.168.1.48"]
        self.assertEqual(self.asked(self.mdns), everyone,
                         "named or not, configured or not: only an ignored device and a routed or public address are left alone")
        self.assertEqual(self.asked(self.monitor.probes.snmp.identity), everyone)
        counts = {"state": "ok", "asked": 4, "answered": 4, "at": 1000.0}
        self.assertEqual(self.published(), {"mdns": counts, "netbios": counts, "snmp": counts})
        self.assertEqual(self.monitor.probes.results[probe_key([MAC])]["mdns"],
                         {"at": 1000.0, "ip": ADDRESS, "name": "nas-salon", "named_at": 1000.0})
        self.mdns.reset_mock()
        await self.probe(1000.0 + 86400 - 1)
        self.mdns.assert_not_awaited()
        self.assertEqual(self.published()["mdns"], counts, "the last questions are counted, with their time")
        await self.probe(1000.0 + 86400)
        self.assertEqual(self.mdns.await_count, 4, "a day later, the default cycle, the devices are asked again")

    async def test_the_cycle_follows_its_interval_and_its_hour(self):
        self.entry.options = {**self.entry.options, PROBE_INTERVAL_HOURS: 6}
        await self.probe(1000.0)
        self.mdns.reset_mock()
        await self.probe(1000.0 + 6 * 3600)
        self.assertEqual(self.mdns.await_count, 4, "every six hours")
        # With an hour, the cycle opens at that hour: asked at 02:59, asked again at 03:00.
        self.entry.options = {**self.entry.options, PROBE_INTERVAL_HOURS: 24, PROBE_START_HOUR: 3}
        early = datetime(2026, 12, 20, 2, 59, tzinfo=dt_util.get_default_time_zone()).timestamp()
        self.monitor.probes.results.clear()
        await self.probe(early)
        self.mdns.reset_mock()
        await self.probe(early + 30)
        self.assertEqual(self.mdns.await_count, 0)
        await self.probe(early + 60)
        self.assertEqual(self.mdns.await_count, 4, "the cycle opened at 03:00")

    async def test_an_interrogation_asked_by_hand_asks_every_device_once_more(self):
        await self.probe(1000.0)
        self.mdns.reset_mock()
        self.monitor.probes.force(1500.0)
        await self.probe(1600.0)
        self.assertEqual(self.mdns.await_count, 4, "even the devices already asked in this cycle")
        self.assertTrue(self.monitor.probes.waiting)
        self.mdns.reset_mock()
        await self.probe(1700.0)
        self.mdns.assert_not_awaited()
        self.assertFalse(self.monitor.probes.waiting, "once each is asked, nothing is left: the monitor ends the request")

    async def test_a_name_kept_when_silent_and_a_new_name_noted_until_announced_again(self):
        await self.probe(1000.0)
        key = probe_key([MAC])
        self.mdns.return_value = (None, False)
        await self.probe(1000.0 + 86400)
        self.assertEqual(self.monitor.probes.results[key]["mdns"]["name"], "nas-salon", "a device that does not answer says nothing")
        self.mdns.return_value = ("android-7f3a", True)
        await self.probe(1000.0 + 2 * 86400)
        result = self.monitor.probes.results[key]["mdns"]
        self.assertEqual((result["name"], result["previous"], result["changed_at"]), ("android-7f3a", "nas-salon", 1000.0 + 2 * 86400))
        self.assertIn((key, "mdns", "nas-salon", "android-7f3a"), self.monitor.probes.changes)
        self.assertEqual(announced_names(self.monitor.probes.results[key])[0],
                         {"source": "mdns", "name": "android-7f3a", "at": 1000.0 + 2 * 86400,
                          "previous": "nas-salon", "changed_at": 1000.0 + 2 * 86400})
        # The address monitor tells the changes in the Journal once the records are written.
        self.monitor.probes.changes.clear()
        await self.probe(1000.0 + 3 * 86400)
        self.assertNotIn("previous", self.monitor.probes.results[key]["mdns"], "the same name again ends the warning")
        self.assertEqual(self.monitor.probes.changes, [], "a name announced again as before is no change")

    async def test_the_counts_and_a_pending_request_survive_a_restart(self):
        await self.probe(1000.0)
        self.monitor.probes.force(1500.0)
        stored = self.monitor.payload()
        other = AddressMonitor(MagicMock(), self.entry)
        other.probes.restore(stored["probes"], stored["probe_status"])
        self.assertEqual((other.probes.counts["mdns"], other.probes.forced_at), ({"asked": 4, "answered": 4, "at": 1000.0}, 1500.0))
        other.probes.restore(None, {"counts": {"mdns": {"asked": "x"}}, "forced_at": "soon"})
        self.assertNotIn("mdns", other.probes.counts, "counts that cannot be read are set aside")

    async def test_a_device_known_by_its_address_alone_is_not_asked(self):
        # Another device could take that address from the DHCP server and inherit the answers.
        await self.probe(1000.0, [row("ip-only", macs=[], ips=["192.168.1.70"])])
        self.mdns.assert_not_awaited()
        self.assertEqual(self.monitor.probes.results, {})

    async def test_one_device_described_by_two_rows_is_asked_once(self):
        await self.probe(1000.0, [row("new", macs=["02:00:00:00:00:05"], ips=["192.168.1.45"]),
                                  row("again", macs=["02:00:00:00:00:05"], ips=["192.168.1.45"])])
        self.assertEqual(self.asked(self.mdns), ["192.168.1.45"])

    async def test_restored_results_that_cannot_be_read_are_set_aside_without_failing_the_reading(self):
        self.monitor.probes.restore({
            "ip:192.168.1.45": {"ip": "192.168.1.45", "seen": 900.0, "mdns": {"at": 900.0, "ip": "192.168.1.45", "name": "old"}},
            "mac:02:00:00:00:00:09": {"ip": "192.168.1.49", "seen": "yesterday", "snmp": {"at": 900.0, "ip": "192.168.1.49"}},
            "mac:02:00:00:00:00:0a": {"ip": "192.168.1.50", "seen": 900.0, "snmp": {"at": "now", "ip": "192.168.1.50"},
                                      "mdns": {"at": 900.0, "ip": "192.168.1.50", "name": "kept"}},
            "mac:02:00:00:00:00:0b": "damaged"})
        self.assertEqual(self.monitor.probes.results, {"mac:02:00:00:00:00:0a": {
            "ip": "192.168.1.50", "seen": 900.0, "mdns": {"at": 900.0, "ip": "192.168.1.50", "name": "kept"}}})
        await self.probe(1000.0)
        self.assertEqual(self.published()["mdns"]["state"], "ok")

    async def test_a_device_that_changes_address_is_still_asked_once_per_cycle(self):
        await self.probe(1000.0)
        self.mdns.reset_mock()
        self.rows[3]["ips"] = ["192.168.1.55"]
        await self.probe(1001.0)
        self.mdns.assert_not_awaited()
        await self.probe(1000.0 + 86400)
        self.assertIn("192.168.1.55", self.asked(self.mdns), "a day later it is asked at its new address")

    async def test_a_configured_record_is_asked_only_at_the_address_a_network_reading_gives_now(self):
        # A typed address no network reading gives, and an address the device only states about itself.
        typed = row("a", self.anonymous, ips=[])
        stated = {**row("a", self.anonymous, ips=["192.168.1.60"]), "ip_rank": {"192.168.1.60": 1}}
        for rows in ([typed], [stated]):
            await self.probe(1000.0, rows)
            self.mdns.assert_not_awaited()
        # The device moved: the record still carries the former address, the reading asks the new one.
        await self.probe(1000.0, [row("a", self.anonymous, ips=["192.168.1.61"])])
        self.assertEqual(self.asked(self.mdns), ["192.168.1.61"])
        # An address another record also claims from as direct a reading is asked for neither.
        self.mdns.reset_mock()
        self.monitor.probes.results.clear()
        await self.probe(2000.0, [row("a", self.anonymous, ips=["192.168.1.62"]),
                                  row("n", self.named, macs=["02:00:00:00:00:03"], ips=["192.168.1.62"])])
        self.mdns.assert_not_awaited()

    async def test_turned_off_a_probe_sends_nothing_and_keeps_nothing(self):
        await self.probe(1000.0)
        self.entry.options = {PROBE_SNMP: True}
        self.mdns.reset_mock()
        await self.probe(1001.0)
        self.mdns.assert_not_awaited()
        self.assertFalse(any("mdns" in entry or "netbios" in entry for entry in self.monitor.probes.results.values()))
        self.assertEqual(self.published()["mdns"], {"state": "off"})
        self.entry.options = {}
        await self.probe(1002.0)
        self.assertEqual(self.monitor.probes.results, {})
        self.assertEqual(self.published(), {probe: {"state": "off"} for probe in ("mdns", "netbios", "snmp")})

    async def test_without_the_hosts_networks_nothing_is_sent(self):
        self.monitor.networks = ()
        await self.probe(1000.0)
        self.mdns.assert_not_awaited()
        self.assertEqual(self.published()["snmp"], {"state": "unavailable", "reason": "networks"})

    async def test_an_snmp_library_that_cannot_load_leaves_the_name_probes_running(self):
        self.monitor.probes.snmp.ready.side_effect = ImportError
        await self.probe(1000.0)
        self.assertEqual(self.published()["snmp"], {"state": "unavailable", "reason": "library"})
        self.assertEqual(self.published()["mdns"]["state"], "ok")

    async def test_a_device_removed_while_it_is_asked_keeps_nothing_and_fails_nothing(self):
        """A question takes seconds, and a device can be removed meanwhile: its answer is dropped, those of the others are kept."""
        removed = ["02:00:00:00:00:05"]

        async def answer(ip):
            if ip == "192.168.1.45":
                self.assertTrue(self.monitor.probes.forget(removed))
            return "nas-salon", True

        self.mdns.side_effect = answer
        await self.probe(1000.0)
        results = self.monitor.probes.results
        self.assertNotIn(probe_key(removed), results)
        self.assertEqual(results[probe_key([MAC])]["mdns"]["name"], "nas-salon")
        self.assertEqual(self.published()["mdns"], {"state": "ok", "asked": 4, "answered": 4, "at": 1000.0})
        # Found again by a later reading, it is asked like a device never asked.
        self.mdns.side_effect = None
        self.mdns.reset_mock()
        await self.probe(1060.0)
        self.assertEqual(self.asked(self.mdns), ["192.168.1.45"])
        self.assertEqual(results[probe_key(removed)]["mdns"]["name"], "nas-salon")

    async def test_a_device_not_seen_for_thirty_days_is_forgotten(self):
        await self.probe(1000.0)
        await self.probe(1000.0 + 31 * 86400, self.rows[:1])
        self.assertNotIn(probe_key(["02:00:00:00:00:05"]), self.monitor.probes.results)

    async def test_the_counts_are_logged_without_a_name_or_an_address(self):
        with self.assertLogs("custom_components.ha_network_center.addresses.probe_runner", "INFO") as logs:
            await self.probe(1000.0)
        text = "".join(logs.output)
        self.assertIn("probe=mdns, devices=4, answered=4", text)
        self.assertFalse(any(private in text for private in ("192.168", "nas-salon", MAC, "Exemplar")))


class UnloadTests(unittest.IsolatedAsyncioTestCase):
    async def test_an_unload_cancels_the_questions_in_flight_and_releases_snmp(self):
        entry = Obj(entry_id="test", options={PROBE_MDNS: True}, data={"nodes": []}, runtime_data=MagicMock())
        with patch.object(addresses, "address_store", return_value=AsyncMock()):
            monitor = AddressMonitor(MagicMock(), entry)
        monitor.networks = (IPv4Network("192.168.1.0/24"),)
        started = asyncio.Event()

        async def silent(address):
            started.set()
            await asyncio.sleep(3600)

        with patch.object(probe_runner, "mdns_name", silent):
            reading = asyncio.create_task(monitor.probes.run([row("new")], monitor.networks, 1000.0))
            await started.wait()
            monitor.probes.snmp = MagicMock(engine=object())
            async with asyncio.timeout(1):
                await monitor.close()
                await reading
        self.assertNotIn("mdns", monitor.probes.results.get(probe_key([MAC]), {}), "an interrupted question keeps nothing")
        monitor.probes.snmp.close.assert_called_once()

    async def test_an_unload_while_the_snmp_engine_is_built_asks_nothing_and_releases_it(self):
        entry = Obj(entry_id="test", options={PROBE_MDNS: True, PROBE_SNMP: True}, data={"nodes": []}, runtime_data=MagicMock())
        with patch.object(addresses, "address_store", return_value=AsyncMock()):
            monitor = AddressMonitor(MagicMock(), entry)
        monitor.networks = (IPv4Network("192.168.1.0/24"),)
        building, built = asyncio.Event(), asyncio.Event()

        async def ready(_executor):
            building.set()
            await built.wait()

        monitor.probes.snmp = MagicMock(ready=ready, engine=None, identity=AsyncMock())
        mdns = AsyncMock(return_value=("nas", True))
        with patch.object(probe_runner, "mdns_name", mdns):
            reading = asyncio.create_task(monitor.probes.run([row("new")], monitor.networks, 1000.0))
            await building.wait()
            monitor.probes.close()
            built.set()
            await reading
        mdns.assert_not_awaited()
        monitor.probes.snmp.identity.assert_not_awaited()
        self.assertEqual(monitor.probes.snmp.close.call_count, 2, "released at unload, and again once built")

    async def test_snmp_turned_off_releases_its_engine(self):
        entry = Obj(entry_id="test", options={}, data={"nodes": []}, runtime_data=MagicMock())
        with patch.object(addresses, "address_store", return_value=AsyncMock()):
            monitor = AddressMonitor(MagicMock(), entry)
        monitor.probes.snmp = MagicMock(engine=object())
        await monitor.probes.run([], (), 1000.0)
        monitor.probes.snmp.close.assert_called_once()


class ResultTests(TestCase):
    def setUp(self):
        self.key = str(UUID(int=1))
        self.entry = Obj(entry_id="test", options={}, data={"nodes": [{"node_id": self.key, "name": MAC, "ip": ADDRESS}]},
                         runtime_data=MagicMock())
        with patch.object(addresses, "address_store", return_value=AsyncMock()):
            self.monitor = AddressMonitor(MagicMock(), self.entry)
        self.monitor.probes.results = {probe_key([MAC]): {
            "ip": ADDRESS, "netbios": {"at": 1, "ip": ADDRESS, "name": "NAS-SALON"},
            "snmp": {"at": 1, "ip": ADDRESS, "manufacturer": "Exemplar", "model": "EP-1", "name": "nas"}}}
        self.record = self.entry.data["nodes"][0]
        self.enterContext(patch.object(addresses, "reported_identity", return_value={}))

    def identity(self, state, rows=None, maker=None, now=1_800_000_000.0):
        return self.monitor._identity(state, rows or row("a", self.key), self.record, maker, now)

    def test_snmp_fills_the_identity_and_replaces_a_mac_prefix_vendor_with_a_journal_line(self):
        state = {"manufacturer": {"value": "Chip Maker", "source": "oui"}}
        self.assertIsNone(self.identity(state, maker="Chip Maker"), "told once it has held")
        self.assertEqual((state["manufacturer"], state["model"]), ({"value": "Exemplar", "source": "snmp"},
                                                                  {"value": "EP-1", "source": "snmp"}))
        line = self.identity(state, maker="Chip Maker", now=1_800_000_000.0 + 601)
        self.assertEqual((line["kind"], line["sources"], line["before"], line["after"]),
                         ("identity_updated", ["snmp"], "Chip Maker", "Exemplar EP-1"))
        self.assertEqual(state["probe_name"], {"value": "NAS-SALON", "source": "netbios"})

    def test_a_more_precise_source_keeps_its_identity_and_a_reported_name_wins(self):
        state = {"model": {"value": "Router Model", "source": "router"}}
        self.identity(state, rows=row("a", self.key, identity=[{"field": "hostname", "value": "nas", "source": "dhcp"}]))
        self.assertEqual(state["model"], {"value": "Router Model", "source": "router"})
        self.assertNotIn("probe_name", state, "a host name a source reports always wins")
        self.record["name"] = "NAS"
        state = {}
        self.identity(state)
        self.assertNotIn("probe_name", state, "a record the administrator named is not offered a name")

    def test_the_node_row_names_the_probe_of_its_proposal(self):
        from custom_components.ha_network_center.runtime.coordinator import Runtime
        from custom_components.ha_network_center.model.models import Node

        def payload(seen):
            target = Obj(address_monitor=Obj(nodes={self.key: seen}, networks=()), identity_profiles={}, assigned={}, _unseen_router=lambda node, router: None)
            return Runtime._address_payload(target, Node(node_id=UUID(self.key), name=MAC), False)

        self.assertEqual(payload({"probe_name": {"value": "nas", "source": "mdns"}, "reverse_name": "laptop"}),
                         {"suggested_name": "nas", "suggested_name_source": "mdns"})
        self.assertEqual(payload({"probe_name": {"value": "nas", "source": "mdns"}, "hostname": "from-dhcp"}),
                         {"suggested_name": "from-dhcp"})

    def test_inventory_rows_show_the_proposal_and_what_snmp_read_only_where_no_source_says(self):
        rows = [row("new", identity=[{"field": "model", "value": "Router Model", "source": "router"}]),
                row("named", macs=["02:00:00:00:00:09"])]
        self.monitor.annotate(rows)
        self.assertEqual(rows[0]["probe_name"], {"value": "NAS-SALON", "source": "netbios"})
        self.assertEqual([fact for fact in rows[0]["identity"] if fact["source"] == "snmp"],
                         [{"field": "manufacturer", "value": "Exemplar", "source": "snmp"}])
        self.assertNotIn("probe_name", rows[1])


if __name__ == "__main__":
    unittest.main()

