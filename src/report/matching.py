"""Rapprochement des clauses d'une CG avec les garanties d'un CP.

Couvre :
- Tâche 2 (MVP mots-clés / alias) : `selectionner_clauses_pertinentes`, `select_clauses_keywords`
- Tâche 7 (Extension sémantique ChromaDB) : `select_clauses_semantic`, `select_clauses`,
  `comparer_methodes_matching`

Ce module garde visibles les correspondances incertaines (`POTENTIELLEMENT_APPLICABLE`)
sans jamais traiter une correspondance approximative comme une souscription confirmée.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field
from difflib import SequenceMatcher
from enum import Enum
from typing import Any, Callable, Iterable, Optional

from src.database import clause_repository, garantie_repository


class StatutPertinence(str, Enum):
    APPLICABLE = "APPLICABLE"
    POTENTIELLEMENT_APPLICABLE = "POTENTIELLEMENT_APPLICABLE"


@dataclass(frozen=True)
class ClauseCG:
    id_clause: str
    categorie: str
    texte: str
    nom_garantie: Optional[str] = None


@dataclass(frozen=True)
class ContratCP:
    id_cp: str
    assureur: str
    garanties_souscrites: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class ClauseSelectionnee:
    id_clause: str
    statut: StatutPertinence
    motif: str


SEUIL_SEMANTIQUE_APPLICABLE = 0.78
SEUIL_SEMANTIQUE_POTENTIEL = 0.62
TOP_K_PAR_GARANTIE = 5
MOTIF_MAX = 300

# Équivalences sémantiques connues dans les contrats d'assurance français.
_ALIASES: dict[str, str] = {
    "degat des eaux": "degats des eaux",
    "dommages des eaux": "degats des eaux",
    "dommage des eaux": "degats des eaux",
    "degat eau": "degats des eaux",
    "dommages causes par l eau": "degats des eaux",
    "responsabilite civile vie privee": "responsabilite civile",
    "responsabilite civile obligatoire": "responsabilite civile",
    "rc vie privee": "responsabilite civile",
    "rc familiale": "responsabilite civile",
    "rc": "responsabilite civile",
    "vol et vandalisme": "vol",
    "vol tentative de vol": "vol",
    "vol du vehicule assure": "vol",
    "vol vandalisme": "vol",
    "incendie et evenements assimiles": "incendie",
    "incendie evenements assimiles": "incendie",
    "incendie du vehicule": "incendie",
    "incendie du vehicule assure": "incendie",
    "bris de glace": "bris de glaces",
    "defense et recours": "protection juridique",
    "protection juridique": "protection juridique",
    "dommages collision": "dommages collision",
    "dommages tous accidents": "dommages tous risques",
}

_GENERAL_CATEGORIES = {
    "exclusion_generale",
    "resiliation",
    "obligation",
    "franchise",
    "indemnisation",
    "delai_carence",
}

_GENERAL_THEMES_ORACLE = {
    "exclusions",
    "resiliation",
    "obligations",
    "franchise",
    "indemnisation",
    "delai_de_carence",
    "autre",
}

_STOPWORDS_FR = {
    "a", "au", "aux", "avec", "ce", "ces", "d", "dans", "de", "des", "du",
    "en", "et", "l", "la", "le", "les", "ou", "par", "pour", "risque", "sur",
    "un", "une", "garantie", "assurance", "vehicule", "assure",
}


def _normalize(value: str) -> str:
    """Lowercase, remove accents, and normalize punctuation and whitespace."""
    decomposed = unicodedata.normalize("NFKD", value.casefold())
    unaccented = "".join(char for char in decomposed if not unicodedata.combining(char))
    return " ".join(re.findall(r"[a-z0-9]+", unaccented))


def _canonical_guarantee(value: str) -> str:
    normalized = _normalize(value)
    return _ALIASES.get(normalized, normalized)


def _significant_tokens(value: str) -> set[str]:
    return {
        tok
        for tok in _normalize(value).split()
        if len(tok) >= 3 and tok not in _STOPWORDS_FR
    }


def _similarity(left: str, right: str) -> float:
    """Return a conservative score combining phrase and token similarity."""
    phrase_score = SequenceMatcher(None, left, right).ratio()
    left_tokens, right_tokens = set(left.split()), set(right.split())
    union = left_tokens | right_tokens
    token_score = len(left_tokens & right_tokens) / len(union) if union else 0.0
    return max(phrase_score, token_score)


def _best_uncertain_match(guarantee: str, subscribed: list[str]) -> bool:
    """Whether a close, non-exact candidate should be surfaced for review."""
    target = _canonical_guarantee(guarantee)
    if len(target) < 4:
        return False

    scores = [
        _similarity(target, _canonical_guarantee(candidate))
        for candidate in subscribed
        if len(_canonical_guarantee(candidate)) >= 4
    ]
    if not scores:
        return False

    scores.sort(reverse=True)
    return scores[0] >= 0.72


def selectionner_clauses_pertinentes(
    clauses_cg: Iterable[ClauseCG], contrat_cp: ContratCP
) -> list[ClauseSelectionnee]:
    """Select CG clauses that apply, or may apply, to the supplied CP."""
    subscribed = [
        guarantee.strip()
        for guarantee in contrat_cp.garanties_souscrites
        if guarantee and guarantee.strip()
    ]
    subscribed_canonical = {_canonical_guarantee(item) for item in subscribed}
    selected: list[ClauseSelectionnee] = []

    for clause in clauses_cg:
        category = _normalize(clause.categorie).replace(" ", "_")
        if category in _GENERAL_CATEGORIES:
            selected.append(
                ClauseSelectionnee(
                    id_clause=clause.id_clause,
                    statut=StatutPertinence.APPLICABLE,
                    motif="Clause générale transversale applicable à l'ensemble du contrat.",
                )
            )
            continue

        if category != "garantie" or not clause.nom_garantie:
            continue

        guarantee_name = clause.nom_garantie.strip()
        if not guarantee_name:
            continue

        if _canonical_guarantee(guarantee_name) in subscribed_canonical:
            selected.append(
                ClauseSelectionnee(
                    id_clause=clause.id_clause,
                    statut=StatutPertinence.APPLICABLE,
                    motif=f"Garantie '{guarantee_name}' explicitement souscrite dans le CP.",
                )
            )
        elif _best_uncertain_match(guarantee_name, subscribed):
            selected.append(
                ClauseSelectionnee(
                    id_clause=clause.id_clause,
                    statut=StatutPertinence.POTENTIELLEMENT_APPLICABLE,
                    motif="Rapprochement incertain avec les garanties souscrites dans le CP.",
                )
            )

    return selected


# Short alias for callers that prefer the wording used in the feature brief.
rapprocher_clauses = selectionner_clauses_pertinentes


# ---------------------------------------------------------------------------
# Tâche 7 : Rapprochement Oracle + sémantique (ChromaDB) & comparaison
# ---------------------------------------------------------------------------

def _tronquer_motif(motif: str) -> str:
    texte = " ".join(motif.split())
    if len(texte) <= MOTIF_MAX:
        return texte
    return texte[: MOTIF_MAX - 3].rstrip() + "..."


def _read_clause_text(clause: dict) -> str:
    texte = clause.get("texte") or ""
    if hasattr(texte, "read"):
        texte = texte.read()
    return str(texte)


def _extraire_libelle_clause(clause: dict) -> str:
    titre = (clause.get("titre_section") or "").strip()
    if titre:
        return titre
    ref = (clause.get("reference") or "").strip()
    if ref:
        return ref
    return _read_clause_text(clause)[:120].strip()


def _keyword_match_guarantee(
    clause: dict, garanties_cp: list[dict]
) -> tuple[str, str] | None:
    """Rapproche une clause Oracle de thème 'garanties' avec les garanties du CP."""
    titre_norm = _normalize(clause.get("titre_section") or "")
    titre_canon = _canonical_guarantee(clause.get("titre_section") or "")
    texte_norm = _normalize(_read_clause_text(clause))
    clause_tokens = _significant_tokens(
        f"{clause.get('titre_section') or ''} {_read_clause_text(clause)}"
    )

    best_potentiel: tuple[float, str] | None = None

    for g in garanties_cp:
        libelle = (g.get("libelle") or "").strip()
        if not libelle:
            continue
        lib_canon = _canonical_guarantee(libelle)
        lib_norm = _normalize(libelle)
        lib_tokens = _significant_tokens(libelle)

        if not lib_canon:
            continue

        if (
            lib_canon == titre_canon
            or (len(lib_canon) >= 3 and f" {lib_canon} " in f" {titre_norm} ")
            or (len(lib_norm) >= 3 and f" {lib_norm} " in f" {titre_norm} ")
            or (len(lib_canon) >= 4 and f" {lib_canon} " in f" {texte_norm} ")
        ):
            return (
                StatutPertinence.APPLICABLE.value,
                _tronquer_motif(f"Garantie '{libelle}' rapprochée par mots-clés."),
            )

        sim = _similarity(lib_canon, titre_canon) if titre_canon else 0.0
        overlap = (
            len(lib_tokens & clause_tokens) / len(lib_tokens)
            if lib_tokens
            else 0.0
        )
        score = max(sim, overlap)
        if score >= 0.65 and (best_potentiel is None or score > best_potentiel[0]):
            best_potentiel = (score, libelle)

    if best_potentiel is not None:
        _, libelle = best_potentiel
        return (
            StatutPertinence.POTENTIELLEMENT_APPLICABLE.value,
            _tronquer_motif(
                f"Rapprochement lexical incertain avec la garantie '{libelle}'."
            ),
        )

    return None


def select_clauses_keywords(
    clauses_db: list[dict], garanties_cp: list[dict]
) -> list[tuple[int, str, str]]:
    """Sélectionne les clauses Oracle par règles de thèmes et mots-clés."""
    selections: list[tuple[int, str, str]] = []
    seen: set[int] = set()

    for clause in clauses_db:
        id_clause = clause.get("id_clause")
        if id_clause is None or id_clause in seen:
            continue

        theme = (clause.get("theme") or "autre").strip().lower()
        if theme != "garanties":
            seen.add(id_clause)
            selections.append(
                (
                    int(id_clause),
                    StatutPertinence.APPLICABLE.value,
                    "Clause générale transversale applicable à l'ensemble du contrat.",
                )
            )
            continue

        match = _keyword_match_guarantee(clause, garanties_cp)
        if match is not None:
            statut, motif = match
            seen.add(id_clause)
            selections.append((int(id_clause), statut, motif))

    return selections


def select_clauses_semantic(
    clauses_db: list[dict],
    garanties_cp: list[dict],
    id_version_cg: int,
    *,
    collection=None,
    search_fn: Callable[..., list[dict]] | None = None,
    seuil_applicable: float = SEUIL_SEMANTIQUE_APPLICABLE,
    seuil_potentiel: float = SEUIL_SEMANTIQUE_POTENTIEL,
    top_k: int = TOP_K_PAR_GARANTIE,
) -> list[tuple[int, str, str]]:
    """Sélectionne les clauses via la similarité sémantique ChromaDB.

    Les clauses transversales (`theme != 'garanties'`) restent toujours
    `APPLICABLE`. Les clauses de garanties (`theme == 'garanties'`) sont
    rapprochées des garanties/options du CP par recherche d'embeddings :
    - similarité >= `seuil_applicable` → `APPLICABLE`
    - `seuil_potentiel` <= similarité < `seuil_applicable` → `POTENTIELLEMENT_APPLICABLE`
    """
    if not (0.0 <= seuil_potentiel <= seuil_applicable <= 1.0):
        raise ValueError(
            "Seuils invalides : il faut 0 <= seuil_potentiel <= seuil_applicable <= 1."
        )

    if search_fn is None:
        from src.rag.indexer import search_clauses

        search_fn = search_clauses

    guarantee_ids = {
        int(c["id_clause"])
        for c in clauses_db
        if c.get("id_clause") is not None
        and (c.get("theme") or "").strip().lower() == "garanties"
    }

    best_by_clause: dict[int, tuple[float, str]] = {}
    for g in garanties_cp:
        libelle = (g.get("libelle") or "").strip()
        if not libelle or not guarantee_ids:
            continue

        hits = search_fn(
            libelle,
            top_k=top_k,
            id_version=id_version_cg,
            collection=collection,
        )
        for hit in hits:
            meta = hit.get("metadata") or {}
            cid = meta.get("id_clause")
            hit_version = meta.get("id_version")
            if cid is None or int(cid) not in guarantee_ids:
                continue
            if hit_version is not None and int(hit_version) != int(id_version_cg):
                continue

            distance = float(hit.get("distance", 1.0))
            similarity = max(0.0, min(1.0, 1.0 - distance))
            cid_int = int(cid)
            prev = best_by_clause.get(cid_int)
            if prev is None or similarity > prev[0]:
                best_by_clause[cid_int] = (similarity, libelle)

    selections: list[tuple[int, str, str]] = []
    seen: set[int] = set()

    for clause in clauses_db:
        id_clause = clause.get("id_clause")
        if id_clause is None:
            continue
        cid = int(id_clause)
        if cid in seen:
            continue

        theme = (clause.get("theme") or "autre").strip().lower()
        if theme != "garanties":
            seen.add(cid)
            selections.append(
                (
                    cid,
                    StatutPertinence.APPLICABLE.value,
                    "Clause générale transversale applicable à l'ensemble du contrat.",
                )
            )
            continue

        match = best_by_clause.get(cid)
        if match is None:
            continue

        sim, libelle = match
        if sim >= seuil_applicable:
            seen.add(cid)
            selections.append(
                (
                    cid,
                    StatutPertinence.APPLICABLE.value,
                    _tronquer_motif(
                        f"Rapprochement sémantique fort ({sim:.2f}) avec '{libelle}'."
                    ),
                )
            )
        elif sim >= seuil_potentiel:
            seen.add(cid)
            selections.append(
                (
                    cid,
                    StatutPertinence.POTENTIELLEMENT_APPLICABLE.value,
                    _tronquer_motif(
                        f"Zone grise sémantique ({sim:.2f}) avec '{libelle}' : à vérifier."
                    ),
                )
            )

    return selections


def _merge_selections(
    clauses_db: list[dict],
    keyword_rows: list[tuple[int, str, str]],
    semantic_rows: list[tuple[int, str, str]],
) -> list[tuple[int, str, str]]:
    """Fusionne mots-clés et sémantique sans doublon (`APPLICABLE` prioritaire)."""
    by_id: dict[int, tuple[str, str]] = {}
    for cid, statut, motif in keyword_rows:
        by_id[cid] = (statut, motif)

    for cid, statut, motif in semantic_rows:
        existing = by_id.get(cid)
        if existing is None:
            by_id[cid] = (statut, motif)
        elif (
            existing[0] == StatutPertinence.POTENTIELLEMENT_APPLICABLE.value
            and statut == StatutPertinence.APPLICABLE.value
        ):
            by_id[cid] = (statut, motif)

    ordered: list[tuple[int, str, str]] = []
    seen: set[int] = set()
    for clause in clauses_db:
        cid = clause.get("id_clause")
        if cid is None:
            continue
        cid_int = int(cid)
        if cid_int in by_id and cid_int not in seen:
            seen.add(cid_int)
            statut, motif = by_id[cid_int]
            ordered.append((cid_int, statut, _tronquer_motif(motif)))
    return ordered


def select_clauses(
    conn,
    id_version_cp: int,
    id_version_cg: int,
    *,
    mode: str = "hybride",
    collection=None,
    search_fn: Callable[..., list[dict]] | None = None,
    seuil_applicable: float = SEUIL_SEMANTIQUE_APPLICABLE,
    seuil_potentiel: float = SEUIL_SEMANTIQUE_POTENTIEL,
    top_k: int = TOP_K_PAR_GARANTIE,
) -> list[tuple[int, str, str]]:
    """Point d'entrée contractuel appelé par `workflow.generate_report`."""
    if mode not in {"keywords", "semantic", "hybride"}:
        raise ValueError(f"Mode de matching inconnu : {mode}")

    clauses_db = clause_repository.list_clauses(conn, id_version_cg)
    garanties_cp = garantie_repository.list_garanties(conn, id_version_cp)

    if mode == "keywords":
        return select_clauses_keywords(clauses_db, garanties_cp)

    if mode == "semantic":
        return select_clauses_semantic(
            clauses_db,
            garanties_cp,
            id_version_cg,
            collection=collection,
            search_fn=search_fn,
            seuil_applicable=seuil_applicable,
            seuil_potentiel=seuil_potentiel,
            top_k=top_k,
        )

    keyword_rows = select_clauses_keywords(clauses_db, garanties_cp)
    try:
        semantic_rows = select_clauses_semantic(
            clauses_db,
            garanties_cp,
            id_version_cg,
            collection=collection,
            search_fn=search_fn,
            seuil_applicable=seuil_applicable,
            seuil_potentiel=seuil_potentiel,
            top_k=top_k,
        )
    except Exception:
        return keyword_rows

    return _merge_selections(clauses_db, keyword_rows, semantic_rows)


