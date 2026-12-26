# Problèmes rencontrés par les utilisateurs

Demande du propriétaire, 25 décembre 2026 : « Il faut remonter automatiquement les erreurs », « Car je n’ai aucune
idée des problèmes », « Ça ne devrait pas rester inaperçu ». Rien n’est demandé à l’utilisateur, et rien ne lui est
montré : « CA NE DOIT PAS etre visible des user », « il faut juste mettre sur bugsink non ? » (même jour).

## Ce qui remonte

| Quoi | D’où | Niveau dans Bugsink |
|---|---|---|
| L’app s’est fermée toute seule (erreur JavaScript de l’app) | app, au démarrage suivant | fatal |
| Message d’erreur affiché dans l’app | app, tous ceux de `App.tsx` | erreur |
| Connexion à une marque refusée ou ratée | serveur, au retour de la marque | erreur |
| Connexion jamais terminée : 15 min sans nouvelle | serveur, `tasks/problems.py`, toutes les 10 min | erreur |
| Page en erreur (500) | serveur, `exceptions.py` | erreur, avec la trace Python |
| Bouton ou page qui ne répond plus (erreur JavaScript, fichier non chargé) | pages, `static/js/problems.js` | erreur |
| Serveur injoignable, demande refusée | pages | avertissement |

Une connexion se suit en quatre pas : bouton touché, fenêtre demandée, fenêtre ouverte, page de la marque ouverte.
Une fenêtre refermée par l’utilisateur est dite par l’app (`annule`) : ce n’est pas une panne, rien ne part.
Arrêtée sur notre page « Continuer avec… » dans une app d’avant la 1.1.0 (14) : rien ne part, ces versions ne disent
pas la fenêtre refermée. Depuis la (14), un arrêt sur cette page est quelqu’un qui y reste bloqué : il part. Le pas atteint dit où elle s’est arrêtée. Une connexion réussie range les échecs d’avant dans « Réglés depuis ».

Chaque mise en ligne coupe le site une vingtaine de secondes : une erreur 502 à 504 tombée de 60 s avant à 30 s après le
démarrage du serveur n’est pas gardée. Une coupure plus longue l’est.
Pendant cette coupure l’app redemande seule la page toutes les deux secondes, une minute au plus, en gardant le rond
de chargement : « Écran indisponible » ne vient qu’après (essai : `tests/browser/native/interrupted.cjs`).

Les apps déjà installées envoient ce que voient les pages du site et le serveur. Les messages propres à l’app et ses
plantages demandent une version qui contient `mobile/src/problems.ts`.

**Hors de portée** : un plantage natif avant le démarrage du JavaScript. Il se lit dans Play Console (Android vitals)
et dans App Store Connect (TestFlight › Plantages).

## Où ça arrive

- **Bugsink**, celui du propriétaire (`https://bugsink.dataik.com`, projet « paceforge »), par `app/sentry.py` et la
  variable `SENTRY_DSN` de Coolify. Les apps et les pages n’y parlent pas : elles envoient à `/api/problems`, et le
  serveur nettoie puis transmet. Aucune clé ni adresse de suivi n’est donc dans les apps.
- **Un problème = une fiche**, quels que soient le compte et le téléphone. Étiquettes : appareil, version, système,
  marque ; le compte par son numéro seulement. Les coupures de réseau font une seule fiche. Un visiteur sans compte est
  transmis une fois, une fiche par type (n’importe qui peut écrire à la route).
- **Mail** : Bugsink écrit à chaque fiche nouvelle, ou revenue après avoir été marquée réglée. Les mails de l’app
  (`ALERT_EMAIL`, `app/error_alerts.py`) ne servent que sans `SENTRY_DSN`.
- La table `app_problems` garde la trace 90 jours pour l’export et la suppression du compte. Aucune page ne la montre.

## Ce qui n’est jamais gardé

Aucune mesure de santé ni position. D’un message, `services/problems.py` retire les chiffres, le texte cité, les
adresses et le JSON ; d’une erreur JavaScript, il ne garde que les endroits du code ; d’une adresse, que son chemin
sans identifiant. Tout s’efface à 90 jours ou avec le compte, et figure dans l’export (`problemes_app.json`).

## Ajouter un message d’erreur dans l’app

L’afficher par `error`, `loadError`, `healthIssue` ou `refreshIssue` de `App.tsx` : il remonte seul. Ailleurs, appeler
`problems.tell` de `mobile/src/problems-native.ts`.
