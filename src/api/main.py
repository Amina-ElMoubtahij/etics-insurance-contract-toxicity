"""Passerelle FastAPI ETICS branchée sur le pipeline réel Oracle / Workflow / RAG / Analytics."""
from __future__ import annotations

import itertools
import os
import re
from pathlib import Path
from threading import Lock
from typing import Annotated, Any
from urllib.parse import urlsplit
from uuid import uuid4

from fastapi import FastAPI, File, HTTPException, Query, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field
from starlette.datastructures import UploadFile as StarletteUploadFile

from config.settings import ROOT, settings
from src.api.chat_routes import router as chat_router
from src.database import (
    document_repository,
    garantie_repository,
    rapport_repository,
)
from src.database.connection import fetch_all, get_connection
from src.ingestion.pdf_extractor import PDFExtractionError, ScannedPDFError
from src.orchestration import workflow
from src.orchestration.workflow import (
    CGDejaLiee,
    CGIncoherente,
    CGNonStructuree,
    DocumentInattendu,
    DocumentRejete,
    WorkflowError,
)
from src.report.matching import ClauseCG, ContratCP, selectionner_clauses_pertinentes
from src.report.scoring import (
    ClauseEvaluee,
    EvaluationToxicite,
    calculer_rapport_scoring,
)

MAX_PDF_BYTES = 25 * 1024 * 1024
DEMO_MODE = settings.demo_mode


def _frontend_origins() -> list[str]:
    configured = os.getenv("FRONTEND_ORIGINS")
    origins = (
        [origin.strip() for origin in configured.split(",") if origin.strip()]
        if configured
        else ["http://localhost:3000", "http://localhost:5173", "http://127.0.0.1:5173"]
    )
    if not origins or "*" in origins:
        raise RuntimeError("FRONTEND_ORIGINS doit contenir des origines explicites, sans wildcard.")
    for origin in origins:
        parsed = urlsplit(origin)
        if (
            parsed.scheme not in {"http", "https"}
            or not parsed.netloc
            or parsed.path
            or parsed.query
            or parsed.fragment
        ):
            raise RuntimeError(f"Origine frontend invalide dans FRONTEND_ORIGINS : {origin}")
    return origins


class SelectionCG(BaseModel):
    cg_id: int | str


app = FastAPI(
    title="ETICS API",
    description="Passerelle FastAPI ETICS (pipeline réel Oracle/LLM/RAG + mode démo optionnel).",
    version="1.0.0",
)
app.include_router(chat_router)
app.add_middleware(
    CORSMiddleware,
    allow_origins=_frontend_origins(),
    allow_credentials=False,
    allow_methods=["GET", "POST", "OPTIONS"],
    allow_headers=["Content-Type"],
)

_lock = Lock()
_cp_counter = itertools.count(1)
_report_counter = itertools.count(1)
_contracts: dict[str, dict[str, Any]] = {}
_reports: dict[str, dict[str, Any]] = {}


@app.get("/health", summary="Vérifier la disponibilité de l’API")
async def health() -> dict[str, str]:
    return {"status": "ok", "service": "ETICS API"}


async def validate_pdf(file: UploadFile) -> bytes:
    content_type = (file.content_type or "").split(";", maxsplit=1)[0].strip().lower()
    filename = (file.filename or "").lower()
    is_pdf_mime = content_type == "application/pdf"
    is_pdf_unnamed_type = content_type in {"", "application/octet-stream"} and filename.endswith(".pdf")
    if not (is_pdf_mime or is_pdf_unnamed_type):
        raise HTTPException(status_code=400, detail="Le fichier doit être un PDF")
    content = await file.read(MAX_PDF_BYTES + 1)
    if len(content) > MAX_PDF_BYTES:
        raise HTTPException(status_code=413, detail="Le fichier PDF dépasse la limite de 25 Mo")
    if b"%PDF-" not in content[:1024]:
        raise HTTPException(status_code=400, detail="Le contenu du fichier n’est pas un PDF valide")
    return content


def _save_upload_pdf(content: bytes, original_name: str) -> Path:
    settings.upload_dir.mkdir(parents=True, exist_ok=True)
    stem = re.sub(r"[^A-Za-z0-9_.-]+", "_", Path(original_name or "document.pdf").name)
    if not stem.lower().endswith(".pdf"):
        stem = f"{stem}.pdf"
    destination = settings.upload_dir / f"{uuid4().hex}_{stem}"
    destination.write_bytes(content)
    return destination


# ---------------------------------------------------------------------------
# Helpers mode réel (Oracle + Workflow + SQL Analytics)
# ---------------------------------------------------------------------------

