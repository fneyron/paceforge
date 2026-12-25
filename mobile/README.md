# PaceForge mobile

Application iOS / Android avec **Santé comme tableau de bord**, son premier écran
(quatre onglets natifs, dans l’ordre du site : Santé, Coaching, Courses, Activités).
Les connexions restent accessibles par le bouton « Réglages », avec Apple Santé / Health Connect en premier. Les écrans du compte partagent une seule WebView HTTPS ; sa barre
de navigation web et son bandeau sont masqués dans l’application. Le compte
PaceForge fonctionne sans Strava. Garmin, COROS et Strava restent des connexions
serveur ; leurs écrans sont dans l’application (propriétaire, 17 octobre 2026 :
« tout dans l’application »). COROS et Strava se connectent dans une feuille de
connexion ouverte par-dessus l’application (ASWebAuthenticationSession sur
iPhone, Custom Tabs sur Android), qui se referme d’elle-même sur
`paceforge://devices` avec le résultat. Garmin ne se connecte plus que par sa
connexion officielle, dans la même feuille, quand le serveur l’offre (`official`) :
l’ancienne connexion, qui demandait le mot de passe Garmin, est fermée depuis le
4 décembre 2026 ; tant que le serveur la dit fermée (`closed`), l’écran n’a ni ligne
ni bouton Garmin, seulement la phrase du serveur pour un ancien athlète Garmin. Depuis le 16 décembre 2026 (propriétaire : « tout sur la même page »), Réglages est
une seule page, le `/settings` du site : connexions (Oura et WHOOP compris), profil,
apparence et compte. L’app vérifie d’abord le compte (`/mobile/connections`), puis
charge la page ; ses lignes ouvrent les écrans de l’app (`/connect/…`, `/auth/strava`,
`/coros/connect`, et `/mobile/devices` pour Apple Santé), qui lancent la feuille de
connexion quand le service n’est pas relié. La liste native ne reste que pour dire un
problème (« Détails › », Apple Santé à confirmer). La classe `pf-native-settings`
montre les lignes dans l’app ; une app plus ancienne garde sa liste et « Gérer mes
connexions ».

Santé `/sante` est l’écran principal. L’ancien lien `/accueil` y redirige,
y compris pour les anciennes versions installées. Les sources restent dans les
réglages ; les dates se lisent en touchant les points des graphiques. Les valeurs
anciennes restent signalées. Le thème et le compte sont accessibles dans Réglages.
Les données absentes restent absentes ; une synchronisation récente n’est pas
présentée comme la preuve d’un relevé récent.

Santé et Activités partagent aussi leur document : revenir à un écran déjà
consulté le réaffiche depuis la mémoire de cette WebView, puis vérifie ses
données en arrière-plan. Ces deux vues sont limitées en taille et à cinq minutes,
effacées lors d’une actualisation, d’un changement de jour, de compte ou d’une
session expirée. Les mesures ne sont copiées dans aucun stockage persistant.
Les premiers accès, les détails et Courses gardent leur chargement réseau ;
les sauvegardes du plan restent attendues avant le départ. Les anciennes versions
du serveur déclenchent le chargement complet habituel. Voir les mesures et
limites dans [l’audit de fluidité](../docs/mobile-fluidite.md).

**Coaching** (version 1.1.0, [règles](../docs/coaching.md)) est le deuxième onglet (le quatrième avant le
25 novembre 2026) : il ouvre `/coaching`,
garde son dernier écran comme les autres, et se charge comme Courses (un document complet, pas la navigation
douce de Santé et Activités). L’app annonce cet onglet aux pages (`pf-native-coaching` sur `<html>`,
`appShellScript`) : elles masquent alors la carte d’entrée d’Activités et le retour « ‹ Activités », que seules
les versions installées avant l’onglet affichent encore. « S’abonner au calendrier » est le seul lien hors
`https://` que l’app remet au système (`Linking.openURL`), sous une seule forme vérifiée,
`webcal://paceforge.fr/coaching/cal/<jeton>.ics` (`calendarFeedUrl`) : Calendrier propose l’abonnement. Ce
comportement n’a pas été essayé sur un appareil.

**« Mon agenda » › « Calendrier de l’iPhone »** (sur iPhone seulement, [règles](../docs/coaching.md)) : l’app
annonce qu’elle sait lire les calendriers du téléphone (`pf-native-calendar`, `phoneCalendarShellScript`) ; sur un
toucher de la page, elle demande l’accès complet aux calendriers (`expo-calendar`, iOS 17+ :
`NSCalendarsFullAccessUsageDescription`), lit les 21 prochains jours et remet à la page **seulement** des
intervalles occupés en secondes UTC (`src/phone-calendar.ts`, testé), que la page envoie au serveur dans sa
session. Titres, lieux, notes, participants et noms de calendrier restent sur le téléphone. Relue sans invite quand
Coaching se charge et que la dernière lecture a plus de 3 heures ; un refus donne « Ouvrir les réglages »
(`Linking.openSettings`). Les permissions Android du module sont bloquées. Pas essayé sur un appareil.

## Connexions par service

