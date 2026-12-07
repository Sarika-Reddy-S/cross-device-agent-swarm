"""Desktop automation for the Laptop Agent:
- Local filesystem operations (find_file, read_file) using standard pathlib/os
- PyAutoGUI-based GUI interaction (desktop_screenshot, desktop_click, desktop_type)
  where a genuine desktop UI action is required and no DOM/ADB path exists.
"""
from __future__ import annotations

import os
import re
import tempfile
import time
from pathlib import Path
from typing import Any

from ..vision.document_parser import parse_document

_SKIP_DIRS = {".git", "node_modules", "__pycache__", ".venv", "venv", "$recycle.bin", "appdata"}
_NOISE_TOKENS = {
    "a", "an", "the", "my", "in", "on", "of", "to", "for", "with",
    "particular", "exact", "file", "path", "folder", "directory",
    "desktop", "laptop", "computer", "pc", "find", "locate", "search",
    "return", "its", "get", "me", "and", "please",
}
_DOC_EXT_BONUS = {".pdf": 10, ".docx": 9, ".doc": 8, ".txt": 7, ".md": 6, ".rtf": 5}


def _default_screenshot_dir() -> str:
    env_dir = os.environ.get("SCREENSHOT_DIR")
    if env_dir:
        os.makedirs(env_dir, exist_ok=True)
        return env_dir
    base = os.path.join(os.path.dirname(__file__), "..", "..", "screenshots")
    try:
        os.makedirs(base, exist_ok=True)
        return os.path.abspath(base)
    except OSError:
        tmp = os.path.join(tempfile.gettempdir(), "agent_swarm_screenshots")
        os.makedirs(tmp, exist_ok=True)
        return tmp


def _resolve_search_dirs(scope: str | None = None, directory: str | None = None) -> list[Path]:
    home = Path.home()
    named_scopes: dict[str, list[Path]] = {
        "desktop": [home / "Desktop", home / "OneDrive" / "Desktop"],
        "documents": [home / "Documents", home / "OneDrive" / "Documents"],
        "downloads": [home / "Downloads"],
    }
    candidates: list[Path]
    if directory:
        low = directory.strip().lower()
        if low in named_scopes:
            candidates = named_scopes[low]
        else:
            candidates = [Path(directory).expanduser()]
    elif scope and scope.strip().lower() in named_scopes:
        candidates = named_scopes[scope.strip().lower()]
    else:
        candidates = (
            named_scopes["desktop"]
            + named_scopes["documents"]
            + named_scopes["downloads"]
        )

    seen: set[str] = set()
    existing: list[Path] = []
    for p in candidates:
        try:
            resolved = str(p.resolve())
        except OSError:
            resolved = str(p)
        if resolved.lower() in seen:
            continue
        if p.exists() and p.is_dir():
            seen.add(resolved.lower())
            existing.append(p)
    return existing


def _extract_query_tokens(query: str) -> list[str]:
    raw_tokens = [
        t.strip(".,!?;:")
        for t in re.findall(r"[a-z0-9._-]+", (query or "").lower())
    ]
    raw_tokens = [t for t in raw_tokens if t]
    filtered = [t for t in raw_tokens if t not in _NOISE_TOKENS]
    return filtered or raw_tokens


