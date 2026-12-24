# Navigation

Demande du propriétaire, 23 déc. 2026 : depuis Coaching, « Événement » puis retour ouvrait la liste « Événements »,
jamais visitée ; « ce n’est pas normal que la navigation soit aussi peu user friendly ».

## Les règles

- **Le retour ramène d’où l’on vient.** Le lien `.pf-back` porte le nom de la page précédente et y ramène au même
  jour, au même endroit de la page. Son `href` écrit dans le gabarit est la page au-dessus dans l’ordre du site : il
  sert quand on arrive de nulle part (notification, lien partagé, sans script).
- **Un formulaire envoyé n’est jamais une destination de retour.** La page qui suit reprend le retour du formulaire.
  « Annuler » (`data-back`) suit le même chemin que le retour.
- **Une adresse qui ne reçoit qu’un formulaire** (`/coaching/plan`…), rechargée ou rouverte par l’app, mène à la page
  au-dessus (`app/exceptions.py`), jamais à « Écran indisponible (405) ».
- **Réglages** montre un retour quand on y arrive depuis une page ; rien sinon.
- **Une page d’onglet** (Santé, Coaching, Mes courses) n’a pas de retour.
- **Les activités sont dans Coaching** (propriétaire, 23 déc. 2026 : « Garde juste coaching pour voir les activités ») :
  la vue « Liste », à côté de « Semaine | Mois », est `/activities` ; sans plan, « Mes activités » y mène depuis Coaching.
- **Un jour touché dans Coaching** ouvre un panneau au bas de l’écran, pas une page (docs/coaching.md › « Les écrans ») ;
  le retour le ferme avant tout autre retour.
- **L’en-tête du site** : trois onglets et Réglages. Thème sombre et déconnexion sont dans Réglages seulement.
- **L’onglet actif, touché de nouveau** : le haut de la page, puis l’état de départ (Coaching : aujourd’hui) ; depuis
  une page ouverte dans l’onglet, retour à l’onglet.
- **iPhone** : glisser depuis le bord gauche vaut le lien retour, et ferme une séance ouverte par-dessus la page.
- **Android** : la touche retour vaut le lien retour ; sur un onglet, elle mène à Santé, puis hors de l’app.

## Le code

`app/static/js/back.js` garde pour chaque page celle d’où elle vient (`sessionStorage`, par onglet du navigateur et par
compte, effacé à la déconnexion). Une nouvelle page n’a rien à faire de plus que son `<a class="pf-back" href="…">`.

- `data-screen-label` sur un élément : le nom de la page quand son `h1` ne suffit pas (« Plan de Marc »).
- `data-back` : un autre lien qui suit le même chemin, son texte gardé.
- `data-back-fixed` : un `.pf-back` qui ne change pas (la vue « Débrief » d’une course).
- `#coach-main[data-at]` : l’adresse de ce que montre le calendrier ; `coaching-calendar.js` la met dans la barre
  d’adresse après chaque changement, pour y revenir.

L’app (`mobile/App.tsx`) appelle `paceforgeTabAgain` et `paceforgeBack`, et cache son bouton « Retour aux réglages »
quand la page dit avoir son retour (message `page-back`).

Vérification : `tests/browser/back.cjs`.
