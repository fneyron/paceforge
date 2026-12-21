# Fin de sortie longue (Santé › Forme)

Demandé par le propriétaire le 21 décembre 2026 (« Vas y »), première des pistes nouvelles de l’inventaire scientifique :
suivre la vitesse tenue au seuil en fin de sortie longue, **sans rien demander à l’athlète** (pas de questionnaire),
uniquement avec ce que la montre envoie déjà. Code : `app/services/late_speed.py`, carte `#fin-sortie-longue` de
`partials/sante_page.html`, sous « Forme de coureur », sur la page de l’athlète seulement (jamais celle d’un suiveur).

## Pourquoi pas la dérive de la FC

PaceForge calcule déjà la dérive FC/allure des sorties longues (`athlete_profile.decoupling`, Smyth 2022). Mais :

- [Hunter et Muniz-Pumares 2025](https://pmc.ncbi.nlm.nih.gov/articles/PMC12547624/) (Eur J Sport Sci, 18 marathoniens
  amateurs, 3 h 17 en moyenne) : après 90 min à la vitesse du seuil lactique, cette vitesse baisse de **5,5 %**
  (12,8 → 12,1 km/h) ; **plus la baisse est faible, plus le marathon est rapide (r = 0,68)**. La dérive FC/vitesse
  mesurée pendant leur marathon ne prédisait pas le chrono (r = −0,06).
- [Zanini, Folland et Blagrove 2025](https://pmc.ncbi.nlm.nih.gov/articles/PMC12082016) (Scand J Med Sci Sports, 14
  marathoniens sous 3 h) : la vitesse au seuil baisse de **3,6 % après 90 min** et **7,1 % après 120 min**.
- [Hunter et al. 2025](https://repository.londonmet.ac.uk/10267/), revue méthodologique (Exp Physiol) : depuis les
  données d’entraînement, comparer des efforts faits frais à des efforts faits après un travail accumulé ; la FC
  reflète mal le coût métabolique au cours d’un effort prolongé.

## La mesure

Pour chaque sortie longue des 16 semaines :

1. **La référence fraîche** : la vitesse critique du jour de la sortie, celle de Coaching (`coaching_pace`,
   Smyth et Muniz-Pumares 2020).
2. **L’effort tardif** : les **2 km consécutifs** (passages au km) les plus rapides qui commencent **après 90 min** de
   temps en mouvement, à une **FC moyenne de zone Soutenue ou plus** (80 % de la FC de référence, celle des zones).
3. Chaque km est **corrigé de la pente** par le coût énergétique de la course en côte et en descente
   ([Minetti 2002](https://pubmed.ncbi.nlm.nih.gov/12183501/)).
4. **La valeur** : vitesse de l’effort ÷ vitesse critique, en %. Une sortie sans tel effort ne donne rien (jamais
   d’estimation).

La carte montre la dernière valeur, l’allure correspondante, une courbe d’un point par sortie mesurée, et l’évolution :
médiane des 3 dernières mesures contre celle des 3 précédentes.

Sans mesure mais avec une vitesse critique : « Pas encore mesuré : finis une sortie longue de 1 h 30 ou plus par 2 km
soutenus. » Sans vitesse critique (moins de 24 sorties en 16 semaines…), pas de carte, comme « Forme de coureur ».

## Les choix de PaceForge (H), sans étude derrière

| Constante | Valeur | Raison |
|---|---|---|
| Durée avant l’effort | 90 min | La dose des deux études ; seul chiffre sourcé. |
| Sortie longue | 98 min ou plus, dehors, pas chaude (25 °C ressentis) | Laisse 8 min d’effort après 90 min ; la chaleur ralentit un effort dur (Racinais 2015). |
| Longueur de l’effort | 2 km | Environ 8 min près du seuil, comme les efforts « soutenus » de Coaching. |
| « Couru dur » | FC moyenne ≥ 80 % de la référence | Le bas de la zone « Soutenue » des zones de PaceForge, pas un seuil mesuré. La FC sert ici seulement à reconnaître un effort, pas à le mesurer. |
| Pente | km de −5 % à +5 % seulement | Au-delà, marche en montée ou freinage en descente : Minetti mesure le coût, pas l’allure possible. |
| Km sans pente connue (tours COROS) | seulement si la sortie a 10 m de D+ par km au plus | Pas de correction possible sinon. |
| Évolution « stable » | moins de 2 points | Bruit des passages au km (GPS). |

## Limites, dites ici

- Les études mesurent la vitesse au **seuil lactique** en laboratoire après un effort **imposé** ; ici c’est l’effort
  que l’athlète a choisi de faire. Une fin de sortie lente parce qu’il ne voulait pas forcer ne compte pas (FC trop
  basse), mais un effort dur pas à fond sous-estime la vitesse tenue.
- Le ratio n’est pas comparé à un repère publié : aucune étude ne donne de seuil « bon/mauvais » pour une mesure de
  terrain. Seule l’évolution de l’athlète est montrée.
- Trail très vallonné : peu de km entre −5 % et +5 % en fin de sortie, donc peu de mesures.

## Pas fait

- Proposer dans le plan des sorties longues finies par 2 km soutenus, pour avoir une mesure régulière.
- Vélo : la même idée existe en puissance (meilleurs efforts après X kJ), à faire séparément.
