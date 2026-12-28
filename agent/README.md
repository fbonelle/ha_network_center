# Network Center agent

[Français](README.fr.md)

The agent is a small Docker service. It sees the devices around it, on your network or on
another one, and tells Network Center. It runs on a PC or a NAS (amd64) as on a 64-bit ARM board
(a Raspberry Pi 3, 4 or 5 with a 64-bit system).

It does seven things, each turned on and off from Network Center, under **Configuration →
Agents**. All are off when you install it.

| Function | What it brings | What it sends on the network |
| --- | --- | --- |
| **Address sweep** | Who is there, with IP and MAC addresses | One empty packet per address, every 5 minutes, 510 addresses at most |
| **Arrivals on the network (DHCP)** | A device that joins is seen at once, with the name it gives | Nothing, it listens |
| **Bonjour (mDNS)** | The names and services devices announce | One question a day, sent twice, then it listens; one empty packet to a device heard at an address the machine does not know, to learn its MAC address |
| **UPnP** | Boxes, televisions, loudspeakers, with their maker and model | One question a day, sent twice, then it listens; it reads the page of each device that announces itself; the same empty packet |
| **Device names** | What a device answers when asked who it is: NetBIOS, SNMP, reverse DNS | One question of each kind per device and per day, and one empty packet per address once a day |
| **Ping** | Whether the equipment you chose answers | One ping a minute per equipment |
| **Wi-Fi listening** | Which access point serves each Wi-Fi client, and how busy the channels are | Nothing, it listens. It needs a spare Wi-Fi card |