def _cp_metadata_from_oracle(conn, id_version_cp: int) -> dict[str, Any]:
    cur = conn.cursor()
    cur.execute(
        """SELECT a.nom_assureur AS assureur, p.nom_produit AS produit,
                  d.reference AS reference, v.numero_version AS numero_version
           FROM DOCUMENT_VERSION v
           JOIN DOCUMENT d ON d.id_document = v.id_document
           JOIN PRODUIT p ON p.id_produit = d.id_produit
           JOIN ASSUREUR a ON a.id_assureur = p.id_assureur
           WHERE v.id_version = :v""",
        v=id_version_cp,
    )
    rows = fetch_all(cur)
    meta = rows[0] if rows else {}
    garanties = [
        g["libelle"]
        for g in garantie_repository.list_garanties(conn, id_version_cp)
        if g.get("libelle")
    ]
    meta["garanties"] = garanties
    return meta


def _format_candidate_cg(candidate: dict[str, Any]) -> dict[str, Any]:
    ref = candidate.get("reference") or "Conditions Générales"
    ver = candidate.get("numero_version")
    titre = f"{ref} — v{ver}" if ver else str(ref)
    date_effet = candidate.get("date_effet")
    if hasattr(date_effet, "isoformat"):
        date_effet = date_effet.isoformat()
    return {
        "cg_id": candidate["id_version"],
        "id_version": candidate["id_version"],
        "titre": titre,
        "reference": candidate.get("reference"),
        "numero_version": ver,
        "date_revision": date_effet,
        "date_effet": date_effet,
    }


def _format_real_report(rapport: dict[str, Any]) -> dict[str, Any]:
    clauses_raw = rapport.get("clauses") or []
    applicable_scores: list[int] = []
    applicable_priority = 0
    formatted_clauses: list[dict[str, Any]] = []

    for c in clauses_raw:
        score = int(c["score"]) if c.get("score") is not None else 0
        sujet_sensible = bool(c.get("sujet_sensible"))
        prioritaire = score >= 2 or sujet_sensible
        statut_sel = c.get("statut") or "APPLICABLE"

        if statut_sel == "APPLICABLE" and c.get("score") is not None:
            applicable_scores.append(score)
            if prioritaire:
                applicable_priority += 1

        evals = c.get("evaluations") or []
        oui_justifs = [
            f"{ev['code']} : {ev['justification']}"
            for ev in evals
            if str(ev.get("resultat", "")).upper() == "OUI" and ev.get("justification")
        ]
        explication = (
            " ; ".join(oui_justifs)
            if oui_justifs
            else (c.get("motif") or "Aucun signal de toxicité relevé sur T01–T06.")
        )

        texte_clause = c.get("texte") or ""
        if hasattr(texte_clause, "read"):
            texte_clause = texte_clause.read()

        formatted_clauses.append(
            {
                "id_clause": c["id_clause"],
                "reference": c.get("reference") or f"Clause {c['id_clause']}",
                "categorie": c.get("theme") or "autre",
                "theme": c.get("theme") or "autre",
                "titre_section": c.get("titre_section"),
                "score": c.get("score"),
                "prioritaire": prioritaire,
                "sujet_sensible": sujet_sensible,
                "statut_selection": statut_sel,
                "motif": c.get("motif"),
                "extrait": str(texte_clause),
                "texte": str(texte_clause),
                "page": c.get("page_debut"),
                "page_debut": c.get("page_debut"),
                "page_fin": c.get("page_fin"),
                "explication": explication,
                "criteres": evals,
            }
        )

    nb_total = len(applicable_scores)
    avg_score = round(sum(applicable_scores) / nb_total, 2) if nb_total else 0.0
    pct_priority = round(100 * applicable_priority / nb_total, 2) if nb_total else 0.0

    top_clauses = [c for c in formatted_clauses if c["prioritaire"]]
    if not top_clauses:
        top_clauses = formatted_clauses

    limites_raw = rapport.get("limites") or ""
    if hasattr(limites_raw, "read"):
        limites_raw = limites_raw.read()
    limites = [line.strip() for line in str(limites_raw).splitlines() if line.strip()]
    if not any("avis juridique" in line.lower() for line in limites):
        limites.append("Ce rapport est fourni à titre informatif et ne constitue pas un avis juridique.")

    synthese_raw = rapport.get("synthese") or ""
    if hasattr(synthese_raw, "read"):
        synthese_raw = synthese_raw.read()

    date_rapport = rapport.get("date_rapport")
    if hasattr(date_rapport, "isoformat"):
        date_rapport = date_rapport.isoformat()

    return {
        "mode": "real",
        "id_rapport": rapport["id_rapport"],
        "rapport_id": rapport["id_rapport"],
        "cp_id": rapport["id_version_cp"],
        "cg_id": rapport["id_version_cg"],
        "id_version_cp": rapport["id_version_cp"],
        "id_version_cg": rapport["id_version_cg"],
        "date_rapport": date_rapport,
        "assureur": rapport.get("assureur"),
        "produit": rapport.get("produit"),
        "reference_cg": rapport.get("reference_cg"),
        "version_cg": rapport.get("version_cg"),
        "niveau_risque": rapport["niveau_risque"],
        "niveau_risque_global": rapport["niveau_risque"],
        "score_moyen_clauses": avg_score,
        "nb_clauses_totales": nb_total,
        "nb_clauses_prioritaires": applicable_priority,
        "pourcentage_prioritaires": pct_priority,
        "synthese": str(synthese_raw),
        "limites": limites,
        "top_clauses": top_clauses,
        "clauses": formatted_clauses,
    }


