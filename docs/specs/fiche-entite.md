# Relier les contenus — lot C : la fiche d'entité complète et « Chercher plus de connexions »

| | |
|---|---|
| Statut | Livré (2026-12-11) |
| Origine | Feuille de route n° 4 : phase 2 (« une fiche d'entité devient une page complète : les vidéos et passages qui la citent, un chat limité à ces vidéos » ; « Chercher plus de connexions : à la demande, une extraction plus poussée des entités d'une vidéo (blocs plus petits) ») |
| Migration | 0019 : colonne `video_entity_states.deep` (booléen, `false` par défaut) |
| Lots précédents | `docs/specs/relier-contenus.md` (lot A), `docs/specs/graphe-bibliotheque.md` (lot B) |

## Ce qui change pour l'utilisateur

### La fiche d'une entité (`/entities/{id}`)

- **La période** où elle est citée, à côté du nombre de vidéos et de mentions : « le 18/09/2026 », ou « du 02/03/2026 au 18/09/2026 ».
- **« Souvent citée avec »** : les 12 entités le plus souvent nommées dans les mêmes vidéos, avec le nombre de vidéos en commun. Chaque nom ouvre sa fiche. Les entités masquées n'y figurent pas.
- **Les vidéos arrivent par pages de 20**, de la plus récente à la plus ancienne. « Afficher plus (20 sur 134) » charge la suite. Une entité comme « France » peut être citée dans des centaines de vidéos : la fiche ne les charge plus toutes d'un coup.
- Ce qui existait reste : les passages vidéo par vidéo, chacun avec son moment ; « Poser une question », qui ouvre les questions limitées aux vidéos de l'entité (`/ask?entity=…`) ; « Dans la bibliothèque » ; renommer, masquer et fusionner.

Le « chat limité à ces vidéos » demandé par la feuille de route existait déjà (`/ask?entity=`, lot des entités n° 16). Ce lot ne le refait pas. Les questions de révision viendront avec la phase 3.

### « Chercher plus de connexions » (onglet « Connexions » de la vidéo)

- Un encadré au-dessus des entités : « Le relevé en arrière-plan lit la vidéo par grands passages et peut manquer des noms. « Chercher plus de connexions » la relit par petits passages : plus de noms, mais plus de temps. »
- Le bouton lance une tâche de fond `ENTITIES` sur la file secondaire, comme le relevé automatique. Elle passe après les analyses et ne les ralentit pas. L’encadré suit sa progression toutes les 3 s (barre de progression, « En attente dans la file… »), puis affiche les nouvelles entités.
- Une fois faite : « Recherche de connexions faite ». Le choix est gardé : si la transcription est corrigée ou le modèle changé, le nouveau relevé de cette vidéo se fait aussi par petits passages.
- Ce que cette recherche trouve **s'ajoute** à ce que le relevé automatique avait trouvé, sans rien retirer. Une transcription corrigée repart de zéro, comme avant.
- Les vidéos liées et le graphe sont recalculés ensuite, comme après tout relevé.

## Choix techniques

- `GET /entities/{id}` : paramètres `limit` (20 par défaut, de 1 à 100) et `offset` sur les vidéos. Réponse : `first_at`, `last_at` (dates de la première et de la dernière vidéo), `offset` et `has_more`. `videos` et `mentions` restent les totaux, toutes pages confondues.
- `GET /entities/{id}/related` (`limit` 12 par défaut, 50 au plus) : une seule requête SQL, `entities.cooccurring`. Elle compte, pour chaque autre entité non masquée, les vidéos qu'elle partage avec celle-ci.
- `POST /videos/{id}/entities/deep` :
  - refusé (409) si la vidéo n'est pas analysée, et 503 si la file d'attente est indisponible ;
  - pose `deep = true` sur l'état de la vidéo, en le créant au besoin (statut `STALE`) ;
  - met en file une tâche `ENTITIES` : une tâche déjà en attente pour la vidéo est réutilisée, et une tâche en cours n'empêche pas d'en ajouter une.