These rhythms are the usual ones: you change them from Network Center (see [Settings](#settings)).

The agent asks only the private networks its host is attached to, never the Internet, and changes
nothing on any device. It does not look for open ports.

## Requirements

- A Linux host with Docker, on the network you want to see.
- A way to talk to Network Center, one of the two:
  - **an MQTT broker** connected to Home Assistant, and a broker user for the agent (see
    [The broker account](#the-broker-account)): the simplest on your own network;
  - **the direct connection**, without any broker: advised for an agent on another network (see
    [Without a broker](#without-a-broker-the-direct-connection)).
- For Wi-Fi listening only, a Wi-Fi card used for nothing else (see [Wi-Fi listening](#wi-fi-listening)).

## Installation

The shortest way: in Network Center, open **Configuration → Agents → Add an agent…**. From a few answers the
window writes this file for you, ready to copy, and says what to create beside it. By hand, write it in a
file named `compose.yaml`:

```yaml
services:
  network-center-agent:
    image: ghcr.io/fbonelle/ha-network-center-agent:latest
    network_mode: host            # the agent sees the network of its host
    restart: unless-stopped
    cap_drop: [ALL]
    cap_add: [NET_RAW]            # ping, and devices that arrive
    read_only: true
    security_opt: [no-new-privileges:true]
    environment:
      AGENT_ID: "02005e10a001"    # its identity: keep this line
      AGENT_NAME: Office agent
      AGENT_LANGUAGE: en
      MQTT_HOST: homeassistant.local
      MQTT_USERNAME: network-center-agent
      MQTT_PASSWORD_FILE: /run/secrets/mqtt_password
    secrets: [mqtt_password]
secrets:
  mqtt_password:
    file: ./mqtt_password
```

1. Write the password of the broker user in a file named `mqtt_password`, beside the compose file. To
   keep it from the other users of the machine, give it to root, as whom the agent runs:
   `sudo chown root: mqtt_password && sudo chmod 600 mqtt_password`. Readable by another user alone, the
   agent could not open it: it gives up the right to pass over that.
2. Run `docker compose up -d`.
3. Open **Configuration → Agents** in Network Center: the agent is there within seconds. Turn on
   the functions you want.

`network_mode: host` is what lets the agent see your network: without it, the agent only sees the
network of the containers.

`latest` follows the highest version released. To stay on a version you chose, put its number
instead (`2026.12.3.22`), the one of the integration.

### Without a broker: the direct connection

Network Center calls the agent, on an encrypted connection that answers one key only.

1. In Network Center, open **Configuration → Agents → Add an agent…**, choose **Network Center
   calls, direct connection**, give the address of the machine, and copy the compose file. It differs
   from the one above from its environment on:

   ```yaml
       environment:
         AGENT_ID: "02005e10a001"    # its identity: keep this line
         AGENT_NAME: Workshop agent
         AGENT_LANGUAGE: en
         AGENT_KEY_FILE: /run/secrets/agent_key
       secrets: [agent_key]
   secrets:
     agent_key:
       file: ./agent_key
   ```

2. Copy the key of the window in a file named `agent_key`, beside the compose file and with the rights
   given above. Leave the window open: the key is shown once.
3. Run `docker compose up -d`.
4. Back in the window, **Check and add**.

If the machine has a firewall, let the Home Assistant host reach TCP port 28473 (`AGENT_PORT`
changes it). **Never open that port on your router.** To reach an agent in another place, use a VPN
such as WireGuard or Tailscale, and give Network Center the address the agent has there.

What protects this connection: TLS 1.3 with the key both share, so that nothing crosses the network
in clear and nobody answers without the key; callers from the Internet dropped before anything is
said; each failed attempt of a caller makes its next one wait; one connection at a time. With a key,
the agent uses no broker, whatever the MQTT variables say.

With Wi-Fi listening, everything the agent hears goes through that same connection: Network Center
shows it all, and Home Assistant holds no entity of the listener. If you use these entities in your
automations or your history, keep MQTT for that agent.

**Coming from the Wi-Fi listener.** The agent replaces it. In your compose file, put the new image
and rename three variables: `LISTENER_INTERFACE` becomes `WIFI_INTERFACE`, `LISTENER_NAME` becomes
`AGENT_NAME` and `LISTENER_LANGUAGE` becomes `AGENT_LANGUAGE`. Then turn on **Wi-Fi listening**: its
entities keep their names and their history. The former image stays at 2026.12.3.17.

## Settings

**From Network Center.** **Configuration → Agents → Agent settings…** holds the name of the agent, the
level of its log, and how often the sweep and the ping start again; Bonjour, UPnP and the names follow
the rhythm of **Names and makers**, under **Network sources**. **Settings…**, beside **Wi-Fi
listening**, holds the radio to follow, the time spent on each channel and how long a client is not
heard before it is away. Each change applies at once and survives a restart of the agent. What you
choose there comes before the variables below; choosing the value marked as the default gives it back
to them.

**In the compose file.**

| Variable | Default | Meaning |
| --- | --- | --- |
| `AGENT_NAME` | the name of the host | The name of the agent in Network Center. |
| `AGENT_LANGUAGE` | `en` | Language of the entities of Wi-Fi listening: `en`, `fr`, `es`, `it`, `de`, `ca`, `nl`, `pl`, `pt-BR`, `hu`, `ro`, `sv`, `cs`, `da`, `nb`, `fi`, `uk`. Their identifiers stay in English. |
| `AGENT_ID` | the MAC address of the host | What Network Center knows the agent by, 12 lowercase hexadecimal digits. The file of the window sets one of its own: the agent then stays the same when the network card of its host is replaced, or when the host leaves a cable for Wi-Fi. Keep that line when you install the agent again, so that it finds its settings; without it, the agent takes the address of the card that carries its network. |
| `AGENT_KEY_FILE`, `AGENT_PORT` | none, `28473` | The direct connection: the file that holds the key Network Center gave, and the port the agent waits on. `AGENT_KEY` is accepted, a secret file is better. Without a key, the agent uses the broker below. |
| `MQTT_HOST`, `MQTT_PORT` | required without a key, `1883` | The broker. With TLS, give the port the broker listens on for it (usually `8883`): the default stays `1883`. |
| `MQTT_USERNAME`, `MQTT_PASSWORD_FILE` | none | Broker credentials; `MQTT_PASSWORD` is accepted, a secret file is better. The password is sent as given, spaces included; from a file, only the line ending after it is taken off. |
| `MQTT_TLS`, `MQTT_CA_FILE` | `false`, none | TLS to the broker, with the system or the given authority. Without TLS the password and everything published cross the network in clear: fine on your own network, to avoid between two networks. |
| `LOG_LEVEL` | `INFO` | The level of the log at the start: `DEBUG`, `INFO`, `WARNING` or `ERROR`. Network Center can change it: see [Reading the log](#reading-the-log). |
| `WIFI_INTERFACE` | none | The Wi-Fi card to listen with. Without it the agent does everything else. |
| `DISCOVERY_PREFIX` | `homeassistant` | Wi-Fi listening: Home Assistant's MQTT discovery prefix. |
| `AWAY_AFTER_SECONDS` | `900` | Wi-Fi listening: a client not heard for this long is away (30–86,400). The card listens to each channel in turn and many devices talk every few minutes only: a shorter delay turns them away while they are there. |
| `FORGET_AFTER_DAYS` | `7` | Wi-Fi listening: a client not heard for this long is removed from Home Assistant (1–365). At most 512 clients are kept: beyond, the one away for the longest leaves first. |
| `DWELL_MS` | `1000` | Wi-Fi listening: time on each channel of the declared radios, when they use several (120–5,000). Shorter, a device that moves to another access point is seen sooner, and the agent costs more. A sweep of every channel stays 250 ms at most on each. |

## Update the agent

Network Center says when an agent and the integration are not on the same version, in
**Administration → To do** and in a notification, and gives the image to install.

1. In your compose file, put the version Network Center names after
   `ghcr.io/fbonelle/ha-network-center-agent:`. With `latest`, leave the file as it is.
2. Run `docker compose pull`, then `docker compose up -d`. With a tool such as Portainer, Dockge
   or Arcane, deploy the project again and ask it to pull the image.

The agent comes back within a minute, with the functions it was asked. An agent and an integration
of different releases work together: a function an older agent does not have is simply not offered.

## Remove the agent

1. Stop the container.
2. Clear what the agent left on the broker: `docker compose run --rm network-center-agent remove`.
   From Network Center, **Remove this agent…** in **Configuration → Agents** does the same for an
   agent that is offline. An agent on a direct connection leaves nothing on a broker: remove it from
   Network Center, which then forgets its key.

## The firewall of the machine

A firewall lets out the questions of the agent, but may keep the answers and the announcements away.
Three functions wait for them: **Bonjour**, **UPnP**, and the [direct
connection](#without-a-broker-the-direct-connection). When Bonjour or UPnP asked and heard nobody,
its line in **Configuration → Agents** says so.

| Function | What to let in |
| --- | --- |
| Bonjour (mDNS) | UDP port 5353 |
| UPnP | UDP port 1900 (the announcements), and UDP packets that come **from** port 1900 (the answers) |
| Direct connection | TCP port 28473, from the Home Assistant host only |

With `firewalld` (Fedora, Red Hat, openSUSE), for Bonjour and UPnP:

```sh
sudo firewall-cmd --permanent --add-service=mdns --add-service=ssdp --add-service=upnp-client
sudo firewall-cmd --reload
```

With `ufw` (Ubuntu, Debian), where `192.168.1.0/24` stands for your network:

```sh
sudo ufw allow proto udp from 192.168.1.0/24 to any port 5353,1900
sudo ufw allow proto udp from 192.168.1.0/24 port 1900 to any
```

Open them on your own network only. The other functions need nothing.

## When something does not work

A function that cannot work stays off, says why in **Configuration → Agents**, and never stops the
others. The agent looks again by itself, less and less often, and at once with **Check again**.

| What Network Center says | What to do |
| --- | --- |
| The agent sees no private network | Add `network_mode: host` to the compose file. |
| The network is too large | The sweep covers 510 addresses at most (a /23). The other functions work. The same message without `network_mode: host` means that the agent only sees the network of the containers. |
| A right is missing in Docker | Add `cap_add: [NET_RAW]`, or `cap_add: [NET_RAW, NET_ADMIN]` for Wi-Fi listening. |
| The Wi-Fi card does not exist, or is not a Wi-Fi card | Check `WIFI_INTERFACE` with `ip link`. |
| The Wi-Fi is off on this machine | A switch of the machine, or its firmware, turned the radio off. If the system did, `rfkill unblock wifi` turns it on again. The agent does not do it for you. |
| The card cannot listen to every exchange | Its driver has no monitor mode: another card is needed. |
| Nothing heard so far | Bonjour or UPnP asked and nobody answered: see [The firewall of the machine](#the-firewall-of-the-machine). |
| The card carries the network of the agent | Listening would cut the agent off: use another card, or connect the machine with a cable. |

**An agent on a direct connection that Network Center cannot reach.** The card says why: *cannot
reach it* (the agent is stopped, its address changed, or a firewall drops the call), *the key does
not match* (**Change the key…** gives a new one), or *another Home Assistant is already connected*.

**Functions that turn on or off by themselves, every minute.** Two Home Assistant on the same broker
see the same agent, and each asks it again for its own settings. Set the agent in one of them only:
one where nobody set it asks nothing of it.

`docker ps` shows the container `unhealthy` when the agent has not reached its broker (or, on a
direct connection, when its port is taken by another program), or when Wi-Fi listening is on and its
capture has stopped. The agent then joins its broker again by itself,
within 30 seconds of its return. A container that stops for good ends with one line in its log and
an exit code: 2 the settings, 4 the broker (for `remove` only), 70 anything else.

## Reading the log

`docker logs network-center-agent` (or your log viewer) shows what the agent does. One line is one
fact: the fact in words, then its counts as `key=value`. No line carries an address, a name or a
topic, at any level.

| Level | What it says |
| --- | --- |
| `ERROR` | A function failed, or the agent cannot do its work. |
| `WARNING` | It works, degraded: what is degraded, and what happens next. |
| `INFO` | Its life: the start, the broker, what it is asked, each function that starts or stops, and for Wi-Fi listening the radios found and a summary every 15 minutes. |
| `DEBUG` | Its decisions: each sweep and each question with its counts, each pass over the Wi-Fi channels. |

```text
2026-12-26 09:00:01 INFO    Agent 2026.12.3.22 starting: language=en wifi_card=none level=INFO
2026-12-26 09:00:01 INFO    Taken back from the last run: functions=mdns,sweep followed=0
2026-12-26 09:00:01 INFO    Connected to Network Center: networks=1 functions=mdns,sweep
2026-12-26 09:00:01 INFO    Function sweep: on
2026-12-26 09:00:02 INFO    Function mdns: on
```

With Wi-Fi listening, a radio is named by its place in the lists Network Center writes:
`radio=1.4` is the fourth BSSID of **BSSIDs to listen to 1**, in the order that entity shows them in
Home Assistant. A client is named by a number (`client=12`) that only means something until the
agent restarts. A sweep of the channels says why it runs: `first_sweep`, `no_radio_heard`,
`radio_not_found`, `radio_silent`, `periodic` (every six hours) or `followed_radio_silent`. The
level is changed under **Configuration → Agents → Agent settings…** and stays after a restart: go back
to **Normal** once you have found what you were looking for, the card of the agent recalls it until
then. The **Log level** entity of the listener's device in Home Assistant changes it too, until the
agent restarts or is set from Network Center.

## The broker account

This part is for an agent that uses a broker. Give the agent an account of its own on the broker, limited to its own topics. Without that limit,
an agent somebody took over could command every MQTT device of your home.

`<id>` is the MAC address of the interface that carries the agent's network, and `<card>` that of
its Wi-Fi card, in twelve lowercase hexadecimal digits without separators (`ip link` gives both).

| Topic | Access | What it carries |
| --- | --- | --- |
| `ha_network_center/agent/<id>/#` | read and write | Whether the agent is there, its networks, what it is asked, and what each function found. It reads back what it is asked when it starts. |
| `ha_network_center/listener/<card>/#` | read and write | Wi-Fi listening only: its state, the BSSIDs to listen to, the radio to follow, the clients and the radios it hears. |
| `homeassistant/+/hnc_listener_<card>/+/config` | read and write | Wi-Fi listening only: the discovery of its entities, and their removal. |
| `homeassistant/status` | read | Wi-Fi listening only: Home Assistant's start, after which the discovery is sent again. |

With Mosquitto, an access control file (`acl_file`) that allows this and nothing else, for an agent
whose interface is `02:00:5e:00:aa:01`, whose Wi-Fi card is `02:00:5e:00:ff:01` and whose account is
`network-center-agent` (the last three lines are for Wi-Fi listening only):

```text
user network-center-agent
topic readwrite ha_network_center/agent/02005e00aa01/#
topic readwrite ha_network_center/listener/02005e00ff01/#
topic readwrite homeassistant/+/hnc_listener_02005e00ff01/+/config
topic read homeassistant/status
```

Replace `homeassistant` with your discovery prefix if you changed it. The account Home Assistant
itself uses needs to read and write the same topics, as it already does for its other MQTT devices.
A second agent gets its own account and its own lines.

**Who is trusted.** Network Center reads what an agent says field by field, within limits, and
nothing it says changes your network. An account that may publish under those topics can still
announce devices that do not exist: it is trusted as far as its topics go. See the
[security policy](../SECURITY.md#what-is-trusted-on-the-mqtt-broker).

## Wi-Fi listening

With a spare Wi-Fi card, the agent tells Network Center which access point each Wi-Fi client is
talking to, when the router does not say it. It only listens, transmits nothing, keeps only the
frames of the access points Network Center declares, and never reads their content, which is
encrypted anyway.

To turn it on:

1. Check that the card supports monitor mode: `iw list` shows `monitor` among the supported
   interface modes.
2. Have NetworkManager leave the card alone, if your system uses it: write the two lines below in
   `/etc/NetworkManager/conf.d/network-center-agent.conf`, then run
   `sudo systemctl reload NetworkManager`.

   ```ini
   [keyfile]
   unmanaged-devices=interface-name:wlan0
   ```

3. In the compose file, add the card and the right to drive it, then run `docker compose up -d`:

   ```yaml
       cap_add: [NET_RAW, NET_ADMIN]
       environment:
         WIFI_INTERFACE: wlan0
   ```

4. Turn on **Wi-Fi listening** under **Configuration → Agents**.

A **Wi-Fi listener** device then appears in Home Assistant, under Settings → Devices & services →
MQTT, with one tracker per client heard and the measures of each radio (not on a [direct
connection](#without-a-broker-the-direct-connection), where Network Center alone shows them). Stopping the function, or
the container, puts the card back in station mode. The topics and payloads are described in
[the listener contract](../docs/listener-contract.md).

One card hears one channel at a time: with access points on several channels, the listener
goes from one to the other, so a client that sends little may be heard a few seconds late. On
the frequency of a declared radio it listens on a channel as wide as that radio announces
(40, 80 or 160 MHz), when the card accepts it: a card left on 20 MHz hears only the narrow
frames of a wider radio, and its clients less often. The log says when a width is refused,
and the listener's status which width it listens on (`widths`). A card of an older Wi-Fi
generation than your access points (a Wi-Fi 6 card and Wi-Fi 7 access points, for instance)
does not decode the frames sent in the newer format: their clients are heard through the
others. An access point may announce several of its networks with a single beacon (usual on
6 GHz and with Wi-Fi 7): the listener reads in that beacon the networks you declared, so a
network that never beacons itself is heard like the others, and it keeps nothing of the
networks you did not declare. A radio that changes channel announces it beforehand: the listener then also listens
where the radio says it goes, and hears it again as soon as it has moved. It
hears 6 GHz when its card does (see below). To hear the clients of one radio all the time, choose that radio as the
listener's **Radio to follow** in Network Center: the listener stays on it, follows it when it
changes channel, and leaves the radios of the other channels aside. The signal it reports (`listener_rssi`) is how well the listener hears the
client, not the quality of the client's link.

**Who is heard.** A client is a device that exchanges data with one of your declared BSSIDs,
or that one of them has just accepted. A device that only tries to join (a wrong password, a
neighbour's phone that knows the network name) is not a client and is never published. An
address heard once only is not published either: a frame received with a weak signal may
arrive damaged and name an address that is nobody's, so a client is told at its second frame
within the hour. The
address of every device that does exchange with a declared BSSID, a visitor's included, is
kept on the broker and in Home Assistant until it has not been heard for `FORGET_AFTER_DAYS`
(seven days by default); a phone that uses a private address is kept under that address.
A Wi-Fi 7 device connected on several links at once sends from one address per link: the
listener publishes it under the address your router knows it by, which the device names when
it joins. A device that joined before the listener could hear it appears under the address
of its link until it joins again.

A listener reports what is on the air and identifies no sender: anyone within radio range can
send a beacon that carries one of your BSSIDs, and the channel, the protection or the load such
a beacon announces is read like any other. Network Center only shows it and tells it in the
Journal; nothing is ever changed on your network because of it. A value no radio could
announce (a channel that does not exist on the band heard, a network name longer than
32 bytes) is left out.

<a id="channel-analysis"></a>

**Channel analysis.** Asked from Network Center (**Wi-Fi → Advice → Analyse now**, or every
hour), the listener goes once through every channel its card can use, 3 seconds on each: about
two minutes on 2.4 and 5 GHz, during which it follows your devices less well. It measures how
much of the time each channel is taken, your neighbours included, with the durations IEEE 802.11
gives to each frame, and with the counter of the card when it has one (`iw dev <interface> survey
dump`; Intel cards count nothing while they listen). A card that does not decode the newest
frames sees less than there is: the measure is a least one, completed by the load the access
points announce. Of the neighbours, a percentage and a number of networks per channel leave the
listener: never a name, an address or an exchange, and the kernel cuts their frames after the
headers.

**6 GHz.** The listener hears 6 GHz with a Wi-Fi 6E or Wi-Fi 7 card that supports monitor mode
on that band. It uses the frequencies the card lists as usable when the container starts:
`iw phy <phy> info` must show 6 GHz frequencies (5955 MHz and above) that are not marked
`(disabled)`; `no IR` is fine, since the listener never transmits. A card or a regulatory domain
that keeps them disabled leaves the listener on 2.4 and 5 GHz, and the container has to be
restarted once they are enabled. Some cards (Intel's, according to Intel's support forum) only
enable 6 GHz after a scan made in station mode has told them which country they are in; the
listener never scans, because a scan may transmit, so that scan is yours to run on the host
before starting the container. Network Center shows the bands each listener hears and gives
it the 6 GHz radios only when it hears that band. With more channels to go through, the pass
that looks for a radio takes longer (a quarter of a second per channel, 24 more channels in
Europe); **Radio to follow** avoids it. This part is covered by tests on synthetic frames and
has not been run on a 6 GHz card yet.

### What was checked on a real card

Every part of the listener is covered by tests on synthetic frames, with a card, a capture and
a broker that are not real. On a real card, this much was checked, with version 2026.12.3.10,
an Intel Wi-Fi 6 card (`iwlwifi` driver, 2.4 and 5 GHz) on Fedora, a Mosquitto broker and Home
Assistant 2026.12.3: the card enters monitor mode and stays in it, the listener receives its
BSSIDs from Network Center, finds the declared radios on both bands with their channel, width,
generation and protection, publishes the clients it hears, and uses about 6 % of one
processor core and 50 MB of memory.

With version 2026.12.3.11, the same card also listened on 80 MHz channels. It refused 160 MHz,
and the listener went on with 80 MHz, as it does for any width a card refuses. It used about
2 % of one processor core and 35 MB of memory, and dropped no frame.

Since version 2026.12.3.16 the listener takes the frames together ten times a second, changes
channel four times less often, and its container check loads nothing of the service. On a real
network interface fed with synthetic frames, reading 100 frames a second takes 0.9 % of a
processor core instead of 3.1 %, and 240 frames a second 1.0 % instead of 5.8 %, without losing
any. What it uses with a real card has not been measured again yet.

With version 2026.12.3.17, the same card ran its first analysis of the channels.

Not checked on a real card yet: following an announced change of channel, multi-link clients,
networks hosted by another beacon, 6 GHz, **Radio to follow**, and cards of other makers. If your card behaves
otherwise, [open an issue](https://github.com/fbonelle/ha_network_center/issues) with the log
of the listener at `DEBUG`, which carries no address.

### In Network Center

Nothing else is set: Network Center finds the listener by itself, and several can run side by side.
It writes the BSSIDs declared under **Radios and Wi-Fi networks**, on the
bands this listener can hear, into the four **BSSIDs to listen to** entities, places each
client heard under the access point of its BSSID, adds the clients the router does not list to
the inventory, and offers what the listener hears of each radio in the radio window. The
record of an access point shows what its radios announce (protection of each network, load,
aids to roaming), and the record of a device what it said it can do when it joined. The
listener publishes a client when it joins, moves, leaves or comes back, never on a schedule:
Network Center holds a client present for as long as the listener is online and listening.
**Radio to follow**, under **Configuration → Agents**, is written to
the listener's entity of that name, with the BSSIDs of the radio chosen. Turning
**Wi-Fi listeners** off in **Configuration → Agents** empties those entities: the
listener then keeps nothing. See [Wi-Fi listeners](../docs/user-guide.md#wi-fi-listeners).
