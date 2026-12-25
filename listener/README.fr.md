# Écouteur Wi-Fi du Centre réseau

[English](README.md)

L'écouteur dit au Centre réseau avec quelle borne chaque client Wi-Fi échange, quand le
routeur ne le dit pas. Il utilise une carte Wi-Fi libre en mode moniteur : il écoute
seulement, n'émet rien, ne garde que les trames des bornes que le Centre réseau déclare et
n'en lit jamais le contenu, chiffré de toute façon. Quand vous le demandez, il mesure aussi
l'occupation de chaque canal, voisins compris ([Analyse des canaux](#analyse-des-canaux)).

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
    image: ghcr.io/fbonelle/ha-network-center-listener:2026.12.3.17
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

L'image est publiée sous deux étiquettes. Sa version exacte (`2026.12.3.17`) est celle
qualifiée avec l'intégration du même numéro : utilisez-la pour rester sur une version choisie,
et changez-la quand vous mettez l'intégration à jour. `latest` suit la plus haute version
publiée : utilisez-la pour suivre les versions sans modifier le fichier. Un écouteur et une
intégration de versions différentes fonctionnent ensemble tant qu'ils partagent la version du
[contrat de l'écouteur](../docs/listener-contract.md) (1 aujourd'hui), au sein de laquelle une
version ne fait qu'ajouter des champs ; mettez les deux à jour avant de compter sur ce qu'une
version ajoute.

`docker compose up -d`, puis l'appareil **Écouteur Wi-Fi** apparaît dans Home Assistant sous
Paramètres → Appareils et services → MQTT. Arrêter le conteneur remet la carte en mode
station. L'image porte un contrôle de santé : `docker ps` indique le conteneur `unhealthy`
quand la capture s'est arrêtée, que la carte n'accepte aucune des fréquences à écouter, que
le serveur MQTT est injoignable ou que le service ne donne plus de nouvelles.

**Ce qui se rétablit tout seul.** Une capture qui s'arrête (l'interface est tombée un instant,
la carte a été débranchée puis rebranchée) est rouverte par l'écouteur, qui remet d'abord la
carte en mode moniteur : après 10 secondes, puis deux fois plus longtemps après chaque échec,
jusqu'à 5 minutes. Un serveur MQTT qui a disparu est rejoint dans les 30 secondes. Docker ne
redémarre pas un conteneur `unhealthy` : un écouteur qui le reste plus de quelques minutes
demande un coup d'œil à son journal, qui dit en une ligne ce qui échoue. Un écouteur qui
s'arrête pour de bon finit lui aussi par une ligne, et par un code de sortie qui nomme la
cause : 1 la carte, 2 les réglages, 3 la capture (le plus souvent, les capacités `NET_RAW` et
`NET_ADMIN` manquent), 4 le serveur MQTT (pour `remove` seulement), 70 tout le reste.

Une carte dont la radio est bloquée est annoncée comme telle dans cette ligne, avant qu'on ne
lui demande quoi que ce soit. Bloquée par un interrupteur matériel ou par le micrologiciel de
l'hôte (blocage rfkill matériel), elle doit y être rallumée. Bloquée par l'hôte (blocage
rfkill logiciel), `rfkill unblock wifi` sur l'hôte la débloque. L'écouteur ne lève pas un
blocage lui-même : il ne change rien sur l'hôte au-delà du mode de sa propre carte.

**Retirer un écouteur.** Arrêtez le conteneur, puis effacez ce qu'il a laissé sur le serveur
MQTT :

```sh
docker compose run --rm wifi-listener remove
```

Son appareil quitte alors Home Assistant, avec ses entités, et le Centre réseau ne le liste
plus. Sans cette étape, l'écouteur reste listé hors ligne, parmi les sources réseau à
vérifier. Un écouteur dont la machine a disparu se retire à la main : supprimez son appareil
dans Paramètres → Appareils et services → MQTT, et effacez sur le serveur MQTT les messages
retenus sous `ha_network_center/listener/<id>/` et
`homeassistant/+/hnc_listener_<id>/+/config`.

