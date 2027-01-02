# Arbre de topologie en YAML

[English](../tree-yaml.md) · [Schéma pour éditeur](../tree.schema.json) · [YAML des cartes Lovelace](cartes.md)

Dans **Administration → Import et sauvegarde → Import et export YAML**, configurez les équipements et leurs liaisons physiques. Trois exemples sont validés et importés par les tests : [arbre minimal](../examples/tree/minimal.yaml), [switch et borne Wi-Fi](../examples/tree/ethernet.yaml) et [serveur avec plusieurs sondes](../examples/tree/monitored.yaml). Remplacez les entités de démonstration par celles de votre instance.

## Identité et câblage

Indiquez `schema_version: 1`. Le dictionnaire obligatoire `nodes` contient une clé stable par équipement, par exemple `switch-bureau` (1 à 120 lettres ASCII minuscules, chiffres ou tirets, avec une lettre ou un chiffre au début). Chaque équipement a un `name` obligatoire. La clé facultative `observer`, à la racine du document, désigne l’équipement observateur. L’export inclut l’UUID technique `id`. Conservez clé et UUID quand vous déplacez ou renommez un équipement. À la création, vous pouvez omettre l’UUID. L’export présente les parents avant leurs descendants et classe les branches avant les feuilles, par nom à chaque niveau.

La liaison montante `uplink` appartient à l’enfant. Dans cet extrait, le switch est le parent physique de la borne. Le routeur fournit le traceur. Les deux clés doivent être définies dans la topologie.

```yaml
borne:
  name: Borne Wi-Fi
  role: access_point
  uplink: {parent: switch-bureau, type: ethernet, speed_mbps: 2500}
  sources:
    router_tracker: {entity_id: device_tracker.exemple_borne, router: routeur}
```

Omettez `speed_mbps` pour un simple lien Ethernet. La vitesse déclarée accepte les entiers de 1 à 10 000 000 Mbit/s avec `type: ethernet`. Dans l’éditeur d’équipement, choisissez Ethernet, puis sélectionnez une vitesse ou saisissez une valeur personnalisée. Effacez la vitesse si vous passez au Wi-Fi. La fiche distingue la vitesse déclarée du trafic mesuré. Activez `show_link_speed: true` sur une carte pour ajouter la vitesse dans ses pastilles. Par défaut, les pastilles restent compactes.

## Référence des champs

Seul `name` est obligatoire dans un équipement. L’absence d’une source ou d’une référence laisse ce réglage sans association manuelle. Les entités utilisent leurs identifiants Home Assistant. Les durées sont exprimées en secondes.

