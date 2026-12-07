"""
Webcam capture + OpenCV preprocessing for the Camera Agent.
Falls back to using a bundled sample document image when no physical
webcam is available (this sandbox / most CI hosts / headless servers).

Camera indexes are probed once and cached so the dashboard/hardware
endpoints do not repeatedly open the physical device.
"""
from __future__ import annotations

import logging
from pathlib import Path

logger = logging.getLogger("agent_swarm.camera")

_REPO_ROOT = Path(__file__).resolve().parents[3]
_APP_ROOT = Path(__file__).resolve().parents[2]
_SAMPLE_CANDIDATES = [
    _REPO_ROOT / "demo" / "sample_documents" / "student_document.png",
    _APP_ROOT / "demo" / "sample_documents" / "student_document.png",
    _REPO_ROOT / "demo" / "sample_images" / "sample_student_document.png",
]

_camera_cache: dict = {"probed": False, "index": None}


def reset_camera_cache() -> None:
    _camera_cache["probed"] = False
    _camera_cache["index"] = None


def demo_sample_image_path() -> Path:
    """Return an existing demo document image, generating one if needed."""
    for candidate in _SAMPLE_CANDIDATES:
        if candidate.exists():
            return candidate
    dest = _SAMPLE_CANDIDATES[0]
    dest.parent.mkdir(parents=True, exist_ok=True)
    _generate_sample_image(str(dest))
    return dest


DEMO_SAMPLE_IMAGE = str(_SAMPLE_CANDIDATES[0])


def auto_detect_camera(max_index: int = 5, force: bool = False) -> int | None:
    """Probe camera indexes 0..max_index and return the first working one.

    Result is cached for the process lifetime unless force=True.
    """
    if _camera_cache["probed"] and not force:
        return _camera_cache["index"]
    try:
        import cv2
    except ImportError:
        _camera_cache["probed"] = True
        _camera_cache["index"] = None
        return None
    found = None
    for i in range(max_index):
        cap = cv2.VideoCapture(i)
        try:
            if cap.isOpened():
                ret, _ = cap.read()
                if ret:
                    logger.info("Auto-detected working camera at index %d", i)
                    found = i
                    break
        finally:
            cap.release()
    _camera_cache["probed"] = True
    _camera_cache["index"] = found
    if found is None:
        logger.info("No working camera detected; demo sample image will be used")
    return found


def cached_camera_index() -> int | None:
    return auto_detect_camera(force=False)


def webcam_available(index: int | None = None) -> tuple[bool, int | None]:
    """Returns (available, resolved_index)."""
    if index is None:
        detected = auto_detect_camera()
        return (detected is not None, detected)
    try:
        import cv2
        cap = cv2.VideoCapture(index)
        try:
            if cap.isOpened():
                ret, _ = cap.read()
                return (ret, index)
            return (False, index)
        finally:
            cap.release()
    except Exception:
        return (False, index)


def get_camera_info(index: int) -> dict:
    """Get camera device info."""
    try:
        import cv2
        cap = cv2.VideoCapture(index)
        try:
            if cap.isOpened():
                w = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
                h = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
                fps = cap.get(cv2.CAP_PROP_FPS)
                return {
                    "index": index,
                    "resolution": f"{w}x{h}",
                    "fps": fps,
                    "device": f"Camera {index}",
                }
        finally:
            cap.release()
    except Exception:
        pass
    return {"index": index, "device": "Unknown"}


def capture_frame(out_path: str, index: int | None = None) -> tuple[str, bool]:
    """Returns (path_to_image, was_real_capture). Opens the device once."""
    resolved = index if index is not None else cached_camera_index()
    if resolved is not None:
        try:
            import cv2
            cap = cv2.VideoCapture(resolved)
            try:
                ok, frame = cap.read() if cap.isOpened() else (False, None)
            finally:
                cap.release()
            if ok:
                Path(out_path).parent.mkdir(parents=True, exist_ok=True)
                cv2.imwrite(out_path, frame)
                logger.info("Real camera capture from index %d -> %s", resolved, out_path)
                return out_path, True
            logger.warning("Webcam opened but frame read failed -> using sample image")
        except Exception as exc:  # noqa: BLE001
            logger.warning("Webcam capture failed (%s) -> using sample image", exc)
    else:
        logger.warning("No webcam at index %s -> using bundled sample document image", index)

    Path(out_path).parent.mkdir(parents=True, exist_ok=True)
    sample = demo_sample_image_path()
    import shutil
    shutil.copy(sample, out_path)
    return out_path, False


def _generate_sample_image(path: str) -> None:
    """Generates a synthetic 'student document' image with printed text,
    used only as demo fixture data (never a real person's information)."""
    from PIL import Image, ImageDraw
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    img = Image.new("RGB", (800, 400), color=(255, 255, 255))
    draw = ImageDraw.Draw(img)
    lines = [
        "STUDENT ID CARD (SYNTHETIC DEMO DATA)",
        "Student Name: Rahul Kumar",
        "Roll Number: 23CS104",
        "College: ABC Institute of Technology",
        "Branch: Computer Science and Engineering",
        "Year: 3",
    ]
    y = 40
    for line in lines:
        draw.text((40, y), line, fill=(0, 0, 0))
        y += 50
    img.save(path)


def preprocess_image(in_path: str, out_path: str) -> str:
    """Grayscale + threshold, to improve OCR accuracy. Falls back to a
    plain copy if OpenCV isn't importable."""
    try:
        import cv2
        img = cv2.imread(in_path)
        gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
        _, thresh = cv2.threshold(gray, 150, 255, cv2.THRESH_BINARY)
        cv2.imwrite(out_path, thresh)
        return out_path
    except Exception:
        logger.warning("OpenCV preprocessing unavailable -> using original image")
        import shutil
        shutil.copy(in_path, out_path)
        return out_path
