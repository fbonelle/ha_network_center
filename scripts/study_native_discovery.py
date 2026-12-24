"""Test the native Core discovery stack on a dedicated internal Docker bridge."""

import asyncio
from ipaddress import ip_address
from pathlib import Path
import socket
from time import monotonic

from aiohttp import web
from homeassistant import loader
from homeassistant.bootstrap import async_from_config_dict
from homeassistant.components import ssdp, zeroconf
from homeassistant.core import HomeAssistant, callback
from zeroconf import DNSAddress, DNSOutgoing, DNSPointer, DNSService

from custom_components.ha_network_center.sources.network_info import mdns_services, ssdp_devices

SERVICE = "_lan-lab._tcp.local."
INSTANCE = "fixture." + SERVICE
UDN = "uuid:00000000-0000-0000-0000-000000000001"
USN = UDN + "::upnp:rootdevice"


def counters():
    """Count transmitted bytes and packets across the isolated namespace."""
    rows = [line.split(":")[1].split() for line in Path("/proc/net/dev").read_text().splitlines() if ":" in line]
    return tuple(sum(int(row[index]) for row in rows) for index in (8, 9))


def announce(sender, host, present):
    subtype = "alive" if present else "byebye"
    headers = [
        "NOTIFY * HTTP/1.1", "HOST: 239.255.255.250:1900", "NT: upnp:rootdevice",
        f"NTS: ssdp:{subtype}", f"USN: {USN}", f"LOCATION: http://{host}:19191/example.xml",
        "CACHE-CONTROL: max-age=60", "", "",
    ]
    sender.sendto("\r\n".join(headers).encode("ascii"), ("239.255.255.250", 1900))
    reply = DNSOutgoing(0x8400)
    reply.add_answer_at_time(DNSPointer(SERVICE, 12, 1, 60 if present else 0, INSTANCE), 0)
    ttl = 60 if present else 0
    reply.add_answer_at_time(DNSService(INSTANCE, 33, 1, ttl, 0, 0, 1234, "fixture.local."), 0)
    reply.add_answer_at_time(DNSAddress("fixture.local.", 1, 1, ttl, socket.inet_aton(host)), 0)
    for payload in reply.packets():
        sender.sendto(payload, ("224.0.0.251", 5353))


async def run():
    host = socket.gethostbyname(socket.gethostname())
    hass = HomeAssistant("/lab/config")
    loader.async_setup(hass)
    await async_from_config_dict({"ssdp": {}, "zeroconf": {}, "http": {"server_port":18123}}, hass)
    await hass.async_start()
    assert {"zeroconf", "ssdp"} <= hass.config.components
    shared = (await zeroconf.async_get_async_instance(hass)).zeroconf
    active = set()
    fetches = 0

    def has_service():
        return any(isinstance(record, DNSPointer) and record.alias == INSTANCE
                   and not record.is_expired(monotonic() * 1000)
                   for record in shared.cache.async_entries_with_name(SERVICE))

    @callback
    def observed(info, change):
        if change == ssdp.SsdpChange.BYEBYE:
            active.discard(info.ssdp_usn)
        else:
            active.add(info.ssdp_usn)

    async def description(request):
        nonlocal fetches
        fetches += 1
        return web.Response(content_type="text/xml", text=(
            '<root xmlns="urn:schemas-upnp-org:device-1-0"><specVersion><major>1</major><minor>0</minor>'
            '</specVersion><device><deviceType>urn:schemas-upnp-org:device:Basic:1</deviceType>'
            f'<friendlyName>Lab</friendlyName><manufacturer>Lab</manufacturer><modelName>Lab</modelName>'
            f'<UDN>{UDN}</UDN></device></root>'
        ))

    app = web.Application()
    app.router.add_get("/example.xml", description)
    runner = web.AppRunner(app)
    await runner.setup()
    await web.TCPSite(runner, host, 19191).start()
    unsubscribe = await ssdp.async_register_callback(hass, observed, {"USN": USN})
    try:
        assert not active and not has_service()
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sender:
            sender.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_IF, socket.inet_aton(host))
            for present in (True, False, True):
                announce(sender, host, present)
                async with asyncio.timeout(12):
                    while (USN in active) != present or has_service() != present:
                        await asyncio.sleep(.05)
                await asyncio.sleep(2)
                assert ("_lan-lab._tcp · 1234" in mdns_services(shared.cache, ip_address(host))) == present
                assert ("Basic" in await ssdp_devices(hass, ip_address(host))) == present
        start = counters()
        await asyncio.sleep(1)
        idle_end = counters()
        for _ in range(100):
            assert USN in active and has_service()
            await asyncio.sleep(.01)
        read_end = counters()
        for label, before, after in (("idle", start, idle_end), ("100 cache reads", idle_end, read_end)):
            print(f"{label}: {after[0]-before[0]} TX bytes, {after[1]-before[1]} TX packets")
        print(f"Lifecycle passed; HTTP device description requests: {fetches}")
    finally:
        unsubscribe()
        await runner.cleanup()
        await hass.async_stop()


if __name__ == "__main__":
    asyncio.run(run())
