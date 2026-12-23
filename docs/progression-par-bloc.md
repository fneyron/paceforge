# Progression par bloc (Santé)

Demandé par le propriétaire le 21 décembre 2026 (« Oui vas y »), deuxième piste de l’inventaire scientifique : après
chaque bloc du plan, mesurer si l’athlète a progressé et adapter la suite, **sans rien lui demander**. Code :
`app/services/block_response.py` (mesure et verdict), `coaching_plan.DOSE_*`, `may_add`, `doses_at`, `blocks` (ce que
le plan en fait), carte `#progression-blocs` de `partials/sante_page.html` (Santé › Entraînement, sous
« FC en footing » ; sous le calendrier de Coaching jusqu’au 22 déc. 2026, déplacée sur une remarque du propriétaire), sur la page de l’athlète seulement (une
fréquence cardiaque : jamais chez un suiveur).

## Les études

- [Montero et Lundby 2017](https://doi.org/10.1113/JP273480) (J Physiol, 78 jeunes hommes non entraînés, vélo) : après
  6 semaines, 69 %, 40 % et 29 % ne répondent pas à 1, 2 et 3 séances d’une heure par semaine, aucun à 4 ou 5. Avec
  2 séances de plus par semaine pendant 6 semaines, **tous** répondent. « Ne pas répondre » y est défini comme un
  changement **dans ± 1 erreur type** de la mesure.
- [Gaskill 1999](https://doi.org/10.1097/00005768-199908000-00020) (skieurs de fond) : ceux qui n’avaient pas répondu à
  un entraînement de volume progressent l’année suivante avec plus d’intensité, à volume proche. Lu par son résumé.
- [Vesterinen 2014](https://doi.org/10.1519/JSC.0000000000000349) (coureurs amateurs, 28 semaines) : un indice FC/vitesse
  tiré de **toutes les sorties à allure constante** évolue avec la vitesse maximale de course (r = 0,43 à 0,61). Texte
  intégral non accessible : lu par ce qu’en dit la même équipe ensuite.
- [Buchheit 2014](https://doi.org/10.3389/fphys.2014.00073) (revue) : la FC à un effort sous-maximal a une erreur type
  d’environ **3 %**, le plus petit changement utile est d’environ **1 %** ; une baisse dit en général une meilleure
  forme aérobie, **une hausse ne dit rien de sûr** ; répéter la mesure réduit l’erreur par √n.

## La mesure

1. **Les footings comparables** : dehors, 25 min ou plus, sous 25 °C ressentis, FC moyenne à 82 % de la référence au
   plus, à allure constante, ni course ni séance. Lus km par km après 10 min, entre −5 % et +5 % de pente, chaque km
   ramené au plat (Minetti 2002).
2. **À la même allure** : une pente FC/vitesse sur 12 mois (Theil–Sen) ramène chaque footing à l’allure médiane de
   l’athlète.
3. **Un bloc** = la moyenne de ses footings (4 semaines du plan, la légère comprise), comparée aux 4 semaines d’avant.
4. **L’erreur** de la différence : la dispersion des footings de l’athlète, jamais moins de 3 %, × √(1/n₁ + 1/n₂).

| Verdict | Règle | Le plan |
|---|---|---|
| Progrès | Baisse de plus d’une erreur, et d’au moins 1 % | Continue comme prévu |
| Stable | Dans ± 1 erreur, et l’erreur est de 2 % au plus | Un cran de plus, si le bloc a été suivi (80 % du temps prévu), sans signe de fatigue |
| Hausse | Hausse de plus d’une erreur | N’ajoute rien (Buchheit 2014) |
| Pas clair | Moins de 4 footings d’un côté, ou une erreur de plus de 2 % | Ne change pas |

**Un cran** : plafond de volume +10 %, et une répétition de plus dans les séances de qualité du plan. Deux crans au plus.
Ce qui ne bouge jamais : +10 % par semaine, la règle « une séance » (Frandsen 2025), 20 % d’efforts durs au plus, le pic
choisi par l’athlète, sa séance fixe. Jamais de cran pour « Garder la forme », un débutant, un plan d’avant les profils,
à partir de l’affûtage, ni après une semaine de récupération de course.

Le verdict est lu une fois, la semaine qui suit le bloc, et gardé (`coaching_plans.block_responses` : le verdict, jamais
une FC). Les blocs finis avant la mise en ligne se voient sur la carte mais ne changent pas le plan.

## Les choix de PaceForge (H), sans étude derrière

| Constante | Valeur | Raison |
|---|---|---|
| Durée du bloc | 4 semaines | Celle du plan. Montero mesure après 6 semaines : 4, c’est court, d’où la prudence sur « stable ». |
| Footings par bloc | 4 au moins | En dessous, la moyenne ne tient pas. |
| Erreur maximale pour dire « stable » | 2 % | Deux fois le plus petit changement utile : au-delà, « rien n’a changé » et « on n’a rien vu » se confondent. |
| Allure constante | km dans 10 % (coefficient de variation) | Vesterinen demande une allure constante, sans chiffre. |
| Allure proche | à 20 % de l’allure de référence | Au-delà, c’est la pente qui parle, pas le footing. |
| Pente | km de −5 % à +5 % | Comme « Fin de sortie longue ». |
| Un cran | +10 % de plafond, +1 répétition | Montero ajoute deux heures par semaine à des non-entraînés : trop pour un coureur qui s’entraîne déjà. |
| Deux crans au plus | 2 | Aucune étude. |

## Limites, dites ici

- Avec 10 footings par bloc et 3 % d’erreur, l’erreur de la différence est de 1,3 % (environ 2 bpm) : par construction,
  un athlète qui n’a pas changé est lu « progrès » environ une fois sur six, et autant « hausse ».
- Montero porte sur des hommes jeunes non entraînés, à vélo. Le principe est repris, pas la dose.
- La forme de la mesure est aérobie : un bloc peut améliorer la vitesse ou la force en côte sans la bouger.
- La chaleur de saison sous 25 °C, le sommeil, un capteur optique qui décroche font aussi bouger la FC.
- Vélo : pas de verdict (il faudrait la puissance).
