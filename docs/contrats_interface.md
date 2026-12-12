# Contrats d'interface

Ce document définit les interfaces entre les modules du projet : paramètres reçus, valeurs retournées et responsabilités de chaque module.

Les signatures publiques constituent le contrat d'intégration entre les membres de l'équipe. Toute modification doit être discutée et validée collectivement.

**Responsable : Tous · Jalon 3 (board Trello)**

---

# 1. Base de données — `src/database` (Youssef)

## Règles communes

- Chaque fonction reçoit `conn` (connexion ouverte par `get_connection()`) en premier paramètre.
- Aucune fonction ne fait `commit()` : l'appelant valide ou annule l'ensemble du bloc transactionnel.
- INSERT → renvoie l'identifiant créé (`int`).
- Lecture → renvoie un `dict`, une `list[dict]` ou `None` si aucun résultat.
- Les clés des dictionnaires correspondent aux colonnes du MLD.
- Les requêtes SQL utilisent exclusivement des paramètres liés. Les f-strings ne doivent jamais servir à construire des requêtes SQL.
- `ANALYSE_TOXICITE` et `EVALUER` sont alimentées par INSERT uniquement, jamais par UPDATE.

## `assureur_repository.py`

| Fonction | Retour | Utilisation |
|---|---|---|
| `get_or_create_assureur(conn, nom_assureur)` | `int` — id_assureur | workflow (Driss) |

## `produit_repository.py`

| Fonction | Retour | Utilisation |
|---|---|---|
| `get_or_create_produit(conn, id_assureur, nom_produit, famille=None)` | `int` — id_produit | workflow (Driss) |

## `document_repository.py`

| Fonction | Retour | Utilisation |
|---|---|---|
| `find_version_by_hash(conn, hash_contenu)` | `dict` ou `None` : id_version, id_document, type_document, reference, numero_version, id_produit | workflow : vérifier si le PDF est déjà connu |
| `get_version(conn, id_version)` | `dict` ou `None` (mêmes colonnes + `date_depot`) | workflow (`attach_cg`), cache (`is_cg_reusable`), API |
| `create_version(conn, id_produit, type_document, hash_contenu, reference=None, numero_version=None, date_effet=None)` | `int` — id_version | workflow : créer une version et réutiliser le DOCUMENT de même produit, type et référence |
| `find_cg(conn, id_produit, reference=None, numero_version=None)` | `list[dict]` | workflow : rechercher les CG candidates, de la plus récente à la plus ancienne |
| `link_versions(conn, id_version_source, id_version_cible, type_relation)` | `None` | workflow : relier le CP à la CG (`SE_REFERE_A`) |
| `get_cg_of_cp(conn, id_version_cp)` | `int` — id_version de la CG ou `None` | workflow, rapport |

## `section_repository.py`

| Fonction | Retour | Utilisation |
|---|---|---|
| `insert_section(conn, id_version, titre, niveau, ordre, page_debut, page_fin, id_section_parent=None)` | `int` — id_section | workflow : enregistrer la structure extraite par Ayoub |
| `list_sections(conn, id_version)` | `list[dict]` triées par ordre | rapport, API |

## `clause_repository.py`

| Fonction | Retour | Utilisation |
|---|---|---|
| `insert_clause(conn, id_section, texte, theme, ordre, reference=None)` | `int` — id_clause | workflow |
| `list_clauses(conn, id_version)` | `list[dict]` avec titre et page_debut de la section | matching (Amina), RAG (Driss) |
| `list_clauses_sans_analyse(conn, id_version, modele, version_prompt)` | `list[dict]` | analyze_pending (Imane) |

## `garantie_repository.py`

| Fonction | Retour | Utilisation |
|---|---|---|
| `insert_garantie(conn, id_version, libelle, type_garantie)` | `int` — id_garantie | workflow : enregistrer les garanties et options extraites du CP |
| `list_garanties(conn, id_version)` | `list[dict]` | matching (Amina) |

Les garanties et les options sont représentées par des libellés. Leur insertion utilise respectivement les types `GARANTIE` et `OPTION` de la table `GARANTIE`.

## `analysis_repository.py`

| Fonction | Retour | Utilisation |
|---|---|---|
| `save_analyse(conn, id_clause, modele, version_prompt, evaluations)` | `int` — id_analyse | analyze_pending (Imane) |
| `get_derniere_analyse(conn, id_clause)` | `dict` ou `None` : score, modele, version_prompt, date_analyse, evaluations | scoring (Amina), API |

`evaluations` contient exactement les six codes attendus :

```python
{
    "T01": ("NON", None),
    "T02": ("OUI", "justification"),
    # ...
}
```

Règles :

- Le score est calculé par la fonction à partir du nombre de réponses `OUI`.
- Le score ne peut donc pas être incohérent avec les évaluations.
- Une réponse `OUI` sans justification entraîne une `ValueError`.

## `rapport_repository.py`

| Fonction | Retour | Utilisation |
|---|---|---|
| `create_rapport(conn, id_version_cp, id_version_cg, niveau_risque, synthese, limites, selections)` | `int` — id_rapport | generate_report (Driss / Amina) |
| `get_dernier_rapport(conn, id_version_cp)` | `dict` avec la liste des clauses sélectionnées, leur statut, leur motif et leur dernière analyse, ou `None` | workflow (`process_cp`), API |
| `get_rapport_by_id(conn, id_rapport)` | `dict` complet (métadonnées assureur/produit/CG, clauses sélectionnées, `evaluations` T01–T06) ou `None` | API `GET /api/v1/rapport/{rapport_id}` |

`selections` :

```python
[
    (id_clause, "APPLICABLE", "motif"),
    # ...
]
```

---

# 2. Interface LLM — `src.llm.client.LLMClient`

La fonction `ask_json(prompt: str, schema: Type[BaseModel])` constitue le point d'entrée unique pour interagir avec le LLM dans le projet.

Le fournisseur et le modèle sont configurables dans le fichier `.env`.

La configuration actuellement utilisée est Mistral Large via l'API NVIDIA.

## Fonctionnement (Tâche 1)

1. **Entrée :** reçoit un texte (`prompt`) et une classe Pydantic (`schema`).
2. **Exécution :** demande au LLM de produire une réponse au format JSON correspondant au schéma attendu.
3. **Validation :** utilise Pydantic pour vérifier les clés et les types de données.
4. **Tolérance aux pannes :** en cas d'échec, une seconde tentative est effectuée. Si les deux tentatives échouent, la fonction retourne `None`.

Les modules métier ne doivent pas appeler directement le fournisseur LLM. Ils utilisent `ask_json()`.

---

# 3. Orchestration — `src/orchestration/workflow.py` (Driss)

## Rôle du module

`workflow.py` orchestre les étapes du diagramme de séquence (`architecture.html`, §2).

Il coordonne les différents modules sans contenir directement :

- Les requêtes SQL.
- Les prompts d'extraction ou d'analyse.
- Le calcul du score de toxicité.
- La logique interne des repositories.

