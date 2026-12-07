# Réévaluation du modèle

Statut : **rejected**. Paramètres publiés : **non**.

Erreur relative moyenne aux points de passage (|ln(prévu / réel)|) : 4.51 → 4.57 %, écart +0.053 [-0.064 ; +0.144] (intervalle à 95 %, rééchantillonnage des 6 événements de validation). Adoption seulement si la borne haute est sous 0 et qu'aucune bande de distance ne se dégrade de plus de 2 %.

En minutes (indicatif) : 18.93 → 19.35 min.

Validation : 54 courses, 15494 arrivants, événements séparés de l'entraînement.

Les temps sont comparés à durée finale connue, arrêts retirés lorsque disponibles : cette mesure valide la répartition des temps sur le parcours.

Temps final (indice UTMB, un événement laissé de côté à la fois, 51352 arrivants) : erreur moyenne 10.4 %, 59.7 % entre Optimiste et Sécurité (cible 60 %).

Par niveau (indice UTMB) : index 0-550 : erreur 10.6 %, exposant 1.28 [1.245 ; 1.314] ; index 550-650 : erreur 9.7 %, exposant 1.323 [1.261 ; 1.384] ; index 650-750 : erreur 10.1 %, exposant 1.32 [1.275 ; 1.366] ; index 750+ : erreur 11.1 %, exposant 1.267 [1.245 ; 1.289] (loi de l'app : 1.28).

Le candidat doit encore être vérifié avec le code de production (validate_app.py), puis sur les événements mis de côté (lockbox.py, une fois par version) avant adoption.

- OK — separate_events: At least 8 training events and 4 separate validation events
- OK — validation_size: At least 20 held-out races and 1,000 finishers
- ÉCHEC — primary_improvement: Mean |ln(predicted / actual)| at the checkpoints: the event-bootstrap 95 % CI of candidate - current lies below 0
- OK — by_band_coverage: All four distance bands
- OK — by_band:60-100 km: No distance band worse by more than 2 % (relative) on the primary metric
- ÉCHEC — by_band:140-180 km: No distance band worse by more than 2 % (relative) on the primary metric
- OK — by_band:40-60 km: No distance band worse by more than 2 % (relative) on the primary metric
- ÉCHEC — by_band:100-140 km: No distance band worse by more than 2 % (relative) on the primary metric
- OK — race_coverage: Every held-out race must have a comparison

Indicateurs (sans veto) :

- minutes: Mean |gap| at the checkpoints: 18.93 -> 19.35 min
- races_improved: 48% of the held-out races improve
- races_worse: Races worse by more than 1 minute and 5 %: utmb/chiangmai_2024/100M, utmb/chiangmai_2025/CHD160, utmb/transjeju_2024/100k, utmb/transjeju_2025/100k, utmb/transjeju_2026/100k, utmb/transjeju_2026/100m, utmb/utmb_2022/utmb, utmb/utmb_2023/utmb, utmb/utmb_2024/ccc, utmb/utmb_2024/utmb, utmb/utmb_2025/utmb, utmb/utmb_2026/tds
- guard:utmb/transjeju_2025/100m: Finishers 16-21 h: 8.00 -> 8.70 min
- guard:utmb/transjeju_2026/100m: Finishers 16-21 h: 9.90 -> 10.90 min
- livetrail: LiveTrail (596 courses): 18.64 -> 19.01 min
- level: Finish time (UTMB index, leave-one-event-out): MAE 10.4 %, inside Optimiste-Sécurité 59.7 % (target 60 %)
