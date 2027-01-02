# Guide utilisateur du Centre réseau

[Accueil en français](README.md) · [English](../user-guide.md) · **Français**

Centre réseau représente les liaisons physiques déclarées, exploite les mesures Home Assistant sélectionnées et distingue les incidents du réseau local des pannes Internet. La découverte s’appuie sur le registre des appareils Home Assistant, le cache DHCP et la table ARP locale. Centre réseau n’envoie rien de lui-même sur le réseau, sauf si vous activez l’une de ses sondes optionnelles (balayage des adresses, DNS inverse et sondes d’identification, toutes désactivées par défaut) ou si vous lancez le diagnostic à la demande d’un équipement.

**Sommaire**

- [Installer l’intégration](#installer-lintégration)
- [Découvrir les équipements](#découvrir-les-équipements)
- [Configurer le réseau](#configurer-le-réseau)
- [Ajouter la carte Lovelace](#ajouter-la-carte-lovelace)
- [Utiliser le panneau latéral](#utiliser-le-panneau-latéral)
- [Interpréter les états](#interpréter-les-états)
- [Adresses : MAC, IP et balayage](#adresses--mac-ip-et-balayage)
- [Plan d’adressage](#plan-dadressage)
- [Ce qui s’arrête avec un équipement](#ce-qui-sarrête-avec-un-équipement)
- [Observations du routeur et des bornes Wi-Fi](#observations-du-routeur-et-des-bornes-wi-fi)
- [Radios et réseaux Wi-Fi d’une borne](#radios-et-réseaux-wi-fi-dune-borne)
- [À quoi servent vos réseaux Wi-Fi](#à-quoi-servent-vos-réseaux-wi-fi)
- [Agents](#agents)
- [Écouteurs Wi-Fi](#écouteurs-wi-fi)
- [Conseils Wi-Fi](#conseils-wi-fi)
- [Qualité du lien](#qualité-du-lien)
- [Rattacher des clients au réseau](#rattacher-des-clients-au-réseau)
- [Ports d’un switch et débit de bout en bout](#ports-dun-switch-et-débit-de-bout-en-bout)
- [Maintenance, transfert et retour arrière](#maintenance-transfert-et-retour-arrière)
- [Notifications](#notifications)
- [Qualité du réseau](#qualité-du-réseau)
- [Dégradations récurrentes et changements d’infrastructure](#dégradations-récurrentes-et-changements-dinfrastructure)
- [Journal](#journal)
- [La semaine en une page](#la-semaine-en-une-page)
- [Diagnostic et historique d’un équipement](#diagnostic-et-historique-dun-équipement)
- [Les 30 derniers jours d’un équipement](#les-30-derniers-jours-dun-équipement)
- [Diagnostic à la demande et identification assistée](#diagnostic-à-la-demande-et-identification-assistée)
- [Découverte réseau dans les détails d’un équipement](#découverte-réseau-dans-les-détails-dun-équipement)
- [Cycle de vie des sources](#cycle-de-vie-des-sources)
- [Envoi et reprise](#envoi-et-reprise)
- [Diagnostic](#diagnostic)
- [API WebSocket](#api-websocket)

## Installer l’intégration

[English](../user-guide.md#install-the-integration)

Chaque version est testée sur la version de Home Assistant Core désignée par les trois premiers nombres de son numéro. Utilisez un compte administrateur.

**Depuis le Marketplace.** [Ouvrez le dépôt dans le Marketplace](https://my.home-assistant.io/redirect/marketplace_repository/?owner=fbonelle&repository=ha_network_center&category=integration), ou ajoutez `https://github.com/fbonelle/ha_network_center` comme dépôt personnalisé de type **Intégration**. Téléchargez **Network Center**, redémarrez Home Assistant, puis [ajoutez le Centre réseau](https://my.home-assistant.io/redirect/config_flow_start/?domain=ha_network_center).

**À la main.**

1. Depuis la [dernière version publiée sur GitHub](https://github.com/fbonelle/ha_network_center/releases/latest), téléchargez le fichier `ha_network_center-<version>.zip` et le fichier de même nom terminé par `.sha256`.
2. Vérifiez le ZIP avant de le décompresser. Dans le dossier de téléchargement, lancez `sha256sum --check ha_network_center-*.zip.sha256` sous Linux ou `shasum -a 256 -c ha_network_center-*.zip.sha256` sous macOS.
3. Copiez `custom_components/ha_network_center` depuis le ZIP dans le répertoire de configuration Home Assistant en conservant cette arborescence. Sauvegardez la configuration avant de remplacer une installation existante.
4. Redémarrez Home Assistant, puis [ajoutez le Centre réseau dans Home Assistant](https://my.home-assistant.io/redirect/config_flow_start/?domain=ha_network_center). Vous pouvez aussi passer par **Paramètres → Appareils et services → Ajouter une intégration**.
5. Dans l’intégration, choisissez **Configurer**. Le panneau et son API nécessitent des droits administrateur. La [référence YAML de l’arbre](arbre-yaml.md) décrit tout un réseau dans un seul fichier.

Le paquet contient l’intégration, la carte et le panneau. Home Assistant charge la ressource locale et le panneau au démarrage de l’intégration. Après une mise à jour des fichiers, redémarrez Home Assistant et actualisez le navigateur.

Une fois les fichiers installés et reconnus par Core, vous pouvez ajouter, recharger, supprimer puis recréer l’entrée dans **Paramètres → Appareils et services** pendant que Home Assistant fonctionne. La suppression efface l’arbre du réseau et son historique. Exportez l’arbre au préalable si vous souhaitez le réutiliser. Actualisez les tableaux de bord ouverts pour prendre en compte le changement. Le Marketplace demande un redémarrage pour mettre à jour ou retirer les fichiers d’une intégration déjà chargée.

Les formulaires, les entités, la carte et le panneau sont disponibles en français, anglais, espagnol, italien, allemand, catalan, néerlandais, polonais, portugais du Brésil, hongrois, roumain, suédois, tchèque, danois, norvégien (bokmål), finnois et ukrainien. La carte et le panneau adaptent les textes, les nombres et les dates à la langue du profil Home Assistant. L’anglais sert de langue de repli. Dans la carte et le panneau, un profil en portugais du Portugal lit les textes brésiliens, et un profil en nynorsk ceux du bokmål ; les formulaires et les noms d’entités restent en anglais pour ces deux-là. Aucun locuteur natif n’a encore relu les dix langues allant du polonais à l’ukrainien : [signalez ou corrigez une formulation](../development.md#add-a-language).

## Découvrir les équipements

Dans **Centre réseau → Administration → Appareils**, sous **À trier**, examinez les observations ARP, DHCP et du registre. Vous pouvez les associer à une fiche existante et décider de la supervision avant de créer des entités. Le [guide de l’inventaire](inventaire-reseau.md) détaille les politiques, les mesures nécessaires et les cas ambigus.

## Configurer le réseau

[English](../user-guide.md#configure-the-network)

| Réglage | Fonction |
| --- | --- |
| Ajouter ou modifier un équipement | Choisir le nom, le type, le sommet du réseau ou le parent physique, le type de lien (filaire, Wi-Fi, maillé ou inconnu), la famille, les adresses MAC et IPv4 facultatives et l’appareil Home Assistant associé. |
| Connectivité | Sélectionnez un capteur binaire de connectivité, le capteur d’état officiel Uptime Kuma ou une entité d’un appareil MQTT. Laissez le type de source vide pour le reconnaître automatiquement. L’âge maximal de la mesure est configurable pour chaque équipement et vaut 300 secondes par défaut. |
| Alimentation | Choisissez un interrupteur à observer et un capteur de puissance. Un interrupteur arrêté peut signaler une coupure volontaire. Centre réseau lit son état. |
| Supervision | Définir l’importance (normale ou critique), le comportement en veille, le choix strict de la source et le délai de grâce. Une mesure manquante ou périmée donne un état inconnu. Observer un équipement sans ouvrir d’incident est son suivi, réglé dans le panneau, dans l’onglet **Suivi et signalements** de sa fiche ou avec **Suivi…** sur une sélection de la table des équipements ; un équipement observé n’a pas d’interrupteur de maintenance. |
| Choisir l’observateur | Désigner le nœud qui représente Home Assistant pour les sources Ping et le chemin déclaré du schéma. |
| Ajouter un appareil détecté | Choisir un appareil actif du registre, identifié par une adresse MAC réseau ou un tracker enregistré. Le formulaire suggère les capteurs de connectivité et de puissance lorsqu’ils sont uniques, ainsi que le type de source pour les entités Ping ou Uptime Kuma reconnues. Vérifiez le parent physique et les sources avant de valider. |
| Examiner les associations DHCP | Si DHCP est chargé, comparez l’IP configurée et la MAC en cache avec l’appareil du registre. Validez une seule association après vérification. Les correspondances ambiguës sont écartées. |
| Gérer les appareils masqués | Masquer ou réafficher les candidats à la découverte. Les nœuds déjà configurés restent intacts. |
| Configurer Internet (WAN) | Choisir séparément les entités de connectivité, de débits descendant et montant et de latence. Régler la durée de validité des mesures. Les valeurs compatibles sont converties en Mbit/s et en ms. Quand l’entité de connectivité publie un attribut `link_type`, comme l’intégration Orange Livebox, le type d’accès (par exemple **Fibre XGS-PON**) s’affiche dans l’en-tête et la fiche Internet. **Mesures de la ligne** ajoute des entités facultatives, comme la puissance fibre reçue, affichées telles que Home Assistant les présente. |

Déclarez un parent uniquement si le rattachement physique est connu. Un équipement Wi-Fi sans parent reste visible dans le groupe des bornes inconnues.

Quand une réponse ne peut pas être enregistrée, la fenêtre nomme chaque réglage en cause avec sa section, et dit pourquoi sous le réglage ; touchez une ligne pour y aller. Si les mêmes réglages ont changé ailleurs pendant votre saisie, rien n’est enregistré et vos réponses restent affichées : **Recharger en gardant mes réponses** les remet dans le formulaire et vous montre la valeur en vigueur de ce qui a changé des deux côtés, **Recharger sans les garder** repart de ce qui est enregistré.

### Intégrations Home Assistant facultatives

Centre réseau peut réutiliser les entités compatibles déjà présentes. Ajoutez ces intégrations selon les mesures qui vous manquent.

Consultez le [catalogue des intégrations par usage](README.md#intégrations-prises-en-charge) pour les capacités et les liens de configuration.

### Fournisseurs de connectivité

- **Ping** utilise l’observateur choisi et le chemin physique déclaré pour corréler les pannes. La fiche indique si l’observateur ou le chemin manque.
- Le **capteur d’état officiel Uptime Kuma** supervise un service par défaut. Une indisponibilité apparaît dans la fiche sans ouvrir à elle seule un incident d’équipement. Choisissez **Joignabilité de l’équipement** lorsque le moniteur vérifie l’hôte lui-même. Un moniteur en attente ou en maintenance ne fournit aucune mesure de connectivité récente.
- Les **anciens capteurs binaires Uptime Kuma** contrôlent la joignabilité par défaut. Choisissez **Supervision d’un service** pour un contrôle applicatif.
- **MQTT** lit une des entités de l’appareil, de préférence une qu’il publie souvent comme son signal Wi-Fi : un message plus récent que l’âge maximal indique qu’il est connecté ; une entité rendue indisponible par sa dernière volonté, qu’il est déconnecté ; une valeur ancienne sans nouvelles ne dit rien. Après un démarrage de Home Assistant, un appareil dont l’entité reste indisponible depuis le démarrage dispose de l’âge maximal pour s’annoncer (**En attente de l’annonce de l’appareil MQTT**) avant d’être compté absent. Tant que le client MQTT de Home Assistant est déconnecté de son broker, la fiche indique **Broker MQTT déconnecté** et aucun appareil n’est compté hors ligne pour autant.
- Les **intégrations qui publient au changement** (ESPHome, Shelly et les autres intégrations dont le manifeste indique `local_push` ou `cloud_push`) n’écrivent un état de connectivité que lorsqu’il change. Leur entité de connectivité compte comme actuelle tant qu’elle est disponible, quel que soit l’âge de son dernier état : « connecté » vaut jusqu’à ce que l’intégration dise autre chose. Pour une intégration locale (`local_push`), l’entité qui devient indisponible signifie que l’appareil est absent ; après un démarrage de Home Assistant, un appareil dont l’entité est restée indisponible depuis le démarrage dispose de l’âge maximal pour s’annoncer avant d’être compté absent. Une intégration cloud (`cloud_push`) perd aussi ses entités quand son service ou l’accès Internet est coupé : son entité indisponible ne dit rien de l’appareil.

- Les **trackers d’appareil** comptent pour un équipement sans entité de connectivité propre : son tracker de routeur, le tracker adopté avec son appareil Home Assistant et les trackers des signalements qui lui sont rattachés, comme un tracker Nmap. Un tracker qui a répondu dans l’âge de lecture compte ; un tracker périmé, indisponible ou désactivé ne compte ni pour ni contre. S’ils se contredisent, le plus direct décide : la liste des clients du routeur, puis un balayage du réseau (Nmap, Ping, un écouteur Wi-Fi), puis la position d’un téléphone (GPS), même s’il dit absent. Entre deux routeurs, ou deux balayages, celui qui voit l’appareil décide : un routeur ne liste que ses propres clients, donc l’appareil est absent quand plus aucun ne le voit. Entre deux positions, la plus récente décide. Le groupe État de la fiche dit quel tracker a décidé, avec l’âge de son relevé, et ce que dit chaque autre tracker ; **Diagnostic** les liste tous dans un tableau, sous Chemin et sources, avec leur rôle (décide, en réserve, ignoré). Quand tous sont périmés, l’équipement est sans nouvelles et son tracker est nommé comme source muette. Un tracker qui le dit absent n’est qu’un indice faible : il n’ouvre aucun incident. Un équipement que vous observez seulement, comme un téléphone, un ordinateur portable ou un décodeur, affiche alors **Absent ou éteint**, et sa fiche dit quand il a été vu pour la dernière fois ; un équipement supervisé est sans nouvelles, « absent selon son tracker de présence ». Quand c’est le routeur qui ne répond plus, rien ne dit si l’équipement est absent : il reste sans nouvelles. Certaines intégrations font le ménage et retirent les trackers des clients absents, d’elles-mêmes ou avec un bouton (TP-Link Router et ASUSRouter le font) : l’équipement garde sa place et ses réglages, n’est plus dans la liste du routeur, et est relu dès son retour. Une entité de connectivité choisie dans le formulaire de l’équipement reste la seule source de présence, comme avant.

La fiche distingue le fournisseur configuré, la qualité de la mesure et la source retenue pour l’état effectif. Elle signale aussi les unités incompatibles pour la puissance ou le débit. Les diagnostics regroupent la qualité des mesures par fournisseur sans inclure les identifiants des entités ou appareils.

### Associations avec Home Assistant

| Association | Fonctionnement |
| --- | --- |
| Appareil | Le sélecteur natif associe l’appareil physique. Son fabricant et son modèle apparaissent dans la fiche lorsque le registre les fournit. Quand la présence d’un équipement vient du traceur du routeur adopté avec lui, lier un autre appareil est refusé une fois, avec le moyen de garder cette présence : choisir le traceur dans **Présence**, avec le routeur qui le signale. |
| Pièce et étage | Choisissez une **Pièce**, ou laissez le champ vide pour suivre celle de l’appareil associé. L’appareil créé par Centre réseau est dans cette pièce aussi, et [une pièce choisie sur sa page](#les-appareils-dans-home-assistant) devient celle de la fiche. L’étage découle de la pièce. |
| Étiquettes | Sélectionnez plusieurs **Étiquettes**. La fiche réunit celles de la configuration et celles des deux appareils. La pièce et les étiquettes choisies explicitement s’appliquent aussi à l’appareil créé par Centre réseau pour le ciblage dans Home Assistant. |
| Entités | Configurez séparément la connectivité de l’hôte, les services Kuma, la puissance, l’état de l’interrupteur et le trafic. Les sources WAN se règlent au niveau de l’intégration. La sonde peut se trouver dans une autre pièce que l’équipement supervisé. |
| Liaisons réseau | Déclarez le parent physique et le type de liaison. Un intermédiaire dans le registre HA peut être un pont d’intégration. Il ne prouve pas le câblage. |
| Groupes, catégories et zones | Un groupe agrège des entités, une catégorie classe les éléments d’un tableau HA et une zone représente une présence géographique. Ces objets ne déterminent pas la pièce d’un équipement réseau. |

Les vues d’équipements permettent une recherche par pièce, étage, étiquette, fabricant ou modèle. Le renommage d’une pièce, d’un étage ou d’une étiquette apparaît à la prochaine actualisation. [Organisation dans Home Assistant](https://www.home-assistant.io/docs/organizing/).

Dans la fiche de configuration de l’équipement, **Services Uptime Kuma** permet de sélectionner les capteurs d’état de plusieurs services, par exemple HTTPS et DNS. La fiche affiche le nom et l’état de chaque moniteur. Le délai maximal de fraîcheur configuré pour l’équipement s’applique à chacun. La disponibilité de l’hôte et les incidents réseau dépendent toujours de la source de connectivité. Retirez un moniteur de la sélection pour cesser de l’afficher.

Le champ **Icône de l’équipement** permet de choisir une icône Home Assistant, par exemple `mdi:nas`, `mdi:monitor` ou `mdi:cellphone`. Effacez ce choix pour rétablir la sélection automatique. L’intégration utilise en priorité l’icône personnalisée de l’entité de connectivité. Pour un équipement générique, elle examine aussi les entités représentatives de l’appareil Home Assistant associé. Lorsque leurs indications sont ambiguës, le type d’équipement détermine l’icône.

La fiche garde l’état et la connexion dans son en-tête. Les adresses, l’emplacement et les services surveillés apparaissent dessous. Ouvrez son onglet **Diagnostic**, puis **Détails techniques**, pour voir les entités lues et la qualité de leurs mesures.

![Fiche avec le service HTTPS disponible et le service DNS indisponible](../screenshots/sources-fr.jpg)

## Ajouter la carte Lovelace

[English](../user-guide.md#add-the-lovelace-card)

[Choisir une carte, voir son éditeur et consulter toutes les options](cartes.md).

Dans un tableau de bord, choisissez **Modifier le tableau de bord → Ajouter une carte** et recherchez **Centre réseau**. Pour une configuration manuelle, utilisez le type YAML indiqué.

| Carte Lovelace | Type YAML |
| --- | --- |
| Centre réseau · Vue d’ensemble | `custom:network-center-overview-card` |
| Centre réseau · Vue d’ensemble sans onglets | `custom:network-center-home-card` |
| Centre réseau · Infrastructure | `custom:network-center-infrastructure-card` |
| Centre réseau · Liste des équipements | `custom:network-center-tree-card` |
| Centre réseau · Schéma du réseau | `custom:network-center-diagram-card` |
| Centre réseau · Wi-Fi | `custom:network-center-wifi-card` |
| Centre réseau · Incidents | `custom:network-center-incidents-card` |
| Centre réseau · Explorateur réseau | `custom:network-center-explorer-card` |
| Centre réseau · Constellation du réseau | `custom:network-center-constellation-card` |
| Centre réseau · Carte du réseau | `custom:network-center-map-card` |
| Centre réseau · Incohérences réseau | `custom:network-center-conflicts-card` |
| Centre réseau · Synthèse du foyer | `custom:network-center-summary-card` |

Dans le tableau de bord, ouvrez le menu de la carte, choisissez **Modifier**, puis **Enregistrer** après vos changements. Les douze cartes proposent un éditeur visuel. Les filtres avancés d’une carte de dessin (pièces, étiquettes, équipements exclus) se replient dans une section qui compte les filtres actifs ; un réglage qui dépend d’un autre, comme l’illustration de l’en-tête ou les animations des liens, est grisé avec la raison tant que l’autre est désactivé ; si le formulaire ne se charge pas, l’éditeur le dit et propose de réessayer et le guide de la carte. La liste, le Wi-Fi et le schéma permettent de sélectionner la branche, la famille et l’état. Le schéma propose aussi les libellés, la passerelle Internet et un affichage compact ; la constellation propose aussi la passerelle Internet. La vue d’ensemble regroupe ces réglages. La carte Incidents filtre par sévérité. Pour la synthèse du foyer, choisissez les deux capteurs LAN et WAN accessibles à l’utilisateur.

<a href="../screenshots/editor-fr.jpg"><img src="../screenshots/editor-fr.jpg" width="340" alt="Éditeur visuel de la carte Schéma dans Home Assistant"></a>

![Synthèse du foyer](../screenshots/summary-fr.jpg)

**Schéma compact avec passerelle Internet**

![Schéma compact](../screenshots/compact-fr.jpg)

Dans le panneau, **Administration → Import et sauvegarde** télécharge la sauvegarde complète des réglages et en restaure une ; dans les options de l’intégration, **Configurer → Sauvegarder et restaurer** affiche le YAML du graphe ou de la sauvegarde complète à copier. Les étapes des équipements des options de l’intégration sont rangées dans leur sous-menu **Équipements**. La sauvegarde complète contient l’arbre et tous les réglages de **Configuration** : les alertes avec leurs règles et leurs destinataires, les seuils, les délais de supervision, la découverte et ses sondes, les sources réseau, l’accès Internet et l’affichage. Elle contient aussi ce que vous avez décidé : les signalements confirmés ou refusés, les appareils exclus ou distingués d’un autre, les réseaux refusés, et les fabricants et modèles que vous avez saisis. Un réglage dont la sauvegarde ne parle pas, parce qu’il n’existait pas quand elle a été faite, reste tel quel, et la confirmation compte ces réglages. La carte de l’intégration dans **Paramètres → Appareils et services** ouvre le panneau, même quand la barre latérale ne le liste pas. Conservez cette copie en privé. Pour restaurer, collez le YAML, relisez le bilan des changements et confirmez. Des entités, des pièces, des étiquettes ou des appareils absents de ce Home Assistant ne bloquent jamais une restauration : la confirmation les nomme, tout le reste est restauré, et **Administration → À faire** liste les équipements concernés. Une entité qui revient sous le même nom dans les 30 jours est reprise toute seule : vous pouvez donc restaurer d’abord, et installer vos intégrations ensuite. La sauvegarde précédant la restauration reste consultable. L’historique des incidents et la maintenance en cours sont propres à l’instance. **Retirer un équipement** affiche ses enfants directs et l’observateur avant confirmation. Sélectionnez un autre parent ou laissez les enfants détachés.

Pour un équipement dormant, indiquez la période de retour et la tolérance : comme tous les délais des formulaires, ils se saisissent comme une durée (jours, heures, minutes, secondes), un jour s’écrit donc un jour et non 86 400 secondes. Chaque preuve que l’équipement répond compte comme un retour : une mesure de connectivité positive, une réponse qui tient encore (une intégration qui publie sur changement garde son état tant que l’appareil est connecté) ou, pour un appareil MQTT, chaque message de l’entité choisie comme présence. Entre deux retours, le statut indique la veille. Passé le délai sans retour, le statut indique un retard. Après un redémarrage, le calcul dépend de la dernière mesure disponible.

Exemple pour afficher le schéma sur sa propre carte.

```yaml
type: custom:network-center-diagram-card
```

La carte **Vue d’ensemble** conserve les six onglets et s’ouvre sur la **Vue d’ensemble** : les bornes Wi-Fi sous leur routeur et ce qui est à surveiller ; **Infrastructure**, son deuxième onglet, est l’ossature du réseau en un tableau. Les cartes **Liste**, **Schéma**, **Wi-Fi** et **Incidents** peuvent être placées côte à côte. Chaque carte conserve ses propres filtres. La carte Schéma propose le zoom, le choix des libellés et le chemin depuis l’observateur. La maintenance et le transfert YAML se font dans le panneau latéral.

![Carte Schéma en disposition horizontale](../screenshots/diagram-card-fr.jpg)

La carte suit le thème Home Assistant actif. Le schéma utilise des pictogrammes plats et des traits neutres. Le graphe va de gauche à droite sur une carte large et de haut en bas sur une carte étroite. Le bandeau légèrement teinté affiche l’état LAN et une synthèse WAN distincte. Ajoutez `illustration: false` pour utiliser l’en-tête classique ou `animations: false` pour immobiliser la carte. La préférence système de réduction des animations est appliquée automatiquement.

Les points des équipements en ligne pulsent doucement. Pour matérialiser l’activité d’une liaison, choisissez **Capteur de débit du lien avec le parent** dans la configuration du nœud enfant. Le trait s’anime uniquement si le débit mesuré est récent et positif. La fiche affiche la valeur en Mbit/s. Un débit nul, périmé, absent ou incompatible laisse le lien immobile.

- **Schéma** et **Liste** affichent l’arbre physique déclaré. Combinez une recherche par nom, adresse IP ou famille avec un état et un type de liaison. Sous la recherche, les pastilles sont groupées par critère, **État** puis **Liaison**, et indiquent combien d’équipements chaque valeur concerne ; chaque groupe a son propre **Tous**, les groupes se combinent, **À rattacher** garde les clients Wi-Fi dont la borne n’est pas encore identifiée, et sélectionner de nouveau une pastille active la retire. Chaque ligne de la liste affiche l’adresse IP sous le nom, et les équipements connus seulement sur le réseau de leur routeur sont regroupés dans une ligne repliable avec leur nombre. Les parents des résultats restent visibles. La liste retrouve les branches repliées lorsque vous effacez la recherche et les filtres.
- **Wi-Fi** présente des tuiles par borne, avec une recherche et un filtre par état. **Borne inconnue** garde les clients dont la borne n’est pas encore identifiée. Un client qui ne répond pas, ou qui dort, montre son état et sa bande à la place de son adresse. L’adresse IP s’affiche selon l’équipement.
- **Incidents** liste les incidents actifs et donne accès à l’historique. Filtrez avec les pastilles **Tous**, **Mineur** et **Critique** dans les deux vues ; les incidents actifs affichent leur nombre par sévérité. Sélectionnez **Résolus** pour afficher les dates d’ouverture et de résolution et le motif de clôture. Parcourez l’historique avec **Précédents** et **Suivants**, qui n’apparaissent que s’il dépasse une page, et **Actualiser**. Choisissez une cause connue, ou **Ouvrir la fiche**, pour ouvrir sa fiche ; dans le panneau latéral, elle s’affiche à côté des incidents. Un incident ouvert dont la cause ne répond pas s’intitule « … ne répond plus », avec sa dernière réponse quand elle est connue et l’équipement amont qui répond encore ; une phrase sous la liste distingue **Maintenance** et **Marquer comme éteint exprès**.

- Sélectionnez un équipement pour lire ses états propre et effectif, le motif, la confiance, le parent, la couverture de branche, les incidents actifs et les sources configurées. La puissance apparaît si elle est disponible. Le lien vers l’appareil Home Assistant est proposé lorsqu’une association existe.

| La carte Vue d’ensemble | Vue Wi-Fi |
| --- | --- |
| ![Carte Vue d’ensemble avec les bornes Wi-Fi et ce qui demande votre attention](../screenshots/card-fr.jpg) | ![Tuiles de la vue Wi-Fi regroupées par borne](../screenshots/wifi-fr.jpg) |

| Liste filtrée | Incidents actifs |
| --- | --- |
| ![Liste filtrée sur le Wi-Fi hors ligne avec les parents physiques visibles](../screenshots/filters-fr.jpg) | ![Historique des incidents résolus sur un réseau de démonstration](../screenshots/incidents-fr.jpg) |

Dans une carte étroite, le schéma passe en disposition verticale. Cette capture montre le rendu en thème sombre.

<a href="../screenshots/card-fr-dark.jpg"><img src="../screenshots/card-fr-dark.jpg" alt="Schéma vertical en thème sombre" width="280"></a>

## Utiliser le panneau latéral

[English](../user-guide.md#use-the-sidebar-panel)

Le panneau est activé par défaut. Pour le masquer, ouvrez **Paramètres → Appareils et services → Centre réseau → Configurer → Affichage** et désactivez **Afficher Centre réseau dans la barre latérale**. Le réglage prend effet sans redémarrage. Les cartes Lovelace et la supervision restent actives.

Ouvrez **Centre réseau** dans la barre latérale. Il réunit les vues des cartes et ajoute le rapport de qualité, la liste des appareils, la maintenance et le transfert YAML.

Toutes les captures utilisent un réseau de démonstration.

### L’en-tête et les onglets

L’en-tête est le même sur tous les onglets : il indique **N en ligne sur M équipements supervisés**, M comprenant les appareils en veille, en maintenance ou éteints exprès, ajoute **N hors ligne** quand certains ne répondent pas et compte à part les appareils en veille ou en maintenance ; sur téléphone, il garde l’état et l’accès Internet, et la barre d’onglets s’estompe du côté où d’autres onglets attendent. L’en-tête affiche **Trafic ↓** et **Trafic ↑** : le trafic au dernier relevé, pas le débit de la ligne ; les mesures gardent une seule décimale. Une latence de 5 secondes ou plus, en général un test de débit arrivé à expiration, s’affiche **Mesure en échec**. Sur un téléphone, l’en-tête garde une ligne courte de comptes, par exemple « À surveiller · 36/39 en ligne · 3 hors ligne · 2 en veille », et l’accès Internet. Les équipements sans nouvelles sont comptés à part, en orange, jamais parmi ceux hors ligne ; l’état autrefois nommé Inconnu se lit partout **Sans nouvelles**.

Le panneau compte neuf onglets et s’ouvre sur le premier : **Vue d’ensemble**, **Infrastructure**, **Réseau**, **Wi-Fi**, **Qualité**, **Incidents**, **Journal**, **Administration** et **Configuration**. Un clic dans un onglet ne le quitte jamais : on change d’onglet par la barre d’onglets seulement. Un équipement affiche sa fiche à côté de la liste là où l’onglet a une colonne de détail (**Vue d’ensemble**, **Infrastructure**, **Réseau**, **Wi-Fi**, **Incidents**), par-dessus le dessin dans le schéma, la constellation et la carte, et dans une fenêtre par-dessus la page ailleurs ; les réglages et les revues qui appartiennent à un autre onglet s’ouvrent eux aussi dans une fenêtre. Un lien qui ouvre une page de Home Assistant porte une marque de lien externe. L’adresse du panneau nomme la vue ouverte (`?view=wifi`, par exemple) et, dans **Administration** et **Configuration**, la section ouverte et l’état de la liste des appareils : un favori ou un lien copié rouvre la même chose. Les boutons Précédent et Suivant du navigateur parcourent les vues et les sections ouvertes, et vous rendent l’endroit où vous lisiez et la commande utilisée. Tant qu’une fenêtre est ouverte, Précédent la ferme, après avoir demandé ce que devient ce qui n’est pas enregistré. Une adresse qui nomme une vue absente du panneau ouvre la vue par défaut et le signale.

Les filtres sont groupés par critère (**État**, **Liaison**, **Borne**, **Sévérité**), chacun avec son propre **Tous**, et les groupes se combinent. Vous pouvez passer d’une vue à l’autre et retrouver la branche, le zoom et la position de lecture tant que le panneau reste ouvert. Sur téléphone, la fiche d’un équipement monte du bas de l’écran, ses actions à portée de pouce.

### Vue d’ensemble et Infrastructure

[English](../user-guide.md#overview-and-infrastructure)

La **Vue d’ensemble** répond à une question : y a-t-il quelque chose à faire ? Si oui, **À surveiller** est le premier pavé de la page ; sinon, il n’y est pas. Il se lit en groupes : les équipements qui **ne répondent pas**, les plus graves d’abord ; les **bornes sans leur câble** (voir [plus bas](#une-borne-qui-a-perdu-son-câble)) ; les équipements **sans nouvelles**, dont rien ne dit l’état, chaque ligne disant ce qui manque (depuis quand sa source ne dit plus rien, avec le nom de cette source, ou que la source est indisponible dans Home Assistant, désactivée, encore en attente de l’appareil, ou absente) ; ce qui est **à faire** ; les **appareils à trier** ; puis les états **voulus** (en veille, en maintenance, éteint exprès), qui ne demandent rien : seuls, ils ne font pas apparaître le pavé, et l’en-tête les compte. Dès que deux groupes ont quelque chose à montrer, le filtre à côté du titre en garde un seul. Chaque ligne donne l’adresse IP de l’équipement, ou son adresse MAC quand aucune IP n’est connue. Sélectionnez une ligne pour lire sa fiche à droite.

![Vue d’ensemble dans le panneau latéral](../screenshots/panel-overview-fr.png)

**À faire** et **Appareils à trier** amènent sur la première page ce qui attend dans **Administration** : inutile d’y aller pour le savoir. **À faire** a une ligne par problème, le plus grave d’abord. **Appareils à trier** tient en une ligne, avec son nombre, dès qu’il y en a plusieurs : appuyez dessus pour déplier la liste, l’appareil vu en dernier d’abord, et encore pour la replier. Sélectionnez un appareil ou un problème pour le traiter : la fenêtre s’ouvre par-dessus la vue d’ensemble, et l’appareil suivant s’affiche dès que vous avez répondu. Pour répondre à plusieurs appareils à la fois, ou pour chercher, passez par **Administration → Appareils**. Un problème qu’un autre groupe dit déjà, comme une source qui ne répond plus, n’est pas répété.

Sur un grand écran viennent ensuite les **Sources d’information**, puis les **Bornes Wi-Fi**, et sélectionner un équipement affiche sa fiche à droite, à une place réservée tant que rien n’est sélectionné, si bien que rien ne bouge. L’équipement sélectionné est entouré partout où la vue d’ensemble le nomme. Sur un téléphone, **Bornes Wi-Fi** vient avant les sources, et la fiche monte du bas ; **À faire** tient aussi dans son titre, avec son nombre, jusqu’à ce que vous appuyiez dessus.

**Bornes Wi-Fi** dessine un cadre par routeur, avec ses bornes en dessous, dans l’ordre de leurs noms. Un répéteur branché derrière un autre vient sous celui-ci. Chaque ligne dit comment la borne est reliée, et une barre montre ses clients connus par bande. Une borne sans client connu reste affichée avec un compte de zéro, tout comme un routeur ou une box dont vous avez déclaré les radios.

- **L’une ne répond plus :** c’est écrit en rouge, à la place de ses clients.
- **L’une continue sans son câble :** sa ligne indique **Wi-Fi au lieu du câble** en orange (voir [plus bas](#une-borne-qui-a-perdu-son-câble)).
- **Un canal est chargé :** sa bande est nommée en orange, ou signalée par un triangle quand la place manque. Cette information vient d’un [écouteur Wi-Fi](#écouteurs-wi-fi).
- **Beaucoup de bornes :** elles se rangent en colonnes, puis les premières s’affichent et **Voir les N autres** déplie la liste. Celles qui ne répondent plus, dont un canal est chargé ou qui continuent sans leur câble restent toujours visibles.
- **Non rattaché :** rien ne dit de quel routeur dépendent ces bornes. Ouvrez-en une, puis **Modifier**, pour donner son parent.

Sélectionnez une ligne pour ouvrir sa fiche à côté de la page. Les clients qu’un routeur voit sur son réseau sans qu’aucune source dise quelle borne les sert ne sont pas une borne : tant que certains répondent, **À faire** le dit, par exemple « Appareils à placer · 3 », et sa ligne ouvre la fenêtre qui les place (sur une carte de tableau de bord, c’est un bandeau sous les bornes) ; quand aucun ne répond, il n’y a rien à faire, et une ligne discrète sous les bornes indique « Réseau Routeur : aucun client à placer. 4 clients absents (3 hors ligne, 1 en veille ou en maintenance) n’ont pas de borne connue pour l’instant. » Quand l’intégration TP-Link Router ne fournit pas la borne de chaque client, la ligne **Sources réseau** de **À faire** le dit ; sa fenêtre indique l’option à activer ou, si elle l’est déjà, que sa collecte s’est arrêtée et qu’il faut recharger l’intégration, et ouvre l’intégration.

Un équipement observé dont l’état est inconnu ne figure pas dans **À surveiller**.

**Sources d’information** montre tout ce que lit Centre réseau, en six groupes autour de lui : **Qui est connecté**, **Adresses**, **Noms et fabricants**, **Accès Internet**, **Trafic et énergie** et **Appareils Home Assistant**. Chaque source porte une marque, par sa forme autant que par sa couleur :

| Marque | Signification |
| --- | --- |
| Point vert | **Active** : elle répond. |
| Losange orange | **Ne répond plus**, depuis plus de dix minutes. Une source à plusieurs connexions dit combien ne répondent plus. |
| Demi-point bleu | **Muette** : elle est activée et répond, mais n’apporte rien. Par exemple un scanner dont tous les trackers sont désactivés dans Home Assistant, ou une intégration qu’aucun équipement n’utilise. |
| Cercle vide | **Désactivée** dans Centre réseau. |

Sélectionnez un groupe pour lire, à droite, ce qu’apporte chacune de ses sources ou pourquoi elle ne dit rien, avec son interrupteur, qui s’applique tout de suite. **Ouvrir l’intégration**, au bout de la ligne de chaque intégration, mène à sa page dans Home Assistant, où se trouvent ses réglages. Sur un téléphone, le pavé vient en dernier et se réduit aux comptes ; **Voir le détail** ouvre la même page.

Quand une source ne répond plus, **À surveiller** la montre en premier, sur une seule ligne qui remplace tous les appareils qu’elle laisse sans nouvelles ; sélectionnez-la pour les voir. Le Journal note la panne et sa fin, dans **Système**. Aucune notification n’est envoyée.

![Une source qui ne répond plus, avec son détail](../screenshots/information-sources-fr.png)

#### Une borne qui a perdu son câble

Une borne d’un réseau maillé dont le câble est coupé, ou débranché, continue par le Wi-Fi. Rien ne s’arrête : elle répond et ses appareils restent connectés, souvent moins vite, si bien que la panne peut durer des semaines sans être vue. Quand son routeur dit qu’il voit maintenant la borne en Wi-Fi, et que cela dure depuis dix minutes, Centre réseau le signale :

- **À surveiller** la nomme, avec l’heure du début, et sa ligne dans **Bornes Wi-Fi** indique **Wi-Fi au lieu du câble** ;
- sa fiche le dit à la place de sa liaison, les dessins la montrent sur une liaison radio, et les débits de bout en bout ne comptent plus sur ce câble ;
- le Journal garde une ligne quand le câble est perdu, et une quand il est revenu, avec la durée ;
- vous êtes prévenu comme pour [un équipement important qui ne répond plus](#qui-est-prévenu-et-quand), puis de nouveau quand le câble est revenu, sauf si vous avez choisi de ne pas être prévenu de son retour.

Trois conditions : la borne est déclarée **filaire**, sa fiche a l’entité de suivi que lui donne son routeur (**Modifier → Présence → Entité de suivi du client sur le routeur**, ou celle de son appareil Home Assistant), et ce routeur l’a vue au moins une fois sur son câble. TP-Link Router le dit pour les bornes d’un réseau EasyMesh. Une borne que son routeur a toujours vue en Wi-Fi est une déclaration à corriger : **Administration → À faire** la signale dans **Cohérence**. Si la borne doit désormais fonctionner sans câble, déclarez sa liaison en **Maillage** et l’avertissement s’en va.

**Infrastructure**, le deuxième onglet, est l’ossature du réseau en un tableau : passerelles, routeurs, switchs et bornes, indentés sous leur parent, chacun avec son **adresse MAC**, son **adresse IP**, son lien montant et ce qu’il porte. La recherche trouve n’importe quel équipement par nom, adresse MAC ou IP : l’ossature d’abord, puis, sous **Ailleurs dans le réseau**, les autres appareils. Sélectionnez une ligne pour lire sa fiche à côté du tableau.

![Infrastructure dans le panneau latéral](../screenshots/panel-infrastructure-fr.png)

### Onglet Réseau : les cinq vues

**Réseau** montre le même arbre de cinq façons, au choix d’un seul sélecteur : **Liste**, **Explorateur**, **Schéma**, **Constellation** et **Carte** ; l’onglet rouvre la dernière vue utilisée, et les anciennes adresses `?view=topology` et `?view=diagram` ouvrent la vue correspondante. Chaque vue utilise la carte Lovelace correspondante avec l’en-tête du panneau.

Le panneau occupe la hauteur disponible. L’en-tête et la navigation restent visibles pendant le défilement de la vue. Les vues Liste, Schéma, Explorateur, Constellation, Carte, Wi-Fi et Incidents utilisent leurs cartes Lovelace. L’inventaire contient la revue des appareils ; Administration, ce qui est à faire (dont les incohérences réseau et les appareils à placer), les équipements, la maintenance et le transfert YAML ; Configuration, l’affichage et les sources réseau. Dans les deux vues de navigation, **Branche** indique le nombre de connexions directes affichées et **Fin de branche** indique que le parcours se termine ici. Dans toutes les vues, sélectionner un appareil ouvre sa fiche ; la sélection vous suit entre les cinq vues de **Réseau**, et chaque autre onglet garde la sienne. Sur grand écran, l’Explorateur garde la colonne de la fiche réservée : ouvrir une fiche ne le redimensionne jamais. Le chemin de la sélection, au-dessus du graphique ou dans la fiche d’un dessin, liste ses ancêtres ; une étape hors de la branche affichée, comme la bulle de l’équipement amont, sélectionne cet appareil et élargit la vue pour l’inclure. Sélectionnez **Internet** dans le schéma ou la constellation pour lire le type d’accès, les mesures WAN et les mesures de la ligne.

- Les liaisons ont des coudes arrondis. Les traits pleins représentent les liens filaires, les tirets le Wi-Fi et le maillage, les pointillés les liens inconnus. Un câble dont le débit est déclaré prend la couleur de ce débit, plus soutenue et plus épaisse quand il est plus rapide ; la légende les nomme. Une lueur parcourt les câbles qui répondent, plus vite sur une liaison plus rapide. Les équipements non rattachés restent visibles sans liaison ajoutée.
- Quand un équipement a au moins trois clients Wi-Fi, ou au moins sept équipements de tout type, le schéma horizontal les regroupe en pastilles d’une ligne dans un cadre en tirets, chacune avec son point d’état.
- Le schéma s’ouvre ajusté à sa largeur, avec les noms à leur taille normale ; seul un dessin plus large que la vue rapetisse, jusqu’à 70 % au plus. Sur un grand réseau, quand le dessin est plus haut que la vue, les appareils d’extrémité de chaque parent sont repliés en groupes comme « 9 clients Wi-Fi » ou « 5 appareils filaires · 1 hors ligne », si bien que toute l’infrastructure se voit d’un coup : sélectionnez un groupe pour déplier ses appareils à côté de lui, ceux qui ne répondent pas en premier, ou utilisez **Tout déplier** ; une recherche, un filtre ou une sélection faite ailleurs déplie les groupes concernés. Le schéma défile vers le bas quand il reste plus haut que la vue. Les icônes au-dessus du dessin dézooment, zooment et montrent tout le dessin, à la même place dans les trois dessins ; celle qui montre tout le dessin reste en surbrillance tant qu’elle est active. Faites défiler dans les deux directions ou utilisez les flèches du clavier dans la zone du schéma. La légende sous le dessin liste les types de liaison et les états affichés.
- Choisissez les noms, les adresses IP ou les marqueurs seuls. La recherche surligne les résultats et cadre le premier.

![Schéma avec le chemin vers l’observateur mis en évidence](../screenshots/panel-fr.jpg)

Renseignez **Sous-réseaux LAN desservis** sur le routeur ou la passerelle pour regrouper les clients Wi-Fi par réseau. Le lien en pointillés indique que la borne est inconnue. Un parent déclaré ou une borne estimée de façon unique a priorité.

Pour estimer le rattachement Wi-Fi, modifiez le routeur, la passerelle ou la borne et renseignez **Sous-réseaux des clients Wi-Fi**. Saisissez un ou plusieurs réseaux au format CIDR IPv4, séparés par des espaces, comme `192.0.2.0/24 198.51.100.0/24`. Renseignez la liaison Wi-Fi et l’adresse IPv4 du client. Les vues Schéma et Wi-Fi indiquent **Wi-Fi estimé par IP** si une seule borne correspond. Le parent choisi manuellement est prioritaire. Les clients de sous-réseaux partagés ou qui se chevauchent restent sans rattachement. L’adresse IPv4 seule ne permet pas de suivre les changements de borne sur un même sous-réseau. L’estimation agit uniquement sur l’affichage.

Sur grand écran, **Schéma**, **Constellation** et **Carte** donnent toute la largeur au dessin : la recherche, **Affichage** et le zoom sont sur la ligne des vues, à la même place dans les trois, et la fiche de l’appareil que vous sélectionnez s’ouvre par-dessus le côté droit du dessin, qui glisse juste assez pour que cet appareil reste visible. Un dessin n’a pas de barre de défilement : faites-le glisser à la souris ou au doigt ; là où il continue au-delà de son cadre, le bord s’estompe avec une flèche. Le schéma se recadre chaque fois qu’il réapparaît ; un dessin haut s’ouvre là où le plus d’appareils sont visibles, la chaîne de la racine restant en vue. Sur un téléphone ou une tablette, deux doigts zooment le schéma et la constellation, et un doigt les déplace. La dernière icône de la barre donne tout l’écran à chacun d’eux, et la même icône ramène la page ; tournez le téléphone et le dessin suit. La **Carte** va plus loin : elle répond aux mêmes gestes que les cartes de Home Assistant, et chaque appareil peut y être déplacé ([Carte du réseau](cartes.md#network-graph)). Dans la constellation, maintenez le doigt sur une borne ou un switch, puis glissez, pour le déplacer avec son anneau. Dans **Constellation**, tant que des clients répondent sans borne connue, un bouton sur la ligne des vues les compte (**3 clients à rattacher**) et pose la question pour chacun, comme décrit dans [Clients sans borne connue](#clients-sans-borne-connue) ; sur un téléphone, ce bouton est au bas du dessin. Dans **Liste** et **Explorateur**, le sélecteur de vue partage sa ligne avec le chemin de l’explorateur et, dès qu’un appareil est sélectionné, **Rattacher à…** ; dans les dessins, et sur un téléphone dans toutes les vues, cette commande attend dans la fiche, derrière **Plus**.

Les barres de défilement se font discrètes : seule la zone sous votre souris montre la sienne, une barre fine.

Dans l’explorateur, chaque ligne commence par l’adresse IP de son équipement, ou son adresse MAC quand aucune IP n’est connue.

![Explorateur dans le panneau](../screenshots/panel-explorer-fr.png)

### La fiche d’un équipement

Sélectionnez un équipement pour ouvrir sa fiche. **Chemin de l’observateur** surligne la route physique déclarée. Un équipement déconnecté du graphe indique qu’aucun chemin n’est disponible. La fiche se lit en groupes titrés, **Adresses**, **Emplacement**, **Matériel** et **État** ; l’origine d’une valeur, ou le moment de sa lecture, tient sur une seconde ligne plus discrète. Son pied tient sur une ligne : **Maintenance…** et **Modifier** restent visibles (dans une colonne étroite, **Maintenance…** passe dans **Plus**), et **Plus** réunit les autres commandes : rattacher l’équipement à un autre parent, le marquer comme éteint exprès ou retirer cette déclaration, l’ouvrir dans les autres vues de **Réseau** (**Voir dans l’explorateur**, **Voir sur le schéma**, **Voir dans la constellation**, **Voir sur la carte**), ouvrir son appareil dans Home Assistant et, en dernier, [le supprimer](#supprimer-un-équipement). Hors de l’onglet **Réseau**, la fiche donne le **Chemin en amont** de l’équipement à la place des autres vues.

Chaque équipement a une seule fiche, d’où qu’on l’ouvre. Elle se lit en onglets : **Aperçu**, **Suivi et signalements**, **Diagnostic**, **Dernières 24 h** et [**Stabilité**](#les-30-derniers-jours-dun-équipement), avec [**Impact**](#ce-qui-sarrête-avec-un-équipement) pour un équipement auquel d’autres sont rattachés. Dans la fiche d’un équipement, **Rattacher à…** ouvre la même fenêtre que la table, sur le parent actuel ; la commande est sur la ligne des vues dans la liste et l’explorateur, et derrière **Plus** partout ailleurs.

**Suivi et signalements** réunit ce que vous décidez pour cet équipement :

- **son suivi** : le superviser, seulement l’observer ou l’ignorer ;
- **ce qui est publié dans Home Assistant** : chaque interrupteur crée une entité, pour vos automatisations et vos tableaux de bord. La fiche montre ces informations dans tous les cas : laissez-les éteints si vous n’en avez pas besoin ailleurs ;
- **qui le voit**, avec les signalements qui lui sont rattachés et de quoi en [dissocier un](inventaire-reseau.md#identifier-un-doublon) ;
- **Fusionner avec une autre fiche…**, qui le compare avec un autre de vos équipements.

Un changement attend **Enregistrer**, qui se place alors au pied de la fiche avec ce qu’il va faire. Vous pouvez consulter un autre onglet entre-temps ; fermer la fiche avant d’enregistrer vous demande si vous voulez **Reprendre la saisie** ou **Abandonner les modifications**. Toutes les fenêtres où vous saisissez ou choisissez quelque chose font de même, le formulaire de modification compris.

### Onglet Wi-Fi

Dans **Wi-Fi**, chaque groupe a un seul titre, la borne ou le réseau du routeur dont la borne reste à identifier, et indique d’où vient son rattachement (signalé par la borne, estimé d’après l’adresse IP, dernière borne connue, connu seulement sur le réseau du routeur, ou déclaré dans l’arbre) ; une borne n’apparaît qu’une fois, et quand ses clients viennent de preuves différentes, la ligne nomme chacune avec son compte ; un groupe dont la borne est inconnue propose **Choisir la borne de ces N clients**. Un client montre son nom et son signal, puis son adresse entière et sa bande ; celui qui ne répond pas montre son état à la place de sa bande.

Une ligne reste au-dessus de la liste : **Clients**, **[Réseaux](#à-quoi-servent-vos-réseaux-wi-fi)** ou **[Conseils](#conseils-wi-fi)**, le nombre de clients au signal faible (sélectionnez-le pour ne garder qu’eux), la recherche, **Affichage** (les filtres par état et par borne, et le sens des niveaux de signal) et le tri, par nom ou par signal. Quand vous ouvrez un client, il reste au même endroit de l’écran pendant que la liste se resserre à côté de sa fiche.

### Onglet Qualité

**Qualité** contient le rapport de qualité du réseau (disponibilité, coupures, latence et trafic sur 1, 7 ou 30 jours, dessinés heure par heure ou jour par jour) ; son **Trafic ↓** et son **Trafic ↑** sont des moyennes sur la période.

### Onglet Incidents

Tant que des incidents sont ouverts, l’onglet **Incidents** porte un compteur, orange tant qu’ils sont tous mineurs et rouge dès que l’un est critique ; chaque incident indique ce qui arrive à sa cause, depuis combien de temps, et propose **Maintenance…** et **Marquer comme éteint exprès** ; le filtre **Actifs** porte le nombre d’incidents ouverts. **Ouvrir la fiche** affiche la fiche de l’équipement à côté des incidents, sans quitter l’onglet. Quand un appareil a cessé de répondre avant que l’intégration ne garde sa dernière réponse, celle-ci est lue une fois dans l’historique de Home Assistant. Un appareil éteint exprès quitte les incidents et compte comme éteint jusqu’à ce qu’il réponde de nouveau ; sa fiche propose **N’est plus éteint exprès**.

### Onglet Administration

**Administration** est l’atelier du réseau, en trois sections : **À faire**, **Appareils** et **Import et sauvegarde**.

**À faire** contient une carte par problème, et chaque carte ouvre la fenêtre qui le règle, par-dessus Administration. Les cartes sont en deux groupes :

- **Sur vos équipements** : les équipements qui ne répondent plus depuis plusieurs jours (3 par défaut, réglable dans **Configuration → Supervision**), que la fenêtre permet de déclarer **Éteint exprès** un par un ou tous ensemble ; les [bornes nommées par un routeur](#une-borne-nommée-par-le-routeur) sans fiche correspondante ; les **Appareils à placer** (clients Wi-Fi sans borne connue, clients vus en filaire sans savoir où, appareils dont personne ne connaît la liaison) ; ce que le réseau contredit de vos déclarations ; les adresses manquantes, les noms à donner, les bornes à compléter, le plan d’adressage et ce que Home Assistant n’a plus ;
- **Sur l’installation** : les destinataires qui n’ont pas reçu leurs [alertes](#notifications), les alertes qui ne quittent pas Home Assistant, un capteur de l’accès Internet introuvable, un routeur qui [se trompe de borne](#écouteurs-wi-fi), les sources réseau à vérifier, un [agent ou un écouteur Wi-Fi](#écouteurs-wi-fi) ou Centre réseau à mettre à jour, un nouveau réseau où se trouve un agent.

![À faire, une carte par problème](../screenshots/to-do-fr.png)

**Voir…** liste les équipements d’une carte dans une fenêtre : un nom ouvre sa fiche, et chaque ligne a sa commande. La fenêtre suit le réseau tant qu’elle est ouverte, et le dit quand il ne reste rien.

![La fenêtre d’une carte](../screenshots/to-do-window-fr.png)

**Appareils** est [la liste unique de vos appareils](#la-liste-des-appareils) : ceux qui attendent une réponse, ceux que vous avez configurés et ceux que vous ignorez.

Rattacher des appareils n’a pas de section à part : les appareils qui attendent sont la carte **Appareils à placer** d’**À faire**, une sélection d’appareils configurés se rattache depuis sa barre, et une liste d’adresses collée se donne depuis cette carte (**Depuis une liste…**) ou sous la table des appareils configurés, le tout dans la même [fenêtre de placement](#client-placement). **Import et sauvegarde** prend un fichier YAML ou un document collé, exporte l’arbre du réseau et télécharge ou restaure la sauvegarde complète des réglages. Il fabrique aussi [le dossier du réseau à imprimer](#dossier-du-reseau).

L’éditeur d’équipement range ses champs par sections, identité et place dans le réseau d’abord, et dit sous chaque réglage ce qu’il fait et ce qui se passe quand il reste vide. Une section ne s’affiche que là où elle s’applique : pas de client Wi-Fi pour un équipement du réseau ou une liaison filaire, pas d’alertes pour un équipement observé, et **Réseau desservi** pour les bornes, les routeurs et les passerelles seulement. Ce qu’un équipement **diffuse** (radios, noms de réseau, BSSID) n’est pas dans ce formulaire : cela se décrit dans **Modifier les radios et réseaux…**, sur sa fiche, et seulement là.

### La liste des appareils

**Administration → Appareils** est une seule liste de tous les appareils que Centre réseau connaît. Chaque appareil s’y trouve une fois, dans l’un de trois états, chacun avec son compte :

- **À trier** : ce qui attend votre réponse, les nouveaux appareils et les questions sur un appareil qui est peut-être l’un des vôtres ;
- **Configurés** : vos équipements, de la racine vers les clients ;
- **Ignorés** : ce que vous avez choisi de laisser de côté.

À côté, trois raccourcis en pointillés montrent une partie de vos appareils configurés, chacun avec son compte : **En pause**, **[Mises à jour](#mises-à-jour-des-équipements)** et **À placer**. La liste s’ouvre sur **Configurés**, puis sur l’état où vous l’avez laissée ; **N à trier**, à côté d’**Appareils**, ouvre directement les appareils à trier. Les incohérences réseau se traitent depuis **Administration → À faire**, et ce qui a changé entre deux dates est la vue **Comparaison** du **Journal**.

Les colonnes sont les mêmes dans les trois états : l’appareil, ses adresses (l’adresse IP au-dessus de l’adresse MAC), ce à quoi il est rattaché, son suivi et qui le voit. Le suivi donne l’état de l’appareil dans une étiquette (**À trier**, **Supervisé**, **Observé** ou **Ignoré**) et, dessous, la question que pose un appareil à trier, par exemple **Même appareil que « NAS » ?**, ou la façon dont la présence d’un appareil configuré est lue. Sur un téléphone, chaque appareil s’empile : son nom, puis le reste dessous.

Une seule ligne d’outils se trouve au-dessus de la liste : la recherche, **Filtres**, **Lancer une découverte**, **Régler la découverte…** et **Ajouter une fiche…**, qui ouvre une fiche vierge. La recherche porte sur les trois états à la fois, et chaque état dit combien d’appareils elle y trouve. Sous les outils, une phrase dit quand la dernière et la prochaine découverte ont lieu et combien de changements la dernière a trouvés. Sur un ordinateur, tout cela reste en place et seule la liste défile ; sur un téléphone, toute la page défile, et **Régler la découverte…** et **Ajouter une fiche…** attendent derrière **⋯**.

![Les appareils à trier](../screenshots/inventory-list-fr.png)

**À trier.** Touchez une ligne pour ouvrir sa fiche. Sous le nom se trouve le fabricant ; sans fabricant déclaré, celui de l’interface réseau est nommé, avec son origine. Un appareil dont l’adresse MAC est privée (inventée par un téléphone ou une montre, et susceptible de changer) l’indique, et les nouveaux appareils d’un même nom qui n’ont que des adresses privées partagent une ligne qui les déplie. Un nouvel appareil signalé par plusieurs intégrations apparaît **une seule fois**, sous le nom qui dit le plus de lui, avec toutes ses sources : votre réponse vaut pour tous ses signalements. La fiche s’ouvre dans une fenêtre au-dessus de la liste, un volet bas sur téléphone, avec **Précédent** et **Suivant** pour parcourir les appareils à trier sans la refermer ; un signalement qui partage une MAC avec un seul équipement possible est accepté d’office et apparaît sous cet équipement, où **Dissocier** le refuse ; une nouvelle adresse voisine de celle d’un routeur, d’un switch ou d’une borne configurés y attend comme interface probable, avec **La rattacher**. Prenez votre temps : le réseau continue de vivre derrière la fiche, et votre réponse n’est refusée que si l’appareil lui-même a changé entre-temps. La fiche dit alors que rien n’a été enregistré et montre ce qu’est l’appareil maintenant.

**Plusieurs à la fois.** Cochez plusieurs nouveaux appareils, ou tous avec la case au-dessus de la liste, et répondez une seule fois : **Ajouter…** avec un même suivi, **Associer…** à l’un de vos équipements, **Ignorer** ou **Supprimer…**. Une question sur un appareil que vous avez peut-être déjà se règle à part. Si un appareil ne peut pas être enregistré, les autres le sont, et il reste coché.

**Une recherche garde ce que vous avez coché.** La barre compte les appareils cochés que la recherche masque (**3 sélectionnés · 2 masqués**) et reste là même sans aucun résultat. Cliquez sur ce compte pour voir toute la sélection, décocher un appareil ou **Garder les visibles**. Une action qui toucherait un appareil masqué les nomme d’abord et demande : **Seulement les visibles** ou **Toute la sélection**. Rien n’est envoyé avant votre réponse. Les appareils configurés fonctionnent de la même façon.

![Trois appareils à trier, une seule réponse](../screenshots/device-sorting-fr.png)

**Configurés.** Tous les équipements configurés, de la racine vers les clients, avec ce à quoi ils sont rattachés, leur suivi, la façon dont leur présence est lue et leurs réglages propres ; un équipement sans parent déclaré nomme la borne sous laquelle une observation le place, avec l’origine de ce rattachement, ou le réseau de son routeur ; une ligne ouvre la fiche de l’équipement, où **Modifier** ouvre ses réglages, et une sélection se rattache à un autre équipement avec **Rattacher à…**, change de suivi ou passe en maintenance en une fois ; **Supprimer…** [supprime la sélection](#supprimer-un-équipement). La barre de sélection reste en bas de la vue pendant que la table défile. Sous un switch, le rattachement ne propose pas de liaison Wi-Fi. Un appareil ajouté depuis les appareils à trier avec son traceur du routeur rejoint aussitôt le réseau de son routeur, avec ce traceur pour présence, et attend parmi les appareils à placer.

![Les appareils configurés, l’un d’eux coché](../screenshots/administration-fr.jpg)

Dans la dernière colonne, **qui voit un appareil** ouvre la même fiche sur son onglet **Suivi et signalements**. La fiche s’ouvre par-dessus la liste : la fermer vous ramène à la ligne d’où vous venez.

**En pause.** Ce qui est suspendu exprès : les appareils en maintenance, chacun avec sa fin et ce qu’il couvre derrière lui, et ceux que vous avez déclarés éteints. Cochez-les pour **Prolonger d’une heure**, **Terminer maintenant** ou **Retirer la déclaration**. La maintenance de **tout le réseau** est sous la liste. Pour suspendre un appareil, cochez-le parmi les configurés et choisissez **Maintenance…** ; elle n’est proposée que là où elle met quelque chose en pause : un équipement supervisé, ou un équipement qui en porte.

![Ce qui est suspendu, avec sa fin et ses commandes](../screenshots/paused-devices-fr.png)

**À placer.** Les appareils que compte la carte **Appareils à placer** d’**À faire**, dans la même table : cochez-en et utilisez **Placer…**.

**Ignorés.** La seule liste des appareils ignorés : elle comprend les appareils exclus de la découverte dans les versions précédentes, et chaque ligne porte **Ne plus l’ignorer…** et **Supprimer…**.

### Mises à jour des équipements

![Les mises à jour des équipements : une à installer, une en cours, ce qui est à jour et ce que Home Assistant ne sait pas](../screenshots/equipment-updates-fr.png)

**Administration → Appareils → Mises à jour** rassemble les mises à jour de vos équipements, ou des appareils que votre recherche nomme :

- **ce qui est à installer**, avec la version installée et la version disponible ; **Voir dans Home Assistant** ouvre la mise à jour, d’où vous la lancez ;
- **ce qui est à jour**, en nommant une version que vous avez choisi d’ignorer dans Home Assistant ;
- **ce que Home Assistant ne sait pas**, avec la version quand elle est connue.

Centre réseau lit les entités de mise à jour de Home Assistant, quelle que soit l’intégration d’où elles viennent : beaucoup de caméras, de serveurs de stockage, de passerelles Zigbee et de bornes en ont une. Il regarde l’appareil relié à la fiche et les autres appareils qui portent la même adresse MAC. Un équipement sans entité de ce genre est rangé parmi ceux qu’on ne connaît pas : Centre réseau ne cherche aucune version sur Internet et ne devine rien. Si votre intégration a une entité de mise à jour désactivée, activez-la dans Home Assistant pour la voir ici.

Rien ne s’installe depuis Centre réseau, et il n’envoie aucune notification à ce sujet : Home Assistant annonce déjà les mises à jour dans ses propres paramètres.

<a id="dossier-du-reseau"></a>

### Le réseau sur papier

![Première page du dossier : l’ordre de redémarrage, ce qui est branché où, les réseaux Wi-Fi et les adresses](../screenshots/network-file-fr.png)

Le jour d’une panne, Home Assistant ne sera peut-être pas là pour vous aider. **Administration → Import et sauvegarde → Un dossier du réseau à imprimer** met l’essentiel sur papier :

- **dans quel ordre redémarrer** : ce qui donne l’accès à Internet, les routeurs, les switches de haut en bas, les bornes, puis l’équipement qui porte Home Assistant ;
- **ce qui est branché où**, avec les vitesses et les ports que vous avez déclarés ;
- **les réseaux Wi-Fi** déclarés, et les équipements qui les diffusent. Jamais un mot de passe : Centre réseau n’en connaît aucun ;
- **les adresses** : combien sont réservées, dynamiques ou libres, puis chaque équipement avec sa pièce et ses adresses, et le plan d’adressage.

Tout vient de ce que vous avez déclaré : une partie dont rien n’est connu n’apparaît pas. Renseignez le parent de chaque équipement, sa pièce et, dans **Configuration → Supervision**, l’équipement d’où le réseau est observé, et le dossier en dira plus.

**Imprimer…** ouvre la fenêtre d’impression de votre navigateur. **Télécharger le PDF** garde un fichier à la place. Sur iPhone, dans Safari ou dans l’application Home Assistant, le bouton s’appelle **Partager le PDF…** et ouvre la feuille de partage, où se trouve **Imprimer** ; l’application Home Assistant sur Android range le PDF dans vos téléchargements. Le dossier est fabriqué sur votre appareil : il n’est envoyé nulle part et Centre réseau n’en garde aucune copie. Il nomme vos appareils et leurs adresses : gardez-le chez vous.

### Onglet Configuration

**Configuration** contient les réglages communs à tous les utilisateurs en sept sections listées sur le côté avec leur résumé (une bande qui défile de côté sur téléphone), et une recherche qui ouvre la section d’un réglage : **Supervision** (si le réseau est surveillé et d’où, puis des durées avec leur unité, « Modifié · 2 min par défaut · rétablir » sous une valeur qui diffère de sa valeur par défaut, une barre qui enregistre les modifications ensemble), **Découverte** (la recherche de nouveaux appareils et son périmètre), **Sources réseau** (voir [Sources réseau](#sources-réseau)), **Agents** (ce qui voit le réseau depuis une autre machine : leurs fonctions, comment ils sont joints, et la radio que suit un écouteur Wi-Fi, voir [Agents](#agents)), **Notifications** (tout ce qui est envoyé : qui est prévenu, quand et de quoi, voir [Notifications](#notifications)), **Seuils** (ce qui compte comme bon, lent, ancien ou instable, voir [Seuils](#seuils)) et **Affichage**, dont les **Couleurs** choisissent entre la sarcelle de l’intégration et le thème Home Assistant ; une couleur fixée dans une carte l’emporte sur les deux. Un bloc dit ce qui appartient à cet appareil seul, et un lien ouvre les options de l’intégration. À côté de son titre, une section dit quand ses réglages s’appliquent tout de suite ; là où certains attendent **Enregistrer**, chaque bloc le dit.

## Interpréter les états

[English](../user-guide.md#interpret-states-and-entities)

- Chaque nœud a un appareil et des entités de connectivité, d’état et de maintenance. Un nœud qui a un enfant physique expose aussi un capteur de branche, dès que sa branche compte au moins un équipement supervisé : une branche où tout est seulement observé n’a rien à résumer, son capteur est donc retiré (le Journal le dit) et revient avec la supervision. Les relations de parenté sont visibles dans le registre des appareils. Les identifiants des entités sont conservés au renommage.
- La synthèse LAN distingue les équipements observés des équipements supervisés. Le dénominateur exclut les nœuds ignorés, en veille, coupés exprès ou en maintenance. Son attribut `counts` contient `total`, `supervised` (équipements du dénominateur de supervision) avec un compte par état, `known` (équipements supervisés dont l’état est décidé), `observe_only` (équipements dont le suivi est Observer), `sleeping`, `powered_off` et `maintenance`. Depuis la 2026.12.2.3, `known` et `observe_only` remplacent les anciens `observed` et `ignored`, dont les noms disaient autre chose que ce qu’ils comptaient : mettez à jour un modèle ou une automatisation qui les lit. Une panne locale ordinaire peut dégrader sa branche tout en laissant le LAN opérationnel.
- L’entité de connectivité d’un équipement n’est inconnue que lorsque rien n’est connu. Un équipement en veille, ou éteint exprès, se lit déconnecté ; en maintenance, l’entité continue d’afficher ce qui est réellement lu ; pendant qu’une nouvelle panne attend la fin de son délai, la dernière valeur reste. Le traceur de présence optionnel se lit absent dès que le routeur, ou la source de joignabilité propre de l’équipement, le dit absent. Les entités de bande et de borne d’un équipement qui ne peut pas être en Wi-Fi (un switch, ou un appareil derrière un câble déclaré, qu’aucune source n’a jamais vu en Wi-Fi) sont retirées d’elles-mêmes, avec une ligne dans le Journal.
- **Un réglage n’invente jamais un événement.** Renommer un équipement, le déplacer, changer son lien, son importance, son délai de grâce ou son délai d’absence laisse son état, son incident et son alerte d’absence tels quels. Changer la façon dont sa présence est lue (son entité de présence, ses âges maximaux, ses réglages de connexion intermittente, ses traceurs, son suivi) le relit aussitôt à partir de ce que Home Assistant détient, sans passer par un état inconnu. Si cela donne un autre état, le Journal le raconte une fois comme une intervention, « État suite à un réglage » ; l’incident que cela termine est clos « suite à un réglage », et aucune notification de retour n’est envoyée. La reprise d’une supervision en pause fonctionne de la même façon : chaque équipement garde son état et est relu aussitôt.
- **Une pause fige ce qui est lu, pas ce que vous décidez.** Tant que la supervision est en pause, les appareils gardent l’état qu’ils avaient à son début ; ils ne sont relus une fois que si vous changez ce qui est lu (l’arbre, une source, un seuil, les capteurs de l’accès Internet) ou quand Home Assistant redémarre ; une intégration lente à revenir après ce redémarrage est lue dès qu’elle répond. Une maintenance que vous commencez, prolongez, terminez ou annulez, un appareil que vous déclarez éteint et les réglages que vous changez s’affichent aussitôt, dans le panneau et sur les interrupteurs de Home Assistant, et une maintenance se termine à son heure. Aucun incident ne s’ouvre ni ne se ferme avant la reprise.
- **Le panneau le dit avant d’enregistrer.** Dans le formulaire d’un équipement et dans l’onglet **Suivi et signalements** d’une fiche, un bloc **À l’enregistrement**, juste au-dessus des boutons, annonce ce que fera le changement en attente : l’état que prendra l’équipement et pourquoi (« Caméra du garage passera de Hors ligne à En ligne : la nouvelle source répond en ce moment » ; pour un équipement qui resterait sans nouvelles, pourquoi : sa source est indisponible dans Home Assistant, ou n’a rien mesuré depuis un moment), et ce que devient son incident (clos « suite à un réglage », ou ouvert aussitôt ; pendant une pause de la supervision, l’état seul, puisqu’aucun incident ne s’ouvre ni ne se ferme avant la reprise). Dans **Administration → Appareils**, le suivi d’une sélection l’annonce de même avant **Appliquer** : combien d’incidents ouverts il va clore ou ouvrir, en nommant jusqu’à trois équipements. Il n’apparaît que si l’enregistrement change l’état, ouvre ou clôt un incident, et l’intégration le calcule exactement comme le fera l’enregistrement, à partir de ce que Home Assistant détient à cet instant. Un second bloc apparaît dès que vous choisissez une source de présence qui ne publie qu’à ses changements (ESPHome, par exemple) : sa dernière valeur reste valable tant que l’entité est disponible, donc l’âge maximal ne s’y applique pas ; pour une intégration cloud, l’entité devenue indisponible ne dit rien de l’appareil. Rien n’est bloqué et aucune confirmation n’est ajoutée. Les options natives de Home Assistant n’affichent pas d’annonce : le Journal raconte le changement après coup.

  ![Onglet Suivi et signalements annonçant l’effet de l’observation d’une imprimante synthétique](../screenshots/setting-effect-fr.png)

  ![Suivi d’une sélection annonçant l’incident qu’il va clore](../screenshots/tracking-selection-effect-fr.png)

- Le WAN a son propre capteur. Une panne Internet ne fait pas basculer l’état du LAN. Une mesure manquante n’est pas assimilée à zéro.
- Un incident repose sur un défaut qualifié. Si une panne en amont confirmée plus tard explique un incident en aval, les appareils sont regroupés dans l’incident amont. L’historique de l’incident en aval indique ce rattachement. Une maintenance suspend les notifications dans son périmètre. À la reprise, un défaut persistant repasse par le délai de grâce.

**Valeurs en direct.** Les cartes se mettent à jour dès que Home Assistant signale un changement sur une source configurée. Plusieurs cartes partagent le même abonnement. La fraîcheur des mesures, les délais de grâce et la fin de maintenance sont aussi vérifiés toutes les cinq secondes. La cadence de mesure de chaque équipement dépend de son intégration source.

### Les appareils dans Home Assistant

Chaque équipement configuré a sa page dans **Paramètres → Appareils et services → Appareils**, comme tout appareil.

- **Son fabricant et son modèle** sont ceux de sa fiche, et **Visiter** ouvre cette fiche dans Centre réseau.
- **Appareils connectés** liste les appareils que vos autres intégrations ont pour le même matériel (votre routeur, UPnP, Nmap…), et leurs pages listent celui-ci. Home Assistant les relie par les adresses MAC de la fiche : un équipement qui n’en a pas, comme un switch non manageable, ne peut pas être relié.
- **Son nom et sa pièce sont les mêmes des deux côtés.** Changez-les sur cette page ou dans Centre réseau : le dernier changement gagne. Un équipement sans pièce à lui est dans celle de l’appareil Home Assistant auquel il est lié, et la suit.
- **Supprimer l’appareil** retire l’équipement comme le fait **Supprimer…** dans Centre réseau. Home Assistant ne demande qu’une confirmation : quand d’autres équipements dépendent de celui-ci, il refuse avec une phrase qui vous envoie dans Centre réseau, dont la [fenêtre de suppression](#supprimer-un-équipement) demande ce que devient le reste.
- **Télécharger les diagnostics** donne ce que Centre réseau lit et décide de cet équipement, sans son nom, ses adresses ni le nom de vos réseaux : vous pouvez les joindre à un signalement.

Un appareil de plus, **Centre réseau**, porte ce qui concerne tout le réseau : l’état du réseau local, les incidents ouverts, l’accès Internet, les changements du réseau, la maintenance et les neuf interrupteurs de **Configuration** (la supervision, la découverte, le balayage des adresses et les questions posées aux appareils).

## Adresses : MAC, IP et balayage

[English](../user-guide.md#addresses-mac-ip-and-the-address-sweep)

L’**adresse MAC identifie un équipement** ; son **adresse IP suit** ce que les sources donnent pour cette MAC. Chaque fiche, et chaque fenêtre qui porte sur un équipement, commence par l’adresse MAC, puis l’adresse IP avec sa source. Vous n’avez jamais à tenir une adresse IP à jour : quand le routeur en attribue une autre, la fiche la prend et le Journal le dit une fois.

Centre réseau lit l’adresse, de la source la plus directe à la moins directe :

1. le réseau lui-même : un client que le routeur signale présent, un bail DHCP vu par Home Assistant, la table ARP de l’hôte Home Assistant ;
2. l’appareil, quand il indique sa propre adresse dans un capteur Home Assistant (beaucoup d’appareils MQTT et ESPHome publient un capteur **Adresse IP**) ;
3. la dernière adresse que le routeur a donnée pour un client qu’il ne signale plus ;
4. l’hôte que surveille une sonde ping **Uptime Kuma** liée à la fiche ;
5. l’adresse de la page de configuration de l’appareil.

Une adresse saisie dans **Modifier → Adresses** sert jusqu’à ce qu’une source en signale une, puis elle est remplacée. Un équipement qui ne répond pas garde sa **dernière adresse connue**, avec la date de sa dernière observation sur le réseau (un routeur qui s’en souvient n’est pas une observation). Quand le routeur donne cette adresse à un autre appareil, l’équipement la rend et reprend sa prochaine adresse à son retour ; une adresse saisie reste.

Un équipement qui **répond sans adresse MAC ou IP connue** le dit en orange sur sa ligne et dans sa fiche, et **Administration → À faire** le liste. Deux façons de le compléter : activer le balayage des adresses ci-dessous, ou saisir l’adresse dans la fiche. Un **switch non manageable** n’a pas d’adresse propre : cochez **Sans adresse réseau (switch non manageable)** dans son formulaire, et aucune adresse ne lui est demandée. Un appareil placé sur le réseau d’une box ou d’un routeur auquel Home Assistant n’est pas relié n’est pas non plus relancé pour son adresse IP : rien ici ne peut la lire, et sa fiche le dit avec le nom de ce réseau. Vous pouvez toujours la saisir, et elle se remplit d’elle-même dès qu’une intégration de cette box la donne.

**Le balayage des adresses** trouve l’adresse IP des équipements qu’aucune source ne signale. Il est **désactivé par défaut** : activez-le dans **Configuration → Sources réseau → Adresses → Balayage des adresses**. À chaque lecture, Home Assistant résout alors chaque adresse de ses propres réseaux privés et lit les réponses dans la même table ARP qu’avant :

- il reste dans les réseaux IPv4 privés auxquels Home Assistant est directement raccordé, et ne va jamais au-delà ; les réseaux des conteneurs sont laissés de côté ;
- il envoie un datagramme vide par adresse, ce qui fait demander à Home Assistant « qui a cette adresse ? » (ARP). Aucun port n’est ouvert et aucun appareil n’est interrogé au-delà ;
- les réseaux qui totalisent au plus 510 adresses sont interrogés en entier, quelles que soient les plages déclarées ;
- les réseaux plus grands ne sont pas balayés, et l’interrupteur le dit alors, sauf si vous avez déclaré leurs plages dans le [plan d’adressage](#plan-dadressage) : le balayage interroge alors ces plages et les adresses déjà connues en dehors, et la limite de 510 s’applique à ce qui est interrogé ;
- il a besoin de la source **ARP**, dans **Configuration → Sources réseau** ;
- quand Home Assistant tourne **dans un conteneur sans le réseau de sa machine** (Home Assistant affiche alors une réparation à propos de son réseau), il ne voit que le réseau entre les conteneurs, pas celui de la maison : rien n’est balayé et l’interrupteur le dit, les questions posées aux appareils sont indisponibles, et les autres conteneurs ne sont pas listés comme des appareils. Donnez au conteneur le réseau de sa machine (`network_mode: host`), ou installez un [agent](#agents) sur cette machine : lui voit le réseau de la maison.

La période des lectures, 5 minutes par défaut, se règle dans **Configuration → Sources réseau → Adresses → Relire les adresses toutes les**. Activer le balayage, ou changer cette période, lance une lecture tout de suite. À côté de son interrupteur, le balayage dit alors ce qu’il fait : les adresses interrogées à chaque lecture, combien ont répondu, et combien appartiennent à un appareil que l’inventaire ne connaît pas encore. Le même interrupteur existe comme entité Home Assistant, **Balayage des adresses**, pour vos automatisations.

**Administration → À faire** suit ce que les lectures vous laissent :

- **Adresses manquantes.** Quand plusieurs switches répondent sans aucune adresse, **Déclarer N switches sans adresse** les nomme et les déclare tous d’un coup ; **Annuler** retire la déclaration. Un équipement dont l’adresse IP est hors des réseaux auxquels Home Assistant est raccordé se trouve **derrière un routeur** : aucune lecture ne peut donner son adresse MAC, la carte et la fiche vous demandent donc de la saisir.
- **Adresses qu’une source ne donne plus.** Un routeur qui liste des équipements présents sans leur adresse IP depuis plus d’un jour est nommé, avec les équipements concernés et le nombre de ceux pour lesquels il donnait une adresse auparavant. Vérifiez cette intégration, ou rechargez-la.
- **Appareil Home Assistant introuvable.** Quand l’appareil Home Assistant auquel une fiche est liée n’existe plus, la fiche suit d’elle-même l’appareil qui prend sa place : le même appareil dès que son intégration le recrée, sinon le seul appareil qui porte une de ses adresses MAC. Le Journal le dit. Cela vaut aussi quand l’intégration est supprimée puis réinstallée plus tard : la fiche retient pendant 30 jours ce qu’elle a perdu et le reprend à son retour. Une fiche liée à un appareil que ce Home Assistant n’a jamais eu (après un import, par exemple) est listée ici quand aucun appareil unique ne peut prendre sa place ; l’ouvrir permet de choisir de nouveau son appareil.
- **Source introuvable dans Home Assistant.** Quand Home Assistant supprime une entité qu’une fiche lit (sa source de présence, un capteur de puissance ou de débit, un traceur, un capteur SSID ou BSSID, un service), la fiche suit d’elle-même l’entité qui la remplace avec certitude : la même entité recréée par son intégration, ou la seule de cette intégration créée sous le même nom. Le Journal raconte les deux cas. Quand rien ne la remplace avec certitude, la fiche est listée ici avec ce qu’elle a perdu : ouvrez-la pour choisir une autre source, ou sélectionnez **J’ai compris** pour y renoncer. Tant que vous ne l’avez pas fait, la fiche reprend l’entité d’elle-même pendant 30 jours si son intégration la recrée ; ensuite, c’est vous qui la choisissez de nouveau. Les équipements d’une sauvegarde restaurée dont l’entité n’est pas ici sont listés de la même façon.
- **Accès Internet (WAN).** Home Assistant n’a pas l’un des capteurs choisis pour l’accès Internet. **Modifier…** ouvre le formulaire qui les choisit.
- **Fiches ignorées qui ne sont plus vues.** Celles-ci sont signalées par la liste des appareils, sous **Ignorés** : une fiche ignorée qu’aucune source n’a vue depuis 30 jours est proposée à la suppression ; un traceur qui situe encore l’appareil (un GPS, ou un traceur Bluetooth qui le voit à la maison) compte comme une source qui la voit, même sans adresse. **Voir et supprimer…** nomme chacune et ne [supprime](#supprimer-un-équipement) que celles que vous laissez cochées. Rien n’est jamais supprimé automatiquement.
- **Ossature dont l’adresse a changé.** Une passerelle, un routeur, un switch ou une borne (ou tout équipement auquel d’autres sont rattachés) dont l’adresse IP a changé depuis 7 jours est listé avec ses deux adresses : des sondes, des redirections de port et des favoris visent peut-être encore l’ancienne. **J’ai compris** retire la carte ; le Journal garde sa ligne, marquée **ossature**.

Pour être prévenu quand cela arrive, activez **Configuration → Notifications → L’adresse IP d’un équipement de l’ossature change**. L’alerte est **désactivée par défaut** et va aux [destinataires](#notifications) communs ; si vous lui en aviez donné un à elle, la rubrique le nomme et propose **Utiliser les destinataires communs**. Une notification part par changement, avec les deux adresses et le nombre d’équipements qui dépendent de cet équipement ; un équipement en maintenance n’alerte pas, et une première adresse n’est jamais un changement. La ligne du Journal dit alors aussi **alerte envoyée**.

**Le fabricant et le modèle** sont remplis automatiquement depuis la source la plus précise : l’appareil Home Assistant lié à la fiche, puis ce qu’un routeur ou une autre intégration signale, puis ce que l’appareil déclare en SNMP quand cette sonde est activée, puis le fabricant du préfixe de l’adresse MAC. Un outil de surveillance comme Ping ou Glances donne son propre nom aux appareils qu’il surveille : il n’est pas pris pour un fabricant. Certains préfixes sont partagés entre plusieurs marques et n’en nomment aucune : la fiche reste alors sans fabricant, jusqu’à ce qu’une source le donne ou que vous le saisissiez. Quand une source plus précise apparaît, la fiche est mise à jour aussitôt et le Journal le dit une fois que la nouvelle identité a tenu le temps de stabilité des changements Wi-Fi (dix minutes par défaut), au plus douze fois par appareil et par jour : une source qui hésite entre deux modèles ne remplit pas le Journal ; quand une même lecture met à jour plusieurs équipements, le Journal donne une seule ligne qui les compte et les nomme. Dans l’inventaire, un fabricant lu en SNMP ou déduit du préfixe MAC indique cette origine à côté. Un fabricant ou un modèle saisi dans la fenêtre d’identification l’emporte toujours.

Un équipement ajouté avant qu’une source le nomme porte son **adresse MAC comme nom**. Quand une source donne ensuite son nom d’hôte, la fiche l’affiche et propose **Renommer en « … »** ; rien n’est renommé sans vous, et **Administration → À faire** liste ces équipements.

**Noms par DNS inverse** aide pour les équipements qui restent anonymes. La sonde est **désactivée par défaut** : activez-la dans **Configuration → Sources réseau → Noms et fabricants → Noms par DNS inverse**, ou depuis la carte **Noms à donner** d’**Administration → À faire**. Pour chaque équipement encore connu par sa seule adresse MAC, Home Assistant demande alors au serveur de noms de votre réseau (le plus souvent votre routeur) quel nom il a pour cette adresse :

- elle n’interroge que le **serveur de noms privé que votre réseau a donné à Home Assistant** (un serveur de noms de son bail DHCP, sinon sa passerelle), sur un réseau auquel Home Assistant est directement raccordé. Un serveur de noms public n’est jamais interrogé, et sans serveur privé connu rien n’est envoyé ;
- elle ne demande que pour une adresse privée déjà lue par une source ou par le balayage. Elle ne découvre aucune adresse et n’interroge aucun appareil ;
- une question par équipement anonyme et par cycle d’interrogation (un jour par défaut, voir plus bas), 50 par lecture au plus, avec 2 secondes d’attente. La question ne demande pas au serveur de chercher au-delà de ce qu’il sait lui-même (pas de récursion) ;
- le nom est **proposé**, comme tout nom d’hôte signalé, avec la mention **obtenu par DNS inverse**. Rien n’est renommé sans vous, un nom d’hôte donné par une source l’emporte toujours, et un nom qui ne fait que réécrire l’adresse est écarté. Un nom générique qui ne dit rien de l’appareil, comme `linux`, `android` ou `network device`, n’est jamais proposé, quelle que soit la source qui le donne.

À côté de son interrupteur, la sonde dit quand elle a interrogé pour la dernière fois, combien de noms elle a demandés et combien elle en a obtenus, ou que tous les équipements ont déjà un nom.

**Les sondes d’identification** interrogent les appareils eux-mêmes. Chacune est **désactivée par défaut** et a son interrupteur dans **Configuration → Sources réseau → Noms et fabricants**, sous **Ce que Centre réseau leur demande** :

- **Noms mDNS** demande à un appareil, à son adresse, le nom qu’il s’attribue sur le réseau local (`nas-salon.local`, par exemple). La question part d’un autre port que le port mDNS : l’appareil répond alors à Home Assistant seul, et non à tout le réseau ;
- **Noms NetBIOS** demande le nom qu’un ordinateur ou un NAS publie pour son partage de fichiers. Une machine qui ne partage rien n’en donne pas, et un nom de groupe de travail ou de domaine est écarté ;
- **Identification SNMP** lit, en une seule question en lecture seule (version 2c, communauté `public`), le nom, la description, le fabricant et le modèle qu’un appareil déclare. Rien n’est jamais écrit sur l’appareil.

Elles suivent les mêmes limites : seulement une adresse privée qu’une lecture du réseau donne à cet instant (la liste des clients d’un routeur, un bail, un voisin) sur un réseau auquel Home Assistant est directement raccordé, pour un équipement configuré ou un appareil de l’inventaire, jamais un appareil ignoré ; un équipement configuré est interrogé à l’adresse que la lecture retient pour lui, jamais à une adresse saisie à la main ; une question par appareil, par sonde et par cycle d’interrogation, quelle que soit son adresse, 50 appareils par relevé au plus, quatre à la fois, avec 2 secondes d’attente. Tous les appareils connus sont interrogés, nommés ou non : la fiche liste sous **Noms annoncés** chaque nom que l’appareil donne, avec sa sonde et l’heure de l’interrogation. Un appareil qui ne répond pas garde ce qu’il avait annoncé. Un nom qui change garde l’ancien à côté, en orange, jusqu’à ce que l’appareil annonce de nouveau le même nom : un autre appareil occupe peut-être l’adresse. Le Journal le raconte (**Nom annoncé changé**, sous Wi-Fi et adresses). Les noms sont **proposés**, seulement tant que l’équipement porte encore son adresse MAC comme nom, avec la sonde qui les a obtenus (**obtenu par mDNS**, **obtenu par NetBIOS**, **obtenu par SNMP**), dans cet ordre, avant le nom du DNS inverse ; un nom d’hôte donné par une source l’emporte toujours, et rien n’est renommé sans vous. Le fabricant et le modèle lus en SNMP remplissent la fiche avec **rempli automatiquement · SNMP**, au-dessus du seul préfixe de l’adresse MAC : toute autre source l’emporte. La fiche montre aussi la **Description SNMP** telle qu’elle est lue ; elle ne sert jamais à deviner un modèle. Dans l’inventaire, un appareil connu par sa seule adresse MAC affiche **Nom proposé : … (mDNS)**. La carte **Noms à donner** d’**Administration → À faire** propose **Activer mDNS et NetBIOS** tant qu’elles sont désactivées. À côté de son interrupteur, chaque sonde dit quand elle a interrogé pour la dernière fois, combien d’appareils et combien ont répondu ; ces chiffres survivent à un redémarrage. Désactivée, une sonde oublie ce qu’elle a obtenu.

**Quand les appareils sont interrogés.** Dans **Configuration → Sources réseau → Noms et fabricants**, sous les questions, **Interroger les appareils tous les** règle l’intervalle, de 1 heure à 30 jours (1 jour par défaut), et **À partir de** l’heure à laquelle un cycle s’ouvre. Sans heure fixe, chaque appareil est interrogé de nouveau une fois son intervalle écoulé, au fil des lectures. Avec une heure, par exemple 03:00 chaque jour, tous les appareils sont interrogés à partir de 03:00 ; un appareil absent à ce moment, un téléphone hors de la maison, l’est dès son retour. Un intervalle en jours entiers garde son heure aux changements d’heure ; un intervalle de plus d’un jour qui n’est pas un nombre entier de jours (36 heures par exemple) compte ses heures depuis un jour fixe, si bien que son ouverture se décale d’une heure au changement d’heure. Les deux réglages s’appliquent tout de suite ; un intervalle absent de la liste se saisit dans les options de l’intégration. **Interroger maintenant** interroge une fois de plus tous les appareils connus, même ceux déjà interrogés dans le cycle, et dit quand s’ouvre le prochain cycle ; le Journal note la demande sous Système, marquée **Action**.

## Plan d’adressage

[English](../user-guide.md#address-plan)

![Plan d’adressage dans l’onglet Infrastructure](../screenshots/address-plan-fr.png)

L’onglet **Infrastructure** du panneau a trois vues : **Ossature**, son tableau, **Plan d’adressage** et [**Points faibles**](#ce-qui-sarrête-avec-un-équipement). Le plan montre, pour le réseau de chaque routeur, quelles adresses sont occupées, par quoi, et ce qui ne correspond pas à ce que vous avez déclaré. Il est **en lecture seule pour votre réseau** : Centre réseau ne configure rien sur un routeur. Vous déclarez les plages ; l’occupation vient des lectures d’adresses. Les **réservations** sont lues sur le routeur quand son intégration les donne, comme [TP-Link Router](https://github.com/AlexandrErohin/home-assistant-tplink-router) ; pour tout autre routeur, vous les déclarez.

Chaque réseau donne ses chiffres (adresses occupées et libres, réservées, fixées sur l’appareil, dynamiques, supervisés sans réservation, appareils inconnus), puis **une case par adresse** jusqu’à 1 024 adresses, colorée selon sa nature. Une case nomme son adresse et son occupant ; la case d’un équipement configuré ouvre sa fiche à côté du plan. Un réseau plus grand liste ses adresses occupées à la place, de même qu’un écran étroit, où les cases seraient trop petites pour être touchées.

Une adresse reste comptée pour l’équipement qui la portait en dernier. Quand cet équipement **ne répond pas**, sa case est hachurée, et le chiffre des adresses occupées dit combien sont dans ce cas : c’est sa dernière adresse connue, pas la preuve qu’il est sur le réseau en ce moment. Dès qu’un autre appareil tient cette adresse sur le réseau, elle est à lui, et l’équipement absent n’y est plus compté.

**Déclarez les plages** avec **Modifier les plages…** :

![Plages d’adresses du réseau](../screenshots/address-ranges-window-fr.png)

- **Plage DHCP** : celle que distribue votre routeur, recopiée depuis ses réglages. Elle peut couvrir tout le réseau : un réseau où tout est en DHCP est un cas normal, et le plan indique alors « tout en DHCP ».
- **Plages statiques**, facultatives : les adresses que vous gardez pour les équipements dont l’adresse est fixée sur l’appareil lui-même.

Les plages ne réduisent pas le [balayage des adresses](#adresses--mac-ip-et-balayage) sur un réseau qui tient dans un balayage (510 adresses) : toutes les adresses restent interrogées, et un appareil inconnu est trouvé où qu’il soit. Sur un réseau plus grand, qui ne pourrait pas être balayé du tout, le balayage interroge les plages déclarées et les adresses déjà connues en dehors. La fenêtre dit quel cas s’applique, et combien d’adresses font les plages que vous saisissez.

**Quand les réservations sont lues sur le routeur**, il n’y a rien à déclarer. Une ligne sous les plages dit combien le routeur en garde, quelle intégration les a lues et combien correspondent à un équipement. Une adresse que le routeur garde sans que personne l’utilise a une case plus claire, **réservée, non utilisée**, et ne compte plus parmi les libres. La liste est lue avec les adresses, toutes les cinq minutes par défaut. Tant que l’intégration ne répond pas, la dernière liste reste, et la ligne dit quand elle a été lue. Une réservation ajoutée ou libérée sur le routeur est donc suivie toute seule. Il ne reste qu’une chose à dire ici : qu’une adresse est **fixée sur l’appareil**, ce qu’aucun routeur ne sait. La fiche indique **réservée sur le routeur (lue par TP-Link Router)** sous son adresse IP.

**Sinon, dites comment un équipement obtient son adresse** : **Dynamique** (par défaut), **Réservée** (une réservation sur le serveur DHCP du routeur, donc une adresse fixe distribuée par DHCP) ou **Fixée sur l’appareil**. Trois endroits ouvrent la même fenêtre **Attribution de l’adresse** : **Plus → Attribution de l’adresse…** dans une fiche, **Adresse…** pour les équipements sélectionnés dans **Administration → Appareils**, et le constat du plan lui-même. Le formulaire natif a le même champ (**Modifier → Adresses → Attribution de l’adresse IP**). La fiche le dit ensuite sous son adresse IP.

![Fenêtre Attribution de l’adresse](../screenshots/address-assignment-window-fr.png)

Le plan liste ce qu’il faut regarder :

- **Réservée à une autre adresse.** L’équipement n’utilise pas l’adresse que le routeur lui garde. Il la prendra à sa prochaine connexion, ou son adresse est réglée sur l’appareil lui-même.
- **Réservation absente du routeur.** Vous aviez déclaré l’adresse réservée, mais le routeur n’en garde aucune pour cet équipement. Réservez-la sur le routeur, ou corrigez l’attribution dans sa fiche.
- **Supervisés sans adresse réservée.** Leur adresse peut changer à chaque bail. Réservez-la sur le routeur : c’est tout quand ses réservations sont lues. Sinon, **Déclarer N adresses réservées…** ici : la fenêtre nomme chaque équipement et déclare d’un coup ceux qui restent cochés.
- **Adresse fixe qui a changé.** Une adresse déclarée réservée, sur un routeur dont les réservations ne sont pas lues, ou fixée sur l’appareil ne devrait pas bouger : la réservation manque sur le routeur, ou vise une autre adresse MAC. **J’ai compris** retire la ligne, ici et dans **Administration → À faire** quand l’équipement fait partie de l’ossature.
- **Adresse portée par plusieurs fiches.** L’une des fiches n’est plus à jour, ou deux appareils utilisent la même adresse.
- **Adresse fixée sur l’appareil dans la plage DHCP.** Le routeur peut donner cette adresse à un autre appareil.
- **Adresse hors des plages déclarées**, une fois une plage déclarée.
- **Réservation sans équipement** : le routeur garde une adresse pour un appareil que Centre réseau ne connaît pas, souvent un appareil que vous n’avez plus. C’est une information : libérez l’adresse sur le routeur si vous voulez la récupérer.
- **Appareils inconnus de l’inventaire** : ils répondent sur le réseau et aucune fiche ne les porte, avec leur adresse et le nom qu’ils rapportent.

**Administration → À faire** compte ces points sur une carte, **Plan d’adressage : N points à revoir**, qui les ouvre dans une fenêtre sans quitter Administration.

Quand l’[alerte d’adresse de l’ossature](#adresses--mac-ip-et-balayage) se déclenche pour un équipement dont la nouvelle adresse est dans la plage DHCP, son texte ajoute qu’une réservation sur le routeur empêcherait l’adresse de changer.

Dans un arbre YAML, un routeur écrit `network.dhcp_range` et `network.static_ranges`, et tout équipement `network.assignment` : voir la [référence de l’arbre](arbre-yaml.md#référence-des-champs).

## Ce qui s’arrête avec un équipement

[English](../user-guide.md#what-stops-with-an-equipment)

![Points faibles du réseau dans l’onglet Infrastructure](../screenshots/weak-points-fr.png)

**Infrastructure → Points faibles** répond à deux questions avant qu’une panne ne le fasse : ce qui peut empêcher Home Assistant de vous prévenir, et quel équipement porte le plus d’appareils.

**Ce qui peut rendre Home Assistant muet.** Une alerte sort de chez vous en passant par chaque équipement situé entre Home Assistant et l’accès Internet. Le bloc les nomme dans l’ordre : qu’un seul s’arrête, et plus aucune alerte ne part. Quand Home Assistant est derrière des switchs ou des bornes, il dit aussi combien un câble direct vers le routeur en retirerait. Centre réseau doit savoir sur quel équipement tourne Home Assistant : indiquez-le dans **Configuration → Supervision → Réseau surveillé depuis**.

**Ce que porte chaque équipement.** Le tableau donne, pour chacun, combien d’appareils sont sous lui, puis ce qu’ils deviennent s’il s’arrête :

- **Coupés** : ils perdent le réseau ;
- **Pourraient basculer** : des clients Wi-Fi dont le réseau est aussi diffusé par une autre borne du même routeur, sur une bande qu’ils utilisent. Rien ne dit que son signal porte jusqu’à eux ;
- **Gardent le réseau local, sans Internet** : ils sont derrière un routeur à eux, qui continue.

Un disque rouge marque un équipement dont dépend Home Assistant, un losange orange un équipement qui coupe des appareils, un anneau vert un équipement dont tous les appareils pourraient basculer.

![Ce qui s’arrête avec un switch, dans sa fiche](../screenshots/impact-fr.png)

Sélectionnez un équipement pour lire les noms dans l’onglet **Impact** de sa fiche. Toute fiche a cet onglet dès que quelque chose lui est rattaché, dans le panneau comme dans les cartes.

Tout vient des rattachements que vous avez déclarés ou que les sources voient : rien n’est demandé au réseau. Un client dont la borne est inconnue ne compte que pour son routeur, et un appareil sans rattachement n’est pas compté ; la vue dit combien il y en a.

## Observations du routeur et des bornes Wi-Fi

Dans les options du Centre réseau, modifiez un client sans parent déclaré. Sélectionnez son **entité de suivi** et le **routeur fournissant ce suivi**. Un client qui n’en a pas prend de lui-même le traceur du routeur qui le liste, quand il n’y en a qu’un. Pour la Livebox, activez les traceurs de vos appareils dans l’intégration Orange Livebox, et le suivi des clients filaires si nécessaire : l’intégration dit aussi quel répéteur sert chaque client Wi-Fi, et Centre réseau place le client sous ce répéteur. Pour TP-Link Router, activez le suivi des appareils. Dans les options WAN, le capteur binaire de connectivité de la Livebox permet de suivre la liaison opérateur. Les intégrations existantes gèrent la connexion aux routeurs.

À chaque niveau de l’arbre, les branches et les groupes dépliables précèdent les équipements. Chaque ensemble est trié par nom dans la langue du profil Home Assistant. Un SSID ou BSSID manquant ou périmé est signalé dans la fiche, sous **Diagnostic → Détails techniques**. Si un BSSID périmé correspond à une borne connue, la fiche affiche cette borne avec l’heure du relevé.

Dans le panneau latéral, ouvrez **Administration → À faire → Cohérence → Voir les incohérences…** pour examiner les écarts : la carte est là tant qu’il reste quelque chose à revoir, et dit combien. Chaque ligne nomme un équipement, ce que sa déclaration contredit et, s’il existe, le remède habituel ; sélectionnez-la pour ouvrir la fiche de cet équipement par-dessus la fenêtre. Un appareil déclaré en Wi-Fi que le routeur voit en filaire y figure même si sa liaison est confirmée : soit il est câblé, soit il passe par une borne hors maillage, dont le routeur voit toujours les clients en filaire. Un appareil que le routeur a vu en Wi-Fi dans les 30 derniers jours n’y figure pas pour un passage en filaire : une interface Wi-Fi n’arrive jamais par un câble, le routeur le voit donc à travers une borne câblée, en général juste après son passage sur une borne du maillage. Rattachez-le à cette borne, ou passez sa liaison en Ethernet. La fenêtre suit le réseau tant qu’elle est ouverte. La carte Lovelace indépendante reste disponible pour les tableaux de bord.

Dans **Configuration → Sources réseau → Qui est connecté → Entités Wi-Fi de Home Assistant**, filtrez par SSID, BSSID ou sources à activer. Cliquez sur un en-tête de colonne pour trier par équipement, identifiant ou état. Un second clic inverse l’ordre. Un BSSID mesuré doit être une adresse radio individuelle. Un SSID accepte jusqu’à 32 octets UTF-8 et peut être entièrement numérique. Dépliez le nom pour consulter l’entité, l’intégration et la date du dernier relevé. Les suggestions excluent les mesures de débit et de signal. Dans la configuration de l’équipement, cochez **Liaison physique vérifiée** après avoir vérifié la connexion du client. Le type de liaison déclaré est conservé si le routeur signale une liaison en amont. Une contradiction avec le BSSID mesuré sur le client reste visible.

![Inventaire des sources Wi-Fi](../screenshots/wifi-sources-fr.jpg)

Pour un client Wi-Fi, vous pouvez sélectionner un capteur dont l’état est le BSSID actuel. Sur chaque routeur ou borne, déclarez ses radios et leurs BSSID dans [Radios et réseaux Wi-Fi](#radios-et-réseaux-wi-fi-dune-borne). Les traceurs de certaines intégrations désignent aussi la borne d’un client Wi-Fi, cherchée dans la branche déclarée du routeur : TP-Link Router et FRITZ!Box Tools par son nom (celui de la fiche, ou son **Nom de la borne indiqué par le routeur**, un nom par ligne), UniFi Network par son adresse MAC. Quand aucune fiche ne correspond, la [question vous est posée](#une-borne-nommée-par-le-routeur). Quand les deux sources sont disponibles, elles doivent désigner la même borne. Adaptez la durée de validité à la fréquence des relevés.

Le schéma et la vue Wi-Fi affichent les associations observées. La présence sur un routeur indique le réseau du client. Un relevé manquant expire et un parent configuré reste prioritaire. Ces observations ne modifient ni la disponibilité des appareils ni les incidents.

Une fois un routeur ou une passerelle déclaré, ouvrez **Configurer → Équipements → Détecter les traceurs des routeurs**. Sélectionnez un traceur disponible. L’assistant recherche un équipement correspondant dans le registre Home Assistant et compare les adresses MAC. Il propose le routeur qui fournit le suivi quand il peut l’identifier. Vous pouvez choisir un nœud existant ou en créer un, puis vérifier le nom et la pièce avant d’enregistrer. Un changement de borne reste ainsi indépendant du parent physique configuré.

La vue Wi-Fi, le schéma et la fiche indiquent la bande du client (2,4, 5 ou 6 GHz) lorsque son traceur la fournit. La bande d’une radio vient de sa déclaration ; un arbre encore écrit sous l’ancienne forme peut la donner en suffixe du BSSID, par exemple `02:00:00:00:00:02@2.4`. Un relevé du BSSID du client permet alors de retrouver sa bande même sans indication du traceur ; un capteur ESPHome ou MQTT ne le publie qu’à son changement, sa valeur reste donc valable tant que son entité est disponible. La fiche indique « BSSID » dans ce cas. Un BSSID sans suffixe reste valable. Une indication MLO sans fréquence ou un relevé expiré ne fournit pas de bande mesurée.

Si le routeur utilise un autre nom pour une borne, modifiez le routeur ou la borne concernée et recopiez l’attribut `ap_name` du traceur dans **Nom de la borne indiqué par le routeur**, astérisque initial compris. Le nom affiché dans l’arbre est conservé. La borne doit appartenir à la branche déclarée du routeur. Si deux nœuds de la branche correspondent, le traceur indique uniquement le réseau.

## Radios et réseaux Wi-Fi d’une borne

[English](../user-guide.md#radios-and-wi-fi-networks-of-an-access-point)

La fiche d’une borne, d’un routeur ou d’une passerelle montre **ce qu’il diffuse** : une colonne par radio, une ligne par nom de réseau. **Modifier les radios et réseaux…** ouvre la fenêtre qui le déclare. Une radio porte le nom de sa bande ; quand un équipement a deux radios d’une même bande, comme les routeurs tri-bande, elles portent leur rang dans la déclaration (**5 GHz – 1**, **5 GHz – 2**), de la même façon dans la fenêtre, dans la fiche, dans la fiche d’un client et dans la liste de la radio qu’un écouteur suit.

![Radios et réseaux Wi-Fi d’une borne de démonstration](../screenshots/wifi-radios-fr.png)

- **Radios.** Chaque radio a une bande (2,4, 5 ou 6 GHz). La norme (Wi-Fi 4 à Wi-Fi 7), le débit maximal et la largeur de canal sont facultatifs : ce que vous laissez vide se lit **non précisé**, et rien n’est rempli avec une valeur type. Le débit est une capacité déclarée, jamais une mesure.
- **Réseaux diffusés.** Une ligne par nom de réseau, conservé tel que vous le saisissez, espaces comprises ; cochez les radios qui le portent. Le BSSID d’une case cochée est facultatif. L’usage d’un réseau y est rappelé, et [se dit une seule fois pour toutes vos bornes](#à-quoi-servent-vos-réseaux-wi-fi) : **Dire à quoi ils servent…** ouvre cette fenêtre par-dessus celle-ci. Un réseau nommé doit avoir au moins une radio cochée : sinon **Enregistrer** vous le dit et vous y amène. Pour retirer un réseau, utilisez la croix de sa ligne.
- **Place dans le réseau Wi-Fi.** Si l’équipement est le contrôleur d’un maillage, l’un de ses agents ou une borne autonome, et si sa liaison vers le réseau est filaire ou sans fil.

Rien n’est écrit avant **Enregistrer**. Un nom de plus de 32 octets, un BSSID qui n’est pas une adresse valide ou qui figure deux fois, et une norme qui n’existe pas sur une bande sont refusés, avec la raison.

**Ce que les clients y gagnent.** Rien n’est écrit sur eux ; chaque fait est relu à chaque rafraîchissement et dit d’où il vient, et une valeur mesurée ou déclarée sur le client l’emporte toujours :

- un client vu sur un nom de réseau qu’**une seule borne** déclare est placé sous cette borne, avec la mention *déduite du nom du réseau*. Il faut pour cela que toutes les bornes du réseau de ce routeur déclarent leurs noms : une borne qui ne déclare rien pourrait diffuser n’importe lequel ;
- un nom déclaré sur **une seule bande** donne la bande du client ;
- le BSSID qu’un client rapporte donne sa radio, donc la **norme et le débit déclaré** de son lien. Sans BSSID, c’est la radio de la borne sur la bande du client qui les donne ; quand la borne a deux radios de cette bande (un routeur avec un 5 GHz bas et un 5 GHz haut), le client prend ce que les deux déclarent à l’identique, et ce qu’elles déclarent différemment reste inconnu.

**Ce que les bornes y gagnent.** Quand un client rapporte le BSSID d’un réseau que sa borne déclare déjà, et qu’aucun autre équipement ne peut porter ce BSSID, la case se remplit seule et le Journal le dit. Un nom de réseau que la borne ne déclare pas, ou un BSSID que deux bornes pourraient porter, est seulement **proposé** : **Administration → À faire → Bornes à compléter** ouvre la fenêtre, qui montre la proposition en pointillés jusqu’à l’enregistrement. Une proposition qui n’est pas un réseau de cette borne (celui d’un voisin, par exemple) peut être **refusée** : elle n’est plus faite pour cet équipement, et la fenêtre liste les propositions refusées avec **Proposer de nouveau**. Une norme et un débit ne sont jamais devinés.

Un client vu sur un réseau, ou sur une bande, que sa borne ne déclare pas est listé parmi les incohérences (**Administration → À faire → Cohérence → Voir les incohérences…**) : soit la déclaration est incomplète, soit le client n’est pas là où l’arbre le dit.

## À quoi servent vos réseaux Wi-Fi

[English](../user-guide.md#what-your-wi-fi-networks-are-for)

![Les réseaux Wi-Fi d’une maison de démonstration, et la fenêtre qui dit à quoi sert l’un d’eux](../screenshots/wifi-networks-fr.png)

Dans le panneau, l’onglet **Wi-Fi** a une vue **Réseaux** : une ligne par nom de réseau, avec les bornes qui le diffusent, leurs bandes, et ce à quoi il sert. Vous le dites **une seule fois**, quel que soit le nombre de bornes : un même nom sous un même routeur est un seul réseau. **Modifier…** ouvre sa fenêtre :

- **Usage** : **Principal**, **Secondaire**, **Objets connectés**, **Invités**, ou **Autre usage** avec vos mots. Dites lequel est votre réseau **principal** : les conseils s’occupent de lui en premier.
- **Objectif**, facultatif : **stabilité** (jamais un canal plus large, ni un canal qu’un radar peut couper), **déplacement dans la maison** (ses appareils ne sont jamais envoyés vers un autre nom de réseau), **débit** (un canal plus large dès qu’il y a de la place) ou **compatibilité** (jamais un canal ou une largeur que certains appareils ne connaissent pas).
- **Un autre réseau sous le même nom ?** Cochez la borne où ce nom est un réseau différent, par exemple un second routeur monté en borne : elle a alors sa propre ligne.

Cela guide seulement les [conseils](#conseils-wi-fi) : rien n’est envoyé à vos bornes. Les bandes, BSSID et largeurs restent avec les [radios de chaque borne](#radios-et-réseaux-wi-fi-dune-borne).

**Si vous aviez déjà dit des usages borne par borne**, ils comptent toujours. La vue propose **Dire une fois pour toutes…**, qui les ouvre tous dans une fenêtre : chaque usage est rempli quand vos bornes sont d’accord, et attend votre choix quand elles ne le sont pas. Ce que vous laissez sans choix reste tel quel. **Exporter d’abord** garde une copie de votre arbre, et **Annuler** reprend toute la réponse.

## Agents

[English](../user-guide.md#agents)

Home Assistant voit le réseau auquel il est branché, et ce que votre routeur dit de ses clients. Un **agent** voit plus, ou voit ailleurs : c’est un petit service Docker sur une autre machine (un PC, un NAS, un Raspberry Pi), sur votre réseau ou sur un second, quel que soit le routeur. Il est optionnel, et vous pouvez en avoir plusieurs. [Sa page d’installation](../../agent/README.fr.md) prend quelques minutes.

![Deux agents synthétiques et leurs fonctions](../screenshots/agents-fr.png)

Un agent sait faire sept choses. Toutes sont éteintes à l’installation : allumez celles que vous voulez dans **Configuration → Agents**. Chaque interrupteur s’applique tout de suite.

| Fonction | Ce que vous obtenez |
| --- | --- |
| **Balayage des adresses** | Qui est sur le réseau de l’agent, toutes les cinq minutes sauf réglage, avec adresses IP et MAC |
| **Arrivées sur le réseau (DHCP)** | Un appareil qui se connecte est vu tout de suite, avec le nom qu’il donne |
| **Bonjour (mDNS)** | Les noms, les services et les modèles que les appareils annoncent |
| **UPnP** | Box, téléviseurs et enceintes, avec leur fabricant et leur modèle |
| **Noms des appareils** | Ce que répond un appareil quand on lui demande qui il est : NetBIOS, SNMP et DNS inverse |
| **Ping** | Si les équipements que vous choisissez répondent, toutes les minutes sauf réglage |
| **Écoute Wi-Fi** | Quelle borne sert chaque client Wi-Fi, avec une carte Wi-Fi réservée à cela : voir [Écouteurs Wi-Fi](#écouteurs-wi-fi) |

- **Ce qu’il trouve** rejoint l’inventaire, comme ce que signale toute autre source : un appareil que personne ne connaissait arrive dans **À trier**, et l’agent est nommé parmi ses sources. Aucune entité n’est créée par appareil. Un appareil de votre réseau que voit un agent est présent ; un appareil que deux balayages ne trouvent plus est absent.
- **Ses réglages.** **Réglages de l’agent…**, sur sa carte, contient son nom, le niveau de son journal, et le rythme du balayage et du ping. Bonjour, UPnP et les noms suivent le rythme de **Noms et fabricants**, dans **Sources réseau**. Chaque choix s’applique tout de suite et reste après un redémarrage ; celui marqué par défaut est la valeur propre de l’agent, tirée de son fichier compose. Le journal détaillé écrit beaucoup : la carte dit **journal détaillé** tant qu’il est actif.

  ![Les réglages d’un agent synthétique : son nom, son journal, ses rythmes](../screenshots/agent-settings-fr.png)

- **Ping.** **Choisir…** liste les équipements que l’agent peut joindre. Quand deux réseaux utilisent les mêmes adresses, chaque agent se voit proposer les équipements du sien ; un équipement choisi avant et qui n’y est plus reste dans la liste, sans ping, jusqu’à ce que vous le décochiez. Le ping compte comme la présence d’un équipement qui n’a pas de capteur de présence à lui. Un appareil qui n’a jamais répondu à un ping n’est pas jugé là-dessus : beaucoup sont réglés pour ne pas répondre.
- **Une fonction qui ne peut pas marcher** dit pourquoi sous son nom, et le reste de l’agent fonctionne. **Contrôler à nouveau** regarde tout de suite. Déjà demandée, elle reste allumée et démarre dès que la machine le permet ; coupez-la pour y renoncer. **Rien entendu pour le moment**, pour Bonjour ou UPnP, vient souvent d’un pare-feu sur la machine de l’agent : [ce qu’il faut ouvrir](../../agent/README.fr.md#le-pare-feu-de-la-machine).
- **Un agent qui ne répond plus** s’affiche hors ligne, avec depuis quand. Ce qu’il était seul à surveiller se lit **sans nouvelles**, jamais en panne : un agent muet ne dit rien des appareils autour de lui. Ses réglages l’attendent.
- **Versions.** Un agent porte la même version que Centre réseau. Quand les deux diffèrent, **Administration → À faire** nomme l’image à installer, avec **Copier l’image**. Si l’écart dure une heure, une notification le dit une fois aux destinataires de vos [alertes](#notifications), hors des heures de silence. **Ne plus signaler** tient jusqu’à ce que cette version change.
- **En retirer un.** Arrêtez d’abord son conteneur, puis **Retirer cet agent…** : ses réglages, sa clé et tout ce qu’il a laissé sur le serveur MQTT sont effacés. Un agent qui tourne encore revient tout seul.

### Comment un agent et Centre réseau se parlent

**Ajouter un agent…** donne le choix, en commençant par ce qui marche chez vous : la connexion directe quand Home Assistant n’a pas de serveur MQTT. Puis il donne de quoi l’installer, en trois étapes : le fichier compose à copier, le fichier secret à créer à côté, et le démarrage.

![Ajouter un agent : les réponses d’un côté, le fichier compose et les étapes de l’autre](../screenshots/agent-install-fr.png)

Le fichier compose suit vos réponses à mesure que vous les tapez : le nom de l’agent, l’adresse et le compte du serveur MQTT, ou l’adresse de la machine. L’adresse du serveur MQTT de Home Assistant est proposée, telle qu’une autre machine la joint ; saisissez-la quand le champ reste vide, ou quand l’agent en veut une autre. Cochez **Écouter aussi le Wi-Fi** pour une machine qui a une carte Wi-Fi réservée à cela. Le fichier donne aussi à l’agent une identité qui lui est propre (`AGENT_ID`), pour qu’il reste le même agent quand la carte réseau de sa machine change : gardez cette ligne quand vous le réinstallez, et il retrouve ses réglages. **Aucun mot de passe ni aucune clé n’est jamais dans le fichier compose** : ils ont leur propre fichier, et vous pouvez garder ou partager le premier. Ce que la fenêtre ne demande pas est dans le [guide de l’agent](../../agent/README.fr.md#réglages).

- **L’agent appelle, par MQTT.** Conseillé sur votre propre réseau, quand Home Assistant utilise déjà un serveur MQTT. L’agent apparaît tout seul.
- **Centre réseau appelle, connexion directe.** Conseillé pour un autre réseau, et partout où vous n’avez pas de serveur MQTT. Donnez l’adresse de la machine, copiez la clé dans le fichier secret, démarrez l’agent, puis **Vérifier et ajouter** : Centre réseau essaie la connexion avant de garder quoi que ce soit. La connexion est toujours chiffrée et ne répond qu’à cette clé.

Un agent dit sous son nom comment il est joint. Par MQTT sans chiffrement entre deux réseaux, la carte prévient que son mot de passe circule en clair. **Passer en connexion directe…** et **Changer la clé…** sont sur la même carte.

**Depuis un autre lieu** (une résidence secondaire, un atelier), joignez l’agent par un VPN comme WireGuard ou Tailscale, et donnez à Centre réseau l’adresse qu’il y porte. **N’ouvrez pas le port de l’agent sur votre box.** L’agent ne répond de toute façon à aucune adresse d’Internet.

La clé est montrée une seule fois. Centre réseau la garde dans un fichier privé de Home Assistant : les sauvegardes de Home Assistant la contiennent, pas celle d’**Import et sauvegarde**. Restauré sur un autre Home Assistant à partir de celle-ci, un agent joint ainsi est à ajouter de nouveau.

### Un second réseau

Quand un agent se trouve sur un réseau que Centre réseau ne connaît pas, **Administration → À faire** demande **Quel est ce nouveau réseau ?**, avec l’adresse de son routeur et le nombre d’appareils que l’agent y voit.

![La question sur un nouveau réseau](../screenshots/agent-network-fr.png)

- **Un nouveau routeur** : sa fiche est créée, observée, avec ce que l’agent sait de lui.
- **Un routeur que j’ai déjà…** : sa fiche prend l’adresse de ce réseau.
- **Un autre lieu, relié par Internet** : il a son propre accès Internet dans l’arbre.
- **Je ne sais pas, ne plus demander** : l’agent travaille quand même, et ses appareils restent dans l’inventaire.

Rien d’autre n’est ajouté sans vous : les appareils attendent dans l’inventaire.

Deux maisons utilisent souvent les mêmes adresses (`192.168.1.x`). Centre réseau distingue les réseaux par l’adresse MAC de leur routeur : `192.168.1.20` ici et `192.168.1.20` là-bas sont deux appareils, sans conflit. Le [plan d’adressage](#plan-dadressage) donne le sien à chaque réseau. Le balayage, les sondes et les pings de Home Assistant lui-même n’interrogent jamais une adresse d’un autre réseau.

## Écouteurs Wi-Fi

[English](../user-guide.md#wi-fi-listeners)

Un routeur voit les clients d’une borne hors de son maillage comme filaires, et ne dit pas quelle borne les sert. Un **écouteur Wi-Fi** comble ce manque : un [agent](#agents) doté d’une carte Wi-Fi qui lui est réservée, une fois son **Écoute Wi-Fi** allumée ([ce que la carte doit savoir faire](../../agent/README.fr.md#écoute-wi-fi)), entend, sans rien émettre, les trames échangées avec les BSSID que vous déclarez dans **Radios et réseaux Wi-Fi**. Il les publie dans Home Assistant par MQTT ([le contrat de l’écouteur](../listener-contract.md)), ou ne les dit qu’à Centre réseau en connexion directe : Home Assistant n’a alors ni appareil ni capteur de lui, et tout ce qui suit se lit de la même façon dans le panneau. Un autre appareil qui suit le contrat, un appareil ESPHome par exemple, est lu aussi. Centre réseau n’a besoin d’aucun réglage : il reconnaît un écouteur à son appareil, et rapproche chaque client entendu par son adresse MAC. Un écouteur est optionnel, et vous pouvez en installer plusieurs : chacun couvre ce qu’il entend, et Centre réseau n’en attend aucun.

- **Placement.** Un client qu’un écouteur entend avec un BSSID déclaré est placé sous cette borne, avec la mention *borne entendue par l’écouteur Wi-Fi*, et la bande de la trame quand aucune source n’en mesure une. Un parent déclaré, la borne que nomme le BSSID du client lui-même, et un routeur qui place le client sur un autre réseau l’emportent toujours ; l’écouteur l’emporte sur une estimation d’après l’adresse IP et sur une déduction par le nom du réseau.
- **Quand votre routeur se trompe de borne.** L’intégration du routeur a presque toujours raison, et plus vite qu’un écouteur. Elle peut aussi se tromper de borne pour tout le monde, aussi longtemps qu’elle tourne : certaines nomment le routeur principal pour tous les clients après un démarrage, jusqu’à ce qu’on les recharge. Un écouteur entend où est vraiment chaque client, et Centre réseau corrige donc :
  - **Trois clients ou plus en même temps** : la borne entendue s’affiche une à deux minutes après un démarrage de Home Assistant, et dans les vingt minutes sinon. Un client que l’écouteur n’entend pas reste sous sa dernière borne connue. Si l’erreur dure plus de dix minutes, **Administration → À faire** le dit, avec **Ouvrir l’intégration** : rechargez-la à cet endroit. Si rien ne change, redémarrez le routeur. Si l’erreur revient, le défaut est dans cette intégration : **Signaler le problème** ouvre la page où son développeur les suit. Regardez d’abord si quelqu’un y a déjà décrit le vôtre ; Centre réseau n’envoie rien tout seul.
  - **Un seul client** : la borne entendue s’affiche quand les deux sont en désaccord depuis 17 minutes, soit deux minutes de plus que le temps que votre agent attend avant de dire un client absent.
  - **Un appareil dont vous avez déclaré le parent** reste où vous l’avez mis. Si l’écouteur l’entend durablement ailleurs, il rejoint les [incohérences](#observations-du-routeur-et-des-bornes-wi-fi), qui nomment cette borne.

  La fiche d’un client corrigé dit ce que son routeur annonce : *Le routeur annonce « Routeur principal »*. Vos alertes et la présence de vos appareils n’en dépendent pas, et le Journal continue de raconter ce que dit le routeur. Un écouteur n’est cru sur le réseau d’une borne qu’une fois que le routeur et lui y ont été d’accord pendant ces mêmes 17 minutes : un BSSID noté sous la mauvaise borne ne corrige personne.
- **Présence.** Le traceur d’un écouteur compte comme un scan du réseau, après la liste des clients du routeur : un téléphone en veille n’émet rien et se lit absent pour l’écouteur, après 15 minutes de silence, alors que son routeur le liste encore. Un écouteur signale un client quand il arrive, change de borne, part ou revient, et non à intervalle fixe, pour ne pas écrire dans l’enregistreur (Recorder) de Home Assistant tant que le client ne bouge pas : un client qu’il dit présent le reste tant que cet écouteur est en ligne et à l’écoute, quel que soit l’âge de son signalement. La fiche dit alors depuis combien de temps le client est présent, « tant que son écouteur écoute », au lieu de l’heure de ce signalement. Un écouteur qui passe hors ligne ne fait taire que ses propres clients.
- **Inventaire.** Chaque client entendu rejoint l’appareil de son adresse MAC, avec l’écouteur parmi ses sources ; un appareil que le routeur ne liste pas arrive dans **À trier**. L’écouteur lui-même n’est pas un appareil à trier.
- **Radios.** **Radios et réseaux Wi-Fi** montre, sur chaque radio qu’un écouteur entend, son canal, sa largeur de canal et sa norme, avec **Compléter**, qui remplit la norme et la largeur là où elles ne sont pas encore précisées et dit ce qu’il va remplir (**Compléter : 80 MHz**) ; rien n’est enregistré avant **Enregistrer**. Le canal entendu par un écouteur s’affiche à côté du nom de chaque radio, dans la fenêtre et dans la fiche. **Administration → À faire** liste une borne dont une radio peut être complétée ainsi. Quand une borne a deux radios d’une même bande, le BSSID avec lequel un écouteur entend un client dit laquelle le sert, et la fiche du client nomme cette radio (**5 GHz – 2**, canal 100).
- **Ce que les radios annoncent.** Les balises qu’un écouteur entend disent aussi comment chaque réseau est protégé, quelles aides à l’itinérance la radio propose et à quel point elle est chargée. La fiche du routeur ou de la borne les montre : sous chaque nom de réseau, sa sécurité (**WPA2**, **WPA2 et WPA3**, **Ouvert, sans mot de passe** dans la couleur d’avertissement) ; sous chaque radio, la charge qu’elle annonce (**6 clients · canal occupé à 41 %**), qui se lit **Chargé** dès que le canal est occupé à 70 %, un seuil que vous pouvez changer dans **Configuration → Seuils** ; puis une ligne pour l’**aide à l’itinérance** (802.11k, 802.11v, 802.11r). Une radio qui n’annonce pas sa charge n’en montre pas, et une charge qui n’est plus entendue n’est plus affichée.

  ![Fiche d’un routeur de démonstration : la sécurité de chaque réseau, la charge de chaque radio et l’aide à l’itinérance](../screenshots/wifi-announcements-fr.png)

  - **Incohérences.** **Administration → À faire → Cohérence → Voir les incohérences…** liste d’abord un réseau diffusé **sans mot de passe**, et un réseau que ses bornes **ne protègent pas de la même façon** (un appareil peut alors refuser de passer d’une borne à l’autre), chacun avec les équipements concernés, dont le nom ouvre la fiche. Une radio 6 GHz, où seul le WPA3 existe, n’est pas comparée aux autres. **Vu** sort un constat du compte (un réseau invités laissé ouvert exprès) ; il reste listé, plus discret, avec **Remettre à examiner**, et compte de nouveau si sa sécurité change. Quand il ne reste rien à revoir, la carte quitte **À faire** : un constat vu se retrouve alors sur la carte Lovelace des incohérences.
  - **Journal.** Une radio qui passe sur **un autre canal**, et un réseau dont **la sécurité change**, sont racontés sous **Wi-Fi et adresses** une fois que la nouvelle valeur a tenu le temps de stabilité des changements Wi-Fi (dix minutes par défaut). La première valeur entendue est un point de départ, pas un changement. Les radios d’un maillage qui changent ensemble font une seule ligne, qui nomme le routeur et les autres bornes. Une radio qui **change sans cesse de canal** n’en tient jamais un aussi longtemps : à partir de six changements qui n’ont pas tenu dans la journée (le seuil **Appareil instable à partir de**), la journée a une seule ligne pour cette radio, avec le nombre de changements et les canaux par lesquels elle est passée.
  - **Dans Home Assistant.** Les clients qu’une radio annonce et l’occupation de son canal sont deux capteurs de diagnostic de l’appareil écouteur, avec leur historique et leurs statistiques ; ils sont publiés quand ils bougent, au plus une fois par minute.
- **Ce qu’un appareil sait faire.** Quand un écouteur entend un appareil rejoindre le réseau, il lit ce que l’appareil annonce de lui-même : sa génération de Wi-Fi et les bandes qu’il gère. La fiche de l’appareil le montre sous **Wi-Fi de l’appareil** (**Wi-Fi 4 · 2,4 GHz seulement**), avec le moment où l’écouteur l’a entendu. Cela distingue un vieil appareil limité au 2,4 GHz, qui n’utilisera jamais vos radios 5 GHz, d’un appareil qui se trouve simplement sur le 2,4 GHz aujourd’hui. Un appareil n’annonce sur une bande que ce qui y existe : l’écouteur garde donc le meilleur de ce qu’il a entendu, et rien n’est affiché tant qu’un appareil n’a pas été entendu en train de se connecter.
- **BSSID à écouter.** Centre réseau envoie à chaque écouteur, pour ses quatre entités **BSSID à écouter** (76 BSSID au plus), les BSSID déclarés que cet écouteur peut entendre, ceux des bandes qu’il annonce (2,4 et 5 GHz quand il n’en annonce aucune ; les radios 6 GHz quand il annonce le 6 GHz) et ceux dont vous n’avez pas déclaré la bande, pendant que la supervision tourne, et seulement quand ils diffèrent. Il les publie lui-même sur les sujets MQTT de commande de l’écouteur, que son contrat fixe, ou les envoie par la connexion directe de son agent, et les entités montrent ce que l’écouteur a appliqué : avec la radio à suivre (ci-dessous) et [la suppression d’un appareil](#supprimer-un-équipement), c’est tout ce qu’il écrit hors de lui-même. L’écouteur ne garde que les trames de ces BSSID. L’écouteur Docker entend le 6 GHz quand sa carte Wi-Fi peut écouter cette bande ; [sa page d’installation](../../agent/README.fr.md) dit ce que la carte doit montrer.
- **Radio à suivre.** Par défaut, un écouteur partage son temps entre les canaux de vos radios : il entend donc chaque client une partie du temps. Dans **Configuration → Agents**, **Réglages…** à côté d’**Écoute Wi-Fi** (ou le bloc d’un écouteur qui ne tourne dans aucun agent) contient **Radio à suivre**, qui permet de choisir une radio déclarée pour un écouteur, par son nom (son équipement, sa bande et, quand l’équipement a deux radios sur une bande, *5 GHz – 1* ou *5 GHz – 2*) : l’écouteur reste alors sur cette radio, entend ses clients en permanence et la suit si elle change de canal. Il n’entend plus les radios des autres canaux, ce qui convient à un second écouteur ou à un écouteur placé près d’une borne. La liste propose les radios des bandes que cet écouteur entend et qui déclarent un BSSID ; **Automatique** rend le fonctionnement par défaut. Le choix s’applique aussitôt. La même fenêtre contient, pour un agent, le **temps passé sur chaque canal** (plus court, un appareil qui change de borne est vu plus vite, et l’agent consomme plus) et le délai au bout duquel un appareil qu’on n’entend plus est **dit parti** (beaucoup d’appareils ne parlent que toutes les quelques minutes : un délai court les dit partis à tort). Ses chiffres sont relus tant que la fenêtre est ouverte. Un écouteur qui n’a pas entendu sa radio depuis deux minutes est affiché sur le ton de l’avertissement (*n’entend plus la radio suivie*) pendant qu’il la cherche sur les autres canaux.
- **Analyse des canaux.** Quand vous la demandez dans **Wi-Fi → Conseils**, un écouteur mesure l’occupation de chaque canal, vos voisins compris, et Centre réseau dit ce que cela permet. [Analyse des canaux](#analyse-des-canaux)
- **Versions.** L’écouteur d’un agent a la version de cet agent (voir [Agents](#agents)). Un appareil d’une autre origine qui suit le contrat de l’écouteur affiche sa version sans être comparé.
- **Le couper.** L’interrupteur **Écoute Wi-Fi** d’un agent arrête l’écouteur et rend sa carte. Pour les écouteurs qui ne tournent dans aucun agent, l’interrupteur **Écouteurs Wi-Fi**, sous les agents, coupe la source pour Centre réseau : rien de ce que publie un écouteur, quel qu’il soit, n’est lu à partir de cet instant, présence comprise, et ses entités de BSSID sont vidées, si bien que l’écouteur ne garde plus rien ; Centre réseau redemande jusqu’à ce que l’écouteur le confirme, même pendant une pause de la supervision, et un écouteur qui était hors ligne est vidé à son retour.
- **Comment il entend.** La carte d’un agent, ses **Réglages…**, ou le bloc d’un écouteur qui ne tourne dans aucun agent, donne son état, les bandes qu’il entend, le nombre de radios déclarées qu’il écoute et le nombre de clients qu’il entend. Tant qu’il écoute, il dit aussi comment il entend vos radios (**Réception des radios : 11 bien entendues, 2 faibles**, selon les mêmes niveaux qu’un signal Wi-Fi), nomme celles qu’il entend faiblement avec le conseil de le rapprocher ou d’ajouter un second écouteur, et donne les trames qu’il entend par minute et celles qu’il perd faute de suivre. Un écouteur qui reste sur la radio qu’il suit n’écoute pas les autres, et le dit : **Radio suivie : bien entendue. Les 5 autres ne sont pas écoutées tant qu’il la suit.** Pendant qu’il cherche cette radio, il repasse par tous les canaux et les comptes habituels reviennent. Dans Home Assistant, ce sont des capteurs de diagnostic de l’appareil écouteur (le signal de chaque radio en dBm, les trames entendues et perdues par minute, les clients entendus), avec leur historique. Un écouteur hors ligne, ou dont la capture est arrêtée, est affiché sur le ton de l’avertissement avec ce qu’il faut faire, et **Administration → À faire** compte les agents parmi ce qui demande votre attention. Sans agent ni écouteur, la section dit **Aucun agent installé (optionnel)** : il n’y a rien à activer, et rien n’est signalé.
- **Qui est entendu.** Un client est un appareil qui échange des données avec l’un de vos BSSID déclarés, ou que l’un d’eux vient d’accepter. Un appareil qui tente seulement de se connecter (un mauvais mot de passe, le téléphone d’un voisin qui connaît le nom du réseau) n’est pas un client : il n’est ni listé ni placé. Un écouteur garde au plus 512 clients et en annonce au plus 30 nouveaux par minute, pour que des trames portant des adresses inventées ne puissent pas remplir Home Assistant d’appareils.
- **Quand un écouteur a un problème.** Un écouteur dont la capture s’est arrêtée (sa carte est tombée un instant, ou a été débranchée) la rouvre de lui-même, sous 10 secondes puis de moins en moins souvent, jusqu’à 5 minutes ; pendant ce temps il s’affiche *capture arrêtée* dans le ton d’avertissement. Un écouteur dont la carte n’accepte aucune des fréquences à écouter dit la même chose, puisqu’il n’entend rien. Les trames qu’il déclare perdues comptent celles que sa machine a perdues avant qu’il puisse les lire. Voir [le guide de l’écouteur](../../agent/README.fr.md#installation) pour ce que disent le journal et le code de sortie de son conteneur.
- **Retirer un écouteur.** L’écouteur d’un agent part avec lui (**Retirer cet agent…**). Un écouteur qui ne tourne dans aucun agent, arrêté pour de bon, reste listé hors ligne tant que ce qu’il a laissé sur le serveur MQTT n’est pas effacé ; son appareil quitte alors Home Assistant et Centre réseau.

Le signal que lit un écouteur dit comment il entend le client, jamais la qualité du lien du client : il n’est pas présenté comme qualité de lien. Un écouteur n’entend qu’un canal à la fois, dans sa propre portée. L’écouteur Docker entend le 2,4 et le 5 GHz, et le 6 GHz quand sa carte Wi-Fi peut écouter cette bande ; un écouteur qui entend le 6 GHz l’annonce et reçoit alors aussi les radios 6 GHz.

## Conseils Wi-Fi

[English](../user-guide.md#wi-fi-advice)

![Conseils Wi-Fi, chaque bande dessinée à l’échelle](../screenshots/wifi-advice-fr.png)

Dans le panneau, l’onglet **Wi-Fi** montre les **Clients**, les [**Réseaux**](#à-quoi-servent-vos-réseaux-wi-fi) ou les **Conseils**. Les conseils viennent de ce que vos [écouteurs Wi-Fi](#écouteurs-wi-fi) entendent de vos bornes et du signal lu pour chaque appareil. Centre réseau ne change rien sur vos équipements : vous décidez, et faites le réglage dans la borne.

**Dites ce que vous attendez de chaque bande.** Chaque bande a sa partie, avec un choix qui s’applique aussitôt et ne change que ses propres conseils :

| | **Compatibilité** : tout appareil se connecte et reste connecté, même ancien | **Performance** : les appareils récents vont le plus vite possible |
| --- | --- | --- |
| **2,4 GHz** | tout en 20 MHz, chacun son canal (1, 6 ou 11) ; Zigbee et Thread ne bougent pas, c’est votre Wi-Fi qui leur laisse la place | votre réseau principal garde 40 MHz quand les autres peuvent lui laisser la place, même si l’un d’eux doit changer de canal ; Zigbee ou Thread peuvent recevoir un autre canal, s’il y en a un vraiment libre |
| **5 GHz** | 80 MHz au plus, chacun sa place, et votre réseau principal sur les canaux 36 à 48 : tous les appareils les voient, et aucun radar ne peut y couper votre Wi-Fi | les largeurs sont gardées, et des réseaux peuvent se partager une place tant qu’elle est peu occupée ; un canal plus large est proposé à votre réseau principal là où il y a de la place |
| **6 GHz** | chacun sa place ; un nom diffusé en 6 GHz seulement est signalé, puisque la plupart des appareils ne le voient pas | comme en 5 GHz |

Au départ, le 2,4 GHz est en **Compatibilité**, le 5 et le 6 GHz en **Performance**. Les deux conviennent à toute maison : les conseils partent de ce que sont vos bornes et vos appareils, jamais d’une marque. Votre réseau principal est celui que vous avez indiqué comme **Principal** dans [Réseaux](#à-quoi-servent-vos-réseaux-wi-fi). Tant qu’aucun ne l’est, les conseils prennent celui qui a le plus de radios, et le disent là où cela compte.

**Un seul plan par bande.** Centre réseau regarde tous vos réseaux ensemble et dit où chacun devrait se trouver : une ligne par réseau, ce qui change d’abord (*canal 1 · 40 MHz → canal 1 · 20 MHz*), puis ce qui reste. Deux conseils ne se contredisent donc jamais. En plus de ce que vous attendez de la bande, il tient compte :

- **des réseaux au même endroit.** Ils parlent chacun leur tour, ce qui compte quand le canal est chargé ;
- **du trafic des autres**, une fois les canaux [analysés](#analyse-des-canaux). Le vôtre suit vos réseaux où qu’ils aillent : il ne compte jamais contre un canal ;
- **de Zigbee et Thread sous votre Wi-Fi.** Ils utilisent aussi le 2,4 GHz et émettent bien moins fort : recouverts par un canal Wi-Fi, leurs appareils peuvent répondre tard. Chacun a sa ligne : **déjà dégagé**, **sera dégagé**, **sous votre Wi-Fi**, ou le canal à prendre. Changer celui-là peut obliger à associer de nouveau certains appareils. Ce canal est toujours dégagé de votre Wi-Fi **et** de vos autres réseaux Zigbee et Thread ; quand il n’en reste aucun, la carte le dit et conseille de garder le canal actuel. Le canal 26 n’est jamais proposé : beaucoup d’appareils ne le connaissent pas. Deux réseaux qu’une même radio fait fonctionner changent ensemble, et la carte les nomme.

Sous chaque ligne, le plan dit ce que **ce** changement apporte et ce qui reste partagé :

- les noms que la borne y diffuse, avec l’usage de chacun : une radio change de canal avec tous ses réseaux ;
- avec une coche, les réseaux qu’elle ne croise plus, et les réseaux Zigbee et Thread qu’elle ne recouvre plus ;
- avec un point, ce qu’elle continue de partager : un réseau sur le même canal parle à son tour, un réseau à cheval gêne ;
- en 5 et 6 GHz, les canaux que prend un canal large : *canal 48 · 160 MHz (canaux 36 à 64)* contient aussi le canal 36.

Tout cela vient des canaux et des largeurs. Le gain de débit n’est pas mesuré, et la carte le dit.

**Objets connectés.** Un réseau indiqué pour les **Objets connectés** est le premier à céder le 40 MHz : la plupart n’utilisent que 20 MHz, et la place revient à Zigbee et Thread. Donnez-lui l’objectif **Débit** s’il sert des caméras, par exemple.

**Canaux inconnus** nomme les radios que vous avez déclarées et qu’aucun écouteur n’entend, comme le 6 GHz avec un écouteur qui ne connaît pas cette bande. Aucun conseil n’est donné pour elles.

Un changement n’est proposé que s’il en vaut la peine. Quand il n’y en a pas, la bande dit **Canaux : rien à changer**, avec ce qui est bon à savoir : quels réseaux continuent de se partager quels canaux, ou ce dont dépend le 40 MHz. L’occupation d’un canal est jugée sur dix minutes : un conseil n’apparaît pas et ne disparaît pas au gré d’une pointe.

Deux autres cartes peuvent l’accompagner : **un canal très occupé** alors que vos réseaux sont bien répartis, avec l’origine de ce trafic une fois les canaux analysés (la limite se règle dans **Configuration → Seuils**, **Radio chargée à partir d’un canal occupé à**), et **des appareils qui captent mal**. Un essai sur un réseau 2,4 GHz, qui porte plus loin, n’est proposé à un appareil que si ce réseau a **le même usage** que le sien (voir [Réseaux](#à-quoi-servent-vos-réseaux-wi-fi)), sur la borne qui le sert. Un téléphone n’est jamais envoyé sur un réseau d’objets ou d’invités, et rien n’est proposé tant qu’un usage n’est pas dit, ni pour un réseau dont l’objectif est le **déplacement dans la maison** : le conseil est alors de rapprocher l’appareil et une borne. Sélectionnez **×** à côté d’un appareil pour le mettre de côté sans les autres ; il revient si son signal faiblit au point de couper.

Un écouteur ne suit que vos propres bornes : tant que vous n’avez pas [analysé les canaux](#analyse-des-canaux), les réseaux de vos voisins ne sont pas comptés, et la carte le dit.

**Les canaux de Zigbee et de Thread sont lus tout seuls**, sans rien à saisir : dans ZHA, dans le réseau Thread préféré de Home Assistant (celui de vos appareils Matter sur Thread) et dans Zigbee2MQTT. Seul le canal est lu, avec ce qui dit où le réseau peut aller (une même radio pour deux réseaux, les canaux qu’un réseau Thread autorise), jamais les clés de ces réseaux. Centre réseau les lit parce qu’ils partagent le 2,4 GHz avec votre Wi-Fi : il ne surveille pas leurs appareils. Quand un pont ne répond plus, son dernier canal connu est gardé, vos conseils Wi-Fi ne changent pas pour autant, et le plan ne demande rien à ce réseau. Matter par Wi-Fi compte comme du Wi-Fi, et le Bluetooth n’a pas de canal à choisir.

Les cartes **À faire** ont un bord orange ; les autres sont pour information. **Pas maintenant** met une carte de côté tant que sa situation ne change pas ; elle attend dans sa bande, sous **Mis de côté**. Ce que vous mettez de côté pour un choix revient pour l’autre.

Chaque bande est dessinée à l’échelle : une ligne dit qui parle, sur quel canal, sur quelle largeur, et quelle part du temps le canal est occupé : la moyenne annoncée par les bornes sur les dix dernières minutes, alors que les colonnes de l’[analyse](#analyse-des-canaux) portent sur 24 heures. Une ligne hachurée est concernée par un conseil, et les marques courtes du 2,4 GHz sont Zigbee et Thread. Un chevauchement est certain ; la gêne qu’il cause n’est pas mesurée.

Sans écouteur, seuls restent les conseils sur les signaux.

### Analyse des canaux

![Analyse des canaux : l’occupation de chaque canal, et ce qu’elle permet](../screenshots/wifi-channels-fr.png)

**Analyser maintenant** demande à votre [écouteur Wi-Fi](#écouteurs-wi-fi) de parcourir une fois tous les canaux et de mesurer la part du temps où chacun est occupé, **voisins compris**. Cela dure environ deux minutes, pendant lesquelles il suit moins bien vos appareils. Il écoute et n’émet rien. **Toutes les heures** (désactivé par défaut) recommence, pour voir le soir comme le matin : les chiffres portent alors sur les dernières 24 heures. Les deux se trouvent au-dessus des conseils dès qu’un écouteur qui sait le faire est installé, avec l’heure de la dernière analyse.

- **Les barres** donnent la part du temps où chaque canal est occupé : votre Wi-Fi en vert, et hachurés au-dessus les voisins et tout le reste. Le trait clair est le plus haut relevé de la journée, et le nombre sous le canal dit combien de réseaux voisins y sont entendus.
- **Le 40 MHz en 2,4 GHz.** La norme Wi-Fi (IEEE 802.11) fait repasser un tel réseau en 20 MHz dès qu’un autre réseau se trouve sur les canaux qu’il recouvre. En **Performance**, la bande dit combien de réseaux voisins y sont entendus : une borne qui suit la norme repasse alors d’elle-même en 20 MHz. Quand ces canaux sont trop occupés, le plan demande le 20 MHz.
- **Un canal plus large en 5 ou 6 GHz.** En **Performance**, votre réseau principal se voit proposer 160 MHz, ou 320 MHz pour le Wi-Fi 7 en 6 GHz, seulement là où l’analyse n’a presque rien entendu à côté de lui.
- **De la place en 5 ou 6 GHz** nomme des canaux voisins où presque rien n’est entendu, et qu’aucun de vos réseaux n’occupe.

Le plan ci-dessus compte alors aussi les voisins, et dit combien de réseaux sont entendus là où chacun des vôtres devrait aller.

La mesure est un minimum : une carte ne décode pas les trames d’une génération Wi-Fi plus récente que la sienne. La charge qu’annoncent vos bornes la complète, ainsi que le compteur de la carte quand elle en a un.

**Ce qui est gardé des voisins** : un pourcentage et un nombre de réseaux par canal. Jamais un nom, une adresse ni un échange.

## Qualité du lien

[English](../user-guide.md#link-quality)

![Qualité du lien dans l’onglet Wi-Fi et dans une fiche](../screenshots/link-quality-fr.png)

Centre réseau montre ce que Home Assistant **sait déjà** du lien d’un équipement. Il n’ajoute aucune sonde, ne stocke rien et n’ouvre ni incident ni alerte sur un signal faible.

La fiche d’un équipement gagne un groupe **Qualité du lien** dès qu’une de ces lectures existe :

- **Signal Wi-Fi**, en dBm, avec son niveau : **bon** à partir de −60 dBm, **correct** jusqu’à −70 dBm, **faible** en dessous. Sa seconde ligne dit où il a été lu et depuis combien de temps. C’est le signal que votre routeur rapporte pour le client (le traceur routeur de la fiche), sinon celui que l’appareil mesure lui-même quand son appareil Home Assistant n’a qu’un seul capteur de signal en dBm (le capteur **WiFi Signal** d’un appareil ESPHome, par exemple). Le capteur propre d’un appareil garde sa dernière mesure tant qu’il est disponible : après 15 minutes sans nouvelle mesure, la ligne se lit **Signal Wi-Fi (ancien)**, en orange, avec « pas de mesure depuis ». Le signal d’un appareil que Home Assistant ne connaît que par une adresse Bluetooth ou Zigbee est une autre radio : il n’est pas lu.
- **Débit négocié**, vers l’équipement (↓) et depuis lui (↑) : ce que sa radio a convenu avec la borne pour ses prochaines trames. Ce n’est ni un débit mesuré ni une capacité, et il n’entre pas dans le [débit de bout en bout](#ports-dun-switch-et-débit-de-bout-en-bout). Il est lu sur les traceurs TP-Link Router, dont l’unité est connue.
- **Temps de réponse**, depuis la sonde **Uptime Kuma** liée à l’équipement comme **joignabilité de l’équipement** (une sonde ping) : la valeur du moment avec son niveau (**rapide** sous 20 ms, **correct** jusqu’à 100 ms, **lent** au-delà ; la seconde ligne rappelle ces limites) et la courbe des dernières 24 heures, lue dans l’historique que Home Assistant garde pour ce capteur. Une sonde utilisée comme service applicatif chronomètre l’application : elle n’est pas montrée ici.

Les niveaux et les 15 minutes sont des [seuils](#seuils) que vous pouvez changer. Une valeur à zéro est la façon dont un routeur dit « non mesuré » : elle n’est jamais affichée. Une valeur ne change à l’écran que lorsqu’elle bouge assez pour compter (3 dB, 15 % d’un débit, un quart d’un temps de réponse).

Dans l’onglet **Wi-Fi**, chaque client montre les barres et le niveau de son signal, avec la valeur en dBm ; **Affichage** rappelle ce que signifient les niveaux. **Trier : nom** devient **Trier : signal** quand vous le sélectionnez, le plus faible en tête de chaque borne, et **N au signal faible** ne garde que ces clients : un moyen rapide de repérer les appareils qui gagneraient à changer de borne ou de bande. La carte Lovelace Wi-Fi peut s’ouvrir dans cet ordre (`sort_by: signal`).

<a id="client-placement"></a>

## Rattacher des clients au réseau

Le rattachement des appareils n’a qu’une fenêtre, **Placer les appareils**. Elle s’ouvre sur les appareils qui attendent une réponse ([ci-dessous](#clients-sans-borne-connue)), sur un seul appareil (depuis sa fiche, ou glissé sur un concentrateur de la constellation, qui est alors proposé), ou sur une liste que vous collez.

Dans **Administration → Appareils**, avec **Rattacher des appareils depuis une liste d’adresses…** sous la table des appareils configurés, ou avec **Depuis une liste…** sur la carte **Appareils à placer** d’**À faire**, collez un client par ligne, désigné par son adresse MAC ou IP (jusqu’à 1 000 lignes et 32 768 caractères) ; un nom à côté de l’adresse ne gêne pas, mais une ligne qui ne porte qu’un nom n’est pas reconnue. La liste est lue un instant après votre dernière frappe, ou tout de suite avec **Lire la liste**. La lire ne change rien. Les adresses MAC sont comparées aux équipements liés au registre Home Assistant et les IPv4 aux adresses configurées ; vérifiez les IP seules, qui peuvent être réattribuées. Sous la liste, une ligne compte les lignes lues, reconnues et non reconnues, et **N lignes non reconnues** déplie les lignes qui ne désignent aucun appareil, chacune avec la raison (aucun équipement correspondant, adresses ambiguës, ligne en double).

Chaque appareil que la liste désigne devient une carte, dans l’ordre des lignes, avec son adresse, sa ligne et ce qu’on sait de lui. La carte pose la question qui convient à l’appareil. Un client Wi-Fi sans borne connue reçoit les bornes qui peuvent le desservir, **Autre borne…**, **Sur un câble, branché sur…** et **Je ne sais pas, ne plus demander**. Tout autre appareil dit où il se trouve aujourd’hui et propose **En Wi-Fi, sous…**, **Sur un câble, branché sur…** ou **Réseau du routeur uniquement** (pour une table DHCP, par exemple). Rien n’est choisi d’avance, et il n’y a pas de case à cocher : un appareil auquel vous ne répondez pas n’est simplement pas enregistré, et sa carte indique **Sans réponse : rien ne change pour cet appareil.** Ce n’est pas la même chose que **Je ne sais pas, ne plus demander**, qui est une réponse et met fin à la question.

À partir de deux appareils, **Même réponse pour tous** prend une liaison et une destination ; **Appliquer** la donne aux appareils qui n’ont pas encore de réponse, chacun restant modifiable, sans jamais toucher à un appareil auquel vous avez déjà répondu. Si vous corrigez la liste et la relisez, les appareils qu’elle désigne toujours gardent leur réponse.

**Enregistrer N réponses** enregistre ensuite chaque appareil à part, avec son propre aperçu. Chaque appareil est raconté sous sa carte : **Enregistré.** ou **Déjà rattaché ici.**, il est verrouillé ; un appareil qui n’est plus proposé, parce qu’une autre fenêtre a changé son rattachement entre-temps, ou un appareil refusé garde sa réponse avec la raison, et un nouvel enregistrement n’envoie que ces appareils, chacun avec un nouvel aperçu. Le bandeau dit si tout, une partie ou rien n’a été enregistré, et **Fermer** répond toujours. Fermer la fenêtre vous ramène où vous étiez, dans le même onglet.

Le choix du réseau du routeur uniquement efface le parent physique déclaré. Une observation Wi-Fi compatible peut encore préciser la borne. Une réponse Wi-Fi ou filaire enregistre le parent et confirme le type de liaison. Pour déplacer toute une sélection sous un même parent, utilisez **Administration → Appareils**, dont **Rattacher** applique un parent et une liaison à la sélection en une seule écriture.

![Une liste collée de clients de démonstration lue dans la fenêtre de placement](../screenshots/client-placement-fr.png)

### Clients sans borne connue

La même fenêtre, **Placer les appareils**, demande où sont rattachés les appareils qui répondent : elle s’ouvre depuis **Appareils à placer** dans **Administration → À faire**, qui compte à part chaque sorte de question et les appareils absents, qui ne sont pas demandés, depuis **Placer ces clients** (vue d’ensemble), **Choisir la borne de ces N clients** (Wi-Fi), la constellation et le **Préciser…** d’une fiche. Son sous-titre compte les appareils et chaque sorte de question ; rien n’est choisi d’avance, et un appareil laissé sans réponse attend la prochaine fois : **Enregistrer N réponses** enregistre ce qui a été répondu, et le pied de la fenêtre dit combien d’appareils ont une réponse. La question de la borne est posée pour chaque client Wi-Fi qui répond sans qu’aucune source ne donne sa borne. Chaque question part de ce qu’on sait : la bande vue par le routeur, le réseau annoncé par le client et les bornes que ce réseau écarte. Elle propose les bornes de ce routeur qui peuvent le desservir, une autre borne, un câble avec l’endroit où il est branché, et **Je ne sais pas, ne plus demander**. Quand plusieurs appareils attendent, **Même réponse pour tous** prend une liaison et une destination, et **Appliquer** la donne aux appareils sans réponse, chacun restant modifiable. Chaque client est placé avec son propre aperçu. Après l’enregistrement, chaque appareil dit si sa réponse est passée : une réponse refusée reste choisie avec la raison, le bandeau indique **Enregistrement partiel** quand une partie des réponses est passée et pas l’autre, et un nouvel enregistrement n’envoie que les réponses encore en attente. Quand un nouvel essai n’enregistre rien, le bandeau indique **Cette tentative a échoué** et dit combien de réponses de la fenêtre sont déjà enregistrées. Si votre compte n’a pas le droit de modifier le réseau, ou si Centre réseau ne répond pas, la fenêtre le dit après une seule demande et garde toutes les réponses.

**Je ne sais pas, ne plus demander** laisse le client sur le réseau de son routeur, noté « borne non communiquée » : il ne compte plus parmi les appareils à placer, et sa fiche propose **Demander de nouveau**. Un client encore en attente indique dans sa fiche **Borne : non communiquée par le routeur**, avec **Choisir la borne**. Si une source donne sa borne plus tard, le client s’y place de lui-même. Les clients qui ne répondent pas ne sont pas proposés. Un client garde sa **dernière borne connue**, affichée avec son heure, tant qu’aucune source ne la donne plus : un téléphone éteint, ou un appareil qui parle rarement et qu’un écouteur Wi-Fi n’entend plus.

Un client sans liaison déclarée que le routeur voit en filaire reçoit une autre question : où il est branché, avec son routeur et les switchs déclarés sous lui, ou un autre routeur ou switch, jamais une borne Wi-Fi, et le rattache en filaire ; **En Wi-Fi** dit qu’il est finalement en Wi-Fi. Un client déclaré en Wi-Fi garde la question de la borne, car un routeur voit en filaire les clients d’une borne extérieure à son maillage. Un client que son routeur ne signale plus reste sur le réseau de ce routeur, compté avec les absents, et est proposé de nouveau à son retour.

![Clients de démonstration sans borne connue](../screenshots/waiting-placement-fr.png)

### Une borne nommée par le routeur

Certains routeurs disent quelle borne sert chaque appareil, par un nom à eux (`fritz.box`) ou par son adresse MAC. Quand aucune fiche ne lui correspond, une seule question règle tous ses appareils d’un coup : **Borne à reconnaître**, dans **Administration → À faire**, dans la vue d’ensemble, dans l’onglet Wi-Fi et dans la fiche de chaque appareil qui y est relié. Ces appareils quittent alors **Appareils à placer**.

La fenêtre nomme la borne, les appareils qui y sont reliés et la fiche la plus probable, avec la raison : sa fiche porte cette adresse MAC ou ce nom, des appareils reliés y sont déjà déclarés, l’[écouteur Wi-Fi](#écouteurs-wi-fi) les y entend, ou c’est la seule borne qui reste. Rien n’est choisi pour vous :

- **La fiche proposée**, ou **Autre borne…** : n’importe quelle borne, box ou routeur du réseau de ce routeur. Un simple appareil peut aussi être choisi, et la fenêtre dit que sa fiche deviendra une borne.
- **Une borne qui n’a pas encore de fiche…** ouvre une nouvelle fiche où ce que l’on sait d’elle est déjà rempli.
- **Je ne sais pas, ne plus demander** : ses appareils restent sur le réseau du routeur. La fiche de chacun propose toujours **Indiquer la borne…**.

Le nom de votre fiche ne change pas : le nom donné par le routeur est retenu à côté, et s’affiche dans la fiche sous **Nom donné par le routeur**, avec **Corriger…**. Une fiche peut porter plusieurs noms. **Annuler** revient sur la réponse juste après, et le Journal la garde.

**Le plus souvent, rien n’est demandé.** Quand l’intégration de votre routeur donne aussi l’adresse MAC de ses bornes, comme TP-Link Router et UniFi Network, la fiche qui porte cette adresse est reconnue toute seule. Un nom appris ainsi est écrit dans la fiche à la lecture d’adresses suivante, et le Journal le dit.

### Liaison détectée

Personne ne saisit la liaison d’un téléphone ou d’une lampe. Une liaison déclarée dans le formulaire de l’équipement l’emporte toujours ; sans elle, le Centre réseau la détecte à chaque rafraîchissement : une lecture radio (une bande, un nom de réseau, un BSSID, une borne qui sert le client) veut dire Wi-Fi, sinon le routeur dit filaire ou Wi-Fi. Une interface Wi-Fi n’arrive jamais par un câble : quand le routeur dit filaire un appareil qu’il a vu en Wi-Fi dans les 30 derniers jours (**Dernière borne connue gardée**), il le voit à travers une borne câblée, en général pendant quelques minutes après que l’appareil est passé sur une borne du maillage ; l’appareil reste donc en Wi-Fi, sa fiche indique la dernière bande connue, et le Journal n’annonce aucun changement de liaison. Il en va de même d’une adresse qu’un [écouteur Wi-Fi](#écouteurs-wi-fi) a entendue : le routeur ne voit jamais que du filaire pour les clients d’une borne extérieure à son maillage. Seule compte cette adresse précise : un dock ou une autre interface du même appareil garde son câble. Rien n’est écrit dans la fiche. La dernière liaison détectée est gardée, avec la dernière bande lue, pendant l’absence de l’appareil, aussi longtemps que sa dernière borne (**Dernière borne connue gardée**, 30 jours) : une lampe qui quitte le routeur quelques secondes reste sur l’anneau Wi-Fi de la constellation, son badge indique « 2,4 GHz · connue » et sa fiche **Liaison : Wi-Fi · 2,4 GHz, dernière connue · il y a 3 heures**. Le groupe Emplacement de la fiche dit toujours d’où vient la liaison : déclarée, détectée par le routeur, détectée par la radio, dernière connue ou inconnue. Une liaison déclarée que le routeur contredit s’affiche dans la couleur d’avertissement, avec ce que voit le routeur.

Quand un appareil répond alors qu’aucune source n’a donné sa liaison depuis **Liaison inconnue demandée après** (trois jours par défaut), il rejoint **Appareils à placer** dans **Administration → À faire**, et la fenêtre de placement demande sa liaison : **En Wi-Fi** (sa borne est demandée ensuite si aucune source ne la donne), **Sur un câble** avec l’endroit où il est branché (son routeur et les switches déclarés dessous en premier), ou **Je ne sais pas, ne plus demander**, que la question respecte jusqu’à ce que l’appareil change de parent ou que sa liaison soit déclarée. Un appareil absent n’est jamais demandé, ni un appareil sous un switch. Dans le formulaire de l’équipement, une liaison non déclarée s’affiche **Selon les observations**, et l’aide du champ nomme la liaison détectée aujourd’hui et d’où elle vient.

## Ports d’un switch et débit de bout en bout

[English](../user-guide.md#ports-of-a-switch-and-end-to-end-rate)

![Ports d’un switch dans sa fiche](../screenshots/switch-ports-fr.png)

Un switch non manageable ne dit rien de ses ports : Centre réseau vous laisse donc les **déclarer**. Ouvrez la fiche d’un switch et choisissez **Déclarer les ports…** :

![Déclarer les ports](../screenshots/switch-ports-window-fr.png)

- **Nombre de ports** est la seule valeur obligatoire. Le **débit des ports** et les **ports plus rapides** (combien, à quel débit) sont facultatifs, en Mbit/s entiers ; rien n’est pré-rempli avec une valeur typique.
- **Port de chaque équipement** est facultatif : indiquez le port du lien montant et des équipements branchés sur le switch quand vous les connaissez.

La fiche montre alors les **Ports** du switch. Les ports utilisés sont déduits, pas saisis : le lien montant, plus chaque équipement déclaré sous le switch par un lien qui n’est pas un lien Wi-Fi. Un port dont vous avez donné le numéro l’affiche ; les autres se lisent **port non précisé**. Rattacher un équipement à un autre parent libère son numéro de port.

Les **incohérences réseau** (Administration → À faire → Cohérence) listent ce que les déclarations contredisent : plus d’équipements que de ports, un lien déclaré plus rapide que tous les ports de son switch, un port qui n’existe pas sur le parent, un port utilisé deux fois.

![Débit de bout en bout d’un équipement](../screenshots/path-rate-fr.png)

La fiche de tout équipement donne aussi son **Débit de bout en bout** : « au plus » la plus petite capacité déclarée entre l’équipement et le haut du réseau. Il lit le débit déclaré de chaque câble et, pour un client Wi-Fi, le débit déclaré de la radio qui le sert (voir les radios d’une borne). Chaque lien est listé du haut vers le bas, celui qui limite est marqué, et un lien sans débit déclaré est ignoré et compté. Ce n’est jamais une mesure : le trafic mesuré reste dans **État**, et rien n’est affiché quand aucune capacité n’est déclarée sur le chemin.

Dans un arbre YAML, un switch écrit `ports` et un équipement branché `uplink.port` : voir la [référence de l’arbre](arbre-yaml.md#référence-des-champs).

## Supprimer un équipement

[English](../user-guide.md#remove-equipment)

**Supprimer…** efface tout ce que Centre réseau connaît d’un appareil : sa fiche, ses entités, ses réglages, ses règles d’alerte, ses adresses, ses incidents et son historique de découverte. Cela s’arrête là : Home Assistant, votre routeur et les autres intégrations ne sont pas touchés. Vous le trouvez :

- dans la fiche d’un équipement, dernière commande de **Plus** ;
- dans **Administration → Appareils**, pour un ou plusieurs équipements sélectionnés ;
- dans la fenêtre d’un nouvel appareil, tout en bas, et sur chaque ligne sous **Ignorés** dans **Administration → Appareils** ;
- sur la [page de son appareil](#les-appareils-dans-home-assistant) dans Home Assistant, pour un équipement dont aucun autre ne dépend.

![Fenêtre de suppression](../screenshots/removal-window-fr.png)

**Les équipements placés dessous.** Quand d’autres équipements sont déclarés sous celui que vous supprimez, la fenêtre les nomme tous, niveau par niveau, et attend votre réponse : les rattacher ailleurs, ou supprimer toute la branche. La liste dit alors ce que devient chacun. Chaque ligne commence par l’adresse IP de l’appareil, ou son adresse MAC, pour distinguer deux appareils du même nom ; il en va de même quand vous en supprimez plusieurs à la fois. Un client Wi-Fi qui perd sa borne n’est pas rattaché à un switch : il reste sur le réseau de son routeur et attend parmi les appareils à placer.

![Suppression de toute une branche](../screenshots/removal-branch-window-fr.png)

**Un appareil connecté en ce moment** est retrouvé par la découverte dès sa suppression : la fenêtre vous avertit et le nomme. Pour ne plus le voir, ignorez-le. Un appareil que vous n’avez jamais ajouté et qui est connecté peut seulement être ignoré. Une position GPS ne compte pas comme une connexion.

**Ce qui l’utilise ailleurs.** Les entités de l’équipement partent avec lui. La fenêtre nomme les automatisations, scripts, scènes, groupes et tableaux de bord qui s’en servent, ceux de la branche compris quand vous la supprimez. Centre réseau n’y touche pas : ils ne trouveront plus ces entités. Les tableaux de bord écrits en YAML ne sont pas lus ; la fenêtre dit combien il y en a.

![Suppression d’un équipement utilisé par des automatisations et un tableau de bord](../screenshots/removal-uses-fr.png)

**S’il revient un jour**, il repasse par la découverte comme un appareil jamais vu, avec sa notification si vous l’avez activée. Il ne reprend ni son ancien nom, ni sa place, ni ses réglages.

**Sur le serveur MQTT**, Centre réseau efface seulement ce que ses propres écouteurs Wi-Fi gardaient de l’appareil, ce qui retire leur traceur de Home Assistant, même quand l’écouteur est éteint. Les messages des autres intégrations restent. Si le serveur ne répond pas, l’appareil est supprimé quand même et un message dit que ces messages restent. Un appareil que l’écouteur entend de nouveau est réannoncé aussitôt, comme s’il ne l’avait jamais entendu. Un écouteur antérieur à 2026.12.3.13 ne connaît pas la commande qui lui fait oublier un appareil : il ne réannonce un appareil supprimé qu’à son redémarrage ou à celui de Home Assistant, qu’il l’entende ou non. Mettez-le à jour.

Le Journal garde ses lignes passées, et dit quand l’appareil a été supprimé. Les sauvegardes de réglages faites auparavant le contiennent encore.

Home Assistant peut encore connaître un appareil que vous avez supprimé, et le nommerait à chaque lecture. Pour qu’il ne réapparaisse pas, Centre réseau garde une empreinte qui ne redonne ni son nom ni son adresse et qu’aucun écran ne montre. Elle disparaît quand l’appareil revient, ou quand Home Assistant ne le connaît plus.

## Maintenance, transfert et retour arrière

[English](../user-guide.md#maintenance-and-recovery)

![Configuration du panneau latéral, réglages d’affichage ouverts](../screenshots/configuration-fr.jpg)

Dans le schéma et la constellation, une liaison filaire montre sa vitesse Ethernet déclarée et l’état de l’appareil au bout. Son épaisseur augmente avec la vitesse, de 100 Mbit/s à 10 Gbit/s. Tant que l’appareil répond, une lueur court du parent vers l’enfant, d’autant plus vite que la liaison est rapide ; pendant la vérification d’une panne, la lueur passe en ambre et avance par à-coups. La couleur ne change qu’en cas de problème : rouge quand l’appareil est absent, estompée en pointillé pour les liaisons situées après une panne (seule la liaison en panne reste rouge), bleue en maintenance, pointillée en veille autorisée ou à l’arrêt. Un tronçon partagé par plusieurs appareils montre le plus vivant d’entre eux. Le trafic mesuré garde ses points mobiles et remplace la lueur sur sa liaison.

Dans **Configuration → Supervision**, **Réseau surveillé depuis** nomme l’observateur, le point d’où le réseau est vu : en général l’appareil qui héberge Home Assistant ; **Modifier…** permet d’en choisir un autre.

Dans la fiche d’un équipement du panneau, choisissez **Modifier**. Le formulaire s’ouvre sur cet équipement et retrouve les valeurs enregistrées. **Enregistrer** applique les validations natives de l’intégration. **Fermer** abandonne les modifications. Depuis le **Journal**, sélectionnez le nom d’un équipement pour ouvrir sa fiche.

Les commandes de découverte et de notification sont décrites dans le [guide de l’inventaire](inventaire-reseau.md#découverte-et-supervision).

**Configuration → Supervision** regroupe les réglages communs à tous les équipements, aussi proposés dans **Configurer → Supervision** :

| Réglage | Par défaut | Plage | Effet |
| --- | --- | --- | --- |
| Délai avant d’ouvrir un incident | 120 s | 0 à 3 600 s | Temps pendant lequel un équipement peut ne plus répondre avant d’être absent et d’ouvrir un incident. Le délai propre d’un équipement reste prioritaire. |
| Durée de validité d’une mesure de présence | 300 s | 10 à 604 800 s | Âge au-delà duquel une mesure de connectivité ne compte plus, pour les équipements sans réglage propre. |
| Lister une panne durable à faire après | 3 jours | 1 à 30 jours | Un équipement toujours muet après autant de jours apparaît dans **Administration → À faire**. |
| Conserver les incidents résolus | 30 jours | 1 à 365 jours | Les incidents résolus plus anciens quittent l’historique. |
| Nombre maximal d’incidents résolus | 500 | 50 à 5 000 | Taille maximale de l’historique. |

Chaque durée se saisit comme un nombre et une unité. Sélectionnez **Enregistrer** pour appliquer les valeurs modifiées d’un coup ; toutes les cartes et le panneau suivent aussitôt. Elles font partie de la sauvegarde complète. Une conservation plus courte ou un historique plus petit retire aussitôt et définitivement des incidents résolus : avant d’enregistrer, le panneau dit combien partiraient et vous demande de confirmer ; le formulaire natif pose la même question une fois.

**Configuration → Affichage** active ou coupe les animations d’état pour toutes les cartes et le panneau : les points d’état pulsants (respiration lente s’il répond, clignotement en vérification, pulsation d’alerte s’il est absent, anneau s’il est injoignable, fondu lent en veille ou inconnu) et le compteur rouge des incidents. Le même interrupteur, **Animer les indicateurs d’état**, figure dans **Configurer → Affichage**. Les options `animations: false` ou `animate_status: false` d’une carte la gardent immobile, et la préférence de mouvement réduit de l’appareil arrête toute animation.

Les heures se lisent en 12 ou 24 heures comme le dit votre profil Home Assistant (**Profil → Format de l’heure**) : le panneau, les cartes, le Journal et les graphiques de qualité le suivent tous.

La recherche de **Configuration** trouve un réglage ou une source par ses mots et ouvre sa section. Aucune recherche du panneau ne tient compte des accents, des majuscules ni de la façon d’écrire Wi-Fi. Une section, ou un de ses blocs, dit à côté de son titre comment elle s’enregistre : **S’applique tout de suite** pour Découverte, Sources réseau, Agents, les alertes et les couleurs ; **Avec le bouton Enregistrer** pour les délais, les seuils et les fenêtres de déclaration ; les règles d’alerte s’enregistrent chacune dans sa fenêtre.

Le bouton **Maintenance** de la fiche d’un équipement, ou **Maintenance…** sur un incident, propose aussitôt une durée : 15 min, 1 h, 4 h, jusqu’au prochain 8 h (dans le fuseau horaire de votre profil Home Assistant) ou sans limite ; la fenêtre indique combien d’équipements placés en dessous sont couverts, et **Annuler** reste proposé dix secondes : une maintenance que l’équipement avait déjà revient avec sa propre fin. Dans **Administration → Appareils**, cochez un ou plusieurs appareils et utilisez **Maintenance…** ; **En pause** liste ce qui est suspendu et porte la maintenance de tout le réseau (voir [En pause](#la-liste-des-appareils)). La maintenance persiste après un rechargement et porte uniquement sur la supervision. Les interrupteurs Home Assistant de l’intégration commandent aussi cette maintenance.

Dans **Import et export YAML**, téléchargez un export privé. Fermée, la rubrique donne la date du dernier export, ou indique qu’aucun n’a été fait. La fusion associe les nœuds par UUID. Le remplacement prend la liste du fichier. Vérifiez l’aperçu avant de confirmer : il nomme chaque fiche que le document ajoute, modifie ou retire, avec les champs touchés. Un remplacement qui retire des fiches demande confirmation et propose **Exporter d’abord**. Une modification concurrente exige un nouvel aperçu. Pour revenir en arrière, **Télécharger l’arbre d’avant le dernier import**, puis réimportez-le en mode remplacement. Ce fichier n’est pas une sauvegarde de vos réglages : c’est **Sauvegarde des réglages**, plus bas, qui la fait. Les options WAN et les exclusions de découverte restent stockées séparément dans Home Assistant. Un document refusé dit pourquoi (YAML invalide, taille, identifiant en double, champ inconnu, référence manquante, boucle ou valeur invalide) et à quel endroit du document.

### Sources réseau

**Configuration → Sources réseau** contient tout ce que Centre réseau lit, dans les six groupes de la vue d’ensemble : **Qui est connecté**, **Adresses**, **Noms et fabricants**, **Accès Internet**, **Trafic et énergie** et **Appareils Home Assistant**. Un groupe est replié : il dit combien de ses sources sont actives et les nomme, et s’ouvre de lui-même quand l’une ne répond plus. Ouvert, il donne une ligne par source : son état, ce qu’elle apporte en ce moment, ou pourquoi elle ne répond plus ou n’apporte rien, son interrupteur, qui s’applique tout de suite, et pour une intégration le lien qui l’ouvre dans Home Assistant. Les agents et les écouteurs Wi-Fi y sont aussi, sans interrupteur : **Ouvrir les agents…** mène à leur section.

La recherche trouve une source par son nom ou par ce qu’elle dit, et trois choix gardent toutes les sources, celles **À vérifier** ou celles qui sont **Coupées**, chacun avec le nombre que la recherche trouve. Quand le choix masque des résultats, la page dit combien et les montre à la demande. Ce qui concerne un groupe se trouve à son pied :

- **Adresses** : la fréquence de relecture des adresses, et du balayage du réseau quand il est activé : toutes les 5 minutes par défaut, de 1 minute à un jour.
- **Noms et fabricants** : ce que les appareils annoncent d’eux-mêmes (Bonjour, UPnP, le fabricant d’après la MAC), puis ce que Centre réseau leur demande, à quelle fréquence et à partir de quelle heure, et **Interroger maintenant**.
- **Accès Internet** : **Accès Internet (WAN)** indique les capteurs lus ; **Modifier…** permet de choisir les entités de connectivité, de débit, de latence et de ligne ainsi que leur durée de validité. Le capteur de connectivité d’une intégration qui publie au changement (un modèle, MQTT, ESPHome, un service cloud) vaut tant qu’il est disponible, quel que soit son âge, comme pour un équipement : la durée de validité s’applique aux capteurs lus à intervalle régulier.
- **Qui est connecté** : les entités Wi-Fi de Home Assistant, lues quand vous les ouvrez.

### Seuils

[English](../user-guide.md#thresholds)

![Configuration, rubrique Seuils, avec une valeur modifiée en attente d’enregistrement](../screenshots/thresholds-fr.png)

Partout où Centre réseau qualifie une lecture de bonne, lente, ancienne ou instable, la limite est un seuil que vous pouvez changer. **Configuration → Seuils** les présente en quatre groupes, chacun avec son unité, sa plage autorisée et sa valeur par défaut. Une valeur que vous avez changée le dit, rappelle la valeur par défaut et propose **Rétablir** ; vos modifications attendent derrière une seule barre, **Annuler** ou **Enregistrer**. Un seuil s’applique dès la lecture suivante. En changer un ne crée ni incident ni alerte ; le Journal raconte seulement l’enregistrement, sous **Système**. Les seuils modifiés font partie de la sauvegarde complète. La rubrique n’existe que dans le panneau.

| Groupe | Seuil | Par défaut |
| --- | --- | --- |
| Qualité du lien | Signal Wi-Fi bon à partir de | −60 dBm |
| | Signal Wi-Fi faible en dessous de | −70 dBm |
| | Signal jugé ancien, et temps de réponse écarté, après | 15 min |
| | Temps de réponse rapide sous | 20 ms |
| | Temps de réponse lent au-delà de | 100 ms |
| | Radio chargée à partir d’un canal occupé à | 70 % |
| Changements Wi-Fi dans le Journal | Un changement est raconté après être resté stable | 10 min |
| | Lignes au plus par appareil et par jour | 12 |
| | Annonce groupée d’un routeur à partir de | 3 clients |
| | … qui changent dans un délai de | 2 min |
| | Appareil instable à partir de | 6 changements par jour |
| Qualité du réseau | Disponibilité en vert à partir de | 99 % |
| | Disponibilité en orange à partir de | 95 % |
| | Période comptée comme dégradée à partir de | 5 min |
| | Mesure de latence jugée échouée à partir de | 5 000 ms |
| | Dégradation récurrente : vue au moins | 3 jours |
| | … avec une latence multipliée par | 2 |
| | … et plus haute d’au moins | 30 ms |
| Adresses | Adresse manquante signalée après | 24 h |
| | Fiche ignorée proposée au retrait après | 30 jours |
| | Changement d’adresse d’ossature à revoir pendant | 7 jours |
| | Dernière borne connue gardée | 30 jours |
| | Liaison inconnue demandée après | 3 jours |
| | Appareil que plus rien ne signale oublié après | 365 jours |

Quatre paires gardent leur ordre, et la rubrique dit laquelle ne va pas : un bon signal au-dessus d’un signal faible, le temps de réponse rapide sous le temps lent, le temps de réponse lent sous la latence jugée échouée, la disponibilité en vert au-dessus de celle en orange. Les limites des sondes (balayage des adresses, DNS inverse et sondes d’identification) et les limites techniques restent fixes. Les valeurs que ce guide cite ailleurs sont ces valeurs par défaut.

Le dernier délai du tableau concerne les appareils vus une fois. Centre réseau se souvient de chacun, pour n’annoncer un appareil comme nouveau qu’une seule fois. Quand plus rien ne signale un appareil depuis ce délai (un an par défaut : ni Home Assistant, ni un routeur, ni un cache, ni une écoute Wi-Fi), il est oublié, comme le téléphone de passage d’un invité : revu ensuite, il est annoncé comme un nouvel appareil. Un appareil que quelque chose liste encore n’est jamais oublié, aussi longtemps qu’il reste absent.

## Notifications

**Configuration → Notifications** rassemble tout ce que Centre réseau envoie : qui est prévenu, quand et de quoi. Tout s’enregistre au fur et à mesure, sauf les règles. Les messages sont écrits dans la langue de Home Assistant (**Paramètres → Système → Général**) ; quand vous la changez, le message suivant la suit, tout comme le titre de la barre latérale et le nom de l’appareil **Centre réseau**, sans redémarrage. Un destinataire que vous renommez dans Home Assistant est suivi lui aussi.

![Réglages des notifications avec des destinataires de démonstration](../screenshots/alerts-fr.png)

### Ce qui est notifié

- **Un équipement important ne répond plus.** L’ossature (routeurs, switchs, bornes, et tout ce qui porte d’autres équipements) et les équipements marqués critiques, après 5 minutes. Le retour est signalé aussi, avec la durée de l’absence. **Voir les N** en donne la liste. Un équipement observé ne prévient jamais : supervisez-le d’abord. Un équipement déclaré à connexion intermittente non plus, sauf s’il manque une connexion attendue : son silence est normal. Une borne signalée ainsi l’est aussi quand elle [perd son câble](#une-borne-qui-a-perdu-son-câble), puis quand il est revenu.
- **Internet est coupé**, après 2 minutes : à la coupure si votre téléphone est encore joignable, et toujours au retour, avec la durée.
- **L’adresse IP d’un équipement de l’ossature change**, éteinte par défaut (voir [Adresses](#adresses--mac-ip-et-balayage)).
- **Un nouvel appareil est découvert**, éteint par défaut : une notification par découverte qui en trouve un, avec ce qu’on sait de lui (voir [Notifications de nouveaux appareils](inventaire-reseau.md#notifications-de-nouveaux-appareils)). Elle a **ses propres destinataires** : **Destinataires…** les ouvre sous la ligne, et les destinataires communs ne la reçoivent pas. Sans destinataire à elle, elle s’affiche dans Home Assistant.
- **Le résumé de la semaine**, éteint par défaut (voir [La semaine en une page](#la-semaine-en-une-page)).

Chacune a son interrupteur, les deux premières leur délai, de 1 à 1 440 minutes, et la dernière son jour et son heure. Une chose de plus est notifiée, sans réglage : un agent ou un écouteur Wi-Fi qui n’a pas la même version que l’intégration (voir [Agents](#agents)). Quand un routeur en entraîne d’autres dans sa panne, vous êtes prévenu pour le routeur, avec le nombre d’équipements derrière lui, pas pour chacun d’eux.

### Qui est prévenu, et quand

Sous **Destinataires**, choisissez une ou plusieurs entités de notification de Home Assistant : l’application d’un téléphone en crée une toute seule. **Sans destinataire, les alertes s’affichent seulement dans Home Assistant**, et **Administration → À faire** le rappelle tant que vous n’en avez pas choisi un ou sélectionné **Cela me convient**.

Pendant les **heures silencieuses**, rien n’est envoyé. À la fin, un seul message dit ce qui est encore en panne, et une coupure Internet terminée dans la nuit. Ce qui est revenu entre-temps se lit dans le Journal.

Les équipements qui s’arrêtent ensemble font **un seul message**, envoyé 30 secondes après la première alerte. Une absence terminée avant que vous ayez pu être prévenu fait un message, pas deux.

**Envoyer un essai** écrit à chaque destinataire, puis dit combien l’ont accepté et ce que chacun a répondu. « Accepté » veut dire que le service a pris le message, pas que le téléphone l’a affiché. Un essai n’apparaît nulle part ailleurs : si personne ne l’accepte, Home Assistant ne l’affiche pas à leur place. Le dernier envoi automatique a sa propre ligne, qu’un essai ne change jamais.

**Quand un destinataire est injoignable**, Home Assistant affiche l’alerte aussitôt, et Centre réseau réessaie après 1, 5 et 15 minutes, puis toutes les heures, pendant un jour. Le message dit alors qu’il est envoyé en retard. **Administration → À faire** nomme le destinataire, le nombre d’alertes qu’il n’a pas reçues et depuis quand. Un message envoyé à un téléphone pendant une coupure d’Internet peut se perdre sans que rien ne le dise : il est renvoyé au retour de l’accès.

### Pour les autres équipements

Une **règle** couvre un équipement, une étiquette ou une pièce de Home Assistant, ou tout un réseau, et l’emporte sur les réglages ci-dessus pour les équipements qu’elle couvre. Les règles sont listées dans l’ordre où elles s’appliquent : équipement, étiquette, pièce, puis réseau. Chaque ligne indique le délai d’absence, ce qui est signalé en plus, les heures silencieuses et le destinataire. Sélectionnez une règle pour la modifier ou la supprimer dans son formulaire ; **Ajouter une règle** demande d’abord ce qu’elle couvre. Une règle fixe le délai d’absence, les notifications de retour et de connexion et un récapitulatif quotidien facultatif, qui compte les transitions observées les jours où il y en a eu. Son destinataire et ses heures silencieuses sont facultatifs : laissés vides, les réglages communs s’appliquent. Une étiquette ou une pièce supprimée de Home Assistant garde sa règle, signalée comme supprimée, pour pouvoir l’effacer.

**L’absence d’un équipement important couvert par une règle sans délai d’absence n’est pas signalée** : c’est la règle qui décide. Sa fiche le dit.

### Le délai d’un seul équipement

Ouvrez la fiche d’un équipement et sélectionnez **Modifier**. **Alerte d’absence** se règle en minutes, d’une minute à 30 jours : 5 pour un NAS, 1 440 pour une tondeuse. Ce délai l’emporte sur toutes les règles. **0** éteint l’alerte d’absence de cet équipement, même s’il est important. Laissé vide, les règles s’appliquent, puis l’alerte des équipements importants. **Prévenir au retour en ligne** signale aussi le retour. Sans destinataire, ce sont les destinataires communs.

La fiche dit, sous **État → Alerte**, après combien de temps, qui et pourquoi cet équipement prévient, ou pourquoi il ne prévient pas, et propose, chacun avec ses mots :

- **Modifier le délai de cet équipement…**, **Donner son propre délai à cet équipement…** ou **Ajouter une alerte pour cet équipement…** : le formulaire de cet équipement, ouvert sur son délai. Rien d’autre ne change. Sous le champ, le formulaire dit ce que suit aujourd’hui un délai laissé vide.
- **Voir le réglage commun…** : les réglages des notifications, communs à tous les équipements importants, où chaque changement s’applique aussitôt.
- **Voir la règle…** : la règle qui décide, nommée dans la fiche (*règle Pièce · Bureau*). Le formulaire dit sur quoi porte la règle et pour combien d’équipements elle décide. **Modifier sa règle…** ouvre une règle écrite pour cet équipement seul.

Une règle neuve part du délai des équipements importants ; **0** veut dire aucune alerte d’absence pour ce qu’elle couvre.

Le délai débute à la première absence observée. Une tondeuse en veille suivie par Ping peut déclencher son alerte tout en restant neutre dans l’état du réseau. Une mesure inconnue, un retour, une maintenance ou une pause de la supervision interrompent le décompte. Chaque absence continue est signalée une fois. **Diagnostic** donne le début de l’absence, l’heure prévue de l’alerte et son déclenchement. Après un redémarrage, la durée déjà observée est conservée et le décompte reprend à la prochaine mesure valable ; le temps où Home Assistant était arrêté est exclu. Le Journal et l’historique de l’équipement gardent l’alerte et le retour.

### Quand Home Assistant ne peut plus enregistrer

Un disque plein ou protégé en écriture empêche Home Assistant d’enregistrer sans que rien ne le montre. Centre réseau écrit quelques octets toutes les cinq minutes pour le savoir : un bandeau au-dessus de chaque onglet, et une entrée dans Réparations, disent alors depuis quand. **Les alertes partent quand même.** Ce qui n’est plus gardé, ce sont vos réglages et l’historique : libérez de la place, et le bandeau disparaît tout seul.

## Qualité du réseau

Dans l’onglet **Qualité**, sélectionnez **24 h**, **7 jours** ou **30 jours**. L’en-tête rappelle la période affichée et l’heure de lecture du rapport ; une période lue il y a un instant se rouvre aussitôt. 24 h, ce sont les dernières 24 heures ; 7 et 30 jours sont des jours de calendrier, aujourd’hui compris, comme dans **Journal → Semaine** et dans l’onglet **Stabilité** d’une fiche.

- **Chiffres clés.** La disponibilité de l’accès Internet et du réseau local sur le temps observé, avec le nombre de coupures, leur durée totale et, pour le réseau local, le temps dégradé, compté comme disponible. Un pourcentage n’est jamais arrondi vers le haut : 100 % veut dire qu’aucune coupure n’a été enregistrée. Viennent ensuite la latence médiane et le trafic moyen de la période, chacun avec son nombre de mesures et une petite courbe. Sur 7 et 30 jours, les débits de trafic viennent des statistiques horaires de Home Assistant quand leur capteur en a, et leur nombre se lit en moyennes horaires.
- **Ce sur quoi reposent les chiffres.** Quand plus d’un centième de la période n’a pas été mesuré, le chiffre clé donne le temps d’observation à côté de son pourcentage : 100 % sur une heure, ce n’est pas 100 % sur une journée. Sans aucune mesure, c’est un tiret. Sinon, une phrase sous les chiffres donne le temps observé et, quand une seule plage est sans mesure, ses dates. Le temps sans mesure vient d’un arrêt ou d’un redémarrage de Home Assistant, ou d’un enregistrement incomplet de Recorder ; une exécution de Home Assistant interrompue brutalement compte jusqu’à son dernier état enregistré. Les pourcentages portent sur le temps observé, et la profondeur d’historique dépend de Recorder.
- **Disponibilité.** Une bande par réseau, une case par heure (sur 24 heures) ou par jour : verte quand le réseau a répondu tout du long, orange quand le réseau local a été dégradé cinq minutes ou plus, rouge quand une coupure y a commencé ou duré, hachurée de gris sans mesure enregistrée. Une case hachurée par-dessus sa couleur n’a été mesurée qu’en partie, avec ou sans coupure. Une dégradation plus courte laisse la case verte, avec un trait orange au pied ; sélectionnez la case pour lire sa durée.
- **Mesures.** Sous les bandes et sur les mêmes colonnes, la latence médiane et le trafic moyen en réception et en émission de chaque période ; la courbe en tirets est l’émission. Survolez ou touchez les courbes pour lire une période ; sur 7 ou 30 jours, zoomez à la molette ou en pinçant, ou utilisez le curseur placé dessous.
- **Période sélectionnée.** Sélectionnez une case, une colonne d’une courbe ou une coupure pour lire cette période à côté des graphiques : disponibilité, coupures, mesures et leur nombre. Elle est ombrée sur les courbes. **‹** et **›** passent à la période précédente et à la suivante ; pour lire ce qui s’est passé ce jour-là, ouvrez l’onglet **Journal** sur ce jour. Le rapport s’ouvre sur la période la plus récente qui a connu une coupure.
- **Coupures.** Les dix dernières coupures de chaque réseau, la plus récente en premier, avec leur début et leur durée. Choisissez un équipement dans **Comparer à un équipement** pour lire la qualité propre de cet équipement : un chiffre clé avec sa disponibilité sur la période, ses absences et leur durée totale (le temps en veille, en maintenance ou éteint exprès n’est pas compté, et il est donné à part), une bande à lui sous les deux réseaux, grise pour une période passée ainsi, et ce qu’il a fait pendant les coupures Internet, ou, sans coupure, qu’il n’y a rien à rapprocher ; **Diagnostic** ouvre alors sa fiche.
- **Dégradations récurrentes** liste les phénomènes décrits [plus bas](#dégradations-récurrentes-et-changements-dinfrastructure).
- **Lu à voix haute.** Sous chaque courbe, une phrase dit ce qu’elle montre : la latence médiane avec ses valeurs la plus basse et la plus haute et leurs dates, le nombre de mesures et la plus longue période sans mesure, ou le trafic moyen descendant et montant. Les lecteurs d’écran l’annoncent avec la courbe.
- **Sources** nomme l’entité derrière chaque mesure ; sélectionnez-en une pour l’ouvrir dans Home Assistant.

Les couleurs de la disponibilité, les cinq minutes d’une période dégradée et la latence en échec sont des [seuils](#seuils) que vous pouvez changer. Une latence de 5 secondes ou plus est traitée comme une mesure en échec (un test de débit arrivé à expiration, par exemple) : elle est exclue de la médiane, des courbes et des créneaux récurrents, et comptée comme écartée. La latence affichée est la médiane des mesures conservées, en millisecondes ; les débits de trafic sont des moyennes arithmétiques.

![Qualité du réseau avec un équipement de démonstration](../screenshots/network-quality-fr.png)

Le Diagnostic d’un équipement ouvre l’entité Home Assistant d’un service quand vous le sélectionnez. Les sources interrogeables proposent également un bouton d’actualisation.

## Dégradations récurrentes et changements d’infrastructure

Dans l’onglet **Qualité** (dans la carte à onglets, **Vue d’ensemble → Qualité du réseau**), sélectionnez **7 jours** ou **30 jours**. Un phénomène doit revenir sur trois dates distinctes dans la même tranche de quatre heures locales. Une dégradation du LAN ou une coupure du LAN ou d’Internet doit durer au moins une minute et avoir un début observé. Pour la latence, il faut au moins trois mesures dans la tranche et trois en dehors le même jour. La médiane doit au moins doubler et augmenter d’au moins 30 ms. Le bilan affiche les dates et le nombre de mesures ou d’épisodes. Les trois dates, le facteur et les 30 ms sont des [seuils](#seuils) ; un phénomène que seul un seuil modifié révèle est affiché sans nouvelle ligne dans le Journal.

À 08 h 05, la surveillance active examine les sept derniers jours. Une nouvelle récurrence apparaît dans le **Journal**. Pour consulter la passerelle IPv4 et le serveur DHCP actuels, ouvrez **Journal → Comparaison → Réseau de l’hôte**. Les données proviennent de la connexion active de l’hôte. Sans accès à NetworkManager ou au bail DHCP, la valeur correspondante est indisponible.

La première recherche établit la référence. Les suivantes consignent les changements de passerelle, de serveur DHCP, de MAC de passerelle observée par ARP, et les nouveaux BSSID signalés par des clients sur un SSID déclaré. Un nouveau BSSID peut être une autre radio de la même borne. Lorsque la découverte automatique est désactivée, seules les recherches manuelles alimentent ce suivi. NetworkManager, DHCP et ARP sont réglables dans **Sources réseau**.

## Journal

Dans **Journal**, utilisez les commandes de date pour parcourir les journées, revenir à **Aujourd’hui** ou actualiser. La journée s’ouvre sur ce qui était déjà en cours à minuit (une panne, une maintenance, un appareil éteint exprès), puis des tuiles comptent ses lignes par famille : **Pannes**, **Disponibilité**, **Internet**, **Interventions**, **Wi-Fi et adresses**, **Découverte**, **Tendances** et **Système** ; choisissez une tuile pour ne garder que ses lignes, cherchez dans la journée, ou choisissez l’un des appareils que nomme la journée pour ne garder que ses lignes. Chaque ligne indique l’heure, le sujet (un lien qui ouvre la fiche de l’équipement dans une fenêtre par-dessus le Journal), ce qui s’est passé et ses détails : sa durée, ce qu’il a touché d’autre et qui l’a signalé. Un fait donne une ligne : une panne nomme les appareils derrière elle, un départ et un retour le même jour forment une ligne avec la durée (« N’a pas répondu · pendant 10 min »), l’échec d’une source et son retour aussi, et les démarrages de Home Assistant une ligne **Système**. Une panne commencée un autre jour se termine par une ligne qui dit combien de temps elle a duré et ce qui l’a terminée : l’équipement répond de nouveau, ou une maintenance, une panne en amont ou un réglage l’a close. Un appareil trouvé par sa seule adresse porte le nom qu’il a aujourd’hui ; celui que l’inventaire ne connaît plus garde le nom enregistré, avec la mention **N’est plus dans l’inventaire**. La routine (les mises en veille d’un appareil qui dort volontairement, un appareil qui change souvent d’état) reste repliée sous **Afficher N lignes de routine**. Une journée sans panne dit combien d’équipements supervisés sont restés en ligne toute la journée, combien ont été en veille et si l’accès Internet est resté disponible. Une journée sans changement indique le dernier jour qui en compte, dans le mois précédent, et l’ouvre. Le Journal raconte aussi les changements faits à la main (un appareil ajouté à Centre réseau ou supprimé, déplacé, fusionné, son suivi, un import avec ce qu’il a ajouté, modifié et supprimé, une extinction exprès) et les changements Wi-Fi durables d’un client (bande, connexion ou borne indiquée par le routeur, après dix minutes stables) et, là où un [écouteur Wi-Fi](#écouteurs-wi-fi) les entend, une radio qui change de canal et un réseau dont la sécurité change. À partir de trois changements de borne ou de bande dans la journée, ceux d’un même appareil tiennent en une ligne (« A changé 20 fois de borne ou de bande »), et **Voir le détail** les donne un par un. Quand un routeur indique le même changement pour trois clients ou plus d’un coup, en général parce qu’il a redémarré ou changé ses propres réglages, le Journal le raconte comme un seul événement sous le routeur, avec un début, une progression et une fin : « Le routeur place d’un coup 21 appareils en Wi-Fi » (ou « sur 5 GHz » pour une bande, « sous Borne du hall » pour une borne), puis l’étiquette **En cours** et « 8 sur 21 encore indiqués ainsi » tant que cela dure, puis une ligne de fin, « Le routeur ne place plus ces appareils… », avec sa durée et ce que sont devenus les clients. Aucun de ces clients n’a sa propre ligne, et un client qui revient à ce qu’il tenait avant n’est jamais raconté, quel que soit le temps que cela a pris ; celui qui finit ailleurs est raconté à partir de la valeur qu’il tenait réellement avant. Un client éteint ou retiré ne retient pas la fin. Les appareils qu’une même découverte trouve ensemble partagent une ligne qui les compte et les nomme. Un changement fait par un administrateur porte la marque **Action** après son sujet. Sur téléphone, la journée tient sur une ligne, puis viennent la recherche, **Filtres** et l’actualisation : les tuiles des familles et le choix de l’appareil se replient derrière **Filtres**, qui compte les filtres actifs, et une ligne en dessous les nomme, compte les lignes affichées et propose **Tout afficher**. La famille **Système** raconte aussi chaque enregistrement de réglages, sur une ligne qui nomme le réglage, ou la rubrique de Configuration quand un enregistrement en change plusieurs, avec chaque valeur avant et après, ou ce qu’une liste a gagné et perdu, et la provenance du changement : le panneau, les options de l’intégration ou un interrupteur de Home Assistant ; une découverte lancée à la main, avec les appareils lus et trouvés ; et un passage de découverte ou de lecture des adresses en échec, avec l’étape qui a échoué. Les passages automatiques (découverte automatique, lecture des adresses et son balayage, sondes d’identification et DNS inverse) tiennent sur une ligne de routine par mécanisme et par jour, marquée **jour**, qui compte les passages et résume ce qu’ils ont trouvé. Ce que chaque client tenait en dernier, et une annonce groupée encore en cours, survivent à un redémarrage de Home Assistant.

## La semaine en une page

[English](../user-guide.md#the-week-in-a-page)

![Les sept derniers jours en une page](../screenshots/week-fr.png)

Dans **Journal**, le bouton **Semaine** résume les sept derniers jours, aujourd’hui compris :

- **Une phrase et cinq chiffres** : coupures Internet, pannes, courtes absences, appareils découverts, latence médiane.
- **À regarder** : seulement ce qui est encore vrai. Un équipement qui ne répond pas, une source en panne, une latence qui monte aux mêmes heures, un équipement qui change souvent d’état, une radio Wi-Fi qui change sans cesse de canal (avec le nombre de fois, les canaux et les jours), un signal faible, des conseils ou de nouveaux appareils qui vous attendent. Ce qui est terminé n’y figure pas.
- **Ce qui a changé** : équipements ajoutés ou supprimés, une radio qui a changé de canal (avec tous les canaux par où elle est passée), un réseau protégé autrement, une adresse de l’ossature, les réglages enregistrés.
- **Pannes de la semaine**, quand il y en a eu, avec leur durée.

Un équipement ouvre sa fiche par-dessus la page. Rien n’est mesuré ni enregistré pour cette page : elle lit ce que le Journal et le rapport de qualité savent déjà, aussi longtemps que Home Assistant garde son historique (dix jours par défaut).

**Le recevoir chaque semaine.** Sous le résumé, ou dans **Configuration → Notifications**, activez **Recevoir ce résumé** et choisissez le jour et l’heure. Il part vers les [destinataires des alertes](#qui-est-prévenu-et-quand), après leurs heures silencieuses, ou reste dans Home Assistant si vous n’en avez choisi aucun. Il est éteint tant que vous ne l’activez pas, et **une semaine sans rien à signaler n’envoie rien** : aucune panne, aucune coupure Internet, rien à regarder.

## Diagnostic et historique d’un équipement

Ouvrez l’onglet **Réseau**, sélectionnez un équipement et choisissez l’onglet **Diagnostic** de sa fiche. Il présente son état effectif, le motif et le dernier signe de vie disponibles, l’état de ses équipements en amont, les incidents actifs qui le concernent et les résultats de ses services. Le chemin commence au parent immédiat et remonte vers le routeur. Un service peut tomber alors que l’équipement répond toujours.

L’onglet **Dernières 24 h** consulte Recorder quand il s’affiche pour la première fois. Il donne les lignes que l’onglet **Journal** donnerait pour cet équipement sur les dernières 24 heures, de la plus récente à la plus ancienne : ses changements d’état et ses changements réseau, les lignes du réseau (Internet, maintenance de tout le réseau, démarrages de Home Assistant) et ce qui était déjà en cours 24 heures plus tôt. La durée d’un état terminé apparaît lorsque ses deux bornes sont connues. Un état « Inconnu » indique une période sans certitude sur l’équipement. La rétention de Recorder, ses exclusions et les entités désactivées limitent la couverture. Refermez puis rouvrez la fiche pour actualiser les données. La consultation utilise l’historique natif et ne lance aucune sonde.

![Diagnostic d’un équipement et historique Recorder](../screenshots/equipment-diagnostic-fr.png)

## Les 30 derniers jours d’un équipement

[English](../user-guide.md#the-last-30-days-of-an-equipment)

![Les 30 derniers jours d’un client dans sa fiche](../screenshots/equipment-life-fr.png)

L’onglet **Stabilité** d’une fiche dit si un équipement est stable. Choisissez la période sur sa première ligne, **7 jours** ou **30 jours**. Une période se compte en jours de calendrier, aujourd’hui compris : sept jours, ce sont aujourd’hui et les six jours d’avant, et l’onglet montre donc sept cases.

- **Deux chiffres** : la part du temps mesuré où il était en ligne, et ses coupures, avec le temps sur lequel elles ont été comptées quand une partie de la période n’a pas été mesurée.
- **Jour par jour** : une case par jour, rouge après une coupure, grise quand il a été en veille, en maintenance ou éteint exprès toute la journée. Un jour hachuré n’a été mesuré qu’en partie, parce que Home Assistant était arrêté par exemple : ce temps n’est jamais compté comme une coupure, et un jour rouge peut être hachuré aussi.
- **Ses bornes** : où il a passé son temps, et combien de fois il est passé de l’une à l’autre.
- **Signal Wi-Fi** : sa moyenne et sa valeur la plus basse, jour par jour, quand l’équipement a son propre capteur de signal dans Home Assistant.
- **À retenir** : ses coupures, ses déplacements, ce que vous avez changé, avec leurs dates.

**La présence d’une personne n’est jamais racontée.** Pour un téléphone ou une montre lié à une personne de Home Assistant, ou qui donne une position, l’onglet résume ses bornes et son signal sur toute la période, sans jour, sans heure, sans départ ni retour. Un équipement seulement observé n’en a pas non plus : supervisez-le pour suivre ses coupures. Ce que font les radios d’une borne observée reste raconté, comme un changement de canal : cela ne dit rien de personne.

Rien n’est enregistré pour cet onglet. Home Assistant garde dix jours d’historique par défaut : l’onglet le dit alors et commence là. Pour en garder plus, réglez `purge_keep_days` dans [Recorder](https://www.home-assistant.io/integrations/recorder/#purge_keep_days).

## Diagnostic à la demande et identification assistée

Ouvrez **Réseau → équipement → Diagnostic → Lancer le diagnostic**. Home Assistant Core envoie un écho ICMP à l’équipement et au routeur configurés, résout `www.home-assistant.io` puis vérifie la connexion TLS sur le port 443. Un équipement peut ignorer ICMP alors que ses services répondent. Une IP absente ou une source Ping désactivée rend le contrôle local indisponible. Les tests se lancent à la demande. Les contrôles DNS et TLS sont le seul endroit où Centre réseau sort du réseau local : ils contactent le serveur public `www.home-assistant.io` sans lui transmettre d’information sur le réseau. Toutes les autres fonctions restent sur le réseau local.

Ouvrez un appareil d’**Administration → Appareils**, puis **Identité et rattachement**. Choisissez un type, un fabricant ou un modèle proposé, ou saisissez votre valeur. Chaque suggestion indique sa source. Enregistrez votre choix ou effacez le champ et enregistrez pour retirer la correction. Votre saisie reste en place pendant que le réseau continue de bouger ; si quelqu’un a enregistré une autre description entre-temps, elle s’affiche et vous enregistrez de nouveau. Cette action modifie la description dans l’inventaire et laisse les rapprochements à votre décision.

## Découverte réseau dans les détails d’un équipement

Ouvrez la fiche d’un équipement, puis **Diagnostic → Détails techniques**. **mDNS / DNS-SD** indique les services et ports annoncés pour son IP configurée (par exemple, une imprimante avec `_ipp._tcp`). **SSDP / UPnP** indique les types d’appareils annoncés, par exemple un serveur multimédia. Ces deux sources utilisent la découverte Home Assistant lorsqu’elle est activée et demandent une IP configurée unique. **Fabricant de l’interface réseau (OUI)** utilise la base locale aiooui pour les adresses MAC attribuées mondialement. La disponibilité, la bande Wi-Fi et la borne de connexion conservent leurs propres sources.

## Cycle de vie des sources

[English](../user-guide.md#source-lifecycle)

Centre réseau suit l’identité de chaque source enregistrée dans Home Assistant. Renommer une entité met à jour ses associations. La supprimer la retire de tous les équipements, des listes de sondes et des options WAN qui la lisent. Quand une entité la remplace à coup sûr, par exemple après le retrait puis la réinstallation d’une intégration, la fiche lit la nouvelle et le Journal le dit. Sinon, **Administration → À faire** liste ce que la fiche a perdu, et le Centre réseau le lui rend de lui-même si l’entité revient dans les 30 jours, sauf si vous avez sélectionné **J’ai compris** entre-temps. Une entité désactivée, indisponible ou en veille conserve son association. Au démarrage, l’intégration vérifie aussi les changements survenus pendant son arrêt. Une source manuelle sans identité de registre ni trace de suppression reste vérifiable dans Réparations. Supprimer un appareil, une pièce ou une étiquette externe retire ses associations connues. Les équipements de l’arbre et l’historique des incidents suivent leur propre cycle de vie. Les sauvegardes historiques conservent leur contenu, et la confirmation d’une restauration nomme ce qui n’est plus là.

## Envoi et reprise

Le Journal distingue les changements simultanés. L’aperçu de fusion indique les règles d’alerte concernées pour l’équipement et le réseau. Si elles diffèrent, choisissez la règle à conserver. Quand un redémarrage laisse un envoi incertain, Home Assistant affiche aussi l’alerte. Le bilan quotidien rattrape une exécution manquée au démarrage et réessaie après une erreur temporaire.

La découverte enregistre ensemble les nouvelles observations et les alertes activées. Après une interruption, Home Assistant reprend les envois en attente. Chaque événement de découverte porte un identifiant stable `change_id` qui permet aux automatisations d’ignorer une répétition. Si une notification externe a pu être remise, la reprise utilise une notification locale. Le bilan quotidien reprend aussi les entrées du Journal en attente.

## Diagnostic

[English](../user-guide.md#troubleshooting)

Si la supervision est temporairement indisponible, une carte ouverte réessaie automatiquement avec un délai maximal de 30 secondes. Après un rechargement de l’intégration, les cartes et le panneau ouverts se réabonnent d’eux-mêmes. Si une lecture inattendue interrompt le rafraîchissement de la supervision, le dernier état est conservé, l’intégration réessaie toutes les 5 secondes et **Réparations** indique la classe d’erreur et l’emplacement dans le code jusqu’au prochain rafraîchissement réussi. Des données de maintenance abîmées sont ignorées avec un avertissement au lieu de bloquer le démarrage. Si le journal des incidents contient des entrées illisibles, l’intégration conserve une copie de récupération locale et privée avant de restaurer les entrées valides. Un avertissement indique le nombre d’entrées ou de sections rejetées.

| Symptôme | Vérification |
| --- | --- |
| Type de carte indisponible | Vérifiez que l’intégration charge sur la version Core testée, puis actualisez le navigateur. |
| Réseau indisponible | Vérifiez le chargement de l’intégration et les droits administrateur du compte. |
| Source introuvable | **Paramètres → Système → Réparations** signale les références manquantes depuis 30 secondes. Choisissez l’équipement concerné ou **WAN** dans le signalement pour ouvrir directement ses réglages. |
| Associations à vérifier | **Réparations** signale les appareils associés en double, les capteurs de connectivité partagés et les appareils avec plusieurs sources possibles. Sélectionnez l’équipement concerné pour ouvrir ses réglages et corriger l’association. |
| Mesure WAN absente | Contrôlez l’état, l’unité et la validité de l’entité WAN. |
| Appareil absent de la découverte | Vérifiez que son entrée au registre est active et contient une adresse MAC réseau ou un tracker enregistré. Vérifiez s’il est déjà associé ou masqué. |

Pour activer les traces, ajoutez la ligne de l’intégration sous `logs` dans la configuration de journalisation Home Assistant :

```yaml
logger:
  logs:
    custom_components.ha_network_center: debug
```

Pour le frontend, affichez le niveau détaillé dans la console du navigateur et filtrez sur `[ha_network_center]`. Partagez des diagnostics expurgés ou des données de démonstration.

## API WebSocket

[English](../user-guide.md#websocket-api)

L’API WebSocket `ha_network_center/`, réservée aux administrateurs, couvre les instantanés et les abonnements, le détail d’un équipement, l’historique des incidents, l’inventaire et ses décisions, le placement des clients, les déclarations (radios, ports de switch, plages d’adresses), les seuils et les autres réglages, l’aperçu, l’import et l’export YAML, la maintenance, les journées du Journal et le rapport de qualité. La [spécification](../../SPECIFICATION.md#api-privacy-localization-and-operations) (en anglais) nomme les modules qui portent leurs schémas. Le schéma d’instantané actuel est la version 1.
