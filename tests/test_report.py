import pytest

from src.report.matching import (
    ClauseCG,
    ContratCP,
    StatutPertinence,
    selectionner_clauses_pertinentes,
)
from src.report import scoring
from src.report.scoring import (
    ClauseEvaluee,
    EvaluationToxicite,
    NiveauRisque,
    build_report,
    calculer_rapport_scoring,
)


@pytest.fixture
def cp():
    return ContratCP(
        id_cp="CP-001",
        assureur="AXA",
        garanties_souscrites=["Vol", "Incendie", "Responsabilité Civile"],
    )


def test_general_clauses_are_always_applicable(cp):
    clauses = [
        ClauseCG(id_clause="1", categorie="exclusion_generale", texte="Exclusions."),
        ClauseCG(id_clause="2", categorie="resiliation", texte="Résiliation."),
        ClauseCG(id_clause="3", categorie="obligation", texte="Obligations."),
        ClauseCG(id_clause="4", categorie="franchise", texte="Franchise."),
        ClauseCG(id_clause="5", categorie="indemnisation", texte="Indemnisation."),
        ClauseCG(id_clause="6", categorie="delai_carence", texte="Carence."),
    ]

    result = selectionner_clauses_pertinentes(clauses, cp)

    assert [item.id_clause for item in result] == ["1", "2", "3", "4", "5", "6"]
    assert all(item.statut is StatutPertinence.APPLICABLE for item in result)
    assert all(
        item.motif == "Clause générale transversale applicable à l'ensemble du contrat."
        for item in result
    )


def test_subscribed_guarantees_match_case_and_accents(cp):
    clauses = [
        ClauseCG("1", "garantie", "Garantie vol", nom_garantie="vol"),
        ClauseCG("2", "garantie", "Incendie", nom_garantie="INCENDIE"),
        ClauseCG("3", "garantie", "RC", nom_garantie="responsabilité civile"),
    ]

    result = selectionner_clauses_pertinentes(clauses, cp)

    assert [item.id_clause for item in result] == ["1", "2", "3"]
    assert all(item.statut is StatutPertinence.APPLICABLE for item in result)
    assert result[0].motif == "Garantie 'vol' explicitement souscrite dans le CP."


def test_known_alias_is_a_confirmed_match(cp):
    clause = ClauseCG(
        "water",
        "garantie",
        "Dommages liés à l'eau",
        nom_garantie="Dégât des eaux",
    )
    cp_with_water = ContratCP("CP-2", "MAIF", ["Dégâts des eaux"])

    result = selectionner_clauses_pertinentes([clause], cp_with_water)

    assert len(result) == 1
    assert result[0].statut is StatutPertinence.APPLICABLE


def test_close_but_not_exact_guarantee_is_potentially_applicable(cp):
    clause = ClauseCG(
        "1", "garantie", "Responsabilité civile professionnelle", nom_garantie="Responsabilité civile professionnelle"
    )

    result = selectionner_clauses_pertinentes([clause], cp)

    assert len(result) == 1
    assert result[0].statut is StatutPertinence.POTENTIELLEMENT_APPLICABLE
    assert result[0].motif == "Rapprochement incertain avec les garanties souscrites dans le CP."


def test_unsubscribed_or_unrelated_guarantees_are_ignored(cp):
    clauses = [
        ClauseCG("1", "garantie", "Bris de glaces", nom_garantie="Bris de glace"),
        ClauseCG("2", "garantie", "Protection juridique", nom_garantie="Protection juridique"),
        ClauseCG("3", "garantie", "Sans nom", nom_garantie=None),
    ]

    assert selectionner_clauses_pertinentes(clauses, cp) == []


def test_unknown_categories_are_ignored(cp):
    clause = ClauseCG("1", "definition", "Définition du contrat.")

    assert selectionner_clauses_pertinentes([clause], cp) == []


def test_empty_subscribed_coverages_keep_general_clauses_only():
    cp_empty = ContratCP("CP-3", "AXA", [])
    clauses = [
        ClauseCG("g", "garantie", "Vol", nom_garantie="Vol"),
        ClauseCG("r", "franchise", "Franchise"),
    ]

    result = selectionner_clauses_pertinentes(clauses, cp_empty)

    assert [item.id_clause for item in result] == ["r"]
    assert result[0].statut is StatutPertinence.APPLICABLE


