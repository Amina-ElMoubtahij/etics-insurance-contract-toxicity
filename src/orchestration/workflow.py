
"""
Le parcours : process_cp, attach_cg, process_cg, generate_report (+ choose_cg).

Responsable : Driss · Tâches 1 et 2 (board Trello)

Ce fichier ORCHESTRE : il appelle les autres modules dans l'ordre du diagramme
de séquence (docs/architecture/architecture.html, §2). Il ne contient la logique
d'aucun d'eux : pas de SQL, pas de prompt, pas de calcul de score.

Les 3 cas de la CG (architecture.html, §2)
    (a) CG trouvée et analyse réutilisable  -> REUTILISABLE : aucun appel LLM
    (b) CG trouvée, analyse absente ou incompatible -> A_REANALYSER
    (c) CG introuvable -> statut "cg_requise" ; si le produit a des CG qui ne
        correspondent pas assez bien, on les renvoie en `candidats` (choix manuel).

Transactions (les repositories ne font jamais commit, cf. contrats_interface.md)
    Aucune connexion Oracle n'est gardée ouverte pendant un appel LLM (lent) :
    1. lecture courte (document déjà vu ?)  -> connexion fermée
    2. appels LLM (type, extraction, contrôles)  -> aucune connexion
    3. écriture CP / CG / structure / lien  -> UNE transaction, validée à la sortie du
       `with get_connection()` ; une exception annule tout (rien n'est écrit)
    4. analyse des clauses (classifier.analyze_pending) -> sa propre connexion,
       donc l'étape 3 doit être validée AVANT (sinon elle ne verrait pas la CG)
    5. rapport -> nouvelle transaction

Les fonctions des autres modules sont appelées par leur module (`ingest.ingest_pdf(...)`,
pas `from ... import`), pour que les tests puissent les remplacer avec monkeypatch.
Les fonctions attendues sont listées dans docs/contrats_interface.md.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import date, datetime
import logging
from pathlib import Path
import re
from typing import Any
import unicodedata

_logger = logging.getLogger(__name__)

from src.database import (
    assureur_repository,
    clause_repository,
    document_repository,
    garantie_repository,
    produit_repository,
    rapport_repository,
    section_repository,
)
from src.database.connection import get_connection
from src.ingestion import ingest
from src.report import matching, scoring
from src.structuration import doc_type, extractor, privacy, validator
from src.toxicity import cache, classifier

CP, CG = "CP", "CG"

# Statuts renvoyés à l'API
STATUT_RAPPORT = "rapport"
STATUT_CG_REQUISE = "cg_requise"
STATUT_CG_ANALYSEE = "cg_analysee"

# Cas de la CG (a) et (b)
CAS_REUTILISABLE = "REUTILISABLE"
CAS_A_REANALYSER = "A_REANALYSER"

# Pourquoi la CG n'a pas été rattachée
MOTIF_INTROUVABLE = "cg_introuvable"
MOTIF_PLUSIEURS = "plusieurs_candidates"
MOTIF_AUCUNE_CORRESPONDANCE = "aucune_correspondance_fiable"
MOTIF_NON_STRUCTUREE = "cg_non_structuree"

MENTION_CG_INCERTAINE = (
    "La version des conditions générales n'a pas pu être confirmée avec "
    "certitude : l'analyse porte sur la CG retenue, qui peut différer de "
    "celle de votre contrat."
)

_LIBELLES_TYPE = {
    "CP": "un contrat particulier (CP)",
    "CG": "des conditions générales (CG)",
    "AVENANT": "un avenant",
    "ANNEXE": "une annexe",
    "NOTICE": "une notice",
}


# --------------------------------------------------------------------------- erreurs

class WorkflowError(Exception):
    """Base : le message est écrit pour être affiché à l'utilisateur."""


class DocumentInattendu(WorkflowError):
    """Mauvais type de document."""


class DocumentRejete(WorkflowError):
    """Le document n'a pas passé les contrôles."""


