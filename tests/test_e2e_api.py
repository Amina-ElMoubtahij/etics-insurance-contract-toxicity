"""Test d'intégration bout-en-bout (mode réel Oracle + Workflow + API + Analytics + Chat)."""
from __future__ import annotations

from dataclasses import replace
import uuid

from fastapi.testclient import TestClient

from config.settings import settings
from src.api import main as api_main
from src.database.connection import get_connection
from src.ingestion import ingest
from src.rag import chatbot
from src.rag.chatbot import ChatResponse, Citation
from src.structuration import doc_type, extractor, validator
from src.structuration.schemas import (
    CGIdentityExtracted,
    ClauseExtracted,
    CPExtracted,
    SectionExtracted,
)
from src.toxicity import cache, classifier
from src.toxicity.schemas import ToxicityVerdict


def test_parcours_reel_complet_cp_vers_cg_rapport_chat_et_stats(tmp_path, monkeypatch):
    tag = uuid.uuid4().hex[:8]
    assureur_nom = f"Assureur E2E {tag}"
    produit_nom = f"Produit Auto E2E {tag}"
    cp_hash = uuid.uuid4().hex + uuid.uuid4().hex
    cg_hash = uuid.uuid4().hex + uuid.uuid4().hex

    fake_settings = replace(settings, upload_dir=tmp_path, llm_model="modele-e2e-test")
    monkeypatch.setattr(api_main, "DEMO_MODE", False)
    monkeypatch.setattr(api_main, "settings", fake_settings)
    monkeypatch.setattr(classifier, "settings", fake_settings)
    monkeypatch.setattr(cache, "settings", fake_settings)

    def fake_ingest(pdf_path):
        name = str(pdf_path).lower()
        if "cp_e2e" in name:
            return {
                "texte": f"[[PAGE 1]]\n{assureur_nom} {produit_nom} REF-E2E-{tag} v1.0",
                "hash_contenu": cp_hash,
            }
        return {
            "texte": (
                f"[[PAGE 1]]\n{assureur_nom} {produit_nom} REF-E2E-{tag} v1.0\n"
                "[[PAGE 2]]\nDéclaration sous 24 heures sous peine de déchéance totale."
            ),
            "hash_contenu": cg_hash,
        }

    def fake_detect(texte):
        return {
            "type_document": "CP" if "cp" in texte.lower() or "REF-E2E" in texte and "24 heures" not in texte else "CG",
            "confiance": 0.99,
        }

    monkeypatch.setattr(ingest, "ingest_pdf", fake_ingest)
    monkeypatch.setattr(doc_type, "detect_document_type", fake_detect)
    monkeypatch.setattr(
        extractor,
        "extract_cp",
        lambda texte: CPExtracted(
            assureur=assureur_nom,
            produit=produit_nom,
            reference_cg=f"REF-E2E-{tag}",
            version_cg="v1.0",
            garanties=["Responsabilité Civile"],
            options=[],
        ),
    )
    monkeypatch.setattr(
        extractor,
        "extract_cg_identity",
        lambda texte: CGIdentityExtracted(
            assureur=assureur_nom,
            produit=produit_nom,
            reference=f"REF-E2E-{tag}",
            numero_version="v1.0",
        ),
    )
    monkeypatch.setattr(
        extractor,
        "extract_structure",
        lambda texte: [
            SectionExtracted(
                titre="Obligations en cas de sinistre",
                niveau=1,
                ordre=1,
                page_debut=2,
                page_fin=2,
                clauses=[
                    ClauseExtracted(
                        reference="Art. E2E-1",
                        texte="Déclaration sous 24 heures sous peine de déchéance totale.",
                        theme="obligations",
                        ordre=1,
                    )
                ],
            )
        ],
    )
    monkeypatch.setattr(validator, "validate_cp", lambda cp, t: [])
    monkeypatch.setattr(validator, "validate_cg_identity", lambda ident, t: [])
    monkeypatch.setattr(validator, "validate_structure", lambda secs, t: [])

    class FakeToxicityLLM:
        model = "modele-e2e-test"

        def ask_json(self, prompt, schema):
            return ToxicityVerdict.model_validate(
                {
                    "T01": {"resultat": "non", "justification": ""},
                    "T02": {"resultat": "oui", "justification": "Délai asymétrique de 24h."},
                    "T03": {"resultat": "oui", "justification": "Déchéance totale sans exception."},
                    "T04": {"resultat": "non", "justification": ""},
                    "T05": {"resultat": "non", "justification": ""},
                    "T06": {"resultat": "non", "justification": ""},
                }
            )

    monkeypatch.setattr(classifier, "LLMClient", FakeToxicityLLM)
    monkeypatch.setattr("src.orchestration.workflow._indexer_cg_rag", lambda id_cg: None)

    def fake_answer_question(question, id_version_cg, k=5, **kwargs):
        return ChatResponse(
            reponse="Déclaration sous 24 heures sous peine de déchéance totale. (Art. E2E-1 ; page 2)",
            citations=[
                Citation(
                    id_clause=1,
                    reference="Art. E2E-1",
                    reference_cg=f"REF-E2E-{tag}",
                    page=2,
                    texte="Déclaration sous 24 heures sous peine de déchéance totale.",
                )
            ],
            trouve=True,
        )

    monkeypatch.setattr("src.api.chat_routes.answer_question", fake_answer_question)

    client = TestClient(api_main.app)
    created_cp_id = None
    created_cg_id = None
    created_rapport_id = None

    try:
        # 1. Dépôt CP -> CG introuvable
        r_cp = client.post(
            "/api/v1/cp",
            files={"file": ("cp_e2e.pdf", b"%PDF-1.4\nfake cp", "application/pdf")},
        )
        assert r_cp.status_code == 200, r_cp.text
        cp_data = r_cp.json()
        assert cp_data["mode"] == "real"
        assert cp_data["status"] == "cg_requise"
        assert cp_data["motif"] == "cg_introuvable"
        assert cp_data["assureur"] == assureur_nom
        created_cp_id = cp_data["cp_id"]

        # 2. Dépôt CG PDF -> Structuration + Toxicité + Matching + Scoring + Rapport Oracle
        r_cg = client.post(
            f"/api/v1/cp/{created_cp_id}/cg",
            files={"file": ("cg_e2e.pdf", b"%PDF-1.4\nfake cg", "application/pdf")},
        )
        assert r_cg.status_code == 200, r_cg.text
        cg_data = r_cg.json()
        assert cg_data["mode"] == "real"
        assert cg_data["status"] == "rapport_pret"
        created_rapport_id = cg_data["rapport_id"]
        created_cg_id = cg_data["cg_id"]

        # 3. Lecture du rapport réel en base Oracle
        r_rep = client.get(f"/api/v1/rapport/{created_rapport_id}")
        assert r_rep.status_code == 200, r_rep.text
        rep_data = r_rep.json()
        assert rep_data["mode"] == "real"
        assert rep_data["assureur"] == assureur_nom
        assert rep_data["niveau_risque_global"] == "ELEVE"
        assert rep_data["nb_clauses_prioritaires"] == 1
        assert len(rep_data["top_clauses"]) == 1
        assert rep_data["top_clauses"][0]["score"] == 2
        assert len(rep_data["top_clauses"][0]["criteres"]) == 6

        # 4. Chat RAG unifié
        r_chat = client.post(
            "/api/v1/chat",
            json={"id_rapport": created_rapport_id, "cp_id": created_cp_id, "question": "Quel délai ?"},
        )
        assert r_chat.status_code == 200, r_chat.text
        chat_data = r_chat.json()
        assert chat_data["mode"] == "real"
        assert chat_data["trouve"] is True
        assert chat_data["citations"][0]["page"] == 2

        # 5. Dashboard Analytics réel depuis Oracle
        r_stats = client.get("/api/v1/stats/analytics", params={"assureur": assureur_nom})
        assert r_stats.status_code == 200, r_stats.text
        stats_data = r_stats.json()
        assert stats_data["mode"] == "real"
        assert len(stats_data["clauses_par_assureur"]) == 1
        assert stats_data["clauses_par_assureur"][0]["prioritaires"] == 1
        assert len(stats_data["signaux_par_critere"]) == 6
    finally:
        # Nettoyage Oracle pour laisser la base de développement propre
        if created_cp_id or created_cg_id or created_rapport_id:
            with get_connection() as conn:
                cur = conn.cursor()
                if created_rapport_id:
                    cur.execute("DELETE FROM RAPPORT WHERE id_rapport = :id", id=created_rapport_id)
                for vid in (created_cp_id, created_cg_id):
                    if vid:
                        cur.execute("DELETE FROM DOCUMENT_VERSION WHERE id_version = :id", id=vid)
                cur.execute(
                    "DELETE FROM DOCUMENT WHERE id_produit IN (SELECT id_produit FROM PRODUIT WHERE nom_produit = :p)",
                    p=produit_nom,
                )
                cur.execute("DELETE FROM PRODUIT WHERE nom_produit = :p", p=produit_nom)
                cur.execute("DELETE FROM ASSUREUR WHERE nom_assureur = :a", a=assureur_nom)
