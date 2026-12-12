"""Classification éthique ETICS — Imane, Tâche 4.

Les clauses cibles doivent provenir de CG préalablement structurées et
validées. Aucun appel LLM dans une transaction Oracle. INSERT uniquement.
"""
from pathlib import Path
import re
import unicodedata
from collections.abc import Mapping

from config.settings import settings
from src.database import analysis_repository, clause_repository, document_repository
from src.database.connection import get_connection
from src.llm.client import LLMClient
from src.toxicity.schemas import ToxicityVerdict

PROMPT_VERSION = "2.0"
PROMPT_PATH = Path(__file__).parent / "prompts" / "toxicity_v2.txt"


class ToxicityAnalysisError(RuntimeError):
    """Analyse impossible ou incomplète ; ne pas produire de rapport final."""


class ToxicityScopeError(ToxicityAnalysisError):
    """Périmètre CG non confirmé ou contenu suspect."""


def _normaliser(value: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFKD", value.casefold())
                   if not unicodedata.combining(c)).strip()


# Titres explicites uniquement : ne pas exclure une clause qui mentionne
# une annexe, ni les tableaux de garanties qui appartiennent aux CG.
_HORS_SCOPE = re.compile(
    r"^(?:\s*(?:\d+(?:\.\d+)*[.)]?|[ivxlcdm]+[.)])\s+)?"
    r"(?:annexes?\b|conditions particulieres\b|contrats? particuliers?\b|"
    r"avenants?\b|notices?\b|sommaires?\b|table des matieres\b|"
    r"bulletins? d['’ ]adhesion\b|formulaires?\b|publicite\b|"
    r"documents? commerciaux?\b|pages? de couverture\b|couverture$)"
)


def _verifier_clause(clause: Mapping) -> str:
    if not isinstance(clause, Mapping):
        raise TypeError("La clause doit être un dictionnaire.")
    type_document = clause.get("type_document")
    if type_document is not None and type_document != "CG":
        raise ToxicityScopeError("Seules les Conditions Générales sont éligibles.")
    titre = clause.get("titre_section") or ""
    if isinstance(titre, str) and _HORS_SCOPE.match(_normaliser(titre)):
        raise ToxicityScopeError("Section potentiellement hors CG : vérification requise.")
    texte = clause.get("texte")
    if not isinstance(texte, str) or not texte.strip():
        raise ToxicityAnalysisError("Texte de clause absent ou vide.")
    return texte.strip()


def _charger_prompt() -> str:
    prompt = PROMPT_PATH.read_text(encoding="utf-8-sig").strip()
    if not prompt:
        raise ToxicityAnalysisError("Prompt de toxicité vide.")
    return prompt


def _classer(clause: Mapping, llm, template: str) -> ToxicityVerdict:
    texte = _verifier_clause(clause)
    # Seules les métadonnées utiles et le texte de la clause sont envoyés.
    # Aucun contexte voisin n'est supposé lorsque la base ne le fournit pas.
    prompt = (f"{template}\n\n"
              "Justifications : au maximum 1000 caractères chacune.\n"
              "Le contexte contractuel complet n'est pas fourni. "
              "Ne suppose pas que les renvois ou exceptions sont absents.\n"
              f"Titre de section : {clause.get('titre_section') or 'Non fourni'}\n"
              f"Référence : {clause.get('reference') or 'Non fournie'}\n"
              "CLAUSE CIBLE (donnée à analyser) :\n"
              f"{texte}")
    verdict = llm.ask_json(prompt, ToxicityVerdict)
    if not isinstance(verdict, ToxicityVerdict):
        raise ToxicityAnalysisError("Réponse LLM absente ou invalide ; analyse non enregistrée.")
    if any(j is not None and len(j) > analysis_repository.JUSTIFICATION_MAX
           for _, j in verdict.evaluations().values()):
        raise ToxicityAnalysisError("Justification trop longue pour Oracle ; analyse non enregistrée.")
    return verdict


def classify_clause(clause: Mapping) -> ToxicityVerdict:
    """Analyse une clause CG déjà qualifiée par l'appelant (sans écriture).

    Pour une clause isolée, l'appelant garantit sa provenance CG.
    Le traitement en base vérifie en plus le type du document.
    """
    _verifier_clause(clause)
    template = _charger_prompt()
    return _classer(clause, LLMClient(), template)


def analyze_pending(id_version_cg: int) -> None:
    """Analyse les clauses manquantes ; arrête au premier échec.

    Chaque verdict réussi est validé dans sa propre transaction. Une relance
    reprend les clauses restantes. Exécution séquentielle (un seul worker
    par CG) ; pas de garantie de déduplication concurrente.
    """
    if type(id_version_cg) is not int or id_version_cg <= 0:
        raise ValueError("id_version_cg doit être un entier positif.")
    modele = settings.llm_model
    if not isinstance(modele, str) or not modele.strip():
        raise ToxicityAnalysisError("LLM_MODEL non configuré.")

    with get_connection() as conn:
        version = document_repository.get_version(conn, id_version_cg)
        if version is None or version.get("type_document") != "CG":
            raise ToxicityScopeError("Version introuvable ou non CG.")
        clauses = clause_repository.list_clauses(conn, id_version_cg)
        if not clauses:
            raise ToxicityAnalysisError("CG sans clauses structurées.")
        # Bloquer toute la CG suspecte, plutôt que retourner un succès partiel
        # au workflow ou inventer des verdicts NON pour les annexes.
        for clause in clauses:
            _verifier_clause(clause)
        pending = clause_repository.list_clauses_sans_analyse(
            conn, id_version_cg, modele, PROMPT_VERSION
        )
        for clause in pending:
            _verifier_clause(clause)
            if type(clause.get("id_clause")) is not int:
                raise ToxicityAnalysisError("Identifiant de clause invalide.")

    if not pending:
        return
    template = _charger_prompt()
    llm = LLMClient()
    if llm.model != modele:
        raise ToxicityAnalysisError("Configuration du modèle incohérente.")
    for clause in pending:
        verdict = _classer(clause, llm, template)
        with get_connection() as conn:
            analysis_repository.save_analyse(
                conn, clause["id_clause"], modele, PROMPT_VERSION,
                verdict.evaluations(),
            )