class CGIncoherente(WorkflowError):
    """La CG d'un autre assureur, produit ou référence que le CP."""


class CGDejaLiee(WorkflowError):
    """Le CP est déjà relié à une autre CG."""


class CGNonStructuree(WorkflowError):
    """La CG est en base mais sans clauses."""


# --------------------------------------------------------------------------- résultats

@dataclass
class RechercheCG:
    """Résultat de find_cg_for_cp."""
    cg: dict | None = None
    candidats: list[dict] = field(default_factory=list)
    motif: str | None = None


@dataclass
class ResultatParcours:
    """Résultat du parcours."""
    statut: str
    id_version_cp: int | None = None
    id_version_cg: int | None = None
    id_rapport: int | None = None
    cas_cg: str | None = None
    motif: str | None = None
    candidats: list[dict] = field(default_factory=list)
    attendu: dict | None = None
    deja_traite: bool = False

    def to_dict(self) -> dict:
        return asdict(self)


# =========================================================================== Tâche 1

def process_cp(pdf_path: str | Path) -> ResultatParcours:
    """POST /cp : du PDF du CP jusqu'au rapport, ou jusqu'à la demande de CG."""
    from src.orchestration.graph import run_cp

    return run_cp(pdf_path)


def _preparer_cp(doc: dict):
    """Recherche de CG et préparation CP ; retourne un résultat terminal ou les IDs."""

    with get_connection() as conn:
        connu = document_repository.find_version_by_hash(
            conn, doc["hash_contenu"]
        )
        id_cg_existante, dernier = None, None

        if connu is not None:
            _exiger_type(connu["type_document"], CP)
            id_cg_existante = document_repository.get_cg_of_cp(
                conn, connu["id_version"]
            )
            if id_cg_existante is not None:
                dernier = rapport_repository.get_dernier_rapport(
                    conn, connu["id_version"]
                )

    if id_cg_existante is not None:
        id_cp = connu["id_version"]
        if dernier is not None and dernier["id_version_cg"] == id_cg_existante:
            return ResultatParcours(
                STATUT_RAPPORT,
                id_cp,
                id_cg_existante,
                dernier["id_rapport"],
                deja_traite=True,
            )

        return id_cp, id_cg_existante, True

    cp = _extraire_cp(doc["texte"])

    with get_connection() as conn:
        if connu is None:
            id_cp, id_produit = _enregistrer_cp(
                conn, cp, doc["hash_contenu"]
            )
        else:
            id_cp, id_produit = connu["id_version"], connu["id_produit"]

        recherche = find_cg_for_cp(
            conn, id_produit, cp["reference_cg"], cp["version_cg"]
        )

        if recherche.cg is None:
            return ResultatParcours(
                STATUT_CG_REQUISE,
                id_cp,
                motif=recherche.motif,
                candidats=[_candidat(c) for c in recherche.candidats],
                attendu=_attendu(cp),
            )

        id_cg = recherche.cg["id_version"]

        if not clause_repository.list_clauses(conn, id_cg):
            return ResultatParcours(
                STATUT_CG_REQUISE,
                id_cp,
                motif=MOTIF_NON_STRUCTUREE,
                attendu=_attendu(cp),
            )

        _lier(conn, id_cp, id_cg)
        incertaine = not _confirmee(
            recherche.cg, cp["reference_cg"], cp["version_cg"]
        )

    return id_cp, id_cg, incertaine


def attach_cg(
    id_version_cp: int,
    pdf_path: str | Path,
    *,
    reference_attendue: str | None = None,
    version_attendue: str | None = None,
) -> ResultatParcours:
    """POST /cp/{id}/cg : l'utilisateur dépose la CG demandée."""
    doc = ingest.ingest_pdf(pdf_path)

    id_cg = _traiter_cg(
        doc,
        id_version_cp=id_version_cp,
        reference_attendue=reference_attendue,
    )

    with get_connection() as conn:
        cg = document_repository.get_version(conn, id_cg)

    incertaine = not _confirmee(
        cg, reference_attendue, version_attendue
    )

    return _finaliser(
        id_version_cp, id_cg, cg_incertaine=incertaine
    )


