# Lire et demander mieux — lot A : la vue « Lecture » de la transcription

| | |
|---|---|
| Statut | Livré (2026-12-11) |
| Origine | Feuille de route n° 4 : phase 5 (« Lire et demander mieux »), point « vue « Lecture » de la transcription : les lignes regroupées en paragraphes (par intervenant et par pause), avec les horodatages dans le texte et le temps de lecture » |
| Migration | aucune ; rien ne change côté serveur |

## Ce qui change pour l'utilisateur

- **Un choix « Lignes / Paragraphes »** dans l'onglet Transcription, avant « Corriger la transcription ». Le navigateur s'en souvient.
- **En « Paragraphes »**, les lignes se suivent comme un texte :
  - chaque paragraphe commence par son horodatage, sur lequel on clique pour lire à partir de là ;
  - le nom de l'intervenant n'apparaît que lorsqu'il change ;
  - le texte est en caractères de lecture, et non plus à chasse fixe.
- **Le temps de lecture** de la transcription est affiché à côté du choix (« Temps de lecture : 42 min »). Il est compté à 230 mots par minute.
- **Ce qui marche comme en lignes** :
  - la recherche et le passage d'un résultat à l'autre ;
  - le « Prochain doute » et les mots incertains ;
  - les personnes et lieux cliquables ;
  - la phrase en cours de lecture, surlignée et suivie.
- **Pendant les corrections**, la vue Lignes est imposée et le choix est grisé, car on corrige ligne par ligne. Les paragraphes reviennent à la fin des corrections.

## Le regroupement

Le regroupement se fait dans `frontend/lib/paragraphs.ts`, en une passe sur les lignes. Un nouveau paragraphe commence :
- quand l'intervenant change ;
- après un silence d'au moins 2 s entre deux lignes ;
- quand le paragraphe dépasse 600 caractères et que la ligne précédente finit une phrase ;
- dans tous les cas, au-delà de 1 200 caractères.

Le serveur n'est pas modifié : la page reçoit déjà le début et la fin de chaque ligne.

## Mesure sur 6 h

Le critère de la feuille de route : premier affichage en moins de 1 s, défilement sans saccade.

**Le banc d'essai**
- Une transcription de 8 000 lignes, environ 6 h : les lignes d'un enregistrement réel répétées.
- Elle est servie à la page à la place de la réponse de l'API, dans le navigateur de test (Chromium piloté par Playwright, au premier plan). Rien n'est écrit en base.

**Les résultats**

| | Ouverture de l'onglet (4 essais) | Défilement de tout le panneau en 120 images |
|---|---|---|
| Paragraphes (567) | 36 à 42 ms | médiane 3 ms par image, pire 6 ms |
| Lignes (vue existante) | 160 à 182 ms | médiane 3 ms, pire 7 ms |

**Ce qui rend la vue rapide**
- Chaque paragraphe est un composant mémorisé. Une mise à jour de la lecture ne redessine que le paragraphe quitté et celui où l'on entre, pas toute la transcription : c'est la règle d'`AGENTS.md`.
- La page fournit une nouvelle fonction de saut à chaque mise à jour de la lecture. Le composant la garde dans une référence, pour ne pas invalider cette mémoire.
- `content-visibility: auto` évite de mettre en page les paragraphes hors de l'écran.
  - **Revers mesuré** : ces paragraphes ont une hauteur estimée, et un saut lointain pouvait donc manquer sa cible. Sur 6 h, la dernière ligne restait hors de vue.
  - **La correction** : à la fin du défilement, la ligne est recalée si elle est à plus de 24 px de sa place (`scrollToRow`).
  - **Vérifié** : le suivi de la lecture, après des sauts à 20 s, 300 s, 600 s et à la fin, garde la ligne en vue, à 17 px au plus de sa place. Seule la dernière ligne fait exception : elle reste au bas du texte, car elle ne peut pas monter jusqu'au tiers du panneau.

La vue Lignes n'a pas été changée.

## Tests

`frontend/tests/paragraphs.test.mjs`, lancé par `frontend-tests`, couvre :
- les coupures par intervenant, par silence et par longueur ;
- que chaque ligne se trouve dans un seul paragraphe, et dans l'ordre ;
- les lignes sans horodatage ;
- le temps de lecture et son format ;
- 8 000 lignes regroupées en moins de 100 ms.

## Limites

- La correction se fait toujours ligne par ligne, en vue Lignes.
- La traduction reste en lignes : ses lignes sont déjà des paragraphes rédigés par le modèle.
- Les seuils (2 s, 600 et 1 200 caractères) n'ont été réglés que sur quelques enregistrements. Ce sont des constantes de `paragraphs.ts`.
