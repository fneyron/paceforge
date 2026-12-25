# La page de course : estimations et valeurs de l’athlète

La page d’une course à pied (`/simulator/routes/<id>` : `partials/gpx_result.html`, `static/js/gpx-result.js`,
`routers/simulator.py`) montre un plan calculé : « Estimation » (l’arrivée à son niveau, chaleur et arrêts prévus
compris, à la minute : `simulator._estimate`), l’heure de passage de chaque point, Optimiste et Sécurité. L’athlète
peut remplacer certaines de ces valeurs par les siennes. Cette page dit lesquelles, où elles sont rangées, et comment
le plan revient aux estimations.

## Ce que l’athlète peut poser à la place d’une estimation

| Valeur | Où elle est rangée | « Sienne » quand | L’estimation à la place |
|---|---|---|---|
| Temps visé (le chiffre du haut, « Temps visé ») | `Route.target_time_s`, marqué `params_json.target_v` | `_route_objective` le lit comme objectif (un temps marqué ; un temps non marqué loin de l’estimation d’une ancienne page) | l’arrivée estimée (`_estimate`) |
| Heures fixées (« Heure de passage visée », Fixer) | `RouteCheckpoint.target_s` | non nul | l’heure de passage estimée du point ; le haut redevient « Estimation » |
| Arrêt d’un point (« Temps d’arrêt ici ») | `RouteCheckpoint.stop_s` | non nul (même 0) | la durée par type de poste et durée de course (`race_simulator.default_stop_s`) |
| « Même durée partout » (Réglages du plan) | `Route.stop_minutes` | > 0 | idem, par point |
| Plans de rechange (Optimiste %, Sécurité %, « Choisir à ») | `params_json.scenario_fast_pct`, `scenario_safe_pct`, `switch_km`, `scenario_v` | `_scenario_settings` les lit comme siens | 20e / 80e centiles de son temps, bascule automatique |
| Plafond cardio en montée | `params_json.hr_cap_climb` (et les anciens `hr_cap_flat`, `hr_release_descent`, `walk_grade`) | renseigné | 75 % de sa FC maximale de référence |

La liste et ses mots sont `simulator.OWN_LABELS` ; `simulator.own_values` la lit comme la page, le script
(`ownValues`) la relit après chaque modification.

**Ne reviennent pas** : ce que seul l’athlète peut dire — le nom, la date et l’heure de départ, les points ajoutés,
leur type, assistance, drop bag et barrière horaire, la météo prise pour la date, le passage enregistré le jour J
(`live_json`), le résultat et le débrief, son profil.

## « Revenir aux estimations »

- **Où** : à côté du « Temps visé » ou du « Avec tes heures fixées » du haut, en lien discret ; et dans le menu
  « ••• », sous « Réglages du plan ». Visible seulement quand au moins une valeur du tableau est la sienne (le menu
  pour n’importe laquelle ; le haut pour un objectif ou des heures fixées).
- **Confirmation** : une feuille de la page (pas de boîte du navigateur) dit en une phrase ce qui revient, en ne
  nommant que ce qui est posé (`simulator.reset_sentence`, `resetSentence` dans le script) : « Temps visé, heures
  fixées et arrêts reviennent aux estimations. » Puis « Le nom, la date, le départ et tes points restent comme ils
  sont. » Boutons « Revenir aux estimations » et « Garder mon plan ». Pas d’annulation après coup : la page n’a pas
  de geste « annuler » ; la confirmation en tient lieu.
- **Effet** : `POST /api/simulator/routes/<id>/reset` (`reset_route_to_estimates`) remet tout le tableau en une
  requête (le propriétaire seul, depuis ce site : `middleware/security.py`), marque la ligne de la course (Coaching
  relit ses temps : `coaching.signature`), puis la page redessine le plan sur place. Le script enregistre d’abord ce
  qui était en attente, pour qu’un enregistrement plus tardif ne ramène rien. Sans script (ou depuis la WebView de
  l’app), les formulaires postent directement et la réponse renvoie à la page.
- **Après** : le haut lit « Estimation », aucun point n’est fixé, les arrêts sont ceux par défaut, les réglages
  sont automatiques. La bande imprimable, les exports (GPX horodaté, TCX, CSV), « Mes courses », la copie hors
  connexion et l’en-tête de Coaching lisent le même état enregistré : tous montrent l’estimation.

## Par point et pour l’objectif seul

- Dans « Modifier ce point », une heure fixée a son « Revenir à l’estimation » (à côté de « Fixer ») et un arrêt
  propre au point le sien (sous les durées) : pour ce point, cette valeur seulement.
- Dans l’éditeur de l’objectif, « Revenir à l’estimation » remet l’objectif seul.
- Le singulier dit une valeur, le pluriel « Revenir aux estimations » les remet toutes.