def choose_cg(
    id_version_cp: int,
    id_version_cg: int,
) -> ResultatParcours:
    """Choix manuel d'une CG candidate."""
    with get_connection() as conn:
        cp = _charger_version(conn, id_version_cp, CP)
        cg = _charger_version(conn, id_version_cg, CG)

        _exiger_produits_compatibles(conn, cp, cg["id_produit"])

        if not clause_repository.list_clauses(conn, id_version_cg):
            raise CGNonStructuree(
                "Cette CG n'a pas de clauses en base : déposez-la à nouveau."
            )

        _lier(conn, id_version_cp, id_version_cg)

    return _finaliser(
        id_version_cp, id_version_cg, cg_incertaine=True
    )


def process_cg(
    pdf_path: str | Path,
    *,
    identite: dict | None = None,
) -> ResultatParcours:
    """Mode corpus : une CG sans CP."""
    from src.orchestration.graph import run_corpus

    return run_corpus(pdf_path, identite=identite)


def generate_report(
    id_version_cp: int,
    *,
    cg_incertaine: bool = True,
) -> int:
    """Génère le rapport d'un CP dont la CG est liée et analysée."""
    with get_connection() as conn:
        id_cg = document_repository.get_cg_of_cp(
            conn, id_version_cp
        )

        if id_cg is None:
            raise WorkflowError(
                "Ce contrat n'est relié à aucune CG : déposez-la d'abord."
            )

        selections = matching.select_clauses(
            conn, id_version_cp, id_cg
        )

        rapport = scoring.build_report(
            conn,
            id_version_cp,
            id_cg,
            selections,
            cg_incertaine=cg_incertaine,
        )

        limites = _avec_mention_incertaine(
            rapport["limites"], cg_incertaine
        )

        return rapport_repository.create_rapport(
            conn,
            id_version_cp,
            id_cg,
            rapport["niveau_risque"],
            rapport["synthese"],
            limites,
            selections,
        )


# =========================================================================== Tâche 2

def find_cg_for_cp(
    conn,
    id_produit: int,
    reference: str | None = None,
    numero_version: str | None = None,
) -> RechercheCG:
    """Cherche la bonne CG pour un CP."""
    reference = _vide_en_none(reference)
    numero_version = _vide_en_none(numero_version)

    exactes = document_repository.find_cg(
        conn, id_produit, reference, numero_version
    )

    if len(exactes) == 1:
        return RechercheCG(cg=exactes[0])

    if len(exactes) > 1:
        return RechercheCG(
            candidats=exactes,
            motif=MOTIF_PLUSIEURS,
        )

    if reference is None and numero_version is None:
        return RechercheCG(motif=MOTIF_INTROUVABLE)

    autres = document_repository.find_cg(conn, id_produit)

    if not autres:
        return RechercheCG(motif=MOTIF_INTROUVABLE)

    return RechercheCG(
        candidats=autres,
        motif=MOTIF_AUCUNE_CORRESPONDANCE,
    )


# =========================================================================== internes

def _finaliser(
    id_cp: int,
    id_cg: int,
    *,
    cg_incertaine: bool,
) -> ResultatParcours:
    """Analyse la CG si besoin, puis génère le rapport."""
    cas = _preparer_analyse_cg(id_cg)
    id_rapport = generate_report(
        id_cp, cg_incertaine=cg_incertaine
    )

    return ResultatParcours(
        STATUT_RAPPORT,
        id_cp,
        id_cg,
        id_rapport,
        cas_cg=cas,
    )


def _preparer_analyse_cg(id_cg: int) -> str:
    """Analyse les clauses si les analyses ne sont pas réutilisables."""
    if _cg_reutilisable(id_cg):
        return CAS_REUTILISABLE
    return _analyser_cg(id_cg)


