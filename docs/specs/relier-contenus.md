# Relier les contenus — lot A : vidéos liées, connexions, entités cliquables

| | |
|---|---|
| Statut | Lot A livré et calibré (2026-12-10) ; phase en cours |
| Origine | Feuille de route n° 4 : phase 2 (premiers livrables : score de parenté, `/videos/{id}/related`, onglet « Connexions », entités cliquables dans le résumé et la transcription) |
| Migration | `0018_video_links` |

## Ce qui change pour l'utilisateur

Sur la page d'une vidéo terminée :

- **« Vidéos liées »**, sous le résumé : les 5 vidéos de la bibliothèque les plus proches, chacune avec ce qui les relie, en étiquettes : « Mêmes personnes : Mme Durand, … », « Mêmes organisations », « Mêmes lieux », « Même sujet », « Même série ». Tant que le calcul n'a pas eu lieu : « Recherche des vidéos liées en arrière-plan… ».
- **Onglet « Connexions »** : les personnes, organisations, lieux et dates de la vidéo, groupés par type, avec le nombre de vidéos de la bibliothèque qui citent chacun (« 3 vidéos », « cette vidéo seulement ») et le nombre de mentions. Chaque nom ouvre sa fiche (`/entities/{id}`). « Masquer » retire une entité trop générale (« France ») : elle ne relie plus les vidéos et reste visible dans Personnes et dates.
- **Entités cliquables** dans le résumé et la transcription : les noms de personnes, d'organisations et de lieux de la vidéo deviennent des liens vers leur fiche (infobulle : type et nombre de vidéos).

## Choix

### Score de parenté (`backend/app/relations.py`)

Un lien entre deux vidéos combine trois signaux :

| Signal | Calcul | Poids |
|---|---|---|
| Entités partagées | Cosinus des deux ensembles d'entités pondérés par leur rareté (`log(1 + N / n)`, IDF). Seuls les types personne, organisation et lieu comptent ; les dates relient tout et rien. Les entités masquées sont ignorées. Dans une bibliothèque de 10 vidéos ou plus, une entité citée par plus de la moitié d'entre elles ne compte pas. | 0,4 |
| Sujet | Cosinus des centroïdes (moyenne normalisée des embeddings `bge-m3` des passages, déjà calculés pour les questions), ramené à ce qui est habituel pour cette vidéo : 0 à la médiane de ses cosinus avec les autres (0,5 en dessous de 5 vidéos), 1 pour un sujet identique. | 0,5 |
| Même série | Les deux vidéos sont dans la même série de réunions. | 0,1 |

- Un lien n'est gardé qu'au-dessus de 0,08 ; chaque vidéo garde ses 20 meilleurs liens, enregistrés dans les deux sens (table `video_links`, avec les entités partagées les plus rares, 8 au plus). Les noms sont lus à l'affichage : un renommage se voit tout de suite.
- « Même sujet » s'affiche à partir d'un score de sujet de 0,35.
- Poids et seuil calibrés le 2026-12-10 sur la bibliothèque d'évaluation (« Mesure » ci-dessous). Les valeurs de départ (0,5 / 0,4 / 0,1, seuil 0,12) faisaient 76,7 %.

### Quand les liens sont calculés

Le calcul ne demande aucun appel de modèle : quelques lectures de la base et des produits scalaires.

- À la fin de l'indexation (`index_video`) et du relevé des entités (`extract_video_entities`) d'une vidéo, par `worker.refresh_relations`, qui n'échoue jamais la tâche appelante.
- Par une tâche de fond `RELATE` (file secondaire, comme `INDEX` et `ENTITIES`), mise en file quand :
  - une entité est masquée ou réaffichée, pour chaque vidéo qui la cite ;
  - deux entités sont fusionnées, pour chaque vidéo qui cite l'entité gardée ;
  - une vidéo entre dans une série ou en sort (création, rattachement, suppression de la série), pour les seules vidéos qui changent ;
  - au démarrage du worker, pour les vidéos jamais reliées ou reliées par une version plus ancienne du calcul (`relations.VERSION`, table `video_relation_states`). Changer le calcul revient à monter `VERSION`.
