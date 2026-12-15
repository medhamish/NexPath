from fastapi.testclient import TestClient
from datetime import datetime, timedelta, timezone


def test_health_and_readiness(client: TestClient) -> None:
    alive = client.get("/api/v1/health")
    assert alive.json() == {"status": "ok"}
    assert alive.headers.get("x-request-id")
    assert alive.headers["x-content-type-options"] == "nosniff"
    assert client.get("/api/v1/ready").json() == {"status": "ready", "database": "connected"}


def test_operational_metrics_are_authenticated_and_route_scoped(client: TestClient, session_headers) -> None:
    response = client.get("/api/v1/ops/metrics", headers=session_headers)
    assert response.status_code == 200
    assert response.json()["scope"] == "this_api_process_since_startup"
    assert client.get("/api/v1/ops/metrics").status_code == 401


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


def test_expired_session_token_is_rejected(client: TestClient, monkeypatch) -> None:
    created = client.post("/api/v1/session")
    headers = {"Authorization": f"Bearer {created.json()['token']}"}
    class ExpiredClock(datetime):
        @classmethod
        def now(cls, tz=None):
            value = datetime.now(timezone.utc) + timedelta(days=91)
            return value if tz else value.replace(tzinfo=None)
    monkeypatch.setattr("app.security.datetime", ExpiredClock)
    result = client.get("/api/v1/state", headers=headers)
    assert result.status_code == 401
    assert result.json()["error"]["code"] == "unauthorized"


def test_complete_data_export_includes_saved_state_and_roadmap(client: TestClient, session_headers) -> None:
    profile = {
        "name": "Learner", "college": "Example", "degree": "B.Tech", "branch": "CSE",
        "year": "3rd year", "gradYear": "2027", "interests": "Data", "role": "Data Analyst",
    }
    assert client.put("/api/v1/state/profile", headers=session_headers, json={"value": profile}).status_code == 200
    created = client.post("/api/v1/roadmaps/generate", headers=session_headers, json={"roleId": "data-analyst"})
    assert created.status_code == 200
    response = client.get("/api/v1/export", headers=session_headers)
    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    exported = response.json()
    assert exported["state"]["profile"]["name"] == "Learner"
    assert exported["roadmaps"][0]["planId"] == created.json()["planId"]
    assert "nexpath-data-export.json" in response.headers["content-disposition"]


def test_voice_synthesis_is_rate_limited_per_session(client: TestClient, session_headers, monkeypatch) -> None:
    monkeypatch.setenv("NEXPATH_ENABLE_VOICE", "1")
    monkeypatch.setenv("NEXPATH_VOICE_REQUESTS_PER_MINUTE", "1")
    monkeypatch.setattr("app.main._voice_call", lambda *_args, **_kwargs: (b"wav", "audio/wav"))
    first = client.post("/api/v1/speech/synthesize", headers=session_headers, json={"text": "Hello."})
    second = client.post("/api/v1/speech/synthesize", headers=session_headers, json={"text": "Again."})
    assert first.status_code == 200
    assert second.status_code == 429
    assert second.headers["retry-after"] == "60"


def test_upload_body_limit_rejects_oversized_request_before_parsing(client: TestClient) -> None:
    result = client.post(
        "/api/v1/resumes/analyze",
        content=b"x" * (6 * 1024 * 1024 + 1),
        headers={"Content-Type": "application/octet-stream"},
    )
    assert result.status_code == 413
    assert result.json()["error"]["code"] == "upload_too_large"


def test_delete_all_removes_relational_roadmap_and_interview_records(
    client: TestClient, session_headers, monkeypatch
) -> None:
    monkeypatch.setattr("app.interviews.first_question", lambda *_args: "Tell me about a project.")
    plan = client.post("/api/v1/roadmaps/generate", headers=session_headers, json={"roleId": "data-analyst"})
    interview = client.post("/api/v1/interviews", headers=session_headers, json={
        "role": "Data Analyst", "mode": "behavioral", "difficulty": "beginner", "questionCount": 3,
    })
    assert plan.status_code == interview.status_code == 200
    deleted = client.delete("/api/v1/state", headers=session_headers)
    assert deleted.status_code == 200
    assert client.get("/api/v1/state", headers=session_headers).json() == {}
    assert client.get("/api/v1/interviews", headers=session_headers).json() == []
    assert client.get("/api/v1/roadmaps/history?roleId=data-analyst", headers=session_headers).json() == []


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
    assert "Add the skills you have" in html
    assert "Resume on file:" in html
    assert "Suggested from your resume" in html
    assert "Compare with " in html
    assert "NexPath.resume.addSkill" in html
    assert "defaultAnalyzer" not in html
    assert "mammoth.extractRawText" not in html
    assert "pdfjsLib.getDocument" not in html


