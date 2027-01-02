# Cartes du tableau de bord

Les cartes utilisent `custom:network-center-…-card`. La liste hiérarchique, l’explorateur, la constellation et la carte du réseau utilisent les suffixes `tree`, `explorer`, `constellation` et `map`.

[English](../cards.md) · **Français**

Les onze cartes du réseau nécessitent un compte administrateur. Par défaut, la synthèse du foyer lit les capteurs LAN et WAN accessibles au compte connecté. Sélectionner une branche avec `root` nécessite un accès administrateur aux données du réseau.

**[Copier le YAML de chacune des douze cartes](#card-yaml)** · [Référence des options](#options-et-valeurs-par-défaut)

Le sélecteur de cartes propose deux vues d’ensemble : **Vue d’ensemble** (`custom:network-center-overview-card`), avec les vues en onglets, et **Vue d’ensemble sans onglets** (`custom:network-center-home-card`), la synthèse seule, que le panneau utilise aussi.

Dans **Modifier le tableau de bord → Ajouter une carte**, recherchez Centre réseau. Chaque carte s’y présente avec une description d’une ligne, un aperçu et un lien vers ce guide. Choisissez une carte, ajustez les réglages puis sélectionnez **Enregistrer**. L’éditeur garde le périmètre et l’affichage sous les yeux et replie les réglages d’en-tête, d’animation et d’interaction dans des sections ; chaque réglage porte une ligne d’aide. Un réglage du mauvais type, un choix hors de ses valeurs (un `status`, une `severity` ou des `labels` que les cartes ne connaissent pas) ou une navigation sans chemin, ou vers une page hors de Home Assistant, affiche la carte d’erreur de configuration de Home Assistant, sur la Synthèse du foyer comme sur les autres cartes. Un réglage qu’une carte n’utilise pas est laissé de côté, jamais refusé pour cela : une configuration copiée d’une autre carte reste valable ; les clés que les cartes ne connaissent pas, comme `card_mod` ou `grid_options`, sont gardées telles quelles.

Chaque client Wi-Fi affiche sa bande radio dans une pastille sur le schéma, dans la liste et sur les tuiles Wi-Fi. La valeur suit les changements signalés par la source. Un client Wi-Fi sans bande mesurée affiche **Bande inconnue**. Le point de statut indique séparément l’état de l’équipement.

<a id="overview"></a>

## Vue d’ensemble

[English](../cards.md#overview)

Passer d’une vue à l’autre dans une même carte : **Vue d’ensemble**, **Infrastructure**, **Liste**, **Schéma**, **Wi-Fi** et **Incidents**. La carte s’ouvre sur la **Vue d’ensemble** : d’abord, quand il y a quelque chose, ce qui est à surveiller, en quatre groupes : les équipements qui ne répondent pas, les plus graves d’abord ; les équipements sans nouvelles, chaque ligne disant ce qui manque ; ce qui est à faire sur un équipement (une adresse qui lui manque, un nom qu’il pourrait prendre) ; puis les états voulus (en veille, en maintenance, éteint exprès), qui ne font pas apparaître ce pavé à eux seuls. Un filtre garde un seul groupe, et chaque ligne donne l’adresse IP de l’équipement, ou son adresse MAC quand aucune IP n’est connue. Dessous viennent les bornes Wi-Fi, dans un cadre par routeur, chacune avec ses clients par bande. Sélectionner un équipement affiche sa fiche à droite, dans la carte comme dans le panneau latéral : la vue ne change pas. Dans une carte étroite, la fiche s’ouvre en feuille. L’ossature du réseau a sa propre vue, [Infrastructure](#infrastructure).

La carte Vue d’ensemble porte l’en-tête complet : **Réseau**, l’état du réseau avec le nombre d’équipements supervisés qui répondent, puis l’état et le type d’accès Internet et, s’ils sont configurés, la réception, l’émission et la latence. `show_network_status: false` masque ces informations ; `compact` ne garde que l’état d’Internet. Les autres cartes s’ouvrent avec leur seul titre, pour qu’un tableau de bord ne répète pas le même état sur chaque carte : `show_network_status: true` ramène l’état et `illustration: true` l’en-tête illustré et teinté. Chaque carte suit la bordure et l’ombre que votre thème donne à ses cartes.

| Carte | Éditeur visuel |
| --- | --- |
| ![Vue d’ensemble](../screenshots/card-fr.jpg) | ![Vue d’ensemble · éditeur](../screenshots/editor-overview-fr.jpg) |

<a id="infrastructure"></a>

## Infrastructure

[English](../cards.md#infrastructure)

L’ossature du réseau en un tableau : passerelles, routeurs, switchs, bornes et tout équipement dont d’autres dépendent, indentés sous leur parent. Chaque ligne donne l’**adresse MAC**, l’**adresse IP**, le lien montant (parent, support et vitesse déclarée) et ce que l’équipement porte. La recherche trouve n’importe quel équipement, appareils terminaux compris, par nom, adresse MAC ou IP. Un équipement qui répond sans adresse connue le dit en orange, et un filtre garde ces lignes ; un switch non manageable se lit **sans adresse**. Sélectionner une ligne affiche sa fiche à côté du tableau, qui commence par l’adresse MAC, puis l’adresse IP et sa source. Dans une carte étroite, les adresses se replient sous le nom et la fiche s’ouvre en feuille.

![Infrastructure](../screenshots/panel-infrastructure-fr.png)

<a id="list"></a>

## Liste des équipements

[English](../cards.md#list)

Dans la liste, un client dont le routeur est identifié mais la borne Wi-Fi inconnue apparaît sous ce routeur dans un groupe dédié. Sa fiche distingue le routeur du parent physique. Sélectionnez une ligne pour afficher sa fiche. Fermer la fiche ramène à la ligne sélectionnée.

Retrouver un appareil dans sa branche physique.

| Carte | Éditeur visuel |
| --- | --- |
| ![Liste des équipements](../screenshots/list-fr.jpg) | ![Liste des équipements · éditeur](../screenshots/editor-list-fr.jpg) |

Dans la liste des équipements, le chemin de la branche reste visible pendant le défilement. Un clic sur un ancêtre rejoint sa ligne et préserve les branches ouvertes.

<a id="network-explorer"></a>

## Explorateur réseau

Parcourez une branche de haut en bas en colonnes côte à côte. Chaque colonne liste les appareils rattachés à un équipement ; son en-tête rappelle cet équipement, sa liaison montante et le nombre d’appareils qu’il dessert directement et au total. Sélectionner une ligne ouvre sa fiche : une branche ouvre aussi sa colonne, un client reste en évidence dans la sienne. Le nom en tête de colonne sélectionne l’équipement correspondant. Jusqu’à trois niveaux restent ouverts en colonnes ; les niveaux supérieurs se replient en rails étroits portant l’icône et le nom de l’équipement, et sélectionner un rail rouvre son niveau. Le chemin au-dessus des colonnes sélectionne n’importe quel ancêtre et les colonnes y reviennent. Une carte étroite affiche une colonne et un rail. Chaque ligne porte une ligne d’information avec le type de liaison et la vitesse déclarée ; un état autre qu’en ligne est écrit à droite. Le glissement respecte le réglage d’animation de la carte et la préférence système de réduction des animations. Les clients dont le routeur est identifié mais pas la borne sont regroupés sous **Sans borne identifiée**. Une pastille sur chaque icône donne l’état de l’appareil ; le libellé de statut n’apparaît que pour les états anormaux, sauf si `status_labels` vaut `all_devices`. Fermer la fiche ramène à la même ligne et à la même position. Les branches passent avant les clients et chaque groupe suit le tri alphabétique de Home Assistant. Chaque ligne commence par l’adresse IP de son équipement, ou son adresse MAC quand aucune IP n’est connue.

![Explorateur réseau](../screenshots/explorer-fr.png)

<a id="network-map"></a>

## Constellation du réseau

Voyez tout le réseau d’un coup d’œil. Chaque équipement auquel des appareils sont rattachés est un concentrateur ; ses appareils gravitent autour, les filaires sur l’anneau intérieur et les Wi-Fi sur l’anneau extérieur en pointillés. La ligne principale de votre réseau va tout droit, de gauche à droite, ou de haut en bas sur une carte étroite ; les autres concentrateurs se placent de part et d’autre, et les liaisons entre eux affichent la vitesse Ethernet déclarée. Le trafic mesuré circule le long d’une liaison, plus vite quand le débit monte. Chaque icône porte une pastille d’état : répond, en vérification pendant le délai de grâce, absent, injoignable à cause d’une panne en amont (anneau creux), en veille autorisée, en maintenance, éteint ou inconnu (anneau gris). Le nom d’un appareil s’affiche au survol, au focus ou à la sélection, et de lui-même pour un appareil qui demande votre attention : absent, injoignable, sans nouvelles ou en vérification. Ce nom se place d’un côté libre de l’appareil, ou hors de son anneau au bout d’un trait fin : une panne ne déplace donc rien sur le dessin. Quand tout un concentrateur est en panne, les noms sans place attendent que vous pointiez l’appareil. Un appareil en veille, absent sans gravité, éteint ou en maintenance garde son nom pour le survol. Réglez `show_leaf_names` pour tous les afficher. Les autres appareils au-delà de la capacité d’un anneau se replient dans une bulle **+N** ; sélectionnez-la pour déplier l’anneau. Un appareil qui demande votre attention n’est jamais replié. Les clients Wi-Fi vus seulement sur le réseau d’un routeur gravitent autour d’un concentrateur en pointillés **Borne à confirmer**. Le concentrateur **Internet** se place au-dessus de la passerelle et ouvre la fiche Internet ; il apparaît selon la même règle que dans le schéma (voir `wan_gateway`). Sélectionnez un appareil pour lire sa fiche, dont sa dernière preuve de vie ; la constellation l’amène dans le cadre et le chemin au-dessus liste ses ancêtres. Une carte limitée à une branche par `root` affiche l’équipement amont sous forme de bulle : la sélectionner, ou sélectionner un ancêtre dans le chemin, sélectionne cet appareil et élargit la constellation pour l’inclure. Lorsque la bulle sort du cadre, son nom reste accessible au bord. **−**, **Ajuster** et **+** sont au-dessus du dessin, sur la ligne du chemin ; **Ajuster** reste en surbrillance tant que toute la constellation est affichée ; une constellation agrandie ou étroite défile jusqu’à ses bords. Quand le dessin dépasse son cadre, parce qu’**Ajuster** ne peut pas tout montrer sur téléphone ou parce que vous avez zoomé, une ligne au-dessus de lui indique **Vue partielle** et les bords du cadre se dégradent, avec une flèche, du côté où le dessin continue ; faites-le glisser pour voir le reste. Chaque appareil répond à un toucher un peu autour de sa pastille, et les noms des concentrateurs et de l’appareil choisi restent lisibles quel que soit le zoom. La légende reprend les types de liaison et les états affichés. Un anneau en pointillés regroupe les clients dont le type de liaison est inconnu. La légende de chaque client indique la bande Wi-Fi ou le débit Ethernet déclaré selon les réglages des pastilles.

Dans la Constellation et le Schéma, maintenez **Ctrl** (ou **⌘** sur Mac) et tournez la molette pour zoomer autour du pointeur. Faites glisser le fond avec le bouton gauche ou utilisez le bouton du milieu pour déplacer le graphique agrandi. La molette seule déplace le graphique. Ces graphiques n’ont pas de barre de défilement : là où l’un d’eux continue au-delà de son cadre, le bord s’estompe avec une flèche. Sur un écran tactile, écartez ou rapprochez deux doigts pour zoomer, et déplacez le dessin avec un doigt. Tournez le téléphone : le dessin suit.

Activez `editable: true` dans l’éditeur de la carte pour afficher **Modifier la disposition** dans la constellation, puis glissez l’appareil sur son concentrateur de destination ou sélectionnez-le au toucher ou au clavier. La fenêtre de placement s’ouvre sur cet appareil avec ce concentrateur proposé : vérifiez où se trouve l’appareil aujourd’hui et la réponse, puis enregistrez. [Rattachement et import](user-guide.md#client-placement)

Deux groupes sont trop proches ? Maintenez le doigt sur un concentrateur (une borne, un switch, un routeur), puis glissez : il se déplace avec tout son anneau, et ses liaisons suivent. À la souris, faites glisser le concentrateur ; au clavier, utilisez **Maj** et les flèches. Seul le dessin change, jamais un rattachement. **Disposition automatique**, qui apparaît à côté du chemin dès que quelque chose a bougé, remet tout en place.

![Constellation du réseau](../screenshots/network-map-fr.png)

<a id="network-graph"></a>

## Carte du réseau

Déplacez-vous librement sur tout le réseau, comme sur les cartes de Home Assistant. Chaque appareil est un point autour de ce qui le relie au réseau, et l’ensemble se dispose tout seul pour remplir l’écran, debout ou couché ; les équipements du réseau, les serveurs et l’accès Internet ont leur icône. Un trait plein est un câble, d’une couleur plus soutenue et plus épais quand la liaison est plus rapide et que son débit est déclaré, un trait en tirets est du Wi-Fi, un trait en pointillés un rattachement estimé ou inconnu. La couleur indique le type d’appareil tant qu’il est là, le rouge un appareil qui ne répond pas, le gris un appareil absent, en veille ou éteint, un point creux un appareil sans nouvelles.

- **Avec les doigts :** écartez ou rapprochez deux doigts pour zoomer, glissez un doigt pour déplacer la carte, glissez un appareil pour le placer où vous voulez ; il y reste et les autres lui font de la place. Deux touchers rapides à côté des appareils zooment.
- **À la souris :** faites glisser la carte ou un appareil. La molette zoome dans le panneau et en plein écran ; sur un tableau de bord, maintenez **Ctrl** (ou **⌘** sur Mac).
- **Au clavier :** les flèches vont d’un appareil au plus proche dans cette direction, **+** et **−** zooment, **0** montre tout.
- **Touchez un appareil** pour ouvrir sa fiche.

De loin, la carte nomme ce qui relie d’autres appareils et ce qui ne répond pas ; les autres noms apparaissent quand vous vous approchez, avec la pièce, tant qu’ils ne recouvrent rien. Les boutons arrêtent ou relancent la disposition automatique (ce qui libère aussi les appareils que vous avez placés), zooment, cadrent tout le réseau et donnent le plein écran. La légende compte chaque groupe : touchez-en un pour le masquer, à nouveau pour l’afficher ; elle nomme aussi les débits de vos câbles. Quand les animations sont activées, une lueur parcourt les câbles qui répondent et les liaisons Wi-Fi glissent. La recherche éclaire les appareils trouvés et laisse les autres à leur place. Ce que vous déplacez est gardé tant que la page est ouverte et ne change rien d’autre.

![Carte du réseau](../screenshots/network-graph-fr.png)

<a id="diagram"></a>

## Schéma du réseau

[English](../cards.md#diagram)

Suivre une liaison ou localiser une panne.

Les équipements qui répondent ne portent que leur pastille d’état ; les autres états sont écrits sous le nom, ou tous avec `status_labels: all_devices`. Les liaisons se lisent sur les fils (plein pour Ethernet, pointillé pour le Wi-Fi) : le badge de liaison n’apparaît que si `show_link_speed` ajoute la vitesse déclarée. **−**, **Ajuster** et **+** restent au-dessus du dessin, en haut à droite ; le schéma s’ouvre ajusté à la vue et la légende sous le dessin reprend les liaisons et les états affichés. Quand l’intégration lit une connexion Internet et que le réseau n’a qu’une passerelle de premier niveau, **Internet** apparaît au-dessus d’elle même sans `wan_gateway`.

Le bouton à côté de l’icône du switch replie sa branche. Le nombre affiché indique combien d’équipements sont masqués, tous niveaux compris. Une recherche ouvre temporairement le chemin correspondant. Les clients Wi-Fi sans borne déclarée sont regroupés par famille sous le schéma. Renseignez leur parent physique pour les faire apparaître sur le schéma.


| Carte | Éditeur visuel |
| --- | --- |
| ![Schéma](../screenshots/diagram-card-fr.jpg) | ![Schéma · éditeur](../screenshots/editor-fr.jpg) |

| Schéma compact | Mobile en thème sombre |
| --- | --- |
| ![Compact](../screenshots/compact-fr.jpg) | <img src="../screenshots/card-fr-dark.jpg" alt="Mobile" width="240"> |

<a id="wifi"></a>

## Wi-Fi

Le nom de la borne reste visible pendant le défilement de ses clients, et donne la norme Wi-Fi la plus récente et les bandes de la borne une fois [ses radios déclarées](user-guide.md#radios-et-réseaux-wi-fi-dune-borne). Si seul le routeur est connu, la borne est indiquée comme inconnue. Un client placé d’après le nom de réseau qu’il rapporte le dit dans l’origine de son groupe.

[English](../cards.md#wi-fi)

Retrouver les clients de chaque borne.

| Carte | Éditeur visuel |
| --- | --- |
| ![Wi-Fi](../screenshots/wifi-fr.jpg) | ![Wi-Fi · éditeur](../screenshots/editor-wifi-fr.jpg) |

<a id="incidents"></a>

## Incidents

[English](../cards.md#incidents)

Identifier la cause, la sévérité et l’impact.

| Carte | Éditeur visuel |
| --- | --- |
| ![Incidents](../screenshots/incidents-fr.jpg) | ![Incidents · éditeur](../screenshots/editor-incidents-fr.jpg) |

<a id="summary"></a>

## Synthèse du foyer

[English](../cards.md#household-summary)

Vérifier le réseau local et Internet avec un compte du foyer. Un appui sur une ligne ouvre les détails Home Assistant de son entité. Deux cartes **Tuile** natives sur les mêmes capteurs donnent la même lecture avec les actions de Home Assistant ; gardez cette carte pour suivre une branche du réseau.

| Carte | Éditeur visuel |
| --- | --- |
| ![Synthèse du foyer](../screenshots/summary-fr.jpg) | ![Synthèse du foyer · éditeur](../screenshots/editor-summary-fr.jpg) |

## Options et valeurs par défaut

[English](../cards.md#options-and-defaults)

L’éditeur affiche les noms des équipements et enregistre les UUID des équipements. L’état et la sévérité définissent les filtres initiaux. Laissez le champ de départ vide pour afficher tout le réseau. Dans l’éditeur d’une carte de dessin, les pièces, les étiquettes et les équipements exclus se replient sous **Filtres avancés**, dont le titre compte ceux qui sont actifs ; un réglage qui dépend d’un autre (l’état du réseau et l’illustration de l’en-tête, les animations des liens) est grisé avec la raison tant que l’autre est désactivé. Si le formulaire ne se charge pas, l’éditeur le dit à sa place, avec **Réessayer** et un lien vers ce guide.

| Option | Cartes | Défaut | Valeurs et effet |
| --- | --- | --- | --- |
| `type` | Les douze cartes | Obligatoire | Identifiant Lovelace exact indiqué dans chaque exemple ci-dessous. |
| `show_header` | Les onze cartes du réseau | `true` | Affiche l’en-tête complet. Le masquer masque aussi son bandeau d’état réseau. |
| `root` | Vue d’ensemble, Infrastructure, Liste des équipements, Schéma du réseau, Carte du réseau, Wi-Fi, Incohérences, Incidents | — | Affiche cette branche. Un incident y figure si sa cause ou un appareil touché en fait partie ; les comptes de la carte sont les leurs. |
| `root` | Explorateur réseau, Constellation du réseau | — | Ouvre cet équipement. L’explorateur affiche sa colonne avec le chemin de ses ancêtres ; la constellation affiche sa branche et son équipement amont sous forme de bulle qui élargit la vue. |
| `root` | Synthèse du foyer | — | Affiche l’état de la branche (ou de l’équipement terminal) et celui de la connexion Internet du foyer. Quand cet état ne peut pas être lu, la ligne dit pourquoi sous le nom : **Réseau non lisible avec ce compte**, **Centre réseau ne répond pas, nouvel essai en cours** ou **Équipement introuvable dans le réseau**. |
| `show_wifi_band` | Explorateur réseau | `true` | Afficher la bande Wi-Fi observée. |
| `show_link_speed` | Explorateur réseau | `true` | Afficher la vitesse Ethernet déclarée. |
| `family` | Vue d’ensemble, Liste des équipements, Schéma du réseau, Constellation du réseau, Carte du réseau, Wi-Fi | `—` | Nom exact de la famille. Les ancêtres restent visibles dans la liste et le schéma. |
| `status` | Vue d’ensemble, Liste des équipements, Schéma du réseau, Constellation du réseau, Carte du réseau, Wi-Fi | `—` | online, offline, unreachable, powered_off, sleeping, maintenance, away, unknown |
| `severity` | Vue d’ensemble, Incidents | `—` | normal, critical |
| `labels` | Vue d’ensemble, Schéma du réseau | `name` | name, ip, hidden |
| `wan_gateway` | Vue d’ensemble, Schéma du réseau, Constellation, Carte du réseau | `—` | UUID de la passerelle racine à relier au nœud Internet. Sans ce réglage, la seule passerelle de premier niveau est utilisée quand une connexion Internet est configurée dans l’intégration. |
| `show_network_status` | Les onze cartes du réseau | `true` sur Vue d’ensemble, `false` ailleurs | Affiche les états LAN et Internet en haut à droite du bandeau, avec les débits et la latence disponibles juste dessous. Sur une carte étroite, ce bloc passe sous le titre si nécessaire. Le bandeau doit être visible. Le mode compact affiche uniquement l’état Internet. Désactivez cette option sous une carte de synthèse. |
| `compact` | Vue d’ensemble, Schéma du réseau | `false` | Masquer les outils du schéma et les états en ligne. |
| `animations` | Les onze cartes du réseau | `true` | Animer les états et le trafic mesuré selon la préférence de réduction des animations. |
| `illustration` | Les onze cartes du réseau | `true` sur Vue d’ensemble, `false` ailleurs | En-tête illustré et teinté. false active l’en-tête classique, sans illustration. |
| `accent_color` | Les onze cartes du réseau | `network-center-accent` du thème, sinon sarcelle | Nom de couleur Home Assistant (par exemple `indigo`) ou couleur CSS pour le bandeau, l’onglet sélectionné et les boutons. |
| `status_labels` | Toutes les cartes du réseau sauf Incidents et Incohérences | `attention_only` | `attention_only` n’affiche le libellé de statut que si l’équipement demande votre attention ; `all_devices` l’affiche pour tous. |
| `lan_entity` | Synthèse du foyer | `sensor.ha_network_center` | Capteur d’état du LAN. |
| `wan_entity` | Synthèse du foyer | `sensor.ha_network_center_wan` | Capteur de disponibilité Internet. |

### Réglages de la Constellation, de la Carte du réseau, de l’Explorateur et du Schéma

Sur la Constellation et le Schéma, **Affichage et filtres** regroupe la recherche, les filtres et les commandes du schéma. Les options suivantes figurent dans l’éditeur visuel et en YAML. Le placement utilise la largeur de la carte, y compris dans une colonne étroite sur ordinateur. Le Schéma inclut l’équipement amont. Sélectionnez-le pour remonter, puis sélectionnez la branche mise en évidence pour la retrouver.

| Option | Valeur par défaut | Effet |
| --- | --- | --- |
| `title`, `density` | Nom de la vue, `auto` | Personnalise le titre ou resserre les espacements avec `compact`. Une carte à vue unique porte le nom de sa vue (**Schéma du réseau**, **Wi-Fi**…) ; la carte Vue d’ensemble, celui du réseau. |
| `areas`, `ha_labels` | Tous | Listes de noms de pièces et de libellés Home Assistant. Un équipement doit correspondre à un choix dans chaque liste renseignée. |
| `include_nodes`, `exclude_nodes` | Tous, aucun | Listes d’UUID d’équipements. Les ancêtres donnent le contexte et une exclusion explicite est prioritaire. |
| `sort_by` | `name` | `status` affiche les clients hors ligne en premier dans leur catégorie. Sur la carte Wi-Fi, `signal` ouvre chaque borne sur ses signaux les plus faibles ; son éditeur propose **Nom** et **Signal le plus faible** sous **Tri dans chaque groupe**. |
| `max_neighbors` | Capacité de l’anneau sur la Constellation, tous sur l’Explorateur | De 1 à 100. Sur la constellation, nombre maximal d’appareils par anneau avant que les appareils sains se replient dans **+N**. Sur l’explorateur, nombre d’enfants par colonne avant **Tout afficher**. |
| `show_legend`, `show_leaf_names` | `true`, `false` | Afficher la légende des liaisons et des états (Constellation, et Carte du réseau, où elle masque et affiche aussi chaque groupe). Afficher le nom de chaque appareil au lieu des seuls concentrateurs et appareils qui demandent votre attention (Constellation uniquement : la carte du réseau affiche les noms qui ont la place). |
| `orientation` | `auto` | Schéma uniquement. `vertical` ou `horizontal` impose le sens du tracé. |
| `fullscreen`, `remember_navigation` | `false`, `true` | Propose le plein écran. Sur un dessin, c’est une icône à côté du zoom. Sur un iPhone, qui réserve le plein écran aux vidéos, la carte recouvre la page ; le même bouton la referme. Mémorise la branche et la position au retour de la fiche. |
| `tap_action` | non défini | Effet d’un toucher sur un équipement : non défini, `details` ou `none` ouvre la fiche de la carte ; `more-info` ouvre le dialogue Home Assistant de l’entité d’état effectif de l’équipement ; `navigate` avec `navigation_path` suit ce chemin (`navigation_replace: true` remplace la page dans l’historique), et un chemin réduit à un dièse (`"#reseau"`) garde le tableau de bord pour qu’un moteur de pop-up comme Bubble Card ouvre son pop-up. `nothing` ne fait rien : le toucher n’ouvre ni la fiche de la carte, ni le « Plus d’infos », ni une page, et la carte ne prend pas de sélection, tandis que `share_selection` prévient toujours les autres cartes de la page. Un `navigation_path` reste dans Home Assistant : un chemin de tableau de bord (`/lovelace/0`, avec des paramètres au besoin) ou un dièse ; un autre site (`https://…`, `//hôte`) ou un autre schéma est refusé, l’erreur nommant `navigation_path`. L’éditeur propose quatre choix : **Ouvrir sa fiche dans la carte**, **Ouvrir le « Plus d’infos » de Home Assistant**, **Aller à une page**, avec la page et l’historique, et **Ne rien faire** ; une page hors de Home Assistant saisie là n’est pas enregistrée, et un avis sous le formulaire dit pourquoi. Un `none` écrit par un éditeur précédent ouvre toujours la fiche, comme l’attendent les tableaux de bord faits avec lui : écrivez `nothing` pour désactiver le toucher. Non proposé sur la carte des incidents. |
| `share_selection` | `false` | Partage l’équipement choisi à la main avec les autres cartes Centre réseau de la page qui partagent aussi leur sélection. Une carte placée dans un pop-up affiche alors l’équipement choisi ailleurs. |
| `show_badges`, `show_wifi_band`, `show_link_speed` | Pastilles et bande activées. Vitesse activée partout sauf sur le Schéma | Affiche les pastilles, la bande Wi-Fi observée et la vitesse Ethernet configurée. |
| `editable` | `false` | Constellation uniquement. Propose le changement de rattachement à un administrateur autorisé. Déplacer un concentrateur sur le dessin ne demande aucune option. |
| `animations`, `animate_navigation`, `animate_status`, `animate_traffic` | `true` | Interrupteur général et contrôles distincts pour la transition de branche, les pulsations d’état et le trafic mesuré. Chaque état pulse à son propre rythme, et, dans le Schéma, la Constellation et la Carte, une liaison filaire vivante porte une lueur d’autant plus rapide que la liaison est rapide ; **Configuration → Affichage** dans le panneau coupe les animations d’état partout. La préférence de mouvement réduit les désactive. Un lien inactif reste immobile. |

### Couleurs et thème

Les cartes et le panneau latéral suivent le thème Home Assistant actif. Ils utilisent une seule couleur d’accent, sarcelle par défaut, pour le bandeau d’en-tête, l’onglet sélectionné et les boutons d’action. Le vert, l’orange et le rouge restent réservés aux statuts. Pour choisir un autre accent, définissez `network-center-accent` dans votre thème, par exemple `network-center-accent: "#3f51b5"`, ou choisissez **Thème Home Assistant** dans **Configuration → Affichage → Couleurs** pour reprendre la couleur principale du thème ; l’`accent_color` d’une carte l’emporte sur les deux, et le texte posé sur l’accent passe en sombre ou en blanc, selon ce qui se lit le mieux. Un équipement n’affiche un libellé de statut que s’il demande votre attention : hors ligne, injoignable, en veille, éteint ou en maintenance.

Chaque carte se dessine dans une carte native de Home Assistant (`ha-card`). Un thème qui restyle les cartes, un thème translucide ou « verre » par exemple, s’applique donc à ces cartes comme aux autres, tout comme Material You Utilities et les règles de carte qu’un thème pose avec [card-mod](https://github.com/thomasloven/lovelace-card-mod). Les blocs à l’intérieur d’une carte prennent l’arrondi de la carte, et ses barres de défilement laissent leur piste transparente : une carte translucide le reste. Pour styler vous-même une carte, ajoutez `card_mod` à son YAML :

```yaml
type: custom:network-center-diagram-card
card_mod:
  style: |
    ha-card {
      --ha-card-border-radius: 24px;
    }
```

Le panneau latéral est une page, pas une carte : il suit les couleurs du thème et garde sa propre mise en page.

<a id="exemples-yaml"></a>
<a id="card-yaml"></a>

## YAML de chaque carte

[English](../cards.md#card-yaml)

Dans **Modifier le tableau de bord → Ajouter une carte → Manuel**, collez un bloc puis enregistrez. Pour essayer les réglages par défaut, copiez simplement la première ligne du bloc. Les autres lignes illustrent des options facultatives. Ce YAML se colle dans le tableau de bord. Les équipements, leurs liaisons et leurs sources de supervision se configurent dans l’intégration.

<a id="yaml-overview"></a>

### Vue d’ensemble · YAML

Gardez un en-tête classique et affichez les adresses IP lorsque vous passez au schéma.

```yaml
type: custom:network-center-overview-card
illustration: false
labels: ip
```

<a id="yaml-home"></a>

### Vue d’ensemble sans onglets · YAML

La synthèse du réseau seule, ce qui est à surveiller quand il y a quelque chose, puis les bornes, sur un tableau de bord à part ; son en-tête indique l’état du réseau.

```yaml
type: custom:network-center-home-card
show_network_status: true
```

<a id="yaml-infrastructure"></a>

### Infrastructure · YAML

Affichez l’ossature d’une branche, avec sa fiche à côté du tableau.

```yaml
type: custom:network-center-infrastructure-card
root: 00000000-0000-4000-8000-000000000001
```

<a id="yaml-network-explorer"></a>

### Explorateur réseau · YAML

Dans l’éditeur, choisissez un équipement de départ si vous souhaitez ouvrir la carte sur une branche particulière. Le champ `root` contient son UUID d’équipement. Il reste possible de remonter aux parents. Sans ce champ, la carte ouvre la racine unique ou propose les différentes racines. Les deux options d’affichage sont activées par défaut. Les vitesses sont celles déclarées pour le lien Ethernet et les bandes proviennent des observations Wi-Fi.

```yaml
type: custom:network-center-explorer-card
density: compact
max_neighbors: 8
show_link_speed: true
show_wifi_band: true
```

<a id="yaml-network-map"></a>

### Constellation du réseau · YAML

Dans une vue **Sections**, ouvrez l’onglet **Disposition** pour régler la largeur et la hauteur. Les dimensions initiales (colonnes × lignes) sont 12 × 8 pour Liste des équipements, Schéma du réseau, Constellation du réseau, Carte du réseau et Wi-Fi, 12 colonnes sans nombre de lignes pour les cartes Vue d’ensemble, 6 × 5 pour Incidents et Incohérences, et 6 × 3 pour Synthèse du foyer. La largeur minimale est de trois colonnes. En vue Maçonnerie, Home Assistant utilise une estimation de hauteur. Les piles, grilles et panneaux utilisent la largeur de leur conteneur.

Une carte Vue d’ensemble sans nombre de lignes fixé grandit avec son contenu et défile avec la page, dans une vue Sections aussi. Les listes gardent leur propre défilement et les dessins se font glisser, sous un en-tête fixe : dans une vue Sections, la carte remplit la hauteur de ses lignes, que vous les ayez saisies ou gardé celles de départ, et `rows: auto` la laisse grandir avec son contenu. Une carte Constellation du réseau dont la hauteur est ainsi fixée donne au dessin la hauteur restante sous son en-tête, l’y ajuste et, quand elle est limitée à un équipement, s’ouvre centrée sur lui avec son anneau de clients ; une carte trop courte pour un dessin défile en entier.

```yaml
type: custom:network-center-constellation-card
show_legend: true
show_leaf_names: false
animate_traffic: true
editable: false
grid_options:
  columns: 12
  rows: 8
```

<a id="yaml-network-graph"></a>

### Carte du réseau · YAML

La carte se limite à une branche avec `root`, et à des pièces, des libellés ou des appareils avec les mêmes filtres que les autres dessins. Elle n’a ni options d’anneaux, ni pastilles, ni densité : elle se dispose toute seule.

```yaml
type: custom:network-center-map-card
fullscreen: true
show_legend: true
grid_options:
  columns: 12
  rows: 8
```

<a id="yaml-list"></a>

### Liste des équipements · YAML

Choisissez une branche dans l’éditeur visuel pour obtenir son UUID d’équipement. Remplacez celui de l’exemple. Le filtre initial affiche les équipements hors ligne.

```yaml
type: custom:network-center-tree-card
root: "00000000-0000-0000-0000-000000000001"
status: offline
```

<a id="yaml-diagram"></a>

### Schéma du réseau · YAML

Affichez un schéma compact avec les noms. Pour y ajouter le marqueur Internet, sélectionnez une passerelle sans parent dans le champ Passerelle WAN de l’éditeur.

Quand le schéma dispose de moins de 500 px, il affiche d’abord les routeurs, les bornes et les branches qui les relient. Au zoom par défaut, le schéma replié tient dans la largeur de la carte, pastilles comprises. L’arbre se lit en lignes indentées, replié ou non, avec le nom et la pastille de connexion côte à côte ; il tient dans la largeur de la carte et défile vers le bas au lieu de rapetisser. Sélectionnez **+N** pour voir les équipements rattachés à une branche, puis **−** pour les replier. Au zoom par défaut, les noms mesurent au moins 14 px et le texte des pastilles au moins 12 px. Chaque branche conserve son état pendant les mises à jour. La recherche et les filtres révèlent les équipements correspondants dans les branches repliées.

Sur une carte étroite, le schéma garde une orientation de haut en bas quand il tient en largeur. Pour un arbre très ramifié, il place les équipements de même niveau sur des lignes distinctes si cela réduit le défilement horizontal. Le zoom et le défilement restent disponibles.

Sur une carte large, un schéma de gauche à droite plus haut que la carte replie les appareils d’extrémité de chaque parent en groupes qui donnent leur nombre et ceux qui ne répondent pas ; un groupe déplie ses appareils à côté de lui, et **Tout déplier** ouvre tous les groupes.

```yaml
type: custom:network-center-diagram-card
orientation: auto
fullscreen: true
compact: true
labels: name
```

<a id="yaml-wifi"></a>

### Wi-Fi · YAML

Affichez une famille d’équipements. Remplacez Caméras par le nom exact de votre famille, ou supprimez la ligne pour toutes les afficher.

```yaml
type: custom:network-center-wifi-card
family: Caméras
```

Un client dont Home Assistant connaît le signal montre son niveau et sa valeur en dBm sur sa tuile, et la carte propose alors de trier chaque borne par signal le plus faible et de ne garder que les clients au signal faible : voir [Qualité du lien](user-guide.md#qualité-du-lien). Un signal qui n’a pas été mesuré de nouveau depuis 15 minutes est marqué comme ancien sur sa tuile, et les niveaux suivent les [seuils](user-guide.md#seuils) de la Configuration. Ajoutez `sort_by: signal` (**Tri dans chaque groupe → Signal le plus faible** dans l’éditeur visuel) pour ouvrir la carte dans cet ordre :

```yaml
type: custom:network-center-wifi-card
sort_by: signal
```

<a id="yaml-incidents"></a>

### Incidents · YAML

Ouvrez la carte sur les incidents critiques. Masquez le bandeau réseau si la carte est placée sous une synthèse du foyer.

```yaml
type: custom:network-center-incidents-card
severity: critical
show_network_status: false
```

<a id="yaml-conflicts"></a>

### Incohérences réseau · YAML

Consultez les écarts sous un titre natif du tableau de bord. Sélectionnez une ligne pour ouvrir les observations.

```yaml
type: custom:network-center-conflicts-card
show_header: false
```

<a id="yaml-summary"></a>

### Synthèse du foyer · YAML

Choisissez les deux capteurs accessibles au compte du foyer. Remplacez ces identifiants par ceux de votre instance si Home Assistant en a attribué d’autres.

```yaml
type: custom:network-center-summary-card
lan_entity: sensor.ha_network_center
wan_entity: sensor.ha_network_center_wan
```

### Composer un tableau de bord avec les sections Home Assistant

Ajoutez trois cartes **Tuile** indépendantes dans une section. Choisissez le capteur du réseau local, celui d’Internet et le nombre d’incidents actifs. Chaque tuile dispose de l’éditeur, des actions et des règles de visibilité de Home Assistant. Une tuile peut aussi afficher le capteur d’état d’un équipement ou d’une branche.

Dans une deuxième section, ajoutez un titre natif puis la carte Schéma. Activez **Schéma compact** et désactivez **Afficher l’en-tête de la carte** pour ne garder qu’un titre. Placez la carte Incidents sous le compteur et réglez sa visibilité sur un nombre d’incidents supérieur à zéro. Le panneau latéral reste accessible séparément pour explorer et administrer le réseau.

[Exemple YAML de tableau de bord complet](../examples/network-sections.yaml). Pour un tableau existant, ajoutez uniquement les cartes souhaitées. Adaptez les identifiants si les entités ont été renommées. Les tuiles utilisent les droits du compte sur les capteurs. Le schéma et le détail des incidents nécessitent un compte administrateur.

![Fiche équipement sur grand écran](../screenshots/tree-detail-fr.jpg)

## Suivre un incident

[English](../cards.md#follow-an-incident)

Ouvrez le NAS pour voir son chemin physique et ses détails. Ouvrez Incidents pour consulter la cause et le nombre d’équipements touchés. Dans les cartes et le panneau latéral, l’arbre, les clients Wi-Fi et les incidents défilent indépendamment de leur en-tête et des filtres. La fiche s’ouvre à droite si la largeur le permet, ou dans une fenêtre dédiée sur une carte étroite. Le schéma conserve son déplacement et son zoom.



## Incohérences et sources Wi-Fi

[English](../cards.md#network-inconsistencies-and-wi-fi-sources)

La carte `custom:network-center-conflicts-card` liste les écarts à examiner. Sélectionnez une ligne pour consulter la fiche, comparer les SSID actuel et habituel, le BSSID, la liaison déclarée et le parent physique. Quand un [écouteur Wi-Fi](user-guide.md#écouteurs-wi-fi) entend vos radios, la carte commence par les constats sur la sécurité de vos réseaux (un réseau sans mot de passe, un réseau que ses bornes ne protègent pas de la même façon), chacun avec **Vu**.

Dans le panneau latéral, ouvrez **Configuration → Sources réseau → Qui est connecté → Entités Wi-Fi de Home Assistant**. Filtrez par SSID ou BSSID, sélectionnez les entrées désactivées, puis activez la sélection. L’inventaire inclut les attributs des traceurs et affiche la dernière valeur, sa date et les associations configurées. Actualisez après réception des premières mesures. Si le capteur est absent, activez sa publication sur l’appareil source.

La liste contient aussi un client vu sur un réseau, ou sur une bande, que sa borne ne déclare pas : complétez les radios de la borne, ou vérifiez le rattachement du client.

Dans les options de l’équipement, associez son capteur SSID et indiquez éventuellement son SSID habituel. Sur un routeur ou une borne, déclarez les radios et leurs réseaux dans la fenêtre **Radios et réseaux Wi-Fi** de la fiche, ou associez le capteur SSID de sa radio. Un SSID commun à plusieurs bornes peut identifier leur routeur commun. La borne précise exige une autre observation.

La vitesse Ethernet déclarée apparaît dans les pastilles de la liste, de l’explorateur et de la carte ; le Schéma la masque par défaut. Réglez `show_link_speed` pour imposer l’un ou l’autre comportement. La carte Wi-Fi liste des clients sans fil et n’a pas de vitesse à afficher : son éditeur ne propose pas ce réglage. La fiche affiche aussi la vitesse déclarée lorsqu’elle est configurée.

### Fiche dans un pop-up

Avec Bubble Card, donnez à la carte qui liste les équipements `tap_action: {action: navigate, navigation_path: "#reseau"}` et `share_selection: true`, puis placez une carte Centre réseau avec `share_selection: true` dans un pop-up Bubble Card dont le hash est `#reseau`. Un toucher ouvre le pop-up sur l’équipement choisi. Le pop-up et sa mise en page relèvent de Bubble Card ; le Centre réseau fournit seulement l’action et la sélection partagée.

```yaml
type: custom:network-center-tree-card
tap_action:
  action: navigate
  navigation_path: "#reseau"
share_selection: true
```
