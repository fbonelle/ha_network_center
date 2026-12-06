"""The source catalogue names each contributor by what its entities actually provide."""

from types import SimpleNamespace as Record
from unittest import TestCase
from unittest.mock import patch

from homeassistant.config_entries import ConfigEntryState

from custom_components.ha_network_center import provider_settings
from custom_components.ha_network_center.provider_settings import DISABLED_SOURCES, source_catalog


def registry_entity(entity_id, platform, device_class=None):
    """A synthetic entity registry entry, enabled and without a device."""
    return Record(entity_id=entity_id, platform=platform, domain=entity_id.split(".")[0],
                  device_class=None, original_device_class=device_class, device_id=None, disabled_by=None,
                  translation_key=None, original_name=None, unique_id=entity_id)


def catalogue(entities, options=None, states=None):
    """Read the catalogue for synthetic registry entries and loaded config entries."""
    domains = sorted({entity.platform for entity in entities})
    hass = Record(
        config=Record(components=set()),
        config_entries=Record(async_entries=lambda: [Record(entry_id=domain, domain=domain, state=ConfigEntryState.LOADED)
                                                     for domain in domains]),
        states=Record(get=(states or {}).get),
    )
    entry = Record(options=options or {}, data={"nodes": []})
    devices = Record(devices={}, child_devices={})
    with (patch.object(provider_settings.dr, "async_get", return_value=devices),
          patch.object(provider_settings.er, "async_get",
                       return_value=Record(entities={e.entity_id: e for e in entities}))):
        return {row["key"]: row for row in source_catalog(hass, entry) if not row["native"]}


class UpnpGatewayTests(TestCase):
    """UPnP/IGD describes a gateway's Internet side, never the reachability of a device."""

    gateway = [
        registry_entity("binary_sensor.gateway_wan_status", "upnp", "connectivity"),
        registry_entity("sensor.gateway_download_speed", "upnp", "data_rate"),
        registry_entity("sensor.gateway_uptime", "upnp", "duration"),
    ]

    def test_wan_status_and_rates_are_internet_evidence(self):
        row = catalogue(self.gateway)["upnp"]
        self.assertEqual(row["name"], "UPnP/IGD")
        self.assertEqual(row["provides"], ["wan"], "the WAN status is not offered as host reachability")
        self.assertEqual(row["state"], "available")

    def test_switched_off_source_stays_listed_as_off(self):
        row = catalogue(self.gateway, options={DISABLED_SOURCES: ["upnp"]})["upnp"]
        self.assertFalse(row["enabled"])
        self.assertEqual(row["provides"], ["wan"])

    def test_other_connectivity_sensors_remain_reachability(self):
        rows = catalogue([registry_entity("binary_sensor.host", "ping", "connectivity")])
        self.assertEqual(rows["ping"]["provides"], ["reachability"])

    def test_speedtest_reading_is_unchanged(self):
        rows = catalogue([registry_entity("sensor.speedtest_ping", "speedtestdotnet", "duration")])
        self.assertEqual(rows["speedtestdotnet"]["provides"], ["wan"])


class SupervisionMeasurementTests(TestCase):
    """Glances and NUT measure one equipment; their other readings are not network evidence."""

    def test_glances_interface_rates_are_traffic(self):
        rows = catalogue([registry_entity("sensor.nas_eth0_rx", "glances", "data_rate"),
                          registry_entity("sensor.nas_cpu_load", "glances"),
                          registry_entity("sensor.nas_disk_free", "glances", "data_size")])
        self.assertEqual((rows["glances"]["name"], rows["glances"]["provides"]), ("Glances", ["traffic"]))

    def test_nut_output_power_is_power_and_its_load_is_nothing(self):
        rows = catalogue([registry_entity("sensor.ups_real_power", "nut", "power"),
                          registry_entity("sensor.ups_battery_charge", "nut", "battery")])
        self.assertEqual(rows["nut"]["provides"], ["power"])
        load_only = catalogue([registry_entity("sensor.ups_load", "nut")])
        self.assertNotIn("nut", load_only, "a load in percent is not a power, so the UPS offers no network evidence")

    def test_a_bound_interface_makes_glances_used(self):
        node = {"node_id": "nas", "traffic_sensor": "sensor.nas_eth0_rx"}
        entities = [registry_entity("sensor.nas_eth0_rx", "glances", "data_rate")]
        domains = sorted({entity.platform for entity in entities})
        hass = Record(config=Record(components=set()),
                      config_entries=Record(async_entries=lambda: [Record(entry_id=d, domain=d, state=ConfigEntryState.LOADED) for d in domains]),
                      states=Record(get={}.get))
        entry = Record(options={}, data={"nodes": [node]})
        with (patch.object(provider_settings.dr, "async_get", return_value=Record(devices={}, child_devices={})),
              patch.object(provider_settings.er, "async_get", return_value=Record(entities={e.entity_id: e for e in entities}))):
            row = next(item for item in source_catalog(hass, entry) if item["key"] == "glances")
        self.assertEqual((row["state"], row["provides"]), ("used", ["traffic"]))
