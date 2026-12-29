# Inventaire réseau

[English](../network-inventory.md) · [Guide utilisateur](user-guide.md) · [Référence YAML](arbre-yaml.md)

Ouvrez **Centre réseau → Administration → Appareils** avec un compte administrateur : l’inventaire est la liste des appareils de cette section. L’ouvrir permet de consulter les sources disponibles. **Lancer une découverte** lance une détection manuelle. Sélectionnez un équipement pour examiner ses adresses, ses sources et ses trackers avant de prendre une décision.

Les ponts logiciels HomeKit et les appareils signalés uniquement par GPS sont masqués par défaut. Cochez **Afficher les ponts HomeKit et les trackers GPS seuls** pour les inclure. Les équipements configurés restent visibles. Lorsque toutes les MAC signalées correspondent à un seul équipement configuré, ouvrez **Également signalé par** sur sa fiche pour retrouver les noms, intégrations, adresses et trackers associés. Un nouvel appareil signalé par plusieurs intégrations apparaît une seule fois, avec toutes ses sources, et une réponse vaut pour tous ses signalements. Les fiches dont les adresses se recoupent sans désigner un seul appareil sont regroupées par MAC et restent sélectionnables individuellement. Cette présentation préserve le registre Home Assistant.

La liste a trois états, chacun avec son compte : **À trier**, **Configurés** et **Ignorés**, et chaque appareil est dans l’un d’eux. Elle liste des appareils et rien d’autre : les incohérences réseau se traitent depuis **Administration → À faire**, et ce qui a changé entre deux jours est la vue **Comparaison** du **Journal**. **À trier** regroupe ce qui attend votre réponse : les rapprochements qui demandent une décision, chacun avec sa question, puis les nouveaux appareils, qui peuvent être cochés et [réglés ensemble](user-guide.md#la-liste-des-appareils). Un signalement qui partage une MAC avec un seul équipement possible ne demande rien : il est accepté d’office et apparaît sous cet équipement, où **Dissocier** le refuse et le renvoie dans la liste. Une nouvelle adresse à un ou deux pas de celle d’une passerelle, d’un routeur, d’un switch ou d’une borne configurés, ou qui se termine comme un BSSID que l’une de ses radios déclare (mêmes cinq derniers octets), attend dans **À trier** avec sa propre question, comme seconde interface probable : **La rattacher** la joint à cet équipement, et l’ajouter comme appareil distinct répond que ce n’en est pas une. Une adresse privée, fabriquée par l’appareil, ne propose rien.

Dans **Également signalé par**, validez le rapprochement pour le conserver sur cette fiche, ou refusez-le pour retrouver le signalement comme candidat distinct dans l’inventaire. Le refus seul ne crée aucun équipement. Choisissez de créer une fiche et enregistrez la politique **Superviser** ou **Observer** pour créer un équipement séparé. Vous pouvez annuler le refus avant cette création.

![Station météo de démonstration découverte par DHCP et ARP](../screenshots/inventory-fr.png)

## Découverte et supervision

**Configuration** contient neuf interrupteurs indépendants, chacun avec son sujet, qui s’appliquent tout de suite : **Supervision du réseau** dans **Supervision** ; **Découverte automatique** et **Événements de découverte** dans **Découverte** ; **Notifications de nouveaux équipements** dans **Notifications** ; **Balayage des adresses**, **Noms par DNS inverse**, **Noms mDNS**, **Noms NetBIOS** et **Identification SNMP** dans **Sources réseau**. Les sondes, le balayage des adresses, le DNS inverse et les trois sondes d’identification, sont désactivées par défaut ; le guide explique [ce qu’elles font et ne font pas](user-guide.md#adresses--mac-ip-et-balayage). Dans **Supervision**, les délais et la conservation des incidents modifiés attendent dans une barre : **Enregistrer** les applique d’un coup. Dans la liste des rubriques, chacune résume ses valeurs en vigueur, par exemple le délai avant incident ou les destinataires.

La notification des nouveaux appareils se règle avec tout ce qui est envoyé, dans **Configuration → [Notifications](user-guide.md#notifications)** : la ligne **Un nouvel appareil est découvert** porte son interrupteur, et **Destinataires…** ouvre sous elle ses propres destinataires, que vous pouvez préparer même lorsque la notification est désactivée. Les destinataires choisis apparaissent en pastilles ; retirez-en un avec sa ×, et ajoutez-en un depuis **Ajouter un destinataire**, qui liste les autres entités `notify.*`. Ces destinataires reçoivent les notifications de nouveaux appareils, que les destinataires communs de la section ne reçoivent pas. Une liste vide utilise les notifications persistantes de Home Assistant lorsque les notifications sont activées.

**Configuration → Découverte** rappelle sur une ligne si cette notification est activée et à qui elle va, avec **Régler dans Notifications**, qui ouvre cette section. Sous **Périmètre de découverte**, **Réseaux de conteneurs** inclut les appareils des réseaux internes de conteneurs dans les prochaines recherches. Dans l’inventaire, **Régler la découverte…** ouvre ces réglages dans une fenêtre par-dessus l’inventaire, sans lancer de recherche et sans quitter l’onglet ; de là, **Régler dans Notifications** ouvre les notifications à la place de cette fenêtre, toujours par-dessus l’inventaire.

![Configuration → Supervision, avec l’interrupteur qui surveille le réseau](../screenshots/network-controls-fr.png)
![Découverte, rappel de la notification et périmètre de la recherche](../screenshots/discovery-settings-fr.png)

Dans **Paramètres → Appareils et services → Centre réseau → Configurer → Inventaire réseau**, le formulaire porte les quatre réglages ci-dessous. Chacun d’eux, comme chacune des neuf commandes de **Configuration**, a aussi un interrupteur Home Assistant utilisable dans un tableau de bord ou une automatisation.

| Réglage | Valeur initiale | Effet |
| --- | --- | --- |
| Découverte automatique | Désactivée | Observe les sources au démarrage puis toutes les cinq minutes, même si le panneau est fermé. La recherche manuelle reste disponible. |
| Événements de découverte | Désactivés | Publie `ha_network_center_device_discovered` pour un nouveau candidat et `ha_network_center_source_discovered` pour une nouvelle remontée d’un équipement configuré. Les événements contiennent `entry_id`, `key`, `name` et `sources`. Pour une nouvelle source, `node_id` identifie aussi le nœud de topologie concerné. |
| Notifications de nouveaux équipements | Désactivées | Regroupe les nouveaux équipements d’une recherche en un message qui dit ce que l’on sait d’eux : voir [Notifications de nouveaux appareils](#notifications-de-nouveaux-appareils). Sélectionnez des entités de notification pour choisir les destinataires. Sans destinataire, le message apparaît dans les notifications de Home Assistant. |
| Supervision du réseau | Activée | Suspend ou reprend l’évaluation et les incidents. Les sondes externes restent indépendantes. Le bandeau indique la suspension et son heure. |

La première recherche établit une référence silencieuse. Les recherches ultérieures reconnaissent les identifiants du registre et les MAC déjà vus, y compris après un redémarrage. Un changement d’adresse IP seul ou le retour d’un appareil connu n’est pas un nouvel appareil. Une identité ambiguë reste à examiner. La recherche indique son dernier passage, le nombre de changements et le prochain passage automatique programmé. L’ajout et la supervision d’un équipement restent des décisions explicites.

### Notifications de nouveaux appareils

Un appareil trouvé par une recherche donne une notification ; plusieurs appareils trouvés par la même recherche en donnent une seule. Elle dit ce que vos sources savent à cet instant, dans la langue de Home Assistant ; ce que personne ne sait n’y figure pas.

```text
Nouvel appareil : prise-salon
Fabricant : Exemple
Wi-Fi 2,4 GHz · Borne Entrée · réseau Demo-IoT
IP 192.0.2.47 · MAC 00:00:5E:00:53:47
Nom annoncé par l’appareil (mDNS)
Vu pour la première fois à 15:16
```

| Ligne | D’où elle vient |
| --- | --- |
| Nom, dans le titre | Le nom donné dans Home Assistant, sinon celui que l’appareil annonce à une sonde, sinon son nom d’hôte, son fabricant ou son adresse MAC |
| Fabricant et modèle | Le registre de Home Assistant, un routeur, SNMP, sinon le fabricant du préfixe de l’adresse MAC |
| Wi-Fi, borne, réseau | Le routeur qui liste l’appareil, complété par l’[écouteur Wi-Fi](user-guide.md#écouteurs-wi-fi) si vous en avez un. Un câble n’est pas annoncé : un routeur dit aussi « filaire » des clients Wi-Fi d’une borne extérieure à son maillage |
| Sans doute une interface de… | Une adresse MAC voisine de celle d’un routeur, d’un switch ou d’une borne que vous avez configurés |
| Adresse MAC privée | L’adresse a été choisie par l’appareil, comme le font les téléphones : c’est peut-être un appareil que vous connaissez déjà |
| Probablement …, déjà connu | L’appareil porte le nom d’un de vos équipements, que rien ne voit en ce moment (voir [Un téléphone qui change d’adresse MAC](#un-téléphone-qui-change-dadresse-mac)) |

**Plus il y a de mécanismes de découverte activés, plus elle en dit.** Avec la sonde mDNS, NetBIOS ou SNMP activée (**Configuration → Sources réseau → Noms et fabricants**), le nouvel appareil est interrogé tout de suite et la notification attend sa réponse 10 secondes au plus. Un appareil qui ne répond pas est annoncé avec ce que l’on sait. Aucune sonde n’est activée pour une notification.

Plusieurs appareils prennent une ligne chacun, dix au plus, suivies du nombre des autres.

**Ce qui sort de chez vous.** Le message entier, adresses IP et MAC et nom de votre réseau Wi-Fi compris, part vers chaque destinataire que vous choisissez. Une boîte de courriel, un service de notification ou un serveur ntfy hors de chez vous le reçoit donc aussi : choisissez des destinataires à qui vous le laisseriez lire. Sans destinataire, le message reste dans Home Assistant.

**Voir la fiche.** Sur un téléphone avec l’application Home Assistant, toucher la notification ouvre la fiche de l’appareil dans l’inventaire, tout comme son bouton **Voir la fiche**. La notification de Home Assistant porte le même lien. Si vous avez ajouté l’appareil entre-temps, le lien ouvre la fiche de son équipement ; si l’inventaire ne le contient plus, le panneau le dit. Un message sur plusieurs appareils ouvre les appareils à trier. Une fenêtre dont les changements ne sont pas enregistrés reste ouverte et vous prévient : ouvrez de nouveau le lien pour continuer sans enregistrer. Les autres destinataires (courriel, fichier, ntfy…) reçoivent le texte. Le panneau est réservé aux administrateurs : sur le téléphone d’un autre utilisateur, la page ne s’ouvre pas. Si deux téléphones portent le même nom dans Home Assistant, ils reçoivent le texte sans le bouton.

### Historique par équipement dans Home Assistant

Dans **Historique**, sélectionnez le tracker de présence ou le capteur de connectivité existant. Si l’équipement n’a pas de tracker, vous pouvez activer celui proposé par Centre réseau. L’intégration expose aussi son état de supervision. Recorder conserve les changements selon vos exclusions et votre durée de rétention. Les capteurs template sont utiles pour vos propres synthèses. La découverte conserve séparément les identités déjà vues et le bilan de la dernière recherche, pour qu’une purge de Recorder ne déclenche pas de nouvelles alertes.

## D’où viennent les équipements ?

| Source | Ce que vous pouvez retrouver | Limite |
| --- | --- | --- |
| Registre Home Assistant | Appareils activés avec une MAC réseau, un tracker enregistré, ainsi que les appareils déjà associés | Les fiches produites par Centre réseau sont exclues de sa propre découverte. |
| Découverte DHCP de Home Assistant | Nom d’hôte, IPv4 et MAC connus de Core, même sans fiche HA | Une entrée du cache peut subsister après le départ du client. |
| Traceurs de clients du routeur | L’adresse IPv4 et le nom d’hôte qu’une intégration de routeur donne pour chaque client, lus dans les attributs du traceur | L’adresse d’un client présent est une lecture du réseau ; la dernière adresse d’un client absent est gardée comme sa dernière connue. |
| L’appareil lui-même | L’adresse IPv4 qu’un appareil indique dans l’un de ses capteurs Home Assistant, l’hôte que surveille une sonde ping Uptime Kuma, l’adresse de la page de configuration de l’appareil | Utilisées seulement tant qu’aucune lecture du réseau ne donne d’adresse, dans cet ordre. Adresses privées uniquement. |
| Table de voisinage IPv4 locale (ARP) | Correspondances Ethernet résolues visibles depuis le système Linux de Core, y compris les équipements sans nom | Lecture sans émission de paquets. Avec le balayage des adresses, facultatif, Home Assistant résout d’abord chaque adresse de ses propres réseaux privés, pour que la table contienne aussi les équipements avec lesquels il n’a jamais échangé. Un conteneur peut ne voir que son réseau virtuel. Une entrée peut persister après déconnexion. |
| [Écouteur Wi-Fi](user-guide.md#écouteurs-wi-fi), quand il y en a un | Un client qu’il entend échanger des trames avec un BSSID déclaré : il rejoint l’appareil de son adresse MAC, ou arrive dans **À trier** | Optionnel. Un écouteur entend un canal à la fois, dans sa propre portée, et seulement les BSSID que vous avez déclarés. |
| Topologie enregistrée | Équipements créés, associés ou ignorés | La décision reste consultable après disparition de la source. Les suggestions encore à examiner dépendent des sources disponibles lors de l’actualisation. |

Pour couvrir un autre segment, vous pouvez exploiter les trackers enregistrés par une intégration telle que Nmap Tracker, configurée pour ce réseau ; un tracker rattaché à un équipement configuré compte aussi pour sa présence (voir le guide). mDNS, SSDP et OUI enrichissent séparément les fiches. Pour déterminer la borne et la bande d’un client, il faut une observation Wi-Fi.

Un tracker de routeur ou une sonde Ping déjà configurés regroupent leur appareil Home Assistant dédié sous la fiche de topologie existante. Les sources partagées restent distinctes. Le nom ou l’adresse IP seuls ne suffisent pas à établir une association. Les voisins ARP des interfaces de conteneurs Supervisor et Docker sont masqués par défaut. Pour les inclure, ouvrez les options de l’intégration et choisissez **Inventaire réseau**.

## Décider du traitement

1. Sélectionnez l’équipement. Examinez sa MAC, les sources et les trackers proposés. Un nom ou une IP identique ne suffit pas pour fusionner des fiches. Si plusieurs équipements revendiquent une MAC, vérifiez leur identité dans HA.
2. Pour un nouvel appareil, choisissez **L’ajouter au réseau**, ou **C’est un équipement déjà configuré** et l’équipement concerné. Celui-ci garde son identité, sa place dans l’arbre et ses réglages, et reçoit les adresses de l’appareil : une station météo déjà placée dans la topologie peut ainsi recevoir sa source réseau.
3. Choisissez son suivi et les entités souhaitées, puis validez avec le bouton de la fenêtre (**Ajouter**, **Associer**, ou **Enregistrer** pour un équipement configuré). Si les données ont changé pendant l’édition, la fenêtre le dit : vérifiez de nouveau le choix.

| Politique | Effet |
| --- | --- |
| À trier | Simple suggestion. Consulter la liste ne crée ni entité ni alerte. |
| Superviser | Inclut l’équipement dans la supervision. Une source de connectivité exploitable reste nécessaire pour détecter les défaillances. Un équipement déjà critique conserve cette importance. |
| Observer uniquement | Conserve l’équipement dans la topologie avec les mesures disponibles. Son absence est exclue des incidents propres à cet équipement et du nombre de dispositifs supervisés. |
| Ignorer | Conserve le choix dans l’inventaire et retire l’équipement de la topologie active avec ses entités Centre réseau. Pour un équipement utilisé comme parent, routeur ou observateur, réaffectez d’abord ces références. |

Vous pouvez rouvrir l’équipement et changer sa politique. Lorsque deux MAC revendiquent la même IP, l’inventaire ne recopie pas automatiquement cette adresse dans une nouvelle fiche.

### Un téléphone qui change d’adresse MAC

Les téléphones, tablettes et ordinateurs récents inventent leur adresse MAC et en changent de temps en temps. Ils passent alors pour de nouveaux appareils. Quand un nouvel appareil a une adresse inventée et le nom d’un seul de vos équipements, que rien ne voit en ce moment, Centre réseau pense que c’est lui : il le dit dans la notification, et l’appareil, sous **À trier**, demande **Est-ce … ?**

![Question sur un nouvel appareil probablement déjà connu](../screenshots/known-device-fr.png)

- **Oui, c’est lui** : sa fiche prend la nouvelle adresse MAC et laisse l’ancienne. Son nom, ses réglages et son historique restent.
- **Non, c’est un autre appareil** : il reste parmi les nouveaux, et la question n’est plus posée pour ces deux-là.
- **Plus tard** laisse la question dans la liste.

Rien n’est décidé à votre place : deux téléphones peuvent porter le même nom. Vus en même temps, ce sont deux appareils et rien n’est demandé. Un équipement est reconnu à son nom, ou au dernier nom d’hôte qu’une source ou une sonde a donné pour lui ; un nom qui ne dit rien, comme « android », ne suffit pas.

Quand un équipement porte plusieurs adresses MAC, sa fiche montre celle que rien n’a vue depuis un mois comme **Ancienne adresse MAC**, avec **Retirer cette adresse**. Un appareil qui la montre de nouveau plus tard repasse par la découverte.

## Quelles entités créer ?

La connectivité, le statut et la maintenance existent déjà pour chaque nœud actif. Trois entités complémentaires peuvent être activées séparément.

| Choix | Provenance et comportement |
| --- | --- |
| Présence réseau | Tracker de connexion. Une mesure positive et récente de joignabilité de l’hôte ou un BSSID client correspondant à une borne connue peut établir la présence. Un cache DHCP/ARP, un service disponible ou un ping en échec ne suffisent pas. L’état reste alors inconnu. Un tracker enregistré apparaît dans la fiche et empêche la création d’un doublon. |
| Bande Wi-Fi | Bande en GHz fournie par le tracker réseau ou déduite d’une observation radio récente associée à une bande configurée. |
| Borne observée | Nom de la borne identifiée par la source Wi-Fi ou le routeur. Un parent estimé ou un câble Ethernet déclaré ne renseigne pas ce capteur. |

La bande Wi-Fi et la borne observée sont proposées aux équipements qui peuvent être en Wi-Fi : ni à un switch, ni derrière une liaison déclarée filaire, sauf si une source voit l’équipement en Wi-Fi. Une de ces entités déjà publiée pour un équipement filaire garde son interrupteur, pour que vous puissiez la retirer.

Pour superviser un équipement découvert uniquement par ARP, ouvrez **Paramètres → Appareils et services → Centre réseau → Configurer → Équipements → Modifier un équipement** et choisissez une source adaptée, par exemple un capteur de connectivité Ping. Pour un équipement qui dort normalement, choisissez l’observation seule ou configurez son délai de pointage. La surveillance d’un service particulier peut être confiée à Uptime Kuma.

## Dépannage

| Symptôme | Vérification |
| --- | --- |
| Équipement introuvable | Actualisez après une communication locale. Vérifiez le cache DHCP et les trackers disponibles. Pour un autre VLAN, utilisez une source capable d’observer ce segment. |
| Tracker existant sans valeur | Ouvrez l’entité HA et vérifiez son activation et la date du dernier relevé. Un tracker désactivé reste listé afin d’éviter la création d’un doublon. |
| Présence inconnue | Vérifiez la fraîcheur de la source et ce qu’elle mesure. Une panne de service ou une entrée ARP ne permet pas de déclarer une personne absente. |
| Impossible d’ignorer un équipement | Vérifiez ses enfants, son rôle de routeur déclarant et la sélection de l’observateur. |
| Borne ou bande inconnue | Consultez le BSSID du client et son âge dans sa fiche, sous **Diagnostic → Détails techniques**. Vérifiez la correspondance avec les radios déclarées sur la borne. |

Les exports YAML et les sauvegardes peuvent contenir des adresses et identifiants privés. Utilisez des valeurs fictives pour partager un exemple.

## Sources complémentaires selon le matériel

| Besoin | Intégration HA | Utilisation avec Centre réseau |
| --- | --- | --- |
| Inventorier un autre sous-réseau | [Nmap Tracker](https://www.home-assistant.io/integrations/nmap_tracker/) | Configurer les plages dans HA. Les trackers enregistrés peuvent ensuite apparaître dans l’inventaire. |
| Observer les clients d’une borne ASUS | [ASUSWRT](https://www.home-assistant.io/integrations/asuswrt/) ou [ASUSRouter](https://github.com/Vaskivskyi/ha-asusrouter) | Exploiter leurs traceurs pour la présence, l’adresse et le nom d’hôte. Ils ne nomment ni la borne ni la bande : un capteur BSSID du client ou la question de placement les donne. |
| Observer le lien Internet | [UPnP/IGD](https://www.home-assistant.io/integrations/upnp/) | Si le routeur le fournit, sélectionner le capteur binaire de connectivité WAN. Les compteurs cumulés d’octets doivent être convertis en débits avant utilisation comme mesures de vitesse. |
| Connaître l’état et la vitesse d’un port de switch | [SNMP](https://www.home-assistant.io/integrations/snmp/) | Les capteurs HA peuvent interroger des OID documentés du switch. L’import automatique des voisins LLDP et le rapprochement des ports restent des extensions possibles. |
| Réutiliser un contrôleur réseau | [UniFi Network](https://www.home-assistant.io/integrations/unifi/) ou [TP-Link Omada](https://www.home-assistant.io/integrations/tplink_omada/) | Les traceurs d’UniFi Network sont lus, borne comprise. Omada est lu comme tout autre routeur, sans la borne d’un client ; il demande un contrôleur et du matériel compatibles. |

## Changements du réseau

Ouvrez **Centre réseau → Journal**. Chaque ligne indique l’heure d’observation, l’équipement, le changement et sa source. Un changement d’adresse IP ou de borne affiche l’ancienne et la nouvelle valeur ; une nouvelle borne radio nomme son réseau et son BSSID. Cliquez sur le nom pour ouvrir la fiche de topologie ou celle de l’inventaire. Si l’inventaire ne connaît plus l’appareil, le Journal conserve le nom et les informations du relevé, avec la mention **N’est plus dans l’inventaire**.

Les commandes de date et d’actualisation permettent de parcourir les journées dans le fuseau horaire choisi dans Home Assistant (serveur ou local). **Aujourd’hui** revient à la date courante. **Actualiser** conserve la journée affichée. Un bouton signale les nouveaux changements sans déplacer la lecture. Activez **History** et **Recorder** dans Home Assistant et incluez l’entité événement du journal dans Recorder. La durée de conservation dépend de vos réglages Recorder.

Le premier inventaire établit une référence silencieuse. Les analyses suivantes, manuelles ou automatiques, consignent les nouveaux équipements, les sources supplémentaires et les changements d’IP sans ambiguïté. La supervision consigne les changements de borne confirmés et le retour après au moins 24 heures observées hors ligne. Une pause ou un redémarrage remet ce délai à zéro. Les décisions de rapprochement sont également consignées. Les notifications et les événements destinés aux automatisations peuvent rester désactivés. La [section Journal du guide d’utilisation](user-guide.md#journal) décrit chaque famille de lignes, des pannes à ce qui a été fait aux réglages.

![Changements du réseau](../screenshots/changes-fr.png)

## Identifier un doublon

![Un nouvel appareil signalé par plusieurs intégrations, associé à un équipement configuré](../screenshots/new-device-fr.png)

Dans **Administration → Appareils → À trier**, comparez la fiche connue et la source proposée. La comparaison affiche la MAC commune et les sources de la remontée. Ouvrez **Identification et détails techniques** pour consulter les adresses et les traceurs. Le retour à la liste conserve le filtre et la position. La fiche pose la question **Est-ce le même appareil ?** : **Oui, le même** rattache la remontée à la fiche, **Non, deux appareils** la conserve comme candidate indépendante, et **Annuler** reste proposé dix secondes. Un nouvel appareil propose jusqu’à quatre réponses : l’ajouter (observé par défaut, avec les entités choisies), l’associer à un équipement configuré, l’ignorer, ou le supprimer quand rien ne le voit ; la décision ouvre la fiche suivante de la liste. **C’est un équipement déjà configuré** liste tous les équipements avec leur adresse : celui que vous choisissez reçoit les adresses du nouvel appareil et garde son nom, ses réglages et son historique ; **Annuler**, proposé dix secondes à côté du résultat, rend les deux tels qu’ils étaient. **Fusionner avec une autre fiche…** sur une fiche configurée fait de chaque différence un choix explicite ; **Choisir une autre fiche** ramène à la recherche. Ouvrir ou quitter la comparaison conserve les fiches en l’état. Les deux décisions sont réversibles. La politique de surveillance reste un choix séparé.

![Dissocier un appareil associé à un équipement](../screenshots/dissociate-fr.png)

**Dissocier un appareil plus tard.** Ouvrez la fiche de l’équipement sur **Suivi et signalements**. **Ce que cet équipement réunit** donne chaque appareil que vous lui avez associé, avec ses adresses, et **Dissocier…** dit d’abord ce qui change : l’appareil redevient un nouvel appareil, dans **À trier**, l’équipement lui rend ses adresses avec l’appareil Home Assistant et les entités qui n’étaient qu’à lui, et garde son nom, ses réglages et son historique. **Annuler** est proposé là aussi. Un équipement lié à plusieurs adresses autrement (saisies à la main, ou avant cette version) donne chacune d’elles, son propre appareil compris : dissociez celle qui n’est pas cet équipement. Il garde toujours une adresse.

Pour deux fiches de topologie déjà configurées, ouvrez la fiche à conserver sur **Suivi et signalements** et choisissez **Fusionner avec une autre fiche…**. Recherchez la seconde fiche, examinez les rattachements, les sondes et la liste des entités Centre réseau qui seront retirées. Adaptez les automatisations qui utilisent ces entités. Choisissez la valeur à garder pour chaque réglage en conflit, puis **Fusionner ces fiches**. Les appareils des intégrations d’origine restent dans Home Assistant.

**Configuration → Sources réseau** permet de choisir les sources utilisées par Centre réseau. Chaque interrupteur agit uniquement sur cette intégration. La même sélection est accessible dans les options Home Assistant sous **Inventaire réseau**. Les fiches et les associations configurées sont conservées lors de la désactivation d’une source.

![Les sources réseau par groupe, les noms et fabricants ouverts](../screenshots/providers-fr.png)

**À trier** compte chaque rapprochement, chaque proposition d’interface et chaque nouvel appareil en attente ; une correspondance acceptée d’office n’est pas comptée. Une adresse partagée sans paire proposée ne compte pas. Dans **Sources réseau**, chaque ligne précise les données fournies. Un traceur réseau présent dans l’inventaire compte comme utilisé, même avant le rapprochement de son équipement. Un capteur générique de puissance ou de durée ne suffit pas à faire apparaître son intégration.

## Identité, couverture et comparaison quotidienne

Dans la liste des appareils, ouvrez une fiche puis **Identité et rattachement**. Chaque indication de fabricant, modèle, nom d’hôte ou service annoncé porte sa source. Le fabricant déduit de la MAC décrit l’interface réseau. Dans la liste, un fabricant lu en SNMP ou déduit du préfixe MAC indique cette origine à côté, par exemple **Fabricant : Exemplar (SNMP)**. Un service annoncé donne un indice sur le rôle de l’équipement. Les descriptions divergentes restent visibles. Les sources confirmées enrichissent la fiche principale. Les propositions en attente conservent leurs boutons de décision. Le routeur, la borne et la bande Wi-Fi sont indépendants : le routeur peut être connu et la borne inconnue.

Ouvrez **Journal → Comparaison** : elle s’ouvre sur **Depuis hier** ; choisissez deux dates pour une autre période. Un appareil qu’elle nomme s’ouvre par-dessus le Journal. Les changements sont rangés par type, chacun avec son compte : un nouvel appareil, une autre adresse IP, une autre borne, une source qui ne voit plus un appareil. Quand toutes ses sources le voient encore, la ligne dit ce qui n’est plus connu : sa borne, son réseau ou son état. La découverte conserve le dernier relevé réussi de chaque jour, dans le fuseau de Home Assistant, pendant 31 jours. Les deux heures affichées correspondent aux relevés utilisés. Le premier jour, ou si la découverte était désactivée, le rapport signale les dates manquantes. Lancez une découverte pour établir le relevé du jour ou activez la découverte automatique pour les jours suivants.

**Couverture des réseaux** présente chaque routeur, ses sous-réseaux déclarés, les heures de remontée des trackers et les adresses en cache. Une perte de visibilité signale une observation manquante ; une source perdue depuis plus de 31 jours n’est plus mentionnée. Dans **Changements à examiner**, consultez les BSSID inconnus sur un SSID déclaré, les IP potentiellement partagées, les changements de routeur et de MAC de passerelle observés par ARP. Reconnaître ou remettre à examiner un changement agit uniquement sur ce signalement. Les deux exports CSV contiennent l’inventaire de fin de période ou ses différences, avec leurs sources. Ces fichiers contiennent des données réseau privées.

![Comparaison quotidienne, couverture et examen sur données de démonstration](../screenshots/inventory-report-fr.png)
