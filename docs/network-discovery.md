# Native discovery

## Discovery paths

The [network inventory](network-inventory.md) reconciles the HA registry, DHCP cache and readable Linux ARP entries. The separate DHCP association wizard below only suggests registry links for configured nodes. mDNS, SSDP and OUI are read as descriptive evidence when opening device details. Active network scanning is delegated to the chosen HA source.

## DHCP review

In the integration options, **Review DHCP associations** appears when Home Assistant's DHCP integration is loaded. The form reads its existing cache on demand. Each choice identifies an existing, unbound topology node by configured IP and a registry device by the observed MAC. A cached IP can have been reassigned. Verify both devices before submitting. One submission binds one device, rechecking the cache, registry, exclusions and current topology. No discovery observation is a reachability measurement or proof of Wi-Fi attachment.

A shared address, multiple registry owners of a MAC, or multiple eligible nodes for one registry device prevents confirmation. Unmatched MACs, disabled devices and previously associated devices are skipped. Existing bindings, routing, names and monitoring sources are preserved. There is no background DHCP listener or lease renewal.

## Device details

Open a device in the topology and expand its technical details. **mDNS / DNS-SD** shows service types and ports announced for its configured IP (for example, printing on `_ipp._tcp`). **SSDP / UPnP** shows advertised device types, such as a media server. Both use Home Assistant discovery when enabled and require a unique configured IP. **Network interface vendor (OUI)** uses the local aiooui database for globally assigned MAC addresses. These hints describe the interface and services. Reachability, Wi-Fi band and access point use their own sources.

Opening details reads the shared Zeroconf cache and requests root-device descriptions through Core’s SSDP API. Core may retrieve a description by HTTP. The integration starts no scanner and stores no announcements. Reopening details refreshes the results.

## Test

`scripts/study_native_discovery.py` boots Home Assistant Core with SSDP and Zeroconf on an internal Docker network, where a synthetic advertiser announces a device, withdraws it and announces it again. CI runs it on the pinned Core image:

```sh
network=$(docker network create --internal lan-discovery-lab)
scripts/in_image.sh --network "$network" --tmpfs /lab/config --env PYTHONPATH=/repo \
  --entrypoint python "$(jq -er .core .github/qualification-images.json)" scripts/study_native_discovery.py
docker network rm "$network"
```
