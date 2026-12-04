# Sources de résultats publics : autres chronométreurs

Décision du propriétaire (4 décembre 2026) : « Prends d’autres chronométreurs et
les éditions précédente ». Les éditions précédentes sont traitées dans
[race-data-maintenance.md](race-data-maintenance.md). Cette page recense les
chronométreurs étudiés pour le corpus de calibration.

**Besoin, pour une course** : le parcours (points de passage avec distance
cumulée et dénivelé positif/négatif, idéalement une trace GPS) ; pour un
échantillon d’arrivants (200 par rang) l’heure de passage à chaque point ; le
classement final. Aucun nom ni coordonnée n’est conservé. Périmètre : course à
pied individuelle de 40 à 180 km, au moins dix arrivants, passages cohérents.

**Règle appliquée** : un chronométreur n’est retenu que si ses conditions
d’utilisation et son `robots.txt` permettent la lecture automatisée des
résultats publics. CGU qui interdisent la reproduction, l’extraction, la
collecte automatisée ou la réutilisation : **non retenu**. CGU muettes et
`robots.txt` qui interdit les chemins des résultats : **non retenu**. Jamais
derrière un identifiant, un captcha, un paywall ou une clé d’API.

Recherche faite le **4 décembre 2026** (CGU et `robots.txt` lus ce jour-là, avec
un User-Agent générique et honnête, 0,5 s au moins entre deux requêtes, moins
d’une trentaine de requêtes par chronométreur).

## Tableau

