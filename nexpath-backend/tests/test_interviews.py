from __future__ import annotations

import importlib.util
import io
import json
import sys
import types
from pathlib import Path
from uuid import uuid4

from fastapi.testclient import TestClient
from starlette.datastructures import Headers, UploadFile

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


def test_interview_answer_stream_emits_next_question_and_replays_done(
    client: TestClient, session_headers: dict[str, str], monkeypatch
) -> None:
    monkeypatch.setattr("app.interviews.first_question", lambda *_: "Tell me about a project you enjoyed.")

    def fake_stream(**_kwargs):
        yield ("next_question", "How did you test your solution?")
        yield ("result", (_feedback(), "How did you test your solution?", None))

    monkeypatch.setattr("app.interviews.stream_assess_answer", fake_stream)
    created = client.post("/api/v1/interviews", headers=session_headers, json={
        "role": "Data Analyst", "mode": "behavioral", "difficulty": "beginner", "questionCount": 3,
    })
    interview_id = created.json()["interviewId"]
    payload = {"answer": "I built a class dashboard and checked it manually.", "turnId": str(uuid4())}
    first = client.post(
        f"/api/v1/interviews/{interview_id}/answers/stream", headers=session_headers, json=payload,
    )
    assert first.status_code == 200
    assert first.headers["content-type"].startswith("application/x-ndjson")
    assert first.headers["cache-control"] == "no-store"
    events = [json.loads(line) for line in first.text.splitlines() if line.strip()]
    assert events[0] == {"type": "next_question", "question": "How did you test your solution?", "number": 2}
    assert events[-1]["type"] == "done"
    result = events[-1]["response"]
    assert result["nextQuestion"] == "How did you test your solution?"
    assert result["interview"]["turnCount"] == 1
    assert result["interview"]["turns"][-1]["content"] == "How did you test your solution?"

    replay = client.post(
        f"/api/v1/interviews/{interview_id}/answers/stream", headers=session_headers, json=payload,
    )
    assert replay.status_code == 200
    replay_events = [json.loads(line) for line in replay.text.splitlines() if line.strip()]
    assert replay_events == [{"type": "done", "response": result}]
    assert client.get(f"/api/v1/interviews/{interview_id}", headers=session_headers).json()["turnCount"] == 1


def test_interview_answer_stream_emits_final_summary_before_done(
    client: TestClient, session_headers: dict[str, str], monkeypatch
) -> None:
    monkeypatch.setattr("app.interviews.first_question", lambda *_: "Tell me about a project you enjoyed.")
    created = client.post("/api/v1/interviews", headers=session_headers, json={
        "role": "Data Analyst", "mode": "behavioral", "difficulty": "beginner", "questionCount": 3,
    })
    interview_id = created.json()["interviewId"]
    calls = {"n": 0}

    def fake_stream(**kwargs):
        calls["n"] += 1
        if kwargs["question_number"] < 3:
            yield ("next_question", f"Question {kwargs['question_number'] + 1}?")
            yield ("result", (_feedback(), f"Question {kwargs['question_number'] + 1}?", None))
            return
        yield ("summary_message", "You explained your example clearly.")
        summary = {
            "message": "You explained your example clearly.",
            "strengths": ["Clear structure"],
            "areasToImprove": ["Add measurable results"],
            "nextSteps": ["Quantify one outcome from your project"],
        }
        yield ("result", (_feedback(), None, summary))

    monkeypatch.setattr("app.interviews.stream_assess_answer", fake_stream)
    response = None
    for number in range(1, 4):
        response = client.post(
            f"/api/v1/interviews/{interview_id}/answers/stream", headers=session_headers,
            json={"answer": f"I built a dashboard {number}.", "turnId": str(uuid4())},
        )
        assert response.status_code == 200
    assert calls["n"] == 3
    events = [json.loads(line) for line in response.text.splitlines() if line.strip()]
    assert events[0] == {"type": "summary_message", "message": "You explained your example clearly."}
    assert [event["type"] for event in events] == ["summary_message", "done"]
    assert events[-1]["response"]["interview"]["status"] == "finished"
    assert events[-1]["response"]["interview"]["summary"]["message"] == "You explained your example clearly."


