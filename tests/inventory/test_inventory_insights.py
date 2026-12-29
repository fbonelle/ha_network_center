"""Daily inventory observations, incomplete coverage and security review regressions."""
from datetime import datetime
from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, MagicMock, patch

from custom_components.ha_network_center.inventory.inventory_insights import (
    RETENTION,
    attachment,
    attachment_finding,
    capture,
    compare,
    identity_facts,
    restore_days,
    retain,
    unique_address,
)
from custom_components.ha_network_center.runtime.inventory_monitor import InventoryMonitor, carry_over


def row(key, **overrides):
    return {"key": key, "name": key, "node": key, "policy": "supervise", "sources": ["topology"],
            "macs": [], "ips": [], "reports": [], **overrides}


class InsightTests(IsolatedAsyncioTestCase):
    def setUp(self):
        self.records = [dict(node_id="router", name="Archer", node_type="router", lan_subnets="192.0.2.0/24",
                             ip="192.0.2.1", broadcast_ssids="Example", radio_bssids="02:00:00:00:00:01@5")]
        self.nodes = [*self.records, dict(node_id="cam", name="Outdoor camera 4", link="wifi", network_router_id="router",
                                         own_status="online", observed_ssid="Example")]
        self.rows = [row("router"), row("cam", name="Outdoor camera 4", ips=["192.0.2.4"], macs=["mac4"],
                                      observations={"router_tracker": 120}, reports=[
                        row("confirmed", sources=["dhcp"], providers=["camera"], report_review={"status":"confirmed"}),
                        row("suggested", sources=["other"])])]
        self.at = "2026-03-29T21:40:00+00:00"

    def sample(self, mac="02:00:00:00:00:11", resolved=()):
        return capture(self.rows, {"nodes": self.nodes}, self.records, self.at, [(mac, "192.0.2.1")], resolved)

    def test_confirmed_camera_sources_and_unknown_radio_are_independent(self):
        sample = self.sample()
        cam = sample["devices"]["cam"]
        self.assertEqual(cam["sources"], ["camera", "dhcp", "topology"])
        self.assertEqual((cam["router"], cam["ap"]), ("router", None))
        self.assertEqual(sample["coverage"]["router"]["sources"], {"dhcp": None, "router_tracker": 120})
        nodes = {n["node_id"]: n for n in self.nodes}
        nodes["ap"] = {"node_id":"ap", "node_type":"access_point", "parent_id":"router"}
        self.assertEqual(attachment({"parent_id":"ap","link":"wifi"}, nodes), ("router","ap"))
        # Where the listeners prove its router wrong, the access point is not lost: it is the one they hear, else the last known one.
        wrong = {"network_router_id": "router", "named_wifi_parent_id": "router"}
        self.assertEqual(attachment({**wrong, "estimated_wifi_parent_id": "ap", "last_wifi_parent_id": "old"}, nodes), ("router", "ap"))
        self.assertEqual(attachment({**wrong, "last_wifi_parent_id": "ap"}, nodes), ("router", "ap"))
        self.assertEqual(attachment({"network_router_id": "router", "estimated_wifi_parent_id": "ap"}, nodes), ("router", None), "an estimate alone is none")
        self.nodes[1].update(observed_bssid="02:00:00:00:00:01")
        self.assertFalse(self.sample()["findings"])

    def test_a_lost_source_is_told_as_long_as_the_days_are_kept_and_no_longer(self):
        before, after = self.sample(), self.sample()
        seen = datetime.fromisoformat(self.at).timestamp()
        before["coverage"]["router"]["sources"] = {"dhcp": None, "router_tracker": 120, "arp": None, "demo_box": seen - 86400,
                                                   "old_box": seen - RETENTION * 86400 - 1, "ha_network_center": seen - 3600}
        carry_over(before, after, [])
        found = after["coverage"]["router"]
        self.assertEqual(found["missing"], ["demo_box"], "neither one lost for longer, nor the integration itself, which is no source")
        self.assertEqual(found["sources"], {"dhcp": None, "router_tracker": 120, "demo_box": seen - 86400})

    def test_since_yesterday_distinguishes_changes_from_missing_evidence(self):
        before = self.sample()
        self.rows[1].update(ips=["192.0.2.5"], observations={})
        self.nodes[1].update(observed_bssid="02:00:00:00:00:22", wifi_evidence={"bssid":{"entity":"sensor.radio"}},
                             absence={"notified":1}, own_status="offline", radio_ap="ap")
        self.rows.append(row("candidate", node=None, ips=["192.0.2.8"], sources=["arp"]))
        after = self.sample("02:00:00:00:00:12", [SimpleNamespace(cause="cam", incident_id="i")])
        changes = compare(before, after)
        self.assertEqual({c["kind"] for c in changes}, {"new_device","ip","unknown_radio","incident","absence","visibility","gateway_mac"})
        self.assertEqual(after["devices"]["candidate"]["router"], "router")
        self.assertEqual(compare(after, after), [])
        change = next(c for c in changes if c["kind"] == "gateway_mac")
        attachment_finding(after, change)
        self.assertEqual(len(after["findings"]), 2)
        self.rows[1]["ip_conflict"] = True
        self.assertNotIn("ip", [r["kind"] for r in compare(before, self.sample())])
        del self.rows[1:]
        left = compare(before, self.sample())[0]
        self.assertEqual((left["kind"], left["before"], left["gone"]), ("visibility", "", ["inventory"]))

    def test_a_loss_of_visibility_always_says_what_was_lost(self):
        """Its sources when some no longer see it, else what is no longer known of it: never a name alone."""
        before = self.sample()
        key, device = next(iter(before["devices"].items()))
        device.update(ap="ap", router="router", status="online", sources=["arp", "topology"])
        def lost(**changed):
            after = {**before, "devices": {**before["devices"], key: {**device, **changed}}}
            return [(change["before"], change.get("gone")) for change in compare(before, after) if change["kind"] == "visibility"]
        self.assertEqual(lost(), [])
        self.assertEqual(lost(sources=["arp"]), [], "a record is no source")
        self.assertEqual(lost(ap=None), [("", ["ap"])], "an access point nobody names any more")
        self.assertEqual(lost(ap=None, router=None, status="unknown"), [("", ["ap", "router", "status"])])
        self.assertEqual(lost(sources=["topology"], ap=None), [("arp", None)], "the sources that no longer see it say enough")

    def test_retention_and_damaged_days(self):
        valid = self.sample()
        days = retain({"2026-01-02":valid, "2026-03-28":valid}, "2026-03-29", valid)
        self.assertEqual(set(days), {"2026-03-28", "2026-03-29"})
        self.assertEqual(restore_days({**days, "broken": {}, "2026-03-27":{"at":42}}), days)

    def test_a_source_time_that_cannot_be_read_is_set_aside_alone(self):
        """Yesterday's day is compared at the next scan: a time that is none would end every scan."""
        damaged = self.sample()
        times = {"dhcp": None, "router_tracker": 120, "text": "yesterday", "list": [1], "mapping": {}, "flag": True,
                 "endless": float("inf"), "huge": 10**400}
        damaged["coverage"]["router"]["sources"] = times
        with self.assertLogs("custom_components.ha_network_center.inventory.inventory_insights", "WARNING") as logs:
            restored = restore_days({"2026-03-28": damaged})["2026-03-28"]
        self.assertEqual(restored["coverage"]["router"]["sources"], {"dhcp": None, "router_tracker": 120})
        self.assertEqual(restored["devices"], damaged["devices"], "the rest of the day is kept")
        self.assertEqual([record.getMessage() for record in logs.records], ["Discarded unreadable discovery source times: count=6"])
        carry_over(restored, self.sample(), [])

    async def test_report_and_review_leave_inventory_matches_untouched(self):
        self.nodes[1].update(observed_bssid="02:00:00:00:00:22")
        baseline = self.sample()
        self.rows.append(row("other", ips=["192.0.2.4"], macs=["different"], node=None))
        latest = self.sample()
        self.assertTrue(any(f["kind"]=="shared_ip" for f in latest["findings"].values()))
        entry = SimpleNamespace(entry_id="test", options={})
        with patch("custom_components.ha_network_center.runtime.inventory_monitor.history_store", return_value=AsyncMock()), \
                patch("custom_components.ha_network_center.runtime.inventory_monitor.dt_util.as_local", return_value=datetime.fromisoformat(self.at)):
            monitor = InventoryMonitor(MagicMock(), entry)
            self.assertIsNone((await monitor.report())["changes"])
            monitor.days={"2026-03-28":baseline, "2026-03-29":latest}
            report = await monitor.report()
            self.assertEqual((report["start"],report["end"]), ("2026-03-28","2026-03-29"))
            self.assertIn("new_device",[r["kind"] for r in report["changes"]])
            key = next(iter(latest["findings"]))
            await monitor.report(review={"id":key,"recognized":True})
            self.assertIn(key,monitor.recognized)
            await monitor.report(review={"id":key,"recognized":False})
            self.assertFalse(monitor.recognized)
            self.assertFalse(entry.options)
            with self.assertRaises(ValueError):
                await monitor.report(end="2026-03-28",review={"id":key,"recognized":True})