def _cg_reutilisable(id_cg: int) -> bool:
    with get_connection() as conn:
        if not clause_repository.list_clauses(conn, id_cg):
            raise CGNonStructuree(
                "Cette CG n'a pas de clauses en base : déposez-la à nouveau."
            )

        reutilisable = cache.is_cg_reusable(conn, id_cg)

    return reutilisable


def _analyser_cg(id_cg: int) -> str:
    classifier.analyze_pending(id_cg)
    return CAS_A_REANALYSER


def _traiter_cg(
    doc: dict,
    *,
    id_version_cp: int | None = None,
    reference_attendue: str | None = None,
    identite: dict | None = None,
) -> int:
    """Retrouve la CG ou l'enregistre."""
    cp, connu, id_cg = _chercher_cg_deposee(doc, id_version_cp, reference_attendue)
    if id_cg is not None:
        return id_cg
    identite = _classifier_cg_deposee(doc, connu, identite)
    sections = _extraire_structure(doc["texte"])
    return _persister_cg_deposee(doc, cp, connu, identite, sections,
                                 id_version_cp, reference_attendue)


def _chercher_cg_deposee(doc, id_version_cp=None, reference_attendue=None):
    """Recherche et contrôles existants, sans appel LLM."""
    with get_connection() as conn:
        cp = (
            _charger_version(conn, id_version_cp, CP)
            if id_version_cp is not None
            else None
        )

        connu = document_repository.find_version_by_hash(
            conn, doc["hash_contenu"]
        )

        if connu is not None:
            _exiger_type(connu["type_document"], CG)

            if cp is not None:
                _exiger_produits_compatibles(
                    conn,
                    cp,
                    connu["id_produit"],
                    reference_attendue=reference_attendue,
                    reference_cg=connu.get("reference"),
                )

            _exiger_meme_reference(
                reference_attendue, connu["reference"]
            )

            if clause_repository.list_clauses(
                conn, connu["id_version"]
            ):
                if cp is not None:
                    _lier(conn, id_version_cp, connu["id_version"])

                return cp, connu, connu["id_version"]

    return cp, connu, None


def _classifier_cg_deposee(doc, connu, identite=None):
    """Classification et identité, hors connexion Oracle."""
    # 2. Hors connexion : appels LLM.
    if connu is None:
        _exiger_type(
            _detecter_type(doc["texte"]), CG
        )
        identite = _identite_cg(
            identite, doc["texte"]
        )

    return identite


def _persister_cg_deposee(doc, cp, connu, identite, sections,
                          id_version_cp=None, reference_attendue=None):
    """Enregistrement transactionnel existant."""
    # 3. Enregistrement dans une seule transaction.
    with get_connection() as conn:
        if connu is None:
            _exiger_meme_reference(
                reference_attendue, identite["reference"]
            )

            if cp is not None:
                id_produit = _resoudre_produit_cg_pour_cp(
                    conn, cp, identite, reference_attendue
                )
            else:
                id_assureur = assureur_repository.get_or_create_assureur(
                    conn, identite["assureur"]
                )
                id_produit = produit_repository.get_or_create_produit(
                    conn,
                    id_assureur,
                    identite["produit"],
                )

            id_cg = document_repository.create_version(
                conn,
                id_produit,
                CG,
                doc["hash_contenu"],
                reference=identite["reference"],
                numero_version=identite["numero_version"],
            )
        else:
            id_cg = connu["id_version"]

            if section_repository.list_sections(conn, id_cg):
                raise WorkflowError(
                    "Cette CG est déjà partiellement enregistrée : "
                    "contactez l'équipe technique avant de la redéposer."
                )

        _enregistrer_structure(conn, id_cg, sections)

        if cp is not None:
            _lier(conn, id_version_cp, id_cg)

    _indexer_cg_rag(id_cg)
    return id_cg


