"""What one supervision refresh reads of each equipment: its presence, its placement and its link.

Mixed into the runtime class, which owns the state these steps read and the evaluation
that follows them.
"""

from __future__ import annotations

import logging
from collections import Counter
from collections.abc import Collection, Mapping
from dataclasses import replace
from typing import TYPE_CHECKING, Any
from uuid import UUID

from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.loader import async_get_issue_tracker

from ..const import (
    CONNECTIVITY_DEFAULT_AGE,
)
from ..model.attachment import serving_router
from ..model.declared_radios import RADIO_NODES
from ..model.declared_radios import bssid as parse_mac
from ..model.freshness import observation_issue
from ..model.models import Node, Observation
from ..model.refresh_readings import RefreshReadings
from ..model.thresholds import BURST_MIN_CLIENTS, BURST_WINDOW_MINUTES, LAST_RADIO_DAYS
from ..sources.link_quality import link_sources, read_link_from
from ..sources.listeners import (
    LISTENER_SOURCE,
    Heard,
    ListenerCache,
    client_capabilities,
    heard_clients,
    heard_radios,
    last_heard,
    listened_bands,
    listening_now,
)
from ..sources.measurements import measurement
from ..sources.network_sources import NetworkSources, client_band, tracker_connector
from ..sources.presence import read_agent_ping, read_connectivity, read_services, read_trackers, tracker_silence
from ..sources.wifi import wifi_report
from ..storage.store_writes import GROUPED_WRITE_SECONDS
from .named_access_points import HeardAt, Named, NamedAccessPoints, Placed
from .setting_preview import power_switch_quality, switch_says_off

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant, State

    from ..model.topology import Topology
    from ..sources.link_quality import LinkSources
    from ..sources.provider_settings import SourceStates
    from .agent_watch import AgentWatch

_LOGGER = logging.getLogger(__name__)

# Equipment a listener never places: it carries clients, it is not one.
INFRASTRUCTURE_TYPES = frozenset({"router", "gateway", "switch", "access_point"})



def _never_placed(topology: Topology, node: Node) -> bool:
    """Whether a listener never says where an equipment is: the backbone, and one declared on a cable."""
    return (node.is_root or node.link == "wired" or node.node_type in INFRASTRUCTURE_TYPES
            or bool(topology.children[node.node_id]))


def _heard_band(node: Node, readings: RefreshReadings, latest: Heard) -> None:
    """The band of the frame a listener heard the client with, when no source measures one.

    A router that names the wrong access point says nothing certain of the radio either: the
    frame then gives the band whatever the router says.
    """
    if latest.band_ghz is not None and (
            node.node_id in readings.overruled or not readings.wifi_bands.get(node.node_id, (None, None))[0]):
        readings.wifi_bands[node.node_id] = (latest.band_ghz, "listener")


