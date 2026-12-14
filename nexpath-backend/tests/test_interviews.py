from __future__ import annotations

from uuid import uuid4

from fastapi.testclient import TestClient

from app.errors import ApiError
from app.schemas import InterviewFeedback


def _feedback() -> InterviewFeedback:
    return InterviewFeedback(
        strengths=["You connected your answer to the question."],
        improvements=["Add a concrete example."],
        evidence=["You mentioned working through the problem step by step."],
        dimensions=[
            {"name": "Relevance", "level": "strong", "explanation": "Directly addressed the prompt."},
            {"name": "Structure", "level": "developing", "explanation": "A clearer sequence would help."},
            {"name": "Specificity", "level": "needs_practice", "explanation": "No concrete example was included."},
            {"name": "Communication", "level": "strong", "explanation": "The point was understandable."},
        ],
        practiceSteps=["Prepare one concise example."],
        rubricVersion="nexpath-interview-rubric-v1",
    )


def _assess(**kwargs):
    number = kwargs["question_number"]
    final = number == kwargs["question_count"]
    summary = ({
        "strengths": ["Clear explanations."],
        "areasToImprove": ["Use more specific examples."],
        "nextSteps": ["Practice a project story."],
        "message": "You completed the practice interview.",
    } if final else None)
    return _feedback(), (None if final else f"Question {number + 1}: How would you approach a related challenge?"), summary


def test_interview_server_state_idempotent_retries_and_final_limit(
    client: TestClient, session_headers: dict[str, str], monkeypatch
) -> None:
    monkeypatch.setattr("app.interviews.first_question", lambda *_: "Tell me about a project you enjoyed.")
    monkeypatch.setattr("app.interviews.assess_answer", _assess)
    created = client.post("/api/v1/interviews", headers=session_headers, json={
        "role": "Data Analyst", "mode": "behavioral", "difficulty": "beginner", "questionCount": 3,
    })
    assert created.status_code == 200
    interview = created.json()
    interview_id = interview["interviewId"]
    assert interview["status"] == "active" and interview["turnCount"] == 0
    assert interview["turns"][0]["kind"] == "question"

    answer_id = str(uuid4())
    payload = {"answer": "I built a small dashboard for a class project.", "turnId": answer_id}
    first = client.post(f"/api/v1/interviews/{interview_id}/answers", headers=session_headers, json=payload)
    assert first.status_code == 200
    assert first.json()["interview"]["turnCount"] == 1
    assert first.json()["nextQuestion"].startswith("Question 2")
    retry = client.post(f"/api/v1/interviews/{interview_id}/answers", headers=session_headers, json=payload)
    assert retry.status_code == 200
    assert retry.json() == first.json()
    assert client.get(f"/api/v1/interviews/{interview_id}", headers=session_headers).json()["turnCount"] == 1

    for number in (2, 3):
        response = client.post(
            f"/api/v1/interviews/{interview_id}/answers", headers=session_headers,
            json={"answer": f"Answer for question {number}.", "turnId": str(uuid4())},
        )
        assert response.status_code == 200
    finished = client.get(f"/api/v1/interviews/{interview_id}", headers=session_headers).json()
    assert finished["status"] == "finished"
    assert finished["summary"]["nextSteps"]
    assert client.post(f"/api/v1/interviews/{interview_id}/answers", headers=session_headers,
                       json={"answer": "Extra", "turnId": str(uuid4())}).status_code == 409


def test_interview_owner_isolation_delete_and_export(
    client: TestClient, session_headers: dict[str, str], monkeypatch
) -> None:
    monkeypatch.setattr("app.interviews.first_question", lambda *_: "What interests you about this role?")
    created = client.post("/api/v1/interviews", headers=session_headers,
                          json={"role": "Software Developer", "questionCount": 3})
    interview_id = created.json()["interviewId"]
    other = client.post("/api/v1/session").json()
    other_headers = {"Authorization": f"Bearer {other['token']}"}
    assert client.get(f"/api/v1/interviews/{interview_id}", headers=other_headers).status_code == 404
    assert len(client.get("/api/v1/state", headers=session_headers).json()["interviews"]) == 1
    assert client.delete(f"/api/v1/interviews/{interview_id}", headers=session_headers).status_code == 200
    assert client.get("/api/v1/interviews", headers=session_headers).json() == []


def test_model_failure_does_not_create_an_interview(
    client: TestClient, session_headers: dict[str, str], monkeypatch
) -> None:
    def unavailable(*_args):
        raise ApiError(503, "model_unavailable", "The model is unavailable.")

    monkeypatch.setattr("app.interviews.first_question", unavailable)
    response = client.post("/api/v1/interviews", headers=session_headers,
                           json={"role": "Data Analyst", "questionCount": 3})
    assert response.status_code == 503
    assert client.get("/api/v1/interviews", headers=session_headers).json() == []


def test_interview_feedback_json_schema_is_inline_for_ollama(monkeypatch) -> None:
    from app.interview_ai import assess_answer

    captured = {}

    def fake_chat(_system, _prompt, schema):
        captured["schema"] = schema
        feedback = _feedback().model_dump()
        feedback["rubricVersion"] = "untrusted-model-value"
        return {"feedback": feedback, "nextQuestion": "What did you learn from it?", "summary": None}

    monkeypatch.setattr("app.interview_ai._chat", fake_chat)
    feedback, next_question, summary = assess_answer(
        role="Data Analyst", mode="behavioral", difficulty="beginner", question_number=1,
        question_count=3, question="Tell me about a project.", answer="I made a class dashboard.", prior_feedback=[],
    )
    assert feedback.rubricVersion == "nexpath-interview-rubric-v1"
    assert next_question and summary is None

    def has_reference(value) -> bool:
        if isinstance(value, dict):
            return "$ref" in value or any(has_reference(child) for child in value.values())
        if isinstance(value, list):
            return any(has_reference(child) for child in value)
        return False

    assert not has_reference(captured["schema"])


def test_voice_routes_require_local_voice_enabled(client: TestClient, session_headers: dict[str, str], monkeypatch) -> None:
    monkeypatch.setenv("NEXPATH_ENABLE_VOICE", "0")
    transcription = client.post("/api/v1/speech/transcribe", headers=session_headers,
                                files={"audio": ("answer.webm", b"audio", "audio/webm")})
    assert transcription.status_code == 503
    assert transcription.json()["error"]["code"] == "voice_disabled"
    speech = client.post("/api/v1/speech/synthesize", headers=session_headers, json={"text": "Hello."})
    assert speech.status_code == 503
