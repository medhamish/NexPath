from datetime import date, timedelta

from fastapi.testclient import TestClient


def test_profile_timeline_is_optional_but_validated(client: TestClient, session_headers: dict[str, str]) -> None:
    base = {
        "name": "Asha", "college": "Example University", "degree": "B.Tech", "branch": "CSE",
        "year": "3rd year", "gradYear": "2027", "interests": "Data", "role": "Data Scientist",
    }
    for extra in ({"weeklyHours": 0.25}, {"targetWeeks": 261},
                  {"targetDate": (date.today() - timedelta(days=1)).isoformat()},
                  {"targetDate": (date.today() + timedelta(days=7)).isoformat(), "targetWeeks": 2}):
        response = client.put("/api/v1/state/profile", headers=session_headers, json={"value": {**base, **extra}})
        assert response.status_code == 422

    saved = client.put("/api/v1/state/profile", headers=session_headers, json={
        "value": {**base, "weeklyHours": 8, "targetWeeks": 12},
    })
    assert saved.status_code == 200
    assert client.get("/api/v1/state", headers=session_headers).json()["profile"]["targetWeeks"] == 12


def test_roadmap_versions_acceptance_and_progress_survive_replanning(
    client: TestClient, session_headers: dict[str, str]
) -> None:
    headers = session_headers
    role = "data-scientist"
    generated = client.post("/api/v1/roadmaps/generate", headers=headers, json={"roleId": role})
    assert generated.status_code == 200, generated.text
    draft = generated.json()
    assert draft["version"] == 1 and draft["status"] == "draft"
    assert draft["generationMode"] == "deterministic"
    assert draft["fitStatus"] == "no_horizon"
    assert all(not value.startswith("http") for step in draft["steps"] for value in step["resourceIds"])
    assert all({resource["resourceId"] for resource in step["resources"]} == set(step["resourceIds"])
               for step in draft["steps"])

    step = draft["steps"][0]
    edited = client.patch(
        f"/api/v1/roadmaps/{draft['planId']}/steps/{step['stepId']}",
        headers=headers, json={"effortMinMinutes": 30, "effortMaxMinutes": 60},
    )
    assert edited.status_code == 200, edited.text
    assert edited.json()["totalEffortMaxMinutes"] < draft["totalEffortMaxMinutes"]

    accepted = client.post(f"/api/v1/roadmaps/{draft['planId']}/accept", headers=headers)
    assert accepted.status_code == 200 and accepted.json()["status"] == "accepted"
    linked_task = client.put("/api/v1/state/tasks", headers=headers, json={"value": [{
        "id": "study-one", "title": "Practice the selected step", "date": date.today().isoformat(),
        "time": "", "cat": "Study", "notes": "", "done": False,
        "roadmapKey": f"{role}|{step['stepId']}", "roadmapPlanId": draft["planId"],
    }]})
    assert linked_task.status_code == 200, linked_task.text
    completed = client.put(
        f"/api/v1/roadmaps/{draft['planId']}/steps/{step['stepId']}/completion",
        headers=headers, json={"completed": True},
    )
    assert completed.status_code == 200
    assert next(item for item in completed.json()["steps"] if item["stepId"] == step["stepId"])["completed"]

    next_version = client.post("/api/v1/roadmaps/generate", headers=headers, json={"roleId": role}).json()
    assert next_version["version"] == 2
    preserved = next(item for item in next_version["steps"] if item["stepId"] == step["stepId"])
    assert preserved["completed"] and preserved["completedAt"]
    bad_link = client.put("/api/v1/state/tasks", headers=headers, json={"value": [{
        "id": "study-two", "title": "Invalid roadmap reference", "date": date.today().isoformat(),
        "time": "", "cat": "Study", "notes": "", "done": False,
        "roadmapKey": f"{role}|missing-step", "roadmapPlanId": draft["planId"],
    }]})
    assert bad_link.status_code == 422
    history = client.get(f"/api/v1/roadmaps/history?roleId={role}", headers=headers)
    assert [item["version"] for item in history.json()] == [2, 1]


