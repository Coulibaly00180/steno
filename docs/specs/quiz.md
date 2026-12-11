# Réviser — lot A : le quiz d'une vidéo

| | |
|---|---|
| Statut | Livré (2026-12-11) ; critère de sortie de la phase non atteint (85 % au lieu de 90 %, voir « Mesure ») |
| Origine | Feuille de route n° 4 : phase 3 (« Réviser : quiz et révision espacée ») ; ce lot est le premier, « quiz d'une vidéo, sans page de révision » |
| Migration | 0022 : table `quiz_questions` |
| Suite | lot B : page « Réviser » et révision espacée ; lot C : export Anki |

## Ce qui change pour l'utilisateur

- Un onglet **« Quiz »** sur chaque vidéo analysée, entre « Connexions » et « Chat IA ».
- **« Créer un quiz »** lance la création en arrière-plan, avec une barre de progression. Elle passe après les analyses et ne les ralentit pas. Environ une minute pour un cours de près de 2 h sur la RTX 5080.
- **Les questions viennent une par une** :
  - un QCM à 4 choix ;
  - un vrai ou faux ;
  - une carte : une question ouverte, puis « Voir la réponse », « Je savais » ou « Je ne savais pas ».
- **Après chaque réponse**, l'extrait de la transcription qui contient la réponse s'affiche, avec son horodatage. Un clic sur l'horodatage lit la vidéo à ce moment. Recall n'a pas ce lien direct au passage.
- À la fin : le score, puis « Recommencer ».
- **« Signaler »** retire une question fausse ou ambiguë : elle n'est plus posée. Elle reste en base et est comptée, pour mesurer.
- **« Régénérer »** remplace le quiz par de nouvelles questions, après confirmation. Le quiz actuel reste disponible jusqu'à ce que les nouvelles questions soient prêtes. Si aucune question ne passe la vérification, il est gardé et un message le dit.
- Nombre de questions : une toutes les 5 minutes, entre 6 et 20. Une vidéo très courte en donne moins, faute de matière : 3 pour un enregistrement d'une minute.
- Les questions sont dans la langue du résumé : la langue cible si la vidéo est traduite, sinon la langue parlée. L'extrait reste dans la langue de la transcription.

## Comment une question est faite et vérifiée

1. **Découpage.** La transcription est coupée en passages d'environ 3 000 caractères, entre deux segments. Le module choisit des passages répartis sur toute la vidéo, deux fois plus que nécessaire (`OVERSAMPLE`), parce que la vérification en écarte environ la moitié.
2. **Génération.** Un appel au modèle par passage, avec une réponse JSON contrainte. Il produit 2 questions, et jusqu'à 5 quand la vidéo n'a que peu de passages. Chaque question donne le type, l'énoncé, les choix, la réponse, et la phrase du passage qui contient la réponse, recopiée mot pour mot.
3. **Vérifications sans modèle** (`validate`) :
   - la forme : un type connu ; pour un QCM, 3 à 5 choix distincts dont la réponse ; pour un vrai ou faux, une réponse « Vrai » ou « Faux » ;
   - la phrase citée est retrouvée dans le passage : au moins 80 % de ses mots, dans l'ordre, sans tenir compte de la casse, des accents ni de la ponctuation. C'est ce qui date la question : l'extrait gardé est fait des segments entiers autour de la citation, pris dans la transcription et non dans la citation du modèle. Une phrase introuvable écarte la question.
4. **Seconde lecture**, qui ne montre au modèle que l'extrait :
   - **à l'aveugle** (QCM, vrai ou faux) : le modèle répond sans connaître la réponse attendue. S'il ne la retrouve pas, ou s'il répond « impossible », la question est écartée ;
   - **justification** : le modèle liste d'abord ce que l'extrait ne dit pas, puis rend son verdict. Seul le verdict est lu, car la liste est bruitée. La question est écartée si le verdict est négatif.
5. Les doublons sont écartés. Les questions sont rangées dans l'ordre de la vidéo.

## Mesure

**Commande** : `python -m bench.quiz [--count N]`, dans le conteneur `worker` contre l'Ollama de l'application (`qwen3:8b`, RTX 5080), le 2026-12-11.

**Corpus** : les transcriptions en cache des suivis de qualité :
- `cours-fr` : cours de 1 h 47 en français ;
- `conference-en` : 3 h 11 de conférences en anglais.

