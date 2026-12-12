"""Tâche 6 : dix questions, isolation CG, abstention, citations et API."""
import os
import sys
from types import ModuleType
import pytest
from src.rag import chatbot, retriever
from src.api import chat_routes
from fastapi import FastAPI
from fastapi.testclient import TestClient

# Corpus contractuel fictif, distinct des véritables contrats.
CASES = [
    ('Comment rompre le contrat ?', 'La résiliation du contrat exige un préavis de deux mois.'),
    ('Quelle somme reste à ma charge après un sinistre ?', 'La franchise par sinistre est de 150 euros.'),
    ('Quand dois-je payer ma prime ?', 'La cotisation annuelle est exigible le 1er janvier.'),
    ('Les dommages intentionnels sont-ils couverts ?', 'Les dommages intentionnels causés par le souscripteur sont exclus.'),
    ('Quel délai pour déclarer un vol ?', 'Le vol doit être déclaré à l’assureur dans les deux jours ouvrés.'),
    ('Quand recevrai-je mon indemnisation ?', 'Le versement de l’indemnité intervient dans les trente jours après accord.'),
    ('Combien de temps faut-il attendre avant la prise en charge ?', 'Un délai de carence de dix jours s’applique à la garantie assistance.'),
    ('Le remorquage est-il pris en charge ?', 'Le remorquage du véhicule en panne est garanti à hauteur de 200 euros.'),
    ('Où envoyer une réclamation ?', 'Les réclamations sont adressées par écrit au service réclamations.'),
    ('Quelle est la durée initiale du contrat ?', 'Le contrat est conclu pour une durée initiale de douze mois.'),
]


def hit(i, version=1):
    return {'id': f'{version}:{i}', 'texte': CASES[i-1][1], 'distance': 0.1,
            'metadata': {'id_clause': i, 'id_version': version,
                         'reference_clause': f'Article {i}', 'reference': 'CG-TEST', 'page': i+2}}


class FakeLLM:
    def __init__(self, ids):
        self.ids = ids
    def ask_json(self, prompt, schema):
        assert 'clauses' in prompt
        return schema(ids=self.ids)


@pytest.mark.parametrize('i,question', [(i, q) for i, (q, _) in enumerate(CASES, 1)])
def test_dix_questions(i, question, monkeypatch):
    # Contrôle déterministe de la chaîne de citations, pas une mesure de qualité du LLM.
    monkeypatch.setattr(chatbot, 'retrieve_clauses', lambda *a, **kw: [hit(i), hit(i % 10 + 1)])
    result = chatbot.answer_question(question, 1, llm=FakeLLM([i]))
    assert result.trouve and len(result.citations) == 1
    c = result.citations[0]
    assert (c.id_clause, c.reference, c.page, c.texte) == (i, f'Article {i}', i+2, CASES[i-1][1])
    assert c.texte in result.reponse and c.reference in result.reponse


def test_retriever_filtre(monkeypatch):
    module = ModuleType('src.rag.indexer')
    def search(query, top_k, id_version, collection):
        assert (top_k, id_version) == (3, 1)
        return [hit(1), hit(2, 2)]
    module.search_clauses = search
    monkeypatch.setitem(sys.modules, 'src.rag.indexer', module)
    assert retriever.retrieve_clauses('question', 1, 3) == [hit(1)]
    with pytest.raises(ValueError):
        retriever.retrieve_clauses('question', None)


@pytest.mark.parametrize('ids', [[], [999], [1, 999]])
def test_abstention(ids, monkeypatch):
    monkeypatch.setattr(chatbot, 'retrieve_clauses', lambda *a, **kw: [hit(1)])
    r = chatbot.answer_question('Quel est mon numéro de contrat ?', 1, llm=FakeLLM(ids))
    assert not r.trouve and not r.citations and r.reponse == chatbot.ABSTENTION


def test_aucune_clause(monkeypatch):
    monkeypatch.setattr(chatbot, 'retrieve_clauses', lambda *a, **kw: [])
    assert not chatbot.answer_question('question', 1, llm=object()).trouve


