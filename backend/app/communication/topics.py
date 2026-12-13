"""Central definition of every MQTT topic used by the swarm."""

MASTER_TASKS = "agent/master/tasks"
MASTER_RESULTS = "agent/master/results"

CAMERA_TASKS = "agent/camera/tasks"
CAMERA_RESULTS = "agent/camera/results"

LAPTOP_TASKS = "agent/laptop/tasks"
LAPTOP_RESULTS = "agent/laptop/results"

MOBILE_TASKS = "agent/mobile/tasks"
MOBILE_RESULTS = "agent/mobile/results"

STATUS_WILDCARD = "agent/+/status"


def status_topic(agent_type: str) -> str:
    return f"agent/{agent_type}/status"


SYSTEM_EVENTS = "system/events"
SYSTEM_ERRORS = "system/errors"

TASK_TOPICS = {
    "camera": CAMERA_TASKS,
    "laptop": LAPTOP_TASKS,
    "mobile": MOBILE_TASKS,
}

RESULT_TOPICS = {
    "camera": CAMERA_RESULTS,
    "laptop": LAPTOP_RESULTS,
    "mobile": MOBILE_RESULTS,
}

CAMERA_CANCEL = "agent/camera/cancel"
LAPTOP_CANCEL = "agent/laptop/cancel"
MOBILE_CANCEL = "agent/mobile/cancel"

CANCEL_TOPICS = {
    "camera": CAMERA_CANCEL,
    "laptop": LAPTOP_CANCEL,
    "mobile": MOBILE_CANCEL,
}