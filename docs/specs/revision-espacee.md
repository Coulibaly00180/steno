# Réviser — lot B : la révision espacée

| | |
|---|---|
| Statut | Livré (2026-12-11) |
| Origine | Feuille de route n° 4 : phase 3 (« Réviser : quiz et révision espacée »), point « la révision espacée : étapes et intervalles d'un jour à trois mois, comme Recall, ou l'algorithme SM-2, à trancher sur la simplicité » et page « Réviser » |
| Précédent | lot A, le quiz d'une vidéo : `docs/specs/quiz.md` |
| Migration | 0023 : colonnes `reviews`, `streak`, `lapses`, `due_at`, `reviewed_at` de `quiz_questions` |
| Suite | lot C : export Anki |

## Ce qui change pour l'utilisateur

- **Une page « Réviser »** (`/review`) s'ajoute au menu, entre « Actions » et « Séries ». Elle montre :
  - le nombre de questions à réviser aujourd'hui ;
  - le nombre de questions dues dans les 7 jours suivants ;
  - la répartition par palier : Nouvelles, À revoir, Pratiquées, Solides, Maîtrisées.
- **« Commencer »** lance une session de 10 questions au plus, prises dans toutes les vidéos, les plus en retard d'abord. Chaque question indique sa vidéo.
- **Après chaque réponse** s'affichent :
  - le verdict ;
  - le passage de la vidéo qui contient la réponse, avec un lien qui ouvre la vidéo à ce moment ;
  - la prochaine révision : « demain », « dans 3 jours »…
- **En fin de session** : le score, puis « Continuer » s'il reste des questions dues, ou « Tout est révisé pour aujourd'hui ».
- **« Signaler »** retire la question, comme dans l'onglet « Quiz ».
- **Dans l'onglet « Quiz »**, une réponse à une question due compte aussi pour la révision. La fin du quiz renvoie à « Réviser ».

## Le choix : des paliers fixes, comme Recall, plutôt que SM-2

**SM-2** note chaque réponse de 0 à 5 et ajuste, question par question, un facteur de facilité. Un quiz ne donne que « juste » ou « faux » : cette finesse n'aurait rien sur quoi s'appuyer. Elle demanderait aussi d'expliquer à l'utilisateur pourquoi deux questions bien réussies ne reviennent pas au même moment.

**Les paliers fixes** de Recall tiennent en une ligne de code et se lisent dans l'interface. La [documentation de Recall](https://docs.recall.it/deep-dives/quiz-and-spaced-repetition) a été lue le 2026-12-11. Elle décrit cinq paliers (New, Learning, Practiced, Confident, Mastered), avec des intervalles d'un jour à environ trois mois. Elle ne nomme aucun algorithme et ne précise pas la règle exacte entre paliers. Les valeurs ci-dessous sont donc les nôtres, calées sur les fourchettes de Recall.

| Bonnes réponses de suite | Palier | Prochaine révision |
|---|---|---|
| aucune réponse encore | Nouvelle | tout de suite |
| 0 (dernière réponse fausse) | À revoir | le lendemain |
| 1 | Pratiquée | 3 jours |
| 2 | Pratiquée | 7 jours |
| 3 | Solide | 14 jours |
| 4 | Solide | 30 jours |
| 5 et plus | Maîtrisée | 90 jours |

- **Une erreur** ramène la question à « À revoir », même si elle était maîtrisée.
- **Une réponse donnée avant le jour prévu** ne compte pas : c'est de l'entraînement. C'est le cas d'un quiz recommencé le même jour, ou d'une question repassée dans l'onglet avant sa date. Sans cette règle, recommencer un quiz trois fois de suite rendrait une question « Solide » en une minute.
- **Une carte** compte comme juste si l'on répond « Je savais ».
- **Code** : `backend/app/review.py` (`INTERVAL_DAYS`, `RETRY_DAYS`, `STAGES`, `SESSION_SIZE`), en miroir pour les libellés dans `frontend/lib/quiz.ts`.

## « Aujourd'hui » selon l'heure du lecteur

- Le serveur ne connaît pas le fuseau horaire du lecteur. Le navigateur envoie donc la fin de sa journée (`until`, 23 h 59 heure locale) :
  - est due aujourd'hui toute question prévue avant cette heure ;
  - une question révisée le soir revient le jour prévu dès le matin.
- **Le serveur borne `until`** entre maintenant et 38 heures plus tard, ce qui couvre tous les fuseaux. Une date sans fuseau, passée ou plus lointaine est ramenée à maintenant. On ne peut donc pas faire compter des réponses en avance en envoyant une date lointaine.

## Limites connues

- **« Régénérer » un quiz efface son suivi de révision** : les nouvelles questions ne correspondent pas aux anciennes. La confirmation le dit. Il serait possible de garder les questions déjà en révision, mais leurs doublons avec les nouvelles questions seraient à traiter. Ce point n'est pas fait.
- Pas de série de jours, d'objectif quotidien ni de courbe de progression, à la différence de Recall. Ces ajouts dépendront de l'usage.
- La révision se fait par session de 10 questions, toutes vidéos confondues. On ne peut pas encore réviser une seule vidéo, une seule série ou une seule entité. Les questions sur les entités (phase 2) restent à faire.

## API

- `POST /videos/{id}/quiz/{qid}/answer` prend `{choice | known, until}` et rend `{counted, correct, stage, due_at}`. Codes d'erreur : 422 sans réponse, 404 pour une question inconnue, 409 pour une question signalée.
- `GET /review?until=&limit=` (`limit` de 1 à 50, 10 par défaut) rend `{questions (avec video_id et video_title), due, week, stages, total, next_due_at}`.
- `GET /videos/{id}/quiz` donne aussi `stage` et `due_at` pour chaque question.

## Vérification

- **Tests** : `backend/tests/test_review.py` couvre :
  - les paliers et les intervalles ;
  - une erreur sur une question maîtrisée ;
  - la journée du lecteur et ses bornes ;
  - la justesse selon le type de question ;
  - la réponse comptée seulement si la question est due ;
  - la carte ;
  - les codes 422, 404 et 409 ;
  - l'ordre des questions du jour, les comptes, la limite de session.
- **De bout en bout, le 2026-12-11** : un cours de test lu par espeak-ng, importé, son quiz créé, puis une session complète sur la page « Réviser ». Les paliers ont été vérifiés en base, puis l'enregistrement a été supprimé.
- **Défaut trouvé pendant l'essai** : un double clic rapide sur un choix comptait la réponse deux fois dans le score affiché. Le serveur, lui, ne comptait pas la seconde. Le composant de question bloque maintenant toute réponse après la première.
