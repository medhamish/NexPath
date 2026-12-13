from fastapi.testclient import TestClient


def test_health_and_readiness(client: TestClient) -> None:
    assert client.get("/api/v1/health").json() == {"status": "ok"}
    assert client.get("/api/v1/ready").json() == {"status": "ready", "database": "connected"}


def test_anonymous_session_and_state_lifecycle(client: TestClient) -> None:
    created = client.post("/api/v1/session")
    assert created.status_code == 201
    token = created.json()["token"]
    assert len(token) == 64
    headers = {"Authorization": f"Bearer {token}"}

    profile = {
        "name": "Asha", "college": "Example University", "degree": "B.Tech", "branch": "CSE",
        "year": "3rd year", "gradYear": "2027", "interests": "Data", "role": "Data Analyst",
    }
    saved = client.put("/api/v1/state/profile", headers=headers, json={"value": profile})
    assert saved.status_code == 200
    assert saved.json() == {"key": "profile", "ok": True}
    assert client.get("/api/v1/state", headers=headers).json()["profile"] == profile

    deleted = client.delete("/api/v1/state", headers=headers)
    assert deleted.status_code == 200
    assert client.get("/api/v1/state", headers=headers).json() == {}


def test_state_requires_valid_session(client: TestClient) -> None:
    response = client.get("/api/v1/state")
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "unauthorized"


def test_state_rejects_unknown_keys_and_invalid_profiles(client: TestClient, session_headers: dict[str, str]) -> None:
    unknown = client.put("/api/v1/state/ai", headers=session_headers, json={"value": {"key": "secret"}})
    assert unknown.status_code == 422

    invalid_profile = client.put(
        "/api/v1/state/profile",
        headers=session_headers,
        json={"value": {"name": "", "role": "Engineer", "gradYear": "1800"}},
    )
    assert invalid_profile.status_code == 422
    assert invalid_profile.json()["error"]["code"] == "invalid_state"


def test_frontend_is_canonical_and_legacy_paths_redirect(client: TestClient) -> None:
    home = client.get("/", follow_redirects=False)
    assert home.status_code == 200
    assert "NexPath" in home.text

    legacy = client.get("/dashboard.html", follow_redirects=False)
    assert legacy.status_code == 307
    assert legacy.headers["location"] == "/nexpath.html"


def test_openapi_describes_phase_zero_routes(client: TestClient) -> None:
    paths = client.get("/openapi.json").json()["paths"]
    assert {"/api/v1/health", "/api/v1/ready", "/api/v1/session", "/api/v1/state", "/api/v1/state/{key}"} <= paths.keys()
