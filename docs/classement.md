# Classement entre amis

Coaching › Classement : chaque semaine, qui tient le mieux son plan parmi ses amis.
Demande du propriétaire, 26 déc. 2026 : « Est ce qu’on peut faire un leaderboard avec les amis ? ».

## Ce que ça fait

- **Le classement de la semaine** (`/coaching/amis`) : une ligne par personne, soi compris. La place (or, argent,
  bronze), le visage, un point par séance de la semaine (plein : tenue ; cerclé : à venir ; pointillé : manquée), le
  compte (« 2/4 »), la série de semaines tenues (flamme). Un toucher sur le pouce encourage un ami : une
  notification, une fois par jour et par personne.
- **Inviter** : « Envoyer le lien » (la feuille de partage du téléphone, comme pour un événement) ; « Déjà dans
  PaceForge » : les personnes liées par Coaching ou croisées dans un événement, à cocher. Une personne invitée par
  son nom reçoit une notification, sinon un mail, et accepte ou refuse sur la page. Le lien est celui de la
  personne : qui l’ouvre et accepte entre dans son classement ; « Changer le lien » rend l’ancien inutilisable.
- **Coaching** : sans ami, l’entrée est dans « + » (« Classement entre amis »). Avec un ami au moins, une ligne
  au-dessus du calendrier : « 2e sur 5 cette semaine », ou l’invitation à répondre.
- **Sortir** : « Plus » › « Retirer <Prénom> » (pour les deux), « Quitter le classement » (toutes les paires et le
  lien).

Chacun ne voit que ses propres amis : deux amis d’une même personne ne se voient pas entre eux.

## Ce qui est classé

La **régularité** : la part des séances prévues de la semaine (lundi à dimanche) que la personne a tenues. Ni les
kilomètres, ni les heures, ni l’allure.

- Un débutant qui tient 3 séances sur 3 est à égalité avec un ultra-traileur qui en tient 6 sur 6.
- Une séance faite en plus du plan ne rapporte rien : le classement ne pousse pas à en faire plus que prévu.
- Une séance annulée (une pause, un coach qui la retire) ne compte ni pour ni contre. Une semaine sans séance : la
  personne est sous le classement, sans place, sans raison donnée.
- À égalité, la plus longue **série** de semaines tenues passe devant ; à égalité encore, même place (1, 1, 3).
- Une semaine est tenue à partir de trois séances sur quatre (`HELD_SHARE`, (H) : aucune étude ne donne ce seuil).
  Une semaine sans séance ne casse pas la série et ne la rallonge pas. La série est relue sur 26 semaines.

Pourquoi un classement : dans un essai sur 790 étudiants et 11 semaines, voir le classement de ses pairs a fait
venir aux cours 90 % de fois en plus, là où le soutien du groupe seul ne changeait rien (Zhang et al., 2016, Prev Med
Rep 4:453-458) ; sur 602 adultes et 24 semaines, le bras « compétition » est celui qui a gagné et gardé le plus de pas
par jour (Patel et al., 2019, JAMA Intern Med 179:1624-1632). Pourquoi la régularité plutôt que le volume : un choix
de produit (l’équité entre niveaux, ne pas pousser au surentraînement), pas le résultat d’une étude.

## Ce qui compte comme « tenue »

Une séance que **la personne a dite faite elle-même** : son ressenti donné (« C’était comment ? », un toucher sur la
notification qui suit la sortie) ou « Fait » coché à la main (`friends.said_done`). Une sortie rapprochée de la
séance par une montre ou un service connecté ne suffit pas.

La raison : montrer à d’autres personnes ce qui vient d’un service connecté, ou ce qui en est calculé, n’est pas
permis partout. Relu le 26 déc. 2026 :

| Source | Montrer à un autre utilisateur | Conséquence |
|---|---|---|
| Strava | Interdit, même dérivé, même avec l’accord de l’athlète (API Policy du 1er juin 2026, §2.3, §5.3, §5.13, §6.1) | Rien de Strava dans le classement |
| Garmin | Contrat confidentiel ; l’affichage à un tiers n’est pas confirmé par écrit (docs/official-connectors.md) | Rien tant que Garmin ne l’a pas écrit |
| COROS | Fonction collaborative à faire valider (contrat, art. 8.12) | Rien tant que COROS ne l’a pas validée |
| Wahoo | Voir docs/official-connectors.md (§6) | Rien |
| Polar | Permis avec l’autorisation explicite du membre (AccessLink Agreement du 22 août 2025, §3.1.1, §3.1.3) | Non utilisé |
| Oura, WHOOP | Permis avec un accord exprès (Oura §5(j), WHOOP §4) ; ce sont des nuits, pas des séances | Non utilisé |
| Apple Santé, Health Connect, Withings | Données de santé : accord explicite | Non utilisé |

Une seule règle pour tout le monde, quelle que soit la montre : le classement ne lit que ce que l’athlète a tapé dans
PaceForge (son ressenti, « Fait »). Ce n’est pas la donnée d’un service, et personne n’est avantagé par sa marque.
C’est notre lecture : aucune marque ne l’a validée. Aucune marque n’est nommée sur ces pages.

Ce que cela change pour l’athlète : sa séance compte dès qu’il dit comment c’était. Sa page le lui rappelle
(« 1 séance à valider »).

## Ce que les amis voient les uns des autres

Le prénom et l’initiale du nom, le nombre de séances de la semaine, lesquelles sont tenues, la série. Jamais Santé,
une activité, une distance, une durée, le nom ou le type d’une séance, ni la raison d’une semaine vide.

## L’accord

Inviter (le lien envoyé, une personne cochée) vaut accord de qui invite ; la phrase est sous les boutons. Qui est
invité répond sur la carte d’accord commune (`partials/_ask.html`) : « J’accepte » ou « Non merci ». Ouvrir le lien
n’engage à rien. Ligne « classement entre amis » dans `/privacy`.

## Le lien

`/coaching/amis/invitation/<jeton>` : 18 octets aléatoires, gardés chiffrés (la personne relit son lien) et par leur
SHA-256. Déconnecté, la page ne dit que qui invite ; le jeton attend dans un cookie de ce chemin (24 h) et la
connexion ramène à l’invitation (`auth.AFTER_LOGIN["ami"]`). Dans Safari sur iPhone, « Ouvrir dans l’app » passe par
l’adresse que les apps installées savent déjà lire (`paceforge://evenement/<jeton>`) : la page d’invitation d’un
événement, qui ne connaît pas ce jeton, renvoie à celle du classement (`routers/events.invitation`). Jeton masqué dans
les journaux ; ouvertures limitées par adresse (`event_link`), invitations et encouragements par compte
(`friend_write`).

## Données

Tables `friends` (une ligne par paire, `accepted_at` vide tant que la personne invitée n’a pas répondu) et
`friend_links` (migration `e3a5c7d9f1b2`). Rien n’est stocké du classement : il est lu dans `coaching_sessions` à
l’ouverture de la page. « Mes données » exporte `amis.json` (avec qui, depuis quand ; jamais la semaine des autres).
À la suppression d’un compte, ses paires et son lien partent (clés étrangères `ON DELETE CASCADE`). Notifications :
sous « Événements et partage ».

## Essais

`tests/test_friends.py` ; navigateur : `tests/browser/friends.cjs` (coaching_preview, port 8961).

## Pas fait (pistes)

- Le résultat de la semaine envoyé le lundi matin (« Tu finis 2e »).
- Un lien https qui ouvre l’app directement (comme pour les événements : docs/evenements.md).
