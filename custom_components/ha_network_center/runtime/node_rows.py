"""The row the snapshot publishes for each equipment.

One row gathers what the refresh decided (state, cause, placement) and what the
declarations and the address readings add. Mixed into the runtime class, which owns the
state a row is read from.
"""

from __future__ import annotations

from collections.abc import Mapping
from ipaddress import IPv4Address, IPv4Network
from typing import TYPE_CHECKING, Any
from uuid import UUID

from homeassistant.core import HomeAssistant, callback

from ..alerts.absence_alerts import Absence
from ..model.attachment import NETWORK_OWNERS, access_point_candidates
from ..model.declared_radios import RADIO_NODES, reported_names
from ..model.health import ANSWERS_THROUGH_CHILDREN
from ..model.link_detection import detected_payload
from ..model.models import Node
from ..model.radios import radio_payload
from ..model.refresh_readings import compact
from ..model.thresholds import LINK_UNKNOWN_DAYS, RADIO_LOADED_PERCENT
from ..model.topology import Topology
from ..model.uplinks import Uplinks
from ..probes.names import named_by_mac
from ..sources.icons import equipment_icon
from ..sources.link_quality import LinkSources
from ..sources.organization import organization
from ..sources.provider_settings import SourceStates
from .agent_watch import AgentWatch
from .node_entities import NodeEntities
from .radio_changes import radio_load

# Evidence fields served per equipment by get_node rather than published in every snapshot.
EVIDENCE_FIELDS = ("wifi_evidence", "wifi_diagnostics")


