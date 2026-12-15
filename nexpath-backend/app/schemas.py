from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from enum import StrEnum
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, JsonValue, RootModel, field_validator, model_validator


MAX_STATE_BYTES = 100_000


class StateKey(StrEnum):
    PROFILE = "profile"
    RESUME = "resume"
    MATCH = "match"
    ACTIVITY = "activity"
    NOTIFS_READ = "notifsRead"
    SKILL_ROLE = "skillRole"
    ROADMAP_PREFS = "roadmapPrefs"
    ROADMAP_DONE = "roadmapDone"
    TASKS = "tasks"
    MENTOR_CHAT = "mentorChat"
    INTERVIEW = "interview"


class MentorContextKey(StrEnum):
    ROLE = "role"
    SKILLS = "skills"
    ROADMAP = "roadmap"
    RESUME = "resume"


class StudentProfile(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    name: Annotated[str, Field(min_length=1, max_length=200)]
    college: Annotated[str, Field(min_length=1, max_length=200)]
    degree: Annotated[str, Field(min_length=1, max_length=200)]
    branch: Annotated[str, Field(min_length=1, max_length=200)]
    year: Literal["1st year", "2nd year", "3rd year", "4th year", "Postgraduate"]
    gradYear: Annotated[str, Field(pattern=r"^\d{4}$", max_length=4)]
    interests: Annotated[str, Field(min_length=1, max_length=200)]
    role: Annotated[str, Field(min_length=1, max_length=200)]
    weeklyHours: float = Field(default=5, ge=0.5, le=80)
    targetDate: date | None = None
    targetWeeks: int | None = Field(default=None, ge=1, le=260)

    @field_validator("gradYear")
    @classmethod
    def graduation_year_is_plausible(cls, value: str) -> str:
        year = int(value)
        current_year = date.today().year
        if year < current_year - 1 or year > current_year + 8:
            raise ValueError(f"Enter a year between {current_year - 1} and {current_year + 8}.")
        return value

    @model_validator(mode="after")
    def horizon_is_valid(self) -> "StudentProfile":
        if self.targetDate is not None and self.targetDate < date.today():
            raise ValueError("targetDate must be today or later.")
        if self.targetDate is not None and self.targetDate > date.today() + timedelta(weeks=260):
            raise ValueError("targetDate must be within the next 260 weeks.")
        if self.targetDate is not None and self.targetWeeks is not None:
            raise ValueError("Choose either targetDate or targetWeeks, not both.")
        return self


class SkillEvidence(BaseModel):
    model_config = ConfigDict(extra="forbid")

    skillId: Annotated[str, Field(min_length=1, max_length=80)]
    name: Annotated[str, Field(min_length=1, max_length=120)]
    status: Literal["present", "missing", "uncertain"]
    confidence: float | None = Field(default=None, ge=0, le=1)
    evidence: Annotated[str, Field(max_length=500)] | None = None
    source: Literal["resume", "learner"] = "resume"


class ResumeAtsCheck(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: Annotated[str, Field(min_length=1, max_length=80)]
    label: Annotated[str, Field(min_length=1, max_length=120)]
    passed: bool
    points: int = Field(ge=0)
    maxPoints: int = Field(ge=1)
    detail: Annotated[str, Field(max_length=300)] | None = None


class ResumeAtsScore(BaseModel):
    model_config = ConfigDict(extra="forbid")

    score: int = Field(ge=0, le=100)
    checks: list[ResumeAtsCheck] = Field(default_factory=list, max_length=30)
    basis: Literal["resume_readiness_heuristics"] = "resume_readiness_heuristics"


class ResumeAnalysis(BaseModel):
    model_config = ConfigDict(extra="forbid")

    fileName: Annotated[str, Field(min_length=1, max_length=120)]
    analyzedAt: datetime
    skills: dict[Annotated[str, Field(min_length=1, max_length=80)], list[Annotated[str, Field(max_length=120)]]]
    evidence: list[SkillEvidence] = Field(default_factory=list, max_length=200)
    sections: dict[str, bool] = Field(default_factory=dict)
    contact: dict[str, bool] = Field(default_factory=dict)
    wordCount: int | None = Field(default=None, ge=0)
    ats: ResumeAtsScore | None = None
    catalogVersion: Annotated[str, Field(min_length=1, max_length=80)] = "2026.1"


class PrototypeSkillMatch(BaseModel):
    """Legacy phase-0 match shape accepted only to migrate previously saved sessions."""

    model_config = ConfigDict(extra="allow")

    score: int = Field(ge=0, le=100)
    role: Annotated[str, Field(min_length=1, max_length=160)]
    basis: Annotated[str, Field(max_length=80)] | None = None


class RoleSummary(BaseModel):
    model_config = ConfigDict(extra="forbid")

    roleId: Annotated[str, Field(min_length=1, max_length=80)]
    title: Annotated[str, Field(min_length=1, max_length=160)]
    domain: Annotated[str, Field(min_length=1, max_length=160)]
    aliases: list[Annotated[str, Field(min_length=1, max_length=120)]] = Field(default_factory=list)
    requiredSkills: list["CatalogSkill"]
    preferredSkills: list["CatalogSkill"]
    catalogVersion: Annotated[str, Field(min_length=1, max_length=80)]
    source: Annotated[str, Field(min_length=1, max_length=200)]


class CatalogSkill(BaseModel):
    model_config = ConfigDict(extra="forbid")

    skillId: Annotated[str, Field(min_length=1, max_length=80)]
    name: Annotated[str, Field(min_length=1, max_length=120)]
    category: Annotated[str, Field(min_length=1, max_length=80)]
    aliases: list[Annotated[str, Field(min_length=1, max_length=120)]] = Field(default_factory=list)
    prerequisites: list[Annotated[str, Field(min_length=1, max_length=80)]] = Field(default_factory=list)


class CatalogResponse(BaseModel):
    catalogVersion: str
    source: str
    roles: list[RoleSummary]
    skills: list[CatalogSkill]


class RoleResolutionMatch(BaseModel):
    roleId: str
    title: str


class RoleResolution(BaseModel):
    status: Literal["resolved", "ambiguous", "unmatched"]
    query: str
    role: RoleSummary | None = None
    matches: list[RoleResolutionMatch] = Field(default_factory=list)


class SkillMatchRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    roleId: Annotated[str, Field(min_length=1, max_length=80)]


class SkillGroupMatch(BaseModel):
    matched: list[SkillEvidence] = Field(default_factory=list)
    missing: list[SkillEvidence] = Field(default_factory=list)


class SkillMatch(BaseModel):
    model_config = ConfigDict(extra="forbid")

    roleId: str
    role: str
    score: int = Field(ge=0, le=100)
    required: SkillGroupMatch
    preferred: SkillGroupMatch
    basis: Literal["required_skill_coverage"] = "required_skill_coverage"
    catalogVersion: str
    evidenceFingerprint: Annotated[str, Field(pattern=r"^[a-f0-9]{64}$")]


class RoadmapResource(BaseModel):
    model_config = ConfigDict(extra="forbid")

    resourceId: Annotated[str, Field(min_length=1, max_length=100)]
    title: Annotated[str, Field(min_length=1, max_length=200)]
    kind: Literal["practice", "exercise", "checkpoint", "project"]


class RoadmapStep(BaseModel):
    model_config = ConfigDict(extra="forbid")

    stepId: Annotated[str, Field(min_length=1, max_length=80)]
    kind: Literal["objective", "exercise", "checkpoint", "project"]
    priority: Literal["required", "preferred", "prerequisite", "portfolio"]
    title: Annotated[str, Field(min_length=1, max_length=200)]
    objective: Annotated[str, Field(min_length=1, max_length=500)]
    skillIds: list[Annotated[str, Field(min_length=1, max_length=80)]] = Field(default_factory=list)
    effortMinMinutes: int = Field(ge=5, le=100_000)
    effortMaxMinutes: int = Field(ge=5, le=100_000)
    completionCriteria: Annotated[str, Field(min_length=1, max_length=500)]
    resourceIds: list[Annotated[str, Field(min_length=1, max_length=100)]] = Field(default_factory=list)
    resources: list[RoadmapResource] = Field(default_factory=list, max_length=10)
    completed: bool = False
    completedAt: datetime | None = None

    @model_validator(mode="after")
    def effort_range_is_valid(self) -> "RoadmapStep":
        if self.effortMaxMinutes < self.effortMinMinutes:
            raise ValueError("effortMaxMinutes must be greater than or equal to effortMinMinutes.")
        return self


class RoadmapPlan(BaseModel):
    model_config = ConfigDict(extra="forbid")

    planId: Annotated[str, Field(min_length=1, max_length=80)]
    roleId: Annotated[str, Field(min_length=1, max_length=80)]
    roleTitle: Annotated[str, Field(min_length=1, max_length=160)]
    version: int = Field(ge=1)
    status: Literal["draft", "accepted", "superseded"]
    weeklyHours: float = Field(gt=0, le=80)
    targetDate: date | None = None
    targetWeeks: int | None = Field(default=None, ge=1, le=260)
    availableWeeks: int | None = Field(default=None, ge=1, le=260)
    availableHours: float | None = Field(default=None, gt=0, le=20_800)
    evidenceKey: str | None = Field(default=None, max_length=2000)
    estimatedWeeks: int = Field(ge=1, le=520)
    totalEffortMinMinutes: int = Field(ge=0, le=1_000_000)
    totalEffortMaxMinutes: int = Field(ge=0, le=1_000_000)
    fitStatus: Literal["fits", "exceeds_horizon", "no_horizon"]
    fitMessage: Annotated[str, Field(min_length=1, max_length=500)]
    catalogVersion: Annotated[str, Field(min_length=1, max_length=80)]
    generationMode: Literal["deterministic", "local_model"] = "deterministic"
    modelId: str | None = None
    generatedAt: datetime
    steps: list[RoadmapStep] = Field(min_length=1, max_length=200)

    @model_validator(mode="after")
    def target_date_is_not_in_the_past(self) -> "RoadmapPlan":
        if self.targetDate is not None and self.targetDate < date.today():
            raise ValueError("targetDate must be today or later.")
        if self.targetDate is not None and self.targetDate > date.today() + timedelta(weeks=260):
            raise ValueError("targetDate must be within the next 260 weeks.")
        if self.targetDate is not None and self.targetWeeks is not None:
            raise ValueError("Choose either targetDate or targetWeeks, not both.")
        if self.totalEffortMaxMinutes < self.totalEffortMinMinutes:
            raise ValueError("totalEffortMaxMinutes must be greater than or equal to totalEffortMinMinutes.")
        return self


class RoadmapPreferences(BaseModel):
    """Learner-selected roadmap role and timeline, independent of the full profile."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    roleId: Annotated[str | None, Field(min_length=1, max_length=80)] = None
    weeklyHours: float | None = Field(default=None, ge=0.5, le=80)
    targetWeeks: int | None = Field(default=None, ge=1, le=260)
    targetDate: date | None = None

    @model_validator(mode="after")
    def horizon_is_valid(self) -> "RoadmapPreferences":
        if self.targetDate is not None and self.targetDate < date.today():
            raise ValueError("targetDate must be today or later.")
        if self.targetDate is not None and self.targetDate > date.today() + timedelta(weeks=260):
            raise ValueError("targetDate must be within the next 260 weeks.")
        if self.targetDate is not None and self.targetWeeks is not None:
            raise ValueError("Choose either targetDate or targetWeeks, not both.")
        return self


class RoadmapGenerateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    roleId: Annotated[str, Field(min_length=1, max_length=80)]


class RoadmapStepEditRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: Annotated[str | None, Field(min_length=1, max_length=200)] = None
    objective: Annotated[str | None, Field(min_length=1, max_length=500)] = None
    effortMinMinutes: int | None = Field(default=None, ge=5, le=100_000)
    effortMaxMinutes: int | None = Field(default=None, ge=5, le=100_000)
    completionCriteria: Annotated[str | None, Field(min_length=1, max_length=500)] = None


class RoadmapCompletionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    completed: bool


class CalendarTask(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: Annotated[str, Field(min_length=1, max_length=80)]
    title: Annotated[str, Field(min_length=1, max_length=100)]
    date: date
    time: Annotated[str, Field(pattern=r"^(|(?:[01]\d|2[0-3]):[0-5]\d)$", max_length=5)] = ""
    cat: Literal["Study", "Project", "Interview prep", "Applications", "Other"] = "Study"
    notes: Annotated[str, Field(max_length=200)] = ""
    done: bool = False
    roadmapKey: Annotated[str, Field(max_length=200)] = ""
    roadmapPlanId: UUID | None = None


class MentorMessage(BaseModel):
    model_config = ConfigDict(extra="forbid")

    role: Literal["user", "assistant"]
    content: Annotated[str, Field(min_length=1, max_length=2_000)]
    createdAt: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    contextKeys: list[MentorContextKey] = Field(default_factory=list, max_length=4)
    modelId: Annotated[str, Field(max_length=160)] | None = None
    promptVersion: Annotated[str, Field(max_length=80)] | None = None
    schemaVersion: Annotated[str, Field(max_length=80)] | None = None


class MentorRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    message: Annotated[str, Field(min_length=1, max_length=1_500)]
    contextKeys: list[MentorContextKey] = Field(
        default_factory=lambda: list(MentorContextKey), max_length=4
    )

    @model_validator(mode="after")
    def context_keys_are_unique(self) -> "MentorRequest":
        if len(self.contextKeys) != len(set(self.contextKeys)):
            raise ValueError("contextKeys must not contain duplicates.")
        return self


class MentorResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    answer: Annotated[str, Field(min_length=1, max_length=2_000)]
    modelId: Annotated[str, Field(min_length=1, max_length=160)]
    promptVersion: Annotated[str, Field(min_length=1, max_length=80)]
    schemaVersion: Annotated[str, Field(min_length=1, max_length=80)]
    contextKeys: list[MentorContextKey] = Field(max_length=4)
    conversation: list[MentorMessage] = Field(max_length=20)


class MentorStatus(BaseModel):
    model_config = ConfigDict(extra="forbid")

    provider: Literal["ollama"]
    status: Literal["disabled", "ready", "model_missing", "unavailable"]
    enabled: bool
    available: bool
    modelId: Annotated[str | None, Field(max_length=160)] = None
    message: Annotated[str, Field(min_length=1, max_length=300)]


class InterviewCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    role: Annotated[str, Field(min_length=2, max_length=200)]
    mode: Literal["technical", "behavioral", "mixed"] = "mixed"
    difficulty: Literal["beginner", "intermediate", "advanced"] = "beginner"
    questionCount: int = Field(default=5, ge=3, le=7)


class InterviewAnswerRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    answer: Annotated[str, Field(min_length=1, max_length=4_000, str_strip_whitespace=True)]
    turnId: UUID


class InterviewDimension(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: Literal["Relevance", "Structure", "Specificity", "Communication"]
    level: Literal["strong", "developing", "needs_practice"]
    explanation: Annotated[str, Field(min_length=1, max_length=300)]


class InterviewFeedback(BaseModel):
    model_config = ConfigDict(extra="forbid")

    strengths: list[Annotated[str, Field(min_length=1, max_length=500)]] = Field(max_length=5)
    improvements: list[Annotated[str, Field(min_length=1, max_length=500)]] = Field(max_length=5)
    evidence: list[Annotated[str, Field(min_length=1, max_length=500)]] = Field(max_length=5)
    dimensions: list[InterviewDimension] = Field(min_length=4, max_length=4)
    practiceSteps: list[Annotated[str, Field(min_length=1, max_length=300)]] = Field(min_length=1, max_length=3)
    rubricVersion: Annotated[str, Field(min_length=1, max_length=80)]


class InterviewSummary(BaseModel):
    model_config = ConfigDict(extra="forbid")

    strengths: list[Annotated[str, Field(min_length=1, max_length=500)]] = Field(max_length=5)
    areasToImprove: list[Annotated[str, Field(min_length=1, max_length=500)]] = Field(max_length=5)
    nextSteps: list[Annotated[str, Field(min_length=1, max_length=300)]] = Field(min_length=1, max_length=3)
    message: Annotated[str, Field(min_length=1, max_length=500)]


class InterviewSession(BaseModel):
    model_config = ConfigDict(extra="forbid")

    interviewId: UUID
    role: Annotated[str, Field(min_length=1, max_length=200)]
    mode: Literal["technical", "behavioral", "mixed"]
    difficulty: Literal["beginner", "intermediate", "advanced"]
    questionCount: int = Field(ge=3, le=7)
    turnCount: int = Field(ge=0, le=7)
    status: Literal["active", "finished"]
    turns: list[dict[str, JsonValue]] = Field(default_factory=list, max_length=30)
    summary: InterviewSummary | None = None
    rubricVersion: Annotated[str, Field(min_length=1, max_length=80)]


class InterviewAnswerResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    interview: InterviewSession
    feedback: InterviewFeedback
    nextQuestion: Annotated[str, Field(min_length=1, max_length=500)] | None = None


class InterviewStatus(BaseModel):
    enabled: bool
    available: bool
    modelId: Annotated[str, Field(max_length=160)] | None = None
    status: Literal["disabled", "ready", "model_missing", "unavailable"]
    message: Annotated[str, Field(min_length=1, max_length=300)]
    voiceAvailable: bool = False
    sttModel: Annotated[str, Field(max_length=100)] | None = None
    ttsModel: Annotated[str, Field(max_length=100)] | None = None


class SpeechTranscription(BaseModel):
    text: Annotated[str, Field(min_length=1, max_length=4_000)]
    modelId: Annotated[str, Field(max_length=100)]


class SpeechText(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    text: Annotated[str, Field(min_length=1, max_length=2_000)]


class SessionCreateResponse(BaseModel):
    token: str = Field(description="Opaque bearer token. Store locally for persistence; never log it.")
    sessionId: UUID


class AuthRegisterRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: Annotated[str, Field(min_length=1, max_length=200)]
    email: Annotated[str, Field(min_length=3, max_length=320)]
    password: Annotated[str, Field(min_length=8, max_length=128)]


class AuthLoginRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    email: Annotated[str, Field(min_length=3, max_length=320)]
    password: Annotated[str, Field(min_length=1, max_length=128)]


class AuthUser(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: UUID
    email: str
    name: str


class AuthResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    token: str
    sessionId: UUID
    user: AuthUser


class AuthMeResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    user: AuthUser | None = None


class StateValueRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    value: JsonValue

    @model_validator(mode="after")
    def limit_serialized_size(self) -> "StateValueRequest":
        import json

        size = len(json.dumps(self.value, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))
        if size > MAX_STATE_BYTES:
            raise ValueError(f"State value must be at most {MAX_STATE_BYTES} bytes.")
        return self


class StatePutResponse(BaseModel):
    ok: Literal[True] = True
    key: StateKey


class StateSnapshot(RootModel[dict[str, JsonValue]]):
    """All saved state keys for one authenticated browser session."""


class StateDeleteResponse(BaseModel):
    ok: Literal[True] = True


class ApiErrorBody(BaseModel):
    code: str
    message: str
    details: list[dict[str, str]] | None = None


class ApiErrorResponse(BaseModel):
    error: ApiErrorBody
