"""The agent on a real network: the one check in which nothing is replaced by a double.

It builds a small network inside the kernel: a bridge, and a network namespace of its own for
each machine, with its MAC address, its IP address and the service it offers. The agent runs on
one of them as its image runs it, and is called over the direct connection as Network Center
calls it. What it finds is compared with who is there, and every frame it sends with what its
guide says it sends. Nothing leaves the machine this runs on.

It takes the right to make network namespaces: the Agent workflow runs it in the test image, with
``docker run --privileged``. It is no unit test, and its name keeps it out of their discovery.

    python tests/real_network.py
"""

from __future__ import annotations

import asyncio
import base64
import contextlib
import json
import os
import secrets
import signal
import socket
import ssl
import struct
import subprocess
import sys
import threading
import time
from collections.abc import Callable, Iterable
from ipaddress import IPv4Address, IPv4Network
from pathlib import Path
from typing import Any

import aiohttp
import dns.message
import dns.rrset
from pyasn1.codec.ber import decoder, encoder
from pyroute2 import NetNS, netns
from pysnmp.proto import api
from scapy.layers.dhcp import BOOTP, DHCP
from scapy.layers.inet import ICMP, IP, TCP, UDP
from scapy.layers.l2 import ARP, Ether
from zeroconf import ServiceInfo, Zeroconf

# The largest network a sweep covers.
NETWORK = IPv4Network("192.168.50.0/23")
# The one its machine joins while the agent runs.
JOINED = IPv4Network("192.168.60.0/24")
AGENT_ID, PORT = "02005e00aa01", 28473
FUNCTIONS = ["dhcp", "mdns", "names", "ping", "sweep", "upnp"]
# Every machine of the network, by the last number of its addresses; the phone has none until it arrives.
MACHINES = {"router": 1, "agent": 20, "printer": 30, "television": 31, "computer": 32, "switch": 33, "silent": 50, "center": 60, "phone": 40}
# The size of a receive buffer past the bound of the host (asm-generic/socket.h), which Python does not name.
SO_RCVBUFFORCE = 33
SERVICES = ("router", "printer", "television", "computer", "switch")


def space(machine: str) -> str:
    """The network namespace of a machine."""
    return f"hnc-{machine}"


def ip(machine: str, network: IPv4Network = NETWORK) -> str:
    """The IP address of a machine."""
    return str(network[MACHINES[machine]])


def mac(machine: str) -> str:
    """The MAC address of a machine."""
    return f"02:00:5e:50:00:{MACHINES[machine]:02x}"


# The network --------------------------------------------------------------------------------------


def remove() -> None:
    """Leave no namespace behind: the interfaces go with them."""
    for name in (space("bridge"), *(space(machine) for machine in MACHINES)):
        with contextlib.suppress(OSError):
            netns.remove(name)


def build() -> None:
    """Plug every machine into one bridge."""
    remove()
    with NetNS(space("bridge")) as bridge:
        bridge.link("add", ifname="bridge", kind="bridge")
        middle = bridge.link_lookup(ifname="bridge")[0]
        bridge.link("set", index=middle, state="up")
        for machine in MACHINES:
            with NetNS(space(machine)) as own:
                bridge.link("add", ifname=machine, kind="veth", peer={"ifname": "eth0", "net_ns_fd": space(machine)})
                bridge.link("set", index=bridge.link_lookup(ifname=machine)[0], master=middle, state="up")
                card = own.link_lookup(ifname="eth0")[0]
                own.link("set", index=own.link_lookup(ifname="lo")[0], state="up")
                own.link("set", index=card, address=mac(machine), state="up")
                if machine != "phone":
                    own.addr("add", index=card, address=ip(machine), prefixlen=NETWORK.prefixlen)
                if machine not in ("phone", "router"):
                    own.route("add", dst="default", gateway=ip("router"))


# The machines, each a process of its own -----------------------------------------------------------