def test_roadmap_fit_and_invalid_lifecycle_transitions(client: TestClient, session_headers: dict[str, str]) -> None:
    headers = session_headers
    profile = {
        "name": "Asha", "college": "Example University", "degree": "B.Tech", "branch": "CSE",
        "year": "3rd year", "gradYear": "2027", "interests": "Data", "role": "Data Analyst",
        "weeklyHours": 5, "targetWeeks": 1,
    }
    assert client.put("/api/v1/state/profile", headers=headers, json={"value": profile}).status_code == 200
    draft = client.post("/api/v1/roadmaps/generate", headers=headers, json={"roleId": "data-analyst"}).json()
    assert draft["fitStatus"] == "exceeds_horizon"
    step = draft["steps"][0]
    invalid = client.patch(
        f"/api/v1/roadmaps/{draft['planId']}/steps/{step['stepId']}",
        headers=headers, json={"effortMinMinutes": 200, "effortMaxMinutes": 100},
    )
    assert invalid.status_code == 422
    blocked = client.put(
        f"/api/v1/roadmaps/{draft['planId']}/steps/{step['stepId']}/completion",
        headers=headers, json={"completed": True},
    )
    assert blocked.status_code == 409
    assert client.get("/api/v1/roadmaps/current?roleId=data-analyst", headers=headers).json()["planId"] == draft["planId"]


def test_roadmap_preferences_override_profile_timeline_across_roles(
    client: TestClient, session_headers: dict[str, str]
) -> None:
    headers = session_headers
    profile = {
        "name": "Asha", "college": "Example University", "degree": "B.Tech", "branch": "CSE",
        "year": "3rd year", "gradYear": "2027", "interests": "Data", "role": "Data Analyst",
        "weeklyHours": 5, "targetWeeks": 1,
    }
    assert client.put("/api/v1/state/profile", headers=headers, json={"value": profile}).status_code == 200
    baseline = client.post("/api/v1/roadmaps/generate", headers=headers, json={"roleId": "data-analyst"})
    assert baseline.status_code == 200, baseline.text
    assert baseline.json()["fitStatus"] == "exceeds_horizon"

    prefs = {"roleId": "data-analyst", "weeklyHours": 10, "targetWeeks": 20}
    saved = client.put("/api/v1/state/roadmapPrefs", headers=headers, json={"value": prefs})
    assert saved.status_code == 200, saved.text
    assert client.get("/api/v1/state", headers=headers).json()["roadmapPrefs"] == prefs

    analyst = client.post("/api/v1/roadmaps/generate", headers=headers, json={"roleId": "data-analyst"})
    assert analyst.status_code == 200, analyst.text
    analyst_plan = analyst.json()
    assert analyst_plan["version"] == 2
    assert analyst_plan["weeklyHours"] == 10
    assert analyst_plan["targetWeeks"] == 20
    assert analyst_plan["targetDate"] is None
    assert analyst_plan["availableWeeks"] == 20
    assert analyst_plan["fitStatus"] == "fits"

    engineer = client.post("/api/v1/roadmaps/generate", headers=headers, json={"roleId": "backend-developer"})
    assert engineer.status_code == 200, engineer.text
    engineer_plan = engineer.json()
    assert engineer_plan["roleId"] == "backend-developer"
    assert engineer_plan["weeklyHours"] == 10 and engineer_plan["targetWeeks"] == 20
    assert client.get("/api/v1/roadmaps/current?roleId=data-analyst", headers=headers).json()["planId"] == analyst_plan["planId"]
    assert client.get("/api/v1/roadmaps/current?roleId=backend-developer", headers=headers).json()["planId"] == engineer_plan["planId"]

    no_deadline = {"roleId": "data-analyst", "weeklyHours": 12, "targetWeeks": None}
    assert client.put("/api/v1/state/roadmapPrefs", headers=headers, json={"value": no_deadline}).status_code == 200
    stored = client.get("/api/v1/state", headers=headers).json()["roadmapPrefs"]
    assert "targetWeeks" in stored and stored["targetWeeks"] is None
    open_plan = client.post("/api/v1/roadmaps/generate", headers=headers, json={"roleId": "data-analyst"}).json()
    assert open_plan["weeklyHours"] == 12
    assert open_plan["targetWeeks"] is None and open_plan["targetDate"] is None
    assert open_plan["fitStatus"] == "no_horizon"

    target_date = (date.today() + timedelta(days=30)).isoformat()
    dated_prefs = {"roleId": "data-analyst", "weeklyHours": 10, "targetDate": target_date}
    assert client.put("/api/v1/state/roadmapPrefs", headers=headers, json={"value": dated_prefs}).status_code == 200
    dated_plan = client.post("/api/v1/roadmaps/generate", headers=headers, json={"roleId": "data-analyst"}).json()
    assert dated_plan["weeklyHours"] == 10
    assert dated_plan["targetDate"] == target_date and dated_plan["targetWeeks"] is None
    assert dated_plan["fitStatus"] == "exceeds_horizon"

    unknown_role = client.put("/api/v1/state/roadmapPrefs", headers=headers, json={
        "value": {"roleId": "made-up-role", "weeklyHours": 5}
    })
    assert unknown_role.status_code == 422
    assert unknown_role.json()["error"]["code"] == "invalid_state"
    invalid_timeline = client.put("/api/v1/state/roadmapPrefs", headers=headers, json={
        "value": {"roleId": "data-analyst", "targetWeeks": 0}
    })
    assert invalid_timeline.status_code == 422


