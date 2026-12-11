# Lire et demander mieux — lot D : le mode « réfléchir » (écarté après mesure)

| | |
|---|---|
| Statut | Écarté (2026-12-11), après mesure |
| Origine | Feuille de route n° 4 : phase 5 (« Lire et demander mieux »), point « mode « réfléchir » du chat : la réflexion de qwen3, aujourd'hui coupée (`think: False`), proposée en option, avec sa durée affichée. À mesurer avant de le livrer : justesse sur les questions du corpus, et délai » ; critère de sortie : « livré seulement s'il améliore la justesse sans doubler le délai » |
| Migration | aucune ; rien ne change dans l'application |

## Décision

**La réflexion rend les réponses plus justes, mais elle multiplie le délai par 3,6 à 10.** Le critère de sortie n'est pas tenu : l'option n'est pas livrée, et le chat garde `think: False` (`_chat_payload`, `llm.py`).

| | Sans réflexion (aujourd'hui) | Avec réflexion |
|---|---|---|
| Justesse moyenne (56 réponses) | 76,4 % | 86,2 % |
| Réponses entièrement justes | 39 / 56 | 47 / 56 |
| Première question sur une vidéo : premier mot (médiane) | 0,31 s | 2,88 s (× 9) |
| Première question sur une vidéo : réponse complète (médiane / moyenne) | 0,94 s / 1,49 s | 5,16 s / 5,38 s (× 5,5 / × 3,6) |
| Questions suivantes, transcription déjà en cache : réponse complète (médiane / moyenne) | 0,34 s / 0,71 s | 3,53 s / 4,47 s (× 10 / × 6,3) |
| Réponse la plus longue | 4,5 s | 38,9 s |
| Réponses coupées sans texte | 0 | 1 (la réflexion a épuisé 4 096 jetons) |

À retenir aussi :

- **le gain vient surtout des calculs** : sommes et pourcentages justes 4 fois sur 8 sans réflexion, 8 fois sur 8 avec. Sans réflexion, le modèle pose la bonne addition et se trompe de total (« 4 800 + 1 200 + 1 050 = 8 450 euros ») ;
- **sur les dates à calculer, la réflexion n'aide pas** : 0 sur 6 dans les deux cas. Avec réflexion, le modèle invente même un « jeudi 18 mars » pour un salon fixé trois semaines après le mardi 4 mars (le mardi 25) ;
- **elle peut aussi dégrader** : sur l'énumération des cinq stratégies d'une réunion réelle, une réponse affirme que « seules quatre sont listées », et une autre s'arrête sans texte après 39 s de réflexion ;
- **sur la lecture simple** (qui, quoi, où), la différence est faible : 87,5 % contre 97,9 %, avec 4 s de plus par réponse.

**À retenter** si un modèle plus rapide raisonne en moins de jetons (la médiane est de 405 jetons générés avec réflexion, contre 32 sans). Ou bien pour les seules questions de calcul, si le chat apprend un jour à les reconnaître. On relance alors le même banc.

## Méthode

- **Banc** : `backend/bench/think.py`, lancé dans le conteneur de l'API (pile de l'application, GPU) :

  ```sh
  docker compose exec -T api python -m bench.think --runs 2
  ```

  Il écrit chaque réponse, son score et ses temps dans `data/corpus/.cache/think.json` (local). La mesure de la première question est un court script, décrit ci-dessous.
- **Questions** : 28, posées comme le chat d'une vidéo les pose (`video_answer_prompt`, transcription entière, température 0,1), deux fois chacune, sans puis avec réflexion. Elles portent sur trois contenus :
  - `reunion-fr` (51 min) : la transcription réelle mise en cache par le suivi de qualité, 12 questions ;
  - `clip-fr` (3 min), même origine : 4 questions ;
  - `comite` : une réunion fictive de 5 minutes écrite pour ce banc, 12 questions. Elle contient une décision corrigée en fin de réunion (qui va au salon), des sommes et un pourcentage, des dates à déduire, et une information jamais dite.
- **Types de questions** : lecture (12), énumération (5), calcul (4), date (3), décision corrigée (2), information absente (2).
- **Score** : chaque question a des faits attendus (expressions, accents et casse ignorés). Le score est la part des faits trouvés dans la réponse. Les 26 réponses imparfaites ont été relues à la main, ainsi qu'un échantillon des réponses notées justes (décision corrigée, calculs, information absente) : aucune n'était mal notée par les expressions.
- **Délai** : premier mot visible (après la réflexion) et réponse complète, sur la carte du poste (RTX 5080), `qwen3:8b`, fenêtre de 32 768 jetons.
  - Ollama garde en cache le début du dernier prompt. Dans le banc, les questions sur une même transcription se suivent : c'est le cas des questions suivantes d'une conversation.
  - Pour une première question, 6 questions sur `reunion-fr` ont été reposées en vidant le cache entre deux (un prompt sur une autre transcription intercalé). Le chiffrage du prompt ne coûte alors que 0,3 s : la différence vient de la réflexion elle-même.
- **Budget de réponse** : sans réflexion, 420 jetons (`CHAT_MAX_OUTPUT_TOKENS`). Avec réflexion, 4 096 : Ollama compte la réflexion dans `num_predict`, et 420 jetons l'auraient coupée avant toute réponse.

## Limites

- Une seule machine, un seul modèle, 28 questions : de quoi trancher sur un écart de × 3,6 à × 10, pas pour mesurer finement un écart de justesse.
- Le chat de bibliothèque n'a pas été mesuré : son prompt et ses passages sont de même nature, et le délai ajouté par la réflexion serait du même ordre.
