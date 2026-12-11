# Relier les contenus — lot B : le graphe de la bibliothèque

| | |
|---|---|
| Statut | Livré (2026-12-11) |
| Origine | Feuille de route n° 4 : phase 2 (`/library/graph` « nœuds et liens, limité et paginé pour tenir à l'échelle » ; « une vue en graphe (WebGL ou canvas) qui tient des milliers de nœuds, avec profondeur et filtres par période, tag, série, type d'entité ») |
| Migration | Aucune : le graphe lit les liens du lot A (`video_links`) |
| Lot précédent | `docs/specs/relier-contenus.md` (vidéos liées, score, calibrage) |

## Ce qui change pour l'utilisateur

- Une page **Graphe** (menu de gauche, `/graph`) : chaque vidéo terminée est un point, chaque lien du lot A un trait.
  - La couleur d'un point est celle de sa série ; un point sans série est gris.
  - Plus une vidéo a de liens, plus son point est gros.
- **Survoler** une vidéo éclaire ses voisines et leurs liens, et estompe le reste.
- **Cliquer** sur une vidéo l'affiche dans le panneau de droite : date, durée, série, tags, puis les vidéos reliées avec la raison de chaque lien (« Mêmes personnes », « Même sujet »…). Le panneau propose aussi « Ouvrir la vidéo » et « Centrer ici ».
- Sans vidéo choisie, le panneau liste les vidéos les plus reliées. C'est aussi un accès au clavier, que le dessin n'offre pas.
- **Filtres** : période, tag, série, et types de liens (personnes, organisations, lieux, sujet, série). Un tag cliqué dans le panneau filtre le graphe. Les filtres sont repris dans l'adresse, comme dans la Bibliothèque.
- **Autour d'une vidéo** :
  - « Voir dans le graphe », sous « Vidéos liées » de la page vidéo, ouvre `/graph?center=<id>` ;
  - la profondeur va des voisines directes jusqu'à 3 liens.

## Choix

### API : `GET /library/graph` (`backend/app/routes/graph.py`)

- **Paramètres** :
  - `tag`, `series`, `created_after`, `created_before` : mêmes règles que la Bibliothèque ;
  - `reasons` : liste séparée par des virgules, parmi `person`, `organization`, `place`, `topic`, `series` ;
  - `center`, `depth` (1 à 3) ;
  - `limit` (1 000 par défaut, 2 000 au plus) ;
  - `per_video` (5 par défaut).
- **Réponse** :
  - `nodes` : `id`, `title`, `created_at`, `duration_seconds`, `series_id`, `tags`, `degree`, `distance` ;
  - `edges` : `source`, `target`, `score`, `reasons` ;
  - `series`, `total`, `truncated`, `center`.
- **Seules les vidéos terminées** entrent dans le graphe. La vidéo centrale y reste même hors des filtres.
- **Calcul** (`relations.graph_edges`, `relations.select_graph`, fonctions pures et testées) :
  - Les deux sens d'un lien n'en font qu'un, avec le meilleur score et toutes les raisons.
  - Les raisons sont dérivées de `video_links.shared`, et une entité masquée n'en donne aucune. On ne réutilise pas `reasons()` du lot A, qui renvoie aussi les noms : le graphe n'a besoin que des types.
  - **Lisibilité** : chaque vidéo garde ses 5 meilleurs liens. Un lien reste s'il fait partie des meilleurs de l'un ou l'autre bout. Sans cette règle, une bibliothèque de 1 000 vidéos à 20 liens chacune afficherait jusqu'à 10 000 traits, et le dessin deviendrait illisible.
  - **Limite de taille** :
    - sur toute la bibliothèque, les vidéos les plus reliées passent d'abord, et une vidéo isolée sort avant une vidéo reliée ;
    - autour d'une vidéo, les plus proches passent d'abord ;
    - `total` et `truncated` le disent, et la page affiche « Les N vidéos les plus reliées sur T ».
  - La « pagination » demandée par la feuille de route prend donc la forme d'une limite et de filtres, pas de pages successives : un graphe découpé en pages n'a pas de sens.