Le vélo (`partials/bike_plan.html`) a son objectif dans son formulaire (vide = estimation à la puissance cible), sans
heures fixées ni arrêts par point : ce n’est pas le même mécanisme, il n’a pas cette action.

Décision : docs/decisions.md, 4 décembre 2026. Tests : `tests/test_plan_reset.py`, `tests/browser/plan-script.cjs`.

## Une course sans GPX

Propriétaire, 24 décembre 2026 : « pour les courses ca peut être trail running route ou vélo ou triathlon », « or la on
doit mettre un gpx direct ». « Nouvelle course » ouvre un panneau sur « Mes courses » : le sport (quatre dessins), le nom,
la date, la distance, et le D+ s’il est connu. Un triathlon se choisit par son format, ou par ses trois distances. « Importer un GPX »
est à côté, et prend le sport, le nom et la date déjà remplis. Le panneau s’ouvre sur le sport de la dernière course de
l’athlète, sinon sur « Route ». « Nouvelle course », dans Coaching, crée la même course.

- **Un mot par chose** (25 décembre 2026, « nettoie un peu les courses et objectifs ») : l’**objectif** est la course que
  le plan prépare, marquée d’un drapeau « Objectif de mon plan » sur « Mes courses » ; le chrono est le **temps visé**. Le
  compte à rebours est « J‑121 » partout.
- Une telle course est une `Route` sans `course_json` (`services/plain_race.py`, `routers/simulator_plain.py`,
  `simulator_route_plain.html`). Aucune estimation n’est affichée sans parcours, sauf en triathlon.
- **Trail, Route** : « Ajouter le GPX » sur sa page en fait la page complète, avec estimation et temps de passage.
- **Vélo, Triathlon** : sports « velo » et « tri », distincts de « bike » et « triathlon » qui restent les plans cachés par
  `CYCLING_ENABLED`. Un GPX vélo donne la distance, le D+ et le profil dessiné ; la trace n’est pas gardée.
- **Coaching** la lit comme les autres : à pied ou à vélo, on peut faire un plan pour elle ; avant la course du plan, elle
  l’allège. Un triathlon allège le plan, mais aucun plan de triathlon (nager, rouler, courir) n’existe.
- Le jour passé, l’activité est retrouvée seule (à pied, à vélo) et son temps se compare à l’objectif.

Tests : `tests/test_plain_race.py`.

### Le temps d’un triathlon

Propriétaire, 24 décembre 2026 : « Pour les formats triathlon il y en a plein différents aspire les site de résultats
triathlon aussi pour récupérer des données d’estimations en fonction de la forme ».

- **Formats** : XS, S, M, L, XL, XXL de la fédération (Réglementation sportive 2026, annexe 2), Half (1,9 / 90 / 21,1),
  T100 (2 / 80 / 18), et « Autre » : trois distances tapées. Elles sont gardées dans `params_json["legs"]`. Les « L » et
  « XL » créés le premier jour (1,9 / 90 / 21,1 et 3,8 / 180 / 42,2) se lisent Half et XXL, leurs distances ne changent pas.
- **Aucun site de résultats n’est aspiré.** World Triathlon l’interdit sans accord écrit (*Terms*, § 5) ; ironman.com
  refuse les robots d’assistants dans son robots.txt et réserve ses droits. Un résultat est aussi une donnée personnelle.
  Les chiffres viennent d’études déjà publiées sur ces résultats, en moyennes. Aucun nom, aucun temps individuel.
- **Course à pied** : vitesse critique du jour (la même que Coaching), ralentie après le vélo : 6 % jusqu’à 10 km
  (PMC6572577), 33 % sur marathon (Rüst 2011 : 257 min contre un record de 193,9), entre les deux une droite sur le
  logarithme de la distance (choix maison).
- **Natation, vélo** : la meilleure sortie des 16 dernières semaines (vélo : 20 km au moins, 10 m de D+ par km au plus),
  ramenée à la distance par la loi de Riegel 1981 (1,02977 et 1,04834). Sans sortie : les temps moyens de 687 696
  finishers (PMC11458036), déplacés selon le niveau à pied. Ces épreuves sont hachurées et marquées « ≈ ».
- **Fourchette** : erreurs des trois épreuves combinées (à pied 7,7 % ; sortie d’entraînement 10 %, choix maison ;
  finishers : l’écart-type publié). Parcours plat, sans météo. Rien ne s’affiche sans 24 courses à pied en 16 semaines.
- Pas encore comparé à de vrais triathlons d’utilisateurs.

Code : `services/tri_estimate.py`. Tests : `tests/test_tri_estimate.py`.
