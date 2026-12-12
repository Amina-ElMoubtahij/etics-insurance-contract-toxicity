"""Scoring déterministe de la grille ETICS T01–T06."""

from __future__ import annotations

from enum import Enum
from typing import Any, List, Optional, Sequence

from pydantic import BaseModel, Field

from src.database import analysis_repository, clause_repository, section_repository


class NiveauRisque(str, Enum):
    FAIBLE = "FAIBLE"
    MODERE = "MODERE"
    ELEVE = "ELEVE"


class EvaluationToxicite(BaseModel):
    T01_transparence: bool = False
    T02_equite: bool = False
    T03_abusif: bool = False
    T04_vulnerabilite: bool = False
    T05_donnees: bool = False
    T06_discrimination: bool = False


class ClauseEvaluee(BaseModel):
    id_clause: str
    categorie: str
    texte_extrait: str
    num_page: int = Field(ge=1)
    evaluation: EvaluationToxicite
    justification: str
    est_potentiellement_applicable: bool = False
    # Optional value read from V_SCORE_CLAUSE, if that view exists. It is
    # checked against Python's 0–6 score and never silently overrides it.
    v_score_clause: Optional[int] = Field(default=None, ge=0)


class TopClause(BaseModel):
    id_clause: str
    categorie: str
    score: int
    extrait: str
    page: int
    explication: str


class RapportScoring(BaseModel):
    score_moyen_clauses: float
    nb_clauses_totales: int
    nb_clauses_prioritaires: int
    pourcentage_prioritaires: float
    niveau_risque_global: NiveauRisque
    top_clauses: List[TopClause] = Field(default_factory=list)
    limites: List[str] = Field(default_factory=list)


_EVALUATION_FIELDS = (
    "T01_transparence",
    "T02_equite",
    "T03_abusif",
    "T04_vulnerabilite",
    "T05_donnees",
    "T06_discrimination",
)
_TOP_CLAUSES_LIMIT = 5


def _score_clause(clause: ClauseEvaluee) -> int:
    """Count the affirmative T01–T06 flags. The result is always 0 to 6."""
    return sum(bool(getattr(clause.evaluation, name)) for name in _EVALUATION_FIELDS)


def _is_priority(clause: ClauseEvaluee, score: int) -> bool:
    return (
        score >= 2
        or clause.evaluation.T04_vulnerabilite
        or clause.evaluation.T06_discrimination
    )


def _risk_level(priority_percentage: float) -> NiveauRisque:
    if priority_percentage < 10:
        return NiveauRisque.FAIBLE
    if priority_percentage < 25:
        return NiveauRisque.MODERE
    return NiveauRisque.ELEVE


def calculer_rapport_scoring(
    clauses: Sequence[ClauseEvaluee],
    *,
    limite_top_clauses: int = _TOP_CLAUSES_LIMIT,
    version_cg_incertaine: bool = False,
    informations_manquantes: Sequence[str] = (),
) -> RapportScoring:
    """Calculate all report metrics deterministically in Python.

    Clauses whose applicability is uncertain are excluded from denominators
    and scores until reviewed. An optional SQL view score is validation-only:
    Python remains authoritative, and any mismatch is disclosed.
    """
    if limite_top_clauses < 0:
        raise ValueError("limite_top_clauses ne peut pas être négatif.")

    eligible = [clause for clause in clauses if not clause.est_potentiellement_applicable]
    scored = [(clause, _score_clause(clause)) for clause in eligible]
    total = len(scored)
    priority_rows = [(clause, score) for clause, score in scored if _is_priority(clause, score)]

    average = round(sum(score for _, score in scored) / total, 2) if total else 0.0
    priority_percentage = round(len(priority_rows) * 100 / total, 2) if total else 0.0
    exact_priority_percentage = len(priority_rows) * 100 / total if total else 0.0
    risk = _risk_level(exact_priority_percentage)

    top_rows = sorted(
        priority_rows,
        key=lambda row: (-row[1], row[0].num_page, row[0].id_clause),
    )[:limite_top_clauses]
    top_clauses = [
        TopClause(
            id_clause=clause.id_clause,
            categorie=clause.categorie,
            score=score,
            extrait=clause.texte_extrait,
            page=clause.num_page,
            explication=clause.justification,
        )
        for clause, score in top_rows
    ]

    potential_count = len(clauses) - total
    sql_mismatches = sum(
        clause.v_score_clause is not None and clause.v_score_clause != score
        for clause, score in scored
    )
    limits = [
        "Le score d’une clause est le nombre de réponses OUI parmi T01 à T06 (0 à 6) ; le rapport est un outil d’aide au repérage et ne constitue pas un avis juridique.",
        "Le risque global repose sur la proportion de clauses prioritaires : FAIBLE sous 10 %, MODÉRÉ de 10 % à moins de 25 %, ÉLEVÉ à partir de 25 %.",
    ]
    if version_cg_incertaine:
        limits.append("La version des Conditions Générales associée reste incertaine et doit être vérifiée.")
    if potential_count:
        limits.append(
            f"{potential_count} clause(s) potentiellement applicable(s) sont exclues des métriques jusqu’à confirmation de leur applicabilité."
        )
    if informations_manquantes:
        limits.append("Informations manquantes : " + "; ".join(dict.fromkeys(informations_manquantes)) + ".")
    if sql_mismatches:
        limits.append(
            f"Écart détecté entre le score Python et V_SCORE_CLAUSE pour {sql_mismatches} clause(s) ; le score Python déterministe est conservé."
        )
    if not total:
        limits.append("Aucune clause confirmée et applicable n’a été fournie ; aucune métrique de clauses ne peut être calculée.")

    return RapportScoring(
        score_moyen_clauses=average,
        nb_clauses_totales=total,
        nb_clauses_prioritaires=len(priority_rows),
        pourcentage_prioritaires=priority_percentage,
        niveau_risque_global=risk,
        top_clauses=top_clauses,
        limites=limits,
    )


