"""Desktop automation for the Laptop Agent:
- Local filesystem operations (find_file, read_file, write_file, create_file, list_dir, move_file)
- PyAutoGUI-based GUI interaction (desktop_screenshot, desktop_click, desktop_type)
"""
from __future__ import annotations

import os
import re
import shutil
import tempfile
import time
from pathlib import Path
from typing import Any

from ..vision.document_parser import parse_document


_SKIP_DIRS = {
    ".git",
    "node_modules",
    "__pycache__",
    ".venv",
    "venv",
    "$recycle.bin",
    "appdata",
}

_NOISE_TOKENS = {
    "a", "an", "the", "my", "in", "on", "of", "to", "for", "with",
    "particular", "exact", "file", "path", "folder", "directory",
    "desktop", "laptop", "computer", "pc", "find", "locate", "search",
    "return", "its", "get", "me", "and", "please",
}

_DOC_EXT_BONUS = {
    ".pdf": 10,
    ".docx": 9,
    ".doc": 8,
    ".txt": 7,
    ".md": 6,
    ".rtf": 5,
}


def _default_screenshot_dir() -> str:
    env_dir = os.environ.get("SCREENSHOT_DIR")

    if env_dir:
        os.makedirs(env_dir, exist_ok=True)
        return env_dir

    base = os.path.join(
        os.path.dirname(__file__),
        "..",
        "..",
        "screenshots",
    )

    try:
        os.makedirs(base, exist_ok=True)
        return os.path.abspath(base)
    except OSError:
        tmp = os.path.join(
            tempfile.gettempdir(),
            "agent_swarm_screenshots",
        )
        os.makedirs(tmp, exist_ok=True)
        return tmp


def _named_scopes(home: Path | None = None) -> dict[str, list[Path]]:
    base = home or Path.home()
    return {
        "desktop": [
            base / "Desktop",
            base / "OneDrive" / "Desktop",
        ],
        "documents": [
            base / "Documents",
            base / "OneDrive" / "Documents",
        ],
        "downloads": [
            base / "Downloads",
        ],
    }


def _resolve_search_dirs(
    scope: str | None = None,
    directory: str | None = None,
) -> list[Path]:
    named_scopes = _named_scopes()
    candidates: list[Path]

    if directory:
        low = directory.strip().lower()
        if low in named_scopes:
            candidates = named_scopes[low]
        else:
            explicit = Path(directory).expanduser()
            if explicit.exists() and explicit.is_dir():
                candidates = [explicit]
            elif scope and scope.strip().lower() in named_scopes:
                candidates = named_scopes[scope.strip().lower()]
            else:
                candidates = [explicit]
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

    for path in candidates:
        try:
            resolved = str(path.resolve())
        except OSError:
            resolved = str(path)

        if resolved.lower() in seen:
            continue

        if path.exists() and path.is_dir():
            seen.add(resolved.lower())
            existing.append(path)

    return existing


def _resolve_target_path(
    file_path: str,
    *,
    directory: str | None = None,
) -> Path:
    raw = Path(file_path).expanduser()
    if raw.is_absolute():
        return raw
    named = _named_scopes()
    if directory:
        low = directory.strip().lower()
        if low in named:
            for cand in named[low]:
                if cand.exists() and cand.is_dir():
                    return cand / raw
            return named[low][0] / raw
        return Path(directory).expanduser() / raw
    # Default relative writes to Desktop (or home if Desktop missing)
    for cand in named["desktop"]:
        if cand.exists() and cand.is_dir():
            return cand / raw
    return Path.home() / raw


def _is_blocked_system_path(path: Path) -> bool:
    resolved = str(path.resolve()).lower()
    blocked_prefixes = (
        "c:\\windows",
        "c:\\program files",
        "/etc",
        "/usr",
        "/bin",
        "/sbin",
        "/system",
    )
    return any(resolved == p or resolved.startswith(p + os.sep) for p in blocked_prefixes)