- Les vidéos indexées avant cette version reçoivent leur centroïde au premier calcul, à partir de leurs passages enregistrés (`ensure_centroid`).
- Le calcul d'une vidéo remplace tous les liens qui la touchent, dans les deux sens. Les autres vidéos ne sont pas recalculées : la rareté des entités et la médiane des sujets bougent un peu quand la bibliothèque grandit, et une vidéo peut perdre un lien que son propre calcul aurait gardé. L'approximation est acceptée : le rattrapage par `VERSION` remet tout à plat.

### Affichage

- `GET /videos/{id}/related?limit=5` (1 à 20) : vidéos liées, score, et raisons en clair (`relations.reasons`), avec `computed` pour distinguer « pas encore calculé » de « rien de proche ».
- `GET /videos/{id}/entities` donne désormais, pour chaque entité, le nombre de vidéos qui la citent (`videos`).
- Entités cliquables (`frontend/lib/entityLinks.ts`, `EntityText.tsx`) : une seule expression régulière par vidéo, noms les plus longs d'abord, mots entiers, sans tenir compte de la casse ; noms de 3 caractères au moins ; pas les dates (« lundi », « 2024 » donneraient trop de faux liens). Dans la transcription, les liens sont calculés une fois par transcription, pas à chaque mise à jour de la lecture (vidéos de 6 h). Une ligne qui porte des mots douteux garde leur soulignement, et le mode correction n'affiche pas de liens.

## Mesure : la bibliothèque d'évaluation

La bibliothèque de l'utilisateur ne comptait qu'une vidéo au 2026-12-10. Une bibliothèque d'évaluation a donc été construite (`backend/bench/relations/`).

- **30 enregistrements en 5 grappes de 6** (`briefs.json`) : comité de pilotage d'un projet ERP, cours d'histoire romaine, vidéos de PC portables, bureau d'un club de rugby amateur, podcast de cuisine. Deux séries de réunions (ERP, rugby) et une série de cours.
- **Pièges voulus** :
  - Julien Robert est DSI dans la grappe ERP et trésorier du club de rugby ;
  - Lyon est cité dans l'ERP et dans la cuisine ;
  - la France est citée dans plusieurs grappes ;
  - la grappe cuisine ne partage presque aucun nom : seul le sujet la relie ;
  - ERP et rugby sont deux séries de réunions au vocabulaire proche (budget, planning).
- **Transcriptions** écrites une fois par `qwen3:8b` à partir de chaque brief (`corpus.json`, versionné : chaque mesure porte sur les mêmes textes). Elles sont découpées en phrases horodatées comme le ferait Whisper, sans noms d'intervenants.
- **Passage par les vrais modèles de l'application** : relevé des entités (`entities.extract`, `qwen3:8b`) et embeddings des passages (`build_passages`, `bge-m3`). Le cache est dans `.bench-cache/bench/relations-features.json`. Rien n'est écrit dans la base de l'application.
- **Jugement** : une vidéo liée est pertinente si elle est de la même grappe. Une case vide parmi les 5 compte comme une erreur.
- **Limite** : les textes sont générés et le jugement suit la grappe prévue, pas un avis humain vidéo par vidéo. Le relevé d'entités, lui, est celui de l'application, avec son bruit réel : « budget », « prix », « bocaux » ou « réunion » sont relevés comme organisations.

```sh
MSYS_NO_PATHCONV=1 docker compose run --rm --no-deps -v "<dépôt>\backend:/app" -v "<dépôt>\.bench-cache:/cache" -e BENCH_CACHE=/cache/bench worker python -m bench.relations.evaluate score
# generate : transcriptions manquantes ; features : entités et centroïdes ; score : détail vidéo par vidéo ; grid : poids et seuil
```

Il faut la pile de l'application démarrée pour Ollama ; seule la commande `worker` est lancée à part, avec le code monté.

### Résultats

| Réglage | Précision des 5 premières | Vidéos à 4/5 ou mieux | Liens affichés justes |
|---|---|---|---|
| Départ : 0,5 / 0,4 / 0,1, seuil 0,12 | 76,7 % | 20 / 30 | 96 % de 120 (30 cases vides sur 150) |
| Meilleur de la grille : 0,4 / 0,5 / 0,1, seuil 0,05 | 91,3 % | 29 / 30 | 92 % de 149 |
| **Retenu : 0,4 / 0,5 / 0,1, seuil 0,08** | **90,0 %** | **28 / 30** | **92 % de 146** |

