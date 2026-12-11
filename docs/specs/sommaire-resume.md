# Lire et demander mieux — lot B : le sommaire du résumé

| | |
|---|---|
| Statut | Livré (2026-12-11) |
| Origine | Feuille de route n° 4 : phase 5 (« Lire et demander mieux »), point « sommaire du résumé : un plan cliquable des rubriques, utile depuis le « Déroulé » des contenus longs » |
| Migration | aucune ; rien ne change côté serveur |

## Ce qui change pour l'utilisateur

- **Au-dessus du résumé**, une ligne « Sommaire » liste ses rubriques, par exemple « Déroulé · Résumé exécutif · Points clés · Décisions ».
- **Un clic sur une rubrique** fait défiler le résumé jusqu'à elle, à l'intérieur de son cadre. La page, elle, ne bouge pas.
  - Le résumé d'un contenu long commence par un « Déroulé » d'une puce par plage horaire, qui peut compter des dizaines de lignes. On passe ainsi du Déroulé aux décisions en un clic.
  - La rubrique atteinte reçoit le focus. Au clavier, on continue la lecture à partir d'elle.
- **Le sommaire n'apparaît pas** :
  - pendant la correction du résumé ;
  - quand le résumé a moins de trois rubriques.

## Les rubriques

Elles sont extraites dans `frontend/lib/outline.ts`, à partir du Markdown du résumé.

- **Ce qui compte comme rubrique** : les titres Markdown (`#` à `######`), hors des blocs de code. Le gras, l'italique et les deux-points finaux sont retirés du titre.
- **Un seul niveau est gardé** : le plus haut qui compte au moins deux titres. Un titre seul en tête, comme « # Compte rendu » au-dessus de rubriques « ## », est donc sauté.
- **Les modèles de résumé personnalisés** sont couverts de la même façon, quel que soit le niveau de titre qu'ils utilisent.

Pour qu'on puisse sauter à chaque ligne, le résumé est désormais rendu ligne par ligne, dans les deux vues : avec et sans les sources. Le texte affiché ne change pas.

## Vérifié

Dans le navigateur, en lecture seule, sur un résumé réel (5 rubriques, vue avec sources) et sur le même résumé précédé d'un Déroulé synthétique de 60 puces (vue sans sources) :
- le sommaire liste les bonnes rubriques ;
- chaque clic donne le focus à la bonne ligne ;
- la page ne défile pas.

Les dernières rubriques s'arrêtent plus bas que le haut du cadre, car le texte se termine avant : c'est le comportement normal d'un défilement en fin de contenu.

## Tests

`frontend/tests/outline.test.mjs`, lancé par `frontend-tests`, couvre :
- les rubriques et leurs lignes ;
- le titre seul ignoré ;
- moins de trois rubriques ;
- le texte sans titre et les blocs de code ;
- les titres qui contiennent `_` ou `*` dans un mot.

## Limites

- **Le sommaire ne suit pas la lecture** : il ne signale pas la rubrique visible pendant qu'on fait défiler le résumé.
- **Les sous-rubriques n'y figurent pas**, puisqu'un seul niveau est gardé.