**Jugement** : fait à la main (par Claude, dans la session de développement), question par question, avec l'extrait cité sous les yeux. Est comptée juste une question dont la réponse est exacte, qui se trouve dans l'extrait, et dont l'énoncé n'ajoute rien que l'extrait ne dit pas. Le jugement a été sévère : une prémisse absente de l'extrait (« le but », « considérée comme efficace ») suffit à compter la question fausse, même quand la réponse est juste dans le cours.

| Version | Questions gardées sur candidates | Justes et trouvables dans l'extrait | Temps (2 enregistrements) |
|---|---|---|---|
| 1 : seconde lecture par un verdict seul | 50 sur 64 | 37 sur 50 (74 %) | 57 s + 34 s |
| 2 : + réponse à l'aveugle, consignes plus strictes | 38 sur 64 | 32 sur 38 (84 %) | 39 s + 37 s |
| **3 (retenue)** : + liste de ce qui manque avant le verdict | 34 sur 80 | **29 sur 34 (85 %)** | 49 s + 51 s |

Au total, 122 questions ont été jugées. Le jeu de 50 demandé par la feuille de route est celui de la version 1. Les versions 2 et 3 ont été jugées en entier, faute de garder 50 questions sur ces deux enregistrements.

**Le critère de la feuille de route n'est pas atteint** : 90 % de questions justes sur 50, avec le seul modèle installé (`qwen3:8b`). Ce que la mesure montre :
- **La version 1 laissait passer trois sortes d'erreurs** :
  - une prémisse absente de l'extrait : « décrit comme une forme d'assurance », « dans la fidélisation », « autonomie » ;
  - des choix dont plusieurs se défendent : « Netflix » ou « Click and Mortar », « Quartz » ou « Silicon » ;
  - des énoncés incohérents.
- **La réponse à l'aveugle** a supprimé les choix ambigus.
- **Restent des prémisses ajoutées** (« le but principal », « considérée comme efficace ») et une attribution fausse : « Justin Bieber a commencé sa carrière en filmant ses exploits », alors que c'est sa mère qui filmait.
- **Liste sans verdict, essai écarté.** Lire la liste des éléments manquants au lieu du verdict a écarté **toutes** les questions (80 sur 80) : le modèle recopiait les catégories de la consigne (« sujet », « action », « cause »…) au lieu des éléments manquants. Seul le verdict est donc lu.
- **Une vérification plus stricte n'améliore plus la justesse** (84 % puis 85 %) : elle écarte surtout de bonnes questions (42 % gardées en version 3).

**Ce qui limite le risque dans l'application** :
- l'extrait et son horodatage s'affichent après chaque réponse : une question fausse se voit ;
- « Signaler » la retire ;
- les questions signalées sont comptées et gardées, pour mesurer sur l'usage réel.

**Pistes non essayées**, à mesurer avant d'en adopter une :
- un modèle plus grand pour la seconde lecture (par exemple `qwen3:14b`, environ 9 Go, qui tient sur la RTX 5080) : téléchargement à décider ;
- un deuxième juge indépendant.

**Fichiers locaux** : `.bench-cache/bench/quiz-v1.json`, `quiz-v2.json` et `quiz-v3.json`. Ce cache local reste hors du dépôt, et la transcription du corpus n'est pas redistribuée.

## Vérification de bout en bout

- **Enregistrement de test** : un cours d'une minute sur l'histoire du chemin de fer, lu par espeak-ng et importé par l'API.
- **Déroulé** : création du quiz par l'onglet, réponses, carte, score, « Signaler », « Régénérer ». L'enregistrement a été supprimé ensuite.
- **Observé** : « 1981 » a été transcrit « 1980 » par Whisper, avec la voix de synthèse. Le quiz est resté fidèle à la transcription. C'est voulu : la source affichée permet de le constater.

## Tests

`backend/tests/test_quiz.py` couvre :
- le découpage et la répartition des passages ;
- la phrase citée retrouvée malgré la casse, les accents et un mot manquant, et sa date ;
- une phrase inventée, une réponse hors des choix, des choix en double, une citation trop courte ;
- la seconde lecture (verdict, réponse à l'aveugle) et les doublons ;
- une réponse illisible ;
- plus de questions par passage pour une vidéo courte ;
- la tâche `QUIZ` et les routes (409, 503, « Signaler », échec qui garde le quiz) ;
- la suppression avec la vidéo.