### Affichage : sigma.js 4 (`frontend/components/LibraryGraph.tsx`)

| Choix | Pourquoi |
|---|---|
| **sigma 4.0.6 + graphology 0.26** (licence MIT) | Dessin en WebGL : il tient des milliers de points, ce qu'un dessin en SVG ne permet pas. Ce sont les seules dépendances ajoutées. |
| **ForceAtlas2 dans un web worker** (`graphology-layout-forceatlas2/worker`) | La disposition se calcule hors du fil principal : la page reste fluide. Elle s'arrête au bout de 1,5 s + 5 ms par vidéo, et jamais après 8 s. |
| **Import dynamique dans `useEffect`** | sigma a besoin de la fenêtre et de WebGL. Le module n'est chargé que sur la page Graphe : la page fait 7 kB, et le reste du site n'est pas alourdi. |
| **Couleurs du thème, lues à l'exécution** | WebGL n'interprète pas `var(--…)`. Les variables sont lues avec `getComputedStyle`, puis relues quand le thème change (attribut `data-theme`, observé). Les séries reprennent la palette des intervenants (`--speaker-1` à `--speaker-8`), les traits `--border-strong`, la mise en évidence `--accent`. |
| **Mise en évidence par réducteurs** (`nodeReducer`, `edgeReducer`) | Survol et sélection ne modifient pas le graphe : seul le dessin est recalculé (`refresh({ skipIndexation: true })`). |

## Mesure (feuille de route : « le graphe de 1 000 vidéos s'affiche en moins de 2 s »)

**API.** `backend/scripts/bench_library.py` crée maintenant, pour chaque vidéo, 20 liens dans les deux sens et un centroïde de 1 024 dimensions. Il chronomètre le graphe, les vidéos liées et le recalcul d'une vidéo. Résultats sur la pile de test, avec 1 000 vidéos, en médiane et en maximum sur 5 appels :

| Appel | Médiane | Max | Réponse |
|---|---|---|---|
| `/library/graph` (toute la bibliothèque) | 281 ms | 291 ms | 1 000 vidéos, 637 Ko |
| `/library/graph?center=…&depth=2` | 215 ms | 225 ms | 39 vidéos, 14 Ko |
| `/videos/{id}/related` | 9 ms | 12 ms | 5 vidéos |
| `relations.refresh` (recalcul d'une vidéo) | 209 ms | 252 ms | — |

**Navigateur.** Mesuré sur la page servie par l'application (GPU, poste de développement). La réponse de l'API a été remplacée dans le navigateur par un graphe synthétique de 1 000 vidéos et 4 969 liens. C'est plus que ce que l'API renvoie avec 5 liens par vidéo. Les données de l'utilisateur n'ont pas été touchées.

- La page mesure elle-même le temps qui va de la requête au premier dessin : `performance.measure("graph-first-render")`.
- Résultats :
  - premier affichage après rechargement de la page, chargement de sigma compris : 306 ms et 693 ms (deux essais) ;
  - affichages suivants : de 106 à 1 061 ms. Ils sont plus lents quand il faut d'abord arrêter le dessin et la disposition du graphe précédent.
- La disposition continue ensuite à se calculer en arrière-plan, sans bloquer la page.

**Critère tenu** : environ 0,3 s pour l'API, plus 1,1 s au plus pour le dessin, soit moins de 1,4 s.

## Tests

- `backend/tests/test_graph.py` couvre :
  - les liens non orientés, avec le meilleur score et toutes les raisons ;
  - les entités masquées, qui ne donnent aucune raison ;
  - le filtre par raison et les meilleurs liens par vidéo ;
  - la distance autour d'une vidéo et la limite (au centre, puis sur toute la bibliothèque) ;
  - la route : nœuds, séries, tags, filtres, profondeur, limite, centre gardé hors filtres, erreurs 404 et 422, vidéos non terminées.
- Le module de route ouvre sa propre session : il figure dans `MODULES` de `tests/test_phase7.py`.
- `frontend-tests` vérifie les types et la construction de la page.