class NodeRows:
    """The row the snapshot publishes for each equipment. Mixed into the runtime class."""

    _candidate_memo: dict[tuple[str, str | None], dict[str, list[str]]]
    _deduced_wifi: set[UUID]
    _listener_wifi: set[UUID]
    _heard_radios: dict[str, dict[str, Any]]
    _wifi_capabilities: dict[UUID, dict[str, Any]]
    _detected_links: dict[UUID, tuple[str, str, float | None, float | None]]
    _link_sources: dict[tuple[UUID, str | None], LinkSources]
    # Clients left where they were last known while their router is doubted.
    _kept_wifi: frozenset[UUID]
    _organizations: dict[UUID, dict[str, Any]]
    _path_rates: dict[UUID, dict[str, Any]]
    _ports: dict[UUID, dict[str, Any]]
    _wifi_links: dict[UUID, dict[str, Any]]
    _wired_without_candidate: int
    absences: dict[UUID, Absence]
    address_monitor: Any
    agent_watch: AgentWatch
    assigned: dict[str, tuple[str, str]]
    uplinks: Uplinks
    branches: dict[UUID, Any]
    hass: HomeAssistant
    health: dict[UUID, Any]
    identity_profiles: Mapping[str, Mapping[str, str]]
    last_answer: dict[UUID, float]
    link_quality: dict[UUID, dict[str, Any]]
    link_unknown_since: dict[UUID, float]
    maintenance: dict[UUID, float | None]
    node_entities: NodeEntities
    node_power: dict[UUID, Any]
    observer_id: UUID | None
    _unknown_aps: dict[UUID, str]
    _unseen: tuple[Any, frozenset[UUID]]
    source_states: SourceStates
    switched_off: dict[UUID, float]
    thresholds: dict[str, float]
    topology: Topology

    if TYPE_CHECKING:
        # Defined by the runtime class this is mixed into.
        def alert_payload(self, node: Node) -> dict[str, Any]: ...

    def _node_payload(self, node: Node, entities: Any, now: float, wifi: dict[UUID, dict[str, Any]], wifi_bands: dict[UUID, tuple[Any, Any]], observed_wifi: dict[UUID, str], network_routers: dict[Any, str],
                      estimated_wifi: dict[Any, str], node_traffic: dict[UUID, float],
                      last_wifi: Mapping[UUID, tuple[str, float]], services: Mapping[UUID, list[dict[str, Any]]]) -> dict[str, Any]:
        """Describe one equipment for the frontend from the readings of the current refresh."""
        health = self.health[node.node_id]
        return {
            "node_id": str(node.node_id), "name": node.name, "node_type": node.node_type,
            "parent_id": str(node.parent_id) if node.parent_id else None,
            "wifi_band_ghz": wifi_bands.get(node.node_id, (None, None))[0],
            "wifi_band_source": wifi_bands.get(node.node_id, (None, None))[1],
            "observed_wifi_parent_id": observed_wifi.get(node.node_id),
            "last_wifi_parent_id": last_wifi[node.node_id][0] if node.node_id in last_wifi else None,
            "last_wifi_at": last_wifi[node.node_id][1] if node.node_id in last_wifi else None,
            "access_point_unknown": node.access_point_unknown,
            # What the router calls the access point of a client, when no record answers to that name.
            **({"unknown_access_point": self._unknown_aps[node.node_id]} if node.node_id in self._unknown_aps else {}),
            **self._link_payload(node, health.own == "online", now),
            **self._candidate_payload(node, observed_wifi, estimated_wifi, network_routers.get(node.node_id),
                                      wifi[node.node_id]),
            **{key: value for key, value in wifi[node.node_id].items() if key not in EVIDENCE_FIELDS},
            "network_router_id": network_routers.get(node.node_id),
            "estimated_wifi_parent_id": estimated_wifi.get(node.node_id),
            **self._radio_payload(node, estimated_wifi),
            **self._declared_payload(node),
            "organization": self._organization(node),
            "is_root": node.is_root, "icon": equipment_icon(node, entities),
            # Its router has seen it on Wi-Fi since then, in place of the cable it is declared on and was seen on.
            **({"uplink_lost_at": lost_at} if (lost_at := self.uplinks.known.get(node.node_id)) else {}),
            "link": node.link, "speed_mbps": node.speed_mbps, "family": node.family, "ip": str(node.ip) if node.ip else None,
            **self._address_payload(node, health.own == "online", network_routers.get(node.node_id)),
            "last_checkin": health.last_checkin,
            "checkin_due": (health.last_checkin + node.expected_checkin_interval + node.checkin_tolerance
                            if health.last_checkin is not None else None),
            **({"absence": self.absences[node.node_id].snapshot()} if node.node_id in self.absences else {}),
            **self.alert_payload(node),
            "own_status": health.own,
            "effective_status": health.effective,
            "confidence": health.confidence,
            "source": health.source,
            "reason": health.reason,
            "services": services[node.node_id],
            "maintenance": node.node_id in self.maintenance,
            "maintenance_until": self.maintenance.get(node.node_id),
            "switched_off": node.node_id in self.switched_off,
            "switched_off_since": self.switched_off.get(node.node_id),
            # Published only while the equipment does not answer, so routine answers stay quiet.
            "last_answer": self.last_answer.get(node.node_id) if health.own != "online" else None,
            "maintenance_inherited": health.maintenance_inherited,
            "power_watts": self.node_power.get(node.node_id),
            "traffic_mbps": node_traffic.get(node.node_id),
            "branch": self.branches[node.node_id].payload() if node.node_id in self.branches else None,
            "setup": node_setup(node, bool(self.topology.children[node.node_id])),
        }

    def _radio_payload(self, node: Node, estimated_wifi: Mapping[Any, str]) -> dict[str, Any]:
        """The declared radios of a radio equipment, or what its access point's radios say of a client."""
        if node.node_type in RADIO_NODES:
            return compact({"wifi_radios": radio_payload(node.wifi_radios) or None, "mesh_role": node.mesh_role,
                            "reported_ap_names": reported_names(node.reported_ap_name),
                            "backhaul": node.backhaul, "heard_radios": self._radios_heard(node) or None})
        link = (self._wifi_links and self._wifi_links.get(node.node_id)) or {}
        # What the device said it can do when it asked to join, as a Wi-Fi listener heard it.
        if self._wifi_capabilities and (said := self._wifi_capabilities.get(node.node_id)):
            link = {**link, "wifi_capabilities": dict(said)}
        if not estimated_wifi or node.node_id not in estimated_wifi:
            return link
        # How an estimated access point was found: a listener that hears the client with one of
        # its BSSIDs, the client's network name, or its subnet.
        source = ("listener" if node.node_id in self._listener_wifi
                  else "ssid" if node.node_id in self._deduced_wifi else "subnet")
        return {"estimated_wifi_source": source, **link}

    def _radios_heard(self, node: Node) -> list[dict[str, Any]]:
        """What the listeners hear of the declared BSSIDs of a radio equipment, in BSSID order.

        The load a radio announces comes with whether its channel counts as loaded, from the
        threshold in force.
        """
        if not self._heard_radios:
            return []
        declared = {network.bssid for radio in node.wifi_radios for network in radio.networks if network.bssid}
        loaded = self.thresholds[RADIO_LOADED_PERCENT]
        return [{**{key: value for key, value in facts.items() if key not in ("stations", "utilization")},
                 **radio_load(facts, loaded)}
                for bssid in sorted(declared) if (facts := self._heard_radios.get(bssid)) is not None]

    def _link_payload(self, node: Node, online: bool, now: float) -> dict[str, Any]:
        """The link detected for an equipment that declares none, and whether to ask how it is linked.

        An equipment that answers while no source has told its link for ``link_unknown_days``
        is to specify (``link_to_specify``), unless the administrator accepted that nobody knows
        (``link_unknown``) or it hangs from a switch, which can only be a cable.
        """
        found = detected_payload(self._detected_links.get(node.node_id))
        if node.link_unknown:
            found["link_unknown"] = True
        since = self.link_unknown_since.get(node.node_id)
        parent = self.topology.nodes.get(node.parent_id) if node.parent_id else None
        if (online and since is not None and not found and (parent is None or parent.node_type != "switch")
                and now - since >= self.thresholds[LINK_UNKNOWN_DAYS] * 86400):
            found["link_to_specify"] = True
        return found

    def _declared_payload(self, node: Node) -> dict[str, Any]:
        """What the declarations and the link readings add to an equipment, each only when it has something to say."""
        # Asked for every equipment at every refresh: a reading nobody has is not looked up for each.
        found: dict[str, Any] = {}
        # The router whose network alone the record is declared on: a window sends it back with a
        # change of attachment, which is refused when another window changed it meanwhile.
        if node.assigned_router_id is not None:
            found["assigned_router_id"] = str(node.assigned_router_id)
        if self._ports and (ports := self._ports.get(node.node_id)):
            found["ports"] = ports
        if node.parent_port is not None:
            found["parent_port"] = node.parent_port
        if self._path_rates and (rate := self._path_rates.get(node.node_id)):
            found["path_rate"] = rate
        if self.link_quality and (link := self.link_quality.get(node.node_id)):
            found["link_quality"] = link
        return found

    def _router_above(self, node: Node | None) -> Node | None:
        """The nearest router or gateway declared above an equipment."""
        while node is not None and node.parent_id:
            node = self.topology.nodes.get(node.parent_id)
            if node is not None and node.node_type in NETWORK_OWNERS:
                return node
        return None

    def _unseen_routers(self) -> frozenset[UUID]:
        """The routers and gateways whose network Home Assistant is not attached to, once its own networks are known.

        The network of a router is the LANs it declares, else the one of its address. The one
        the observer sits behind, or is, is never out of sight, whatever address its record
        holds. Read once for a tree and the networks of the host.
        """
        networks = self.address_monitor.networks if self.address_monitor else ()
        # An agent on the network of a router reads the addresses there.
        reached = tuple(sorted(self.agent_watch.routers_elsewhere()))
        read_for = (self.topology, networks, self.observer_id, reached)
        if self._unseen[0] != read_for:
            observer = self.topology.nodes.get(self.observer_id) if self.observer_id else None
            own = observer if observer is not None and observer.node_type in NETWORK_OWNERS else self._router_above(observer)
            found = set()
            for node in self.topology.nodes.values() if networks else ():
                if node.node_type in NETWORK_OWNERS and node is not own and str(node.node_id) not in reached:
                    lans = [IPv4Network(value) for value in node.lan_subnets.split()] or ([IPv4Network(node.ip)] if node.ip else [])
                    if lans and not any(lan.overlaps(network) for lan in lans for network in networks):
                        found.add(node.node_id)
            self._unseen = (read_for, frozenset(found))
        return self._unseen[1]

    def _unseen_router(self, node: Node, router: str | None) -> str | None:
        """The router whose network holds an equipment, when Home Assistant is not on that network.

        No reading and no sweep can find an address there: the equipment is not asked for one.
        A router stands on two networks: nothing is said of it.
        """
        if node.node_type in NETWORK_OWNERS or not (unseen := self._unseen_routers()):
            return None
        above = None if router else self._router_above(node)
        owner = UUID(router) if router else above.node_id if above else None
        return str(owner) if owner in unseen else None

    def _address_payload(self, node: Node, online: bool, router: str | None = None) -> dict[str, Any]:
        """The addresses and hardware identity of one equipment, as the panel shows them.

        `ip_source` names where the address comes from: a source that observed it, or
        `manual` for an address no source has given. `address_missing` lists what an
        equipment that answers still lacks (`mac`, `ip`), unless it is declared without
        an address. An IP address nothing here can read, on the network of a router that Home
        Assistant is not attached to (`ip_off_link`, that router), is not lacking. A manufacturer
        or model typed by an administrator wins over the reported one.
        """
        key = str(node.node_id)
        seen = self.address_monitor.nodes.get(key, {}) if self.address_monitor else {}
        ip = str(node.ip) if node.ip else None
        typed = self.identity_profiles.get(key, {})
        identity = {}
        for name in ("manufacturer", "model"):
            reported = seen.get(name) if isinstance(seen.get(name), dict) else None
            if typed.get(name):
                identity[name], identity[name + "_source"] = typed[name], "manual"
            elif reported:
                identity[name], identity[name + "_source"] = reported["value"], reported["source"]
        unseen = None if ip or node.unmanaged else self._unseen_router(node, router)
        missing = [] if node.unmanaged or not online else [
            field for field, value in (("mac", node.mac_addresses), ("ip", ip or unseen)) if not value]
        # An address outside the networks Home Assistant is attached to is routed: no source
        # here can read the MAC address behind it, which has to be typed.
        networks = self.address_monitor.networks if self.address_monitor else ()
        off_link = bool("mac" in missing and ip and networks and not any(IPv4Address(ip) in network for network in networks) and not self.agent_watch.reads(ip))
        # A host name a source reports always wins over a name the identification probes obtained
        # (mDNS, NetBIOS, then SNMP), and those over the name the reverse DNS probe obtained.
        probed: dict[str, Any] = seen["probe_name"] if isinstance(seen.get("probe_name"), dict) else {}
        hostname = seen.get("hostname") or probed.get("value") or seen.get("reverse_name")
        # Where the integration of the router gives its reservations, they say it rather than the record.
        assigned, read_by = self.assigned.get(key, (node.ip_assignment, None))
        origin = None if seen.get("hostname") else probed.get("source") if probed.get("value") else "reverse_dns"
        return compact({
            "mac_addresses": list(node.mac_addresses),
            "ip_source": (seen.get("ip_source") if seen.get("ip") == ip else "manual") if ip else None,
            "unmanaged": node.unmanaged,
            "ip_assignment": assigned if assigned != "dynamic" else None,
            "ip_assignment_source": read_by if assigned == "reserved" else None,
            "address_missing": missing,
            "mac_off_link": off_link,
            "ip_off_link": unseen,
            "identity": identity or None,
            # Offered as a name while the equipment still carries its MAC address as one.
            "suggested_name": hostname if hostname and named_by_mac(node.name) and hostname != node.name else None,
            "suggested_name_source": origin if hostname and named_by_mac(node.name) else None,
            "snmp_description": seen.get("snmp_description"),
        })

    def _organization(self, node: Node) -> dict[str, Any]:
        """The equipment's organisation for the snapshot, without the fields left empty."""
        if (known := self._organizations.get(node.node_id)) is None:
            known = self._organizations[node.node_id] = compact(organization(self.hass, node, self.node_entities.entry_id))
        return known

    @callback
    def forget_organizations(self, _event: Any = None) -> None:
        """A registry changed: names, areas and labels are read again at the next refresh."""
        self._organizations.clear()
        self._link_sources.clear()

    def _candidate_payload(self, node: Node, observed_wifi: Mapping[UUID, str], estimated_wifi: Mapping[Any, str],
                           router: str | None, wifi: Mapping[str, Any]) -> dict[str, Any]:
        """Access points that may serve a Wi-Fi client known only on its router's network.

        Candidates are the radios of that router's tree; when the client's network name is
        known, the radios that declare other names are set aside and listed apart. Published
        only for clients the placement dialog can ask about: not for one whose router names the
        wrong access point, which its integration has to say again.
        """
        if (node.parent_id or node.is_root or node.link == "wired" or not router or node.node_id in observed_wifi
                or node.node_id in estimated_wifi or self.topology.children[node.node_id] or node.node_id in self._kept_wifi):
            return {}
        # A client without a declared link that the router sees on a cable is to place under a
        # switch or the router: no access point is proposed for it.
        if node.link == "unknown" and wifi.get("reported_medium") == "wired":
            self._wired_without_candidate += 1
            return {}
        return access_point_candidates(self.topology, node, router, wifi, self._candidate_memo)