def test_frontend_exposes_multi_role_timeline_roadmap_and_resume_mentor_context(client: TestClient) -> None:
    html = client.get("/").text
    assert "Role and timeline" in html
    assert "data-rm-preset" in html
    assert "data-rm-apply" in html
    assert "roadmapPrefs" in html
    assert "Resume analysis" in html
    assert "Choose context for your message" not in html
    assert "data-m-context" not in html
    assert "CONTEXT_KEYS = ['role', 'skills', 'resume', 'roadmap']" in html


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
    assert len(roles) == 12
    assert {"software-engineer", "java-developer", "data-engineer", "cybersecurity-analyst", "qa-engineer", "ui-ux-designer"} <= {role["roleId"] for role in roles}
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
    assert len(empty.json()["required"]["missing"]) == 11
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
    assert first["score"] == 18
    assert {row["skillId"] for row in first["required"]["matched"]} == {"python", "sql"}

    learner = {
        "fileName": "Learner-provided skills", "analyzedAt": "2026-01-02T00:00:00Z",
        "skills": {"Data & AI": ["Python"]},
        "evidence": [{
            "skillId": "python", "name": "Python", "status": "present", "confidence": 1,
            "evidence": "Added by the learner; not detected in resume text.", "source": "learner",
        }],
        "sections": {}, "contact": {}, "wordCount": 0, "catalogVersion": "2026.1",
    }
    assert client.put("/api/v1/state/resume", headers=session_headers, json={"value": learner}).status_code == 200
    manual = client.post(url, headers=session_headers, json=role).json()
    assert manual["score"] == 9
    assert {row["skillId"] for row in manual["required"]["matched"]} == {"python"}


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
    assert analysis["ats"]["score"] > 0
    assert analysis["ats"]["checks"]
    assert "asha@example.com" not in str(analysis)
    assert "rawText" not in analysis


def test_resume_parser_recognizes_common_engineering_skills(
    client: TestClient, session_headers: dict[str, str]
) -> None:
    body = (
        "Ravi Example\nravi@example.com\nSkills\nJava, Spring Boot, MySQL, REST APIs, Git, Docker\n"
        "Projects\nBuilt a Node.js service with PostgreSQL and wrote unit testing with JUnit.\n"
        "Education\nB.Tech Computer Science with data structures and algorithms.\n"
    )
    response = client.post(
        "/api/v1/resumes/analyze", headers=session_headers,
        files={"resume": ("ravi.txt", body.encode(), "text/plain")},
    )
    assert response.status_code == 200
    skill_ids = {row["skillId"] for row in response.json()["evidence"]}
    assert {"java", "spring-boot", "mysql", "rest-api", "git", "docker", "nodejs", "postgresql", "testing", "data-structures"} <= skill_ids


def test_resume_ats_score_and_contact_links_are_reported(
    client: TestClient, session_headers: dict[str, str]
) -> None:
    body = (
        "Asha Example\nasha@example.com\n+91 98765 43210\n"
        "Summary\nFinal-year computer science student building data products.\n"
        "Education\nBachelor of Technology in Computer Science, 2027.\n"
        "Experience\nData analyst intern building reporting dashboards for a startup.\n"
        "Projects\nBuilt a dashboard using Python, SQL, Pandas, Excel, statistics and data visualization.\n"
        "Skills\nPython, SQL, Pandas, Excel, statistics, data visualization, machine learning, Tableau\n"
        "Certifications\nGoogle Data Analytics Certificate\n"
        "linkedin.com/in/asha-example\ngithub.com/asha-example\n"
        "Describing the work in enough detail to reach a realistic resume word count for the score. " * 20
    )
    response = client.post(
        "/api/v1/resumes/analyze", headers=session_headers,
        files={"resume": ("asha.txt", body.encode(), "text/plain")},
    )
    assert response.status_code == 200
    analysis = response.json()
    assert analysis["contact"] == {"email": True, "phone": True, "linkedin": True, "github": True}
    ats = analysis["ats"]
    assert ats["basis"] == "resume_readiness_heuristics"
    assert 0 <= ats["score"] <= 100
    by_id = {check["id"]: check for check in ats["checks"]}
    assert by_id["linkedin"]["passed"] is True
    assert by_id["github"]["passed"] is True
    assert by_id["linkedin"]["points"] == 4
    assert ats["score"] == sum(check["points"] for check in ats["checks"])
    assert by_id["skill_coverage"]["points"] >= 15

    saved = client.put("/api/v1/state/resume", headers=session_headers, json={"value": analysis})
    assert saved.status_code == 200
    stored = client.get("/api/v1/state", headers=session_headers).json()["resume"]
    assert stored["ats"]["score"] == ats["score"]


