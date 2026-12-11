# Lire et demander mieux — lot C : le chat

| | |
|---|---|
| Statut | Livré (2026-12-11) |
| Origine | Feuille de route n° 4 : phase 5 (« Lire et demander mieux »), points du « chat » : « Régénérer » une réponse ; sous chaque réponse, la liste des passages cités, sans doublon ; dans le chat de bibliothèque, une portée choisie par « @ » (des vidéos, une étiquette, une série ou une personne) |
| Migration | aucune |

## Ce qui change pour l'utilisateur

### Passages cités

- **Sous chaque réponse**, une liste « N passages cités » reprend les endroits que la réponse cite, **chacun une fois**, dans l'ordre de la réponse.
- **Chat d'une vidéo** :
  - la liste reprend les moments cités (`[00:12:34]`, `[12:34]` ou `00:12:34` écrit tel quel) ;
  - deux moments à moins de 30 s l'un de l'autre sont un seul passage ;
  - chaque moment a un bouton qui place la lecture à ce moment ;
  - à côté, la phrase dite à ce moment, coupée à 160 caractères ;
  - un moment au-delà de la fin de la vidéo n'est pas repris : le modèle l'a inventé.
- **Chat de la bibliothèque** :
  - la liste reprend les passages numérotés cités (`[2]`, `[1, 3]`) ;
  - un numéro cité deux fois ne compte qu'une fois ;
  - deux passages d'une même vidéo qui se chevauchent ou sont à moins de 30 s sont réunis (« 1 3 Réunion A 00:01:40 ») ;
  - un numéro inconnu est ignoré, comme dans le texte de la réponse.
- La liste « N passages consultés » existe toujours, mais reste fermée : ce sont les passages lus, cités ou non.
- Une réponse qui ne cite rien n'a pas de liste.

### « Régénérer »

- **Sous la dernière réponse** de chaque chat, un bouton « Régénérer » écrit une autre réponse à la même question.
- **Ce que le modèle voit** :
  - l'historique sans l'échange remplacé : le modèle ne voit pas la réponse qu'il doit remplacer ;
  - dans la bibliothèque, les passages sont cherchés à nouveau.
- **Quand l'ancien échange est remplacé** :
  - la nouvelle réponse **remplace** l'ancienne, avec sa question, dès qu'elle a un premier mot ;
  - si le modèle ne répond pas, l'ancienne réponse reste ;
  - interrompue en cours de route, la nouvelle réponse est gardée et marquée « interrompue », comme une réponse ordinaire.
- **Ce qui disparaît avec l'ancienne réponse** : son évaluation (pouce). Une note déjà ajoutée avec « Ajouter à la note » reste dans la note.
- Seule la dernière réponse peut être régénérée : remplacer une réponse plus ancienne changerait le sens des suivantes.

### Portée par « @ » (chat de la bibliothèque)

- **Ouvrir la liste** : dans la question d'une nouvelle conversation, « @ » suivi de quelques lettres propose des vidéos, des tags, des séries et des personnes. Il en propose au plus 4 de chaque sorte, en mettant d'abord celles dont un mot commence par ce qui est tapé. Les accents sont ignorés : « eric » trouve « Éric ».
- **Choisir une suggestion** :
  - au clavier : flèches haut et bas, Entrée ou Tab ; à la souris, un clic ;
  - si rien ne correspond, la liste le dit au lieu de se fermer ;
  - le nom choisi remplace ce qui était tapé (« Que dit @cla » devient « Que dit Claire Martin ») ;
  - le choix apparaît en étiquette sous le nombre de vidéos, et une croix le retire.
