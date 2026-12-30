"""The Wi-Fi steps of a supervision refresh.

What the declared radios and ports add to the readings of one refresh, the access point
each client was last seen on, and the changes of a client's band, medium or access point
told to the Journal. Mixed into the runtime class, which owns the state these steps read.
"""

from __future__ import annotations

import logging
from collections import Counter
from collections.abc import Mapping
from typing import TYPE_CHECKING, Any
from uuid import UUID

from homeassistant.core import HomeAssistant, State
from homeassistant.util import dt as dt_util

from ..connectors import connector
from ..model.attachment import serving_router
from ..model.declared_radios import RADIO_NODES
from ..model.declared_radios import bssid as parse_mac
from ..model.freshness import observation_issue
from ..model.link_detection import DECLARED_LINKS, INFRASTRUCTURE_ROLES, current_link
from ..model.models import Node
from ..model.ports import path_rates, port_facts
from ..model.refresh_readings import RefreshReadings, compact
from ..model.thresholds import ATTACHMENT_DAILY_LINES, ATTACHMENT_STABLE_MINUTES, BURST_WINDOW_MINUTES, LAST_RADIO_DAYS
from ..model.topology import Topology
from ..model.uplinks import Uplinks
from ..sources.access_points import Naming, questions_left, unknown_access_points
from ..sources.listeners import LISTENER_SOURCE
from ..sources.network_sources import client_band, named_access_point, tracker_connector
from ..sources.provider_settings import SourceStates
from ..sources.registry import names_by_mac
from ..sources.wifi import tracker_medium
from ..sources.wifi_networks import (
    deduced_access_point,
    deduced_band,
    link_facts,
    link_radio_place,
    network_issues,
    radio_findings,
)
from ..storage.journal import record_change
from ..storage.store_writes import GROUPED_WRITE_SECONDS
from .attachment_changes import AttachmentTracker
from .radio_changes import CHANNEL, RadioChangeTracker, declared_subjects, radio_readings
from .radio_loads import RadioLoads

# How many answers of the declared radios are kept for one topology before starting over:
# several per client of the largest tree, so that readings that keep changing cannot grow it without end.
DEDUCTION_MEMO_SIZE = 8192

_LOGGER = logging.getLogger(__name__)


def _heard_address(heard: Mapping[str, float], state: State | None) -> float | None:
    """When a Wi-Fi listener last heard the address a router tracker follows, if it did."""
    written = state.attributes.get("mac") if state is not None else None
    address = parse_mac(written) if isinstance(written, str) else None
    return heard.get(address) if address is not None else None