def test_docx_header_contact_and_hyperlinks_are_detected(
    client: TestClient, session_headers: dict[str, str]
) -> None:
    from io import BytesIO
    from docx import Document
    from docx.opc.constants import RELATIONSHIP_TYPE as RT
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn

    def add_link(paragraph, url: str, label: str) -> None:
        relation_id = paragraph.part.relate_to(url, RT.HYPERLINK, is_external=True)
        hyperlink = OxmlElement("w:hyperlink")
        hyperlink.set(qn("r:id"), relation_id)
        run = OxmlElement("w:r")
        text = OxmlElement("w:t")
        text.text = label
        run.append(text)
        hyperlink.append(run)
        paragraph._p.append(hyperlink)

    document = Document()
    header = document.sections[0].header
    header.paragraphs[0].text = "Asha Example | asha@example.com"
    add_link(header.add_paragraph(), "https://www.linkedin.com/in/asha-example", "LinkedIn")
    add_link(header.add_paragraph(), "https://github.com/asha-example", "GitHub")
    document.add_paragraph("Education")
    document.add_paragraph("Bachelor of Technology, Computer Science, 2026")
    document.add_paragraph("Skills")
    document.add_paragraph("Python, SQL, Pandas, Excel and statistics for data analysis.")
    output = BytesIO()
    document.save(output)
    response = client.post(
        "/api/v1/resumes/analyze", headers=session_headers,
        files={"resume": ("header.docx", output.getvalue(), "application/vnd.openxmlformats-officedocument.wordprocessingml.document")},
    )
    assert response.status_code == 200
    result = response.json()
    assert result["contact"]["email"] is True
    assert result["contact"]["linkedin"] is True
    assert result["contact"]["github"] is True
    assert result["ats"]["score"] > 0


def test_pdf_link_annotations_are_detected_as_contact_links(
    client: TestClient, session_headers: dict[str, str]
) -> None:
    from io import BytesIO
    from pypdf import PdfWriter
    from pypdf.generic import ArrayObject, DecodedStreamObject, DictionaryObject, FloatObject, NameObject, TextStringObject

    writer = PdfWriter()
    page = writer.add_blank_page(width=612, height=792)
    font = DictionaryObject({NameObject("/Type"): NameObject("/Font"), NameObject("/Subtype"): NameObject("/Type1"), NameObject("/BaseFont"): NameObject("/Helvetica")})
    page[NameObject("/Resources")] = DictionaryObject({NameObject("/Font"): DictionaryObject({NameObject("/F1"): font})})
    stream = DecodedStreamObject()
    stream.set_data(b"BT /F1 12 Tf 72 720 Td (Education Skills Python SQL Pandas Excel Projects Experience built a data dashboard for analysis.) Tj ET")
    page[NameObject("/Contents")] = stream
    link = DictionaryObject({
        NameObject("/Type"): NameObject("/Annot"),
        NameObject("/Subtype"): NameObject("/Link"),
        NameObject("/Rect"): ArrayObject([FloatObject(0), FloatObject(0), FloatObject(120), FloatObject(20)]),
        NameObject("/A"): DictionaryObject({
            NameObject("/S"): NameObject("/URI"),
            NameObject("/URI"): TextStringObject("https://github.com/asha-example"),
        }),
    })
    page[NameObject("/Annots")] = ArrayObject([writer._add_object(link)])
    output = BytesIO()
    writer.write(output)
    response = client.post(
        "/api/v1/resumes/analyze", headers=session_headers,
        files={"resume": ("links.pdf", output.getvalue(), "application/pdf")},
    )
    assert response.status_code == 200
    result = response.json()
    assert result["contact"]["github"] is True
    assert result["contact"]["linkedin"] is False
    assert result["ats"]["score"] > 0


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
    assert first["score"] == 9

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


