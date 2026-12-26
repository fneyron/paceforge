# Notifications et mails

Demande du propriétaire, 24 déc. 2026 : « Fait un tour complet des notifs […] ainsi que les notifs mails et il faut
pouvoir gérer les notifs ». Les choix sont dans Réglages › Notifications (`services/notifications.py`,
`users.notification_prefs` ne garde que ce qui diffère des valeurs de départ).

## Ce que PaceForge envoie

| Notification | Quand | Téléphone | Mail (sans téléphone) | Réglage |
|---|---|---|---|---|
| Séance du jour | à l’heure choisie (7 h 30 au départ), les jours avec une séance | oui | non | heure, ou « Jamais » |
| Relance de la séance | la séance du jour toujours à faire : « Ton coach t’appelle » avant la séance (30 min avant son heure, sinon 11 h 30 ou 17 h 30), puis une relance après (vers 20 h) | oui | non | avec « Séance du jour » |
| J’arrête de t’embêter | une fois, après trois séances de suite non faites ; plus de relance tant qu’aucune n’est faite | oui | non | avec « Séance du jour » |
| Course qui approche | J-7 et la veille entre 18 h et 21 h, le matin du jour J | oui | non | avec « Séance du jour » |
| C’était comment ? | après une séance du plan reçue, si le ressenti manque | oui | non | Ressenti après la séance |
| Invitation à un événement | à l’invitation | oui | oui | Événements et partage |
| Invitation restée sans réponse | une fois, trois jours avant, entre 18 h et 21 h | oui | oui | Événements et partage |
| Réponse à mon événement | une fois par réponse, aux organisateurs | oui | non | Événements et partage |
| Événement changé (date, heure, lieu), annulé, rétabli | 5, 2 et 0 minutes après, à ceux qui n’ont pas dit non | oui | oui | Événements et partage |
| C’est demain | la veille entre 18 h et 21 h, à ceux qui viennent | oui | non | Événements et partage |
| Quelqu’un suit mon plan | tout de suite | oui | oui | Événements et partage |
| Mon plan a été modifié par quelqu’un | 10 min après, au plus une fois par 12 h et par personne | oui | non | Événements et partage |
| Message à tous | écrit par le propriétaire, envoyé à la main (voir plus bas) | oui | non | aucun, sauf à qui a tout coupé |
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
- « Séance du jour » ouvre `/coaching?d=…#seance-du-jour` : la séance du jour ; s’il y en a plusieurs (course et
  renforcement), le jour est amené à l’écran dans la semaine, chacune à un toucher, sans panneau qui les redit. C’est la page qui choisit (`coaching-calendar.js`), le plan ayant pu changer depuis.
- Le téléphone redonne son jeton à chaque passage dans l’app (toutes les 20 min au plus) : une déconnexion ou un autre
  compte sur le même téléphone l’efface du serveur, et lui seul le sait (`tests/browser/push-token.cjs`).
- Sans jeton d’envoi, l’app programme elle-même la séance du jour et le ressenti (`mobile/src/reminders.ts`).

## Les relances

Demande du propriétaire, 26 déc. 2026 : « Met des rappels pour les courses entraînement etc », « Il faut que ce soit
fun », « Et harceler un peu le user pour qu’il fasse sa séance » (`services/rappels.py`, toutes les dix minutes).

- Deux par jour au plus, jamais pour une course ni un événement. D’abord l’appel du coach, avant la séance
  (propriétaire, 26 déc. 2026 : « Il faut avant les séances l’appel non ? » ; un rappel sert au moment où l’on peut
  agir, pas après : Nahum-Shani 2018, Gollwitzer & Sheeran 2006) : 30 minutes avant l’heure donnée par l’agenda,
  jamais avant 8 h ; sans heure, à 11 h 30 pour qui court le midi (seul moment choisi, ou celui de ses sorties des
  huit dernières semaines), sinon à 17 h 30. Puis une relance en mots, après : une heure après la fin prévue, vers
  20 h sans heure, 1 h 30 au moins après l’appel ; rien après 21 h 30.
- L’appel dit toujours qu’on peut déplacer la séance : une relance n’est pas un ordre de courir fatigué.
- Elles s’arrêtent seules : trois séances de suite non faites, un au revoir, puis le silence jusqu’à la prochaine
  séance faite.
- Pas de ligne de plus dans Réglages : « Jamais » sur « Séance du jour » coupe aussi les relances et les courses.
- Le matin d’une course du plan, « C’est le grand jour » remplace « Séance du jour ».
- La veille d’une course : mal dormir est habituel (Lastella 2014, Juliff 2015), le texte le dit.
- Les textes sont tirés d’une petite liste (`FIRST`, `LAST`, `EVE`…), le même pour un athlète et un jour donnés.

### L’appel du coach