def test_interview_answer_stream_reports_model_error_without_saving(
    client: TestClient, session_headers: dict[str, str], monkeypatch
) -> None:
    monkeypatch.setattr("app.interviews.first_question", lambda *_: "Tell me about a project you enjoyed.")

    def failing_stream(**_kwargs):
        raise ApiError(502, "interview_model_error", "The local interviewer could not complete this turn. Retry the same turn.")
        yield ("result", None)

    monkeypatch.setattr("app.interviews.stream_assess_answer", failing_stream)
    created = client.post("/api/v1/interviews", headers=session_headers, json={
        "role": "Data Analyst", "mode": "behavioral", "difficulty": "beginner", "questionCount": 3,
    })
    interview_id = created.json()["interviewId"]
    response = client.post(
        f"/api/v1/interviews/{interview_id}/answers/stream", headers=session_headers,
        json={"answer": "I built a dashboard.", "turnId": str(uuid4())},
    )
    assert response.status_code == 200
    events = [json.loads(line) for line in response.text.splitlines() if line.strip()]
    assert events == [{"type": "error", "error": {
        "code": "interview_model_error",
        "message": "The local interviewer could not complete this turn. Retry the same turn.",
    }}]
    assert client.get(f"/api/v1/interviews/{interview_id}", headers=session_headers).json()["turnCount"] == 0


def test_interview_next_question_parser_handles_whitespace_and_partial_json() -> None:
    from app.interview_ai import _extract_next_question, _extract_summary_message

    assert _extract_next_question('{"nextQuestion" : "How did it go?\\nNext", "feedback":') == "How did it go?\nNext"
    assert _extract_next_question('{"nextQuestion": "still streaming') is None
    assert _extract_next_question('{"nextQuestion": null, "feedback": {}}') is None
    assert _extract_summary_message('{"nextQuestion":null,"summary":{"message":"Nice work.","strengths":["Done"]') == "Nice work."
    assert _extract_summary_message('{"nextQuestion":null,"summary":{"message":"unfinished') is None
    assert _extract_summary_message('{"nextQuestion":null,"summary":null}') is None


def test_voice_service_reuses_loaded_models(monkeypatch) -> None:
    path = Path(__file__).resolve().parents[1] / "voice_service.py"
    spec = importlib.util.spec_from_file_location("nexpath_voice_service_test", path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    calls = {"whisper": 0, "piper": 0}

    class FakeSegment:
        text = " hello local transcript "

    class FakeWhisperModel:
        def __init__(self, *_args, **_kwargs):
            calls["whisper"] += 1

        def transcribe(self, *_args, **_kwargs):
            return [FakeSegment()], None

    class FakePiperVoice:
        @classmethod
        def load(cls, _path):
            calls["piper"] += 1
            return cls()

        def synthesize_wav(self, _text, wav_file):
            wav_file.setnchannels(1)
            wav_file.setsampwidth(2)
            wav_file.setframerate(22050)
            wav_file.writeframes(b"\x00\x00" * 12)

    fake_whisper = types.ModuleType("faster_whisper")
    fake_whisper.WhisperModel = FakeWhisperModel
    fake_piper = types.ModuleType("piper_tts")
    fake_piper.PiperVoice = FakePiperVoice
    monkeypatch.setitem(sys.modules, "faster_whisper", fake_whisper)
    monkeypatch.setitem(sys.modules, "piper_tts", fake_piper)
    module.runtime.clear()
    module.runtime["whisper_path"] = "fake-whisper"
    try:
        audio = UploadFile(
            file=io.BytesIO(b"RIFF-audio"), filename="answer.wav",
            headers=Headers({"content-type": "audio/wav"}),
        )
        assert module.transcribe(audio) == {"text": "hello local transcript", "modelId": module.WHISPER_NAME}
        audio = UploadFile(
            file=io.BytesIO(b"RIFF-audio"), filename="answer.wav",
            headers=Headers({"content-type": "audio/wav"}),
        )
        assert module.transcribe(audio)["text"] == "hello local transcript"
        first = module.synthesize(module.SpeechText(text="Hello."))
        second = module.synthesize(module.SpeechText(text="Again."))
        assert first.status_code == 200 and first.body.startswith(b"RIFF")
        assert second.status_code == 200 and second.body.startswith(b"RIFF")
        assert calls == {"whisper": 1, "piper": 1}
    finally:
        module.runtime.clear()


def test_voice_routes_require_local_voice_enabled(client: TestClient, session_headers: dict[str, str], monkeypatch) -> None:
    monkeypatch.setenv("NEXPATH_ENABLE_VOICE", "0")
    transcription = client.post("/api/v1/speech/transcribe", headers=session_headers,
                                files={"audio": ("answer.webm", b"audio", "audio/webm")})
    assert transcription.status_code == 503
    assert transcription.json()["error"]["code"] == "voice_disabled"
    speech = client.post("/api/v1/speech/synthesize", headers=session_headers, json={"text": "Hello."})
    assert speech.status_code == 503
