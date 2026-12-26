# Coaching (bêta)

Un plan d’entraînement en temps, construit par des règles (aucune IA dans sa construction ; depuis le 4 décembre
2026, un athlète qui l’active peut le faire ajuster par une IA, bornée par ces règles : « L’ajustement par une IA »),
que l’athlète suit séance après séance et
qu’un coach peut suivre avec elle. Demande du propriétaire, 21 novembre 2026 : « super interactif, avec un retour
sur le ressenti, quelque chose de simple, graphique, efficace, avec un calendrier synchronisé ».

Les règles sont déterministes (l’ajustement par une IA, pour qui l’active, est borné par elles) : les mêmes réponses, les mêmes activités et le même jour donnent le même plan. Les règles
sont des constantes de `app/services/coaching_plan.py` (fonctions pures), épinglées une à une dans
`tests/test_coaching_plan.py`.

**Chaque règle porte son étude, ou dit qu’elle n’en a pas** (propriétaire, 22 novembre 2026 : « Toute les séances
étude choix que tu fais doivent être basé sur des études scientifiques »). Trois marques, dans cette page comme
dans le code :

| Marque | Ce qu’elle dit |
|---|---|
| Une étude seule (« Frandsen 2025 ») | La valeur est celle de l’étude. |
| **(H) chiffre** | Un chiffre de PaceForge. Soit une étude appuie le principe et aucune ne fixe le chiffre : l’étude est citée, et la ligne dit pourquoi ce chiffre. Soit aucune étude n’existe : la ligne dit « aucune étude ». |
| **choix pratique** | Pas une décision d’entraînement : jusqu’où écrire le plan, un arrondi, une lecture stable, une marge dans l’agenda. |

Les études d’entraînement fixent rarement un chiffre : beaucoup sont petites, courtes, faites sur des cyclistes ou
des athlètes de haut niveau. Cette page dit ce que chacune a trouvé et sur qui, pas davantage. Les références
complètes, avec leur DOI, sont en bas de page (« Sources ») ; chacune a été ouverte et lue le 22 novembre 2026.

## Qui y a accès

**Tous les comptes**, sur le site et dans l’app, depuis le 21 novembre 2026 (propriétaire : « Non rajoute à tout le
monde »). La fonction garde sa pastille « bêta ». Elle avait d’abord été livrée le même jour en bêta fermée, pour
des comptes listés.

Un seul interrupteur reste, `COACHING_BETA_USERS` :

| Valeur | Effet |
|---|---|
| `*`, vide ou absent (**par défaut**) | Chaque compte connecté a Coaching. |
| Des e-mails séparés par des virgules (la casse ne compte pas) | Seuls ces comptes l’ont ; pour les autres, la fonction n’existe pas. Un coach doit lui aussi être dans la liste. |
| `off` (ou `0`, `false`, `non`, `no`, `none`), sans e-mail | **La fonction n’existe pas** : toutes les routes `/coaching…` répondent 404 (le flux calendrier aussi), aucun onglet, aucune carte, aucune ligne dans la politique de confidentialité, aucune tâche planifiée. |

- Une valeur vide vaut « tout le monde », partout : Coolify avait gardé la valeur vide de la bêta fermée et
  éteignait la fonction en silence (21 nov.). Pour éteindre, écrire `off`.
- Chaque requête d’un coach revérifie le lien athlète → coach et que l’athlète a toujours Coaching : sinon 404.
- La variable se lit au démarrage du worker pour la tâche quotidienne (comme tout réglage : un redéploiement), et à
  chaque requête pour le reste.
- **Un compte qui n’ouvre jamais Coaching ne coûte rien** : aucune ligne n’est créée avant « Créer mon plan », et la
  tâche quotidienne ne parcourt que les plans qui existent.

**Sur le site** : un onglet « Coaching », le deuxième, après Santé et avant Courses et Activités (en-tête et barre
du bas ; ordre du propriétaire, 25 nov. 2026).

**Dans l’app** (à partir de la version 1.1.0) : un onglet natif « Coaching », dans le même ordre que le site (le
quatrième dans les versions installées avant le 25 novembre 2026), qui ouvre `/coaching`. `tabForUrl` lui associe `/coaching` et `/coaching/…` ; il garde son dernier écran (la
page d’un athlète suivi, par exemple) comme les autres onglets. Il se charge comme Courses, par un chargement complet
du document : la navigation « douce » de l’app n’existe qu’entre Santé et Activités, dont les pages se remplacent
sur place. Tirer vers le bas recharge la page, qui relit le plan (le jour, les nouvelles activités) ; ce geste ne
lance aucune synchronisation du téléphone ni des montres, et n’existe pas sur « Refaire le plan » (un formulaire).

**Ce que l’app annonce.** L’app injecte dans chaque page `window.paceforgeNativeCoaching = 1` et la classe
`pf-native-coaching` sur `<html>` (`mobile/src/navigation.ts`, `appShellScript`, à côté de `pf-native-refresh`). Les
pages en déduisent, en CSS seulement (`interface.css`) :

| Où la page s’affiche | Carte « Coaching » en haut d’Activités | Retour « ‹ Activités » | « S’abonner au calendrier » |
|---|---|---|---|
| Le site (un navigateur) | non : l’onglet du menu y mène | non | oui |
| L’app avec l’onglet (`pf-native` et `pf-native-coaching`) | non | non | oui : l’app passe le lien au système |
| Une app installée avant l’onglet (`pf-native` seul) | **oui** : ses trois onglets sont fixes, c’est son entrée | **oui** | non : elle ignore ce lien ; l’adresse se copie |

Une app plus ancienne continue donc de fonctionner comme à la première livraison : `/coaching` s’y ouvre dans la
WebView, l’onglet « Activités » reste sélectionné.

Éteindre la fonction, ou la restreindre à une liste, ne retire pas l’onglet natif d’une app déjà installée : il
ouvre alors « Écran indisponible » (404) pour un compte qui ne l’a pas.

## Les réponses de départ

Demande du propriétaire, 22 novembre 2026 : « Regarde l’ux de fond en comble pour le coaching fait quelque chose de
visuel out of the box facile à utiliser et simple ».

**Un écran, un plan déjà proposé.** Toutes les réponses arrivent remplies et « Créer mon plan » est actif tout de
suite ; l’athlète ajuste si elle veut.

| Réponse | Ce qui est proposé | Comment elle se change |
|---|---|---|
| **Intention** | « Préparer une course » quand une course est à venir, sinon « Progresser » ; sur « Refaire le plan », l’intention du plan (voir « Les profils »). | Trois cartes, un toucher : « Garder la forme », « Progresser », « Préparer une course ». |
| **Objectif** (pour « Préparer une course ») | La prochaine course à venir de l’athlète (un parcours à pied avec une date) ; sans course : « Progresser, sans course » (un bloc glissant de 12 semaines (H) qui se prolonge de lui-même). | Une carte par course, « Nouvelle course » (voir plus bas), et « Progresser, sans course ». |
| **Jours disponibles** (de 2 à 6) | Les jours où l’athlète court vraiment (voir plus bas) ; sans habitude : mardi, jeudi, dimanche (H, `DEFAULT_DAYS` : à 2 h par semaine, chaque jour porte une séance). | Sept pastilles, **sous les barres de la semaine** : un toucher ajoute ou enlève un jour. |
| **Jour de la sortie longue** | Le jour qui porte le plus souvent sa plus longue sortie de la semaine, s’il est parmi les jours proposés ; sinon dimanche, sinon le dernier jour proposé. | Une liste, qui ne propose que les jours choisis. |
| **Volume de départ** | La médiane des minutes de course des 4 dernières semaines complètes (famille « course » de `sante_training.load_family` : route, trail, tapis ; semaines du lundi au dimanche à l’horloge de l’athlète), arrondie à 5 min. Sans historique : 2 h (H). | Une liste (de 1 h à 15 h) ; sans historique, cinq choix : 1 h, 2 h, 3 h, 4 h, 5 h et plus (H). |

**Le niveau n’est pas une réponse** : il est lu dans l’historique, jamais affiché (depuis le 26 novembre 2026) ;
sa règle est dite dans « Comment ça marche » (voir « Les profils »).

**De 2 à 6 jours**, donc un jour de repos au moins. (H) chiffre. Le principe : chez 446 athlètes d’endurance de haut niveau, moins de 2 jours de repos par semaine allait avec 5,2 fois plus de blessures de surmenage (Ristolainen 2014 — une seule étude, rétrospective, par questionnaire). Son seuil est deux jours ; PaceForge en impose un et laisse le sixième jour au choix de l’athlète : c’est moins strict que l’étude, et dit ici. Le minimum de 2 jours est un choix pratique (une sortie longue et une autre séance) ; l’ACSM recommande 3 jours ou plus à intensité soutenue (Garber 2011).

« Quand peux-tu courir ? » (Matin, Midi, Soir) n’est plus demandé ici : la question ne sert qu’avec un agenda relié,
et elle vit dans « Mon agenda ».

**Les jours habituels** (`app/services/coaching_start.py`, pur ; tout est (H)). Sont lues les sorties de course des
8 semaines avant aujourd’hui (`HABIT_WEEKS`) ; deux sorties le même jour comptent pour un jour.

| Règle | Valeur |
|---|---|
| Une habitude | Au moins 4 jours de course sur la période (`HABIT_MIN_RUNS`), sur au moins deux jours de la semaine différents. Sinon : la semaine par défaut. |
| Combien de jours | Le nombre habituel de jours de course dans une semaine (la médiane des semaines où l’athlète a couru), tenu entre 3 et 5 (`HABIT_DAYS`) ; moins si elle n’a couru que sur moins de jours différents. |
| Lesquels | Les jours de la semaine le plus souvent courus ; à égalité, celui qui porte le plus de minutes, puis le premier de la semaine. |
| La sortie longue | Le jour qui a le plus souvent porté la plus longue sortie de sa semaine, s’il est parmi les jours retenus ; sinon dimanche, sinon le dernier jour retenu. |

Ce n’est pas une règle d’entraînement : seulement ce qui est coché à l’ouverture. Le plan reste fait par
`coaching_plan` à partir des jours que l’athlète valide.

**L’aperçu : « Ta première semaine ».** Sept colonnes, une barre par séance, haute comme sa durée (écrite au-dessus),
de la couleur de son type, et une légende des types présents. C’est la **première semaine complète** du plan : la
semaine en cours un lundi, la suivante les autres jours (la seule semaine qui reste avant une course cette
semaine-là). Sous le bouton, la première séance à venir : « Première séance aujourd’hui : Séance 45 min ».

- **Il dit vrai.** Les séances sont celles du générateur lui-même (`coaching_view.first_week` appelle
  `coaching_plan.build`, l’appel que fait `sync` pour un plan créé à l’instant), sur le même temps de course que le
  plan (`coaching.first_goal` : la lecture de la page de la course). Un jour choisi qui ne porte aucune séance cette
  semaine-là se voit sur le dessin ; la phrase « Samedi reste libre cette semaine-là. » est retirée le 8 décembre 2026
  (propriétaire : texte inutile).
- **Il réagit.** À chaque changement (un jour, la sortie longue, le volume, l’objectif), la semaine est redessinée
  sur place (htmx, `GET /coaching/apercu`).
- **Il n’écrit rien.** La route ne fait que lire : aucun plan, aucune séance, rien sur un plan existant. La
  prédiction d’une course, qui lit tout le tracé, est celle que le plan a déjà gardée pour la journée, sinon elle est
  calculée une fois par processus, course et jour.
- Toujours répondue 200 : des réponses qui ne font pas un plan le disent à la place du dessin. Hors de 2 à 6 jours,
  le bouton attend et la ligne sous les jours dit pourquoi (« Garde un jour de repos : 6 jours au plus. », « Choisis
  au moins 2 jours. »). Un formulaire refusé répond lui aussi 200 : l’app remplace tout document répondu 4xx par
  « Écran indisponible ».
- Sans JavaScript, le formulaire s’envoie tel quel ; l’aperçu reste celui de l’ouverture.
- **Les séances dures de chaque semaine ne sont pas demandées ici** (propriétaire, 8 décembre 2026) : elles s’ajoutent
  dans le calendrier (voir « Les séances de chaque semaine »). Sur « Refaire le plan », celles du plan restent, la
  semaine dessinée les suit, et une réponse qu’elles ne permettent pas est refusée avec sa raison.
- Sur « Refaire le plan », l’aperçu montre ce que le générateur ferait des nouvelles réponses : les séances faites,
  passées ou modifiées par une personne restent, et un agenda relié peut encore déplacer une séance.

Ouvert depuis la page d’une course (« Préparer cette course avec Coaching »), l’écran arrive avec cette course
choisie.

« Refaire le plan » rouvre cet écran avec les réponses du plan (jamais celles de l’habitude) et le volume recalculé :
la semaine en cours redevient la semaine 0, ce que le ressenti avait changé est oublié ; les séances faites, passées
ou modifiées par une personne restent. Celles que l’IA avait ajustées pour l’ancien plan sont réécrites aussi
(`coaching.forget_ai`) : gardées, elles laissaient les deux semaines à venir comme avant, quel que soit le nouveau
volume. L’IA peut les ajuster de nouveau ensuite.

## L’objectif et le temps de course

Demande du propriétaire, 21 novembre 2026 : « Tu fais bien le lien entre les objectifs, les estimations de temps et
le coaching ? »

Le plan se règle sur le **temps de course attendu**, lu à **une seule source** : la page de la course
(`routers/simulator.race_times`, la lecture même de la page, `_page_times`). Dans l’ordre :

| Ce que la page de la course a | Ce que le plan prend | Ce que l’en-tête de Coaching dit |
|---|---|---|
| Un temps visé posé par l’athlète | Ce temps | « Temps visé 6h30 » |
| Pas d’objectif | L’**estimation du simulateur** pour cet athlète : le temps d’arrivée à son niveau, avec la chaleur et les arrêts prévus, à la minute — le chiffre « Estimation » de la page | « Estimation 7h10 » |
| Aucune prédiction (une course sans tracé, ou une lecture qui échoue) | Le temps enregistré sur la course, sinon l’approximation de `race_prep.expected_s` (distance et D+) | « Objectif … », sinon « Environ 7h00 » |

- Le temps est dit **une fois**, dans l’en-tête, à côté du nom de la course, avec le lien vers sa page (pour un
  coach : les mêmes mots, sans lien). La carte du jour de la course ne le répète pas.
- Coaching n’a **aucun second estimateur**. Une prédiction lit tout le tracé : elle est gardée sur le plan pour la
  journée (`coaching_plans.goal_state`) et relue quand la page de la course a enregistré quelque chose (date,
  objectif, distance, D+, départ, dernière modification de la course) ou que le jour a changé (le niveau de
  l’athlète fait bouger l’estimation).
- **Le plan suit la course** : un objectif, une date ou une distance changés sur la page de la course déplacent les
  séances à venir que personne n’a modifiées, à la lecture suivante du plan (la page, celle du coach, la tâche
  quotidienne). Les séances modifiées, faites ou passées restent.
- **La courbe du temps prévu** (24 décembre 2026) : la dernière estimation de chaque semaine est gardée
  (`goal_state.history`, 60 semaines au plus) et dessinée sous le nom de la course dès deux semaines : la ligne descend
  quand le temps baisse, le temps visé est en pointillé quand il est à moins de 10 %. Une autre course, ou un tracé d’une
  autre longueur, repart de zéro ; rien n’est recalculé pour le passé. L’athlète seul la voit (`coaching_view.goal_curve`).
- Les règles lisent ce temps **au quart d’heure** (choix pratique, `RACE_TIME_STEP`) : une estimation qui bouge
  d’une minute d’un jour à l’autre ne réécrit pas les semaines. La séance « Course » garde le temps exact.

**Sur la page de la course**, une ligne discrète : « Plan de coaching · semaine 5 sur 12 » quand cette course est
l’objectif du plan (vers `/coaching`) ; « Plan de coaching · enchaîne après MaXi » pour la course qui suit celle
du plan, que le plan préparera ensuite (voir « La course passée, une autre après elle ») ; sinon, pour une course à
pied à venir, « Préparer cette course avec Coaching » (vers l’écran de départ, cette course choisie). Rien pour une course passée, un autre sport, ou un
compte sans Coaching.

**Le dénivelé d’un trail** (`climb_target`). Le principe : courir en côte est une capacité à part. Chez des
coureurs de montagne, le coût énergétique en côte ne se déduit pas de celui du plat (Balducci 2016, 10 coureurs) ;
sur un trail de 27 km, l’économie de course sur une pente de 10 % et l’endurance musculaire locale prédisent la
performance bien mieux que le modèle classique sur le plat (Ehrström 2018, 9 coureurs). Aucune étude ne fixe
combien de dénivelé viser à l’entraînement : la règle qui suit est (H) chiffre — celui de la course elle-même,
approché par paliers. Pour une course de trail, la sortie longue et la séance de côtes
longues portent un dénivelé à viser : le D+ par heure de la course (D+ ÷ temps attendu, tenu à 500 m/h au plus,
`CLIMB_RATE_CAP`) × la durée de la séance × la part de la semaine. Cette part part de 60 % (`CLIMB_START`) la
première semaine et monte par pas égaux jusqu’à 100 % la dernière semaine avant l’affûtage ; elle reste entière
ensuite. Arrondi à 50 m ; rien sous 100 m (`CLIMB_MIN`). Affiché « Vise +600 m » sur la carte de la séance, « Vise
+600 m de dénivelé. » dans la description du flux calendrier, et, une fois la sortie enregistrée, contre son propre
dénivelé (« +470 m sur +600 m visés »). Une course sur route, ou un plan sans course : aucun.

**Les descentes d’un trail** (`with_climb`, 22 décembre 2026, issu de l’inventaire scientifique). Les descentes
abîment les cuisses (travail excentrique : perte de force qui dure 4 à 5 jours, courbatures à 24–48 h) ; la
protection la plus efficace est d’avoir déjà couru en descente avant la course (Bontemps 2020, revue). Chaque séance
qui porte un dénivelé à viser dit donc « descentes courues » ; dans les 5 jours avant la course
(`DESCENT_EASE_DAYS`, la durée de la perte de force), elle dit « descentes en souplesse ». Affiché après le
dénivelé : « vise +600 m, descentes courues ». Un plan écrit avant reste tel quel jusqu’à sa régénération.

**Une course ajoutée depuis le plan** (22 novembre 2026, refait le 25 décembre 2026). Propriétaire : « on a mis une
course en objectif et elle n’est pas dans course ça n’a pas de sens non ? ». Une course est **une seule chose** :
« Nouvelle course », sur l’écran de départ, crée la même course que « Nouvelle course » sur « Mes courses »
(une `Route` sans tracé, `services/plain_race` ; docs/page-de-course.md › « Une course sans GPX »), et le plan la vise.

- **Le même formulaire** : Trail ou Route (un plan vélo ne le demande pas : sa course est à vélo), nom, date, distance
  (5 km, 10 km, semi, marathon en un toucher), D+ sauf sur route, et un temps visé facultatif. Les champs s’ouvrent
  sous l’option une fois choisie (toujours visibles sans JavaScript) ; le bouton attend un nom, une date et une
  distance ; un refus répond 200, les champs remplis à nouveau, et rien n’est créé. L’aperçu de la semaine n’écrit rien,
  et ne passe en rouge que pour une vraie erreur, pas pour une course en cours de saisie.
- **Le temps du plan** : le temps visé (« Temps visé 52 min »), sinon l’approximation de `race_prep.expected_s`
  (« Environ 55 min » : 11 km/h sur route). Aucun second estimateur. Le GPX ajouté sur la page de la course donne
  ensuite l’estimation, sans refaire le plan.
- Le même formulaire envoyé deux fois ne crée qu’une course (`coaching.keep_race`).
- Les courses gardées avant sur le plan seul (`race_name`, `race_date`, `race_km`, `race_target_s`) sont passées dans
  « Mes courses » par la migration `f8b0c2d4e6a7` ; ces colonnes restent, vides.
- Changer d’objectif ou arrêter le coaching laisse la course dans « Mes courses ». La supprimer là la retire du plan :

**La course supprimée, ou passée.** Quand la course du plan est supprimée (ou perd sa date), ou que son jour est
derrière, le plan devient « Progresser, sans course » **à partir de la semaine suivante** : le lundi après la
course, ou après la semaine où la suppression est vue. Ce lundi devient la semaine 0 (le volume de départ, puis la
progression) ; les séances de la semaine en cours restent telles quelles, la séance « Course » d’une course
supprimée est retirée. Une ligne le dit jusqu’à la fin de cette première semaine : « Trail des Crêtes est derrière
toi : dès lundi, le plan continue sans course. » ou « … n’est plus dans tes courses : … ».

**La course passée, une autre après elle : le plan enchaîne.** Demande du propriétaire, 21 décembre 2026 (une
MaXi fin mai, puis l’UTMB fin août : « comment faire depuis l’application ? »). Quand la course du plan est derrière
et qu’une autre course à pied datée suit dans « Mes courses », le plan prépare **la première d’entre elles**, sans
rien demander, à partir du lundi après la course (la semaine 0, comme ci-dessus). Cette semaine 0 est une **semaine
de récupération** (`coaching_plan.RECOVERY`) : footings faciles seulement, aucune séance de qualité, à
`RECOVERY_FACTOR` du volume de départ, (H) 60 %. Après l’UTMB (166 km), l’essentiel de la fonction neuromusculaire
était revenu en 9 jours et la créatine kinase proche de sa valeur de départ au 9e jour ; la force maximale a mis
16 jours (Millet 2011, 11 coureurs suivis) : la fin de la semaine de course et cette semaine couvrent ces 9 jours ;
aucune étude ne fixe le volume de cette semaine. Ensuite la progression repart du volume de départ (+10 % par
semaine), puis le spécifique et l’affûtage de la nouvelle course. La ligne de l’en-tête le dit pendant cette
semaine : « MaXi est derrière toi : dès lundi, une semaine de récupération, puis le plan prépare UTMB. » Une course
supprimée ne fait pas enchaîner (le plan continue sans course) ; une course à vélo ou passée ne compte pas.

## Les profils

Demandes du propriétaire, 22 novembre 2026 : « Toute les séances étude choix que tu fais doivent être basé sur des
études scientifiques » ; « il faut également adaptés les études au profils des athlètes quelqu’un qui cherche à
courir pour garder la forme ou pour performer par exemple ». La revue qui fonde cette section a été faite le même
jour ; chaque référence est dans « Sources » avec son DOI.

**Ce que la littérature permet, dit d’abord.** Aucune étude lue n’a comparé des profils d’athlètes sur une décision
d’entraînement. Ce qu’elle donne : des recommandations de santé pour qui court pour la santé ; une épidémiologie des
blessures qui sépare les débutants des autres ; quelques essais chez des coureurs amateurs, souvent petits ; beaucoup
d’essais chez des coureurs entraînés — la population sur laquelle les règles d’avant avaient été construites. Les
règles d’avant sont donc, en fait, celles de « performer ». Chaque règle de profil ci-dessous **retire ou retient de
la charge** par rapport à elles ; aucune n’en ajoute sur une preuve mince.

### Trois intentions, un toucher

L’écran de départ propose trois cartes, une icône et un mot chacune ; la phrase de celle qui est choisie s’affiche
dessous. Rien d’autre n’est demandé.

| Intention | La phrase affichée | Les règles |
|---|---|---|
| **Garder la forme** | « On garde ton rythme : le même volume chaque semaine, et une séance un peu rythmée. » | Voir le tableau suivant. Aucune course. |
| **Progresser** | « Ton volume monte peu à peu, une semaine sur quatre plus légère, avec une séance de qualité par semaine. » | Les règles du plan, avec **une** séance de qualité par semaine au plus. Aucune course. |
| **Préparer une course** | « Le plan mène à ta course : il monte, puis s’allège les deux dernières semaines. » | La course choisie (une course de « Mes courses », ou ajoutée ici). **Pour finir** quand elle n’a pas de temps visé, **pour performer** quand elle en a un : lu, jamais demandé (ci-dessous). |

Par défaut : « Préparer une course » avec la prochaine course quand il y en a une, sinon « Progresser ». « Préparer
une course » sans course ouvre directement « Nouvelle course ».

**« Garder la forme »** — `HOLD`, `rule_set`. Population : des adultes de la population générale ; les études de
maintien portent sur de jeunes adultes qui venaient de s’entraîner fort, pas sur un joggeur de longue date.

| Règle | Valeur | Source |
|---|---|---|
| Le volume | Celui de l’athlète, **chaque semaine**, sans hausse ; sous 75 min, +10 % par semaine jusqu’à 75 min, puis tenu. Jamais sous la base, pas de plafond. | (H) chiffre `FORME_FLOOR`, `FORME_GROWTH`. L’OMS recommande 150 à 300 min d’activité modérée ou 75 à 150 min d’activité intense par semaine, « un peu vaut mieux que rien » (Bull 2020, texte intégral) : 75 min est la lecture basse de cette bande, et le choix est le nôtre. Les coureurs avaient une mortalité plus basse quelle que soit la dose, déjà sous 51 min ou à 1–2 sorties par semaine (Lee 2014, 55 137 adultes) ; aucune relation dose-réponse parmi les coureurs (Pedisic 2020, méta-analyse, 232 149 adultes). Rien ne justifie donc de pousser vers plus de volume pour la santé. La forme se maintient avec moins de volume tant que l’intensité reste : VO2max tenu 15 semaines à 2 jours par semaine (Hickson 1981) ou avec des séances raccourcies de 40 à 26 ou 13 min (Hickson 1982), **pas** quand l’intensité baisse d’un tiers (Hickson 1985) ; revue narrative : jusqu’à 15 semaines avec 2 séances par semaine « tant que l’intensité est maintenue », données insuffisantes chez les athlètes (Spiering 2021). |
| Semaine allégée | Aucune. | (H) chiffre `FORME_LIGHT`, **aucune étude** : la charge ne monte pas, il n’y a rien à absorber. Une simplification, pas un résultat. |
| Séance de qualité | Une par semaine (à partir de 3 jours ; 2 jours : voir « Deux jours par semaine »), **à son plus petit nombre de répétitions**, sans « une de plus toutes les 2 semaines » : fartlek, côtes courtes, seuil à tour de rôle. | (H) chiffre `FORME_REPS`. Garder l’intensité est ce qui tient la forme (Hickson 1985 ; Spiering 2021) ; pour un joggeur, ce que ces études ne disent pas, c’est s’il lui faut des intervalles : la séance reste courte. Elle peut devenir un footing sans conséquence. |
| Sortie longue | La plus longue séance reste l’habitude : 1 h 30 au plus. | (H) chiffre `FORME_LONG_CAP`, **aucune étude** : l’OMS n’exige aucune séance longue (toute durée compte, Bull 2020). Elle reste comptée comme un jour dur pour le placement (la revue proposait de ne plus la compter ; la garder rend « jamais deux jours durs de suite » vrai pour tous les plans, et n’ajoute rien). |
| Phase | « Entretien », un bloc glissant de 12 semaines. | choix pratique |
| Ce qui ne change pas | La règle « une séance » (Frandsen 2025), les 20 % d’efforts durs au plus, le ressenti, la forme, jamais deux jours durs de suite. | — |

**« Pour finir » ou « pour performer »** — `aim`. Une course est préparée « pour performer » quand elle a un temps
visé (l’objectif de sa page), « pour finir » sinon (l’estimation du
simulateur n’est pas un objectif). L’écran le dit sous la course : « Sans temps visé, une seule séance de qualité par
semaine : le reste en aisance. » ou « Avec un temps visé : jusqu’à deux séances de qualité par semaine, à partir de
5 jours et 4 h. »

| Règle | Pour finir, et « Progresser » | Pour performer | Source |
|---|---|---|---|
| Séances de qualité | **Une** par semaine au plus, même à 5 jours et 4 h | Jusqu’à deux (5 jours et 4 h), comme avant | **Aucune étude** ne compare « finir » et « performer » : c’est un choix de PaceForge, dans le sens qui retire de la charge. Le raisonnement : sur 151 813 marathons, le temps passé en intensité est à peu près le même à tous les niveaux, les plus rapides ajoutent du volume facile (Muniz-Pumares 2025, observationnel, marathon) ; sur 100 km, le volume prédit mieux l’allure que la vitesse à l’entraînement (Tanda & Knechtle 2015). Une seconde séance intense est l’ajout le moins appuyé pour qui n’a pas de temps à viser. |

**Ce qui n’est pas fait** (la revue le déconseille) : pas de plafond de volume « pour la santé » (la courbe en U
repose sur une poignée de coureurs, Schnohr 2015 ; aucun excès de risque à dix fois le minimum, Arem 2015) ; pas de
« 80/20 » comme cible (les répartitions testées chez des amateurs font aussi bien les unes que les autres) ; pas de
consigne de descente ni de phrase sur le sommeil pour l’instant (hors du périmètre de ce changement). Le renforcement
est dans le plan depuis le 24 décembre 2026 (« Le renforcement »).

### Le niveau, lu dans l’historique

**Jamais demandé** (`read_level`, pur). PaceForge connaît le temps de course, la fréquence et la plus longue sortie,
pas la VO2max : le niveau est un niveau d’**habitude d’entraînement**. Il lit les 12 dernières semaines complètes
(du lundi au dimanche, la semaine en cours exclue) : les sorties enregistrées et les séances cochées « Fait » sans
sortie ; deux sorties le même jour comptent pour un jour.

| Niveau | Règle | Source |
|---|---|---|
| **Débutant** | Moins de 8 des 12 semaines avec une sortie, **ou** une semaine médiane sous 75 min | (H) chiffre `NOVICE`. Les seuils sont les nôtres ; ils visent les « débutants » et les « reprises » des études de blessures : les débutants se blessent environ deux fois plus par heure de course que les coureurs amateurs (Videbæk 2015, méta-analyse de 13 études : 17,8 contre 7,7 pour 1 000 h ; Kemler 2018, 4 621 coureurs, débutants = moins de 12 mois de course : 8,78 contre 4,24) ; « 0 à 2 ans d’expérience » et « reprise » vont avec plus de blessures chez les hommes (van der Worp 2015, revue de 15 cohortes). 75 min : le bas de la bande intense de l’OMS (Bull 2020). |
| **Entraîné** | Au moins 10 des 12 semaines avec 3 sorties ou plus, **et** une semaine médiane de 4 h ou plus, **et** une sortie d’1 h 30 ou plus | (H) chiffre `TRAINED`. Au-dessus d’une VO2max de 50, moins de 3 séances par semaine ne l’améliorent plus (Wenger & Bell 1986, revue ancienne) ; 4 h est le seuil déjà utilisé pour deux séances de qualité (`TWO_QUALITY`), environ 40 km par semaine à 6 min/km : le bas de la bande du milieu des marathoniens de Fokkema 2020, près des 45 km moyens de Muniz-Pumares 2025. |
| **Régulier** | Tout le reste | Le « coureur amateur » des essais. |
| Aucune sortie enregistrée | Le volume annoncé : moins de 2 h par semaine → débutant, 2 h ou plus → régulier ; **jamais** « entraîné » sans semaines enregistrées | choix pratique `NOVICE_NO_HISTORY` |

**Ce qu’il faut savoir de ces mots.** L’« entraîné » de PaceForge est le « amateur à modérément entraîné » des
études, pas leur « bien entraîné » (VO2max de 58–60 et plus), où la plupart des essais d’intervalles ont été faits :
un effet mesuré chez eux peut être plus petit, ou autre, ici. Un cadre en six niveaux existe (McKay 2022) ; ses
critères n’ont pas pu être lus (texte intégral inaccessible) : il n’est pas utilisé.

**Ce que le niveau change** (`novice`, `days_used`) — il ne fait **qu’enlever** :

| Niveau | Règle | Source |
|---|---|---|
| Débutant | **Les 8 premières semaines du plan en aisance seulement** (aucune séance de qualité), puis **une** séance de qualité par semaine au plus, à son plus petit nombre de répétitions ; **4 jours de course au plus** parmi les jours choisis (la sortie longue d’abord, puis chaque fois le jour le plus éloigné de ceux gardés) ; une course est préparée **« pour finir »**, même avec un temps visé. Toute intention. | (H) chiffre `NOVICE_EASY_WEEKS`, `NOVICE_MAX_DAYS`. Le principe : l’OMS demande d’augmenter « progressivement la fréquence, l’intensité et la durée » (Bull 2020) ; les adultes peu entraînés progressent déjà par l’endurance continue seule (+4,9 mL/kg/min ; Milanović 2015, 28 essais, 723 adultes de 25 ans en moyenne, peu de coureurs). **Aucune étude ne montre que retenir l’intensité protège un débutant** : progresser en intensité n’a pas blessé plus que progresser en volume (Ramskov 2018, 447 coureurs amateurs). Les 8 semaines copient la phase commune de cet essai — un choix de protocole, pas un résultat ; aucune étude ne fixe 4 jours. Le +10 % par semaine reste le même pour tous : un programme plus lent n’a pas blessé moins de débutants (Buist 2008). |
| Régulier | Rien de plus que l’intention. | — |
| Entraîné | « Progresser » suit les règles complètes (deux séances de qualité à partir de 5 jours et 4 h) ; le reste comme l’intention. | Aucune étude ne distingue régulier et entraîné sur une décision d’entraînement : à tous les niveaux, le temps dur est le même et les plus rapides ajoutent du facile (Muniz-Pumares 2025). Le seuil de 5 jours et 4 h fait déjà ce travail. |

**Ce que voit l’athlète.** Depuis le 26 novembre 2026 (« supprime le max de texte »), **plus rien à l’écran** : le
niveau est lu et appliqué, sa règle est dite dans « Comment ça marche » (« Ton niveau est lu sur tes 12 dernières
semaines, jamais demandé. Si tu débutes : … »). Avant, une ligne sous l’objectif et en haut de la page disait :
« **Tu débutes** : huit semaines en aisance d’abord, quatre jours de course
au plus. » et dessous ce qui a été lu (« Lu sur tes 12 dernières semaines : 5 avec une sortie, 40 min par
semaine. » ; « Aucune sortie enregistrée ; lu sur ton volume, 1h00 par semaine. ») ; après les 8 semaines : « une
séance de qualité par semaine au plus, courte, et quatre jours de course au plus. ». « **Tu cours régulièrement** : lu
sur tes 12 dernières semaines : 11 avec une sortie, 2h10 par semaine. » ; « **Tu t’entraînes beaucoup** : … 11 avec 3
sorties ou plus … ». **La personne qui suit le plan ne voit jamais cette ligne** : elle voit le plan lui-même.

**Quand il change.** Le niveau est lu, et gardé sur le plan (`coaching_plans.level`, `level_read` : ce qui a été lu
et le jour), **quand le plan est créé et à chaque « Refaire le plan »** ; jamais entre les deux. L’écran de départ
montre la ligne avant que l’athlète confirme : après douze semaines de course régulière, « Refaire le plan » dit
« Tu cours régulièrement » et retire les règles « débutant ». La revue proposait de le relire à chaque lecture du
plan pour qu’il ne puisse que **baisser** de lui-même ; ce n’est pas fait : un historique partiel juste après la
création (une montre reliée depuis trois semaines, des séances cochées à la main) se lirait « débutant » et changerait
d’un coup un plan qui se passe bien, alors que l’adaptation (semaine allégée au ressenti, reprise après deux semaines
manquées) retire déjà la charge quand l’habitude se perd. choix pratique.

### Deux jours par semaine

Le cas du propriétaire : sa compagne veut s’entraîner **deux jours par semaine** pour un 10 km sur route,
« quelquechose de bien et flexible ». Avant ce changement, deux jours donnaient un footing et une sortie longue, rien
d’autre (`QUALITY_FROM_DAYS` valait 3). **Aucun essai « deux sorties par semaine vers un 10 km » n’a été trouvé**, ni
d’essai publié des programmes à fréquence réduite : chaque règle ci-dessous est construite à partir d’études voisines,
et marquée.

| Qui | Séance A | Séance B | Source |
|---|---|---|---|
| Régulier, entraîné (une habitude) | **Une séance avec du rythme** : la séance de qualité de la phase, à son plus petit nombre de répétitions au départ (45 min environ : 15 min faciles, les efforts, 10 min faciles), une répétition de plus toutes les 2 semaines comme ailleurs (sauf « Garder la forme ») | **Une sortie plus longue et facile**, qui grandit d’un pas par semaine de charge | (H) chiffre `QUALITY_FROM_DAYS`, `QUALITY_MIN_WEEK`. Deux séances par semaine améliorent la VO2max des moins entraînés ; au-delà d’une VO2max de 50, il en faut trois (Wenger & Bell 1986, revue ancienne). À faible fréquence, c’est l’intensité qui porte l’effet : 4 × 4 min une, deux ou trois fois par semaine pendant 6 semaines améliorent VO2max et temps d’épuisement à chaque fréquence, le plus à deux et trois, sans bénéfice clair de la troisième (Lenk 2025, 26 adultes actifs, exploratoire, précision limitée selon les auteurs). 132 coureurs amateurs qui remplacent deux de leurs trois sorties par des intervalles courts gagnent 38 s sur 5 km en 8 semaines (Gliemann 2015) ; 18 coureurs modérément entraînés, volume −54 %, 48 s sur 5 km (Gunnarsson 2012) — aucun n’a mesuré un 10 km. La sortie longue reste : quand les séances sont raccourcies, la VO2max tient mais un effort de 2 h baisse de 10 % (Hickson 1982) ; chez des semi-marathoniens, une plus longue sortie au-delà de la distance va avec un meilleur temps (Fokkema 2020). Progresser en intensité n’a pas blessé plus que progresser en volume (Ramskov 2018). |
| Débutant | Footing | Footing un peu plus long ; après 8 semaines, A devient la séance avec du rythme | Comme « Le niveau » : les peu entraînés progressent par l’endurance continue (Milanović 2015) ; les 8 semaines sont les nôtres. |

