"""Camera Agent: capture/upload -> preprocess -> OCR -> vision -> structured JSON.

DEMO MODE (DEMO_MODE=true) may simulate a generic document capture. That
result is labelled DEMO/SIMULATED and is never reported as a webcam capture.

A connected, physical, or real webcam request, and every capture when
DEMO_MODE=false, must read actual webcam hardware. Sample-image fallback
is refused in those cases.

Camera availability uses a process-level cache so the physical device is
not probed on every action. Capture itself opens the device once.
"""
from __future__ import annotations

import base64
import binascii
import logging
import os
from pathlib import Path
import time

import cv2
import numpy as np

from .base_agent import BaseAgent
from ..vision.ocr import run_ocr, tesseract_available
from ..vision.document_parser import parse_document
from ..vision.vision_provider import MockVisionProvider, get_vision_provider
from ..automation.camera import cached_camera_index, demo_sample_image_path
from ..planner.action_planner import ALLOWED_ACTIONS
from ..config import settings

logger = logging.getLogger("agent.camera")

REQUIRED_FIELDS = ("name", "roll_number", "college", "branch")
SIMULATED_CAPTURE_IDENTITY = "DEMO/SIMULATED"
REAL_WEBCAM_IDENTITY = "REAL_WEBCAM"

_SCREENSHOT_DIR = Path(__file__).resolve().parents[2] / "screenshots"


def _apply_capture_identity(result: dict, *, source: str, ocr_mode: str) -> dict:
    """Label the capture itself. OCR mode must not turn a sample into a webcam."""
    if source == "sample":
        result["source"] = "sample"
        result["mode"] = "simulated"
        result["execution_mode"] = SIMULATED_CAPTURE_IDENTITY
        result["capture_identity"] = SIMULATED_CAPTURE_IDENTITY
        result.pop("camera_index", None)
        result.pop("camera_info", None)
    elif source == "webcam":
        result["source"] = "webcam"
        if ocr_mode == "DEMO":
            result["mode"] = "demo"
            result["execution_mode"] = "DEMO"
        else:
            result["mode"] = "real"
            result["execution_mode"] = "REAL"
        result["capture_identity"] = REAL_WEBCAM_IDENTITY
    else:
        simulated_ocr = ocr_mode == "DEMO"
        result["source"] = source
        result["mode"] = "demo" if simulated_ocr else "real"
        result["execution_mode"] = "DEMO" if simulated_ocr else "REAL"
        result["capture_identity"] = "UPLOADED" if source == "uploaded" else str(source).upper()

    simulated = result.get("capture_identity") == SIMULATED_CAPTURE_IDENTITY
    claims_webcam = (
        result.get("source") == "webcam"
        or result.get("mode") == "real"
        or str(result.get("execution_mode") or "").upper() == "REAL"
        or result.get("capture_identity") == REAL_WEBCAM_IDENTITY
    )
    if simulated and claims_webcam:
        raise RuntimeError("simulated capture misrepresented as a real webcam capture")
    return result


def _capture_frame(index: int) -> bytes:
    cap = cv2.VideoCapture(index)
    try:
        if not cap.isOpened():
            raise RuntimeError(f"Failed to open webcam at index {index}")
        ok, frame = cap.read()
    finally:
        cap.release()
    if not ok or frame is None or (isinstance(getattr(frame, "size", None), int) and frame.size == 0):
        raise RuntimeError(f"Failed to read valid frame from webcam at index {index}")
    ok, buf = cv2.imencode(".png", frame)
    if not ok or buf is None:
        raise RuntimeError("Failed to encode captured webcam frame")
    raw = buf.tobytes()
    if not raw:
        raise RuntimeError("Captured webcam frame encoded to empty bytes")
    return raw


