# Network Center Wi-Fi listener

[Français](README.fr.md)

The listener tells Network Center which access point each Wi-Fi client is talking to, when
the router does not say it. It uses a spare Wi-Fi card in monitor mode: it only listens,
transmits nothing, keeps only the frames of the access points Network Center declares, and
never reads their content, which is encrypted anyway.

It publishes to Home Assistant through MQTT discovery: one device tracker per client heard,
one diagnostic sensor per declared radio heard, and four text entities through which Network
Center hands it the BSSIDs to listen to. The topics and payloads are described in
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
- An MQTT broker connected to Home Assistant, and a broker user for the listener.

## Installation

```yaml
services:
  wifi-listener:
    image: ghcr.io/fbonelle/ha-network-center-listener:2026.12.3.7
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

`docker compose up -d`, then the **Wi-Fi listener** device appears in Home Assistant under
Settings → Devices & services → MQTT. Stopping the container puts the card back in station
mode.

## Settings

| Variable | Default | Meaning |
| --- | --- | --- |
| `LISTENER_INTERFACE` | required | The Wi-Fi interface to listen with. |
| `LISTENER_NAME` | the translated "Wi-Fi listener" | Name of the device in Home Assistant. |
| `LISTENER_LANGUAGE` | `en` | Language of the entity names: `en`, `fr`, `es`, `it`, `de`, `ca`, `nl`. |
| `MQTT_HOST`, `MQTT_PORT` | required, `1883` | The broker. |
| `MQTT_USERNAME`, `MQTT_PASSWORD_FILE` | none | Broker credentials; `MQTT_PASSWORD` is accepted, a secret file is better. |
| `MQTT_TLS`, `MQTT_CA_FILE` | `false`, none | TLS to the broker, with the system or the given authority. |
| `DISCOVERY_PREFIX` | `homeassistant` | Home Assistant's MQTT discovery prefix. |
| `AWAY_AFTER_SECONDS` | `300` | A client not heard for this long is away (30–86,400). |
| `FORGET_AFTER_DAYS` | `7` | A client not heard for this long is removed from Home Assistant (1–365). |
| `DWELL_MS` | `250` | Time on each channel when several are listened to (120–5,000). |
| `LOG_LEVEL` | `INFO` | `DEBUG`, `INFO`, `WARNING` or `ERROR`. Logs carry counts only, never an address or a name. |

## What to expect

One card hears one channel at a time: with access points on several channels, the listener
goes from one to the other, so a client that sends little may be heard a few seconds late. It
does not hear 6 GHz. To hear the clients of one radio all the time, choose that radio as the
listener's **Radio to follow** in Network Center: the listener stays on it, follows it when it
changes channel, and leaves the radios of the other channels aside. The signal it reports (`listener_rssi`) is how well the listener hears the
client, not the quality of the client's link.

## In Network Center

Network Center finds the listener by itself: nothing is set. A listener is optional, and several
can run side by side. It writes the BSSIDs declared under **Radios and Wi-Fi networks**, on the
bands this listener can hear, into the four **BSSIDs to listen to** entities, places each
client heard under the access point of its BSSID, adds the clients the router does not list to
the inventory, and offers what the listener hears of each radio in the radio window. The
listener publishes a client when it joins, moves, leaves or comes back, never on a schedule:
Network Center holds a client present for as long as the listener is online and listening.
**Radio to follow**, under **Configuration → Network sources → Wi-Fi listeners**, is written to
the listener's entity of that name, with the BSSIDs of the radio chosen. Turning
**Wi-Fi listeners** off in **Configuration → Network sources** empties those entities: the
listener then keeps nothing. See [Wi-Fi listeners](../docs/user-guide.md#wi-fi-listeners).
