# Relier les contenus — lot E : les étiquettes suggérées

| | |
|---|---|
| Statut | Livré (2026-12-11) |
| Origine | Feuille de route n° 4 : phase 2 (« des étiquettes suggérées après l'analyse (« Religion », « Budget »). On les accepte d'un clic, aucune n'est posée sans accord. Ce sont les étiquettes existantes (n° 3) ») |
| Migration | 0021 : table `tag_suggestions` |
| Lots précédents | A `relier-contenus.md`, B `graphe-bibliotheque.md`, C `fiche-entite.md`, D `notes-video.md` |

L'interface parle de « tags », comme l'éditeur existant (n° 17). Ce document dit « étiquettes », comme la feuille de route. C'est la même chose.

## Ce qui change pour l'utilisateur

- **Après l'analyse**, sous les tags de la vidéo : « Tags suggérés » et jusqu'à 3 propositions en pointillés (« + Rugby », « + Budget »).
  - Un clic sur « + Rugby » pose le tag, avec les mêmes règles qu'un tag tapé à la main (40 caractères, 20 tags par vidéo).
  - La croix écarte la proposition : elle ne revient plus pour cette vidéo.
  - **Rien n'est posé sans clic.**
- **Les tags de la bibliothèque sont repris.** Les tags déjà utilisés sont montrés au modèle, et un tag proposé qui existe déjà prend son orthographe exacte. On n'obtient donc pas « Budget », « budget » et « Budgets » côte à côte.
- **« Suggérer des tags »** apparaît sur une vidéo résumée qui n'a pas de proposition en attente : une vidéo analysée avant ce lot, ou dont on a corrigé le résumé. La proposition prend une demi-seconde.
- Une régénération du résumé refait les propositions en attente. Celles qu'on a écartées et les tags déjà posés ne reviennent pas.

## Choix techniques

- `backend/app/tag_suggestions.py` :
  - `ask` fait un appel au LLM sur le dernier résumé (12 000 caractères au plus), avec une réponse JSON contrainte et une température de 0 ;
  - `clean` filtre la réponse : il retire la ponctuation et les guillemets, écarte ce qui dépasse 3 mots ou 40 caractères, ce qui contient un chiffre (une date) et les mots vagues (« Réunion », « Vidéo »…), puis élimine les doublons, sans tenir compte de la casse ni des accents ;
  - il reprend l'orthographe de la bibliothèque, laisse de côté les tags déjà posés et ceux écartés, et garde 3 propositions au plus.
- **Moment** : juste après le relevé des actions (`_actions_after_summary`, `worker.py`), donc après chaque analyse complète et chaque régénération du résumé. Comme pour les actions, un échec est consigné et ne fait jamais échouer la vidéo.
- **Table** `tag_suggestions` (`video_id`, `name`, `status`, `position`), avec un index unique sur (vidéo, nom en minuscules) :
  - « pending » : en attente ;
  - « dismissed » : écartée, gardée pour ne plus la proposer ;
  - une proposition acceptée est supprimée, puisque le tag est sur la vidéo.
- **Routes** (`backend/app/routes/tag_suggestions.py`) :
  - `GET /videos/{id}/tags/suggestions` : les propositions, avec `known` si le tag existe déjà dans la bibliothèque ;
  - `POST …/tags/suggestions/accept` et `…/dismiss` (`{name}`) : accepter passe par `set_video_tags`, la route des tags tapés à la main ;
  - `POST /videos/{id}/tags/suggest` : à la demande, synchrone. Refusée (409) sans résumé ou pendant un traitement, et 503 si le modèle ne répond pas.
- L'archive portable n'emporte pas les propositions : ce sont des suggestions, refaites à la prochaine analyse.

## Mesure

Commande : `python -m bench.relations.evaluate tags`, sur les 30 enregistrements du banc des vidéos liées (5 sujets de 6). Elle a tourné dans le conteneur `worker`, contre l'Ollama de l'application (`qwen3:8b`, RTX 5080), le 2026-12-11.

- **Entrée** : la transcription de chaque enregistrement (environ 2 500 caractères), à la place du résumé, que le banc ne produit pas.
- **Déroulé** : les vidéos sont prises dans l'ordre d'une vraie bibliothèque, les sujets mélangés, et toutes les propositions sont acceptées.
  - « à froid » : chaque vidéo est traitée seule ;
  - « avec la bibliothèque » : les tags déjà acceptés sont montrés au modèle, comme dans l'application.
- **Ce qu'on mesure** : un bon tag est partagé avec les autres vidéos du même sujet et pas avec celles d'un autre sujet.

| Version du prompt | Mode | Partage un tag avec son sujet | Partage un tag avec un autre sujet | Tags différents | Tags par vidéo | Temps par appel (médiane) |
|---|---|---|---|---|---|---|
| 1 : jusqu'à 5 thèmes | à froid | 30/30 | 13/30 | 110 | 5,0 | 0,47 s |
| 1 : jusqu'à 5 thèmes | avec la bibliothèque | 30/30 | 20/30 | 94 | 5,0 | 0,49 s |
| **2 : le domaine d'abord, 3 au plus (retenue)** | à froid | 23/30 | **4/30** | 69 | 3,0 | 0,38 s |
| **2 : le domaine d'abord, 3 au plus (retenue)** | avec la bibliothèque | 25/30 | **8/30** | 65 | 3,0 | 0,41 s |

**Version 1.** Elle reliait tout à tout. Le modèle remplissait toujours les 5 places avec des mots génériques : « Budget » pour le club de rugby, le PC portable et l'ERP ; « Planification », « Performance », « Coordination ». Montrer les tags de la bibliothèque aggravait la chose : il reprenait ces mots génériques partout (20 vidéos sur 30 reliées à un autre sujet).

**Version 2.** Le prompt demande :
- d'abord le domaine, assez large pour regrouper des contenus voisins (« Rugby », « Histoire romaine », « Informatique ») ;
- au plus 3 tags ;
- de reprendre un tag de la bibliothèque seulement s'il décrit vraiment le sujet ;
- d'éviter une liste de mots passe-partout.

Les liens entre sujets tombent à 4 sur 30 à froid, et à 8 sur 30 avec la bibliothèque. Sur le rugby, le modèle reprend encore « Gestion projet », venu de l'ERP. On perd un peu de partage à l'intérieur d'un sujet (23 à 25 vidéos sur 30 au lieu de 30), mais il s'agit de propositions : le choix reste à l'utilisateur.

**Limites constatées.**
- La casse varie (« Histoire romaine », « Histoire Romaine ») : la comparaison sans casse évite les doublons, et la première orthographe acceptée devient celle de la bibliothèque.
- Le domaine n'est pas toujours le même mot pour un même sujet : le rugby donne « Rugby », « Sport » ou « Tournoi ».

Pour ne pas retenter sans mesure : la version 1 est conservée dans ce tableau, et ses réponses dans `.bench-cache/bench/relations-tags-v1.json` (cache local, hors dépôt).

## Tests

`backend/tests/test_tag_suggestions.py` couvre :
- le filtre (ponctuation, mots vagues, dates, longueur, orthographe de la bibliothèque, exclusions) ;
- les propositions après le résumé, qui attendent un clic ;
- accepter, puis écarter sans retour ;
- les nouvelles propositions sans les tags posés ni les écartés ;
- la proposition à la demande (409, 503) ;
- l'échec sans conséquence sur la vidéo ;
- la réponse illisible ;
- la suppression avec la vidéo.