def _run_analytics_sql(conn, filename: str) -> list[dict[str, Any]]:
    sql_path = ROOT / "sql" / "analytics" / filename
    lines = [
        line for line in sql_path.read_text(encoding="utf-8").splitlines()
        if not line.strip().startswith("--")
    ]
    sql = "\n".join(lines).strip().rstrip(";").strip()
    cur = conn.cursor()
    cur.execute(sql)
    return fetch_all(cur)


def _filtered_criterion_stats(conn, assureur: str | None, produit: str | None) -> list[dict[str, Any]]:
    where_clauses = ["1=1"]
    params: dict[str, Any] = {}
    if assureur and assureur != "Tous":
        where_clauses.append("a.nom_assureur = :assureur")
        params["assureur"] = assureur
    if produit and produit != "Tous":
        where_clauses.append("p.nom_produit = :produit")
        params["produit"] = produit
    where_sql = " AND ".join(where_clauses)
    cur = conn.cursor()
    cur.execute(
        f"""SELECT cr.code,
                   cr.libelle,
                   COUNT(ev.resultat) AS nb_clauses_evaluees,
                   SUM(CASE WHEN ev.resultat = 'OUI' THEN 1 ELSE 0 END) AS nb_oui,
                   SUM(CASE WHEN ev.resultat = 'NON' THEN 1 ELSE 0 END) AS nb_non,
                   NVL(ROUND(100 * SUM(CASE WHEN ev.resultat = 'OUI' THEN 1 ELSE 0 END)
                       / NULLIF(COUNT(ev.resultat), 0), 2), 0) AS part_oui_pct
            FROM CRITERE cr
            LEFT JOIN (
                SELECT e.id_critere, e.resultat
                FROM V_DERNIERE_ANALYSE da
                JOIN EVALUER e ON e.id_analyse = da.id_analyse
                JOIN CLAUSE cl ON cl.id_clause = da.id_clause
                JOIN SECTION s ON s.id_section = cl.id_section
                JOIN DOCUMENT_VERSION dv ON dv.id_version = s.id_version
                JOIN DOCUMENT d ON d.id_document = dv.id_document AND d.type_document = 'CG'
                JOIN PRODUIT p ON p.id_produit = d.id_produit
                JOIN ASSUREUR a ON a.id_assureur = p.id_assureur
                WHERE {where_sql}
            ) ev ON ev.id_critere = cr.id_critere
            GROUP BY cr.code, cr.libelle
            ORDER BY cr.code""",
        params,
    )
    return fetch_all(cur)


