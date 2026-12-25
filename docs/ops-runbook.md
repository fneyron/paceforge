# Exploitation de PaceForge

Un serveur, Coolify, la pile de `docker-compose.prod.yml` : `app` (uvicorn, 4 workers), `celery-worker` (les
synchros longues et beat, le planificateur), `celery-worker-default` (les sondages Strava, les événements du
webhook, la purge horaire), `db` (PostgreSQL 16, volume `pgdata`), `redis` (volume `redisdata`) et
`db-backup` (les sauvegardes, volume `pgbackups`). Chaque conteneur a une limite mémoire et des journaux
tournants (5 × 10 Mo). Les variables viennent de l’environnement de Coolify ; `.env.example` les décrit
toutes.

## Déployer

1. Un push sur `main` lance `.github/workflows/deploy.yml` : les tests sur SQLite et sur PostgreSQL (schéma
   construit par les migrations), la répétition sauvegarde/restauration, puis le job `deploy` appelle le
   webhook Coolify et attend que `https://paceforge.fr/health` serve l’empreinte du commit (`build`, calculée
   par `app/build.py` sur `app/`, `alembic/`, `pyproject.toml` et les verrous). Rouge après 10 min : le build
   Coolify a échoué ou l’app redémarre en boucle — ouvrir le journal de déploiement dans Coolify. Le Dockerfile
   et le compose n’entrent pas dans l’empreinte (Coolify les réécrit au build) : un déploiement qui ne change
   qu’eux se vérifie dans le journal Coolify.
2. Coolify reconstruit les images (les dépendances viennent de `requirements.lock`, une couche gardée en cache
   tant que le verrou ne change pas) et remplace les conteneurs. `app` exécute `alembic upgrade head` au
   démarrage, puis uvicorn ; l’ancien conteneur reçoit SIGTERM et finit ses requêtes (20 s) ; un worker a
   12 min pour finir la synchro en cours.
3. Une pull request lance les mêmes tests sans déployer.

Pas d’environnement de préproduction : les tests et la vérification de `/health` sont le filet.

## Revenir en arrière

- Le code : `git revert <sha> && git push` (3 à 4 min, tests compris) ; ou, dans Coolify, « Deploy » sur un
  commit précédent (sans les tests).
- La base : **les migrations ne reviennent jamais en arrière en production**. Une migration est additive
  (ajouter la colonne, la remplir, et seulement un déploiement plus tard retirer l’ancienne) ; un défaut se
  corrige par une nouvelle migration poussée sur `main`. Si une migration casse le démarrage, `app` redémarre
  en boucle et le site est indisponible : corriger et pousser. Si des données ont été altérées, dans cet
  ordre : arrêter `app` et les workers, restaurer la sauvegarde prise avant la migration (ci-dessous ; la
  restauration recrée le schéma, les objets ajoutés depuis ne la bloquent pas), puis déployer le code qui
  correspond à cette sauvegarde (Coolify, « Deploy » sur ce commit) — pas l’inverse : un `app` ancien démarré
  sur une base plus récente ne reconnaît pas sa révision Alembic et boucle. Ne jamais lancer
  `alembic downgrade` sur la base de production.

## Sauvegardes

`db-backup` fait chaque jour à 03:10 UTC un `pg_dump -Fc` de la base dans le volume `pgbackups`
(`/backups/daily/paceforge-AAAA-MM-JJ.dump`), vérifié avec `pg_restore --list` ; les 14 quotidiennes et les
8 hebdomadaires (celle du dimanche, dans `/backups/weekly/`) les plus récentes sont gardées. Une sauvegarde
est aussi faite au démarrage du conteneur quand celle du jour manque. Le conteneur passe « unhealthy » quand
aucune sauvegarde n’a moins de 26 h : les notifications Coolify le signalent.

Lister, ou lancer à la main :

    docker compose -f docker-compose.prod.yml exec db-backup ls -l /backups/daily /backups/weekly
    docker compose -f docker-compose.prod.yml exec db-backup backup.sh

Sur le serveur Coolify, remplacer `docker compose -f docker-compose.prod.yml` par
`docker compose -p <nom du projet Coolify>` (`docker compose ls` le donne), ou utiliser
`docker exec <conteneur db-backup> …` (`docker ps` donne son nom).

### Copie hors du serveur

