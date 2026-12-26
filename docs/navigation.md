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
- **« + » de Coaching** (et un jour touché dans le mois) ouvre un panneau au bas de l’écran, pas une page
  (docs/coaching.md › « Les écrans ») ; le retour le ferme avant tout autre retour.
- **L’en-tête du site** : trois onglets et Réglages. Thème sombre et déconnexion sont dans Réglages seulement.
- **La photo de profil ouvre Réglages**, en haut à droite, dans l’app (chaque onglet) comme sur le site (`partials/_avatar.html`,
  propriétaire, 25 décembre 2026). C’est celle de Strava ; sans photo, ou si elle ne se charge plus, l’initiale du prénom.
- **L’onglet actif, touché de nouveau** : le haut de la page, puis l’état de départ (Coaching : aujourd’hui) ; depuis
  une page ouverte dans l’onglet, retour à l’onglet.
- **iPhone** : glisser depuis le bord gauche vaut le lien retour, et ferme une séance ouverte par-dessus la page.
- **Android** : la touche retour vaut le lien retour ; sur un onglet, elle mène à Santé, puis hors de l’app.

## Première ouverture

Propriétaire, 25 déc. 2026 : « quand on se connecte pour la première fois santé est vide c’est un peu contre intuitif
non ? ». Santé reste l’onglet d’arrivée : relier une source nourrit aussi Coaching (volume, zones).

- **Sans donnée** (`services/sante_first.py`, `partials/sante_first.html`) : les trois anneaux d’un matin, marqués
  « Exemple », un bouton pour relier une source, puis ce que chaque carte demande avant de parler. Dans l’app, le bouton
  ouvre tout de suite l’autorisation de santé du téléphone (`/mobile/devices`, `mobile/App.tsx`).
- **Source reliée, rien reçu** : le même exemple et « C’est relié, tes données arrivent ». La page demande toutes les
  10 s, 10 min au plus, et se remplace seule dès la première donnée. Reliée
  depuis plus d’un jour (ou import Strava terminé) sans rien envoyer : « Relié, mais rien reçu pour l’instant », et de
  nouveau le bouton.
- **La nuit** (Florent, 25 déc. 2026 : « il faut préciser de garder sa montre pour dormir ? ») : « Garde ta montre la
  nuit » (`partials/sante_nights.html`) sur l’accueil, puis sous les anneaux de Santé avec une case par nuit, tant que
  les 14 premières manquent et que Récupération n’a pas de score. Jamais un rappel : rien pour qui a cessé de la porter
  la nuit depuis une semaine, ni, sans aucune nuit, au-delà de 30 jours après l’inscription ou la dernière connexion.
- **Sans montre** : « Commencer par mon plan » mène à Coaching, qui propose un plan sans aucune donnée.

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

## Demander un accord

Propriétaire, 25 déc. 2026 : « il y a plein d’accords de données […] sans que ce soit uniformisé », « simplifie ». Une seule
carte, `partials/_ask.html` (style dans `theme.css`, que les pages du téléphone chargent aussi) : des pictogrammes, une
question, « J’accepte » à côté de la sortie, « Le détail » replié. Un toucher suffit, jamais de case à cocher avant.

- **La question nomme** qui traite, quoi et pour quoi ; vers une IA, à qui et hors de l’Union européenne. Le détail complète, il ne
  porte jamais seul une de ces informations (lignes directrices 05/2020 du CEPD, § 69 et exemple 13).
- **Un accord par usage** (§ 44, 60) : la santé, l’ajustement par une IA, la discussion, un assistant. Chacun une seule fois, au
  premier besoin. Les données de santé partagées avec un assistant restent une case facultative, jamais cochée d’avance.
- **La sortie dit ce qu’elle fait** : « Pas maintenant » ; « Non merci » quand la question ne revient pas ; « Refuser et
  effacer » quand des données sont déjà là.
- Changer la forme ne change pas `HEALTH_CONSENT_VERSION` ; en dire plus, si.

## Sans rechargement

