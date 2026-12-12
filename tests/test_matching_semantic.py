"""Tests du rapprochement sémantique garanties <-> clauses (Amina · Tâche 7)."""

import pytest

from src.report import matching
from src.report.matching import (
    MOTIF_MAX,
    comparer_methodes_matching,
    select_clauses,
    select_clauses_keywords,
    select_clauses_semantic,
)


def _clauses_db_exemple() -> list[dict]:
    return [
        {
            "id_clause": 10,
            "reference": "R1",
            "titre_section": "I. Responsabilité Civile (R1)",
            "theme": "garanties",
            "texte": "Couvre les dommages causés aux tiers par le véhicule assuré.",
        },
        {
            "id_clause": 11,
            "reference": "R8",
            "titre_section": "6. Risque R8 : Incendie du véhicule assuré",
            "theme": "garanties",
            "texte": "Couvre l'embrasement, l'explosion et la chute de la foudre.",
        },
        {
            "id_clause": 12,
            "reference": "R9",
            "titre_section": "7. Risque R9 : Vol du véhicule assuré",
            "theme": "garanties",
            "texte": "Disparition ou détérioration à la suite d'un vol.",
        },
        {
            "id_clause": 13,
            "reference": "R12",
            "titre_section": "10. Risque R12 : Inondation",
            "theme": "garanties",
            "texte": "Dommages dus à une crue ou submersion par les eaux.",
        },
        {
            "id_clause": 20,
            "reference": "EX-1",
            "titre_section": "Exclusions générales",
            "theme": "exclusions",
            "texte": "Conduite en état d'ivresse exclue.",
        },
    ]


def test_select_clauses_semantic_seuils_et_zone_grise():
    clauses = _clauses_db_exemple()
    garanties = [{"libelle": "Protection contre le feu et l'explosion", "type_garantie": "GARANTIE"}]

    def fake_search(query, top_k=5, id_version=None, collection=None):
        return [
            {"id": "1:11", "texte": "...", "metadata": {"id_clause": 11, "id_version": 1}, "distance": 0.12},  # sim=0.88 -> APPLICABLE
            {"id": "1:12", "texte": "...", "metadata": {"id_clause": 12, "id_version": 1}, "distance": 0.30},  # sim=0.70 -> POTENTIEL
            {"id": "1:13", "texte": "...", "metadata": {"id_clause": 13, "id_version": 1}, "distance": 0.55},  # sim=0.45 -> ignorée
            {"id": "99:10", "texte": "...", "metadata": {"id_clause": 10, "id_version": 99}, "distance": 0.05},  # autre version -> ignorée
        ]

    rows = select_clauses_semantic(clauses, garanties, id_version_cg=1, search_fn=fake_search)
    by_id = {cid: (st, motif) for cid, st, motif in rows}

    assert by_id[11][0] == "APPLICABLE"
    assert by_id[12][0] == "POTENTIELLEMENT_APPLICABLE"
    assert 13 not in by_id
    assert 10 not in by_id
    assert by_id[20][0] == "APPLICABLE"  # clause transversale conservée
    assert all(len(motif) <= MOTIF_MAX for _, _, motif in rows)


def test_select_clauses_semantic_dedoublonne_et_valide_seuils():
    clauses = _clauses_db_exemple()
    garanties = [
        {"libelle": "Garantie A très longue " + "x" * 300, "type_garantie": "GARANTIE"},
        {"libelle": "Garantie B", "type_garantie": "OPTION"},
    ]

    def fake_search(query, top_k=5, id_version=None, collection=None):
        dist = 0.32 if query.startswith("Garantie A") else 0.10
        return [{"id": "1:11", "texte": "...", "metadata": {"id_clause": 11, "id_version": 1}, "distance": dist}]

    rows = select_clauses_semantic(clauses, garanties, id_version_cg=1, search_fn=fake_search)
    ids = [cid for cid, _, _ in rows]
    assert len(ids) == len(set(ids))
    assert dict((cid, st) for cid, st, _ in rows)[11] == "APPLICABLE"
    assert all(len(motif) <= MOTIF_MAX for _, _, motif in rows)

    with pytest.raises(ValueError):
        select_clauses_semantic(clauses, garanties, 1, search_fn=fake_search, seuil_applicable=0.5, seuil_potentiel=0.7)