Il appelle les fonctions des autres modules dans le bon ordre.

## Fonctions du parcours

| Signature | Retour | Rôle |
|---|---|---|
| `process_cp(pdf_path)` | `ResultatParcours` (`rapport` ou `cg_requise`) | Traiter un CP et générer un rapport ou demander la CG |
| `attach_cg(id_version_cp, pdf_path, *, reference_attendue=None, version_attendue=None)` | `ResultatParcours` (`rapport`) | Traiter la CG déposée après une demande |
| `process_cg(pdf_path, *, identite=None)` | `ResultatParcours` (`cg_analysee`) | Analyser une CG seule, en mode corpus |
| `generate_report(id_version_cp, *, cg_incertaine=True)` | `int` — id_rapport | Générer le rapport après liaison de la CG au CP |
| `choose_cg(id_version_cp, id_version_cg)` | `ResultatParcours` (`rapport`) | Générer le rapport après choix manuel d'une CG déjà enregistrée |
| `find_cg_for_cp(conn, id_produit, reference=None, numero_version=None)` | `RechercheCG` | Rechercher les CG candidates dans Oracle (Tâche 2, interne) |

## Recherche et choix de la CG

Après extraction des informations du CP, le workflow recherche sa CG dans Oracle.

Trois cas sont possibles.

### Cas (a) — CG trouvée et analyse réutilisable

- Le rapport est généré sans nouvel appel au LLM pour réanalyser les clauses.
- `cas_cg = REUTILISABLE`.

### Cas (b) — CG trouvée, mais analyse absente ou obsolète

- Les clauses nécessitant une analyse sont analysées.
- Le rapport est ensuite généré.
- `cas_cg = A_REANALYSER`.

### Cas (c) — CG introuvable ou correspondance insuffisamment fiable

- Le workflow renvoie `cg_requise`.
- La réponse contient les candidats possibles pour un choix manuel.
- La liste des candidats est vide si le produit ne possède aucune CG en base.

## Réponse `cg_requise`

La réponse contient les champs suivants :

| Champ | Description |
|---|---|
| `motif` | Raison pour laquelle le workflow ne peut pas sélectionner automatiquement la CG |
| `candidats` | Liste des CG proposées à l'utilisateur pour un choix manuel |
| `attendu` | Informations annoncées par le CP : assureur, produit, reference_cg, version_cg |

### Valeurs possibles de `motif`

- `cg_introuvable` : le produit ne possède aucune CG en base.
- `plusieurs_candidates` : plusieurs CG correspondent et nécessitent un choix manuel.
- `aucune_correspondance_fiable` : des CG existent pour ce produit, mais aucune ne correspond suffisamment aux informations du CP.
- `cg_non_structuree` : la CG existe en base, mais ses clauses ne sont pas enregistrées. Le PDF doit être redéposé.

### Règles complémentaires

- `deja_traite = true` si le même PDF a déjà été traité et que son rapport existe. Le workflow renvoie alors le rapport existant sans recommencer le traitement.
- Une CG appartenant à un autre assureur ou à un autre produit est toujours refusée.
- Un CP ne peut avoir qu'une seule CG liée. Le comportement actuel refuse l'ajout d'une autre CG si une relation existe déjà.
- Le format définitif du JSON de l'API est décidé par Driss. Il pourra reprendre les champs `statut` (`rapport` ou `cg_requise`), `cas_cg`, `motif`, `candidats`, `attendu` et `id_rapport`.

## Intégration de l'anonymisation (Tâche 6)

Avant les appels au LLM, le workflow utilise :

```python
privacy.remove_personal_data(texte)
```

L'anonymisation est appliquée aux textes utilisés pour :

- La classification du document.
- L'extraction de l'identité d'une CG.
- L'extraction des informations d'un CP.
- L'extraction de la structure d'une CG.

Les fonctions de validation reçoivent le texte anonymisé utilisé pour l'extraction afin de vérifier la cohérence entre le résultat du LLM et son texte source.

Le workflow reste responsable de l'orchestration et de la gestion des erreurs. La logique d'anonymisation reste dans `src/structuration/privacy.py`.

---

# 4. Contrats entre modules

Les appels sont effectués sous la forme :

```python
module.fonction(...)
```

Les interfaces ci-dessous décrivent les fonctions prévues et les contrats utilisés par les modules.

## A. Fonctions prévues dans les cartes

| Responsable | Fonction | Entrée → sortie attendue | Utilisation |
|---|---|---|---|
| Ayoub (T4) | `extractor.extract_cp(texte)` | Texte du CP → `CPExtracted` | Identifier l'assureur, le produit, la référence CG, la version, les garanties et les options |
| Ayoub (T5) | `extractor.extract_structure(texte)` | Texte de la CG → `list[SectionExtracted]` | Extraire la structure de la CG |
| Imane (T4) | `classifier.analyze_pending(id_version_cg)` | ID de la version CG → aucune valeur de retour attendue | Analyser les clauses dont l'analyse est absente ou doit être actualisée |

## Format attendu de `extract_structure(texte)`

Chaque section contient :

- `titre`
- `niveau`
- `ordre`
- `page_debut`
- `page_fin`
- `clauses`
- `sous_sections`

Chaque clause contient :

- `texte`
- `theme`
- `ordre`
- `reference`

Les sections peuvent contenir récursivement des sous-sections.

## B. Fonctions complémentaires

| Responsable | Fonction | Entrée → sortie attendue | Utilisation |
|---|---|---|---|
| Youssef (T6) | `ingest.ingest_pdf(pdf_path)` | Chemin du PDF → `{"texte", "hash_contenu"}` | Extraire le texte et identifier les documents connus |
| Ayoub (T3) | `doc_type.detect_document_type(texte)` | Texte extrait → `{"type_document", "confiance"}` | Classifier le document |
| Ayoub (T6) | `validator.validate_cp(cp, texte)` | Extraction CP et texte → `list[str]` | Vérifier la cohérence des informations extraites |
| Ayoub (T6) | `validator.validate_structure(sections, texte)` | Structure extraite et texte → `list[str]` | Vérifier la cohérence des sections et clauses |
| Ayoub (T6) | `privacy.remove_personal_data(texte)` | Texte du CP ou de la CG → texte anonymisé | Masquer les données personnelles détectées avant l'appel au LLM |
| Imane (T5) | `cache.is_cg_reusable(conn, id_version_cg)` | Connexion et ID de version CG → `bool` | Vérifier si les analyses existantes sont réutilisables |
| Amina (T2/T7, rapprochement) | `matching.select_clauses(conn, id_version_cp, id_version_cg, *, mode="hybride", ...)` | Connexion et IDs des versions CP et CG → `[(id_clause, statut, motif)]` | Déterminer les clauses à inclure dans le rapport (mots-clés + sémantique ChromaDB) |
| Driss (T3, score) | `scoring.build_report(conn, id_version_cp, id_version_cg, selections, *, cg_incertaine=False)` | Données du CP, de la CG et sélections → `{"niveau_risque", "synthese", "limites", ...}` | Construire le contenu du rapport |