L’écran Connexions regroupe les comptes COROS, Garmin et Strava, ainsi que
Apple Santé / Health Connect, chacun avec l’icône de son application (l’icône
Apple Santé fournie par Apple, celles de l’App Store pour COROS, Garmin Connect
et Strava). Chaque connexion a le même écran que celui d’Apple Santé : son
état, ce qu’elle apporte, sa dernière synchronisation, et deux actions,
« Synchroniser » et « Déconnecter » (confirmée), ou « Connecter ».
L’utilisateur choisit ses services ; aucun modèle de montre n’est requis.
Les états des comptes viennent de `/mobile/connections`, via la session de la
WebView avec vérification d’origine, de route et de nonce, sans jeton fournisseur.
Ils sont actualisés à l’ouverture de cet écran, après chaque action et à la
fermeture de la feuille de connexion (plus de lien « Actualiser »). Une
lecture impossible reste « État à vérifier », jamais un faux « Non connecté ».
Cette vérification utilise un `fetch` JSON dans le document déjà chargé, avec
les mêmes cookies et un nonce à usage unique. Elle ne remplace plus la page par
un pont, puis par un second chargement au retour. Revenir à l’onglet précédent
réaffiche son document, sa position et ses graphiques immédiatement. Une lecture
lente peut être quittée par un onglet ; sa réponse tardive est ignorée. Si la
session a expiré, le formulaire de connexion reprend le parcours. Si le compte
a changé, les destinations et copies de l’ancien compte sont invalidées et une
nouvelle page est chargée. Les anciens compagnons gardent leur pont HTML.

Les actions passent par la même session : un `POST /mobile/connections` (même
site uniquement, nonce à usage unique) depuis le document chargé, jamais par la
page-pont. « Connecter » COROS ou Strava reçoit un lien à usage unique valable
deux minutes, porté dans le fragment de l’URL (jamais journalisé) : il ouvre la
session de la feuille, éphémère, puis la connexion du service.

L’écran « Autres marques » est retiré (17 octobre 2026). Si l’application d’une
autre marque partage des données avec Strava ou le référentiel santé du
téléphone, l’utilisateur peut connecter ce service intermédiaire ; l’aide le
rappelle.

Les appareils et capteurs se synchronisent avec l’application du fabricant ou
celle qui enregistre la séance. Les données disponibles dans les activités
partagées passent par ce compte. L’application ne recherche ni n’appaire de
brassard ou de ceinture séparément. La lecture Bluetooth directe des versions
1.0.0 (3) et (4), son SDK et ses permissions ont été retirés. Le pouls en direct
n’est plus proposé. Les enregistrements des fournisseurs restent conservés.

Avant Android 14, Health Connect est une application à part : sans elle, ou trop
ancienne, `initialize()` échoue avec « Service not available ». L’app demande donc
d’abord son état (`missing()`), le dit en une phrase et propose « Installer Health
Connect » avant toute association ; ce n’est pas un problème de l’app et il ne
remonte pas (docs/problemes.md).

« Connecter Apple Santé / Health Connect » enchaîne confirmation du compte
(PKCE, avec l’accord pour les données de santé s’il manque : la case de la page
d’association), demande des permissions puis première lecture et envoi. Une association
existante vérifie d’abord le compte web. Une permission demandée ne signifie pas
permission accordée : « Connecté » décrit l’association, pas la fraîcheur des
mesures. Le dernier envoi réel est daté dans le détail, qui n’a que deux actions
(propriétaire, 17 octobre 2026) : « Synchroniser » et « Déconnecter » (confirmée).
L’actualisation est automatique dès l’association : plus d’interrupteur.
L’aide explique le partage des balances et applications sportives vers un
service compatible, sans associer la connexion à un modèle précis.

Sur iPhone, une synchronisation au premier plan (ouverture, retour,
« Synchroniser ») présente d’elle-même la demande d’autorisation d’une
catégorie jamais demandée, notamment après une mise à jour ajoutant le sommeil
ou la VFC ; iOS ne la montre qu’une fois. Une lecture en arrière-plan ne demande
rien : la catégorie n’est pas interrogée et le reçu indique « Touche
« Synchroniser » pour l’accorder ». Les autres catégories restent lisibles. Ce
contrôle ne révèle pas l’accord ou le refus de lecture ; une lecture vide après
la demande reste une absence de mesure, jamais un zéro. Health Connect n’a pas
d’état « jamais demandé » : « Synchroniser » propose à nouveau une permission non
accordée (lecture en arrière-plan comprise), jamais une synchronisation
automatique.
Le conseil de déverrouiller l’iPhone est réservé aux données protégées
indisponibles ; les délais, erreurs de lecture et erreurs de traitement des
nuits ont des messages distincts. Un contrôle d’autorisation expiré ne lance
pas de lecture native tardive.

À l’ouverture, au retour et lors d’une actualisation de Santé/Activités, la
vérification du compte utilise un `fetch` authentifié dans la WebView existante,
sans quitter la page. Origine, chemin, nonce et compte associé sont contrôlés
avant toute lecture santé. Une modification de période dans l’URL est permise.
L’association et la synchronisation explicite depuis Réglages utilisent la même
WebView, masquée derrière la progression native pendant leur pont. La page renvoie sa réponse
jusqu’à l’accusé de réception (30 s maximum). Le natif vérifie origine, route
et nonce/challenge, puis consomme la demande avant tout travail asynchrone.
Une réponse répétée ne relance ni l’association ni la synchronisation. La fin,
l’échec ou l’expiration ramènent à un écran utilisable ; les pages techniques
ne deviennent jamais une destination de retour. Une session expirée affiche
toujours le formulaire de connexion avant de reprendre la vérification.
Le document réellement chargé est suivi séparément de la destination demandée.
Une réponse de navigation tardive vers un pont terminé force le retour à un
écran, même si React demandait déjà cette adresse. Le pont reste masqué pendant
ce chargement. Après accusé de réception, les anciennes versions reçoivent aussi
une redirection de la page vers Santé ; un lien « Ouvrir Santé » reste disponible.

## Défilement et actualisation

Sur iPhone, tirer depuis le haut de **Santé ou Activités** utilise le contrôle
de rafraîchissement iOS. C’est le seul déclencheur visible sur ces écrans : aucun
bouton supplémentaire dans l’en-tête. L’action d’accessibilité « Actualiser les
données » du titre PaceForge propose le même parcours à VoiceOver/TalkBack.
Les opérations explicites restent disponibles dans les connexions, notamment
sur Android où ce geste WebView n’est pas proposé. Ni les formulaires ni une
course en préparation ne sont rechargés par ce geste.

