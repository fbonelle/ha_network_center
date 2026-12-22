# Écouteur Wi-Fi du Centre réseau

[English](README.md)

L'écouteur dit au Centre réseau avec quelle borne chaque client Wi-Fi échange, quand le
routeur ne le dit pas. Il utilise une carte Wi-Fi libre en mode moniteur : il écoute
seulement, n'émet rien, ne garde que les trames des bornes que le Centre réseau déclare et
n'en lit jamais le contenu, chiffré de toute façon.

Il publie vers Home Assistant par la découverte MQTT : un traceur par client entendu (avec ce
que le client a dit savoir faire en se connectant : sa génération Wi-Fi et ses bandes), un
capteur de diagnostic par radio déclarée entendue (son canal, avec ce que la radio annonce :
largeur, norme, sécurité du réseau, aides à l'itinérance), des capteurs de mesure pour chaque
radio (le signal avec lequel l'écouteur la reçoit et, pour une radio qui annonce sa charge,
ses clients et l'occupation de son canal), trois capteurs de mesure qui lui sont propres
(trames entendues et perdues par minute, clients entendus), et cinq entités texte par
lesquelles le Centre réseau lui donne les BSSID à écouter (quatre) et la radio à suivre (une). Les identifiants
d'entité sont en anglais et les mêmes dans toutes les langues
(`sensor.hnc_listener_<id>_status`…) ; seuls les noms suivent `LISTENER_LANGUAGE`. Les sujets
et les messages sont décrits dans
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
- Un serveur MQTT relié à Home Assistant, et un utilisateur MQTT pour l'écouteur (voir
  [Le compte MQTT de l'écouteur](#le-compte-mqtt-de-lécouteur)).

## Installation

```yaml
services:
  wifi-listener:
    image: ghcr.io/fbonelle/ha-network-center-listener:2026.12.3.9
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
station. L'image porte un contrôle de santé : `docker ps` indique le conteneur `unhealthy`
quand la capture s'est arrêtée, que le courtier est injoignable ou que le service ne donne plus de nouvelles.

## Réglages

| Variable | Par défaut | Rôle |
| --- | --- | --- |
| `LISTENER_INTERFACE` | obligatoire | L'interface Wi-Fi qui écoute. |
| `LISTENER_NAME` | « Écouteur Wi-Fi » traduit | Nom de l'appareil dans Home Assistant. |
| `LISTENER_LANGUAGE` | `en` | Langue des noms d'entités : `en`, `fr`, `es`, `it`, `de`, `ca`, `nl`. Les identifiants d'entité restent en anglais. |
| `MQTT_HOST`, `MQTT_PORT` | obligatoire, `1883` | Le serveur MQTT. |
| `MQTT_USERNAME`, `MQTT_PASSWORD_FILE` | aucun | Identifiants MQTT ; `MQTT_PASSWORD` est accepté, un fichier secret est préférable. Le mot de passe est envoyé tel qu'il est donné, espaces compris ; depuis un fichier, seule la fin de ligne qui le suit est retirée. |
| `MQTT_TLS`, `MQTT_CA_FILE` | `false`, aucun | TLS vers le serveur, avec l'autorité du système ou celle donnée. |
| `DISCOVERY_PREFIX` | `homeassistant` | Préfixe de découverte MQTT de Home Assistant. |
| `AWAY_AFTER_SECONDS` | `300` | Un client non entendu depuis ce délai est absent (30 à 86 400). |
| `FORGET_AFTER_DAYS` | `7` | Un client non entendu depuis ce délai est retiré de Home Assistant (1 à 365). |
| `DWELL_MS` | `250` | Temps passé sur chaque canal quand il y en a plusieurs (120 à 5 000). |
| `LOG_LEVEL` | `INFO` | `DEBUG`, `INFO`, `WARNING` ou `ERROR`. Les journaux ne portent que des comptes, jamais une adresse ni un nom. |

## Le compte MQTT de l'écouteur

Donnez à l'écouteur un compte à lui sur le serveur MQTT, limité à ce qu'il publie et lit. `<id>` est
l'adresse MAC de sa carte Wi-Fi, en douze chiffres hexadécimaux minuscules sans séparateur
(`ip link show <interface>` la donne ; l'appareil de l'écouteur dans Home Assistant l'affiche
aussi).

| Sujet | Accès | Ce qu'il porte |
| --- | --- | --- |
| `ha_network_center/listener/<id>/#` | lecture et écriture | Son statut (que le serveur passe à « hors ligne » s'il disparaît), son état, les emplacements de BSSID et la radio à suivre (que Centre réseau écrit sous `…/set`), les clients et les radios qu'il entend. Il les relit à son démarrage, pour reprendre là où il s'était arrêté. |
| `homeassistant/+/hnc_listener_<id>/+/config` | écriture | La découverte de ses entités, et leur retrait. |
| `homeassistant/status` | lecture | Le démarrage de Home Assistant, après lequel la découverte est renvoyée. |

Avec Mosquitto, un fichier de contrôle d'accès (`acl_file`) qui autorise cela et rien d'autre,
pour un écouteur dont la carte est `02:00:5e:00:ff:01` et le compte `wifi-listener` :

```text
user wifi-listener
topic readwrite ha_network_center/listener/02005e00ff01/#
topic write homeassistant/+/hnc_listener_02005e00ff01/+/config
topic read homeassistant/status
```

Remplacez `homeassistant` par votre préfixe de découverte si vous l'avez changé. Le compte
qu'utilise Home Assistant lui-même doit pouvoir lire et écrire ces mêmes sujets, comme il le
fait déjà pour ses autres appareils MQTT. Un second écouteur a son propre compte et ses trois
lignes.

Centre réseau n'élargit pas ce que ce compte peut atteindre. Il publie lui-même les listes de
BSSID et la radio à suivre, sur les sujets `…/set` ci-dessus, et jamais à travers les entités
de l'écouteur : quoi que dise un message de découverte des commandes d'une entité, Home
Assistant n'est amené à publier nulle part ailleurs pour le compte de l'écouteur.

## À quoi s'attendre

Une carte entend un canal à la fois : avec des bornes sur plusieurs canaux, l'écouteur passe
de l'un à l'autre, et un client qui émet peu peut être entendu avec quelques secondes de
retard. Il entend le 6 GHz quand sa carte l'entend (voir plus bas). Pour entendre en permanence les clients d'une radio,
choisissez-la comme **Radio à suivre** de l'écouteur dans Centre réseau : l'écouteur reste sur
cette radio, la suit si elle change de canal, et laisse de côté les radios des autres canaux.
Le signal qu'il publie (`listener_rssi`) dit comment
l'écouteur entend le client, pas la qualité de la liaison du client.

Un écouteur rapporte ce qui passe sur les ondes et n'identifie aucun émetteur : toute personne
à portée radio peut émettre une balise qui porte l'un de vos BSSID, et le canal, la sécurité ou
la charge qu'elle annonce sont lus comme les autres. Centre réseau se contente de l'afficher et
de le dire dans le Journal ; rien n'est jamais modifié sur votre réseau pour autant. Une valeur
qu'aucune radio ne pourrait annoncer (un canal qui n'existe pas sur la bande entendue, un nom
de réseau de plus de 32 octets) est laissée de côté.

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
pas, et propose dans la fenêtre des radios ce que l'écouteur entend de chaque radio. La fiche
d'une borne montre ce que ses radios annoncent (sécurité de chaque réseau, charge, aides à
l'itinérance), et la fiche d'un appareil ce qu'il a dit savoir faire en se connectant. L'écouteur
publie un client quand il arrive, change de borne, part ou revient, jamais à intervalle fixe :
Centre réseau tient un client pour présent tant que l'écouteur est en ligne et à l'écoute.
**Radio à suivre**, dans **Configuration → Sources réseau → Écouteurs Wi-Fi**, est écrite dans
l'entité de ce nom de l'écouteur, avec les BSSID de la radio choisie. Couper
**Écouteurs Wi-Fi** dans **Configuration → Sources réseau** vide ces entités : l'écouteur ne
garde alors plus rien. Voir [Écouteurs Wi-Fi](../docs/fr/user-guide.md#écouteurs-wi-fi).