def make_evaluated_clause(clause_id, evaluation=None, **kwargs):
    values = {
        "id_clause": clause_id,
        "categorie": "garantie",
        "texte_extrait": f"Extrait {clause_id}",
        "num_page": 1,
        "evaluation": evaluation or EvaluationToxicite(),
        "justification": f"Justification {clause_id}",
    }
    values.update(kwargs)
    return ClauseEvaluee(**values)


def test_empty_scoring_report_has_zero_metrics_and_limits():
    report = calculer_rapport_scoring([])

    assert report.score_moyen_clauses == 0.0
    assert report.nb_clauses_totales == 0
    assert report.nb_clauses_prioritaires == 0
    assert report.pourcentage_prioritaires == 0.0
    assert report.niveau_risque_global is NiveauRisque.FAIBLE
    assert report.top_clauses == []
    assert any("Aucune clause confirmée" in limit for limit in report.limites)


def test_clause_score_is_count_of_yes_answers_and_two_flags_are_priority():
    clause = make_evaluated_clause(
        "critical",
        EvaluationToxicite(T01_transparence=True, T03_abusif=True),
        num_page=8,
        texte_extrait="Modification unilatérale.",
        justification="Pouvoir de modification sans préavis.",
    )

    report = calculer_rapport_scoring([clause])

    assert report.score_moyen_clauses == 2.0
    assert report.nb_clauses_prioritaires == 1
    assert report.pourcentage_prioritaires == 100.0
    assert report.top_clauses[0].id_clause == "critical"
    assert report.top_clauses[0].page == 8
    assert report.top_clauses[0].explication == "Pouvoir de modification sans préavis."


def test_one_flag_is_not_priority_except_t04_or_t06():
    clause = make_evaluated_clause(
        "single-t03",
        EvaluationToxicite(T03_abusif=True),
    )

    report = calculer_rapport_scoring([clause])

    assert report.score_moyen_clauses == 1.0
    assert report.nb_clauses_prioritaires == 0
    assert report.niveau_risque_global is NiveauRisque.FAIBLE
    assert report.top_clauses == []


@pytest.mark.parametrize("evaluation", [
    EvaluationToxicite(T04_vulnerabilite=True),
    EvaluationToxicite(T06_discrimination=True),
])
def test_t04_or_t06_alone_is_priority(evaluation):
    clause = make_evaluated_clause(
        "specific-priority",
        evaluation,
    )

    report = calculer_rapport_scoring([clause])

    assert report.score_moyen_clauses == 1.0
    assert report.nb_clauses_prioritaires == 1
    assert report.pourcentage_prioritaires == 100.0


@pytest.mark.parametrize(("total", "priority_count", "expected"), [
    (10, 0, NiveauRisque.FAIBLE),
    (11, 1, NiveauRisque.FAIBLE),  # 9.09%
    (10, 1, NiveauRisque.MODERE),  # exactly 10%
    (5, 1, NiveauRisque.MODERE),   # 20%
    (4, 1, NiveauRisque.ELEVE),    # exactly 25%
])
def test_risk_uses_priority_percentage_boundaries(total, priority_count, expected):
    clauses = [
        make_evaluated_clause(
            f"clause-{index}",
            EvaluationToxicite(T04_vulnerabilite=True) if index < priority_count else EvaluationToxicite(),
        )
        for index in range(total)
    ]

    report = calculer_rapport_scoring(clauses)

    assert report.nb_clauses_prioritaires == priority_count
    assert report.pourcentage_prioritaires == round(priority_count * 100 / total, 2)
    assert report.niveau_risque_global is expected


def test_potentially_applicable_clauses_are_excluded_and_disclosed():
    clauses = [
        make_evaluated_clause("confirmed", EvaluationToxicite(T01_transparence=True, T02_equite=True)),
        make_evaluated_clause(
            "uncertain",
            EvaluationToxicite(T06_discrimination=True),
            est_potentiellement_applicable=True,
        ),
    ]

    report = calculer_rapport_scoring(clauses)

    assert report.nb_clauses_totales == 1
    assert report.nb_clauses_prioritaires == 1
    assert report.pourcentage_prioritaires == 100.0
    assert [clause.id_clause for clause in report.top_clauses] == ["confirmed"]
    assert any("1 clause(s) potentiellement applicable(s)" in limit for limit in report.limites)


