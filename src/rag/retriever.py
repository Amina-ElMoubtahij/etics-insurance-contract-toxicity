"""Tâche 6 — recherche sémantique et appariement d'articles multilingue."""
import logging
import re
import unicodedata
from pydantic import BaseModel, ConfigDict, Field

_logger = logging.getLogger(__name__)

_ARABIC_DIGITS_MAP = str.maketrans('٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹', '01234567890123456789')
_ARABIC_CHAR_RE = re.compile(r'[\u0600-\u06FF\u0750-\u077F\u08A0-\u08FF]')

_ARTICLE_REF_RE = re.compile(
    r'(?:(?<![a-zA-Z0-9_\u0600-\u06FF])(?:articles?|art\.?|art[íi]culos?|clauses?|المادة|الماده|مادة|الفصل|فصل|البند|بند))'
    r'\s*(?:n[°o]|#|:|-)?\s*(\d+(?:\.\d+)*)(?![0-9.])',
    flags=re.IGNORECASE,
)

_DARIJA_LATIN_WORDS = frozenset({
    'wach', 'chno', 'chnou', 'ch7al', 'chhal', '3lach', 'kifach',
    'dyal', 'dyali', 'dyalk', 'bghit', 'kayn', 'kayna', 'makaynch', 'makanch',
    'qanouni', '9anouni', 'chre7', 'chrah', 'fhem', 'fhemt', 'darori',
    'khass', 'fhad', 'had', 'hadi', 'l3aqd', 'ta2min', 'lia', 'liya',
    'mzyan', 'wakha', 'fin', 'mnin', 'bezzaf', 'bzzaf',
})

_ARABIZI_WORD_RE = re.compile(r'\b(?:[a-z]*[3579][a-z]+|[a-z]+[3579][a-z]*)\b')

_ENGLISH_MARKERS = frozenset({
    'what', 'when', 'where', 'which', 'who', 'why', 'how',
    'does', 'do', 'did', 'is', 'are', 'was', 'were', 'am',
    'can', 'could', 'should', 'would', 'will', 'may', 'might', 'must',
    'the', 'this', 'that', 'these', 'those', 'my', 'your', 'our', 'their',
    'in', 'for', 'of', 'to', 'from', 'with', 'without', 'about', 'under',
    'and', 'or', 'if', 'not', 'any', 'all', 'have', 'has', 'had', 'need',
    'explain', 'tell', 'please', 'mean', 'says', 'say',
    'policy', 'cover', 'covered', 'coverage', 'cancel', 'cancellation',
    'claim', 'waiting', 'period', 'legal', 'illegal', 'contract', 'clause',
    'insurance', 'insured', 'insurer', 'health', 'medical', 'hospital',
    'dental', 'surgery', 'illness', 'preexisting',
})

_SPANISH_MARKERS = frozenset({
    'qué', 'cómo', 'cuándo', 'cuál', 'puedo', 'puede', 'seguro', 'póliza', 'poliza',
    'cláusula', 'clausula', 'cobertura', 'cubre', 'cubierto', 'cubierta',
    'cancelar', 'reclamación', 'reclamacion', 'explica', 'explicar', 'contrato',
    'artículo', 'articulo', 'para', 'con', 'sin', 'del', 'los', 'las', 'tiene',
    'hay', 'salud', 'médico', 'medico', 'enfermedad', 'hospitalización',
})

_FRENCH_MARKERS = frozenset({
    'quel', 'quelle', 'quels', 'quelles', 'comment', 'quand', 'pourquoi',
    'est', 'dans', 'mon', 'ma', 'mes', 'le', 'la', 'les', 'du', 'des',
    'un', 'une', 'sur', 'avec', 'sans', 'pour', 'explique', 'résiliation',
    'resiliation', 'sinistre', 'préavis', 'preavis', 'franchise', 'garantie',
    'contrat', 'couvert', 'couverte', 'remboursement', 'soins', 'suis', 'je',
})


class QueryTranslation(BaseModel):
    model_config = ConfigDict(extra='forbid')
    query_fr: str = Field(min_length=1)


def extract_article_numbers(question: str) -> list[str]:
    """Extrait les numéros d'article/clause cités (FR, EN, ES, AR, Darija)."""
    if not isinstance(question, str) or not question.strip():
        return []
    normalized = question.translate(_ARABIC_DIGITS_MAP)
    seen = []
    for match in _ARTICLE_REF_RE.finditer(normalized):
        num = match.group(1).strip()
        if num and num not in seen:
            seen.append(num)
    return seen


