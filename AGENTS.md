# AGENTS.md — Sténo

Application 100 % locale : import de vidéos ou d'audio (≤ 6 h), transcription (faster-whisper), traduction et résumé (Ollama, `qwen3:8b`), chat sur la vidéo. Backend FastAPI + SQLAlchemy + PostgreSQL + Redis/RQ (`backend/`), frontend Next.js 15 / React 19 (`frontend/`), tout orchestré par Docker Compose.

## Règle : tout se lance dans Docker

**Les tests et le projet se lancent dans Docker, jamais dans un environnement Python ou Node local.** Les images fixent les versions (Python 3.12, Node 22, ffmpeg, PostgreSQL 17) : une exécution locale donne de faux résultats. Par exemple, un npm 11 local a signalé à tort un `package-lock.json` désynchronisé, et Windows convertit les `\n` en `\r\n`.

`make` n'est pas installé sur le poste de développement (Windows) : utiliser directement les commandes `docker compose` ci-dessous. Les cibles du `Makefile` restent valables là où `make` existe.

### Tests (pile isolée `compose.test.yaml`)

```sh
docker compose -f compose.test.yaml run --rm backend-tests    # pyflakes + pytest, avec PostgreSQL et Redis de test
docker compose -f compose.test.yaml run --rm frontend-tests   # npm ci + tsc --noEmit + next build
docker compose -f compose.test.yaml run --rm bench            # banc « voix » : qui parle, mots retrouvés (backend/bench/README.md)
docker compose -f compose.test.yaml down -v                   # nettoyage
```

- La pile de test a son propre nom de projet (`video-ai-test`), sa propre base PostgreSQL en mémoire et son propre Redis. Les tests d'intégration **suppriment le schéma `public`** : ne jamais les pointer vers la base de l'application.
- Le code est monté en volume : aucune reconstruction n'est nécessaire entre deux lancements, sauf si `requirements*.txt` ou `Dockerfile.test` changent (`… build backend-tests`).
- Un changement n'est terminé que si les deux commandes passent.

### Application

**Le poste de développement a un GPU NVIDIA (RTX 5080, 16 Go) accessible depuis Docker : lancer la stack avec la surcouche GPU.** Whisper (CUDA float16) et Ollama tournent alors sur la carte. La commande sans surcouche (CPU) ne sert qu'à reproduire l'environnement d'un utilisateur sans GPU.

```sh
docker compose -f compose.yaml -f compose.gpu.yaml up -d --build # par défaut ici : GPU NVIDIA — http://127.0.0.1:3000 (API : 8000)
docker compose up -d --build            # CPU seul
docker compose -f compose.yaml -f compose.dev.yaml up --build   # rechargement à chaud (CPU)
docker compose --profile tools run --rm model-pull              # télécharge le LLM et le modèle d'embeddings (bge-m3)
docker compose logs -f api worker web
curl -s http://127.0.0.1:8000/status    # état par service (base, Redis, worker, Ollama, modèle)
```

Le service `migrate` applique les migrations Alembic avant le démarrage de l'API et du worker, qui refusent de démarrer sur un schéma en retard.

PostgreSQL tourne sur une image locale (`postgres/Dockerfile`) : `postgres:17-alpine` + pgvector. Ne pas la remplacer par une image Debian (`pgvector/pgvector`) : le volume existant a été créé sous Alpine, et changer de libc corromprait les index de texte.

Un seul worker par défaut : avec une seule carte graphique, deux workers n'apportaient aucun gain mesuré (`docs/specs/performance-workers.md`). `WORKER_REPLICAS=2` reste sûr (transcriptions à tour de rôle, `app/gpu_slot.py` ; tâches orphelines, `app/recovery.py`) ; `docker compose exec worker …` vise alors le premier, `--index 2` le second.

Vérifier que le GPU est bien utilisé : `docker compose exec worker python -c "import ctranslate2; print(ctranslate2.get_cuda_device_count())"` (doit afficher 1) et `docker compose logs ollama | grep "inference compute"` (doit citer la carte NVIDIA).

### Données de l'utilisateur

