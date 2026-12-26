# Relier Claude à PaceForge (serveur MCP)

Demande du propriétaire, 23 déc. 2026 : « Paceforge prends en charge ? Ça envoie sur la montre ensuite ?? », puis
« Oui construis ».

L’athlète donne à Claude l’adresse `https://paceforge.fr/mcp` (Réglages › Connexions › Claude), se connecte à PaceForge
et autorise. Claude lit alors son plan et y écrit des séances. Une séance écrite ainsi est une séance de l’athlète :
épinglée, jamais réécrite par le plan, envoyée à la montre comme les autres (COROS : le jour même,
`services/coros_watch`).

## Les fichiers

- `app/routers/mcp.py` : `POST /mcp` (JSON-RPC, une réponse JSON par requête, aucune session) et l’OAuth.
- `app/services/mcp_tools.py` : les outils de lecture et d’une séance ; `app/services/mcp_actions.py` : tout le reste. `app/services/mcp_grants.py` : codes et jetons. Table `mcp_grants`.
- `MCP_ENABLED` : éteint par défaut, allumé par `docker-compose.prod.yml`. `false` ferme tout (404), sans effacer les
  liens.

## Les outils

| Outil | Ce qu’il fait |
| --- | --- |
| `get_training_context` | tout ce qu’il faut avant d’écrire une séance, en une réponse (plus bas) |
| `get_training_plan` | course visée, jours disponibles, séances (7 jours passés, 21 à venir par défaut) |
| `list_activities`, `get_activity` | les activités COROS et Polar, une ligne par sortie, leurs tours et leurs kilomètres |
| `get_health`, `get_recovery` | une mesure par jour (avec sa source) et forme du jour, si l’athlète a coché la case à part |
| `get_training_load` | charge des 7 derniers jours contre la semaine habituelle, moyennes de 7 et 42 jours, charge de chaque jour sur 28 jours |
| `get_running_form` | vitesse critique, temps possibles |
| `list_races`, `get_race` | courses, points de passage, prévisions |
| `add_session`, `update_session`, `move_session` | par les fonctions de Coaching (`services/coaching`), mêmes règles et mêmes refus ; intensité et allure comme dans « Modifier » ; `update_session` change aussi le sport (la récup du dimanche faite à vélo) |
| `delete_session` | une séance encore à faire ; celle du plan n’est pas réécrite ce jour-là |
| `write_sessions` | jusqu’à 60 séances en un appel, tout ou rien ; avec une période, elles remplacent ce que le plan y avait encore à faire |
| `change_sessions` | le même changement (supprimer, sport, type, durée, intensité) sur toutes les séances d’une période, d’un jour de la semaine |
| `restore_plan_sessions` | rend une période au plan : ses propres séances reviennent |
| `record_session` | faite, pas faite, ressenti, note |
| `update_plan` | créer ou régler le plan : objectif et course, jours, sortie longue, limite en semaine, volume de départ et de pic, semaines légères |
| `pause_plan`, `resume_plan`, `set_days_off` | pause, jours indisponibles |
| `set_weekly_session`, `add_club_session`, `set_strength`, `set_recovery_adaptation` | séance de chaque semaine, séance club, renforcement, « Adapter à ma forme » |
| `set_training_paces` | l’allure au seuil corrigée jusqu’à une date (plus bas) |
| `create_race`, `update_race` | les courses de « Mes courses », avec ou sans en faire l’objectif du plan |
| `delete_race`, `delete_plan` | seulement avec `confirmed_by_athlete`, après le oui de l’athlète |
| `update_profile`, `record_lactate_test`, `record_muscle_test` | FC maximale, puissance seuil ; poids et tests avec la case santé |
| `sync_watch` | lire COROS tout de suite |

200 changements par heure et par compte (`write_sessions` en compte un), 60 appels par minute, 2 000 par jour.

**Quand la liste d’outils change** : Claude garde la liste lue une fois pour une adresse, parfois après une reconnexion
(anthropics/claude-ai-mcp, tickets 137 et 1182 ; vu chez le propriétaire le 25 déc. 2026, 14 outils au lieu de 34). Remède :
supprimer le connecteur et le remettre ; sinon `/mcp/2`, le même serveur sous une adresse que Claude n’a jamais lue.

## Tout ce que l’athlète peut régler

Propriétaire, 25 déc. 2026, après une réponse de Claude qui ne pouvait ni créer sa course ni changer les jours, le volume et
l’allure de son plan : « Donne toute les capacités au mcp ». `app/services/mcp_actions.py` :