def _indexer_cg_rag(id_cg: int) -> None:
    """Indexe la CG dans ChromaDB après validation Oracle (sans bloquer le parcours)."""
    try:
        from src.rag import indexer

        with get_connection() as conn:
            indexer.index_corpus(conn, id_version=id_cg)
    except Exception as exc:
        _logger.warning("Indexation RAG ignorée pour la CG %s : %s", id_cg, exc)


def _extraire_cp(texte: str) -> dict:
    """Anonymise le texte avant les appels LLM."""
    texte = privacy.remove_personal_data(texte)

    _exiger_type(_detecter_type(texte), CP)

    cp = extractor.extract_cp(texte)

    _exiger_valide(
        validator.validate_cp(cp, texte)
    )

    return _lire_cp(cp)


def _lire_cp(cp) -> dict:
    """Convertit CPExtracted en dictionnaire exploitable."""
    assureur = _vide_en_none(cp.assureur)
    produit = _vide_en_none(cp.produit)

    if assureur is None or produit is None:
        raise DocumentRejete(
            "L'assureur ou le produit n'a pas pu être lu dans ce contrat."
        )

    return {
        "assureur": assureur,
        "produit": produit,
        "reference_cg": _vide_en_none(cp.reference_cg),
        "version_cg": _vide_en_none(cp.version_cg),
        "garanties": [
            (g, "GARANTIE")
            for g in map(_vide_en_none, cp.garanties or [])
            if g
        ] + [
            (o, "OPTION")
            for o in map(_vide_en_none, cp.options or [])
            if o
        ],
    }


def _enregistrer_cp(
    conn,
    cp: dict,
    hash_contenu: str,
) -> tuple[int, int]:
    id_assureur = assureur_repository.get_or_create_assureur(
        conn, cp["assureur"]
    )

    id_produit = produit_repository.get_or_create_produit(
        conn, id_assureur, cp["produit"]
    )

    id_cp = document_repository.create_version(
        conn, id_produit, CP, hash_contenu
    )

    for libelle, type_garantie in cp["garanties"]:
        garantie_repository.insert_garantie(
            conn, id_cp, libelle, type_garantie
        )

    return id_cp, id_produit


# =========================================================================== Tâche 6
# Protection des données personnelles avant les appels LLM.

def _identite_cg(
    identite: dict | None,
    texte: str,
) -> dict:
    if identite is None:
        texte_anonyme = privacy.remove_personal_data(texte)

        brut = extractor.extract_cg_identity(texte_anonyme)

        _exiger_valide(
            validator.validate_cg_identity(
                brut, texte_anonyme
            )
        )

        identite = {
            "assureur": brut.assureur,
            "produit": brut.produit,
            "reference": brut.reference,
            "numero_version": brut.numero_version,
        }

    identite = {
        "reference": None,
        "numero_version": None,
        **identite,
    }

    identite = {
        k: _vide_en_none(v)
        for k, v in identite.items()
    }

    if (
        identite["assureur"] is None
        or identite["produit"] is None
    ):
        raise DocumentRejete(
            "L'assureur ou le produit n'a pas pu être lu dans cette CG."
        )

    return identite


def _extraire_structure(texte: str) -> list:
    """Anonymise le texte avant l'extraction de la structure CG."""
    texte_anonyme = privacy.remove_personal_data(texte)

    sections = extractor.extract_structure(texte_anonyme)

    _exiger_valide(
        validator.validate_structure(
            sections, texte_anonyme
        )
    )

    if _compter_clauses(sections) == 0:
        raise DocumentRejete(
            "Aucune clause n'a pu être extraite de ce document."
        )

    return sections


def _compter_clauses(sections: list) -> int:
    return sum(
        len(s.clauses or [])
        + _compter_clauses(s.sous_sections or [])
        for s in sections
    )