def _answer(port: int, reply: Callable[[bytes], bytes | None], group: str | None = None) -> None:
    """Answer each datagram that comes to a port, for ever."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as waiting:
        waiting.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        waiting.bind(("", port))
        if group is not None:
            waiting.setsockopt(socket.IPPROTO_IP, socket.IP_ADD_MEMBERSHIP, socket.inet_aton(group) + socket.inet_aton("0.0.0.0"))
        while True:
            asked, sender = waiting.recvfrom(4096)
            if (said := reply(asked)) is not None:
                waiting.sendto(said, sender)


def router() -> None:
    """A name server that knows the computer alone."""
    def reply(asked: bytes) -> bytes:
        question = dns.message.from_wire(asked)
        answer, name = dns.message.make_response(question), question.question[0].name
        if name.to_text() == f"{IPv4Address(ip('computer')).reverse_pointer}.":
            answer.answer.append(dns.rrset.from_text(name, 60, "IN", "PTR", "computer.home."))
        else:
            answer.set_rcode(3)
        return answer.to_wire()

    _answer(53, reply)


def printer() -> None:
    """A printer that announces itself over mDNS, as the library of the agent writes it, and its scanner under a host name of its own."""
    kind = "_ipp._tcp.local."
    announced = Zeroconf(interfaces=[ip("printer")])
    announced.register_service(ServiceInfo(kind, f"Demo printer.{kind}", port=631, addresses=[socket.inet_aton(ip("printer"))],
                                           server="printer.local.", properties={"ty": "Demo 3000", "usb_MFG": "Acme"}))
    scanner = "_scanner._tcp.local."
    announced.register_service(ServiceInfo(scanner, f"Demo scanner.{scanner}", port=632, addresses=[socket.inet_aton(ip("printer"))],
                                           server="0200c0000201fffe.local.", properties={"ty": "Demo scan", "usb_MFG": "Other"}))
    signal.pause()


def join(machine: str) -> None:
    """Give a machine an address of the second network."""
    with NetNS(space(machine)) as own:
        own.addr("add", index=own.link_lookup(ifname="eth0")[0], address=ip(machine, JOINED), prefixlen=JOINED.prefixlen)


def player() -> None:
    """The machine of the agent and the phone join a second network, where a player announces itself over mDNS."""
    for machine in ("agent", "phone"):
        join(machine)
    kind = "_airplay._tcp.local."
    announced = Zeroconf(interfaces=[ip("phone", JOINED)])
    announced.register_service(ServiceInfo(kind, f"Demo player.{kind}", port=7000, addresses=[socket.inet_aton(ip("phone", JOINED))],
                                           server="player.local.", properties={"model": "Player 2"}))
    signal.pause()


def television() -> None:
    """A television that answers UPnP searches, and gives its page."""
    page = (b'<?xml version="1.0"?><root xmlns="urn:schemas-upnp-org:device-1-0"><device><deviceType>urn:schemas-upnp-org:device:MediaRenderer:1'
            b"</deviceType><friendlyName>Demo television</friendlyName><manufacturer>Acme</manufacturer><modelName>Vision 55</modelName></device></root>")

    def serve() -> None:
        with socket.create_server((ip("television"), 8080)) as waiting:
            while True:
                caller, _address = waiting.accept()
                with caller:
                    caller.recv(4096)
                    caller.sendall(b"HTTP/1.1 200 OK\r\nConnection: close\r\nContent-Length: %d\r\n\r\n%s" % (len(page), page))

    threading.Thread(target=serve, daemon=True).start()
    found = (f"HTTP/1.1 200 OK\r\nCACHE-CONTROL: max-age=1800\r\nEXT:\r\nLOCATION: http://{ip('television')}:8080/page.xml\r\nSERVER: demo\r\n"
             "ST: upnp:rootdevice\r\nUSN: uuid:demo::upnp:rootdevice\r\n\r\n").encode()
    _answer(1900, lambda asked: found if asked.startswith(b"M-SEARCH") else None, "239.255.255.250")


def computer() -> None:
    """A computer that shares files: its NetBIOS node status (RFC 1002, §4.2.18)."""
    def name(text: str, suffix: int, flags: int) -> bytes:
        return text.ljust(15).encode() + bytes([suffix]) + struct.pack(">H", flags)

    names = bytes([3]) + name("DEMO-PC", 0, 0x0400) + name("WORKGROUP", 0, 0x8400) + name("DEMO-PC", 0x20, 0x0400) + bytes(46)
    _answer(137, lambda asked: asked[:2] + struct.pack(">HHHHH", 0x8400, 0, 1, 0, 0) + asked[12:46] + struct.pack(">HHIH", 0x21, 1, 0, len(names)) + names)


def switch() -> None:
    """A managed switch, read over SNMP v2c."""
    protocol = api.PROTOCOL_MODULES[api.SNMP_VERSION_2C]
    values = {"1.3.6.1.2.1.1.1.0": "Demo switch, firmware 1.2", "1.3.6.1.2.1.1.5.0": "demo-switch",
              "1.3.6.1.2.1.47.1.1.1.1.12.1": "Acme", "1.3.6.1.2.1.47.1.1.1.1.13.1": "SW-24"}

    def reply(asked: bytes) -> bytes:
        message, _rest = decoder.decode(asked, asn1Spec=protocol.Message())
        answer = protocol.apiMessage.get_response(message)
        wanted = protocol.apiPDU.get_varbinds(protocol.apiMessage.get_pdu(message))
        protocol.apiPDU.set_varbinds(protocol.apiMessage.get_pdu(answer), [(oid, protocol.OctetString(values.get(str(oid), ""))) for oid, _value in wanted])
        return encoder.encode(answer)

    _answer(161, reply)


def phone() -> None:
    """A phone that arrives: it asks for the address it had elsewhere, then takes the one it is given."""
    own = bytes.fromhex(mac("phone").replace(":", ""))
    with socket.socket(socket.AF_PACKET, socket.SOCK_RAW) as card, NetNS(space("phone")) as kernel:
        card.bind(("eth0", 0))
        for kind, wanted in (("discover", "192.168.1.77"), ("request", ip("phone"))):
            card.send(bytes(Ether(src=mac("phone"), dst="ff:ff:ff:ff:ff:ff") / IP(src="0.0.0.0", dst="255.255.255.255") / UDP(sport=68, dport=67)
                            / BOOTP(chaddr=own, flags=0x8000)
                            / DHCP(options=[("message-type", kind), ("requested_addr", wanted), ("hostname", b"Demo-phone"), "end"])))
        kernel.addr("add", index=kernel.link_lookup(ifname="eth0")[0], address=ip("phone"), prefixlen=NETWORK.prefixlen)


# What the agent sends -------------------------------------------------------------------------------


class Watched:
    """Every frame the agent sends, by what it is, as seen on its port of the bridge."""

    def __init__(self) -> None:
        self.kinds: set[str] = set()
        # The addresses the kernel asked for: an empty packet makes it ask who has one, and leaves only once somebody answers.
        self.resolved: set[str] = set()
        self._frames: list[bytes] = []
        self._ready = threading.Event()
        threading.Thread(target=self._watch, daemon=True).start()
        if not self._ready.wait(5):
            raise AssertionError("What the agent sends cannot be watched")

    def _watch(self) -> None:
        # A namespace is entered by one thread: the others stay where they are.
        netns.setns(space("bridge"))
        # Its port goes away with the network, at the end of the check.
        with contextlib.suppress(OSError), socket.socket(socket.AF_PACKET, socket.SOCK_RAW, socket.htons(0x0003)) as port:
            # A sweep sends hundreds of frames at once: none is lost, and they are read once all of it is over.
            port.setsockopt(socket.SOL_SOCKET, SO_RCVBUFFORCE, 8_388_608)
            port.bind(("agent", 0))
            self._ready.set()
            while True:
                self._frames.append(port.recv(65_535))

    def read(self) -> None:
        """Read what was kept: every frame of the agent, IPv6 left out, which the kernel speaks by itself."""
        for frame in map(Ether, self._frames):
            if frame.src == mac("agent") and frame.type != 0x86DD:
                self.kinds.add(self._kind(frame))

    def _kind(self, frame: Any) -> str:
        """What a frame is, and whether it stays on this network."""
        if ARP in frame:
            self.resolved.add(frame[ARP].pdst)
            return "arp"
        if IP not in frame:
            return f"ether {frame.type:#x}"
        to = IPv4Address(frame[IP].dst)
        reach = "" if to in NETWORK or to.is_multicast else f" to {to}"
        if ICMP in frame:
            return "icmp" + reach
        if TCP in frame:
            mine = frame[TCP].sport == PORT
            return f"tcp {'answer' if mine else frame[TCP].dport}{reach}"
        if UDP not in frame:
            return f"protocol {frame[IP].proto}{reach}"
        if frame[UDP].dport == 9 and frame[UDP].len == 8:
            return "empty" + reach
        return f"udp {frame[UDP].dport}{reach}"


# What it is told, and what it says ---------------------------------------------------------------------


class Center:
    """Network Center, as far as an agent can tell: one call, what it says kept by topic."""

    def __init__(self, key: str) -> None:
        self._secret = base64.urlsafe_b64decode(key + "=")
        self.said: dict[str, Any] = {}

    def _context(self) -> ssl.SSLContext:
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        context.minimum_version = ssl.TLSVersion.TLSv1_3
        context.check_hostname = False
        context.set_psk_client_callback(lambda _hint: ("network-center", self._secret))
        return context

    async def call(self, session: aiohttp.ClientSession) -> aiohttp.ClientWebSocketResponse:
        """Call the agent until it answers: it has just been started."""
        async with asyncio.timeout(20):
            while True:
                try:
                    opened = await session.ws_connect(f"wss://{ip('agent')}:{PORT}/", ssl=self._context())
                except aiohttp.ClientError:
                    await asyncio.sleep(0.2)
                else:
                    await opened.send_str("kept\n{}")
                    return opened

    async def listen(self, opened: aiohttp.ClientWebSocketResponse) -> None:
        """Keep the last message of each topic."""
        async for message in opened:
            topic, _, payload = message.data.partition("\n")
            what = topic.removeprefix(f"ha_network_center/agent/{AGENT_ID}/")
            # An empty message takes back what was said, as on a broker.
            self.said.pop(what, None)
            if payload:
                self.said[what] = json.loads(payload) if payload.startswith("{") else payload

    def found(self, function: str) -> dict[str, dict[str, Any]]:
        """What a function found, by MAC address, without the times."""
        devices = self.said.get(f"found/{function}", {}).get("devices", [])
        return {device.get("mac", device.get("ip", "")): {key: value for key, value in device.items() if key not in ("mac", "at", "ms")} for device in devices}


async def expect(what: str, within: float, read: Callable[[], object], wanted: object) -> None:
    """Wait for a reading to be the one that is wanted, and say how long it took."""
    started = time.monotonic()
    while read() != wanted:
        if time.monotonic() - started > within:
            raise AssertionError(f"{what}, after {within:.0f} s:\n  wanted {wanted}\n  got    {read()}")
        await asyncio.sleep(0.05)
    print(f"{what}: {time.monotonic() - started:.1f} s", flush=True)


async def check(key: str, arrive: Callable[[str], None], watched: Watched) -> None:
    """Ask the agent for everything, and compare what it says with who is there."""
    center = Center(key)
    async with aiohttp.ClientSession() as session:
        opened = await center.call(session)
        listening = asyncio.create_task(center.listen(opened))
        await expect("The agent says who it is", 5, lambda: center.said.get("status"), "online")
        await opened.send_str(f"ha_network_center/agent/{AGENT_ID}/config/set\n"
                              + json.dumps({"functions": FUNCTIONS, "followed": [ip("printer"), ip("silent")]}))
        there = [machine for machine in MACHINES if machine not in ("agent", "phone")]
        # Seven seconds for the kernel to ask again those it knew already.
        await expect("The sweep finds every machine", 15, lambda: center.found("sweep"), {mac(machine): {"ip": ip(machine)} for machine in there})
        await expect("Bonjour names the printer", 15, lambda: center.found("mdns"), {mac("printer"): {
            "ip": ip("printer"), "name": "printer", "model": "Demo 3000", "manufacturer": "Acme", "services": ["_ipp._tcp · 631", "_scanner._tcp · 632"]}})
        await expect("UPnP describes the television", 15, lambda: center.found("upnp"), {mac("television"): {
            "ip": ip("television"), "type": "MediaRenderer", "name": "Demo television", "manufacturer": "Acme", "model": "Vision 55"}})
        await expect("The names are asked", 20, lambda: center.found("names"), {
            mac("computer"): {"ip": ip("computer"), "netbios": "DEMO-PC", "dns": "computer"},
            mac("switch"): {"ip": ip("switch"), "snmp": "demo-switch", "description": "Demo switch, firmware 1.2", "manufacturer": "Acme", "model": "SW-24"}})
        await expect("The ping tells who answers", 15, lambda: center.found("ping"), {
            ip("printer"): {"ip": ip("printer"), "alive": True}, ip("silent"): {"ip": ip("silent"), "alive": False}})
        arrive("phone")
        await expect("A phone that arrives is seen, at the address it takes", 5, lambda: center.found("dhcp"), {
            mac("phone"): {"ip": ip("phone"), "hostname": "Demo-phone"}})
        compare(watched)
        arrive("player")
        # Its machine reads its networks again every fifteen seconds.
        await expect("A network its machine joins is listened to", 90, lambda: center.found("mdns").get(mac("phone")), {
            "ip": ip("phone", JOINED), "name": "player", "model": "Player 2", "services": ["_airplay._tcp · 7000"]})
        listening.cancel()
        await opened.close()


def compare(watched: Watched) -> None:
    """Compare what the agent sent with what its guide says it sends."""
    watched.read()
    if watched.resolved != {str(address) for address in NETWORK.hosts()} - {ip("agent")}:
        raise AssertionError(f"The sweep asks for every address of its network but its own, and for no other: {len(watched.resolved)} asked for")
    # As its guide says it: nothing else, nothing to another network, nothing to the Internet.
    said = {"arp", "empty", "icmp", "protocol 2", "tcp 8080", "tcp answer", "udp 53", "udp 137", "udp 161", "udp 1900", "udp 5353"}
    if watched.kinds != said:
        raise AssertionError(f"The agent sends something else than its guide says: {sorted(watched.kinds ^ said)}")
    print("Every frame it sent is one its guide names, on its own network", flush=True)


def run(machine: str, command: Iterable[str], **settings: str) -> subprocess.Popen[bytes]:
    """Start a program on a machine of the network."""
    enter = "import os,sys;from pyroute2 import netns;netns.setns(sys.argv[1]);os.execv(sys.executable,[sys.executable,*sys.argv[2:]])"
    return subprocess.Popen([sys.executable, "-c", enter, space(machine), *command], env={**os.environ, **settings})


def main() -> int:
    """The whole check; the exit code says whether it held."""
    key, own = secrets.token_urlsafe(32), str(Path(__file__).resolve())
    build()
    started: list[subprocess.Popen[bytes]] = []
    try:
        netns.setns(space("silent"))
        Path("/proc/sys/net/ipv4/icmp_echo_ignore_all").write_text("1", encoding="ascii")
        started.extend(run(machine, [own, machine]) for machine in SERVICES)
        watched = Watched()
        # The services are up before the agent asks for them.
        time.sleep(3)
        agent = run("agent", ["-m", "hnc_agent"], AGENT_KEY=key, AGENT_ID=AGENT_ID, AGENT_NAME="Demo agent", AGENT_PORT=str(PORT))
        started.append(agent)
        netns.setns(space("center"))
        asyncio.run(check(key, lambda machine: started.append(run("phone", [own, machine])), watched))
        agent.terminate()
        if (code := agent.wait(20)) != 0:
            raise AssertionError(f"The agent stops with {code}")
    except AssertionError as failed:
        print(f"FAILED: {failed}", file=sys.stderr, flush=True)
        return 1
    finally:
        for program in started:
            program.kill()
            program.wait()
        remove()
    print("The agent holds on a real network")
    return 0


if __name__ == "__main__":
    if len(sys.argv) > 1:
        {device.__name__: device for device in (router, printer, television, computer, switch, phone, player)}[sys.argv[1]]()
        sys.exit(0)
    sys.exit(main())