Propriétaire, 25 déc. 2026 : « Uniformise toute l’app pour que ce soit fluide ». Une fois connecté, tout le site tient
dans un seul document (`app/static/js/tab-navigation.js`) : un lien, un onglet, le retour ou un formulaire remplacent
`#main-content`, et `#page-scripts` avec lui.

- **La page affichée reste jusqu’à la suivante.** Un fin trait en haut après 120 ms d’attente ; jamais d’écran vide.
- **L’attente** (propriétaire, 26 déc. 2026 : « Il faut revoir les écrans de chargements aussi que ce soit le skeleton
  non ? ») : une autre page qui n’est pas gardée et tarde plus de 300 ms est dessinée en gris (`.pf-skel`, formes par
  adresse dans `SHAPES`) par-dessus la page affichée, 300 ms au moins une fois montrée, pour ne jamais clignoter. Une
  page qui vient tout de suite, la même page relue ou un formulaire envoyé n’en montrent pas. L’app dessine les mêmes
  formes avant sa première page et pendant un document entier (`mobile/src/skeleton.tsx`). La roue reste pour une
  action en cours dans un bouton (synchroniser, lire un GPX) ou avec son texte (« Lecture d’Apple Santé… »).
- **Une page quittée reste vivante** (huit au plus, en mémoire seulement) : elle revient telle quelle, puis le serveur est
  relu en silence si elle a plus de 15 s, et la page n’est redessinée que si quelque chose a changé.
- **Une modification**, où qu’elle soit faite, périme toutes les pages gardées : elles sont relues avant d’être montrées.
- **Les autres onglets** sont lus d’avance, une fois la page au repos.
- **Documents entiers** : connexion, consentement santé, page de discussion, exports, impression (`OUT`), et tout ce qui
  n’est pas dans `IN`. `mobile/src/navigation.ts` (`soft`) tient les mêmes listes ; un test les compare.
- **Une app installée avant** (sans `paceforgeNativeSoft`) garde ses chargements, sauf entre Santé et Activités.

Pour écrire une page :

- Son script est relancé à chaque affichage neuf. Un écouteur posé sur `window`, `document` ou `body` par une page est
  retiré quand elle part et remis quand elle revient (`pfScope`, `base.html`) ; rien à faire de plus.
- Un formulaire envoyé par un script : `pfSend(form)`, jamais `form.submit()`. Relire la page :
  `paceforgeTabs.reload()`, jamais `location.reload()`.
- `pf:leave` avant de partir, `pf:tabchange` une fois la page en place.
- Le jeton des formulaires vient de l’identifiant de session (`app/csrf.py`) : deux pages lues en même temps ont le même.

### Un réglage répond au doigt

Propriétaire, 25 déc. 2026, sur « Quand peux-tu courir ? » : « Quand je clique sur matin ça met trop de temps à
charger ». Un réglage que sa page montre toute seule (pastille, liste, interrupteur) porte `data-pf-save` sur son
formulaire (`app/static/js/quick-save.js`) : il change sous le doigt, part derrière, et la page n’est pas redessinée.

- Plusieurs touches de suite : une demande à la fois, le dernier choix en dernier, aucun perdu.
- La route répond `saved(request, url)` (`app/quick_save.py`) : 204 quand le choix est gardé. Toute autre réponse
  (refus, session expirée) s’affiche en message, et la page relue montre ce qui est vrai.
- Pas de `data-pf-save` si le reste de la page doit changer avec le choix : `pfSend(form)`.
- Pendant une mise en ligne (502 à 504, une vingtaine de secondes), le choix et la page demandée sont renvoyés d’eux-mêmes
  pendant 45 s ; la page affichée reste.

Mesuré sur la préversion locale (processeur ralenti 4 fois, 120 ms de réseau) : onglet déjà vu 1,2 à 2,4 s avant,
0,1 à 0,3 s après ; retour 0,6 s avant, 0,1 s après. Pas une mesure sur un vrai iPhone.

Vérification : `tests/browser/quick-save.cjs`, `one-document.cjs`, `tab-navigation.cjs`, `tab-navigation-cancel.cjs`.
