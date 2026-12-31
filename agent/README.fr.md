# Agent du Centre réseau

[English](README.md)

L'agent est un petit service Docker. Il voit les appareils autour de lui, sur votre réseau ou sur
un autre, et le dit au Centre réseau. Il tourne sur un PC ou un NAS (amd64) comme sur une carte ARM
64 bits (un Raspberry Pi 3, 4 ou 5 avec un système 64 bits).

Il sait faire sept choses, chacune allumée et coupée depuis Centre réseau, dans **Configuration →
Agents**. Toutes sont coupées à l'installation.

| Fonction | Ce qu'elle apporte | Ce qu'elle envoie sur le réseau |
| --- | --- | --- |
| **Balayage des adresses** | Qui est là, avec son adresse IP et son adresse MAC | Un paquet vide par adresse, toutes les 5 minutes, 510 adresses au plus |
| **Arrivées sur le réseau (DHCP)** | Un appareil qui se connecte est vu tout de suite, avec le nom qu'il donne | Rien, elle écoute |
| **Bonjour (mDNS)** | Les noms et les services que les appareils annoncent | Une question par jour, envoyée deux fois, puis elle écoute ; un paquet vide à un appareil entendu à une adresse que la machine ne connaît pas, pour avoir son adresse MAC |
| **UPnP** | Box, téléviseurs, enceintes, avec leur fabricant et leur modèle | Une question par jour, envoyée deux fois, puis elle écoute ; elle lit la page de chaque appareil qui s'annonce ; le même paquet vide |
| **Noms des appareils** | Ce qu'un appareil répond quand on lui demande qui il est : NetBIOS, SNMP, DNS inverse | Une question de chaque sorte par appareil et par jour, et un paquet vide par adresse une fois par jour |
| **Ping** | Si les équipements choisis répondent | Un ping par minute et par équipement |
| **Écoute Wi-Fi** | Quelle borne sert chaque client Wi-Fi, et l'occupation des canaux | Rien, elle écoute. Il lui faut une carte Wi-Fi libre |