def test_json_invente(monkeypatch):
    monkeypatch.setattr(chatbot, 'retrieve_clauses', lambda *a, **kw: [hit(1)])
    class BadLLM:
        def ask_json(self, *args):
            return {'ids': [1], 'reponse': 'Montant inventé : 5000 euros'}
    assert not chatbot.answer_question('question', 1, llm=BadLLM()).trouve


def test_api(monkeypatch):
    app = FastAPI()
    app.include_router(chat_routes.router)
    client = TestClient(app)
    monkeypatch.setattr(chat_routes, 'resolve_version', lambda r: 7 if r == 12 else None)
    def answer(q, v, k):
        assert (q, v, k) == ('question', 7, 5)
        return chatbot._abstention()
    monkeypatch.setattr(chat_routes, 'answer_question', answer)
    assert client.post('/chat', json={'id_rapport': 12, 'question': 'question'}).status_code == 200
    assert client.post('/chat', json={'id_rapport': 99, 'question': 'question'}).status_code == 404
    assert client.post('/chat', json={'id_rapport': 12, 'question': 'question', 'id_version_cg': 4}).status_code == 422
    assert client.post('/chat', json={'id_rapport': 12, 'question': ' '}).status_code == 422


@pytest.fixture(scope='module')
def real_collection(tmp_path_factory):
    from src.rag import indexer
    collection = indexer.get_collection(tmp_path_factory.mktemp('chat_chroma'))
    for version in (1, 2):
        rows = [hit(i, version) for i in range(1, 11)]
        # Version étrangère volontairement proche : doit rester inaccessible.
        collection.add(ids=[r['id'] for r in rows], documents=[r['texte'] for r in rows],
                       metadatas=[r['metadata'] for r in rows],
                       embeddings=indexer.embed_clauses([r['texte'] for r in rows]))
    return collection


@pytest.mark.skipif(os.getenv('ETICS_TEST_LLM') != '1', reason='Activer ETICS_TEST_LLM=1 pour le test réel')
@pytest.mark.parametrize('i,question', [(i, q) for i, (q, _) in enumerate(CASES, 1)] + [(0, 'Quel est le numéro de compte bancaire personnel du souscripteur ?')])
def test_rag_reel(i, question, real_collection):
    # Vrais embeddings, ChromaDB et ask_json. Aucun mock du retriever ou du LLM.
    result = chatbot.answer_question(question, 1, k=5, collection=real_collection)
    if i == 0:
        assert not result.trouve and not result.citations
    else:
        assert result.trouve
        assert {c.id_clause for c in result.citations} == {i}
        assert result.citations[0].texte == CASES[i-1][1]
        assert result.citations[0].reference == f'Article {i}'
        assert result.citations[0].page == i+2
        assert all(r['metadata']['id_version'] == 1 for r in retriever.retrieve_clauses(question, 1, collection=real_collection))


def test_page_reference_inconnues(monkeypatch):
    row = hit(1)
    row['metadata'].update(page=-1, reference_clause='')
    monkeypatch.setattr(chatbot, 'retrieve_clauses', lambda *a, **kw: [row])
    result = chatbot.answer_question('question', 1, llm=FakeLLM([1]))
    assert result.citations[0].page is None
    assert result.citations[0].reference is None
    assert 'page non renseignée' in result.reponse
    assert 'référence de clause non renseignée' in result.reponse


def test_chatbot_refuse_version_etrangere(monkeypatch):
    monkeypatch.setattr(chatbot, 'retrieve_clauses', lambda *a, **kw: [hit(1, 2)])
    assert not chatbot.answer_question('question', 1, llm=object()).trouve


