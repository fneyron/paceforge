# Événements

Coaching › Événements : organiser à plusieurs une sortie de groupe, un stage ou une course faite ensemble.
Demande du propriétaire, 20 déc. 2026 : « pareil pour organiser des evenements regroupement il faudrait pouvoir le
faire ».

## Ce que ça fait

- **Créer** (`/coaching/evenements/nouveau`) : type (Sortie de groupe, Stage, Course), nom, jour, heure de départ,
  dernier jour (un stage, 30 jours au plus), lieu de rendez-vous, distance, dénivelé, allure ou niveau, nombre de
  places, une des courses de l’organisateur (Courses), infos pratiques. Tout est facultatif sauf le type, le nom et le
  jour. La personne qui crée est organisatrice et vient.
- **Inviter** (refait le 25 déc. 2026 : « comment on invite des gens ») : en premier sur la page tant que personne
  d’autre n’y est. « Envoyer le lien » ouvre la feuille de partage du téléphone avec le message écrit (quoi, quand, où,
  « Tu viens ? ») ; dans l’app Android, dont les pages n’ont pas de feuille de partage, c’est l’app qui l’ouvre
  (message `share`, `navigation.sharedMessage`) ; ailleurs le lien est copié. « Déjà dans PaceForge » : les personnes
  liées par Coaching ou croisées dans un autre événement, à cocher à plusieurs ; elles reçoivent une notification, sinon
  un mail. Le lien, lui, ne prévient que par le message envoyé. Seuls les organisateurs invitent. « Changer le lien »
  (sous « Plus ») rend l’ancien inutilisable.
- **Rappel** : trois jours avant, entre 18 h et 21 h, à qui a été invité depuis un jour au moins et n’a pas répondu ;
  une seule fois (`notifications._ask_again`).
- **Répondre** : « Je viens », « Peut-être », « Je ne viens pas ». Quand les places sont prises, « Je viens » est
  refusé (« Complet »).
- **Organiser à plusieurs** : un organisateur nomme un participant « Co-organisateur » ou lui retire ce rôle ; il en
  reste toujours un. Un organisateur modifie, annule (les membres le voient « Annulé », il peut le rétablir), retire
  quelqu’un ou supprime l’événement pour tout le monde.
- **Calendrier Coaching** : les événements où la personne vient (« Peut-être » plus pâle) apparaissent dans leurs
  jours, un stage sur chacun de ses jours ; le jour choisi en donne la ligne avec un lien vers l’événement. Une
  personne qui suit le plan voit le type, le nom et l’heure, sans lien. Au-dessus du calendrier, une carte
  seulement quand une invitation attend. Le reste se voit sur la frise des semaines (25 déc. 2026 : « Comment voir
  facilement les événements objectifs etc sans surcharger ») : un point sur la semaine d’un événement, un drapeau sur
  celle d’une course de préparation et dans la barre de l’objectif ; toucher la barre ouvre la semaine. Sous la frise,
  une ligne : la prochaine chose avant l’objectif, événement ou course (`coaching_screen.mark_events`). Une seule
  couleur pour les événements, sur la frise, cette ligne et le calendrier. « + », et le panneau du jour sur un téléphone,
  proposent « Un événement » à la date choisie (23 déc. 2026). Le formulaire ne montre que type, nom, jour, heure et
  lieu ; distance, D+, allure, places, parcours et infos sont dans « Plus de détails ».

- **Le plan s’écrit autour** (21 déc. 2026) : « Je viens » fait de l’événement la séance du jour ; « Peut-être », « Je
  ne viens pas » ou une annulation rendent la semaine telle qu’elle était. Règles et sources : `docs/coaching.md` ›
  « Les événements ».
- **Calendrier du téléphone** : le flux iCalendar de Coaching porte les événements où la personne vient et, marqués
  « Peut-être », ceux où elle hésite : nom, heure, lieu, infos, lien. Il faut un plan Coaching (le flux est le sien).

## Le lien

`/coaching/evenements/invitation/<jeton>` : 18 octets aléatoires, gardés chiffrés (l’organisateur relit le lien) et
par leur SHA-256 (ce qu’une requête cherche). Déconnecté, la page ne dit que le type, le nom et le jour, et propose
de se connecter ou de créer un compte : le jeton attend dans un cookie de ce chemin (24 h), et la connexion ramène à
l’invitation (`auth.AFTER_LOGIN["evenement"]`). Dans Safari sur iPhone, « Ouvrir dans l’app »
(`paceforge://evenement/<jeton>`) ouvre l’invitation dans l’app, où l’on est déjà connecté. Le jeton est masqué dans les journaux (`log_redaction.EVENT_TOKEN`). Les ouvertures sont limitées par adresse (`event_link`), les
créations et invitations par compte (`event_write`).

## Ce que les membres voient les uns des autres

Le prénom et l’initiale du nom, le rôle et la réponse. Jamais Santé, les activités, le plan ni la trace d’une course :
d’une course choisie, seuls son nom, sa distance et son dénivelé.

## Données

Tables `events` et `event_members` (migration `p1e2v3e4n5t6`). L’heure est celle du lieu, sans fuseau. « Mes données »
exporte `evenements.json` : les événements de la personne, son rôle et sa réponse, jamais les autres membres. À la
suppression d’un compte, ses lignes de membre partent ; un événement où il ne reste personne est supprimé, et si le
compte était le seul organisateur, le plus ancien membre restant le devient (`events.leave_all`).

## Sous /coaching

Les pages vivent sous `/coaching/evenements` pour que l’onglet Coaching de l’app reste allumé
(`mobile/src/navigation.ts` lit le chemin) : aucune modification native n’est nécessaire.