### Précisions concernant `detect_document_type`

La fonction reçoit le texte déjà extrait du document. L'extraction du texte des deux premières pages est effectuée en amont.

Les types de documents autorisés sont :

- `CP`
- `CG`
- `AVENANT`
- `ANNEXE`
- `NOTICE`

La fonction renvoie le type détecté et le niveau de confiance.

Une erreur est levée lorsque la confiance est insuffisante ou lorsque le type détecté ne peut pas être déterminé de manière fiable.

Le paramètre `type_attendu` ne fait pas partie de la signature actuelle documentée ici. Son éventuelle introduction devra être accompagnée d'une modification de l'implémentation et de tests.

## C. Fonctions supplémentaires de structuration

### `extractor.extract_cg_identity(texte)`

**Responsable : Ayoub**

Entrée :

- Texte anonymisé d'une CG.

Sortie :

- Un objet `CGIdentityExtracted`.

Champs retournés :

- `assureur`
- `produit`
- `reference`
- `numero_version`

Objectif : extraire l'identité de la CG indépendamment de l'extraction de sa structure.

### `validator.validate_cg_identity(identite, texte)`

**Responsable : Ayoub**

Entrée :

- Identité extraite de la CG.
- Texte anonymisé de la CG.

Sortie :

- `list[str]` contenant les problèmes détectés.
- Une liste vide signifie que la validation est réussie.

Objectif : vérifier que les informations d'identité extraites sont présentes et cohérentes avec le texte source.

### `document_repository.get_version(conn, id_version)`

**Responsable : Youssef**

Implémentée dans `src/database/document_repository.py` : retourne le dictionnaire complet de la version (avec `id_document`, `type_document`, `reference`, `numero_version`, `date_effet`, `hash_contenu`, `date_depot`, `id_produit`) ou `None`.

### `scoring.build_report(conn, id_version_cp, id_version_cg, selections, *, cg_incertaine=False)`

**Responsable : Driss**

Implémentée dans `src/report/scoring.py` : interroge Oracle (`clause_repository`, `section_repository`, `analysis_repository`), appelle `calculer_rapport_scoring(...)`, et retourne `{"niveau_risque", "synthese", "limites", "score_moyen_clauses", "nb_clauses_totales", "nb_clauses_prioritaires", "pourcentage_prioritaires", "limites_liste"}`.

---

## D. Intégration réelle de l'API FastAPI (`src/api/main.py` & `src/api/chat_routes.py`)

En mode réel (`DEMO_MODE=false`, valeur par défaut), l'API est branchée directement sur Oracle, le workflow LangGraph, le RAG ChromaDB et `sql/analytics/` :

- `POST /api/v1/cp` : valide et sauvegarde le PDF dans `settings.upload_dir`, appelle `workflow.process_cp(pdf_path)`, retourne `{status, statut, cp_id, rapport_id, motif, assureur, produit, reference_cg, version_cg, candidates, cg_recommandees}`.
- `POST /api/v1/cp/{cp_id}/cg` (et `/cg/upload`) : accepte JSON `{cg_id}` (`workflow.choose_cg`) ou `multipart/form-data` PDF (`workflow.attach_cg`), retourne `{statut, status, rapport_id, cp_id, cg_id, cas_cg}`.
- `GET /api/v1/rapport/{rapport_id}` : lit `rapport_repository.get_rapport_by_id` et retourne le rapport enrichi (métadonnées, `synthese`, métriques, `top_clauses` avec critères `T01`–`T06`, `limites`).
- `GET /api/v1/stats/analytics` (et `/insurers`, `/criteria`, `/themes`) : exécute `sql/analytics/toxicity_by_*.sql` sur Oracle avec filtres optionnels `assureur` et `produit`.
- `POST /api/v1/chat` (et `POST /chat`) : résout `id_version_cg` depuis `id_rapport` ou `cp_id` en base, exécute `chatbot.answer_question` (avec indexation paresseuse si besoin), et retourne `{mode, reponse, trouve, citations}`.

---

# 5. Structuration des contrats — `src.structuration.schemas` (Ayoub · Tâche 2)

## Objectif

Définir les schémas Pydantic qui encadrent les données extraites par le LLM à partir des Conditions Particulières (CP) et des Conditions Générales (CG).

Les schémas constituent le contrat de sortie attendu par les fonctions d'extraction. Ils garantissent la validation des types, des champs et des valeurs autorisées.

Tous les schémas héritent de `StrictSchema`, qui interdit les champs supplémentaires avec :

```python
model_config = ConfigDict(extra="forbid")
```

## 5.1. `CPExtracted`

Représente les informations extraites des Conditions Particulières.

| Champ | Type | Description |
|---|---|---|
| `assureur` | `str` | Nom de l'assureur |
| `produit` | `str` | Nom du produit d'assurance |
| `reference_cg` | `str \| None` | Référence des Conditions Générales associées |
| `version_cg` | `str \| None` | Numéro de version des Conditions Générales |
| `garanties` | `list[str]` | Liste des libellés des garanties |
| `options` | `list[str]` | Liste des libellés des options |

Les champs `garanties` et `options` sont des listes de libellés. Ils ne contiennent pas d'identifiants Oracle.

## 5.2. `CGIdentityExtracted`

Représente l'identité d'une Conditions Générales.

| Champ | Type | Description |
|---|---|---|
| `assureur` | `str` | Nom de l'assureur |
| `produit` | `str` | Nom du produit |
| `reference` | `str \| None` | Référence de la CG |
| `numero_version` | `str \| None` | Numéro de version de la CG |

Ce schéma est utilisé par `extractor.extract_cg_identity(texte)`.

## 5.3. `SectionExtracted`

Représente une section ou une sous-section extraite des Conditions Générales.

| Champ | Type | Description |
|---|---|---|
| `titre` | `str \| None` | Titre de la section |
| `niveau` | `int` | Niveau hiérarchique, valeur par défaut : `1` |
| `ordre` | `int` | Ordre de la section dans le document |
| `page_debut` | `int \| None` | Première page de la section |
| `page_fin` | `int \| None` | Dernière page de la section |
| `clauses` | `list[ClauseExtracted]` | Liste des clauses appartenant à la section |
| `sous_sections` | `list[SectionExtracted]` | Liste récursive des sous-sections |

Les pages sont validées lorsque les deux valeurs sont renseignées : `page_fin` doit être supérieure ou égale à `page_debut`.

## 5.4. `ClauseExtracted`

Représente une clause extraite d'une section des Conditions Générales.

| Champ | Type | Description |
|---|---|---|
| `reference` | `str \| None` | Référence de la clause |
| `texte` | `str` | Texte de la clause |
| `theme` | `ClauseTheme` | Thème appartenant à la liste fermée |
| `ordre` | `int` | Ordre de la clause dans sa section |