- `./data` (vidéos, audio, exports) et le volume `postgres_data` contiennent les **vraies données de l'utilisateur**.
- **Sauvegarder avant toute migration ou manipulation de la base** :
  `docker compose exec -T postgres pg_dump -U videoai -Fc videoai > data/backups/videoai-<date>.dump`
- Pour une vérification de bout en bout, créer des médias de test (conteneur jetable avec ffmpeg ou espeak-ng), les importer par l'API, puis **les supprimer** (`DELETE /videos/{id}`). Ne pas modifier les vidéos existantes de l'utilisateur sans son accord.
- Ne jamais lancer `make reset` ni `docker compose down -v` sur la pile de l'application.
- Ne jamais lancer le service `restore` sur la pile de l'application sans l'accord de l'utilisateur : il remplace la base. Les sauvegardes automatiques (`data/backups/steno-*-auto.dump`) et les fichiers de `data/inbox` sont aussi des données de l'utilisateur.

## Migrations

- Schéma géré par Alembic (`backend/migrations/versions/`), guide dans `docs/migrations.md`.
- Nouvelle migration : `docker compose -f compose.yaml -f compose.dev.yaml run --rm migrate alembic revision --autogenerate -m "…"`, puis relire le fichier.
- Conventions : `upgrade()` et `downgrade()` réels ; nouvelles colonnes `nullable` ou avec `server_default` ; contraintes nommées ; aucun import de `app.models` dans une migration.
- `tests/test_migrations.py::test_upgrade_head_matches_models` échoue si un modèle change sans migration.
- Un module qui ouvre sa propre session (`from ..db import SessionLocal`), comme ceux de `app/routes/`, doit figurer dans les fixtures des tests qui remplacent la base (`MODULES` de `tests/test_phase7.py`).

## Repères du code

