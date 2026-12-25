# Problèmes rencontrés par les utilisateurs

Demande du propriétaire, 25 décembre 2026 : « Il faut remonter automatiquement les erreurs », « Car je n’ai aucune
idée des problèmes », « Ça ne devrait pas rester inaperçu ». Rien n’est demandé à l’utilisateur.

## Ce qui remonte

| Quoi | D’où | Mail |
|---|---|---|
| L’app s’est fermée toute seule (erreur JavaScript de l’app) | app, au démarrage suivant | oui |
| Message d’erreur affiché dans l’app | app, tous ceux de `App.tsx` | oui |
| Connexion à une marque refusée ou ratée | serveur, au retour de la marque | oui |
| Connexion jamais terminée : 15 min sans nouvelle | serveur, `tasks/problems.py`, toutes les 10 min | oui |
| Page en erreur (500) | serveur, `exceptions.py` | l’alerte du serveur, déjà en place |
| Bouton ou page qui ne répond plus (erreur JavaScript, fichier non chargé) | pages, `static/js/problems.js` | oui |
| Serveur injoignable, demande refusée | pages | non, page seulement |

Une connexion se suit en quatre pas : bouton touché, fenêtre demandée, fenêtre ouverte, page de la marque ouverte.
Une fenêtre refermée par l’utilisateur est dite par l’app (`annule`) : ce n’est pas une panne, aucun mail.
Le pas atteint dit où elle s’est arrêtée. Une connexion réussie range les échecs d’avant dans « Réglés depuis ».

Les apps déjà installées envoient ce que voient les pages du site et le serveur. Les messages propres à l’app et ses
plantages demandent une version qui contient `mobile/src/problems.ts`.

**Hors de portée** : un plantage natif avant le démarrage du JavaScript. Il se lit dans Play Console (Android vitals)
et dans App Store Connect (TestFlight › Plantages).

## Où ça arrive

- **Mail** à `ALERT_EMAIL`, par `app/error_alerts.py` : une fois par heure au plus pour un même problème, 12 par jour
  au plus et par processus. Un visiteur sans compte n’envoie jamais de mail (n’importe qui peut écrire à la route).
- **Page** Réglages › « Problèmes rencontrés » (`/settings/problemes`) : 30 jours, pour les comptes dont le numéro
  est dans `OWNER_USERS` (Coolify). Les autres reçoivent une 404.

## Ce qui n’est jamais gardé

Aucune mesure de santé ni position. D’un message, `services/problems.py` retire les chiffres, le texte cité, les
adresses et le JSON ; d’une erreur JavaScript, il ne garde que les endroits du code ; d’une adresse, que son chemin
sans identifiant. Tout s’efface à 90 jours ou avec le compte, et figure dans l’export (`problemes_app.json`).

## Ajouter un message d’erreur dans l’app

L’afficher par `error`, `loadError`, `healthIssue` ou `refreshIssue` de `App.tsx` : il remonte seul. Ailleurs, appeler
`problems.tell` de `mobile/src/problems-native.ts`.
