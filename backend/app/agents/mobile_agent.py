"""Mobile Agent: ADB-based Android automation with explicit device selection
and a clearly-labelled Mobile Simulator fallback when no device is attached."""
from __future__ import annotations

from .base_agent import BaseAgent
from ..automation.android import AndroidAutomation
from ..planner.action_planner import ALLOWED_ACTIONS


class MobileAgent(BaseAgent):
    agent_type = "mobile"
    capabilities = sorted(ALLOWED_ACTIONS["mobile"])

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.android = AndroidAutomation()

    async def execute_action(self, action: str, payload: dict) -> dict:
        if action not in ALLOWED_ACTIONS["mobile"]:
            raise RuntimeError(f"Unsupported mobile action '{action}'")

        payload = payload or {}
        shared_flags: dict = {}
        if payload.get("require_real"):
            shared_flags["require_real"] = True
        if payload.get("device_id"):
            shared_flags["device_id"] = payload["device_id"]

        if action == "open_student_form":
            res = await self.android.execute("launch_app", payload)
            if res.get("status") == "failed":
                raise RuntimeError(res.get("error") or "failed to open student form")
            return res

        if action == "fill_student_form":
            if payload.get("extraction_failed"):
                raise RuntimeError(payload.get("error") or "extraction failed; refusing to fill form")
            fields = payload.get("fields")
            if not fields:
                fields = {
                    "name": payload.get("name", ""),
                    "roll_number": payload.get("roll_number", ""),
                    "college": payload.get("college", ""),
                    "branch": payload.get("branch", ""),
                }
            required = ("name", "roll_number", "college", "branch")
            missing = [k for k in required if not (fields.get(k) or "").strip()]
            if missing:
                raise RuntimeError(
                    f"Cannot fill student form: missing extracted fields {missing}. "
                    "Not substituting hardcoded student data."
                )
            last: dict = {}
            entered: dict[str, str] = {}
            for field, value in fields.items():
                if value:
                    last = await self.android.execute("type_text", {"field": field, "text": value, **shared_flags})
                    if isinstance(last, dict) and last.get("status") == "failed":
                        raise RuntimeError(last.get("error") or f"failed to enter field '{field}'")
                    entered[field] = value
            submit = await self.android.execute("tap", {"target": "submit", **shared_flags})
            if isinstance(submit, dict) and submit.get("status") == "failed":
                raise RuntimeError(submit.get("error") or "failed to tap submit")
            form_fields = last.get("form_fields") if isinstance(last, dict) else None
            if self.android.real_device:
                form_fields = dict(self.android._real_fields)
            elif not form_fields:
                form_fields = dict(self.android.simulator.form_fields)
            simulated = not self.android.real_device
            filled = {
                "status": "completed",
                "typed": last,
                "submit": submit,
                "fields_entered": entered,
                "form_fields": form_fields,
                "mode": "simulated" if simulated else "real",
                "execution_mode": "DEMO" if simulated else "REAL",
                "payload_fields": dict(fields),
            }
            if isinstance(submit, dict) and submit.get("device"):
                filled["device"] = submit["device"]
            elif self.android.selected_device:
                filled["device"] = self.android.selected_device
            dependency_error = None
            for step in (last, submit):
                if isinstance(step, dict) and step.get("dependency_error"):
                    dependency_error = step["dependency_error"]
            if dependency_error:
                filled["dependency_error"] = dependency_error
            return filled

        if action == "verify_submission":
            result = await self.android.execute("verify_screen", dict(shared_flags))
            if self.android.real_device and "form_fields" not in result:
                result["form_fields"] = dict(self.android._real_fields)
            return result

        return await self.android.execute(action, payload)