def node_setup(node: Node, carries: bool = False) -> dict[str, Any]:
    """Summarize how an equipment is configured, for the Administration equipment table.

    `tracking` is the inventory policy (supervise, observe or ignore); `presence` names the
    kind of host reachability source; the other fields are the record's own settings.
    A switch or an access point that `carries` other records and has no source of its own is
    read through them, unless it is strict: such a record only takes the source imposed on it.
    """
    tracking = "ignore" if node.inventory_hidden else "observe" if node.importance == "ignored" else "supervise"
    presence = (node.state_source.value if node.state_source is not None
                else "entity" if node.state_entity else "tracker" if node.router_tracker or node.inventory_tracker
                else "internal_ping" if node.ip
                else "children" if carries and not node.strict and node.node_type in ANSWERS_THROUGH_CHILDREN else "none")
    # Settings left at their default are omitted: the snapshot carries every record, and the
    # panel reads an absent field as its default (no services, not critical, no own delay).
    return {"tracking": tracking, "presence": presence, **compact({
        "services": len(node.service_entities),
        "critical": node.importance == "critical",
        "absence_alert_minutes": node.absence_alert_minutes if node.individual_delay else None,
        "intermittent": node.sleepy or node.expected_checkin_interval is not None,
        "grace_period": node.grace_period,
        "area_id": node.area_id,
    })}