| Champs | Signification et valeurs |
| --- | --- |
| `id`, `name`, `role` | UUID, nom affiché (1 à 120 caractères) et rôle. Valeurs : `gateway`, `router`, `switch`, `access_point`, `server`, `device` (par défaut), `observer`. |
| `icon`, `family`, `root` | Icône telle que `mdi:nas`, groupe facultatif et indicateur de racine (faux par défaut). Une racine ne possède pas de parent physique. |
| `uplink.parent`, `type`, `confirmed`, `speed_mbps` | Clé du parent, support (`ethernet`, `wifi`, `mesh`, `unknown`), liaison vérifiée manuellement (faux par défaut) et vitesse Ethernet facultative. |
| `uplink.type_unknown` | Booléen, faux par défaut. Personne ne sait comment cet équipement est relié : Administration ne demande plus sa liaison. Déclarer une liaison ou un autre parent efface ce choix. Sans type déclaré, la liaison est détectée par le routeur et les radios (voir le guide) ; ce champ n’est jamais nécessaire pour cela. |
| `uplink.port` | Facultatif. Le port (1 à 256) du switch parent sur lequel cet équipement est branché. Le parent doit être un switch qui déclare au moins autant de ports, le lien ne doit pas être un lien radio, et un port ne sert qu’une fois. |
| `ports.count`, `speed_mbps`, `fast.count`, `fast.speed_mbps`, `uplink` | Pour un switch seulement : son nombre de ports (1 à 256), leur débit en Mbit/s (facultatif), combien sont plus rapides et à quel débit (les deux ou aucun ; le débit rapide dépasse `speed_mbps`), et le port que le switch utilise vers son propre parent. Un switch non manageable ne rapporte rien de cela : c’est une déclaration, et les ports utilisés se déduisent des équipements déclarés sous le switch. |
| `network.ip`, `hostname`, `router`, `subnets` | IPv4, nom d’hôte, clé du routeur logique d’un client et liste de sous-réseaux LAN au format CIDR IPv4 pour un routeur ou une passerelle. |
| `network.assignment` | Comment l’équipement obtient son adresse : `dynamic` (par défaut, non exporté), `reserved` (une réservation sur le serveur DHCP du routeur) ou `static` (fixée sur l’équipement). C’est une déclaration. Quand l’intégration du routeur donne les adresses qu’il garde, cette liste dit lesquelles sont réservées et seul `static` compte encore : voir [Plan d’adressage](user-guide.md#plan-dadressage). |
| `network.dhcp_range`, `static_ranges` | Pour un routeur ou une passerelle seulement : la paire d’adresses que distribue son serveur DHCP, qui peut couvrir tout le réseau, et au plus 8 paires réservées aux adresses fixées sur les équipements. Chaque paire est faite de deux adresses IPv4 privées, la première n’étant pas au-dessus de la seconde ; les plages ne se chevauchent pas. Elles alimentent le plan d’adressage et bornent le balayage des adresses. |
| `wifi.subnets`, `usual_ssid` | Liste de sous-réseaux servant à estimer le rattachement et SSID habituel du client (32 octets UTF-8 au plus ; entourez un SSID numérique de guillemets). |
| `wifi.radios` | Ce que diffuse un routeur, une passerelle ou une borne : 8 radios au plus. Une radio a une bande `band_ghz` (2.4, 5 ou 6), une norme facultative `standard` (`wifi4`, `wifi5`, `wifi6`, `wifi6e`, `wifi7` ; elle doit exister sur la bande : Wi-Fi 5 sur 5 GHz seulement, Wi-Fi 6E sur 6 GHz seulement), un débit facultatif `max_rate_mbps` (1 à 10 000 000, une capacité déclarée, jamais une mesure), une largeur de canal facultative `channel_width_mhz` (20 ou 40 en 2,4 GHz ; jusqu’à 160 en 5 GHz ; jusqu’à 320 en 6 GHz, 320 exigeant le Wi-Fi 7) et ses réseaux `networks` (16 au plus). Un réseau a un `ssid` (32 octets UTF-8 au plus, une fois par radio ; entourez un SSID numérique de guillemets), un `bssid` unicast facultatif, unique dans l’arbre, et un usage facultatif `purpose` (`main`, `iot`, `guest`), l’ancien emplacement de ce que dit `wifi.networks`. Une seule radio peut omettre `band_ghz` : elle liste les noms et BSSID dont la bande n’est pas encore connue, sans norme, débit ni largeur. Voir [l’exemple](#radios-dune-borne). |
| `wifi.networks` | À quoi sert chaque réseau Wi-Fi, dit une seule fois sur le routeur ou la passerelle pour toutes les bornes placées dessous : 128 au plus. Un réseau a un `ssid`, un usage facultatif `purpose` (`main`, `secondary`, `iot`, `guest`, `custom`), pour `custom` seulement un `label` facultatif avec vos mots (40 caractères), et un objectif facultatif `goal` (`stability`, `mobility`, `throughput`, `compatibility`). Sur une borne, une entrée dit que ce nom y est un autre réseau. Voir [les réseaux](#à-quoi-servent-les-réseaux). |
| `wifi.mesh_role`, `backhaul` | Place d’un routeur, d’une passerelle ou d’une borne dans un maillage (`controller`, `agent`, `standalone`) et sa liaison vers le réseau (`wired`, `wireless`). |
| `wifi.broadcast_ssids`, `wifi.radios` en BSSID | Ancienne forme, toujours lue : une liste de SSID, et des radios données par un `bssid` unicast avec une bande `band_ghz` facultative. Elle désigne les mêmes radios ; un export écrit la forme ci-dessus, sauf pour une ancienne déclaration que cette forme ne peut pas contenir (plus de 16 entrées sur une radio), réécrite sous cette ancienne forme. Ne donnez pas les deux formes pour un même équipement. |
| `wifi.reported_ap_name` | Noms que le routeur donne à cette borne pour ses clients, quand ils diffèrent du nom de l’équipement : un par ligne, 480 caractères au plus en tout. |
| `wifi.access_point_unknown` | Booléen, faux par défaut. Pour un client connu seulement sur le réseau de son routeur : aucune source ne donne sa borne et le panneau ne propose plus de le placer. Le placer sous une borne efface ce choix. |
| `home_assistant.device_id`, `area_id`, `label_ids` | Identifiant d’appareil du registre, identifiant de pièce et liste d’identifiants d’étiquettes. |
| `sources.router_tracker.entity_id`, `router` | Traceur du client et clé du routeur qui fournit cette observation. |
| `sources.ssid`, `bssid`, `network_max_age` | Entités des capteurs SSID/BSSID et âge maximal de l’observation (1–604800, 300 par défaut). Un tracker du routeur plus ancien ne compte plus ; un capteur SSID ou BSSID garde sa valeur tant que son entité est disponible, car les intégrations en push ne la republient qu’à son changement. |
| `sources.connectivity.entity_id`, `provider`, `max_age`, `kuma_mode` | Capteur de connectivité, fournisseur (`entity`, `ping_entity`, `uptime_kuma`, `mqtt`), validité (1–604800, 300 par défaut) et portée Kuma (`reachability` ou `service`). |
| `sources.services`, `power`, `power_switch`, `traffic` | Liste des capteurs d’état Kuma des services, capteur de puissance, interrupteur d’alimentation et capteur du trafic sur le lien parent. |
| `supervision.tracking` | Suivi de l’équipement : `supervise` (par défaut, omis), `observe` (mesures gardées, son absence n’ouvre pas d’incident) ou `ignore` (fiche gardée hors de l’arbre actif). |
| `supervision.importance`, `strict`, `sleepy` | Importance (`normal` par défaut, `critical`), mode strict et équipement intermittent (deux booléens, faux par défaut). |
| `supervision.absence_alert_minutes`, `supervision.absence_notify_target` | Délai en minutes (1–43200, zéro désactive l’alerte individuelle, omettre le champ applique la règle héritée, puis l’alerte des équipements importants), destinataire `notify.*` facultatif. Par défaut, les destinataires communs (**Configuration → Alertes**), sinon une notification dans HA. |
| `supervision.absence_notify_recovery` | Booléen, désactivé par défaut. Prévenir aussi au retour en ligne après une alerte. |
| `supervision.expected_checkin_interval`, `checkin_tolerance`, `grace_period` | Intervalle de présence attendu (1–604800), tolérance de retard (0–604800) et délai de grâce (0–86400). Omettez-les pour utiliser les valeurs du moteur. |

## Radios d’une borne

Un routeur, une passerelle ou une borne dit ce qu’il diffuse : chaque radio avec sa bande, et chaque nom de réseau avec les radios qui le portent. La norme, le débit, la largeur de canal et le BSSID sont facultatifs ; laissez de côté ce que vous ne connaissez pas plutôt que de le deviner.

```yaml
access-point:
  name: Borne
  role: access_point
  uplink: {parent: office-switch, type: ethernet}
  wifi:
    mesh_role: standalone
    radios:
      - band_ghz: 2.4
        standard: wifi6
        max_rate_mbps: 574
        networks:
          - {ssid: Lab}
          - {ssid: Lab-IoT}
      - band_ghz: 5
        standard: wifi6
        max_rate_mbps: 2402
        channel_width_mhz: 80
        networks:
          - {ssid: Lab, bssid: "02:00:00:00:00:10"}
```

Ce que les clients y gagnent, sans que rien ne soit écrit sur eux : un client vu sur `Lab-IoT` est en 2,4 GHz, puisque ce nom n’est déclaré que sur une bande ; un client vu sur un nom qu’une seule borne déclare est placé sous cette borne ; un client qui rapporte le BSSID `02:00:00:00:00:10` est sur la radio Wi-Fi 6 à 2 402 Mbit/s. Un BSSID laissé vide se remplit seul quand un client le rapporte sans ambiguïté. Le panneau modifie la même déclaration dans la fenêtre **Radios et réseaux Wi-Fi** de la fiche de l’équipement.

## À quoi servent les réseaux

Un réseau est un nom dans le réseau d’un routeur, quel que soit le nombre de bornes qui le diffusent. Son usage se dit une seule fois, sur ce routeur :

```yaml
router:
  name: Router
  role: router
  wifi:
    networks:
      - {ssid: Lab, purpose: main, goal: mobility}
      - {ssid: Lab-IoT, purpose: iot, goal: stability}
      - {ssid: Lab-Cameras, purpose: custom, label: Cameras}
```

Les bandes, BSSID, normes et largeurs restent sur les radios de chaque borne. Une borne qui liste un nom dans son propre `wifi.networks` dit que ce nom y est un autre réseau. Un `purpose` écrit sur les radios, comme le faisaient les versions précédentes, est toujours lu : il vaut tant que l’usage n’a pas été dit une fois pour toutes, et le panneau pose la question quand des bornes ne sont pas d’accord. Le panneau modifie cela dans la vue **Réseaux** de l’onglet **Wi-Fi**.

Un export laisse de côté une valeur égale à sa valeur par défaut (`role: device`, `type: unknown`, un booléen à faux, une importance normale) : un arbre enregistré depuis un formulaire s’exporte comme le même arbre écrit à la main.

## Aperçu et validation

La fusion associe chaque nœud fourni à son identité et remplace sa définition complète. Les équipements omis restent présents. L’aperçu ne nomme que les vrais changements : une valeur par défaut écrite ou omise n’en est pas un. Vérifiez les champs signalés comme effacés avant de confirmer. En fusion, omettre l’observateur conserve le réglage actuel ; `observer: null` l’efface. Le remplacement utilise tout l’arbre fourni. Si la configuration change entre l’aperçu et la confirmation, relancez l’aperçu.

Le schéma valide la structure dans votre éditeur YAML. L’aperçu vérifie aussi les références, les conflits d’identité, les cycles et les règles réseau. Téléchargez l’export actuel avant édition. Les réglages WAN et exclusions de découverte font partie de la sauvegarde complète des paramètres.

## Champs de l’inventaire

[Exemple YAML testé](../examples/tree/inventory.yaml) · [Guide de l’inventaire](inventaire-reseau.md)

`network.mac_addresses` contient les MAC d’interface normalisées en minuscules : elles identifient l’équipement, et `network.ip` suit l’adresse que les sources donnent pour elles (une adresse saisie est remplacée dès qu’une source en signale une). `network.unmanaged: true` déclare un équipement sans adresse propre, comme un switch non manageable : il n’est jamais signalé comme sans adresse MAC ou IP. `home_assistant.inventory_entities` sélectionne les entités facultatives (`presence`, `band`, `access_point`). Les exports écrivent le suivi dans `supervision.tracking`. Les documents écrits avant la 2026.12.0.3 restent lus : `supervision.importance: ignored` vaut `observe`, et `home_assistant.inventory_hidden: true` vaut `ignore`. `sources.inventory_tracker` désigne un tracker réseau externe de l’appareil HA associé.
