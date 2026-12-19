# Tests de seuil au lactate

Repris le **17 décembre 2026** à la demande du propriétaire (« On peut rajouter les test de seuil avec lactate ? …
Base toi toujours sur la science »). La saisie des tests existait depuis octobre (mise de côté le 12 octobre 2026,
voir [sante-evidence-2026-10.md](sante-evidence-2026-10.md)) ; s’ajoutent le calcul de deux seuils, le protocole
conseillé et l’accès depuis Santé (panneau « Seuils lactate », page de l’athlète seulement, jamais celle d’un suiveur).

**Déplacé le 19 décembre 2026** (« Pour les test dans seuils lactate met ailleurs améliore » ; choix « Une page
Tests, depuis Coaching ») : les tests de seuil et les tests musculaires sont sur **Coaching › Mes tests**
(`/coaching/tests`, `routers/tests_hub.py`). Chaque carte : le dernier résultat et sa date ; pour le lactate, les
seuils des tests comparables (`compatible` : même sport, lecteur, protocole et durées de palier, car le seuil
dépend du protocole, Jamnick 2018) et l’écart de S2 avec le précédent (`history`). Santé ne garde que les seuils
du dernier test, et seulement s’il en a ; son titre mène à Mes tests.

Code : `app/services/lactate.py` (`thresholds`). (H) marque un choix de PaceForge qu’aucune étude ne fixe.

## Ce qui est calculé

| Seuil | Méthode | Pourquoi celle-ci |
| --- | --- | --- |
| S1, premier seuil | **Log-log** (Beaver 1985) : deux droites ajustées sur log(lactate) en fonction de log(intensité), qui partagent le palier de coupure, trois paliers au moins chacune (une droite par deux points n’a pas de résidu et gagnerait toujours ; comme le paquet lactater) ; la coupure de plus faible somme des carrés résiduels ; le seuil est leur intersection, aucun si elle tombe hors des paliers. | Le premier seuil délimite les domaines modéré et lourd ; c’est l’un des rares repères que la revue de Jamnick 2020 juge soutenu par des données. Le log-log est la méthode d’origine de ce seuil et le point de départ de la méthode retenue pour S2. |
| S2, second seuil | **Log-Poly-ModDmax** (Jamnick 2018) : polynôme de degré 3 ajusté aux paliers ; corde du polynôme au S1 jusqu’au dernier palier ; le seuil est le point du polynôme le plus éloigné sous la corde (le ModDmax de Bishop 1998, départ au S1 log-log). | Comparée à l’état stable maximal de lactate (MLSS) mesuré par des efforts de 30 min, parmi 56 combinaisons méthode × durée de palier, c’est la plus proche : 265 ± 42 W contre 264 ± 39 W, écart moyen 1,1 W, ICC 0,96, avec des paliers de 4 min (17 cyclistes entraînés). |

Le point le plus éloigné de la corde en distance l’est aussi en hauteur : l’intensité trouvée ne dépend pas des
unités (km/h ou W). L’allure affichée en course est convertie depuis la vitesse. La FC au seuil est interpolée
linéairement entre les paliers qui en ont une. Vérifié contre `numpy.polyfit` sur un test type (test_lactate : 12,09 et 14,25 km/h).

**Pas de seuil fixe à 2 ou 4 mmol/L** : la concentration au MLSS varie d’un athlète à l’autre, et Jamnick 2018 montre
que la concentration fixe qui s’en approche dépend de la durée des paliers (2,5 mmol/L avec 4 min, 3,0 avec 7 à 10 min).

## Quand rien n’est calculé

- Moins de **5 paliers d’effort** (H : un polynôme de degré 3 a 4 coefficients, un point de plus).
- Un palier sans durée, ou de **moins de 3 min** : les méthodes ont été validées sur des paliers de 3 à 10 min, et
  les seuils baissent quand les paliers s’allongent (Dmax : 30 W d’écart entre 3 et 10 min, Jamnick 2018).