def _enregistrer_structure(
    conn,
    id_version: int,
    sections: list,
    id_parent: int | None = None,
) -> None:
    """Enregistre les sections, sous-sections et clauses."""
    for s in sections:
        id_section = section_repository.insert_section(
            conn,
            id_version,
            s.titre,
            s.niveau,
            s.ordre,
            s.page_debut,
            s.page_fin,
            id_section_parent=id_parent,
        )

        for c in s.clauses or []:
            clause_repository.insert_clause(
                conn,
                id_section,
                c.texte,
                c.theme,
                c.ordre,
                reference=c.reference,
            )

        _enregistrer_structure(
            conn,
            id_version,
            s.sous_sections or [],
            id_section,
        )


def _detecter_type(texte: str) -> str:
    """Détecte le type après anonymisation."""
    texte_anonyme = privacy.remove_personal_data(texte)

    return doc_type.detect_document_type(
        texte_anonyme
    )["type_document"]


def _charger_version(
    conn,
    id_version: int,
    type_attendu: str,
) -> dict:
    version = document_repository.get_version(
        conn, id_version
    )

    if version is None:
        raise WorkflowError(
            f"Document introuvable (version {id_version})."
        )

    _exiger_type(
        version["type_document"], type_attendu
    )

    return version


def _lier(
    conn,
    id_cp: int,
    id_cg: int,
) -> None:
    """Relie un CP à une CG."""
    existante = document_repository.get_cg_of_cp(
        conn, id_cp
    )

    if existante == id_cg:
        return

    if existante is not None:
        raise CGDejaLiee(
            "Ce contrat est déjà relié à une autre CG : "
            "il ne peut pas en avoir deux."
        )

    document_repository.link_versions(
        conn, id_cp, id_cg, "SE_REFERE_A"
    )


def _exiger_type(
    trouve: str,
    attendu: str,
) -> None:
    if trouve != attendu:
        raise DocumentInattendu(
            f"Ce document est {_LIBELLES_TYPE.get(trouve, trouve)} ; "
            f"{_LIBELLES_TYPE.get(attendu, attendu)} était attendu."
        )


def _exiger_valide(problemes: Any) -> None:
    """Les contrôles lèvent une exception ou renvoient une liste."""
    if problemes:
        raise DocumentRejete(
            problemes
            if isinstance(problemes, str)
            else " ; ".join(map(str, problemes))
        )


_MOTS_GENERIQUES_IDENTITE = frozenset({
    "conditions", "generales", "particulieres", "contrat",
    "assurance", "assurances", "complementaire", "multirisque",
    "formule", "notice", "maroc", "sa",
    "d", "de", "du", "des", "la", "le", "les", "l", "et", "en", "pour",
    "cg", "cp",
})


def normaliser_identite(texte: str | None) -> str:
    """Normalise un nom d'assureur ou de produit pour comparaison tolérante."""
    if texte is None or not str(texte).strip():
        return ""
    sans_accents = "".join(
        ch for ch in unicodedata.normalize("NFKD", str(texte).lower())
        if not unicodedata.combining(ch)
    )
    propre = re.sub(r"[^a-z0-9]+", " ", sans_accents).strip()
    tokens = propre.split()
    filtres = [tok for tok in tokens if tok not in _MOTS_GENERIQUES_IDENTITE]
    return " ".join(filtres) if filtres else " ".join(tokens)


def _noms_compatibles(nom_a: str | None, nom_b: str | None) -> bool:
    """Vérifie si deux libellés normalisés désignent le même assureur ou produit."""
    norm_a = normaliser_identite(nom_a)
    norm_b = normaliser_identite(nom_b)
    if not norm_a or not norm_b:
        return False
    if norm_a == norm_b or norm_a.replace(" ", "") == norm_b.replace(" ", ""):
        return True
    tokens_a = set(norm_a.split())
    tokens_b = set(norm_b.split())
    if tokens_a <= tokens_b or tokens_b <= tokens_a:
        return True
    court, long_ = (norm_a, norm_b) if len(norm_a) <= len(norm_b) else (norm_b, norm_a)
    if len(court) >= 4 and court in long_:
        return True
    inter = tokens_a & tokens_b
    recouvrement = len(inter) / min(len(tokens_a), len(tokens_b))
    jaccard = len(inter) / len(tokens_a | tokens_b)
    return (len(inter) >= 2 and recouvrement >= 0.66) or jaccard >= 0.6


