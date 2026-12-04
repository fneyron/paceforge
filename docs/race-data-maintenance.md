# Actualisation des résultats publics

Le workflow [race-data.yml](../.github/workflows/race-data.yml) s’exécute chaque
lundi à **03:23 UTC** (le lot hebdomadaire), et le **mercredi et le vendredi** à
la même heure pour un **rattrapage** (ci-dessous). Il est indépendant du serveur
web et des synchronisations personnelles Garmin, COROS et Strava. Un lancement
manuel est également possible depuis GitHub Actions.

## Collecte et conservation

- Le catalogue part des événements connus dans `livetrail_events.json`,
  `utmb_tenants.json` et `sportips_events.json`. Les éditions de l’année courante et précédente sont
  redécouvertes auprès de l’API publique : une nouvelle année ne nécessite pas
  de modifier le code. L’ajout d’une nouvelle famille d’événements au catalogue
  reste une opération distincte ; ce n’est pas un moteur couvrant tous les sites
  de résultats.
- L’API UTMB Live sert aussi les courses LiveTrail modernes. Elles utilisent le
  format de données `utmb`. Les anciennes archives XML gardent le format
  `livetrail`. Seules les courses individuelles de course à pied de 40 à 180 km
  sont retenues, avec au moins dix arrivants et des passages cohérents.
- Les courses des **90 derniers jours** sont revérifiées chaque semaine, dans
  les limites du lot ; celles de plus de 90 jours tous les 90 jours, celles de
  plus d’un an **une fois par an** (des résultats définitifs : tous les 90 jours,
  les 1 064 archives à revérifier en décembre 2026 auraient demandé environ 83
  téléchargements par semaine, indéfiniment). Les archives XML LiveTrail, sans
  date, sont datées du 31 décembre de l’année de leur édition (une borne : jamais
  plus vieilles que la course). Deux places par lot sont réservées aux anciennes
  archives pour éviter de les oublier ; les courses jamais lues passent ensuite,
  les plus récentes d’abord.
- Une édition trouvée par la découverte hebdomadaire garde ses courses dans la
  file après le changement d’année, jusqu’à ce qu’elles soient lues : sans cela,
  le 1er janvier 2027, les 843 courses jamais lues des éditions 2025 en sortaient.
- **Éditions passées** (décision du 4 décembre 2026) : les éditions 2019 à 2024
  du catalogue connu (`utmb_tenants.json` ; `FIRST_PAST_YEAR`, rien de plus
  ancien n’y figure) entrent dans la file, datées du 31 décembre de leur année
  (une borne, comme les archives XML). **Ordre** : les courses jamais lues de
  l’année courante et précédente, puis les éditions passées jamais lues, la plus
  récente année d’abord, puis les revérifications et les reprises (les deux places
  réservées aux anciennes archives restent en tête du lot). Sur les 2 671 courses
  terminées de 2019-2024 jamais tentées, deux groupes restent **hors de la file**,
  comptés dans le rapport (`backlog.past_editions_held`) :
  - `xml_archive` (1 036 courses, 254 éditions) : l’édition est déjà dans le
    corpus en archive XML LiveTrail (mêmes identifiants de course) ; la relire au
    format `utmb` dupliquerait la course, et la copie irait dans la réserve
    (règle par source) alors que l’archive XML sert à la validation LiveTrail ;
  - `livetrail_event` (339 courses, 95 éditions) : un événement que `lockbox_baseline.json`
    ne connaît que par ses archives LiveTrail (validation LiveTrail). Au format
    `utmb`, la règle de la réserve (par source) mettrait ces éditions dans la
    réserve : un même événement de deux côtés. Elles attendent une décision au
    lieu de changer une règle (la même situation existe déjà pour les éditions
    2025-2026 de ces événements : 24 archives, 719 courses en file, inchangé).
  Restent **1 296 courses** passées en file (état du 30 novembre) : 215
  d’événements d’ajustement ou de validation (152 d’ajustement, 63 des six
  événements de validation), qui suivent le côté de leur événement
  (`fit_model.split`, inchangé), et 1 081 d’événements absents de
  `lockbox_baseline.json`, qui vont dans la réserve.
