# Lire et demander mieux — lot F : les premiers pas

| | |
|---|---|
| Statut | Livré (2026-12-11) |
| Origine | Feuille de route n° 4 : phase 5 (« Lire et demander mieux »), point « premiers pas : une courte liste à cocher (importer, demander, renommer un intervenant, réviser) qui remplace l'assistant affiché une seule fois (`/bienvenue`), et disparaît quand elle est faite » |
| Migration | aucune : un réglage de plus dans la table `app_settings` (clé `first_steps`) |

## Ce que voit l'utilisateur

En haut de l'accueil, une carte « Premiers pas · 2 sur 4 » propose quatre choses à essayer :

| Étape | Cochée quand | Bouton |
|---|---|---|
| Importer une vidéo ou un fichier audio | la bibliothèque a une vidéo | aucun : le formulaire est juste en dessous |
| Poser une question | une question a été posée, sur une vidéo ou sur la bibliothèque | « Demander » → page Questions |
| Renommer un intervenant | un intervenant porte un nom | « Ouvrir une vidéo » → la dernière vidéo terminée, sinon la bibliothèque |
| Réviser un quiz | une question de quiz a reçu une réponse | « Réviser » → page Réviser |

- **Les étapes se cochent d'elles-mêmes**, d'après ce que contient la bibliothèque. Rien n'est à cocher à la main, et une étape faite avant cette version compte aussi.
- **La carte disparaît** quand les quatre étapes sont faites, ou dès que l'on clique sur « Masquer ». Ce choix est gardé par Sténo, pas par le navigateur : il vaut sur tous les appareils. Juste après « Masquer », un lien « Les afficher à nouveau » permet de revenir sur ce choix, tant que l'on reste sur la page.
- La liste se recalcule à chaque retour sur l'accueil et à la fin d'un import.

## Ce qui change pour l'assistant `/bienvenue`

La feuille de route parlait de remplacer l'assistant. Il est gardé pour l'installation, et seule sa fin change :

- ses trois premières étapes (services, téléchargement des modèles, accès réseau) sont indispensables après l'installeur Windows, et une liste de premiers pas ne les remplace pas ;
- c'est la découverte de l'application qui passe de l'assistant, vu une seule fois, à la liste de l'accueil, visible tant qu'elle n'est pas finie. L'étape « C'est prêt » annonce maintenant cette liste.

L'assistant et la liste ont chacun leur réglage (`onboarding`, `first_steps`). Une installation qui a déjà des vidéos ne voit jamais l'assistant, mais voit la liste, avec ses étapes déjà faites cochées.

## Comment

- `GET /settings/first-steps` renvoie `{"hidden": …, "steps": {"import", "ask", "rename", "review"}}`, et `PUT` change `hidden` (`backend/app/routes/access.py`, à côté de l'assistant). Chaque étape est une requête `EXISTS` limitée à une ligne : le coût ne dépend pas de la taille de la bibliothèque.
- Les questions comptées sont les messages de rôle `user`. Une réponse seule ne compte pas, ni un « Intervenant 1 » jamais renommé, ni une question de quiz jamais répondue.
- Interface : `frontend/components/FirstSteps.tsx` ; logique (ordre, liens, affichage) dans `frontend/lib/firstSteps.ts`.
- Tests : `backend/tests/test_first_steps.py` et `frontend/tests/firstSteps.test.mjs`.