**Les conditions de la séance avec du rythme**, en constantes : deux séances dans la semaine au moins (**la course
compte pour une** la semaine où elle a lieu) ; une semaine de **75 min ou plus** (les minutes de la course comptent
dans sa semaine) ; pas « débutant » dans ses 8 premières semaines ; et **jamais la veille ni le lendemain d’un autre
jour dur** (la règle « Jours durs » ci-dessus, dimanche et lundi voisins : au moins 48 h après un effort intense,
Stanley 2013). Les 20 % d’efforts durs tiennent d’eux-mêmes : le plus petit nombre de répétitions fait 6 à 16 min
d’effort (la séance « seuil », 16 min, demande une semaine de 80 min ; les autres tiennent dans 75). Un plan fait
avant les profils garde le seuil de 3 jours (`QUALITY_FROM_DAYS_BEFORE`).

**Deux jours voisins** (samedi et dimanche, ou dimanche et lundi). Le générateur n’y met pas de séance avec du
rythme : deux footings la semaine, et une ligne le dit, sur l’écran de départ et en haut de la page de l’athlète :
« Deux jours de suite : la séance rythmée devient un footing. »

**Quand elle déplace une séance à côté de l’autre** (« Déplacer » prend n’importe quel jour) : **rien n’est refusé
ni réécrit** — ce qu’une personne décide reste. Comme pour tout jour dur : pendant le choix, un point marque les jours
voisins d’une autre séance intense ; ensuite la semaine n’en dit rien (le message « Mardi et mercredi : deux jours durs
de suite. » est retiré le 24 décembre 2026, propriétaire : « Retire le message »). Le générateur, lui, n’en fait jamais.

**Le volume.** À deux séances, c’est la **règle « une séance »** qui commande (Frandsen 2025) : la sortie longue
grandit d’un pas de 5 min par semaine de charge (de 30 à 65 min : 7 semaines de charge, 9 à 10 semaines avec la
semaine légère) — l’arithmétique de la règle adoptée, pas le chiffre d’une étude. **Pour une course courte, la sortie longue s’arrête à 1,5 fois le temps de course attendu** (1 h 30 pour un
10 km en une heure ; jamais sous 1 h ; à partir d’une course d’1 h 20, le plafond habituel de 2 h s’applique) : elle
couvre la distance de la course et un peu plus en aisance, ce que Fokkema 2020 associe à un meilleur temps (semi,
transposé) ; le facteur est (H) chiffre `SHORT_RACE_LONG`, **aucune étude** ne le fixe, et il ne vaut que pour un plan
fait avec les profils. À deux jours, **la semaine plafonne à ce que ses deux séances peuvent contenir** (le plafond
de la sortie longue et une séance de 55 min, (H) chiffre `TWO_DAYS_QUALITY`) : sans cela la semaine légère et
l’affûtage ne seraient pas plus légers que les autres. Quand la sortie longue atteint son plafond, la semaine
**demande moins que son objectif** plutôt que de retirer la séance avec du rythme. Une semaine manquée ne coûte rien : la fenêtre de 30 jours garde la dernière sortie longue. Quand la
course est plus proche que ce que la sortie longue peut atteindre, l’écran de départ le dit : « Ta course arrive
vite : ta plus longue sortie atteindra 50 min, moins que le temps de ta course (55 min). »

**L’affûtage** est celui de tous (Bosquet 2007 ; Wang 2023 : des affûtages d’une semaine ou moins améliorent aussi le
temps, davantage après une surcharge) : la semaine J-14 → J-8 garde ses deux séances, plus courtes (les rappels et
une sortie facile, plus courte que la course quand elle tombe dans les 7 derniers jours : 45 min à J-6 pour le 10 km
d’Annecy) ; la semaine de la course garde **une** séance, les rappels, 3 ou 4 jours avant, et la course est
la seconde : c’est ainsi que la fréquence est gardée. Elle demande alors moins que sa bande (les rappels gardent leur
longueur). À moins de 2 h par semaine, **aucune étude ne mesure un affûtage** : on arrive frais, sans promettre de
gain. (H).

**Ce que le plan dit honnêtement**, dans « Comment ça marche » (l’écran de départ le disait aussi jusqu’au
26 novembre 2026) :

- « Deux séances par semaine suffisent pour préparer un 10 km et progresser quand on court depuis peu. » (Wenger &
  Bell 1986 ; Lenk 2025 ; Gliemann 2015 — (H))
- « Pour aller plus loin, c’est une troisième séance, facile, qui aide le plus. » (l’ACSM recommande l’effort
  intense 3 jours par semaine ou plus, Garber 2011 ; au-delà d’un certain niveau il faut trois séances, Wenger &
  Bell 1986 ; les plus rapides sont ceux qui courent plus, surtout en facile : Muniz-Pumares 2025 ; Doherty 2020 —
  observationnels)

Et ce qu’il ne dit ni ne fait : pas « aussi bien que trois ou quatre » (aucun essai ne le montre pour un 10 km) ;
jamais une seconde séance avec du rythme à deux jours (deux séances dures sans rien de facile n’est ce qu’aucun essai
cité n’a fait vers un 10 km, et la sortie longue porte l’effort d’une heure). Pour la santé, rien ne manque : deux
sorties par semaine en portent le bénéfice (Lee 2014 ; O’Donovan 2017). Le jour de la semaine ne compte pas, d’après
ce qui a été lu (pour la santé, une activité en 1 ou 2 séances va avec la même mortalité plus basse : O’Donovan 2017 ;
pour la performance, aucune étude).

### Les séances de chaque semaine

**Depuis le 23 décembre 2026, une séance intense qui revient se programme dans le calendrier** (propriétaire : « Séances
fixes il peut y en avoir plusieurs et est ce vraiment utile ? », puis « Ou alors il faut programmer des séances dur
simplement dans le planning en récurent ? » et « Et plus besoin de séance fixe »). « Ma séance fixe », un réglage, une
seule par plan, n’existe plus : ni ligne dans Réglages, ni routes `/coaching/fixe`.

- **Le plan écrit son contenu** (23 décembre 2026, au soir ; propriétaire, devant une séance de chaque semaine sans aucun
  bloc : « Il n’y a pas de vrai séance fractionné etc ? », puis « L’état de l’art »). Sans nom (`Fixed.written`), c’est
  la séance de qualité que le plan aurait écrite cette semaine-là (`weekly_session`) : côtes courtes ou fartlek en Base,
  seuil, côtes longues ou intervalles en Spécifique, rappels en Affûtage, une répétition de plus toutes les deux
  semaines, avec ses allures et son cardio. Hors semaine légère, affûtage et débutant, elle a au moins de quoi rendre dur
  un quart de sa durée (`FIXED_HARD_SHARE`, ce que le plan compte déjà pour une telle séance ; (H)), sans dépasser le
  plus grand nombre de répétitions du format ni les 20 % de la semaine : 1 h 35 fait 10 × 1 min en côte, pas 6. Elle garde le jour et la durée de l’athlète : le temps qui reste autour des
  efforts est un footing facile (`fitted` ; Seiler 2010), une durée courte raccourcit l’échauffement et le retour au
  calme (`WARM_LEAST`, `COOL_LEAST`, (H)). La seconde séance de la semaine est l’autre séance de la phase. Semaine
  allégée par le ressenti, la forme ou une récupération : un footing. Matin de récupération basse : allégée comme les
  autres séances du plan. La notification du matin, le calendrier et la montre lisent ses blocs.
- **« Contenu libre (club) »**, d’un appui dans « Modifier », ou un nom donné à l’ajout : le contenu reste celui de
  l’athlète, et tout ce qui suit s’applique (« Son contenu est le tien », le quart de la durée compté dur, etc.).
  « Séance écrite par le plan » fait l’inverse. Une séance d’avant, sans nom, est écrite par le plan.
- **Ajouter** : le jour voulu, « Séance », puis « Chaque mercredi ». Le sport et le type s’effacent, le nom d’une séance
  de club peut être donné. L’athlète le fait, ou la personne qui suit le
  plan avec le droit de le modifier.
- **Changer** : « Modifier » sur n’importe lequel de ses jours change le jour, la durée (et le nom, si elle en a un) de toutes les
  semaines à venir ; « Déplacer » ne vaut que pour cette semaine ; « Pas cette semaine » enlève ce jour-là seulement ;
  « Ne plus répéter » l’arrête.
- **Deux au plus** (`FIXED_MAX`), en plus de la sortie longue : une troisième est refusée, la phrase dit pourquoi.
- **La séance fixe d’avant est reprise telle quelle** : `fixed_of` lit l’ancienne forme (`day`, `minutes`, `name` à la
  racine) et l’écrit dans la nouvelle (`weekly`, une liste) au premier changement. Aucune migration.
- **« Comment tu adaptes à des séances club ? »** (propriétaire), pour une séance au contenu libre : le plan ne connaît pas leur contenu. Il tient le
  jour, compte une séance intense estimée au quart de sa durée, écrit le reste autour, puis lit la sortie réelle (tours,
  cardio, allure) une fois courue.

Demande d’origine, 23 novembre 2026 : « Moi j’ai des séances vma club le mercredi, tu vas le voir dans mon historique,
comment articuler le plan autour du coup ? » (`Fixed`, `week_sessions`, `coaching_plans.fixed`). **Aucune étude** n’a
été trouvée sur la façon d’écrire un plan autour d’une séance imposée : chaque règle ci-dessous applique une règle du
plan déjà sourcée, ou porte sa marque.

Les règles d’une séance **au contenu libre** (celle que le plan écrit suit les mêmes pour son jour, sa durée et sa
place dans la semaine) :

| Règle | Valeur | Source |
|---|---|---|
| Ce qu’elle est | Une séance de qualité dont le contenu est celui de l’athlète : le plan n’écrit **aucune répétition**, seulement son nom, sa durée et une ligne, « Son contenu est le tien. ». Un jour dur comme toute séance de qualité. **Deux par semaine au plus**, jamais deux le même jour. Son jour s’ajoute aux jours disponibles s’il n’y était pas (six au plus avec lui : un jour de repos reste). | Deux au plus, `FIXED_MAX` : Seiler & Tønnessen 2009 (« environ deux séances » de haute intensité par semaine suffisent ; passer à trois n’a rien apporté de plus dans l’essai de Billat qu’ils rapportent, et trois ou quatre abîment un temps la performance). Le reste : choix pratique `FIXED_KEY`, `FIXED_NAME`, `FIXED_TEXT` ; le jour de repos : la règle « 2 à 6 jours » (Ristolainen 2014, (H)) |
| C’est la séance de qualité de la semaine | Chaque semaine où les règles permettent au moins une séance de qualité, elle prend cette place : la première séance de qualité du plan n’est pas écrite. Où elles en permettent deux (`TWO_QUALITY` : course « pour performer » ou « Progresser » entraîné, 5 jours, base de 4 h), la seconde reste celle du plan, placée par `place` — jamais la veille ni le lendemain d’un jour dur, la séance fixe comprise (Stanley 2013) — et c’est la séance de la phase qui **n’est pas** des intervalles courts en vitesse : seuil ou côtes longues d’abord, puis côtes courtes, fartlek et intervalles en dernier. | Deux au plus : Seiler & Tønnessen 2009. L’ordre est (H) chiffre `BESIDE_FIXED`, **aucune étude** : la séance de club est déjà le travail court en vitesse (VMA). |
| Une semaine sans séance de qualité | Là où les règles n’en écriraient aucune (les 8 premières semaines d’un « débutant », une semaine allégée par le ressenti ou la forme, une semaine trop courte), et aussi en semaine légère et chez un « débutant » ensuite : **elle reste** — l’athlète l’a décidée — et le plan n’en ajoute aucune. Une ligne dit quoi en faire au lieu de la retirer : « Semaine légère : la moitié des répétitions suffit. » (« Pour l’instant, … » chez un débutant). Ses minutes dures comptées sont alors divisées par deux. « Garder la forme » la garde entière : c’est l’intensité qui tient la forme. | (H) chiffre `FIXED_HALF`, `FIXED_NOTE` : le principe, garder l’intensité quand le volume baisse, est celui de l’affûtage (Bosquet 2007) ; **aucune étude** pour la semaine légère. Garder la forme : Hickson 1985. |
| Le temps dur | Elle compte pour **un quart de sa durée** dans les 20 % d’efforts durs (`HARD_SHARE`) : 19 min pour 1 h 15 (16 × 300 m à VMA dans une séance de club de 75 min font 16 à 19 min d’effort). La seconde séance du plan prend ce qui reste du budget (moins de répétitions), jamais l’inverse. | (H) chiffre `FIXED_HARD_SHARE`, **aucune étude** ; les 20 % : Seiler 2010, Muñoz 2014. |
| Deux séances de chaque semaine | Elles sont les séances de qualité de la semaine : le plan n’en écrit aucune à lui. Là où les règles n’en permettent qu’une, la seconde dit « Deuxième séance intense de la semaine : la moitié des répétitions suffit. » et compte pour moitié. Côte à côte, elles restent (l’athlète a choisi) et une ligne le dit là où elles se règlent. | Seiler & Tønnessen 2009 pour le nombre, Stanley 2013 pour l’avertissement ; la moitié : (H) chiffre `FIXED_HALF` |
| La sortie longue et les voisins | Le plan n’écrit jamais une de ses séances dures à côté du jour fixe. Le jour fixe **ne peut pas** être celui de la sortie longue : refusé à l’ajout (« Ta sortie longue est le dimanche : choisis un autre jour pour l’une ou l’autre. ») — rien n’est déplacé en silence. Voisin de la sortie longue : accepté, une ligne le dit (« Ta séance du samedi est la veille de ta sortie longue : deux jours durs de suite. ») là où elle se règle ; les semaines n’en disent rien (24 décembre 2026). | choix pratique : la solution la plus simple qui ne réécrit rien de ce que l’athlète a choisi ; Stanley 2013 pour l’avertissement. |
| Affûtage, semaine de la course | Dans les semaines d’affûtage, elle reste, avec « Affûtage : la moitié des répétitions suffit. ». La semaine de la course, le rappel du plan reste et la séance fixe **n’est pas écrite** ; la semaine le dit : « Semaine de la course : ta séance de chaque semaine laisse la place au rappel du plan. » | (H) chiffre `FIXED_NOTE`, l’affûtage garde l’intensité et baisse le volume (Bosquet 2007) ; la semaine de la course : (H), **aucune étude**. |
| La règle « une séance » | Elle s’applique toujours : la durée de la séance fixe est celle de l’athlète, **jamais raccourcie**, mais elle compte comme une sortie pour les jours qui suivent, comme toute séance prévue. Les autres règles (plancher, plafond, sortie longue, ressenti, forme) restent ; à deux jours, la semaine plafonne au plafond de la sortie longue plus la durée de la séance fixe (au lieu des 55 min de `TWO_DAYS_QUALITY`). | Frandsen 2025 `SPIKE` ; le plafond à deux jours : (H) chiffre, comme `TWO_DAYS_QUALITY`. |
| Le reste | Une matinée de récupération basse ne la change pas (elle est à l’athlète : « Alléger aujourd’hui » reste à son toucher) ; un agenda relié lui donne une heure mais ne la change jamais de jour. La sortie enregistrée ce jour-là s’y lie comme à toute séance, et « Fait autrement » lit sa durée. La personne qui suit le plan la voit comme toute séance, avec son nom ; le flux calendrier et l’export la portent ; « Arrêter le coaching » la supprime. | choix pratique |

**Un plan sans séance fixe ne change pas** : sur 3 840 plans (chaque intention et niveau, 2 à 6 jours, quatre
volumes, sans course, course sur route, trail, avec et sans sorties réelles et une semaine allégée), le générateur
écrit octet pour octet ce qu’il écrivait avant (`tests/test_coaching_fixed.py`). **L’ajouter, la changer ou
l’arrêter** passe par le seul chemin de régénération (`coaching.put_fixed` → `sync`) : les séances à venir que le plan
peut réécrire suivent, à partir d’aujourd’hui ; ce qu’une personne a épinglé, déplacé, modifié ou fait reste.

**Ses mots ne supposent pas de club** (26 novembre 2026 : l’app ne sait pas ce qu’est la séance ; le club n’est qu’un
exemple dans la phrase d’ajout). Le nom par défaut d’une séance au contenu libre est « Séance
libre », sa ligne « Son contenu est le tien. », le mot de son jour dans le tableau est le premier mot de son nom, et une
sortie au lieu d’elle dit « au lieu de ta séance libre de 1h15 ».

**Posée toute seule, d’après l’habitude** (26 novembre 2026). Le 25, après une sortie lue comme une séance intense, la
carte demandait « Tu cours tous les mercredis avec ton club ? ». Le propriétaire : « On ne sait pas si c'est une
sortie club du coup je ne comprends pas la question si tu cours tous les mercredi on ne peut pas faire mieux ou
autrement ? ». La question est retirée ; le plan décide seul (`coaching_runs.habit`). Quand une sortie vient d’être
lue comme une séance intense (voir « Une sortie qui n’est pas la séance prévue ») et que l’historique montre **une
séance intense ce jour de la semaine comme une habitude**, le plan garde une séance intense ce jour-là chaque semaine :

| Règle | Valeur | Source |
|---|---|---|
| L’habitude | Sur les **8 semaines complètes** qui précèdent la semaine de la sortie, une sortie ce jour de la semaine dans **au moins 5** (`RECUR_FROM`, `weekly_habit`) **et**, dans **au moins 3** de ces semaines, une sortie lue comme une séance intense par la même lecture (`reading` : tours, cardio, allure ; `HABIT_HARD`). Moins de trois : pas d’habitude, rien n’est posé — un footing tranquille chaque mercredi n’est pas une séance intense. | choix pratique, **aucune étude** : la plupart des semaines, sur 8 semaines |
| Ce qui est posé | Une séance de chaque semaine ce jour-là, comme ajoutée dans le calendrier (`clean_fixed`, `fixed_state`, puis le plan relu et écrit autour) : la durée est la **médiane des sorties dures** de l’habitude, arrondie (5 min, de 30 min à 3 h) ; le nom par défaut, « Séance intense ». Les changements ponctuels que la lecture aurait faits cette semaine ne sont pas écrits : la règle de la séance fixe prend la semaine. | choix pratique |
| Jamais | Quand une séance de chaque semaine existe déjà (la seconde est à l’athlète d’ajouter) ; un jour de la semaine refusé (`coaching_plans.fixed.declined`) ; là où le calendrier la refuserait (le jour de la sortie longue, un septième jour). | choix pratique |
| Le coût | L’historique n’est lu que lorsqu’une sortie de ce jour vient d’être lue dure, sans séance fixe, et que 5 semaines sur 8 ont une sortie ce jour-là : une seule requête pour les tours de ces sorties (`facts`), aucun flux. | — |
| Une fois | Lu à chaque lecture du plan (la page, celle de la personne qui suit le plan, la tâche quotidienne), posé une fois et gardé sur la lecture de la sortie (`answer.recur`, l’état d’avant compris) : une lecture suivante ne le refait pas. Les sorties encore à lire le sont juste après, le plan écrit autour. | — |

Les chemins du retour, tous sans question :

- **« Pas tous les mercredis »** (le lien discret de la carte) : la séance fixe part, la semaine redevient ce que la
  lecture ponctuelle en faisait (le plan relu sans elle, puis les règles de la séance fixe pour cette semaine
  seulement), et ce jour de la semaine est refusé pour de bon (`declined`) ;
- **« C’était une sortie tranquille »** (sans bouton depuis le 23 décembre 2026) : la lecture est reprise avec la séance fixe qu’elle avait posée (le jour
  n’est pas refusé : relue dure, l’habitude tient de nouveau) ;
- **son propre jour** dans le calendrier : « Modifier » la change comme toute séance de chaque semaine. « Ne plus
  répéter » fait ce que fait « Pas tous les mercredis » ; la **changer de jour** refuse le jour qu’elle quitte.
  Sans cela, la séance intense du mercredi suivant la reposerait.

Avant le 26 novembre, « Non, juste cette fois » gardait le jour dans `declined` : ces jours restent refusés. Une
réponse « ask » laissée par la question ne dit plus rien.

**Le cas du propriétaire** (mardi, mercredi, vendredi, samedi, dimanche ; mercredi fixe 1 h 15 ; sortie longue le
dimanche ; trail avec temps visé ; base 5 h) : chaque semaine la séance club le mercredi, un footing le mardi, la
seconde séance du plan le vendredi (côtes courtes en base, seuil et côtes longues à tour de rôle en spécifique), une
récup le samedi, la sortie longue le dimanche ; rien de dur le mardi ni le jeudi. Semaines légères et affûtage : la
séance club seule, « la moitié des répétitions suffit » ; semaine de la course : le rappel du plan, pas de séance
club.

### Les événements

Demande du propriétaire, 21 décembre 2026 (« Oui » à : un événement où l’on vient compte comme la séance du jour ;
s’il ressemble à une sortie longue, il la remplace, et le reste de la semaine se réorganise autour). Le générateur
écrit d’abord la semaine sans l’événement, puis `coaching_around.arrange` la change le moins possible. **Aucune
étude** n’a été trouvée sur la façon d’écrire une semaine autour d’une sortie imposée : les règles ci-dessous
appliquent celles du plan déjà sourcées, ou portent leur marque.

| Règle | Valeur | Source |
|---|---|---|
| Ce qui compte | Un événement non annulé, réponse « Je viens ». « Peut-être » ne change rien au plan. | choix pratique |
| Sa durée | Sa distance et son D+ (ou ceux de la course choisie) à la vitesse médiane de l’athlète sur 8 semaines (4 sorties au moins ; 100 m de D+ comptent pour 1 km à pied, 40 m à vélo), au quart d’heure. Moins de sorties : l’approximation d’une course sans prédiction. Sans distance : la durée de la séance prévue ce jour-là, sinon 1 h. Affichée « environ ». | choix pratique `PACE_WEEKS`, `PACE_MIN_RUNS`, `DEFAULT_MINUTES` |
| Il remplace la sortie longue | À partir de 80 % de la durée de la sortie longue de la semaine ; dans une semaine sans sortie longue, à partir de 1 h 30. | (H) chiffre `LONG_LIKE`, `LONG_ALONE`, **aucune étude** |
| Une course | Elle prend la place d’une séance de qualité (la plus proche devient un footing) et compte comme dure d’un bout à l’autre. Longue, elle remplace aussi la sortie longue. | Deux séances de qualité au plus : Seiler & Tønnessen 2009 ; (H) pour le remplacement |
| Un stage | Le plan n’écrit rien sur ses jours et les compte comme durs (leur contenu n’est pas connu). | choix pratique |
| Ce qu’il déplace | Une séance intense prévue ce jour-là, ou voisine d’un événement dur, va au jour disponible le plus proche de la semaine, jamais à côté d’un jour dur ; sans jour possible, elle devient un footing (ou disparaît si son jour est pris). Le lendemain d’un jour dur est une récup. | Stanley 2013 ; le footing : `form_footing` |
| Le volume | Ce que l’événement ajoute est repris sur les footings, jamais sous 30 min. Jamais un jour de course de plus que la semaine n’en avait, tant qu’un footing peut laisser sa place. | (H), **aucune étude** ; 30 min : Garber 2011 ; le repos : Ristolainen 2014 |
| Plus long que d’habitude | La durée n’est jamais raccourcie. Au-delà de 10 % de plus que la plus longue sortie des 30 jours d’avant, la séance le dit : « … pars tranquillement. » | Frandsen 2025 |
| Rien avant l’accord | Seuls changent les jours à partir de celui où l’athlète a répondu : la même semaine, quel que soit le jour où on la lit. | choix pratique |
| Ce qui reste | La course du plan, la séance fixe d’un autre jour, et tout ce qu’une personne a épinglé, déplacé ou modifié. Une sortie vélo dans un plan de course (et l’inverse) prend le jour, sans compter dans le volume ni remplacer la sortie longue. | choix pratique |

L’événement est une séance du plan comme une autre (`structure.key` « evenement ») : la sortie enregistrée s’y lie,
le ressenti se note. Elle ne se modifie ni ne se déplace dans Coaching : sa ligne mène à la page de l’événement.
Elle porte le nom de l’événement, dans sa couleur, avec son heure : l’événement n’est pas dessiné une seconde fois
sous elle (« C’est quoi la sortie 1h ? », propriétaire, 25 décembre 2026 ; `coaching_screen.merge_events`). Un
« Peut-être » et un stage gardent leur propre ligne.
Ni la forme, ni l’agenda, ni l’IA ne la touchent. L’aperçu de « Refaire le plan » ne montre pas les événements.
Un plan sans événement ne change pas.

### Les courses de préparation

24 décembre 2026. Une course datée dans « Mes courses », avant celle du plan, est une course de préparation : le plan la
lit tout seul, sans rien demander (`coaching_events._on_the_way`), et la semaine s’écrit autour d’elle comme autour d’un
événement accepté. Les mêmes jours légers valent pour une course acceptée dans « Événements ».

| Règle | Valeur | Source |
|---|---|---|
| Celles qui comptent | À pied, à vélo ou en triathlon, datées, avant la course du plan (toutes, sans course au plan), à partir de sa première semaine. Une par jour, la dernière créée. Pas une course déjà liée à un événement accepté, ni le jour d’une course acceptée. | choix pratique |
| Sa durée | Le temps visé sur sa page, sinon la même estimation qu’un événement ; un triathlon, un temps grossier selon son format (`plain_race.tri_expected_s`, (H), aucune étude), jamais affiché. Une fois courue, le temps enregistré ce jour-là. Des sorties enregistrées mais aucune ce jour-là : elle n’a pas été courue, pas de récupération. | choix pratique |
| Jours légers avant et après | Jusqu’à 2 h 30 : 2 et 2. Jusqu’à 5 h : 3 et 5. Au-delà : 6 et 9. À vélo : toujours 2 et 2. | (H) chiffres `EASE_DAYS`, **aucune étude ne fixe ces nombres**. Le sens vient de : Wang 2025 (36 coureurs amateurs, semi sur tapis : effets effacés en 2 jours) ; Petersen 2007 (8 coureurs d’élite, marathon : puissance de saut encore à −12 % au 5e jour) ; Bontemps 2020 (course en descente : force réduite 4 à 5 jours) ; Millet 2011 (UTMB : environ 9 jours) |
| Ces jours-là | Une séance dure du plan devient un footing, une séance facile garde 70 % de sa durée avant et 60 % après, jamais moins de 30 min. Pas de renforcement. La course du plan et la séance de chaque semaine restent. | (H) `EASE_BEFORE`, `EASE_AFTER` |
| La suite | La semaine d’une course ou de sa récupération ne plafonne pas la suivante (`coaching_around.race_weeks`) : courir moins y était prévu. | choix pratique |

Ce qui se voit : un drapeau planté au-dessus de la barre de sa semaine (jamais sur la barre : la frise garde la place
au-dessus de sa plus haute barre dès qu’elle porte un drapeau, celui de l’objectif compris), son nom et son drapeau dans le calendrier, les jours légers
dessinés autour du drapeau sur son jour, et « Allégée avant … » ou « Récupération après … » sur les séances voisines.

### Le constructeur de séance

Propriétaire, 21 décembre 2026 : « on ne peut pas mettre des séances spécifiques avec un constructeur de séance
aussi ? ». Le jour choisi, « Séance » (« Ajouter une séance » jusqu’au 22 déc. 2026 ; l’athlète, et la personne qui peut modifier son plan) et, sur une
séance à venir, « Modifier » › « Par blocs » écrivent une séance bloc par bloc.

Propriétaire, 21 décembre 2026 (« l’expérience est pas terrible ») : « Modifier » ouvre un seul panneau, « Simple »
(type, durée, intensité et allure) ou « Par blocs » (le constructeur), un seul affiché à la fois ; pendant qu’il est ouvert, les autres
boutons de la séance s’effacent et il devient « Fermer ». Chaque libellé est au-dessus de son champ, les champs courts
côte à côte (répétitions, effort et récup d’un bloc sur une ligne), un seul « Ajouter le bloc N » à la fois. Le
« + » en haut de Coaching ajoute une séance le jour choisi, un événement ce jour-là, rend ce jour indisponible ou
disponible, ou ouvre « Mes événements » et « Mes tests ». C’est le seul bouton de la ligne
(propriétaire, 23 décembre 2026 : « C’est un peu encombré l’entête »).

**Distances, allures et efforts enchaînés** (propriétaire, 26 décembre 2026 : ses séances de club du mercredi ne
pouvaient s’écrire qu’en temps, « 8 × 2’30 soutenu » pour « 8 × (150 m en 24 s + 600 m en 2:00) »). Un effort est un
temps ou une distance ; il peut porter sa propre allure (« Allure », vide : celle de l’intensité) ; « + suite » dans
« Répétitions » le met dans la répétition de la ligne au-dessus, et sa récup est alors celle qui le suit (la dernière :
entre deux répétitions). Une pyramide est un bloc dont les efforts sont les marches. 24 efforts écrits au plus par
séance (choix pratique). Une distance sans allure dure ce qu’elle prend à l’allure de l’athlète pour son intensité
(`coaching_pace.by_level` ; sans données, `coaching_plan.CUSTOM_PACE`, choix pratique qui ne règle que la durée). À
vélo un effort reste un temps, et une côte n’a pas d’allure. Le jour montre chaque effort avec sa cible ; dès quatre
efforts enchaînés, une seule ligne les dit tous et le dessin montre chacun. Vers la montre : COROS reçoit la distance en
mètres et l’allure écrite ; Garmin et Wahoo reçoivent le temps que prend la distance, dite dans la consigne (leur
étape en distance n’a jamais été essayée). Claude écrit les mêmes séances par le MCP (`blocks`, `efforts`,
`distance_m`, `pace_s_per_km`, `time_s`), vérifiées par la même fonction (`coaching.built`).

**Plus court ou plus facile** (24 décembre 2026) : en haut de « Modifier », un toucher change la séance, et le bouton dit
le résultat (« Plus court · 40 min · 4 × 3 min »). « Plus court » vise 70 % de la durée (H) et garde l’intensité, avec
moins de répétitions : c’est elle qui conserve la forme quand le volume baisse (Hickson 1985 ; Spiering 2021). « Plus
facile » fait d’une séance intense un footing, d’un footing une récup. « Séance d’origine » rend la séance au plan. Rien
de tout ça pour la course, un événement, une séance de chaque semaine ou une séance construite
(`coaching_plan.alternates`, `coaching.quick`).

Propriétaire, 23 décembre 2026 (« On ne peut pas modifier allure et intensité ? ») : « Simple » les propose aussi.

- **Intensité** : celles du type, la sienne d’abord (`coaching_plan.levels_of`). Un footing : facile, très facile ou
  soutenu ; une sortie longue : facile ou très facile ; une récup : très facile ou facile ; une séance : soutenu
  (efforts de 8 min au seuil, Seiler 2013) ou vite (efforts de 3 min, Esfarjani 2007 ; à vélo 4 min, Stepto 1999) ;
  les côtes gardent la leur. Les zones de cardio et l’allure suivent. Un footing soutenu a l’allure du seuil, ses
  minutes comptent comme dures, et il s’arrête à 1 h (`STEADY_HARD_MAX`) : à l’état stable maximal de lactate,
  l’effort s’arrête au bout de 55 min environ (Baron 2008).
- **Allure** : « Automatique » (celle tirée de la vitesse critique) ou une allure précise, à 5 s près, rangée dans la
  « cible » de la séance (`structure.cible.pace`) que « Prévu », le calendrier et la montre lisent déjà ; jamais en
  côte ni à vélo. Sur la montre, une allure seule devient une plage de ± 5 s/km (`PACE_ROOM_S`, choix pratique).
  Changer le type ou l’intensité la remet sur « Automatique ».

| Ce qui | Comment | D’où |
|---|---|---|
| Ce qu’elle contient | Un nom (40 caractères ; sinon « Séance construite »), un type (Séance, Côtes, Sortie longue, Footing), un échauffement, **jusqu’à 4 blocs** (répétitions de 1 à 40, effort de 15 s à 1 h, récup de 0 à 10 min, intensité), une récup entre les blocs, un retour au calme. Les blocs 2 à 4 restent repliés ; un bloc laissé à « — » n’en fait pas partie. | choix pratique `CUSTOM_*` |
| Les intensités | Celles du plan : Facile (endurance), Soutenu (seuil), Vite (VMA) — les niveaux 2, 3, 4 et leurs cibles (allure tirée de la vitesse critique, zones cardio, cardio « trop court » sous 3 min), comme pour les séances écrites par le plan. | « L’intensité » (Persinger 2004 ; Helgerud 2007 ; Seiler 2013) |
| Sa durée | La somme exacte de ses pas, à la minute au-dessus (jamais arrondie à 5 min : l’athlète l’a écrite), de 10 min à 10 h. | `custom_session` |
| Ses minutes dures | Les efforts de niveau 3 et plus comptent dans les 20 % de la semaine, comme ceux du plan (`hard_minutes`). | Seiler 2010 |
| Le plan | Elle est épinglée : aucune régénération, ni l’ajustement par IA, ne la réécrit. Elle part sur la montre (Garmin : blocs répétés, récup entre les blocs en RECOVERY) et dans le calendrier comme les autres. | — |

Sans JavaScript, tout fonctionne (des listes et des volets repliés) ; avec, la durée totale s’affiche en direct.
Structure : `{"key": "perso", "name", "text", "steps"}`, un pas `recup` entre deux blocs ; aucune migration.

### Le vélo

Propriétaire, 21 décembre 2026 : « il faut aussi pouvoir faire des séances à vélo dans l’application et objectifs
vélo ». Deux choses :

- **Un plan vélo.** L’écran de départ demande d’abord le sport, « Course à pied » ou « Vélo »
  (`coaching_plans.sport`, « velo » ; vide pour tous les plans faits avant : la course à pied). Un plan vélo garde
  **toutes les règles du plan** (phases, +10 %, semaine légère, 20 % d’effort dur au plus, jamais deux jours durs de
  suite, aucune séance plus longue de 10 % que la plus longue des 30 derniers jours, ressenti, forme, agenda), avec
  ses propres séances et ses propres volumes, et il lit **les sorties vélo** (route, gravel, VTT, home trainer,
  vélo électrique) au lieu des courses : volume de départ, niveau, séances cochées.
- **Un objectif vélo.** « Préparer une course » propose les courses vélo de l’athlète (un parcours importé de type
  vélo, quand le vélo est ouvert sur le site : `CYCLING_ENABLED`) ou « Nouvelle course » : nom, date, distance,
  temps visé. Sans temps visé, le plan prend 25 km/h et une heure de plus par 1 000 m de dénivelé (`BIKE_KMH`,
  `BIKE_CLIMB_H`, (H) aucune étude : une estimation grossière, la page du parcours a son propre modèle de puissance).
- **Une séance d’un autre sport.** « Ajouter une séance » et le constructeur demandent le sport : une séance vélo
  dans un plan de course à pied (ou l’inverse) se coche avec la sortie de son sport ce jour-là, se lit avec sa
  cible, mais **ne compte pas** dans les semaines du plan (son volume, son adaptation, la lecture des sorties) : les
  semaines d’un plan de course à pied restent des minutes de course. Le sport est écrit dans la structure de la
  séance (`structure["sport"]`, aucune migration) ; une séance sans sport est du sport de son plan.

| Ce qui | Comment | D’où |
|---|---|---|
| Les séances | Endurance vélo, Sortie longue vélo, Récup vélo ; **Seuil** 2 à 4 × 8 min, récup 2 min ; **PMA** 4 à 8 × 4 min, récup 2 min ; **Montées** 3 à 6 × 5 min au seuil en côte ; **Rappels** 3 à 5 × 2 min à l’affûtage. Base : montées et PMA ; Spécifique : seuil et PMA. | `BIKE_TEMPLATES` : Seiler 2013 (4 × 8 min, 35 cyclistes) ; Stepto 1999 (8 × 4 min à 85 % de la puissance maximale : le meilleur gain sur 40 km parmi cinq formats, 20 cyclistes) ; montées et rappels (H) chiffre, Bosquet 2007 pour l’intensité gardée à l’affûtage |
| La répartition | Surtout du facile autour d’une ou deux séances dures : les 20 % de `HARD_SHARE`. | Neal 2013 (12 cyclistes entraînés : 80 % facile, 20 % dur a fait mieux qu’un modèle au seuil) ; Seiler 2010 |
| Les volumes | Plafond de la semaine : 3 h + 80 % du temps de course, entre 4 h et 15 h (sans course : 1,5 × le départ, de 4 h à 10 h) ; sortie longue : 80 % du temps de course au plus, entre 2 h et 6 h (sans course : 3 h). | (H) chiffre `BIKE_*` : aucune étude ; plus haut qu’à pied parce qu’une sortie vélo ne porte pas d’impact et qu’une cyclosportive dure plus longtemps qu’une course à pied du même effort |
| La cible | **En watts** quand la FTP est connue (saisie dans Réglages, sinon estimée sur les sorties avec capteur de puissance) : endurance 56–75 %, seuil 91–105 %, PMA 106–120 % de la FTP, récup sous 55 % ; le cardio des zones de l’app comme à pied ; jamais d’allure. | Zones de Coggan (une convention de terrain, pas une étude) ; la FTP vaut l’état stable maximal de lactate chez des cyclistes entraînés (Borszcz 2019, 15 cyclistes) |
| Une sortie qui n’est pas la séance | Lue à son cardio seul : ses tours et sa vitesse suivent la route (une descente est un tour rapide), et la vitesse critique est celle d’un coureur. | — |

Ce qui n’a pas d’étude : les volumes `BIKE_*`, les 25 km/h, la montée au seuil, la récup de 2 min de la PMA
(Stepto : 1 min 30). La règle des 10 % sur la plus longue sortie vient d’une étude sur des coureurs (Frandsen 2025)
et reste appliquée au vélo par prudence ; le cardio vient des zones de course, alors qu’à vélo la FC max est en
général un peu plus basse : la cible en watts passe d’abord.

### Les plans faits avant les profils