def find_local_file(
    query: str,
    *,
    scope: str | None = None,
    directory: str | None = None,
    max_depth: int = 4,
    max_results: int = 20,
) -> dict[str, Any]:
    tokens = _extract_query_tokens(query)
    if not tokens:
        return {
            "status": "failed",
            "verified": False,
            "query": query,
            "file_path": None,
            "matches": [],
            "searched_dirs": [],
            "error": "find_file requires a non-empty query or filename",
        }

    search_dirs = _resolve_search_dirs(scope=scope, directory=directory)
    if not search_dirs:
        return {
            "status": "failed",
            "verified": False,
            "query": query,
            "file_path": None,
            "matches": [],
            "searched_dirs": [],
            "error": "No searchable target directories found on this system",
        }

    scored: list[tuple[int, int, str]] = []
    visited_files = 0
    q_clean = " ".join(tokens)

    for root_dir in search_dirs:
        root_depth = len(root_dir.parts)
        for dirpath, dirnames, filenames in os.walk(root_dir):
            cur_depth = len(Path(dirpath).parts) - root_depth
            dirnames[:] = [
                d for d in dirnames
                if not d.startswith(".") and d.lower() not in _SKIP_DIRS
            ]
            if cur_depth >= max_depth:
                dirnames[:] = []

            for fname in filenames:
                visited_files += 1
                if visited_files > 50000:
                    break
                lower_name = fname.lower()
                stem = Path(fname).stem.lower()
                ext = Path(fname).suffix.lower()

                score = 0
                if lower_name == q_clean or stem == q_clean:
                    score = 100
                elif all(tok in lower_name for tok in tokens):
                    score = 70
                elif q_clean in lower_name:
                    score = 60

                if score > 0:
                    score += _DOC_EXT_BONUS.get(ext, 0)
                    full_path = str((Path(dirpath) / fname).resolve())
                    scored.append((-score, len(fname), full_path))
            if visited_files > 50000:
                break

    scored.sort()
    matches = [item[2] for item in scored[:max_results]]
    searched_strs = [str(d) for d in search_dirs]

    if not matches:
        return {
            "status": "failed",
            "verified": False,
            "query": query,
            "file_path": None,
            "matches": [],
            "searched_dirs": searched_strs,
            "error": f"No file matching '{q_clean}' found in {searched_strs}",
        }

    return {
        "status": "completed",
        "verified": True,
        "query": query,
        "file_path": matches[0],
        "matches": matches,
        "searched_dirs": searched_strs,
    }


def read_local_file(file_path: str, max_bytes: int = 262144) -> dict[str, Any]:
    if not file_path or not isinstance(file_path, str):
        return {"status": "failed", "verified": False, "error": "read_file requires a 'file_path'"}
    p = Path(file_path).expanduser()
    if not p.exists() or not p.is_file():
        return {"status": "failed", "verified": False, "file_path": str(p), "error": f"File not found: {p}"}
    try:
        raw = p.read_bytes()[:max_bytes]
        text = raw.decode("utf-8", errors="replace")
    except Exception as exc:  # noqa: BLE001
        return {"status": "failed", "verified": False, "file_path": str(p), "error": str(exc)}

    parsed = parse_document(text, 1.0)
    return {
        "status": "completed",
        "verified": bool(text.strip()),
        "file_path": str(p.resolve()),
        "text": text[:8000],
        "fields": parsed.get("fields") or {},
    }


class DesktopAutomation:
    def __init__(self, screenshot_dir: str | None = None):
        self.screenshot_dir = screenshot_dir or _default_screenshot_dir()
        try:
            import pyautogui  # noqa: F401
            self._available = True
        except Exception:  # noqa: BLE001
            self._available = False

    async def execute(self, action: str, payload: dict) -> dict[str, Any]:
        if action == "find_file":
            query = str(payload.get("query") or payload.get("filename") or payload.get("pattern") or "").strip()
            scope = payload.get("scope")
            directory = payload.get("directory") or payload.get("path")
            return find_local_file(query, scope=scope, directory=directory)

        if action == "read_file":
            file_path = payload.get("file_path") or payload.get("path") or ""
            return read_local_file(str(file_path))

        if not self._available:
            return {
                "status": "unavailable",
                "reason": "No display / PyAutoGUI not usable in this environment",
                "action": action,
            }
        import pyautogui

        normalized = action.removeprefix("desktop_")
        try:
            if normalized == "screenshot":
                os.makedirs(self.screenshot_dir, exist_ok=True)
                path = os.path.join(self.screenshot_dir, f"desktop_screenshot_{int(time.time() * 1000)}.png")
                img = pyautogui.screenshot()
                img.save(path)
                return {"status": "completed", "screenshot": path}
            if normalized == "click":
                if "x" not in payload or "y" not in payload:
                    return {"status": "failed", "error": "desktop_click requires numeric x and y coordinates"}
                pyautogui.click(int(payload["x"]), int(payload["y"]))
                return {"status": "completed", "x": int(payload["x"]), "y": int(payload["y"])}
            if normalized in ("type", "type_text"):
                text = payload.get("text")
                if not isinstance(text, str) or not text:
                    return {"status": "failed", "error": "desktop_type requires non-empty text"}
                pyautogui.typewrite(text)
                return {"status": "completed", "typed_length": len(text)}
            return {"status": "failed", "error": f"unsupported desktop action: {action}"}
        except Exception as exc:  # noqa: BLE001
            return {"status": "failed", "error": str(exc)}