def _lire_produit(
    conn,
    id_produit: int,
    fallback: dict | None = None,
) -> dict | None:
    """Charge le produit et son assureur sans casser les doubles de tests."""
    if fallback is not None:
        assureur = fallback.get("nom_assureur") or fallback.get("assureur")
        produit = fallback.get("nom_produit") or fallback.get("produit")
        if assureur and produit:
            return {
                "id_produit": id_produit,
                "nom_assureur": assureur,
                "nom_produit": produit,
            }
    get_produit_fn = getattr(produit_repository, "get_produit", None)
    if not callable(get_produit_fn):
        return None
    try:
        return get_produit_fn(conn, id_produit)
    except AttributeError:
        return None


def _formater_detail_comparaison(
    detail_cp: str | None,
    detail_cg: str | None,
) -> str:
    """Formate les valeurs comparées CP vs CG pour le message d'erreur 422."""
    return f"(CP : {detail_cp or 'inconnu'} vs CG : {detail_cg or 'inconnu'})"


def _compatibilite_identites(
    info_cp: dict,
    assureur_cg: str | None,
    produit_cg: str | None,
    reference_attendue: str | None,
    reference_cg: str | None,
) -> bool:
    """Tolère les variantes d'intitulé produit ou la correspondance exacte de référence."""
    assureur_ok = _noms_compatibles(info_cp.get("nom_assureur"), assureur_cg)
    produit_ok = _noms_compatibles(info_cp.get("nom_produit"), produit_cg)
    ref_att = _vide_en_none(reference_attendue)
    ref_cg = _vide_en_none(reference_cg)
    ref_exacte = ref_att is not None and ref_cg is not None and _cle(ref_att) == _cle(ref_cg)
    return assureur_ok and (produit_ok or ref_exacte)


def _resoudre_produit_cg_pour_cp(
    conn,
    cp: dict,
    identite: dict,
    reference_attendue: str | None,
) -> int:
    """Vérifie la compatibilité CP/CG et rattache au produit du CP sans créer de doublon."""
    info_cp = _lire_produit(conn, cp["id_produit"], fallback=cp)
    detail_cg = (
        f"assureur='{identite.get('assureur')}', "
        f"produit='{identite.get('produit')}'"
    )
    if info_cp is not None:
        detail_cp = (
            f"assureur='{info_cp.get('nom_assureur')}', "
            f"produit='{info_cp.get('nom_produit')}'"
        )
        if _compatibilite_identites(
            info_cp,
            identite.get("assureur"),
            identite.get("produit"),
            reference_attendue,
            identite.get("reference"),
        ):
            return cp["id_produit"]
        _exiger_meme_produit(
            cp["id_produit"],
            -1,
            detail_cp=detail_cp,
            detail_cg=detail_cg,
        )

    id_assureur = assureur_repository.get_or_create_assureur(
        conn, identite["assureur"]
    )
    id_produit = produit_repository.get_or_create_produit(
        conn, id_assureur, identite["produit"]
    )
    _exiger_meme_produit(
        cp["id_produit"],
        id_produit,
        detail_cg=detail_cg,
    )
    return id_produit


def _exiger_produits_compatibles(
    conn,
    cp: dict,
    id_produit_cg: int,
    *,
    reference_attendue: str | None = None,
    reference_cg: str | None = None,
) -> None:
    """Vérifie la compatibilité entre deux produits Oracle déjà persistés."""
    if cp["id_produit"] == id_produit_cg:
        return
    info_cp = _lire_produit(conn, cp["id_produit"], fallback=cp)
    info_cg = _lire_produit(conn, id_produit_cg)
    if info_cp is not None and info_cg is not None:
        if _compatibilite_identites(
            info_cp,
            info_cg.get("nom_assureur"),
            info_cg.get("nom_produit"),
            reference_attendue,
            reference_cg,
        ):
            return
        detail_cp = (
            f"assureur='{info_cp.get('nom_assureur')}', "
            f"produit='{info_cp.get('nom_produit')}'"
        )
        detail_cg = (
            f"assureur='{info_cg.get('nom_assureur')}', "
            f"produit='{info_cg.get('nom_produit')}'"
        )
    else:
        detail_cp = None
        detail_cg = None
    _exiger_meme_produit(
        cp["id_produit"],
        id_produit_cg,
        detail_cp=detail_cp,
        detail_cg=detail_cg,
    )