### Valeurs autorisées pour `ClauseTheme`

- `garanties`
- `exclusions`
- `resiliation`
- `franchise`
- `obligations`
- `indemnisation`
- `delai_de_carence`
- `autre`

## Règles communes aux schémas

- Les schémas héritent de `StrictSchema`.
- Les champs supplémentaires sont interdits.
- Les identifiants Oracle (`id_document`, `id_version`, `id_section`, `id_clause`, etc.) ne sont pas générés par le LLM.
- Les identifiants sont générés par Oracle lors de l'insertion en base.
- Les données personnelles ne font pas partie des champs des schémas d'extraction.
- Les garanties et les options sont représentées par des listes de libellés.
- Les références et versions absentes peuvent être représentées par `None`.

---

# 6. Extraction des données — `src.structuration.extractor` (Ayoub · Tâches 4 et 5)

## `extract_cp(texte)`

Entrée :

- Texte anonymisé des Conditions Particulières.

Sortie :

- Objet `CPExtracted`.

Traitement :

1. Vérifier que le texte n'est pas vide.
2. Charger le prompt d'extraction CP.
3. Appeler `ask_json()` avec le schéma `CPExtracted`.
4. Vérifier que le résultat est valide.
5. Vérifier que l'assureur et le produit sont renseignés.

En cas d'échec, une erreur d'extraction est levée.

## `extract_structure(texte)`

Entrée :

- Texte anonymisé des Conditions Générales.

Sortie :

- `list[SectionExtracted]`.

Traitement :

1. Vérifier que le texte est exploitable.
2. Découper le document en blocs de quatre pages.
3. Utiliser le prompt de structuration CG.
4. Extraire les sections, sous-sections et clauses de chaque bloc.
5. Fournir le contexte du bloc précédent lors du traitement du bloc suivant.
6. Regrouper les sections extraites dans l'ordre de traitement.

Les numéros de pages doivent correspondre aux marqueurs de pages présents dans le texte.

**Limite actuelle :** le contexte entre les blocs aide à comprendre la continuité du document, mais les sections qui se poursuivent d'un bloc à l'autre ne sont pas automatiquement fusionnées. Une fusion automatique devra être définie et testée séparément pour éviter de regrouper des sections distinctes portant le même titre.

## `extract_cg_identity(texte)`

Entrée :

- Texte anonymisé des Conditions Générales.

Sortie :

- Objet `CGIdentityExtracted`.

Cette fonction extrait l'assureur, le produit, la référence et le numéro de version de la CG.

---

# 7. Classification des documents — `src.structuration.doc_type` (Ayoub · Tâche 3)

## Fonction

```python
detect_document_type(texte)
```

Entrée :

- Texte extrait des deux premières pages du document.

Sortie :

```python
{
    "type_document": "CP",
    "confiance": 0.95
}
```

Les valeurs possibles de `type_document` sont :

- `CP`
- `CG`
- `AVENANT`
- `ANNEXE`
- `NOTICE`

Le niveau de confiance est utilisé pour déterminer si la classification est suffisamment fiable.

Une erreur est levée lorsque :

- Le texte est vide ou inexploitable.
- Le type ne peut pas être déterminé.
- La confiance est inférieure au seuil défini.

Le seuil actuellement utilisé est `0.75`.

---

# 8. Validation des extractions — `src.structuration.validator` (Ayoub · Tâche 6)

## Objectif

Vérifier que les informations extraites par le LLM sont cohérentes avec le texte source avant leur enregistrement en base de données.

Les fonctions de validation retournent une liste de problèmes.

- Liste vide : validation réussie.
- Liste non vide : problèmes détectés.

Le workflow utilise `_exiger_valide()` pour rejeter un document lorsque des problèmes sont détectés.

## `validate_cp(cp, texte)`

Entrée :

- Objet `CPExtracted`.
- Texte anonymisé du CP.

Sortie :

- `list[str]`.

Contrôles :

- Présence de l'assureur.
- Présence du produit.
- Cohérence des références et versions lorsqu'elles sont renseignées.

## `validate_structure(sections, texte)`

Entrée :

- Liste de sections extraites.
- Texte anonymisé de la CG.

Sortie :

- `list[str]`.

Contrôles :

- Présence des titres de sections dans le texte.
- Cohérence des numéros de pages.
- Validité des intervalles de pages.
- Présence des clauses extraites dans le texte.
- Validation récursive des sous-sections.

## `validate_cg_identity(identite, texte)`

Entrée :

- Objet `CGIdentityExtracted`.
- Texte anonymisé de la CG.

Sortie :

- `list[str]`.

Contrôles :

- Présence de l'assureur.
- Présence du produit.
- Présence de la référence lorsqu'elle est renseignée.
- Présence du numéro de version lorsqu'il est renseigné.

---

# 9. Protection des données personnelles — `src.structuration.privacy` (Ayoub · Tâche 6)

## Objectif

Réduire l'exposition des données personnelles avant l'envoi des textes au LLM.

## Fonction publique

```python
remove_personal_data(texte: str) -> str
```

Entrée :

- Texte du CP ou de la CG.

Sortie :

- Texte anonymisé.

## Données ciblées

L'implémentation actuelle détecte notamment :

- Les adresses e-mail.
- Certains numéros de téléphone.
- Certains identifiants numériques.
- Les valeurs de champs personnels explicitement identifiés, tels que :
  - Nom et prénom.
  - Adresse personnelle.
  - Domicile.
  - Téléphone et portable.
  - Courriel.
  - Date et lieu de naissance.
  - CIN et CNIE.
  - Passeport.
  - Numéro de sécurité sociale.

Les valeurs détectées sont remplacées par :

```text
[DONNEE_PERSONNELLE_MASQUEE]
```

## Règles

- La fonction reçoit une chaîne de caractères.
- Un texte vide est retourné tel quel.
- Un type d'entrée incorrect entraîne une `TypeError`.
- Les informations professionnelles qui ne correspondent pas aux motifs personnels détectés sont conservées.

**Limite importante :** l'anonymisation repose sur des expressions régulières et des motifs connus. Elle ne garantit pas la détection de toutes les données personnelles, notamment les noms ou adresses apparaissant librement dans une phrase. Elle ne doit donc pas être présentée comme une anonymisation exhaustive ni comme une garantie complète de conformité RGPD.

---

# 10. Tests et validation

Les tests sont principalement regroupés dans :

```text
tests/test_structuration.py
```

Les tests couvrent notamment :

- La validation des schémas Pydantic.
- Le rejet des champs supplémentaires.
- Le rejet des thèmes non autorisés.
- La validation des intervalles de pages.
- La classification des cinq types de documents.
- Le rejet des classifications de confiance insuffisante.
- La gestion des erreurs du LLM.
- L'extraction des CP.
- L'extraction de la structure des CG.
- Le traitement de plusieurs blocs (Chunks).
- La validation des informations extraites.
- L'anonymisation des données personnelles.

