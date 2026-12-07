# Arbre de topologie en YAML

[English](../tree-yaml.md) · [Schéma pour éditeur](../tree.schema.json) · [YAML des cartes Lovelace](cartes.md)

Dans **Administration → Import et export YAML**, configurez les équipements et leurs liaisons physiques. Trois exemples sont validés et importés par les tests : [arbre minimal](../examples/tree/minimal.yaml), [switch et borne Wi-Fi](../examples/tree/ethernet.yaml) et [serveur avec plusieurs sondes](../examples/tree/monitored.yaml). Remplacez les entités de démonstration par celles de votre instance.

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
| `network.ip`, `hostname`, `router`, `subnets` | IPv4, nom d’hôte, clé du routeur logique d’un client et liste de sous-réseaux LAN au format CIDR IPv4 pour un routeur ou une passerelle. |
| `wifi.subnets`, `usual_ssid`, `broadcast_ssids` | Liste de sous-réseaux servant à estimer le rattachement, SSID habituel du client et liste de SSID diffusés par le routeur ou la borne. Entourez les SSID numériques de guillemets. Maximum 32 octets UTF-8 par SSID. |
| `wifi.radios`, `reported_ap_name` | Liste de radios avec un `bssid` unicast et une bande numérique facultative `band_ghz` (2.4, 5 ou 6). Nom de borne pour le rapprochement avec la valeur remontée par le routeur. |
| `wifi.access_point_unknown` | Booléen, faux par défaut. Pour un client connu seulement sur le réseau de son routeur : aucune source ne donne sa borne et le panneau ne propose plus de le placer. Le placer sous une borne efface ce choix. |
| `home_assistant.device_id`, `area_id`, `label_ids` | Identifiant d’appareil du registre, identifiant de pièce et liste d’identifiants d’étiquettes. |
| `sources.router_tracker.entity_id`, `router` | Traceur du client et clé du routeur qui fournit cette observation. |
| `sources.ssid`, `bssid`, `network_max_age` | Entités des capteurs SSID/BSSID et âge maximal de l’observation (1–604800, 300 par défaut). Un tracker du routeur plus ancien ne compte plus ; un capteur SSID ou BSSID garde sa valeur tant que son entité est disponible, car les intégrations en push ne la republient qu’à son changement. |
| `sources.connectivity.entity_id`, `provider`, `max_age`, `kuma_mode` | Capteur de connectivité, fournisseur (`entity`, `ping_entity`, `uptime_kuma`, `mqtt`), validité (1–604800, 300 par défaut) et portée Kuma (`reachability` ou `service`). |
| `sources.services`, `power`, `power_switch`, `traffic` | Liste des capteurs d’état Kuma des services, capteur de puissance, interrupteur d’alimentation et capteur du trafic sur le lien parent. |
| `supervision.tracking` | Suivi de l’équipement : `supervise` (par défaut, omis), `observe` (mesures gardées, son absence n’ouvre pas d’incident) ou `ignore` (fiche gardée hors de l’arbre actif). |
| `supervision.importance`, `strict`, `sleepy` | Importance (`normal` par défaut, `critical`), mode strict et équipement intermittent (deux booléens, faux par défaut). |
| `supervision.absence_alert_minutes`, `supervision.absence_notify_target` | Délai en minutes (1–43200, zéro désactive l’alerte individuelle, omettre le champ applique la règle héritée), destinataire `notify.*` facultatif. Par défaut, notification persistante dans HA. |
| `supervision.absence_notify_recovery` | Booléen, désactivé par défaut. Prévenir aussi au retour en ligne après une alerte. |
| `supervision.expected_checkin_interval`, `checkin_tolerance`, `grace_period` | Intervalle de présence attendu (1–604800), tolérance de retard (0–604800) et délai de grâce (0–86400). Omettez-les pour utiliser les valeurs du moteur. |

## Aperçu et validation

La fusion associe chaque nœud fourni à son identité et remplace sa définition complète. Les équipements omis restent présents. Vérifiez les champs signalés comme effacés avant de confirmer. En fusion, omettre l’observateur conserve le réglage actuel ; `observer: null` l’efface. Le remplacement utilise tout l’arbre fourni. Si la configuration change entre l’aperçu et la confirmation, relancez l’aperçu.

Le schéma valide la structure dans votre éditeur YAML. L’aperçu vérifie aussi les références, les conflits d’identité, les cycles et les règles réseau. Téléchargez l’export actuel avant édition. Les réglages WAN et exclusions de découverte font partie de la sauvegarde complète des paramètres.

## Inventaire réseau (.71)

[Exemple YAML testé](../examples/tree/inventory.yaml) · [Guide de l’inventaire](inventaire-reseau.md)

`network.mac_addresses` contient les MAC d’interface normalisées en minuscules : elles identifient l’équipement, et `network.ip` suit l’adresse que les sources donnent pour elles (une adresse saisie est remplacée dès qu’une source en signale une). `network.unmanaged: true` déclare un équipement sans adresse propre, comme un switch non manageable : il n’est jamais signalé comme sans adresse MAC ou IP. `home_assistant.inventory_entities` sélectionne les entités facultatives (`presence`, `band`, `access_point`). Les exports écrivent le suivi dans `supervision.tracking`. Les documents écrits avant la 2026.12.0.3 restent lus : `supervision.importance: ignored` vaut `observe`, et `home_assistant.inventory_hidden: true` vaut `ignore`. `sources.inventory_tracker` désigne un tracker réseau externe de l’appareil HA associé.
