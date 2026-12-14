"""Server-owned mock interview lifecycle and turn validation."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.errors import ApiError
from app.interview_ai import RUBRIC_VERSION, assess_answer, first_question
from app.models import InterviewRecord
from app.schemas import (
    InterviewAnswerRequest, InterviewAnswerResponse, InterviewCreateRequest,
    InterviewSession, InterviewSummary,
)


def _view(row: InterviewRecord) -> InterviewSession:
    return InterviewSession(
        interviewId=row.id, role=row.role, mode=row.mode, difficulty=row.difficulty,
        questionCount=row.question_count, turnCount=row.turn_count, status=row.status,
        turns=row.turns, summary=row.summary, rubricVersion=row.rubric_version,
    )


def _owned(db: Session, session_id: UUID, interview_id: UUID, *, lock: bool = False) -> InterviewRecord:
    query = select(InterviewRecord).where(
        InterviewRecord.id == interview_id, InterviewRecord.session_id == session_id
    )
    if lock:
        query = query.with_for_update()
    row = db.scalar(query)
    if row is None:
        raise ApiError(404, "interview_not_found", "Interview session not found.")
    return row


def create_interview(db: Session, session_id: UUID, payload: InterviewCreateRequest) -> InterviewSession:
    question = first_question(payload.role, payload.mode, payload.difficulty)
    row = InterviewRecord(
        id=uuid4(), session_id=session_id, role=payload.role, mode=payload.mode,
        difficulty=payload.difficulty, question_count=payload.questionCount, turn_count=0,
        status="active", rubric_version=RUBRIC_VERSION,
        turns=[{"kind": "question", "number": 1, "content": question}],
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return _view(row)


def list_interviews(db: Session, session_id: UUID) -> list[InterviewSession]:
    rows = db.scalars(
        select(InterviewRecord).where(InterviewRecord.session_id == session_id)
        .order_by(InterviewRecord.created_at.desc()).limit(20)
    ).all()
    return [_view(row) for row in rows]


def get_interview(db: Session, session_id: UUID, interview_id: UUID) -> InterviewSession:
    return _view(_owned(db, session_id, interview_id))


def submit_answer(
    db: Session, session_id: UUID, interview_id: UUID, payload: InterviewAnswerRequest
) -> InterviewAnswerResponse:
    row = _owned(db, session_id, interview_id, lock=True)
    if row.last_turn_id == payload.turnId and row.last_response:
        return InterviewAnswerResponse.model_validate(row.last_response)
    if row.status != "active":
        raise ApiError(409, "interview_finished", "This interview is finished. Start a new session to continue practicing.")
    if row.turn_count >= row.question_count:
        raise ApiError(409, "interview_turn_limit", "This interview already has all requested answers.")
    question_number = row.turn_count + 1
    question = next((
        str(turn["content"]) for turn in reversed(row.turns)
        if turn.get("kind") == "question" and turn.get("number") == question_number
    ), None)
    if not question:
        raise ApiError(409, "interview_state_invalid", "The active question is unavailable. Reload this interview.")
    prior_feedback = [
        str(turn.get("content", "")) for turn in row.turns if turn.get("kind") == "feedback"
    ]
    feedback, next_question, summary = assess_answer(
        role=row.role, mode=row.mode, difficulty=row.difficulty,
        question_number=question_number, question_count=row.question_count,
        question=question, answer=payload.answer, prior_feedback=prior_feedback,
    )
    row.turns = [
        *row.turns,
        {"kind": "answer", "number": question_number, "content": payload.answer},
        {"kind": "feedback", "number": question_number,
         "content": feedback.model_dump(mode="json"), "rubricVersion": row.rubric_version},
    ]
    row.turn_count = question_number
    row.updated_at = datetime.now(timezone.utc)
    if summary is not None:
        try:
            row.summary = InterviewSummary.model_validate(summary).model_dump(mode="json")
        except Exception as exc:
            db.rollback()
            raise ApiError(502, "invalid_interview_summary", "The interviewer returned an invalid final summary. Retry.") from exc
        row.status = "finished"
    elif next_question:
        row.turns = [*row.turns, {"kind": "question", "number": question_number + 1, "content": next_question}]
    view = _view(row)
    response = InterviewAnswerResponse(interview=view, feedback=feedback, nextQuestion=next_question)
    row.last_turn_id = payload.turnId
    row.last_response = response.model_dump(mode="json")
    db.commit()
    return response


def delete_interview(db: Session, session_id: UUID, interview_id: UUID) -> None:
    row = _owned(db, session_id, interview_id)
    db.delete(row)
    db.commit()


def delete_all_interviews(db: Session, session_id: UUID) -> None:
    db.execute(delete(InterviewRecord).where(InterviewRecord.session_id == session_id))
    db.commit()


def exported_interviews(db: Session, session_id: UUID) -> list[dict[str, Any]]:
    rows = db.scalars(
        select(InterviewRecord).where(InterviewRecord.session_id == session_id)
        .order_by(InterviewRecord.created_at.desc())
    ).all()
    return [_view(row).model_dump(mode="json") for row in rows]
