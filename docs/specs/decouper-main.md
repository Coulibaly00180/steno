# Découper `main.py`

| | |
|---|---|
| Statut | Livré (2026-12-12) : `main.py` passe de 3 273 à 160 lignes ; schéma OpenAPI identique ; 661 tests passent |
| Origine | Feuille de route n° 5 : phase 4, « Découper `main.py` » |
| Migration | aucune |

## Le problème

- `backend/app/main.py` comptait 3 273 lignes : l'application, le contrôle d'accès et une centaine de routes de tous les domaines.
- Seuls les domaines récents avaient leur routeur dans `app/routes/` (actions, extraits, séries, qualité, accès, graphe, notes, étiquettes suggérées, quiz). Ces routeurs importaient leurs outils depuis `main`, d'où un import circulaire contourné en les incluant à la fin du fichier.
- Les tests remplaçaient les dépendances (`Queue`, `SessionLocal`, `stream_chat`…) sur le seul module `main`.

## Ce qui change

`main.py` ne garde que l'application : `lifespan`, `AccessGuard`, les intergiciels, `/health`, `/ready` et `/status`. Il inclut ensuite les 22 routeurs, dans l'ordre où leurs routes étaient déclarées.

| Module (`app/routes/`) | Contenu | Lignes |
|---|---|---|
| `common.py` | constantes et outils partagés par les routes (`_video_or_404`, `_refuse_if_busy`, `_job_payload`, `_media_response`, `_sse`, `_stop_rq_job`, `_redis_json`, `MAX_SPEAKERS`, `REPORT_TYPES`…) et `main_queue()`, la file principale ; pas un routeur | 166 |
| `library.py` | liste de la bibliothèque (recherche par mots et hybride), tags, recherches enregistrées | 405 |
| `imports.py` | import d'un fichier ou d'un lien, règles d'import partagées avec le dossier surveillé | 363 |
| `recordings.py` | enregistrement depuis le navigateur | 207 |
| `videos.py` | une vidéo : détails, suppression, reprise, tâches, médias, résumés, transcription, intervenants, exports | 529 |
| `chat.py` | chat d'une vidéo | 258 |
| `library_chat.py` | chat de la bibliothèque et conversations | 335 |
| `templates.py` | modèles de résumé | 146 |
| `glossary.py` | glossaire et suggestions | 84 |
| `entities.py` | entités, fiches, vidéos liées | 247 |
| `storage.py` | espace disque | 132 |
| `watch_folder.py` | réglages du dossier surveillé | 79 |
| `backups.py` | sauvegardes, export et import de la bibliothèque | 107 |
| `ai_models.py` | modèles d'IA, catalogue, tests de vitesse | 315 |

- Les neuf anciens routeurs importent désormais depuis `common`, `library` ou `videos`, plus depuis `main` : ils ne dépendent plus de l'ordre des imports.
- Aucun cycle entre les nouveaux modules. `_import_options` a rejoint `imports.py` ; `MAX_SPEAKERS` et `REPORT_TYPES` ont rejoint `common.py`.
- `app/watch_folder.py` lit les règles d'import dans `routes/imports.py`.
- Le code des routes n'a pas changé, à une exception près : la file principale est créée par `common.main_queue()` au lieu d'être répétée dans chaque route.

## Tests

- `tests/api_patch.py` : `patch_api(monkeypatch, nom, valeur)` remplace un nom dans chaque module de l'API qui l'a, comme `monkeypatch.setattr(main, …)` le faisait quand tout était dans `main`. L'appel échoue si aucun module n'a ce nom : une faute de frappe ou un nom déplacé ne passe pas inaperçu.
- `MODULES` de `tests/test_phase7.py` (la base de test donnée à chaque module qui ouvre sa propre session) part de `API_MODULES` et retient tout module qui a `SessionLocal`. Un nouveau routeur y entre seul : c'était le risque noté dans la feuille de route.
- Aucune valeur attendue n'a changé. Quelques assertions désignaient un objet par `main.X` (`main.search_words`, `main.ProcessingJob`…) : elles le désignent maintenant dans son nouveau module.
- `scripts/bench_library.py` remplace `_semantic_matches` dans `routes/library.py`.

## Vérifications

- Schéma OpenAPI de l'API en marche, avant et après : contenu identique (124 chemins, 68 schémas, mêmes paramètres et réponses).
- L'ordre des chemins dans le schéma a changé, car les routeurs sont inclus par domaine. Aucune paire de routes qui se recouvrent (même méthode, l'une pouvant capter l'autre) n'a changé d'ordre relatif : l'aiguillage des requêtes est le même.
- Pile de test : pyflakes, puis 661 tests passés ; `frontend-tests` passe ; banc de la bibliothèque (60 vidéos) sans erreur.
- Application reconstruite (GPU) : `/status` à jour, les principales routes et pages répondent 200, un audio de test est traité de bout en bout puis supprimé.

## Ce qui n'a pas été fait

- La phase 3 (tests plus rapides) devait précéder celle-ci ; l'utilisateur a choisi de commencer par la phase 4. Chaque étape a donc été vérifiée par la suite complète (environ 4 min).
- Le découpage a été fait par un script qui déplace des blocs entiers sans les réécrire. Les imports de chaque module sont générés puis vérifiés par pyflakes. Le script n'est pas conservé : il ne servait qu'une fois.