def test_top_priority_clauses_have_stable_tie_breaking_and_respect_limit():
    clauses = [
        make_evaluated_clause("z", EvaluationToxicite(T01_transparence=True, T02_equite=True), num_page=3),
        make_evaluated_clause("b", EvaluationToxicite(T01_transparence=True, T02_equite=True), num_page=2),
        make_evaluated_clause("a", EvaluationToxicite(T01_transparence=True, T02_equite=True), num_page=2),
        make_evaluated_clause("low", EvaluationToxicite(T01_transparence=True)),
    ]

    report = calculer_rapport_scoring(clauses, limite_top_clauses=2)

    assert [clause.id_clause for clause in report.top_clauses] == ["a", "b"]


def test_sql_view_score_is_validation_only_and_top_limits_are_rejected():
    mismatched = make_evaluated_clause("mismatch", EvaluationToxicite(T01_transparence=True), v_score_clause=2)
    report = calculer_rapport_scoring([mismatched])
    assert report.score_moyen_clauses == 1
    assert any("écart détecté" in limit.lower() for limit in report.limites)

    with pytest.raises(ValueError):
        make_evaluated_clause("bad", v_score_clause=-1)

    with pytest.raises(ValueError, match="négatif"):
        calculer_rapport_scoring([], limite_top_clauses=-1)


def test_limitations_disclose_version_and_missing_information():
    report = calculer_rapport_scoring(
        [make_evaluated_clause("a")],
        version_cg_incertaine=True,
        informations_manquantes=["date d’effet", "garanties souscrites"],
    )

    assert any("version" in limit.lower() for limit in report.limites)
    assert any("date d’effet" in limit for limit in report.limites)


def test_build_report_pont_workflow_et_mentions_legales(monkeypatch):
    clauses_db = [
        {"id_clause": 1, "id_section": 10, "reference": "Art. 1", "theme": "obligations", "texte": "Déclaration sous 24h.", "page_debut": 4},
        {"id_clause": 2, "id_section": 10, "reference": "Art. 2", "theme": "garanties", "texte": "Garantie vol.", "page_debut": 5},
        {"id_clause": 3, "id_section": 11, "reference": "Art. 3", "theme": "exclusions", "texte": "Exclusion sans analyse.", "page_debut": None},
    ]
    sections_db = [
        {"id_section": 10, "page_debut": 4},
        {"id_section": 11, "page_debut": 7},
    ]
    analyses = {
        1: {
            "score": 2,
            "evaluations": {
                "T01": {"resultat": "NON", "justification": None},
                "T02": {"resultat": "OUI", "justification": "Délai très court."},
                "T03": {"resultat": "OUI", "justification": "Déchéance totale."},
                "T04": {"resultat": "NON", "justification": None},
                "T05": {"resultat": "NON", "justification": None},
                "T06": {"resultat": "NON", "justification": None},
            },
        },
        2: {
            "score": 1,
            "evaluations": {
                "T01": {"resultat": "NON", "justification": None},
                "T02": {"resultat": "NON", "justification": None},
                "T03": {"resultat": "NON", "justification": None},
                "T04": {"resultat": "OUI", "justification": "Accès numérique unique."},
                "T05": {"resultat": "NON", "justification": None},
                "T06": {"resultat": "NON", "justification": None},
            },
        },
        3: None,
    }

    monkeypatch.setattr(scoring.clause_repository, "list_clauses", lambda conn, v: clauses_db)
    monkeypatch.setattr(scoring.section_repository, "list_sections", lambda conn, v: sections_db)
    monkeypatch.setattr(scoring.analysis_repository, "get_derniere_analyse", lambda conn, cid: analyses[cid])

    res = build_report(
        object(),
        id_version_cp=100,
        id_version_cg=200,
        selections=[
            (1, "APPLICABLE", "Clause générale"),
            (2, "POTENTIELLEMENT_APPLICABLE", "Zone grise"),
            (3, "APPLICABLE", "Exclusion"),
        ],
        cg_incertaine=True,
    )

    assert res["niveau_risque"] == "ELEVE"  # 1 prioritaire sur 2 clauses applicables (50 %)
    assert res["nb_clauses_totales"] == 2
    assert res["nb_clauses_prioritaires"] == 1
    assert res["score_moyen_clauses"] == 1.0
    assert "Analyse de 2 clause(s) applicable(s)" in res["synthese"]
    assert "ne constitue pas un avis juridique" in res["limites"]
    assert "incertaine" in res["limites"].lower()
    assert "1 clause(s) potentiellement applicable(s)" in res["limites"]
    assert "1 clause(s) sélectionnée(s) ne disposent pas encore d'analyse" in res["limites"]