def _extract_query_tokens(query: str) -> list[str]:
    raw_tokens = [
        token.strip(".,!?;:")
        for token in re.findall(
            r"[a-z0-9._-]+",
            (query or "").lower(),
        )
    ]

    raw_tokens = [token for token in raw_tokens if token]

    filtered = [
        token
        for token in raw_tokens
        if token not in _NOISE_TOKENS
    ]

    return filtered or raw_tokens


def find_local_file(
    query: str,
    *,
    scope: str | None = None,
    directory: str | None = None,
    max_depth: int = 4,
    max_results: int = 20,
) -> dict[str, Any]:
    raw_query = (query or "").strip()
    tokens = _extract_query_tokens(raw_query)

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

    search_dirs = _resolve_search_dirs(
        scope=scope,
        directory=directory,
    )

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
    permission_errors: list[str] = []
    q_clean = " ".join(tokens)
    q_raw_lower = raw_query.lower()

    def _on_walk_error(err: OSError):
        permission_errors.append(str(err))

    for root_dir in search_dirs:
        root_depth = len(root_dir.parts)

        for dirpath, dirnames, filenames in os.walk(root_dir, onerror=_on_walk_error):
            cur_depth = len(Path(dirpath).parts) - root_depth

            dirnames[:] = [
                directory_name
                for directory_name in dirnames
                if not directory_name.startswith(".")
                and directory_name.lower() not in _SKIP_DIRS
            ]

            if cur_depth >= max_depth:
                dirnames[:] = []

            for filename in filenames:
                visited_files += 1

                if visited_files > 50000:
                    break

                lower_name = filename.lower()
                stem = Path(filename).stem.lower()
                ext = Path(filename).suffix.lower()

                score = 0

                if lower_name == q_raw_lower or stem == q_raw_lower or lower_name == q_clean or stem == q_clean:
                    score = 100
                elif q_raw_lower and q_raw_lower in lower_name:
                    score = 85
                elif all(token in lower_name for token in tokens):
                    score = 70
                elif q_clean in lower_name:
                    score = 60

                if score > 0:
                    score += _DOC_EXT_BONUS.get(ext, 0)

                    full_path = str(
                        (Path(dirpath) / filename).resolve()
                    )

                    scored.append(
                        (-score, len(filename), full_path)
                    )

            if visited_files > 50000:
                break

    scored.sort()

    matches = [
        item[2]
        for item in scored[:max_results]
    ]

    searched_strs = [
        str(d.resolve())
        for d in search_dirs
    ]

    if not matches:
        err_msg = f"No file matching '{q_clean}' found in {searched_strs}"
        if permission_errors:
            err_msg += f" (permission errors encountered: {len(permission_errors)})"
        return {
            "status": "failed",
            "verified": False,
            "query": query,
            "file_path": None,
            "matches": [],
            "searched_dirs": searched_strs,
            "permission_errors": permission_errors[:5],
            "error": err_msg,
        }

    return {
        "status": "completed",
        "verified": True,
        "query": query,
        "file_path": matches[0],
        "matches": matches,
        "searched_dirs": searched_strs,
    }


def read_local_file(
    file_path: str,
    max_bytes: int = 262144,
    *,
    scope: str | None = None,
    directory: str | None = None,
) -> dict[str, Any]:
    if not file_path or not isinstance(file_path, str):
        return {
            "status": "failed",
            "verified": False,
            "error": "read_file requires a 'file_path'",
        }

    path = Path(file_path).expanduser()

    if (not path.exists() or not path.is_file()) and not path.is_absolute():
        located = find_local_file(file_path, scope=scope, directory=directory)
        if located.get("status") == "completed" and located.get("file_path"):
            path = Path(located["file_path"])

    if not path.exists() or not path.is_file():
        return {
            "status": "failed",
            "verified": False,
            "file_path": str(path),
            "error": f"File not found: {path}",
        }

    try:
        raw = path.read_bytes()[:max_bytes]
        text = raw.decode("utf-8", errors="replace")
    except PermissionError as exc:
        return {
            "status": "failed",
            "verified": False,
            "file_path": str(path),
            "error": f"Permission denied reading file: {exc}",
        }
    except Exception as exc:  # noqa: BLE001
        return {
            "status": "failed",
            "verified": False,
            "file_path": str(path),
            "error": str(exc),
        }

    parsed = parse_document(text, 1.0)

    return {
        "status": "completed",
        "verified": bool(text.strip()),
        "file_path": str(path.resolve()),
        "text": text[:8000],
        "fields": parsed.get("fields") or {},
    }


