# Le coût fixe de chaque traitement

| | |
|---|---|
| Statut | Livré (2026-12-11) |
| Origine | Feuille de route n° 5 : phase 1, « Le coût fixe de chaque traitement » |
| Migration | aucune |

## Le problème

Le premier import après une pause était bien plus lent que les suivants, alors que le média était le même.

Mesures avant la correction, sur un clip français de 17 s (espeak-ng), GPU RTX 5080, après redémarrage du worker et déchargement des modèles d'Ollama :

| Passage | Total | Transcription | Résumé des blocs | Indexation |
|---|---|---|---|---|
| À froid (1) | 49 s | 18,3 s | 16,7 s | 6,5 s |
| À chaud (1) | 16 s | 8,7 s | 1,9 s | 0,06 s |
| À froid (2) | 21 s | 4,9 s | 7,9 s | 2,8 s |
| À chaud (2) | 11 s | 3,5 s | 1,8 s | 0,05 s |

Un premier passage, juste après la reconstruction de l'image, avait même pris 113 s, dont 79 s de résumé des blocs. Ce cas n'a pas été reproduit : les journaux du worker d'alors étaient perdus.

## Ce qui coûte, mesuré séparément

- **Whisper** dans le worker : 1,3 à 3,2 s de chargement, plus 0,6 à 3,8 s pour la première passe (initialisation CUDA). Les passes suivantes prennent 0,1 s. Ce coût est payé à chaque tâche, chaud ou froid, car RQ lance chaque tâche dans un processus neuf.
- **Ollama** : il décharge un modèle après 5 minutes d'inactivité. Le recharger coûte 2,4 à 5,2 s pour qwen3 (fenêtre de 32 768 jetons) et 1,3 à 2,8 s pour bge-m3. Le premier résumé de bloc et l'indexation attendaient ce chargement.

L'écart entre froid et chaud vient donc surtout d'Ollama, pas de Whisper.

## La correction

- `backend/app/warmup.py` : quand la transcription d'un média court commence, un fil d'exécution envoie à Ollama deux requêtes vides.
  - `/api/chat` sans message, avec le modèle choisi et la même `num_ctx` que les vraies requêtes : une autre fenêtre ferait recharger le modèle.
  - `/api/embed` avec une liste vide, pour bge-m3.
- Ollama charge alors les deux modèles sans rien générer, pendant que Whisper travaille. Une erreur n'est qu'enregistrée dans le journal : la vraie requête chargera le modèle de toute façon.
- **Seulement pour les médias de 15 min au plus** (`WARMUP_MAX_MEDIA_SECONDS`). La carte porte alors Whisper, qwen3 et bge-m3 ensemble pendant quelques minutes, comme pour un import arrivé moins de 5 min après un autre. Un média plus long garde l'ordre actuel : Whisper libéré, puis le LLM. Ce chemin n'a pas changé (test `test_a_long_media_keeps_the_order_whisper_then_the_llm`).

## Mesures après

Même clip de 17 s, mêmes conditions (worker redémarré, modèles d'Ollama arrêtés) :

| Passage | Total | Transcription | Résumé des blocs | Indexation |
|---|---|---|---|---|
| À froid (1) | 13 s | 5,2 s | 2,2 s | 0,48 s |
| À chaud | 11 s | 3,8 s | 2,1 s | 0,08 s |
| À froid (2) | 10 s | 2,6 s | 2,3 s | 0,24 s |

Critère de sortie tenu : le premier traitement après un redémarrage ne dépasse pas deux fois un traitement à chaud (13 s contre 11 s).

Clip de 10 min (le même texte répété) :

| Passage | Total | Transcription | Résumé des blocs |
|---|---|---|---|
| À froid | 22 s | 13,1 s | 3,6 s |
| À chaud | 24 s | 14,2 s | 3,2 s |

La mémoire vidéo a culminé à 14,5 Go sur 16,3 Go, avec Whisper, qwen3 et bge-m3 chargés ensemble.

**Vidéo de 3 h** : non rejouée. Au-delà de 15 min, le traitement suit exactement le chemin d'avant, sans préchargement. Le risque connu (Whisper gardé pendant le résumé, 58 min au lieu de 2 pour les blocs) ne peut donc pas réapparaître par ce changement.

## Pistes écartées

- **`keep_alive` d'Ollama allongé** (ou infini) : la carte garderait qwen3 (10 Go) même quand Sténo ne sert pas, et une longue vidéo devrait encore le décharger avant Whisper. Le préchargement donne le même gain pour un import court, sans occuper la carte au repos.
- **Garder Whisper chargé entre deux tâches** (worker sans fork, ou service dédié) : le gain mesuré à chaud n'est que de 2 à 4 s par tâche. Il faudrait aussi le libérer avant le LLM pour les longues vidéos, ce qui annule le gain là où il compterait.
- **Préchauffer au démarrage du worker** : une pause de plus de 5 min suffit à décharger Ollama. Le préchargement au début de chaque transcription couvre ce cas, et le redémarrage aussi.

## Tests

- `backend/tests/test_warmup.py` : la requête du LLM garde la `num_ctx` réelle ; seuls les médias de 15 min au plus sont préchargés ; un échec n'arrête pas la seconde requête.
- `backend/tests/test_worker.py` : le pipeline précharge un média court, pas un média de 3 h.
- `backend/tests/conftest.py` (`no_ollama_warm_up`) : aucun test n'appelle Ollama.