def _filtered_theme_stats(conn, assureur: str | None, produit: str | None) -> list[dict[str, Any]]:
    where_clauses = ["d.type_document = 'CG'"]
    params: dict[str, Any] = {}
    if assureur and assureur != "Tous":
        where_clauses.append("a.nom_assureur = :assureur")
        params["assureur"] = assureur
    if produit and produit != "Tous":
        where_clauses.append("p.nom_produit = :produit")
        params["produit"] = produit
    where_sql = " AND ".join(where_clauses)
    cur = conn.cursor()
    cur.execute(
        f"""SELECT cl.theme,
                   COUNT(cl.id_clause) AS nb_clauses_total,
                   COUNT(v.id_clause) AS nb_clauses_analysees,
                   SUM(CASE WHEN v.score_recalcule >= 2 OR v.sujet_sensible = 1 THEN 1 ELSE 0 END) AS nb_clauses_prioritaires,
                   SUM(CASE WHEN v.score_recalcule = 1 AND v.sujet_sensible = 0 THEN 1 ELSE 0 END) AS nb_clauses_a_surveiller,
                   SUM(CASE WHEN v.score_recalcule = 0 THEN 1 ELSE 0 END) AS nb_clauses_sans_signal,
                   NVL(ROUND(100 * SUM(CASE WHEN v.score_recalcule >= 2 OR v.sujet_sensible = 1 THEN 1 ELSE 0 END)
                       / NULLIF(COUNT(v.id_clause), 0), 2), 0) AS part_prioritaires_pct,
                   NVL(ROUND(AVG(v.score_recalcule), 2), 0) AS score_moyen
            FROM CLAUSE cl
            JOIN SECTION s ON s.id_section = cl.id_section
            JOIN DOCUMENT_VERSION dv ON dv.id_version = s.id_version
            JOIN DOCUMENT d ON d.id_document = dv.id_document
            JOIN PRODUIT p ON p.id_produit = d.id_produit
            JOIN ASSUREUR a ON a.id_assureur = p.id_assureur
            LEFT JOIN V_SCORE_CLAUSE v ON v.id_clause = cl.id_clause
            WHERE {where_sql}
            GROUP BY cl.theme
            ORDER BY nb_clauses_prioritaires DESC, part_prioritaires_pct DESC, cl.theme""",
        params,
    )
    return fetch_all(cur)


def _handle_workflow_error(exc: Exception) -> HTTPException:
    if isinstance(exc, (ScannedPDFError, PDFExtractionError, DocumentInattendu, DocumentRejete, CGIncoherente, CGDejaLiee, CGNonStructuree)):
        return HTTPException(status_code=422, detail=str(exc))
    if isinstance(exc, WorkflowError):
        msg = str(exc)
        status = 404 if "introuvable" in msg.lower() else 400
        return HTTPException(status_code=status, detail=msg)
    return HTTPException(status_code=500, detail=f"Erreur interne lors du traitement : {exc}")


# ---------------------------------------------------------------------------
# Helpers mode démo (uniquement si DEMO_MODE=true)
# ---------------------------------------------------------------------------

def _metadata_from_filename(filename: str) -> tuple[str, str, list[str]]:
    normalized = filename.casefold()
    insurer = next((name for name in ("AXA", "Allianz", "Generali", "MAIF") if name.casefold() in normalized), "AXA")
    product = next((name for name, keys in (
        ("Auto", ("auto", "voiture", "vehicule")),
        ("Santé", ("sante", "mutuelle")),
        ("Vie", ("vie", "prevoyance")),
    ) if any(key in normalized for key in keys)), "Habitation")
    guarantees = {
        "Habitation": ["Vol", "Incendie", "Dégâts des eaux", "Responsabilité civile"],
        "Auto": ["Dommages tous accidents", "Vol", "Responsabilité civile"],
        "Santé": ["Soins courants", "Hospitalisation", "Optique"],
        "Vie": ["Décès", "Invalidité", "Incapacité"],
    }[product]
    return insurer, product, guarantees


