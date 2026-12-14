# ETICS · Détection de la toxicité des contrats d'assurance

Projet annuel DATA, M2 EID² (Sorbonne Paris Nord). Équipe : Youssef, Ayoub, Driss, Imane, Amina.

- Référence du projet : `docs/architecture/architecture.html`
- Guide de setup (base Oracle pas à pas) : https://claude.ai/code/artifact/7feb77ed-4663-41a3-a464-93be42575b2a
- Board Trello (qui fait quoi, dans quel ordre) : https://trello.com/b/mQpQKT0q

## Comment lire ce squelette

- **La configuration est remplie** (`.gitignore`, `.env.example`, `requirements.txt`, `pytest.ini`, `docker-compose.yml`) : elle est expliquée ligne par ligne dans le guide de setup.
- **Le code est à écrire** : chaque fichier `.py`, `.sql` ou prompt contient seulement son rôle, son responsable et sa tâche Trello. On écrit le fichier quand on arrive à sa carte, dans l'ordre du board.
- Les tests vides sont normaux au début : `python -m pytest` répond « no tests ran » tant que personne n'a écrit de test.

## Démarrage

```powershell
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
Copy-Item .env.example .env        # puis choisir ses mots de passe
docker compose up -d               # attendre "healthy" : docker compose ps
python -m src.database.init_db     # disponible après la Tâche 3 de Youssef
```

## Arborescence