class IdentityHelperTests(IsolatedAsyncioTestCase):
    """The address that may select an advertised identity, and the claims gathered for a record."""

    def record(self, key, ips, *, conflict=False, reports=()):
        return {"key": key, "node": key, "ips": list(ips), "ip_conflict": conflict, "reports": list(reports)}

    async def test_one_address_of_its_own_is_kept(self):
        row = self.record("printer", ["192.0.2.20"])
        self.assertEqual(unique_address(row, [row], {}, {}, [row]), "192.0.2.20")

    async def test_several_or_shared_addresses_are_not(self):
        row = self.record("printer", ["192.0.2.20", "192.0.2.21"])
        self.assertIsNone(unique_address(row, [row], {}, {}, [row]))
        conflicting = self.record("printer", ["192.0.2.20"], conflict=True)
        self.assertIsNone(unique_address(conflicting, [conflicting], {}, {}, [conflicting]))
        row = self.record("printer", ["192.0.2.20"])
        other = self.record("scanner", ["192.0.2.20"])
        self.assertIsNone(unique_address(row, [row], {}, {}, [row, other]))
        self.assertIsNone(unique_address(row, [row], {}, {"scanner": {"ip": "192.0.2.20"}}, [row]))

    async def test_facts_keep_their_source(self):
        reports = [{"identity": [{"field": "model", "value": "Synthetic 1", "source": "registry"}]}]
        info = {"oui": ["Example Vendor"], "mdns": ["_ipp._tcp"], "ssdp": [("model", "Synthetic 2")]}
        self.assertEqual(identity_facts(reports, info), [
            {"field": "model", "value": "Synthetic 1", "source": "registry"},
            {"field": "vendor", "value": "Example Vendor", "source": "oui"},
            {"field": "service", "value": "_ipp._tcp", "source": "mdns"},
            {"field": "model", "value": "Synthetic 2", "source": "ssdp"},
        ])
