from fastapi.testclient import TestClient

from src.api.main import app


client = TestClient(app)


def test_health_is_independent_of_business_services():
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "service": "ETICS API"}


def test_swagger_is_available():
    response = client.get("/docs")
    assert response.status_code == 200


def test_cors_allows_expected_dev_origins_and_rejects_unknown_origins():
    for origin in ("http://localhost:3000", "http://localhost:5173", "http://127.0.0.1:5173"):
        response = client.options(
            "/api/v1/cp",
            headers={"Origin": origin, "Access-Control-Request-Method": "POST"},
        )
        assert response.status_code == 200
        assert response.headers["access-control-allow-origin"] == origin
        assert "access-control-allow-credentials" not in response.headers

    rejected = client.options(
        "/api/v1/cp",
        headers={"Origin": "https://untrusted.example", "Access-Control-Request-Method": "POST"},
    )
    assert "access-control-allow-origin" not in rejected.headers


def test_cp_endpoint_rejects_non_pdf_upload():
    response = client.post(
        "/api/v1/cp",
        files={"file": ("contract.txt", b"not a pdf", "text/plain")},
    )
    assert response.status_code == 400
    assert response.json()["detail"] == "Le fichier doit être un PDF"


def test_demo_cp_and_cg_flow_returns_report_without_external_services(monkeypatch):
    from src.api import main as api_main

    monkeypatch.setattr(api_main, "DEMO_MODE", True)
    response = client.post(
        "/api/v1/cp",
        files={"file": ("axa_habitation.pdf", b"%PDF-1.7\ncontent", "application/pdf")},
    )
    assert response.status_code == 200
    cp = response.json()
    assert cp["statut"] == "cg_requise"
    assert cp["mode"] == "demo"
    assert cp["metadonnees"]["assureur"] == "AXA"

    association = client.post(
        f"/api/v1/cp/{cp['cp_id']}/cg",
        json={"cg_id": cp["cg_recommandees"][0]["cg_id"]},
    )
    assert association.status_code == 200
    report_id = association.json()["rapport_id"]

    report = client.get(f"/api/v1/rapport/{report_id}")
    assert report.status_code == 200
    assert report.json()["niveau_risque_global"] == "MODERE"
    assert report.json()["nb_clauses_prioritaires"] == 2
    assert report.json()["mode"] == "demo"
    assert any("pas un avis juridique" in limit for limit in report.json()["limites"])

    analytics = client.get("/api/v1/stats/analytics")
    assert analytics.status_code == 200
    assert len(analytics.json()["signaux_par_critere"]) > 0

    chat = client.post(
        "/api/v1/chat",
        json={"cp_id": cp["cp_id"], "question": "Suis-je couvert en cas de fuite d'eau dans la cave ?"},
    )
    assert chat.status_code == 200
    assert chat.json()["citations"][0]["page"] == 18

    rapports = client.get("/api/v1/rapports")
    assert rapports.status_code == 200
    items = rapports.json()
    assert isinstance(items, list) and any(item["id_rapport"] == report_id for item in items)
    expected_keys = {
        "id_rapport", "cp_id", "cg_id", "assureur", "produit",
        "reference_cg", "niveau_risque_global", "date_generation",
        "nb_clauses_prioritaires",
    }
    matched = next(item for item in items if item["id_rapport"] == report_id)
    assert expected_keys <= set(matched.keys())
    assert matched["assureur"] == "AXA"
    assert matched["nb_clauses_prioritaires"] == 2


def test_cg_route_accepts_json_and_rejects_unknown_cp(monkeypatch):
    from src.api import main as api_main

    monkeypatch.setattr(api_main, "DEMO_MODE", True)
    response = client.post("/api/v1/cp/CP-unknown/cg", json={"cg_id": "CG-1"})
    assert response.status_code == 404


def test_rapports_list_endpoint_real_oracle(monkeypatch):
    from src.api import main as api_main

    monkeypatch.setattr(api_main, "DEMO_MODE", False)
    response = client.get("/api/v1/rapports")
    assert response.status_code == 200
    items = response.json()
    assert isinstance(items, list)
    required_keys = {
        "id_rapport", "cp_id", "cg_id", "assureur", "produit",
        "reference_cg", "niveau_risque_global", "date_generation",
        "nb_clauses_prioritaires",
    }
    for item in items:
        assert required_keys <= set(item.keys())
        assert isinstance(item["nb_clauses_prioritaires"], int)