Propriétaire, 26 déc. 2026 : « déclenche peut être même un appel comme Duolingo », « Comment fait Duolingo ? Tu calque
sur lui ». Le principe est le sien (l’écran sonne jusqu’à ce qu’on décroche, le personnage parle le premier, on répond,
c’est lui qui raccroche), le personnage et les textes sont les nôtres (`services/coach_call.py`,
`static/js/coach-call.js`, `partials/coach_call.html`).

- Ni Apple ni Google ne laissent une app qui n’est pas un téléphone sonner comme un appel : la première relance du jour
  est une notification, « 📞 Ton coach t’appelle », qui ouvre l’appel dans Coaching (`/coaching?appel=1`).
- Les répliques du coach sont enregistrées une fois (`static/audio/coach`, voix originale d’ElevenLabs, qui n’imite
  personne) et resservies à tous : aucun coût par appel. Leurs mots sont écrits dessous, pour un téléphone en silencieux.
- La séance est écrite à l’écran, jamais dite. Réponses : « J’y vais », « Je la déplace » (la séance s’ouvre), « On en
  parle » (le chat, pour qui l’a). Un jour sans séance, le coach le dit et raccroche.
- La sonnerie (propriétaire, 26 déc. 2026 : « ça n’a même pas sonnée ») : une app installée qui la contient
  (`mobile/assets/sounds/coach_call.wav`, 21 secondes, faite pour PaceForge ; canal Android « appel ») le dit en
  donnant son jeton (`push_tokens.ring`), et « Ton coach t’appelle » lui est envoyé avec ce son et ce canal. Une
  version plus ancienne garde le son du téléphone : un Android n’affiche rien d’une notification envoyée à un canal
  qu’il n’a pas. Un téléphone en silencieux ne sonne pas : c’est son réglage, pas le nôtre.
- Le micro (`NSMicrophoneUsageDescription`, `RECORD_AUDIO`) est dans la même version de l’app, pour la conversation à
  la voix avec le coach : il ne s’ouvre que pendant un appel.
- La conversation à la voix (propriétaire, 26 déc. 2026 : « Et je n’ai pas pu discuter avec lui ») : pour les comptes
  nommés dans `COACH_VOICE_USERS` (un essai ; personne tant que la liste est vide), décrocher ouvre une vraie
  conversation avec un agent ElevenLabs à la même voix (`COACH_VOICE_AGENT`, réglé chez ElevenLabs : limité au site
  paceforge.fr, dix appels par jour, voix non enregistrée, textes gardés 30 jours). Il ne reçoit que le nom de la
  séance du jour : ni nom, ni adresse, rien de Santé. Payée à la minute : deux minutes par appel
  (`COACH_VOICE_SECONDS`), trois appels par jour et par personne, dix pour tout le site ; au-delà, ou micro refusé,
  l’appel enregistré. Avant de l’ouvrir à tous : une clé ElevenLabs côté serveur (agent privé), l’accord de chacun et
  la politique de confidentialité.
- Essai : `tests/browser/coach-call.cjs` (ordinateur, écran Android, écran iPhone).

## Un message à tous

Demande du propriétaire, 25 déc. 2026 : « non mais juste d’ici pour envoyer une notif à tout les users ». Aucun écran :
`app/announce.py`, lancé dans le conteneur `app` (tâche planifiée Coolify, 255 caractères au plus) :

    python -m app.announce compte                                 # combien de téléphones, rien n’est envoyé
    python -m app.announce essai MAIL 'Titre' 'Texte' [PAGE]      # à ce seul compte, tout de suite
    python -m app.announce tous 'Titre' 'Texte' [PAGE]            # à tous ceux qui ont un téléphone

`tous` refuse un message (titre, texte, page) qui n’a pas été essayé avant, et le même message ne part jamais deux fois à
la même personne : qui a reçu l’essai est laissé de côté. Il suit les règles ci-dessus : rien entre 22 h et 8 h, jamais par mail. PAGE vaut `/coaching`.

Pour annoncer une nouvelle version, PAGE = `/mise-a-jour` : dans l’app, elle ouvre TestFlight (iPhone) ou Google Play
(Android), et garde un bouton pour recommencer. Le jour où l’app est sur l’App Store, changer `STORES` dans
`routers/notifications.py`. Vérifier d’abord qu’une version est bien proposée sur les deux.

## iPhone et Android

L’envoi passe par le service d’Expo (Apple d’un côté, Firebase de l’autre). Les reçus sont relus quinze minutes après :
un téléphone disparu est oublié, une clé refusée est journalisée.

Android passe par le projet Firebase `paceforge-d7cf6` (24 déc. 2026). Son `google-services.json` n’est pas dans ce
dépôt public : c’est la variable `GOOGLE_SERVICES_JSON` d’EAS (production), lue par `mobile/app.config.js` pendant
`android-play.yml`, qui échoue si elle manque. La clé FCM V1 du compte de service est dans les identifiants Android
d’EAS. Une version de l’app construite avant n’a que les rappels programmés sur le téléphone.
