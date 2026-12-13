from app.communication.message_schema import TaskMessage, ResultMessage, StatusMessage


def test_task_message_has_unique_ids_and_timestamp():
    m1 = TaskMessage(task_id="t1", source_agent="master", target_agent="camera", action="capture")
    m2 = TaskMessage(task_id="t1", source_agent="master", target_agent="camera", action="capture")
    assert m1.message_id != m2.message_id
    assert m1.dispatch_id != m2.dispatch_id
    assert m1.timestamp
    assert m1.retry_count == 0
    assert m1.priority == "normal"


def test_result_message_defaults():
    m = ResultMessage(task_id="t1", agent="camera")
    assert m.status == "completed"
    assert m.dispatch_id is None
    assert m.error is None
    assert isinstance(m.result, dict)


def test_status_message_requires_status_literal():
    m = StatusMessage(agent_id="camera-01", agent_type="camera", status="online")
    assert m.status == "online"
