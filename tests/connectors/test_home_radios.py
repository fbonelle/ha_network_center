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
from custom_components.ha_network_center.connectors.base import Connector, HomeRadio, HomeReading
from custom_components.ha_network_center.model.channel_plan import HomeNetwork
from custom_components.ha_network_center.sources import home_radios


def module(**content):
    found = ModuleType("synthetic")
    found.__dict__.update(content)
    return found


def bridge(base, unique="bridge_0x00124b0000000001_version_", platform="mqtt"):
    return SimpleNamespace(platform=platform, unique_id=unique + base)


class ReaderTests(IsolatedAsyncioTestCase):
    async def test_zha_is_asked_for_its_channel_and_its_radio_and_only_while_it_runs(self):
        on, off = SimpleNamespace(disabled_by=None), SimpleNamespace(disabled_by="user")
        for loaded, entries, multipan, expected in ((["entry"], [on], False, [HomeReading(20)]), (["entry"], [on], True, [HomeReading(20, shared_radio=True)]),
                                                    ([], [on], True, [HomeReading(None, silent=True)]), ([], [off], True, []), ([], [], True, [])):
            platform = SimpleNamespace(async_get_channel=AsyncMock(return_value=20), async_using_multipan=AsyncMock(return_value=multipan))
            integration = SimpleNamespace(async_get_platform=AsyncMock(return_value=platform))
            hass = SimpleNamespace(config_entries=SimpleNamespace(async_loaded_entries=MagicMock(return_value=loaded), async_entries=MagicMock(return_value=entries)))
            with patch.object(zha, "async_get_integration", AsyncMock(return_value=integration)):
                self.assertEqual(await zha.read_channels(hass), expected)
            self.assertEqual([call.args for call in integration.async_get_platform.await_args_list], [("silabs_multiprotocol",)] * len(loaded))

    def test_this_core_still_offers_what_is_read(self):
        """Read in the source of the Core under test: the libraries of ZHA and of the border router are not always installed."""
        for domain, platform, names in ((zha.DOMAIN, zha.CHANNEL_PLATFORM, ("async_get_channel", "async_using_multipan")), (thread.BORDER_ROUTER, thread.CHANNEL_PLATFORM, ("async_using_multipan",))):
            source = Path(components.__path__[0]) / domain / f"{platform}.py"
            offered = {node.name: node.args.args[0].arg for node in ast.parse(source.read_text()).body if isinstance(node, ast.AsyncFunctionDef)}
            self.assertEqual([offered.get(name) for name in names], ["hass"] * len(names), domain)
        source = (Path(components.__path__[0]) / "thread" / "dataset_store.py").read_text()
        for name in ("def channel(self)", "def dataset(self)", "source: str", "tlv: str"):
            self.assertIn(name, source)

    async def ask_thread(self, entries, preferred, border_router=(), multipan=False, routers=()):
        """One read of the preferred network, with a border router Home Assistant runs or not."""
        store = SimpleNamespace(preferred_dataset=preferred, async_get=entries.get)
        platform = SimpleNamespace(async_using_multipan=AsyncMock(return_value=multipan))
        hass = SimpleNamespace(config_entries=SimpleNamespace(async_loaded_entries=MagicMock(return_value=list(border_router)),
                                                              async_entries=MagicMock(return_value=[SimpleNamespace(disabled_by=by) for by in routers])))
        with patch.dict(sys.modules, {"homeassistant.components.thread": module(), "homeassistant.components.thread.dataset_store": module(async_get_store=AsyncMock(return_value=store))}), \
                patch.object(thread, "async_get_integration", AsyncMock(return_value=SimpleNamespace(async_get_platform=AsyncMock(return_value=platform)))):
            return await thread.read_channels(hass)

    async def test_thread_gives_the_preferred_network_only(self):
        entries = {"one": SimpleNamespace(channel=15, source="phone", dataset={}), "old": SimpleNamespace(channel=12, source="otbr", dataset={})}
        for preferred, expected in (("one", [HomeReading(15)]), (None, []), ("gone", [])):
            self.assertEqual(await self.ask_thread(entries, preferred), expected)

    async def test_thread_shares_a_radio_only_when_its_own_border_router_says_so(self):
        def network(source):
            return {"one": SimpleNamespace(channel=15, source=source, dataset={})}
        for source, loaded, multipan, shared in (("otbr", ["entry"], True, True), ("otbr", ["entry"], False, False), ("phone", ["entry"], True, False)):
            self.assertEqual(await self.ask_thread(network(source), "one", loaded, multipan, [None]), [HomeReading(15, shared_radio=shared)], (source, loaded, multipan))
        # The border router Home Assistant runs does not answer; one it runs no more, or one of another maker, is not known to be away.
        for source, routers, silent in (("otbr", [None], True), ("otbr", ["user"], False), ("otbr", [], False), ("phone", [None], False)):
            self.assertEqual(await self.ask_thread(network(source), "one", [], True, routers), [HomeReading(15, silent=silent)], (source, routers))

    async def test_thread_says_which_channels_it_allows_and_nothing_else_of_its_network(self):
        entry = SimpleNamespace(channel=15, source="phone", dataset={thread.CHANNEL_MASK: SimpleNamespace(data=bytes.fromhex("0004001fffe0")), 5: SimpleNamespace(data=b"secret")})
        [found] = await self.ask_thread({"one": entry}, "one")
        self.assertEqual(found, HomeReading(15, allowed=frozenset(range(11, 27))))
        self.assertNotIn("secret", repr(found))

    def test_the_channels_of_a_mask_are_read_bit_by_bit(self):
        for mask, expected in (("0004001fffe0", range(11, 27)), ("0004001fffc0", range(11, 26)), ("000400020800", (14, 20)), ("0004001fffc0" "0204ffffffff", range(11, 26))):
            self.assertEqual(thread.allowed_channels(bytes.fromhex(mask)), frozenset(expected), mask)
        for mask in ("", "00", "0004001f", "0000", "000400000000", "0204001fffe0"):
            self.assertIsNone(thread.allowed_channels(bytes.fromhex(mask)), mask)

    def test_the_base_topic_of_each_zigbee2mqtt_is_the_one_its_bridge_writes(self):
        entities = {str(place): item for place, item in enumerate((
            bridge("zigbee2mqtt"), bridge("home/upstairs"), bridge("zigbee2mqtt"), bridge("any/#"), bridge("other", platform="demo"),
            bridge("zigbee2mqtt", unique="0x00124b0000000002_version_"), SimpleNamespace(platform="mqtt", unique_id="hnc_listener_demo_status")))}
        with patch.object(zigbee2mqtt.er, "async_get", return_value=SimpleNamespace(entities=entities)):
            self.assertEqual(zigbee2mqtt.base_topics(None), ["home/upstairs", "zigbee2mqtt"])

    async def ask(self, payload, connected=True, bases=("zigbee2mqtt",), states=()):
        """One read of the retained message, and whether its subscription ended."""
        stop, topics = MagicMock(), []

        async def subscribe(hass, topic, received):
            topics.append(topic)
            if payload is not None:
                received(SimpleNamespace(payload=payload))
                received(SimpleNamespace(payload=payload))
            return stop
        with patch("homeassistant.components.mqtt.async_subscribe", subscribe), patch("homeassistant.components.mqtt.is_connected", return_value=connected), \
                patch.object(zigbee2mqtt, "base_topics", return_value=list(bases)), patch.object(zigbee2mqtt, "WAIT_SECONDS", .01), \
                patch.object(zigbee2mqtt.er, "async_get", return_value=SimpleNamespace(entities={str(place): SimpleNamespace(
                    platform="mqtt", entity_id=f"binary_sensor.demo_{base}", unique_id=f"bridge_0x00124b0000000001_connection_state_{base}") for place, base in enumerate(bases)})):
            found = await zigbee2mqtt.read_channels(SimpleNamespace(loop=get_running_loop(), states={f"binary_sensor.demo_{base}": SimpleNamespace(state=state) for base, state in dict(states).items()}))
        self.assertEqual(stop.call_count, len(topics), "every subscription ends")
        return found, topics

    async def test_zigbee2mqtt_gives_the_channel_of_its_own_message(self):
        told = json.dumps({"network": {"channel": 25, "pan_id": 1}, "config": {"devices": {}}})
        self.assertEqual(await self.ask(told), ([HomeReading(25)], ["zigbee2mqtt/bridge/info"]))
        self.assertEqual(await self.ask(told, bases=("a", "b")), ([HomeReading(25, "a"), HomeReading(25, "b")], ["a/bridge/info", "b/bridge/info"]),
                         "two on one channel are two networks")
        # The broker keeps the message of a bridge that went away: each is judged by its own connection.
        found, _ = await self.ask(told, bases=("a", "b", "c"), states={"a": "off", "b": "on", "c": "unavailable"})
        self.assertEqual(found, [HomeReading(25, "a", silent=True), HomeReading(25, "b"), HomeReading(25, "c")])

    async def test_a_message_that_says_nothing_or_never_comes_gives_nothing(self):
        for payload in (None, "", "not json", "[]", "{}", '{"network": []}', '{"network": {"channel": "25"}}'):
            self.assertEqual((await self.ask(payload))[0], [HomeReading(None)], payload)
        self.assertEqual(await self.ask("{}", connected=False), ([HomeReading(None, silent=True)], []), "there, and not known")
        self.assertEqual(await self.ask("{}", bases=()), ([], []))


