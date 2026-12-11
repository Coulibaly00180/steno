# Relier les contenus — lot D : les notes de la vidéo

| | |
|---|---|
| Statut | Livré (2026-12-11) |
| Origine | Feuille de route n° 4 : phase 2 (« Notes de la vidéo : un bloc de notes personnelles à côté du résumé (Markdown, cases à cocher). « Ajouter à la note » y range une réponse du chat avec ses sources. Les notes partent dans l'export Obsidian ») |
| Migration | 0020 : table `video_notes` (une note par vidéo, supprimée avec elle) |
| Lots précédents | `docs/specs/relier-contenus.md` (A), `docs/specs/graphe-bibliotheque.md` (B), `docs/specs/fiche-entite.md` (C) |

## Ce qui change pour l'utilisateur

- **« Note personnelle »**, dans l'onglet Résumé de chaque vidéo analysée, entre le résumé et « Actions et décisions ».
  - « + Note » (ou « Modifier ») ouvre l'éditeur, le même que celui du résumé : du Markdown, puis « Enregistrer » ou « Annuler ».
  - Une ligne « - [ ] … » devient une case à cocher, qu'on coche sans ouvrir l'éditeur. Une case cochée est barrée.
  - Un horodatage (« [00:12:30] ») mène à ce moment de la vidéo, comme dans le résumé. Les personnes, organisations et lieux de la vidéo sont des liens vers leur fiche.
  - Une note vidée est supprimée.
- **« Ajouter à la note »** sous chaque réponse du chat de la vidéo. La question, la réponse avec ses horodatages et la date (« *Chat IA, 11/12/2026* ») s'ajoutent à la fin de la note. Une réponse déjà présente n'est pas ajoutée deux fois (« Déjà dans la note »).
- **Rien n'est perdu.** Si la note a changé pendant qu'on l'écrivait (une réponse ajoutée depuis le chat, un autre onglet), l'enregistrement est refusé : le texte reste dans l'éditeur, et la version enregistrée s'affiche en dessous pour qu'on reprenne ce qui manque. Enregistrer de nouveau remplace alors cette version.
- **Les exports** :
  - la note Obsidian de la vidéo (`/videos/{id}/note.md`) et l'archive Obsidian de la bibliothèque ont une section « ## Note personnelle » après le compte-rendu ;
  - l'archive portable (sauvegarde de la bibliothèque) emporte la note, et la restaure à l'import.

## Choix techniques

- **Stockage** : une table à part, `video_notes` (`video_id` en clé, `content`, `updated_at`), et non une colonne de `videos`. La liste de la bibliothèque ne charge pas les notes, et une vidéo sans note n'a pas de ligne.
- **Routes** (`backend/app/routes/video_notes.py`) :
  - `GET /videos/{id}/note` renvoie `{content, updated_at}` (`""` et `null` sans note) ;
  - `PUT /videos/{id}/note` reçoit `{content, updated_at}`, où `updated_at` est la version remplacée (`null` s'il n'y avait pas de note) :
    - si la note a changé depuis, la réponse est 409 ;
    - au-delà de 200 000 caractères, 422 ;
    - le verrou `FOR UPDATE` évite que deux enregistrements simultanés passent tous les deux ;
  - `POST /videos/{id}/note/answers` reçoit `{message_id}` :
    - il ajoute la réponse et sa question, c'est-à-dire la dernière question posée avant elle ;
    - 404 si ce n'est pas une réponse du chat de cette vidéo, 413 si la note déborderait ;
    - il renvoie `added: false` si le texte de la réponse est déjà dans la note.
- **L'ajout est fait par le serveur**, pas par l'interface : il lit la note au moment de l'ajout. Un ajout fait pendant qu'on écrit la note dans un autre onglet n'est donc pas écrasé, puisque l'éditeur reçoit alors le refus 409.
- **Horodatages** : `updated_at` est comparé et renvoyé en UTC. Certaines bases rendent les dates sans fuseau (SQLite dans les tests).
- **Affichage** : ligne par ligne, comme le résumé avec ses sources. Il n'y a pas de moteur Markdown complet (le projet n'en a pas) : le gras, les horodatages et les entités sont rendus, et le reste se lit comme du texte.

## Hors de ce lot

- Les notes n'entrent pas dans la recherche de la bibliothèque. La colonne `search_vector` est calculée sur la vidéo, et y ajouter les notes demanderait une migration de l'index plein texte : à faire si l'usage le demande.
- Il n'y a pas d'« Ajouter à la note » dans les questions sur plusieurs vidéos (`/ask`) : une réponse y cite plusieurs vidéos, et il faudrait choisir laquelle reçoit la note.
- Les comptes-rendus DOCX/PDF et le brouillon d'e-mail ne reprennent pas les notes, qui restent personnelles.

## Tests

`backend/tests/test_video_notes.py` couvre :
- l'écriture, la relecture et la note vidée ;
- les refus 409 (version dépassée, note créée ailleurs) et la limite de taille ;
- l'ajout d'une réponse avec sa question, une seule fois, et les 404 ;
- la section « Note personnelle » de la note Obsidian ;
- la suppression avec la vidéo ;
- le passage par l'archive portable, aller et retour.