def _needs_translation_to_french(question: str) -> bool:
    """Détermine si la requête doit être traduite/reformulée en français pour ChromaDB."""
    if _ARABIC_CHAR_RE.search(question):
        return True
    for ch in question:
        if unicodedata.category(ch).startswith('L') and ord(ch) > 0x024F:
            return True

    low = question.lower()
    if _ARABIZI_WORD_RE.search(low):
        return True

    tokens = re.findall(r"[a-zA-ZÀ-ÿ0-9]+", low)
    token_set = set(tokens)
    if token_set & _DARIJA_LATIN_WORDS:
        return True

    fr_hits = len(token_set & _FRENCH_MARKERS)
    en_hits = len(token_set & _ENGLISH_MARKERS)
    es_hits = len(token_set & _SPANISH_MARKERS)
    if (en_hits >= 2 or es_hits >= 2) and max(en_hits, es_hits) > fr_hits:
        return True

    return False


def translate_query_to_french(question: str, *, llm=None) -> str:
    """Traduit ou reformule brièvement en français juridique simple pour le rappel sémantique."""
    clean = question.strip()
    if not _needs_translation_to_french(clean):
        return clean

    if llm is None:
        try:
            from src.llm.client import LLMClient
            llm = LLMClient()
        except Exception as exc:
            _logger.warning("Traduction de requête ignorée (init LLM) : %s", exc)
            return clean

    if not hasattr(llm, 'ask_json'):
        return clean

    prompt = (
        "Tu es un traducteur spécialisé en assurance.\n"
        "Traduis et reformule brièvement la question suivante en français juridique simple "
        "pour rechercher les clauses correspondantes d'un contrat d'assurance rédigé en français.\n"
        "Conserve impérativement tout numéro d'article ou de clause mentionné.\n"
        "Retourne UNIQUEMENT un objet JSON : {\"query_fr\": \"...\"}\n\n"
        f"Question : {clean}"
    )
    try:
        translated = llm.ask_json(prompt, QueryTranslation)
        if translated is None:
            return clean
        validated = QueryTranslation.model_validate(translated)
        query_fr = validated.query_fr.strip()
        return query_fr or clean
    except Exception as exc:
        _logger.warning("Fallback sur la requête brute après échec de traduction : %s", exc)
        return clean


def _dedupe_and_filter(hits: list[dict], id_version_cg: int, k: int) -> list[dict]:
    seen_keys = set()
    filtered = []
    for r in hits:
        meta = r.get('metadata') or {}
        if meta.get('id_version') != id_version_cg:
            continue
        texte = r.get('texte')
        if not isinstance(texte, str) or not texte.strip():
            continue
        cid = meta.get('id_clause')
        dedup_key = ('clause', cid) if isinstance(cid, int) and cid > 0 else ('id', r.get('id'))
        if dedup_key in seen_keys:
            continue
        seen_keys.add(dedup_key)
        filtered.append(r)
        if len(filtered) >= k:
            break
    return filtered


def retrieve_clauses(
    question: str,
    id_version_cg: int,
    k: int = 5,
    *,
    collection=None,
    llm=None,
) -> list[dict]:
    if not isinstance(question, str) or not question.strip():
        raise ValueError("La question est vide.")
    if type(id_version_cg) is not int or id_version_cg <= 0:
        raise ValueError("Une version CG valide est obligatoire.")
    if type(k) is not int or not 1 <= k <= 20:
        raise ValueError("k doit être compris entre 1 et 20.")

    from src.rag.indexer import search_clauses
    try:
        from src.rag.indexer import find_clauses_by_reference
    except ImportError:
        find_clauses_by_reference = None

    exact_hits = []
    article_numbers = extract_article_numbers(question)
    if article_numbers and callable(find_clauses_by_reference):
        exact_hits = find_clauses_by_reference(id_version_cg, article_numbers, collection=collection) or []

    search_query = translate_query_to_french(question, llm=llm)
    vector_hits = search_clauses(
        search_query,
        top_k=k,
        id_version=id_version_cg,
        collection=collection,
    )
    # Défense supplémentaire : aucune clause d'une autre version ne sort.
    return _dedupe_and_filter([*exact_hits, *vector_hits], id_version_cg, k)
