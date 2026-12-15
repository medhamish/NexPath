"""Deterministic, constraint-checked roadmap generation with a model-ready boundary."""

from __future__ import annotations

import math
import os
from datetime import date, datetime, timezone
from typing import Any
from uuid import UUID

from app.catalog import CATALOG_VERSION, ROLES, SKILLS
from app.errors import ApiError
from app.roadmap_model import draft_step_text


RESOURCE_CATALOG = {
    "nexpath:skill-objective": {"resourceId": "nexpath:skill-objective", "title": "Guided skill objective", "kind": "practice"},
    "nexpath:guided-exercise": {"resourceId": "nexpath:guided-exercise", "title": "Hands-on skill exercise", "kind": "exercise"},
    "nexpath:knowledge-check": {"resourceId": "nexpath:knowledge-check", "title": "Learning checkpoint", "kind": "checkpoint"},
    "nexpath:portfolio-brief": {"resourceId": "nexpath:portfolio-brief", "title": "Portfolio project brief", "kind": "project"},
}

_PROJECTS = {
    "full-stack-developer": "Build a task tracker with a React interface, authenticated API, and persistent database.",
    "frontend-developer": "Build an accessible, responsive React application with reusable components and API-backed state.",
    "backend-developer": "Build and document a REST API with PostgreSQL persistence, validation, and automated checks.",
    "data-analyst": "Choose a public dataset, clean it, analyze it, and present the findings in a clear dashboard.",
    "data-scientist": "Train and evaluate a baseline model on a public dataset and document the method and limitations.",
    "devops-cloud-engineer": "Containerize a sample service, automate its checks, and document a repeatable deployment.",
}


def _hours_per_week(profile: dict[str, Any]) -> float:
    try:
        hours = float(profile.get("weeklyHours", 5))
    except (TypeError, ValueError):
        hours = 5
    return min(80, max(0.5, hours))


def _date_value(value: Any) -> date | None:
    if value in (None, ""):
        return None
    if isinstance(value, date):
        return value
    try:
        return date.fromisoformat(str(value))
    except ValueError:
        return None


def _evidence_key(resume: dict[str, Any]) -> str | None:
    if not resume:
        return None
    present = sorted(
        str(row.get("skillId"))
        for row in resume.get("evidence", [])
        if isinstance(row, dict) and row.get("status") == "present" and row.get("skillId")
    )
    return f"{resume.get('analyzedAt', '')}:{','.join(present)}"