Le volume est sur le même disque que la base : il protège d’une erreur, pas de la perte du serveur. Avec
`BACKUP_S3_URL` (par exemple `s3://mon-bucket/paceforge`), `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY` et,
pour un stockage compatible S3 (OVH, Scaleway, Hetzner…), `AWS_ENDPOINT_URL` et `AWS_DEFAULT_REGION`, chaque
sauvegarde quotidienne est copiée dans le bucket après sa vérification. Au démarrage du conteneur et après chaque sauvegarde, tout dump local absent du bucket y est copié, du plus ancien au plus récent (copie de la veille en échec, même si le conteneur redémarre un autre jour ; bucket tout juste configuré) ; un fichier `.offsite` à côté du dump marque une copie réussie, et il est effacé quand le dump du jour est refait à la main. La rotation dans le bucket est celle
de ses règles de cycle de vie (en garder 30 jours, par exemple). Dans Coolify, *Settings → S3 Storages* sert
aux sauvegardes des bases que Coolify gère lui-même ; celle de PaceForge étant un service du compose, ce
sont ces variables, dans l’environnement de l’application, qui font la copie. Une copie en échec se voit
dans les journaux de `db-backup` (« FAILED: the copy »).

### Restaurer

1. Arrêter ce qui écrit dans la base :

        docker compose -f docker-compose.prod.yml stop app celery-worker celery-worker-default

2. Restaurer — le schéma est supprimé et recréé, puis rempli depuis l’archive en une transaction ; le script
   refuse de s’exécuter tant qu’une autre connexion est ouverte :

        docker compose -f docker-compose.prod.yml exec db-backup restore.sh /backups/daily/paceforge-2026-10-15.dump

   Une copie hors site se rapatrie d’abord dans le volume :

        docker compose -f docker-compose.prod.yml exec db-backup aws s3 cp s3://mon-bucket/paceforge/daily/paceforge-2026-10-15.dump /backups/daily/

3. Redémarrer avec le code qui correspond à la sauvegarde : le code en place s’il n’a pas changé depuis
   (`app` rejoue au démarrage les migrations que la sauvegarde précède), sinon un « Deploy » Coolify du
   commit de cette date (voir « Revenir en arrière ») :

        docker compose -f docker-compose.prod.yml start app celery-worker celery-worker-default

### La répétition

`scripts/backup/drill.sh` sauvegarde une base, la restaure dans une base neuve, y ajoute une table, une clé
étrangère et une colonne (un schéma qui a avancé depuis la sauvegarde), restaure de nouveau par-dessus et
compare les tables, les colonnes, le nombre de lignes de chacune et la révision Alembic. La CI l’exécute à chaque run (job *Backup and restore
drill*) ; à la main, contre un PostgreSQL local dont le schéma a été construit par `alembic upgrade head` :

    PGHOST=127.0.0.1 PGPORT=5432 PGUSER=postgres PGDATABASE=paceforge_test scripts/backup/drill.sh

## Base gérée par Coolify

Depuis le 21 déc. 2026 la base est `paceforge-db`, un PostgreSQL 16 que Coolify gère (projet PaceForge,
production), et non plus le service `db` du compose. Coolify la sauvegarde chaque jour à 03:20 UTC vers le
stockage S3 « sauvegardes-coolify » (Scaleway, 30 jours) et en garde 14 sur le serveur, comme les bases des
autres projets ; `db-backup` continue en plus ses propres dumps. L’app, les workers et `db-backup` la joignent
par le réseau `coolify` : la variable `POSTGRES_HOST` (dans Coolify) donne son nom, l’uuid de la base ; vide,
c’est de nouveau le service `db`.

Le service `db` et son volume `pgdata` restent, en lecture seule, le temps d’être sûr de la nouvelle base ; un
changement à part les retirera.

### La bascule

`scripts/backup/migrate.sh`, dans le conteneur `db-backup` (sans accès au serveur, une tâche planifiée de
l’application Coolify, conteneur `db-backup`, lancée par l’API, fait l’affaire) :

1. `migrate.sh rehearse <uuid>` copie la base sans rien arrêter, compare tables, colonnes, révision Alembic et
   lignes, puis vide la cible.
2. `migrate.sh cutover <uuid>` met la base actuelle en lecture seule (le site s’affiche, toute écriture
   échoue), la copie et exige le même nombre de lignes dans chaque table.
3. `POSTGRES_HOST=<uuid>` dans Coolify, puis « Deploy » : l’app repart sur la nouvelle base. La coupure des
   écritures dure de l’étape 2 à la fin de ce déploiement.

Revenir en arrière : vider `POSTGRES_HOST`, `PGHOST=db migrate.sh reopen` (la base d’origine accepte de nouveau
les écritures), puis « Deploy ». Ce qui a été écrit dans la nouvelle base entre-temps n’y est pas : le
recopier d’abord, par `pg_dump` de la nouvelle et `restore.sh` dans l’ancienne, si la bascule date de
plus de quelques minutes.

## Alertes