def _exiger_meme_produit(
    id_produit_cp: int,
    id_produit_cg: int,
    *,
    detail_cp: str | None = None,
    detail_cg: str | None = None,
) -> None:
    if id_produit_cp != id_produit_cg:
        details = _formater_detail_comparaison(
            detail_cp or f"id_produit={id_produit_cp}",
            detail_cg or f"id_produit={id_produit_cg}",
        )
        raise CGIncoherente(
            "Cette CG appartient à un autre assureur ou à un autre produit "
            "que votre contrat. Un rapport établi avec une mauvaise CG "
            f"serait faux : elle est refusée {details}."
        )


def _exiger_meme_reference(
    attendue: str | None,
    trouvee: str | None,
) -> None:
    """Refuse deux références connues et différentes."""
    attendue = _vide_en_none(attendue)
    trouvee = _vide_en_none(trouvee)

    if (
        attendue is not None
        and trouvee is not None
        and _cle(attendue) != _cle(trouvee)
    ):
        raise CGIncoherente(
            f"Cette CG porte la référence « {trouvee} » "
            f"alors que votre contrat cite « {attendue} »."
        )


def _confirmee(
    cg: dict,
    reference: str | None,
    version: str | None,
) -> bool:
    """Vrai si référence et version sont toutes deux confirmées."""
    reference = _vide_en_none(reference)
    version = _vide_en_none(version)

    return (
        reference is not None
        and version is not None
        and _cle(cg.get("reference")) == _cle(reference)
        and _cle(cg.get("numero_version")) == _cle(version)
    )


def _avec_mention_incertaine(
    limites: Any,
    cg_incertaine: bool,
) -> Any:
    """Ajoute une mention si la CG est incertaine."""
    if not cg_incertaine:
        return limites

    if isinstance(limites, (list, tuple)):
        deja = any(
            "incertain" in str(x).lower()
            for x in limites
        )

        return (
            list(limites)
            if deja
            else [*limites, MENTION_CG_INCERTAINE]
        )

    texte = str(limites).strip() if limites else ""

    if "incertain" in texte.lower():
        return texte

    return (
        f"{texte}\n- {MENTION_CG_INCERTAINE}"
        if texte
        else MENTION_CG_INCERTAINE
    )


def _vide_en_none(valeur: Any) -> str | None:
    """Normalise une chaîne vide en None."""
    if valeur is None:
        return None

    texte = " ".join(str(valeur).split())

    return texte or None


def _cle(texte: str | None) -> str | None:
    """Comparaison tolérante aux espaces et à la casse."""
    if texte is None:
        return None

    return (
        " ".join(
            texte.replace("’", "'")
            .replace("‘", "'")
            .split()
        )
        .casefold()
    )


def _iso(valeur: Any) -> Any:
    return (
        valeur.isoformat()
        if isinstance(valeur, (date, datetime))
        else valeur
    )


def _candidat(cg: dict) -> dict:
    """Prépare une candidate pour la réponse API."""
    return {
        k: _iso(cg.get(k))
        for k in (
            "id_version",
            "reference",
            "numero_version",
            "date_effet",
            "date_depot",
        )
    }


def _attendu(cp: dict) -> dict:
    return {
        k: cp[k]
        for k in (
            "assureur",
            "produit",
            "reference_cg",
            "version_cg",
        )
    }
