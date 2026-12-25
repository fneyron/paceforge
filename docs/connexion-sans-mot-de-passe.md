# Connexion sans mot de passe

Demande du propriétaire, 25 décembre 2026 : « Le cran au-dessus, c'est la connexion sans mot de passe (Apple, Google ou
clé d'accès avec Face ID). vas y met en place ». Le mot de passe reste, la clé d'accès s'ajoute.

## La clé d'accès (passkey, WebAuthn)

- **Activer** : Réglages › « Sans mot de passe ». **Entrer** : bouton de la page de connexion ; dans un navigateur récent,
  le champ Email la propose tout seul (`autocomplete="username webauthn"`).
- Le visage, l'empreinte ou le code est toujours demandé (`user_verification=REQUIRED`) et ne quitte pas l'appareil : le
  serveur garde une clé publique (`passkeys`). Elle ne marche que sur le domaine de `BASE_URL`, jamais sur une copie du site.
- Le défi est signé et sert une fois (`services/passkeys`). Les vérifications sont celles de `webauthn` (py_webauthn).
- Un mail part à chaque ajout. Une réinitialisation du mot de passe par mail retire toutes les clés d'accès, comme les
  téléphones et les clés d'API ; un changement de mot de passe dans Réglages les laisse.
- Changer de domaine rend toutes les clés d'accès inutilisables : les comptes gardent leur mot de passe.

## Dans l'app

La page de l'app est une WebView : ni clé d'accès, ni Google. La fenêtre de connexion du système s'ouvre à la place, sans
droit à demander chez Apple (pas de « domaines associés »). Elle ne partage aucun cookie avec la page :

1. la page demande un lien (`/auth/app/begin/…`) et garde un secret dans sa session ; le lien n'en porte que l'empreinte ;
2. la fenêtre (`/mobile/signin/…`) se ferme sur `paceforge://signin?code=…`, valable 2 min et une fois ;
3. l'app ouvre `/auth/app/finish?code=…` dans sa page, qui doit détenir le secret (`services/app_signin`).

Ajouter une clé depuis l'app : `/mobile/signin/ajouter`, avec le ticket à usage unique des connexions. L'app dit qu'elle
sait faire par `pf-native-signin` ; une version plus ancienne ne montre rien.

## Vérifier

`tests/test_passkeys.py` ; `tests/browser/passkey.cjs` (ordinateur, Android, iPhone, et les pages dans les apps) ;
`tests/android/connect.py` (aller et retour dans la vraie app). Un vrai Face ID ne se teste que sur un iPhone.
