# Réviser — lot C : l'export vers Anki

| | |
|---|---|
| Statut | Livré (2026-12-11) |
| Origine | Feuille de route n° 4 : phase 3 (« Réviser : quiz et révision espacée »), point « l'export des questions vers Anki (fichier `.apkg` ou CSV), pour qui révise déjà avec Anki » |
| Précédents | lot A, le quiz : `docs/specs/quiz.md` ; lot B, la révision espacée : `docs/specs/revision-espacee.md` |
| Migration | aucune |

## Ce qui change pour l'utilisateur

- **Le bouton « Anki .txt »** apparaît à deux endroits :
  - dans l'onglet « Quiz » d'une vidéo, pour les questions de cette vidéo ;
  - sur la page « Réviser », pour les questions de toutes les vidéos.
- Dans Anki : **Fichier › Importer**, puis choisir le fichier. Il faut Anki 2.1.54 ou plus récent.
- **Le paquet** : un sous-paquet par vidéo, sous un paquet « Sténo » (« Sténo::Cours d'histoire »). Il est créé s'il n'existe pas.
- **Le recto** : la question. Un QCM y montre ses choix ; un vrai ou faux commence par « Vrai ou faux ? ».
- **Le verso** : la réponse en gras, puis le passage de la transcription qui la contient, le titre de la vidéo et l'horodatage.
- **Les étiquettes** : « Sténo » et le type de question (`quiz::qcm`, `quiz::vrai_faux`, `quiz::carte`).
- **Les questions signalées** ne sont pas exportées.
- **Réimporter le même fichier, ou un export plus récent, met à jour les cartes** au lieu de créer des doublons. Les révisions déjà faites dans Anki sont gardées.

## Le choix : un fichier texte avec en-têtes, plutôt qu'un `.apkg`

- Le texte se produit avec la bibliothèque standard de Python. Il n'ajoute aucune dépendance et se relit à l'œil.
- Un `.apkg` est une base SQLite d'Anki dans une archive. Il demanderait une bibliothèque tierce (genanki), qui suit le format interne d'Anki.
- Depuis Anki 2.1.54, l'import de texte lit des en-têtes ([documentation](https://docs.ankiweb.net/importing/text-files.html), lue le 2026-12-11) : le séparateur, le HTML, et les colonnes du paquet, des étiquettes et de l'identifiant. Il offre donc ce qu'un `.apkg` aurait apporté ici : le paquet, les étiquettes, et des mises à jour sans doublon.

Le fichier commence ainsi :

```
#separator:tab
#html:true
#tags:Sténo
#deck column:3
#tags column:4
#guid column:5
"<recto>"	"<verso>"	"Sténo::<titre>"	"quiz::qcm"	"steno-<id de la question>"
```

- Chaque champ est entre guillemets ; les guillemets internes sont doublés et les tabulations remplacées par des espaces.
- Le HTML est échappé : `<`, `>`, `&`. Les retours à la ligne deviennent `<br>`.
- Un « :: » dans un titre devient « : », pour ne pas créer de paquet imprévu.

## Vérifié dans Anki

Le fichier d'une vidéo de test a été importé deux fois dans une collection vide. Cet import a utilisé le moteur d'Anki lui-même : le paquet Python `anki` 26.11, dans un conteneur jetable. Résultats :

- **Premier import** : 4 notes nouvelles de type « Basic », dans le paquet `Sténo::test-anki`, avec les étiquettes `Sténo` et `quiz::…`. L'identifiant `steno-<id>` est gardé.
- **Second import** : 0 nouvelle, 4 mises à jour, aucun doublon.

**Deux écueils trouvés ainsi**, que la documentation ne signale pas :

1. **La colonne d'identifiant en première position** est aussi versée dans le premier champ : le recto montrait l'identifiant. Elle est donc en dernière position.
2. **Un en-tête `#columns:`** fait associer les colonnes aux champs par leur nom. Avec des noms qui ne correspondent pas à ceux du modèle, le verso restait vide. Ces noms changent avec la langue d'Anki : « Front » et « Back » en anglais, « Recto » et « Verso » en français. Sans cet en-tête, Anki remplit les champs dans l'ordre des colonnes, quelle que soit sa langue. Le fichier n'en a donc pas.

## Limites connues

- **Après « Régénérer »**, les nouvelles questions ont de nouveaux identifiants. Réimportées, elles s'ajoutent aux anciennes cartes, qui restent dans Anki.
- **Pas de lien cliquable** vers le passage : l'adresse de Sténo dépend de la machine et du réseau. Le verso donne le titre et l'horodatage.
- **Pas de retour d'Anki vers Sténo** : les révisions faites dans Anki ne changent pas les paliers de « Réviser ».

## API

`GET /quiz/anki.txt?video_id=` donne les questions encore posées, d'une vidéo ou de toutes. La réponse est `text/plain` et le fichier s'appelle « Sténo - <titre> - Anki.txt » ou « Sténo - quiz - Anki.txt ». Elle renvoie 404 pour une vidéo inconnue ou sans question.

## Tests

`backend/tests/test_anki.py` couvre :
- le nom de paquet ;
- les en-têtes, dont l'absence de `#columns:` ;
- l'ordre des colonnes ;
- l'échappement du HTML, des guillemets et des tabulations ;
- l'horodatage ;
- l'exclusion des questions signalées ;
- l'export de toutes les vidéos, un paquet par vidéo ;
- les 404.