- **Rattrapage** (mercredi et vendredi, `--catch-up`) : même lot (48 courses
  téléchargées, 12 000 requêtes, 150 minutes, 0,5 s), mais seulement les courses
  jamais lues, sans découverte ni revérification ni reprise. Une nuit sans course
  jamais lue ne fait **aucune requête** à la source : le rythme revient de
  lui-même au seul lundi. La réévaluation mensuelle reste liée au premier
  **lundi** du mois (le cron hebdomadaire), jamais à une nuit de rattrapage.
  Justification : ~203 requêtes par course téléchargée, 1 par course écartée ;
  un lot lit ~95 courses (≈ 46 téléchargées) pour ~9 500 à 10 400 requêtes,
  soit **~29 500 requêtes par semaine** sur la source pendant le rattrapage
  (trois nuits espacées d’au moins un jour, jamais deux nuits de suite), puis
  ~3 700 à 10 800 par semaine (le lundi seul : revérifications et reprises). Rejoué hors ligne sur l’état
  stocké du 30 novembre (`simulate.py`, taux observés : 47 % hors périmètre,
  5 % indisponibles, 2 % en échec) : les **2 940 courses** jamais lues (1 644 de
  2025-2026 et 1 296 passées) sont lues en **31 lots, le 15 février 2027**
  (~10 semaines) ; au lundi seul, il en faudrait 32, jusqu’au 12 juillet 2027.
  Avant ce changement : 1 644 courses en 18 lundis (5 avril 2027), les éditions
  passées jamais.
- **Ce qui revient, et quand** (`maintenance.json`, champ `status`) :
  - `ok` : selon l’âge de la course, ci-dessus ;
  - `excluded` (hors périmètre : moins de 40 km, plus de 180 km, pas une course
    individuelle de course à pied) : verdict lu dans les métadonnées de la course
    terminée, gardé **un an** ;
  - `unavailable` (la source répond 404 : édition absente du catalogue, course
    sans métadonnées ni classement) et `failed` (téléchargement incomplet ou
    refusé par la validation) : reprises après 6, 13, 27, 55 jours puis tous les
    90 jours (`misses` compte les échecs consécutifs ; un succès le remet à zéro).
- Un lot découvre au maximum **120 éditions** et télécharge **48 courses**, avec
  **200 arrivants** échantillonnés par rang. Seules les courses téléchargées
  comptent : une course hors périmètre coûte une requête et pas de place (le
  30 novembre 2026, 12 des 24 places allaient à des courses écartées), dans la
  limite de cinq courses lues par place. Les échantillons existants plus grands
  sont conservés. Les requêtes sont espacées de 0,5 seconde, limitées à 12 000
  par lot, avec tentatives bornées et respect de `Retry-After`. Mesuré sur les
  rapports d’octobre-novembre 2026 : environ 200 requêtes par course téléchargée,
  0,6 s par requête, soit environ 100 minutes pour 48 courses. Le lot s’arrête
  proprement avant une course qui dépasserait les 12 000 requêtes et après
  150 minutes (l’étape en a 180) : le reste attend la semaine suivante, sans
  rendre l’exécution partielle.
- **Sportips** (décision du 4 décembre 2026, voir
  [race-data-sources.md](race-data-sources.md)) : troisième source, au format
  `utmb`, sous `data/races/sportips/`. Catalogue de départ
  `sportips_events.json`, redécouvert le lundi (2 requêtes par événement) et
  conservé sur la branche `race-data` ; 5 requêtes par course téléchargée ;
  mêmes limites, verdicts et délais. Toutes ses courses sont dans la réserve
  (événements absents de `lockbox_baseline.json`) et ne sont lues par aucune
  étape d’ajustement ni de validation.
- Une revérification relit le classement, les points, le parcours et les temps
  des arrivants ; elle ne se contente pas de constater qu’un fichier existe.
  Aucun nom de participant ni coordonnée de contact n’est conservé.
- L’archive n’est remplacée qu’après téléchargement complet et validation avec
  le lecteur utilisé pour la calibration. Un arrivant échantillonné dont la
  fiche est cassée (sans passages ni temps final, ou un pointage antérieur au
  précédent) est laissé hors de l’archive au lieu de perdre toute la course,
  jusqu’à **5 % de l’échantillon** (10 sur 200, aucun sous 20 arrivants) ; le
  nombre est noté (`runners_dropped`) et l’archive est relue par le lecteur avant
  d’être gardée. Au-delà, la course échoue. Aucune donnée d’un arrivant retenu
  n’est modifiée.
- Une course en échec garde son ancienne archive (ou reste hors du corpus),
  apparaît dans le rapport et dans le résumé (un avertissement par course), et
  revient avec le délai ci-dessus ; l’exécution reste complète. Elle est
  partielle (et rouge) sur une erreur de collecte, quand la plupart des courses
  échouent (au moins 4 et plus de la moitié des courses lues, sans compter
  celles qui échouaient déjà) ou quand une course demandée dans `only` échoue.

Les archives, le catalogue actualisé, l’état des vérifications et les rapports
sont versionnés sur la branche **`race-data`**, sans réécriture de son historique.
Ils survivent aux redéploiements et ne dépendent pas d’un cache de CI. Le
workflow ne pousse jamais de code applicatif sur `main`. Les rapports sont
également joints à chaque exécution pendant 90 jours.