def test_roadmap_routes_require_a_session(client: TestClient) -> None:
    assert client.post("/api/v1/roadmaps/generate", json={"roleId": "data-analyst"}).status_code == 401


def test_short_moderate_and_long_timeline_scenarios() -> None:
    from uuid import uuid4

    from app.roadmap_service import build_roadmap

    scenarios = [(1, 2, "exceeds_horizon"), (10, 20, "fits"), (20, 26, "fits")]
    for hours, weeks, expected in scenarios:
        plan = build_roadmap(role_id="data-analyst", profile={"weeklyHours": hours, "targetWeeks": weeks},
                             state={}, version=1, plan_id=uuid4())
        assert plan["fitStatus"] == expected
        assert plan["totalEffortMaxMinutes"] == sum(step["effortMaxMinutes"] for step in plan["steps"])


def test_prerequisite_steps_precede_dependent_skill_steps() -> None:
    from uuid import uuid4

    from app.roadmap_service import build_roadmap

    plan = build_roadmap(role_id="data-analyst", profile={}, state={}, version=1, plan_id=uuid4())
    step_positions = {step["stepId"]: index for index, step in enumerate(plan["steps"])}
    assert step_positions["learn:python"] < step_positions["learn:pandas"]
    assert step_positions["practice:python"] < step_positions["learn:pandas"]


def test_long_plans_skip_optional_model_rewrite(monkeypatch) -> None:
    from app.roadmap_model import draft_step_text

    def unexpected_provider():
        raise AssertionError("Long plans should not call the local model")

    monkeypatch.setattr("app.roadmap_model.get_model_provider", unexpected_provider)
    steps = [{
        "stepId": f"learn:skill-{index}", "title": "Learn", "objective": "Objective.",
        "completionCriteria": "Criteria.", "skillIds": ["python"],
    } for index in range(7)]
    assert draft_step_text(steps) is None


def test_unavailable_local_model_uses_deterministic_fallback(monkeypatch) -> None:
    from app.roadmap_model import draft_step_text
    from app.model_provider import ProviderStatus

    class UnavailableProvider:
        def health(self):
            return ProviderStatus("ollama", "unavailable", True, False, "qwen3:4b-instruct-2507-q4_K_M", "not running")

    monkeypatch.setattr("app.roadmap_model.get_model_provider", lambda: UnavailableProvider())
    assert draft_step_text([{
        "stepId": "learn:python", "title": "Learn Python", "objective": "Learn fundamentals.",
        "completionCriteria": "Explain fundamentals.", "skillIds": ["python"],
    }]) is None