def _build_demo_report(cp_id: str, cg_id: str) -> dict[str, Any]:
    policy = _contracts[cp_id]
    guarantees = policy["garanties"]
    general_texts = [
        ("g-01", "obligation", "L’assuré déclare le sinistre dans un délai de cinq jours ouvrés.", 5, EvaluationToxicite(T01_transparence=True), "Le délai est explicite, mais les modalités pratiques doivent être vérifiées."),
        ("g-02", "resiliation", "Chaque partie peut résilier le contrat selon les conditions prévues au présent article.", 7, EvaluationToxicite(), "La clause renvoie à des modalités détaillées dans le contrat."),
        ("g-03", "franchise", "Une franchise contractuelle est déduite de l’indemnité due.", 9, EvaluationToxicite(T01_transparence=True), "Le montant exact de la franchise dépend des conditions particulières."),
        ("g-04", "indemnisation", "L’indemnité est calculée selon la valeur de remplacement définie au contrat.", 11, EvaluationToxicite(), "Le calcul est renvoyé à la définition contractuelle."),
        ("g-05", "exclusion_generale", "Les exclusions générales s’appliquent à toutes les garanties souscrites.", 13, EvaluationToxicite(), "La portée des exclusions doit être lue avec chaque garantie."),
        ("g-06", "delai_carence", "Un délai de carence peut s’appliquer aux garanties désignées.", 15, EvaluationToxicite(T02_equite=True), "Les garanties et durées concernées sont à confirmer dans le contrat."),
    ]
    evaluations = [
        ("a-01", "garantie", 14, EvaluationToxicite(T01_transparence=True, T03_abusif=True), "Le délai de déclaration est susceptible de produire une déchéance sans tenir compte de la cause du retard."),
        ("a-02", "garantie", 18, EvaluationToxicite(T04_vulnerabilite=True), "La rédaction ne prévoit pas d’aménagement explicite pour une situation de vulnérabilité."),
        ("a-03", "garantie", 22, EvaluationToxicite(T02_equite=True), "Le mécanisme mérite une vérification au regard de son application réciproque."),
        ("a-04", "garantie", 25, EvaluationToxicite(T05_donnees=True), "Les destinataires et la durée de conservation des données ne sont pas précisés dans cet extrait."),
    ]
    clause_rows = [
        ClauseCG(id_clause=identifier, categorie=category, texte=text, nom_garantie=guarantees[index % len(guarantees)])
        for index, (identifier, category, text, _page, _evaluation, _explanation) in enumerate(general_texts)
    ]
    clause_rows.extend(
        ClauseCG(id_clause=identifier, categorie=category, texte=f"Clause de garantie — {guarantees[index % len(guarantees)]}", nom_garantie=guarantees[index % len(guarantees)])
        for index, (identifier, category, _page, _evaluation, _explanation) in enumerate(evaluations)
    )
    selected_ids = {row.id_clause for row in selectionner_clauses_pertinentes(
        clause_rows,
        ContratCP(id_cp=cp_id, assureur=policy["assureur"], garanties_souscrites=guarantees),
    )}
    scored: list[ClauseEvaluee] = []
    for identifier, category, text, page, evaluation, explanation in general_texts:
        if identifier in selected_ids:
            scored.append(ClauseEvaluee(
                id_clause=identifier, categorie=category, texte_extrait=text,
                num_page=page, evaluation=evaluation, justification=explanation,
            ))
    for identifier, category, page, evaluation, explanation in evaluations:
        if identifier in selected_ids:
            scored.append(ClauseEvaluee(
                id_clause=identifier, categorie=category,
                texte_extrait="L’assuré doit déclarer tout sinistre dans les délais indiqués, sous peine de limitation de la garantie.",
                num_page=page, evaluation=evaluation, justification=explanation,
            ))
    result = calculer_rapport_scoring(scored)
    report = result.model_dump(mode="json")
    report["mode"] = "demo"
    report["cp_id"] = cp_id
    report["cg_id"] = cg_id
    report["limites"].append("Données de démonstration générées localement ; elles ne proviennent pas du contrat fourni.")
    return report


def _demo_chat(cp_id: str, question_text: str) -> dict[str, Any]:
    contract = _contracts.get(cp_id)
    if contract is None:
        raise HTTPException(status_code=404, detail="Contrat introuvable pour cette conversation.")
    q = re.sub(r"\s+", " ", question_text).strip().casefold()
    if any(term in q for term in ("fuite", "eau", "cave", "dégât", "degat")):
        answer = (
            "En mode démonstration, la garantie dégâts des eaux est présentée comme incluse dans le contrat "
            "Habitation. La prise en charge d’une fuite en cave dépend des exclusions, franchises et conditions exactes ; "
            "vérifiez-les avant de conclure que le dommage est couvert."
        )
        citation = {"source": "CG (exemple démo)", "article": "Article 5.1 — Dégâts des eaux", "page": 18}
    else:
        answer = (
            f"Pour le contrat {contract['cp_id']}, consultez la garantie concernée et ses exclusions. "
            "Cette réponse est un exemple de démonstration et ne remplace pas la lecture des documents contractuels."
        )
        citation = {"source": "CG (exemple démo)", "article": "Article 4.2 — Étendue des garanties", "page": 12}
    return {"mode": "demo", "reponse": answer, "citations": [citation]}


# ---------------------------------------------------------------------------
# Routes API
# ---------------------------------------------------------------------------

