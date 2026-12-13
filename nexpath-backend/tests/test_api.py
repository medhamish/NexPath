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
    assert client.get("/api/v1/state", headers=headers).json()["profile"] == {**profile, "weeklyHours": 5.0}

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


def test_canonical_frontend_uses_backend_analysis_and_no_browser_parser(client: TestClient) -> None:
    html = client.get("/").text
    assert "NexPath.api.analyzeResume(file)" in html
    assert "NexPath.api.compareRole(role.roleId)" in html
    assert "No resume is required to explore a role." in html
    assert "Not found does not mean you lack the skill." in html
    assert "defaultAnalyzer" not in html
    assert "mammoth.extractRawText" not in html
    assert "pdfjsLib.getDocument" not in html


def test_openapi_describes_versioned_analysis_routes(client: TestClient) -> None:
    paths = client.get("/openapi.json").json()["paths"]
    assert {
        "/api/v1/health", "/api/v1/ready", "/api/v1/session", "/api/v1/state", "/api/v1/state/{key}",
        "/api/v1/roles", "/api/v1/roles/resolve", "/api/v1/resumes/analyze", "/api/v1/matches",
        "/api/v1/roadmaps/current", "/api/v1/roadmaps/history", "/api/v1/roadmaps/generate",
        "/api/v1/roadmaps/{plan_id}/accept", "/api/v1/roadmaps/{plan_id}/steps/{step_id}",
        "/api/v1/roadmaps/{plan_id}/steps/{step_id}/completion",
        "/api/v1/mentor/status", "/api/v1/mentor/messages", "/api/v1/mentor/conversation",
    } <= paths.keys()


def test_role_catalog_and_ambiguous_resolution(client: TestClient) -> None:
    catalog = client.get("/api/v1/roles")
    assert catalog.status_code == 200
    roles = catalog.json()["roles"]
    assert len(roles) == 6
    assert all(role["roleId"] and role["requiredSkills"] and role["catalogVersion"] for role in roles)
    skill_ids = {skill["skillId"] for skill in catalog.json()["skills"]}
    assert all(skill["skillId"] in skill_ids for role in roles for skill in role["requiredSkills"] + role["preferredSkills"])
    assert all(prerequisite in skill_ids for role in roles for skill in role["requiredSkills"] + role["preferredSkills"] for prerequisite in skill["prerequisites"])

    exact = client.get("/api/v1/roles/resolve", params={"query": "BI analyst"}).json()
    assert exact["status"] == "resolved"
    assert exact["role"]["roleId"] == "data-analyst"

    ambiguous = client.get("/api/v1/roles/resolve", params={"query": "developer"}).json()
    assert ambiguous["status"] == "ambiguous"
    assert len(ambiguous["matches"]) >= 3

    unmatched = client.get("/api/v1/roles/resolve", params={"query": "marine biologist"}).json()
    assert unmatched["status"] == "unmatched"

    domain = client.get("/api/v1/roles/resolve", params={"query": "Software development"}).json()
    assert domain["status"] == "ambiguous"
    assert len(domain["matches"]) == 3


def test_role_only_and_evidence_based_matching_are_deterministic(
    client: TestClient, session_headers: dict[str, str]
) -> None:
    url = "/api/v1/matches"
    role = {"roleId": "data-analyst"}
    empty = client.post(url, headers=session_headers, json=role)
    assert empty.status_code == 200
    assert empty.json()["score"] == 0
    assert len(empty.json()["required"]["missing"]) == 7
    assert "does not mean you lack" in empty.json()["required"]["missing"][0]["evidence"]

    resume = {
        "fileName": "resume.txt", "analyzedAt": "2026-01-01T00:00:00Z",
        "skills": {"Programming languages": ["Python"], "Backend & databases": ["SQL"]},
        "evidence": [
            {"skillId": "python", "name": "Python", "status": "present", "confidence": 0.95,
             "evidence": "Skills: Python", "source": "resume"},
            {"skillId": "sql", "name": "SQL", "status": "present", "confidence": 0.78,
             "evidence": "Used SQL for analysis", "source": "resume"},
        ],
        "sections": {"skills": True}, "contact": {}, "wordCount": 80, "catalogVersion": "2026.1",
    }
    saved = client.put("/api/v1/state/resume", headers=session_headers, json={"value": resume})
    assert saved.status_code == 200
    first = client.post(url, headers=session_headers, json=role).json()
    second = client.post(url, headers=session_headers, json=role).json()
    assert first == second
    assert first["score"] == 29
    assert {row["skillId"] for row in first["required"]["matched"]} == {"python", "sql"}


