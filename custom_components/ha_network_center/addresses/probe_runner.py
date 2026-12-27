"""Run the identification probes at each address reading and keep what they obtained.

The questions themselves live in ``identity_probes``; this module chooses whom to ask, keeps
the answers per device across restarts, publishes what each probe does, and lends the
answers to the address monitor (the identity and the proposed name of a record) and to the
inventory (the proposal of a device that is not configured).

Questions waiting for their answer are cancelled when the integration unloads, so a reload
or a stop of Home Assistant never waits for them.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable, Iterable, Mapping, Sequence
from ipaddress import IPv4Address, IPv4Network
from typing import TYPE_CHECKING, Any, TypeVar

from ..agents.findings import newest
from ..const import PROBE_OPTIONS
from ..inventory.network_inventory import NETWORK
from ..model.equipment_edits import tracking
from ..model.finite import is_finite
from ..model.probe_schedule import due, interval_hours, start_hour
from ..probes.asking import ask_all
from ..probes.dns_names import mdns_name
from ..probes.netbios import netbios_name
from ..probes.networks import is_private
from ..probes.snmp import SnmpReader
from .address_readings import IDENTITY_FIELDS, followed_addresses, reported_hostname
from .identity_probes import FORGET_SECONDS, PROBES, proposed_name

if TYPE_CHECKING:
    from homeassistant.config_entries import ConfigEntry
    from homeassistant.core import HomeAssistant

_LOGGER = logging.getLogger(__name__)
_T = TypeVar("_T")


def probe_key(macs: Sequence[str]) -> str | None:
    """The key the probe results of a device are kept under: its first MAC address.

    A device known by its address alone is not asked: another device can take that address
    from the DHCP server, and would then inherit what the probes obtained from the first one.
    """
    return "mac:" + min(macs) if macs else None


def _timestamp(value: Any) -> bool:
    """A time as the probes store it: a finite number of seconds."""
    return is_finite(value)


def _restored(key: Any, entry: Any) -> dict[str, Any] | None:
    """One device as the store holds it, kept only when every time and address in it can be read.

    A store written by an earlier version (devices keyed by their address) or damaged by hand
    is dropped device by device instead of failing the address reading.
    """
    if not isinstance(key, str) or not key.startswith("mac:") or not isinstance(entry, dict):
        return None
    if not _timestamp(entry.get("seen")) or not isinstance(entry.get("ip"), str):
        return None
    kept: dict[str, Any] = {"ip": entry["ip"], "seen": entry["seen"]}
    for probe in PROBES:
        result = entry.get(probe)
        if isinstance(result, dict) and _timestamp(result.get("at")) and isinstance(result.get("ip"), str):
            kept[probe] = result
    return kept


def _counts(value: Any) -> dict[str, float] | None:
    """The counts of a probe's last questions as the store holds them, or None when they cannot be read."""
    if not isinstance(value, dict) or not all(_timestamp(value.get(field)) for field in ("asked", "answered", "at")):
        return None
    return {"asked": int(value["asked"]), "answered": int(value["answered"]), "at": float(value["at"])}


class Interruptible:
    """Questions on the network that an unload cancels instead of waiting for them."""

    closed = False
    questions: asyncio.Future[Any] | None = None

    async def interruptible(self, work: Awaitable[_T], default: _T) -> _T:
        """Await ``work``; once the owner is closed, a cancelled question gives ``default`` instead of an error.

        A cancellation that comes from outside (Home Assistant stopping the reading itself)
        is passed on unchanged.
        """
        task = asyncio.ensure_future(work)
        self.questions = task
        try:
            return await task
        except asyncio.CancelledError:
            current = asyncio.current_task()
            # A cancelled gather ends with a CancelledError of its own, not as cancelled: the owner
            # being closed while the reading itself is not cancelled tells that the unload did it.
            if self.closed and not (current is not None and current.cancelling()):
                return default
            raise
        finally:
            self.questions = None

    def interrupt(self) -> None:
        """Mark the owner closed and cancel the questions in flight."""
        self.closed = True
        if self.questions is not None and not self.questions.done():
            self.questions.cancel()


