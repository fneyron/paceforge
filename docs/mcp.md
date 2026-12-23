# Relier Claude à PaceForge (serveur MCP)

Demande du propriétaire, 23 déc. 2026 : « Paceforge prends en charge ? Ça envoie sur la montre ensuite ?? », puis
« Oui construis ».

L’athlète donne à Claude l’adresse `https://paceforge.fr/mcp` (Réglages › Connexions › Claude), se connecte à PaceForge
et autorise. Claude lit alors son plan et y écrit des séances. Une séance écrite ainsi est une séance de l’athlète :
épinglée, jamais réécrite par le plan, envoyée à la montre comme les autres (COROS : le jour même,
`services/coros_watch`).

## Les fichiers

- `app/routers/mcp.py` : `POST /mcp` (JSON-RPC, une réponse JSON par requête, aucune session) et l’OAuth.
- `app/services/mcp_tools.py` : les outils. `app/services/mcp_grants.py` : codes et jetons. Table `mcp_grants`.
- `MCP_ENABLED` : éteint par défaut, allumé par `docker-compose.prod.yml`. `false` ferme tout (404), sans effacer les
  liens.

## Les outils

| Outil | Ce qu’il fait |
| --- | --- |
| `get_training_plan` | course visée, jours disponibles, séances (7 jours passés, 21 à venir par défaut) |
| `list_activities`, `get_activity` | les activités COROS et Polar, leurs kilomètres |
| `get_health`, `get_recovery` | mesures par source et forme du jour, si l’athlète a coché la case à part |
| `get_running_form` | vitesse critique, temps possibles |
| `list_races`, `get_race` | courses, points de passage, prévisions |
| `add_session`, `update_session`, `move_session` | par les fonctions de Coaching (`services/coaching`), mêmes règles et mêmes refus |
| `delete_session` | seulement une séance ajoutée par l’athlète, encore à faire |

60 changements par heure et par compte, 60 appels par minute, 2 000 par jour.

## Ce qui part, source par source

Propriétaire, 23 déc. 2026 : « Non il faut tout car tout est fusionne dans paceforge non ? ». Conditions relues ce jour-là :

| Source | Vers Claude | Pourquoi |
| --- | --- | --- |
| COROS | oui | le texte signé n’est pas au dépôt : à vérifier par le propriétaire. COROS a son propre MCP |
| Polar | oui | accord 3.1.1 : rien vers l’extérieur « without the explicit Member permission » |
| Garmin | **non** | contrat, art. 5.2(o) (versions publiques de 2023 et 2026) : pas d’interface « to provide End User Data to third-party […] services […] that have not been approved by Garmin in writing ». Le consentement (15.10) ne suffit pas ; s’ouvre avec un accord écrit |
| Wahoo | **non** | accord d’API : ne pas « disclose […] any Wahoo Data to any third party […] even if your Developer Applications' users consents » |
| WHOOP | oui | conditions du 6 oct. 2026, §4 : un tiers avec l’accord explicite de l’athlète ; interdit de créer, tester ou entraîner une IA, pas d’en consulter une. Lecture moyennement sûre : le §3 interdit de « redistribute ». L’ajustement du plan par une IA garde sa lecture stricte |
| Withings | oui | accord développeur du 24 avril 2023 : rien sur l’IA |
| Apple Santé, Health Connect | oui | App Review 5.1.2(i) et règles de Google Play : accord explicite, IA tierce nommée |
| Strava | **non** | API Policy 5.3 : ni ses données ni ce qui en dérive dans le contexte d’une IA, sauf par le MCP de Strava (3.5) ; l’accord d’API interdit d’opérer un MCP qui les expose. Propriétaire, 23 déc. 2026 : « Oui la règle ne touche que le mcp » (l’IA du coaching ne change pas) |
| Oura | **non** | accord du 8 juin 2026, §4(d) : une IA ne lit Oura que par le MCP d’Oura |

- **Une sortie que Strava a aussi** : ses valeurs remplacent celles de la montre sur la ligne. Ce que la montre a dit est
  gardé à part (`activities.watch_json`, écrit à chaque synchronisation : `activity_sources.watch_copy`) et part seul. Sans
  copie, rien ne part, et une séance faite avec elle est « non_communique ».
- **Ce que PaceForge calcule** : la forme du jour est calculée sans les lignes de Strava, Garmin, Wahoo ni Oura
  (`mcp_tools._only_shared`). La charge de la semaine, la vitesse critique et les prévisions de course ne partent que si aucune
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