def comparer_methodes_matching(
    cp_cases: list[dict[str, Any]],
    clauses_db: list[dict],
    id_version_cg: int,
    *,
    collection=None,
    search_fn: Callable[..., list[dict]] | None = None,
    seuil_applicable: float = SEUIL_SEMANTIQUE_APPLICABLE,
    seuil_potentiel: float = SEUIL_SEMANTIQUE_POTENTIEL,
    top_k: int = TOP_K_PAR_GARANTIE,
) -> dict[str, Any]:
    """Compare `keywords`, `semantic` et `hybride` sur plusieurs CP annotés."""
    guarantee_ids = {
        int(c["id_clause"])
        for c in clauses_db
        if c.get("id_clause") is not None
        and (c.get("theme") or "").strip().lower() == "garanties"
    }

    methods = ("keywords", "semantic", "hybride")
    results: dict[str, dict[str, Any]] = {}

    for method in methods:
        per_cp = []
        for case in cp_cases:
            garanties = case["garanties"]
            expected = {int(cid) for cid in case["attendues_garanties"] if int(cid) in guarantee_ids}

            if method == "keywords":
                rows = select_clauses_keywords(clauses_db, garanties)
            elif method == "semantic":
                rows = select_clauses_semantic(
                    clauses_db,
                    garanties,
                    id_version_cg,
                    collection=collection,
                    search_fn=search_fn,
                    seuil_applicable=seuil_applicable,
                    seuil_potentiel=seuil_potentiel,
                    top_k=top_k,
                )
            else:
                kw_rows = select_clauses_keywords(clauses_db, garanties)
                sem_rows = select_clauses_semantic(
                    clauses_db,
                    garanties,
                    id_version_cg,
                    collection=collection,
                    search_fn=search_fn,
                    seuil_applicable=seuil_applicable,
                    seuil_potentiel=seuil_potentiel,
                    top_k=top_k,
                )
                rows = _merge_selections(clauses_db, kw_rows, sem_rows)

            predicted_guarantees = {
                cid for cid, _, _ in rows if cid in guarantee_ids
            }
            nb_app = sum(
                1
                for cid, st, _ in rows
                if cid in guarantee_ids and st == StatutPertinence.APPLICABLE.value
            )
            nb_pot = sum(
                1
                for cid, st, _ in rows
                if cid in guarantee_ids
                and st == StatutPertinence.POTENTIELLEMENT_APPLICABLE.value
            )

            tp = len(predicted_guarantees & expected)
            fp = len(predicted_guarantees - expected)
            fn = len(expected - predicted_guarantees)
            precision = tp / (tp + fp) if (tp + fp) else (1.0 if not expected else 0.0)
            rappel = tp / (tp + fn) if (tp + fn) else 1.0
            f1 = (
                2 * precision * rappel / (precision + rappel)
                if (precision + rappel)
                else 0.0
            )
            per_cp.append(
                {
                    "nom": case["nom"],
                    "tp": tp,
                    "fp": fp,
                    "fn": fn,
                    "precision": round(precision, 4),
                    "rappel": round(rappel, 4),
                    "f1": round(f1, 4),
                    "nb_applicable": nb_app,
                    "nb_potentiel": nb_pot,
                }
            )

        n = len(per_cp) or 1
        results[method] = {
            "par_cp": per_cp,
            "precision_moyenne": round(sum(r["precision"] for r in per_cp) / n, 4),
            "rappel_moyen": round(sum(r["rappel"] for r in per_cp) / n, 4),
            "f1_moyen": round(sum(r["f1"] for r in per_cp) / n, 4),
            "total_applicable": sum(r["nb_applicable"] for r in per_cp),
            "total_potentiel": sum(r["nb_potentiel"] for r in per_cp),
        }

    tie_priority = {"hybride": 3, "semantic": 2, "keywords": 1}
    meilleure = max(
        methods,
        key=lambda m: (results[m]["f1_moyen"], results[m]["rappel_moyen"], tie_priority[m]),
    )

    return {
        "methodes": results,
        "meilleure_methode": meilleure,
    }