Un plan créé avant le 22 novembre 2026 n’a ni intention ni niveau (`coaching_plans.intent`, `level` vides). **Il
garde exactement ses règles** (`BEFORE` : deux séances de qualité à partir de 5 jours et 4 h, une séance de qualité à partir de 3 jours),
et rien de ses séances ne bouge à sa lecture suivante : aucune règle de profil ne s’y applique, aucune ligne de profil
ne s’affiche. « Refaire le plan » rouvre l’écran avec l’intention qu’il est déjà (« Préparer une course » s’il vise
une course, sinon « Progresser ») ; c’est en le refaisant que l’athlète passe aux règles de profil. Un écran ouvert
avant ce changement, qui n’envoie pas d’intention, fait de même un plan aux règles d’avant.

## Les règles du plan

Le plan est en **minutes** (arrondies à 5), jamais en kilomètres.

| Règle | Valeur | Source |
|---|---|---|
| Semaines | Du lundi au dimanche, à l’horloge de l’athlète ; de la semaine en cours à celle de la course, 24 semaines au plus (une course plus lointaine : des semaines de base d’abord). | choix pratique `HORIZON_WEEKS` |
| Phases | Base → Spécifique (les 6 dernières semaines avant l’affûtage, 8 quand le plan en compte 16 ou plus avant lui) → Affûtage → le jour de la course, une séance « Course » liée au parcours. Sans course : « Progression ». | (H) chiffre `SPECIFIC_WEEKS`, `SPECIFIC_LONG_FROM`. Aucune étude ne fixe la durée d’une phase : les modèles de périodisation tiennent plus de la tradition que de la preuve (Kiely 2012). 6 à 8 semaines : la durée sur laquelle les séances de la phase ont été étudiées (6 semaines : Barnes 2013 ; 7 : Seiler 2013 ; 8 : Helgerud 2007 ; 10 : Esfarjani 2007). |
| Affûtage | Les semaines qui contiennent J-14 → J-1. Volume : les bandes de la page de course (`race_prep.week_target`), J-14 → J-8 à 55–70 % de la base, J-7 → J-1 à 35–50 %, au milieu de la bande ; la base est la médiane des 4 semaines qui précèdent. L’intensité reste : un rappel court par semaine. | Bosquet 2007 (2 semaines, volume réduit de 41 à 60 %, intensité gardée) ; Mujika 2003 (comme `race_prep`) |
| Séances de l’affûtage | Les deux derniers jours avant la course, un footing dure 40 min au plus (`TAPER_LAST`). Avec un pic ou une limite en semaine choisis, aucune sortie ne dépasse la plus longue du même jour des 4 semaines d’avant, ni 70 % de celle-ci à partir de J-14, ni 50 % à partir de J-7 (le haut des bandes de `race_prep`). Ce qui est retiré n’est pas reporté ailleurs (`ease_taper`). | Le principe : le volume baisse, le nombre de séances et l’intensité restent (Bosquet 2007). Les 40 min et le partage par séance : (H), aucune étude. |
| Progression de la semaine | Volume de départ, puis +10 % par semaine de charge. | (H) chiffre `GROWTH`. Aucune étude ne rend 10 % protecteur : un programme gradué à 10 % n’a pas blessé moins qu’un programme plus rapide (20,8 % contre 20,3 %, Buist 2008). Les hausses trouvées avec plus de blessures sont plus fortes : plus de 30 % sur deux semaines (Nielsen 2014, non significatif), 20 à 60 % d’une semaine à l’autre (Damsted 2019, à 21 jours seulement). 10 % reste sous ces seuils. Une revue systématique conclut à des preuves « très limitées » d’un lien entre hausse de charge et blessure (Damsted 2018, 4 études). |
| **Progression d’une séance** | **Aucune séance ne dure plus de 10 % de plus que la plus longue sortie des 30 jours qui la précèdent.** Pour les jours passés : les sorties réelles de l’athlète (toute sortie de course enregistrée, dans le plan ou non, et les séances cochées « Fait » à la main). Pour les jours à venir : les séances que le plan écrit. Sans aucune sortie enregistrée sur 30 jours, il n’y a rien à comparer : les séances du plan tiennent lieu de sorties. Arrondi à 5 min vers le bas ; un pas de 5 min reste toujours permis (sous 50 min c’est plus de 10 % : la limite de l’arrondi, pas celle de l’étude) ; jamais sous 30 min. En affûtage, aucune séance ne grandit : pas plus longue que la plus longue des 30 jours précédents (le volume baisse : Bosquet 2007). Une semaine qui ne tient pas dans des séances aussi courtes **demande moins que son objectif** : les séances de qualité gardent leur place, les séances faciles rendent les minutes. | Frandsen 2025 `SPIKE`, `SPIKE_DAYS`, `session_limit` : 5 205 coureurs, 18 mois. Une séance dépassant de plus de 10 % la plus longue des 30 derniers jours allait avec plus de blessures de surmenage (+64 % de 10 à 30 %, +128 % au-delà du double) ; la hausse d’une semaine à l’autre, elle, n’y était pas liée. Limites dites par les auteurs : étude d’observation, blessures déclarées, mesure en **distance** — PaceForge compte en **temps**, c’est sa transposition. |
| Semaine légère | Une semaine sur quatre à 75 % de la dernière semaine de charge ; la suivante reprend la progression. | (H) chiffre `LIGHT_EVERY`, `LIGHT_FACTOR`. Le principe : une charge élevée et sans variation va avec plus de maladies bénignes (Foster 1998, 25 athlètes) ; « éviter une monotonie excessive » (Meeusen 2013). Aucune étude ne fixe le cycle ni la baisse. |
| Plafond | 150 min + 70 % du temps de course attendu (l’objectif de la course, sinon l’estimation du simulateur : voir « L’objectif et le temps de course »), entre 3 h et 12 h. Sans course : 1,5 × la base, entre 3 h et 8 h. Jamais sous la base. | (H) chiffre `CEILING`, `CEILING_RANGE`, `FREE_CEILING`. **Aucune étude.** Plus de volume va avec un meilleur temps sur marathon (Doherty 2020 ; Fokkema 2020) ; aucune ne donne un maximum. Ce plafond est un garde-fou : il arrête la hausse, il ne retire jamais rien à la base de l’athlète. |
| **Semaines de pic** (choisies) | Sur l’écran de départ, « Semaines de pic » remplace ce plafond par le volume que l’athlète choisit, de 3 h à 25 h à pied et à 35 h à vélo, par demi-heure (la liste s’arrête à ce que ses jours tiennent), jamais sous son volume de départ ; « Auto » garde le plafond ci-dessus. La montée reste la même (+10 % par semaine de charge, une semaine sur 4 plus légère, la règle d’une séance) : une phrase dit la semaine où le pic est atteint, ou qu’il ne l’est pas avant la course. Le réglage du départ s’appelle « Tu cours aujourd’hui » : c’est la base, pas un maximum. « Garder la forme » n’en a pas (son volume est tenu). | choix pratique `PEAK_RANGE`, `PEAK_STEP`, `clean_peak`, `peak_view` (Florent, 19 déc. 2026 : « On choisi la durée sur les semaines de pic » ; relevé le 23 déc. 2026). Le haut de la liste est ce que font les meilleurs : 500 à 700 h de course par an chez les marathoniens de niveau mondial, contre 800 à 1 200 h dans les sports portés comme le vélo (Haugen 2022) ; 34,4 h pour la plus grosse semaine de trois coureurs du top 5 du Giro, 15 à 20 h en moyenne (Gallo 2022) ; les 20 à 25 h par semaine de Kilian Jornet avant une course sont rapportées par la presse, pas mesurées par une étude. **Aucune étude** ne fixe un pic idéal : sur 100 km, le kilométrage hebdomadaire et la vitesse à l’entraînement vont avec le temps de course (Knechtle 2010), le volume le prédisant mieux que la vitesse (Tanda & Knechtle 2015) ; c’est la montée, pas le pic, que les études de blessure lisent (Nielsen 2014 ; Damsted 2019 ; Frandsen 2025). |
| **En semaine, par jour** | Sur l’écran de départ, puis dans « Modifier mon plan » › « Mes disponibilités », le temps que laisse un jour du lundi au vendredi : « Auto », ou de 45 min à 3 h (dès 1 h à vélo). « Auto » avec un pic choisi : 1 h 10 (2 h à vélo), davantage seulement s’il le faut pour tenir le volume d’aujourd’hui. La sortie longue garde le jour choisi et sa durée, les séances de chaque semaine la leur. Une séance de qualité trop longue perd des répétitions. | choix pratique `WEEKDAY_CHOICES`, `clean_weekday` (Florent, 23 déc. 2026 : « J’ai pas autant de dispo en semaine il faut pouvoir ajuster »). |
| **Qui prend le volume** (pic choisi ou limite en semaine) | Une récup dure 70 min au plus (2 h à vélo), un footing 70 % de la sortie longue au plus. Ce qui déborde va, dans l’ordre : au lendemain de la sortie longue quand c’est un jour de week-end (il devient un footing), à la sortie longue (35 % du pic choisi et 55 % du temps de course au plus, sans dépasser 4 h 15 ; à vélo 80 % et 6 h), puis aux autres lendemains d’un jour dur. Aucun footing n’est allongé pour atteindre un volume (Florent, 23 déc. 2026, sa semaine à 24 h 10 : trois footings de 4 h 10 en semaine). Le reste n’est pas demandé, et l’écran dit ce que les jours tiennent ; les semaines légères et l’affûtage partent de ce volume-là. Un plan sur « Auto » et sans limite est écrit comme avant. | `_within_days`, `week_holds`. 70 min : les footings des coureurs de niveau mondial durent 40 à 70 min (Haugen 2022). Grouper l’entraînement sur deux jours de suite a fait progresser autant que cinq jours (Meyer 2006 : 38 adultes non entraînés, séances de 75 min ; une transposition ici). 4 h 15 `PEAK_LONG_CAP` : la plus longue sortie d’une traileuse d’élite pendant 29 semaines de préparation des Mondiaux 2023 a duré 4 h 18, pour 8 h 53 par semaine en moyenne et 14 h 58 au plus (Jaén-Carrillo 2024 : une seule athlète, elle montre ce qui se fait, pas ce qui est le mieux). À l’inverse, chez 63 coureurs amateurs de 24 h, la plus longue sortie était de 64 km et allait avec plus de kilomètres en course (Knechtle 2011, r = 0,56, observationnel) : une sortie isolée, pas une durée de chaque semaine. À vélo, 2 h `BIKE_RECUP_CAP`, `BIKE_WEEKDAY_AUTO` et 6 h `BIKE_PEAK_LONG_CAP` : les routiers de niveau mondial tournent 1 à 2 h en récupération, 2 à 7 h en facile, 3 à 6 h le plus souvent (Tønnessen 2024). (H) chiffre `SECOND_DAY` : notre calcul (75 min de footing pour 1 h 45 de sortie longue, Tønnessen 2024), `BIKE_SECOND_DAY` : **aucune étude** ne teste ces parts, ni les 35 % et 55 %. |
| Plancher | Une semaine d’entraînement ne descend pas sous 1 h (hors affûtage). | choix pratique `WEEK_FLOOR` : deux séances de 30 min. |
| Semaine tenue par sa sortie longue | Quand la sortie longue est à son plafond et qu’une autre sortie dépasserait la limite d’une séance, la semaine demande moins que sa cible : ses footings sont tenus à cette limite et à la durée de la sortie longue (jamais plus longs qu’elle), aucun jour n’est perdu. Un plan à trois jours plafonne ainsi sous le plafond de la course ; la phrase sous les barres le dit (« Plafonné à 8h35 : trois jours de course, sortie longue de 3h30 au plus. »). | choix pratique `week_sessions` (corrigé le 4 déc. 2026 : la semaine perdait son autre sortie, docs/decisions.md). |
| Facile / dur | Au plus 20 % du temps de la semaine en efforts durs (les répétitions des séances) ; le reste en aisance. | Seiler 2010 (environ 80 % de séances faciles, 20 % dures, chez des athlètes de haut niveau) ; compté **en temps** par Muñoz 2014 `HARD_SHARE` : 30 coureurs amateurs, 10 semaines, un groupe à 77 % du temps en aisance et 20 % au-dessus du second seuil a progressé de 5,0 % sur 10 km (3,6 % pour le groupe « entre les seuils » ; écart non significatif). Une répartition polarisée fait mieux qu’une répartition au seuil (Rosenblat 2019, 3 essais). 20 % est ici un plafond, pas une cible. |
| Sortie longue | Environ 35 % de la semaine (au moins autant que les autres séances), plafonnée à 55 % du temps de course attendu, ce plafond tenu entre 2 h et 3 h 30 ; sans course : 2 h 30. Course courte, plan fait avec les profils : 1,5 fois le temps de course, jamais sous 1 h (voir « Deux jours par semaine »). Aucune à partir de J-3. | (H) chiffre `LONG_SHARE`, `LONG_RACE_SHARE`, `LONG_CAP_RANGE`, `FREE_LONG_CAP`, `NO_LONG_BEFORE_RACE`. Le principe : plus la plus longue sortie de la préparation est longue, meilleur est le temps sur semi et marathon, sans plus de blessures (Fokkema 2020 ; Doherty 2020). **Aucune étude** ne fixe sa part de la semaine ni son plafond. J-3 : l’affûtage baisse le volume (Bosquet 2007) ; le jour est le nôtre. Sa progression suit « Progression d’une séance ». |
| Ce qui s’appelle « Sortie longue » | Le jour de la sortie longue, une sortie de moins de 45 min s’appelle « Footing » ; de 45 à 75 min aussi, sauf si elle est plus longue que les autres sorties faciles de la semaine. Sa durée ne change pas. | `LONG_NAMED`, `is_long` (Florent, 23 déc. 2026 : « C’est normal sortie longue 30’ »). Les sorties longues des coureurs de niveau mondial durent 45 à 120 min sur piste et 75 à 165 min chez les marathoniens (Haugen 2022) ; **aucune étude** ne définit une sortie longue chez une personne qui débute : une transposition. |
| Séances de qualité | Une par semaine à partir de deux séances dans la semaine (la course comptant pour une) et de 75 min, jamais à côté d’un autre jour dur (voir « Deux jours par semaine » ; un plan fait avant les profils : à partir de 3 jours disponibles) ; deux à partir de 5 jours et d’une base de 4 h, hors semaine légère et hors affûtage, seulement pour une course « pour performer » ou « Progresser » entraîné (voir « Les profils »). Jamais plus de deux. | Deux au plus : Seiler & Tønnessen 2009 (« environ deux séances par semaine suffisent pour progresser sans stress excessif »). Les seuils (3 jours ; 5 jours et 4 h) sont (H) chiffre `QUALITY_FROM_DAYS`, `TWO_QUALITY` : les essais cités font 2 séances d’intervalles parmi 4 à 5 séances par semaine (Esfarjani 2007 ; Seiler 2013). |
| Jours durs | Jamais deux de suite : une séance de qualité n’est jamais la veille ni le lendemain de la sortie longue, d’une autre séance ou de la course (dimanche et lundi sont voisins). | Stanley 2013 `place` : la récupération du système nerveux autonome demande au moins 48 h après un effort intense, 24 à 48 h après un effort au seuil, jusqu’à 24 h après un effort facile. Compter la sortie longue comme un jour dur est (H) chiffre : la même revue note, sur peu de données, que la durée pèse moins que l’intensité. |
| Durée minimale | Aucune séance de moins de 30 min ; une semaine trop courte pour tous ses jours en garde moins. | Garber 2011 `MIN_SESSION` : la recommandation de l’ACSM, 30 min par jour ou plus à intensité modérée. Une recommandation de santé, pas un essai d’entraînement. |
| Jours | Uniquement les jours disponibles ; le lendemain d’un jour dur, le footing devient une « Récup » (très facile). | Stanley 2013 (même constat : le lendemain d’un effort intense, la récupération n’est pas finie). |

### Les séances de qualité

Échauffement 15 min, les répétitions (pas de récupération après la dernière), retour au calme 10 min au moins
(arrondi pour un total multiple de 5). Une répétition de plus toutes les 2 semaines de la phase, sans jamais
dépasser le budget d’efforts durs de la semaine ; le minimum en semaine légère et en affûtage.

| Phase | Séance | Répétitions | Source |
|---|---|---|---|
| Base | Côtes courtes : *n* × 1 min en côte, récup en descente | 6 à 10 | Barnes 2013 : chez 20 coureurs entraînés, 6 semaines d’intervalles en côte, quelle que soit leur durée, améliorent le temps sur 5 km d’environ 2 % ; aucune durée ne se détache. Des efforts d’1 min chargent moins que ceux de 2 min et plus (82 % contre 92 % de VO2max, Seiler & Sjursen 2004) : la séance de la phase de base. Le nombre est (H) chiffre. |
| Base | Fartlek : *n* × 2 min vite, récup 2 min | 5 à 8 | Seiler & Sjursen 2004 : des efforts de 2 min avec une récupération égale atteignent environ 92 % de VO2max (12 coureurs entraînés, 12 × 2 min). 5 à 8 : moins que l’étude, (H) chiffre. |
| Spécifique | Seuil : *n* × 8 min soutenu, récup 2 min | 2 à 4 | Seiler 2013 : 4 × 8 min à 90 % de la FC max, deux fois par semaine pendant 7 semaines, font progresser plus que 4 × 4 min et 4 × 16 min (35 **cyclistes** amateurs entraînés). Commencer à 2 est (H) chiffre. |
| Spécifique (trail) | Côtes longues : *n* × 4 min en côte, récup en descente | 3 à 6 | Seiler & Hetlelid 2005 : 6 × 4 min sur une pente de 5 %, la séance même de l’étude (9 coureurs très entraînés) ; Barnes 2013. Commencer à 3 est (H) chiffre. |
| Spécifique (route) | Intervalles : *n* × 3 min **vite**, récup 2 min | 4 à 8 | Seiler & Sjursen 2004 : des efforts de 3 à 5 min sont ceux qui chargent le plus. Courus à 90–95 % de la FC max, 4 × 4 min font progresser VO2max plus que le même travail au seuil (Helgerud 2007, 40 hommes modérément entraînés) ; 8 efforts à la vitesse de VO2max, avec une récupération égale, améliorent le 3 000 m de 7,3 % en 10 semaines (Esfarjani 2007, 17 coureurs). **Changé le 22 novembre 2026** : ces efforts étaient « soutenus » (80–90 % de la FC max), une intensité qu’aucune de ces études n’utilise pour des efforts de 3 min ; ils sont « vite ». |
| Affûtage | Rappels : *n* × 2 min soutenu, récup 2 min | 3 à 5 | Le principe : l’affûtage garde l’intensité (Bosquet 2007 ; Mujika 2003). Le format est (H) chiffre. |

Les semaines alternent les deux séances de leur phase ; sans course : fartlek, côtes courtes, seuil à tour de rôle
(`TEMPLATES`, `BY_PHASE`). **Avec une séance fixe** (voir « Les séances de chaque semaine »), elle est la séance de qualité de la
semaine, sans répétitions écrites ; la seconde, quand il y en a deux, est celle de la phase qui n’est pas des
intervalles courts en vitesse (`BESIDE_FIXED`, (H)).

| Autour des efforts | Valeur | Source |
|---|---|---|
| Récupération entre les efforts | 2 min (en descente pour les côtes) | Seiler & Hetlelid 2005 : entre des efforts de 4 min, environ 2 min suffisent ; de 1 à 4 min, la vitesse tenue change peu. |
| Échauffement | 15 min faciles | Le principe : un échauffement améliore la performance dans 79 % des critères étudiés (Fradkin 2010, 32 études). 15 min est (H) chiffre `WARM_UP`. |
| Retour au calme | 10 min au moins, très faciles | (H) chiffre `COOL_DOWN`. **Aucun bénéfice démontré** : un retour au calme actif n’améliore guère la récupération, ne prévient pas les blessures et ne freine pas l’adaptation (Van Hooren & Peake 2018). Il est gardé court, comme du volume facile. |
| Une répétition de plus toutes les 2 semaines | de la plus petite à la plus grande valeur du tableau | (H) chiffre `REP_EVERY`. **Aucune étude** ne fixe ce rythme. |

### L’intensité

Demande du propriétaire, 23 novembre 2026, devant le ticket : « Tu ne met pas les zones cibles ? HR vitesse ou
autre ? ». Chaque séance a **une cible** lue dans les données de l’athlète : une allure (depuis sa vitesse critique),
une plage de fréquence cardiaque (depuis sa FC maximale), ou les deux. **Une cible chiffrée remplace la phrase de
sensation** : dès que la cible porte un nombre (une allure ou une FC), la phrase du test de la parole
(Persinger 2004 ; Foster 2008 ; « Efforts vifs : parler devient impossible. ») n’est plus dite, ni sous le ticket ni
dans le flux calendrier. Elle reste seulement quand la séance n’a aucun nombre (ni allure ni FC connue, la séance
fixe du club, les côtes courtes) : personne ne reste sans consigne. **Sur le ticket, depuis le 26 novembre 2026**,
les valeurs sont nues (« 3:50–4:00 /km », « max 5:15 /km », « 171–181 bpm »), sans titre ni étiquette, leur sens
entier dit au lecteur d’écran ; les lignes « À la sensation… » ne sont plus que dans le flux calendrier ; sans
aucune donnée, le lien « Confirme ta FC max ». **Changé le 24 novembre
2026** (propriétaire : « Retire effort vif parler devient impossible on veut de vrai cible ») : la phrase était dite
d’abord, la cible la précisait. **Quand les données ne suffisent pas, aucun chiffre n’est affiché** : jamais
d’allure ni de FC par défaut.

**La FC maximale** : confirmée dans Réglages (`#max-heart-rate`), sinon le repère observé de Santé
(`heart_rate_reference`). Les plages des niveaux 1 à 3 reprennent les cinq zones de l’app (`heart_rate_zones`). Leur
correspondance : le moment où parler devient difficile est le seuil ventilatoire, mesuré à 86–89 % de la FC de pointe
sur tapis chez 16 volontaires (Persinger 2004) ; « Facile » (60–80 %) reste dessous, « Soutenu » (80–90 %) le
contient — c’est aussi la FC des 4 × 8 min de Seiler 2013 (90 %). Les bornes exactes sont celles des zones de l’app :
(H) chiffre.

**La vitesse critique** (`services/coaching_pace.py`) sépare le domaine « lourd », où un état stable s’installe, du
domaine « sévère », où il ne s’installe pas (Jones & Vanhatalo 2017). Elle se calcule comme Smyth & Muniz-Pumares
2020 la calculent sur des données d’entraînement brutes :

| Étape | PaceForge | Source |
|---|---|---|
| Fenêtre | Les 16 semaines qui précèdent aujourd’hui ; au moins 24 sorties de course (Run, TrailRun) dedans, sinon rien. | Smyth & Muniz-Pumares 2020 (16 semaines avant le marathon, 24 activités au moins). Le tapis (VirtualRun) est laissé de côté : sa distance est celle de la machine ou d’un capteur — choix pratique `RUN_SPORTS`. |
| Efforts | Le temps le plus rapide sur 400, 800, 1000, 1500, 3000 et 5000 m dans la fenêtre : les meilleurs efforts de Strava (400 m, 1/2 mile, 1 km, 1 mile, 2 miles, 5 km, chacun à sa vraie distance, comptés pour la cible la plus proche à 10 % près), sinon les efforts glissants les plus rapides calculés sur les flux distance et temps d’une sortie. | Les distances : Smyth & Muniz-Pumares 2020. (H) : l’étude lit l’allure ajustée à la pente tous les 100 m ; PaceForge n’ajuste pas la pente — un effort en descente est écarté à la place (ci-dessous) ; les distances de Strava et la tolérance de 10 % `BUCKET_TOLERANCE` sont les nôtres. |
| Modèle | La droite distance = D′ + VC × temps (moindres carrés) ; les trois distances du meilleur modèle de l’étude, 400, 800 et 5000 m, quand elles y sont ; sinon toutes les distances trouvées, trois au moins, de 1000 m ou moins à 3000 m ou plus. | Smyth & Muniz-Pumares 2020 (la pente est la VC ; 400–800–5000 m prédisait le mieux le marathon). Le repli est (H) `SHORT_MAX`, `LONG_MIN` : l’étude a essayé toutes les combinaisons de trois distances ou plus, de VC voisines (3,74 ± 0,08 m/s). |
| Descente | Un effort dont la descente nette atteint 1 % de sa distance est écarté, quand l’altitude est connue. | (H) `DOWNHILL`. Une montée ne fait que ralentir un effort : elle ne peut que baisser la VC. |
| Erreurs | Un effort plus rapide que le record du monde de sa distance ; dans un flux, un trou de plus de 10 s ou un pas plus rapide que 10,5 m/s dans l’effort ; une droite dont D′ n’est pas positif ou dépasse 400 m ; une VC hors de 1,5–6,5 m/s : rien. | Les records : choix pratique `RECORD_S`. (H) `MAX_GAP_S`, `MAX_STEP_SPEED`, `D_PRIME_MAX` (l’étude trouve D′ = 136 ± 39 m), `CS_RANGE`. |

Elle est lue **une fois par page** (et une fois par flux calendrier, sur les seuls meilleurs efforts de Strava : pas
de lecture lourde sur une adresse publique). Un flux est un gros JSON : seuls ceux qu’il faut sont lus — les
sorties sans meilleurs efforts, et les sorties qui portent un effort le plus rapide (pour écarter celui couru en
descente ; le suivant est alors vérifié à son tour), par paquets de 12 (`STREAM_BATCH`, choix pratique). Rien
n’est stocké en base : le résultat est gardé dans le processus tant que les sorties de la fenêtre ne changent pas
(`_seen`, 512 athlètes au plus, choix pratique), et recalculé sinon.

**Les cibles**, séance par séance. Une allure n’est donnée que **sur le plat** (dit à côté) : les séances de qualité
hors côtes, les sorties faciles, une sortie longue sans dénivelé à viser. Une séance structurée a la cible de ses
efforts (« pendant les efforts ») ; la récupération reste dans la phrase de la structure.

| Séance | Allure | FC | Source |
|---|---|---|---|
| Footing, récup, sortie longue sans dénivelé à viser (niveaux 1–2) | **Pas plus vite que** 82,3 % de la VC | Zones 2–3 (60–80 %) ; récup : zones 1–2 (50–70 %) | Allure : le premier seuil (la frontière modéré–lourd) se trouve en moyenne à 82,3 % de la VC (IC 95 % 81,1–83,6 ; Hunter 2024, méta-analyse, 26 études, 527 coureurs ; les auteurs recommandent un test pour plus de précision). Une borne haute seulement : rien ne fixe une borne basse. FC : les zones de l’app, (H). |
| Sortie longue avec un dénivelé à viser (trail) | Aucune (pas sur le plat) | Zones 2–3 | Les zones de l’app, (H). |
| Seuil : *n* × 8 min soutenu | 93–97 % de la VC | Zone 4 (80–90 %) | Nixon 2021 (10 coureurs bien entraînés) : l’état stable maximal de lactate à 15,2 km/h pour une VC de 16,4 (92,7 %), la V̇O2 encore stable 0,5 km/h sous la VC (97 %). Les bornes arrondies : (H) `THRESHOLD`. FC : Seiler 2013 (90 %), les zones de l’app (H). |
| Intervalles : *n* × 3 min vite | La vitesse de V̇O2max sur la droite de l’athlète : VC + D′ / t, t de 505 s à 303 s | 90–95 % de la FC max, atteinte en fin d’effort | Allure : la vitesse de V̇O2max se tient 404 ± 101 s (Billat 1994, 8 coureurs de bon niveau) ; des efforts à cette vitesse durant 60 % de ce temps ont amélioré V̇O2max et le 3000 m (Esfarjani 2007) — un effort de 3 min est 60 % de 5 min ; la durée tenue à une vitesse au-dessus de la VC est D′ / (v − VC) (Jones & Vanhatalo 2017). Prendre la moyenne ± 1 écart-type de Billat pour tous : (H) `VO2MAX_TIME_S`. FC : Helgerud 2007 (4 × 4 min à 90–95 %, 40 hommes modérément entraînés) `HR_FAST`. |
| Côtes longues : *n* × 4 min en côte | Aucune (côte) | 90–95 % de la FC max, en fin d’effort | Helgerud 2007 ; en côte, une transposition. |
| Fartlek (2 min vite), rappels (2 min soutenu) | L’allure du niveau de l’effort, sur le plat : celle des intervalles pour « vite », celle du seuil pour « soutenu » | Aucune : « Cardio : à la sensation, l’effort est trop court. » | La FC monte en retard sur un effort court ; le seuil de 3 min `LAG_MIN` est (H) : la durée de nos intervalles (ceux de Helgerud 2007 duraient 4 min). L’allure, elle, ne tarde pas : celle du niveau est reprise telle quelle, (H) — **aucune étude** ne la fixe pour un effort de 2 min. **Changé le 23 novembre 2026** : les rappels (niveau 3) affichaient la zone 4. |
| Côtes courtes (1 min) | Aucune (côte) | Aucune : « À la sensation : l’effort est trop court pour le cardio. » | Comme ci-dessus pour la FC ; en côte, pas d’allure. |
| Séance de chaque semaine | Aucune | Aucune | Son contenu est celui de l’athlète. |
| Course sur route avec un objectif | L’allure moyenne : le temps visé divisé par la distance | Aucune | Arithmétique. Aucune séance du plan n’est prévue à l’allure de course (les rappels sont « soutenus ») : aucun type de séance n’est ajouté, l’allure est sur le ticket de la course seulement. FC : l’intensité d’une course dépend de sa longueur, **aucune étude** ne donne une plage commune (**changé le 23 novembre 2026** : la zone 4 n’est plus dite le jour de la course). |
| Trail, course sans objectif (une estimation) | Aucune | Aucune | Une estimation n’est pas une cible. |

**Qui voit quoi.** L’athlète : l’allure et la FC. **La personne qui suit le plan ne lit jamais une FC** — une FC
maximale est une donnée physiologique, parfois le repère de Santé — : elle voit l’allure seulement (tirée des
sorties dont elle lit déjà le résumé), jamais la ligne qui mène à la FC maximale. **Changé le 23 novembre 2026** :
la plage de FC lui était montrée. **Changé le 8 décembre 2026**, avec l’accord de l’athlète seulement : une personne à
qui l’athlète montre son cardio et sa récupération lit la plage de FC (jamais la ligne vers la FC maximale) ; voir
« Ce que voit la personne qui suit ton plan ».

Le flux calendrier, public, ne lit que la FC maximale confirmée.

## Le ressenti et l’adaptation

Après une séance faite : « C’était comment ? », cinq niveaux (Très facile, Facile, Bien, Dur, Très dur) sur une
échelle de cinq marches, enregistrés au toucher, modifiables. C’est l’effort ressenti de la séance, rien d’autre : aucun champ de douleur,
de blessure ni de maladie n’est collecté.

Sur une séance **facile** (footing, sortie longue, récup), « Dur » ou « Très dur » est un signal.

**Le ressenti corrige aussi la lecture d’une sortie** (propriétaire, 23 décembre 2026 : « je veux limiter les saisies
utilisateur »). Une sortie que le plan a lue seul comme une séance intense, dite « Très facile » ou « Facile », compte
comme une sortie tranquille (`coaching_runs.felt`) : les jours suivants reprennent leur contenu, et une séance de
qualité dont elle avait pris la place est reportée. Dite plus dure ensuite, la première lecture revient. C’est la
seule saisie, et elle reste facultative : sans ressenti, la lecture tient.

- Le seuil : ces deux mots sont 1 et 2 sur l’échelle de 0 à 10 de l’effort d’une séance (2 « facile », 3 « modéré » :
  Foster 2001), nettement sous le 4 en dessous duquel une séance est de basse intensité (Seiler & Kjerland 2006).
  « Bien » ne change rien : il dit autant que la séance s’est bien passée. La correspondance des mots est (H).
- Les limites : l’effort perçu classe plus de temps dans les hautes intensités que le cardio ou la puissance (15 cyclistes,
  IJSPP 2017) et une séance facile est ressentie plus dure que voulu (Inoue 2022, certitude très faible). L’athlète
  se trompe donc plutôt vers le haut : « Facile » est un signal prudent. Aucune étude n’a testé cette règle.
- Dans l’autre sens, rien : « Dur » sur une sortie tranquille reste un signe de fatigue (ci-dessous).
- Jamais une séance que le plan avait prévue intense, ni une sortie de plus de 7 jours.
- Une séance de chaque semaine que cette lecture avait posée (« Chaque mercredi ») part avec elle ; l’habitude peut la
  reposer.

Le principe : ce que l’athlète rapporte suit la charge d’entraînement mieux que les mesures objectives courantes
(Saw 2016, revue de 56 études) ; l’effort perçu d’une séance est une mesure valide de sa charge (Foster 2001) ; le
consensus sur le surentraînement demande d’« ajuster l’intensité ou le volume, ou d’accorder un jour de repos,
quand l’athlète se plaint d’une fatigue excessive » (Meeusen 2013). Après un arrêt, les adaptations se perdent vite
(Mujika 2000) et une séance trop longue au retour est ce qui va avec les blessures (Frandsen 2025) : d’où la
reprise depuis les activités réelles. **Aucune étude ne fixe les chiffres de ce tableau** (−20 %, deux signaux en
7 jours, deux séances manquées, une puis deux semaines) : ils sont (H) chiffre, choisis pour n’enlever que de la
charge (`adaptation`, `lighter_reason`, `week_missed`).

| Ce qui s’est passé dans la semaine | La semaine suivante | Ligne affichée |
|---|---|---|
| Un « Très dur » sur une séance facile, ou deux signaux en 7 jours | −20 %, la séance de qualité devient un footing | « Semaine allégée : tes séances faciles t’ont paru dures. » |
| 2 séances manquées ou plus (pas toutes) | −20 %, la séance de qualité devient un footing | « Semaine allégée : plusieurs séances manquées la semaine dernière. » |
| Toute la semaine manquée (des séances prévues, aucune faite, aucune sortie enregistrée) | Le même volume : la progression est décalée d’une semaine | « Même volume que la semaine dernière, restée sans séance. » |
| Deux semaines manquées de suite | On repart de la base, recalculée sur les activités réelles (plancher 1 h) | « Reprise en douceur après deux semaines sans séance. » |
| Moins de 80 % du temps prévu couru (toutes sorties comptées) | Au plus le temps couru +10 %, puis +10 % par semaine depuis le réalisé jusqu’à rejoindre le plan | « Volume repris de ce que tu as couru la semaine dernière, +10 %. » (Options seulement : la semaine n’affiche plus de phrase) |
| Rien de tout cela | La progression prévue continue | — |

**Prévu contre réalisé** (propriétaire, 20 décembre 2026 : « pour le coaching tu penses qu'il faut voir ce qui
était prévu vs ce qui a été fait dans le calendrier ? », puis « oui »). La charge à suivre est celle qui a été
faite, pas celle qui était prescrite (Impellizzeri 2019 ; consensus de Bourdon 2017 sur le suivi de la charge) :
après une semaine nettement en dessous du plan, revenir d’un coup au volume prévu ferait un saut. La semaine suivante
est donc plafonnée au temps réellement couru +10 % (le rythme de `GROWTH` : Nielsen 2014 ; Damsted 2019), et la
montée continue de +10 % par semaine depuis le réalisé tant que le plan est au-dessus (`under_done`, clé `cap` de
l’adaptation). Le seuil de 80 % est (H), sans étude ; il rejoint celui de « Fait autrement » (`FIT`). Avec un
allègement (ressenti, séances manquées, forme), le plus petit des deux volumes l’emporte. Pas en affûtage.

Dans le calendrier, chaque séance passée dit ce qu’elle est devenue (`coaching.outcome`) : **faite** (remplie),
**raccourcie** (moins de 80 % du prévu : une jauge sous la séance, temps couru contre temps prévu ; sur téléphone, la
pastille remplie à proportion), **remplacée** (une sortie lue comme une autre séance a pris sa place : la marque
« répéter » devant son nouveau nom, le détail dit laquelle était prévue) ou **pas faite** (grisée, barrée). Dans la
frise des semaines, chaque semaine passée et la semaine en cours montrent le temps couru en plein dans la barre du
prévu laissée pâle, à la même échelle (une semaine courue au-delà du plan dépasse) ; la bulle dit « 3h10 / 4h00 ».

En affûtage, le volume n’est pas réduit davantage ; seul le rappel devient un footing. La semaine où le plan est créé
(ou refait) reste telle que choisie.

L’adaptation de la semaine en cours et de la suivante est relue à chaque synchronisation ; celle des semaines
passées est figée. Elle est gardée dans le plan (`coaching_plans.adaptations` : facteur et raison par semaine) :
le calendrier dit pourquoi une semaine est allégée, même après coup.

### Voir avant de lire

Propriétaire, 24 décembre 2026 : « il faut que ca reste très visuel pour le cerveau humain ». Ce qui se compare, se compte
ou se fait avec le corps est dessiné ; les mots restent à côté, courts, et entiers pour un lecteur d’écran
(`partials/_coach_visuals.html`, `coaching_screen.drawn`, `fuel`, `around`). Aucun dessin ne porte un chiffre que l’app ne
dit pas ailleurs.

- **Pause** : une case par jour, pleine quand le jour est passé, puis trois marches quand le retour est progressif (elles
  disent « en douceur », pas un pourcentage). Au choix de la durée, les jours pris sur deux semaines.
- **« Plus court », « Plus facile »** et un changement proposé dans la discussion : la séance d’avant et celle d’après à la
  même échelle, la longueur pour la durée, la hauteur pour l’intensité.
- **Glucides et dénivelé** : une tuile à côté de l’allure et du cardio, un sachet pour 30 g par heure.
- **Renforcement** : la position de chaque exercice dès la liste, un haltère dans le calendrier.
- **Discussion** : des réponses de 1 à 3 phrases ; sous une réponse sur la charge, les semaines autour de celle-ci. L’IA dit
  seulement quel dessin montrer (`draw`) ; les chiffres sont ceux de l’app, lus au moment d’afficher.

### Faire une pause