class ProbeRunner(Interruptible):
    """The identification probes of one configuration entry."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry, publish: Callable[[dict[str, dict[str, Any]]], None]) -> None:
        self.hass = hass
        self.entry = entry
        self.publish_status = publish
        # Per device (``probe_key``, its first MAC address): the address asked, when the device was last seen, and what
        # each probe obtained, with the time and the address of its question.
        self.results: dict[str, dict[str, Any]] = {}
        # What each probe does, and the counts of its last questions, published only when it changes.
        self.status: dict[str, dict[str, Any]] = {probe: {"state": "off"} for probe in PROBES}
        # The counts of each probe's last questions and when they were asked, kept across restarts.
        self.counts: dict[str, dict[str, float]] = {}
        # The devices each probe asked in the reading in progress, and how many answered: counted per day.
        self.asked_now: dict[str, tuple[int, int]] = {}
        # When an administrator asked every device to be asked once more: the address monitor clears it once
        # neither the probes nor reverse DNS find a device left to ask.
        self.forced_at: float | None = None
        # The names a device announced differently from the last time, until the address monitor
        # tells them in the Journal: (probe key, probe, former name, new name).
        self.changes: list[tuple[str, str, str, str]] = []
        # Whether this reading found devices to ask: an interrogation an administrator asked ends once none is left.
        self.waiting = False
        self.snmp = SnmpReader()

    def restore(self, data: Any, status: Any = None) -> None:
        """Read back the results per device and, apart, the counts of the last questions and a pending interrogation."""
        if isinstance(data, dict):
            restored = {key: entry for key, value in data.items() if (entry := _restored(key, value)) is not None}
            if len(restored) != len(data):
                _LOGGER.debug("Identification probe results set aside at restore: dropped=%d", len(data) - len(restored))
            self.results = restored
        if isinstance(status, dict):
            counts = status.get("counts")
            if isinstance(counts, dict):
                self.counts = {probe: found for probe in PROBES if (found := _counts(counts.get(probe))) is not None}
            if _timestamp(status.get("forced_at")):
                self.forced_at = float(status["forced_at"])

    def stored_status(self) -> dict[str, Any]:
        """What the store keeps besides the results: the counts of the last questions and a pending interrogation."""
        return {"counts": self.counts, "forced_at": self.forced_at}

    def force(self, now: float) -> None:
        """Ask every known device once more, even one already asked in this cycle."""
        self.forced_at = now

    def enabled(self) -> list[str]:
        return [probe for probe in PROBES if self.entry.options.get(PROBE_OPTIONS[probe])]

    def close(self) -> None:
        """Cancel the questions in flight and release the SNMP engine, at unload."""
        self.interrupt()
        self.snmp.close()

    @staticmethod
    def address(row: Mapping[str, Any], record: Mapping[str, Any] | None, networks: Sequence[IPv4Network],
                followed: Mapping[str, tuple[str, int, list[str]]]) -> str | None:
        """The address a probe may ask for a device: private, observed now, on a network the host is attached to.

        A configured equipment is asked at the address this reading follows for it, and only
        when a network reading (a router's client list, a lease, a neighbour) gives it: never at
        an address typed by hand, stated by the device about itself, contested by another
        record, or left behind by a change the reading has not applied yet. Another device is
        asked at an address a network reading gave.
        """
        if record is not None:
            follow = followed.get(record["node_id"])
            candidates = [follow[0]] if follow is not None and follow[1] == NETWORK else []
        else:
            candidates = [ip for ip in row.get("ips", ()) if row.get("ip_rank", {}).get(ip, NETWORK) == NETWORK]
        for ip in candidates:
            # An address of another network, which an agent found, names another device here.
            if ip not in row.get("ip_sites", {}) and is_private(ip) and any(IPv4Address(ip) in network for network in networks):
                return ip
        return None

    def targets(self, rows: Sequence[Mapping[str, Any]], records: Mapping[str, Mapping[str, Any]],
                networks: Sequence[IPv4Network], enabled: Sequence[str], now: float) -> dict[str, list[tuple[str, str]]]:
        """The devices each probe asks in this reading: every known device not yet asked in its cycle.

        Every device the readings know, configured or not, is asked once per cycle by each
        probe turned on (see ``probe_schedule``), at an address a network reading gives now;
        an ignored device is never asked. What a device announces is kept whatever its record
        already says: the name is proposed only where the record is still named by its MAC
        address, and SNMP fills only what no more precise source gives.
        """
        found: dict[str, list[tuple[str, str]]] = {probe: [] for probe in enabled}
        followed = followed_addresses(rows, records)
        hours, hour = interval_hours(self.entry.options), start_hour(self.entry.options)
        claimed: set[str] = set()
        for row in rows:
            record = records.get(row.get("node") or "")
            if row.get("policy") == "ignore" or (record is not None and tracking(record) == "ignore"):
                continue
            if not (key := probe_key(row.get("macs", ()))) or key in claimed or not (ip := self.address(row, record, networks, followed)):
                continue
            # Two rows can describe one device (a record and a report it lost): it is asked once.
            claimed.add(key)
            if (entry := self.results.get(key)) is not None:
                entry["seen"] = now
            for probe in enabled:
                # Once per cycle per device, whatever its address: a device that changes address
                # is not asked again before its cycle is over.
                asked = entry.get(probe) if entry is not None else None
                if not due(asked.get("at") if isinstance(asked, dict) else None, now, hours, hour, self.forced_at):
                    continue
                entry = self.results.setdefault(key, {})
                entry.update(ip=ip, seen=now)
                found[probe].append((key, ip))
        return found

    async def run(self, rows: Sequence[Mapping[str, Any]], networks: Sequence[IPv4Network], now: float) -> None:
        """Ask the devices for their name and identity, with the probes an administrator turned on.

        A probe turned off keeps nothing: its names are no longer proposed and its identity
        no longer fills a record (an identity already kept stays, as for any source that
        stops reporting); turned off, SNMP also releases its engine. A device not seen for
        30 days is forgotten.
        """
        enabled = self.enabled()
        self.asked_now, self.waiting = {}, False
        for key, entry in list(self.results.items()):
            for probe in PROBES:
                if probe not in enabled:
                    entry.pop(probe, None)
            if not any(probe in entry for probe in PROBES) or now - entry.get("seen", now) >= FORGET_SECONDS:
                del self.results[key]
        for probe in PROBES:
            if probe not in enabled:
                self.counts.pop(probe, None)
        if "snmp" not in enabled and self.snmp.engine is not None:
            self.snmp.close()
            _LOGGER.debug("SNMP engine released: the probe is off")
        if not enabled:
            self.publish({})
            return
        if not networks:
            # Without the host's networks no address can be shown to be on them: nothing is asked.
            self.publish({probe: ("unavailable", "networks") for probe in enabled})
            return
        records = {record["node_id"]: record for record in self.entry.data.get("nodes", [])}
        targets = self.targets(rows, records, networks, enabled, now)
        states = await self._ask(targets, now)
        if states is None:
            return
        self.waiting = any(targets.values())
        self.publish(states)

    async def ask_new(self, rows: Sequence[Mapping[str, Any]], networks: Sequence[IPv4Network], now: float) -> None:
        """Ask the devices a scan just found, before the next reading does, for the notification that tells them.

        The rules are those of a reading: the probes turned on only, a private address a
        network reading gave, once per cycle per device. The reading that follows does not
        ask them again.
        """
        self.asked_now = {}
        if not (enabled := self.enabled()) or not networks:
            return
        records = {record["node_id"]: record for record in self.entry.data.get("nodes", [])}
        targets = self.targets(rows, records, networks, enabled, now)
        if any(targets.values()) and (states := await self._ask(targets, now)) is not None:
            self.publish(states)

    async def _ask(self, targets: dict[str, list[tuple[str, str]]], now: float) -> dict[str, tuple[str, str | None]] | None:
        """Ask each probe's targets and keep the answers; the state of each probe, or None once an unload ended the questions."""
        states: dict[str, tuple[str, str | None]] = {probe: ("ok", None) for probe in targets}
        if targets.get("snmp"):
            try:
                await self.snmp.ready(self.hass.async_add_executor_job)
            except Exception as err:  # noqa: BLE001 - a library that cannot load leaves the other probes running
                _LOGGER.warning("SNMP probe unavailable: error=%s", type(err).__name__)
                states["snmp"] = ("unavailable", "library")
                targets["snmp"] = []
            # The engine is built outside the event loop, where an unload cannot interrupt it:
            # an unload that came meanwhile releases it and nothing is asked.
            if self.closed:
                self.snmp.close()
                _LOGGER.debug("Identification probes interrupted by the unload")
                return None
        askers: dict[str, Callable[[str], Awaitable[tuple[Any, bool]]]] = {
            "mdns": mdns_name, "netbios": netbios_name, "snmp": self.snmp.identity}
        asked = [probe for probe in targets if targets[probe]]
        results = await self.interruptible(
            asyncio.gather(*(ask_all(targets[probe], askers[probe]) for probe in asked)), None)
        if results is None:
            _LOGGER.debug("Identification probes interrupted by the unload")
            return None
        for probe, (found, answered) in zip(asked, results, strict=True):
            for key, value in found.items():
                self._keep(key, probe, value, now)
            self.asked_now[probe] = (len(found), answered)
            self.counts[probe] = {"asked": len(found), "answered": answered, "at": now}
            _LOGGER.info("Identification probe asked: probe=%s, devices=%d, answered=%d, waiting=%d",
                         probe, len(found), answered, len(targets[probe]) - len(found))
        return states

    def _keep(self, key: str, probe: str, value: Any, now: float) -> None:
        """Keep what one device answered one probe, and note a name it announces differently.

        A device that does not answer says nothing: what it announced before is kept, with the
        time of the question. A new name keeps the former one beside it until the device
        announces the same name again. A device removed while it was asked is forgotten: nothing
        of its answer is kept, and the answers of the others are.
        """
        if (entry := self.results.get(key)) is None:
            return
        stored = entry.get(probe)
        before: dict[str, Any] = stored if isinstance(stored, dict) else {}
        result: dict[str, Any] = {field: before[field] for field in ("name", "named_at", "previous", "changed_at",
                                                                     "manufacturer", "model", "description") if field in before}
        result.update(at=now, ip=entry["ip"])
        answer = dict(value) if isinstance(value, dict) else ({"name": value} if isinstance(value, str) and value else {})
        if answer:
            for field in ("manufacturer", "model", "description"):
                if isinstance(answer.get(field), str) and answer[field]:
                    result[field] = answer[field]
        name = answer.get("name")
        if isinstance(name, str) and name:
            old = result.get("name")
            if isinstance(old, str) and old and old != name:
                result.update(previous=old, changed_at=now)
                self.changes.append((key, probe, old, name))
            elif old == name:
                result.pop("previous", None)
                result.pop("changed_at", None)
            result.update(name=name, named_at=now)
        entry[probe] = result

    def publish(self, states: Mapping[str, tuple[str, str | None]]) -> None:
        """Publish what each probe does: its state, why it is unavailable, and the counts of its last questions."""
        status: dict[str, dict[str, Any]] = {}
        for probe in PROBES:
            state, reason = states.get(probe, ("off", None))
            item: dict[str, Any] = {"state": state}
            if reason:
                item["reason"] = reason
            if state == "ok" and probe in self.counts:
                item["asked"], item["answered"] = int(self.counts[probe]["asked"]), int(self.counts[probe]["answered"])
                item["at"] = self.counts[probe]["at"]
            status[probe] = item
        if status == self.status:
            return
        for probe in PROBES:
            if status[probe]["state"] != self.status[probe]["state"]:
                _LOGGER.log(logging.WARNING if status[probe]["state"] == "unavailable" else logging.INFO,
                            "Identification probe changed: probe=%s, state=%s", probe, status[probe]["state"])
        self.status = status
        self.publish_status(status)

    def results_for(self, macs: Sequence[str]) -> dict[str, Any]:
        """What a device announced, by its MAC addresses: to the probes, and to the agents that asked it or heard it."""
        key = probe_key(macs)
        own = self.results.get(key, {}) if key else {}
        watch = getattr(getattr(self.entry, "runtime_data", None), "agent_watch", None)
        told = watch.findings().announced(macs) if watch is not None else {}
        return newest(own, told) if told else own

    def forget(self, macs: Sequence[str]) -> bool:
        """Drop what the probes obtained for a removed device. Returns whether there was something."""
        return self.results.pop(probe_key(macs) or "", None) is not None

    def annotate(self, rows: Iterable[dict[str, Any]]) -> None:
        """Add to inventory rows what the probes obtained: a proposed name, and the manufacturer and model SNMP read.

        A manufacturer or model is added only where no source gives one, and a name only
        where no source reports a host name.
        """
        for row in rows:
            for source in (row, *row.get("reports", ())):
                results = self.results_for(source.get("macs", ()))
                if isinstance(snmp := results.get("snmp"), dict):
                    for field in IDENTITY_FIELDS:
                        if isinstance(snmp.get(field), str) and not any(
                                fact["field"] == field for fact in source.get("identity", ())):
                            source.setdefault("identity", []).append({"field": field, "value": snmp[field], "source": "snmp"})
                if reported_hostname(source) is None and (name := proposed_name(results)):
                    source["probe_name"] = {"value": name[0], "source": name[1]}


def announced_names(results: Mapping[str, Any]) -> list[dict[str, Any]]:
    """The names a device announced, one per probe in the order mDNS, NetBIOS, SNMP.

    Each gives its ``source`` (the probe), the ``name``, ``at`` (when it was last asked) and,
    while the device has not announced the same name again, ``previous`` and ``changed_at``.
    """
    found = []
    for probe in PROBES:
        result = results.get(probe)
        if isinstance(result, Mapping) and isinstance(name := result.get("name"), str) and name:
            item: dict[str, Any] = {"source": probe, "name": name, "at": result.get("at")}
            if isinstance(result.get("previous"), str) and _timestamp(result.get("changed_at")):
                item.update(previous=result["previous"], changed_at=result["changed_at"])
            found.append(item)
    return found
