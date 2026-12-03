from app.planner.task_decomposer import decompose
from app.planner.action_planner import validate_plan, PlanValidationError
from app.planner.task_planner import plan_task
import pytest


def test_camera_only_request():
    plan = decompose("Capture the document and extract the student information.")
    agents = [t["agent"] for t in plan["tasks"]]
    assert agents == ["camera"]


def test_information_does_not_false_trigger_form():
    """Regression test: 'information' contains the substring 'form' and must
    not be treated as a request for the mobile form workflow."""
    plan = decompose("Extract information from the document.")
    assert all(t["agent"] != "mobile" for t in plan["tasks"])


def test_full_pipeline_request_produces_ordered_dependencies():
    plan = decompose(
        "Capture the student document and enter the information into the "
        "Android application form."
    )
    agents = [t["agent"] for t in plan["tasks"]]
    assert agents[0] == "camera"
    assert "mobile" in agents
    mobile_tasks = {t["action"]: t for t in plan["tasks"] if t["agent"] == "mobile"}
    assert mobile_tasks["fill_student_form"]["depends_on"] == [mobile_tasks["open_student_form"]["id"]]
    assert mobile_tasks["verify_submission"]["depends_on"] == [mobile_tasks["fill_student_form"]["id"]]


def test_validate_plan_rejects_unknown_agent():
    with pytest.raises(PlanValidationError):
        validate_plan({"tasks": [{"id": "t1", "agent": "hacker", "action": "rm -rf /", "depends_on": []}]})


def test_validate_plan_rejects_unknown_action():
    with pytest.raises(PlanValidationError):
        validate_plan({"tasks": [{"id": "t1", "agent": "camera", "action": "delete_all", "depends_on": []}]})


def test_validate_plan_rejects_unknown_dependency():
    with pytest.raises(PlanValidationError):
        validate_plan({"tasks": [{"id": "t1", "agent": "camera", "action": "capture",
                                   "depends_on": ["does-not-exist"]}]})


def test_plan_task_end_to_end():
    plan = plan_task("Capture the document.")
    assert plan["tasks"][0]["agent"] == "camera"