Depuis le 24 décembre 2026 : malade, blessé ou en vacances, l’athlète touche un jour (ou « + ») › « Faire une pause » ›
3 jours, 1 semaine, 2 semaines, ou la date de reprise. **La raison n’est ni demandée ni gardée.** Une ligne au-dessus du
calendrier dit la date de reprise, avec « Je reprends » et « Changer la date ». Une personne qui suit le plan voit
« Pause », sans bouton.

- **Rien n’est rattrapé.** À la différence d’un jour « Indispo », la séance d’un jour de pause disparaît, elle ne va pas
  sur un autre jour (`coaching.set_pause`). La course et les événements restent. Une séance ajoutée pendant la pause reste.
- **Les jours manqués juste avant en font partie** : une pause posée aujourd’hui remonte aux séances manquées depuis la
  dernière sortie, 7 jours au plus. Elles ne sont plus « pas faites » et n’allègent pas la semaine une seconde fois.
  « Je reprends » le jour même annule tout.
- **Le retour** (`coaching_plan.pause_week`) :

| Pause | Au retour | Appui |
|---|---|---|
| 3 jours au plus | Le plan continue tel quel | (H) |
| 4 à 7 jours | Séances faciles pendant autant de jours, semaine à 80 % ; la montée du volume a attendu | (H) chiffres |
| 8 à 13 jours | Idem, à 70 % | (H) chiffres |
| 14 à 28 jours | 14 jours faciles, le volume repart de 60 % de celui d’avant, puis +10 % par semaine | VO₂max : environ −4 à −5 % à deux semaines ; part (H) |
| Plus de 28 jours | Idem, depuis 50 % | environ −10 % à cinq semaines ; part (H) |

La perte vient de deux revues (Mujika 2000 ; Barbieri 2024). Aucune étude ne fixe la meilleure façon de revenir. L’affûtage n’est jamais réduit
davantage, et les baisses ne s’additionnent pas : la plus forte compte seule.

### Le renforcement

Demande du propriétaire, 24 décembre 2026 : « ajoute alors le renforcement ». Le plan écrit des séances courtes de
renforcement à côté des sorties (`services/strength.py`). Elles ne comptent ni dans le volume de la semaine ni dans
ses séances intenses, et rien n’est demandé à l’athlète.

| Règle | Valeur | Appui |
|---|---|---|
| Combien | 2 par semaine en base et en progression ; 1 dès la phase spécifique | 2 à 3 par semaine (Blagrove 2018, 24 études) ; 1 par semaine garde l’acquis (Beattie 2017, 40 semaines chez des coureurs ; Rønnestad 2010, cyclistes) |
| Contenu | Sauts, fente, bascule sur une jambe, mollets : 3 séries, charge lourde | Charges lourdes et méthodes combinées améliorent l’économie de course, effets petits à modérés ; les sauts à 12 km/h et moins (Llanos-Lagos 2024) ; aussi après 90 min de course (Zanini 2025). Le choix des quatre exercices, faisables chez soi : choix pratique |
| Où | « Chez moi » (par défaut : un sac, deux poids) ou « En salle » : le squat se fait alors avec une barre, 40 min dès 3 séries. Le seul choix demandé, sur la séance | Demande du propriétaire, 26 déc. 2026 (« Comme tu le sens », puis « il faut que ce soit utile pour tous les sports »). Les gains d’économie de course sont montrés pour 80 % du maximum et plus (g = −0,27), ou combiné aux sauts (g = −0,43) ; pas pour les charges moyennes (Llanos-Lagos 2024, 31 études) |
| La progression | Écrite par le plan, selon les séances faites : 2 séries (les 4 premières), 3 séries, puis « lourd » dès la 13ᵉ (6 répétitions, une charge qu’on ne soulèverait pas plus de 7 ou 8 fois ; à la barre 3 × 5, 3 min de repos) | 80 % du maximum ou 7 répétitions maximales au plus (Llanos-Lagos 2024) ; la montée sur plusieurs semaines (Beattie 2017) ; le seuil de 12 séances : (H) |
| Selon le sport | À pied : sauts, fente ou squat, bascule, mollets. À vélo : les mêmes sans les sauts. Course de trail en vue : une descente de marche lente en plus (2 × 6 par jambe), alors pas d’exercice de point faible en plus (cinq au plus) | Le lourd aide aussi les cyclistes (Rønnestad 2010, 2015). Pour les descentes, ce qui prépare le mieux est de courir en descente (Bontemps 2020, revue narrative) ; l’exercice lui-même : (H), choix pratique |
| Les 4 premières | 2 séries, sans sauts, 20 min au lieu de 30 | Les dommages musculaires baissent dès la deuxième séance (Doma 2015) ; le nombre 4 : (H) |
| Quel jour | Jamais la veille d’une séance intense, d’une sortie longue ou de la course, ni le jour de la sortie longue ; 48 h entre deux | Course moins bonne pendant 24 h (Doma 2015) ; 48 h dans la plupart des essais (Blagrove 2018) |
| Lequel d’abord | Un jour facile, sinon le jour d’une séance intense ; jamais un jour de repos | Choix pratique. Le même jour, plus de 3 h après la course (Blagrove 2018) |
| Avant et après la course | Rien pendant 10 jours | (H) |
| Après une pause de plus de 3 jours | 1 par semaine pendant 14 jours | (H) |

- **Le test musculaire sert enfin au plan** : un point faible déjà travaillé est signalé, un autre ajoute un exercice (un
  seul). La personne qui suit le plan voit la séance, jamais le point faible.
- **Rien n’est stocké que ce que l’athlète dit** (`coaching_plans.fixed` › `strength`) : les jours faits, les jours
  refusés, et « Retirer de mon plan ». Les jours sont recalculés à chaque lecture : une séance non faite passe au
  prochain bon jour de la semaine, sans rattrapage la semaine suivante. Une séance de musculation enregistrée se coche seule.
- **« Un autre jour »** écarte ce jour. « + » › « Remettre le renforcement » annule « Retirer de mon plan ».
- Dans le calendrier synchronisé (journée entière, libre) et dans la notification du matin. Pas envoyé à la montre.
- Limite : ces études portent sur des charges en salle, souvent encadrées ; chez soi, la charge est réglée au ressenti
  (une ou deux répétitions en réserve).

### La réponse à chaque bloc

Depuis le 21 décembre 2026 : la semaine qui suit un bloc de 4 semaines, le plan lit s’il a fait progresser l’athlète
(sa FC en footing à une même allure, `services/block_response.py`) ; un bloc suivi, sans signe de fatigue et sans
progrès net ajoute un « cran » : un plafond de volume 10 % plus haut et une répétition de plus dans ses séances de
qualité, deux crans au plus (`DOSE_*`, (H)). La hausse par semaine (`GROWTH`), la règle « une séance », les 20 %
d’efforts durs et le pic choisi par l’athlète ne bougent pas. Mesure, verdicts, sources et limites :
docs/progression-par-bloc.md.

## La forme (VFC, sommeil, FC de repos)

Demande du propriétaire, 21 novembre 2026 : « Prendre en compte aussi la VFC, le repos, ajuster en fonction de la
forme ».

**Une option, explicite et séparée.** Dans les options de Coaching, un interrupteur « Adapter à ma forme », seul
(depuis le 26 novembre 2026, ce qu’il lit — VFC, sommeil, FC de repos — et que la personne qui suit le plan ne voit
jamais pourquoi sont dits dans « Comment ça marche »), **éteint par défaut**. Il n’est proposé que si l’accord sur les données de santé est donné
(`health_consent.given`) et que Santé a un indice (un sur les 7 derniers jours : `sante.has_index`, une réponse oui
ou non, aucune valeur lue). L’allumer enregistre quand (`coaching_plans.form_on_at`). **Éteint, rien dans Coaching
ne lit de donnée de santé** : ni la page, ni un toucher, ni la page du coach, ni les tâches planifiées.

**Un seul indice : celui de Santé.** Coaching lit l’indice quotidien de Santé (« Signaux nocturnes », VFC et FC de
nuit comparées aux valeurs habituelles, sommeil court, respiration : [sante-estimates.md](sante-estimates.md), C8)
par le calcul même de la page (`sante.morning_index` : les lectures et `_assess` de `/sante`), et **ses propres
bandes** (`sante_score.HOLD`) : « bas » veut dire que l’état de Santé n’est pas « habituel » — l’indice sous 70,
« à surveiller » ou « inhabituel ». Jamais un second score, jamais un score de marque (Body Battery, Readiness…).
L’indice lu est celui **de la nuit qui s’est terminée ce matin** : avant que la montre l’ait envoyée, il n’y en a
pas (jamais celui de la veille).

**La règle du matin.** Les séances dures seulement quand la récupération est là : c’est le principe des études
d’entraînement guidé par la VFC (Kiviniemi 2007 ; Vesterinen 2016 ; Javaloyes 2019), où un matin de VFC basse
remplace la séance intense par du facile ou du repos. L’effet mesuré est modeste : deux méta-analyses trouvent un
gain de performance petit et non significatif face à un plan fixe, avec moins de séances intenses et moins
d’athlètes qui ne progressent pas (Düking 2021 ; Manresa-Rocamora 2021). Les durées, le déplacement et la règle
des trois matins sont (H) chiffre.

| Ce matin | Ce que fait le plan | Source |
|---|---|---|
| Indice bas, séance intense du jour (séance de qualité, côtes, sortie longue) générée et jamais modifiée | Elle devient un **footing** facile : 60 % de sa durée, entre 30 et 45 min, et pas plus long que le footing dont elle prend la place. La séance intense **se décale** au prochain jour disponible de la même semaine (jusqu’au dimanche) qui est libre ou porte un footing que le plan peut réécrire, et qui garde « jamais deux jours durs de suite » (une sortie longue jamais à partir de J-3). Aucun jour : elle est **abandonnée**. | Principe : Kiviniemi 2007 ; Vesterinen 2016 ; Javaloyes 2019. Le footing de 30 à 45 min : (H) chiffre `FORM_FOOTING_SHARE`, `FORM_FOOTING_CAP`, autour des 40 min de la séance facile de Kiviniemi 2007. Le déplacement (`move_day`) : chez Vesterinen 2016 la séance intense se fait le jour où la VFC est revenue ; le garder dans la semaine est (H) chiffre. |
| Indice bas, séance intense **épinglée** (modifiée ou déplacée par une personne) ou **écrite par le coach** | Rien n’est changé. L’athlète lit « Récupération basse ce matin. » et un bouton « Alléger aujourd’hui » : son toucher en fait le même footing (rien n’est déplacé). | choix pratique `lighten_by_hand` : ce qu’une personne a décidé n’est jamais réécrit. |
| Indice bas, semaine d’affûtage | Seulement le passage en footing, à la même durée : ni déplacement, ni baisse de volume. | Comme le ressenti |
| Trois matins bas en cinq jours | La semaine suivante est allégée comme par le ressenti (−20 %, la séance de qualité devient un footing), par le même mécanisme (`adaptations`, raison `forme`). **Jamais deux baisses cumulées** : avec le ressenti, une seule s’applique, la plus forte (à égalité, celle du ressenti) ; une semaine répétée ou une reprise reste telle quelle. | (H) chiffre `FORM_LOW_COUNT`, `FORM_LOW_DAYS`, `with_form`. Kiviniemi 2007 allège sur une baisse d’un jour ou une tendance de deux jours, pour la séance du jour ; **aucune étude** n’allège une semaine entière sur trois matins. |
| Pas d’indice ce matin (pas de nuit reçue, repères en construction) | Rien ne change. | — |
| Indice habituel | Rien ne change. **Un bon indice n’ajoute jamais de charge.** | — |
| Jour de course | Jamais touché. | — |

**Quand.** À l’ouverture de la page, après chaque toucher, à la tâche quotidienne, et toutes les heures à :12
(`paceforge.coaching_morning`) pour les plans dont l’option est allumée, pendant la matinée de l’athlète (de 5 h à
midi à son horloge, choix pratique) et tant que l’indice du matin n’a pas été lu : la nuit arrive quand la montre se
synchronise. Tant qu’elle manque, Santé n’est relue qu’une fois toutes les 10 minutes au plus. Une fois l’indice du
matin lu, la journée est fixée : relire ne change plus rien (idempotent, pas d’aller-retour). **Seul aujourd’hui est
lu** : un jour passé n’est jamais réécrit.

**Ce qui est gardé** (`coaching_plans.form_state`) : les dates des matins bas des 14 derniers jours, le jour lu en
dernier et s’il avait un indice. **Jamais l’indice, une mesure ni une raison.** Une séance allégée ou reportée
porte une marque (`coaching_sessions.form` : `allegee`, `reportee`), que la régénération laisse en place.

**Ce qui est effacé.** Éteindre l’option, retirer l’accord sur les données de santé (ou ne plus avoir l’accord en
cours : une nouvelle version du texte) et « Arrêter le coaching » effacent la date d’activation, les matins bas,
la semaine allégée par la forme et les marques des séances ; le plan redevient le sien à la lecture suivante.

**Ce que voit l’athlète.** Sur la carte du jour, une raison courte : « Séance allégée : récupération basse ce
matin », liée à Santé, et où est passée la séance (« La séance prévue passe à vendredi. »). **Le chiffre n’est pas
répété** : il est dans Santé. Sur le jour d’arrivée : « Séance reportée de mercredi ». Sur une semaine allégée :
« Semaine allégée : ta récupération est restée basse plusieurs matins. »

**Ce que voit le coach : aucune donnée de santé, sauf si l’athlète le décide** (8 décembre 2026, « Ce que voit la
personne qui suit ton plan »). Interrupteur éteint (par défaut) : ni valeur, ni bande, ni raison. Il lit « Séance
adaptée ce matin » sur la séance allégée, « Séance reportée de mercredi » sur celle qui a bougé, « Semaine allégée. »
sur la semaine, et rien de l’option. Allumé pour lui : la même raison que l’athlète (« Séance allégée : récupération
basse ce matin », liée à « Santé de <Prénom> », avec la source COROS ou Garmin et « pas un avis médical »), la phrase
de la semaine, et « Récupération basse ce matin. » sur une séance qu’elle ne change pas — jamais le bouton « Alléger
aujourd’hui » ni l’interrupteur de l’option. Le flux calendrier dit seulement la séance telle qu’elle est devenue (« Footing
35 min »). L’export d’un coach ne contient rien de l’athlète.

## Mon agenda (les créneaux libres)

Demande du propriétaire, 21 novembre 2026 : « C’est flexible aussi en fonction du calendrier, en mettant peut-être
les créneaux hors réunion ou rendez-vous ».

**D’où viennent les heures occupées : des connexions directes, rien à taper.** Demande du propriétaire, 24
novembre 2026 : « il faut virer dans mon calendrier ou mon agenda on ne va pas rentrer d'URL à la main donc tu
connecte directement Outlook ou Google etc », puis « iCloud aussi ». Dans Coaching › « Mon agenda », trois sources,
chacune en un ou deux touchers :

- **Google Agenda** et **Outlook**, connectés par OAuth (ci-dessous) — chacun montré seulement quand son connecteur
  est configuré (`GOOGLE_CALENDAR_*`, `MICROSOFT_CALENDAR_*` : drapeau, identifiant et secret ; sans eux, pas de
  bouton et les routes répondent 404). Une connexion de chaque au plus ; se reconnecter renouvelle la même ;
- **« Calendrier de l’iPhone »** : iCloud et tous les comptes que l’iPhone synchronise, lus **sur le téléphone** par
  l’app (« Le calendrier de l’iPhone », plus bas). Apple n’offre aucune connexion web aux calendriers iCloud : le seul
  chemin direct est l’app. Le bouton n’existe que dans l’app iPhone qui l’annonce (`.pf-native-calendar`) ; sur le
  site et dans une app plus ancienne, une seule ligne discrète : « iCloud se relie depuis l’app iPhone. » (dans une
  app plus ancienne : « … depuis la dernière version de l’app iPhone. »).

Sous les boutons, une phrase : « PaceForge lit seulement quand tu es occupé. Jamais les titres. », puis les sources,
chacune avec l’état de sa dernière lecture et « Retirer ». Sans aucune source, rien ne change : pas d’heure, les
séances restent des journées entières.

**Les adresses collées avant le 24 novembre 2026.** Le champ « adresse iCal privée », son pli « Où trouver
l’adresse » et sa route (`POST /coaching/agenda`) sont retirés : c’était aussi le seul endroit où un utilisateur
donnait au serveur une adresse à aller lire — moins de surface. Les adresses déjà enregistrées **restent** : listées
masquées (leur hôte et leurs 4 derniers caractères) avec leur état et « Retirer », lues comme avant par le worker
(`safe_fetch`, ci-dessous), chiffrées (`EncryptedString`). Aucune migration ne les supprime. Code :
`app/services/coaching_agenda.py`, `app/services/coaching_accounts.py`.

| | Google Agenda | Outlook (Microsoft) |
|---|---|---|
| Connexion | OAuth 2.0, code d’autorisation + PKCE (S256), `access_type=offline`, `prompt=consent` | Plateforme d’identité Microsoft v2, `common` (comptes pro et personnels), code + PKCE, `prompt=select_account` |
| Autorisation demandée | `https://www.googleapis.com/auth/calendar.freebusy` (« voir tes disponibilités »), seule | `offline_access` et `MICROSOFT_CALENDAR_SCOPE` : `Calendars.ReadBasic` par défaut, `Calendars.Read` en repli (toute autre valeur est lue comme `Calendars.ReadBasic`) |
| Ce qui est lu | `freebusy.query` sur l’agenda principal : des intervalles occupés, aucun événement | `GET /me/calendarView` de l’agenda par défaut, `$select=start,end,showAs,isAllDay,isCancelled`, paginé (100 par page, 15 pages au plus, une page suivante sur l’hôte de Graph seulement), `Prefer: outlook.timezone="UTC"` |
| Occupé | ce que Google dit occupé | `showAs` « busy » et « oof » (absent) ; « free », « tentative » (pas encore une réunion), « workingElsewhere » (on travaille, ailleurs) et « unknown » ne le sont pas ; un événement annulé non plus |
| Journée entière | un intervalle d’un minuit local à un autre : 2 jours ou plus, « absent » ; un seul jour, ignoré (la règle de l’adresse : Google ne dit pas « journée entière », un jour complet d’occupations collées serait lu de même) | `isAllDay` : la règle de l’adresse, sur les jours de l’athlète |
| Retirer | le jeton est révoqué chez Google (`/revoke`) | rien à révoquer pour une seule application chez Microsoft : l’athlète le retire dans son compte Microsoft ; les jetons sont effacés |

Ce qui est stocké d’un compte connecté : son service, ses jetons chiffrés (`EncryptedString`), leur échéance. Jamais
son e-mail, son identifiant, le nom d’un agenda, ni rien d’un événement au-delà d’un début, d’une fin et « absent ».
Un jeton expiré est renouvelé dans la lecture ; un renouvellement refusé (`invalid_grant` : retiré, ou expiré — les
7 jours d’une application Google « en test ») donne « À reconnecter : l’accès a expiré ou a été retiré. » et un lien
« Reconnecter », jamais une page d’erreur : les jetons sont effacés, les heures de la dernière lecture réussie restent
jusqu’à leur échéance. Une lecture refusée (401/403) renouvelle le jeton une fois, puis vaut « à reconnecter » (le
journal le dit pour `MICROSOFT_CALENDAR_SCOPE`). Ni un jeton, ni un code, ni un `state`, ni les mots du fournisseur ne
sont journalisés : seulement le fournisseur et un code d’erreur.

Au retour du fournisseur, l’athlète retrouve « Mon agenda » ouvert, le résultat en une ligne : « Google Agenda
connecté : lecture en cours. », « Connexion annulée. », « La connexion a expiré. Réessaie. », « Outlook a refusé la
connexion. Réessaie. », « … ne répond pas pour l’instant. Réessaie dans quelques minutes. », et pour un compte pro dont
l’administrateur n’a pas donné son accord : « Ton organisation n’autorise pas cette connexion : demande à ton
administrateur. » Le résultat voyage en deux codes dans l’adresse
(`?outil=agenda&connexion=google&resultat=ok`), jamais en message. Le `state` et le vérificateur PKCE voyagent scellés
dans le cookie de session signé (10 minutes) : un retour dans un autre navigateur, ou avec un autre `state`, est
refusé.

**Dans l’app iPhone.** Google refuse sa connexion dans une WebView (`disallowed_useragent`). Le bouton demande au
serveur (`POST /coaching/agenda/{google|microsoft}/app`) le lien de la feuille de connexion du système, signé par le
ticket à usage unique que COROS et Strava utilisent déjà (2 minutes, dans le fragment du lien) ; l’app ouvre
`/mobile/oauth/agenda/{google|microsoft}` dans `ASWebAuthenticationSession`, la page montre le compte PaceForge avant
le consentement, et la feuille se ferme sur `paceforge://agenda?connexion=…&resultat=…` ; l’app rouvre « Mon agenda »
avec sa ligne. Une app installée plus ancienne (sans `.pf-native-agenda`) ne montre pas les boutons (depuis le 24
novembre 2026, plus d’adresse à coller non plus) : ses sources se connectent depuis paceforge.fr ou une app à jour.

**Le calendrier de l’iPhone** (24 novembre 2026). Code : `mobile/src/phone-calendar.ts` (les règles, pur, testé),
`mobile/src/phone-calendar-native.ts` (EventKit par `expo-calendar`, SDK 57), `mobile/App.tsx` (le pont),
`app/static/js/coaching-agenda.js` (la page), `coaching_agenda.phone_intervals` et `POST /coaching/agenda/iphone`
(le serveur).

| Étape | Ce qui se passe |
|---|---|
| Le toucher | La page demande à l’app (`postMessage` `{type: "phone-calendar", action: "connect"}`, accepté seulement depuis `/coaching` de ce site : `phoneRequest`). L’app montre l’invite du système (iOS 17+ : accès complet, `NSCalendarsFullAccessUsageDescription` ; la lecture ne marche pas avec l’accès en écriture seule), texte : « PaceForge lit quand tu es occupé dans tes calendriers pour placer tes séances en dehors. Jamais les titres, les lieux ni les participants : seules ces heures occupées sont envoyées à ton compte. » Les rappels ne sont jamais demandés. |
| Ce qui est lu | Les événements des 21 prochains jours (l’horizon des autres sources) de tous les calendriers du téléphone, sauf celui qui s’appelle « PaceForge · Coaching » (le flux du plan, si l’athlète s’y est abonnée sur l’iPhone). Pour chaque événement, seulement : début, fin, journée entière, disponibilité, statut ; pour une invitation (un organisateur), la réponse du propriétaire du téléphone (150 invitations au plus, choix pratique `MAX_ATTENDEE_READS` ; au-delà, comptées occupées). Le titre, le lieu, les notes, les participants et le nom d’un calendrier ne quittent jamais le téléphone et ne sont pas journalisés. |
| Occupé | Les règles des autres sources : « disponible » (`free`) et « provisoire » (`tentative`, disponibilité ou statut) ne comptent pas ; un événement annulé ou refusé non plus ; « occupé », « absent » (`unavailable`) et **une disponibilité non donnée** comptent — iCloud n’en donne le plus souvent aucune. Journée entière : un seul jour, ignoré ; 2 jours ou plus (`AWAY_DAYS`), envoyé d’un minuit local à l’autre, que le serveur lit « absent » comme les intervalles de Google. Une absence déjà commencée est coupée à maintenant et lue comme du temps occupé, les mêmes jours. |
| Ce qui quitte le téléphone | **Seulement** `{"intervals": [{"start": s, "end": s}, …]}` : des secondes UTC, fusionnées, 1 500 au plus. L’app ne fait pas la requête elle-même : elle remet la lecture à la page (`phoneSendScript`, seulement sur `/coaching` de ce site), qui l’envoie dans la session de la WebView (`fetch` même origine : le middleware CSRF exige l’origine du site). Un refus envoie `{"refused": true}`. |
| Le serveur | `POST /coaching/agenda/iphone` : 128 Kio au plus ; un objet avec la seule clé `intervals` (ou exactement `{"refused": true}`) ; chaque intervalle un objet aux deux seules clés `start` et `end`, des nombres (ni texte, ni booléen, ni NaN), `start < end`, dans l’horizon (maintenant − 1 h … + 21 jours + 1 h, choix pratique `PHONE_SKEW` pour l’horloge du téléphone), coupé à l’horizon ; 1 500 au plus. Un refus est un code (`shape`, `number`, `order`, `window`, `count`, 422 ; 413 ; 429). Les intervalles qui tombent exactement sur une séance du plan avec une heure sont ignorés (le flux vu par l’iPhone). 60 lectures par heure et par compte (`coaching_agenda_phone`). Gardé comme la source `iphone` (une par athlète), ses intervalles dans `coaching_busy` remplacés à chaque lecture ; les séances retrouvent aussitôt leur créneau. Le worker ne la lit jamais (rien à aller chercher). |
| Relue sans rien demander | Chaque fois que la page Coaching se charge dans l’app et que la dernière lecture a plus de 3 heures (choix pratique `PHONE_STALE`, le rythme de la tournée des autres sources) : la page le dit (`data-phone-calendar-state="stale"`), l’app relit sans invite (`getCalendarPermissions`) et envoie en silence. La ligne de la source dit « Lu aujourd’hui à 14 h 05 » comme les autres. |
| Refusé, ou retiré ensuite | La source lit « À reconnecter : l’iPhone ne donne plus accès à son calendrier. » avec « Ouvrir les réglages » (`Linking.openSettings`, la page de PaceForge dans Réglages, où se trouve l’accès aux calendriers) ; au retour, la page se recharge et relit. Les heures de la dernière lecture restent jusqu’à leur échéance, comme pour un compte connecté ; une source refusée avant toute lecture n’empêche pas les autres de placer les séances. Un refus n’est envoyé qu’une fois (une source déjà « À reconnecter » n’est pas réécrite). |
| Retirer | Supprime la source et ses intervalles aussitôt ; les séances retrouvent leurs heures sans elle. |

Ce bouton n’est pas sur Android (le drapeau n’est annoncé que sur iPhone) ; `READ_CALENDAR` et `WRITE_CALENDAR`,
ajoutées d’office par le module, sont bloquées dans `app.json`. Rien de ceci n’a été essayé sur un vrai iPhone ni
contre un vrai calendrier iCloud : les règles sont testées en Node (`mobile/src/phone-calendar.test.ts`), le pont dans
le harnais natif (`tests/browser/native/check.cjs`), le serveur en Python (`tests/test_coaching_phone.py`).

**Lire une adresse saisie par quelqu’un** est une surface de requête forgée côté serveur (SSRF). Un seul module le
fait, `app/services/safe_fetch.py` (aucune aide de ce genre n’existait : les autres appels sortants vont à des hôtes
fixes), et jamais pendant une requête web :

- `https` seulement (`webcal://` est réécrit en `https://`), port 443, pas d’identifiants dans l’adresse, 1 024
  caractères au plus ; un nom d’hôte avec un point, jamais une adresse IP écrite, jamais un nom interne
  (`localhost`, `.local`, `.internal`…), jamais l’hôte de PaceForge ;
- le nom est résolu par ce module et **toutes** ses adresses doivent être publiques : sont refusées les plages
  privées, de bouclage, lien-local, partagées (100.64/10), multicast, réservées et non spécifiées, une IPv4
  enveloppée dans une IPv6 étant lue comme son IPv4, et 6to4, Teredo et NAT64 refusés ;
- la connexion va à **l’adresse vérifiée** : l’URL demandée porte l’IP, l’en-tête `Host` et le nom TLS (SNI) portent
  le nom, le certificat reste vérifié sur le nom ; une seconde réponse DNS ne peut pas la déplacer ;
  une adresse vérifiée qui ne prend pas la connexion (une IPv6 sur une machine sans IPv6) passe la main à la
  suivante, 3 au plus, 3 s chacune ;
- les redirections sont suivies à la main, 3 au plus, chacune revérifiée depuis le début (schéma, hôte,
  résolution) ; aucun proxy de l’environnement ;
- 10 s pour tout l’échange, 2 Mo au plus, lus en flux et coupés à la limite (après décompression) ;
- le contenu doit se lire comme un `VCALENDAR` ; un refus est un code (« adresse introuvable », « a refusé la
  lecture »…), **jamais** le corps, la ligne d’état ni les en-têtes de la réponse ;
- chaque lecture sortante est comptée par compte (`coaching_agenda_fetch`, 30 par heure).

**Quand.** Dans Celery seulement (`app/tasks/coaching.py`) — le calendrier de l’iPhone excepté, lu par l’app : à
l’enregistrement d’une connexion (`paceforge.coaching_agenda`), toutes les 3 heures à :47 pour les comptes qui ont un plan et une adresse ou un compte
connecté (`paceforge.coaching_agenda_round`) ; plus de bouton « Actualiser » (24 déc. 2026) ;
un compte connecté est compté comme une adresse (`coaching_agenda_fetch`). Après
chaque lecture, le plan est relu : chaque séance retrouve son créneau.

**Ce qui est lu d’un événement** (`app/services/coaching_ical.py`, pur) : `DTSTART`, `DTEND`, `DURATION`, `RRULE`,
`EXDATE`, `RECURRENCE-ID`, `TRANSP`, `STATUS`, `UID`. Rien d’autre : un titre, une description, un lieu ou un
participant n’est jamais lu.

| Dans l’agenda | Lecture |
|---|---|
| Un événement avec une heure | Occupé de son début à sa fin : heure UTC, `TZID` (nom IANA, ou nom Windows d’Outlook parmi les plus courants : `WINDOWS_ZONES`), ou heure « flottante » lue à l’horloge de l’athlète (un `TZID` inconnu aussi). |
| `TRANSP:TRANSPARENT` (affiché « disponible ») ou `STATUS:CANCELLED` | Ignoré. |
| Un événement d’une journée entière | Ignoré : c’est le plus souvent un rappel ou un anniversaire. |
| Un événement de journée entière de 2 jours ou plus | L’athlète est « absent » ces jours-là : aucune séance n’y est placée, rien n’est demandé. choix pratique `AWAY_DAYS` |
| Un événement répété (`RRULE`) | Développé avec `python-dateutil` (déjà installé : Celery en dépend, épinglé dans les verrous) pour `FREQ=DAILY`, `WEEKLY`, `MONTHLY`, `YEARLY`, à l’horloge de l’événement (un 9 h hebdomadaire reste à 9 h au changement d’heure), moins ses `EXDATE` et les occurrences qu’une exception (`RECURRENCE-ID`) remplace. Une règle à l’heure, à la minute ou à la seconde, une règle illisible et `RDATE` ne sont pas développées : l’événement compte une fois. |
| Le flux de PaceForge lui-même | Jamais du temps occupé : un calendrier dont le `PRODID` est le nôtre est refusé en entier, un événement dont l’`UID` est celui d’une de nos séances est ignoré (l’athlète qui s’est abonnée au flux dans l’agenda qu’elle a donné). |

**Ce qui est gardé** (`coaching_busy`) : pour les 21 prochains jours, des intervalles occupés — un début, une fin,
« absence » ou non — fusionnés quand ils se touchent, remplacés à chaque lecture réussie (une lecture ratée garde
ceux de la dernière réussie). **Jamais un titre, une description, un lieu ni un participant.**

**Les moments.** « Quand peux-tu courir ? » — Matin, Midi, Soir, par plan, dans « Mon agenda » (l’écran de départ
ne le demande plus depuis le 22 novembre 2026), seulement une fois un agenda relié ; les trois par défaut. Choix pratique `WINDOWS` : 6 h–9 h, 11 h 45–14 h, 17 h 30–21 h, à l’horloge de l’athlète.

**Le placement** (`app/services/coaching_slots.py`, pur). Ce sont des choix pratiques : où une séance tient dans
une journée, pas ce qu’elle est. Une seule règle touche à l’entraînement, l’heure de la séance de qualité : les
adaptations sont plus fortes à l’heure où l’on s’entraîne d’habitude, et les performances courtes et intenses sont
meilleures en fin d’après-midi que tôt le matin — pour l’endurance, l’effet de l’heure est incertain (Chtourou &
Souissi 2012, revue). D’où « l’heure habituelle, sinon le soir ».

| Règle | Valeur |
|---|---|
| Ce qu’il faut à une séance | Sa durée + 30 min (se changer, se doucher : `MARGIN`), sans rien d’occupé, dans un des moments choisis ; un départ au quart d’heure. Une séance plus longue que le moment lui-même part au début du moment et le dépasse. |
| L’ordre des moments | Sortie longue : le matin d’abord. Séance de qualité : le moment où l’athlète s’entraîne vraiment le plus souvent (les départs de ses sorties des 8 dernières semaines, 3 au moins : `USUAL_WEEKS`, `USUAL_MIN_RUNS`), sinon le soir. Séance facile : le premier moment qui a de la place. |
| Stabilité | Une séance garde l’heure qu’elle a tant que cette heure est libre et dans un moment choisi : pas d’aller-retour d’une lecture à l’autre. |
| « Autre créneau » | L’athlète fait défiler les heures libres de la journée, toutes les 30 min (`CYCLE`) ; l’heure choisie est alors la sienne, gardée quoi que dise l’agenda ensuite. |
| Un jour sans place (plein, ou jour d’absence) | La séance part sur le jour disponible le plus proche de la même semaine qui ne porte aucune séance, a un créneau et garde « jamais deux jours durs de suite » (à égalité, le plus tard). Une ligne le dit sur la semaine : « Mardi est plein : séance déplacée à mercredi. » Elle y reste tant que son créneau est libre ; à replacer, elle essaie d’abord son jour d’origine. |
| Aucun jour possible | Le jour reste, sans heure (la phrase « Journée chargée : aucun autre jour libre cette semaine. » est retirée le 8 décembre 2026, propriétaire : texte inutile). C’est le cas courant quand chaque jour disponible porte déjà une séance. |
| Ce qui peut changer de jour | Seulement une séance générée, à venir, que personne n’a modifiée. Une séance déplacée ou modifiée par une personne, ou écrite par le coach, garde son jour et reçoit seulement une heure. La séance d’aujourd’hui ne change jamais de jour ; elle reçoit une heure encore à venir. La course n’a pas d’heure. |
| Au-delà de 21 jours | Les heures occupées ne sont pas connues : pas d’heure. |

Le placement est refait à chaque lecture du plan (les heures occupées, les moments ou une durée ont pu changer). Tant
qu’une source n’a jamais été lue, rien n’est placé : une heure donnée sur la moitié des agendas serait un pari (un
calendrier de l’iPhone refusé avant toute lecture n’en est pas une). Retirer la dernière source efface les heures et
remet à leur jour les séances que l’agenda avait déplacées.

**Ce que voit l’athlète.** Sur la carte du jour, le créneau : « 12 h 15 – 13 h 05 » (une heure s’écrit « 12 h 15 »,
une durée « 1h05 »), et « Autre créneau ». Les barres de la semaine restent telles quelles.

**Ce que voit le coach.** L’heure des séances, et « Séance déplacée de mardi à mercredi. » ; jamais les heures
occupées, ni qu’un jour est plein, ni « Journée chargée », ni les adresses, ni les comptes connectés, ni le
calendrier de l’iPhone, ni « Autre créneau ».

**Export et suppression.** « Télécharger mes données » donne chaque adresse par son hôte et chaque compte connecté
par son service (« Google Agenda », « Outlook », « Calendrier de l’iPhone »), avec leurs dates et leur état — jamais une adresse ni un jeton —, et
les heures occupées. « Arrêter le coaching » et la suppression du compte révoquent l’accès Google et effacent tout ;
le retrait du consentement aux données de santé n’y touche pas (l’agenda n’en est pas).

## Les séances et les activités

- Une sortie de la famille « course » le jour local de la séance la marque **faite** et lui est liée ; plusieurs le
  même jour : la durée la plus proche d’abord. Les minutes faites sont celles de l’activité.
- Une sortie liée dont la durée s’écarte de plus de 20 % de la durée prévue ne ressemble pas à la séance
  (`coaching.FIT`, choix pratique, aucune étude) : elle reste liée — la sortie du jour est la charge du jour — mais la
  séance dit « **Fait autrement** » et l’écart (« 3h17 au lieu de 45 min »), au lieu de « Fait », et le plan la lit
  tout seul, séance intense ou sortie tranquille, puis se met à jour (voir « Une sortie qui n’est pas la séance
  prévue »). Jamais pour la course. Le bouton « Ce n’est pas cette séance », qui détachait la sortie, est
  retiré depuis le 23 décembre 2026 (voir « La page d’une séance faite »).
- Une sortie sans séance ce jour-là apparaît « hors plan » dans le calendrier et compte dans le temps fait de la
  semaine ; le plan la lit de la même façon (lue tranquille, elle reste hors plan).
- Sans montre : « C’est fait » (durée réelle modifiable) et « Pas faite ». Un « Pas faite » coché à la main n’est
  jamais défait par une sortie ; un « C’est fait » coché à la main prend la sortie quand elle arrive. « Annuler »
  défait l’un comme l’autre.
- Une séance prévue dont le jour est passé sans sortie devient **pas faite**.
- Le jour de la course et l’activité qui lui est liée ne comptent pas dans les temps de la semaine (choix pratique).

**Où cela se déclenche.** Rien n’est branché dans les synchronisations Strava, COROS, Garmin ou des connecteurs
officiels. `services/coaching.sync` relit le plan à l’affichage de la page (celle de l’athlète, celle du coach),
après chaque changement (ressenti, statut, modification), et une fois par jour pour chaque plan (tâche Celery
`paceforge.coaching_daily`, 03:27 UTC, inscrite sauf quand la fonction est éteinte). Une seconde tâche,
`paceforge.coaching_morning` (toutes les heures à :12), ne relit que les plans dont l’option « forme » est allumée,
le matin de l’athlète (voir « La forme »). Une nouvelle activité est donc
prise en compte à la prochaine ouverture de la page (dans l’app : en revenant sur l’onglet ou en tirant vers le bas),
au plus tard le lendemain matin.