## Résultats des tests

### Tests ciblés

Les résultats ciblés obtenus précédemment comprennent notamment :

- 7 tests de classification et de schémas lors d'une exécution ciblée.
- 7 tests relatifs à `remove_personal_data`.

Ces résultats correspondent à des exécutions ciblées et ne doivent pas être additionnés automatiquement comme s'il s'agissait d'une seule exécution.

### Tests complets du projet

Dernière exécution complète :

```text
96 passed, 3 skipped, 1 warning
```

- 96 tests réussis.
- 3 tests ignorés.
- 0 test échoué.

Les tests ignorés concernent des tests d'intégration Oracle nécessitant des données de référence spécifiques.

Un avertissement de collecte Pytest concerne la classe `TestSchema` dans `tests/test_llm.py`, qui possède un constructeur `__init__`.

Ces résultats correspondent à la dernière exécution complète connue et devront être actualisés après toute nouvelle modification.

---

# 11. Règles d'intégration entre les membres de l'équipe

Pour éviter les conflits :

1. Chaque responsable conserve la responsabilité de son module.
2. Les signatures publiques ne sont pas modifiées sans accord.
3. Les modules communiquent par leurs fonctions publiques et les schémas définis.
4. Les modules d'extraction ne réalisent pas directement d'opérations SQL.
5. Les repositories ne réalisent pas d'appels au LLM.
6. Le workflow orchestre les opérations sans dupliquer la logique métier des autres modules.
7. Les modifications doivent être accompagnées de tests.
8. Les fichiers `.env`, les clés API et les documents PDF réels ne doivent pas être envoyés sur Git.
9. Toute évolution d'une interface doit être communiquée aux membres concernés avant son intégration.

---

# 12. Décisions restant à valider collectivement

1. **CP sans référence ni version, produit à une seule CG :** retenir la CG comme non confirmée ou demander une confirmation explicite à l'utilisateur.
2. **Choix manuel :** utiliser `choose_cg` parmi les candidats déjà enregistrés ou imposer le dépôt du PDF.
3. **Une seule CG par CP :** conserver le refus si une autre CG est déjà liée.
4. **Fusion des sections entre Chunks :** définir une règle fiable permettant de reconnaître une section continue sans fusionner des sections distinctes.
5. **Identité de CG :** conserver `extract_cg_identity()` comme fonction distincte ou intégrer l'extraction de l'identité à une autre fonction.
6. **Incertitude du rapport :** intégrer `cg_incertaine` dans `scoring.build_report()` ou laisser le workflow compléter les limites du rapport.

Toute décision modifiant un contrat doit être validée par les responsables des modules concernés avant modification du code.

---

# Tâche 1 — Maquettes des écrans et contrats JSON de l’API

Cette section complète les contrats intermodules ci-dessus pour décrire le contrat HTTP effectivement exposé à l’interface React dans l’état courant du dépôt. Elle ne remplace ni ne modifie les contrats Database, LLM, Orchestration, Workflow ou Structuration des sections précédentes. Pour le détail des repositories et du modèle de domaine, voir §1, §3, §4 et §5. Pour les fonctions Python prévues dans les cartes, voir §4.

## T1.1. Statut et périmètre d’exécution

| Élément | Statut actuel | Précision |
|---|---|---|
| `GET /health` | Implémenté | Vérifie que le processus HTTP répond; ne sonde pas Oracle ni les services NLP/RAG. |
| Dépôt CP | Implémenté en mode démo | Valide le type, la taille et la signature du PDF, mais les métadonnées sont estimées à partir du nom du fichier. Pas d’extraction du contenu par le workflow. |
| Association CP–CG | Partiel / mode démo | Accepte le `cg_id` et génère un rapport local; aucun catalogue réel ni contrôle de correspondance assureur/produit/version n’est consulté par cette route. |
| Rapport | Implémenté en mode démo | Scoring déterministe Python, appliqué aux clauses de démonstration stockées en mémoire, pas au PDF fourni. |
| Analytics | Implémenté en mode démo | Réponse statique; les filtres assureur et produit sont appliqués côté React. Pas d’agrégation Oracle ni de paramètres de filtre API. |
| Chat | Implémenté en mode démo | Réponse prédéfinie sélectionnée par mots-clés; ce n’est pas le RAG décrit au §4 et la citation n’est pas vérifiée dans le PDF. |
| Oracle, extraction réelle et RAG | À intégrer aux routes HTTP | Les contrats de modules et de workflow détaillés plus haut restent la référence métier pour ce raccordement. |

Les CP, CG sélectionnées et rapports des routes démo sont conservés en mémoire du processus. Ils ne sont ni persistants ni partagés entre instances. Toutes les réponses métier de démonstration ajoutent `mode: "demo"` afin que l’interface puisse afficher cette limite.

## T1.2. Origines CORS et conventions d’erreur

Le middleware CORS autorise par défaut les origines exactes `http://localhost:3000`, `http://localhost:5173` et `http://127.0.0.1:5173`. La variable `FRONTEND_ORIGINS`, si définie, remplace cette liste par des origines séparées par des virgules; les jokers et origines mal formées sont refusés au démarrage. Les méthodes autorisées sont `GET`, `POST`, `OPTIONS`; les en-têtes autorisés sont limités à `Content-Type`; les credentials ne sont pas activés.

Les erreurs explicites de route suivent le format `{"detail":"message"}`. Les erreurs de validation de corps et de paramètres FastAPI retournent `422` avec le format de validation FastAPI. Une erreur serveur non gérée retourne `500`; aucune réponse métier de repli n’est définie par un gestionnaire global dans `src/api/main.py`.

Le dépôt CP et le dépôt optionnel de CG multipart acceptent le MIME `application/pdf`, une taille maximale de 25 MiB (26 214 400 octets) et une signature `%PDF-` dans les 1 024 premiers octets. Les codes liés aux fichiers sont `400` pour le MIME ou le contenu invalide et `413` en cas de dépassement de taille.

## T1.3. Endpoints HTTP disponibles

| Méthode | URL | Écran consommateur | Statut |
|---|---|---|---|
| `GET` | `/health` | Contrôle technique préalable éventuel | Implémenté |
| `POST` | `/api/v1/cp` | Écran 1 — Dépôt CP | Implémenté en mode démo |
| `POST` | `/api/v1/cp/{cp_id}/cg` | Écran 2 — Association CG / démarrage analyse | Partiel, rapport de démonstration |
| `GET` | `/api/v1/rapport/{rapport_id}` | Écran 3 — Rapport et données BI/chat intégrées | Implémenté en mode démo |
| `GET` | `/api/v1/stats/analytics` | Écran 4 — Dashboard BI (également affiché sur l’écran de rapport) | Implémenté en mode démo |
| `POST` | `/api/v1/chat` | Écran 4 — Chat, intégré à l’écran de rapport actuel | Implémenté par réponse déterminée par mots-clés |

