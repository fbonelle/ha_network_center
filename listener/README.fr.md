# Écouteur Wi-Fi du Centre réseau

[English](README.md)

L'écouteur dit au Centre réseau avec quelle borne chaque client Wi-Fi échange, quand le
routeur ne le dit pas. Il utilise une carte Wi-Fi libre en mode moniteur : il écoute
seulement, n'émet rien, ne garde que les trames des bornes que le Centre réseau déclare et
n'en lit jamais le contenu, chiffré de toute façon.

Il publie vers Home Assistant par la découverte MQTT : un traceur par client entendu, un
capteur de diagnostic par radio déclarée entendue, et quatre entités texte par lesquelles le
Centre réseau lui donne les BSSID à écouter. Les sujets et les messages sont décrits dans
[le contrat de l'écouteur](../docs/listener-contract.md) (en anglais).

## Prérequis

- Un hôte Linux avec une carte Wi-Fi qui accepte le mode moniteur (`iw list` cite `monitor`
  parmi les modes d'interface) et qui ne sert à rien d'autre.
- La carte laissée de côté par NetworkManager. Avec NetworkManager, ajoutez
  `/etc/NetworkManager/conf.d/hnc-listener.conf` :

  ```ini
  [keyfile]
  unmanaged-devices=interface-name:wlan0
  ```

  puis `sudo systemctl reload NetworkManager`.
- Un serveur MQTT relié à Home Assistant, et un utilisateur MQTT pour l'écouteur.

## Installation

```yaml
services:
  wifi-listener:
    image: ghcr.io/fbonelle/ha-network-center-listener:2026.12.3.7
    network_mode: host          # la carte est une interface de l'hôte
    restart: unless-stopped
    cap_drop: [ALL]
    cap_add: [NET_ADMIN, NET_RAW] # mode moniteur et capture, rien d'autre
    read_only: true
    security_opt: [no-new-privileges:true]
    tmpfs: [/run/hnc-listener]
    environment:
      LISTENER_INTERFACE: wlan0
      LISTENER_LANGUAGE: fr
      MQTT_HOST: homeassistant.local
      MQTT_USERNAME: wifi-listener
      MQTT_PASSWORD_FILE: /run/secrets/mqtt_password
    secrets: [mqtt_password]
secrets:
  mqtt_password:
    file: ./mqtt_password
```

`docker compose up -d`, puis l'appareil **Écouteur Wi-Fi** apparaît dans Home Assistant sous
Paramètres → Appareils et services → MQTT. Arrêter le conteneur remet la carte en mode
station.

## Réglages

| Variable | Par défaut | Rôle |
| --- | --- | --- |
| `LISTENER_INTERFACE` | obligatoire | L'interface Wi-Fi qui écoute. |
| `LISTENER_NAME` | « Écouteur Wi-Fi » traduit | Nom de l'appareil dans Home Assistant. |
| `LISTENER_LANGUAGE` | `en` | Langue des noms d'entités : `en`, `fr`, `es`, `it`, `de`, `ca`, `nl`. |
| `MQTT_HOST`, `MQTT_PORT` | obligatoire, `1883` | Le serveur MQTT. |
| `MQTT_USERNAME`, `MQTT_PASSWORD_FILE` | aucun | Identifiants MQTT ; `MQTT_PASSWORD` est accepté, un fichier secret est préférable. |
| `MQTT_TLS`, `MQTT_CA_FILE` | `false`, aucun | TLS vers le serveur, avec l'autorité du système ou celle donnée. |
| `DISCOVERY_PREFIX` | `homeassistant` | Préfixe de découverte MQTT de Home Assistant. |
| `AWAY_AFTER_SECONDS` | `300` | Un client non entendu depuis ce délai est absent (30 à 86 400). |
| `FORGET_AFTER_DAYS` | `7` | Un client non entendu depuis ce délai est retiré de Home Assistant (1 à 365). |
| `DWELL_MS` | `250` | Temps passé sur chaque canal quand il y en a plusieurs (120 à 5 000). |
| `LOG_LEVEL` | `INFO` | `DEBUG`, `INFO`, `WARNING` ou `ERROR`. Les journaux ne portent que des comptes, jamais une adresse ni un nom. |

## À quoi s'attendre

Une carte entend un canal à la fois : avec des bornes sur plusieurs canaux, l'écouteur passe
de l'un à l'autre, et un client qui émet peu peut être entendu avec quelques secondes de
retard. Il entend le 6 GHz quand sa carte l'entend (voir plus bas). Pour entendre en permanence les clients d'une radio,
choisissez-la comme **Radio à suivre** de l'écouteur dans Centre réseau : l'écouteur reste sur
cette radio, la suit si elle change de canal, et laisse de côté les radios des autres canaux.
Le signal qu'il publie (`listener_rssi`) dit comment
l'écouteur entend le client, pas la qualité de la liaison du client.

**6 GHz.** L'écouteur entend le 6 GHz avec une carte Wi-Fi 6E ou Wi-Fi 7 qui accepte le mode
moniteur sur cette bande. Il utilise les fréquences que la carte donne comme utilisables au
démarrage du conteneur : `iw phy <phy> info` doit montrer des fréquences 6 GHz (5955 MHz et
au-delà) qui ne sont pas marquées `(disabled)` ; `no IR` convient, puisque l'écouteur n'émet
jamais. Une carte ou un domaine réglementaire qui les garde désactivées laisse l'écouteur sur
le 2,4 et le 5 GHz, et il faut redémarrer le conteneur une fois qu'elles sont activées.
Certaines cartes (celles d'Intel, d'après le forum d'assistance d'Intel) n'activent le 6 GHz
qu'après un balayage fait en mode station, qui leur apprend dans quel pays elles sont ;
l'écouteur ne balaie jamais, car un balayage peut émettre : ce balayage est à lancer vous-même
sur l'hôte avant de démarrer le conteneur. Centre
réseau affiche les bandes que chaque écouteur entend et ne lui donne les radios 6 GHz que s'il
entend cette bande. Avec plus de canaux à parcourir, le passage qui cherche une radio dure
plus longtemps (un quart de seconde par canal, 24 canaux de plus en Europe) ; **Radio à
suivre** l'évite. Cette partie est couverte par des tests sur des trames synthétiques et n'a
pas encore tourné sur une carte 6 GHz.

## Dans Centre réseau

Centre réseau trouve l'écouteur tout seul : rien n'est à régler. Un écouteur est optionnel, et
plusieurs peuvent tourner côte à côte. Il écrit les BSSID déclarés dans **Radios et réseaux
Wi-Fi**, sur les bandes que cet écouteur peut entendre, dans les quatre entités **BSSID à
écouter**, place chaque client
entendu sous la borne de son BSSID, ajoute à l'inventaire les clients que le routeur ne liste
pas, et propose dans la fenêtre des radios ce que l'écouteur entend de chaque radio. L'écouteur
publie un client quand il arrive, change de borne, part ou revient, jamais à intervalle fixe :
Centre réseau tient un client pour présent tant que l'écouteur est en ligne et à l'écoute.
**Radio à suivre**, dans **Configuration → Sources réseau → Écouteurs Wi-Fi**, est écrite dans
l'entité de ce nom de l'écouteur, avec les BSSID de la radio choisie. Couper
**Écouteurs Wi-Fi** dans **Configuration → Sources réseau** vide ces entités : l'écouteur ne
garde alors plus rien. Voir [Écouteurs Wi-Fi](../docs/fr/user-guide.md#écouteurs-wi-fi).
