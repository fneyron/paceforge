# Connecteurs officiels COROS, Garmin, Wahoo, Polar, Oura et WHOOP

Statut au 20 novembre 2026 : **code prêt, désactivé**. Les demandes d’accès sont envoyées : COROS Partner API
(courriel à api@coros.com, 15 nov. ; formulaire « COROS API Application » envoyé le 1er déc. au nom de Hello Stay, le propriétaire ayant accepté le « COROS API Agreement » ; COROS relit sa file une fois par mois et n’écrit qu’aux dossiers retenus. Contrat : **fait le 2 déc.**, pour les deux chemins COROS, la suppression des données COROS à la déconnexion (et un balayage horaire), « Données fournies par COROS » là où elles paraissent, la mention « pour la forme et la performance uniquement », l’avis avant l’accès et la page d’aide `/aide/coros` ; **reste au propriétaire** le programme de sécurité écrit, la notification d’un incident sous 24 h à privacy@ et security@coros.com, et le reste listé dans « Contrat COROS du 1er déc. 2026 ») ; Garmin Connect Developer Program, accès Business « Starter » (formulaire
envoyé au nom de Hello Stay le 20 nov., réponse de Garmin : « Thank you for your interest, we'll be reaching out
to you soon » ; aucune réponse au 4 déc., relance envoyée ce jour par le formulaire « Developer Contact Us » de Garmin, qui a répondu « Your information has been sent successfully. We'll be in touch soon. » ; réponse du support le 4 déc. : l’accès existe depuis le 20 nov. sur developerportal.garmin.com, société « Hello Stay (PaceForge) », compte contact@paceforge.fr, mot de passe posé le 4 déc. et gardé hors dépôt sur le Mac du propriétaire. Le 4 déc., sur décision du propriétaire (« J'accepte garmin et ferme l'ancienne ») : ancienne connexion Garmin fermée en ligne, puis déclaration et « Garmin Connect Developer Program Agreement » acceptés dans le portail (texte vérifié identique à celui qu’il a lu). Application « PaceForge » créée (Starter, OAuth 2.0, redirection `https://paceforge.fr/connect/garmin/callback`, Health API et Activity API), statut « Approved » ; identifiant et secret gardés hors dépôt sur le Mac du propriétaire. **Reste** : déclarer les adresses de push dans l’outil « API Tools » de Garmin, poser `GARMIN_CONNECT_CLIENT_ID`, `GARMIN_CONNECT_CLIENT_SECRET` et `GARMIN_CONNECT_ENABLED` dans Coolify (confirmation du propriétaire), puis l’essai sur un compte ; la mention Garmin selon sa charte et la clause des CGU sont **faites le 4 déc.**, il reste au propriétaire ce que liste « Contrat Garmin du 4 déc. 2026 › Ce qui reste hors du code »). Autres demandes du 20 nov., sans code de connecteur à ce jour : Suunto Partner Program avec accès
Cloud API (contrat signé au nom de Hello Stay, réponse sous deux semaines). Wahoo Cloud API, app de production
« PaceForge » en lecture seule (`user_read`, `workouts_read`, `offline_data`, webhook `/webhook/wahoo`), **approuvée
le 20 nov.** ; Polar AccessLink (libre-service), client « PaceForge » créé le 20 nov. (exercices, activité du jour,
informations physiques ; redirect `/connect/polar/callback`) : **actif en production** (constaté le 23 déc. ;
séances, et depuis ce jour nuits et FC du jour : voir « Polar : nuits et FC du jour »). Comptes au nom de contact@paceforge.fr ; secrets hors
dépôt, sur le Mac du propriétaire. Strava : compte « PaceForge App » créé, mais l’API Strava exige un abonnement payant
pour créer l’app. Tant que les identifiants ne sont pas arrivés et
posés dans Coolify, rien ne change pour personne : aucune route (404), aucune page, aucune tâche planifiée, aucun
appel sortant, aucune ligne dans la politique de confidentialité.

Un connecteur est **actif** seulement si son drapeau est à `true` **et** son client id et son secret sont posés
(`settings.coros_partner_ready`, `settings.garmin_connect_ready`, `settings.wahoo_cloud_ready`,
`settings.polar_accesslink_ready`, `settings.oura_ready`, `settings.whoop_ready`). Le jeton du webhook Wahoo et la clé du webhook Polar n’activent rien : sans eux,
les pushes sont refusés (401) et seule la lecture périodique apporte les séances.

## Contrat COROS du 1er déc. 2026

### État des lieux avant le 2 déc.

Le « COROS API and Data Sharing Agreement » appelle « COROS Data » toute donnée venue de la plateforme COROS : ses
règles valent pour les deux chemins, le lien actuel (« lien MCP COROS », `services/coros.py`) comme la connexion
officielle (`connectors/coros_partner.py`, éteinte).

Ce que chaque chemin stockait avant ce chantier :
- Activités (`activities`) : une ligne par sortie, l’identifiant COROS dans `coros_activity_id` (labelId, le même sur
  les deux chemins). Une ligne que COROS a créée porte `raw_data.source = "coros"` (et `via =
  "coros_partner_api"` par la connexion officielle), le détail et les tours lus une fois (`raw_data.detail`,
  `raw_data.lap_data`, `laps` au format Strava). Une sortie déjà apportée par un autre service ne reçoit que
  l’identifiant COROS ; une ligne COROS reprise ensuite par Strava prend les champs de Strava mais garde les
  valeurs que Strava n’a pas (`activity_sources.adopt_watch_twin`, `merge_twins`) : rien n’y dit quelle colonne
  vient d’où, sauf le `raw_data` du service qui possède la ligne.
- Santé (`health_metrics`, source « COROS » sur les deux chemins) : sommeil et phases, siestes, VFC de nuit, FC de
  nuit, FC et pas du jour (marqueurs « montre portée ») ; la connexion officielle n’écrit que les pas (`details.via`).
  Aucun `health_samples` COROS. `users.health_source` n’est plus lue (24 déc. 2026).
- Dérivés stockés : l’état de « Adapter à ma forme » du plan (`coaching_plans.form_state`, dates des matins bas lues
  dans Santé, et les séances marquées `form`) ; le résultat d’une course rapproché d’une activité
  (`routes.result_json`) ; le reste (charge, repères, indices) est calculé à la lecture, avec des caches par
  processus qui se périment au moindre changement des lignes.
- Lien : jetons OAuth chiffrés (`coros_connections`, `official_connections`) ; jamais d’identifiant ni de mot de passe
  COROS (art. 8.11 tenu).

« Déconnecter » : sur les deux chemins, les jetons sont révoqués (au mieux) et le lien oublié, **les données reçues
restaient** (« Les données déjà reçues restent »). Le retrait du consentement santé effaçait les mesures de santé,
pas les activités COROS. La suppression du compte efface tout (clés étrangères `ON DELETE CASCADE`). Aucun avis de
désautorisation venu de COROS n’était lu.

Affichage : aucune attribution de source nulle part (pas même pour Strava) ; aucun modèle de montre lu (les séances
du lien MCP n’en donnent pas ; le résumé de la connexion officielle n’est pas encore documenté, Strava donne
`device_name` dans le détail d’une activité). « PaceForge n’est pas un dispositif médical » figurait seulement dans la
politique de confidentialité et les CGU. Les écrans de connexion disaient « Tes nuits et tes activités arrivent
automatiquement » sans dire ce qui est lu, combien de temps c’est gardé ni comment l’effacer. Aucune page publique
d’aide pour COROS (pages publiques : `/`, `/methode`, `/privacy`, `/cgu`, `/mentions-legales`, `/developpeurs`).
La personne qui suit un plan ne lit aucune donnée de santé (« Séance adaptée ce matin », jamais pourquoi).

### Ce que fait le produit depuis le 2 déc. (`app/services/coros_data.py`)

- **Suppression** (art. 9.5, 7.2, 23.5) : « Déconnecter » COROS (Réglages, page de connexion, écran de l’app, sur les
  deux chemins), un avis de désautorisation poussé par COROS (`/webhook/coros`, forme supposée : un objet avec
  `openId` et `deauthorize`, `unbind`, `revoke`… dans `type`, `event`, `eventType`, `action` ou `status`) et le
  retrait du consentement santé suppriment dans la même requête, dès qu’aucun lien COROS ne reste : les lignes
  `health_metrics` de source « COROS » ; les activités que seul COROS avait ; celles dont COROS a écrit les champs
  et qu’une autre montre a seulement reliées (rien ne dit quelles valeurs cette montre aurait données : la ligne
  part, la montre la ramène à sa prochaine lecture de la période) ; sur une ligne que Strava ou une autre montre
  possède, l’identifiant COROS, le détail et les tours COROS, et, pour Strava, chaque colonne de mesure remise à la
  valeur de Strava (son `raw_data`), les tours qui n’ont pas la forme de Strava retirés, les dérivés recalculés.
  Une séance du plan faite avec une activité supprimée redevient « prévue » (le rapprochement la refait si une
  autre source ramène la sortie, la dit « pas faite » sinon) ; cochée « Fait » à la main, elle le reste. Le résultat
  de course rapproché d’une activité supprimée part ; les matins bas de « Adapter à ma forme » sont effacés
  (l’option reste). Balayage horaire (`paceforge.coros_retention`, :52) : toute donnée COROS d’un athlète sans lien
  COROS part dans l’heure (une synchro finie après la déconnexion, une requête échouée) ; un lien « à reconnecter »
  sans rien reçu depuis 60 jours (un accès retiré chez COROS y ressemble) est oublié avec ses données. Le
  remplacement de l’ancien lien par la connexion officielle ne supprime rien (le lien officiel continue les mêmes
  données). Sauvegardes : 8 semaines au plus, sous les 90 jours de l’art. 7.2 ; rien n’est construit pour elles.
- **Attribution** (art. 14.5) : une ligne « Données fournies par COROS » (« · <modèle> » seulement quand la donnée
  nomme la montre : un champ `deviceName`, `productName`… du résumé officiel, supposé, ou le `device_name` de Strava
  s’il commence par COROS ; le lien MCP n’en donne aucun) sous la date d’une activité COROS, sous l’en-tête
  d’Activités, sous les cadrans de Santé (au-dessus de toutes ses cartes, une fois), sur Coaching sous la ligne « récupération basse »
  et sous une sortie COROS rattachée à une séance. Depuis le 4 déc., Garmin a la sienne, par la même classe
  (« Contrat Garmin du 4 déc. 2026 ») ; aucune autre source n’en a.
- **Pour la forme seulement** (art. 7.5, 19.2 f) : « Pour la forme et la performance uniquement : ce n’est pas un
  avis médical. », une fois par écran qui lit quelque chose des données COROS (Santé en bas, Activités sous « FC en
  footing », Coaching sous la ligne de récupération), et dans la politique de confidentialité.
- **Avis avant l’accès** (art. 9.1) : `partials/coros_notice.html` sur Réglages, la page de connexion, le bloc
  officiel et la feuille de connexion de l’app : ce qui est lu, pour quoi, ni vente ni apprentissage automatique (les pages publiques ne nomment jamais l’IA), combien de temps,
  comment déconnecter et effacer, sans mot de passe COROS.
- **Page d’aide** : `/aide/coros` (pied de page public, sitemap) : connecter, ce qui est lu, déconnecter et effacer,
  contact@paceforge.fr. Elle ne parle pas de la connexion officielle tant qu’elle est éteinte.

### Ce qui reste hors du code (au propriétaire)

- Art. 11.1, 11.2, annexe B : un programme de sécurité écrit (non rédigé ici, à la demande).
- Art. 11.3, 4.5 : notifier COROS (privacy@coros.com, security@coros.com) sous 24 h de tout incident touchant des
  données COROS ou d’une fuite des identifiants d’API ; 11.4 : enquête et compte rendu.
- Art. 12 : les sous-traitants qui reçoivent des données COROS (OVH, hébergement et sauvegardes) liés par écrit à des
  obligations au moins aussi protectrices ; 12.3 : les nommer si COROS le demande.
- Art. 12, depuis le 4 déc. 2026 : **Anthropic** (Anthropic Ireland, Limited, le contractant des clients de l’EEE)
  devient un tel destinataire pour les athlètes qui activent « Ajustement par une IA »
  (docs/coaching.md › « L’ajustement par une IA ») : leurs séances COROS (durée, distance, D+, allure, fréquence
  cardiaque, tours) entrent dans le dossier envoyé. Avant d’allumer `PLAN_AI_ENABLED` avec un athlète COROS, il faut
  au propriétaire : le compte API d’Anthropic sous ses conditions commerciales (elles interdisent l’entraînement sur
  le contenu du client) et leur avenant de traitement des données (DPA, clauses contractuelles types pour les
  transferts hors UE), acceptés au nom de Hello Stay, gardés par écrit ; vérifier que ce DPA couvre des données de
  santé (sa version lue le 4 déc. 2026, du 24 févr. 2025, déclare « Special categories of personal data : None » : à
  faire compléter par Anthropic, ou ne pas envoyer l’état de récupération) ; et, si COROS le demande (12.3), le
  nommer. Garmin, lui, n’est jamais concerné : aucune donnée Garmin n’est envoyée et un athlète relié à Garmin n’a
  pas l’option.
- Art. 13 : audit et pièces sur demande ; 23.5 d : certifier la suppression sur demande.
- Art. 14.2, 14.3 : charte de marque COROS (aucun logo utilisé), aucune annonce publique sans accord écrit ;
  14.5 : adopter sous 30 jours un modèle d’attribution que COROS fournirait.
- Art. 8.6 : le lien MCP lit le serveur MCP public de COROS, avec l’autorisation de l’athlète ; à confirmer avec
  COROS qu’il compte parmi les « approved methods » jusqu’à l’ouverture de la connexion officielle.
- Depuis le 22 déc. 2026, le lien MCP écrit aussi, si l’athlète l’active dans Réglages : ses séances à venir, en un plan « PaceForge », dans son
  calendrier COROS, rien d’autre (docs/coaching.md › « Les séances sur la montre COROS »).
- Art. 8.12 : la personne qui suit un plan voit le nom, la durée et la distance des sorties de l’athlète (jamais
  une donnée de santé) ; si ces sorties viennent de COROS, c’est une donnée COROS montrée à un autre utilisateur, à
  faire valider par COROS comme fonction collaborative ou à masquer.
- Art. 8.12, depuis le 8 déc. 2026 (docs/coaching.md › « Ce que voit la personne qui suit ton plan ») : **avec
  l’accord explicite de l’athlète, donné pour chaque personne** (« Montrer aussi mon cardio et ma récupération à
  <Prénom> », éteint par défaut, révocable d’un toucher), la personne qui suit son plan voit aussi des données COROS
  de santé et ce qui en est calculé : la FC moyenne et la FC par tour des sorties COROS, les cibles de FC, la ligne
  « récupération basse » lue des nuits COROS, et la page « Santé de <Prénom> » (sommeil, VFC, FC de nuit, indice de
  récupération, charge, zones de FC), en lecture, chaque écran avec « Données fournies par COROS » et « Pour la forme
  et la performance uniquement : ce n’est pas un avis médical. ». C’est plus que le nom et la durée d’une sortie : à
  faire valider par COROS au même titre (fonction collaborative à l’initiative de l’utilisateur), ou à masquer pour
  les données COROS (le code ne fait pas de différence de source aujourd’hui). Rien n’a été envoyé à COROS.
- Art. 23.5 c : si le contrat prend fin, supprimer les données COROS sous 30 jours (déconnecter tous les liens
  COROS suffit : le balayage horaire efface le reste).
- L’app iPhone (`mobile/src/DevicesScreen.tsx`) confirme encore « Les mesures déjà reçues restent dans ton compte. »
  avant « Déconnecter COROS » : à corriger dans la prochaine version de l’app ; d’ici là la carte COROS de l’app dit
  « Déconnecter supprime tes données COROS de PaceForge. » (texte envoyé par le serveur).

## Contrat Garmin du 4 déc. 2026

Le « Garmin Connect Developer Program Agreement » (accepté le 4 déc. 2026, texte confidentiel, non versé au dépôt)
impose, avant d’ouvrir la connexion officielle : l’attribution de toute donnée venue d’un appareil Garmin selon les
« Garmin API Brand Guidelines » (art. 6.2, 6.4, 6.5 ; Garmin seul juge, et peut couper l’accès après 14 jours de
non-conformité), et des conditions d’utilisation qui protègent Garmin (art. 5.3). Ce chantier les construit ; tant
que `GARMIN_CONNECT_ENABLED` est à `false`, aucune donnée de ce type n’existe et rien ne change à l’écran.

### Ce que disent les guidelines (lues le 4 déc. 2026)

Source : https://developer.garmin.com/brand-guidelines/api-brand-guidelines/ et son PDF
`Garmin-Developer-API-Brand-Guidelines.pdf` (« V 6.30.2025 », modifié le 22 août 2025 sur le serveur) ; les pages
sœurs (overview, connect, connect-iq, pay, logo) renvoient à des logos et badges de marketing et au « Consumer Brand
Style Guide » (creative.garmin.com), sans règle d’attribution de plus. Retenu :
- **Libellé** : « Garmin [device model] », le modèle lu dans l’API ; « Garmin » seul si l’API ne le donne pas. Le
  logo « tag » Garmin est **facultatif** (« or simply be listed in appropriately sized text ») : aucun logo n’est
  utilisé.
- **Écrans principaux** (tableaux de bord, fils d’activités, cartes de synthèse) : la mention « directly beneath or
  adjacent to the primary title or heading », au-dessus de la ligne de flottaison, associée aux données, jamais dans
  une infobulle, une note de bas de page ou un pli.
- **Écrans secondaires** (détail, rapports, historique ; FC, pas…) : la mention dans chaque vue dépliée ou
  sous-écran ; une liste peut la porter une fois dans son en-tête ou par entrée ; captures, impressions et rapports
  la gardent.
- **Exports et API** : la mention à côté de la donnée, répétée à chaque page d’un export ; une API ou un webhook
  doit faire garder la mention au système qui reçoit.
- **Données combinées ou dérivées** (analyses, algorithmes, IA, mélange de sources) : Garmin cité comme source
  distincte ou contributrice, sans laisser croire que Garmin cautionne les autres données (« Acceptable: Insights
  derived in part from Garmin device-sourced data » ; « Not acceptable: Garmin speed model »).
- **Visuels partagés** (réseaux sociaux, images) : la mention dans chaque image (PaceForge n’en produit pas).
- **Connexion à une app Garmin** : « use the full app name and tile to display the connection. Do not abbreviate,
  truncate or stylize the Garmin app name » (Garmin Connect™).

### Ce que fait le produit (`app/services/garmin_data.py`)

Seules les données venues de la connexion officielle sont attribuées : ses activités portent `raw_data.via =
"garmin_connect_api"` (et le modèle dans `raw_data.deviceName`, nom de champ supposé tant que la documentation de
Garmin n’est pas lue), ses mesures `details.via`. L’historique de l’ancienne connexion (source « Garmin » sans cette
marque) n’est pas couvert par ce contrat et s’affiche comme avant. Une séance Garmin reprise ensuite par Strava
(`activity_sources.adopt_watch_twin`, `merge_twins`) garde la marque (`raw_data.garmin_via`, `garmin_device`) :
la ligne peut encore porter des valeurs de Garmin. Les lignes sont du texte (`partials/data_source.html`), par
source : un écran qui mêle COROS et Garmin dit les deux.

| Où | Ce qui est écrit |
|---|---|
| Activités, sous le titre (si une séance de la liste vient de Garmin) | « Données fournies par Garmin » |
| Activités, chaque séance Garmin de la liste  | « mer 02/12 · Garmin Forerunner 965 » |
| Une activité : sous la date, et dans la carte du dessin (« Intervalles », « Par kilomètre »), au-dessus de lui | « Données fournies par Garmin Forerunner 965 » (« … par Garmin » sans modèle) |
| Santé, sous « Aujourd’hui » (au-dessus des cadrans) | « Données fournies par Garmin » (les mesures ne nomment pas d’appareil) ; la ligne de pied de page ne la répète pas quand Garmin est la seule marque |
| Santé, sous l’en-tête de Sommeil, et de Corps s’il contient une pesée Garmin (pas pour un poids tapé dans Réglages) | « Données fournies par Garmin » |
| Santé, sous l’en-tête de Récupération, Entraînement (charge), Forme, et de Zones de FC si elles viennent des sorties | « Calculé à partir de données d’appareils Garmin » |
| Coaching, sous le titre de la semaine et du mois qui dessinent une sortie Garmin (les tours dans les cases) | « Données fournies par Garmin Forerunner 965, Garmin Instinct 3 » (chaque appareil une fois) |
| Coaching, sous « Fait » d’une sortie Garmin (séance du plan ou hors plan) | « Données fournies par Garmin Forerunner 965 » |
| Coaching, sous la ligne « récupération basse » / « Alléger aujourd’hui » (athlète seulement) | « Calculé à partir de données d’appareils Garmin » |
| Mes courses, la course dont le temps réel vient d’une séance Garmin | « Données fournies par Garmin Forerunner 965 » |
| Débrief de course, sous l’écart et le temps réalisé | « Données fournies par Garmin Forerunner 965 » |
| Export des données (Réglages) | `source_des_donnees` à côté de chaque activité et mesure Garmin, une phrase dans LISEZMOI.txt |
| API publique | champ `attribution` (« Garmin Forerunner 965 », « Garmin » pour une mesure) ; `/developpeurs` demande de le garder |
| Réglages, bloc de la connexion officielle | « Garmin Connect™ » à côté de la tuile (sans « connexion officielle » depuis le 26 déc. 2026 : rien qui laisse croire à un aval de la marque), bouton « Connecter Garmin Connect » |

La personne qui suit un plan voit le nom, la durée et la distance des sorties de l’athlète : c’est montrer des
données Garmin à un tiers, attribué comme chez l’athlète (« Fait », la semaine, le mois) ; elle ne voit jamais la
ligne de récupération. L’ajustement du plan par une IA ne reçoit jamais de donnée Garmin ni rien qui en soit calculé
(un athlète relié à Garmin a l’option, sans ses données Garmin : docs/coaching.md) : rien à attribuer. Les exports de plan (GPX, TCX, CSV) et l’impression
portent des temps de passage calculés par le modèle de course, pas une valeur Garmin : rien n’y est écrit
(voir plus bas). Aucun écran natif de l’app n’affiche de valeur Garmin (WebView).

### CGU (art. 5.3)

`/cgu`, version du 4 déc. 2026 : « Les données de tes montres et services » (données transmises telles quelles, sans
garantie des fournisseurs ; fournisseurs ni parties ni responsables envers l’utilisateur au titre de PaceForge, dans
toute la mesure permise par la loi, et ces protections valent à leur profit ; pas un avis médical ; leurs marques
restent les leurs, aucun soutien ni partenariat) et « Signaler un abus » (contact@paceforge.fr). Garmin y est nommé
seulement quand sa connexion officielle est active ; la clause couvre tout fournisseur, nommé ou non, donc
l’ouverture ne change aucune obligation. La politique de confidentialité nommait déjà Garmin (paragraphe
conditionnel) et le consentement aux données de santé existe.

### État au 5 déc. 2026 : ouverte au seul compte du propriétaire

Sur sa demande (« Garmin fonctionne la liaison ? », après « Mon compte paceforge c'est… ») : dans Coolify,
`GARMIN_CONNECT_ENABLED=true` et `OFFICIAL_CONNECTORS_PILOT_USERS` = l’e-mail de son compte (le pilote accepte
désormais un e-mail, lu en base au démarrage du site) ; aucun autre compte ne voit ni ne peut lancer la connexion, les
pages publiques ne nomment toujours pas Garmin. Chez Garmin (« API Tools › Endpoint Configuration », connecté avec
les clés de l’application) : neuf adresses enregistrées, chacune « enabled », aucune « on hold » —
`https://paceforge.fr/webhook/garmin/{activities, activityDetails, manuallyUpdatedActivities, deregistrations,
userPermissionsChange, bodyComps, dailies, hrv, sleeps}` (« Successfully saved configuration. »). Le site répond 401
à un envoi sans l’en-tête `garmin-client-id`. **Non vérifié** : qu’un envoi réel de Garmin porte cet en-tête (sinon
`GARMIN_CONNECT_REQUIRE_CLIENT_HEADER=false`), et toute la chaîne avec un vrai compte Garmin Connect — à faire par le
propriétaire depuis Réglages, ou avec le « Data Generator » de Garmin. Avant d’ouvrir à tous : le préavis de
l’art. 6.6 (brouillon dans sa boîte, non envoyé), la vérification « Partner Verification » de Garmin, et une version
TestFlight de l’app qui porte la tuile (« Tuile Garmin Connect » ci-dessous ; la tuile est faite sur le site).

**Le même jour, ouverte à tous les comptes**, sur décision du propriétaire (« Il faut l'affiche pour tout le monde
sinon comment j'ai les comptes pour valider ») : la vérification de production de Garmin (« Partner Verification »)
exige deux comptes Garmin Connect ayant envoyé des données dans les 24 h et des données reçues sur chacune des neuf
adresses ; `OFFICIAL_CONNECTORS_PILOT_USERS` vidé dans Coolify, redéployé. Les pages publiques nomment désormais
Garmin (accueil, CGU, politique de confidentialité). Le préavis de l’art. 6.6 n’a pas été envoyé avant cette
ouverture (brouillon dans sa boîte) : le propriétaire en a été prévenu. La tuile « Garmin Connect » officielle est en
place (site et app, build TestFlight du 5 déc.). Reste : deux comptes reliés, les données de test du « Data
Generator », relancer « Partner Verification », demander le passage en production.

### L’ajustement du plan par une IA (art. 15.10 et 15.11)

Le contrat permet un traitement des données Garmin par une IA à deux conditions (art. 15.10) : une déclaration de
transparence sur l’IA, visible, dans la politique de confidentialité (nature et finalité du traitement), et le
consentement explicite de l’athlète avant tout traitement, retirable facilement. Il interdit (art. 15.11) d’utiliser
les données Garmin, ou ce qui en dérive (invites et réponses comprises), pour entraîner, tester, évaluer ou comparer
un modèle, et de les garder d’une façon qui le permettrait. Propriétaire, 6 déc. 2026 : « Si utilise les données
issues de garmin je mettrais à jour ensuite en prévenant garmin ». Ce que fait le produit :
- `PLAN_AI_GARMIN_DATA` (faux dans le code, `docker-compose.prod.yml`, `.env.example` ; le propriétaire le met à vrai
  en production). **Faux** : rien de Garmin n’est envoyé, ni rien de ce qui en est calculé (docs/coaching.md ›
  « Garmin »). **Vrai** : pour un athlète qui a activé l’option, ses séances Garmin (valeurs, tours, références qui en
  sont tirées, statut fait ou manqué qu’elles établissent, séances qu’elles ont réécrites) partent comme celles des
  autres sources ; sans consentement, rien (`plan_ai.garmin_allowed`). Les mesures de santé suivent toujours
  `PLAN_AI_HEALTH_DATA`, fermée, quelle que soit leur source.
- **La déclaration de transparence** : la section « IA » de /privacy dit la nature et la finalité (ajuster les séances
  à venir du plan), ce qui est envoyé, que les séances Garmin en font partie quand l’athlète a activé l’option, le
  destinataire (Anthropic, hors UE), qu’aucun modèle n’est entraîné, testé ou évalué avec, le consentement et son
  retrait dans Réglages ; le paragraphe Garmin de « Mentions par fabricant » (`partials/official_privacy.html` ; avant le 26 déc. 2026, sous « Qui reçoit quoi ») remplace
  alors « aucun apprentissage automatique ne les lit » et « Seul OVH… les reçoit », devenus faux, par : jamais vendues,
  jamais utilisées pour entraîner un modèle ; reçues par OVH et, seulement pour un athlète qui a activé l’ajustement,
  envoyées à Anthropic pour lui ; comment le désactiver. Réglage à faux, ces textes restent ceux d’avant.
- **Le consentement** : l’interrupteur de Réglages, éteint par défaut, daté ; ses deux phrases nomment, réglage à vrai,
  « tes séances faites, y compris celles de tes montres et services connectés comme Garmin ». L’éteindre arrête
  aussitôt, y compris un appel en attente.
- **Art. 15.11** : le fournisseur n’entraîne pas ses modèles sur les données des clients de son API (ses conditions
  commerciales) ; PaceForge ne garde de chaque appel qu’une empreinte du dossier (jamais son contenu) et la réponse,
  effacée au retrait du consentement ; l’évaluation (`scripts/plan_ai_eval.py`) et les tests n’utilisent que des
  athlètes synthétiques, jamais une donnée Garmin réelle (dit dans le script).

### Les séances du plan sur la montre (Training API, depuis le 8 déc. 2026)

Propriétaire, 8 déc. 2026 : « Les entraînements sont bien envoyé à sa montre ? », puis « Il faut que le plan soit
envoyé à sa montre maintenant ». L’API « Training » de Garmin a été **activée pour l’application PaceForge sur le
portail de Garmin le 8 déc. 2026** (elle y est « Approved »). Code : `app/connectors/garmin_training.py` (le format
et les appels), `app/services/watch_targets.py` (qui, quand, quoi ; Garmin est la première « cible », une autre
plateforme serait une entrée de plus dans `TARGETS`).

- **Ce qui est envoyé à Garmin** : pour un athlète qui a activé « Envoyer mes séances sur ma montre »
  (Réglages › Garmin Connect, éteint par défaut, daté sur le lien : `official_connections.workouts_on_at`), les
  séances encore prévues de son plan Coaching sur les **14 prochains jours** (aujourd’hui compris ; choix pratique :
  deux semaines, ce qu’un calendrier de montre montre utilement, la fenêtre avance chaque jour), chacune comme un
  entraînement de course structuré (nom, description en français, étapes à durée en temps, cible de cardio en bpm
  là où « Prévu » en imprime une) programmé sur son jour dans son calendrier Garmin Connect, `workoutProvider`
  « PaceForge ». Jamais une séance faite ou manquée, un jour de repos, un jour « pas disponible », ni rien d’autre
  (aucune donnée de santé, aucun nom de l’athlète, jamais `ownerId`).
- **Quand** : une tâche Celery (`paceforge.watch_workouts`, une minute après le changement, un lien à la fois), mise
  en file par la lecture du plan quand ses séances diffèrent de ce qui a été envoyé (pages de l’athlète, tournées,
  « Refaire le plan », une séance modifiée, déplacée, annulée, un jour indisponible, un ajustement par l’IA appliqué
  ou annulé), par « Arrêter le coaching », l’interrupteur, la permission accordée (`userPermissionsChange`). La
  tournée horaire regarde chaque athlète dont l’interrupteur est allumé (le changement fait par la personne qui suit
  le plan arrive sur la montre dans l’heure : sa page ne déclenche jamais rien et ne montre jamais l’état de la
  montre) ; la tournée quotidienne renvoie la fenêtre de chacun par les empreintes (un nouveau jour, une nouvelle FC
  max). Appels : `POST /workout` puis `POST /schedule` pour une séance nouvelle, `PUT /workout/{id}` quand son contenu
  change (empreinte du contenu : aucun appel tant qu’il est le même), `PUT /schedule/{id}` quand elle change de jour,
  `DELETE /schedule/{id}` puis `DELETE /workout/{id}` quand elle sort de la fenêtre, est annulée, manquée, rendue
  indisponible, quand le plan est refait ou arrêté, l’interrupteur éteint. Appels séquentiels (0,5 s d’écart) ; un
  429, un 5xx ou un délai dépassé arrête la tournée de l’athlète, reprise 10, 20, 30 min plus tard puis par la
  tournée horaire ; un 401 rafraîchit le jeton une fois (`base.access_token`) ; un 412 relit les permissions.
- **Une séance refusée ne bloque pas les autres** (25 déc. 2026, toutes les marques) : un autre 4xx (`Rejected`) laisse
  cette séance de côté, envoie la suite, et part une fois en mail d'alerte ; la tournée horaire réessaie. Une séance
  créée sans avoir reçu son jour est vue par la tournée horaire. Une marque en panne n'arrête pas les suivantes.
  Réglages › Garmin Connect et › Wahoo disent combien de séances à venir y sont, et de synchroniser la montre.
- **Le lien retiré** (« Déconnecter », compte supprimé, consentement santé retiré, désinscription chez Garmin) : les
  séances à venir envoyées sont supprimées chez Garmin tant que le jeton marche (5 s au plus, jamais d’échec de
  l’action de l’athlète), puis oubliées. Une séance passée ou faite reste telle quelle dans Garmin Connect.
- **Permission** : `WORKOUT_IMPORT`, cochée sur la page de consentement de Garmin. Aucun lien fait avant le 8 déc.
  2026 ne l’a : le bloc Garmin de Réglages propose un seul bouton, « Envoyer mes séances sur ma montre » (sans phrase au-dessus : propriétaire, 8 décembre 2026, texte inutile), qui
  repasse par le consentement de Garmin (`/connect/garmin?next=workouts`) et met à jour **le même lien**
  (`base.store_connection` : même ligne, mêmes données, permissions relues) ; accordée, l’interrupteur s’allume et
  l’envoi part. Elle n’est jamais dite « manquante » à un athlète qui ne veut pas de l’envoi (`missing_permissions`
  ne lit que ce que PaceForge lit ; `can_send` dit l’écriture).
- **Le contenu d’une séance** : le nom tel que le calendrier le dit (« Footing 30 min », « Sortie longue 1h10 »,
  « Fartlek 5 × 2 min », le nom et la durée d’une séance de chaque semaine, le nom de la course), la description telle que la
  ligne du flux de calendrier et « Prévu » (sa cible, sinon la sensation : « Facile : tu peux tenir une
  conversation. »), les étapes échauffement / répétitions (bloc « WorkoutRepeatStep », récupérations, pas de récup
  après la dernière) / retour au calme en temps. Cible de cardio sur les footings, sorties longues, échauffements,
  retours au calme et efforts « soutenus » ; les efforts « vite » gardent leur plage « en fin d’effort » dans les mots
  de l’étape (une cible ferait sonner la montre pendant les premières minutes) ; sous 3 min, la sensation. Côtes :
  « En côte, à l’effort », jamais d’allure. Séance de chaque semaine : une étape de sa durée, ouverte, « Son contenu est le tien. ».
  Jour de course : une étape ouverte au nom de la course. **Aucune cible d’allure** tant que `GARMIN_TRAINING_PACE`
  est faux (défaut) : son unité (m/s, l’allure lente en valeur basse) est lue ainsi par deux intégrations publiques,
  mais pas encore vue sur une vraie montre ; l’allure reste dans les mots.
- **Ce qui est gardé** : `watch_workouts` (la séance, le jour, les identifiants Garmin de l’entraînement et de sa
  programmation, les empreintes), avec le compte ; listée dans l’export (`seances_montre.json`).
- **Confidentialité** : une phrase dans le paragraphe Garmin de « Qui reçoit quoi », seulement réglage à vrai.
- **Réglages** : `GARMIN_TRAINING_ENABLED` (faux) ; faux, ni bouton, ni ligne, ni tâche, ni appel.
- **Plus d’interrupteur depuis le 9 décembre 2026** (propriétaire : « fais-le automatiquement ») : un lien qui accorde `WORKOUT_IMPORT` envoie (`watch_targets.follow`, au retour de l’autorisation, à la notification `userPermissionsChange`, à chaque passage de la tâche et des tournées) ; la permission retirée chez Garmin arrête l’envoi. Ce qui est écrit plus haut sur « l’interrupteur » se lit ainsi ; `official_connections.workouts_on_at` garde la date de début. La route `POST /connect/garmin/workouts` n’existe plus.
  `GARMIN_TRAINING_PACE` (faux), voir ci-dessus.

### Ce qui reste hors du code (au propriétaire)

- **Training API, à vérifier sur un vrai compte** (le compte de Stella, depuis le conteneur de production) : la
  forme acceptée par `POST /workout` (V1, `steps` au premier niveau, comme les définitions lues sur le portail ; des
  intégrations publiques utilisent une V2 à `segments`), relue par `GET /workout/{id}` (les enfants du bloc de
  répétitions, `skipLastRestStep`, les cibles de cardio en bpm), la séance sur la montre, puis seulement alors les
  allures (`GARMIN_TRAINING_PACE`). Les limites (longueur du nom, nombre d’étapes, débit) ne sont pas écrites.
- **Affichage à un tiers, depuis le 8 déc. 2026** (docs/coaching.md › « Ce que voit la personne qui suit ton plan ») :
  avec l’accord explicite de l’athlète, donné pour chaque personne qui suit son plan, cette personne voit aussi la FC
  moyenne et la FC par tour des sorties Garmin, les cibles de FC, la ligne « récupération basse » lue des nuits
  Garmin, et « Santé de <Prénom> » (sommeil, VFC, FC de nuit, indice, charge, zones de FC, FC en footing). Chaque
  affichage porte l’attribution comme sur la page de l’athlète (« Données fournies par Garmin [modèle] » sous une
  sortie, sous le titre de chaque panneau qu’il nourrit, « Calculé à partir de données d’appareils Garmin » sous une
  valeur dérivée) : la règle d’attribution « à tout affichage à un tiers » est tenue par le code. Reste au
  propriétaire : vérifier que le contrat (confidentiel) permet cet affichage à un autre utilisateur choisi par
  l’athlète, et l’inclure dans le préavis de l’art. 6.6 (un nouvel écran : « Santé de <Prénom> »). Rien n’a été
  envoyé.
- **Mettre à jour la déclaration faite à Garmin le 20 nov. 2026** avant de passer `PLAN_AI_GARMIN_DATA` à vrai : « No
  other contractor, technology vendor, analytics, machine-learning or AI provider processes, analyzes or stores Garmin
  device-sourced data » n’est plus vrai dès que le réglage est actif (Anthropic, pour les athlètes qui ont activé
  l’ajustement). Le propriétaire a dit qu’il le ferait (6 déc. 2026). Rien n’a été envoyé par le code.
  **Fait par le propriétaire, de son côté, le 8 déc. 2026** (« N'envoie rien pour garmin j'ai fait de mon côté ») :
  `PLAN_AI_GARMIN_DATA` est à vrai en production depuis ce jour. Rien n’a été envoyé à Garmin depuis cette session
  à ce sujet ; les deux brouillons préparés dans sa boîte (préavis de l’art. 6.6, mise à jour sur l’IA) n’ont pas été
  envoyés par elle.
- **Art. 6.6** : un nouveau format d’affichage de données Garmin demande 30 jours de préavis écrit à Garmin, avec
  maquettes. Les écrans ci-dessus n’ont jamais montré de données Garmin officielles : à notre lecture, **le préavis
  est à envoyer avant l’ouverture**, avec les captures du dossier de preuves (Activités, une activité, Santé, un jour
  de Coaching, clair et sombre). Rien n’a été envoyé.
- **CGU** : faire comparer par le conseil du propriétaire la clause « Les données de tes montres et services » aux
  avertissements et limitations du contrat Garmin (non lus ici : confidentiels). Annoncer la nouvelle version aux
  comptes existants, comme les CGU le prévoient (« annoncée dans l’app ou par e-mail ») : aucun mécanisme d’annonce
  n’existe dans le code, et l’acceptation à l’inscription (« En créant un compte, tu acceptes les CGU ») n’enregistre
  ni date ni version.
- **Tuile Garmin Connect** (faite le 5 déc. 2026, sur la demande du propriétaire : « Prends le logo officiel et fait
  toute les étapes pour la mise en production ») : les guidelines (« Authenticating applications ») demandent le nom
  complet de l’app, « Garmin Connect », jamais abrégé, tronqué ni stylisé, **et la tuile** Garmin Connect, « Please do
  not alter these images », hauteur minimale 88 px. Le fichier est celui de l’URL dynamique de Garmin
  `static.garmincdn.com/com.garmin.connect/content/images/developer/gc-app-tile/xhdpi/gc-app-tile_@240.png`,
  téléchargé le 5 déc. 2026 avec l’accord du propriétaire aux conditions de confidentialité de Garmin qui conditionnent
  le téléchargement : `app/static/img/garmin-connect-tile.png` (PNG 240 × 240, sha256
  `6a523348b7b3e936fae6c3abf5738d1063425e6afe67a6db4c0436a5cff08175`), et sa copie à l’octet près dans l’app,
  `mobile/assets/connections/garmin.png`. **Ne jamais le modifier** : ni recompression, ni recoloration, ni coins
  arrondis, ni recadrage ; affiché seulement à l’échelle, jamais sous 88 px de haut, sans rayon, filtre, opacité ni
  fond ajoutés, la même image en mode sombre (jamais inversée). `tests/test_garmin_tile.py` épingle son sha256, la
  copie de l’app, chaque balise `<img>` (88 × 88) et la règle `.pf-gc-tile` de `interface.css`. Où il s’affiche, avec
  « Garmin Connect » en toutes lettres (« Connecter Garmin Connect »), et seulement pour un compte à qui la connexion
  officielle est ouverte (`garmin_offered()`, `visible_to`) : Réglages › `#official-garmin`
  (`partials/official_connection.html`) ; Santé, la première ouverture, sans données (`partials/sante_first.html`) ; la
  page `/connections/garmin` qu’ouvre une ancienne version de l’app (elle propose alors la connexion officielle,
  `/connect/garmin?next=devices`) ; la page de la feuille de connexion de l’app (`/mobile/oauth/garmin/confirm`) ;
  dans l’app, l’écran Garmin Connect (88 × 88 pt au-dessus de l’intro, `ProviderCard`). Seule exception sous 88 : la
  ligne de la liste des sources dans l’app (36 pt, la même image à l’échelle, sans rayon ajouté), l’écran où la
  connexion se fait montrant la tuile à 88 pt. La
  phrase de la liste vide d’Activités nomme l’app en entier et mène à Réglages, où est la tuile. Le nom de la
  connexion est « Garmin Connect » partout où il la désigne (`app.connectors.NAMES`, `PROVIDERS` de
  `app/routers/mobile.py` : textes envoyés à l’app, que les anciennes versions affichent tels quels ;
  `providerNames` de l’app) ; la mention des données reste « Garmin » (`garmin_data`). **Reste** : une version
  TestFlight de l’app pour que l’iPhone montre la tuile et le nom complet (l’écran natif n’a été vu que dans le banc
  de test web, pas sur un iPhone).
- **Modèle d’appareil** : le champ `deviceName` du résumé d’activité est supposé ; le vérifier dans la documentation
  de Garmin (portail) et, si le nom diffère, l’ajouter à `garmin_data.DEVICE_KEY`.
- **Dérivés du modèle de course** : l’allure prédite et les cibles du plan lisent l’historique de l’athlète, Garmin
  compris. À notre lecture ce ne sont pas des « Garmin device-sourced data » affichées, mais si Garmin les juge
  « influenced materially » (section « Combined or derived data »), il faudra la ligne dérivée sur la page de
  course, ses exports et les cibles de Coaching.
- **Tiers** : montrer les sorties à la personne qui suit le plan est attribué ; confirmer avec Garmin que cette
  fonction est permise par le contrat.

## Oura et WHOOP (16 déc. 2026)

Décision du propriétaire, 16 déc. 2026 : « avoir toutes les données au même endroit, notamment de santé … rallier
les différents constructeurs » ; il porte une bague Oura et achète une WHOOP ; Oura n’écrit pas la VFC dans Apple
Santé, seul un lien direct l’apporte. « Passe direct à l’implémentation et aux demandes nécessaires. »

**État : code prêt, désactivé** (`OURA_ENABLED`, `WHOOP_ENABLED` à `false`). Aucune application n’est encore créée
chez Oura ni chez WHOOP : c’est au propriétaire (valeurs ci-dessous). La liste pilote
(`OFFICIAL_CONNECTORS_PILOT_USERS`) s’applique.

Code : `app/connectors/oura.py`, `app/connectors/whoop.py`, `app/services/wearable_data.py` (suppression, balayage,
attribution WHOOP, poids du profil), routes dans `app/routers/official_connectors.py`, tâches dans
`app/tasks/official_connectors.py`, tests `tests/test_official_connectors_oura_whoop.py`.

### Dans l’app iPhone (16 déc. 2026)

Réglages de l’app : une ligne Oura et une ligne WHOOP (nom en texte, glyphe neutre, jamais leur logo), présentes
seulement quand le serveur les envoie (`/mobile/connections` ne les nomme pas tant que le connecteur est éteint, et les
dit `closed` hors du pilote). « Connecter » ouvre la feuille de connexion du système (ticket à usage unique,
`/mobile/oauth/{oura,whoop}`, consentement santé d’abord, puis `/connect/{provider}?next=app`, retour sur
`paceforge://devices`). « Synchroniser » met leur relecture en file ; « Déconnecter » efface leurs données, comme sur
le site. Le lien « Connecter » de Réglages (site) ouvre l’écran de l’app. Une app plus ancienne ignore ces clés.

### Sur les pages publiques (17 déc. 2026)

L’accueil et /methode nomment Oura, WHOOP et Withings quand `PUBLIC_PAGES_NAME` les liste (« oura,whoop » posé en
prod le 17 déc. 2026, « withings » ajouté le 21 déc. 2026, décisions du propriétaire). Toujours en texte seul, sans logo, sans « partenaire » ni « officiel ».
Lecture des conditions : Oura §4(f) interdit ce qui « suggest[s] approval or endorsement by Oura » et les
« press releases or other announcements » ; WHOOP §5 permet expressément d’« indicate to relevant third parties that
Company utilizes WHOOP APIs to access applicable data from WHOOP products », et réserve à leur accord les annonces,
les communiqués et la marque. Une phrase factuelle sur une page produit reste dans ce cadre ; aucun communiqué ni
post d’annonce sans leur accord. Le connecteur doit être ouvert à tous (pas de pilote). Limite : 10 comptes chacun
tant que leurs applis ne sont pas approuvées.

### Ce qui est lu, et comment c’est écrit

Les deux sont des sources de santé (`HEALTH_PROVIDERS`) : le consentement aux données de santé est demandé avant la
connexion, comme pour Garmin ; le retirer, ou supprimer le compte, déconnecte et efface. Aucune activité n’est lue.
Une ligne par jour et par source ; à la lecture, les nuits de tous les appareils sont fusionnées (24 déc. 2026,
`services/night_fusion.py`, docs/sante-estimates.md › « Plusieurs appareils »).

| | Oura (source « Oura ») | WHOOP (source « WHOOP ») |
|---|---|---|
| Nuit | `long_sleep` (la plus longue si deux), nommée par son jour de réveil : fenêtre locale, minutes endormi (`total_sleep_duration`), phases (`deep/light/rem_sleep_duration`, `awake_time`), `time_in_bed` comme durée au lit | Le sommeil `nap: false` : fenêtre locale (`start`/`end` + `timezone_offset`), minutes endormi = léger + profond (« slow wave ») + paradoxal, phases ; seulement s’il est `SCORED` |
| Hypnogramme | `sleep_phase_5_min` → intervalles (HealthSample) | aucun (WHOOP n’en donne pas) |
| VFC | **PaceForge** : exp(moyenne ln) des échantillons `hrv` (RMSSD supposé) dans les phases endormies, 12 au moins (`HRV_METHOD`, `statistic: rmssd`) ; jamais `average_hrv` d’Oura | **WHOOP** : `hrv_rmssd_milli` de la récupération liée au sommeil (`WHOOP_HRV_METHOD`, `statistic: rmssd`) — une valeur, mise à l’échelle des autres appareils à la lecture |
| FC de nuit | Moyenne des échantillons `heart_rate` dans les phases endormies (« points »), min et max | **WHOOP** : `resting_heart_rate` de la récupération (`whoop_resting_hr`), sa moyenne du sommeil pondérée vers le sommeil profond, 1,4 bpm sous la moyenne de nuit d’un ECG (Dial 2025) ; mise à l’échelle des autres à la lecture |
| Respiration | `average_breath` (méthode `oura_sleep_average`) | `respiratory_rate` (méthode `whoop_sleep`) |
| Température de peau | non lue | `skin_temp_celsius` de la récupération (`skin_temp`, méthode `whoop_skin_temp`), avec le consentement qui la nomme (25 déc. 2026) ; `spo2_percentage` non repris (docs/sante-estimates.md, C4) |
| Siestes | `sleep`, `late_nap`, par jour de fin | `nap: true`, par jour de fin |
| Poids | Poids du profil (`personal_info.weight`), écrit quand il change, **sans heure de mesure** (l’API n’en donne pas : jamais classé devant une pesée datée) ; la taille n’est pas lue | `weight_kilogram` de `/v2/user/measurement/body`, idem |
| Jamais lus | readiness, score de sommeil, contributeurs, température, SpO2, entraînements | recovery score, strain, performance/efficacité de sommeil, SpO2, température, cycles, entraînements |

Arrivée : webhook (Oura ≈ 30 s après la synchro de l’app ; WHOOP dès le calcul), puis relecture des jours touchés ;
relecture de rattrapage toutes les 12 h (tour horaire) ; 30 nuits lues juste après la connexion.

### Limites connues

- Oura : 10 utilisateurs tant que l’application n’est pas approuvée par Oura (« API Applications are limited to 10
  users before requiring approval from Oura »). Limites de requêtes non chiffrées (429 + `Retry-After`). Historique
  disponible non documenté.
- WHOOP : palier Sandbox de 10 membres ; Build 100, Growth 1 000, Scale 5 000, Production illimité ; un palier à la
  fois, en ayant connecté au moins la moitié du palier en cours (5 pour demander Build). 100 requêtes/min et
  10 000/jour par défaut. Historique non documenté.
- Les intervalles du sommeil Oura sont posés en partant de `bedtime_start` (supposé) ; les échantillons `hrv` sont
  supposés être des RMSSD en ms (la spécification dit « heart rate variability samples » ; le livre blanc d’Oura
  définit sa VFC comme RMSSD).

### Conditions qui nous lient

**Oura — « Oura API and MCP Agreement », en vigueur au 8 juin 2026**
(https://cloud.ouraring.com/legal/api-agreement ; charte API : https://static.ouraring.com/pdfs/Oura_BrandGuidelines_v1.pdf)

| Clause | Ce qu’elle demande | Ce que fait le code |
|---|---|---|
| §4(d) | Ne pas utiliser l’API Oura pour fournir des données en entrée à un modèle ou une plateforme d’IA (« prompt, or otherwise provide input ») | Aucune donnée Oura vers l’ajustement du plan par une IA, quels que soient `PLAN_AI_HEALTH_DATA` et `PLAN_AI_GARMIN_DATA` (`plan_ai.garmin_of` : Santé lisant Oura ⇒ aucune valeur de santé envoyée) ; la politique le dit |
| §4(a)(iii)(iv), §6(g) | Aucun entraînement, embeddings, jeux d’évaluation | Rien de tel |
| §3(m), §4(c) | Pas de conservation au-delà du strict nécessaire ; minimisation | Scopes `daily personal` seulement ; données effacées avec le lien ; liens « à reconnecter » sans réception depuis 30 j lâchés et effacés (`wearable_data.sweep`) |
| §5(a), §5(c) | Consentement éclairé, dire comment le retirer ; politique de confidentialité claire | Consentement santé avant la connexion (son texte dit comment le retirer) ; paragraphe Oura et ligne de conservation dans `/privacy` tant que le connecteur est actif |
| §5(f) | Opt-out : arrêt immédiat ; suppression sous 72 h ; suppression à la résiliation | « Déconnecter », retrait du consentement, suppression du compte : effacement immédiat (et balayage horaire des restes) |
| §5(j) | Personne d’autre ne voit les données sans consentement exprès | Seul partage : « Montrer aussi mon cardio et ma récupération à <Prénom> », interrupteur de l’athlète, éteint par défaut |
| §4(f), §7(c), §6(e) | Pas de suggestion d’aval d’Oura, pas d’annonce publique sans accord ; marque selon la charte, jamais dans le nom ou l’icône | Nom « Oura » en texte, aucun logo ; la charte API ne demande aucune mention d’attribution |
| §9(b) | Incident notifié à Oura sous 24 h | Au propriétaire (procédure) |

**WHOOP — « WHOOP API Terms of Use », en vigueur au 6 oct. 2026** (https://developer.whoop.com/api-terms-of-use ;
charte : https://developer.whoop.com/docs/developing/design-guidelines et son PDF)

| Clause | Ce qu’elle demande | Ce que fait le code |
|---|---|---|
| §4 « Prohibitions on WHOOP Data » | Pas de LLM/IA créé, testé, entraîné ou amélioré avec les données | Lecture stricte : aucune donnée WHOOP vers l’IA du plan, quels que soient les interrupteurs |
| §4 | Ne pas exposer les données à d’autres utilisateurs sans opt-in explicite | Même interrupteur de partage que ci-dessus |
| §4 | Pas de copies permanentes ni de bases | Effacement avec le lien et au retrait du consentement ; **à arbitrer** : nous gardons les nuits tant que le lien existe (voir « Décision ouverte ») |
| §4 | Ne pas travestir la source | Source « WHOOP » sur chaque ligne ; WHOOP nommé dans la ligne « Données fournies par … » au bas de Santé |
| Charte, « Attribution » | « Ensure that any data from WHOOP communicates it as such » (« Data by », « Imported from », « Powered by ») ; ne pas renommer leurs métriques propriétaires | WHOOP nommé, avec les autres marques, dans la petite ligne au bas de Santé (la charte n’impose pas d’endroit) ; aucun score WHOOP lu ni affiché |
| §5 « WHOOP Brand », « Publicity » | Pas de marque sans accord écrit ; pas de partenariat suggéré ; pas d’annonce | Texte seul, aucun logo |
| §3 « API Prohibitions » | Pas de dispositif médical, pas de conseil médical | Santé reste un suivi sportif, sans diagnostic |
| §2 « Application Security » | Chiffrement en transit et au repos ; incident sous 48 h à security-notifications@whoop.com | Jetons chiffrés (Fernet), HTTPS ; incident : au propriétaire |
| §2 « End User Authorization… » | Autorisation expresse ; accès aux données ; contact support | OAuth + consentement santé ; export des données ; contact de PaceForge |

### Ce qui reste à faire pour la production (au propriétaire)

1. **Oura** : créer l’application sur https://cloud.ouraring.com/oauth/applications (compte Oura) — nom « PaceForge »,
   éditeur « Hello Stay », site `https://paceforge.fr`, confidentialité `https://paceforge.fr/privacy`, conditions
   `https://paceforge.fr/cgu`, redirection `https://paceforge.fr/connect/oura/callback`, scopes `daily` et
   `personal`, case « I agree to the Oura API Agreement ». Poser `OURA_CLIENT_ID`, `OURA_CLIENT_SECRET`,
   `OURA_WEBHOOK_VERIFICATION_TOKEN` (chaîne aléatoire) dans Coolify, puis `OURA_ENABLED=true` avec le pilote ;
   lancer une fois `python -m app.connectors.oura create-webhooks` (le site doit déjà servir `/webhook/oura`).
   Au-delà de 10 personnes : demander l’approbation à Oura (procédure non publiée ; api-support@ouraring.com).
2. **WHOOP** : https://developer-dashboard.whoop.com (compte WHOOP membre, créer une équipe) — nom « PaceForge »,
   e-mail de contact, confidentialité `https://paceforge.fr/privacy`, redirection
   `https://paceforge.fr/connect/whoop/callback`, scopes `offline`, `read:sleep`, `read:recovery`,
   `read:body_measurement`, `read:profile`, webhook `https://paceforge.fr/webhook/whoop` (modèle v2). Poser
   `WHOOP_CLIENT_ID`, `WHOOP_CLIENT_SECRET`, puis `WHOOP_ENABLED=true`. Au-delà de 10 : « Open Request › Request higher
   limits » après 5 membres connectés, avec des captures ; jamais relancer un employé WHOOP hors du tableau de bord.
3. Premier essai sur les comptes du propriétaire : vérifier les points « supposés » (ci-dessous) sur une vraie nuit.

### Vérifié, supposé

| Élément | Statut | Source |
|---|---|---|
| Oura : URLs OAuth, PKCE S256 recommandé, refresh à usage unique, révocation `oauth/revoke?access_token=` | Vérifié (méthode HTTP de la révocation supposée GET) | https://cloud.ouraring.com/docs/authentication |
| Oura : champs de `/v2/usercollection/sleep`, types `long_sleep`/`sleep`/`late_nap`/`rest`/`deleted`, `personal_info.id`, pagination `next_token`, `User-Agent` obligatoire, plafond de 10 | Vérifié | Spécification OpenAPI 1.43 (https://cloud.ouraring.com/v2/static/json/openapi-1.43.json) |
| Oura : webhooks (abonnements par client, vérification GET, en-têtes `x-oura-signature`/`x-oura-timestamp`, HMAC-SHA256 hex majuscules du timestamp + corps, 10 relances, renouvellement) | Vérifié ; corps signé (brut ou JSON compact, les deux acceptés), unité du timestamp, durée de vie d’un abonnement : supposés | Même spécification |
| Oura : échantillons `hrv` = RMSSD ms ; phases 5 min depuis `bedtime_start` ; poids en kg ; `user_id` du webhook = `personal_info.id` | Supposé | — |
| WHOOP : URLs OAuth, `offline` pour le refresh, rotation des deux jetons, `DELETE /v2/user/access` | Vérifié | https://developer.whoop.com/docs/developing/oauth, spécification OpenAPI |
| WHOOP : champs Sleep / Recovery / Body, pagination `nextToken`, `limit ≤ 25` | Vérifié | https://api.prod.whoop.com/developer/doc/openapi.json |
| WHOOP : webhooks v2, signature base64 HMAC-SHA256 (timestamp ms + corps brut), 5 relances en ~1 h, doublons possibles | Vérifié | https://developer.whoop.com/docs/developing/webhooks |
| WHOOP : unité de `respiratory_rate` (respirations/min) ; un `state` de 32 caractères accepté (la doc dit « eight characters long » pour un état généré soi-même) | Supposé | — |
| Formulaires d’enregistrement (champs exacts) | Partiellement vérifié (WHOOP : nom, contacts, confidentialité, redirections, webhooks, scopes) ; Oura : d’après un guide tiers (openwearables.io) | — |

### Décision ouverte (au propriétaire)

- WHOOP §4 interdit les « permanent copies of WHOOP Data ». Nous gardons les nuits WHOOP tant que le lien existe
  (comme pour les autres montres) et les effaçons à la déconnexion. Si cette lecture ne convient pas, il faut une
  durée de conservation courte (par ex. 90 jours glissants), qui priverait Santé de repères longs pour WHOOP.
- FC de nuit WHOOP : la FC de repos de la récupération, écrite depuis le 24 déc. 2026 (propriétaire : toutes les données
  de tous les appareils).

## Withings (20 déc. 2026)

Demandé par le propriétaire (« Et la connexion withings ? », 20 déc. 2026) : aucun connecteur n’existait. Code :
`app/connectors/withings.py`, tests `tests/test_official_connectors_withings.py`. Éteint par défaut
(`WITHINGS_ENABLED=false`).

### Ce qui est lu, et comment c’est écrit

- Les nuits d’une montre Withings (ScanWatch, Move…) ou d’un Sleep Analyzer : Sleep v2 `getsummary` (durées, phases,
  respiration moyenne), puis pour chaque nuit Sleep v2 `get` (`hr,rmssd` : les états 0 éveil, 1 léger, 2 profond,
  3 paradoxal, et les échantillons). Écrites comme celles d’Oura : sommeil et hypnogramme, VFC = exp(moyenne ln RMSSD)
  des échantillons pendant le sommeil (méthode PaceForge, 12 au moins), FC de nuit = moyenne des échantillons pendant le
  sommeil, respiration = `rr_average` de Withings, siestes. Le `hr_average` et le score de sommeil Withings ne sont pas lus.
- Les pesées : Measure `getmeas` (types 1 poids, 6 masse grasse, catégorie 1 = vraies mesures), la dernière du jour,
  datée (`measured_at`) : elle passe devant un poids saisi plus ancien (`athlete_weight`).
- Rien n’est jamais écrit chez Withings. Aucune activité n’est lue.

### Notifications

Abonnement par athlète (jeton de l’athlète) juste après la connexion, catégories 1 (pesées) et 44 (résumé de
sommeil), vers `https://paceforge.fr/webhook/withings?token=<WITHINGS_WEBHOOK_TOKEN>`. Withings ne signe rien : le
jeton secret dans l’URL est son propre conseil. Withings vérifie l’URL par un `HEAD` (2xx) avant de l’enregistrer ;
la route répond 200 seulement avec le bon jeton. Une notification 46 `unlink`/`delete` (accès retiré chez Withings)
passe la connexion « à reconnecter ». Les notifications manquées ne sont pas renvoyées : la relève deux fois par jour
les rattrape.

### Conditions qui nous lient

« Withings Developer Software Agreement » (24 avril 2023) : consentement de l’athlète, information et droits RGPD
(§8), pas de « contrat » pour l’API publique. Rien sur l’effacement à la déconnexion ni sur l’IA : les données
Withings restent quand le lien part (comme Garmin) et suivent les réglages IA comme toute donnée de santé. Pas de
logo ni de « partenaire » sans accord (§4 iii : ne pas retirer les mentions de marque ; prudence comme Oura/WHOOP).

### À faire pour la production (propriétaire)

1. Créer l’application sur developer.withings.com/dashboard (« Public API ») : nom PaceForge, contact
   contact@paceforge.fr, callback `https://paceforge.fr/connect/withings/callback`.
2. Dans Coolify : `WITHINGS_CLIENT_ID`, `WITHINGS_CLIENT_SECRET`, `WITHINGS_WEBHOOK_TOKEN` (chaîne aléatoire),
   `WITHINGS_ENABLED=true`, puis redéployer.
3. Connecter son compte depuis Réglages › Connexions › Withings et vérifier une vraie nuit (les points SUPPOSÉ du
   module : RMSSD en ms sur une fenêtre courte, fenêtre de la nuit, date des pesées en UTC).

## Polar : nuits et FC du jour (23 déc. 2026)

Demande du propriétaire (« Étends polar alors déjà »), en vue d’un bracelet porté jour et nuit. Même connexion, même
droit (`accesslink.read_all`) : AccessLink **v3** suffit. La v4 ajoute les intervalles battement par battement, mais
avec un autre serveur OAuth, sans webhook et sans fichier FIT : non retenue.

### Ce qui est lu, et comment c’est écrit

| Chez Polar | Chez nous |
| --- | --- |
| `GET /v3/users/sleep` (28 jours) ou `/{date}` : horaires, phases, hypnogramme, FC par 5 min | `sleep`, phases (`health_samples`), `hr_night` calculée sur les minutes dormies |
| `GET /v3/users/nightly-recharge` ou `/{date}` : `hrv_samples` (RMSSD par 5 min), `breathing_rate_avg` | `hrv` par la même méthode que Garmin, Oura et Withings (jamais la moyenne de Polar) ; `resp_night` |
| `GET /v3/users/continuous-heart-rate/{date}` | `hr_day` (moyenne pondérée par le temps, min, max) ; les points ne sont pas gardés |

- **Consentement aux données de santé** demandé avant la connexion. Sans lui, rien de tout cela n’est demandé à Polar et
  les séances arrivent quand même. Le retirer déconnecte Polar, comme Garmin.
- Première lecture : 28 jours. Ensuite, le tour des 12 h relit les nuits et 3 jours de FC ; un push relit son seul jour.
- Fusionnée avec les autres appareils (`night_fusion`). La VFC de Polar y pèse le moins : VFC
  de nuit moins juste (CCC 0,82 contre 0,97 à 0,99 pour Oura et 0,94 pour WHOOP ; Dial et al. 2025, PMC12367097, montre
  Grit X Pro, 13 adultes) et mesurée sur 4 h seulement.
- Un 403 sur ces lectures est dit dans Réglages (autorisation à accepter sur account.polar.com) sans couper la connexion.

### Conditions qui nous lient (Polar API Agreement du 22 août 2025, lues le 23 déc. 2026)

- 3.1.1 : rien vers l’extérieur sans l’accord explicite de l’athlète. Vers Claude (MCP) : seulement par un lien dont la
  page a nommé Polar dans la case santé (`polar` dans `mcp_grants.scopes`) ; les liens d’avant n’envoient pas ces nuits.
- 3.1.5 : citer Polar comme source (pied de la page Santé). 7.4 : ni logo ni annonce sans leur accord.
- 2.2 : pas de service « similar to or competing with » l’écosystème Polar. Clause large, qui valait déjà pour les séances.
- 3.3 et 8.4 : accès retiré à la déconnexion ; données effacées si l’accord avec Polar prend fin.

### Vérifié, supposé

- Vérifié : la spécification publiée (`www.polar.com/accesslink-api/swagger.yaml`), et le tout sur des réponses inventées
  à son format (`tests/test_official_connectors_polar_health.py`).
- **Supposé, à relire sur une vraie nuit** : heures des points à l’horloge de l’appareil, point = début de ses 5 minutes,
  délai d’arrivée après la synchronisation, et si le client créé le 20 nov. doit cocher le sommeil dans admin.polaraccesslink.com.
- Non lu : intervalles battement par battement, activité du jour, informations physiques, température.

## Les séances du plan sur Wahoo (23 déc. 2026)

Demandé par le propriétaire (« ça peut être garmin wahoo amazfit etc », puis « connecte tout le monde »). Code :
`app/connectors/wahoo_plans.py`, une cible de plus de `services/watch_targets.py` ; tests `tests/test_wahoo_plans.py`.
Éteint par défaut (`WAHOO_PLANS_ENABLED=false`).

- **Envoyé** : les séances des 7 prochains jours (ce que Wahoo affiche), jamais une course. Un plan (`/v1/plans`, son
  `plan.json`) et un entraînement qui le pose sur son jour (`/v1/workouts`). Cibles : la fréquence cardiaque du plan
  seulement, et seulement avec le consentement aux données de santé. Une séance faite n’est jamais réécrite ni effacée.
- **Pour l’allumer, dans cet ordre** : 1. sur developers.wahooligan.com › Applications, ajouter à l’app « PaceForge » les
  autorisations `workouts_write`, `plans_read` et `plans_write` (modifiables à tout moment, dit leur documentation du
  9 oct. 2026 ; une nouvelle validation n’est pas exclue) ; 2. `WAHOO_PLANS_ENABLED=true` dans Coolify, redéployer.
  Dans l’autre sens, toute nouvelle connexion Wahoo pourrait échouer.
- **Un lien d’avant** continue de lire ; Réglages › Wahoo propose « Envoyer mes séances sur mon Wahoo ».
- **Supposé, jamais essayé sur un vrai compte** : une étape sans cible acceptée, le jour lu dans `day_code`.
- **Les autres marques** : Suunto donne son API aux entreprises qui en font la demande (apizone.suunto.com, réponse sous
  deux semaines) ; Zepp (Amazfit) passe par un accord ; l’API ouverte de Polar (AccessLink v3) ne reçoit pas de séance.

## Zwift et MyWhoosh, par Intervals.icu (22 et 26 déc. 2026)

### Zwift (26 déc. 2026, « Connecte zwift aussi »)

Le même lien Intervals.icu sert Zwift : une seule ligne « Zwift et MyWhoosh » dans Réglages › Connexions, un seul
bouton. Rien de plus n’est envoyé, la séance est déjà au format de Zwift (`.zwo`).

- **Pourquoi pas en direct** : la « Training API » de Zwift est réservée à ses partenaires, et Zwift n’en prend aucun
  nouveau avant le printemps 2027 (annonce de son équipe sur son forum, 14 nov. 2026 : « we will not be able to add any
  new API partners at this time » ; écrire à zwift-link@zwift.com en mars 2027). Les outils qui passent outre se
  connectent avec le mot de passe Zwift de la personne : écarté.
- **Aller** : Intervals.icu est partenaire de Zwift depuis le 4 déc. 2024. L’athlète relie Zwift dans Intervals.icu
  (Réglages › Zwift › Connect) ; les séances prévues de la semaine à venir arrivent dans Zwift (celle du jour sur
  l’accueil, les autres dans les entraînements personnalisés, dossier « Intervals.icu »), cibles en part de la FTP du
  profil Zwift.
- **Retour** : Zwift envoie ses sorties à Strava (Zwift › Connexions), que PaceForge lit déjà (`VirtualRide`).
- **Supposé, jamais essayé sur un vrai compte** : qu’une séance écrite par notre application OAuth (type `Ride`) parte
  bien vers Zwift comme celles que l’athlète écrit lui-même ; Intervals.icu laisse l’athlète choisir quels types partent.
- **Plus tard** : la demande de partenariat à Zwift (mars 2027) donnerait un lien direct, sans compte Intervals.icu.

### MyWhoosh

Demandé par le propriétaire (« Fait les connecteurs my woosh », 22 déc. 2026). Code : `app/connectors/mywhoosh.py`, une
cible de plus de `services/watch_targets.py` ; tests `tests/test_mywhoosh.py`. Éteint par défaut
(`INTERVALS_ENABLED=false`).

### Pourquoi Intervals.icu

MyWhoosh ne publie aucune API. Ce qu’il offre à ses cyclistes, c’est de relier leur compte Intervals.icu (gratuit) :
les séances prévues des 7 prochains jours y sont lues et paraissent dans le calendrier de MyWhoosh. Les outils qui
écrivent directement chez MyWhoosh se connectent avec l’e-mail et le mot de passe de la personne : écarté.

- **Aller** : les séances vélo du plan des 7 prochains jours, écrites dans le calendrier Intervals.icu de l’athlète.
  Jamais une course, un événement, une séance fixe ou déclarée (leur contenu n’est pas celui du plan). Modifiée ou
  déplacée, la séance est réécrite ; annulée, elle est supprimée ; faite, elle reste.
- **Retour** : rien à construire, MyWhoosh envoie ses sorties à Strava, que PaceForge lit déjà (`VirtualRide`).

### La séance envoyée

Un fichier `.zwo` : des blocs à puissance constante en part de la FTP (le milieu de la zone que dit « Prévu » : 66 %
en endurance, 98 % au seuil, 113 % en PMA, 50 % en récup). MyWhoosh applique la FTP de son propre profil. Ni
répétition, ni rampe, ni texte libre : des utilisateurs signalent sur le forum d’Intervals.icu des séries multipliées
et des rampes mal lues. Aucune donnée de santé ne part.

### Conditions qui nous lient

« Intervals.icu API Terms » (lues le 22 déc. 2026) : une app à plusieurs athlètes passe par OAuth, jamais par leurs
clés personnelles (3.1, 8.2) ; usage commercial permis (4.1) ; dire ce qui est fait avant de demander l’accès (5.2) ;
respecter les 429 (9.2) ; ne pas laisser croire à une affiliation (11.2).

### À faire pour la production

1. Déposer l’application sur intervals.icu/oauth/apply avec un compte Intervals.icu : nom PaceForge, redirection
   `https://paceforge.fr/connect/mywhoosh/callback`, portée `CALENDAR:WRITE`. Elle reste « Pending » jusqu’à leur accord.
2. Dans Coolify : `INTERVALS_CLIENT_ID`, `INTERVALS_CLIENT_SECRET`, `INTERVALS_ENABLED=true`, puis redéployer.
3. Relier un compte depuis Réglages › Connexions › Zwift et MyWhoosh et vérifier une vraie séance dans Zwift et dans MyWhoosh (SUPPOSÉ : la
   lecture de notre `.zwo` par Intervals.icu puis par MyWhoosh, un 403 = accès retiré).

## Architecture

| Élément | Rôle |
|---|---|
| `app/connectors/__init__.py` | Qui est actif (`ready`, `visible_to`, pilote), la planification (`beat_schedule`, vide tant que rien n’est actif). |
| `app/connectors/base.py` | OAuth (state, PKCE pour Garmin, vérifieur chiffré 10 min dans la session), jetons chiffrés (Fernet), rafraîchissement avec rotation (un seul à la fois par lien : verrou de ligne + verrou de processus, nouveaux jetons commités d’abord, comme `services/coros.py`), déconnexion (désinscription chez le fournisseur), état affiché, import des activités (une ligne par sortie). |
| `app/connectors/garmin_connect.py` | Garmin : OAuth, identifiant utilisateur, permissions, désinscription, lecture des pushes, correspondance vers PaceForge. |
| `app/connectors/coros_partner.py` | COROS : OAuth, push des séances, lecture périodique (séances, données du jour), fichier FIT. |
| `app/connectors/wahoo_cloud.py` | Wahoo : OAuth (refresh avec rotation), identifiant (`/v1/user`), webhook (jeton), lecture des séances (`/v1/workouts`), fichier FIT, révocation (`DELETE /v1/permissions`). |
| `app/connectors/polar_accesslink.py` | Polar : OAuth (Basic, pas de refresh), inscription de l’utilisateur (`POST /v3/users`), webhook (signature HMAC), lecture des exercices et de leur FIT, désinscription (`DELETE /v3/users/{id}`), création du webhook du client (commande du propriétaire). |
| `app/connectors/fit.py` | Lecteur FIT minimal (tours et session), format public du SDK FIT. |
| `app/models/official_connection.py` | Table `official_connections` (migration `k2f3a4b5c6d7`, à chaîner après les autres au moment du merge) ; colonnes `activities.wahoo_activity_id`, `activities.polar_activity_id` (migration `l3a4b5c6d7e8`, juste après). |
| `app/routers/official_connectors.py` | `/connect/{coros,garmin,wahoo,polar}`, `/connect/…/callback`, `/connect/…/disconnect`, `/webhook/coros`, `/webhook/garmin[/{type}]`, `/webhook/wahoo`, `/webhook/polar`. |
| `app/tasks/official_connectors.py` | Le travail dans Celery : traitement des pushes, nuits en attente, lectures COROS, Wahoo et Polar, tour horaire. |
| `partials/official_connection.html`, `partials/official_privacy.html` | Le bloc de Réglages et les lignes de la politique, affichés seulement connecteur actif. |

Table `official_connections` : `user_id`, `provider` (`coros` | `garmin` | `wahoo` | `polar`, chaîne libre, aucune
contrainte), `provider_user_id` (openId COROS, identifiant API Garmin, id utilisateur Wahoo, `x_user_id` Polar : ce
que nomment les pushes), jetons d’accès et de rafraîchissement chiffrés, `expires_at`,
`refresh_expires_at`, `scopes`, `status` (`active` | `reauth`), `created_at`, `updated_at`, `last_push_at`,
`last_sync_at`, `sync_claimed_at`, `last_error`. Un lien par compte et par fournisseur ; un compte fournisseur
relié à un seul compte PaceForge (sinon refus explicite).

## Variables d’environnement (Coolify)

| Variable | Défaut | Rôle |
|---|---|---|
| `COROS_PARTNER_ENABLED` | `false` | Interrupteur COROS. |
| `COROS_PARTNER_CLIENT_ID` / `COROS_PARTNER_CLIENT_SECRET` | vide | Fournis par COROS. Le secret sert aussi à authentifier ses pushes. |
| `COROS_PARTNER_BASE_URL` | `https://open.coros.com` | Hôte OAuth et API (`https://opentest.coros.com` pour le bac à sable). |
| `COROS_PARTNER_URLS` | vide | JSON, un point d’accès remplacé : clés `authorize`, `token`, `refresh`, `deauthorize`, `user`, `workouts`, `daily`, `fit`. |
| `COROS_PARTNER_FIT_HOSTS` | `coros.com` | Hôtes (et sous-domaines) d’où un fichier FIT peut être téléchargé. |
| `GARMIN_CONNECT_ENABLED` | `false` | Interrupteur Garmin. |
| `GARMIN_CONNECT_CLIENT_ID` / `GARMIN_CONNECT_CLIENT_SECRET` | vide | Fournis par Garmin (consumer key / secret). |
| `GARMIN_CONNECT_AUTHORIZE_URL` | `https://connect.garmin.com/oauth2Confirm` | Page de consentement. |
| `GARMIN_CONNECT_TOKEN_URL` | `https://diauth.garmin.com/di-oauth2-service/oauth/token` | Jetons (voir « vérifié / supposé »). |
| `GARMIN_CONNECT_API_BASE_URL` | `https://apis.garmin.com` | API (identifiant, permissions, désinscription). |
| `GARMIN_CONNECT_URLS` | vide | JSON : clés `authorize`, `token`, `user_id`, `permissions`, `registration`, `workout`, `schedule`. |
| `GARMIN_CONNECT_REQUIRE_CLIENT_HEADER` | `true` | Exige l’en-tête `garmin-client-id` sur chaque push. |
| `GARMIN_TRAINING_ENABLED` | `false` | Les séances du plan envoyées au calendrier Garmin Connect (Training API, permission `WORKOUT_IMPORT`), pour l’athlète qui l’active. |
| `GARMIN_TRAINING_PACE` | `false` | Cibles d’allure sur la montre (m/s) : seulement une fois vues justes sur une vraie montre. |
| `WAHOO_CLOUD_ENABLED` | `false` | Interrupteur Wahoo. |
| `WAHOO_PLANS_ENABLED` | `false` | Les séances du plan envoyées à Wahoo, une fois les autorisations ajoutées chez Wahoo. |
| `WAHOO_CLOUD_CLIENT_ID` / `WAHOO_CLOUD_CLIENT_SECRET` | vide | Fournis par Wahoo (portail développeur). |
| `WAHOO_CLOUD_WEBHOOK_TOKEN` | vide | Le « webhook token » posé sur l’app dans le portail Wahoo (chaîne aléatoire) ; vide : tous les pushes refusés. |
| `WAHOO_CLOUD_BASE_URL` | `https://api.wahooligan.com` | Hôte OAuth et API. |
| `WAHOO_CLOUD_URLS` | vide | JSON : clés `authorize`, `token`, `user`, `workouts`, `permissions`. |
| `WAHOO_CLOUD_FIT_HOSTS` | `wahooligan.com` | Hôtes (et sous-domaines) d’où un fichier FIT Wahoo peut être téléchargé. |
| `POLAR_ACCESSLINK_ENABLED` | `false` | Interrupteur Polar. |
| `POLAR_ACCESSLINK_CLIENT_ID` / `POLAR_ACCESSLINK_CLIENT_SECRET` | vide | Fournis par Polar (admin.polaraccesslink.com). |
| `POLAR_ACCESSLINK_WEBHOOK_SECRET` | vide | `signature_secret_key` rendue à la création du webhook ; vide : tous les pushes (sauf PING) refusés. |
| `POLAR_ACCESSLINK_AUTHORIZE_URL` | `https://flow.polar.com/oauth2/authorization` | Page de consentement. |
| `POLAR_ACCESSLINK_TOKEN_URL` | `https://polarremote.com/v2/oauth2/token` | Jetons (Basic client id:secret). |
| `POLAR_ACCESSLINK_API_BASE_URL` | `https://www.polaraccesslink.com` | API v3. |
| `POLAR_ACCESSLINK_URLS` | vide | JSON : clés `authorize`, `token`, `users`, `exercises`, `webhooks`. |
| `OURA_ENABLED` | `false` | Interrupteur Oura. |
| `OURA_CLIENT_ID` / `OURA_CLIENT_SECRET` | vide | Fournis par Oura ; le secret signe aussi ses pushes. |
| `OURA_WEBHOOK_VERIFICATION_TOKEN` | vide | Chaîne aléatoire donnée à Oura avec ses abonnements (`python -m app.connectors.oura create-webhooks`) ; vide : vérification refusée, pas de renouvellement. |
| `OURA_AUTHORIZE_URL` / `OURA_TOKEN_URL` / `OURA_API_BASE_URL` | `https://cloud.ouraring.com/oauth/authorize`, `https://api.ouraring.com/oauth/token`, `https://api.ouraring.com` | Hôtes Oura. |
| `OURA_URLS` | vide | JSON : clés `authorize`, `token`, `personal_info`, `sleep`, `subscriptions`, `revoke`. |
| `WHOOP_ENABLED` | `false` | Interrupteur WHOOP. |
| `WHOOP_CLIENT_ID` / `WHOOP_CLIENT_SECRET` | vide | Fournis par WHOOP ; le secret signe aussi ses pushes. |
| `WHOOP_AUTHORIZE_URL` / `WHOOP_TOKEN_URL` / `WHOOP_API_BASE_URL` | `https://api.prod.whoop.com/oauth/oauth2/auth`, `…/oauth/oauth2/token`, `https://api.prod.whoop.com/developer` | Hôtes WHOOP. |
| `WHOOP_URLS` | vide | JSON : clés `authorize`, `token`, `profile`, `sleep`, `recovery`, `body`, `access`. |
| `INTERVALS_ENABLED` | `false` | Interrupteur Zwift et MyWhoosh (par Intervals.icu). |
| `INTERVALS_CLIENT_ID` / `INTERVALS_CLIENT_SECRET` | vide | Fournis par Intervals.icu (Settings › Apps › Manage App). |
| `INTERVALS_BASE_URL` | `https://intervals.icu` | Hôte OAuth et API. |
| `INTERVALS_URLS` | vide | JSON : clés `authorize`, `token`, `upsert`, `events`, `disconnect`. |
| `OFFICIAL_CONNECTORS_PILOT_USERS` | vide | Ids ou e-mails de comptes PaceForge (séparés par des virgules ; un e-mail est lu en base au démarrage du site) : eux seuls voient et lancent les connexions officielles. Vide : tout le monde. |

Toutes sont dans `docker-compose.prod.yml` et `.env.example`.

## URLs à déclarer chez les fournisseurs (déjà envoyées)

| Fournisseur | Usage | URL |
|---|---|---|
| COROS | Redirection OAuth | `https://paceforge.fr/connect/coros/callback` |
| COROS | Webhook (push des séances) | `https://paceforge.fr/webhook/coros` |
| Garmin | Redirection OAuth | `https://paceforge.fr/connect/garmin/callback` |
| Garmin | Pushes, un chemin par type de résumé | `https://paceforge.fr/webhook/garmin/{type}` |
| Garmin | ou tous les types sur un seul chemin | `https://paceforge.fr/webhook/garmin` |
| Wahoo | Redirection OAuth | `https://paceforge.fr/connect/wahoo/callback` |
| Wahoo | Webhook (`workout_summary`), avec son jeton | `https://paceforge.fr/webhook/wahoo` |
| Polar | Redirection OAuth | `https://paceforge.fr/connect/polar/callback` |
| Polar | Webhook du client (`EXERCISE`, `SLEEP`, `NIGHTLY_RECHARGE`, `CONTINUOUS_HEART_RATE`), créé par la commande ci-dessous | `https://paceforge.fr/webhook/polar` |
| Oura (à déclarer) | Redirection OAuth | `https://paceforge.fr/connect/oura/callback` |
| Oura (à déclarer) | Webhook (abonnements `sleep` × create/update/delete, créés par `python -m app.connectors.oura create-webhooks`) | `https://paceforge.fr/webhook/oura` |
| WHOOP (à déclarer) | Redirection OAuth | `https://paceforge.fr/connect/whoop/callback` |
| WHOOP (à déclarer) | Webhook (modèle v2) | `https://paceforge.fr/webhook/whoop` |

Types Garmin à activer dans le portail (« API Configuration », livraison **Push**) :
`https://paceforge.fr/webhook/garmin/activities`, `…/activityDetails`, `…/manuallyUpdatedActivities`,
`…/dailies`, `…/sleeps`, `…/hrv`, `…/bodyComps`, `…/deregistrations`, `…/userPermissionsChange`.
À laisser désactivés (reçus et ignorés s’ils arrivent, jamais stockés) : `epochs`, `stressDetails`, `userMetrics`,
`pulseox`, `allDayRespiration`, `healthSnapshot`, `skinTemp`, `bloodPressures`, `moveIQActivities`,
`activityFiles`, `mct`, `menstrualCycleTracking`.

Aucune collision : `/coros/callback` reste le rappel du lien MCP COROS, `/connections/…` les pages de connexion de
l’app, `/garmin/…` les adresses de l’ancienne connexion Garmin (fermée le 4 déc. : elles renvoient vers Réglages),
`/webhook/strava` à Strava.

## Ce qui est vérifié, ce qui est supposé

Sources lues le 15 novembre 2026 :
[COROS « Partner API Access »](https://support.coros.com/hc/en-us/articles/53181766856724-Partner-API-Access),
[spécification OAuth2 PKCE de Garmin](https://developerportal.garmin.com/sites/default/files/OAuth2PKCE.pdf)
(publique), [présentation du programme Garmin](https://developer.garmin.com/gc-developer-program/overview),
la liste publique des fournisseurs de Nango (`packages/providers/providers.yaml` : `coros`, `coros-sandbox`,
`garmin-oauth2`), le code ouvert d’[Open Wearables](https://github.com/the-momentum/open-wearables)
(`backend/app/services/providers/garmin/`).

### Garmin

| Élément | Statut | Source |
|---|---|---|
| OAuth 2.0 PKCE S256, autorisation `connect.garmin.com/oauth2Confirm` (`response_type`, `client_id`, `code_challenge`, `code_challenge_method`, `redirect_uri`, `state`) | Vérifié | Spécification Garmin |
| Échange du code : `grant_type`, `client_id`, `client_secret`, `code`, `code_verifier`, `redirect_uri` ; jeton d’accès 24 h, refresh ~90 j, **nouveau refresh à chaque rafraîchissement** | Vérifié | Spécification Garmin |
| Hôte du point de jetons | **Divergence** : la spécification écrit `connectapi.garmin.com`, Nango et Open Wearables utilisent `diauth.garmin.com` (défaut retenu). À trancher avec la doc du portail ; `GARMIN_CONNECT_TOKEN_URL` le change. | Spécification / Nango / Open Wearables |
| `GET /wellness-api/rest/user/id` → `{"userId": …}`, stable d’une autorisation à l’autre | Vérifié | Spécification Garmin (Open Wearables utilise `/partner-gateway/rest/user/id` : `GARMIN_CONNECT_URLS` si besoin) |
| `GET /wellness-api/rest/user/permissions` | Vérifié (format de réponse ambigu : liste ou `{"permissions": […]}`, les deux sont lus) | Spécification Garmin, Open Wearables |
| `DELETE /wellness-api/rest/user/registration`, obligatoire sur « Déconnecter » et suppression de compte | Vérifié | Spécification Garmin |
| Livraison Push seulement, pas d’historique, capacité limitée (Starter) | Vérifié | Présentation du programme |
| En-tête `garmin-client-id` sur les pushes | Supposé | Open Wearables (le vérifie en production) |
| Forme des pushes `{type: [éléments avec userId]}`, noms de types (`activities`, `activityDetails`, `dailies`, `sleeps`, `hrv`, `bodyComps`, `deregistrations`, `userPermissionsChange`…) | Supposé | Open Wearables |
| Champs des résumés (`activityId`, `startTimeInSeconds`, `startTimeOffsetInSeconds`, `durationInSeconds`, `distanceInMeters`, `averageHeartRateInBeatsPerMinute`, `sleepLevelsMap`, `hrvValues`, `timeOffsetHeartRateSamples`, `timeOffsetSleepRespiration`, `weightInGrams`…) | Supposé | Open Wearables ; noms publics de l’API Health/Activity |
| `activityId` = identifiant Garmin Connect (donc le même que l’ancienne connexion stockait) | Supposé | Open Wearables, Terra |

### COROS

| Élément | Statut | Source |
|---|---|---|
| OAuth 2.0 multi-utilisateur (authorize, access token, refresh, deauthorize, bind state) ; getUserInfo, getWorkoutRecords (30 j par appel, 3 mois en arrière), getDailyData ; getWorkoutDetailFit ; push du résumé de séance ~5 min après synchro, avec relances, client id/secret en en-têtes ; 1 000 appels/min | Vérifié | Page COROS |
| `open.coros.com/oauth2/authorize`, `/oauth2/accesstoken`, `/oauth2/refresh-token` ; `openId` dans la réponse de jetons ; pas de PKCE ni de scopes listés | Vérifié (source tierce publique) | Nango |
| Chemins `deauthorize`, `user`, `workouts` (`/oauth2/deauthorize`, `/coros/userinfosim`, `/v2/coros/sport/list`) ; jeton et `openId` en paramètres de requête ; enveloppe `{result: "0000", data}` ; un refresh qui peut répondre « 0000 » seul | Supposé | Mémoire de la documentation COROS, non relue |
| Chemins `daily` et `fit` | **Inconnus** (valeurs provisoires) : à poser dans `COROS_PARTNER_URLS` | — |
| Corps du push (`sportDataList`), noms des en-têtes (plusieurs graphies acceptées, les deux exigés) | Supposé | — |
| Champs d’une séance (`labelId`, `mode`/`subMode`, `startTime`, `endTime`, `startTimezone` en quarts d’heure, `distance` en m, `duration` en s, `avgHeartRate`, `calorie`, `fitUrl`) et la table `mode/subMode` → sport | Supposé ; **le fichier FIT, quand il est lu, l’emporte** (format public : sport, temps, distance, D+, FC, tours) | — |
| `labelId` = l’identifiant que stocke le lien MCP | Supposé (un doublon sous un autre id est de toute façon rattaché, jamais dupliqué) | — |
| Données du jour (`happenDay`, `steps`, `calorie`) | Supposé ; seuls les pas (et kcal) sont lus | — |

### Wahoo et Polar

Sources lues le 21 novembre 2026 : la documentation publique de Wahoo (cloud-api.wahooligan.com) et celle de Polar
AccessLink v3 (www.polar.com/accesslink-api), telles que résumées dans la demande du propriétaire ; rien n’a encore
été vérifié sur un vrai compte.

| Élément | Statut | Source |
|---|---|---|
| Wahoo : `api.wahooligan.com/oauth/authorize` (`client_id`, `redirect_uri`, `response_type=code`, `scope`, `state`), `/oauth/token` (formulaire avec `client_id`, `client_secret`), scopes `user_read workouts_read offline_data`, jeton d’accès ~2 h, **nouveau refresh à chaque rafraîchissement** | Doc publique, non relue ici | Doc Wahoo |
| Wahoo : `GET /v1/user` → `id` ; `GET /v1/workouts?page=&per_page=` → `{workouts: […]}` ; `DELETE /v1/permissions` | Doc publique, non relue ici (enveloppe `workouts` supposée ; une liste nue est lue aussi) | Doc Wahoo |
| Wahoo : webhook `{event_type: "workout_summary", webhook_token, user {id}, workout_summary {…, file {url}, workout {…}}}` ; autres `event_type` acquittés, ignorés | Doc publique, non relue ici ; un 2xx suffit (supposé) | Doc Wahoo |
| Wahoo : champs (`id`, `starts` ISO 8601 UTC, `minutes`, `name`, `workout_type_id` ; résumé `distance_accum` m, `duration_active_accum` / `duration_total_accum` s, `heart_rate_avg`, `ascent_accum`, `calories_accum`, `power_avg`) ; nombres possiblement en chaînes (lus des deux façons) | Supposé ; **le FIT l’emporte** | — |
| Wahoo : fichier FIT sur un hôte `wahooligan.com` | Supposé (`WAHOO_CLOUD_FIT_HOSTS`) | — |
| Wahoo : table `workout_type_id` (`WORKOUT_TYPES`) : 1 course, 3 piste, 4 trail, 5 tapis, 67 course (compétition), 71 course virtuelle ; quelques vélos, marche, rando, natation, rameur, yoga ; inconnu → « Workout » (importé quand même, comme COROS et Garmin) | Supposé. **Divergence** : la consigne du 21 nov. disait « 3 tapis, 5 trail » ; la table publique de Wahoo lue de mémoire dit 3 piste, 4 trail, 5 tapis (retenue). Sans effet sur « course ou pas » (1, 3, 4, 5 sont tous des courses) ; le FIT tranche trail/tapis quand il est lu. | Table publique de Wahoo (mémoire) |
| Polar : `flow.polar.com/oauth2/authorization` (`scope=accesslink.read_all`), jetons à `polarremote.com/v2/oauth2/token` en Basic, réponse `access_token`, `expires_in` (années), `x_user_id`, **pas de refresh** | Doc publique, non relue ici | Doc Polar |
| Polar : `POST /v3/users {"member-id"}` (409 = déjà inscrit, accepté), `DELETE /v3/users/{x_user_id}`, `GET /v3/exercises` (30 derniers jours), `GET /v3/exercises/{id}`, `GET /v3/exercises/{id}/fit` | Doc publique, non relue ici | Doc Polar |
| Polar : `member-id` = `pf-` + 32 caractères hex de HMAC-SHA256(`SECRET_KEY`, id du compte) : opaque, jamais l’e-mail ; change si `SECRET_KEY` change (409 alors impossible à relier : sans effet, Polar renvoie l’identifiant par `x_user_id`) | Choix PaceForge | — |
| Polar : webhook `POST /v3/webhooks {events: ["EXERCISE", "SLEEP", "NIGHTLY_RECHARGE", "CONTINUOUS_HEART_RATE"], url}` (Basic), réponse `data.signature_secret_key` ; push `{event, user_id, entity_id, timestamp, url}`, en-tête `Polar-Webhook-Signature` = HMAC-SHA256 hex du corps brut | Doc publique, non relue ici (enveloppe `data` supposée ; un objet nu est lu aussi) | Doc Polar |
| Polar : un PING est acquitté sans vérifier sa signature (envoyé à la création, avant que PaceForge ait la clé ; il ne porte rien) ; l’`url` du push est ignorée, PaceForge reconstruit l’adresse depuis `entity_id` (lettres, chiffres, `_`, `-`, 64 au plus) | Choix PaceForge | — |
| Polar : champs d’un exercice (`id` chaîne courte, `start_time` à l’heure locale + `start_time_utc_offset` en minutes, `duration` ISO 8601, `distance` m, `sport`, `detailed_sport_info`, `heart_rate {average, maximum}`, `calories`, `ascent`) ; table des sports (`SPORTS` : RUNNING, ROAD_RUNNING, TRAIL_RUNNING, TREADMILL_RUNNING, TRACK_AND_FIELD_RUNNING, INDOOR_RUNNING… ; inconnu → « Workout ») | Supposé ; **le FIT l’emporte** | — |
| `user_id` d’un push Polar = `x_user_id` de l’échange de jetons | Supposé | — |

Les exemples de charges utiles des tests (`tests/official_connector_fixtures.py`, et ceux en tête de
`tests/test_official_connectors_wahoo_polar.py`) sont **étiquetés comme
supposés** : à remplacer par de vraies charges (doc du portail, ou premier push journalisé sur le compte du
propriétaire).

## Ce qui est stocké, et où

Mêmes tables et mêmes étiquettes de source que les anciens liens, pour que Santé, la préférence de montre
(`users.health_source` : « COROS », « Garmin ») et la frise du sommeil continuent de fonctionner. Chaque ligne de
santé porte `details.via` (`garmin_connect_api` ou `coros_partner_api`) pour la traçabilité.

| Donnée | Garmin officiel | COROS officiel |
|---|---|---|
| Activités | `Activity.garmin_activity_id` (même colonne que l’ancienne connexion) ; tours (Strava) depuis `activityDetails` ; parent multisport ignoré (les étapes arrivent seules) | `Activity.coros_activity_id` ; valeurs et tours du fichier FIT quand il est lisible |
| Sommeil | `sleep` (fenêtre, minutes endormi, phases), intervalles de phases (`HealthSample`, source Garmin), `nap` | — (le lien MCP les apporte) |
| VFC de nuit | `hrv` : exp(moyenne ln RMSSD) des relevés `hrvValues` dans les phases endormies de la nuit stockée ; jamais `lastNightAvg` | — |
| FC de nuit | `hr_night` : relevés du jour (`timeOffsetHeartRateSamples`) dans la nuit, partie après minuit (`partial`) | — |
| Respiration | `resp_night` : relevés du résumé de sommeil (`timeOffsetSleepRespiration`) ; `allDayRespiration` ignoré | — |
| Journée | `steps` (kcal, minutes d’intensité), `hr_day` (24 h), `stress` (moyenne Garmin, contexte seulement, comme l’ancienne connexion) | `steps` (kcal) |
| Pesées | `weight`, `body_fat` avec `measured_at` (lues par `athlete_weight` et Santé) | — |
| Activités Wahoo / Polar | `Activity.wahoo_activity_id` (id de la séance Wahoo, entier) / `Activity.polar_activity_id` (id de l’exercice Polar, chaîne) ; `raw_data.source` « wahoo » / « polar », `raw_data.via` `wahoo_cloud_api` / `polar_accesslink_api` ; valeurs et tours du FIT quand il est lisible ; rien d’autre (ni santé, ni charge, ni index de marque) | |
| Jamais | Body Battery, Training Readiness, score de sommeil, statut VFC, VO2 max, charge, FC de repos de marque, SpO2 | récupération, charge, stress, score de sommeil, niveau, FC de repos de marque |

Ordre d’arrivée : une VFC ou une FC de nuit reçue avant la nuit attend (nouvel essai toutes les 30 min pendant
4 h) ; au dernier essai, la VFC est calculée sur sa propre fenêtre (étiquetée `main_window_v1`), la FC de nuit est
abandonnée.

Consentement : sans consentement aux données de santé, un push de santé Garmin est écarté dès la requête web (rien
n’est mis en file) et `health.store_daily` / `store_samples` refusent de toute façon ; la lecture COROS ne demande
même pas les données du jour. Les activités arrivent toujours. Wahoo n’apporte que des activités : la
connexion ne demande pas le consentement aux données de santé (comme Strava), et le retirer ne la déconnecte pas.
Polar le demande depuis le 23 déc. (nuits et FC du jour), et le retirer la déconnecte.

Idempotence : même résumé deux fois → une ligne (identifiant d’activité unique ; une valeur par jour, métrique et
source).

## Doublons et coexistence avec les anciens liens

Règle : **un lien par marque**. Faire la connexion officielle d’une marque **remplace** son ancien lien (lien MCP
COROS révoqué ; pour Garmin, la ligne `garmin_connections` oubliée s’il en restait une : la fermeture du 4 déc. les a
toutes supprimées), après l’échange de jetons réussi ; ce qui a été reçu reste. Si l’athlète reconnecte ensuite
l’ancien lien COROS, les deux écrivent les mêmes lignes (même source, même jour) : jamais de double
compte, la dernière écriture gagne. Activités : même identifiant → même ligne ; identifiant différent → jumeau
retrouvé (même sport, départ à 3 min, distance à 15 %) et rattaché.

## Sécurité des pushes

- COROS : client id et secret de l’application dans les en-têtes, comparés à temps constant ; sinon 401.
- Garmin : en-tête `garmin-client-id` comparé à temps constant (désactivable par `GARMIN_CONNECT_REQUIRE_CLIENT_HEADER`) ; corps qui doit être un objet de types connus (sinon 400) ; chaque élément doit nommer un `userId` d’un lien actif (les inconnus sont ignorés, réponse identique) ; un élément dont l’identifiant ne correspond pas à son lien est écarté dans le worker ; une désinscription n’est appliquée que si Garmin ne confirme plus l’accès actuel (avis tardif d’une ancienne autorisation).
- Wahoo : `webhook_token` du corps comparé à temps constant à `WAHOO_CLOUD_WEBHOOK_TOKEN` (vide : tout est refusé) ; sinon 401. Le worker vérifie encore que le lien nomme bien l’utilisateur Wahoo du push.
- Polar : `Polar-Webhook-Signature` comparée à temps constant au HMAC-SHA256 du corps brut (clé `POLAR_ACCESSLINK_WEBHOOK_SECRET`, vide : tout est refusé) ; sinon 401. PING acquitté sans rien faire.
- Tailles maximales (seulement connecteur actif) : `activityDetails` et la racine 32 Mo (réduits aux tours avant la file), autres types 8 Mo, désinscriptions et permissions 64 Ko, COROS et Wahoo 1 Mo, Polar 64 Ko.
- Les fichiers FIT ne sont téléchargés que depuis `COROS_PARTNER_FIT_HOSTS` / `WAHOO_CLOUD_FIT_HOSTS`, en HTTPS, 32 Mo au plus ; ceux de Polar depuis l’API Polar, avec le jeton de l’athlète.
- Courtier Celery indisponible : 503, le fournisseur renvoie (Garmin n’envoie chaque résumé qu’une fois).

## Liste d’activation

0. Garmin, **avant** que le propriétaire accepte le contrat : déployer la fermeture de l’ancienne connexion (migration
   `v7a8b9c0d1e2`, qui supprime les sessions Garmin stockées) et vérifier en production que `/garmin/connect` renvoie
   vers Réglages ; livrer l’app qui l’accompagne (TestFlight). Fait dans le code le 4 déc. (« Ancienne connexion
   Garmin : fermée »).
1. Recevoir les identifiants ; lire la documentation du portail ; comparer avec « vérifié / supposé » ci-dessus et
   corriger au besoin par `*_URLS` ou dans le code (chemins COROS `daily` et `fit`, hôte des jetons Garmin).
2. Vérifier que les URLs déclarées sont exactement celles du tableau ; pour Garmin, activer les types listés en
   livraison Push.
3. Merger la branche (migrations `k2f3a4b5c6d7` puis `l3a4b5c6d7e8` chaînées après les autres) et déployer : rien ne
   change encore.
4. Dans Coolify : `OFFICIAL_CONNECTORS_PILOT_USERS=<id ou e-mail du compte du propriétaire>`, puis
   `GARMIN_CONNECT_CLIENT_ID`, `GARMIN_CONNECT_CLIENT_SECRET`, `GARMIN_CONNECT_ENABLED=true` (et/ou les variables
   COROS). Redéployer (le worker relit la planification au démarrage).
5. Sur le compte pilote : Réglages › « Garmin · connexion officielle » › Connecter. Vérifier dans les journaux :
   pushes acceptés (pas de « client header missing »), activités créées, nuit, VFC, pas. Garmin : outil
   « Partner Verification » du portail. COROS : une séance arrive ~5 min après une synchro ; vérifier ses tours, et
   que les données du jour arrivent (sinon `COROS_PARTNER_URLS` → `daily`).
6. Remplacer les exemples supposés des tests par une vraie charge (anonymisée) et ajuster les correspondances.
7. Ouvrir à tous : vider `OFFICIAL_CONNECTORS_PILOT_USERS`, redéployer. La politique de confidentialité affiche
   alors les lignes du connecteur actif (déjà le cas pendant le pilote : le traitement a lieu).
8. **Wahoo** : dans le portail développeur Wahoo, sur l’app « PaceForge », poser l’URL de webhook
   `https://paceforge.fr/webhook/wahoo` et un jeton aléatoire, le même dans `WAHOO_CLOUD_WEBHOOK_TOKEN` ; vérifier
   que la redirection déclarée est `https://paceforge.fr/connect/wahoo/callback`. Puis `WAHOO_CLOUD_CLIENT_ID`,
   `WAHOO_CLOUD_CLIENT_SECRET`, `WAHOO_CLOUD_ENABLED=true` (pilote d’abord, comme ci-dessus). Après la connexion,
   les 120 dernières séances arrivent ; vérifier `workout_type_id` et le FIT d’une vraie séance (hôte du fichier :
   `WAHOO_CLOUD_FIT_HOSTS`).
9. **Polar** : `POLAR_ACCESSLINK_CLIENT_ID`, `POLAR_ACCESSLINK_CLIENT_SECRET` posés, créer **une fois** le webhook du
   client : `docker compose exec web python -m app.connectors.polar_accesslink create-webhook` (URL par défaut
   `BASE_URL/webhook/polar` ; `show-webhook` pour relire). Copier `signature_secret_key` dans
   `POLAR_ACCESSLINK_WEBHOOK_SECRET`, puis `POLAR_ACCESSLINK_ENABLED=true`, redéployer. Sans webhook, les séances
   arrivent quand même par la lecture des 12 h.
10. Application iPhone/Android : la version livrée avec la fermeture de l’ancienne connexion Garmin (4 déc.) ouvre la
   feuille officielle Garmin dès que le serveur l’offre (`official.garmin`) ; rien d’autre à livrer. Une app plus
   ancienne ouvre `/connections/garmin`, qui n’affiche plus qu’une phrase : la mettre à jour avant d’ouvrir Garmin.

### Dans l’app Android et dans Chrome (25 déc. 2026)

- La WebView Android ne donne que l’origine (`https://paceforge.fr`) comme expéditeur d’un message, jamais la page :
  l’app rejetait donc toutes les réponses du site, et aucune connexion ne pouvait s’y faire. `senderUrl`
  (`mobile/src/navigation.ts`) prend la page que le site déclare, seulement si l’origine est la nôtre. Le banc natif
  tourne aussi dans ce mode (`NATIVE_SENDER=origin`).
- Chrome applique `form-action` à toutes les redirections qui suivent un formulaire : après l’accord santé,
  « Continuer » n’ouvrait pas la marque. La réponse est maintenant une page qui y va d’elle-même
  (`health_consent.leaves_site`). Ne pas revenir à une redirection.
- Wahoo passe, comme les autres, par la feuille de connexion de l’app.

## Bascule depuis les anciens liens

Garmin : **fait le 4 déc.**, sans attendre l’officiel (voir la section suivante). Ce qui suit vaut pour COROS.

1. Pendant le pilote puis l’ouverture : les deux blocs coexistent dans Réglages ; le bloc officiel dit qu’il
   remplace l’ancien lien. Un athlète passe à l’officiel en cliquant « Connecter » : son ancien lien est retiré, ses
   données restent.
2. COROS dans l’app : dès que COROS officiel est actif pour le compte, la feuille de connexion de l’app passe par le
   flux officiel (rien à livrer). Attention : tant que les données du jour COROS n’apportent pas nuits et VFC (à
   vérifier, étape 5), un athlète qui passe à l’officiel perd ses nuits COROS : garder COROS en pilote dans ce cas.
3. Prévenir les athlètes encore sur l’ancien lien (e-mail ou bandeau) ; fixer une date.
4. Ensuite, dans une livraison à part : retirer le bouton de connexion du lien MCP (`coros_connect.html`, route
   `/coros/connect`), puis, après la date, sa synchro (`app/services/coros.py` côté MCP, l’entrée beat `sync-coros`),
   les tables `coros_connections` et `oauth_clients` (migration qui les vide puis les supprime) et ses lignes de la
   politique. La colonne `coros_activity_id` reste (le connecteur officiel l’utilise). Quand plus aucun ancien lien
   ne reste, `app.connectors.base.LEGACY` et la table vide `garmin_connections` peuvent partir aussi.

## Ancienne connexion Garmin : fermée (4 déc. 2026)

Décision du propriétaire, le 4 déc. : « J'accepte garmin et ferme l'ancienne ». L’article 15.8 du « Garmin Connect
Developer Program Agreement » interdit de demander ou d’obtenir les identifiants Garmin de l’athlète et tout autre
système d’autorisation que celui de Garmin, et le contrat prend fin de lui-même à la moindre violation ; l’ancienne
connexion faisait saisir l’e-mail et le mot de passe Garmin dans Réglages. Elle est fermée dans le code avant
l’acceptation.

- **Adresses** : `/garmin/connect`, `/garmin/login`, `/garmin/mfa`, `/settings/garmin/disconnect` (GET ou POST)
  renvoient vers `/settings#garmin` (303 ; pour htmx, 204 avec `HX-Redirect`) sans rien lire de la requête ;
  `/settings/garmin/sync` répond `HX-Refresh` (une page restée ouverte se recharge). `/connections/garmin` (que
  l’app ouvrait) n’affiche qu’une phrase, jamais de formulaire ni de demande de consentement.
- **Supprimé** : le formulaire de connexion et le code MFA (`garmin_login.html`, `garmin_settings.html`,
  `garmin_sync_state.html`), la porte de consentement `app/routers/garmin_consent.py`, la tâche
  `app/tasks/garmin_sync.py` (`paceforge.sync_garmin`, `paceforge.sync_garmin_user`) et l’entrée beat
  `sync-garmin`, la synchro à l’ouverture de Santé et « Synchroniser » (Réglages, app), le réglage `GARMIN_SYNC`
  (supprimé de la configuration, de `docker-compose.prod.yml` et de `.env.example` : le retirer aussi d’un `.env`
  local, qu’une clé inconnue empêcherait de charger), dans `app/services/garmin.py` la connexion
  (`garminconnect`, magasin Redis des connexions en cours), les jetons, le client HTTP, les synchros et l’état, la
  dépendance `garminconnect` (et `curl-cffi`, `requests`, `charset-normalizer`, `ua-generator` qu’elle seule
  tirait), la ligne de la politique de confidentialité sur l’e-mail et le mot de passe Garmin.
- **Migration `v7a8b9c0d1e2`** : vide `garmin_connections` (jetons d’accès et de rafraîchissement chiffrés,
  identifiant client, nom de profil, état de synchro). Irréversible : la descente ne restaure rien. La table reste,
  vide, parce que `app.connectors.base.legacy_connected` et `replace_legacy` (un lien par marque) la lisent encore ;
  plus rien n’y écrit.
- **Gardé** : les activités (`activities.garmin_activity_id`) et les mesures de santé de source « Garmin » déjà
  reçues (l’historique de l’athlète, que le connecteur officiel continue sous la même source) ; la préférence
  `users.health_source` « Garmin » ; dans `app/services/garmin.py`, `connection_for` et `disconnect` (la table vide :
  connecteur officiel, suppression du compte, retrait du consentement), `SPORT_TYPES` (lu par
  `garmin_connect._sport`) et les analyseurs JSON purs (sans réseau) qui décrivent la forme de cet historique et
  servent aux tests de Santé et des nuits (`tests/garmin_history_fixtures.py`). Le texte du consentement aux données
  de santé nomme toujours « stress et altitude (Garmin) » : il couvre l’historique et le connecteur officiel (le
  changer obligerait à redemander le consentement).
- **Ce que voit l’athlète** : s’il avait l’ancienne connexion (reconnu à ses données Garmin, la ligne du lien étant
  supprimée), une phrase à la place du bloc Garmin dans Réglages, sur `/connections/garmin` et dans l’écran
  Connexions de l’app : « L’ancienne connexion Garmin est fermée : tes données déjà reçues restent. La connexion
  officielle la remplacera. » Santé, Activités, Coaching et le plan lisent son historique comme avant, sans
  synchro ni attente. S’il ne l’a jamais eue : rien sur Garmin (ni bloc, ni « Connecter Garmin », ni « COROS ou
  Garmin » sur l’accueil et « La méthode »), jusqu’à ce que le connecteur officiel lui soit ouvert ; le bloc officiel
  remplace alors la phrase.
- **App** : `/mobile/connections` ajoute `"closed": {"garmin": true}` tant que Garmin officiel n’est ni ouvert au
  compte ni relié, et la phrase dans `details.garmin.notice` pour un ancien athlète Garmin. L’app (livrée avec cette
  fermeture, TestFlight) masque la ligne Garmin et ses boutons, affiche la phrase, et n’ouvre Garmin que par la
  feuille officielle (`official.garmin`) ; elle n’ouvre plus jamais `/connections/garmin`.

## Retour arrière

`*_ENABLED=false` (ou retirer le secret) puis redéployer : routes en 404, plus de planification, plus de lignes dans
la politique, blocs masqués. Les liens officiels restent en base, inertes ; ils sont supprimés (avec désinscription
chez le fournisseur, au mieux) à la suppression du compte ou au retrait du consentement. Les données reçues restent,
sauf celles de COROS : sans lien COROS, le balayage horaire les supprime.
Le lien MCP COROS n’a jamais été touché par le code et fonctionne toujours ; un athlète passé à l’officiel le
reconnecte dans Réglages. L’ancienne connexion Garmin, elle, est fermée (4 déc.) et ne revient pas. Pour effacer complètement : vider `official_connections` (la migration
descendante supprime la table). La descente de `l3a4b5c6d7e8` supprime les séances que seuls Wahoo ou Polar avaient
apportées, les liens Wahoo et Polar, puis les deux colonnes.

## Confidentialité (texte prêt)

Affiché dans « Qui reçoit quoi » de `/privacy` **seulement** quand le connecteur est actif
(`partials/official_privacy.html`) :

- **COROS** (COROS Wearables Inc.), si tu relies COROS par sa connexion officielle : tu autorises PaceForge sur la
  page de COROS. COROS envoie ensuite à PaceForge le résumé de chaque séance quelques minutes après la
  synchronisation de ta montre, et PaceForge y lit le fichier de la séance (tours, fréquence cardiaque, dénivelé) ;
  avec ton consentement aux données de santé, il lit aussi tes pas et tes calories du jour. Les serveurs de COROS
  sont hors UE pour les comptes Monde (États-Unis) et Chine. « Déconnecter » retire l’accès de PaceForge chez COROS
  et supprime tes données COROS de PaceForge.
- **Garmin** (Garmin Ltd. et ses filiales, États-Unis, hors UE), si tu relies Garmin par sa connexion officielle :
  tu autorises PaceForge sur la page de Garmin, sans lui donner ton mot de passe, et tu y choisis ce que tu
  partages. Garmin envoie ensuite à PaceForge tes activités (résumé, tours, fréquence cardiaque) et, avec ton
  consentement aux données de santé, tes résumés du jour (pas, calories, minutes d’intensité, fréquence cardiaque,
  stress), ton sommeil et ses phases, ta VFC et ta respiration de nuit, tes pesées (poids, masse grasse).
  « Déconnecter » ou la suppression de ton compte retirent cet accès chez Garmin ; tu peux aussi le retirer dans
  Garmin Connect.

- **Wahoo** (Wahoo Fitness LLC, États-Unis, hors UE), si tu relies Wahoo par sa connexion officielle : tu autorises
  PaceForge sur la page de Wahoo, en lecture seule, sans lui donner ton mot de passe. Wahoo envoie ensuite à
  PaceForge le résumé de chaque séance enregistrée (date, durée, distance, dénivelé, fréquence cardiaque, puissance,
  calories), et PaceForge y lit le fichier de la séance (tours, fréquence cardiaque) ; seulement tes activités,
  aucune donnée de santé. « Déconnecter » ou la suppression de ton compte retirent cet accès chez Wahoo.
- **Polar** (Polar Electro Oy, Finlande), si tu relies Polar par sa connexion officielle : tu autorises PaceForge sur
  la page de Polar, en lecture seule, sans lui donner ton mot de passe, et PaceForge t’inscrit auprès de Polar sous
  un identifiant anonyme (jamais ton e-mail). Polar signale ensuite à PaceForge chaque nouvelle séance, que PaceForge
  lit avec son fichier. Depuis le 23 déc., aussi les nuits et la FC du jour, avec le consentement aux données de santé :
  texte en place dans `partials/official_privacy.html` et une ligne du tableau de `privacy.html`.

La ligne du tableau « Activités importées de Strava, COROS ou Garmin » nomme aussi Wahoo et Polar, chacun seulement
quand il est actif. Rien d’autre à changer : cette ligne et la liste des données de
santé (texte du consentement, `health_consent.DATA`) couvrent déjà ces données ; le consentement n’a pas à être
redemandé (même liste). À vérifier avec les contrats : l’entité COROS et la localisation des serveurs de la Partner
API (le texte reprend celle du lien MCP), un éventuel accord de traitement à signer avec chaque fournisseur.

Export (« Télécharger mes données ») : `connexions.json` liste les liens officiels (fournisseur, identifiant chez
lui, permissions, état, dates, dernière erreur), jamais leurs jetons. Suppression du compte et retrait du
consentement : désinscription chez le fournisseur puis suppression du lien.

## Application mobile : verdict

- **COROS : rien à livrer.** L’app demande déjà le lien de sa feuille de connexion (`/mobile/oauth/coros`) ; le
  serveur fait démarrer cette feuille sur le flux officiel quand COROS officiel est actif pour le compte
  (`/connect/coros?next=app`), et le retour se fait sur le même `paceforge://devices?connection=coros&result=…`.
  L’état, « Synchroniser » et « Déconnecter » suivent le lien officiel.
- **Garmin : livré avec la fermeture de l’ancienne connexion (4 déc.), à publier sur TestFlight.**
  `mobile/src/connections.ts` lit `official` et `closed` ; `mobile/App.tsx` (`connectProvider`) ouvre la feuille
  (`refreshConnections({ provider: 'garmin', kind: 'link' })`) seulement quand `official` nomme `garmin`, et
  n’ouvre plus `/connections/garmin` ; `DevicesScreen.tsx` masque une connexion fermée et affiche sa phrase.
  Côté serveur : `/mobile/connections` ajoute `"official": {"garmin": true}` quand Garmin officiel est visible pour
  le compte, `"closed": {"garmin": true}` sinon ; l’action `link` est acceptée pour `garmin` dans le premier cas
  seulement ; `/mobile/oauth/garmin` (ticket, consentement, retour à l’app) existe. Une app plus ancienne ouvre
  encore `/connections/garmin` dans sa WebView : une phrase, sans formulaire.

## Agendas : Google Agenda et Outlook (Coaching › « Mon agenda »)

Statut au 23 novembre 2026 : **code prêt, éteint**, aucun identifiant créé. Rien n’a été essayé contre les vrais
Google et Microsoft : tout est testé contre des faux (`tests/test_coaching_accounts.py`). Ce que ces connexions lisent
et comment : `docs/coaching.md` › « Mon agenda ». Code : `app/services/coaching_accounts.py` (pas dans
`app/connectors` : elles n’apportent aucune activité, seulement des heures occupées).

Comme les connecteurs officiels, chacun est **actif** seulement si son drapeau est à `true` **et** son client id et
son secret sont posés (`settings.google_calendar_ready`, `settings.microsoft_calendar_ready`) : sinon « Mon agenda »
ne montre pas son bouton (le calendrier de l’iPhone reste, dans l’app), les routes répondent 404, la politique de confidentialité n’en dit rien, rien n’appelle le
fournisseur.

| Variable | Défaut | Rôle |
|---|---|---|
| `GOOGLE_CALENDAR_ENABLED` | `false` | Interrupteur Google Agenda. |
| `GOOGLE_CALENDAR_CLIENT_ID` / `GOOGLE_CALENDAR_CLIENT_SECRET` | vide | Le client OAuth « Application Web » de Google Cloud. |
| `GOOGLE_CALENDAR_URLS` | vide | JSON, un point d’accès remplacé : clés `authorize`, `token`, `revoke`, `freebusy`. |
| `MICROSOFT_CALENDAR_ENABLED` | `false` | Interrupteur Outlook. |
| `MICROSOFT_CALENDAR_CLIENT_ID` / `MICROSOFT_CALENDAR_CLIENT_SECRET` | vide | L’« ID d’application (client) » et la **valeur** d’un secret client de l’inscription Entra. |
| `MICROSOFT_CALENDAR_SCOPE` | `Calendars.ReadBasic` | La permission déléguée lue : `Calendars.ReadBasic` (la moindre) ou `Calendars.Read` (repli). Toute autre valeur est lue comme `Calendars.ReadBasic`. |
| `MICROSOFT_CALENDAR_URLS` | vide | JSON : clés `authorize`, `token`, `calendar_view`. |

URLs de redirection à déclarer : `https://paceforge.fr/coaching/agenda/google/callback` (Google) et
`https://paceforge.fr/coaching/agenda/microsoft/callback` (Microsoft) — bâties sur `BASE_URL`, comme les autres.

### Chez Google (Google Cloud Console, compte contact@paceforge.fr)

1. **Projet** : console.cloud.google.com › nouveau projet « PaceForge ».
2. **API** : API et services › Bibliothèque › « Google Calendar API » › Activer.
3. **Google Auth Platform › Branding** (l’ancien « Écran de consentement OAuth ») : nom de l’application
   « PaceForge » ; e-mail d’assistance contact@paceforge.fr ; page d’accueil `https://paceforge.fr` ; règles de
   confidentialité `https://paceforge.fr/privacy` ; conditions d’utilisation `https://paceforge.fr/cgu` ; domaine
   autorisé `paceforge.fr` (déjà validé dans la Search Console : la balise `google-site-verification` est servie) ;
   contact développeur contact@paceforge.fr. Pas de logo au début (un logo déclenche une vérification de la marque).
4. **Audience** : type « Externe ». Statut de publication :
   - « En test » : 100 utilisateurs de test au plus, à lister ici (leur e-mail Google) ; leurs autorisations
     **expirent après 7 jours** — l’écran dit alors « À reconnecter » chaque semaine. Bien pour essayer sur ton
     propre compte ;
   - « En production » sans vérification : l’écran « Google n’a pas validé cette application » s’affiche et 100
     nouveaux utilisateurs au plus, mais plus d’expiration à 7 jours.
5. **Accès aux données** : « Ajouter ou supprimer des niveaux d’accès » › saisir
   `https://www.googleapis.com/auth/calendar.freebusy` (« Voir vos disponibilités dans vos agendas »), et rien
   d’autre. Regarde l’étiquette que la console lui donne (non sensible, sensible, restreint) : la documentation
   publique ne le dit pas. Si elle est « sensible », la publication demande la vérification de l’application :
   domaine validé, page d’accueil et politique de confidentialité sur ce domaine, une justification de la permission
   (« PaceForge place les séances d’entraînement de l’athlète hors de ses heures occupées ; il ne lit que les
   intervalles occupés, jamais un événement ; c’est la permission la plus étroite de l’API Agenda »), une courte vidéo
   qui montre le bouton, l’écran de consentement et les heures données aux séances ; Google annonce 3 à 5 jours
   ouvrés.
6. **Clients** : « Créer un client » › type « Application Web », nom « PaceForge web » ; URI de redirection
   autorisés : `https://paceforge.fr/coaching/agenda/google/callback` (aucune origine JavaScript). Copie l’ID client
   et le secret.
7. **Coolify** : `GOOGLE_CALENDAR_ENABLED=true`, `GOOGLE_CALENDAR_CLIENT_ID=…`, `GOOGLE_CALENDAR_CLIENT_SECRET=…`,
   puis redéploie.

### Chez Microsoft (centre d’administration Microsoft Entra)

1. **Un annuaire** : entra.microsoft.com, avec un annuaire Entra au nom de PaceForge (gratuit, créé avec un compte
   Azure pour contact@paceforge.fr ; un compte Microsoft personnel seul ne peut plus inscrire d’application).
2. **Inscriptions d’applications › Nouvelle inscription** : nom « PaceForge » ; types de comptes pris en charge :
   « Comptes dans un annuaire d’organisation (tout locataire Microsoft Entra ID – multilocataire) et comptes Microsoft
   personnels (par exemple, Skype, Xbox) » ; URI de redirection : plateforme « Web »,
   `https://paceforge.fr/coaching/agenda/microsoft/callback`.
3. **Certificats et secrets** › « Nouveau secret client » (24 mois au plus) : copie sa **valeur** (pas son ID), et
   note la date d’expiration — à renouveler avant, sinon chaque lecture échoue.
4. **Autorisations de l’API** › Ajouter › Microsoft Graph › Autorisations déléguées : `Calendars.ReadBasic` et
   `offline_access`. Retire `User.Read`, ajoutée d’office et inutile ici. Aucun consentement administrateur n’est
   demandé pour ces deux-là ; une organisation peut néanmoins l’exiger de son côté (l’athlète voit alors « Ton
   organisation n’autorise pas cette connexion… »).
5. **Personnalisation et propriétés** : page d’accueil `https://paceforge.fr`, conditions `https://paceforge.fr/cgu`,
   confidentialité `https://paceforge.fr/privacy`. **Vérification de l’éditeur** (le badge bleu, et ce que beaucoup
   d’organisations exigent pour laisser leurs employés consentir à une application multilocataire) : un identifiant
   Microsoft AI Cloud Partner Program vérifié, rattaché à l’annuaire, et le domaine d’éditeur `paceforge.fr` vérifié —
   ce dernier demande de servir `https://paceforge.fr/.well-known/microsoft-identity-association.json`, **qui
   n’existe pas encore** (une petite route à ajouter le jour où tu la demandes). Sans elle, les comptes personnels
   Outlook.com et les organisations qui le permettent se connectent quand même.
6. **Coolify** : `MICROSOFT_CALENDAR_ENABLED=true`, `MICROSOFT_CALENDAR_CLIENT_ID=<ID d’application (client)>`,
   `MICROSOFT_CALENDAR_CLIENT_SECRET=<valeur du secret>`, `MICROSOFT_CALENDAR_SCOPE=Calendars.ReadBasic`, puis
   redéploie.
7. **Si les comptes personnels sont refusés** (des fils Microsoft Q&A rapportent des 401/403 avec
   `Calendars.ReadBasic` sur Outlook.com) : la source passe à « À reconnecter » aussitôt après la première lecture et
   le journal du worker dit « refused the reading (check MICROSOFT_CALENDAR_SCOPE) ». Ajoute alors `Calendars.Read`
   dans les autorisations de l’API, pose `MICROSOFT_CALENDAR_SCOPE=Calendars.Read`, redéploie : chaque athlète
   reconnecte une fois. Aucune nouvelle version n’est nécessaire.

### Confidentialité (texte en place)

Avec un connecteur configuré, `/privacy` ajoute (`partials/agenda_privacy.html`, `partials/coaching_privacy.html`) :

- dans « Qui reçoit quoi », pour Google : « **Google** (Google LLC, États-Unis, hors UE), si tu connectes Google
  Agenda dans Coaching › « Mon agenda » : tu autorises PaceForge sur la page de Google, sans lui donner ton mot de
  passe, à voir seulement tes disponibilités. PaceForge y lit tes heures occupées des 21 prochains jours ; jamais un
  titre, un lieu ni un participant. « Retirer », l’arrêt du coaching ou la suppression de ton compte retirent cet
  accès chez Google ; tu peux aussi le retirer dans ton compte Google. » ;
- pour Microsoft : « **Microsoft** (Microsoft Corporation, États-Unis, hors UE), si tu connectes Outlook dans
  Coaching › « Mon agenda » : tu autorises PaceForge sur la page de Microsoft, sans lui donner ton mot de passe, à
  lire ton agenda. PaceForge n’en demande que le début, la fin et la disponibilité (occupé, absent) de chaque
  événement des 21 prochains jours ; jamais un titre, un lieu ni un participant. « Retirer » efface l’accès chez
  PaceForge ; pour le retirer aussi chez Microsoft, passe par ton compte Microsoft. » ;
- « Apple et Google ne reçoivent rien de PaceForge. » devient, Google configuré : « Apple ne reçoit rien de
  PaceForge, ni Google en dehors de Google Agenda si tu le connectes. » ;
- la ligne « Coaching (bêta) · ton agenda » dit « si tu connectes Google Agenda[, Outlook] ou le calendrier de ton
  iPhone », « l’accès à ce compte (chiffré, jamais ton mot de passe) ». Depuis le 24 novembre 2026, plus aucune
  adresse ne se colle : la ligne le dit, et dit que celles collées avant restent conservées, chiffrées, jusqu’à leur
  retrait. Le calendrier de l’iPhone y est toujours nommé (il ne dépend d’aucun connecteur : l’app le lit sur le
  téléphone et n’envoie que les heures occupées, docs/coaching.md › « Mon agenda »).

À vérifier avec un juriste : l’entité Google à nommer pour des utilisateurs européens (Google Ireland Limited est le
fournisseur des services Google dans l’EEE ; le texte nomme Google LLC comme pour les autres fournisseurs
américains), et les clauses de transfert hors UE.

### Application mobile

Une modification native, **livrée dans ce lot, à publier sur TestFlight** : l’app ouvre la connexion Google ou
Outlook dans la feuille de connexion du système (Google refuse les WebView), et annonce qu’elle sait le faire
(`.pf-native-agenda`). Une app installée plus ancienne ne montre pas les deux boutons ; depuis le 24 novembre 2026,
plus aucune adresse ne s’y colle non plus : une connexion faite depuis paceforge.fr ou une app à jour y apparaît dans
la liste, avec « Retirer ».