- Des paliers qui ne montent pas en intensité dans l’ordre saisi.
- Un lactate qui monte de moins de 1 mmol/L sur le test (H), ou une courbe sans point sous la corde.

La raison est affichée à la place des seuils.

## Limites affichées

- La validation de Log-Poly-ModDmax est faite à vélo ; en course, aucune étude de même ampleur ne l’a comparée au MLSS.
  Les méthodes ne sont pas interchangeables (Carter & Newhouse 2019 : aucune paire de six méthodes n’était en accord
  chez des skieurs de fond).
- Le seuil dépend du protocole : seuls des tests au même protocole, au même lecteur et au même moment de prélèvement
  se comparent (la comparaison existante l’exige déjà).
- Glycogène, alimentation et conditions modifient le lactate mesuré (Benítez-Muñoz 2025).
- Les seuils ne modifient ni la récupération ni les allures du plan d’entraînement (celles-ci viennent de la vitesse
  critique, docs/coaching.md).

## Protocole conseillé (page du test)

Mêmes conditions à chaque test ; 10 min d’échauffement facile ; **paliers de 4 min** (Jamnick 2018) ; en course sur
tapis à **1 % de pente** (Jones & Doust 1996 : le coût énergétique de la course dehors) et **+1 km/h** par palier
(le protocole de Fernandes 2016 et, en 3 min, de Carter & Newhouse 2019) ; à vélo des hausses égales ; 6 à 9 paliers
(H) ; prélèvement à la fin de chaque palier, toujours au même site ; arrêt quand le lactate dépasse nettement
4 mmol/L ou à l’épuisement (Carter & Newhouse 2019 arrêtaient à 6 mmol/L).

## Références

- Beaver W. L., Wasserman K., Whipp B. J. (1985). Improved detection of lactate threshold during exercise using a
  log-log transformation. *J Appl Physiol*, 59(6), 1936–1940. doi:10.1152/jappl.1985.59.6.1936.
- Bishop D., Jenkins D. G., Mackinnon L. T. (1998). The relationship between plasma lactate parameters, Wpeak and
  1-h cycling performance in women. *Med Sci Sports Exerc*, 30(8), 1270–1275.
- Jamnick N. A., Botella J., Pyne D. B., Bishop D. J. (2018). Manipulating graded exercise test variables affects the
  validity of the lactate threshold and V̇O2peak. *PLoS One*, 13(7), e0199794.
  [PMC6066218](https://pmc.ncbi.nlm.nih.gov/articles/PMC6066218/). 17 cyclistes entraînés.
- Jamnick N. A., Pettitt R. W., Granata C., Pyne D. B., Bishop D. J. (2020). An examination and critique of current
  methods to determine exercise intensity. *Sports Med*, 50(10), 1729–1756. doi:10.1007/s40279-020-01322-8.
- Faude O., Kindermann W., Meyer T. (2009). Lactate threshold concepts: how valid are they? *Sports Med*, 39(6),
  469–490. doi:10.2165/00007256-200939060-00003.
- Carter S. L., Newhouse I. (2019). Agreement among six methods of predicting the anaerobic lactate threshold in
  elite cross-country skiers. *Int J Exerc Sci*, 12(2), 155–172. [PMC6355128](https://pmc.ncbi.nlm.nih.gov/articles/PMC6355128).
- Fernandes T. L. et al. (2016). Post-analysis methods for lactate threshold depend on training intensity and aerobic
  capacity in runners. *São Paulo Med J*, 134(3), 193–198. doi:10.1590/1516-3180.2014.8921512.
- Jones A. M., Doust J. H. (1996). A 1% treadmill grade most accurately reflects the energetic cost of outdoor running.
  *J Sports Sci*, 14(4), 321–327. doi:10.1080/02640419608727717.
- Benítez-Muñoz J. A. et al. (2025). Factors influencing blood lactate concentration during exercise. *Acta Physiol*.
  doi:10.1111/apha.70131.
