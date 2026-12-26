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

## Apple et Google

- « Continuer avec Apple / Google » sur les pages Connexion et Inscription, tant que les identifiants publics
  `SIGNIN_APPLE_CLIENT_ID` (Services ID) et `SIGNIN_GOOGLE_CLIENT_ID` (client Web) sont posés. Google jamais sans Apple :
  règle 4.8 de l'App Store.
- Aucun secret : le fournisseur poste un jeton d'identité signé (`response_mode=form_post`) à `/auth/apple/callback` ou
  `/auth/google/callback` ; signature, destinataire et nonce (cookie `pf_idp`, 15 min) suffisent. Aucun jeton d'accès
  n'est gardé, il n'y a donc rien à révoquer chez Apple quand un compte est supprimé.
- Compte déjà là avec la même adresse : relié, avec un mail, seulement si le fournisseur tient cette boîte (Apple, gmail.com,
  Google Workspace) ; sinon le mot de passe est demandé. Un compte jamais confirmé perd son mot de passe et ses clés.
- Compte nouveau : une page, prénom et date de naissance (15 ans, obligatoire). Pas de mot de passe ; « Mot de passe
  oublié » permet d'en choisir un.

## Dans l'app

La page de l'app est une WebView : ni clé d'accès, ni Google. La fenêtre de connexion du système s'ouvre à la place, sans
droit à demander chez Apple (pas de « domaines associés »). Elle ne partage aucun cookie avec la page :

1. la page demande un lien (`/auth/app/begin/…`) et garde un secret dans sa session ; le lien n'en porte que l'empreinte ;
2. la fenêtre (`/mobile/signin/…`) se ferme sur `paceforge://signin?code=…`, valable 2 min et une fois ;
3. l'app ouvre `/auth/app/finish?code=…` dans sa page, qui doit détenir le secret (`services/app_signin`).

Ajouter une clé depuis l'app : `/mobile/signin/ajouter`, avec le ticket à usage unique des connexions. L'app dit qu'elle
sait faire par `pf-native-signin` ; une version plus ancienne ne montre rien.

## Vérifier

`tests/test_passkeys.py`, `tests/test_identities.py` ; `tests/browser/passkey.cjs` (ordinateur, Android, iPhone, et les pages dans les apps) ;
`tests/android/walk.py` (aller et retour dans la vraie app). Un vrai Face ID ne se teste que sur un iPhone.