class WifiRefresh:
    """The Wi-Fi steps of a supervision refresh. Mixed into the runtime class."""

    _attachments_topology: Any
    _candidate_memo: dict[tuple[str, str | None], dict[str, list[str]]]
    _deductions: tuple[Any, dict[tuple[Any, ...], Any]]
    _links_saved_at: float
    _last_radio_saved: dict[UUID, float]
    _path_cache: tuple[Any, Any, dict[UUID, dict[str, Any]]]
    _port_facts: tuple[Any, dict[UUID, dict[str, Any]], dict[UUID, list[str]]]
    _radio_trees: tuple[Any, dict[str | None, list[Node]]]
    _ap_questions_told: Counter[str]
    access_points_left: frozenset[tuple[str, str]]
    attachments: AttachmentTracker
    radio_changes: RadioChangeTracker
    radio_loads: RadioLoads
    uplinks: Uplinks
    _radio_changes_topology: Any
    entry_id: str
    hass: HomeAssistant
    last_link: dict[UUID, tuple[str, float, float | None]]
    last_radio: dict[UUID, tuple[str, float]]
    _radio_heard: set[UUID]
    radio_seen: dict[UUID, tuple[str, float]]
    _radio_seen_saved_at: float
    link_unknown_since: dict[UUID, float]
    paused_since: float | None
    source_states: SourceStates
    thresholds: dict[str, float]
    topology: Topology

    if TYPE_CHECKING:
        # Defined by the runtime class this is mixed into.
        def save_kept(self, delay: float) -> None: ...
        def _seen_by(self, node: Node, tracker: str, now: float) -> State | None: ...
        def _reported_trackers(self, node: Node) -> tuple[str, ...]: ...

    def _deduce_from_networks(self, readings: RefreshReadings) -> None:
        """Complete the clients from the radios their access points declare, and the reverse.

        A client seen on a network name that a single access point broadcasts hangs from it;
        a name broadcast on a single band gives the band; the radio gives the Wi-Fi standard
        and the declared capacity. A measured band or name the access point does not declare
        is reported. The BSSIDs the clients report are compared with the declared radios.
        """
        topology = self.topology
        memo = self._candidate_memo
        # What the declared radios say depends on the declarations and on a few values many
        # clients share (their router, their network name, their access point, their band):
        # each answer is computed once for a topology, not once per client and per refresh.
        if self._deductions[0] is not topology or len(self._deductions[1]) > DEDUCTION_MEMO_SIZE:
            self._deductions = (topology, {})
        known = self._deductions[1]
        key: tuple[Any, ...]
        clients = []
        for node in topology.nodes.values():
            info = readings.wifi[node.node_id]
            if node.link == "wired" or node.node_type in RADIO_NODES or topology.children[node.node_id]:
                continue
            router = readings.network_routers.get(node.node_id)
            named = readings.observed_wifi.get(node.node_id)
            ssid = info.get("observed_ssid")
            if (not (node.parent_id or node.is_root) and router and not named and node.node_id not in readings.estimated_wifi
                    and ssid and not (node.link == "unknown" and info.get("reported_medium") == "wired")):
                # The clients here are not radios, so the answer depends on the router and the name alone.
                if (key := ("access_point", router, ssid)) not in known:
                    known[key] = deduced_access_point(topology, node, router, info, memo)
                if deduced := known[key]:
                    readings.estimated_wifi[node.node_id] = deduced
                    readings.deduced_wifi.add(node.node_id)
            parent = topology.nodes.get(node.parent_id) if node.parent_id else None
            access_point = named or readings.estimated_wifi.get(node.node_id) or (
                str(parent.node_id) if parent is not None and parent.node_type in RADIO_NODES else None)
            if not (ssid or access_point):
                # Neither a network name nor an access point: the declared radios say nothing of this client.
                continue
            band, _ = readings.wifi_bands.get(node.node_id, (None, None))
            if (key := ("issues", access_point, ssid, band)) not in known:
                known[key] = network_issues(topology, access_point, ssid, band)
            if issues := known[key]:
                info["wifi_issues"] = [*info["wifi_issues"], *issues]
            if band is None:
                if (key := ("band", ssid, access_point, router)) not in known:
                    known[key] = deduced_band(topology, ssid, access_point, router, self._tree_radios(topology))
                if (found := known[key]) is not None:
                    band = found
                    readings.wifi_bands[node.node_id] = (found, "ssid")
            # A BSSID its router gives says nothing while the frames prove that router wrong.
            bssid = info.get("observed_bssid") if node.node_id not in readings.named_wifi else None
            # Without a BSSID of its own, the one a Wi-Fi listener hears the client with tells
            # the radio, when it belongs to the access point the client is under.
            heard = readings.heard_bssids.get(node.node_id)
            radio_bssid = bssid or (heard if heard and topology.declared_radios.radios.get(heard) == access_point else None)
            if (key := ("radio", access_point, radio_bssid, band)) not in known:
                standard, rate = link_facts(topology, access_point, radio_bssid, band)
                known[key] = compact({"wifi_standard": standard, "wifi_rate_mbps": rate,
                                      "wifi_radio_index": link_radio_place(topology, access_point, radio_bssid)})
            if link := known[key]:
                # Each client gets its own copy: the published rows are compared and changed apart.
                readings.wifi_links[node.node_id] = dict(link)
            if ssid and bssid:
                measured = band if readings.wifi_bands.get(node.node_id, (None, None))[1] != "ssid" else None
                # The access point a router names for the client attributes its BSSID; one
                # the BSSID itself designated says nothing more about it.
                clients.append({"node_id": str(node.node_id), "ssid": ssid, "bssid": info["observed_bssid"], "band": measured,
                                "access_point": named if named and not info.get("radio_ap") else None,
                                "entity": info["wifi_evidence"].get("bssid", {}).get("entity")})
        readings.radio_fills, readings.radio_proposals = radio_findings(topology, clients)

    def _name_access_points(self, readings: RefreshReadings, entities: Any, now: float) -> None:
        """Find the access points the routers name for their clients while no record answers to them.

        The names an integration gives its own equipment are read only once such an access
        point is found: a tree whose names all match asks the registries for nothing.
        """
        topology, namings = self.topology, []
        for declared in topology.nodes.values():
            node = readings.followed.get(declared.node_id, declared)
            if not node.router_tracker or not node.tracker_router_id:
                continue
            state = self.source_states.get(node.router_tracker)
            if state is None or state.state != "home" or observation_issue(state, now, node.network_max_age):
                continue
            entry = entities.async_get(node.router_tracker)
            source = connector(entry.platform if entry else None)
            if named := named_access_point(source, state.attributes, entry, readings.devices):
                namings.append(Naming(node, str(node.tracker_router_id), source, entry.config_entry_id, named))
        radios = topology.declared_radios.radios
        heard = {node_id: radio for node_id, bssid in readings.heard_bssids.items() if (radio := radios.get(bssid))}
        readings.ap_fills, readings.ap_questions = unknown_access_points(
            topology, namings, lambda entry_id: names_by_mac(self.hass, entry_id), heard)
        readings.unknown_aps = {UUID(node_id): question.get("label") or question["reported"]
                                for question in readings.ap_questions for node_id in question["node_ids"]}
        told = Counter(question["state"] for question in questions_left(readings.ap_questions, self.access_points_left))
        if told != self._ap_questions_told:
            self._ap_questions_told = told
            _LOGGER.debug("Access points no record answers to: to_ask=%d, certain=%d, left=%d, clients=%d",
                          told["ask"], told["certain"], told["left"], len(readings.unknown_aps))

    def _tree_radios(self, topology: Topology) -> dict[str | None, list[Node]]:
        """The radio equipment of each router's tree, found once for each topology."""
        if self._radio_trees[0] is not topology:
            self._radio_trees = (topology, {})
        return self._radio_trees[1]

    def _read_ports(self, readings: RefreshReadings) -> None:
        """Add what the declared ports say: the ports of each switch, their contradictions, the capacity of each path."""
        topology = self.topology
        if self._port_facts[0] is not topology:
            # The declarations only change with the topology: they are read once for each.
            self._port_facts = (topology, *port_facts(topology))
            _LOGGER.debug("Declared ports read: switches=%d, flagged_records=%d",
                          len(self._port_facts[1]), len(self._port_facts[2]))
        _, readings.ports, issues = self._port_facts
        for key, found in issues.items():
            if key in readings.wifi:
                readings.wifi[key]["wifi_issues"] = [*readings.wifi[key]["wifi_issues"], *found]
        rates = {key: link["wifi_rate_mbps"] for key, link in readings.wifi_links.items() if link.get("wifi_rate_mbps")}
        parents = {**readings.estimated_wifi, **readings.observed_wifi}
        # A path changes with the tree, with where a reading places a client, or with the
        # declared rate of its radio: the capacities are computed again only then.
        cableless = frozenset(self.uplinks.lost())
        if self._path_cache[0] is not topology or self._path_cache[1] != (parents, rates, cableless):
            self._path_cache = (topology, (parents, rates, cableless), path_rates(topology, parents, rates, cableless))
        readings.path_rates = self._path_cache[2]

    def _set_aside_bridged_wired(self, readings: RefreshReadings, now: float, entities: Any) -> None:
        """Read a router's cable report for a Wi-Fi interface as a client seen through a bridge.

        A MAC address belongs to one interface: the address its router tracker described on a
        radio (the tracker's own band, BSSID or network name, or the router listing it among its
        Wi-Fi clients) is a Wi-Fi interface and never comes on a cable. Only what that tracker
        says counts: another tracker or a sensor of the same record may describe another
        interface of the equipment (a laptop's Wi-Fi beside its dock). When the router reports it wired, it
        sees it through a bridge: an access point on a cable whose clients it has not learnt
        yet (a mesh access point the client just roamed to), or one outside its mesh. Within
        ``last_radio_days`` of the last radio reading of the same router tracker, such a report
        is read as Wi-Fi with its access point unknown: the Journal tells no change of medium,
        the detected link stays Wi-Fi with the band last read, and no contradiction is flagged.
        The raw report stays in the record's evidence, marked ``bridged``. An address never
        described by a radio reading keeps the medium its router reports.

        A Wi-Fi listener that heard the tracker's own MAC address with a declared BSSID is
        such a reading too, and the only one there is for the clients of an access point
        outside the router's mesh: the router never says anything but a cable of them.

        Runs after every equipment was read and before anything uses the reported medium.
        The store is written when a client is first described by a radio, or changes tracker,
        and once an hour for the times of the others.
        """
        keep, changed, set_aside = self.thresholds[LAST_RADIO_DAYS] * 86400, False, 0
        for declared in self.topology.nodes.values():
            node = readings.followed.get(declared.node_id, declared)
            node_id, tracker = node.node_id, node.router_tracker
            if (not tracker or node.link == "wired" or node.is_root or node.node_type in INFRASTRUCTURE_ROLES
                    or self.topology.children[node_id]):
                continue
            info = readings.wifi[node_id]
            medium, evidence = info.get("reported_medium"), info.get("wifi_evidence", {})
            on_radio = (medium == "wifi"
                        or any((item := evidence.get(key)) and item.get("entity") == tracker for key in ("ssid", "bssid"))
                        or client_band(self.source_states.get(tracker), now, node.network_max_age, tracker_connector(entities, tracker)) is not None)
            described = now if on_radio else _heard_address(readings.radio_macs.get(node_id, {}), self.source_states.get(tracker))
            if described is not None:
                previous = self.radio_seen.get(node_id)
                changed |= previous is None or previous[0] != tracker
                if previous is None or previous[0] != tracker or described > previous[1]:
                    self.radio_seen[node_id] = (tracker, described)
            seen = self.radio_seen.get(node_id)
            if medium == "wired" and seen is not None and seen[0] == tracker and now - seen[1] < keep:
                info["reported_medium"] = "wifi"
                info["bridged_wired"] = True
                info["wifi_issues"] = [issue for issue in info["wifi_issues"] if issue != "reported_wired"]
                if link := info["wifi_evidence"].get("link"):
                    info["wifi_evidence"]["link"] = {**link, "bridged": True}
                set_aside += 1
        if changed or (self.radio_seen and now - self._radio_seen_saved_at >= 3600):
            self._radio_seen_saved_at = now
            self.save_kept(300)
        if set_aside:
            _LOGGER.debug("Cable reports read as seen through a bridge: clients=%d", set_aside)

    def _remember_radios(self, readings: RefreshReadings, now: float) -> None:
        """Keep each client's last observed access point, and offer it when nothing places it now.

        A client whose BSSID sensor goes unavailable while it sleeps or is switched off would
        otherwise fall back to "access point unknown". The remembered access point is shown as
        the last one known, with its time, never as a current observation; it is set aside when
        the router places the client on another network, and after thirty days.

        The access point a Wi-Fi listener hears a client with is kept the same way. While it is
        heard its time follows the refresh; once it is not, the listener gives the time of the
        last frame, which replaces it.

        Nothing is offered either for an access point that is now declared below the equipment:
        the two would hang from each other, and no view can draw that.

        Nothing is offered for a client a reading places now, whether a source names its access
        point or a listener hears it: that reading is the current one, and a last known access
        point dated from the refresh would give its row another time at every refresh, each one a
        revision that says nothing new.
        """
        # The time is kept exact in memory, so the record dates the last observation to the
        # refresh; the store is written when an access point changes, or hourly otherwise.
        changed = False
        for node_id, (ap, at, _band) in readings.left_radios.items():
            previous = self.last_radio.get(node_id)
            if previous is None or at > previous[1] or node_id in self._radio_heard:
                self.last_radio[node_id] = (ap, at)
                changed |= previous is None or previous[0] != ap
            self._radio_heard.discard(node_id)
        placed = {node_id: readings.estimated_wifi[node_id] for node_id in readings.listener_wifi if node_id in readings.estimated_wifi}
        self._radio_heard.update(placed)
        self._radio_heard.difference_update(readings.observed_wifi)
        for node_id, ap in {**placed, **readings.observed_wifi}.items():
            previous = self.last_radio.get(node_id)
            self.last_radio[node_id] = (ap, now)
            if previous is None or previous[0] != ap or now - self._last_radio_saved.get(node_id, 0.0) >= 3600:
                self._last_radio_saved[node_id] = now
                changed = True
        if changed:
            _LOGGER.debug("Last observed access points updated: clients=%d", len(self.last_radio))
            self.save_kept(300)
        for node_id, (ap, at) in self.last_radio.items():
            node = self.topology.nodes.get(node_id)
            access_point = UUID(ap)
            if (node is None or node_id in readings.observed_wifi or node_id in placed or node.parent_id or node.is_root
                    or node.link == "wired" or access_point not in self.topology.nodes or now - at >= self.thresholds[LAST_RADIO_DAYS] * 86400):
                continue
            if self.topology.roots[access_point] == node_id:
                # Attached below the equipment since it was last seen with it: each would hang from the other.
                continue
            router = readings.network_routers.get(node_id)
            if router and str(serving_router(self.topology, access_point)) != router:
                continue
            readings.last_wifi[node_id] = (ap, at)

    def _detect_links(self, readings: RefreshReadings, now: float) -> None:
        """Detect the link of each equipment that declares none, and remember it while it is away.

        The link the readings show now is kept with its time; without a current reading the
        last one stands, as the last known link, for as long as the last access point does
        (``last_radio_days``). An equipment no source has ever described is dated from the
        first refresh that knows nothing of its link, so Administration can ask about it.
        The store is written when a link appears, changes or is lost, and once an hour for
        the times of the links still read. A link declared by the administrator ends the
        wait of an equipment nothing described: if the declaration is withdrawn later, the
        wait starts again from that refresh.
        """
        topology, changed = self.topology, False
        keep = self.thresholds[LAST_RADIO_DAYS] * 86400
        for node in topology.nodes.values():
            node_id = node.node_id
            if (node.link in DECLARED_LINKS or node.is_root or node.node_type in INFRASTRUCTURE_ROLES
                    or topology.children[node_id]):
                changed |= self.link_unknown_since.pop(node_id, None) is not None
                continue
            band = readings.wifi_bands.get(node_id, (None, None))[0]
            found = current_link(readings.wifi[node_id], band,
                                 readings.observed_wifi.get(node_id) or readings.estimated_wifi.get(node_id))
            if found is not None:
                link, source = found
                previous = self.last_link.get(node_id)
                # The band of a Wi-Fi link is remembered with it, the last one read while none is read now.
                band = band if link == "wifi" and band is not None else previous[2] if previous and link == "wifi" == previous[0] else None
                # Seen through a bridge while no radio describes it now: the link is the last one a
                # radio described, kept and published with the time of that reading, so that it
                # lasts last_radio_days from the reading and not from the cable reports.
                bridged = self.radio_seen.get(node_id) if source == "router" and readings.wifi[node_id].get("bridged_wired") else None
                self.last_link[node_id] = (link, bridged[1] if bridged else now, band)
                changed |= previous is None or previous[0] != link or previous[2] != band
                if bridged:
                    readings.detected_links[node_id] = ("wifi", "last_known", bridged[1], band)
                else:
                    readings.detected_links[node_id] = (link, source, None, None)
            else:
                kept = self.last_link.get(node_id)
                if (left := readings.left_radios.get(node_id)) is not None and (kept is None or left[1] > kept[1]):
                    # A Wi-Fi listener heard it since its link was last read: it was on Wi-Fi then.
                    changed |= kept is None or (kept[0], kept[2]) != ("wifi", left[2])
                    kept = self.last_link[node_id] = ("wifi", left[1], left[2])
                if kept is not None and now - kept[1] < keep:
                    readings.detected_links[node_id] = (kept[0], "last_known", kept[1], kept[2])
            if node_id in readings.detected_links:
                changed |= self.link_unknown_since.pop(node_id, None) is not None
            elif node_id not in self.link_unknown_since:
                self.link_unknown_since[node_id] = now
                changed = True
        # The times of the links still read are written once an hour for every equipment at once.
        if not changed and self.last_link and now - self._links_saved_at >= 3600:
            changed = True
        if changed:
            self._links_saved_at = now
            _LOGGER.debug("Detected links updated: detected=%d, unknown=%d",
                          len(readings.detected_links), len(self.link_unknown_since))
            self.save_kept(300)

    def _track_attachments(self, readings: RefreshReadings, now: float) -> None:
        """Tell the Journal when a client's band, medium or router-named access point changes and holds.

        Changes one router reported for many of its clients at about the same moment are told
        as one event of that router, with its start and its end, and none of its clients is
        told unless it leaves the event for another value (see ``attachment_changes``).
        """
        if self.paused_since is not None:
            return
        kinds = {"band": "band_changed", "medium": "medium_changed", "access_point": "ap_named_changed"}
        confirmed = []
        for declared in self.topology.nodes.values():
            node = readings.followed.get(declared.node_id, declared)
            if node.node_type in {"router", "gateway", "switch", "access_point"} or self.topology.children[node.node_id]:
                continue
            # What the router says, whatever a listener changes to it: the Journal tells the sources.
            ap_id = readings.named_wifi.get(node.node_id) or readings.observed_wifi.get(node.node_id)
            ap = self.topology.nodes.get(UUID(ap_id)) if ap_id and not node.bssid_entity else None
            info = readings.wifi[node.node_id]
            # A cable report set aside says nothing of the medium: it neither starts nor ends a change.
            medium = info.get("reported_medium") if node.router_tracker and not info.get("bridged_wired") else None
            band = (readings.named_bands.get(node.node_id) or readings.wifi_bands.get(node.node_id, (None, None)))[0]
            values = {"band": band, "medium": medium,
                      "access_point": ap.name if ap else None}
            source = readings.network_routers.get(node.node_id) if node.router_tracker else None
            # The router answers about this client, present or not: a reading it no longer gives has ended.
            tracker = self.source_states.get(node.router_tracker) if node.router_tracker else None
            answered = tracker is not None and tracker.state in ("home", "not_home")
            for name, value in values.items():
                if (change := self.attachments.observe(node.node_id, name, value, now, source, answered)) is not None:
                    confirmed.append(change)
        bursts, single = self.attachments.settle(confirmed, now)
        for burst in bursts:
            router = self.topology.nodes.get(UUID(burst.source))
            _LOGGER.info("Wi-Fi attachment burst of one source started: field=%s, clients=%d", burst.field, burst.total)
            # The router is the subject of the line: its clients' trackers are not listed.
            record_change(self.hass, self.entry_id, "clients_reassigned", key=burst.source, name=router.name if router else "",
                          sources=[], node=burst.source, after=burst.after, field=burst.field, count=burst.total,
                          facts={"burst": burst.burst_id})
        for burst in self.attachments.progress(now):
            router = self.topology.nodes.get(UUID(burst.source))
            _LOGGER.info("Wi-Fi attachment burst of one source ended: field=%s, clients=%d, returned=%d, moved=%d",
                         burst.field, burst.total, burst.count("returned"), burst.count("moved"))
            record_change(self.hass, self.entry_id, "clients_reassigned_ended", key=str(burst.source),
                          name=router.name if router else "", sources=[], node=str(burst.source) if router else None,
                          after=burst.after, field=burst.field, count=burst.total, occurred_at=burst.ended,
                          facts={"burst": burst.burst_id, "started": burst.started,
                                 "returned": burst.count("returned"), "moved": burst.count("moved")})
        for change in single:
            if (client := readings.followed.get(change.node) or self.topology.nodes.get(change.node)) is None or not self.attachments.tell(change.node, now):
                continue
            _LOGGER.debug("Wi-Fi attachment change held: field=%s", change.field)
            record_change(self.hass, self.entry_id, kinds[change.field], key=str(client.node_id), name=client.name,
                          sources=[client.router_tracker] if client.router_tracker else [], node=str(client.node_id),
                          before=change.before, after=change.after)
        if self._attachments_topology is not self.topology:
            # Devices only leave with the topology: the held values are sorted once for each.
            self._attachments_topology = self.topology
            self.attachments.forget(self.topology.nodes)
        if self.attachments.dirty:
            self.attachments.dirty = False
            self.save_kept(300)

    def _track_uplinks(self, readings: RefreshReadings, entities: Any, now: float) -> None:
        """Tell the Journal when an access point goes on by Wi-Fi without its cable, then when the cable is back.

        Its router says how it is connected, through the tracker declared on the record or, when it
        declares none, through one its Home Assistant device or its reports bring. Once that router
        has seen the cable, its loss is told here, and no longer as a contradiction between the
        declaration and the router.
        """
        cabled = [node for node in self.topology.nodes.values()
                  if node.node_type in RADIO_NODES and node.parent_id and node.importance != "ignored"
                  and (node.link == "wired" or node.link not in DECLARED_LINKS and node.backhaul == "wired")]
        self.uplinks.keep({node.node_id for node in cabled})
        for node in cabled:
            info = readings.wifi[node.node_id]
            tracker, medium = self._uplink_reading(node, info, entities, now)
            if node.node_id in self.uplinks.known:
                info["wifi_issues"] = [issue for issue in info["wifi_issues"] if issue != "medium_difference"]
            if self.paused_since is not None:
                # What had begun to change before the pause starts again from the resume.
                self.uplinks.candidate.pop(node.node_id, None)
                continue
            if (change := self.uplinks.observe(node.node_id, medium, now, self.thresholds[ATTACHMENT_STABLE_MINUTES] * 60)) is None:
                continue
            _LOGGER.info("Cable of an access point %s", "lost: it goes on by Wi-Fi" if change.lost else "found again")
            record_change(self.hass, self.entry_id, "uplink_lost" if change.lost else "uplink_restored", key=str(node.node_id), name=node.name,
                          sources=[tracker] if tracker else [], node=str(node.node_id), device=node.device_id,
                          before="wired" if change.lost else "wifi", after="wifi" if change.lost else "wired", occurred_at=change.at,
                          facts=None if change.since is None else {"since": change.since})
        if self.uplinks.dirty:
            self.uplinks.dirty = False
            self.save_kept(1)

    def _uplink_reading(self, node: Node, info: Mapping[str, Any], entities: Any, now: float) -> tuple[str | None, str | None]:
        """How a router says an access point is connected now, and the tracker that says so.

        A record that names its router's tracker listens to no other: another router further up
        sees the access point through a cable whatever it is on.
        """
        if node.router_tracker:
            return node.router_tracker, info.get("reported_medium")
        for tracker in (node.inventory_tracker, *self._reported_trackers(node)):
            if tracker and (state := self._seen_by(node, tracker, now)) is not None and (
                    medium := tracker_medium(state, tracker_connector(entities, tracker))):
                return tracker, medium
        return None, None

    def _radio_nodes(self) -> list[Node]:
        """The equipment that declare radios, in the order of the topology."""
        return [node for node in self.topology.nodes.values() if node.node_type in RADIO_NODES and node.wifi_radios]

    def _track_radios(self, readings: RefreshReadings, now: float) -> None:
        """Tell the Journal when a declared radio changes channel, or a declared network its protection, and holds.

        The Wi-Fi listeners hear both in the beacons. The first value heard is a starting
        point, a new one counts once it has held the stable time of the Wi-Fi changes, and the
        equipment that make the same change together (the radios of a mesh that move to
        another channel) are told on one line, which names the first and counts the others.
        Like the other Wi-Fi changes, a line is dated from the moment it is told.
        Nothing is told while supervision is paused or the listeners' source is off.

        A radio that keeps changing channel never holds one: every change heard is counted on its
        local day, and the Journal gives such a radio one line a day (see ``RadioChangeTracker.moves``).
        """
        if self.paused_since is not None:
            return
        self.radio_loads.observe(readings.heard_radios, now)
        tracker = self.radio_changes
        if self._radio_changes_topology is not self.topology:
            # Radios and networks only leave with the topology: the values held are sorted once for each.
            self._radio_changes_topology = self.topology
            tracker.forget(declared_subjects(self._radio_nodes()))
        day = dt_util.as_local(dt_util.utc_from_timestamp(now)).date().isoformat()
        tracker.observe(radio_readings(self._radio_nodes(), readings.heard_radios), now, day)
        limits = self.thresholds
        for change in tracker.settle(now, limits[ATTACHMENT_STABLE_MINUTES] * 60, limits[BURST_WINDOW_MINUTES] * 60):
            members = [(node, place) for node_id, place in change.members
                       if (node := self.topology.nodes.get(UUID(node_id))) is not None]
            # The equipment that carries the others is named first: a router before its access points.
            members.sort(key=lambda item: (item[0].node_type not in {"gateway", "router"}, item[0].name.casefold()))
            if not members or not tracker.tell(str(members[0][0].node_id), now, limits[ATTACHMENT_DAILY_LINES]):
                continue
            first, place = members[0]
            facts: dict[str, Any] = {"others": [node.name for node, _ in members[1:]]} if len(members) > 1 else {}
            if change.field == CHANNEL:
                facts["band_ghz"] = change.label
                if place and len(members) == 1:
                    facts["index"] = place
            else:
                facts["ssid"] = change.label
            _LOGGER.info("Radio announcement change held: field=%s, equipment=%d", change.field, len(members))
            record_change(self.hass, self.entry_id, "radio_channel_changed" if change.field == CHANNEL else "network_security_changed",
                          key=str(first.node_id), name=first.name, sources=[LISTENER_SOURCE], node=str(first.node_id),
                          before=change.before, after=change.after, field=change.field, count=len(members), facts=facts)
        if tracker.dirty:
            tracker.dirty = False
            self.save_kept(300)
        if tracker.counted:
            # Counts alone wait for the grouped write, like the reading times: a radio that keeps changing
            # channel does not write the store at each change.
            tracker.counted = False
            _LOGGER.debug("Radio channel change counted for its day: radios_counted_today=%d", len(tracker.moves.get(day, ())))
            self.save_kept(GROUPED_WRITE_SECONDS)
