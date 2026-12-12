# Security policy

Find published versions, checksums and qualification records in the [GitHub releases](https://github.com/fbonelle/ha_network_center/releases).

Report vulnerabilities privately with **Report a vulnerability** in the repository's [Security tab](https://github.com/fbonelle/ha_network_center/security), not in a public issue. Include the integration and Home Assistant versions, the affected component, the impact and synthetic reproduction data. Triage identifies affected versions and exposure, validates a fix on the exact Home Assistant version, and publishes remediation information with the verified fix.

## What the integration sends on the network

Network Center reads from Home Assistant entities and registries and never changes the configuration of network equipment. It logs into no device: router sessions belong to the router integrations. What it sends itself is limited to the following.

| Traffic | When | Bounds |
| --- | --- | --- |
| ICMP echo to one configured equipment and to the routed gateway | Only during an on-demand check an administrator starts | One echo each. The targets come from the configuration, never from the request. Periodic presence pings belong to Home Assistant's Ping integration, which Network Center only reads. |
| Address sweep | Only once an administrator turns on **Configuration → Operation → Address sweep** (off by default), at each address reading | One empty UDP datagram to the discard port (9) per address, so that the Home Assistant host resolves it (ARP). Private IPv4 networks (RFC 1918) the host is directly attached to, container networks and the host's own addresses left out, 510 addresses at most. Networks that fit in that limit are asked whole. Beyond it, a network for which you declared address ranges is asked only those ranges and the addresses already known outside them, within the same limit; a larger network without such ranges is not swept. No port is opened, nothing is sent outside those networks, and the answers are read from the host's own neighbour table. |
| Reverse DNS question (PTR) | Only once an administrator turns on **Configuration → Operation → Names by reverse DNS** (off by default), at an address reading | One UDP question per equipment still known by its MAC address only, at a private address a source already observed, once a day per equipment and 50 per reading at most, with a 2 s wait. The question does not ask for recursion: the server answers from what it knows itself and is not asked to pass the question on. It goes only to the private name server the network gave the Home Assistant host (a DHCP name server, else the gateway) on a network the host is directly attached to, never to a public server and never to the equipment. Without such a server nothing is sent. The name obtained is proposed, never applied. |
| DNS lookup and TLS handshake with `www.home-assistant.io` | Only during an on-demand check an administrator starts | The integration's only contact outside the local network; it sends nothing about the network. |

Address sources other than the sweep are passive: a router's client list, the DHCP leases Home Assistant saw, the host's ARP table, the address a device states in one of its own sensors, the host an Uptime Kuma ping monitor names and the address of a device's configuration page are all read from Home Assistant. Declared radios, network names and BSSIDs are configuration an administrator types or accepts; none is probed.

Logs carry counts, classifications and error types only: no device name, entity or registry identifier, IP or MAC address, network name, BSSID, credential or document content, in the Home Assistant log or in the browser console.

Keep network configuration and credentials inside Home Assistant. Release checks must include security and licence reviews, a software bill of materials, and checksums for the tested package.

The Network Center qualification workflow checks committed history for secrets and blocks on high or critical vulnerability findings in frontend dependencies. It checks that frontend dependencies declare licences and blocks unknown, high or critical licence findings. The CI workflow checks the Python runtime dependency inventory against OSV and blocks publication on a reported vulnerability. Home Assistant Core is an external prerequisite. Its digest-pinned image is used for compatibility testing.

Use the [qualification workflow](.github/workflows/release.yml) to collect the tested ZIP and its checksum, the frontend and Python runtime CycloneDX inventories, and the frontend and backend coverage reports. Qualification runs without publishing by default. The optional publication job runs from `main` after every check succeeds and verifies that the release tag points at the qualified commit.