**Régénération.** Elle ne réécrit que les séances **à venir** (à partir d’aujourd’hui), générées, que personne n’a
modifiées, faites ni manquées. Une séance modifiée ou déplacée par l’athlète ou le coach est épinglée ; déplacée,
elle garde le jour que le plan lui avait donné (`auto_day`), qui n’est donc pas rempli à nouveau ; supprimée par un
coach, elle reste en base comme annulée pour la même raison.

**Quand une règle change** (22 novembre 2026 : « Progression d’une séance », les intervalles « vite »). Aucun plan
n’est réécrit d’un coup, aucune donnée n’est migrée : à sa lecture suivante (la page, celle du coach, la tâche
quotidienne), les séances à venir que personne n’a touchées sont recalculées **en place** — la même ligne, le même
événement dans un calendrier abonné (`SEQUENCE` + 1). Les séances faites, manquées, passées, modifiées, déplacées,
allégées par la forme ou écrites par un coach restent telles quelles. Ce qu’un plan existant voit : une sortie
plus courte quand elle dépassait de plus de 10 % la plus longue sortie réelle des 30 derniers jours (et une
semaine qui demande un peu moins), puis des séances qui remontent de 10 % au plus par semaine ; pour une course
sur route en phase spécifique, « *n* × 3 min vite » à la place de « soutenu ».

### La page d’une séance faite

Propriétaire, 23 décembre 2026 : « Retire ce n'est pas cette séance je ne comprends pas à quoi ça sert ? », « corriger
c'était une sortie tranquille sert à quoi vu qu'on met déjà le ressenti ? », « Voir l'activité sert à quoi je suis déjà
sur l'activité non ? On ne peut pas tout avoir sur la même page et uniformiser ? ».

**Une séance faite avec une sortie n’a qu’une page : celle de l’activité** (`/activity/{id}`), d’où qu’on vienne —
la semaine, le mois, la carte du jour, la tuile « Séance du jour » de Santé, la notification du ressenti. Les chiffres, la
carte et les graphiques y étaient déjà ; une carte en haut (`partials/activity_session.html`,
`coaching_screen.activity_card`) y ajoute ce que le plan en sait : la séance, ce qui était prévu et l’écart, ce que le
plan a changé, le ressenti, la note, le mot du coach. Chaque bouton répond sur place (`activite` dans le formulaire).

**Un seul module l’affiche** (propriétaire, 25 déc. 2026 : « il faut utiliser le dry un même module réutiliser ») :
`services/session_result.py` écrit les chiffres (`facts`), la ligne courte (`brief`) et le dessin (`chart`) ;
`partials/_session.html` les pose, sur la page de l’activité comme dans le bloc « Fait » vu par qui suit le plan. Le
dessin montre les tours pressés (« Intervalles »), sinon les kilomètres **que la montre a coupés elle-même** (« Par
kilomètre », la moyenne en repère) ; tour automatique éteint, aucun kilomètre n’est inventé.

- **Retirés** : « Voir l’activité » (on y est), « Ce n’est pas cette séance » (détachait une sortie liée à la mauvaise
  séance), « Corriger : c’était une sortie tranquille / une séance intense » (changeait la lecture de la sortie, donc
  les jours suivants). Le ressenti les remplace : « Facile » compte la sortie
  comme tranquille (« Le ressenti et l’adaptation »). Les adresses répondent encore, pour une page ouverte avant.
- **Restent** : « Pas tous les mercredis » (une séance de chaque semaine que le plan a posée seul) et « C’est ma séance
  de mardi » (une sortie un jour sans séance).
- **Prévu** est la séance d’avant, jamais la durée de la sortie : « Prévu Fartlek · 45 min » quand la sortie l’a
  remplacée, « Rien ce jour-là » sans séance.
- **Pas de kilomètres dans les petits dessins du calendrier** : une sortie que la montre a coupée seule à chaque
  kilomètre est un bloc uni (`activity_laps.auto_laps`), comme sur sa page.
- La fiche de Coaching reste pour une séance prévue, manquée ou cochée sans montre, et pour la personne qui suit le plan.
- Si le plan ne se lit pas, la page de l’activité s’affiche sans la carte.

### Une sortie enregistrée en plusieurs morceaux

Le propriétaire, 21 décembre 2026 : une course de 27 min puis, 2 min après, 8 min rapides (la montre arrêtée entre
les deux) donnaient deux séances, dont une « Séance intense 8 min », et deux « C’était comment ? ». À la question « les
morceaux d’une même sortie regroupés en une seule séance ? » : « oui ». **Même sport, même jour, un morceau qui
commence au plus 30 min après la fin du précédent : une seule sortie pour Coaching** (`coaching.outings`) — une
séance, un ressenti, les temps, distances et dénivelés additionnés, le cardio moyen pondéré par le temps, les tours
à la suite. Les activités restent séparées partout ailleurs (Activités, Santé). Une course n’est jamais regroupée.
Une lecture faite avant l’arrivée de l’autre morceau est reprise et la sortie entière relue (`coaching_runs._rejoin`).
Le seuil de 30 min est un choix pratique, sans étude.

### Une sortie qui n’est pas la séance prévue

Message du propriétaire, 25 novembre 2026 : « Pour la partie coaching je suis dsl mais ce n'est pas user friendly on
ne sait pas où cliquer et quoi faire exemple simple je n'ai pas fait ma séance du jour mais une vma club je fais quoi
il se passe quoi ? C'est recalculé automatiquement ? ». Une première version posait une question (« C’était quoi ? »,
deux boutons). Sa réponse, le même jour : « Oui mais simplifie encore ou alors ne fait pas en préventif pas d'actions
utilisateurs quand tu vois que ce n'est pas la séance attendu car tu ne peux pas la rapprocher alors tu met à jour ».
**Maintenant rien n’est demandé : le plan lit la sortie tout seul, se met à jour, puis la page dit ce qu’il a fait**
(`services/coaching_runs.py`).

**Quelles sorties.** Une sortie enregistrée dans les `DEBRIEF_DAYS` = 7 derniers jours, à partir du premier jour du
plan, jamais la course, jamais une sortie déjà lue ou détachée (avant le 23 décembre 2026) :

| Cas | Ce que la sortie est |
|---|---|
| (a) Liée à la séance du jour sans lui ressembler (`misfit` : plus de 20 % d’écart de durée) | « au lieu du footing de 55 min » |
| (b) Liée à une séance facile (footing, récup) dont la durée colle, mais lue comme une séance intense | « plus soutenu que le footing prévu » |
| (c) Le jour d’une séance cochée « Pas faite » à la main, la sortie arrivée ensuite | « au lieu du footing de 55 min » |
| (d) Un jour sans séance (« hors plan ») | « rien n’était prévu » |

Une seconde sortie un jour dont la séance est faite n’est pas lue : le jour avait sa séance (elle reste « hors
plan », comme avant).

**La lecture : séance intense ou sortie tranquille** (`coaching_runs.reading`, une fonction pure). Une séance intense dès
qu’un de ces trois critères tient — chacun reprend une définition du plan, aucune physiologie nouvelle :

| Critère | Règle | Source |
|---|---|---|
| Les tours | Des efforts vite répétés : la vitesse de chaque tour (distance sur temps de déplacement ; les tours de moins de 100 m ou 20 s, un tour pressé deux fois, laissés de côté), la vitesse typique de la sortie (la médiane de ses tours) ; un tour « vite » va 20 % plus vite qu’elle (`FAST_LAP`), il faut trois blocs de tours vite séparés par des tours plus lents (`FAST_LAPS`), sur six tours au moins (`looks_like_intervals`). Prudent : des tours automatiques d’un kilomètre le montrent rarement, des tours pressés à chaque effort le montrent. | choix pratique |
| Le cardio | La fréquence cardiaque moyenne de la sortie atteint la zone que le plan donne à ses efforts « soutenus » : niveau 3 = zone 4 (`coaching_plan.HR_ZONES`), soit 80 % de la FC max connue de l’athlète (`hr_floor` ; les zones de l’app, `heart_rate_zones`), la référence que la page lit déjà pour ses fourchettes de cardio (confirmée, sinon corroborée par les sorties). Rien de cardiaque n’est affiché : la règle de la personne qui suit le plan ne change pas. | « L’intensité » : Persinger 2004 pour le niveau, les zones de l’app (H) |
| L’allure, sur le plat | La vitesse moyenne de la sortie atteint l’allure seuil du plan : la borne basse de `coaching_pace.THRESHOLD` (93 %) × la vitesse critique de l’athlète, quand elle est connue, et seulement si la sortie a peu de dénivelé : **10 m de montée par kilomètre au plus** (1 % en moyenne, `FLAT_CLIMB`, choix pratique : le plan ne donne pas d’allure en côte non plus ; une sortie plus vallonnée se lit par ses tours et son cardio). | Nixon 2021 pour le seuil ; le dénivelé : choix pratique |

Sans tours, sans cardio et sans allure utilisable : une **sortie tranquille** — rien n’est reconstruit, le côté
prudent. La FC max et la vitesse critique ne sont lues que si une sortie en a encore besoin (une seule requête pour
les tours).

**Ce que fait le plan, aussitôt** — à chaque lecture du plan (`coaching.sync` : la page de l’athlète, celle de la
personne qui suit le plan, la tâche quotidienne), avant tout affichage ; puis le plan est relu une fois, comme après
tout changement. Les sorties se lisent de la plus ancienne à la plus récente (les règles d’une semaine voient ce qui
précède). Chaque règle reprend une règle du plan déjà sourcée, ou porte sa marque :

| Lecture | Ce que fait le plan | Source |
|---|---|---|
| Séance intense | La sortie devient la séance intense du jour (« Séance intense », sa durée réelle, la forme de la séance fixe : aucune répétition écrite, `declared_structure`) et compte pour **une des séances de qualité de la semaine** : les règles de la séance fixe, pour cette semaine seulement (`after_hard`). La séance du jour (liée, ou cochée « Pas faite ») devient cette séance ; une sortie hors plan devient une séance du jour (faite, liée). Quand ce jour de la semaine montre une habitude de séance intense, le plan pose « Ma séance fixe » ce jour-là à la place des changements ponctuels (voir « Les séances de chaque semaine »). | La séance fixe (ci-dessus) : choix pratique pour la forme, (H) `FIXED_HARD_SHARE` pour son poids. |
| … le nombre | Des séances de qualité du plan encore à faire cette semaine, il en reste autant que le nombre de la semaine (`week_quality` : le compte même que le générateur écrit, `TWO_QUALITY` au plus) en laisse à côté d’elle et des séances faites, fixes ou touchées par une personne ; la séance de la phase qui n’est pas des intervalles courts en vitesse d’abord (`BESIDE_FIXED`), puis la plus tôt. Les autres deviennent **un footing de leur durée**. | Deux au plus : Seiler & Tønnessen 2009 ; l’ordre (H) `BESIDE_FIXED`, **aucune étude**. |
| … le budget dur | Au plus 20 % de la semaine en efforts durs, la sortie comptée pour un quart de sa durée : une séance qui ne tient plus garde moins de répétitions (sa plus petite valeur au moins), à sa durée, le retour au calme prenant le reste (`fewer_reps`) ; sinon un footing de sa durée. | Seiler 2010 ; Muñoz 2014 `HARD_SHARE` ; le quart : (H) `FIXED_HARD_SHARE`, **aucune étude**. |
| … le lendemain | Une séance intense que le plan peut changer, le lendemain, va au jour suivant de la semaine que le plan peut utiliser — un jour disponible, vide ou portant une séance facile du plan (qui prend sa place), jamais à côté d’un jour dur, pas de sortie longue à J-3 (`move_day`, la règle du matin de récupération basse) ; sinon elle devient un footing de sa durée — une « Récup » puisque c’est le lendemain d’un jour dur (la règle « Jours » du générateur), sauf une sortie longue, qui reste un footing (une récup est courte). | Stanley 2013 (au moins 48 h après un effort intense) ; la récup du lendemain : Stanley 2013, comme le générateur. |
| … jamais | Une séance faite, manquée, passée, modifiée, déplacée à la main, écrite par la personne qui suit le plan, allégée par la forme, ou la séance fixe : rien n’y touche. | choix pratique : ce qu’une personne décide reste. |
| Sortie tranquille | Rien n’est reconstruit. Si la séance prévue ce jour-là était une séance de qualité (pas la séance fixe), donc pas faite, elle est **reportée** au premier jour que les règles de déplacement permettent (`report_day` → `move_day`, à partir de demain : un jour disponible de la semaine, vide ou portant une séance facile du plan qui lui laisse sa place, jamais à côté d’un jour dur) ; la sortie reste la séance facile du jour. Sans jour possible, elle reste non faite et la page le dit. Une sortie liée garde sa séance ; une sortie un jour « Pas faite » ou sans séance reste **hors plan** (la tuile grise, la tenir sur une séance, « C’est ma séance de … » : rien ne change pour elle). | Stanley 2013 ; le report lui-même : choix pratique (une séance prévue, pas une charge de plus). |
| … cas (b) | Une sortie de la durée d’un footing, lue tranquille, est simplement ce footing : rien n’est écrit d’autre que sa lecture, aucune carte ; le débrief demande son ressenti. | — |
| Le temps en plus | La sortie compte dans le temps fait de la semaine (`done_by_week`, comme toute sortie). Pour les semaines suivantes, deux règles la lisent déjà : la progression d’une séance (la plus longue sortie réelle des 30 derniers jours, `recent_runs`) et la reprise après deux semaines manquées. **Aucune règle de volume n’est ajoutée** : rien ne retire des minutes au reste de la semaine pour compenser. | Frandsen 2025 pour la progression d’une séance ; compenser : **aucune étude**. |

**Écrit une fois.** La lecture est gardée sur la séance qui porte la sortie (`coaching_sessions.structure` :
`answer`, avec l’état d’avant de chaque séance changée) — pour une sortie restée hors plan, sur une note (une ligne
annulée, sans sortie liée : ni le tableau, ni le calendrier abonné, ni la régénération ne la lisent ; elle disparaît
si la sortie est ensuite tenue sur une séance). Chaque séance changée porte pourquoi (`structure.why`) et aucune
lecture suivante ne la réécrit (`coaching.replaceable` l’exclut, comme une séance allégée par la forme) : la page, la
page de la personne qui suit le plan, la tâche quotidienne relisent le plan sans rien rejouer ni défaire. **Aucune
migration** : les colonnes JSON existantes suffisent (`coaching_sessions.structure`, et `coaching_plans.fixed` pour
la séance fixe posée par l’habitude et les jours de la semaine refusés) ; une réponse donnée par la version qui
posait la question (il n’y en a pas en production) se lit comme une lecture.

**La carte : un avis, pas une question.** Une seule, en haut, à la place et dans le style du débrief (le ressenti de
la sortie y est demandé, une fois : le ticket du jour ne le redemande pas). Une sortie à la fois, la plus récente
d’abord (devant un débrief plus ancien ; un lien `?d=…#debrief` vers le jour d’un débrief garde ce débrief). Pour
l’athlète seulement : la personne qui suit le plan ne voit jamais la carte, seulement les séances qui en résultent,
avec leur ligne. Ce qu’elle dit (26 novembre 2026 : « supprime le max de texte ») : **une phrase**, ce qui s’est
passé et comment c’est lu, et **une seconde, courte, seulement quand le plan a changé quelque chose** :

| Cas | La carte |
|---|---|
| Séance intense, une séance changée | « Mercredi, 1h35 au lieu du fartlek de 45 min : comptée comme une séance intense. » puis « Jeudi devient une récup. » (« La séance de jeudi passe à vendredi. », « Jeudi devient un footing. », « Jeudi garde moins de répétitions. ») |
| Séance intense, rien d’autre | « … : comptée comme une séance intense. », seule |
| Séance intense, une habitude | « … : comptée comme une séance intense. » puis « Le plan garde une séance intense chaque mercredi. » |
| Séance intense, cas (b) | « Mardi, 55 min, plus soutenu que le footing prévu : comptée comme une séance intense. » |
| Séance intense, cas (d) | « Mercredi, 50 min sans séance prévue : comptée comme une séance intense. » |
| Tranquille, séance reportée | « Mardi, 1h10 tranquille au lieu de tes intervalles : ils passent à jeudi. » (« ton fartlek : il passe », « tes côtes courtes : elles passent », « ta séance au seuil : elle passe ») |
| Tranquille, sans jour possible | « … tranquille au lieu de tes intervalles : aucun autre jour ne peut les accueillir cette semaine. » |
| Tranquille, rien d’autre | « Mercredi, 1h35 au lieu du footing de 55 min : comptée comme une sortie tranquille. » ; un jour sans séance : « Mercredi, 40 min sans séance prévue : comptée comme une sortie tranquille. » |

Le jour se dit « Aujourd’hui », « Hier », le jour de la semaine, « Jeudi dernier » il y a sept jours ; la séance se
nomme par son format (« du fartlek », « des intervalles », « des côtes courtes », « de la séance au seuil », « du
footing », « de la sortie longue », « de ta séance intense »). Les kilomètres ne sont plus dits (le ticket et
l’activité les portent). Puis, dans la même carte :

- **le ressenti** habituel en cinq niveaux, quand la sortie est portée par une séance faite (c’est le débrief de
  cette sortie : demandé une fois, jamais deux) — une sortie restée hors plan n’en a pas, comme avant ;
- **les retours ci-dessous** ; depuis le 23 décembre 2026 seuls « Pas tous les mercredis » et « C’est ma séance de … »
  ont un bouton, sur la page de l’activité (« La page d’une séance faite ») ;
- **le retour qui dit ce qu’il fait** (sans bouton depuis) : « C’était une sortie tranquille » (après une séance intense) ou « C’était
  une séance intense » (après une sortie tranquille). Il remet exactement ce que la première lecture avait changé (les
  séances changées, la séance qui porte la sortie — son type, sa durée, son lien —, une séance fixe posée par
  l’habitude, le report) puis applique l’autre lecture, avec ses règles ; le ressenti déjà dit reste. Une
  séance changée que l’athlète a déplacée, modifiée ou faite depuis est à lui : elle reste. La carte dit la
  nouvelle lecture et son lien dit l’inverse ;
- **la sortie discrète**, où elle existait : « Ce n’est pas cette séance » (sans bouton depuis ; cas a et b : la lecture est reprise, la
  sortie redevient hors plan, la séance « Pas faite », et rien n’est relu pour elle) ; « C’est ma séance de … » (cas
  d : la lecture est reprise, cette séance de la semaine va au jour de la sortie, la lecture suivante les lie) ;
- **« Pas tous les mercredis »**, après la phrase de l’habitude seulement : la séance fixe
  qu’elle a posée part, la semaine redevient ce que la lecture ponctuelle en faisait, et ce jour de la semaine n’est
  plus jamais posé tout seul (voir « Les séances de chaque semaine ») ;
- **« × »** dans le coin de la carte (nommé « Fermer »).

**Quand il n’y a pas de carte.** Elle reste jusqu’à « × » (ou la sortie plus vieille que 7 jours) tant qu’elle a
quelque chose à dire : une séance intense, une séance changée ou reportée, un report sans jour, une séance fixe posée
par l’habitude, une lecture corrigée, une sortie restée hors plan (la carte est le seul endroit où sa
lecture se corrige). Sinon — rien n’a changé — elle ne reste que tant que le ressenti manque ; une fois dit, plus de
carte. Le cas (b) lu tranquille n’en a jamais.

**Les lignes.** Chaque séance changée le dit sur son ticket, comme « Séance reportée de jeudi » : « Récup :
lendemain de la séance intense de mardi. », « Footing : la séance intense de mardi compte pour la semaine. », « Moins de
répétitions : la séance intense de mardi compte pour la semaine. », « Séance reportée de mercredi, lendemain de la
séance intense de mardi. », « Séance déplacée de jeudi. » (la séance facile qui a pris l’autre jour), « Séance
reportée de jeudi. » (une séance de qualité reportée après une sortie tranquille). Et la semaine qu’ils concernent,
en cartouche sous sa rangée (la plus récente seule : au plus une ligne de changement automatique par semaine),
comme « Mardi est plein : séance déplacée à vendredi. » : « Mercredi devient une
récup : c’est le lendemain de la séance intense de mardi. », « Mercredi est le lendemain de la séance intense de mardi :
sa séance passe à jeudi. ». Les mêmes mots pour la personne qui suit le plan (« la séance intense », jamais « ta »).

**Le cas du propriétaire** (mardi, mercredi, vendredi, samedi, dimanche ; deux séances de qualité : le fartlek du
mercredi, les côtes courtes du vendredi) : mardi, 1h35 de VMA en club au lieu du footing de 55 min, des tours pressés
à chaque effort. À la lecture suivante, sans un toucher : la sortie est la séance intense du mardi ; les côtes du
vendredi restent (ce ne sont pas des intervalles courts en vitesse, et le budget tient) ; le fartlek du mercredi, le
lendemain, ne peut pas rester ni aller samedi (veille de la sortie longue) : une récup. La carte : « Aujourd’hui,
1h35 au lieu du footing de 55 min : comptée comme une séance intense. Mercredi devient une récup. », le ressenti. S’il fait une séance intense
presque tous les mardis (3 des 8 semaines d’avant au moins, avec une sortie le mardi dans 5), le plan garde le mardi
chaque semaine à la place de la récup du mercredi : « Le plan garde une séance intense chaque mardi. », et « Pas tous
les mardis ».

## L’ajustement par une IA

Décision du propriétaire, 4 décembre 2026 (docs/decisions.md) : « on utilise pas l’ia pour le plan auto ? il devrait
pour ajuter le plan automatiquement », puis « Oui fait avec ia il faut que ce soit le plus précis possible » ; plus
tôt le même jour : « Il faudrait voir ce qui était prévu et ce qui a été fait et réajuster automatiquement » et
« Pour les séances prévu mais des objectifs concret de vitesse d’allure, de fc, de temps etc. On veut être précis ».
Cela renverse « sans IA » **pour l’ajustement du plan seulement** : la construction du plan (ces pages), Santé et
l’allure de course restent faites par des règles.

**L’IA choisit, les règles bornent.** Le plan des règles reste le plancher et l’enveloppe. Pour un athlète qui l’a
activé, un appel au modèle compare ce qui était prévu et ce qui a été fait, et propose des changements aux 14 jours
à venir ; un validateur déterministe (`app/services/plan_ai_rules.py`, fonctions pures) garde ceux qui respectent
les règles de cette page et jette les autres (journalisés avec leur code) ; rien de valide, le plan des règles reste
tel quel. Code : `app/services/plan_ai.py` (déclencheurs, dossier, application, annulation, ce que l’athlète lit),
`plan_ai_client.py` (l’appel), `app/tasks/plan_ai.py` (la tâche), `partials/coaching_adjustments.html`.

### Éteint tant que le propriétaire ne dit pas « go »

`PLAN_AI_ENABLED` (faux), `PLAN_AI_MODEL` (vide : aucun identifiant de modèle n’est écrit dans le code ; un test
le vérifie sur tout le dépôt), `ANTHROPIC_API_KEY` (vide). Sans les trois, la fonction n’existe pas : aucune route
(404), aucun interrupteur dans Réglages, aucune tâche chargée ni mise en file, aucune section dans la politique de
confidentialité, rien envoyé. `PLAN_AI_PILOT_USERS` (identifiants ou e-mails de comptes, séparés par des virgules) limite
l’offre à un pilote, comme `OFFICIAL_CONNECTORS_PILOT_USERS`. Il faut aussi Coaching.

### Le consentement

Dans Réglages › Plan, « Ajustement par une IA », **éteint par défaut**,
avec la phrase de l’état où est la porte des données de santé (ci-dessous). Porte fermée (par défaut) : « Si tu
l’actives, ton plan, tes séances faites (durée, distance, dénivelé, allure, fréquence cardiaque pendant la course,
tours) et ton ressenti sont envoyés à Anthropic, qui peut les traiter hors de l’Union européenne, notamment aux
États-Unis, pour ajuster tes séances à venir. Anthropic ne s’en sert pas pour entraîner ses modèles. Le désactiver
l’arrête aussitôt. » Porte ouverte, la même avec « ton ressenti et, avec ton accord aux données de santé, ton état de
récupération du matin (l’indice de Santé et ce qui l’a fait baisser) ». L’activer enregistre la date
(`users.plan_ai_consent_at` : le consentement explicite de l’art. 9 RGPD) ; un geste le retire : la file est vidée,
un appel en attente relit le consentement et s’arrête, les réponses gardées pour le coût sont effacées (les jetons
restent).

**La porte des données de santé : `PLAN_AI_HEALTH_DATA`, fermée par défaut.** Le DPA du fournisseur lu le 4 déc. 2026
déclare ne couvrir aucune catégorie particulière de données. Porte fermée, le dossier ne porte ni état de
récupération ni matins bas, et rien n’est lu des lignes de santé pour lui (nuits, VFC, FC de repos, poids) ; le
déclencheur du matin bas est éteint. Restent le plan, les sorties (durée, distance, D+, allure, fréquence cardiaque
pendant la course, tours), le ressenti, les jours. Porte ouverte : en plus, avec l’accord aux données de santé,
l’indice de Santé de chaque matin et ce qui l’a fait baisser. `tests/test_plan_ai.py` prouve qu’aucune valeur tirée
d’une ligne de santé n’atteint le dossier porte fermée.

**Où le modèle tourne : `PLAN_AI_INFERENCE_GEO`**, vide par défaut (le défaut de l’espace de travail de l’API),
sinon le paramètre `inference_geo` de la requête. Le fournisseur n’accepte, le 4 déc. 2026, que « us » (aux États-Unis
seulement, 1,1 × le prix) et « global » (le défaut) : aucune valeur européenne ; une autre valeur est ignorée. Aucune
page ne promet un traitement en Europe.
La politique de confidentialité a sa section « IA »
(nature, finalité, données envoyées, destinataire, transferts, consentement et retrait, pas d’entraînement, Garmin
jamais), affichée seulement quand la fonction existe.

Ce qui a été vérifié chez le fournisseur, le 4 déc. 2026, sur ses propres pages : ses conditions commerciales
(17 juin 2025) — « Anthropic may not train models on Customer Content from Services », le contractant d’un client de
l’EEE est Anthropic Ireland, Limited, le DPA est incorporé ; son centre de confidentialité — entrées et sorties
effacées sous 30 jours, jusqu’à 2 ans si ses contrôles de sécurité les signalent ; son DPA (24 févr. 2025) — les
clauses contractuelles types (modules 2 et 3), droit irlandais, **« Special categories of personal data : None »** ;
sa liste de sous-traitants — infrastructure « Worldwide », plusieurs aux États-Unis. Le DPA ne couvrant pas les
catégories particulières, le propriétaire doit le faire compléter avant d’envoyer un état de récupération
(docs/official-connectors.md › « Ce qui reste hors du code »).

### Garmin : rien de ce qu’il envoie, rien de ce qui en est calculé

