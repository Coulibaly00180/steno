# Whisper chargé sans appel réseau

| | |
|---|---|
| Statut | Livré (2026-12-11) |
| Origine | Revue technique de l'existant du 2026-12-11 (pistes d'amélioration avant la feuille de route n° 5) : point 1, « Whisper contacte Hugging Face à chaque transcription », et le défaut d'affichage du processeur |
| Migration | aucune |

## Le problème

- Chargé par son nom (`WhisperModel("large-v3-turbo")`), faster-whisper appelle `snapshot_download` sans `local_files_only`. Il interroge donc Hugging Face à chaque chargement pour connaître la dernière révision, même quand le modèle est déjà dans le cache.
- Le worker charge Whisper à chaque tâche, car RQ lance chaque tâche dans un processus neuf. Chaque transcription faisait donc une requête vers huggingface.co, contraire à la règle « tout reste sur cet ordinateur », et attendait sa réponse.
- `/models` affichait le processeur de l'API (`cpu`, sa valeur par défaut) quand le service `live` ne tournait pas, alors que le worker transcrit sur la carte. L'assistant de premier lancement disait donc à tort « transcription sur le processeur ».

## La correction

- `backend/app/whisper_models.py` cherche le modèle dans le cache local (`local_files_only=True`). Il ne le télécharge que s'il manque, donc une seule fois, au premier usage. Un dossier local est utilisé tel quel.
- Le worker (`get_whisper_model`), l'aperçu en direct et le test de vitesse de la page Modèles (`live.py`) passent tous par lui.
- `compose.gpu.yaml` donne à l'API le même `WHISPER_DEVICE` et le même `WHISPER_COMPUTE_TYPE` que le worker.

## Mesure

Carte RTX 5080, `large-v3-turbo` en float16, dans le conteneur du worker.

| | Avant | Après |
|---|---|---|
| Chargement du modèle (2 essais) | 21,5 s et 9,3 s | 2,3 s et 3,1 s |
| Étape « Transcription » d'un clip de 17 s, de bout en bout | 18 à 30 s (8 traitements de 19 s à 2 min, avant correction) | 4,7 et 6,7 s (2 traitements, carte déjà chaude) |
| Traitement complet d'un clip court | 32 à 49 s | 13 et 14 s |

- Le premier traitement après un redémarrage du worker reste lent : 18 s de transcription et 79 s de résumé des blocs. Le modèle est alors relu depuis le disque (1,6 Go, 5,4 s mesurées), CUDA s'initialise, et Ollama recharge qwen3. C'est la suite de la revue (point 2 : le coût fixe de chaque traitement). Rien n'y est changé ici.
- Les traitements longs gagnent les mêmes secondes, ce qui compte peu sur une vidéo de 6 h. Le gain sert surtout les imports courts : extension, dossier surveillé, enregistrements.

## Tests

`backend/tests/test_whisper_models.py` vérifie trois cas :
- un modèle en cache est chargé sans recherche en ligne ;
- un modèle absent est téléchargé une seule fois ;
- un dossier local est pris tel quel.