## Mettre à jour l'écouteur

Centre réseau prévient quand un écouteur et l'intégration n'ont pas la même version, dans
**Administration → À faire** et par une notification, et donne l'image à installer.

1. Dans votre fichier compose, mettez la version que donne Centre réseau après
   `ghcr.io/fbonelle/ha-network-center-listener:`. Avec `latest`, laissez le fichier tel quel.
2. Lancez `docker compose pull`, puis `docker compose up -d`. Avec un outil comme Portainer,
   Dockge ou Arcane, redéployez le projet en lui demandant de télécharger l'image.

L'écouteur revient en moins d'une minute. Le broker garde ce qu'il avait entendu, et sa nouvelle
version s'affiche sous **Configuration → Sources réseau → Écouteurs Wi-Fi**.

## Réglages

| Variable | Par défaut | Rôle |
| --- | --- | --- |
| `LISTENER_INTERFACE` | obligatoire | L'interface Wi-Fi qui écoute. |
| `LISTENER_NAME` | « Écouteur Wi-Fi » traduit | Nom de l'appareil dans Home Assistant. |
| `LISTENER_LANGUAGE` | `en` | Langue des noms d'entités : `en`, `fr`, `es`, `it`, `de`, `ca`, `nl`, `pl`, `pt-BR`, `hu`, `ro`, `sv`, `cs`, `da`, `nb`, `fi`, `uk`. Les identifiants d'entité restent en anglais. |
| `MQTT_HOST`, `MQTT_PORT` | obligatoire, `1883` | Le serveur MQTT. Avec TLS, donnez le port sur lequel le serveur l'écoute (en général `8883`) : la valeur par défaut reste `1883`. |
| `MQTT_USERNAME`, `MQTT_PASSWORD_FILE` | aucun | Identifiants MQTT ; `MQTT_PASSWORD` est accepté, un fichier secret est préférable. Le mot de passe est envoyé tel qu'il est donné, espaces compris ; depuis un fichier, seule la fin de ligne qui le suit est retirée. |
| `MQTT_TLS`, `MQTT_CA_FILE` | `false`, aucun | TLS vers le serveur, avec l'autorité du système ou celle donnée. Sans TLS, le mot de passe et tout ce qui est publié traversent le réseau en clair : sans conséquence sur la machine du serveur MQTT lui-même, à éviter à travers un réseau que vous ne maîtrisez pas. |
| `DISCOVERY_PREFIX` | `homeassistant` | Préfixe de découverte MQTT de Home Assistant. |
| `AWAY_AFTER_SECONDS` | `900` | Un client non entendu depuis ce délai est absent (30 à 86 400). La carte écoute chaque canal tour à tour et beaucoup d'appareils ne parlent que toutes les quelques minutes : un délai plus court les déclare absents alors qu'ils sont là. |
| `FORGET_AFTER_DAYS` | `7` | Un client non entendu depuis ce délai est retiré de Home Assistant (1 à 365). L'écouteur garde au plus 512 clients : au-delà, celui qui est absent depuis le plus longtemps part le premier. |
| `DWELL_MS` | `1000` | Temps passé sur chaque canal des radios déclarées, quand elles en utilisent plusieurs (120 à 5 000). Plus court, un appareil qui change de borne est vu plus tôt, et l'écouteur consomme plus. Un balayage de tous les canaux reste 250 ms au plus sur chacun. |
| `LOG_LEVEL` | `INFO` | Le niveau du journal au démarrage : `DEBUG`, `INFO`, `WARNING` ou `ERROR`. L'entité **Niveau de journal** de l'écouteur le change pendant qu'il tourne. Voir [Lire le journal](#lire-le-journal). |

## Lire le journal

`docker logs wifi-listener` (ou votre visionneuse de journaux) montre ce que fait l'écouteur.
Une ligne dit un fait : le fait en clair, puis ses chiffres sous la forme `clé=valeur`. Le
journal est en anglais.

