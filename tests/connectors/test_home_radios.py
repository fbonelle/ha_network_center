"""The Zigbee and Thread channels the Wi-Fi advice counts with: read from Home Assistant, the channel and nothing else."""

import ast
import json
import sys
from asyncio import Lock, gather, get_running_loop, sleep
from pathlib import Path
from types import ModuleType, SimpleNamespace
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, MagicMock, patch

from homeassistant import components

from custom_components.ha_network_center.connectors import CONNECTORS, thread, zha, zigbee2mqtt
from custom_components.ha_network_center.connectors.base import Connector, HomeRadio
from custom_components.ha_network_center.model.channel_plan import HomeNetwork
from custom_components.ha_network_center.sources import home_radios


def module(**content):
    found = ModuleType("synthetic")
    found.__dict__.update(content)
    return found


def bridge(base, unique="bridge_0x00124b0000000001_version_", platform="mqtt"):
    return SimpleNamespace(platform=platform, unique_id=unique + base)


class ReaderTests(IsolatedAsyncioTestCase):
    async def test_zha_is_asked_for_its_channel_alone_and_only_while_it_runs(self):
        platform = SimpleNamespace(async_get_channel=AsyncMock(return_value=20))
        integration = SimpleNamespace(async_get_platform=AsyncMock(return_value=platform))
        for loaded, expected in ((["entry"], [20]), ([], [])):
            hass = SimpleNamespace(config_entries=SimpleNamespace(async_loaded_entries=MagicMock(return_value=loaded)))
            with patch.object(zha, "async_get_integration", AsyncMock(return_value=integration)):
                self.assertEqual(await zha.read_channels(hass), expected)
        integration.async_get_platform.assert_awaited_once_with("silabs_multiprotocol")
        platform.async_get_channel.assert_awaited_once()

    def test_zha_still_offers_its_channel_on_this_core(self):
        """Read in the source of the Core under test: the libraries of ZHA are not always installed."""
        source = Path(components.__path__[0]) / zha.DOMAIN / f"{zha.CHANNEL_PLATFORM}.py"
        offered = {node.name: [argument.arg for argument in node.args.args] for node in ast.parse(source.read_text()).body if isinstance(node, ast.AsyncFunctionDef)}
        self.assertEqual(offered.get("async_get_channel"), ["hass"])

    async def test_thread_gives_the_preferred_network_only(self):
        entries = {"one": SimpleNamespace(channel=15), "old": SimpleNamespace(channel=12)}
        for preferred, expected in (("one", [15]), (None, []), ("gone", [])):
            store = SimpleNamespace(preferred_dataset=preferred, async_get=entries.get)
            with patch.dict(sys.modules, {"homeassistant.components.thread": module(), "homeassistant.components.thread.dataset_store": module(async_get_store=AsyncMock(return_value=store))}):
                self.assertEqual(await thread.read_channels(None), expected)

    def test_the_base_topic_of_each_zigbee2mqtt_is_the_one_its_bridge_writes(self):
        entities = {str(place): item for place, item in enumerate((
            bridge("zigbee2mqtt"), bridge("home/upstairs"), bridge("zigbee2mqtt"), bridge("any/#"), bridge("other", platform="demo"),
            bridge("zigbee2mqtt", unique="0x00124b0000000002_version_"), SimpleNamespace(platform="mqtt", unique_id="hnc_listener_demo_status")))}
        with patch.object(zigbee2mqtt.er, "async_get", return_value=SimpleNamespace(entities=entities)):
            self.assertEqual(zigbee2mqtt.base_topics(None), ["home/upstairs", "zigbee2mqtt"])

    async def ask(self, payload, connected=True, bases=("zigbee2mqtt",)):
        """One read of the retained message, and whether its subscription ended."""
        stop, topics = MagicMock(), []

        async def subscribe(hass, topic, received):
            topics.append(topic)
            if payload is not None:
                received(SimpleNamespace(payload=payload))
                received(SimpleNamespace(payload=payload))
            return stop
        with patch("homeassistant.components.mqtt.async_subscribe", subscribe), patch("homeassistant.components.mqtt.is_connected", return_value=connected), \
                patch.object(zigbee2mqtt, "base_topics", return_value=list(bases)), patch.object(zigbee2mqtt, "WAIT_SECONDS", .01):
            found = await zigbee2mqtt.read_channels(SimpleNamespace(loop=get_running_loop()))
        self.assertEqual(stop.call_count, len(topics), "every subscription ends")
        return found, topics

    async def test_zigbee2mqtt_gives_the_channel_of_its_own_message(self):
        told = json.dumps({"network": {"channel": 25, "pan_id": 1}, "config": {"devices": {}}})
        self.assertEqual(await self.ask(told), ([25], ["zigbee2mqtt/bridge/info"]))
        self.assertEqual(await self.ask(told, bases=("a", "b")), ([25, 25], ["a/bridge/info", "b/bridge/info"]))

    async def test_a_message_that_says_nothing_or_never_comes_gives_nothing(self):
        for payload in (None, "", "not json", "[]", "{}", '{"network": []}', '{"network": {"channel": "25"}}'):
            self.assertEqual((await self.ask(payload))[0], [None], payload)
        self.assertEqual(await self.ask("{}", connected=False), ([], []))
        self.assertEqual(await self.ask("{}", bases=()), ([], []))