def test_question_article_explicite_fr_et_arabe(tmp_path, monkeypatch):
    from src.rag import indexer

    monkeypatch.setattr(indexer, 'embed_query', lambda q: [0.9, 0.1])
    collection = indexer.get_collection(tmp_path / 'chroma_art6')
    rows = [
        {
            'id': '1:6',
            'texte': "L'assureur peut résilier avec un préavis de 15 jours.",
            'metadata': {
                'id_clause': 6,
                'id_version': 1,
                'reference_clause': 'Article 6',
                'reference': 'CG-SANTE-2025-V1',
                'theme': 'resiliation',
                'page': 1,
            },
        },
        {
            'id': '1:1',
            'texte': 'Demande de prise en charge 5 jours avant admission.',
            'metadata': {
                'id_clause': 1,
                'id_version': 1,
                'reference_clause': 'Article 1',
                'reference': 'CG-SANTE-2025-V1',
                'theme': 'obligations',
                'page': 1,
            },
        },
        {
            'id': '2:6',
            'texte': 'Clause version 2 interdite.',
            'metadata': {
                'id_clause': 6,
                'id_version': 2,
                'reference_clause': 'Article 6',
                'reference': 'CG-AUTRE',
                'theme': 'resiliation',
                'page': 9,
            },
        },
    ]
    collection.add(
        ids=[r['id'] for r in rows],
        documents=[r['texte'] for r in rows],
        metadatas=[r['metadata'] for r in rows],
        embeddings=[[0.1, 0.9], [0.9, 0.1], [0.1, 0.9]],
    )

    prompts_seen = []

    class ArticleLLM:
        def ask_json(self, prompt, schema):
            prompts_seen.append(prompt)
            if schema is retriever.QueryTranslation:
                return schema(query_fr="Que dit l'article 6 ?")
            if schema is chatbot.Selection:
                return schema(ids=[6])
            return schema(reponse="Selon l'Article 6 (page 1), la résiliation se fait avec un préavis de 15 jours.")

    res_fr = chatbot.answer_question("Explique l'Article 6", 1, k=2, collection=collection, llm=ArticleLLM())
    assert res_fr.trouve
    assert res_fr.citations[0].reference == 'Article 6'
    assert res_fr.citations[0].page == 1
    assert 'Article 6' in res_fr.reponse
    assert any('"reference": "Article 6"' in p and '"page": 1' in p for p in prompts_seen)

    res_ar = chatbot.answer_question("المادة 6", 1, k=2, collection=collection, llm=ArticleLLM())
    assert res_ar.trouve
    assert res_ar.citations[0].id_clause == 6
    assert res_ar.citations[0].reference == 'Article 6'


def test_question_multilingue_anglais_et_darija(monkeypatch):
    module = ModuleType('src.rag.indexer')
    search_queries = []

    def fake_search(query, top_k, id_version, collection):
        search_queries.append(query)
        return [
            {
                'id': '1:6',
                'texte': "L'assureur peut résilier à tout moment sans préavis supérieur à 15 jours.",
                'distance': 0.1,
                'metadata': {
                    'id_clause': 6,
                    'id_version': 1,
                    'reference_clause': 'Article 6',
                    'reference': 'CG-SANTE-2025-V1',
                    'theme': 'resiliation',
                    'page': 1,
                },
            }
        ]

    module.search_clauses = fake_search
    module.find_clauses_by_reference = lambda *a, **kw: []
    monkeypatch.setitem(sys.modules, 'src.rag.indexer', module)

    class MultilingualLLM:
        def __init__(self, target):
            self.target = target
            self.synth_prompts = []

        def ask_json(self, prompt, schema):
            if schema is retriever.QueryTranslation:
                return schema(query_fr="L'assureur peut-il résilier le contrat selon l'article 6 ?")
            if schema is chatbot.Selection:
                return schema(ids=[6])
            if schema is chatbot.SynthesizedAnswer:
                self.synth_prompts.append(prompt)
                if self.target == 'en':
                    return schema(reponse="Under Article 6 (page 1), the insurer may cancel with up to 15 days' notice.")
                return schema(
                    reponse=(
                        "ETICS ma kay3tich istichara qanouniya. B nisba l Article 6 (page 1), "
                        "l'assureur yqder yfessakh l'3aqd b préavis ma yfoutch 15 youm."
                    )
                )
            raise AssertionError(f"Unexpected schema {schema}")

    en_llm = MultilingualLLM('en')
    res_en = chatbot.answer_question("What does the cancellation policy say?", 1, llm=en_llm)
    assert search_queries[-1] == "L'assureur peut-il résilier le contrat selon l'article 6 ?"
    assert res_en.trouve
    assert res_en.citations[0].reference == 'Article 6'
    assert res_en.citations[0].page == 1
    assert "Article 6" in res_en.reponse and "page 1" in res_en.reponse
    assert "anglais" in en_llm.synth_prompts[0]

    dar_llm = MultilingualLLM('darija_lat')
    res_dar = chatbot.answer_question("wach had l'article 6 qanouni? chre7 lia b darija", 1, llm=dar_llm)
    assert len(search_queries) >= 2
    assert res_dar.trouve
    assert res_dar.citations[0].reference == 'Article 6'
    assert '"question_juridique": true' in dar_llm.synth_prompts[0]
    assert "darija marocaine en caractères latins" in dar_llm.synth_prompts[0]
    assert "istichara qanouniya" in res_dar.reponse

    class EmptyLLM:
        def ask_json(self, prompt, schema):
            if schema is retriever.QueryTranslation:
                return schema(query_fr="information absente")
            if schema is chatbot.Selection:
                return schema(ids=[])
            return None

    abs_en = chatbot.answer_question("Is dental surgery covered in Paris?", 1, llm=EmptyLLM())
    assert not abs_en.trouve and abs_en.citations == []
    assert abs_en.reponse != chatbot.ABSTENTION
    assert "not appear" in abs_en.reponse

    abs_dar = chatbot.answer_question("wach hadchi kayn f darija? chre7 lia b darija", 1, llm=EmptyLLM())
    assert not abs_dar.trouve and abs_dar.citations == []
    assert "makaynach" in abs_dar.reponse