- **Les choix s'additionnent** : la question porte sur toutes les vidéos de l'un ou l'autre, chacune une fois. La portée enregistrée avec la conversation les décrit (« tag « Finance » ou série « Comité » »).
- **Ce qui est consulté** :
  - seules les vidéos analysées comptent ;
  - au-delà de 500 vidéos (la limite d'une question), les 500 premières sont consultées, et la page le dit.
- **Ce qui n'ouvre pas la liste** :
  - Échap ferme la liste ;
  - une adresse e-mail (« jean@acme.fr ») ne l'ouvre pas ;
  - une suite au-delà de 40 caractères ou sur une autre ligne ne l'ouvre pas non plus.
- **Les choix remplacent les filtres de la bibliothèque** : ceux qu'on avait en arrivant depuis la bibliothèque ne s'appliquent plus.
- **Dans une conversation commencée**, la portée ne change plus : « @ » y est du texte ordinaire.

## Choix et mesures

- **Température de « Régénérer »** : 0,5, contre 0,1 pour une question.
  - À 0,1, deux réponses à la même question se ressemblaient presque mot pour mot : « Régénérer » n'aurait servi à rien.
  - Mesure du 2026-12-11 : 3 questions sur une vidéo de 11 min, `qwen3:8b`, 2 réponses par question, `difflib.SequenceMatcher` entre les deux réponses. Le premier temps à 0,1 comprend le chargement du modèle.

    | Température | Ressemblance (3 questions) | Moyenne | Temps moyen | Longueur moyenne |
    |---|---|---|---|---|
    | 0,1 | 0,97 · 1,00 · 0,79 | 0,92 | 7,8 s | 113 mots |
    | 0,5 | 0,24 · 0,53 · 0,89 | 0,55 | 1,8 s | 92 mots |
    | 0,8 | 0,23 · 0,89 · 0,74 | 0,62 | 1,9 s | 95 mots |
  - 0,8 ne rend pas les réponses plus différentes que 0,5, et s'éloigne davantage des passages : 0,5 est retenu (`REGENERATE_TEMPERATURE`, `main.py`).
- **Pas de confirmation avant « Régénérer »** : le résumé et le quiz demandent confirmation parce qu'ils remplacent un travail long. Ici, la réponse prend quelques secondes et l'ancienne reste si le modèle échoue. Une confirmation à chaque fois ralentirait un geste fait pour être rapide.
- **Tab choisit une suggestion**, comme dans la plupart des listes d'autocomplétion. Échap ferme la liste, et Tab sort ensuite de la zone comme d'habitude.
- **Remplacer plutôt qu'empiler** : garder les deux réponses (« 2 / 2 ») aurait demandé de choisir laquelle sert d'historique à la question suivante. L'ancienne réponse n'est supprimée qu'une fois la nouvelle commencée : rien n'est perdu quand le modèle est indisponible.
- **Réunion, pas croisement** : les choix « @ » s'additionnent. Un croisement (« les réunions du Comité où parle Claire ») reste possible depuis la bibliothèque, dont les filtres se combinent.
- **Les vidéos et les étiquettes sont filtrées dans le navigateur**, sur la liste des vidéos analysées, des tags et des séries, chargée au premier « @ ». Les personnes sont cherchées sur le serveur (`/entities?kind=person&q=`), car elles peuvent être des milliers. Au-delà des 500 vidéos les plus récentes, une vidéo plus ancienne se retrouve par un tag, une série ou une personne, ou par la recherche de la bibliothèque.

## Côté serveur

- **Régénérer une réponse vidéo** : `POST /videos/{id}/chat/messages/{message_id}/regenerate`.
  - Mêmes évènements que `/chat/stream` : `delta`, `done`, `error`.
  - Répond 409 si le message n'est pas la dernière réponse, 404 si la vidéo n'existe pas.
- **Régénérer une réponse de la bibliothèque** : `POST /library/messages/{message_id}/regenerate`.
  - Mêmes évènements que `/library/chat/stream` : `sources`, `delta`, `done`, `error`.
  - Répond 409 si le message n'est pas la dernière réponse, 404 s'il n'existe pas.
- **Le flux est partagé avec la question ordinaire**, qui prend un paramètre `replaces` en plus :
  - `_stream_video_exchange` et `_stream_library_exchange` ;
  - `_chat_inputs(exclude=)` et `_library_prepare(exclude=)` laissent l'échange remplacé hors de l'historique ;
  - `_save_chat_exchange(replaces=)` et `_save_library_exchange(replaces=)` le suppriment dans la même transaction que l'écriture du nouveau.
- **`GET /videos?series_id=`** : les vidéos d'une série. C'est la portée « série » de « @ ».

## Fichiers

- `frontend/lib/citations.ts` : expressions des horodatages et des renvois (reprises par `TimestampText` et `SourceText`), `citedMoments`, `citedPassages`, `textAt`.
- `frontend/components/CitedPassages.tsx` : `CitedMoments` (chat vidéo), `CitedLibraryPassages` (bibliothèque).
- `frontend/lib/mentions.ts` : `mentionAt`, `matching`, `applyMention`, `scopeVideoIds`, `scopeDescription`.
- `frontend/components/MentionTextarea.tsx` : la zone de question et sa liste (`role="combobox"`, `listbox`).
- `frontend/lib/chat.ts` : `streamRegenerate`, `streamLibraryRegenerate`.
- `frontend/components/VideoChat.tsx`, `frontend/app/ask/page.tsx`, `frontend/app/videos/[id]/page.tsx` (`excerptAt`).
- `backend/app/main.py` : routes ci-dessus, `REGENERATE_TEMPERATURE`, filtre `series_id` de `list_videos`.

## Tests

- **Navigateur, sans serveur** :
  - `frontend/tests/citations.test.mjs` : moments et passages cités sans doublon, moments hors vidéo, phrase à un moment ;
  - `frontend/tests/mentions.test.mjs` : détection de « @ », adresse e-mail, suggestions sans accents, remplacement du texte, réunion des vidéos et limite de 500, description de la portée.
- **Serveur** :
  - `backend/tests/test_regenerate.py` : remplacement de la dernière réponse (vidéo et bibliothèque), historique sans l'échange remplacé, température, 409 sur une réponse plus ancienne ou une question, 404, ancienne réponse gardée quand le modèle est indisponible ;
  - `backend/tests/test_phase11.py` : filtre `series_id`.
- **Vérifié dans le navigateur le 2026-12-11** :
  - une vraie question limitée par « @ » à une vidéo, puis « Régénérer » : la conversation garde deux messages, la nouvelle réponse a remplacé l'ancienne ; la conversation de test a ensuite été supprimée ;
  - tags, séries et personnes simulés ;
  - chat vidéo simulé : deux moments à 15 s réunis, un moment hors vidéo écarté, saut à 310 s.