def test_resume_analysis_is_saved_for_other_features_automatically(
    client: TestClient, session_headers: dict[str, str]
) -> None:
    body = (
        "Asha Example\nasha@example.com\nEducation\nB.Tech Computer Science 2027\n"
        "Skills\nPython, SQL, Pandas, Excel and statistics\n"
        "Projects\nBuilt a dashboard with Python and SQL.\n"
    )
    analyzed = client.post(
        "/api/v1/resumes/analyze", headers=session_headers,
        files={"resume": ("saved.txt", body.encode(), "text/plain")},
    )
    assert analyzed.status_code == 200
    state = client.get("/api/v1/state", headers=session_headers).json()
    assert state["resume"]["fileName"] == "saved.txt"
    assert state["resume"]["ats"]["score"] == analyzed.json()["ats"]["score"]
    assert "rawText" not in state["resume"]
    assert "asha@example.com" not in str(state)
    assert state.get("match") is None


def test_account_register_claim_login_logout_and_persistence(client: TestClient) -> None:
    guest = client.post("/api/v1/session")
    guest_headers = {"Authorization": f"Bearer {guest.json()['token']}"}
    profile = {
        "name": "Asha", "college": "Example University", "degree": "B.Tech", "branch": "CSE",
        "year": "3rd year", "gradYear": "2027", "interests": "Data", "role": "Data Analyst",
    }
    assert client.put("/api/v1/state/profile", headers=guest_headers, json={"value": profile}).status_code == 200

    registered = client.post(
        "/api/v1/auth/register", headers=guest_headers,
        json={"name": "Asha Sharma", "email": "Asha@Example.com", "password": "correct-horse-1"},
    )
    assert registered.status_code == 201
    account = registered.json()
    assert account["user"]["email"] == "asha@example.com"
    assert account["user"]["name"] == "Asha Sharma"
    headers = {"Authorization": f"Bearer {account['token']}"}
    assert client.get("/api/v1/auth/me", headers=headers).json()["user"]["email"] == "asha@example.com"
    assert client.get("/api/v1/state", headers=headers).json()["profile"]["role"] == "Data Analyst"
    assert client.get("/api/v1/state", headers=guest_headers).status_code == 401

    duplicate = client.post(
        "/api/v1/auth/register",
        json={"name": "Other", "email": "asha@example.com", "password": "correct-horse-2"},
    )
    assert duplicate.status_code == 409
    assert duplicate.json()["error"]["code"] == "email_taken"
    assert client.post(
        "/api/v1/auth/login", json={"email": "asha@example.com", "password": "wrong-password"}
    ).status_code == 401

    resumed = client.post(
        "/api/v1/auth/login", json={"email": "asha@example.com", "password": "correct-horse-1"}
    )
    assert resumed.status_code == 200
    new_headers = {"Authorization": f"Bearer {resumed.json()['token']}"}
    assert resumed.json()["token"] != account["token"]
    assert client.get("/api/v1/state", headers=headers).status_code == 401
    assert client.get("/api/v1/state", headers=new_headers).json()["profile"]["role"] == "Data Analyst"

    assert client.post("/api/v1/auth/logout", headers=new_headers).status_code == 200
    assert client.get("/api/v1/state", headers=new_headers).status_code == 401
    reentered = client.post(
        "/api/v1/auth/login", json={"email": "asha@example.com", "password": "correct-horse-1"}
    )
    assert reentered.status_code == 200
    final_headers = {"Authorization": f"Bearer {reentered.json()['token']}"}
    assert client.get("/api/v1/state", headers=final_headers).json()["profile"]["role"] == "Data Analyst"


def test_account_registration_validation_and_anonymous_auth_me(client: TestClient) -> None:
    guest = client.post("/api/v1/session")
    guest_headers = {"Authorization": f"Bearer {guest.json()['token']}"}
    assert client.get("/api/v1/auth/me", headers=guest_headers).json() == {"user": None}
    bad_email = client.post(
        "/api/v1/auth/register", json={"name": "A", "email": "not-an-email", "password": "password123"}
    )
    assert bad_email.status_code == 422
    short_password = client.post(
        "/api/v1/auth/register", json={"name": "A", "email": "a@example.com", "password": "short"}
    )
    assert short_password.status_code == 422
    blank_name = client.post(
        "/api/v1/auth/register", json={"name": " ", "email": "a@example.com", "password": "password123"}
    )
    assert blank_name.status_code == 422
    assert client.get("/api/v1/auth/me").status_code == 401
