# Lire et demander mieux — lot E : la recherche rapide (Ctrl+K)

| | |
|---|---|
| Statut | Livré (2026-12-11) |
| Origine | Feuille de route n° 4 : phase 5 (« Lire et demander mieux »), point « recherche rapide (Ctrl+K) : vidéos, personnes et passages, depuis n'importe quelle page » |
| Migration | aucune ; aucune nouvelle route d'API |

## Ce que voit l'utilisateur

- **Ctrl+K** (Cmd+K sur Mac), depuis n'importe quelle page, ouvre une fenêtre de recherche. Le bouton « Rechercher » en haut de la barre latérale l'ouvre aussi, et rappelle le raccourci.
- À partir de deux caractères, trois groupes de résultats :
  - **Vidéos** : celles dont le titre contient le texte tapé, accents et casse ignorés ;
  - **Personnes** : jusqu'à 4 fiches, avec leur nombre de vidéos ;
  - **Passages** : pour chaque vidéo trouvée, le passage de la transcription, avec les mots surlignés. Un passage trouvé par le sens porte la pastille « par le sens », comme dans la bibliothèque.
- Les flèches choisissent un résultat, Entrée l'ouvre, Échap ferme. La souris marche aussi.
- Un passage ouvre la vidéo à son moment (`?t=`), une personne ouvre sa fiche. La fenêtre se ferme dès que la page change. Après Échap, le focus revient là où il était.
- Sans résultat : « Aucun résultat pour « … » ». Une panne de l'API est dite dans la fenêtre.

## Comment

- **Aucune route nouvelle.** La recherche reprend celle de la bibliothèque (`GET /videos?q=…&limit=8`, recherche hybride : mots et sens, extraits compris) et celle des fiches (`GET /entities?kind=person&q=…`). Les deux pages et la fenêtre trouvent donc la même chose.
- **Les mots d'abord, le sens ensuite.** Pour chaque recherche, la fenêtre envoie en même temps :
  - la recherche par mots seuls (`mode=exact`), affichée dès qu'elle répond ;
  - la recherche hybride, qui la remplace ensuite.

  En cas de panne de la recherche hybride, les résultats par mots restent affichés.
- Une frappe annule la recherche précédente. La recherche part 180 ms après la dernière frappe.
- Logique pure dans `frontend/lib/quickSearch.ts`, testée par `frontend/tests/quickSearch.test.mjs` : raccourci, ordre des groupes, liens, longueur minimale, nombre de personnes. Fenêtre dans `frontend/components/QuickSearch.tsx`, montée une fois dans `AppShell`.
- Accessibilité : `role="dialog"` modal, champ en `combobox` avec `aria-activedescendant`, liste en `listbox` groupée, `aria-keyshortcuts` sur le bouton. C'est le même schéma que la portée « @ » du chat. Le rôle `dialog` est porté par le cadre `.modal` et non par le fond, à la différence de la fenêtre « Régénérer » : c'est le cadre qui contient la fenêtre. Tab reste dans le champ, seul contrôle de la fenêtre.

## Mesure

Sur le poste de développement (pile GPU, bibliothèque de l'utilisateur), dans le navigateur, entre la fin de la frappe et l'affichage :

| Cas | Délai |
|---|---|
| Modèle d'embeddings déjà chargé | 220 à 280 ms (dont 180 ms d'attente après la frappe) |
| Modèle d'embeddings déchargé (après 5 min sans recherche, Ollama le libère) : premiers résultats, par mots | 290 ms |
| Même cas : résultats complets, avec le sens | 1,9 s |

Le dernier chiffre explique le choix « mots d'abord ». Côté API, la recherche hybride répond en 25 à 60 ms une fois le modèle chargé, et en 2,0 à 2,6 s quand il doit être rechargé (`curl`, 2 mesures). Avant ce choix, une première recherche affichait la fenêtre vide pendant ces 2 s.

À 3 000 vidéos d'une heure, la recherche par mots coûte 545 ms côté API (`docs/specs/performance-bibliotheque.md`). La fenêtre reste donc utilisable, plus lente, sur une très grande bibliothèque.

## Limites

- Les résultats viennent des 8 premières vidéos de la recherche : une vidéo n'y donne qu'un passage, le meilleur.
- Les tags, séries et conversations ne sont pas cherchés : la bibliothèque et la page Questions s'en chargent.
- Ctrl+K est pris aussi dans un champ de saisie. Chrome et Edge le réservent sinon à la barre d'adresse.