def build_roadmap(
    *,
    role_id: str,
    profile: dict[str, Any],
    state: dict[str, Any],
    version: int,
    plan_id: UUID,
    completed_step_ids: set[str] | None = None,
    completed_at_by_step: dict[str, str | None] | None = None,
) -> dict[str, Any]:
    role = ROLES.get(role_id)
    if role is None:
        raise ApiError(422, "unknown_role", "Choose a role from the NexPath catalog.")

    completed_step_ids = completed_step_ids or set()
    completed_at_by_step = completed_at_by_step or {}
    weekly_hours = _hours_per_week(profile)
    target_date = _date_value(profile.get("targetDate"))
    target_weeks = profile.get("targetWeeks")
    if target_date is not None and target_weeks is not None:
        raise ApiError(422, "invalid_timeline", "Choose either a target date or a target number of weeks, not both.")
    if target_date is not None and target_date < date.today():
        raise ApiError(422, "invalid_timeline", "The target date must be today or later.")
    if target_weeks is not None:
        target_weeks = int(target_weeks)
        if not 1 <= target_weeks <= 260:
            raise ApiError(422, "invalid_timeline", "The target horizon must be between 1 and 260 weeks.")

    resume = state.get("resume") or {}
    evidence_key = _evidence_key(resume)
    present = {
        row.get("skillId") for row in resume.get("evidence", [])
        if row.get("status") == "present" and row.get("skillId") in SKILLS
    }
    role_skills = role["requiredSkills"] + role["preferredSkills"]
    definitions = {skill["skillId"]: skill for skill in role_skills}
    priority_by_skill = {
        skill["skillId"]: "required" for skill in role["requiredSkills"] if skill["skillId"] not in present
    }
    priority_by_skill.update({
        skill["skillId"]: "preferred" for skill in role["preferredSkills"]
        if skill["skillId"] not in present and skill["skillId"] not in priority_by_skill
    })

    ordered: list[str] = []
    visited: set[str] = set()
    visiting: set[str] = set()

    def include(skill_id: str) -> None:
        if skill_id in present or skill_id in visited:
            return
        if skill_id in visiting:
            raise ApiError(500, "catalog_cycle", "A skill prerequisite cycle was found in the role catalog.")
        visiting.add(skill_id)
        definition = definitions.get(skill_id) or SKILLS.get(skill_id)
        if definition is None:
            raise ApiError(500, "invalid_catalog", "A role references an unknown skill.")
        for prerequisite in definition.get("prerequisites", []):
            if prerequisite not in present:
                if prerequisite not in priority_by_skill:
                    priority_by_skill[prerequisite] = "prerequisite"
                include(prerequisite)
        visiting.remove(skill_id)
        visited.add(skill_id)
        ordered.append(skill_id)

    for skill in role_skills:
        include(skill["skillId"])

    steps: list[dict[str, Any]] = []
    for index, skill_id in enumerate(ordered, start=1):
        skill = SKILLS[skill_id]
        priority = priority_by_skill.get(skill_id, "prerequisite")
        steps.extend([
            {
                "stepId": f"learn:{skill_id}", "kind": "objective", "priority": priority,
                "title": f"Learn {skill['name']}",
                "objective": f"Understand the core concepts and vocabulary of {skill['name']}.",
                "skillIds": [skill_id], "effortMinMinutes": 90, "effortMaxMinutes": 180,
                "completionCriteria": f"Explain the fundamentals of {skill['name']} and identify when to use it.",
                "resourceIds": ["nexpath:skill-objective"],
                "completed": f"learn:{skill_id}" in completed_step_ids, "completedAt": completed_at_by_step.get(f"learn:{skill_id}"),
            },
            {
                "stepId": f"practice:{skill_id}", "kind": "exercise", "priority": priority,
                "title": f"Practice {skill['name']}",
                "objective": f"Apply {skill['name']} in a small, reviewable exercise.",
                "skillIds": [skill_id], "effortMinMinutes": 120, "effortMaxMinutes": 240,
                "completionCriteria": f"Complete a small working example using {skill['name']} and note what you learned.",
                "resourceIds": ["nexpath:guided-exercise"],
                "completed": f"practice:{skill_id}" in completed_step_ids, "completedAt": completed_at_by_step.get(f"practice:{skill_id}"),
            },
        ])
        if index % 3 == 0:
            step_id = f"checkpoint:{index // 3}"
            group = ordered[index - 3:index]
            names = ", ".join(SKILLS[item]["name"] for item in group)
            steps.append({
                "stepId": step_id, "kind": "checkpoint", "priority": "required",
                "title": f"Checkpoint: {names}",
                "objective": "Check understanding before moving on to the next skill group.",
                "skillIds": group, "effortMinMinutes": 30, "effortMaxMinutes": 60,
                "completionCriteria": "Review the exercises and explain how these skills fit together.",
                "resourceIds": ["nexpath:knowledge-check"],
                "completed": step_id in completed_step_ids, "completedAt": completed_at_by_step.get(step_id),
            })

    project_id = f"portfolio:{role_id}"
    steps.append({
        "stepId": project_id, "kind": "project", "priority": "portfolio",
        "title": "Build a portfolio project",
        "objective": _PROJECTS.get(role_id, "Build a small project that demonstrates the skills in this plan."),
        "skillIds": [skill["skillId"] for skill in role["requiredSkills"][:5]],
        "effortMinMinutes": 360, "effortMaxMinutes": 600,
        "completionCriteria": "Publish a working project with a clear README, setup instructions, and a short reflection.",
        "resourceIds": ["nexpath:portfolio-brief"],
        "completed": project_id in completed_step_ids, "completedAt": completed_at_by_step.get(project_id),
    })

    drafted = draft_step_text(steps)
    generation_mode = "deterministic"
    model_id = None
    if drafted is not None:
        for step, text in zip(steps, drafted, strict=True):
            step.update(text)
        generation_mode = "local_model"
        model_id = os.getenv("NEXPATH_MODEL", "qwen3:4b-instruct-2507-q4_K_M")

    for step in steps:
        step["resources"] = [RESOURCE_CATALOG[resource_id] for resource_id in step["resourceIds"]]

    total_min = sum(step["effortMinMinutes"] for step in steps)
    total_max = sum(step["effortMaxMinutes"] for step in steps)
    estimated_weeks = max(1, math.ceil(total_max / (weekly_hours * 60)))
    available_weeks: int | None = None
    available_hours: float | None = None
    if target_weeks is not None:
        available_weeks = target_weeks
        available_hours = weekly_hours * target_weeks
    elif target_date is not None:
        days_remaining = max(1, (target_date - date.today()).days)
        available_weeks = min(260, max(1, math.ceil(days_remaining / 7)))
        available_hours = weekly_hours * days_remaining / 7

    if available_hours is None:
        fit_status = "no_horizon"
        fit_message = f"Estimated effort is {estimated_weeks} weeks at {weekly_hours:g} study hours per week. Set a target horizon to check fit."
    elif total_max <= available_hours * 60:
        fit_status = "fits"
        fit_message = f"The estimated effort fits within your {available_weeks}-week target at {weekly_hours:g} hours per week."
    else:
        fit_status = "exceeds_horizon"
        fit_message = f"This plan is estimated at {estimated_weeks} weeks, longer than your {available_weeks}-week target. Add study hours, extend the horizon, or reduce the scope."

    return {
        "planId": str(plan_id), "roleId": role_id, "roleTitle": role["title"], "version": version,
        "status": "draft", "weeklyHours": weekly_hours, "targetDate": target_date.isoformat() if target_date else None,
        "targetWeeks": target_weeks, "availableWeeks": available_weeks, "availableHours": available_hours,
        "evidenceKey": evidence_key,
        "estimatedWeeks": estimated_weeks, "totalEffortMinMinutes": total_min,
        "totalEffortMaxMinutes": total_max, "fitStatus": fit_status, "fitMessage": fit_message,
        "catalogVersion": CATALOG_VERSION, "generationMode": generation_mode, "modelId": model_id,
        "generatedAt": datetime.now(timezone.utc).isoformat(), "steps": steps,
    }