def write_local_file(
    file_path: str,
    content: str,
    *,
    directory: str | None = None,
    overwrite: bool = True,
    append: bool = False,
) -> dict[str, Any]:
    if not file_path or not isinstance(file_path, str):
        return {"status": "failed", "verified": False, "error": "write_file requires 'file_path'"}
    if content is None or not isinstance(content, str):
        return {"status": "failed", "verified": False, "error": "write_file requires string 'content'"}

    target = _resolve_target_path(file_path, directory=directory)
    if _is_blocked_system_path(target):
        return {"status": "failed", "verified": False, "error": f"Refusing to write inside system path: {target}"}

    if target.exists() and not overwrite and not append:
        return {"status": "failed", "verified": False, "file_path": str(target), "error": f"File already exists: {target}"}

    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        mode = "a" if append else "w"
        with open(target, mode, encoding="utf-8") as f:
            f.write(content)
        resolved = target.resolve()
        return {
            "status": "completed",
            "verified": resolved.is_file(),
            "file_path": str(resolved),
            "bytes_written": len(content.encode("utf-8")),
        }
    except Exception as exc:  # noqa: BLE001
        return {"status": "failed", "verified": False, "file_path": str(target), "error": str(exc)}


def list_local_dir(
    *,
    scope: str | None = None,
    directory: str | None = None,
) -> dict[str, Any]:
    dirs = _resolve_search_dirs(scope=scope, directory=directory)
    if not dirs:
        return {
            "status": "failed",
            "verified": False,
            "entries": [],
            "error": f"Target directory not found (scope={scope}, directory={directory})",
        }
    target = dirs[0]
    try:
        entries = [
            {
                "name": item.name,
                "path": str(item.resolve()),
                "is_dir": item.is_dir(),
                "size": item.stat().st_size if item.is_file() else None,
            }
            for item in sorted(target.iterdir(), key=lambda p: (not p.is_dir(), p.name.lower()))
        ]
        return {
            "status": "completed",
            "verified": True,
            "directory": str(target.resolve()),
            "entries": entries[:200],
            "count": len(entries),
        }
    except Exception as exc:  # noqa: BLE001
        return {"status": "failed", "verified": False, "directory": str(target), "entries": [], "error": str(exc)}


def move_local_file(
    source: str,
    destination: str,
    *,
    overwrite: bool = False,
) -> dict[str, Any]:
    if not source or not destination:
        return {"status": "failed", "verified": False, "error": "move_file requires 'source' and 'destination'"}
    src_path = Path(source).expanduser()
    if not src_path.exists() or not src_path.is_file():
        return {"status": "failed", "verified": False, "error": f"Source file not found: {src_path}"}
    dst_path = Path(destination).expanduser()
    if dst_path.exists() and dst_path.is_dir():
        dst_path = dst_path / src_path.name
    if _is_blocked_system_path(src_path) or _is_blocked_system_path(dst_path):
        return {"status": "failed", "verified": False, "error": "Refusing to move files in system directories"}
    if dst_path.exists() and not overwrite:
        return {"status": "failed", "verified": False, "error": f"Destination already exists: {dst_path}"}
    try:
        dst_path.parent.mkdir(parents=True, exist_ok=True)
        moved = Path(shutil.move(str(src_path), str(dst_path))).resolve()
        return {
            "status": "completed",
            "verified": moved.is_file(),
            "source": str(src_path),
            "destination": str(moved),
            "file_path": str(moved),
        }
    except Exception as exc:  # noqa: BLE001
        return {"status": "failed", "verified": False, "error": str(exc)}