def test_resume_upload_is_transient_normalized_and_privacy_bounded(
    client: TestClient, session_headers: dict[str, str]
) -> None:
    body = (
        "Asha Example\nasha@example.com\nSkills\nPython, SQL, Excel and Pandas — asha@example.com\n"
        "Projects\nBuilt a data analysis dashboard using Python and Pandas. "
        "Education\nBachelor of Technology in Computer Science with statistics.\n"
    ) * 2
    response = client.post(
        "/api/v1/resumes/analyze", headers=session_headers,
        files={"resume": ("asha.txt", body.encode(), "text/plain")},
    )
    assert response.status_code == 200
    analysis = response.json()
    assert analysis["fileName"] == "asha.txt"
    assert {row["skillId"] for row in analysis["evidence"]} >= {"python", "sql", "excel", "pandas"}
    assert analysis["sections"]["skills"] is True
    assert analysis["contact"]["email"] is True
    assert "asha@example.com" not in str(analysis)
    assert "rawText" not in analysis


def test_docx_resume_is_parsed_by_the_backend(client: TestClient, session_headers: dict[str, str]) -> None:
    from io import BytesIO
    from docx import Document

    document = Document()
    document.add_paragraph("Education")
    document.add_paragraph("Bachelor of Technology, Computer Science, 2026")
    document.add_paragraph("Skills")
    document.add_paragraph("Python, SQL, Pandas, Excel, statistics, data visualization")
    document.add_paragraph("Projects")
    document.add_paragraph("Built a dashboard using Python and SQL to analyze a public dataset.")
    output = BytesIO()
    document.save(output)
    response = client.post(
        "/api/v1/resumes/analyze", headers=session_headers,
        files={"resume": ("learner.docx", output.getvalue(), "application/vnd.openxmlformats-officedocument.wordprocessingml.document")},
    )
    assert response.status_code == 200
    result = response.json()
    assert result["sections"]["education"] and result["sections"]["projects"]
    assert {item["skillId"] for item in result["evidence"]} >= {"python", "sql", "pandas", "excel"}


def test_resume_upload_rejects_unsupported_large_and_scanned_files(
    client: TestClient, session_headers: dict[str, str]
) -> None:
    unsupported = client.post(
        "/api/v1/resumes/analyze", headers=session_headers,
        files={"resume": ("resume.rtf", b"some text", "text/plain")},
    )
    assert unsupported.status_code == 415

    too_large = client.post(
        "/api/v1/resumes/analyze", headers=session_headers,
        files={"resume": ("resume.txt", b"x" * (5 * 1024 * 1024 + 1), "text/plain")},
    )
    assert too_large.status_code == 413

    from io import BytesIO
    from pypdf import PdfWriter

    writer = PdfWriter()
    writer.add_blank_page(width=612, height=792)
    pdf = BytesIO()
    writer.write(pdf)
    scanned = client.post(
        "/api/v1/resumes/analyze", headers=session_headers,
        files={"resume": ("scan.pdf", pdf.getvalue(), "application/pdf")},
    )
    assert scanned.status_code == 422
    assert scanned.json()["error"]["code"] == "resume_text_not_found"