def test_synthese_darija_repond_directement_sans_copier_ni_repeter_question(monkeypatch):
    clause_fr = (
        "Sous peine de déchéance automatique et irrévocable de tout droit à indemnité, "
        "l'assuré doit déclarer tout sinistre par écrit dans un délai strict de 24 heures "
        "suivant sa survenance, y compris en cas de force majeure ou d'hospitalisation."
    )
    question = "ila wa9a3 liya accident w t3atalt ma dertch déclaration, wach t9der charika ma t3awdnich ?"
    assert chatbot.detect_target_language(question)[0] == "darija_lat"

    monkeypatch.setattr(
        chatbot,
        "retrieve_clauses",
        lambda *a, **kw: [
            {
                "id": "1:6",
                "texte": clause_fr,
                "distance": 0.08,
                "metadata": {
                    "id_clause": 6,
                    "id_version": 1,
                    "reference_clause": "Article 6",
                    "reference": "CG-SANTE-2025-V1",
                    "theme": "obligations",
                    "page": 2,
                },
            }
        ],
    )

    synth_prompts = []
    synth_calls = 0

    class RetryDarijaLLM:
        def ask_json(self, prompt, schema):
            nonlocal synth_calls
            if schema is chatbot.Selection:
                return schema(ids=[6])
            if schema is chatbot.SynthesizedAnswer:
                synth_prompts.append(prompt)
                synth_calls += 1
                if synth_calls == 1:
                    return schema(
                        reponse=f"Article 6, page 2 : {clause_fr} Donc, wach t9der charika ma t3awdnich ?"
                    )
                return schema(
                    reponse=(
                        "Iyeh, 3la hsab Article 6 (page 2), charika t9der tarfad t3awdek "
                        "ila t3atalti ktar mn 24 sa3a bla ma dertich déclaration par écrit, "
                        "w hadchi hta f halat l-force majeure."
                    )
                )
            raise AssertionError(f"Schema inattendu : {schema}")

    res = chatbot.answer_question(question, 1, llm=RetryDarijaLLM())
    assert synth_calls == 2
    assert "INTERDICTION DE RÉPÉTER LA QUESTION" in synth_prompts[0]
    assert "PAS DE COPIER-COLLER BRUT EN FRANÇAIS" in synth_prompts[0]
    assert "EXEMPLE DE RÉPONSE ATTENDUE EN DARIJA" in synth_prompts[0]
    assert "CORRECTION OBLIGATOIRE" in synth_prompts[1]
    assert res.trouve
    assert res.reponse.startswith("Iyeh,")
    assert clause_fr not in res.reponse
    assert not res.reponse.endswith("?")
    assert "Article 6" in res.reponse and "page 2" in res.reponse
    assert res.citations[0].reference == "Article 6" and res.citations[0].page == 2
