# Centre réseau

[![Home Assistant Core 2026.12.4](https://img.shields.io/badge/Home_Assistant_Core-2026.12.4-1687ad)](../../hacs.json) [![Version](https://img.shields.io/github/v/release/fbonelle/ha_network_center?label=Version&color=176b77)](https://github.com/fbonelle/ha_network_center/releases/latest) [![Tests](https://github.com/fbonelle/ha_network_center/actions/workflows/ci.yml/badge.svg)](https://github.com/fbonelle/ha_network_center/actions/workflows/ci.yml) [![Validation](https://github.com/fbonelle/ha_network_center/actions/workflows/validate.yml/badge.svg)](https://github.com/fbonelle/ha_network_center/actions/workflows/validate.yml) [![Licence : GPL v3](https://img.shields.io/badge/Licence-GPLv3-34566b)](../../LICENSE)

<p align="center"><img src="../assets/ha_network_center.svg" alt="Centre réseau" width="120"></p>

[English](../../README.md) · **Français**

**Visualisez votre réseau domestique dans Home Assistant.** Suivez le chemin jusqu’à un équipement, identifiez sa borne Wi-Fi lorsque la radio est connue et repérez les appareils touchés par une panne.

Déclarez vos équipements et leurs liaisons, puis choisissez les entités qui disent si chacun répond. Le Centre réseau suit à partir de là les adresses, les rattachements Wi-Fi, les incidents et la qualité, dans un panneau latéral ou sur votre propre tableau de bord avec **douze cartes Lovelace indépendantes**. Il lit ce que Home Assistant connaît déjà et ne modifie rien sur vos équipements réseau.

[![Ouvrir le dépôt du Centre réseau dans le Marketplace](https://my.home-assistant.io/badges/marketplace_repository.svg)](https://my.home-assistant.io/redirect/marketplace_repository/?owner=fbonelle&repository=ha_network_center&category=integration)

[Installer](#installation) · [Choisir une carte](#card-catalogue) · [Guide utilisateur](user-guide.md) · [Galerie](#captures-décran)

| Suivre le chemin vers un appareil | Consulter un équipement dans sa branche |
| --- | --- |
| <a href="../screenshots/diagram-card-fr.jpg"><img src="../screenshots/diagram-card-fr.jpg" alt="Suivre le chemin vers un appareil" width="410"></a> | <a href="../screenshots/tree-detail-fr.jpg"><img src="../screenshots/tree-detail-fr.jpg" alt="Consulter un équipement dans sa branche" width="410"></a> |

| Je veux… | Par où commencer |
| --- | --- |
| Retrouver un appareil, même sans fiche HA | [Inventaire et découverte DHCP/ARP](inventaire-reseau.md) |
| Retrouver un changement d’équipement, d’adresse ou de borne Wi-Fi | [Changements du réseau](inventaire-reseau.md#changements-du-réseau) |
| Régler la découverte, les événements, les notifications et la supervision | [Commandes réseau](inventaire-reseau.md#découverte-et-supervision) |
| Décrire le câblage, les bornes et les vitesses | [Arbre YAML et exemples testés](arbre-yaml.md) |
| Déclarer ce que diffuse une borne ou les ports d’un switch | [Radios et réseaux Wi-Fi](user-guide.md#radios-et-réseaux-wi-fi-dune-borne) · [Ports d’un switch](user-guide.md#ports-dun-switch-et-débit-de-bout-en-bout) |
| Savoir quelles adresses sont prises, réservées ou libres | [Plan d’adressage](user-guide.md#plan-dadressage) |
| Savoir ce qui s’arrête si un switch ou une borne tombe en panne | [Ce qui s’arrête avec un équipement](user-guide.md#ce-qui-sarrête-avec-un-équipement) |
| Parcourir tout le réseau avec les doigts | [Les cinq vues](user-guide.md#onglet-réseau--les-cinq-vues) |
| Imprimer mon réseau, pour le jour d’une panne | [Le réseau sur papier](user-guide.md#dossier-du-reseau) |
| Savoir quel équipement attend une mise à jour | [Mises à jour des équipements](user-guide.md#mises-à-jour-des-équipements) |
| Supprimer un appareil pour de bon | [Supprimer un équipement](user-guide.md#supprimer-un-équipement) |
| Construire mon tableau de bord | [Catalogue, options et YAML des douze cartes](cartes.md) |
| Savoir pourquoi une branche est en panne | [Supervision, incidents et maintenance](user-guide.md) |
| Être prévenu quand un équipement important ou Internet tombe en panne | [Notifications](user-guide.md#notifications) |
| Voir un second réseau, ou ce que mon routeur ne dit pas | [Agents](user-guide.md#agents) |
| Savoir quelle borne sert un client que le routeur ne sait pas placer, et comment mes réseaux Wi-Fi sont protégés | [Écouteurs Wi-Fi](user-guide.md#écouteurs-wi-fi) |
| Améliorer mon Wi-Fi : canaux, largeurs, appareils qui captent mal | [Conseils Wi-Fi](user-guide.md#conseils-wi-fi) |
| Juger une liaison Wi-Fi ou un hôte lent | [Qualité du lien](user-guide.md#qualité-du-lien) |
| Consulter la qualité du LAN et d’Internet | [Qualité du réseau](user-guide.md#qualité-du-réseau) |
| Résumer ma semaine, et la recevoir sur mon téléphone | [La semaine en une page](user-guide.md#la-semaine-en-une-page) |
| Savoir si un équipement a été stable ce mois-ci | [Les 30 derniers jours d’un équipement](user-guide.md#les-30-derniers-jours-dun-équipement) |

## Fonctionnalités

**Décrire votre réseau**

- **Arbre physique du réseau.** Déclarez passerelles, routeurs, switches, bornes Wi-Fi, serveurs et appareils, chacun avec son parent, sa liaison filaire, Wi-Fi ou maillée et, pour un câble, sa vitesse. Une liaison laissée non déclarée est détectée d’après ce que disent le routeur et les lectures radio, et gardée pendant l’absence de l’appareil. Associez chaque fiche à son appareil Home Assistant et choisissez les entités qui disent s’il répond. [Référence YAML de l’arbre et exemples testés](arbre-yaml.md)
- **Bornes et switches.** Déclarez ce que diffuse une borne (radios, bandes, normes Wi-Fi, noms de réseau et BSSID, place dans le maillage) et les ports d’un switch. La fiche d’un équipement donne alors son **débit de bout en bout** : la plus petite capacité déclarée sur son chemin. [Radios et réseaux Wi-Fi](user-guide.md#radios-et-réseaux-wi-fi-dune-borne) · [Ports d’un switch et débit de bout en bout](user-guide.md#ports-dun-switch-et-débit-de-bout-en-bout)
- **Import, export et sauvegarde.** Prévisualisez un arbre YAML avant de le fusionner ou de remplacer le vôtre, exportez-le, téléchargez ou restaurez la sauvegarde complète des réglages.
- **Mises à jour des équipements.** Au même endroit, quels équipements ont une version plus récente, d’après les entités de mise à jour de Home Assistant. Rien ne s’installe d’ici. [Mises à jour des équipements](user-guide.md#mises-à-jour-des-équipements)
- **Le réseau sur papier.** Imprimez un dossier, ou partagez-le en PDF depuis un téléphone : dans quel ordre redémarrer, ce qui est branché où, les réseaux Wi-Fi et les adresses, jamais un mot de passe. [Le réseau sur papier](user-guide.md#dossier-du-reseau)

**Trouver et identifier les appareils**

- **Inventaire.** Réunissez le registre Home Assistant, les traceurs des routeurs, le cache DHCP et la table ARP locale. Passez en revue les nouveaux appareils l’un après l’autre, rattachez les signalements secondaires à leur équipement, fusionnez les doublons et choisissez pour chaque fiche de la superviser, de l’observer ou de l’ignorer. Un téléphone qui a changé d’adresse MAC est reconnu, et vous confirmez. Comparez un jour à un autre et exportez le résultat en CSV. [Guide de l’inventaire](inventaire-reseau.md)
- **Suppression.** Supprimez un appareil et le Centre réseau oublie tout ce qu’il en savait. La fenêtre dit d’abord ce qui part, ce qui en dépend et quelles automatisations et quels tableaux de bord l’utilisent. [Supprimer un équipement](user-guide.md#supprimer-un-équipement)
- **Découverte.** Lancez un balayage à la demande ou toutes les cinq minutes, avec en option des événements Home Assistant et une notification qui dit ce qu’est un nouvel appareil : son fabricant, son Wi-Fi, ses adresses. Choisissez dans **Configuration → Sources réseau** quelles méthodes de découverte et quelles intégrations installées fournissent des données.
- **Adresses.** L’adresse MAC identifie un équipement et son adresse IP suit ce que rapportent les sources. Des sondes facultatives, toutes désactivées par défaut, complètent le tableau : le **balayage des adresses** trouve les appareils qu’aucune source ne signale, le **DNS inverse** propose un nom aux équipements encore nommés par leur adresse MAC, et les **sondes d’identification** demandent aux appareils eux-mêmes leur nom (mDNS, NetBIOS) et leur fabricant et modèle (SNMP, en lecture seule). Le fabricant et le modèle sont remplis depuis la source la plus précise. [Comment les adresses sont lues](user-guide.md#adresses--mac-ip-et-balayage)
- **Plan d’adressage.** Déclarez les plages DHCP et statiques de chaque réseau. Les réservations sont lues sur le routeur quand son intégration les donne, déclarées sinon. Voyez sur une grille les adresses occupées et libres, et ce qui contredit vos déclarations : un équipement supervisé sans réservation, une adresse fixe qui a changé, une adresse tenue par deux fiches. [Plan d’adressage](user-guide.md#plan-dadressage)
- **Impact d’une panne.** Voyez ce qui s’arrête avec chaque équipement : les appareils coupés, ceux qu’une autre borne pourrait reprendre, ceux qui restent sans Internet, et ce qui pourrait empêcher Home Assistant de vous prévenir. [Ce qui s’arrête avec un équipement](user-guide.md#ce-qui-sarrête-avec-un-équipement)

**Suivre le Wi-Fi**

- **Clients par borne et par bande**, chaque information avec son origine : mesurée, nommée par le routeur, déduite du nom du réseau ou dernière connue. Les appareils qui répondent sans qu’on sache où ils sont rattachés (un client Wi-Fi sans sa borne, un client sur un câble sans savoir où, un appareil dont personne ne connaît la liaison) se placent dans une seule fenêtre qui pose à chacun sa question, ou en collant la liste des clients d’un routeur ou d’une borne. Une borne que votre routeur nomme et que personne ne connaît fait l’objet d’une seule question, pour tous ses appareils. [Rattacher des clients](user-guide.md#rattacher-des-clients-au-réseau)
- **Agents (optionnels).** Un petit service Docker sur une autre machine (un PC, un NAS, un Raspberry Pi) voit les appareils autour de lui, sur votre réseau ou sur un second, quel que soit le routeur : qui est là, qui arrive, les noms que les appareils annoncent, si un équipement répond. Chaque fonction s’allume depuis Centre réseau, et une seconde maison qui utilise les mêmes adresses n’est jamais confondue avec la vôtre. Il parle par votre serveur MQTT, ou par une connexion directe chiffrée. [Agents](user-guide.md#agents) · [Installer un agent](../../agent/README.fr.md)
- **Écoute Wi-Fi (optionnelle).** Un agent avec une carte Wi-Fi libre qui ne fait qu’écouter dit quelle borne sert les clients que votre routeur ne sait pas placer, en 2,4, 5 et 6 GHz. D’après les balises qu’il entend, la fiche d’une borne montre comment chaque réseau est protégé, la charge de chaque radio et les aides à l’itinérance qu’elle offre ; un réseau laissé ouvert, ou protégé différemment selon les bornes, figure parmi les incohérences, et une radio qui change de canal est racontée dans le Journal. La fiche d’un appareil dit quelle génération Wi-Fi et quelles bandes il sait utiliser. [Écouteurs Wi-Fi](user-guide.md#écouteurs-wi-fi) · [Ce que la carte doit savoir faire](../../agent/README.fr.md#écoute-wi-fi)
- **Conseils Wi-Fi.** Voyez chaque bande dessinée à l’échelle d’après ce qu’entendent les écouteurs Wi-Fi, et ce qu’il faudrait changer : canaux trop larges, réseaux au même endroit, appareils qui captent mal. Un écouteur peut aussi analyser les canaux quand vous le demandez : l’occupation de chacun, voisins compris, et si le 40 MHz peut rester en 2,4 GHz. [Conseils Wi-Fi](user-guide.md#conseils-wi-fi)
- **Qualité du lien.** Le signal Wi-Fi avec son niveau, le débit négocié par la radio, et le temps de réponse de la sonde de l’hôte avec ses 24 dernières heures. [Qualité du lien](user-guide.md#qualité-du-lien)

**Superviser**

- **Des états qui disent pourquoi.** En ligne, hors ligne, injoignable derrière un parent en panne, en veille, en maintenance, éteint exprès ou sans nouvelles, vus depuis l’observateur que vous choisissez. Un appareil connu par ses trackers est présent ou absent selon le plus direct d’entre eux : la liste des clients du routeur, puis un balayage du réseau, puis une position. L’accessibilité, la puissance et le trafic d’un lien viennent des entités que vous sélectionnez ; la connectivité, les débits et la latence d’Internet ont leurs propres sources.
- **Incidents.** Une panne avérée ouvre un seul incident pour sa cause et la branche qui en dépend, avec une gravité. Parcourez les incidents actifs et résolus, déclarez un appareil éteint exprès, ou mettez en maintenance un appareil, une branche ou tout le réseau.
- **Alertes.** L’ossature, les équipements critiques et l’accès Internet vous préviennent sans rien régler : choisissez votre téléphone, et des heures silencieuses si vous voulez. Ce qui tombe ensemble fait un seul message, et un téléphone injoignable est recontacté. Des règles par équipement, étiquette, pièce ou réseau décident pour les autres, et ajoutent les avis de reconnexion et un récapitulatif quotidien. [Notifications](user-guide.md#notifications)
- **Pas de surprise après un réglage.** Avant d’enregistrer un changement dans la façon de lire ou de suivre un équipement, le panneau annonce son effet : l’état que prendra l’équipement et ce que devient son incident.
- **Seuils.** Ce qui compte comme un bon signal, une réponse lente, un appareil instable ou une période dégradée se règle dans **Configuration → Seuils**. [Seuils](user-guide.md#seuils)

**Revenir en arrière**

- **Journal.** Une page par jour : pannes, disponibilité, Internet, interventions, changements de Wi-Fi et d’adresse, découvertes, tendances, et ce qui a été fait aux réglages et par les mécanismes de découverte. Un bouton résume la semaine, que vous pouvez aussi recevoir sur votre téléphone. [La semaine en une page](user-guide.md#la-semaine-en-une-page)
- **Les 30 derniers jours d’un équipement.** Sa part de temps en ligne, ses coupures jour par jour, ses bornes et son signal, dans sa fiche. [Les 30 derniers jours d’un équipement](user-guide.md#les-30-derniers-jours-dun-équipement)
- **Qualité du réseau.** Disponibilité du réseau local et de l’accès Internet sur 1, 7 ou 30 jours, coupures, latence médiane, trafic moyen et dégradations qui reviennent aux mêmes heures, lus dans ce que Home Assistant enregistre. Un rapport ne lance jamais de test de débit.
- **Diagnostic d’un équipement.** Le chemin amont, chaque service et les 24 dernières heures d’un équipement ; à la demande, un test de l’équipement, de la passerelle, du DNS et du TLS depuis Home Assistant Core. [Diagnostic d’un équipement](user-guide.md#diagnostic-et-historique-dun-équipement)

**À votre façon**

- **Cinq vues du réseau.** Une liste, un explorateur, un schéma, une constellation et une carte qui se dispose toute seule. Les dessins prennent toute la largeur ou tout l’écran ; sur un téléphone, deux doigts les agrandissent et un doigt les déplace. [Les cinq vues](user-guide.md#onglet-réseau--les-cinq-vues)
- **Un panneau latéral et douze cartes Lovelace**, en dix-sept langues, aux couleurs du thème Home Assistant ou de l’intégration, utilisables sur téléphone. [Catalogue des cartes](#card-catalogue)
- **Administration → À faire** réunit ce qui vous attend, une carte par problème, dont la fenêtre le règle : équipements muets depuis des jours, appareils à placer, adresses manquantes, déclarations que le réseau contredit.
- **Des entités et des événements Home Assistant** pour vos automatisations et vos tableaux de bord. [Ce que le Centre réseau ajoute à Home Assistant](#ce-que-le-centre-réseau-ajoute-à-home-assistant)

<a id="card-catalogue"></a>

## Quelle carte choisir ?

| Aperçu | Carte et guide | Usage | Type YAML | Accès |
| --- | --- | --- | --- | --- |
| <a href="../screenshots/card-fr.jpg"><img src="../screenshots/card-fr.jpg" alt="Vue d’ensemble" width="145"></a> | [Vue d’ensemble](cartes.md#overview) | État du réseau, bornes et ce qui est à surveiller, avec cinq autres vues en onglets. | [`custom:network-center-overview-card`](cartes.md#yaml-overview) | Admin |
| <a href="../screenshots/home-fr.jpg"><img src="../screenshots/home-fr.jpg" alt="Vue d’ensemble sans onglets" width="145"></a> | [Vue d’ensemble sans onglets](cartes.md#overview) | La synthèse du réseau seule : les bornes et ce qui est à surveiller. | [`custom:network-center-home-card`](cartes.md#yaml-home) | Admin |
| <a href="../screenshots/panel-infrastructure-fr.png"><img src="../screenshots/panel-infrastructure-fr.png" alt="Infrastructure" width="145"></a> | [Infrastructure](cartes.md#infrastructure) | Lire l’ossature du réseau avec ses adresses MAC et IP. | [`custom:network-center-infrastructure-card`](cartes.md#yaml-infrastructure) | Admin |
| <a href="../screenshots/list-fr.jpg"><img src="../screenshots/list-fr.jpg" alt="Liste des équipements" width="145"></a> | [Liste des équipements](cartes.md#list) | Retrouver un appareil dans sa branche physique. | [`custom:network-center-tree-card`](cartes.md#yaml-list) | Admin |
| <a href="../screenshots/diagram-card-fr.jpg"><img src="../screenshots/diagram-card-fr.jpg" alt="Schéma" width="145"></a> | [Schéma](cartes.md#diagram) | Suivre une liaison ou localiser une panne. | [`custom:network-center-diagram-card`](cartes.md#yaml-diagram) | Admin |
| <a href="../screenshots/network-map-fr.png"><img src="../screenshots/network-map-fr.png" alt="Constellation du réseau" width="145"></a> | [Constellation du réseau](cartes.md#network-map) | Voir tout le réseau, chaque appareil autour de son concentrateur. | [`custom:network-center-constellation-card`](cartes.md#yaml-network-map) | Admin |
| <a href="../screenshots/network-graph-fr.png"><img src="../screenshots/network-graph-fr.png" alt="Carte du réseau" width="145"></a> | [Carte du réseau](cartes.md#network-graph) | Déplacer et zoomer tout le réseau du doigt. | [`custom:network-center-map-card`](cartes.md#yaml-network-graph) | Admin |
| <a href="../screenshots/explorer-fr.png"><img src="../screenshots/explorer-fr.png" alt="Explorateur réseau" width="145"></a> | [Explorateur réseau](cartes.md#network-explorer) | Suivre une branche, du routeur au client. | [`custom:network-center-explorer-card`](cartes.md#yaml-network-explorer) | Admin |
| <a href="../screenshots/wifi-fr.jpg"><img src="../screenshots/wifi-fr.jpg" alt="Wi-Fi" width="145"></a> | [Wi-Fi](cartes.md#wifi) | Retrouver les clients de chaque borne. | [`custom:network-center-wifi-card`](cartes.md#yaml-wifi) | Admin |
| <a href="../screenshots/incidents-fr.jpg"><img src="../screenshots/incidents-fr.jpg" alt="Incidents" width="145"></a> | [Incidents](cartes.md#incidents) | Identifier la cause, la sévérité et l’impact. | [`custom:network-center-incidents-card`](cartes.md#yaml-incidents) | Admin |
| <a href="../screenshots/conflicts-fr.jpg"><img src="../screenshots/conflicts-fr.jpg" alt="Incohérences réseau" width="145"></a> | [Incohérences réseau](cartes.md#incohérences-et-sources-wi-fi) | Examiner les écarts entre configuration et observations. | [`custom:network-center-conflicts-card`](cartes.md#yaml-conflicts) | Admin |
| <a href="../screenshots/summary-fr.jpg"><img src="../screenshots/summary-fr.jpg" alt="Synthèse du foyer" width="145"></a> | [Synthèse du foyer](cartes.md#summary) | Vérifier le réseau local et Internet avec un compte du foyer. | [`custom:network-center-summary-card`](cartes.md#yaml-summary) | Foyer |

Les onze cartes du réseau nécessitent un compte administrateur. Par défaut, la synthèse du foyer lit les capteurs LAN et WAN accessibles au compte connecté. Sélectionner une branche avec `root` nécessite un accès administrateur aux données du réseau. [YAML de chaque carte](cartes.md#card-yaml) · [Options et valeurs par défaut](cartes.md#options-et-valeurs-par-défaut)

## Panneau latéral

Le panneau est activé par défaut. Pour le retirer de la barre latérale, ouvrez **Paramètres → Appareils et services → Centre réseau → Configurer → Affichage** et désactivez **Afficher Centre réseau dans la barre latérale**. Le réglage prend effet sans redémarrage. Les cartes Lovelace et la supervision restent actives, et la carte de l’intégration dans **Paramètres → Appareils et services** ouvre toujours le panneau.

Ouvrez **Centre réseau** avec un compte administrateur. Le panneau compte neuf onglets. Un clic dans un onglet ne fait jamais quitter cet onglet : un équipement ouvre sa fiche à côté de la vue ou dans une fenêtre par-dessus. [Guide du panneau latéral](user-guide.md#utiliser-le-panneau-latéral)

| Onglet | Ce que vous y trouvez |
| --- | --- |
| **Vue d’ensemble** | L’état du réseau, puis ce qui est à surveiller, quand il y a quelque chose (équipements qui ne répondent pas, équipements sans nouvelles, ce qui reste à faire, appareils à trier), les sources d’information et si chacune répond, et les bornes avec leur nombre de clients. |
| **Infrastructure** | L’ossature en tableau (passerelles, routeurs, switches, bornes) avec les adresses, les liaisons montantes et ce que porte chaque équipement, le plan d’adressage de chaque réseau et les points faibles : ce qui s’arrête avec chaque équipement. |
| **Réseau** | Tout le réseau en cinq vues : Liste, Explorateur, Schéma, Constellation et Carte. |
| **Wi-Fi** | Les clients par borne et par bande, avec leur signal, et les conseils sur les canaux et les signaux. |
| **Qualité** | Disponibilité, coupures, latence et trafic sur 1, 7 ou 30 jours. |
| **Incidents** | Les pannes actives et résolues avec leur cause, leur gravité et leur impact. |
| **Journal** | Ce qui s’est passé sur le réseau, jour par jour, la semaine en une page, et ce qui a changé entre deux jours. |
| **Administration** | **À faire**, **Appareils** (une seule liste de tous les appareils : à trier, un par un ou plusieurs à la fois, configurés, ignorés, avec la découverte, ce qui est en pause, les mises à jour et les appareils à placer) et **Import et sauvegarde**. |
| **Configuration** | **Supervision**, **Découverte**, **Sources réseau**, **Agents**, **Notifications**, **Seuils** et **Affichage**. Ces réglages valent pour tous les utilisateurs. |

## Architecture

Deux choses seulement sont indispensables : Home Assistant et le Centre réseau. Tout le reste ajoute à ce qu’il voit, et peut être ajouté ou laissé de côté à tout moment.

<a href="../assets/architecture-fr.svg"><img src="../assets/architecture-fr.svg" alt="Architecture du Centre réseau : Home Assistant et le Centre réseau sont indispensables, le panneau, les cartes et l’historique sont inclus, l’intégration du routeur, la supervision, les questions au réseau, le serveur MQTT, les agents et les écouteurs Wi-Fi sont optionnels" width="880"></a>

| Brique | En avez-vous besoin ? | Ce qu’elle apporte |
| --- | --- | --- |
| **Home Assistant et le Centre réseau** | Indispensable | L’arbre de votre réseau, l’inventaire, la supervision, le panneau et les cartes. |
| **Ce que Home Assistant sait déjà, et Recorder** | Inclus | Les appareils, les adresses qu’il voit, et l’historique que lisent le Journal et le rapport de qualité. |
| **L’intégration de votre routeur** | Optionnel, conseillé | Qui est connecté et, quand elle le dit, la borne et la bande de chaque client. |
| **La supervision** (Ping, Uptime Kuma ou tout capteur de connectivité) | Optionnel, conseillé pour être prévenu des pannes | Si chaque équipement répond. |
| **Les mesures** (débit et latence Internet, trafic, consommation) | Optionnel | L’accès Internet, le rapport de qualité et les chiffres d’un équipement. |
| **Les questions au réseau** (balayage des adresses, DNS inverse, mDNS, NetBIOS, SNMP) | Optionnel, éteint au départ | Les appareils qu’aucune source ne signale, et le nom, le fabricant et le modèle que les appareils donnent eux-mêmes. |
| **Un agent**, une image Docker pour une machine Linux, x86 ou ARM (64 bits) | Optionnel | Un autre réseau, ou ce que votre routeur ne dit pas. Il parle par votre serveur MQTT ou par une connexion directe chiffrée. |
| **L’écoute Wi-Fi**, par un agent qui a une carte Wi-Fi libre et compatible avec le mode moniteur, ou un autre appareil qui suit [le même contrat](../listener-contract.md) | Optionnel | Quelle borne sert vraiment chaque client, et l’occupation des canaux. |
| **Un serveur MQTT** | Optionnel | Seulement pour les agents et les écouteurs qui passent par lui. |
| **L’application Home Assistant** sur votre téléphone | Optionnel | Les notifications sur votre téléphone. Sans elle, Home Assistant les affiche. |

[Intégrations prises en charge](#intégrations-prises-en-charge) · [Agents](user-guide.md#agents) · [Écouteurs Wi-Fi](user-guide.md#écouteurs-wi-fi)

## Prérequis

- **Home Assistant Core 2026.12.4** ou plus récent. Chaque version est testée sur la version de Core désignée par ses trois premiers nombres.
- Un compte administrateur.
- L’intégration **Recorder**, incluse dans la configuration par défaut de Home Assistant : le Journal, le rapport de qualité et les historiques sur 24 heures sont lus dans ce qu’elle enregistre.

## Installation

### Marketplace

1. [Ouvrez le dépôt du Centre réseau dans le Marketplace](https://my.home-assistant.io/redirect/marketplace_repository/?owner=fbonelle&repository=ha_network_center&category=integration), ou ajoutez `https://github.com/fbonelle/ha_network_center` comme dépôt personnalisé de type **Intégration**.
2. Téléchargez **Network Center**, puis redémarrez Home Assistant.
3. [Ajoutez le Centre réseau](https://my.home-assistant.io/redirect/config_flow_start/?domain=ha_network_center). L’intégration enregistre elle-même la ressource des cartes et affiche le panneau latéral par défaut.

La mise à jour des fichiers d’une intégration déjà chargée prend effet après un redémarrage de Core. [Règles de redémarrage du Marketplace](https://contributors.home-assistant.io/marketplace/guides/integrations/#restarts)

### Installation manuelle

1. Téléchargez `ha_network_center-<version>.zip` et sa somme SHA-256 depuis la [dernière version publiée sur GitHub](https://github.com/fbonelle/ha_network_center/releases/latest).
2. [Vérifiez la somme du ZIP](user-guide.md#installer-lintégration), puis copiez `custom_components/ha_network_center` dans le répertoire de configuration de Home Assistant.
3. Redémarrez Home Assistant et [ajoutez le Centre réseau](https://my.home-assistant.io/redirect/config_flow_start/?domain=ha_network_center).

## Configuration

### Où se trouvent les réglages

| Pour… | Ouvrez |
| --- | --- |
| Ajouter, modifier, rattacher ou supprimer un équipement, et choisir son suivi | Le panneau, **Administration → Appareils**. Les appareils trouvés par la découverte attendent sous **À trier** ; **Ajouter une fiche…** ouvre une fiche vierge. |
| Choisir l’observateur | Le panneau, **Configuration → Supervision** |
| Choisir les sources Internet (WAN), activer ou désactiver une source | Le panneau, **Configuration → Sources réseau** |
| Régler les délais, les règles d’alerte, les seuils, la découverte et les sondes facultatives | Le panneau, **Configuration** |
| Passer par les formulaires de Home Assistant | **Paramètres → Appareils et services → Centre réseau → Configurer** : Équipements, Configurer Internet (WAN), Supervision, Règles d’alerte, Inventaire réseau, Affichage, Sauvegarder et restaurer |

L’**observateur** est la fiche qui représente Home Assistant : les états sont évalués depuis sa place. Pour chaque équipement supervisé, choisissez sa source de présence (un capteur Ping ou un autre capteur de connectivité, une sonde Uptime Kuma, une entité d’un appareil MQTT ou son traceur de routeur) et, si vous le souhaitez, un capteur de puissance et un capteur de trafic pour sa liaison. [Guide de configuration de l’intégration](user-guide.md#configurer-le-réseau)

### Votre premier arbre du réseau

1. Dans **Administration → Appareils**, ajoutez votre routeur comme racine, puis une borne reliée au routeur en filaire. Ajoutez un client Wi-Fi sous cette borne si vous savez qu’elle le sert.
2. Ajoutez l’appareil qui héberge Home Assistant à sa place réelle et choisissez-le comme observateur dans **Configuration → Supervision**. Pour le client Wi-Fi, choisissez comme source de présence une entité de connectivité Ping ou un capteur d’état Uptime Kuma existant.
3. Ouvrez l’onglet **Réseau**, ou ajoutez la carte **Centre réseau · Schéma du réseau** à un tableau de bord, et sélectionnez le client. Vérifiez son chemin, son état et la source nommée dans sa fiche.
4. Ouvrez **Administration → Appareils → À trier** pour passer en revue les appareils que Home Assistant connaît déjà, puis **Administration → À faire** pour ce qui reste.

## Intégrations prises en charge

Ces sources sont facultatives. Vous pouvez aussi sélectionner les entités compatibles déjà présentes dans Home Assistant.

Pour prendre en charge une autre box, un autre routeur, un outil de supervision ou un test de débit, voir le guide du contributeur [Ajouter un connecteur](../connectors.md) (en anglais).

### Découverte native

La source facultative **NetworkManager** lit la passerelle IPv4 active et le serveur DHCP de l’hôte via D-Bus en lecture seule. Elle est réglable dans **Configuration → Sources réseau**. [Dégradations récurrentes et changements d’infrastructure](user-guide.md#dégradations-récurrentes-et-changements-dinfrastructure)

L’inventaire réunit fiches de l’arbre, registre HA, cache DHCP et table ARP locale. Une MAC unique permet de rapprocher deux sources : l’adresse MAC identifie un équipement et son adresse IP suit ce que les sources donnent pour elle. [Comment les adresses sont lues](user-guide.md#adresses--mac-ip-et-balayage). La décision de superviser, d’observer ou d’ignorer reste explicite. [Parcours complet et limites](inventaire-reseau.md).

| Source | Apport | Configuration |
| --- | --- | --- |
| [Agent de Centre réseau](../../agent/README.fr.md) | Les appareils du réseau où se trouve sa machine, celui-ci ou un autre : leurs adresses IP et MAC, leur arrivée, les noms, fabricants, modèles et services qu’ils annoncent, et la réponse à un ping | Optionnel, un conteneur Docker. Ses fonctions s’allument dans **Configuration → Agents** |
| Balayage des adresses | L’adresse IP des équipements qu’aucune source ne signale : Home Assistant résout chaque adresse de ses propres réseaux privés (ARP), puis lit la table ci-dessus | Désactivé par défaut. **Configuration → Sources réseau → Adresses → Balayage des adresses** |
| Cache DHCP de Home Assistant | L’adresse MAC, l’adresse IP et le nom d’hôte des baux que la découverte DHCP de Home Assistant a observés | Lu automatiquement quand la [découverte DHCP](https://www.home-assistant.io/integrations/dhcp/) est chargée |
| Capteur de signal de vos appareils | Le signal Wi-Fi qu’un appareil mesure lui-même, en dBm (le capteur **WiFi Signal** d’un appareil ESPHome, le capteur RSSI de nombreux appareils Wi-Fi) | Lu sur l’appareil Home Assistant lié à l’équipement quand son routeur ne donne pas de signal, et seulement si l’appareil n’a qu’un seul capteur de ce type |
| Capteurs d’adresse de vos appareils | L’adresse IPv4 qu’un appareil indique dans l’un de ses capteurs (le capteur **Adresse IP** d’un appareil MQTT ou ESPHome, par exemple), et l’adresse de sa page de configuration | Lus sur l’appareil Home Assistant lié à l’équipement, tant qu’aucune source réseau ne donne d’adresse |
| DNS inverse | Un nom pour les équipements encore nommés par leur adresse MAC : une question inverse par équipement, au plus une fois par cycle d’interrogation (un jour par défaut), au serveur DNS privé que votre réseau a donné à Home Assistant. Le nom est proposé, jamais appliqué | Désactivé par défaut. **Configuration → Sources réseau → Noms et fabricants → Noms par DNS inverse** |
| Identification SNMP | Le nom, le fabricant et le modèle qu’un appareil déclare en SNMP : une seule lecture (GET, version 2c, communauté `public`), au plus une fois par cycle d’interrogation. Le fabricant et le modèle remplissent la fiche au-dessus du seul préfixe MAC ; le nom est proposé | Désactivé par défaut. **Configuration → Sources réseau → Noms et fabricants → Identification SNMP** |
| [Nmap Tracker](https://www.home-assistant.io/integrations/nmap_tracker/) | Trackers réseau déjà enregistrés par HA pour les plages que vous avez configurées ; un tracker rattaché à un équipement compte aussi pour sa présence, après le tracker du routeur | [![Ajouter Nmap Tracker](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start/?domain=nmap_tracker) |
| Noms mDNS et NetBIOS | Le nom qu’un appareil s’attribue sur le réseau local (mDNS) ou publie en NetBIOS pour son partage de fichiers (ordinateurs, NAS) : une question à chaque appareil connu, au plus une fois par cycle d’interrogation. Les noms qu’un appareil annonce s’affichent sur sa fiche ; un nom est proposé, jamais appliqué | Désactivé par défaut. **Configuration → Sources réseau → Noms et fabricants → Noms mDNS** et **Noms NetBIOS** |
| Table ARP locale | Voisins IPv4 résolus visibles par Core, même sans nom | Lecture automatique si disponible sous Linux |

[DHCP Discovery de Home Assistant](https://www.home-assistant.io/integrations/dhcp/) permet de rapprocher à la demande des équipements existants du registre. Vérifiez chaque proposition sous **Configurer → Équipements → Examiner les associations DHCP**. [Règles de rapprochement, en anglais](../network-discovery.md).

Ouvrez la fiche d’un équipement, puis **Diagnostic → Détails techniques**. **mDNS / DNS-SD** indique les services et ports annoncés pour son IP configurée (par exemple, une imprimante avec `_ipp._tcp`). **SSDP / UPnP** indique les types d’appareils annoncés, par exemple un serveur multimédia. Ces deux sources utilisent la découverte Home Assistant lorsqu’elle est activée et demandent une IP configurée unique. **Fabricant de l’interface réseau (OUI)** utilise la base locale aiooui pour les adresses MAC attribuées mondialement. La disponibilité, la bande Wi-Fi et la borne de connexion conservent leurs propres sources.

### Routeurs et clients du réseau

| Intégration | Ce que Centre réseau utilise | Ce que la source indique | Configuration |
| --- | --- | --- | --- |
| [ASUSWRT](https://www.home-assistant.io/integrations/asuswrt/) et [ASUSRouter](https://github.com/Vaskivskyi/ha-asusrouter) | Leurs traceurs d’appareils de type routeur : la présence, l’adresse IPv4 (`ip`) et le nom d’hôte (`host_name`). Ils ne disent rien de la connexion filaire ou Wi-Fi, de la bande, de la borne ni du signal ; ASUSRouter les donne dans les capteurs des clients qu’il surveille, que Centre réseau ne lit pas comme indices du routeur, et depuis la 1.1 dans des attributs facultatifs de ses traceurs (désactivés par défaut), dont la connexion, la bande et le signal sont lus. La borne d’un client vient d’un capteur BSSID de ce client ou de la question de placement. | Quels clients le routeur voit-il, et à quelle adresse ? | Activez les traceurs d’appareils de l’intégration : ASUSRouter les crée désactivés depuis la 1.0 |
| [FRITZ!Box Tools](https://www.home-assistant.io/integrations/fritz/) | Ses traceurs d’appareils : la présence, l’adresse IPv4 et le nom d’hôte ; sur un maillage FRITZ!, la connexion filaire ou Wi-Fi (`connection_type`), le nom du réseau (`ssid`) et la box ou le répéteur qui sert le client (`connected_to`), retrouvé par son nom, ou demandé une fois quand aucune fiche ne le porte. Home Assistant crée la plupart de ces traceurs désactivés : activez ceux de vos appareils. | Quels clients la box voit-elle, et quel répéteur sert chacun ? | [![Ajouter FRITZ!Box Tools dans Home Assistant](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start/?domain=fritz) |
| [Orange Livebox](https://github.com/cyr-ius/hass-livebox-component) | Présence des clients suivis, répéteur qui sert chaque client Wi-Fi, connectivité WAN et type d’accès lu dans l’attribut `link_type`. Mesures facultatives de la ligne, comme la puissance fibre reçue. Activez le suivi filaire si nécessaire. | Le client est-il présent, et sur quel répéteur ? Le WAN est-il joignable ? Fibre ou DSL, et dans quel état est la ligne ? | [![Installer Orange Livebox via HACS](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=cyr-ius&repository=hass-livebox-component&category=integration) · [![Ajouter Orange Livebox dans Home Assistant](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start/?domain=livebox) |
| [TP-Link Router](https://github.com/AlexandrErohin/home-assistant-tplink-router) | Activez les traceurs après installation via HACS. Selon le modèle, ils fournissent la présence, l’adresse IPv4, le nom d’hôte, la bande et le nom de la borne ; sur un réseau EasyMesh, le nom de la borne demande l’option « Collecter ap_name/signal des clients EasyMesh » de l’intégration. Quand le routeur les donne, le signal d’un client Wi-Fi (dBm) et le débit négocié par sa radio sont lus sur les mêmes traceurs pour la qualité du lien de l’équipement. Le capteur qui liste les réservations DHCP alimente le [plan d’adressage](user-guide.md#plan-dadressage), et les traceurs des bornes EasyMesh disent quand l’une [continue sans son câble](user-guide.md#une-borne-qui-a-perdu-son-câble). | Quels clients le routeur voit-il ? Quelle bande ou borne indique-t-il ? Quelles adresses garde-t-il ? | [![Ajouter TP-Link Router dans Home Assistant](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start/?domain=tplink_router) |
| [UniFi Network](https://www.home-assistant.io/integrations/unifi/) | Ses traceurs de clients : la présence, l’adresse IPv4 (`ip`) et le nom d’hôte ; pour un client Wi-Fi, le nom du réseau (`essid`), la bande (`radio`) et la borne qui le sert (`ap_mac`), retrouvée par son adresse MAC, ou demandée une fois quand aucune fiche ne la porte. | Quels clients le contrôleur voit-il, à quelle adresse et sur quelle borne ? | Activez les traceurs d’appareils de l’intégration |
| Les autres intégrations de routeur | Leurs traceurs d’appareils de type routeur, lus de la même façon quelle que soit l’intégration : la présence et, quand le traceur les publie sous ces noms d’attribut, l’adresse IP (`ip`), le nom d’hôte (`host_name` ou `hostname`), la connexion filaire ou Wi-Fi (`connection` ou `connection_type`), la bande (`band` ou `frequency_band`), le nom du réseau Wi-Fi (`ssid`) et le signal (`signal`, `rssi` ou `signal_strength`). Une intégration qui l’écrit autrement, ou qui nomme la borne d’un client, demande un [connecteur](../connectors.md). | Quels clients le routeur voit-il, et que dit-il de chacun ? | Activez les traceurs d’appareils de l’intégration |

Chaque source peut être désactivée pour le seul Centre réseau dans **Configuration → Sources réseau** : l’intégration qui la fournit continue de fonctionner.

### Association Wi-Fi et bande radio

| Intégration | Ce que Centre réseau utilise | Ce que la source indique | Configuration |
| --- | --- | --- | --- |
| Application mobile Home Assistant | BSSID de la borne à laquelle le téléphone est connecté. | À quelle radio connue le téléphone est-il connecté ? | [Activer le capteur BSSID](https://companion.home-assistant.io/docs/core/sensors/) |
| [Écouteur Wi-Fi de Centre réseau](../../agent/README.fr.md#écoute-wi-fi) | Ce que dit l’écoute Wi-Fi d’un agent, sans autre réglage : pour chaque client entendu, le BSSID déclaré avec lequel il échange des trames, la bande, et ce que le client a dit savoir faire en se connectant (génération de Wi-Fi, bandes) ; pour chaque radio déclarée entendue, son canal, sa largeur de canal et sa norme, la sécurité de son réseau, les aides à l’itinérance et la charge qu’elle annonce (clients, occupation du canal) ; quand vous le demandez, l’occupation de chaque canal, voisins compris. Centre réseau écrit les BSSID qu’il écoute et, quand vous en choisissez une, la radio qu’il suit. | Quelle borne sert un client que le routeur voit en filaire ou sans borne ? | [Installer un agent](../../agent/README.fr.md) |
| [ESPHome WiFi Info](https://esphome.io/components/text_sensor/wifi_info/) | Sélectionnez le capteur texte du BSSID connecté dans la fiche équipement. | Quelle radio configurée dessert cet appareil ESPHome ? | [Configurer WiFi Info](https://esphome.io/components/text_sensor/wifi_info/) |
| [Thread](https://www.home-assistant.io/integrations/thread/) | Le canal du réseau préféré de Home Assistant, celui de ses appareils Matter sur Thread ; ses clés ne sont jamais lues. | Mon Wi-Fi recouvre-t-il le canal de mes appareils Matter ? | [![Ajouter Thread à Home Assistant](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start?domain=thread) |
| [Zigbee Home Automation](https://www.home-assistant.io/integrations/zha/) | Le canal du réseau Zigbee qu’elle gère ; ses clés ne sont jamais lues. | Mon Wi-Fi recouvre-t-il mes appareils Zigbee ? | [![Ajouter ZHA à Home Assistant](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start?domain=zha) |
| [Zigbee2MQTT](https://www.zigbee2mqtt.io/guide/usage/integrations/home_assistant.html) | Le canal, dans le message qu’il garde à son sujet sur le serveur MQTT (`<sujet de base>/bridge/info`), lu une fois toutes les dix minutes au plus, pour les conseils Wi-Fi et le résumé de la semaine ; rien d’autre n’en est gardé. | Mon Wi-Fi recouvre-t-il mes appareils Zigbee ? | [Configurer son intégration à Home Assistant](https://www.zigbee2mqtt.io/guide/usage/integrations/home_assistant.html) |

Un traceur de routeur compatible, par exemple celui d’[ASUSWRT](https://www.home-assistant.io/integrations/asuswrt/), peut fournir la présence sur le réseau. Pour une borne ASUS ou Tenda, un BSSID client associé à une radio déclarée identifie la borne et, si elle est renseignée, la bande. Un capteur BSSID ou SSID garde sa valeur tant que son entité est disponible, car ESPHome et MQTT ne la publient qu’à son changement ; un client en veille garde sa dernière borne connue, affichée avec son heure.

### Disponibilité des équipements et des services

| Intégration | Ce que Centre réseau utilise | Ce que la source indique | Configuration |
| --- | --- | --- | --- |
| [ESPHome](https://www.home-assistant.io/integrations/esphome/) et les autres intégrations qui publient au changement | Le capteur binaire de connectivité d’un appareil (le capteur **Statut** d’un appareil ESPHome, par exemple), choisi comme source de présence dans la fiche équipement. Son état compte tant que l’entité est disponible, quel que soit son âge. Pour une intégration locale, l’entité devenue indisponible signifie que l’appareil est absent ; après un démarrage de Home Assistant, l’appareil dispose d’abord de son âge maximal pour s’annoncer. L’entité indisponible d’une intégration cloud ne dit rien de l’appareil. | Cet appareil est-il connecté à son intégration ? | [![Ajouter ESPHome dans Home Assistant](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start/?domain=esphome) |
| [MQTT](https://www.home-assistant.io/integrations/mqtt/) | Une entité d’un appareil MQTT (un capteur de signal Wi-Fi, par exemple) choisie comme source de présence : un message récent indique qu’il est connecté, une entité rendue indisponible par sa dernière volonté qu’il est déconnecté. L’adresse d’interface que l’appareil publie dans un capteur « adresse MAC » le relie à son traceur de routeur dans l’inventaire, et celle de son capteur « adresse IP » donne son adresse IP quand le routeur ne la donne pas. Les appareils Zigbee2MQTT restent derrière leur pont. | Cet appareil MQTT est-il encore connecté ? Quel client du routeur est-il ? | [![Ajouter MQTT dans Home Assistant](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start/?domain=mqtt) |
| [Ping (ICMP)](https://www.home-assistant.io/integrations/ping/) | Capteur binaire de connectivité pour vérifier la joignabilité d’un hôte. | Cet équipement répond-il au ping ? | [![Ajouter Ping dans Home Assistant](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start/?domain=ping) |
| [Uptime Kuma](https://www.home-assistant.io/integrations/uptime_kuma/) | Capteur d’état d’un moniteur sur un [serveur Uptime Kuma existant](https://github.com/louislam/uptime-kuma). L’adresse que surveille une sonde ping liée à un équipement complète son adresse IP quand aucune source réseau n’en donne. Le capteur de temps de réponse d’une sonde liée comme joignabilité de l’hôte d’un équipement est lu pour la qualité de son lien. | Quel service de cet équipement est indisponible ? | [![Ajouter Uptime Kuma dans Home Assistant](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start/?domain=uptime_kuma) |

### Mesures des équipements

| Intégration | Ce que le Centre réseau utilise | Ce que cela vous apprend | Installation |
| --- | --- | --- | --- |
| [Glances](https://www.home-assistant.io/integrations/glances/) | Le débit d’une interface réseau d’un hôte (RX ou TX), lié comme trafic de la liaison de cet équipement. Choisissez l’interface physique tournée vers son parent, pas un pont de conteneurs ni une interface virtuelle. | Quel trafic traverse la liaison de ce serveur ? | [![Ajouter Glances dans Home Assistant](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start/?domain=glances) |
| [Network UPS Tools (NUT)](https://www.home-assistant.io/integrations/nut/) | La puissance réelle de sortie de l’onduleur en W, quand il la publie, liée comme puissance de l’équipement qu’il alimente. Sa charge en pourcentage, sa batterie et son autonomie ne renseignent pas sur le réseau. | Quelle puissance cet équipement consomme-t-il ? | [![Ajouter NUT dans Home Assistant](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start/?domain=nut) |

### Performances Internet

| Intégration | Ce que Centre réseau utilise | Ce que la source indique | Configuration |
| --- | --- | --- | --- |
| [Speedtest.net](https://www.home-assistant.io/integrations/speedtestdotnet/) | Capteurs de débit descendant, de débit montant et de latence pour le WAN. | Quels débits et quelle latence le dernier test a-t-il mesurés ? | [![Ajouter Speedtest.net dans Home Assistant](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start/?domain=speedtestdotnet) |
| [UPnP/IGD](https://www.home-assistant.io/integrations/upnp/) | Capteur binaire d’état du WAN de la passerelle et ses débits de données reçues et envoyées. | Le côté Internet de la passerelle est-il actif, et quel trafic la traverse ? Derrière une autre box, son état WAN ne prouve que la liaison vers cette box. | [![Ajouter UPnP/IGD dans Home Assistant](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start/?domain=upnp) |

Un routeur peut voir la liaison Ethernet d’une borne. Pour un client derrière cette borne, vérifiez le dernier tronçon avant de choisir « Filaire ».

## Ce que le Centre réseau ajoute à Home Assistant

Chaque équipement configuré est un appareil Home Assistant, relié aux appareils que vos autres intégrations ont pour le même matériel ; ce qui concerne tout le réseau a son propre appareil, **Centre réseau**. Le Recorder de Home Assistant garde l’historique de leurs entités. [Les appareils dans Home Assistant](user-guide.md#les-appareils-dans-home-assistant)

| Entité | Pour | Ce qu’elle dit |
| --- | --- | --- |
| **Connectivité** (capteur binaire) | Chaque équipement | Si l’équipement répond. |
| **État** (capteur) | Chaque équipement | Son état effectif : en ligne, hors ligne, injoignable, en veille, en maintenance, éteint ou inconnu. |
| **Branche** (capteur) | Un équipement qui a des enfants, tant que sa branche supervise quelque chose | La santé de tout ce qui est dessous. |
| **Maintenance** (interrupteur) | Chaque équipement supervisé | Suspend sa supervision. |
| **Présence réseau** (traceur d’appareil), **Bande Wi-Fi**, **Borne observée** (capteurs) | Facultatives, choisies par équipement dans l’onglet **Suivi et signalements** de sa fiche | La présence sur le réseau et, pour un client Wi-Fi, sa bande et sa borne. |
| **Réseau local**, **Incidents actifs**, **Accès Internet** (capteurs) | Le réseau | La santé du réseau local avec ses compteurs, les incidents ouverts et l’accès Internet. |
| **Maintenance**, **Supervision du réseau**, **Découverte automatique**, **Événements de découverte**, **Notifications de nouveaux équipements**, **Balayage des adresses**, **Noms par DNS inverse**, **Noms mDNS**, **Noms NetBIOS**, **Identification SNMP** (interrupteurs) | Le réseau | La maintenance de tout le réseau et les neuf commandes de **Configuration** (la supervision, la découverte et les questions rangées parmi les sources réseau). |
| **Changements du réseau** (événement) | Le réseau | Chaque changement du Journal : un nouvel appareil, une adresse, une borne, une intervention. |

Pour les automatisations, l’intégration émet aussi `ha_network_center_incident_opened`, `ha_network_center_incident_updated` et `ha_network_center_incident_resolved` sur le bus d’événements de Home Assistant et, quand **Événements de découverte** est activé, `ha_network_center_device_discovered` et `ha_network_center_source_discovered`. [États et entités](user-guide.md#interpréter-les-états) · [Entités facultatives](inventaire-reseau.md)

## Ce qu’il fait sur votre réseau

Le Centre réseau est local et en lecture seule.

- Il **lit** les entités, les registres et les caches existants de Home Assistant et, pour les conseils Wi-Fi, le canal de vos réseaux Zigbee et Thread (pour Zigbee2MQTT, dans le message qu’il garde sur votre serveur MQTT). Il ne modifie jamais les réglages d’un routeur, d’un switch ni d’une borne, et n’écrit dans aucune entité d’une autre intégration.
- Le **balayage des adresses** (désactivé par défaut) reste dans les réseaux IPv4 privés auxquels Home Assistant est directement relié, couvre au plus 510 adresses et envoie un datagramme vide par adresse pour que l’hôte la résolve.
- Le **DNS inverse** (désactivé par défaut) n’interroge que le serveur DNS privé que votre réseau a donné à l’hôte Home Assistant, sur des adresses privées déjà observées. Un serveur DNS public n’est jamais interrogé.
- Les **sondes d’identification** (chacune désactivée par défaut) sont les seules questions posées aux appareils eux-mêmes : une question de nom mDNS, une question de nom NetBIOS et une lecture SNMP (GET, version 2c, communauté `public`). Chacune n’interroge qu’une adresse privée qu’une lecture du réseau donne à cet instant (la liste des clients d’un routeur, un bail, un voisin) sur les réseaux auxquels Home Assistant est directement relié, jamais un appareil ignoré, au plus une fois par cycle d’interrogation par appareil quelle que soit son adresse (un jour par défaut, une heure au plus court, réglé dans la Configuration, plus une demande à la main), et 50 appareils par relevé. Rien n’est jamais écrit sur un appareil.
- Un **agent**, si vous en installez un, n’interroge que les réseaux privés auxquels sa propre machine est reliée, avec des fonctions toutes éteintes tant que vous ne les allumez pas : un paquet vide par adresse (510 au plus), une question par jour et par appareil pour les noms, un ping par minute et par équipement suivi, sauf si vous changez ces rythmes. Il ne contacte jamais Internet, ne cherche aucun port ouvert et ne modifie aucun appareil. Centre réseau le joint par votre serveur MQTT, ou l’appelle par une connexion chiffrée qui ne répond qu’à une clé.
- L’**écoute Wi-Fi** ne fait qu’écouter : elle n’émet rien et ne garde que les trames des BSSID que vous avez déclarés. Quand vous demandez une analyse des canaux, elle mesure aussi les autres, et donne un pourcentage et un nombre de réseaux par canal, jamais un nom ni une adresse. Centre réseau envoie ces BSSID, et la radio que vous demandez à un écouteur de suivre, sur les sujets de commande de l’écouteur. Quand vous supprimez un appareil, il le fait aussi oublier à l’écouteur et aux agents, et efface les messages qu’ils gardaient de lui. Il n’écrit nulle part ailleurs hors de lui-même.
- Le **diagnostic à la demande** d’un équipement, lancé par un administrateur, envoie un ping à cet équipement et à la passerelle, puis résout `www.home-assistant.io` et vérifie une connexion TLS vers lui. C’est le seul contact hors de votre réseau, et rien de votre réseau n’y est envoyé.
- Les cartes, les graphiques et les traductions sont servis par Home Assistant lui-même : aucune ressource n’est chargée depuis Internet.
- Les journaux portent des compteurs et des classifications, jamais de nom d’appareil, d’adresse ni d’identifiant. [Politique de sécurité](../../SECURITY.md)

## Captures d’écran

[![Inventaire réseau de démonstration](../screenshots/inventory-fr.png)](inventaire-reseau.md)

Toutes les captures montrent des équipements fictifs. Sélectionnez une image pour l’ouvrir en taille réelle.

| Le panneau : ce qui est à surveiller | L’ossature, avec ses adresses |
| --- | --- |
| <a href="../screenshots/panel-overview-fr.png"><img src="../screenshots/panel-overview-fr.png" alt="Onglet Vue d’ensemble du panneau avec ce qui est à surveiller, les sources d’information et les bornes" width="410"></a> | <a href="../screenshots/panel-infrastructure-fr.png"><img src="../screenshots/panel-infrastructure-fr.png" alt="Onglet Infrastructure avec l’ossature en tableau" width="410"></a> |

| Plan d’adressage d’un réseau | Radios et réseaux Wi-Fi d’une borne |
| --- | --- |
| <a href="../screenshots/address-plan-fr.png"><img src="../screenshots/address-plan-fr.png" alt="Plan d’adressage avec ses plages, sa grille et ses constats" width="410"></a> | <a href="../screenshots/wifi-radios-fr.png"><img src="../screenshots/wifi-radios-fr.png" alt="Radios et réseaux Wi-Fi déclarés sur une borne" width="410"></a> |

| Qualité du réseau sur une période | Qualité du lien d’un équipement |
| --- | --- |
| <a href="../screenshots/network-quality-fr.png"><img src="../screenshots/network-quality-fr.png" alt="Rapport de qualité du réseau avec disponibilité, latence et trafic" width="410"></a> | <a href="../screenshots/link-quality-fr.png"><img src="../screenshots/link-quality-fr.png" alt="Signal Wi-Fi, débit négocié et temps de réponse d’un équipement" width="410"></a> |

| Ce que les radios annoncent | Les écouteurs Wi-Fi parmi les sources réseau |
| --- | --- |
| <a href="../screenshots/wifi-announcements-fr.png"><img src="../screenshots/wifi-announcements-fr.png" alt="Sécurité, charge et aide à l’itinérance des radios d’un routeur" width="410"></a> | <a href="../screenshots/providers-fr.png"><img src="../screenshots/providers-fr.png" alt="Écouteurs Wi-Fi avec leur réception et la radio qu’ils suivent" width="410"></a> |

| Le Journal d’une journée | L’effet d’un réglage, avant d’enregistrer |
| --- | --- |
| <a href="../screenshots/changes-fr.png"><img src="../screenshots/changes-fr.png" alt="Journal des changements du réseau d’une journée" width="410"></a> | <a href="../screenshots/setting-effect-fr.png"><img src="../screenshots/setting-effect-fr.png" alt="Annonce de l’effet d’un changement de suivi" width="410"></a> |

| La carte Vue d’ensemble | Format étroit en thème sombre |
| --- | --- |
| <a href="../screenshots/card-fr.jpg"><img src="../screenshots/card-fr.jpg" alt="Carte Vue d’ensemble avec les bornes Wi-Fi et ce qui demande votre attention" width="470"></a> | <a href="../screenshots/card-fr-dark.jpg"><img src="../screenshots/card-fr-dark.jpg" alt="Schéma vertical sur une carte étroite en thème sombre" width="235"></a> |

| Groupes Wi-Fi | Liste filtrée |
| --- | --- |
| [![Équipements Wi-Fi regroupés par borne](../screenshots/wifi-fr.jpg)](../screenshots/wifi-fr.jpg) | [![Équipements Wi-Fi hors ligne avec leur branche visible](../screenshots/filters-fr.jpg)](../screenshots/filters-fr.jpg) |

| Incidents actifs | Diagnostic des sources |
| --- | --- |
| [![Incident actif, sévérité et équipements affectés](../screenshots/incidents-fr.jpg)](../screenshots/incidents-fr.jpg) | [![États indépendants des services HTTPS et DNS](../screenshots/sources-fr.jpg)](../screenshots/sources-fr.jpg) |

| Trier et activer les sources Wi-Fi | Examiner les incohérences réseau |
| --- | --- |
| <a href="../screenshots/wifi-sources-fr.jpg"><img src="../screenshots/wifi-sources-fr.jpg" alt="Trier et activer les sources Wi-Fi" width="410"></a> | <a href="../screenshots/conflicts-fr.jpg"><img src="../screenshots/conflicts-fr.jpg" alt="Examiner les incohérences réseau" width="410"></a> |

| Configurer une carte dans l’éditeur visuel | Composer un tableau de bord réseau |
| --- | --- |
| <a href="../screenshots/editor-fr.jpg"><img src="../screenshots/editor-fr.jpg" alt="Configurer une carte dans l’éditeur visuel" width="410"></a> | <a href="../screenshots/dashboard-fr.jpg"><img src="../screenshots/dashboard-fr.jpg" alt="Composer un tableau de bord réseau" width="410"></a> |


## Traductions

Les cartes, les éditeurs, le panneau et l’intégration suivent la langue du profil Home Assistant. Les cartes et le panneau utilisent la langue de base pour une variante régionale (par exemple fr-CA → fr), les textes brésiliens pour le portugais du Portugal et ceux du bokmål pour le nynorsk, et se replient sur l’anglais. Aucun locuteur natif n’a encore relu le danois, le finnois, le hongrois, le norvégien, le polonais, le portugais du Brésil, le roumain, le suédois, le tchèque et l’ukrainien : vos corrections sont les bienvenues.

| Langue | Code |
| --- | --- |
| Català | `ca` |
| Čeština | `cs` |
| Dansk | `da` |
| Deutsch | `de` |
| English | `en` |
| Español | `es` |
| Français | `fr` |
| Italiano | `it` |
| Magyar | `hu` |
| Nederlands | `nl` |
| Norsk bokmål | `nb` |
| Polski | `pl` |
| Português (Brasil) | `pt-BR` |
| Română | `ro` |
| Suomi | `fi` |
| Svenska | `sv` |
| Українська | `uk` |

Guides GitHub en [anglais](../user-guide.md) et en [français](user-guide.md). Les contributions pour de nouvelles langues sont les bienvenues. [Ajouter une traduction](../development.md#add-a-language).

## Versions

Un numéro de version est la version de Home Assistant Core sur laquelle la version a été testée, suivie d’une révision : `2026.12.0.1` est la première révision testée sur Core 2026.12.0. Les changements de chaque version sont décrits dans les [versions publiées sur GitHub](https://github.com/fbonelle/ha_network_center/releases).

## Licence

Le Centre réseau est un logiciel libre sous [licence publique générale GNU v3.0](../../LICENSE) :
vous pouvez l’utiliser, l’étudier, le modifier et le redistribuer, et toute version distribuée
reste sous la même licence, avec ses sources. Apache ECharts et ZRender, embarqués, gardent leurs
mentions Apache License 2.0 et BSD 3-Clause, et tslib sa mention 0BSD, en tête du module des graphiques.

## Développement et assistance

- [Spécification produit et critères de vérification](../../SPECIFICATION.md), en anglais
- [Tests et qualification des versions](../development.md) · [Architecture](../architecture.md), en anglais
- [Diagnostic et journaux de débogage](user-guide.md#diagnostic) · [Signaler un problème](https://github.com/fbonelle/ha_network_center/issues) · [Signalement de sécurité](../../SECURITY.md)
