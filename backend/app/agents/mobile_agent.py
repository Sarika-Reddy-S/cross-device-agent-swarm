"""Mobile Agent: ADB-based Android automation with an automatic Mobile
Simulator fallback so the document->form workflow is always demonstrable."""
from __future__ import annotations

from .base_agent import BaseAgent
from ..automation.android import AndroidAutomation


class MobileAgent(BaseAgent):
    agent_type = "mobile"
    capabilities = ["launch_app", "tap", "type_text", "back", "home", "verify_screen", "screenshot"]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.android = AndroidAutomation()

    async def execute_action(self, action: str, payload: dict) -> dict:
        require_real = bool(payload.get("require_real"))
        real_flag = {"require_real": True} if require_real else {}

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
            last = {}
            entered: dict[str, str] = {}
            for field, value in fields.items():
                if value:
                    last = await self.android.execute("type_text", {"field": field, "text": value, **real_flag})
                    if isinstance(last, dict) and last.get("status") == "failed":
                        raise RuntimeError(last.get("error") or f"failed to enter field '{field}'")
                    entered[field] = value
            submit = await self.android.execute("tap", {"target": "submit", **real_flag})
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
            dependency_error = None
            for step in (last, submit):
                if isinstance(step, dict) and step.get("dependency_error"):
                    dependency_error = step["dependency_error"]
            if dependency_error:
                filled["dependency_error"] = dependency_error
            return filled
        if action == "verify_submission":
            result = await self.android.execute("verify_screen", dict(real_flag))
            if self.android.real_device and "form_fields" not in result:
                result["form_fields"] = dict(self.android._real_fields)
            return result
        return await self.android.execute(action, payload)
