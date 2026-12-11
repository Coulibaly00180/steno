# Tests plus rapides

| | |
|---|---|
| Statut | Livré (2026-12-12) : `backend-tests` de 4 min 41 s à 1 min 10 s (commande complète), 661 tests puis 663 avec ceux de la copie du schéma |
| Origine | Feuille de route n° 5 : phase 3, « Tests plus rapides » |
| Migration | aucune |

## Mesure de départ

`pytest --durations` sur la pile de test : 661 tests en 273 s, et 281 s pour la commande complète (pyflakes : 1 s).

- Les tests lents duraient tous un multiple de 4 s (4, 8 et 16 s) : c'est la signature d'une attente, pas d'un calcul.
- 310 préparations de test totalisaient 103 s, soit environ 0,33 s chacune.

## Causes et corrections

### 1. Un appel à Ollama que rien ne coupait (≈ 85 s)

- Après chaque résumé, le worker demande des tags suggérés au LLM (`tag_suggestions.ask`).
- Aucune fixture ne remplaçait cet appel. Il partait donc vers `http://ollama:11434`, un nom inconnu dans la pile de test : la résolution DNS échouait au bout de 4,0 s (mesuré).
- L'échec est ignoré exprès (« une suggestion qui échoue ne fait jamais échouer la vidéo »), si bien que personne ne l'avait vu. Dans 4 fichiers seulement, cela faisait 21 appels et 91 s.
- **Correction** : la fixture automatique `unreachable_ollama` (`tests/conftest.py`) pointe Ollama vers `127.0.0.1:9`, qui refuse la connexion aussitôt. C'est la même `httpx.ConnectError` qu'avant, sans l'attente. Un test qui remplace `chat_completion`, `stream_chat` ou les embeddings le fait toujours lui-même. `test_phase9.py` utilisait déjà cette adresse.

### 2. Le schéma recréé avant chaque test (≈ 85 s)

- 8 fixtures créaient une base SQLite neuve par `Base.metadata.create_all` : 0,28 s pour 35 tables, avant chacun d'environ 300 tests.
- **Correction** : `tests/sqlite_schema.py`, avec `create_schema(engine)`. Le schéma est construit une seule fois par processus de test dans un fichier modèle, puis copié pour chaque test (1 ms).
- La base reste la même : la copie d'un schéma vide fait par `create_all`.
- `tests/test_sqlite_schema.py` vérifie que le schéma copié est identique à celui de `create_all` (`sqlite_master` comparé) et que chaque test a son propre fichier. Un fichier qui existe déjà reçoit `create_all` comme avant.

### 3. Deux tests du direct dépendants de la vitesse du décodage

- `test_the_live_service_follows_a_recording` et `test_a_two_sided_live_transcript_labels_its_lines` échouaient par moments, y compris sans les corrections ci-dessus.
- La première passe de transcription part sur ce que ffmpeg a déjà décodé. Sur une machine occupée, c'était 6,3 s sur 8 s. Les 1,7 s restantes n'atteignaient jamais les 3 s de son nouveau (`MIN_NEW_SECONDS`) : le test attendait 10 s puis échouait.
- Le second test vérifie pourtant que la première passe entend 8 s : il supposait bien que tout était décodé.
- **Correction** : `decoded()` (`tests/test_phase8.py`) ouvre la session et laisse le décodeur rattraper l'audio envoyé avant la première passe. Les assertions sont inchangées.
- Le service lui-même n'est pas en cause : pendant un vrai enregistrement, le son continue d'arriver, et la fin est transcrite à l'arrêt.

## Résultat

| | Avant | Après |
|---|---|---|
| pytest (661 tests) | 273 s | 63 à 65 s |
| Commande complète `docker compose -f compose.test.yaml run --rm backend-tests` | 281 s | 68 à 70 s |

- Le même nombre de tests (plus les 2 nouveaux), et aucune assertion modifiée.

## Écarté

- **Exécution en parallèle (`pytest-xdist`, une base PostgreSQL par processus)** : inutile, puisque le critère de 2 min est atteint avec une marge de près de 50 s. Elle ajouterait une dépendance et le risque de tests dépendants de l'ordre ; le cas du direct (point 3) en est un exemple. À reconsidérer si la suite repasse au-dessus de 2 min.