Sur **Coaching**, le même geste recharge simplement la page (`reloadable`), qui
relit le plan : le jour, les nouvelles activités. Il ne lance aucune lecture du
téléphone ni synchronisation des montres, et n’existe pas sur « Refaire le
plan », un formulaire.

L’action vérifie le compte, relit les mesures autorisées du téléphone associé,
relance COROS et Strava connectés, puis remplace le contenu sans navigation.
Un seul indicateur discret accompagne l’action manuelle, sans bouton ni message
flottant. Les reprises automatiques restent silencieuses. Un échec affiche une
ligne qui nomme le service concerné et ouvre son détail ; les causes et le reçu
restent accessibles. Le détail Apple Santé ouvre directement le reçu local, même sans réseau ;
l’alerte indique la catégorie ou l’étape en échec. Un refus serveur mentionne son
code et, si disponible, le champ concerné sans recopier les données de santé
de sa réponse. Les erreurs du téléphone et des services sont indépendantes :
la réussite de l’un n’efface pas l’échec de l’autre. Une réussite serveur efface
explicitement son ancienne alerte. Aucun message de succès n’est ajouté. Les sections
ouvertes, le point sélectionné et la position sont conservés. Le remplacement
attend la fin du geste et du défilement ; les anciennes semaines d’activités
déjà ouvertes restent consultables. Les mises à jour automatiques utilisent le
même remplacement discret. Les requêtes sont bornées et une double demande
rejoint celle en cours. Voir [audit et limites des tests](../docs/mobile-fluidite.md).

Un envoi confirmé en arrière-plan marque aussi le document déjà ouvert comme
à actualiser. Au retour dans Santé ou Activités, son contenu est remplacé sans
navigation ni nouvelle lecture Santé, en conservant défilement et sélection.
Une course en édition et une copie hors connexion ne sont pas actualisées.
Un reçu sans nouvelle donnée ne provoque aucun rafraîchissement supplémentaire.

Santé conserve trois cadrans de même importance : Sommeil, Récupération et
Entraînement. Chacun ouvre son détail, dans le même ordre. Les graphiques
de la dernière nuit et de récupération restent visibles ; l’historique détaillé
du sommeil, les mesures nocturnes, les mesures quotidiennes et la méthode se déplient au toucher. Les bilans partiels et références
provisoires restent signalés, avec les mesures utilisées dans le détail de
récupération. Ce changement d’interface ne modifie ni les mesures reçues ni les
coefficients des calculs.

Les cartes partagent une même surface, une typographie système et des espacements
réguliers. Le thème du site est transmis à l’en-tête et à la navigation natifs,
y compris après une modification dans Réglages. Les trois cadrans restent de
même taille, sans mettre la récupération au-dessus des deux autres.

## Plans hors connexion

Dans une course enregistrée, le menu ⋯ propose « Garder hors connexion ».
Les modifications sont d’abord sauvegardées sur le compte ; le serveur produit
une copie des horaires, points de passage, ravitaillements et barrières horaires.
La copie native est ensuite consultable depuis « Plans hors connexion » dans
Courses, ou depuis l’écran d’erreur réseau de cet onglet, même après redémarrage
de l’app. Santé et Activités proposent uniquement de réessayer leur chargement.
La date de copie est affichée. Répéter l’action remplace la copie ; il n’y a pas
de mise à jour automatique. Carte, édition et export restent en ligne.
Fermer une copie réaffiche la course encore chargée sans nouvelle requête.
Un écran ayant échoué ou une page différente reste rechargé normalement.

La bibliothèque locale utilise `expo-file-system` 57.0.7 dans le répertoire des
documents de l’application, avec deux fichiers alternés et un index de compte
commis dans SecureStore seulement après écriture. La déconnexion explicite et
le changement de compte invalident l’index avant de remplacer les fichiers ;
une session expirée (page de connexion sans déconnexion explicite, les sessions
durent 90 jours) conserve les copies : au matin d’une course, le plan reste
lisible sans se reconnecter.
Les réponses sont liées à l’origine HTTPS, à la page courante, au nonce et à la
course demandée. Les champs sont sélectionnés et validés avant stockage ;
aucun HTML authentifié, jeton ou relevé Santé n’est enregistré dans ces copies.
Les limites sont vingt plans, mille points par plan, 256 ko par réponse et un
million de caractères pour la bibliothèque. Les anciennes versions du compagnon
ne montrent pas ces actions.

`tests/browser/native/offline.cjs` couvre fermeture/réouverture sans page web,
passage après minuit, réponses répétées, échecs d’écriture disque et SecureStore,
changement de compte et déconnexion. Les API natives y sont simulées : vérifier
également le mode avion et la persistance sur un iPhone avec la nouvelle build.

## Synchronisation livrée

- Lecture volontaire des **30 derniers jours** : poids, masse grasse, pas, FC et
  respiration sur la journée. Dernière pesée du jour ; totaux de pas calculés
  par HealthKit / Health Connect ; moyennes quotidiennes pour FC / respiration.
  Les totaux de pas HealthKit, fournis en nombres réels, sont arrondis au pas
  entier avant envoi pour respecter le contrat serveur.