PaceForge a déclaré par écrit à Garmin qu’aucun fournisseur d’IA ne traite les données venues d’une montre Garmin,
et son contrat interdit tout entraînement, évaluation ou banc d’essai d’IA avec elles. Le propriétaire n’écrit rien
à Garmin sur l’IA (5 déc. 2026 : « Envoie rien sur l'ia à garmin, l'ia est utilisé uniquement pour ajuster le plan de
coaching ») et veut l’ajustement pour tous, y compris pour Stella, débutante reliée par la connexion officielle (6 déc. :
« Active l'ia pour tout le monde », « Stella est le patient 0 son expérience doit être parfaite »). Donc **un athlète
relié à Garmin a l’option comme les autres, et l’IA ne reçoit jamais rien qui vienne de Garmin ou en soit tiré**
(`plan_ai.Garmin`, `garmin_of`, `told`) :
- **Ce que porte son dossier** : le plan (ses semaines, ses séances à venir et leurs cibles), ses propres saisies (le
  ressenti, « C’est fait » et « Pas faite » cochés à la main, ses jours indisponibles, sa séance fixe, la FC max qu’il
  a tapée dans Réglages) et les sorties des autres sources (Strava, COROS, Wahoo, Polar, Apple).
- **Ce qui n’y entre jamais** : une activité est à Garmin dès qu’un de ses champs a pu venir de Garmin — un
  `garmin_activity_id` (l’ancien lien comme l’officiel) ou la marque du connecteur officiel, y compris celle qu’une
  ligne reprise par Strava garde (`activity_sources`, `garmin_data.carry` : elle peut encore porter le cardio ou les
  tours de Garmin) ; ses valeurs n’entrent ni dans les sorties, ni dans les volumes, ni dans les tours. Une séance
  qu’une sortie Garmin a réécrite (sortie hors plan devenue séance, sortie lue « séance intense » écrite sur la séance
  prévue : son type et sa durée sont ceux de la sortie) est envoyée sans type ni durée. Pas d’allures de vitesse
  critique si une activité Garmin est dans ses 16 semaines ; pas de FC de référence observée si une est dans son
  année (la FC max tapée par l’athlète reste) ; ni état de récupération ni matins bas si Garmin est dans ce que lit
  Santé (mesures de source « Garmin » ou activités Garmin sur 400 jours). Pour un athlète qui a des données Garmin,
  « allégée par la forme » et « changée par une sortie » deviennent « non_modifiable » (la raison peut être Garmin).
- **Un jour « non communiqué »** : une séance faite par une sortie Garmin, ou passée sans sortie un jour où Garmin en
  a une (elle était peut-être cette séance), est envoyée avec le statut `non_communique`, ni faite ni manquée ; le
  prompt dit de n’en rien conclure. Elle ne déclenche pas l’appel « séance manquée » (ce déclencheur ne part plus que
  pour une séance nouvellement manquée, jamais pour une qui cesse de l’être) ; le validateur la lit comme faite (la
  lecture la plus stricte du lendemain : jamais un jour dur collé à elle), jamais comme manquée. Une sortie Garmin
  ne déclenche pas d’appel, un matin bas lu de Garmin non plus.
- Reste par construction : le plan des règles (cibles des semaines, séances qu’elles ont allégées après une sortie)
  est le travail de PaceForge sur toutes les données de l’athlète ; il est envoyé comme « le plan ».
- L’évaluation (`scripts/plan_ai_eval.py`) n’utilise que des athlètes synthétiques.

**`PLAN_AI_GARMIN_DATA`** (faux dans le code ; le propriétaire le met à vrai en production : « Si utilise les données
issues de garmin je mettrais à jour ensuite en prévenant garmin », 6 déc. 2026). **Faux** : tout ce qui précède.
**Vrai**, pour un athlète dont le consentement est donné (`plan_ai.garmin_allowed`) : ses activités Garmin, leurs
tours, les références qui en sont calculées, le statut fait ou manqué qu’elles établissent et les séances qu’elles ont
réécrites partent comme celles de toute autre source ; plus de jour « non communiqué » ; une sortie Garmin redevient
un déclencheur. Sans consentement, rien ne part, de Garmin ni d’ailleurs ; le retirer arrête l’appel suivant. Les
mesures de santé (récupération, matins bas) suivent `PLAN_AI_HEALTH_DATA` quelle que soit leur source : les deux
portes ouvertes, celles de Garmin partent aussi. Ce que lit l’athlète suit le réglage (les deux phrases de Réglages,
la section « IA » de la politique de confidentialité, le paragraphe Garmin de « Qui reçoit quoi » :
docs/official-connectors.md › « L’ajustement du plan par une IA (art. 15.10 et 15.11) ») ; Coaching n’en dit rien.
Jamais une donnée Garmin réelle dans l’évaluation ni dans un test (art. 15.11).
Aucune phrase sur Garmin n’est dite sur l’interrupteur ni dans Coaching ; la politique de confidentialité (« IA »)
dit une fois qu’aucune donnée venue de Garmin n’est envoyée. `tests/test_plan_ai.py` sème des valeurs distinctives
dans des activités, tours et mesures Garmin d’un athlète relié et prouve, porte santé ouverte comme fermée, qu’aucune
n’atteint le dossier, par valeur et par clé ; que l’ajustement tourne pour lui et s’annule.

### Ce qui déclenche un appel

**Une nouvelle activité, aussitôt** (propriétaire : « Lorsque l’appli détecte une nouvelle activité … réajuster
automatiquement ») : le commit qui l’enregistre, quelle que soit la source (webhook ou relève Strava, COROS,
connecteurs officiels), passe l’athlète aux abonnés de `app/services/new_activity.py` — un seul point d’entrée,
« une nouvelle activité est enregistrée », sur les événements de session (`_seen` après le flush, `_committed`
après le commit, `_rolled_back`), les mêmes noms que les notifications de la branche push-notify, qui peuvent s’y
abonner. Pour une sortie finie dans les 12 dernières heures (jamais un import d’historique) et la fonction allumée,
une tâche (`paceforge.plan_ai_new_activity`, 2 minutes après : un second exemplaire de la sortie a été fusionné)
relit le plan comme sa page, pour un athlète qui l’a activé : la sortie est reliée à sa séance ou lue comme une
sortie hors plan, et la fin de la lecture, `note`, déclenche l’appel. Sinon, et pour le reste, à la fin de chaque
lecture du plan (`coaching.sync` : la page, la tournée de la nuit, celle du matin), pour un athlète
qui l’a activé, `plan_ai.note` compare ce que la lecture voit à ce que la précédente avait vu (des empreintes) :
une sortie des 2 derniers jours (reliée ou non à une séance), une séance passée « manquée » (en fin de journée, par
la tournée de la nuit), un ressenti des 7 derniers jours, un matin de récupération basse (l’option « Adapter à ma
forme », et seulement porte des données de santé ouverte), les jours disponibles (les jours du plan, la séance fixe,
les jours indisponibles, les absences de l’agenda). Un changement met l’athlète en file : **une tâche Celery après `PLAN_AI_DEBOUNCE_MIN` minutes (20)**,
jamais dans la requête d’une page ; ce qui arrive pendant l’attente la rejoint (un appel pour tous). Une file restée
plus de 2 h (sa tâche perdue avec un worker) est renvoyée (choix pratique). Plafonds :
`PLAN_AI_DAILY_PER_ATHLETE` (2) et `PLAN_AI_DAILY_TOTAL` (200) appels par jour UTC ; au-delà, une ligne « capped »
le dit et le plan des règles reste jusqu’au lendemain.

### Le dossier

Un JSON compact (`plan_ai.dossier`), le même que le validateur lit :
- la course : date, jours restants, distance, D+, temps attendu et sa nature (objectif, estimation, environ) ;
- le plan : niveau, intention, visée, débutant, jours de course, jour de la sortie longue, séance fixe (jour et
  durée, jamais son nom), jours indisponibles ; par semaine de la fenêtre : phase, minutes visées, plus longue
  séance permise, séances de qualité permises ;
- les 14 jours à venir : par séance une référence de l’appel (S1, S2…), date, type, template, minutes, répétitions ×
  durée × récupération, niveau, D+ visé, sa cible concrète (allure en s/km, fréquence cardiaque en bpm), si l’IA peut
  la changer et sinon pourquoi (course, séance fixe, modifiée à la main, allégée par la forme, changée par une
  sortie, déjà ajustée, passée) ;
- les 28 jours passés, jour par jour : prévu (type, minutes, statut, template, répétitions, ressenti) et fait
  (route/trail/tapis, minutes, km, D+, allure moyenne, FC moyenne et max, reliée au plan ou non, et les tours des
  séances de qualité : distance, temps, allure, FC) ;
- les volumes des 8 dernières semaines (minutes, km, D+, sorties) et la cible des semaines du plan ;
- les références : FC max, bornes cardio par niveau (les zones de l’app), allures de la vitesse critique (facile
  « pas plus vite que », seuil, V̇O2max) ;
- porte des données de santé ouverte seulement, l’état de récupération des 14 derniers matins (l’indice de Santé, son état, ce qui l’a fait baisser : VFC, FC de
  nuit, respiration, sommeil court, signe de maladie) et les matins bas de l’option « forme » ;
- l’enveloppe (ci-dessous), en chiffres.
Jamais : nom, e-mail, date de naissance, tracé GPS, lieu, nom de course ou de séance fixe, nom d’activité, titre
d’agenda (seulement les jours devenus indisponibles), fuseau horaire, ni identifiant (sauf un aléatoire par appel).
PaceForge garde l’empreinte SHA-256 du dossier, jamais son contenu.

### L’appel

Un seul appel à l’API Messages d’Anthropic par le SDK officiel (client asynchrone) : un prompt système stable et mis
en cache, le dossier en message, une réponse contrainte au schéma `Proposal` (sortie structurée, `output_config.format`,
relue dans `Proposal`), `inference_geo` seulement s’il est réglé,
la réflexion adaptative à l’effort `PLAN_AI_EFFORT` (high), aucun outil forcé. Refus (`stop_reason` « refusal »),
réponse coupée, illisible, erreur d’API ou de réseau : un statut, rien d’appliqué, le plan des règles reste. Les
jetons de chaque appel sont gardés (`plan_ai_calls` : entrée, sortie, cache lu et écrit), avec la réponse.

La réponse : par séance, garder, déplacer (date), changer la durée, changer le type (et pour une séance de qualité
son template et ses répétitions), changer les cibles (répétitions du même template, allure en s/km, fréquence
cardiaque), annuler, ou ajouter un footing ou une récup ; chaque changement avec une phrase en français, au
tutoiement, 140 caractères au plus, aux chiffres concrets ; une phrase de résumé.

### L’enveloppe : chaque borne et sa règle

| Borne | Règle d’origine |
|---|---|
| Seulement une séance que les règles peuvent réécrire et que personne n’a touchée (`coaching.replaceable`), jamais la séance fixe ni la course | « Ce que tu as fait, modifié ou déplacé, il n’y touche jamais » ; la séance fixe est à l’athlète |
| Dans les 14 jours à venir, jamais dans le passé, jamais le jour de la course | choix pratique (14 jours) ; la course se règle sur sa page |
| Un jour de course du plan (`days_used` : jours disponibles et séance fixe, 4 au plus pour un débutant), jamais un jour indisponible ni une absence d’agenda | « seulement tes jours disponibles » ; NOVICE_MAX_DAYS (Videbæk 2015, (H)) |
| Une séance par jour, une sortie longue par semaine, 6 jours de course au plus | ce qu’écrit `week_sessions` ; 2 à 6 jours (Ristolainen 2014, (H)) |
| Durées par pas de 5 min, jamais sous 30 min | STEP (choix pratique) ; MIN_SESSION (Garber 2011) |
| Jamais plus longue que la plus longue séance permise de la semaine, sauf si elle l’était déjà et ne s’allonge pas | SPIKE, `session_limit` (Frandsen 2025) |
| Sortie longue sous son plafond, jamais à J-3 ou moins de la course | `long_cap_of` (LONG_RACE_SHARE, LONG_CAP_RANGE…, (H)) ; NO_LONG_BEFORE_RACE ((H), Bosquet 2007) |
| La semaine jamais au-dessus de sa cible (ou de ce qu’elle tenait déjà) | la progression : GROWTH ((H), Nielsen 2014 ; Damsted 2019), LIGHT_FACTOR, l’adaptation au ressenti |
| Temps dur ≤ 20 % de la semaine ; séances de qualité ≤ ce que la semaine permet (2 au plus) | HARD_SHARE (Seiler 2010 ; Muñoz 2014) ; `week_quality` (Seiler & Tønnessen 2009) |
| Jamais deux jours durs de suite (une paire déjà là n’empêche rien, mais aucune nouvelle) | HARD (Stanley 2013) |
| Une séance de qualité est un template de la phase de la semaine, ses répétitions entre son minimum et son maximum | TEMPLATES, BY_PHASE (Seiler 2013, Helgerud 2007, Esfarjani 2007…) |
| Affûtage : seulement plus léger — rien de plus long, de plus dur, rien d’ajouté | Bosquet 2007 ; `session_limit(taper=True)` |
| Débutant : aucune séance de qualité avant la fin des 8 premières semaines | NOVICE_EASY_WEEKS ((H), Bull 2020 ; Ramskov 2018) |
| Une cible d’allure dans la bande de l’athlète (seuil, V̇O2max, « pas plus vite que » en aisance), à **3 %** près ; aucune en côte | coaching_pace (Nixon 2021, Billat 1994, Hunter 2024) ; PACE_TOL **(H) chiffre**, aucune étude |
| Une cible cardio dans la zone de son niveau, à **3 bpm** près ; aucune sur des efforts de moins de 3 min | HR_ZONES, HR_FAST (Helgerud 2007), LAG_MIN ; HR_TOL **(H) chiffre**, aucune étude |
| Sans vitesse critique ou sans FC max : aucune cible de ce type | « Sans assez de sorties, rien n’est affiché » |
| 6 changements au plus par appel, un par séance | MAX_CHANGES, **choix pratique** |
| Une séance dont l’athlète a annulé l’ajustement n’est plus changée pendant 14 jours | UNDONE_DAYS, **choix pratique** |
| Une raison : non vide, 140 caractères au plus, jamais le mot « coach » | REASON_MAX, **choix pratique** |

### Avec les ajustements par les règles : jamais deux fois la même séance

Les règles passent d’abord, comme avant, pour tout le monde : la régénération, l’adaptation au ressenti, « Adapter
à ma forme » (`form_on` / `read_form` / `lighten_today`), la lecture d’une sortie qui n’est pas la séance prévue
(`coaching_runs.settle`), l’agenda. L’IA lit le plan qu’elles ont laissé et ne peut changer qu’une séance qu’elles
peuvent encore réécrire et que personne n’a touchée (`replaceable`) : une séance allégée un matin bas (`form`),
changée par une sortie (`structure.why`), épinglée ou d’une autre origine n’est pas la sienne. Une séance qu’elle a
changée porte une marque (`structure.ai`) : **`replaceable` la refuse dès lors**, donc aucune règle ne la réécrit
(régénération, matin bas, sortie, agenda) — une seule adaptation par séance. « Annuler cet ajustement » ôte la marque :
la règle la réécrit à la lecture suivante. Sans l’interrupteur, rien ne change pour l’athlète : les règles seules,
exactement comme avant.

### Ce que l’athlète voit, et l’annulation

`plan_ai.adjustments(db, user, day=…)` rend, pour un jour (la séance de ce jour, ou celle qui l’a quitté) ou pour le
plan (les séances à venir et les 7 derniers jours), chaque ajustement appliqué : la séance et son jour, « Ajusté
automatiquement le 4 déc. », ce qui a changé avant → après en chiffres (Jour, Type, Durée, Répétitions, Allure,
Cardio, Séance annulée ou ajoutée), « Pourquoi : » et la raison, et le bouton « Annuler cet ajustement »
(`POST /coaching/ajustements/<id>/annuler`, tant que la séance est à venir et telle que l’ajustement l’a laissée ;
sinon « Cette séance a changé depuis : rien à annuler. » ou « Cette séance est passée : rien à annuler. »). Le
partiel `partials/coaching_adjustments.html` le montre, seul, dans une vue de jour ou en haut du plan ; ses styles
sont un bloc délimité d’`interface.css` sur les jetons partagés. Une cible fixée par l’IA s’affiche dans le ticket
à la place de celle de la bande (`coaching_view.target`, `structure.cible`). Chaque ajustement est dans « Télécharger
mes données » (`coaching_ajustements_ia.json`).

**La personne qui suit le plan** voit le plan tel qu’il est, jamais une raison (elle peut parler de récupération), ni
le bouton : `adjustments(coach=True)` est vide, aucune route ne lui est ouverte, et une cible cardio fixée par l’IA ne
s’affiche pas chez elle. **Changé le 8 décembre 2026** : si l’athlète lui montre son cardio et sa récupération,
`adjustments(coach=True, shared=True)` lui donne les ajustements avec leur « Pourquoi », « ajustée » et la phrase de
la semaine, et la cible cardio — **jamais « Annuler cet ajustement »** (`can_undo` faux ; la route reste celle de
l’athlète).

### Le coût

Mesuré sur un dossier réaliste (4 sorties par semaine sur 28 jours, tours des séances de qualité, 14 matins de
récupération) : environ 9 000 caractères, plus 2 500 pour le prompt système — **environ 4 000 à 5 000 jetons en
entrée** ; en sortie, la réflexion à l’effort « high » et la proposition : **environ 2 000 à 8 000 jetons**
(estimation, à mesurer avec `scripts/plan_ai_eval.py --call` ; `plan_ai_calls` garde les vrais chiffres). Au tarif de
4 $ / 20 $ le million de jetons en entrée / sortie (celui du modèle envisagé le 4 déc. 2026 ; à vérifier sur la page
de prix du fournisseur pour le modèle choisi) : **5 à 18 centimes de dollar par appel**, ~0,12 $ en moyenne. Aux
plafonds par défaut : au plus 2 appels par athlète et par jour, soit **≤ 60 appels, ≈ 7 $ par athlète et par mois au
pire**, ≈ 3 à 4 $ à un appel par jour ; le plafond du site (200 par jour) borne le tout à ≈ 24 $ par jour.

### L’évaluation

`scripts/plan_ai_eval.py` : douze athlètes synthétiques (sortie longue manquée, trois footings au-dessus de la zone
cardio, une semaine de récupération basse, une séance de club dure non prévue, deux jours indisponibles, semaine
d’affûtage, débutant dans ses 8 premières semaines, surperformance sur des intervalles, retour après 10 jours malade,
tout comme prévu, facile ressenti dur, aucune référence chiffrée), chacun avec des attentes vérifiées par machine
(« le volume de la semaine ne monte pas », « aucune séance intense dans les 48 h », « chaque cible dans les zones »…),
lues à travers le validateur de production. Sans option, il construit les dossiers et donne leur taille, gratuitement ;
`--call` appelle le fournisseur (facturé) : seulement à la main, avec l’accord du propriétaire, jamais en CI.


## Discuter de mon plan

Propriétaire, 24 décembre 2026 : « ajoute la discussion avec le coach ia aussi du coup ? ». Une page de Coaching
(`/coaching/discussion`), ouverte par un bouton rond qui flotte au même endroit sur toutes les pages
de Coaching et de Courses
(propriétaire, le même jour : « l’icone pour discuter devrait être flottant et dispo partout »). C’est la seule entrée
(`#chat-button`, base.html) : ni bulle en haut de Coaching, ni bulle par séance. Il s’efface quand on lit vers le bas, revient au
premier mouvement vers le haut et en fin de page (`static/js/chat-button.js`), et une marge lui est gardée sous la page : il
ne masque rien durablement. Absent sans plan (`User.has_plan`), sur le plan ou la santé de quelqu’un d’autre et sur les
formulaires à finir. L’athlète écrit, le modèle de l’ajustement (`PLAN_AI_MODEL`) répond. Le mot « coach » n’y
paraît pas, comme dans tout Coaching. La page n’existe que là où l’ajustement par une IA est offert
(`features.plan_ai_for`), pour l’athlète seulement ; la personne qui suit son plan n’en sait rien.

**Un vrai chat** (propriétaire, le même jour : « pour la discussion avec l’ia il faut que ce soit un chat non ? »). Sur
téléphone, la conversation prend tout l’écran ; sur ordinateur, tout ce qui est sous la barre du site. Les messages
défilent, le champ reste en bas. Le message envoyé s’affiche aussitôt, avec trois points tant que la réponse n’est pas là ; le
champ n’est jamais remplacé, pour que le clavier du téléphone reste ouvert et qu’on puisse déjà écrire la suite
(`static/js/plan-chat.js`). Le jour est écrit une fois au-dessus de ses messages. « ⋯ » porte « Ce qui est envoyé »,
« Effacer la conversation » et « Désactiver et tout effacer » ; « L’IA peut se tromper… » reste sous le champ. Sans JavaScript,
le formulaire envoie et la page revient.

**L’IA propose, les règles bornent, l’athlète décide.** Une réponse peut porter des changements aux 14 prochains jours, ou
une pause. Le validateur de l’ajustement (`plan_ai_rules`) les vérifie à l’arrivée : ce qui sort des bornes, ou ne
change rien, n’est jamais montré. Rien n’est écrit avant « Appliquer » ; tout est alors vérifié de nouveau sur le plan du
moment, et refusé en bloc s’il a changé. Un changement appliqué est un ajustement comme un autre : il s’annule de la même
façon. Seule la dernière réponse peut être appliquée, une pause le jour même seulement.

**Une séance, d’un toucher** (propriétaire, le même jour : « il faut avoir un petit icone pour discuter directement faire
le debrief d’une séance ou dire ce qui est prévu »). Le bouton suit ce qui est à l’écran : une séance ouverte, ou la page d’une activité (sortie hors plan
comprise). La discussion s’ouvre alors sur elle, avec les messages les plus utiles en un toucher (`plan_chat.about`) : « Fais le débrief », « C’était trop dur » pour
une séance faite ; « C’est ma séance club », « J’ai moins de temps », « À quoi elle sert ? » pour une séance à venir.
Ouverte d’ailleurs, une conversation commencée propose ceux de la séance du jour.

**Mes séances club** (le même message : « aujourd’hui j’ai ma séance club ou voici le planning des prochaines séances club,
adapte le planning en fonction »). L’athlète le dit ou colle son planning ; l’IA n’en lit que les dates, la durée, le
contenu et si c’est intense. **Les règles, jamais l’IA, réécrivent le plan autour** (`services/club.py`), comme autour
d’un événement (`coaching_around.arrange`) : la séance club est celle du jour ; intense, elle prend la place de la
séance de qualité de la semaine, et jamais deux jours durs de suite (Stanley 2013). Les semaines sont dessinées avant et
après, un jour par colonne ; rien ne change sans « Appliquer ». Une séance club intense compte pour un quart de sa durée
en temps dur, comme une séance de chaque semaine au contenu libre (`fixed_hard`). Choix pratiques : 8 semaines et
16 séances à venir au plus, 1 h 15 quand la durée n’est pas dite, 3 semaines dessinées. « Retirer », sur la séance, rend le
jour au plan. Une séance de club toutes les semaines reste « Chaque mercredi ». Gardées dans `coaching_plans.fixed` › `club`.

**Où, et sur une course** (propriétaire, le même jour : « la discussion ça doit être sur le plan, le coaching ou les
courses non ? »). Le bouton n’est ni dans Santé (l’IA n’en voit rien) ni dans Réglages (`plan_chat.PLACES`). Depuis une course,
la discussion s’ouvre sur elle (`?course=`, 0 = la prochaine, depuis « Mes courses ») : « Où j’en suis ? », « Comment la
courir ? », « La dernière semaine », « Fais le bilan ». Ses chiffres sont écrits dans le message, que l’athlète relit : rien des
courses n’est ajouté au dossier. L’objectif et le temps prévu sont ceux de sa page (`simulator.race_times`).

**La fermer** (propriétaire, le même jour : « la fenêtre de chat il faut pouvoir la fermer facilement »). Une croix en haut à
droite, un glissement vers le bas depuis l’en-tête (ou depuis les messages tant qu’ils tiennent à l’écran), Échap sur ordinateur
quand le champ est vide.

**Par-dessus la page** (propriétaire, 25 décembre 2026 : « quand je réduis le chat ça recharge la page coaching […] ce n’est pas
fluide »). Le bouton n’ouvre plus une page : la discussion se pose sur celle où l’on est, qui reste chargée dessous
(`static/js/chat-button.js` ; tout l’écran sur téléphone, une fenêtre à côté du plan sur ordinateur). La fermer ne demande rien au
serveur. « Appliquer » redessine le calendrier dessous pendant que la discussion est encore ouverte. L’adresse
`/coaching/discussion` reste une page entière : nouvel onglet, sans JavaScript, réponse refusée.

**Le planning du club en photo ou en PDF** (le même jour : « il faut pouvoir uploader les séances de son club aussi »).
`services/chat_files.py` : une photo est réduite par la page (1 600 px, JPEG) et perd ses métadonnées, dans la page puis sur le
serveur ; 4 Mo au plus ; un PDF dont la requête dépasse 60 000 jetons, comptés avant l’envoi, est refusé avec une phrase. Le fichier est gardé chiffré
une heure dans Redis (« quel groupe ? » doit pouvoir y revenir), jamais en base. Le message garde seulement « photo » ou
« pdf ». Les anciennes versions de l’app iPhone ne proposent que « Fichiers » : sans `NSCameraUsageDescription`, iOS ferme l’app
quand on touche « Prendre une photo » (`paceforgeNativeCamera`).

**N’importe quelle photo** (propriétaire, 25 décembre 2026 : « pourquoi quand on joint une photo tu dis automatiquement que c’est
le planning du club ? »). Un fichier envoyé sans un mot partait avec « Voici le planning de mon club. Adapte mon plan. », écrit par
l’app à la place de l’athlète. Plus rien n’est écrit pour lui : son message montre seulement « Photo » ou « PDF », et l’IA lit
« [fichier envoyé sans un mot] » (`FILE_ALONE`). Elle dit d’abord ce que l’image montre, et ne propose des séances club que si des
séances collectives y sont écrites ou s’il le dit. Les anciens messages gardés 30 jours sont lus de la même façon (`OLD_FILE_TEXT`).

**Ce qui part.** Le dossier de l’ajustement au plus étroit (`plan_ai.dossier(narrow=True)`) : aucune donnée de Santé et rien
de Garmin, même quand `PLAN_AI_HEALTH_DATA` et `PLAN_AI_GARMIN_DATA` sont allumés ; plus les séances de renforcement à venir
(placées sans les matins de récupération basse), les séances club à venir, la pause, les règles de ce plan, et les 12 messages d’avant au plus.

**Accord à part** (`users.plan_chat_consent_at`) : ce que l’athlète écrit part aussi, et l’on écrit volontiers sur sa santé.
L’accord de l’ajustement ne vaut pas pour la discussion, ni l’inverse. Le retirer efface la conversation. Les messages
(`plan_messages`) sont gardés 30 jours (choix pratique), effacés à la demande, à l’arrêt du coaching et avec le compte ; ils
sont dans « Télécharger mes données ».

**Ce que l’IA ne fait pas** (`plan_chat.SYSTEM`) : ni diagnostic, ni médicament, ni étude citée de mémoire. Douleur dans la
poitrine ou malaise : arrêter et appeler le 15 ou le 112, en premier. Idées suicidaires : 3114 et 112. Douleur qui dure,
fièvre : pas de course et avis d’un professionnel.

**Coût et limites** : 20 messages par jour et par athlète, 150 pour tout le site (`PLAN_CHAT_DAILY_*`, comptés à part de
l’ajustement, choix pratiques), un message à la fois, 1 000 caractères au plus, effort `PLAN_CHAT_EFFORT` (« medium »). Les
jetons de chaque réponse sont dans `plan_ai_calls` (`trigger = 'discussion'`), jamais son texte. L’appel se fait dans une
tâche (`paceforge.plan_chat_answer`) ; une réponse absente après 4 minutes est dite perdue.

## Les écrans

Demandes du propriétaire, 22 novembre 2026 : « le centre de l’application doit être un calendrier » ; le 26 novembre :
« supprime le max de texte et bouton ». Cette réduction est allée trop loin. Le 2 décembre : « je trouve toujours que
ce n'est pas clair... C'est pas utilisable pour un humain on ne comprend pas ce qu'on doit faire » ; le 4 : « Le
mieux est d'avoir un calendrier peut être global par mois où on affiche les séances prévues, les effectuées avec un
graph de la séance dans chaque case », « ou par semaine sinon selon ce qui est le mieux en terme d'ux » (citations
complètes : docs/decisions.md, 2 et 4 décembre 2026). **La règle depuis : chaque élément dit ce qu’il est et ce
qu’il faut faire, avec le moins de mots qui le disent encore.** Une icône seule, un nombre sans étiquette ou un mot
d’état qu’il faut expliquer est un défaut. Aucune règle du plan n’a changé avec les écrans.

**`/coaching`, de haut en bas** (`partials/coaching_main.html`, la partie remplacée sur place à chaque toucher ;
`services/coaching_screen.py` fait chaque chaîne) :

**Ce qu’un toucher ouvre, sur un téléphone** (propriétaire, 23 déc. 2026 : « C’est quoi le mieux en ux ? […] faut peut
être jour puis séance ? ») : la chose touchée. En semaine, une séance s’ouvre en plein écran, un événement ouvre sa page.
La date ou un jour vide **choisit le jour**, sans rien ouvrir : « + » porte ce qu’on fait d’un jour, et le nomme.
Un jour du mois (ses cases sont trop petites pour y viser une séance) ouvre **le panneau du jour**, qui monte du bas et
ne fait que nommer les séances, sorties et événements du jour, chacun à un toucher ; un jour vide n’ouvre rien.