class GatherTests(IsolatedAsyncioTestCase):
    def setUp(self):
        self.entry = SimpleNamespace(options={}, runtime_data=SimpleNamespace(home_networks=None, home_networks_lock=Lock()))
        self.hass = SimpleNamespace(config=SimpleNamespace(components={"zha", "thread", "mqtt"}))
        self.read = {"zha": AsyncMock(return_value=[20]), "thread": AsyncMock(return_value=[20, None, 99, True]), "zigbee2mqtt": AsyncMock(return_value=[25, 25])}
        fakes = {domain: Connector(domain=domain, name=domain, radio=HomeRadio(domain.upper(), read, through="mqtt" if domain == "zigbee2mqtt" else None))
                 for domain, read in self.read.items()}
        patcher = patch.object(home_radios, "CONNECTORS", {"ping": Connector(domain="ping", name="Ping"), **fakes})
        patcher.start()
        self.addCleanup(patcher.stop)

    async def names(self):
        return [(item.name, item.channel) for item in await home_radios.read_home_networks(self.hass, self.entry)]

    async def test_only_channels_that_exist_are_kept_and_each_once(self):
        self.assertEqual(await self.names(), [("THREAD", 20), ("ZHA", 20), ("ZIGBEE2MQTT", 25)])

    async def test_what_is_not_there_or_turned_off_is_read_by_nobody(self):
        self.hass.config.components = {"thread", "mqtt"}
        self.entry.options = {"disabled_network_sources": ["mqtt"]}
        self.assertEqual(await self.names(), [("THREAD", 20)])
        self.read["zha"].assert_not_called()
        self.read["zigbee2mqtt"].assert_not_called()

    async def test_one_that_fails_withholds_none_of_the_others_and_is_logged_by_its_type(self):
        self.read["zha"].side_effect = ValueError("No gateway object of Demo")
        with self.assertLogs(home_radios._LOGGER, "DEBUG") as logs:
            self.assertEqual(await self.names(), [("THREAD", 20), ("ZIGBEE2MQTT", 25)])
        self.assertFalse(any("Demo" in line or "ZHA" in line for line in logs.output), logs.output)

    async def test_what_was_read_serves_for_ten_minutes_unless_a_source_changes(self):
        with patch.object(home_radios, "monotonic", return_value=1000):
            await self.names()
            await self.names()
        self.assertEqual(self.read["zha"].await_count, 1)
        self.entry.options = {"disabled_network_sources": ["zha"]}
        with patch.object(home_radios, "monotonic", return_value=1001):
            self.assertEqual(await self.names(), [("THREAD", 20), ("ZIGBEE2MQTT", 25)])
        self.entry.options = {}
        with patch.object(home_radios, "monotonic", return_value=1000 + 2 * home_radios.KEPT_SECONDS):
            await self.names()
        self.assertEqual(self.read["zha"].await_count, 2)

    async def test_two_panels_that_ask_together_share_one_reading(self):
        async def slow(hass):
            await sleep(0)
            return [25]
        self.read["zigbee2mqtt"].side_effect = slow
        first, second = await gather(self.names(), self.names())
        self.assertEqual(first, second)
        self.assertEqual([read.await_count for read in self.read.values()], [1, 1, 1])

    def test_the_connectors_of_the_home_radios(self):
        self.assertEqual({domain: (item.radio.label, item.radio.through) for domain, item in CONNECTORS.items() if item.radio},
                         {"thread": ("Thread", None), "zha": ("Zigbee ZHA", None), "zigbee2mqtt": ("Zigbee2MQTT", "mqtt")})
        self.assertEqual(HomeNetwork("Thread", 11).span, (2404, 2406))