- Lecture du sommeil sur **60 jours**, avec VFC (SDNN sur iPhone, RMSSD sur Android), FC et respiration
  à l'intérieur des périodes de sommeil mesurées, du même auteur/appareil.
  Les intervalles sont envoyés à `/api/mobile/nights` puis réduits sur le serveur.
  Règle des sessions (`night-samples.ts`) : les relevés d’un même auteur/appareil
  sont découpés en sessions par les silences de plus de 90 min ; deux sessions
  consécutives à moins de 3 h l’une de l’autre sont réunies si aucune ne contient
  de réveil (« awake ») et si chacune compte au moins une heure de sommeil (un
  long réveil nocturne d’un auteur qui n’enregistre pas ses réveils ne transforme
  pas le début de la nuit en sieste ; une somnolence avant le coucher ou une
  sieste reste à part ; la règle ne regarde que deux sessions, la forme d’une
  nuit ne dépend donc pas de la fenêtre lue ; le serveur ne compte que le
  sommeil mesuré, jamais un silence). Sur un jour de réveil, la session la plus
  longue (≥ 3 h) est la nuit,
  les autres (≤ 6 h) des siestes ; des siestes invraisemblables (plus de 12, ou
  plus de 10 h) sont écartées sans écarter la nuit.
  Les moyennes quotidiennes restent exclues. SDNN ne devient jamais RMSSD.
  Aucune écriture dans le référentiel santé du téléphone. 
- Sur **Android** (`health-connect-nights.ts`, 24 déc. 2026), les nuits de Health
  Connect prennent le même chemin et les mêmes règles de sessions. Une application
  est une source ; la FC est ramenée à une valeur par minute ; une session sans
  phases compte comme endormie du début à la fin, comme son application le dit.
  Health Connect n'ouvre que les 30 jours qui précèdent l'autorisation. Une
  application installée avant cette version demande sommeil et VFC au prochain
  « Synchroniser ». Une application qui n'écrit qu'une ou deux VFC par nuit (il en
  faut trois sur 2 h) ou aucune donne le sommeil sans la VFC. Pas encore essayé
  sur un téléphone.
- Les imports vont dans `mobile_daily`, avec leur plateforme, leurs sources et
  leur date, séparément des données nocturnes utilisées pour la récupération.
  Un envoi répété remplace le résumé du jour. Un total direct Garmin/COROS a
  priorité sur sa copie mobile ; les pas de plusieurs plateformes ne sont pas
  additionnés. Pour le poids et la masse grasse, la pesée horodatée la plus
  récente prime sur un ancien résumé journalier sans instant de mesure.
  Le poids du profil sportif reste une saisie manuelle distincte.
- Une lecture vide n'efface pas l'historique : sur iOS, refus d'accès et absence
  de données ne peuvent pas être distingués. Une suppression dans Apple Santé
  ne supprime donc pas automatiquement un ancien résumé PaceForge. L'écran
  « Téléphones associés » permet de supprimer tous les imports et accès mobiles.
- Synchronisation manuelle (Réglages ou geste d’actualisation) ; option à
  l’ouverture et au retour au premier plan, au plus toutes les 15 min. Dans les
  deux cas, lecture des 7 derniers jours avec recouvrement ; historique complet
  à la connexion du téléphone puis toutes les 6 h. Les jours et les nuits déjà
  confirmés par le serveur (au premier plan ou en arrière-plan, condensats
  couvrant les 60 jours relus, oubliés chaque jour) ne sont pas renvoyés, et
  une relecture complète n’est jamais retentée dans les dix minutes, même
  incomplète : quatre gestes en dix minutes restent sous la limite de 200
  requêtes (au plus 182 avec trois auteurs de sommeil). Une tentative partielle redevient
  éligible après 5 min, au prochain retour/ouverture. Un historique incomplet
  est relu entièrement à la reprise. Avec cette option, la synchronisation
  continue aussi en arrière-plan (section suivante) ; une tentative restée en
  attente est reprise dès l’ouverture, sans délai de 15 min.
- Mesures quotidiennes envoyées avant la lecture du sommeil. Les lectures
  natives ont un délai maximal ; un échec n’efface pas les imports confirmés.
  Sur iOS, les cinq catégories d’un jour sont lues en parallèle, puis le jour
  précédent ; les trois catégories cardiaques d’une nuit suivent le même principe.
  L’application distingue délai dépassé et lecture indisponible, sans en déduire
  un refus d’autorisation. Une réponse vide reste une lecture vide, jamais un zéro.
  Une nuit rejetée n’empêche pas l’envoi des suivantes ; les erreurs réseau ou
  de compte interrompent l’envoi et la reprise est idempotente.
- Réglages conserve un reçu dans SecureStore, lié au compte : tentative complète
  ou partielle, dernier envoi confirmé, dernière pesée lue et dernière pesée
  retenue par le serveur (ces deux pesées ne sont plus affichées depuis le
  17 octobre 2026). Un ancien relevé ignoré n’est pas compté comme reçu.
  Ni une réponse HTTP réussie ni une lecture vide ne prouvent une mesure récente.
- Sans l’accord du compte pour ses données de santé (RGPD art. 9, exigé par le
  site depuis le 31 octobre 2026), le serveur refuse chaque envoi avant de le lire
  (403 `health_consent_required`). C’est un état, pas une erreur : la phrase du
  serveur s’affiche une fois, sans étape ni code, avec « Ouvrir Santé » (la carte
  « J’accepte » de `/sante`) ; Santé demande l’accord elle-même, la bannière
  n’apparaît donc que sur les autres écrans, et Réglages indique « Accord à donner ».
  Rien n’est marqué envoyé, les jetons Health Connect ne bougent pas, les nuits
  sont relues ; le téléphone reste associé (ni reconnexion ni délai d’attente).
  Au premier plan, la cadence reste celle d’une synchronisation incomplète, et le
  retour sur Santé ou Activités après la page d’accord synchronise aussitôt ; en
  arrière-plan, chaque réveil envoie une fois et s’arrête au refus. Le premier
  envoi accepté envoie tout et efface l’état.