| Sujet | Fichier |
|---|---|
| API | `backend/app/main.py` (application, `AccessGuard`, `/health`, `/ready`, `/status`) ; toutes les routes dans `backend/app/routes/`, un routeur par domaine, inclus à la fin de `main.py` ; outils partagés des routes dans `routes/common.py` (voir « Routes de l'API par domaine ») |
| Pipeline (FULL) et régénération (SUMMARY) | `backend/app/worker.py` (`run_pipeline`, `run_summary`) |
| Prompts LLM | `backend/app/llm.py` |
| Règles métier (longueur, vocabulaire, langues) | `backend/app/analysis_options.py`, en miroir dans `frontend/lib/analysis.ts` : **garder les deux synchronisés** |
| Exports (fichiers) ; comptes-rendus DOCX/PDF générés à la demande | `backend/app/exports.py` ; `backend/app/reports.py` |
| Intervenants : diarisation (Nemotron 3 Diarization par défaut, sherpa-onnx en repli au-delà de 8 voix ; modèles intégrés à l'image par `backend/scripts/fetch_diarization_models.py`, licence dans `backend/models/nemotron/`), libellés dans la transcription | `backend/app/nemotron.py`, `backend/app/diarization.py` (`engine_for`), `backend/app/speakers.py`, `diarize_video` et `run_diarize` (`worker.py`) ; banc `backend/bench/` (`--engine`) |
| État du système | `backend/app/status.py` (`/status` ; `/ready` reste le healthcheck Docker) |
| File d'attente, estimations, annulation | `backend/app/queue_info.py`, `POST /jobs/{id}/cancel` (`routes/videos.py`), `JobCancelled` (`worker.py`) |
| Recherche sémantique : passages, embeddings, indexation, questions sur plusieurs vidéos | `backend/app/retrieval.py`, `index_video` et `run_index` (`worker.py`, file secondaire `video-ai-index`), `/library/chat/stream` (`routes/library_chat.py`), page `frontend/app/ask/` |
| Conversations enregistrées (`/library/conversations`), réponses interrompues conservées (`keep()` dans les flux SSE de `routes/chat.py` et `routes/library_chat.py`) | `routes/library_chat.py` ; tables `library_conversations` et `library_messages` |
| Bibliothèque (recherche plein texte PostgreSQL, filtres, tags) | `list_videos` et tags dans `routes/library.py` ; colonne `search_vector` créée par la migration 0005 uniquement (voir `app.schema.MIGRATION_ONLY_OBJECTS`) |
| Page vidéo | `frontend/app/videos/[id]/page.tsx` et `frontend/components/` |
| Glossaire qui apprend (corrections → suggestions) | `backend/app/learning.py`, `/glossary/suggestions` (`routes/glossary.py`) |
| Espace disque, règle des médias à l'import (`source_policy`), job `COMPACT` | `backend/app/storage.py`, `run_compact` et `_apply_source_policy` (`worker.py`) |
| Service `scheduler` : dossier surveillé `data/inbox` et sauvegardes planifiées | `backend/app/scheduler.py`, `watch_folder.py`, `backups.py` ; import partagé avec le formulaire : `import_settings` et `create_import` (`routes/imports.py`) |
| Restauration (service outil `restore`), archive portable de la bibliothèque | `backend/app/backups.py`, `backend/app/portable.py`, guide `docs/sauvegardes.md` |
| Mots douteux (probabilité par mot, `transcript_segments.doubts`) | `doubtful_words` (`backend/app/transcription.py`), `frontend/components/TranscriptSearch.tsx` |
| Résumé vérifiable (source de chaque ligne, « à vérifier ») | `backend/app/verification.py`, `/videos/{id}/summaries/{sid}/sources` (`routes/actions.py`), `SummaryPanel.tsx` |
| Actions et décisions (extraction après le résumé, dates calculées par le code, CSV / .ics) | `backend/app/actions.py`, `_actions_after_summary` (`worker.py`), routes `/actions` (`routes/actions.py`), `ActionsPanel.tsx`, page `frontend/app/actions/` |
| Note Obsidian, archive Obsidian de la bibliothèque, brouillon d'e-mail | `backend/app/notes.py`, `/videos/{id}/note.md`, `/videos/{id}/email.eml`, `/library/export/obsidian.zip` (`routes/actions.py`) |
| Suivi de qualité : corpus de référence rejoué (déclenché si prompts ou modèles changent), scores comparés sur les seuls sujets dits ; perte des sujets étage par étage ; « Déroulé » des contenus longs | `backend/app/quality.py`, `worker.compose_summary` (le calcul du résumé sans écriture, partagé avec les analyses), `/quality` (`routes/quality.py`), `QualityPanel.tsx`, `backend/scripts/summary_stages.py` ; `OUTLINE_SECTION` (`llm.py`) ; `docs/specs/qualite-resumes.md` |
| Séries de réunions : suggestions par titre, actions ouvertes, « depuis la dernière réunion » | `backend/app/series.py`, routes `/series` et `/videos/{id}/series` (`routes/series.py`), `SeriesPanel.tsx`, pages `frontend/app/series/` |
| Extraits vidéo (tâche `CLIP`, sous-titres incrustés ou en piste) | `backend/app/clips.py`, `run_clip` (`worker.py`), routes `/videos/{id}/clips` et `/clips` (`routes/clips.py`), `ClipsPanel.tsx` |
| Accès depuis le réseau : mot de passe, sessions, proxy HTTPS (service `https`, profil `reseau`) | `backend/app/auth.py`, `AccessGuard` (`main.py`), `caddy/Caddyfile`, `AccessPanel.tsx`, page `frontend/app/login/`, guide `docs/acces-reseau.md` |
| Installation Windows (lanceur) et assistant de premier lancement | `windows/steno.ps1`, `Installer Steno.cmd`, page `frontend/app/bienvenue/`, guide `docs/installation-windows.md` |
| Workers en parallèle : une transcription à la fois (verrou Redis), tâches orphelines d'un worker arrêté, estimations de file sur N workers | `backend/app/gpu_slot.py`, `backend/app/recovery.py` (appelé au démarrage des workers et chaque minute par le `scheduler`), `queue_snapshot` (`queue_info.py`) |
| Temps par étape de chaque traitement (`/performance`, page Modèles) | `backend/app/stage_times.py`, colonnes `processing_jobs.stage_times` et `job_durations.stages` |
| Bibliothèque et actions page par page (`X-Total-Count`, `total`) ; mesure à grande échelle | `list_videos` (`routes/library.py`), `/actions` (`routes/actions.py`), `frontend/lib/library.ts` ; `backend/scripts/bench_library.py` (pile de test uniquement) |
| Catalogue des modèles Ollama (lu sur ollama.com toutes les 6 h, variantes et mémoire vidéo estimée, vérification dans le registre avant téléchargement) ; transcription par lots mesurée et écartée | `backend/app/ollama_catalog.py`, `/models/catalog` (`routes/ai_models.py`), `frontend/components/OllamaCatalog.tsx` ; `docs/specs/transcription-et-catalogue.md` |
| Transcription propre : sans reprise du texte précédent, vocabulaire en prompt et en `hotwords`, filtre des boucles et des phrases inventées (`TRANSCRIPTION_VERSION`) | `transcribe_windows`, `is_invented`, `collapse_loops` (`backend/app/transcription.py`), `whisper_hotwords` (`analysis_options.py`) ; `docs/specs/transcription-propre.md` |
| Banc « voix » : réunions françaises générées (Piper) et AMI, erreur de personne, voix trouvées, mots, seuils en intégration continue | `backend/bench/` (`run.py`, `generate.py`, `thresholds.json`), service `bench` de `compose.test.yaml` ; `docs/specs/banc-voix.md` |
| Deux pistes à l'enregistrement (micro à gauche, onglet à droite) ou pistes séparées à l'import (`sides:<vous>;<autres>`) : écho retiré par le niveau puis par le texte, chaque côté transcrit à part, « Vous » et « Participants », aperçu en direct par côté, niveau par côté | `backend/app/sides.py` (`parse_layout`), `apply_sides` (`speakers.py`), `run_pipeline` et `_diarize_sides` (`worker.py`), `SideMeter` (`live.py`), champ `sides` de `POST /videos`, `frontend/lib/recorder.ts` ; colonnes `videos.audio_layout`, `transcript_segments.side`, `speakers.side`, `live_segments.side` ; `docs/specs/deux-pistes.md` |
| Chapitres : nombre selon la durée (un toutes les 5 min, jusqu'à 10 pour une vidéo courte, 2 à 30), fusion des plus rapprochés | `chapter_limit`, `keep_main_chapters` (`backend/app/worker.py`) ; `docs/specs/chapitres.md` |
| Réglages modifiés depuis l'interface | `backend/app/app_settings.py` (table `app_settings`) |
| Enregistrement depuis le navigateur (morceaux envoyés au fil de l'eau, `/recordings`) | `/recordings` dans `routes/recordings.py`, `frontend/app/record/`, `frontend/lib/recorder.ts` |
| Service `live` : transcription en direct d'un enregistrement (aperçu, petit modèle) | `backend/app/live.py` (`LiveDecoder`, `LiveTranscriber`), table `live_segments` |
| Import d'un lien (fichier, flux RSS, plateformes vidéo via yt-dlp si l'option est activée ; étape « Téléchargement » du worker, adresses privées refusées) | `backend/app/url_import.py`, `download_source` (`worker.py`), `frontend/components/LinkImport.tsx`, `UrlImportPanel.tsx` |
| Personnes, organisations, lieux, dates : extraction (tâche de fond `ENTITIES`), fiches, fusion | `backend/app/entities.py`, `llm.extract_entities`, `run_entities` (`worker.py`), `/entities` (`routes/entities.py`), pages `frontend/app/entities/` |
| Recherche hybride de la bibliothèque (mots + sens, RRF, seuil `SEMANTIC_MAX_DISTANCE`) et collections | `list_videos` et `/library/searches` (`routes/library.py`) |
| Pouces sur les réponses, export Markdown, recherche et renommage des conversations | `routes/chat.py` et `routes/library_chat.py` (colonnes `feedback`), `frontend/components/AnswerFeedback.tsx` |
| « Envoyer à Sténo » : jetons d'accès (`Authorization: Bearer`, SHA-256 seul en base, vérifiés à chaque requête, portée « import » ou « full », sans droit sur les jetons ni le mot de passe, révoqués au changement de mot de passe), extension Chrome/Edge/Firefox, favori, partage Android (application installable) ; noms d'hôte publics refusés (DNS rebinding) et cadres interdits | `backend/app/auth.py` (`decide`, `IMPORT_ROUTES`, `check_access_token`, `host_allowed`, en miroir dans `frontend/lib/hosts.ts`), `AccessGuard` (`main.py`), `frontend/middleware.ts`, `headers()` de `next.config.ts`, `/access/tokens` (`routes/access.py`), table `access_tokens` ; `extension/` (toute requête par `stenoFetch` de `lib.js`, tests `extension/tests/` lancés par `frontend-tests`) ; `frontend/app/envoyer/`, `frontend/app/manifest.ts`, `AccessTokens.tsx`, `SendToStenoPanel.tsx` ; `docs/specs/envoyer-a-steno.md` |
| Vidéos liées (score : entités rares partagées, centroïde des passages, même série ; tâche `RELATE`, rattrapage par `relations.VERSION`), onglet « Connexions », entités cliquables dans le résumé et la transcription | `backend/app/relations.py`, `refresh_relations` et `run_relate` (`worker.py`), `/videos/{id}/related` (`routes/entities.py`), `centroid` (`retrieval.py`), tables `video_links` et `video_relation_states` ; `RelatedVideos.tsx`, `ConnectionsPanel.tsx`, `EntityText.tsx`, `frontend/lib/entityLinks.ts` ; évaluation sur 30 enregistrements et calibrage des poids : `backend/bench/relations/` (`evaluate.py` : `generate`, `features`, `score`, `grid`) ; `docs/specs/relier-contenus.md` |
| Graphe de la bibliothèque (liens non orientés, 5 meilleurs par vidéo, limite de 1 000 vidéos, profondeur autour d'une vidéo ; sigma.js 4 en WebGL, ForceAtlas2 dans un web worker, couleurs lues dans le thème) | `/library/graph` (`backend/app/routes/graph.py`), `graph_edges` et `select_graph` (`relations.py`) ; page `frontend/app/graph/`, `frontend/components/LibraryGraph.tsx` ; mesure à 1 000 vidéos : `backend/scripts/bench_library.py` ; `docs/specs/graphe-bibliotheque.md` |
| Fiche d'entité complète (page par page, période, « Souvent citée avec ») et « Chercher plus de connexions » (relevé par petits blocs à la demande, ajouté à l'existant, gardé pour les relevés suivants) | `get_entity`, `/entities/{id}/related`, `/videos/{id}/entities/deep` (`routes/entities.py`), `cooccurring`, `DEEP_CHUNK_CHARS`, `write(keep_existing=)` (`backend/app/entities.py`), `extract_video_entities` (`worker.py`), colonne `video_entity_states.deep` ; page `frontend/app/entities/[id]/`, `ConnectionsPanel.tsx` ; mesure : `python -m bench.relations.evaluate deep` ; `docs/specs/fiche-entite.md` |
| Notes de la vidéo (Markdown, cases à cocher, « Ajouter à la note » depuis le chat, enregistrement refusé si la note a changé entre-temps ; dans l'export Obsidian et l'archive portable) | `backend/app/routes/video_notes.py`, table `video_notes`, `video_note` (`notes.py`), `video_document` et `_insert_video` (`portable.py`) ; `NotesPanel.tsx`, `AddToNote` (`VideoChat.tsx`) ; `docs/specs/notes-video.md` |
| Quiz d'une vidéo (tâche `QUIZ` à la demande : passages répartis, questions avec la phrase citée retrouvée dans la transcription, seconde lecture à l'aveugle puis justifiée ; « Signaler ») | `backend/app/quiz.py`, `write_video_quiz` et `run_quiz` (`worker.py`), `backend/app/routes/quiz.py`, table `quiz_questions` ; `QuizPanel.tsx` ; mesure : `python -m bench.quiz` ; `docs/specs/quiz.md` |
| Révision espacée des questions de quiz (paliers fixes de 1 à 90 jours, réponse comptée seulement si la question est due, « aujourd'hui » selon la fin de journée envoyée par le navigateur) ; page « Réviser » | `backend/app/review.py`, `/videos/{id}/quiz/{qid}/answer` et `/review` (`backend/app/routes/quiz.py`), colonnes `reviews`, `streak`, `lapses`, `due_at` de `quiz_questions` ; `frontend/lib/quiz.ts` (miroir des paliers), `QuizCard.tsx` (une question, partagée avec l'onglet Quiz), page `frontend/app/review/` ; `docs/specs/revision-espacee.md` |
| Export des questions de quiz vers Anki (fichier texte à en-têtes : paquet par vidéo, identifiant en dernière colonne pour réimporter sans doublon, pas de `#columns:`) | `backend/app/anki.py`, `/quiz/anki.txt` (`backend/app/routes/quiz.py`), boutons « Anki .txt » de `QuizPanel.tsx` et `frontend/app/review/` ; `docs/specs/export-anki.md` |
| Vue « Lecture » de la transcription (lignes regroupées en paragraphes par intervenant, silence et longueur ; temps de lecture ; paragraphes mémorisés pour ne pas redessiner 6 h à chaque mise à jour de la lecture) | `frontend/lib/paragraphs.ts` (tests `frontend/tests/paragraphs.test.mjs`), `ReadingParagraph` et `lineContent` (`frontend/components/TranscriptSearch.tsx`), choix « Lignes / Paragraphes » (`frontend/app/videos/[id]/page.tsx`) ; `docs/specs/vue-lecture.md` |
| Sommaire du résumé (rubriques Markdown d'un seul niveau, à partir de trois ; saut dans le cadre du résumé, pas dans la page) | `frontend/lib/outline.ts` (tests `frontend/tests/outline.test.mjs`), `nav.summary-outline` et `data-summary-line` (`frontend/components/SummaryPanel.tsx`) ; `docs/specs/sommaire-resume.md` |
| Chat : passages cités sous chaque réponse (sans doublon, voisins réunis), « Régénérer » la dernière réponse (remplacée une fois la nouvelle commencée, `REGENERATE_TEMPERATURE`), portée « @ » du chat de bibliothèque (vidéos, tags, séries, personnes, réunis) | `frontend/lib/citations.ts` et `frontend/lib/mentions.ts` (tests `frontend/tests/citations.test.mjs`, `mentions.test.mjs`), `CitedPassages.tsx`, `MentionTextarea.tsx`, `VideoChat.tsx`, page `frontend/app/ask/` ; routes `/videos/{id}/chat/messages/{mid}/regenerate` et `/library/messages/{mid}/regenerate`, `_stream_video_exchange` et `_stream_library_exchange`, filtre `series_id` de `list_videos` (`routes/chat.py`, `routes/library_chat.py`, `routes/library.py`) ; `backend/tests/test_regenerate.py` ; `docs/specs/chat-lire-mieux.md` |
| Banc « réfléchir » : 28 questions sur `reunion-fr`, `clip-fr` et une réunion fictive (calculs, dates, décision corrigée, information absente), justesse et délai avec et sans la réflexion de qwen3 ; piste écartée, `think: False` conservé | `backend/bench/think.py` (`docker compose exec -T api python -m bench.think`) ; `docs/specs/mode-reflechir.md` |
| Recherche rapide (Ctrl+K ou « Rechercher » dans la barre latérale : vidéos par titre, personnes, passages ; recherche par mots affichée d'abord, puis l'hybride) | `frontend/lib/quickSearch.ts` (tests `frontend/tests/quickSearch.test.mjs`), `frontend/components/QuickSearch.tsx` (monté dans `AppShell.tsx`) ; routes existantes `/videos?q=` et `/entities?kind=person&q=` ; `docs/specs/recherche-rapide.md` |
| Premiers pas de l'accueil (importer, demander, renommer un intervenant, réviser ; cochés d'après la bibliothèque, masquables, réglage `first_steps`) ; l'assistant `/bienvenue` reste pour l'installation | `/settings/first-steps` (`backend/app/routes/access.py`), `FirstStepsSettings` (`schemas.py`, `app_settings.py`) ; `frontend/lib/firstSteps.ts` (tests `frontend/tests/firstSteps.test.mjs`), `frontend/components/FirstSteps.tsx` (accueil `frontend/app/page.tsx`) ; `backend/tests/test_first_steps.py` ; `docs/specs/premiers-pas.md` |
| Chargement de Whisper sans appel réseau : cache local d'abord, téléchargement seulement s'il manque (worker, aperçu en direct, test de vitesse) ; toujours passer par `load_whisper` | `backend/app/whisper_models.py` (tests `backend/tests/test_whisper_models.py`) ; `docs/specs/whisper-local.md` |
| Coût fixe d'un traitement : qwen3 et bge-m3 préchargés dans Ollama pendant la transcription d'un média de 15 min au plus (requêtes vides, même `num_ctx`) | `backend/app/warmup.py`, appel dans `run_pipeline` (`worker.py`), fixture `no_ollama_warm_up` (`backend/tests/conftest.py`) ; `docs/specs/cout-fixe.md` |
| Images Docker : cible `app` (API, scheduler, migrate, restore : sans Whisper ni diarisation) et cible `worker` (worker, live, banc) ; `web` en sortie `standalone` (cible `dev` pour `compose.dev.yaml`) ; dépôts des modèles Whisper connus sans faster-whisper | `backend/Dockerfile`, `backend/Dockerfile.gpu` (étape `worker`), `backend/requirements-worker.txt`, `frontend/Dockerfile`, `WHISPER_REPOSITORIES` (`ai_models.py`) ; tests `backend/tests/test_images.py` ; `docs/specs/images-legeres.md` |
| Routes de l'API par domaine (`main.py` découpé, schéma OpenAPI inchangé) : bibliothèque et tags (`library`), import de fichiers et de liens (`imports`), enregistrement (`recordings`), vidéo, tâches, médias, résumés, transcription, intervenants, exports (`videos`), chat d'une vidéo (`chat`), chat de bibliothèque et conversations (`library_chat`), modèles de résumé (`templates`), glossaire (`glossary`), entités et vidéos liées (`entities`), espace disque (`storage`), dossier surveillé (`watch_folder`), sauvegardes et archive (`backups`), modèles d'IA (`ai_models`) ; constantes et outils partagés (`_video_or_404`, `_refuse_if_busy`, `_sse`, `main_queue`…) | `backend/app/routes/` (`common.py` n'est pas un routeur) ; dans les tests, remplacer un nom de l'API par `patch_api` (`backend/tests/api_patch.py`), la base par `MODULES` de `tests/test_phase7.py` (tout module de l'API qui a `SessionLocal`) ; `docs/specs/decouper-main.md` |
| Tests rapides : Ollama injoignable sans attente (`unreachable_ollama`), schéma SQLite construit une fois puis copié (`create_schema` : l'utiliser au lieu de `Base.metadata.create_all` dans une fixture), attente du décodeur avant la première passe du direct (`decoded`) | `backend/tests/conftest.py`, `backend/tests/sqlite_schema.py` (tests `test_sqlite_schema.py`), `decoded` (`backend/tests/test_phase8.py`) ; `docs/specs/tests-rapides.md` |
| Tags suggérés après le résumé (3 au plus, le domaine d'abord, orthographe de la bibliothèque reprise ; acceptés ou écartés d'un clic, jamais posés seuls) | `backend/app/tag_suggestions.py`, `suggest_video_tags` et `_actions_after_summary` (`worker.py`), `backend/app/routes/tag_suggestions.py`, table `tag_suggestions` ; `TagSuggestions.tsx` ; mesure : `python -m bench.relations.evaluate tags` ; `docs/specs/etiquettes-suggerees.md` |
| Modèles utilisés (LLM, Whisper) choisis dans l'interface, tests de vitesse, VRAM | `backend/app/ai_models.py` (toujours passer par `llm_model()` / `whisper_model()`), `/models` (`routes/ai_models.py`), `gpu_state` et `serve_benchmark` (`live.py`), page `frontend/app/models/` |

Spécifications et choix : `docs/specs/`.

## Conventions

- Interface, messages d'erreur et documentation en français ; code et commentaires en anglais.
- Toute modification de comportement s'accompagne de tests.
- Les vidéos longues (6 h) sont le cas nominal : ne pas charger de fichier entier en mémoire, ne pas re-rendre la transcription complète à chaque mise à jour de lecture.

## Pièges de l'environnement (Windows + Git Bash)

- Dans `bash`, un heredoc ou un `sed` réécrit les `\n` et `\\` d'un code Python ou TypeScript. Pour modifier du code contenant des échappements, passer par l'outil d'édition de fichiers ou un script écrit dans un fichier, jamais par `sed` ou un heredoc.
- Monter un chemin Windows dans un conteneur : `MSYS_NO_PATHCONV=1 docker run -v "C:\\chemin:/out" …`.