Par grappe, avec le réglage retenu : PC 93 %, histoire romaine 93 %, rugby 93 %, cuisine 87 %, ERP 83 %.

- **Le seuil compte, les poids presque pas.** Avec les poids de départ, abaisser le seuil de 0,12 à 0,05 fait passer la précision de 76,7 % à 90,7 %. Les erreurs étaient surtout des cases vides, pas des vidéos fausses. Les poids forment un plateau : de 0,1 / 0,7 / 0,2 à 0,5 / 0,4 / 0,1, la précision reste entre 89 et 91 %.
- **Seuil de 0,08 plutôt que 0,05** : on perd 1,3 point. En échange, on garde une marge pour une bibliothèque où rien n'est vraiment proche. Le score de sujet se mesure par rapport à la médiane de la vidéo, donc un seuil trop bas y afficherait des voisins faibles.
- **Les erreurs restantes sont les pièges** :
  - Julien Robert relie l'ERP au rugby (3 fois) ;
  - « France » relie un comité ERP au tournoi de rugby (2 fois) ;
  - « Lyon » relie l'histoire de la gastronomie lyonnaise à la guerre des Gaules ;
  - des réunions de l'une et l'autre série remplissent la 5ᵉ place d'une grappe faible (ERP, cuisine).
  « Masquer » dans l'onglet Connexions règle les cas comme « France » ; un homonyme reste un homonyme.
- **« Même sujet » peut s'afficher sur un faux lien** : ERP et rugby atteignent un score de sujet de 0,39 à 0,42, au-dessus du seuil de 0,35.
- Avec un seuil de 0,08, **la même série suffit à lier deux vidéos** (0,1). Ce n'était pas le cas à 0,12. C'est voulu : l'utilisateur a lui-même regroupé ces réunions.
- Le changement de calcul monte `relations.VERSION` à 2 : les liens existants sont recalculés au démarrage du worker.

## Critères de sortie (feuille de route n° 4, phase 2)

| Critère | État |
|---|---|
| « Vidéos liées » : au moins 4 des 5 premières jugées pertinentes, sur une bibliothèque de test d'au moins 30 vidéos | **Tenu** le 2026-12-10 sur la bibliothèque d'évaluation : 90 % des 5 premières pertinentes (4,5 sur 5 en moyenne), 28 vidéos sur 30 à 4/5 ou mieux. Jugement par grappe, voir « Mesure ». |
| Graphe de 1 000 vidéos en moins de 2 s | **Tenu** le 2026-12-11 par le lot B : API 281 ms, dessin 1,1 s au plus (`docs/specs/graphe-bibliotheque.md`). |
| Aucune entité classée dans un type absent des quatre types de Sténo | Tenu par construction : les types restent ceux du relevé (`entities.py`), le lot n'en ajoute aucun. |

## Reste de la phase 2

- ~~`/library/graph` et la vue en graphe~~ : livrés par le lot B (`docs/specs/graphe-bibliotheque.md`) ;
- ~~notes de la vidéo et « Ajouter à la note »~~ : livrés par le lot D (`docs/specs/notes-video.md`) ;
- ~~fiche d'entité en page complète (passages, chat limité à ses vidéos)~~ et ~~« Chercher plus de connexions »~~ : livrés par le lot C (`docs/specs/fiche-entite.md`) ;
- ~~étiquettes suggérées~~ : livrées par le lot E (`docs/specs/etiquettes-suggerees.md`) ;
- en option, enrichissement par une copie hors ligne de Wikipédia (Kiwix).

## Tests

`backend/tests/test_relations.py` : rareté des entités, ordre et bornes des liens, sujet relatif à l'habitude de la vidéo, raisons affichées, entité masquée, vidéo supprimée, centroïde des vidéos anciennes, nombre de vidéos par entité, rattrapage et tâche `RELATE`, échec sans conséquence, et reliaison après masquage, fusion et changement de série.