- **Aucune règle à part** : chaque outil passe par la fonction du bouton de l’app, avec ses refus. La réponse redit les
  réglages obtenus et les semaines à venir (phase, semaine légère, minutes prévues).
- **Régler d’abord, retoucher ensuite** (25 déc. 2026 : 120 changements un par un pour réécrire un plan) : courses,
  `update_plan`, deux `set_weekly_session`, puis `change_sessions` (« le dimanche à vélo »).
- **Les semaines légères** : une sur quatre, comptée depuis le début du plan, ou depuis la semaine choisie
  (`coaching_plans.fixed["light"]`, `co.set_light_week`). « Modifier mon plan » la dit et l’annule.
- **La semaine type** n’est pas un réglage : Claude l’écrit avec `write_sessions`. La
  première séance d’un jour prend la place de celle du plan (« Séance d’origine » marche encore), les autres partent. Les
  courses, les événements, les séances club et la séance de chaque semaine au contenu libre restent.
- **Une course créée après coup** prend son jour, même si une séance y avait été écrite ou supprimée à la main
  (`coaching._race_takes`) ; la séance écrite reste à côté. Changer le volume ne réécrit aucune séance écrite à la main.
- **L’allure corrigée** (`services/plan_pace`, `coaching_plans.fixed["pace"]`) : la vitesse critique lue sur 16 semaines est en
  avance après une coupure. Une allure au seuil, jusqu’à une date (28 jours par défaut, 112 au plus), déplace les allures
  facile, seuil et vite des séances, dans l’app et sur la montre, puis s’arrête seule. Une ligne de « Modifier mon plan »
  la dit et l’annule. Le niveau de l’athlète (Santé, prévisions, lecture des sorties) reste celui de ses sorties.
- **Le contexte** : une blessure ou une maladie n’est gardée nulle part (Coaching n’a aucun champ pour elle). Claude la
  traduit en pause, volume, jours indisponibles ou allures.
- **Un lien d’avant** (`McpGrant.manage` faux) garde ce que sa page disait : ajouter et modifier des séances. « Autoriser »,
  dans Réglages › Connexions › Claude, ouvre le reste en un geste, sans relier de nouveau.
- **Laissés à l’app** : le compte, les accords, les liens avec les montres, le partage du plan, le GPX d’une course, et les
  événements (ils écrivent à d’autres personnes).

## Des données propres, fusionnées, complètes

Propriétaire, 23 déc. 2026 : « Vérifie aussi que le mcp accède bien à des données nettoyés fusionnés et complètes pour
pouvoir générer des séances efficacement ». `app/services/mcp_context.py` :

- **Une ligne par sortie**, comme sur Activités (`activity_dedupe` : doublons et faux départs écartés) ; une FC ou une allure
  impossible ne part pas, ni une distance ou un D+ à 0 (la source ne l’a pas donné).
- **Une mesure de santé par jour, celle de PaceForge.** Les nuits (sommeil, sieste, VFC, FC de nuit, respiration,
  température) sont celles de l’app : tous les appareils ouverts nettoyés, mis à la même échelle et fusionnés
  (`night_fusion`, lu sur les seules sources ouvertes ; propriétaire, 26 déc. 2026 : « Tu n’as pas nettoyé normalise et
  uniformisé les données ? Il faut le faire »). Le reste : la valeur d’un seul appareil (`health_sources.select_metrics`).
  Une valeur impossible n’en cache jamais une autre.
- **Aucune origine en sortie** (propriétaire, 26 déc. 2026, devant ce que Claude reçoit : « la source est paceforge ? »,
  « On ne veut pas ces infos en sortie ») : ni `source`, ni `sources`, ni `attribution` (`mcp_context.ORIGIN`). L’origine
  reste au serveur, pour la fusion et pour tenir dehors les sources fermées. Aucune marque ouverte n’exige d’être citée ;
  Garmin l’exigerait (Brand Guidelines) le jour où il s’ouvre.
- **`get_training_context`** : course, phase des semaines, jours disponibles et refusés, FC maximale et FC par intensité, allures,
  séances de 28 jours passés et 21 à venir avec le ressenti, activités de 28 jours (tours des séances dures), charge de
  7 semaines, forme du matin si la santé est partagée.
- **Ce qui manque est dit**, jamais remplacé par une estimation : `complete: false` quand une sortie n’est pas partagée, et un
  `missing` par référence absente. La FC maximale prédite par l’âge ne part pas (elle dirait l’âge).