| Niveau | Ce qu'il dit |
| --- | --- |
| `ERROR` | L'écouteur ne peut plus faire son travail : la carte, la capture, aucune fréquence utilisable, le broker. |
| `WARNING` | Il fonctionne en dégradé : ce qui est dégradé, et ce qui va se passer. |
| `INFO` | Sa vie : le démarrage, la carte, le broker, les listes reçues, chaque balayage, une radio trouvée ou passée sur un autre canal, la radio suivie, et une ligne de synthèse toutes les 15 minutes. |
| `DEBUG` | Ses décisions : chaque passage sur les fréquences, avec les trames entendues sur chacune et la durée d'un saut, la raison d'un balayage, ce qui arrive à chaque client. |

Un démarrage, au niveau `INFO` :

```text
2026-12-23 09:00:01 INFO    Wi-Fi listener 2026.12.3.17 starting: language=fr away_after=900s dwell=1000ms level=INFO
2026-12-23 09:00:02 INFO    The card is in monitor mode and the capture is open: frequencies=38 bands=2.4/5 (GHz) width=20MHz
2026-12-23 09:00:03 INFO    Restored 1 slots, 0 clients and 0 radios from the broker
2026-12-23 09:00:03 INFO    Connected to the MQTT broker and announced to Home Assistant: declared=6 radios=0 clients=0
2026-12-23 09:00:03 INFO    Sweep of every frequency: reason=no_radio_heard frequencies=38 declared=6
2026-12-23 09:00:05 INFO    Radio found: radio=1.2 band=5 channel=36 width=80 standard=wifi6
2026-12-23 09:00:13 INFO    Sweep done: heard=5 of declared=6 on frequencies=3 in 10 s
2026-12-23 09:00:13 INFO    Not heard in this sweep: radio=1.4
2026-12-23 09:01:03 INFO    Summary: state=listening broker=connected radios_heard=5 of declared=6 clients_present=7 of known=7 frames_per_minute=4210 dropped_per_minute=0 frequencies=3 following=off published=31
```

Aucune ligne ne porte d'adresse, de nom de réseau ni de sujet MQTT, à aucun niveau. Une radio
est désignée par sa place dans les listes qu'écrit Centre réseau : `radio=1.4` est le
quatrième BSSID de **BSSID à écouter 1**, dans l'ordre où cette entité les affiche dans Home
Assistant. Un client est désigné par un numéro (`client=12`) qui n'a de sens que jusqu'au
redémarrage de l'écouteur.