Les URLs et méthodes sont celles codées dans `src/api/main.py` et consommées par `frontend/src/api/client.js`. La racine `/api/v1/stats` sans suffixe `/analytics` n’est pas la route définie dans le backend courant.

## T1.4. Données nécessaires pour les quatre écrans

### Écran 1 — Dépôt CP

L’interface transmet le PDF via `uploadCp(file)` dans un formulaire multipart; le nom du champ doit être `file`. Le navigateur vérifie également l’extension/MIME PDF avant l’envoi. Après succès, l’écran utilise `cp_id`, `filename`, `metadonnees`, `garanties_souscrites` et le premier élément de `cg_recommandees` pour alimenter l’étape 2. Les champs de métadonnées renvoyés sont `assureur`, `type_assurance`, `formule` et `date_effet`.

**Requête** — corps `multipart/form-data` (champ `file` obligatoire) :

```http
POST /api/v1/cp
Content-Type: multipart/form-data
```

**Réponse 200 réelle du mode démo — exemple :**

```json
{
  "statut": "cg_requise",
  "cp_id": "CP-2026-001",
  "filename": "axa_habitation.pdf",
  "mode": "demo",
  "metadonnees": {
    "assureur": "AXA",
    "type_assurance": "Habitation",
    "formule": "Confort Plus",
    "date_effet": "2026-01-01"
  },
  "garanties_souscrites": ["Vol", "Incendie", "Dégâts des eaux", "Responsabilité civile"],
  "cg_recommandees": [
    {
      "cg_id": "CG-AXA-HABITATION-2025",
      "titre": "Conditions Générales Habitation 2025 — V2",
      "score_match": 0.98,
      "nb_pages": 42,
      "date_revision": "2025-01-15"
    }
  ]
}
```

Tous les champs de cette réponse sont actuellement présents dans l’objet renvoyé. Le nom de fichier est l’entrée utilisée par l’heuristique pour assureur et produit (valeurs par défaut AXA/Habitation); les garanties, formule, date, score, nombre de pages et révision sont des valeurs démo. Ils ne sont pas extraits ou confirmés par lecture du PDF. Les identifiants sont séquentiels dans la mémoire du processus.

**Erreurs :** `400` MIME différent de `application/pdf` (`Le fichier doit être un PDF`) ou signature absente/invalide; `413` fichier supérieur à 25 MiB; `422` champ `file` manquant/requête invalide; `500` erreur interne non gérée.

### Écran 2 — Appariement et sélection CG

L’écran affiche le résumé CP, la CG recommandée (`cg_recommandees[]`) et son score, puis permet de confirmer un identifiant. Les alternatives secondaires actuellement visibles dans `Step2SelectionCG.jsx` sont construites dans le frontend; elles ne sont pas renvoyées par un catalogue API et ne sont pas contrôlées par le backend. Le bouton de confirmation appelle `associateCg(cp.cp_id, selectedCgId)` en JSON.

**Requête JSON (champs obligatoires) :**

```http
POST /api/v1/cp/CP-2026-001/cg
Content-Type: application/json
```

```json
{
  "cg_id": "CG-AXA-HABITATION-2025"
}
```

**Réponse 200 :**

```json
{
  "statut": "succes",
  "rapport_id": "RAP-2026-001",
  "mode": "demo"
}
```

Pour la forme JSON, `cg_id` est obligatoire et doit être une chaîne non vide. Le backend accepte aussi `multipart/form-data` en alternative: dans ce cas, `cg_id` et `file` sont tous deux facultatifs; si `cg_id` manque, la route reprend le nom du fichier fourni ou utilise `CG-DEMO`. Un éventuel PDF CG est validé mais son contenu n’est pas utilisé. Ce chemin multipart n’est pas celui utilisé par le frontend actuel. La route ne vérifie pas qu’un identifiant CG existe ni qu’il correspond à l’assureur/produit du CP.

**Erreurs :** `404` CP inconnu dans l’instance courante (`Contrat CP introuvable dans cette session API.`); `415` content-type non pris en charge; `400` MIME/signature PDF invalide sur le chemin multipart ou identifiant final vide; `413` PDF multipart trop volumineux; `422` corps JSON invalide ou `cg_id` manquant/vide; `500` erreur interne non gérée.

### Écran 3 — Rapport

Après association réussie, `App.jsx` conserve `rapport_id`, bascule à l’écran rapport, et `Step3Rapport.jsx` déclenche `GET /api/v1/rapport/{rapport_id}`. Le composant affiche le niveau global, la moyenne sur 6, le nombre total et prioritaire de clauses, les clauses du tableau `top_clauses`, toutes les chaînes de `limites` et l’avertissement juridique. Chaque clause expose `categorie`, `score`, `extrait`, `page`, `id_clause` et `explication`. La provenance CP/CG est fixée visuellement à « CG » dans le composant; ce n’est pas un champ de la réponse clause.

**Réponse 200 réelle du mode démo — forme représentative :**

```json
{
  "score_moyen_clauses": 0.8,
  "nb_clauses_totales": 10,
  "nb_clauses_prioritaires": 2,
  "pourcentage_prioritaires": 20.0,
  "niveau_risque_global": "MODERE",
  "top_clauses": [
    {
      "id_clause": "a-01",
      "categorie": "garantie",
      "score": 2,
      "extrait": "L’assuré doit déclarer tout sinistre dans les délais indiqués, sous peine de limitation de la garantie.",
      "page": 14,
      "explication": "Le délai de déclaration est susceptible de produire une déchéance sans tenir compte de la cause du retard."
    },
    {
      "id_clause": "a-02",
      "categorie": "garantie",
      "score": 1,
      "extrait": "L’assuré doit déclarer tout sinistre dans les délais indiqués, sous peine de limitation de la garantie.",
      "page": 18,
      "explication": "La rédaction ne prévoit pas d’aménagement explicite pour une situation de vulnérabilité."
    }
  ],
  "limites": [
    "Le score d’une clause est le nombre de réponses OUI parmi T01 à T06 (0 à 6) ; le rapport est un outil d’aide au repérage et ne constitue pas un avis juridique.",
    "Le risque global repose sur la proportion de clauses prioritaires : FAIBLE sous 10 %, MODÉRÉ de 10 % à moins de 25 %, ÉLEVÉ à partir de 25 %.",
    "Données de démonstration générées localement ; elles ne proviennent pas du contrat fourni."
  ],
  "mode": "demo",
  "cp_id": "CP-2026-001",
  "cg_id": "CG-AXA-HABITATION-2025"
}
```

Le contrat du rapport est défini par `src/report/scoring.py`; les champs ci-dessus sont présents dans le rapport JSON. `niveau_risque_global` vaut `FAIBLE`, `MODERE` ou `ELEVE`. Les seuils et règles de score sont ceux de §4 « Contrats entre modules » et de `src/report/scoring.py` : ils ne sont pas recalculés côté React. La réponse démo contient normalement 10 clauses applicables, 2 prioritaires, 20 % et le niveau MODERE. Le texte d’extrait est généré localement; le fait qu’il soit montré comme citation ne signifie pas qu’il provient du fichier téléversé.

