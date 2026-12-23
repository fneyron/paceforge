# Tests musculaires (Santé › Tests musculaires)

Demandé par le propriétaire le 18 déc. 2026 (« Et il y a un protocole pour calculer les faiblesses musculaires ? »,
puis « Ça peut être pas mal »), avec la règle permanente « Base toi toujours sur la science ».

Page `/sante/muscles` (lien sous « Seuils lactate » dans Santé). L'athlète saisit ses résultats ; rien n'est estimé,
aucun score, aucun risque de blessure. Code : `app/services/muscles.py`, `app/routers/muscles.py`, table `muscle_tests`
(données de santé : consentement, effacement au retrait, export `tests_musculaires.json`).

## Les tests et leurs repères

| Test | Protocole | Repère | Source |
|---|---|---|---|
| Mollets | Montées sur pointe d'un pied, genou tendu, 30 par minute (métronome à 60), jusqu'à ne plus tenir le rythme ou la hauteur | Adultes : médiane 25 (hommes 26, femmes 24), intervalle de référence 95 % 13–50 ; erreur de mesure d'environ 6 répétitions | Hébert-Losier et al. 2017 (protocole) ; Sleeswijk Visser et al. 2025, Braz J Phys Ther 29:101188, 495 adultes (normes) ; Hébert-Losier et al. 2024 (≈ 6 rép.) |
| Ischio-jambiers | Pont sur une jambe, talon sur un support de 60 cm, genou à ~20°, bras croisés, jusqu'à la perte de forme | < 20 faible, ~25 moyen, > 30 bon (repères de Hallet cités par Freckleton, non validés comme seuil) ; blessés droits ensuite : 20,3 ± 6,8 contre 26,0 ± 10,5 | Freckleton, Cook, Pizzari 2014, BJSM 48:713 |
| Puissance | Saut sur une jambe en distance, réception stable, meilleur de 3 | Pas de norme absolue : comparaison des deux jambes | Noyes et al. 1991, Am J Sports Med |
| Gainage latéral | Planche latérale tenue | Droite/gauche à 0,05 près de 1 | McGill, Childs, Liebenson 1999, Arch Phys Med Rehabil 80:941 |
| Dos | Extension (Biering-Sørensen) tenue | Ratios ci-dessous | McGill 1999 |
| Abdominaux | Flexion du tronc tenue à 60° | Flexion / extension < 1,0 ; chaque planche / extension < 0,75 | McGill 1999 |

Dans le formulaire, chaque test porte son dessin en deux poses (écrit par `scripts/muscle_figures.py`), une phrase et ses étapes (« Comment
faire »), à côté de ses champs (propriétaire, 23 déc. 2026 : « c'est pas clair les explications »). Les textes sont
dans `TESTS` (`goal`, `steps`, `count`).

## Règles de lecture

- Écart entre côtés = (fort − faible) / fort. Signalé au-delà de 10 % pour les jambes (indice de symétrie de 90 %
  des critères de reprise du sport) et de 5 % pour la planche latérale (McGill).
- « Sous le repère » : un côté sous 13 répétitions (mollets, 2,5e percentile) ou sous 20 (pont).
- Les ratios de McGill viennent de personnes sans mal de dos ; ils décrivent un équilibre, pas une performance.
- La séance précédente est dessinée (trait fin) pour suivre les progrès.
- Limite dite sur la page : ces tests repèrent des écarts et suivent les progrès, mais prédisent mal les blessures à eux seuls.

Laissé de côté : le squat sur une jambe filmé (Crossley 2011), dont la cotation demande un œil entraîné et n'a pas
de version d'auto-évaluation validée.