- Senssun Health iOS doit écrire ses pesées dans Apple Santé. Aucun accès direct
  à EXZACT/Senssun n'est supposé. Senssun → Health Connect sur Android reste à
  vérifier sur le téléphone concerné.

## Synchronisation en arrière-plan

Exigence du propriétaire : les pesées de la balance (Senssun Health → Apple Santé)
et les nuits arrivent dans PaceForge sans ouvrir l’application. Elle suit
l’association du téléphone (plus d’interrupteur depuis le 17 octobre 2026 ; un
ancien choix enregistré est ignoré) ; elle est désactivée à la dissociation, si la session du site montre un
autre compte, à la déconnexion du site et sur un jeton refusé (401, avec la
demande de reconnexion dans Réglages).

- **iPhone.** Après l’autorisation Apple Santé, l’application enregistre la
  livraison immédiate en arrière-plan du poids, de la masse grasse et du sommeil
  (`configureBackgroundTypes`, entitlement
  `com.apple.developer.healthkit.background-delivery`). iOS réveille alors
  l’application après une nouvelle pesée ou une nuit enregistrée par une montre ;
  les observateurs sont réenregistrés nativement à chaque lancement, avant le
  JavaScript ; une erreur signalée par un observateur est journalisée, sans
  lecture (la tâche horaire rattrape). Il n’y a pas de JavaScript sans écran sur iOS : un réveil lance
  l’application entière, sans qu’iOS lui donne d’écran
  (`plugins/with-background-start`, nécessaire depuis le SDK iOS 27), mais la WebView ne se charge qu’au premier passage au
  premier plan. HealthKit garde l’application éveillée environ 25 s à partir de
  son signal, démarrage à froid compris : une fois les réveils regroupés (1,5 s),
  chaque réveil lit 3 jours et 3 nuits (8 s et 10 s de lecture, 3 s par requête,
  8 s par envoi) et se termine dans les 14 s qui suivent son arrivée dans le
  JavaScript. Une synchronisation à la fois : un réveil qui trouve une
  synchronisation en cours à l’écran l’attend dans ce délai, sinon il est repris
  dès qu’elle se termine. Une tâche `expo-background-task` (BGProcessingTask,
  réseau requis, au plus toutes les 60 min) est aussi programmée, mais iOS la lance
  surtout quand l’iPhone est inactif, le plus souvent verrouillé : elle ne peut
  alors rien lire et ne garantit aucun rattrapage.
- **Android.** WorkManager (`expo-background-task`, environ toutes les 60 min)
  exécute la lecture sans écran, avec la permission
  `READ_HEALTH_DATA_IN_BACKGROUND`, demandée à l’association et par « Synchroniser » tant qu’elle manque.
  Un jeton de changements Health Connect par catégorie, et un pour les nuits,
  indique ce qui a changé : seules ces catégories sont relues sur 3 jours ; un jeton expiré relit 7 jours ;
  un refus de quota arrête la lecture jusqu’à l’heure suivante.
- **Envois.** Un condensat des valeurs déjà envoyées évite les renvois identiques
  (oublié chaque jour) ; le serveur ignore aussi un renvoi identique, sans
  changer la version des données de Santé. L’expiration du jeton avance à chaque
  utilisation, y compris en arrière-plan. Le serveur limite chaque téléphone à
  200 requêtes par 10 min (429, réessai plus tard) et la taille des envois.
  Une déconnexion ou un changement de compte interrompt les nouvelles lectures
  et les nouveaux envois du traitement en cours. Une requête déjà partie peut
  finir sur le compte auquel elle était autorisée. Les décisions de connexion
  et les empreintes/curseurs sont stockés séparément, liés au compte et à une
  génération d’association : une réponse tardive ne peut pas rétablir un ancien
  consentement. Association, dissociation et rotation partagent le même verrou.
  Un traitement commencé reste « en attente » sur disque jusqu’à sa fin, afin
  qu’une fermeture par iOS permette une reprise dès la prochaine ouverture.
- **Trousseau.** L’association, son reçu et l’index des plans hors connexion
  sont lisibles après le premier déverrouillage suivant un redémarrage
  (`AFTER_FIRST_UNLOCK_THIS_DEVICE_ONLY`, migration unique des anciens éléments).
  Un trousseau verrouillé n’est jamais lu comme « non associé », et les plans
  hors connexion ne sont plus remplacés par une bibliothèque vide. iOS conserve
  ces éléments après une désinstallation : un marqueur dans les documents de
  l’application (supprimés avec elle) distingue une réinstallation, qui efface
  l’association, le reçu, l’état d’arrière-plan et l’index hors
  connexion, d’une mise à jour, qui les garde.

Limites, sans contournement possible :

- **iPhone verrouillé** : les données Santé sont chiffrées, aucune lecture n’est
  possible. Le reçu passe « en attente » ; la mesure part au réveil suivant si
  l’iPhone est alors déverrouillé (nouvelle pesée ou nouvelle nuit), sinon à
  l’ouverture de l’application.
- **Application fermée de force** (balayée dans le sélecteur) : iOS ne la réveille
  plus jusqu’à sa prochaine ouverture.
- **Mode économie d’énergie, « Actualisation en arrière-plan » désactivée** :
  iOS peut retarder ou supprimer les réveils, et la tâche périodique peut ne pas
  s’exécuter.
- **Avant le premier déverrouillage après un redémarrage** : ni Santé ni le
  trousseau ne sont lisibles.
- **Sans réseau** : la lecture a lieu, l’envoi échoue ; HealthKit ne renvoie pas
  lui-même la notification et rien n’est mis de côté. La mesure part au réveil
  suivant (iPhone déverrouillé) ou à l’ouverture, pas au retour du réseau.