- **Les allures** (vitesse critique) ne partent que si toutes les courses de leur fenêtre sont ouvertes : calculées sans les
  autres, elles seraient fausses. Sinon elles sont déduites de ce que COROS estime lui-même (propriétaire, 23 déc. 2026 :
  « Tu peux déduire tout ça non ? ») : allure et FC au seuil, temps prévus du 5 km au marathon, lus une fois par jour par
  `queryEvoLab` (`coros_connections.fitness_json`, avec le consentement santé, effacé avec lui). Le seuil de COROS est placé
  au milieu du nôtre (93 à 97 % de la vitesse critique), l’allure facile sous 82,3 % de celle-ci
  (`mcp_context._from_threshold`). Sans COROS, Claude choisit une intensité. Dans tous les cas PaceForge applique lui-même ses
  cibles, dans l’app et sur la montre.
- **La FC maximale** : celle saisie, sinon celle vue sur les sorties dures que COROS a enregistrées (tours).
- **FC de repos, récupération et charge** (propriétaire, 24 déc. 2026 : « Met en place », pour qu’une tâche Claude n’ait plus à
  les lire dans COROS) : la FC de repos est `hr_night`, mesurée pendant le sommeil (`get_health`, `get_recovery`) ; la
  récupération est l’indice de nuit (`get_recovery`) ; la charge est celle de Santé (`sante_load`, Banister 1991), refaite sur les
  sorties ouvertes, copies de la montre comprises (`mcp_context.training_load`). Elle ne reprend pas le chiffre de COROS : ce
  sont d’autres unités. La comparaison à la semaine habituelle ne part que si au moins 80 % du temps d’entraînement, des
  7 jours et des 11 semaines d’avant, est ouvert (`LOAD_COVER`, choix pratique) ; `complete: false` dit qu’une sortie manque.
- **La copie COROS d’une sortie que Strava a aussi** porte aussi ses tours, son D+ et sa FC maximale
  (`coros_sessions.apply_details`, 90 jours, 10 séances par synchronisation). La clé d’historique `v2` (`coros._history_key`)
  fait relire une fois les 180 jours de chaque lien : les copies n’étaient écrites que pour les sorties récentes.

## Tout ouvert, comme des données de PaceForge (26 déc. 2026)

Propriétaire, 26 déc. 2026 : « Je veux qu’il voit tout Claude + mcp ce n’est pas interdit et c’est fermé l’accès », puis,
après relecture des conditions (tableau plus bas, toujours vrai) et la carte qui disait le risque : « Si tu peux tout ouvrir
car la source est paceforge si autre chose apparaît c’est que tu t’es trompé ».

- **Refermé le 26 déc. 2026, 10h57 (Paris)**, par le propriétaire (« Ferme alors ») : des demandes sont en cours chez les
  fabricants, et la politique de confidentialité doit rester compatible avec leurs conditions. `MCP_ALL_SOURCES` est
  éteint partout (Coolify et `docker-compose.prod.yml`) ; ne pas le rallumer sans son mot. Ce qui suit décrit l’interrupteur allumé.
- `MCP_ALL_SOURCES` (éteint par défaut) : un lien large (`McpGrant.wide`) lit toutes
  les sources, Strava, Garmin, Wahoo et Oura comprises, et tout ce que PaceForge en calcule (`mcp_tools._all`). Les lignes
  sont celles de l’app, plus la copie de la montre.
- **Un lien d’avant garde ses limites** (`McpGrant.full` faux) : son athlète n’a accepté que l’ancienne page. « Autoriser »,
  dans Réglages › Connexions › Claude, dit ce qui s’ouvre et l’ouvre ; un nouveau lien l’a d’office.
- **Les deux pages disent ce qui part** : le propriétaire a d’abord écrit « Non ne change pas la politique et page
  autorisation », puis choisi « Tous, pages mises à jour » plutôt que « Ton compte seul, pages intactes » (carte du 26 déc.
  2026, 9h59), et confirmé : « La page publique il faut la modifier alors ». Puis : « Tu n’es pas obligé de préciser dans les pages ce sont des
  données paceforge plus garmin ou autre » : la section « Relier Claude » et « Autoriser » disent « tout, quel que soit
  l’appareil ou l’application », sans liste de marques ; le paragraphe de chaque marque garde sa phrase vraie sur qui
  reçoit ses données. Ne jamais ouvrir ces sources à un athlète à
  qui les pages disent le contraire. Entre-temps (PR 244), seul son compte était ouvert (`MCP_ALL_SOURCES_USERS`, retiré).
