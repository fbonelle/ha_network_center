# Network Center Wi-Fi listener

[Français](README.fr.md)

The listener tells Network Center which access point each Wi-Fi client is talking to, when
the router does not say it. It uses a spare Wi-Fi card in monitor mode: it only listens,
transmits nothing, keeps only the frames of the access points Network Center declares, and
never reads their content, which is encrypted anyway. When you ask for it, it also measures how
busy each channel is, neighbours included ([Channel analysis](#channel-analysis)).

It publishes to Home Assistant through MQTT discovery: one device tracker per client heard
(with what the client said it can do when it joined: its Wi-Fi generation and its bands),
one diagnostic sensor per declared radio heard (its channel, with what the radio announces:
width, standard, protection of the network, aids to roaming), measure sensors for each radio
(the signal the listener receives it with and, for a radio that announces its load, its
clients and how busy its channel is), three measure sensors of its own (frames heard and
dropped a minute, clients heard), and five text entities through which Network Center hands
it the BSSIDs to listen to (four) and the radio to follow (one). Entity identifiers are in
English and the same in every language (`sensor.hnc_listener_<id>_status`…); only the names
follow `LISTENER_LANGUAGE`. The topics and payloads are described in
[the listener contract](../docs/listener-contract.md).

## Requirements

- A Linux host with a Wi-Fi card that supports monitor mode (`iw list` shows `monitor` among
  the supported interface modes) and is not used for anything else.
- The card left alone by NetworkManager. With NetworkManager, add
  `/etc/NetworkManager/conf.d/hnc-listener.conf`:

  ```ini
  [keyfile]
  unmanaged-devices=interface-name:wlan0
  ```

  then `sudo systemctl reload NetworkManager`.
- An MQTT broker connected to Home Assistant, and a broker user for the listener (see
  [The broker account](#the-broker-account)).

## Installation

```yaml
services:
  wifi-listener:
    image: ghcr.io/fbonelle/ha-network-center-listener:2026.12.3.18
    network_mode: host          # the card is an interface of the host
    restart: unless-stopped
    cap_drop: [ALL]
    cap_add: [NET_ADMIN, NET_RAW] # monitor mode and capture, nothing else
    read_only: true
    security_opt: [no-new-privileges:true]
    tmpfs: [/run/hnc-listener]
    environment:
      LISTENER_INTERFACE: wlan0
      LISTENER_LANGUAGE: en
      MQTT_HOST: homeassistant.local
      MQTT_USERNAME: wifi-listener
      MQTT_PASSWORD_FILE: /run/secrets/mqtt_password
    secrets: [mqtt_password]
secrets:
  mqtt_password:
    file: ./mqtt_password
```

The image is published under two tags. Its exact version (`2026.12.3.18`) is the one
qualified with the integration of the same number: use it to stay on a version you chose, and
change it when you update the integration. `latest` follows the highest version released: use
it to follow the releases without editing the file. A listener and an integration
of different releases work together while they share the version of the
[listener contract](../docs/listener-contract.md) (1 today), within which a release only adds
fields; update both before relying on what a release adds.

`docker compose up -d`, then the **Wi-Fi listener** device appears in Home Assistant under
Settings → Devices & services → MQTT. Stopping the container puts the card back in station
mode. The image carries a health check: `docker ps` shows the container `unhealthy` when the
capture has stopped, the card accepts none of the frequencies to listen on, the broker is out
of reach or the service no longer reports.

**What recovers by itself.** A capture that stops (the interface went down for a moment, the
card was unplugged and came back) is opened again by the listener, which puts the card back in
monitor mode first: after 10 seconds, then twice as long after each failure, up to 5 minutes.
A broker that went away is joined again within 30 seconds. Docker does not restart an
`unhealthy` container: a listener that stays unhealthy for more than a few minutes needs a
look at its log, which says by one line what fails. A listener that stops for good ends with
one line too, and an exit code that names the cause: 1 the card, 2 the settings, 3 the
capture (most often the `NET_RAW` and `NET_ADMIN` capabilities are missing), 4 the broker
(for `remove` only), 70 anything else.

A card whose radio is blocked is told as such in that line, before anything is asked of it.
Blocked by a hardware switch or by the firmware of the host (rfkill hard block), it has to be
switched on there. Blocked by the host (rfkill soft block), `rfkill unblock wifi` on the host
lifts it. The listener does not lift a block itself: it changes nothing on the host beyond
the mode of its own card.

**Removing a listener.** Stop the container, then clear what it retained on the broker:

```sh
docker compose run --rm wifi-listener remove
```

Its device then leaves Home Assistant, with its entities, and Network Center no longer lists
it. Without that step the listener stays listed as offline, among the network sources to
check. A listener whose host is gone can be removed by hand: delete its device under
Settings → Devices & services → MQTT, and clear the retained messages under
`ha_network_center/listener/<id>/` and `homeassistant/+/hnc_listener_<id>/+/config` on the
broker.

## Update the listener

Network Center says when a listener and the integration are not on the same version, in
**Administration → To do** and in a notification, and gives the image to install.

1. In your compose file, put the version Network Center names after
   `ghcr.io/fbonelle/ha-network-center-listener:`. With `latest`, leave the file as it is.
2. Run `docker compose pull`, then `docker compose up -d`. With a tool such as Portainer, Dockge
   or Arcane, deploy the project again and ask it to pull the image.

The listener comes back within a minute. What it had heard is kept by the broker, and the new
version shows under **Configuration → Network sources → Wi-Fi listeners**.

## Settings

| Variable | Default | Meaning |
| --- | --- | --- |
| `LISTENER_INTERFACE` | required | The Wi-Fi interface to listen with. |
| `LISTENER_NAME` | the translated "Wi-Fi listener" | Name of the device in Home Assistant. |
| `LISTENER_LANGUAGE` | `en` | Language of the entity names: `en`, `fr`, `es`, `it`, `de`, `ca`, `nl`, `pl`, `pt-BR`, `hu`, `ro`, `sv`, `cs`, `da`, `nb`, `fi`, `uk`. The entity identifiers stay in English. |
| `MQTT_HOST`, `MQTT_PORT` | required, `1883` | The broker. With TLS, give the port the broker listens on for it (usually `8883`): the default stays `1883`. |
| `MQTT_USERNAME`, `MQTT_PASSWORD_FILE` | none | Broker credentials; `MQTT_PASSWORD` is accepted, a secret file is better. The password is sent as given, spaces included; from a file, only the line ending after it is taken off. |
| `MQTT_TLS`, `MQTT_CA_FILE` | `false`, none | TLS to the broker, with the system or the given authority. Without TLS the password and everything published cross the network in clear: fine on the host of the broker itself, to avoid across a network you do not control. |
| `DISCOVERY_PREFIX` | `homeassistant` | Home Assistant's MQTT discovery prefix. |
| `AWAY_AFTER_SECONDS` | `900` | A client not heard for this long is away (30–86,400). The card listens to each channel in turn and many devices talk every few minutes only: a shorter delay turns them away while they are there. |
| `FORGET_AFTER_DAYS` | `7` | A client not heard for this long is removed from Home Assistant (1–365). The listener keeps at most 512 clients: beyond, the one away for the longest leaves first. |
| `DWELL_MS` | `1000` | Time on each channel of the declared radios, when they use several (120–5,000). Shorter, a device that moves to another access point is seen sooner, and the listener costs more. A sweep of every channel stays 250 ms at most on each. |
| `LOG_LEVEL` | `INFO` | The level of the log at the start: `DEBUG`, `INFO`, `WARNING` or `ERROR`. The **Log level** entity of the listener changes it while it runs. See [Reading the log](#reading-the-log). |

## Reading the log

`docker logs wifi-listener` (or your log viewer) shows what the listener does. One line is one
fact: the fact in words, then its counts as `key=value`.

| Level | What it says |
| --- | --- |
| `ERROR` | The listener cannot do its work: the card, the capture, no usable frequency, the broker. |
| `WARNING` | It works, degraded: what is degraded, and what happens next. |
| `INFO` | Its life: the start, the card, the broker, the lists it receives, each sweep, a radio found or on another channel, the radio it follows, and a summary line every 15 minutes. |
| `DEBUG` | Its decisions: each pass over the frequencies with the frames heard on each and the time a hop takes, why a sweep is due, what happens to each client. |

A start, at `INFO`:

```text
2026-12-23 09:00:01 INFO    Wi-Fi listener 2026.12.3.18 starting: language=en away_after=900s dwell=1000ms level=INFO
2026-12-23 09:00:02 INFO    The card is in monitor mode and the capture is open: frequencies=38 bands=2.4/5 (GHz) width=20MHz
2026-12-23 09:00:03 INFO    Restored 1 slots, 0 clients and 0 radios from the broker
2026-12-23 09:00:03 INFO    Connected to the MQTT broker and announced to Home Assistant: declared=6 radios=0 clients=0
2026-12-23 09:00:03 INFO    Sweep of every frequency: reason=no_radio_heard frequencies=38 declared=6
2026-12-23 09:00:05 INFO    Radio found: radio=1.2 band=5 channel=36 width=80 standard=wifi6
2026-12-23 09:00:13 INFO    Sweep done: heard=5 of declared=6 on frequencies=3 in 10 s
2026-12-23 09:00:13 INFO    Not heard in this sweep: radio=1.4
2026-12-23 09:01:03 INFO    Summary: state=listening broker=connected radios_heard=5 of declared=6 clients_present=7 of known=7 frames_per_minute=4210 dropped_per_minute=0 frequencies=3 following=off published=31
```

No line carries an address, a network name or a topic, at any level. A radio is named by its
place in the lists Network Center writes: `radio=1.4` is the fourth BSSID of **BSSIDs to
listen to 1**, in the order that entity shows them in Home Assistant. A client is named by a
number (`client=12`) that only means something until the listener restarts.

A sweep says why it runs: `first_sweep`, `no_radio_heard`, `radio_not_found` (a declared BSSID
never heard, looked for again after one minute, then less and less often, up to every 30 minutes), `radio_silent` (a radio that stopped
beaconing where it was, without having announced where it went), `periodic` (every six hours) or `followed_radio_silent`. A sweep that
finds the same radios as the one before is only told at `DEBUG`, so a listener out of reach of
a radio does not repeat itself.

To look closer, choose `DEBUG` in the **Log level** entity of the listener's device in Home
Assistant: it applies at once and no restart is needed. The listener returns to the level of
`LOG_LEVEL` when it restarts, so a level raised for a diagnosis does not stay.

## The broker account

Give the listener an account of its own on the broker, limited to what it publishes and reads.
`<id>` is the MAC address of its Wi-Fi card, in twelve lowercase hexadecimal digits without
separators (`ip link show <interface>` gives it; the listener's device in Home Assistant shows
it too).

| Topic | Access | What it carries |
| --- | --- | --- |
| `ha_network_center/listener/<id>/#` | read and write | Its status (which the broker turns to offline when it disappears), its state, the BSSID slots, the radio to follow and the analysis of the channels (which Network Center writes under `…/set`), the clients and the radios it hears. It reads them back when it starts, to take up where it stopped. |
| `homeassistant/+/hnc_listener_<id>/+/config` | read and write | The discovery of its entities, and their removal. It reads them only when it is removed (`remove`), to clear an entity whose announcement was interrupted after its discovery; with write access alone, such an entity is left to delete by hand in Home Assistant. |
| `homeassistant/status` | read | Home Assistant's start, after which the discovery is sent again. |

With Mosquitto, an access control file (`acl_file`) that allows this and nothing else, for a
listener whose card is `02:00:5e:00:ff:01` and whose account is `wifi-listener`:

```text
user wifi-listener
topic readwrite ha_network_center/listener/02005e00ff01/#
topic readwrite homeassistant/+/hnc_listener_02005e00ff01/+/config
topic read homeassistant/status
```

Replace `homeassistant` with your discovery prefix if you changed it. The account Home
Assistant itself uses needs to read and write the same topics, as it already does for its
other MQTT devices. A second listener gets its own account and its own three lines.

**Who is trusted.** Network Center knows a listener by the identifiers of its MQTT entities.
Any account allowed to publish under the discovery prefix can therefore announce a listener,
and report clients, placements and radio facts as one would: such an account is trusted like
Home Assistant's own. This is the usual trust of an MQTT broker; the access control list above
is what keeps the listener's account, and any other, to its own topics. See the
[security policy](../SECURITY.md#what-is-trusted-on-the-mqtt-broker).

Network Center does not widen what this account can reach. It publishes the BSSID slots, the
radio to follow and the request for an analysis itself, on the `…/set` topics above, and never through the listener's
entities: whatever a discovery message says of an entity's own commands, Home Assistant is
not made to publish anywhere else on the listener's behalf.

## What to expect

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
neighbour's phone that knows the network name) is not a client and is never published. The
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

## What was checked on a real card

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

Not checked on a real card yet: following an announced change of channel, multi-link clients,
networks hosted by another beacon, 6 GHz, **Radio to follow**, the channel analysis, and cards of other makers. If your card behaves
otherwise, [open an issue](https://github.com/fbonelle/ha_network_center/issues) with the log
of the listener at `DEBUG`, which carries no address.

## In Network Center

Network Center finds the listener by itself: nothing is set. A listener is optional, and several
can run side by side. It writes the BSSIDs declared under **Radios and Wi-Fi networks**, on the
bands this listener can hear, into the four **BSSIDs to listen to** entities, places each
client heard under the access point of its BSSID, adds the clients the router does not list to
the inventory, and offers what the listener hears of each radio in the radio window. The
record of an access point shows what its radios announce (protection of each network, load,
aids to roaming), and the record of a device what it said it can do when it joined. The
listener publishes a client when it joins, moves, leaves or comes back, never on a schedule:
Network Center holds a client present for as long as the listener is online and listening.
**Radio to follow**, under **Configuration → Network sources → Wi-Fi listeners**, is written to
the listener's entity of that name, with the BSSIDs of the radio chosen. Turning
**Wi-Fi listeners** off in **Configuration → Network sources** empties those entities: the
listener then keeps nothing. See [Wi-Fi listeners](../docs/user-guide.md#wi-fi-listeners).