- **Android** : économies de batterie du fabricant, Doze et quotas Health Connect
  en arrière-plan peuvent espacer les lectures.

Après `expo prebuild`, `python3 scripts/check-background-sync.py` vérifie
l’entitlement, le mode « processing », `BGTaskSchedulerPermittedIdentifiers` et
la permission Android (la CI le fait). Le profil de provisionnement doit contenir
l’entitlement de livraison en arrière-plan : le workflow TestFlight fige les
accès (`--freeze-credentials`), il faut donc régénérer le profil une fois
(voir `docs/testflight-without-expo-build-quota.md`). La vérification de l’IPA
s’arrête sinon.

`tests/browser/native/background.cjs` simule un lancement sans écran, des
réveils groupés, un trousseau verrouillé, un jeton refusé et la déconnexion du
site (API natives simulées). À vérifier sur appareil, avec la nouvelle build :

1. Pesée Senssun, iPhone déverrouillé, application en arrière-plan : la pesée
   arrive dans PaceForge (Santé sur le site) sans ouvrir l’application ; noter
   le délai.
2. Même pesée, iPhone verrouillé : rien n’est lu ; après déverrouillage, au réveil
   suivant ou à l’ouverture, la pesée arrive ; Réglages n’affiche jamais
   « Non connecté ».
3. Nuit enregistrée par une montre, application non ouverte : la nuit arrive le
   matin, après la synchronisation de la montre.
4. Après une fermeture forcée : aucun envoi jusqu’à l’ouverture (limite iOS),
   puis reprise normale.
5. En mode économie d’énergie, puis avec l’actualisation en arrière-plan coupée.
6. En mode avion : pesée lue, envoi en échec ; une fois le réseau revenu, elle
   part au réveil suivant ou à l’ouverture (aucun envoi au seul retour du réseau).
7. Après un redémarrage, avant puis après le premier déverrouillage.
8. Plans hors connexion toujours présents après ces lancements en arrière-plan.
9. Android : accorder la permission en arrière-plan de Health Connect (« Synchroniser »),
   pesée Senssun/balance dans Health Connect, application fermée : envoi à la
   tâche suivante (jusqu’à environ une heure) ; refus de la permission : seule
   l’actualisation à l’ouverture reste ; mode avion et redémarrage comme sur iPhone.

## Association au compte

L'utilisateur se connecte au site dans l'application puis confirme le compte.
Code aléatoire valable 2 minutes, échange unique avec preuve SHA-256 d'un secret
conservé côté natif (PKCE), jeton limité aux imports, à sa révocation et à son
renouvellement, valable 180 jours après sa dernière utilisation. Au premier plan,
l’application le renouvelle tous les 30 jours ; l’ancien reste valable tant qu’il
sert encore (7 jours après sa dernière utilisation), jusqu’à la première
utilisation du nouveau. Seuls les condensats sont conservés
en base ; le jeton natif est dans SecureStore. Avant chaque lecture/envoi au
premier plan, une page du compte signe implicitement son identité via la session
HTTPS ; le pont vérifie URL exacte et nonce et refuse un compte différent. En
arrière-plan, sans page affichée, seul le jeton du téléphone sert : un autre
compte constaté au premier plan, une déconnexion du site ou un jeton refusé
arrêtent la synchronisation en arrière-plan. Aucune donnée ni aucun jeton n'est
placé dans une URL.

## Développement et installation

```sh
cd mobile
npm ci
npm run typecheck
npm test
npx expo prebuild --no-install
npm run android # Android Studio, SDK et appareil/émulateur nécessaires
npm run ios     # macOS et Xcode ; signature Apple pour un iPhone physique
```

Expo Go ne contient pas HealthKit/Health Connect : utiliser une compilation
native. `eas.json` fournit les profils de développement, de prévisualisation
(APK Android / distribution interne iOS) et de production. Configurer le projet
EAS sous le compte du propriétaire avant un build hébergé. La distribution iOS
exige les identifiants Apple Developer et, hors TestFlight, les appareils
provisionnés. L'envoi sur les stores n'est pas réalisé par un déploiement web.

```sh
npx expo export --platform ios --platform android
npx eas-cli build --platform android --profile preview
npx eas-cli build --platform ios --profile preview
```

La page de confidentialité est `https://paceforge.fr/mobile/privacy`. Les
permissions santé Android sont exclusivement en lecture ; le plugin local ajoute le
contrat d'autorisation et route les intentions de confidentialité vers cette
page. Les déclarations santé des stores doivent correspondre aux catégories réellement lues sur chaque plateforme.

## Envoi Android sur Google Play

Le workflow `Publish Android to Google Play` (`.github/workflows/android-play.yml`),
lancé à la main depuis `main`, compile l'Android App Bundle avec EAS sur le runner
(`eas build --local`, profil `production`) et le garde 30 jours en artefact. La clé
d'importation est gardée par EAS sous le compte Expo du propriétaire (`EXPO_TOKEN`,
déjà utilisé pour l'iPhone) : au premier lancement, EAS la génère lui-même, sans
qu'aucune clé ni mot de passe passe par le dépôt ou par une personne. Le
`versionCode` est attribué et incrémenté par EAS (`appVersionSource: remote`).