**Erreurs :** `404` rapport absent de la mémoire courante (`Rapport introuvable ; lancez d’abord une analyse.`); `500` erreur interne non gérée. En cas d’échec réseau côté frontend, `Step3Rapport` utilise des données de démo locales.

### Écran 4 — Dashboard BI et chatbot

Cet écran fonctionnel est actuellement intégré sous l’écran de rapport: `Step3Rapport.jsx` place `DashboardBI` et `ChatPanel` dans une grille côte à côte. `DashboardBI` appelle les analytics et filtre localement par assureur (`Tous`, `AXA`, `Allianz`, `Generali`, `MAIF`) et produit (`Tous`, `Habitation`, `Auto`, `Santé`, `Vie`). `ChatPanel` requiert le `cp_id` courant pour envoyer une question.

#### Analytics

**Requête :** `GET /api/v1/stats/analytics` sans corps ni paramètres. Les champs racine sont `mode`, `clauses_par_assureur[]`, `signaux_par_critere[]`, `anomalies_par_theme[]`.

**Réponse 200 — premiers éléments du jeu de démonstration :**

```json
{
  "mode": "demo",
  "clauses_par_assureur": [
    {"assureur": "AXA", "produit": "Habitation", "prioritaires": 18, "total": 100}
  ],
  "signaux_par_critere": [
    {"critere": "T01", "label": "Transparence", "oui": 24, "assureur": "AXA", "produit": "Habitation"}
  ],
  "anomalies_par_theme": [
    {"theme": "Habitation", "anomalies": 42, "assureur": "AXA", "produit": "Habitation"}
  ]
}
```

Les tableaux complets comprennent les assureurs AXA, Allianz, Generali, MAIF et les produits Habitation, Auto, Santé, Vie. Les objets `clauses_par_assureur` ont `assureur`, `produit`, `prioritaires`, `total`; `signaux_par_critere` a `critere`, `label`, `oui`, `assureur`, `produit`; `anomalies_par_theme` a `theme`, `anomalies`, `assureur`, `produit`. Tous sont statiques. L’endpoint n’accepte pas de filtres et ne calcule pas les agrégats depuis les dossiers déposés.

#### Chat

**Requête JSON — champs obligatoires :**

```http
POST /api/v1/chat
Content-Type: application/json
```

```json
{
  "cp_id": "CP-2026-001",
  "question": "Suis-je couvert en cas de fuite d'eau dans la cave ?"
}
```

`cp_id` et `question` sont des chaînes obligatoires non vides; `question` est limité à 4 000 caractères. Aucun champ optionnel n’est défini par `QuestionChat`.

**Réponse 200 — exemple :**

```json
{
  "mode": "demo",
  "reponse": "En mode démonstration, la garantie dégâts des eaux est présentée comme incluse dans le contrat Habitation. La prise en charge d’une fuite en cave dépend des exclusions, franchises et conditions exactes ; vérifiez-les avant de conclure que le dommage est couvert.",
  "citations": [
    {
      "source": "CG (exemple démo)",
      "article": "Article 5.1 — Dégâts des eaux",
      "page": 18
    }
  ]
}
```

Pour les questions qui ne contiennent pas de mot-clé relatif à l’eau/fuite/cave/dégât, la route renvoie une réponse et la citation prédéfinies Article 4.2, page 12. Les citations ne sont pas vérifiées dans une CG réellement choisie. Le bouton citation de l’interface ouvre les informations renvoyées, pas un viewer du PDF.

**Erreurs :** `404` CP inconnu (`Contrat introuvable pour cette conversation.`); `422` champ requis absent/vide, type invalide ou question de plus de 4 000 caractères; `500` erreur serveur non gérée. En cas d’échec de l’API, le frontend utilise également une réponse démo locale.

## T1.5. Champs obligatoires et optionnels — récapitulatif

| Endpoint | Obligatoires | Optionnels | Contraintes / notes |
|---|---|---|---|
| `POST /api/v1/cp` | `file` (multipart) | Aucun | PDF MIME, signature `%PDF-`, ≤25 MiB |
| `POST /api/v1/cp/{cp_id}/cg` JSON | `cp_id` dans le chemin; `cg_id` dans le corps | Aucun dans le schéma JSON | `cg_id` chaîne non vide; association non vérifiée au catalogue |
| `POST /api/v1/cp/{cp_id}/cg` multipart | `cp_id` dans le chemin | `cg_id`, `file` | Si `cg_id` absent: nom du fichier ou `CG-DEMO`; fichier fourni validé, mais non analysé |
| `GET /api/v1/rapport/{rapport_id}` | `rapport_id` dans le chemin | Aucun | Identifiant créé par l’association courante |
| `GET /api/v1/stats/analytics` | Aucun | Aucun | Aucun paramètre de filtre |
| `POST /api/v1/chat` | `cp_id`, `question` | Aucun | Chaînes non vides; question ≤4 000 caractères |

## T1.6. Récapitulatif de gestion des statuts HTTP

| Code | Situations rencontrées |
|---|---|
| 200 | Route exécutée avec succès, y compris les résultats identifiés `mode: demo` |
| 400 | MIME PDF non accepté, signature PDF invalide ou identifiant CG vide sur certaines formes multipart |
| 404 | CP ou rapport absent de la mémoire du processus |
| 413 | Fichier PDF dépassant 25 MiB |
| 415 | Type de contenu non pris en charge par la route d’association |
| 422 | Corps JSON invalide, champ obligatoire absent, valeur non conforme au modèle Pydantic ou fichier obligatoire absent |
| 500 | Erreur inattendue non transformée en réponse métier |

Le client `frontend/src/api/client.js` lit `detail` dans le corps d’erreur lorsqu’il est disponible et lève une erreur côté React; les composants affichent un bandeau d’erreur ou, selon l’étape, utilisent les données de démonstration locales. La route d’association produit bien `rapport_id` en cas de succès; le parcours React passe alors à l’écran rapport et demande ensuite le rapport par GET.

## T1.7. Renvois et écarts entre contrat métier et façade HTTP

- Les contrats Oracle/repositories et les contraintes transactionnelles restent définis au §1; ils ne sont pas remplacés par les structures simplifiées de la façade HTTP démo.
- Les choix de recherche CG, cas `cg_requise`, identité attendue et règles de refus d’une CG incompatible restent décrits au §3. Les routes HTTP actuelles n’exposent pas encore l’ensemble de ce contrat workflow.
- Les schémas d’extraction CP/CG et la structure des clauses restent au §5; la réponse actuelle de `POST /api/v1/cp` ne reflète pas une instance effectivement extraite par ces schémas.
- Les fonctions d’extraction, d’anonymisation, de validation et leurs erreurs restent au §4 et §6; elles ne sont pas invoquées par les routes démo décrites ici.
- Le scoring et les limites restent déterministes selon le contrat métier existant; l’API expose la forme `RapportScoring` enrichie en mode démo, mais ses clauses d’entrée sont des données locales fictives.
- Le scénario React utilise les endpoints indiqués dans cette section; l’écran Dashboard/Chat est intégré au rapport dans le code courant, même si les maquettes le représentent comme une vue bipartite dédiée.

