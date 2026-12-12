"""Routes unifiées du chatbot RAG (/chat et /api/v1/chat)."""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from src.rag.chatbot import ChatResponse, answer_question

router = APIRouter()


class ChatRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id_rapport: int | None = Field(default=None, gt=0)
    cp_id: int | str | None = Field(default=None)
    question: str = Field(min_length=1, max_length=2000)
    k: int = Field(default=5, ge=1, le=20)

    @field_validator("question")
    @classmethod
    def strip_question(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("Question vide")
        return value.strip()

    @model_validator(mode="after")
    def require_target(self) -> "ChatRequest":
        has_cp = self.cp_id is not None and str(self.cp_id).strip() != ""
        if self.id_rapport is None and not has_cp:
            raise ValueError("Indiquez id_rapport ou cp_id.")
        return self


def resolve_version(id_rapport: int) -> int | None:
    """Résout la version CG d'un rapport en base, jamais via le frontend."""
    from src.database.connection import get_connection

    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """SELECT r.id_version_cg FROM RAPPORT r
                   JOIN DOCUMENT_VERSION v ON v.id_version = r.id_version_cg
                   JOIN DOCUMENT d ON d.id_document = v.id_document
                   WHERE r.id_rapport = :r AND d.type_document = 'CG'""",
                r=id_rapport,
            )
            row = cur.fetchone()
    return int(row[0]) if row else None


def resolve_version_by_cp(cp_id: int | str) -> int | None:
    """Résout la version CG liée à un CP en base Oracle."""
    try:
        id_cp = int(cp_id)
    except (TypeError, ValueError):
        return None
    if id_cp <= 0:
        return None

    from src.database import document_repository
    from src.database.connection import get_connection

    with get_connection() as conn:
        id_cg = document_repository.get_cg_of_cp(conn, id_cp)
    return int(id_cg) if id_cg is not None else None


def _resolve_cg_version(request: ChatRequest) -> int:
    version = (
        resolve_version(request.id_rapport)
        if request.id_rapport is not None
        else resolve_version_by_cp(request.cp_id)
    )
    if version is None:
        raise HTTPException(status_code=404, detail="Rapport ou CG introuvable")
    return version


@router.post("/chat", response_model=ChatResponse, summary="Interroger l'assistant RAG (route interne)")
def chat(request: ChatRequest) -> ChatResponse:
    version = _resolve_cg_version(request)
    return answer_question(request.question, version, request.k)


@router.post("/api/v1/chat", summary="Interroger l’assistant contractuel")
def chat_v1(request: ChatRequest) -> dict[str, Any]:
    from src.api import main as api_main

    if api_main.DEMO_MODE:
        return api_main._demo_chat(str(request.cp_id or request.id_rapport), request.question)

    version = _resolve_cg_version(request)
    result = answer_question(request.question, version, request.k)
    citations = [
        {
            "id_clause": c.id_clause,
            "reference": c.reference,
            "reference_cg": c.reference_cg,
            "page": c.page,
            "texte": c.texte,
            "source": f"CG {c.reference_cg}" if c.reference_cg else "CG du contrat",
            "article": c.reference or f"Clause {c.id_clause}",
        }
        for c in result.citations
    ]
    return {
        "mode": "real",
        "reponse": result.reponse,
        "trouve": result.trouve,
        "citations": citations,
    }