Activer la signature d'applications par Google Play : Google garde la clé de
signature de l'app, et une clé d'importation perdue se réinitialise depuis Play
Console. Google exige que le tout premier bundle soit importé à la main dans Play
Console ; ensuite, `PLAY_SERVICE_ACCOUNT_JSON` (compte de service avec accès à
l'application dans Play Console) permet au workflow d'envoyer lui-même sur la
piste choisie, en `draft` tant que l'application n'a jamais été publiée.

Depuis le 25 déc. 2026, `READ_SLEEP` et `READ_HEART_RATE_VARIABILITY` sont retirées de `app.json` : Google refuse
tout envoi, test interne compris, tant que sa déclaration santé ne les nomme pas. L’app ne lit donc pas encore les
nuits de Health Connect. Une fois la déclaration complétée, remettre ces deux lignes suffit (`src/health.android.ts`
les demande dès qu’elles y sont).

Dans Play Console : déclaration Health Connect (types lus : poids, masse grasse,
pas, fréquence cardiaque, fréquence respiratoire, sommeil, variabilité cardiaque, lecture en arrière-plan),
sécurité des données alignée sur l'App Store, politique de confidentialité
`https://paceforge.fr/mobile/privacy`. Le compte développeur est un compte
d'organisation (Hello Stay), dispensé du test fermé de 14 jours.

## Envoi iPhone sur TestFlight

La destination du profil `submit.production.ios` est la fiche App Store Connect
**6821579538**, fournie par le propriétaire, avec le bundle
**`Fr.paceforge.mobile`**. La fiche est accessible à l'équipe Apple autorisée :
<https://appstoreconnect.apple.com/apps/6821579538/testflight/ios>.

Le profil de compilation `production` produit une version iPhone destinée au
store (`distribution: store`, `simulator: false`) et incrémente son numéro.
Le projet est associé au compte Expo **`fneyron`**, sous l'identifiant EAS
**`4e22becd-175c-45e0-bf2d-3e40607a6305`** :
<https://expo.dev/accounts/fneyron/projects/paceforge>.
`app.json` conserve cette association ; il n'est pas nécessaire de recréer le
projet avec `eas init`.

Avant le premier envoi, le propriétaire doit connecter son compte Apple dans
EAS CLI pour configurer les certificats, le profil de provisionnement et l'accès
App Store Connect. Une connexion Apple dans le navigateur ne configure pas ces
accès pour EAS. Depuis un ordinateur personnel, dans `mobile/` :

```sh
npm ci
npx eas-cli@24.12.1 login
npx eas-cli@24.12.1 build --platform ios --profile production --auto-submit-with-profile production
```

Utiliser le compte Expo `fneyron`, puis le compte Apple propriétaire de la fiche
**6821579538**. Les invites de la compilation permettent de créer les accès
manquants ; saisir le mot de passe Apple et le code de validation uniquement dans
ce terminal personnel. Conserver le bundle **`Fr.paceforge.mobile`**, avec le
**F majuscule**, tel qu'enregistré dans Apple Developer : la recherche de
l'identifiant existant par EAS CLI 24.12.1 compare exactement la casse. La gestion
séparée des accès reste possible avec `eas credentials --platform ios`, profil
`production`.

L'application utilise HTTPS, le trousseau système via SecureStore et SHA-256
pour l'association, sans chiffrement personnalisé. La configuration
`ios.config.usesNonExemptEncryption: false` évite la question de déclaration de
chiffrement à chaque envoi. Réévaluer cette valeur si les usages cryptographiques
changent.

Après cette configuration, pour les envois suivants depuis `mobile/` :

```sh
npx eas-cli@latest build --platform ios --profile production --auto-submit-with-profile production
```

Cette commande compile une nouvelle version signée avec l'icône du projet et
l'envoie sur TestFlight. Après le traitement Apple, ajouter le propriétaire à
un groupe de test interne pour l'installer. La publication publique sur
l'App Store reste une étape distincte dans App Store Connect.

Pour exécuter la commande sans interaction, le compte Expo doit être accessible
via `EXPO_TOKEN` et les accès Apple doivent avoir été configurés au préalable.
Conserver les jetons et fichiers de signature dans le gestionnaire de secrets
de l'environnement de compilation ; ils ne font pas partie du dépôt.

## Validation avant diffusion

### Textes de confidentialité iOS

Le SDK HealthKit embarque des API de lecture et d'écriture. Apple exige donc
`NSHealthShareUsageDescription` et `NSHealthUpdateUsageDescription` dans le
`Info.plist`, même si PaceForge ne demande que des permissions de lecture.
Conserver les deux textes du plugin dans `app.json` ; ils ne donnent aucune
permission d’écriture. Après `expo prebuild`, vérifier le fichier généré :

```sh
python3 scripts/check-ios-health-privacy.py ios/PaceForge/Info.plist
```

La CI applique aussi ce contrôle au `Info.plist` de l'application compilée pour
le simulateur. Le script accepte également le fichier extrait d'un `.ipa` signé.

Le reste des métadonnées de diffusion est vérifié par
`python3 ../scripts/verify-ios-release.py --prebuilt ios/PaceForge app.json`
(CI, après `expo prebuild`) puis sur l’IPA signé (workflow TestFlight) : version
de `app.json`, textes français `NSFaceIDUsageDescription` (option
`faceIDPermission` d’expo-secure-store) et `NSLocalNetworkUsageDescription`
(`ios.infoPlist`), `CFBundleLocalizations` `["fr"]` et
`CFBundleDevelopmentRegion` `fr` (fiche App Store en français),
`UIUserInterfaceStyle` automatique, déclaration de chiffrement, modes
d’arrière-plan (`processing` seul : `plugins/without-background-fetch` retire
le `fetch` inutilisé ajouté par expo-task-manager) et `PrivacyInfo.xcprivacy`
(`ios.privacyManifests` : API à motif requis de React Native / Expo, données
Santé et identifiant de compte liées au compte, jamais de pistage). Les réponses
« Confidentialité de l’app » dans App Store Connect doivent rester cohérentes
avec ce manifeste. L’écran de lancement est la couleur de l’application, sans
image (`plugins/with-launch-screen`, iOS et Android).

### Icônes

`assets/icon.png` est l'icône carrée opaque de 1024 × 1024 pixels utilisée
pour iOS et les icônes Android classiques. Les coins sont découpés par le
système. `assets/adaptive-icon.png` conserve une marge supplémentaire pour
que le tracé reste visible dans les différents masques Android ; son fond
est assorti au `backgroundColor` de la configuration Expo.

`expo prebuild` génère les tailles natives à partir de ces fichiers. L'icône
App Store Connect / TestFlight sera transmise avec la prochaine compilation
iPhone signée : modifier les images ne met pas à jour une version déjà diffusée.

### Synchronisation

Les tests serveur couvrent association, rejeu, révocation, isolation des comptes,
unités, dates, import idempotent et priorité des sources. TypeScript, tests de
calendrier/changement d'heure/pont et export des bundles iOS/Android complètent
la vérification statique. Ils ne remplacent pas les essais sur appareils réels :

1. Association, connexion après expiration de session, changement de compte refusé.
2. Accepter une seule catégorie, puis refuser/retirer les autres ; aucun faux zéro.
3. Pesée Senssun déjà visible dans Apple Santé ; vérifier date, poids et source.
4. Deux envois successifs et correction d'une pesée ; une valeur par jour.
5. Pas provenant de montre + téléphone ; comparer au total de santé du système.
6. Coupure réseau, révocation depuis le site, retour au premier plan, reprise.
7. Écran de confidentialité ouvert depuis les permissions Health Connect.
8. Synchronisation en arrière-plan : liste de la section dédiée.

Le workflow mobile peut être lancé manuellement avec `platform=all`, `android`
ou `ios`. Il compile un APK Android avec SDK/NDK et/ou une application iOS native
Release pour le simulateur Apple Silicon sur l'image macOS `xcode-27` de GitHub, avec le
Xcode 27 le plus récent de l’image (`XCODE_MIN`, comme le workflow TestFlight).
L'artefact `paceforge-android-preview` est signé
avec la clé de test du projet généré, pour installation de test uniquement ;
il ne remplace pas une signature Play Store. Il n'inclut pas de serveur Metro.
L'artefact `paceforge-ios-simulator` contient l'application compressée, conservée
dès que la compilation a réussi. Elle inclut son bundle JavaScript et ne
nécessite pas Metro. Un simulateur iPhone avec la version d'iOS correspondant
au SDK Xcode démarre pendant la compilation. Un contrôle distinct vérifie
ensuite que l'application reste en cours d'exécution après lancement.
Ce contrôle est limité à douze minutes ;
en cas d'échec, son journal est conservé et la compilation reste téléchargeable.
L'artefact `paceforge-ios-simulator-screenshot` contient la capture si le
lancement a réussi. Après extraction de l'application sur un Mac Apple Silicon,
installer `PaceForge.app` dans un simulateur démarré avec
`xcrun simctl install booted /chemin/PaceForge.app`, puis
`xcrun simctl launch booted Fr.paceforge.mobile`.

Cette compilation sans signature ne peut pas être installée sur un iPhone
physique ni envoyée sur TestFlight. La distribution iOS signée nécessite le
compte Apple Developer du propriétaire. Les essais réels Senssun → Apple Santé
→ PaceForge et Health Connect restent à faire sur les appareils concernés ; un
lancement réussi dans le simulateur ne valide pas ces synchronisations.

## Nuits iOS et tests lactate — octobre 2026

Références de méthode et limites : `../docs/sante-evidence-2026-10.md`.
`night-samples.ts` regroupe les intervalles par auteur/appareil et fuseau de
l’échantillon (sinon fuseau actuel du téléphone). Le jour est celui du réveil.
« Au lit » et saisies manuelles sont exclus. Les éveils explicites prévalent
sur les chevauchements ; les trous ne deviennent pas du sommeil. Les durées
sont calculées en temps écoulé, y compris pendant les changements d’heure.

Le serveur exige 3 h de sommeil pour le principal, 12 relevés de FC ou
3 relevés de SDNN/respiration espacés sur au moins 2 h (heuristiques, non
critères cliniques). VFC : moyenne géométrique du SDNN reçu, sans conversion.
Les sources `Apple Santé:<empreinte>` sont distinctes des imports directs.
Les identifiants matériels sont hachés sur l’iPhone. Si HealthKit ne fournit
pas d’identifiant local, l’identité utilise le modèle matériel fourni : deux
exemplaires du même modèle peuvent alors être indiscernables. Les changements
de dispositif/méthode recommencent une référence lorsque l’identité change.

Les reprises sont idempotentes. Refus/lectures vides ne suppriment pas un
historique ; une modification de fenêtre invalide les anciens résumés cardiaques.
La suppression des imports mobiles supprime aussi ces nuits. Révoquer un
accès conserve les données. Réglages permet de préférer Apple Santé ; en
automatique, les connexions directes précèdent leurs copies Apple.

Lactate : repris le 17 décembre 2026 (`../docs/lactate-seuils.md`) ; le panneau « Seuils lactate » de Santé
s’affiche dans l’app comme sur le site. Aucune permission ajoutée.

## Une connexion essayée sur un vrai Android

Le banc de `tests/browser/native` joue les écrans dans un navigateur : il ne voit ni la WebView d’Android ni la fenêtre
de connexion de Chrome. Le job `android-emulator` de `.github/workflows/mobile.yml` installe donc l’app sur un émulateur
et parcourt l’app (`tests/android/walk.py`) : chaque connexion jusqu’au retour dans l’app, un refus, une
déconnexion, Health Connect, les onglets, une séance déplacée, les événements, les accords. Les pages des marques y
sont remplacées par une page de test. Ses captures d’écran sont dans l’artefact `paceforge-android-emulator`.