class GatherTests(IsolatedAsyncioTestCase):
    def setUp(self):
        self.entry = SimpleNamespace(options={}, runtime_data=SimpleNamespace(home_networks=None, home_networks_lock=Lock()))
        self.hass = SimpleNamespace(config=SimpleNamespace(components={"zha", "thread", "mqtt"}))
        self.read = {"zha": AsyncMock(return_value=[HomeReading(20)]), "thread": AsyncMock(return_value=[HomeReading(channel) for channel in (20, None, 99, True)]),
                     "zigbee2mqtt": AsyncMock(return_value=[HomeReading(25), HomeReading(25)])}
        fakes = {domain: Connector(domain=domain, name=domain, radio=HomeRadio(domain.upper(), read, through="mqtt" if domain == "zigbee2mqtt" else None))
                 for domain, read in self.read.items()}
        patcher = patch.object(home_radios, "CONNECTORS", {"ping": Connector(domain="ping", name="Ping"), **fakes})
        patcher.start()
        self.addCleanup(patcher.stop)

    async def names(self):
        return [(item.name, item.channel) for item in await home_radios.read_home_networks(self.hass, self.entry)]

    async def test_only_channels_that_exist_are_kept_and_each_once(self):
        self.assertEqual(await self.names(), [("THREAD", 20), ("ZHA", 20), ("ZIGBEE2MQTT", 25)])

    async def test_two_bridges_on_one_channel_are_two_networks_and_keep_what_they_say(self):
        self.read["zigbee2mqtt"].return_value = [HomeReading(25, "up"), HomeReading(25, "down")]
        self.read["thread"].return_value = [HomeReading(15, shared_radio=True, allowed=frozenset({15, 20}))]
        found = {item.name: item for item in await home_radios.read_home_networks(self.hass, self.entry)}
        self.assertEqual(sorted(found), ["THREAD", "ZHA", "ZIGBEE2MQTT · down", "ZIGBEE2MQTT · up"])
        self.assertEqual((found["THREAD"].shared_radio, found["THREAD"].may_stand_on(20), found["THREAD"].may_stand_on(25), found["ZHA"].may_stand_on(25)), (True, True, False, True))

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

    async def test_a_failure_keeps_the_channel_last_read_for_as_long_as_the_network_is_there(self):
        clock, entries = [1000.0], {"zha": [SimpleNamespace(disabled_by=None)], "mqtt": [SimpleNamespace(disabled_by=None)]}
        self.hass.config_entries = SimpleNamespace(async_entries=lambda domain: entries.get(domain, []))
        self.read["zigbee2mqtt"].return_value = [HomeReading(25, "up"), HomeReading(15, "down")]

        async def now():
            clock[0] += home_radios.KEPT_SECONDS
            return {item.name: (item.channel, item.silent) for item in await home_radios.read_home_networks(self.hass, self.entry)}
        with patch.object(home_radios, "monotonic", side_effect=lambda: clock[0]):
            whole = {"THREAD": (20, False), "ZHA": (20, False), "ZIGBEE2MQTT · up": (25, False), "ZIGBEE2MQTT · down": (15, False)}
            self.assertEqual(await now(), whole)
            # The radio of one is refused, the message of the other does not come: both stay where they were.
            self.read["zha"].return_value = [HomeReading(None, silent=True)]
            self.read["zigbee2mqtt"].return_value = [HomeReading(None, "up"), HomeReading(15, "down")]
            away = {**whole, "ZHA": (20, True), "ZIGBEE2MQTT · up": (25, True)}
            self.assertEqual([await now(), await now()], [away, away])
            self.read["zha"].side_effect = ValueError("refused")
            self.hass.config.components = {"zha", "thread"}
            self.assertEqual(await now(), {**away, "ZIGBEE2MQTT · down": (15, True)}, "an integration that raises, and one that does not run")
            # Back, on another channel.
            self.hass.config.components = {"zha", "thread", "mqtt"}
            self.read["zha"].side_effect, self.read["zha"].return_value = None, [HomeReading(11)]
            self.read["zigbee2mqtt"].return_value = [HomeReading(15, "down")]
            self.assertEqual(await now(), {"THREAD": (20, False), "ZHA": (11, False), "ZIGBEE2MQTT · down": (15, False)}, "the bridge that is there no more leaves")
            # Taken out of Home Assistant while it did not run, or its source turned off: nothing is kept of it.
            self.hass.config.components = {"thread"}
            entries["zha"] = [SimpleNamespace(disabled_by="user")]
            del entries["mqtt"]
            self.assertEqual(await now(), {"THREAD": (20, False)})
            self.entry.options = {"disabled_network_sources": ["thread"]}
            self.assertEqual(await now(), {})
            self.entry.options = {}
            self.read["thread"].return_value = [HomeReading(None)]
            self.assertEqual(await now(), {}, "what a source gave before it was turned off is forgotten")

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
            return [HomeReading(25)]
        self.read["zigbee2mqtt"].side_effect = slow
        first, second = await gather(self.names(), self.names())
        self.assertEqual(first, second)
        self.assertEqual([read.await_count for read in self.read.values()], [1, 1, 1])

    def test_the_connectors_of_the_home_radios(self):
        self.assertEqual({domain: (item.radio.label, item.radio.follows, item.radio.through) for domain, item in CONNECTORS.items() if item.radio},
                         {"thread": ("Thread", True, None), "zha": ("Zigbee ZHA", False, None), "zigbee2mqtt": ("Zigbee2MQTT", False, "mqtt")})
        self.assertEqual(HomeNetwork("Thread", 11).span, (2404, 2406))
