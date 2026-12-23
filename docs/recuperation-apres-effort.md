# Après l’effort (Santé › Récupération)

Demandé par le propriétaire le 21 décembre 2026 (« Oui vas y »), troisième piste de l’inventaire scientifique : un
modèle de fatigue **ajusté à chacun**, sans rien demander à l’athlète. Code : `app/services/fatigue_decay.py`, carte
`#apres-effort` de `partials/sante_page.html`, sur la page de l’athlète seulement.

## Ce que disent les études

- Le modèle forme-fatigue classique a deux composantes (forme, fatigue) et cinq réglages. Ajusté à une personne, il
  n’est **pas identifiable** : intervalles larges et réglages corrélés chez neuf nageurs
  ([Hellard 2006](https://doi.org/10.1080/02640410500244697)) ; mal conditionné, et la composante « fatigue »
  n’améliore pas la prédiction (p > 0,40), sur deux jeux de données
  ([Marchal 2025](https://doi.org/10.1038/s41598-025-88153-7)). Lus par leurs résumés.
- Un modèle individuel se juge sur des données qu’il n’a **pas vues**
  ([Imbach 2022](https://doi.org/10.1186/s40798-022-00426-x)).
- La même décroissance, ajustée sur la **VFC** plutôt que sur des performances : huit rugbymen à 7, réglée sur
  4 semaines et vérifiée sur les 4 suivantes, valable chez 7 sur 8 avec la charge ressentie
  ([Williams 2018](https://pmc.ncbi.nlm.nih.gov/articles/PMC6090397/)). Huit personnes : une piste, pas une preuve.

D’où le choix : ne pas livrer le modèle à deux composantes, mais **une seule décroissance**, sur une mesure qui existe
chaque nuit.

## Le calcul

1. **La charge du jour** : celle de toutes les vues (`sante_load`, docs/sante-estimates.md).
2. **La VFC de chaque nuit**, en logarithme, sur une seule montre ; les nuits en altitude, avec un changement de fuseau
   ou en alerte sont écartées.
3. VFC et charge décroissante sont chacune lues contre leurs **60 jours d’avant** : ni la saison ni la forme n’y
   entrent.
4. Une constante de temps parmi 14 (1 à 21 jours) et un gain, qui ne peut que faire baisser la VFC.
5. **Affiché seulement si** le calcul, réglé sur le passé, prédit mieux les nuits suivantes que « aucun lien » (4 étapes
   sur la seconde moitié) ; s’il fait mieux que la même charge décalée dans le temps, 95 fois sur 100 ; et si l’intervalle
   à 95 % de la constante tient dans un facteur 6.
6. Le chiffre : les jours pour effacer 80 % d’une charge (1,6 × la constante), avec son intervalle.

## Ce que valent ces règles, sur des athlètes simulés

Nuits simulées (15 % manquantes, 0,3 de corrélation d’une nuit à l’autre, dérive saisonnière), code de production :

| Athlète simulé | 230 nuits d’historique | 365 |
|---|---|---|
| Aucun lien entre charge et VFC (400 essais) | affiché 0,3 % du temps | 0,3 % |
| Lien fort (20 % de la variance), 3 jours | affiché 49 % | 87 %, médiane 3 jours |
| Lien moyen (10 %), 3 jours | — | 50 %, médiane 2,5 jours |
| Lien fort, 10 jours | — | 47 %, médiane 7 jours |

La carte se tait donc souvent, et se trompe rarement. Un délai long est lu **trop court** (7 pour 10), et son
intervalle ne contient alors le vrai que 8 fois sur 10.

## Les choix de PaceForge (H), sans étude derrière

| Constante | Valeur |
|---|---|
| Historique | 12 mois, 180 nuits comparées au moins (194 avec celles de la première référence) |
| Référence | 60 jours, 14 nuits au moins |
| Constantes essayées | 1 à 21 jours |
| Intervalle | Facteur 6 au plus |
| « Effacée » | 80 % |

## Ce que ça ne fait pas

- Ça ne change **ni l’indice ni le plan** : Coaching lit déjà les nuits elles-mêmes ; y ajouter cette charge compterait
  deux fois la même séance (docs/recovery-cumulative.md).
- La VFC ne dit rien des muscles ni des tendons : la carte n’est pas un feu vert.
- L’effet est supposé proportionnel à la charge ; alcool, stress et maladie sans alerte restent dans le bruit.
- Les constantes conventionnelles de 7 et 42 jours des courbes de charge ne changent pas.
