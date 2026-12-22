# Réserve au-dessus de la vitesse critique (Santé › Forme)

Demande du propriétaire, 22 décembre 2026 (« Oui vas y »), après l'inventaire scientifique : les fonctions qui
marchent toutes seules, sans rien demander à l'athlète. Code : `app/services/d_prime.py`.

## Le principe

Au-dessus de sa vitesse critique (CS), un coureur dépense une distance limitée, D′ ; en dessous, elle se
reconstitue (Jones & Vanhatalo 2017). Le modèle différentiel de Skiba et al. (2015) suit ce solde pendant une
séance :

- au-dessus de CS, D′ baisse de la distance courue au-delà de CS : (v − CS) × dt ;
- en dessous, il remonte vers D′₀ : D′ = D′₀ − (D′₀ − D′) × exp(−(CS − v) × dt / D′₀).

En course à pied sur le terrain, ce modèle a prédit le temps d'épuisement d'un test intermittent (30-15 IFT) aussi
bien qu'un modèle ajusté à la course (938 ± 84 s prédits contre 968 ± 117 s mesurés), alors que le modèle intégral
plus ancien le sous-estimait (Vassallo et al. 2020). CS et D′₀ sont ceux de l'athlète, le jour de la séance
(`coaching_pace`, Smyth & Muniz-Pumares 2020).

## Ce qui est montré

La dernière sortie dure des 14 jours : celle où le solde est descendu sous 60 % de D′₀. La carte dit le point le
plus bas, le nombre d'efforts (une baisse de 20 points depuis le dernier sommet), la courbe minute par minute et une
phrase :

| Point le plus bas | Phrase |
|---|---|
| Sous 0 % | La réserve est passée sous zéro : l'athlète a couru plus vite que sa CS actuelle ne le permet ; elle a sans doute progressé depuis son estimation (qui lit les 16 semaines d'avant). |
| 0 à 10 % | Réserve vidée presque entièrement : un effort au maximum de ce que le modèle prévoit. |
| Au-dessus | Ce qui restait au plus bas. |

Un solde négatif n'est jamais ramené à zéro : c'est le signal même du modèle que l'estimation est dépassée.

## Les choix de PaceForge (H)

- Vitesse lue sur 10 s du flux de distance (bruit du GPS ; les études lisent un GPS à 10 Hz ou un capteur de
  puissance). Un pas plus rapide que 10,5 m/s : la sortie est écartée (saut de GPS).
- Un trou de plus de 30 s dans le flux (pause, feu rouge, signal perdu) compte comme du repos : D′ remonte.
- Seulement les sorties plates (10 m de D+ par km au plus), dehors, de 2 km ou plus : sans correction de pente, une
  côte serait sous-comptée.
- « Sortie dure » : sous 60 % de D′₀. Un effort : −20 points depuis le dernier sommet, fini quand le solde remonte
  de 10 points.

## Limites

Le modèle a été validé sur des tests en laboratoire ou sur piste, pas sur des fractionnés libres d'amateurs ; la CS
estimée depuis l'entraînement a sa propre erreur (environ 8 % sur le marathon chez Smyth & Muniz-Pumares 2020). La
courbe est une estimation, pas une mesure.

## Sources

- Skiba P. F., Fulford J., Clarke D. C., Vanhatalo A., Jones A. M. (2015). Intramuscular determinants of the
  ability to recover work capacity above critical power. *European Journal of Applied Physiology*, 115(4), 703–713.
  [10.1007/s00421-014-3050-3](https://doi.org/10.1007/s00421-014-3050-3).
- Vassallo C., Gray A., Cummins C., Murphy A., Waldron M. (2020). Exercise tolerance during flat over-ground
  intermittent running: modelling the expenditure and reconstitution kinetics of work done above critical power.
  *European Journal of Applied Physiology*, 120(1), 219–230.
  [PMC6969867](https://pmc.ncbi.nlm.nih.gov/articles/PMC6969867).
- Jones A. M., Vanhatalo A. (2017). The « critical power » concept: applications to sports performance with a
  focus on intermittent high-intensity exercise. *Sports Medicine*, 47(Suppl 1), 65–78.
  [10.1007/s40279-017-0688-0](https://doi.org/10.1007/s40279-017-0688-0).
- Smyth B., Muniz-Pumares D. (2020). Calculation of critical speed from raw training data in recreational marathon
  runners. *Medicine & Science in Sports & Exercise*, 52(12), 2637–2645.
  [PMC7664951](https://pmc.ncbi.nlm.nih.gov/articles/PMC7664951).
