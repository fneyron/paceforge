# Mises à jour de l’app

Demande du propriétaire, 25 décembre 2026 : « du coup il doivent constament mettre à jour ?? ton processus de test est
mauvais ». Deux règles depuis : une correction arrive sur les téléphones sans nouvelle version à installer, et rien
n’arrive à personne avant la fin des essais.

## Ce qui se passe à une fusion sur `main` qui touche `mobile/`

`mobile-release.yml` enchaîne :

1. **Les essais** (`mobile.yml`) : code, écrans dans un navigateur, vraie app sur émulateur Android et sur simulateur
   iPhone. Un échec arrête tout.
2. **La correction à distance** (EAS Update, canal `production`) : le code JavaScript et ses images partent vers les
   apps installées, Android et iPhone.
3. **Une version à installer**, seulement si la partie native de l’app est nouvelle : test interne Google Play et
   TestFlight. Un repère `app-android-…` ou `app-ios-…` (tag git) dit qu’elle est publiée ; si la publication échoue, la fusion
   suivante recommence.

## Partie native

Modules natifs, autorisations, plugins, icônes, widget, version d’Expo : ce qu’un téléphone ne peut recevoir que par une
installation. `mobile/native-version.json` en garde une empreinte par plateforme, qui est aussi la `runtimeVersion` : une
correction n’atteint jamais une version pour laquelle elle n’est pas faite. Quand l’empreinte change, les essais échouent
jusqu’à ce que le changement soit voulu : `node scripts/native-version.mjs --write` dans `mobile/`, et le fichier est
joint à la demande de fusion. Regrouper ces changements : chacun demande une installation.

## Sur le téléphone

- L’app cherche une correction à son lancement, puis à l’écran au plus tous les quarts d’heure (`src/updates.ts`).
- Elle l’applique au lancement suivant, ou au retour dans l’app après dix minutes d’absence. Jamais sous les doigts, ni
  pendant une synchronisation, une connexion ou l’ouverture d’une notification.
- Une correction qui plante au démarrage est abandonnée par le téléphone, qui reprend la version d’avant ; le problème
  remonte (`docs/problemes.md`). La version dite dans un problème porte la date de la correction (UTC).
- Les versions d’avant le 25 décembre 2026 au soir n’ont pas ce mécanisme : une dernière installation est nécessaire.

## Revenir en arrière

Annuler le commit et fusionner : la version d’avant part comme une nouvelle correction, après les essais.

## Règles des magasins

Apple (contrat développeur, 3.3) et Google (politique « Device and Network Abuse ») permettent le code interprété
téléchargé, tant qu’il ne change pas l’objet de l’app et respecte leurs règles. Donc : des corrections et des
améliorations, jamais une fonction cachée à l’examen. Offre gratuite d’Expo : 1 000 utilisateurs actifs par mois
(décembre 2026) ; au-delà, les corrections ne sont plus servies aux autres.

## Ce que les essais ne voient pas

Aucun vrai téléphone et aucun vrai compte de marque : les pages des marques sont des doublures. Les particularités d’un
fabricant et les vraies pages de connexion ne se voient que par les problèmes remontés.
