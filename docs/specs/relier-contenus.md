# Relier les contenus — lot A : vidéos liées, connexions, entités cliquables

| | |
|---|---|
| Statut | Lot A livré (2026-12-10) ; phase en cours |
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
| Entités partagées | Cosinus des deux ensembles d'entités pondérés par leur rareté (`log(1 + N / n)`, IDF). Seuls les types personne, organisation et lieu comptent ; les dates relient tout et rien. Les entités masquées sont ignorées. Dans une bibliothèque de 10 vidéos ou plus, une entité citée par plus de la moitié d'entre elles ne compte pas. | 0,5 |
| Sujet | Cosinus des centroïdes (moyenne normalisée des embeddings `bge-m3` des passages, déjà calculés pour les questions), ramené à ce qui est habituel pour cette vidéo : 0 à la médiane de ses cosinus avec les autres (0,5 en dessous de 5 vidéos), 1 pour un sujet identique. | 0,4 |
| Même série | Les deux vidéos sont dans la même série de réunions. | 0,1 |

- Un lien n'est gardé qu'au-dessus de 0,12 ; chaque vidéo garde ses 20 meilleurs liens, enregistrés dans les deux sens (table `video_links`, avec les entités partagées les plus rares, 8 au plus). Les noms sont lus à l'affichage : un renommage se voit tout de suite.
- « Même sujet » s'affiche à partir d'un score de sujet de 0,35.
- **Ces poids et seuils sont des valeurs de départ.** Ils n'ont pas encore été calibrés (voir « Critères de sortie »).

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

## Critères de sortie (feuille de route n° 4, phase 2)

| Critère | État |
|---|---|
| « Vidéos liées » : au moins 4 des 5 premières jugées pertinentes, sur une bibliothèque de test d'au moins 30 vidéos | **Ouvert.** La bibliothèque de l'utilisateur compte une vidéo au 2026-12-10 : rien à juger. Il reste à construire une bibliothèque d'évaluation (textes en grappes de sujets, avec des personnes récurrentes, passés par les vrais modèles `bge-m3` et `qwen3:8b`), à juger les 5 premiers liens de chaque vidéo, puis à calibrer les poids ci-dessus. |
| Graphe de 1 000 vidéos en moins de 2 s | Lot suivant (vue en graphe). |
| Aucune entité classée dans un type absent des quatre types de Sténo | Tenu par construction : les types restent ceux du relevé (`entities.py`), le lot n'en ajoute aucun. |

## Reste de la phase 2

- `/library/graph` et la vue en graphe ;
- notes de la vidéo et « Ajouter à la note » ;
- fiche d'entité en page complète (passages, chat limité à ses vidéos) ;
- « Chercher plus de connexions » ;
- étiquettes suggérées ;
- en option, enrichissement par une copie hors ligne de Wikipédia (Kiwix).

## Tests

`backend/tests/test_relations.py` : rareté des entités, ordre et bornes des liens, sujet relatif à l'habitude de la vidéo, raisons affichées, entité masquée, vidéo supprimée, centroïde des vidéos anciennes, nombre de vidéos par entité, rattrapage et tâche `RELATE`, échec sans conséquence, et reliaison après masquage, fusion et changement de série.