```
etics-toxicite-contrats/
├── config/                                               # Réglages partagés.
│   ├── __init__.py                                       # package Python
│   └── settings.py                                       # Lit le .env et expose les réglages (Oracle, LLM, dossiers).  [Youssef · Tâche 2]
├── data/                                                 # Données locales (non versionnées, sauf Gold Standard).
│   ├── gold_standard/                                    # Vérité terrain annotée à la main.
│   │   └── clauses_annotees.csv                          # Gold Standard : clauses annotées à la main sur T01 à T06 (OUI/NON).  [Imane · Tâche 2]
│   ├── raw/                                              # Entrées brutes.
│   │   └── pdf/                                          # CG déposées en mode corpus (surveillé par le watcher).
│   │       └── .gitkeep                                  # garde le dossier dans Git
│   ├── staging/                                          # Fichiers intermédiaires.
│   │   └── text/                                         # Textes propres produits par l'ingestion.
│   │       └── .gitkeep                                  # garde le dossier dans Git
│   └── uploads/                                          # PDF déposés via l'API (CP, CG).
│       └── .gitkeep                                      # garde le dossier dans Git
├── docs/                                                 # Documentation du projet.
│   ├── architecture/                                     # Référence : architecture.html, MCD, MLD.
│   │   ├── mcd/                                          # Exports Mocodo.
│   │   │   ├── MCD.mcd                                   # Source Mocodo du MCD (à coller sur mocodo.net).  [Tous]
│   │   │   ├── MCD.svg                                   # Image du MCD final.  [Tous]
│   │   │   └── MCD_mld.html                              # MLD généré par Mocodo.  [Tous]
│   │   └── architecture.html                             # Référence du projet : plan, parcours, critères, MCD, MLD, arborescence.  [Tous]
│   ├── maquettes/                                        # Maquettes des écrans (Driss · Tâche 1).
│   │   └── .gitkeep                                      # garde le dossier dans Git
│   ├── contrats_interface.md                             # Ce que chaque module reçoit et renvoie (signatures figées au Jalon 3).  [Tous · Jalon 3]
│   ├── corpus.md                                         # Inventaire du corpus réel : assureur, produit, référence, version, source.  [Tous · Jalon 1]
│   └── criteres_annotation.md                            # Fiche d'annotation : quand répondre OUI ou NON à T01…T06.  [Imane · Tâche 1]
├── frontend/                                             # Application React.
│   └── README.md                                         # Application React (Vite) : parcours CP → CG → rapport, dashboard, chat.  [Driss · Tâches 5 et 6]
├── scripts/                                              # Scripts ponctuels de mesure.
│   └── evaluer_structuration.py                          # Mesure la structuration sur le corpus réel.  [Ayoub · Tâche 7]
├── sql/                                                  # Toute la structure de la base, versionnée.
│   ├── analytics/                                        # Requêtes du dashboard.
│   │   ├── toxicity_by_criterion.sql                     # Nombre de OUI par critère T01 à T06.  [Youssef · Tâche 7]
│   │   ├── toxicity_by_insurer.sql                       # Part de clauses prioritaires par assureur et produit.  [Youssef · Tâche 7]
│   │   └── toxicity_by_theme.sql                         # Clauses prioritaires par thème (exclusions, résiliation…).  [Youssef · Tâche 7]
│   ├── ddl/                                              # Création des 13 tables et 2 vues.
│   │   ├── create_analyses.sql                           # ANALYSE_TOXICITE et EVALUER (résultat de chaque critère).  [Youssef · Tâche 3]
│   │   ├── create_documents.sql                          # DOCUMENT, DOCUMENT_VERSION, RELATION_DOCUMENT, GARANTIE, SECTION, CLAUSE + index.  [Youssef · Tâche 3]
│   │   ├── create_rapports.sql                            # RAPPORT et SELECTIONNER (clauses retenues + statut).  [Youssef · Tâche 3]
│   │   ├── create_referentiel.sql                        # Tables ASSUREUR, PRODUIT, CRITERE.  [Youssef · Tâche 3]
│   │   ├── create_views.sql                              # Vues V_DERNIERE_ANALYSE et V_SCORE_CLAUSE.  [Youssef · Tâche 3]
│   │   └── drop_all.sql                                  # Supprime vues et tables dans l'ordre inverse (développement).  [Youssef · Tâche 3]
│   └── seed/                                             # Données de départ.
│       ├── seed_criteres.sql                             # Les 6 critères T01 à T06 (chargés à chaque init_db).  [Youssef · Tâche 3]
│       └── seed_samples.sql                              # Données FICTIVES pour travailler sans LLM (option --seed).  [Youssef · Tâche 4]
├── src/                                                  # Code Python, un dossier par module.
│   ├── api/                                              # FastAPI.
│   │   ├── __init__.py                                   # package Python
│   │   └── main.py                                       # FastAPI : seule porte d'entrée du frontend.  [Driss · Tâche 4 (+ Amina · Tâche 6 pour /chat)]
│   ├── database/                                         # Seul code qui parle à Oracle.
│   │   ├── __init__.py                                   # package Python
│   │   ├── analysis_repository.py                        # ANALYSE_TOXICITE + EVALUER : INSERT uniquement.  [Youssef · Tâche 5]
│   │   ├── assureur_repository.py                        # ASSUREUR : get_or_create par nom.  [Youssef · Tâche 5]
│   │   ├── clause_repository.py                          # CLAUSE : insertion, lecture par version, clauses sans analyse.  [Youssef · Tâche 5]
│   │   ├── connection.py                                 # Connexion Oracle (commit/rollback automatiques).  [Youssef · Tâche 3]
│   │   ├── document_repository.py                        # DOCUMENT, DOCUMENT_VERSION, RELATION_DOCUMENT ; recherche d'une CG.  [Youssef · Tâche 5]
│   │   ├── garantie_repository.py                        # GARANTIE : garanties et options d'un CP.  [Youssef · Tâche 5]
│   │   ├── init_db.py                                    # Construit le schéma : python -m src.database.init_db [--reset] [--seed].  [Youssef · Tâches 3 et 4]
│   │   ├── produit_repository.py                         # PRODUIT : get_or_create par assureur et nom.  [Youssef · Tâche 5]
│   │   ├── rapport_repository.py                         # RAPPORT + SELECTIONNER : création et lecture.  [Youssef · Tâche 5]
│   │   └── section_repository.py                         # SECTION : arbre des sections d'une version.  [Youssef · Tâche 5]
│   ├── ingestion/                                        # PDF → texte par page + hash.
│   │   ├── __init__.py                                   # package Python
│   │   ├── fingerprint.py                                # Empreinte SHA-256 d'un fichier (hash_contenu).  [Youssef · Tâche 6]
│   │   ├── ingest.py                                     # Étape 1 : PDF → texte propre + hash.  [Youssef · Tâche 6]
│   │   ├── pdf_extractor.py                              # Texte d'un PDF page par page ; détection des scans.  [Youssef · Tâche 6]
│   │   └── text_cleaner.py                               # Nettoie le texte en gardant les marqueurs [[PAGE n]].  [Youssef · Tâche 6]
│   ├── llm/                                              # Client LLM commun.
│   │   ├── __init__.py                                   # package Python
│   │   └── client.py                                     # Client LLM unique partagé par la structuration et la toxicité.  [Ayoub · Tâche 1]
│   ├── orchestration/                                    # Enchaînement des étapes, LangGraph.
│   │   ├── __init__.py                                   # package Python
│   │   ├── graph.py                                      # Graphe LangGraph qui déclenche les étapes (sans transformer la donnée).  [Amina · Tâche 4]
│   │   ├── watcher.py                                    # Surveille data/raw/pdf/ et lance process_cg (mode corpus).  [Amina · Tâche 4]
│   │   └── workflow.py                                   # Le parcours : process_cp, attach_cg, process_cg, generate_report.  [Amina · Tâches 1 et 2]
│   ├── rag/                                              # ChromaDB, retriever, chatbot.
│   │   ├── __init__.py                                   # package Python
│   │   ├── chatbot.py                                    # Répond à partir des clauses trouvées, en citant référence et page.  [Amina · Tâche 6]
│   │   ├── indexer.py                                    # Indexe les clauses (depuis Oracle) dans ChromaDB.  [Amina · Tâche 5]
│   │   └── retriever.py                                  # Les clauses les plus proches d'une question.  [Amina · Tâche 6]
│   ├── report/                                           # Clauses pertinentes, score, limites.
│   │   ├── __init__.py                                   # package Python
│   │   ├── matching.py                                   # Clauses pertinentes : APPLICABLE ou POTENTIELLEMENT_APPLICABLE.  [Driss · Tâche 2 (+ Amina · Tâche 7)]
│   │   └── scoring.py                                    # Score par clause, niveau de risque, section limites, synthèse.  [Driss · Tâche 3]
│   ├── structuration/                                    # LLM : classer, extraire le CP, découper la CG.
│   │   ├── prompts/                                      # Prompts versionnés.
│   │   │   ├── classification_document_v1.txt            # Prompt de classification du type de document.  [Ayoub · Tâche 3]
│   │   │   ├── extraction_cp_v1.txt                      # Prompt d'extraction du contrat particulier.  [Ayoub · Tâche 4]
│   │   │   └── structuration_cg_v1.txt                   # Prompt de découpage d'une CG en sections et clauses.  [Ayoub · Tâche 5]
│   │   ├── __init__.py                                   # package Python
│   │   ├── doc_type.py                                   # Classe le document reçu : CP, CG, AVENANT, ANNEXE ou NOTICE.  [Ayoub · Tâche 3]
│   │   ├── extractor.py                                  # Extraction LLM : extract_cp (CP) et extract_structure (CG).  [Ayoub · Tâches 4 et 5]
│   │   ├── privacy.py                                    # Retire les données personnelles avant tout stockage.  [Ayoub · Tâche 6]
│   │   ├── schemas.py                                    # Schémas Pydantic : CPExtracted, SectionExtracted, ClauseExtracted.  [Ayoub · Tâche 2]
│   │   └── validator.py                                  # Contrôles factuels : ce que dit le LLM est-il dans le PDF ?  [Ayoub · Tâche 6]
│   ├── toxicity/                                         # LLM : critères T01–T06, cache, évaluation.
│   │   ├── prompts/                                      # Prompts versionnés (la version fait partie du cache).
│   │   │   └── toxicity_v1.txt                           # Prompt d'analyse T01 à T06 avec sortie JSON.  [Imane · Tâche 3]
│   │   ├── __init__.py                                   # package Python
│   │   ├── cache.py                                      # Règle de réutilisation d'une analyse (hash + modèle + prompt).  [Imane · Tâche 5]
│   │   ├── classifier.py                                 # classify_clause (LLM) et analyze_pending (INSERT ANALYSE + EVALUER).  [Imane · Tâche 4]
│   │   ├── criteria.py                                   # Les 6 critères T01 à T06 (identiques à la table CRITERE).  [Imane · Tâche 3]
│   │   ├── evaluator.py                                  # Précision, rappel, F1 par critère sur le Gold Standard.  [Imane · Tâche 6]
│   │   └── schemas.py                                    # ToxicityVerdict : OUI/NON + justification pour chaque critère.  [Imane · Tâche 3]
│   └── __init__.py                                       # package Python
├── tests/                                                # Tests unitaires de chaque module.
│   ├── __init__.py                                       # package Python
│   ├── test_cache.py                                     # Tests de la règle de réutilisation.  [Imane · Tâche 5]
│   ├── test_database.py                                  # Tests des repositories contre la base locale.  [Youssef · Tâche 5]
│   ├── test_ingestion.py                                 # Tests du nettoyage, des pages et du hash.  [Youssef · Tâche 6]
│   ├── test_llm.py                                       # Test de robustesse du client LLM : 10 appels consécutifs avec sortie JSON validée par Pydantic.  [Ayoub · Tâche 1]
│   ├── test_rag.py                                       # Tests de l'indexation et de la recherche.  [Amina · Tâche 5]
│   ├── test_report.py                                    # Tests du rapprochement et du score.  [Driss · Tâches 2 et 3]
│   ├── test_structuration.py                             # Tests des schémas et des contrôles factuels.  [Ayoub · Tâches 2 et 6]
│   ├── test_toxicity.py                                  # Tests du verdict et du score.  [Imane · Tâche 3]
│   └── test_workflow.py                                  # Tests du parcours avec une base simulée (monkeypatch).  [Amina · Tâche 3]
├── .env.example                                          # Modèle du fichier de réglages, à copier en .env (jamais commité).  [Youssef · Tâche 1]
├── .gitignore                                            # Ce que Git n'envoie jamais : .env, PDF, uploads, caches.  [Youssef · Tâche 1]
├── docker-compose.yml                                    # Recette d'Oracle Free 23c : même base pour les 5 membres.  [Youssef · Tâche 2]
├── pytest.ini                                            # Réglages de pytest (racine du dépôt dans le chemin Python).  [Youssef · Tâche 1]
├── README.md                                             # Point d'entrée : arborescence commentée, liens vers le guide et le board.  [Youssef · Tâche 1]
└── requirements.txt                                      # Bibliothèques Python du socle ; chacun ajoute les siennes.  [Youssef · Tâche 1]
```

## Règles d'équipe

- Une branche par tâche (`feat/<module>-<tache>`), fusion sur `main` par pull request relue par un autre membre.
- Le schéma de la base ne change jamais à la main : `sql/ddl/` + `drop_all.sql` + MCD/MLD dans la même PR, puis `init_db --reset` chez tous.
- Ne jamais committer `.env`, de vrais PDF, ni des données personnelles.
- Un changement de contrat d'interface (`docs/contrats_interface.md`) se discute d'abord dans la carte « Discussion d'équipe » du board.