Les maquettes correspondantes sont conservées sous `docs/maquettes/01-depot-cp.svg`, `02-demande-cg.svg`, `03-rapport-analyse.svg` et `04-dashboard-chat.svg`; les hypothèses de représentation sont documentées dans `docs/maquettes/README.md`.
# 13. Analyse éthique des clauses — `src.toxicity` (Imane · Tâche 3)

## 13.1. Objectif

Identifier les indices de problèmes éthiques dans les clauses des Conditions Générales (CG) d'assurance, selon six critères binaires. Un résultat positif ne constitue pas une qualification juridique définitive.

## 13.2. Référentiel des critères

Fichier : `src/toxicity/criteria.py`. Référence : `docs/criteres_annotation.md` (Codebook V1.0).

| Code | Libellé |
|---|---|
| T01 | Transparence |
| T02 | Déséquilibre / équité |
| T03 | Risque potentiellement abusif |
| T04 | Vulnérabilité / consentement |
| T05 | Données personnelles / vie privée |
| T06 | Discrimination |

Les codes, libellés et questions correspondent au fichier `sql/seed/seed_criteres.sql`. OUI = problème identifié ; NON = problème non identifié.

Interfaces : `CRITERIA` (liste des critères et règles), `CRITERION_CODES` (tuple des codes), `CRITERIA_BY_CODE` (index par code), `CRITERE` (projection SQL), `get_criterion(code)` (copie du critère ; `ValueError` si code inconnu).

## 13.3. Schémas Pydantic

Fichier : `src/toxicity/schemas.py`.

`CriterionVerdict` contient deux champs obligatoires : `resultat` de type `Literal["oui", "non"]` et `justification` de type `str` (non vide si résultat positif). `ToxicityVerdict` contient exactement six champs T01 à T06 de type `CriterionVerdict`. Les champs supplémentaires sont interdits.

`verdict.score` calcule le nombre de résultats positifs (0 à 6). Le LLM ne fournit pas le score.

`verdict.evaluations()` retourne `dict[str, tuple[str, str | None]]` :

```python
{
    "T01": ("OUI", "Justification"),
    "T02": ("NON", None),
    "T03": ("NON", None),
    "T04": ("NON", None),
    "T05": ("NON", None),
    "T06": ("NON", None),
}
```

Les résultats sont convertis en majuscules pour Oracle. Les justifications vides deviennent `None` ; les autres sont conservées après suppression des espaces périphériques. Ce format correspond à l'interface documentée `analysis_repository.save_analyse(conn, id_clause, modele, version_prompt, evaluations)`. La compatibilité avec le code réel du repository reste à vérifier.

## 13.4. Prompt V1

Fichier : `src/toxicity/prompts/toxicity_v1.txt` (version 1.0). Analyse indépendante des six critères en une réponse JSON :

```json
{
  "T01": {"resultat": "non", "justification": ""},
  "T02": {"resultat": "non", "justification": ""},
  "T03": {"resultat": "non", "justification": ""},
  "T04": {"resultat": "non", "justification": ""},
  "T05": {"resultat": "non", "justification": ""},
  "T06": {"resultat": "non", "justification": ""}
}
```

Les valeurs illustrent uniquement le format. Toute réponse positive exige une justification. En cas de contexte insuffisant, la convention provisoire est `non` avec justification explicite de la limite ; cette règle peut introduire des faux négatifs et doit être validée collectivement. Le prompt ne contient aucun exemple annoté du Gold Standard.

## 13.5. Périmètre documentaire

Seules les dispositions des CG sont éligibles comme clauses cibles. Les CP, annexes et notices indépendantes hors périmètre, documents commerciaux, couvertures, sommaires, formulaires et bulletins d'adhésion sont exclus. Les tableaux, exclusions et notes contractuelles appartenant aux CG restent éligibles. Le contexte sert uniquement à interpréter la clause cible.

Le filtrage effectif doit intervenir avant l'appel au LLM, dans la structuration et la sélection des clauses. Cette intégration reste à vérifier en Tâche 4, notamment pour les annexes contractuellement intégrées.

## 13.6. Interfaces prévues — Tâche 4

Fichier : `src/toxicity/classifier.py` (à implémenter).

- `classify_clause(clause)` : analyse d'une clause éligible.
- `analyze_pending(id_version_cg)` : analyse des clauses dépourvues d'analyse compatible.
- `list_clauses_sans_analyse(conn, id_version, modele, version_prompt)` : récupération des clauses à analyser via le repository.

Utiliser exclusivement l'interface commune `LLMClient.ask_json(prompt, ToxicityVerdict)`. Un retour `None` ou invalide ne doit pas être enregistré comme une analyse négative. Les écritures Oracle passent par les repositories existants ; les analyses sont ajoutées par INSERT uniquement.

## 13.7. Optimisation des appels LLM

Un appel logique par clause pour les six critères, hors tentatives supplémentaires ; prompt condensé ; contexte pertinent limité ; filtrage des contenus hors périmètre avant appel ; réutilisation des analyses compatibles ; tests sans fournisseur. La gestion des erreurs et des tentatives relève du client LLM commun. Prévoir la reprise des analyses interrompues en Tâche 4. Le quota réel dépend de la configuration et du fournisseur.

## 13.8. Cache — Tâche 5

Interface prévue : `cache.is_cg_reusable(conn, id_version_cg) -> bool`. Une analyse est réutilisable si elle est compatible avec la version de CG, le contenu, le modèle et la version du prompt. Une modification de ces paramètres impose une nouvelle analyse ; les anciennes restent historisées. Si le contexte transmis influence la décision, sa modification doit également invalider la réutilisation. Le cache reste à implémenter.

## 13.9. Tests unitaires

Fichier : `tests/test_toxicity.py`.

```bash
python -m pytest tests/test_toxicity.py -v
```

Les tests couvrent le référentiel et sa correspondance SQL, les validations Pydantic, les justifications, le score 0 à 6, les réponses invalides, le format de persistance et la structure du prompt. Aucun appel réel au LLM ni connexion Oracle n'est requis par ces tests.

Résultat confirmé avant adaptation du format de persistance : 79 tests réussis. La suite corrigée comprend 81 cas attendus ; le résultat de son exécution locale reste à confirmer.

## 13.10. Points restant à valider

Relecture du prompt par Ayoub ; compatibilité réelle avec le client LLM et le repository Oracle ; quota du fournisseur configuré ; filtrage des annexes ; traitement du contexte insuffisant ; évaluation sur le Gold Standard.