**« Une séance », « Un événement », « Je suis indisponible », « Faire une pause » sont dans « + » et nulle part
ailleurs**, sur téléphone comme sur écran large (propriétaire, 26 déc. 2026, devant les mêmes lignes dans « + » et dans
le panneau du jour : « ils sont à plusieurs endroit uniformisé et met la ou c’est le plus pertinent » ; le matin même,
« Pourquoi j’ai encore des diffs » ; avant, le 25 : « On a encore les données du jour en doublon ? »). « + » est le
bouton qu’il avait demandé pour ajouter (21 déc.), il est visible et le même partout. La page des événements garde son
« Nouvel événement », l’action de cette page. Le panneau se ferme par ×, en touchant le calendrier, en le tirant vers
le bas, par Échap ou la touche retour ;
ouvrir une séance le ferme d’abord. C’est le bloc de « + » (`partials/coaching_day_menu.html`), pas un second. Sources :
un panneau pour une tâche courte liée à l’écran, un seul à la fois, un bouton de fermeture visible, une vraie page pour
ce qu’on lit longtemps ([NN/g](https://www.nngroup.com/articles/bottom-sheet/),
[Apple](https://developer.apple.com/design/human-interface-guidelines/sheets)).

Sous le calendrier d’un téléphone, rien n’est redit (« Pourquoi remettre la séance en dessous ? », « Tu as remis les
boutons en bas », « encore les données du jour en doublon ? ») : seulement un agenda plein, une séance partie ailleurs. Une
séance faite dont le ressenti manque le dit sur sa propre ligne de la semaine (« Dis ton ressenti »). Sur un écran large, le jour reste à côté du mois (sous la semaine), et « + » porte ses actions.

1. **L’en-tête** : une ligne, « J‑54 · Trail des Crêtes · 5h00 » (le temps est le lien de la page de course ; sans
   course, le mot de l’intention), et « Options » (un bouton qui dit son nom).
2. **Le plan d’un coup d’œil** : une barre par semaine, haute comme son temps prévu, colorée par sa phase ; la
   semaine en cours soulignée et marquée « cette semaine », la semaine ouverte teintée et soulignée (22 déc. 2026) ; la plus haute et la semaine en cours portent leurs heures.
   **Juste dessous, la légende des phases présentes, sur une ligne** : leur couleur et leur nom seulement (« Base »,
   « Spécifique », « Affûtage », « Course »). Toucher une barre ouvre sa semaine (et son mois). Les dates des phases
   et **la phrase tirée du plan** sur son volume (`coaching_screen.volume_line`) — « De 3h00 à 8h15 par semaine ; une
   semaine plus légère sur quatre. », et quand il cesse de monter sa vraie raison : « Plafonné à 11h25 : le plafond
   pour une course de 12h49. » ou « Plafonné à 8h35 : trois jours de course, sortie longue de 3h30 au plus. » — sont
   en tête de « Modifier mon plan » › « Comment mon plan est écrit » (`services/coaching_method`), plus sous les barres (propriétaire, 6 déc. 2026 :
   « Il faut alléger la partie coaching il y a trop d'informations »).
3. **Le calendrier, en semaine ou en mois.** Les deux vues sont dans la page ; la feuille de style en montre une : le
   **mois sur un écran large, la semaine sur un téléphone** (propriétaire, 18 déc. 2026 : « Met la vue mois par
   défaut », puis 21 déc. 2026 : « Pour le coaching prévu réalisé peut être la vue semaine est mieux sur
   téléphone ? » : sur un téléphone, la carte de chaque séance dit le temps couru contre le prévu, ce que la pastille
   du mois ne peut pas). « Semaine | Mois », en vue sur toutes les largeurs, change de vue sur place et **retient le choix
   sur l’appareil** (`localStorage`, clé `pf-coach-vue-3` : les choix d’avant le 21 déc. sont oubliés une fois, lu avant le dessin de la page ; sans lui, la vue de l’écran ; sans JavaScript, les
   deux sont des liens `?vue=semaine|mois`). Sur la même rangée, à droite, ‹ › (et « Aujourd’hui ») de la vue montrée ;
   le titre dessous, sur une ligne : « 30 nov. – 6 déc. » (« Semaine du » au lecteur d’écran seul), « Décembre 2026 ».
   - **La semaine** : sur un téléphone, sept rangées pleine largeur — la date, la séance en un mot et sa durée, son
     graphique à une largeur lisible, « pas faite », « prévu 55′ » quand le fait diffère, « Indispo », « Hors plan » ;
     ‹ › et un balayage changent de semaine. Sur un écran large, sept colonnes avec la carte entière de chaque séance :
     ses blocs et leurs cibles se lisent sans l’ouvrir.
   - **Le mois** : lundi → dimanche, une rangée par semaine, aujourd’hui marqué, les jours hors du plan en retrait. Sur
     un écran large, chaque case montre la séance (son mot, sa durée, son graphique) ; sur un téléphone, une grille
     compacte (la date, une marque colorée par séance avec sa durée) qui sert à sauter à un jour.
   - **La ligne de chaque semaine** (à gauche de sa rangée sur un écran large, au-dessus sur un téléphone, en tête de
     la vue semaine) : « Spécifique · 3h59 faites · 8h15 prévues » (la phase en petit, dans sa couleur ; « 5h30 prévues »
     pour une semaine à venir) avec une fine barre de progression. **Depuis le 9 décembre 2026, plus aucune phrase sur un changement automatique de la semaine** (propriétaire : « Semaine allégée, c’est aussi le genre de texte dont on se fout » — ni « Semaine allégée… », ni « Mardi est plein… », ni la lecture d’une sortie, ni un jour indisponible) : ce qui a changé et pourquoi reste sur le jour de la séance ; l’avertissement « deux jours durs de suite » est parti à son tour le 24 décembre 2026 (« Retire le message »). Avant : au plus **une phrase courte** quand le plan a changé la semaine tout seul (« Semaine allégée : plusieurs séances manquées la
     semaine dernière. », « Mardi est plein : séance déplacée à vendredi. », « Dimanche indispo : séance déplacée à
     vendredi. »), ou deux jours durs de suite qu’un déplacement a faits.
   - **Chaque jour** dit son état en mots, la couleur ne fait que le répéter : une séance **prévue** est entourée (son
     mot — « Footing », « Seuil », « Côtes », « Longue », « Séance intense » —, sa durée, le dessin de sa structure :
     échauffement, efforts, récupérations, retour au calme) ; **faite**, elle est pleine, avec la durée courue, le
     dessin de la sortie réelle (ses tours, `activity_laps` : aucun flux n’est lu ; un bloc uni sans tours) et
     « prévu 55′ » à côté quand elle diffère ; **pas faite** est en pointillés et le dit ; une séance **déplacée**
     laisse sur son jour « Footing → ven. 11 » ; un jour **indisponible** est hachuré, « Indispo » (une séance qu’aucun
     autre jour n’a prise y dit « à déplacer ») ; une sortie **hors plan** est faite, « Hors plan ». Le lecteur
     d’écran entend chaque case en une phrase : « mercredi 2 décembre, séance intense faite, 1 heure 03, prévu 1 heure
     35 ». Au clavier : un seul jour dans l’ordre de tabulation, les flèches se déplacent (une rangée = une semaine
     dans le mois), Début / Fin, Entrée ouvre le jour.
   - Il n’y a plus de rangée « semaine prochaine » ni de carte en haut de page : le calendrier montre la suite en
     place.
4. **Le jour choisi** (`#jour` : à côté du mois sur un écran large, sous le calendrier sinon, et sur la page même
   sans JavaScript), en blocs titrés :
   - **La séance dessinée** (propriétaire, 22 décembre 2026 : « Un peu basique non ? Il faut que ce soit visuel avec les
     cibles ») : `services/coaching_picture`. Simplifiée le soir même (« Simplifie […] Rend plus visuel »). Plusieurs
     blocs : leur dessin dans le temps, hauts comme leur intensité (les quatre niveaux du plan), sans axe ni libellés,
     et les zones visées sous chaque ligne du tableau. Un seul bloc : pas de graphique (il serait plat), sa durée et sa
     distance en grand sur sa couleur, puis deux tuiles, l’allure et le cardio, un chiffre et son cran chacune. Sur un
     téléphone, aucune barre de défilement à côté de la séance ouverte. Aucun nombre nouveau. Rien n’est dessiné pour une
     course, ni pour une séance dont le contenu n’est pas celui du plan (séance fixe, événement).
   - **« Prévu »** : la séance en petit tableau, une ligne par bloc avec ses cibles concrètes, chaque nombre étiqueté
     (`coaching_screen.plan_lines`) : « Échauffement · 15 min · pas plus vite que 5:40 /km · 112–148 bpm »,
     « 6 × 3 min · 4:05–4:15 /km · 171–181 bpm en fin d’effort », « Récup · 2 min · trot », « Retour au calme ·
     12 min ». Une séance à venir de plusieurs blocs se lit en cartes (propriétaire, 25 déc. 2026 : « continue sur
     la visualisation » ; `coaching_picture._steps`, macro `step_cards`) : sa durée et sa distance en grand sur sa
     couleur, son dessin, puis une carte par bloc — nom, durée, chaque cible en chiffre, le cardio avec ses zones ;
     la récup entre deux efforts est dite sur la carte des efforts. Le tableau reste à côté de « Fait ». Les allures viennent de la vitesse critique (« L’intensité »), jamais en côte (« en côte, à l’effort ») ;
     le cardio de la FC max, à l’athlète seul ; la sensation seulement quand aucun nombre n’existe. Puis « Total
     45 min » et « Distance prévue ≈ 8,3 km » (le temps aux allures visées, quand chaque bloc en a une). La séance fixe
     dit que son contenu est celui de l’athlète, à sa durée habituelle. Le créneau de l’agenda et « Autre créneau ».
   - **« Fait »** (depuis le 23 décembre 2026, sur la page de l’activité : « La page d’une séance faite » ; ici pour la
     personne qui suit le plan) : la sortie réelle — distance, temps, allure moyenne, cardio moyen (l’athlète seul), dénivelé (et le
     dénivelé visé) —, son dessin et ses chiffres, exactement ceux de la page de l’activité (`services/session_result.py`,
     `partials/_session.html` : le seul module qui affiche une séance faite), le lien de l’activité ; puis la
     comparaison en **une phrase** (« 19 min de moins que prévu. », « Durée prévue tenue. ») et ce que le plan a
     changé tout seul à cause d’elle (« Le plan l’a comptée comme une séance intense. », « Mercredi devient une récup. »,
     « Ton fartlek passe à vendredi. »). Le titre dit « Fait · 1h03 (prévu 1h35) » : « Fait autrement » n’existe plus.
   - **« Ressenti »** : l’échelle 1 à 5 avec **ses cinq mots en vue** (Très facile, Facile, Bien, Dur, Très dur)
     (« Ton ressenti ajuste les semaines suivantes. » retiré le 8 décembre 2026, propriétaire : texte inutile). Il vit
     sur la séance faite.
   - **« À emporter »** : une séance à venir d’1 h 30 ou plus dit combien de glucides prendre par heure, « jusqu’à » 30,
     60 ou 90 g selon sa durée, les bandes de la page de course (Jeukendrup 2014 ; `race_prep.FUEL`).
   - **Les actions, en mots**, seulement celles qui s’appliquent, la principale en bouton plein : « C’est fait »,
     « Pas faite », « Déplacer » (« Reporter » pour une séance manquée), « Modifier », « Ajouter une note ».
     « Pas tous les mercredis » (la séance fixe posée par l’habitude) et « C’est ma séance de mardi » (une sortie hors
     plan) sont sur la page de l’activité.
   - **« Je ne suis pas disponible ce jour »** (et « Finalement, je suis disponible » ; à l’écran « Indispo » et « Disponible » depuis le
     22 déc. 2026 ; « Je suis indisponible » et « Je suis disponible » dans « + » et le panneau du jour depuis le 23, dans « + » seul depuis le 26)
     pour chaque jour à venir : la date
     est gardée avec le plan (`coaching_plans.fixed`, sous « off », à côté des jours refusés à la séance fixe —
     `coaching.set_off`) et le plan déplace la séance de ce jour **par le chemin d’un jour plein de l’agenda**
     (`coaching_slots.place` : un autre jour libre de la même semaine, jamais deux jours durs de suite, seulement une
     séance générée que personne n’a touchée ; sans agenda, `coaching_agenda.avoid` ; avec, la date rejoint ses jours
     « absent »). La case dit où la séance est allée ; le jour dit « Indispo », seul. Le jour même, « Déplacer » à la main.
     Retirés le 8 décembre 2026 (propriétaire : texte inutile) : « · tu as dit ne pas pouvoir courir ce jour. », « Le
     plan déplace la séance de ce jour. » à côté du bouton, et sur la séance arrivée « : tu n’es pas disponible ce
     jour-là. » (reste « Déplacée de mardi 3. »).

**Avec l’ajustement par une IA** (« L’ajustement par une IA » ; seulement tant que la fonction existe pour
l’athlète, rien du tout sinon, jamais sur la page de la personne qui suit le plan) : une séance changée par l’IA dit
« ajustée » sur sa propre ligne dans sa case (comme « pas faite ») et au lecteur d’écran (« …, ajustée
automatiquement ») ; la clé sous la grille ne le redit pas. Le jour montre l’ajustement après « Prévu » et avant les
actions, **aussi court que possible** (propriétaire, 6 déc. 2026) : une ligne « Ajustée automatiquement le 4 déc. »
(ni titre, ni nom de la séance répété : il est juste au-dessus ; le lecteur d’écran l’entend), avant → après étiquetés
(« Durée 50 min → 40 min »), « Pourquoi : » en une phrase, « Annuler cet ajustement », dont l’annulation redessine le
jour entier (« Prévu » montre aussitôt la séance revenue) ; « Prévu » imprime la cible posée par l’IA (son cardio
jamais à la personne qui suit). **La phrase de la semaine** nomme l’IA en premier (« 2 séances ajustées
automatiquement. », un lien qui ouvre le premier jour ajusté), puis, dans cet ordre, la lecture d’une sortie, un jour
indisponible, l’agenda, l’allègement de la semaine, la semaine de course de la séance fixe : une phrase au plus.
Les options ont une ligne « Ajustement par une IA » et son état réel (« Activé » / « Désactivé »), qui mène à
son accord, puis à son interrupteur ; « Comment ça marche » en a la phrase. Le consentement (carte commune, `partials/_ask.html`,
depuis le 25 décembre 2026) tient en une question et des pictogrammes, son détail en deux phrases — ce qui est envoyé (le plan, le ressenti, les séances faites dont l’allure et la fréquence cardiaque), à qui
(Anthropic, hors de l’Union européenne), pour quoi, et que le désactiver l’arrête aussitôt — ; le reste est derrière
« Politique de confidentialité » (la section « IA » de la politique de confidentialité).

**La clé sous la grille** dit les couleurs (« Facile », « Qualité », « Sortie longue », « Course ») et « entouré :
prévu · plein : fait » ; ce qu’une case dit dans son propre mot (« pas faite », « hors plan », « Indispo »,
« ajustée ») n’y est pas répété. Seule exception : les petites cases du mois sur un téléphone, qui ne gardent que la
durée, y ajoutent « pas faite » et « hors plan ». **Les attributions** (« Données fournies par Garmin … », COROS)
restent sous le titre de chaque vue qui montre leurs données, une fois par vue (une deuxième sortie Garmin du même
jour ne la répète pas) ; « Pour la forme et la performance uniquement : ce n’est pas un avis médical. » une fois, en
bas de la page.

**L’adresse d’une notification.** `/coaching?jour=AAAA-MM-JJ#ressenti` ouvre ce jour, sa semaine et son mois ;
`#ressenti` est posé sur le ressenti de la séance faite de ce jour (sinon sur le jour lui-même). `?d=` est la même
adresse, gardée pour les liens d’avant ; `?w=` une semaine, `?m=AAAA-MM` un mois, `?vue=semaine|mois` la vue.

**« Modifier mon plan »** (`/coaching?refaire=1`, le bouton « Modifier » sur la ligne de l’objectif). Tout ce qui règle
le plan est là, et nulle part ailleurs (propriétaire, 24 déc. 2026 : « met juste dans coaching dans le plan non ? »,
« toute la partie entrainement en fait irait dans coaching ? »). Une ligne par réglage, chacune se comprend seule et
montre sa valeur (`coaching_plan.html`, `partials/coaching_plan_rows.html`, `routers/coaching._plan_page`) :

- **« Objectif et volume »** : « Changer » ouvre son écran (`&objectif=1`), où la semaine se redessine à chaque réponse.
  « Tu cours aujourd’hui » y est dit, lu dans les activités, et demandé seulement sans historique.
- **« Mes disponibilités »**, ouverte et réglable sur place : les jours, celui de la sortie longue, « En semaine, par
  jour », puis « Enregistrer », qui n’apparaît qu’au premier changement (`POST /coaching/dispos`,
  `coaching.set_availability`). L’objectif, le volume et l’avancement restent ; seules les séances à venir sont
  réécrites. « Objectif et volume » ne les redemande pas (l’écran de départ et une personne qui suit, si).
- « Éviter mes rendez-vous », « Adapter à ma forme », « Ajustement par une IA ».
- **Envoyer et partager** : « Envoyer mes séances sur ma montre » (sans marque), « Voir mes séances dans mon agenda »,
  « Partager mon plan ».
- « Comment mon plan est écrit » et « Arrêter le coaching » (`partials/coaching_plan_about.html`).

**Réglages** garde ce qui est général : connexions, profil (poids, sexe, date de naissance, FC maximale : ils servent
aussi à Santé et aux courses), notifications, données, compte. Seule exception : un accord à l’IA encore donné sans plan
s’y retire (Données). « Suivre un plan » est une action : dans « + » de Coaching.

Les formulaires reviennent sur leur ligne (`tool_url`). Le chemin reste `/coaching` : l’app iPhone installée ne remet le
calendrier du téléphone qu’à cette page (`mobile/src/phone-calendar.ts`). Les anciennes adresses `/settings?outil=…` et
`/coaching?outil=…` (liens envoyés, retour d’agenda des apps installées) y mènent, ligne ouverte.

**« Comment mon plan est écrit »** (sous « Modifier mon plan » ; ailleurs dans ce document, son ancien nom : « Comment ça
marche »). Refait le 23 décembre 2026 (propriétaire : « pas dingue en terme d’ux » ; c’était une liste d’une vingtaine
de paragraphes). D’abord le plan de l’athlète : ses phases, leur couleur, leurs dates, celle du moment (la phrase du
volume les suit). Puis trois chiffres : 80 % en aisance, une ou deux séances dures au plus, +10 % au plus par sortie. Puis les
règles par question, repliées. Seules celles de ce plan sont dites (intention, niveau, sport, nombre de jours, course) :
`services/coaching_method.method`.

**Les mots.** La fonction et son onglet s’appellent « Coaching » ; l’onglet « Courses » garde son nom. **À
l’intérieur, les écrans ne disent jamais « coach »** (propriétaire, 22 novembre 2026 : « décide ce qui est le
mieux » — le plan est automatique, et le mot laissait croire qu’il fallait un coach humain). Ce document, le code,
les routes et les tables gardent « coach » pour le rôle : la personne qui suit le plan de quelqu’un d’autre.

| Ce que dit l’écran | À qui |
|---|---|
| « Partager mon plan », avec une ligne : « La personne à qui tu donnes le code voit ton plan et peut l’ajuster. Tes données de santé : seulement si tu le décides, pour chaque personne. » (avant le 8 décembre 2026 : « … ; jamais tes données de santé. »), puis sous chaque « <Prénom> suit ton plan » l’interrupteur « Montrer aussi mon cardio et ma récupération à <Prénom> » | L’athlète |
| Le lien « Santé de <Prénom> » (interrupteur allumé) ; éteint : rien du tout (la ligne « <Prénom> ne partage pas son cardio ni sa récupération. » a été retirée le 8 décembre 2026 à la demande du propriétaire : une information dont le lecteur ne peut rien faire) | Qui suit un plan |
| « Suivre un plan » (la tuile des options), « Suivre le plan de quelqu’un » (le lien de l’écran de départ) ; l’écran du code s’appelle « Suivre un plan » (la liste « Plans suivis » est retirée le 8 décembre 2026) | Qui suit un plan |
| Un commentaire et « Modifiée par … » sont signés d’un **prénom** : « Florent », « Modifiée par Florent » ; côté coach, « Modifiée par Stella ». Jamais « Modifiée par toi » (retiré le 23 décembre 2026, propriétaire : « Ça dit modifié par moi mais je n’ai rien créé ») : on ne le dit que d’un changement fait par quelqu’un d’autre. L’auteur d’un commentaire n’est pas enregistré : le prénom n’est écrit que si une seule personne suit le plan ; sinon « Commentaire », « Modifiée par la personne qui suit ton plan ». | Les deux |
| « La personne qui suit ton plan ne voit jamais pourquoi. » (l’option « forme », l’ajustement par une IA) ; dès que l’athlète montre son cardio et sa récupération à quelqu’un : « Seules les personnes à qui tu montres ton cardio et ta récupération voient pourquoi. » | L’athlète |
| « la personne avec qui tu partages ton plan » : le rôle, dit en toutes lettres | La politique de confidentialité |

- **« Déplacer »** : depuis le jour, « Déplacer », puis le jour voulu — les jours du calendrier deviennent les boutons
  d’un formulaire (le clavier et le lecteur d’écran les prennent). Une séance encore à faire va sur **n’importe quel
  jour à partir d’aujourd’hui** et y reste **épinglée** ; une séance manquée plus tôt cette semaine se « Reporte » ; un
  jour passé de cette semaine qui porte une sortie hors plan est accepté aussi. **Deux jours durs de suite ne sont
  jamais refusés** : les jours concernés disent « 2 jours durs » pendant le choix, la semaine n’en dit rien ensuite (24 décembre 2026 ; la ligne qui expliquait
  « 2 jours durs » est retirée le 8 décembre 2026, propriétaire : texte inutile). Le nouveau
  jour de la séance s’ouvre ensuite.
  Refait le 25 décembre 2026 (propriétaire : « Déplacer les séance c’est pas très bien fait au niveau ux ») : au bas de
  l’écran, la séance en main, « Semaine suivante », « Annuler » ; chaque jour possible porte un signe, deux flèches
  (les deux séances échangent leur jour) ou + (le jour la prend) ; les autres sont pâles.
- **À la main** (`static/js/coaching-calendar.js` ; ses seuils sont des gestes, pas des règles d’entraînement) : une
  souris soulève une séance après 5 px, un doigt après 250 ms sans bouger. **Ce qui se voit avant de lâcher est ce qui
  se passe** : le bloc lui-même reste sous le doigt, sa place est en pointillés sur le jour visé, et la séance qui y
  était va tout de suite au jour laissé. Près d’un bord, la page défile. Tenue 0,5 s sur « Semaine suivante » (en haut
  de l’écran ; ‹ › à la souris), la semaine tourne sans lâcher (une seule par appui : la main quitte le bouton avant la suivante) : la page de « Déplacer » arrive et ses jours font foi.
  Lâchée ailleurs, Échap, ou sans réseau : elle revient à son jour. Le serveur dit tout (`coaching_view.drops`,
  `data-trade`). Une sortie hors plan posée sur une séance de sa semaine : « C’est ma séance de … ».
- **« Annuler »** après un déplacement (7 s à l’écran) : les séances reviennent exactement comme avant, épingle comprise
  (`coaching.moved`, `coaching.moved_back`, `POST /moved-back`). Rien n’est gardé en base : l’état d’avant est chiffré
  dans la page, valable dix minutes, refusé si une des séances a changé depuis. Vérifié par
  `tests/browser/coaching-move.cjs`.
- Chaque toucher remplace la partie du milieu sur place (htmx) ; sans JavaScript, les mêmes liens et formulaires
  renvoient à la page, sur `#jour`.
- **Une seule navigation entre les plans** (propriétaire, 8 décembre 2026 : « On ne peut pas améliorer quand on suit
  des gens l’interface, la simplifier ? ») : sous le titre « Coaching », la rangée « Mon plan · <Prénom> » —
  « Mon plan » (ou l’écran de départ pour qui n’en a pas), chaque plan suivi. Un autre code : « + » › « Suivre un
  plan », ou « Suivre un autre plan » sous un plan suivi. Plus de liste
  « Plans suivis » à traverser, plus de retour vers elle, plus de titre au prénom (la pastille pleine dit de qui est
  le plan). Sans plan à soi, `/coaching` mène au premier plan suivi ; « Ne plus suivre » ramène à `/coaching`.
- `/coaching/athletes` (« Suivre un plan ») : le champ du code, rien d’autre. `/coaching/athletes/<id>` : **le même
  calendrier**, en lecture, au prénom de l’athlète, avec ce que la personne qui suit peut faire (ajouter, déplacer,
  modifier, supprimer une séance ; « Commenter »). Interrupteur de l’athlète éteint (par défaut) : **jamais** les
  données de Santé, les cibles de cardio, le cardio moyen ni le cardio des tours, la lecture d’une sortie ; une séance
  allégée par la forme lui dit « Séance adaptée ce matin ». Allumé : tout cela en lecture (« Ce que voit la personne
  qui suit ton plan »). **Toujours jamais** : les jours indisponibles et les raisons de l’agenda, les boutons du
  ressenti (il le lit), les corrections d’une lecture, « Alléger aujourd’hui », « Annuler cet ajustement ».
- Le lien : l’athlète touche « Partager mon plan » → un code de 8 caractères affiché une fois, valable 7 jours et
  une seule fois, stocké par son empreinte → le coach le saisit. L’athlète retire l’accès, le coach arrête de
  suivre : immédiat dans les deux sens. « Arrêter le coaching » supprime le plan, ses séances, les liens et les codes.

## Ce que voit la personne qui suit ton plan

Propriétaire, 8 décembre 2026, qui suit les plans de ses athlètes, après qu’on lui a expliqué ce que la personne qui
suit un plan ne voyait pas : « Je veux voir toute ces données en fait ». Ce sont les données de santé de l’athlète
(RGPD art. 9) et le panneau de partage promettait « jamais tes données de santé » : rien ne s’allume donc par défaut
ni du côté de la personne qui suit. **L’athlète décide, pour chaque personne**, d’un interrupteur dans « Partager mon
plan », sous « <Prénom> suit ton plan » :

> **Montrer aussi mon cardio et ma récupération à <Prénom>**
> <Prénom> verra aussi ton cardio, ta récupération, ta page Santé et la raison des ajustements. Tu peux l’arrêter à
> tout moment.

La phrase du panneau reste vraie dans les deux états : « La personne à qui tu donnes le code voit ton plan. Tu
choisis si elle peut aussi le modifier, ou seulement le voir. Tes données de santé : seulement si tu le décides, pour
chaque personne. »

| | Éteint (par défaut, et tout lien d’avant) | Allumé pour cette personne |
|---|---|---|
| Semaine, mois : les cases | Le nom, la durée, le dessin ; jamais de FC | + les cibles de cardio de la carte de la semaine, « ajustée » (IA) |
| Le jour, « Prévu » | L’allure ; jamais la plage de FC | + la plage de FC (jamais « Confirme ta FC max ») |
| Le jour, « Fait » | Distance, temps, allure, D+, les tours sans leur FC | + « Cardio moyen », la FC des tours (le graphique de l’activité) |
| Les raisons | « Séance adaptée ce matin », « Semaine allégée. », la raison d’une lecture qui change une séance | + « Séance allégée : récupération basse ce matin » (lien vers « Santé de <Prénom> »), « Récupération basse ce matin. », la raison d’une semaine allégée, chaque ajustement par l’IA avec « Pourquoi », la lecture d’une sortie (« Le plan l’a comptée comme une séance intense. ») |
| Santé | Rien : ni ligne, ni bouton qui demande | Le lien « Santé de <Prénom> » → `/coaching/athletes/<id>/sante` : la page Santé de l’athlète telle qu’elle la voit (les trois cadrans, les courbes, le sommeil, la récupération, la charge, les zones de FC, la FC en footing), en lecture |
| Les attributions | Garmin sous une sortie Garmin (comme avant) | + COROS sous une sortie COROS et sous la ligne de récupération, « Calculé à partir de données d’appareils Garmin », « Pour la forme et la performance uniquement : ce n’est pas un avis médical. » (toujours en bas de « Santé de <Prénom> ») |

**Toujours caché, quel que soit l’interrupteur** : l’agenda (heures occupées, jours pleins, « Indispo » et sa raison,
« Autre créneau ») — le propriétaire a demandé les données de santé, pas l’agenda ; le lieu, le départ et la carte des
sorties (aucun lien vers la page d’une activité, ni depuis Santé) ; **le poids et la composition corporelle** (la
section « Tendances » de Santé n’est pas rendue) : sa phrase vise le cardio et la récupération qu’on venait de lui
décrire, pas le poids — à lui de le dire s’il le veut ; l’e-mail de l’athlète ; les autres personnes qui suivent le
plan ; Réglages, l’export, toute connexion de source.

**Les droits d’écriture ne dépendent pas de cet interrupteur** (voir « Modifier ou seulement voir » ci-dessous) :
une personne qui peut modifier ajoute, déplace, modifie et supprime une séance, commente, et change les réponses du
plan. Aucune n’a ni « Annuler cet ajustement », ni « Alléger aujourd’hui », ni les
corrections d’une lecture, ni le ressenti, ni l’interrupteur de l’option « forme » : ce sont les routes de l’athlète
(`own_scope`).

**Les règles.**
- `coaching_links.health_shared_at` (migration `d5e6f7a8b9c1`) : la date du choix ; NULL = éteint. Lu à chaque
  requête (`coach_scope` → `Scope.health`, `services/coaching.health_shared`) : éteint, la page suivante ne montre
  plus rien et « Santé de <Prénom> » répond 404 ; les pages ne sont jamais mises en cache (`private, no-store`).
- Seul l’athlète l’allume : `POST /coaching/coaches/<id>/sante` (`own_scope`, la même protection contre les envois
  d’un autre site que tout formulaire) ; la personne qui suit n’a aucune route pour le faire (404, 405).
- **L’accord de l’athlète sur ses données de santé est un préalable** : sans lui, pas d’interrupteur (une ligne mène
  à Réglages) et rien n’est montré ; le retirer (`erase_health_data`) éteint tous les interrupteurs ; un accord donné
  de nouveau (nouveau texte) ne rallume pas un choix plus ancien (`health_shared_at` doit suivre l’accord).
- « Retirer l’accès », « Ne plus suivre », « Arrêter le coaching » et la suppression d’un des deux comptes
  suppriment le lien, et le choix avec lui ; revenue avec un nouveau code, la personne repart éteinte.
- L’export de l’athlète (`coaching.json › coachs`) dit, pour chaque personne, `depuis` et `voit_sante_depuis`.
- Politique de confidentialité : une ligne « Coaching (bêta) · ton cardio et ta récupération montrés » (ce qui est
  montré, jamais l’agenda, le lieu, le poids ni l’e-mail ; consentement explicite par personne, après l’accord sur
  les données de santé ; « Tu l’arrêtes à tout moment en touchant le même interrupteur. ») ; les lignes « ta forme »
  et « ajustement par une IA » et la section IA ne disent plus « jamais pourquoi » mais « pourquoi, seulement si tu
  lui montres ton cardio et ta récupération » ; la ligne COROS ajoute l’exception. Les CGU ne décrivent pas le
  partage d’un plan : inchangées.
- Contrats : COROS (art. 8.12), Strava (accord d’API) et Garmin (attribution) — ce qui est montré désormais, avec
  l’accord de l’athlète, est dans leurs « Ce qui reste hors du code (au propriétaire) »
  (`docs/official-connectors.md`, `docs/strava-connexion.md`).
- Tests : `tests/test_coaching_follower_health.py`, `tests/test_coaching_follower_health_ai.py` (les deux états ;
  aucune valeur de santé semée n’apparaît dans les pages de la personne qui suit tant que l’interrupteur est éteint).

### Modifier ou seulement voir

Propriétaire, 20 décembre 2026 : « est-ce que plusieurs personnes peuvent regarder le plan de coaching de quelqu’un, le
mettre à jour, créer des séances et le modifier ? », puis « les deux » à la question : un rôle « lecture seule » pour
les proches, et les réglages du plan pour la personne qui l’entraîne. Plusieurs personnes peuvent suivre un même plan
(une ligne `coaching_links` par personne, comme avant).

| | Peut modifier (et tout lien d’avant) | Voit seulement |
|---|---|---|
| Comment | L’interrupteur « <Prénom> peut modifier mon plan », une fois la personne là | Le code (« Créer un code »), un seul depuis le 24 déc. 2026 |
| Les séances | Ajouter, modifier, déplacer, supprimer, commenter | Les voir, toutes ; aucun bouton, rien à glisser |
| Les réponses du plan | « Modifier le plan de <Prénom> » → `/coaching/athletes/<id>/reglages` : l’écran de « Refaire le plan » (objectif, jours, sortie longue, volume, semaines de pic), le plan de l’athlète refait à partir d’aujourd’hui, ses séances faites gardées ; chaque ligne parle de l’athlète (« Ce que veut <Prénom> », « Sa première semaine », « sa course »), jamais à lui | Rien (une ligne : « <Prénom> te montre son plan : tu le vois, sans le modifier. ») |

**Restent à l’athlète, quel que soit le rôle** : créer ou arrêter le plan, le ressenti, « C’est fait » / « Pas
faite », « Indispo », l’agenda, la séance fixe, l’option « forme », les corrections d’une lecture, le partage.

**Les règles.**
- `coaching_links.can_edit` et `coaching_invites.can_edit` (migration `a2b3c4d5e6f7`, vrai par défaut : rien ne change
  pour un lien d’avant). Le code de la page ne donne que la vue ; un nouveau code tapé par une personne qui suit déjà
  ne change pas son droit : l’interrupteur seul le dit.
- L’athlète le change à tout moment, par personne, d’un interrupteur « <Prénom> peut modifier mon plan » sous son nom
  (`POST /coaching/coaches/<id>/droits`, `own_scope`). Lu à chaque requête (`coach_scope` → `Scope.edit`) : la
  requête suivante le respecte.
- Côté serveur, chaque route qui change le plan (`/sessions…/edit`, `/move`, `/note`, `/delete`, `/sessions`,
  `/reglages`, `/apercu`, `/plan`) répond 404 à une personne qui voit seulement (`_writable`, `editor_scope`) ; côté
  écran, `coaching_screen.page(readonly=True)` ne donne aucune action et rien à déplacer.
- L’export : `coachs[].peut_modifier`, `athletes_suivis[].peut_modifier`.
- Tests : `tests/test_coaching_follower_rights.py`.

## Sur la montre Garmin

Propriétaire, 8 déc. 2026 : « Il faut que le plan soit envoyé à sa montre maintenant ». Pour un athlète relié par la
connexion officielle Garmin Connect dont le lien accorde `WORKOUT_IMPORT`, les séances encore prévues des 14 prochains
jours partent dans son calendrier Garmin Connect comme entraînements structurés, et suivent le plan
(docs/official-connectors.md › « Les séances du plan sur la montre »). **Sans interrupteur** (propriétaire, 9 décembre
2026 : « Pas besoin d’interrupteur pour envoyer les séances, fais-le automatiquement ») : le choix de l’athlète est
celui qu’il fait sur la page d’autorisation de Garmin Connect. Sur la page :
- rien tant que l’envoi marche (ni état, ni ligne par séance : la ligne « Sur ta montre Garmin » est retirée) ;
- un lien sans la permission (tous ceux d’avant le 8 décembre 2026) : une ligne des Options et un bouton du bloc Garmin de
  Réglages, « Envoyer mes séances sur ma montre », qui rouvrent l’autorisation de Garmin Connect.
La personne qui suit le plan ne voit jamais l’état de la montre et sa page ne déclenche aucun envoi : un changement
qu’elle fait arrive sur la montre par la tournée horaire. `GARMIN_TRAINING_ENABLED` faux : rien de tout cela n’existe.

## Le calendrier synchronisé

`GET /coaching/cal/<jeton>.ics` : un flux iCalendar, sans session.

- Un événement par séance, des 30 derniers jours à la fin du plan : **avec une heure** (`DTSTART`/`DTEND` en UTC,
  affiché « occupé ») quand la séance a un créneau (« Mon agenda »), sinon d’une journée entière (`VALUE=DATE`,
  `TRANSP:TRANSPARENT`). L’`UID` ne change pas quand une séance reçoit ou perd son heure : le calendrier la met à
  jour sur place. `SUMMARY` « Footing 45 min » ; `DESCRIPTION` la structure, le dénivelé à viser s’il y en a un et,
  pour une séance à faire, la cible seule en une ligne quand elle a un chiffre (« Cible pendant les efforts :
  4:00–4:15 /km sur le plat, 168–177 bpm. ») ; sans chiffre, la consigne (le test de la parole) comme avant.
- `UID` stable (l’identifiant de la séance : une régénération réécrit la ligne en place), `SEQUENCE` son nombre de
  changements, `DTSTAMP` et `LAST-MODIFIED` son dernier changement : une modification arrive dans le calendrier
  abonné à son prochain rafraîchissement. Une séance supprimée ou annulée n’est plus dans le flux.
- **Les événements** (`docs/evenements.md`) y sont aussi : à leur heure (celle du lieu, lue à l’horloge de l’athlète),
  avec le lieu, les infos et le lien ; un stage sur ses jours entiers ; « Peut-être : … » en provisoire, sans occuper
  l’agenda. Celui qui compte comme une séance n’est écrit qu’une fois, avec la durée de la séance
  (`coaching_ics.event_lines`, `UID` `evenement-<id>`). Annulé ou refusé, il quitte le flux.
- Lignes CRLF, pliées à 75 octets, texte échappé (RFC 5545).
- La page propose trois boutons, un toucher chacun, et aucune adresse visible (propriétaire, 24 novembre 2026 : « on
  ne va pas rentrer d'URL à la main ») : **« Calendrier Apple »** (le lien `webcal://`, que l’app remet au
  système), **« Google Agenda »** et **« Outlook »**, la page « ajouter par URL » de chaque fournisseur avec l’adresse
  du flux dans le lien (`routers/coaching.feed_urls`) ; puis, discret, « Copier l’adresse » pour une autre
  application de calendrier (l’adresse est copiée sans être affichée). « Régénérer le lien » en crée un nouveau,
  l’ancien ne répond plus.

| Bouton | Lien | D’où vient le format | Rafraîchissement |
|---|---|---|---|
| Calendrier Apple | `webcal://paceforge.fr/coaching/cal/<jeton>.ics` | le schéma `webcal` ouvre l’abonnement de Calendrier (iPhone, Mac) | celui du client, qui suit à peu près `REFRESH-INTERVAL` |
| Google Agenda | `https://calendar.google.com/calendar/render?cid=<webcal://… encodé>` | non documenté par Google ; publié par Simon Willison (« Providing a "subscribe in Google Calendar" link for an ics feed », til.simonwillison.net) et repris par les widgets d’ajout au calendrier ; vérifié le 24 novembre 2026 : l’adresse renvoie vers la connexion Google en gardant `cid` | celui de Google, qui n’en publie aucun ; plusieurs sources rapportent moins d’une fois par 24 h |
| Outlook | `https://outlook.live.com/calendar/0/addfromweb/?url=<webcal://… encodé>&name=PaceForge%20%C2%B7%20Coaching` | non documenté par Microsoft (« Subscribe from web » prérempli) ; décrit par « One calendar URL, five subscribe links… » (dev.to) et repris par les widgets ; Outlook.com (comptes personnels) — un compte pro ou scolaire (`outlook.office.com`) passe par « Copier l’adresse » | celui de Microsoft : « This update can take more than 24 hours, although updates should happen approximately every 3 hours » (support Microsoft, Outlook.com ; « approximately every 6 hours » pour Outlook sur le web d’une organisation) |

  Sur le site, Google Agenda et Outlook s’ouvrent dans un nouvel onglet (`target` posé par `coaching-agenda.js`) ;
  dans l’app, un lien `https://` hors de paceforge.fr n’est jamais chargé dans la WebView : l’app le remet au
  navigateur du système (`Linking.openURL`, `onShouldStartLoadWithRequest`). Ces deux pages demandent d’être connecté
  au compte Google ou Microsoft dans ce navigateur. Rien de cela n’a été essayé avec un vrai compte.
- 404 quand la fonction est éteinte, quand le jeton est inconnu ou régénéré, ou quand une liste restreint la fonction
  et que son propriétaire n’y est pas.

**Le jeton dans l’adresse est l’exception documentée.** L’API (`/api/v1`) refuse toute clé dans une URL
(`token_in_url`) ; une application de calendrier, elle, ne peut pas envoyer d’en-tête. Ce jeton ne donne que ce
flux, en lecture : 32 octets aléatoires, stocké chiffré (`EncryptedString`, pour le réafficher à son propriétaire)
et par son empreinte SHA-256 (c’est par elle qu’une requête le retrouve, comme les clés d’API) ; il est masqué dans
les journaux d’accès (`log_redaction.FEED_TOKEN`) et limité à 120 requêtes par 10 minutes et par adresse.

**Dans l’app.** La WebView ne suit que `https://` : elle ignorait le lien `webcal://`. Depuis la version 1.1.0,
l’app le remet au système (`Linking.openURL`), et Calendrier sur iPhone propose l’abonnement. Une seule forme est
acceptée, vérifiée caractère par caractère (`calendarFeedUrl`, `mobile/src/navigation.ts`) :
`webcal://paceforge.fr/coaching/cal/<jeton>.ics` — cet hôte exact, sans port ni identifiants, ce chemin exact, sans
paramètre ni fragment. Tout autre lien `webcal://` et tout autre schéma restent ignorés. Si aucune application ne
prend le lien (Android sans application de calendrier qui s’y abonne), l’app le dit et « Copier l’adresse » reste.
Une app plus ancienne n’affiche pas « Calendrier Apple » : Google Agenda, Outlook et « Copier l’adresse » restent
(Réglages iOS › Calendrier › Comptes › Ajouter un calendrier avec abonnement).

**Les séances sur la montre COROS** (propriétaire, 22 et 25 déc. 2026 ; `services/coros_watch.py`). Réglages ›
Entraînement › « Envoyer mes séances sur ma montre », éteint par défaut, proposé avec un plan et un lien COROS. Toutes les dix
minutes (`paceforge.coros_workouts`), de 5 h à 22 h à l’heure de l’athlète, les séances prévues de cette semaine et des
trois suivantes sont tenues à jour dans son calendrier COROS, en un plan nommé « PaceForge » : leurs blocs en durée,
l’allure cible des efforts au seuil et « vite », sinon la fréquence cardiaque cible, les mêmes que « Prévu » (la
correspondance de Garmin, `garmin_training.steps`). Des semaines d’avance et non le matin même (25 déc., « Les séances
ne sont pas envoyé à la montre ») : la montre ne prend le calendrier COROS qu’en se synchronisant avec l’app COROS du
téléphone, une séance partie à 5 h pouvait donc ne pas y être à l’heure de la sortie. Un plan et non des séances posées
une à une : le serveur MCP de COROS ne supprime pas une séance seule, mais vide un jour d’un plan ; une séance déplacée
quitte donc son ancien jour. Le plan dure 4 à 16 semaines (règle de COROS), s’allonge chaque semaine, puis un autre le
suit ; sa dernière semaine doit garder une séance, sinon une ligne « Fin du plan PaceForge » y est écrite. La montre ne
prend qu’un plan à la fois : un autre plan en cours est dit sous l’interrupteur. Un plan quitté ou modifié dans l’app
COROS n’est plus modifiable : l’envoi s’éteint et le dit, rien n’est recréé tout seul. Jamais deux fois : un seul
ouvrier à la fois, et les plans de COROS sont relus avant toute création. Un jour passé ou fait n’est jamais touché. Une course n’est
pas envoyée. Une séance restée sur un jour « Indispo » part aussi (23 déc.). L’envoi
allumé, rien n’est dit sur les séances (propriétaire, 23 déc., de « Part sur ta COROS le matin même » : « pas utile ») ;
éteint, le détail de celle du jour propose « Envoyer mes séances sur ma montre », sans nom de marque.
L’envoi à Garmin est décrit dans docs/official-connectors.md.

## Les données

Migration `m4b5c6d7e8f9` (après `l3a4b5c6d7e8`) : `coaching_plans`, `coaching_sessions`, `coaching_links`,
`coaching_invites`. Migration `n5c6d7e8f9a0` : `coaching_plans.goal_state` (ce que le plan a lu de sa course).
Migration `o6d7e8f9a0b1` : `coaching_plans.form_on_at`, `form_state`, `coaching_sessions.form` (la forme) ; ces
champs sortent dans l’export de leur propriétaire et partent avec l’option, l’accord santé, le plan ou le compte.
Migration `p7e8f9a0b1c2` : `coaching_calendars` (les adresses, chiffrées), `coaching_busy` (les heures occupées),
`coaching_plans.moments`, `coaching_sessions.slot_min`, `slot_chosen`, `slot_flag`. L’export donne l’hôte de chaque
adresse (jamais l’adresse : c’est le secret d’un autre service) et les heures occupées ; « Arrêter le coaching » et
la suppression du compte retirent adresses et heures occupées. Migration `u6e7f8a9b0c1` : `coaching_calendars.provider`
et les jetons chiffrés des comptes connectés. Le calendrier de l’iPhone (24 novembre 2026) n’a demandé aucune
migration : une source `provider = "iphone"` (la colonne est un texte), ses intervalles dans `coaching_busy`, son
état « phone » quand le téléphone refuse l’accès ; rien d’autre n’est stocké (ni nom de calendrier, ni appareil).
Migration `q8f9a0b1c2d3` :
`coaching_plans.race_name`, `race_date`, `race_km`, `race_target_s` : vides depuis le 25 décembre 2026 (« Une course ajoutée depuis le plan »).
Migration `t5d6e7f8a9b0` : `coaching_plans.fixed` (les séances de chaque semaine, `weekly` : jour, durée, nom), dans l’export ; ses séances
sont des lignes ordinaires de `coaching_sessions`. La lecture d’une sortie qui n’est pas la séance prévue (25
novembre 2026) n’a demandé aucune migration : la lecture et l’état d’avant des séances qu’elle a changées dans
`coaching_sessions.structure` (`answer`, `why`, `not` ; pour une sortie restée hors plan, une ligne annulée qui ne
porte que sa lecture), les jours de la semaine où le plan ne pose plus de séance fixe tout seul dans
`coaching_plans.fixed` (`declined`) ; tout sort dans l’export
avec la séance ou le plan. Tout part avec le compte (`ON DELETE CASCADE`) et sort dans l’export de Réglages
(`coaching.json`, `coaching_seances.json` : jamais le jeton du flux ni un code).

Politique de confidentialité, ligne affichée tant que la fonction n’est pas éteinte : « Coaching (bêta) » —
le plan, les séances et leur statut, le ressenti (l’effort perçu, de 1 à 5), les notes, les commentaires du coach ;
base « Contrat » ; partagé avec le coach que l’athlète choisit (la page le nomme par son rôle : « la personne avec
qui tu partages ton plan ») ; gardé jusqu’à l’arrêt du coaching ou la suppression
du compte. Une seconde ligne, « Coaching (bêta) · ta forme » : seulement si l’option est activée — la date
d’activation, les matins où l’indice de récupération de Santé est bas (leur date, jamais l’indice ni une mesure),
les séances allégées ces matins-là ; base « Consentement explicite, donné à part dans Coaching » ; le coach voit
qu’une séance a été adaptée, et pourquoi seulement si l’athlète lui montre son cardio et sa récupération ; gardé jusqu’à la désactivation de l’option, le
retrait de l’accord sur les données de santé, l’arrêt du coaching ou la suppression du compte. Une troisième,
« Coaching (bêta) · ton agenda » : seulement si l’athlète connecte Google Agenda ou Outlook (nommés seulement quand
leur connecteur est configuré) ou le calendrier de son iPhone — l’accès au compte (chiffré, jamais le mot de passe),
les heures occupées des 21 prochains jours (un début et une fin, jamais un titre, une description, un lieu ni un
participant), les moments où courir, l’heure donnée à chaque séance ; le calendrier de l’iPhone lu sur le téléphone,
l’app n’envoyant que ces heures ; une adresse collée avant le 24 novembre 2026 conservée, chiffrée, jusqu’à son
retrait, et plus aucune à ajouter ; base « Contrat » ; jamais partagé (le coach voit l’heure des séances, jamais
l’agenda) ; gardé jusqu’au retrait de la source (« Retirer » efface aussitôt ses heures occupées), l’arrêt du
coaching ou la suppression du compte. La page « Confidentialité de l’app » (`/mobile/privacy`) a sa section
« Calendrier de l’iPhone » : ce qui est lu, ce qui est envoyé, la relecture à l’ouverture de Coaching (au plus toutes
les 3 heures), « Retirer », et Réglages › PaceForge › Calendriers.

## Mise en service

1. Rien à régler : sans `COACHING_BETA_USERS`, chaque compte a Coaching dès le déploiement (web et workers lisent la
   même variable).
2. L’athlète ouvre l’onglet Coaching : un plan est proposé, elle l’ajuste si elle veut et touche « Créer mon plan ».
3. Elle touche « Partager mon plan », donne le code ; le coach le saisit dans Coaching › Suivre le plan de
   quelqu’un.
4. L’onglet natif arrive avec la version 1.1.0 de l’app, publiée sur TestFlight par un commit sur `main` dont le
   message contient `[testflight]` (remplacé le 25 décembre 2026 : docs/mises-a-jour-app.md). En attendant, l’app installée
   garde la carte en haut d’Activités.
5. Pour restreindre : `COACHING_BETA_USERS=<e-mails>`. Pour tout éteindre : `COACHING_BETA_USERS=off`. Redéployer.
   Les données restent en base, invisibles ; elles partent avec « Arrêter le coaching » (une fois la fonction
   rallumée) ou avec le compte.
6. « Mon agenda » › « Calendrier de l’iPhone » demande une version native de l’app (le module `expo-calendar`, son
   texte d’autorisation, le drapeau `.pf-native-calendar`), publiée sur TestFlight comme l’onglet ; d’ici là, l’app
   installée montre la ligne « … depuis la dernière version de l’app iPhone. ». Les trois boutons de « Dans mon
   calendrier » marchent déjà dans l’app installée (le lien `webcal://` et les liens `https://` qu’elle remet au
   système). App Store : le texte d’autorisation des calendriers est dans `app.json` (plugin
   `expo-calendar`, `NSCalendarsUsageDescription` et `NSCalendarsFullAccessUsageDescription`, aucun texte pour les
   rappels) ; le manifeste de confidentialité déclare « Other Data Types » (lié au compte, fonctionnement de l’app,
   jamais de suivi) — aucune catégorie de la liste d’Apple ne nomme les calendriers — et les réponses « App Privacy »
   d’App Store Connect doivent ajouter la même ligne avant la soumission. Les athlètes qui avaient collé une adresse
   n’ont rien à faire : elle reste lue.

## Sources

Chaque référence a été ouverte le 22 novembre 2026 (sa fiche PubMed, ou le texte intégral quand c’est dit) et son
résumé lu : ce qui lui est attribué plus haut est ce qu’elle dit. La phrase qui suit chacune dit sur qui elle porte.

**La réponse à un bloc**

- Montero D., Lundby C. (2017). Refuting the myth of non-response to exercise training: « non-responders » do respond
  to higher dose of training. *The Journal of Physiology*, 595(11), 3377–3387.
  [10.1113/JP273480](https://doi.org/10.1113/JP273480). 78 jeunes hommes non entraînés, vélo, 6 semaines : 69 %, 40 %
  et 29 % sans réponse à 1, 2 et 3 séances d’une heure par semaine, aucun à 4 ou 5 ; tous répondent après 6 semaines de
  plus avec 2 séances ajoutées.
- Gaskill S. E., Serfass R. C., Bacharach D. W., Kelly J. M. (1999). Responses to training in cross-country skiers.
  *Medicine & Science in Sports & Exercise*, 31(8), 1211–1217.
  [10.1097/00005768-199908000-00020](https://doi.org/10.1097/00005768-199908000-00020). Skieurs de fond : ceux qui
  n’avaient pas répondu au volume progressent l’année suivante avec plus d’intensité, à volume proche.

**La progression et les blessures**

- Bourdon P. C., Cardinale M., Murray A. et al. (2017). Monitoring athlete training loads: consensus statement.
  *International Journal of Sports Physiology and Performance*, 12(Suppl 2), S2161–S2170.
  [10.1123/ijspp.2017-0208](https://doi.org/10.1123/ijspp.2017-0208). Déclaration de consensus ; le suivi de la
  charge réellement faite pour ajuster la suite du plan.
- Impellizzeri F. M., Marcora S. M., Coutts A. J. (2019). Internal and external training load: 15 years on.
  *International Journal of Sports Physiology and Performance*, 14(2), 270–273.
  [10.1123/ijspp.2018-0935](https://doi.org/10.1123/ijspp.2018-0935). Commentaire ; la charge prescrite n’est pas
  la charge faite, c’est celle-ci qu’on mesure.

- Frandsen J. S. B., Hulme A., Parner E. T. et al. (2025). How much running is too much? Identifying high-risk
  running sessions in a 5200-person cohort study. *British Journal of Sports Medicine*, 59(17), 1203–1210.
  [10.1136/bjsports-2024-109380](https://doi.org/10.1136/bjsports-2024-109380). Texte intégral lu. Cohorte de
  5 205 coureurs suivis 18 mois ; la règle « une séance » de PaceForge en vient.
- Buist I., Bredeweg S. W., van Mechelen W. et al. (2008). No effect of a graded training program on the number of
  running-related injuries in novice runners: a randomized controlled trial. *American Journal of Sports Medicine*,
  36(1), 33–39. [10.1177/0363546507307505](https://doi.org/10.1177/0363546507307505). Essai randomisé, 532
  débutants.
- Nielsen R. Ø., Parner E. T., Nohr E. A. et al. (2014). Excessive progression in weekly running distance and risk
  of running-related injuries: an association which varies according to type of injury. *Journal of Orthopaedic &
  Sports Physical Therapy*, 44(10), 739–747. [10.2519/jospt.2014.5164](https://doi.org/10.2519/jospt.2014.5164).
  Cohorte de 874 débutants, un an.
- Damsted C., Parner E. T., Sørensen H. et al. (2019). The association between changes in weekly running distance
  and running-related injury: preparing for a half marathon. *Journal of Orthopaedic & Sports Physical Therapy*,
  49(4), 230–238. [10.2519/jospt.2019.8541](https://doi.org/10.2519/jospt.2019.8541). Cohorte de 261 coureurs, 14
  semaines.
- Damsted C., Glad S., Nielsen R. O., Sørensen H., Malisoux L. (2018). Is there evidence for an association between
  changes in training load and running-related injuries? A systematic review. *International Journal of Sports
  Physical Therapy*, 13(6), 931–942. [PMID 30534459](https://pubmed.ncbi.nlm.nih.gov/30534459/) (pas de DOI). 4
  études retenues.
- Ristolainen L., Kettunen J. A., Waller B., Heinonen A., Kujala U. M. (2014). Training-related risk factors in the
  etiology of overuse injuries in endurance sports. *Journal of Sports Medicine and Physical Fitness*, 54(1),
  78–87. [PMID 24445548](https://pubmed.ncbi.nlm.nih.gov/24445548/) (pas de DOI). Questionnaire rétrospectif, 446
  athlètes de haut niveau (ski de fond, natation, course de fond).
- Fokkema T., van Damme A. A. D. N., Fornerod M. W. J. et al. (2020). Training for a (half-)marathon: training
  volume and longest endurance run related to performance and running injuries. *Scandinavian Journal of Medicine
  & Science in Sports*, 30(9), 1692–1704. [10.1111/sms.13725](https://doi.org/10.1111/sms.13725). 997 coureurs
  amateurs.
- Doherty C., Keogh A., Davenport J. et al. (2020). An evaluation of the training determinants of marathon
  performance: a meta-analysis with meta-regression. *Journal of Science and Medicine in Sport*, 23(2), 182–188.
  [10.1016/j.jsams.2019.09.013](https://doi.org/10.1016/j.jsams.2019.09.013). 85 études.

**Les profils : santé, maintien, niveaux** (ouvertes le 22 novembre 2026 sur PubMed, résumé lu sauf mention ;
DOI vérifiés sur Crossref)

- Bull F. C., Al-Ansari S. S., Biddle S. et al. (2020). World Health Organization 2020 guidelines on physical
  activity and sedentary behaviour. *British Journal of Sports Medicine*, 54(24), 1451–1462.
  [10.1136/bjsports-2020-102955](https://doi.org/10.1136/bjsports-2020-102955). Recommandation de l’OMS, tous les
  adultes. Texte intégral lu.
- Lee D. C., Pate R. R., Lavie C. J. et al. (2014). Leisure-time running reduces all-cause and cardiovascular
  mortality risk. *Journal of the American College of Cardiology*, 64(5), 472–481.
  [10.1016/j.jacc.2014.04.058](https://doi.org/10.1016/j.jacc.2014.04.058). Cohorte de 55 137 adultes, 15 ans.
- Pedisic Z., Shrestha N., Kovalchik S. et al. (2020). Is running associated with a lower risk of all-cause,
  cardiovascular and cancer mortality, and is the more the better? *British Journal of Sports Medicine*, 54(15),
  898–905. [10.1136/bjsports-2018-100493](https://doi.org/10.1136/bjsports-2018-100493). Méta-analyse, 232 149
  adultes.
- Schnohr P., O’Keefe J. H., Marott J. L. et al. (2015). Dose of jogging and long-term mortality. *Journal of the
  American College of Cardiology*, 65(5), 411–419.
  [10.1016/j.jacc.2014.11.023](https://doi.org/10.1016/j.jacc.2014.11.023). 1 098 joggeurs ; très peu de joggeurs
  « intenses », intervalles larges : cité pour dire ce qu’il ne montre pas.
- Arem H., Moore S. C., Patel A. et al. (2015). Leisure time physical activity and mortality: a detailed pooled
  analysis of the dose-response relationship. *JAMA Internal Medicine*, 175(6), 959.
  [10.1001/jamainternmed.2015.0533](https://doi.org/10.1001/jamainternmed.2015.0533). 661 137 adultes, toutes
  activités.
- Hickson R. C., Rosenkoetter M. A. (1981). Reduced training frequencies and maintenance of increased aerobic power.
  *Medicine & Science in Sports & Exercise*, 13(1), 13–16. [PMID 7219129](https://pubmed.ncbi.nlm.nih.gov/7219129/)
  (pas de DOI). 12 jeunes adultes, vélo et course.
- Hickson R. C., Kanakis C., Davis J. R. et al. (1982). Reduced training duration effects on aerobic power,
  endurance, and cardiac growth. *Journal of Applied Physiology*, 53(1), 225–229.
  [10.1152/jappl.1982.53.1.225](https://doi.org/10.1152/jappl.1982.53.1.225). 13 jeunes adultes.
- Hickson R. C., Foster C., Pollock M. L. et al. (1985). Reduced training intensities and loss of aerobic power,
  endurance, and cardiac growth. *Journal of Applied Physiology*, 58(2), 492–499.
  [10.1152/jappl.1985.58.2.492](https://doi.org/10.1152/jappl.1985.58.2.492). 12 jeunes adultes.
- Spiering B. A., Mujika I., Sharp M. A. et al. (2021). Maintaining physical performance: the minimal dose of
  exercise needed to preserve endurance and strength over time. *Journal of Strength & Conditioning Research*,
  35(5), 1449–1458. [10.1519/JSC.0000000000003964](https://doi.org/10.1519/JSC.0000000000003964). Revue narrative ;
  population générale (les auteurs disent les données insuffisantes chez les athlètes).
- Muniz-Pumares D., Hunter B., Meyler S. et al. (2025). The training intensity distribution of marathon runners
  across performance levels. *Sports Medicine*, 55(4), 1023–1035.
  [10.1007/s40279-024-02137-7](https://doi.org/10.1007/s40279-024-02137-7). 151 813 marathons de 119 452 coureurs,
  carnets d’entraînement ; observationnel.
- Tanda G., Knechtle B. (2015). Effects of training and anthropometric factors on marathon and 100 km ultramarathon
  race performance. *Open Access Journal of Sports Medicine*, 6, 129.
  [10.2147/OAJSM.S80637](https://doi.org/10.2147/OAJSM.S80637). Observationnel, marathon et 100 km sur route
  (Crossref donne Knechtle en premier auteur, PubMed Tanda).

- Videbæk S., Bueno A. M., Nielsen R. O. et al. (2015). Incidence of running-related injuries per 1000 h of running
  in different types of runners: a systematic review and meta-analysis. *Sports Medicine*, 45(7), 1017–1026.
  [10.1007/s40279-015-0333-8](https://doi.org/10.1007/s40279-015-0333-8). 13 études prospectives ; débutants,
  amateurs, ultra, piste.
- Kemler E., Blokland D., Backx F. et al. (2018). Differences in injury risk and characteristics of injuries between
  novice and experienced runners over a 4-year period. *The Physician and Sportsmedicine*, 46(4), 485–491.
  [10.1080/00913847.2018.1507410](https://doi.org/10.1080/00913847.2018.1507410). Enquête, 4 621 coureurs dont 1 405
  débutants ; blessures déclarées.
- van der Worp M. P., ten Haaf D. S. M., van Cingel R. et al. (2015). Injuries in runners; a systematic review on
  risk factors and sex differences. *PLOS ONE*, 10(2), e0114937.
  [10.1371/journal.pone.0114937](https://doi.org/10.1371/journal.pone.0114937). 15 études longitudinales.
- Wenger H. A., Bell G. J. (1986). The interactions of intensity, frequency and duration of exercise training in
  altering cardiorespiratory fitness. *Sports Medicine*, 3(5), 346–356.
  [10.2165/00007256-198603050-00004](https://doi.org/10.2165/00007256-198603050-00004). Revue ancienne, populations
  et protocoles mêlés.
- Milanović Z., Sporiš G., Weston M. (2015). Effectiveness of high-intensity interval training (HIT) and continuous
  endurance training for VO2max improvements: a systematic review and meta-analysis of controlled trials. *Sports
  Medicine*, 45(10), 1469–1481. [10.1007/s40279-015-0365-0](https://doi.org/10.1007/s40279-015-0365-0). 28 essais,
  723 adultes en bonne santé (25 ans en moyenne), peu de coureurs.
- Ramskov D., Rasmussen S., Sørensen H. et al. (2018). Run Clever – no difference in risk of injury when comparing
  progression in running volume and running intensity in recreational runners: a randomised trial. *BMJ Open Sport
  & Exercise Medicine*, 4(1), e000333. [10.1136/bmjsem-2017-000333](https://doi.org/10.1136/bmjsem-2017-000333).
  Essai randomisé, 447 coureurs amateurs après 8 semaines communes.
- McKay A. K. A., Stellingwerff T., Smith E. S. et al. (2022). Defining training and performance caliber: a
  participant classification framework. *International Journal of Sports Physiology and Performance*, 17(2),
  317–331. [10.1123/ijspp.2021-0451](https://doi.org/10.1123/ijspp.2021-0451). Résumé seul : les critères des six
  niveaux n’ont pas été lus et ne sont pas utilisés.

- Lenk M., Matzka M., Lauber L. et al. (2025). Impact of weekly frequency of high-intensity interval training on
  cardiorespiratory, metabolic, and performance measures in recreational runners – an exploratory study.
  *Physiological Reports*, 13(18), e70573. [10.14814/phy2.70573](https://doi.org/10.14814/phy2.70573). 26 adultes
  actifs, 6 semaines ; exploratoire.
- Gliemann L., Gunnarsson T. P., Hellsten Y. et al. (2015). 10-20-30 training increases performance and lowers
  blood pressure and VEGF in runners. *Scandinavian Journal of Medicine & Science in Sports*, 25(5).
  [10.1111/sms.12356](https://doi.org/10.1111/sms.12356). 160 coureurs de clubs (132 + 28 témoins), 8 semaines.
- Gunnarsson T. P., Bangsbo J. (2012). The 10-20-30 training concept improves performance and health profile in
  moderately trained runners. *Journal of Applied Physiology*, 113(1), 16–24.
  [10.1152/japplphysiol.00334.2012](https://doi.org/10.1152/japplphysiol.00334.2012). 18 coureurs modérément
  entraînés, 7 semaines.
- O’Donovan G., Lee I. M., Hamer M. et al. (2017). Association of “weekend warrior” and other leisure time physical
  activity patterns with risks for all-cause, cardiovascular disease, and cancer mortality. *JAMA Internal
  Medicine*, 177(3), 335. [10.1001/jamainternmed.2016.8014](https://doi.org/10.1001/jamainternmed.2016.8014).
  63 591 adultes de 40 ans et plus, toutes activités.
- Wang Z., Wang Y., Gao W. et al. (2023). Effects of tapering on performance in endurance athletes: a systematic
  review and meta-analysis. *PLOS ONE*, 18(5), e0282838.
  [10.1371/journal.pone.0282838](https://doi.org/10.1371/journal.pone.0282838). 14 études, athlètes d’endurance
  entraînés.

**La répartition, la récupération, la périodisation**

- Millet G. Y., Tomazin K., Verges S. et al. (2011). Neuromuscular consequences of an extreme mountain
  ultra-marathon. *PLoS ONE*, 6(2), e17059.
  [10.1371/journal.pone.0017059](https://doi.org/10.1371/journal.pone.0017059). 22 coureurs d’ultra expérimentés à
  l’UTMB 2009 (166 km), dont 11 suivis 16 jours ; la récupération après la course (texte intégral, ouvert le
  21 décembre 2026).
- Seiler S. (2010). What is best practice for training intensity and duration distribution in endurance athletes?
  *International Journal of Sports Physiology and Performance*, 5(3), 276–291.
  [10.1123/ijspp.5.3.276](https://doi.org/10.1123/ijspp.5.3.276). Revue ; athlètes de niveau national et
  international s’entraînant 10 à 13 fois par semaine.
- Seiler S., Tønnessen E. (2009). Intervals, thresholds, and long slow distance: the role of intensity and duration
  in endurance training. *Sportscience*, 13, 32–53. [sportsci.org/2009/ss.htm](https://www.sportsci.org/2009/ss.htm)
  (revue en ligne, relue par des pairs, sans DOI). Texte intégral lu.
- Muñoz I., Seiler S., Bautista J. et al. (2014). Does polarized training improve performance in recreational
  runners? *International Journal of Sports Physiology and Performance*, 9(2), 265–272.
  [10.1123/ijspp.2012-0350](https://doi.org/10.1123/ijspp.2012-0350). Essai randomisé, 30 coureurs amateurs.
- Rosenblat M. A., Perrotta A. S., Vicenzino B. (2019). Polarized vs. threshold training intensity distribution on
  endurance sport performance: a systematic review and meta-analysis of randomized controlled trials. *Journal of
  Strength and Conditioning Research*, 33(12), 3491–3500.
  [10.1519/JSC.0000000000002618](https://doi.org/10.1519/JSC.0000000000002618). 3 essais dans la méta-analyse, de
  qualité moyenne.
- Stanley J., Peake J. M., Buchheit M. (2013). Cardiac parasympathetic reactivation following exercise:
  implications for training prescription. *Sports Medicine*, 43(12), 1259–1277.
  [10.1007/s40279-013-0083-4](https://doi.org/10.1007/s40279-013-0083-4). Revue quantitative.
- Garber C. E., Blissmer B., Deschenes M. R. et al. (2011). Quantity and quality of exercise for developing and
  maintaining cardiorespiratory, musculoskeletal, and neuromotor fitness in apparently healthy adults: guidance
  for prescribing exercise (ACSM position stand). *Medicine & Science in Sports & Exercise*, 43(7), 1334–1359.
  [10.1249/MSS.0b013e318213fefb](https://doi.org/10.1249/MSS.0b013e318213fefb). Recommandation pour adultes en
  bonne santé.
- Foster C. (1998). Monitoring training in athletes with reference to overtraining syndrome. *Medicine & Science
  in Sports & Exercise*, 30(7), 1164–1168.
  [10.1097/00005768-199807000-00023](https://doi.org/10.1097/00005768-199807000-00023). 25 athlètes.
- Seiler K. S., Kjerland G. Ø. (2006). Quantifying training intensity distribution in elite endurance athletes: is
  there evidence for an “optimal” distribution? *Scandinavian Journal of Medicine & Science in Sports*, 16(1), 49-56.
  Seuils repris du tableau 1 de Stöggl & Sperlich (2015), doi:10.3389/fphys.2015.00295.
- Training-Intensity Distribution in Road Cyclists: Objective Versus Subjective Measures (2017). *International Journal
  of Sports Physiology and Performance*, 12(9), 1232-1237, doi:10.1123/ijspp.2016-0523.
- Inoue A., dos Santos Bunn P., do Carmo E. C. et al. (2022). Internal training load perceived by athletes and planned
  by coaches: a systematic review and meta-analysis. *Sports Medicine - Open*, 8, 35, doi:10.1186/s40798-022-00420-3.
- Meeusen R., Duclos M., Foster C. et al. (2013). Prevention, diagnosis and treatment of the overtraining syndrome:
  joint consensus statement of the European College of Sport Science and the American College of Sports Medicine.
  *European Journal of Sport Science*, 13(1), 1–24.
  [10.1080/17461391.2012.730061](https://doi.org/10.1080/17461391.2012.730061) (aussi *Medicine & Science in
  Sports & Exercise*, 45(1), 186–205). Texte lu dans sa version d’auteur (archive HAL hal-02651426).
- Kiely J. (2012). Periodization paradigms in the 21st century: evidence-led or tradition-driven? *International
  Journal of Sports Physiology and Performance*, 7(3), 242–250.
  [10.1123/ijspp.7.3.242](https://doi.org/10.1123/ijspp.7.3.242). Revue critique.
- Bosquet L., Montpetit J., Arvisais D., Mujika I. (2007). Effects of tapering on performance: a meta-analysis.
  *Medicine & Science in Sports & Exercise*, 39(8), 1358–1365.
  [10.1249/mss.0b013e31806010e0](https://doi.org/10.1249/mss.0b013e31806010e0). 27 études.
- Mujika I., Padilla S. (2003). Scientific bases for precompetition tapering strategies. *Medicine & Science in
  Sports & Exercise*, 35(7), 1182–1187.
  [10.1249/01.MSS.0000074448.73931.11](https://doi.org/10.1249/01.MSS.0000074448.73931.11). Revue.
- Mujika I., Padilla S. (2000). Detraining: loss of training-induced physiological and performance adaptations.
  Part I: short term insufficient training stimulus. *Sports Medicine*, 30(2), 79–87.
  [10.2165/00007256-200030020-00002](https://doi.org/10.2165/00007256-200030020-00002). Revue.
- Barbieri A., Fuk A., Gallo G. et al. (2024). Cardiorespiratory and metabolic consequences of detraining in endurance
  athletes. *Frontiers in Physiology*, 14, 1334766.
  [10.3389/fphys.2023.1334766](https://doi.org/10.3389/fphys.2023.1334766). Revue.

**Les séances de qualité**

- Seiler S., Jøranson K., Olesen B. V., Hetlelid K. J. (2013). Adaptations to aerobic interval training:
  interactive effects of exercise intensity and total work duration. *Scandinavian Journal of Medicine & Science
  in Sports*, 23(1), 74–83. [10.1111/j.1600-0838.2011.01351.x](https://doi.org/10.1111/j.1600-0838.2011.01351.x).
  Essai randomisé, 35 cyclistes amateurs entraînés.
- Baron B., Noakes T. D., Dekerle J., Moullan F., Robin S., Matran R., Pelayo P. (2008). Why does exercise terminate
  at the maximal lactate steady state intensity? *British Journal of Sports Medicine*, 42(10), 828–833.
  [PubMed 18070803](https://pubmed.ncbi.nlm.nih.gov/18070803/).
- Seiler S., Hetlelid K. J. (2005). The impact of rest duration on work intensity and RPE during interval training.
  *Medicine & Science in Sports & Exercise*, 37(9), 1601–1607.
  [10.1249/01.mss.0000177560.18014.d8](https://doi.org/10.1249/01.mss.0000177560.18014.d8). 9 coureurs très
  entraînés.
- Seiler S., Sjursen J. E. (2004). Effect of work duration on physiological and rating scale of perceived exertion
  responses during self-paced interval training. *Scandinavian Journal of Medicine & Science in Sports*, 14(5),
  318–325. [10.1046/j.1600-0838.2003.00353.x](https://doi.org/10.1046/j.1600-0838.2003.00353.x). 12 coureurs
  entraînés.
- Helgerud J., Høydal K., Wang E. et al. (2007). Aerobic high-intensity intervals improve VO2max more than moderate
  training. *Medicine & Science in Sports & Exercise*, 39(4), 665–671.
  [10.1249/mss.0b013e3180304570](https://doi.org/10.1249/mss.0b013e3180304570). Essai randomisé, 40 hommes
  modérément entraînés.
- Esfarjani F., Laursen P. B. (2007). Manipulating high-intensity interval training: effects on VO2max, the lactate
  threshold and 3000 m running performance in moderately trained males. *Journal of Science and Medicine in
  Sport*, 10(1), 27–35. [10.1016/j.jsams.2006.05.014](https://doi.org/10.1016/j.jsams.2006.05.014). 17 coureurs.
- Barnes K. R., Hopkins W. G., McGuigan M. R., Kilding A. E. (2013). Effects of different uphill interval-training
  programs on running economy and performance. *International Journal of Sports Physiology and Performance*, 8(6),
  639–647. [10.1123/ijspp.8.6.639](https://doi.org/10.1123/ijspp.8.6.639). 20 coureurs entraînés.
- Fradkin A. J., Zazryn T. R., Smoliga J. M. (2010). Effects of warming-up on physical performance: a systematic
  review with meta-analysis. *Journal of Strength and Conditioning Research*, 24(1), 140–148.
  [10.1519/JSC.0b013e3181c643a0](https://doi.org/10.1519/JSC.0b013e3181c643a0). 32 études, tous sports.
- Van Hooren B., Peake J. M. (2018). Do we need a cool-down after exercise? A narrative review of the
  psychophysiological effects and the effects on performance, injuries and the long-term adaptive response.
  *Sports Medicine*, 48(7), 1575–1595. [10.1007/s40279-018-0916-2](https://doi.org/10.1007/s40279-018-0916-2).
  Revue narrative.

**Le vélo** (ouvertes le 21 décembre 2026 sur PubMed, résumé lu)

- Stepto N. K., Hawley J. A., Dennis S. C., Hopkins W. G. (1999). Effects of different interval-training programs
  on cycling time-trial performance. *Medicine & Science in Sports & Exercise*, 31(5), 736–741.
  [10.1097/00005768-199905000-00018](https://doi.org/10.1097/00005768-199905000-00018). 20 cyclistes d’endurance ;
  8 × 4 min à 85 % de la puissance maximale : +2,8 % sur 40 km, le meilleur des cinq formats.
- Neal C. M., Hunter A. M., Brennan L. et al. (2013). Six weeks of a polarized training-intensity distribution leads
  to greater physiological and performance adaptations than a threshold model in trained cyclists. *Journal of
  Applied Physiology*, 114(4), 461–471. [10.1152/japplphysiol.00652.2012](https://doi.org/10.1152/japplphysiol.00652.2012).
  Essai croisé, 12 cyclistes entraînés.
- Borszcz F. K., Tramontin A. F., Costa V. P. (2019). Is the Functional Threshold Power Interchangeable With the
  Maximal Lactate Steady State in Trained Cyclists? *International Journal of Sports Physiology and Performance*,
  14(8), 1029–1035. [10.1123/ijspp.2018-0572](https://doi.org/10.1123/ijspp.2018-0572). 15 cyclistes entraînés.

**L’intensité et le ressenti**

- Persinger R., Foster C., Gibson M., Fater D. C. W., Porcari J. P. (2004). Consistency of the talk test for exercise
  prescription. *Medicine & Science in Sports & Exercise*, 36(9), 1632–1636.
  [PMID 15354048](https://pubmed.ncbi.nlm.nih.gov/15354048/). 16 volontaires en bonne santé.
- Foster C., Porcari J. P., Anderson J. et al. (2008). The talk test as a marker of exercise training intensity.
  *Journal of Cardiopulmonary Rehabilitation and Prevention*, 28(1), 24–30.
  [10.1097/01.HCR.0000311504.41775.78](https://doi.org/10.1097/01.HCR.0000311504.41775.78). Jeunes adultes en
  bonne santé.
- Saw A. E., Main L. C., Gastin P. B. (2016). Monitoring the athlete training response: subjective self-reported
  measures trump commonly used objective measures: a systematic review. *British Journal of Sports Medicine*,
  50(5), 281–291. [10.1136/bjsports-2015-094758](https://doi.org/10.1136/bjsports-2015-094758). 56 études.
- Foster C., Florhaug J. A., Franklin J. et al. (2001). A new approach to monitoring exercise training. *Journal of
  Strength and Conditioning Research*, 15(1), 109–115. [PMID 11708692](https://pubmed.ncbi.nlm.nih.gov/11708692/)
  (pas de DOI). Vélo et basket.

**La cible : vitesse critique, allures, FC** (ouvertes le 23 novembre 2026 : fiche PubMed et résumé lus pour
chacune ; texte intégral lu pour Smyth & Muniz-Pumares 2020, Jones & Vanhatalo 2017 et Muniz-Pumares 2025)

- Smyth B., Muniz-Pumares D. (2020). Calculation of critical speed from raw training data in recreational marathon
  runners. *Medicine & Science in Sports & Exercise*, 52(12), 2637–2645.
  [10.1249/MSS.0000000000002412](https://doi.org/10.1249/MSS.0000000000002412). Plus de 25 000 coureurs amateurs,
  carnets Strava des 16 semaines avant un marathon ; la méthode de `coaching_pace`.
- Jones A. M., Vanhatalo A. (2017). The ‘critical power’ concept: applications to sports performance with a focus
  on intermittent high-intensity exercise. *Sports Medicine*, 47(Suppl 1), 65–78.
  [10.1007/s40279-017-0688-0](https://doi.org/10.1007/s40279-017-0688-0). Revue : la puissance (vitesse) critique,
  frontière des domaines lourd et sévère.
- Hunter B., Meyler S., Maunder E., Cox T. H., Muniz-Pumares D. (2024). The relationship between the moderate–heavy
  boundary and critical speed in running. *International Journal of Sports Physiology and Performance*, 19(9),
  963–972. [10.1123/ijspp.2024-0101](https://doi.org/10.1123/ijspp.2024-0101). Méta-analyse, 26 études, 527
  participants ; le premier seuil à 82,3 % de la VC (80,6 % chez les plus lents, 84,2 % chez les plus rapides).
- Nixon R. J., Kranen S. H., Vanhatalo A., Jones A. M. (2021). Steady-state V̇O2 above MLSS: evidence that critical
  speed better represents maximal metabolic steady state in well-trained runners. *European Journal of Applied
  Physiology*, 121(11), 3133–3144. [10.1007/s00421-021-04780-8](https://doi.org/10.1007/s00421-021-04780-8). 10
  coureurs bien entraînés, sur tapis.
- Billat V., Renoux J. C., Pinoteau J., Petit B., Koralsztein J. P. (1994). Reproducibility of running time to
  exhaustion at VO2max in subelite runners. *Medicine & Science in Sports & Exercise*, 26(2), 254–257.
  [10.1249/00005768-199402000-00018](https://doi.org/10.1249/00005768-199402000-00018). 8 coureurs de bon niveau ;
  404 ± 101 s à la vitesse de V̇O2max, avec une grande variabilité individuelle (CV 25 %).
- Muniz-Pumares 2025 (déjà cité plus haut) découpe l’entraînement de 119 452 marathoniens avec ces mêmes repères :
  la VC entre ses zones 2 et 3, 82,3 % de la VC entre ses zones 1 et 2 (d’après Hunter 2024).
- Helgerud 2007 et Esfarjani 2007 (« Les séances de qualité ») : relus pour la cible — 4 min à 90–95 % de la FC max ;
  8 efforts à la vitesse de V̇O2max durant 60 % du temps qu’elle se tient.

**La forme**

- Gallo G., Mateo-March M., Gotti D. et al. (2022). How do world class top 5 Giro d’Italia finishers train? A
  qualitative multiple case study. *Scandinavian Journal of Medicine & Science in Sports*, 32(12), 1738–1746.
  [doi:10.1111/sms.14201](https://doi.org/10.1111/sms.14201). Trois coureurs, 22 semaines : 14,7 à 19,7 h par semaine
  en moyenne, 34,4 h au plus.
- Haugen T. et al. (2022). The training characteristics of world-class distance runners: an integration of scientific
  literature and results-proven practice. *Sports Medicine – Open*, 8.
  [doi:10.1186/s40798-022-00438-7](https://doi.org/10.1186/s40798-022-00438-7). Marathoniens : 500 à 700 h par an,
  11 à 14 séances par semaine, footings de 40 à 70 min,
  sorties longues de 75 à 165 min (45 à 120 min sur piste) ; sports portés : 800 à 1 200 h.
- Jaén-Carrillo D., Margarit-Boscà A. (2024). Reverse periodization in ultratrail: The road to the 2023 World Mountain
  and Trail Running Championships of an elite female ultrarunner. *Current Issues in Sport Science*, 9(4).
  [doi:10.36950/2024.4ciss039](https://doi.org/10.36950/2024.4ciss039). Résumé de congrès, une athlète, 29 semaines :
  8 h 53 par semaine en moyenne, 14 h 58 au plus, plus longue sortie 4 h 18.
- Tønnessen E., Sandbakk Ø., Sandbakk S. B., Seiler S., Haugen T. (2024). Training session models in endurance sports: a
  Norwegian perspective on best practice recommendations. *Sports Medicine*, 54(11), 2935–2953.
  [doi:10.1007/s40279-024-02067-4](https://doi.org/10.1007/s40279-024-02067-4). Pratiques d’entraîneurs de niveau
  mondial : en facile, 30 à 105 min à pied, 2 à 7 h à vélo.
- Knechtle B., Knechtle P., Rosemann T., Lepers R. (2011). Personal best marathon time and longest training run, not
  anthropometry, predict performance in recreational 24-hour ultrarunners. *Journal of Strength and Conditioning
  Research*, 25(8), 2212–2218. [doi:10.1519/JSC.0b013e3181f6b0c7](https://doi.org/10.1519/JSC.0b013e3181f6b0c7). 63 hommes : plus
  longue sortie 63,8 km, 9,2 h par semaine.
- Meyer T., Auracher M., Heeg K., Urhausen A., Kindermann W. (2006). Does cumulating endurance training at the weekends
  impair training effectiveness? [PubMed 16874148](https://pubmed.ncbi.nlm.nih.gov/16874148/). 38 adultes non
  entraînés, 12 semaines : 2 × 75 min le week-end ou 5 × 30 min, sans différence de VO2max.
- Knechtle B. et al. (2010). Predictor variables for a 100-km race time in male ultra-marathoners.
  [PubMed 21319608](https://pubmed.ncbi.nlm.nih.gov/21319608/). Observationnel, hommes, 100 km : la vitesse à
  l’entraînement, le kilométrage hebdomadaire et l’âge prédisaient le temps.
- Kiviniemi A. M., Hautala A. J., Kinnunen H., Tulppo M. P. (2007). Endurance training guided individually by daily
  heart rate variability measurements. *European Journal of Applied Physiology*, 101(6), 743–751.
  [10.1007/s00421-007-0552-2](https://doi.org/10.1007/s00421-007-0552-2). Essai randomisé, 26 hommes, course.
- Vesterinen V., Nummela A., Heikura I. et al. (2016). Individual endurance training prescription with heart rate
  variability. *Medicine & Science in Sports & Exercise*, 48(7), 1347–1354.
  [10.1249/MSS.0000000000000910](https://doi.org/10.1249/MSS.0000000000000910). 40 coureurs amateurs.
- Javaloyes A., Sarabia J. M., Lamberts R. P., Moya-Ramon M. (2019). Training prescription guided by heart-rate
  variability in cycling. *International Journal of Sports Physiology and Performance*, 14(1), 23–32.
  [10.1123/ijspp.2018-0122](https://doi.org/10.1123/ijspp.2018-0122). 17 cyclistes entraînés.
- Düking P., Zinner C., Trabelsi K. et al. (2021). Monitoring and adapting endurance training on the basis of heart
  rate variability monitored by wearable technologies: a systematic review with meta-analysis. *Journal of Science
  and Medicine in Sport*, 24(11), 1180–1192.
  [10.1016/j.jsams.2021.04.012](https://doi.org/10.1016/j.jsams.2021.04.012). 8 études, 198 participants.
- Manresa-Rocamora A., Sarabia J. M., Javaloyes A., Flatt A. A., Moya-Ramón M. (2021). Heart rate
  variability-guided training for enhancing cardiac-vagal modulation, aerobic fitness, and endurance performance:
  a methodological systematic review with meta-analysis. *International Journal of Environmental Research and
  Public Health*, 18(19), 10299. [10.3390/ijerph181910299](https://doi.org/10.3390/ijerph181910299).

Les trois essais guident l’entraînement par la VFC du matin : les séances intenses les jours où elle est dans ses
valeurs habituelles, du facile ou du repos sinon. PaceForge en reprend le principe sur l’indice de Santé (VFC, FC de
nuit, sommeil), qui n’est pas le critère de ces études : le seuil reste celui de Santé, et la durée du footing, le
déplacement de la séance et la règle des trois matins sont (H) chiffre. L’indice de Santé reste une lecture
descriptive, pas une autorisation de s’entraîner : la règle ne fait qu’enlever de l’intensité, jamais en ajouter.

**Le trail et l’heure de la séance**

- Balducci P., Clémençon M., Morel B. et al. (2016). Comparison of level and graded treadmill tests to evaluate
  endurance mountain runners. *Journal of Sports Science and Medicine*, 15(2), 239–246.
  [PMID 27274660](https://pubmed.ncbi.nlm.nih.gov/27274660/) (pas de DOI). 10 coureurs de montagne de haut niveau.
- Ehrström S., Tartaruga M. P., Easthope C. S. et al. (2018). Short trail running race: beyond the classic model for
  endurance running performance. *Medicine & Science in Sports & Exercise*, 50(3), 580–588.
  [10.1249/MSS.0000000000001467](https://doi.org/10.1249/MSS.0000000000001467). 9 traileurs très entraînés.
- Petersen K. et coll. (2007). Eur J Appl Physiol 101:385–396, 10.1007/s00421-007-0504-x (résumé lu le 24 décembre
  2026). 8 coureurs d’élite après un marathon : la puissance de saut est encore à −12 % au cinquième jour.
- Wang et coll. (2025). Sports Medicine - Open, 10.1186/s40798-025-00824-x (lu le 24 décembre 2026). 36 coureurs
  amateurs, un semi-marathon sur tapis : les effets mesurés ont disparu en deux jours.
- Bontemps B., Vercruyssen F., Gruet M., Louis J. (2020). Downhill running: what are the effects and how can we
  adapt? A narrative review. *Sports Medicine*, 50(12), 2083–2110.
  [10.1007/s40279-020-01355-z](https://doi.org/10.1007/s40279-020-01355-z). Revue narrative.
- Chtourou H., Souissi N. (2012). The effect of training at a specific time of day: a review. *Journal of Strength
  and Conditioning Research*, 26(7), 1984–2005.
  [10.1519/JSC.0b013e31825770a7](https://doi.org/10.1519/JSC.0b013e31825770a7). Revue.

- Blagrove R. C., Howatson G., Hayes P. R. (2018). Effects of strength training on the physiological determinants of
  middle- and long-distance running performance: a systematic review. Sports Med 48:1117–1149.
  doi:10.1007/s40279-017-0835-7
- Llanos-Lagos C., Ramirez-Campillo R., Moran J., Sáez de Villarreal E. (2024). Effect of strength training programs in
  middle- and long-distance runners’ economy at different running speeds: a systematic review with meta-analysis.
  Sports Med 54:895–932. doi:10.1007/s40279-023-01978-y
- Zanini M. et al. (2025). Strength training improves running economy durability and fatigued high-intensity performance
  in well-trained male runners: a randomized control trial. Med Sci Sports Exerc. doi:10.1249/MSS.0000000000003685
- Beattie K. et al. (2017). The effect of strength training on performance indicators in distance runners. J Strength
  Cond Res 31:9–23. doi:10.1519/JSC.0000000000001464
- Rønnestad B. R., Hansen E. A., Raastad T. (2010). In-season strength maintenance training increases well-trained
  cyclists’ performance. Eur J Appl Physiol 110:1269–1282. doi:10.1007/s00421-010-1622-4
- Doma K. et al. (2015). The repeated bout effect of typical lower body strength training sessions on sub-maximal
  running performance and hormonal response. Eur J Appl Physiol 115:1789–1799. doi:10.1007/s00421-015-3159-z

### Ce qui n’a pas d’étude

Dit sans détour, pour que cette page reste vraie :

- **Aucune étude ne fixe ces chiffres ; une étude appuie leur principe** — (H) chiffre : +10 % par semaine, la
  semaine légère sur quatre à 75 %, la durée des phases, la part et le plafond de la sortie longue, les seuils des
  séances de qualité (3 jours ; 5 jours et 4 h), le nombre de répétitions au départ, l’échauffement de 15 min, les
  bornes des zones de FC, les chiffres de l’adaptation au ressenti, la durée du footing et la règle des trois
  matins de la forme, le dénivelé à viser, le jour de repos obligatoire (l’étude citée en demanderait deux).
- **La pause** : la perte de forme est mesurée, le retour ne l’est pas. Les seuils (3, 7, 13 et 28 jours), les parts de
  volume (80, 70, 60 et 50 %) et les 14 jours faciles au plus sont (H) chiffre. Les 70 % de « Plus court » aussi.
- **Les profils** : aucune étude n’a comparé des profils ; les seuils des niveaux (`NOVICE`, `TRAINED`), le plancher
  et la tenue du volume de « Garder la forme », ses 1 h 30, les 8 semaines faciles et les 4 jours d’un débutant, la
  séance avec du rythme dès deux séances et 75 min sont (H) chiffre ; l’absence de semaine allégée de « Garder la
  forme » et la séance de qualité unique « pour finir » n’ont **aucune étude**. Toutes ces règles enlèvent ou
  retiennent de la charge par rapport aux règles d’avant, sauf la séance avec du rythme à deux jours, qui en
  ajoute une : c’est la seule, et elle est la mieux appuyée de la revue pour un coureur qui a une habitude.
- **Les séances de chaque semaine** : aucune étude n’a été trouvée sur un plan écrit autour d’une séance imposée. Le quart de sa
  durée compté en efforts durs (`FIXED_HARD_SHARE`), la moitié des répétitions des semaines légères et de
  l’affûtage (`FIXED_HALF`), l’ordre de la seconde séance (`BESIDE_FIXED`) et la semaine de la course sans elle
  sont (H) chiffre ; pour la semaine légère, **aucune étude**.
- **Une sortie qui n’est pas la séance prévue** : aucune étude n’a été trouvée sur la façon de réécrire une semaine
  après une séance intense imprévue, ni sur la façon de reconnaître une séance intense d’après une sortie enregistrée. La
  lecture reprend les définitions du plan (le niveau « soutenu » et sa zone cardiaque, l’allure seuil de Nixon
  2021) ; sur une moyenne de sortie entière, c’est un choix pratique : une séance de club avec un long échauffement
  peut rester sous la zone 4 en moyenne (ses tours la montrent alors), une longue sortie par forte chaleur peut y
  monter (la correction le reprend). L’indice des tours (20 % plus vite, trois blocs, six tours) et le plat à 10 m de
  montée par kilomètre (`FLAT_CLIMB`) sont des choix pratiques ; sans données, le côté prudent (une sortie
  tranquille). Une séance intense applique les règles de la séance fixe pour une
  semaine (Seiler & Tønnessen 2009 pour le nombre, Seiler 2010 et Muñoz 2014 pour le budget, Stanley 2013 pour le
  lendemain) ; le quart de sa durée compté en efforts durs (`FIXED_HARD_SHARE`), l’ordre de la séance gardée
  (`BESIDE_FIXED`) et un footing « de la même durée » sont (H) ; ne rien retrancher au reste de la semaine pour le
  temps couru en plus : **aucune étude** ; l’écart de 20 % (`FIT`) et les 7 jours de la carte sont des choix
  pratiques. L’habitude qui pose la séance fixe toute seule — une sortie ce jour-là dans 5 des 8 semaines d’avant,
  dont 3 lues comme une séance intense, la durée à la médiane des sorties dures — est un choix pratique, **aucune
  étude**. Le plan décide seul, à la demande du propriétaire ;
  depuis le 23 décembre 2026 seul le ressenti corrige la lecture.
- **Aucune étude du tout** : le plafond hebdomadaire, le rythme d’une répétition de plus toutes les 2 semaines, les
  deux séances manquées qui allègent la semaine suivante. Le retour au calme de 10 min n’a pas de bénéfice
  démontré. Ces règles ne font que limiter ou enlever de la charge ; elles restent marquées.
- **Des transpositions** : la règle « une séance » vient d’une étude en kilomètres et s’applique ici en minutes ;
  le seuil de 4 × 8 min vient de cyclistes ; la règle du matin lit l’indice de Santé, pas la VFC seule ; plusieurs
  études portent sur des athlètes très entraînés ou sur une dizaine de personnes.
- **La cible** : les bornes 93–97 % de la VC du seuil (arrondies de Nixon 2021), la moyenne ± 1 écart-type de
  Billat 1994 prise pour tous (la vitesse des intervalles), le seuil de 3 min sous lequel la FC n’est pas une cible
  (`LAG_MIN`), l’allure du niveau reprise pour les efforts de 2 min, la descente de 1 % qui écarte un effort, le repli sans les trois distances du meilleur modèle, les
  bornes de D′ (400 m) et de la VC (1,5–6,5 m/s), le trou de 10 s et le pas de 10,5 m/s d’un flux, la tolérance de
  10 % sur les distances de Strava sont (H) chiffre. L’absence de FC le jour de la course : **aucune étude** ne donne
  une plage commune à toutes les longueurs de course. Les intervalles en côte reprennent la FC d’efforts courus sur
  le plat (Helgerud 2007) : une transposition, comme les allures de Nixon 2021 (10 coureurs bien entraînés) et de
  Billat 1994 (8 coureurs de bon niveau) appliquées à des coureurs amateurs.
- **Des choix pratiques**, qui ne sont pas des décisions d’entraînement : la semaine du lundi au dimanche,
  l’arrondi à 5 min, une allure dite à 5 s près, les records du monde qui écartent un effort, le tapis laissé de
  côté, les 24 et 12 semaines écrites, les cinq volumes de départ, la lecture du temps de course au
  quart d’heure, le plancher d’une heure, et dans l’agenda les moments, la marge de 30 min, l’ordre du placement
  et l’absence à partir de 2 jours.

Une règle nouvelle ou changée arrive avec son étude, ou porte l’une de ces marques (docs/decisions.md, 22 novembre
2026 ; `tests/test_coaching_plan.py` vérifie que chaque étude nommée dans le code est dans cette liste).