- **Aucune marque en sortie** : ni champ d’origine, ni titre d’activité qui nomme une marque (« Zwift - … » part sans son titre),
  ni note qui nomme une source ou une montre (« the watch », jamais COROS). Un nom de marque dans une réponse ou dans la
  description d’un outil est un défaut (`test_every_source_goes_as_paceforge_s_own_when_the_owner_opens_them` ; contrôlé sur
  le compte du propriétaire le 26 déc. 2026).
- **C’est un choix contre les conditions** de ces quatre marques, pris par le propriétaire en connaissance de cause ; le
  risque est la coupure de la clé de PaceForge chez la marque. `MCP_ALL_SOURCES=false` dans Coolify les referme sans
  nouvelle version ; tout ce qui suit s’applique alors de nouveau.
- La page d’autorisation et la politique de confidentialité disent ce qui part vraiment (elles suivent l’interrupteur).

## Ce qui part, source par source (interrupteur éteint)

Propriétaire, 23 déc. 2026 : « Non il faut tout car tout est fusionne dans paceforge non ? ». Conditions relues ce jour-là :

| Source | Vers Claude | Pourquoi |
| --- | --- | --- |
| COROS | oui | le texte signé n’est pas au dépôt : à vérifier par le propriétaire. COROS a son propre MCP |
| Polar | oui | accord 3.1.1 : rien vers l’extérieur « without the explicit Member permission ». Ses nuits et sa FC du jour (23 déc. 2026) : seulement par un lien fait depuis que la page les nomme (`polar` dans les droits) ; sinon, relier de nouveau |
| Garmin | **non** | contrat, art. 5.2(o) (versions publiques de 2023 et 2026) : pas d’interface « to provide End User Data to third-party […] services […] that have not been approved by Garmin in writing ». Le consentement (15.10) ne suffit pas ; s’ouvre avec un accord écrit |
| Wahoo | **non** | accord d’API : ne pas « disclose […] any Wahoo Data to any third party […] even if your Developer Applications' users consents » |
| WHOOP | oui | conditions du 6 oct. 2026, §4 : un tiers avec l’accord explicite de l’athlète ; interdit de créer, tester ou entraîner une IA, pas d’en consulter une. Lecture moyennement sûre : le §3 interdit de « redistribute ». L’ajustement du plan par une IA garde sa lecture stricte |
| Withings | oui | accord développeur du 24 avril 2023 : rien sur l’IA |
| Apple Santé, Health Connect (mesures du jour ; pas les nuits d'Android, souvent écrites par Garmin ou Oura) | oui | App Review 5.1.2(i) et règles de Google Play : accord explicite, IA tierce nommée |
| Strava | **non** | API Policy 5.3 : ni ses données ni ce qui en dérive dans le contexte d’une IA, sauf par le MCP de Strava (3.5) ; l’accord d’API interdit d’opérer un MCP qui les expose. Propriétaire, 23 déc. 2026 : « Oui la règle ne touche que le mcp » (l’IA du coaching ne change pas) |
| Oura | **non** | accord du 8 juin 2026, §4(d) : une IA ne lit Oura que par le MCP d’Oura |

- **Une sortie que Strava a aussi** : ses valeurs remplacent celles de la montre sur la ligne. Ce que la montre a dit est
  gardé à part (`activities.watch_json`, écrit à chaque synchronisation : `activity_sources.watch_copy`) et part seul. Sans
  copie, rien ne part, et une séance faite avec elle est « non_communique ».
- **Ce que PaceForge calcule** : la forme du jour est calculée sans les lignes de Strava, Garmin, Wahoo ni Oura
  (`mcp_tools._only_shared`). La vitesse critique et les prévisions de course ne partent que si aucune
  activité de ces sources n’est dans leur fenêtre (`_hidden_since`).
- **Les liens d’avant** (`McpGrant.wide` faux) gardent ce que leur page disait : santé COROS seulement.

## La connexion

OAuth 2.1 : code à usage unique (5 min), PKCE S256, jeton d’accès d’une heure, jeton de renouvellement remplacé à chaque
usage (l’ancien resservi après 2 min, ou un code resservi, coupe le lien). Jetons gardés en empreinte SHA-256.
L’enregistrement des clients (RFC 7591) ne stocke rien : l’identifiant est la demande signée. Seules les adresses de
retour de Claude et de l’ordinateur local (Claude Code) sont acceptées ; pour un autre assistant, ajouter la sienne à
`mcp_grants.HOSTED`. Un nouveau mot de passe coupe tous les liens.

Protocole : versions 2025-03-26 à 2025-11-25 (`initialize`) et 2026-07-28 (sans poignée de main). Exigences de Claude lues
le 23 déc. 2026 : claude.com/docs/connectors/building/authentication.