## Réévaluation mensuelle

Le premier lundi du mois, après une collecte complète (des courses en échec,
restées hors du corpus, ne l’empêchent plus : le corpus lu ne contient que des
archives validées), les entrées du modèle
sont reconstruites avec le code applicatif courant. Le modèle de fatigue en
fonction des heures est réajusté, avec la famille et la régularisation déjà
retenues (`hours`, `lam_c=0`, `lam_t=3`). La recherche d’autres familles reste
dans `fit_model.py` ; elle n’est pas sélectionnée sur les résultats de validation.

Les événements de validation restent séparés de ceux de l’ajustement, toutes
éditions et distances d’un même événement du même côté. Les événements apparus
après le 5 octobre 2026 (absents de `lockbox_baseline.json`) ne servent ni à
l’ajustement, ni à la validation, ni au contrôle du temps final : ils forment
une réserve (**lockbox**), notée une seule fois par version du modèle avec
`lockbox.py`, sur la répartition des temps (mesure principale) et sur le temps
final (erreur moyenne, part entre Optimiste et Sécurité), résultat consigné
dans `lockbox_ledger.json`, jamais par la tâche mensuelle. Les six événements de
validation fixes ont en effet servi à choisir certaines constantes (la valeur à
−20 %, l’ancrage de la fatigue, le coefficient des sentiers, le contrôle
Transjeju, la règle de nuit, le seuil des heures fixées, la bascule à 5 % et le
choix de l’arrêt médian) : ils ne sont plus « jamais vus ».

La mesure principale est l’erreur **relative** aux points de passage, la
moyenne de |ln(prévu / réel)|, chaque arrivant planifié sur son propre temps
final, par bande de distance : en minutes, l’écart grandit avec la course
(8,4 min sur 40-60 km, 28,8 min sur 140-180 km) alors qu’il vaut 1,4 à 1,7 %
du temps final partout. Les contrôles exigent :

- au moins 8 événements d’ajustement, 4 de validation, 20 courses de validation
  et 1 000 arrivants, chaque course de validation comparée, les quatre bandes
  de distance présentes ;
- une amélioration de la mesure principale dont l’intervalle de confiance à
  95 % (4 000 rééchantillonnages des **événements** de validation) reste
  entièrement sous zéro ;
- aucune bande de distance dégradée de plus de 2 % (relatif).

Les résultats par course, les contrôles Transjeju 2025/2026, l’écart en
minutes, la part des courses améliorées et les courses LiveTrail sont publiés
comme **indicateurs**, sans veto : une course ou un coureur ne valident rien.
Le rapport donne aussi le temps final (`level_benchmark.py`) : chaque arrivant
UTMB Live prédit d’après son indice UTMB et le km-effort du parcours, un
événement laissé de côté à la fois — erreur moyenne en %, part des arrivants
entre Optimiste et Sécurité (cible 60 %) et score d’intervalle, par bande de
distance et par niveau (bande d’indice), avec l’exposant ajusté par niveau et
son intervalle de confiance : la loi ne doit pas desservir les coureurs forts.

La métrique compare les passages **à durée finale connue**, avec les arrêts
retirés lorsqu’ils sont mesurés. Elle évalue la répartition des temps sur le
parcours, pas à elle seule l’estimation du temps final d’un athlète.

Un candidat est `rejected` ou `eligible_for_review`. **Aucun paramètre de
production n’est remplacé automatiquement** : une étape du workflow échoue si
le code de l’application a changé pendant l’exécution, et un candidat
admissible doit encore passer `validate_app.py` avec son implémentation dans
le simulateur, puis la réserve (`lockbox.py`), avant d’être validé et déployé.

## Vérification et exploitation

Dans GitHub Actions, ouvrir **Refresh race results and evaluate model** : le
résumé donne le résultat de collecte et, lorsqu’elle a eu lieu, de calibration.
La branche `race-data` contient :

- `data/races/maintenance.json` : dates et états des vérifications ;
- `reports/race-data/collection.json` : `new` (nouvelles courses enregistrées),
  `reverified` (archives revérifiées ; `updated`/`unchanged` selon qu’elles ont
  changé), `excluded`, `unavailable`, `failed`, `errors` (collecte), `requests`,
  `stopped_by` (limite de courses, de requêtes, de temps, ou file vide),
  `by_source` (les mêmes comptes par source : `utmb`, `livetrail`, `sportips`),
  `backlog` (courses jamais lues par année et par source, archives à
  revérifier par source, verdicts et échecs à reprendre, éditions passées
  tenues hors de la file par motif) et empreinte du corpus ; `scope` vaut
  `catch-up` pour une nuit de rattrapage ;