class SourceReading:
    """The reading steps of a supervision refresh. Mixed into the runtime class."""

    _link_sources: dict[tuple[UUID, str | None], LinkSources]
    agent_watch: AgentWatch
    # Who is believed when a router and a Wi-Fi listener place one client differently.
    named_access_points: NamedAccessPoints
    # The access points a router names for clients that are not there, as they are published.
    access_point_doubts: list[dict[str, Any]]
    last_radio: dict[UUID, tuple[str, float]]
    # The listeners' entities, read again from the entity registry every few seconds.
    listener_cache: ListenerCache
    # The topology the owners of declared trackers were listed for, and those owners.
    _tracker_owners: tuple[Any, dict[str, UUID]] = (None, {})
    _wired_without_candidate: int
    hass: HomeAssistant
    last_answer: dict[UUID, float]
    last_seen: dict[UUID, float]
    _in_sight: set[UUID]
    # How many doubted access points, and clients read through another tracker, the log last told.
    _doubts_told: int
    _followed_told: int
    network_sources: NetworkSources
    observation_summary: tuple[Any, ...] | None
    observer_id: UUID | None
    placement_summary: tuple[int, int] | None
    resumed_at: float
    source_states: SourceStates
    ssid_history: dict[Any, Any]
    supervision: dict[str, int]
    thresholds: dict[str, float]
    topology: Topology

    if TYPE_CHECKING:
        # Defined by the runtime class this is mixed into, and by its other parts.
        def _deduce_from_networks(self, readings: RefreshReadings) -> None: ...
        def _name_access_points(self, readings: RefreshReadings, entities: Any, now: float) -> None: ...
        def _read_ports(self, readings: RefreshReadings) -> None: ...
        def _read_wan(self, now: float) -> None: ...
        def _remember_radios(self, readings: RefreshReadings, now: float) -> None: ...
        def _detect_links(self, readings: RefreshReadings, now: float) -> None: ...
        def _set_aside_bridged_wired(self, readings: RefreshReadings, now: float, entities: Any) -> None: ...
        def save_kept(self, delay: float) -> None: ...
        def still_switched_off(self, node_id: UUID, observation: Any) -> bool: ...

    def _read_sources(self, entities: Any, now: float, trace: bool) -> RefreshReadings:
        """Read the WAN, Wi-Fi and every equipment's sources for one refresh."""
        followed = self._follow_present_trackers(entities, now)
        readings = RefreshReadings(
            followed=followed,
            network_routers={key: str(value) for key, value in self.topology.network_routers.items()},
            estimated_wifi={key: str(value) for key, value in self.topology.estimated_wifi_parents.items()},
            wifi=wifi_report(self.topology, self.source_states, now, self.ssid_history, registry=entities, followed=followed),
            sources=Counter() if trace else None,
            devices=dr.async_get(self.hass),
            estimated_networks=set(self.topology.network_routers),
        )
        for key, info in readings.wifi.items():
            # The network name a client is seen on names its router too: an observation, which
            # confirms the estimate from the address when both name the same router.
            if (router := info.get("ssid_router")) and readings.network_routers.setdefault(key, router) == router:
                readings.estimated_networks.discard(key)
        # A router whose network an agent stands on can use the addresses of the network of here: only
        # the devices that agent saw are on it, never those an address alone would place there.
        elsewhere = self.agent_watch.routers_elsewhere()
        for key in [key for key in readings.estimated_networks if readings.network_routers[key] in elsewhere]:
            del readings.network_routers[key]
            readings.estimated_networks.discard(key)
            readings.estimated_wifi.pop(key, None)
        self._read_wan(now)
        observer_root = self.topology.roots.get(self.observer_id) if self.observer_id else None
        heard: dict[str, Heard] = {}
        left: dict[str, Heard] = {}
        said: dict[str, dict[str, Any]] = {}
        listening: frozenset[str] | None = None
        if LISTENER_SOURCE not in self.source_states.disabled and (index := self.listener_cache.get(entities)).listeners:
            listening = listening_now(index, self.source_states)
            radios = self.topology.declared_radios.radios
            heard = heard_clients(index, self.source_states, radios)
            # Older than the last access point is kept for, what was heard says nothing any more.
            oldest = now - self.thresholds[LAST_RADIO_DAYS] * 86400
            left = {mac: found for mac, found in last_heard(index, self.source_states, radios, now).items()
                    if mac not in heard and found.at > oldest}
            said = client_capabilities(index, self.source_states)
            readings.heard_radios = heard_radios(index, self.source_states, radios)
        for node in self.topology.nodes.values():
            self._place_node(followed.get(node.node_id, node), readings, entities, now)
            # What the device said it can do, from the address it joined with: the latest, were it heard with two.
            if said and (told := [said[mac] for mac in node.mac_addresses if mac in said]):
                readings.wifi_capabilities[node.node_id] = max(told, key=lambda item: item["at"])
            if heard or left:
                self._read_heard(node, readings, heard, left, now)
        self._weigh_named_access_points(readings, entities, heard, now, listening)
        for node in self.topology.nodes.values():
            if (latest := readings.heard_frames.get(node.node_id)) is not None:
                self._place_heard(node, readings, latest)
            self._read_node(node, readings, entities, now, observer_root)
        # Before anything reads the medium a router reports: a Wi-Fi interface on a cable is
        # seen through a bridge.
        self._set_aside_bridged_wired(readings, now, entities)
        self._deduce_from_networks(readings)
        self._name_access_points(readings, entities, now)
        self._read_ports(readings)
        self._remember_radios(readings, now)
        self._detect_links(readings, now)
        return readings

    def listened_bands(self) -> frozenset[float]:
        """The Wi-Fi bands the listeners that listen now can hear; none while their source is off."""
        if LISTENER_SOURCE in self.source_states.disabled:
            return frozenset()
        return listened_bands(self.listener_cache.get(er.async_get(self.hass)), self.source_states)

    def _place_node(self, node: Node, readings: RefreshReadings, entities: Any, now: float) -> None:
        """Attach one equipment to its observed network and radio, within the declared trees."""
        if node.router_tracker or node.bssid_entity:
            readings.wifi_bands[node.node_id] = self.network_sources.band(node, self.source_states, now, entities)
        if not (node.parent_id or node.is_root) and (node.router_tracker or node.bssid_entity):
            network, radio = self.network_sources.attachment(node, self.source_states, entities, now, readings.devices)
            # A client its tracker no longer reports stays on the network of the router declared
            # for that tracker: it is absent, not unattached, and is placed when it comes back.
            if not network and node.router_tracker and node.tracker_router_id:
                network = str(node.tracker_router_id)
                readings.kept_on_router += 1
            if self.topology.children[node.node_id] or node.node_type in {"gateway", "router", "access_point", "switch"}:
                # Infrastructure can itself be an observation target. Only attach it to a declared rooted tree.
                if network and not self.topology.nodes[self.topology.roots[UUID(network)]].is_root:
                    network = None
                if radio and not self.topology.nodes[self.topology.roots[UUID(radio)]].is_root:
                    radio = None
            if network:
                readings.network_routers[node.node_id] = network
                readings.estimated_networks.discard(node.node_id)
                readings.estimated_wifi.pop(node.node_id, None)
            if (not radio and not node.bssid_entity and readings.wifi[node.node_id]["radio_ap"]
                    and not self.topology.children[node.node_id]
                    and node.node_type not in {"router", "gateway", "switch", "access_point"}):
                radio = readings.wifi[node.node_id]["radio_ap"]
            if radio and node.link in {"wifi", "unknown"}:
                readings.observed_wifi[node.node_id] = radio
        if (node.node_id not in readings.network_routers and not (node.parent_id or node.is_root or self.topology.children[node.node_id])
                and node.node_type not in {"gateway", "router", "switch", "access_point"}
                and (place := self.agent_watch.elsewhere(node.mac_addresses)) is not None and place.router_id is not None):
            # Nothing of here knows the network of this device: the agent that saw it last does.
            readings.network_routers[node.node_id] = place.router_id
        if node.assigned_router_id:
            readings.network_routers[node.node_id] = str(node.assigned_router_id)
            readings.estimated_networks.discard(node.node_id)
            for associations in (readings.estimated_wifi, readings.observed_wifi):
                if (ap := associations.get(node.node_id)) and serving_router(self.topology, UUID(ap)) != node.assigned_router_id:
                    associations.pop(node.node_id)

    def _read_heard(self, node: Node, readings: RefreshReadings, heard: Mapping[str, Heard],
                    left: Mapping[str, Heard], now: float) -> None:
        """What the listeners hear of one equipment, or heard last once none hears it any more."""
        frames = {mac: found for mac in node.mac_addresses if (found := heard.get(mac))}
        gone = {mac: found for mac in node.mac_addresses if (found := left.get(mac))}
        if frames or gone:
            readings.radio_macs[node.node_id] = {**{mac: found.at for mac, found in gone.items()}, **dict.fromkeys(frames, now)}
        if frames:
            latest = max(frames.values(), key=lambda item: item.at)
            readings.heard_bssids[node.node_id] = latest.bssid
            readings.heard_frames[node.node_id] = latest
        elif gone and not (node.parent_id or _never_placed(self.topology, node)):
            latest = max(gone.values(), key=lambda item: item.at)
            readings.left_radios[node.node_id] = (self.topology.declared_radios.radios[latest.bssid], latest.at, latest.band_ghz)

    def _weigh_named_access_points(self, readings: RefreshReadings, entities: Any, frames: Mapping[str, Heard],
                                   now: float, listening: frozenset[str] | None) -> None:
        """Set aside the access points a router names for clients a listener proves elsewhere.

        ``listening`` names the listeners that hear now, None when there is none: a home without
        a listener is read as its router says, and nothing is followed. A client whose own BSSID
        sensor names its radio is never in question, nor one the listener hears on the network of
        another router, and only the address the router lists is compared: another one may be
        another interface of the equipment. ``named_access_points`` decides; a client it takes from its router is
        placed by ``_place_heard``, and one no listener hears now keeps the last access point it
        was known under. An equipment heard elsewhere than under its declared access point stays
        where it is declared: its row says so.
        """
        weighed, self.access_point_doubts = self.named_access_points, []
        if listening is None:
            weighed.claims.clear()
            return
        weighed.resume(now)
        topology, limits = self.topology, self.thresholds
        radios = topology.declared_radios.radios
        named: dict[UUID, Named] = {}
        heard: dict[UUID, HeardAt] = {}
        compared: dict[UUID, Heard] = {}
        for node_id, access_point in readings.observed_wifi.items():
            node = readings.followed.get(node_id, topology.nodes[node_id])
            state = self.source_states.get(node.router_tracker) if node.router_tracker else None
            own = readings.wifi[node_id]["wifi_evidence"].get("bssid", {}).get("entity")
            if state is None or _never_placed(topology, node) or (own is not None and own == node.bssid_entity):
                continue
            router = str(serving_router(topology, UUID(access_point)))
            named[node_id] = Named(access_point, router, state.last_reported.timestamp(), self.last_radio.get(node_id), state.entity_id)
            listed = parse_mac(written) if isinstance(written := state.attributes.get("mac"), str) else None
            frame = frames.get(listed) if listed else readings.heard_frames.get(node_id) if len(node.mac_addresses) == 1 else None
            if (frame is not None and (instead := radios.get(frame.bssid))
                    and router == str(serving_router(topology, UUID(instead))) == readings.network_routers.get(node_id, router)):
                compared[node_id] = frame
                heard[node_id] = HeardAt(instead, frame.bssid, frame.frame_at, frame.listening_since, frame.listener)
        apart: dict[UUID, HeardAt] = {}
        for node_id, latest in readings.heard_frames.items():
            node, access_point = topology.nodes[node_id], radios[latest.bssid]
            if (node.parent_id is not None and topology.nodes[node.parent_id].node_type in RADIO_NODES
                    and str(node.parent_id) != access_point and not _never_placed(topology, node)):
                apart[node_id] = HeardAt(access_point, latest.bssid, latest.frame_at, latest.listening_since, latest.listener)
        left = {node_id: (radio, at) for node_id, (radio, at, _band) in readings.left_radios.items()}
        away, agreed = self.agent_watch.wifi_away_delay(), len(weighed.agreed)
        placed = weighed.settle(named, heard, left, now, listening=listening, enough=int(limits[BURST_MIN_CLIENTS]),
                                window=limits[BURST_WINDOW_MINUTES] * 60, away=away)
        if len(weighed.agreed) != agreed:
            self.save_kept(300)
        for node_id in (*placed.heard, *placed.kept):
            readings.named_wifi[node_id] = readings.wifi[node_id]["named_wifi_parent_id"] = readings.observed_wifi.pop(node_id)
            readings.named_bands[node_id] = readings.wifi_bands.get(node_id, (None, None))
            # Nor does the BSSID its router gives tell its radio.
            readings.wifi[node_id]["radio_ap"] = None
        for node_id in placed.heard:
            # Placed with the frame of the address its router lists.
            readings.heard_frames[node_id], readings.heard_bssids[node_id] = compared[node_id], compared[node_id].bssid
        for node_id, known in placed.kept.items():
            # What another interface of the equipment is heard with says nothing of the one its router lists.
            readings.heard_frames.pop(node_id, None)
            readings.heard_bssids.pop(node_id, None)
            if self.last_radio.get(node_id, ("", 0.0))[0] != known[0]:
                # What its router said before it was doubted was no observation.
                self.last_radio[node_id] = known
        readings.overruled, readings.kept_wifi = placed.heard, frozenset(placed.kept)
        for node_id, access_point in weighed.declared_elsewhere(apart, now, away).items():
            info = readings.wifi[node_id]
            info["heard_wifi_parent_id"] = access_point
            if "ap_conflict" not in info["wifi_issues"]:
                info["wifi_issues"] = [*info["wifi_issues"], "ap_conflict"]
        self._tell_doubts(placed, named, readings, entities)

    def _tell_doubts(self, placed: Placed, named: Mapping[UUID, Named], readings: RefreshReadings, entities: Any) -> None:
        """What a router keeps naming wrongly, with the integration to reload, for the snapshot; each doubt and its end in the log."""
        for doubt in placed.doubts:
            if not doubt.lasting or not doubt.clients:
                continue
            platforms = {entry.platform for node_id, said in named.items() if (said.router, said.access_point) == (doubt.router, doubt.access_point)
                         and (entry := entities.async_get(readings.followed.get(node_id, self.topology.nodes[node_id]).router_tracker))}
            told: dict[str, Any] = {"router_id": doubt.router, "access_point_id": doubt.access_point, "clients": doubt.clients}
            if len(platforms) == 1:
                told["domain"] = domain = platforms.pop()
                # Where Home Assistant says that the faults of this integration are reported, whoever wrote it.
                issues = async_get_issue_tracker(self.hass, integration_domain=domain)
                if issues and issues.startswith("https://"):
                    told["issues_url"] = issues
            self.access_point_doubts.append(told)
        counts = len(placed.doubts), len(placed.heard), len(placed.kept)
        if counts[0] != self._doubts_told:
            (_LOGGER.warning if counts[0] > self._doubts_told else _LOGGER.info)(
                "Access points named by a router and contradicted by the Wi-Fi listeners: access_points=%d, "
                "clients_placed_as_heard=%d, clients_left_as_last_known=%d", *counts)
            self._doubts_told = counts[0]

    def _place_heard(self, node: Node, readings: RefreshReadings, latest: Heard) -> None:
        """Place a client a Wi-Fi listener hears with a declared BSSID under that access point.

        An estimate (``estimated_wifi_source: listener``): it gives way to a declared parent,
        to an access point a source names (the router or the client's own BSSID; one the frames
        prove wrong was set aside before, see ``_weigh_named_access_points``), and to a
        router that places the client on another network (a network the record declares, a
        router that reports the client, the network name it is seen on); it wins over the
        subnet, for the access point as for the network (a client whose last known address
        lies in one router's LAN, heard under an access point of another router, is on that
        other router's network), and, the deduction from the network name running afterwards,
        over that deduction. The band of
        the frame is the band when no source measures one. It is a reading of its own: a client
        already declared, or named by a source, under the access point the listener hears it
        with takes that band too, although the listener places nothing then.
        """
        if _never_placed(self.topology, node):
            return
        access_point = self.topology.declared_radios.radios.get(latest.bssid)
        if access_point is None:
            return
        known = str(node.parent_id) if node.parent_id else readings.observed_wifi.get(node.node_id)
        if known is not None:
            # The access point stands as declared or named; heard with one of its BSSIDs, the
            # client is on the band of that frame. Heard elsewhere, the listener says nothing here.
            if known == access_point:
                _heard_band(node, readings, latest)
            return
        router = serving_router(self.topology, UUID(access_point))
        placed = readings.network_routers.get(node.node_id)
        # A network that only the address suggests gives way to what is heard now.
        estimated = node.node_id in readings.estimated_networks
        if node.assigned_router_id and router != node.assigned_router_id:
            return
        if placed and router and placed != str(router) and not estimated:
            return
        readings.estimated_wifi[node.node_id] = access_point
        readings.listener_wifi.add(node.node_id)
        if router and (not placed or estimated):
            readings.network_routers[node.node_id] = str(router)
            readings.estimated_networks.discard(node.node_id)
        _heard_band(node, readings, latest)

    def _follow_present_trackers(self, entities: Any, now: float) -> dict[UUID, Node]:
        """The equipment to read through another tracker of its router than the declared one, as records.

        A phone that changes its MAC address has one tracker per address in its router's
        integration, and is connected with one of them. While the declared tracker does not
        see it, the tracker of the same integration entry, among those of its attached reports,
        that sees it now says where it is: its access point, its band, its link. The declared
        one is read as soon as it sees the client again, and the record itself does not change.
        """
        found: dict[UUID, Node] = {}
        for node in self.topology.nodes.values():
            if not node.router_tracker or self._seen_by(node, node.router_tracker, now) is not None:
                continue
            # A tracker its integration took out, for an address the client gave up, still names that integration.
            declared = entities.async_get(node.router_tracker)
            taken = self.source_states.withdrawn.trackers.get(node.router_tracker)
            source = declared.config_entry_id if declared is not None else taken.entry_id if taken else None
            if source is None or not (reported := self._reported_trackers(node)):
                continue
            seen = [(state.last_changed, tracker) for tracker in reported if tracker != node.router_tracker
                    and (entry := entities.async_get(tracker)) is not None and entry.config_entry_id == source
                    and not entry.disabled_by and (state := self._seen_by(node, tracker, now)) is not None]
            if seen:
                # Two of them at once: the address the client came with last.
                found[node.node_id] = replace(node, router_tracker=max(seen)[1])
        if len(found) != self._followed_told:
            self._followed_told = len(found)
            _LOGGER.debug("Clients read through the tracker of another of their addresses: clients=%d", len(found))
        return found

    def _seen_by(self, node: Node, tracker: str, now: float) -> State | None:
        """What a tracker says of a client it sees now, or None when it does not."""
        state = self.source_states.get(tracker)
        return state if state is not None and state.state == "home" and not observation_issue(state, now, node.network_max_age) else None

    def attached_trackers(self, node: Node) -> tuple[str, ...]:
        """The trackers that say the presence of a record beside its own: a record with a presence entity reads none."""
        return () if node.state_entity else self._reported_trackers(node)

    def _reported_trackers(self, node: Node) -> tuple[str, ...]:
        """The trackers of the record's attached reports, as the last address reading found them.

        A tracker another record declares as its own is that record's.
        """
        monitor = getattr(self, "address_monitor", None)
        if monitor is None:
            return ()
        found = monitor.nodes.get(str(node.node_id), {}).get("trackers", ())
        if self._tracker_owners[0] is not self.topology:
            self._tracker_owners = (self.topology, {
                tracker: other.node_id for other in self.topology.nodes.values()
                for tracker in (other.router_tracker, other.inventory_tracker) if tracker})
        owners = self._tracker_owners[1]
        return tuple(tracker for tracker in found if isinstance(tracker, str) and owners.get(tracker, node.node_id) == node.node_id)

    def _date_sighting(self, node_id: UUID, observation: Observation | None, trackers: Collection[Mapping[str, Any]]) -> None:
        """Keep when a tracker of the network last saw an equipment known through its trackers alone.

        A position (GPS) says nothing of the network. The time that matters is that of the departure:
        it is written soon, while the readings before it are grouped.
        """
        if observation is not None and observation.reachable:
            if any(item.get("decides") and item["kind"] != "gps" for item in trackers):
                self.last_seen[node_id] = max(observation.observed_at, self.last_seen.get(node_id, 0))
                self._in_sight.add(node_id)
                self.save_kept(GROUPED_WRITE_SECONDS)
        elif node_id in self._in_sight:
            self._in_sight.discard(node_id)
            self.save_kept(300)

    def _read_presence(self, node: Node, readings: RefreshReadings, entities: Any, now: float,
                       observation: Any, diagnostics: dict[str, Any]) -> None:
        """Read the trackers of one equipment, and what its optional inventory entities publish."""
        tracker_observation, trackers = read_trackers(node, self.source_states, entities, now, self.attached_trackers(node),
                                                      self.agent_watch.presence(node))
        if trackers:
            diagnostics["trackers"] = trackers
        if not node.state_entity:
            self._date_sighting(node.node_id, tracker_observation, trackers)
            if silent := tracker_silence(trackers, self.source_states.started_at):
                # A record known through its trackers alone is without news because they are.
                if (seen := self.last_seen.get(node.node_id)) is not None:
                    silent["seen_at"] = seen
                diagnostics["presence"] = silent
        if tracker_observation:
            readings.observations.append(tracker_observation)
            if (tracker_observation.reachable and tracker_observation.entity_id and node.link != "wired"
                    and not readings.wifi_bands.get(node.node_id, (None,))[0]):
                state = self.source_states.get(tracker_observation.entity_id)
                if band := client_band(state, now, node.network_max_age, tracker_connector(entities, tracker_observation.entity_id)):
                    readings.wifi_bands[node.node_id] = (band, "tracker")
        if node.inventory_entities:
            ap_id = readings.observed_wifi.get(node.node_id) or (
                readings.estimated_wifi.get(node.node_id) if node.node_id in readings.overruled else readings.wifi[node.node_id]["radio_ap"])
            ap = self.topology.nodes.get(UUID(ap_id)) if ap_id else None
            present = bool(ap or (tracker_observation and tracker_observation.reachable) or (
                observation and observation.reachable and not observation.service
            ))
            readings.inventory_values[node.node_id] = {
                "band": readings.wifi_bands.get(node.node_id, (None, None))[0],
                "access_point": ap.name if ap else None,
                # Absent once a source says so: the router that reports the client away, or its own
                # host reachability. Without either, nothing is known.
                "presence": True if present else False if (
                    (tracker_observation is not None and tracker_observation.reachable is False)
                    or (observation is not None and observation.reachable is False and not observation.service)) else None,
            }

    def read_reachability(self, node: Node, entities: Any, same_tree: bool, now: float) -> tuple[Observation | None, dict[str, Any]]:
        """Whether the host of an equipment answers, by its presence entity, and why that is not known otherwise."""
        age = self.supervision[CONNECTIVITY_DEFAULT_AGE]
        observation, diagnostic = read_connectivity(node, self.source_states, entities, self.observer_id, same_tree, now, age)
        if not node.state_entity and (pinged := self.agent_watch.ping(node)):
            # An agent chosen to follow the equipment stands for the presence entity it does not have.
            observation, said = read_agent_ping(node, pinged, node.node_id in self.last_answer, now, age)
            diagnostic = said or diagnostic
        return observation, diagnostic

    def _read_node(self, node: Node, readings: RefreshReadings, entities: Any, now: float, observer_root: UUID | None) -> None:
        """Read one equipment's connectivity, presence, power and traffic sources."""
        sources = readings.sources
        observation, connectivity_diagnostic = self.read_reachability(node, entities, observer_root == self.topology.roots[node.node_id], now)
        if (observation is not None and observation.reachable and not observation.service
                and observation.observed_at > self.last_answer.get(node.node_id, 0)):
            self.last_answer[node.node_id] = observation.observed_at
            self.save_kept(GROUPED_WRITE_SECONDS)
        diagnostics: dict[str, Any] = {"connectivity": connectivity_diagnostic}
        self._read_presence(node, readings, entities, now, observation, diagnostics)
        readings.node_sources[node.node_id] = diagnostics
        readings.services[node.node_id] = read_services(node, self.source_states, entities, now, self.supervision[CONNECTIVITY_DEFAULT_AGE])
        if observation is not None:
            readings.observations.append(observation)
        if sources is not None:
            sources[f"{connectivity_diagnostic.get('provider', 'none')}_{connectivity_diagnostic['quality']}"] += 1
            if scope := connectivity_diagnostic.get("scope"):
                sources[f"scope_{scope}"] += 1
        if self.still_switched_off(node.node_id, observation):
            readings.powered_off.add(node.node_id)
        if node.power_switch:
            power = self.source_states.get(node.power_switch)
            switch_quality = power_switch_quality(power)
            if switch_says_off(power, self.resumed_at):
                readings.powered_off.add(node.node_id)
                readings.cut_off.add(node.node_id)
            diagnostics["power_switch"] = switch_quality
            if sources is not None:
                sources[f"power_switch_{switch_quality}"] += 1
        if node.power_sensor:
            watts, quality = measurement(self.source_states.get(node.power_sensor), "power", now, 300)
            diagnostics["power"] = quality
            if watts is not None:
                readings.node_power[node.node_id] = watts
            if sources is not None:
                sources[f"power_{quality}"] += 1
        if node.traffic_sensor:
            if node.parent_id is None:
                diagnostics["traffic"] = "no_parent"
            else:
                rate, quality = measurement(self.source_states.get(node.traffic_sensor), "traffic", now, 300)
                diagnostics["traffic"] = quality
                if rate is not None:
                    readings.node_traffic[node.node_id] = rate
            if sources is not None:
                sources[f"traffic_{diagnostics['traffic']}"] += 1
        self._read_link(readings.followed.get(node.node_id, node), readings, entities, now)

    def _read_link(self, node: Node, readings: RefreshReadings, entities: Any, now: float) -> None:
        """Read what Home Assistant holds about the equipment's link: signal, negotiated rates, response time."""
        if not (node.router_tracker or node.device_id or node.state_entity):
            return
        key = node.node_id, node.router_tracker
        if (sources := self._link_sources.get(key)) is None:
            sources = self._link_sources[key] = link_sources(node, entities, readings.devices)
        if not (node.router_tracker or sources.signal_sensors or sources.response_entity):
            # Nothing can hold a reading of this link: most wired equipment stop here.
            return
        if not (link := read_link_from(node, self.source_states, sources, now, self.thresholds)):
            return
        readings.link_quality[node.node_id] = link
        if readings.sources is not None:
            readings.sources["link_signal"] += "signal_dbm" in link
            readings.sources["link_rate"] += "rate_down_mbps" in link or "rate_up_mbps" in link
            readings.sources["link_response"] += "response_ms" in link

    def _trace_sources(self, readings: RefreshReadings) -> None:
        """Log the observation source counts when they differ from the previous refresh."""
        if readings.sources is None:
            return
        band_counts = dict(Counter(band for band, _ in readings.wifi_bands.values() if band is not None))
        observation_summary = (dict(readings.sources), len(readings.powered_off), band_counts)
        if observation_summary != self.observation_summary:
            self.observation_summary = observation_summary
            _LOGGER.debug("Observation sources changed: counts=%s, power_off_signals=%d, client_bands_ghz=%s",
                          *observation_summary)

    def _trace_placement(self, readings: RefreshReadings) -> None:
        """Log how many clients two placement decisions concern, when the counts change.

        The decisions: a client its tracker no longer reports stays on the network of the
        router declared for that tracker, and a client without a declared link that the
        router sees on a cable is offered no access point.
        """
        placement_summary = (readings.kept_on_router, self._wired_without_candidate)
        if placement_summary != self.placement_summary:
            self.placement_summary = placement_summary
            _LOGGER.debug("Placement decisions changed: absent_clients_kept_on_router_network=%d, "
                          "wired_clients_without_access_point_candidate=%d", *placement_summary)
