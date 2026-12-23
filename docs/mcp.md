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
| `list_activities`, `get_activity` | les activités de la montre, leurs kilomètres |
| `get_health` | mesures COROS, si l’athlète a coché la case à part |
| `add_session`, `update_session`, `move_session` | par les fonctions de Coaching (`services/coaching`), mêmes règles et mêmes refus |
| `delete_session` | seulement une séance ajoutée par l’athlète, encore à faire |

60 changements par heure et par compte, 60 appels par minute, 2 000 par jour.

## Ce qui ne part jamais

Ce que lit Claude part à une IA : les mêmes exclusions que l’ajustement par une IA (`services/plan_ai`), et Strava en plus.

- **Garmin** : aucune activité reliée à Garmin ; une séance faite avec l’une d’elles est « non_communique ».
- **Strava** (API Policy 5.3) : aucune activité que Strava a, même enregistrée aussi par la montre : les valeurs de
  Strava remplacent alors celles de la montre sur la ligne. Une séance faite avec l’une d’elles est « non_communique ».
- **Santé** : COROS seulement. Oura et WHOOP interdisent l’IA ; Withings et le téléphone n’ont pas été étudiés.

## La connexion

OAuth 2.1 : code à usage unique (5 min), PKCE S256, jeton d’accès d’une heure, jeton de renouvellement remplacé à chaque
usage (l’ancien resservi après 2 min, ou un code resservi, coupe le lien). Jetons gardés en empreinte SHA-256.
L’enregistrement des clients (RFC 7591) ne stocke rien : l’identifiant est la demande signée. Seules les adresses de
retour de Claude et de l’ordinateur local (Claude Code) sont acceptées ; pour un autre assistant, ajouter la sienne à
`mcp_grants.HOSTED`. Un nouveau mot de passe coupe tous les liens.

Protocole : versions 2025-03-26 à 2025-11-25 (`initialize`) et 2026-07-28 (sans poignée de main). Exigences de Claude lues
le 23 déc. 2026 : claude.com/docs/connectors/building/authentication.
