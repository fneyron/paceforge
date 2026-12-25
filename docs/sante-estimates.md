# Estimations Santé — révision du 15 octobre 2026

Cette révision remplace les formules du 10 et du 12 octobre : base de sommeil apprise, besoin
augmenté par l'effort et la dette, score pondéré VFC 25 · FC 25 · sommeil 30 avec ses limites,
précaution cumulative `cumulative-1`. Leurs pondérations et leurs limites n'avaient pas de base
validée. Le modèle retenu (C1–C8 de l'audit) reprend des lectures publiées. Chaque seuil restant
est un choix de produit, marqué **(H)** dans le code et les tests.

Rien ici n'est une validation clinique. Les nombres décrivent ce que la page calcule. Les
simulations (avant-dernière section) décrivent son comportement sur des données synthétiques.

Code : `app/services/nights.py` (C2–C4), `sante_sleep.py` (C5), `sante_training.py`,
`sante_load.py` et `sante_context.py` (C6, C7), `sante_score.py` et `sante_today.py` (C8),
`sante.py` (la page).

## C2 — Valeurs habituelles

- **Fenêtre décalée.** Les valeurs habituelles d'un jour J portent sur les nuits de J−67 à J−8.
  Les 7 nuits que la tendance juge n’y entrent jamais, y compris pendant la construction de la référence.
  C'est un choix de conception **(H)**, pas une règle publiée.
- **Nombre de nuits.** Référence complète dès 14 nuits mesurées dans cette fenêtre. De 7 à 13
  nuits, une référence « provisoire » est tracée en pointillés ; l'état la lit et le dit
  (« Repères provisoires ») **(H)**. Depuis le 19 octobre, aucun repli sur les nuits récentes
  n'est utilisé : le remplacement abrupt d'un repère récent par un repère antérieur pouvait faire
  varier l'indice sans changement de mesures. Une série jeune conserve ses points et sa moyenne,
  sans bande ni indice tant que cette même fenêtre antérieure est insuffisante. Les compteurs et
  délais utilisent seulement les nuits pouvant y entrer : six nuits récentes donnent 0/7 et,
  si chaque nuit suivante est mesurée, neuf nuits d'attente. Le SDNN conserve son seuil distinct de 14 nuits,
  sans entrer dans l’indice RMSSD. Le seuil T tient compte du petit nombre de nuits de référence (C3).
- **Centre.** Moyenne du ln RMSSD pour la VFC (moyenne géométrique). Moyenne pour la tendance de
  la FC de nuit : elle compare une moyenne de 7 nuits, et la comparer à une médiane donnait 26 à
  32 % de matins « au-dessus » quand quelques nuits chaudes étirent la distribution vers le haut.
  L'alerte FC de nuit garde la médiane. Médiane pour la respiration.
- **Dispersion.** σ̂ = √((n·s² + 7·σ0²)/(n + 7)) : l'écart-type de l'athlète tiré vers un a priori,
  comme une plage de référence individualisée (Hecksteden 2017 ; Kellmann 2018). s est l'écart-type
  (VFC, tendance de la FC de nuit) ou 1,4826 × MAD (alerte FC de nuit, respiration). σ0 **(H)** :
  0,10 en ln pour la VFC (CV nocturne de 9,5 à 12,4 %, Mishica 2022), 4 % du centre pour la FC
  (Mishica 2022), 0,5 /min pour la respiration (Miller 2020). Le SDNN d'Apple n'a pas d'a priori :
  il garde sa propre référence, sans conversion, et l'état ne le lit jamais.
- **Plusieurs appareils (24 déc. 2026, `night_fusion.py`).** Les nuits de tous les appareils n'en font qu'une.
  1. *Nettoyer* : valeurs impossibles, fragment de nuit (moins de 70 % de la nuit la plus longue, **(H)**), copie du
     téléphone d'un appareil relié ; dès trois appareils, la valeur loin de la médiane.
  2. *Même échelle* : deux appareils ne donnent jamais la même VFC (Dial 2025 ; Hauguel, Noel et Anctil, SSRN 6569138, lu
     par le résumé de ses auteurs). Chaque série reçoit son décalage sur la série qui a le plus de nuits sur 90 jours :
     un a priori centré sur 0 (10 % en VFC, 1,5 bpm, **(H)**), corrigé par les nuits mesurées par les deux, sinon par la
     moyenne des deux périodes, sans les 7 derniers jours. L'échelle ne corrige qu'un écart constant, pas une différence
     d'amplitude.
  3. *Fusionner* : moyenne pondérée (VFC : inverse du carré de l'erreur de Dial 2025), minutes et phases de sommeil
     moyennées, chaque sieste une fois.
  Les nuits d'Android (Health Connect) entrent de la même façon : leur VFC est un RMSSD, réduit comme les autres, donc
  mis à l'échelle et fusionné ; la copie d'une montre déjà reliée est reconnue au nom de son application et écartée.
  Ce qu'on ignore encore du décalage élargit T (2 au plus) et retient les alertes. Simulation, athlète stable, appareil
  nouveau porté seul : « VFC basse » 6 % des matins sans biais, 13 % à −5 %, 21 % à −10 % ; les deux portés ensemble,
  7 à 12 %. Un seul appareil : rien ne change. Le SDNN d'Apple n'est jamais mis à l'échelle d'un RMSSD.
- **Série.** Ce qui suit ne départage plus que le SDNN d'Apple et un RMSSD (un RMSSD mesuré ces 7 jours passe avant).
  Une référence par série, c'est-à-dire par source et méthode (Dial 2025). Parmi les
  appareils portés ces 7 derniers jours, celui qui a le plus de nuits sur 28 jours ; dans cet
  appareil, parmi ses séries mesurées ces 7 jours, celle qui a le plus de nuits sur 28 jours
  **(H)**. Égalités : la plus grande référence (nuits de J−67 à J−8), puis la série de la veille,
  puis un ordre fixe (COROS, Garmin, puis les autres par nom) ; jamais la dernière nuit. Deux
  montres portées en alternance gardent une seule série ; une nuit isolée d'un autre calcul
  (Garmin sans phases) n'est pas une mise à jour. Un vrai changement de calcul prend la main
  quand l'ancien n'est plus mesuré depuis 7 jours.

## C3 — Tendances sur 7 jours

- Moyenne des nuits mesurées des 7 derniers jours sur la série (géométrique pour la VFC).
- Exige la dernière nuit mesurée et au moins 3 nuits sur 7 (Plews 2014).
- z = (moyenne − centre)/σ̂. « Hors de tes valeurs habituelles » dès |z| ≥ T, avec
  T = max(0,5 ; 1,28·√(Σᵢⱼ ρ^|tᵢ−tⱼ|/n7² + (1+ρ)/((1−ρ)·n_b))) et ρ = 0,3 **(H)**. tᵢ sont les
  jours des n7 nuits mesurées de la semaine, n_b le nombre de nuits de la référence.
- Le plancher de 0,5 σ̂ est la bande des entraînements guidés par la VFC (Vesterinen 2016 ;
  Javaloyes 2019 : valeurs quotidiennes contre une référence de 4 semaines). Buchheit 2014 rappelle
  qu'aucune fraction du CV n'est démontrée comme seuil pertinent.
- La racine est l'erreur type de l'écart entre la moyenne de la semaine et celle de la référence
  quand une nuit ressemble à la précédente (corrélation de ρ d'une nuit à l'autre). T vaut
  environ 0,67 pour 7 nuits de suite contre une référence de 60 nuits, 0,71, 0,76, 0,83 et 0,92
  pour 6, 5, 4 et 3 nuits de suite (0,69 à 0,84 en moyenne pour des nuits manquantes au hasard).
- Taux de faux « en dessous » chez un athlète stable, simulés : 10 à 11 % des matins à ρ = 0,3,
  avec un port complet ou d'une nuit sur deux. Ils dépendent du ρ réel : environ 5 % si les nuits
  sont indépendantes, 15 % à ρ = 0,5. Avant (max(0,5 ; 1,28/√n7)) : 17 %.
- La bande tracée sur les cartes vaut centre ± T·σ̂ : une moyenne dessinée dedans se lit « dans
  tes valeurs habituelles ».

## C4 — Signaux aigus

- **Alerte FC de nuit (rouge).** Deux nuits de suite sur la série, sans contexte connu (effort,
  décalage horaire, altitude…), chacune ≥ médiane + max(2 σ̂ ; 5 bpm) d'une référence complète
  **(H)**. Alavi 2022 rapporte + 4 bpm sur 2 nuits avant des symptômes. L'alerte est spécifique,
  pas sensible : un graphique calme ne prouve pas la bonne santé. L'épisode (le mot « FC de nuit
  haute » sur les nuits) dure tant que les nuits restent au-dessus de la médiane + 3 bpm, 14 jours
  au plus **(H)**.
- **Respiration (orange).** Moyenne des deux dernières nuits ≥ médiane + max(1 /min ; 2 σ̂) d'une
  référence complète **(H)**. Miller 2020 rapporte un écart nocturne typique de 0,5 /min.

- **Température de peau.** Zone habituelle : médiane ± max(0,5 °C ; 2 σ̂), σ0 = 0,3 °C, référence complète **(H)**. Elle
  ne lève aucune alerte et ne change pas l'indice : quand l'alerte FC de nuit est là et que la moyenne des deux nuits
  dépasse la zone, la phrase l'ajoute. Raisons : la fièvre l'élève de 0,63 ± 1 °C au doigt (Smarr 2020, 50 personnes,
  [PMC7736301](https://pmc.ncbi.nlm.nih.gov/articles/PMC7736301)) ; l'ajouter aux autres signaux améliore la détection du
  COVID-19 (AUC 0,770 → 0,819, Mason 2022, [PMC8891385](https://pmc.ncbi.nlm.nih.gov/articles/PMC8891385)) ; mais la
  chambre et le cycle la déplacent aussi. Même un bon modèle de nuit n'a que 4 à 10 % d'alertes suivies d'une infection
  confirmée (470 soignants, [PMC11292157](https://pmc.ncbi.nlm.nih.gov/articles/PMC11292157/)) : jamais un diagnostic.
- **Oxygène de nuit : non repris.** Au poignet, une montre testée contre un oxymètre a échoué (CCC 0,10, 22 adultes,
  [PMC11723475](https://pmc.ncbi.nlm.nih.gov/articles/PMC11723475/)). WHOOP n'a pas été testé dans cette étude.
- **Seuils par la respiration : en attente d'un capteur.** La fréquence respiratoire mesurée au nez et à la bouche
  pendant un test par paliers à vélo place la FC du second seuil à −0,9 bpm (−5,5 à 3,7) et celle du premier à −6,6
  (−24,9 à 11,7) (17 adultes, [PMC11282229](https://pmc.ncbi.nlm.nih.gov/articles/PMC11282229/)). Aucune source reliée
  n'envoie la respiration à l'effort.

## C5 — Sommeil

- **Repère N = 8 h pour tous.** Ce n’est pas une mesure du besoin personnel. Il n’est
  jamais demandé, jamais appris des nuits de l’athlète,
  jamais augmenté par un effort ou un manque. C'est le milieu de 7 à 9 h (Watson 2015a ;
  Hirshkowitz 2015). Un besoin réglable de 7 à 9 h dans Réglages reste une proposition.
- **Cadran Sommeil** = min(100 % ; TST24/N). TST24 couvre les 24 h avant le réveil, siestes
  comprises, chacune comptée une fois. Mots : « suffisant » dès 7 h, « un peu court » de 6 à 7 h,
  « court » sous 6 h. Moins de 6 h est une raison orange de l'état du jour (Craven 2022 :
  performance réduite après une privation aiguë).
- **Écart estimé au repère sur 7 jours.** D7 = max(0 ; Σ_courues(N − siestes) + (7 − r)/n_m · Σ_mesurées(N − TST24)).
  Les n_m nuits mesurées représentent les 7 − r autres ; une nuit non mesurée ne vaut jamais 0 h.
  Les r nuits passées à courir comptent leur propre sommeil (leurs siestes), sans extrapolation :
  trois nuits de 8 h et une nuit courue donnaient « 14h00 » pour un manque réel d'environ 8 h.
  D7 n'est calculé qu'avec au moins 4 nuits mesurées **(H)** (Walsh 2021).
- **Plancher.** Un manque n'est dit que s'il dépasse max(1 h ; 1,28 · σ_T · √(u · (7 − r)/n_m))
  **(H)**, u = 7 − r − n_m étant les nuits non mesurées : c'est l'erreur de l'extrapolation seule.
  Quand toutes les nuits non courues sont mesurées, le manque de la semaine est connu et le plancher
  vaut 1 h. Sinon « écart faible au repère sur 7 jours ». σ_T est l'écart-type des 24 h de l'athlète
  sur les jours J−67 à J−8, tiré vers 45 min comme les autres dispersions. Le plancher précédent,
  1,28 · σ_T · 7/√n_m (environ 2 h 30 pour σ_T = 45 min et 7 nuits), testait si la moyenne de
  l'athlète était sous 8 h, et non le manque de la semaine, et ignorait les nuits courues :
  « pas de manque » y était faux pour une dette de 45 min.
- Arrondi à 10 min, D7 s’affiche à part et ne s’ajoute jamais à N. Le détail donne la couverture
  des sept nuits et rappelle l’incertitude liée aux nuits absentes. Van Dongen 2003 montre que la
  dette d'une semaine de nuits courtes s'accumule ; Kitamura 2016, qu'il faut plusieurs jours pour
  la rembourser.

## C6 — Charge d'entraînement : un seul calcul

Détails et raisons du retrait de `cumulative-1` : [recovery-cumulative.md](recovery-cumulative.md).

- **Charge d'une séance L.** Ses minutes, tour par tour (sinon par kilomètre), pondérées par
  x·0,64·e^(1,92·x), x étant la part de la réserve cardiaque (Morton, Fitz-Clarke et Banister
  1990). Constantes féminines 0,86 et 1,67 (Banister 1991) quand l'athlète a choisi « Femme » dans
  Réglages › Profil ; les constantes masculines pour « Homme » et quand le sexe n'est pas précisé.
- **Bornes.** Les mêmes pour toutes les séances de toutes les vues, celles du jour. FC de repos :
  médiane des FC de nuit sur 60 jours, sinon 50 ; les minima de journée ne remplacent plus les nuits.
  Référence haute : même résolution que les zones et les plans, FC maximale confirmée du profil puis
  repère corroboré des activités détaillées, puis FC maximale estimée par l'âge si la date de naissance
  est connue (section suivante). Aucune valeur 190 par défaut.
  Sans référence haute, la charge reste une estimation fondée sur la durée, pas une charge cardiaque mesurée.
- **Séance estimée.** Sans FC lisible, et toujours pour la musculation : sa durée × la charge par
  minute médiane de sa famille de sports sur 12 mois (5 séances lues au moins), sinon de toutes les
  séances, sinon 1,2 **(H)**.
- **Charge du jour D.** Σ L des séances dédoublonnées, sur le jour local où chacune s'est terminée.
  Une sortie enregistrée deux fois (montre et application de home-trainer, deux compteurs) compte une fois
  (`activity_dedupe.py`) : même sport, départs à moins de 3 minutes et distances à 15 % près, ou bien
  enregistrements simultanés sur la moitié au moins du plus long et 80 % du plus court **(H)**. Deux appareils ne se
  mettent pas d'accord sur la distance d'un home-trainer (34 ou 58 km lus pour la même heure) : l'heure tranche.
  On garde la copie qui a une FC, puis celle de la plateforme de home-trainer.
- **Charge accumulée.** Moyennes exponentielles A (τ = 7 j) et C (τ = 42 j) : chaque jour,
  x ← x + α·(D − x) avec α = 1 − e^(−1/τ), la décroissance du modèle forme-fatigue (Morton,
  Fitz-Clarke et Banister 1990 ; Busso 2003). La moyenne exponentielle de Williams 2017 utilise
  λ = 2/(N + 1), environ deux fois plus réactive : 0,25 contre α = 0,133 pour N = τ = 7 jours,
  0,047 contre 0,024 pour 42 jours. Toutes deux partent de la moyenne de D sur les 28 premiers
  jours, avec 180 jours de chauffe avant les 90 jours tracés. Démarrée à 0, la courbe
  « habituelle » lisait 24 % trop bas au 56e jour. Ce sont des constantes de lissage, pas des
  délais de récupération (Imbach 2022).
- **Après l’effort** (21 décembre 2026). Le délai propre à l’athlète : une seule décroissance de la charge, ajustée
  sur sa VFC de nuit et affichée seulement si elle prédit des nuits non vues (`services/fatigue_decay.py`,
  [recuperation-apres-effort.md](recuperation-apres-effort.md)). Elle ne change ni l’indice ni le plan.
- **Entraînement %.** Σ D des 7 jours ÷ Σ D moyenne par semaine des 11 semaines précédentes. Le
  ratio est découplé : la semaine en cours reste hors de sa référence (Lolli 2019 ; Impellizzeri
  2020). « Comme d'habitude » de la plus légère à la plus chargée des semaines actives parmi ces 11
  (une semaine vide n'est pas un minimum) **(H)**. Une semaine ordinaire, semblable aux n_a semaines
  actives qui la précèdent, sort de leur plage avec une probabilité 2/(n_a + 1) : 40 % à 4 semaines
  actives, 22 % à 8, 17 % à 11. Le pourcentage et son mot ne s'affichent donc qu'à partir de
  8 semaines actives **(H)** ; avant, le cadran donne la durée des 7 jours, comme sans semaine
  habituelle. Avant : ± 20 %, puis les 25e et 75e centiles, qui disaient « plus » ou « moins » pour
  57 % des semaines ordinaires ; désormais environ 16 % sur un plan stable aux 11 semaines actives.
- **Activités 7 j / 28 j.** Les mêmes séances (doublons écartés) et la même charge D, sur les jours
  locaux. Les kilomètres affichés en tête sont ceux de tous les sports, comme le dit la ligne
  « 7 j : X km · 28 j : Y km » (ceux d'un cycliste sont ceux de ses sorties) ; ils sont aussi
  donnés par sport, et ceux de la course à pied à part.
- **Signaux nocturnes.** Aucune limite liée à la charge. L’Entraînement % s’affiche comme contexte.

## Zones de FC indicatives (18 octobre 2026)

Sous Entraînement, cinq plages en bpm pour la course à pied : 50–60, 60–70, 70–80,
80–90 et 90–100 % d'une référence observée, selon le découpage du
[modèle à cinq zones de Polar](https://www.polar.com/us-en/guide/heart-rate-zones).
Les numéros et libellés restent lisibles sans les couleurs ; le détail expose la référence et ses limites.

Une FC maximale confirmée renseignée dans le profil a priorité. Sinon, le calcul automatique cherche
le groupe le plus élevé de pics concordants à 5 bpm près sur au moins **deux jours distincts**, parmi
les courses/trails terminés des 365 derniers jours ; au moins un jour dans les 90 derniers jours **(H)**.
Chaque sortie dure au moins 10 minutes, avec un pic fini dans [100 ; 230] bpm et une FC moyenne finie
dans [25 ; pic]. Un pic par jour est retenu, puis la **médiane** du groupe, arrondie au bpm **(H)**.

La répétition d'un pic ne suffit plus : les tours ou splits de la même sortie doivent le corroborer.
Au moins deux passages de 30 secondes à 10 minutes, totalisant au moins 3 minutes, doivent avoir une
FC moyenne située au plus 10 bpm sous le pic **(H)**. La couverture totale valide doit atteindre
10 minutes ou la moitié de la sortie si elle est plus courte, sans dépasser 125 % de sa durée **(H)**.
Les moyennes non finies, inférieures à 25 ou supérieures au pic sont exclues. Un résumé d'activité seul,
un seul tour moyen ou un pic sans passages soutenus ne permettent donc pas d'afficher de zones.

Ces choix sont des filtres de qualité heuristiques, **pas un modèle validé d'estimation physiologique
de la FC maximale**. Ils ne garantissent pas l'exactitude du capteur, notamment en cas d'artefact répété.
La carte indique « Estimation », « Repère observé », le nombre de sorties concordantes et leurs liens
datés dans le détail. Sans données suffisantes ou récentes, aucune plage n'est affichée. La saisie reste
facultative ; le calcul automatique n'écrit jamais de FC maximale confirmée dans le profil.

Ce n'est **pas une FC maximale mesurée**, ni une estimation des seuils lactiques ou ventilatoires.
Sans efforts proches du maximum, les zones peuvent être trop basses ; cette limite est visible sur la carte.
Les bornes entières ne se chevauchent pas. Aucun temps passé dans les zones n'est déduit d'une FC moyenne.
La FC nocturne et les pics d'autres sports ne déterminent pas ces plages. Depuis le 19 octobre,
`heart_rate_reference.resolve` est la source unique de la référence et de sa provenance pour Santé,
la charge et les plafonds automatiques de course. Les activités sont terminées à la date évaluée ; les
tours/splits sont chargés avant la résolution, y compris pour une date historique. La valeur confirmée
du profil n'a pas d'historique daté : elle est un réglage courant appliqué aux comparaisons recalculées.
Les affichages et anciens calculs de charge peuvent donc évoluer après un changement de référence.

Un plafond cardio de course saisi explicitement reste prioritaire. Sinon, les plans et leurs exports
utilisent la référence partagée ; sans elle, aucun plafond n'est inventé. Le débrief lit les plafonds
de chaque tronçon du même guide (terrain et décroissance compris), au lieu d'un plafond global.
Les explications distinguent toujours maximum confirmé, repère observé provisoire, estimation par l'âge
et absence de référence.

**Estimation par l'âge (21 déc. 2026).** Sans maximum confirmé ni repère observé, et si l'athlète a
renseigné sa date de naissance (à l'inscription ou dans Réglages › Profil), la référence est 208 − 0,7 × âge
([Tanaka, Monahan et Seals 2001](https://pubmed.ncbi.nlm.nih.gov/11153730/) : méta-analyse de 351 études,
18 712 personnes, confirmée sur 514 sujets testés en laboratoire ; pas d'écart entre femmes et hommes ni
selon le niveau d'activité, d'où une seule formule). L'âge est celui du jour, en années révolues (celui de l'année en cours pour un compte qui n'a donné que son année, avant le 22 déc. 2026). L'erreur
individuelle est d'environ ± 10 bpm : la carte le dit (« FC maximale estimée par l'âge ») et toute
mesure la remplace. Elle sert à la charge, aux zones et aux plafonds de course comme les autres
références, mais n'est jamais envoyée au réglage du plan par IA (l'âge s'en déduirait).

## C7 — Contexte après un effort enregistré

Une course marquée comme telle par une activité importée, ou un effort de classe ultra identifié
dans les activités, peut être nommé à côté des signaux nocturnes. La durée seule ne qualifie pas
une activité de compétition. Le planner, facultatif, ne fournit ni nom, ni date, ni type à Santé,
même lorsqu’un résultat lui est associé. Le J+n compte les jours calendaires depuis la fin locale
réelle de l’activité, indépendamment de l’ancrage du cycle de sommeil.

La page retient le plus récent de ces efforts sur 28 jours **(H)**. Il s’agit d’une fenêtre
d’affichage, pas d’une durée de récupération. Le texte rappelle qu’une tendance nocturne habituelle
ne mesure pas la récupération des muscles et des tendons. Aucun terme, date de guérison ou
plafond d’indice n’en découle.

Les classes d’effort et les tags nocturnes existants restent disponibles : longue ≥ 3 h (ou
≥ 1 500 m D+ à pied), très longue ≥ 6 h, ultra ≥ 10 h ; un sport sans impact descend d’une classe
**(H)**. Les anciennes fenêtres de 1 à 7 jours restent des métadonnées internes compatibles ;
elles ne fixent plus la couleur, les raisons ou la valeur de l’indice. Les règles spécifiques de
l’alerte FC, dont l’exclusion des nuits avec contexte connu, sont conservées.

## C8 — Signaux nocturnes et indice /100

- **Conditions.** La dernière nuit est mesurée sur la série ; au moins une série cardiaque a une
  référence utilisable (complète à 14 nuits, provisoire dès 7) ; la semaine compte au moins 3 nuits.
  Sinon, la page dit pourquoi, sans nombre : « repères en construction (n/7) », « pas assez de
  nuits cette semaine (n/3) », nuit absente. Le SDNN reste séparé et exclu
  de l’indice. Jamais d’état à partir du seul sommeil ou des seules activités. L’alerte FC de nuit
  s’affiche sur sa carte même quand la semaine est trop mince pour une tendance.
- **Séries cardiaques.** La VFC RMSSD et la FC de nuit disponibles contribuent chacune. Une FC
  de nuit au-dessus de son seuil conserve sa raison orange même si la VFC est habituelle.
- **Rouge.** L’alerte FC de nuit selon les seuils existants.
- **Orange.** Tendance VFC sous le seuil T, FC de nuit au-dessus, respiration plus rapide, ou moins
  de 6 h sur 24 h. Les fenêtres d’effort ne créent plus de raison ou de plafond.
- **Présentation.** Rubrique et anneau « Récupération », indice nocturne /100 distinct d’un
  pourcentage de récupération. « Signaux habituels », « à surveiller » ou « inhabituels », avec deux raisons
  visibles au plus et les autres dans le détail. La fraîcheur est datée ; une nuit absente n’est
  jamais affichée comme une mesure du jour. Avant midi, le cycle précédent peut rester visible,
  explicitement daté. Les sources et calculs de VFC et de FC sont précisés à la demande.
- **Indice nocturne**, le nombre du cadran (progressif depuis le 26 nov. 2026). Pour chaque série
  cardiaque utilisée, d est l’écart de sa moyenne sur 7 nuits du côté qui compte, en σ (d = −z pour
  la VFC, d = z pour la FC de nuit), et T le seuil du jour (celui qui donne la couleur, ses sources
  plus haut : il dépend des nuits mesurées et de la référence, ≈ 0,67 pour 7 nuits, ≈ 0,92 pour 3) :
  - s = 100 pour d ≤ 0 : jamais plus haut que l’habitude (Plews 2013) ;
  - s descend en ligne droite de 100 à 70 entre d = 0 et d = T ;
  - puis de 70 à 0 entre d = T et d = 2,5 ; 0 au-delà.

  Les points 100 / 70 / 0, la borne 2,5 σ et les droites sont des **(H) chiffres** ; T garde ses
  sources. Le nombre du jour est le **plus bas** des s utilisables (**choix pratique** : le signal le
  plus faible fixe le jour), arrondi. Il passe donc sous 70 exactement quand une série cardiaque a
  franchi son seuil, c’est-à-dire quand elle met le jour en orange : le nombre ne contredit jamais
  l’état sans plafond. Sur la ligne même (d = T, déjà orange), 70 est ramené à 69. Une seule série
  utilisable suffit ; sans série utilisable, pas de nombre mais sa raison, sans repli ni report.
- **Ce que la formule ne voit pas.** L’alerte FC de nuit (rouge) tient le nombre à 39 au plus ;
  moins de 6 h de sommeil sur 24 h et la respiration plus rapide (orange) le tiennent à 69 au plus,
  ces jours-là seulement, leur raison affichée **(H)**. Un vert vaut 70 au moins par construction
  (aucune série n’a franchi T, chaque s dépasse 70).
- **Où le nombre reste plat.** 100 tant que les deux séries sont à leur habitude ou du bon côté ;
  0 au-delà de 2,5 σ ; 69 un jour de nuit courte ou de respiration rapide dont les séries
  cardiaques sont au-dessus de 69 ; 39 au plus sous l’alerte. Il ne suit que la série la plus basse :
  la plus haute peut bouger sans le changer.
- Le cadran dit **/100**, pas « % de récupération » : cet indice descriptif n’est ni une validation
  clinique, ni une consigne d’entraînement, ni une mesure de la récupération musculaire ou
  tendineuse.
- L’historique de 14 jours recalcule chaque jour avec ce qu’il savait alors, sans donnée datée
  après lui, ses 24 h de sommeil comprises : une sieste de l’après-midi sans nuit suivante ne
  rejoint plus son jour après coup.

## FC à allure comparable (Forme, Activités)

Les kilomètres d'une sortie facile et plate, après ses 10 premières minutes, dont la pente reste
dans ± 2 % ; sinon la sortie entière, faute de découpage utilisable (Vesterinen 2014). Les
sorties chaudes (25 °C ressentis ou plus) restent hors de la référence **(H)**.

## Graphiques

- Les points et barres correspondent uniquement aux mesures reçues.
- Les moyennes sur sept jours restent tracées avec au moins trois nuits mesurées de la même
  série, même si la nuit du jour manque. La VFC garde sa moyenne géométrique.
- La ligne s'interrompt quand la fenêtre manque de mesures ou quand la série change.
- Les graphiques quotidiens ajoutent une médiane des sept jours écoulés, avec au moins quatre
  jours de la même source. Ce n'est ni un objectif, ni une composante de récupération.

### Couleurs (4 décembre 2026)

Santé parle le langage visuel de Coaching (propriétaire : « uniformise le code couleur de la page santé sur
la page coaching »). Les familles de Coaching sont des jetons partagés sur `:root` (`app/static/css/theme.css`),
alias des valeurs que lit la page Coaching (`--pf-coach-*`) : ils ne peuvent pas diverger.

| Jeton partagé | Clair | Sombre | Coaching | Santé |
|---|---|---|---|---|
| `--pf-tone-easy` | #0B5F6E | #5CC3D1 | footing, récup | « dans tes valeurs » (`--pf-state-ok`), points des nuits, bande habituelle (teinte 15 %), 2ᵉ tour d'Entraînement, zone 2 |
| `--pf-tone-hard` / `-solid` | #C76A00 / #A35A00 | #F0B05C | séances de qualité | « à surveiller » (`--pf-state-warn` pour les marques, `--pf-state-warn-text` pour les mots), zone 4 |
| `--pf-tone-long` | #4F46E5 | #A5A0FF | sortie longue | anneau Sommeil, phase paradoxale, zone 3 |
| `--pf-tone-race` | #0B1A1F | #F4F4F6 | course, semaine en cours | anneau Entraînement (7 jours), moyenne glissante, charge récente |
| `--pf-tone-alert` (nouveau) | #8C1C28 | #EC767C | — | alerte (`--pf-state-alert`), zone 5 |

| Avant | Après | Sens |
|---|---|---|
| vert `--pf-ok` (#2E7D32) | sarcelle `--pf-state-ok` | état « dans tes valeurs » : anneau, barres 14 jours, points d'état, mot du relevé |
| orange `--pf-warn-mark` / `--pf-warn` | mêmes valeurs, via `--pf-state-warn(-text)` | « à surveiller » |
| rouge `--pf-danger` (#BF2A22) | brique `--pf-state-alert` | alerte (FC de nuit nettement plus haute) |
| anneau Entraînement sarcelle, 2ᵉ tour encre | 7 jours en encre, 2ᵉ tour sarcelle | comme la semaine en cours de Coaching |
| éveil gris, léger bleu, profond marine, paradoxal violet | éveil taupe, léger sarcelle claire, profond indigo profond, paradoxal lavande Coaching | phases (aucune couleur bonne ou mauvaise) |
| VFC / FC de nuit : points et ligne sarcelle foncée ; poids, masse grasse : points gris | points sarcelle, moyenne glissante encre, bande teinte sarcelle | mêmes séries sur toutes les courbes |
| zones : sarcelle, vert, orange, rouge | sarcelle, lavande, brun-orange, brique | ordre d'effort de Coaching |
| page #F4F6F8, cartes ombrées | fond de page, cartes à filet 1 px, rayon 22 px ; bouton « i » rond à fond doux | cartes de Coaching |

Les états ne reposent jamais sur la couleur seule : mot et glyphe du relevé (« ◐ Signaux à surveiller »),
hauteur des barres sous les repères 40 et 70, mot sous l'anneau. L'alerte se distingue de l'orange par sa
clarté (contraste 2,37:1 en clair, 1,49:1 en sombre ; avant 1,54 et 1,33), ce qui tient pour tout lecteur.

Contrastes mesurés (`tests/test_palette.py`, WCAG : 4,5:1 pour un mot, 3:1 pour une marque) :

| Paire | Clair | Sombre |
|---|---|---|
| état ok / carte · fond doux · filet | 7,30 · 6,71 · 6,05 | 8,59 · 8,06 · 6,74 |
| à surveiller (marque) / carte · fond doux · filet | 3,83 · 3,52 · 3,17 | 9,34 · 8,76 · 7,32 |
| à surveiller (mot) / carte · fond doux | 5,22 · 4,80 | 9,34 · 8,76 |
| alerte / carte · fond doux · filet | 9,08 · 8,35 · 7,53 | 6,28 · 5,89 · 4,93 |
| lavande / carte · filet | 6,29 · 5,21 | 7,65 · 6,00 |
| encre / filet | 14,73 | 12,65 |
| phases éveil · léger · profond · paradoxal / fond doux | 3,77 · 3,63 · 11,96 · 5,78 | 5,99 · 5,44 · 3,86 · 7,18 |
| « i » (gris 700) / fond doux | 10,38 | 11,03 |

Écart ΔE (CIE76) simulé (Machado 2009) entre états, deutéranopie / protanopie : ok–à surveiller 83 / 68
(sombre 72 / 62), à surveiller–alerte 42 / 50 (sombre 32 / 44 ; avant 19 / 30), ok–alerte 45 / 28 (sombre
42 / 28 ; avant 65 / 42 : l'écart baisse mais reste net, et les hauteurs des barres les séparent). Phases
voisines : éveil–léger ≥ 22, léger–profond ≥ 43, profond–paradoxal ≥ 27.

Règles de Coaching qui pourraient lire ces jetons plus tard : sans changement de rendu, la ligne
`.pf-coach { --pf-coach-easy … --pf-coach-race }` (`--pf-tone-*`), `.pf-coach-hardpair`, `.pf-coach-ended`,
`.pf-coach-todo` et les pastilles `is-warn` (`--pf-state-warn`, `--pf-state-warn-text`) ; avec un changement
(son rouge deviendrait la brique), `.pf-coach-error` (`--pf-state-alert`).

## Simulations (données synthétiques, 14 octobre 2026)

Résultats historiques de la révision du 14 octobre, avant que la FC de nuit puisse à elle seule
faire passer un jour à « à surveiller » le 15 octobre. Les taux d’état global orange ne décrivent
donc pas la présentation actuelle. Scripts hors dépôt, mêmes générateurs avant et après ;
« avant » désigne le commit `0f276af`.

- **Athlète stable, port complet** (40 × 110 matins ; ln RMSSD σ 0,11, AR(1) 0,3 ; FC σ 1,9 bpm).
  VFC « en dessous » : 13,2 % avant (score pondéré), 16,7 % avec le seuil max(0,5 ; 1,28/√n7),
  10,1 % avec le seuil actuel. FC de nuit « au-dessus » (sa seule ligne) : 18,1 % puis 10,7 % ;
  10 % encore avec 5 à 10 % de nuits chaudes à + 8 bpm (l'alerte rouge s'y déclenche 0,4 à 1 % des
  matins). Matins orange : 16,4 %, dont 7 % pour un sommeil de moins de 6 h.
- **Port de 50 %.** État disponible 46 % des matins (51 % avant) ; VFC « en dessous » 10,9 %, de
  8,9 à 13,7 % selon le nombre de nuits de la semaine.
- **Vraie baisse de la VFC de 10 % (1 σ) avec FC + 3 bpm.** VFC « en dessous » au moins une fois
  au 6e, 9e et 13e jour : 79, 88 et 96 % des cas en port complet ; 60, 74 et 86 % en port de 50 %.
  Le modèle indépendant du relecteur trouve 80, 90 et 97 %, et 10,6 % de faux « en dessous » ; les
  deux implémentations s'accordent sur 1 320 matins sur 1 320.
- **Sommeil, dormeur de 6 h 45.** Cadran médian 85 % (77 % avant, quand le besoin montait à
  8 h 50 avec la dette). Manque sur 7 jours médian 8 h 30 pour un manque réel de 8 h 33 en port
  complet, 8 h 10 avec 50 % de port au hasard, 6 h 40 si les nuits courtes sont moins portées
  (biais inévitable). Avant, la dette plafonnait à 60 min.
- **Dormeur de 8 h en moyenne** (écart-type 45 min par nuit). Cadran médian 100 %. Un manque est
  dit 28 % des matins en port complet : ceux où la semaine a vraiment dépassé 1 h de dette (médiane
  dite 1 h 40 pour une dette réelle de 1 h 43). Avec un port d'une nuit sur deux, 17 % (médiane dite
  2 h 30 pour 1 h 28 réelles : l'erreur d'extrapolation que le plancher borne).
- **Dormeur de 7 h 30 en moyenne** (3 h 30 dues par semaine). Un manque est dit 88 % des matins en
  port complet (médiane 3 h 40 pour 3 h 36 réelles), 69 % en port de 50 %. Sept nuits de 7 h 40 :
  « manque estimé sur 7 jours : 2h20 » (l'ancien plancher, 2 h 32 pour σ_T = 73 min, disait « pas
  de manque »). Trois nuits de 8 h et une nuit courue : « manque non estimable (3/7 nuits) ».
- **Charge.** Voir [recovery-cumulative.md](recovery-cumulative.md).

## Sources

- Plews 2013a — [Evaluating training adaptation with heart-rate measures](https://doi.org/10.1123/ijspp.8.6.688), IJSPP 8:688–691.
- Plews 2013b — [Training adaptation and heart rate variability in elite endurance athletes](https://doi.org/10.1007/s40279-013-0071-8), Sports Med 43:773–781.
- Plews 2014 — [How much compliance is needed for valid assessment?](https://doi.org/10.1123/ijspp.2013-0455), IJSPP 9:783–790.
- Buchheit 2014 — [Monitoring training status with HR measures](https://doi.org/10.3389/fphys.2014.00073), Front Physiol 5:73.
- Vesterinen 2016 — [Individual endurance training prescription with HRV](https://doi.org/10.1249/MSS.0000000000000910), MSSE 48:1347–1354.
- Javaloyes 2019 — [Training prescription guided by HRV in cycling](https://doi.org/10.1123/ijspp.2018-0122), IJSPP 14:23–32.
- Nuuttila 2022 — [Individualized endurance training based on recovery and training status](https://pmc.ncbi.nlm.nih.gov/articles/PMC9473708/), MSSE 54:1690–1701.
- Hecksteden 2017 — [A new method to individualize monitoring of muscle recovery](https://doi.org/10.1123/ijspp.2016-0120), IJSPP 12:1137–1142.
- Kellmann 2018 — [Recovery and performance in sport: consensus statement](https://doi.org/10.1123/ijspp.2017-0759), IJSPP 13:240–245.
- Mishica 2022 — [Nocturnal vs. morning measures of heart rate indices in young athletes](https://doi.org/10.1371/journal.pone.0262333), PLoS One 17:e0262333.
- Miller 2020 — [Changes in respiratory rate to predict the risk of COVID-19](https://pmc.ncbi.nlm.nih.gov/articles/PMC7728254/), PLoS One.
- Alavi 2022 — [Real-time alerting system for COVID-19 using wearable data](https://doi.org/10.1038/s41591-021-01593-2), Nat Med.
- Dial 2025 — [Validation of nocturnal resting HR and HRV in consumer wearables](https://doi.org/10.14814/phy2.70527), Physiol Rep.
- Doherty 2025 — [Readiness, recovery, and strain: composite health scores](https://doi.org/10.1515/teb-2025-0001), Transl Exerc Biomed.
- Watson 2015a — [Recommended amount of sleep for a healthy adult](https://doi.org/10.5665/sleep.4716), Sleep.
- Hirshkowitz 2015 — [National Sleep Foundation's sleep time duration recommendations](https://doi.org/10.1016/j.sleh.2014.12.010), Sleep Health.
- Craven 2022 — [Effects of acute sleep loss on physical performance](https://doi.org/10.1007/s40279-022-01706-y), Sports Med.
- Walsh 2021 — [Sleep and the athlete: 2021 expert consensus recommendations](https://doi.org/10.1136/bjsports-2020-102025), BJSM.
- Van Dongen 2003 — [The cumulative cost of additional wakefulness](https://pubmed.ncbi.nlm.nih.gov/12683469/), Sleep.
- Kitamura 2016 — [Estimating individual optimal sleep duration and potential sleep debt](https://pmc.ncbi.nlm.nih.gov/articles/PMC5075948/), Sci Rep.
- Morton, Fitz-Clarke et Banister 1990 — [Modeling human performance in running](https://pubmed.ncbi.nlm.nih.gov/2246166/), J Appl Physiol.
- Busso 2003 — [Variable dose-response relationship between exercise training and performance](https://doi.org/10.1249/01.MSS.0000074465.13621.37), MSSE.
- Williams 2017 — [Better way to determine the acute:chronic workload ratio?](https://doi.org/10.1136/bjsports-2016-096589), BJSM.
- Hellard 2006 — [Assessing the limitations of the Banister model in monitoring training](https://doi.org/10.1080/02640410500244697), J Sports Sci 24:509–520.
- Imbach 2022 — [The use of fitness-fatigue models for sport performance modelling](https://doi.org/10.1186/s40798-022-00426-x), Sports Med Open.
- Lolli 2019 — [Mathematical coupling causes spurious correlation within the ACWR](https://doi.org/10.1136/bjsports-2017-098110), BJSM.
- Impellizzeri 2019 — [Internal and external training load: 15 years on](https://doi.org/10.1123/ijspp.2018-0935), IJSPP.
- Impellizzeri 2020 — [Acute:chronic workload ratio: conceptual issues and fundamental pitfalls](https://doi.org/10.1123/ijspp.2019-0864), IJSPP 15:907–913.
- Marchal 2025 — [Statistical flaws of the fitness-fatigue sports performance prediction model](https://doi.org/10.1038/s41598-025-88153-7), Sci Rep 15.
- Petersen 2007 — [Muscle mechanical characteristics in fatigue and recovery from a marathon](https://doi.org/10.1007/s00421-007-0504-x), Eur J Appl Physiol.
- Fazackerley 2019 — [The effect of an ultra-endurance running race on HRV](https://pubmed.ncbi.nlm.nih.gov/31321510/), Eur J Appl Physiol 119:2001–2009.
- Hoffman 2017 — [Determinants of recovery from a 161-km ultramarathon](https://doi.org/10.1080/02640414.2016.1183808), J Sports Sci.
- Vesterinen 2014 — [Heart rate–running speed index](https://doi.org/10.1519/JSC.0000000000000349), J Strength Cond Res.

Ces sources motivent les règles. Elles ne valident ni les seuils (H), ni l'indice nocturne, ni
leur combinaison propre à PaceForge. Les tests vérifient la cohérence logicielle, les transitions,
l'absence de fuite temporelle et la séparation des sources.