generer_rapport_scoring = calculer_rapport_scoring

_CODE_TO_FIELD = {
    "T01": "T01_transparence",
    "T02": "T02_equite",
    "T03": "T03_abusif",
    "T04": "T04_vulnerabilite",
    "T05": "T05_donnees",
    "T06": "T06_discrimination",
}
_LEGAL_DISCLAIMER = "Ce rapport est fourni à titre informatif et ne constitue pas un avis juridique."


def build_report(
    conn,
    id_version_cp: int,
    id_version_cg: int,
    selections: Sequence[tuple[int, str, str | None]],
    *,
    cg_incertaine: bool = False,
) -> dict[str, Any]:
    """Point d'entrée contractuel appelé par `workflow.generate_report`."""
    clauses_db = {
        int(c["id_clause"]): c
        for c in clause_repository.list_clauses(conn, id_version_cg)
        if c.get("id_clause") is not None
    }
    sections_db = {
        int(s["id_section"]): s
        for s in section_repository.list_sections(conn, id_version_cg)
        if s.get("id_section") is not None
    }

    evaluated: list[ClauseEvaluee] = []
    missing_analysis_count = 0

    for id_clause, statut, _motif in selections:
        cid = int(id_clause)
        clause = clauses_db.get(cid)
        if clause is None:
            continue

        section = sections_db.get(clause.get("id_section")) if clause.get("id_section") is not None else None
        raw_page = clause.get("page_debut") or (section.get("page_debut") if section else None) or 1
        num_page = max(1, int(raw_page))

        texte = clause.get("texte") or ""
        if hasattr(texte, "read"):
            texte = texte.read()

        analyse = analysis_repository.get_derniere_analyse(conn, cid)
        eval_kwargs: dict[str, bool] = {}
        justifications: list[str] = []
        v_score: Optional[int] = None

        if analyse is None:
            missing_analysis_count += 1
        else:
            v_score = analyse.get("score")
            evals = analyse.get("evaluations") or {}
            for code, field_name in _CODE_TO_FIELD.items():
                entry = evals.get(code) or {}
                is_oui = str(entry.get("resultat", "")).upper() == "OUI"
                eval_kwargs[field_name] = is_oui
                if is_oui:
                    justif = (entry.get("justification") or "").strip()
                    if justif:
                        justifications.append(f"{code} : {justif}")

        justification_texte = (
            " ; ".join(justifications)
            if justifications
            else ("Aucun signal de toxicité relevé sur T01–T06." if analyse is not None else "Analyse de toxicité absente pour cette clause.")
        )

        evaluated.append(
            ClauseEvaluee(
                id_clause=str(clause.get("reference") or cid),
                categorie=str(clause.get("theme") or "autre"),
                texte_extrait=str(texte).strip() or "Texte non renseigné.",
                num_page=num_page,
                evaluation=EvaluationToxicite(**eval_kwargs),
                justification=justification_texte,
                est_potentiellement_applicable=(statut == "POTENTIELLEMENT_APPLICABLE"),
                v_score_clause=v_score,
            )
        )

    missing_info: list[str] = []
    if missing_analysis_count:
        missing_info.append(
            f"{missing_analysis_count} clause(s) sélectionnée(s) ne disposent pas encore d'analyse T01–T06"
        )

    rapport = calculer_rapport_scoring(
        evaluated,
        version_cg_incertaine=cg_incertaine,
        informations_manquantes=missing_info,
    )

    limites_liste = list(rapport.limites)
    if _LEGAL_DISCLAIMER not in limites_liste:
        limites_liste.append(_LEGAL_DISCLAIMER)

    synthese = (
        f"Analyse de {rapport.nb_clauses_totales} clause(s) applicable(s) : "
        f"{rapport.nb_clauses_prioritaires} clause(s) prioritaire(s) identifiée(s) "
        f"({rapport.pourcentage_prioritaires:.2f} %), score moyen {rapport.score_moyen_clauses:.2f}/6. "
        f"Niveau de risque global : {rapport.niveau_risque_global.value}."
    )

    return {
        "niveau_risque": rapport.niveau_risque_global.value,
        "synthese": synthese,
        "limites": "\n".join(limites_liste),
        "score_moyen_clauses": rapport.score_moyen_clauses,
        "nb_clauses_totales": rapport.nb_clauses_totales,
        "nb_clauses_prioritaires": rapport.nb_clauses_prioritaires,
        "pourcentage_prioritaires": rapport.pourcentage_prioritaires,
        "limites_liste": limites_liste,
    }
