# Forces et faiblesses (Santé › Forme)

> Retiré de la page Santé le 18 déc. 2026 (propriétaire : « Force est pas terrible retire »). Le calcul (`app/services/athlete_profile.py`) et ses tests restent ; plus aucune page ne l’affiche.

Demandé par le propriétaire le 17 décembre 2026 : « mettre une matrice pour analyser les forces et faiblesses dans
son sport ? Base toi toujours sur la science ». Un panneau de la page Santé (`#forces-faiblesses`, « Force faiblesse est une matrice dans santé », 18 déc. 2026),
jamais sur la page d’un suiveur ; `/sante/profil` y renvoie. Code : `app/services/athlete_profile.py`,
`app/templates/partials/profil_matrix.html`.
Course à pied seulement dans cette première version (le vélo : à faire, voir plus bas).

## Le principe

La performance d’endurance tient à un plafond (V̇O2max), à la part de ce plafond tenue longtemps (le seuil) et à
l’économie de course ([Joyner et Coyle 2008](https://pubmed.ncbi.nlm.nih.gov/17901124/)), et à la façon dont ces
qualités résistent à des heures d’effort, la « durabilité »
([Maunder 2021](https://www.pubmed.gov/33886100/) ; [Jones 2024](https://pubmed.ncbi.nlm.nih.gov/37606604/)).

PaceForge ne lit que ce que les sorties permettent de mesurer. Chaque qualité est placée face à **un repère publié,
le même pour tous**, en disant la population du repère. Sans les données qu’il faut, la qualité va dans « Pas encore
mesuré » avec ce qui manque : **jamais d’estimation par défaut**. V̇O2max et économie ne se mesurent qu’en
laboratoire : elles ne sont pas notées (une V̇O2max estimée par la montre n’est pas une mesure).

La matrice : trois colonnes, **Forces**, **Dans la moyenne**, **À travailler**, puis **Pas encore mesuré**. Chaque
qualité a sa valeur et son (i) avec le repère.

## Les qualités

| Qualité | Mesure | Force | Faiblesse | Source |
|---|---|---|---|---|
| **Repère : vitesse critique** | La vitesse critique de Coaching (`coaching_pace`), 16 semaines | — (non notée) | — | [Smyth et Muniz-Pumares 2020](https://pmc.ncbi.nlm.nih.gov/articles/PMC7664951) donnent 3,83 ± 0,54 m/s (hommes) et 3,29 ± 0,47 m/s (femmes) : des repères par sexe ; elle reste l’ancre de la page, non notée. |
| **Vitesse au-dessus du seuil** | D′ de la même droite (m) | D′ > 170 m (hommes), > 185 m (femmes) | D′ < 96 m (hommes), < 103 m (femmes) | Même étude, marathoniens amateurs : 133 ± 37 m (hommes), 144 ± 41 m (femmes). (H) Force au-dessus de « moyenne + 1 écart-type » de son sexe (Réglages › Profil), faiblesse sous « moyenne − 1 écart-type ». Sexe non précisé : force au-dessus des deux (185 m), faiblesse sous les deux (96 m). **D′ tiré de l’entraînement est peu fiable** (CV 14,6 % contre 0,7 % pour la vitesse critique, selon les auteurs, qui notent aussi qu’il pèse peu sur un marathon) : le (i) le dit. |
| **Endurance sur la durée** | Dérive FC/allure des sorties longues : (FC ÷ vitesse) du dernier tiers ÷ celle du premier tiers, sur les km plats (± 2 %), les 10 premières minutes exclues ; médiane des 5 plus récentes | < 1,025 | ≥ 1,10 | [Smyth 2022](https://pmc.ncbi.nlm.nih.gov/articles/PMC9388405/), 82 303 marathons : ratio %FCmax ÷ %VC des km 35–40 sur celui des km 5–10 (les constantes s’annulent : c’est le même ratio que FC ÷ vitesse). 1,025 = leur seuil d’apparition du décrochage ; le tiers sous 1,10 courait plus vite (88 % de la VC contre 82 % pour ≥ 1,20). |
| **Régularité** | Le niveau de Coaching (`coaching_plan.read_level`, 12 semaines), sur le même historique : course, trail, tapis, et les séances cochées « Fait » sans sortie (`coaching.history`) | « Entraîné » | « Débutant » | Les sources du niveau : docs/coaching.md › « Le niveau, lu dans l’historique » (Videbæk 2015, Kemler 2018…). |
| **Seuils au lactate** | Le dernier test de course (Santé › Tests lactate) | — | — | Montrés, jamais notés : S1 et S2 sont calculés et affichés par le panneau « Seuils lactate » (docs/lactate-seuils.md) ; aucun repère publié ne les classe. |

### Les choix de PaceForge (H)

- Sortie longue : **90 min** ou plus de temps en mouvement, en extérieur, pas chaude (25 °C ressentis ou plus :
  `sante_training.is_hot` ; la chaleur élève la FC à allure égale, Racinais 2015), dans les **16 semaines** (la
  fenêtre de la vitesse critique). Au moins **3** sorties lisibles, les **5** plus récentes.
- Chaque tiers doit compter **2 km** de km plats ; un km de moins de 500 m (le dernier) est ignoré.
- **Transposition** : les seuils de Smyth 2022 viennent du marathon, couru à 82–88 % de la VC. Une sortie longue
  facile dérive en général moins : la lecture « force » est donc plus facile à obtenir qu’en course. C’est dit ici,
  pas à l’écran (« supprime le max de texte »).
- Les qualités se lisent indépendamment : aucune note globale, aucun classement entre athlètes.

## Pas fait

- **Vélo** : puissance critique et W′ depuis les courbes de puissance (`power_calculator.mean_max_power`) ; il faut
  d’abord des repères publiés pour des cyclistes amateurs.
- **Sexe** dans Réglages : il permettrait de placer la vitesse critique face aux repères de Smyth et Muniz-Pumares 2020.
- **Conseils par faiblesse** : seulement là où un essai les soutient ; Smyth 2022 note qu’on ne sait pas encore si la
  durabilité s’entraîne.