def _load_sample_image() -> bytes:
    sample = demo_sample_image_path()
    if os.path.exists(sample):
        with open(sample, "rb") as f:
            return f.read()
    img = np.full((400, 700, 3), 255, dtype=np.uint8)
    ok, buf = cv2.imencode(".png", img)
    return buf.tobytes() if ok else b""


def _decode_image(image_bytes: bytes) -> np.ndarray | None:
    if not image_bytes:
        return None
    arr = np.frombuffer(image_bytes, dtype=np.uint8)
    if arr.size == 0:
        return None
    return cv2.imdecode(arr, cv2.IMREAD_COLOR)


def preprocess(image_bytes: bytes) -> bytes:
    """Enhance document image (grayscale + gentle denoise + CLAHE contrast + conditional upscale)."""
    img = _decode_image(image_bytes)
    if img is None:
        return image_bytes
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    h, w = gray.shape[:2]
    if min(h, w) < 900:
        gray = cv2.resize(gray, None, fx=1.5, fy=1.5, interpolation=cv2.INTER_CUBIC)
    denoised = cv2.GaussianBlur(gray, (3, 3), 0)
    clahe = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8))
    enhanced = clahe.apply(denoised)
    ok, buf = cv2.imencode(".png", enhanced)
    return buf.tobytes() if ok else image_bytes


def preprocess_adaptive(image_bytes: bytes) -> bytes:
    """Adaptive thresholding variant for uneven lighting on physical camera captures."""
    img = _decode_image(image_bytes)
    if img is None:
        return image_bytes
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    h, w = gray.shape[:2]
    if min(h, w) < 900:
        gray = cv2.resize(gray, None, fx=1.5, fy=1.5, interpolation=cv2.INTER_CUBIC)
    blurred = cv2.medianBlur(gray, 3)
    thresh = cv2.adaptiveThreshold(
        blurred, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY, 31, 11
    )
    ok, buf = cv2.imencode(".png", thresh)
    return buf.tobytes() if ok else image_bytes


def _save_captured_image(image_bytes: bytes, save_path: str | None = None) -> str:
    if save_path:
        dest = Path(save_path).expanduser().resolve()
    else:
        _SCREENSHOT_DIR.mkdir(parents=True, exist_ok=True)
        dest = (_SCREENSHOT_DIR / f"camera_capture_{int(time.time() * 1000)}.png").resolve()
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_bytes(image_bytes)
    return str(dest)