- **E-mail** (le premier filet, sans service tiers) : `ALERT_EMAIL` dans Coolify (en production :
  contact@paceforge.fr, depuis le 20 déc. 2026). Chaque erreur de l’app et des workers (niveau ERROR) part par le
  SMTP de l’app, une fois par heure au plus par type d’erreur, 24 par jour au plus et par processus ; le mail
  compte celles retenues entre deux. Secrets et adresses e-mail masqués (`app/error_alerts.py`).
- **Problèmes vécus par les utilisateurs** (apps iPhone et Android, site) : même `ALERT_EMAIL`, 12 mails par jour au
  plus à part des précédents, et la page `/settings/problemes`, ouverte aux seuls comptes dont l’adresse est dans
  `OWNER_EMAILS` (Coolify ; vide = personne). Ce qui est signalé : `docs/problemes.md`.
- **Sentry** (les erreurs de l’app et des workers) : créer un projet, copier son DSN dans la variable
  `SENTRY_DSN` de Coolify, redéployer. Sans DSN rien n’est chargé. Pas de traces de performance ni de données
  personnelles : ni corps de requête, ni variables locales, ni chaîne de requête, ni cookies
  (`app/sentry.py`) ; `release` est l’empreinte du build, celle de `/health`.
- **Disponibilité** : un moniteur externe (Better Stack, UptimeRobot, Uptime Kuma…) sur
  `https://paceforge.fr/health?deep=1` toutes les 1 à 5 min, attendu : HTTP 200 et `"status":"ok"`. Cette
  route interroge la base (`SELECT 1`) et Redis (`PING`) avec 2 s de délai et répond 503 avec le drapeau en
  défaut (`"db": false` ou `"redis": false`) ; un 503 sous charge signale un pool de connexions saturé.
  Publique, elle est limitée à 30 appels par minute et par adresse (HTTP 429 au-delà, `Retry-After: 60`) :
  un moniteur par minute en reste loin. `/health` sans paramètre reste l’épreuve rapide des conteneurs et du
  proxy, jamais limitée.
- **Coolify** : *Settings → Notifications* (e-mail, Telegram, Discord…) — les déploiements échoués et les
  conteneurs arrêtés ou unhealthy (ce qui couvre `db-backup`).
- **GitHub** : les e-mails d’échec des Actions (`deploy.yml`, `race-data.yml`) signalent un déploiement non
  vérifié ou une collecte en défaut.

## Lire les journaux

Coolify → l’application → *Logs*, par conteneur ; ou sur le serveur :

    docker compose -f docker-compose.prod.yml logs -f --tail 200 celery-worker celery-worker-default

Le journal d’accès d’uvicorn masque les valeurs des paramètres porteurs d’un secret (`?token=***`, `code=`,
`state=`, `hub.verify_token=`…). Un envoi trop gros est refusé avant lecture (413) : `refused: … bytes declared`
ou `refused: body past … bytes` (les plafonds : `app/middleware/body_limit.py`).

Repères : `Strava round:`, `COROS sync round:` (chaque ronde), `… round failed` (une
ronde en échec, remontée aussi à Sentry), `Strava quota of app` (les synchros attendent la prochaine
fenêtre), `SoftTimeLimitExceeded` (une tâche a dépassé 55 min : la ronde
reprend à l’heure suivante), `backup: FAILED` dans `db-backup`. Les rondes synchronisent les liens l’un
après l’autre : sous la limite de 55 min, environ 27 liens COROS (2 min chacun) par ronde horaire ; avant
d’atteindre ce nombre d’athlètes, découper les rondes en une tâche par lien. Plus de ronde Garmin : l’ancienne
connexion Garmin (e-mail et mot de passe) est fermée depuis le 4 déc. 2026 (docs/official-connectors.md) ; un
message `paceforge.sync_garmin…` resté dans la file au déploiement est refusé comme tâche inconnue, sans effet.

## Dépendances

`pyproject.toml` donne les contraintes, `uv.lock` la résolution, `requirements.lock`, `requirements-dev.lock`
et `requirements-research.lock` (avec hashes) ce que le Dockerfile et la CI installent. Après toute
modification de `pyproject.toml` ou une pull request Dependabot (hebdomadaire : pip, npm de `mobile/`,
GitHub Actions) : `make lock`, puis commit des quatre fichiers.

## Variables à renseigner dans Coolify

Obligatoires : `POSTGRES_PASSWORD` et `STRAVA_WEBHOOK_VERIFY_TOKEN` (aléatoires ; le compose refuse de
démarrer sans), `SECRET_KEY`, `BASE_URL`, `SMTP_USER`, `SMTP_PASSWORD`. Recommandées : `ENCRYPTION_KEYS`,
`SENTRY_DSN`, `BACKUP_S3_URL` et ses clés. Tout le reste a la valeur par défaut de `app/config.py`.