Ces rythmes sont les habituels : vous les changez depuis Centre réseau (voir [Réglages](#réglages)).

L'agent n'interroge que les réseaux privés auxquels sa machine est branchée, jamais Internet, et ne
modifie aucun appareil. Il ne cherche pas les ports ouverts.

## Prérequis

- Une machine Linux avec Docker, sur le réseau que vous voulez voir.
- De quoi parler à Centre réseau, l'un des deux :
  - **un serveur MQTT** relié à Home Assistant, et un utilisateur MQTT pour l'agent (voir
    [Le compte MQTT de l'agent](#le-compte-mqtt-de-lagent)) : le plus simple sur votre propre réseau ;
  - **la connexion directe**, sans aucun serveur MQTT : conseillée pour un agent sur un autre réseau
    (voir [Sans serveur MQTT](#sans-serveur-mqtt--la-connexion-directe)).
- Pour l'écoute Wi-Fi seulement, une carte Wi-Fi qui ne sert à rien d'autre (voir [Écoute Wi-Fi](#écoute-wi-fi)).

## Installation

Le plus court : dans Centre réseau, ouvrez **Configuration → Agents → Ajouter un agent…**. À partir de quelques
réponses, la fenêtre écrit ce fichier pour vous, prêt à copier, et dit quoi créer à côté. À la main,
écrivez-le dans un fichier `compose.yaml` :

```yaml
services:
  network-center-agent:
    image: ghcr.io/fbonelle/ha-network-center-agent:latest
    network_mode: host            # l’agent voit le réseau de sa machine
    restart: unless-stopped
    cap_drop: [ALL]
    cap_add: [NET_RAW]            # le ping, et les appareils qui arrivent
    read_only: true
    security_opt: [no-new-privileges:true]
    environment:
      AGENT_ID: "02005e10a001"    # son identité : gardez cette ligne
      AGENT_NAME: Agent du bureau
      AGENT_LANGUAGE: fr
      MQTT_HOST: homeassistant.local
      MQTT_USERNAME: network-center-agent
      MQTT_PASSWORD_FILE: /run/secrets/mqtt_password
    secrets: [mqtt_password]
secrets:
  mqtt_password:
    file: ./mqtt_password
```

1. Écrivez le mot de passe de l'utilisateur MQTT dans un fichier `mqtt_password`, à côté du fichier compose.
   Pour le cacher aux autres utilisateurs de la machine, donnez-le à root, sous lequel l'agent tourne :
   `sudo chown root: mqtt_password && sudo chmod 600 mqtt_password`. Lisible par un autre utilisateur
   seulement, l'agent ne pourrait pas l'ouvrir : il renonce au droit de passer outre.
2. Lancez `docker compose up -d`.
3. Ouvrez **Configuration → Agents** dans Centre réseau : l'agent y est en quelques secondes.
   Allumez les fonctions voulues.

`network_mode: host` est ce qui laisse l'agent voir votre réseau : sans cette ligne, il ne voit que
celui des conteneurs.

`latest` suit la plus haute version publiée. Pour rester sur une version choisie, mettez son numéro
à la place (`2026.12.4.11`), celui de l'intégration.

### Sans serveur MQTT : la connexion directe

Centre réseau appelle l'agent, par une connexion chiffrée qui ne répond qu'à une clé.

1. Dans Centre réseau, ouvrez **Configuration → Agents → Ajouter un agent…**, choisissez **Centre
   réseau appelle, connexion directe**, donnez l'adresse de la machine, et copiez le fichier compose. Il
   diffère de celui du dessus à partir de son environnement :

   ```yaml
       environment:
         AGENT_ID: "02005e10a001"    # son identité : gardez cette ligne
         AGENT_NAME: Agent de l'atelier
         AGENT_LANGUAGE: fr
         AGENT_KEY_FILE: /run/secrets/agent_key
       secrets: [agent_key]
   secrets:
     agent_key:
       file: ./agent_key
   ```

2. Copiez la clé de la fenêtre dans un fichier `agent_key`, à côté du fichier compose et avec les droits
   donnés plus haut. Laissez la fenêtre ouverte : la clé n'est montrée qu'une fois.
3. Lancez `docker compose up -d`.
4. De retour dans la fenêtre, **Vérifier et ajouter**.

Si la machine a un pare-feu, laissez Home Assistant joindre son port TCP 28473 (`AGENT_PORT` le
change). **N'ouvrez jamais ce port sur votre box.** Pour joindre un agent dans un autre lieu, passez
par un VPN comme WireGuard ou Tailscale, et donnez à Centre réseau l'adresse que l'agent y porte.

Ce qui protège cette connexion : TLS 1.3 avec la clé que les deux partagent, donc rien ne circule en
clair et rien n'est dit à qui n'a pas la clé ; les appels venus d'Internet coupés avant tout échange ;
chaque essai raté d'un appelant fait attendre le suivant ; une seule connexion à la fois. Avec une
clé, l'agent n'utilise aucun serveur MQTT, quoi que disent les variables MQTT.

Avec l'écoute Wi-Fi, tout ce que l'agent entend passe par cette même connexion : Centre réseau montre
tout, et Home Assistant n'a aucune entité de l'écouteur. Si vous utilisez ces entités dans vos
automatisations ou votre historique, gardez MQTT pour cet agent.

**Vous aviez l'écouteur Wi-Fi.** L'agent le remplace. Dans votre fichier compose, mettez la nouvelle
image et renommez trois variables : `LISTENER_INTERFACE` devient `WIFI_INTERFACE`, `LISTENER_NAME`
devient `AGENT_NAME` et `LISTENER_LANGUAGE` devient `AGENT_LANGUAGE`. Allumez ensuite **Écoute
Wi-Fi** : ses entités gardent leur nom et leur historique. L'ancienne image reste à la 2026.12.3.17.

## Réglages

**Depuis Centre réseau.** **Configuration → Agents → Réglages de l'agent…** contient le nom de l'agent,
le niveau de son journal, et le rythme du balayage et du ping ; Bonjour, UPnP et les noms suivent le
rythme de **Noms et fabricants**, dans **Sources réseau**. **Réglages…**, à côté de **Écoute Wi-Fi**,
contient la radio à suivre, le temps passé sur chaque canal et le délai au bout duquel un client qu'on
n'entend plus est dit parti. Chaque changement s'applique tout de suite et reste après un redémarrage
de l'agent. Ce que vous y choisissez passe avant les variables ci-dessous ; reprendre la valeur marquée
par défaut leur rend la main.

**Dans le fichier compose.**

| Variable | Par défaut | Rôle |
| --- | --- | --- |
| `AGENT_NAME` | le nom de la machine | Le nom de l'agent dans Centre réseau. |
| `AGENT_LANGUAGE` | `en` | Langue des entités de l'écoute Wi-Fi : `en`, `fr`, `es`, `it`, `de`, `ca`, `nl`, `pl`, `pt-BR`, `hu`, `ro`, `sv`, `cs`, `da`, `nb`, `fi`, `uk`. Leurs identifiants restent en anglais. |
| `AGENT_ID` | l'adresse MAC de la machine | Ce à quoi Centre réseau reconnaît l'agent, 12 chiffres hexadécimaux minuscules. Le fichier de la fenêtre en fixe un qui lui est propre : l'agent reste alors le même quand la carte réseau de sa machine est remplacée, ou quand la machine passe du câble au Wi-Fi. Gardez cette ligne quand vous réinstallez l'agent, pour qu'il retrouve ses réglages ; sans elle, l'agent prend l'adresse de la carte qui porte son réseau. |
| `AGENT_KEY_FILE`, `AGENT_PORT` | aucun, `28473` | La connexion directe : le fichier qui contient la clé donnée par Centre réseau, et le port sur lequel l'agent attend. `AGENT_KEY` est accepté, un fichier secret est préférable. Sans clé, l'agent utilise le serveur MQTT ci-dessous. |
| `MQTT_HOST`, `MQTT_PORT` | obligatoire sans clé, `1883` | Le serveur MQTT. Avec TLS, donnez le port sur lequel le serveur l'écoute (en général `8883`) : la valeur par défaut reste `1883`. |
| `MQTT_USERNAME`, `MQTT_PASSWORD_FILE` | aucun | Identifiants MQTT ; `MQTT_PASSWORD` est accepté, un fichier secret est préférable. Le mot de passe est envoyé tel qu'il est donné, espaces compris ; depuis un fichier, seule la fin de ligne qui le suit est retirée. |
| `MQTT_TLS`, `MQTT_CA_FILE` | `false`, aucun | TLS vers le serveur, avec l'autorité du système ou celle donnée. Sans TLS, le mot de passe et tout ce qui est publié traversent le réseau en clair : sans conséquence sur votre propre réseau, à éviter entre deux réseaux. |
| `LOG_LEVEL` | `INFO` | Le niveau du journal au démarrage : `DEBUG`, `INFO`, `WARNING` ou `ERROR`. Centre réseau peut le changer : voir [Lire le journal](#lire-le-journal). |
| `WIFI_INTERFACE` | aucune | La carte de l'écoute Wi-Fi. Sans elle, l'agent fait tout le reste. |
| `DISCOVERY_PREFIX` | `homeassistant` | Écoute Wi-Fi : préfixe de découverte MQTT de Home Assistant. |
| `AWAY_AFTER_SECONDS` | `900` | Écoute Wi-Fi : un client non entendu depuis ce délai est absent (30 à 86 400). La carte écoute chaque canal tour à tour et beaucoup d'appareils ne parlent que toutes les quelques minutes : un délai plus court les déclare absents alors qu'ils sont là. |
| `FORGET_AFTER_DAYS` | `7` | Écoute Wi-Fi : un client non entendu depuis ce délai est retiré de Home Assistant (1 à 365). 512 clients au plus sont gardés : au-delà, celui qui est absent depuis le plus longtemps part le premier. |
| `DWELL_MS` | `1000` | Écoute Wi-Fi : temps passé sur chaque canal des radios déclarées, quand elles en utilisent plusieurs (120 à 5 000). Plus court, un appareil qui change de borne est vu plus tôt, et l'agent consomme plus. Un balayage de tous les canaux reste 250 ms au plus sur chacun. |

## Mettre à jour l'agent

Centre réseau prévient quand un agent et l'intégration n'ont pas la même version, dans
**Administration → À faire** et par une notification, et donne l'image à installer.

1. Dans votre fichier compose, mettez la version que donne Centre réseau après
   `ghcr.io/fbonelle/ha-network-center-agent:`. Avec `latest`, laissez le fichier tel quel.
2. Lancez `docker compose pull`, puis `docker compose up -d`. Avec un outil comme Portainer,
   Dockge ou Arcane, redéployez le projet en lui demandant de télécharger l'image.

L'agent revient en moins d'une minute, avec les fonctions qu'on lui avait demandées. Un agent et une
intégration de versions différentes fonctionnent ensemble : une fonction qu'un agent plus ancien n'a
pas n'est simplement pas proposée.

## Retirer l'agent

1. Arrêtez le conteneur.
2. Effacez ce que l'agent a laissé sur le serveur MQTT : `docker compose run --rm network-center-agent remove`.
   Dans Centre réseau, **Retirer cet agent…**, sous **Configuration → Agents**, fait la même chose
   pour un agent hors ligne. Un agent en connexion directe ne laisse rien sur un serveur MQTT :
   retirez-le de Centre réseau, qui oublie alors sa clé.

## Le pare-feu de la machine

Un pare-feu laisse sortir les questions de l'agent, mais peut retenir les réponses et les annonces.
Trois fonctions les attendent : **Bonjour**, **UPnP**, et la [connexion
directe](#sans-serveur-mqtt--la-connexion-directe). Quand Bonjour ou UPnP a posé sa question sans
entendre personne, sa ligne dans **Configuration → Agents** le dit.

| Fonction | Ce qu'il faut laisser entrer |
| --- | --- |
| Bonjour (mDNS) | Le port UDP 5353 |
| UPnP | Le port UDP 1900 (les annonces), et les paquets UDP qui viennent **du** port 1900 (les réponses) |
| Connexion directe | Le port TCP 28473, depuis la machine de Home Assistant seulement |

Avec `firewalld` (Fedora, Red Hat, openSUSE), pour Bonjour et UPnP :

```sh
sudo firewall-cmd --permanent --add-service=mdns --add-service=ssdp --add-service=upnp-client
sudo firewall-cmd --reload
```

Avec `ufw` (Ubuntu, Debian), où `192.168.1.0/24` est à remplacer par votre réseau :

```sh
sudo ufw allow proto udp from 192.168.1.0/24 to any port 5353,1900
sudo ufw allow proto udp from 192.168.1.0/24 port 1900 to any
```

N'ouvrez ces ports que sur votre propre réseau. Les autres fonctions n'ont besoin de rien.

## Quand quelque chose ne marche pas

Une fonction impossible reste coupée, dit pourquoi dans **Configuration → Agents**, et n'arrête
jamais les autres. L'agent recontrôle seul, de moins en moins souvent, et tout de suite avec
**Contrôler à nouveau**.

| Ce que dit Centre réseau | Que faire |
| --- | --- |
| L'agent ne voit aucun réseau privé | Ajoutez `network_mode: host` au fichier compose. |
| Le réseau est trop grand | Le balayage couvre 510 adresses au plus (un /23). Les autres fonctions marchent. Le même message sans `network_mode: host` veut dire que l'agent ne voit que le réseau des conteneurs. |
| Un droit manque dans Docker | Ajoutez `cap_add: [NET_RAW]`, ou `cap_add: [NET_RAW, NET_ADMIN]` pour l'écoute Wi-Fi. |
| La carte Wi-Fi n'existe pas, ou n'est pas une carte Wi-Fi | Vérifiez `WIFI_INTERFACE` avec `ip link`. |
| Le Wi-Fi est désactivé sur cette machine | Un interrupteur de la machine, ou son micrologiciel, a coupé la radio. Si c'est le système, `rfkill unblock wifi` la rallume. L'agent ne le fait pas à votre place. |
| La carte ne sait pas écouter tous les échanges | Son pilote n'a pas de mode moniteur : il faut une autre carte. |
| Rien entendu pour le moment | Bonjour ou UPnP a posé sa question et personne n'a répondu : voir [Le pare-feu de la machine](#le-pare-feu-de-la-machine). |
| La carte relie l'agent au réseau | L'écouter couperait l'agent : prenez une autre carte, ou reliez la machine par câble. |

**Un agent en connexion directe que Centre réseau n'arrive pas à joindre.** La carte dit pourquoi : il
*n'arrive pas à le joindre* (l'agent est arrêté, son adresse a changé, ou un pare-feu coupe l'appel),
*la clé ne correspond pas* (**Changer la clé…** en donne une nouvelle), ou *un autre Home Assistant
est déjà connecté*.

**Des fonctions qui s'allument ou se coupent toutes seules, chaque minute.** Deux Home Assistant reliés
au même serveur MQTT voient le même agent, et chacun lui redemande ses propres réglages. Ne réglez
l'agent que dans l'un des deux : celui où personne ne l'a réglé ne lui demande rien.

`docker ps` indique le conteneur `unhealthy` quand l'agent n'a pas joint son serveur MQTT (ou, en
connexion directe, quand un autre programme occupe son port), ou quand l'écoute Wi-Fi est allumée et
que sa capture s'est arrêtée. L'agent rejoint seul son serveur, dans
les 30 secondes qui suivent son retour. Un conteneur qui s'arrête pour de bon finit par une ligne
dans son journal et un code de sortie : 2 les réglages, 4 le serveur MQTT (pour `remove` seulement),
70 tout le reste.

## Lire le journal

`docker logs network-center-agent` (ou votre visionneuse de journaux) montre ce que fait l'agent.
Une ligne dit un fait : le fait en clair, puis ses chiffres sous la forme `clé=valeur`. Le journal
est en anglais. Aucune ligne ne porte d'adresse, de nom ni de sujet MQTT, à aucun niveau.

| Niveau | Ce qu'il dit |
| --- | --- |
| `ERROR` | Une fonction a échoué, ou l'agent ne peut plus faire son travail. |
| `WARNING` | Il fonctionne en dégradé : ce qui est dégradé, et ce qui va se passer. |
| `INFO` | Sa vie : le démarrage, le serveur MQTT, ce qu'on lui demande, chaque fonction qui démarre ou s'arrête, et pour l'écoute Wi-Fi les radios trouvées et une synthèse toutes les 15 minutes. |
| `DEBUG` | Ses décisions : chaque balayage et chaque question avec ses chiffres, chaque passage sur les canaux Wi-Fi. |

```text
2026-12-26 09:00:01 INFO    Agent 2026.12.4.11 starting: language=fr wifi_card=none level=INFO
2026-12-26 09:00:01 INFO    Taken back from the last run: functions=mdns,sweep followed=0
2026-12-26 09:00:01 INFO    Connected to Network Center: networks=1 functions=mdns,sweep
2026-12-26 09:00:01 INFO    Function sweep: on
2026-12-26 09:00:02 INFO    Function mdns: on
```

Avec l'écoute Wi-Fi, une radio est désignée par sa place dans les listes qu'écrit Centre réseau :
`radio=1.4` est le quatrième BSSID de **BSSID à écouter 1**, dans l'ordre où cette entité les affiche
dans Home Assistant. Un client est désigné par un numéro (`client=12`) qui n'a de sens que jusqu'au
redémarrage de l'agent. Un balayage des canaux dit pourquoi il a lieu : `first_sweep`,
`no_radio_heard`, `radio_not_found`, `radio_silent`, `periodic` (toutes les six heures) ou
`followed_radio_silent`. Le niveau se change dans **Configuration → Agents → Réglages de l'agent…** et
reste après un redémarrage : revenez à **Normal** une fois la panne trouvée, la carte de l'agent le
rappelle jusque-là. L'entité **Niveau de journal** de l'appareil de l'écouteur, dans Home Assistant, le
change aussi, jusqu'au redémarrage de l'agent ou au prochain réglage dans Centre réseau.

## Le compte MQTT de l'agent

Cette partie concerne un agent qui passe par un serveur MQTT. Donnez à l'agent un compte à lui sur le serveur MQTT, limité à ses propres sujets. Sans cette limite,
un agent dont quelqu'un aurait pris le contrôle pourrait commander tous les appareils MQTT de votre maison.

`<id>` est l'adresse MAC de l'interface qui porte le réseau de l'agent, et `<carte>` celle de sa carte
Wi-Fi, en douze chiffres hexadécimaux minuscules sans séparateur (`ip link` donne les deux).

| Sujet | Accès | Ce qu'il porte |
| --- | --- | --- |
| `ha_network_center/agent/<id>/#` | lecture et écriture | Si l'agent est là, ses réseaux, ce qu'on lui demande, et ce que chaque fonction a trouvé. Il relit ce qu'on lui demande à son démarrage. |
| `ha_network_center/listener/<carte>/#` | lecture et écriture | Écoute Wi-Fi seulement : son état, les BSSID à écouter, la radio à suivre, les clients et les radios entendus. |
| `homeassistant/+/hnc_listener_<carte>/+/config` | lecture et écriture | Écoute Wi-Fi seulement : la découverte de ses entités, et leur retrait. |
| `homeassistant/status` | lecture | Écoute Wi-Fi seulement : le démarrage de Home Assistant, après lequel la découverte est renvoyée. |

Avec Mosquitto, un fichier de contrôle d'accès (`acl_file`) qui autorise cela et rien d'autre, pour un
agent dont l'interface est `02:00:5e:00:aa:01`, la carte Wi-Fi `02:00:5e:00:ff:01` et le compte
`network-center-agent` (les trois dernières lignes servent à l'écoute Wi-Fi seulement) :

```text
user network-center-agent
topic readwrite ha_network_center/agent/02005e00aa01/#
topic readwrite ha_network_center/listener/02005e00ff01/#
topic readwrite homeassistant/+/hnc_listener_02005e00ff01/+/config
topic read homeassistant/status
```

Remplacez `homeassistant` par votre préfixe de découverte si vous l'avez changé. Le compte qu'utilise
Home Assistant lui-même doit pouvoir lire et écrire ces mêmes sujets, comme il le fait déjà pour ses
autres appareils MQTT. Un second agent a son propre compte et ses propres lignes.

**À qui l'on fait confiance.** Centre réseau relit ce que dit un agent champ par champ, dans des
limites, et rien de ce qu'il dit ne modifie votre réseau. Un compte autorisé à publier sous ces sujets
peut quand même annoncer des appareils qui n'existent pas : on lui fait confiance dans la limite de ses
sujets. Voir la [politique de sécurité](../SECURITY.md#what-is-trusted-on-the-mqtt-broker) (en anglais).

## Écoute Wi-Fi

Avec une carte Wi-Fi libre, l'agent dit au Centre réseau avec quelle borne chaque client Wi-Fi échange,
quand le routeur ne le dit pas. Il écoute seulement, n'émet rien, ne garde que les trames des bornes que
Centre réseau déclare et n'en lit jamais le contenu, chiffré de toute façon.

Pour l'allumer :

1. Vérifiez que la carte accepte le mode moniteur : `iw list` cite `monitor` parmi les modes
   d'interface.
2. Faites laisser la carte de côté par NetworkManager, si votre système l'utilise : écrivez les deux
   lignes ci-dessous dans `/etc/NetworkManager/conf.d/network-center-agent.conf`, puis lancez
   `sudo systemctl reload NetworkManager`.

   ```ini
   [keyfile]
   unmanaged-devices=interface-name:wlan0
   ```

3. Dans le fichier compose, ajoutez la carte et le droit de la piloter, puis lancez `docker compose up -d` :

   ```yaml
       cap_add: [NET_RAW, NET_ADMIN]
       environment:
         WIFI_INTERFACE: wlan0
   ```

4. Allumez **Écoute Wi-Fi** dans **Configuration → Agents**.

Un appareil **Écouteur Wi-Fi** apparaît alors dans Home Assistant, sous Paramètres → Appareils et
services → MQTT, avec un traceur par client entendu et les mesures de chaque radio. Couper la fonction,
ou arrêter le conteneur, remet la carte en mode station. Les sujets et les messages sont décrits dans
[le contrat de l'écouteur](../docs/listener-contract.md) (en anglais).

Une carte entend un canal à la fois : avec des bornes sur plusieurs canaux, l'écouteur passe
de l'un à l'autre, et un client qui émet peu peut être entendu avec quelques secondes de
retard. Sur la fréquence d'une radio déclarée, il écoute un canal aussi large que celui
qu'annonce cette radio (40, 80 ou 160 MHz), quand la carte l'accepte : une carte laissée en
20 MHz n'entend que les trames étroites d'une radio plus large, et ses clients moins souvent.
Le journal dit quand une largeur est refusée, et l'état de l'écouteur sur quelle largeur il
écoute (`widths`). Une carte d'une génération Wi-Fi plus ancienne que vos bornes (une carte
Wi-Fi 6 et des bornes Wi-Fi 7, par exemple) ne décode pas les trames émises dans le format
plus récent : leurs clients sont entendus à travers les autres. Une borne peut annoncer
plusieurs de ses réseaux par une seule balise (courant en 6 GHz et en Wi-Fi 7) : l'écouteur
lit dans cette balise les réseaux que vous avez déclarés, si bien qu'un réseau qui n'émet
jamais sa propre balise est entendu comme les autres, et il ne garde rien des réseaux que
vous n'avez pas déclarés. Une radio qui change de canal
l'annonce à l'avance : l'écouteur écoute alors aussi là où elle dit aller, et la réentend dès
qu'elle a changé. Il entend le 6 GHz quand sa carte l'entend (voir plus bas). Pour entendre en permanence les clients d'une radio,
choisissez-la comme **Radio à suivre** de l'écouteur dans Centre réseau : l'écouteur reste sur
cette radio, la suit si elle change de canal, et laisse de côté les radios des autres canaux.
Le signal qu'il publie (`listener_rssi`) dit comment
l'écouteur entend le client, pas la qualité de la liaison du client.

**Qui est entendu.** Un client est un appareil qui échange des données avec l'un de vos BSSID
déclarés, ou que l'un d'eux vient d'accepter. Un appareil qui tente seulement de se connecter
(un mauvais mot de passe, le téléphone d'un voisin qui connaît le nom du réseau) n'est pas un
client et n'est jamais publié. Une adresse entendue une seule fois n'est pas publiée non
plus : une trame reçue avec un signal faible peut arriver abîmée et nommer une adresse qui
n'est à personne ; un client est donc annoncé à sa deuxième trame dans l'heure. L'adresse de
chaque appareil qui échange bel et bien avec un
BSSID déclaré, celui d'un visiteur compris, est gardée sur le serveur MQTT et dans Home
Assistant tant qu'il n'est pas resté `FORGET_AFTER_DAYS` sans être entendu (sept jours par
défaut) ; un téléphone qui utilise une adresse privée est gardé sous cette adresse.
Un appareil Wi-Fi 7 connecté sur plusieurs liens à la fois émet depuis une adresse par lien :
l'écouteur le publie sous l'adresse que votre routeur lui connaît, que l'appareil nomme en se
connectant. Un appareil connecté avant que l'écouteur ait pu l'entendre apparaît sous
l'adresse de son lien jusqu'à sa prochaine connexion.

Un écouteur rapporte ce qui passe sur les ondes et n'identifie aucun émetteur : toute personne
à portée radio peut émettre une balise qui porte l'un de vos BSSID, et le canal, la sécurité ou
la charge qu'elle annonce sont lus comme les autres. Centre réseau se contente de l'afficher et
de le dire dans le Journal ; rien n'est jamais modifié sur votre réseau pour autant. Une valeur
qu'aucune radio ne pourrait annoncer (un canal qui n'existe pas sur la bande entendue, un nom
de réseau de plus de 32 octets) est laissée de côté.

<a id="analyse-des-canaux"></a>

**Analyse des canaux.** À la demande de Centre réseau (**Wi-Fi → Conseils → Analyser
maintenant**, ou toutes les heures), l'écouteur parcourt une fois tous les canaux que sa carte
sait utiliser, 3 secondes sur chacun : environ deux minutes en 2,4 et 5 GHz, pendant lesquelles
il suit moins bien vos appareils. Il mesure la part du temps où chaque canal est pris, vos
voisins compris, avec les durées que la norme IEEE 802.11 donne à chaque trame, et avec le
compteur de la carte quand elle en a un (`iw dev <interface> survey dump` ; les cartes Intel ne
comptent rien pendant qu'elles écoutent). Une carte qui ne décode pas les trames les plus
récentes en voit moins qu'il n'y en a : la mesure est un minimum, complété par la charge
qu'annoncent les bornes. Des voisins, seuls un pourcentage et un nombre de réseaux par canal
sortent de l'écouteur : jamais un nom, une adresse ni un échange, et le noyau coupe leurs trames
après les en-têtes.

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

### Ce qui a été vérifié sur une vraie carte

Chaque partie de l'écouteur est couverte par des tests sur des trames synthétiques, avec une
carte, une capture et un broker qui ne sont pas réels. Sur une vraie carte, voici ce qui a
été vérifié, avec la version 2026.12.3.10, une carte Intel Wi-Fi 6 (pilote `iwlwifi`, 2,4 et
5 GHz) sous Fedora, un broker Mosquitto et Home Assistant 2026.12.3 : la carte passe en mode
moniteur et y reste, l'écouteur reçoit ses BSSID du Centre réseau, trouve les radios déclarées
sur les deux bandes avec leur canal, leur largeur, leur génération et leur sécurité, publie
les clients qu'il entend, et consomme environ 6 % d'un cœur de processeur et 50 Mo de mémoire.

Avec la version 2026.12.3.11, la même carte a aussi écouté des canaux de 80 MHz. Elle a refusé
le 160 MHz, et l'écouteur a continué en 80 MHz, comme pour toute largeur qu'une carte refuse.
Il a consommé environ 2 % d'un cœur de processeur et 35 Mo de mémoire, sans perdre de trame.

Depuis la version 2026.12.3.16, l'écouteur relève les trames ensemble dix fois par seconde,
change de canal quatre fois moins souvent, et le contrôle de son conteneur ne charge rien du
service. Sur une vraie interface réseau alimentée en trames synthétiques, lire 100 trames par
seconde prend 0,9 % d'un cœur de processeur au lieu de 3,1 %, et 240 trames par seconde 1,0 %
au lieu de 5,8 %, sans en perdre. Sa consommation avec une vraie carte n'a pas encore été mesurée
de nouveau.

Avec la version 2026.12.3.17, la même carte a fait sa première analyse des canaux.

Pas encore vérifié sur une vraie carte : le suivi d'un changement de canal annoncé, les clients
multi-liens, les réseaux hébergés par une autre balise, le 6 GHz, la **Radio à suivre**, et les cartes d'autres fabricants. Si
votre carte se comporte autrement, [ouvrez une fiche](https://github.com/fbonelle/ha_network_center/issues)
avec le journal de l'écouteur en `DEBUG`, qui ne contient aucune adresse.

### Dans Centre réseau

Rien d'autre n'est à régler : Centre réseau trouve l'écouteur tout seul, et plusieurs peuvent tourner côte à côte.
Il écrit les BSSID déclarés dans **Radios et réseaux
Wi-Fi**, sur les bandes que cet écouteur peut entendre, dans les quatre entités **BSSID à
écouter**, place chaque client
entendu sous la borne de son BSSID, ajoute à l'inventaire les clients que le routeur ne liste
pas, et propose dans la fenêtre des radios ce que l'écouteur entend de chaque radio. La fiche
d'une borne montre ce que ses radios annoncent (sécurité de chaque réseau, charge, aides à
l'itinérance), et la fiche d'un appareil ce qu'il a dit savoir faire en se connectant. L'écouteur
publie un client quand il arrive, change de borne, part ou revient, jamais à intervalle fixe :
Centre réseau tient un client pour présent tant que l'écouteur est en ligne et à l'écoute.
**Radio à suivre**, dans **Configuration → Agents**, est écrite dans
l'entité de ce nom de l'écouteur, avec les BSSID de la radio choisie. Couper
**Écouteurs Wi-Fi** dans **Configuration → Agents** vide ces entités : l'écouteur ne
garde alors plus rien. Voir [Écouteurs Wi-Fi](../docs/fr/user-guide.md#écouteurs-wi-fi).
