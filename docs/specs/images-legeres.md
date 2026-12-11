# Images Docker plus légères

| | |
|---|---|
| Statut | Livré en partie (2026-12-11) : `web` divisée par 4,4 ; images légères réduites de 0,84 Go sur une copie neuve, 1,26 Go sur le poste de développement |
| Origine | Feuille de route n° 5 : phase 2, « Images Docker plus légères » |
| Migration | aucune |

## Le problème

- `web` gardait dans son image tout `node_modules` et les sources, alors que seul le serveur produit par `next build` sert.
- L'API, le scheduler, les migrations et la restauration utilisaient la même image que le worker : Whisper (faster-whisper, CTranslate2, PyAV, onnxruntime), la diarisation (sherpa-onnx) et ses modèles (160 Mo). Aucun d'eux ne s'en sert. L'API n'importait faster-whisper que pour savoir quels modèles sont déjà dans le cache (`_whisper_cached`).
- `backend/.dockerignore` n'excluait pas `bench/.cache` : sur le poste de développement, 207 Mo de voix générées par le banc partaient dans chaque image du backend.

## La correction

- **`frontend/Dockerfile`** en étapes : `deps` (`npm ci`), `dev` (pour `compose.dev.yaml`, sources montées), `build`, puis `runner`, qui ne garde que `.next/standalone`, `.next/static` et `public`, lancé par `node server.js` sous l'utilisateur `node`. `next.config.ts` passe en `output: "standalone"`. Les en-têtes, le middleware et la redirection `/api` vers l'API restent servis par ce serveur.
- **`backend/Dockerfile`** en deux cibles :
  - `app` : système (ffmpeg, client PostgreSQL, polices) et `requirements.txt`. Elle sert à l'API, au scheduler, à `migrate` et à `restore` ;
  - `worker` : la cible `app` plus `requirements-worker.txt` (faster-whisper, sherpa-onnx) et les modèles de diarisation. Elle sert au worker, au service `live` et au banc.
  
  Sans cible, Docker construit `worker`. `Dockerfile.gpu` nomme son étape `worker` : `compose.gpu.yaml` change de Dockerfile et garde la cible fixée par `compose.yaml`.
- **`requirements.txt`** perd faster-whisper et sherpa-onnx, et gagne numpy, que faster-whisper apportait jusque-là. `requirements-test.txt` reprend `requirements-worker.txt` : les tests gardent tout.
- **`ai_models.WHISPER_REPOSITORIES`** donne le dépôt de chaque modèle proposé. L'API sait ainsi ce qui est en cache sans faster-whisper. Un test vérifie que ces dépôts sont ceux de faster-whisper.
- **`bench/.cache/`** est exclu des images ; le service `bench` monte les sources.

## Mesures

Tailles (`docker image inspect`, octets non compressés).

Sur une copie neuve du dépôt (comme chez un utilisateur de l'installeur), version CPU :

| Image | Avant | Après |
|---|---|---|
| `api`, `scheduler`, `migrate` | 2,23 Go | 1,39 Go (− 0,84 Go) |
| `worker`, `live` | 2,23 Go | 2,23 Go |
| `web` | 1,43 Go | 327 Mo (÷ 4,4) |

Sur le poste de développement, avec `bench/.cache` présent et la version GPU du worker :

| Image | Avant | Après |
|---|---|---|
| `api`, `scheduler`, `migrate` | 2,65 Go | 1,39 Go (− 1,26 Go) |
| `worker`, `live` (GPU) | 6,30 Go | 5,88 Go |
| `web` | 1,43 Go | 327 Mo |

Temps de construction de `api`, `worker` et `web` (CPU, copie neuve) :

| | Avant | Après |
|---|---|---|
| Complète, sans cache | 66 s | 81 s |
| Après une ligne de code changée | 49 s | 41 s |

La construction complète prend 15 s de plus : l'image légère installe ses dépendances une fois, et le worker les reprend avant d'ajouter les siennes. Une mise à jour ordinaire (du code changé) est plus courte.

## Vérification de bout en bout

Pile GPU reconstruite et relancée :
- `/status` au vert pour tous les services ;
- un clip parlé de 12 s importé : transcrit, résumé, `report.docx` et `report.pdf` générés par l'API ;
- les pages vidéo, Modèles et Graphe s'affichent, et `/api/status` passe par le serveur `standalone` ;
- la page Modèles indique bien `large-v3-turbo` comme présent dans le cache ;
- dans l'image légère : yt-dlp, deno, numpy, docx et reportlab s'importent, `pg_dump` 17 et `ffprobe` sont là, faster-whisper est absent ;
- le scheduler démarre.

Les vidéos de test ont été supprimées.

## Ce qui reste : ffmpeg

Le critère « images légères réduites d'au moins 1 Go » n'est tenu que sur le poste de développement. Sur une copie neuve, il manque 0,16 Go.

Le paquet `ffmpeg` de Debian pèse environ 490 Mo avec ses dépendances, dont un environnement graphique inutile ici : `libllvm19` (124 Mo), `mesa-libgallium` (41 Mo), `libz3` (27 Mo), `libflite` (27 Mo), perl. Debian ne propose pas de variante sans affichage. Les retirer après coup casserait le chargement de `libavfilter`.

Une construction statique de ffmpeg (environ 80 à 130 Mo) tiendrait le critère, mais elle ajoute une source externe à l'image, qui décode chaque fichier importé. Piste écartée le 2026-12-11 : 160 Mo ne justifient pas ce risque. À reprendre si Debian propose un ffmpeg sans affichage.

## Tests

`backend/tests/test_images.py` :
- les dépôts de `WHISPER_REPOSITORIES` sont ceux de faster-whisper ;
- l'API, le scheduler, les migrations, la restauration, l'archive portable et le dossier surveillé se chargent sans importer faster-whisper, CTranslate2, sherpa-onnx, onnxruntime ni PyAV ;
- `requirements.txt` ne contient ni faster-whisper ni sherpa-onnx.