class CameraAgent(BaseAgent):
    agent_type = "camera"
    capabilities = sorted(ALLOWED_ACTIONS["camera"]) + ["ocr", "vision"]

    async def execute_action(self, action: str, payload: dict) -> dict:
        if action not in ALLOWED_ACTIONS["camera"]:
            raise RuntimeError(f"Unsupported camera action '{action}'")

        payload = payload or {}
        require_real = bool(payload.get("require_real")) or (not settings.demo_mode)
        require_student_fields = bool(payload.get("require_student_fields", True))
        lang = str(payload.get("lang") or "eng")

        image_bytes: bytes | None = None
        source = "sample"
        camera_index = None
        camera_error = None
        if payload.get("image_base64"):
            try:
                image_bytes = base64.b64decode(payload["image_base64"], validate=True)
            except (binascii.Error, ValueError) as exc:
                raise RuntimeError(f"Invalid base64 image payload: {exc}") from exc
            if not image_bytes or _decode_image(image_bytes) is None:
                raise RuntimeError("Uploaded image is empty or not a supported image format")
            source = "uploaded"
        else:
            configured = settings.get_camera_index()
            if not isinstance(configured, int):
                configured = None
            resolved_index = configured if configured is not None else cached_camera_index()
            if resolved_index is not None:
                try:
                    image_bytes = _capture_frame(resolved_index)
                    camera_index = resolved_index
                    source = "webcam"
                except Exception as exc:  # noqa: BLE001
                    camera_error = str(exc)
                    if require_real:
                        raise RuntimeError(
                            f"webcam access failed ({camera_error}); refusing demo sample fallback"
                        ) from exc
                    image_bytes = _load_sample_image()
                    source = "sample"
            else:
                if require_real:
                    raise RuntimeError(
                        "webcam access failed; no webcam detected; refusing demo sample fallback"
                    )
                image_bytes = _load_sample_image()
                source = "sample"

        if not image_bytes:
            raise RuntimeError("No image bytes captured for OCR processing")

        saved_path: str | None = None
        if source in ("webcam", "uploaded") or payload.get("save_image") or payload.get("save_path"):
            try:
                saved_path = _save_captured_image(image_bytes, payload.get("save_path"))
            except Exception as exc:  # noqa: BLE001
                logger.warning("Failed to save captured image: %s", exc)

        processed = preprocess(image_bytes)
        allow_demo_ocr = (
            source == "sample"
            and bool(settings.demo_mode)
            and not require_real
            and not bool(payload.get("require_real_ocr"))
        )
        ocr_result = run_ocr(processed, allow_demo=allow_demo_ocr, lang=lang)
        if (
            ocr_result.get("ocr_mode") == "ERROR"
            and ocr_result.get("engine") == "tesseract"
            and tesseract_available()
        ):
            adaptive = preprocess_adaptive(image_bytes)
            alt_ocr = run_ocr(adaptive, allow_demo=False, lang=lang)
            if alt_ocr.get("ocr_mode") == "REAL" and alt_ocr.get("text"):
                ocr_result = alt_ocr
                processed = adaptive

        structured = parse_document(ocr_result["text"], ocr_result["confidence"])
        ocr_mode = ocr_result.get("ocr_mode") or (
            "REAL" if ocr_result.get("engine") == "tesseract" else
            "ERROR" if "error" in (ocr_result.get("engine") or "") else
            "DEMO"
        )

        vision = await get_vision_provider()
        vision_error = None
        try:
            vision_result = await vision.describe_image(processed, "Describe this student document image briefly.")
        except Exception as exc:  # noqa: BLE001
            vision_error = str(exc)
            logger.warning("Vision provider '%s' failed (%s); falling back to mock vision", vision.name, exc)
            vision_result = await MockVisionProvider().describe_image(
                processed, "Describe this student document image briefly."
            )

        fields = structured.get("fields") or {}
        missing = [k for k in REQUIRED_FIELDS if not fields.get(k)]
        result = {
            "ocr_engine": ocr_result["engine"],
            "ocr_mode": ocr_mode,
            "vision_provider": vision_result["provider"],
            "text": ocr_result.get("text", ""),
            **structured,
        }
        if saved_path:
            result["image_path"] = saved_path
            result["screenshot"] = saved_path
        if vision_error:
            result["vision_error"] = vision_error
        if source == "webcam" and camera_index is not None:
            result["camera_index"] = camera_index
            result["camera_info"] = {"index": camera_index, "device": f"Camera {camera_index}"}
        _apply_capture_identity(result, source=source, ocr_mode=ocr_mode)
        if result["source"] == "sample":
            result["dependency_error"] = "webcam access failed"
        if ocr_result.get("error"):
            result["ocr_error"] = ocr_result["error"]
        if camera_error:
            result["camera_error"] = camera_error

        if ocr_mode == "ERROR":
            raise RuntimeError(
                f"OCR extraction failed (ocr_mode={ocr_mode}, engine={ocr_result.get('engine')}): "
                f"{ocr_result.get('error') or 'no text extracted'}. "
                "Not substituting hardcoded student data."
            )
        if require_student_fields and missing:
            raise RuntimeError(
                f"OCR extraction failed (ocr_mode={ocr_mode}, engine={ocr_result.get('engine')}): "
                f"missing fields {missing or 'all'}. "
                "Not substituting hardcoded student data."
            )
        if not require_student_fields and not (ocr_result.get("text") or "").strip():
            raise RuntimeError("OCR extraction returned empty document text.")
        return result
