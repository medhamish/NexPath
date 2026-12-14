import json
from pathlib import Path


def test_release_evaluation_set_is_valid_and_covers_each_ai_feature() -> None:
    case_file = Path(__file__).parents[1] / "evals" / "cases.jsonl"
    cases = [json.loads(line) for line in case_file.read_text(encoding="utf-8").splitlines() if line.strip()]
    assert len(cases) >= 6
    assert len({case["id"] for case in cases}) == len(cases)
    assert {"resume", "role_resolution", "roadmap", "mentor", "interview"} <= {case["feature"] for case in cases}
    assert all(case.get("input") and case.get("checks") for case in cases)