| Chronométreur | Passages publics ? | Format | Parcours (distances, D+) | CGU / robots.txt (phrase retenue, URL) | Verdict |
|---|---|---|---|---|---|
| **LiveTrail / UTMB Live** | oui | JSON / XML | oui (+ trace) | déjà utilisé (sources existantes) | déjà en place |
| **Sportips** (sportips.fr, Var) | oui, tous les pointages d’une course en **une requête** | JSON public (`inscription.sportips.fr/api/chronometrie/endpoints/public`) | distance et km-effort à chaque point, trace **GPX** publique de la course (sur inscription.sportips.fr ou admin.sportips.fr) : altitude et D+ cumulé de chaque point lus sur la trace | CGU/CGV (https://sportips.fr/cgv.php) et mentions légales (https://sportips.fr/mentions.php) **muettes** sur la réutilisation et la collecte automatisée ; elles décrivent « les classements en ligne sur internet » et « Il est possible de consulter publiquement l'aperçu des résultats sur Internet ». `robots.txt` de sportips.fr et de inscription.sportips.fr : `User-agent: *` sans aucun `Disallow` | **retenu** (voir réserve plus bas) |
| RaceResult (my.raceresult.com) | oui | JSON (`/{id}/RRPublish/data/list`) | partiel (distances, pas de D+) | CGU (https://my.raceresult.com/imprint/termsofuse, en allemand) muettes ; `robots.txt` : `Disallow: /*/*/list`, `/*/*/details`, `/*/*/view` : les chemins des résultats | non retenu (robots.txt) |
| Sporthive / MYLAPS | oui | JSON | non | « The User furthermore may not download, copy, alter or publish any data, information, files or other materials that the User has not placed in MYLAPS’s digital environment » (MYLAPS, *Conditions of use of mobile and other applications*, art. 5.3, https://static.mylaps.com/media/MYLAPS%20conditions%20of%20use.pdf) | non retenu (interdit) |
| Athlinks / ChronoTrack | oui (temps intermédiaires selon courses) | application JS | non | CGU servies par une application JavaScript, non lisibles sans navigateur (https://www.athlinks.com/terms, https://results.chronotrack.com/legal/terms) ; couverture essentiellement nord-américaine (route) | non retenu (CGU non lues, hors cible) |
| Wiclax (logiciel) | selon chronométreur | fichiers `.clax` / module G-Live hébergé par chaque chronométreur | selon course | Wiclax est un logiciel : chaque chronométreur publie sur son propre site (« Keep and release your race rankings on your own website », https://www.wiclax.com/) ; ce sont leurs CGU qui comptent (lignes ci-dessous) | pas de source centrale |
| Génialp (utilisateur de Wiclax, Alpes du Sud) | oui (G-Live) | application JS | selon course | mentions légales muettes (https://www.genialp.com/mentions-legales), `robots.txt` permissif, mais les pages d’événement répondent **403** à notre User-Agent | non retenu (accès refusé) |
| Chronosports (Var, Wiclax) | oui | pages et fichiers | selon course | mentions et conditions muettes (https://chronosports.fr/mentions-legales/) ; non étudié plus avant faute d’ultra confirmé | non étudié |
| Yaka Events | oui | site | — | « Toute reproduction, distribution, modification, adaptation, retransmission ou publication, même partielle, de ces différents éléments est strictement interdite. » (https://yaka-events.com/mentions-legales/) | non retenu (interdit) |
| Chronospheres | oui (LIVE, aussi via LiveTrail) | site | — | « Toute reproduction, représentation, modification, publication, adaptation de tout ou partie des éléments du site, quel que soit le moyen ou le procédé utilisé, est interdite » (https://chronospheres.fr/cgu) ; ses courses sur LiveTrail sont déjà couvertes | non retenu (interdit) |
| Breizh Chrono | oui | site Wix | — | « La reproduction de tout ou partie de ce site sur un support quel qu'il soit est formellement interdite, sauf autorisation expresse du directeur de la publication. » (https://www.breizhchrono.com/mentions-légales) | non retenu (interdit) |
| L-Chrono | oui | site | — | « Toute reproduction, représentation, modification, publication, adaptation de tout ou partie des éléments du site, quel que soit le moyen ou le procédé utilisé, est interdite, sauf autorisation écrite préalable de : L-Chrono. » (http://www.l-chrono.com/Mentions_legales.pdf) | non retenu (interdit) |
| Top Chrono | oui | site | — | « Toute reproduction, représentation, modification, publication, adaptation de tout ou partie des éléments du site, quel que soit le moyen ou le procédé utilisé, est interdite, sauf autorisation écrite préalable » (https://www.topchrono.biz/mentions-legales/) | non retenu (interdit) |
| ProTiming | oui | application JS | — | aucune page de CGU trouvée (https://www.protiming.fr/cgu : 404) ; `robots.txt` : `Content-Signal: search=yes,ai-train=no,use=reference` | non retenu (conditions introuvables) |
| Klikego | oui | site | — | « Toute reproduction, distribution, modification, adaptation, retransmission ou publication, même partielle, de ces différents éléments est strictement interdite sans l'accord exprès par écrit de Klikego. » ; Klikego se dit propriétaire des « droits des producteurs de bases de données » (https://www.klikego.com/mentions-legales) | non retenu (interdit) |
| Timepulse | oui | site | — | « … sans l'autorisation préalable et par écrit de Fourcherot Mickael et/ou de ses partenaires est strictement interdite » (https://www.timepulse.fr/conditions-utilisation) | non retenu (interdit) |
| Chronopuces (AMBD Sport) | oui | site | — | « Toute reproduction, représentation, modification, publication, adaptation de tout ou partie des éléments du site […] est interdite, sauf autorisation écrite préalable de : AMBD SPORT. » (https://www.chronopuces.fr/mentions-legales.php) | non retenu (interdit) |
| Finishers (agrégateur) | oui | application | — | « Est interdite toute extraction ou réutilisation d'une partie substantielle […] ainsi que l'extraction ou la réutilisation répétée et systématique de parties non substantielles » (https://legal.finishers.com/finishers/cgu) | non retenu (interdit) |
| Pentek Timing | oui | site | — | `robots.txt` : `User-agent: *` / `Disallow: /` (https://www.pentek-timing.at/robots.txt) | non retenu (robots.txt) |
| Sportstats | oui | application | — | « You agree not to: […] Scrape, harvest, or bulk-copy Site content or results data without prior written permission » (https://sportstats.one/help/terms) | non retenu (interdit) |
| mika:timing | oui (marathons) | pages par événement (`*.r.mikatiming.com`) | non | mentions légales muettes (https://www.mikatiming.com/legal-notice) ; l’hôte des résultats répond 403 (https://berlin.r.mikatiming.com/robots.txt) ; route surtout | non retenu (accès refusé, hors cible) |
| Datasport (Suisse) | oui | site / API | — | « In particular, no crawlers, search robots or other automated procedures may be used in order to review the data stored on myDatasport. » (https://datasport.com/en/terms-and-conditions) ; `robots.txt` : `Disallow: /api/` | non retenu (interdit) |
| RaceTec | oui | site | — | `robots.txt` et pages derrière un défi Cloudflare (https://www.racetecresults.com/robots.txt) | non retenu (captcha) |
| Webscorer | oui | site | — | « crawling the Services is permissible if done in accordance with the provisions of the robots.txt file, however, scraping the Services without the prior consent of Webscorer is expressly prohibited » (https://www.webscorer.com/termsofservice) | non retenu (interdit) |
| UltraSignup | temps finaux (pas de passages aux points dans les résultats standard) | application | non | CGU servies par une application, texte non lisible (https://ultrasignup.com/terms.aspx) ; courses nord-américaines | non retenu (pas de passages, CGU non lues) |
| ITRA | non (temps finaux, cotes) | application | — | interdiction du scraping déjà établie ; https://itra.run répond par un défi (HTTP 202) | non retenu (interdit) |
| DUV (statistiques ultra) | non (temps finaux seulement) | pages PHP | non | `robots.txt` : `Disallow: /` sauf `/*.php`, `Crawl-delay: 20` (https://statistik.d-u-v.org/robots.txt) | non retenu (pas de passages) |
| Espace Compétition | oui | site | — | CGU (https://www.espace-competition.com/index.php?module=accueil&action=cgu) muettes sur la réutilisation ; non étudié plus avant faute d’ultra confirmé | non étudié |
| Trace de Trail (traces, pas de résultats) | — | GPX | oui | « Toute reproduction partielle ou totale des sites et toute création d’oeuvres dérivées à partir de ces sites, sans l’autorisation expresse de Yoomigo est interdite. » (https://tracedetrail.fr/fr/mentions) : ne peut pas compléter un parcours | non retenu (interdit) |

## Ce qui est retenu, et la réserve

**Sportips** est le seul chronométreur à la fois permis (CGU muettes, `robots.txt`
entièrement ouvert sur le site et sur l’hôte de l’API) et utilisable : son API
publique (celle de son propre site de résultats, sans clé ni identifiant) donne
pour une course les points de passage (distance, km-effort), la trace GPX, et
tous les pointages des coureurs (heure, temps cumulé, rang) en une seule
requête. Le D+ cumulé à chaque point est la somme des montées de la trace GPX
jusqu’au point : c’est ainsi que Sportips compte le D+ officiel (4 201 m et
1 757 m sur les deux courses des Troupes de Marine, exactement la somme des
montées de leur trace). Son km-effort vaut km + 0,7 × D+/100 (constaté sur ces
deux courses) ; il ne sert qu’à défaut de trace.

Réserve : des CGU muettes ne sont pas une autorisation écrite, et le droit
*sui generis* du producteur de base de données (Code de la propriété
intellectuelle, art. L.342-1) protège contre l’extraction d’une partie
substantielle. La collecte est minimale (un échantillon de 200 arrivants par
course, sans nom ni club, quelques requêtes par course) ; une demande
d’accord écrit à Sportips reste recommandée avant d’élargir le catalogue.

Couverture constatée : la plateforme de résultats actuelle de Sportips ne
contient que des épreuves de 2026 (321 courses publiques, dont trois courses
individuelles de 40 à 180 km : l’Ultra Trail des Troupes de Marine 128 km et
58,8 km, le 42 km de l’EVT). C’est une petite source ; elle n’a de valeur que
pour la réserve (ci-dessous).

## Le collecteur (`collect_sportips.py`)

- **Découverte** : un petit catalogue de départ, `sportips_events.json` (bases
  d’événements Sportips : `UTTDM26`, `EVT26`, `BAMB26`, `PEYR26`, des trails
  de 40 km et plus confirmés sur la page des résultats), complété par la
  tâche hebdomadaire (2 requêtes par événement : l’événement, ses courses) et
  conservé sur la branche `race-data` avec le corpus (`state_store.PATHS`).
  Seules les courses solo de 40 à 180 km, terminées et de course à pied par leur
  nom entrent dans la file : une course hors périmètre ne coûte aucune requête.
- **Téléchargement** : 5 requêtes par course (événement, courses, points,
  trace GPX, tous les pointages), avec le client poli commun (0,5 s, 12 000
  requêtes par lot, `Retry-After`, nouvelles tentatives bornées), mêmes verdicts,
  mêmes délais de reprise que les autres sources.
- **Format** : celui des archives `utmb` (points, info, trace, arrivants), sous
  `data/races/sportips/<événement>_<année>/<course>.json.gz`, lu par le même
  lecteur de calibration (`dataset.load_utmb`, qui prend désormais la source du
  dossier ; une trace sans classe de terrain donne une surface inconnue).
  Échantillon de 200 arrivants par rang, comme UTMB Live ; pour un départ en
  masse, l’heure du départ vaut pour un coureur sans pointage au départ.
  Conservés : dossard, sexe, catégorie, rang, heures de passage. Ni nom, ni
  prénom, ni club, ni nationalité.
- **Validation** : celle de toutes les archives (`store_archive` : relu par le
  lecteur de calibration, au moins dix arrivants, passages croissants, vitesse
  plausible, 5 % d’arrivants cassés au plus).
- **Rapport** : `by_source` (nouvelles, revérifiées, hors périmètre,
  indisponibles, échecs par source) et `backlog.never_attempted_by_source`.

**Démontré le 4 décembre 2026**, lu en direct puis converti et accepté par le
lecteur de calibration (et par `fit_data.build`) :

| Course | Arrivants | Gardés | Points | D+ au dernier point | Écarté |
|---|---|---|---|---|---|
| Ultra Trail des Troupes de Marine 2026, 128 km (133,3 km) | 63 | 63 | 10 | 4 201 m | le contrôle « présence » de l’aire de départ ; les non-arrivants |
| Troupes de Marine 2026, 58,8 km (58,71 km) | 374 | 200 (par rang) | 6 | 1 757 m | idem |
| Eco Valet Trail 2026, 42 km (40,89 km) | 122 | 122 | 5 | 1 851 m | idem |

Requêtes vers les hôtes de Sportips pendant toute la recherche et ces trois
courses : 33 (dont les fichiers JavaScript du site, lus pour trouver l’API, et
les trois `robots.txt`), réponses déjà lues mises en cache pour ne pas les
redemander. Les autres courses du catalogue de départ (La Grande Bambée 44 km de
`BAMB26`, Grand Tour 44 km de `PEYR26`) n’ont pas été lues : la tâche
hebdomadaire s’en charge, et une course dont les points n’ont pas de distance
(par exemple le Big Trail 80 km de `JOU26`, non retenu au catalogue) échoue proprement (« Missing
checkpoints ») et revient avec le délai de reprise.

## Réserve (lockbox)

Une course d’une nouvelle source appartient, par la règle existante, à un
événement absent de `lockbox_baseline.json` (la règle est par source : la base
ne contient que `utmb` et `livetrail`). Elle va donc dans la **réserve** : jamais
dans l’ajustement ni dans la validation d’elle-même. Rien n’a été changé à
cette règle. De plus, les entrées du modèle (`fit_data.py`, le temps final de
`level_benchmark.py`) ne lisent que les dossiers `utmb` et `livetrail` : les
archives Sportips ne sont lues par aucune étape d’ajustement ou de validation.
Les noter dans la réserve (`lockbox.py`, une fois par version) demandera de
construire leurs entrées avec `fit_data.build` (vérifié sur les trois courses) :
une décision à prendre avec la prochaine version, pas un changement de règle.

## Mise en service

Sportips reste **désactivé** dans le workflow (`SPORTIPS: 'false'` dans `.github/workflows/race-data.yml`, option `--sportips` de `refresh.py`) tant que le propriétaire n’a pas l’accord écrit de Sportips : ses conditions ne disent rien de la lecture automatique, ce qui n’est pas une autorisation. Le collecteur et son catalogue restent en place ; passer la valeur à `'true'` l’active.