def test_select_clauses_keywords_sur_donnees_oracle():
    clauses = _clauses_db_exemple()
    garanties = [
        {"libelle": "Responsabilité Civile (Obligatoire)", "type_garantie": "GARANTIE"},
        {"libelle": "Vol & Tentative de Vol", "type_garantie": "GARANTIE"},
    ]

    rows = select_clauses_keywords(clauses, garanties)
    by_id = {cid: st for cid, st, _ in rows}

    assert by_id[10] == "APPLICABLE"
    assert by_id[12] == "APPLICABLE"
    assert by_id[20] == "APPLICABLE"
    assert 11 not in by_id
    assert 13 not in by_id


def test_select_clauses_hybride_et_fallback(monkeypatch):
    clauses = _clauses_db_exemple()
    garanties = [
        {"libelle": "Responsabilité Civile (Obligatoire)", "type_garantie": "GARANTIE"},
        {"libelle": "Catastrophes naturelles et intempéries", "type_garantie": "OPTION"},
    ]

    monkeypatch.setattr(matching.clause_repository, "list_clauses", lambda conn, v: clauses)
    monkeypatch.setattr(matching.garantie_repository, "list_garanties", lambda conn, v: garanties)

    def fake_search(query, top_k=5, id_version=None, collection=None):
        if "Catastrophes" in query:
            return [{"id": "1:13", "texte": "...", "metadata": {"id_clause": 13, "id_version": 1}, "distance": 0.15}]
        return []

    hybride = select_clauses(object(), id_version_cp=1, id_version_cg=1, mode="hybride", search_fn=fake_search)
    by_id = {cid: st for cid, st, _ in hybride}
    assert by_id[10] == "APPLICABLE"  # mots-clés
    assert by_id[13] == "APPLICABLE"  # récupéré par la sémantique
    assert by_id[20] == "APPLICABLE"  # transversal

    def broken_search(*args, **kwargs):
        raise RuntimeError("ChromaDB indisponible")

    fallback = select_clauses(object(), id_version_cp=1, id_version_cg=1, mode="hybride", search_fn=broken_search)
    fallback_ids = {cid for cid, _, _ in fallback}
    assert fallback_ids == {10, 20}

    with pytest.raises(ValueError):
        select_clauses(object(), 1, 2, mode="inconnu")


def test_comparer_methodes_matching_trois_cp():
    clauses = _clauses_db_exemple()
    cp_cases = [
        {
            "nom": "CP1",
            "garanties": [{"libelle": "Responsabilité Civile", "type_garantie": "GARANTIE"}],
            "attendues_garanties": {10},
        },
        {
            "nom": "CP2",
            "garanties": [{"libelle": "Sinistre feu sur l'automobile", "type_garantie": "GARANTIE"}],
            "attendues_garanties": {11},
        },
        {
            "nom": "CP3",
            "garanties": [{"libelle": "Intempéries et catastrophes naturelles", "type_garantie": "OPTION"}],
            "attendues_garanties": {13},
        },
    ]

    def fake_search(query, top_k=5, id_version=None, collection=None):
        mapping = {
            "Responsabilité Civile": (10, 0.10),
            "Sinistre feu sur l'automobile": (11, 0.12),
            "Intempéries et catastrophes naturelles": (13, 0.14),
        }
        cid, dist = mapping[query]
        return [{"id": f"1:{cid}", "texte": "...", "metadata": {"id_clause": cid, "id_version": 1}, "distance": dist}]

    bilan = comparer_methodes_matching(cp_cases, clauses, id_version_cg=1, search_fn=fake_search)
    assert bilan["methodes"]["semantic"]["f1_moyen"] == 1.0
    assert bilan["methodes"]["hybride"]["f1_moyen"] == 1.0
    assert bilan["methodes"]["keywords"]["f1_moyen"] < 1.0
    assert bilan["meilleure_methode"] == "hybride"