@app.post("/api/v1/cp", summary="Importer les Conditions Particulières")
async def importer_cp(file: Annotated[UploadFile, File(...)]) -> dict[str, Any]:
    content = await validate_pdf(file)
    filename = file.filename or "contrat.pdf"

    if DEMO_MODE:
        insurer, product, guarantees = _metadata_from_filename(filename)
        with _lock:
            cp_id = f"CP-2026-{next(_cp_counter):03d}"
            _contracts[cp_id] = {
                "cp_id": cp_id, "filename": filename, "assureur": insurer,
                "produit": product, "garanties": guarantees,
            }
        cg_id = f"CG-{insurer.upper()}-{product.upper()}-2025"
        return {
            "statut": "cg_requise", "status": "cg_requise", "cp_id": cp_id,
            "filename": filename, "mode": "demo",
            "metadonnees": {
                "assureur": insurer, "type_assurance": product,
                "formule": "Confort Plus", "date_effet": "2026-01-01",
            },
            "garanties_souscrites": guarantees,
            "cg_recommandees": [{
                "cg_id": cg_id, "titre": f"Conditions Générales {product} 2025 — V2",
                "score_match": 0.98, "nb_pages": 42, "date_revision": "2025-01-15",
            }],
        }

    pdf_path = _save_upload_pdf(content, filename)
    try:
        res = workflow.process_cp(pdf_path)
    except Exception as exc:
        raise _handle_workflow_error(exc) from exc

    with get_connection() as conn:
        meta = _cp_metadata_from_oracle(conn, res.id_version_cp) if res.id_version_cp else {}

    attendu = res.attendu or {}
    assureur = attendu.get("assureur") or meta.get("assureur")
    produit = attendu.get("produit") or meta.get("produit")
    candidates = [_format_candidate_cg(c) for c in (res.candidats or [])]
    status_val = "rapport_pret" if res.statut == "rapport" else "cg_requise"

    return {
        "status": status_val,
        "statut": res.statut,
        "cp_id": res.id_version_cp,
        "rapport_id": res.id_rapport,
        "cg_id": res.id_version_cg,
        "motif": res.motif,
        "cas_cg": res.cas_cg,
        "deja_traite": res.deja_traite,
        "filename": filename,
        "mode": "real",
        "assureur": assureur,
        "produit": produit,
        "reference_cg": attendu.get("reference_cg"),
        "version_cg": attendu.get("version_cg"),
        "metadonnees": {
            "assureur": assureur or "Non renseigné",
            "type_assurance": produit or "Non renseigné",
            "reference_cg": attendu.get("reference_cg"),
            "version_cg": attendu.get("version_cg"),
        },
        "garanties_souscrites": meta.get("garanties", []),
        "candidates": candidates,
        "cg_recommandees": candidates,
    }


async def _selection_from_request(request: Request) -> tuple[str | None, UploadFile | None, str | None, str | None]:
    content_type = request.headers.get("content-type", "").lower()
    if "application/json" in content_type:
        try:
            selection = SelectionCG.model_validate(await request.json())
        except Exception as exc:
            raise HTTPException(status_code=422, detail="Le corps doit contenir un cg_id valide") from exc
        cg_str = str(selection.cg_id).strip()
        if not cg_str:
            raise HTTPException(status_code=400, detail="Identifiant CG invalide")
        return cg_str, None, None, None
    if "multipart/form-data" in content_type:
        form = await request.form()
        raw_cg = str(form.get("cg_id") or "").strip() or None
        ref_att = str(form.get("reference_attendue") or "").strip() or None
        ver_att = str(form.get("version_attendue") or "").strip() or None
        file = form.get("file")
        if file is not None and not isinstance(file, StarletteUploadFile):
            file = None
        if file is None and raw_cg is None:
            raise HTTPException(status_code=422, detail="Fournissez un fichier PDF de CG ou un cg_id.")
        return raw_cg, file, ref_att, ver_att
    raise HTTPException(status_code=415, detail="Envoyez un JSON {cg_id} ou un formulaire multipart contenant un PDF")


@app.post("/api/v1/cp/{cp_id}/cg", summary="Associer une CG (ID ou upload PDF) et lancer l’analyse")
@app.post("/api/v1/cp/{cp_id}/cg/upload", summary="Déposer le PDF de CG et lancer l’analyse")
async def importer_cg(cp_id: str, request: Request) -> dict[str, Any]:
    cg_id, file, ref_att, ver_att = await _selection_from_request(request)

    if DEMO_MODE:
        if cp_id not in _contracts:
            raise HTTPException(status_code=404, detail="Contrat CP introuvable dans cette session API.")
        if file is not None:
            await validate_pdf(file)
            cg_id = cg_id or getattr(file, "filename", None) or "CG-DEMO"
        if not cg_id or not cg_id.strip():
            raise HTTPException(status_code=400, detail="Identifiant CG invalide")
        with _lock:
            rapport_id = f"RAP-2026-{next(_report_counter):03d}"
            _reports[rapport_id] = _build_demo_report(cp_id, cg_id)
        return {"statut": "succes", "status": "rapport_pret", "rapport_id": rapport_id, "mode": "demo"}

    try:
        id_cp = int(cp_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="Identifiant CP invalide.") from exc

    if file is not None:
        content = await validate_pdf(file)
        pdf_path = _save_upload_pdf(content, file.filename or "cg.pdf")
        try:
            res = workflow.attach_cg(
                id_cp,
                pdf_path,
                reference_attendue=ref_att,
                version_attendue=ver_att,
            )
        except Exception as exc:
            raise _handle_workflow_error(exc) from exc
    else:
        try:
            id_cg = int(cg_id or "")
        except ValueError as exc:
            raise HTTPException(status_code=400, detail="Identifiant CG invalide.") from exc
        try:
            res = workflow.choose_cg(id_cp, id_cg)
        except Exception as exc:
            raise _handle_workflow_error(exc) from exc

    return {
        "statut": "succes",
        "status": "rapport_pret",
        "rapport_id": res.id_rapport,
        "cp_id": res.id_version_cp,
        "cg_id": res.id_version_cg,
        "cas_cg": res.cas_cg,
        "mode": "real",
    }