- `GET /videos/{id}/entities` renvoie aussi `deep` et la tâche `ENTITIES` active (`id`, `status`, `progress`). L'onglet s'en sert pour afficher la progression.
- `worker.extract_video_entities` lit `deep` au début de la tâche :
  - si `deep` est vrai, les blocs font `entities.DEEP_CHUNK_CHARS` caractères au lieu de `summary_chunk_chars` (12 000) ;
  - si de plus le dernier relevé est `READY` sur la même transcription (même empreinte), `entities.write(…, keep_existing=True)` ajoute les mentions sans effacer les anciennes, et un même couple (entité, moment) n'est jamais écrit deux fois.

## Mesure : quelle taille de bloc

Commande : `python -m bench.relations.evaluate deep`, lancée dans le conteneur `worker` contre l'Ollama de l'application (GPU, `qwen3:8b`), le 2026-12-11.

- **Corpus.** Pour chacun des 5 sujets de la bibliothèque d'évaluation (`backend/bench/relations/`), les 6 transcriptions sont mises bout à bout en un seul enregistrement. Il fait de 14 500 à 16 300 caractères.
- **Référence.** Ce que le relevé trouve dans chaque transcription courte lue seule, c'est-à-dire dans de petits blocs (le cache `features`). On ne note pas à la main : c'est une mesure relative.
- **Ce qu'on mesure.** La part de la référence retrouvée (rappel), seule et avec la lecture normale, puisque la recherche approfondie s'ajoute à l'existant. On mesure aussi le nombre d'appels au modèle et le temps.

| Taille de bloc | Rappel seul | Rappel avec la lecture normale | Entités (avec la lecture normale) | Appels | Temps, 5 enregistrements |
|---|---|---|---|---|---|
| 12 000 (relevé automatique) | 59 % | 59 % | 128 | 10 | 42 s |
| 6 000 | 65 % | 68 % | 158 | 15 | 49 s |
| **4 000 (retenu)** | 66 % | **77 %** | 203 | 22 | 58 s |
| 3 000 | 64 % | 74 % | 218 | 29 | 78 s |

- **4 000 caractères.** Avec ce qui était déjà relevé, on retrouve 77 % de la référence au lieu de 59 %, soit 18 points de plus, pour 38 % de temps en plus. Les blocs de 3 000 ne font pas mieux et coûtent plus : sur le cours d'histoire, un bloc a même renvoyé une liste coupée de 84 éléments (32 s au lieu de 14 s).
- **Le prix : plus de bruit.** Les entités hors référence augmentent avec les petits blocs : des noms communs classés en lieux (« saumon », « crèmes »), des « organisations » comme « réunion » ou « bénévoles ». Le relevé automatique en laisse passer aussi, mais moins. C'est pourquoi la recherche approfondie reste un choix vidéo par vidéo, et n'est pas le réglage par défaut. « Masquer » retire un nom gênant.
- **Bruit de mesure.** Le modèle ne répond pas deux fois pareil. Un premier passage, le même jour, a donné un rappel seul de 59 % à 12 000, 64 % à 6 000, 65 % à 4 000 et 64 % à 3 000 : le même ordre. Sur la cuisine, le rappel à 4 000 seul passe de 51 % à 95 % avec la lecture normale : les deux lectures trouvent des noms différents, et c'est leur somme qui compte.
- **Limite.** Ces enregistrements font 15 000 caractères, soit environ 15 minutes de parole. Une réunion de 2 h fait dix fois plus de blocs. Le temps croît dans la même proportion (22 appels pour 5 enregistrements, à peu près 2,5 s par appel sur la RTX 5080), et la tâche reste sur la file secondaire.

## Tests

`backend/tests/test_entity_page.py` couvre :
- la fiche page par page (ordre, `has_more`, dates, `limit` invalide) ;
- « Souvent citée avec » (ordre, entité masquée retirée, 404) ;
- la demande de recherche approfondie (état créé, tâche affichée, 409, 404, 503) ;
- la relecture approfondie qui ajoute à l'existant par petits blocs, puis repart de zéro sur une transcription corrigée, toujours par petits blocs.