class DesktopAutomation:
    def __init__(self, screenshot_dir: str | None = None):
        self.screenshot_dir = (
            screenshot_dir or _default_screenshot_dir()
        )

        try:
            import pyautogui  # noqa: F401
            self._available = True

        except Exception:  # noqa: BLE001
            self._available = False

    async def execute(
        self,
        action: str,
        payload: dict,
    ) -> dict[str, Any]:
        payload = payload or {}

        if action == "find_file":
            query = str(
                payload.get("query")
                or payload.get("filename")
                or payload.get("pattern")
                or ""
            ).strip()

            scope = payload.get("scope")
            directory = (
                payload.get("directory")
                or payload.get("path")
            )

            return find_local_file(
                query,
                scope=scope,
                directory=directory,
            )

        if action == "read_file":
            file_path = str(
                payload.get("file_path")
                or payload.get("path")
                or payload.get("query")
                or payload.get("filename")
                or ""
            ).strip()

            return read_local_file(
                file_path,
                scope=payload.get("scope"),
                directory=payload.get("directory"),
            )

        if action == "write_file":
            file_path = str(payload.get("file_path") or payload.get("path") or "").strip()
            return write_local_file(
                file_path,
                payload.get("content", ""),
                directory=payload.get("directory"),
                overwrite=bool(payload.get("overwrite", True)),
                append=bool(payload.get("append", False)),
            )

        if action == "create_file":
            file_path = str(payload.get("file_path") or payload.get("path") or "").strip()
            return write_local_file(
                file_path,
                str(payload.get("content") or ""),
                directory=payload.get("directory"),
                overwrite=bool(payload.get("overwrite", False)),
                append=False,
            )

        if action == "list_dir":
            return list_local_dir(
                scope=payload.get("scope"),
                directory=payload.get("directory") or payload.get("path"),
            )

        if action == "move_file":
            return move_local_file(
                str(payload.get("source") or ""),
                str(payload.get("destination") or ""),
                overwrite=bool(payload.get("overwrite", False)),
            )

        if not self._available:
            return {
                "status": "unavailable",
                "reason": (
                    "No display / PyAutoGUI not usable in this environment"
                ),
                "action": action,
            }

        import pyautogui

        normalized = action.removeprefix("desktop_")

        try:
            if normalized == "screenshot":
                requested_directory = payload.get("directory")

                if requested_directory:
                    directory_name = (
                        str(requested_directory).strip().lower()
                    )

                    if directory_name in ("downloads", "download"):
                        target_dir = Path.home() / "Downloads"
                    else:
                        target_dir = Path(
                            str(requested_directory)
                        ).expanduser()
                else:
                    target_dir = Path(self.screenshot_dir)

                target_dir.mkdir(
                    parents=True,
                    exist_ok=True,
                )

                filename = (
                    f"desktop_screenshot_{int(time.time() * 1000)}.png"
                )

                screenshot_path = target_dir / filename

                img = pyautogui.screenshot()
                img.save(str(screenshot_path))
                if isinstance(getattr(img, "size", None), tuple):
                    if not screenshot_path.is_file() or screenshot_path.stat().st_size == 0:
                        return {
                            "status": "failed",
                            "error": f"Screenshot was not created at {screenshot_path}",
                        }

                return {
                    "status": "completed",
                    "verified": True,
                    "screenshot": str(screenshot_path.resolve()),
                    "saved_to": str(target_dir.resolve()),
                }

            if normalized == "click":
                if "x" not in payload or "y" not in payload:
                    return {
                        "status": "failed",
                        "error": (
                            "desktop_click requires numeric x and y coordinates"
                        ),
                    }

                x = int(payload["x"])
                y = int(payload["y"])

                pyautogui.click(x, y)

                return {
                    "status": "completed",
                    "x": x,
                    "y": y,
                }

            if normalized in ("type", "type_text"):
                text = payload.get("text")

                if not isinstance(text, str) or not text:
                    return {
                        "status": "failed",
                        "error": "desktop_type requires non-empty text",
                    }

                pyautogui.typewrite(text)

                return {
                    "status": "completed",
                    "typed_length": len(text),
                }

            return {
                "status": "failed",
                "error": f"unsupported desktop action: {action}",
            }

        except Exception as exc:  # noqa: BLE001
            return {
                "status": "failed",
                "error": str(exc),
            }