- `reports/race-data/model/{candidate.json,validation.json,summary.md}` : candidat,
  comparaison au modèle courant et critères de décision. L’historique Git garde
  les rapports précédents.

Pour relancer un lot ciblé, saisir des identifiants séparés par des espaces
dans `only`, par exemple `utmb/transjeju_2026/100m`. Les limites s’appliquent
aussi aux lancements manuels. Cocher `reevaluate` pour demander l’analyse du
modèle après une collecte réussie ; un modèle rejeté constitue un résultat
normal, tandis qu’un calcul ou téléchargement défaillant rend le job rouge.

Les dépendances scientifiques sont isolées dans l’extra Python `research` et
ne sont pas installées dans les conteneurs de production. Le workflow installe
les versions verrouillées (`requirements.lock`, puis `requirements-research.lock`
pour la réévaluation) ; après une modification de `pyproject.toml`, `make lock`.

## Jeton de publication

Le workflow pousse la branche `race-data` avec le secret `RACE_DATA_TOKEN` du
dépôt s’il existe, sinon avec le jeton du workflow (`GITHUB_TOKEN`, droit
`contents: write`), comme avant. Dans les deux cas, le jeton n’entre dans la
configuration Git qu’après la collecte, jamais pendant que les collecteurs lisent
des données distantes (`persist-credentials: false`), et en est retiré à la fin.

Pour mettre le jeton dédié en place, une fois :

1. GitHub → *Settings → Developer settings → Personal access tokens → Fine-grained
   tokens* : un jeton limité à ce seul dépôt, permissions *Contents : Read and
   write* (et *Metadata : Read*), avec une expiration (un an au plus, à renouveler).
2. Dans le dépôt, *Settings → Secrets and variables → Actions* : le secret
   `RACE_DATA_TOKEN`.
3. Dans `.github/workflows/race-data.yml`, passer `permissions: contents: write`
   à `read` : le jeton du workflow ne peut alors plus rien pousser, seul
   `RACE_DATA_TOKEN` le peut.

Un jeton à granularité fine n’est pas limité à une branche par lui-même : pour
que `main` reste hors de sa portée, un *ruleset* sur `main` (pas de push direct
hors de la liste de contournement) et, idéalement, un jeton créé par un compte
machine collaborateur absent de cette liste.

## Chiffres publics

Les chiffres de l’accueil et de /methode (propriétaire, 4 décembre 2026 : « met à jour les pages marketing en
mettant en avant les données utilisés ») viennent d’**une seule source** : `app/data/model_stats.json`, lu par
`app/services/model_stats.py`, et, pour les mesures de l’athlète, les constantes du code (`nights.BAND_DAYS`,
`coaching_pace.WINDOW_DAYS`…). Aucun gabarit n’écrit un nombre ; chaque famille porte sa date, affichée sur la
page. `tests/test_public_figures.py` échoue si une page montre un autre nombre que la source, si un gabarit en
écrit un, ou si le nombre d’études ne correspond plus aux documents et au code. L’application ne lit jamais la
branche `race-data` : on recopie les chiffres à la main, après revue.

Après la collecte du premier lundi du mois (et sa réévaluation) :

1. **Corpus** (`dataset`) : extraire la branche dans un dossier de travail
   (`git archive origin/race-data data/races | tar -x -C <dossier>`, avec une copie de `scripts/race_data` à côté),
   y lancer `python scripts/race_data/dataset_stats.py`, puis recopier sa sortie dans le bloc `dataset` (sans
   `left_out`, résumé dans `note`), avec `measured` = date de la collecte lue (`reports/race-data/collection.json`,
   `finished_at`) et le commit de la branche dans `note`.
2. **Écart aux points de passage** (`validation`) : seulement quand une nouvelle version du modèle est livrée,
   `validate_app.py --publish app/data/model_stats.json` (il écrit aussi `validation.measured`). Le résumé
   mensuel (`reports/race-data/model/summary.md`) évalue un candidat ; il ne remplace pas ce chiffre.
3. **Études** (`studies`) : `python scripts/count_cited_studies.py`, recopier le nombre dans `cited_in_rules` et
   la date dans `measured`. Une étude compte quand elle est à la fois dans les « Sources » de docs/coaching.md ou de
   docs/sante-estimates.md et nommée (auteur, année) dans le code de l’app.
4. `pytest tests/test_public_figures.py tests/test_public_pages.py`, puis regarder l’accueil et /methode.

Ce que les pages ne disent pas : la précision du temps final (la réserve mesure une loi de population à partir de
l’indice UTMB, pas ce que l’app fait des courses de l’athlète) ; un nom de chronométreur ou de course sur l’accueil ;
« partenaire », « certifié » ou un logo pour une marque de montre.
