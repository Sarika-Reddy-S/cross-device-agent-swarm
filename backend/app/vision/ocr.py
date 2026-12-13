"""OCR helper using pytesseract / Tesseract binary with real confidence scoring.

Modes are explicit:
  REAL  — tesseract produced text from the image
  DEMO  — tesseract is not installed and allow_demo=True; fixture text (never labelled real)
  ERROR — tesseract was expected/present but failed, or image was invalid/empty
"""
from __future__ import annotations

import io
import logging
import shutil
from typing import Any

from PIL import Image, UnidentifiedImageError

from ..config import settings

logger = logging.getLogger("vision.ocr")


def _find_tesseract_cmd() -> str | None:
    try:
        cmd = settings.get_tesseract_path()
        if cmd:
            return cmd
    except Exception:  # noqa: BLE001
        pass
    return shutil.which("tesseract")


_TESSERACT_AVAILABLE = _find_tesseract_cmd() is not None

if _TESSERACT_AVAILABLE:
    import pytesseract


DEMO_OCR_TEXT = (
    "Student Name: Rahul Kumar\n"
    "Roll Number: 23CS104\n"
    "College: ABC Institute of Technology\n"
    "Branch: Computer Science and Engineering\n"
    "Year: 3"
)


def tesseract_available() -> bool:
    return bool(_find_tesseract_cmd())


def get_available_languages() -> list[str]:
    cmd = _find_tesseract_cmd()
    if not cmd:
        return []
    try:
        import pytesseract as _tess
        _tess.pytesseract.tesseract_cmd = cmd
        return list(_tess.get_languages(config=""))
    except Exception:  # noqa: BLE001
        return []


def _compute_confidence(_tess, img: Image.Image, lang: str | None) -> float:
    try:
        kwargs = {"output_type": _tess.Output.DICT}
        if lang:
            kwargs["lang"] = lang
        data = _tess.image_to_data(img, **kwargs)
        confs: list[float] = []
        texts = data.get("text") or []
        raw_confs = data.get("conf") or []
        for word, conf in zip(texts, raw_confs):
            if not str(word).strip():
                continue
            try:
                val = float(conf)
            except (TypeError, ValueError):
                continue
            if val >= 0:
                confs.append(val / 100.0)
        if confs:
            return round(max(0.0, min(1.0, sum(confs) / len(confs))), 3)
    except Exception:  # noqa: BLE001
        pass
    return 0.85


def run_ocr(
    image_bytes: bytes,
    *,
    allow_demo: bool = True,
    lang: str = "eng",
) -> dict[str, Any]:
    if not image_bytes:
        return {
            "engine": "ocr-validation",
            "ocr_mode": "ERROR",
            "text": "",
            "confidence": 0.0,
            "error": "Empty image bytes provided to OCR",
        }

    cmd = _find_tesseract_cmd()
    tess_ready = bool(_TESSERACT_AVAILABLE and cmd) or bool(cmd)
    if tess_ready:
        try:
            import pytesseract as _tess
            if cmd:
                _tess.pytesseract.tesseract_cmd = cmd
            img = Image.open(io.BytesIO(image_bytes))
            img.load()

            selected_lang: str | None = lang or "eng"
            langs = get_available_languages()
            if langs and selected_lang not in langs:
                return {
                    "engine": "tesseract",
                    "ocr_mode": "ERROR",
                    "text": "",
                    "confidence": 0.0,
                    "error": f"Tesseract language '{selected_lang}' not available (installed: {', '.join(langs)})",
                }
            if not langs:
                selected_lang = None

            kwargs = {"lang": selected_lang} if selected_lang else {}
            text = (_tess.image_to_string(img, **kwargs) or "").strip()
            if not text:
                return {
                    "engine": "tesseract",
                    "ocr_mode": "ERROR",
                    "text": "",
                    "confidence": 0.0,
                    "error": "tesseract produced no text; not substituting demo student data",
                }
            confidence = _compute_confidence(_tess, img, selected_lang)
            return {
                "engine": "tesseract",
                "ocr_mode": "REAL",
                "text": text,
                "confidence": confidence,
                "language": selected_lang or "default",
            }
        except (UnidentifiedImageError, OSError) as exc:
            return {
                "engine": "tesseract-error",
                "ocr_mode": "ERROR",
                "text": "",
                "confidence": 0.0,
                "error": f"Invalid or unreadable image format: {exc}",
            }
        except Exception as exc:  # noqa: BLE001
            return {
                "engine": "tesseract-error",
                "ocr_mode": "ERROR",
                "text": "",
                "confidence": 0.0,
                "error": str(exc),
            }

    if not allow_demo:
        return {
            "engine": "tesseract-missing",
            "ocr_mode": "ERROR",
            "text": "",
            "confidence": 0.0,
            "error": "OCR dependency is unavailable: Tesseract OCR is not installed; refusing demo text fallback",
        }
    return {
        "engine": "mock",
        "ocr_mode": "DEMO",
        "text": DEMO_OCR_TEXT,
        "confidence": 0.94,
        "error": "OCR dependency is unavailable",
    }
