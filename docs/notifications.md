# Notifications et mails

Demande du propriétaire, 24 déc. 2026 : « Fait un tour complet des notifs […] ainsi que les notifs mails et il faut
pouvoir gérer les notifs ». Les choix sont dans Réglages › Notifications (`services/notifications.py`,
`users.notification_prefs` ne garde que ce qui diffère des valeurs de départ).

## Ce que PaceForge envoie

| Notification | Quand | Téléphone | Mail (sans téléphone) | Réglage |
|---|---|---|---|---|
| Séance du jour | à l’heure choisie (7 h 30 au départ), les jours avec une séance | oui | non | heure, ou « Jamais » |
| C’était comment ? | après une séance du plan reçue, si le ressenti manque | oui | non | Ressenti après la séance |
| Invitation à un événement | à l’invitation | oui | oui | Événements et partage |
| Invitation restée sans réponse | une fois, trois jours avant, entre 18 h et 21 h | oui | oui | Événements et partage |
| Réponse à mon événement | une fois par réponse, aux organisateurs | oui | non | Événements et partage |
| Événement changé (date, heure, lieu), annulé, rétabli | 5, 2 et 0 minutes après, à ceux qui n’ont pas dit non | oui | oui | Événements et partage |
| C’est demain | la veille entre 18 h et 21 h, à ceux qui viennent | oui | non | Événements et partage |
| Quelqu’un suit mon plan | tout de suite | oui | oui | Événements et partage |
| Mon plan a été modifié par quelqu’un | 10 min après, au plus une fois par 12 h et par personne | oui | non | Événements et partage |
| Connexion à refaire | quand le service refuse pour de bon, au plus une fois par 3 jours | oui | oui | toujours |

Une chose est dite une seule fois : le mail ne part qu’à qui n’a aucun téléphone à prévenir (ou si l’envoi échoue).
Chaque mail porte « Ne plus recevoir ces mails » (lien signé, sans se connecter) et l’en-tête « Se désabonner » des
messageries (RFC 8058) ; Réglages montre alors « Par mail » pour les remettre.

Mails du compte, qui ne se coupent pas : confirmer son adresse, mot de passe oublié, mot de passe changé, tentatives
de connexion.

## Règles

- Rien entre 22 h et 8 h à l’heure de l’athlète, sauf un événement qui commence dans la journée. L’heure de « Séance du
  jour » est choisie par l’athlète et n’y est pas soumise.
- Aucune donnée de santé dans une notification ni dans un mail.
- Une ligne de `notifications` est écrite dans la transaction de ce qu’elle raconte, puis envoyée chaque minute par le
  worker. Elle part une fois, ou pas du tout au bout de 24 h.
- Un mail ne part que vers une adresse confirmée.
- Le toucher : les apps installées n’ouvrent depuis une notification que `/coaching`. Toute autre page passe par
  `/coaching?ouvrir=…`, avec une liste fermée d’adresses (`push_ressenti.opened`).
- « Séance du jour » ouvre `/coaching?d=…#seance-du-jour` : la séance du jour, ou le panneau du jour s’il y en a plusieurs
  (course et renforcement). C’est la page qui choisit (`coaching-calendar.js`), le plan ayant pu changer depuis.
- Le téléphone redonne son jeton à chaque passage dans l’app (toutes les 20 min au plus) : une déconnexion ou un autre
  compte sur le même téléphone l’efface du serveur, et lui seul le sait (`tests/browser/push-token.cjs`).
- Sans jeton d’envoi, l’app programme elle-même la séance du jour et le ressenti (`mobile/src/reminders.ts`).

## iPhone et Android

L’envoi passe par le service d’Expo (Apple d’un côté, Firebase de l’autre). Les reçus sont relus quinze minutes après :
un téléphone disparu est oublié, une clé refusée est journalisée.

Android passe par le projet Firebase `paceforge-d7cf6` (24 déc. 2026). Son `google-services.json` n’est pas dans ce
dépôt public : c’est la variable `GOOGLE_SERVICES_JSON` d’EAS (production), lue par `mobile/app.config.js` pendant
`android-play.yml`, qui échoue si elle manque. La clé FCM V1 du compte de service est dans les identifiants Android
d’EAS. Une version de l’app construite avant n’a que les rappels programmés sur le téléphone.