Un balayage dit pourquoi il a lieu : `first_sweep` (le premier), `no_radio_heard` (aucune
radio entendue), `radio_not_found` (un BSSID déclaré jamais entendu, recherché au bout d'une minute,
puis de moins en moins souvent, jusqu'à toutes les 30 minutes), `radio_silent` (une radio qui n'émet plus là où elle était), `periodic` (toutes
les six heures) ou `followed_radio_silent` (la radio suivie n'est plus entendue). Un balayage
qui retrouve les mêmes radios que le précédent n'est dit qu'au niveau `DEBUG` : un écouteur
hors de portée d'une radio ne se répète pas.

Pour regarder de plus près, choisissez `DEBUG` dans l'entité **Niveau de journal** de
l'appareil de l'écouteur dans Home Assistant : le changement s'applique aussitôt, sans
redémarrage. L'écouteur revient au niveau de `LOG_LEVEL` à son redémarrage : un niveau relevé
pour un diagnostic ne reste pas.

## Le compte MQTT de l'écouteur

Donnez à l'écouteur un compte à lui sur le serveur MQTT, limité à ce qu'il publie et lit. `<id>` est
l'adresse MAC de sa carte Wi-Fi, en douze chiffres hexadécimaux minuscules sans séparateur
(`ip link show <interface>` la donne ; l'appareil de l'écouteur dans Home Assistant l'affiche
aussi).

| Sujet | Accès | Ce qu'il porte |
| --- | --- | --- |
| `ha_network_center/listener/<id>/#` | lecture et écriture | Son statut (que le serveur passe à « hors ligne » s'il disparaît), son état, les emplacements de BSSID, la radio à suivre et l'analyse des canaux (que Centre réseau écrit sous `…/set`), les clients et les radios qu'il entend. Il les relit à son démarrage, pour reprendre là où il s'était arrêté. |
| `homeassistant/+/hnc_listener_<id>/+/config` | lecture et écriture | La découverte de ses entités, et leur retrait. Il ne les lit qu'au moment de son retrait (`remove`), pour effacer une entité dont l'annonce a été interrompue après sa découverte ; avec la seule écriture, une telle entité reste à supprimer à la main dans Home Assistant. |
| `homeassistant/status` | lecture | Le démarrage de Home Assistant, après lequel la découverte est renvoyée. |

Avec Mosquitto, un fichier de contrôle d'accès (`acl_file`) qui autorise cela et rien d'autre,
pour un écouteur dont la carte est `02:00:5e:00:ff:01` et le compte `wifi-listener` :

```text
user wifi-listener
topic readwrite ha_network_center/listener/02005e00ff01/#
topic readwrite homeassistant/+/hnc_listener_02005e00ff01/+/config
topic read homeassistant/status
```

Remplacez `homeassistant` par votre préfixe de découverte si vous l'avez changé. Le compte
qu'utilise Home Assistant lui-même doit pouvoir lire et écrire ces mêmes sujets, comme il le
fait déjà pour ses autres appareils MQTT. Un second écouteur a son propre compte et ses trois
lignes.

**À qui l'on fait confiance.** Centre réseau reconnaît un écouteur aux identifiants de ses
entités MQTT. Tout compte autorisé à publier sous le préfixe de découverte peut donc annoncer
un écouteur, et rapporter des clients, des placements et des faits radio comme lui : un tel
compte reçoit la même confiance que celui de Home Assistant. C'est la confiance habituelle
d'un serveur MQTT ; la liste de contrôle d'accès ci-dessus est ce qui tient le compte de
l'écouteur, et tout autre, à ses propres sujets. Voir la
[politique de sécurité](../SECURITY.md#what-is-trusted-on-the-mqtt-broker) (en anglais).

Centre réseau n'élargit pas ce que ce compte peut atteindre. Il publie lui-même les listes de
BSSID, la radio à suivre et la demande d'analyse, sur les sujets `…/set` ci-dessus, et jamais à travers les entités
de l'écouteur : quoi que dise un message de découverte des commandes d'une entité, Home
Assistant n'est amené à publier nulle part ailleurs pour le compte de l'écouteur.

## À quoi s'attendre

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
client et n'est jamais publié. L'adresse de chaque appareil qui échange bel et bien avec un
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

## Ce qui a été vérifié sur une vraie carte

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

Depuis la version 2026.12.3.17, l'écouteur relève les trames ensemble dix fois par seconde,
change de canal quatre fois moins souvent, et le contrôle de son conteneur ne charge rien du
service. Sur une vraie interface réseau alimentée en trames synthétiques, lire 100 trames par
seconde prend 0,9 % d'un cœur de processeur au lieu de 3,1 %, et 240 trames par seconde 1,0 %
au lieu de 5,8 %, sans en perdre. Sa consommation avec une vraie carte n'a pas encore été mesurée
de nouveau.

Pas encore vérifié sur une vraie carte : le suivi d'un changement de canal annoncé, les clients
multi-liens, les réseaux hébergés par une autre balise, le 6 GHz, la **Radio à suivre**, l'analyse des canaux, et les cartes d'autres fabricants. Si
votre carte se comporte autrement, [ouvrez une fiche](https://github.com/fbonelle/ha_network_center/issues)
avec le journal de l'écouteur en `DEBUG`, qui ne contient aucune adresse.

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