def test_text_pdf_resume_is_parsed_by_the_backend(client: TestClient, session_headers: dict[str, str]) -> None:
    from io import BytesIO
    from pypdf import PdfWriter
    from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

    writer = PdfWriter()
    page = writer.add_blank_page(width=612, height=792)
    font = DictionaryObject({NameObject("/Type"): NameObject("/Font"), NameObject("/Subtype"): NameObject("/Type1"), NameObject("/BaseFont"): NameObject("/Helvetica")})
    page[NameObject("/Resources")] = DictionaryObject({NameObject("/Font"): DictionaryObject({NameObject("/F1"): font})})
    stream = DecodedStreamObject()
    stream.set_data(b"BT /F1 12 Tf 72 720 Td (Skills Python SQL Pandas and Excel. Projects built a data dashboard for analysis.) Tj ET")
    page[NameObject("/Contents")] = stream
    output = BytesIO()
    writer.write(output)
    response = client.post(
        "/api/v1/resumes/analyze", headers=session_headers,
        files={"resume": ("learner.pdf", output.getvalue(), "application/pdf")},
    )
    assert response.status_code == 200
    assert {item["skillId"] for item in response.json()["evidence"]} >= {"python", "sql", "pandas", "excel"}


def test_unknown_skill_ids_cannot_enter_saved_evidence(client: TestClient, session_headers: dict[str, str]) -> None:
    value = {
        "fileName": "edited.txt", "analyzedAt": "2026-01-01T00:00:00Z", "skills": {},
        "evidence": [{"skillId": "invented-skill", "name": "Invented", "status": "present"}],
        "sections": {}, "contact": {}, "wordCount": 0,
    }
    response = client.put("/api/v1/state/resume", headers=session_headers, json={"value": value})
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "invalid_state"


def test_legacy_resume_summary_is_migrated_to_catalog_evidence(
    client: TestClient, session_headers: dict[str, str]
) -> None:
    from sqlalchemy import select
    from app.database import get_db
    from app.main import app
    from app.models import AnonymousSession, AppState
    from app.security import hash_token

    legacy = {
        "fileName": "phase-zero.txt", "analyzedAt": "2026-01-01T00:00:00Z",
        "skills": {"Programming languages": ["Python", "Unlisted Tool"]},
        "sections": {}, "contact": {}, "wordCount": 40,
    }
    generator = app.dependency_overrides[get_db]()
    db = next(generator)
    token = session_headers["Authorization"].removeprefix("Bearer ")
    session = db.scalar(select(AnonymousSession).where(AnonymousSession.token_hash == hash_token(token)))
    assert session is not None
    db.add(AppState(session_id=session.id, key="resume", value=legacy))
    db.commit()
    generator.close()

    normalized = client.get("/api/v1/state", headers=session_headers).json()["resume"]
    assert normalized["skills"] == {"Programming languages": ["Python"]}
    assert normalized["evidence"][0]["skillId"] == "python"
    assert "no source excerpt" in normalized["evidence"][0]["evidence"]


def test_learner_evidence_corrections_persist_and_change_the_match(
    client: TestClient, session_headers: dict[str, str]
) -> None:
    resume = {
        "fileName": "edited.txt", "analyzedAt": "2026-01-01T00:00:00Z",
        "skills": {"Data & AI": ["Pretend Python"]},
        "evidence": [{"skillId": "python", "name": "Pretend Python", "status": "present", "confidence": 1,
                      "evidence": "Added by the learner", "source": "learner"}],
        "sections": {}, "contact": {}, "wordCount": 0,
    }
    client.put("/api/v1/state/resume", headers=session_headers, json={"value": resume})
    normalized = client.get("/api/v1/state", headers=session_headers).json()["resume"]
    assert normalized["skills"] == {"Programming languages": ["Python"]}
    assert normalized["evidence"][0]["name"] == "Python"
    first = client.post("/api/v1/matches", headers=session_headers, json={"roleId": "data-analyst"}).json()
    assert first["score"] == 14

    saved = client.get("/api/v1/state", headers=session_headers).json()["resume"]
    saved["evidence"] = []
    saved["skills"] = {}
    client.put("/api/v1/state/resume", headers=session_headers, json={"value": saved})
    assert client.get("/api/v1/state", headers=session_headers).json()["resume"]["evidence"] == []
    second = client.post("/api/v1/matches", headers=session_headers, json={"roleId": "data-analyst"}).json()
    assert second["score"] == 0
    assert second["evidenceFingerprint"] != first["evidenceFingerprint"]


def test_match_rejects_a_role_outside_the_canonical_catalog(client: TestClient, session_headers: dict[str, str]) -> None:
    response = client.post("/api/v1/matches", headers=session_headers, json={"roleId": "made-up-role"})
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "unknown_role"