@app.get("/api/v1/rapports", summary="Lister l’historique des rapports enregistrés")
async def lister_rapports(
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> list[dict[str, Any]]:
    if DEMO_MODE:
        with _lock:
            items = list(_reports.items())[-limit:]
        items.reverse()
        demo_rows: list[dict[str, Any]] = []
        for rapport_id, rep in items:
            cp_info = _contracts.get(rep.get("cp_id"), {})
            demo_rows.append({
                "id_rapport": rapport_id,
                "cp_id": rep.get("cp_id"),
                "cg_id": rep.get("cg_id"),
                "assureur": rep.get("assureur") or cp_info.get("assureur") or "Assureur Démo",
                "produit": rep.get("produit") or cp_info.get("produit") or "Contrat Démo",
                "reference_cg": rep.get("reference_cg") or rep.get("cg_id"),
                "niveau_risque_global": rep.get("niveau_risque_global", "MODERE"),
                "date_generation": rep.get("date_generation"),
                "nb_clauses_prioritaires": int(rep.get("nb_clauses_prioritaires") or 0),
            })
        return demo_rows

    with get_connection() as conn:
        rows = rapport_repository.list_rapports(conn, limit=limit)

    result: list[dict[str, Any]] = []
    for row in rows:
        date_gen = row.get("date_generation")
        if hasattr(date_gen, "isoformat"):
            date_gen = date_gen.isoformat()
        result.append({
            "id_rapport": row["id_rapport"],
            "cp_id": row["cp_id"],
            "cg_id": row["cg_id"],
            "assureur": row.get("assureur"),
            "produit": row.get("produit"),
            "reference_cg": row.get("reference_cg"),
            "version_cg": row.get("version_cg"),
            "niveau_risque_global": row.get("niveau_risque_global"),
            "date_generation": date_gen,
            "nb_clauses_prioritaires": int(row.get("nb_clauses_prioritaires") or 0),
            "nb_clauses_totales": int(row.get("nb_clauses_totales") or 0),
        })
    return result


@app.get("/api/v1/rapport/{rapport_id}", summary="Récupérer un rapport d’analyse")
async def obtenir_rapport(rapport_id: str) -> dict[str, Any]:
    if DEMO_MODE:
        report = _reports.get(rapport_id)
        if report is None:
            raise HTTPException(status_code=404, detail="Rapport introuvable ; lancez d’abord une analyse.")
        return report

    try:
        id_rapport = int(rapport_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail="Rapport introuvable.") from exc

    with get_connection() as conn:
        rapport = rapport_repository.get_rapport_by_id(conn, id_rapport)

    if rapport is None:
        raise HTTPException(status_code=404, detail="Rapport introuvable ; lancez d’abord une analyse.")

    return _format_real_report(rapport)


@app.get("/api/v1/stats/insurers", summary="Statistiques par assureur et produit (Oracle)")
async def stats_insurers() -> list[dict[str, Any]]:
    with get_connection() as conn:
        return _run_analytics_sql(conn, "toxicity_by_insurer.sql")


@app.get("/api/v1/stats/criteria", summary="Statistiques par critère T01–T06 (Oracle)")
async def stats_criteria() -> list[dict[str, Any]]:
    with get_connection() as conn:
        return _run_analytics_sql(conn, "toxicity_by_criterion.sql")


@app.get("/api/v1/stats/themes", summary="Statistiques par thème contractuel (Oracle)")
async def stats_themes() -> list[dict[str, Any]]:
    with get_connection() as conn:
        return _run_analytics_sql(conn, "toxicity_by_theme.sql")


@app.get("/api/v1/stats/analytics", summary="Récupérer les statistiques agrégées")
async def obtenir_analytics(
    assureur: Annotated[str | None, Query()] = None,
    produit: Annotated[str | None, Query()] = None,
) -> dict[str, Any]:
    if DEMO_MODE:
        insurers = ["AXA", "Allianz", "Generali", "MAIF"]
        products = ["Habitation", "Auto", "Santé", "Vie"]
        priority_by_product = {"Habitation": 18, "Auto": 14, "Santé": 11, "Vie": 9}
        clauses_by_insurer = [
            {"assureur": insurer, "produit": product, "prioritaires": priority_by_product[product] + index * 2, "total": 100 + index * 12}
            for index, insurer in enumerate(insurers)
            for product in products
        ]
        counts = {"T01": 24, "T02": 18, "T03": 31, "T04": 12, "T05": 16, "T06": 7}
        criteria = [
            {"critere": criterion, "label": label, "oui": count + index * 2, "assureur": insurer, "produit": product}
            for index, (criterion, label, count) in enumerate([
                ("T01", "Transparence", counts["T01"]), ("T02", "Équité", counts["T02"]),
                ("T03", "Abusif", counts["T03"]), ("T04", "Vulnérabilité", counts["T04"]),
                ("T05", "Données", counts["T05"]), ("T06", "Discrimination", counts["T06"]),
            ])
            for insurer in insurers for product in products
        ]
        anomalies = [
            {"theme": product, "anomalies": count, "assureur": insurer, "produit": product}
            for insurer in insurers
            for product, count in zip(products, (42, 31, 24, 17))
        ]
        return {
            "mode": "demo",
            "clauses_par_assureur": clauses_by_insurer,
            "signaux_par_critere": criteria,
            "anomalies_par_theme": anomalies,
        }

    with get_connection() as conn:
        all_insurers = _run_analytics_sql(conn, "toxicity_by_insurer.sql")
        has_filter = (assureur and assureur != "Tous") or (produit and produit != "Tous")
        if has_filter:
            crit_rows = _filtered_criterion_stats(conn, assureur, produit)
            theme_rows = _filtered_theme_stats(conn, assureur, produit)
        else:
            crit_rows = _run_analytics_sql(conn, "toxicity_by_criterion.sql")
            theme_rows = _run_analytics_sql(conn, "toxicity_by_theme.sql")

    assureurs_dispo = sorted({r["nom_assureur"] for r in all_insurers if r.get("nom_assureur")})
    produits_dispo = sorted({r["nom_produit"] for r in all_insurers if r.get("nom_produit")})

    insurer_rows = [
        r for r in all_insurers
        if (not assureur or assureur == "Tous" or r["nom_assureur"] == assureur)
        and (not produit or produit == "Tous" or r["nom_produit"] == produit)
    ]

    clauses_by_insurer = [
        {
            "assureur": r["nom_assureur"],
            "produit": r["nom_produit"],
            "famille": r.get("famille"),
            "prioritaires": int(r["nb_clauses_prioritaires"] or 0),
            "total": int(r["nb_clauses_analysees"] or 0),
            "nb_clauses_total": int(r["nb_clauses_total"] or 0),
            "nb_clauses_analysees": int(r["nb_clauses_analysees"] or 0),
            "part_prioritaires_pct": float(r["part_prioritaires_pct"] or 0),
            "score_moyen": float(r["score_moyen"] or 0),
        }
        for r in insurer_rows
    ]

    criteria = [
        {
            "critere": r["code"],
            "label": r["libelle"],
            "oui": int(r["nb_oui"] or 0),
            "non": int(r["nb_non"] or 0),
            "nb_clauses_evaluees": int(r["nb_clauses_evaluees"] or 0),
            "part_oui_pct": float(r["part_oui_pct"] or 0),
        }
        for r in crit_rows
    ]

    anomalies = [
        {
            "theme": r["theme"],
            "anomalies": int(r["nb_clauses_prioritaires"] or 0),
            "nb_clauses_total": int(r["nb_clauses_total"] or 0),
            "nb_clauses_analysees": int(r["nb_clauses_analysees"] or 0),
            "part_prioritaires_pct": float(r["part_prioritaires_pct"] or 0),
            "score_moyen": float(r["score_moyen"] or 0),
        }
        for r in theme_rows
    ]

    return {
        "mode": "real",
        "clauses_par_assureur": clauses_by_insurer,
        "signaux_par_critere": criteria,
        "anomalies_par_theme": anomalies,
        "assureurs_disponibles": assureurs_dispo,
        "produits_disponibles": produits_dispo,
    }
